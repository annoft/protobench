# -*- coding: utf-8 -*-
"""Automated CLI tests for protobench (pure stdlib unittest, zero pip deps).

Covers:
  1. Shell immutability & parity for examples/task-pulse
  2. init (fresh dir, valid config, digest, empty feedback, no feedback.md, overwrite refusal)
  3. upgrade-shell (refreshes shell only; config/versions/feedback preserved)
  4. digest (exact match on examples/task-pulse; --write updates config)
  5. notes / resolve state machine / export-md (stdout default; --out writes; never feedback.md)
  6. serve HTTP API on an ephemeral port (health, feedback GET/POST, Origin block,
     path traversal block, legacy array upgrade, feedback.md never created)
  7. clean (guardrail refusal, --dry-run, --keep-feedback .json/.md, --yes removal)
  8. screenshot (CDP audit, blank pages, per-version scenarios, fallback)
  9. handoff (decision packet stdout/--out/--json, --approved, --write-config,
     zero-file stdout mode, approved-only --screenshots)

Run:  python -m unittest tests.test_cli -v   (or discover -s tests)
"""
from __future__ import annotations

import base64
import io
import json
import os
import re
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock
import urllib.error
import urllib.request
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
CLI = REPO_ROOT / "protobench.py"
SKILL_DIR = REPO_ROOT / "skills" / "protobench"
SHELL_DIR = SKILL_DIR / "assets" / "shell"
SCRIPTS_DIR = SKILL_DIR / "scripts"
EXAMPLE = REPO_ROOT / "examples" / "task-pulse"

SHELL_FILES = (
    "index.html",
    "workbench.css",
    "workbench.js",
    "bridge.js",
    "snapshots.js",
    "serve.py",
)
SHELL_MARKER = '<meta name="protobench-shell" content="protobench-v1">'

if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import protobench as pb  # noqa: E402


def run_cli(*args, cwd=None, timeout=60, env_extra=None):
    """Run the root wrapper `python protobench.py ...` and capture output."""
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    if env_extra:
        env.update(env_extra)
    proc = subprocess.run(
        [sys.executable, str(CLI), *[str(a) for a in args]],
        cwd=str(cwd or REPO_ROOT),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=timeout,
        env=env,
    )
    return (
        proc.returncode,
        proc.stdout.decode("utf-8", errors="replace"),
        proc.stderr.decode("utf-8", errors="replace"),
    )


def parse_config(path: Path) -> dict:
    """Read protobench.config.js without executing JS: strip the assignment.

    Trailing statements after the closing ``};`` (e.g. a declarative
    ``window.ProtobenchLocales = ...;`` block) are ignored by being
    pre-stripped; the JSON object itself is still pure JSON.
    """
    text = path.read_text(encoding="utf-8")
    marker = "window.ProtobenchConfig = "
    idx = text.index(marker) + len(marker)
    body = text[idx:]
    # Walk the JSON object literal so trailing statements don't break loads.
    decoder = json.JSONDecoder()
    while body[:1].isspace():
        body = body[1:]
    obj, _end = decoder.raw_decode(body)
    if isinstance(obj, dict):
        return obj
    # Fallback: legacy behaviour (strip final semicolon only).
    body = body.rstrip()
    if body.endswith(";"):
        body = body[:-1]
    return json.loads(body)


def read_feedback(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def pick_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def http_json(url: str, method="GET", body=None, headers=None, timeout=8.0):
    data = None
    hdrs = dict(headers or {})
    if body is not None:
        if isinstance(body, (dict, list)):
            data = json.dumps(body).encode("utf-8")
            hdrs.setdefault("Content-Type", "application/json")
        else:
            data = body if isinstance(body, bytes) else str(body).encode("utf-8")
    req = urllib.request.Request(url, data=data, method=method, headers=hdrs)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            return resp.status, json.loads(raw.decode("utf-8")) if raw else None
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        try:
            payload = json.loads(raw.decode("utf-8")) if raw else None
        except ValueError:
            payload = raw.decode("utf-8", errors="replace")
        return exc.code, payload


def http_raw(url: str, timeout=8.0):
    req = urllib.request.Request(url, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()


def raw_http(port: int, method: str, path: str, headers=None, body: bytes = b"", timeout=8.0):
    """Send a hand-built HTTP/1.1 request so the Host header can be spoofed.

    urllib always derives ``Host`` from the URL, so DNS-rebinding checks need a
    raw socket. Returns ``(status, headers_lower_dict, body_bytes)``.
    """
    hdrs = {"Host": f"127.0.0.1:{port}", "Connection": "close"}
    hdrs.update(headers or {})
    if body:
        hdrs.setdefault("Content-Length", str(len(body)))
    lines = [f"{method} {path} HTTP/1.1"] + [f"{k}: {v}" for k, v in hdrs.items()]
    payload = ("\r\n".join(lines) + "\r\n\r\n").encode("latin-1") + body
    with socket.create_connection(("127.0.0.1", port), timeout=timeout) as sock:
        sock.settimeout(timeout)
        sock.sendall(payload)
        chunks = []
        while True:
            try:
                chunk = sock.recv(65536)
            except socket.timeout:
                break
            if not chunk:
                break
            chunks.append(chunk)
    raw = b"".join(chunks)
    head, _, rest = raw.partition(b"\r\n\r\n")
    head_lines = head.decode("latin-1", errors="replace").split("\r\n")
    status = 0
    if head_lines and head_lines[0].startswith("HTTP/"):
        try:
            status = int(head_lines[0].split(" ", 2)[1])
        except (IndexError, ValueError):
            status = 0
    resp_headers = {}
    for line in head_lines[1:]:
        if ":" in line:
            k, v = line.split(":", 1)
            resp_headers[k.strip().lower()] = v.strip()
    return status, resp_headers, rest


def wait_for_http(url: str, proc: subprocess.Popen, timeout: float = 15.0):
    """Poll ``url`` until it answers 200 or ``proc`` dies; return the JSON body."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        if proc.poll() is not None:
            out, err = proc.communicate(timeout=5)
            raise AssertionError(f"server exited early: {out!r} {err!r}")
        try:
            status, body = http_json(url, timeout=1.0)
            if status == 200:
                return body
        except Exception:
            time.sleep(0.1)
    raise AssertionError(f"server did not become ready at {url}")


# ---------------------------------------------------------------------------
# 1. Shell immutability & parity
# ---------------------------------------------------------------------------
class ShellParityTests(unittest.TestCase):
    def test_all_six_shell_files_exist_in_example(self):
        for name in SHELL_FILES:
            self.assertTrue((EXAMPLE / name).is_file(), f"missing shell file in example: {name}")

    def test_shell_files_byte_identical_to_skill_assets(self):
        for name in SHELL_FILES:
            asset = (SHELL_DIR / name).read_bytes()
            copy = (EXAMPLE / name).read_bytes()
            self.assertEqual(asset, copy, f"shell file drifted from skills assets: {name}")

    def test_shell_files_are_not_editable_by_config(self):
        # The guardrail marker must survive in the example shell.
        self.assertIn(SHELL_MARKER, (EXAMPLE / "index.html").read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# 1b. v1.2.0 version parity between serve.py and the CLI implementation
# ---------------------------------------------------------------------------
def _load_standalone_serve_py():
    """Import ``skills/protobench/assets/shell/serve.py`` as a module.

    The module is safe to import: its file paths default to the skill assets
    dir and it only binds a port inside ``main()``.
    """
    import importlib.util

    spec = importlib.util.spec_from_file_location("pb_standalone_serve_py", SHELL_DIR / "serve.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class VersionParityTests(unittest.TestCase):
    """serve.py and protobench.py must advertise the same tool version."""

    def test_serve_version_matches_protobench_version(self):
        serve = _load_standalone_serve_py()
        self.assertEqual(serve.VERSION, pb.__version__,
                         "serve.py VERSION drifted from protobench.py __version__")
        self.assertEqual(pb.__version__, "1.2.1")
        self.assertEqual(serve.VERSION, "1.2.1")

    def test_health_docstrings_document_the_same_version(self):
        serve_src = (SHELL_DIR / "serve.py").read_text(encoding="utf-8")
        cli_src = (SCRIPTS_DIR / "protobench.py").read_text(encoding="utf-8")
        self.assertIn(f'"version": "{pb.__version__}"', serve_src,
                      "serve.py /api/health docstring must document the current version")
        self.assertIn(f'"version": "{pb.__version__}"', cli_src,
                      "protobench.py /api/health docstring must document the current version")
        # The stale 1.0.0/1.1.0 tuple must be gone from serve.py's health line.
        self.assertNotIn('"version": "1.0.0"', serve_src)
        self.assertNotIn('VERSION = "1.0.0"', serve_src)


class ResolvedStateNormalizationTests(unittest.TestCase):
    """resolution.resolvedState keeps page/section AND custom interactive keys."""

    CUSTOM_STATE = {
        "page": "board", "section": "release",
        "drawerOpen": True, "selectedId": "task-3", "filter": "todo",
        "loggedIn": False, "searchQuery": "退款",
    }

    def _raw(self, resolved_state=None, note_state=None, **res_extra):
        resolution = {
            "summary": "已修复", "resolvedInVersion": "v2",
            "resolvedAt": "2026-01-02T00:00:00.000Z", "by": "agent",
        }
        if resolved_state is not None:
            resolution["resolvedState"] = resolved_state
        resolution.update(res_extra)
        return {
            "schemaVersion": 2, "projectId": "norm-proto",
            "notes": [{
                "id": "note-custom", "status": "resolved",
                "createdAt": "2026-01-01T00:00:00.000Z", "updatedAt": "2026-01-02T00:00:00.000Z",
                "version": "v1", "scenario": "normal", "scene": "s",
                "state": note_state or {"page": "inbox", "section": "all", "drawerOpen": True},
                "anchor": {"noteId": "btn", "tag": "button"},
                "text": "自定义状态批注", "resolution": resolution,
            }],
        }

    def test_protobench_normalize_feedback_preserves_custom_resolved_state_keys(self):
        out = pb.normalize_feedback(self._raw(self.CUSTOM_STATE))
        res = out["notes"][0]["resolution"]
        self.assertEqual(res["resolvedState"], self.CUSTOM_STATE,
                         "protobench.normalize_feedback must keep every valid resolvedState key")

    def test_protobench_normalize_feedback_strips_forbidden_and_bounds_state(self):
        dirty = {
            "page": "board", "drawerOpen": True,
            "__proto__": {"polluted": True}, "constructor": "evil", "prototype": [1],
            "nested": {"a": {"b": {"c": {"d": {"e": {"f": "too deep"}}}}}},
            "big": "x" * 5000, "list": list(range(100)),
        }
        out = pb.normalize_feedback(self._raw(dirty))
        state = out["notes"][0]["resolution"]["resolvedState"]
        self.assertEqual(state["page"], "board")
        self.assertIs(state["drawerOpen"], True)
        for bad in ("__proto__", "constructor", "prototype"):
            self.assertNotIn(bad, state)
        self.assertLessEqual(len(state["big"]), 4000)
        self.assertLessEqual(len(state["list"]), 64)
        # depth-bounded: the 6-level nested chain is cut off before depth 6
        self.assertNotIn("f", json.dumps(state))
        # JSON-serializable plain data only
        self.assertEqual(json.loads(json.dumps(state)), state)

    def test_protobench_normalize_feedback_keeps_only_custom_keys_without_page(self):
        out = pb.normalize_feedback(self._raw({"loggedIn": False, "drawerOpen": True}))
        self.assertEqual(out["notes"][0]["resolution"]["resolvedState"],
                         {"loggedIn": False, "drawerOpen": True})
        # an empty / non-dict resolvedState is omitted entirely
        for empty in ({}, [], "board", None, {"__proto__": 1, "constructor": 2}, {"x": float("nan")}):
            with self.subTest(resolvedState=empty):
                out = pb.normalize_feedback(self._raw(empty))
                self.assertNotIn("resolvedState", out["notes"][0]["resolution"])

    def test_serve_normalize_feedback_preserves_custom_resolved_state_keys(self):
        serve = _load_standalone_serve_py()
        out = serve.normalize_feedback(self._raw(self.CUSTOM_STATE))
        res = out["notes"][0]["resolution"]
        self.assertEqual(res["resolvedState"], self.CUSTOM_STATE,
                         "serve.py normalize_feedback must keep every valid resolvedState key")
        # forbidden keys stripped, depth/size bounded
        dirty = {
            "page": "settings", "section": "shortcuts", "selectedId": "task-9",
            "__proto__": {"polluted": True}, "constructor": "evil",
            "deep": {"a": {"b": {"c": {"d": {"e": {"f": {"g": {"h": "too-deep-marker"}}}}}}}},
        }
        state = serve.normalize_feedback(self._raw(dirty))["notes"][0]["resolution"]["resolvedState"]
        self.assertEqual(state["page"], "settings")
        self.assertEqual(state["section"], "shortcuts")
        self.assertEqual(state["selectedId"], "task-9")
        self.assertNotIn("__proto__", state)
        self.assertNotIn("constructor", state)
        self.assertNotIn("too-deep-marker", json.dumps(state))

    def test_serve_clean_resolution_accepts_legacy_resolved_route(self):
        serve = _load_standalone_serve_py()
        base = {"summary": "s", "resolvedInVersion": "v2", "by": "agent"}
        # legacy string alias when no resolvedState object is present
        out = serve.clean_resolution({**base, "resolvedRoute": "settings/shortcuts"})
        self.assertEqual(out["resolvedState"], {"page": "settings", "section": "shortcuts"})
        out = serve.clean_resolution({**base, "resolvedRoute": "board"})
        self.assertEqual(out["resolvedState"], {"page": "board"})
        out = serve.clean_resolution({**base, "resolvedRoute": "settings/"})
        self.assertEqual(out["resolvedState"], {"page": "settings"})
        # malformed legacy strings are ignored (bare page with a trailing slash
        # is tolerated, matching workbench.js parseResolvedRoute)
        for bad in ("", "/", "   ", 42, "a/b/c", ["settings"], None):
            with self.subTest(resolvedRoute=bad):
                if bad == "   ":
                    out = serve.clean_resolution({**base, "resolvedRoute": bad})
                    self.assertNotIn("resolvedState", out)
                    continue
                out = serve.clean_resolution({**base, "resolvedRoute": bad})
                self.assertNotIn("resolvedState", out)
        self.assertEqual(serve.clean_resolution({**base, "resolvedRoute": "settings/"})["resolvedState"],
                         {"page": "settings"})
        # an explicit resolvedState object wins over the legacy string
        out = serve.clean_resolution({
            **base, "resolvedState": {"page": "inbox", "drawerOpen": False},
            "resolvedRoute": "settings/general",
        })
        self.assertEqual(out["resolvedState"], {"page": "inbox", "drawerOpen": False})
        # an empty resolvedState falls back to the legacy string
        out = serve.clean_resolution({**base, "resolvedState": {}, "resolvedRoute": "board/release"})
        self.assertEqual(out["resolvedState"], {"page": "board", "section": "release"})
        # absent -> key omitted
        self.assertNotIn("resolvedState", serve.clean_resolution(dict(base)))

    def test_export_md_and_handoff_render_custom_resolved_state_cleanly(self):
        tmp = Path(tempfile.mkdtemp(prefix="pb-cli-resstate-"))
        self.addCleanup(lambda: shutil.rmtree(tmp, ignore_errors=True))
        target = tmp / "res-state-proto"
        code, _, err = run_cli("init", target, "--title", "Res State", "--id", "res-state-proto")
        self.assertEqual(code, 0, err)
        custom = {"page": "board", "section": "release", "drawerOpen": True,
                  "selectedId": "task-3", "filter": "todo", "loggedIn": False}
        doc = read_feedback(target / "feedback.json")
        doc["notes"] = [{
            "id": "note-rs", "status": "resolved",
            "createdAt": "2026-01-01T09:00:00.000Z", "updatedAt": "2026-01-02T09:00:00.000Z",
            "version": "v1", "scenario": "normal", "scene": "home / hero",
            "state": {"page": "inbox", "section": "all", "drawerOpen": False},
            "anchor": {"noteId": "primary-cta", "noteLabel": "Primary CTA", "tag": "button"},
            "text": "跨页保留自定义交互状态",
            "resolution": {"summary": "移到看板并保留打开抽屉", "resolvedInVersion": "v1",
                           "resolvedAt": "2026-01-02T09:00:00.000Z", "by": "agent",
                           "resolvedState": custom},
        }]
        (target / "feedback.json").write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")

        # export-md: route line + custom state line, nothing crashes, no file written
        code, md, err = run_cli("export-md", target)
        self.assertEqual(code, 0, err)
        self.assertIn("- **Resolved route:** `board/release`", md)
        self.assertIn("- **Resolved state:**", md)
        self.assertIn('"drawerOpen": true', md)
        self.assertIn('"selectedId": "task-3"', md)
        self.assertFalse((target / "feedback.md").exists())

        # handoff Markdown + JSON carry the full resolvedState (page/section + custom keys)
        code, ho_md, err = run_cli("handoff", target, "--approved", "v1")
        self.assertEqual(code, 0, err)
        self.assertIn("- **Resolved route:** `board/release`", ho_md)
        self.assertIn("- **Resolved state:**", ho_md)
        self.assertIn('"loggedIn": false', ho_md)
        code, ho_json, err = run_cli("handoff", target, "--approved", "v1", "--json")
        self.assertEqual(code, 0, err)
        packet = json.loads(ho_json)
        ref = next(n for n in packet["resolved"] if n["id"] == "note-rs")
        self.assertEqual(ref["resolution"]["resolvedState"], custom)


# ---------------------------------------------------------------------------
# 2. init
# ---------------------------------------------------------------------------
class InitTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="pb-cli-init-"))
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))

    def test_init_creates_expected_files_and_config(self):
        target = self.tmp / "demo-proto"
        code, out, err = run_cli("init", target, "--title", "Demo Proto", "--id", "demo-proto", "--locale", "zh-CN")
        self.assertEqual(code, 0, err)
        self.assertIn("protobench workbench created", out)

        for name in SHELL_FILES:
            self.assertTrue((target / name).is_file(), name)
            self.assertEqual((target / name).read_bytes(), (SHELL_DIR / name).read_bytes(), name)

        cfg_path = target / "protobench.config.js"
        self.assertTrue(cfg_path.is_file())
        cfg = parse_config(cfg_path)
        self.assertEqual(cfg["id"], "demo-proto")
        self.assertEqual(cfg["title"], "Demo Proto")
        self.assertEqual(cfg["locale"], "zh-CN")
        self.assertEqual(cfg["schemaVersion"], 1)
        self.assertIn("catalog", cfg)
        self.assertIn("scenarios", cfg)
        self.assertEqual(len(cfg["versions"]), 1)
        v1 = cfg["versions"][0]
        self.assertEqual(v1["id"], "v1")
        self.assertRegex(v1["digest"] or "", r"^[a-f0-9]{64}$")

        for rel in ("index.html", "styles.css", "app.js"):
            self.assertTrue((target / "versions" / "v1" / rel).is_file(), rel)

        fb = read_feedback(target / "feedback.json")
        self.assertEqual(fb["schemaVersion"], 2)
        self.assertEqual(fb["projectId"], "demo-proto")
        self.assertEqual(fb["notes"], [])
        # feedback.md must never be created
        self.assertFalse((target / "feedback.md").exists())
        self.assertFalse((target / "feedback.markdown").exists())
        # Seed .gitignore keeps runtime artifacts out of commits
        self.assertTrue((target / ".gitignore").is_file(), "init must create .gitignore")
        gi = (target / ".gitignore").read_text(encoding="utf-8")
        for needle in ("_screenshots/", "__pycache__/", "*.pyc", "*.tmp"):
            self.assertIn(needle, gi, f".gitignore should ignore {needle}")
        # Matching file exists in the bundled example
        self.assertEqual(
            (EXAMPLE / ".gitignore").read_bytes(), (target / ".gitignore").read_bytes(),
            "examples/task-pulse/.gitignore must match the init seed",
        )

    def test_init_default_locale_is_auto(self):
        target = self.tmp / "auto-proto"
        code, out, err = run_cli("init", target, "--title", "Auto Proto", "--id", "auto-proto")
        self.assertEqual(code, 0, err)
        cfg = parse_config(target / "protobench.config.js")
        self.assertEqual(cfg["locale"], "auto")

    def test_init_custom_bcp47_locale(self):
        for idx, (cli_locale, expect) in enumerate([
            ("ja", "ja"),
            ("ko", "ko"),
            ("zh-TW", "zh-TW"),
            ("en-US", "en-US"),
            ("fr-ca", "fr-CA"),
            ("zh-Hans", "zh-Hans"),
            ("auto", "auto"),
        ]):
            with self.subTest(locale=cli_locale):
                target = self.tmp / f"custom-locale-{idx}"
                code, out, err = run_cli("init", target, "--locale", cli_locale)
                self.assertEqual(code, 0, err)
                cfg = parse_config(target / "protobench.config.js")
                self.assertEqual(cfg["locale"], expect)
                self.assertFalse((target / "feedback.md").exists())

    def test_init_rejects_invalid_locale(self):
        for bad in ("not a locale", "1", "en--US", "english_USA_TOO_LONG_SEGMENT", "../zh", "z", "zh-CN-", "zh-CN-1", "zh--CN"):
            with self.subTest(locale=bad):
                target = self.tmp / ("bad-" + str(abs(hash(bad)) % 100000))
                code, out, err = run_cli("init", target, "--locale", bad)
                self.assertNotEqual(code, 0, f"expected failure for {bad!r}")
                self.assertIn("invalid --locale", err + out)
                self.assertFalse((target / "protobench.config.js").exists())

    def test_normalize_locale_arg_helper(self):
        self.assertEqual(pb.normalize_locale_arg(None), "auto")
        self.assertEqual(pb.normalize_locale_arg(""), "auto")
        self.assertEqual(pb.normalize_locale_arg("AUTO"), "auto")
        self.assertEqual(pb.normalize_locale_arg("zh-cn"), "zh-CN")
        self.assertEqual(pb.normalize_locale_arg("ja"), "ja")
        self.assertEqual(pb.normalize_locale_arg("zh-hant-tw"), "zh-Hant-TW")
        self.assertEqual(pb.normalize_locale_arg("zh_CN"), "zh-CN")
        self.assertIsNone(pb.normalize_locale_arg("x"))
        self.assertIsNone(pb.normalize_locale_arg("zh--CN"))

    def test_init_force_rewrites_gitignore(self):
        target = self.tmp / "force-proto"
        code, _, err = run_cli("init", target, "--title", "Force Proto", "--id", "force-proto")
        self.assertEqual(code, 0, err)
        (target / ".gitignore").write_text("# custom\n", encoding="utf-8")
        code, _, err = run_cli("init", target, "--title", "Force Proto", "--id", "force-proto", "--force")
        self.assertEqual(code, 0, err)
        gi = (target / ".gitignore").read_text(encoding="utf-8")
        self.assertIn("_screenshots/", gi)
        self.assertIn("__pycache__/", gi)
        self.assertNotIn("# custom", gi)

    def test_init_digest_matches_digest_command(self):
        target = self.tmp / "digest-proto"
        code, _, err = run_cli("init", target, "--title", "Digest Proto", "--id", "digest-proto")
        self.assertEqual(code, 0, err)
        cfg = parse_config(target / "protobench.config.js")
        recorded = cfg["versions"][0]["digest"]
        code, out, err = run_cli("digest", target)
        self.assertEqual(code, 0, err)
        self.assertIn(recorded, out)
        self.assertIn("match", out)

    def test_init_refuses_overwrite_without_force(self):
        target = self.tmp / "busy-proto"
        code, _, err = run_cli("init", target, "--title", "Busy", "--id", "busy")
        self.assertEqual(code, 0, err)
        sentinel = target / "versions" / "v1" / "app.js"
        sentinel.write_text("// marker\n", encoding="utf-8")

        code, out, err = run_cli("init", target, "--title", "Busy", "--id", "busy")
        self.assertNotEqual(code, 0, "init must refuse a non-empty dir without --force")
        self.assertIn("--force", (out + err))
        self.assertEqual(sentinel.read_text(encoding="utf-8"), "// marker\n")

        # With --force it overwrites cleanly.
        code, out, err = run_cli("init", target, "--title", "Busy", "--id", "busy", "--force")
        self.assertEqual(code, 0, err)
        self.assertNotIn("// marker", sentinel.read_text(encoding="utf-8"))
        index_html = (target / "versions" / "v1" / "index.html").read_text(encoding="utf-8")
        self.assertIn('data-pb-id="primary-cta"', index_html)
        self.assertIn('src="../../bridge.js"', index_html)

    def test_init_force_refuses_non_protobench_nonempty_dir(self):
        foreign = self.tmp / "foreign"
        (foreign / "src").mkdir(parents=True)
        secret = foreign / "src" / "app.txt"
        secret.write_text("precious user data\n", encoding="utf-8")
        (foreign / "notes.md").write_text("# my notes\n", encoding="utf-8")

        code, out, err = run_cli("init", foreign, "--title", "Foreign", "--id", "foreign", "--force")
        self.assertNotEqual(code, 0, "init --force must refuse a non-Protobench non-empty directory")
        self.assertIn("refusing", (out + err).lower())
        self.assertIn("not a protobench workbench", (out + err).lower())
        # Nothing was touched.
        self.assertEqual(secret.read_text(encoding="utf-8"), "precious user data\n")
        self.assertEqual((foreign / "notes.md").read_text(encoding="utf-8"), "# my notes\n")
        self.assertFalse((foreign / "protobench.config.js").exists())
        self.assertFalse((foreign / "index.html").exists())

    def test_init_force_allows_empty_dir(self):
        empty = self.tmp / "empty-dir"
        empty.mkdir()
        code, out, err = run_cli("init", empty, "--title", "Empty Dir", "--id", "empty-dir", "--force")
        self.assertEqual(code, 0, err)
        cfg = parse_config(empty / "protobench.config.js")
        self.assertEqual(cfg["id"], "empty-dir")
        self.assertTrue((empty / "feedback.json").is_file())

    def test_init_force_allows_verified_protobench_dir(self):
        target = self.tmp / "verified"
        code, _, err = run_cli("init", target, "--title", "Verified", "--id", "verified")
        self.assertEqual(code, 0, err)
        (target / "versions" / "v1" / "app.js").write_text("// changed\n", encoding="utf-8")
        code, _, err = run_cli("init", target, "--title", "Verified 2", "--id", "verified", "--force")
        self.assertEqual(code, 0, err)
        cfg = parse_config(target / "protobench.config.js")
        self.assertEqual(cfg["title"], "Verified 2")
        self.assertNotIn("// changed", (target / "versions" / "v1" / "app.js").read_text(encoding="utf-8"))

    def test_init_html_escapes_title_in_starter_version(self):
        target = self.tmp / "escaping"
        code, out, err = run_cli("init", target, "--title", "A & B <Beta>")
        self.assertEqual(code, 0, err)
        index_html = (target / "versions" / "v1" / "index.html").read_text(encoding="utf-8")
        self.assertIn("A &amp; B &lt;Beta&gt;", index_html)
        self.assertNotIn("A & B <Beta>", index_html)
        cfg = parse_config(target / "protobench.config.js")
        # Config keeps the raw title for the shell to text-render safely.
        self.assertEqual(cfg["title"], "A & B <Beta>")
        # No script break-out anywhere in the generated entry document.
        self.assertNotIn("<Beta>", index_html)

    def test_init_starter_has_dark_preview_and_fit_viewport(self):
        target = self.tmp / "starter-extras"
        code, _, err = run_cli("init", target, "--title", "Starter Extras", "--id", "starter-extras")
        self.assertEqual(code, 0, err)
        styles = (target / "versions" / "v1" / "styles.css").read_text(encoding="utf-8")
        self.assertIn("html.dark-preview", styles)
        self.assertIn("--bg:", styles)
        app_js = (target / "versions" / "v1" / "app.js").read_text(encoding="utf-8")
        self.assertIn("dark-preview", app_js)
        cfg = parse_config(target / "protobench.config.js")
        viewport_ids = [v["id"] for v in cfg["viewports"]]
        self.assertIn("fit", viewport_ids, f"starter viewports must include fit: {viewport_ids}")
        fit = next(v for v in cfg["viewports"] if v["id"] == "fit")
        self.assertIsNone(fit["width"])
        self.assertIsNone(fit["height"])
        # defaultVersion, when present, is the last listed version.
        if "defaultVersion" in cfg:
            self.assertEqual(cfg["defaultVersion"], cfg["versions"][-1]["id"])

    def test_version_entry_helpers_accept_file_or_entry_and_label_or_name(self):
        self.assertEqual(pb.version_entry_file({"id": "v2", "file": "versions/v2/page.html"}), "versions/v2/page.html")
        self.assertEqual(pb.version_entry_file({"id": "v2", "entry": "page.html"}), "versions/v2/page.html")
        self.assertEqual(pb.version_entry_file({"id": "v2", "entry": "versions/v2/page.html"}), "versions/v2/page.html")
        self.assertEqual(pb.version_entry_file({"id": "v2"}), "versions/v2/index.html")
        # file wins over entry when both are present
        self.assertEqual(
            pb.version_entry_file({"id": "v2", "file": "versions/v2/a.html", "entry": "b.html"}),
            "versions/v2/a.html",
        )

        entries = pb._version_entries({
            "versions": [
                {"id": "v1", "name": "Alpha", "entry": "index.html"},
                {"id": "v2", "label": "v2 — Custom", "file": "versions/v2/entry.html"},
                {"id": "v3", "name": "Gamma", "label": "v3 — Explicit", "entry": "main.html"},
                "v4",
            ]
        })
        self.assertEqual([e["id"] for e in entries], ["v1", "v2", "v3", "v4"])
        by_id = {e["id"]: e for e in entries}
        # name -> "<id> — <name>" label
        self.assertEqual(by_id["v1"]["label"], "v1 — Alpha")
        self.assertEqual(by_id["v1"]["file"], "versions/v1/index.html")
        self.assertEqual(by_id["v1"]["entry"], "index.html")
        # explicit label kept; file-derived entry
        self.assertEqual(by_id["v2"]["label"], "v2 — Custom")
        self.assertEqual(by_id["v2"]["entry"], "entry.html")
        # label beats name
        self.assertEqual(by_id["v3"]["label"], "v3 — Explicit")
        self.assertEqual(by_id["v3"]["file"], "versions/v3/main.html")
        # bare string version
        self.assertEqual(by_id["v4"]["entry"], "index.html")
        self.assertEqual(by_id["v4"]["file"], "versions/v4/index.html")
        for e in entries:
            self.assertEqual(pb.version_entry_file(e), e["file"])

    def test_default_version_helper_is_last_version(self):
        cfg = {"versions": [{"id": "v1"}, {"id": "v2"}, {"id": "v3"}]}
        self.assertEqual(pb._default_version_id(cfg), "v3")
        cfg["defaultVersion"] = "v1"
        self.assertEqual(pb._default_version_id(cfg), "v1")
        cfg["defaultVersion"] = "nope"
        self.assertEqual(pb._default_version_id(cfg), "v3")
        self.assertIsNone(pb._default_version_id({"versions": []}))


# ---------------------------------------------------------------------------
# 3. upgrade-shell
# ---------------------------------------------------------------------------
class UpgradeShellTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="pb-cli-upgrade-"))
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))
        self.target = self.tmp / "up-proto"
        code, _, err = run_cli("init", self.target, "--title", "Up Proto", "--id", "up-proto")
        self.assertEqual(code, 0, err)

    def test_upgrade_shell_refreshes_only_shell(self):
        # Customize project-owned files and stale shell files.
        (self.target / "protobench.config.js").write_text(
            '// custom marker\nwindow.ProtobenchConfig = {"id":"up-proto","title":"Up Proto"};\n',
            encoding="utf-8",
        )
        (self.target / "versions" / "v1" / "app.js").write_text("// version custom\n", encoding="utf-8")
        fb = {
            "schemaVersion": 2,
            "projectId": "up-proto",
            "updatedAt": "2026-01-01T00:00:00.000Z",
            "notes": [{"id": "note-keep-1", "status": "open", "text": "keep me"}],
        }
        (self.target / "feedback.json").write_text(json.dumps(fb), encoding="utf-8")
        for name in SHELL_FILES:
            (self.target / name).write_bytes(b"stale " + name.encode("ascii"))

        code, out, err = run_cli("upgrade-shell", self.target)
        self.assertEqual(code, 0, err)
        self.assertIn("shell upgraded", out)

        for name in SHELL_FILES:
            self.assertEqual((self.target / name).read_bytes(), (SHELL_DIR / name).read_bytes(), name)
        self.assertIn("// custom marker", (self.target / "protobench.config.js").read_text(encoding="utf-8"))
        self.assertEqual((self.target / "versions" / "v1" / "app.js").read_text(encoding="utf-8"), "// version custom\n")
        kept = read_feedback(self.target / "feedback.json")
        self.assertEqual([n["id"] for n in kept["notes"]], ["note-keep-1"])

    def test_upgrade_shell_preserves_gitignore_edits(self):
        custom = "# my custom edits\n_screenshots/\n__pycache__/\n*.pyc\n*.tmp\nnode_modules/\n"
        (self.target / ".gitignore").write_text(custom, encoding="utf-8")

        code, out, err = run_cli("upgrade-shell", self.target)
        self.assertEqual(code, 0, err)

        # Shell files refreshed, .gitignore untouched (custom edits survive).
        for name in SHELL_FILES:
            self.assertEqual((self.target / name).read_bytes(), (SHELL_DIR / name).read_bytes(), name)
        self.assertEqual((self.target / ".gitignore").read_text(encoding="utf-8"), custom)

    def test_upgrade_shell_does_not_create_gitignore(self):
        (self.target / ".gitignore").unlink()
        code, out, err = run_cli("upgrade-shell", self.target)
        self.assertEqual(code, 0, err)
        self.assertFalse((self.target / ".gitignore").exists(),
                         "upgrade-shell must only touch the six shell files")

    def test_upgrade_shell_refuses_non_workbench(self):
        plain = self.tmp / "plain"
        plain.mkdir()
        (plain / "index.html").write_text("<html><body>hi</body></html>", encoding="utf-8")
        code, out, err = run_cli("upgrade-shell", plain)
        self.assertNotEqual(code, 0)
        self.assertFalse((plain / "bridge.js").exists())


# ---------------------------------------------------------------------------
# 4. digest
# ---------------------------------------------------------------------------
class DigestTests(unittest.TestCase):
    def test_example_digests_all_match(self):
        code, out, err = run_cli("digest", EXAMPLE)
        self.assertEqual(code, 0, out + err)
        for vid in ("v1", "v2", "v3"):
            lines = [ln for ln in out.splitlines() if ln.startswith(vid + ":")]
            self.assertEqual(len(lines), 1, f"expected one digest line for {vid}: {out}")
            self.assertIn("match", lines[0], lines[0])
            self.assertNotIn("DRIFT", lines[0])

    def test_example_config_has_all_three_versions_with_digests(self):
        cfg = parse_config(EXAMPLE / "protobench.config.js")
        ids = [v["id"] for v in cfg["versions"]]
        self.assertEqual(ids, ["v1", "v2", "v3"])
        for v in cfg["versions"]:
            self.assertRegex(v["digest"] or "", r"^[a-f0-9]{64}$")
            self.assertEqual(v["files"], ["index.html", "styles.css", "app.js"])

    def test_digest_detects_drift_and_write_updates(self):
        tmp = Path(tempfile.mkdtemp(prefix="pb-cli-digest-"))
        self.addCleanup(lambda: shutil.rmtree(tmp, ignore_errors=True))
        target = tmp / "dg-proto"
        code, _, err = run_cli("init", target, "--title", "Dg", "--id", "dg-proto")
        self.assertEqual(code, 0, err)
        cfg_before = parse_config(target / "protobench.config.js")
        old = cfg_before["versions"][0]["digest"]

        app = target / "versions" / "v1" / "app.js"
        app.write_text(app.read_text(encoding="utf-8") + "\n// changed\n", encoding="utf-8")

        code, out, err = run_cli("digest", target)
        self.assertEqual(code, 0, err)
        self.assertIn("DRIFT", out)
        # plain `digest` reports drift but never rewrites the config
        self.assertEqual(parse_config(target / "protobench.config.js")["versions"][0]["digest"], old)

        code, out, err = run_cli("digest", target, "--write")
        self.assertEqual(code, 0, err)
        new = parse_config(target / "protobench.config.js")["versions"][0]["digest"]
        self.assertNotEqual(new, old)
        self.assertRegex(new, r"^[a-f0-9]{64}$")

        code, out, err = run_cli("digest", target)
        self.assertEqual(code, 0, err)
        self.assertIn("match", out)
        self.assertNotIn("DRIFT", out)

    def test_digest_write_preserves_leading_comments_and_trailing_statements(self):
        tmp = Path(tempfile.mkdtemp(prefix="pb-cli-digest-keep-"))
        self.addCleanup(lambda: shutil.rmtree(tmp, ignore_errors=True))
        target = tmp / "keep-proto"
        code, _, err = run_cli("init", target, "--title", "Keep", "--id", "keep-proto")
        self.assertEqual(code, 0, err)
        cfg_path = target / "protobench.config.js"
        original = cfg_path.read_text(encoding="utf-8")
        leading = (
            "// Phase 0: token audit notes — keep verbatim\n"
            "// -- colours: accent #4f8cff, surface #161b22 --\n"
            "/* block comment with { braces } and ; semicolons */\n"
        )
        trailing = (
            "\n// Phase 0 locale packs (must survive digest --write)\n"
            "window.ProtobenchLocales = { 'ja': { label: '日本語', fallback: 'en', "
            "messages: { notes: 'メモ', compareToggle: '並列比較' } } };\n"
            "// end of config\n"
        )
        # Prepend a user comment block ahead of the init-generated header. The
        # stock header is normalized back to the very top, but every user
        # comment line must survive verbatim.
        stock_header = original[: original.index("window.ProtobenchConfig = ")]
        cfg_path.write_text(leading + original + trailing, encoding="utf-8")

        app = target / "versions" / "v1" / "app.js"
        app.write_text(app.read_text(encoding="utf-8") + "\n// touched\n", encoding="utf-8")
        code, out, err = run_cli("digest", target, "--write")
        self.assertEqual(code, 0, err)
        self.assertIn("DRIFT", out)

        written = cfg_path.read_text(encoding="utf-8")
        self.assertTrue(written.startswith(stock_header), f"stock header lost:\n{written[:300]}")
        for line in leading.strip().splitlines():
            self.assertIn(line, written, f"leading comment lost: {line}")
        self.assertTrue(written.endswith(trailing), f"trailing statements lost:\n{written[-300:]}")
        self.assertIn("window.ProtobenchConfig = ", written)
        self.assertIn("window.ProtobenchLocales = ", written)
        # The config still parses and carries the refreshed digest.
        cfg = parse_config(cfg_path)
        # digest --write must never duplicate the header block.
        self.assertEqual(written.count("the only project config file for this workbench"), 1)
        code, out, err = run_cli("digest", target)
        self.assertEqual(code, 0, err)
        self.assertIn("match", out)
        self.assertNotIn("DRIFT", out)
        self.assertRegex(cfg["versions"][0]["digest"] or "", r"^[a-f0-9]{64}$")


# ---------------------------------------------------------------------------
# 5. notes / resolve / export-md
# ---------------------------------------------------------------------------
class NotesResolveExportTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="pb-cli-notes-"))
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))
        self.target = self.tmp / "notes-proto"
        code, _, err = run_cli("init", self.target, "--title", "Notes Proto", "--id", "notes-proto")
        self.assertEqual(code, 0, err)
        self.fb_path = self.target / "feedback.json"
        doc = read_feedback(self.fb_path)
        doc["notes"] = [
            {
                "id": "note-a",
                "status": "open",
                "createdAt": "2026-01-01T09:00:00.000Z",
                "updatedAt": "2026-01-01T09:00:00.000Z",
                "version": "v1",
                "scenario": "normal",
                "viewport": {"preset": "desktop-1440", "width": 1440, "height": 900},
                "scene": "home / hero",
                "state": {"page": "home", "section": "hero"},
                "anchor": {
                    "noteId": "primary-cta", "noteLabel": "Primary CTA", "tag": "button",
                    "textSnippet": "Primary CTA", "x": 0.5, "y": 0.5,
                    "rect": {"x": 120, "y": 64, "width": 140, "height": 36},
                    "viewport": {"width": 1440, "height": 900, "dpr": 1},
                    "styles": {"fontSize": "14px", "fontWeight": "600", "color": "rgb(255,255,255)", "backgroundColor": "rgb(79,140,255)", "borderRadius": "8px"},
                    "stateAnchors": {"disabled": False, "openOverlays": [], "activeTabs": []},
                },
                "text": "CTA 按钮对比度不足",
                "resolution": None,
            },
            {
                "id": "note-b",
                "status": "open",
                "createdAt": "2026-01-01T09:10:00.000Z",
                "updatedAt": "2026-01-01T09:10:00.000Z",
                "version": "v2",
                "scenario": "empty",
                "viewport": {"preset": "mobile-390", "width": 390, "height": 844},
                "scene": "home / empty",
                "state": {"page": "home", "section": "empty"},
                "anchor": {"noteId": "empty-cta", "tag": "button", "textSnippet": "Create"},
                "text": "空状态文案需要更明确",
                "resolution": None,
            },
        ]
        self.fb_path.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")

    def test_notes_filters_and_json(self):
        code, out, err = run_cli("notes", self.target)
        self.assertEqual(code, 0, err)
        self.assertIn("note-a", out)
        self.assertIn("note-b", out)

        code, out, err = run_cli("notes", self.target, "--version", "v2", "--json")
        self.assertEqual(code, 0, err)
        payload = json.loads(out)
        self.assertEqual([n["id"] for n in payload["notes"]], ["note-b"])

        # notes never rewrites feedback.json
        raw_before = self.fb_path.read_text(encoding="utf-8")
        run_cli("notes", self.target, "--status", "open")
        self.assertEqual(self.fb_path.read_text(encoding="utf-8"), raw_before)

    def test_resolve_state_machine_roundtrip(self):
        # open -> resolved WITHOUT --summary is a status-only transition: the
        # status and resolution object update, and ZERO messages are appended
        # (no placeholder "resolved" round).
        before_raw = next(n for n in json.loads(self.fb_path.read_text(encoding="utf-8"))["notes"] if n["id"] == "note-a")
        before_counts = (1 if before_raw.get("text") else 0, len(before_raw.get("messages") or []))
        code, out, err = run_cli("resolve", self.target, "note-a", "--status", "resolved")
        self.assertEqual(code, 0, err)
        a = next(n for n in read_feedback(self.fb_path)["notes"] if n["id"] == "note-a")
        self.assertEqual(a["status"], "resolved")
        self.assertTrue(a.get("resolution"), "status-only resolve must still write a resolution object")
        self.assertEqual(a["resolution"]["summary"], "", "status-only resolved carries an empty summary")
        # An un-migrated note may gain its migrated msg-1 (+ msg-2 for a summary); nothing new is fabricated.
        expected_after = max(before_counts[1], 1) + (1 if before_raw.get("resolution", {}).get("summary") else 0) if isinstance(before_raw.get("resolution"), dict) else max(before_counts[1], 1)
        self.assertEqual(len(a["messages"]), expected_after, "status-only resolve must not append any message")
        # ... and reloading/normalizing the file keeps that status-only state.
        code, out, err = run_cli("notes", self.target, "--status", "resolved", "--json")
        self.assertEqual(code, 0, err)
        reloaded = next(n for n in json.loads(out)["notes"] if n["id"] == "note-a")
        self.assertEqual(len(reloaded["messages"]), expected_after)
        self.assertEqual(reloaded["resolution"]["summary"], "")
        run_cli("resolve", self.target, "note-a", "--status", "open")

        # resolved WITH --summary appends exactly ONE Agent round carrying statusChange
        code, out, err = run_cli(
            "resolve", self.target, "note-a", "--status", "resolved",
            "--summary", "提高主按钮对比度", "--in-version", "v2", "--by", "agent",
        )
        self.assertEqual(code, 0, err)
        fb = read_feedback(self.fb_path)
        a = next(n for n in fb["notes"] if n["id"] == "note-a")
        self.assertEqual(len(a["messages"]), expected_after + 1, "resolve --summary appends exactly one round")
        self.assertEqual(a["messages"][-1]["author"], "agent")
        self.assertEqual(a["messages"][-1]["text"], "提高主按钮对比度")
        self.assertEqual(a["messages"][-1]["statusChange"], "resolved")

        code, out, err = run_cli(
            "resolve", self.target, "note-a", "--status", "resolved",
            "--summary", "提高主按钮对比度", "--in-version", "v2", "--by", "agent",
        )
        self.assertEqual(code, 0, err)
        fb = read_feedback(self.fb_path)
        a = next(n for n in fb["notes"] if n["id"] == "note-a")
        self.assertEqual(a["status"], "resolved")
        self.assertEqual(a["resolution"]["summary"], "提高主按钮对比度")
        self.assertEqual(a["resolution"]["resolvedInVersion"], "v2")
        self.assertEqual(a["resolution"]["by"], "agent")
        self.assertTrue(a["resolution"]["resolvedAt"].endswith("Z"))

        # resolved -> open clears resolution
        resolved_msgs = len(a["messages"])
        code, out, err = run_cli("resolve", self.target, "note-a", "--status", "open")
        self.assertEqual(code, 0, err)
        fb = read_feedback(self.fb_path)
        a = next(n for n in fb["notes"] if n["id"] == "note-a")
        self.assertEqual(a["status"], "open")
        self.assertIsNone(a["resolution"])
        self.assertEqual(len(a["messages"]), resolved_msgs, "status-only reopen must not append a placeholder round")

        # open -> deferred with summary; resolvedInVersion null when omitted
        code, out, err = run_cli("resolve", self.target, "note-b", "--status", "deferred", "--summary", "下阶段统一处理")
        self.assertEqual(code, 0, err)
        fb = read_feedback(self.fb_path)
        b = next(n for n in fb["notes"] if n["id"] == "note-b")
        self.assertEqual(b["status"], "deferred")
        self.assertEqual(b["resolution"]["summary"], "下阶段统一处理")
        self.assertIsNone(b["resolution"]["resolvedInVersion"])
        self.assertEqual(b["resolution"]["by"], "agent")
        self.assertEqual(b["messages"][-1]["author"], "agent")
        self.assertEqual(b["messages"][-1]["statusChange"], "deferred")

        # deferred -> open WITHOUT summary is status-only (no message appended)
        deferred_msgs = len(b["messages"])
        code, out, err = run_cli("resolve", self.target, "note-b", "--status", "open")
        self.assertEqual(code, 0, err)
        b = next(n for n in read_feedback(self.fb_path)["notes"] if n["id"] == "note-b")
        self.assertEqual(b["status"], "open")
        self.assertIsNone(b["resolution"])
        self.assertEqual(len(b["messages"]), deferred_msgs, "status-only open must not append a 'Reopened' placeholder")
        # open -> deferred once more, then a WITH-summary reopen keeps the record
        code, out, err = run_cli("resolve", self.target, "note-b", "--status", "deferred")
        self.assertEqual(code, 0, err)
        b = next(n for n in read_feedback(self.fb_path)["notes"] if n["id"] == "note-b")
        self.assertEqual(b["status"], "deferred")
        self.assertEqual(b["resolution"]["summary"], "", "fresh status-only deferral has an empty summary")
        self.assertEqual(len(b["messages"]), deferred_msgs, "status-only deferral appends no placeholder round")
        code, out, err = run_cli("resolve", self.target, "note-b", "--status", "deferred", "--summary", "下阶段统一处理")
        self.assertEqual(code, 0, err)

        # deferred -> open with explanatory summary keeps the resolution record
        code, out, err = run_cli("resolve", self.target, "note-b", "--status", "open", "--summary", "重新打开：方案提前")
        self.assertEqual(code, 0, err)
        fb = read_feedback(self.fb_path)
        b = next(n for n in fb["notes"] if n["id"] == "note-b")
        self.assertEqual(b["status"], "open")
        self.assertEqual(b["resolution"]["summary"], "重新打开：方案提前")

    def test_resolve_missing_id_is_nonzero(self):
        before = self.fb_path.read_text(encoding="utf-8")
        code, out, err = run_cli("resolve", self.target, "note-does-not-exist", "--status", "resolved", "--summary", "x")
        self.assertNotEqual(code, 0)
        self.assertIn("not found", (out + err))
        self.assertEqual(self.fb_path.read_text(encoding="utf-8"), before)

    def test_export_md_stdout_default_never_writes_file(self):
        code, out, err = run_cli("export-md", self.target)
        self.assertEqual(code, 0, err)
        self.assertIn("# Feedback", out)
        self.assertIn("note-a", out)
        self.assertIn("note-b", out)
        self.assertIn("Primary CTA", out)
        self.assertIn("rgb(79,140,255)", out)
        self.assertFalse((self.target / "feedback.md").exists(), "export-md must not auto-write feedback.md")
        self.assertEqual(sorted(p.name for p in self.target.iterdir() if p.name.endswith(".md")), [])

    def test_export_md_out_writes_visual_context_and_resolution(self):
        run_cli("resolve", self.target, "note-a", "--status", "resolved",
                "--summary", "已提高主按钮对比度到 4.6:1", "--in-version", "v2")
        dest = self.tmp / "exports" / "report.md"
        code, out, err = run_cli("export-md", self.target, "--out", dest)
        self.assertEqual(code, 0, err)
        self.assertTrue(dest.is_file())
        md = dest.read_text(encoding="utf-8")
        self.assertIn("note-a", md)
        self.assertIn("### Visual context", md)
        self.assertIn("140×36px", md)
        self.assertIn("fontSize", md)
        self.assertIn("primary-cta", md)
        self.assertIn("已提高主按钮对比度到 4.6:1", md)
        self.assertIn("v2", md)
        # still no feedback.md in the workbench
        self.assertFalse((self.target / "feedback.md").exists())

    def test_export_md_status_filter(self):
        run_cli("resolve", self.target, "note-a", "--status", "resolved", "--summary", "done", "--in-version", "v2")
        code, out, err = run_cli("export-md", self.target, "--status", "resolved")
        self.assertEqual(code, 0, err)
        self.assertIn("note-a", out)
        self.assertNotIn("note-b", out)

    # -- optional --resolved-route (resolution.resolvedState) ----------------
    def _note(self, note_id):
        return next(n for n in read_feedback(self.fb_path)["notes"] if n["id"] == note_id)

    def test_resolve_resolved_route_page_and_section_persists_and_exports(self):
        # page/section form persists as resolution.resolvedState {page, section}
        code, out, err = run_cli(
            "resolve", self.target, "note-a", "--status", "resolved",
            "--summary", "移至设置页的常规区", "--in-version", "v2", "--resolved-route", "settings/general",
        )
        self.assertEqual(code, 0, out + err)
        self.assertIn("resolvedRoute: settings/general", out)
        a = self._note("note-a")
        self.assertEqual(a["status"], "resolved")
        self.assertEqual(a["resolution"]["resolvedState"], {"page": "settings", "section": "general"})
        self.assertEqual(a["resolution"]["resolvedInVersion"], "v2")
        self.assertEqual(a["resolution"]["by"], "agent")
        # export-md renders the resolved route (Markdown stdout, no file written)
        code, md, err = run_cli("export-md", self.target)
        self.assertEqual(code, 0, err)
        self.assertIn("Resolved route", md)
        self.assertIn("settings/general", md)
        self.assertFalse((self.target / "feedback.md").exists())
        # handoff Markdown + --json carry the same resolvedState
        code, ho_md, err = run_cli("handoff", self.target, "--approved", "v1")
        self.assertEqual(code, 0, err)
        self.assertIn("- **Resolved route:** `settings/general`", ho_md)
        code, ho_json, err = run_cli("handoff", self.target, "--approved", "v1", "--json")
        self.assertEqual(code, 0, err)
        packet = json.loads(ho_json)
        ref = next(n for n in packet["resolved"] if n["id"] == "note-a")
        self.assertEqual(ref["resolution"]["resolvedState"], {"page": "settings", "section": "general"})

        # bare <page> form persists {page} with no section key
        code, out, err = run_cli(
            "resolve", self.target, "note-a", "--status", "resolved",
            "--summary", "仅页面级", "--in-version", "v2", "--resolved-route", "board",
        )
        self.assertEqual(code, 0, out + err)
        a = self._note("note-a")
        self.assertEqual(a["resolution"]["resolvedState"], {"page": "board"})
        code, md2, err = run_cli("export-md", self.target)
        self.assertEqual(code, 0, err)
        self.assertIn("`board`", md2)

    def test_resolve_resolved_route_preserved_on_re_resolve_and_cleared_on_reopen(self):
        code, _, err = run_cli(
            "resolve", self.target, "note-a", "--status", "resolved",
            "--summary", "一次解决", "--in-version", "v2", "--resolved-route", "settings/shortcuts",
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(self._note("note-a")["resolution"]["resolvedState"],
                         {"page": "settings", "section": "shortcuts"})
        # resolving again WITHOUT --resolved-route keeps the recorded resolvedState
        code, _, err = run_cli(
            "resolve", self.target, "note-a", "--status", "resolved",
            "--summary", "补充说明", "--in-version", "v2",
        )
        self.assertEqual(code, 0, err)
        a = self._note("note-a")
        self.assertEqual(a["resolution"]["summary"], "补充说明")
        self.assertEqual(a["resolution"]["resolvedState"], {"page": "settings", "section": "shortcuts"})
        # reopening clears the resolution (and its resolvedState)
        code, _, err = run_cli("resolve", self.target, "note-a", "--status", "open")
        self.assertEqual(code, 0, err)
        a = self._note("note-a")
        self.assertEqual(a["status"], "open")
        self.assertIsNone(a["resolution"])
        # and a later plain resolve starts clean again (no stale resolvedState)
        code, _, err = run_cli(
            "resolve", self.target, "note-a", "--status", "resolved",
            "--summary", "重新解决", "--in-version", "v2",
        )
        self.assertEqual(code, 0, err)
        a = self._note("note-a")
        self.assertNotIn("resolvedState", a["resolution"])

    def test_resolve_resolved_route_rejects_malformed_and_wrong_status(self):
        before = self.fb_path.read_text(encoding="utf-8")
        bad_routes = ["", "   ", "/", "/general", "settings/", "settings/general/extra", "  /  "]
        for bad in bad_routes:
            with self.subTest(route=bad):
                code, out, err = run_cli(
                    "resolve", self.target, "note-a", "--status", "resolved",
                    "--summary", "x", "--resolved-route", bad,
                )
                if bad.strip() == "settings/":
                    # A single trailing slash on a bare page is tolerated as the page-level route.
                    self.assertEqual(code, 0, out + err)
                    self.assertEqual(self._note("note-a")["resolution"]["resolvedState"], {"page": "settings"})
                    # restore the fixture for the remaining sub-cases
                    self.fb_path.write_text(before, encoding="utf-8")
                    continue
                self.assertNotEqual(code, 0, f"malformed --resolved-route {bad!r} must be rejected")
                self.assertIn("resolved-route", (out + err).lower())
                self.assertEqual(self.fb_path.read_text(encoding="utf-8"), before,
                                 f"rejected route {bad!r} must not touch feedback.json")
        # --resolved-route is only valid with --status resolved
        code, out, err = run_cli(
            "resolve", self.target, "note-a", "--status", "deferred",
            "--summary", "暂缓", "--resolved-route", "settings/general",
        )
        self.assertNotEqual(code, 0, "deferred must reject --resolved-route")
        self.assertIn("resolved", (out + err).lower())
        code, out, err = run_cli(
            "resolve", self.target, "note-b", "--status", "open", "--resolved-route", "settings/general",
        )
        self.assertNotEqual(code, 0, "open must reject --resolved-route")
        self.assertEqual(self.fb_path.read_text(encoding="utf-8"), before,
                         "rejected status/route combinations must not touch feedback.json")
        # trailing slash on a bare page is tolerated (<page>/ -> {page})
        code, out, err = run_cli(
            "resolve", self.target, "note-b", "--status", "resolved",
            "--summary", "页面级", "--in-version", "v2", "--resolved-route", "board/",
        )
        self.assertEqual(code, 0, out + err)
        b = self._note("note-b")
        self.assertEqual(b["resolution"]["resolvedState"], {"page": "board"})


# ---------------------------------------------------------------------------
# 5b. v1.2.0 multi-round chat-style annotation model
# ---------------------------------------------------------------------------
class MultiRoundMessagesTests(unittest.TestCase):
    """messages[] schema, legacy auto-migration, reply / add-note, exports."""

    LEGACY_NOTE = {
        "id": "note-legacy", "status": "open",
        "createdAt": "2026-01-01T09:00:00.000Z", "updatedAt": "2026-01-01T09:00:00.000Z",
        "version": "v1", "scenario": "normal", "scene": "home / hero",
        "state": {"page": "home", "section": "hero"},
        "anchor": {"noteId": "primary-cta", "noteLabel": "Primary CTA", "tag": "button"},
        "text": "CTA 按钮对比度不足", "resolution": None,
    }

    def _legacy_doc(self):
        resolved = dict(self.LEGACY_NOTE, id="note-legacy-resolved", status="resolved",
                        text="卡片间距过紧",
                        resolution={"summary": "在 v2 中放大到 16px", "resolvedInVersion": "v2",
                                    "resolvedAt": "2026-01-02T00:00:00.000Z", "by": "agent"})
        deferred = dict(self.LEGACY_NOTE, id="note-legacy-deferred", status="deferred",
                        text="空态需要插画",
                        resolution={"summary": "下阶段统一补插画", "resolvedInVersion": None,
                                    "resolvedAt": "2026-01-02T00:00:00.000Z", "by": "agent"})
        return {
            "schemaVersion": 2, "projectId": "mr-proto",
            "updatedAt": "2026-01-02T00:00:00.000Z",
            "notes": [self.LEGACY_NOTE, resolved, deferred],
        }

    # -- normalization / migration (both implementations) ---------------------
    def _assert_legacy_migration(self, norm):
        out = norm(self._legacy_doc())
        notes = {n["id"]: n for n in out["notes"]}
        legacy = notes["note-legacy"]
        self.assertEqual(legacy["author"], "user")
        self.assertEqual(legacy["text"], "CTA 按钮对比度不足")
        self.assertEqual(legacy["messages"], [{
            "id": "msg-1", "author": "user", "version": "v1", "text": "CTA 按钮对比度不足",
            "createdAt": "2026-01-01T09:00:00.000Z", "updatedAt": "2026-01-01T09:00:00.000Z",
        }])
        res = notes["note-legacy-resolved"]
        self.assertEqual(res["author"], "user")
        self.assertEqual(len(res["messages"]), 2)
        first, second = res["messages"]
        self.assertEqual((first["id"], first["author"], first["version"], first["text"]),
                         ("msg-1", "user", "v1", "卡片间距过紧"))
        self.assertNotIn("statusChange", first)
        self.assertEqual((second["id"], second["author"], second["version"], second["text"]),
                         ("msg-2", "agent", "v2", "在 v2 中放大到 16px"))
        self.assertEqual(second["statusChange"], "resolved")
        self.assertEqual(second["createdAt"], "2026-01-02T00:00:00.000Z")
        self.assertEqual(second["updatedAt"], "2026-01-02T00:00:00.000Z")
        self.assertEqual(res["text"], "卡片间距过紧")
        dfr = notes["note-legacy-deferred"]
        self.assertEqual(len(dfr["messages"]), 2)
        self.assertEqual(dfr["messages"][1]["version"], "v1")  # resolvedInVersion null -> note.version
        self.assertEqual(dfr["messages"][1]["statusChange"], "deferred")

    def test_protobench_migrates_legacy_notes_without_messages(self):
        self._assert_legacy_migration(pb.normalize_feedback)

    def test_serve_py_migrates_legacy_notes_without_messages(self):
        serve = _load_standalone_serve_py()
        self._assert_legacy_migration(serve.normalize_feedback)

    def test_protobench_normalizes_explicit_messages_author_and_bounds(self):
        raw = {"notes": [dict(
            self.LEGACY_NOTE, id="note-explicit", author="agent",
            messages=[
                {"id": "msg-1", "author": "user", "version": "v1", "text": "first round",
                 "createdAt": "2026-01-01T09:00:00.000Z", "updatedAt": "2026-01-01T09:00:00.000Z"},
                {"id": "msg-1", "author": "agent", "version": "v2", "text": "x" * 5000,
                 "statusChange": "resolved"},
                {"author": "intruder", "text": "valid text but bad author", "statusChange": "nope"},
                {"author": "user", "text": "   "},  # empty text -> dropped
                "not-a-message",
            ] + [{"author": "user", "text": f"m{i}"} for i in range(240)],
            text="stale legacy text",
        )]}
        note = pb.normalize_feedback(raw)["notes"][0]
        self.assertEqual(note["author"], "agent")
        self.assertEqual(note["text"], "first round", "text must resync with messages[0].text")
        msgs = note["messages"]
        # the list is capped at MAX_MESSAGES raw items before empty/invalid
        # messages are dropped, so 200 raw entries with two dropped -> 198
        self.assertLessEqual(len(msgs), pb.MAX_MESSAGES)
        self.assertEqual(len(msgs), pb.MAX_MESSAGES - 2)
        ids = [m["id"] for m in msgs]
        self.assertEqual(len(ids), len(set(ids)), "message ids must be unique within a note")
        self.assertEqual(msgs[0]["text"], "first round")
        self.assertLessEqual(len(msgs[1]["text"]), 4000)
        self.assertEqual(msgs[1]["statusChange"], "resolved")
        self.assertEqual(msgs[2]["author"], "user")
        self.assertNotIn("statusChange", msgs[2])
        self.assertNotIn("not-a-message", [m.get("text") for m in msgs])
        self.assertTrue(all(m["text"].strip() for m in msgs))
        self.assertTrue(all(m["author"] in ("user", "agent") for m in msgs))
        for m in msgs:
            self.assertEqual(set(m.keys()) - {"statusChange"},
                             {"id", "author", "version", "text", "createdAt", "updatedAt"})

    # -- CLI fixtures ---------------------------------------------------------
    def _make_workbench(self, name="mr-proto"):
        tmp = Path(tempfile.mkdtemp(prefix="pb-cli-mr-"))
        self.addCleanup(lambda: shutil.rmtree(tmp, ignore_errors=True))
        target = tmp / name
        code, _, err = run_cli("init", target, "--title", "MR Proto", "--id", name)
        self.assertEqual(code, 0, err)
        return target

    def _write_doc(self, target, doc):
        (target / "feedback.json").write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")

    def _notes(self, target):
        return {n["id"]: n for n in read_feedback(target / "feedback.json")["notes"]}

    def test_resolve_reply_resolve_appends_rounds_without_overwriting_history(self):
        target = self._make_workbench()
        self._write_doc(target, self._legacy_doc())

        # 1) resolve the legacy note -> migrates msg-1 then appends msg-2
        code, out, err = run_cli("resolve", target, "note-legacy", "--status", "resolved",
                                 "--summary", "已提高对比度到 4.6:1", "--in-version", "v1")
        self.assertEqual(code, 0, out + err)
        note = self._notes(target)["note-legacy"]
        self.assertEqual(note["status"], "resolved")
        self.assertEqual([m["id"] for m in note["messages"]], ["msg-1", "msg-2"])
        self.assertEqual(note["messages"][0]["text"], "CTA 按钮对比度不足")
        self.assertEqual(note["messages"][1]["text"], "已提高对比度到 4.6:1")
        self.assertEqual(note["messages"][1]["author"], "agent")
        self.assertEqual(note["messages"][1]["version"], "v1")
        self.assertEqual(note["messages"][1]["statusChange"], "resolved")
        self.assertTrue(note["messages"][1]["createdAt"].endswith("Z"))
        self.assertEqual(note["resolution"]["summary"], "已提高对比度到 4.6:1")
        self.assertEqual(note["text"], "CTA 按钮对比度不足")

        # 2) reviewer reply (no status change) -> appends msg-3
        code, out, err = run_cli("reply", target, "note-legacy", "--text", "看起来不错，但悬停没有反馈",
                                 "--by", "user", "--version", "v1")
        self.assertEqual(code, 0, out + err)
        note = self._notes(target)["note-legacy"]
        self.assertEqual(len(note["messages"]), 3)
        self.assertEqual(note["messages"][2]["author"], "user")
        self.assertEqual(note["messages"][2]["text"], "看起来不错，但悬停没有反馈")
        self.assertNotIn("statusChange", note["messages"][2])
        self.assertEqual(note["status"], "resolved", "reply without --status keeps status")

        # 3) agent resolves the follow-up with --resolved-route -> appends msg-4
        code, out, err = run_cli("resolve", target, "note-legacy", "--status", "resolved",
                                 "--summary", "补充了 hover 高亮", "--in-version", "v1",
                                 "--resolved-route", "settings/general")
        self.assertEqual(code, 0, out + err)
        note = self._notes(target)["note-legacy"]
        self.assertEqual([m["id"] for m in note["messages"]], ["msg-1", "msg-2", "msg-3", "msg-4"])
        # Earlier rounds untouched
        self.assertEqual(note["messages"][0]["text"], "CTA 按钮对比度不足")
        self.assertEqual(note["messages"][1]["text"], "已提高对比度到 4.6:1")
        self.assertEqual(note["messages"][2]["author"], "user")
        self.assertEqual(note["messages"][3]["text"], "补充了 hover 高亮")
        self.assertEqual(note["messages"][3]["statusChange"], "resolved")
        self.assertEqual(note["resolution"]["resolvedState"], {"page": "settings", "section": "general"})
        self.assertEqual(note["resolution"]["summary"], "补充了 hover 高亮")
        # Every round keeps its own independent text + timestamps
        for m in note["messages"]:
            for key in ("id", "author", "version", "text", "createdAt", "updatedAt"):
                self.assertIn(key, m, f"missing {key} in {m}")

    def test_reply_status_transitions_update_resolution_and_keep_history(self):
        target = self._make_workbench()
        self._write_doc(target, self._legacy_doc())

        # reopen with reply --status open: clears resolution, keeps every round
        code, out, err = run_cli("reply", target, "note-legacy-resolved", "--text", "再确认一下吧",
                                 "--by", "agent", "--status", "open")
        self.assertEqual(code, 0, out + err)
        note = self._notes(target)["note-legacy-resolved"]
        self.assertEqual(note["status"], "open")
        self.assertIsNone(note["resolution"])
        self.assertEqual([m["id"] for m in note["messages"]], ["msg-1", "msg-2", "msg-3"])
        self.assertEqual(note["messages"][2]["statusChange"], "open")

        # reply --status deferred sets deferred resolution (no version tie, default version on msg)
        code, out, err = run_cli("reply", target, "note-legacy-resolved", "--text", "下个迭代再看",
                                 "--by", "agent", "--status", "deferred")
        self.assertEqual(code, 0, out + err)
        note = self._notes(target)["note-legacy-resolved"]
        self.assertEqual(note["status"], "deferred")
        self.assertEqual(note["resolution"]["summary"], "下个迭代再看")
        self.assertIsNone(note["resolution"]["resolvedInVersion"])
        self.assertEqual(note["resolution"]["by"], "agent")
        self.assertEqual(note["messages"][-1]["version"], "v1", "--version defaults to latest configured version")

        # reply --status resolved --resolved-route sets resolution + resolvedState
        code, out, err = run_cli("reply", target, "note-legacy-resolved", "--text", "已移到设置页",
                                 "--by", "agent", "--status", "resolved", "--version", "v1",
                                 "--resolved-route", "settings/general")
        self.assertEqual(code, 0, out + err)
        note = self._notes(target)["note-legacy-resolved"]
        self.assertEqual(note["status"], "resolved")
        self.assertEqual(note["resolution"]["summary"], "已移到设置页")
        self.assertEqual(note["resolution"]["resolvedInVersion"], "v1")
        self.assertEqual(note["resolution"]["resolvedState"], {"page": "settings", "section": "general"})
        self.assertEqual(note["messages"][-1]["statusChange"], "resolved")
        # all prior messages are still present and unmodified
        self.assertEqual([m["text"] for m in note["messages"][:2]],
                         ["卡片间距过紧", "在 v2 中放大到 16px"])
        self.assertEqual(len(note["messages"]), 5)

        # deferred must reject --resolved-route (and leave feedback.json untouched)
        before = (target / "feedback.json").read_text(encoding="utf-8")
        code, out, err = run_cli("reply", target, "note-legacy", "--text", "x", "--status", "deferred",
                                 "--resolved-route", "settings/general")
        self.assertNotEqual(code, 0)
        self.assertIn("resolved", (out + err).lower())
        code, out, err = run_cli("reply", target, "note-legacy", "--text", "x",
                                 "--resolved-route", "settings/general")
        self.assertNotEqual(code, 0)
        self.assertEqual((target / "feedback.json").read_text(encoding="utf-8"), before)

    def test_reply_validation_errors(self):
        target = self._make_workbench()
        self._write_doc(target, self._legacy_doc())
        before = (target / "feedback.json").read_text(encoding="utf-8")
        for args in (
            ("reply", target, "note-legacy", "--text", "   "),
            ("reply", target, "note-legacy", "--text", ""),
            ("reply", target, "note-does-not-exist", "--text", "hello"),
        ):
            with self.subTest(args=args):
                code, out, err = run_cli(*args)
                self.assertNotEqual(code, 0, f"{args} must fail")
        self.assertEqual((target / "feedback.json").read_text(encoding="utf-8"), before,
                         "rejected reply must not touch feedback.json")
        # --text is required
        code, out, err = run_cli("reply", target, "note-legacy")
        self.assertNotEqual(code, 0)

    def test_add_note_defaults_and_created_shape(self):
        target = self._make_workbench()
        self._write_doc(target, self._legacy_doc())
        code, out, err = run_cli("add-note", target, "--text", "请确认这个新文案")
        self.assertEqual(code, 0, out + err)
        self.assertEqual(read_feedback(target / "feedback.json")["notes"][0]["id"], "note-legacy",
                         "add-note appends; existing notes keep their order")
        self.assertRegex(out, r"created note-\d+")
        created_id = re.search(r"created (note-\d+)", out).group(1)
        note = self._notes(target)[created_id]
        self.assertEqual(note["status"], "open")
        self.assertEqual(note["author"], "agent")
        self.assertEqual(note["version"], "v1")
        self.assertEqual(note["text"], "请确认这个新文案")
        self.assertEqual(note["state"], {})
        self.assertEqual(note["anchor"], {})
        self.assertIsNone(note["resolution"])
        self.assertEqual(len(note["messages"]), 1)
        msg = note["messages"][0]
        self.assertEqual(msg["id"], "msg-1")
        self.assertEqual(msg["author"], "agent")
        self.assertEqual(msg["version"], "v1")
        self.assertEqual(msg["text"], "请确认这个新文案")
        self.assertNotIn("statusChange", msg)
        self.assertTrue(msg["createdAt"].endswith("Z"))
        self.assertTrue(os.path.exists(target / "feedback.json"))
        # the pre-existing notes were preserved
        self.assertIn("note-legacy", self._notes(target))

    def test_add_note_target_label_page_section(self):
        target = self._make_workbench()
        self._write_doc(target, self._legacy_doc())
        code, out, err = run_cli(
            "add-note", target, "--text", "卡片对比度偏低", "--page", "home", "--section", "cards",
            "--target", "card-one", "--label", "Card one", "--by", "agent",
        )
        self.assertEqual(code, 0, out + err)
        created_id = re.search(r"created (note-\d+)", out).group(1)
        note = self._notes(target)[created_id]
        self.assertEqual(note["state"], {"page": "home", "section": "cards", "scenario": "normal"})
        self.assertEqual(note["anchor"], {"noteId": "card-one", "noteLabel": "Card one"})
        self.assertEqual(note["scene"], "Home · Cards")
        self.assertEqual(note["scenario"], "normal")
        self.assertEqual(note["version"], "v1")
        self.assertEqual(note["status"], "open")
        self.assertEqual(note["messages"][0]["author"], "agent")
        # --label without --target keeps label-only anchor; --page without catalog match falls back
        code, out, err = run_cli("add-note", target, "--text", "只带标签", "--label", "Header", "--page", "unknown/page")
        self.assertEqual(code, 0, out + err)
        created_id2 = re.search(r"created (note-\d+)", out).group(1)
        note2 = self._notes(target)[created_id2]
        self.assertEqual(note2["anchor"], {"noteLabel": "Header"})
        self.assertEqual(note2["scene"], "unknown / page", "uncataloged page/section falls back to page / section")
        self.assertEqual(note2["state"], {"page": "unknown", "section": "page", "scenario": "normal"})
        # --page without section resolves the page-level catalog label
        code, out, err = run_cli("add-note", target, "--text", "整页备注", "--page", "home")
        self.assertEqual(code, 0, out + err)
        created_id3 = re.search(r"created (note-\d+)", out).group(1)
        note3 = self._notes(target)[created_id3]
        self.assertEqual(note3["state"], {"page": "home", "scenario": "normal"})
        self.assertEqual(note3["scene"], "home")

    def test_add_note_resolved_status_and_validation_errors(self):
        target = self._make_workbench()
        self._write_doc(target, self._legacy_doc())
        code, out, err = run_cli("add-note", target, "--text", "已按建议调整间距", "--status", "resolved",
                                 "--by", "agent")
        self.assertEqual(code, 0, out + err)
        created_id = re.search(r"created (note-\d+)", out).group(1)
        note = self._notes(target)[created_id]
        self.assertEqual(note["status"], "resolved")
        self.assertEqual(note["messages"][0]["statusChange"], "resolved")
        self.assertEqual(note["resolution"]["summary"], "已按建议调整间距")
        self.assertEqual(note["resolution"]["resolvedInVersion"], "v1")
        self.assertEqual(note["resolution"]["by"], "agent")

        before = (target / "feedback.json").read_text(encoding="utf-8")
        for args in (
            ("add-note", target, "--text", "  "),
            ("add-note", target, "--text", "x", "--section", "hero"),  # --section needs --page
            ("add-note", target, "--text", "x", "--version", "v9"),  # unknown version (config has only v1)
        ):
            with self.subTest(args=args):
                code, out, err = run_cli(*args)
                self.assertNotEqual(code, 0, f"{args} must be rejected")
        self.assertEqual((target / "feedback.json").read_text(encoding="utf-8"), before)
        # No versions in config -> --version is required
        (target / "protobench.config.js").write_text(
            'window.ProtobenchConfig = {"id":"mr-proto","title":"MR Proto"};\n', encoding="utf-8")
        before2 = (target / "feedback.json").read_text(encoding="utf-8")
        code, out, err = run_cli("add-note", target, "--text", "no version config")
        self.assertNotEqual(code, 0)
        self.assertIn("--version", out + err)
        self.assertEqual((target / "feedback.json").read_text(encoding="utf-8"), before2)
        code, out, err = run_cli("add-note", target, "--text", "explicit version", "--version", "v3")
        self.assertEqual(code, 0, out + err)
        created_id2 = re.search(r"created (note-\d+)", out).group(1)
        self.assertEqual(self._notes(target)[created_id2]["version"], "v3")

    def test_notes_export_md_and_handoff_render_multi_round_messages(self):
        target = self._make_workbench()
        self._write_doc(target, self._legacy_doc())
        run_cli("resolve", target, "note-legacy", "--status", "resolved",
                "--summary", "第一轮修复：对比度提升", "--in-version", "v1")
        run_cli("reply", target, "note-legacy", "--text", "第二轮反馈：悬停仍然发灰", "--by", "user")
        run_cli("resolve", target, "note-legacy", "--status", "resolved",
                "--summary", "第二轮修复：增加 hover 高亮", "--in-version", "v1")

        # notes: full conversation rendered, JSON keeps messages
        code, out, err = run_cli("notes", target)
        self.assertEqual(code, 0, out + err)
        for needle in ("第一轮修复：对比度提升", "第二轮反馈：悬停仍然发灰", "第二轮修复：增加 hover 高亮",
                       "user · v1", "agent · v1 · -> resolved", "4 message(s)"):
            self.assertIn(needle, out)
        code, out, err = run_cli("notes", target, "--json")
        payload = json.loads(out)
        legacy = next(n for n in payload["notes"] if n["id"] == "note-legacy")
        self.assertEqual(legacy["author"], "user")
        self.assertEqual([m["text"] for m in legacy["messages"]],
                         ["CTA 按钮对比度不足", "第一轮修复：对比度提升",
                          "第二轮反馈：悬停仍然发灰", "第二轮修复：增加 hover 高亮"])
        self.assertEqual([m["author"] for m in legacy["messages"]], ["user", "agent", "user", "agent"])
        self.assertEqual([m.get("statusChange") for m in legacy["messages"]],
                         [None, "resolved", None, "resolved"])

        # export-md: Conversation section lists every round
        code, md, err = run_cli("export-md", target)
        self.assertEqual(code, 0, err)
        self.assertIn("### Conversation (4 messages)", md)
        for needle in ("1. **Reviewer**", "2. **Agent** (agent · v1 · status → resolved)",
                       "3. **Reviewer**", "4. **Agent** (agent · v1 · status → resolved)",
                       "第二轮反馈：悬停仍然发灰", "`msg-3`", "`msg-4`"):
            self.assertIn(needle, md)
        self.assertFalse((target / "feedback.md").exists())

        # handoff Markdown + JSON carry the conversation
        code, ho_md, err = run_cli("handoff", target, "--approved", "v1")
        self.assertEqual(code, 0, err)
        self.assertIn("- **Conversation:**", ho_md)
        self.assertIn("[user · v1] 第二轮反馈：悬停仍然发灰", ho_md)
        self.assertIn("[agent · v1 · -> resolved] 第二轮修复：增加 hover 高亮", ho_md)
        code, ho_json, err = run_cli("handoff", target, "--approved", "v1", "--json")
        self.assertEqual(code, 0, err)
        packet = json.loads(ho_json)
        ref = next(n for n in packet["resolved"] if n["id"] == "note-legacy")
        self.assertEqual(ref["author"], "user")
        self.assertEqual(len(ref["messages"]), 4)
        self.assertEqual(ref["messages"][2], {
            "id": "msg-3", "author": "user", "version": "v1", "text": "第二轮反馈：悬停仍然发灰"})
        self.assertEqual(ref["messages"][3]["statusChange"], "resolved")


# ---------------------------------------------------------------------------
# 6. serve HTTP API
# ---------------------------------------------------------------------------
class ServeHttpTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="pb-cli-serve-"))
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))
        self.target = self.tmp / "srv-proto"
        code, _, err = run_cli("init", self.target, "--title", "Srv Proto", "--id", "srv-proto")
        self.assertEqual(code, 0, err)
        self.port = pick_free_port()
        self.base = f"http://127.0.0.1:{self.port}"
        env = os.environ.copy()
        env["PYTHONUTF8"] = "1"
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        self.proc = subprocess.Popen(
            [sys.executable, str(CLI), "serve", str(self.target), "--port", str(self.port), "--no-open"],
            cwd=str(REPO_ROOT), stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env,
        )
        self.addCleanup(self._stop_server)
        deadline = time.time() + 15
        while time.time() < deadline:
            if self.proc.poll() is not None:
                out, err = self.proc.communicate(timeout=5)
                self.fail(f"serve exited early: {out!r} {err!r}")
            try:
                status, body = http_json(self.base + "/api/health", timeout=1.0)
                if status == 200 and body.get("ok"):
                    break
            except Exception:
                time.sleep(0.1)
        else:
            self.fail("serve did not become ready")

    def _stop_server(self):
        if getattr(self, "proc", None) is None:
            return
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        for stream in (self.proc.stdout, self.proc.stderr):
            try:
                stream.close()
            except Exception:
                pass
        self.proc = None

    def test_health_and_static_index(self):
        status, body = http_json(self.base + "/api/health")
        self.assertEqual(status, 200)
        self.assertTrue(body["ok"])
        self.assertEqual(body["tool"], "protobench")
        status, raw = http_raw(self.base + "/")
        self.assertEqual(status, 200)
        self.assertIn(SHELL_MARKER.encode("utf-8"), raw)

    def test_feedback_get_and_post_persists_only_feedback_json(self):
        status, body = http_json(self.base + "/api/feedback")
        self.assertEqual(status, 200)
        self.assertEqual(body["mode"], "server")
        self.assertEqual(body["file"], "feedback.json")
        self.assertEqual(body["data"]["notes"], [])

        payload = {
            "schemaVersion": 2,
            "projectId": "srv-proto",
            "updatedAt": "2026-01-02T03:04:05.000Z",
            "notes": [{
                "id": "note-http-1", "status": "open", "text": "来自浏览器的批注",
                "createdAt": "2026-01-02T03:04:05.000Z", "updatedAt": "2026-01-02T03:04:05.000Z",
                "version": "v1", "scenario": "normal", "scene": "home / hero",
                "state": {"page": "home", "section": "hero"},
                "anchor": {"noteId": "primary-cta", "tag": "button", "rect": {"x": 1, "y": 2, "width": 100, "height": 36},
                           "styles": {"fontSize": "14px"}, "stateAnchors": {"disabled": False}},
                "viewport": {"preset": "fit", "width": None, "height": None},
                "resolution": None,
            }],
        }
        status, body = http_json(
            self.base + "/api/feedback", method="POST", body=payload,
            headers={"Origin": self.base, "Content-Type": "application/json"},
        )
        self.assertEqual(status, 200)
        self.assertEqual(body["count"], 1)

        disk = read_feedback(self.target / "feedback.json")
        self.assertEqual(disk["schemaVersion"], 2)
        self.assertEqual(len(disk["notes"]), 1)
        self.assertEqual(disk["notes"][0]["id"], "note-http-1")
        self.assertEqual(disk["notes"][0]["anchor"]["noteId"], "primary-cta")
        self.assertFalse((self.target / "feedback.md").exists())

        # GET reflects the persisted state
        status, body = http_json(self.base + "/api/feedback")
        self.assertEqual([n["id"] for n in body["data"]["notes"]], ["note-http-1"])

    def _resolved_state_payload(self):
        custom = {
            "page": "board", "section": "release",
            "drawerOpen": True, "selectedId": "task-3", "filter": "todo", "loggedIn": False,
        }
        payload = {
            "schemaVersion": 2, "projectId": "srv-proto",
            "updatedAt": "2026-01-02T03:04:05.000Z",
            "notes": [{
                "id": "note-rs-http", "status": "resolved",
                "createdAt": "2026-01-02T03:04:05.000Z", "updatedAt": "2026-01-02T03:04:05.000Z",
                "version": "v1", "scenario": "normal", "scene": "inbox / all",
                "state": {"page": "inbox", "section": "all", "drawerOpen": False, "selectedId": None},
                "anchor": {"noteId": "primary-cta", "tag": "button"},
                "text": "resolvedState 往返测试",
                "resolution": {
                    "summary": "跨页并保留自定义交互状态", "resolvedInVersion": "v2",
                    "resolvedAt": "2026-01-02T03:04:05.000Z", "by": "agent",
                    "resolvedState": custom,
                },
            }],
        }
        return payload, custom

    def test_feedback_post_get_roundtrips_resolved_state_custom_keys(self):
        payload, custom = self._resolved_state_payload()
        status, body = http_json(
            self.base + "/api/feedback", method="POST", body=payload,
            headers={"Origin": self.base, "Content-Type": "application/json"},
        )
        self.assertEqual(status, 200, body)
        self.assertTrue(body.get("ok"), body)
        # GET (served workbench server) returns the full resolvedState
        status, body = http_json(self.base + "/api/feedback")
        self.assertEqual(status, 200, body)
        note = body["data"]["notes"][0]
        self.assertEqual(note["resolution"]["resolvedState"], custom)
        # on disk as well (schema v2, only feedback.json written)
        disk = read_feedback(self.target / "feedback.json")
        self.assertEqual(disk["notes"][0]["resolution"]["resolvedState"], custom)
        self.assertFalse((self.target / "feedback.md").exists())

    def test_feedback_post_get_roundtrips_messages_and_author(self):
        payload = {
            "schemaVersion": 2, "projectId": "srv-proto",
            "updatedAt": "2026-01-03T03:04:05.000Z",
            "notes": [{
                "id": "note-thread-1", "status": "resolved", "author": "user",
                "createdAt": "2026-01-02T03:04:05.000Z", "updatedAt": "2026-01-03T03:04:05.000Z",
                "version": "v1", "scenario": "normal", "scene": "home / hero",
                "state": {"page": "home", "section": "hero"},
                "anchor": {"noteId": "primary-cta", "noteLabel": "Primary CTA", "tag": "button"},
                "text": "原始反馈：对比度不足",
                "messages": [
                    {"id": "msg-1", "author": "user", "version": "v1", "text": "原始反馈：对比度不足",
                     "createdAt": "2026-01-02T03:04:05.000Z", "updatedAt": "2026-01-02T03:04:05.000Z"},
                    {"id": "msg-2", "author": "agent", "version": "v2", "text": "已提高对比度",
                     "createdAt": "2026-01-02T04:00:00.000Z", "updatedAt": "2026-01-02T04:00:00.000Z",
                     "statusChange": "resolved"},
                    {"id": "msg-3", "author": "user", "version": "v2", "text": "悬停还是不够明显",
                     "createdAt": "2026-01-03T03:00:00.000Z", "updatedAt": "2026-01-03T03:00:00.000Z"},
                ],
                "resolution": {
                    "summary": "已提高对比度", "resolvedInVersion": "v2",
                    "resolvedAt": "2026-01-02T04:00:00.000Z", "by": "agent",
                },
            }],
        }
        status, body = http_json(
            self.base + "/api/feedback", method="POST", body=payload,
            headers={"Origin": self.base, "Content-Type": "application/json"},
        )
        self.assertEqual(status, 200, body)
        # GET from the live server returns the full multi-round thread
        status, body = http_json(self.base + "/api/feedback")
        self.assertEqual(status, 200, body)
        note = body["data"]["notes"][0]
        self.assertEqual(note["author"], "user")
        self.assertEqual(note["text"], "原始反馈：对比度不足")
        self.assertEqual([m["id"] for m in note["messages"]], ["msg-1", "msg-2", "msg-3"])
        self.assertEqual([m["author"] for m in note["messages"]], ["user", "agent", "user"])
        self.assertEqual(note["messages"][1]["statusChange"], "resolved")
        self.assertNotIn("statusChange", note["messages"][2])
        disk = read_feedback(self.target / "feedback.json")
        self.assertEqual([m["text"] for m in disk["notes"][0]["messages"]],
                         ["原始反馈：对比度不足", "已提高对比度", "悬停还是不够明显"])
        self.assertFalse((self.target / "feedback.md").exists())

    def test_feedback_post_sanitizes_messages_and_migrates_legacy_notes(self):
        payload = {
            "schemaVersion": 2, "projectId": "srv-proto",
            "notes": [
                # explicit messages: forbidden keys, bad author/statusChange, empty text, duplicates, long text
                {
                    "id": "note-dirty", "status": "open", "author": "admin",
                    "createdAt": "2026-01-02T03:04:05.000Z", "updatedAt": "2026-01-02T03:04:05.000Z",
                    "text": "legacy duplicate",
                    "messages": [
                        {"id": "m1", "author": "agent", "version": "v2", "text": "hello",
                         "createdAt": "2026-01-02T03:04:05.000Z", "updatedAt": "2026-01-02T03:04:05.000Z",
                         "__proto__": {"polluted": True}, "constructor": "evil", "prototype": [1],
                         "extra": "echoed"},
                        {"id": "m1", "author": "intruder", "text": "second", "statusChange": "bogus"},
                        {"author": "user", "text": "   "},
                        {"author": "user", "text": "x" * 5000},
                    ],
                },
                # legacy note without messages (resolved) -> auto-migrated to msg-1 + msg-2
                {
                    "id": "note-old-resolved", "status": "resolved",
                    "createdAt": "2026-01-01T09:00:00.000Z", "updatedAt": "2026-01-02T09:00:00.000Z",
                    "version": "v1", "text": "旧批注",
                    "resolution": {"summary": "旧总结", "resolvedInVersion": "v2",
                                   "resolvedAt": "2026-01-02T09:00:00.000Z", "by": "agent"},
                },
                # legacy note without resolution or messages -> msg-1 only
                {
                    "id": "note-old-open", "status": "open",
                    "createdAt": "2026-01-01T09:10:00.000Z", "updatedAt": "2026-01-01T09:10:00.000Z",
                    "version": "v1", "text": "旧开放批注", "resolution": None,
                },
            ],
        }
        status, body = http_json(
            self.base + "/api/feedback", method="POST", body=payload,
            headers={"Origin": self.base, "Content-Type": "application/json"},
        )
        self.assertEqual(status, 200, body)
        status, body = http_json(self.base + "/api/feedback")
        self.assertEqual(status, 200, body)
        notes = {n["id"]: n for n in body["data"]["notes"]}
        dirty = notes["note-dirty"]
        self.assertEqual(dirty["author"], "agent", "invalid author falls back to messages[0].author")
        self.assertEqual(dirty["text"], "hello", "text resyncs with messages[0].text")
        self.assertEqual(len(dirty["messages"]), 3)
        self.assertEqual([m["id"] for m in dirty["messages"]][0], "m1")
        self.assertEqual(len({m["id"] for m in dirty["messages"]}), 3, "duplicate message id renamed")
        self.assertEqual(dirty["messages"][0]["author"], "agent")
        self.assertLessEqual(len(dirty["messages"][2]["text"]), 4000)
        self.assertEqual(dirty["messages"][2]["author"], "user")
        self.assertEqual(dirty["messages"][1]["author"], "user")
        self.assertNotIn("statusChange", dirty["messages"][1])
        for bad in ("__proto__", "constructor", "prototype", "extra"):
            self.assertNotIn(bad, dirty["messages"][0])
        self.assertNotIn("polluted", json.dumps(dirty))
        old_resolved = notes["note-old-resolved"]
        self.assertEqual(old_resolved["author"], "user")
        self.assertEqual([(m["id"], m["author"], m["text"], m.get("statusChange"))
                          for m in old_resolved["messages"]],
                         [("msg-1", "user", "旧批注", None), ("msg-2", "agent", "旧总结", "resolved")])
        old_open = notes["note-old-open"]
        self.assertEqual([m["id"] for m in old_open["messages"]], ["msg-1"])
        self.assertEqual(old_open["author"], "user")
        # on-disk JSON has no prototype-polluted entries and valid message shapes
        disk_raw = (self.target / "feedback.json").read_text(encoding="utf-8")
        self.assertNotIn("__proto__", disk_raw)
        self.assertNotIn("polluted", disk_raw)
        disk = json.loads(disk_raw)
        self.assertEqual(disk["schemaVersion"], 2)
        for n in disk["notes"]:
            self.assertIn(n["author"], ("user", "agent"))
            for m in n["messages"]:
                self.assertIn(m["author"], ("user", "agent"))
                self.assertIn(set(m.keys()) - {"statusChange"},
                              ({"id", "author", "version", "text", "createdAt", "updatedAt"},))

    def test_health_reports_tool_version(self):
        status, body = http_json(self.base + "/api/health")
        self.assertEqual(status, 200)
        self.assertEqual(body.get("version"), pb.__version__)

    def test_post_blocks_invalid_origin(self):
        before = (self.target / "feedback.json").read_text(encoding="utf-8")
        payload = {"notes": [{"id": "note-evil", "status": "open", "text": "x"}]}
        status, body = http_json(
            self.base + "/api/feedback", method="POST", body=payload,
            headers={"Origin": "http://evil.example", "Content-Type": "application/json"},
        )
        self.assertEqual(status, 403)
        self.assertFalse(body["ok"])
        self.assertEqual((self.target / "feedback.json").read_text(encoding="utf-8"), before)

    def test_path_traversal_blocked(self):
        # Create a file outside the workbench root that must stay unreachable.
        secret = self.tmp / "secret.txt"
        secret.write_text("top-secret", encoding="utf-8")
        for path in ("/../secret.txt", "/%2e%2e/secret.txt", "/..%2fsecret.txt", "/versions/../../secret.txt"):
            status, raw = http_raw(self.base + path)
            self.assertIn(status, (403, 404), f"{path} -> {status}")
            self.assertNotIn(b"top-secret", raw, path)

    def test_serve_upgrades_legacy_array_feedback(self):
        legacy = [{"id": "legacy-1", "status": "open", "text": "旧数组格式", "comment": "旧字段",
                   "target": {"pbId": "primary-cta", "label": "Primary CTA", "tag": "button"}}]
        (self.target / "feedback.json").write_text(json.dumps(legacy, ensure_ascii=False), encoding="utf-8")
        status, body = http_json(self.base + "/api/feedback")
        self.assertEqual(status, 200)
        data = body["data"]
        self.assertEqual(data["schemaVersion"], 2)
        self.assertEqual(len(data["notes"]), 1)
        note = data["notes"][0]
        self.assertEqual(note["id"], "legacy-1")
        self.assertEqual(note["anchor"]["noteId"], "primary-cta")
        # legacy array was read without rewriting back to disk
        self.assertIsInstance(json.loads((self.target / "feedback.json").read_text(encoding="utf-8")), list)

        # A subsequent POST persists in v2 shape
        status, _ = http_json(self.base + "/api/feedback", method="POST",
                              body={"notes": data["notes"]}, headers={"Origin": self.base})
        self.assertEqual(status, 200)
        disk = read_feedback(self.target / "feedback.json")
        self.assertEqual(disk["schemaVersion"], 2)
        self.assertEqual(disk["notes"][0]["anchor"]["noteId"], "primary-cta")

    def test_unexpected_host_rejected_on_api(self):
        for bad_host in ("evil.example", "evil.example:18474", "127.0.0.1.evil.example", "127.0.0.1:notaport"):
            with self.subTest(host=bad_host):
                status, _hdrs, raw = raw_http(
                    self.port, "GET", "/api/health", headers={"Host": bad_host}
                )
                self.assertEqual(status, 403, f"Host={bad_host}: {raw[:200]!r}")
                body = json.loads(raw.decode("utf-8"))
                self.assertFalse(body["ok"])
                self.assertIn("host", body["error"].lower())
                status, _hdrs, raw = raw_http(
                    self.port, "POST", "/api/feedback",
                    headers={"Host": bad_host, "Origin": self.base, "Content-Type": "application/json"},
                    body=b'{"notes":[]}',
                )
                self.assertEqual(status, 403, f"POST Host={bad_host}: {raw[:200]!r}")
        # Loopback hosts stay allowed.
        for good_host in (f"127.0.0.1:{self.port}", f"localhost:{self.port}"):
            status, _hdrs, raw = raw_http(self.port, "GET", "/api/health", headers={"Host": good_host})
            self.assertEqual(status, 200, f"Host={good_host}: {raw[:200]!r}")
        # Static files are not Host-gated.
        status, _hdrs, _raw = raw_http(self.port, "GET", "/index.html", headers={"Host": "weird.example"})
        self.assertEqual(status, 200)

    def test_corrupt_feedback_returns_500_json(self):
        bad = self.target / "feedback.json"
        bad.write_text("{ this is not json", encoding="utf-8")
        status, body = http_json(self.base + "/api/feedback")
        self.assertEqual(status, 500)
        self.assertIsInstance(body, dict)
        self.assertFalse(body["ok"])
        self.assertIn("error", body)
        # Never silently answers with an empty note list.
        self.assertNotIn("data", body)
        # The corrupt file is left untouched (never wiped by a read).
        self.assertEqual(bad.read_text(encoding="utf-8"), "{ this is not json")

    def test_health_includes_shell_marker(self):
        status, body = http_json(self.base + "/api/health")
        self.assertEqual(status, 200)
        self.assertEqual(body.get("shell"), "protobench-v1")
        self.assertEqual(body.get("tool"), "protobench")
        self.assertTrue(body.get("ok"))

    def test_directory_index_favicon_and_versions(self):
        # /versions/v1/ resolves index.html
        status, raw = http_raw(self.base + "/versions/v1/")
        self.assertEqual(status, 200)
        self.assertIn(b'data-pb-id="primary-cta"', raw)
        # /favicon.ico answers 204 No Content
        status, raw = http_raw(self.base + "/favicon.ico")
        self.assertEqual(status, 204)
        self.assertEqual(raw, b"")
        # directory without a trailing slash on a nested static dir
        status, raw = http_raw(self.base + "/versions/v1")
        self.assertIn(status, (200, 301, 302, 404))

    # -- POST /api/screenshot (one-click pure Demo screenshot API) ----------
    def _png_signature(self, data: bytes) -> bool:
        return data.startswith(b"\x89PNG\r\n\x1a\n")

    def _png_dimensions(self, data: bytes):
        """Read the IHDR width/height from raw PNG bytes (magic + CRC-free)."""
        self.assertTrue(self._png_signature(data), f"not a PNG: {data[:16]!r}")
        # bytes 12..16 == 'IHDR', 16..24 == width, height (big-endian uint32)
        if len(data) >= 24 and data[12:16] == b"IHDR":
            return struct.unpack(">II", data[16:24])
        # Fall back: scan for the IHDR chunk (some encoders insert other chunks first).
        idx = data.find(b"IHDR")
        self.assertNotEqual(idx, -1, "PNG has no IHDR chunk")
        return struct.unpack(">II", data[idx + 4 : idx + 12])

    def test_health_includes_screenshot_capability(self):
        status, body = http_json(self.base + "/api/health")
        self.assertEqual(status, 200)
        self.assertIs(body.get("screenshot"), True, f"/api/health must advertise screenshot: true: {body}")

    def test_screenshot_api_project_saves_valid_png(self):
        shots_dir = self.target / "_screenshots"
        self.assertFalse(shots_dir.exists(), "no _screenshots dir should exist before capture")
        payload = {"version": "v1", "scenario": "normal", "saveTo": "project", "width": 800, "height": 600}
        status, body = http_json(self.base + "/api/screenshot", method="POST", body=payload,
                                 headers={"Origin": self.base, "Content-Type": "application/json"}, timeout=90.0)
        self.assertEqual(status, 200, body)
        self.assertTrue(body.get("ok"), body)
        self.assertIn("filename", body)
        self.assertTrue(str(body["filename"]).endswith(".png"), body)
        saved = body.get("savedPath")
        self.assertTrue(str(saved).startswith("_screenshots/"), body)
        self.assertEqual(saved, "_screenshots/" + body["filename"])
        # Dimensions reported match the request (clamped to sane bounds).
        self.assertEqual(body.get("width"), 800, body)
        self.assertEqual(body.get("height"), 600, body)
        # The PNG must really exist inside the target workbench's _screenshots folder.
        dest = self.target / saved
        self.assertTrue(dest.is_file(), f"missing saved PNG: {dest}")
        raw = dest.read_bytes()
        self.assertTrue(self._png_signature(raw), "saved file lacks the PNG signature")
        w, h = self._png_dimensions(raw)
        self.assertEqual((w, h), (800, 600), f"PNG IHDR dimensions should equal the requested viewport: {(w, h)}")
        self.assertGreater(len(raw), 1000, "PNG looks empty")
        self.assertEqual(body.get("bytes"), len(raw), "reported bytes must match the file")
        # feedback.json must be untouched (screenshot API writes only _screenshots/).
        self.assertFalse((self.target / "feedback.md").exists())

    def test_screenshot_api_bytes_returns_base64_without_writing(self):
        shots_dir = self.target / "_screenshots"
        payload = {"version": "v1", "scenario": "normal", "saveTo": "bytes", "width": 640, "height": 480}
        status, body = http_json(self.base + "/api/screenshot", method="POST", body=payload,
                                 headers={"Origin": self.base, "Content-Type": "application/json"}, timeout=90.0)
        self.assertEqual(status, 200, body)
        self.assertTrue(body.get("ok"), body)
        b64 = body.get("pngBase64")
        self.assertIsInstance(b64, str, f"saveTo:bytes must return pngBase64: {list(body)}")
        raw = base64.b64decode(b64)
        self.assertTrue(self._png_signature(raw), "pngBase64 does not decode to a PNG header")
        w, h = self._png_dimensions(raw)
        self.assertEqual((w, h), (640, 480))
        self.assertEqual(body.get("bytes"), len(raw))
        self.assertNotIn("savedPath", body, "bytes mode must not expose a savedPath")
        # bytes mode MUST NOT create any file (or the _screenshots dir) inside the workbench.
        self.assertFalse(shots_dir.exists() and any(shots_dir.iterdir()),
                         f"bytes mode wrote files: {list(shots_dir.glob('*')) if shots_dir.exists() else []}")

    def test_screenshot_api_security_and_validation(self):
        # (1) bad Host header -> 403
        for bad_host in ("evil.example", "evil.example:18474", "127.0.0.1.evil.example"):
            with self.subTest(host=bad_host):
                status, _h, raw = raw_http(
                    self.port, "POST", "/api/screenshot",
                    headers={"Host": bad_host, "Origin": self.base, "Content-Type": "application/json"},
                    body=b'{"version":"v1"}',
                )
                self.assertEqual(status, 403, f"Host={bad_host}: {raw[:200]!r}")
                self.assertFalse(json.loads(raw.decode("utf-8"))["ok"])
        # (2) bad Origin header -> 403
        status, body = http_json(self.base + "/api/screenshot", method="POST",
                                 body={"version": "v1", "saveTo": "bytes"},
                                 headers={"Origin": "http://evil.example", "Content-Type": "application/json"})
        self.assertEqual(status, 403, body)
        self.assertFalse(body["ok"])
        # (3) traversal / invalid version ids -> 400
        for bad_version in ("../etc", "v1/../../etc/passwd", "..", ".", "v 1", "v1\\..\\x", ""):
            with self.subTest(version=bad_version):
                status, body = http_json(self.base + "/api/screenshot", method="POST",
                                         body={"version": bad_version, "saveTo": "bytes"},
                                         headers={"Origin": self.base, "Content-Type": "application/json"})
                self.assertEqual(status, 400, f"version={bad_version!r}: {body}")
                self.assertFalse(body["ok"])
        # (4) syntactically valid but unknown version -> 400
        status, body = http_json(self.base + "/api/screenshot", method="POST",
                                 body={"version": "v999", "saveTo": "bytes"},
                                 headers={"Origin": self.base, "Content-Type": "application/json"})
        self.assertEqual(status, 400, body)
        self.assertFalse(body["ok"])
        # (5) invalid JSON body -> 400
        status, _h, raw = raw_http(
            self.port, "POST", "/api/screenshot",
            headers={"Host": f"127.0.0.1:{self.port}", "Origin": self.base, "Content-Type": "application/json"},
            body=b"{not json at all",
        )
        self.assertEqual(status, 400, raw[:200])
        self.assertFalse(json.loads(raw.decode("utf-8"))["ok"])
        # (6) invalid saveTo -> 400
        status, body = http_json(self.base + "/api/screenshot", method="POST",
                                 body={"version": "v1", "saveTo": "somewhere"},
                                 headers={"Origin": self.base, "Content-Type": "application/json"})
        self.assertEqual(status, 400, body)
        self.assertFalse(body["ok"])

    def test_screenshot_api_control_history_replay(self):
        # `controlHistory` replays simulator controls inside the captured Demo page:
        # the capture must still succeed cleanly (HTTP 200, valid PNG) even when the
        # replay list names a control id this starter demo does not declare.
        payload = {
            "version": "v1", "scenario": "normal", "saveTo": "bytes", "width": 800, "height": 600,
            "controlHistory": [{"id": "sim-burst-5", "value": True}],
        }
        status, body = http_json(self.base + "/api/screenshot", method="POST", body=payload,
                                 headers={"Origin": self.base, "Content-Type": "application/json"}, timeout=90.0)
        self.assertEqual(status, 200, body)
        self.assertTrue(body.get("ok"), body)
        raw = base64.b64decode(body.get("pngBase64") or "")
        self.assertTrue(self._png_signature(raw), "controlHistory replay must still produce a valid PNG")
        w, h = self._png_dimensions(raw)
        self.assertEqual((w, h), (800, 600))


class StandaloneServePyTests(unittest.TestCase):
    """Parity checks for the standalone ``assets/shell/serve.py`` shipped in workbenches."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="pb-cli-servepy-"))
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))
        self.target = self.tmp / "servepy-proto"
        code, _, err = run_cli("init", self.target, "--title", "ServePy", "--id", "servepy-proto")
        self.assertEqual(code, 0, err)
        self.port = pick_free_port()
        self.base = f"http://127.0.0.1:{self.port}"
        env = os.environ.copy()
        env["PYTHONUTF8"] = "1"
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        self.proc = subprocess.Popen(
            [sys.executable, "-B", str(self.target / "serve.py"), "--port", str(self.port), "--no-open"],
            cwd=str(self.target), stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env,
        )
        self.addCleanup(self._stop)
        body = wait_for_http(self.base + "/api/health", self.proc)
        self.assertTrue(body.get("ok"))

    def _stop(self):
        proc = getattr(self, "proc", None)
        if proc is None:
            return
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
        for stream in (proc.stdout, proc.stderr):
            try:
                stream.close()
            except Exception:
                pass
        self.proc = None

    def test_health_shell_and_404s(self):
        status, body = http_json(self.base + "/api/health")
        self.assertEqual(status, 200)
        self.assertEqual(body.get("shell"), "protobench-v1")
        status, raw = http_raw(self.base + "/favicon.ico")
        self.assertEqual(status, 204)
        status, raw = http_raw(self.base + "/versions/v1/")
        self.assertEqual(status, 200)
        self.assertIn(b"primary-cta", raw)

    # -- POST /api/screenshot parity on the standalone serve.py ------------
    def _png_signature(self, data: bytes) -> bool:
        return data.startswith(b"\x89PNG\r\n\x1a\n")

    def _png_dimensions(self, data: bytes):
        self.assertTrue(self._png_signature(data), f"not a PNG: {data[:16]!r}")
        idx = data.find(b"IHDR")
        self.assertNotEqual(idx, -1, "PNG has no IHDR chunk")
        return struct.unpack(">II", data[idx + 4 : idx + 12])

    def test_health_includes_screenshot_flag(self):
        status, body = http_json(self.base + "/api/health")
        self.assertEqual(status, 200)
        self.assertIs(body.get("screenshot"), True, f"standalone /api/health must advertise screenshot: true: {body}")

    def test_screenshot_api_project_and_bytes(self):
        shots_dir = self.target / "_screenshots"
        # (a) saveTo: project -> writes <target>/_screenshots/<filename>
        payload = {"version": "v1", "scenario": "normal", "saveTo": "project", "width": 800, "height": 600}
        status, body = http_json(self.base + "/api/screenshot", method="POST", body=payload,
                                 headers={"Origin": self.base, "Content-Type": "application/json"}, timeout=90.0)
        self.assertEqual(status, 200, body)
        self.assertTrue(body.get("ok"), body)
        self.assertTrue(str(body.get("savedPath", "")).startswith("_screenshots/"), body)
        dest = self.target / body["savedPath"]
        self.assertTrue(dest.is_file(), f"standalone serve.py did not write the PNG: {dest}")
        raw = dest.read_bytes()
        self.assertTrue(self._png_signature(raw), "saved standalone PNG lacks the PNG signature")
        self.assertEqual(self._png_dimensions(raw), (800, 600), "standalone PNG dims mismatch")
        self.assertEqual(body.get("bytes"), len(raw))

        # (b) saveTo: bytes -> base64 payload, no new file appears
        before = sorted(p.name for p in shots_dir.glob("*")) if shots_dir.exists() else []
        status, body = http_json(self.base + "/api/screenshot", method="POST",
                                 body={"version": "v1", "scenario": "normal", "saveTo": "bytes", "width": 640, "height": 480},
                                 headers={"Origin": self.base, "Content-Type": "application/json"}, timeout=90.0)
        self.assertEqual(status, 200, body)
        self.assertTrue(body.get("ok"), body)
        decoded = base64.b64decode(body.get("pngBase64") or "")
        self.assertTrue(self._png_signature(decoded), "standalone pngBase64 is not a PNG")
        self.assertEqual(self._png_dimensions(decoded), (640, 480))
        self.assertNotIn("savedPath", body)
        after = sorted(p.name for p in shots_dir.glob("*")) if shots_dir.exists() else []
        self.assertEqual(before, after, f"saveTo:bytes wrote files inside _screenshots: {after}")

    def test_screenshot_api_security_and_control_history(self):
        # Bad Host -> 403
        status, _h, raw = raw_http(
            self.port, "POST", "/api/screenshot",
            headers={"Host": "evil.example", "Origin": self.base, "Content-Type": "application/json"},
            body=b'{"version":"v1"}',
        )
        self.assertEqual(status, 403, raw[:200])
        self.assertFalse(json.loads(raw.decode("utf-8"))["ok"])
        # Bad Origin -> 403
        status, body = http_json(self.base + "/api/screenshot", method="POST",
                                 body={"version": "v1", "saveTo": "bytes"},
                                 headers={"Origin": "http://evil.example", "Content-Type": "application/json"})
        self.assertEqual(status, 403, body)
        self.assertFalse(body["ok"])
        # Traversal version -> 400
        status, body = http_json(self.base + "/api/screenshot", method="POST",
                                 body={"version": "../etc", "saveTo": "bytes"},
                                 headers={"Origin": self.base, "Content-Type": "application/json"})
        self.assertEqual(status, 400, body)
        self.assertFalse(body["ok"])
        # Invalid JSON -> 400
        status, _h, raw = raw_http(
            self.port, "POST", "/api/screenshot",
            headers={"Host": f"127.0.0.1:{self.port}", "Origin": self.base, "Content-Type": "application/json"},
            body=b"{oops",
        )
        self.assertEqual(status, 400, raw[:200])
        self.assertFalse(json.loads(raw.decode("utf-8"))["ok"])
        # controlHistory replay -> 200 valid PNG
        payload = {
            "version": "v1", "scenario": "normal", "saveTo": "bytes", "width": 800, "height": 600,
            "controlHistory": [{"id": "sim-burst-5", "value": True}],
        }
        status, body = http_json(self.base + "/api/screenshot", method="POST", body=payload,
                                 headers={"Origin": self.base, "Content-Type": "application/json"}, timeout=90.0)
        self.assertEqual(status, 200, body)
        self.assertTrue(body.get("ok"), body)
        self.assertTrue(self._png_signature(base64.b64decode(body.get("pngBase64") or "")))

    def test_corrupt_feedback_returns_500(self):
        (self.target / "feedback.json").write_text("not json at all", encoding="utf-8")
        status, body = http_json(self.base + "/api/feedback")
        self.assertEqual(status, 500)
        self.assertFalse(body["ok"])
        self.assertIn("error", body)
        self.assertNotIn("data", body)

    def test_unexpected_host_403(self):
        status, _h, raw = raw_http(self.port, "GET", "/api/health", headers={"Host": "evil.example"})
        self.assertEqual(status, 403)
        self.assertFalse(json.loads(raw.decode("utf-8"))["ok"])

    def test_legacy_note_field_migration(self):
        legacy = [{
            "id": "legacy-7", "status": "open", "comment": "旧版字段评论",
            "page": "inbox", "section": "all",
            "target": {"pbId": "btn-new-task", "label": "新建任务", "tag": "button"},
            "visual": {"rect": {"x": 1, "y": 2, "width": 30, "height": 40}, "styles": {"fontSize": "12px"}},
        }]
        (self.target / "feedback.json").write_text(json.dumps(legacy, ensure_ascii=False), encoding="utf-8")
        status, body = http_json(self.base + "/api/feedback")
        self.assertEqual(status, 200)
        note = body["data"]["notes"][0]
        self.assertEqual(note["text"], "旧版字段评论")
        self.assertEqual(note["anchor"]["noteId"], "btn-new-task")
        self.assertEqual(note["anchor"]["noteLabel"], "新建任务")
        self.assertEqual(note["state"], {"page": "inbox", "section": "all"})
        self.assertEqual(note["anchor"]["rect"]["width"], 30)

    def test_standalone_feedback_roundtrips_resolved_state_custom_keys(self):
        custom = {
            "page": "board", "section": "release",
            "drawerOpen": True, "selectedId": "task-3", "filter": "todo", "loggedIn": False,
        }
        payload = {
            "schemaVersion": 2, "projectId": "servepy-proto",
            "updatedAt": "2026-01-02T03:04:05.000Z",
            "notes": [{
                "id": "note-rs-standalone", "status": "resolved",
                "createdAt": "2026-01-02T03:04:05.000Z", "updatedAt": "2026-01-02T03:04:05.000Z",
                "version": "v1", "scenario": "normal", "scene": "inbox / all",
                "state": {"page": "inbox", "section": "all", "drawerOpen": False},
                "anchor": {"noteId": "primary-cta", "tag": "button"},
                "text": "standalone serve.py resolvedState 往返",
                "resolution": {
                    "summary": "跨页并保留自定义交互状态", "resolvedInVersion": "v2",
                    "resolvedAt": "2026-01-02T03:04:05.000Z", "by": "agent",
                    "resolvedState": custom,
                },
            }],
        }
        status, body = http_json(
            self.base + "/api/feedback", method="POST", body=payload,
            headers={"Origin": self.base, "Content-Type": "application/json"},
        )
        self.assertEqual(status, 200, body)
        self.assertTrue(body.get("ok"), body)
        # GET from the live standalone serve.py preserves every custom key
        status, body = http_json(self.base + "/api/feedback")
        self.assertEqual(status, 200, body)
        self.assertEqual(body["data"]["notes"][0]["resolution"]["resolvedState"], custom)
        disk = read_feedback(self.target / "feedback.json")
        self.assertEqual(disk["notes"][0]["resolution"]["resolvedState"], custom)

    def test_standalone_health_reports_version_parity(self):
        status, body = http_json(self.base + "/api/health")
        self.assertEqual(status, 200)
        self.assertEqual(body.get("version"), pb.__version__)

    def test_legacy_resolved_route_string_upgrades_to_resolved_state(self):
        # A note carrying the legacy string alias `resolvedRoute` (no
        # resolvedState object) normalizes to resolution.resolvedState.
        doc = read_feedback(EXAMPLE / "feedback.json")
        doc["notes"][0]["resolution"]["resolvedRoute"] = "settings/shortcuts"
        doc["notes"][0]["resolution"].pop("resolvedState", None)
        (self.target / "feedback.json").write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
        status, body = http_json(self.base + "/api/feedback")
        self.assertEqual(status, 200, body)
        note = body["data"]["notes"][0]
        self.assertEqual(note["resolution"]["resolvedState"], {"page": "settings", "section": "shortcuts"})
        self.assertNotIn("resolvedRoute", note["resolution"])

    def test_standalone_feedback_roundtrips_messages_author_and_migrates_legacy(self):
        # 1) legacy note (no messages) served by the standalone serve.py
        legacy_doc = read_feedback(EXAMPLE / "feedback.json")
        legacy_doc["notes"] = [
            {"id": "legacy-m", "status": "open", "createdAt": "2026-01-01T09:00:00.000Z",
             "updatedAt": "2026-01-01T09:00:00.000Z", "version": "v1", "text": "旧版仅文本",
             "resolution": None},
            {"id": "legacy-r", "status": "resolved", "createdAt": "2026-01-01T09:00:00.000Z",
             "updatedAt": "2026-01-02T09:00:00.000Z", "version": "v1", "text": "旧版已解决",
             "resolution": {"summary": "已修复", "resolvedInVersion": "v2",
                            "resolvedAt": "2026-01-02T09:00:00.000Z", "by": "agent"}},
        ]
        (self.target / "feedback.json").write_text(
            json.dumps(legacy_doc, ensure_ascii=False, indent=2), encoding="utf-8")
        status, body = http_json(self.base + "/api/feedback")
        self.assertEqual(status, 200, body)
        notes = {n["id"]: n for n in body["data"]["notes"]}
        self.assertEqual(notes["legacy-m"]["messages"], [{
            "id": "msg-1", "author": "user", "version": "v1", "text": "旧版仅文本",
            "createdAt": "2026-01-01T09:00:00.000Z", "updatedAt": "2026-01-01T09:00:00.000Z"}])
        self.assertEqual(notes["legacy-r"]["messages"][1], {
            "id": "msg-2", "author": "agent", "version": "v2", "text": "已修复",
            "createdAt": "2026-01-02T09:00:00.000Z", "updatedAt": "2026-01-02T09:00:00.000Z",
            "statusChange": "resolved"})
        self.assertEqual(notes["legacy-m"]["author"], "user")

        # 2) POST explicit multi-round messages + forbidden keys -> sanitized round-trip
        payload = {
            "schemaVersion": 2, "projectId": "servepy-proto",
            "updatedAt": "2026-01-03T03:04:05.000Z",
            "notes": [{
                "id": "note-thread-sa", "status": "open", "author": "agent",
                "createdAt": "2026-01-02T03:04:05.000Z", "updatedAt": "2026-01-03T03:04:05.000Z",
                "version": "v1", "text": "Agent 主动提问",
                "messages": [
                    {"id": "msg-1", "author": "agent", "version": "v1", "text": "Agent 主动提问",
                     "createdAt": "2026-01-02T03:04:05.000Z", "updatedAt": "2026-01-02T03:04:05.000Z",
                     "__proto__": {"x": 1}, "constructor": "bad"},
                    {"id": "msg-2", "author": "user", "version": "v1", "text": "回复：可以接受",
                     "createdAt": "2026-01-03T03:00:00.000Z", "updatedAt": "2026-01-03T03:00:00.000Z"},
                    {"id": "msg-2", "author": "bogus", "text": "重名", "statusChange": "weird"},
                    {"author": "agent", "text": ""},
                ],
                "resolution": None,
            }],
        }
        status, body = http_json(
            self.base + "/api/feedback", method="POST", body=payload,
            headers={"Origin": self.base, "Content-Type": "application/json"},
        )
        self.assertEqual(status, 200, body)
        self.assertTrue(body.get("ok"), body)
        status, body = http_json(self.base + "/api/feedback")
        self.assertEqual(status, 200, body)
        note = body["data"]["notes"][0]
        self.assertEqual(note["author"], "agent")
        self.assertEqual(note["text"], "Agent 主动提问")
        self.assertEqual(len(note["messages"]), 3)
        self.assertEqual([m["author"] for m in note["messages"]], ["agent", "user", "user"])
        self.assertEqual(len({m["id"] for m in note["messages"]}), 3)
        for bad in ("__proto__", "constructor", "prototype"):
            self.assertNotIn(bad, note["messages"][0])
        self.assertNotIn("statusChange", note["messages"][2])
        disk = read_feedback(self.target / "feedback.json")
        self.assertEqual(disk["notes"][0]["messages"][1]["text"], "回复：可以接受")
        self.assertEqual(disk["notes"][0]["author"], "agent")

    def test_concurrent_posts_succeed_without_corruption(self):
        results = []
        errors = []

        def worker(i):
            try:
                payload = {
                    "schemaVersion": 2, "projectId": "servepy-proto",
                    "updatedAt": "2026-01-02T03:04:05.000Z",
                    "notes": [{"id": f"note-c-{i}", "status": "open", "text": f"concurrent {i}",
                               "createdAt": "2026-01-02T03:04:05.000Z", "updatedAt": "2026-01-02T03:04:05.000Z"}],
                }
                status, body = http_json(self.base + "/api/feedback", method="POST", body=payload,
                                           headers={"Origin": self.base, "Content-Type": "application/json"})
                results.append((status, body))
            except Exception as exc:  # pragma: no cover - failure diagnostic
                errors.append(repr(exc))

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=20)
        self.assertEqual(errors, [])
        self.assertEqual(len(results), 8)
        for status, body in results:
            self.assertEqual(status, 200, body)
            self.assertTrue(body.get("ok"), body)
        disk = read_feedback(self.target / "feedback.json")
        self.assertEqual(disk["schemaVersion"], 2)
        # Concurrent POSTs each send a full document; the file must end up as ONE
        # valid, uncorrupted v2 doc holding one of the posted notes (last writer
        # wins) — ids keep whatever valid client id the shell generated.
        self.assertEqual(len(disk["notes"]), 1)
        self.assertRegex(disk["notes"][0]["id"], r"^note-c-\d+$")
        self.assertTrue(str(disk["notes"][0].get("text", "")).startswith("concurrent "))

    def test_cmd_serve_picks_next_free_port_when_requested_busy(self):
        # Occupy a port then run `protobench.py serve <dir> --port <busy> --no-open`.
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as blocker:
            blocker.bind(("127.0.0.1", 0))
            blocker.listen(1)
            busy = blocker.getsockname()[1]
            env = os.environ.copy()
            env["PYTHONUTF8"] = "1"
            env["PYTHONDONTWRITEBYTECODE"] = "1"
            env["PYTHONUNBUFFERED"] = "1"
            # `-u` + PYTHONUNBUFFERED: the banner must reach a piped parent
            # immediately (regression guard for the missing flush=True bug).
            proc = subprocess.Popen(
                [sys.executable, "-B", "-u", str(CLI), "serve", str(self.target),
                 "--port", str(busy), "--no-open"],
                cwd=str(REPO_ROOT), stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env,
            )
            lines: list[bytes] = []
            reader_error: list[BaseException] = []

            def _reader():
                # Daemon thread drains stdout so a broken banner can never hang
                # the test on a blocking readline().
                try:
                    for chunk in iter(proc.stdout.readline, b""):
                        lines.append(chunk)
                except BaseException as exc:  # pragma: no cover - diagnostic only
                    reader_error.append(exc)

            reader = threading.Thread(target=_reader, name="serve-stdout-reader", daemon=True)
            reader.start()
            try:
                deadline = time.time() + 15
                actual = None
                while time.time() < deadline and proc.poll() is None:
                    joined = b"".join(lines)
                    m = re.search(rb"workbench: http://127\.0\.0\.1:(\d+)/", joined)
                    if m:
                        actual = int(m.group(1))
                        break
                    time.sleep(0.05)
                if actual is None:
                    # Last chance: the process may have died and flushed on exit.
                    reader.join(timeout=1.0)
                    m = re.search(rb"workbench: http://127\.0\.0\.1:(\d+)/", b"".join(lines))
                    if m:
                        actual = int(m.group(1))
                self.assertEqual(reader_error, [], f"stdout reader failed: {reader_error!r}")
                self.assertIsNotNone(
                    actual,
                    "serve did not print its URL; stdout="
                    + repr(b"".join(lines)[:2000]),
                )
                self.assertNotEqual(actual, busy, "serve must not reuse an occupied port")
                self.assertGreater(actual, busy)
                body = wait_for_http(f"http://127.0.0.1:{actual}/api/health", proc)
                self.assertEqual(body.get("shell"), "protobench-v1")
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                for stream in (proc.stdout, proc.stderr):
                    try:
                        stream.close()
                    except Exception:
                        pass
                reader.join(timeout=2.0)


# ---------------------------------------------------------------------------
# 7. clean
# ---------------------------------------------------------------------------
class CleanTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="pb-cli-clean-"))
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))

    def _make_proto(self, name="clean-proto"):
        target = self.tmp / name
        code, _, err = run_cli("init", target, "--title", "Clean Proto", "--id", "clean-proto")
        self.assertEqual(code, 0, err)
        return target

    def test_clean_refuses_non_protobench_directory(self):
        plain = self.tmp / "plain"
        plain.mkdir()
        (plain / "index.html").write_text("<html><body>not a workbench</body></html>", encoding="utf-8")
        code, out, err = run_cli("clean", plain, "--yes")
        self.assertNotEqual(code, 0)
        self.assertIn("protobench", (out + err).lower() or (out + err))
        self.assertTrue((plain / "index.html").is_file(), "must not delete non-protobench dir")

        # Missing index.html entirely
        empty = self.tmp / "empty"
        empty.mkdir()
        code, out, err = run_cli("clean", empty, "--yes")
        self.assertNotEqual(code, 0)
        self.assertTrue(empty.is_dir())

    def test_clean_dry_run_keeps_directory_intact(self):
        target = self._make_proto()
        code, out, err = run_cli("clean", target, "--dry-run")
        self.assertEqual(code, 0, err)
        self.assertIn("dry-run", out)
        self.assertIn("Would remove", out)
        self.assertTrue(target.is_dir())
        self.assertTrue((target / "feedback.json").is_file())

    def test_clean_without_yes_does_not_delete(self):
        target = self._make_proto()
        code, out, err = run_cli("clean", target)
        self.assertEqual(code, 0, err)
        self.assertIn("--yes", out)
        self.assertTrue(target.is_dir())

    def test_clean_keep_feedback_json_then_yes(self):
        target = self._make_proto()
        fb = read_feedback(target / "feedback.json")
        fb["notes"] = [{"id": "note-archive-1", "status": "open", "text": "存档"}]
        (target / "feedback.json").write_text(json.dumps(fb, ensure_ascii=False), encoding="utf-8")

        dest = self.tmp / "archive" / "feedback-archive.json"
        # Without --yes the command only previews: it must NOT create the
        # archive destination (no filesystem side effects before confirmation).
        code, out, err = run_cli("clean", target, "--keep-feedback", dest)
        self.assertEqual(code, 0, err)
        self.assertIn("--yes", out)
        self.assertTrue(target.is_dir())
        self.assertTrue((target / "feedback.json").is_file())
        self.assertFalse(dest.exists(), "clean without --yes must not write --keep-feedback")
        self.assertFalse(dest.parent.exists(), "clean without --yes must not create the archive parent dir")

        # --dry-run with --keep-feedback is likewise side-effect free.
        code, out, err = run_cli("clean", target, "--dry-run", "--keep-feedback", dest)
        self.assertEqual(code, 0, err)
        self.assertIn("dry-run", out)
        self.assertFalse(dest.exists(), "clean --dry-run must not write --keep-feedback")
        self.assertTrue(target.is_dir())

        # <dest> inside the target is refused even with --yes, and nothing is deleted.
        inside = target / "archive-inside.json"
        code, out, err = run_cli("clean", target, "--keep-feedback", inside, "--yes")
        self.assertNotEqual(code, 0, "clean --yes --keep-feedback inside target must fail non-zero")
        self.assertIn("inside", (out + err).lower())
        self.assertTrue(target.is_dir(), "refused clean must leave target intact")
        self.assertTrue((target / "feedback.json").is_file())
        self.assertFalse(inside.exists())

        code, out, err = run_cli("clean", target, "--keep-feedback", dest, "--yes")
        self.assertEqual(code, 0, err)
        self.assertTrue(dest.is_file())
        archived = read_feedback(dest)
        self.assertEqual(archived["notes"][0]["id"], "note-archive-1")
        self.assertFalse(target.exists(), "target must be removed after --yes")

    def test_clean_warns_when_open_notes_remain(self):
        target = self._make_proto("warn-proto")
        fb = read_feedback(target / "feedback.json")
        fb["notes"] = [
            {"id": "note-open-1", "status": "open", "text": "still open"},
            {"id": "note-open-2", "status": "open", "text": "also open"},
            {"id": "note-done-1", "status": "resolved", "text": "done", "resolution": {"summary": "fixed"}},
        ]
        (target / "feedback.json").write_text(json.dumps(fb, ensure_ascii=False), encoding="utf-8")

        # Preview path warns loudly about unresolved notes.
        code, out, err = run_cli("clean", target, "--dry-run")
        self.assertEqual(code, 0, err)
        self.assertIn("WARNING", out)
        self.assertIn("2 open note(s)", out)
        self.assertIn("open 2", out)

        # Non-dry-run guard without --yes also warns and leaves the workbench in place.
        code, out, err = run_cli("clean", target)
        self.assertEqual(code, 0, err)
        self.assertRegex(out, r"WARNING.*open note")
        self.assertTrue(target.is_dir())

        # A workbench with no open notes does not warn.
        fb["notes"] = [n for n in fb["notes"] if n["status"] != "open"]
        (target / "feedback.json").write_text(json.dumps(fb, ensure_ascii=False), encoding="utf-8")
        code, out, err = run_cli("clean", target, "--dry-run")
        self.assertEqual(code, 0, err)
        self.assertNotIn("WARNING", out)
        self.assertIn("open 0", out)

    def test_clean_keep_feedback_markdown_renders_md(self):
        target = self._make_proto()
        fb = read_feedback(target / "feedback.json")
        fb["notes"] = [{
            "id": "note-md-1", "status": "open", "text": "导出为 Markdown",
            "anchor": {"noteId": "primary-cta", "tag": "button", "rect": {"x": 10, "y": 20, "width": 80, "height": 30}},
        }]
        (target / "feedback.json").write_text(json.dumps(fb, ensure_ascii=False), encoding="utf-8")
        dest = self.tmp / "decisions.md"
        code, out, err = run_cli("clean", target, "--keep-feedback", dest, "--yes")
        self.assertEqual(code, 0, err)
        self.assertTrue(dest.is_file())
        md = dest.read_text(encoding="utf-8")
        self.assertIn("note-md-1", md)
        self.assertIn("导出为 Markdown", md)
        self.assertFalse(target.exists())

    def test_clean_yes_removes_gitignore(self):
        target = self._make_proto()
        self.assertTrue((target / ".gitignore").is_file(), "precondition: init wrote .gitignore")
        code, out, err = run_cli("clean", target, "--yes")
        self.assertEqual(code, 0, err)
        self.assertFalse(target.exists(), "clean --yes must remove the whole workbench including .gitignore")


# ---------------------------------------------------------------------------
# 7b. headless launch flags — Windows blank-password LogonUser probe fix
#     (Chromium #541310282 / #562403601: Event 4625 / 4740 account lockout)
# ---------------------------------------------------------------------------
WIN_DISABLE_FEATURES = ("AutofillAiWalletPrivatePasses", "AutofillAmbientAutofill")
WIN_DISABLE_FLAG = "--disable-features=AutofillAiWalletPrivatePasses,AutofillAmbientAutofill"


class _FakeCDPStream:
    """Stderr stub that reports a DevTools port line, or an EOF-ish result."""

    def __init__(self, data: bytes):
        self._data = data

    def readline(self):
        data, self._data = self._data, b""
        return data


class _FakeCDPProc:
    """Minimal Popen stand-in for headless browser launch tests (no real process)."""

    def __init__(self, port: int = 19222):
        self.stderr = _FakeCDPStream(f"DevTools listening on ws://127.0.0.1:{port}/devtools/browser/abc\n".encode())
        self.pid = 424242
        self.returncode = None

    def poll(self):
        return self.returncode

    def terminate(self):
        self.returncode = 0

    def kill(self):
        self.returncode = -9

    def wait(self, timeout=None):
        if self.returncode is None:
            self.returncode = 0
        return self.returncode

    def communicate(self, timeout=None):
        return b"", b""


class _FakeFallbackProc:
    """Popen stand-in for ``_fallback_screenshot`` that writes a 1x1 PNG."""

    def __init__(self, png_path: Path):
        self.png_path = png_path
        self.pid = 424243
        self.returncode = 0

    def communicate(self, timeout=None):
        self.png_path.parent.mkdir(parents=True, exist_ok=True)
        self.png_path.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 64)
        return b"", b""

    def poll(self):
        return self.returncode

    def terminate(self):
        self.returncode = 0

    def kill(self):
        self.returncode = -9

    def wait(self, timeout=None):
        return self.returncode


def _flags_text(argv) -> str:
    return " ".join(str(a) for a in argv)


class WindowsHeadlessLaunchFlagTests(unittest.TestCase):
    """Windows headless Chromium launches must disable the autofill credential
    probe features (Chromium #541310282 / #562403601), on every launch path."""

    def test_headless_launch_flags_on_win32(self):
        with mock.patch.object(pb.sys, "platform", "win32"):
            self.assertEqual(pb._headless_launch_flags(), [WIN_DISABLE_FLAG])
        serve = _load_standalone_serve_py()
        with mock.patch.object(serve.sys, "platform", "win32"):
            self.assertEqual(serve._headless_launch_flags(), [WIN_DISABLE_FLAG])
        # The standalone serve.py mirrors the exact same tuple as protobench.py.
        self.assertEqual(tuple(pb._WIN_DISABLE_FEATURES), WIN_DISABLE_FEATURES)
        self.assertEqual(tuple(serve._WIN_DISABLE_FEATURES), WIN_DISABLE_FEATURES)

    def test_headless_launch_flags_on_darwin_is_empty(self):
        with mock.patch.object(pb.sys, "platform", "darwin"):
            self.assertEqual(pb._headless_launch_flags(), [])
        serve = _load_standalone_serve_py()
        with mock.patch.object(serve.sys, "platform", "darwin"):
            self.assertEqual(serve._headless_launch_flags(), [])

    def test_headless_launch_flags_on_linux_ci_keeps_no_sandbox_only(self):
        # Root and the no-sandbox opt-in env vars must not leak in from the host.
        clean_env = {"CI": "1"}
        with mock.patch.object(pb.sys, "platform", "linux"), \
                mock.patch.dict(os.environ, clean_env, clear=True), \
                mock.patch.object(pb.os, "geteuid", create=True, return_value=1000):
            flags = pb._headless_launch_flags()
        self.assertEqual(flags, ["--no-sandbox"])
        self.assertFalse(any("--disable-features" in f for f in flags),
                         f"Linux CI must not get the Windows disable-features flag: {flags}")
        serve = _load_standalone_serve_py()
        # Separate block: pb.sys and serve.sys are the same shared module, so
        # the platform patches must never be nested across the two modules.
        with mock.patch.object(serve.sys, "platform", "linux"), \
                mock.patch.dict(os.environ, clean_env, clear=True), \
                mock.patch.object(serve.os, "geteuid", create=True, return_value=1000):
            serve_flags = serve._headless_launch_flags()
        self.assertEqual(serve_flags, ["--no-sandbox"])
        self.assertFalse(any("--disable-features" in f for f in serve_flags),
                         f"Linux CI must not get the Windows disable-features flag: {serve_flags}")

    def test_merge_disable_features_preserves_existing(self):
        for mod in (pb, _load_standalone_serve_py()):
            existing = "--disable-features=Foo,AutofillAmbientAutofill"
            flags = ["--headless=new", existing, "--no-first-run"]
            merged = mod._merge_disable_features(flags, WIN_DISABLE_FEATURES)
            # One flag only — never overwritten with a second conflicting switch.
            disable = [f for f in merged if f.startswith("--disable-features=")]
            self.assertEqual(len(disable), 1, disable)
            self.assertEqual(
                disable[0],
                "--disable-features=Foo,AutofillAmbientAutofill,AutofillAiWalletPrivatePasses",
                f"{mod.__name__}: existing features must survive and new ones append",
            )
            self.assertIn("--headless=new", merged)
            self.assertIn("--no-first-run", merged)
            self.assertEqual(len(merged), len(flags), "merge must update in place, not append")
            # Original list untouched (pure helper).
            self.assertEqual(flags, ["--headless=new", existing, "--no-first-run"])
            # No existing flag -> appended once.
            self.assertEqual(
                mod._merge_disable_features(["--headless=new"], WIN_DISABLE_FEATURES),
                ["--headless=new", WIN_DISABLE_FLAG],
            )
            # Already present -> fully de-duplicated, stable order.
            self.assertEqual(
                mod._merge_disable_features([WIN_DISABLE_FLAG], WIN_DISABLE_FEATURES),
                [WIN_DISABLE_FLAG],
            )

    def _assert_windows_disable_flag(self, cmd):
        text = _flags_text(cmd)
        self.assertIn(WIN_DISABLE_FLAG, text, f"Windows launch missing {WIN_DISABLE_FLAG}: {cmd}")
        self.assertEqual(text.count("--disable-features="), 1,
                         f"Windows launch must not pass two --disable-features switches: {cmd}")

    def test_protobench_launch_paths_include_windows_disable_features(self):
        profiles_before = set(Path(tempfile.gettempdir()).glob("protobench-fb-*"))
        with mock.patch.object(pb.sys, "platform", "win32"), \
                mock.patch.object(pb.subprocess, "Popen", side_effect=lambda *a, **k: _FakeCDPProc()) as popen, \
                mock.patch.object(pb, "_kill_process_tree", lambda proc: None):
            # 1) _launch_headless_browser (used by _ScreenshotRunner)
            proc, port = pb._launch_headless_browser("chrome.exe", Path(tempfile.gettempdir()))
            browser_cmd_1 = popen.call_args.args[0]
            self.assertEqual(port, 19222)
            self._assert_windows_disable_flag(browser_cmd_1)
            pb._terminate_browser(proc)
            # 2) _launch_browser_for_api
            proc, port = pb._launch_browser_for_api("chrome.exe", Path(tempfile.gettempdir()))
            browser_cmd_2 = popen.call_args.args[0]
            self.assertEqual(port, 19222)
            self._assert_windows_disable_flag(browser_cmd_2)
            pb._terminate_browser(proc)
        # 3) _fallback_screenshot
        tmp = Path(tempfile.mkdtemp(prefix="pb-cli-fb-"))
        self.addCleanup(lambda: shutil.rmtree(tmp, ignore_errors=True))
        png = tmp / "fb.png"
        with mock.patch.object(pb.sys, "platform", "win32"), \
                mock.patch.object(pb.subprocess, "Popen",
                                  side_effect=lambda *a, **k: _FakeFallbackProc(png)) as popen, \
                mock.patch.object(pb, "_kill_process_tree", lambda proc: None):
            ok, err = pb._fallback_screenshot("chrome.exe", "http://127.0.0.1:1/", png, 640, 480, 5.0)
            browser_cmd_3 = popen.call_args.args[0]
        self.assertTrue(ok, err)
        self._assert_windows_disable_flag(browser_cmd_3)
        profiles_after = set(Path(tempfile.gettempdir()).glob("protobench-fb-*"))
        self.assertEqual(profiles_before, profiles_after, "fallback test leaked a temp profile")

    def test_serve_launch_path_includes_windows_disable_features(self):
        serve = _load_standalone_serve_py()
        fake = _FakeCDPProc()
        with mock.patch.object(serve.sys, "platform", "win32"), \
                mock.patch.object(serve.subprocess, "Popen", return_value=fake) as popen, \
                mock.patch.object(serve, "_kill_process_tree", lambda proc: None):
            proc, port = serve._launch_browser("chrome.exe", Path(tempfile.gettempdir()))
            serve.terminate_browser(proc)
        self.assertEqual(port, 19222)
        self._assert_windows_disable_flag(popen.call_args.args[0])


# ---------------------------------------------------------------------------
# 8. screenshot (CDP audit, blank pages, per-version scenarios, fallback)
# ---------------------------------------------------------------------------
def _browser_available() -> bool:
    try:
        pb.discover_browser(os.environ.get("PROTOBENCH_BROWSER"))
        return True
    except SystemExit:
        return False


class ScreenshotCliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="pb-cli-shot-"))
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))
        self.target = self.tmp / "shot-proto"
        code, _, err = run_cli("init", self.target, "--title", "Shot", "--id", "shot-proto")
        self.assertEqual(code, 0, err)

    def test_blank_page_fails_on_error(self):
        if not _browser_available():
            self.skipTest("no Chromium-based browser available")
        (self.target / "versions" / "v1" / "index.html").write_text(
            "<!doctype html><html><head><meta charset='utf-8'><title>blank</title></head>"
            "<body></body></html>", encoding="utf-8")
        (self.target / "versions" / "v1" / "app.js").write_text("// no-op\n", encoding="utf-8")
        (self.target / "versions" / "v1" / "styles.css").write_text("body{margin:0}\n", encoding="utf-8")
        out_dir = self.tmp / "shots-blank"
        code, out, err = run_cli(
            "screenshot", self.target, "--versions", "v1", "--scenarios", "normal",
            "--pages", "home/hero", "--viewports", "800x600", "--out", out_dir,
            "--fail-on-error", timeout=240,
        )
        self.assertNotEqual(code, 0, f"blank page must fail with --fail-on-error:\n{out}\n{err}")
        report = json.loads((out_dir / "report.json").read_text(encoding="utf-8"))
        self.assertTrue(report["anyBlank"], report)
        self.assertEqual(report["counts"]["error"], 0, report)
        capture = report["captures"][0]
        self.assertIs(capture["hasContent"], False, capture)
        self.assertEqual(capture["status"], "warn", capture)

    def test_per_version_scenarios_are_respected(self):
        if not _browser_available():
            self.skipTest("no Chromium-based browser available")
        cfg_path = self.target / "protobench.config.js"
        cfg_text = cfg_path.read_text(encoding="utf-8")
        # Add a second version that only supports the "empty" scenario.
        (self.target / "versions" / "v2").mkdir(parents=True)
        for name in ("index.html", "styles.css", "app.js"):
            shutil.copyfile(self.target / "versions" / "v1" / name, self.target / "versions" / "v2" / name)
        (self.target / "versions" / "v2" / "index.html").write_text(
            (self.target / "versions" / "v1" / "index.html").read_text(encoding="utf-8")
            .replace('content="v1"', 'content="v2"'), encoding="utf-8")
        cfg = parse_config(cfg_path)
        cfg["versions"].append({
            "id": "v2", "label": "v2 — Empty only", "entry": "index.html",
            "scenarios": {"empty": "Empty"}, "files": ["index.html", "styles.css", "app.js"], "digest": None,
        })
        cfg_path.write_text(pb.ser_config(cfg), encoding="utf-8")
        out_dir = self.tmp / "shots-scen"
        code, out, err = run_cli(
            "screenshot", self.target, "--versions", "all", "--scenarios", "normal,empty",
            "--pages", "home/hero", "--viewports", "800x600", "--out", out_dir, timeout=240,
        )
        self.assertEqual(code, 0, f"{out}\n{err}")
        report = json.loads((out_dir / "report.json").read_text(encoding="utf-8"))
        by_version = {}
        for c in report["captures"]:
            by_version.setdefault(c["version"], []).append(c["scenario"])
        self.assertEqual(sorted(by_version["v1"]), ["empty", "normal"])
        self.assertEqual(by_version["v2"], ["empty"])

    def test_fallback_mode_reports_warn_never_pass(self):
        # Simulate "CDP unavailable" by patching the runner captured by
        # cmd_screenshot's module globals (same module object imported here).
        png = self.tmp / "fb.png"
        png.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 1500)
        real_runner = pb._ScreenshotRunner

        class NoCdpRunner(real_runner):
            def connect_page(self):  # makes cmd_screenshot flip to fallback mode
                raise RuntimeError("CDP disabled for test")

        def fake_fallback(browser_path, url, png_path, width, height, timeout):
            png_path.parent.mkdir(parents=True, exist_ok=True)
            png_path.write_bytes(png.read_bytes())
            return True, ""

        real_fb, real_cls = pb._fallback_screenshot, pb._ScreenshotRunner
        pb._fallback_screenshot = fake_fallback
        pb._ScreenshotRunner = NoCdpRunner
        out_dir = self.tmp / "shots-fallback"
        buf_out, buf_err = io.StringIO(), io.StringIO()
        try:
            with redirect_stdout(buf_out), redirect_stderr(buf_err):
                rc = pb.main([
                    "screenshot", str(self.target), "--versions", "v1", "--scenarios", "normal",
                    "--pages", "home/hero", "--viewports", "800x600", "--out", str(out_dir),
                    "--fail-on-error",
                ])
        finally:
            pb._fallback_screenshot, pb._ScreenshotRunner = real_fb, real_cls
        report = json.loads((out_dir / "report.json").read_text(encoding="utf-8"))
        self.assertEqual(report["engine"], "fallback")
        self.assertEqual(report["counts"], {"pass": 0, "warn": 1, "error": 0}, report["counts"])
        self.assertEqual(report["captures"][0]["status"], "warn", "fallback must never report pass")
        self.assertTrue(report["captures"][0]["auditSkipped"])
        self.assertEqual(rc, 0, f"warn-only fallback should not fail --fail-on-error: {buf_out.getvalue()}")
        md = (out_dir / "report.md").read_text(encoding="utf-8")
        self.assertIn("warn", md)


# ---------------------------------------------------------------------------
# 9. handoff (final UI handoff decision packet)
# ---------------------------------------------------------------------------
def _snapshot_tree(root: Path) -> dict:
    """Map every file under ``root`` (relative POSIX path) to (size, sha256)."""
    import hashlib
    out = {}
    for p in sorted(root.rglob("*")):
        if p.is_file():
            raw = p.read_bytes()
            out[p.relative_to(root).as_posix()] = (len(raw), hashlib.sha256(raw).hexdigest())
    return out


def _png_dimensions(data: bytes):
    """Return (width, height) from a PNG's IHDR chunk."""
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise AssertionError(f"not a PNG: {data[:16]!r}")
    if len(data) >= 24 and data[12:16] == b"IHDR":
        return struct.unpack(">II", data[16:24])
    idx = data.find(b"IHDR")
    if idx < 0:
        raise AssertionError("PNG has no IHDR chunk")
    return struct.unpack(">II", data[idx + 4 : idx + 12])


def _strip_generated_at(text: str) -> str:
    """Normalize the volatile ``generatedAt`` timestamp and CRLF for comparisons."""
    return re.sub(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z", "<TS>", text.replace("\r\n", "\n"))


class HandoffCliTests(unittest.TestCase):
    """`protobench handoff` — final UI handoff decision packet."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="pb-cli-handoff-"))
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))
        self.target = self.tmp / "handoff-proto"
        code, _, err = run_cli("init", self.target, "--title", "Handoff Proto", "--id", "handoff-proto")
        self.assertEqual(code, 0, err)
        # Second version so `--approved v2` is meaningful.
        v2 = self.target / "versions" / "v2"
        shutil.copytree(self.target / "versions" / "v1", v2)
        v2_index = v2 / "index.html"
        v2_index.write_text(v2_index.read_text(encoding="utf-8").replace('content="v1"', 'content="v2"'), encoding="utf-8")
        cfg_path = self.target / "protobench.config.js"
        cfg = parse_config(cfg_path)
        cfg["specRefs"] = ["docs/prd.md", "docs/design-system.md"]
        cfg["versions"].append({
            "id": "v2", "label": "v2 — Refined", "entry": "index.html",
            "aliases": {}, "notices": {},
            "scenarios": {"normal": "Normal", "empty": "Empty"},
            "files": ["index.html", "styles.css", "app.js"], "digest": None,
        })
        cfg_path.write_text(pb.ser_config(cfg), encoding="utf-8")
        code, out, err = run_cli("digest", self.target, "--write")
        self.assertEqual(code, 0, out + err)

        self.fb_path = self.target / "feedback.json"
        fb = read_feedback(self.fb_path)
        fb["notes"] = [
            {
                "id": "note-open-1", "status": "open",
                "createdAt": "2026-01-01T09:00:00.000Z", "updatedAt": "2026-01-01T09:00:00.000Z",
                "version": "v1", "scenario": "normal", "scene": "home / hero",
                "state": {"page": "home", "section": "hero"},
                "anchor": {"noteId": "primary-cta", "noteLabel": "Primary CTA", "tag": "button"},
                "text": "仍待确认的开放批注", "resolution": None,
            },
            {
                "id": "note-resolved-1", "status": "resolved",
                "createdAt": "2026-01-01T09:05:00.000Z", "updatedAt": "2026-01-01T09:05:00.000Z",
                "version": "v1", "scenario": "normal", "scene": "home / cards",
                "state": {"page": "home", "section": "cards"},
                "anchor": {"noteId": "card-one", "noteLabel": "Card one", "tag": "article"},
                "text": "卡片间距过紧",
                "resolution": {
                    "summary": "在 v2 中把卡片间距放大到 16px",
                    "resolvedInVersion": "v2", "resolvedAt": "2026-01-02T00:00:00.000Z", "by": "agent",
                },
            },
            {
                "id": "note-deferred-1", "status": "deferred",
                "createdAt": "2026-01-01T09:10:00.000Z", "updatedAt": "2026-01-01T09:10:00.000Z",
                "version": "v1", "scenario": "normal", "scene": "home / empty",
                "state": {"page": "home", "section": "empty"},
                "anchor": {"noteId": "empty-cta", "noteLabel": "Create item", "tag": "button"},
                "text": "空态需要插画",
                "resolution": {
                    "summary": "下阶段统一补插画资源", "resolvedInVersion": None,
                    "resolvedAt": "2026-01-02T00:00:00.000Z", "by": "agent",
                },
            },
        ]
        self.fb_path.write_text(json.dumps(fb, ensure_ascii=False, indent=2), encoding="utf-8")

    def _zero_open_feedback(self):
        fb = read_feedback(self.fb_path)
        fb["notes"] = [n for n in fb["notes"] if n["status"] != "open"]
        self.fb_path.write_text(json.dumps(fb, ensure_ascii=False, indent=2), encoding="utf-8")

    def test_handoff_stdout_default_packet_and_zero_files_written(self):
        before = _snapshot_tree(self.target)
        code, out, err = run_cli("handoff", self.target)
        self.assertEqual(code, 0, out + err)
        self.assertEqual(err.strip(), "", f"handoff stdout mode should not emit stderr warnings: {err}")
        # Zero files created or modified inside <dir>.
        self.assertEqual(_snapshot_tree(self.target), before, "handoff stdout mode must not touch <dir>")

        # Decision summary: approved version (falls back to last version = v2), specRefs, digest status.
        self.assertIn("# UI Handoff — Handoff Proto (v2)", out)
        self.assertIn("| Approved version | v2 — Refined |", out)
        self.assertIn("| Entry HTML | `versions/v2/index.html` |", out)
        self.assertIn("| Digest status | `ok` |", out)
        self.assertIn("| Versions explored | v1 → v2 |", out)
        self.assertIn("| Linked spec docs | `docs/prd.md`, `docs/design-system.md` |", out)
        self.assertIn("| Note counts | open 1 · resolved 1 · deferred 1 |", out)
        self.assertIn("| Project ID | `handoff-proto` |", out)
        self.assertIn("| Generated | ", out)

        # Open-notes warning block lists the open note.
        self.assertIn("## Unresolved Open Notes", out)
        self.assertIn("> WARNING: 1 open note(s) remain unresolved in feedback.json.", out)
        self.assertIn("**note-open-1**", out)
        self.assertIn("仍待确认的开放批注", out)

        # Adopted decisions: resolved note with its resolution summary/version/author.
        self.assertIn("## Adopted Design Decisions (`resolved`)", out)
        self.assertIn("### note-resolved-1 — Card one", out)
        self.assertIn("- **Resolution version:** `v2`", out)
        self.assertIn("- **Author:** agent", out)
        self.assertIn("- **Agent resolution:** 在 v2 中把卡片间距放大到 16px", out)
        self.assertIn("卡片间距过紧", out)

        # Deferred backlog: separate checkbox list with rationale, never folded into adopted.
        self.assertIn("## Deferred Backlog (`deferred`)", out)
        self.assertIn("- [ ] **note-deferred-1** — Create item (`v1`): 空态需要插画", out)
        self.assertIn("  - Rationale: 下阶段统一补插画资源", out)
        self.assertIn("carry into the next milestone backlog", out)
        # No screenshots section when --screenshots is not passed.
        self.assertNotIn("## Approved Reference Screenshots", out)

        # Post-handoff implementation & cleanup checklist.
        self.assertIn("## Implementation & Cleanup Checklist", out)
        self.assertIn("Sync linked project docs", out)
        self.assertIn("`protobench clean <dir> --dry-run`", out)
        self.assertIn("`protobench clean <dir> --yes`", out)
        # Still zero stored Markdown artifacts (never writes feedback.md).
        self.assertFalse((self.target / "feedback.md").exists())
        self.assertEqual(list(self.target.glob("*.md")), [])

    def test_handoff_clean_zero_open_notes_has_no_warning(self):
        self._zero_open_feedback()
        code, out, err = run_cli("handoff", self.target)
        self.assertEqual(code, 0, out + err)
        self.assertNotIn("Unresolved Open Notes", out)
        self.assertNotIn("WARNING", out)
        self.assertIn("| Note counts | open 0 · resolved 1 · deferred 1 |", out)
        self.assertIn("## Adopted Design Decisions (`resolved`)", out)
        self.assertIn("note-resolved-1", out)
        self.assertIn("## Deferred Backlog (`deferred`)", out)
        self.assertIn("- [ ] **note-deferred-1**", out)
        self.assertIn("## Implementation & Cleanup Checklist", out)

        # JSON counts reflect the clean state too.
        code, out, err = run_cli("handoff", self.target, "--json")
        self.assertEqual(code, 0, out + err)
        payload = json.loads(out)
        self.assertEqual(payload["counts"], {"open": 0, "resolved": 1, "deferred": 1})
        self.assertEqual(payload["open"], [])
        self.assertEqual([n["id"] for n in payload["resolved"]], ["note-resolved-1"])
        self.assertEqual([n["id"] for n in payload["deferred"]], ["note-deferred-1"])

    def test_handoff_approved_override_and_invalid_version_rejection(self):
        before_cfg = (self.target / "protobench.config.js").read_text(encoding="utf-8")
        code, out, err = run_cli("handoff", self.target, "--approved", "v1")
        self.assertEqual(code, 0, out + err)
        self.assertIn("# UI Handoff — Handoff Proto (v1)", out)
        self.assertIn("| Approved version | v1 — Starter |", out)
        self.assertIn("| Entry HTML | `versions/v1/index.html` |", out)
        # Without --write-config the override is not persisted.
        self.assertEqual((self.target / "protobench.config.js").read_text(encoding="utf-8"), before_cfg)

        # Invalid version: non-zero exit + clear error, config untouched.
        code, out, err = run_cli("handoff", self.target, "--approved", "v9")
        self.assertNotEqual(code, 0)
        self.assertIn("approved version 'v9' not found", out + err)
        self.assertIn("v1, v2", out + err)
        self.assertEqual(out.strip(), "", "invalid --approved must not emit a partial packet")
        self.assertEqual((self.target / "protobench.config.js").read_text(encoding="utf-8"), before_cfg)

        # Invalid --approved combined with --write-config must not rewrite the config either.
        code, out, err = run_cli("handoff", self.target, "--approved", "v9", "--write-config")
        self.assertNotEqual(code, 0)
        self.assertEqual((self.target / "protobench.config.js").read_text(encoding="utf-8"), before_cfg)

    def test_handoff_write_config_persists_approved_version_preserving_comments_and_trailing_js(self):
        cfg_path = self.target / "protobench.config.js"
        original = cfg_path.read_text(encoding="utf-8")
        stock_header = original[: original.index("window.ProtobenchConfig = ")]
        leading = (
            "// Phase 0: token audit notes — keep verbatim\n"
            "// -- colours: accent #4f8cff, surface #161b22 --\n"
            "/* block comment with { braces } and ; semicolons */\n"
        )
        trailing = (
            "\n// Phase 0 locale packs (must survive handoff --write-config)\n"
            "window.ProtobenchLocales = { 'ja': { label: '日本語', fallback: 'en', "
            "messages: { notes: 'メモ', compareToggle: '並列比較' } } };\n"
            "// end of config\n"
        )
        cfg_path.write_text(leading + original + trailing, encoding="utf-8")
        self.assertNotIn('"approvedVersion"', parse_config(cfg_path))

        code, out, err = run_cli("handoff", self.target, "--approved", "v1", "--write-config", timeout=60)
        self.assertEqual(code, 0, out + err)

        written = cfg_path.read_text(encoding="utf-8")
        self.assertTrue(written.startswith(stock_header), f"stock header lost:\n{written[:300]}")
        for line in leading.strip().splitlines():
            self.assertIn(line, written, f"leading Phase-0 comment lost: {line}")
        self.assertTrue(written.endswith(trailing), f"trailing JS statements lost:\n{written[-300:]}")
        self.assertEqual(written.count("the only project config file for this workbench"), 1,
                         "stock header must never be duplicated")
        self.assertIn("window.ProtobenchLocales = ", written)
        cfg = parse_config(cfg_path)
        self.assertEqual(cfg.get("approvedVersion"), "v1")
        self.assertEqual(cfg["id"], "handoff-proto")
        self.assertEqual([v["id"] for v in cfg["versions"]], ["v1", "v2"])
        # Digests survive the round-trip untouched.
        self.assertRegex(cfg["versions"][0]["digest"] or "", r"^[a-f0-9]{64}$")
        code, out, err = run_cli("digest", self.target)
        self.assertEqual(code, 0, out + err)
        self.assertNotIn("DRIFT", out)
        # A subsequent handoff without --approved picks up the persisted approvedVersion.
        code, out, err = run_cli("handoff", self.target)
        self.assertEqual(code, 0, out + err)
        self.assertIn("# UI Handoff — Handoff Proto (v1)", out)

    def test_handoff_out_file_matches_stdout_and_dash_is_stdout(self):
        code, stdout_md, err = run_cli("handoff", self.target)
        self.assertEqual(code, 0, err)

        # `--out -` behaves exactly like the default stdout mode.
        code, dash_md, err = run_cli("handoff", self.target, "--out", "-")
        self.assertEqual(code, 0, err)
        self.assertEqual(_strip_generated_at(dash_md), _strip_generated_at(stdout_md),
                         "--out - must match default stdout output")

        out_file = self.tmp / "packets" / "ui-handoff.md"
        code, out, err = run_cli("handoff", self.target, "--out", out_file)
        self.assertEqual(code, 0, out + err)
        self.assertTrue(out_file.is_file(), f"--out did not write {out_file}")
        self.assertIn("wrote", out)
        self.assertIn("1 open, 1 resolved, 1 deferred", out)
        raw = out_file.read_bytes()
        self.assertNotIn(b"\r\n", raw, "--out file must be written with LF newlines")
        self.assertEqual(_strip_generated_at(raw.decode("utf-8")), _strip_generated_at(stdout_md),
                         "--out file must be UTF-8 and match stdout (modulo generatedAt)")
        # Destination is outside <dir> -> no inside-workbench warning.
        self.assertNotIn("inside", out.lower())
        # Writing --out never creates feedback.md or other artifacts inside <dir>.
        self.assertEqual(list(self.target.glob("*.md")), [])

        # `--out` inside the workbench prints an explicit warning (clean would delete it).
        inside = self.target / "handoff-inside.md"
        code, out, err = run_cli("handoff", self.target, "--out", inside)
        self.assertEqual(code, 0, out + err)
        self.assertTrue(inside.is_file())
        self.assertIn("inside", out.lower())
        self.assertIn("clean", out.lower())
        inside.unlink()

    def test_handoff_json_matches_implemented_schema(self):
        code, out, err = run_cli("handoff", self.target, "--json")
        self.assertEqual(code, 0, out + err)
        payload = json.loads(out)
        expected_keys = {
            "projectId", "title", "approvedVersion", "approvedLabel", "approvedEntry",
            "digestStatus", "versions", "specRefs", "counts",
            "open", "resolved", "deferred", "screenshots", "generatedAt",
        }
        self.assertEqual(set(payload.keys()), expected_keys, f"JSON schema keys drifted: {sorted(payload)}")
        self.assertEqual(payload["projectId"], "handoff-proto")
        self.assertEqual(payload["title"], "Handoff Proto")
        self.assertEqual(payload["approvedVersion"], "v2")
        self.assertEqual(payload["approvedLabel"], "v2 — Refined")
        self.assertEqual(payload["approvedEntry"], "versions/v2/index.html")
        self.assertEqual(payload["digestStatus"], "ok")
        self.assertEqual(payload["versions"], ["v1", "v2"])
        self.assertEqual(payload["specRefs"], ["docs/prd.md", "docs/design-system.md"])
        self.assertEqual(payload["counts"], {"open": 1, "resolved": 1, "deferred": 1})
        self.assertEqual(payload["screenshots"], [])
        self.assertRegex(payload["generatedAt"], r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$")

        # Bucket shapes: compact note projection with resolution summary/version/author.
        open_note = payload["open"][0]
        self.assertEqual(set(open_note.keys()),
                         {"id", "status", "author", "version", "scenario", "scene", "target", "text",
                          "messages", "resolution"})
        self.assertEqual(open_note["id"], "note-open-1")
        self.assertEqual(open_note["status"], "open")
        self.assertEqual(open_note["author"], "user")
        self.assertEqual([m["id"] for m in open_note["messages"]], ["msg-1"])
        self.assertEqual(open_note["messages"][0]["text"], "仍待确认的开放批注")
        self.assertEqual(open_note["target"], "Primary CTA")
        self.assertIsNone(open_note["resolution"])

        resolved = payload["resolved"][0]
        self.assertEqual(resolved["id"], "note-resolved-1")
        self.assertEqual([(m["id"], m["author"], m.get("statusChange")) for m in resolved["messages"]],
                         [("msg-1", "user", None), ("msg-2", "agent", "resolved")])
        self.assertEqual(resolved["resolution"], {
            "summary": "在 v2 中把卡片间距放大到 16px",
            "resolvedInVersion": "v2",
            "by": "agent",
        })
        deferred = payload["deferred"][0]
        self.assertEqual(deferred["id"], "note-deferred-1")
        self.assertEqual(deferred["resolution"]["summary"], "下阶段统一补插画资源")
        self.assertIsNone(deferred["resolution"]["resolvedInVersion"])

        # `--json --out <file>` writes the same JSON payload to disk.
        json_out = self.tmp / "packets" / "handoff.json"
        code, out2, err = run_cli("handoff", self.target, "--json", "--out", json_out)
        self.assertEqual(code, 0, out2 + err)
        self.assertTrue(json_out.is_file())
        self.assertIn("wrote", out2)
        self.assertIn("JSON handoff", out2)
        self.assertEqual(_strip_generated_at(json_out.read_text(encoding="utf-8")), _strip_generated_at(out))
        self.assertEqual(json_out.read_bytes().count(b"\r\n"), 0, "JSON --out must be LF")

        # `--approved v1` changes only the approved fields.
        code, out, err = run_cli("handoff", self.target, "--approved", "v1", "--json")
        self.assertEqual(code, 0, out + err)
        p1 = json.loads(out)
        self.assertEqual((p1["approvedVersion"], p1["approvedLabel"], p1["approvedEntry"]),
                         ("v1", "v1 — Starter", "versions/v1/index.html"))
        self.assertEqual(p1["counts"], payload["counts"])

    def test_handoff_screenshots_only_approved_version_clean_demo(self):
        if not _browser_available():
            self.skipTest("no Chromium-based browser available")
        shots_dir = self.tmp / "handoff-shots"
        # v1 is approved: only v1 may be captured (never the non-approved v2).
        code, out, err = run_cli(
            "handoff", self.target, "--approved", "v1", "--screenshots",
            "--screenshots-dir", shots_dir, "--viewports", "1440x900",
            timeout=300,
        )
        self.assertEqual(code, 0, out + err)
        pngs = sorted(p.relative_to(shots_dir).as_posix() for p in shots_dir.rglob("*.png"))
        self.assertTrue(pngs, f"no PNG captured into {shots_dir}")
        self.assertTrue(all(p.startswith("v1/") for p in pngs), f"only the approved version may be captured: {pngs}")
        self.assertFalse(any(p.startswith("v2/") for p in pngs), f"non-approved v2 must never be captured: {pngs}")
        # Starter catalog: 3 pages x 1 scenario (first) x 1 viewport = 3 captures.
        self.assertEqual(len(pngs), 3, f"expected 3 catalog pages for v1: {pngs}")
        for rel in pngs:
            png = shots_dir / rel
            raw = png.read_bytes()
            self.assertGreater(len(raw), 1000, f"{rel}: suspiciously small PNG")
            self.assertTrue(raw.startswith(b"\x89PNG\r\n\x1a\n"), f"{rel}: not a PNG")
            w, h = _png_dimensions(raw)
            self.assertEqual((w, h), (1440, 900), f"{rel}: PNG dimensions must match the viewport")
        report = json.loads((shots_dir / "report.json").read_text(encoding="utf-8"))
        self.assertEqual(report["counts"]["error"], 0, f"screenshot audit errors: {report['counts']}")
        for cap in report["captures"]:
            self.assertEqual(cap["version"], "v1")
            self.assertEqual(cap["consoleErrors"], [], f"console errors in {cap['path']}: {cap['consoleErrors']}")
            self.assertEqual(cap["pageErrors"], [], f"page errors in {cap['path']}: {cap['pageErrors']}")

        # Markdown lists every captured PNG with a relative link; JSON carries the same paths.
        md = out
        self.assertIn("## Approved Reference Screenshots", md)
        for rel in pngs:
            self.assertIn(rel, md, f"Markdown must link the captured PNG {rel}")

        code, jout, jerr = run_cli(
            "handoff", self.target, "--approved", "v1", "--screenshots",
            "--screenshots-dir", shots_dir, "--viewports", "1440x900", "--json",
            timeout=300,
        )
        self.assertEqual(code, 0, jout + jerr)
        # cmd_screenshot prints its progress lines first; the JSON document follows.
        json_start = jout.index("{")
        payload = json.loads(jout[json_start:])
        self.assertEqual(len(payload["screenshots"]), len(pngs), f"JSON screenshots: {payload['screenshots']}")
        json_paths = [s["path"] for s in payload["screenshots"]]
        for rel in pngs:
            self.assertTrue(any(p.endswith(rel) for p in json_paths), f"JSON must list {rel}: {json_paths}")
        # The Markdown packet lists the same screenshot paths as the JSON packet.
        self.assertIn("## Approved Reference Screenshots", md)
        for path in json_paths:
            self.assertIn(path, md, f"Markdown packet must link screenshot path {path}")
        for shot in payload["screenshots"]:
            self.assertEqual(shot["viewport"], "1440x900")
            self.assertTrue(shot["file"].endswith(".png"))
            self.assertTrue(Path(shot["file"]).is_file(), f"screenshot file missing on disk: {shot['file']}")
        # The captured Demo is the pure version page (not the workbench shell with topbar).
        titles = {cap["title"] for cap in report["captures"]}
        self.assertTrue(all("v1" in t for t in titles), f"captured pages should be the v1 demo docs: {titles}")
        depth = report["captures"][0]["clippedElements"]
        self.assertEqual(depth, [], f"approved captures must have zero clipped elements: {depth}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
