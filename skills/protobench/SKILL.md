---
name: protobench
description: Use Protobench whenever you design or iterate on UI/UX layouts, compare design alternatives, or build an interactive throwaway prototype before writing production code. It is the workflow for anchored visual review feedback across versions, scenarios, and viewports, for resolving notes into an Agent revision log, and for cross-stack UI designs (Web, React, GPUI, Electron, Tauri, Qt, WPF, SwiftUI). Trigger it for "prototype first", "compare layouts", "annotate this UI", "multi-version mockup", or "UI decision workbench" requests — even if the user only describes a redesign or wants feedback captured on a page.
---

# Protobench — UI Decision Workbench Before Production Code

Protobench is an open-source, zero-build, zero-npm-dependency workbench for **interactive UI prototyping and design decisions before AI writes real production code**. A prototype is a folder with an **immutable static shell**, a tiny `protobench.config.js`, one or more `versions/vN/` folders, and a single `feedback.json` that stores every review note (with captured visual context) as the source of truth.

When the user wants to explore, compare, or get feedback on a UI, **do not start writing production UI**. Run the phases below in order.

- Worker contract and full schemas: `references/contract.md`
- Per-stack fidelity guardrails: `references/stack-fidelity.md`

## Quick Reference

```text
python <skill>/scripts/protobench.py init <dir> [--title "..."] [--id "..."] [--locale auto|zh-CN|en|<bcp47>] [--force]
python <skill>/scripts/protobench.py upgrade-shell <dir>
python <skill>/scripts/protobench.py serve <dir> [--port 18474] [--no-open]
python <skill>/scripts/protobench.py notes <dir> [--status all|open|resolved|deferred] [--version vN] [--json]
python <skill>/scripts/protobench.py resolve <dir> <note-id> --status resolved|deferred|open [--summary "..."] [--in-version vN] [--resolved-route page[/section]] [--by agent|user]
python <skill>/scripts/protobench.py reply <dir> <note-id> --text "..." [--version vN] [--by agent|user] [--status open|resolved|deferred] [--resolved-route page[/section]]
python <skill>/scripts/protobench.py add-note <dir> --text "..." [--version vN] [--page <page>] [--section <section>] [--scenario <scenario>] [--target <data-pb-id>] [--label "..."] [--status open|resolved|deferred] [--by agent|user]
python <skill>/scripts/protobench.py export-md <dir> [--status all|open|resolved|deferred] [--version vN] [--out -|<path>]
python <skill>/scripts/protobench.py handoff <dir> [--approved vN] [--write-config] [--out -|<path>] [--screenshots] [--screenshots-dir <path>] [--viewports 1440x900] [--json]
python <skill>/scripts/protobench.py screenshot <dir> [--versions latest|all|v1,v2] [--scenarios first|all|...] [--pages all|...] [--viewports 1440x900,1280x800,390x844] [--out <dir>/_screenshots] [--browser <path>] [--fail-on-error] [--wait-ms 350] [--timeout 20]
python <skill>/scripts/protobench.py digest <dir> [--version vN] [--write]
python <skill>/scripts/protobench.py clean <dir> [--dry-run] [--keep-feedback <dest>] [--yes]
```

`<skill>` is this skill folder (`skills/protobench/`). Inside the protobench repo you can equivalently run `python protobench.py <cmd> ...` from the repository root.

### UI language (i18n)

- `--locale` defaults to `auto`: the workbench follows the browser/OS language (`navigator.languages`), ships built-in packs `zh-CN` (简体中文) and `en` (English), and falls back to `en` when nothing matches. Pass any BCP-47 tag (e.g. `--locale ja`, `--locale zh-TW`) to pin a default.
- Users can switch at any time from the **Command Palette** (language group: follow browser / 简体中文 / English / every registered pack).
- **Add a language with zero shell edits** (never edit the immutable shell files — never add a `<script>` to `index.html`): register a pack before boot via `CONFIG.locales` in `protobench.config.js` (pure JSON `{ "ja": { "label": "日本語", "messages": { "notes": "メモ" } } }`) or `window.ProtobenchLocales` inside `protobench.config.js` (after the `window.ProtobenchConfig = {...};` block, preserved by `digest --write`), or at runtime with `window.ProtobenchI18n.register('ja', { label: '日本語', fallback: 'en', messages: { ... } })` + `setLocale('ja')`. Untranslated keys fall back to English. Full API and copy-paste examples: `references/contract.md` §2.1.

## Phase 0 — Target-Stack Fidelity First (CRITICAL)

**Before writing a single line of prototype HTML/CSS**, inspect the target project's real design system and UI framework limits:

1. Find the real theme and design tokens: colors, typography (font stack, sizes, weights, line-height), spacing grid, radii, borders, shadows, focus rings.
2. Identify the UI framework and its **available primitives** (component library, layout engine, native widgets, window/panel chrome).
3. Note the actual **constraints** of the target stack: what layout modes, effects, or widgets are impossible or non-native there.
4. Never draw unimplementable web-only effects for non-web targets. For example: no arbitrary `backdrop-filter` glass if the target has no native vibrancy; no HTML `<input>`/`<select>` styling for GPUI/Qt/WPF/SwiftUI; no CSS Grid subgrid where the engine only supports flexbox.

Read `references/stack-fidelity.md` now if you have not already. It contains a pre-prototype audit checklist and per-stack guardrails (Web/React/Vue/Tailwind/shadcn, Rust GPUI/iced/egui, Electron/Tauri, Qt/WPF/WinUI/SwiftUI/AppKit). If the repository is available locally, read its real theme/component files rather than guessing. Record the token sources you audited in a short comment at the top of `protobench.config.js` or in version labels/notes.

## Two Entry Modes (Choose Before Phase 1)

- **New feature / greenfield** — run the full multi-version exploration (`v1 → v2 → v3`) until the layout decisions settle.
- **Existing product iteration (scoped redesign)** — scope ONLY to the 1–2 affected screens: reproduce the current live UI/tokens from source or a screenshot as `v1` baseline, then propose `v2`/`v3` alternatives. Do not redraw the whole app; keep the approved shell and only prototype the change surface.

## Phase 1 — Scaffold the Immutable Shell

**Where to put the workspace** (target directory placement priority):

1. **Repo docs win.** If the target repo's `AGENTS.md`, `CONTRIBUTING.md`, or other docs specify a prototype directory, use it.
2. **Existing convention.** If the repo already has a `prototypes/` directory, scaffold under `prototypes/<slug>/`.
3. **Default.** Otherwise use `.protobench/<slug>/` — dot-prefixed, visually tucked away from production source, and skipped by default by most linters/bundlers (ESLint, Prettier, Biome, Vite, Cargo, Ripgrep).

**Git & linter isolation** — a prototype workspace is temporary:

- Keep it out of production commits unless the user explicitly asks to version it. Prefer adding the path to `.git/info/exclude` (does not touch the repo's tracked `.gitignore`), or first check whether `.gitignore` already ignores `.protobench/` / `prototypes/`.
- Never modify the target project's `package.json`, `Cargo.toml`, `tsconfig.json`, or source tree just to make a prototype work.
- If you place it in a non-dot folder such as `prototypes/`, make sure repo-wide linters/formatters (ESLint/Prettier/Biome) do not reformat or fail on the throwaway files (ignore entry or lint-scope exclusion).
- `init` writes a `.gitignore` inside `<proto-dir>` (`_screenshots/`, `__pycache__/`, `*.pyc`, `*.tmp`), so even a committed workspace never stages captures or bytecode. `upgrade-shell` leaves that file alone.

Run `init` to create the prototype workspace:

```text
python <skill>/scripts/protobench.py init <proto-dir> --title "<project title>" --id "<slug>"
```

This creates `index.html`, `workbench.css`, `workbench.js`, `bridge.js`, `snapshots.js`, `serve.py` (the shell), plus a starter `protobench.config.js`, `versions/v1/`, an empty `feedback.json`, and `.gitignore`.

**The shell is immutable. Never rewrite or restyle the shell files per project.** Their content is fixed and verified; the workbench upgrades them only via `upgrade-shell <dir>`. All project-specific design lives in exactly two places:

1. `protobench.config.js` — project metadata, catalog, scenarios, versions, viewports, hotkeys.
2. `versions/v1/`, `versions/v2/`, ... — each version's HTML/CSS/JS, with `versions/v1/` kept untouched once reviewed.

See `references/contract.md` for the `protobench.config.js` schema and the directory anatomy.

## Phase 2 — Author Versions, Scenarios and the Interactive Contract

- Each `versions/vN/index.html` is a complete interactive mockup. It loads `<script defer src="../../bridge.js"></script>` **last** and exposes `window.ProtobenchDemo`:
  - `current()` → current state object
  - `go(page, section)` → switch page/section (must work with and without optional section)
  - `restore(state)` → faithfully restore drawers, modals, tabs, filters, scroll, and selection
  - optional `getStateAnchors()` / `describeState()` for richer review context
- Add `data-pb-id` and `data-pb-label` on every key control (buttons, rows, cards, inputs, tabs) — use the same ids across versions so notes resolve everywhere. Add `data-pb-state` on controls that toggle or change state and `data-pb-overlay="open"` on open modals/drawers/popovers. Legacy `data-note-id` / `data-note-label` are still recognized. Keep `data-pb-page` / `data-pb-section` on the page root for the zero-JS fallback.
- Make the demo **actually interactive** (drawers open, filters filter, tabs switch, empty states exist) so `Shift+Click` annotation lands on the real control. `restore(state)` must reliably bring the demo back to the exact annotated moment.
- Keep `v1` immutable when you create `v2`, `v3`, ... — that is what enables **Split Compare** (A vs B side-by-side with synchronized scenario/page switching and pane-aware annotation).
- Register versions, scenarios, `aliases`, and per-version `files` in `protobench.config.js` (run `digest <dir> --write` to fill `digest`). Add custom `viewports` when the target app has narrow panels (e.g. `320x800` for a desktop sidebar).
- Scenario switching: support `?scenario=<id>` on the version page and `window.ProtobenchDemo` hooks described in `references/contract.md`.
- **NEVER bake fake simulation/mock buttons into the Demo's production UI** (no "simulate +1 row", "simulate file locked", "open mock log", or "offline prototype" badges). Use `scenarios` for static initial datasets, and expose dynamic test triggers off-canvas via optional `window.ProtobenchDemo.controls` + `runControl(id, value)` (replayed live from the **Demo Simulator (`⚡ Mock`)** popover, Split Compare, Command Palette, and `POST /api/screenshot`).
- **Review tools in the shell (never in the Demo):** the always-visible docked off-canvas Demo Simulator bar (`controlsDock: "top" | "left"`, default `"top"`, with 1-click Top / Left switching) fires every control trigger and is styled in Protobench's standard palette (no toggle, no custom accent colour). It appears automatically whenever the active Demo declares at least 1 control and collapses to 0px when a Demo declares none. The Tier 2 toolbar **1-click pure Demo screenshot** saves a Demo-body PNG (zero shell chrome/pins) to `<proto>/_screenshots/` by default, or Browser Downloads / a custom folder.

## Phase 3 — Headless Multi-Viewport Self-Check BEFORE User Review

**Always** run the zero-dependency screenshot + layout audit before handing anything to the user:

```text
python <skill>/scripts/protobench.py screenshot <proto-dir>
```

Defaults cover `1440x900`, `1280x800`, and `390x844` across the latest version. Use `--versions all --scenarios all --pages all` for a full matrix, or pass `--viewports` explicitly. The command writes PNGs plus `report.json` and `report.md` under `<proto-dir>/_screenshots/` (override with `--out`). Each capture gets a status: `pass`, `warn` (horizontal overflow > 1px, clipped controls, or no visible content), or `error` (console/page errors or an empty screenshot).

Before review:

1. Open `report.md` and confirm **zero horizontal overflow**, **zero clipped controls**, and **zero console/page errors** for every captured page/viewport. With `--fail-on-error` the command exits non-zero when any capture shows overflow, clipping, or console/page errors — use it in automation.
2. **Visually inspect the generated PNGs** yourself (`read_image` or equivalent) and fix layout defects in the version, not in the shell.
3. If a check cannot pass because the target stack genuinely lacks that capability, document the reason in the version `labels` or project notes.

Do not skip this step and do not ask the user to "take a look" at a prototype you have not screenshotted.

## Phase 4 — Interactive Review and the `feedback.json` Resolution Loop

Launch the zero-dependency local server and invite the user to review:

```text
python <skill>/scripts/protobench.py serve <proto-dir> --port 18474
```

`serve` persists annotations in real time to `<proto-dir>/feedback.json` (single source of truth, schemaVersion 2). `python <proto-dir>/serve.py` does the same. The user's review actions:

- **Annotate**: trigger-click any demo control (`Shift+Click` by default; the top-bar selector next to **Annotate** switches `Shift`/`Alt`/`Ctrl`/`Toggle only` live, or set `hotkeys.triggerModifier` in config), or toggle the top-bar **Annotate Mode** button and plain-click. Clicking in Annotate Mode works without holding a key. Annotation never reaches the demo: when idle the workbench passes **100% of keyboard input** through to the prototype (no bare-key hijacking, no `Alt+1..9`). The Command Palette opens with `Ctrl+Shift+K` / `Cmd+Shift+K`, is customizable or disableable, and returns focus to the demo immediately on action or `Esc`.
- **Persistent canvas pins**: annotated elements show status-colored markers (`open` amber solid, `resolved` green dashed, `deferred` slate dashed) with a clickable corner badge (`#n` / count) directly on the exact element. Pins follow the carry-forward version-relevance model: a pane shows notes raised in its version, resolved in its version, or carried forward from an earlier version while still `open`/`deferred` (or reworked/resolved in a later version); notes already settled in an earlier version stay hidden. Cross-version pins resolve by stable `data-pb-id` only (never by stale DOM paths), so deleted elements get no misplaced pin. Pins update live on add/edit/resolve/delete and toggle off/on via the top-bar **Pins** button or the Command Palette (`toggleMarkers`, persisted).
- **Version-relevance filter (`#onlyCurrent`) + `#onlyVisible` + live connectors**: the Notes drawer's version chip (`Relevant to version`, ON by default) scopes notes to the active pane(s) as above — uncheck it for the full all-versions archive. A carrying note card shows a subtle `from vN` badge. `#onlyVisible` (OFF by default) keeps only notes whose target element is currently visible in the demo viewport (clip-aware, survives scroll). Visible notes link to their drawer cards with live curved SVG Bezier connectors (`#connectorLayer`): status-colored (amber solid / green dashed / slate dashed), hover a card to spotlight its curve and dim siblings, and they clear when the drawer closes, pins are off, or a dialog opens.
- **Pane headers & resolved-note jumps**: Version, Version Manager, Scenario, and Page controls live directly in each pane header (`#versionA` / `#manage` / `#scenarioA` / `#sceneA` in Pane A; `#versionB` / `#syncToggle` / `#scenarioB` / `#sceneB` in Pane B). Turn Sync OFF to adjust each pane independently; Split Compare defaults to previous vs latest, or historical vs latest, and draws dual Bezier connectors. Clicking a `resolved` note jumps to its `resolvedInVersion` (`vN`) and offers `View v(N-1)` alongside `Compare v(N-1)↔vN`; cross-page moves recorded with `--resolved-route` can be followed directly. Note cards omit visual context chips, while `feedback.json` and `export-md` retain the full captured context for agents.
- **Modifier-hover tooltip + jump-to-edit**: holding the trigger modifier (or Annotate Mode) over any annotated element shows a rich tooltip (status, note preview, `+N more`, "Click to edit or delete"). Trigger-clicking any annotated element (`open`, `resolved` or `deferred`) jumps straight into **Edit** for its primary note (priority `open` > `deferred` > `resolved`, then newest) — no duplicate — with a direct **Delete** button and `+ Add another note here` for that same captured element. Only unannotated elements start a new note. A plain click on a corner badge opens the Notes drawer and focuses that note card.
- **Progressive note editor & drawer**: the **Add** dialog shows only the location chip, the single note textarea and Save; **Edit** keeps that **one** textarea (`#editorText`, its placeholder adapts to append reply / optional resolution / optional deferral / editing a round), adds the status picker, and shows Resolved in version only when the chosen status is `resolved`. The Notes drawer keeps export/refresh tools (`Copy MD`, `Export MD`, `Export JSON`, `Refresh`) and the storage status pinned at the bottom, below the scrolling note list.
- **Status toggles never fabricate comments**: clicking a card status button (`未处理 / 已解决 / 暂缓`), submitting Edit with an empty textarea, or running `resolve` without `--summary` updates `status` + `resolution` only and appends **zero** messages. Real text appends one round (with `statusChange` when the status also moves); with the status picker left on the note's current `open` status it appends a plain reply round, and on a `resolved`/`deferred` note it appends ONE plain user round (no `statusChange`) while the status stays as chosen and `resolution.summary` is updated to that text — the Editor never flips status behind the visible picker. Replying inline (card **Reply** button) to a resolved/deferred note appends one real user round with `statusChange: "open"` and reopens it.
- **Multi-round chat threads (v1.2.0)**: every note carries `author` and an ordered `messages` list (`id`, `author`, `version`, `text`, `createdAt`, `updatedAt`, optional `statusChange`). Legacy schemaVersion 2 notes without `messages` are auto-migrated on read (`msg-1` = original note, `msg-2` = existing resolution summary). New rounds — a reviewer follow-up, an Agent revision, a re-open — are **appended**, never overwritten. `protobench reply` appends a message (`--by agent|user`, optional `--status`); `protobench add-note` opens a new note proactively (e.g. to ask for confirmation on a control/page after an iteration). The workbench (v1.2.0) shows the thread per note card with earlier rounds locked read-only; see `references/contract.md` §5 for the schema and migration rules.
- Notes capture the exact visual context automatically: target `rect`, key computed `styles`, state anchors, `viewport`, and `scroll`.
- Each note carries a status: `open` → `resolved` / `deferred` (and can be reopened). Resolved/deferred notes carry a `resolution` (`summary`, `resolvedInVersion`, `resolvedAt`, `by`).
- The workbench shows status filters, Split Compare, viewport presets, and on-demand Copy/Export Markdown. `export-md` renders Markdown to stdout by default and **never** auto-writes `feedback.md`.

**Your loop as the Agent:**

1. Fetch open notes: `notes <proto-dir> --status open --json` (or read `feedback.json`).
2. For each open note, implement the fix in a **NEW** `versions/v(N+1)/` — never mutate a reviewed `vN`, and never edit the shell or hand-edit `feedback.json` (use `resolve` / `reply`). If the element moves to another page or section, add `--resolved-route <page>[/<section>]`.
3. Re-run `screenshot <proto-dir>` (and visually inspect) to confirm the fix at the note's captured viewport/scenario.
4. Mark the note addressed with a concise revision summary:
   `resolve <proto-dir> <note-id> --status resolved --in-version v(N+1) --summary "what changed and where" --by agent` (append `--resolved-route <page>[/<section>]` when moved to another page/section).
   `resolve --summary` appends a new round to the note's `messages` thread (earlier rounds stay intact); a reviewer/Agent follow-up is added with `reply <proto-dir> <note-id> --text "..." [--by user|agent] [--version vN]`, and a proactive note (new question/confirmation request) with `add-note <proto-dir> --text "..." [--page p] [--section s] [--target data-pb-id] [--label "..."] [--status open]`.
   Use `--status deferred` (with `--summary` explaining the deferral) when intentionally not implementing now; use `--status open` (or `reply ... --status open`) to reopen — history stays in `messages`. `--summary` is optional: without it `resolve` is a status-only transition that appends no placeholder message.
5. Repeat until no `open` notes remain, then report to the user with the version list, digests, and remaining deferred items.

**v1.2.0 workbench (upcoming)**: the Tier 2 toolbar is centered, Split Compare stacks vertically (A above B), the notes sidebar is always visible, historical versions render with a tinted read-only preview, and earlier message rounds are locked read-only in the note cards. None of this changes the six immutable shell file names or the `feedback.json` schemaVersion (`2`).

## Phase 5 — Finalize, Handoff & Doc Sync

**Doc Sync Timing Rule:** do NOT rewrite project PRD/design docs on every draft version (`v1`/`v2`) unless a core domain/architecture assumption changes. Sync project docs **once** upon approval so reviewers compare options, not stale prose.

After the user approves a version, run this exact sequence:

1. Check leftover notes: `notes <dir> --status open` — resolve each one in `v(N+1)` or explicitly `defer` it with a reason.
2. Emit the decision packet: `handoff <dir> --approved vN --write-config` (stdout by default for small changes; add `--out docs/ui-decisions/<slug>.md --screenshots` for major features). `--write-config` stores `approvedVersion` (shown as a badge in the workbench); the packet includes the resolved design decisions, deferred backlog checkboxes, open-note warnings, and approved reference screenshots.
3. Update linked project docs (`specRefs` / PRD / design docs) **once** to match approved `vN`, and log `deferred` items into the project backlog.
4. **Keep `<dir>` alive during production implementation** so coding workers can inspect `versions/vN/`. Apply minor tweaks directly in production code; return to a new scoped prototype only if you hit a structural layout fork.
5. Only AFTER the production UI is verified against the approved reference, clean up (see below).

## Phase 6 — Post-Implementation Cleanup

Once the user has approved the prototype and production code matches it, archive the decision trail and remove the temporary prototype safely:

```text
python <skill>/scripts/protobench.py clean <proto-dir> --dry-run
python <skill>/scripts/protobench.py clean <proto-dir> --yes --keep-feedback docs/ui-decisions.md
```

`clean` verifies the `<meta name="protobench-shell" content="protobench-v1">` guardrail before deleting, and refuses to remove folders that are not Protobench prototypes. Use `--dry-run` first. `--keep-feedback <dest>` archives `feedback.json` (or renders `.md` when `dest` ends with `.md`) before removal. Never delete a prototype folder that still has unresolved `open` notes without the user's explicit confirmation.

## Hard Rules

- Never edit the six shell files in a prototype. Only author `protobench.config.js` and `versions/vN/`.
- Never mutate a reviewed version to address feedback; add `versions/v(N+1)/`.
- Keep the workspace out of the target repo's source tree and build config: prefer `.protobench/<slug>/` (or `prototypes/<slug>/` when that directory already exists); don't edit `package.json`/`Cargo.toml`/`tsconfig.json` for it.
- `feedback.json` is the only disk source of truth for notes; change note status only through `resolve` / `reply` / `add-note` (or the workbench UI), never rewriting earlier `messages` rounds by hand.
- Never rewrite PRD/design docs mid-exploration; sync them once after approval via the `handoff` packet.
- Always run `screenshot` and inspect `report.md` + PNGs before user review and before resolving a note.
- Prefer zero-build, zero-npm-dependency assets: plain HTML/CSS/JS that opens via `file://` and any static server.
