#!/usr/bin/env python3
"""protobench workbench server - zero-dependency Python 3.9+ stdlib.

Run from any scaffolded prototype directory:

    python serve.py [--port 18474] [--no-open]

The workbench stores its feedback in ONE place on disk: ``feedback.json``
(schema v2). Markdown (``feedback.md``) is generated on demand in the
browser and is NEVER written to disk by this server.

Endpoints:
    GET  /api/health    -> {"ok": true, "tool": "protobench", "version": "1.2.0", "shell": "protobench-v1"}
    GET  /api/feedback  -> {"mode": "server", "file": "feedback.json", "mtimeMs": int, "data": v2}
    POST /api/feedback  -> {"ok": true, "count": int, "mtimeMs": int, "updatedAt": iso}
    GET  /<path>        -> static files from the prototype directory
"""

from __future__ import annotations

import argparse
import base64
import hashlib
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
import urllib.request
import webbrowser
from datetime import datetime, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

ROOT = Path(__file__).resolve().parent
FEEDBACK_FILE = ROOT / "feedback.json"
FEEDBACK_LOCK = threading.Lock()
SCREENSHOT_LOCK = threading.Lock()
# When serve.py runs straight from the skill assets dir (``<skill>/assets/shell``),
# the workbench's project directory is the current working directory when it
# looks like a scaffolded project (has versions/ or feedback.json or a config).
if not (ROOT / "versions").is_dir() and not (ROOT / "feedback.json").is_file():
    _cwd = Path.cwd()
    if (_cwd / "versions").is_dir() or (_cwd / "feedback.json").is_file() or (_cwd / "protobench.config.js").is_file():
        ROOT = _cwd.resolve()
        FEEDBACK_FILE = ROOT / "feedback.json"
TOOL = "protobench"
VERSION = "1.2.0"
SHELL_MARKER = "protobench-v1"
SCHEMA_VERSION = 2
DEFAULT_PORT = 18474
MAX_BODY_BYTES = 8 * 1024 * 1024
MAX_NOTES = 2000
MAX_TEXT = 4000
MAX_DEPTH = 8
MAX_ARRAY = 128
MAX_KEYS = 64
API_MAX_BODY_BYTES = 1024 * 1024
API_CONTROL_CAP = 64
API_MAX_DIM = 3840
API_MIN_DIM = 240
API_TIMEOUT = 20.0

FORBIDDEN_KEYS = {"__proto__", "constructor", "prototype"}
STATUSES = ("open", "resolved", "deferred")
AUTHORS = ("user", "agent")
MAX_MESSAGES = 200

MIME_TYPES = {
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

ID_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,200}$")
HOST_PORT_RE = re.compile(r"^\d{1,5}$")
ALLOWED_HOSTS = {"127.0.0.1", "localhost", "[::1]"}


def iso_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def clean_value(value, depth: int = 0):
    """Keep only bounded plain JSON data. Returns None for rejected values."""
    if value is None or isinstance(value, (bool, int)):
        return value
    if isinstance(value, float):
        if value != value or value in (float("inf"), float("-inf")):
            return None
        return int(value) if value.is_integer() else value
    if isinstance(value, str):
        return value[:MAX_TEXT]
    if depth >= MAX_DEPTH:
        return None
    if isinstance(value, list):
        out = []
        for item in value[:MAX_ARRAY]:
            cleaned = clean_value(item, depth + 1)
            if cleaned is not None:
                out.append(cleaned)
        return out
    if isinstance(value, dict):
        out = {}
        count = 0
        for key, item in value.items():
            if count >= MAX_KEYS:
                break
            if not isinstance(key, str) or key in FORBIDDEN_KEYS:
                continue
            cleaned = clean_value(item, depth + 1)
            if cleaned is not None:
                out[key] = cleaned
                count += 1
        return out
    return None


def clean_str(value) -> str:
    if isinstance(value, (str, int, float)) and not isinstance(value, bool):
        return str(value)
    return ""


def clean_id(value: str, fallback: str) -> str:
    text = re.sub(r"[^A-Za-z0-9_.:-]", "-", str(value or ""))[:140].strip("-")
    return text or fallback


def clean_status(value) -> str:
    return value if isinstance(value, str) and value in STATUSES else "open"


def clean_resolved_state(value):
    """Sanitize ``resolution.resolvedState`` (mirrors workbench.js sanitizeState).

    Preserves every valid plain-JSON state key — ``page`` / ``section`` plus
    custom interactive keys (drawerOpen, selectedId, filter, loggedIn, ...) —
    within clean_value's depth/size bounds. Returns None when nothing usable
    remains. A legacy ``resolvedRoute`` string ("page" or "page/section") is
    accepted when no usable resolvedState object is present.
    """
    if isinstance(value, dict):
        cleaned = clean_value(value)
        if isinstance(cleaned, dict) and cleaned:
            return cleaned
    if isinstance(value, str):
        route = value.strip()
        if route.endswith("/"):
            route = route[:-1]
        page, sep, section = route.partition("/")
        page = page.strip()
        section = section.strip()
        if not page or (sep and not section) or "/" in section:
            return None
        state = {"page": page}
        if section:
            state["section"] = section
        return clean_value(state)
    return None


def clean_resolution(value):
    if not isinstance(value, dict):
        return None
    summary = value.get("summary")
    if not isinstance(summary, str):
        summary = ""
    resolved_in = value.get("resolvedInVersion")
    if not isinstance(resolved_in, str) or not ID_RE.match(resolved_in):
        resolved_in = None
    resolved_at = value.get("resolvedAt")
    if not isinstance(resolved_at, str) or not resolved_at:
        resolved_at = iso_now()
    by = value.get("by") if value.get("by") in ("agent", "user") else "user"
    out = {
        "summary": summary[:4000],
        "resolvedInVersion": resolved_in,
        "resolvedAt": resolved_at,
        "by": by,
    }
    resolved_state = clean_resolved_state(value.get("resolvedState"))
    if resolved_state is None:
        # Legacy alias: a "page/section" route string recorded instead of an object.
        resolved_state = clean_resolved_state(value.get("resolvedRoute"))
    if resolved_state:
        out["resolvedState"] = resolved_state
    return out


def normalize_message(raw, ordinal: int, fallback_created: str):
    """Normalize one chat-style round message. Returns None when unusable."""
    if not isinstance(raw, dict):
        return None
    raw_id = raw.get("id")
    if not isinstance(raw_id, str) or not ID_RE.match(raw_id):
        raw_id = f"msg-{ordinal}"
    text = clean_str(raw.get("text")).strip()[:MAX_TEXT]
    if not text:
        return None
    author = raw.get("author") if raw.get("author") in AUTHORS else "user"
    version_raw = raw.get("version")
    version = version_raw.strip()[:80] if isinstance(version_raw, str) and version_raw.strip() else None
    created = clean_str(raw.get("createdAt"))[:80] or fallback_created
    updated = clean_str(raw.get("updatedAt"))[:80] or created
    out = {
        "id": raw_id,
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


def normalize_messages(raw, fallback_created: str = ""):
    """Normalize a note's ``messages`` list (bounded, unique ids)."""
    if not isinstance(raw, list):
        return []
    base = clean_str(fallback_created)[:80] or iso_now()
    out, seen = [], set()
    for index, item in enumerate(raw[:MAX_MESSAGES]):
        msg = normalize_message(item, index + 1, base)
        if msg is None:
            continue
        if msg["id"] in seen:
            msg["id"] = f"msg-{index + 1}-{msg['id']}"[:200]
        while msg["id"] in seen:
            msg["id"] += "x"
        seen.add(msg["id"])
        out.append(msg)
    return out


def normalize_note(entry, ordinal: int):
    """Normalize one note. Accepts the shell v2 shape and legacy aliases.

    Legacy aliases (mirrors protobench.py's ``_normalize_note``):
    comment->text, target.pbId->anchor.noteId, target.label->anchor.noteLabel,
    target.tag/role/text->anchor.*, visual->anchor (rect/styles/stateAnchors/
    viewport/scroll), page/section->state. Notes without ``messages`` are
    auto-migrated to the chat-style round history (msg-1 from the original
    text + optional msg-2 from the resolution summary).
    """
    if not isinstance(entry, dict):
        return None
    raw_id = entry.get("id")
    if not isinstance(raw_id, str) or not ID_RE.match(raw_id):
        raw_id = f"note-{ordinal:04d}"

    # ---- anchor: shell shape + legacy target/visual shape ----
    anchor_raw = entry.get("anchor") if isinstance(entry.get("anchor"), dict) else {}
    anchor = dict(anchor_raw)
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
    viewport = clean_value(viewport) if isinstance(viewport, dict) else {}

    state = entry.get("state") if isinstance(entry.get("state"), dict) else {}
    if not state and ("page" in entry or "section" in entry):
        state = {"page": clean_str(entry.get("page")), "section": clean_str(entry.get("section"))}
    state = clean_value(state) if isinstance(state, dict) else {}
    anchor_clean = clean_value(anchor) if isinstance(anchor, dict) else {}

    text = entry.get("text")
    if text is None:
        text = entry.get("comment")
    text = clean_str(text)[:MAX_TEXT]

    resolution = entry.get("resolution") if isinstance(entry.get("resolution"), dict) else None
    resolution = clean_resolution(resolution) if resolution is not None else None

    status = entry.get("status")
    if status not in STATUSES:
        status = "open"
    created = entry.get("createdAt") if isinstance(entry.get("createdAt"), str) and entry.get("createdAt") else iso_now()
    updated = entry.get("updatedAt") if isinstance(entry.get("updatedAt"), str) and entry.get("updatedAt") else created
    created = created[:80]
    updated = updated[:80]

    # ---- multi-round chat messages (v1.2.0) ----
    raw_author = entry.get("author")
    version_value = clean_str(entry.get("version"))[:80]
    messages = normalize_messages(entry.get("messages"), created)
    if not messages:
        author = raw_author if raw_author in AUTHORS else "user"
        messages.append({
            "id": "msg-1",
            "author": author,
            "version": version_value or None,
            "text": text,
            "createdAt": created,
            "updatedAt": created,
        })
        res_summary = clean_str(resolution.get("summary")).strip() if isinstance(resolution, dict) else ""
        if resolution is not None and res_summary:
            res_at = (resolution.get("resolvedAt") or updated)[:80]
            res_ver = resolution.get("resolvedInVersion") if isinstance(resolution.get("resolvedInVersion"), str) and resolution.get("resolvedInVersion") else None
            second = {
                "id": "msg-2",
                "author": resolution.get("by") if resolution.get("by") in AUTHORS else "agent",
                "version": res_ver or version_value or None,
                "text": res_summary[:MAX_TEXT],
                "createdAt": res_at,
                "updatedAt": res_at,
            }
            if status in ("resolved", "deferred"):
                second["statusChange"] = status
            messages.append(second)
    # note.author defaults from messages[0].author (else "user").
    author_out = raw_author if raw_author in AUTHORS else (messages[0]["author"] if messages else "user")
    # note.text stays synced with messages[0].text for legacy readers/tooltips.
    text_out = messages[0]["text"] if messages else text

    return {
        "id": clean_id(raw_id, f"note-{ordinal:04d}"),
        "status": status,
        "createdAt": created,
        "updatedAt": updated,
        "version": version_value,
        "scenario": clean_str(entry.get("scenario"))[:80],
        "viewport": viewport if isinstance(viewport, dict) else {},
        "scene": clean_str(entry.get("scene"))[:600],
        "state": state if isinstance(state, dict) else {},
        "anchor": anchor_clean if isinstance(anchor_clean, dict) else {},
        "text": text_out,
        "author": author_out,
        "messages": messages,
        "resolution": resolution,
    }


def normalize_feedback(raw, project_id: str | None = None) -> dict:
    """Upgrade a legacy flat array (or a partial/wrapped object) to schema v2."""
    data = raw
    if isinstance(data, list):
        data = {"notes": data}
    if isinstance(data, str):
        cleaned = clean_value(data)
        data = {"notes": cleaned} if isinstance(cleaned, list) else {}
    if not isinstance(data, dict):
        data = {}
    notes_in = data.get("notes")
    if not isinstance(notes_in, list):
        notes_in = []
    notes, seen = [], set()
    for index, entry in enumerate(notes_in[:MAX_NOTES]):
        note = normalize_note(entry, index + 1)
        if note is None:
            continue
        if note["id"] in seen:
            note["id"] = f"note-{index + 1}-{note['id']}"[:200]
        while note["id"] in seen:
            note["id"] += "x"
        seen.add(note["id"])
        notes.append(note)
    project = data.get("projectId") if isinstance(data.get("projectId"), str) and data.get("projectId") else project_id
    if not isinstance(project, str) or not project:
        project = "protobench"
    updated_at = data.get("updatedAt") if isinstance(data.get("updatedAt"), str) and data.get("updatedAt") else iso_now()
    return {
        "schemaVersion": SCHEMA_VERSION,
        "projectId": project[:120],
        "updatedAt": updated_at,
        "notes": notes,
    }


def pick_port(preferred: int) -> int:
    for port in (preferred, 0):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            try:
                sock.bind(("127.0.0.1", port))
                return sock.getsockname()[1]
            except OSError:
                continue
    raise RuntimeError("no local TCP port available")


# ---------------------------------------------------------------------------
# One-click Demo screenshot API (``POST /api/screenshot``, self-contained)
# ---------------------------------------------------------------------------


def _slug(value: str) -> str:
    text = re.sub(r"[^A-Za-z0-9]+", "-", (value or "").strip().lower())
    text = re.sub(r"-{2,}", "-", text).strip("-")
    return text or "protobench"


class _WSError(Exception):
    pass


class _CDPClient:
    """Minimal RFC 6455 client over a TCP socket (pure stdlib) for CDP."""

    _GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"

    def __init__(self, ws_url: str, timeout: float = 20.0) -> None:
        self.ws_url = ws_url
        self.timeout = timeout
        self.sock = None
        self._buffer = bytearray()
        self._next_id = 0

    def connect(self):
        parsed = urlparse(self.ws_url)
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
                f"GET {path} HTTP/1.1\r\nHost: {host}:{port}\r\nUpgrade: websocket\r\n"
                f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n"
            ).encode("ascii")
            raw.sendall(headers)
            buf = bytearray()
            while b"\r\n\r\n" not in buf:
                chunk = raw.recv(4096)
                if not chunk:
                    raise _WSError("connection closed during websocket handshake")
                buf.extend(chunk)
                if len(buf) > 65536:
                    raise _WSError("oversized handshake response")
            head, remainder = bytes(buf).split(b"\r\n\r\n", 1)
            status_line = head.split(b"\r\n", 1)[0].decode("latin-1", errors="replace")
            if "101" not in status_line:
                raise _WSError(f"websocket handshake failed: {status_line}")
            hdrs = {}
            for line in head.split(b"\r\n")[1:]:
                if b":" in line:
                    k, v = line.split(b":", 1)
                    hdrs[k.strip().lower().decode("latin-1")] = v.strip().decode("latin-1")
            expect = base64.b64encode(hashlib.sha1((key + self._GUID).encode("ascii")).digest()).decode("ascii")
            if hdrs.get("sec-websocket-accept", "") != expect:
                raise _WSError("websocket accept mismatch")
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
        sock, self.sock = self.sock, None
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

    def _set_timeout(self, value):
        if self.sock is None:
            return None
        try:
            prev = self.sock.gettimeout()
            self.sock.settimeout(value)
            return prev
        except OSError:
            return None

    def _send_frame(self, opcode: int, payload: bytes) -> None:
        sock = self.sock
        if sock is None:
            raise _WSError("websocket is not connected")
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
            raise _WSError("websocket is not connected")
        while len(self._buffer) < n:
            want = max(65536, n - len(self._buffer))
            chunk = sock.recv(min(want, 4 * 1024 * 1024) if want else 65536)
            if not chunk:
                raise _WSError("websocket closed by peer")
            self._buffer.extend(chunk)
        out = bytes(self._buffer[:n])
        del self._buffer[:n]
        return out

    def _recv_frame(self):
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
        fragments = []
        while True:
            opcode, fin, payload = self._recv_frame()
            if opcode == 0x8:
                raise _WSError("websocket closed by peer")
            if opcode == 0x9:
                self._send_frame(0xA, payload)
                continue
            if opcode == 0xA:
                continue
            if opcode in (0x1, 0x2, 0x0):
                fragments.append(payload)
                if fin:
                    return b"".join(fragments).decode("utf-8", errors="replace")

    def send_json(self, obj) -> None:
        self._send_frame(0x1, json.dumps(obj, ensure_ascii=False).encode("utf-8"))

    def call(self, method: str, params=None, timeout=None, on_event=None):
        self._next_id += 1
        msg_id = self._next_id
        payload = {"id": msg_id, "method": method}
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
                        raise _WSError(f"CDP {method} failed: {msg['error']}")
                    return msg.get("result") or {}
                if "method" in msg and on_event is not None:
                    try:
                        on_event(msg)
                    except Exception:
                        pass
        finally:
            if prev_timeout is not None:
                self._set_timeout(prev_timeout)

    def drain_events(self, duration: float):
        events = []
        deadline = time.time() + duration
        while time.time() < deadline:
            remaining = max(0.001, deadline - time.time())
            try:
                self._set_timeout(min(remaining, 0.2))
                raw = self.recv_message()
            except (socket.timeout, TimeoutError):
                continue
            except _WSError:
                break
            try:
                msg = json.loads(raw)
            except json.JSONDecodeError:
                continue
            if "method" in msg:
                events.append(msg)
        return events


def _http_json(url: str, timeout: float = 5.0):
    req = urllib.request.Request(url, headers={"Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def _browser_candidates():
    candidates = []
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
            if root:
                for rel in rels:
                    candidates.append(os.path.join(root, rel))
    elif sys.platform == "darwin":
        candidates.extend([
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
            "/Applications/Chromium.app/Contents/MacOS/Chromium",
            "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser",
            os.path.expanduser("~/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
            os.path.expanduser("~/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"),
        ])
        for name in ("google-chrome", "chromium", "microsoft-edge", "chrome"):
            p = shutil.which(name)
            if p:
                candidates.append(p)
    else:
        for name in (
            "google-chrome", "google-chrome-stable", "chromium", "chromium-browser",
            "microsoft-edge", "microsoft-edge-stable", "brave-browser",
        ):
            p = shutil.which(name)
            if p:
                candidates.append(p)
    return candidates


def _find_browser():
    env_browser = os.environ.get("PROTOBENCH_BROWSER")
    if env_browser:
        p = Path(env_browser).expanduser()
        if p.is_file():
            return str(p)
        found = shutil.which(env_browser)
        if found:
            return found
    for c in _browser_candidates():
        try:
            if c and Path(c).is_file():
                return c
        except OSError:
            continue
    return None


# Chromium features disabled on Windows. On a fresh Windows profile Chromium
# probes the Windows credential provider with a blank password (LogonUser),
# which logs Security Event 4625 (failed logon) and, on hosts with an account
# lockout threshold, can lock the signed-in account (Event 4740). Upstream:
# Chromium #541310282 / #562403601. Both features are optional autofill UX and
# irrelevant to headless screenshots, so they are turned off on win32 only.
_WIN_DISABLE_FEATURES = ("AutofillAiWalletPrivatePasses", "AutofillAmbientAutofill")


def _merge_disable_features(flags, features):
    """Merge ``features`` into an existing ``--disable-features=...`` flag.

    Chromium honours only the last ``--disable-features`` switch on the
    command line, so appending a second one would silently drop every feature
    the caller already disabled. Instead this merges and de-duplicates into
    the existing flag (preserving its order and original spelling), or appends
    a new ``--disable-features=<csv>`` flag when none is present.
    """
    wanted = []
    for feat in features:
        name = str(feat).strip()
        if name and name not in wanted:
            wanted.append(name)
    if not wanted:
        return list(flags)
    merged = list(flags)
    prefix = "--disable-features="
    index = None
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


def _headless_launch_flags():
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
    flags = []
    if sys.platform.startswith("linux"):
        is_root = False
        try:
            is_root = os.geteuid() == 0
        except (AttributeError, OSError):
            is_root = False
        if is_root or os.environ.get("PROTOBENCH_NO_SANDBOX") or os.environ.get("CI"):
            flags.append("--no-sandbox")
    if sys.platform == "win32":
        flags = _merge_disable_features(flags, _WIN_DISABLE_FEATURES)
    return flags


def _launch_browser(browser_path: str, profile_dir: Path):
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
    popen_kwargs = {"stdout": subprocess.DEVNULL, "stderr": subprocess.PIPE, "stdin": subprocess.DEVNULL}
    if sys.platform == "win32":
        popen_kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(
            subprocess, "CREATE_NEW_PROCESS_GROUP", 0
        )
    try:
        proc = subprocess.Popen(args, **popen_kwargs)
    except OSError as exc:
        raise RuntimeError(f"could not launch browser '{browser_path}': {exc}") from exc
    port_holder = {"port": None}
    found_event = threading.Event()

    def _reader():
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
    port = None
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
        terminate_browser(proc)
        raise RuntimeError("headless browser did not report a DevTools port within 25s")
    return proc, port


def _kill_process_tree(proc) -> None:
    if proc is None or os.name != "nt":
        return
    try:
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5,
        )
    except Exception:
        pass


def terminate_browser(proc) -> None:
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
    if os.name == "nt":
        _kill_process_tree(proc)
    try:
        if proc.stderr:
            proc.stderr.close()
    except Exception:
        pass


API_RESTORE_JS = r"""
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


def _capture_pure_demo_png(browser_path, url, width, height, state, control_history, scroll, timeout=API_TIMEOUT):
    profile_dir = Path(tempfile.mkdtemp(prefix="protobench-api-profile-"))
    proc = None
    client = None
    try:
        proc, port = _launch_browser(browser_path, profile_dir)
        target_ws = ""
        deadline = time.time() + 15.0
        last_err = None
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

        nav_events = []
        result = client.call("Page.navigate", {"url": url}, timeout=timeout, on_event=nav_events.append)
        if result.get("errorText"):
            raise RuntimeError(f"navigation failed: {result['errorText']}")
        loader_id = str(result.get("loaderId") or "")

        def _is_commit(msg):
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
            for msg in client.drain_events(0.05):
                if _is_commit(msg):
                    committed = True
                if msg.get("method") == "Page.loadEventFired":
                    load_seen = True
        while time.time() < deadline:
            try:
                cur = client.call(
                    "Runtime.evaluate", {"expression": "document.readyState", "returnByValue": True}, timeout=timeout
                )
                if (cur.get("result") or {}).get("value") == "complete":
                    break
            except Exception:
                pass
            time.sleep(0.05)

        cfg = {"state": state, "controlHistory": control_history, "scroll": scroll}
        expr = API_RESTORE_JS % json.dumps(cfg, ensure_ascii=False)
        restored = client.call(
            "Runtime.evaluate",
            {"expression": expr, "awaitPromise": True, "returnByValue": True, "userGesture": True},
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
        terminate_browser(proc)
        for _ in range(30):
            try:
                shutil.rmtree(profile_dir)
                break
            except OSError:
                time.sleep(0.1)
        shutil.rmtree(profile_dir, ignore_errors=True)


def _atomic_write_bytes(path: Path, data: bytes) -> None:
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
        last_exc = None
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


def _safe_segment(value, fallback="", max_len=48) -> str:
    text = re.sub(r"[^A-Za-z0-9._-]+", "-", str(value or "").strip())
    text = re.sub(r"-{2,}", "-", text).strip("-.")
    return text[:max_len].strip("-.") or fallback


def _configured_versions() -> list:
    """Version ids from protobench.config.js (empty list when unreadable)."""
    data = _load_config_data()
    if not isinstance(data, dict):
        return []
    raw = data.get("versions")
    if not isinstance(raw, list):
        return []
    ids = []
    for entry in raw:
        vid = entry if isinstance(entry, str) else (entry.get("id") if isinstance(entry, dict) else None)
        vid = str(vid or "").strip()
        if vid and re.fullmatch(r"[A-Za-z0-9._-]+", vid) and vid not in ids:
            ids.append(vid)
    return ids


def _load_config_data():
    """Parse the pure-JSON ``ProtobenchConfig = { ... }`` literal, or None."""
    try:
        src = (ROOT / "protobench.config.js").read_text(encoding="utf-8-sig")
    except OSError:
        return None
    m = re.search(r"ProtobenchConfig\s*=\s*\{", src)
    if not m:
        return None
    start = src.index("{", m.start())
    depth, i, n, state = 0, start, len(src), "code"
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
                state = "line"
                i += 1
            elif ch == "/" and nxt == "*":
                state = "block"
                i += 1
            elif ch in "{[":
                depth += 1
            elif ch in "}]":
                depth -= 1
                if depth == 0 and ch == "}":
                    try:
                        data = json.loads(src[start : i + 1])
                    except ValueError:
                        return None
                    return data if isinstance(data, dict) else None
            i += 1
            continue
        if state == "line":
            if ch == "\n":
                state = "code"
            i += 1
            continue
        if state == "block":
            if ch == "*" and nxt == "/":
                state = "code"
                i += 1
            i += 1
            continue
        if ch == "\\" and i + 1 < n:
            i += 2
            continue
        if (state == "double" and ch == '"') or (state == "single" and ch == "'") or (state == "template" and ch == "`"):
            state = "code"
        i += 1
    return None


def _project_id_for_api() -> str:
    data = _load_config_data()
    if isinstance(data, dict):
        for key in ("id", "projectId"):
            val = data.get(key)
            if isinstance(val, str) and val.strip():
                return val.strip()
    return _slug(ROOT.name)


def _resolve_entry(version: str):
    """Resolve versions/<version>/index.html safely inside ROOT."""
    try:
        target = (ROOT / "versions" / version / "index.html").resolve()
        target.relative_to(ROOT.resolve())
        if target.is_file():
            return target.relative_to(ROOT.resolve()).as_posix()
    except (ValueError, OSError):
        return None
    return None


def execute_screenshot_request(root: Path, server_port: int, body: dict, *, project_id: str):
    root = Path(root).resolve()
    if not isinstance(body, dict):
        return HTTPStatus.BAD_REQUEST, {"ok": False, "error": "expected a JSON object"}
    version = body.get("version")
    if not isinstance(version, str) or not version.strip():
        return HTTPStatus.BAD_REQUEST, {"ok": False, "error": "missing required 'version'"}
    version = version.strip()
    if not re.fullmatch(r"[A-Za-z0-9._-]+", version) or version in (".", ".."):
        return HTTPStatus.BAD_REQUEST, {"ok": False, "error": "invalid 'version' id"}
    configured = _configured_versions()
    if configured and version not in configured:
        return HTTPStatus.BAD_REQUEST, {"ok": False, "error": f"unknown version '{version}'"}
    rel_entry = _resolve_entry(version)
    if not rel_entry:
        if not configured and not (root / "versions" / version).is_dir():
            return HTTPStatus.BAD_REQUEST, {"ok": False, "error": f"unknown version '{version}'"}
        return HTTPStatus.BAD_REQUEST, {"ok": False, "error": f"version '{version}' has no entry HTML"}
    scenario = body.get("scenario")
    scenario = scenario.strip()[:80] if isinstance(scenario, str) and scenario.strip() else ""
    save_to = body.get("saveTo")
    if save_to in (None, ""):
        save_to = "project"
    if save_to not in ("project", "bytes"):
        return HTTPStatus.BAD_REQUEST, {"ok": False, "error": "saveTo must be 'project' or 'bytes'"}

    def _dim(val, default):
        if isinstance(val, bool) or val is None:
            return default
        try:
            num = int(float(val))
        except (TypeError, ValueError):
            return default
        return max(API_MIN_DIM, min(API_MAX_DIM, num))

    width = _dim(body.get("width"), 1440)
    height = _dim(body.get("height"), 900)
    state = body.get("state") if isinstance(body.get("state"), dict) else None
    control_history = []
    raw_controls = body.get("controlHistory")
    if isinstance(raw_controls, list):
        for entry in raw_controls[:API_CONTROL_CAP]:
            if isinstance(entry, dict) and isinstance(entry.get("id"), str) and entry.get("id").strip():
                control_history.append({"id": entry["id"][:200], "value": entry.get("value")})
    scroll = None
    raw_scroll = body.get("scroll")
    if isinstance(raw_scroll, dict):
        def _num(v):
            try:
                return 0.0 if isinstance(v, bool) else float(v)
            except (TypeError, ValueError):
                return 0.0
        scroll = {"x": _num(raw_scroll.get("x")), "y": _num(raw_scroll.get("y"))}

    browser_path = _find_browser()
    if not browser_path:
        return HTTPStatus.INTERNAL_SERVER_ERROR, {
            "ok": False,
            "error": (
                "no Chromium-based browser (Chrome / Edge / Chromium / Brave) found for the "
                "server-side Demo screenshot. Install one, or set PROTOBENCH_BROWSER=<path>, "
                "or use the browser-side screenshot option in the workbench."
            ),
        }
    url = f"http://127.0.0.1:{int(server_port)}/{urllib.parse.quote(rel_entry, safe='/')}"
    if scenario:
        url += "?" + urllib.parse.urlencode({"scenario": scenario})

    stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime())
    parts = [_safe_segment(project_id, "protobench", 60), _safe_segment(version, "v", 32)]
    if scenario:
        parts.append(_safe_segment(scenario, "", 32))
    page_seg = _safe_segment(state.get("page"), "", 32) if isinstance(state, dict) else ""
    if page_seg:
        parts.append(page_seg)
    parts.append(f"{width}x{height}")
    filename = "-".join(parts) + f"-{stamp}.png"
    if not re.fullmatch(r"[A-Za-z0-9._-]+\.png", filename) or ".." in filename:
        return HTTPStatus.INTERNAL_SERVER_ERROR, {"ok": False, "error": "could not build a safe screenshot filename"}

    def _run():
        try:
            png = _capture_pure_demo_png(browser_path, url, width, height, state, control_history, scroll)
        except Exception as exc:
            return HTTPStatus.INTERNAL_SERVER_ERROR, {"ok": False, "error": f"screenshot failed: {exc}"}
        if save_to == "bytes":
            return HTTPStatus.OK, {
                "ok": True, "filename": filename, "width": width, "height": height,
                "bytes": len(png), "pngBase64": base64.b64encode(png).decode("ascii"),
            }
        try:
            shots_dir = (root / "_screenshots").resolve()
            shots_dir.mkdir(parents=True, exist_ok=True)
            dest = (shots_dir / filename).resolve()
            dest.relative_to(shots_dir)
            dest.relative_to(root)
            _atomic_write_bytes(dest, png)
        except (ValueError, OSError) as exc:
            return HTTPStatus.INTERNAL_SERVER_ERROR, {"ok": False, "error": f"screenshot write failed: {exc}"}
        return HTTPStatus.OK, {
            "ok": True, "filename": filename, "savedPath": f"_screenshots/{filename}",
            "width": width, "height": height, "bytes": len(png),
        }

    with SCREENSHOT_LOCK:
        return _run()


def atomic_write_text(path: Path, text: str) -> None:
    """Write a sibling temp file, fsync it, then os.replace it into place.

    On Windows a concurrent reader (antivirus, browser) can briefly hold the
    destination open, making ``os.replace`` raise ``PermissionError``; retry a
    few times with a short backoff before giving up.
    """
    fd, tmp_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        last_exc = None
        for attempt in range(6):
            try:
                os.replace(tmp, path)
                last_exc = None
                break
            except PermissionError as exc:
                last_exc = exc
                time.sleep(0.02 * (attempt + 1))
        if last_exc is not None:
            raise last_exc
    except BaseException:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise


def read_feedback() -> dict:
    """Read + normalize feedback.json.

    Only returns an empty v2 doc when the file genuinely does not exist. An
    existing but unreadable/corrupt file raises, so ``GET``/``POST`` can return
    an HTTP 500 JSON error instead of silently wiping the user's notes.
    """
    if not FEEDBACK_FILE.is_file():
        return {"schemaVersion": SCHEMA_VERSION, "projectId": "protobench", "updatedAt": iso_now(), "notes": []}
    raw = json.loads(FEEDBACK_FILE.read_text(encoding="utf-8"))
    return normalize_feedback(raw)


def feedback_mtime() -> int:
    try:
        return int(FEEDBACK_FILE.stat().st_mtime * 1000)
    except OSError:
        return 0


def resolve_static_path(req_path: str) -> str:
    """Map a request path to a relative filesystem path.

    Directory URLs (e.g. ``/versions/v1/``) resolve to their ``index.html``.
    """
    rel = req_path.lstrip("/")
    if rel == "":
        rel = "index.html"
    elif req_path.endswith("/"):
        rel = rel + "index.html"
    return rel


class WorkbenchHTTPServer(ThreadingHTTPServer):
    """Loopback-only workbench server with safe threading defaults."""

    # On Windows SO_REUSEADDR lets a second process silently co-bind the same
    # 127.0.0.1:port; only use it on POSIX where it merely recycles TIME_WAIT.
    allow_reuse_address = os.name != "nt"
    daemon_threads = True


class WorkbenchHandler(BaseHTTPRequestHandler):
    server_version = f"{TOOL}-workbench/{VERSION}"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt: str, *args) -> None:
        pass

    # ---- helpers -------------------------------------------------------
    def _allowed_host(self) -> bool:
        """DNS-rebinding defense-in-depth: only loopback Host headers allowed."""
        host = (self.headers.get("Host") or "").strip().lower()
        if not host:
            return True
        if host.startswith("["):
            end = host.find("]")
            if end < 0:
                return False
            name, rest = host[: end + 1], host[end + 1 :]
            if rest and not (rest.startswith(":") and HOST_PORT_RE.match(rest[1:])):
                return False
            return name in ALLOWED_HOSTS
        name, sep, port_part = host.partition(":")
        if sep and not HOST_PORT_RE.match(port_part):
            return False
        return name in ALLOWED_HOSTS

    def _allowed_origin(self) -> bool:
        origin = self.headers.get("Origin")
        if not origin:
            return True
        port = self.server.server_port
        return origin in (
            f"http://127.0.0.1:{port}",
            f"http://localhost:{port}",
            f"http://[::1]:{port}",
        )

    def _send_bytes(self, code: int, body: bytes, content_type: str, extra: dict | None = None) -> None:
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Length", str(len(body)))
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

    def _send_json(self, code: int, payload: object) -> None:
        body = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
        self._send_bytes(code, body, "application/json; charset=utf-8")

    def _error_json(self, code: int, message: str) -> None:
        self._send_json(code, {"ok": False, "error": message})

    # ---- GET -----------------------------------------------------------
    def do_HEAD(self) -> None:
        self.do_GET()

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        req_path = unquote(parsed.path)

        if req_path.startswith("/api/") and not self._allowed_host():
            self._error_json(HTTPStatus.FORBIDDEN, "host not allowed")
            return

        if req_path == "/favicon.ico":
            # Answer the browser's automatic favicon probe with 204 (matches the
            # CLI WorkbenchHTTPServer) so it never logs a 404 console error.
            self._send_bytes(HTTPStatus.NO_CONTENT, b"", "image/x-icon")
            return

        if req_path == "/api/health":
            self._send_json(
                HTTPStatus.OK,
                {"ok": True, "tool": TOOL, "version": VERSION, "shell": SHELL_MARKER, "screenshot": True},
            )
            return

        if req_path == "/api/feedback":
            try:
                with FEEDBACK_LOCK:
                    data = read_feedback()
                    mtime_ms = feedback_mtime()
            except (OSError, ValueError, UnicodeDecodeError) as exc:
                self._error_json(HTTPStatus.INTERNAL_SERVER_ERROR, f"feedback.json unreadable: {exc}")
                return
            self._send_json(
                HTTPStatus.OK,
                {
                    "mode": "server",
                    "file": "feedback.json",
                    "mtimeMs": mtime_ms,
                    "data": data,
                },
            )
            return

        if req_path.startswith("/api/"):
            self._error_json(HTTPStatus.NOT_FOUND, "unknown endpoint")
            return

        rel = resolve_static_path(req_path)
        try:
            target = (ROOT / rel).resolve()
            target.relative_to(ROOT)
        except (ValueError, OSError):
            self._send_bytes(HTTPStatus.FORBIDDEN, b"Forbidden", "text/plain; charset=utf-8")
            return
        if target.is_dir():
            target = target / "index.html"
        if not target.is_file():
            self._send_bytes(HTTPStatus.NOT_FOUND, b"Not Found", "text/plain; charset=utf-8")
            return

        ctype = MIME_TYPES.get(target.suffix.lower(), "application/octet-stream")
        try:
            raw = target.read_bytes()
        except OSError:
            self._send_bytes(HTTPStatus.INTERNAL_SERVER_ERROR, b"Read Error", "text/plain; charset=utf-8")
            return
        self._send_bytes(HTTPStatus.OK, raw, ctype)

    # ---- POST ----------------------------------------------------------
    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        req_path = unquote(parsed.path)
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
        if length < 0 or length > MAX_BODY_BYTES:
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
            with FEEDBACK_LOCK:
                # Disk is the single source of truth: if feedback.json exists but
                # cannot be parsed, refuse to overwrite it (HTTP 500) unless the
                # incoming body explicitly carries a full document.
                previous = {}
                if FEEDBACK_FILE.is_file():
                    try:
                        previous = read_feedback()
                    except (OSError, ValueError, UnicodeDecodeError) as exc:
                        # Corrupt on disk: only allow recovery via the UI's explicit
                        # "reset/retry" path; normal saves fail loudly.
                        self._error_json(HTTPStatus.INTERNAL_SERVER_ERROR, f"feedback.json unreadable: {exc}")
                        return
                project = body.get("projectId") or previous.get("projectId")
                normalized = normalize_feedback(body, project_id=project if isinstance(project, str) else None)
                if not isinstance(body.get("updatedAt"), str) or not body.get("updatedAt"):
                    normalized["updatedAt"] = iso_now()
                atomic_write_text(FEEDBACK_FILE, json.dumps(normalized, ensure_ascii=False, indent=2) + "\n")
                mtime_ms = feedback_mtime()
        except OSError as exc:
            self._error_json(HTTPStatus.INTERNAL_SERVER_ERROR, f"write failed: {exc}")
            return

        self._send_json(
            HTTPStatus.OK,
            {
                "ok": True,
                "count": len(normalized["notes"]),
                "mtimeMs": mtime_ms,
                "updatedAt": normalized["updatedAt"],
            },
        )

    def _handle_screenshot_post(self) -> None:
        try:
            length = int(self.headers.get("Content-Length", "0") or "0")
        except ValueError:
            self._error_json(HTTPStatus.BAD_REQUEST, "invalid content length")
            return
        if length < 0 or length > API_MAX_BODY_BYTES:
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
            code, payload = execute_screenshot_request(
                ROOT, self.server.server_port, body, project_id=_project_id_for_api()
            )
        except Exception as exc:  # never leak a traceback to the browser
            code, payload = HTTPStatus.INTERNAL_SERVER_ERROR, {"ok": False, "error": f"screenshot failed: {exc}"}
        self._send_json(code, payload)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="protobench workbench server")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help="preferred local port (falls back to any free port)")
    parser.add_argument("--no-open", action="store_true", help="do not open the browser")
    args = parser.parse_args(argv)

    port = pick_port(args.port)
    url = f"http://127.0.0.1:{port}/"
    httpd = WorkbenchHTTPServer(("127.0.0.1", port), WorkbenchHandler)
    # flush=True: stdout is block-buffered when piped (agents/CI/tests), so the
    # bound URL must be flushed immediately instead of on process exit.
    print(f"[protobench] Serving {ROOT}", flush=True)
    print(f"[protobench] URL: {url}", flush=True)
    print(f"[protobench] Feedback store: {FEEDBACK_FILE}", flush=True)
    if not args.no_open:
        try:
            webbrowser.open(url)
        except Exception:
            pass
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        return 0
    finally:
        httpd.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
