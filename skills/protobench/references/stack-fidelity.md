# Target-Stack Fidelity Guardrails

A prototype only earns trust if the approved design can be implemented **1:1** in the real target stack. Before writing the first line of prototype HTML/CSS, audit the target project and map every visual decision onto something the real stack can actually produce.

Use this checklist in **Phase 0** of `SKILL.md`. If the target repository is available locally, read its real theme/token/component files — do not guess colors, radii, or heights. Record the token sources you audited in a short comment at the top of `protobench.config.js` or in version notices/notes.

## Pre-Prototype Audit Checklist

Collect concrete values (and where you found them) for each item:

1. **Design tokens** — color palette (surface, text, border, accent, danger/success, focus ring), including dark/light variants and semantic names. Copy exact hex/rgba values.
2. **Typography** — real font family/stack (system vs bundled), sizes, weights, line heights, letter spacing, monospace usage.
3. **Spacing grid** — base unit (4px, 8px…), common paddings/gaps, toolbar/header heights, panel widths.
4. **Radii, borders, shadows, elevation** — exact values; note whether shadows are real or approximated.
5. **Component primitives** — the real library (e.g. Radix, MUI, AntD, shadcn/ui, gpui-component, Qt widgets, WinUI controls) and which widgets exist vs must be composed.
6. **Layout engine constraints** — flexbox / grid / Taffy / native split-view / anchors; fixed vs resizable panels; min/max sizes; scroll containers.
7. **Window & panel chrome** — title bar style, traffic lights/insets, menu bar, toolbar/sidebar/inspector widths, divider widths, scrollbar style.
8. **State & data reality** — loading, empty, error, offline, long text, localization, RTL/LTR, high-DPI.
9. **Iconography** — real icon set and sizes; do not paste random SVG paths from another library.
10. **Interaction idioms** — hover/active/focus-visible behavior, context menus, drag handles, keyboard navigation the app actually ships.

Record the audited token sources in a short comment at the top of `protobench.config.js` and document any framework substitutions in version notices/labels.

## Existing-Product Scoped Redesigns

- **Baseline first** — when iterating on an existing product, reproduce the current live UI from its real tokens and a current screenshot as `v1` (the baseline), then propose options in `v2`/`v3`.
- **Scope to the change surface** — prototype only the 1–2 affected screens/panels and reuse the app's existing shell, navigation, and component library; do not redraw the whole application.
- **Minor tweaks vs structural forks** — apply minor spacing, copy, or color tweaks directly in production code; return to a fresh scoped Protobench prototype only for multi-option structural layout forks. Project PRD/design docs are synced once at approval (`protobench handoff`), not on every draft.

## Web / React / Vue / Tailwind / shadcn

- Match the app's **existing CSS variables / Tailwind theme** (`tailwind.config.*` / `@theme` / `:root` tokens). Do not introduce new colors, radii, or fonts that are not in the theme.
- Use **real component-library primitives**: shadcn/ui (Radix), MUI, AntD, Chakra, etc. — their actual sizing, focus rings, and variants. A prototype button should look like `<Button variant="…">`, not like a raw styled `<button>`.
- Reuse the app's existing layout containers (shell, sidebar, page header, card grid). Do not invent containers or breakpoints the app does not have.
- Avoid inventing custom animations, blur/glass effects, or scroll-driven visuals unavailable in the app's CSS stack. If an animation is needed, note the real token/keyframes it maps to.
- Respect the app's router and page structure when naming `page`/`section` in `ProtobenchDemo.go`.
- Include `data-pb-id` on the same elements that map to real components so the prototype's ids double as implementation anchors.

## Rust GPUI (and iced / egui)

- GPUI lays out with **Taffy flexbox**. Use flex rows/columns, `w_full`, `h_full`, `px_*`, `py_*`, `gap_*`, `rounded_*`, `border_*`, `shadow_*`, `text_*` that mirror the repo's theme and component props. **No CSS Grid, no `subgrid`, no arbitrary `backdrop-filter` stacks** unless the app already uses native vibrancy (e.g. Windows Mica / macOS vibrancy) and you document it.
- There are **no HTML `<input>`, `<select>`, `<textarea>`, or native scrollbars** in GPUI. Model inputs, selects, and menus after the repo's actual GPUI components (or `gpui-component`) — same heights, padding, border, focus ring.
- Match the exact **theme struct** values: colors from `Theme`/palette, radii, control heights (e.g. `h_8`, `h_7`), padding, font sizes and weights.
- Match real **window/panel chrome**: titlebar height, traffic-light/`window_control_area` insets, sidebar/tab widths, resize handles, scrollbar overlay behavior.
- Desktop panels are often narrow: add custom `viewports` in `protobench.config.js` such as `{ "id": "320x800", "label": "Panel 320", "width": 320, "height": 800 }` and `368x800`, and verify with `screenshot --viewports 320x800,368x800,1280x800`.
- Avoid web-marketing compositions (hero sections, gradient blobs, glass cards) that have no GPUI equivalent.
- For `iced` and `egui`, the same rule applies: prototype with their real widget set (flex/column/row or egui's immediate-mode layout, built-in widgets) and theme values, not HTML.

## Electron / Tauri

- Match the **OS titlebar and window chrome**: titlebar height, traffic-light inset (macOS), window controls overlay (Windows), custom drag regions. Note where the app draws its own titlebar vs native frame.
- Use **native menu and context-menu patterns** (app menu bar, tray menu, right-click menu) rather than web dropdowns where the app uses native menus.
- Match **webview scrollbars** and the platform's default fonts/rendering.
- Reflect **real IPC behavior**: loading, empty, and error states from the actual commands/events; do not present instant synchronous data when the app's IPC is async.

## Native Desktop: Qt / WPF / WinUI / SwiftUI / AppKit

- Stick to **platform HIG spacing and metrics**: standard control heights (e.g. 28–32px buttons, 22–24px rows), platform font stacks, native focus rings, and standard margins.
- Use **real control idioms**: split views (`QSplitter`, `NSSplitView`, `GridSplitter`), inspector sidebars, toolbars, tabs, status bars, native dialogs/sheets, context menus — not web-style cards floating on a gradient.
- Use the framework's **actual widget capability boundaries**: no CSS transforms/animations without a native equivalent, no arbitrary rounded clipping unless the toolkit supports it, no web-only hover effects on touch-first WinUI/WPF controls.
- Match **theme resources** (Qt palette/QSS, WPF/WinUI resource dictionaries, SwiftUI/AppKit semantic colors) and dynamic light/dark behavior.
- For WinUI/WPF, respect the Fluent/Metro metrics; for SwiftUI/AppKit, respect macOS spacing, toolbar styles, sidebar materials, and window chrome.

## General Rules for Every Stack

- **Prototype what you can implement.** If a visual trick has no native equivalent, do not ship it in the mockup; choose the closest real primitive and note the substitution in `notices`.
- **Use real text and data shapes** from the product (long titles, CJK, RTL where relevant, empty/error states), not lorem ipsum, so layout breakage shows up in `screenshot` checks.
- **Verify at the target's real viewports** (desktop window sizes, 320–368px panels, 390×844 mobile) using `protobench.py screenshot`.
- **Keep test/simulation triggers off-canvas** — never mix mock triggers ("simulate +1 row", "simulate error", "offline" badges) into production screens where they distort real layout spacing or risk being accidentally implemented in production code; expose them through `ProtobenchDemo.controls` instead.
- **When in doubt, open the target repository.** A real `theme.rs`, `tokens.css`, or `Colors.xaml` beats any generic guidance above.
