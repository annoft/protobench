// protobench bridge - loaded last by each version's index.html.
// Standalone opens keep their normal controls (no parent frame -> no-op).
//
// Default idle state is a strict pass-through: ZERO bare-key shortcuts and no
// interception of Space / "/" / "?" / Escape. The ONLY keyboard event this file
// ever consumes is the single configured Command Palette chord, and only when
// the shell says the palette is enabled.
//
// Persistent markers: the shell pushes the pane's version/scenario/route-scoped
// notes (`markers` message). This bridge draws status-colored boxes + clickable
// corner badges ONLY on the exact annotated element (never an approximate
// parent / <body>). Holding the annotate trigger over an annotated element shows
// a rich note tooltip; clicking it with the trigger jumps straight to editing
// the primary note (open > deferred > resolved) — the edit modal also offers
// Delete and "+ Add another note here" for the same element.
(() => {
  'use strict';
  if (parent === window) return;

  const CHANNEL = 'protobench-v1';
  const origin = location.protocol === 'file:' ? '*' : location.origin;
  let navigationId = 0;
  const send = (type, payload) => {
    try { parent.postMessage({ channel: CHANNEL, type, navigation: navigationId, ...payload }, origin); } catch { /* detached */ }
  };

  /* ------------------------------------------------------------------ *
   * Demo API adapter (with safe zero-JS fallback)
   * ------------------------------------------------------------------ */
  const readAttr = (name) => {
    try { return document.documentElement.getAttribute(name) || document.body?.getAttribute(name) || ''; } catch { return ''; }
  };
  const fallbackState = () => ({
    page: readAttr('data-pb-page') || 'default',
    section: readAttr('data-pb-section') || ''
  });
  const api = (() => {
    const provided = window.ProtobenchDemo;
    if (provided && typeof provided === 'object') {
      return {
        current: () => (typeof provided.current === 'function' ? provided.current() : fallbackState()),
        go: (page, section) => (typeof provided.go === 'function' ? provided.go(page, section) : undefined),
        restore: (state) => (typeof provided.restore === 'function' ? provided.restore(state) : undefined),
        getStateAnchors: () => (typeof provided.getStateAnchors === 'function' ? provided.getStateAnchors() : null),
        describeState: (state) => (typeof provided.describeState === 'function' ? provided.describeState(state) : null),
        // Off-canvas demo simulator: optional mock controls declared by the
        // demo page (`getControls()` or a `controls` array) and their handler.
        getControls: () => {
          try {
            if (typeof provided.getControls === 'function') {
              const list = provided.getControls();
              return Array.isArray(list) ? list : [];
            }
            return Array.isArray(provided.controls) ? provided.controls : [];
          } catch { return []; }
        },
        runControl: async (id, value) => {
          if (typeof provided.runControl !== 'function') return false;
          return await provided.runControl(id, value);
        }
      };
    }
    return {
      current: fallbackState,
      go: () => undefined,
      restore: () => undefined,
      getStateAnchors: () => null,
      describeState: () => null,
      getControls: () => [],
      runControl: () => false
    };
  })();

  /* ------------------------------------------------------------------ *
   * Demo simulator control descriptors (sanitized before crossing over)
   * ------------------------------------------------------------------ */
  const CONTROL_KINDS = ['action', 'toggle', 'select'];
  const CONTROL_MAX = 40;
  const CONTROL_OPTIONS_MAX = 40;
  function sanitizeControls(raw) {
    const out = [];
    if (!Array.isArray(raw)) return out;
    const seen = new Set();
    const text = (value, limit) => (typeof value === 'string' ? value.replace(/\s+/g, ' ').trim().slice(0, limit) : '');
    const stringList = (list, limit, itemLimit) => (Array.isArray(list) ? list.filter(item => typeof item === 'string' || typeof item === 'number')
      .map(item => String(item).replace(/\s+/g, ' ').trim().slice(0, itemLimit)).filter(Boolean).slice(0, limit) : []);
    for (const entry of raw) {
      if (out.length >= CONTROL_MAX) break;
      if (!entry || typeof entry !== 'object' || Array.isArray(entry)) continue;
      const id = text(entry.id, 80);
      if (!id || seen.has(id)) continue;
      seen.add(id);
      const kind = CONTROL_KINDS.includes(entry.kind) ? entry.kind : 'action';
      const label = text(entry.label, 120);
      const labelEn = text(entry.labelEn, 120);
      const labels = {};
      if (entry.labels && typeof entry.labels === 'object' && !Array.isArray(entry.labels)) {
        for (const code of Object.keys(entry.labels)) {
          if (Object.keys(labels).length >= 16) break;
          if (!/^[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8})*$/.test(code)) continue;
          const value = text(entry.labels[code], 120);
          if (value) labels[code] = value;
        }
      }
      const options = [];
      if (kind === 'select' && Array.isArray(entry.options)) {
        for (const opt of entry.options) {
          if (options.length >= CONTROL_OPTIONS_MAX) break;
          if (opt === null || opt === undefined) continue;
          if (typeof opt === 'object') {
            const value = text(opt.value, 120);
            if (!value) continue;
            const optLabels = {};
            if (opt.labels && typeof opt.labels === 'object') {
              for (const code of Object.keys(opt.labels).slice(0, 8)) {
                if (/^[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8})*$/.test(code) && typeof opt.labels[code] === 'string') optLabels[code] = text(opt.labels[code], 120);
              }
            }
            options.push({ value, label: text(opt.label, 120) || value, labelEn: text(opt.labelEn, 120), labels: optLabels });
          } else {
            const value = text(opt, 120);
            if (value) options.push({ value, label: value, labelEn: value, labels: {} });
          }
        }
      }
      let value = entry.value;
      if (kind === 'toggle') value = !!value;
      else if (kind === 'select') {
        value = (typeof value === 'string' || typeof value === 'number') ? String(value).slice(0, 120) : '';
        if (!options.some(o => o.value === value)) value = options[0]?.value || value;
      } else value = null;
      out.push({
        id, kind, label: label || labelEn || id, labelEn: labelEn || label || id, labels,
        group: text(entry.group, 80), groupEn: text(entry.groupEn, 80),
        pages: stringList(entry.pages, 12, 40),
        value, options,
        tone: entry.tone === 'danger' || entry.tone === 'primary' ? entry.tone : 'default'
      });
    }
    return out;
  }
  let lastControlsSnapshot = '';
  function sendControls(force) {
    const controls = sanitizeControls(api.getControls());
    let snapshot;
    try { snapshot = JSON.stringify(controls); } catch { snapshot = '[]'; }
    if (!force && snapshot === lastControlsSnapshot) return false;
    lastControlsSnapshot = snapshot;
    send('controls', { controls });
    return true;
  }

  /* ------------------------------------------------------------------ *
   * Settings pushed by the shell
   * ------------------------------------------------------------------ */
  const DEFAULTS = {
    annotateMode: false,
    trigger: 'Shift',        // 'Shift' | 'Alt' | 'Control' | 'none'
    paletteEnabled: true,
    paletteShortcut: { mod: true, ctrl: false, alt: false, shift: true, meta: false, key: 'k' },
    readOnly: false          // historical (non-latest) panes: view-only, never annotate/edit
  };
  let settings = { ...DEFAULTS };
  // Historical pane: read-only canvas. No annotate preview, no capture dialogs.
  const isReadOnly = () => settings.readOnly === true;
  // Reflect the read-only gate on the root element (inspection / e2e hook):
  // historical panes report data-pb-readonly="true".
  function syncReadOnlyAttr() {
    try {
      const root = document.documentElement;
      if (!root) return;
      if (isReadOnly()) root.setAttribute('data-pb-readonly', 'true');
      else root.removeAttribute('data-pb-readonly');
    } catch { /* detached */ }
  }

  const modifierKey = name => (name === 'Shift' ? 'shiftKey' : name === 'Alt' ? 'altKey' : name === 'Control' ? 'ctrlKey' : null);
  const specModifierKey = spec => (spec === 'Shift' ? 'shiftKey' : spec === 'Alt' ? 'altKey' : spec === 'Control' ? 'ctrlKey' : null);

  function chordMatches(event, shortcut) {
    if (!shortcut || typeof shortcut !== 'object' || !shortcut.key) return false;
    const want = String(shortcut.key).toLowerCase();
    const key = String(event.key || '').toLowerCase();
    let keyOk = key === want;
    if (!keyOk) {
      // Non-Latin layouts / AltGr: fall back to the physical key (event.code).
      const code = String(event.code || '');
      if (/^Key[A-Z]$/.test(code)) keyOk = want === code.slice(3).toLowerCase();
      else if (/^Digit[0-9]$/.test(code)) keyOk = want === code.slice(5);
      else if (/^Numpad[0-9]$/.test(code)) keyOk = want === code.slice(6);
    }
    if (!keyOk) return false;
    const mac = /Mac|iPhone|iPad|iPod/i.test(navigator.platform || '');
    // 'mod' means Ctrl on Windows/Linux and Cmd on macOS; any extra modifier
    // that the spec does not list disqualifies the chord.
    const wantCtrl = !!shortcut.ctrl || (!!shortcut.mod && !mac);
    const wantMeta = !!shortcut.meta || (!!shortcut.mod && mac);
    if (wantCtrl !== !!event.ctrlKey) return false;
    if (wantMeta !== !!event.metaKey) return false;
    if (!!shortcut.alt !== !!event.altKey) return false;
    if (!!shortcut.shift !== !!event.shiftKey) return false;
    return true;
  }

  /* ------------------------------------------------------------------ *
   * Route sync (state emitted upward when the demo navigates internally)
   * ------------------------------------------------------------------ */
  let lastRoute;
  // `forceState` re-emits the current state even when the route is unchanged.
  // `navigate()` (go / locate) uses it because the shell bumps its navigation
  // token per command: the frame's first state (nav 0) is dropped as stale, so
  // a locate that lands on the route the frame already reported would leave
  // the shell without any state for the new navigation generation (lastState
  // stays null -> marker relevance false -> no pins, no layout, no connectors).
  function sync(opts) {
    let state;
    try { state = api.current(); } catch { return lastRoute; }
    if (!state || typeof state !== 'object') state = fallbackState();
    const route = JSON.stringify([state.page, state.section]);
    const changed = lastRoute !== route;
    if (changed) {
      resetPreview();
      clearMark?.();
      lastRoute = route;
    }
    if (changed || (opts && opts.forceState)) send('state', { state });
    // Simulator descriptors may depend on the current route (e.g. toggle value).
    sendControls(false);
    return route;
  }

  let scheduled = false;
  function scheduleSync() {
    if (scheduled) return;
    scheduled = true;
    requestAnimationFrame(() => { scheduled = false; sync(); });
  }
  for (const name of ['click', 'keydown', 'change']) window.addEventListener(name, scheduleSync, true);
  const onStateChange = () => scheduleSync();
  window.addEventListener('pb:statechange', onStateChange);
  window.addEventListener('protobench:statechange', onStateChange);
  document.addEventListener('pb:statechange', onStateChange);
  document.addEventListener('protobench:statechange', onStateChange);
  // A demo may mutate its own DOM without a route attr change; watch lightly.
  if (typeof MutationObserver === 'function' && document.body) {
    let mutating = false;
    new MutationObserver(() => {
      if (mutating) return;
      mutating = true;
      requestAnimationFrame(() => { mutating = false; sync(); });
    }).observe(document.body, { attributes: true, attributeFilter: ['data-pb-page', 'data-pb-section', 'hidden'], subtree: false });
  }

  /* ------------------------------------------------------------------ *
   * Visibility + target resolution (annotation + persistent markers)
   * ------------------------------------------------------------------ */
  const visible = el => !!el && el.isConnected && el.getClientRects().length > 0 && getComputedStyle(el).visibility !== 'hidden';
  const ANNOTATE_SELECTOR = '[data-pb-id], [data-note-id], button, input, select, textarea, a, [role=button], [role=tab], [role=menuitem], [role=option], [role=dialog]';
  // Marker chrome (corner pill, hover card) is an overlay: resolve a click on
  // it back to the annotated element it belongs to so Shift+Click / Annotate
  // Mode on a badge behaves exactly like clicking that annotated element.
  function markerTarget(hit) {
    if (!hit?.closest) return null;
    const badge = hit.closest('[data-pb-marker-badge]');
    if (!badge) return null;
    const notes = Array.isArray(markerState.items) ? markerState.items : [];
    const find = id => notes.find(item => item?.id === id);
    const ids = (badge.dataset.pbMarkerNoteIds || '').split(/\s+/).filter(Boolean);
    const candidates = ids.map(find).filter(Boolean);
    const own = find(badge.dataset.pbNoteId);
    if (own) candidates.unshift(own);
    const exact = candidates.map(item => resolveExact(item.anchor)).find(el => el && visible(el));
    if (exact) return exact;
    // Fallback: the box's recorded element id (first visible exact match).
    for (const id of (badge.closest('[data-pb-marker-box]')?.dataset.pbMarkerNoteIds || '').split(/\s+/).filter(Boolean)) {
      const item = find(id);
      const el = item ? resolveExact(item.anchor) : null;
      if (el && visible(el)) return el;
    }
    return null;
  }
  function noteTarget(hit) {
    const fromMarker = markerTarget(hit);
    if (fromMarker) return fromMarker;
    if (hit?.closest?.('[data-pb-marker-badge], [data-pb-marker-box], [data-pb-marker-layer]')) return null;
    return hit?.closest?.(ANNOTATE_SELECTOR) || hit;
  }
  const labelOf = el => el?.getAttribute?.('data-pb-label') || el?.getAttribute?.('data-note-label') || el?.getAttribute?.('aria-label') || el?.textContent?.trim()?.replace(/\s+/g, ' ').slice(0, 40) || el?.localName || ((document.documentElement.lang || '').toLowerCase().startsWith('zh') ? '元素' : 'Element');

  /* ------------------------------------------------------------------ *
   * Exact target resolver for persistent pins.
   * Matches `[data-pb-id]`/`[data-note-id]` first, then walks `anchor.path`
   * ONLY when every step resolves and the final element's localName equals
   * `anchor.tag`. NEVER falls back to an approximate parent container.
   * Hidden / removed elements resolve to null until they become visible again.
   *
   * `exactIdOnly === true` (carry-forward notes drawn on a LATER version pane
   * than the one they were authored on): the recorded DOM `path` belongs to
   * the authored version and is meaningless here — ONLY an element that still
   * carries the same `data-pb-id` / `data-note-id` may match, so reworked /
   * removed controls never get pins misplaced onto some other element.
   * ------------------------------------------------------------------ */
  function resolveExact(anchor, exactIdOnly) {
    if (!anchor || typeof anchor !== 'object') return null;
    const noteId = typeof anchor.noteId === 'string' ? anchor.noteId : '';
    const tag = typeof anchor.tag === 'string' ? anchor.tag.toLowerCase() : '';
    const path = Array.isArray(anchor.path) && anchor.path.length && anchor.path.length <= 64 ? anchor.path : null;
    const matchesId = el => !!el && (el.getAttribute('data-pb-id') === noteId || el.getAttribute('data-note-id') === noteId);
    // Walk the recorded child-index path; true only when every step resolves
    // to an element inside this document.
    const walkPath = () => {
      if (!path) return null;
      let node = document.documentElement;
      for (const index of path) {
        if (!Number.isInteger(index) || index < 0 || index >= node.children.length) return null;
        node = node.children[index];
      }
      return node;
    };
    let node = null;
    if (noteId) {
      try {
        const selector = '[data-pb-id="' + CSS.escape(noteId) + '"], [data-note-id="' + CSS.escape(noteId) + '"]';
        // First visible match with this id. Same-version notes prefer the node
        // the recorded path walks to (duplicate ids in responsive templates);
        // cross-version carry-forward notes only trust the stable id.
        const walked = exactIdOnly === true ? null : walkPath();
        if (walked && matchesId(walked)) node = walked;
        if (!node) {
          for (const match of document.querySelectorAll(selector)) {
            if (visible(match)) { node = match; break; }
          }
        }
      } catch { node = null; }
    }
    if (!node && !noteId && !exactIdOnly && path) {
      // No stable id recorded: only the exact same DOM node counts. A recycled
      // container at the same path is rejected below when its tag differs.
      // Cross-version notes never use the path (it indexes another version's DOM).
      node = walkPath();
    }
    if (!node || !node.isConnected) return null;
    if (tag && String(node.localName || '').toLowerCase() !== tag) return null;
    if (!visible(node)) return null;
    return node;
  }

  /* ------------------------------------------------------------------ *
   * Clipped visible rect: the part of `el` a reviewer can ACTUALLY see
   * inside this iframe's viewport (iframe viewport + ancestor overflow
   * clipping). Drives the Notes drawer `#onlyVisible` filter and the
   * curved SVG connectors in the shell.
   * ------------------------------------------------------------------ */
  function clippedVisibleRect(el) {
    if (!el || !el.isConnected || !visible(el)) return null;
    const r = el.getBoundingClientRect();
    if (r.width < 1 || r.height < 1) return null;
    let left = r.left, top = r.top, right = r.right, bottom = r.bottom;
    // Intersect with the iframe viewport.
    left = Math.max(left, 0);
    top = Math.max(top, 0);
    right = Math.min(right, window.innerWidth);
    bottom = Math.min(bottom, window.innerHeight);
    if (right - left < 1 || bottom - top < 1) return null;
    const clips = v => v === 'hidden' || v === 'clip' || v === 'scroll' || v === 'auto';
    for (let p = el.parentElement; p && p !== document.documentElement; p = p.parentElement) {
      const cs = getComputedStyle(p);
      const clipX = clips(cs.overflowX);
      const clipY = clips(cs.overflowY);
      if (!clipX && !clipY) continue;
      const pr = p.getBoundingClientRect();
      if (clipX) {
        left = Math.max(left, pr.left);
        right = Math.min(right, pr.right);
      }
      if (clipY) {
        top = Math.max(top, pr.top);
        bottom = Math.min(bottom, pr.bottom);
      }
      if (right - left < 1 || bottom - top < 1) return null;
    }
    return { left, top, right, bottom, width: right - left, height: bottom - top };
  }

  /* ------------------------------------------------------------------ *
   * Hover preview + rich note tooltip
   * ------------------------------------------------------------------ */
  let view = { left: 0, top: 0, scale: 1 };
  let pointer;
  let previewFrame;
  const heldModifiers = new Set();
  const preview = document.createElement('div');
  preview.dataset.pbPreview = '';
  preview.setAttribute('aria-hidden', 'true');
  preview.style.cssText = 'position:fixed;pointer-events:none;z-index:2147483647;border-radius:5px;background:#45d6f514;box-shadow:inset 0 0 0 2px #45d6f5;transition:none';
  const previewTag = document.createElement('div');
  previewTag.style.cssText = 'position:absolute;left:0;bottom:calc(100% + 4px);padding:2px 6px;border-radius:4px;background:#0b1118ee;border:1px solid #45d6f588;color:#8ef0ff;font:500 10.5px/1.3 "Segoe UI Variable Text","Microsoft YaHei UI","PingFang SC",sans-serif;white-space:nowrap;pointer-events:none';
  preview.append(previewTag);
  // Rich note card shown beside the hover preview when the hovered element
  // already carries persistent markers (status-colored, clamped to viewport).
  const previewNote = document.createElement('div');
  previewNote.dataset.pbPreviewNote = '';
  previewNote.style.cssText = 'position:fixed;left:0;top:0;pointer-events:none;z-index:2147483647;display:none;box-sizing:border-box;width:max-content;max-width:min(300px, calc(100vw - 24px));padding:7px 9px 8px;border-radius:7px;background:#0b1118f5;border:1px solid #45d6f588;color:#dbe7f3;font:500 11px/1.5 "Segoe UI Variable Text","Microsoft YaHei UI","PingFang SC",sans-serif;box-shadow:0 10px 28px #000000a6, 0 0 0 1px #00000066;white-space:normal;overflow-wrap:anywhere';
  const STATUS_TONE = {
    open: { border: '#f59e0b', tint: 'rgba(245, 158, 11, 0.09)', ink: '#fbbf24', chip: 'rgba(245, 158, 11, 0.16)' },
    resolved: { border: '#22c55e', tint: 'rgba(34, 197, 94, 0.06)', ink: '#4ade80', chip: 'rgba(34, 197, 94, 0.16)' },
    deferred: { border: '#94a3b8', tint: 'rgba(148, 163, 184, 0.07)', ink: '#cbd5e1', chip: 'rgba(148, 163, 184, 0.16)' }
  };
  const STATUS_RANK = { open: 0, deferred: 1, resolved: 2 };
  const tooltipText = (value, limit) => {
    const flat = String(value == null ? '' : value).replace(/\s+/g, ' ').trim();
    return flat.length > limit ? flat.slice(0, limit - 1).trimEnd() + '…' : flat;
  };

  const annotateActive = () => !isReadOnly() && (settings.annotateMode || (settings.trigger !== 'none' && heldModifiers.has(settings.trigger)));

  function resetPreviewStyle() {
    preview.style.background = '#45d6f514';
    preview.style.boxShadow = 'inset 0 0 0 2px #45d6f5';
    previewTag.style.background = '#0b1118ee';
    previewTag.style.borderColor = '#45d6f588';
    previewTag.style.color = '#8ef0ff';
  }

  function renderNoteTooltip(target, group, rect) {
    const items = group.map(entry => entry.item);
    const primary = group[0].item;
    const tone = STATUS_TONE[primary.status] || STATUS_TONE.open;
    const known = markerState.items || [];
    const indexOf = item => known.findIndex(entry => entry && entry.id === item.id) + 1;
    const lead = markerState.strings || {};
    const strings = {
      hintClickEdit: lead.hintClickEdit || 'Click to edit the note',
      hintClickAdd: lead.hintClickAdd || 'Click to add a note',
      moreFmt: lead.moreFmt || '+{n} more',
      resolvedInFmt: lead.resolvedInFmt || 'Resolved in {v}'
    };
    const statusLabel = primary.statusLabel || primary.status;
    const rows = [];
    // Resolved / deferred notes also show where the fix landed and its summary.
    if (primary.status !== 'open' && (primary.resolvedInVersion || primary.summary)) {
      const segments = [];
      if (primary.resolvedInVersion) segments.push([tone.ink, strings.resolvedInFmt.replace('{v}', primary.resolvedInVersion)]);
      if (primary.summary) segments.push(['#c3ccdb', (segments.length ? ' · ' : '') + tooltipText(primary.summary, 80)]);
      rows.push(segments);
    }
    for (const extra of group.slice(1, 4)) {
      const extraItem = extra.item;
      const extraTone = STATUS_TONE[extra.status] || tone;
      const index = indexOf(extraItem);
      rows.push([['#8794a8', index ? '#' + index + ' ' : ''], [extraTone.ink, extraItem.statusLabel || extra.status], ['#c3ccdb', ' · ' + tooltipText(extraItem.text, 56)]]);
    }
    const node = previewNote;
    node.replaceChildren();
    node.style.borderColor = tone.border + '99';
    const header = document.createElement('div');
    header.style.cssText = 'display:flex;align-items:center;gap:5px;flex-wrap:wrap;margin-bottom:4px';
    const chip = document.createElement('span');
    chip.style.cssText = 'display:inline-flex;align-items:center;height:16px;padding:0 5px;border-radius:999px;font-size:9.5px;font-weight:700;letter-spacing:.03em;color:' + tone.ink + ';background:' + tone.chip;
    chip.textContent = statusLabel;
    header.append(chip);
    if (group.length > 1) {
      const more = document.createElement('span');
      more.style.cssText = 'font-size:9.5px;color:#8794a8';
      more.textContent = strings.moreFmt.replace('{n}', String(group.length - 1));
      header.append(more);
    }
    node.append(header);
    for (const segments of rows) {
      const line = document.createElement('div');
      for (const [color, text] of segments) {
        if (!text) continue;
        const span = document.createElement('span');
        if (color) span.style.color = color;
        span.textContent = text;
        line.append(span);
      }
      if (line.childNodes.length) node.append(line);
    }
    const text = document.createElement('div');
    text.style.cssText = 'margin-top:2px;color:#e7ecf5;font-weight:400';
    text.textContent = tooltipText(primary.text, 90);
    node.append(text);
    // Every annotated element (open, resolved or deferred) opens the editor on trigger-click.
    const annotated = group.length > 0;
    const hint = document.createElement('div');
    hint.style.cssText = 'margin-top:5px;font-size:10px;color:#8794a8;display:flex;align-items:center;gap:4px';
    const readOnly = isReadOnly() || !!lead.readOnlyHint;
    hint.textContent = '↳ ' + (readOnly ? (lead.readOnlyHint || strings.hintClickEdit) : (annotated ? strings.hintClickEdit : strings.hintClickAdd));
    node.append(hint);
    node.style.display = 'block';
    const width = node.offsetWidth;
    const height = node.offsetHeight;
    let top = rect.top - height - 9;
    if (top < 8) top = Math.min(window.innerHeight - height - 8, rect.top < 210 ? rect.bottom + 9 : rect.top + 9);
    const left = Math.min(Math.max(8, rect.left), Math.max(8, window.innerWidth - width - 8));
    node.style.left = Math.max(8, left) + 'px';
    node.style.top = Math.max(8, Math.min(top, window.innerHeight - height - 8)) + 'px';
    return node;
  }

  function drawPreview() {
    cancelAnimationFrame(previewFrame);
    if (!pointer || !annotateActive()) return resetPreview();
    previewFrame = requestAnimationFrame(drawPreview);
    const hit = document.elementFromPoint((pointer.x - view.left) / view.scale, (pointer.y - view.top) / view.scale);
    const target = noteTarget(hit);
    const rect = target?.getBoundingClientRect();
    if (!rect?.width || !rect.height) return resetPreview();
    Object.assign(preview.style, { left: rect.left + 'px', top: rect.top + 'px', width: rect.width + 'px', height: rect.height + 'px' });
    const baseLabel = labelOf(target) + ' · ' + Math.round(rect.width) + '×' + Math.round(rect.height);
    const group = markersFor(target);
    resetPreviewStyle();
    previewTag.style.top = rect.top < 26 ? 'calc(100% + 4px)' : '';
    previewTag.style.bottom = rect.top < 26 ? '' : 'calc(100% + 4px)';
    if (!group.length) {
      previewTag.textContent = baseLabel;
      previewNote.remove();
      previewNote.style.display = 'none';
    } else {
      const tone = STATUS_TONE[group[0].status] || STATUS_TONE.open;
      preview.style.background = tone.tint;
      preview.style.boxShadow = 'inset 0 0 0 2px ' + tone.border;
      previewTag.style.background = '#0b1118f5';
      previewTag.style.borderColor = tone.border + 'bb';
      previewTag.style.color = tone.ink;
      previewTag.textContent = baseLabel;
      renderNoteTooltip(target, group, rect);
      if (!previewNote.isConnected) document.body.append(previewNote);
    }
    if (!preview.isConnected) document.body.append(preview);
  }

  function resetPreview() {
    cancelAnimationFrame(previewFrame);
    preview.remove();
    previewNote.remove();
    previewNote.style.display = 'none';
  }

  function setModifier(name, down) {
    heldModifiers.delete('pointer');
    if (down) heldModifiers.add(name); else heldModifiers.delete(name);
    drawPreview();
  }

  // Keyboard: observe only, never preventDefault. Shift/Alt/Control are tracked to
  // drive the hover preview when the configured trigger modifier is held.
  for (const name of ['keydown', 'keyup']) {
    window.addEventListener(name, event => {
      if (event.repeat) return;
      const spec = event.key === 'Shift' ? 'Shift' : event.key === 'Alt' ? 'Alt' : event.key === 'Control' ? 'Control' : '';
      if (spec && settings.trigger !== 'none') setModifier(spec, name === 'keydown');
    }, true);
  }

  function rememberPointer(event) {
    pointer = { x: view.left + event.clientX * view.scale, y: view.top + event.clientY * view.scale };
  }
  document.addEventListener('pointerenter', rememberPointer);
  window.addEventListener('pointermove', event => {
    rememberPointer(event);
    const modKey = specModifierKey(settings.trigger);
    if (modKey && event[modKey] && !heldModifiers.size) heldModifiers.add(settings.trigger);
    if (modKey && !event[modKey] && settings.trigger !== 'none') heldModifiers.clear();
    if (annotateActive() || preview.isConnected || previewNote.isConnected) drawPreview();

  }, true);
  const leavePreview = () => { pointer = null; drawPreview(); };
  document.addEventListener('pointerleave', leavePreview);
  window.addEventListener('pointercancel', leavePreview, true);
  window.addEventListener('blur', resetPreview);
  window.addEventListener('pagehide', resetPreview);
  document.addEventListener('visibilitychange', resetPreview);

  /* ------------------------------------------------------------------ *
   * Capture (complete visual context)
   * ------------------------------------------------------------------ */
  const clamp = n => Math.min(1, Math.max(0, n));
  const roundInt = n => Math.round(Number.isFinite(n) ? n : 0);
  const firstFont = (value) => {
    const text = String(value || '').split(',')[0].replace(/^['"]+|['"]+$/g, '').trim();
    return text || null;
  };
  const isVisible = el => visible(el);

  function safeText(el) {
    if (!el) return null;
    const tag = (el.localName || '').toLowerCase();
    const type = (el.getAttribute('type') || '').toLowerCase();
    if (tag === 'input' && type === 'password') return null;
    let text = '';
    if (el.getAttribute('data-pb-label')) text = el.getAttribute('data-pb-label');
    if (!text && el.getAttribute('data-note-label')) text = el.getAttribute('data-note-label');
    if (!text && el.getAttribute('aria-label')) text = el.getAttribute('aria-label');
    if (!text && tag === 'input') {
      const value = el.value || el.getAttribute('placeholder') || '';
      if (type === 'password') return null;
      text = value;
    }
    if (!text && tag === 'textarea') text = el.getAttribute('placeholder') || '';
    if (!text && (tag === 'button' || tag === 'a' || tag === 'summary' || tag === 'option' || tag === 'label' || el.getAttribute('role'))) {
      text = (el.innerText || el.textContent || '').replace(/\s+/g, ' ').trim();
    }
    if (!text) text = el.getAttribute('title') || '';
    text = String(text || '').replace(/\s+/g, ' ').trim();
    return text ? text.slice(0, 60) : null;
  }

  function collectStyles(el) {
    const cs = getComputedStyle(el);
    return {
      display: cs.display,
      position: cs.position,
      width: cs.width,
      height: cs.height,
      padding: cs.padding,
      margin: cs.margin,
      gap: cs.gap,
      fontFamily: firstFont(cs.fontFamily),
      fontSize: cs.fontSize,
      fontWeight: cs.fontWeight,
      lineHeight: cs.lineHeight,
      color: cs.color,
      backgroundColor: cs.backgroundColor,
      borderColor: cs.borderColor,
      borderWidth: cs.borderWidth,
      borderRadius: cs.borderRadius,
      opacity: cs.opacity,
      zIndex: cs.zIndex,
      overflow: cs.overflow
    };
  }

  function safeAnchorsDeep(value, depth = 0) {
    if (value === null || value === undefined) return null;
    if (typeof value === 'boolean') return value;
    if (typeof value === 'number') return Number.isFinite(value) ? value : null;
    if (typeof value === 'string') return value.length > 240 ? value.slice(0, 240) : value;
    if (depth >= 5) return null;
    if (Array.isArray(value)) {
      return value.slice(0, 64).map(item => safeAnchorsDeep(item, depth + 1)).filter(item => item !== null && item !== undefined);
    }
    if (typeof value === 'object') {
      const out = {};
      let count = 0;
      for (const key of Object.keys(value)) {
        if (count >= 64) break;
        if (key === '__proto__' || key === 'constructor' || key === 'prototype') continue;
        const cleaned = safeAnchorsDeep(value[key], depth + 1);
        if (cleaned !== null && cleaned !== undefined) { out[key] = cleaned; count++; }
      }
      return out;
    }
    return null;
  }

  function anchorLabel(el) {
    return el.getAttribute('data-pb-id') || el.getAttribute('data-note-id') || el.id || el.getAttribute('aria-label') || el.localName;
  }

  function stateAnchors(el) {
    const result = {
      ariaExpanded: el.getAttribute('aria-expanded'),
      ariaSelected: el.getAttribute('aria-selected'),
      ariaPressed: el.getAttribute('aria-pressed'),
      ariaCurrent: el.getAttribute('aria-current'),
      ariaChecked: el.getAttribute('aria-checked'),
      disabled: !!(el.disabled || el.getAttribute('aria-disabled') === 'true'),
      dataState: el.dataset.pbState || el.dataset.state || null,
      openOverlays: [],
      activeTabs: [],
      custom: null
    };
    try {
      result.openOverlays = Array.from(document.querySelectorAll('dialog[open], [role="dialog"], [aria-modal="true"], [data-pb-overlay="open"]'))
        .filter(isVisible).slice(0, 6).map(anchorLabel);
    } catch { /* ignore */ }
    try {
      result.activeTabs = Array.from(document.querySelectorAll('[role="tab"][aria-selected="true"]'))
        .filter(isVisible).slice(0, 6).map(anchorLabel);
    } catch { /* ignore */ }
    try {
      const custom = api.getStateAnchors();
      if (custom && typeof custom === 'object') result.custom = safeAnchorsDeep(custom, 0);
    } catch { /* ignore */ }
    return result;
  }

  function capture(event, targetEl = null) {
    const hit = event.target instanceof Element ? event.target : document.elementFromPoint(event.clientX, event.clientY);
    const el = targetEl || noteTarget(hit) || document.body;
    const rect = el.getBoundingClientRect();
    // Keyboard-synthesized clicks report detail 0 at (0, 0); anchor at the center.
    const keyboardSynth = event.detail === 0 && event.clientX === 0 && event.clientY === 0;
    const anchor = {
      x: keyboardSynth ? 0.5 : clamp((event.clientX - rect.left) / (rect.width || 1)),
      y: keyboardSynth ? 0.5 : clamp((event.clientY - rect.top) / (rect.height || 1)),
      noteId: el.getAttribute('data-pb-id') || el.getAttribute('data-note-id') || null,
      noteLabel: el.getAttribute('data-pb-label') || el.getAttribute('data-note-label') || null,
      tag: el.localName,
      role: el.getAttribute('role') || null,
      textSnippet: safeText(el),
      path: [],
      scroll: [],
      rect: {
        x: roundInt(rect.left),
        y: roundInt(rect.top),
        width: roundInt(rect.width),
        height: roundInt(rect.height)
      },
      viewport: {
        width: window.innerWidth,
        height: window.innerHeight,
        dpr: window.devicePixelRatio || 1
      },
      styles: collectStyles(el),
      stateAnchors: stateAnchors(el)
    };
    for (let node = el, d = 0; node; node = node.parentElement, d++) {
      if (node.scrollLeft || node.scrollTop) {
        anchor.scroll.push([d, Math.max(0, Math.round(node.scrollLeft)), Math.max(0, Math.round(node.scrollTop))]);
      }
      if (node.parentElement) anchor.path.unshift(Array.prototype.indexOf.call(node.parentElement.children, node));
    }
    let state;
    try { state = api.current(); } catch { state = { page: '', section: '' }; }
    if (!state || typeof state !== 'object') state = { page: '', section: '' };
    return { anchor, state, scenario: new URLSearchParams(location.search).get('scenario') || '' };
  }

  /* ------------------------------------------------------------------ *
   * Persistent canvas markers (exact element, notes of THIS pane only)
   * ------------------------------------------------------------------ */
  const markerLayer = document.createElement('div');
  markerLayer.dataset.pbMarkerLayer = '';
  markerLayer.setAttribute('aria-hidden', 'true');
  markerLayer.style.cssText = 'position:fixed;inset:0;pointer-events:none;z-index:2147483645;overflow:hidden';
  // Only touch the DOM once there is something to show (or after having shown something).
  let markerMounted = false;
  const markerState = { visible: true, items: [], strings: {} };
  const elementToMarkers = new Map();   // exact Element -> [{ item, el, status }] (visible markers only)
  let markerRaf = 0;
  const BADGE_H = 18;
  const BADGE_HALF = 8;   // pill center straddles the element's top-right corner by half this
  // A badge is only clickable where it is actually drawn: bounding-rect hit tests
  // (elementFromPoint / CDP mouse events). An ancestor with overflow:hidden can
  // clip the pill while the box itself stays visible, so walk up the box's
  // ancestors and verify every clipping rect still contains the badge center.
  function badgeHittable(badge, box) {
    const rect = badge.getBoundingClientRect();
    if (!(rect.width > 0 && rect.height > 0)) return false;
    const x = rect.left + rect.width / 2;
    const y = rect.top + rect.height / 2;
    if (x < 0 || y < 0 || x > window.innerWidth || y > window.innerHeight) return false;
    for (let node = box.parentElement; node && node !== document.body && node !== document.documentElement; node = node.parentElement) {
      const cs = getComputedStyle(node);
      const clipX = cs.overflowX !== 'visible';
      const clipY = cs.overflowY !== 'visible';
      if (!clipX && !clipY) continue;
      const nr = node.getBoundingClientRect();
      if (clipX && (x < nr.left || x > nr.right)) return false;
      if (clipY && (y < nr.top || y > nr.bottom)) return false;
    }
    return true;
  }

  function makeBox() {
    const box = document.createElement('div');
    box.dataset.pbMarkerBox = '';
    box.style.cssText = 'position:fixed;pointer-events:none;box-sizing:border-box;border-radius:5px;transition:none';
    const badge = document.createElement('button');
    badge.type = 'button';
    badge.dataset.pbMarkerBadge = '';
    badge.setAttribute('role', 'button');
    badge.style.cssText = 'position:absolute;left:0;top:0;pointer-events:auto;display:inline-flex;align-items:center;justify-content:center;min-width:18px;height:18px;padding:0 5px;border-radius:9px;border:1px solid #0c0f14;box-sizing:border-box;font:700 10px/1 "Segoe UI Variable Text","Microsoft YaHei UI","PingFang SC",sans-serif;letter-spacing:0;cursor:pointer;white-space:nowrap;box-shadow:0 1px 4px #00000099;transition:none';
    box.append(badge);
    return box;
  }
  function applyStatusStyle(box, badge, status) {
    const tone = STATUS_TONE[status] || STATUS_TONE.open;
    if (status === 'resolved') {
      box.style.border = '1.5px dashed rgba(34, 197, 94, 0.72)';
      box.style.background = 'rgba(34, 197, 94, 0.05)';
      box.style.boxShadow = 'none';
    } else if (status === 'deferred') {
      box.style.border = '1.5px dashed rgba(148, 163, 184, 0.72)';
      box.style.background = 'rgba(148, 163, 184, 0.05)';
      box.style.boxShadow = 'none';
    } else {
      box.style.border = '1.5px solid #f59e0b';
      box.style.background = 'rgba(245, 158, 11, 0.09)';
      box.style.boxShadow = '0 0 0 1px rgba(12, 15, 20, 0.45)';
    }
    box.dataset.pbMarkerStatus = status;
    badge.dataset.pbMarkerStatus = status;
    badge.style.background = tone.ink;
    badge.style.color = status === 'open' ? '#231a0c' : '#0c0f14';
  }
  function normalizeItem(item) {
    if (!item || typeof item !== 'object' || typeof item.id !== 'string' || !item.id) return null;
    const anchor = item.anchor && typeof item.anchor === 'object' ? item.anchor : null;
    if (!anchor) return null;
    return {
      id: item.id,
      index: Number.isFinite(item.index) ? item.index : 0,
      status: item.status === 'resolved' || item.status === 'deferred' ? item.status : 'open',
      statusLabel: typeof item.statusLabel === 'string' && item.statusLabel ? item.statusLabel : String(item.status || 'open'),
      text: typeof item.text === 'string' ? item.text : '',
      summary: typeof item.summary === 'string' ? item.summary : '',
      resolvedInVersion: typeof item.resolvedInVersion === 'string' && item.resolvedInVersion ? item.resolvedInVersion : null,
      updatedAt: Number.isFinite(item.updatedAt) ? item.updatedAt : 0,
      exactIdOnly: item.exactIdOnly === true,
      anchor: { noteId: anchor.noteId, tag: anchor.tag, path: Array.isArray(anchor.path) ? anchor.path : null }
    };
  }
  function markerGroupSort(a, b) {
    return (STATUS_RANK[a.status] - STATUS_RANK[b.status]) || ((b.item.updatedAt || 0) - (a.item.updatedAt || 0));
  }
  // Exact elements carrying markers, primary status first:
  // open > deferred > resolved, then most-recently updated.
  function markersFor(el) {
    if (!el) return [];
    const group = elementToMarkers.get(el);
    return group ? group.slice().sort(markerGroupSort) : [];
  }
  let markerLayoutSnapshot = '';
  // Report, for EVERY note the shell sent (even while pins are toggled OFF),
  // where its target currently is inside this iframe: `{ id, status, inView,
  // rect }` using the clipped visible rect. The shell uses it for the drawer's
  // "Visible on page only" filter and the curved SVG connectors. Deduped by
  // snapshot so idle frames send nothing.
  function sendMarkerLayout() {
    const items = Array.isArray(markerState.items) ? markerState.items : [];
    const layout = items.map(item => {
      const target = resolveExact(item.anchor, item.exactIdOnly === true);
      const r = target ? clippedVisibleRect(target) : null;
      return {
        id: item.id,
        status: item.status,
        inView: !!r,
        rect: r ? {
          left: Math.round(r.left * 100) / 100,
          top: Math.round(r.top * 100) / 100,
          right: Math.round(r.right * 100) / 100,
          bottom: Math.round(r.bottom * 100) / 100,
          width: Math.round(r.width * 100) / 100,
          height: Math.round(r.height * 100) / 100
        } : null
      };
    });
    let snapshot;
    try { snapshot = JSON.stringify(layout); } catch { snapshot = ''; }
    if (snapshot === markerLayoutSnapshot) return;
    markerLayoutSnapshot = snapshot;
    send('markerLayout', { layout });
  }
  function drawMarkers() {
    markerRaf = 0;
    // Layout reporting runs regardless of pin visibility so `#onlyVisible` and
    // the connectors keep working when pins are toggled OFF.
    sendMarkerLayout();
    const items = Array.isArray(markerState.items) ? markerState.items : [];
    if (!markerState.visible || !items.length) {
      if (elementToMarkers.size) elementToMarkers.clear();
      if (previewNote.isConnected) previewNote.remove();
      previewNote.style.display = 'none';
      if (markerMounted) {
        markerMounted = false;
        markerLayer.replaceChildren();
        markerLayer.remove();
      }
      return;
    }
    const groups = new Map();
    for (const item of items) {
      const el = resolveExact(item.anchor, item.exactIdOnly === true);
      if (!el) continue; // hidden / removed: skip until the exact element is visible again
      let list = groups.get(el);
      if (!list) { list = []; groups.set(el, list); }
      list.push({ item, el, status: item.status });
    }
    const vw = window.innerWidth;
    const vh = window.innerHeight;
    const seen = new Set();
    elementToMarkers.clear();
    if (groups.size && !markerMounted) { markerMounted = true; if (markerLayer.parentElement !== document.body) document.body.append(markerLayer); }
    const live = new Map();
    for (const box of markerLayer.querySelectorAll('[data-pb-marker-box]')) {
      const key = box.dataset.pbMarkerElement || '';
      if (!key || live.has(key)) { box.remove(); continue; }
      live.set(key, box);
    }
    let liveIndex = 0;
    for (const [el, raw] of groups) {
      const group = raw.slice().sort(markerGroupSort);
      const rect = el.getBoundingClientRect();
      if (!(rect.width > 0 && rect.height > 0)) continue;
      const primary = group[0];
      const naturalKey = el.getAttribute('data-pb-id') || el.getAttribute('data-note-id') || '';
      const key = naturalKey || ('el-' + (++liveIndex));
      if (seen.has(key)) continue;
      seen.add(key);
      let box = live.get(key) || null;
      let badge = box ? box.querySelector('[data-pb-marker-badge]') : null;
      if (!box || !badge) {
        const fresh = makeBox();
        box = fresh;
        badge = fresh.querySelector('[data-pb-marker-badge]');
        markerLayer.append(box);
      }
      if (box.dataset.pbMarkerElement !== key) { box.dataset.pbMarkerElement = key; }
      box.dataset.pbMarkerElementId = naturalKey;
      box.dataset.pbMarkerNoteIds = group.map(entry => entry.item.id).join(' ');
      applyStatusStyle(box, badge, primary.status);
      badge.dataset.pbMarkerNoteIds = group.map(entry => entry.item.id).join(' ');
      badge.dataset.pbNoteId = primary.item.id;
      const label = group.length > 1 ? String(group.length) : (primary.item.index ? '#' + primary.item.index : '#1');
      if (badge.textContent !== label) badge.textContent = label;
      const statusLabel = primary.item.statusLabel || primary.status;
      const summaryPart = primary.status !== 'open' && primary.item.summary ? ' — ' + tooltipText(primary.item.summary, 120) : '';
      const morePart = group.length > 1 ? ' (+' + (group.length - 1) + ')' : '';
      const title = statusLabel + ': ' + tooltipText(primary.item.text, 140) + summaryPart + morePart;
      if (badge.title !== title) badge.title = title;
      // Box covers the element (overflow stays visible so the pill straddling a
      // top-right corner is not clipped); the pill is clamped inside the viewport.
      const boxLeft = Math.max(0, rect.left);
      const boxTop = Math.max(0, rect.top);
      const boxRight = Math.min(rect.right, vw);
      const boxBottom = Math.min(rect.bottom, vh);
      Object.assign(box.style, { left: boxLeft + 'px', top: boxTop + 'px', width: Math.max(0, boxRight - boxLeft) + 'px', height: Math.max(0, boxBottom - boxTop) + 'px' });
      badge.style.display = '';
      const bw = badge.offsetWidth || 18;
      const bx = Math.min(Math.max(2, Math.round(rect.right - BADGE_HALF)), Math.max(2, vw - bw - 2));
      const by = Math.min(Math.max(2, Math.round(rect.top - BADGE_HALF)), Math.max(2, vh - BADGE_H - 2));
      badge.dataset.pbMarkerLeft = String(bx);
      badge.dataset.pbMarkerTop = String(by);
      badge.style.left = (bx - boxLeft) + 'px';
      badge.style.top = (by - boxTop) + 'px';
      elementToMarkers.set(el, group);
    }
    for (const [key, box] of live) {
      if (!seen.has(key)) box.remove();
    }
    if (!elementToMarkers.size) {
      markerLayer.replaceChildren();
      markerLayer.remove();
      markerMounted = false;
      return;
    }
    // Hidden pass: a pill clipped by an overflow:hidden ancestor or covered by
    // a higher layer (e.g. under the annotate-mode preview) is not clickable
    // where it is drawn -> hide it so plain clicks fall through to the demo.
    for (const box of markerLayer.querySelectorAll('[data-pb-marker-box]')) {
      const badge = box.querySelector('[data-pb-marker-badge]');
      if (!badge) continue;
      const bx = Number(badge.dataset.pbMarkerLeft || 0);
      const by = Number(badge.dataset.pbMarkerTop || 0);
      const bw = badge.offsetWidth || 18;
      let blocked = !badgeHittable(badge, box);
      if (!blocked && !annotateActive()) {
        const cx = bx + bw / 2;
        const cy = by + BADGE_H / 2;
        const hit = (cx > 0 && cy > 0 && cx < window.innerWidth && cy < window.innerHeight) ? document.elementFromPoint(cx, cy) : null;
        if (hit && hit !== badge && !badge.contains(hit)) blocked = true;
      }
      badge.style.display = blocked ? 'none' : '';
    }
    // Keep an open hover tooltip in sync after live DOM changes (e.g. a note
    // added/resolved while the cursor stays on its element).
    if (previewNote.style.display === 'block') drawPreview();
  }
  function scheduleMarkers() {
    if (markerRaf) return;
    markerRaf = requestAnimationFrame(drawMarkers);
  }
  function setMarkers(msg) {
    const items = [];
    for (const raw of Array.isArray(msg.items) ? msg.items : []) {
      const item = normalizeItem(raw);
      if (item) items.push(item);
    }
    markerState.visible = msg.visible !== false;
    markerState.items = items;
    // Historical (non-latest) pane: read-only pins (view/tooltip only).
    if (msg.readOnly === true) settings.readOnly = true;
    else if (msg.readOnly === false) settings.readOnly = false;
    syncReadOnlyAttr();
    const strings = msg.strings && typeof msg.strings === 'object' ? msg.strings : {};
    markerState.strings = {
      hintClickEdit: typeof strings.hintClickEdit === 'string' ? strings.hintClickEdit : '',
      hintClickAdd: typeof strings.hintClickAdd === 'string' ? strings.hintClickAdd : '',
      moreFmt: typeof strings.moreFmt === 'string' ? strings.moreFmt : '',
      resolvedInFmt: typeof strings.resolvedInFmt === 'string' ? strings.resolvedInFmt : '',
      readOnlyHint: typeof strings.readOnlyHint === 'string' ? strings.readOnlyHint : ''
    };
    if (markerRaf) { cancelAnimationFrame(markerRaf); markerRaf = 0; }
    drawMarkers();
    if (annotateActive() || preview.isConnected || previewNote.isConnected) drawPreview();
  }
  // Shell hover: mark the matching box / badge so hovered notes stand out and
  // sibling notes can be flagged dimmed by the shell's connector layer.
  function applyHoverNote(noteId) {
    const live = noteId ? String(noteId) : '';
    for (const box of document.querySelectorAll('[data-pb-marker-box]')) {
      const ids = (box.dataset.pbMarkerNoteIds || '').split(/\s+/).filter(Boolean);
      const on = !!live && ids.includes(live);
      if (on) box.setAttribute('data-pb-marker-hover', 'true'); else box.removeAttribute('data-pb-marker-hover');
      const badge = box.querySelector('[data-pb-marker-badge]');
      if (badge) {
        if (on) badge.setAttribute('data-pb-marker-hover', 'true'); else badge.removeAttribute('data-pb-marker-hover');
      }
    }
  }

  // Keep marker positions in sync with scroll (capture), resize and DOM changes
  // (lightweight MutationObserver throttled through requestAnimationFrame).
  let resizeTimer = 0;
  let resizeFrame = 0;
  window.addEventListener('scroll', scheduleMarkers, true);
  document.addEventListener('scroll', scheduleMarkers, true);
  document.addEventListener('load', scheduleMarkers, true);
  window.addEventListener('resize', () => {
    cancelAnimationFrame(resizeFrame);
    resizeFrame = requestAnimationFrame(drawMarkers);
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(drawMarkers, 80);
  });
  if (typeof MutationObserver === 'function' && document.body) {
    // Layout reporting must also react to live DOM changes (a drawer closing,
    // a filter re-rendering the list…) even while pins are toggled OFF, so the
    // observer only stays idle when there are no notes to place at all.
    const markerObserver = new MutationObserver(records => {
      if (!markerState.items.length) return;
      for (const record of records) {
        if (record.target && (record.target === markerLayer || markerLayer.contains(record.target))) continue;
        scheduleMarkers();
        return;
      }
    });
    markerObserver.observe(document.body, { childList: true, subtree: true, attributes: true, attributeFilter: ['class', 'style', 'hidden', 'open', 'data-pb-id', 'data-note-id', 'data-pb-state', 'data-pb-overlay'] });
  }

  // Badge click without the annotate gesture: ask the shell to open the Notes
  // drawer and focus the primary note. Capture phase stops the demo from
  // seeing the click; plain clicks anywhere else pass straight through.
  window.addEventListener('click', event => {
    const badge = event.target instanceof Element ? event.target.closest('[data-pb-marker-badge]') : null;
    if (!badge || !badge.isConnected || shouldIntercept(event)) return;
    event.preventDefault();
    event.stopImmediatePropagation();
    // Re-sync before firing: after live DOM shifts the pill may belong to
    // another element now and its cached note is stale.
    if (markerRaf) { cancelAnimationFrame(markerRaf); markerRaf = 0; }
    drawMarkers();
    if (!badge.isConnected || badge.style.display === 'none') return;
    const noteIds = (badge.dataset.pbMarkerNoteIds || '').split(/\s+/).filter(Boolean);
    const noteId = badge.dataset.pbNoteId || noteIds[0] || '';
    requestAnimationFrame(drawMarkers);
    send('selectMarker', { noteId, noteIds: noteIds.length ? noteIds : [noteId], openEditor: false });
  }, true);
  // A badge mousedown must not start a text selection / drag in the demo.
  window.addEventListener('mousedown', event => {
    const badge = event.target instanceof Element ? event.target.closest('[data-pb-marker-badge]') : null;
    if (!badge || shouldIntercept(event)) return;
    event.preventDefault();
  }, true);

  /* ------------------------------------------------------------------ *
   * Gesture interception (only for shift+click or annotate mode)
   * ------------------------------------------------------------------ */
  let pending = null;
  let consumed = false;
  const PENDING_LIFETIME = 3000;
  function shouldIntercept(event) {
    if (event.button !== 0) return false;
    // Historical (non-latest) panes are strictly read-only: let demo clicks
    // through, and let a trigger-click on an existing pin still reach the shell
    // (which focuses the card view-only + shows the read-only toast).
    if (settings.annotateMode && !isReadOnly()) return true;
    if (settings.trigger === 'none') return false;
    const key = modifierKey(settings.trigger);
    return !!key && !!event[key];
  }
  function intercept(event) {
    const type = event.type;
    if (type === 'pointerdown') { pending = null; consumed = false; }
    if (consumed) {
      event.preventDefault();
      event.stopImmediatePropagation();
      if (type === 'click') { consumed = false; }
      return;
    }
    const active = shouldIntercept(event) || (pending && Date.now() - pending.at < PENDING_LIFETIME);
    if (!active) return;
    event.preventDefault();
    event.stopImmediatePropagation();
    if (type === 'pointerdown' || (type === 'mousedown' && !pending)) {
      const hit = event.target instanceof Element ? event.target : document.elementFromPoint(event.clientX, event.clientY);
      pending = { at: Date.now(), data: capture(event, noteTarget(hit) || null) };
    }
    if (type === 'pointerup' || type === 'mouseup' || type === 'click') {
      if (!consumed) {
        const hit = event.target instanceof Element ? event.target : document.elementFromPoint(event.clientX, event.clientY);
        const target = noteTarget(hit) || null;
        const data = pending?.data || capture(event, target);
        // Strict element identity (el === target): any note pinned on THIS exact
        // element (open, deferred or resolved) jumps straight to edit; only
        // unannotated elements start a new note. A parent pin never captures a
        // click that lands on an unannotated child control.
        const group = target ? markersFor(target) : [];
        resetPreview();
        if (group.length) {
          // markersFor() sorts by status priority (open > deferred > resolved),
          // then most-recently updated, so group[0] is the primary note.
          const primary = group[0].item;
          // Historical pane: the shell turns openEditor:true into a view-only
          // focus + read-only toast (never the Edit dialog).
          send('selectMarker', { noteId: primary.id, noteIds: group.map(m => m.item.id), openEditor: true, captureData: data });
        } else {
          // Unannotated element: on a historical pane the shell refuses the
          // Add dialog and shows the read-only toast instead.
          send('annotate', data);
        }
      }
      pending = null;
      consumed = type !== 'click';
      if (consumed) setTimeout(() => { consumed = false; }, 0);
    }
  }
  for (const name of ['pointerdown', 'mousedown', 'pointerup', 'mouseup', 'click', 'dblclick']) {
    window.addEventListener(name, intercept, { capture: true, passive: false });
  }
  window.addEventListener('pointercancel', () => { pending = null; consumed = false; }, true);

  /* ------------------------------------------------------------------ *
   * Locate / highlight
   * ------------------------------------------------------------------ */
  function resolve(anchor) {
    let node = document.documentElement;
    let nearby = node;
    for (const index of anchor.path || []) {
      node = node.children[index];
      if (!node || !visible(node)) break;
      nearby = node;
    }
    const noteId = anchor.noteId;
    if (noteId) {
      const selector = '[data-pb-id=' + CSS.escape(noteId) + '], [data-note-id=' + CSS.escape(noteId) + ']';
      const matches = document.querySelectorAll(selector);
      const direct = node && (node.getAttribute('data-pb-id') === noteId || node.getAttribute('data-note-id') === noteId);
      const target = (direct && visible(node) ? node : Array.from(matches).find(visible));
      if (target) return { target, approximate: false };
    }
    const approximate = !!noteId || node !== nearby || (nearby && nearby.localName !== anchor.tag);
    return { target: nearby, approximate: !!approximate };
  }

  let clearMark;
  function highlight(target, anchor, approximate) {
    clearMark?.();
    const valid = () => target && target.isConnected && visible(target);
    if (!valid()) return;
    const box = document.createElement('div');
    box.setAttribute('aria-hidden', 'true');
    box.dataset.pbHighlight = '';
    box.style.cssText = 'pointer-events:none;position:fixed;z-index:2147483647;border:2px solid #f5b85b;border-radius:6px;box-shadow:0 0 0 2px #0c0f14dd';
    const dot = document.createElement('div');
    dot.style.cssText = 'position:absolute;width:16px;height:16px;border-radius:50%;transform:translate(-50%,-50%);background:#f5b85b;border:3px solid #332612;box-shadow:0 0 0 2px #f5b85b';
    box.append(dot);
    function position() {
      const rect = target.getBoundingClientRect();
      const ax = Number.isFinite(anchor.x) ? anchor.x : 0.5;
      const ay = Number.isFinite(anchor.y) ? anchor.y : 0.5;
      const x = rect.left + rect.width * ax;
      const y = rect.top + rect.height * ay;
      Object.assign(box.style, { left: rect.left - 2 + 'px', top: rect.top - 2 + 'px', width: rect.width + 4 + 'px', height: rect.height + 4 + 'px' });
      dot.style.left = rect.width * ax + 'px';
      dot.style.top = rect.height * ay + 'px';
      return { x, y };
    }
    document.body.append(box);
    send('located', { ...position(), approximate });
    window.addEventListener('scroll', position, true);
    window.addEventListener('resize', position);
    function checkTarget() {
      if (!valid()) return clearMark();
      frame = requestAnimationFrame(checkTarget);
    }
    let frame = requestAnimationFrame(checkTarget);
    const timer = setTimeout(() => clearMark(), 3200);
    clearMark = () => {
      clearMark = null;
      cancelAnimationFrame(frame);
      clearTimeout(timer);
      window.removeEventListener('scroll', position, true);
      window.removeEventListener('resize', position);
      box.remove();
    };
  }

  let revision = 0;
  const nextFrame = () => new Promise(resolve => requestAnimationFrame(resolve));
  async function runControl(id, value) {
    if (typeof id !== 'string' || !id) return;
    try { await api.runControl(id, value); } catch { /* demo control failed */ }
    await nextFrame();
    sync();
    if (typeof drawMarkers === 'function') { try { drawMarkers(); } catch { /* ignore */ } }
    await nextFrame();
    sendControls(false);
  }
  async function navigate(msg) {
    const request = ++revision;
    navigationId = msg.navigation;
    resetPreview();
    clearMark?.();
    if (msg.type === 'go') {
      try { await api.go(msg.page, msg.section); } catch { /* ignore */ }
    } else if (msg.type === 'locate') {
      try { await api.restore(msg.state); } catch { /* ignore */ }
    }
    if (request !== revision) return;
    // Always report the post-navigation state: the shell's navigation token
    // moved on with this command, and a route-equal locate would otherwise
    // send nothing at all.
    const route = sync({ forceState: true });
    await nextFrame();
    if (request !== revision) return;
    if (msg.type !== 'locate') return;
    const anchor = msg.anchor || {};
    const { target, approximate } = resolve(anchor);
    const ax = Number.isFinite(anchor.x) ? anchor.x : 0.5;
    const ay = Number.isFinite(anchor.y) ? anchor.y : 0.5;
    for (const row of anchor.scroll || []) {
      if (!Array.isArray(row) || row.length !== 3) continue;
      const [depth, left, top] = row;
      let node = target;
      for (let i = 0; node && i < depth; i++) node = node.parentElement;
      node?.scrollTo?.(left, top);
    }
    try { target.scrollIntoView({ block: 'center', inline: 'center', behavior: 'instant' }); } catch { try { target.scrollIntoView(); } catch { /* ignore */ } }
    // A large canvas or blank container can span several scroll screens.
    for (let node = target.parentElement; node; node = node.parentElement) {
      const rect = target.getBoundingClientRect();
      const bounds = node === document.scrollingElement ? { top: 0, left: 0 } : node.getBoundingClientRect();
      const px = rect.left + rect.width * ax - bounds.left;
      const py = rect.top + rect.height * ay - bounds.top;
      if (px < 0 || px > node.clientWidth) node.scrollLeft += px - node.clientWidth / 2;
      if (py < 0 || py > node.clientHeight) node.scrollTop += py - node.clientHeight / 2;
    }
    await nextFrame();
    if (request === revision && sync() === route) highlight(target, anchor, approximate);
  }

  /* ------------------------------------------------------------------ *
   * Message bus
   * ------------------------------------------------------------------ */
  window.addEventListener('message', event => {
    const msg = event.data;
    if (event.source !== parent || !msg || msg.channel !== CHANNEL) return;
    if (origin !== '*' && event.origin !== origin) return;
    switch (msg.type) {
      case 'view':
        if (msg.view && Number.isFinite(msg.view.left) && Number.isFinite(msg.view.top) && Number.isFinite(msg.view.scale) && msg.view.scale > 0) {
          view = msg.view;
        }
        break;
      case 'settings':
        if (msg.settings && typeof msg.settings === 'object') {
          settings = {
            annotateMode: !!msg.settings.annotateMode,
            trigger: ['Shift', 'Alt', 'Control', 'none'].includes(msg.settings.trigger) ? msg.settings.trigger : DEFAULTS.trigger,
            paletteEnabled: msg.settings.paletteEnabled !== false,
            paletteShortcut: msg.settings.paletteShortcut && typeof msg.settings.paletteShortcut === 'object' ? msg.settings.paletteShortcut : DEFAULTS.paletteShortcut,
            readOnly: msg.settings.readOnly === true
          };
          syncReadOnlyAttr();
          // Historical panes are strictly read-only: never show annotate preview.
          if (!settings.readOnly && (settings.annotateMode || (settings.trigger !== 'none' && heldModifiers.has(settings.trigger)))) drawPreview();
          else resetPreview();
        }
        break;
      case 'markers': setMarkers(msg); break;
      case 'hoverNote': applyHoverNote(msg.noteId); break;
      case 'modifier':
        if (typeof msg.name === 'string' && ['Shift', 'Alt', 'Control'].includes(msg.name)) setModifier(msg.name, !!msg.down);
        break;
      case 'highlightMarker': {
        // Badge click: briefly highlight the exact element the marker belongs to.
        const item = Array.isArray(markerState.items) ? markerState.items.find(entry => entry.id === msg.noteId) : null;
        const el = item ? resolveExact(item.anchor) : null;
        if (el) highlight(el, item.anchor, false);
        break;
      }
      case 'resetPreview': resetPreview(); break;
      case 'leavePreview': leavePreview(); break;
      case 'runControl':
        runControl(msg.id, msg.value).catch(() => {});
        break;
      case 'getCaptureContext': {
        let state;
        try { state = api.current(); } catch { state = fallbackState(); }
        if (!state || typeof state !== 'object') state = fallbackState();
        send('captureContext', {
          requestId: typeof msg.requestId === 'string' ? msg.requestId : '',
          state,
          scroll: { x: Math.round(window.scrollX || 0), y: Math.round(window.scrollY || 0) }
        });
        break;
      }
      case 'go':
      case 'locate':
        navigate(msg).catch(() => send('error'));
        break;
      default: break;
    }
  });

  // Command palette chord: the single keyboard shortcut this bridge may consume.
  window.addEventListener('keydown', event => {
    if (event.defaultPrevented || event.isComposing) return;
    // Annotate mode: Esc leaves annotate mode (the shell also handles Esc when
    // it has focus; this covers the case where focus is inside the demo).
    if (event.key === 'Escape') {
      if (!settings.annotateMode) return;
      // If the demo's own editable control has focus, let Escape pass through
      // (e.g. close a composer) instead of stealing it to exit annotate mode.
      const active = document.activeElement;
      if (active && (active.tagName === 'INPUT' || active.tagName === 'TEXTAREA' || active.tagName === 'SELECT' || active.isContentEditable)) return;
      event.preventDefault();
      event.stopPropagation();
      send('exitAnnotate', {});
      return;
    }
    if (!settings.paletteEnabled) return;
    if (!chordMatches(event, settings.paletteShortcut)) return;
    event.preventDefault();
    event.stopPropagation();
    send('palette', {});
  }, true);

  {
    const initialControls = sanitizeControls(api.getControls());
    try { lastControlsSnapshot = JSON.stringify(initialControls); } catch { lastControlsSnapshot = ''; }
    // The initial state rides along with the handshake: the shell then knows
    // this pane's route before its first `locate`/`go` round-trip completes,
    // so marker relevance is never evaluated against a null lastState.
    let initialState = null;
    try { initialState = api.current(); } catch { initialState = null; }
    if (!initialState || typeof initialState !== 'object' || Array.isArray(initialState)) initialState = fallbackState();
    send('ready', { controls: initialControls, state: initialState });
  }
})();
