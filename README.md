[English](README.md) | [简体中文](README.zh-CN.md)

# Protobench

[![CI](https://github.com/annoft/protobench/actions/workflows/ci.yml/badge.svg)](https://github.com/annoft/protobench/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

**Prototype, compare, and annotate interactive UI versions _before_ AI writes production code.**

Zero build step. Zero npm/pip dependencies (Python 3.9+ stdlib only). Works for **Web, React, GPUI, Electron, Tauri, Qt, WPF, SwiftUI**, and any desktop or web stack.

![Protobench Workbench](docs/images/workbench-en.png)
*Pane-header version picker & approval badge (`v3 ✓ Approved`) · Always-visible off-canvas Demo Simulator · Live prototype with status-colored pins · Notes drawer linked by curved Bezier connectors.*

---

## How It Works

```mermaid
flowchart LR
  A["1. Scaffold (init)"] --> B["2. Build v1 / v2 + Self-Check"]
  B --> C["3. Review (Shift+Click & Split)"]
  C -->|open notes| B
  C -->|approve vN| D["4. Handoff & Implement"]
  D --> E["5. Clean up (clean)"]
```

1. **Audit first** — the AI agent reads your project's real design tokens and widget limits before prototyping (supports both greenfield apps and scoped redesigns of existing UIs).
2. **Iterate without losing history** — each round creates an immutable version (`v1` → `v2` → `v3`), with headless multi-viewport screenshots checked before you review.
3. **Approve once, sync docs once** — `handoff` generates a decision packet of adopted changes and deferred backlog; keep the prototype alive while implementing and verifying real UI, then remove it cleanly with `clean --yes`.

---

## Quick Start

### Install as an Agent Skill

```bash
npx skills add annoft/protobench
```

*(Preview with `npx skills add annoft/protobench --list`, or install offline by copying `skills/protobench/` into `~/.claude/skills/`, `~/.codex/skills/`, or your agent's skills directory.)*

### Try the Bundled Example (`examples/task-pulse`)

```bash
python protobench.py serve examples/task-pulse
# or open examples/task-pulse/index.html directly (works over file:// too)
```

### Start a New Prototype Workspace

```bash
python protobench.py init .protobench/checkout --title "Checkout Redesign"
```

---

## Key Features

![Split Compare](docs/images/split-compare-en.png)
*Side-by-side Split Compare (`v3 ✓ Approved` vs `v2`): per-pane version, scenario, and page controls with synced or independent navigation, dual Bezier connectors, and one-click `View v1` / `Compare v1↔v2` on resolved notes.*

- **Immutable shell, minimal contract** — Six static shell files host any number of plain HTML/CSS/JS `versions/vN/`; you only edit `protobench.config.js` and new versions.
- **Anchored feedback & live connectors** — `Shift+Click` any element to record its geometry, computed styles, viewport, and state in one `feedback.json` (`open` → `resolved` / `deferred`). Cards stay clutter-free (full context is exported for agents); clicking a resolved note opens its resolved version directly with `View v(N-1)` / `Compare v(N-1)↔vN`, and Split Compare draws dual Bezier connectors to both panes.
- **Off-canvas Demo Simulator** — Keep mock triggers out of the prototype UI. Declare optional `ProtobenchDemo.controls` to render an always-visible Top/Left Simulator bar (auto-hidden when 0 controls; synced in Split Compare).
- **Pure-Demo screenshots & headless audit** — Capture Demo-only PNGs in one click (`POST /api/screenshot`, zero shell chrome), or run `screenshot` across viewports for an automated overflow/clipping/console-error `report.md`.
- **100% keyboard passthrough & bilingual UI** — Zero bare-key hijacking (`Space`, `/`, `Esc`, `Alt+1..9` all reach your demo). Workbench actions live behind `Ctrl+Shift+K`. Built-in `zh-CN` / `en` auto-detection plus zero-edit custom locale packs.
- **Handoff packet & guarded cleanup** — Mark `approvedVersion`, generate a handoff packet with `handoff`, and clean up safely with `clean --yes` (guarded by a shell meta-tag check).

---

## Shortcuts & CLI

| Interaction | How |
| --- | --- |
| Add or edit a note | `Shift+Click` any element (trigger modifier switchable in top bar) |
| Focus a note from canvas | Click its corner badge (`#1`) |
| Command Palette | `Ctrl+Shift+K` / `Cmd+Shift+K` (customizable or disableable; `Esc` returns focus to demo) |
| Compare versions | Top-bar **Split Compare** (`A` vs `B`, pane-header version/scenario/page controls, swap & optional sync) |
| Pure Demo screenshot | Top-bar **Shot** button (`_screenshots/`, Downloads, or custom folder) |

| Command | Purpose |
| --- | --- |
| `init <dir>` | Scaffold shell, config, starter `v1`, `.gitignore`, and empty `feedback.json` |
| `serve <dir>` | Start local workbench server (`feedback.json` sync + `POST /api/screenshot`) |
| `screenshot <dir>` | Headless Chrome/Edge multi-viewport capture + `report.md` audit |
| `notes <dir>` / `resolve <dir> <id>` | List notes or mark `resolved` / `deferred` / `open` with Agent summary |
| `export-md <dir>` | Render Markdown from `feedback.json` on demand (never double-writes) |
| `handoff <dir> --approved vN` | Generate UI decision packet (`--write-config`, `--out`, `--screenshots`, `--json`) |
| `upgrade-shell <dir>` / `digest <dir>` | Refresh the 6 immutable shell files / verify version SHA-256 digests |
| `clean <dir> --yes` | Safely remove temporary prototype (`--dry-run`, `--keep-feedback <dest>`) |

---

## Documentation

- **Agent Skill workflow & lifecycle rules** (6 phases, workspace placement, doc-sync timing): [`skills/protobench/SKILL.md`](skills/protobench/SKILL.md)
- **Full schema, adapter, i18n & CLI flags** (`protobench.config.js`, `ProtobenchDemo`, `feedback.json`, HTTP API): [`skills/protobench/references/contract.md`](skills/protobench/references/contract.md)
- **Cross-stack fidelity guardrails** (Web, React, GPUI, Electron/Tauri, Qt, WPF, SwiftUI): [`skills/protobench/references/stack-fidelity.md`](skills/protobench/references/stack-fidelity.md)
- **Bundled 3-version example**: [`examples/task-pulse/`](examples/task-pulse/)

## License

[MIT](LICENSE)
