[English](README.md) | [简体中文](README.zh-CN.md)

# Protobench

[![CI](https://github.com/annoft/protobench/actions/workflows/ci.yml/badge.svg)](https://github.com/annoft/protobench/actions/workflows/ci.yml)

**An open-source, zero-build, zero-npm-dependency UI decision workbench — for prototyping and reviewing interface designs _before_ AI writes real production code.**

Protobench turns "let's think about the UI first" into a repeatable, interactive loop: a tiny immutable shell hosts your throwaway prototypes as numbered versions (`v1`, `v2`, …), a single `feedback.json` stores every anchored review note, and an Agent Skill (`skills/protobench/`) tells any AI coding agent how to build, screenshot-check, iterate on, and later clean up a prototype — for Web, React, GPUI, Electron, Tauri, Qt, SwiftUI, WPF, and other desktop stacks.

No build step. No `npm install`. Just Python 3.9+ (standard library only); Protobench v1.0.0 — and a browser for the visual workbench.

## Why Protobench exists

- **Decide before you implement.** Explore two or three real, clickable layouts and pick one before production code is written — cheaper than refactoring a committed UI.
- **Feedback stays anchored.** Every note remembers the exact control (`data-pb-id`), its box, computed styles, open drawers/tabs, viewport, and scroll — so a later version can jump straight back to the annotated moment. Persistent canvas pins stay anchored to the version they were authored on, so deleted/merged elements in `v2` never misplace stale `v1` pins onto `v2` — while notes still open/deferred carry forward onto later versions by stable `data-pb-id`.
- **Versions never get mutated.** `v1` stays untouched while `v2`/`v3` address feedback, which makes Split Compare (A vs B) honest and makes the review history auditable.
- **One source of truth.** `feedback.json` (schemaVersion 2) holds every note with an `open` → `resolved`/`deferred` lifecycle. Markdown is rendered on demand, never stored as a second truth.
- **Cross-stack fidelity.** Prototypes are built from the target project's real tokens and real widget capabilities — not web-only effects that cannot ship.

## Feature highlights

| Pillar | What you get |
| --- | --- |
| **Immutable static shell + minimal adapter** | Six shell files (`index.html`, `workbench.css`, `workbench.js`, `bridge.js`, `snapshots.js`, `serve.py`); upgrade them only with `upgrade-shell`. You only write `protobench.config.js` and `versions/vN/`. Works from `file://` or `serve.py`. |
| **Single-source feedback + status machine** | `feedback.json` notes are `open`, `resolved`, or `deferred`; resolutions carry an Agent revision summary, the version the fix landed in, timestamp, and author. UI filters, Copy/Export Markdown, and `export-md` on demand. |
| **Auto-captured visual context + jump-back** | Annotations record target `rect`, key computed styles, ARIA/overlay/tab state anchors, viewport, and scroll. Selecting a note jumps to that version/scenario/page, restores the demo state, and highlights the exact control. |
| **Persistent canvas pins + hover tooltip** | Status-colored markers (`open` amber, `resolved` green, `deferred` slate) sit on the exact annotated element with a clickable corner badge (`#n` / count). Hold the trigger modifier (or Annotate Mode) to see a rich note tooltip ("Click to edit or delete"); trigger-click **any** annotated element (`open`, `resolved` or `deferred`) to jump straight into editing its primary note, with direct **Delete** and `+ Add another note here` right in the dialog. Pins follow the carry-forward version-relevance model (raised here, resolved here, or carried forward while open/deferred; settled-earlier notes stay hidden; cross-version pins resolve by `data-pb-id` only) and toggle via the top-bar **Pins** button or the Command Palette. |
| **Version-relevance drawer, `#onlyVisible` & live connectors** | The Notes drawer's `Relevant to version` chip (`#onlyCurrent`, ON by default) scopes notes to the active pane(s) with a `from vN` badge on carried-forward cards; `Visible on page only` (`#onlyVisible`) keeps only notes whose target is currently visible; live curved SVG Bezier connectors (`#connectorLayer`) link visible demo elements to their cards (status-colored, hover to spotlight, cleared with the drawer / pins off / dialogs). |
| **Split Compare** | Side-by-side `A` vs `B` versions with swap, synchronized scenario/page switching, and pane-aware annotation. |
| **Always-visible off-canvas Demo Simulator** | Declare optional `ProtobenchDemo.controls` + `runControl(id, value)` (actions, toggles, selects) and fire them from the off-canvas Simulator bar — **always visible** (no toggle) while the Demo declares at least 1 control, docked at the **top** by default (`controlsDock: "top" \| "left"`), with 1-click **Top / Left** switching, styled in Protobench's standard palette (no custom accent colour), synchronized in Split Compare and surfaced in the Command Palette. When a Demo declares 0 controls the bar collapses to 0px. The Demo UI stays 100% free of fake simulation buttons. |
| **1-click Pure Demo Screenshot** | Tier 2 toolbar camera button captures the Demo body only (zero shell chrome, zero pins/connectors) via `POST /api/screenshot`, replaying `state` + `controlHistory`. Saves to `<proto>/_screenshots/` by default, or Browser Downloads / a custom folder. Use `handoff --screenshots` to capture approved reference PNGs for the UI decision packet. |
| **Approval badge + handoff packet** | Set `approvedVersion` (via `handoff --write-config`) to mark the accepted version in the workbench. `protobench handoff` renders a decision packet on stdout (or `--out docs/ui-decisions/<slug>.md`): resolved design decisions with rationale, a deferred `- [ ]` backlog, open-note warnings, `specRefs`, and optional approved-only screenshots. |
| **Viewport presets + headless audit** | Built-in Fill, 1280×800, 1440×900, 1920×1080, 1024×768, 768×1024, 390×844 plus custom presets in config. `screenshot` runs headless Chrome/Edge/Chromium across viewports and writes PNGs + an overflow/clipping/console-error `report.md`. |

### Keyboard passthrough & Command Palette philosophy

Protobench never hijacks the prototype's keyboard:

- **100% keyboard passthrough when idle** — zero bare-key shortcuts, zero `Alt+1..9`. Typing, `Space`, `/` and `Esc` reach the demo untouched.
- **Annotate with `Shift+Click`** by default; switch the trigger modifier live from the compact top-bar selector next to **Annotate** (`Shift` / `Alt` / `Ctrl` / `Toggle only`, synced with the Command Palette and persisted), switch on **Annotate Mode** (click without holding a key), or set the default in `protobench.config.js` (`hotkeys.triggerModifier`).
- **Explicit Command Palette** — `Ctrl+Shift+K` (`Cmd+Shift+K` on macOS). It is customizable (record your own chord, must include Ctrl/Cmd or Alt) or disableable, and always returns focus to the demo on action or `Esc`.
- **Auto-detected, extensible UI language** — follows the browser/OS language by default (`"locale": "auto"`), ships `zh-CN` (简体中文) and `en` (English), falls back to `en`, and is switchable live from the Command Palette. Add a new language pack (e.g. `ja`, `ko`, `zh-TW`, `de`, `ar`) via `CONFIG.locales`, `window.ProtobenchLocales`, or `ProtobenchI18n.register(code, pack)` — **zero shell edits**. See `skills/protobench/references/contract.md` §2.1.

## 30-Second Quick Start

Requirements: Python 3.9+ (no pip packages). For screenshots, an installed Chrome, Edge, or Chromium.

```bash
# 1. Serve the included TaskPulse example (v1/v2/v3, normal/crowded/empty, inbox/board/settings)
python protobench.py serve examples/task-pulse
#    → opens http://127.0.0.1:18474/ with open/resolved/deferred notes pre-populated
```

Other ways to open the same example:

```bash
python examples/task-pulse/serve.py          # the server packaged inside the workbench folder
# or simply open examples/task-pulse/index.html in a browser (file:// works too)
```

Try it: switch versions, toggle **Split Compare**, switch scenario/page, then `Shift+Click` any control to add a note; use the notes drawer to filter by status and Copy/Export Markdown.

## Install as an Agent Skill

`skills/protobench/` is a self-contained Agent Skill (`SKILL.md` + `scripts/protobench.py` + `assets/shell/` + `references/`). Install it with one command via [`skills.sh`](https://skills.sh):

```bash
npx skills add annoft/protobench
# preview what will be installed:
npx skills add annoft/protobench --list
```

Prefer offline / zero-node? Copy the whole folder into your harness's skills directory instead:

```bash
# Claude Code (user-level)
cp -r skills/protobench ~/.claude/skills/protobench

# Codex / Antigravity / any Agent Skills-compatible harness: copy into its skills dir, e.g.
cp -r skills/protobench ~/.codex/skills/protobench
```

Once installed, ask your agent to "prototype this UI with Protobench" or "compare two layouts before we implement" — the skill walks it through:

0. **Target-stack fidelity audit** — read the project's real tokens and widget limits (`references/stack-fidelity.md`). Pick the entry mode: full greenfield exploration, or a **scoped redesign** (baseline `v1` from the live UI, only 1–2 affected screens).
1. **Scaffold** — `python <skill>/scripts/protobench.py init <dir> --title "..."`.
2. **Author** `protobench.config.js` + `versions/v1/`, then `v2`, `v3` (never mutate reviewed versions).
3. **Self-check** — `protobench.py screenshot <dir>`, read `report.md`, inspect the PNGs.
4. **Review loop** — `serve <dir>`, read `notes <dir> --status open`, fix in `v(N+1)`, `resolve <dir> <note-id> --status resolved --in-version v(N+1) --summary "..."`; explicitly `defer` anything out of scope.
5. **Handoff & doc sync** — `handoff <dir> --approved vN --write-config` (add `--out docs/ui-decisions/<slug>.md --screenshots` for major features); sync PRD/design docs (`specRefs`) **once**, move deferred items to the backlog, and keep `<dir>` alive while production code is written and verified against `versions/vN/`.
6. **Cleanup** — after production verification, `clean <dir> --dry-run`, then `clean <dir> --yes --keep-feedback docs/ui-decisions.md`.

## Create a New Prototype Workspace

```bash
python protobench.py init ./proto/checkout --title "Checkout redesign" --id checkout-redesign --locale auto
```

Where to put it inside a real repo (priority order):

1. **Repo docs win** — if `AGENTS.md`, `CONTRIBUTING.md`, or existing repo docs specify a prototype directory, use it.
2. **Existing convention** — if the repo already has a `prototypes/` directory, use `prototypes/<slug>/`.
3. **Default** — otherwise use `.protobench/<slug>/` (dot-prefixed, tucked away from production source, and skipped by default by most linters/bundlers such as ESLint, Prettier, Biome, Vite, Cargo, and Ripgrep).

Keep the workspace out of production commits unless the user explicitly asks to version it — prefer `.git/info/exclude` (instead of modifying the tracked `.gitignore` unasked), or check whether `.gitignore` already ignores `.protobench/` / `prototypes/`. Never modify the target project's `package.json`, `Cargo.toml`, `tsconfig.json`, or source tree when prototyping; if placed in a non-dot folder like `prototypes/`, make sure repo-wide linters/formatters don't reformat or fail on the throwaway files.

This writes `index.html`, `workbench.css`, `workbench.js`, `bridge.js`, `snapshots.js`, `serve.py` (immutable shell), a starter `protobench.config.js`, `versions/v1/` (`index.html`, `styles.css`, `app.js`), a `.gitignore` (ignoring `_screenshots/`, `__pycache__/`, `*.pyc`, `*.tmp` so even a committed workspace never stages captures or bytecode), and an empty `feedback.json`.

Then edit only:

1. **`protobench.config.js`** — `catalog` (pages/sections), `scenarios`, `viewports`, `versions`, `hotkeys`; note the audited token sources in a comment at the top of the file or in version `notices`/`labels`.
2. **`versions/vN/`** — real interactive HTML/CSS/JS. Register `window.ProtobenchDemo = { current, go, restore, getStateAnchors?, describeState?, getControls?, runControl? }`, load `<script defer src="../../bridge.js"></script>` last, and mark controls with `data-pb-id` / `data-pb-label` (+ `data-pb-state`, `data-pb-overlay` when relevant). Keep mock/simulation triggers out of the Demo UI — expose them as Simulator controls.

Full schemas: [`skills/protobench/references/contract.md`](skills/protobench/references/contract.md).

### CLI cheat sheet

| Command | Purpose |
| --- | --- |
| `init <dir> [--title ..] [--id ..] [--locale auto\|zh-CN\|en\|<bcp47>] [--force]` | Scaffold shell + config + starter `v1` + `.gitignore` + empty `feedback.json`. `--locale` defaults to `auto` (follow browser/system language); any BCP-47 tag (e.g. `ja`, `ko`, `zh-TW`) is accepted. |
| `upgrade-shell <dir>` | Refresh only the 6 immutable shell files; never touches config, `.gitignore`, versions, or feedback. |
| `serve <dir> [--port 18474] [--no-open]` | Local HTTP workbench with real-time `feedback.json` persistence and `POST /api/screenshot` (pure Demo PNG → `_screenshots/` or base64) (also `python <dir>/serve.py`). |
| `notes <dir> [--status all\|open\|resolved\|deferred] [--version vN] [--json]` | List notes from `feedback.json`. |
| `resolve <dir> <note-id> --status resolved\|deferred\|open [--summary ".."] [--in-version vN] [--by agent\|user]` | Mark a note resolved/deferred/reopened with the Agent revision summary. |
| `export-md <dir> [--status ..] [--version vN] [--out -\|<path>]` | Render Markdown on demand (stdout by default; never auto-writes `feedback.md`). |
| `handoff <dir> [--approved vN] [--write-config] [--out -\|<path>] [--screenshots] [--screenshots-dir <path>] [--viewports 1440x900] [--json]` | Render the approved UI handoff packet (decision summary, resolved decisions, deferred backlog, open-note warning, checklist). stdout by default; `--write-config` stores `approvedVersion`; `--screenshots` captures approved-only pure-Demo references. |
| `screenshot <dir> [--versions latest\|all\|v1,v2] [--scenarios first\|all\|..] [--pages all\|..] [--viewports 1440x900,1280x800,390x844] [--out <dir>/_screenshots] [--browser <path>] [--wait-ms 350] [--timeout 20] [--fail-on-error]` | Headless multi-viewport batch screenshots + DOM overflow/clipping/console-error audit (`report.json`, `report.md`). |
| `digest <dir> [--version vN] [--write]` | Compute/write SHA-256 digests for snapshot verification. |
| `clean <dir> [--dry-run] [--keep-feedback <dest>] [--yes]` | Verify the shell guardrail meta tag, then remove the temporary prototype (optionally archiving `feedback.json` or rendered `.md`). |

`python protobench.py …` from the repo root is a thin wrapper around `skills/protobench/scripts/protobench.py`.

## Keyboard & Annotation Interaction

| Action | How | Notes |
| --- | --- | --- |
| Interact with the demo normally | Any key / click | 100% passthrough when idle; no bare-key shortcuts, no `Alt+1..9`. |
| Add an annotation | `Shift+Click` (default) or the top-bar trigger selector | Trigger modifier: `Shift`, `Alt`, `Ctrl` (`Control`), or `none` (`hotkeys.triggerModifier` sets the default). The Add dialog stays minimal: location chip, note text, Save. |
| Edit or delete an existing note from the canvas | Trigger-click any annotated element (`open`/`resolved`/`deferred`) | Rich hover tooltip (status, note preview, `+N more`, "Click to edit or delete"). Opens Edit for the primary note (priority `open` > `deferred` > `resolved`, then newest), no duplicate; direct **Delete** button; `+ Add another note here` starts a clean Add note on the same element. |
| Progressive note editor | Edit dialog | Status picker; Resolution summary + Resolved in version appear only for `resolved`, Deferral reason only for `deferred`, nothing extra for `open` (saving `open` clears the resolution). |
| Toggle canvas pins | Top-bar **Pins** button or Command Palette → `Toggle annotation pins` | Persisted (`showMarkers`). Pins are status-colored and follow the carry-forward version relevance model; cross-version pins resolve by `data-pb-id` only, so deleted elements never misplace a pin. |
| Scope notes to the active version | Notes drawer `Relevant to version` (`#onlyCurrent`, ON by default) | Shows notes raised/resolved in the active pane version(s) plus carried-forward open/deferred/reworked items (with a `from vN` badge); uncheck for the full archive. |
| Show only on-page notes | Notes drawer `Visible on page only` (`#onlyVisible`, OFF by default) | Keeps only notes whose clipped target rect is currently visible in the demo viewport; persisted across reloads. |
| Live connectors | Curved SVG lines from visible demo elements to their note cards (`#connectorLayer`) | Status-colored Beziers (amber solid / green dashed / slate dashed); hover a card to spotlight its curve and dim siblings; cleared when the drawer is closed, pins are off, or a dialog opens. |
| Focus a note from the canvas | Plain click on a corner badge (`#n` / count) | Opens the Notes drawer, scrolls to and highlights that note card (plain clicks elsewhere reach the demo untouched). |
| Annotate without holding a key | Top-bar **Annotate Mode** toggle | Click any control to annotate; `Esc` or the toggle exits. |
| Open the Command Palette | `Ctrl+Shift+K` / `Cmd+Shift+K` | Customizable chord or disableable in Preferences (`hotkeys.paletteShortcut`, `hotkeys.paletteEnabled` set the defaults). |
| Close the palette | `Esc` or after choosing a command | Focus returns to the demo immediately. |
| Jump back to a note | Click a note in the notes drawer | Restores version, scenario, page, demo state, scroll, and highlights the target. |
| Switch versions / compare | Top-bar version pickers + **Split Compare** | Compare `A` vs `B`, swap sides, synchronize scenario/page, annotate the right pane. |
| Filter notes / export | Notes drawer status filters; bottom toolbar: Copy MD, Export MD, Export JSON, Refresh | The export toolbar and storage status stay pinned at the bottom of the drawer, below the scrolling note list. `export-md` renders on demand; `feedback.json` stays the source of truth. |

## Example: `examples/task-pulse`

A complete multi-version demo (TaskPulse — release triage & to-do workbench): `v1` classic list baseline → `v2` split cards + detail drawer → `v3` compact toolbar + keyboard-first, with scenarios `normal` / `crowded` / `empty`, pages `inbox` / `board` / `settings`, and a pre-populated `feedback.json` with four notes — one `resolved` (with Agent summary, landed in `v2`), two `open` (one on `v2` crowded inbox, one on the `v2` board), and one `deferred` (workspace-level shortcut customization).

```bash
python protobench.py serve examples/task-pulse
# or
python examples/task-pulse/serve.py
# or open examples/task-pulse/index.html directly
```

## Architecture Overview

```text
protobench.py                      → repo-root wrapper for skills/protobench/scripts/protobench.py
skills/protobench/
├── SKILL.md                       → Agent Skill instructions (6-phase workflow, incl. handoff & doc sync)
├── scripts/protobench.py          → zero-dependency CLI (stdlib only): init/serve/notes/resolve/export-md/handoff/digest/screenshot/clean
├── assets/shell/                  → immutable workbench shell copied into every prototype:
│   ├── index.html                 → workbench chrome + `<meta name="protobench-shell" content="protobench-v1">`
│   ├── workbench.css
│   ├── workbench.js               → versions, Split Compare, viewport presets, notes drawer, marker sync, palette
│   ├── bridge.js                  → in-iframe adapter: annotation capture, state sync, persistent pins, hover tooltip, jump-to-edit
│   ├── snapshots.js               → state/snapshot digest helpers
│   └── serve.py                   → zero-dep local HTTP server with feedback persistence
└── references/
    ├── contract.md                → complete config / ProtobenchDemo / feedback.json / CLI spec
    └── stack-fidelity.md          → pre-prototype audit + per-stack guardrails (Web, GPUI, Electron/Tauri, native)
examples/task-pulse/               → bundled multi-version example workbench
tests/test_cli.py                  → stdlib unittest checks for shell immutability, CLI commands, example, and HTTP API
tests/test_browser_e2e.py          → browser-driven e2e checks (annotations, split compare, i18n, screenshot CLI)
```

Each prototype directory is self-contained: the workbench shell, `protobench.config.js`, `versions/vN/`, and `feedback.json`. The shell never carries project-specific styling; all design lives in the config and the versions.

## License

[MIT](LICENSE)
