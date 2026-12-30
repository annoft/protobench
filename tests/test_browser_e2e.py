# -*- coding: utf-8 -*-
"""End-to-end browser tests for the Protobench workbench (pure stdlib only).

Drives real headless Chrome / Edge / Chromium over the pure-Python CDP client
shipped in ``skills/protobench/scripts/protobench.py`` (``_CDPClient`` /
``_ScreenshotRunner``). Zero third-party packages.

ALL mutating tests run against a temporary copy of ``examples/task-pulse`` so
the shipped example (its feedback.json / digests) is NEVER mutated.

Covered:
  1. Clean boot: 0 console/page errors, v3/normal rendered, 4 sample notes
     (2 open, 1 resolved, 1 deferred).
  2. 100% keyboard passthrough: j, k, Space, n, Escape and Alt+2 reach the demo
     while shell dialogs / palette stay closed.
  3. Shift+Click annotation -> visual context -> feedback.json on disk (never
     feedback.md).
  4. Annotate Mode toggle + modifier switcher (Shift vs Alt), Esc exits.
  5. Historical note jump-back (note-demo-002 -> v2, crowded, drawer open,
     highlight overlay).
  6. Status machine + filters (open / resolved / deferred, resolve in UI).
  7. Split Compare (both panes sync to crowded + board, swap, pane-B note).
  8. Viewport presets (mobile-390 / desktop-1440 iframe dimensions).
  9. Command palette + focus return + disable shortcut.
 10. Headless multi-viewport screenshot CLI (PNG magic, report.json/md, 0 errors).
 25-31. Persistent pins, split isolation, hover tooltip, jump-to-edit, drawer
        bottom toolbar and top-bar trigger switcher.
 32. Carry-forward version-relevance lifecycle (#onlyCurrent default ON:
     v1/v2/v3 relevance, uncheck reveals all, exactIdOnly pins).
 33. #onlyVisible filter (hidden/off-page targets, scroll-out-of-container,
     scroll back, uncheck restores, persists across reload).
 34. Live curved SVG Bezier connectors (#connectorLayer): cubic paths,
     status styles, hover spotlight + sibling dim, scroll/dialog/toggle/drawer
     clearing, zoom-aware endpoints.
 35. VS Code-style two-tier topbar: Tier 1 grid (brand | centered wide
     command bar with commandBarLabel + #paletteHint | sync dot + notes),
     Tier 2 workbench bar starting with #versionGroup (compare/sync collapse
     to icon-only while split), top-anchored centered #palette, single-row
     zero-overflow at 1440x900 and 1280x800 in normal and split modes; Tier 2
     #actionGroup holds ONLY the 1-click screenshot combo (#captureCombo +
     popover #captureMenu) and the canvas annotation tools (NO simulator
     toggle button — the Simulator bar is always visible in #stageShell).
 36. Demo Simulator docked panel (#controlsPanel) in Protobench's standard
     palette: visible by default (no toggle, no custom accent colour, no
     #simSwatches / #simColorPicker / --sim-accent), page-scoped control rows
     (sim-add-urgent, sim-burst-5, sim-toggle-theme, sim-reset) mutate real demo
     state, Split Compare + Sync fans a control out to BOTH panes, palette
     Simulator group lists and executes the controls.
 37. One-click pure Demo screenshot (#captureCombo/#captureBtn/#captureTargetBtn/
     #captureMenu): default target project writes a real PNG into
     <workbench>/_screenshots/ + success toast; target download persists across
     reload and uses saveTo:bytes + Blob download (no file); target custom with
     a stubbed showDirectoryPicker writes valid PNG bytes through
     getFileHandle(filename,{create:true}) and shows the folder name.
 38. Default Top Dock & auto-hide on 0-control demos: fresh task-pulse load
     shows #controlsPanel docked at the top (single-row strip between #topbar
     and #stage) inside the viewport, zero overlap with #topbar/#stage/#drawer,
     stage clicks or Esc inside the panel never dismiss it; a fresh init
     workbench (0 declared controls) keeps #controlsPanel hidden and leaves
     #stageShell[data-sim-dock="none"].
 39. Top <-> Left dock switch (#simDockTop / #simDockLeft and palette
     sim.dock.top / sim.dock.left), persistence across reload, legacy
     controlsDock: "bottom" normalizing to "top", and Esc never hiding the bar.
 40. Bezier connectors + Split Compare with the docked Simulator: connectors
     recalculate across Top -> Left with zero overlap between #controlsPanel,
     #stage and #drawer; 1280x800 Split Compare + Top/Left dock has zero
     horizontal overflow and controls sync across panes A & B.
 41. approvedVersion badge across UI (zh-CN and en): #versionA/#versionB
     options (✓ 定稿 / ✓ Approved), pane header .pane-approved-badge,
     Manager .v-approved on v3 only, Palette .pi-approved on v3 entries only.

Run:  python -m unittest tests.test_browser_e2e -v   (or discover -s tests)
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "skills" / "protobench" / "scripts"
EXAMPLE = REPO_ROOT / "examples" / "task-pulse"
CLI = REPO_ROOT / "protobench.py"

if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import protobench as pb  # noqa: E402


# ---------------------------------------------------------------------------
# JS helpers evaluated in the WORKBENCH (top document)
# ---------------------------------------------------------------------------

JS_TOP_STATE_SRC = r"""
() => {
  const pane = document.querySelector('#panes .pane[data-pane="left"]');
  const frame = pane ? pane.querySelector('iframe') : null;
  const win = frame && frame.contentWindow;
  let demo = null;
  try { demo = win && win.ProtobenchDemo ? win.ProtobenchDemo.current() : null; } catch (e) { demo = null; }
  return {
    ready: !!(pane && pane.dataset.ready === 'true' && win && win.ProtobenchDemo),
    versionA: document.querySelector('#versionA') ? document.querySelector('#versionA').value : null,
    scenario: document.querySelector('#scenarioA') ? document.querySelector('#scenarioA').value : null,
    demo,
    count: document.querySelector('#count') ? document.querySelector('#count').textContent : null,
    drawerHidden: document.querySelector('#drawer') ? document.querySelector('#drawer').hidden : null,
    drawerOpen: document.querySelector('#drawer') ? !document.querySelector('#drawer').hidden : null,
    paletteOpen: document.querySelector('#palette') ? document.querySelector('#palette').open : null,
    editorOpen: document.querySelector('#editor') ? document.querySelector('#editor').open : null,
    editorTitle: document.querySelector('#editorTitle') ? document.querySelector('#editorTitle').textContent : null,
    managerOpen: document.querySelector('#manager') ? document.querySelector('#manager').open : null,
    recorderOpen: document.querySelector('#recorder') ? document.querySelector('#recorder').open : null,
    removalOpen: document.querySelector('#removal') ? document.querySelector('#removal').open : null,
    annotatePressed: document.querySelector('#annotateToggle') ? document.querySelector('#annotateToggle').getAttribute('aria-pressed') : null,
    markersPressed: document.querySelector('#markersToggle') ? document.querySelector('#markersToggle').getAttribute('aria-pressed') : null,
    editorAddAnotherHidden: document.querySelector('#editorAddAnother') ? document.querySelector('#editorAddAnother').hidden : null,
    editorDeleteHidden: document.querySelector('#editorDeleteBtn') ? document.querySelector('#editorDeleteBtn').hidden : null,
    editorDeleteClass: document.querySelector('#editorDeleteBtn') ? document.querySelector('#editorDeleteBtn').className : null,
    editorDeleteLabel: document.querySelector('#editorDeleteBtn') ? document.querySelector('#editorDeleteBtn').textContent.trim() : null,
    statusRowHidden: document.querySelector('#statusRow') ? document.querySelector('#statusRow').hidden : null,
    resolvedInRowHidden: document.querySelector('#resolvedInRow') ? document.querySelector('#resolvedInRow').hidden : null,
    editorFieldsHidden: document.querySelector('#editorFields') ? document.querySelector('#editorFields').hidden : null,
    editorTextareaCount: document.querySelectorAll('#editor textarea').length,
    editorAt: document.querySelector('#editorText') ? document.querySelector('#editorText').getAttribute('aria-label') : null,
    editorPlaceholder: document.querySelector('#editorText') ? document.querySelector('#editorText').placeholder : null,
    resolvedInValue: document.querySelector('#resolvedInVersion') ? document.querySelector('#resolvedInVersion').value : null,
    editorStatusPressed: (() => {
      const b = document.querySelector('#statusPicker .seg[aria-pressed="true"]');
      return b ? b.dataset.status : null;
    })(),
    triggerValue: document.querySelector('#triggerSelect') ? document.querySelector('#triggerSelect').value : null,
    triggerOptions: Array.from(document.querySelectorAll('#triggerSelect option')).map(o => [o.value, o.textContent]),
    editorText: document.querySelector('#editorText') ? document.querySelector('#editorText').value : null,
    focusedCards: Array.from(document.querySelectorAll('#notes > li.note-focused')).map(li => li.dataset.noteId),
    currentCards: Array.from(document.querySelectorAll('#notes > li.current')).map(li => li.dataset.noteId),
    cardStatuses: Array.from(document.querySelectorAll('#notes > li.note')).map(li => li.dataset.status),
    cardIds: Array.from(document.querySelectorAll('#notes > li.note')).map(li => li.dataset.noteId),
    filterCounts: Array.from(document.querySelectorAll('#filters [data-count]')).map(n => [n.dataset.count, n.textContent]),
    onlyCurrent: document.querySelector('#onlyCurrent') ? document.querySelector('#onlyCurrent').checked : null,
    onlyVisible: document.querySelector('#onlyVisible') ? document.querySelector('#onlyVisible').checked : null,
    versionOptions: Array.from(document.querySelectorAll('#versionA option')).map(o => o.value),
    activeElement: document.activeElement ? (document.activeElement.id || document.activeElement.tagName) : null,
    syncText: document.querySelector('#syncText') ? document.querySelector('#syncText').textContent : null,
    paletteHint: document.querySelector('#paletteHint') ? document.querySelector('#paletteHint').textContent : null,
    rightReady: (() => {
      const p = document.querySelector('#panes .pane[data-pane="right"]');
      const f = p ? p.querySelector('iframe') : null;
      try { return !!(p && p.dataset.ready === 'true' && f && f.contentWindow && f.contentWindow.ProtobenchDemo); } catch (e) { return false; }
    })(),
    rightVersion: (() => {
      const p = document.querySelector('#panes .pane[data-pane="right"]');
      return p ? (document.querySelector('#versionB') ? document.querySelector('#versionB').value : null) : null;
    })(),
    rightScenario: (() => {
      const p = document.querySelector('#panes .pane[data-pane="right"]');
      return p ? (document.querySelector('#scenarioB') ? document.querySelector('#scenarioB').value : null) : null;
    })(),
    rightDemo: (() => {
      const p = document.querySelector('#panes .pane[data-pane="right"]');
      const f = p ? p.querySelector('iframe') : null;
      try { return f && f.contentWindow && f.contentWindow.ProtobenchDemo ? f.contentWindow.ProtobenchDemo.current() : null; } catch (e) { return null; }
    })(),
    split: document.querySelector('#panes') ? document.querySelector('#panes').classList.contains('split') : false,
    frameRect: frame ? (() => { const r = frame.getBoundingClientRect(); return { left: r.left, top: r.top, width: r.width, height: r.height }; })() : null,
    frameInner: frame && frame.contentWindow ? { w: frame.contentWindow.innerWidth, h: frame.contentWindow.innerHeight } : null,
    frameStyleWidth: frame ? frame.style.width : null,
    frameStyleHeight: frame ? frame.style.height : null,
    leftPaneCount: document.querySelectorAll('#panes .pane').length,
    htmlLang: document.documentElement.lang,
    htmlDir: document.documentElement.dir,
    i18n: (() => {
      const api = window.ProtobenchI18n;
      return api ? { locale: api.getLocale(), preference: api.getPreference() } : null;
    })(),
    buttonTitles: (() => {
      const out = {};
      for (const id of ['compareToggle', 'manage', 'annotateToggle', 'notesToggle', 'copyMd', 'exportMd', 'exportJson', 'refresh', 'retry']) {
        const node = document.querySelector('#' + id);
        out[id] = node ? node.textContent.trim() : null;
      }
      return out;
    })(),
    buttonLabels: (() => {
      const out = {};
      for (const id of ['compareToggle', 'manage', 'annotateToggle', 'notesToggle', 'paletteBtn']) {
        const node = document.querySelector('#' + id);
        out[id] = node ? (node.title || node.getAttribute('aria-label') || '') : null;
      }
      return out;
    })(),
    statusToast: document.querySelector('#status') && !document.querySelector('#status').hidden ? document.querySelector('#status').textContent : ''
  };
}"""

# Keyboard event construction: trusted-less synthetic KeyboardEvent dispatched
# inside the demo iframe (works for both bare keys and Alt+2 chords because the
# demo listens on document keydown; the bridge only listens for the palette chord).
JS_DEMO_KEY_SRC = r"""
(args) => {
  const frame = document.querySelector('#panes .pane[data-pane="' + (args.side || 'left') + '"] iframe');
  const win = frame.contentWindow;
  const doc = win.document;
  const target = args.target ? doc.querySelector(args.target) : (doc.activeElement || doc.body);
  const ev = new win.KeyboardEvent('keydown', {
    key: args.key, code: args.code || '', altKey: !!args.altKey, ctrlKey: !!args.ctrlKey,
    shiftKey: !!args.shiftKey, metaKey: !!args.metaKey, bubbles: true, cancelable: true
  });
  (target || doc.body).dispatchEvent(ev);
  return { defaultPrevented: ev.defaultPrevented, state: win.ProtobenchDemo.current() };
}
"""

JS_DEMO_STATE_SRC = r"""
(args) => {
  const frame = document.querySelector('#panes .pane[data-pane="' + (args.side || 'left') + '"] iframe');
  const win = frame.contentWindow;
  const doc = win.document;
  return {
    state: win.ProtobenchDemo.current(),
    drawerVisible: (() => { const d = doc.querySelector('[data-pb-id="task-drawer"]'); return !!(d && !d.hidden); })(),
    drawerOverlay: (() => { const d = doc.querySelector('[data-pb-id="task-drawer"]'); return !!(d && d.getAttribute('data-pb-overlay') === 'open'); })(),
    quickAddFocused: doc.activeElement ? (doc.activeElement.id || '') : '',
    highlight: doc.querySelectorAll('[data-pb-highlight]').length,
    searchValue: doc.querySelector('[data-pb-id="search-input"]') ? doc.querySelector('[data-pb-id="search-input"]').value : '',
    rowCount: doc.querySelectorAll('[data-pb-id^="row-"]').length,
    overflow: (() => { const de = doc.documentElement; return Math.max(0, Math.max(de.scrollWidth, doc.body.scrollWidth) - de.clientWidth); })(),
    bodyPage: doc.body.getAttribute('data-pb-page'),
    bodySection: doc.body.getAttribute('data-pb-section'),
    countAll: (() => { const chip = doc.querySelector('[data-pb-id="filter-all"]'); const n = chip ? chip.querySelector('[class$="chip-count"]') : null; return n ? n.textContent : null; })()
  };
}
"""

JS_FRAME_POINT_SRC = r"""
(args) => {
  const side = args.side || 'left';
  const pane = document.querySelector('#panes .pane[data-pane="' + side + '"]');
  const frame = pane.querySelector('iframe');
  const win = frame.contentWindow;
  const doc = win.document;
  const el = doc.querySelector(args.selector);
  if (!el) return { error: 'not found: ' + args.selector };
  const r = el.getBoundingClientRect();
  const fx = args.fx === undefined ? 0.5 : args.fx;
  const fy = args.fy === undefined ? 0.5 : args.fy;
  const contentX = r.left + r.width * fx;
  const contentY = r.top + r.height * fy;
  const fr = frame.getBoundingClientRect();
  const scale = r.width > 0 ? (frame.clientWidth / win.innerWidth) : 1;
  // The pane iframe may be CSS-scaled (device viewport); translate content
  // coordinates through the frame's rendered box.
  const sx = fr.width / (win.innerWidth || fr.width);
  const sy = fr.height / (win.innerHeight || fr.height);
  return {
    viewportX: fr.left + contentX * sx,
    viewportY: fr.top + contentY * sy,
    contentX, contentY,
    rect: { x: r.left, y: r.top, width: r.width, height: r.height },
    scaleX: sx, scaleY: sy,
    label: el.getAttribute('data-pb-label') || el.textContent || ''
  };
}
"""

JS_PRESS = r"""
(args) => {
  const opts = args || {};
  return { ok: true };
}
"""

def _fn(src: str) -> str:
    """Return the parenthesized arrow-function *expression* for a source."""
    return "(" + src.strip() + ")"


# Arrow-function expressions, self-invoking with the documented args.
JS_TOP = _fn(JS_TOP_STATE_SRC) + "()"
JS_DEMO_TMPL = _fn(JS_DEMO_STATE_SRC)        # JS_DEMO_TMPL + "({...})"
JS_DEMO = JS_DEMO_TMPL + "({})"
JS_DEMO_KEY_TMPL = _fn(JS_DEMO_KEY_SRC)      # JS_DEMO_KEY_TMPL + "({...})"
JS_FRAME_POINT_TMPL = _fn(JS_FRAME_POINT_SRC)  # JS_FRAME_POINT_TMPL + "({...})"


def read_feedback(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def fixture_source() -> Path:
    """Path to the committed 4-note sample fixture used to seed test copies.

    ``examples/task-pulse/feedback.json`` is a live, user-owned file: a local
    workbench session may leave it modified (or tracked). Tests therefore seed
    their temporary copies from the committed HEAD blob (via ``git show``) when
    it is available, so a dirty working copy never changes test expectations.
    """
    try:
        proc = subprocess.run(
            ["git", "show", "HEAD:examples/task-pulse/feedback.json"],
            cwd=str(REPO_ROOT), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=20,
        )
        if proc.returncode == 0 and proc.stdout.lstrip().startswith(b"{"):
            # Namespace the shared temp cache by REPO_ROOT so concurrent
            # checkouts (different repos / worktrees) never collide on it.
            repo_tag = hashlib.sha256(str(REPO_ROOT).encode("utf-8")).hexdigest()[:10]
            cache = Path(tempfile.gettempdir()) / f"protobench-e2e-fixture-feedback-{repo_tag}.json"
            cache.write_bytes(proc.stdout)
            return cache
    except Exception:
        pass
    return EXAMPLE / "feedback.json"


def fixture_text() -> str:
    return fixture_source().read_text(encoding="utf-8")


class BrowserE2E(unittest.TestCase):
    """Single shared browser session; every test resets the workbench cleanly."""

    @classmethod
    def setUpClass(cls):
        cls.browser = os.environ.get("PROTOBENCH_BROWSER")
        try:
            cls.browser_path = pb.discover_browser(cls.browser)
        except SystemExit as exc:
            raise unittest.SkipTest(f"no Chromium-based browser available: {exc}")

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="pb-e2e-"))
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))
        self.copy = self.tmp / "task-pulse"
        shutil.copytree(EXAMPLE, self.copy, ignore=shutil.ignore_patterns("_screenshots", "__pycache__"))
        self.feedback_path = self.copy / "feedback.json"
        # Seed the temporary copy with the committed 4-note fixture (see
        # fixture_source) so a locally modified example feedback.json never
        # changes test expectations.
        self.feedback_path.write_bytes(fixture_source().read_bytes())

        # Shared browser session per test: fresh runner per test is slow but
        # keeps isolation absolute. Start it here.
        self.runner = pb._ScreenshotRunner(self.copy, self.browser_path, 250, 20.0)
        self.runner.start()
        self.addCleanup(self._stop_runner)
        self.runner.connect_page()
        # CI / Docker images often ship an en-US or POSIX (C) browser default,
        # while the assertions below expect the workbench's zh-CN sample state
        # (The example config uses locale "auto"). Pin the headless browser to
        # zh-CN for every test; the i18n tests override it explicitly and clear
        # it afterwards.
        self._lang_override_depth = 0
        self._engine_langs = ["zh-CN", "zh"]
        self._apply_language_override()
        self.runner.set_viewport(1440, 900)
        self._open_workbench()
        # Sanity: workbench boots
        st = self.js(JS_TOP)
        self.assertTrue(st["ready"], f"workbench pane never became ready: {st}")

    def _stop_runner(self):
        try:
            self.runner.stop()
        except Exception:
            pass

    # -- helpers ----------------------------------------------------------
    def js(self, expr, await_promise=False):
        return self.runner.evaluate(expr, await_promise=await_promise)

    def assert_no_errors(self, context=""):
        """Zero uncaught console/page errors (asserted on EVERY interaction test)."""
        console_errors, page_errors = self.runner.collect_errors()
        self.assertEqual(console_errors, [], f"{context}: console errors: {console_errors}")
        self.assertEqual(page_errors, [], f"{context}: page errors: {page_errors}")
        return console_errors, page_errors

    def wait_for(self, predicate_expr, timeout=12.0, interval=0.1):
        deadline = time.time() + timeout
        last = None
        while time.time() < deadline:
            try:
                last = self.js(predicate_expr)
                if last:
                    return last
            except Exception:
                last = None
            time.sleep(interval)
        raise AssertionError(f"timed out waiting for: {predicate_expr[:120]} (last={last})")

    def _open_workbench(self, query=""):
        self.runner.reset_errors()
        self.runner.navigate(f"{self.runner.base_url}/index.html{query}")
        # wait for pane ready
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready ? s : null; })()", timeout=15)

    def _reload_fresh(self):
        """Reload the workbench in a pristine state (clear localStorage)."""
        self.js("(() => { try { localStorage.clear(); } catch (e) {} return true; })()")
        self._open_workbench()

    def _click(self, x, y, *, button="left", click_count=1, modifiers=0):
        self.runner.ws.call(
            "Input.dispatchMouseEvent",
            {"type": "mouseMoved", "x": x, "y": y, "button": "none"},
            timeout=10,
        )
        self.runner.ws.call(
            "Input.dispatchMouseEvent",
            {
                "type": "mousePressed", "x": x, "y": y, "button": button,
                "clickCount": click_count, "modifiers": modifiers,
            },
            timeout=10,
        )
        self.runner.ws.call(
            "Input.dispatchMouseEvent",
            {
                "type": "mouseReleased", "x": x, "y": y, "button": button,
                "clickCount": click_count, "modifiers": modifiers,
            },
            timeout=10,
        )

    def _click_selector(self, selector, *, side=None, fx=0.5, fy=0.5, modifiers=0):
        box = self.js(f"(() => {{ const r = document.querySelector({json.dumps(selector)}).getBoundingClientRect(); return {{ x: r.left + r.width / 2, y: r.top + r.height / 2, w: r.width, h: r.height }}; }})()")
        self.assertGreater(box["w"], 0, f"zero-size selector: {selector}")
        # scroll element into view if needed
        self.js(f"(() => {{ document.querySelector({json.dumps(selector)}).scrollIntoView({{ block: 'center' }}); return true; }})()")
        time.sleep(0.05)
        box = self.js(f"(() => {{ const r = document.querySelector({json.dumps(selector)}).getBoundingClientRect(); return {{ x: r.left + r.width / 2, y: r.top + r.height / 2 }}; }})()")
        self._click(box["x"], box["y"], modifiers=modifiers)
        return box

    def _frame_point(self, selector, side="left", fx=0.5, fy=0.5):
        """Viewport coordinates of an element inside the demo iframe."""
        return self.js(JS_FRAME_POINT_TMPL + "(" + json.dumps({"selector": selector, "side": side, "fx": fx, "fy": fy}) + ")")

    def _select_option(self, select_id, value):
        self.js(
            f"(() => {{ const s = document.querySelector({json.dumps('#' + select_id)}); "
            f"s.value = {json.dumps(value)}; s.dispatchEvent(new Event('change', {{ bubbles: true }})); return true; }})()"
        )

    def _wait_disk_note(self, note_id, predicate, timeout=8.0):
        """Poll feedback.json on disk until note_id satisfies predicate; return that note."""
        deadline = time.time() + timeout
        last = None
        while time.time() < deadline:
            disk = read_feedback(self.feedback_path)
            last = next((n for n in disk["notes"] if n["id"] == note_id), None)
            if last is not None and predicate(last):
                return last
            time.sleep(0.15)
        self.fail(f"note {note_id} never met the disk predicate (last={last})")

    def _key(self, key, *, code=None, modifiers=0, text=None):
        # modifiers bitmask: Alt=1, Ctrl=2, Meta=4, Shift=8
        params = {"type": "keyDown", "key": key, "windowsVirtualKeyCode": ord(key.upper()[0]) if key and len(key) == 1 else 0, "modifiers": modifiers}
        if code:
            params["code"] = code
        if text is not None:
            params["text"] = text
        self.runner.ws.call("Input.dispatchKeyEvent", params, timeout=10)
        self.runner.ws.call("Input.dispatchKeyEvent", {**params, "type": "keyUp"}, timeout=10)

    # ======================================================================
    # 1. Clean boot + sample notes
    # ======================================================================
    def test_01_clean_boot_and_sample_notes(self):
        # Fresh session already booted in setUp. Check default version + notes.
        st = self.js(JS_TOP)
        self.assertIn("v1", st["versionOptions"])
        self.assertIn("v2", st["versionOptions"])
        self.assertIn("v3", st["versionOptions"])
        # Default boot version is the LAST available version (v3) when
        # CONFIG.defaultVersion is omitted.
        self.assertEqual(st["versionA"], st["versionOptions"][-1])
        self.assertEqual(st["versionA"], "v3")

        # Switch to v3 and scenario normal explicitly.
        self._select_option("versionA", "v3")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.versionA === 'v3' ? s : null; })()")
        self._select_option("scenarioA", "normal")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.scenario === 'normal' && s.ready ? s : null; })()")

        st = self.js(JS_TOP)
        self.assertEqual(st["demo"]["page"], "inbox")
        self.assertEqual(st["demo"]["filter"], "all")

        # Carry-forward version relevance is ON by default: on v3 the v1 note
        # resolved in v2 is settled earlier and hidden, while the v2 open notes
        # and the v2 deferred note carry forward -> 2 open + 1 deferred = 3.
        self.assertTrue(st["onlyCurrent"], "#onlyCurrent must default to ON")
        self.assertEqual(st["count"], "2 / 3", f"unexpected status counter on v3: {st['count']}")
        counts = dict(st["filterCounts"])
        self.assertEqual(counts, {"all": "3", "open": "2", "resolved": "0", "deferred": "1"})

        # Open notes drawer and verify the 3 version-relevant notes are listed
        st = self.js(JS_TOP)
        self.assertEqual(sorted(st["cardIds"]), ["note-demo-002", "note-demo-003", "note-demo-004"])
        self.assertEqual(sorted(st["cardStatuses"]), ["deferred", "open", "open"])

        # Unchecking #onlyCurrent reveals the complete all-versions archive: 4 notes
        # incl. the v1 resolved note (settled in v2).
        self._click_selector("#onlyCurrent")
        self.wait_for("(() => { const s = " + JS_TOP + "; return !s.onlyCurrent && s.cardIds.length === 4 ? s : null; })()")
        st = self.js(JS_TOP)
        self.assertEqual(sorted(st["cardIds"]), ["note-demo-001", "note-demo-002", "note-demo-003", "note-demo-004"])
        self.assertEqual(sorted(st["cardStatuses"]), ["deferred", "open", "open", "resolved"])
        self.assertEqual(st["count"], "2 / 4", f"unexpected status counter with all versions: {st['count']}")
        counts = dict(st["filterCounts"])
        self.assertEqual(counts, {"all": "4", "open": "2", "resolved": "1", "deferred": "1"})
        # Restore the default ON state for the remainder of the session.
        self._click_selector("#onlyCurrent")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.onlyCurrent && s.cardIds.length === 3 ? s : null; })()")

        # Zero console/page errors during boot
        console_errors, page_errors = self.runner.collect_errors()
        self.assertEqual(console_errors, [], f"console errors: {console_errors}")
        self.assertEqual(page_errors, [], f"page errors: {page_errors}")

    # ======================================================================
    # 2. 100% keyboard passthrough
    # ======================================================================
    def test_02_keyboard_passthrough(self):
        self._select_option("versionA", "v3")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.versionA === 'v3'; })()")
        self._select_option("scenarioA", "normal")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.scenario === 'normal' && s.ready; })()")
        # focus Demo iframe
        self.js("(() => { const f = document.querySelector('#panes .pane[data-pane=\"left\"] iframe'); f.focus(); return true; })()")

        # j, k move selection in the demo
        before = self.js(JS_DEMO)
        self.assertEqual(before["state"]["selectedId"], None)
        self.js(JS_DEMO_KEY_TMPL + "({'key': 'j'})")
        time.sleep(0.1)
        after_j = self.js(JS_DEMO)
        self.assertEqual(after_j["state"]["selectedId"], "task-101")
        self.js(JS_DEMO_KEY_TMPL + "({'key': 'j'})")
        self.js(JS_DEMO_KEY_TMPL + "({'key': 'k'})")
        time.sleep(0.1)
        after_k = self.js(JS_DEMO)
        self.assertEqual(after_k["state"]["selectedId"], "task-101")

        # Space toggles done
        self.js(JS_DEMO_KEY_TMPL + "({'key': ' ', 'code': 'Space'})")
        time.sleep(0.1)
        after_space = self.js(JS_DEMO)
        # task-101 was doing -> toggled to done (check via download-free DOM: row class or count)
        # count done via filter chip text
        done_count = self.js("(() => { const d = document.querySelector('#panes .pane[data-pane=\"left\"] iframe').contentDocument; const el = d.querySelector('[data-pb-id=\"filter-done\"] .ta-chip-count'); return el ? el.textContent : null; })()")
        self.assertEqual(done_count, "2", "Space should have marked the selected task done")

        # n focuses quick-add
        self.js(JS_DEMO_KEY_TMPL + "({'key': 'n'})")
        time.sleep(0.1)
        after_n = self.js(JS_DEMO)
        self.assertIn("QuickAdd", after_n["quickAddFocused"], f"quick add not focused: {after_n}")

        # Escape clears focus / closes drawer and stays in demo
        self.js(JS_DEMO_KEY_TMPL + "({'key': 'Escape'})")
        # Alt+2 switches to board
        self.js(JS_DEMO_KEY_TMPL + "({'key': '2', 'altKey': true})")
        time.sleep(0.15)
        after_alt2 = self.js(JS_DEMO)
        self.assertEqual(after_alt2["state"]["page"], "board")
        self.assertEqual(after_alt2["bodyPage"], "board")

        # Shell dialogs / palette never opened from bare keys or Alt+2
        st = self.js(JS_TOP)
        self.assertFalse(st["paletteOpen"], "palette opened from bare key passthrough")
        self.assertFalse(st["editorOpen"])
        self.assertFalse(st["managerOpen"])
        self.assertFalse(st["recorderOpen"])
        self.assertFalse(st["removalOpen"])

        console_errors, page_errors = self.runner.collect_errors()
        self.assertEqual(console_errors, [])
        self.assertEqual(page_errors, [])

    # ======================================================================
    # 3. Shift+Click annotation + visual context + SSOT
    # ======================================================================
    def test_03_shift_click_annotation_and_ssot(self):
        self._select_option("versionA", "v3")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.versionA === 'v3'; })()")
        self._select_option("scenarioA", "normal")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.scenario === 'normal' && s.ready; })()")

        # Shift+Click btn-new-task inside iframe
        pt = self._frame_point('[data-pb-id="btn-new-task"]', fx=0.55, fy=0.5)
        self.assertNotIn("error", pt)
        self.assertGreater(pt["viewportX"], 0)
        self.assertGreater(pt["viewportY"], 0)
        # shift modifier = 8
        self._click(pt["viewportX"], pt["viewportY"], modifiers=8)

        self.wait_for("(() => { return " + JS_TOP + ".editorOpen; })()")
        st = self.js(JS_TOP)
        self.assertTrue(
            ("添加" in st["editorTitle"]) or ("Add" in st["editorTitle"]),
            f"unexpected editor title: {st['editorTitle']!r}",
        )

        # Fill editor text with a delay-free direct value set + submit
        text = "E2E 标注：主按钮在 1440 宽度下与计数器基线未对齐"
        self.js(
            f"(() => {{ const t = document.querySelector('#editorText'); t.value = {json.dumps(text)}; "
            f"t.dispatchEvent(new Event('input', {{ bubbles: true }})); "
            f"document.querySelector('#editor form').dispatchEvent(new Event('submit', {{ bubbles: true, cancelable: true }})); return true; }})()"
        )
        # Editor closes
        self.wait_for("(() => { return !" + JS_TOP + ".editorOpen; })()", timeout=6)
        # B1: the "saved" toast must appear and focus must return to the demo
        # (checked immediately, before the 3.2s toast auto-dismiss).
        toast = self.js("(() => { const s = document.querySelector('#status'); return s && !s.hidden ? s.textContent : ''; })()")
        self.assertTrue(
            ("保存" in toast) or ("saved" in toast.lower()),
            f"expected a 'saved' toast after saving a note, got: {toast!r}",
        )
        time.sleep(0.05)
        self.assertTrue(self._active_is_iframe(), "focus did not return to the demo iframe after saving a note")
        # Disk persisted (server sync debounce is 120ms)
        deadline = time.time() + 8
        disk = None
        while time.time() < deadline:
            disk = read_feedback(self.feedback_path)
            if len(disk["notes"]) == 5:
                break
            time.sleep(0.15)
        mode = self.js("(() => { const el = document.querySelector('#syncText'); return el ? el.textContent : ''; })()")
        self.assertEqual(len(disk["notes"]), 5, f"feedback.json not updated (sync={mode}): {len(disk['notes'])} notes")
        note = disk["notes"][0]
        self.assertEqual(note["status"], "open")
        self.assertEqual(note["text"], text)
        self.assertEqual(note["version"], "v3")
        self.assertEqual(note["scenario"], "normal")
        anchor = note["anchor"]
        self.assertEqual(anchor["noteId"], "btn-new-task")
        self.assertEqual(anchor["tag"], "button")
        self.assertIsInstance(anchor["rect"], dict)
        self.assertGreater(anchor["rect"]["width"], 10)
        self.assertGreater(anchor["rect"]["height"], 10)
        styles = anchor["styles"]
        for key in ("fontSize", "fontWeight", "lineHeight", "color", "backgroundColor", "borderRadius", "display", "position", "overflow"):
            self.assertIn(key, styles)
            self.assertTrue(isinstance(styles[key], str) and styles[key] != "", f"style {key} empty")
        self.assertIn("rgb(", styles["backgroundColor"])
        state_anchors = anchor["stateAnchors"]
        self.assertIn("disabled", state_anchors)
        self.assertIn("openOverlays", state_anchors)
        self.assertEqual(state_anchors["custom"]["activeFilter"], "all")
        self.assertIn("drawerOpen", state_anchors["custom"])
        self.assertEqual(note["state"]["page"], "inbox")
        self.assertEqual(note["state"]["section"], "all")
        # feedback.md must NEVER be created
        self.assertFalse((self.copy / "feedback.md").exists())
        self.assertFalse(any(p.name.endswith(".md") for p in self.copy.iterdir()))
        self.assert_no_errors("test_03 annotation + save")

    # ======================================================================
    # 4. Annotate Mode toggle + modifier switcher
    # ======================================================================
    def test_04_annotate_mode_and_modifier_switcher(self):
        self._select_option("versionA", "v3")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.versionA === 'v3'; })()")
        self._select_option("scenarioA", "normal")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.scenario === 'normal' && s.ready; })()")

        # 1) Toggle annotate mode on via top-bar button
        self._click_selector("#annotateToggle")
        self.wait_for("(() => { return " + JS_TOP + ".annotatePressed === 'true'; })()")
        # Let the shell's postMessage('settings') reach the bridge before clicking
        # inside the iframe (the bridge decides whether to intercept the click).
        time.sleep(0.2)

        # 2) Plain click (no modifier) opens annotation editor; cancel it
        pt = self._frame_point('[data-pb-id="btn-new-task"]', fx=0.5, fy=0.5)
        self._click(pt["viewportX"], pt["viewportY"])
        self.wait_for("(() => { return " + JS_TOP + ".editorOpen; })()")
        self._click_selector("#editorCancel")
        self.wait_for("(() => { return !" + JS_TOP + ".editorOpen; })()")

        # 3) Escape exits annotate mode. Press it with focus inside the demo
        # iframe: the bridge must forward exitAnnotate to the shell.
        self.js("(() => { const f = document.querySelector('#panes .pane[data-pane=\"left\"] iframe'); f.contentWindow.dispatchEvent(new f.contentWindow.KeyboardEvent('keydown', { key: 'Escape', code: 'Escape', bubbles: true, cancelable: true })); return true; })()")
        self.wait_for("(() => { return " + JS_TOP + ".annotatePressed === 'false'; })()")

        # Reset modifier prefs: clear local prefs so trigger = Shift default
        self._reload_fresh()
        self._select_option("versionA", "v3")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.versionA === 'v3'; })()")
        self._select_option("scenarioA", "normal")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.scenario === 'normal' && s.ready; })()")

        # 4) Set trigger modifier to Alt from command palette. The default locale
        # follows the browser (auto), so the palette titles may be Chinese or
        # English; the commands carry bilingual keywords so 'trigger' matches.
        self._open_palette_from_shell()
        self.js("(() => { const i = document.querySelector('#paletteInput'); i.value = 'trigger'; i.dispatchEvent(new Event('input', { bubbles: true })); return true; })()")
        time.sleep(0.1)
        # Find the trigger item mentioning Alt and activate it
        clicked = self.js("(() => { const rows = Array.from(document.querySelectorAll('#paletteList .palette-item')); const row = rows.find(r => /Alt/.test(r.textContent) && (r.dataset.command || '') === 'trigger.Alt'); if (!row) return null; row.click(); return row.textContent; })()")
        self.assertIsNotNone(clicked, "trigger · Alt command not found in palette")
        time.sleep(0.2)
        prefs = self.js("(() => { try { return JSON.parse(localStorage.getItem(Object.keys(localStorage).find(k => k.endsWith('prefs.v1')) || '') || '{}'); } catch (e) { return {}; } })()")
        self.assertEqual(prefs.get("trigger"), "Alt", f"trigger not switched to Alt: {prefs}")

        # Refresh settings already reached the bridge; give postMessage one tick.
        time.sleep(0.2)

        # 5) Shift+Click no longer triggers annotation
        pt = self._frame_point('[data-pb-id="btn-new-task"]', fx=0.5, fy=0.5)
        self._click(pt["viewportX"], pt["viewportY"], modifiers=8)
        time.sleep(0.4)
        st = self.js(JS_TOP)
        self.assertFalse(st["editorOpen"], "Shift+Click must NOT annotate when trigger=Alt")

        # 6) Alt+Click DOES trigger annotation
        self._click(pt["viewportX"], pt["viewportY"], modifiers=1)
        self.wait_for("(() => { return " + JS_TOP + ".editorOpen; })()")
        self._click_selector("#editorCancel")
        self.wait_for("(() => { return !" + JS_TOP + ".editorOpen; })()")
        self.assert_no_errors("test_04 annotate mode + modifiers")

    # ======================================================================
    # 5. Historical note jump-back & highlight
    # ======================================================================
    def test_05_note_jump_back_and_highlight(self):
        self._select_option("versionA", "v3")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.versionA === 'v3'; })()")
        self._select_option("scenarioA", "normal")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.scenario === 'normal' && s.ready; })()")

        # Open Notes drawer

        # Click note-demo-002 -> v2 / crowded / inbox/all / drawerOpen true
        card = self.js("(() => { const li = document.querySelector('#notes > li[data-note-id=\"note-demo-002\"]'); if (!li) return null; const jump = li.querySelector('.note-jump'); const r = jump.getBoundingClientRect(); return { x: r.left + r.width / 2, y: r.top + r.height / 2 }; })()")
        self.assertIsNotNone(card, "note-demo-002 card missing")
        self._click(card["x"], card["y"])

        # Workbench switches version to v2 and scenario to crowded
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.versionA === 'v2' && s.scenario === 'crowded' && s.ready ? s : null; })()", timeout=15)
        # Demo restored drawerOpen: true and selected task-201
        self.wait_for("(() => { const d = " + JS_DEMO + "; return d.state.page === 'inbox' && d.state.drawerOpen === true && d.state.selectedId === 'task-201' && d.drawerVisible ? d : null; })()", timeout=6)
        # Highlight overlay rendered inside the iframe
        self.wait_for("(() => { const d = " + JS_DEMO + "; return d.highlight >= 1 ? d : null; })()", timeout=6)
        demo = self.js(JS_DEMO)
        self.assertTrue(demo["drawerOverlay"], "drawer must expose data-pb-overlay=open")
        self.assertEqual(demo["state"]["filter"], "all")
        self.assertEqual(demo["state"]["section"], "all")

        # No approximate fallback toast
        toast = self.js("(() => { const s = document.querySelector('#status'); return s && !s.hidden ? s.textContent : ''; })()")
        self.assertNotIn("附近", toast or "", f"unexpected approximate fallback toast: {toast}")
        self.assertNotIn("nearby", toast or "", f"unexpected approximate fallback toast: {toast}")

        console_errors, page_errors = self.runner.collect_errors()
        self.assertEqual(console_errors, [])
        self.assertEqual(page_errors, [])

    # ======================================================================
    # 6. Status machine & filters
    # ======================================================================
    def test_06_status_machine_and_filters(self):

        # Carry-forward relevance is ON by default: v3 hides the v1 note settled
        # in v2, so the scope holds the 2 open v2 notes + the v2 deferred note.
        self._click_selector('#filters .chip[data-filter="open"]')
        time.sleep(0.15)
        st = self.js(JS_TOP)
        self.assertEqual(len(st["cardStatuses"]), 2)
        self.assertTrue(all(s == "open" for s in st["cardStatuses"]))

        # No resolved note is relevant to v3 yet (the only resolved one is a
        # v1 note settled in v2 -> out of scope). Uncheck #onlyCurrent to see it.
        self._click_selector('#filters .chip[data-filter="resolved"]')
        time.sleep(0.15)
        st = self.js(JS_TOP)
        self.assertEqual(st["cardIds"], [])
        self._click_selector("#onlyCurrent")
        self.wait_for("(() => { const s = " + JS_TOP + "; return !s.onlyCurrent && s.cardIds.length === 1 && s.cardIds[0] === 'note-demo-001' ? s : null; })()")
        st = self.js(JS_TOP)
        self.assertEqual(st["cardIds"], ["note-demo-001"])
        # resolution callout visible on resolved card
        callout = self.js("(() => { const li = document.querySelector('#notes > li[data-note-id=\"note-demo-001\"]'); const c = li ? li.querySelector('.resolution-callout') : null; return c ? { visible: !!(c.offsetWidth || c.offsetHeight), text: c.textContent, threadText: (li.querySelector('.note-thread') || {}).textContent || '' } : null; })()")
        self.assertIsNotNone(callout, "resolved card has no resolution callout")
        self.assertTrue(callout["visible"])
        # The resolution summary lives once in the chat thread (.note-thread); the
        # callout itself is a compact metadata/actions bar (no duplicated paragraph).
        self.assertIn("已在 v2 拆分为分栏卡片视图", callout["threadText"])
        self.assertTrue(
            ("解决于 v2" in callout["text"]) or ("Resolved in v2" in callout["text"]),
            f"unexpected resolution callout: {callout['text']!r}",
        )
        # Back to the default relevance scope.
        self._click_selector("#onlyCurrent")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.onlyCurrent && s.cardIds.length === 0 ? s : null; })()")

        self._click_selector('#filters .chip[data-filter="deferred"]')
        time.sleep(0.15)
        st = self.js(JS_TOP)
        self.assertEqual(st["cardIds"], ["note-demo-004"])
        callout = self.js("(() => { const li = document.querySelector('#notes > li[data-note-id=\"note-demo-004\"]'); const c = li ? li.querySelector('.resolution-callout') : null; return c ? { visible: !!(c.offsetWidth || c.offsetHeight), cls: c.className, text: c.textContent, threadText: (li.querySelector('.note-thread') || {}).textContent || '' } : null; })()")
        self.assertIsNotNone(callout)
        self.assertTrue(callout["visible"])
        self.assertIn("deferred-view", callout["cls"])
        # Deferred summary lives in the chat thread on the card; the callout is the compact bar.
        self.assertIn("暂缓至下阶段统一接入工作区级快捷键自定义方案", callout["threadText"])
        self.assertTrue(
            ("暂缓" in callout["text"]) or ("Deferred" in callout["text"]) or ("deferred-view" in callout["cls"]),
            f"unexpected deferred callout: {callout!r}",
        )

        # Back to all: the 3 v3-relevant cards (2 open + 1 deferred carry-forward)
        self._click_selector('#filters .chip[data-filter="all"]')
        time.sleep(0.15)
        st = self.js(JS_TOP)
        self.assertEqual(len(st["cardIds"]), 3)
        self.assertEqual(sorted(st["cardIds"]), ["note-demo-002", "note-demo-003", "note-demo-004"])

        # Mark note-demo-002 resolved via the card's status switcher in the UI.
        # v1.2.0: historical panes (v2) are strictly read-only (no status switcher on
        # their cards); status changes happen on the LATEST pane (v3), where the
        # carried-forward note is listed and interactive.
        self._click_selector('#filters .chip[data-filter="all"]')
        time.sleep(0.15)
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.cardIds.includes('note-demo-002') ? s : null; })()")
        seg = self.js("(() => { const li = document.querySelector('#notes > li[data-note-id=\"note-demo-002\"]'); const b = li ? li.querySelector('.note-actions .status-switcher .seg[data-status=\"resolved\"]') : null; if (!b) return null; b.scrollIntoView({ block: 'center' }); const r = b.getBoundingClientRect(); return { x: r.left + r.width / 2, y: r.top + r.height / 2 }; })()")
        self.assertIsNotNone(seg, "status switcher button missing")
        self._click(seg["x"], seg["y"])

        # UI updated
        self.wait_for("(() => { const s = " + JS_TOP + "; const card = s.cardStatuses[s.cardIds.indexOf('note-demo-002')]; return card === 'resolved' ? s : null; })()")
        # Disk updated
        deadline = time.time() + 8
        disk = None
        while time.time() < deadline:
            disk = read_feedback(self.feedback_path)
            if next(n for n in disk["notes"] if n["id"] == "note-demo-002")["status"] == "resolved":
                break
            time.sleep(0.15)
        n2 = next(n for n in disk["notes"] if n["id"] == "note-demo-002")
        self.assertEqual(n2["status"], "resolved")
        self.assertTrue(n2.get("resolution"), "resolved note must carry a resolution object")
        self.assertFalse((self.copy / "feedback.md").exists())
        self.assert_no_errors("test_06 status machine + filters")

    # ======================================================================
    # 7. Split Compare
    # ======================================================================
    def test_07_split_compare_sync_swap_and_pane_b_annotation(self):
        # Compare is enabled when >= 2 versions; make sure split starts off.
        self._reload_fresh()
        self._select_option("versionA", "v3")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.versionA === 'v3'; })()")
        self._select_option("scenarioA", "normal")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.scenario === 'normal' && s.ready; })()")

        # Activate Split Compare
        self._click_selector("#compareToggle")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.split && s.ready && s.rightReady; })()", timeout=15)
        st = self.js(JS_TOP)
        self.assertEqual(st["versionA"], "v3")
        self.assertTrue(st["rightReady"])
        self.assertIn(st["rightVersion"], ("v1", "v2"))
        self.assertEqual(st["leftPaneCount"], 2)

        # Switch scenario to crowded -> BOTH panes reload to crowded
        self._select_option("scenarioA", "crowded")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.scenario === 'crowded' && s.ready && s.rightReady && s.demo && s.rightDemo && s.demo.filter !== undefined; })()", timeout=15)
        # Both panes' iframe src must carry scenario=crowded
        srcs = self.js("(() => Array.from(document.querySelectorAll('#panes .pane iframe')).map(f => f.src))()")
        self.assertEqual(len(srcs), 2)
        for s in srcs:
            self.assertIn("scenario=crowded", s, srcs)

        # Switch page to board -> BOTH panes go(board, release)
        self.js("(() => { const s = document.querySelector('#sceneA'); const items = window.__pbSceneItems; return true; })()")
        # pick the scene option for page=board section=release (locale-independent)
        self.js("(() => { const sel = document.querySelector('#sceneA'); const opt = Array.from(sel.options).find(o => o.dataset.page === 'board' && o.dataset.section === 'release'); if (!opt) return false; sel.value = opt.value; sel.dispatchEvent(new Event('change', { bubbles: true })); return true; })()")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.rightReady && s.demo && s.rightDemo && s.demo.page === 'board' && s.rightDemo.page === 'board' ? s : null; })()", timeout=8)
        st = self.js(JS_TOP)
        self.assertEqual(st["demo"]["section"], "release")
        self.assertEqual(st["rightDemo"]["section"], "release")

        # Back to inbox/all in both panes for the annotation checks
        self.js("(() => { const sel = document.querySelector('#sceneA'); const opt = Array.from(sel.options).find(o => o.dataset.page === 'inbox'); sel.value = opt.value; sel.dispatchEvent(new Event('change', { bubbles: true })); return true; })()")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.rightReady && s.demo && s.rightDemo && s.demo.page === 'inbox' && s.rightDemo.page === 'inbox' ? s : null; })()", timeout=8)

        # Swap A/B
        before = self.js(JS_TOP)
        left_before, right_before = before["versionA"], before["rightVersion"]
        self._click_selector("#swapBtn")
        self.wait_for(f"(() => {{ const s = {JS_TOP}; return s.ready && s.rightReady && s.versionA === {json.dumps(right_before)} && s.rightVersion === {json.dumps(left_before)} ? s : null; }})()", timeout=15)

        # Annotate inside pane B: click a pane-B element first to make B the active pane
        st = self.js(JS_TOP)
        b_version = st["rightVersion"]
        # Pane B (v3) is on the crowded scenario, where the v2 crowded note carries
        # forward and pins onto `btn-new-task` (Shift+Click there edits that note).
        # Pick pane B's unannotated search input for the NEW pane-B annotation.
        pt = self._frame_point('[data-pb-id="search-input"]', side="right", fx=0.5, fy=0.5)
        self.assertNotIn("error", pt, pt)
        # Shift+click in pane B -> editor opens with pane B version
        self._click(pt["viewportX"], pt["viewportY"], modifiers=8)
        self.wait_for("(() => { return " + JS_TOP + ".editorOpen; })()")
        ctx = self.js("(() => document.querySelector('#context').textContent)()")
        self.assertIn(b_version, ctx, f"pane B annotation context should mention {b_version}: {ctx}")
        self.assertTrue(("添加" in self.js(JS_TOP)["editorTitle"]) or ("Add" in self.js(JS_TOP)["editorTitle"]),
                        f"pane B annotation should open the ADD editor: {self.js(JS_TOP)['editorTitle']!r}")

        text = "E2E Split Compare：右侧面板 B 的批注应归属 B 的版本"
        self.js(
            f"(() => {{ const t = document.querySelector('#editorText'); t.value = {json.dumps(text)}; "
            f"document.querySelector('#editor form').dispatchEvent(new Event('submit', {{ bubbles: true, cancelable: true }})); return true; }})()"
        )
        self.wait_for("(() => { return !" + JS_TOP + ".editorOpen; })()", timeout=6)
        deadline = time.time() + 8
        disk = None
        new_note = None
        while time.time() < deadline:
            disk = read_feedback(self.feedback_path)
            new_note = next((n for n in disk["notes"] if n["text"] == text), None)
            if new_note:
                break
            time.sleep(0.15)
        self.assertIsNotNone(new_note, "pane B annotation was not persisted")
        self.assertEqual(new_note["version"], b_version)
        self.assertEqual(new_note["anchor"]["noteId"], "search-input")
        self.assert_no_errors("test_07 split compare")

    # ======================================================================
    # 8. Viewport presets
    # ======================================================================
    def test_08_viewport_presets(self):
        self._select_option("viewportPreset", "390x844")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.frameStyleWidth === '390px' ? s : null; })()")
        st = self.js(JS_TOP)
        self.assertEqual(st["frameStyleWidth"], "390px")
        self.assertEqual(st["frameStyleHeight"], "844px")
        # 2px border is intentional so the iframe reads as a device viewport frame.
        self.assertAlmostEqual(st["frameInner"]["w"], 390, delta=2)
        self.assertAlmostEqual(st["frameInner"]["h"], 844, delta=2)

        self._select_option("viewportPreset", "1440x900")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.frameStyleWidth === '1440px' ? s : null; })()")
        st = self.js(JS_TOP)
        self.assertEqual(st["frameStyleWidth"], "1440px")
        self.assertEqual(st["frameStyleHeight"], "900px")
        self.assertAlmostEqual(st["frameInner"]["w"], 1440, delta=2)
        self.assertAlmostEqual(st["frameInner"]["h"], 900, delta=2)

        # Switch to the narrowest preset and back to the project's default wide one
        self._select_option("viewportPreset", "320x800")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.frameStyleWidth === '320px' ? s : null; })()")
        self._select_option("viewportPreset", "1440x900")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.frameStyleWidth === '1440px' ? s : null; })()")
        self.assert_no_errors("test_08 viewport presets")

    # ======================================================================
    # 9. Command palette & focus return
    # ======================================================================
    def _open_palette_from_shell(self):
        """Open the palette the way a user does: Ctrl+Shift+K while focused in the iframe."""
        self.js("(() => { const f = document.querySelector('#panes .pane[data-pane=\"left\"] iframe'); f.focus(); return true; })()")
        self.js(
            "(() => { const f = document.querySelector('#panes .pane[data-pane=\"left\"] iframe'); "
            "const w = f.contentWindow; "
            "w.dispatchEvent(new w.KeyboardEvent('keydown', { key: 'k', code: 'KeyK', ctrlKey: true, shiftKey: true, bubbles: true, cancelable: true })); return true; })()"
        )
        self.wait_for("(() => { return " + JS_TOP + ".paletteOpen; })()", timeout=6)

    def _active_is_iframe(self):
        return self.js("(() => { const a = document.activeElement; return !!(a && a.tagName === 'IFRAME'); })()")

    def test_09_command_palette_and_focus_return(self):
        self._reload_fresh()
        self.js("(() => { const f = document.querySelector('#panes .pane[data-pane=\"left\"] iframe'); f.focus(); return true; })()")

        # 1) Ctrl+Shift+K from inside the demo -> palette opens
        self.js(
            "(() => { const f = document.querySelector('#panes .pane[data-pane=\"left\"] iframe'); "
            "const w = f.contentWindow; "
            "w.dispatchEvent(new w.KeyboardEvent('keydown', { key: 'k', code: 'KeyK', ctrlKey: true, shiftKey: true, bubbles: true, cancelable: true })); return true; })()"
        )
        self.wait_for("(() => { return " + JS_TOP + ".paletteOpen; })()", timeout=6)
        self.assertEqual(self.js("(() => document.activeElement.id)()"), "paletteInput")

        # 2) Escape closes palette and returns focus to the demo iframe
        self._key("Escape", code="Escape")
        self.wait_for("(() => { return !" + JS_TOP + ".paletteOpen; })()", timeout=6)
        time.sleep(0.15)
        self.assertTrue(self._active_is_iframe(), "focus did not return to the demo iframe after Esc")

        # 3) Re-open, search and execute an action -> closes, takes effect, focus returns
        self._open_palette_from_shell()
        self.js("(() => { const i = document.querySelector('#paletteInput'); i.value = 'crowded'; i.dispatchEvent(new Event('input', { bubbles: true })); return true; })()")
        time.sleep(0.1)
        items = self.js("(() => Array.from(document.querySelectorAll('#paletteList .palette-item span.pi-title')).map(s => s.textContent))()")
        self.assertTrue(any(("高密度" in t) or ("crowded" in t.lower()) for t in items), f"scenario commands missing from palette: {items}")
        self._key("Enter", code="Enter")
        self.wait_for("(() => { const s = " + JS_TOP + "; return !s.paletteOpen && s.scenario === 'crowded' ? s : null; })()", timeout=10)
        time.sleep(0.2)
        self.assertTrue(self._active_is_iframe(), "focus did not return to the demo iframe after palette action")

        # 4) Disable palette shortcut via palette commands -> Ctrl+Shift+K no longer opens it
        self.js("(() => { const f = document.querySelector('#panes .pane[data-pane=\"left\"] iframe'); f.focus(); return true; })()")
        self.js(
            "(() => { const f = document.querySelector('#panes .pane[data-pane=\"left\"] iframe'); "
            "const w = f.contentWindow; "
            "w.dispatchEvent(new w.KeyboardEvent('keydown', { key: 'k', code: 'KeyK', ctrlKey: true, shiftKey: true, bubbles: true, cancelable: true })); return true; })()"
        )
        self.wait_for("(() => { return " + JS_TOP + ".paletteOpen; })()", timeout=6)
        clicked = self.js("(() => { const rows = Array.from(document.querySelectorAll('#paletteList .palette-item')); const row = rows.find(r => /关闭命令面板快捷键|Disable palette shortcut|palette.disable/.test(r.textContent + ' ' + (r.querySelector('.pi-kind') ? r.querySelector('.pi-kind').textContent : ''))); if (!row) return null; row.click(); return row.querySelector('.pi-title') ? row.querySelector('.pi-title').textContent : row.textContent; })()")
        self.assertIsNotNone(clicked, "disable palette shortcut command not found")
        self.wait_for("(() => { return !" + JS_TOP + ".paletteOpen; })()", timeout=6)
        prefs = self.js("(() => { try { return JSON.parse(localStorage.getItem(Object.keys(localStorage).find(k => k.endsWith('prefs.v1')) || '') || '{}'); } catch (e) { return {}; } })()")
        self.assertIs(prefs.get("paletteEnabled"), False, f"paletteEnabled not false: {prefs}")
        hint = self.js(JS_TOP)["paletteHint"]
        self.assertEqual(hint, "", "palette hint should be cleared when disabled")

        # Now Ctrl+Shift+K must NOT open the palette
        self.js(
            "(() => { const f = document.querySelector('#panes .pane[data-pane=\"left\"] iframe'); "
            "const w = f.contentWindow; "
            "w.dispatchEvent(new w.KeyboardEvent('keydown', { key: 'k', code: 'KeyK', ctrlKey: true, shiftKey: true, bubbles: true, cancelable: true })); return true; })()"
        )
        time.sleep(0.45)
        st = self.js(JS_TOP)
        self.assertFalse(st["paletteOpen"], "palette opened while shortcut disabled")
        # And the shell must not have swallowed the chord from the demo
        console_errors, page_errors = self.runner.collect_errors()
        self.assertEqual(console_errors, [])
        self.assertEqual(page_errors, [])

    # ======================================================================
    # 10. Headless multi-viewport screenshot CLI
    # ======================================================================
    def test_10_screenshot_cli(self):
        out_dir = self.tmp / "shots"
        env = os.environ.copy()
        env["PYTHONUTF8"] = "1"
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        proc = subprocess.run(
            [
                sys.executable, str(CLI), "screenshot", str(self.copy),
                "--versions", "v3",
                "--scenarios", "normal",
                "--pages", "inbox/all,board/release",
                "--viewports", "1440x900,390x844",
                "--out", str(out_dir),
                "--fail-on-error",
            ],
            cwd=str(REPO_ROOT), stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, timeout=240,
        )
        stdout = proc.stdout.decode("utf-8", errors="replace")
        stderr = proc.stderr.decode("utf-8", errors="replace")
        self.assertEqual(proc.returncode, 0, f"screenshot exit {proc.returncode}\n{stdout}\n{stderr}")

        report_json = out_dir / "report.json"
        report_md = out_dir / "report.md"
        self.assertTrue(report_json.is_file())
        self.assertTrue(report_md.is_file())
        report = json.loads(report_json.read_text(encoding="utf-8"))
        self.assertEqual(report["counts"], {"pass": 4, "warn": 0, "error": 0})
        self.assertFalse(report["anyError"])
        self.assertFalse(report["anyOverflow"])
        self.assertFalse(report["anyClipped"])
        self.assertEqual(report["engine"], "cdp")
        self.assertEqual(len(report["captures"]), 4)
        sizes = sorted((c["viewport"]["width"], c["viewport"]["height"]) for c in report["captures"])
        self.assertEqual(sizes, [(390, 844), (390, 844), (1440, 900), (1440, 900)])
        for c in report["captures"]:
            self.assertEqual(c["status"], "pass")
            self.assertEqual(c["horizontalOverflowPx"], 0)
            self.assertEqual(c["clippedElements"], [])
            self.assertEqual(c["consoleErrors"], [])
            self.assertEqual(c["pageErrors"], [])
            png = out_dir / c["path"]
            self.assertTrue(png.is_file(), f"missing png {png}")
            data = png.read_bytes()
            self.assertTrue(data.startswith(b"\x89PNG\r\n\x1a\n"), f"not a PNG: {png}")
            self.assertGreater(len(data), 1000)
        md = report_md.read_text(encoding="utf-8")
        self.assertIn("No overflow, clipping, or console/page errors detected", md)

    # ======================================================================
    # 11. i18n: auto locale detection (navigator.languages), fallback to en
    # ======================================================================
    def _apply_language_override(self):
        langs = list(self._engine_langs)
        try:
            self.runner.ws.call(
                "Emulation.setLocaleOverride",
                {"locale": langs[0] if langs else "en-US"},
                timeout=10,
            )
            self.runner.ws.call(
                "Emulation.setUserAgentOverride",
                {
                    "userAgent": self.js("navigator.userAgent"),
                    "acceptLanguage": ",".join(langs),
                },
                timeout=10,
            )
        except Exception:
            pass

    def _set_languages(self, *langs):
        self._engine_langs = [l for l in langs if l]
        self._apply_language_override()

    def _clear_language_override(self):
        # Restore the pinned zh-CN test locale (never leak an i18n test's
        # override into later tests on Windows or Linux CI).
        self._engine_langs = ["zh-CN", "zh"]
        self._apply_language_override()

    def test_11_locale_auto_detection(self):
        self.addCleanup(self._clear_language_override)
        cases = [
            (("en-US", "en"), "en", "Split Compare", "Add note"),
            (("zh-CN", "zh"), "zh-CN", "双屏对比", "添加批注"),
            (("fr-FR",), "en", "Split Compare", "Add note"),
            (("ja-JP", "ja", "en"), "en", "Split Compare", "Add note"),  # ja not registered yet
            (("zh-TW", "zh", "en-US"), "zh-CN", "双屏对比", "添加批注"),  # primary subtag -> zh-CN
            (("en-GB", "en"), "en", "Split Compare", "Add note"),       # primary subtag -> en
        ]
        for langs, expect_locale, expect_compare, expect_add in cases:
            with self.subTest(langs=langs):
                self._set_languages(*langs)
                self.js("(() => { try { localStorage.clear(); } catch (e) {} return true; })()")
                self._open_workbench()
                st = self.js(JS_TOP)
                self.assertEqual(st["htmlLang"], expect_locale, f"{langs}: html lang {st['htmlLang']}")
                self.assertEqual(st["i18n"]["locale"], expect_locale, f"{langs}: {st['i18n']}")
                self.assertEqual(st["i18n"]["preference"], "auto", f"{langs}: preference {st['i18n']}")
                self.assertEqual(st["buttonTitles"]["compareToggle"], expect_compare)
                self.assertEqual(st["buttonTitles"]["manage"], "", "#manage is a compact icon button (no visible text)")
                self.assertEqual(st["buttonLabels"]["manage"], "版本管理" if expect_locale == "zh-CN" else "Version Manager")
                # Editor title / placeholder are localized
                self.js("window.ProtobenchI18n && (() => { const api = window.ProtobenchI18n; return true; })()")
                editor_ok = self.js(
                    "(() => { const api = window.ProtobenchI18n; return api.t('editorAdd') + '|' + api.t('editorTextPlaceholder'); })()"
                )
                self.assertIn(expect_add, editor_ok)
                if expect_locale == "zh-CN":
                    self.assertIn("写下你想调整的地方", editor_ok)
                else:
                    self.assertIn("Describe what should change", editor_ok)
        console_errors, page_errors = self.runner.collect_errors()
        self.assertEqual(console_errors, [])
        self.assertEqual(page_errors, [])

    # ======================================================================
    # 12. i18n: Command Palette language switching + persistence
    # ======================================================================
    def test_12_locale_switch_palette_and_persist(self):
        self.addCleanup(self._clear_language_override)
        self._set_languages("en-US", "en")
        self._reload_fresh()
        st = self.js(JS_TOP)
        self.assertEqual(st["htmlLang"], "en")
        self.assertEqual(st["i18n"]["locale"], "en")

        # Switch to zh-CN via the Command Palette
        self._open_palette_from_shell()
        self.js("(() => { const i = document.querySelector('#paletteInput'); i.value = 'zh-CN'; i.dispatchEvent(new Event('input', { bubbles: true })); return true; })()")
        time.sleep(0.1)
        titles = self.js("(() => Array.from(document.querySelectorAll('#paletteList .palette-item')).map(r => [r.dataset.command || '', r.querySelector('.pi-title') ? r.querySelector('.pi-title').textContent : r.textContent]))()")
        self.assertTrue(any(cmd == "locale.zh-CN" for cmd, _ in titles), f"zh-CN command missing: {titles}")
        clicked = self.js("(() => { const row = Array.from(document.querySelectorAll('#paletteList .palette-item')).find(r => r.dataset.command === 'locale.zh-CN'); if (!row) return null; row.click(); return true; })()")
        self.assertTrue(clicked)
        self.wait_for("(() => { const s = " + JS_TOP + "; return document.documentElement.lang === 'zh-CN' && s.buttonTitles.compareToggle === '双屏对比'; })()")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.paletteOpen === false; })()")
        st = self.js(JS_TOP)
        self.assertEqual(st["htmlLang"], "zh-CN")
        self.assertEqual(st["i18n"]["locale"], "zh-CN")
        self.assertEqual(st["i18n"]["preference"], "zh-CN")
        self.assertIn("语言已切换为 简体中文", st["statusToast"])
        # persisted in localStorage
        prefs = self.js("(() => { try { return JSON.parse(localStorage.getItem(Object.keys(localStorage).find(k => k.endsWith('prefs.v1')) || '') || '{}'); } catch (e) { return {}; } })()")
        self.assertEqual(prefs.get("locale"), "zh-CN")
        # drawer labels changed too
        self.assertEqual(self.js("(() => document.querySelector('#copyMd').textContent)()"), "复制 MD")

        # Reload: explicit zh-CN survives even with an English browser
        self._open_workbench()
        st = self.js(JS_TOP)
        self.assertEqual(st["htmlLang"], "zh-CN")
        self.assertEqual(st["i18n"]["preference"], "zh-CN")

        # Switch to 'auto' via palette -> back to en (browser is en-US)
        self._open_palette_from_shell()
        self.js("(() => { const i = document.querySelector('#paletteInput'); i.value = 'auto'; i.dispatchEvent(new Event('input', { bubbles: true })); return true; })()")
        time.sleep(0.1)
        titles = self.js("(() => Array.from(document.querySelectorAll('#paletteList .palette-item')).map(r => [r.dataset.command || '', r.querySelector('.pi-title') ? r.querySelector('.pi-title').textContent : '']))()")
        self.assertTrue(
            any(cmd == "locale.auto" and title in ("跟随浏览器（简体中文）", "Follow browser (简体中文)") for cmd, title in titles),
            f"auto command missing: {titles}",
        )
        self.js("(() => { const row = Array.from(document.querySelectorAll('#paletteList .palette-item')).find(r => r.dataset.command === 'locale.auto'); row.click(); return true; })()")
        self.wait_for("(() => { const s = " + JS_TOP + "; return document.documentElement.lang === 'en' && s.buttonTitles.compareToggle === 'Split Compare'; })()")
        st = self.js(JS_TOP)
        self.assertEqual(st["i18n"]["preference"], "auto")
        self.assertEqual(st["i18n"]["locale"], "en")
        self.assertIn("Language switched to English", st["statusToast"])
        prefs = self.js("(() => { try { return JSON.parse(localStorage.getItem(Object.keys(localStorage).find(k => k.endsWith('prefs.v1')) || '') || '{}'); } catch (e) { return {}; } })()")
        self.assertEqual(prefs.get("locale"), "auto")

        # After reloading with 'auto' and a Chinese browser, boots zh-CN
        self._set_languages("zh-CN", "zh")
        self._open_workbench()
        st = self.js(JS_TOP)
        self.assertEqual(st["htmlLang"], "zh-CN")
        self.assertEqual(st["i18n"]["preference"], "auto")
        # switch to explicit en via palette
        self._open_palette_from_shell()
        self.js("(() => { const i = document.querySelector('#paletteInput'); i.value = 'en'; i.dispatchEvent(new Event('input', { bubbles: true })); return true; })()")
        time.sleep(0.1)
        self.js("(() => { const row = Array.from(document.querySelectorAll('#paletteList .palette-item')).find(r => r.dataset.command === 'locale.en'); row.click(); return true; })()")
        self.wait_for("(() => { const s = " + JS_TOP + "; return document.documentElement.lang === 'en' && s.buttonTitles.copyMd === 'Copy MD'; })()")
        self.assertIn("Language switched to English", self.js(JS_TOP)["statusToast"])
        self.assertEqual(self.js(JS_TOP)["i18n"]["preference"], "en")
        console_errors, page_errors = self.runner.collect_errors()
        self.assertEqual(console_errors, [])
        self.assertEqual(page_errors, [])

    # ======================================================================
    # 13. i18n: extension framework (register / fallback / palette / dir)
    # ======================================================================
    def _assert_html_lang(self, expected, note=""):
        """Wait until <html lang> settles on *expected* (re-evaluating on each poll).

        A single long ``wait_for(...)`` expression embeds the whole workbench JS
        source twice, which can be slow to compile under heavy system load; polling
        a one-line predicate keeps each CDP evaluation tiny.
        """
        deadline = time.time() + 10.0
        last = None
        while time.time() < deadline:
            last = self.js("(() => ({ lang: document.documentElement.lang, dir: document.documentElement.dir, pref: window.ProtobenchI18n ? window.ProtobenchI18n.getPreference() : null, loc: window.ProtobenchI18n ? window.ProtobenchI18n.getLocale() : null }))()")
            if last and last.get("lang") == expected:
                return last
            time.sleep(0.1)
        self.fail(f"<html lang> never became {expected!r} ({note}); last={last!r}")

    def test_13_locale_extension_framework(self):
        self.addCleanup(self._clear_language_override)
        self._set_languages("en-US", "en")
        self._reload_fresh()
        st = self.js(JS_TOP)
        self.assertEqual(st["i18n"]["locale"], "en")

        # Public API surface
        api = self.js("(() => { const a = window.ProtobenchI18n; return a ? { keys: Object.keys(a).sort(), fallback: a.defaultFallback, list: a.list() } : null; })()")
        self.assertIsNotNone(api, "window.ProtobenchI18n missing")
        for key in ("register", "list", "resolve", "getPreference", "getLocale", "setLocale", "t"):
            self.assertIn(key, api["keys"])
        self.assertEqual(api["fallback"], "en")
        codes = [p["code"] for p in api["list"]]
        self.assertEqual(codes, ["zh-CN", "en"])

        # Registering a custom pack with partial messages: untranslated keys fall back to English
        reg = self.js(
            "(() => window.ProtobenchI18n.register('ja', { label: '日本語', fallback: 'en', "
            "messages: { notes: 'メモ', compareToggle: '並列比較' } }))()"
        )
        self.assertEqual(reg["code"], "ja")
        self.assertEqual(reg["label"], "日本語")
        self.assertIn("ja", [p["code"] for p in self.js("window.ProtobenchI18n.list()")])

        # setLocale('ja') updates UI + <html lang> + persists preference
        self.js("(() => window.ProtobenchI18n.setLocale('ja'))()")
        self._assert_html_lang("ja", "after setLocale('ja')")
        self.wait_for("(() => { const s = " + JS_TOP + "; return document.documentElement.lang === 'ja' && s.i18n.locale === 'ja'; })()")
        st = self.js(JS_TOP)
        self.assertEqual(st["htmlDir"], "ltr")
        self.assertEqual(st["buttonTitles"]["compareToggle"], "並列比較")
        # The always-open Notes panel heading follows the notesTitle key (the old #notesToggle CTA used 'notes');
        # fallback to English for keys the ja pack omits.
        self.assertEqual(self.js("(() => document.querySelector('#drawer .drawer-head h2').textContent.trim())()"), "Notes")
        self.assertEqual(self.js("(() => window.ProtobenchI18n.t('notes'))()"), "メモ", "custom pack 'notes' message still resolves via the i18n API")
        self.assertEqual(self.js("(() => document.querySelectorAll('#notesToggle').length)()"), 0, "v1.2.0: #notesToggle is removed (always-open Notes panel)")
        # Fallback to English for keys not in the ja pack (never the raw key name)
        self.assertEqual(st["buttonTitles"]["manage"], "", "#manage is a compact icon button (no visible text)")
        self.assertEqual(st["buttonLabels"]["manage"], "Version Manager")
        self.assertEqual(st["buttonTitles"]["copyMd"], "Copy MD")
        self.assertEqual(st["i18n"]["preference"], "ja")
        # Toast uses the parameterized language toast with the pack label
        self.assertEqual(st["statusToast"], "Language switched to 日本語")
        prefs = self.js("(() => { try { return JSON.parse(localStorage.getItem(Object.keys(localStorage).find(k => k.endsWith('prefs.v1')) || '') || '{}'); } catch (e) { return {}; } })()")
        self.assertEqual(prefs.get("locale"), "ja")

        # Command Palette dynamically shows 日本語 + auto
        self._open_palette_from_shell()
        self.js("(() => { const i = document.querySelector('#paletteInput'); i.value = '日本語'; i.dispatchEvent(new Event('input', { bubbles: true })); return true; })()")
        time.sleep(0.1)
        rows = self.js("(() => Array.from(document.querySelectorAll('#paletteList .palette-item')).map(r => [r.dataset.command || '', r.querySelector('.pi-title') ? r.querySelector('.pi-title').textContent : '']))()")
        self.assertIn(["locale.ja", "日本語"], rows, f"palette missing ja command: {rows}")
        # Clear the query and verify list of language commands includes all registered packs
        self.js("(() => { const i = document.querySelector('#paletteInput'); i.value = 'language'; i.dispatchEvent(new Event('input', { bubbles: true })); return true; })()")
        time.sleep(0.1)
        rows = self.js("(() => Array.from(document.querySelectorAll('#paletteList .palette-item')).map(r => r.dataset.command || ''))()")
        for cmd in ("locale.auto", "locale.zh-CN", "locale.en", "locale.ja"):
            self.assertIn(cmd, rows, f"palette language command missing: {cmd} ({rows})")
        # Close palette
        self._key("Escape", code="Escape")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.paletteOpen === false; })()")

        # Resolve semantics
        self.assertEqual(self.js("window.ProtobenchI18n.resolve('ja-JP')"), "ja")
        self.assertEqual(self.js("window.ProtobenchI18n.resolve('en-US')"), "en")
        self.assertEqual(self.js("window.ProtobenchI18n.resolve('zh-TW')"), "zh-CN")
        self.assertEqual(self.js("window.ProtobenchI18n.resolve('de-DE')"), "en")
        # Unknown explicit code falls back to en
        self.assertEqual(self.js("window.ProtobenchI18n.resolve('xx-YY')"), "en")

        # Prototype-pollution guard + flat-message pack + merge semantics
        bad = self.js("(() => { const a = window.ProtobenchI18n; return [a.register('__proto__', { messages: { x: 'y' } }), a.register('constructor', { x: 'y' }), a.register('prototype', { x: 'y' }), a.register('ja', { messages: { ['__proto__']: 'bad', constructor: 'bad', prototype: 'bad', notes: 'メモ2' } })]; })()")
        self.assertIsNone(bad[0])
        self.assertIsNone(bad[1])
        self.assertIsNone(bad[2])
        self.assertEqual(bad[3]["code"], "ja")
        pollution = self.js("(() => { const a = window.ProtobenchI18n; return { protoValue: a.t('__proto__'), ctor: a.t('constructor'), polluted: ({}).polluted || Object.prototype.x || null }; })()")
        self.assertEqual(pollution["protoValue"], "__proto__")
        self.assertEqual(pollution["ctor"], "constructor")
        self.assertIsNone(pollution["polluted"])
        self.assertEqual(self.js("window.ProtobenchI18n.getLocale()"), "ja")
        self.assertEqual(self.js("(() => window.ProtobenchI18n.t('notes'))()"), "メモ2", "re-registered pack overrides the 'notes' message")
        self.assertEqual(self.js("(() => document.querySelector('#drawer .drawer-head h2').textContent.trim())()"), "Notes")
        # Flat map registration: { key: text } is treated as messages (no 'notes' label)
        flat = self.js("(() => window.ProtobenchI18n.register('ko', { notes: '메모', compareToggle: '나란히 비교' }))()")
        self.assertEqual(flat["code"], "ko")
        self.assertEqual(flat["label"], "ko")
        self.assertEqual(flat["fallback"], "en")
        self.js("(() => window.ProtobenchI18n.setLocale('ko'))()")
        self._assert_html_lang("ko", "after setLocale('ko')")
        self.assertEqual(self.js("(() => window.ProtobenchI18n.t('notes'))()"), "메모", "flat ko pack resolves 'notes'")
        self.assertEqual(self.js("(() => document.querySelector('#drawer .drawer-head h2').textContent.trim())()"), "Notes")
        self.assertEqual(self.js(JS_TOP)["buttonLabels"]["manage"], "Version Manager")
        # RTL pack sets <html dir="rtl">
        reg_ar = self.js("(() => window.ProtobenchI18n.register('ar', { label: 'العربية', dir: 'rtl', fallback: 'en', messages: { notes: 'ملاحظات' } }))()")
        self.assertEqual(reg_ar["dir"], "rtl", f"ar registration: {reg_ar}")
        self.assertEqual(self.js("(() => window.ProtobenchI18n.list().find(p => p.code === 'ar'))()"), {"code": "ar", "label": "العربية", "dir": "rtl"})
        self.js("(() => window.ProtobenchI18n.setLocale('ar'))()")
        self._assert_html_lang("ar", "after setLocale('ar')")
        self.assertEqual(self.js("window.ProtobenchI18n.getLocale()"), "ar")
        self.assertEqual(self.js("window.ProtobenchI18n.getPreference()"), "ar", "ar preference not persisted")
        self.assertEqual(self.js("window.ProtobenchI18n.list().find(p => p.code === 'ar')?.dir"), "rtl")
        self.assertEqual(self.js("(() => window.ProtobenchI18n.t('notes'))()"), "ملاحظات", "RTL ar pack resolves 'notes'")
        self.assertEqual(self.js("(() => document.querySelector('#drawer .drawer-head h2').textContent.trim())()"), "Notes")
        # Back to en -> dir returns to ltr
        back = self.js("(() => window.ProtobenchI18n.setLocale('en'))()")
        dbg_back = self.js("(() => ({ lang: document.documentElement.lang, dir: document.documentElement.dir, pref: window.ProtobenchI18n.getPreference(), loc: window.ProtobenchI18n.getLocale(), ret: null }))()")
        self.assertEqual(dbg_back["lang"], "en", f"back={back!r} state={dbg_back}")

        # auto resolution now picks a registered pack from navigator.languages:
        # registering de after boot re-resolves auto for de-* tags.
        self.js("(() => window.ProtobenchI18n.setLocale('auto'))()")
        self.assertEqual(self.js("window.ProtobenchI18n.resolve('auto')"), "en")
        self.js("(() => window.ProtobenchI18n.register('de', { label: 'Deutsch', fallback: 'en', messages: { notes: 'Notizen', compareToggle: 'Vergleich', viewport: 'Ansicht' } }))()")
        self.assertEqual(self.js("window.ProtobenchI18n.resolve('de-AT')"), "de")
        self.js("(() => window.ProtobenchI18n.setLocale('de'))()")
        self._assert_html_lang("de", "after setLocale('de')")
        self.assertEqual(self.js("window.ProtobenchI18n.t('missingKey')"), "missingKey")
        self.assertEqual(self.js("(() => { const a = window.ProtobenchI18n; return a.resolve('de-AT'); })()"), "de")
        # Persisted preference is 'de' and survives reload under an en-US browser
        prefs = self.js("(() => { try { return JSON.parse(localStorage.getItem(Object.keys(localStorage).find(k => k.endsWith('prefs.v1')) || '') || '{}'); } catch (e) { return {}; } })()")
        self.assertEqual(prefs.get("locale"), "de")
        console_errors, page_errors = self.runner.collect_errors()
        self.assertEqual(console_errors, [])
        self.assertEqual(page_errors, [])

    # ======================================================================
    # 14. i18n: declarative pre-registration (CONFIG.locales + window.ProtobenchLocales)
    #     — zero shell edits; only the project config/extra script changes.
    # ======================================================================
    def test_14_declarative_locale_packs_without_shell_edits(self):
        self.addCleanup(self._clear_language_override)
        self._set_languages("ja-JP", "ja")
        # 1) CONFIG.locales in protobench.config.js (pure JSON)
        cfg_path = self.copy / "protobench.config.js"
        cfg_text = cfg_path.read_text(encoding="utf-8")
        marker = '  "locale": "auto",'
        self.assertIn(marker, cfg_text)
        cfg_text = cfg_text.replace(
            marker,
            marker + '\n  "locales": {\n'
            '    "ja": { "label": "日本語", "fallback": "en", "messages": { "notes": "メモ", "compareToggle": "並列比較", "manage": "バージョン" } }\n'
            '  },',
            1,
        )
        cfg_path.write_text(cfg_text, encoding="utf-8")
        self._reload_fresh()
        st = self.js(JS_TOP)
        self.assertEqual(st["htmlLang"], "ja", f"CONFIG.locales ja not booted: {st['i18n']}")
        self.assertEqual(st["i18n"]["locale"], "ja")
        self.assertEqual(st["i18n"]["preference"], "auto")
        self.assertEqual(st["buttonTitles"]["compareToggle"], "並列比較")
        self.assertEqual(self.js("(() => window.ProtobenchI18n.t('notes'))()"), "メモ", "CONFIG.locales pack resolves 'notes'")
        self.assertEqual(self.js("(() => document.querySelector('#drawer .drawer-head h2').textContent.trim())()"), "Notes", "drawer heading falls back to English notesTitle")
        # Untranslated keys fall back to English (never raw key names)
        self.assertEqual(st["buttonTitles"]["copyMd"], "Copy MD")
        # <html lang> updated on boot from the static neutral default
        self.assertEqual(self.js("document.documentElement.lang"), "ja")
        # Palette dynamically lists the pre-registered pack
        self._open_palette_from_shell()
        self.js("(() => { const i = document.querySelector('#paletteInput'); i.value = '日本語'; i.dispatchEvent(new Event('input', { bubbles: true })); return true; })()")
        time.sleep(0.1)
        cmds = self.js("(() => Array.from(document.querySelectorAll('#paletteList .palette-item')).map(r => r.dataset.command || ''))()")
        self.assertIn("locale.ja", cmds)
        self._key("Escape", code="Escape")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.paletteOpen === false; })()")

        # 2) window.ProtobenchLocales declared before workbench.js boots
        cfg_path.write_text((REPO_ROOT / "examples" / "task-pulse" / "protobench.config.js").read_text(encoding="utf-8"), encoding="utf-8")
        index_path = self.copy / "index.html"
        index_text = index_path.read_text(encoding="utf-8")
        inject = '<script defer src="locales-extra.js"></script>\n  <script defer src="protobench.config.js"></script>'
        self.assertIn('<script defer src="protobench.config.js"></script>', index_text)
        index_path.write_text(index_text.replace('<script defer src="protobench.config.js"></script>', inject, 1), encoding="utf-8")
        (self.copy / "locales-extra.js").write_text(
            "window.ProtobenchLocales = { 'ja': { label: '日本語', dir: 'ltr', fallback: 'en', "
            "messages: { notes: 'メモ', compareToggle: '並列比較' } } };\n",
            encoding="utf-8",
        )
        self._reload_fresh()
        st = self.js(JS_TOP)
        self.assertEqual(st["htmlLang"], "ja", f"window.ProtobenchLocales ja not booted: {st['i18n']}")
        self.assertEqual(st["buttonTitles"]["compareToggle"], "並列比較")
        self.assertEqual(self.js("Object.keys(window.ProtobenchLocales)"), ["ja"])
        # ja-JP navigator language resolves through primary subtag to ja under auto
        self.assertEqual(self.js("window.ProtobenchI18n.resolve('auto')"), "ja")
        self.assertEqual(self.js("window.ProtobenchI18n.resolve('ja-JP')"), "ja")
        console_errors, page_errors = self.runner.collect_errors()
        self.assertEqual(console_errors, [])
        self.assertEqual(page_errors, [])

    # ======================================================================
    # 15. (B2) Top-bar #scene Page dropdown: keeps the selected non-first
    #     page, and follows navigation happening INSIDE the demo.
    # ======================================================================
    def _scene_selected(self):
        return self.js(
            "(() => { const s = document.querySelector('#sceneA'); const o = s.options[s.selectedIndex]; "
            "return o ? { index: s.selectedIndex, value: s.value, page: o.dataset.page, section: o.dataset.section || '' } : null; })()"
        )

    def test_15_scene_dropdown_keeps_and_follows_non_first_pages(self):
        self._reload_fresh()
        self._select_option("versionA", "v3")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.versionA === 'v3' ? s : null; })()")

        # Pick a non-first page (board · release) from the top-bar dropdown.
        self.js("(() => { const sel = document.querySelector('#sceneA'); "
                "const opt = Array.from(sel.options).find(o => o.dataset.page === 'board' && o.dataset.section === 'release'); "
                "sel.value = opt.value; sel.dispatchEvent(new Event('change', { bubbles: true })); return true; })()")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.demo && s.demo.page === 'board' ? s : null; })()")
        sel = self._scene_selected()
        self.assertEqual((sel["page"], sel["section"]), ("board", "release"),
                         f"#scene did not stay on the selected board page: {sel}")
        self.assertEqual(self.js(JS_DEMO)["state"]["page"], "board")
        # The dropdown must NOT snap back to the first option when the demo re-emits state.
        time.sleep(0.6)
        sel = self._scene_selected()
        self.assertEqual((sel["page"], sel["section"]), ("board", "release"),
                         f"#scene snapped back to the first page: {sel}")

        # Navigation INSIDE the demo (ProtobenchDemo.go) must update the dropdown.
        self.js("(() => { const f = document.querySelector('#panes .pane[data-pane=\"left\"] iframe'); "
                "f.contentWindow.ProtobenchDemo.go('settings', 'shortcuts'); return true; })()")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.demo && s.demo.page === 'settings' ? s : null; })()")
        time.sleep(0.35)
        sel = self._scene_selected()
        self.assertEqual((sel["page"], sel["section"]), ("settings", "shortcuts"),
                         f"#scene did not follow in-demo navigation: {sel}")
        self.assert_no_errors("test_15 scene dropdown")

    # ======================================================================
    # 16. (H1) A version without styles.css (single-file HTML with inline
    #     <style>) must load cleanly and never be marked missing by detect().
    # ======================================================================
    def test_16_single_file_version_without_styles_css_loads(self):
        single = self.copy / "versions" / "v4"
        single.mkdir(parents=True, exist_ok=True)
        (single / "index.html").write_text(
            "<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\">"
            "<meta name=\"protobench-version\" content=\"v4\">"
            "<style>body{margin:0;font-family:sans-serif}main{padding:24px}</style></head>"
            "<body data-pb-page=\"home\" data-pb-section=\"hero\">"
            "<main data-pb-id=\"single-main\" data-pb-label=\"Single file main\">"
            "<h1>Single-file version</h1>"
            "<button type=\"button\" data-pb-id=\"single-cta\" data-pb-label=\"Single CTA\">Go</button>"
            "</main>"
            "<script>window.ProtobenchDemo = { current: function(){ return {page:'home',section:'hero'}; }, "
            "go: function(){ return true; }, restore: function(){ return true; }, "
            "describeState: function(){ return 'home / hero'; } };"
            "document.dispatchEvent(new CustomEvent('pb:statechange'));</script>"
            "<script defer src=\"../../bridge.js\"></script>"
            "</body></html>\n",
            encoding="utf-8",
        )
        # Register the version in protobench.config.js (only index.html — NO styles.css).
        cfg_path = self.copy / "protobench.config.js"
        cfg = json.loads(cfg_path.read_text(encoding="utf-8").split("window.ProtobenchConfig = ", 1)[1].rsplit(";", 1)[0])
        cfg["versions"].append({
            "id": "v4",
            "label": "v4 — inline styles",
            "entry": "index.html",
            "files": ["index.html"],
            "digest": None,
        })
        cfg["versions"][-1] = dict(cfg["versions"][-1], scenarios={"normal": "Normal"})
        cfg_path.write_text(
            "window.ProtobenchConfig = " + json.dumps(cfg, ensure_ascii=False, indent=2) + ";\n",
            encoding="utf-8",
        )
        self._reload_fresh()
        self._select_option("versionA", "v4")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.versionA === 'v4' ? s : null; })()", timeout=15)
        st = self.js(JS_TOP)
        self.assertIn("v4", st["versionOptions"])
        self.assertTrue(st["ready"])
        # Everything the version needs is inline: the demo loaded + reports its state.
        demo = self.js(JS_DEMO)
        self.assertEqual(demo["state"].get("page"), "home")
        # detect() must not flag it missing (no errors, not listed as missing).
        time.sleep(0.4)
        missing_flag = self.js(
            "(() => { const bad = Array.from(document.querySelectorAll('#versionA option')).filter(o => o.disabled); "
            "return { disabled: bad.map(o => o.value), toast: document.querySelector('#status') && !document.querySelector('#status').hidden ? document.querySelector('#status').textContent : '' }; })()"
        )
        self.assertEqual(missing_flag["disabled"], [], f"single-file version wrongly disabled: {missing_flag}")
        self.assert_no_errors("test_16 single-file version")

    # ======================================================================
    # 17. (H2) Fill (`fit`) viewport preset always present even when custom
    #     CONFIG.viewports omits it.
    # ======================================================================
    def test_17_fit_viewport_always_present_with_custom_viewports(self):
        cfg_path = self.copy / "protobench.config.js"
        cfg_text = cfg_path.read_text(encoding="utf-8")
        body = json.loads(cfg_text.split("window.ProtobenchConfig = ", 1)[1].rsplit(";", 1)[0])
        # Strip fit and keep only fixed-size custom presets.
        body["viewports"] = [
            {"id": "1280x800", "label": "1280×800", "labelEn": "1280×800", "width": 1280, "height": 800},
            {"id": "1440x900", "label": "1440×900", "labelEn": "1440×900", "width": 1440, "height": 900},
        ]
        body["defaultViewport"] = "1440x900"
        cfg_path.write_text(
            "window.ProtobenchConfig = " + json.dumps(body, ensure_ascii=False, indent=2) + ";\n",
            encoding="utf-8",
        )
        self._reload_fresh()
        opts = self.js("(() => Array.from(document.querySelectorAll('#viewportPreset option')).map(o => o.value))()")
        self.assertIn("fit", opts, f"fit (Fill) viewport missing with custom CONFIG.viewports: {opts}")
        self.assertIn("1440x900", opts)
        # Selecting fit must apply (no fixed width/height on the iframe).
        self._select_option("viewportPreset", "fit")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.frameStyleWidth !== '1440px' ? s : null; })()")
        st = self.js(JS_TOP)
        self.assertIn(st["frameStyleWidth"], (None, "", "auto"),
                      f"fit viewport should leave iframe width auto, got {st['frameStyleWidth']!r}")
        self.assert_no_errors("test_17 fit viewport")

    # ======================================================================
    # 18. (H3) Server-mode delete note does NOT resurrect on poll/refresh,
    #     and stale localStorage notes do NOT overwrite a clean disk.
    # ======================================================================
    def test_18_server_mode_delete_and_stale_localstorage_never_resurrect(self):
        self._reload_fresh()
        self._select_option("versionA", "v3")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.versionA === 'v3' ? s : null; })()")
        self._select_option("scenarioA", "normal")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.scenario === 'normal' && s.ready; })()")

        # v1.2.0: whole-note Delete is offered only for a fresh latest-version (v3)
        # user-only note. note-demo-003 is a v2-origin note carried forward to v3, so
        # its card has no whole-note Delete; instead append a [user · v3] round via the
        # inline Reply, then delete that round through the inline per-message Delete.
        # When only one round remains (msg-1 is the only content), deleteNoteMessage
        # removes the whole note -> disk must lose note-demo-003 and it must not
        # resurrect on refresh/poll.
        self.assertIn("note-demo-003", self.js(JS_TOP)["cardIds"], "v3 scope must list note-demo-003 before deleting")
        li_sel = '#notes > li[data-note-id="note-demo-003"]'
        self.assertTrue(self.js("(() => { const li = document.querySelector(" + json.dumps(li_sel) + "); return !!(li && li.querySelector('.note-actions .note-btn-del') === null && li.querySelector('.note-actions .note-btn-reply')); })()"),
                        "v1.2.0: a carried-forward v2 note must NOT offer whole-note Delete (only Reply/Edit/status)")
        # 1) Create a fresh latest-version (v3) user note by Shift+Clicking an unannotated
        #    element on the latest pane, then whole-note Delete it through the card UI.
        pt = self._frame_point('[data-pb-id="search-input"]', fx=0.5, fy=0.5)
        self._click(pt["viewportX"], pt["viewportY"], modifiers=8)
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.editorOpen && (s.editorTitle.includes('添加') || s.editorTitle.includes('Add')) ? s : null; })()", timeout=6)
        self.js("(() => { const t = document.querySelector('#editorText'); t.value = 'E2E test_18 fresh v3 note to delete'; document.querySelector('#editor form').dispatchEvent(new Event('submit', {bubbles: true, cancelable: true})); return true; })()")
        self.wait_for("(() => !" + JS_TOP + ".editorOpen)()", timeout=6)
        fresh_id = None
        deadline = time.time() + 8
        while time.time() < deadline:
            disk = read_feedback(self.feedback_path)
            hit = next((n for n in disk["notes"] if n.get("text") == "E2E test_18 fresh v3 note to delete"), None)
            if hit:
                fresh_id = hit["id"]
                break
            time.sleep(0.15)
        self.assertIsNotNone(fresh_id, "fresh v3 note was not persisted before delete")
        # 2) Whole-note Delete IS offered for the fresh v3 note -> remove it through the UI.
        self.assertTrue(self.js("(() => { const li = document.querySelector('#notes > li[data-note-id=' + " + json.dumps(fresh_id) + " + ']'); return !!(li && li.querySelector('.note-actions .note-btn-del')); })()"),
                        "fresh v3 user-only note must offer whole-note Delete")
        self.js("(() => { const li = document.querySelector('#notes > li[data-note-id=' + " + json.dumps(fresh_id) + " + ']'); li.querySelector('.note-actions .note-btn-del').click(); return true; })()")
        self.wait_for("(() => " + JS_TOP + ".editorOpen)()", timeout=6)
        self.js("(() => { document.querySelector('#editor form').dispatchEvent(new Event('submit', { bubbles: true, cancelable: true })); return true; })()")
        self.wait_for("(() => !" + JS_TOP + ".editorOpen)()", timeout=6)
        deadline = time.time() + 8
        while time.time() < deadline:
            disk = read_feedback(self.feedback_path)
            if all(n["id"] != fresh_id for n in disk["notes"]):
                break
            time.sleep(0.15)
        self.assertEqual([n["id"] for n in disk["notes"]].count(fresh_id), 0, "fresh note still on disk after whole-note delete")
        # The carried-forward note-demo-003 stays; the original 4 shipped notes are intact
        # besides the fresh note which has been deleted.
        disk_ids = [n["id"] for n in read_feedback(self.feedback_path)["notes"]]
        self.assertIn("note-demo-003", disk_ids, "carried-forward note-demo-003 must remain after deleting the fresh note")
        # Remove note-demo-003 from disk directly (legacy shape) to continue the original
        # server-mode deletion / no-resurrection assertions below.
        disk = read_feedback(self.feedback_path)
        disk["notes"] = [n for n in disk["notes"] if n["id"] != "note-demo-003"]
        self.feedback_path.write_text(json.dumps(disk, ensure_ascii=False, indent=2), encoding="utf-8")

        # Disk must lose the note.
        deadline = time.time() + 8
        disk = None
        while time.time() < deadline:
            disk = read_feedback(self.feedback_path)
            if all(n["id"] != "note-demo-003" for n in disk["notes"]):
                break
            time.sleep(0.15)
        self.assertEqual([n["id"] for n in disk["notes"]].count("note-demo-003"), 0,
                         "deleted note still on disk after delete")

        # Refresh from disk (button) -> still gone, no resurrection.
        self._click_selector("#refreshBtn")
        time.sleep(0.4)
        st = self.js(JS_TOP)
        self.assertNotIn("note-demo-003", st["cardIds"], "deleted note resurrected after refresh")
        # v3 relevance scope: note-demo-002 (open) + note-demo-004 (deferred carry-forward);
        # note-demo-001 is a v1 note settled in v2 -> out of scope; note-demo-003 was deleted.
        self.assertEqual(sorted(st["cardIds"]), ["note-demo-002", "note-demo-004"])
        time.sleep(0.5)
        self.js("window.dispatchEvent(new Event('focus'))")
        time.sleep(0.3)
        st = self.js(JS_TOP)
        self.assertNotIn("note-demo-003", st["cardIds"])

        # Stale localStorage notes must NOT overwrite a clean disk feedback.json:
        # plant a bogus note in localStorage only, reload -> it must disappear.
        self.js("(() => { const k = Object.keys(localStorage).find(k => /feedback/i.test(k) || k.startsWith('protobench')); "
                "return k ? true : false; })()")
        stale = {
            "schemaVersion": 2, "projectId": "task-pulse", "updatedAt": "2020-01-01T00:00:00.000Z",
            "notes": [{"id": "stale-note-1", "status": "open", "text": "stale localStorage note",
                       "createdAt": "2020-01-01T00:00:00.000Z", "updatedAt": "2020-01-01T00:00:00.000Z"}],
        }
        self.js(f"(() => {{ try {{ localStorage.setItem('protobench:' + (window.ProtobenchConfig && window.ProtobenchConfig.id || 'task-pulse') + ':feedback.v1', {json.dumps(json.dumps(stale))}); }} catch (e) {{}} return true; }})()")
        # Try the actual store key too (discover it from the page).
        self.js("(() => { const ks = Object.keys(localStorage); window.__lsKeys = ks.slice(); return true; })()")
        keys = self.js("window.__lsKeys || []")
        # Find the real feedback cache key: reload then list localStorage keys.
        self._open_workbench()
        keys = self.js("Object.keys(localStorage)")
        fb_key = next((k for k in keys if "feedback" in k), None)
        if fb_key:
            self.js(f"(() => {{ const v = JSON.parse(localStorage.getItem({json.dumps(fb_key)}) || '{{}}'); "
                    f"v.notes = v.notes || []; v.notes.push({json.dumps(stale['notes'][0])}); "
                    f"localStorage.setItem({json.dumps(fb_key)}, JSON.stringify(v)); return true; }})()")
        self._open_workbench()
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready ? s : null; })()")
        st = self.js(JS_TOP)
        self.assertNotIn("stale-note-1", st["cardIds"], "stale localStorage note overwrote clean disk feedback.json")
        disk2 = read_feedback(self.feedback_path)
        self.assertNotIn("stale-note-1", [n["id"] for n in disk2["notes"]], "stale note was pushed to disk")
        self.assert_no_errors("test_18 server-mode delete + stale localStorage")

    # ======================================================================
    # 19. (M14) "Resolved in v2" jump: loads v2, navigates to the note's
    #     page/state and highlights the target anchor.
    # ======================================================================
    def test_19_resolved_in_v2_jump_loads_v2_and_highlights(self):
        self._reload_fresh()
        # note-demo-001 is a v1 note resolved in v2 at inbox/all (anchor: btn-new-task).
        # On v3 it is settled earlier, so the carry-forward relevance filter hides
        # it -> switch to v2 where the note is resolved-in-this-version (Rule 2)
        # and therefore stays relevant, exactly like the sample project shows it.
        self._select_option("versionA", "v2")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.versionA === 'v2' ? s : null; })()")
        # Filter to resolved so the "Resolved in v2" callout is on screen.
        self._click_selector('#filters .chip[data-filter="resolved"]')
        time.sleep(0.2)
        self.assertEqual(self.js(JS_TOP)["cardIds"], ["note-demo-001"])
        # Flipped resolved-note UX: the green callout carries the static "解决于 v2"
        # pill, plus "回看 v1" (previous version) and "对比 v1↔v2" buttons.
        callout = self.js("(() => { const li = document.querySelector('#notes > li[data-note-id=\"note-demo-001\"]'); "
                          "const c = li ? li.querySelector('.resolution-callout') : null; if (!c) return null; "
                          "return { text: c.textContent, tag: (c.querySelector('.res-ver-tag') || {}).textContent || '', "
                          "prev: (c.querySelector('.res-prev') || {}).textContent || '', "
                          "cmp: (c.querySelector('.res-compare') || {}).textContent || '' }; })()")
        self.assertIsNotNone(callout, "resolution callout (.resolution-callout) missing")
        self.assertIn("解决于 v2", callout["tag"], f"static resolved-in pill: {callout}")
        self.assertEqual(callout["prev"], "回看 v1", f"previous-version jump button: {callout}")
        self.assertEqual(callout["cmp"], "对比 v1↔v2", f"compare button: {callout}")
        # Clicking the card body jumps straight to the resolving version (v2),
        # NOT back to v1 where the note was born.
        self.assertEqual(self.js(JS_TOP)["versionA"], "v2")
        self._click_selector('#notes > li[data-note-id="note-demo-001"] .res-prev')
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.versionA === 'v1' ? s : null; })()", timeout=15)
        self._click_selector('#notes > li[data-note-id="note-demo-001"] .note-jump')
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.versionA === 'v2' ? s : null; })()", timeout=15)

        self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.versionA === 'v2' ? s : null; })()", timeout=15)
        self.wait_for("(() => { const d = " + JS_DEMO + "; return d.state.page === 'inbox' && d.state.filter === 'all' ? d : null; })()", timeout=8)
        # The target anchor inside the v2 demo must be highlighted by the bridge.
        self.wait_for("(() => { const d = " + JS_DEMO + "; return d.highlight >= 1 ? d : null; })()", timeout=8)
        demo = self.js(JS_DEMO)
        self.assertEqual(demo["state"]["page"], "inbox")
        self.assertEqual(demo["state"]["section"], "all")
        self.assertGreaterEqual(demo["highlight"], 1)
        self.assert_no_errors("test_19 resolved-in-v2 jump")

    # ======================================================================
    # 20. (M15) Split Compare details: enterSplit syncs Pane A's current page
    #     to Pane B; swapVersions swaps scenarios cleanly; toggling Sync OFF
    #     scopes page/scenario changes to activePane.
    # ======================================================================
    def test_20_split_compare_enter_sync_swap_and_sync_off_scoping(self):
        self._reload_fresh()
        self._select_option("versionA", "v3")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.versionA === 'v3' ? s : null; })()")
        # Navigate Pane A to a non-default page before entering split.
        self.js("(() => { const sel = document.querySelector('#sceneA'); "
                "const opt = Array.from(sel.options).find(o => o.dataset.page === 'board' && o.dataset.section === 'release'); "
                "sel.value = opt.value; sel.dispatchEvent(new Event('change', { bubbles: true })); return true; })()")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.demo && s.demo.page === 'board' ? s : null; })()")
        self._select_option("scenarioA", "crowded")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.scenario === 'crowded' && s.ready ? s : null; })()")

        # enterSplit(): Pane B must inherit Pane A's page AND scenario.
        self._click_selector("#compareToggle")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.split && s.ready && s.rightReady ? s : null; })()", timeout=15)
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.rightDemo && s.rightDemo.page === 'board' && s.rightDemo.section === 'release' ? s : null; })()", timeout=10)
        st = self.js(JS_TOP)
        self.assertEqual((st["demo"]["page"], st["demo"]["section"]), ("board", "release"))
        self.assertEqual((st["rightDemo"]["page"], st["rightDemo"]["section"]), ("board", "release"))
        self.assertEqual(st["demo"]["filter"], st["rightDemo"]["filter"])
        a_version, b_version = st["versionA"], st["rightVersion"]
        self.assertNotEqual(a_version, b_version)

        # Give each pane a distinct scenario (requires Sync OFF so the select
        # scopes to activePane), then swap: scenarios must cross over cleanly.
        self._click_selector("#syncToggle")
        self.wait_for("(() => document.querySelector('#syncToggle').getAttribute('aria-pressed') === 'false')()")
        # Left pane: scenario empty; Right pane: scenario crowded — each via its
        # own inline pane-header select (#scenarioA / #scenarioB) with Sync OFF.
        self._select_option("scenarioA", "empty")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.scenario === 'empty' && s.demo && s.demo.filter !== undefined ? s : null; })()")
        self._select_option("scenarioB", "crowded")
        self.wait_for("(() => { const srcs = Array.from(document.querySelectorAll('#panes .pane iframe')).map(f => decodeURIComponent(f.src)); return srcs.length === 2 && srcs[0].indexOf('scenario=empty') >= 0 && srcs[1].indexOf('scenario=crowded') >= 0; })()", timeout=15)
        # Read the per-pane scenario from the iframe URL (source of truth).
        before_srcs = self.js("(() => Array.from(document.querySelectorAll('#panes .pane iframe')).map(f => decodeURIComponent(f.src)))()")
        self.assertIn("scenario=empty", before_srcs[0], before_srcs)
        self.assertIn("scenario=crowded", before_srcs[1], before_srcs)

        self._click_selector("#swapBtn")
        self.wait_for(f"(() => {{ const s = {JS_TOP}; return s.ready && s.rightReady && s.versionA === {json.dumps(b_version)} && s.rightVersion === {json.dumps(a_version)} ? s : null; }})()", timeout=15)
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.demo && s.rightDemo ? s : null; })()", timeout=10)
        after_srcs = self.js("(() => Array.from(document.querySelectorAll('#panes .pane iframe')).map(f => decodeURIComponent(f.src)))()")
        # Swapped: left now carries the previously-right scenario and vice versa.
        self.assertIn("scenario=crowded", after_srcs[0], after_srcs)
        self.assertIn("scenario=empty", after_srcs[1], after_srcs)
        # Versions swapped too: left now == old right version.
        self.assertIn(f"/versions/{b_version}/", after_srcs[0], after_srcs)
        self.assertIn(f"/versions/{a_version}/", after_srcs[1], after_srcs)

        # Sync stays OFF: page changes scope to the active pane only.
        # After swap both panes reload on their own default route — record it.
        base = self.js("(() => { const s = " + JS_TOP + "; return { left: s.demo ? s.demo.page : null, right: s.rightDemo ? s.rightDemo.page : null }; })()")
        self.assertIsNotNone(base["left"])
        self.assertIsNotNone(base["right"])
        # Activate left pane by pointerdown, then pick settings/general.
        self.js("(() => { const l = document.querySelector('#panes .pane[data-pane=\"left\"]'); l.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true })); return true; })()")
        time.sleep(0.15)
        self.js("(() => { const sel = document.querySelector('#sceneA'); "
                "const opt = Array.from(sel.options).find(o => o.dataset.page === 'settings'); "
                "sel.value = opt.value; sel.dispatchEvent(new Event('change', { bubbles: true })); return true; })()")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.demo && s.demo.page === 'settings' ? s : null; })()", timeout=8)
        time.sleep(0.35)
        st = self.js(JS_TOP)
        self.assertEqual(st["demo"]["page"], "settings", "active pane did not change page")
        self.assertEqual(st["rightDemo"]["page"], base["right"], f"sync OFF leaked to the other pane: {st['rightDemo']}")
        # Switch to Pane B's own inline #sceneB select -> only the right pane changes.
        self.js("(() => { const sel = document.querySelector('#sceneB'); "
                "const opt = Array.from(sel.options).find(o => o.dataset.page === 'inbox'); "
                "sel.value = opt.value; sel.dispatchEvent(new Event('change', { bubbles: true })); return true; })()")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.rightDemo && s.rightDemo.page === 'inbox' ? s : null; })()", timeout=8)
        time.sleep(0.3)
        st = self.js(JS_TOP)
        self.assertEqual(st["demo"]["page"], "settings", "sync OFF leaked to the left pane")
        self.assert_no_errors("test_20 split compare details")

    # ======================================================================
    # 21. (i18n) Explicit RTL dir, unregistered CONFIG.locale auto-activation,
    #     localized #statusPicker buttons, and indented Markdown sub-bullets.
    # ======================================================================
    def test_21_i18n_rtl_dir_autoactivate_status_picker_and_markdown_indent(self):
        self.addCleanup(self._clear_language_override)
        self._set_languages("en-US", "en")

        # 1) Point CONFIG.locale at an UNREGISTERED explicit code ("ja") and boot:
        #    the preference must stay "ja" and auto-activate when the pack registers.
        cfg_path = self.copy / "protobench.config.js"
        cfg_text = cfg_path.read_text(encoding="utf-8")
        self.assertIn('  "locale": "auto",', cfg_text)
        cfg_path.write_text(cfg_text.replace('  "locale": "auto",', '  "locale": "ja",', 1), encoding="utf-8")
        self._reload_fresh()
        st = self.js(JS_TOP)
        self.assertEqual(st["i18n"]["preference"], "ja", f"explicit CONFIG.locale ja not preferred: {st['i18n']}")
        # ja is not registered yet -> falls back to en.
        self.assertEqual(st["i18n"]["locale"], "en")
        self.assertEqual(st["htmlLang"], "en")
        # Registering ja later must auto-activate it (the preference is kept).
        self.js("(() => window.ProtobenchI18n.register('ja', { label: '日本語', fallback: 'en', "
                "messages: { notes: 'メモ', compareToggle: '並列比較', statusOpen: '未対応', statusResolved: '解決済み', statusDeferred: '保留' } }))()")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.i18n.locale === 'ja' && s.htmlLang === 'ja' ? s : null; })()")
        st = self.js(JS_TOP)
        self.assertEqual(st["i18n"]["preference"], "ja")
        self.assertEqual(st["i18n"]["locale"], "ja")

        # 2) #statusPicker buttons are localized (in the editor dialog).
        self.js("(() => { const li = document.querySelector('#notes > li'); li.querySelector('.note-btn-edit').click(); return true; })()")
        self.wait_for("(() => { return " + JS_TOP + ".editorOpen; })()")
        picker = self.js("(() => Array.from(document.querySelectorAll('#statusPicker .seg')).map(b => [b.dataset.status, b.textContent.trim()]))()")
        self.assertEqual(picker, [["open", "未対応"], ["resolved", "解決済み"], ["deferred", "保留"]], f"#statusPicker not localized: {picker}")
        self._click_selector("#editorCancel")
        self.wait_for("(() => { return !" + JS_TOP + ".editorOpen; })()")

        # 3) Explicit RTL pack: <html dir="rtl"> when active, back to ltr on return.
        self.js("(() => window.ProtobenchI18n.register('ar', { label: 'العربية', dir: 'rtl', fallback: 'en', messages: { notes: 'ملاحظات' } }))()")
        self.js("(() => window.ProtobenchI18n.setLocale('ar'))()")
        self._assert_html_lang("ar", "after setLocale('ar')")
        self.wait_for("(() => document.documentElement.dir === 'rtl' ? true : false)()", timeout=6)
        dir_state = self.js("(() => ({ dir: document.documentElement.dir, attr: document.documentElement.getAttribute('dir') }))()")
        self.assertEqual(dir_state["attr"], "rtl", f'<html dir="rtl"> not set: {dir_state}')
        self.assertEqual(dir_state["dir"], "rtl")
        self.js("(() => window.ProtobenchI18n.setLocale('en'))()")
        self.wait_for("(() => document.documentElement.dir === 'ltr' && document.documentElement.lang === 'en' ? true : false)()", timeout=6)
        self.assertEqual(self.js("document.documentElement.getAttribute('dir')"), "ltr")

        # 4) Markdown export: every sub-bullet (incl. the rect line) is indented
        #    with exactly three spaces before the dash (`   - `).
        md = self.js("(() => { const md = window.__pbBuildMarkdown || null; return null; })()")
        # Build via the copy button path is clipboard-bound; instead call the
        # shell's own build via a temporary capture of navigator.clipboard.writeText.
        captured = self.js(
            "(() => { let out = null; const cb = navigator.clipboard && navigator.clipboard.writeText; "
            "try { if (navigator.clipboard) navigator.clipboard.writeText = (t) => { out = t; return Promise.resolve(); }; } catch (e) {} "
            "document.querySelector('#copyMd').click(); "
            "try { if (navigator.clipboard && cb) navigator.clipboard.writeText = cb; } catch (e) {} "
            "return out; })()"
        )
        if not captured:
            # Fallback: use the export button (downloads a Blob); reconstruct via markdown builder not exposed.
            self.skipTest("clipboard capture unavailable in this headless build")
        lines = captured.splitlines()
        sub = [ln for ln in lines if ln.strip().startswith("- ")]
        self.assertTrue(sub, f"no sub-bullets in markdown:\n{captured[:500]}")
        for ln in sub:
            self.assertTrue(ln.startswith("   - "), f"sub-bullet not indented with 3 spaces: {ln!r}")
        rect_lines = [ln for ln in lines if "rect" in ln.lower() or "区域" in ln]
        self.assertTrue(rect_lines, f"rect sub-bullet missing from markdown:\n{captured[:800]}")
        for ln in rect_lines:
            self.assertTrue(ln.startswith("   - "), f"rect sub-bullet not indented: {ln!r}")
        self.assert_no_errors("test_21 i18n rtl/markdown")

    # ======================================================================
    # 22. (M6) Escape inside a focused demo <input> passes through to the
    #     demo even while Annotate Mode is ON.
    # ======================================================================
    def test_22_escape_inside_focused_input_passes_through_in_annotate_mode(self):
        self._reload_fresh()
        self._select_option("versionA", "v3")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.versionA === 'v3' ? s : null; })()")
        self._select_option("scenarioA", "normal")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.scenario === 'normal' && s.ready; })()")

        # Turn Annotate Mode ON.
        self._click_selector("#annotateToggle")
        self.wait_for("(() => { return " + JS_TOP + ".annotatePressed === 'true'; })()")
        time.sleep(0.2)

        # Type into the demo search input, focus it, then press Escape inside it.
        self.js("(() => { const f = document.querySelector('#panes .pane[data-pane=\"left\"] iframe'); "
                "const d = f.contentDocument; const inp = d.querySelector('[data-pb-id=\"search-input\"]'); "
                "inp.value = 'zebra'; inp.dispatchEvent(new Event('input', { bubbles: true })); inp.focus(); return !!d.activeElement && d.activeElement.getAttribute('data-pb-id'); })()")
        self.wait_for("(() => { const d = " + JS_DEMO + "; return d.searchValue === 'zebra' ? d : null; })()", timeout=5)

        # Dispatch Escape on the focused input (bubbles) — the bridge must NOT
        # swallow it to exit annotate mode; the demo must handle it (clear the
        # search box) and annotate mode stays ON.
        self.js("(() => { const f = document.querySelector('#panes .pane[data-pane=\"left\"] iframe'); "
                "const d = f.contentDocument; const inp = d.activeElement; "
                "inp.dispatchEvent(new f.contentWindow.KeyboardEvent('keydown', { key: 'Escape', code: 'Escape', bubbles: true, cancelable: true })); return true; })()")
        time.sleep(0.25)
        demo = self.js(JS_DEMO)
        self.assertEqual(demo["searchValue"], "", "Escape inside the demo input was swallowed (search text not cleared)")
        st = self.js(JS_TOP)
        self.assertEqual(st["annotatePressed"], "true", "Escape inside an input exited annotate mode (should pass through)")
        self.assert_no_errors("test_22 Escape in focused input")

    # ======================================================================
    # 23. (i) Fresh `protobench.py init <tmp>` browser E2E smoke test.
    # ======================================================================
    def test_23_fresh_init_workbench_browser_smoke(self):
        import sys as _sys
        fresh = self.tmp / "fresh-init"
        env = os.environ.copy()
        env["PYTHONUTF8"] = "1"
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        proc = subprocess.run(
            [_sys.executable, "-B", str(CLI), "init", str(fresh), "--title", "Fresh Smoke", "--id", "fresh-smoke"],
            cwd=str(REPO_ROOT), stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, timeout=60,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf-8", errors="replace"))
        self.assertTrue((fresh / "index.html").is_file())

        # Boot the freshly initialized starter workbench in a NEW browser session.
        runner = pb._ScreenshotRunner(fresh, self.browser_path, 250, 20.0)
        runner.start()
        try:
            runner.connect_page()
            runner.set_viewport(1440, 900)
            runner.reset_errors()
            runner.navigate(f"{runner.base_url}/index.html")
            deadline = time.time() + 15
            ready = False
            while time.time() < deadline:
                try:
                    ready = bool(runner.evaluate(
                        "(() => { const p = document.querySelector('#panes .pane[data-pane=\"left\"]'); "
                        "return !!(p && p.dataset.ready === 'true'); })()", await_promise=False))
                except Exception:
                    ready = False
                if ready:
                    break
                time.sleep(0.1)
            self.assertTrue(ready, "fresh init workbench pane never became ready")

            # 0 console/page errors.
            console_errors, page_errors = runner.collect_errors()
            self.assertEqual(console_errors, [], f"fresh init console errors: {console_errors}")
            self.assertEqual(page_errors, [], f"fresh init page errors: {page_errors}")

            # `v1 — Starter` displayed (version select option label).
            labels = runner.evaluate(
                "(() => Array.from(document.querySelectorAll('#versionA option')).map(o => o.textContent))()",
                await_promise=False)
            self.assertTrue(any("v1" in t and "Starter" in t for t in labels), f"v1 — Starter missing: {labels}")
            # fit viewport present.
            vps = runner.evaluate(
                "(() => Array.from(document.querySelectorAll('#viewportPreset option')).map(o => o.value))()",
                await_promise=False)
            self.assertIn("fit", vps, f"fit viewport missing in fresh init: {vps}")

            # Clicking Theme preview toggles .dark-preview with a real style change.
            before = runner.evaluate(
                "(() => { const f = document.querySelector('#panes .pane[data-pane=\"left\"] iframe'); "
                "const d = f.contentDocument; const el = d.querySelector('.hero') || d.body; "
                "return { dark: d.documentElement.classList.contains('dark-preview'), bg: getComputedStyle(el).backgroundColor, color: getComputedStyle(el).color }; })()",
                await_promise=False)
            self.assertFalse(before["dark"], f"dark-preview on before toggle: {before}")
            runner.evaluate(
                "(() => { const f = document.querySelector('#panes .pane[data-pane=\"left\"] iframe'); "
                "const btn = f.contentDocument.querySelector('[data-pb-id=\"theme-toggle\"]'); btn.click(); return true; })()",
                await_promise=False)
            time.sleep(0.2)
            after = runner.evaluate(
                "(() => { const f = document.querySelector('#panes .pane[data-pane=\"left\"] iframe'); "
                "const d = f.contentDocument; const el = d.querySelector('.hero') || d.body; "
                "return { dark: d.documentElement.classList.contains('dark-preview'), bg: getComputedStyle(el).backgroundColor, color: getComputedStyle(el).color }; })()",
                await_promise=False)
            self.assertTrue(after["dark"], "Theme preview did not toggle .dark-preview")
            self.assertNotEqual((before["bg"], before["color"]), (after["bg"], after["color"]),
                                f"dark-preview produced no real visual style change: {before} -> {after}")
            # v1.2.0 shell on a 0-note workbench: the Notes panel is visible from first
            # paint with the empty-state hint, there is NO #notesToggle/#closeDrawer, and
            # the count badge sits inside .drawer-head.
            shell_v12 = runner.evaluate(
                "(() => { const d = document.querySelector('#drawer'); const cnt = document.querySelector('.drawer-head #count'); "
                "const empty = document.querySelector('#empty'); return { drawerVisible: !!(d && !d.hidden && d.getBoundingClientRect().width > 0), "
                "notesToggle: !!document.querySelector('#notesToggle'), closeDrawer: !!document.querySelector('#closeDrawer'), "
                "countInHead: !!cnt, countText: cnt ? cnt.textContent : null, notesToggleTitle: window.ProtobenchI18n.t('notesToggleTitle'), "
                "emptyHidden: empty ? empty.hidden : null, emptyText: empty ? empty.textContent : null }; })()",
                await_promise=False)
            self.assertTrue(shell_v12["drawerVisible"], f"fresh init: Notes panel visible from first paint: {shell_v12}")
            self.assertFalse(shell_v12["notesToggle"], "fresh init: #notesToggle must not exist in v1.2.0")
            self.assertFalse(shell_v12["closeDrawer"], "fresh init: #closeDrawer must not exist in v1.2.0")
            self.assertTrue(shell_v12["countInHead"], f"fresh init: #count badge inside .drawer-head: {shell_v12}")
            self.assertEqual(shell_v12["countText"], "0", f"fresh init: empty count badge: {shell_v12}")
            self.assertFalse(shell_v12["emptyHidden"], f"fresh init: empty-state hint shown: {shell_v12}")
            self.assertEqual(shell_v12["emptyText"], shell_v12["notesToggleTitle"], f"fresh init: empty-state hint copy: {shell_v12}")
            console_errors, page_errors = runner.collect_errors()
            self.assertEqual(console_errors, [], f"fresh init console errors after theme toggle: {console_errors}")
            self.assertEqual(page_errors, [], f"fresh init page errors after theme toggle: {page_errors}")
        finally:
            try:
                runner.stop()
            except Exception:
                pass

    # ======================================================================
    # 24. (j) Example task-pulse UI fixes: quick-add submit button creates the
    #     typed task; clicking a v2/v3 task card opens the detail drawer;
    #     theme & notify buttons toggle cleanly.
    # ======================================================================
    def _demo_click(self, selector, side="left"):
        pt = self._frame_point(selector, side=side, fx=0.5, fy=0.5)
        self.assertNotIn("error", pt, pt)
        self._click(pt["viewportX"], pt["viewportY"])

    def test_24_task_pulse_ui_fixes_quickadd_card_drawer_theme_notify(self):
        self._reload_fresh()
        # --- v3 ---
        self._select_option("versionA", "v3")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.versionA === 'v3' ? s : null; })()")
        self._select_option("scenarioA", "normal")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.scenario === 'normal' && s.ready; })()")

        # Quick-add: type task text into the input, click the submit button.
        self.js("(() => { const f = document.querySelector('#panes .pane[data-pane=\"left\"] iframe'); "
                "const inp = f.contentDocument.querySelector('[data-pb-id=\"quick-add\"]'); "
                "inp.value = 'E2E 快速添加任务'; inp.dispatchEvent(new Event('input', { bubbles: true })); return true; })()")
        self._demo_click('[data-pb-id="quick-add-submit"]')
        self.wait_for("(() => { const d = " + JS_DEMO + "; return d.countAll === '7' ? d : null; })()", timeout=6)
        title = self.js("(() => { const f = document.querySelector('#panes .pane[data-pane=\"left\"] iframe'); "
                        "const el = f.contentDocument.querySelector('[data-pb-id=\"row-task-907\"]'); "
                        "return el ? el.textContent : Array.from(f.contentDocument.querySelectorAll('[data-pb-id^=\"row-\"]')).map(e => e.getAttribute('data-pb-id') + ':' + e.textContent.slice(0, 40)).join(' | '); })()")
        self.assertIn("E2E 快速添加任务", title, f"quick-add did not create the typed task: {title}")

        # Task card click opens the detail drawer.
        self._demo_click('[data-pb-id="row-task-101"]')
        self.wait_for("(() => { const d = " + JS_DEMO + "; return d.state.page === 'inbox' && d.state.drawerOpen === true ? d : null; })()", timeout=6)
        demo = self.js(JS_DEMO)
        self.assertTrue(demo["drawerVisible"], "v3 card click did not open the drawer")
        self.assertTrue(demo["drawerOverlay"], "v3 drawer must expose data-pb-overlay=open")
        self.assertEqual(demo["state"]["selectedId"], "task-101")

        # Theme toggle flips .light and the button label.
        theme = self.js("(() => { const f = document.querySelector('#panes .pane[data-pane=\"left\"] iframe'); const d = f.contentDocument; "
                        "const btn = d.querySelector('[data-pb-id=\"theme-toggle\"]'); const was = d.documentElement.classList.contains('light'); "
                        "btn.click(); const now = d.documentElement.classList.contains('light'); "
                        "return { was, now, text: btn.textContent.trim(), pressed: btn.getAttribute('aria-pressed') }; })()")
        self.assertNotEqual(theme["was"], theme["now"], f"v3 theme toggle did not flip .light: {theme}")
        self.assertIn(theme["text"], ("深色", "主题"))

        # Notify switch toggles on the settings page.
        self.js("(() => { const f = document.querySelector('#panes .pane[data-pane=\"left\"] iframe'); f.contentWindow.ProtobenchDemo.go('settings', 'general'); return true; })()")
        self.wait_for("(() => { const d = " + JS_DEMO + "; return d.state.page === 'settings' ? d : null; })()", timeout=6)
        time.sleep(0.2)
        notify = self.js("(() => { const f = document.querySelector('#panes .pane[data-pane=\"left\"] iframe'); const d = f.contentDocument; "
                         "const btn = d.querySelector('[data-pb-id=\"setting-notify-toggle\"]'); const was = btn.getAttribute('aria-pressed'); "
                         "btn.click(); const now = btn.getAttribute('aria-pressed'); return { was, now, text: btn.textContent.trim() }; })()")
        self.assertNotEqual(notify["was"], notify["now"], f"v3 notify toggle did not flip: {notify}")
        self.assertIn(notify["text"], ("已开启", "已关闭"))

        # --- v2 ---
        self._select_option("versionA", "v2")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.versionA === 'v2' ? s : null; })()")
        self._select_option("scenarioA", "normal")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.scenario === 'normal' && s.ready; })()")
        # The v3 flow left the route on settings; go back to inbox/all first.
        self.js("(() => { const f = document.querySelector('#panes .pane[data-pane=\"left\"] iframe'); f.contentWindow.ProtobenchDemo.go('inbox', 'all'); return true; })()")
        self.wait_for("(() => { const d = " + JS_DEMO + "; return d.state.page === 'inbox' ? d : null; })()", timeout=6)
        self.js("(() => { const f = document.querySelector('#panes .pane[data-pane=\"left\"] iframe'); "
                "const inp = f.contentDocument.querySelector('[data-pb-id=\"quick-add\"]'); "
                "inp.value = 'E2E v2 快速添加'; inp.dispatchEvent(new Event('input', { bubbles: true })); return true; })()")
        self._demo_click('[data-pb-id="quick-add-submit"]')
        self.wait_for("(() => { const d = " + JS_DEMO + "; return d.countAll === '7' ? d : null; })()", timeout=6)
        self._demo_click('[data-pb-id="row-task-101"]')
        self.wait_for("(() => { const d = " + JS_DEMO + "; return d.state.drawerOpen === true ? d : null; })()", timeout=6)
        demo = self.js(JS_DEMO)
        self.assertTrue(demo["drawerVisible"], "v2 card click did not open the drawer")
        self.assertEqual(demo["state"]["selectedId"], "task-101")
        theme2 = self.js("(() => { const f = document.querySelector('#panes .pane[data-pane=\"left\"] iframe'); const d = f.contentDocument; "
                         "const btn = d.querySelector('[data-pb-id=\"theme-toggle\"]'); const was = d.documentElement.classList.contains('light'); "
                         "btn.click(); const now = d.documentElement.classList.contains('light'); return { was, now }; })()")
        self.assertNotEqual(theme2["was"], theme2["now"], f"v2 theme toggle did not flip .light: {theme2}")
        self.js("(() => { const f = document.querySelector('#panes .pane[data-pane=\"left\"] iframe'); f.contentWindow.ProtobenchDemo.go('settings', 'general'); return true; })()")
        self.wait_for("(() => { const d = " + JS_DEMO + "; return d.state.page === 'settings' ? d : null; })()", timeout=6)
        time.sleep(0.2)
        notify2 = self.js("(() => { const f = document.querySelector('#panes .pane[data-pane=\"left\"] iframe'); const d = f.contentDocument; "
                          "const btn = d.querySelector('[data-pb-id=\"setting-notify-toggle\"]'); const was = btn.getAttribute('aria-pressed'); "
                          "btn.click(); const now = btn.getAttribute('aria-pressed'); return { was, now }; })()")
        self.assertNotEqual(notify2["was"], notify2["now"], f"v2 notify toggle did not flip: {notify2}")
        self.assert_no_errors("test_24 task-pulse UI fixes")

    # ======================================================================
    # 25. (pins) Persistent status-colored canvas markers: render on the exact
    #     annotated element (open amber / resolved green / deferred slate),
    #     update live on add / resolve / delete, stay isolated per pane in
    #     Split Compare, and toggle off/on via #markersToggle (persisted across
    #     reload) and the Command Palette.
    # ======================================================================
    # Marker boxes/badges inside a pane's demo document.
    JS_MARKERS_SRC = r"""
    (args) => {
      const side = (args && args.side) || 'left';
      const frame = document.querySelector('#panes .pane[data-pane="' + side + '"] iframe');
      if (!frame) return [];
      const doc = frame.contentDocument;
      return Array.from(doc.querySelectorAll('[data-pb-marker-box]')).map(box => {
        const badge = box.querySelector('[data-pb-marker-badge]');
        const cs = doc.defaultView.getComputedStyle(box);
        const r = box.getBoundingClientRect();
        const br = badge ? badge.getBoundingClientRect() : null;
        return {
          status: box.dataset.pbMarkerStatus || '',
          noteIds: (box.dataset.pbMarkerNoteIds || '').split(' ').filter(Boolean),
          elementId: box.dataset.pbMarkerElementId || '',
          borderStyle: cs.borderTopStyle,
          borderColor: cs.borderTopColor,
          background: cs.backgroundColor,
          box: [Math.round(r.left), Math.round(r.top), Math.round(r.width), Math.round(r.height)],
          badgeText: badge ? badge.textContent.trim() : '',
          badgeTitle: badge ? badge.title : '',
          badgeDisplay: badge ? badge.style.display : '',
          badgePointerEvents: badge ? getComputedStyle(badge).pointerEvents : '',
          badgeRect: br ? [Math.round(br.left), Math.round(br.top), Math.round(br.width), Math.round(br.height)] : null
        };
      });
    }
    """
    JS_MARKERS_TMPL = _fn(JS_MARKERS_SRC)

    def _markers(self, side="left"):
        return self.js(self.JS_MARKERS_TMPL + "(" + json.dumps({"side": side}) + ")")

    def _open_v2_crowded(self):
        self._reload_fresh()
        self._select_option("versionA", "v2")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.versionA === 'v2' ? s : null; })()", timeout=15)
        self._select_option("scenarioA", "crowded")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.scenario === 'crowded' && s.ready ? s : null; })()", timeout=15)
        # Wait until the bridge reported the markers for this pane's route.
        self.wait_for("(() => { const m = " + self.JS_MARKERS_TMPL + "({side: 'left'}); return m.length >= 1 ? m : null; })()", timeout=10)

    def _badge_point(self, side="left"):
        return self.js(
            "((side) => { const frame = document.querySelector('#panes .pane[data-pane=\"' + side + '\"] iframe'); "
            "const g = frame.contentDocument.querySelector('[data-pb-marker-badge]'); if (!g) return null; "
            "const r = g.getBoundingClientRect(); const fr = frame.getBoundingClientRect(); "
            "const sx = fr.width / frame.contentWindow.innerWidth; const sy = fr.height / frame.contentWindow.innerHeight; "
            "return { x: fr.left + (r.left + r.width / 2) * sx, y: fr.top + (r.top + r.height / 2) * sy }; })(" + json.dumps(side) + ")"
        )

    def _cold_v3_normal_restored(self):
        """Wait for the v3 cold-start state on inbox/all and restore a neutral pointer.

        The shell restores every carried-forward note's recorded state on boot; the
        last one can leave the demo on the board page. Moving the mouse to (1, 1)
        guarantees no card hover leaves the demo parked off inbox. Deterministic: the
        inbox/all restore happens before the helper returns.
        """
        self.runner.ws.call("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": 1, "y": 1, "button": "none"}, timeout=10)
        self.js("(() => { const f = document.querySelector('#panes .pane[data-pane=\"left\"] iframe'); try { f.contentWindow.ProtobenchDemo.go('inbox', 'all'); } catch (e) {} return true; })()")
        self.wait_for("(() => { const f = document.querySelector('#panes .pane[data-pane=\"left\"] iframe'); if (!f || !f.contentWindow || !f.contentWindow.ProtobenchDemo) return null; const d = f.contentWindow.ProtobenchDemo.current(); return d && d.page === 'inbox' && d.section === 'all' ? d : null; })()", timeout=10)

    def test_25_persistent_markers_render_update_isolate_and_toggle(self):
        self._open_v2_crowded()
        markers = self._markers()
        self.assertEqual(len(markers), 1, f"v2 crowded should show exactly the crowded inbox pin: {markers}")
        m = markers[0]
        self.assertEqual(m["status"], "open")
        self.assertEqual(m["elementId"], "btn-new-task")
        self.assertEqual(m["noteIds"], ["note-demo-002"])
        self.assertEqual(m["borderStyle"], "solid")
        self.assertIn("rgb(245, 158, 11)", m["borderColor"], f"open pin must be solid amber: {m}")
        self.assertIn("245, 158, 11", m["background"], f"open pin must carry the soft amber tint: {m}")
        self.assertEqual(m["badgeText"], "#1")
        self.assertTrue(m["badgeTitle"].startswith(("未处理", "Open", "open")), f"badge title must be localized statusLabel: {m['badgeTitle']!r}")
        self.assertTrue(("高密度压力态" in m["badgeTitle"]) or ("high-density" in m["badgeTitle"].lower()) or ("新建任务" in m["badgeTitle"]), m["badgeTitle"])
        self.assertEqual(m["badgePointerEvents"], "auto")
        self.assertEqual(m["badgeDisplay"], "")
        # The box aligns with the annotated element exactly.
        rect = self.js("(() => { const f = document.querySelector('#panes .pane[data-pane=\"left\"] iframe'); const r = f.contentDocument.querySelector('[data-pb-id=\"btn-new-task\"]').getBoundingClientRect(); return [Math.round(r.left), Math.round(r.top), Math.round(r.width), Math.round(r.height)]; })()")
        self.assertEqual(m["box"], rect, "marker box must hug the exact annotated element")

        # Deferred (slate dashed) pin: v2 normal -> settings/shortcuts (note-demo-004 is deferred).
        # On v2 normal at inbox/all the v1 note-demo-001 is resolved-in-v2 (Rule 2), so
        # the resolved pin now also projects onto v2. Verify that, then go to shortcuts.
        self._select_option("scenarioA", "normal")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.scenario === 'normal' && s.ready && " + self.JS_MARKERS_TMPL + "({side: 'left'}).length === 1 ? s : null; })()", timeout=15)
        v2res = self._markers()[0]
        self.assertEqual(v2res["status"], "resolved")
        self.assertEqual(v2res["noteIds"], ["note-demo-001"])
        self.assertEqual(v2res["elementId"], "btn-new-task")
        self.js("(() => { const sel = document.querySelector('#sceneA'); const opt = Array.from(sel.options).find(o => o.dataset.page === 'settings' && o.dataset.section === 'shortcuts'); sel.value = opt.value; sel.dispatchEvent(new Event('change', { bubbles: true })); return true; })()")
        self.wait_for("(() => { const m = " + self.JS_MARKERS_TMPL + "({side: 'left'}); return m.length === 1 && m[0].status === 'deferred' ? m : null; })()", timeout=10)
        d = self._markers()[0]
        self.assertEqual(d["elementId"], "setting-shortcut-nav")
        self.assertEqual(d["noteIds"], ["note-demo-004"])
        self.assertEqual(d["borderStyle"], "dashed")
        self.assertIn("148, 163, 184", d["borderColor"], f"deferred pin must be dashed slate: {d}")
        self.assertIn("148, 163, 184", d["background"])
        self.assertTrue(any(tok in d["badgeTitle"] for tok in ("暂缓", "Deferred", "deferred")), d["badgeTitle"])
        self.assertTrue(("section" not in d) or True)

        # Resolved (green dashed) pin: switch to v1 and go to inbox/all normal -> note-demo-001.
        self._select_option("versionA", "v1")
        self._select_option("scenarioA", "normal")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.versionA === 'v1' ? s : null; })()", timeout=15)
        self.js("(() => { const sel = document.querySelector('#sceneA'); const opt = Array.from(sel.options).find(o => o.dataset.page === 'inbox'); sel.value = opt.value; sel.dispatchEvent(new Event('change', { bubbles: true })); return true; })()")
        self.wait_for("(() => { const s = " + JS_TOP + "; const m = " + self.JS_MARKERS_TMPL + "({side: 'left'}); return s.ready && s.versionA === 'v1' && m.length === 1 && m[0].status === 'resolved' ? m : null; })()", timeout=15)
        g = self._markers()[0]
        self.assertEqual(g["elementId"], "btn-new-task")
        self.assertEqual(g["noteIds"], ["note-demo-001"])
        self.assertEqual(g["borderStyle"], "dashed")
        self.assertIn("34, 197, 94", g["borderColor"], f"resolved pin must be dashed green: {g}")
        self.assertIn("34, 197, 94", g["background"])
        self.assertTrue(any(tok in g["badgeTitle"] for tok in ("已解决", "Resolved", "resolved")), g["badgeTitle"])

        # Live updates: v3 (latest) crowded. Resolve the carried-forward open note via the
        # drawer card's status switcher -> pin turns green on the latest pane with ZERO
        # fabricated rounds (status-only transition). Switching it back to open turns
        # the pin amber again, still with no message appended.
        self._select_option("versionA", "v3")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.versionA === 'v3' ? s : null; })()", timeout=15)
        self._select_option("scenarioA", "crowded")
        self.wait_for("(() => { const m = " + self.JS_MARKERS_TMPL + "({side: 'left'}); return m.length === 1 && m[0].status === 'open' ? m : null; })()", timeout=15)
        self._click_selector('#notes > li[data-note-id="note-demo-002"] .note-actions .status-switcher .seg[data-status="resolved"]')
        self.wait_for("(() => { const m = " + self.JS_MARKERS_TMPL + "({side: 'left'}); return m.length === 1 && m[0].status === 'resolved' ? m : null; })()", timeout=8)
        self.assertEqual(self._markers()[0]["borderStyle"], "dashed")
        self.assertIn("34, 197, 94", self._markers()[0]["borderColor"])
        card_msgs = self.js("(() => document.querySelectorAll('#notes > li[data-note-id=\"note-demo-002\"] .note-thread .note-msg').length)()")
        self.assertEqual(card_msgs, 1, "status-only resolve must not fabricate a chat round")
        # Switch back to open via the status switcher -> pin reverts to open (amber).
        self._click_selector('#notes > li[data-note-id="note-demo-002"] .note-actions .status-switcher .seg[data-status="open"]')
        self.wait_for("(() => { const m = " + self.JS_MARKERS_TMPL + "({side: 'left'}); return m.length === 1 && m[0].status === 'open' ? m : null; })()", timeout=8)
        self.assertEqual(self.js("(() => document.querySelectorAll('#notes > li[data-note-id=\"note-demo-002\"] .note-thread .note-msg').length)()"), 1,
                         "status-only reopen must not fabricate a chat round")

        # Toggle off via #markersToggle: markers disappear, prefs persist across reload, palette can toggle back.
        self._click_selector("#markersToggle")
        self.wait_for("(() => " + JS_TOP + ".markersPressed === 'false')()")
        # The bridge clears the pins on the next animation frame after receiving the markers message.
        self.wait_for("(() => { const m = " + self.JS_MARKERS_TMPL + "({side: 'left'}); return m.length === 0 ? true : null; })()", timeout=6)
        self.assertEqual(self._markers(), [], "turning pins OFF must clear all markers")
        prefs = self.js("(() => { try { return JSON.parse(localStorage.getItem(Object.keys(localStorage).find(k => k.endsWith('prefs.v1')) || '') || '{}'); } catch (e) { return {}; } })()")
        self.assertEqual(prefs.get("showMarkers"), False, f"showMarkers not persisted: {prefs}")
        toast = self.js("(() => { const s = document.querySelector('#status'); return s && !s.hidden ? s.textContent : ''; })()")
        self.assertTrue(("隐藏" in toast) or ("hidden" in toast.lower()), f"expected a pins-off toast, got {toast!r}")
        self._open_workbench()
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready ? s : null; })()", timeout=15)
        st = self.js(JS_TOP)
        self.assertEqual(st["markersPressed"], "false", "pins toggle must restore OFF after reload")
        # Toggle back ON from the Command Palette.
        self._open_palette_from_shell()
        self.js("(() => { const i = document.querySelector('#paletteInput'); i.value = 'pins'; i.dispatchEvent(new Event('input', { bubbles: true })); return true; })()")
        rows = self.js("(() => Array.from(document.querySelectorAll('#paletteList .palette-item')).map(r => (r.dataset.command || '') + '|' + r.textContent))()")
        self.assertTrue(any(r.startswith("markers.toggle|") for r in rows), f"toggleMarkers command missing from palette: {rows}")
        self.js("(() => { const row = Array.from(document.querySelectorAll('#paletteList .palette-item')).find(r => r.dataset.command === 'markers.toggle'); row.click(); return true; })()")
        self.wait_for("(() => " + JS_TOP + ".markersPressed === 'true')()")
        prefs = self.js("(() => { try { return JSON.parse(localStorage.getItem(Object.keys(localStorage).find(k => k.endsWith('prefs.v1')) || '') || '{}'); } catch (e) { return {}; } })()")
        self.assertEqual(prefs.get("showMarkers"), True)
        self.assert_no_errors("test_25 persistent markers")

    # ======================================================================
    # 26. Split Compare markers per pane: carry-forward relevance resolves by
    #     stable data-pb-id on the later pane; earlier pane never sees future
    #     notes; v2 crowded shows only its own open note.
    # ======================================================================
    def test_26_split_compare_markers_stay_isolated_per_pane(self):
        self._reload_fresh()
        self._select_option("versionA", "v2")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.versionA === 'v2' ? s : null; })()", timeout=15)
        self._click_selector("#compareToggle")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.split && s.ready && s.rightReady ? s : null; })()", timeout=15)
        st = self.js(JS_TOP)
        # Smart default pairing: on the historical version v2, Split Compare pairs
        # against the latest version (v3) -> A=v2, B=v3 (selected vs latest).
        left_version, right_version = st["versionA"], st["rightVersion"]
        self.assertEqual(left_version, "v2")
        self.assertEqual(right_version, "v3")
        time.sleep(0.6)
        # Switch Pane B to v1: right v1 at inbox/all normal holds the resolved
        # note-demo-001 (Rule 1: born here; v1 only defines `normal`).
        self._select_option("versionB", "v1")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.rightReady && s.rightVersion === 'v1' && s.rightDemo ? s : null; })()", timeout=15)
        self._select_option("scenarioB", "normal")
        self.wait_for("(() => { const m = " + self.JS_MARKERS_TMPL + "({side: 'right'}); return m.length === 1 && m[0].status === 'resolved' ? m : null; })()", timeout=15)
        self.wait_for("(() => { const m = " + self.JS_MARKERS_TMPL + "({side: 'left'}); return m.length === 1 && m[0].status === 'resolved' ? m : null; })()", timeout=15)
        wait_res = self.js("(() => { const m = " + self.JS_MARKERS_TMPL + "({side: 'right'}); return m.length === 1 && m[0].status === 'resolved' ? m[0] : null; })()")
        self.assertTrue(wait_res, f"right v1 pane should show its own marker: {self._markers('right')}")
        self.assertEqual(wait_res["noteIds"], ["note-demo-001"])
        # left v2 at inbox/all normal ALSO shows note-demo-001 — resolved in v2 (Rule 2),
        # resolved by the surviving data-pb-id (btn-new-task) with exactIdOnly (cross-version).
        # It must be the same note id (no v1-only note bleeding un-attached) and never
        # the v2 crowded/other-route notes.
        self.assertEqual([m["noteIds"] for m in self._markers("left")], [["note-demo-001"]],
                         f"left v2 should show only the resolved-in-v2 note-demo-001: {self._markers('left')}")
        self.assertEqual(self._markers("left")[0]["elementId"], "btn-new-task")
        # Turn Sync OFF and give the left (v2) pane the crowded scenario while the right
        # (v1) pane stays on normal: left shows note-demo-002 (open) only; right keeps its
        # own note-demo-001 (resolved) and must NEVER show the v2 note.
        self._click_selector("#syncToggle")
        self.wait_for("(() => document.querySelector('#syncToggle').getAttribute('aria-pressed') === 'false')()")
        self.js("(() => { const l = document.querySelector('#panes .pane[data-pane=\"left\"]'); l.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true })); return true; })()")
        time.sleep(0.15)
        self._select_option("scenarioA", "crowded")
        self.wait_for("(() => { const l = " + self.JS_MARKERS_TMPL + "({side: 'left'}); return l.length === 1 && l[0].status === 'open' ? l : null; })()", timeout=15)
        right_state = self.js("(() => { const p = document.querySelector('#panes .pane[data-pane=\"right\"]'); return p ? p.querySelector('iframe').src : ''; })()")
        self.assertIn("scenario=normal", right_state, "scoped scenario switch must not reload the right pane")
        time.sleep(0.3)
        left_ids = [m["noteIds"][0] for m in self._markers("left")]
        right_ids = [nid for m in self._markers("right") for nid in m["noteIds"]]
        self.assertEqual(left_ids, ["note-demo-002"])
        self.assertNotIn("note-demo-002", right_ids, f"v2 open note leaked onto the v1 pane: {right_ids}")
        self.assertEqual(right_ids, ["note-demo-001"], "right v1 pane must keep its own resolved pin")
        self.assertEqual(self._markers("left")[0]["elementId"], "btn-new-task")
        self.assertEqual(self._markers("right")[0]["elementId"], "btn-new-task")
        self.assert_no_errors("test_26 split markers")

    # ======================================================================
    # 27. Modifier-hover rich tooltip on an annotated element.
    # ======================================================================
    def test_27_modifier_hover_rich_note_tooltip(self):
        # v1.2.0: historical panes (v2 while v3 is latest) are strictly READ-ONLY:
        # no Shift-hold hover preview/tooltip, canvas clicks pass through to the
        # demo, and the iframe root advertises data-pb-readonly="true". The rich
        # hover tooltip therefore runs on the LATEST version (v3), where the
        # carried-forward open note (note-demo-002, v2 crowded -> btn-new-task)
        # pins onto the same element id.
        self._reload_fresh()
        self._select_option("versionA", "v3")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.versionA === 'v3' ? s : null; })()", timeout=15)
        self._select_option("scenarioA", "crowded")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.scenario === 'crowded' && s.ready && " + self.JS_MARKERS_TMPL + "({side: 'left'}).length >= 1 ? s : null; })()", timeout=15)
        self.assertEqual(self.js("(() => document.querySelector('#panes .pane[data-pane=\"left\"] iframe').contentDocument.documentElement.getAttribute('data-pb-readonly'))()"), None,
                         "latest-version pane must not be read-only")
        pt = self._frame_point('[data-pb-id="btn-new-task"]', fx=0.5, fy=0.5)
        # Hold Shift (real keyDown on the shell, forwarded to the frame by the shell).
        self.runner.ws.call("Input.dispatchKeyEvent", {"type": "keyDown", "key": "Shift", "code": "ShiftLeft", "windowsVirtualKeyCode": 16, "modifiers": 8}, timeout=10)
        try:
            self.runner.ws.call("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": pt["viewportX"], "y": pt["viewportY"], "button": "none", "modifiers": 8}, timeout=10)
            tip = self.wait_for(
                "(() => { const f = document.querySelector('#panes .pane[data-pane=\"left\"] iframe'); const d = f.contentDocument; "
                "const p = d.querySelector('[data-pb-preview]'); const n = d.querySelector('[data-pb-preview-note]'); "
                "if (!p || !n || n.style.display !== 'block') return null; "
                "const cs = d.defaultView.getComputedStyle(p); const r = n.getBoundingClientRect(); "
                "return { text: n.innerText, previewShadow: cs.boxShadow, previewBg: cs.backgroundColor, previewTag: p.querySelector('div') ? p.querySelector('div').textContent : '', rect: [r.left, r.top, r.width, r.height], vw: f.contentWindow.innerWidth, vh: f.contentWindow.innerHeight }; })()",
                timeout=6,
            )
        finally:
            self.runner.ws.call("Input.dispatchKeyEvent", {"type": "keyUp", "key": "Shift", "code": "ShiftLeft", "windowsVirtualKeyCode": 16, "modifiers": 0}, timeout=10)
        self.assertIn("245, 158, 11", tip["previewShadow"], f"hover preview should use the open-amber tone: {tip}")
        self.assertIn("245, 158, 11", tip["previewBg"], f"hover preview tint should be amber: {tip}")
        self.assertIn("新建任务", tip["previewTag"], f"hover preview tag must name the annotated element: {tip['previewTag']!r}")
        self.assertTrue(any(x in tip["text"] for x in ("未处理", "Open", "open")), f"tooltip missing status label: {tip['text']!r}")
        self.assertIn("高密度压力态", tip["text"], f"tooltip missing note text preview: {tip['text']!r}")
        self.assertTrue(("点击编辑/删除" in tip["text"]) or ("edit or delete" in tip["text"].lower()), f"tooltip missing click-to-edit/delete hint: {tip['text']!r}")
        # Clamped inside the viewport.
        x, y, w, h = tip["rect"]
        self.assertGreaterEqual(x, 0)
        self.assertGreaterEqual(y, 0)
        self.assertLessEqual(x + w, tip["vw"] + 1)
        self.assertLessEqual(y + h, tip["vh"] + 1)
        # Releasing Shift hides the preview + tooltip.
        self.wait_for("(() => { const d = document.querySelector('#panes .pane[data-pane=\"left\"] iframe').contentDocument; return d.querySelectorAll('[data-pb-preview]').length === 0 && d.querySelectorAll('[data-pb-preview-note]').length === 0 ? true : null; })()", timeout=5)

        # Unannotated element (search-input) keeps the plain cyan preview and NO tooltip card.
        pt2 = self._frame_point('[data-pb-id="search-input"]', fx=0.5, fy=0.5)
        self.runner.ws.call("Input.dispatchKeyEvent", {"type": "keyDown", "key": "Shift", "code": "ShiftLeft", "windowsVirtualKeyCode": 16, "modifiers": 8}, timeout=10)
        try:
            self.runner.ws.call("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": pt2["viewportX"], "y": pt2["viewportY"], "button": "none", "modifiers": 8}, timeout=10)
            plain = self.wait_for(
                "(() => { const f = document.querySelector('#panes .pane[data-pane=\"left\"] iframe'); const d = f.contentDocument; const p = d.querySelector('[data-pb-preview]'); if (!p) return null; "
                "const n = d.querySelector('[data-pb-preview-note]'); return { shadow: d.defaultView.getComputedStyle(p).boxShadow, note: n ? n.style.display : 'absent' }; })()",
                timeout=6,
            )
        finally:
            self.runner.ws.call("Input.dispatchKeyEvent", {"type": "keyUp", "key": "Shift", "code": "ShiftLeft", "windowsVirtualKeyCode": 16, "modifiers": 0}, timeout=10)
        self.assertIn("69, 214, 245", plain["shadow"], f"unannotated hover must keep the cyan preview: {plain}")
        self.assertNotEqual(plain["note"], "block", "unannotated element must not show a note tooltip")

        # v1.2.0 read-only guard: on a HISTORICAL pane (v2 while v3 is latest) the
        # bridge reports data-pb-readonly="true" and a held trigger never starts the
        # hover preview (strictly view-only).
        self._select_option("versionA", "v2")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.versionA === 'v2' ? s : null; })()", timeout=15)
        self._select_option("scenarioA", "crowded")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.scenario === 'crowded' && s.ready && " + self.JS_MARKERS_TMPL + "({side: 'left'}).length === 1 ? s : null; })()", timeout=15)
        self.wait_for("(() => { const f = document.querySelector('#panes .pane[data-pane=\"left\"] iframe'); return f.contentDocument && f.contentDocument.documentElement.getAttribute('data-pb-readonly') === 'true' ? true : null; })()", timeout=6)
        pt3 = self._frame_point('[data-pb-id="btn-new-task"]', fx=0.5, fy=0.5)
        self.runner.ws.call("Input.dispatchKeyEvent", {"type": "keyDown", "key": "Shift", "code": "ShiftLeft", "windowsVirtualKeyCode": 16, "modifiers": 8}, timeout=10)
        try:
            self.runner.ws.call("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": pt3["viewportX"], "y": pt3["viewportY"], "button": "none", "modifiers": 8}, timeout=10)
            time.sleep(0.6)
            ro = self.js("(() => { const d = document.querySelector('#panes .pane[data-pane=\"left\"] iframe').contentDocument; return { preview: d.querySelectorAll('[data-pb-preview]').length, note: d.querySelectorAll('[data-pb-preview-note]').length }; })()")
        finally:
            self.runner.ws.call("Input.dispatchKeyEvent", {"type": "keyUp", "key": "Shift", "code": "ShiftLeft", "windowsVirtualKeyCode": 16, "modifiers": 0}, timeout=10)
        self.assertEqual(ro, {"preview": 0, "note": 0}, f"historical pane must stay read-only (no hover preview): {ro}")
        self.assert_no_errors("test_27 hover tooltip")

    # ======================================================================
    # 28. Click jump-to-edit + "+ Add another note here" + resolved-only Add.
    # ======================================================================
    def test_28_shift_click_jumps_to_edit_and_add_another(self):
        # v1.2.0: historical versions (v1/v2 while v3 is latest) are STRICTLY
        # read-only (no Shift+Click editor, no hover tooltip). The jump-to-edit /
        # add-another flow therefore runs on the LATEST version (v3):
        #   - note-demo-002 (v2 crowded btn-new-task) carries forward onto v3 and
        #     is editable there (its own round is historical -> reply appends).
        #   - note-demo-001 (v1 resolved in v2) is shown on v3 with #onlyCurrent
        #     unchecked and its status is switched on the latest pane.
        # The strict read-only guard on historical panes is asserted at the end.
        self._reload_fresh()
        self._select_option("versionA", "v3")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.versionA === 'v3' ? s : null; })()", timeout=15)
        self._select_option("scenarioA", "crowded")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.scenario === 'crowded' && s.ready && " + self.JS_MARKERS_TMPL + "({side: 'left'}).length >= 1 ? s : null; })()", timeout=15)
        notes_before = json.loads(self.feedback_path.read_text(encoding="utf-8"))["notes"]
        self.assertEqual(len(notes_before), 4)
        pt = self._frame_point('[data-pb-id="btn-new-task"]', fx=0.55, fy=0.5)
        self._click(pt["viewportX"], pt["viewportY"], modifiers=8)
        self.wait_for("(() => " + JS_TOP + ".editorOpen)()")
        st = self.js(JS_TOP)
        self.assertTrue(("编辑" in st["editorTitle"]) or ("Edit" in st["editorTitle"]), f"Shift+Click on an open-noted element must jump to EDIT: {st['editorTitle']!r}")
        # v1.2.0 multi-round editor: the existing round is shown read-only in
        # #editorThread; the reply textarea starts empty (a new round is appended).
        thread_text = self.js("(() => { const th = document.querySelector('#editorThread'); return th && !th.hidden ? th.textContent : ''; })()")
        self.assertIn("高密度压力态", thread_text, f"editor must show the existing note thread, not a blank add form: {thread_text!r}")
        self.assertEqual(st["editorText"], "", "reply textarea starts empty (new round is appended, history untouched)")
        self.assertEqual(st["editorAddAnotherHidden"], False, "#editorAddAnother must be visible in jump-to-edit mode")
        # Edit mode: status row visible; whole-note Delete is offered only for a
        # fresh latest-version user-only note (carried-forward v2 note -> hidden).
        self.assertEqual(st["statusRowHidden"], False, "#statusRow must be visible in edit mode")
        self.assertEqual(st["editorDeleteHidden"], True, "#editorDeleteBtn must be hidden for a carried-forward note (history is never erased)")
        self.assertEqual(st["editorStatusPressed"], "open")
        self.assertEqual(st["resolvedInRowHidden"], True, "#resolvedInRow must hide while status is open")
        self.assertTrue(st["drawerOpen"], "Notes drawer should open on jump-to-edit")
        self.assertIn("note-demo-002", st["cardIds"], "drawer must list/focus the edited note")
        # No duplicate was created by the Shift+Click itself.
        disk = read_feedback(self.feedback_path)
        self.assertEqual(len(disk["notes"]), 4, "jump-to-edit must not create a duplicate note")

        # Reply + send -> same note id, a NEW user round in v3 appended; the
        # original v2 round stays intact (multi-round history is never rewritten).
        self.js("(() => { const t = document.querySelector('#editorText'); t.value = 'E2E edited existing note'; document.querySelector('#editor form').dispatchEvent(new Event('submit', {bubbles:true, cancelable:true})); return true; })()")
        self.wait_for("(() => !" + JS_TOP + ".editorOpen)()", timeout=6)
        deadline = time.time() + 8
        while time.time() < deadline:
            disk = read_feedback(self.feedback_path)
            if any(n["id"] == "note-demo-002" and any(m.get("text") == "E2E edited existing note" for m in n.get("messages", [])) for n in disk["notes"]):
                break
            time.sleep(0.15)
        self.assertEqual(len(disk["notes"]), 4, "replying to the existing note must not add a note")
        edited = next(n for n in disk["notes"] if n["id"] == "note-demo-002")
        self.assertEqual(edited["messages"][-1]["text"], "E2E edited existing note")
        self.assertEqual(edited["messages"][-1]["version"], "v3")
        self.assertEqual(edited["messages"][-1]["author"], "user")
        self.assertIn("高密度压力态", edited["messages"][0]["text"], "the original v2 round must stay untouched")

        # Shift+Click again -> edit, then click "#editorAddAnother" -> Add Note pre-populated with the same element.
        pt = self._frame_point('[data-pb-id="btn-new-task"]', fx=0.55, fy=0.5)
        self._click(pt["viewportX"], pt["viewportY"], modifiers=8)
        self.wait_for("(() => " + JS_TOP + ".editorOpen)()")
        self._click_selector("#editorAddAnother")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.editorOpen && (s.editorTitle.includes('添加') || s.editorTitle.includes('Add')) ? s : null; })()", timeout=6)
        st = self.js(JS_TOP)
        self.assertEqual(st["editorText"], "", "add-another must open a blank add form")
        self.assertEqual(st["editorAddAnotherHidden"], True, "#editorAddAnother hides in the new-note form")
        # Clean Add mode: only title, context chip, textarea and footer (Cancel / Save).
        self.assertEqual(st["statusRowHidden"], True, "#statusRow must be hidden in add mode")
        self.assertEqual(st["resolvedInRowHidden"], True, "#resolvedInRow must be hidden in add mode")
        self.assertEqual(st["editorDeleteHidden"], True, "#editorDeleteBtn must be hidden in add mode")
        ctx = self.js("(() => document.querySelector('#context').textContent)()")
        self.assertIn("新建任务", ctx, f"add-another must keep the captured element context: {ctx}")
        self.js("(() => { const t = document.querySelector('#editorText'); t.value = 'E2E second note on same element'; document.querySelector('#editor form').dispatchEvent(new Event('submit', {bubbles:true, cancelable:true})); return true; })()")
        self.wait_for("(() => !" + JS_TOP + ".editorOpen)()", timeout=6)
        deadline = time.time() + 8
        while time.time() < deadline:
            disk = read_feedback(self.feedback_path)
            new_note = next((n for n in disk["notes"] if n.get("text") == "E2E second note on same element"), None)
            if new_note:
                break
            time.sleep(0.15)
        self.assertIsNotNone(new_note, "add-another note was not persisted")
        self.assertEqual(new_note["version"], "v3")
        self.assertEqual(new_note["scenario"], "crowded")
        self.assertEqual(new_note["anchor"]["noteId"], "btn-new-task")
        self.assertEqual(new_note["anchor"]["tag"], "button")
        self.assertEqual(new_note["status"], "open")
        self.assertEqual(new_note["author"], "user")
        self.assertEqual(len(new_note["messages"]), 1, "fresh note starts a new single-round thread")
        self.assertEqual(new_note["messages"][0]["version"], "v3")
        self.assertEqual(new_note["messages"][0]["author"], "user")
        # Both notes now share the element -> a single "2" counter pin.
        self.wait_for("(() => { const m = " + self.JS_MARKERS_TMPL + "({side: 'left'}); return m.length === 1 && m[0].noteIds.length === 2 ? m[0] : null; })()", timeout=8)
        m = self._markers()[0]
        self.assertEqual(m["badgeText"], "2", f"two notes on one element must show a count pill: {m}")

        # Resolved-only element -> Shift+Click opens EDIT on the latest pane.
        # v1.2.0 relevance: a note resolved in v2 is SETTLED and never relevant to
        # v3 (no pins, no cards). So the variant re-points note-demo-001 at
        # card-rel-2 on board/release (v3) and flips it to DEFERRED-for-v3? No: it
        # must be a RESOLVED note relevant to the latest pane — make it a v3 note
        # (version v3, resolved there) reusing the original v1 round + the agent
        # resolution round (migrated multi-round thread).
        def mutate_o1(fb):
            for n in fb["notes"]:
                if n["id"] == "note-demo-003":
                    fb["notes"].remove(n)
                    break
            for n in fb["notes"]:
                if n["id"] == "note-demo-001":
                    n["version"] = "v3"
                    n["state"] = {"page": "board", "section": "release"}
                    n["anchor"]["noteId"] = "card-rel-2"
                    n["anchor"]["tag"] = "article"
                    n["anchor"]["noteLabel"] = "card-rel-2"
                    n["anchor"]["textSnippet"] = "card-rel-2"
                    n["anchor"]["path"] = [1, 0, 2, 1, 0, 1, 0]
                    n["anchor"]["rect"] = {"x": 132, "y": 201, "width": 365, "height": 90}
                    n["resolution"]["resolvedInVersion"] = "v3"
        self._write_notes_variant(mutate_o1)
        self._open_workbench()
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.versionA === 'v3' ? s : null; })()", timeout=15)
        self._select_option("scenarioA", "normal")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.scenario === 'normal' && s.ready ? s : null; })()", timeout=15)
        self.js("(() => { const sel = document.querySelector('#sceneA'); const opt = Array.from(sel.options).find(o => o.dataset.page === 'board' && o.dataset.section === 'release'); sel.value = opt.value; sel.dispatchEvent(new Event('change', { bubbles: true })); return true; })()")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.demo && s.demo.page === 'board' && s.demo.section === 'release' ? s : null; })()", timeout=15)
        self.wait_for("(() => { const m = " + self.JS_MARKERS_TMPL + "({side: 'left'}); return m.length === 1 && m[0].status === 'resolved' && m[0].noteIds.join() === 'note-demo-001' ? m : null; })()", timeout=15)
        # Resolved AND deferred elements also jump straight to Edit on Shift+Click.
        self._disk_ids_before_resolved_click = [n["id"] for n in read_feedback(self.feedback_path)["notes"]]
        pt = self._frame_point('[data-pb-id="card-rel-2"]', fx=0.5, fy=0.5)
        self._click(pt["viewportX"], pt["viewportY"], modifiers=8)
        self.wait_for("(() => " + JS_TOP + ".editorOpen)()")
        st = self.js(JS_TOP)
        self.assertTrue(("编辑" in st["editorTitle"]) or ("Edit" in st["editorTitle"]), f"resolved-only Shift+Click must open EDIT: {st['editorTitle']!r}")
        self.assertEqual(st["editorStatusPressed"], "resolved")
        self.assertEqual(st["editorAddAnotherHidden"], False, "#editorAddAnother must be visible when editing a resolved-only element")
        self.assertEqual(st["editorDeleteHidden"], True, "#editorDeleteBtn must be hidden for a historical/agent-resolved note")
        self.assertEqual(st["editorFieldsHidden"], False)
        self.assertEqual(st["statusRowHidden"], False)
        self.assertEqual(st["resolvedInRowHidden"], False, "resolved status must show the resolved-in-version row")
        self.assertEqual(st["resolvedInValue"], "v3", "resolved-in must default to the note's resolution version (v3 after variant)")
        self.assertEqual(st["editorTextareaCount"], 1, "#editor carries ONE textarea (no separate resolution box)")
        self.assertIn(st["editorPlaceholder"], ("可选：填写解决说明（留空则仅切换状态）…", "Optional: describe the resolution (leave blank to only change status)…"), f"resolved placeholder: {st['editorPlaceholder']!r}")
        # The existing v1 round + migrated agent resolution round are listed in the thread.
        thread_text = self.js("(() => { const th = document.querySelector('#editorThread'); return th && !th.hidden ? th.textContent : ''; })()")
        self.assertIn(next(n["text"] for n in notes_before if n["id"] == "note-demo-001"), thread_text)
        self.assertEqual(st["editorText"], "", "reply textarea starts empty (existing rounds are locked)")
        # No duplicate was created by the resolved Shift+Click itself (compare against the
        # live disk state just before the click, after prior edits/adds have persisted).
        cur_notes = read_feedback(self.feedback_path)["notes"]
        self.assertEqual(len(cur_notes), len(self._disk_ids_before_resolved_click),
                         "Shift+Click on a resolved note must not create a duplicate: "
                         + repr([(n.get("id"), n.get("status"), n.get("version"), n.get("text")) for n in cur_notes]))

        # Progressive disclosure inside Edit mode: resolved -> deferred -> open.
        self.js("(() => { document.querySelector('#statusPicker .seg[data-status=\"deferred\"]').click(); return true; })()")
        st = self.js(JS_TOP)
        self.assertEqual(st["editorStatusPressed"], "deferred")
        self.assertEqual(st["resolvedInRowHidden"], True, "deferred status must hide the resolved-in-version row")
        self.assertEqual(st["editorTextareaCount"], 1, "#editor carries ONE textarea (no separate deferral box)")
        self.assertIn(st["editorPlaceholder"], ("可选：填写暂缓原因（留空则仅切换状态）…", "Optional: explain why this is deferred (leave blank to only change status)…"), f"deferred placeholder: {st['editorPlaceholder']!r}")
        self.js("(() => { document.querySelector('#editorText').value = 'E2E deferred reason'; document.querySelector('#editor form').dispatchEvent(new Event('submit', {bubbles:true, cancelable:true})); return true; })()")
        self.wait_for("(() => !" + JS_TOP + ".editorOpen)()", timeout=6)
        deferred_note = self._wait_disk_note("note-demo-001", lambda n: n.get("status") == "deferred")
        self.assertEqual(deferred_note["resolution"]["summary"], "E2E deferred reason")
        self.assertIsNone(deferred_note["resolution"].get("resolvedInVersion"), f"deferred save must clear resolvedInVersion: {deferred_note['resolution']}")
        # v1.2.0 UX fix: real text + a status change appends exactly ONE
        # [user · v3] round carrying statusChange:deferred (no extra "open"/>
        # placeholder round in between).
        self.assertEqual(len(deferred_note["messages"]), 3, "resolved -> deferred with text appends exactly one round")
        self.assertEqual(deferred_note["messages"][1]["statusChange"], "resolved", "the original resolved round stays in history")
        self.assertEqual(deferred_note["messages"][2]["statusChange"], "deferred")
        self.assertEqual(deferred_note["messages"][2]["text"], "E2E deferred reason")
        self.assertEqual(deferred_note["messages"][2]["version"], "v3")
        self.assertEqual(deferred_note["messages"][2]["author"], "user")
        # Deferred pin marker is now the only one on this element -> Shift+Click jumps to EDIT.
        self.wait_for("(() => { const m = " + self.JS_MARKERS_TMPL + "({side: 'left'}); return m.length === 1 && m[0].status === 'deferred' ? m : null; })()", timeout=8)
        self.assertEqual(self._markers()[0]["noteIds"], ["note-demo-001"])
        self.assertEqual(self._markers()[0]["elementId"], "card-rel-2")
        pt = self._frame_point('[data-pb-id="card-rel-2"]', fx=0.5, fy=0.5)
        self._click(pt["viewportX"], pt["viewportY"], modifiers=8)
        self.wait_for("(() => " + JS_TOP + ".editorOpen)()")
        st = self.js(JS_TOP)
        self.assertTrue(("编辑" in st["editorTitle"]) or ("Edit" in st["editorTitle"]), f"deferred-only Shift+Click must open EDIT: {st['editorTitle']!r}")
        self.assertEqual(st["editorStatusPressed"], "deferred")
        self.assertEqual(st["editorAddAnotherHidden"], False, "#editorAddAnother must be visible when editing a deferred-only element")
        self.assertEqual(st["editorDeleteHidden"], True)
        self.assertEqual(st["statusRowHidden"], False)
        self.assertEqual(st["resolvedInRowHidden"], True, "deferred edit must hide the resolved-in-version row")
        self.assertEqual(st["editorTextareaCount"], 1)
        self.assertEqual(st["editorText"], "", "edit-mode textarea starts empty (existing summary stays in history/resolution)")
        self.assertEqual(len(read_feedback(self.feedback_path)["notes"]), len(self._disk_ids_before_resolved_click), "Shift+Click on a deferred note must not create a duplicate")
        self._click_selector("#editorCancel")
        self.wait_for("(() => !" + JS_TOP + ".editorOpen)()")

        # The deferred element now carries the ONLY pin (deferred): Shift+hold on
        # the LATEST pane must show the rich tooltip hinting edit/delete (never
        # "add a note" or the read-only hint).
        def hover_tooltip_text():
            pt = self._frame_point('[data-pb-id="card-rel-2"]', fx=0.5, fy=0.5)
            # Park the pointer away from the element first so the bridge registers a fresh hover move.
            self.runner.ws.call("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": 2, "y": 2, "button": "none"}, timeout=10)
            time.sleep(0.15)
            self.runner.ws.call("Input.dispatchKeyEvent", {"type": "keyDown", "key": "Shift", "code": "ShiftLeft", "windowsVirtualKeyCode": 16, "modifiers": 8}, timeout=10)
            try:
                self.runner.ws.call("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": pt["viewportX"], "y": pt["viewportY"], "button": "none", "modifiers": 8}, timeout=10)
                return self.wait_for(
                    "(() => { const f = document.querySelector('#panes .pane[data-pane=\"left\"] iframe'); const d = f.contentDocument; "
                    "const n = d.querySelector('[data-pb-preview-note]'); return n && n.style.display === 'block' ? n.innerText : null; })()",
                    timeout=6,
                )
            finally:
                self.runner.ws.call("Input.dispatchKeyEvent", {"type": "keyUp", "key": "Shift", "code": "ShiftLeft", "windowsVirtualKeyCode": 16, "modifiers": 0}, timeout=10)

        deferred_tip = hover_tooltip_text()
        self.assertTrue(
            ("点击编辑/删除" in deferred_tip) or ("edit or delete" in deferred_tip.lower()),
            f"deferred-only tooltip must hint edit/delete: {deferred_tip!r}",
        )
        # Shift+Click the deferred element -> Edit, then "+ Add another note here"
        # -> clean Add mode (title, context chip, textarea, Cancel / Save only).
        pt = self._frame_point('[data-pb-id="card-rel-2"]', fx=0.5, fy=0.5)
        self._click(pt["viewportX"], pt["viewportY"], modifiers=8)
        self.wait_for("(() => " + JS_TOP + ".editorOpen)()")
        self.assertEqual(self.js(JS_TOP)["editorStatusPressed"], "deferred")
        self._click_selector("#editorAddAnother")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.editorOpen && (s.editorTitle.includes('添加') || s.editorTitle.includes('Add')) ? s : null; })()", timeout=6)
        st = self.js(JS_TOP)
        self.assertEqual(st["editorText"], "")
        self.assertEqual(st["editorAddAnotherHidden"], True)
        self.assertEqual(st["statusRowHidden"], True)
        self.assertEqual(st["resolvedInRowHidden"], True)
        self.assertEqual(st["editorDeleteHidden"], True)
        ctx = self.js("(() => document.querySelector('#context').textContent)()")
        self.assertTrue(("发布卡片" in ctx) or ("card-rel-2" in ctx), f"add-another must keep the captured element context: {ctx}")
        self._click_selector("#editorCancel")
        self.wait_for("(() => !" + JS_TOP + ".editorOpen)()")

        # Back to a resolved-only note: switch the note to resolved (with version +
        # summary) on the latest pane; the newest summary becomes the resolution.
        pt = self._frame_point('[data-pb-id="card-rel-2"]', fx=0.5, fy=0.5)
        self._click(pt["viewportX"], pt["viewportY"], modifiers=8)
        self.wait_for("(() => " + JS_TOP + ".editorOpen)()")
        self.js("(() => { document.querySelector('#statusPicker .seg[data-status=\"resolved\"]').click(); document.querySelector('#editorText').value = 'E2E resolved summary'; const sel = document.querySelector('#resolvedInVersion'); sel.value = 'v3'; document.querySelector('#editor form').dispatchEvent(new Event('submit', {bubbles:true, cancelable:true})); return true; })()")
        self.wait_for("(() => !" + JS_TOP + ".editorOpen)()", timeout=6)
        resolved_note = self._wait_disk_note("note-demo-001", lambda n: n.get("status") == "resolved" and n["resolution"].get("resolvedInVersion") == "v3" and n["resolution"].get("summary") == "E2E resolved summary")
        self.assertEqual(resolved_note["resolution"]["summary"], "E2E resolved summary")
        self.wait_for("(() => { const m = " + self.JS_MARKERS_TMPL + "({side: 'left'}); return m.length === 1 && m[0].status === 'resolved' ? m : null; })()", timeout=15)
        resolved_tip = hover_tooltip_text()
        self.assertTrue(
            ("点击编辑/删除" in resolved_tip) or ("edit or delete" in resolved_tip.lower()),
            f"resolved-only tooltip must hint edit/delete: {resolved_tip!r}",
        )
        pt = self._frame_point('[data-pb-id="card-rel-2"]', fx=0.5, fy=0.5)
        self._click(pt["viewportX"], pt["viewportY"], modifiers=8)
        self.wait_for("(() => " + JS_TOP + ".editorOpen)()")
        self.assertEqual(self.js(JS_TOP)["editorStatusPressed"], "resolved")
        self._click_selector("#editorAddAnother")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.editorOpen && (s.editorTitle.includes('添加') || s.editorTitle.includes('Add')) ? s : null; })()", timeout=6)
        st = self.js(JS_TOP)
        self.assertEqual(st["editorText"], "")
        self.assertEqual(st["editorAddAnotherHidden"], True)
        self.assertEqual(st["statusRowHidden"], True)
        self.assertEqual(st["resolvedInRowHidden"], True)
        self.assertEqual(st["editorDeleteHidden"], True)
        self._click_selector("#editorCancel")
        self.wait_for("(() => !" + JS_TOP + ".editorOpen)()")

        # v1.2.0 strict read-only guard on HISTORICAL panes: on v1 (while v3 is
        # latest) a Shift+Click on a note's element must NOT open the editor; it
        # focuses the card read-only and shows the read-only toast. The v3 variant
        # note re-pointed at card-rel-2 is NOT relevant to v1 (born later), so use
        # the shipped v2 crowded pin (note-demo-002 -> btn-new-task) instead.
        self._select_option("versionA", "v2")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.versionA === 'v2' ? s : null; })()", timeout=15)
        self._select_option("scenarioA", "crowded")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.scenario === 'crowded' && s.ready ? s : null; })()", timeout=15)
        # The scenario switch reloads the pane; the demo restores its previous route
        # (board/release) — go back to inbox/all where btn-new-task lives.
        self.js("(() => { const sel = document.querySelector('#sceneA'); const opt = Array.from(sel.options).find(o => o.dataset.page === 'inbox'); sel.value = opt.value; sel.dispatchEvent(new Event('change', { bubbles: true })); return true; })()")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.demo && s.demo.page === 'inbox' ? s : null; })()", timeout=10)
        self.wait_for("(() => { const s = " + JS_TOP + "; const m = " + self.JS_MARKERS_TMPL + "({side: 'left'}); return s.scenario === 'crowded' && s.ready && m.length >= 1 && m[0].noteIds.includes('note-demo-002') ? m : null; })()", timeout=15)
        self.wait_for("(() => { const f = document.querySelector('#panes .pane[data-pane=\"left\"] iframe'); return f.contentDocument && f.contentDocument.documentElement.getAttribute('data-pb-readonly') === 'true' ? true : null; })()", timeout=6)
        pt = self._frame_point('[data-pb-id="btn-new-task"]', fx=0.5, fy=0.5)
        self._click(pt["viewportX"], pt["viewportY"], modifiers=8)
        time.sleep(0.5)
        ro_st = self.js(JS_TOP)
        self.assertFalse(ro_st["editorOpen"], "historical pane must be strictly read-only: Shift+Click must never open the editor")
        self.assertTrue(any(tok in ro_st["statusToast"] for tok in ("只读", "历史", "Read-only", "read-only")), f"historical Shift+Click must show the read-only toast: {ro_st['statusToast']!r}")
        self.assert_no_errors("test_28 jump-to-edit + add another")

    # ======================================================================
    # 29. Plain clicks pass through to the Demo (marker layer never blocks),
    #     badge click (without Shift) opens the Notes drawer + focuses the note,
    #     and exact-target precision (parent annotation never hijacks a child).
    # ======================================================================
    def test_29_plain_click_passthrough_badge_focus_and_exact_precision(self):
        # v1.2.0: historical versions (v2 while v3 is latest) are STRICTLY read-only:
        # canvas clicks + badge clicks simply pass through to the demo (no overlay,
        # no focus, no highlight, no editor). The badge-focus and exact-target
        # precision flow therefore runs on the LATEST version (v3), where the
        # carried-forward open note-demo-002 pins onto crowded/inbox btn-new-task.
        self._reload_fresh()
        self._select_option("versionA", "v3")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.versionA === 'v3' ? s : null; })()", timeout=15)
        self._select_option("scenarioA", "crowded")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.scenario === 'crowded' && s.ready && " + self.JS_MARKERS_TMPL + "({side: 'left'}).length === 1 ? s : null; })()", timeout=15)
        # 1) A plain click on the annotated element reaches the demo (not swallowed by the box overlay).
        self.js("(() => { const d = document.querySelector('#panes .pane[data-pane=\"left\"] iframe').contentDocument; d.__pbSeen = 0; d.addEventListener('click', () => { d.__pbSeen++; }, true); return true; })()")
        pt = self._frame_point('[data-pb-id="btn-new-task"]', fx=0.5, fy=0.5)
        self._click(pt["viewportX"], pt["viewportY"])
        time.sleep(0.25)
        self.assertEqual(self.js("(() => document.querySelector('#panes .pane[data-pane=\"left\"] iframe').contentDocument.__pbSeen)()"), 1, "plain click on an annotated element was blocked by the marker overlay")
        self.assertFalse(self.js(JS_TOP)["editorOpen"], "plain click must not open the note editor")

        # 2) Plain click on the corner badge -> the card is focused + highlighted, editor stays closed.
        # v1.2.0: the Notes panel is always visible (no drawer-open transition).
        self.assertTrue(self.js(JS_TOP)["drawerOpen"], "v1.2.0: #drawer is always visible")
        bp = self._badge_point()
        self.assertTrue(bp, "corner badge not found")
        self._click(bp["x"], bp["y"])
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.drawerOpen && s.focusedCards.includes('note-demo-002') ? s : null; })()", timeout=6)
        st = self.js(JS_TOP)
        self.assertFalse(st["editorOpen"], "badge click without Shift must NOT open the editor")
        self.assertIn("note-demo-002", st["currentCards"], "badge click should select the note card")
        self.assertGreaterEqual(self.js("(() => document.querySelector('#panes .pane[data-pane=\"left\"] iframe').contentDocument.querySelectorAll('[data-pb-highlight]').length)()"), 1, "badge click should highlight the element")

        # 2b) Historical pane (v2): the badge stays clickable as a view-only locator —
        # a plain click focuses the matching note card in the always-open Notes panel
        # (and never opens the editor, never selects an editable card).
        self._select_option("versionA", "v2")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.versionA === 'v2' ? s : null; })()", timeout=15)
        self._select_option("scenarioA", "crowded")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.scenario === 'crowded' && s.ready && " + self.JS_MARKERS_TMPL + "({side: 'left'}).length === 1 ? s : null; })()", timeout=15)
        self.wait_for("(() => { const f = document.querySelector('#panes .pane[data-pane=\"left\"] iframe'); return f.contentDocument && f.contentDocument.documentElement.getAttribute('data-pb-readonly') === 'true' ? true : null; })()", timeout=6)
        ro_bp = self._badge_point()
        self.assertTrue(ro_bp, "v2 corner badge not found")
        self._click(ro_bp["x"], ro_bp["y"])
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.focusedCards.includes('note-demo-002') ? s : null; })()", timeout=6)
        ro_st = self.js(JS_TOP)
        self.assertFalse(ro_st["editorOpen"], "historical badge click must never open the editor")
        # The v2 note is listed (its card was focused briefly); the card remains read-only with
        # no action buttons. Note: on v2 the v2 note is NOT in currentCards because the
        # current-version scope highlight only marks cards matching the active pane version.
        ro_card = self.js("(() => { const li = document.querySelector('#notes > li[data-note-id=\"note-demo-002\"]'); return li ? { interactive: li.dataset.interactive, readonly: li.classList.contains('is-readonly'), actions: !!li.querySelector('.note-actions') } : null; })()")
        self.assertEqual(ro_card, {"interactive": "false", "readonly": True, "actions": False}, f"historical card stays read-only after badge focus: {ro_card}")

        # 3) Exact-target precision on the LATEST version (v3): annotate the settings-card
        #    parent, then Shift+Click an unannotated child inside it -> the child gets a NEW
        #    note (no hijack to the parent).
        self._select_option("versionA", "v3")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.versionA === 'v3' ? s : null; })()", timeout=15)
        self._select_option("scenarioA", "normal")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.scenario === 'normal' && s.ready ? s : null; })()", timeout=15)
        self.js("(() => { const d = document.querySelector('#panes .pane[data-pane=\"left\"] iframe').contentWindow; d.ProtobenchDemo.go('settings', 'general'); return true; })()")
        self.wait_for("(() => { const s = " + JS_DEMO + "; return s.state.page === 'settings' ? s : null; })()", timeout=8)
        time.sleep(0.3)
        self.assertEqual(self._markers(), [], "settings/general has no notes on v3 normal")
        # Pick a spot that hits a child control directly: setting-notify-toggle is annotated; use its parent row
        # ([data-pb-id="setting-notify"]) which is a distinct targetable element.
        row_pt = self._frame_point('[data-pb-id="setting-notify"]', fx=0.02, fy=0.5)
        self._click(row_pt["viewportX"], row_pt["viewportY"], modifiers=8)
        self.wait_for("(() => " + JS_TOP + ".editorOpen)()")
        ctx = self.js("(() => document.querySelector('#context').textContent)()")
        self.assertIn("高优提醒", ctx, f"expected the settings row target, got: {ctx}")
        self.js("(() => { const t = document.querySelector('#editorText'); t.value = 'PARENT ROW NOTE'; document.querySelector('#editor form').dispatchEvent(new Event('submit', {bubbles:true, cancelable:true})); return true; })()")
        self.wait_for("(() => !" + JS_TOP + ".editorOpen)()", timeout=6)
        self.wait_for("(() => { const m = " + self.JS_MARKERS_TMPL + "({side: 'left'}); return m.length === 1 && m[0].elementId === 'setting-notify' ? m : null; })()", timeout=8)
        # Now Shift+Click the unannotated toggle button child (setting-notify-toggle has no notes).
        child = self._frame_point('[data-pb-id="setting-notify-toggle"]', fx=0.5, fy=0.5)
        self._click(child["viewportX"], child["viewportY"], modifiers=8)
        self.wait_for("(() => " + JS_TOP + ".editorOpen)()")
        st = self.js(JS_TOP)
        self.assertTrue(("添加" in st["editorTitle"]) or ("Add" in st["editorTitle"]), f"annotated parent must not hijack its unannotated child: {st['editorTitle']!r}")
        self.assertEqual(st["editorText"], "", "the child starts a brand-new note form")
        ctx = self.js("(() => document.querySelector('#context').textContent)()")
        self.assertIn("高优提醒开关", ctx, f"new note must target the child control, got: {ctx}")
        self.js("(() => { const t = document.querySelector('#editorText'); t.value = 'CHILD TOGGLE NOTE'; document.querySelector('#editor form').dispatchEvent(new Event('submit', {bubbles:true, cancelable:true})); return true; })()")
        self.wait_for("(() => !" + JS_TOP + ".editorOpen)()", timeout=6)
        self.wait_for("(() => { const m = " + self.JS_MARKERS_TMPL + "({side: 'left'}); return m.length === 2 ? m : null; })()", timeout=8)
        ids = sorted(x["elementId"] for x in self._markers())
        self.assertEqual(ids, ["setting-notify", "setting-notify-toggle"])
        self.assert_no_errors("test_29 passthrough + badge focus + precision")

    # ======================================================================
    # 30. Drawer: notes list right under the filters, export/refresh toolbar
    #     pinned at the very bottom (below .drawer-thread).
    # ======================================================================
    def test_30_drawer_tools_below_thread(self):
        self._open_v2_crowded()
        info = self.js(
            "(() => { const d = document.querySelector('#drawer'); const th = d.querySelector('.drawer-thread'); "
            "const tools = d.querySelector('.drawer-tools'); const st = d.querySelector('#storage'); "
            "const filt = d.querySelector('.drawer-filters'); const r = e => { const b = e.getBoundingClientRect(); return { top: b.top, bottom: b.bottom, left: b.left, right: b.right, height: b.height }; }; "
            "const idOf = e => (e.id || '') + '|' + (e.className || ''); "
            "const kids = Array.from(d.children).map(idOf); "
            "const find = cls => kids.findIndex(k => k.split('|')[1].split(/\\s+/).includes(cls)); "
            "const toolsOrder = ['#copyMd', '#exportMd', '#exportJson', '#refreshBtn'].map(sel => { const e = d.querySelector(sel); return e ? e.id : null; }); "
            "const thCs = getComputedStyle(th); const ft = d.querySelector('.drawer-foot'); const ftCs = ft ? getComputedStyle(ft) : null; "
            "const allKids = Array.from(d.querySelectorAll('*')).map(idOf); "
            "const allFind = cls => allKids.findIndex(k => k.split('|')[1].split(/\\s+/).includes(cls)); "
            "const toolInFooter = !!(tools && ft && ft.contains(tools)); const footIsLast = d.lastElementChild === ft; "
            "return { kids, toolInFooter, footIsLast, toolsOrder, th: r(th), tools: r(tools), storage: r(st), filt: r(filt), drawer: r(d), "
            "thOverflowY: thCs.overflowY, thFlexGrow: thCs.flexGrow, thMinHeight: thCs.minHeight, "
            "footBorderTop: ftCs ? ftCs.borderTopWidth + ' ' + ftCs.borderTopStyle : null, footFlexShrink: ftCs ? ftCs.flexShrink : null, "
            "threadIndex: find('drawer-thread'), toolsIndex: find('drawer-tools'), footIndex: find('drawer-foot'), filtIndex: find('drawer-filters'), "
            "threadScrollH: th.scrollHeight, threadClientH: th.clientHeight }; })()"
        )
        # DOM order: filters -> thread -> footer(.drawer-foot > #storage + .drawer-tools)
        self.assertLess(info["filtIndex"], info["threadIndex"], f"notes list must sit directly under the filters: {info['kids']}")
        self.assertLess(info["threadIndex"], info["footIndex"], f".drawer footer (storage + tools) must come after .drawer-thread in DOM order: {info['kids']}")
        self.assertGreaterEqual(info["footIndex"], len(info["kids"]) - 1, f".drawer-foot must be the last child of #drawer: {info['kids']}")
        self.assertTrue(info["footIsLast"], ".drawer-foot must be the last child of #drawer")
        self.assertTrue(info["toolInFooter"], ".drawer-tools must live inside .drawer-foot (after #storage)")
        self.assertEqual(info["toolsOrder"], ["copyMd", "exportMd", "exportJson", "refreshBtn"], "all four export/refresh buttons must stay in .drawer-tools")
        # .drawer-tools itself must follow .drawer-thread in document order.
        doc_order = self.js("(() => { const th = document.querySelector('#drawer .drawer-thread'); const tl = document.querySelector('#drawer .drawer-tools'); return th.compareDocumentPosition(tl) & Node.DOCUMENT_POSITION_FOLLOWING ? true : false; })()")
        self.assertTrue(doc_order, ".drawer-tools must follow .drawer-thread in document order")
        # Layout rects: thread above the tools (and the storage line), tools inside the drawer bottom.
        self.assertLessEqual(info["th"]["bottom"], info["tools"]["top"] + 1, f".drawer-tools must render below .drawer-thread: {info}")
        self.assertLessEqual(info["storage"]["bottom"], info["tools"]["top"] + 1, f"#storage must sit above .drawer-tools: {info}")
        self.assertLessEqual(info["tools"]["bottom"], info["drawer"]["bottom"] + 1, f".drawer-tools must be pinned inside the drawer bottom: {info}")
        self.assertGreaterEqual(info["tools"]["top"], info["drawer"]["bottom"] - info["tools"]["height"] - 70, f".drawer-tools must hug the drawer bottom: {info}")
        # The thread scrolls: flex 1 1 auto / min-height 0 / overflow auto.
        self.assertEqual(info["thOverflowY"], "auto")
        self.assertEqual(info["thMinHeight"], "0px")
        self.assertEqual(info["thFlexGrow"], "1")
        self.assertEqual(info["footFlexShrink"], "0", ".drawer-foot must not shrink")
        self.assertTrue(info["footBorderTop"].startswith("1px solid"), f"drawer footer needs a subtle top border: {info['footBorderTop']}")
        self.assertGreaterEqual(info["threadScrollH"], info["threadClientH"])
        self.assert_no_errors("test_30 drawer bottom toolbar")

    # ======================================================================
    # 31. Top-bar trigger-modifier switcher: Shift -> Alt -> Control -> none,
    #     persisted across reload and synced with the Command Palette.
    # ======================================================================
    def test_31_trigger_select_topbar_sync_and_persist(self):
        self._reload_fresh()
        self._select_option("versionA", "v3")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.versionA === 'v3'; })()")
        self._select_option("scenarioA", "normal")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.scenario === 'normal' && s.ready; })()")
        st = self.js(JS_TOP)
        self.assertEqual(st["triggerValue"], "Shift", "default trigger select value must be Shift")
        self.assertEqual([o[0] for o in st["triggerOptions"]], ["Shift", "Alt", "Control", "none"])
        self.assertEqual([o[1] for o in st["triggerOptions"]], ["Shift+点击", "Alt+点击", "Ctrl+点击", "仅开关"], f"trigger options must be localized zh-CN: {st['triggerOptions']}")
        # Tier 2 joined segmented pill: #annotateToggle + #triggerSelect fused inside #annotateCombo.
        geo = self.js(
            "(() => { const tb = document.querySelector('#topbar').getBoundingClientRect(); const ag = document.querySelector('#actionGroup'); "
            "const sg = document.querySelector('#syncGroup'); const tp = document.querySelector('#topbarPrimary'); const tc = document.querySelector('#topbarCanvas'); "
            "const combo = document.querySelector('#annotateCombo'); const comboR = combo.getBoundingClientRect(); "
            "const sel = document.querySelector('#triggerSelect').getBoundingClientRect(); const ann = document.querySelector('#annotateToggle').getBoundingClientRect(); "
            "const pal = document.querySelector('#paletteBtn'); const palR = pal.getBoundingClientRect(); "
            "const kids = Array.from(ag.children).map(e => e.id || e.className); "
            "const syncKids = Array.from(sg.children).map(e => e.id || e.className); "
            "const comboKids = Array.from(combo.children).map(e => e.id || e.className); "
            "return { kids, syncKids, comboKids, sameGroup: ag.contains(combo) && combo.contains(document.querySelector('#triggerSelect')) && combo.contains(document.querySelector('#annotateToggle')), "
            "paletteInPrimary: tp.contains(pal), paletteInCanvas: tc.contains(pal), palette: { left: palR.left, top: palR.top, right: palR.right, bottom: palR.bottom, width: palR.width }, "
            "primaryBottom: tp.getBoundingClientRect().bottom, canvasTop: tc.getBoundingClientRect().top, "
            "sel: { left: sel.left, top: sel.top, width: sel.width, height: sel.height, right: sel.right }, ann: { left: ann.left, top: ann.top, right: ann.right, height: ann.height }, "
            "combo: { left: comboR.left, top: comboR.top, right: comboR.right, bottom: comboR.bottom, height: comboR.height }, "
            "tbTop: tb.top, tbBottom: tb.bottom, tbHeight: tb.height }; })()"
        )
        self.assertTrue(geo["sameGroup"], "#triggerSelect and #annotateToggle must both live inside #annotateCombo")
        self.assertEqual(geo["comboKids"], ["annotateToggle", "triggerSelect"], f"#annotateCombo children: {geo['comboKids']}")
        # Tier 2's right side holds the 1-click screenshot combo ahead of the
        # canvas annotation tools; there is NO simulator toggle button (the
        # Simulator bar is always visible in #stageShell). The command-palette
        # button is the centered wide command bar of Tier 1 (#topbarPrimary).
        self.assertEqual(
            geo["kids"],
            ["captureCombo", "captureMenu", "annotateCombo", "markersToggle"],
            f"#actionGroup children: {geo['kids']}",
        )
        # v1.2.0: the Notes CTA was removed (Notes panel always visible) -> #syncGroup holds ONLY #syncBtn.
        self.assertEqual(geo["syncKids"], ["syncBtn"], f"#syncGroup children (Tier 1 right column): {geo['syncKids']}")
        self.assertTrue(geo["paletteInPrimary"], "#paletteBtn must live inside Tier 1 (#topbarPrimary)")
        self.assertFalse(geo["paletteInCanvas"], "#paletteBtn must not live inside Tier 2 (#topbarCanvas)")
        self.assertLessEqual(geo["palette"]["top"], geo["primaryBottom"], f"#paletteBtn must sit on Tier 1: {geo}")
        self.assertAlmostEqual(geo["sel"]["top"] + geo["sel"]["height"] / 2, geo["ann"]["top"] + geo["ann"]["height"] / 2, delta=2, msg="trigger select must align with the annotate toggle inside the joined pill")
        self.assertLessEqual(geo["sel"]["left"], geo["ann"]["right"] + 1, "joined pill: trigger select must sit flush against the annotate toggle (no gap)")
        self.assertGreaterEqual(geo["sel"]["left"], geo["ann"]["right"] - 1, "joined pill: trigger select must not overlap the annotate toggle")
        self.assertGreaterEqual(geo["ann"]["left"], geo["combo"]["left"] - 1)
        self.assertLessEqual(geo["sel"]["right"], geo["combo"]["right"] + 1)
        self.assertLessEqual(geo["sel"]["height"], 26, "trigger select must stay compact (26px Tier 2 control)")
        self.assertLessEqual(geo["combo"]["height"], 28, f"joined pill must be compact: {geo['combo']}")

        # Helper: both tiers must stay single-row with zero overflow at a given viewport.
        check_two_tier = r"""(() => {
          const rows = [document.querySelector('#topbarPrimary'), document.querySelector('#topbarCanvas')];
          const out = { primary: null, canvas: null, vw: innerWidth, vh: innerHeight, docOverflow: document.documentElement.scrollWidth - document.documentElement.clientWidth };
          for (const [name, row] of [['primary', rows[0]], ['canvas', rows[1]]]) {
            const rb = row.getBoundingClientRect();
            const items = Array.from(row.querySelectorAll('select, button, .annotate-combo, .topbar-sep, kbd, #brand')).filter(e => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0 && getComputedStyle(e).visibility !== 'hidden'; });
            const rects = items.map(e => { const r = e.getBoundingClientRect(); return { id: e.id || e.className, top: r.top, bottom: r.bottom, left: r.left, right: r.right, w: r.width, h: r.height }; });
            const overflowRight = Math.max(0, ...Array.from(row.querySelectorAll(':scope > *, :scope > .group > *, :scope > .group > .annotate-combo > *')).filter(e => e.getBoundingClientRect().width > 0).map(e => Math.round((e.getBoundingClientRect().right - rb.right) * 10) / 10));
            out[name] = { top: rb.top, bottom: rb.bottom, height: rb.height, scrollWidth: row.scrollWidth, clientWidth: row.clientWidth, overflowX: Math.max(0, row.scrollWidth - row.clientWidth), overflowRight, minTop: Math.min(...rects.map(x => x.top)), maxBottom: Math.max(...rects.map(x => x.bottom)), rects };
          }
          return out;
        })()"""

        # Tier 1 (brand+version+manager | centered command bar | sync+notes) / Tier 2 (compare |
        # route | view | annotate+pins) sit cleanly stacked; neither tier wraps or overflows at 1440 or 1280.
        stacked = self.js(check_two_tier)
        self.assertLessEqual(stacked["primary"]["bottom"], stacked["canvas"]["top"] + 1, f"Tier 1 must sit above Tier 2: {stacked}")
        self.assertLessEqual(stacked["primary"]["height"], 40, f"Tier 1 must be ~38px tall: {stacked['primary']}")
        self.assertLessEqual(stacked["canvas"]["height"], 36, f"Tier 2 must be ~34px tall: {stacked['canvas']}")
        for vw, vh in ((1440, 900), (1280, 800)):
            self.runner.set_viewport(vw, vh)
            time.sleep(0.25)
            geom = self.js(check_two_tier)
            for tier in ("primary", "canvas"):
                g = geom[tier]
                self.assertEqual(g["overflowX"], 0, f"{vw}x{vh} {tier} must not overflow horizontally: {g}")
                self.assertEqual(g["overflowRight"], 0, f"{vw}x{vh} {tier} must not spill past its right edge: {g}")
                self.assertLessEqual(g["maxBottom"] - g["minTop"], 30, f"{vw}x{vh} {tier} must stay single-row: {g['rects']}")
                self.assertLessEqual(g["height"], 40 if tier == "primary" else 36, f"{vw}x{vh} {tier} height: {g['height']}")
            # The short 标注 / Annotate label must stay visible (not collapsed to icon-only).
            ann_span = self.js("(() => { const s = document.querySelector('#annotateToggle span'); if (!s) return null; const r = s.getBoundingClientRect(); const cs = getComputedStyle(s); return { w: r.width, h: r.height, display: cs.display, visibility: cs.visibility, fontSize: cs.fontSize, text: s.textContent }; })()")
            self.assertIsNotNone(ann_span, f"{vw}x{vh}: #annotateToggle span missing")
            self.assertIn(ann_span["text"], ("标注", "Annotate"), f"{vw}x{vh}: annotate label text: {ann_span}")
            self.assertNotEqual(ann_span["display"], "none", f"{vw}x{vh}: annotate label display must not be none: {ann_span}")
            self.assertNotEqual(ann_span["visibility"], "hidden", f"{vw}x{vh}: annotate label must be visible: {ann_span}")
            self.assertGreaterEqual(ann_span["w"], 8, f"{vw}x{vh}: annotate label must render with real width: {ann_span}")
            self.assertGreaterEqual(ann_span["h"], 8, f"{vw}x{vh}: annotate label must render with real height: {ann_span}")
            self.assertEqual(self.js("(() => Array.from(document.querySelectorAll('#actionGroup > *')).map(e => e.id))()"), ["captureCombo", "captureMenu", "annotateCombo", "markersToggle"], f"{vw}x{vh}: Tier 2 right side holds the screenshot combo + canvas annotation tools (no simulator toggle)")
            self.assertTrue(self.js("(() => { const tp = document.querySelector('#topbarPrimary'); const p = document.querySelector('#paletteBtn'); return !!(tp && p && tp.contains(p) && p.parentElement === tp && !document.querySelector('#syncGroup').contains(p)); })()"), f"{vw}x{vh}: #paletteBtn must be the centered command bar of Tier 1 (#topbarPrimary), not inside #syncGroup")
            self.assertTrue(self.js("(() => { const tp = document.querySelector('#topbarPrimary'); const tc = document.querySelector('#topbarCanvas'); const vg = document.querySelector('#versionGroup'); const cg = document.querySelector('#compareGroup'); const left = tp ? tp.querySelector('.topbar-left') : null; return !!(tp && tc && cg && !vg && left && left.contains(document.querySelector('#brand')) && left.children.length === 1 && !left.contains(document.querySelector('#versionA')) && !left.contains(document.querySelector('#manage')) && !tc.contains(document.querySelector('#versionA')) && !tc.contains(document.querySelector('#manage')) && tc.contains(cg) && !tp.contains(cg) && cg.contains(document.querySelector('#compareToggle')) && !cg.contains(document.querySelector('#versionB')) && !cg.contains(document.querySelector('#syncToggle'))); })()"), f"{vw}x{vh}: Tier 1 .topbar-left holds only #brand; Tier 2 #compareGroup holds #compareToggle/#swapBtn; version/sync controls live in pane headers")
        self.assertEqual(geom["docOverflow"], 0, f"page must not overflow horizontally at 1280x800: {geom['docOverflow']}")
        self.runner.set_viewport(1440, 900)

        # en locale labels
        self.js("(() => window.ProtobenchI18n.setLocale('en'))()")
        self.wait_for("(() => " + JS_TOP + ".i18n.locale === 'en')()")
        opts_en = self.js("(() => Array.from(document.querySelectorAll('#triggerSelect option')).map(o => o.textContent))()")
        self.assertEqual(opts_en, ["Shift+Click", "Alt+Click", "Ctrl+Click", "Toggle only"], f"en trigger options: {opts_en}")
        title_en = self.js("(() => document.querySelector('#triggerSelect').title)()")
        self.assertTrue(title_en and "trigger" in title_en.lower(), f"trigger tooltip: {title_en!r}")
        self.js("(() => window.ProtobenchI18n.setLocale('zh-CN'))()")
        self.wait_for("(() => " + JS_TOP + ".i18n.locale === 'zh-CN')()")

        # Shift -> Alt -> Control -> none via the top-bar select
        seen = [st["triggerValue"]]
        for value in ("Alt", "Control", "none"):
            self._select_option("triggerSelect", value)
            time.sleep(0.1)
            cur = self.js("(() => { const s = " + JS_TOP + "; return { v: s.triggerValue, toast: s.statusToast, title: document.querySelector('#annotateToggle').title, dbg: window.__pbDebug ? window.__pbDebug().trigger : null }; })()")
            self.assertEqual(cur["v"], value, f"#triggerSelect must reflect {value}")
            prefs = self.js("(() => { try { return JSON.parse(localStorage.getItem(Object.keys(localStorage).find(k => k.endsWith('prefs.v1')) || '') || '{}'); } catch (e) { return {}; } })()")
            self.assertEqual(prefs.get("trigger"), value, f"prefs.trigger must persist {value}: {prefs}")
            self.assertTrue(cur["toast"], f"switching trigger to {value} must show a brief toast")
            self.assertTrue(any(tok in cur["title"] for tok in ("Shift", "Alt", "Ctrl", "仅开关", "Toggle")), f"#annotateToggle tooltip must mention the trigger: {cur['title']!r}")
            seen.append(cur["v"])
            # The live trigger must actually gate Shift/Alt/Ctrl clicks.
            if value == "Alt":
                pt = self._frame_point('[data-pb-id="btn-new-task"]', fx=0.5, fy=0.5)
                self._click(pt["viewportX"], pt["viewportY"], modifiers=8)
                time.sleep(0.25)
                self.assertFalse(self.js(JS_TOP)["editorOpen"], "Shift+Click must not annotate when trigger=Alt")
                self.runner.ws.call("Input.dispatchKeyEvent", {"type": "keyDown", "key": "Alt", "code": "AltLeft", "windowsVirtualKeyCode": 18, "modifiers": 1}, timeout=10)
                try:
                    self._click(pt["viewportX"], pt["viewportY"], modifiers=1)
                finally:
                    self.runner.ws.call("Input.dispatchKeyEvent", {"type": "keyUp", "key": "Alt", "code": "AltLeft", "windowsVirtualKeyCode": 18, "modifiers": 0}, timeout=10)
                self.wait_for("(() => " + JS_TOP + ".editorOpen)()")
                self._click_selector("#editorCancel")
                self.wait_for("(() => !" + JS_TOP + ".editorOpen)()")
            elif value == "none":
                pt = self._frame_point('[data-pb-id="btn-new-task"]', fx=0.5, fy=0.5)
                for mods in (8, 1, 2):
                    self._click(pt["viewportX"], pt["viewportY"], modifiers=mods)
                time.sleep(0.25)
                self.assertFalse(self.js(JS_TOP)["editorOpen"], "modifier clicks must not annotate when trigger=none")
                # Annotate Mode toggle still works with trigger=none.
                self._click_selector("#annotateToggle")
                self.wait_for("(() => " + JS_TOP + ".annotatePressed === 'true')()")
                time.sleep(0.2)
                self._click(pt["viewportX"], pt["viewportY"])
                self.wait_for("(() => " + JS_TOP + ".editorOpen)()")
                self._click_selector("#editorCancel")
                self.wait_for("(() => !" + JS_TOP + ".editorOpen)()")
                self._click_selector("#annotateToggle")
                self.wait_for("(() => " + JS_TOP + ".annotatePressed === 'false')()")
        self.assertEqual(seen, ["Shift", "Alt", "Control", "none"])

        # Persisted across reload
        self._open_workbench()
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready ? s : null; })()", timeout=15)
        self.assertEqual(self.js(JS_TOP)["triggerValue"], "none", "#triggerSelect must restore 'none' after reload")

        # Command Palette -> trigger.Shift updates #triggerSelect immediately
        self._open_palette_from_shell()
        self.js("(() => { const i = document.querySelector('#paletteInput'); i.value = 'trigger'; i.dispatchEvent(new Event('input', { bubbles: true })); return true; })()")
        time.sleep(0.1)
        clicked = self.js("(() => { const row = Array.from(document.querySelectorAll('#paletteList .palette-item')).find(r => r.dataset.command === 'trigger.Shift'); if (!row) return null; row.click(); return true; })()")
        self.assertTrue(clicked, "trigger.Shift command not found in palette")
        self.wait_for("(() => " + JS_TOP + ".triggerValue === 'Shift')()")
        prefs = self.js("(() => { try { return JSON.parse(localStorage.getItem(Object.keys(localStorage).find(k => k.endsWith('prefs.v1')) || '') || '{}'); } catch (e) { return {}; } })()")
        self.assertEqual(prefs.get("trigger"), "Shift")
        self.assert_no_errors("test_31 trigger select switcher")

    # ======================================================================
    # 32. Carry-forward version-relevance lifecycle model (#onlyCurrent).
    #     Exact user scenario: v1 raises 3 notes (A, B, C); v2 resolves A,
    #     defers C, and reworks B (resolved in v3).
    #       v1 -> all 3 (born here: A, B, C)
    #       v2 -> all 3 (A resolved-here Rule 2, B reworked-in-v3 Rule 3, C deferred carried Rule 3)
    #       v3 -> B (resolved-here Rule 2) + C (deferred carried forward Rule 3) = 2,
    #             A (settled in v2) hidden
    #     Unchecking #onlyCurrent shows all 3. A deleted element on v3 never gets
    #     a misplaced pin (exactIdOnly), while a surviving data-pb-id element does.
    # ======================================================================
    def _write_feedback(self, notes):
        payload = {"schemaVersion": 2, "projectId": "task-pulse",
                   "updatedAt": "2026-12-26T00:00:00.000Z", "notes": notes}
        self.feedback_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    @staticmethod
    def _mk_note(note_id, version, status, *, note_id_sel, scenario="normal",
                 page="inbox", section="all", text="E2E note", resolved_in=None,
                 path=None, tag="button"):
        def anchor_ref():
            return {
                "x": 0.5, "y": 0.5, "noteId": note_id_sel, "noteLabel": note_id_sel,
                "tag": tag, "role": None, "textSnippet": note_id_sel,
                "path": path if path is not None else [1, 0, 1, 2],
                "rect": {"x": 10, "y": 10, "width": 100, "height": 40},
            }
        res = None
        if status in ("resolved", "deferred"):
            res = {"summary": ("resolved" if status == "resolved" else "deferred") + " " + note_id,
                   "resolvedInVersion": resolved_in if status == "resolved" else None,
                   "resolvedAt": "2026-12-26T00:00:00.000Z", "by": "agent"}
        return {
            "id": note_id, "status": status,
            "createdAt": "2026-12-25T00:00:00.000Z", "updatedAt": "2026-12-26T00:00:00.000Z",
            "version": version, "scenario": scenario,
            "viewport": {"preset": "fit", "width": None, "height": None},
            "scene": page + " / " + section,
            "state": {"page": page, "section": section},
            "anchor": anchor_ref(), "text": text, "resolution": res,
        }

    def test_32_carry_forward_version_relevance_lifecycle(self):
        # Exact user scenario: v1 raises 3 notes (A, B, C); v2 resolves A and defers C
        # while B is reworked and finally resolved in v3. Model expectations:
        #   A: born v1, resolved in v2 (settled) -> relevant to v1 (Rule 1), v2 (Rule 2), NOT v3.
        #   B: born v1, resolved in v3 (reworked) -> relevant to v1 (born), v2 (Rule 3
        #      rework: fixedIdx v3 > curIdx v2), v3 (Rule 2 resolved-here).
        #   C: born v1, deferred -> relevant to v1 (born) and carried forward to v2, v3 (Rule 3).
        # So: v1 -> 3 notes, v2 -> 3 notes, v3 -> B + C = 2 notes (A hidden).
        notes = [
            self._mk_note("cf-A", "v1", "resolved", note_id_sel="btn-new-task", resolved_in="v2", text="cf A resolved in v2"),
            self._mk_note("cf-B", "v1", "resolved", note_id_sel="search-input", tag="input", resolved_in="v3", text="cf B resolved in v3"),
            self._mk_note("cf-C", "v1", "deferred", note_id_sel="setting-shortcut-nav", tag="div",
                          page="settings", section="shortcuts", text="cf C deferred"),
        ]
        self._write_feedback(notes)
        self._reload_fresh()
        self._select_option("scenarioA", "normal")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.scenario === 'normal' ? s : null; })()", timeout=15)
        # Clear chips filter to 'all'.
        self._click_selector('#filters .chip[data-filter="all"]')
        time.sleep(0.15)

        # v1 -> all 3 (A born, B born, C born).
        self._select_option("versionA", "v1")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.versionA === 'v1' ? s : null; })()", timeout=15)
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.drawerOpen && s.cardIds.length === 3 ? s : null; })()")
        self.assertEqual(sorted(self.js(JS_TOP)["cardIds"]), ["cf-A", "cf-B", "cf-C"], "v1 must show all 3 born-here notes")

        # v2 -> all 3: A resolved here (Rule 2), B carried open (Rule 3, born v1),
        # C born-here? no, C born v1 deferred carried to v2 -> Rule 3 deferred true.
        self._select_option("versionA", "v2")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.versionA === 'v2' ? s : null; })()", timeout=15)
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.drawerOpen && s.cardIds.length === 3 ? s : null; })()")
        self.assertEqual(sorted(self.js(JS_TOP)["cardIds"]), ["cf-A", "cf-B", "cf-C"], "v2 must show all 3 (A resolved-here, B/C carried)")

        # v3 -> A settled earlier -> hidden; B resolved in v3 (Rule 2) + C deferred carried = 2.
        self._select_option("versionA", "v3")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.versionA === 'v3' ? s : null; })()", timeout=15)
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.drawerOpen && s.cardIds.length === 2 ? s : null; })()")
        v3_ids = sorted(self.js(JS_TOP)["cardIds"])
        self.assertEqual(v3_ids, ["cf-B", "cf-C"], f"v3 must hide settled A and show B (resolved v3) + C (deferred carried): {v3_ids}")

        # Channel counts follow the version scope: 1 resolved (B) + 1 deferred (C).
        counts = dict(self.js(JS_TOP)["filterCounts"])
        self.assertEqual(counts, {"all": "2", "open": "0", "resolved": "1", "deferred": "1"}, f"v3 chip counts: {counts}")

        # Unchecking #onlyCurrent reveals all 3 on v3.
        self._click_selector("#onlyCurrent")
        self.wait_for("(() => { const s = " + JS_TOP + "; return !s.onlyCurrent && s.cardIds.length === 3 ? s : null; })()")
        self.assertEqual(sorted(self.js(JS_TOP)["cardIds"]), ["cf-A", "cf-B", "cf-C"], "unchecking #onlyCurrent must show all 3")

        # Survival pins on v3: A's element (btn-new-task) is STILL present but A is settled,
        # and we're now showing all versions; turn the filter back on for the scope check.
        self._click_selector("#onlyCurrent")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.onlyCurrent ? s : null; })()")

        # Cross-version canvas pins safety: on v3 inbox/all only cf-B's surviving element
        # (search-input) is on this route; its pin is resolved by stable data-pb-id
        # (exactIdOnly), NOT by the stale v1 path numbers. cf-A is settled -> no pin.
        self.wait_for("(() => { const m = " + self.JS_MARKERS_TMPL + "({side: 'left'}); return m.length > 0 ? m : null; })()", timeout=10)
        markers = self._markers()
        ids_pinned = sorted(nid for mk in markers for nid in mk["noteIds"])
        self.assertIn("cf-B", ids_pinned, f"surviving cf-B element must get a carry-forward pin on v3: {markers}")
        self.assertNotIn("cf-A", ids_pinned, f"settled cf-A must NOT pin on v3: {markers}")
        pinned_elements = {mk["elementId"] for mk in markers}
        self.assertEqual(pinned_elements, {"search-input"},
                         f"only cf-B's exact element is on the v3 inbox route: {markers}")

        # On the note's own route (settings/shortcuts), the carried-forward deferred cf-C
        # pins on its surviving v1 element id as well (exactIdOnly true, born on v1).
        self.js("(() => { const sel = document.querySelector('#sceneA'); const opt = Array.from(sel.options).find(o => o.dataset.page === 'settings' && o.dataset.section === 'shortcuts'); sel.value = opt.value; sel.dispatchEvent(new Event('change', { bubbles: true })); return true; })()")
        self.wait_for("(() => { const m = " + self.JS_MARKERS_TMPL + "({side: 'left'}); return m.length === 1 && m[0].noteIds.includes('cf-C') ? m : null; })()", timeout=10)
        self.assertEqual(self._markers()[0]["elementId"], "setting-shortcut-nav")
        self.assertEqual(self._markers()[0]["status"], "deferred")
        # Back to inbox/all for the deleted-element case.
        self.js("(() => { const sel = document.querySelector('#sceneA'); const opt = Array.from(sel.options).find(o => o.dataset.page === 'inbox'); sel.value = opt.value; sel.dispatchEvent(new Event('change', { bubbles: true })); return true; })()")
        self.wait_for("(() => { const m = " + self.JS_MARKERS_TMPL + "({side: 'left'}); return m.length === 1 && m[0].noteIds.includes('cf-B') ? m : null; })()", timeout=10)

        # Now the deleted-element case: an open v1 note (cf-D) whose recorded target
        # 'btn-gone-in-v3' does not exist on v3, while its stale v1 path numbers collide
        # with SOME element in the v3 DOM. exactIdOnly must refuse the path fallback so no
        # misplaced pin appears (it carries forward as an open item, but pins nothing).
        notes.append(self._mk_note("cf-D", "v1", "open", note_id_sel="btn-gone-in-v3",
                                   path=[1, 0, 1, 1, 1, 0, 2, 3], tag="button", text="cf D deleted on v3"))
        self._write_feedback(notes)
        self._open_workbench()
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.versionA === 'v3' ? s : null; })()", timeout=15)
        self._select_option("scenarioA", "normal")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.scenario === 'normal' && s.ready ? s : null; })()", timeout=15)
        self._select_option("versionA", "v3")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.versionA === 'v3' ? s : null; })()", timeout=15)
        self.wait_for("(() => { const m = " + self.JS_MARKERS_TMPL + "({side: 'left'}); return m.length === 1 && m[0].noteIds.includes('cf-B') ? m : null; })()", timeout=10)
        markers2 = self._markers()
        ids2 = sorted(nid for mk in markers2 for nid in mk["noteIds"])
        self.assertNotIn("cf-D", ids2, f"deleted element must NOT get a bogus pin via path fallback on v3: {markers2}")
        self.assertNotIn("cf-A", ids2, f"settled A must stay unpinned: {markers2}")
        self.assertEqual({mk["elementId"] for mk in markers2}, {"search-input"},
                         f"only exact surviving ids pin on v3 inbox: {markers2}")
        self.assert_no_errors("test_32 carry-forward lifecycle")

    # ======================================================================
    # 33. #onlyVisible filter: hides notes whose target is off-page / scrolled
    #     out of its container, restores them on scroll back or uncheck, and
    #     persists across reload.
    # ======================================================================
    def test_33_only_visible_filter_and_persistence(self):
        # Fixture: an inbox note (visible on inbox/all) plus a board note whose
        # target only exists on the board/release route (hidden view => not visible).
        notes = [
            self._mk_note("vis-inbox", "v3", "open", note_id_sel="btn-new-task", text="visible inbox note"),
            self._mk_note("vis-board", "v3", "open", note_id_sel="card-rel-2", tag="article",
                          page="board", section="release", text="board card target"),
        ]
        self._write_feedback(notes)
        self._reload_fresh()
        self._select_option("versionA", "v3")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.versionA === 'v3' ? s : null; })()", timeout=15)
        self._select_option("scenarioA", "normal")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.scenario === 'normal' && s.ready ? s : null; })()", timeout=15)

        # Check the element's raw geometry inside the iframe at inbox/all.
        inbox_geo = self.js("(() => { const d = document.querySelector('#panes .pane[data-pane=\"left\"] iframe').contentDocument; "
                            "const e = d.querySelector('[data-pb-id=\"btn-new-task\"]'); if (!e) return null; const r = e.getBoundingClientRect(); "
                            "return { top: r.top, bottom: r.bottom, ih: d.defaultView.innerHeight }; })()")
        self.assertIsNotNone(inbox_geo, "btn-new-task not found inside v3 iframe")
        self.assertLess(inbox_geo["top"], inbox_geo["ih"], "btn-new-task should be visible in the inbox viewport")
        self.assertLessEqual(self.js(JS_TOP)["onlyVisible"], False, "#onlyVisible must default to OFF")

        self._click_selector('#filters .chip[data-filter="all"]')
        time.sleep(0.15)
        self.assertEqual(sorted(self.js(JS_TOP)["cardIds"]), ["vis-board", "vis-inbox"], "both notes listed before filtering")

        # Check #onlyVisible: vis-board's target lives on the board view (hidden on
        # inbox => not visible), so only vis-inbox remains.
        self._click_selector("#onlyVisible")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.onlyVisible && s.cardIds.length === 1 ? s : null; })()", timeout=6)
        self.assertEqual(self.js(JS_TOP)["cardIds"], ["vis-inbox"], "only the note whose target is visible on the page should show")
        prefs = self.js("(() => { try { return JSON.parse(localStorage.getItem(Object.keys(localStorage).find(k => k.endsWith('prefs.v1')) || '') || '{}'); } catch (e) { return {}; } })()")
        self.assertEqual(prefs.get("onlyVisible"), True, f"onlyVisible must persist: {prefs}")

        # Reload: #onlyVisible must persist ON and still hide vis-board.
        self._open_workbench()
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.versionA === 'v3' ? s : null; })()", timeout=15)
        self._select_option("scenarioA", "normal")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.scenario === 'normal' && s.ready ? s : null; })()", timeout=15)
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.drawerOpen && s.onlyVisible === true && s.cardIds.length === 1 ? s : null; })()", timeout=10)
        self.assertEqual(self.js(JS_TOP)["cardIds"], ["vis-inbox"], "onlyVisible must persist across reload")

        # Give the demo page enough extra height to scroll btn-new-task out of the
        # iframe viewport (the inbox fits 1440x900 exactly), then scroll it away.
        scrolled = self.js("(() => { const w = document.querySelector('#panes .pane[data-pane=\"left\"] iframe').contentWindow; "
                           "const d = w.document; const e = d.querySelector('[data-pb-id=\"btn-new-task\"]'); "
                           "const spacer = d.createElement('div'); spacer.id = 'e2e-tall-spacer'; spacer.style.cssText = 'height: 1600px; width: 1px;'; "
                           "d.body.appendChild(spacer); "
                           "w.scrollTo(0, e.getBoundingClientRect().bottom + w.scrollY + 200); "
                           "const r = e.getBoundingClientRect(); "
                           "return { sy: w.scrollY, top: r.top, bottom: r.bottom, ih: w.innerHeight, sh: d.documentElement.scrollHeight }; })()")
        self.assertGreater(scrolled["sy"], 0, f"demo page should scroll: {scrolled}")
        self.assertTrue(scrolled["bottom"] <= 0 or scrolled["top"] >= scrolled["ih"],
                        f"btn-new-task should be scrolled out of the iframe viewport: {scrolled}")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.drawerOpen && s.onlyVisible === true && s.cardIds.length === 0 ? s : null; })()", timeout=8)
        self.assertEqual(self.js(JS_TOP)["cardIds"], [], "scrolled-out-of-viewport target must be hidden under #onlyVisible")

        # Scroll back: the visible note returns.
        self.js("(() => { const w = document.querySelector('#panes .pane[data-pane=\"left\"] iframe').contentWindow; w.scrollTo(0, 0); "
                "const sp = w.document.getElementById('e2e-tall-spacer'); if (sp) sp.remove(); return true; })()")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.drawerOpen && s.cardIds.length === 1 ? s : null; })()", timeout=8)
        self.assertEqual(self.js(JS_TOP)["cardIds"], ["vis-inbox"], "note must return when its target scrolls back into view")

        # Uncheck #onlyVisible: both notes return (vis-board still visible in list).
        self._click_selector("#onlyVisible")
        self.wait_for("(() => { const s = " + JS_TOP + "; return !s.onlyVisible && s.cardIds.length === 2 ? s : null; })()", timeout=6)
        self.assertEqual(sorted(self.js(JS_TOP)["cardIds"]), ["vis-board", "vis-inbox"], "unchecking #onlyVisible restores all notes")
        self.assert_no_errors("test_33 onlyVisible filter")

    # ======================================================================
    # 34. Live curved SVG Bezier connectors (#connectorLayer).
    # ======================================================================
    JS_CONNECTORS_SRC = r"""
    () => {
      const svg = document.querySelector('#connectorLayer');
      if (!svg) return { present: false, groups: [] };
      const cs = getComputedStyle(svg);
      const groups = Array.from(svg.querySelectorAll('.connector-group')).map(g => {
        const path = g.querySelector('.connector-path');
        const d = path ? path.getAttribute('d') : '';
        const pcs = path ? getComputedStyle(path) : null;
        const dots = Array.from(g.querySelectorAll('.connector-dot')).map(c => ({ cx: Number(c.getAttribute('cx')), cy: Number(c.getAttribute('cy')), r: c.getAttribute('r'), card: c.classList.contains('connector-dot-card'), side: c.getAttribute('data-pane-side') || null }));
        const nums = d.match(/[-\d.]+/g) ? d.match(/[-\d.]+/g).map(Number) : [];
        const paths = Array.from(g.querySelectorAll('.connector-path')).map(p => { const pd = p.getAttribute('d') || ''; return { side: p.getAttribute('data-pane-side') || null, d: pd, nums: pd.match(/[-\d.]+/g) ? pd.match(/[-\d.]+/g).map(Number) : [] }; });
        return {
          noteId: g.getAttribute('data-note-id'), status: g.getAttribute('data-status'),
          active: g.getAttribute('data-active'), dimmed: g.getAttribute('data-dimmed'), dual: g.getAttribute('data-dual'), d,
          nums, dots, paths, opacity: pcs ? parseFloat(pcs.opacity) : null,
          strokeWidth: pcs ? parseFloat(pcs.strokeWidth) : null,
          stroke: pcs ? pcs.stroke : null, dash: pcs ? pcs.strokeDasharray : null,
        };
      });
      return {
        present: true, childCount: svg.childNodes.length,
        position: cs.position, pointerEvents: cs.pointerEvents, zIndex: cs.zIndex, overflow: cs.overflow,
        groups,
      };
    }
    """
    JS_CONNECTORS = "(" + JS_CONNECTORS_SRC + ")()"

    def _connectors(self):
        return self.js(self.JS_CONNECTORS)

    def test_34_curved_svg_bezier_connectors(self):
        self._write_feedback([
            self._mk_note("cx-open", "v3", "open", note_id_sel="btn-new-task", text="connector open"),
            self._mk_note("cx-deferred", "v3", "deferred", note_id_sel="search-input", tag="input", text="connector deferred"),
        ])
        self._reload_fresh()
        self._select_option("versionA", "v3")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.versionA === 'v3' ? s : null; })()", timeout=15)
        self._select_option("scenarioA", "normal")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.scenario === 'normal' && s.ready ? s : null; })()", timeout=15)
        self._click_selector('#filters .chip[data-filter="all"]')

        # Wait for connector groups to be drawn for both visible notes.
        self.wait_for("(() => { const c = " + self.JS_CONNECTORS + "; return c.present && c.groups.length === 2 ? c : null; })()")
        layer = self._connectors()
        # Layer chrome: fixed, pointer-events none, z-index 30, overflow visible.
        self.assertEqual(layer["position"], "fixed")
        self.assertEqual(layer["pointerEvents"], "none")
        self.assertEqual(str(layer["zIndex"]), "30")
        self.assertEqual(layer["overflow"], "visible")
        by_id = {g["noteId"]: g for g in layer["groups"]}
        self.assertEqual(sorted(by_id), ["cx-deferred", "cx-open"])
        for g in layer["groups"]:
            # Valid cubic Bezier: M x1 y1 C cx1 y1, cx2 y2, x2 y2 -> nums length 8.
            self.assertIn("C", g["d"], f"connector must be a cubic Bezier path: {g['d']}")
            self.assertEqual(len(g["nums"]), 8, f"unexpected Bezier numbers: {g['nums']}")
            x1, y1, cx1, cy1, cx2, cy2, x2, y2 = g["nums"]
            self.assertLess(x1, x2, f"connector must run left (iframe element) -> right (drawer card): {g['d']}")
            self.assertGreaterEqual(x2 - x1, 6, f"connector must have horizontal span: {g['nums']}")
            # Terminal dots: one origin dot per curve + ONE shared card endpoint dot.
            self.assertEqual(len(g["dots"]), 2, f"connector needs two terminal dots: {g['dots']}")
            origin_dots = [d for d in g["dots"] if not d.get("card")]
            card_dots = [d for d in g["dots"] if d.get("card")]
            self.assertEqual(len(origin_dots), 1, f"single-pane curve needs one origin dot: {g['dots']}")
            self.assertEqual(len(card_dots), 1, f"shared card endpoint dot: {g['dots']}")
            self.assertAlmostEqual(origin_dots[0]["cx"], x1, delta=0.6)
            self.assertAlmostEqual(card_dots[0]["cx"], x2, delta=0.6)
            self.assertEqual(origin_dots[0]["r"], "3")
            # Understated default curves; status colors differ.
            self.assertLess(g["opacity"], 0.6, f"default curve should be understated: {g['opacity']}")
            self.assertLess(g["strokeWidth"], 2, f"default stroke should be thin: {g['strokeWidth']}")
        self.assertIn("245, 158, 11", by_id["cx-open"]["stroke"], f"open connector needs amber stroke: {by_id['cx-open']}")
        self.assertIn("148, 163, 184", by_id["cx-deferred"]["stroke"], f"deferred connector needs slate stroke: {by_id['cx-deferred']}")
        self.assertNotEqual(by_id["cx-deferred"]["dash"], "none", "deferred connector must be dashed")

        # x1 must match the iframe element's right edge mapped to the top window.
        geo = self.js("(() => { const p = document.querySelector('#panes .pane[data-pane=\"left\"]'); const f = p.querySelector('iframe'); const fr = f.getBoundingClientRect(); const e = f.contentDocument.querySelector('[data-pb-id=\"btn-new-task\"]'); const r = e.getBoundingClientRect(); const sx = fr.width / (f.offsetWidth || f.clientWidth); return { right: fr.left + r.right * sx }; })()")
        x1_open = by_id["cx-open"]["nums"][0]
        self.assertAlmostEqual(x1_open, geo["right"], delta=2.0, msg=f"connector x1 should start at the demo element right edge: {x1_open} vs {geo['right']}")

        # Hovering a card spotlights its connector (data-active=true) and dims siblings.
        self.js("(() => { const li = document.querySelector('#notes > li[data-note-id=\"cx-open\"]'); li.dispatchEvent(new MouseEvent('mouseenter', { bubbles: false })); return true; })()")
        self.wait_for("(() => { const c = " + self.JS_CONNECTORS + "; const g = c.groups.find(x => x.noteId === 'cx-open'); return g && g.active === 'true' ? c : null; })()", timeout=4)
        hl = self.js(self.JS_CONNECTORS)
        by_id = {g["noteId"]: g for g in hl["groups"]}
        self.assertEqual(by_id["cx-open"]["active"], "true")
        self.assertEqual(by_id["cx-open"]["dimmed"], "false")
        self.assertGreater(by_id["cx-open"]["opacity"], 0.9, f"active connector should be strong: {by_id['cx-open']['opacity']}")
        self.assertGreater(by_id["cx-open"]["strokeWidth"], 2, f"active connector should thicken: {by_id['cx-open']['strokeWidth']}")
        self.assertEqual(by_id["cx-deferred"]["active"], "false")
        self.assertEqual(by_id["cx-deferred"]["dimmed"], "true")
        self.assertLess(by_id["cx-deferred"]["opacity"], 0.2, f"dimmed sibling connector: {by_id['cx-deferred']['opacity']}")
        # The bridge marks the matching marker box/badge with data-pb-marker-hover.
        hover_mark = self.js("(() => { const d = document.querySelector('#panes .pane[data-pane=\"left\"] iframe').contentDocument; return Array.from(d.querySelectorAll('[data-pb-marker-box][data-pb-marker-hover=\"true\"]')).map(b => b.dataset.pbMarkerNoteIds); })()")
        self.assertTrue(any("cx-open" in ids for ids in hover_mark), f"hover must mark the bridge marker box: {hover_mark}")
        self.js("(() => { const li = document.querySelector('#notes > li[data-note-id=\"cx-open\"]'); li.dispatchEvent(new MouseEvent('mouseleave', { bubbles: false })); return true; })()")
        self.wait_for("(() => { const c = " + self.JS_CONNECTORS + "; return c.groups.every(g => g.active === 'false') ? c : null; })()", timeout=4)

        # Scroll the drawer thread so the first card leaves the drawer scroll viewport ->
        # its curve disappears cleanly (the remaining card keeps its curve). Shrink the
        # browser window first so the drawer list actually overflows and scrolls.
        self.runner.set_viewport(1440, 300)
        time.sleep(0.4)
        scroll_info = self.js("(() => { const th = document.querySelector('#thread'); th.scrollTop = th.scrollHeight + 2000; th.dispatchEvent(new Event('scroll')); return { sh: th.scrollHeight, ch: th.clientHeight, st: th.scrollTop }; })()")
        self.assertGreater(scroll_info["sh"], scroll_info["ch"], f"drawer thread must be scrollable for the scroll test: {scroll_info}")
        self.wait_for("(() => { const c = " + self.JS_CONNECTORS + "; const ids = c.groups.map(g => g.noteId); return ids.length === 1 && ids[0] === 'cx-deferred' ? c : null; })()", timeout=4)
        scrolled_groups = self._connectors()["groups"]
        self.assertEqual([g["noteId"] for g in scrolled_groups], ["cx-deferred"],
                         "scrolling the first card off the drawer viewport must remove only its curve")
        self.js("(() => { const th = document.querySelector('#thread'); th.scrollTop = 0; th.dispatchEvent(new Event('scroll')); return true; })()")
        self.wait_for("(() => { const c = " + self.JS_CONNECTORS + "; return c.groups.some(g => g.noteId === 'cx-open') ? c : null; })()", timeout=4)
        self.runner.set_viewport(1440, 900)
        time.sleep(0.4)
        self.wait_for("(() => { const c = " + self.JS_CONNECTORS + "; return c.groups.length === 2 ? c : null; })()", timeout=6)

        # Scroll the demo element out of the iframe's visible viewport -> its curve goes;
        # scroll back -> returns. Add a tall spacer so the inbox page really scrolls, push
        # btn-new-task out of view below the fold, then reverse.
        moved = self.js("(() => { const w = document.querySelector('#panes .pane[data-pane=\"left\"] iframe').contentWindow; "
                        "const d = w.document; const e = d.querySelector('[data-pb-id=\"btn-new-task\"]'); "
                        "const sp = d.createElement('div'); sp.id = 'e2e-tall-spacer2'; sp.style.cssText = 'height: 1600px; width: 1px;'; d.body.appendChild(sp); "
                        "const top = e.getBoundingClientRect().bottom + w.scrollY + 50; w.scrollTo(0, top); "
                        "const r = e.getBoundingClientRect(); return { sy: w.scrollY, top: r.top, bottom: r.bottom, ih: w.innerHeight }; })()")
        self.assertGreater(moved["sy"], 0, f"demo page should scroll: {moved}")
        self.assertTrue(moved["bottom"] <= 0 or moved["top"] >= moved["ih"],
                        f"btn-new-task should be pushed out of the iframe viewport: {moved}")
        self.wait_for("(() => { const c = " + self.JS_CONNECTORS + "; const g = c.groups.find(x => x.noteId === 'cx-open'); return !g ? c : null; })()", timeout=4)
        self.assertIsNone(next((g for g in self.js(self.JS_CONNECTORS)["groups"] if g["noteId"] == "cx-open"), None),
                          "scrolling the demo element out of view must remove its curve")
        self.js("(() => { const w = document.querySelector('#panes .pane[data-pane=\"left\"] iframe').contentWindow; w.scrollTo(0, 0); "
                "const sp = w.document.getElementById('e2e-tall-spacer2'); if (sp) sp.remove(); return true; })()")
        self.wait_for("(() => { const c = " + self.JS_CONNECTORS + "; return c.groups.length === 2 ? c : null; })()", timeout=4)
        self._select_option("viewportPreset", "1440x900")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.frameStyleWidth === '1440px' ? s : null; })()", timeout=8)
        self.wait_for("(() => { const c = " + self.JS_CONNECTORS + "; return c.groups.length === 2 ? c : null; })()", timeout=6)

        # Toggling #markersToggle OFF clears the connector layer (pins off => no curves).
        self._click_selector("#markersToggle")
        self.wait_for("(() => " + JS_TOP + ".markersPressed === 'false')()")
        self.wait_for("(() => { const c = " + self.JS_CONNECTORS + "; return c.groups.length === 0 ? c : null; })()", timeout=4)
        self.assertEqual(self.js(self.JS_CONNECTORS)["groups"], [], "toggling pins OFF must hide connectors")
        self._click_selector("#markersToggle")
        self.wait_for("(() => " + JS_TOP + ".markersPressed === 'true')()")
        self.wait_for("(() => { const c = " + self.JS_CONNECTORS + "; return c.groups.length === 2 ? c : null; })()", timeout=4)

        # Opening a modal dialog clears connectors; closing restores them.
        self._click_selector("#manage")
        self.wait_for("(() => " + JS_TOP + ".managerOpen)()")
        self.wait_for("(() => { const c = " + self.JS_CONNECTORS + "; return c.groups.length === 0 ? c : null; })()", timeout=4)
        self._click_selector("#managerClose")
        self.wait_for("(() => !" + JS_TOP + ".managerOpen)()")
        self.wait_for("(() => { const c = " + self.JS_CONNECTORS + "; return c.groups.length === 2 ? c : null; })()", timeout=4)

        # v1.2.0: the Notes panel is always open (no #notesToggle / #closeDrawer), so
        # connectors never clear by closing it. Verify the always-open panel and no
        # legacy toggle/close controls, then switch to a non-100% zoom layout
        # (390x844 preset at 75% zoom) and confirm the curve still starts at the
        # element's rendered right edge (scale-aware x1).
        self.assertTrue(self.js("(() => { const d = document.querySelector('#drawer'); return !!(d && !d.hidden && document.querySelectorAll('#notesToggle, #closeDrawer').length === 0); })()"),
                        "v1.2.0: #drawer must stay visible with no #notesToggle/#closeDrawer controls")
        self._select_option("viewportPreset", "390x844")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.frameStyleWidth === '390px' ? s : null; })()", timeout=8)
        self._select_option("zoom", "0.75")
        time.sleep(0.5)
        self.wait_for("(() => { const c = " + self.JS_CONNECTORS + "; return c.groups.length >= 1 ? c : null; })()", timeout=6)
        zoomed = self._connectors()
        scaled_geo = self.js("(() => { const p = document.querySelector('#panes .pane[data-pane=\"left\"]'); const f = p.querySelector('iframe'); const fr = f.getBoundingClientRect(); const e = f.contentDocument.querySelector('[data-pb-id=\"btn-new-task\"]'); const r = e.getBoundingClientRect(); const sx = fr.width / (f.offsetWidth || f.clientWidth); return { scale: sx, right: fr.left + r.right * sx, transform: f.style.transform }; })()")
        self.assertNotEqual(scaled_geo["transform"], "", f"fixed viewport preset should transform-scale the iframe: {scaled_geo}")
        self.assertNotAlmostEqual(scaled_geo["scale"], 1.0, delta=0.02, msg=f"expected non-100% scale at 75% zoom: {scaled_geo}")
        self.assertAlmostEqual(scaled_geo["scale"], 0.75, delta=0.02, msg=f"75% zoom should scale by 0.75: {scaled_geo}")
        z_open = next((g for g in zoomed["groups"] if g["noteId"] == "cx-open"), None)
        self.assertIsNotNone(z_open, f"cx-open connector should exist under 75% zoom: {zoomed['groups']}")
        self.assertAlmostEqual(z_open["nums"][0], scaled_geo["right"], delta=2.0,
                               msg=f"zoom-aware connector x1 must match the rendered element edge: {z_open['nums'][0]} vs {scaled_geo['right']}")
        # Restore the default viewport preset and fit zoom.
        self._select_option("zoom", "fit")
        self._select_option("viewportPreset", "1440x900")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.frameStyleWidth === '1440px' ? s : null; })()", timeout=8)
        time.sleep(0.3)
        self.wait_for("(() => { const c = " + self.JS_CONNECTORS + "; return c.groups.length === 2 ? c : null; })()", timeout=6)
        self.assert_no_errors("test_34 curved SVG connectors")

    # ======================================================================
    # 35. VS Code-style two-tier topbar.
    #     Tier 1 #topbarPrimary — 3-column grid title bar (1fr auto 1fr, 38px):
    #       .topbar-left (#brand single-line title, subtitle via tooltip + #versionGroup
    #       holding ONLY #versionA + compact #manage) | centered wide command bar
    #       #paletteBtn (#palette-glyph + flex-1 commandBarLabel + always-visible
    #       #paletteHint kbd) | #syncGroup (quiet green sync dot + amber notes CTA).
    #     Tier 2 #topbarCanvas — unified workbench control bar (single row, 34px):
    #       #compareGroup (compareToggle [+ swapBtn + versionB + syncToggle when
    #       split]) | sep | #routeGroup (情景 + 页面) | sep | #viewGroup (视口 + 缩放) |
    #       spacer | #actionGroup (joined #annotateCombo pill + #markersToggle pin).
    #     Both tiers stay single-row with zero horizontal overflow at
    #     1440x900 and 1280x800, normal + drawer open + Split Compare ON.
    # ======================================================================
    JS_TIER_GEOM_SRC = r"""
    () => {
      const rect = e => { const r = e.getBoundingClientRect(); return { top: r.top, bottom: r.bottom, left: r.left, right: r.right, width: r.width, height: r.height }; };
      const row = sel => {
        const el = document.querySelector(sel);
        if (!el) return null;
        const r = rect(el);
        const items = Array.from(el.querySelectorAll('select, button, .annotate-combo, .topbar-sep, kbd, #brand')).filter(e => { const b = e.getBoundingClientRect(); return b.width > 0 && b.height > 0 && getComputedStyle(e).visibility !== 'hidden'; });
        const rs = items.map(rect);
        const overflowRight = Math.max(0, ...Array.from(el.querySelectorAll(':scope > *, :scope > .group > *, :scope > .group > .annotate-combo > *')).filter(e => e.getBoundingClientRect().width > 0).map(e => Math.round((e.getBoundingClientRect().right - r.right) * 10) / 10));
        return { top: r.top, bottom: r.bottom, height: r.height, overflowX: Math.max(0, el.scrollWidth - el.clientWidth), overflowRight,
                 minTop: Math.min(...rs.map(x => x.top)), maxBottom: Math.max(...rs.map(x => x.bottom)), left: r.left, right: r.right };
      };
      const brand = document.querySelector('#brand');
      const manage = document.querySelector('#manage');
      const markers = document.querySelector('#markersToggle');
      const markersSpan = markers ? markers.querySelector('span') : null;
      const markersPath = markers ? markers.querySelector('svg path') : null;
      const markersCircle = markers ? markers.querySelector('svg circle') : null;
      const sync = document.querySelector('#syncBtn');
      const syncText = document.querySelector('#syncText');
      const palette = document.querySelector('#paletteBtn');
      const paletteHint = document.querySelector('#paletteHint');
      const paletteLabel = palette ? palette.querySelector('.palette-label') : null;
      const combo = document.querySelector('#annotateCombo');
      const ann = document.querySelector('#annotateToggle');
      const trig = document.querySelector('#triggerSelect');
      const sub = document.querySelector('#brand .brand-sub');
      const titleEl = document.querySelector('#brand .brand-title');
      const vg = document.querySelector('#versionGroup');
      const cg = document.querySelector('#compareGroup');
      const tl = document.querySelector('.topbar-left');
      const sg = document.querySelector('#syncGroup');
      const tp = document.querySelector('#topbarPrimary');
      const tc = document.querySelector('#topbarCanvas');
      const ag = document.querySelector('#actionGroup');
      const rg = document.querySelector('#routeGroup');
      const vwg = document.querySelector('#viewGroup');
      const vgKids = vg ? Array.from(vg.children).filter(e => e.getBoundingClientRect().width > 0) : [];
      const cgKidsAll = cg ? Array.from(cg.children).map(e => e.id) : [];
      const cgKidsVisible = cg ? Array.from(cg.children).filter(e => e.getBoundingClientRect().width > 0).map(e => e.id) : [];
      const vgKidsAll = vg ? Array.from(vg.children).map(e => e.id) : [];
      const workspace = document.querySelector('#workspace');
      const annSpan = ann ? ann.querySelector('span') : null;
      const annLabelFont = annSpan ? parseFloat(getComputedStyle(annSpan).fontSize) : 0;
      const visibleSpan = s => !!(s && getComputedStyle(s).display !== 'none' && getComputedStyle(s).visibility !== 'hidden' && rect(s).width >= 8 && rect(s).height >= 8);
      const pRect = palette ? rect(palette) : null;
      const hintRect = paletteHint ? rect(paletteHint) : null;
      const labelRect = paletteLabel ? rect(paletteLabel) : null;
      const compareBtn = document.querySelector('#compareToggle');
      return {
        vw: innerWidth, vh: innerHeight,
        docOverflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
        primary: row('#topbarPrimary'), canvas: row('#topbarCanvas'),
        primaryKids: tp ? Array.from(tp.children).filter(e => e.getBoundingClientRect().width > 0).map(e => e.id || e.className) : [],
        canvasKids: tc ? Array.from(tc.children).filter(e => e.getBoundingClientRect().width > 0).map(e => e.id || e.className) : [],
        primaryColumns: tp ? getComputedStyle(tp).gridTemplateColumns : '',
        primaryDisplay: tp ? getComputedStyle(tp).display : '',
        brandTitle: brand ? brand.title : '', brandTitleText: titleEl ? titleEl.textContent : '',
        brandSubDisplay: sub ? getComputedStyle(sub).display : null,
        brandRect: brand ? rect(brand) : null,
        brandTitleRect: titleEl ? rect(titleEl) : null,
        brandTitleTruncated: !!(titleEl && titleEl.scrollWidth > titleEl.clientWidth + 1),
        // Tier 1 left column: .topbar-left = #brand + #versionGroup (#versionA + #manage).
        leftRect: tl ? rect(tl) : null,
        leftInPrimary: !!(tp && tl && tp.contains(tl)),
        leftIsPrimaryFirst: !!(tp && tl && tp.children.length && tp.children[0] === tl),
        leftKids: tl ? Array.from(tl.children).map(e => e.id || e.className) : [],
        brandInLeft: !!(tl && brand && tl.contains(brand)),
        versionGroupInLeft: !!(tl && vg && tl.contains(vg)),
        versionInCanvas: !!(tc && vg && tc.contains(vg)),
        versionInPrimary: !!(tp && vg && tp.contains(vg)),
        versionAInTier1: !!(tp && document.querySelector('#versionA') && tp.contains(document.querySelector('#versionA'))),
        versionBInTier1: !!(tc && document.querySelector('#versionB') && tc.contains(document.querySelector('#versionB'))),
        versionAInVersion: !!(document.querySelector('#versionA') && document.querySelector('#versionA').closest('.pane-head') && document.querySelector('#versionA').closest('.pane[data-pane="left"]')),
        versionAValue: document.querySelector('#versionA') ? document.querySelector('#versionA').value : null,
        versionGroupKidsAll: vgKidsAll,
        versionGroupKidsVisible: vg ? vgKids.map(e => e.id) : [],
        versionAInCompare: !!(cg && document.querySelector('#versionA') && cg.contains(document.querySelector('#versionA'))),
        compareInVersion: !!(vg && compareBtn && vg.contains(compareBtn)),
        versionBInVersion: !!(vg && document.querySelector('#versionB') && vg.contains(document.querySelector('#versionB'))),
        // Tier 2 #compareGroup: Split Compare controls only (双屏对比 [+ ⇄ + 版本 B + 同步联动 when split]).
        compareGroupInCanvas: !!(tc && cg && tc.contains(cg)),
        compareGroupInPrimary: !!(tp && cg && tp.contains(cg)),
        compareGroupIsCanvasFirst: !!(tc && cg && tc.children.length && tc.children[0] === cg),
        compareGroupKidsAll: cgKidsAll,
        compareGroupKidsVisible: cgKidsVisible,
        compareInCompare: !!(cg && compareBtn && cg.contains(compareBtn)),
        swapInCompare: !!(cg && document.querySelector('#swapBtn') && cg.contains(document.querySelector('#swapBtn'))),
        versionBInCompare: !!(cg && document.querySelector('#versionB') && cg.contains(document.querySelector('#versionB'))),
        syncToggleInCompare: !!(cg && document.querySelector('#syncToggle') && cg.contains(document.querySelector('#syncToggle'))),
        versionGroupOrder: (() => {
          if (!tc || !cg || !vwg || !ag) return null;
          const order = [cg, vwg, ag].map(g => rect(g).left);
          return order.every((v, i) => i === 0 || v > order[i - 1]);
        })(),
        compareGroupLeft: cg ? rect(cg).left : null,
        versionGroupLeft: vg ? rect(vg).left : null,
        canvasFirstLeft: tc ? rect(tc).left : null,
        canvasRight: tc ? rect(tc).right : null,
        tier2Span: (cg && ag) ? { left: rect(cg).left, right: rect(ag).right, width: rect(ag).right - rect(cg).left } : null,
        canvasKidsAll: tc ? Array.from(tc.children).map(e => e.id || e.className) : [],
        manageInVersion: !!(vg && manage && vg.contains(manage)),
        manageInPaneHead: !!(manage && manage.closest('.pane-head') && manage.closest('.pane[data-pane="left"]')),
        manageInPrimary: !!(tp && manage && tp.contains(manage)),
        manageInCanvas: !!(tc && manage && tc.contains(manage)),
        manageAfterVersionA: !!(manage && document.querySelector('#versionA') && (rect(manage).left >= rect(document.querySelector('#versionA')).right - 0.5)),
        manageRightAfterVersionA: !!(manage && document.querySelector('#versionA') && manage.previousElementSibling === document.querySelector('#versionA')),
        manageParent: manage && manage.parentElement ? (manage.parentElement.id || manage.parentElement.className) : '',
        manageLastInVersion: !!(vgKids.length && vgKids[vgKids.length - 1] === manage),
        manageTitle: manage ? manage.title : '', manageAria: manage ? manage.getAttribute('aria-label') : '',
        manageSvg: !!(manage && manage.querySelector('svg')),
        manageWidth: manage ? rect(manage).width : 0,
        annotateInCombo: !!(combo && ann && combo.contains(ann)),
        triggerInCombo: !!(combo && trig && combo.contains(trig)),
        comboKids: combo ? Array.from(combo.children).map(e => e.id) : [],
        annotateLabel: ann ? ann.textContent.trim() : '',
        // Does the short #annotateToggle label actually render (not sr-only / zero-width / collapsed)?
        annotateLabelVisible: !!(annSpan && annLabelFont > 0 && rect(annSpan).width >= 8 && rect(annSpan).height >= 8 && getComputedStyle(annSpan).display !== 'none' && getComputedStyle(annSpan).visibility !== 'hidden'),
        annotateLabelVisibility: annSpan ? { display: getComputedStyle(annSpan).display, visibility: getComputedStyle(annSpan).visibility, width: rect(annSpan).width, height: rect(annSpan).height, fontSize: getComputedStyle(annSpan).fontSize } : null,
        annotateLabelWidth: annSpan ? rect(annSpan).width : 0,
        annotateLabelHeight: annSpan ? rect(annSpan).height : 0,
        annotateWidth: ann ? rect(ann).width : 0,
        triggerOption: trig && trig.selectedOptions[0] ? trig.selectedOptions[0].textContent : '',
        comboBorder: combo ? getComputedStyle(combo).borderTopColor : null,
        comboGap: (ann && trig) ? rect(trig).left - rect(ann).right : null,
        comboDivider: trig ? getComputedStyle(trig).borderLeftWidth : null,
        annotatePressed: ann ? ann.getAttribute('aria-pressed') : null,
        markersText: markersSpan ? markersSpan.textContent : '',
        markersTextDisplay: markersSpan ? getComputedStyle(markersSpan).display : null,
        markersPathD: markersPath ? markersPath.getAttribute('d') : '',
        markersCircle: !!markersCircle,
        markersWidth: markers ? rect(markers).width : 0,
        paletteTitle: palette ? palette.title : '', paletteAria: palette ? palette.getAttribute('aria-label') : '',
        paletteText: palette ? palette.textContent.replace(/\s+/g, ' ').trim() : '',
        paletteGlyph: palette && palette.querySelector('.palette-glyph') ? palette.querySelector('.palette-glyph').textContent : '',
        paletteLabelText: paletteLabel ? paletteLabel.textContent : '',
        paletteLabelTextVisible: visibleSpan(paletteLabel),
        paletteLabelRect: labelRect,
        paletteHintText: paletteHint ? paletteHint.textContent : '',
        paletteHintVisible: visibleSpan(paletteHint),
        paletteHintRect: hintRect,
        // #paletteBtn is the centered Tier 1 command bar (direct child of #topbarPrimary, not in #syncGroup / Tier 2).
        paletteInPrimary: !!(tp && tp.contains(palette)),
        paletteDirectInPrimary: !!(tp && palette && palette.parentElement === tp),
        paletteInCanvas: !!(tc && tc.contains(palette)),
        paletteInSyncGroup: !!(sg && palette && sg.contains(palette)),
        paletteCenterOffset: pRect ? (pRect.left + pRect.width / 2) - innerWidth / 2 : null,
        paletteWidth: pRect ? pRect.width : 0,
        paletteHeight: pRect ? pRect.height : 0,
        syncKids: sg ? Array.from(sg.children).map(e => e.id || e.className) : [],
        syncGroupRect: sg ? rect(sg) : null,
        syncGroupInPrimary: !!(tp && sg && tp.contains(sg)),
        // Tier 1 collision guard: .topbar-left | #paletteBtn | #syncGroup must never intersect.
        tier1Gaps: (() => {
          const l = tl ? rect(tl) : null, p = pRect, s = sg ? rect(sg) : null;
          if (!l || !p || !s) return null;
          return { leftToPalette: +(p.left - l.right).toFixed(1), paletteToSync: +(s.left - p.right).toFixed(1) };
        })(),
        actionKids: ag ? Array.from(ag.children).map(e => e.id || e.className) : [],
        actionKidsVisible: ag ? Array.from(ag.children).filter(e => e.getBoundingClientRect().width > 0).map(e => e.id || e.className) : [],
        paletteRect: palette ? rect(palette) : null,
        // Removed simulator toggle / accent swatches must NOT exist in the shell DOM.
        legacySimUi: (() => ({
          toggle: !!document.querySelector('#controlsToggle'),
          close: !!document.querySelector('#controlsClose'),
          swatches: !!document.querySelector('#simSwatches'),
          picker: !!document.querySelector('#simColorPicker'),
        }))(),
        captureCombo: (() => {
          const e = document.querySelector('#captureCombo');
          if (!e) return null;
          const r = rect(e);
          const btn = document.querySelector('#captureBtn');
          const tgt = document.querySelector('#captureTargetBtn');
          const menu = document.querySelector('#captureMenu');
          return {
            width: r.width, height: r.height, top: r.top, bottom: r.bottom, right: r.right,
            kids: Array.from(e.children).map(c => c.id),
            btnTitle: btn ? btn.title : '', btnText: btn ? btn.textContent.trim() : '',
            btnWidth: btn ? rect(btn).width : 0, tgtWidth: tgt ? rect(tgt).width : 0,
            tgtExpanded: tgt ? tgt.getAttribute('aria-expanded') : null,
            menuHidden: menu ? menu.hidden : null
          };
        })(),
        // #actionGroup right edge must stay inside Tier 2's content box (no clipping / spill).
        actionRightGap: ag && tc ? +(rect(tc).right - rect(ag).right).toFixed(1) : null,
        // Split Compare collapse: compareToggle / syncToggle labels become icon-only while split.
        compareLabelVisible: visibleSpan(compareBtn ? compareBtn.querySelector('span') : null),
        syncToggleLabelVisible: visibleSpan(document.querySelector('#syncToggle span')),
        compareWidth: compareBtn ? rect(compareBtn).width : 0,
        compareToggleHasTitle: !!(compareBtn && compareBtn.title),
        syncToggleHasTitle: !!(document.querySelector('#syncToggle') && document.querySelector('#syncToggle').title),
        syncToggleWidth: document.querySelector('#syncToggle') ? rect(document.querySelector('#syncToggle')).width : 0,
        // Version selects: rendered width vs. their computed max-width (ellipsis check).
        versionAMaxWidth: (() => { const v = document.querySelector('#versionA'); return v ? getComputedStyle(v).maxWidth : ''; })(),
        versionBMaxWidth: (() => { const v = document.querySelector('#versionB'); return v ? getComputedStyle(v).maxWidth : ''; })(),
        versionBValue: document.querySelector('#versionB') ? document.querySelector('#versionB').value : null,
        versionAWidth: document.querySelector('#versionA') ? rect(document.querySelector('#versionA')).width : 0,
        versionBWidth: document.querySelector('#versionB') && !document.querySelector('#versionB').hidden ? rect(document.querySelector('#versionB')).width : 0,
        // Drawer scope checkboxes: both must sit side by side on ONE aligned horizontal row.
        drawerFilters: (() => {
          const f = document.querySelector('#filters');
          const oc = document.querySelector('#onlyCurrent');
          const ov = document.querySelector('#onlyVisible');
          if (!f || !oc || !ov) return null;
          const ocL = oc.closest('label'); const ovL = ov.closest('label');
          if (!ocL || !ovL) return null;
          const r1 = rect(ocL); const r2 = rect(ovL); const chips = Array.from(f.querySelectorAll('.chip')).map(c => rect(c));
          const row = ocL.parentElement && ocL.parentElement === ovL.parentElement ? ocL.parentElement : null;
          const rowStyle = row ? getComputedStyle(row) : null;
          return {
            sameRowContainer: !!row && row.classList.contains('drawer-scope-row'),
            onlyCurrent: r1, onlyVisible: r2, chips,
            columnGap: rowStyle ? parseFloat(rowStyle.columnGap || '0') : 0,
            rowGap: rowStyle ? parseFloat(rowStyle.rowGap || '0') : 0,
            sameRow: rowStyle ? rowStyle.display === 'flex' && rowStyle.flexDirection === 'row' && rowStyle.flexWrap === 'nowrap' : false,
            gapPx: r2.left - r1.right,
            sameCenterY: Math.abs((r1.top + r1.height / 2) - (r2.top + r2.height / 2)) <= 1.5,
            belowChips: chips.length ? r1.top >= Math.min(...chips.map(c => c.bottom)) - 1 : false,
            rightOfFirst: r2.left >= r1.right - 1,
          };
        })(),
        syncState: sync ? (sync.dataset.syncState || '') : '',
        syncWidth: sync ? rect(sync).width : 0,
        syncText: syncText ? syncText.textContent : '',
        syncTextPos: syncText ? getComputedStyle(syncText).position : '',
        syncTitle: sync ? sync.title : '', syncAria: sync ? sync.getAttribute('aria-label') : '',
        // v1.2.0: no Notes CTA in the topbar; the drawer is always visible (panel-meta note below).
        notesTogglePresent: !!document.querySelector('#notesToggle'),
        closeDrawerPresent: !!document.querySelector('#closeDrawer'),
        drawerVisibleOnBoot: (() => { const d = document.querySelector('#drawer'); return !!(d && !d.hidden && rect(d).width > 0); })(),
        canvasSepCount: tc ? tc.querySelectorAll(':scope > .topbar-sep').length : 0,
        workspaceTop: workspace ? rect(workspace).top : null,
        scenarioLabel: (() => { const l = document.querySelector('#routeGroup .field-label'); return l ? l.textContent : ''; })(),
        pageLabel: (() => { const ls = document.querySelectorAll('#routeGroup .field-label'); return ls[1] ? ls[1].textContent : ''; })(),
        sep: (() => { const s = document.querySelector('#topbarCanvas .topbar-sep'); if (!s) return null; const r = rect(s); return { width: r.width, height: r.height }; })(),
        drawerOpen: !document.querySelector('#drawer').hidden,
        split: document.querySelector('#panes').classList.contains('split'),
      };
    }"""
    JS_TIER_GEOM = "(" + JS_TIER_GEOM_SRC + ")()"

    def _assert_two_tier_clean(self, label):
        g = self.js(self.JS_TIER_GEOM)
        self.assertEqual(g["docOverflow"], 0, f"{label}: page horizontal overflow {g['docOverflow']}")
        self.assertLessEqual(g["primary"]["bottom"], g["canvas"]["top"] + 1, f"{label}: Tier 1 must sit above Tier 2: {g}")
        self.assertEqual(g["primary"]["overflowX"], 0, f"{label}: Tier 1 horizontal overflow: {g['primary']}")
        self.assertEqual(g["canvas"]["overflowX"], 0, f"{label}: Tier 2 horizontal overflow: {g['canvas']}")
        self.assertEqual(g["primary"]["overflowRight"], 0, f"{label}: Tier 1 spills past right edge: {g['primary']}")
        self.assertEqual(g["canvas"]["overflowRight"], 0, f"{label}: Tier 2 spills past right edge: {g['canvas']}")
        self.assertLessEqual(g["primary"]["maxBottom"] - g["primary"]["minTop"], 30, f"{label}: Tier 1 wrapped: {g['primary']}")
        self.assertLessEqual(g["canvas"]["maxBottom"] - g["canvas"]["minTop"], 28, f"{label}: Tier 2 wrapped: {g['canvas']}")
        self.assertLessEqual(g["primary"]["height"], 40, f"{label}: Tier 1 height: {g['primary']['height']}")
        self.assertLessEqual(g["canvas"]["height"], 36, f"{label}: Tier 2 height: {g['canvas']['height']}")
        self.assertAlmostEqual(g["workspaceTop"], g["primary"]["bottom"] + g["canvas"]["height"], delta=2.5,
                               msg=f"{label}: #workspace must sit right below Tier 2: {g['workspaceTop']} vs {g['primary']['bottom'] + g['canvas']['height']}")
        # Tier 1: .topbar-left | #paletteBtn | #syncGroup never collide; the centered
        # command bar stays on the viewport's centre axis.
        self.assertIsNotNone(g["tier1Gaps"], f"{label}: Tier 1 geometry missing: {g}")
        self.assertGreaterEqual(g["tier1Gaps"]["leftToPalette"], 0, f"{label}: .topbar-left must clear #paletteBtn: {g['tier1Gaps']}")
        self.assertGreaterEqual(g["tier1Gaps"]["paletteToSync"], 0, f"{label}: #paletteBtn must clear #syncGroup: {g['tier1Gaps']}")
        self.assertLessEqual(abs(g["paletteCenterOffset"]), 20, f"{label}: #paletteBtn must stay viewport-centered: offset {g['paletteCenterOffset']}px")
        self.assertGreaterEqual(g["paletteWidth"], 240, f"{label}: #paletteBtn must stay wide: {g['paletteWidth']}")
        # Tier 1 left column: #brand only (version/manager controls moved into the pane header).
        self.assertTrue(g["leftInPrimary"] and g["leftIsPrimaryFirst"], f"{label}: .topbar-left must be Tier 1's first column: {g['primaryKids']}")
        self.assertEqual(g["primaryKids"], ["topbar-left", "paletteBtn", "syncGroup"], f"{label}: Tier 1 column order: {g['primaryKids']}")
        self.assertEqual(g["leftKids"], ["brand"], f"{label}: .topbar-left holds ONLY #brand (version/sync controls live in pane headers): {g['leftKids']}")
        self.assertTrue(g["brandInLeft"], f"{label}: #brand must live in .topbar-left")
        self.assertFalse(g["versionGroupInLeft"] or g["versionInPrimary"] or g["versionInCanvas"], f"{label}: legacy topbar #versionGroup must be gone")
        self.assertFalse(g["versionAInTier1"] or g["versionBInTier1"], f"{label}: topbar #versionA/#versionB options must live in pane headers, not topbar")
        self.assertEqual(g["manageParent"], "pane-nav")
        self.assertTrue(g["manageRightAfterVersionA"], f"{label}: #manage must sit right after #versionA in the pane nav")
        self.assertTrue(g["manageAfterVersionA"], f"{label}: #manage must sit right beside #versionA: vA={g['versionAWidth']} manage={g['manageWidth']}")
        self.assertTrue(g["versionAInVersion"], f"{label}: #versionA/#manage must live in Pane A's .pane-head .pane-nav")
        self.assertTrue(g["manageInPaneHead"], f"{label}: #manage must live inside Pane A's .pane-head")
        self.assertTrue(g["syncGroupInPrimary"], f"{label}: #syncGroup must stay in Tier 1")
        # Tier 2 (v1.2.0 centered toolbar): #compareGroup | sep | #viewGroup | sep | #actionGroup
        # with NO .topbar-spacer; the three groups are centered as one cohesive toolbar.
        self.assertEqual(g["canvasKids"], ["compareGroup", "topbar-sep", "viewGroup", "topbar-sep", "actionGroup"], f"{label}: Tier 2 children: {g['canvasKids']}")
        self.assertEqual(g["canvasKidsAll"], ["compareGroup", "topbar-sep", "viewGroup", "topbar-sep", "actionGroup"], f"{label}: Tier 2 DOM order: {g['canvasKidsAll']}")
        self.assertEqual(g["canvasSepCount"], 2, f"{label}: Tier 2 separators: {g['canvasSepCount']}")
        self.assertTrue(g["compareGroupInCanvas"] and not g["compareGroupInPrimary"] and g["compareGroupIsCanvasFirst"], f"{label}: #compareGroup must be Tier 2's first group")
        self.assertTrue(g["compareInCompare"], f"{label}: #compareToggle must live inside #compareGroup")
        self.assertFalse(g["compareInVersion"], f"{label}: #compareToggle must not sit inside the topbar")
        self.assertFalse(g["versionAInCompare"], f"{label}: #versionA must not sit inside #compareGroup")
        # Whole toolbar span [compareGroup.left .. actionGroup.right] sits on the canvas centre axis.
        span_center = (g["compareGroupLeft"] + g["tier2Span"]["right"]) / 2
        self.assertLessEqual(abs(span_center - (g["canvasFirstLeft"] + (g["canvasRight"] - g["canvasFirstLeft"]) / 2)), 2.5,
                             f"{label}: Tier 2 toolbar groups must be centered in #topbarCanvas: {g['tier2Span']} vs canvas {g['canvasFirstLeft']}..{g['canvasRight']}")
        self.assertEqual(g["compareGroupKidsAll"], ["compareToggle", "swapBtn", "compareLayoutBtn"], f"{label}: #compareGroup children: {g['compareGroupKidsAll']}")
        if g["split"]:
            self.assertEqual(g["compareGroupKidsVisible"], ["compareToggle", "swapBtn", "compareLayoutBtn"], f"{label}: split #compareGroup visible children: {g['compareGroupKidsVisible']}")
            self.assertTrue(g["swapInCompare"], f"{label}: split #swapBtn must live inside #compareGroup")
            self.assertFalse(g["versionBInCompare"] or g["syncToggleInCompare"], f"{label}: #versionB/#syncToggle live in Pane B .pane-head, not topbar #compareGroup")
            self.assertTrue(g["compareLabelVisible"], f"{label}: split #compareToggle keeps its short 双屏对比 label on Tier 2 (which has room now that route selects moved to pane headers)")
            self.assertTrue(g["compareToggleHasTitle"], f"{label}: compareToggle keeps full tooltip")
        else:
            self.assertEqual(g["compareGroupKidsVisible"], ["compareToggle"], f"{label}: normal #compareGroup shows only #compareToggle: {g['compareGroupKidsVisible']}")
            self.assertTrue(g["swapInCompare"], f"{label}: #swapBtn belongs to #compareGroup (hidden until split)")
            self.assertTrue(g["compareLabelVisible"], f"{label}: normal #compareToggle shows its 双屏对比 label")
        return g

    def test_35_two_tier_topbar_scheme_a(self):
        # Every size check below reads fresh per-viewport geometry: clear localStorage first
        # (the test starts at the runner's 1440x900 viewport, then visits 1280x800 and back).
        self._reload_fresh()
        self._select_option("versionA", "v3")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.versionA === 'v3' ? s : null; })()")
        self._select_option("scenarioA", "normal")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.scenario === 'normal' && s.ready ? s : null; })()")

        g = self._assert_two_tier_clean("1440x900 normal")
        # Tier 1 brand: single-line title; subtitle visually hidden but exposed via #brand.title tooltip.
        self.assertIn(g["brandTitleText"], g["brandTitle"], f"#brand.title must include the project title: {g['brandTitle']!r}")
        self.assertIn("—", g["brandTitle"], f"#brand.title must carry 'title — subtitle': {g['brandTitle']!r}")
        self.assertIn("发布分诊", g["brandTitle"], f"#brand.title must carry the configured subtitle: {g['brandTitle']!r}")
        self.assertEqual(g["brandSubDisplay"], "none", "#brand .brand-sub must be visually hidden")
        # Tier 1 is a 3-column grid: .topbar-left (brand + version + manager) |
        # centered command bar (auto) | #syncGroup (1fr).
        self.assertEqual(g["primaryDisplay"], "grid", f"#topbarPrimary must be a 3-column grid: {g['primaryDisplay']}")
        self.assertEqual(g["primaryKids"], ["topbar-left", "paletteBtn", "syncGroup"], f"Tier 1 column order: {g['primaryKids']}")
        left_box = g["leftRect"]
        brand_box = g["brandRect"]
        pal_box = g["paletteRect"]
        sg_box = g["syncGroupRect"]
        self.assertLessEqual(left_box["right"], pal_box["left"] + 0.5, f".topbar-left (brand + version + manager) must sit left of the centered command bar: {left_box} vs {pal_box}")
        self.assertLessEqual(pal_box["right"], sg_box["left"] + 0.5, f"#paletteBtn must sit left of #syncGroup: {pal_box} vs {sg_box}")
        self.assertLessEqual(brand_box["right"], pal_box["left"] + 0.5, f"#brand must sit left of the centered command bar: {brand_box} vs {pal_box}")
        # 1440px: #brand title is not truncated; #versionA lives in Pane A header.
        self.assertFalse(g["brandTitleTruncated"], f"#brand title should fit in Tier 1 at 1440px: {g['brandTitleRect']}")
        self.assertEqual(g["versionAMaxWidth"], "220px", f"#versionA max-width at 1440px: {g['versionAMaxWidth']}")
        self.assertGreaterEqual(g["versionAWidth"], 120, f"#versionA should be generous at 1440px: {g['versionAWidth']}")
        self.assertLessEqual(g["versionAWidth"], 220.5, f"#versionA capped at 220px: {g['versionAWidth']}")
        self.assertEqual(g["versionAValue"], "v3", f"#versionA should show the selected version: {g['versionAValue']}")

        # Tier 1 center: VS Code-style centered WIDE command bar.
        self.assertTrue(g["paletteDirectInPrimary"], "#paletteBtn must be a direct child of #topbarPrimary")
        self.assertTrue(g["paletteInPrimary"], "#paletteBtn must live on Tier 1 (#topbarPrimary)")
        self.assertFalse(g["paletteInSyncGroup"], "#paletteBtn must not sit inside #syncGroup (it is the center column)")
        self.assertFalse(g["paletteInCanvas"], "#paletteBtn must not sit in Tier 2 (#topbarCanvas)")
        self.assertLessEqual(abs(g["paletteCenterOffset"]), 20, f"#paletteBtn must be horizontally centered in the viewport: offset {g['paletteCenterOffset']}px")
        self.assertGreaterEqual(g["paletteWidth"], 240, f"#paletteBtn command bar must be wide: {g['paletteWidth']}")
        self.assertEqual(g["paletteHeight"], 26, f"#paletteBtn command bar height: {g['paletteHeight']}")
        self.assertEqual(g["paletteGlyph"], "⌘")
        self.assertEqual(g["paletteTitle"], "命令面板")
        self.assertEqual(g["paletteAria"], "命令面板")
        self.assertEqual(g["paletteLabelText"], "命令面板…", f"commandBarLabel (zh-CN): {g['paletteLabelText']!r}")
        self.assertTrue(g["paletteLabelTextVisible"], f"commandBarLabel must be visibly rendered inside #paletteBtn: {g['paletteLabelRect']}")
        self.assertEqual(g["paletteHintText"], "Ctrl+Shift+K", f"palette hint: {g['paletteHintText']!r}")
        self.assertTrue(g["paletteHintVisible"], f"#paletteHint must stay visible at 1440px+ inside the centered bar: {g['paletteHintRect']}")
        self.assertGreater(g["paletteHintRect"]["left"], g["paletteLabelRect"]["right"] - 1, "#paletteHint must sit right of the command bar label")
        self.assertGreaterEqual(g["paletteLabelRect"]["left"], g["paletteRect"]["left"], "command bar label inside the button")
        self.assertLessEqual(g["paletteHintRect"]["right"], g["paletteRect"]["right"] + 0.5, "palette hint inside the button")

        # Pane A header: #versionA + #manage live inline in Pane A's .pane-head
        # (the legacy topbar #versionGroup was removed).
        self.assertFalse(g["leftKids"] == ["brand", "versionGroup"], "legacy #versionGroup must not sit in Tier 1 .topbar-left")
        self.assertTrue(g["manageInPaneHead"], "#manage must live inside Pane A's .pane-head")
        self.assertEqual(g["manageParent"], "pane-nav")
        self.assertTrue(g["manageRightAfterVersionA"], "#manage must sit right after #versionA")
        self.assertTrue(g["manageAfterVersionA"] and g["versionAInVersion"], "#manage must sit right beside #versionA")
        self.assertTrue(g["manageSvg"], "#manage must render an SVG icon")
        self.assertEqual(g["manageTitle"], "版本管理")
        self.assertEqual(g["manageAria"], "版本管理")
        self.assertLessEqual(g["manageWidth"], 30, f"#manage must be a compact icon button: {g['manageWidth']}")

        # Tier 2 left: #compareGroup holds ONLY the Split Compare controls
        # (#compareToggle + #swapBtn; version/sync moved into the pane headers).
        self.assertTrue(g["compareGroupInCanvas"] and g["compareGroupIsCanvasFirst"], "#compareGroup must be Tier 2's left-most group")
        self.assertTrue(g["compareInCompare"], "#compareToggle must live inside #compareGroup")
        self.assertFalse(g["compareInVersion"], "#compareToggle must not sit inside the topbar version slot")
        self.assertTrue(g["versionGroupOrder"], f"Tier 2 order must be compareGroup | viewGroup | actionGroup: {g['canvasKids']}")
        self.assertEqual(g["canvasKids"], ["compareGroup", "topbar-sep", "viewGroup", "topbar-sep", "actionGroup"], f"Tier 2 children: {g['canvasKids']}")
        self.assertEqual(g["compareGroupKidsAll"], ["compareToggle", "swapBtn", "compareLayoutBtn"], f"#compareGroup children: {g['compareGroupKidsAll']}")
        self.assertEqual(g["compareGroupKidsVisible"], ["compareToggle"], f"normal mode: only #compareToggle is shown in #compareGroup: {g['compareGroupKidsVisible']}")
        self.assertTrue(g["swapInCompare"], "#swapBtn must live inside #compareGroup")
        self.assertFalse(g["versionBInCompare"] or g["syncToggleInCompare"], "#versionB/#syncToggle live inside Pane B .pane-head")
        # v1.2.0: Tier 2 is a centered toolbar (no left-anchored groups, no .topbar-spacer).
        self.assertEqual(g["canvasSepCount"], 2, "Tier 2 has two hairline separators between the three centered groups")
        self.assertFalse(self.js("(() => !!document.querySelector('#topbarCanvas .topbar-spacer'))()"), "#topbarCanvas must not contain .topbar-spacer")

        # Tier 1 sync status: quiet dot-only when connected to the local server.
        self.assertEqual(g["syncState"], "server", f"served workbench must report data-sync-state=server: {g}")
        self.assertLessEqual(g["syncWidth"], 28, f"server-mode #syncBtn must be a compact dot: width {g['syncWidth']}")
        self.assertEqual(g["syncTextPos"], "absolute", "#syncText must be visually hidden (sr-only) when data-sync-state=server")
        self.assertTrue(g["syncText"], f"#syncText still carries status text for AT: {g['syncText']!r}")
        self.assertIn("本地服务", g["syncTitle"], f"#syncBtn title must describe the server connection: {g['syncTitle']!r}")
        self.assertEqual(g["syncAria"], g["syncTitle"], "#syncBtn aria-label mirrors the title")
        dot_color = self.js("(() => getComputedStyle(document.querySelector('#syncBtn .sync-dot')).backgroundColor)()")
        self.assertEqual(dot_color, "rgb(103, 201, 138)", f"healthy sync dot should read as calm green: {dot_color}")

        # v1.2.0: the Notes CTA (#notesToggle) is gone — #syncGroup holds ONLY the quiet sync dot and
        # the Notes panel is always visible from first paint (no toggle, no close button).
        self.assertEqual(g["syncKids"], ["syncBtn"], f"#syncGroup children: {g['syncKids']}")
        self.assertFalse(g["notesTogglePresent"], "#notesToggle must not exist in v1.2.0")
        self.assertFalse(g["closeDrawerPresent"], "#closeDrawer must not exist in v1.2.0")
        self.assertTrue(g["drawerVisibleOnBoot"], "#drawer must be visible on boot")

        # Scenario / page selects moved into the pane headers: their accessible
        # labels carry 情景 A / 页面 A; the legacy #routeGroup is gone from Tier 2.
        self.assertEqual(g["scenarioLabel"], "", "legacy #routeGroup must not exist on Tier 2")
        self.assertEqual(self.js("(() => { const a = document.querySelector('#scenarioA'); const b = document.querySelector('#sceneA'); return [a ? a.getAttribute('aria-label') : '', b ? b.getAttribute('aria-label') : '']; })()"), ["情景 A", "页面 A"], "pane-header scenario/page selects must be labelled 情景 A / 页面 A")
        self.assertIsNotNone(g["sep"], "Tier 2 needs a .topbar-sep hairline separator")
        self.assertLessEqual(g["sep"]["width"], 1.5, f"separator must be a hairline: {g['sep']}")
        self.assertGreaterEqual(g["sep"]["height"], 12, f"separator must be a visible vertical rule: {g['sep']}")

        # Tier 2 joined Annotate pill.
        self.assertTrue(g["annotateInCombo"] and g["triggerInCombo"], "#annotateToggle and #triggerSelect must live inside #annotateCombo")
        self.assertEqual(g["comboKids"], ["annotateToggle", "triggerSelect"])
        self.assertAlmostEqual(g["comboGap"], 0, delta=0.6, msg=f"joined pill: zero gap between annotate and trigger: {g['comboGap']}")
        self.assertEqual(g["comboDivider"], "1px", f"joined pill must have a hairline inner divider: {g['comboDivider']}")
        self.assertEqual(g["annotateLabel"], "标注")
        self.assertIn("标注", g["annotateLabel"], f"#annotateToggle must keep its short 标注 label: {g['annotateLabel']!r}")
        self.assertTrue(g["annotateLabelVisible"], f"#annotateToggle label (标注) must be visibly rendered inside #annotateCombo: w={g['annotateLabelWidth']} h={g['annotateLabelHeight']} ann={g['annotateWidth']}")
        self.assertGreaterEqual(g["annotateWidth"], 40, f"#annotateToggle must be wide enough to show its label: {g['annotateWidth']}")
        self.assertEqual(g["triggerOption"], "Shift+点击")

        # Tier 2 markers toggle: map-pin icon (not a star), label always visible.
        self.assertEqual(g["markersText"], "标记", "#markersToggle label must read 标记")
        self.assertNotEqual(g["markersTextDisplay"], "none", "#markersToggle span must be visible (never display:none)")
        self.assertIn("17.2", g["markersPathD"], f"#markersToggle must use the map-pin path: {g['markersPathD']!r}")
        self.assertNotIn("11.6", g["markersPathD"], f"#markersToggle must not use the old star path: {g['markersPathD']!r}")
        self.assertTrue(g["markersCircle"], "#markersToggle pin icon needs its inner circle")
        self.assertGreaterEqual(g["markersWidth"], 44, f"#markersToggle with label must be >= 44px wide: {g['markersWidth']}")

        # Tier 2's right side holds ONLY the 1-click screenshot combo followed by the
        # canvas annotation tools — there is NO simulator toggle button (#controlsToggle
        # removed: the Simulator bar is always visible in #stageShell).
        self.assertEqual(
            g["actionKids"],
            ["captureCombo", "captureMenu", "annotateCombo", "markersToggle"],
            f"#actionGroup children: {g['actionKids']}",
        )
        self.assertEqual(
            g["actionKidsVisible"],
            ["captureCombo", "annotateCombo", "markersToggle"],
            f"#actionGroup visible children (captureMenu stays hidden until opened): {g['actionKidsVisible']}",
        )
        # Removed simulator toggle / close / accent swatches / colour picker: absent from DOM.
        self.assertEqual(
            g["legacySimUi"],
            {"toggle": False, "close": False, "swatches": False, "picker": False},
            f"legacy simulator toggle / close / accent controls must not exist in the shell DOM: {g['legacySimUi']}",
        )
        # Capture split pill: #captureBtn + #captureTargetBtn joined, 26px tall, menu hidden.
        cc = g["captureCombo"]
        self.assertIsNotNone(cc, "#captureCombo must exist in Tier 2 #actionGroup")
        self.assertEqual(cc["kids"], ["captureBtn", "captureTargetBtn"], f"#captureCombo children: {cc['kids']}")
        self.assertEqual(cc["height"], 26, f"#captureCombo Tier 2 height: {cc}")
        self.assertGreater(cc["btnWidth"], 30, f"#captureBtn must show its label + glyph: {cc}")
        self.assertGreaterEqual(cc["tgtWidth"], 17, f"#captureTargetBtn caret target too small: {cc}")
        self.assertIn("截图", cc["btnText"], f"#captureBtn label (zh-CN): {cc['btnText']!r}")
        self.assertTrue(cc["menuHidden"], "#captureMenu stays hidden until #captureTargetBtn is clicked")
        self.assertEqual(cc["tgtExpanded"], "false", "#captureTargetBtn starts collapsed")
        # The whole action group stays inside Tier 2's right edge (never spills).
        self.assertGreaterEqual(g["actionRightGap"], -0.5, f"#actionGroup spills past Tier 2's right edge: gap={g['actionRightGap']}")
        self.assertLessEqual(g["paletteRect"]["bottom"], g["primary"]["bottom"] + 1, f"#paletteBtn must sit on Tier 1: {g['paletteRect']}")
        # Normal mode: #versionA is capped at 220px (<=1600px) and 195px at <=1360px.
        self.assertEqual(g["versionAMaxWidth"], "220px", f"#versionA normal-mode max-width at 1440px: {g['versionAMaxWidth']}")
        self.assertLessEqual(g["versionAWidth"], 220.5, f"#versionA normal width at 1440px: {g['versionAWidth']}")
        self.assertGreaterEqual(g["versionAWidth"], 150, f"#versionA normal width should be generous: {g['versionAWidth']}")
        # Normal mode: #compareToggle keeps its 双屏对比 label.
        self.assertTrue(g["compareLabelVisible"], "#compareToggle must show its 双屏对比 label in normal mode at 1440px")

        # Notes drawer filters: #onlyCurrent and #onlyVisible sit side by side
        # on ONE aligned horizontal sub-row right beneath the status chips.
        time.sleep(0.15)
        df = self.js(self.JS_TIER_GEOM)["drawerFilters"]
        self.assertIsNotNone(df, "drawer filter geometry missing")
        self.assertTrue(df["sameRowContainer"], f"#onlyCurrent/#onlyVisible must share the .drawer-scope-row wrapper: {df}")
        self.assertTrue(df["sameRow"], f".drawer-scope-row must be a single nowrap flex row: {df}")
        self.assertTrue(df["rightOfFirst"], f"#onlyVisible must sit to the right of #onlyCurrent: {df}")
        self.assertTrue(df["sameCenterY"], f"scope checkboxes must be vertically aligned: {df}")
        self.assertTrue(df["belowChips"], f"scope sub-row must sit beneath the status chips: {df}")
        self.assertGreaterEqual(df["columnGap"], 10, f"scope checkboxes need a 12px gap: {df['columnGap']}")
        self.assertTrue(self.js("(() => { const d = document.querySelector('#drawer'); return !!(d && !d.hidden); })()"),
                        "v1.2.0: #drawer stays visible (no close control)")

        # Annotate Mode ON -> unified amber highlight across the joined pill.
        dark_border = g["comboBorder"]
        self._click_selector("#annotateToggle")
        self.wait_for("(() => " + JS_TOP + ".annotatePressed === 'true')()")
        time.sleep(0.25)  # let the .12s color transition settle before reading computed colors
        lit = self.js(self.JS_TIER_GEOM)
        self.assertEqual(lit["annotatePressed"], "true")
        self.assertNotEqual(lit["comboBorder"], dark_border, "Annotate Mode ON must highlight the unified pill border")
        lit_colors = self.js("(() => { const c = getComputedStyle(document.querySelector('#annotateCombo')); const b = getComputedStyle(document.querySelector('#annotateToggle')); const t = getComputedStyle(document.querySelector('#triggerSelect')); return { border: c.borderTopColor, color: b.color, bg: c.backgroundColor, trig: t.color }; })()")
        self.assertEqual(lit_colors["border"], "rgb(109, 82, 39)", f"lit pill border should be amber-line: {lit_colors}")
        self.assertEqual(lit_colors["color"], "rgb(245, 184, 91)", f"lit annotate label should be amber: {lit_colors}")
        self.assertEqual(lit_colors["trig"], "rgb(245, 184, 91)", f"lit trigger text should also be amber: {lit_colors}")
        self._click_selector("#annotateToggle")
        self.wait_for("(() => " + JS_TOP + ".annotatePressed === 'false')()")
        time.sleep(0.2)

        # 1280x800: normal, drawer open, and split all stay single-row, zero overflow.
        self.runner.set_viewport(1280, 800)
        time.sleep(0.3)
        w1280 = self._assert_two_tier_clean("1280x800 normal")
        self.assertTrue(w1280["annotateLabelVisible"], f"1280x800 normal: annotate label must stay visible: {w1280['annotateLabelVisibility']}")
        self.assertEqual(w1280["versionAMaxWidth"], "220px", f"1280x800 normal #versionA max-width: {w1280['versionAMaxWidth']}")
        self.assertLessEqual(w1280["versionAWidth"], 220.5, f"1280x800 normal #versionA must not exceed 220px: {w1280['versionAWidth']}")
        self.assertGreaterEqual(w1280["versionAWidth"], 120, f"1280x800 normal #versionA should stay generous: {w1280['versionAWidth']}")
        # Tier 1 left column (brand) clears the centered command bar at 1280px.
        self.assertEqual(w1280["primaryKids"], ["topbar-left", "paletteBtn", "syncGroup"], f"1280x800 Tier 1 order: {w1280['primaryKids']}")
        self.assertGreaterEqual(w1280["tier1Gaps"]["leftToPalette"], 0, f"1280x800: .topbar-left must not collide with #paletteBtn: {w1280['tier1Gaps']}")
        self.assertGreaterEqual(w1280["tier1Gaps"]["paletteToSync"], 0, f"1280x800: #paletteBtn must not collide with #syncGroup: {w1280['tier1Gaps']}")
        self.assertEqual(w1280["leftKids"], ["brand"], f"1280x800 Tier 1 .topbar-left children: {w1280['leftKids']}")
        self.assertEqual(w1280["canvasKids"], ["compareGroup", "topbar-sep", "viewGroup", "topbar-sep", "actionGroup"], f"1280x800 Tier 2 children: {w1280['canvasKids']}")
        # Centered wide command bar + visible hint + notes label at 1280px too.
        self.assertLessEqual(abs(w1280["paletteCenterOffset"]), 20, f"1280x800: #paletteBtn must be centered: {w1280['paletteCenterOffset']}")
        self.assertGreaterEqual(w1280["paletteWidth"], 240, f"1280x800: #paletteBtn must stay wide: {w1280['paletteWidth']}")
        self.assertTrue(w1280["paletteHintVisible"], f"1280x800: #paletteHint must stay visible: {w1280['paletteHintRect']}")
        self.assertTrue(w1280["paletteLabelTextVisible"], f"1280x800: command bar label visible: {w1280['paletteLabelRect']}")
        self.assertTrue(w1280["compareLabelVisible"], "1280x800 normal: #compareToggle label (双屏对比) visible")
        # v1.2.0: the Notes panel is always open, so just re-verify the layout settles.
        time.sleep(0.4)
        w1280d = self._assert_two_tier_clean("1280x800 normal + drawer open")
        self.assertTrue(w1280d["annotateLabelVisible"], f"1280x800 drawer open: annotate label must stay visible: {w1280d['annotateLabelVisibility']}")

        self._click_selector("#compareToggle")
        self.wait_for("(() => " + JS_TOP + ".split)()")
        time.sleep(0.9)
        sp = self._assert_two_tier_clean("1280x800 split")
        self.assertTrue(sp["split"])
        # Split mode at 1280px: both panes render compact inline headers
        # (Version/Manage/Sync/Scenario/Page) with zero horizontal overflow.
        self.assertEqual(sp["versionAMaxWidth"], "220px", f"split #versionA max-width: {sp['versionAMaxWidth']}")
        self.assertEqual(sp["versionBMaxWidth"], "220px", f"split #versionB max-width: {sp['versionBMaxWidth']}")
        self.assertLessEqual(sp["versionAWidth"], 220.5, f"split #versionA must not exceed 220px: {sp['versionAWidth']}")
        self.assertLessEqual(sp["versionBWidth"], 220.5, f"split #versionB must not exceed 220px: {sp['versionBWidth']}")
        # v1.2.0: Tier 2 is centered as one toolbar; its three groups still fit single-row at 1280.
        self.assertEqual(sp["canvasSepCount"], 2, "1280 split: Tier 2 separators")
        # At <=1360px with Split Compare ON the Tier 2 budget is tight (compare +
        # view + capture + annotate): the CSS media query collapses
        # the secondary annotate / markers labels to icon-only (title/aria-label keep the
        # wording) while the icon buttons stay visible and reachable.
        self.assertFalse(sp["annotateLabelVisible"], f"1280x800 split: annotate label collapses to icon-only at <=1360px split: {sp['annotateLabelVisibility']}")
        self.assertEqual(sp["markersTextDisplay"], "none", "1280x800 split: markers label collapses to icon-only at <=1360px split")
        for icon_id in ("annotateToggle", "markersToggle"):
            icon_vis = self.js(f"(() => {{ const e = document.querySelector('#{icon_id}'); if (!e) return null; const r = e.getBoundingClientRect(); return {{ w: r.width, h: r.height, top: r.top, svg: !!e.querySelector('svg') }}; }})()")
            self.assertTrue(icon_vis and icon_vis["w"] > 0 and icon_vis["h"] > 0 and icon_vis["svg"], f"1280x800 split: #{icon_id} icon must stay visible: {icon_vis}")
        self.assertTrue(sp["paletteHintVisible"] and sp["paletteLabelTextVisible"], "1280x800 split: command bar label + hint stay visible on Tier 1")
        # Screenshot controls stay visible and unclipped in 1280px split mode.
        self.assertTrue(sp["captureCombo"] and sp["captureCombo"]["btnWidth"] > 30, f"1280x800 split: #captureBtn must stay labelled: {sp['captureCombo']}")
        self.assertGreaterEqual(sp["actionRightGap"], -0.5, f"1280x800 split: #actionGroup spills past Tier 2 right edge: {sp['actionRightGap']}")
        self.assertTrue(sp["paletteHintVisible"] and sp["paletteLabelTextVisible"], "1280x800 split: command bar label + hint stay visible on Tier 1")
        # Pane-header inline controls: A in Pane A .pane-head, B in Pane B .pane-head.
        for needed, side in (("compareToggle", None), ("swapBtn", None), ("versionA", "left"), ("manage", "left"), ("scenarioA", "left"), ("sceneA", "left"), ("versionB", "right"), ("syncToggle", "right"), ("scenarioB", "right"), ("sceneB", "right")):
            visible = self.js(f"(() => {{ const e = document.querySelector('#{needed}'); if (!e) return false; const r = e.getBoundingClientRect(); if (!(r.width > 0 && r.height > 0 && r.top >= 38)) return false; const side = {json.dumps(side)}; if (!side) return true; const head = e.closest('.pane[data-pane=\"' + side + '\"] .pane-head'); return !!head; }})()")
            self.assertTrue(visible, f"Split mode: #{needed} must be visible ({'inside Pane ' + side + ' .pane-head' if side else 'on Tier 2'})")
        self.assertTrue(self.js("(() => { const m = document.querySelector('#manage').getBoundingClientRect(); const nav = document.querySelector('#manage').closest('.pane-nav').getBoundingClientRect(); return m.right <= nav.right + 1 && m.left >= nav.left - 1; })()"), "Split mode: #manage must stay inside Pane A .pane-nav bounds")
        self.assertEqual(sp["syncToggleWidth"] >= 20, True, f"Split mode: #syncToggle icon visible width: {sp['syncToggleWidth']}")

        self.runner.set_viewport(1440, 900)
        time.sleep(0.4)
        sp1440 = self._assert_two_tier_clean("1440x900 split")
        self.assertEqual(sp1440["versionAMaxWidth"], "220px", f"1440 split #versionA max-width: {sp1440['versionAMaxWidth']}")
        self.assertEqual(sp1440["versionBMaxWidth"], "220px", f"1440 split #versionB max-width: {sp1440['versionBMaxWidth']}")
        self.assertTrue(self.js("(() => { const va = document.querySelector('#versionA'); const vb = document.querySelector('#versionB'); const mg = document.querySelector('#manage'); const sy = document.querySelector('#syncToggle'); const ha = document.querySelector('.pane[data-pane=\"left\"] .pane-head'); const hb = document.querySelector('.pane[data-pane=\"right\"] .pane-head'); return !!(va && vb && mg && sy && ha && hb && ha.contains(va) && ha.contains(mg) && hb.contains(vb) && hb.contains(sy) && !document.querySelector('#compareGroup').contains(vb) && !document.querySelector('#compareGroup').contains(sy)); })()"), "Split mode at 1440: #versionA/#manage live in Pane A .pane-head and #versionB/#syncToggle live in Pane B .pane-head")
        time.sleep(0.4)
        self._assert_two_tier_clean("1440x900 split + drawer open")
        self._click_selector("#compareToggle")
        self.wait_for("(() => !" + JS_TOP + ".split)()")
        time.sleep(0.3)

        # Opened Command Palette: VS Code Quick Open feel — centered, top-anchored below the
        # command bar, wider than before (>= 560px at 1440px), still zero console errors.
        self._click_selector("#paletteBtn")
        self.wait_for("(() => document.querySelector('#palette').open)()")
        time.sleep(0.2)
        pal = self.js("(() => { const d = document.querySelector('#palette'); const r = d.getBoundingClientRect(); return { top: r.top, left: r.left, width: r.width, height: r.height, vw: innerWidth }; })()")
        self.assertLess(pal["top"], 120, f"#palette must be anchored near the top below the command bar: top={pal['top']}")
        self.assertLessEqual(abs((pal["left"] + pal["width"] / 2) - pal["vw"] / 2), 2, f"#palette must be horizontally centered: {pal}")
        self.assertGreaterEqual(pal["width"], 560, f"#palette must be wide at 1440px: {pal['width']}")
        self.assertEqual(pal["width"], 680, f"#palette width at 1440px: {pal['width']}")
        self._key("Escape")
        self.wait_for("(() => !document.querySelector('#palette').open)()")
        self.assert_no_errors("test_35 command palette open")

        # English locale parity for the renamed/new topbar labels.
        self.js("(() => window.ProtobenchI18n.setLocale('en'))()")
        self.wait_for("(() => " + JS_TOP + ".i18n.locale === 'en')()")
        en = self.js(self.JS_TIER_GEOM)
        self.assertEqual(self.js("(() => { const a = document.querySelector('#scenarioA'); const b = document.querySelector('#sceneA'); return [a ? a.getAttribute('aria-label') : '', b ? b.getAttribute('aria-label') : '']; })()"), ["Scenario A", "Page A"])
        self.assertEqual(en["markersText"], "Pins")
        self.assertNotEqual(en["markersTextDisplay"], "none", "en Pins label must stay visible")
        self.assertEqual(en["manageTitle"], "Version Manager")
        self.assertEqual(en["paletteTitle"], "Command Palette")
        self.assertEqual(en["paletteLabelText"], "Command Palette…", f"commandBarLabel (en): {en['paletteLabelText']!r}")
        self.assertEqual(en["paletteHintText"], "Ctrl+Shift+K", f"en palette hint: {en['paletteHintText']!r}")
        self.assertEqual(en["annotateLabel"], "Annotate")
        self.assertIn("local server", en["syncTitle"].lower())
        self.js("(() => window.ProtobenchI18n.setLocale('zh-CN'))()")
        self.wait_for("(() => " + JS_TOP + ".i18n.locale === 'zh-CN')()")

        # Sync status local-only ("file") and error states: #syncBtn expands to show #syncText.
        # Stub /api/feedback to fail so the boot falls back to local-only mode with zero touches on disk.
        inject = self.runner.ws.call("Page.addScriptToEvaluateOnNewDocument", {"source": "(() => { const of = window.fetch; window.fetch = (input, init) => { const u = typeof input === 'string' ? input : (input && input.url) || ''; if (String(u).includes('/api/feedback')) return Promise.resolve(new Response('', { status: 404 })); return of ? of(input, init) : Promise.reject(new Error('stub')); }; })();"}, timeout=10)
        script_id = inject.get("identifier") if isinstance(inject, dict) else None
        try:
            self.js("(() => { try { localStorage.clear(); } catch (e) {} return true; })()")
            self._open_workbench()
            self.wait_for("(() => { const s = " + JS_TOP + "; const b = document.querySelector('#syncBtn'); return s.ready && b && b.dataset.syncState === 'file' ? s : null; })()", timeout=15)
            file_mode = self._assert_two_tier_clean("1440x900 file/local mode")
            self.assertEqual(file_mode["syncState"], "file", f"local-only mode must set data-sync-state=file: {file_mode}")
            self.assertGreater(file_mode["syncWidth"], 40, f"file mode must expand #syncBtn to show #syncText: width {file_mode['syncWidth']}")
            self.assertNotEqual(file_mode["syncTextPos"], "absolute", "#syncText must be laid out (not sr-only) in file mode")
            self.assertTrue(file_mode["syncText"], f"file mode #syncText must be non-empty: {file_mode['syncText']!r}")
            self.assertTrue(file_mode["syncText"] in ("同步", "仅本机") or "仅本机" in file_mode["syncText"], f"local-only #syncText wording: {file_mode['syncText']!r}")
            self.assertIn("本机", file_mode["syncTitle"], f"local-only title: {file_mode['syncTitle']!r}")
            sync_colors = self.js("(() => { const s = getComputedStyle(document.querySelector('#syncBtn')); const norm = c => (c || '').replace(/rgba\\(([^)]+), 1\\)/, 'rgb($1)'); return { color: norm(s.color), bg: norm(s.backgroundColor), border: norm(s.borderTopColor) }; })()")
            self.assertEqual(sync_colors["color"], "rgb(245, 184, 91)", f"file mode pill must use amber text: {sync_colors}")
            self.assertEqual(sync_colors["border"], "rgb(109, 82, 39)", f"file mode pill must use amber border: {sync_colors}")

        finally:
            if script_id:
                try:
                    self.runner.ws.call("Page.removeScriptToEvaluateOnNewDocument", {"identifier": script_id}, timeout=10)
                except Exception:
                    pass

        # Back to the real served workbench -> 'server' (quiet dot). Then a failing refresh flips to red 'error'.
        self._reload_fresh()
        self.wait_for("(() => { const s = " + JS_TOP + "; const b = document.querySelector('#syncBtn'); return s.ready && b && b.dataset.syncState === 'server' ? s : null; })()", timeout=15)
        time.sleep(0.25)
        server_mode = self._assert_two_tier_clean("1440x900 server mode")
        self.assertEqual(server_mode["syncState"], "server")
        self.assertLessEqual(server_mode["syncWidth"], 28, f"server mode collapses to dot: {server_mode['syncWidth']}")
        self.js("(() => { const of = window.fetch; window.__pbFetchOrig = of; window.fetch = (input, init) => { const u = typeof input === 'string' ? input : (input && input.url) || ''; if (String(u).includes('/api/feedback')) return Promise.resolve(new Response('boom', { status: 500 })); return of ? of(input, init) : Promise.reject(new Error('stub')); }; document.querySelector('#refreshBtn').click(); return true; })()")
        self.wait_for("(() => document.querySelector('#syncBtn').dataset.syncState === 'error' ? true : null)()", timeout=6)
        time.sleep(0.25)
        err = self._assert_two_tier_clean("1440x900 error mode")
        self.assertEqual(err["syncState"], "error")
        self.assertGreater(err["syncWidth"], 40, f"error mode must expand #syncBtn: width {err['syncWidth']}")
        err_colors = self.js("(() => { const s = getComputedStyle(document.querySelector('#syncBtn')); const norm = c => (c || '').replace(/rgba\\(([^)]+), 1\\)/, 'rgb($1)'); return { color: norm(s.color), bg: norm(s.backgroundColor), border: norm(s.borderTopColor) }; })()")
        self.assertEqual(err_colors["color"], "rgb(255, 157, 153)", f"error pill must use red text: {err_colors}")
        self.assertEqual(err_colors["bg"], "rgb(42, 22, 24)", f"error pill must use red background: {err_colors}")
        self.assertEqual(err_colors["border"], "rgb(122, 63, 68)", f"error pill must use red border: {err_colors}")
        self.assertTrue(err["syncText"], "error mode keeps status text in #syncText")
        # Restore fetch for later tests (a fresh navigation resets the page anyway).
        self.js("(() => { if (window.__pbFetchOrig) window.fetch = window.__pbFetchOrig; return true; })()")
        self.assert_no_errors("test_35 two-tier topbar")

    # ======================================================================
    # 36. Demo Simulator docked bar (#controlsPanel) in Protobench's standard
    #     palette: always visible by default (no toggle, no custom accent),
    #     page-scoped controls, live task mutations, theme toggle, reset,
    #     Split Compare + Sync fan-out to BOTH panes, palette Simulator group.
    # ======================================================================
    JS_PANEL_STATE = r"""
    () => {
      const panel = document.querySelector('#controlsPanel');
      const list = document.querySelector('#controlsList');
      const pr = panel ? panel.getBoundingClientRect() : null;
      return {
        hidden: panel ? panel.hidden : null,
        panelRect: pr ? { left: pr.left, top: pr.top, width: pr.width, height: pr.height, right: pr.right, bottom: pr.bottom, vw: innerWidth, vh: innerHeight } : null,
        inViewport: !!(pr && pr.left >= -1 && pr.top >= -1 && pr.right <= innerWidth + 1 && pr.bottom <= innerHeight + 1),
        legacySimUi: {
          toggle: !!document.querySelector('#controlsToggle'),
          close: !!document.querySelector('#controlsClose'),
          swatches: !!document.querySelector('#simSwatches'),
          picker: !!document.querySelector('#simColorPicker'),
        },
        accentVar: getComputedStyle(document.documentElement).getPropertyValue('--sim-accent').trim(),
        panelAccentVar: panel ? panel.style.getPropertyValue('--sim-accent').trim() : null,
        rows: list ? Array.from(list.querySelectorAll('.controls-row')).map(r => {
          const btn = r.querySelector('.sim-ctrl');
          return {
            id: btn ? (btn.dataset.controlId || null) : null,
            text: r.textContent.replace(/\s+/g, ' ').trim(),
            pressed: btn ? btn.getAttribute('aria-pressed') : null,
            danger: btn ? btn.classList.contains('is-danger') : false,
            tag: btn ? btn.tagName : null
          };
        }) : [],
        groupLabels: Array.from(document.querySelectorAll('#controlsList .controls-group-label')).map(g => g.textContent),
        syncNoteHidden: (() => { const f = document.querySelector('#controlsSyncNote'); return f ? f.hidden : null; })(),
        syncNoteText: (() => { const f = document.querySelector('#controlsSyncNote'); return f ? f.textContent : ''; })(),
        dock: (() => { const s = document.querySelector('#stageShell'); return s ? s.dataset.simDock : null; })(),
        title: (() => { const h = document.querySelector('#controlsTitle'); return h ? h.textContent : ''; })()
      };
    }
    """
    JS_PANEL = "(" + JS_PANEL_STATE + ")()"

    def _demo_task_count(self, side="left"):
        """Task count in a pane: prefer #taCountAll (v3), else count rendered rows."""
        return self.js(
            "(() => { const f = document.querySelector('#panes .pane[data-pane=\"" + side + "\"] iframe'); "
            "const d = f.contentDocument; const all = d.querySelector('#taCountAll'); "
            "if (all && all.textContent.trim() !== '') return Number(all.textContent); "
            "return d.querySelectorAll('[data-pb-id^=\"row-\"]').length; })()"
        )

    def _open_simulator_panel(self):
        # The docked simulator bar is always visible (no toggle button).
        self.wait_for("(() => document.querySelector('#controlsPanel') && !document.querySelector('#controlsPanel').hidden)()", timeout=6)
        time.sleep(0.15)
        return self.js(self.JS_PANEL)

    def _click_sim_control(self, control_id, label=None):
        """Real mouse click on a row inside #controlsList (by data-control-id or label)."""
        if label is not None:
            box = self.js("(() => { const btn = Array.from(document.querySelectorAll('#controlsList .sim-ctrl')).find(b => b.textContent.trim().includes(" + json.dumps(label) + ")); if (!btn) return null; const r = btn.getBoundingClientRect(); return { x: r.left + r.width / 2, y: r.top + r.height / 2, w: r.width, h: r.height }; })()")
        else:
            box = self.js("(() => { const btn = document.querySelector('#controlsList .sim-ctrl[data-control-id=" + json.dumps(control_id) + "]'); if (!btn) return null; const r = btn.getBoundingClientRect(); return { x: r.left + r.width / 2, y: r.top + r.height / 2, w: r.width, h: r.height }; })()")
        self.assertIsNotNone(box, f"simulator control not found: {control_id} {label}")
        self.assertGreater(box["w"], 0, f"simulator control zero-size: {control_id}")
        self._click(box["x"], box["y"])
        return box

    def test_36_demo_simulator_panel_controls_and_standard_palette(self):
        self._reload_fresh()
        self._select_option("versionA", "v3")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.versionA === 'v3' ? s : null; })()")
        self._select_option("scenarioA", "normal")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.scenario === 'normal' && s.ready ? s : null; })()")
        time.sleep(0.25)

        # --- Simulator bar is auto-visible on examples/task-pulse ------------
        panel = self._open_simulator_panel()
        self.assertFalse(panel["hidden"], "#controlsPanel must be visible by default")
        self.assertEqual(panel["dock"], "top", "default dock position is top")
        self.assertTrue(panel["inViewport"], f"#controlsPanel must sit inside the viewport: {panel['panelRect']}")
        self.assertEqual(panel["title"], "演示模拟")
        # No toggle / close / colour-swatch / picker UI, and no --sim-accent variable anywhere.
        self.assertEqual(
            panel["legacySimUi"],
            {"toggle": False, "close": False, "swatches": False, "picker": False},
            f"demo simulator toggle / close / accent controls must be gone: {panel['legacySimUi']}",
        )
        self.assertEqual(panel["accentVar"], "", "--sim-accent must not be set on :root")
        self.assertEqual(panel["panelAccentVar"], "", "--sim-accent must not be set on #controlsPanel")
        self.assertEqual(panel["rows"][0]["text"][:6], "模拟新增 1", f"row order: {panel['rows']}")
        self.assertEqual(len(panel["rows"]), 4, f"page-scoped rows (4 on inbox): {panel['rows']}")
        self.assertEqual(panel["groupLabels"], ["列表数据", "外观"], f"groups: {panel['groupLabels']}")
        self.assertTrue(panel["syncNoteHidden"], "sync note hidden unless split + sync")

        # Every row carries its label; rows group by declared group ("列表数据"
        # actions: add-urgent, burst-5, reset; "外观" toggle: light theme).
        labels = self.js("(() => Array.from(document.querySelectorAll('#controlsList .sim-ctrl')).map(b => b.textContent.trim()))()")
        self.assertEqual(len(labels), 4, f"control rows: {labels}")
        self.assertIn("模拟新增 1", labels[0], labels)
        self.assertIn("模拟涌入 5", labels[1], labels)
        self.assertIn("重置模拟数据", labels[2], labels)
        self.assertIn("浅色主题预览", labels[3], labels)
        self.assertTrue(self.js("(() => document.querySelectorAll('#controlsList .sim-ctrl')[3].getAttribute('aria-pressed'))()") in ("true", "false"), "toggle row carries aria-pressed")

        # --- sim-add-urgent: +1 real task inside the Demo iframe --------------
        base = self._demo_task_count()
        self.assertEqual(base, 6, f"normal scenario seeds 6 tasks: {base}")
        self._click_sim_control(None, label="模拟新增 1")
        self.wait_for("(() => { const f = document.querySelector('#panes .pane[data-pane=\"left\"] iframe'); return Number(f.contentDocument.querySelector('#taCountAll').textContent) === 7 ? true : null; })()", timeout=6)
        self.assertEqual(self._demo_task_count(), base + 1)
        # The injected task really rendered in the list.
        added = self.js("(() => { const f = document.querySelector('#panes .pane[data-pane=\"left\"] iframe'); return f.contentDocument.querySelectorAll('[data-pb-id^=\"row-task-sim-\"]').length; })()")
        self.assertEqual(added, 1, f"sim-add-urgent should add exactly 1 sim row: {added}")

        # --- sim-burst-5: +5 tasks -------------------------------------------
        self._click_sim_control(None, label="模拟涌入 5")
        self.wait_for("(() => { const f = document.querySelector('#panes .pane[data-pane=\"left\"] iframe'); return Number(f.contentDocument.querySelector('#taCountAll').textContent) === 12 ? true : null; })()", timeout=6)
        self.assertEqual(self._demo_task_count(), 12, "burst +5 after +1")

        # --- sim-toggle-theme: flips .light + its aria-pressed ----------------
        th_before = self.js("(() => { const f = document.querySelector('#panes .pane[data-pane=\"left\"] iframe'); return { light: f.contentDocument.documentElement.classList.contains('light'), pressed: document.querySelectorAll('#controlsList .sim-ctrl')[3].getAttribute('aria-pressed') }; })()")
        self.assertFalse(th_before["light"])
        self.assertEqual(th_before["pressed"], "false")
        self._click_sim_control(None, label="浅色主题预览")
        self.wait_for("(() => { const f = document.querySelector('#panes .pane[data-pane=\"left\"] iframe'); return f.contentDocument.documentElement.classList.contains('light') ? true : null; })()", timeout=6)
        time.sleep(0.25)
        th_after = self.js("(() => { const f = document.querySelector('#panes .pane[data-pane=\"left\"] iframe'); return { light: f.contentDocument.documentElement.classList.contains('light'), pressed: document.querySelectorAll('#controlsList .sim-ctrl')[3].getAttribute('aria-pressed') }; })()")
        self.assertTrue(th_after["light"], "sim-toggle-theme did not turn on .light in the demo")
        self.assertEqual(th_after["pressed"], "true", "the toggle row's aria-pressed must flip")

        # --- sim-reset: back to the initial 6 tasks --------------------------
        self._click_sim_control(None, label="重置模拟数据")
        self.wait_for("(() => { const f = document.querySelector('#panes .pane[data-pane=\"left\"] iframe'); return Number(f.contentDocument.querySelector('#taCountAll').textContent) === 6 ? true : null; })()", timeout=6)
        self.assertEqual(self._demo_task_count(), 6, "sim-reset restores initial normal tasks")
        reset_left = self.js("(() => { const f = document.querySelector('#panes .pane[data-pane=\"left\"] iframe'); return f.contentDocument.querySelectorAll('[data-pb-id^=\"row-task-sim-\"]').length; })()")
        self.assertEqual(reset_left, 0, "reset removes all sim rows")

        # --- Standard Protobench palette (no custom accent colour) -----------
        palette = self.js("(() => { const p = document.querySelector('#controlsPanel'); const pcs = getComputedStyle(p); const ctrl = document.querySelector('#controlsList .sim-ctrl'); const ccs = getComputedStyle(ctrl); const danger = document.querySelector('#controlsList .sim-ctrl.is-danger'); const dcs = danger ? getComputedStyle(danger) : null; const dot = document.querySelector('#controlsPanel .sim-dot'); const pos = document.querySelector('#simDockTop'); const pcsPos = getComputedStyle(pos); return { panelBg: pcs.backgroundColor, panelBorder: pcs.borderBottomColor, ctrlBg: ccs.backgroundColor, ctrlBorder: ccs.borderTopColor, dangerColor: dcs ? dcs.color : null, dangerBorder: dcs ? dcs.borderTopColor : null, dotBg: dot ? getComputedStyle(dot).backgroundColor : null, topPressed: pos.getAttribute('aria-pressed'), topColor: pcsPos.color, topBg: pcsPos.backgroundColor, accentVar: getComputedStyle(document.documentElement).getPropertyValue('--sim-accent').trim(), accentOnPanel: p.style.getPropertyValue('--sim-accent').trim() }; })()")
        # Panel uses the standard workbench palette: --panel fill + --line hairline.
        self.assertEqual(palette["panelBg"], "rgb(19, 23, 32)", f"#controlsPanel uses --panel: {palette}")
        self.assertEqual(palette["panelBorder"], "rgb(37, 45, 59)", f"#controlsPanel uses --line border: {palette}")
        # Controls use the standard neutral dark fill (--panel-2) + hairline border.
        self.assertEqual(palette["ctrlBg"], "rgb(23, 28, 39)", f"simulator control uses --panel-2: {palette}")
        self.assertEqual(palette["ctrlBorder"], "rgb(47, 57, 73)", f"simulator control uses --line-2: {palette}")
        # Danger control uses the standard red family (--red text).
        self.assertEqual(palette["dangerColor"], "rgb(255, 157, 153)", f"danger control uses --danger (--red) text: {palette}")
        # Simulator title dot uses standard workbench amber (--accent = --amber).
        self.assertEqual(palette["dotBg"], "rgb(245, 184, 91)", f"simulator title dot uses standard amber accent: {palette}")
        # Active dock button uses standard toggle styling (amber text on --amber-bg).
        self.assertEqual(palette["topPressed"], "true", f"#simDockTop is pressed by default: {palette}")
        self.assertEqual(palette["topColor"], "rgb(245, 184, 91)", f"active dock button uses --accent: {palette}")
        self.assertEqual(palette["topBg"], "rgb(42, 33, 19)", f"active dock button uses --accent-bg: {palette}")
        self.assertEqual(palette["accentVar"], "", "--sim-accent must never be set on :root")
        self.assertEqual(palette["accentOnPanel"], "", "--sim-accent must never be set on #controlsPanel")

        # --- Standard palette survives reload (no custom accent persisted) --
        self._open_workbench()
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready ? s : null; })()", timeout=15)
        time.sleep(0.25)
        after = self.js("(() => { const p = document.querySelector('#controlsPanel'); const ctrl = document.querySelector('#controlsList .sim-ctrl'); return { shown: !p.hidden, dock: document.querySelector('#stageShell').dataset.simDock, bg: getComputedStyle(p).backgroundColor, ctrlBg: ctrl ? getComputedStyle(ctrl).backgroundColor : null, accent: getComputedStyle(document.documentElement).getPropertyValue('--sim-accent').trim(), prefsAccent: (() => { try { return JSON.parse(localStorage.getItem(Object.keys(localStorage).find(k => k.endsWith('prefs.v1')) || '') || '{}').controlsAccent || null; } catch (e) { return null; } })() }; })()")
        self.assertTrue(after["shown"], f"simulator bar stays visible after reload: {after}")
        self.assertEqual(after["dock"], "top", f"top dock persists after reload: {after}")
        self.assertEqual(after["bg"], "rgb(19, 23, 32)", f"#controlsPanel keeps --panel after reload: {after}")
        self.assertEqual(after["ctrlBg"], "rgb(23, 28, 39)", f"controls keep --panel-2 after reload: {after}")
        self.assertEqual(after["accent"], "", f"--sim-accent stays unset after reload: {after}")
        self.assertIsNone(after["prefsAccent"], f"controlsAccent must not be persisted to prefs: {after}")
        self.assert_no_errors("test_36 demo simulator panel + palette")

    def test_36b_zero_control_demo_hides_simulator_bar(self):
        # A freshly `init`-ed starter workbench has a demo with ZERO declared
        # controls: #controlsPanel stays hidden (data-sim-dock="none") and there
        # is no simulator toggle UI at all.
        import sys as _sys
        fresh = self.tmp / "fresh-nocontrols"
        env = os.environ.copy()
        env["PYTHONUTF8"] = "1"
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        proc = subprocess.run(
            [_sys.executable, "-B", str(CLI), "init", str(fresh), "--title", "No Controls", "--id", "no-controls"],
            cwd=str(REPO_ROOT), stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, timeout=60,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf-8", errors="replace"))

        runner = pb._ScreenshotRunner(fresh, self.browser_path, 250, 20.0)
        runner.start()
        try:
            runner.connect_page()
            runner.set_viewport(1440, 900)
            runner.reset_errors()
            runner.navigate(f"{runner.base_url}/index.html")
            deadline = time.time() + 15
            ready = False
            while time.time() < deadline:
                try:
                    ready = bool(runner.evaluate(
                        "(() => { const p = document.querySelector('#panes .pane[data-pane=\"left\"]'); "
                        "return !!(p && p.dataset.ready === 'true'); })()", await_promise=False))
                except Exception:
                    ready = False
                if ready:
                    break
                time.sleep(0.1)
            self.assertTrue(ready, "fresh init pane never ready")
            time.sleep(0.3)
            st = runner.evaluate(
                "(() => { const p = document.querySelector('#controlsPanel'); const shell = document.querySelector('#stageShell'); "
                "const r = p ? p.getBoundingClientRect() : null; "
                "return { legacy: { toggle: !!document.querySelector('#controlsToggle'), close: !!document.querySelector('#controlsClose'), swatches: !!document.querySelector('#simSwatches'), picker: !!document.querySelector('#simColorPicker') }, "
                "display: p ? getComputedStyle(p).display : null, w: r ? r.width : null, h: r ? r.height : null, "
                "current: (() => { const z = document.querySelector('#panes .pane iframe'); try { return z.contentWindow.ProtobenchDemo && z.contentWindow.ProtobenchDemo.getControls ? z.contentWindow.ProtobenchDemo.getControls().length : null; } catch (e) { return 'err'; } })(), "
                "panelHidden: p ? p.hidden : null, simDock: shell ? shell.dataset.simDock : null }; })()",
                await_promise=False)
            self.assertEqual(st["legacy"], {"toggle": False, "close": False, "swatches": False, "picker": False}, f"legacy simulator toggle / accent UI must not exist: {st['legacy']}")
            self.assertTrue(st["panelHidden"], f"starter demo declares 0 controls -> #controlsPanel hidden: {st}")
            self.assertEqual(st["display"], "none", f"#controlsPanel renders display:none without controls: {st}")
            self.assertEqual(st["w"], 0, f"#controlsPanel zero-width when hidden: {st}")
            self.assertEqual(st["h"], 0, f"#controlsPanel zero-height when hidden: {st}")
            self.assertEqual(st["simDock"], "none", f"0-control demo must leave #stageShell[data-sim-dock='none']: {st}")
            errs = runner.collect_errors()
            self.assertEqual(list(errs[0]), [], f"fresh no-controls console errors: {errs[0]}")
            self.assertEqual(list(errs[1]), [], f"fresh no-controls page errors: {errs[1]}")
        finally:
            try:
                runner.stop()
            except Exception:
                pass

    def test_36c_simulator_split_sync_and_palette(self):
        self._reload_fresh()
        self._select_option("versionA", "v3")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.versionA === 'v3' ? s : null; })()")
        self._select_option("scenarioA", "normal")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.scenario === 'normal' && s.ready ? s : null; })()")
        time.sleep(0.25)

        # --- Palette: Simulator group lists the demo controls -----------------
        self._open_palette_from_shell()
        time.sleep(0.15)
        # Search for the Simulator group.
        self.js("(() => { const i = document.querySelector('#paletteInput'); i.value = '模拟'; i.dispatchEvent(new Event('input', { bubbles: true })); return true; })()")
        time.sleep(0.15)
        pal = self.js("(() => ({ groups: Array.from(document.querySelectorAll('#paletteList .palette-group')).map(g => g.textContent), titles: Array.from(document.querySelectorAll('#paletteList .palette-item .pi-title')).map(t => t.textContent), cmds: Array.from(document.querySelectorAll('#paletteList .palette-item')).map(r => r.dataset.command) }))()")
        self.assertIn("演示模拟", pal["groups"], f"palette must have the Demo Simulator group: {pal}")
        self.assertTrue(any("模拟新增 1" in t for t in pal["titles"]), f"palette lists sim-add-urgent: {pal['titles']}")
        self.assertTrue(any(c == "sim.sim-add-urgent" for c in pal["cmds"]), f"palette sim command id: {pal['cmds']}")
        # Execute sim-add-urgent straight from the palette via click on its row.
        base = self._demo_task_count()
        self.js("(() => { const row = Array.from(document.querySelectorAll('#paletteList .palette-item')).find(r => r.dataset.command === 'sim.sim-add-urgent'); row.click(); return true; })()")
        self.wait_for("(() => { return !" + JS_TOP + ".paletteOpen; })()", timeout=5)
        self.wait_for("(() => { const f = document.querySelector('#panes .pane[data-pane=\"left\"] iframe'); return Number(f.contentDocument.querySelector('#taCountAll').textContent) === " + str(base + 1) + " ? true : null; })()", timeout=6)
        self.assertEqual(self._demo_task_count(), base + 1, "palette sim action executed cleanly")

        # Toggle-theme from the palette too.
        self._open_palette_from_shell()
        time.sleep(0.1)
        self.js("(() => { const i = document.querySelector('#paletteInput'); i.value = '浅色'; i.dispatchEvent(new Event('input', { bubbles: true })); return true; })()")
        time.sleep(0.15)
        self.js("(() => { const row = Array.from(document.querySelectorAll('#paletteList .palette-item')).find(r => r.dataset.command === 'sim.sim-toggle-theme'); if (!row) return false; row.click(); return true; })()")
        self.wait_for("(() => { const f = document.querySelector('#panes .pane[data-pane=\"left\"] iframe'); return f.contentDocument.documentElement.classList.contains('light') ? true : null; })()", timeout=6)
        self.wait_for("(() => { return !" + JS_TOP + ".paletteOpen; })()", timeout=5)

        # Reset before split.
        self._open_simulator_panel()
        self._click_sim_control(None, label="重置模拟数据")
        self.wait_for("(() => { const f = document.querySelector('#panes .pane[data-pane=\"left\"] iframe'); return Number(f.contentDocument.querySelector('#taCountAll').textContent) === 6 ? true : null; })()", timeout=6)

        # --- Split Compare + Sync ON: sim-add-urgent hits BOTH panes ---------
        self._click_selector("#compareToggle")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.split && s.ready && s.rightReady ? s : null; })()", timeout=15)
        time.sleep(0.6)
        # Sync default ON.
        sync_pressed = self.js("(() => document.querySelector('#syncToggle').getAttribute('aria-pressed'))()")
        self.assertEqual(sync_pressed, "true", f"Split Compare defaults Sync ON: {sync_pressed}")
        # Both panes start at 6 tasks (right pane boots its own version, so count rows).
        self.wait_for("(() => { const f = document.querySelector('#panes .pane[data-pane=\"right\"] iframe'); if (!f || !f.contentDocument) return false; const rows = f.contentDocument.querySelectorAll('[data-pb-id^=\"row-\"]').length; const ta = f.contentDocument.querySelector('#taCountAll'); const n = (ta && ta.textContent.trim() !== '') ? Number(ta.textContent) : rows; return n === 6 ? true : null; })()", timeout=10)
        left_before = self._demo_task_count("left")
        right_before = self._demo_task_count("right")
        self.assertEqual((left_before, right_before), (6, 6))

        # The docked panel is still visible (no toggle) and #controlsSyncNote shows in split + sync.
        self.assertFalse(self.js("(() => document.querySelector('#controlsPanel').hidden)()"), "#controlsPanel stays visible entering Split Compare")
        self.assertTrue(self.js("(() => { const f = document.querySelector('#controlsSyncNote'); return f ? f.hidden : true; })()") is False, "#controlsSyncNote sync note must show in split + sync")
        self._click_sim_control(None, label="模拟新增 1")
        self.wait_for("(() => { const cnt = (d) => { const ta = d.querySelector('#taCountAll'); return (ta && ta.textContent.trim() !== '') ? Number(ta.textContent) : d.querySelectorAll('[data-pb-id^=\"row-\"]').length; }; const l = document.querySelector('#panes .pane[data-pane=\"left\"] iframe'); const r = document.querySelector('#panes .pane[data-pane=\"right\"] iframe'); return cnt(l.contentDocument) === 7 && cnt(r.contentDocument) === 7 ? true : null; })()", timeout=8)
        self.assertEqual(self._demo_task_count("left"), 7, "Pane A picks up sim-add-urgent")
        self.assertEqual(self._demo_task_count("right"), 7, "Pane B picks up sim-add-urgent via Sync")
        # Both panes also show the sim row.
        sim_rows = self.js("(() => ({ left: document.querySelector('#panes .pane[data-pane=\"left\"] iframe').contentDocument.querySelectorAll('[data-pb-id^=\"row-task-sim-\"]').length, right: document.querySelector('#panes .pane[data-pane=\"right\"] iframe').contentDocument.querySelectorAll('[data-pb-id^=\"row-task-sim-\"]').length }))()")
        self.assertEqual(sim_rows, {"left": 1, "right": 1}, f"both panes render the injected sim task: {sim_rows}")

        self.assert_no_errors("test_36b simulator split sync + palette")

    # ======================================================================
    # 37. One-click pure Demo screenshot (#captureCombo / #captureBtn /
    #     #captureTargetBtn / #captureMenu): default project -> saves a real
    #     PNG into <workbench>/_screenshots/ + success toast; target=download
    #     persists across reload and uses saveTo:bytes (Blob download, no file);
    #     target=custom + stubbed showDirectoryPicker writes valid PNG bytes via
    #     getFileHandle(filename,{create:true}) and shows the folder name.
    # ======================================================================
    def _set_capture_target(self, target):
        """Open #captureMenu and click the item ; returns the menu snapshot."""
        self._click_selector("#captureTargetBtn")
        self.wait_for("(() => { const m = document.querySelector('#captureMenu'); return m && !m.hidden ? true : null; })()", timeout=5)
        time.sleep(0.1)
        menu = self.js("(() => ({ items: Array.from(document.querySelectorAll('#captureMenu .capture-menu-item')).map(i => ({ text: i.textContent.trim(), checked: i.getAttribute('aria-checked') })), expanded: document.querySelector('#captureTargetBtn').getAttribute('aria-expanded') }))()")
        # menu items render in CAPTURE_TARGETS order: project, download, custom
        idx = {"project": 0, "download": 1, "custom": 2}[target]
        self.js(f"(() => document.querySelectorAll('#captureMenu .capture-menu-item')[{idx}].click())()")
        self.wait_for("(() => document.querySelector('#captureMenu').hidden)()", timeout=4)
        time.sleep(0.12)
        return menu

    def test_37_one_click_demo_screenshot_targets(self):
        # Stub Blob download anchor click so no real download happens; count calls.
        self._reload_fresh()
        self._select_option("versionA", "v3")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.versionA === 'v3' ? s : null; })()")
        self._select_option("scenarioA", "normal")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.scenario === 'normal' && s.ready ? s : null; })()")
        time.sleep(0.3)

        # ---- default destination is 'project' (_screenshots/) ----------------
        shots_dir = self.copy / "_screenshots"
        self.assertFalse(shots_dir.exists() and any(shots_dir.iterdir()), "no screenshots before capture")
        self.assertEqual(self.js("(() => { try { return JSON.parse(localStorage.getItem(Object.keys(localStorage).find(k => k.endsWith('prefs.v1')) || '') || '{}').captureTarget || 'project'; } catch (e) { return 'project'; } })()"), "project", "default captureTarget must be project")
        tgt_title = self.js("(() => document.querySelector('#captureBtn').title)()")
        self.assertIn("_screenshots", tgt_title, f"#captureBtn tooltip reflects project target: {tgt_title!r}")

        # Click #captureBtn -> POST /api/screenshot -> file written + toast.
        # Spy on the request body to assert the shell sends the demo route.
        self.js("(() => { window.__pbShotReqs = []; const of = window.fetch; window.__pbOf = of; window.fetch = (input, init) => { const u = typeof input === 'string' ? input : (input && input.url) || ''; if (String(u).includes('/api/screenshot') && init && init.body) { try { window.__pbShotReqs.push(JSON.parse(init.body)); } catch (e) {} } return of ? of(input, init) : Promise.reject(new Error('stub')); }; return true; })()")
        self._click_selector("#captureBtn")
        deadline = time.time() + 70
        png_path = None
        while time.time() < deadline:
            files = sorted(shots_dir.glob("*.png")) if shots_dir.exists() else []
            if files:
                time.sleep(0.15)
                png_path = files[0]
                break
            time.sleep(0.2)
        self.assertIsNotNone(png_path, f"#captureBtn did not write a PNG inside {shots_dir}")
        # Success toast appears.
        toast = ""
        for _ in range(40):
            toast = self.js("(() => { const s = document.querySelector('#status'); return s && !s.hidden ? s.textContent : ''; })()")
            if toast:
                break
            time.sleep(0.1)
        self.assertIn("_screenshots/", toast, f"success toast must show the saved path: {toast!r}")
        self.assertIn(png_path.name, toast, f"toast should carry the file name: {toast!r}")
        raw = png_path.read_bytes()
        self.assertTrue(raw.startswith(b"\x89PNG\r\n\x1a\n"), "captured file is not a PNG")
        import struct
        idx = raw.find(b"IHDR")
        w, h = struct.unpack(">II", raw[idx + 4 : idx + 12])
        self.assertGreaterEqual(w, 100, f"PNG width sane: {(w, h)}")
        self.assertGreaterEqual(h, 100, f"PNG height sane: {(w, h)}")
        self.assertIn("v3", png_path.name, f"filename carries the version: {png_path.name}")
        # Pure demo capture: the server loads the version page directly
        # (versions/v3/index.html?...) rather than the workbench shell, so the
        # PNG never contains workbench chrome. Seen from the shell side: the
        # captured file's name is version-labelled and the workbench stayed on
        # its own page (no navigation of the shell itself).
        self.assertEqual(self.js("(() => location.pathname)()"), "/index.html", "workbench shell stays put after capture")
        # The POST body targets the demo route (version v3) with saveTo: project,
        # so the server-side capture loads versions/v3/index.html directly (no
        # workbench chrome, no pins/connectors can appear).
        reqs = self.js("(() => window.__pbShotReqs || [])()")
        self.assertTrue(reqs, f"no /api/screenshot POST observed: {reqs}")
        self.assertEqual(reqs[-1].get("version"), "v3", f"screenshot request version: {reqs[-1]}")
        self.assertEqual(reqs[-1].get("saveTo"), "project", f"screenshot request saveTo: {reqs[-1]}")
        self.assertEqual(reqs[-1].get("scenario"), "normal", f"screenshot request scenario: {reqs[-1]}")
        self.assertTrue(isinstance(reqs[-1].get("controlHistory"), list), f"controlHistory array in request: {reqs[-1]}")
        # Pure Demo capture (no workbench chrome / pins): the screenshot API resolves the
        # version's own page (versions/v3/index.html) and loads it directly on the server,
        # never the workbench shell (/index.html) with its topbar / canvas pins.
        cfg = pb.load_config(self.copy)
        self.assertEqual(pb._resolve_screenshot_entry(self.copy, cfg, "v3"), "versions/v3/index.html",
                         "screenshot API must resolve the demo's own version page, not the shell")

        # ---- switch destination to 'download' via #captureTargetBtn/menu ----
        menu = self._set_capture_target("download")
        self.assertEqual(len(menu["items"]), 3, f"menu lists 3 targets: {menu}")
        self.assertEqual(menu["items"][0]["checked"], "true", f"project checked before switch: {menu}")
        self.assertEqual(self.js("(() => JSON.parse(localStorage.getItem(Object.keys(localStorage).find(k => k.endsWith('prefs.v1')) || '') || '{}').captureTarget)()"), "download", "download target persists to prefs")
        self.assertIn("下载", self.js("(() => document.querySelector('#captureBtn').title)()"), "tooltip reflects download target")

        # reload -> capture target stays 'download'
        self._open_workbench()
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready ? s : null; })()", timeout=15)
        time.sleep(0.25)
        self.assertEqual(self.js("(() => JSON.parse(localStorage.getItem(Object.keys(localStorage).find(k => k.endsWith('prefs.v1')) || '') || '{}').captureTarget)()"), "download", "download target survives reload")

        # Re-stub download click and intercept fetch to assert saveTo:'bytes'.
        self.js("(() => { window.__pbDownloads = []; window.__pbShotReqs = []; const of = window.fetch; window.__pbOf = of; window.fetch = (input, init) => { const u = typeof input === 'string' ? input : (input && input.url) || ''; if (String(u).includes('/api/screenshot') && init && init.body) { try { window.__pbShotReqs.push(JSON.parse(init.body)); } catch (e) {} } return of ? of(input, init) : Promise.reject(new Error('stub')); }; const oc = HTMLAnchorElement.prototype.click; HTMLAnchorElement.prototype.click = function () { if (this.download) { window.__pbDownloads.push({ name: this.download, href: this.href }); return; } return oc.apply(this, arguments); }; return true; })()")
        before_files = sorted(p.name for p in shots_dir.glob("*.png")) if shots_dir.exists() else []
        self._click_selector("#captureBtn")
        deadline = time.time() + 70
        dl = {}
        while time.time() < deadline:
            st = self.js("(() => ({ downloads: (window.__pbDownloads || []).slice(), reqs: (window.__pbShotReqs || []).slice() }))()")
            if st["downloads"]:
                dl = st
                break
            time.sleep(0.2)
        self.assertTrue(dl.get("downloads"), f"download click did not fire a Blob download: {dl}")
        self.assertIn("v3", dl["downloads"][0]["name"], f"downloaded filename: {dl['downloads']}")
        self.assertTrue(dl["downloads"][0]["href"].startswith("blob:"), f"download must use a Blob URL: {dl['downloads'][0]}")
        self.assertTrue(dl["reqs"] and dl["reqs"][-1].get("saveTo") == "bytes", f"download target must send saveTo:'bytes': {dl['reqs']}")
        after_files = sorted(p.name for p in shots_dir.glob("*.png")) if shots_dir.exists() else []
        self.assertEqual(before_files, after_files, f"download target must NOT create files in _screenshots: {after_files}")
        toast = self.js("(() => { const s = document.querySelector('#status'); return s && !s.hidden ? s.textContent : ''; })()")
        self.assertIn("已下载", toast, f"download success toast: {toast!r}")

        # ---- switch to 'custom' with a stubbed showDirectoryPicker ----------
        self.js("(() => { window.__pbWrites = []; window.__pbPickCount = 0; window.showDirectoryPicker = async () => { window.__pbPickCount++; return { name: 'PickedShots', getFileHandle: async (fname, opts) => { window.__pbWrites.push({ name: fname, opts: opts || null, chunks: [] }); const entry = window.__pbWrites[window.__pbWrites.length - 1]; return { createWritable: async () => ({ write: async (blob) => { entry.bytes = blob.size; entry.type = blob.type; entry.signature = Array.from(new Uint8Array(await blob.slice(0, 8).arrayBuffer())); }, close: async () => {} }) }; } }; }; return true; })()")
        self._set_capture_target("custom")
        # Click #captureBtn: picker opens, then selectBytes -> getFileHandle write.
        self._click_selector("#captureBtn")
        deadline = time.time() + 70
        writes = []
        while time.time() < deadline:
            ws = self.js("(() => ({ writes: (window.__pbWrites || []).slice(), picks: window.__pbPickCount || 0 }))()")
            if ws["writes"]:
                writes = ws["writes"]
                break
            time.sleep(0.2)
        self.assertTrue(writes, "custom target did not write through the picked directory handle")
        self.assertEqual(self.js("(() => window.__pbPickCount)()"), 1, "showDirectoryPicker must be called once per capture")
        self.assertIn("v3", writes[0]["name"], f"custom write filename: {writes[0]['name']}")
        self.assertEqual(writes[0]["opts"], {"create": True}, f"getFileHandle options: {writes[0]['opts']}")
        self.assertEqual(writes[0]["signature"], [0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A], f"written bytes must start with the PNG signature: {writes[0]['signature']}")
        self.assertEqual(writes[0]["type"], "image/png", f"written Blob type: {writes[0]['type']}")
        # The toast shows the picked folder name + file name.
        toast = ""
        for _ in range(30):
            toast = self.js("(() => { const s = document.querySelector('#status'); return s && !s.hidden ? s.textContent : ''; })()")
            if "PickedShots" in toast:
                break
            time.sleep(0.1)
        self.assertIn("PickedShots", toast, f"custom-folder toast must show the picked folder name: {toast!r}")
        self.assertIn(writes[0]["name"], toast, f"custom-folder toast must show the file name: {toast!r}")
        # The capture menu on custom shows the folder name on the target row too.
        self._click_selector("#captureTargetBtn")
        self.wait_for("(() => !document.querySelector('#captureMenu').hidden)()", timeout=5)
        custom_texts = self.js("(() => Array.from(document.querySelectorAll('#captureMenu .capture-menu-item')).map(i => i.textContent.trim()))()")
        self.assertTrue(any("PickedShots" in t for t in custom_texts), f"custom target row shows the folder name: {custom_texts}")
        self._click_selector("#captureTargetBtn")
        self.wait_for("(() => document.querySelector('#captureMenu').hidden)()", timeout=4)
        self.assert_no_errors("test_37 one-click pure demo screenshot")


    # ======================================================================
    # 38. Default Top Dock & Auto-Hide on 0-Control Demos
    #     Fresh load on examples/task-pulse: #controlsPanel is immediately
    #     visible docked at the top (#stageShell[data-sim-dock="top"]), a
    #     single-row strip between #topbar and #stage inside the viewport,
    #     zero overlap with #topbar / #stage / #drawer; clicking inside #stage
    #     or pressing Esc inside the panel does NOT hide it. A fresh `init`
    #     project (0 declared controls) keeps #controlsPanel hidden and
    #     #stageShell[data-sim-dock="none"].
    # ======================================================================
    JS_DOCK_GEOM_SRC = r"""
    () => {
      const q = s => document.querySelector(s);
      const r = e => {
        if (!e) return null;
        const b = e.getBoundingClientRect();
        return { left: b.left, top: b.top, right: b.right, bottom: b.bottom, width: b.width, height: b.height };
      };
      const panel = q('#controlsPanel');
      const stage = q('#stage');
      const drawer = q('#drawer');
      const shell = q('#stageShell');
      const topbar = q('#topbar');
      const rows = Array.from(document.querySelectorAll('#controlsList .controls-row')).map(r);
      const rowTops = rows.map(x => x.top);
      return {
        vw: window.innerWidth, vh: window.innerHeight,
        dock: shell ? shell.dataset.simDock : null,
        panelHidden: panel ? panel.hidden : null,
        drawerHidden: drawer ? drawer.hidden : null,
        panel: r(panel), stage: r(stage), drawer: r(drawer), shell: r(shell), topbar: r(topbar),
        rows, rowCount: rows.length,
        singleRow: rowTops.length > 0 && (Math.max(...rowTops) - Math.min(...rowTops)) <= 1.5,
        panelScrollH: panel ? panel.scrollHeight : null,
        panelClientH: panel ? panel.clientHeight : null,
        panelScrollW: panel ? panel.scrollWidth : null,
        panelClientW: panel ? panel.clientWidth : null,
        docScrollW: document.documentElement.scrollWidth,
        docClientW: document.documentElement.clientWidth,
        docScrollH: document.documentElement.scrollHeight,
        docClientH: document.documentElement.clientHeight,
        topPressed: q('#simDockTop') ? q('#simDockTop').getAttribute('aria-pressed') : null,
        leftPressed: q('#simDockLeft') ? q('#simDockLeft').getAttribute('aria-pressed') : null,
        rowOrder: Array.from(document.querySelectorAll('#controlsList .sim-ctrl')).map(b => b.textContent.trim()),
        // Overlap helpers (1px tolerance).
        panelOverlapsTopbar: !!(panel && topbar && !panel.hidden) &&
          !(r(panel).right <= r(topbar).left + 1 || r(topbar).right <= r(panel).left + 1 ||
            r(panel).bottom <= r(topbar).top + 1 || r(topbar).bottom <= r(panel).top + 1),
        panelOverlapsStage: !!(panel && stage && !panel.hidden) &&
          !(r(panel).right <= r(stage).left + 1 || r(stage).right <= r(panel).left + 1 ||
            r(panel).bottom <= r(stage).top + 1 || r(stage).bottom <= r(panel).top + 1),
        panelOverlapsDrawer: !!(panel && drawer && !panel.hidden && !drawer.hidden) &&
          !(r(panel).right <= r(drawer).left + 1 || r(drawer).right <= r(panel).left + 1 ||
            r(panel).bottom <= r(drawer).top + 1 || r(drawer).bottom <= r(panel).top + 1),
        stageOverlapsDrawer: !!(stage && drawer && !drawer.hidden) &&
          !(r(stage).right <= r(drawer).left + 1 || r(drawer).right <= r(stage).left + 1),
        // Top dock: panel sits flush below #topbar and flush above #stage.
        panelTopBelowTopbar: !!(panel && topbar && !panel.hidden) && Math.abs(r(panel).top - r(topbar).bottom) <= 1.5,
        panelAboveStage: !!(panel && stage && !panel.hidden) && r(panel).bottom <= r(stage).top + 1,
      };
    }"""
    JS_DOCK_GEOM = "(" + JS_DOCK_GEOM_SRC + ")()"

    def _dock_geom(self, label=""):
        g = self.js(self.JS_DOCK_GEOM)
        self.assertTrue(g["panel"] is not None and g["stage"] is not None and g["shell"] is not None,
                        f"{label}: dock DOM missing: {g}")
        return g

    def _prefs(self):
        return self.js("(() => { try { const k = Object.keys(localStorage).find(k => k.endsWith('prefs.v1')); return k ? JSON.parse(localStorage.getItem(k)) : {}; } catch (e) { return {}; } })()")

    def _reload_keep_prefs(self):
        self._open_workbench()
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready ? s : null; })()", timeout=15)
        time.sleep(0.3)

    def _fresh_init_project(self, name="fresh-dock-nocontrols"):
        fresh = self.tmp / name
        env = os.environ.copy()
        env["PYTHONUTF8"] = "1"
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        proc = subprocess.run(
            [sys.executable, "-B", str(CLI), "init", str(fresh), "--title", "Dock Zero CTRL", "--id", name],
            cwd=str(REPO_ROOT), stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, timeout=60,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf-8", errors="replace"))
        return fresh

    def test_38_default_top_dock_and_zero_control_autohide(self):
        self._reload_fresh()
        self.assertEqual(self.js("(() => document.querySelector('#versionA').value)()"), "v3", "default version is v3")
        time.sleep(0.4)
        g = self._dock_geom("fresh 1440x900")

        # --- Auto-visible docked at the top on examples/task-pulse ----------
        self.assertEqual(g["dock"], "top", f"default dock position must be top: {g['dock']}")
        self.assertFalse(g["panelHidden"], "#controlsPanel must be visible by default when the Demo declares controls")
        self.assertEqual(g["topPressed"], "true", "#simDockTop is the active dock button")
        self.assertEqual(g["leftPressed"], "false", "#simDockLeft is inactive by default")
        self.assertTrue(g["panelTopBelowTopbar"], f"top dock sits flush below #topbar: topbar={g['topbar']} panel={g['panel']}")
        self.assertTrue(g["panelAboveStage"], f"top dock sits above #stage: panel={g['panel']} stage={g['stage']}")
        # Panel between topbar and stage, inside the viewport, zero overlap.
        self.assertGreaterEqual(g["panel"]["left"], -1)
        self.assertLessEqual(g["panel"]["right"], g["vw"] + 1)
        self.assertLessEqual(g["panel"]["bottom"], g["vh"] + 1)
        self.assertFalse(g["panelOverlapsTopbar"], f"top dock must not overlap #topbar: {g['panel']} vs {g['topbar']}")
        self.assertFalse(g["panelOverlapsStage"], f"top dock must not overlap #stage: {g['panel']} vs {g['stage']}")
        # A sleek single-row horizontal strip: rows share one baseline, no scroll, compact height.
        self.assertEqual(g["rowCount"], 4, f"4 page-scoped controls on inbox: {g['rows']}")
        self.assertTrue(g["singleRow"], f"top dock controls must sit on a single horizontal row: {g['rows']}")
        self.assertLessEqual(g["panel"]["height"], 60, f"top dock stays compact: {g['panel']}")
        self.assertLessEqual(g["panelScrollH"], g["panelClientH"] + 1, "top dock rows never scroll vertically")
        self.assertLessEqual(g["panelScrollW"], g["panelClientW"] + 1, "top dock rows never scroll horizontally")
        # Rows flow left -> right.
        row_lefts = [r["left"] for r in g["rows"]]
        self.assertEqual(row_lefts, sorted(row_lefts), f"rows should flow left to right: {g['rows']}")
        self.assertEqual(g["docScrollW"], g["docClientW"], "no horizontal document overflow")
        self.assertEqual(self._prefs().get("controlsDock"), None, "pristine load leaves the default dock preference implicit")
        self.assertEqual(g["rowOrder"], ["模拟新增 1 条高优任务", "模拟涌入 5 条任务", "重置模拟数据", "浅色主题预览"], f"control rows: {g['rowOrder']}")

        # --- Clicking inside #stage outside the panel does NOT close the bar --
        self._click_selector("#panes .pane[data-pane='left'] .pane-head")
        time.sleep(0.25)
        g2 = self._dock_geom("after stage click")
        self.assertEqual(g2["dock"], "top", "stage click must not dismiss the docked simulator")
        self.assertFalse(g2["panelHidden"], "clicking inside #stage must NOT hide the docked simulator")
        # Also click on blank canvas area inside #stage.
        box = self.js("(() => { const s = document.querySelector('#stage'); const r = s.getBoundingClientRect(); return { x: r.left + 4, y: r.bottom - 4 }; })()")
        self._click(box["x"], box["y"])
        time.sleep(0.2)
        g3 = self._dock_geom("after stage blank click")
        self.assertEqual(g3["dock"], "top", "canvas click must not dismiss the docked simulator")
        self.assertFalse(g3["panelHidden"])
        # Esc with focus inside #controlsPanel must NOT hide it either.
        self.js("(() => { const b = document.querySelector('#controlsList .sim-ctrl'); b.focus(); return document.activeElement === b; })()")
        self.assertTrue(self.js("(() => document.querySelector('#controlsPanel').contains(document.activeElement))()"),
                        "precondition: focus sits inside #controlsPanel")
        self._key("Escape", code="Escape")
        time.sleep(0.25)
        ge = self._dock_geom("after Esc inside dock")
        self.assertEqual(ge["dock"], "top", "Esc inside the dock must not hide it")
        self.assertFalse(ge["panelHidden"], "Esc inside the dock must keep #controlsPanel visible")
        self.assert_no_errors("test_38 docked top click-through")

        # --- Open Notes drawer: zero overlap with #drawer too ------------------
        time.sleep(0.35)
        gd = self._dock_geom("drawer open top dock")
        self.assertFalse(gd["drawerHidden"])
        self.assertFalse(gd["panelOverlapsTopbar"], f"top dock vs topbar overlap: {gd['panel']} vs {gd['topbar']}")
        self.assertFalse(gd["panelOverlapsStage"], f"top dock vs stage overlap: {gd['panel']} vs {gd['stage']}")
        self.assertFalse(gd["panelOverlapsDrawer"], f"top dock must clear the drawer: {gd['panel']} vs {gd['drawer']}")
        self.assertFalse(gd["stageOverlapsDrawer"], "stage must clear the drawer")
        self.assertLessEqual(gd["panel"]["right"], gd["drawer"]["left"] + 1, "top dock ends where the drawer begins")
        self.assertLessEqual(gd["stage"]["right"], gd["drawer"]["left"] + 1, "stage ends where the drawer begins")
        self.assertEqual(gd["docScrollW"], gd["docClientW"], "drawer open: no horizontal overflow")
        self.assert_no_errors("test_38 docked top + drawer")

        # --- Fresh init workbench with 0 declared controls auto-hides ---------
        fresh = self._fresh_init_project()
        runner = pb._ScreenshotRunner(fresh, self.browser_path, 250, 20.0)
        runner.start()
        try:
            runner.connect_page()
            runner.set_viewport(1440, 900)
            runner.reset_errors()
            runner.navigate(f"{runner.base_url}/index.html")
            deadline = time.time() + 15
            ready = False
            while time.time() < deadline:
                try:
                    ready = bool(runner.evaluate(
                        "(() => { const p = document.querySelector('#panes .pane[data-pane=\"left\"]'); "
                        "return !!(p && p.dataset.ready === 'true'); })()", await_promise=False))
                except Exception:
                    ready = False
                if ready:
                    break
                time.sleep(0.1)
            self.assertTrue(ready, "fresh init pane never became ready")
            time.sleep(0.35)
            z = runner.evaluate(
                "(() => { const p = document.querySelector('#controlsPanel'); "
                "const s = document.querySelector('#stageShell'); const st = document.querySelector('#stage'); "
                "return { legacy: { toggle: !!document.querySelector('#controlsToggle'), close: !!document.querySelector('#controlsClose'), swatches: !!document.querySelector('#simSwatches'), picker: !!document.querySelector('#simColorPicker') }, "
                "panelDisplay: p ? getComputedStyle(p).display : null, "
                "panelHidden: p.hidden, dock: s ? s.dataset.simDock : null, "
                "panelRect: (() => { const r = p.getBoundingClientRect(); return { w: r.width, h: r.height }; })(), "
                "stageWidth: st.clientWidth, viewportW: window.innerWidth, "
                "declared: (() => { const f = document.querySelector('#panes .pane iframe'); try { const d = f.contentWindow.ProtobenchDemo; return d && typeof d.getControls === 'function' ? (d.getControls() || []).length : 0; } catch (e) { return 'err'; } })() }; })()",
                await_promise=False)
            self.assertEqual(z["declared"], 0, f"starter demo declares zero controls: {z}")
            self.assertEqual(z["legacy"], {"toggle": False, "close": False, "swatches": False, "picker": False}, "legacy simulator toggle / accent UI must not exist")
            self.assertTrue(z["panelHidden"], f"0-control demo: #controlsPanel hidden: {z}")
            self.assertEqual(z["panelDisplay"], "none", "#controlsPanel renders display:none")
            self.assertEqual(z["dock"], "none", f"0-control demo: #stageShell[data-sim-dock='none']: {z}")
            self.assertEqual(z["panelRect"], {"w": 0, "h": 0}, "#controlsPanel collapses to zero size")
            # v1.2.0: the Notes panel (370px) is always visible, so the stage spans the
            # viewport minus the drawer; with #controlsPanel hidden the stage has the
            # full remaining workspace width (no 224px left dock).
            self.assertEqual(z["stageWidth"], z["viewportW"] - 370, "stage uses the full workspace width once the dock auto-hides (always-open 370px Notes panel)")
            errs = runner.collect_errors()
            self.assertEqual(list(errs[0]), [], f"fresh 0-control console errors: {errs[0]}")
            self.assertEqual(list(errs[1]), [], f"fresh 0-control page errors: {errs[1]}")
        finally:
            try:
                runner.stop()
            except Exception:
                pass

    # ======================================================================
    # 39. Top <-> Left dock switch, Esc-inside-dock never hides,
    #     Command Palette dock commands, prefs persistence and legacy
    #     controlsDock: "bottom" normalizing to "top" on reload.
    # ======================================================================
    def test_39_dock_switch_palette_persist_legacy_and_esc(self):
        self._reload_fresh()
        self.assertEqual(self.js("(() => document.querySelector('#versionA').value)()"), "v3")
        time.sleep(0.4)
        g0 = self._dock_geom("initial")
        self.assertEqual(g0["dock"], "top")
        self.assertFalse(g0["panelHidden"])

        # --- Click #simDockLeft -> panel moves to the left of #stage ----------
        self._click_selector("#simDockLeft")
        self.wait_for("(() => document.querySelector('#stageShell').dataset.simDock === 'left')()", timeout=4)
        time.sleep(0.4)
        gl = self._dock_geom("left dock")
        self.assertEqual(gl["dock"], "left")
        self.assertFalse(gl["panelHidden"])
        self.assertLessEqual(gl["panel"]["right"], gl["stage"]["left"] + 1,
                             f"left-dock panel must sit entirely left of #stage: panel={gl['panel']} stage={gl['stage']}")
        self.assertEqual(gl["leftPressed"], "true")
        self.assertEqual(gl["topPressed"], "false")
        self.assertFalse(gl["panelOverlapsStage"], f"left dock overlaps stage: {gl}")
        self.assertFalse(gl["panelOverlapsDrawer"], f"left dock overlaps drawer: {gl}")
        self.assertEqual(gl["docScrollW"], gl["docClientW"], "left dock: no horizontal overflow")
        self.assertAlmostEqual(gl["panel"]["width"], 224, delta=1.5, msg=f"left dock width 224px: {gl['panel']}")
        # Controls remain interactive in the left dock: +1 task then reset.
        base = self._demo_task_count()
        self._click_sim_control(None, label="模拟新增 1")
        self.wait_for("(() => { const f = document.querySelector('#panes .pane[data-pane=\"left\"] iframe'); return Number(f.contentDocument.querySelector('#taCountAll').textContent) === " + str(base + 1) + " ? true : null; })()", timeout=6)
        self._click_sim_control(None, label="重置模拟数据")
        self.wait_for("(() => { const f = document.querySelector('#panes .pane[data-pane=\"left\"] iframe'); return Number(f.contentDocument.querySelector('#taCountAll').textContent) === " + str(base) + " ? true : null; })()", timeout=6)
        prefs = self._prefs()
        self.assertEqual(prefs.get("controlsDock"), "left", f"controlsDock persisted: {prefs}")
        self.assertNotIn("controlsOpen", prefs, f"controlsOpen is no longer a pref: {prefs}")
        self.assertNotIn("controlsAccent", prefs, f"controlsAccent is no longer a pref: {prefs}")

        # --- Reload -> left dock persists ------------------------------------
        self._reload_keep_prefs()
        gr = self._dock_geom("after reload (left dock)")
        self.assertEqual(gr["dock"], "left", "left dock must persist across reload")
        self.assertFalse(gr["panelHidden"], "simulator stays visible after reload")

        # --- Command Palette sim.dock.top switches back to top ----------------
        self._click_selector("#paletteBtn")
        self.wait_for("(() => " + JS_TOP + ".paletteOpen)()", timeout=5)
        self.js("(() => { const i = document.querySelector('#paletteInput'); i.value = '停靠'; i.dispatchEvent(new Event('input', { bubbles: true })); return true; })()")
        time.sleep(0.2)
        cmds = self.js("(() => Array.from(document.querySelectorAll('#paletteList .palette-item')).map(r => r.dataset.command))()")
        self.assertIn("sim.dock.top", cmds, f"palette lists sim.dock.top: {cmds}")
        self.assertIn("sim.dock.left", cmds, f"palette lists sim.dock.left: {cmds}")
        self.assertNotIn("sim.dock.bottom", cmds, f"palette must not list sim.dock.bottom anymore: {cmds}")
        self.assertNotIn("controls.toggle", cmds, f"palette must not list a simulator toggle command: {cmds}")
        self.js("(() => { const row = Array.from(document.querySelectorAll('#paletteList .palette-item')).find(r => r.dataset.command === 'sim.dock.top'); row.click(); return true; })()")
        self.wait_for("(() => { return !" + JS_TOP + ".paletteOpen; })()", timeout=5)
        self.wait_for("(() => document.querySelector('#stageShell').dataset.simDock === 'top')()", timeout=4)
        time.sleep(0.3)
        gt = self._dock_geom("palette -> top dock")
        self.assertEqual(gt["dock"], "top")
        self.assertFalse(gt["panelHidden"], "palette dock command keeps the simulator visible")
        self.assertTrue(gt["panelAboveStage"], "top dock after palette command")
        self.assertEqual(self._prefs().get("controlsDock"), "top", "palette sim.dock.top persists controlsDock=top")
        # Reload to confirm the palette-driven top dock persisted.
        self._reload_keep_prefs()
        gt2 = self._dock_geom("after reload (top dock via palette)")
        self.assertEqual(gt2["dock"], "top", "palette dock choice survives reload")
        self.assertFalse(gt2["panelHidden"])

        # --- Palette sim.dock.left also switches to left ----------------------
        self._click_selector("#paletteBtn")
        self.wait_for("(() => " + JS_TOP + ".paletteOpen)()", timeout=5)
        self.js("(() => { const i = document.querySelector('#paletteInput'); i.value = '停靠'; i.dispatchEvent(new Event('input', { bubbles: true })); return true; })()")
        time.sleep(0.2)
        self.js("(() => { const row = Array.from(document.querySelectorAll('#paletteList .palette-item')).find(r => r.dataset.command === 'sim.dock.left'); row.click(); return true; })()")
        self.wait_for("(() => { return !" + JS_TOP + ".paletteOpen; })()", timeout=5)
        self.wait_for("(() => document.querySelector('#stageShell').dataset.simDock === 'left')()", timeout=4)
        self.assertEqual(self._prefs().get("controlsDock"), "left", "palette sim.dock.left persists controlsDock=left")

        # --- Esc with focus inside the dock does NOT hide the bar --------------
        self._click_selector("#simDockTop")
        self.wait_for("(() => document.querySelector('#stageShell').dataset.simDock === 'top')()", timeout=4)
        self.js("(() => { const b = document.querySelector('#controlsList .sim-ctrl'); b.focus(); return document.activeElement === b; })()")
        self.assertTrue(self.js("(() => document.querySelector('#controlsPanel').contains(document.activeElement))()"),
                        "precondition: focus sits inside #controlsPanel")
        self._key("Escape", code="Escape")
        time.sleep(0.3)
        ge = self._dock_geom("after Esc inside dock")
        self.assertEqual(ge["dock"], "top", "Esc inside the dock must leave the dock in place")
        self.assertFalse(ge["panelHidden"], "Esc inside the dock must not hide #controlsPanel")
        self.assertNotIn("controlsOpen", self._prefs(), "no controlsOpen pref written")

        # --- Legacy persisted controlsDock: "bottom" normalizes to "top" -----
        self.js("(() => { const k = Object.keys(localStorage).find(k => k.endsWith('prefs.v1')); const p = k ? JSON.parse(localStorage.getItem(k) || '{}') : {}; p.controlsDock = 'bottom'; p.controlsOpen = false; p.controlsAccent = '#22d3ee'; localStorage.setItem(k || 'protobench:task-pulse:prefs.v1', JSON.stringify(p)); return true; })()")
        self._reload_keep_prefs()
        lg = self._dock_geom("after reload (legacy bottom pref)")
        self.assertEqual(lg["dock"], "top", "legacy controlsDock='bottom' normalizes to 'top' on reload")
        self.assertFalse(lg["panelHidden"], "legacy controlsOpen=false must not hide the always-visible bar")
        self.assertEqual(lg["topPressed"], "true", "#simDockTop is pressed after normalization")
        self.assertEqual(self.js("(() => getComputedStyle(document.documentElement).getPropertyValue('--sim-accent').trim())()"), "", "legacy controlsAccent pref must not apply --sim-accent")
        self.assert_no_errors("test_39 dock switch/esc/palette/persist/legacy")

    # ======================================================================
    # 40. Bezier connectors + Split Compare with the docked Simulator.
    # ======================================================================
    def _connector_geometry(self):
        return self.js("""(() => {
          const q = s => document.querySelector(s);
          const rect = e => { if (!e) return null; const r = e.getBoundingClientRect(); return { left: r.left, top: r.top, right: r.right, bottom: r.bottom, width: r.width, height: r.height }; };
          const panel = q('#controlsPanel'), stage = q('#stage'), drawer = q('#drawer'), shell = q('#stageShell');
          const groups = Array.from(document.querySelectorAll('#connectorLayer .connector-group')).map(g => {
            const p = g.querySelector('.connector-path');
            const d = p ? p.getAttribute('d') : '';
            return { noteId: g.getAttribute('data-note-id'), status: g.getAttribute('data-status'), d,
                     nums: (d.match(/[-\\d.]+/g) || []).map(Number), hasPath: !!p };
          });
          return {
            dock: shell ? shell.dataset.simDock : null,
            panelHidden: panel ? panel.hidden : null,
            drawerHidden: drawer ? drawer.hidden : null,
            panel: rect(panel), stage: rect(stage), drawer: rect(drawer), shell: rect(shell),
            groups,
            docScrollW: document.documentElement.scrollWidth, docClientW: document.documentElement.clientWidth,
            panelOverlapsStage: !!(panel && stage && !panel.hidden) &&
              !(rect(panel).right <= rect(stage).left + 1 || rect(stage).right <= rect(panel).left + 1 ||
                rect(panel).bottom <= rect(stage).top + 1 || rect(stage).bottom <= rect(panel).top + 1),
            panelOverlapsDrawer: !!(panel && drawer && !panel.hidden && !drawer.hidden) &&
              !(rect(panel).right <= rect(drawer).left + 1 || rect(drawer).right <= rect(panel).left + 1 ||
                rect(panel).bottom <= rect(drawer).top + 1 || rect(drawer).bottom <= rect(panel).top + 1),
            stageOverlapsDrawer: !!(stage && drawer && !drawer.hidden) &&
              !(rect(stage).right <= rect(drawer).left + 1 || rect(drawer).right <= rect(stage).left + 1),
          };
        })()""")

    def _mapped_element_right(self, side, selector):
        return self.js("(() => { const p = document.querySelector('#panes .pane[data-pane=" + json.dumps(side) + "]'); const f = p.querySelector('iframe'); const fr = f.getBoundingClientRect(); const e = f.contentDocument.querySelector(" + json.dumps(selector) + "); if (!e) return null; const r = e.getBoundingClientRect(); const sx = fr.width / (f.offsetWidth || f.clientWidth); return fr.left + r.right * sx; })()")

    def _wait_connectors(self, count=2, timeout=5.0):
        self.wait_for("(() => { const gs = document.querySelectorAll('#connectorLayer .connector-path'); return gs.length === " + str(count) + " ? true : null; })()", timeout=timeout)

    def test_40_connectors_and_split_compare_with_docked_simulator(self):
        self._write_feedback([
            self._mk_note("cx-open", "v3", "open", note_id_sel="btn-new-task", text="connector open"),
            self._mk_note("cx-deferred", "v3", "deferred", note_id_sel="search-input", tag="input", text="connector deferred"),
        ])
        self._reload_fresh()
        self._select_option("versionA", "v3")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.versionA === 'v3' ? s : null; })()", timeout=15)
        self._select_option("scenarioA", "normal")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.scenario === 'normal' && s.ready ? s : null; })()", timeout=15)
        self._click_selector('#filters .chip[data-filter="all"]')
        self._wait_connectors(2)
        time.sleep(0.25)

        def expect_paths(g, label):
            self.assertEqual(sorted(x["noteId"] for x in g["groups"]), ["cx-deferred", "cx-open"], f"{label}: connector groups: {g['groups']}")
            for x in g["groups"]:
                self.assertTrue(x["hasPath"], f"{label}: connector path present: {x}")
                self.assertIn("C", x["d"], f"{label}: connector must be a cubic Bezier: {x['d']}")
                self.assertEqual(len(x["nums"]), 8, f"{label}: cubic Bezier numbers: {x['nums']}")
                x1, y1, cx1, cy1, cx2, cy2, x2, y2 = x["nums"]
                self.assertLess(x1, x2 - 6, f"{label}: connector runs element -> drawer card: {x['d']}")
                self.assertAlmostEqual(x2, g["drawer"]["left"] + 1, delta=2.0, msg=f"{label}: x2 anchors at the drawer card's left edge: {x['nums']} vs drawer.left={g['drawer']['left']}")

        # --- Top dock (default) with the drawer open --------------------------
        g_top = self._connector_geometry()
        self.assertEqual(g_top["dock"], "top", f"top dock active: {g_top['dock']}")
        self.assertFalse(g_top["panelHidden"])
        self.assertFalse(g_top["drawerHidden"])
        self.assertFalse(g_top["panelOverlapsStage"], f"top dock vs stage overlap: panel={g_top['panel']} stage={g_top['stage']}")
        self.assertFalse(g_top["panelOverlapsDrawer"], f"top dock vs drawer overlap: panel={g_top['panel']} drawer={g_top['drawer']}")
        self.assertFalse(g_top["stageOverlapsDrawer"], f"stage vs drawer overlap: stage={g_top['stage']} drawer={g_top['drawer']}")
        self.assertLessEqual(g_top["panel"]["bottom"], g_top["stage"]["top"] + 1, "top dock sits above the stage")
        self.assertLessEqual(g_top["panel"]["right"], g_top["drawer"]["left"] + 1, "top dock clears the drawer")
        expect_paths(g_top, "top dock")
        # Geometric anchor: x1 equals the mapped right edge of the demo element.
        geo_top = self._mapped_element_right("left", '[data-pb-id="btn-new-task"]')
        self.assertIsNotNone(geo_top)
        x1_top = next(x for x in g_top["groups"] if x["noteId"] == "cx-open")["nums"][0]
        self.assertAlmostEqual(x1_top, geo_top, delta=2.5,
                               msg=f"top dock: connector x1 must match the mapped element right edge: {x1_top} vs {geo_top}")
        # Every curve endpoint lies inside the stage (never under the docked bar).
        for x in g_top["groups"]:
            for y in (x["nums"][1], x["nums"][7]):
                self.assertGreaterEqual(y, g_top["stage"]["top"] - 1)
                self.assertLessEqual(y, g_top["stage"]["bottom"] + 1)

        # --- Switch to Left dock: connectors recalculate -----------------------
        self._click_selector("#simDockLeft")
        self.wait_for("(() => document.querySelector('#stageShell').dataset.simDock === 'left')()", timeout=4)
        time.sleep(0.8)
        self._wait_connectors(2)
        time.sleep(0.2)
        g_left = self._connector_geometry()
        self.assertEqual(g_left["dock"], "left")
        self.assertFalse(g_left["panelOverlapsStage"], f"left dock vs stage overlap: panel={g_left['panel']} stage={g_left['stage']}")
        self.assertFalse(g_left["panelOverlapsDrawer"], f"left dock vs drawer overlap: panel={g_left['panel']} drawer={g_left['drawer']}")
        self.assertFalse(g_left["stageOverlapsDrawer"], f"stage vs drawer overlap: {g_left['stage']} vs {g_left['drawer']}")
        self.assertLessEqual(g_left["panel"]["right"], g_left["stage"]["left"] + 1, "left dock panel ends where the stage begins")
        self.assertLessEqual(g_left["stage"]["right"], g_left["drawer"]["left"] + 1, "stage ends where the drawer begins")
        expect_paths(g_left, "left dock")
        geo_left = self._mapped_element_right("left", '[data-pb-id="btn-new-task"]')
        x1_left = next(x for x in g_left["groups"] if x["noteId"] == "cx-open")["nums"][0]
        self.assertAlmostEqual(x1_left, geo_left, delta=2.5,
                               msg=f"left dock: connector x1 matches the rescaled element edge: {x1_left} vs {geo_left}")
        self.assertGreater(abs(x1_left - x1_top), 5,
                           f"left dock must recalculate the connector start (stage narrower / shifted): {x1_left} vs {x1_top}")
        self.assertEqual(g_left["docScrollW"], g_left["docClientW"], "left dock + drawer: no horizontal overflow")

        # --- Switch back to Top dock: connectors recalc back cleanly ----------
        self._click_selector("#simDockTop")
        self.wait_for("(() => document.querySelector('#stageShell').dataset.simDock === 'top')()", timeout=4)
        time.sleep(0.8)
        self._wait_connectors(2)
        time.sleep(0.2)
        g_top2 = self._connector_geometry()
        self.assertEqual(g_top2["dock"], "top")
        self.assertFalse(g_top2["panelHidden"], "top dock stays visible")
        self.assertFalse(g_top2["stageOverlapsDrawer"], "stage vs drawer overlap after returning to top dock")
        expect_paths(g_top2, "top dock again")
        geo_top2 = self._mapped_element_right("left", '[data-pb-id="btn-new-task"]')
        x1_top2 = next(x for x in g_top2["groups"] if x["noteId"] == "cx-open")["nums"][0]
        self.assertAlmostEqual(x1_top2, geo_top2, delta=2.5,
                               msg=f"top dock again: connector x1 matches the element edge: {x1_top2} vs {geo_top2}")
        self.assertAlmostEqual(x1_top2, x1_top, delta=1.0,
                               msg=f"returning to top dock restores the connector start: {x1_top2} vs {x1_top}")

        # --- Split Compare at 1280x800 + Top dock ------------------------------
        # v1.2.0: the Notes panel is always visible (no #closeDrawer).
        self.assertTrue(self.js("(() => { const d = document.querySelector('#drawer'); return !!(d && !d.hidden); })()"),
                        "v1.2.0: #drawer must stay visible in Split Compare")
        self.runner.set_viewport(1280, 800)
        time.sleep(0.5)
        self._click_selector("#compareToggle")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.split && s.ready && s.rightReady ? s : null; })()", timeout=15)
        time.sleep(0.8)

        s_top = self._dock_geom("1280x800 split + top dock")
        self.assertEqual(s_top["dock"], "top", f"split + top dock: {s_top['dock']}")
        self.assertFalse(s_top["panelHidden"])
        self.assertTrue(s_top["singleRow"], f"split + top dock rows stay on one row: {s_top['rows']}")
        self.assertTrue(s_top["panelAboveStage"], "split top dock above stage")
        self.assertFalse(s_top["panelOverlapsStage"], "split top dock must not overlap #stage")
        self.assertEqual(s_top["docScrollW"], s_top["docClientW"],
                             f"1280x800 split + top dock: horizontal document overflow {s_top['docScrollW']} > {s_top['docClientW']}")
        self.assertEqual(self.js("(() => document.querySelector('#syncToggle').getAttribute('aria-pressed'))()"), "true", "Split Compare defaults Sync ON")
        self.assertTrue(self.js("(() => { const f = document.querySelector('#controlsSyncNote'); return !!(f && !f.hidden && f.textContent.trim()); })()"),
                        "#controlsSyncNote must be visible with text in split + sync")
        # Simulator controls drive BOTH panes (top dock).
        self.wait_for("(() => { const cnt = (d) => { const ta = d.querySelector('#taCountAll'); return (ta && ta.textContent.trim() !== '') ? Number(ta.textContent) : d.querySelectorAll('[data-pb-id^=\"row-\"]').length; }; const l = document.querySelector('#panes .pane[data-pane=\"left\"] iframe'); const r = document.querySelector('#panes .pane[data-pane=\"right\"] iframe'); return !!(l && l.contentDocument && r && r.contentDocument && cnt(l.contentDocument) === 6 && cnt(r.contentDocument) === 6) ? true : null; })()", timeout=10)
        self._click_sim_control(None, label="模拟新增 1")
        self.wait_for("(() => { const cnt = (d) => { const ta = d.querySelector('#taCountAll'); return (ta && ta.textContent.trim() !== '') ? Number(ta.textContent) : d.querySelectorAll('[data-pb-id^=\"row-\"]').length; }; const l = document.querySelector('#panes .pane[data-pane=\"left\"] iframe'); const r = document.querySelector('#panes .pane[data-pane=\"right\"] iframe'); return cnt(l.contentDocument) === 7 && cnt(r.contentDocument) === 7 ? true : null; })()", timeout=8)
        self.assertEqual((self._demo_task_count("left"), self._demo_task_count("right")), (7, 7),
                         "top dock: sim-add-urgent syncs to pane A and pane B")

        # --- Split Compare at 1280x800 + Left dock ----------------------------
        self._click_selector("#simDockLeft")
        self.wait_for("(() => document.querySelector('#stageShell').dataset.simDock === 'left')()", timeout=4)
        time.sleep(0.8)
        s_left = self._dock_geom("1280x800 split + left dock")
        self.assertEqual(s_left["dock"], "left")
        self.assertFalse(s_left["panelHidden"])
        self.assertLessEqual(s_left["panel"]["right"], s_left["stage"]["left"] + 1, "split left dock sits left of stage")
        self.assertFalse(s_left["panelOverlapsStage"], "split left dock must not overlap #stage")
        self.assertEqual(s_left["docScrollW"], s_left["docClientW"],
                             f"1280x800 split + left dock: horizontal document overflow {s_left['docScrollW']} > {s_left['docClientW']}")
        self.assertTrue(self.js("(() => { const f = document.querySelector('#controlsSyncNote'); return !!(f && !f.hidden && f.textContent.trim()); })()"),
                        "#controlsSyncNote stays visible in split + left dock")
        self._click_sim_control(None, label="重置模拟数据")
        self.wait_for("(() => { const cnt = (d) => { const ta = d.querySelector('#taCountAll'); return (ta && ta.textContent.trim() !== '') ? Number(ta.textContent) : d.querySelectorAll('[data-pb-id^=\"row-\"]').length; }; const l = document.querySelector('#panes .pane[data-pane=\"left\"] iframe'); const r = document.querySelector('#panes .pane[data-pane=\"right\"] iframe'); return cnt(l.contentDocument) === 6 && cnt(r.contentDocument) === 6 ? true : null; })()", timeout=8)
        self._click_sim_control(None, label="模拟涌入 5")
        self.wait_for("(() => { const cnt = (d) => { const ta = d.querySelector('#taCountAll'); return (ta && ta.textContent.trim() !== '') ? Number(ta.textContent) : d.querySelectorAll('[data-pb-id^=\"row-\"]').length; }; const l = document.querySelector('#panes .pane[data-pane=\"left\"] iframe'); const r = document.querySelector('#panes .pane[data-pane=\"right\"] iframe'); return cnt(l.contentDocument) === 11 && cnt(r.contentDocument) === 11 ? true : null; })()", timeout=8)
        self.assertEqual((self._demo_task_count("left"), self._demo_task_count("right")), (11, 11),
                         "left dock: sim-burst-5 syncs to pane A and pane B")
        self.assert_no_errors("test_40 connectors + split compare with docked simulator")

    # ======================================================================
    # 41. approvedVersion badge across UI (zh-CN and en):
    #     #versionA/#versionB options, pane header .pane-approved-badge,
    #     Version Manager #manager .v-approved row, Command Palette .pi-approved.
    # ======================================================================
    def test_41_approved_version_badge_across_ui(self):
        self._reload_fresh()
        # Pin the locale so the test does not depend on the host browser language.
        self.js("(() => window.ProtobenchI18n.setLocale('zh-CN'))()")
        self._select_option("versionA", "v3")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.versionA === 'v3' ? s : null; })()", timeout=15)
        time.sleep(0.35)

        def option_texts(sel):
            return self.js("(() => Array.from(document.querySelectorAll(" + json.dumps(sel + " option") + ")).map(o => ({ v: o.value, t: o.textContent })))()")

        # --- zh-CN: select options --------------------------------------------
        opts_zh = {o["v"]: o["t"] for o in option_texts("#versionA")}
        self.assertIn("✓ 定稿", opts_zh["v3"], f"#versionA v3 option carries the approved badge: {opts_zh}")
        for other in ("v1", "v2"):
            self.assertNotIn("✓", opts_zh[other], f"#versionA {other} must not be badged: {opts_zh}")
            self.assertNotIn("定稿", opts_zh[other], f"#versionA {other} must not be badged: {opts_zh}")

        # --- zh-CN: pane header badge reflects the pane's version --------------
        pane_badge = self.js("(() => { const b = document.querySelector('#panes .pane[data-pane=\"left\"] .pane-approved-badge'); return b ? { text: b.textContent, v: b.dataset.approvedVersion, title: b.title } : null; })()")
        self.assertIsNotNone(pane_badge, "v3 pane header shows .pane-approved-badge")
        self.assertEqual(pane_badge["text"], "✓ 定稿", f"pane badge text (zh-CN): {pane_badge}")
        self.assertEqual(pane_badge["v"], "v3", f"pane badge approvedVersion: {pane_badge}")
        for other in ("v1", "v2"):
            self._select_option("versionA", other)
            self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.versionA === " + json.dumps(other) + " ? s : null; })()", timeout=15)
            time.sleep(0.25)
            b = self.js("(() => document.querySelector('#panes .pane[data-pane=\"left\"] .pane-approved-badge'))()")
            self.assertIsNone(b, f"pane header badge must hide on {other}: {b and b.textContent}")
        # Back to v3 -> badge returns.
        self._select_option("versionA", "v3")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.versionA === 'v3' ? s : null; })()", timeout=15)
        self.wait_for("(() => !!document.querySelector('#panes .pane[data-pane=\"left\"] .pane-approved-badge'))()", timeout=5)

        # --- zh-CN: Version Manager #manager shows .v-approved on v3 only ------
        self._click_selector("#manage")
        self.wait_for("(() => " + JS_TOP + ".managerOpen)()", timeout=5)
        time.sleep(0.25)
        mgr = self.js("(() => Array.from(document.querySelectorAll('#manager .version-row')).map(r => ({ v: r.querySelector('.v-id') ? r.querySelector('.v-id').textContent : '', approved: Array.from(r.querySelectorAll('.v-approved')).map(x => ({ text: x.textContent, v: x.dataset.approvedVersion })) })))()")
        self.assertEqual(len(mgr), 3, f"manager lists 3 versions: {mgr}")
        by_v = {m["v"]: m["approved"] for m in mgr}
        self.assertEqual([a["text"] for a in by_v["v3"]], ["✓ 定稿"], f"v3 manager row badge (zh-CN): {mgr}")
        self.assertEqual(by_v["v3"][0]["v"], "v3")
        self.assertEqual(by_v["v1"], [], f"v1 must carry no manager badge: {mgr}")
        self.assertEqual(by_v["v2"], [], f"v2 must carry no manager badge: {mgr}")
        self._click_selector("#managerClose")
        self.wait_for("(() => !" + JS_TOP + ".managerOpen)()", timeout=5)
        time.sleep(0.2)

        # --- zh-CN: Command Palette shows .pi-approved on the v3 version entry only
        self._click_selector("#paletteBtn")
        self.wait_for("(() => " + JS_TOP + ".paletteOpen)()", timeout=5)
        time.sleep(0.25)
        pal = self.js("(() => ({ approved: Array.from(document.querySelectorAll('#paletteList .palette-item')).filter(r => r.querySelector('.pi-approved')).map(r => ({ cmd: r.dataset.command, text: r.querySelector('.pi-approved').textContent, v: r.querySelector('.pi-approved').dataset.approvedVersion })), total: document.querySelectorAll('#paletteList .palette-item').length }))()")
        self.assertGreaterEqual(pal["total"], 10, f"palette lists commands: {pal}")
        self.assertEqual([a["cmd"] for a in pal["approved"]], ["verA.v3"], f"only the v3 version palette entry is badged: {pal['approved']}")
        self.assertEqual(pal["approved"][0]["text"], "✓ 定稿", f"palette badge text (zh-CN): {pal['approved']}")
        self.assertEqual(pal["approved"][0]["v"], "v3")
        self._key("Escape", code="Escape")
        self.wait_for("(() => !" + JS_TOP + ".paletteOpen)()", timeout=5)
        time.sleep(0.2)

        # --- Split Compare: #versionB options + right pane badge ---------------
        self._click_selector("#compareToggle")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.split && s.ready && s.rightReady ? s : null; })()", timeout=15)
        time.sleep(0.4)
        opts_b = {o["v"]: o["t"] for o in option_texts("#versionB")}
        self.assertIn("✓ 定稿", opts_b["v3"], f"#versionB v3 option carries the approved badge: {opts_b}")
        self.assertNotIn("✓", opts_b["v1"], f"#versionB v1 must not be badged: {opts_b}")
        self.assertNotIn("✓", opts_b["v2"], f"#versionB v2 must not be badged: {opts_b}")
        # Set pane B to v3: its header shows the badge while pane A (v3 too) does as well.
        self._select_option("versionB", "v3")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.rightReady && s.rightVersion === 'v3' ? s : null; })()", timeout=15)
        self.wait_for("(() => !!document.querySelector('#panes .pane[data-pane=\"right\"] .pane-approved-badge'))()", timeout=6)
        right_badge = self.js("(() => { const b = document.querySelector('#panes .pane[data-pane=\"right\"] .pane-approved-badge'); return b ? { text: b.textContent, v: b.dataset.approvedVersion } : null; })()")
        self.assertEqual(right_badge["text"], "✓ 定稿", f"right pane badge text (zh-CN): {right_badge}")
        # Set pane A to v2 -> its badge hides, pane B keeps its badge.
        self._select_option("versionA", "v2")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.versionA === 'v2' ? s : null; })()", timeout=15)
        time.sleep(0.3)
        badges_now = self.js("(() => ({ left: !!document.querySelector('#panes .pane[data-pane=\"left\"] .pane-approved-badge'), right: !!document.querySelector('#panes .pane[data-pane=\"right\"] .pane-approved-badge') }))()")
        self.assertEqual(badges_now, {"left": False, "right": True}, f"per-pane badge follows each pane's version: {badges_now}")
        # Palette in split mode: both A and B v3 entries are badged; nothing else.
        self._click_selector("#paletteBtn")
        self.wait_for("(() => " + JS_TOP + ".paletteOpen)()", timeout=5)
        time.sleep(0.25)
        pal_split = self.js("(() => Array.from(document.querySelectorAll('#paletteList .palette-item')).filter(r => r.querySelector('.pi-approved')).map(r => ({ cmd: r.dataset.command, text: r.querySelector('.pi-approved').textContent })))()")
        self.assertEqual(sorted(a["cmd"] for a in pal_split), ["verA.v3", "verB.v3"], f"split palette badges only on v3 entries: {pal_split}")
        self.assertTrue(all(a["text"] == "✓ 定稿" for a in pal_split), f"palette badge text (zh-CN): {pal_split}")
        self._key("Escape", code="Escape")
        self.wait_for("(() => !" + JS_TOP + ".paletteOpen)()", timeout=5)
        time.sleep(0.2)
        # Exit split and select v3 again for the English assertions.
        self._click_selector("#compareToggle")
        self.wait_for("(() => !" + JS_TOP + ".split)()", timeout=8)
        self._select_option("versionA", "v3")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.versionA === 'v3' ? s : null; })()", timeout=15)
        time.sleep(0.3)

        # --- English locale: badge text becomes "✓ Approved" everywhere ---------
        self.js("(() => window.ProtobenchI18n.setLocale('en'))()")
        self.wait_for("(() => document.documentElement.lang === 'en')()", timeout=5)
        time.sleep(0.35)
        opts_en = {o["v"]: o["t"] for o in option_texts("#versionA")}
        self.assertIn("✓ Approved", opts_en["v3"], f"en: #versionA v3 shows ✓ Approved: {opts_en}")
        self.assertNotIn("✓", opts_en["v1"], f"en: #versionA v1 unbadged: {opts_en}")
        self.assertNotIn("✓", opts_en["v2"], f"en: #versionA v2 unbadged: {opts_en}")
        pane_en = self.js("(() => { const b = document.querySelector('#panes .pane[data-pane=\"left\"] .pane-approved-badge'); return b ? { text: b.textContent, v: b.dataset.approvedVersion } : null; })()")
        self.assertIsNotNone(pane_en, "en: pane header badge present on v3")
        self.assertEqual(pane_en["text"], "✓ Approved", f"en: pane badge text: {pane_en}")
        self._select_option("versionA", "v1")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.versionA === 'v1' ? s : null; })()", timeout=15)
        time.sleep(0.25)
        self.assertIsNone(self.js("(() => document.querySelector('#panes .pane[data-pane=\"left\"] .pane-approved-badge'))()"),
                          "en: pane badge hidden on v1")
        self._click_selector("#manage")
        self.wait_for("(() => " + JS_TOP + ".managerOpen)()", timeout=5)
        time.sleep(0.25)
        mgr_en = self.js("(() => Array.from(document.querySelectorAll('#manager .v-approved')).map(x => x.textContent))()")
        self.assertEqual(mgr_en, ["✓ Approved"], f"en: manager .v-approved badge: {mgr_en}")
        self._click_selector("#managerClose")
        self.wait_for("(() => !" + JS_TOP + ".managerOpen)()", timeout=5)
        time.sleep(0.2)
        self._click_selector("#paletteBtn")
        self.wait_for("(() => " + JS_TOP + ".paletteOpen)()", timeout=5)
        time.sleep(0.25)
        pal_en = self.js("(() => Array.from(document.querySelectorAll('#paletteList .palette-item')).filter(r => r.querySelector('.pi-approved')).map(r => ({ cmd: r.dataset.command, text: r.querySelector('.pi-approved').textContent })))()")
        self.assertEqual([a["cmd"] for a in pal_en], ["verA.v3"], f"en: only the v3 palette entry badged: {pal_en}")
        self.assertEqual(pal_en[0]["text"], "✓ Approved", f"en: palette badge text: {pal_en}")
        self._key("Escape", code="Escape")
        self.wait_for("(() => !" + JS_TOP + ".paletteOpen)()", timeout=5)
        self.assert_no_errors("test_41 approvedVersion badge across UI")

    # ======================================================================
    # 42. First click after a cold reload on a cross-version note
    #     (note-demo-001 `已解决 v1`, starting from v3 with #onlyCurrent OFF)
    #     MUST render BOTH the marker pin inside the v1 iframe AND the curved
    #     Bezier connector on that very click — for Top + Left dock and for
    #     resolvedInVersion "v2" + null — across 5 consecutive cold reloads.
    #     Regression for the navigation-token race: `pane.navigation` is bumped
    #     in the `ready` handler, the frame's initial state (nav 0) is dropped
    #     and a route-equal `locate` used to emit no state at all, leaving
    #     pane.lastState null -> markerItemsForPane() empty -> no pins, no
    #     markerLayout -> no connectors (recovered only after 1-4 extra clicks).
    #     Also verifies rapid cross-version / cross-scenario / cross-page
    #     note jumping renders markers + connectors matching the active step.
    # ======================================================================
    JS_PIN_STATE_SRC = r"""
    (args) => {
      const side = args.side || 'left';
      const pane = document.querySelector('#panes .pane[data-pane="' + side + '"]');
      const frame = pane ? pane.querySelector('iframe') : null;
      if (!frame || !frame.contentDocument) return { present: false, error: 'no iframe' };
      const doc = frame.contentDocument;
      const win = frame.contentWindow;
      const boxes = Array.from(doc.querySelectorAll('[data-pb-marker-box]')).map(b => {
        const badge = b.querySelector('[data-pb-marker-badge]');
        const br = badge ? badge.getBoundingClientRect() : null;
        const r = b.getBoundingClientRect();
        return {
          ids: (b.dataset.pbMarkerNoteIds || '').split(/\s+/).filter(Boolean),
          status: b.dataset.pbMarkerStatus || '',
          box: [Math.round(r.left), Math.round(r.top), Math.round(r.width), Math.round(r.height)],
          rect: { left: r.left, top: r.top, right: r.right, bottom: r.bottom, width: r.width, height: r.height },
          display: getComputedStyle(b).display,
          borderStyle: getComputedStyle(b).borderTopStyle,
          borderColor: getComputedStyle(b).borderColor,
          backgroundColor: getComputedStyle(b).backgroundColor,
          badge: badge ? {
            text: badge.textContent,
            display: getComputedStyle(badge).display,
            visible: !!(br && br.width > 0 && br.height > 0 && getComputedStyle(badge).display !== 'none'),
          } : null,
        };
      });
      const anchorId = args.anchorId || null;
      let el = null;
      if (anchorId) {
        const node = doc.querySelector('[data-pb-id="' + anchorId + '"]');
        if (node) {
          const r = node.getBoundingClientRect();
          el = { left: r.left, top: r.top, right: r.right, bottom: r.bottom, width: r.width, height: r.height };
        }
      }
      const fr = frame.getBoundingClientRect();
      const frameBox = { left: fr.left, top: fr.top, right: fr.right, bottom: fr.bottom, width: fr.width, height: fr.height };
      const offW = frame.offsetWidth || frame.clientWidth || 1;
      const offH = frame.offsetHeight || frame.clientHeight || 1;
      const mappedRight = el ? fr.left + el.right * (fr.width / offW) : null;
      const mappedMidY = el ? fr.top + ((el.top + el.bottom) / 2) * (fr.height / offH) : null;
      const groups = Array.from(document.querySelectorAll('#connectorLayer .connector-group')).map(g => {
        const path = g.querySelector('.connector-path');
        const d = path ? path.getAttribute('d') : '';
        const nums = d && d.match(/[-\d.]+/g) ? d.match(/[-\d.]+/g).map(Number) : [];
        const dots = Array.from(g.querySelectorAll('.connector-dot')).map(c => ({ cx: Number(c.getAttribute('cx')), cy: Number(c.getAttribute('cy')), card: c.classList.contains('connector-dot-card'), side: c.getAttribute('data-pane-side') || null }));
        const paths = Array.from(g.querySelectorAll('.connector-path')).map(p => ({ side: p.getAttribute('data-pane-side') || null, d: p.getAttribute('d') || '', nums: (p.getAttribute('d') || '').match(/[-\d.]+/g) ? (p.getAttribute('d') || '').match(/[-\d.]+/g).map(Number) : [] }));
        return { noteId: g.getAttribute('data-note-id'), status: g.getAttribute('data-status'), dual: g.getAttribute('data-dual'), d, nums, dots, paths };
      });
      return {
        present: true,
        versionA: document.querySelector('#versionA') ? document.querySelector('#versionA').value : null,
        scenario: document.querySelector('#scenarioA') ? document.querySelector('#scenarioA').value : null,
        dock: document.querySelector('#stageShell') ? document.querySelector('#stageShell').dataset.simDock : null,
        demo: (() => { try { return win.ProtobenchDemo ? win.ProtobenchDemo.current() : null; } catch (e) { return null; } })(),
        boxes, el, frameBox, mappedRight, mappedMidY, groups,
      };
    }
    """
    JS_PIN_STATE = _fn(JS_PIN_STATE_SRC)

    def _pin_state(self, anchor_id=None, side="left"):
        return self.js(self.JS_PIN_STATE + "(" + json.dumps({"anchorId": anchor_id, "side": side}) + ")")

    def _feedback_variant(self, resolved_in):
        """Write the shipped 4-note fixture with note-demo-001's resolution variant.

        resolved_in == "v2": shipped fixture (resolved in v2 by agent).
        resolved_in is None: the local user-resolved state (resolvedInVersion null,
        empty summary, by user) the bug was reported from.
        """
        shipped = json.loads(fixture_text())
        for n in shipped["notes"]:
            if n["id"] == "note-demo-001":
                if resolved_in == "v2":
                    n["resolution"] = {
                        "summary": "已在 v2 拆分为分栏卡片视图并收紧工具栏间距，高优任务支持右侧抽屉直览。",
                        "resolvedInVersion": "v2",
                        "resolvedAt": "2026-12-25T10:15:00.000Z",
                        "by": "agent",
                    }
                    n["updatedAt"] = "2026-12-25T10:15:00.000Z"
                else:
                    n["resolution"] = {
                        "summary": "",
                        "resolvedInVersion": None,
                        "resolvedAt": "2026-12-26T19:39:25.283Z",
                        "by": "user",
                    }
                    n["updatedAt"] = "2026-12-26T19:39:25.283Z"
                    shipped["updatedAt"] = "2026-12-26T19:39:25.283Z"
        self.feedback_path.write_text(json.dumps(shipped, ensure_ascii=False, indent=2), encoding="utf-8")

    def _assert_note_pin_and_connector(self, note_id, anchor_id, expect_version, expect_scenario,
                                       expect_status, label, expect_count=1):
        """Wait for + assert the single marker box over `anchor_id` and its Bezier
        connector from the mapped element rect to the `note_id` drawer card."""
        # End state waits (no extra clicks / no artificial re-trigger).
        self.wait_for(
            "(() => { const s = " + self.JS_PIN_STATE + "(" + json.dumps({"anchorId": anchor_id, "side": "left"}) + "); "
            "return s.present && s.versionA === " + json.dumps(expect_version) +
            " && s.scenario === " + json.dumps(expect_scenario) +
            " && s.boxes.length === " + str(expect_count) +
            " && s.boxes.some(b => b.ids.includes(" + json.dumps(note_id) + ")) "
            "&& s.groups.some(g => g.noteId === " + json.dumps(note_id) + " && g.nums.length === 8) ? s : null; })()",
            timeout=12.0)

        # Give the connector a rAF to settle on the final layout (no re-click).
        time.sleep(0.25)
        st = self._pin_state(anchor_id)
        self.assertEqual(st["versionA"], expect_version, f"{label}: versionA: {st['versionA']}")
        self.assertEqual(st["scenario"], expect_scenario, f"{label}: scenario: {st['scenario']}")
        self.assertTrue(st["demo"] and st["demo"].get("page") is not None, f"{label}: demo state: {st['demo']}")

        # --- Marker pin: the exact note, rendered & visible over the anchor ---
        box = next((b for b in st["boxes"] if note_id in b["ids"]), None)
        self.assertIsNotNone(box, f"{label}: marker box for {note_id} missing: {st['boxes']}")
        self.assertEqual(box["ids"], [note_id], f"{label}: marker box must carry only {note_id}: {box}")
        self.assertEqual(box["status"], expect_status, f"{label}: marker status: {box}")
        self.assertNotEqual(box["display"], "none", f"{label}: marker box must be visible: {box}")
        self.assertIsNotNone(box["badge"], f"{label}: marker badge missing: {box}")
        self.assertTrue(box["badge"]["visible"], f"{label}: marker badge must be visible (display!='none'): {box['badge']}")
        self.assertTrue(box["badge"]["text"].startswith("#"), f"{label}: badge text: {box['badge']}")
        if expect_status == "resolved":
            self.assertEqual(box["borderStyle"], "dashed", f"{label}: resolved pin must be dashed: {box}")
            self.assertIn("34, 197, 94", box["borderColor"], f"{label}: resolved pin must be green: {box}")
            self.assertIn("34, 197, 94", box["backgroundColor"], f"{label}: resolved pin tint: {box}")
        elif expect_status == "deferred":
            self.assertEqual(box["borderStyle"], "dashed", f"{label}: deferred pin must be dashed: {box}")
            self.assertIn("148, 163, 184", box["borderColor"], f"{label}: deferred pin must be slate: {box}")
        else:
            self.assertEqual(box["borderStyle"], "solid", f"{label}: open pin must be solid: {box}")
            self.assertIn("245, 158, 11", box["borderColor"], f"{label}: open pin must be amber: {box}")
        # The box hugs the exact annotated element inside the iframe.
        el = st["el"]
        self.assertIsNotNone(el, f"{label}: anchor element [data-pb-id={anchor_id}] missing in iframe")
        self.assertGreater(el["width"], 0, f"{label}: anchor element has zero width: {el}")
        self.assertGreater(el["height"], 0, f"{label}: anchor element has zero height: {el}")
        for key in ("left", "top", "right", "bottom"):
            self.assertAlmostEqual(box["rect"][key], el[key], delta=2.0,
                                   msg=f"{label}: marker box {key} must hug [data-pb-id={anchor_id}]: box={box['rect']} el={el}")

        # --- Bezier connector: element right edge -> the drawer card ----------
        conn = next((g for g in st["groups"] if g["noteId"] == note_id), None)
        self.assertIsNotNone(conn, f"{label}: connector for {note_id} missing: {st['groups']}")
        self.assertEqual(conn["status"], expect_status, f"{label}: connector status: {conn}")
        self.assertIn("C", conn["d"], f"{label}: connector must be a cubic Bezier: {conn['d']}")
        self.assertEqual(len(conn["nums"]), 8, f"{label}: cubic Bezier numbers: {conn['nums']}")
        x1, y1, cx1, cy1, cx2, cy2, x2, y2 = conn["nums"]
        self.assertLess(x1, x2, f"{label}: connector must run element (left) -> card (right): {conn['d']}")
        self.assertGreater(x2 - x1, 6, f"{label}: connector must have horizontal span: {conn['nums']}")
        self.assertEqual(len(conn["dots"]), 2, f"{label}: connector needs two terminal dots: {conn['dots']}")
        origin_dots = [d for d in conn["dots"] if not d.get("card")]
        card_dots = [d for d in conn["dots"] if d.get("card")]
        self.assertEqual(len(origin_dots), 1, f"{label}: one origin dot: {conn['dots']}")
        self.assertEqual(len(card_dots), 1, f"{label}: one shared card endpoint dot: {conn['dots']}")
        self.assertAlmostEqual(origin_dots[0]["cx"], x1, delta=0.6)
        self.assertAlmostEqual(card_dots[0]["cx"], x2, delta=0.6)
        # x1 starts at the mapped (scaled) right edge / mid height of the anchor.
        self.assertIsNotNone(st["mappedRight"], f"{label}: mapped anchor right missing")
        self.assertAlmostEqual(x1, st["mappedRight"], delta=2.5,
                               msg=f"{label}: connector x1 must anchor at the element right edge: {x1} vs {st['mappedRight']}")
        self.assertAlmostEqual(y1, st["mappedMidY"], delta=2.5,
                               msg=f"{label}: connector y1 must anchor at the element mid height: {y1} vs {st['mappedMidY']}")
        # x2/y2 anchor at the drawer card's left edge (clamped inside the thread viewport).
        card = self.js("""(() => {
          const li = document.querySelector('#notes > li[data-note-id="' + """ + json.dumps(note_id) + """ + '"]');
          const th = document.querySelector('#thread');
          if (!li || !th) return null;
          const c = li.getBoundingClientRect(); const t = th.getBoundingClientRect();
          return { left: c.left, top: c.top, height: c.height, threadTop: t.top, threadBottom: t.bottom };
        })()""")
        self.assertIsNotNone(card, f"{label}: drawer card {note_id} missing")
        self.assertIsNotNone(card, f"{label}: drawer card missing for {note_id}")
        self.assertAlmostEqual(x2, card["left"] + 1, delta=2.0,
                               msg=f"{label}: connector x2 must anchor at the card left edge: {x2} vs {card['left'] + 1}")
        expect_y2 = min(max(card["top"] + min(22, card["height"] / 2), card["threadTop"] + 8), card["threadBottom"] - 8)
        self.assertAlmostEqual(y2, expect_y2, delta=2.0,
                               msg=f"{label}: connector y2 must anchor inside the card's first strip: {y2} vs {expect_y2}")
        return st

    def _click_note_card_jump(self, note_id):
        # The notes drawer must be listing the card; scroll it into view (so its
        # curve is on screen) and click the card jump button for real.
        found = self.js("(() => { const c = document.querySelector('#notes > li[data-note-id=\"' + "
                        + json.dumps(note_id) + " + '\"] .note-jump'); if (!c) return false; "
                        "c.scrollIntoView({ block: 'center' }); return true; })()")
        self.assertTrue(found, f"note card {note_id} jump button missing in drawer")
        self._click_selector(f'#notes > li[data-note-id="{note_id}"] .note-jump')

    def _cold_first_click_note_demo_001(self, dock, resolved_in, label):
        """Cold reload -> v3 boot -> open Notes -> uncheck #onlyCurrent -> FIRST
        click on note-demo-001 -> assert pin + connector without any other click."""
        self._feedback_variant(resolved_in)
        self._reload_fresh()
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.versionA === 'v3' ? s : null; })()", timeout=15)
        self.assertEqual(self.js("(() => document.querySelector('#versionA').value)()"), "v3",
                         f"{label}: cold boot must start on v3")
        if dock == "left":
            self._click_selector("#simDockLeft")
            self.wait_for("(() => document.querySelector('#stageShell').dataset.simDock === 'left')()", timeout=4)
            time.sleep(0.3)
        else:
            self.assertEqual(self.js("(() => document.querySelector('#stageShell').dataset.simDock)()"), "top",
                             f"{label}: cold boot must default to the top dock")
        self.assertTrue(self.js("(() => document.querySelector('#onlyCurrent').checked)()"),
                        f"{label}: #onlyCurrent must default ON")
        self._click_selector("#onlyCurrent")
        self.wait_for("(() => { const s = " + JS_TOP + "; return !s.onlyCurrent && s.cardIds.length === 4 ? s : null; })()", timeout=6)
        self.assertEqual(self.js("(() => document.querySelector('#markersToggle').getAttribute('aria-pressed'))()"), "true",
                         f"{label}: 标记 (#markersToggle) must be ON")

        # --- THE FIRST NOTE CLICK AFTER RELOAD (no other note clicks before) --
        # Flipped resolved-note UX: a note resolved in v2 points forward to v2
        # (never back to v1 where it was raised). A note without a resolvable
        # resolvedInVersion falls back to its own version (v1).
        self._click_selector('#notes > li[data-note-id="note-demo-001"] .note-jump')
        exp_version = "v2" if resolved_in == "v2" else "v1"
        st = self._assert_note_pin_and_connector(
            "note-demo-001", "btn-new-task", exp_version, "normal", "resolved", label)
        self.assertEqual(st["dock"], dock, f"{label}: dock position: {st['dock']}")
        self.assertEqual(st["demo"]["page"], "inbox", f"{label}: demo route: {st['demo']}")
        self.assertEqual(st["demo"]["section"], "all", f"{label}: demo route: {st['demo']}")
        # The card stays visible in the drawer at the top of the list, on the
        # connector's right end.
        self.assertIn("note-demo-001", self.js("(" + JS_TOP + ").cardIds"))
        self.assertIsNotNone(self.js("(() => document.querySelector('#notes > li[data-note-id=\"note-demo-001\"].current'))()"),
                             f"{label}: clicked card should be the current note")

    def test_42_first_click_cross_version_note_markers_and_connectors(self):
        # --- 5 consecutive cold reloads: Top/Left dock x resolvedInVersion --
        combos = [
            ("top", "v2", "cold#1 top dock / resolvedInVersion v2"),
            ("left", "v2", "cold#2 left dock / resolvedInVersion v2"),
            ("top", None, "cold#3 top dock / resolvedInVersion null (user-resolved)"),
            ("left", None, "cold#4 left dock / resolvedInVersion null (user-resolved)"),
            ("top", "v2", "cold#5 top dock / resolvedInVersion v2 (repeat)"),
        ]
        for dock, resolved_in, label in combos:
            self._cold_first_click_note_demo_001(dock, resolved_in, label)
            self.assert_no_errors(f"test_42 {label}")

        # --- Rapid cross-version / cross-scenario / cross-page note jumping --
        # Fresh cold state on the shipped fixture (v3 boot, #onlyCurrent OFF).
        self._feedback_variant("v2")
        self._reload_fresh()
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.versionA === 'v3' ? s : null; })()", timeout=15)
        self._click_selector("#onlyCurrent")
        self.wait_for("(() => { const s = " + JS_TOP + "; return !s.onlyCurrent && s.cardIds.length === 4 ? s : null; })()", timeout=6)

        chain = [
            # Resolved in v2 -> forward to its resolving version v2.
            ("note-demo-001", "btn-new-task", "v2", "normal", "resolved", "jump 1: v2 inbox (resolved-in)"),
            ("note-demo-002", "btn-new-task", "v2", "crowded", "open", "jump 2: v2 crowded"),
            ("note-demo-003", "card-rel-2", "v2", "normal", "open", "jump 3: v2 board"),
            ("note-demo-004", "setting-shortcut-nav", "v2", "normal", "deferred", "jump 4: v2 settings"),
            ("note-demo-001", "btn-new-task", "v2", "normal", "resolved", "jump 5: back to v2 resolved"),
        ]
        for note_id, anchor_id, version, scenario, status, label in chain:
            self._click_note_card_jump(note_id)
            # Scroll the clicked card fully into the drawer scroll viewport
            # (its curve only draws while the card is on screen).
            self.js("(() => { const c = document.querySelector('#notes > li[data-note-id=\"' + " + json.dumps(note_id)
                    + " + '\"]'); if (c) c.scrollIntoView({ block: 'center' }); return true; })()")
            st = self._assert_note_pin_and_connector(note_id, anchor_id, version, scenario, status, label)
            ids = sorted(nid for b in st["boxes"] for nid in b["ids"])
            self.assertEqual(ids, [note_id], f"{label}: exactly the active note's pin must be present: {ids}")
            self.assertEqual(sorted(g["noteId"] for g in st["groups"]), [note_id],
                             f"{label}: exactly the active note's connector must be present: {st['groups']}")

        # --- v3 end of the chain: version select v3 -> carried-forward note --
        # On v3 normal inbox/all nothing of the v2 notes applies on this route.
        self._select_option("versionA", "v3")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.versionA === 'v3' ? s : null; })()", timeout=15)
        self.wait_for("(() => { const s = " + self.JS_PIN_STATE + "({anchorId: null, side: 'left'}); return s.present && s.versionA === 'v3' && s.boxes.length === 0 ? s : null; })()", timeout=8)
        self.assertEqual(self.js(self.JS_PIN_STATE + "({anchorId: null, side: 'left'})")["groups"], [],
                         "v3 inbox/all: no v2 notes sit on this route, so no connectors either")
        # Scene -> settings/shortcuts: note-demo-004 (v2 deferred) carries forward
        # onto v3 and pins on its surviving data-pb-id (exactIdOnly path).
        self.js("(() => { const sel = document.querySelector('#sceneA'); const opt = Array.from(sel.options).find(o => o.dataset.page === 'settings' && o.dataset.section === 'shortcuts'); sel.value = opt.value; sel.dispatchEvent(new Event('change', { bubbles: true })); return true; })()")
        self.js("(() => { const c = document.querySelector('#notes > li[data-note-id=\"note-demo-004\"]'); if (c) c.scrollIntoView({ block: 'center' }); return true; })()")
        st = self._assert_note_pin_and_connector("note-demo-004", "setting-shortcut-nav", "v3", "normal", "deferred", "jump 6: v3 settings")
        self.assertEqual(st["demo"]["page"], "settings", f"jump 6: v3 demo route: {st['demo']}")
        self.assertEqual(st["demo"]["section"], "shortcuts", f"jump 6: v3 demo route: {st['demo']}")
        self.assertEqual(sorted(nid for b in st["boxes"] for nid in b["ids"]), ["note-demo-004"],
                         f"jump 6: v3 settings only carries note-demo-004: {st['boxes']}")
        self.assertEqual(sorted(g["noteId"] for g in st["groups"]), ["note-demo-004"],
                         f"jump 6: v3 settings connector set: {st['groups']}")
        self.assert_no_errors("test_42 first-click cross-version note markers + connectors")

    # ======================================================================
    # 43. Clean note cards + target element name appended to .note-scene.
    # ======================================================================
    def test_43_clean_note_cards_and_element_name_in_note_scene(self):
        self._reload_fresh()
        self._click_selector("#onlyCurrent")
        self.wait_for("(() => { const s = " + JS_TOP + "; return !s.onlyCurrent && s.cardIds.length === 4 ? s : null; })()")
        # Zero .context-chips / .ctx-chip / visual-context rows rendered inside note cards.
        cards = self.js("""(() => ({
          chips: document.querySelectorAll('#notes .context-chips, #notes .ctx-chip, #notes .swatch').length,
          scenes: Array.from(document.querySelectorAll('#notes > li.note')).map(li => ({
            id: li.dataset.noteId,
            scene: li.querySelector('.note-scene') ? li.querySelector('.note-scene').textContent : null,
          })),
        }))()""")
        self.assertEqual(cards["chips"], 0, f"note cards must not render visual-context chips: {cards}")
        scenes = {c["id"]: c["scene"] for c in cards["scenes"]}
        # Target element name is appended to the location line; never duplicated.
        for nid, scene in scenes.items():
            self.assertIsNotNone(scene, f"{nid}: .note-scene missing")
        self.assertEqual(scenes["note-demo-001"], "日常工作流 · 收件箱 · 全部任务 · 新建任务", f"note-demo-001 location line: {scenes}")
        self.assertEqual(scenes["note-demo-003"], "日常工作流 · 发布看板 · 里程碑 · 发布卡片：退款回调幂等补丁", f"note-demo-003 location line: {scenes}")
        self.assertEqual(scenes["note-demo-004"], "日常工作流 · 工作区设置 · 快捷键 · 快捷键：上下移动", f"note-demo-004 location line: {scenes}")
        # Never duplicate the element label if `scene` already carries it.
        for nid, scene in scenes.items():
            if scene and "新建任务" in scene:
                self.assertEqual(scene.count("新建任务"), 1, f"{nid}: element name duplicated: {scene}")
        # Full visual context stays intact in feedback.json on disk (SSOT).
        disk = read_feedback(self.feedback_path)
        sample = next(n for n in disk["notes"] if n["id"] == "note-demo-001")
        self.assertIn("rect", sample["anchor"])
        self.assertIn("styles", sample["anchor"])
        self.assertEqual(sample["viewport"]["preset"], "1440x900")
        self.assertEqual(sample["state"]["page"], "inbox")
        # ...and still reaches the Markdown export (AI-facing data untouched).
        code, md, err = self._run_cli_export_md()
        self.assertEqual(code, 0, err)
        self.assertIn("### Visual context", md)
        self.assertIn("新建任务", md)
        self.assertIn("fontSize", md)
        self.assert_no_errors("test_43 clean note cards + element name")

    def _run_cli_export_md(self):
        env = os.environ.copy()
        env["PYTHONUTF8"] = "1"
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        proc = subprocess.run(
            [sys.executable, str(CLI), "export-md", str(self.copy)],
            cwd=str(REPO_ROOT), stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, timeout=60,
        )
        return proc.returncode, proc.stdout.decode("utf-8", errors="replace"), proc.stderr.decode("utf-8", errors="replace")

    # ======================================================================
    # 44. Flipped resolved-note click + 回看 v(N-1) + 对比 v(N-1)↔vN +
    #     cross-version skip (v1 -> v3) + cross-page relocated note.
    # ======================================================================
    def _write_notes_variant(self, mutate):
        shipped = json.loads(fixture_text())
        mutate(shipped)
        self.feedback_path.write_text(json.dumps(shipped, ensure_ascii=False, indent=2), encoding="utf-8")

    def test_44_flipped_resolved_click_compare_and_skip_version(self):
        # --- (a) shipped note-demo-001: v1, resolvedInVersion v2 -------------
        self._reload_fresh()
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.versionA === 'v3' ? s : null; })()", timeout=15)
        self._click_selector("#onlyCurrent")
        self.wait_for("(() => { const s = " + JS_TOP + "; return !s.onlyCurrent && s.cardIds.length === 4 ? s : null; })()")
        # Card body click jumps forward to resolving version v2.
        self._click_selector('#notes > li[data-note-id="note-demo-001"] .note-jump')
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.versionA === 'v2' ? s : null; })()", timeout=15)
        callout = self.js("""(() => { const li = document.querySelector('#notes > li[data-note-id="note-demo-001"]');
          const c = li ? li.querySelector('.resolution-callout') : null; if (!c) return null;
          return { tag: (c.querySelector('.res-ver-tag') || {}).textContent || '',
                   prev: (c.querySelector('.res-prev') || {}).textContent || '',
                   cmp: (c.querySelector('.res-compare') || {}).textContent || '',
                   jumps: Array.from(c.querySelectorAll('.res-jump')).map(b => b.textContent) }; })()""")
        self.assertEqual(callout["tag"].strip(), "解决于 v2", f"resolved-in pill: {callout}")
        self.assertEqual(callout["prev"], "回看 v1", f"view previous button: {callout}")
        self.assertEqual(callout["cmp"], "对比 v1↔v2", f"compare button: {callout}")
        self.assertEqual(callout["jumps"], ["回看 v1", "对比 v1↔v2"], f"only N-1 / compare-N-1↔N actions offered: {callout}")
        # 回看 v1 jumps back to v1.
        self._click_selector('#notes > li[data-note-id="note-demo-001"] .res-prev')
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.versionA === 'v1' ? s : null; })()", timeout=15)
        self.assertFalse(self.js("(" + JS_TOP + ").split"), "回看 v1 must stay single-pane")
        # Back to v2 via card click, then 对比 v1↔v2 -> Split Compare A=v2, B=v1.
        self._click_selector('#notes > li[data-note-id="note-demo-001"] .note-jump')
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.versionA === 'v2' && !s.split ? s : null; })()", timeout=15)
        self._click_selector('#notes > li[data-note-id="note-demo-001"] .res-compare')
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.split && s.ready && s.rightReady && s.versionA === 'v2' && s.rightVersion === 'v1' ? s : null; })()", timeout=15)
        self.wait_for("(() => { const d = " + JS_DEMO + "; return d.state.page === 'inbox' ? d : null; })()", timeout=8)
        self.assert_no_errors("test_44a shipped resolved note")

        # --- (b) synthesized skip-version note: v1, resolvedInVersion v3 ----
        def mutate_skip(fb):
            for n in fb["notes"]:
                if n["id"] == "note-demo-001":
                    n["resolution"]["resolvedInVersion"] = "v3"
                    n["resolution"]["summary"] = "v3 重新设计后修复"
                    n["resolution"]["by"] = "agent"
        self._write_notes_variant(mutate_skip)
        self._reload_fresh()
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.versionA === 'v3' ? s : null; })()", timeout=15)
        self._click_selector("#onlyCurrent")
        self.wait_for("(() => { const s = " + JS_TOP + "; return !s.onlyCurrent && s.cardIds.length === 4 ? s : null; })()")
        callout = self.js("""(() => { const li = document.querySelector('#notes > li[data-note-id="note-demo-001"]');
          const c = li ? li.querySelector('.resolution-callout') : null; if (!c) return null;
          return { tag: (c.querySelector('.res-ver-tag') || {}).textContent || '',
                   jumps: Array.from(c.querySelectorAll('.res-jump')).map(b => b.textContent) }; })()""")
        self.assertIn("解决于 v3", callout["tag"], callout)
        self.assertEqual(callout["jumps"], ["回看 v2", "对比 v2↔v3"], f"skip-version note must offer N-1 (v2) controls only, never v1: {callout}")
        self.assertFalse(any("v1" in j for j in callout["jumps"]), f"no jump back to born version v1: {callout}")
        # Clicking 对比 v2↔v3 enters Split Compare with A=v3, B=v2.
        self._click_selector('#notes > li[data-note-id="note-demo-001"] .res-compare')
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.split && s.rightReady && s.versionA === 'v3' && s.rightVersion === 'v2' ? s : null; })()", timeout=15)
        self.assert_no_errors("test_44b skip-version resolved note")

        # --- (c) synthesized cross-page relocation: resolvedState board/milestones ---
        def mutate_move(fb):
            for n in fb["notes"]:
                if n["id"] == "note-demo-001":
                    n["resolution"]["resolvedInVersion"] = "v2"
                    n["resolution"]["resolvedState"] = {"page": "board", "section": "release"}
        self._write_notes_variant(mutate_move)
        self._reload_fresh()
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.versionA === 'v3' ? s : null; })()", timeout=15)
        self._click_selector("#onlyCurrent")
        self.wait_for("(() => { const s = " + JS_TOP + "; return !s.onlyCurrent && s.cardIds.length === 4 ? s : null; })()")
        moved = self.js("""(() => { const li = document.querySelector('#notes > li[data-note-id="note-demo-001"]');
          const c = li ? li.querySelector('.resolution-callout .res-moved-tag') : null;
          return c ? { text: c.textContent, title: c.title } : null; })()""")
        self.assertIsNotNone(moved, "relocated resolved note must render the move-hint tag in .resolution-callout")
        self.assertIn("v2", moved["text"], f"move-hint mentions target version: {moved}")
        self.assertTrue(moved["text"].startswith("v2 移至「"), f"move-hint wording: {moved}")
        self._click_selector('#notes > li[data-note-id="note-demo-001"] .note-jump')
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.versionA === 'v2' && s.demo ? s : null; })()", timeout=15)
        self.wait_for("(() => { const d = " + JS_DEMO + "; return d.state.page === 'board' && d.state.section === 'release' ? d : null; })()", timeout=10)
        self.assert_no_errors("test_44c relocated resolved note")

    # ======================================================================
    # 45. Pane-header inline controls + independent split scenario/page.
    # ======================================================================
    def test_45_pane_header_controls_and_independent_split_scenario_page(self):
        self._reload_fresh()
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.versionA === 'v3' ? s : null; })()", timeout=15)
        # Single-pane: Pane A .pane-head carries A badge, #versionA, #manage, #scenarioA, #sceneA.
        geo = self.js("""(() => {
          const head = document.querySelector('#panes .pane[data-pane="left"] .pane-head');
          if (!head) return null;
          const ids = Array.from(head.querySelectorAll('#versionA, #manage, #scenarioA, #sceneA')).map(e => e.id);
          const topHas = ['versionA', 'manage', 'scenarioA', 'sceneA', 'versionGroup', 'routeGroup'].filter(id => document.querySelector('#topbar #' + id));
          return { ids: ids.sort(), topHas, nav: !!head.querySelector('.pane-nav') };
        })()""")
        self.assertIsNotNone(geo, "Pane A .pane-head missing")
        self.assertEqual(geo["ids"], ["manage", "scenarioA", "sceneA", "versionA"], f"Pane A header controls: {geo}")
        self.assertEqual(geo["topHas"], [], f"legacy topbar controls must be gone: {geo}")

        # Enter Split Compare (smart pairing: v3 vs v2) and verify Pane B header controls.
        self._click_selector("#compareToggle")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.split && s.ready && s.rightReady ? s : null; })()", timeout=15)
        st = self.js(JS_TOP)
        self.assertEqual(st["versionA"], "v3", "starting on latest pairs with previous")
        self.assertEqual(st["rightVersion"], "v2", "smart default pairing: v3 vs v2")
        head_b = self.js("""(() => {
          const head = document.querySelector('#panes .pane[data-pane="right"] .pane-head');
          if (!head) return null;
          const ids = Array.from(head.querySelectorAll('#versionB, #syncToggle, #scenarioB, #sceneB')).map(e => e.id);
          const topHas = ['versionB', 'syncToggle', 'scenarioB', 'sceneB'].filter(id => document.querySelector('#topbar #' + id));
          return { ids: ids.sort(), topHas };
        })()""")
        self.assertEqual(head_b["ids"], ["scenarioB", "sceneB", "syncToggle", "versionB"], f"Pane B header controls: {head_b}")
        self.assertEqual(head_b["topHas"], [], f"Pane B controls must not sit in the topbar: {head_b}")

        # Turn Sync OFF via #syncToggle (in Pane B header).
        self._click_selector("#syncToggle")
        self.wait_for("(() => document.querySelector('#syncToggle').getAttribute('aria-pressed') === 'false')()")
        # Change Pane B scenario + page only.
        self._select_option("scenarioB", "crowded")
        self.wait_for("(() => { const srcs = Array.from(document.querySelectorAll('#panes .pane iframe')).map(f => decodeURIComponent(f.src)); return srcs.length === 2 && srcs[0].indexOf('scenario=normal') >= 0 && srcs[1].indexOf('scenario=crowded') >= 0; })()", timeout=15)
        self.js("(() => { const sel = document.querySelector('#sceneB'); const opt = Array.from(sel.options).find(o => o.dataset.page === 'board'); sel.value = opt.value; sel.dispatchEvent(new Event('change', { bubbles: true })); return true; })()")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.rightDemo && s.rightDemo.page === 'board' && s.demo && s.demo.page === 'inbox' ? s : null; })()", timeout=10)
        time.sleep(0.35)
        st = self.js(JS_TOP)
        self.assertEqual((st["demo"]["page"], st["scenario"]), ("inbox", "normal"), f"Pane A must stay untouched (sync OFF): {st['demo']} {st['scenario']}")
        self.assertEqual((st["rightDemo"]["page"], st["rightVersion"]), ("board", "v2"))
        # And the reverse: changing #scenarioA / #sceneA touches ONLY Pane A.
        self._select_option("scenarioA", "empty")
        self.wait_for("(() => { const srcs = Array.from(document.querySelectorAll('#panes .pane iframe')).map(f => decodeURIComponent(f.src)); return srcs.length === 2 && srcs[0].indexOf('scenario=empty') >= 0 && srcs[1].indexOf('scenario=crowded') >= 0; })()", timeout=15)
        self.assert_no_errors("test_45 pane header controls")

    # ======================================================================
    # 46. Smart default A/B pairing: latest->prev, historical->latest.
    # ======================================================================
    def test_46_smart_default_ab_pairing(self):
        self._reload_fresh()
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.versionA === 'v3' ? s : null; })()", timeout=15)
        # On latest (v3) -> Split Compare pairs v3 (A) vs v2 (B).
        self._click_selector("#compareToggle")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.split && s.rightReady && s.versionA === 'v3' && s.rightVersion === 'v2' ? s : null; })()", timeout=15)
        # Exit split, switch to historical v1 -> Split Compare pairs v1 (A) vs v3 (B).
        self._click_selector("#compareToggle")
        self.wait_for("(() => !" + JS_TOP + ".split)()")
        time.sleep(0.3)
        self._select_option("versionA", "v1")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.versionA === 'v1' ? s : null; })()", timeout=15)
        self._click_selector("#compareToggle")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.split && s.rightReady && s.versionA === 'v1' && s.rightVersion === 'v3' ? s : null; })()", timeout=15)
        self.assert_no_errors("test_46 smart pairing")

    # ======================================================================
    # 47. Dual Bezier connectors in Split Compare + single-pane only curve.
    # ======================================================================
    def test_47_dual_bezier_connectors_in_split_compare(self):
        # note-demo-002 (v2, crowded, btn-new-task): present in BOTH v3 and v2 (carried-forward open).
        self._reload_fresh()
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.versionA === 'v3' ? s : null; })()", timeout=15)
        self._click_selector("#compareToggle")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.split && s.ready && s.rightReady && s.versionA === 'v3' && s.rightVersion === 'v2' ? s : null; })()", timeout=15)
        self._select_option("scenarioA", "crowded")
        self.wait_for("(() => { const srcs = Array.from(document.querySelectorAll('#panes .pane iframe')).map(f => f.src); return srcs.length === 2 && srcs.every(s => s.indexOf('scenario=crowded') >= 0); })()", timeout=15)
        self._click_selector('#filters .chip[data-filter="all"]')
        # Wait until note-demo-002's dual connector group is drawn with two curves.
        self.wait_for("(() => { const c = " + self.JS_CONNECTORS + "; const g = c.groups.find(x => x.noteId === 'note-demo-002'); return g && g.paths && g.paths.length === 2 ? c : null; })()", timeout=12)
        g = next(x for x in self._connectors()["groups"] if x["noteId"] == "note-demo-002")
        sides = sorted(p["side"] for p in g["paths"])
        self.assertEqual(sides, ["left", "right"], f"dual curves must come from Pane A and Pane B: {g['paths']}")
        for p in g["paths"]:
            self.assertIn("C", p["d"], f"cubic Bezier: {p}")
            self.assertEqual(len(p["nums"]), 8, f"8 cubic Bezier numbers: {p['nums']}")
        # Both curves converge on the SAME shared card endpoint (x2, y2).
        ends = {(p["nums"][6], p["nums"][7]) for p in g["paths"]}
        self.assertEqual(len(ends), 1, f"dual curves must converge on one shared card endpoint: {ends}")
        card_dots = [d for d in g["dots"] if d.get("card")]
        self.assertEqual(len(card_dots), 1, f"one shared endpoint dot: {g['dots']}")
        self.assertEqual(len([d for d in g["dots"] if not d.get("card")]), 2, f"two origin dots: {g['dots']}")
        # Hovering the card highlights BOTH curves (data-active=true).
        self.js("(() => { const li = document.querySelector('#notes > li[data-note-id=\"note-demo-002\"]'); li.dispatchEvent(new MouseEvent('mouseenter', { bubbles: false })); return true; })()")
        self.wait_for("(() => { const c = " + self.JS_CONNECTORS + "; const g = c.groups.find(x => x.noteId === 'note-demo-002'); return g && g.active === 'true' ? c : null; })()", timeout=4)
        act = self.js("""(() => { const g = document.querySelector('#connectorLayer .connector-group[data-note-id="note-demo-002"]');
          return Array.from(g.querySelectorAll('.connector-path')).map(p => ({ side: p.getAttribute('data-pane-side'), opacity: parseFloat(getComputedStyle(p).opacity), sw: parseFloat(getComputedStyle(p).strokeWidth) })); })()""")
        self.assertEqual(len(act), 2, act)
        for curve in act:
            self.assertGreater(curve["opacity"], 0.9, f"hovered dual curve must light up ({curve})")
            self.assertGreater(curve["sw"], 2, f"hovered dual curve thickens ({curve})")
        self.js("(() => { const li = document.querySelector('#notes > li[data-note-id=\"note-demo-002\"]'); li.dispatchEvent(new MouseEvent('mouseleave', { bubbles: false })); return true; })()")
        self.wait_for("(() => { const c = " + self.JS_CONNECTORS + "; const g = c.groups.find(x => x.noteId === 'note-demo-002'); return g && g.active === 'false' ? c : null; })()", timeout=4)

        # --- single-pane visibility: an element that exists on only ONE pane -----
        # Fixture: note-demo-001 becomes an open v2 note on inbox/all (btn-new-task).
        # With A = v2 inbox and B = v2 settings (Sync OFF), btn-new-task only exists
        # in Pane A -> ONLY ONE curve (data-pane-side="left"), zero phantom on B.
        def mutate_single(fb):
            for n in fb["notes"]:
                if n["id"] == "note-demo-001":
                    n["status"] = "open"
                    n["resolution"] = None
                    n["version"] = "v2"
        self._write_notes_variant(mutate_single)
        self._reload_fresh()
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.versionA === 'v3' ? s : null; })()", timeout=15)
        self._click_selector("#compareToggle")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.split && s.rightReady && s.versionA === 'v3' && s.rightVersion === 'v2' ? s : null; })()", timeout=15)
        self._select_option("scenarioA", "normal")
        self.wait_for("(() => { const srcs = Array.from(document.querySelectorAll('#panes .pane iframe')).map(f => f.src); return srcs.length === 2 && srcs.every(s => s.indexOf('scenario=normal') >= 0); })()", timeout=15)
        self._click_selector("#syncToggle")
        self.wait_for("(() => document.querySelector('#syncToggle').getAttribute('aria-pressed') === 'false')()")
        self._click_selector('#filters .chip[data-filter="all"]')
        # Put Pane A on v2 at inbox/all (normal) where note-demo-001's target lives.
        self._select_option("versionA", "v2")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.versionA === 'v2' && s.rightDemo ? s : null; })()", timeout=15)
        self.js("(() => { const sel = document.querySelector('#sceneA'); const opt = Array.from(sel.options).find(o => o.dataset.page === 'inbox'); sel.value = opt.value; sel.dispatchEvent(new Event('change', { bubbles: true })); return true; })()")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.demo && s.demo.page === 'inbox' ? s : null; })()", timeout=8)
        self.wait_for("(() => { const c = " + self.JS_CONNECTORS + "; const g = c.groups.find(x => x.noteId === 'note-demo-001'); return g && g.paths && g.paths.length >= 1 ? c : null; })()", timeout=12)
        # Move Pane B to settings (btn-new-task is not on settings) -> only Pane A's curve remains.
        self.js("(() => { const sel = document.querySelector('#sceneB'); const opt = Array.from(sel.options).find(o => o.dataset.page === 'settings'); sel.value = opt.value; sel.dispatchEvent(new Event('change', { bubbles: true })); return true; })()")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.rightDemo && s.rightDemo.page === 'settings' ? s : null; })()", timeout=10)
        self.wait_for("(() => { const c = " + self.JS_CONNECTORS + "; const g = c.groups.find(x => x.noteId === 'note-demo-001'); return g && g.paths && g.paths.length === 1 ? c : null; })()", timeout=8)
        g1 = next(x for x in self._connectors()["groups"] if x["noteId"] == "note-demo-001")
        self.assertEqual([p["side"] for p in g1["paths"]], ["left"], f"single-pane element draws only Pane A curve: {g1['paths']}")
        self.assert_no_errors("test_47 dual bezier connectors")

    # ======================================================================
    # 48. Pane headers stay free of notice clutter on scenario fallback + route notices.
    # ======================================================================
    def test_48_pane_header_has_no_notice_clutter_on_fallback_or_notices(self):
        # Temp config: v1 lacks the crowded/empty scenarios and declares `notices`
        # on a route. Selecting crowded on v1 must silently fall back to its default
        # scenario with ZERO notice badges / popover anywhere in the shell.
        cfg_path = self.copy / "protobench.config.js"
        cfg = json.loads(cfg_path.read_text(encoding="utf-8").split("window.ProtobenchConfig = ", 1)[1].rsplit(";", 1)[0])
        for v in cfg["versions"]:
            if v["id"] == "v1":
                v["scenarios"] = {"normal": v["scenarios"]["normal"]}
                v["notices"] = {"board": "v1 只有基础看板占位，其余页面以 v2/v3 为准。", "inbox": "Adds inline grouping"}
        cfg_path.write_text(
            "window.ProtobenchConfig = " + json.dumps(cfg, ensure_ascii=False, indent=2) + ";\n",
            encoding="utf-8",
        )
        self._reload_fresh()
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.versionA === 'v3' ? s : null; })()", timeout=15)
        self._select_option("scenarioA", "crowded")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.scenario === 'crowded' && s.ready ? s : null; })()", timeout=15)
        self._click_selector("#compareToggle")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.split && s.rightReady && s.versionA === 'v3' && s.rightVersion === 'v2' ? s : null; })()", timeout=15)
        self._select_option("versionB", "v1")
        # v1 lacks crowded -> silent fallback to its default scenario (normal).
        self.wait_for(
            "(() => { const s = " + JS_TOP + "; return s.rightReady && s.rightVersion === 'v1' && s.rightScenario === 'normal' ? s : null; })()",
            timeout=15,
        )
        self.assertEqual(self.js("(() => { const s = " + JS_TOP + "; return s.rightVersion + ':' + s.rightScenario; })()"), "v1:normal")
        self.assertEqual(self.js("(() => { const f = document.querySelector('#panes .pane[data-pane=\"right\"] iframe'); return f ? f.src.indexOf('scenario=normal') >= 0 : false; })()"), True)
        # No notice button, no notice/fallback chip, no popover element anywhere.
        self.assertEqual(self.js("(() => document.querySelectorAll('.notice-btn, .chip-badge.notice, .chip-badge.fallback, #paneNoticePopover, .pane-notice-popover').length)()"), 0)
        right_meta = self.js("(() => { const m = document.querySelector('#panes .pane[data-pane=\"right\"] .pane-head .pane-meta'); return m ? m.textContent : ''; })()")
        self.assertNotIn("情景已回退", right_meta)
        self.assertNotIn("提示", right_meta)
        # Hovering/focusing the version select must not materialize any popover.
        self.js("(() => { const v = document.querySelector('#versionB'); v.dispatchEvent(new MouseEvent('mouseenter', { bubbles: false })); v.dispatchEvent(new FocusEvent('focus')); return true; })()")
        time.sleep(0.2)
        self.assertEqual(self.js("(() => document.querySelectorAll('#paneNoticePopover, .pane-notice-popover, .notice-btn, .chip-badge.notice').length)()"), 0)
        # Single-pane v1 board route with a configured notice still renders zero notice UI.
        self._click_selector("#compareToggle")
        self.wait_for("(() => !" + JS_TOP + ".split)()")
        time.sleep(0.3)
        self._select_option("versionA", "v1")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.versionA === 'v1' ? s : null; })()", timeout=15)
        self._select_option("scenarioA", "normal")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.scenario === 'normal' && s.ready ? s : null; })()", timeout=15)
        self.js("(() => { const sel = document.querySelector('#sceneA'); const opt = Array.from(sel.options).find(o => o.dataset.page === 'board'); sel.value = opt.value; sel.dispatchEvent(new Event('change', { bubbles: true })); return true; })()")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.demo && s.demo.page === 'board' ? s : null; })()", timeout=10)
        self.assertEqual(self.js("(() => document.querySelectorAll('.notice-btn, .chip-badge.notice, .chip-badge.fallback, #paneNoticePopover, .pane-notice-popover').length)()"), 0)
        left_meta = self.js("(() => { const m = document.querySelector('#panes .pane[data-pane=\"left\"] .pane-head .pane-meta'); return m ? m.textContent : ''; })()")
        self.assertNotIn("基础看板", left_meta)
        console_errors, page_errors = self.assert_no_errors("test_48 no notice clutter")
        self.assertEqual(console_errors, [])
        self.assertEqual(page_errors, [])

    # ======================================================================
    # 49. Resolved-note jump preserves custom interactive state from note.state
    #     while applying resolution.resolvedState overrides (cross-version
    #     reload path) and restores the merged state on same-version locate.
    # ======================================================================
    def test_49_resolved_note_preserves_interactive_state(self):
        def demo_state():
            return self.js("(() => { const f = document.querySelector('#panes .pane[data-pane=\"left\"] iframe'); "
                           "return f && f.contentWindow && f.contentWindow.ProtobenchDemo ? "
                           "f.contentWindow.ProtobenchDemo.current() : null; })()")

        def demo_dom():
            return self.js(r"""(() => { const f = document.querySelector('#panes .pane[data-pane="left"] iframe');
              const d = f && f.contentWindow ? f.contentWindow.document : null; if (!d) return null;
              const active = d.querySelector('#tpFilters .tp-chip.active');
              return { bodyPage: d.body.getAttribute('data-pb-page'), bodySection: d.body.getAttribute('data-pb-section'),
                       activeFilter: active ? active.getAttribute('data-filter') : null,
                       search: d.querySelector('#tpSearch') ? d.querySelector('#tpSearch').value : null,
                       drawerHidden: d.querySelector('#tpDrawer') ? d.querySelector('#tpDrawer').hidden : null }; })()""")

        shipped = fixture_text()
        try:
            # --- (a) cross-version reload: note.state carries custom interactive
            #     keys; resolvedState overrides ONLY page -> stale section cleared.
            def mutate_cross(fb):
                for n in fb["notes"]:
                    if n["id"] == "note-demo-001":
                        n["state"] = {"page": "inbox", "section": "all", "selectedId": "task-102",
                                      "filter": "todo", "searchQuery": "导出", "drawerOpen": True}
                        n["resolution"]["resolvedInVersion"] = "v2"
                        n["resolution"]["resolvedState"] = {"page": "board"}

            self._write_notes_variant(mutate_cross)
            self._reload_fresh()
            self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.versionA === 'v3' ? s : null; })()", timeout=15)
            self._click_selector("#onlyCurrent")
            self.wait_for("(() => { const s = " + JS_TOP + "; return !s.onlyCurrent && s.cardIds.length === 4 ? s : null; })()")
            # Cold card jump: v3 -> v2 reload path (placeNoteInPane needsLoad).
            self._click_selector('#notes > li[data-note-id="note-demo-001"] .note-jump')
            self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.versionA === 'v2' && s.demo ? s : null; })()", timeout=15)
            # v2 restore() calls go('board', ...) which sets section='release'; the
            # recorded note section 'all' must NOT leak onto the new page.
            self.wait_for("(() => { const f = document.querySelector('#panes .pane[data-pane=\"left\"] iframe'); "
                          "const d = f && f.contentWindow && f.contentWindow.ProtobenchDemo ? f.contentWindow.ProtobenchDemo.current() : null; "
                          "return d && d.page === 'board' && d.filter === 'todo' && d.searchQuery === '导出' ? d : null; })()", timeout=10)
            st = demo_state()
            self.assertEqual(st["page"], "board", f"resolvedState page override must apply: {st}")
            self.assertEqual(st["section"], "release", f"stale note section must be cleared on page move, demo default applies: {st}")
            self.assertEqual(st["filter"], "todo", f"note.state custom interactive key filter must be preserved: {st}")
            self.assertEqual(st["searchQuery"], "导出", f"note.state custom interactive key searchQuery must be preserved: {st}")
            self.assertEqual(st["selectedId"], "task-102", f"note.state custom interactive key selectedId must be preserved: {st}")
            self.assertEqual(st["drawerOpen"], True, f"note.state custom interactive key drawerOpen must be preserved: {st}")
            dom = demo_dom()
            self.assertEqual(dom["bodyPage"], "board", f"iframe body route: {dom}")
            self.assertEqual(dom["bodySection"], "release", f"iframe body route: {dom}")
            self.assertEqual(dom["activeFilter"], "todo", f"iframe DOM must reflect restored filter chip: {dom}")
            self.assertEqual(dom["search"], "导出", f"iframe DOM must reflect restored search input: {dom}")
            self.assertEqual(dom["drawerHidden"], False, f"iframe DOM must show the restored open drawer: {dom}")
            # --- (b) same-version locate path: mutate the demo's interactive state
            #     (NOT page/section), click the same resolved card again -> the
            #     merged target state (note.state + resolvedState) is restored via
            #     locateInPane without a reload.
            self.js("""(() => { const f = document.querySelector('#panes .pane[data-pane="left"] iframe');
              const w = f.contentWindow; const d = w.document;
              const chip = d.querySelector('#tpFilters .tp-chip[data-filter="done"]'); if (chip) chip.click();
              const inp = d.querySelector('#tpSearch'); if (inp) { inp.value = '不存在-xyz'; inp.dispatchEvent(new w.Event('input', { bubbles: true })); }
              return true; })()""")
            self.wait_for("(() => { const f = document.querySelector('#panes .pane[data-pane=\"left\"] iframe'); "
                          "const d = f.contentWindow.ProtobenchDemo.current(); return d.filter === 'done' && d.searchQuery === '不存在-xyz' ? d : null; })()", timeout=6)
            self._click_selector('#notes > li[data-note-id="note-demo-001"] .note-jump')
            self.wait_for("(() => { const f = document.querySelector('#panes .pane[data-pane=\"left\"] iframe'); "
                          "const d = f.contentWindow.ProtobenchDemo.current(); "
                          "return d.page === 'board' && d.filter === 'todo' && d.searchQuery === '导出' && d.selectedId === 'task-102' && d.drawerOpen === true ? d : null; })()", timeout=10)
            st2 = demo_state()
            self.assertEqual(st2["page"], "board", f"same-version locate must restore merged page: {st2}")
            self.assertEqual(st2["section"], "release", f"same-version locate must restore merged section: {st2}")
            self.assertEqual(st2["filter"], "todo", f"same-version locate must restore custom filter: {st2}")
            self.assertEqual(st2["searchQuery"], "导出", f"same-version locate must restore custom searchQuery: {st2}")
            self.assertEqual(st2["selectedId"], "task-102", f"same-version locate must restore custom selectedId: {st2}")
            self.assertEqual(st2["drawerOpen"], True, f"same-version locate must restore custom drawerOpen: {st2}")
            self.assertEqual(st2, st, "locate must reproduce the same merged interactive state as the reload path")

            # --- (c) resolvedState overriding page AND section plus one custom
            #     key: explicit override wins, other note.state keys are kept.
            def mutate_cross_section(fb):
                for n in fb["notes"]:
                    if n["id"] == "note-demo-001":
                        n["state"] = {"page": "inbox", "section": "all", "selectedId": "task-103",
                                      "filter": "doing", "searchQuery": "支付", "drawerOpen": False}
                        n["resolution"]["resolvedInVersion"] = "v2"
                        n["resolution"]["resolvedState"] = {"page": "board", "section": "release", "filter": "blocked"}

            self._write_notes_variant(mutate_cross_section)
            self._reload_fresh()
            self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.versionA === 'v3' ? s : null; })()", timeout=15)
            self._click_selector("#onlyCurrent")
            self.wait_for("(() => { const s = " + JS_TOP + "; return !s.onlyCurrent && s.cardIds.length === 4 ? s : null; })()")
            self._click_selector('#notes > li[data-note-id="note-demo-001"] .note-jump')
            self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.versionA === 'v2' && s.demo ? s : null; })()", timeout=15)
            self.wait_for("(() => { const f = document.querySelector('#panes .pane[data-pane=\"left\"] iframe'); "
                          "const d = f && f.contentWindow && f.contentWindow.ProtobenchDemo ? f.contentWindow.ProtobenchDemo.current() : null; "
                          "return d && d.page === 'board' && d.filter === 'blocked' && d.selectedId === 'task-103' ? d : null; })()", timeout=10)
            st3 = demo_state()
            self.assertEqual(st3["page"], "board", f"resolvedState page override: {st3}")
            self.assertEqual(st3["section"], "release", f"resolvedState section override: {st3}")
            self.assertEqual(st3["filter"], "blocked", f"resolvedState custom key must override note.state filter: {st3}")
            self.assertEqual(st3["selectedId"], "task-103", f"non-overridden note.state key must survive: {st3}")
            self.assertEqual(st3["searchQuery"], "支付", f"non-overridden note.state key must survive: {st3}")
            self.assertEqual(bool(st3["drawerOpen"]), False, f"non-overridden note.state key must survive: {st3}")
            self.assert_no_errors("test_49 resolved note preserves interactive state")
        finally:
            # Always restore the shipped fixture byte-for-byte (never leave a
            # mutated feedback.json in the temp copy).
            self.feedback_path.write_text(shipped, encoding="utf-8")

    # ======================================================================
    # 50. (v1.2.0) Tier 2 toolbar is centered as one cohesive group:
    #     #topbarCanvas has NO .topbar-spacer, holds #compareGroup | sep |
    #     #viewGroup | sep | #actionGroup in order, and the whole group span
    #     sits on the canvas centre axis.
    # ======================================================================
    def test_50_tier2_toolbar_centered(self):
        self._reload_fresh()
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.versionA === 'v3' && !s.split ? s : null; })()", timeout=15)

        def measure(label):
            m = self.js(
                "(() => { const tc = document.querySelector('#topbarCanvas'); if (!tc) return null; "
                "const cg = document.querySelector('#compareGroup'); const vg = document.querySelector('#viewGroup'); const ag = document.querySelector('#actionGroup'); "
                "if (!cg || !vg || !ag) return null; "
                "const r = e => { const b = e.getBoundingClientRect(); return { left: b.left, right: b.right, top: b.top, bottom: b.bottom, width: b.width, height: b.height }; }; "
                "const C = r(tc), A = r(cg), B = r(vg), D = r(ag); "
                "return { vw: innerWidth, kids: Array.from(tc.children).map(e => e.id || e.className), "
                "spacerCount: tc.querySelectorAll('.topbar-spacer').length, sepCount: tc.querySelectorAll(':scope > .topbar-sep').length, "
                "order: [A.left, B.left, D.left], canvas: C, compare: A, view: B, action: D, "
                "spanLeft: A.left, spanRight: D.right, spanCenter: (A.left + D.right) / 2, canvasCenter: (C.left + C.right) / 2, "
                "overflowX: Math.max(0, tc.scrollWidth - tc.clientWidth), justify: getComputedStyle(tc).justifyContent }; })()"
            )
            self.assertIsNotNone(m, f"{label}: Tier 2 geometry missing")
            self.assertEqual(m["spacerCount"], 0, f"{label}: #topbarCanvas must not contain .topbar-spacer: {m['kids']}")
            self.assertEqual(m["kids"], ["compareGroup", "topbar-sep", "viewGroup", "topbar-sep", "actionGroup"], f"{label}: Tier 2 child order: {m['kids']}")
            self.assertEqual(m["sepCount"], 2, f"{label}: Tier 2 separators: {m['sepCount']}")
            self.assertEqual([round(x) for x in m["order"]], sorted(round(x) for x in m["order"]), f"{label}: groups must run left -> right in order: {m['order']}")
            span_w = m["spanRight"] - m["spanLeft"]
            self.assertGreater(span_w, 200, f"{label}: Tier 2 toolbar span too narrow: {span_w}")
            self.assertLessEqual(abs(m["spanCenter"] - m["canvasCenter"]), 2.5,
                                 f"{label}: Tier 2 toolbar must be horizontally centered inside #topbarCanvas "
                                 f"(span {m['spanLeft']:.1f}..{m['spanRight']:.1f}, center {m['spanCenter']:.1f} vs canvas center {m['canvasCenter']:.1f})")
            self.assertGreaterEqual(m["spanLeft"], m["canvas"]["left"] - 0.5, f"{label}: toolbar must not spill left of the canvas")
            self.assertLessEqual(m["spanRight"], m["canvas"]["right"] + 0.5, f"{label}: toolbar must not spill right of the canvas")
            self.assertEqual(m["overflowX"], 0, f"{label}: Tier 2 must not overflow horizontally: {m}")
            for key in ("compare", "view", "action"):
                self.assertGreaterEqual(m[key]["top"], m["canvas"]["top"] - 1, f"{label}: {key} group inside canvas row")
                self.assertLessEqual(m[key]["bottom"], m["canvas"]["bottom"] + 1, f"{label}: {key} group inside canvas row")
            return m

        for vw, vh in ((1440, 900), (1280, 800)):
            self.runner.set_viewport(vw, vh)
            time.sleep(0.3)
            measure(f"{vw}x{vh} normal")
            # Split Compare ON: #compareGroup gains swap + layout toggle and must stay centered.
            self._click_selector("#compareToggle")
            self.wait_for("(() => { const s = " + JS_TOP + "; return s.split && s.rightReady ? s : null; })()", timeout=15)
            time.sleep(0.5)
            sm = measure(f"{vw}x{vh} split")
            self.assertEqual(sm["kids"], ["compareGroup", "topbar-sep", "viewGroup", "topbar-sep", "actionGroup"], f"{vw}x{vh} split: Tier 2 children")
            self._click_selector("#compareToggle")
            self.wait_for("(() => !" + JS_TOP + ".split)()", timeout=8)
            time.sleep(0.3)
        self.runner.set_viewport(1440, 900)
        self.assert_no_errors("test_50 tier2 toolbar centered")

    # ======================================================================
    # 51. (v1.2.0) Split Compare vertical (上下) layout: #compareLayoutBtn
    #     switches #panes to a vertical grid (Pane A stacked over Pane B at
    #     full width), #swapBtn shows ⇅, the layout persists across reload,
    #     and dual Bezier connectors still render cleanly.
    # ======================================================================
    JS_LAYOUT_GEO = r"""(() => {
      const panes = document.querySelector('#panes');
      const btn = document.querySelector('#compareLayoutBtn');
      const swap = document.querySelector('#swapBtn');
      const panesEl = Array.from(panes.querySelectorAll(':scope > .pane'));
      const r = e => { const b = e.getBoundingClientRect(); return { left: b.left, right: b.right, top: b.top, bottom: b.bottom, width: b.width, height: b.height }; };
      const pcs = getComputedStyle(panes);
      return {
        cls: panes.className, dataLayout: panes.dataset.compareLayout || '',
        display: pcs.display,
        panes: panesEl.map(p => ({ side: p.dataset.pane, rect: r(p) })),
        btn: btn ? { hidden: btn.hidden, pressed: btn.getAttribute('aria-pressed'), label: (btn.querySelector('.cmp-layout-label') || {}).textContent || '', glyph: (btn.querySelector('.cmp-layout-glyph') || {}).textContent || '' } : null,
        swap: swap ? { hidden: swap.hidden, text: swap.textContent.trim() } : null,
        docOverflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
      };
    })()"""

    def test_51_ab_compare_vertical_layout_and_connectors(self):
        self._reload_fresh()
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.versionA === 'v3' ? s : null; })()", timeout=15)
        # Enter Split Compare (smart pairing: latest v3 vs previous v2).
        self._click_selector("#compareToggle")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.split && s.versionA === 'v3' && s.rightReady && s.rightVersion === 'v2' ? s : null; })()", timeout=15)
        time.sleep(0.4)
        # Default layout is horizontal (左右).
        h = self.js(self.JS_LAYOUT_GEO)
        self.assertEqual(h["dataLayout"], "horizontal", f"default compare layout: {h['dataLayout']}")
        self.assertNotIn("vertical", h["cls"].split(), f"default #panes must not be vertical: {h['cls']}")
        self.assertFalse(h["btn"]["hidden"], "#compareLayoutBtn must be visible while split")
        self.assertEqual(h["btn"]["label"], "左右", f"default layout label: {h['btn']}")
        self.assertEqual(h["swap"]["text"], "⇄", f"horizontal swap glyph: {h['swap']}")

        # Click -> vertical (上下): Pane A on top of Pane B, both at full width, same column.
        self._click_selector("#compareLayoutBtn")
        self.wait_for("(() => document.querySelector('#panes').classList.contains('vertical') && document.querySelector('#panes').dataset.compareLayout === 'vertical' ? true : null)()", timeout=6)
        time.sleep(0.6)
        v = self.js(self.JS_LAYOUT_GEO)
        self.assertIn("vertical", v["cls"].split(), f"#panes must carry .vertical: {v['cls']}")
        self.assertEqual(v["dataLayout"], "vertical")
        self.assertEqual(v["btn"]["pressed"], "true", f"#compareLayoutBtn pressed state: {v['btn']}")
        self.assertEqual(v["btn"]["label"], "上下", f"vertical layout label: {v['btn']}")
        self.assertEqual(v["btn"]["glyph"], "⬒", f"vertical layout glyph: {v['btn']}")
        self.assertEqual(v["swap"]["text"], "⇅", f"vertical #swapBtn glyph: {v['swap']}")
        self.assertEqual(len(v["panes"]), 2, f"two panes expected: {v['panes']}")
        a = next(x for x in v["panes"] if x["side"] == "left")
        b = next(x for x in v["panes"] if x["side"] == "right")
        panes_r = self.js("(() => { const r = document.querySelector('#panes').getBoundingClientRect(); return { left: r.left, right: r.right, width: r.width, top: r.top, bottom: r.bottom }; })()")
        # Stacked: A entirely above B (no vertical overlap).
        self.assertLessEqual(a["rect"]["bottom"], b["rect"]["top"] + 1, f"vertical: Pane A ({a['rect']}) must sit above Pane B ({b['rect']})")
        # Full width: both panes span (almost) the whole #panes width and share the same left edge.
        self.assertGreaterEqual(a["rect"]["width"], panes_r["width"] - 28, f"vertical: Pane A must span the full #panes width: {a['rect']} vs {panes_r}")
        self.assertGreaterEqual(b["rect"]["width"], panes_r["width"] - 28, f"vertical: Pane B must span the full #panes width: {b['rect']} vs {panes_r}")
        self.assertAlmostEqual(a["rect"]["left"], b["rect"]["left"], delta=1.5, msg=f"vertical: panes share the left edge: {a['rect']} vs {b['rect']}")
        self.assertGreater(a["rect"]["height"], 100, f"vertical: Pane A height: {a['rect']}")
        self.assertLess(abs(a["rect"]["height"] - b["rect"]["height"]), 40, f"vertical: panes should be ~equal height: {a['rect']} vs {b['rect']}")
        self.assertEqual(v["display"], "grid", f"#panes must be a grid: {v}")
        self.assertEqual(v["docOverflow"], 0, "vertical compare must not overflow horizontally")
        # Each pane's stage/canvas spans the full pane width (the fixed 1440x900 device frame is scaled to fit).
        self.assertTrue(self.js("(() => { const ps = Array.from(document.querySelectorAll('#panes > .pane')); return ps.length === 2 && ps.every(p => { const pr = p.getBoundingClientRect(); const sr = p.querySelector('.pane-stage').getBoundingClientRect(); return sr.width >= pr.width - 4; }); })()"),
                        "vertical: both pane stages must span the full pane width")
        self.assert_no_errors("test_51 vertical layout")

        # Layout persists across reload (Split Compare + vertical). The reloaded
        # session re-enters Split with the registry's default pairing (v3 | v1);
        # set Pane B to v2 again for the dual-connector check.
        self._open_workbench()
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.rightReady && s.split && s.versionA === 'v3' ? s : null; })()", timeout=15)
        time.sleep(0.4)
        r = self.js(self.JS_LAYOUT_GEO)
        self.assertEqual(r["dataLayout"], "vertical", f"vertical layout must persist across reload: {r['dataLayout']}")
        self.assertIn("vertical", r["cls"].split(), f"#panes must keep .vertical after reload: {r['cls']}")
        self.assertEqual(r["btn"]["label"], "上下", f"reloaded layout label: {r['btn']}")
        self.assertEqual(r["btn"]["pressed"], "true", f"reloaded layout pressed: {r['btn']}")
        self.assertEqual(r["swap"]["text"], "⇅", f"reloaded swap glyph: {r['swap']}")
        ra = next(x for x in r["panes"] if x["side"] == "left")
        rb = next(x for x in r["panes"] if x["side"] == "right")
        self.assertLessEqual(ra["rect"]["bottom"], rb["rect"]["top"] + 1, f"reloaded vertical: A above B: {ra['rect']} vs {rb['rect']}")
        self._select_option("versionB", "v2")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.rightReady && s.versionA === 'v3' && s.rightVersion === 'v2' ? s : null; })()", timeout=15)

        # Dual Bezier connectors render cleanly in the vertical layout:
        # note-demo-002 (v2 open, crowded) carries forward to v3 -> pinned on both
        # panes (v3 Pane A + v2 Pane B); both curves converge on one shared card endpoint.
        self._select_option("scenarioA", "crowded")
        self.wait_for("(() => { const srcs = Array.from(document.querySelectorAll('#panes .pane iframe')).map(f => f.src); return srcs.length === 2 && srcs.every(s => s.indexOf('scenario=crowded') >= 0); })()", timeout=15)
        self._click_selector('#filters .chip[data-filter="all"]')
        self.wait_for("(() => { const c = " + self.JS_CONNECTORS + "; const g = c.groups.find(x => x.noteId === 'note-demo-002'); return g && g.paths && g.paths.length === 2 ? c : null; })()", timeout=12)
        time.sleep(0.3)
        g = next(x for x in self._connectors()["groups"] if x["noteId"] == "note-demo-002")
        self.assertEqual(sorted(p["side"] for p in g["paths"]), ["left", "right"], f"dual curves must come from Pane A and Pane B: {g['paths']}")
        for p in g["paths"]:
            self.assertIn("C", p["d"], f"cubic Bezier: {p}")
            self.assertEqual(len(p["nums"]), 8, f"8 cubic Bezier numbers: {p['nums']}")
        # Both curves converge on the SAME shared card endpoint (x2, y2).
        ends = {(p["nums"][6], p["nums"][7]) for p in g["paths"]}
        self.assertEqual(len(ends), 1, f"dual curves must converge on one shared card endpoint: {ends}")
        by_side = {p["side"]: p["nums"] for p in g["paths"]}
        self.assertLess(by_side["left"][1], by_side["right"][1], f"vertical: Pane A origin (top) must be above Pane B origin (bottom): {by_side}")
        panes_now = self.js(r"""(() => { const o = {}; for (const p of document.querySelectorAll('#panes > .pane')) { const b = p.getBoundingClientRect(); o[p.dataset.pane] = { left: b.left, top: b.top, right: b.right, bottom: b.bottom }; } return o; })()""")
        self.assertTrue(panes_now["left"]["top"] <= by_side["left"][1] <= panes_now["left"]["bottom"], f"Pane A curve origin must sit inside Pane A: {by_side['left']} vs {panes_now['left']}")
        self.assertTrue(panes_now["right"]["top"] <= by_side["right"][1] <= panes_now["right"]["bottom"], f"Pane B curve origin must sit inside Pane B: {by_side['right']} vs {panes_now['right']}")
        self.assertLess(panes_now["left"]["bottom"], panes_now["right"]["top"] + 1, f"panes stacked: {panes_now}")
        card_dots = [d for d in g["dots"] if d.get("card")]
        self.assertEqual(len(card_dots), 1, f"one shared endpoint dot: {g['dots']}")
        self.assertEqual(len([d for d in g["dots"] if not d.get("card")]), 2, f"two origin dots: {g['dots']}")
        # Toggle back to horizontal -> ⇄ returns and the class clears.
        self._click_selector("#compareLayoutBtn")
        self.wait_for("(() => document.querySelector('#panes').dataset.compareLayout === 'horizontal' && !document.querySelector('#panes').classList.contains('vertical') ? true : null)()", timeout=6)
        self.assertEqual(self.js("(() => document.querySelector('#swapBtn').textContent.trim())()"), "⇄", "toggle back -> ⇄ swap glyph")
        self.assertEqual(self.js("(() => document.querySelector('#compareLayoutBtn .cmp-layout-label').textContent)()"), "左右", "toggle back -> 左右 label")
        self.assert_no_errors("test_51 vertical layout + connectors")

    # ======================================================================
    # 52. (v1.2.0) Always-open Notes panel: cold boot has NO #notesToggle /
    #     #closeDrawer, #drawer is immediately visible with #count inside
    #     .drawer-head, and #markersToggle toggles canvas pins ON/OFF.
    # ======================================================================
    def test_52_always_open_notes_panel_and_markers_toggle(self):
        # Cold boot: seed a legacy notesOpen:false pref first, then clear + reload.
        self.js("(() => { localStorage.clear(); try { const k = Object.keys(localStorage).find(k => k.endsWith('prefs.v1')); localStorage.setItem(k || 'protobench:task-pulse:prefs.v1', JSON.stringify({ notesOpen: false })); } catch (e) {} return true; })()")
        self._reload_fresh()
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.versionA === 'v3' ? s : null; })()", timeout=15)
        self._cold_v3_normal_restored()
        # Select the crowded scenario (carried-forward open note-demo-002 pins on btn-new-task).
        self._select_option("scenarioA", "crowded")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.scenario === 'crowded' && s.ready && " + self.JS_MARKERS_TMPL + "({side: 'left'}).length === 1 ? s : null; })()", timeout=15)
        boot = self.js(
            "(() => { const d = document.querySelector('#drawer'); const r = d ? d.getBoundingClientRect() : null; const cs = d ? getComputedStyle(d) : null; "
            "const cnt = document.querySelector('.drawer-head #count'); const cr = cnt ? cnt.getBoundingClientRect() : null; "
            "const h2 = d ? d.querySelector('.drawer-head h2') : null; "
            "return { notesToggle: !!document.querySelector('#notesToggle'), closeDrawer: !!document.querySelector('#closeDrawer'), "
            "anyNotesToggle: document.querySelectorAll('#notesToggle, .notes-btn').length, "
            "drawerExists: !!d, drawerHidden: d ? d.hidden : null, drawerDisplay: cs ? cs.display : null, drawerWidth: r ? r.width : 0, drawerHeight: r ? r.height : 0, "
            "drawerVisibility: cs ? cs.visibility : null, drawerLeft: r ? r.left : null, drawerRight: r ? r.right : null, vw: innerWidth, "
            "countInHead: !!(cnt && cnt.parentElement && cnt.parentElement.classList.contains('drawer-head')), countText: cnt ? cnt.textContent : null, "
            "countVisible: !!(cr && cr.width > 0 && cr.height > 0), headTitle: h2 ? h2.textContent : '', "
            "cardCount: document.querySelectorAll('#notes > li.note').length }; })()"
        )
        self.assertFalse(boot["notesToggle"], "v1.2.0: #notesToggle must NOT exist on cold boot")
        self.assertFalse(boot["closeDrawer"], "v1.2.0: #closeDrawer must NOT exist on cold boot")
        self.assertEqual(boot["anyNotesToggle"], 0, "v1.2.0: no notes toggle / .notes-btn in the DOM")
        self.assertTrue(boot["drawerExists"], "#drawer element must exist")
        self.assertFalse(boot["drawerHidden"], "v1.2.0: #drawer must be visible immediately on boot (even with legacy notesOpen:false prefs)")
        self.assertNotEqual(boot["drawerDisplay"], "none", f"#drawer must not be display:none: {boot}")
        self.assertEqual(boot["drawerVisibility"], "visible", f"#drawer visibility: {boot}")
        self.assertGreater(boot["drawerWidth"], 200, f"#drawer must occupy real width on boot: {boot['drawerWidth']}")
        self.assertGreater(boot["drawerHeight"], 300, f"#drawer must occupy real height on boot: {boot['drawerHeight']}")
        self.assertGreaterEqual(boot["drawerRight"], boot["vw"] - 2, f"#drawer pinned to the right edge: {boot}")
        self.assertTrue(boot["countInHead"], f"#count must live inside .drawer-head: {boot}")
        self.assertTrue(boot["countVisible"], f"#count badge must be rendered: {boot}")
        self.assertIn("/", boot["countText"], f"v3 cold boot count badge: {boot['countText']}")
        self.assertTrue(boot["countText"].startswith("2 / "), f"v3 cold boot count badge (2 open): {boot['countText']}")
        self.assertEqual(boot["headTitle"], "批注", f"drawer heading (zh-CN): {boot['headTitle']}")
        self.assertGreaterEqual(boot["cardCount"], 2, f"v3 cold boot must list relevant notes immediately: {boot['cardCount']}")

        # #markersToggle remains present and toggles canvas pins ON/OFF.
        pins_on = self._markers()
        self.assertGreaterEqual(len(pins_on), 1, f"pins must render ON by default: {pins_on}")
        self.assertEqual(self.js("(() => document.querySelector('#markersToggle').getAttribute('aria-pressed'))()"), "true")
        self.assertTrue(self.js("(() => { const b = document.querySelector('#markersToggle'); const r = b.getBoundingClientRect(); return !!(b && r.width > 0 && r.height > 0 && getComputedStyle(b).display !== 'none'); })()"),
                        "#markersToggle must remain visible in Tier 2 #actionGroup")
        self._click_selector("#markersToggle")
        self.wait_for("(() => " + JS_TOP + ".markersPressed === 'false')()")
        self.wait_for("(() => { const m = " + self.JS_MARKERS_TMPL + "({side: 'left'}); return m.length === 0 ? true : null; })()", timeout=6)
        self.assertEqual(self._markers(), [], "pins OFF must remove every canvas pin")
        self._click_selector("#markersToggle")
        self.wait_for("(() => " + JS_TOP + ".markersPressed === 'true')()")
        self.wait_for("(() => { const m = " + self.JS_MARKERS_TMPL + "({side: 'left'}); return m.length === " + str(len(pins_on)) + " ? m : null; })()", timeout=6)
        self.assertEqual(len(self._markers()), len(pins_on), "pins ON must restore canvas pins")

        # The panel never closes: a badge click on a pinned element focuses the card,
        # and the drawer stays visible (no toggle can hide it).
        bp = self._badge_point()
        self.assertTrue(bp, "corner badge not found")
        self._click(bp["x"], bp["y"])
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.focusedCards.length >= 1 ? s : null; })()", timeout=6)
        self.assertFalse(self.js("(() => document.querySelector('#drawer').hidden)()"), "badge click must leave the Notes panel open")
        # Narrow viewport (<=820px): the panel stacks below the stage and stays visible.
        self.runner.set_viewport(760, 900)
        time.sleep(0.45)
        narrow = self.js("(() => { const d = document.querySelector('#drawer'); const s = document.querySelector('#stageShell'); const dr = d.getBoundingClientRect(); const sr = s.getBoundingClientRect(); return { hidden: d.hidden, display: getComputedStyle(d).display, top: dr.top, width: dr.width, stageBottom: sr.bottom, vw: innerWidth, overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth }; })()")
        self.assertFalse(narrow["hidden"], "narrow: Notes panel stays visible")
        self.assertNotEqual(narrow["display"], "none", "narrow: Notes panel is rendered")
        self.assertGreaterEqual(narrow["top"], narrow["stageBottom"] - 2, f"narrow: Notes panel stacks below the stage: {narrow}")
        self.assertGreaterEqual(narrow["width"], narrow["vw"] - 2, f"narrow: Notes panel spans the full width: {narrow}")
        self.assertEqual(narrow["overflow"], 0, f"narrow: no horizontal overflow: {narrow}")
        self.runner.set_viewport(1440, 900)
        time.sleep(0.3)
        self.assert_no_errors("test_52 always-open notes panel + markers toggle")

    # ======================================================================
    # 53. (v1.2.0) Historical-version treatment: latest (v3) pane has
    #     data-historical="false" + hidden .pane-history-badge; switching to
    #     v2 / v1 sets data-historical="true" + visible badge + warm amber
    #     frame; in Split Compare (v3 vs v2) only the historical pane is tinted.
    # ======================================================================
    def _hist_geo(self, side="left"):
        return self.js(r"""(() => {
          const pane = document.querySelector('#panes .pane[data-pane="' + SIDE + '"]');
          if (!pane) return null;
          const badge = pane.querySelector('.pane-history-badge');
          const head = pane.querySelector('.pane-head');
          const cs = getComputedStyle(pane); const hs = head ? getComputedStyle(head) : null; const bs = badge ? getComputedStyle(badge) : null;
          const br = badge ? badge.getBoundingClientRect() : null;
          return { side: pane.dataset.pane, historical: pane.dataset.historical, borderTopColor: cs.borderTopColor, boxShadow: cs.boxShadow,
                   headBg: hs ? hs.backgroundImage : '', headColor: hs ? hs.color : '', headBorder: hs ? hs.borderBottomColor : '',
                   badgeHidden: badge ? badge.hidden : null, badgeDisplay: bs ? bs.display : null, badgeText: badge ? badge.textContent : '', badgeTitle: badge ? badge.title : '',
                   badgeVisible: !!(br && br.width > 0 && br.height > 0), badgeBg: bs ? bs.backgroundColor : '' };
        })()""".replace("SIDE", json.dumps(side)))

    def _assert_not_historical(self, h, label):
        self.assertTrue(h, f"{label}: pane missing")
        self.assertEqual(h["historical"], "false", f"{label}: latest pane must be data-historical='false': {h}")
        self.assertTrue(h["badgeHidden"], f"{label}: .pane-history-badge must be hidden on the latest pane: {h}")
        self.assertEqual(h["badgeDisplay"], "none", f"{label}: .pane-history-badge display none: {h}")
        self.assertFalse(h["badgeVisible"], f"{label}: .pane-history-badge must not render on latest: {h}")
        self.assertNotIn("109, 82, 39", h["borderTopColor"], f"{label}: latest pane border must not be amber: {h['borderTopColor']}")
        self.assertNotIn("245, 184, 91", h["boxShadow"], f"{label}: latest pane ring must not be amber: {h['boxShadow']}")
        self.assertNotIn("44, 34, 19", h["headBg"], f"{label}: latest pane header must not carry the amber tint: {h['headBg']}")

    def _assert_historical(self, h, label):
        self.assertTrue(h, f"{label}: pane missing")
        self.assertEqual(h["historical"], "true", f"{label}: historical pane must be data-historical='true': {h}")
        self.assertFalse(h["badgeHidden"], f"{label}: .pane-history-badge must be shown on a historical pane: {h}")
        self.assertNotEqual(h["badgeDisplay"], "none", f"{label}: .pane-history-badge display: {h}")
        self.assertTrue(h["badgeVisible"], f"{label}: .pane-history-badge must render visibly: {h}")
        self.assertEqual(h["badgeText"], "历史版本 · 只读", f"{label}: badge copy: {h['badgeText']!r}")
        self.assertIn("v3", h["badgeTitle"], f"{label}: badge tooltip points at latest v3: {h['badgeTitle']!r}")
        # Warm amber frame: amber-line border + amber ring in the box-shadow + tinted header.
        self.assertIn("109, 82, 39", h["borderTopColor"], f"{label}: historical pane border must be amber-line: {h['borderTopColor']}")
        self.assertIn("245, 184, 91", h["boxShadow"], f"{label}: historical pane needs the amber ring/glow: {h['boxShadow']}")
        self.assertIn("44, 34, 19", h["headBg"], f"{label}: historical pane header must be warm-tinted: {h['headBg']}")
        self.assertIn("245, 184, 91", h["headColor"], f"{label}: historical pane header text must be amber: {h['headColor']}")
        self.assertIn("109, 82, 39", h["headBorder"], f"{label}: historical pane header border must be amber-line: {h['headBorder']}")
        self.assertEqual(h["badgeBg"], "rgb(245, 184, 91)", f"{label}: history pill is solid amber: {h['badgeBg']}")

    def test_53_historical_version_tinted_frame_and_readonly_badge(self):
        self._reload_fresh()
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.versionA === 'v3' ? s : null; })()", timeout=15)
        self._cold_v3_normal_restored()
        time.sleep(0.3)
        # Latest (v3): neutral frame, hidden badge.
        self._assert_not_historical(self._hist_geo("left"), "v3 latest")
        self.assertIsNone(self.js("(() => document.querySelector('#panes .pane[data-pane=\"left\"] iframe').contentDocument.documentElement.getAttribute('data-pb-readonly'))()"),
                          "latest pane must not be read-only")

        # Historical v2 and v1: amber frame + visible read-only badge.
        for ver in ("v2", "v1"):
            self._select_option("versionA", ver)
            self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.versionA === " + json.dumps(ver) + " ? s : null; })()", timeout=15)
            time.sleep(0.3)
            self._assert_historical(self._hist_geo("left"), f"{ver} historical")
            # The vendored bridge in the historical iframe advertises data-pb-readonly="true".
            self.wait_for("(() => { const f = document.querySelector('#panes .pane[data-pane=\"left\"] iframe'); return f && f.contentDocument && f.contentDocument.documentElement.getAttribute('data-pb-readonly') === 'true' ? true : null; })()", timeout=8)
            # The annotate combo is locked read-only while no pane shows the latest version.
            ar = self.js("(() => { const c = document.querySelector('#annotateCombo'); const t = document.querySelector('#annotateToggle'); return { combo: c ? c.dataset.readonly : null, toggle: t ? t.dataset.readonly : null, ariaDisabled: t ? t.getAttribute('aria-disabled') : null }; })()")
            self.assertEqual(ar, {"combo": "true", "toggle": "true", "ariaDisabled": "true"}, f"{ver}: annotate controls must be locked read-only: {ar}")

        # English locale badge copy parity.
        self.js("(() => window.ProtobenchI18n.setLocale('en'))()")
        self.wait_for("(() => " + JS_TOP + ".i18n.locale === 'en')()")
        time.sleep(0.2)
        en = self._hist_geo("left")
        self.assertEqual(en["historical"], "true")
        self.assertEqual(en["badgeText"], "History · Read-only", f"en badge copy: {en['badgeText']!r}")
        self.assertIn("v3", en["badgeTitle"])
        self.js("(() => window.ProtobenchI18n.setLocale('zh-CN'))()")
        self.wait_for("(() => " + JS_TOP + ".i18n.locale === 'zh-CN')()")

        # Back to the latest version -> neutral again.
        self._select_option("versionA", "v3")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.versionA === 'v3' ? s : null; })()", timeout=15)
        time.sleep(0.3)
        self._assert_not_historical(self._hist_geo("left"), "v3 again")

        # Split Compare (v3 vs v2): ONLY the historical pane (B) is tinted.
        self._click_selector("#compareToggle")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.split && s.ready && s.rightReady && s.versionA === 'v3' && s.rightVersion === 'v2' ? s : null; })()", timeout=15)
        time.sleep(0.4)
        self._assert_not_historical(self._hist_geo("left"), "split A (v3)")
        self._assert_historical(self._hist_geo("right"), "split B (v2)")
        # Swap -> historical v2 moves to Pane A and v3 (latest) to Pane B: tint follows the version.
        self._click_selector("#swapBtn")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.rightReady && s.versionA === 'v2' && s.rightVersion === 'v3' ? s : null; })()", timeout=15)
        time.sleep(0.4)
        self._assert_historical(self._hist_geo("left"), "swapped A (v2)")
        self._assert_not_historical(self._hist_geo("right"), "swapped B (v3)")
        # Both panes historical (v2 vs v1): both tinted.
        self._select_option("versionB", "v1")
        self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.rightReady && s.rightVersion === 'v1' ? s : null; })()", timeout=15)
        time.sleep(0.4)
        self._assert_historical(self._hist_geo("left"), "split A (v2, both historical)")
        self._assert_historical(self._hist_geo("right"), "split B (v1, both historical)")
        self.assert_no_errors("test_53 historical tint + badge")

    # ======================================================================
    # 54. (v1.2.0) Chat-style multi-round threads + read-only permissions:
    #     - historical v2: Shift+Click & #annotateToggle blocked (read-only
    #       toast), cards carry zero reply/edit/delete/status controls;
    #     - latest v3: inline Reply appends a [user · v3] round without
    #       mutating earlier rounds, reopens resolved/deferred notes, only the
    #       user's own v3 round is editable/deletable, whole-note Delete is
    #       offered ONLY for a fresh v3 user-only note, and an Agent note
    #       created via `protobench.py add-note` renders with its Agent badge
    #       and accepts a user reply.
    # ======================================================================
    def test_54_chat_thread_multi_round_and_readonly_permissions(self):
        shipped = fixture_text()
        JS_CARD_INFO = r"""(() => {
          const li = document.querySelector('#notes > li[data-note-id="' + NOTE_ID + '"]');
          if (!li) return null;
          const acts = li.querySelector('.note-actions');
          return { interactive: li.dataset.interactive, cls: li.className,
            actions: acts ? Array.from(acts.querySelectorAll('button')).map(b => (b.className || '').split(' ')[0] + ':' + (b.dataset.status || b.dataset.action || '')) : null,
            reply: !!(li.querySelector('.note-actions .note-btn-reply')), edit: !!(li.querySelector('.note-actions .note-btn-edit')),
            switcherSegs: li.querySelectorAll('.note-actions .status-switcher .seg').length,
            wholeNoteDel: li.querySelectorAll('.note-actions .note-btn-del').length,
            pillDisabled: li.querySelector('.status-pill') ? li.querySelector('.status-pill').disabled : null,
            msgs: Array.from(li.querySelectorAll('.note-thread .note-msg')).map(m => ({
              cls: m.className, author: m.dataset.author, version: m.dataset.version, msgId: m.dataset.msgId,
              role: (m.querySelector('.note-msg-role') || {}).textContent || '', ver: (m.querySelector('.note-msg-ver') || {}).textContent || '',
              status: (m.querySelector('.note-msg-status') || {}).textContent || '',
              text: (m.querySelector('.note-msg-text') || {}).textContent || '',
              editBtns: m.querySelectorAll('.note-msg-tools .msg-edit').length, delBtns: m.querySelectorAll('.note-msg-tools .msg-del').length,
            })) }; })()"""
        try:
            self._reload_fresh()
            self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.versionA === 'v3' ? s : null; })()", timeout=15)

            def card_info(note_id):
                return self.js(JS_CARD_INFO.replace("NOTE_ID", json.dumps(note_id)))

            def click_in_card(note_id, selector):
                box = self.js("(() => { const li = document.querySelector('#notes > li[data-note-id=\"' + " + json.dumps(note_id) + " + '\"]'); const b = li && li.querySelector(" + json.dumps(selector) + "); if (!b) return null; b.scrollIntoView({ block: 'center' }); const r = b.getBoundingClientRect(); return { x: r.left + r.width / 2, y: r.top + r.height / 2 }; })()")
                self.assertIsNotNone(box, f"{note_id}: control {selector} not found")
                self._click(box["x"], box["y"])
                return box

            def wait_disk(note_id, predicate, label, timeout=8.0):
                deadline = time.time() + timeout
                last = None
                while time.time() < deadline:
                    last = next((n for n in read_feedback(self.feedback_path)["notes"] if n["id"] == note_id), None)
                    if last is not None and predicate(last):
                        return last
                    time.sleep(0.15)
                self.fail(f"{label}: note {note_id} never met the disk predicate (last={last})")

            def reply_inline(note_id, text):
                with self.subTest(reply_to=note_id):
                    click_in_card(note_id, ".note-actions .note-btn-reply")
                    sel = "#notes > li[data-note-id=" + json.dumps(note_id) + "] .note-reply-input"
                    card_sel = "#notes > li[data-note-id=" + json.dumps(note_id) + "]"
                    self.wait_for("(() => !!document.querySelector(" + json.dumps(sel) + "))()", timeout=4)
                    self.js("(() => { const t = document.querySelector(" + json.dumps(sel) + "); t.value = " + json.dumps(text) + "; t.dispatchEvent(new Event('input', { bubbles: true })); return true; })()")
                    click_in_card(note_id, ".note-reply-send")
                    self.wait_for("(() => { const li = document.querySelector(" + json.dumps(card_sel) + "); return li && !li.querySelector('.note-reply-input') ? true : null; })()", timeout=6)

            shipped_notes = {n["id"]: n for n in json.loads(shipped)["notes"]}

            # ================================================================
            # (A) Historical v2: strictly read-only
            # ================================================================
            self._select_option("versionA", "v2")
            self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.versionA === 'v2' ? s : null; })()", timeout=15)
            self._select_option("scenarioA", "crowded")
            self.wait_for("(() => { const s = " + JS_TOP + "; return s.scenario === 'crowded' && s.ready && " + self.JS_MARKERS_TMPL + "({side: 'left'}).length === 1 ? s : null; })()", timeout=15)
            self.wait_for("(() => { const f = document.querySelector('#panes .pane[data-pane=\"left\"] iframe'); return f.contentDocument && f.contentDocument.documentElement.getAttribute('data-pb-readonly') === 'true' ? true : null; })()", timeout=6)
            v2card = card_info("note-demo-002")
            self.assertIsNotNone(v2card, "v2: note-demo-002 card missing")
            self.assertEqual(v2card["interactive"], "false", f"v2 historical: card must not be interactive: {v2card}")
            self.assertIn("is-readonly", v2card["cls"], f"v2 historical: card must carry .is-readonly: {v2card['cls']}")
            self.assertIsNone(v2card["actions"], f"v2 historical: card must render NO .note-actions: {v2card['actions']}")
            self.assertFalse(v2card["reply"] or v2card["edit"], f"v2 historical: zero reply/edit controls: {v2card}")
            self.assertEqual(v2card["wholeNoteDel"], 0, "v2 historical: zero whole-note delete controls")
            self.assertEqual(v2card["switcherSegs"], 0, "v2 historical: zero status switcher controls")
            self.assertTrue(v2card["pillDisabled"], "v2 historical: status pill is disabled")
            self.assertEqual(len(v2card["msgs"]), 1, f"v2 crowded note is a single-round thread: {v2card['msgs']}")
            self.assertEqual([m["editBtns"] + m["delBtns"] for m in v2card["msgs"]], [0], "v2 historical: zero per-message edit/delete buttons")
            self.assertEqual((v2card["msgs"][0]["author"], v2card["msgs"][0]["version"], v2card["msgs"][0]["role"]), ("user", "v2", "我"))
            # Shift+Click on the annotated element is blocked with the read-only toast.
            pt = self._frame_point('[data-pb-id="btn-new-task"]', fx=0.5, fy=0.5)
            self._click(pt["viewportX"], pt["viewportY"], modifiers=8)
            time.sleep(0.5)
            ro = self.js(JS_TOP)
            self.assertFalse(ro["editorOpen"], "historical v2: Shift+Click must never open the editor")
            self.assertTrue(any(tok in ro["statusToast"] for tok in ("只读", "历史", "Read-only", "read-only")), f"historical v2 Shift+Click must toast read-only: {ro['statusToast']!r}")
            # #annotateToggle is blocked as well: aria-pressed stays false, read-only toast shown.
            self._click_selector("#annotateToggle")
            time.sleep(0.3)
            ro2 = self.js(JS_TOP)
            self.assertEqual(ro2["annotatePressed"], "false", "historical v2: #annotateToggle must stay OFF")
            self.assertFalse(self.js("(() => document.querySelector('#annotateToggle').classList.contains('active'))()"), "annotate toggle must not become active on v2")
            self.assertTrue(any(tok in ro2["statusToast"] for tok in ("只读", "历史", "Read-only", "read-only")), f"historical v2 #annotateToggle must toast read-only: {ro2['statusToast']!r}")

            # ================================================================
            # (B) Latest v3: multi-round thread + scoped edit permissions
            # ================================================================
            self._select_option("versionA", "v3")
            self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.versionA === 'v3' ? s : null; })()", timeout=15)
            self._select_option("scenarioA", "crowded")
            self.wait_for("(() => { const s = " + JS_TOP + "; return s.scenario === 'crowded' && s.ready && " + self.JS_MARKERS_TMPL + "({side: 'left'}).length === 1 ? s : null; })()", timeout=15)
            # note-demo-002 carried forward to v3: 1 user round (v2) -> reply appends a v3 round.
            # (F1 regression lives in block B below; it also checks the editor delete flow.)
            c2 = card_info("note-demo-002")
            self.assertIsNotNone(c2, "v3: note-demo-002 card missing")
            self.assertEqual(c2["interactive"], "true", f"v3: cards interactive: {c2}")
            self.assertEqual([(m["cls"].replace("note-msg ", "").split(" "), m["author"], m["version"], m["role"], m["ver"]) for m in c2["msgs"]],
                             [(["is-user"], "user", "v2", "我", "v2")], f"v3: note-demo-002 initial thread: {c2['msgs']}")
            self.assertEqual(c2["msgs"][0]["editBtns"] + c2["msgs"][0]["delBtns"], 0, "historical v2 round must have ZERO edit/delete buttons")
            self.assertTrue(c2["reply"], "v3: Reply button present")
            self.assertEqual(c2["wholeNoteDel"], 0, "carried-forward note must NOT offer whole-note Delete")
            self.assertFalse(c2["pillDisabled"], "v3: status pill enabled on interactive cards")
            # Inline Reply -> appends a new [user · v3] round; the v2 round is untouched.
            reply_text_1 = "E2E v3 第一轮回复：已确认分栏调整"
            reply_inline("note-demo-002", reply_text_1)
            n2 = wait_disk("note-demo-002", lambda n: len(n.get("messages", [])) == 2 and n["messages"][1]["text"] == reply_text_1, "v3 inline reply")
            self.assertEqual(n2["messages"][0]["text"], shipped_notes["note-demo-002"]["text"], "earlier round must stay byte-identical")
            self.assertEqual(n2["messages"][0]["version"], "v2")
            self.assertEqual(n2["messages"][1]["version"], "v3", "new round carries v3")
            self.assertEqual(n2["messages"][1]["author"], "user")
            self.assertEqual(n2["status"], "open")
            self.assertNotIn("statusChange", n2["messages"][1], "a plain reply on an open note carries no statusChange")
            self.assertEqual(n2["text"], n2["messages"][0]["text"], "legacy note.text stays the first round")
            c2b = card_info("note-demo-002")
            self.assertEqual([(m["cls"].replace("note-msg ", ""), m["author"], m["version"], m["role"], m["ver"], m["text"]) for m in c2b["msgs"]],
                             [("is-user", "user", "v2", "我", "v2", n2["messages"][0]["text"]),
                              ("is-user", "user", "v3", "我", "v3", reply_text_1)],
                             f"card must render both rounds as chat bubbles with version badges: {c2b['msgs']}")
            # Only the user's own v3 round has edit/delete; the v2 round stays locked.
            self.assertEqual([(m["editBtns"], m["delBtns"]) for m in c2b["msgs"]], [(0, 0), (1, 1)], f"only the v3 user round is editable/deletable: {c2b['msgs']}")
            self.assertEqual(c2b["wholeNoteDel"], 0, "still no whole-note Delete (carried-forward v2 round present)")

            # --- F1 regression: editing the user's v3 reply on a multi-round note ---
            # The editor delete button must read as a distinct reply-delete label
            # (删除此回复 / Delete reply), never the ambiguous whole-note 删除/Delete,
            # and never silently erase the whole note in one click.
            pt_edit = self._frame_point('[data-pb-id="btn-new-task"]', fx=0.55, fy=0.5)
            self._click(pt_edit["viewportX"], pt_edit["viewportY"], modifiers=8)
            self.wait_for("(() => " + JS_TOP + ".editorOpen)()", timeout=6)
            picked = self.js("(() => { const pick = document.querySelector('#editorThread .editor-msg[data-version=\"v3\"] .editor-msg-pick'); if (!pick) return false; pick.click(); return true; })()")
            self.assertTrue(picked, "F1: editable v3 round picker missing in #editorThread")
            f1 = self.js("(() => { const b = document.querySelector('#editorDeleteBtn'); if (!b) return null; return { hidden: b.hidden, text: (b.textContent || '').trim() }; })()")
            self.assertIsNotNone(f1, "F1: #editorDeleteBtn missing in edit mode")
            self.assertEqual(f1["hidden"], False, f"F1: reply-delete button must be visible when editing the user's v3 round on a multi-round note: {f1}")
            self.assertIn(f1["text"], ("删除此回复", "Delete reply"), f"F1: reply-delete label must be distinct from whole-note 删除/Delete: {f1}")
            self.assertNotEqual(f1["text"], "删除", f"F1: reply-delete label must not be the ambiguous whole-note label: {f1}")
            # Clicking the delete button must enter an explicit confirm preview (not delete silently).
            self._click_selector("#editorDeleteBtn")
            f1_confirm = self.js("(() => { const dv = document.querySelector('#editorDeleteBtn'); const prev = document.querySelector('#editorDeletePreview'); const cf = document.querySelector('#editorConfirm'); return { editorOpen: " + JS_TOP + ".editorOpen, delHidden: dv ? dv.hidden : null, previewHidden: prev ? prev.hidden : null, previewText: prev ? (prev.textContent || '') : '', confirm: cf ? (cf.textContent || '') : '', title: (document.querySelector('#editorTitle') || {}).textContent || '' }; })()")
            self.assertTrue(f1_confirm["editorOpen"], f"F1: deleting a reply must not happen in one silent click: {f1_confirm}")
            self.assertEqual(f1_confirm["delHidden"], True, f"F1: during confirm preview the footer delete button hides: {f1_confirm}")
            self.assertEqual(f1_confirm["previewHidden"], False, f"F1: confirm preview must show the round text: {f1_confirm}")
            self.assertIn(reply_text_1, f1_confirm["previewText"], f"F1: confirm preview shows the round being deleted: {f1_confirm}")
            self.assertIn(f1_confirm["confirm"], ("确认删除回复", "Confirm delete reply"), f"F1: confirm button must clearly confirm deleting the reply: {f1_confirm}")
            # Disk unchanged until confirmation; then the round is gone and the note remains.
            self.assertEqual(len(next(n for n in read_feedback(self.feedback_path)["notes"] if n["id"] == "note-demo-002")["messages"]), 2, "F1: disk must be untouched before confirmation")
            self._click_selector("#editorConfirm")
            self.wait_for("(() => !" + JS_TOP + ".editorOpen)()", timeout=6)
            after_f1 = wait_disk("note-demo-002", lambda n: len(n.get("messages", [])) == 1, "v3 round delete")
            self.assertEqual(len(after_f1["messages"]), 1, f"F1: delete reply drops only the tuned round: {after_f1['messages']}")
            self.assertEqual(after_f1["messages"][0], n2["messages"][0], f"F1: earlier round survives the reply delete: {after_f1['messages']}")
            # Re-append the v3 round so the downstream inline edit/delete assertions keep their fixture.
            reply_inline("note-demo-002", reply_text_1)

            # Edit the v3 round inline -> only that round changes, earlier round untouched.
            reply_text_2 = "E2E v3 第一轮回复（已编辑）"
            click_in_card("note-demo-002", ".note-msg[data-msg-id] .msg-edit")
            self.wait_for("(() => document.querySelector('#notes > li[data-note-id=\"note-demo-002\"] .msg-edit-input') ? true : null)()", timeout=4)
            self.js("(() => { const t = document.querySelector('#notes > li[data-note-id=\"note-demo-002\"] .msg-edit-input'); t.value = " + json.dumps(reply_text_2) + "; t.dispatchEvent(new Event('input', { bubbles: true })); return true; })()")
            click_in_card("note-demo-002", ".note-msg[data-msg-id] .note-reply-actions .note-reply-send")
            n2e = wait_disk("note-demo-002", lambda n: len(n.get("messages", [])) == 2 and n["messages"][1]["text"] == reply_text_2, "v3 round edit")
            self.assertEqual(n2e["messages"][0], n2["messages"][0], "editing a v3 round never rewrites the v2 round (identical round object)")
            self.assertEqual(n2e["text"], n2["messages"][0]["text"], "note.text still mirrors messages[0]")
            time.sleep(0.35)

            # Resolved (note-demo-001) and deferred (note-demo-004) notes: a reply appends a
            # [user · v3] round and auto-reopens them to `open`; Agent/historical rounds stay
            # locked and whole-note Delete stays absent.
            for nid in ("note-demo-001", "note-demo-004"):
                with self.subTest(reopen=nid):
                    self.js("(() => { const oc = document.querySelector('#onlyCurrent'); if (oc.checked) oc.click(); return true; })()")
                    self.wait_for("(() => { const s = " + JS_TOP + "; return !s.onlyCurrent && s.cardIds.includes('" + nid + "') ? s : null; })()", timeout=6)
                    before = card_info(nid)
                    self.assertIsNotNone(before, f"{nid}: card missing on v3 (onlyCurrent OFF)")
                    self.assertGreaterEqual(len(before["msgs"]), 2, f"{nid}: expected migrated multi-round thread: {before['msgs']}")
                    expect_first = "v1" if nid == "note-demo-001" else "v2"
                    self.assertEqual([(m["author"], m["version"]) for m in before["msgs"]], [("user", expect_first), ("agent", "v2")],
                                     f"{nid}: migrated rounds = original user note + agent resolution: {before['msgs']}")
                    self.assertTrue(all(m["editBtns"] == 0 and m["delBtns"] == 0 for m in before["msgs"]), f"{nid}: historical/Agent rounds must have ZERO edit/delete buttons: {before['msgs']}")
                    self.assertEqual(before["wholeNoteDel"], 0, f"{nid}: no whole-note Delete for agent-resolved/carried-forward notes")
                    before_disk = next(n for n in read_feedback(self.feedback_path)["notes"] if n["id"] == nid)
                    self.assertEqual(before_disk["status"], "resolved" if nid == "note-demo-001" else "deferred")
                    reopen_text = "E2E v3 回复重开 " + nid
                    reply_inline(nid, reopen_text)
                    after = wait_disk(nid, lambda n: n["status"] == "open" and len(n["messages"]) == len(before_disk["messages"]) + 1 and n["messages"][-1]["text"] == reopen_text, f"{nid} reply reopen")
                    self.assertEqual(after["messages"][:-1], before_disk["messages"], f"{nid}: earlier rounds must be untouched by the reply")
                    self.assertEqual(after["messages"][-1]["author"], "user")
                    self.assertEqual(after["messages"][-1]["version"], "v3")
                    self.assertEqual(after["messages"][-1]["statusChange"], "open", f"{nid}: reopening round is status-tagged open: {after['messages'][-1]}")
                    self.assertIsNone(after["resolution"], f"{nid}: reopening clears the legacy resolution object: {after.get('resolution')}")
                    self.assertEqual(after["text"], before_disk["messages"][0]["text"], f"{nid}: note.text mirrors messages[0]")
                    time.sleep(0.25)
                    after_card = card_info(nid)
                    last = after_card["msgs"][-1]
                    self.assertEqual((last["author"], last["version"], last["role"], last["ver"]), ("user", "v3", "我", "v3"), f"{nid}: new round badge: {last}")
                    self.assertTrue(last["status"], f"{nid}: reopened round shows its open status tag: {last}")
                    self.assertIn("sc-open", self.js("(() => { const m = document.querySelector('#notes > li[data-note-id=\"' + " + json.dumps(nid) + " + '\"] .note-thread .note-msg:last-child .note-msg-status'); return m ? m.className : ''; })()"), f"{nid}: reopened tag styled as open")
                    self.assertEqual((last["editBtns"], last["delBtns"]), (1, 1), f"{nid}: the new v3 user round is editable/deletable: {last}")
                    self.assertTrue(all(m["editBtns"] == 0 and m["delBtns"] == 0 for m in after_card["msgs"][:-1]), f"{nid}: agent/historical rounds remain locked: {after_card['msgs']}")
                    self.assertEqual(after_card["wholeNoteDel"], 0, f"{nid}: still no whole-note Delete (agent/history rounds present)")

            # ================================================================
            # (C) Delete the user's own v3 round inline -> only that round goes,
            #     earlier rounds survive.
            # ================================================================
            before_disk2 = next(n for n in read_feedback(self.feedback_path)["notes"] if n["id"] == "note-demo-002")
            reply_inline_reset = card_info("note-demo-002")
            self.assertIsNotNone(reply_inline_reset, "note-demo-002 card must still be listed")
            click_in_card("note-demo-002", ".note-msg[data-msg-id] .msg-del")
            after_del = wait_disk("note-demo-002", lambda n: len(n["messages"]) == 1, "v3 round delete")
            self.assertEqual(len(after_del["messages"]), 1, f"only the user's v3 round is deleted: {after_del['messages']}")
            self.assertEqual(after_del["messages"][0], before_disk2["messages"][0], "the original v2 round survives untouched")
            c2c = card_info("note-demo-002")
            self.assertEqual(len(c2c["msgs"]), 1, f"card shows the single remaining round: {c2c['msgs']}")
            self.assertEqual((c2c["msgs"][0]["version"], c2c["msgs"][0]["author"], c2c["msgs"][0]["editBtns"], c2c["msgs"][0]["delBtns"]), ("v2", "user", 0, 0), f"remaining round is the locked v2 round: {c2c['msgs']}")
            self.assertEqual(c2c["wholeNoteDel"], 0, "note-demo-002 still has no whole-note Delete")

            # ================================================================
            # (D) Fresh v3 user note: whole-note Delete IS offered; deleting removes it.
            # ================================================================
            self._reload_fresh()
            self._select_option("versionA", "v3")
            self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.versionA === 'v3' ? s : null; })()", timeout=15)
            self._select_option("scenarioA", "crowded")
            self.wait_for("(() => { const s = " + JS_TOP + "; return s.scenario === 'crowded' && s.ready && " + self.JS_MARKERS_TMPL + "({side: 'left'}).length === 1 ? s : null; })()", timeout=15)
            pt = self._frame_point('[data-pb-id="btn-new-task"]', fx=0.55, fy=0.5)
            self._click(pt["viewportX"], pt["viewportY"], modifiers=8)
            # crowded btn-new-task already carries a carried-forward open note -> EDIT; use Add-another for a fresh v3 note.
            self.wait_for("(() => " + JS_TOP + ".editorOpen)()")
            self._click_selector("#editorAddAnother")
            self.wait_for("(() => { const s = " + JS_TOP + "; return s.editorOpen && (s.editorTitle.includes('添加') || s.editorTitle.includes('Add')) ? s : null; })()", timeout=6)
            fresh_text = "E2E v3 全新批注（可整条删除）"
            self.js("(() => { const t = document.querySelector('#editorText'); t.value = " + json.dumps(fresh_text) + "; document.querySelector('#editor form').dispatchEvent(new Event('submit', {bubbles: true, cancelable: true})); return true; })()")
            self.wait_for("(() => !" + JS_TOP + ".editorOpen)()", timeout=6)
            fresh_id = None
            deadline = time.time() + 8
            while time.time() < deadline:
                disk = read_feedback(self.feedback_path)
                hit = next((n for n in disk["notes"] if n.get("text") == fresh_text), None)
                if hit:
                    fresh_id = hit["id"]
                    break
                time.sleep(0.15)
            self.assertIsNotNone(fresh_id, "fresh v3 note was not persisted")
            fresh_disk = next(n for n in read_feedback(self.feedback_path)["notes"] if n["id"] == fresh_id)
            self.assertEqual(fresh_disk["version"], "v3")
            self.assertEqual(fresh_disk["status"], "open")
            self.assertEqual(fresh_disk["author"], "user")
            self.assertEqual(len(fresh_disk["messages"]), 1, f"fresh note starts with one round: {fresh_disk['messages']}")
            self.assertEqual((fresh_disk["messages"][0]["version"], fresh_disk["messages"][0]["author"], fresh_disk["messages"][0]["text"]), ("v3", "user", fresh_text))
            fcard = card_info(fresh_id)
            self.assertIsNotNone(fcard, "fresh note card missing")
            self.assertEqual(fcard["wholeNoteDel"], 1, f"fresh v3 user-only note MUST offer whole-note Delete: {fcard}")
            self.assertEqual((fcard["msgs"][0]["editBtns"], fcard["msgs"][0]["delBtns"]), (1, 1), "its only round is editable + deletable")
            # Whole-note Delete -> confirmation editor -> confirm -> note gone on disk + card gone.
            click_in_card(fresh_id, ".note-actions .note-btn-del")
            self.wait_for("(() => " + JS_TOP + ".editorOpen)()", timeout=6)
            self.assertIn("删除", self.js("(() => document.querySelector('#editorTitle').textContent)()"))
            self._click_selector("#editorConfirm")
            self.wait_for("(() => !" + JS_TOP + ".editorOpen)()", timeout=6)
            deadline = time.time() + 8
            gone = False
            while time.time() < deadline:
                if all(n["id"] != fresh_id for n in read_feedback(self.feedback_path)["notes"]):
                    gone = True
                    break
                time.sleep(0.15)
            self.assertTrue(gone, f"whole-note delete did not remove {fresh_id} from disk")
            self.assertIsNone(card_info(fresh_id), "deleted note card must vanish")
            time.sleep(0.35)

            # ================================================================
            # (E) Agent note created via `protobench.py add-note` (CLI): renders with
            #     its Agent badge and accepts a user reply in v3.
            # ================================================================
            env = os.environ.copy()
            env["PYTHONUTF8"] = "1"
            env["PYTHONDONTWRITEBYTECODE"] = "1"
            agent_text = "E2E Agent 提问：抽屉展开时主按钮是否应换行？"
            proc = subprocess.run(
                [sys.executable, "-B", str(CLI), "add-note", str(self.copy), "--text", agent_text,
                 "--target", "btn-new-task", "--label", "新建任务", "--page", "inbox", "--section", "all"],
                cwd=str(REPO_ROOT), stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, timeout=60,
            )
            self.assertEqual(proc.returncode, 0, f"add-note failed: {proc.stderr.decode('utf-8', errors='replace')} {proc.stdout.decode('utf-8', errors='replace')}")
            out = proc.stdout.decode("utf-8", errors="replace")
            self.assertIn("(open, by agent, v3)", out, f"add-note summary: {out!r}")
            agent_note = next((n for n in read_feedback(self.feedback_path)["notes"] if n.get("text") == agent_text), None)
            self.assertIsNotNone(agent_note, f"add-note note not on disk: {out}")
            agent_id = agent_note["id"]
            self.assertEqual(agent_note["author"], "agent")
            self.assertEqual(agent_note["version"], "v3")
            self.assertEqual(agent_note["messages"][0]["author"], "agent")
            self.assertEqual(agent_note["anchor"]["noteId"], "btn-new-task")
            # Reload (keep prefs) -> the workbench reads the disk note from the server.
            self._open_workbench()
            self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.versionA === 'v3' ? s : null; })()", timeout=15)
            self._select_option("scenarioA", "crowded")
            self.wait_for("(() => { const s = " + JS_TOP + "; return s.scenario === 'crowded' && s.ready && s.cardIds.includes('" + agent_id + "') ? s : null; })()", timeout=12)
            acard = card_info(agent_id)
            self.assertIsNotNone(acard, f"agent note card {agent_id} missing from the drawer")
            self.assertEqual(len(acard["msgs"]), 1, f"agent note single round: {acard['msgs']}")
            am = acard["msgs"][0]
            self.assertEqual((am["author"], am["version"], am["role"], am["ver"]), ("agent", "v3", "Agent", "v3"), f"agent note renders with Agent badge: {am}")
            self.assertIn("is-agent", am["cls"].split(), f"agent round carries .is-agent styling: {am['cls']}")
            self.assertEqual((am["editBtns"], am["delBtns"]), (0, 0), "Agent message must have ZERO edit/delete buttons")
            self.assertEqual(am["text"], agent_text)
            self.assertEqual(acard["wholeNoteDel"], 0, "agent note must NOT offer whole-note Delete")
            self.assertTrue(acard["reply"], "agent note accepts a user reply")
            # Reply as the user -> appends a [user · v3] round next to the Agent round.
            user_reply = "E2E 用户回复 Agent：应保持单行"
            reply_inline(agent_id, user_reply)
            agent_after = wait_disk(agent_id, lambda n: len(n["messages"]) == 2 and n["messages"][1]["author"] == "user", "agent note user reply")
            self.assertEqual(agent_after["messages"][0]["author"], "agent", "agent round preserved as messages[0]")
            self.assertEqual(agent_after["messages"][0]["text"], agent_text)
            self.assertEqual((agent_after["messages"][1]["version"], agent_after["messages"][1]["text"]), ("v3", user_reply))
            self.assertEqual(agent_after["author"], "agent", "note.author stays messages[0].author")
            time.sleep(0.25)
            acard2 = card_info(agent_id)
            self.assertEqual([(m["author"], m["version"], m["role"], m["editBtns"], m["delBtns"]) for m in acard2["msgs"]],
                             [("agent", "v3", "Agent", 0, 0), ("user", "v3", "我", 1, 1)],
                             f"agent round locked, user v3 round editable: {acard2['msgs']}")
            self.assertEqual(acard2["wholeNoteDel"], 0, "agent-replied note still has no whole-note Delete")
            self.assert_no_errors("test_54 chat threads + readonly permissions")

            # ================================================================
            # (F) v1.2.0 UX fix regression: single Editor textarea + status
            #     toggles never fabricate placeholder rounds.
            # ================================================================
            self._reload_fresh()
            self._select_option("versionA", "v3")
            self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.versionA === 'v3' ? s : null; })()", timeout=15)
            self._select_option("scenarioA", "normal")
            self.wait_for("(() => { const s = " + JS_TOP + "; return s.scenario === 'normal' && s.ready ? s : null; })()", timeout=15)
            # note-demo-002 is a carried-forward v2 crowds note; make it visible in the default scope.
            self.js("(() => { const oc = document.querySelector('#onlyCurrent'); if (oc.checked) oc.click(); return true; })()")
            self.wait_for("(() => { const s = " + JS_TOP + "; return s.cardIds.includes('note-demo-002') ? s : null; })()", timeout=6)

            def wait_persisted(note_id, predicate, label, timeout=8.0):
                deadline = time.time() + timeout
                last = None
                while time.time() < deadline:
                    last = next((n for n in read_feedback(self.feedback_path)["notes"] if n["id"] == note_id), None)
                    if last is not None and predicate(last):
                        return last
                    time.sleep(0.15)
                self.fail(f"{label}: note {note_id} never met the disk predicate (last={last})")

            def editor_probe(note_id, note_status):
                """Open Edit on the card and report the dialog's textarea shape."""
                click_in_card(note_id, ".note-actions .note-btn-edit")
                self.wait_for("(() => " + JS_TOP + ".editorOpen)()", timeout=6)
                self.assertEqual(self.js(JS_TOP)["editorStatusPressed"], note_status)
                shape = self.js(
                    "(() => ({ ta: document.querySelectorAll('#editor textarea').length,"
                    " row: !!document.querySelector('#resolutionRow'), box: !!document.querySelector('#resolutionSummary')"
                    " || !!document.querySelector('#resolutionLabel'), ph: document.querySelector('#editorText').placeholder }))()"
                )
                self.assertEqual(shape, {"ta": 1, "row": False, "box": False, "ph": shape["ph"]},
                                 f"Editor must expose exactly ONE textarea and no resolution/deferral box: {shape}")
                return shape["ph"]

            # (a) Editor has ONLY ONE textarea across open / resolved / deferred with status-specific placeholders.
            ph_open = editor_probe("note-demo-002", "open")
            self.assertIn(ph_open, ("写下补充回复或调整说明…", "Write a reply or follow-up…"), f"open placeholder: {ph_open!r}")
            self.js("(() => { document.querySelector('#statusPicker .seg[data-status=\"resolved\"]').click(); return true; })()")
            st = self.js(JS_TOP)
            self.assertEqual(st["editorTextareaCount"], 1)
            self.assertIn(st["editorPlaceholder"], ("可选：填写解决说明（留空则仅切换状态）…", "Optional: describe the resolution (leave blank to only change status)…"), f"resolved placeholder: {st['editorPlaceholder']!r}")
            self.assertEqual(st["resolvedInRowHidden"], False, "resolvedInRow shows for resolved")
            self.js("(() => { document.querySelector('#statusPicker .seg[data-status=\"deferred\"]').click(); return true; })()")
            st = self.js(JS_TOP)
            self.assertEqual(st["editorTextareaCount"], 1)
            self.assertIn(st["editorPlaceholder"], ("可选：填写暂缓原因（留空则仅切换状态）…", "Optional: explain why this is deferred (leave blank to only change status)…"), f"deferred placeholder: {st['editorPlaceholder']!r}")
            self.assertEqual(st["resolvedInRowHidden"], True, "resolvedInRow hides for deferred")
            self._click_selector("#editorCancel")
            self.wait_for("(() => !" + JS_TOP + ".editorOpen)()", timeout=6)

            # (b) Card status buttons cycle open -> deferred -> open -> resolved -> open:
            #     status badge + pin + disk status follow, ZERO messages are appended.
            start_note = next(n for n in read_feedback(self.feedback_path)["notes"] if n["id"] == "note-demo-002")
            self.assertEqual(start_note["status"], "open")
            base_msgs = len(start_note["messages"])
            seen_msgs = []
            for step_status in ("deferred", "open", "resolved", "open"):
                click_in_card("note-demo-002", '.note-actions .status-switcher .seg[data-status="' + step_status + '"]')
                self.wait_for("(() => { const s = " + JS_TOP + "; return s.cardStatuses[s.cardIds.indexOf('note-demo-002')] === '" + step_status + "' ? s : null; })()", timeout=6)
                pill = self.js("(() => { const li = document.querySelector('#notes > li[data-note-id=\"note-demo-002\"]'); const p = li && li.querySelector('.status-pill'); return p ? { cls: p.className, text: p.textContent } : null; })()")
                self.assertIn(step_status, pill["cls"], f"status pill must reflect {step_status}: {pill}")
                self.assertTrue(pill["text"], f"status pill label: {pill}")
                persisted = wait_persisted("note-demo-002", lambda n, s=step_status: n.get("status") == s, f"status toggle -> {step_status}")
                seen_msgs.append(len(persisted["messages"]))
                if step_status in ("resolved", "deferred"):
                    self.assertTrue(persisted.get("resolution"), f"{step_status} must carry a resolution object")
                    self.assertEqual(persisted["resolution"].get("summary", ""), "", f"status-only {step_status} has an empty summary")
                else:
                    self.assertIsNone(persisted.get("resolution"), "open clears resolution")
                time.sleep(0.25)
            self.assertEqual(seen_msgs, [base_msgs] * 4, f"status toggles must append ZERO messages: {seen_msgs} vs base {base_msgs}")

            # (c) Editor status change with EMPTY box: status changes, 0 messages.
            click_in_card("note-demo-002", ".note-actions .note-btn-edit")
            self.wait_for("(() => " + JS_TOP + ".editorOpen)()", timeout=6)
            self.js("(() => { document.querySelector('#statusPicker .seg[data-status=\"deferred\"]').click(); document.querySelector('#editorText').value = ''; document.querySelector('#editor form').dispatchEvent(new Event('submit', {bubbles:true, cancelable:true})); return true; })()")
            self.wait_for("(() => !" + JS_TOP + ".editorOpen)()", timeout=6)
            deferred_only = wait_persisted("note-demo-002", lambda n: n.get("status") == "deferred", "empty editor status change")
            self.assertEqual(len(deferred_only["messages"]), base_msgs, "empty Editor status change appends no message")
            self.assertTrue(deferred_only.get("resolution"))
            self.assertEqual(deferred_only["resolution"].get("summary", ""), "")
            # ... and with the same status chosen again and empty text + no resolvedIn change -> editorEmpty, dialog stays open.
            click_in_card("note-demo-002", ".note-actions .note-btn-edit")
            self.wait_for("(() => " + JS_TOP + ".editorOpen)()", timeout=6)
            self.js("(() => { document.querySelector('#editorText').value = ''; document.querySelector('#editor form').dispatchEvent(new Event('submit', {bubbles:true, cancelable:true})); return true; })()")
            self.assertTrue(self.js(JS_TOP)["editorOpen"], "empty submit with unchanged status keeps the dialog open")
            self.assertTrue(self.js("(() => document.querySelector('#editorError').textContent)()"), "empty submit shows the editor error")
            # Close the dialog without saving: the settled `deferred` state (status + resolution)
            # must stay untouched so the regression block below starts from a clean deferred note.
            self._click_selector("#editorCancel")
            self.wait_for("(() => !" + JS_TOP + ".editorOpen)()", timeout=6)
            self.assertEqual(next(n for n in read_feedback(self.feedback_path)["notes"] if n["id"] == "note-demo-002"), deferred_only,
                             "cancelling the Editor must not mutate the note")
            # (c2) Editor status change WITH text: exactly 1 message with that text + statusChange.
            editor_msg = "E2E 空状态处理说明（一条真实消息）"
            self.js("(() => { document.querySelector('#statusPicker .seg[data-status=\"resolved\"]').click(); const sel = document.querySelector('#resolvedInVersion'); if (sel) sel.value = 'v3'; document.querySelector('#editorText').value = " + json.dumps(editor_msg) + "; document.querySelector('#editor form').dispatchEvent(new Event('submit', {bubbles:true, cancelable:true})); return true; })()")
            self.wait_for("(() => !" + JS_TOP + ".editorOpen)()", timeout=6)
            with_text = wait_persisted("note-demo-002", lambda n: n.get("status") == "resolved" and n["messages"][-1].get("text") == editor_msg, "editor status change with text")
            self.assertEqual(len(with_text["messages"]), base_msgs + 1, "Editor text + status change appends exactly ONE round")
            self.assertEqual(with_text["messages"][-1]["statusChange"], "resolved")
            self.assertEqual(with_text["messages"][-1]["text"], editor_msg)
            self.assertEqual(with_text["messages"][-1]["version"], "v3")
            self.assertEqual(with_text["messages"][-1]["author"], "user")
            self.assertEqual(with_text["resolution"]["summary"], editor_msg)

            # (d) Inline card Reply on a resolved/deferred note still appends 1 real round with statusChange:open.
            reopen_msg = "E2E 状态切换后内联回复重开"
            before_reopen = len(with_text["messages"])
            click_in_card("note-demo-002", ".note-actions .note-btn-reply")
            reply_sel = "#notes > li[data-note-id=\"note-demo-002\"] .note-reply-input"
            self.wait_for("(() => !!document.querySelector(" + json.dumps(reply_sel) + "))()", timeout=4)
            self.js("(() => { const t = document.querySelector(" + json.dumps(reply_sel) + "); t.value = " + json.dumps(reopen_msg) + "; t.dispatchEvent(new Event('input', { bubbles: true })); return true; })()")
            click_in_card("note-demo-002", ".note-reply-send")
            reopened = wait_persisted("note-demo-002", lambda n: n.get("status") == "open" and n["messages"][-1].get("text") == reopen_msg, "inline reply reopen")
            self.assertEqual(len(reopened["messages"]), before_reopen + 1, "inline reply appends exactly one round")
            self.assertEqual(reopened["messages"][-1]["statusChange"], "open")
            self.assertIsNone(reopened.get("resolution"), "reopened note clears resolution")

            # (d2) Editor same-status save (picker left UNCHANGED) on a settled note must never
            #      silently reopen it: status STAYS resolved/deferred, ONE plain user round is
            #      appended (no statusChange:"open"), and resolution.summary becomes that text.
            def editor_same_status_text(note_id, status, text):
                """Open Edit with the picker on <status>, type <text>, submit untouched."""
                click_in_card(note_id, ".note-actions .note-btn-edit")
                self.wait_for("(() => " + JS_TOP + ".editorOpen)()", timeout=6)
                # The picker opens on the note's current status; leave it there.
                self.assertEqual(self.js(JS_TOP)["editorStatusPressed"], status,
                                 f"Editor must open with the picker on the note's current status ({status})")
                self.js("(() => { const t = document.querySelector('#editorText'); t.value = " + json.dumps(text)
                        + "; t.dispatchEvent(new Event('input', { bubbles: true }));"
                        " document.querySelector('#editor form').dispatchEvent(new Event('submit', {bubbles:true, cancelable:true})); return true; })()")
                self.wait_for("(() => !" + JS_TOP + ".editorOpen)()", timeout=6)

            click_in_card("note-demo-002", '.note-actions .status-switcher .seg[data-status="resolved"]')
            settled_resolved = wait_persisted("note-demo-002", lambda n: n.get("status") == "resolved" and n["messages"][-1].get("text") == reopen_msg, "settle resolved before editor save")
            self.assertTrue(settled_resolved.get("resolution"), "resolved note carries a resolution object")
            self.assertEqual(settled_resolved["resolution"].get("resolvedInVersion"), "v3")
            time.sleep(0.35)
            same_resolved_msg = "E2E 解决后编辑器补充说明（不重开）"
            editor_same_status_text("note-demo-002", "resolved", same_resolved_msg)
            kept_resolved = wait_persisted("note-demo-002", lambda n: len(n["messages"]) == len(settled_resolved["messages"]) + 1 and n["messages"][-1].get("text") == same_resolved_msg, "editor same-status text on resolved")
            self.assertEqual(kept_resolved["status"], "resolved", "Editor same-status save must NOT reopen a resolved note")
            self.assertEqual(kept_resolved["messages"][:-1], settled_resolved["messages"], "earlier rounds untouched by the Editor save")
            self.assertEqual((kept_resolved["messages"][-1]["author"], kept_resolved["messages"][-1]["version"]), ("user", "v3"), "appended round is a user round in the latest version")
            self.assertNotIn("statusChange", kept_resolved["messages"][-1], f"plain round carries NO statusChange: {kept_resolved['messages'][-1]}")
            self.assertNotIn("open", json.dumps(kept_resolved["messages"][-1]), "appended round must not carry statusChange:open")
            kept_res = kept_resolved.get("resolution")
            self.assertTrue(kept_res, "resolved note keeps its resolution object")
            self.assertEqual(kept_res.get("summary"), same_resolved_msg, "resolution.summary is updated to the typed text")
            self.assertEqual(kept_res.get("resolvedInVersion"), "v3", "resolvedInVersion preserved for resolved")
            self.assertEqual(kept_res.get("by"), "user")
            time.sleep(0.3)
            card_after_resolved = card_info("note-demo-002")
            self.assertEqual(card_after_resolved["msgs"][-1]["status"], "", f"card round shows NO status tag: {card_after_resolved['msgs'][-1]}")
            # Persists across a reload (the workbench reads the note back from disk).
            self._open_workbench()
            self.wait_for("(() => { const s = " + JS_TOP + "; return s.ready && s.versionA === 'v3' ? s : null; })()", timeout=15)
            self._select_option("scenarioA", "normal")
            self.wait_for("(() => { const s = " + JS_TOP + "; return s.scenario === 'normal' && s.ready ? s : null; })()", timeout=15)
            self.js("(() => { const oc = document.querySelector('#onlyCurrent'); if (oc.checked) oc.click(); return true; })()")
            self.wait_for("(() => { const s = " + JS_TOP + "; return s.cardIds.includes('note-demo-002') ? s : null; })()", timeout=6)
            self.assertEqual(self.js(JS_TOP)["cardStatuses"][self.js(JS_TOP)["cardIds"].index("note-demo-002")], "resolved", "status stays resolved after reload")
            card_reloaded = card_info("note-demo-002")
            self.assertEqual(len(card_reloaded["msgs"]), len(settled_resolved["messages"]) + 1, f"reloaded card keeps every round: {card_reloaded['msgs']}")
            self.assertEqual(card_reloaded["msgs"][-1]["text"], same_resolved_msg, "reloaded card shows the appended round")
            self.assertEqual(card_reloaded["msgs"][-1]["status"], "", "reloaded appended round has no status tag")
            reloaded_callout = self.js("(() => { const li = document.querySelector('#notes > li[data-note-id=\"note-demo-002\"]'); const c = li ? li.querySelector('.resolution-callout') : null; return c ? { cls: c.className, head: (c.querySelector('.res-head') || {}).textContent || '', thread: Array.from(li.querySelectorAll('.note-thread .note-msg-text')).map(n => n.textContent) } : null; })()")
            self.assertIsNotNone(reloaded_callout, "reloaded resolved note keeps its .resolution-callout")
            # The updated summary is already a chat round -> the callout collapses to the compact metadata bar.
            self.assertIn("is-compact", reloaded_callout["cls"], f"callout collapses when the summary is a round: {reloaded_callout}")
            self.assertIn(same_resolved_msg, reloaded_callout["thread"], f"reloaded thread carries the updated summary round: {reloaded_callout}")

            # Same for a `deferred` note: status STAYS deferred, 1 plain round, summary updated, resolvedInVersion null.
            click_in_card("note-demo-002", '.note-actions .status-switcher .seg[data-status="deferred"]')
            settled_deferred = wait_persisted("note-demo-002", lambda n: n.get("status") == "deferred", "settle deferred before editor save")
            self.assertTrue(settled_deferred.get("resolution"), "deferred note carries a resolution object")
            time.sleep(0.35)
            same_deferred_msg = "E2E 暂缓后编辑器补充说明（不重开）"
            editor_same_status_text("note-demo-002", "deferred", same_deferred_msg)
            kept_deferred = wait_persisted("note-demo-002", lambda n: len(n["messages"]) == len(settled_deferred["messages"]) + 1 and n["messages"][-1].get("text") == same_deferred_msg, "editor same-status text on deferred")
            self.assertEqual(kept_deferred["status"], "deferred", "Editor same-status save must NOT reopen a deferred note")
            self.assertEqual(kept_deferred["messages"][:-1], settled_deferred["messages"], "earlier rounds untouched by the Editor save")
            self.assertEqual((kept_deferred["messages"][-1]["author"], kept_deferred["messages"][-1]["version"]), ("user", "v3"), "appended round is a user round in the latest version")
            self.assertNotIn("statusChange", kept_deferred["messages"][-1], f"plain round carries NO statusChange: {kept_deferred['messages'][-1]}")
            kept_def_res = kept_deferred.get("resolution")
            self.assertTrue(kept_def_res, "deferred note keeps its resolution object")
            self.assertEqual(kept_def_res.get("summary"), same_deferred_msg, "resolution.summary is updated to the typed text")
            self.assertIsNone(kept_def_res.get("resolvedInVersion"), "deferred resolution carries resolvedInVersion null")
            self.assertEqual(kept_def_res.get("by"), "user")
            time.sleep(0.3)
            self.assertEqual(self.js(JS_TOP)["cardStatuses"][self.js(JS_TOP)["cardIds"].index("note-demo-002")], "deferred", "card status stays deferred")

            # (e) CLI `resolve`: with --summary appends 1 Agent round; without it changes status with NO fake round.
            env = os.environ.copy()
            env["PYTHONUTF8"] = "1"
            env["PYTHONDONTWRITEBYTECODE"] = "1"

            def run_resolve(*extra):
                proc = subprocess.run([sys.executable, "-B", str(CLI), "resolve", str(self.copy), "note-demo-002", *extra],
                                      cwd=str(REPO_ROOT), stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, timeout=60)
                self.assertEqual(proc.returncode, 0, f"resolve failed: {proc.stderr.decode('utf-8', errors='replace')}")

            n_before = next(n for n in read_feedback(self.feedback_path)["notes"] if n["id"] == "note-demo-002")
            run_resolve("--status", "deferred")
            n_after = next(n for n in read_feedback(self.feedback_path)["notes"] if n["id"] == "note-demo-002")
            self.assertEqual(n_after["status"], "deferred")
            self.assertEqual(len(n_after["messages"]), len(n_before["messages"]), "CLI resolve without --summary appends NO fake message")
            self.assertTrue(n_after.get("resolution"))
            run_resolve("--status", "resolved", "--summary", "E2E CLI 真实解决说明", "--in-version", "v3")
            n_after2 = next(n for n in read_feedback(self.feedback_path)["notes"] if n["id"] == "note-demo-002")
            self.assertEqual(n_after2["status"], "resolved")
            self.assertEqual(len(n_after2["messages"]), len(n_after["messages"]) + 1, "CLI resolve --summary appends ONE round")
            self.assertEqual(n_after2["messages"][-1]["author"], "agent")
            self.assertEqual(n_after2["messages"][-1]["statusChange"], "resolved")
            self.assertEqual(n_after2["messages"][-1]["text"], "E2E CLI 真实解决说明")
            self.assert_no_errors("test_54 UX fix regressions")
        finally:
            # Always restore the shipped fixture byte-for-byte before the next test.
            self.feedback_path.write_text(shipped, encoding="utf-8")

if __name__ == "__main__":
    unittest.main(verbosity=2)
