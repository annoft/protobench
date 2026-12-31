#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""protobench CLI - zero-dependency HTML prototype workbench manager.

A single-file Python 3.9+ standard-library tool that can:
  * scaffold (``init``) and upgrade (``upgrade-shell``) a protobench workbench
  * serve a workbench locally (``serve``) with the workbench feedback API
  * query / resolve design feedback (``notes``, ``resolve``, ``export-md``)
  * produce a final UI handoff packet (``handoff``)
  * compute deterministic version digests (``digest``, same as ``snapshots.js``)
  * capture multi-viewport screenshots and audit layout with a pure-Python CDP
    WebSocket client (``screenshot``)
  * remove generated workbenches safely (``clean``)

NO third-party dependencies. Only the Python standard library is used.
Works on Windows, macOS and Linux.

Shared contracts with the immutable shell (``assets/shell``):
  * shell directory: ``<skill>/assets/shell`` (relative to this script)
  * shell files: index.html, workbench.css, workbench.js, bridge.js,
    snapshots.js, serve.py
  * shell marker: ``<meta name="protobench-shell" content="protobench-v1">``
  * version marker: ``<meta name="protobench-version" content="<id>">``
  * config: ``window.ProtobenchConfig = { ... };`` (pure JSON literal)
  * feedback store: ``feedback.json`` (schemaVersion 2) - the ONLY persisted
    feedback artifact. ``feedback.md`` is rendered on demand, never stored.
"""

from __future__ import annotations

import argparse
import base64
import datetime as _dt
import hashlib
import html
import json
import mimetypes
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
import urllib.parse
import urllib.request
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

__version__ = "1.2.0"

# ---------------------------------------------------------------------------
# Shared contracts
# ---------------------------------------------------------------------------

SHELL_MARKER = '<meta name="protobench-shell" content="protobench-v1">'
SHELL_FILES = (
    "index.html",
    "workbench.css",
    "workbench.js",
    "bridge.js",
    "snapshots.js",
    "serve.py",
)
# Worktree-owned helper written by ``init`` only (NOT a shell file, so
# ``upgrade-shell`` never touches it and custom edits survive).
GITIGNORE_FILE_NAME = ".gitignore"
GITIGNORE_CONTENT = (
    "# Protobench runtime/temporary artifacts (never commit)\n"
    "_screenshots/\n"
    "__pycache__/\n"
    "*.pyc\n"
    "*.tmp\n"
)

DEFAULT_PORT = 18474
FEEDBACK_FILE_NAME = "feedback.json"
SCHEMA_VERSION = 2
STATUSES = ("open", "resolved", "deferred")
AUTHORS = ("user", "agent")
MAX_NOTE_TEXT = 4000
MAX_MESSAGES = 200
ID_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,200}$")
VERSION_ID_RE = re.compile(r"^v[1-9][0-9]*$")
# BCP-47-ish locale tag accepted by ``init --locale`` (e.g. zh-CN, en, ja, zh-TW,
# zh-Hant-TW, es-419): language [-script] [-region] [-variant]*
LOCALE_TAG_RE = re.compile(
    r"^[A-Za-z]{2,3}(-[A-Za-z]{4})?(-([A-Za-z]{2}|[0-9]{3}))?(-[A-Za-z0-9]{4,8})*$"
)


def normalize_locale_arg(value: Optional[str]) -> Optional[str]:
    """Validate/normalize the ``--locale`` value for ``init``.

    Accepts ``"auto"`` (follow browser/system language) or any BCP-47 locale
    tag (``zh-CN``, ``en``, ``ja``, ``ko``, ``zh-TW`` ...). Returns ``"auto"``
    for empty/auto input, the canonical tag for explicit locales, or ``None``
    when the value is malformed.
    """
    raw = (value or "").strip()
    if not raw or raw.lower() == "auto":
        return "auto"
    raw = raw.replace("_", "-")
    if not LOCALE_TAG_RE.match(raw):
        return None
    parts = raw.split("-")
    norm = [parts[0].lower()]
    for part in parts[1:]:
        if len(part) == 4 and part.isalpha():
            norm.append(part.title())  # script subtag: Hans, Latn
        elif len(part) == 2 and part.isalpha():
            norm.append(part.upper())  # region subtag: CN, TW
        else:
            norm.append(part.lower())
    return "-".join(norm)

# Fallbacks used only when protobench.config.js does not define them.
DEFAULT_SCENARIOS = [
    {"id": "normal", "label": "Normal", "description": "Default populated state."},
    {"id": "empty", "label": "Empty", "description": "Zero-data / empty state."},
]
DEFAULT_VIEWPORTS = [
    {"id": "1280x800", "label": "1280×800", "width": 1280, "height": 800},
    {"id": "1440x900", "label": "1440×900", "width": 1440, "height": 900},
    {"id": "1920x1080", "label": "1920×1080", "width": 1920, "height": 1080},
    {"id": "1024x768", "label": "1024×768", "width": 1024, "height": 768},
    {"id": "768x1024", "label": "768×1024", "width": 768, "height": 1024},
    {"id": "390x844", "label": "390×844", "width": 390, "height": 844},
]
DEFAULT_SCREENSHOT_VIEWPORTS = ("1440x900", "1280x800", "390x844")

FORBIDDEN_KEYS = frozenset(("__proto__", "constructor", "prototype"))
MAX_NOTES = 2000
SCREENSHOT_API_MAX_BODY = 1024 * 1024
SCREENSHOT_API_CONTROL_CAP = 64
SCREENSHOT_API_MAX_DIM = 3840
SCREENSHOT_API_MIN_DIM = 240
SCREENSHOT_API_TIMEOUT = 20.0
SAFE_SEGMENT_RE = re.compile(r"[^A-Za-z0-9._-]+")

# Async in-page restoration for ``POST /api/screenshot``: replay state, then
# Simulator controls in order, then scroll, then let fonts/transitions settle.
_API_RESTORE_JS = r"""
(async (cfg) => {
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const waitFrames = () => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
  const demo = window.ProtobenchDemo || {};
  try {
    const st = cfg.state;
    if (st && typeof st === 'object' && !Array.isArray(st)) {
      if (typeof demo.restore === 'function') await demo.restore(st);
      else if (typeof demo.go === 'function') await demo.go(st.page, st.section);
    }
    if (Array.isArray(cfg.controlHistory)) {
      for (const item of cfg.controlHistory) {
        if (!item || typeof item !== 'object') continue;
        try { if (typeof demo.runControl === 'function') await demo.runControl(item.id, item.value); } catch (e) {}
      }
    }
    if (cfg.scroll) window.scrollTo(cfg.scroll.x || 0, cfg.scroll.y || 0);
    await waitFrames();
    if (cfg.scroll) window.scrollTo(cfg.scroll.x || 0, cfg.scroll.y || 0);
    try { if (document.fonts && document.fonts.ready) await document.fonts.ready; } catch (e) {}
    await sleep(150);
    await waitFrames();
    return true;
  } catch (e) {
    return String((e && e.message) || e);
  }
})(%s)
"""


# ---------------------------------------------------------------------------
# Small utilities
# ---------------------------------------------------------------------------


def _scripts_dir() -> Path:
    return Path(__file__).resolve().parent


def _shell_assets_dir() -> Path:
    return _scripts_dir().parent / "assets" / "shell"


def _utc_now_ms() -> str:
    """ISO-8601 UTC timestamp with milliseconds, e.g. 2026-12-25T20:30:00.123Z."""
    return (
        _dt.datetime.now(_dt.timezone.utc)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )


def _slugify(value: str, fallback: str = "protobench") -> str:
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", (value or "").strip().lower())
    slug = re.sub(r"-{2,}", "-", slug).strip("-")
    return slug or fallback


def _atomic_write_text(path: Path, text: str, encoding: str = "utf-8") -> None:
    """Write text atomically via a sibling temp file + os.replace."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix="." + path.name + ".", suffix=".tmp", dir=str(path.parent)
    )
    try:
        with os.fdopen(fd, "w", encoding=encoding, newline="\n") as fh:
            fh.write(text)
            fh.flush()
            try:
                os.fsync(fh.fileno())
            except OSError:
                pass
        # Windows: a concurrent reader (antivirus, browser) can briefly hold the
        # destination open, making os.replace raise PermissionError. Retry a
        # few times with a short backoff before giving up.
        last_exc: Optional[BaseException] = None
        for attempt in range(6):
            try:
                os.replace(tmp_name, path)
                last_exc = None
                break
            except PermissionError as exc:
                last_exc = exc
                time.sleep(0.02 * (attempt + 1))
        if last_exc is not None:
            raise last_exc
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _atomic_write_json(path: Path, data: Any, indent: int = 2) -> None:
    text = json.dumps(data, ensure_ascii=False, indent=indent) + "\n"
    _atomic_write_text(path, text)


def _read_text_normalized(path: Path) -> str:
    """Read UTF-8 text, strip a UTF-8 BOM and normalize CRLF -> LF.

    Mirrors ``snapshots.js`` exactly:
        new TextDecoder('utf-8', { fatal: true, ignoreBOM: true }).decode(buf).replaceAll('\\r\\n', '\\n')

    Note ``ignoreBOM: true`` means a leading U+FEFF is KEPT by the decoder, so
    this function does NOT strip a BOM (doing so would diverge from the shell's
    snapshot verification).
    """
    return path.read_bytes().decode("utf-8").replace("\r\n", "\n")


def _is_nonempty_dir(path: Path) -> bool:
    try:
        return path.is_dir() and any(path.iterdir())
    except OSError:
        return False


def _format_bytes(num: int) -> str:
    if num < 1024:
        return f"{num} B"
    if num < 1024 * 1024:
        return f"{num / 1024:.1f} KB"
    return f"{num / (1024 * 1024):.2f} MB"


def _run_quiet(cmd: Sequence[str], timeout: float = 10.0) -> Tuple[int, str]:
    try:
        proc = subprocess.run(
            list(cmd),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=timeout,
        )
        return proc.returncode, (proc.stdout or b"").decode("utf-8", errors="replace")
    except Exception as exc:  # pragma: no cover - platform dependent
        return 1, str(exc)


# ---------------------------------------------------------------------------
# Config (protobench.config.js) handling
# ---------------------------------------------------------------------------


class ConfigParseError(Exception):
    pass


def _strip_js_comments(src: str) -> str:
    """Remove // and /* */ comments while respecting string/template literals."""
    out: List[str] = []
    i = 0
    n = len(src)
    state = "code"
    while i < n:
        ch = src[i]
        nxt = src[i + 1] if i + 1 < n else ""
        if state == "code":
            if ch == "/" and nxt == "/":
                state = "line_comment"
                i += 2
                continue
            if ch == "/" and nxt == "*":
                state = "block_comment"
                i += 2
                continue
            if ch in ('"', "'"):
                state = "single" if ch == "'" else "double"
                out.append(ch)
                i += 1
                continue
            if ch == "`":
                state = "template"
                out.append(ch)
                i += 1
                continue
            out.append(ch)
            i += 1
        elif state == "line_comment":
            if ch == "\n":
                state = "code"
                out.append(ch)
            i += 1
        elif state == "block_comment":
            if ch == "*" and nxt == "/":
                state = "code"
                i += 2
                continue
            if ch == "\n":
                out.append(ch)
            i += 1
        elif state in ("single", "double"):
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                out.append(src[i + 1])
                i += 2
                continue
            if (state == "single" and ch == "'") or (state == "double" and ch == '"'):
                state = "code"
            i += 1
        else:  # template
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                out.append(src[i + 1])
                i += 2
                continue
            if ch == "`":
                state = "code"
            i += 1
    return "".join(out)


def _extract_balanced_object(src: str, start: int) -> str:
    """Return the balanced ``{...}`` literal starting at index ``start``."""
    if start >= len(src) or src[start] != "{":
        raise ConfigParseError("config assignment does not start with '{'")
    depth = 0
    i = start
    n = len(src)
    state = "code"
    while i < n:
        ch = src[i]
        nxt = src[i + 1] if i + 1 < n else ""
        if state == "code":
            if ch == '"':
                state = "double"
            elif ch == "'":
                state = "single"
            elif ch == "`":
                state = "template"
            elif ch == "/" and nxt == "/":
                state = "line_comment"
                i += 1
            elif ch == "/" and nxt == "*":
                state = "block_comment"
                i += 1
            elif ch in "{[":
                depth += 1
            elif ch in "}]":
                depth -= 1
                if depth == 0 and ch == "}":
                    return src[start : i + 1]
            i += 1
        elif state == "line_comment":
            if ch == "\n":
                state = "code"
            i += 1
        elif state == "block_comment":
            if ch == "*" and nxt == "/":
                state = "code"
                i += 1
            i += 1
        else:
            if ch == "\\" and i + 1 < n:
                i += 2
                continue
            if (state == "double" and ch == '"') or (
                state == "single" and ch == "'"
            ) or (state == "template" and ch == "`"):
                state = "code"
            i += 1
    raise ConfigParseError("unbalanced object literal in config")


_ASSIGN_RE = re.compile(r"(?:window\s*\.\s*)?ProtobenchConfig\s*=\s*(?=\{(?!\s*$))")


def parse_config_text(src: str) -> Dict[str, Any]:
    """Parse ``protobench.config.js`` source text into a dict.

    Expects a pure JSON object literal assigned to ``window.ProtobenchConfig``
    (leading ``//`` or ``/* */`` comments are tolerated). Raises
    ``ConfigParseError`` when the value is not a pure JSON literal.
    """
    cleaned = _strip_js_comments(src)
    m = _ASSIGN_RE.search(cleaned)
    if not m:
        raise ConfigParseError(
            "could not find 'window.ProtobenchConfig = { ... }' assignment"
        )
    start = cleaned.find("{", m.start())
    if start < 0:
        raise ConfigParseError("missing object literal after ProtobenchConfig assignment")
    literal = _extract_balanced_object(cleaned, start)
    try:
        data = json.loads(literal)
    except json.JSONDecodeError as exc:
        raise ConfigParseError(
            f"config object is not pure JSON: {exc.msg} (line {exc.lineno} col {exc.colno})"
        ) from exc
    if not isinstance(data, dict):
        raise ConfigParseError("config root must be a JSON object")
    return data


def config_path(workbench_dir: Path) -> Path:
    return workbench_dir / "protobench.config.js"


def load_config(workbench_dir: Path) -> Dict[str, Any]:
    """Load ``protobench.config.js`` from ``workbench_dir`` into a dict."""
    return parse_config_text(config_path(workbench_dir).read_text(encoding="utf-8-sig"))


_DEFAULT_CONFIG_HEADER = (
    "// protobench.config.js - the only project config file for this workbench.\n"
    "// It is a pure-JSON object assigned to window.ProtobenchConfig so both the\n"
    "// shell (file:// or served) and the Python CLI can read it.\n"
    "// Run `protobench digest <dir> --write` to refresh versions[].digest.\n"
)


def _split_config_document(existing_text: str) -> Optional[Tuple[str, str]]:
    """Split existing config source into ``(leading_text, trailing_text)``.

    ``leading_text`` is everything before the start of the
    ``window.ProtobenchConfig = {`` assignment (comments, blank lines,
    project notes). ``trailing_text`` is everything after the matching
    closing ``};`` (e.g. ``window.ProtobenchLocales = { ... };``). Returns
    ``None`` when the assignment cannot be located.
    """
    m = _ASSIGN_RE.search(existing_text)
    if not m:
        return None
    start = existing_text.find("{", m.start())
    if start < 0:
        return None
    try:
        _extract_balanced_object(existing_text, start)
    except ConfigParseError:
        return None
    # Find the balanced end index by re-walking with the same tolerance rules.
    depth = 0
    i = start
    n = len(existing_text)
    state = "code"
    while i < n:
        ch = existing_text[i]
        nxt = existing_text[i + 1] if i + 1 < n else ""
        if state == "code":
            if ch == '"':
                state = "double"
            elif ch == "'":
                state = "single"
            elif ch == "`":
                state = "template"
            elif ch == "/" and nxt == "/":
                state = "line_comment"
                i += 1
            elif ch == "/" and nxt == "*":
                state = "block_comment"
                i += 1
            elif ch in "{[":
                depth += 1
            elif ch in "}]":
                depth -= 1
                if depth == 0 and ch == "}":
                    end = i + 1
                    if end < n and existing_text[end] == ";":
                        end += 1
                    return existing_text[: m.start()], existing_text[end:]
            i += 1
        elif state == "line_comment":
            if ch == "\n":
                state = "code"
            i += 1
        elif state == "block_comment":
            if ch == "*" and nxt == "/":
                state = "code"
                i += 1
            i += 1
        else:
            if ch == "\\" and i + 1 < n:
                i += 2
                continue
            if (state == "double" and ch == '"') or (
                state == "single" and ch == "'"
            ) or (state == "template" and ch == "`"):
                state = "code"
            i += 1
    return None


def ser_config(cfg: Dict[str, Any], existing_text: Optional[str] = None) -> str:
    """Serialize a config dict into ``protobench.config.js`` source text.

    When ``existing_text`` is provided (``digest --write``), the leading
    comments before ``window.ProtobenchConfig =`` and any trailing code after
    the closing ``};`` (such as ``window.ProtobenchLocales`` assignments or
    Phase 0 token-audit notes) are preserved verbatim.
    """
    body = json.dumps(cfg, ensure_ascii=False, indent=2)
    assignment = "window.ProtobenchConfig = " + body + ";\n"
    header = _DEFAULT_CONFIG_HEADER
    if existing_text:
        parts = _split_config_document(existing_text)
        if parts is not None:
            leading, trailing = parts
            # The stock header may appear anywhere in the preserved prefix
            # (init writes it directly before the assignment, but a user can
            # prepend their own notes above it). Lift it out so it always sits
            # exactly once at the very top and is never duplicated.
            if _DEFAULT_CONFIG_HEADER in leading:
                leading = leading.replace(_DEFAULT_CONFIG_HEADER, "", 1)
            return header + leading + assignment + trailing
    if existing_text is not None:
        return existing_text
    return header + assignment


def _project_id(cfg: Dict[str, Any], workbench_dir: Path) -> str:
    for key in ("id", "projectId"):
        val = cfg.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    return _slugify(workbench_dir.name)


def _version_entries(cfg: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Normalize ``versions[]`` entries (strings or objects) for the CLI.

    Preserves ``name``, ``label``, ``labels``, ``entry`` and ``file``. When
    ``label`` is missing but ``name`` is present, ``label`` becomes
    ``"<id> — <name>"`` (the same convention used by the starter config).
    ``file`` and ``entry`` are harmonized so both the shell (which reads
    ``entry`` inside ``versions/<id>/``) and the CLI (which reads ``file``
    relative to the workbench root) resolve the same document.
    """
    out: List[Dict[str, Any]] = []
    for v in cfg.get("versions") or []:
        if isinstance(v, str):
            out.append(
                {
                    "id": v,
                    "label": v,
                    "entry": "index.html",
                    "file": f"versions/{v}/index.html",
                    "files": ["index.html"],
                    "digest": None,
                }
            )
        elif isinstance(v, dict):
            item = dict(v)
            vid = str(item.get("id") or "")
            item["id"] = vid
            name = item.get("name")
            if not isinstance(item.get("label"), str) or not item.get("label"):
                if isinstance(name, str) and name.strip():
                    item["label"] = f"{vid} — {name.strip()}"
                else:
                    item["label"] = vid
            file_val = item.get("file")
            entry_val = item.get("entry")
            if isinstance(file_val, str) and file_val.strip():
                rel_file = file_val.replace("\\", "/").lstrip("/")
                item["file"] = rel_file
                if not (isinstance(entry_val, str) and entry_val.strip()):
                    prefix = f"versions/{vid}/"
                    item["entry"] = rel_file[len(prefix):] if rel_file.startswith(prefix) else rel_file
            elif isinstance(entry_val, str) and entry_val.strip():
                rel_entry = entry_val.replace("\\", "/").lstrip("/")
                if rel_entry.startswith("versions/"):
                    item["file"] = rel_entry
                    item["entry"] = rel_entry[len(f"versions/{vid}/"):] if rel_entry.startswith(f"versions/{vid}/") else rel_entry
                else:
                    item["file"] = f"versions/{vid}/{rel_entry}"
                    item["entry"] = rel_entry
            else:
                item["entry"] = "index.html"
                item["file"] = f"versions/{vid}/index.html"
            item.setdefault("files", ["index.html"])
            item.setdefault("digest", None)
            out.append(item)
    return out


def version_entry_file(version: Dict[str, Any]) -> str:
    """Entry HTML path relative to the workbench dir, e.g. versions/v2/index.html.

    Checks ``file`` first, then ``entry`` (resolved as ``versions/<id>/<entry>``
    unless it already starts with ``versions/``), then defaults to
    ``versions/<id>/index.html``.
    """
    vid = str(version.get("id") or "")
    f = version.get("file")
    if isinstance(f, str) and f.strip():
        return f.replace("\\", "/").lstrip("/")
    e = version.get("entry")
    if isinstance(e, str) and e.strip():
        rel = e.replace("\\", "/").lstrip("/")
        if rel.startswith("versions/"):
            return rel
        return f"versions/{vid}/{rel}"
    return f"versions/{vid}/index.html"


def _scenario_entries(cfg: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Normalize ``scenarios`` (object map or array) into a list of dicts."""
    raw = cfg.get("scenarios")
    out: List[Dict[str, Any]] = []
    if isinstance(raw, dict):
        for key, val in raw.items():
            if isinstance(val, dict):
                out.append(
                    {
                        "id": str(key),
                        "label": str(val.get("label") or key),
                        "description": str(val.get("description") or ""),
                    }
                )
            else:
                out.append({"id": str(key), "label": str(val or key), "description": ""})
        return out
    for s in raw or []:
        if isinstance(s, str):
            out.append({"id": s, "label": s, "description": ""})
        elif isinstance(s, dict):
            sid = str(s.get("id") or "")
            out.append(
                {
                    "id": sid,
                    "label": str(s.get("label") or sid),
                    "description": str(s.get("description") or ""),
                }
            )
    return out


def _version_scenarios(cfg: Dict[str, Any], version: Dict[str, Any]) -> List[str]:
    """Scenario ids a version supports (its own map, else the global list)."""
    raw = version.get("scenarios")
    if raw is None:
        return [s["id"] for s in _scenario_entries(cfg)]
    if isinstance(raw, dict):
        return [str(k) for k in raw.keys()]
    if isinstance(raw, list):
        return [str(k) for k in raw]
    return []


def _catalog_items(cfg: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Normalize ``catalog`` (flat array of {page, section?, label}) into page dicts.

    Accepts both the shell's flat array shape and the legacy
    ``{"pages": [{"id": ..., "sections": [...]}]}`` shape.
    """
    raw = cfg.get("catalog")
    pages: List[Dict[str, Any]] = []
    by_id: Dict[str, Dict[str, Any]] = {}

    def ensure(pid: str, label: str = "") -> Dict[str, Any]:
        if pid not in by_id:
            item = {"id": pid, "label": label or pid, "sections": []}
            by_id[pid] = item
            pages.append(item)
        return by_id[pid]

    if isinstance(raw, list):
        for item in raw:
            if isinstance(item, str):
                ensure(item)
                continue
            if not isinstance(item, dict):
                continue
            pid = str(item.get("page") or item.get("id") or "")
            if not pid:
                continue
            sec = item.get("section")
            page = ensure(pid)
            if sec:
                sid = str(sec)
                if all(s["id"] != sid for s in page["sections"]):
                    page["sections"].append({"id": sid, "label": str(item.get("label") or sid)})
            elif item.get("label") and page["label"] == pid:
                page["label"] = str(item["label"])
        return pages

    if isinstance(raw, dict):
        inner = raw.get("pages") if isinstance(raw.get("pages"), list) else []
        for p in inner:
            if isinstance(p, str):
                ensure(p)
                continue
            if not isinstance(p, dict):
                continue
            pid = str(p.get("id") or p.get("page") or "")
            if not pid:
                continue
            page = ensure(pid, str(p.get("label") or pid))
            for s in p.get("sections") or []:
                if isinstance(s, str):
                    page["sections"].append({"id": s, "label": s})
                elif isinstance(s, dict):
                    sid = str(s.get("id") or s.get("section") or "")
                    if sid:
                        page["sections"].append({"id": sid, "label": str(s.get("label") or sid)})
        return pages

    legacy = cfg.get("pages")
    if isinstance(legacy, list):
        for p in legacy:
            ensure(str(p) if isinstance(p, str) else str((p or {}).get("id") or ""))
    return pages


def _catalog_pages(cfg: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Backwards-compatible alias for :func:`_catalog_items`."""
    return _catalog_items(cfg)


def _catalog_summary(cfg: Dict[str, Any]) -> Dict[str, Any]:
    catalog = cfg.get("catalog")
    return catalog if isinstance(catalog, dict) else {}


def _default_version_id(cfg: Dict[str, Any]) -> Optional[str]:
    entries = _version_entries(cfg)
    if not entries:
        return None
    for key in ("defaultVersion", "version"):
        dv = cfg.get(key)
        if isinstance(dv, str) and any(e["id"] == dv for e in entries):
            return dv
        if isinstance(dv, dict) and dv.get("id") in [e["id"] for e in entries]:
            return str(dv["id"])
    return str(entries[-1]["id"])


def _default_scenario_id(cfg: Dict[str, Any]) -> Optional[str]:
    scs = _scenario_entries(cfg)
    ids = [s["id"] for s in scs]
    for key in ("defaultScenario", "scenario"):
        ds = cfg.get(key)
        if isinstance(ds, str) and ds in ids:
            return ds
    return ids[0] if ids else None


def _resolve_viewports(cfg: Dict[str, Any], spec: str) -> List[Dict[str, Any]]:
    """Resolve a --viewports spec into concrete viewport dicts.

    Accepts ``WxH`` tokens, preset ids from config (or the built-in defaults),
    and ``all`` (all fixed-size presets from config, falling back to defaults).
    """
    presets: List[Dict[str, Any]] = []
    for v in cfg.get("viewports") or []:
        if isinstance(v, str) and re.fullmatch(r"\d+x\d+", v.strip()):
            w, h = (int(x) for x in v.strip().split("x"))
            presets.append({"id": v.strip(), "width": w, "height": h})
        elif isinstance(v, dict):
            try:
                w = int(v.get("width") or 0)
                h = int(v.get("height") or 0)
            except (TypeError, ValueError):
                continue
            if w > 0 and h > 0:
                presets.append({"id": str(v.get("id") or f"{w}x{h}"), "width": w, "height": h})
    if not presets:
        presets = [dict(v) for v in DEFAULT_VIEWPORTS]
    by_id = {p["id"]: p for p in presets}
    by_size = {f"{p['width']}x{p['height']}": p for p in presets}

    tokens = [t.strip() for t in re.split(r"[,;\s]+", spec or "") if t.strip()]
    if not tokens:
        tokens = list(DEFAULT_SCREENSHOT_VIEWPORTS)
    result: List[Dict[str, Any]] = []
    seen = set()
    for token in tokens:
        low = token.lower()
        items: List[Dict[str, Any]]
        if low == "all":
            items = list(presets)
        elif low in by_id:
            items = [by_id[low]]
        elif re.fullmatch(r"\d+x\d+", low):
            w, h = (int(x) for x in low.split("x"))
            if w <= 0 or h <= 0:
                raise SystemExit(f"error: viewport '{token}' has invalid dimensions")
            items = [by_size.get(low, {"id": low, "width": w, "height": h})]
        else:
            raise SystemExit(
                f"error: unknown viewport '{token}'. Use WxH (e.g. 1440x900), a preset id from "
                f"protobench.config.js ({', '.join(sorted(by_id))}), or 'all'."
            )
        for item in items:
            key = (int(item["width"]), int(item["height"]))
            if key in seen:
                continue
            seen.add(key)
            result.append({"id": str(item.get("id")), "width": key[0], "height": key[1]})
    if not result:
        raise SystemExit("error: no viewports resolved")
    return result


def _page_targets(cfg: Dict[str, Any], spec: str) -> List[Dict[str, Optional[str]]]:
    """Resolve a --pages spec into ``{page, section}`` targets."""
    pages = _catalog_pages(cfg)
    all_targets: List[Dict[str, Optional[str]]] = []
    for p in pages:
        pid = p.get("id") or None
        sections = p.get("sections") or []
        if not pid:
            continue
        if sections:
            for sec in sections:
                sid = sec.get("id") or None
                all_targets.append({"page": str(pid), "section": str(sid) if sid else None})
        else:
            all_targets.append({"page": str(pid), "section": None})
    if not all_targets:
        all_targets = [{"page": None, "section": None}]

    spec_clean = (spec or "all").strip()
    if spec_clean.lower() == "all":
        return all_targets
    if spec_clean.lower() in ("none", "-"):
        return [{"page": None, "section": None}]

    out: List[Dict[str, Optional[str]]] = []
    seen = set()

    def add(page: Optional[str], section: Optional[str]) -> None:
        key = (page, section)
        if key in seen:
            return
        seen.add(key)
        out.append({"page": page, "section": section})

    page_ids = {p["id"]: p for p in pages if p.get("id")}
    for token in [t.strip() for t in spec_clean.split(",") if t.strip()]:
        if "/" in token:
            page, section = token.split("/", 1)
            add(page or None, section or None)
        elif token in page_ids:
            p = page_ids[token]
            sections = p.get("sections") or []
            if sections:
                for sec in sections:
                    add(str(p["id"]), str(sec.get("id")) if sec.get("id") else None)
            else:
                add(str(p["id"]), None)
        else:
            add(token or None, None)
    return out or [{"page": None, "section": None}]


# ---------------------------------------------------------------------------
# feedback.json (schemaVersion 2)
# ---------------------------------------------------------------------------


def feedback_path(workbench_dir: Path) -> Path:
    return workbench_dir / FEEDBACK_FILE_NAME


def empty_feedback(project_id: str) -> Dict[str, Any]:
    return {
        "schemaVersion": SCHEMA_VERSION,
        "projectId": project_id,
        "updatedAt": _utc_now_ms(),
        "notes": [],
    }


def _clean_str(value: Any) -> str:
    return str(value) if isinstance(value, (str, int, float)) else ""


# Bounds for plain-JSON sanitizing (mirrors workbench.js sanitizeValue and
# serve.py clean_value: custom interactive state keys stay bounded).
MAX_STATE_TEXT = 4000
MAX_STATE_KEYS = 64
MAX_STATE_ARRAY = 64
MAX_STATE_DEPTH = 6


def _clean_plain(value: Any, depth: int = 0) -> Any:
    """Return bounded plain JSON data (bool/int/float/str/None/list/dict).

    Keys named ``__proto__`` / ``constructor`` / ``prototype`` are dropped, as
    are non-finite floats and values nested deeper than ``MAX_STATE_DEPTH``.
    Returns ``None`` for rejected values (callers omit the key).
    """
    if value is None or isinstance(value, (bool, int)):
        return value
    if isinstance(value, float):
        if value != value or value in (float("inf"), float("-inf")):
            return None
        return int(value) if value.is_integer() else value
    if isinstance(value, str):
        return value[:MAX_STATE_TEXT]
    if depth >= MAX_STATE_DEPTH:
        return None
    if isinstance(value, list):
        out_list: List[Any] = []
        for item in value[:MAX_STATE_ARRAY]:
            cleaned = _clean_plain(item, depth + 1)
            if cleaned is not None:
                out_list.append(cleaned)
        return out_list
    if isinstance(value, dict):
        out_dict: Dict[str, Any] = {}
        count = 0
        for key, item in value.items():
            if count >= MAX_STATE_KEYS:
                break
            if not isinstance(key, str) or key in FORBIDDEN_KEYS:
                continue
            cleaned = _clean_plain(item, depth + 1)
            if cleaned is not None:
                out_dict[key] = cleaned
                count += 1
        return out_dict
    return None


def _normalize_message(raw: Any, ordinal: int, fallback_created: str) -> Optional[Dict[str, Any]]:
    """Normalize one chat-style round message. Returns None when unusable."""
    if not isinstance(raw, dict):
        return None
    raw_id = raw.get("id")
    if not isinstance(raw_id, str) or not ID_RE.match(raw_id):
        raw_id = f"msg-{ordinal}"
    text = _clean_str(raw.get("text")).strip()[:MAX_NOTE_TEXT]
    if not text:
        return None
    author = raw.get("author") if raw.get("author") in AUTHORS else "user"
    version_raw = raw.get("version")
    version = version_raw.strip()[:80] if isinstance(version_raw, str) and version_raw.strip() else None
    created = _clean_str(raw.get("createdAt"))[:80] or fallback_created
    updated = _clean_str(raw.get("updatedAt"))[:80] or created
    out: Dict[str, Any] = {
        "id": str(raw_id),
        "author": author,
        "version": version,
        "text": text,
        "createdAt": created,
        "updatedAt": updated,
    }
    status_change = raw.get("statusChange")
    if status_change in STATUSES:
        out["statusChange"] = status_change
    return out


def _normalize_messages(raw: Any, fallback_created: str = "") -> List[Dict[str, Any]]:
    """Normalize a note's ``messages`` list (bounded to MAX_MESSAGES, unique ids)."""
    if not isinstance(raw, list):
        return []
    base = _clean_str(fallback_created)[:80] or _utc_now_ms()
    out: List[Dict[str, Any]] = []
    seen = set()
    for index, item in enumerate(raw[:MAX_MESSAGES]):
        msg = _normalize_message(item, index + 1, base)
        if msg is None:
            continue
        if msg["id"] in seen:
            msg["id"] = f"msg-{index + 1}-{msg['id']}"[:200]
        while msg["id"] in seen:
            msg["id"] += "x"
        seen.add(msg["id"])
        out.append(msg)
    return out


def _next_message_id(note: Dict[str, Any]) -> str:
    """Next free ``msg-N`` id for a note's message list."""
    existing = {
        str(m.get("id"))
        for m in (note.get("messages") or [])
        if isinstance(m, dict) and m.get("id")
    }
    n = len(existing) + 1
    while f"msg-{n}" in existing:
        n += 1
    return f"msg-{n}"


def _append_message(note: Dict[str, Any], author: str, version: Optional[str], text: str, now: str, status_change: Optional[str] = None) -> Dict[str, Any]:
    """Append a new independent round message (never overwrites earlier rounds)."""
    note["messages"] = _normalize_messages(note.get("messages"), note.get("createdAt") or now)
    msg: Dict[str, Any] = {
        "id": _next_message_id(note),
        "author": author if author in AUTHORS else "user",
        "version": version if isinstance(version, str) and version else None,
        "text": text.strip()[:MAX_NOTE_TEXT],
        "createdAt": now,
        "updatedAt": now,
    }
    if status_change in STATUSES:
        msg["statusChange"] = status_change
    note["messages"].append(msg)
    note["text"] = note["messages"][0]["text"]
    return msg


def _normalize_note(entry: Any, ordinal: int) -> Optional[Dict[str, Any]]:
    """Normalize one note. Accepts the shell v2 shape and legacy aliases.

    Shell v2 shape (contract.md):
      id, status, createdAt, updatedAt, version, scenario, viewport, scene,
      state, anchor { noteId, noteLabel, tag, role, textSnippet, path, x, y,
      scroll, rect, viewport, styles, stateAnchors }, text, resolution,
      author, messages [{ id, author, version, text, createdAt, updatedAt,
      statusChange? }]

    Legacy aliases accepted: comment->text, target.pbId->anchor.noteId,
    visual->anchor (rect/styles/stateAnchors/viewport/scroll), page/section.
    Notes without ``messages`` (schemaVersion 2 written before v1.2.0) are
    auto-migrated: ``msg-1`` from the original note text/author/version and,
    when a resolution summary exists, ``msg-2`` from the resolution record.
    """
    if not isinstance(entry, dict):
        return None
    raw_id = entry.get("id")
    if not isinstance(raw_id, str) or not ID_RE.match(raw_id):
        raw_id = f"note-{ordinal:04d}"
    created = _clean_str(entry.get("createdAt"))[:80] or _utc_now_ms()
    updated = _clean_str(entry.get("updatedAt"))[:80] or created

    # ---- anchor: shell shape + legacy target/visual shape ----
    anchor_raw = entry.get("anchor") if isinstance(entry.get("anchor"), dict) else {}
    anchor: Dict[str, Any] = dict(anchor_raw)
    target = entry.get("target") if isinstance(entry.get("target"), dict) else None
    visual = entry.get("visual") if isinstance(entry.get("visual"), dict) else None
    if target is not None:
        if not anchor.get("noteId"):
            anchor["noteId"] = target.get("pbId") or target.get("noteId")
        if not anchor.get("noteLabel"):
            anchor["noteLabel"] = target.get("label") or target.get("noteLabel")
        if not anchor.get("tag"):
            anchor["tag"] = target.get("tag")
        if not anchor.get("role"):
            anchor["role"] = target.get("role")
        if not anchor.get("textSnippet"):
            anchor["textSnippet"] = target.get("text") or target.get("textSnippet")
        if target.get("selector") and not anchor.get("selector"):
            anchor["selector"] = target.get("selector")
    if visual is not None:
        for key in ("rect", "styles", "stateAnchors", "viewport", "scroll"):
            if key in visual and key not in anchor:
                anchor[key] = visual[key]

    viewport = entry.get("viewport")
    if not isinstance(viewport, dict):
        viewport = anchor.get("viewport") if isinstance(anchor.get("viewport"), dict) else {}
    state = entry.get("state") if isinstance(entry.get("state"), dict) else {}
    if not state:
        page_val = entry.get("page")
        section_val = entry.get("section")
        if page_val is not None or section_val is not None:
            state = {"page": _clean_str(page_val), "section": _clean_str(section_val)}

    text = entry.get("text")
    if text is None:
        text = entry.get("comment")
    text = _clean_str(text)[:MAX_NOTE_TEXT]
    resolution = entry.get("resolution") if isinstance(entry.get("resolution"), dict) else None
    if resolution is not None:
        resolved_state: Optional[Dict[str, Any]] = None
        raw_state = resolution.get("resolvedState")
        if isinstance(raw_state, dict):
            # Keep every valid plain-JSON key (page/section plus custom
            # interactive state such as drawerOpen / selectedId / filter /
            # loggedIn) so resolve jumps can restore the exact UI state.
            cleaned_state = _clean_plain(raw_state)
            if isinstance(cleaned_state, dict) and cleaned_state:
                resolved_state = cleaned_state
        res_out = {
            "summary": _clean_str(resolution.get("summary")),
            "resolvedInVersion": resolution.get("resolvedInVersion")
            if isinstance(resolution.get("resolvedInVersion"), str)
            else None,
            "resolvedAt": _clean_str(resolution.get("resolvedAt")) or _utc_now_ms(),
            "by": resolution.get("by") if resolution.get("by") in ("agent", "user") else "user",
        }
        if resolved_state is not None:
            res_out["resolvedState"] = resolved_state
        resolution = res_out

    status = entry.get("status")
    if status not in STATUSES:
        status = "open"

    # ---- multi-round chat messages (v1.2.0) ----
    raw_author = entry.get("author")
    text_value = text[:MAX_NOTE_TEXT]
    version_value = _clean_str(entry.get("version"))
    messages = _normalize_messages(entry.get("messages"), created)
    if not messages:
        # Backward-compatible auto-migration of legacy schemaVersion 2 notes.
        author = raw_author if raw_author in AUTHORS else "user"
        first: Dict[str, Any] = {
            "id": "msg-1",
            "author": author,
            "version": version_value or None,
            "text": text_value,
            "createdAt": created,
            "updatedAt": created,
        }
        messages.append(first)
        if resolution is not None and _clean_str(resolution.get("summary")).strip():
            res_at = _clean_str(resolution.get("resolvedAt")) or updated
            second: Dict[str, Any] = {
                "id": "msg-2",
                "author": resolution.get("by") if resolution.get("by") in AUTHORS else "agent",
                "version": (
                    resolution.get("resolvedInVersion")
                    if isinstance(resolution.get("resolvedInVersion"), str)
                    and resolution.get("resolvedInVersion")
                    else None
                )
                or version_value
                or None,
                "text": _clean_str(resolution.get("summary")).strip()[:MAX_NOTE_TEXT],
                "createdAt": res_at,
                "updatedAt": res_at,
            }
            if status in ("resolved", "deferred"):
                second["statusChange"] = status
            messages.append(second)
    # note.author defaults from messages[0].author (else "user").
    author_out = (
        raw_author
        if raw_author in AUTHORS
        else (messages[0]["author"] if messages else "user")
    )
    # note.text stays synced with messages[0].text for legacy readers/tooltips.
    text_out = messages[0]["text"] if messages else text_value

    return {
        "id": str(raw_id),
        "status": status,
        "createdAt": created,
        "updatedAt": updated,
        "version": version_value,
        "scenario": _clean_str(entry.get("scenario")),
        "viewport": viewport if isinstance(viewport, dict) else {},
        "scene": _clean_str(entry.get("scene")),
        "state": state if isinstance(state, dict) else {},
        "anchor": anchor if isinstance(anchor, dict) else {},
        "text": text_out,
        "author": author_out,
        "messages": messages,
        "resolution": resolution,
    }


def normalize_feedback(raw: Any, project_id: Optional[str] = None) -> Dict[str, Any]:
    """Normalize a parsed feedback document (object or legacy array) to v2."""
    data = raw
    if isinstance(data, list):
        data = {"notes": data}
    if not isinstance(data, dict):
        data = {}
    notes_in = data.get("notes")
    if not isinstance(notes_in, list):
        notes_in = []
    notes: List[Dict[str, Any]] = []
    seen = set()
    for index, entry in enumerate(notes_in[:MAX_NOTES]):
        note = _normalize_note(entry, index + 1)
        if note is None:
            continue
        if note["id"] in seen:
            note["id"] = f"note-{index + 1}-{note['id']}"[:200]
        while note["id"] in seen:
            note["id"] += "x"
        seen.add(note["id"])
        notes.append(note)
    pid = data.get("projectId") if isinstance(data.get("projectId"), str) and data.get("projectId") else project_id
    if not isinstance(pid, str) or not pid:
        pid = "protobench"
    updated_at = data.get("updatedAt") if isinstance(data.get("updatedAt"), str) and data.get("updatedAt") else _utc_now_ms()
    return {
        "schemaVersion": SCHEMA_VERSION,
        "projectId": pid,
        "updatedAt": updated_at,
        "notes": notes,
    }


def load_feedback(
    workbench_dir: Path, project_id: Optional[str] = None, *, strict: bool = False
) -> Dict[str, Any]:
    """Read feedback.json (or return an empty v2 structure).

    With ``strict=True`` an existing but unreadable/corrupt ``feedback.json``
    raises ``ValueError``/``OSError`` instead of silently returning empty
    data, so the HTTP API can surface a 500 error rather than an empty list.
    """
    path = feedback_path(workbench_dir)
    if path.is_file():
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            return normalize_feedback(raw, project_id=project_id)
        except (OSError, ValueError, UnicodeDecodeError) as exc:
            if strict:
                raise ValueError(f"feedback.json is unreadable or corrupt: {exc}") from exc
            pass
    return empty_feedback(project_id or "protobench")


def save_feedback(workbench_dir: Path, data: Dict[str, Any]) -> Dict[str, Any]:
    normalized = normalize_feedback(data)
    normalized["updatedAt"] = _utc_now_ms()
    _atomic_write_json(feedback_path(workbench_dir), normalized, indent=2)
    return normalized


def _filter_notes(
    data: Dict[str, Any], status: str = "all", version: Optional[str] = None
) -> List[Dict[str, Any]]:
    notes = list(data.get("notes") or [])
    status = (status or "all").lower()
    if status != "all":
        notes = [n for n in notes if (n.get("status") or "open") == status]
    if version and str(version).lower() != "all":
        notes = [n for n in notes if str(n.get("version") or "") == str(version)]
    return notes


# ---------------------------------------------------------------------------
# HTTP server: same API contract as assets/shell/serve.py
# ---------------------------------------------------------------------------

_MIME_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".htm": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".md": "text/markdown; charset=utf-8",
    ".txt": "text/plain; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".ico": "image/x-icon",
    ".woff": "font/woff",
    ".woff2": "font/woff2",
    ".ttf": "font/ttf",
    ".wasm": "application/wasm",
    ".map": "application/json; charset=utf-8",
}


class WorkbenchHTTPServer(ThreadingHTTPServer):
    """Local HTTP workbench server (identical semantics to assets/shell/serve.py).

    Endpoints:
        GET  /api/health    -> {"ok": true, "tool": "protobench", "version": "1.2.0"}
        GET  /api/feedback  -> {"mode": "server", "file": "feedback.json",
                                "mtimeMs": int, "data": <v2 feedback>}
        POST /api/feedback  -> {"ok": true, "count": int, "mtimeMs": int, "updatedAt": iso}
        GET  /<path>        -> static files from the workbench directory

    ``feedback.json`` is the ONLY file written. Markdown is never persisted.
    """

    # On Windows SO_REUSEADDR lets a second process silently co-bind the same
    # 127.0.0.1:port (two projects colliding without an error). Only enable
    # address reuse on POSIX where it merely speeds up TIME_WAIT recycling.
    allow_reuse_address = os.name != "nt"
    daemon_threads = True

    def __init__(self, root: Path, port: int = DEFAULT_PORT, host: str = "127.0.0.1"):
        self.root = Path(root).resolve()
        self.feedback_lock = threading.Lock()
        self.screenshot_lock = threading.Lock()
        super().__init__((host, port), WorkbenchRequestHandler)

    def feedback_mtime(self) -> int:
        try:
            return int(feedback_path(self.root).stat().st_mtime * 1000)
        except OSError:
            return 0

    def read_feedback_doc(self) -> Dict[str, Any]:
        with self.feedback_lock:
            return load_feedback(self.root, strict=True)

    def _project_id(self) -> str:
        try:
            cfg = load_config(self.root)
            return _project_id(cfg, self.root)
        except Exception:
            return _slugify(self.root.name)

    def write_feedback_doc(self, body: Dict[str, Any]) -> Dict[str, Any]:
        """Persist a posted feedback document. Returns the normalized v2 doc."""
        with self.feedback_lock:
            try:
                previous = load_feedback(self.root)
            except Exception:
                previous = {}
            project = body.get("projectId") or previous.get("projectId") or self._project_id()
            normalized = normalize_feedback(body, project_id=project if isinstance(project, str) else None)
            if not isinstance(body.get("updatedAt"), str) or not body.get("updatedAt"):
                normalized["updatedAt"] = _utc_now_ms()
            _atomic_write_json(feedback_path(self.root), normalized, indent=2)
            return normalized

    def screenshot_api(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        """Capture a pure Demo-body PNG for ``POST /api/screenshot``.

        Returns ``(http_status, json_payload)``. The version page is loaded
        directly on this server (outside the workbench shell), so no shell
        chrome, canvas pins or connectors ever appear in the PNG.
        """
        return execute_screenshot_request(
            self.root,
            self.server_address[1],
            body,
            project_id=self._project_id(),
            lock=self.screenshot_lock,
        )


class WorkbenchRequestHandler(BaseHTTPRequestHandler):
    server_version = "protobench-workbench/" + __version__
    protocol_version = "HTTP/1.1"

    server: WorkbenchHTTPServer  # type: ignore[assignment]

    def log_message(self, fmt: str, *args: Any) -> None:  # noqa: A003
        if os.environ.get("PROTOBENCH_HTTP_DEBUG"):
            sys.stderr.write("[http] " + (fmt % args) + "\n")

    # -- helpers -----------------------------------------------------------
    def _allowed_origin(self) -> bool:
        origin = self.headers.get("Origin")
        if not origin:
            return True
        port = self.server.server_address[1]
        return origin in (f"http://127.0.0.1:{port}", f"http://localhost:{port}")

    def _allowed_host(self) -> bool:
        """DNS-rebinding defense-in-depth: only loopback Host headers allowed."""
        host = (self.headers.get("Host") or "").strip().lower()
        if not host:
            return True
        if host.startswith("["):
            # IPv6 literal, e.g. [::1] or [::1]:18474
            end = host.find("]")
            if end < 0:
                return False
            name = host[: end + 1]
            rest = host[end + 1 :]
            if rest and not re.fullmatch(r":\d{1,5}", rest):
                return False
            return name == "[::1]"
        name, sep, port_part = host.partition(":")
        if sep and not re.fullmatch(r"\d{1,5}", port_part):
            return False
        return name in ("127.0.0.1", "localhost")

    def _send_bytes(self, code: int, body: bytes, content_type: str) -> None:
        self.send_response(int(code))
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD":
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

    def _send_json(self, code: int, payload: Any) -> None:
        body = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
        self._send_bytes(code, body, "application/json; charset=utf-8")

    def _error_json(self, code: int, message: str) -> None:
        self._send_json(code, {"ok": False, "error": message})

    # -- GET / HEAD --------------------------------------------------------
    def do_HEAD(self) -> None:  # noqa: N802
        self.do_GET()

    def do_GET(self) -> None:  # noqa: N802
        parsed = urllib.parse.urlsplit(self.path)
        req_path = urllib.parse.unquote(parsed.path)
        if req_path.startswith("/api/") and not self._allowed_host():
            self._error_json(HTTPStatus.FORBIDDEN, "host not allowed")
            return
        if req_path == "/api/health":
            self._send_json(
                HTTPStatus.OK,
                {
                    "ok": True,
                    "tool": "protobench",
                    "version": __version__,
                    "shell": "protobench-v1",
                    "screenshot": True,
                },
            )
            return
        if req_path == "/favicon.ico":
            # Answer the browser's automatic favicon probe with 204 so it does
            # not log a 404 that would pollute the screenshot console-error audit.
            self._send_bytes(HTTPStatus.NO_CONTENT, b"", "image/x-icon")
            return
        if req_path == "/api/feedback":
            try:
                data = self.server.read_feedback_doc()
            except Exception as exc:
                self._error_json(HTTPStatus.INTERNAL_SERVER_ERROR, f"feedback.json unreadable: {exc}")
                return
            self._send_json(
                HTTPStatus.OK,
                {
                    "mode": "server",
                    "file": FEEDBACK_FILE_NAME,
                    "mtimeMs": self.server.feedback_mtime(),
                    "data": data,
                },
            )
            return
        if req_path.startswith("/api/"):
            self._error_json(HTTPStatus.NOT_FOUND, "unknown endpoint")
            return
        rel = "index.html" if req_path in ("", "/") else req_path.lstrip("/")
        try:
            target = (self.server.root / rel).resolve()
            target.relative_to(self.server.root)
        except (ValueError, OSError):
            self._send_bytes(HTTPStatus.FORBIDDEN, b"Forbidden", "text/plain; charset=utf-8")
            return
        if target.is_dir():
            target = target / "index.html"
        if not target.is_file():
            self._send_bytes(HTTPStatus.NOT_FOUND, b"Not Found", "text/plain; charset=utf-8")
            return
        ctype = _MIME_TYPES.get(target.suffix.lower()) or mimetypes.guess_type(str(target))[0] or "application/octet-stream"
        try:
            raw = target.read_bytes()
        except OSError:
            self._send_bytes(HTTPStatus.INTERNAL_SERVER_ERROR, b"Read Error", "text/plain; charset=utf-8")
            return
        self._send_bytes(HTTPStatus.OK, raw, ctype)

    # -- POST --------------------------------------------------------------
    def do_POST(self) -> None:  # noqa: N802
        parsed = urllib.parse.urlsplit(self.path)
        req_path = urllib.parse.unquote(parsed.path)
        if req_path not in ("/api/feedback", "/api/screenshot"):
            self._error_json(HTTPStatus.NOT_FOUND, "unknown endpoint")
            return
        if not self._allowed_host():
            self._error_json(HTTPStatus.FORBIDDEN, "host not allowed")
            return
        if not self._allowed_origin():
            self._error_json(HTTPStatus.FORBIDDEN, "origin not allowed")
            return
        if req_path == "/api/screenshot":
            self._handle_screenshot_post()
            return
        try:
            length = int(self.headers.get("Content-Length", "0") or "0")
        except ValueError:
            self._error_json(HTTPStatus.BAD_REQUEST, "invalid content length")
            return
        if length < 0 or length > 8 * 1024 * 1024:
            self._error_json(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "body too large")
            return
        try:
            raw_text = self.rfile.read(length).decode("utf-8")
            body = json.loads(raw_text)
        except (ValueError, UnicodeDecodeError):
            self._error_json(HTTPStatus.BAD_REQUEST, "invalid JSON")
            return
        if not isinstance(body, dict) or not isinstance(body.get("notes"), list):
            self._error_json(HTTPStatus.BAD_REQUEST, "expected an object with a notes array")
            return
        try:
            normalized = self.server.write_feedback_doc(body)
        except OSError as exc:
            self._error_json(HTTPStatus.INTERNAL_SERVER_ERROR, f"write failed: {exc}")
            return
        self._send_json(
            HTTPStatus.OK,
            {
                "ok": True,
                "count": len(normalized["notes"]),
                "mtimeMs": self.server.feedback_mtime(),
                "updatedAt": normalized["updatedAt"],
            },
        )

    def _handle_screenshot_post(self) -> None:
        try:
            length = int(self.headers.get("Content-Length", "0") or "0")
        except ValueError:
            self._error_json(HTTPStatus.BAD_REQUEST, "invalid content length")
            return
        if length < 0 or length > SCREENSHOT_API_MAX_BODY:
            self._error_json(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "body too large (max 1 MB)")
            return
        try:
            raw_text = self.rfile.read(length).decode("utf-8") if length else "{}"
            body = json.loads(raw_text or "{}")
        except (ValueError, UnicodeDecodeError):
            self._error_json(HTTPStatus.BAD_REQUEST, "invalid JSON")
            return
        if not isinstance(body, dict):
            self._error_json(HTTPStatus.BAD_REQUEST, "expected a JSON object")
            return
        try:
            code, payload = self.server.screenshot_api(body)
        except Exception as exc:  # never leak a traceback to the browser
            code, payload = HTTPStatus.INTERNAL_SERVER_ERROR, {"ok": False, "error": f"screenshot failed: {exc}"}
        self._send_json(code, payload)

    def handle_one_request(self) -> None:
        try:
            super().handle_one_request()
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            self.close_connection = True


def start_http_server(
    workbench_dir: Path, port: int = 0, host: str = "127.0.0.1", serve_in_thread: bool = True
) -> WorkbenchHTTPServer:
    """Bind a workbench HTTP server.

    When ``serve_in_thread`` is true the server is started on a daemon thread so
    callers (notably ``screenshot``) can just use it and never need to worry
    about shutting ``serve_forever`` down cleanly.
    """
    server = WorkbenchHTTPServer(workbench_dir, port=port, host=host)
    if serve_in_thread:
        server._thread = threading.Thread(  # type: ignore[attr-defined]
            target=server.serve_forever, kwargs={"poll_interval": 0.2}, daemon=True, name="protobench-http"
        )
        server._thread.start()  # type: ignore[attr-defined]
    return server


# ---------------------------------------------------------------------------
# Shell / workbench helpers
# ---------------------------------------------------------------------------


def _is_protobench_dir(path: Path) -> bool:
    if config_path(path).is_file():
        return True
    idx = path / "index.html"
    if idx.is_file():
        try:
            if SHELL_MARKER in idx.read_text(encoding="utf-8", errors="replace"):
                return True
        except OSError:
            pass
    return False


def _shell_assets_present() -> Tuple[bool, List[str]]:
    assets = _shell_assets_dir()
    missing = [name for name in SHELL_FILES if not (assets / name).is_file()]
    return (not missing), missing


def _install_shell_files(target_dir: Path) -> List[str]:
    ok, missing = _shell_assets_present()
    if not ok:
        raise SystemExit(
            "error: shell assets are missing from "
            f"{_shell_assets_dir()}: {', '.join(missing)}\n"
            "       protobench ships these immutable files in skills/protobench/assets/shell"
        )
    assets = _shell_assets_dir()
    target_dir.mkdir(parents=True, exist_ok=True)
    for name in SHELL_FILES:
        shutil.copyfile(assets / name, target_dir / name)
    return list(SHELL_FILES)


# ---------------------------------------------------------------------------
# Version digest (must match snapshots.js EXACTLY)
# ---------------------------------------------------------------------------


def version_dir(workbench_dir: Path, version: Dict[str, Any]) -> Path:
    """The ``versions/<id>/`` directory for a version entry."""
    vid = str(version.get("id") or "")
    return workbench_dir / "versions" / vid


def _version_files(workbench_dir: Path, version: Dict[str, Any]) -> List[str]:
    """Files covered by the digest: declared ``files`` or the whole version tree."""
    declared = version.get("files")
    if isinstance(declared, list) and declared:
        return [str(n) for n in declared]
    vdir = version_dir(workbench_dir, version)
    if not vdir.is_dir():
        return []
    out: List[str] = []
    for p in sorted(vdir.rglob("*")):
        if p.is_file():
            out.append(p.relative_to(vdir).as_posix())
    return out


def compute_version_digest(workbench_dir: Path, version: Dict[str, Any]) -> Tuple[str, List[str]]:
    """SHA-256 digest of a version, byte-identical to ``snapshots.js``.

    snapshots.js does:
        entries = files.map(name => ({ name, text: read(handle) }))   // LF-normalized
        bytes   = TextEncoder().encode(JSON.stringify(entries.map(e => [e.name, e.text])))
        digest  = hex(crypto.subtle.digest('SHA-256', bytes))

    ``JSON.stringify`` on an array of 2-element string arrays emits compact
    separators (``,`` and ``:``) with no spaces and leaves non-ASCII characters
    literal - exactly ``json.dumps(..., ensure_ascii=False, separators=(",", ":"))``.
    Text normalization: UTF-8 decode (BOM stripped), CRLF -> LF.
    """
    vid = str(version.get("id") or "")
    files = _version_files(workbench_dir, version)
    vdir = version_dir(workbench_dir, version)
    pairs: List[List[str]] = []
    missing: List[str] = []
    for name in files:
        fpath = vdir / name
        if not fpath.is_file():
            missing.append(name)
            continue
        pairs.append([name, _read_text_normalized(fpath)])
    if missing:
        raise FileNotFoundError(
            f"version '{vid}' references missing files: {', '.join(missing)}"
        )
    serialized = json.dumps(pairs, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest(), files


def compute_all_digests(cfg: Dict[str, Any], workbench_dir: Path) -> List[Dict[str, Any]]:
    results: List[Dict[str, Any]] = []
    for v in _version_entries(cfg):
        entry: Dict[str, Any] = {"id": v["id"], "files": list(v.get("files") or [])}
        try:
            digest, files = compute_version_digest(workbench_dir, v)
            entry["digest"] = digest
            entry["files"] = files
            entry["ok"] = True
        except FileNotFoundError as exc:
            entry["digest"] = ""
            entry["ok"] = False
            entry["error"] = str(exc)
        except UnicodeDecodeError as exc:
            entry["digest"] = ""
            entry["ok"] = False
            entry["error"] = f"file is not valid UTF-8: {exc}"
        entry["recorded"] = v.get("digest") or ""
        results.append(entry)
    return results


# ---------------------------------------------------------------------------
# Starter content for `init`
# ---------------------------------------------------------------------------


def _starter_config(title: str, project_id: str, locale: str) -> Dict[str, Any]:
    """Starter config matching the shapes the immutable shell reads.

    shell expectations (workbench.js):
      * ``id`` / ``title`` / ``locale``
      * ``versions[]`` with ``id``, ``label``, ``entry`` (default ``index.html``),
        ``files`` (digest list), ``digest``, ``aliases`` (object), ``notices``
        (object), ``scenarios`` (object map or null for the global map)
      * ``scenarios`` is an OBJECT MAP: ``{id: label}``
      * ``catalog`` is an ARRAY of ``{page, section?, label}``
      * ``viewports[]`` with ``id``, ``label``, ``width``, ``height``
    """
    return {
        "schemaVersion": 1,
        "id": project_id,
        "title": title,
        "locale": locale,
        "subtitle": "Starter prototype",
        "hotkeys": {
            "triggerModifier": "Shift",
            "paletteShortcut": "Mod+Shift+K",
            "paletteEnabled": True,
        },
        "viewports": [
            {"id": "fit", "label": "自适应", "labelEn": "Fill", "width": None, "height": None},
            {"id": "1280x800", "label": "1280×800", "width": 1280, "height": 800},
            {"id": "1440x900", "label": "1440×900", "width": 1440, "height": 900},
            {"id": "1920x1080", "label": "1920×1080", "width": 1920, "height": 1080},
            {"id": "1024x768", "label": "1024×768", "width": 1024, "height": 768},
            {"id": "768x1024", "label": "768×1024", "width": 768, "height": 1024},
            {"id": "390x844", "label": "390×844", "width": 390, "height": 844},
        ],
        "catalog": [
            {"page": "home", "section": "hero", "label": "Home · Hero"},
            {"page": "home", "section": "cards", "label": "Home · Cards"},
            {"page": "home", "section": "empty", "label": "Home · Empty state"},
        ],
        "scenarios": {
            "normal": "Normal",
            "empty": "Empty",
        },
        "defaultScenario": "normal",
        "versions": [
            {
                "id": "v1",
                "label": "v1 — Starter",
                "entry": "index.html",
                "aliases": {},
                "notices": {},
                "scenarios": {"normal": "Normal", "empty": "Empty"},
                "files": ["index.html", "styles.css", "app.js"],
                "digest": None,
            }
        ],
    }


def _write_config_with_embedded_digest(workbench_dir: Path, cfg: Dict[str, Any]) -> None:
    """Refresh each version digest in ``cfg`` and write protobench.config.js."""
    versions = _version_entries(cfg)
    for v in versions:
        try:
            digest, _ = compute_version_digest(workbench_dir, v)
            v["digest"] = digest
        except (FileNotFoundError, UnicodeDecodeError):
            pass
    cfg["versions"] = versions
    cfg_p = config_path(workbench_dir)
    try:
        existing_text = cfg_p.read_text(encoding="utf-8-sig")
    except OSError:
        existing_text = None
    _atomic_write_text(cfg_p, ser_config(cfg, existing_text=existing_text))


STARTER_V1_INDEX = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="protobench-version" content="v1">
  <title>{title} - v1</title>
  <link rel="stylesheet" href="styles.css">
</head>
<body data-pb-page="home" data-pb-section="hero">
  <header class="topbar">
    <div class="brand">
      <span class="brand-mark" aria-hidden="true">PB</span>
      <div>
        <h1>{title}</h1>
        <p class="subtitle">Prototype v1 &mdash; starter version</p>
      </div>
    </div>
    <nav class="actions" aria-label="Primary actions">
      <button type="button" class="btn btn-ghost" data-pb-id="theme-toggle" data-pb-label="Theme preview">Theme preview</button>
      <button type="button" class="btn btn-primary" data-pb-id="primary-cta" data-pb-label="Get started">Get started</button>
    </nav>
  </header>

  <main class="page">
    <section class="hero" data-pb-section="hero" data-pb-id="hero">
      <h2 class="hero-title">A tiny, honest starting point</h2>
      <p class="hero-copy">
        Replace this starter with your prototype. Everything here is plain HTML, CSS and
        JavaScript &mdash; no build step, no dependencies.
      </p>
      <div class="hero-actions">
        <button type="button" class="btn btn-primary" data-pb-id="hero-cta" data-pb-label="Primary action">Primary action</button>
        <a class="btn btn-secondary" href="#cards" data-pb-id="hero-link" data-pb-label="Secondary link">Secondary link</a>
      </div>
    </section>

    <section class="grid" id="cards" data-pb-section="cards" data-pb-id="cards">
      <article class="card" data-pb-id="card-one" data-pb-label="Card one">
        <h3 class="card-title">Card one</h3>
        <p class="card-body">A short description of the first capability.</p>
      </article>
      <article class="card" data-pb-id="card-two" data-pb-label="Card two">
        <h3 class="card-title">Card two</h3>
        <p class="card-body">A short description of the second capability.</p>
      </article>
      <article class="card" data-pb-id="card-three" data-pb-label="Card three">
        <h3 class="card-title">Card three</h3>
        <p class="card-body">A short description of the third capability.</p>
      </article>
    </section>

    <section class="empty" data-pb-section="empty" data-pb-id="empty-state">
      <h3 class="empty-title">Nothing here yet</h3>
      <p class="empty-copy">Add content to bring this area to life.</p>
      <button type="button" class="btn btn-ghost" data-pb-id="empty-cta" data-pb-label="Create item">Create item</button>
    </section>
  </main>

  <footer class="footer">
    <p>Generated by <code>protobench init</code></p>
  </footer>

  <script src="app.js"></script>
  <script defer src="../../bridge.js"></script>
</body>
</html>
"""

STARTER_V1_STYLES = """/* Starter styles for version v1. Edit freely. */
:root {
  --bg: #ffffff;
  --fg: #1f2328;
  --muted: #57606a;
  --border: #d0d7de;
  --accent: #0969da;
  --accent-fg: #ffffff;
  --surface: #f6f8fa;
  --radius: 10px;
  --space: 16px;
}

* { box-sizing: border-box; }

html, body {
  margin: 0;
  padding: 0;
  background: var(--bg);
  color: var(--fg);
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
  font-size: 16px;
  line-height: 1.5;
}

.topbar {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space);
  align-items: center;
  justify-content: space-between;
  padding: 20px 24px;
  border-bottom: 1px solid var(--border);
  background: var(--surface);
}

.brand { display: flex; gap: 12px; align-items: center; min-width: 0; }
.brand-mark {
  display: inline-flex; align-items: center; justify-content: center;
  width: 36px; height: 36px; border-radius: 9px;
  background: var(--accent); color: var(--accent-fg);
  font-weight: 700; font-size: 13px; letter-spacing: 0.04em;
}
.brand h1 { margin: 0; font-size: 18px; font-weight: 650; }
.subtitle { margin: 0; color: var(--muted); font-size: 13px; }

.actions { display: flex; gap: 10px; flex-wrap: wrap; }

.page { max-width: 960px; margin: 0 auto; padding: 28px 24px 48px; }

.hero {
  padding: 28px;
  border: 1px solid var(--border);
  border-radius: var(--radius);
  background: var(--surface);
}
.hero-title { margin: 0 0 10px; font-size: 26px; font-weight: 700; letter-spacing: -0.01em; }
.hero-copy { margin: 0 0 18px; color: var(--muted); max-width: 60ch; }
.hero-actions { display: flex; gap: 10px; flex-wrap: wrap; }

.grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 14px;
  margin-top: 18px;
}
.card {
  padding: 16px;
  border: 1px solid var(--border);
  border-radius: var(--radius);
  background: #fff;
}
.card-title { margin: 0 0 6px; font-size: 16px; font-weight: 650; }
.card-body { margin: 0; color: var(--muted); font-size: 14px; }

.empty {
  margin-top: 18px;
  padding: 28px;
  text-align: center;
  border: 1px dashed var(--border);
  border-radius: var(--radius);
}
.empty-title { margin: 0 0 6px; font-size: 18px; font-weight: 650; }
.empty-copy { margin: 0 0 14px; color: var(--muted); }

.btn {
  appearance: none;
  border: 1px solid transparent;
  border-radius: 8px;
  padding: 8px 14px;
  font-size: 14px;
  font-weight: 550;
  cursor: pointer;
  text-decoration: none;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  line-height: 1.2;
}
.btn-primary { background: var(--accent); color: var(--accent-fg); }
.btn-secondary { background: #fff; color: var(--fg); border-color: var(--border); }
.btn-ghost { background: transparent; color: var(--fg); border-color: var(--border); }

.footer { padding: 18px 24px; border-top: 1px solid var(--border); color: var(--muted); font-size: 12px; }
.footer code { font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; }

@media (max-width: 720px) {
  .grid { grid-template-columns: 1fr; }
  .hero-title { font-size: 22px; }
}

body[data-scenario="empty"] .grid,
body[data-scenario="empty"] .hero-actions { display: none; }
body[data-scenario="empty"] .empty { display: block; }
body:not([data-scenario="empty"]) .empty { display: none; }

/* Dark preview theme (toggled by the top-bar "Theme preview" button). */
html.dark-preview {
  --bg: #0d1117;
  --fg: #e6edf3;
  --muted: #9aa4b2;
  --border: #30363d;
  --accent: #4493f8;
  --accent-fg: #0d1117;
  --surface: #161b22;
}
html.dark-preview .card { background: var(--surface); }
html.dark-preview .btn-secondary { background: var(--surface); color: var(--fg); border-color: var(--border); }
"""

STARTER_V1_APP = """/* Starter app logic for version v1. Edit freely. */
(function () {
  'use strict';

  var state = { page: 'home', section: 'hero', scenario: 'normal' };

  function applyScenario(id) {
    state.scenario = id || 'normal';
    document.body.setAttribute('data-scenario', state.scenario);
    return state.scenario;
  }

  function readScenarioFromQuery() {
    var id = new URLSearchParams(location.search).get('scenario') || 'normal';
    return id;
  }

  window.ProtobenchDemo = {
    current: function () {
      return { page: state.page, section: state.section, scenario: state.scenario };
    },

    go: function (page, section) {
      if (page) {
        state.page = page;
        document.body.setAttribute('data-pb-page', page);
      }
      if (section) {
        state.section = section;
        document.body.setAttribute('data-pb-section', section);
        var target = document.querySelector('[data-pb-section="' + section + '"]');
        if (target && target.scrollIntoView) target.scrollIntoView({ block: 'start' });
      }
      document.dispatchEvent(new CustomEvent('protobench:statechange', { bubbles: true, detail: { state: this.current() } }));
      return true;
    },

    restore: function (next) {
      next = next || {};
      if (next.scenario) applyScenario(next.scenario);
      if (next.page) state.page = next.page;
      if (next.section) state.section = next.section;
      document.body.setAttribute('data-pb-page', state.page);
      document.body.setAttribute('data-pb-section', state.section);
      var target = document.querySelector('[data-pb-section="' + state.section + '"]');
      if (target && target.scrollIntoView) target.scrollIntoView({ block: 'start' });
      return true;
    },

    getStateAnchors: function () {
      return ['scenario:' + state.scenario, 'page:' + state.page];
    },

    describeState: function () {
      return state.page + ' / ' + state.section + ' / ' + state.scenario;
    }
  };

  function init() {
    applyScenario(readScenarioFromQuery());
    document.addEventListener('pb:statechange', function () {
      document.dispatchEvent(new CustomEvent('protobench:statechange', { bubbles: true, detail: { state: window.ProtobenchDemo.current() } }));
    });
    document.addEventListener('click', function (ev) {
      var el = ev.target && ev.target.closest ? ev.target.closest('[data-pb-id]') : null;
      if (!el) return;
      if (el.getAttribute('data-pb-id') === 'theme-toggle') {
        document.documentElement.classList.toggle('dark-preview');
      }
    });
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
"""


# ---------------------------------------------------------------------------
# Command: init
# ---------------------------------------------------------------------------


def cmd_init(args: argparse.Namespace) -> int:
    target = Path(args.dir).expanduser().resolve()
    if target.exists() and not target.is_dir():
        raise SystemExit(f"error: '{target}' exists and is not a directory")
    if _is_nonempty_dir(target) and not args.force:
        raise SystemExit(
            f"error: '{target}' already contains files. Re-run with --force to overwrite."
        )
    if args.force and target.exists():
        # Replace contents. Never allow the filesystem root / cwd to be wiped.
        resolved = target.resolve()
        root_anchor = Path(resolved.anchor)
        if resolved == root_anchor or str(resolved) == str(root_anchor):
            raise SystemExit("error: refusing to --force a filesystem root")
        try:
            cwd_p = Path.cwd().resolve()
        except OSError:
            cwd_p = None
        if cwd_p is not None and (resolved == cwd_p or cwd_p.is_relative_to(resolved)):
            raise SystemExit(
                f"error: refusing to --force '{resolved}' because it is (or contains) the current working directory"
            )
        # Only overwrite an empty directory or an existing Protobench
        # workbench. NEVER rmtree an arbitrary non-Protobench directory.
        if _is_nonempty_dir(target) and not _is_protobench_dir(target):
            raise SystemExit(
                f"error: refusing to --force '{resolved}': directory is not empty and is not a "
                "Protobench workbench (no protobench.config.js or protobench shell index.html found).\n"
                "       Choose an empty directory or remove the files yourself first."
            )
        for entry in list(target.iterdir()):
            if entry.is_dir() and not entry.is_symlink():
                shutil.rmtree(entry, ignore_errors=True)
            else:
                try:
                    entry.unlink()
                except OSError:
                    pass

    title = args.title or target.name.replace("-", " ").replace("_", " ").title() or "Protobench"
    project_id = args.id or _slugify(title)
    locale = normalize_locale_arg(args.locale)
    if locale is None:
        raise SystemExit(
            f"error: invalid --locale '{args.locale}'. Use 'auto' or a BCP-47 tag such as zh-CN, en, ja, ko, zh-TW."
        )

    copied = _install_shell_files(target)

    # Starter version v1
    v1_dir = target / "versions" / "v1"
    v1_dir.mkdir(parents=True, exist_ok=True)
    _atomic_write_text(
        v1_dir / "index.html",
        STARTER_V1_INDEX.replace("{title}", html.escape(title, quote=True)),
    )
    _atomic_write_text(v1_dir / "styles.css", STARTER_V1_STYLES)
    _atomic_write_text(v1_dir / "app.js", STARTER_V1_APP)

    cfg = _starter_config(title, project_id, locale)
    _write_config_with_embedded_digest(target, cfg)

    # Empty feedback.json (the ONLY persisted feedback artifact)
    _atomic_write_json(feedback_path(target), empty_feedback(project_id))

    # Worktree-owned .gitignore: keeps runtime artifacts (`_screenshots/`,
    # `__pycache__/`, `*.pyc`, `*.tmp`) out of commits that version the
    # workspace. Owned by the project directory, never rewritten by upgrade-shell.
    _atomic_write_text(target / GITIGNORE_FILE_NAME, GITIGNORE_CONTENT)

    # Ensure serve.py is executable where the platform cares.
    serve_py = target / "serve.py"
    if serve_py.is_file():
        try:
            os.chmod(serve_py, os.stat(serve_py).st_mode | 0o111)
        except OSError:
            pass

    try:
        digest = compute_version_digest(target, _version_entries(cfg)[0])[0]
    except Exception:
        digest = "(unavailable)"

    print(f"protobench workbench created: {target}")
    print(f"  projectId : {project_id}")
    print(f"  title     : {title}")
    print(f"  shell     : {len(copied)} immutable files installed ({', '.join(copied)})")
    print(f"  version   : v1  digest {digest[:16]}...")
    print(f"  config    : protobench.config.js")
    print(f"  gitignore : {GITIGNORE_FILE_NAME}")
    print(f"  feedback  : feedback.json")
    print()
    print("Next steps:")
    print(f"  1. serve:    protobench serve \"{target}\"")
    print("  2. edit:      versions/v1/index.html + styles.css + app.js")
    print(f"  3. shots:    protobench screenshot \"{target}\"")
    return 0


# ---------------------------------------------------------------------------
# Command: upgrade-shell
# ---------------------------------------------------------------------------


def cmd_upgrade_shell(args: argparse.Namespace) -> int:
    target = Path(args.dir).expanduser().resolve()
    if not target.is_dir():
        raise SystemExit(f"error: '{target}' is not a directory")
    if not _is_protobench_dir(target):
        raise SystemExit(
            f"error: '{target}' does not look like a protobench workbench "
            "(missing protobench.config.js or the protobench shell index.html marker)."
        )
    copied = _install_shell_files(target)
    print(f"shell upgraded in {target}: {', '.join(copied)}")
    print("preserved: protobench.config.js, .gitignore, versions/, feedback.json")
    return 0


# ---------------------------------------------------------------------------
# Command: serve
# ---------------------------------------------------------------------------


def cmd_serve(args: argparse.Namespace) -> int:
    target = Path(args.dir).expanduser().resolve()
    if not target.is_dir():
        raise SystemExit(f"error: '{target}' is not a directory")
    if not _is_protobench_dir(target):
        raise SystemExit(
            f"error: '{target}' does not look like a protobench workbench "
            "(run `protobench init <dir>` first)."
        )
    port = int(args.port)
    server: Optional[WorkbenchHTTPServer] = None
    actual_port = port
    fallback_note = ""
    candidates = [port]
    if port != 0:
        # Another project may already be serving on 127.0.0.1:<port>; probe the
        # next free ports instead of crashing, then let the OS pick one.
        candidates.extend(range(port + 1, port + 51))
        candidates.append(0)
    last_exc: Optional[OSError] = None
    for cand in candidates:
        try:
            server = start_http_server(target, port=cand, serve_in_thread=False)
            actual_port = server.server_address[1]
            break
        except OSError as exc:
            last_exc = exc
            continue
    if server is None:
        raise SystemExit(
            f"error: could not listen on 127.0.0.1 (tried {port}..{port + 50} and an ephemeral port): "
            f"{last_exc}. Stop the process using that port or pass a different --port."
        )
    if actual_port != port:
        fallback_note = f"  notice   : port {port} was busy — using {actual_port} instead (pass --port to change)\n"
    url = f"http://127.0.0.1:{actual_port}/"
    # ``flush=True`` on every startup line: when stdout is a pipe (agents, CI,
    # tests) Python block-buffers it, so callers would never see the bound URL
    # until the process exits. Flushing guarantees the banner is immediate.
    print(f"protobench serving {target}", flush=True)
    if fallback_note:
        print(fallback_note.rstrip("\n"), flush=True)
    print(f"  workbench: {url}", flush=True)
    print(f"  health   : http://127.0.0.1:{actual_port}/api/health", flush=True)
    print(f"  feedback : http://127.0.0.1:{actual_port}/api/feedback  -> feedback.json", flush=True)
    print("Press Ctrl+C to stop.", flush=True)
    if not args.no_open:
        try:
            webbrowser.open(url)
        except Exception:
            pass
    try:
        server.serve_forever(poll_interval=0.25)
    except KeyboardInterrupt:
        print("\nstopping...", flush=True)
    finally:
        try:
            server.server_close()
        except Exception:
            pass
    return 0


# ---------------------------------------------------------------------------
# Commands: notes / resolve / export-md
# ---------------------------------------------------------------------------


def _anchor_value(note: Dict[str, Any], *keys: str) -> Any:
    anchor = note.get("anchor") if isinstance(note.get("anchor"), dict) else {}
    for key in keys:
        val = anchor.get(key)
        if val not in (None, "", [], {}):
            return val
    return None


def _note_scene_line(note: Dict[str, Any]) -> str:
    bits: List[str] = []
    if note.get("version"):
        bits.append(str(note["version"]))
    if note.get("scenario"):
        bits.append(str(note["scenario"]))
    scene = str(note.get("scene") or "").strip()
    if scene:
        bits.append(scene)
    else:
        state = note.get("state") if isinstance(note.get("state"), dict) else {}
        page = state.get("page") if state else ""
        section = state.get("section") if state else ""
        if page:
            bits.append(f"{page}" + (f"/{section}" if section else ""))
    vp = note.get("viewport") if isinstance(note.get("viewport"), dict) else {}
    if vp.get("width") and vp.get("height"):
        bits.append(f"{vp['width']}x{vp['height']}")
    return " / ".join(bits)


def _anchor_summary(note: Dict[str, Any]) -> str:
    anchor = note.get("anchor") if isinstance(note.get("anchor"), dict) else {}
    if not anchor:
        return ""
    bits: List[str] = []
    note_id = _anchor_value(note, "noteId", "pbId")
    if note_id:
        bits.append(f"noteId={note_id}")
    tag = _anchor_value(note, "tag")
    if tag:
        bits.append(f"<{tag}>")
    rect = anchor.get("rect")
    if isinstance(rect, dict) and rect:
        bits.append(
            "rect={x},{y} {w}x{h}".format(
                x=round(float(rect.get("x", 0) or 0)),
                y=round(float(rect.get("y", 0) or 0)),
                w=round(float(rect.get("width", 0) or 0)),
                h=round(float(rect.get("height", 0) or 0)),
            )
        )
    styles = anchor.get("styles")
    if isinstance(styles, dict):
        for key in ("fontSize", "fontWeight", "color", "backgroundColor", "borderRadius"):
            val = styles.get(key)
            if val:
                bits.append(f"{key}={val}")
    return " | ".join(bits)


def _note_text_oneline(note: Dict[str, Any]) -> str:
    return str(note.get("text") or "").strip().replace("\r", " ").replace("\n", " ")


def _note_messages(note: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Normalized chat-style round messages for a note (auto-migrates legacy)."""
    msgs = note.get("messages")
    if isinstance(msgs, list) and msgs:
        return [m for m in msgs if isinstance(m, dict)]
    migrated = _normalize_note(note, 1)
    return list(migrated.get("messages") or []) if migrated else []


def _message_headline(msg: Dict[str, Any]) -> str:
    """Compact one-line label for a round message: ``author · version · statusChange``."""
    bits: List[str] = [str(msg.get("author") or "user")]
    if msg.get("version"):
        bits.append(str(msg["version"]))
    if msg.get("statusChange"):
        bits.append(f"-> {msg['statusChange']}")
    return " · ".join(bits)


def cmd_notes(args: argparse.Namespace) -> int:
    target = Path(args.dir).expanduser().resolve()
    if not target.is_dir():
        raise SystemExit(f"error: '{target}' is not a directory")
    cfg: Dict[str, Any] = {}
    try:
        cfg = load_config(target)
    except Exception:
        cfg = {}
    project_id = _project_id(cfg, target)
    data = load_feedback(target, project_id)
    notes = _filter_notes(data, args.status, args.version)
    if args.json:
        out = dict(data)
        out["notes"] = notes
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0
    if not notes:
        filt = f"status={args.status}" + (f" version={args.version}" if args.version else "")
        print(f"No notes match {filt}.")
        print(f"(feedback.json: {len(data.get('notes') or [])} total notes)")
        return 0
    print(f"project: {data.get('projectId')}  updated: {data.get('updatedAt')}")
    print(f"filter : status={args.status}" + (f" version={args.version}" if args.version else ""))
    print(f"count  : {len(notes)}")
    print("-" * 72)
    for n in notes:
        rid = n.get("id") or "(no id)"
        st = str(n.get("status") or "open").upper()
        print(f"[{st}] {rid}")
        scene = _note_scene_line(n)
        if scene:
            print(f"  scene  : {scene}")
        target_line = _anchor_summary(n)
        if target_line:
            print(f"  target : {target_line}")
        text = _note_text_oneline(n)
        if text:
            print(f"  note   : {text}")
        messages = _note_messages(n)
        if messages:
            print(f"  memory : {len(messages)} message(s)")
            for msg in messages:
                body = str(msg.get("text") or "").strip().replace("\r", " ").replace("\n", " ")
                print(f"    - [{_message_headline(msg)}] {body}")
        res = n.get("resolution")
        if isinstance(res, dict) and res:
            summary = res.get("summary") or "(no summary)"
            ver = res.get("resolvedInVersion")
            by = res.get("by") or "agent"
            suffix = f" in {ver}" if ver else ""
            print(f"  resolution ({by}){suffix}: {summary}")
        print()
    return 0


def cmd_resolve(args: argparse.Namespace) -> int:
    target = Path(args.dir).expanduser().resolve()
    if not target.is_dir():
        raise SystemExit(f"error: '{target}' is not a directory")
    cfg: Dict[str, Any] = {}
    try:
        cfg = load_config(target)
    except Exception:
        cfg = {}
    project_id = _project_id(cfg, target)
    data = load_feedback(target, project_id)
    notes = data.get("notes") or []
    match: Optional[Dict[str, Any]] = None
    for n in notes:
        if n.get("id") == args.note_id:
            match = n
            break
    if match is None:
        raise SystemExit(f"error: note id '{args.note_id}' not found in {feedback_path(target)}")

    status = args.status
    summary = args.summary
    resolved_route = getattr(args, "resolved_route", None)
    # An omitted / blank --summary is a status-only transition: it updates
    # status + resolution without fabricating a placeholder round message.
    summary_text = str(summary).strip() if summary is not None else ""
    if status == "deferred" and resolved_route is not None:
        raise SystemExit("error: --resolved-route is only valid with --status resolved.")
    if status == "open" and resolved_route is not None:
        raise SystemExit("error: --resolved-route is only valid with --status resolved.")

    def _parse_resolved_route(raw: Optional[str]) -> Dict[str, str]:
        route = (raw or "").strip()
        if route.endswith("/"):
            route = route[:-1]
        page, sep, section = route.partition("/")
        page = page.strip()
        section = section.strip() if sep else ""
        if not page or (sep and not section) or "/" in section:
            raise SystemExit(
                f"error: invalid --resolved-route '{raw}'. Use <page> or <page>/<section>."
            )
        out: Dict[str, str] = {"page": page}
        if section:
            out["section"] = section
        return out

    parsed_route: Optional[Dict[str, str]] = None
    if resolved_route is not None:
        parsed_route = _parse_resolved_route(resolved_route)

    now = _utc_now_ms()
    match["status"] = status
    match["updatedAt"] = now
    # Normalize legacy notes before appending so the existing round history is
    # preserved and the new summary lands as an independent message (never
    # overwriting earlier rounds).
    match["messages"] = _note_messages(match)
    resolved_version = args.in_version if args.in_version else None
    if not resolved_version and status in ("resolved", "deferred"):
        resolved_version = _default_version_id(cfg)
    existing_resolution = match.get("resolution") if isinstance(match.get("resolution"), dict) else {}
    if status in ("resolved", "deferred"):
        prev_summary = ""
        if isinstance(existing_resolution.get("summary"), str):
            prev_summary = existing_resolution["summary"].strip()
        keep_prev_summary = (
            status == "deferred"
            or match.get("status") in ("resolved", "deferred")
            or args.in_version is not None
        )
        new_resolution: Dict[str, Any] = {
            "summary": summary_text or (prev_summary if keep_prev_summary else ""),
            "resolvedInVersion": args.in_version if args.in_version else None,
            "resolvedAt": now,
            "by": args.by or "agent",
        }
        if parsed_route is not None:
            new_resolution["resolvedState"] = parsed_route
        elif status == "resolved" and isinstance(existing_resolution.get("resolvedState"), dict):
            new_resolution["resolvedState"] = existing_resolution["resolvedState"]
        match["resolution"] = new_resolution
    elif status == "open":
        if summary_text:
            # Reopen with an explanatory summary: keep a resolution record.
            match["resolution"] = {
                "summary": summary_text,
                "resolvedInVersion": args.in_version if args.in_version else None,
                "resolvedAt": now,
                "by": args.by or "agent",
            }
        else:
            match["resolution"] = None
    if summary_text:
        # Only real summary text becomes a round; status-only transitions never
        # append a synthetic "resolved" / "deferred" / "Reopened" message.
        _append_message(
            match,
            args.by or "agent",
            resolved_version,
            summary_text,
            now,
            status_change=status,
        )
    save_feedback(target, data)
    print(f"{match['id']}: status -> {status}")
    res = match.get("resolution")
    if isinstance(res, dict) and res:
        print(f"  resolution: {res.get('summary') or '(no summary)'}  (inVersion={res.get('resolvedInVersion')}, by={res.get('by')})")
        state = res.get("resolvedState")
        if isinstance(state, dict) and state.get("page"):
            route = str(state.get("page"))
            if state.get("section"):
                route += f"/{state['section']}"
            print(f"  resolvedRoute: {route}")
    print(f"  messages: {len(match.get('messages') or [])}")
    print(f"  saved: {feedback_path(target)}")
    return 0


def _parse_resolved_route(raw: Optional[str]) -> Dict[str, str]:
    """Parse ``page`` or ``page/section`` into ``{page[, section]}``."""
    route = (raw or "").strip()
    if route.endswith("/"):
        route = route[:-1]
    page, sep, section = route.partition("/")
    page = page.strip()
    section = section.strip() if sep else ""
    if not page or (sep and not section) or "/" in section:
        raise SystemExit(
            f"error: invalid --resolved-route '{raw}'. Use <page> or <page>/<section>."
        )
    out: Dict[str, str] = {"page": page}
    if section:
        out["section"] = section
    return out


def _load_workbench_state(target: Path) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Load config (best-effort) + normalized feedback for a CLI mutation."""
    cfg: Dict[str, Any] = {}
    try:
        cfg = load_config(target)
    except Exception:
        cfg = {}
    project_id = _project_id(cfg, target)
    return cfg, load_feedback(target, project_id)


def _require_note(data: Dict[str, Any], note_id: str, target: Path) -> Dict[str, Any]:
    for n in data.get("notes") or []:
        if n.get("id") == note_id:
            return n
    raise SystemExit(f"error: note id '{note_id}' not found in {feedback_path(target)}")


def cmd_reply(args: argparse.Namespace) -> int:
    """Append an independent round message to an existing note."""
    target = Path(args.dir).expanduser().resolve()
    if not target.is_dir():
        raise SystemExit(f"error: '{target}' is not a directory")
    raw_text = args.text if isinstance(getattr(args, "text", None), str) else ""
    text = raw_text.strip()
    if not text:
        raise SystemExit("error: --text is required (non-empty).")
    status = getattr(args, "status", None)
    resolved_route = getattr(args, "resolved_route", None)
    if resolved_route is not None and status != "resolved":
        raise SystemExit("error: --resolved-route is only valid with --status resolved.")
    parsed_route: Optional[Dict[str, str]] = None
    if resolved_route is not None:
        parsed_route = _parse_resolved_route(resolved_route)

    cfg, data = _load_workbench_state(target)
    match = _require_note(data, args.note_id, target)
    now = _utc_now_ms()
    by = args.by if args.by in AUTHORS else "agent"
    version = (args.version or "").strip() or _default_version_id(cfg) or match.get("version") or None
    configured = [v["id"] for v in _version_entries(cfg)]
    if args.version and configured and args.version.strip() not in configured:
        raise SystemExit(
            f"error: --version '{args.version}' not found in protobench.config.js "
            f"(available: {', '.join(configured)})"
        )
    match["messages"] = _note_messages(match)
    _append_message(match, by, version, text, now, status_change=status)
    match["updatedAt"] = now
    if status:
        match["status"] = status
        if status in ("resolved", "deferred"):
            existing_resolution = (
                match.get("resolution") if isinstance(match.get("resolution"), dict) else {}
            )
            new_resolution: Dict[str, Any] = {
                "summary": text,
                "resolvedInVersion": version if status == "resolved" else (
                    (args.version or "").strip() or None
                ),
                "resolvedAt": now,
                "by": by,
            }
            if parsed_route is not None:
                new_resolution["resolvedState"] = parsed_route
            elif status == "resolved" and isinstance(existing_resolution.get("resolvedState"), dict):
                new_resolution["resolvedState"] = existing_resolution["resolvedState"]
            match["resolution"] = new_resolution
        else:  # open: history stays in messages, resolution cleared
            match["resolution"] = None
    save_feedback(target, data)
    msg = match["messages"][-1]
    print(f"{match['id']}: reply appended ({msg['id']} by {msg['author']}"
          + (f" in {msg['version']}" if msg.get("version") else "")
          + (f", status -> {status}" if status else "") + ")")
    print(f"  messages: {len(match['messages'])}")
    res = match.get("resolution")
    if isinstance(res, dict) and res:
        print(f"  resolution: {res.get('summary')}  (inVersion={res.get('resolvedInVersion')}, by={res.get('by')})")
        state = res.get("resolvedState")
        if isinstance(state, dict) and state.get("page"):
            route = str(state.get("page"))
            if state.get("section"):
                route += f"/{state['section']}"
            print(f"  resolvedRoute: {route}")
    print(f"  saved: {feedback_path(target)}")
    return 0


def _catalog_scene(cfg: Dict[str, Any], page: Optional[str], section: Optional[str]) -> str:
    """Resolve a human-readable ``scene`` label from the config catalog."""
    pages = _catalog_items(cfg)
    if page:
        page_label = page
        for p in pages:
            if str(p.get("id")) != page:
                continue
            page_label = str(p.get("label") or page)
            if section:
                for sec in p.get("sections") or []:
                    if str(sec.get("id")) == section:
                        label = str(sec.get("label") or section)
                        # Catalog section labels are already scene-shaped
                        # ("Home · Cards"); only fall back when they are bare.
                        return label if label not in (section, page) else f"{page} / {section}"
            return page_label if not section else f"{page} / {section}"
        if section:
            return f"{page} / {section}"
        return page
    if section:
        return section
    return ""


def _next_note_id(data: Dict[str, Any]) -> str:
    existing = {str(n.get("id")) for n in (data.get("notes") or []) if isinstance(n, dict)}
    highest = 0
    for nid in existing:
        m = re.match(r"^note-(\d+)$", nid)
        if m:
            highest = max(highest, int(m.group(1)))
    n = max(highest, len(existing)) + 1
    while f"note-{n:03d}" in existing:
        n += 1
    return f"note-{n:03d}"


def cmd_add_note(args: argparse.Namespace) -> int:
    """Create a new review note (proactive agent feedback / confirmation request)."""
    target = Path(args.dir).expanduser().resolve()
    if not target.is_dir():
        raise SystemExit(f"error: '{target}' is not a directory")
    raw_text = args.text if isinstance(getattr(args, "text", None), str) else ""
    text = raw_text.strip()
    if not text:
        raise SystemExit("error: --text is required (non-empty).")
    cfg, data = _load_workbench_state(target)
    by = args.by if args.by in AUTHORS else "agent"
    status = args.status if args.status in STATUSES else "open"
    configured = [v["id"] for v in _version_entries(cfg)]
    version = (args.version or "").strip() or _default_version_id(cfg)
    if not version:
        raise SystemExit("error: --version is required when protobench.config.js has no versions.")
    if configured and version not in configured:
        raise SystemExit(
            f"error: --version '{version}' not found in protobench.config.js "
            f"(available: {', '.join(configured)})"
        )
    scenario = (args.scenario or "").strip() or None
    if not scenario:
        default_sc = cfg.get("defaultScenario")
        scenario = default_sc if isinstance(default_sc, str) and default_sc.strip() else "normal"
    page = (args.page or "").strip() or None
    section = (args.section or "").strip() or None
    if section and not page:
        raise SystemExit("error: --section requires --page.")
    if page and "/" in page and not section:
        page, _, section = page.partition("/")
        page, section = page.strip() or None, section.strip() or None
    target_id = (args.target or "").strip() or None
    label = (args.label or "").strip() or None

    state: Dict[str, Any] = {}
    if page:
        state["page"] = page
        if section:
            state["section"] = section
        state["scenario"] = scenario
    anchor: Dict[str, Any] = {}
    if target_id:
        anchor["noteId"] = target_id
    if label or target_id:
        anchor["noteLabel"] = label or target_id
    scene = _catalog_scene(cfg, page, section)

    now = _utc_now_ms()
    note_id = _next_note_id(data)
    message: Dict[str, Any] = {
        "id": "msg-1",
        "author": by,
        "version": version,
        "text": text[:MAX_NOTE_TEXT],
        "createdAt": now,
        "updatedAt": now,
    }
    if status != "open":
        message["statusChange"] = status
    resolution: Optional[Dict[str, Any]] = None
    if status in ("resolved", "deferred"):
        resolution = {
            "summary": text[:MAX_NOTE_TEXT],
            "resolvedInVersion": version if status == "resolved" else None,
            "resolvedAt": now,
            "by": by,
        }
    note: Dict[str, Any] = {
        "id": note_id,
        "status": status,
        "createdAt": now,
        "updatedAt": now,
        "version": version,
        "scenario": scenario if page else "",
        "viewport": {},
        "scene": scene,
        "state": state,
        "anchor": anchor,
        "text": text[:MAX_NOTE_TEXT],
        "author": by,
        "messages": [message],
        "resolution": resolution,
    }
    data["notes"] = list(data.get("notes") or []) + [note]
    saved = save_feedback(target, data)
    created = next((n for n in saved["notes"] if n["id"] == note_id), note)
    print(f"created {created['id']} ({created['status']}, by {created['author']}, {created['version']})")
    if scene:
        print(f"  scene  : {scene}")
    if anchor:
        target_bits = [anchor.get("noteId") or "", anchor.get("noteLabel") or ""]
        print(f"  target : {' — '.join(b for b in target_bits if b)}")
    print(f"  note   : {created['text']}")
    print(f"  saved: {feedback_path(target)}")
    return 0


def _md_escape(value: Any) -> str:
    text = str(value if value is not None else "")
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    return text.replace("|", "\\|")


def _resolved_state_extra(resolved_state: Any) -> Dict[str, Any]:
    """Custom (non page/section) keys of a resolvedState record, if any."""
    if not isinstance(resolved_state, dict):
        return {}
    return {k: v for k, v in resolved_state.items() if k not in ("page", "section")}


def render_feedback_markdown(
    data: Dict[str, Any],
    notes: List[Dict[str, Any]],
    *,
    title: Optional[str] = None,
    status_filter: str = "all",
    version_filter: Optional[str] = None,
) -> str:
    """Render a structured Markdown report from a v2 feedback document."""
    project_id = data.get("projectId") or "project"
    heading = title or project_id
    all_notes = data.get("notes") or []
    counts = {s: 0 for s in STATUSES}
    for n in all_notes:
        st = str(n.get("status") or "open")
        counts[st] = counts.get(st, 0) + 1

    lines: List[str] = []
    lines.append(f"# Feedback — {heading}")
    lines.append("")
    lines.append(
        "> Generated by `protobench export-md`. This file is a rendering of `feedback.json` "
        "(the single source of truth) and is never stored automatically."
    )
    lines.append("")
    lines.append("## Summary")
    lines.append("")
    lines.append(f"- **Project:** `{project_id}`")
    lines.append(f"- **Updated:** {data.get('updatedAt') or '(unknown)'}")
    filt = f"status={status_filter}"
    if version_filter:
        filt += f", version={version_filter}"
    lines.append(f"- **Filter:** {filt}")
    lines.append(
        f"- **Counts:** open {counts.get('open', 0)} · resolved {counts.get('resolved', 0)} · "
        f"deferred {counts.get('deferred', 0)} · showing {len(notes)}"
    )
    lines.append("")

    if not notes:
        lines.append("_No notes match this filter._")
        lines.append("")
        return "\n".join(lines)

    for idx, n in enumerate(notes, 1):
        nid = n.get("id") or "(no id)"
        status = str(n.get("status") or "open")
        badge = {"open": "🔴 OPEN", "resolved": "🟢 RESOLVED", "deferred": "🟡 DEFERRED"}.get(
            status, f"⚪ {status.upper()}"
        )
        lines.append(f"## {idx}. `{nid}` — {badge}")
        lines.append("")
        lines.append(f"- **ID:** `{nid}`")
        lines.append(f"- **Status:** {badge} (raw: `{status}`)")
        v = n.get("version")
        sc = n.get("scenario")
        state = n.get("state") if isinstance(n.get("state"), dict) else {}
        scene = _note_scene_line(n)
        if scene:
            lines.append(f"- **Scene:** {scene}")
        meta_parts: List[str] = []
        if v:
            meta_parts.append(f"version `{v}`")
        if sc:
            meta_parts.append(f"scenario `{sc}`")
        if state.get("page"):
            meta_parts.append(f"page `{state.get('page')}`" + (f" / `{state.get('section')}`" if state.get("section") else ""))
        vp = n.get("viewport") if isinstance(n.get("viewport"), dict) else {}
        if vp:
            vp_bits: List[str] = []
            if vp.get("preset") or vp.get("id"):
                vp_bits.append(str(vp.get("preset") or vp.get("id")))
            if vp.get("width") and vp.get("height"):
                vp_bits.append(f"({vp['width']}x{vp['height']})")
            if vp_bits:
                meta_parts.append("viewport " + " ".join(vp_bits))
        if meta_parts:
            lines.append("- **Context:** " + " · ".join(meta_parts))
        created = n.get("createdAt")
        updated = n.get("updatedAt")
        if created or updated:
            lines.append(f"- **Timestamps:** created {created or '?'} · updated {updated or '?'}")
        lines.append("")

        anchor = n.get("anchor") if isinstance(n.get("anchor"), dict) else {}
        if anchor:
            lines.append("### Target")
            lines.append("")
            lines.append("| Field | Value |")
            lines.append("| --- | --- |")
            for key in ("noteId", "noteLabel", "tag", "role", "textSnippet"):
                value = anchor.get(key)
                if value not in (None, ""):
                    lines.append(f"| `{key}` | {_md_escape(value)} |")
            if anchor.get("x") is not None or anchor.get("y") is not None:
                lines.append(f"| `point` | x={anchor.get('x')} y={anchor.get('y')} |")
            if anchor.get("scroll"):
                lines.append(f"| `scroll` | {_md_escape(json.dumps(anchor.get('scroll'), ensure_ascii=False))} |")
            if anchor.get("path"):
                lines.append(f"| `path` | {_md_escape(json.dumps(anchor.get('path'), ensure_ascii=False))} |")
            lines.append("")

        rect = anchor.get("rect") if isinstance(anchor, dict) else None
        styles = anchor.get("styles") if isinstance(anchor, dict) else None
        state_anchors = anchor.get("stateAnchors") if isinstance(anchor, dict) else None
        if rect or styles or state_anchors:
            lines.append("### Visual context")
            lines.append("")
            if isinstance(rect, dict) and rect:
                lines.append(
                    "- **Box:** {w:.0f}×{h:.0f}px at ({x:.0f}, {y:.0f})".format(
                        w=float(rect.get("width", 0) or 0),
                        h=float(rect.get("height", 0) or 0),
                        x=float(rect.get("x", 0) or 0),
                        y=float(rect.get("y", 0) or 0),
                    )
                )
            if isinstance(styles, dict) and styles:
                priority = (
                    "fontSize",
                    "fontWeight",
                    "lineHeight",
                    "fontFamily",
                    "color",
                    "backgroundColor",
                    "padding",
                    "margin",
                    "border",
                    "borderRadius",
                    "boxShadow",
                    "display",
                    "position",
                    "gap",
                )
                style_bits = [
                    f"`{key}`: {styles[key]}"
                    for key in priority
                    if key in styles and styles.get(key) not in (None, "")
                ]
                if style_bits:
                    lines.append("- **Key styles:** " + "; ".join(style_bits))
                extra_keys = [k for k in styles.keys() if k not in priority]
                if extra_keys:
                    rest = {k: styles[k] for k in extra_keys}
                    lines.append(f"- **Other styles:** `{_md_escape(json.dumps(rest, ensure_ascii=False))}`")
            if isinstance(state_anchors, dict) and state_anchors:
                sa_bits: List[str] = []
                for key in ("openOverlays", "activeTabs", "custom", "dataState", "disabled"):
                    val = state_anchors.get(key)
                    if val in (None, [], {}, False, ""):
                        continue
                    if isinstance(val, (list, dict)):
                        val = json.dumps(val, ensure_ascii=False)
                    sa_bits.append(f"`{key}`: {val}")
                for key in ("ariaExpanded", "ariaSelected", "ariaPressed", "ariaCurrent", "ariaChecked"):
                    val = state_anchors.get(key)
                    if val is not None:
                        sa_bits.append(f"`{key}`: {val}")
                if sa_bits:
                    lines.append("- **State anchors:** " + "; ".join(sa_bits))
            lines.append("")

        lines.append("### Feedback")
        lines.append("")
        text = str(n.get("text") or "").strip()
        if text:
            for tline in text.split("\n"):
                lines.append(("> " + tline) if tline else ">")
        else:
            lines.append("_No feedback text recorded._")
        lines.append("")

        messages = _note_messages(n)
        if messages:
            lines.append(f"### Conversation ({len(messages)} message{'s' if len(messages) != 1 else ''})")
            lines.append("")
            for idx_msg, msg in enumerate(messages, 1):
                author = str(msg.get("author") or "user")
                title = f"{author} · {msg.get('version') or 'unversioned'}"
                if msg.get("statusChange"):
                    title += f" · status → {msg['statusChange']}"
                who = "Reviewer" if author == "user" else "Agent"
                lines.append(f"{idx_msg}. **{who}** ({title}) — `{msg.get('id') or '?'}` · {msg.get('createdAt') or ''}")
                body_text = str(msg.get("text") or "").strip()
                for mline in body_text.split("\n") if body_text else [""]:
                    lines.append(("   > " + mline) if mline else "   >")
            lines.append("")

        res = n.get("resolution")
        if isinstance(res, dict) and res:
            by = str(res.get("by") or "agent").capitalize()
            lines.append(f"### {by} resolution")
            lines.append("")
            lines.append(f"- **Summary:** {res.get('summary') or '(none)'}")
            lines.append(f"- **Resolved in version:** {res.get('resolvedInVersion') or '(not tied to a version)'}")
            lines.append(f"- **Resolved at:** {res.get('resolvedAt') or '(unknown)'}")
            lines.append(f"- **By:** {by}")
            resolved_state = res.get("resolvedState")
            if isinstance(resolved_state, dict) and resolved_state.get("page"):
                route = str(resolved_state.get("page"))
                if resolved_state.get("section"):
                    route += f"/{resolved_state['section']}"
                lines.append(f"- **Resolved route:** `{_md_escape(route)}` (moved to `{route}`)")
            state_extra = _resolved_state_extra(resolved_state)
            if state_extra:
                extra_text = json.dumps(state_extra, ensure_ascii=False, sort_keys=True)
                lines.append(f"- **Resolved state:** `{_md_escape(extra_text)}`")
            lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def cmd_export_md(args: argparse.Namespace) -> int:
    target = Path(args.dir).expanduser().resolve()
    if not target.is_dir():
        raise SystemExit(f"error: '{target}' is not a directory")
    cfg: Dict[str, Any] = {}
    try:
        cfg = load_config(target)
    except Exception:
        cfg = {}
    project_id = _project_id(cfg, target)
    data = load_feedback(target, project_id)
    notes = _filter_notes(data, args.status, args.version)
    md = render_feedback_markdown(
        data,
        notes,
        title=cfg.get("title"),
        status_filter=args.status,
        version_filter=args.version,
    )
    out = args.out or "-"
    if out == "-":
        sys.stdout.write(md)
        return 0
    dest = Path(out).expanduser()
    if not dest.is_absolute():
        dest = Path.cwd() / dest
    _atomic_write_text(dest, md)
    print(f"wrote {dest} ({len(notes)} notes)")
    return 0


# ---------------------------------------------------------------------------
# Command: handoff
# ---------------------------------------------------------------------------


def _handoff_oneline(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value if value is not None else "")).strip()


def _handoff_resolved_state(res: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Compact projection of ``resolution.resolvedState`` for handoff output.

    Keeps the full sanitized state (page/section + any custom interactive
    keys such as drawerOpen / selectedId / filter), with long string values
    flattened to a single bounded line.
    """
    raw = res.get("resolvedState") if isinstance(res, dict) else None
    if not isinstance(raw, dict):
        return None
    cleaned = _clean_plain(raw)
    if not isinstance(cleaned, dict) or not cleaned:
        return None
    out: Dict[str, Any] = {}
    for key, value in cleaned.items():
        if isinstance(value, str):
            out[key] = _handoff_oneline(value)[:300]
        else:
            out[key] = value
    return out


def _handoff_digest_status(cfg: Dict[str, Any], workbench_dir: Path, version: Dict[str, Any]) -> str:
    """Return ``ok``, ``drift`` or ``unhashed`` for one version."""
    recorded = version.get("digest")
    if not isinstance(recorded, str) or not recorded.strip():
        return "unhashed"
    try:
        computed, _files = compute_version_digest(workbench_dir, version)
    except (FileNotFoundError, UnicodeDecodeError, OSError):
        return "drift"
    return "ok" if computed == recorded.strip().lower() else "drift"


def _handoff_note_ref(note: Dict[str, Any]) -> Dict[str, Any]:
    """Compact, stable projection of a feedback note for handoff output."""
    anchor = note.get("anchor") if isinstance(note.get("anchor"), dict) else {}
    res = note.get("resolution") if isinstance(note.get("resolution"), dict) else {}
    resolved_state = _handoff_resolved_state(res)
    messages: List[Dict[str, Any]] = []
    for msg in _note_messages(note):
        item: Dict[str, Any] = {
            "id": str(msg.get("id") or ""),
            "author": str(msg.get("author") or "user"),
            "version": msg.get("version"),
            "text": _handoff_oneline(msg.get("text")),
        }
        if msg.get("statusChange"):
            item["statusChange"] = str(msg["statusChange"])
        messages.append(item)
    return {
        "id": str(note.get("id") or ""),
        "status": str(note.get("status") or "open"),
        "author": str(note.get("author") or (messages[0]["author"] if messages else "user")),
        "version": str(note.get("version") or ""),
        "scenario": str(note.get("scenario") or ""),
        "scene": _handoff_oneline(note.get("scene")) or _handoff_oneline(_note_scene_line(note)),
        "target": str(anchor.get("noteLabel") or anchor.get("noteId") or anchor.get("textSnippet") or ""),
        "text": _note_text_oneline(note),
        "messages": messages,
        "resolution": {
            "summary": _handoff_oneline(res.get("summary")),
            "resolvedInVersion": res.get("resolvedInVersion"),
            "by": res.get("by"),
            **({"resolvedState": resolved_state} if resolved_state else {}),
        } if res else None,
    }


def _handoff_conversation_lines(n: Dict[str, Any], indent: str = "  ") -> List[str]:
    """Render a note's multi-round conversation as compact Markdown bullets."""
    msgs = n.get("messages") or []
    if len(msgs) <= 1:
        return []
    out: List[str] = []
    for msg in msgs[1:]:
        tag = f"[{_message_headline(msg)}]"
        out.append(f"{indent}- {tag} {msg.get('text') or ''}".rstrip())
    return out


def _handoff_display_rel(path: Path, base: Path) -> str:
    """POSIX-style relative path, safe for Markdown links."""
    try:
        rel = os.path.relpath(str(path), str(base))
    except ValueError:
        return path.as_posix()
    rel = rel.replace("\\", "/")
    return rel if rel.startswith(".") else "./" + rel


def render_handoff_md(packet: Dict[str, Any], workbench_arg: Any) -> str:
    """Render the final UI handoff decision packet as Markdown."""
    title = packet.get("title") or packet.get("projectId") or "protobench"
    workbench_arg = str(workbench_arg)
    approved = packet.get("approvedVersion") or ""
    label = packet.get("approvedLabel") or approved
    counts = packet.get("counts") or {}
    lines: List[str] = [f"# UI Handoff — {title} ({approved})", ""]
    lines.extend(["## Decision Summary", "", "| Field | Value |", "| --- | --- |"])
    lines.append(f"| Project ID | `{_md_escape(packet.get('projectId') or '')}` |")
    lines.append(f"| Approved version | {_md_escape(label)} |")
    lines.append(f"| Entry HTML | `{_md_escape(packet.get('approvedEntry') or '')}` |")
    lines.append(f"| Digest status | `{_md_escape(packet.get('digestStatus') or 'unhashed')}` |")
    lines.append(f"| Versions explored | {_md_escape(' → '.join(packet.get('versions') or []))} |")
    refs = packet.get("specRefs") or []
    spec_text = ", ".join(f"`{_md_escape(r)}`" for r in refs) if refs else "(none configured)"
    lines.append(f"| Linked spec docs | {spec_text} |")
    lines.append(f"| Generated | {_md_escape(packet.get('generatedAt') or '')} |")
    lines.append(
        f"| Note counts | open {counts.get('open', 0)} · resolved {counts.get('resolved', 0)} · "
        f"deferred {counts.get('deferred', 0)} |"
    )
    lines.append("")

    open_notes = packet.get("open") or []
    if open_notes:
        lines.append("## Unresolved Open Notes")
        lines.append("")
        lines.append(
            f"> WARNING: {len(open_notes)} open note(s) remain unresolved in feedback.json. "
            "Resolve or explicitly defer them before declaring the handoff final."
        )
        lines.append("")
        for n in open_notes:
            target = f" — {n.get('target')}" if n.get("target") else ""
            lines.append(
                f"- **{n.get('id')}** (`{n.get('version')}` · {n.get('scene') or 'unknown scene'}{target}): "
                f"{n.get('text') or '(no text)'}"
            )
            lines.extend(_handoff_conversation_lines(n))
        lines.append("")

    lines.append("## Adopted Design Decisions (`resolved`)")
    lines.append("")
    resolved = packet.get("resolved") or []
    if not resolved:
        lines.append("_No resolved notes recorded._")
    for n in resolved:
        res = n.get("resolution") or {}
        target = f" — {n['target']}" if n.get("target") else ""
        lines.append(f"### {n.get('id')}{target}")
        lines.append("")
        lines.append(f"- **Target / scene:** {n.get('scene') or 'unknown scene'}{target}")
        lines.append(f"- **Original feedback:** {n.get('text') or '(no text)'}")
        lines.append(f"- **Resolution version:** `{res.get('resolvedInVersion') or 'n/a'}`")
        lines.append(f"- **Author:** {res.get('by') or 'unknown'}")
        lines.append(f"- **Agent resolution:** {res.get('summary') or '(no summary)'}")
        convo = _handoff_conversation_lines(n)
        if convo:
            lines.append("- **Conversation:**")
            lines.extend(convo)
        resolved_state = res.get("resolvedState")
        if isinstance(resolved_state, dict) and resolved_state.get("page"):
            route = str(resolved_state.get("page"))
            if resolved_state.get("section"):
                route += f"/{resolved_state['section']}"
            lines.append(f"- **Resolved route:** `{_md_escape(route)}`")
        state_extra = _resolved_state_extra(resolved_state)
        if state_extra:
            extra_text = json.dumps(state_extra, ensure_ascii=False, sort_keys=True)
            lines.append(f"- **Resolved state:** `{_md_escape(extra_text)}`")
        lines.append("")

    lines.append("## Deferred Backlog (`deferred`)")
    lines.append("")
    deferred = packet.get("deferred") or []
    if not deferred:
        lines.append("_No deferred items._")
    for n in deferred:
        res = n.get("resolution") or {}
        rationale = res.get("summary") or "deferred (no rationale recorded)"
        target = f" — {n['target']}" if n.get("target") else ""
        lines.append(
            f"- [ ] **{n.get('id')}**{target} (`{n.get('version')}`): {n.get('text') or '(no text)'}"
        )
        lines.append(f"  - Rationale: {rationale}")
        lines.extend(_handoff_conversation_lines(n))
        lines.append(f"  - Do not implement in this milestone; carry into the next milestone backlog.")
    lines.append("")

    shots = packet.get("screenshots") or []
    if shots:
        lines.append("## Approved Reference Screenshots")
        lines.append("")
        for shot in shots:
            label_text = f"{shot.get('page') or 'page'}" + (f" / {shot['section']}" if shot.get("section") else "")
            lines.append(
                f"- [{label_text} — {shot.get('viewport')}]({shot.get('path')}) "
                f"(page `{shot.get('page') or '-'}`, viewport `{shot.get('viewport')}`)"
            )
        lines.append("")

    lines.append("## Implementation & Cleanup Checklist")
    lines.append("")
    lines.append(
        f"- [ ] Sync linked project docs (`specRefs` or PRD/design specs) once against `{approved}` "
        "and move deferred items to project backlog."
    )
    lines.append(
        f"- [ ] Keep `{workbench_arg}` intact during production coding so implementers can reference "
        f"`{packet.get('approvedEntry') or approved}`."
    )
    lines.append(
        f"- [ ] Verify the running production UI against `{approved}` (apply minor visual/copy tweaks "
        "directly in production code; only open a new scoped prototype if hitting a structural layout fork)."
    )
    lines.append(
        f"- [ ] After production verification passes, clean up: `protobench clean <dir> --dry-run` → "
        f"`protobench clean <dir> --yes`."
    )
    lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def cmd_handoff(args: argparse.Namespace) -> int:
    target = Path(args.dir).expanduser().resolve()
    if not target.is_dir():
        raise SystemExit(f"error: '{target}' is not a directory")
    cfg_p = config_path(target)
    if not cfg_p.is_file():
        raise SystemExit(f"error: '{target}' is not a valid protobench workbench (missing protobench.config.js)")
    original_text = cfg_p.read_text(encoding="utf-8-sig")
    try:
        cfg = parse_config_text(original_text)
    except Exception as exc:
        raise SystemExit(f"error: invalid protobench.config.js in '{target}': {exc}")

    versions = _version_entries(cfg)
    if not versions:
        raise SystemExit(f"error: no versions found in {cfg_p}")
    by_id = {v["id"]: v for v in versions}
    version_ids = [v["id"] for v in versions]

    approved_id = args.approved
    if approved_id:
        if approved_id not in by_id:
            raise SystemExit(
                f"error: approved version '{approved_id}' not found in protobench.config.js "
                f"(available: {', '.join(version_ids)})"
            )
    else:
        configured = cfg.get("approvedVersion")
        if isinstance(configured, str) and configured in by_id:
            approved_id = configured
        else:
            approved_id = version_ids[-1]
    approved_version = by_id[approved_id]
    digest_status = _handoff_digest_status(cfg, target, approved_version)

    if args.write_config:
        cfg["approvedVersion"] = approved_id
        _atomic_write_text(cfg_p, ser_config(cfg, existing_text=original_text))

    project_id = _project_id(cfg, target)
    feedback = load_feedback(target, project_id)
    open_notes: List[Dict[str, Any]] = []
    resolved_notes: List[Dict[str, Any]] = []
    deferred_notes: List[Dict[str, Any]] = []
    for note in feedback.get("notes") or []:
        ref = _handoff_note_ref(note)
        if ref["status"] == "resolved":
            resolved_notes.append(ref)
        elif ref["status"] == "deferred":
            deferred_notes.append(ref)
        else:
            open_notes.append(ref)

    raw_refs = cfg.get("specRefs")
    spec_refs: List[str] = []
    if isinstance(raw_refs, list):
        for ref in raw_refs:
            if isinstance(ref, str) and ref.strip():
                spec_refs.append(ref.strip())

    out_arg = args.out
    out_file: Optional[Path] = None
    if out_arg and out_arg != "-":
        out_file = Path(out_arg).expanduser()
        if not out_file.is_absolute():
            out_file = Path.cwd() / out_file
        out_file = out_file.resolve()

    screenshots: List[Dict[str, Any]] = []
    if args.screenshots:
        if getattr(args, "browser", None) is None:
            args.browser = discover_browser(None)
        if getattr(args, "wait_ms", None) is None:
            args.wait_ms = 350
        if getattr(args, "timeout", None) is None:
            args.timeout = 20.0
        if args.screenshots_dir:
            shot_dir = Path(args.screenshots_dir).expanduser()
            if not shot_dir.is_absolute():
                shot_dir = Path.cwd() / shot_dir
            shot_dir = shot_dir.resolve()
        elif out_file is not None:
            shot_dir = out_file.parent / f"{_slugify(project_id)}-handoff-{approved_id}"
        else:
            shot_dir = target / "_screenshots" / f"handoff-{approved_id}"
        shot_args = argparse.Namespace(
            dir=str(target), versions=approved_id, scenarios="first", pages="all",
            viewports=args.viewports or "1440x900", out=str(shot_dir),
            browser=args.browser, wait_ms=args.wait_ms, timeout=args.timeout, fail_on_error=True,
        )
        rc = cmd_screenshot(shot_args)
        if rc != 0:
            raise SystemExit(f"error: screenshot capture failed for {approved_id} (exit {rc})")
        report_path = shot_dir / "report.json"
        if report_path.is_file():
            report = json.loads(report_path.read_text(encoding="utf-8"))
            base_dir = out_file.parent if out_file is not None else target
            for cap in report.get("captures") or []:
                if str(cap.get("status")) == "error":
                    raise SystemExit(f"error: screenshot capture failed: {cap.get('error') or cap.get('path')}")
                png = Path(str(cap.get("file") or (shot_dir / str(cap.get("path") or ""))))
                screenshots.append({
                    "path": _handoff_display_rel(png, base_dir),
                    "file": str(png),
                    "page": cap.get("page") or "",
                    "section": cap.get("section") or "",
                    "viewport": f"{cap.get('viewport', {}).get('width')}x{cap.get('viewport', {}).get('height')}",
                    "scenario": cap.get("scenario") or "",
                    "status": cap.get("status") or "",
                })
        else:
            for png in sorted(shot_dir.rglob("*.png")):
                screenshots.append({
                    "path": _handoff_display_rel(png, out_file.parent if out_file is not None else target),
                    "file": str(png), "page": "", "section": "", "viewport": "", "scenario": "",
                })

    generated_at = _utc_now_ms()
    counts = {"open": len(open_notes), "resolved": len(resolved_notes), "deferred": len(deferred_notes)}
    approved_label = str(approved_version.get("label") or approved_version.get("name") or approved_id)
    if approved_label.startswith(f"{approved_id} —") and approved_version.get("name"):
        approved_label = f"{approved_id} — {approved_version.get('name')}"
    # Prefer a localized label when config supplies one; config.title is always present.
    title = str(cfg.get("title") or project_id)
    approved_entry = version_entry_file(approved_version)
    packet: Dict[str, Any] = {
        "projectId": project_id,
        "title": title,
        "approvedVersion": approved_id,
        "approvedLabel": approved_label,
        "approvedEntry": approved_entry,
        "digestStatus": digest_status,
        "versions": version_ids,
        "specRefs": spec_refs,
        "counts": counts,
        "open": open_notes,
        "resolved": resolved_notes,
        "deferred": deferred_notes,
        "screenshots": screenshots,
        "generatedAt": generated_at,
    }
    md = render_handoff_md(packet, args.dir)
    if args.json:
        payload = json.dumps(packet, ensure_ascii=False, indent=2) + "\n"
        if out_file is not None:
            _atomic_write_text(out_file, payload)
            print(f"wrote {out_file} (JSON handoff)")
        else:
            sys.stdout.write(payload)
        return 0
    if out_file is None:
        sys.stdout.write(md)
        return 0
    _atomic_write_text(out_file, md)
    print(f"wrote {out_file} ({len(open_notes)} open, {len(resolved_notes)} resolved, {len(deferred_notes)} deferred)")
    try:
        out_file.relative_to(target)
        print(f"warning: {out_file} is inside {target}; `protobench clean` will remove it with the workbench.")
    except ValueError:
        pass
    return 0


# ---------------------------------------------------------------------------
# Command: digest
# ---------------------------------------------------------------------------


def cmd_digest(args: argparse.Namespace) -> int:
    target = Path(args.dir).expanduser().resolve()
    if not target.is_dir():
        raise SystemExit(f"error: '{target}' is not a directory")
    cfg = load_config(target)
    entries = compute_all_digests(cfg, target)
    if args.version:
        entries = [e for e in entries if e["id"] == args.version]
        if not entries:
            raise SystemExit(f"error: version '{args.version}' not found in protobench.config.js")
    for e in entries:
        if e["ok"]:
            recorded = e["recorded"]
            if not recorded:
                state = "(no digest recorded)"
            elif recorded == e["digest"]:
                state = "match"
            else:
                state = "DRIFT"
            print(f"{e['id']}: {e['digest']}    {state}")
        else:
            print(f"{e['id']}: ERROR {e.get('error')}")
    if args.write:
        versions = _version_entries(cfg)
        by_id = {v["id"]: v for v in versions}
        wrote = 0
        for e in entries:
            v = by_id.get(e["id"])
            if v is None:
                continue
            if e["ok"]:
                v["digest"] = e["digest"]
                wrote += 1
            else:
                print(f"skipped {e['id']}: {e.get('error')}")
        cfg["versions"] = versions
        cfg_p = config_path(target)
        try:
            existing_text = cfg_p.read_text(encoding="utf-8-sig")
        except OSError:
            existing_text = None
        _atomic_write_text(cfg_p, ser_config(cfg, existing_text=existing_text))
        print(f"updated protobench.config.js ({wrote} digest(s) written)")
    return 0 if all(e["ok"] for e in entries) else 1


# ---------------------------------------------------------------------------
# Pure-Python RFC 6455 WebSocket client (stdlib only) for CDP
# ---------------------------------------------------------------------------


class WebSocketError(Exception):
    pass


class _CDPClient:
    """Minimal RFC 6455 client over a plain TCP socket, for the Chrome DevTools Protocol.

    Supports:
      * masked client frames (required by RFC 6455)
      * server frames with 7-bit, 16-bit (126) and 64-bit (127) payload lengths
      * fragmented messages (FIN=0 continuation frames)
      * automatic Ping -> Pong replies
      * large text frames (multi-MB screenshot base64)
    """

    _GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"

    def __init__(self, ws_url: str, timeout: float = 20.0) -> None:
        self.ws_url = ws_url
        self.timeout = timeout
        self.sock: Optional[socket.socket] = None
        self._buffer = bytearray()
        self._next_id = 0

    # -- connection --------------------------------------------------------
    def connect(self) -> "_CDPClient":
        parsed = urllib.parse.urlsplit(self.ws_url)
        host = parsed.hostname or "127.0.0.1"
        port = parsed.port or 80
        path = parsed.path or "/"
        if parsed.query:
            path += "?" + parsed.query
        raw = socket.create_connection((host, port), timeout=self.timeout)
        raw.settimeout(self.timeout)
        try:
            key = base64.b64encode(os.urandom(16)).decode("ascii")
            headers = (
                f"GET {path} HTTP/1.1\r\n"
                f"Host: {host}:{port}\r\n"
                "Upgrade: websocket\r\n"
                "Connection: Upgrade\r\n"
                f"Sec-WebSocket-Key: {key}\r\n"
                "Sec-WebSocket-Version: 13\r\n"
                "\r\n"
            ).encode("ascii")
            raw.sendall(headers)
            buf = bytearray()
            while b"\r\n\r\n" not in buf:
                chunk = raw.recv(4096)
                if not chunk:
                    raise WebSocketError("connection closed during websocket handshake")
                buf.extend(chunk)
                if len(buf) > 65536:
                    raise WebSocketError("oversized handshake response")
            head, remainder = bytes(buf).split(b"\r\n\r\n", 1)
            status_line = head.split(b"\r\n", 1)[0].decode("latin-1", errors="replace")
            if "101" not in status_line:
                raise WebSocketError(f"websocket handshake failed: {status_line}")
            hdrs: Dict[str, str] = {}
            for line in head.split(b"\r\n")[1:]:
                if b":" in line:
                    k, v = line.split(b":", 1)
                    hdrs[k.strip().lower().decode("latin-1")] = v.strip().decode("latin-1")
            expect = base64.b64encode(
                hashlib.sha1((key + self._GUID).encode("ascii")).digest()
            ).decode("ascii")
            if hdrs.get("sec-websocket-accept", "") != expect:
                raise WebSocketError("websocket accept mismatch")
            self._buffer = bytearray(remainder)
            self.sock = raw
        except BaseException:
            try:
                raw.close()
            except Exception:
                pass
            raise
        return self

    def close(self) -> None:
        sock = self.sock
        self.sock = None
        if sock is None:
            return
        try:
            self._send_frame(0x8, b"")
        except Exception:
            pass
        try:
            sock.close()
        except Exception:
            pass

    def _set_timeout(self, value: Optional[float]) -> Optional[float]:
        if self.sock is None:
            return None
        try:
            prev = self.sock.gettimeout()
            self.sock.settimeout(value)
            return prev
        except OSError:
            return None

    # -- low-level framing -------------------------------------------------
    def _send_frame(self, opcode: int, payload: bytes) -> None:
        sock = self.sock
        if sock is None:
            raise WebSocketError("websocket is not connected")
        header = bytearray()
        header.append(0x80 | (opcode & 0x0F))
        length = len(payload)
        if length < 126:
            header.append(0x80 | length)
        elif length < 65536:
            header.append(0x80 | 126)
            header += struct.pack("!H", length)
        else:
            header.append(0x80 | 127)
            header += struct.pack("!Q", length)
        mask = os.urandom(4)
        header += mask
        masked = bytearray(payload)
        for i in range(length):
            masked[i] ^= mask[i & 3]
        sock.sendall(bytes(header) + bytes(masked))

    def _recv_exact(self, n: int) -> bytes:
        sock = self.sock
        if sock is None:
            raise WebSocketError("websocket is not connected")
        while len(self._buffer) < n:
            want = max(65536, n - len(self._buffer))
            chunk = sock.recv(min(want, 4 * 1024 * 1024) if want else 65536)
            if not chunk:
                raise WebSocketError("websocket closed by peer")
            self._buffer.extend(chunk)
        out = bytes(self._buffer[:n])
        del self._buffer[:n]
        return out

    def _recv_frame(self) -> Tuple[int, bool, bytes]:
        b1, b2 = self._recv_exact(2)
        fin = bool(b1 & 0x80)
        opcode = b1 & 0x0F
        masked = bool(b2 & 0x80)
        length = b2 & 0x7F
        if length == 126:
            length = struct.unpack("!H", self._recv_exact(2))[0]
        elif length == 127:
            length = struct.unpack("!Q", self._recv_exact(8))[0]
        mask = self._recv_exact(4) if masked else b""
        payload = self._recv_exact(length) if length else b""
        if masked:
            payload = bytes(payload[i] ^ mask[i & 3] for i in range(length))
        return opcode, fin, payload

    def recv_message(self) -> str:
        """Read the next complete text message; control frames handled inline."""
        fragments: List[bytes] = []
        while True:
            opcode, fin, payload = self._recv_frame()
            if opcode == 0x8:  # close
                raise WebSocketError("websocket closed by peer")
            if opcode == 0x9:  # ping -> pong
                self._send_frame(0xA, payload)
                continue
            if opcode == 0xA:  # pong
                continue
            if opcode in (0x1, 0x2, 0x0):  # text, binary, continuation
                fragments.append(payload)
                if fin:
                    return b"".join(fragments).decode("utf-8", errors="replace")
                continue
            # Unknown opcode: ignore.

    def send_json(self, obj: Dict[str, Any]) -> None:
        self._send_frame(0x1, json.dumps(obj, ensure_ascii=False).encode("utf-8"))

    # -- CDP request/response ---------------------------------------------
    def call(
        self,
        method: str,
        params: Optional[Dict[str, Any]] = None,
        timeout: Optional[float] = None,
        on_event: Optional[Any] = None,
    ) -> Dict[str, Any]:
        """Send a CDP command and wait for its matching response.

        Interleaved CDP events are forwarded to ``on_event`` when provided.
        """
        self._next_id += 1
        msg_id = self._next_id
        payload: Dict[str, Any] = {"id": msg_id, "method": method}
        if params:
            payload["params"] = params
        self.send_json(payload)
        prev_timeout = self._set_timeout(timeout) if timeout is not None else None
        try:
            while True:
                raw = self.recv_message()
                try:
                    msg = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                if msg.get("id") == msg_id:
                    if "error" in msg:
                        raise WebSocketError(f"CDP {method} failed: {msg['error']}")
                    return msg.get("result") or {}
                if "method" in msg and on_event is not None:
                    try:
                        on_event(msg)
                    except Exception:
                        pass
        finally:
            if prev_timeout is not None:
                self._set_timeout(prev_timeout)

    def drain_events(self, duration: float) -> List[Dict[str, Any]]:
        """Read available messages for up to ``duration`` seconds."""
        events: List[Dict[str, Any]] = []
        deadline = time.time() + duration
        while time.time() < deadline:
            remaining = max(0.001, deadline - time.time())
            try:
                self._set_timeout(min(remaining, 0.2))
                raw = self.recv_message()
            except (socket.timeout, TimeoutError):
                continue
            except WebSocketError:
                break
            try:
                msg = json.loads(raw)
            except json.JSONDecodeError:
                continue
            if "method" in msg:
                events.append(msg)
        return events


def _http_json(url: str, timeout: float = 5.0) -> Any:
    req = urllib.request.Request(url, headers={"Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


# ---------------------------------------------------------------------------
# Browser discovery + headless launch
# ---------------------------------------------------------------------------


def _windows_app_paths() -> List[str]:
    found: List[str] = []
    try:
        import winreg  # type: ignore
    except Exception:
        return found
    sub_keys = [
        r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\msedge.exe",
        r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\chrome.exe",
        r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\chromium.exe",
        r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\brave.exe",
    ]
    for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for key_path in sub_keys:
            try:
                with winreg.OpenKey(root, key_path) as key:
                    value, _ = winreg.QueryValueEx(key, "")
                    if value and Path(value).is_file():
                        found.append(value)
            except OSError:
                continue
    return found


def _browser_candidates() -> List[str]:
    candidates: List[str] = []
    if sys.platform == "win32":
        for name in ("msedge", "chrome", "chromium", "brave", "chromium-browser"):
            p = shutil.which(name)
            if p:
                candidates.append(p)
        roots = [
            os.environ.get("ProgramFiles", r"C:\Program Files"),
            os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
            os.environ.get("LOCALAPPDATA", ""),
        ]
        rels = [
            r"Microsoft\Edge\Application\msedge.exe",
            r"Google\Chrome\Application\chrome.exe",
            r"Chromium\Application\chrome.exe",
            r"BraveSoftware\Brave-Browser\Application\brave.exe",
            r"Microsoft\Edge Beta\Application\msedge.exe",
            r"Google\Chrome Beta\Application\chrome.exe",
            r"Google\Chrome SxS\Application\chrome.exe",
        ]
        for root in roots:
            if not root:
                continue
            for rel in rels:
                candidates.append(os.path.join(root, rel))
        candidates.extend(_windows_app_paths())
    elif sys.platform == "darwin":
        candidates.extend(
            [
                "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
                "/Applications/Chromium.app/Contents/MacOS/Chromium",
                "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser",
                os.path.expanduser("~/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
                os.path.expanduser("~/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"),
            ]
        )
        for name in ("google-chrome", "chromium", "microsoft-edge", "chrome"):
            p = shutil.which(name)
            if p:
                candidates.append(p)
    else:
        for name in (
            "google-chrome",
            "google-chrome-stable",
            "chromium",
            "chromium-browser",
            "microsoft-edge",
            "microsoft-edge-stable",
            "brave-browser",
        ):
            p = shutil.which(name)
            if p:
                candidates.append(p)
    return candidates


def discover_browser(explicit: Optional[str] = None) -> str:
    """Find a Chromium-based browser executable (Edge / Chrome / Chromium / Brave)."""
    if explicit:
        p = Path(explicit).expanduser()
        if p.is_file():
            return str(p)
        found = shutil.which(explicit)
        if found:
            return found
        raise SystemExit(f"error: browser not found at '{explicit}'")
    env_browser = os.environ.get("PROTOBENCH_BROWSER")
    if env_browser:
        p = Path(env_browser).expanduser()
        if p.is_file():
            return str(p)
        found = shutil.which(env_browser)
        if found:
            return found
        sys.stderr.write(
            f"warning: PROTOBENCH_BROWSER='{env_browser}' not found; auto-discovering browser\n"
        )
    for c in _browser_candidates():
        if c and Path(c).is_file():
            return c
    raise SystemExit(
        "error: no Chromium-based browser (Edge / Chrome / Chromium) found.\n"
        "       Install one, pass --browser <path>, or set PROTOBENCH_BROWSER=<path>."
    )


# Chromium features disabled on Windows. On a fresh Windows profile Chromium
# probes the Windows credential provider with a blank password (LogonUser),
# which logs Security Event 4625 (failed logon) and, on hosts with an account
# lockout threshold, can lock the signed-in account (Event 4740). Upstream:
# Chromium #541310282 / #562403601. Both features are optional autofill UX and
# irrelevant to headless screenshots, so they are turned off on win32 only.
_WIN_DISABLE_FEATURES = ("AutofillAiWalletPrivatePasses", "AutofillAmbientAutofill")


def _merge_disable_features(flags: List[str], features: Sequence[str]) -> List[str]:
    """Merge ``features`` into an existing ``--disable-features=...`` flag.

    Chromium honours only the last ``--disable-features`` switch on the
    command line, so appending a second one would silently drop every feature
    the caller already disabled. Instead this merges and de-duplicates into
    the existing flag (preserving its order and original spelling), or appends
    a new ``--disable-features=<csv>`` flag when none is present.
    """
    wanted: List[str] = []
    for feat in features:
        name = str(feat).strip()
        if name and name not in wanted:
            wanted.append(name)
    if not wanted:
        return list(flags)
    merged = list(flags)
    prefix = "--disable-features="
    index: Optional[int] = None
    for i, flag in enumerate(merged):
        if flag.startswith(prefix):
            index = i
    if index is None:
        merged.append(prefix + ",".join(wanted))
        return merged
    existing = [tok.strip() for tok in merged[index][len(prefix):].split(",") if tok.strip()]
    for name in wanted:
        if name not in existing:
            existing.append(name)
    merged[index] = prefix + ",".join(existing)
    return merged


def _headless_launch_flags() -> List[str]:
    """Extra Chromium flags for headless launches (Linux CI and Windows).

    Linux CI: GitHub Actions runners and Docker containers run as root
    (``geteuid()==0``) or with user namespaces disabled, where Chromium's
    SUID/namespace sandbox aborts before printing the DevTools banner. Add
    ``--no-sandbox`` there (and whenever ``PROTOBENCH_NO_SANDBOX`` is set).

    Windows: fresh-profile launches can make Chromium probe a credential
    provider with a blank password (LogonUser), producing Security Event 4625
    and risking account lockout (Event 4740) on hosts with a lockout threshold;
    see Chromium #541310282 / #562403601. Disable the two autofill features
    responsible via ``--disable-features`` (merged, never overwriting any
    existing value). macOS gets no extra flags.
    """
    flags: List[str] = []
    if sys.platform.startswith("linux"):
        is_root = False
        try:
            is_root = os.geteuid() == 0  # type: ignore[attr-defined]
        except (AttributeError, OSError):
            is_root = False
        if is_root or os.environ.get("PROTOBENCH_NO_SANDBOX") or os.environ.get("CI"):
            flags.append("--no-sandbox")
    if sys.platform == "win32":
        flags = _merge_disable_features(flags, _WIN_DISABLE_FEATURES)
    return flags


def _launch_headless_browser(
    browser_path: str,
    profile_dir: Path,
) -> Tuple[subprocess.Popen, int]:
    """Launch the browser headless with a DevTools port; returns (proc, port).

    Reads the stderr line ``DevTools listening on ws://127.0.0.1:<port>/...``
    from a background thread (no port race), with a ``DevToolsActivePort``
    file fallback.
    """
    args = [
        browser_path,
        "--headless=new",
        *_headless_launch_flags(),
        "--remote-debugging-port=0",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-gpu",
        "--disable-background-networking",
        "--disable-extensions",
        "--disable-component-update",
        "--disable-sync",
        "--disable-default-apps",
        "--mute-audio",
        "--hide-scrollbars",
        f"--user-data-dir={profile_dir}",
        "--window-size=1440,900",
        "about:blank",
    ]
    popen_kwargs: Dict[str, Any] = {
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.PIPE,
        "stdin": subprocess.DEVNULL,
    }
    if sys.platform == "win32":
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(
            subprocess, "CREATE_NEW_PROCESS_GROUP", 0
        )
        popen_kwargs["creationflags"] = creationflags
    proc = subprocess.Popen(args, **popen_kwargs)  # type: ignore[arg-type]

    port_holder: Dict[str, Any] = {"port": None}
    found_event = threading.Event()
    stderr_lines: List[str] = []

    def _reader() -> None:
        try:
            stream = proc.stderr
            if stream is None:
                return
            for raw_line in iter(stream.readline, b""):
                line = raw_line.decode("utf-8", errors="replace").strip()
                stderr_lines.append(line)
                m = re.search(r"DevTools listening on ws://[^:]+:(\d+)", line)
                if m:
                    port_holder["port"] = int(m.group(1))
                    found_event.set()
                    break
                if len(stderr_lines) > 400:
                    stderr_lines.pop(0)
        except Exception:
            pass

    threading.Thread(target=_reader, daemon=True).start()

    deadline = time.time() + 25.0
    port: Optional[int] = None
    while time.time() < deadline:
        if found_event.wait(0.05):
            port = port_holder["port"]
            break
        active = profile_dir / "DevToolsActivePort"
        if active.is_file():
            try:
                lines = active.read_text(encoding="utf-8", errors="ignore").splitlines()
                if lines and lines[0].strip().isdigit():
                    port = int(lines[0].strip())
                    break
            except OSError:
                pass
        if proc.poll() is not None:
            # Process exited before reporting a port; try the file one last time.
            break
    if port is None:
        try:
            proc.kill()
        except Exception:
            pass
        _kill_process_tree(proc)
        tail = "\n".join(stderr_lines[-15:])
        raise SystemExit(
            "error: browser did not report a DevTools port within 25s.\n"
            + (f"       stderr tail:\n{tail}" if tail else "")
        )
    return proc, port


def _kill_process_tree(proc: Optional[subprocess.Popen]) -> None:
    """Best-effort Windows process-tree kill so child GPU/renderer processes never leak."""
    if proc is None or os.name != "nt":
        return
    try:
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=5,
        )
    except Exception:
        pass


def _terminate_browser(proc: Optional[subprocess.Popen]) -> None:
    if proc is None:
        return
    try:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                try:
                    proc.wait(timeout=5)
                except Exception:
                    pass
    except Exception:
        pass
    # On Windows the browser root often exits while its renderer/GPU/crashpad
    # children keep running (and hold the profile directory open); kill the tree.
    if os.name == "nt":
        _kill_process_tree(proc)
    try:
        if proc.stderr:
            proc.stderr.close()
    except Exception:
        pass


# ---------------------------------------------------------------------------
# One-click Demo screenshot API (``POST /api/screenshot``)
# ---------------------------------------------------------------------------


def _safe_filename_segment(value: Any, fallback: str = "", max_len: int = 48) -> str:
    """Filesystem-safe filename segment (ASCII letters, digits, ``.``, ``-``, ``_``)."""
    text = SAFE_SEGMENT_RE.sub("-", str(value or "").strip())
    text = re.sub(r"-{2,}", "-", text).strip("-.")
    return text[:max_len].strip("-.") or fallback


def _find_browser_for_api() -> Tuple[Optional[str], str]:
    """Locate a Chromium-based browser without ever raising / exiting."""
    candidates: List[str] = []
    env_browser = os.environ.get("PROTOBENCH_BROWSER")
    if env_browser:
        p = Path(env_browser).expanduser()
        if p.is_file():
            return str(p), ""
        found = shutil.which(env_browser)
        if found:
            return found, ""
    candidates.extend(_browser_candidates())
    for c in candidates:
        try:
            if c and Path(c).is_file():
                return c, ""
        except OSError:
            continue
    return None, (
        "no Chromium-based browser (Chrome / Edge / Chromium / Brave) found for the "
        "server-side Demo screenshot. Install one, or set PROTOBENCH_BROWSER=<path>, "
        "or use the browser-side screenshot option in the workbench."
    )


def _launch_browser_for_api(browser_path: str, profile_dir: Path) -> Tuple[subprocess.Popen, int]:
    """Quiet variant of ``_launch_headless_browser`` that raises RuntimeError."""
    args = [
        browser_path,
        "--headless=new",
        *_headless_launch_flags(),
        "--remote-debugging-port=0",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-gpu",
        "--disable-background-networking",
        "--disable-extensions",
        "--disable-component-update",
        "--disable-sync",
        "--disable-default-apps",
        "--mute-audio",
        "--hide-scrollbars",
        f"--user-data-dir={profile_dir}",
        "--window-size=1440,900",
        "about:blank",
    ]
    popen_kwargs: Dict[str, Any] = {
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.PIPE,
        "stdin": subprocess.DEVNULL,
    }
    if sys.platform == "win32":
        popen_kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(
            subprocess, "CREATE_NEW_PROCESS_GROUP", 0
        )
    try:
        proc = subprocess.Popen(args, **popen_kwargs)  # type: ignore[arg-type]
    except OSError as exc:
        raise RuntimeError(f"could not launch browser '{browser_path}': {exc}") from exc

    port_holder: Dict[str, Any] = {"port": None}
    found_event = threading.Event()

    def _reader() -> None:
        try:
            stream = proc.stderr
            if stream is None:
                return
            for raw_line in iter(stream.readline, b""):
                line = raw_line.decode("utf-8", errors="replace").strip()
                m = re.search(r"DevTools listening on ws://[^:]+:(\d+)", line)
                if m:
                    port_holder["port"] = int(m.group(1))
                    found_event.set()
                    break
        except Exception:
            pass

    threading.Thread(target=_reader, daemon=True, name="protobench-cdp-port").start()

    deadline = time.time() + 25.0
    port: Optional[int] = None
    while time.time() < deadline:
        if found_event.wait(0.05):
            port = port_holder["port"]
            break
        active = profile_dir / "DevToolsActivePort"
        if active.is_file():
            try:
                lines = active.read_text(encoding="utf-8", errors="ignore").splitlines()
                if lines and lines[0].strip().isdigit():
                    port = int(lines[0].strip())
                    break
            except OSError:
                pass
        if proc.poll() is not None:
            break
    if port is None:
        _terminate_browser(proc)
        raise RuntimeError("headless browser did not report a DevTools port within 25s")
    return proc, port


def _capture_pure_demo_png(
    browser_path: str,
    url: str,
    width: int,
    height: int,
    state: Optional[Dict[str, Any]],
    control_history: List[Dict[str, Any]],
    scroll: Optional[Dict[str, float]],
    timeout: float = SCREENSHOT_API_TIMEOUT,
) -> bytes:
    """Capture one pure Demo-body PNG via the stdlib CDP client."""
    profile_dir = Path(tempfile.mkdtemp(prefix="protobench-api-profile-"))
    proc: Optional[subprocess.Popen] = None
    client: Optional[_CDPClient] = None
    try:
        proc, port = _launch_browser_for_api(browser_path, profile_dir)
        target_ws = ""
        deadline = time.time() + 15.0
        last_err: Optional[Exception] = None
        while time.time() < deadline:
            try:
                targets = _http_json(f"http://127.0.0.1:{port}/json/list", timeout=2.0)
                pages = [
                    t for t in (targets or [])
                    if isinstance(t, dict) and t.get("type") == "page" and t.get("webSocketDebuggerUrl")
                ]
                if pages:
                    target_ws = pages[0]["webSocketDebuggerUrl"]
                    break
            except Exception as exc:
                last_err = exc
            time.sleep(0.1)
        if not target_ws:
            raise RuntimeError(f"could not discover a CDP page target: {last_err}")
        client = _CDPClient(target_ws, timeout=timeout).connect()
        for method in ("Page.enable", "Runtime.enable"):
            try:
                client.call(method, timeout=timeout)
            except Exception:
                pass

        client.call(
            "Emulation.setDeviceMetricsOverride",
            {
                "width": width,
                "height": height,
                "deviceScaleFactor": 1,
                "mobile": width <= 500,
                "dontSetVisibleSize": True,
                "screenWidth": width,
                "screenHeight": height,
            },
            timeout=timeout,
        )

        nav_events: List[Dict[str, Any]] = []
        result = client.call(
            "Page.navigate", {"url": url}, timeout=timeout, on_event=nav_events.append
        )
        if result.get("errorText"):
            raise RuntimeError(f"navigation failed: {result['errorText']}")
        loader_id = str(result.get("loaderId") or "")

        def _is_commit(msg: Dict[str, Any]) -> bool:
            if msg.get("method") != "Page.frameNavigated":
                return False
            params = msg.get("params") or {}
            frame = params.get("frame") if isinstance(params.get("frame"), dict) else {}
            loader = str(frame.get("loaderId") or params.get("loaderId") or "")
            return (not loader_id) or loader == loader_id

        committed = any(_is_commit(m) for m in nav_events)
        load_seen = any(m.get("method") == "Page.loadEventFired" for m in nav_events)
        deadline = time.time() + timeout
        while (not committed or not load_seen) and time.time() < deadline:
            events = client.drain_events(0.05)
            for msg in events:
                if _is_commit(msg):
                    committed = True
                if msg.get("method") == "Page.loadEventFired":
                    load_seen = True
        # Confirm the document is fully loaded before touching the Demo API.
        while time.time() < deadline:
            try:
                cur = client.call(
                    "Runtime.evaluate",
                    {"expression": "document.readyState", "returnByValue": True},
                    timeout=timeout,
                )
                if (cur.get("result") or {}).get("value") == "complete":
                    break
            except Exception:
                pass
            time.sleep(0.05)

        cfg = {"state": state, "controlHistory": control_history, "scroll": scroll}
        expr = _API_RESTORE_JS % json.dumps(cfg, ensure_ascii=False)
        restored = client.call(
            "Runtime.evaluate",
            {
                "expression": expr,
                "awaitPromise": True,
                "returnByValue": True,
                "userGesture": True,
            },
            timeout=timeout,
        )
        if restored.get("exceptionDetails"):
            raise RuntimeError(f"restore script failed: {restored['exceptionDetails']}")

        shot = client.call(
            "Page.captureScreenshot",
            {"format": "png", "captureBeyondViewport": False, "fromSurface": True},
            timeout=timeout,
        )
        png = base64.b64decode(shot.get("data") or "")
        if not png.startswith(b"\x89PNG\r\n\x1a\n"):
            raise RuntimeError("browser returned an empty or invalid PNG")
        return png
    finally:
        if client is not None:
            try:
                client.close()
            except Exception:
                pass
        _terminate_browser(proc)
        for _ in range(30):
            try:
                shutil.rmtree(profile_dir)
                break
            except OSError:
                time.sleep(0.1)
        shutil.rmtree(profile_dir, ignore_errors=True)


def _atomic_write_bytes(path: Path, data: bytes) -> None:
    """Write bytes atomically via a sibling temp file + os.replace."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix="." + path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            try:
                os.fsync(fh.fileno())
            except OSError:
                pass
        last_exc: Optional[BaseException] = None
        for attempt in range(6):
            try:
                os.replace(tmp_name, path)
                last_exc = None
                break
            except PermissionError as exc:
                last_exc = exc
                time.sleep(0.02 * (attempt + 1))
        if last_exc is not None:
            raise last_exc
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _resolve_screenshot_entry(root: Path, cfg: Optional[Dict[str, Any]], version_id: str) -> Optional[str]:
    """Resolve the version's entry HTML (relative to the workbench root) safely."""
    candidate: Optional[str] = None
    if isinstance(cfg, dict):
        for item in _version_entries(cfg):
            if str(item.get("id") or "") == version_id:
                candidate = version_entry_file(item)
                break
    if not candidate:
        candidate = f"versions/{version_id}/index.html"
    try:
        rel = candidate.replace("\\", "/").lstrip("/")
        target = (root / rel).resolve()
        target.relative_to(root)
        if target.is_file():
            return target.relative_to(root).as_posix()
    except (ValueError, OSError):
        return None
    return None


def execute_screenshot_request(
    root: Path,
    server_port: int,
    body: Dict[str, Any],
    *,
    project_id: str,
    lock: Optional[threading.Lock] = None,
) -> Tuple[int, Dict[str, Any]]:
    """Validate + execute a ``POST /api/screenshot`` request.

    Returns ``(http_status, json_payload)``. Shared by ``protobench.py serve``
    and the standalone ``assets/shell/serve.py`` so both behave identically.
    """
    root = Path(root).resolve()
    if not isinstance(body, dict):
        return HTTPStatus.BAD_REQUEST, {"ok": False, "error": "expected a JSON object"}

    version = body.get("version")
    if not isinstance(version, str) or not version.strip():
        return HTTPStatus.BAD_REQUEST, {"ok": False, "error": "missing required 'version'"}
    version = version.strip()
    if not re.fullmatch(r"[A-Za-z0-9._-]+", version) or version in (".", ".."):
        return HTTPStatus.BAD_REQUEST, {"ok": False, "error": "invalid 'version' id"}

    cfg: Optional[Dict[str, Any]] = None
    try:
        cfg = load_config(root)
    except Exception:
        cfg = None
    configured: List[str] = []
    if isinstance(cfg, dict):
        for item in _version_entries(cfg):
            vid = str(item.get("id") or "")
            if vid and vid not in configured:
                configured.append(vid)
    if configured:
        if version not in configured:
            return HTTPStatus.BAD_REQUEST, {"ok": False, "error": f"unknown version '{version}'"}
        rel_entry = _resolve_screenshot_entry(root, cfg, version)
    else:
        rel_entry = _resolve_screenshot_entry(root, None, version)
        if not rel_entry and not (root / "versions" / version).is_dir():
            return HTTPStatus.BAD_REQUEST, {"ok": False, "error": f"unknown version '{version}'"}
    if not rel_entry:
        return HTTPStatus.BAD_REQUEST, {"ok": False, "error": f"version '{version}' has no entry HTML"}

    scenario = body.get("scenario")
    scenario = scenario.strip()[:80] if isinstance(scenario, str) and scenario.strip() else ""
    save_to = body.get("saveTo")
    if save_to in (None, ""):
        save_to = "project"
    if save_to not in ("project", "bytes"):
        return HTTPStatus.BAD_REQUEST, {"ok": False, "error": "saveTo must be 'project' or 'bytes'"}

    def _dim(val: Any, default: int) -> int:
        if isinstance(val, bool) or val is None:
            return default
        try:
            num = int(float(val))
        except (TypeError, ValueError):
            return default
        return max(SCREENSHOT_API_MIN_DIM, min(SCREENSHOT_API_MAX_DIM, num))

    width = _dim(body.get("width"), 1440)
    height = _dim(body.get("height"), 900)

    state = body.get("state") if isinstance(body.get("state"), dict) else None

    control_history: List[Dict[str, Any]] = []
    raw_controls = body.get("controlHistory")
    if isinstance(raw_controls, list):
        for entry in raw_controls[:SCREENSHOT_API_CONTROL_CAP]:
            if isinstance(entry, dict) and isinstance(entry.get("id"), str) and entry.get("id").strip():
                control_history.append({"id": entry["id"][:200], "value": entry.get("value")})

    scroll: Optional[Dict[str, float]] = None
    raw_scroll = body.get("scroll")
    if isinstance(raw_scroll, dict):

        def _num(v: Any) -> float:
            try:
                if isinstance(v, bool):
                    return 0.0
                return float(v)
            except (TypeError, ValueError):
                return 0.0

        scroll = {"x": _num(raw_scroll.get("x")), "y": _num(raw_scroll.get("y"))}

    browser_path, browser_err = _find_browser_for_api()
    if not browser_path:
        return HTTPStatus.INTERNAL_SERVER_ERROR, {"ok": False, "error": browser_err}

    url = f"http://127.0.0.1:{int(server_port)}/{urllib.parse.quote(rel_entry, safe='/')}"
    if scenario:
        url += "?" + urllib.parse.urlencode({"scenario": scenario})

    # Deterministic-safe filename:
    # <slug(projectId)>-<safe(version)>[-<safe(scenario)>][-<safe(page)>]-<W>x<H>-<YYYYMMDD-HHMMSS>.png
    now = time.localtime()
    stamp = time.strftime("%Y%m%d-%H%M%S", now)
    parts = [
        _safe_filename_segment(project_id, "protobench", 60),
        _safe_filename_segment(version, "v", 32),
    ]
    if scenario:
        parts.append(_safe_filename_segment(scenario, "", 32))
    page_seg = ""
    if isinstance(state, dict) and isinstance(state.get("page"), str):
        page_seg = _safe_filename_segment(state["page"], "", 32)
    if page_seg:
        parts.append(page_seg)
    parts.append(f"{width}x{height}")
    filename = "-".join(parts) + f"-{stamp}.png"
    if not re.fullmatch(r"[A-Za-z0-9._-]+\.png", filename) or ".." in filename:
        return HTTPStatus.INTERNAL_SERVER_ERROR, {"ok": False, "error": "could not build a safe screenshot filename"}

    def _run() -> Tuple[int, Dict[str, Any]]:
        try:
            png = _capture_pure_demo_png(
                browser_path, url, width, height, state, control_history, scroll
            )
        except Exception as exc:
            return HTTPStatus.INTERNAL_SERVER_ERROR, {
                "ok": False,
                "error": f"screenshot failed: {exc}",
            }
        if save_to == "bytes":
            return HTTPStatus.OK, {
                "ok": True,
                "filename": filename,
                "width": width,
                "height": height,
                "bytes": len(png),
                "pngBase64": base64.b64encode(png).decode("ascii"),
            }
        try:
            shots_dir = (root / "_screenshots").resolve()
            shots_dir.mkdir(parents=True, exist_ok=True)
            dest = (shots_dir / filename).resolve()
            dest.relative_to(shots_dir)
            dest.relative_to(root)
            _atomic_write_bytes(dest, png)
        except (ValueError, OSError) as exc:
            return HTTPStatus.INTERNAL_SERVER_ERROR, {
                "ok": False,
                "error": f"screenshot write failed: {exc}",
            }
        return HTTPStatus.OK, {
            "ok": True,
            "filename": filename,
            "savedPath": f"_screenshots/{filename}",
            "width": width,
            "height": height,
            "bytes": len(png),
        }

    if lock is not None:
        with lock:
            return _run()
    return _run()


# ---------------------------------------------------------------------------
# Screenshot + layout audit
# ---------------------------------------------------------------------------

_WAIT_FONTS_JS = r"""
(async () => {
  try {
    if (document.fonts && document.fonts.ready) await document.fonts.ready;
  } catch (e) {}
  await new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve)));
  return true;
})()
"""

_GO_JS = r"""
(async () => {
  const page = %s;
  const section = %s;
  try {
    if (window.ProtobenchDemo && typeof window.ProtobenchDemo.go === 'function') {
      window.ProtobenchDemo.go(page, section);
    }
  } catch (e) {}
  await new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve)));
  return true;
})()
"""

_AUDIT_JS = r"""
(() => {
  const doc = document.documentElement;
  const body = document.body;
  const docScrollWidth = Math.max(
    doc ? doc.scrollWidth : 0, body ? body.scrollWidth : 0, doc ? doc.clientWidth : 0
  );
  const docClientWidth = doc ? doc.clientWidth : window.innerWidth;
  const docScrollHeight = Math.max(
    doc ? doc.scrollHeight : 0, body ? body.scrollHeight : 0, doc ? doc.clientHeight : 0
  );
  const docClientHeight = doc ? doc.clientHeight : window.innerHeight;
  const horizontalOverflowPx = Math.max(0, docScrollWidth - docClientWidth);
  const vw = window.innerWidth;

  const clipped = [];
  const clippedCandidates = Array.from(
    document.querySelectorAll(
      'button, a[href], input, select, textarea, [role="button"], [data-pb-id], [data-note-id]'
    )
  );

  const visible = (el) => {
    const cs = getComputedStyle(el);
    if (cs.display === 'none' || cs.visibility === 'hidden' || cs.opacity === '0') return false;
    const r = el.getBoundingClientRect();
    return !(r.width <= 0 && r.height <= 0);
  };

  const horizontallyScrollable = (el) => {
    let node = el.parentElement;
    while (node && node !== document.body && node !== document.documentElement) {
      const ox = getComputedStyle(node).overflowX;
      if ((ox === 'auto' || ox === 'scroll') && node.scrollWidth > node.clientWidth + 1) return true;
      node = node.parentElement;
    }
    return false;
  };

  for (const el of clippedCandidates) {
    if (!visible(el)) continue;
    const r = el.getBoundingClientRect();
    const rightOver = r.right > vw + 1;
    const leftUnder = r.left < -1;
    if (!rightOver && !leftUnder) continue;
    if (horizontallyScrollable(el)) continue;
    const rect = {
      x: Math.round(r.x), y: Math.round(r.y),
      width: Math.round(r.width), height: Math.round(r.height),
    };
    const label = (el.innerText || el.value || el.getAttribute('aria-label') || '')
      .trim().replace(/\s+/g, ' ').slice(0, 80);
    clipped.push({
      tag: (el.tagName || '').toLowerCase(),
      id: el.id || '',
      noteId: el.getAttribute('data-note-id') || el.getAttribute('data-pb-id') || '',
      label,
      rect,
      reason: rightOver ? 'right' : 'left',
    });
    if (clipped.length >= 10) break;
  }

  const hasContent = (() => {
    const textLen = body ? body.innerText.trim().length : 0;
    const visual = body ? body.querySelectorAll('svg, canvas, img, input').length : 0;
    return textLen > 0 || visual > 0;
  })();

  return {
    docScrollWidth: docScrollWidth,
    docClientWidth: docClientWidth,
    docScrollHeight: docScrollHeight,
    docClientHeight: docClientHeight,
    horizontalOverflowPx: horizontalOverflowPx,
    clippedElements: clipped,
    clippedCount: clipped.length,
    hasContent: hasContent,
    innerWidth: vw,
    innerHeight: window.innerHeight,
    title: document.title || '',
  };
})()
"""

_READ_CONFIG_JS = r"""
(() => {
  try {
    if (window.ProtobenchConfig) return window.ProtobenchConfig;
  } catch (e) {}
  return null;
})()
"""

# Installed in every new document (Page.addScriptToEvaluateOnNewDocument) so
# errors raised during load are captured before we attach via Runtime.evaluate.
_ERROR_COLLECTOR_JS = r"""
(() => {
  if (window.__pbErrors) return;
  const store = { console: [], page: [] };
  Object.defineProperty(window, '__pbErrors', { value: store, configurable: true });
  const push = (arr, value) => {
    try {
      const text = String(value == null ? '' : value).slice(0, 400);
      if (text && arr.length < 40) arr.push(text);
    } catch (e) {}
  };
  const origError = console.error;
  console.error = function () {
    try {
      const parts = [];
      for (let i = 0; i < arguments.length; i++) {
        const a = arguments[i];
        parts.push(a && a.message ? a.message : String(a));
      }
      push(store.console, parts.join(' '));
    } catch (e) {}
    return origError.apply(console, arguments);
  };
  window.addEventListener('error', (ev) => {
    push(store.page, (ev && (ev.message || (ev.error && ev.error.message))) || 'script error');
  }, true);
  window.addEventListener('unhandledrejection', (ev) => {
    const r = ev && ev.reason;
    push(store.page, (r && (r.message || r)) || 'unhandled rejection');
  });
})();
"""

_READ_ERRORS_JS = r"""
(() => {
  const s = window.__pbErrors || { console: [], page: [] };
  return { console: s.console.slice(), page: s.page.slice() };
})()
"""


def _js_value_literal(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


def _page_slug(page: Optional[str], section: Optional[str]) -> str:
    parts = [p for p in (page, section) if p]
    if not parts:
        return "default"
    return _slugify("-".join(parts), fallback="default")


class _ScreenshotRunner:
    """Owns the browser, temp profile, HTTP server and CDP connection."""

    def __init__(self, workbench_dir: Path, browser_path: str, wait_ms: int, timeout: float) -> None:
        self.workbench_dir = workbench_dir
        self.browser_path = browser_path
        self.wait_ms = wait_ms
        self.timeout = timeout
        self.server: Optional[WorkbenchHTTPServer] = None
        self.base_url = ""
        self.proc: Optional[subprocess.Popen] = None
        self.port: Optional[int] = None
        self.profile_dir: Optional[Path] = None
        self.target_ws: Optional[str] = None
        self.ws: Optional[_CDPClient] = None
        # CDP events collected between calls so nothing is silently dropped.
        self.event_buffer: List[Dict[str, Any]] = []
        self.install_errors_on_navigation = True

    def _buffer_event(self, msg: Dict[str, Any]) -> None:
        if "method" in msg:
            self.event_buffer.append(msg)

    def start(self) -> None:
        self.server = start_http_server(self.workbench_dir, port=0)
        port = self.server.server_address[1]
        self.base_url = f"http://127.0.0.1:{port}"
        self.profile_dir = Path(tempfile.mkdtemp(prefix="protobench-profile-"))
        self.proc, self.port = _launch_headless_browser(self.browser_path, self.profile_dir)

    def stop(self) -> None:
        if self.ws is not None:
            try:
                self.ws.close()
            except Exception:
                pass
            self.ws = None
        _terminate_browser(self.proc)
        self.proc = None
        if self.server is not None:
            server = self.server
            self.server = None
            try:
                if getattr(server, "_thread", None) is not None and server._thread.is_alive():
                    server.shutdown()  # stops serve_forever; safe: it runs on its own thread
                    server._thread.join(timeout=2)
            except Exception:
                pass
            try:
                server.server_close()
            except Exception:
                pass
        if self.profile_dir is not None:
            for _ in range(50):
                try:
                    shutil.rmtree(self.profile_dir)
                    break
                except OSError:
                    time.sleep(0.1)
            shutil.rmtree(self.profile_dir, ignore_errors=True)
            self.profile_dir = None

    def connect_page(self) -> None:
        assert self.port is not None
        deadline = time.time() + 15.0
        last_err: Optional[Exception] = None
        while time.time() < deadline:
            try:
                targets = _http_json(f"http://127.0.0.1:{self.port}/json/list", timeout=2.0)
                if isinstance(targets, list):
                    pages = [
                        t
                        for t in targets
                        if t.get("type") == "page" and t.get("webSocketDebuggerUrl")
                    ]
                    if pages:
                        self.target_ws = pages[0]["webSocketDebuggerUrl"]
                        break
            except Exception as exc:
                last_err = exc
            time.sleep(0.1)
        if not self.target_ws:
            raise WebSocketError(f"could not discover a CDP page target: {last_err}")
        self.ws = _CDPClient(self.target_ws, timeout=self.timeout).connect()
        for method in ("Page.enable", "Runtime.enable", "Log.enable"):
            try:
                self.ws.call(method, timeout=self.timeout)
            except Exception:
                pass
        # Install the in-page error collector on every new document so errors
        # raised during load (before we can call Runtime.evaluate) are captured.
        try:
            self.ws.call(
                "Page.addScriptToEvaluateOnNewDocument",
                {"source": _ERROR_COLLECTOR_JS},
                timeout=self.timeout,
            )
        except Exception:
            pass

    def evaluate(self, expression: str, await_promise: bool = True) -> Any:
        assert self.ws is not None
        result = self.ws.call(
            "Runtime.evaluate",
            {
                "expression": expression,
                "awaitPromise": await_promise,
                "returnByValue": True,
                "userGesture": True,
            },
            timeout=self.timeout,
        )
        if "exceptionDetails" in result:
            raise WebSocketError(f"JS exception: {result['exceptionDetails']}")
        return (result.get("result") or {}).get("value")

    def set_viewport(self, width: int, height: int) -> None:
        """Apply an exact Emulation viewport.

        ``dontSetVisibleSize`` is essential: without it headless Chrome clamps
        the layout viewport to a ~980px minimum window width and narrow
        (mobile) captures would silently render at desktop width.
        ``mobile`` is kept false so media queries evaluate against the exact
        width without device-scale/zoom side effects.
        """
        assert self.ws is not None
        self.ws.call(
            "Emulation.setDeviceMetricsOverride",
            {
                "width": width,
                "height": height,
                "deviceScaleFactor": 1,
                "mobile": False,
                "dontSetVisibleSize": True,
                "screenWidth": width,
                "screenHeight": height,
            },
            timeout=self.timeout,
        )
        try:
            # Also tell the page about the emulated screen so `100vh` and
            # `innerWidth`-driven demos settle immediately.
            self.ws.call(
                "Emulation.setVisibleSize",
                {"width": width, "height": height},
                timeout=self.timeout,
            )
        except Exception:
            pass
        time.sleep(0.05)

    def navigate(self, url: str) -> None:
        """Navigate to ``url`` and wait until the NEW document has loaded.

        Race-safe: ``Page.navigate`` returns a ``loaderId`` identifying the new
        document. We wait for that loader to commit (``Page.frameNavigated`` /
        ``Page.lifecycleEvent``) and for its ``Page.loadEventFired`` before
        evaluating anything, so ``_GO_JS`` / ``_AUDIT_JS`` /
        ``Page.captureScreenshot`` never run against the previous page while
        the new one is still navigating.
        """
        assert self.ws is not None
        self.event_buffer.clear()
        nav_events: List[Dict[str, Any]] = []
        result = self.ws.call(
            "Page.navigate", {"url": url}, timeout=self.timeout, on_event=nav_events.append
        )
        if result.get("errorText"):
            raise WebSocketError(f"Page.navigate failed: {result['errorText']}")
        new_loader = str(result.get("loaderId") or "")

        def _is_new_commit(msg: Dict[str, Any]) -> bool:
            """Page.frameNavigated for the new document's loaderId."""
            if msg.get("method") != "Page.frameNavigated":
                return False
            params = msg.get("params") or {}
            frame = params.get("frame") if isinstance(params.get("frame"), dict) else {}
            loader = str(frame.get("loaderId") or params.get("loaderId") or "")
            return (not new_loader) or (loader == new_loader)

        deadline = time.time() + self.timeout
        # 1) Wait for the NEW document (loaderId) to commit. This guards against
        #    a stale Page.loadEventFired left over from the previous page.
        committed = any(_is_new_commit(m) for m in self.event_buffer) or any(
            _is_new_commit(m) for m in nav_events
        )
        for msg in nav_events:
            self._buffer_event(msg)
        # A same-document navigation (no loaderId) never commits a new document.
        if new_loader and not committed:
            while not committed and time.time() < deadline:
                try:
                    events = self.ws.drain_events(0.05)
                except Exception:
                    events = []
                for msg in events:
                    self._buffer_event(msg)
                    if _is_new_commit(msg):
                        committed = True
                        break
        # 2) Wait for the new document's load event (falls back to readyState).
        load_seen = any(m.get("method") == "Page.loadEventFired" for m in self.event_buffer)
        while not load_seen and time.time() < deadline:
            try:
                events = self.ws.drain_events(0.05)
            except Exception:
                events = []
            for msg in events:
                self._buffer_event(msg)
                if msg.get("method") == "Page.loadEventFired":
                    load_seen = True
            if load_seen:
                break
            # Fallback for same-document navigations (no new loader, no load event):
            # accept once the window points at the new URL and is complete.
            if new_loader and committed:
                try:
                    state = self.evaluate("document.readyState", await_promise=False)
                except WebSocketError:
                    state = None
                if state == "complete":
                    break
            elif not new_loader:
                try:
                    cur_href = str(self.evaluate("location.href", await_promise=False) or "")
                    state = self.evaluate("document.readyState", await_promise=False)
                except WebSocketError:
                    cur_href, state = "", None
                if cur_href == url and state == "complete":
                    break
        # 3) Confirm readyState complete on the active document.
        while time.time() < deadline:
            try:
                state = self.evaluate("document.readyState", await_promise=False)
            except WebSocketError:
                state = None
            if state == "complete":
                break
            time.sleep(0.05)
        try:
            self.evaluate(_WAIT_FONTS_JS, await_promise=True)
        except WebSocketError:
            pass

    def capture(self, png_path: Path) -> bytes:
        assert self.ws is not None
        result = self.ws.call(
            "Page.captureScreenshot",
            {"format": "png", "captureBeyondViewport": False, "fromSurface": True},
            timeout=self.timeout,
        )
        raw = base64.b64decode(result.get("data") or "")
        png_path.parent.mkdir(parents=True, exist_ok=True)
        png_path.write_bytes(raw)
        return raw

    def read_live_config(self) -> Optional[Dict[str, Any]]:
        """Load /index.html and read window.ProtobenchConfig live from the page."""
        try:
            self.navigate(self.base_url + "/index.html")
            cfg = self.evaluate(_READ_CONFIG_JS, await_promise=False)
            if isinstance(cfg, dict):
                return cfg
        except Exception:
            pass
        return None

    def _collect_cdp_events(self, duration: float = 0.2) -> None:
        """Drain any pending CDP events into ``self.event_buffer``."""
        if self.ws is None:
            return
        try:
            for msg in self.ws.drain_events(duration):
                self._buffer_event(msg)
        except Exception:
            pass

    def reset_errors(self) -> None:
        """Clear CDP event buffer and the in-page error collector."""
        self.event_buffer.clear()
        try:
            self.evaluate(
                "(() => { if (window.__pbErrors) { window.__pbErrors.console.length = 0; "
                "window.__pbErrors.page.length = 0; } return true; })()",
                await_promise=False,
            )
        except Exception:
            pass

    def collect_errors(self) -> Tuple[List[str], List[str]]:
        """Collect console errors + uncaught page errors for the current capture.

        Prefers the in-page collector (survives load and works even if CDP
        events were interleaved/lost) and merges any CDP Runtime/Log events.
        """
        console_errors: List[str] = []
        page_errors: List[str] = []

        def add(target: List[str], value: str) -> None:
            text = str(value or "").strip()[:400]
            if text and text not in target and len(target) < 40:
                target.append(text)

        # 1) In-page collector
        try:
            payload = self.evaluate(_READ_ERRORS_JS, await_promise=False) or {}
            for item in payload.get("console") or []:
                add(console_errors, item)
            for item in payload.get("page") or []:
                add(page_errors, item)
        except Exception:
            pass

        # 2) CDP events buffered during the run
        self._collect_cdp_events(0.05)
        for msg in self.event_buffer:
            method = msg.get("method")
            params = msg.get("params") or {}
            if method == "Runtime.exceptionThrown":
                details = params.get("exceptionDetails") or {}
                exc = details.get("exception") or {}
                desc = exc.get("description") or details.get("text") or "uncaught exception"
                add(page_errors, desc)
            elif method == "Runtime.consoleAPICalled":
                if params.get("type") == "error":
                    parts = []
                    for a in params.get("args") or []:
                        parts.append(str(a.get("value") or a.get("description") or a.get("type") or ""))
                    add(console_errors, " ".join(p for p in parts if p))
            elif method == "Log.entryAdded":
                entry = params.get("entry") or {}
                if entry.get("level") == "error":
                    add(console_errors, entry.get("text") or "")
        self.event_buffer.clear()
        return console_errors, page_errors

    # Backwards-compatible alias used by the capture loop.
    def drain_errors(self, duration: float = 0.05) -> Tuple[List[str], List[str]]:
        self._collect_cdp_events(duration)
        return self.collect_errors()


def _fallback_screenshot(
    browser_path: str,
    url: str,
    png_path: Path,
    width: int,
    height: int,
    timeout: float,
) -> Tuple[bool, str]:
    """Fallback capture using the browser's own ``--screenshot`` flag (no audit)."""
    png_path.parent.mkdir(parents=True, exist_ok=True)
    if png_path.exists():
        try:
            png_path.unlink()
        except OSError:
            pass
    profile = tempfile.mkdtemp(prefix="protobench-fb-")
    args = [
        browser_path,
        "--headless=new",
        *_headless_launch_flags(),
        f"--screenshot={png_path}",
        f"--window-size={width},{height}",
        "--virtual-time-budget=2000",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-gpu",
        "--hide-scrollbars",
        f"--user-data-dir={profile}",
        url,
    ]
    popen_kwargs: Dict[str, Any] = {
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.PIPE,
        "stdin": subprocess.DEVNULL,
    }
    if sys.platform == "win32":
        popen_kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(
            subprocess, "CREATE_NEW_PROCESS_GROUP", 0
        )
    proc: Optional[subprocess.Popen] = None
    try:
        proc = subprocess.Popen(args, **popen_kwargs)  # type: ignore[arg-type]
        try:
            _out, err = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            # Terminate the whole process tree so Windows renderer/GPU children
            # do not leak holding the profile directory open.
            _terminate_browser(proc)
            return False, f"fallback screenshot timed out after {timeout}s"
    except Exception as exc:
        if proc is not None:
            _terminate_browser(proc)
        shutil.rmtree(profile, ignore_errors=True)
        return False, f"fallback screenshot failed: {exc}"
    finally:
        if proc is not None:
            _terminate_browser(proc)
    shutil.rmtree(profile, ignore_errors=True)
    if png_path.is_file() and png_path.stat().st_size > 0:
        return True, ""
    tail = (err or b"").decode("utf-8", errors="replace")[-400:] if err else ""
    return False, f"fallback screenshot produced no file (exit {proc.returncode}) {tail}"


def _select_versions(spec: str, versions_all: List[Dict[str, Any]], cfg: Dict[str, Any]) -> List[Dict[str, Any]]:
    s = (spec or "latest").strip()
    if s.lower() == "latest":
        vid = _default_version_id(cfg) or versions_all[-1]["id"]
        return [v for v in versions_all if v["id"] == vid] or [versions_all[-1]]
    if s.lower() == "all":
        return list(versions_all)
    by_id = {v["id"]: v for v in versions_all}
    out: List[Dict[str, Any]] = []
    for token in [t for t in re.split(r"[,\s]+", s) if t]:
        if token in by_id:
            out.append(by_id[token])
        else:
            raise SystemExit(
                f"error: version '{token}' not found in protobench.config.js "
                f"(available: {', '.join(by_id)})"
            )
    return out


def _select_scenarios(spec: str, scenarios_all: List[Dict[str, Any]], cfg: Dict[str, Any]) -> List[Dict[str, Any]]:
    s = (spec or "first").strip()
    if s.lower() == "first":
        ds = _default_scenario_id(cfg)
        match = [x for x in scenarios_all if x["id"] == ds]
        return match or [scenarios_all[0]]
    if s.lower() == "all":
        return list(scenarios_all)
    by_id = {x["id"]: x for x in scenarios_all}
    out: List[Dict[str, Any]] = []
    for token in [t for t in re.split(r"[,\s]+", s) if t]:
        if token in by_id:
            out.append(by_id[token])
        else:
            out.append({"id": token, "label": token, "description": ""})
    return out


def cmd_screenshot(args: argparse.Namespace) -> int:
    target = Path(args.dir).expanduser().resolve()
    if not target.is_dir():
        raise SystemExit(f"error: '{target}' is not a directory")

    browser = discover_browser(args.browser)

    # ---- Config: static parse first, fall back to live evaluation ----
    cfg: Optional[Dict[str, Any]] = None
    config_source = "static"
    config_error: Optional[str] = None
    try:
        cfg = load_config(target)
    except Exception as exc:
        config_error = str(exc)
        cfg = None

    runner = _ScreenshotRunner(target, browser, args.wait_ms, args.timeout)
    cdp_ok = False
    try:
        runner.start()
        try:
            runner.connect_page()
            cdp_ok = True
        except Exception as exc:
            sys.stderr.write(f"warning: CDP unavailable ({exc}); falling back to --screenshot mode\n")
            cdp_ok = False

        if cfg is None and cdp_ok:
            live = runner.read_live_config()
            if isinstance(live, dict):
                cfg = live
                config_source = "live"
        if cfg is None:
            cfg = {"versions": [], "scenarios": [], "catalog": {}, "viewports": []}
            config_source = "fallback"
            if config_error:
                sys.stderr.write(
                    f"warning: could not parse protobench.config.js ({config_error}); "
                    "deriving versions from the versions/ directory\n"
                )

        versions_all = _version_entries(cfg)
        if not versions_all:
            vdir = target / "versions"
            if vdir.is_dir():
                for d in sorted(p for p in vdir.iterdir() if p.is_dir()):
                    versions_all.append(
                        {"id": d.name, "label": d.name, "file": f"versions/{d.name}/index.html", "files": []}
                    )
        if not versions_all:
            raise SystemExit(
                f"error: no versions found in {target} (define versions[] in protobench.config.js "
                "or create versions/v1/index.html)"
            )

        scenarios_all = _scenario_entries(cfg)
        if not scenarios_all:
            scenarios_all = [dict(s) for s in DEFAULT_SCENARIOS]

        selected_versions = _select_versions(args.versions, versions_all, cfg)
        selected_scenarios = _select_scenarios(args.scenarios, scenarios_all, cfg)
        scenario_spec_first = (args.scenarios or "first").strip().lower() == "first"
        selected_targets = _page_targets(cfg, args.pages)
        viewports = _resolve_viewports(cfg, args.viewports or ",".join(DEFAULT_SCREENSHOT_VIEWPORTS))

        out_dir = Path(args.out).expanduser() if args.out else (target / "_screenshots")
        if not out_dir.is_absolute():
            out_dir = Path.cwd() / out_dir
        out_dir.mkdir(parents=True, exist_ok=True)

        results: List[Dict[str, Any]] = []

        def record(
            version_id: str,
            scenario_id: str,
            page: Optional[str],
            section: Optional[str],
            vp: Dict[str, Any],
            png: Path,
            *,
            status: str,
            error: Optional[str] = None,
            horizontal_overflow: int = 0,
            clipped: Optional[List[Dict[str, Any]]] = None,
            console_errors: Optional[List[str]] = None,
            page_errors: Optional[List[str]] = None,
            audit_skipped: bool = False,
            has_content: Optional[bool] = None,
            title: str = "",
        ) -> Dict[str, Any]:
            try:
                rel = png.relative_to(out_dir).as_posix()
            except ValueError:
                rel = str(png)
            entry = {
                "version": version_id,
                "scenario": scenario_id,
                "page": page,
                "section": section,
                "viewport": {"id": vp.get("id"), "width": vp.get("width"), "height": vp.get("height")},
                "path": rel,
                "file": str(png),
                "bytes": png.stat().st_size if png.is_file() else 0,
                "status": status,
                "horizontalOverflowPx": int(horizontal_overflow),
                "clippedElements": clipped or [],
                "consoleErrors": console_errors or [],
                "pageErrors": page_errors or [],
                "auditSkipped": bool(audit_skipped),
                "hasContent": has_content,
                "title": title,
                "error": error,
            }
            results.append(entry)
            return entry

        def capture_cdp(
            vid: str,
            sid: str,
            page: Optional[str],
            section: Optional[str],
            slug: str,
            vp: Dict[str, Any],
            png: Path,
            url: str,
            reload: bool,
        ) -> str:
            w, h = int(vp["width"]), int(vp["height"])

            runner.set_viewport(w, h)
            if reload:
                runner.navigate(url)
            else:
                # Same document: clear error stores so errors do not leak across captures.
                runner.reset_errors()
            go_expr = _GO_JS % (_js_value_literal(page), _js_value_literal(section))
            try:
                runner.evaluate(go_expr, await_promise=True)
            except WebSocketError:
                pass
            if args.wait_ms > 0:
                time.sleep(args.wait_ms / 1000.0)
            audit = runner.evaluate(_AUDIT_JS, await_promise=False) or {}
            console_errors, page_errors = runner.collect_errors()
            overflow = int(audit.get("horizontalOverflowPx") or 0)
            clipped = audit.get("clippedElements") or []
            has_content = bool(audit.get("hasContent", True))
            runner.capture(png)
            if not png.is_file() or png.stat().st_size == 0:
                status, err = "error", "screenshot file is empty"
            elif page_errors or console_errors:
                status, err = "error", None
            elif overflow > 1 or clipped or not has_content:
                status, err = "warn", None if has_content else "no visible content detected"
            else:
                status, err = "pass", None
            record(
                vid,
                sid,
                page,
                section,
                vp,
                png,
                status=status,
                error=err,
                horizontal_overflow=overflow,
                clipped=clipped,
                console_errors=console_errors,
                page_errors=page_errors,
                has_content=has_content,
                title=str(audit.get("title") or ""),
            )
            return status

        # ---- Main capture loop ----
        current_url_key: Optional[Tuple[str, str]] = None
        # Errors raised at page load (same (vid, sid) document) are preserved
        # across viewports so viewport #2..N do not lose the initial errors
        # while still tracking their own viewport-specific errors.
        load_errors: Dict[Tuple[str, str], Tuple[List[str], List[str]]] = {}
        total = max(
            1, len(selected_versions) * len(selected_scenarios) * len(selected_targets) * len(viewports)
        )
        for v in selected_versions:
            vid = str(v["id"])
            entry_file = version_entry_file(v).lstrip("/")
            # Expand only the scenarios belonging to this version.
            v_scenario_ids = _version_scenarios(cfg, v)
            scenarios_for_version = [
                s for s in selected_scenarios
                if not v_scenario_ids or str(s["id"]) in v_scenario_ids
            ]
            if not scenarios_for_version:
                if scenario_spec_first and v_scenario_ids:
                    scenarios_for_version = [{"id": v_scenario_ids[0], "label": v_scenario_ids[0], "description": ""}]
                else:
                    scenarios_for_version = list(selected_scenarios)
            for s in scenarios_for_version:
                sid = str(s["id"])
                url = (
                    f"{runner.base_url}/{entry_file}"
                    f"?scenario={urllib.parse.quote(sid)}"
                )
                for tgt in selected_targets:
                    page = tgt.get("page")
                    section = tgt.get("section")
                    slug = _page_slug(page, section)
                    for vp in viewports:
                        w, h = int(vp["width"]), int(vp["height"])
                        png = out_dir / vid / f"{sid}__{slug}__{w}x{h}.png"
                        seq = len(results) + 1
                        if cdp_ok and runner.ws is not None:
                            try:
                                reload = current_url_key != (vid, sid)
                                if reload:
                                    runner.drain_errors(0.02)
                                    load_errors.pop((vid, sid), None)
                                status = capture_cdp(vid, sid, page, section, slug, vp, png, url, reload)
                                if reload:
                                    current_url_key = (vid, sid)
                                last = results[-1]
                                # Preserve errors raised at page load for later viewports.
                                if reload:
                                    load_errors[(vid, sid)] = (
                                        list(last.get("consoleErrors") or []),
                                        list(last.get("pageErrors") or []),
                                    )
                                else:
                                    base_c, base_p = load_errors.get((vid, sid), ([], []))
                                    merged_c = list(last.get("consoleErrors") or [])
                                    merged_p = list(last.get("pageErrors") or [])
                                    for x in base_c:
                                        if x not in merged_c:
                                            merged_c.insert(0, x)
                                    for x in base_p:
                                        if x not in merged_p:
                                            merged_p.insert(0, x)
                                    last["consoleErrors"] = merged_c
                                    last["pageErrors"] = merged_p
                                    # Carry-over load errors make this viewport an error too.
                                    if (merged_c or merged_p) and status == "pass":
                                        status = "error"
                                        last["status"] = "error"
                                extra = ""
                                if status != "pass":
                                    extra = (
                                        f" (overflow={last.get('horizontalOverflowPx', 0)}px, "
                                        f"clipped={len(last.get('clippedElements') or [])}, "
                                        f"errors={len(last.get('consoleErrors') or []) + len(last.get('pageErrors') or [])})"
                                    )
                                print(f"[{seq}/{total}] {vid} {sid} {slug} {w}x{h} -> {status}{extra}")
                                continue
                            except Exception as exc:
                                sys.stderr.write(
                                    f"warning: CDP capture failed for {vid}/{sid}/{slug}/{w}x{h}: {exc}; "
                                    "falling back to --screenshot mode\n"
                                )
                                cdp_ok = False
                                try:
                                    if runner.ws is not None:
                                        runner.ws.close()
                                except Exception:
                                    pass
                                runner.ws = None
                        # ---- fallback capture (no CDP, audit skipped) ----
                        ok, err = _fallback_screenshot(browser, url, png, w, h, args.timeout)
                        # Fallback mode never runs DOM audit or multi-page routing,
                        # so a successful capture is a WARN, never a PASS.
                        record(
                            vid,
                            sid,
                            page,
                            section,
                            vp,
                            png,
                            status="warn" if ok else "error",
                            error=None if ok else err,
                            audit_skipped=True,
                        )
                        print(
                            f"[{seq}/{total}] {vid} {sid} {slug} {w}x{h} -> "
                            + ("captured (fallback, audit skipped)" if ok else f"error ({err})")
                        )

        # ---- Report ----
        counts = {"pass": 0, "warn": 0, "error": 0}
        for r in results:
            counts[r["status"]] = counts.get(r["status"], 0) + 1
        any_error = counts["error"] > 0
        any_overflow = any(r.get("horizontalOverflowPx", 0) > 1 for r in results)
        any_clipped = any(r.get("clippedElements") for r in results)
        any_blank = any(r.get("hasContent") is False for r in results)

        report = {
            "tool": "protobench",
            "toolVersion": __version__,
            "generatedAt": _utc_now_ms(),
            "workbench": str(target),
            "configSource": config_source,
            "configError": config_error,
            "browser": browser,
            "engine": "cdp" if cdp_ok else "fallback",
            "waitMs": args.wait_ms,
            "counts": counts,
            "anyError": any_error,
            "anyOverflow": any_overflow,
            "anyClipped": any_clipped,
            "anyBlank": any_blank,
            "captures": results,
        }
        report_json_path = out_dir / "report.json"
        _atomic_write_json(report_json_path, report)

        md_lines: List[str] = []
        md_lines.append("# Protobench screenshot report")
        md_lines.append("")
        md_lines.append(f"- **Generated:** {report['generatedAt']}")
        md_lines.append(f"- **Workbench:** `{target}`")
        md_lines.append(f"- **Browser:** `{browser}`")
        md_lines.append(f"- **Engine:** `{report['engine']}`")
        md_lines.append(
            f"- **Totals:** {len(results)} captures — pass {counts['pass']}, "
            f"warn {counts['warn']}, error {counts['error']}"
        )
        md_lines.append("")
        md_lines.append(
            "| # | Version | Scenario | Page | Viewport | Status | Overflow | Clipped | Errors | File |"
        )
        md_lines.append("| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |")
        for idx, r in enumerate(results, 1):
            vp = r["viewport"]
            page_desc = (r.get("page") or "-") + (("/" + r["section"]) if r.get("section") else "")
            md_lines.append(
                "| {i} | {v} | {s} | {p} | {w}x{h} | {st} | {ov}px | {cl} | {er} | `{f}` |".format(
                    i=idx,
                    v=r["version"],
                    s=r["scenario"],
                    p=page_desc.replace("|", "\\|"),
                    w=vp.get("width"),
                    h=vp.get("height"),
                    st=r["status"],
                    ov=r.get("horizontalOverflowPx", 0),
                    cl=len(r.get("clippedElements") or []),
                    er=len(r.get("consoleErrors") or []) + len(r.get("pageErrors") or []),
                    f=r["path"],
                )
            )
        md_lines.append("")
        problem_captures = [
            r
            for r in results
            if r["status"] != "pass"
            or r.get("horizontalOverflowPx", 0) > 1
            or r.get("clippedElements")
            or r.get("consoleErrors")
            or r.get("pageErrors")
            or r.get("hasContent") is False
        ]
        if problem_captures:
            md_lines.append("## Findings")
            md_lines.append("")
            for r in problem_captures:
                vp = r["viewport"]
                page_desc = (r.get("page") or "-") + (("/" + r["section"]) if r.get("section") else "")
                md_lines.append(
                    f"### {r['version']} / {r['scenario']} / {page_desc} / {vp['width']}x{vp['height']} — {r['status']}"
                )
                if r.get("horizontalOverflowPx", 0) > 1:
                    md_lines.append(
                        f"- Horizontal overflow: **{r['horizontalOverflowPx']}px** (scrollWidth > clientWidth)"
                    )
                if r.get("clippedElements"):
                    md_lines.append("- Clipped elements:")
                    for c in r["clippedElements"]:
                        md_lines.append(
                            f"  - `<{c.get('tag')}>` id=`{c.get('id')}` noteId=`{c.get('noteId')}` "
                            f"label='{c.get('label')}' rect={c.get('rect')} ({c.get('reason')})"
                        )
                if r.get("pageErrors"):
                    md_lines.append("- Page errors:")
                    for e in r["pageErrors"]:
                        md_lines.append(f"  - {e}")
                if r.get("consoleErrors"):
                    md_lines.append("- Console errors:")
                    for e in r["consoleErrors"]:
                        md_lines.append(f"  - {e}")
                if r.get("error"):
                    md_lines.append(f"- Error: {r['error']}")
                if r.get("hasContent") is False:
                    md_lines.append("- Blank page: no visible content detected.")
                if r.get("auditSkipped"):
                    md_lines.append(
                        "- Audit skipped (fallback `--screenshot` mode; no CDP layout inspection)."
                    )
                md_lines.append("")
        else:
            md_lines.append("")
            md_lines.append("No overflow, clipping, or console/page errors detected.")
            md_lines.append("")

        report_md_path = out_dir / "report.md"
        _atomic_write_text(report_md_path, "\n".join(md_lines))

        print()
        print(
            f"Screenshot summary: {len(results)} captures — pass {counts['pass']} · "
            f"warn {counts['warn']} · error {counts['error']}"
        )
        print(f"  output: {out_dir}")
        print(f"  json  : {report_json_path}")
        print(f"  md    : {report_md_path}")
        if any_overflow or any_clipped:
            print("  layout: horizontal overflow / clipped elements detected (see report.md)")
        if any_blank:
            print("  blank : blank page(s) with no visible content detected (see report.md)")
        if any_error:
            print("  errors: console or page errors detected (see report.md)")

        if args.fail_on_error and (any_error or any_overflow or any_clipped or any_blank):
            return 1
        return 0
    finally:
        runner.stop()


# ---------------------------------------------------------------------------
# Command: clean
# ---------------------------------------------------------------------------


def _dir_size_and_count(path: Path) -> Tuple[int, int]:
    total = 0
    count = 0
    for root, _dirs, files in os.walk(path):
        for f in files:
            try:
                total += (Path(root) / f).stat().st_size
                count += 1
            except OSError:
                pass
    return total, count


def cmd_clean(args: argparse.Namespace) -> int:
    target = Path(args.dir).expanduser().resolve()

    # ---- Safety guardrail #1: must be a protobench workbench ----
    index_html = target / "index.html"
    if not index_html.is_file():
        raise SystemExit(
            f"error: refusing to clean '{target}': no index.html found "
            "(not a protobench workbench)."
        )
    try:
        index_text = index_html.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        raise SystemExit(f"error: could not read {index_html}: {exc}")
    if SHELL_MARKER not in index_text:
        raise SystemExit(
            f"error: refusing to clean '{target}': index.html is missing the protobench shell marker "
            f"(`{SHELL_MARKER}`).\n"
            "       This guardrail prevents deleting arbitrary directories."
        )

    # ---- Safety guardrail #2: never delete a filesystem root or the cwd ----
    if str(target) == str(Path(target.anchor)):
        raise SystemExit("error: refusing to delete a filesystem root")
    try:
        cwd = Path.cwd().resolve()
    except OSError:
        cwd = None
    if cwd is not None:
        try:
            if target == cwd or cwd.is_relative_to(target):
                raise SystemExit(
                    f"error: refusing to delete '{target}' because it is or contains the current working directory."
                )
        except ValueError:
            pass
    if not target.exists():
        raise SystemExit(f"error: '{target}' does not exist")

    # ---- Load config (for project id / title) + inspect feedback.json ----
    cfg: Dict[str, Any] = {}
    try:
        cfg = load_config(target)
    except Exception:
        cfg = {}
    project_id = _project_id(cfg, target)
    fb_data = load_feedback(target, project_id)
    fb_notes = fb_data.get("notes") or []
    fb_counts = {"open": 0, "resolved": 0, "deferred": 0}
    for n in fb_notes:
        st = str((n or {}).get("status") or "open")
        fb_counts[st] = fb_counts.get(st, 0) + 1

    # ---- Optional: validate --keep-feedback destination ----
    keep_dest: Optional[Path] = None
    keep_as_md = False
    if args.keep_feedback:
        keep_dest = Path(args.keep_feedback).expanduser()
        if not keep_dest.is_absolute():
            keep_dest = Path.cwd() / keep_dest
        keep_dest = keep_dest.resolve()
        try:
            if keep_dest == target or target in keep_dest.parents:
                raise SystemExit(
                    f"error: refusing to archive feedback inside the directory being deleted: '{keep_dest}'.\n"
                    "       Choose a --keep-feedback path outside the workbench directory."
                )
        except ValueError:
            pass
        keep_as_md = keep_dest.suffix.lower() in (".md", ".markdown")

    def _write_keep_feedback(dest: Path) -> None:
        if keep_as_md:
            md = render_feedback_markdown(fb_data, fb_notes, title=cfg.get("title"))
            _atomic_write_text(dest, md)
            print(f"kept feedback as Markdown: {dest}")
        else:
            src = feedback_path(target)
            dest.parent.mkdir(parents=True, exist_ok=True)
            if src.is_file():
                shutil.copyfile(src, dest)
            else:
                _atomic_write_json(dest, empty_feedback(project_id))
            print(f"kept feedback as JSON: {dest}")

    # ---- Inventory ----
    entries: List[Path] = []
    try:
        entries = sorted(target.iterdir(), key=lambda p: p.name.lower())
    except OSError as exc:
        raise SystemExit(f"error: could not list '{target}': {exc}")
    total_files, total_count = _dir_size_and_count(target)

    if args.dry_run or not args.yes:
        print(f"Would remove: {target}")
        print(f"  files: {total_count}  size: {_format_bytes(total_files)}")
        for p in entries:
            if p.is_dir():
                sz, cnt = _dir_size_and_count(p)
                print(f"  [dir ] {p.name}/  ({cnt} files, {_format_bytes(sz)})")
            else:
                try:
                    sz = p.stat().st_size
                except OSError:
                    sz = 0
                print(f"  [file] {p.name}  ({_format_bytes(sz)})")
        print(
            f"  feedback notes: total {len(fb_notes)} — "
            f"open {fb_counts.get('open', 0)}, resolved {fb_counts.get('resolved', 0)}, "
            f"deferred {fb_counts.get('deferred', 0)}"
        )
        if fb_counts.get("open", 0) > 0:
            print(
                f"  WARNING: {fb_counts['open']} open note(s) remain unresolved in feedback.json!"
            )
        if keep_dest is not None:
            fmt = "Markdown" if keep_as_md else "JSON"
            print(f"  would keep feedback as {fmt}: {keep_dest} (not written in preview; written only with --yes)")
        if args.dry_run:
            print("(dry-run: nothing deleted, nothing archived)")
        else:
            cmd_parts = ["protobench", "clean", f'"{target}"', "--yes"]
            if keep_dest is not None:
                cmd_parts.append(f'--keep-feedback "{keep_dest}"')
            print("Re-run with --yes to delete:")
            print("  " + " ".join(cmd_parts))
        return 0

    # ---- Archive feedback (only when actually deleting with --yes) ----
    if keep_dest is not None:
        _write_keep_feedback(keep_dest)

    # ---- Delete ----
    def _force_remove_readonly(func: Any, path: str, _exc_info: Any) -> None:  # noqa: ARG001
        try:
            os.chmod(path, 0o777)
            func(path)
        except OSError:
            pass

    try:
        # rmtree replaces read-only files (e.g. .gitignore) on Windows when a
        # handler clears the read-only bit; Python 3.12+ renamed `onerror` to
        # `onexc`, so pick whichever the running interpreter supports.
        if sys.version_info >= (3, 12):
            shutil.rmtree(target, onexc=_force_remove_readonly)
        else:
            shutil.rmtree(target, onerror=_force_remove_readonly)
    except OSError as exc:
        raise SystemExit(f"error: failed to remove '{target}': {exc}")
    if target.exists():
        raise SystemExit(f"error: failed to remove '{target}' (directory still exists)")
    print(f"removed: {target} ({total_count} files, {_format_bytes(total_files)})")
    return 0


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="protobench",
        description=(
            "protobench — zero-dependency HTML prototype workbench CLI.\n"
            "Scaffold a workbench, serve it locally, manage design feedback, compute\n"
            "version digests, capture multi-viewport screenshots, and clean up."
        ),
        epilog=(
            "Examples:\n"
            "  protobench init ./my-workbench --title \"Checkout redesign\"\n"
            "  protobench serve ./my-workbench\n"
            "  protobench notes ./my-workbench --status open\n"
            "  protobench resolve ./my-workbench note-0001 --status resolved --summary \"Fixed in v2\" --in-version v2\n"
            "  protobench reply ./my-workbench note-0001 --text \"Confirmed, thanks\" --by user\n"
            "  protobench add-note ./my-workbench --text \"Check density at 1280\" --target board-card-7 --label \"Task card #7\"\n"
            "  protobench screenshot ./my-workbench --versions all --scenarios all\n"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--version", action="version", version=f"protobench {__version__}")
    sub = parser.add_subparsers(dest="command", metavar="<command>")

    p_init = sub.add_parser(
        "init",
        help="Create a new protobench workbench (shell + config + starter v1)",
        description=(
            "Copy the 6 immutable shell files, write protobench.config.js with a v1 digest, "
            "scaffold versions/v1 and an empty feedback.json."
        ),
    )
    p_init.add_argument("dir", help="Target directory for the workbench")
    p_init.add_argument("--title", default=None, help="Human readable project title")
    p_init.add_argument("--id", default=None, help="Project slug (defaults to a slug of the title)")
    p_init.add_argument("--locale", default="auto", help="UI locale: auto (follow browser/system language) or a BCP-47 tag such as zh-CN, en, ja, ko, zh-TW (default: auto)")
    p_init.add_argument("--force", action="store_true", help="Overwrite an existing workbench in <dir>")
    p_init.set_defaults(func=cmd_init)

    p_up = sub.add_parser(
        "upgrade-shell",
        help="Overwrite the 6 immutable shell files (config, versions, feedback preserved)",
        description=(
            "Verify <dir> is a protobench workbench and refresh only the immutable shell "
            "files from the skill package."
        ),
    )
    p_up.add_argument("dir", help="Existing protobench workbench directory")
    p_up.set_defaults(func=cmd_upgrade_shell)

    p_serve = sub.add_parser(
        "serve",
        help="Serve a workbench locally with the feedback API",
        description=(
            "Start a zero-dependency local HTTP server: static files, GET /api/health, "
            "GET/POST /api/feedback backed by feedback.json."
        ),
    )
    p_serve.add_argument("dir", help="Workbench directory to serve")
    p_serve.add_argument("--port", type=int, default=DEFAULT_PORT, help=f"Port to listen on (default: {DEFAULT_PORT})")
    p_serve.add_argument("--no-open", action="store_true", help="Do not open the browser automatically")
    p_serve.set_defaults(func=cmd_serve)

    p_notes = sub.add_parser(
        "notes",
        help="List feedback notes from feedback.json",
        description="Print an AI-friendly summary of notes, optionally filtered by status or version.",
    )
    p_notes.add_argument("dir", help="Workbench directory")
    p_notes.add_argument(
        "--status", default="all", choices=["all", "open", "resolved", "deferred"], help="Filter by status"
    )
    p_notes.add_argument("--version", default=None, help="Filter by version id (e.g. v1)")
    p_notes.add_argument("--json", action="store_true", help="Print filtered raw JSON instead of a summary")
    p_notes.set_defaults(func=cmd_notes)

    p_res = sub.add_parser(
        "resolve",
        help="Change a note's status and record its resolution",
        description="Atomically update one feedback note identified by <note-id> in feedback.json.",
    )
    p_res.add_argument("dir", help="Workbench directory")
    p_res.add_argument("note_id", help="The note id to update")
    p_res.add_argument("--status", required=True, choices=["resolved", "deferred", "open"], help="New status")
    p_res.add_argument("--summary", default=None, help="Resolution summary (optional; without it the status changes without appending a message)")
    p_res.add_argument("--in-version", dest="in_version", default=None, help="Version the fix landed in (e.g. v2)")
    p_res.add_argument("--resolved-route", dest="resolved_route", default=None, help="Destination page[/section] for a resolved note (e.g. settings/general)")
    p_res.add_argument("--by", default="agent", choices=["agent", "user"], help="Who resolved/deferred it (default: agent)")
    p_res.set_defaults(func=cmd_resolve)

    p_reply = sub.add_parser(
        "reply",
        help="Append a round message to an existing note (never overwrites earlier rounds)",
        description=(
            "Append an independent chat-style message to a note's messages[] history, optionally "
            "changing its status (and keeping resolution in sync)."
        ),
    )
    p_reply.add_argument("dir", help="Workbench directory")
    p_reply.add_argument("note_id", help="The note id to reply to")
    p_reply.add_argument("--text", required=True, help="Message text (required, non-empty)")
    p_reply.add_argument("--version", default=None, help="Version id the message refers to (default: latest configured version)")
    p_reply.add_argument("--by", default="agent", choices=["agent", "user"], help="Author of the message (default: agent)")
    p_reply.add_argument("--status", default=None, choices=["open", "resolved", "deferred"], help="Optional new note status")
    p_reply.add_argument("--resolved-route", dest="resolved_route", default=None, help="Destination page[/section] (only with --status resolved)")
    p_reply.set_defaults(func=cmd_reply)

    p_add = sub.add_parser(
        "add-note",
        help="Create a new review note (agent follow-up question, change highlight, confirmation)",
        description=(
            "Proactively create a new feedback note anchored to an optional page/section/target, "
            "with the given text and status, saved into feedback.json."
        ),
    )
    p_add.add_argument("dir", help="Workbench directory")
    p_add.add_argument("--text", required=True, help="Note text (required, non-empty)")
    p_add.add_argument("--version", default=None, help="Version id (default: latest configured version)")
    p_add.add_argument("--page", default=None, help="Page id (optional)")
    p_add.add_argument("--section", default=None, help="Section id within --page (optional)")
    p_add.add_argument("--scenario", default=None, help="Scenario id (default: config defaultScenario or normal)")
    p_add.add_argument("--target", default=None, help="Stable element data-pb-id to anchor the note to (optional)")
    p_add.add_argument("--label", default=None, help="Human label for the target (defaults to --target)")
    p_add.add_argument("--status", default="open", choices=["open", "resolved", "deferred"], help="Initial status (default: open)")
    p_add.add_argument("--by", default="agent", choices=["agent", "user"], help="Author (default: agent)")
    p_add.set_defaults(func=cmd_add_note)

    p_md = sub.add_parser(
        "export-md",
        help="Render feedback.json to a structured Markdown report",
        description="Render Markdown on demand from feedback.json (stdout by default; --out writes a file).",
    )
    p_md.add_argument("dir", help="Workbench directory")
    p_md.add_argument(
        "--status", default="all", choices=["all", "open", "resolved", "deferred"], help="Filter by status"
    )
    p_md.add_argument("--version", default=None, help="Filter by version id")
    p_md.add_argument("--out", default="-", help="Output path, or '-' for stdout (default)")
    p_md.set_defaults(func=cmd_export_md)

    p_handoff = sub.add_parser(
        "handoff",
        help="Render the approved UI decision handoff packet",
        description=(
            "Choose the approved version, summarize resolved/deferred/open notes, and emit "
            "a Markdown handoff packet (stdout by default; --out writes a file)."
        ),
    )
    p_handoff.add_argument("dir", help="Workbench directory")
    p_handoff.add_argument("--approved", default=None, help="Approved version id (e.g. v3)")
    p_handoff.add_argument("--write-config", action="store_true", help="Store approvedVersion in protobench.config.js")
    p_handoff.add_argument("--out", default="-", help="Output file path, or '-' for stdout (default)")
    p_handoff.add_argument("--screenshots", action="store_true", help="Capture clean screenshots of the approved version")
    p_handoff.add_argument("--screenshots-dir", default=None, help="Directory for handoff screenshots")
    p_handoff.add_argument("--viewports", default="1440x900", help="Comma list of WxH viewports for handoff screenshots")
    p_handoff.add_argument("--browser", default=None, help="Path to Edge/Chrome/Chromium executable")
    p_handoff.add_argument("--wait-ms", type=int, default=350, help="Settle delay after navigation (default: 350)")
    p_handoff.add_argument("--timeout", type=float, default=20.0, help="Per-step timeout in seconds (default: 20)")
    p_handoff.add_argument("--json", action="store_true", help="Emit structured JSON instead of Markdown")
    p_handoff.set_defaults(func=cmd_handoff)

    p_dig = sub.add_parser(
        "digest",
        help="Compute SHA-256 digests of each version's files (matches snapshots.js)",
        description="Compute version digests and (with --write) store them in protobench.config.js.",
    )
    p_dig.add_argument("dir", help="Workbench directory")
    p_dig.add_argument("--version", default=None, help="Only compute for this version id")
    p_dig.add_argument("--write", action="store_true", help="Store digests in protobench.config.js")
    p_dig.set_defaults(func=cmd_digest)

    p_shot = sub.add_parser(
        "screenshot",
        help="Capture multi-viewport screenshots + layout audit (zero-dependency CDP)",
        description=(
            "Launch Edge/Chrome headless and capture PNGs for versions x scenarios x pages x viewports "
            "with an automated overflow / clipping / console-error audit. Pure-Python CDP over stdlib."
        ),
    )
    p_shot.add_argument("dir", help="Workbench directory")
    p_shot.add_argument("--versions", default="latest", help="latest | all | v1,v2 (default: latest)")
    p_shot.add_argument("--scenarios", default="first", help="first | all | normal,crowded (default: first)")
    p_shot.add_argument("--pages", default="all", help="all | page/section,... (default: all)")
    p_shot.add_argument(
        "--viewports",
        default=",".join(DEFAULT_SCREENSHOT_VIEWPORTS),
        help="Comma list of WxH, preset ids, or 'all' (default: 1440x900,1280x800,390x844)",
    )
    p_shot.add_argument("--out", default=None, help="Output directory (default: <dir>/_screenshots)")
    p_shot.add_argument("--browser", default=None, help="Path to Edge/Chrome/Chromium executable")
    p_shot.add_argument("--wait-ms", type=int, default=350, help="Settle delay after navigation (default: 350)")
    p_shot.add_argument("--timeout", type=float, default=20.0, help="Per-step timeout in seconds (default: 20)")
    p_shot.add_argument(
        "--fail-on-error",
        action="store_true",
        help="Exit 1 if any overflow, clipping, console/page error, or blank page is detected",
    )
    p_shot.set_defaults(func=cmd_screenshot)

    p_clean = sub.add_parser(
        "clean",
        help="Safely remove a generated workbench directory",
        description="Delete a protobench workbench after verifying it carries the shell marker.",
    )
    p_clean.add_argument("dir", help="Workbench directory to remove")
    p_clean.add_argument("--dry-run", action="store_true", help="Show what would be removed")
    p_clean.add_argument(
        "--keep-feedback",
        default=None,
        help="Archive feedback to <dest> when --yes is passed (.md renders Markdown); refused if inside <dir>",
    )
    p_clean.add_argument("--yes", action="store_true", help="Actually delete (required)")
    p_clean.set_defaults(func=cmd_clean)

    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "command", None) or not hasattr(args, "func"):
        parser.print_help()
        return 1
    try:
        return int(args.func(args) or 0)
    except SystemExit:
        raise
    except KeyboardInterrupt:
        sys.stderr.write("\ninterrupted\n")
        return 130
    except BrokenPipeError:
        return 0
    except Exception as exc:
        sys.stderr.write(f"error: {exc}\n")
        return 1


if __name__ == "__main__":
    sys.exit(main())
