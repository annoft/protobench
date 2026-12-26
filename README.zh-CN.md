[English](README.md) | [简体中文](README.zh-CN.md)

# Protobench

[![CI](https://github.com/annoft/protobench/actions/workflows/ci.yml/badge.svg)](https://github.com/annoft/protobench/actions/workflows/ci.yml)

**开源的、零构建、零 npm 依赖的 UI 决策工作台 —— 在 AI 动手写正式生产代码 _之前_，先用可交互原型把界面方案想清楚、比明白、评到位。**

Protobench 把"先把界面对出来"变成一条可复用的交互闭环：一个不可变的小外壳把原型按版本（`v1`、`v2`…）托管起来，一份 `feedback.json` 保存所有带锚点的评审批注，配套的 Agent Skill（`skills/protobench/`）则教会任意 AI 编码代理如何搭建、自检截图、迭代修改并在最后安全清理原型 —— 覆盖 Web、React、GPUI、Electron、Tauri、Qt、SwiftUI、WPF 等桌面/Web 技术栈。

无需构建步骤，无需 `npm install`。只需要 Python 3.9+（仅标准库）和一个浏览器。

## 为什么需要 Protobench

- **先决策，再实现。** 在写生产代码前做出两三个真正可点击的方案并选定其一，比写完再返工便宜得多。
- **批注始终带锚点。** 每条批注都记住被点的控件（`data-pb-id`）、位置、计算样式、打开的抽屉/标签页、视口与滚动位置 —— 后续版本可以一键跳回当时的标注现场。持久画布标记始终停留在创建它的版本上，`v2` 中删除/合并的元素不会把 `v1` 的旧标记错位投影到 `v2` —— 仍处于未处理/暂缓的批注则按稳定的 `data-pb-id` 顺延到后续版本。
- **版本永不被改写。** 用户评审过的 `v1` 保持原样，`v2`/`v3` 专门用来回应反馈，双屏对比（A vs B）因此真实可信，评审历史也可追溯。
- **单一事实来源。** `feedback.json`（schemaVersion 2）保存全部批注及其 `open` → `resolved`/`deferred` 生命周期；Markdown 只在需要时渲染，绝不存第二份"真相"。
- **跨技术栈保真。** 原型基于目标项目的真实设计令牌与真实控件能力搭建，而不是无法落地的网页特效。

## 核心特性

| 支柱 | 内容 |
| --- | --- |
| **不可变静态外壳 + 极简适配契约** | 6 个外壳文件（`index.html`、`workbench.css`、`workbench.js`、`bridge.js`、`snapshots.js`、`serve.py`）。每个项目只需编写 `protobench.config.js` 和 `versions/vN/`。既可通过 `file://` 直接打开，也可由 `serve.py` 托管。 |
| **单一反馈来源 + 状态机** | `feedback.json` 中的批注状态为 `open`、`resolved` 或 `deferred`；`resolution` 记录 Agent 修订说明、修复落地的版本、时间与作者。界面提供状态筛选、Copy/Export Markdown，CLI `export-md` 按需渲染。 |
| **自动捕获视觉上下文 + 精确跳回** | 批注自动记录目标 `rect`、关键计算样式、ARIA/浮层/标签页状态锚点、视口与滚动位置。点击批注即可跳到对应版本/情景/页面，恢复演示状态并高亮该控件。 |
| **持久画布批注标记 + 悬停提示** | 状态角标直接画在被批注的精确元素上（`open` 琥珀实线、`resolved` 绿色虚线、`deferred` 灰蓝虚线），带可点击角标（`#n` / 数量）。按住触发修饰键（或标注模式）悬停可见富文本批注提示（「点击编辑/删除」）；触发点击**任意**已批注元素（`open`、`resolved` 或 `deferred`）直接进入主批注的编辑弹窗，弹窗内提供直接的 **删除** 按钮与 `+ 在此元素再加一条`。标记遵循「顺延版本相关」模型（本版提出、本版解决，或从旧版顺延的未处理/暂缓/返工项；已在更早版本解决的自动隐藏），跨版本标记只按 `data-pb-id` 精确匹配，删除的元素不会错位投影；可通过顶栏 **标记** 按钮或命令面板开关。 |
| **版本相关抽屉、`#onlyVisible` 与实时连线** | 批注抽屉的 `仅当前版本相关` 复选框（`#onlyCurrent`，默认开启）按当前面板版本圈定批注，顺延批注卡片带 `延自 vN` 小徽标；`仅当前页可见`（`#onlyVisible`）只保留目标当前在演示视口内可见的批注；实时弯曲 SVG 贝塞尔连线（`#connectorLayer`）把可见演示元素连到对应批注卡片（按状态着色、悬停卡片高亮并淡化其余、关闭抽屉/隐藏标记/弹窗打开时清除）。 |
| **双屏对比（Split Compare）** | `A` 与 `B` 两个版本并排对比，可交换左右、同步情景与页面切换，并支持按左右面板定向批注。 |
| **常驻的画布外 Demo 模拟器** | 在 Demo 里可选声明 `ProtobenchDemo.controls` + `runControl(id, value)`（动作 / 开关 / 下拉），由画布外停靠式模拟器条触发：只要 Demo 声明了 ≥ 1 个控件就**始终可见**（无开关按钮），默认停靠顶部（`controlsDock: "top" \| "left"`），一键切换 **顶部 / 左侧**，使用 Protobench 标准调色板（无自定义强调色），Split Compare 同步触发，并接入命令面板。Demo 声明 0 个控件时该条自动收起为 0px；Demo 界面 100% 不出现假测试按钮。 |
| **一键纯 Demo 截图** | Tier 2 工具栏相机按钮经 `POST /api/screenshot` 只截取 Demo 本体（无任何外壳界面、无画布标记与连线），自动重放 `state` 与 `controlHistory`；默认存入 `<proto>/_screenshots/`，也可存到浏览器下载目录或自选文件夹。`handoff --screenshots` 可为交付包捕获已批准版本的纯净参考图。 |
| **批准徽章 + Handoff 交付包** | 通过 `handoff --write-config` 写入 `approvedVersion` 后，工作台会在该版本上显示 **已批准** 徽章。`protobench handoff` 输出 UI 交接决策包（默认 stdout，或 `--out docs/ui-decisions/<slug>.md`）：已采纳设计决策与理由、`- [ ]` 暂缓待办、未处理批注警告、`specRefs` 及可选的批准版本截图。 |
| **视口预设 + 无头自检** | 内置 Fill、1280×800、1440×900、1920×1080、1024×768、768×1024、390×844，并可在配置里添加自定义预设。`screenshot` 驱动无头 Chrome/Edge/Chromium 多视口批量截图，生成 PNG 与溢出/裁切/控制台错误审计报告 `report.md`。 |

### 键盘直通与命令面板理念

Protobench 绝不劫持原型的键盘：

- **空闲时 100% 键盘直通** —— 没有任何单键快捷键，没有 `Alt+1..9`。打字、`Space`、`/`、`Esc` 都原样抵达演示。
- **默认 `Shift+Click` 标注**；顶栏 **标注** 按钮旁的紧凑下拉可随时切换触发修饰键（`Shift` / `Alt` / `Ctrl` / `仅开关`，与命令面板双向同步并持久化），也可打开 **标注模式** 开关（无需按键，单击即标注），或在 `protobench.config.js` 中设置默认值（`hotkeys.triggerModifier`）。
- **显式命令面板** —— `Ctrl+Shift+K`（macOS 为 `Cmd+Shift+K`）。可自定义（录制自己的组合键，必须包含 Ctrl/Cmd 或 Alt）或禁用，执行命令或按 `Esc` 后焦点立即回到演示。
- **自动识别、可扩展的多语言界面** —— 默认跟随浏览器/系统语言（`"locale": "auto"`），内置 `zh-CN`（简体中文）与 `en`（English），无匹配时回退到 `en`，并可在命令面板中随时切换。通过 `CONFIG.locales`、`window.ProtobenchLocales` 或 `ProtobenchI18n.register(code, pack)` 即可接入新语言包（如 `ja`、`ko`、`zh-TW`、`de`、`ar`），**无需改动任何不可变外壳文件**。详见 `skills/protobench/references/contract.md` §2.1。

## 30 秒快速开始

环境要求：Python 3.9+（无需 pip 包）。运行截图自检需要已安装 Chrome、Edge 或 Chromium。

```bash
# 1. 启动自带的 TaskPulse 示例（v1/v2/v3，normal/crowded/empty，inbox/board/settings）
python protobench.py serve examples/task-pulse
#    → 打开 http://127.0.0.1:18474/，已预置 open / resolved / deferred 批注
```

其他打开方式：

```bash
python examples/task-pulse/serve.py          # 工作台目录内自带的同一服务
# 或直接在浏览器打开 examples/task-pulse/index.html（file:// 也可以）
```

可以试试：切换版本、打开 **双屏对比**、切换情景/页面，然后 `Shift+Click` 任意控件写一条批注；在批注抽屉里按状态筛选，使用 Copy/Export Markdown。

## 安装为 Agent Skill

`skills/protobench/` 是自包含的 Agent Skill（`SKILL.md` + `scripts/protobench.py` + `assets/shell/` + `references/`）。可通过 [`skills.sh`](https://skills.sh) 一行命令安装：

```bash
npx skills add annoft/protobench
# 预览将要安装的内容：
npx skills add annoft/protobench --list
```

离线或不想装 Node？也可以把整个目录复制到你的 Agent 运行环境的 skills 目录：

```bash
# Claude Code（用户级）
cp -r skills/protobench ~/.claude/skills/protobench

# Codex / Antigravity / 任何兼容 Agent Skills 的运行环境：复制到其 skills 目录，例如
cp -r skills/protobench ~/.codex/skills/protobench
```

安装后，对 Agent 说"用 Protobench 给这个界面做个原型"或"实现前先对比两种布局"，Skill 会引导它走完整流程：

0. **目标技术栈保真审计** —— 读取项目真实设计令牌与控件能力边界（`references/stack-fidelity.md`）。先选入口模式：全新功能做完整多版本探索；**存量产品局部改版** 则按真实界面复刻 `v1` 基线，只覆盖受影响的 1–2 个页面。
1. **脚手架** —— `python <skill>/scripts/protobench.py init <dir> --title "..."`。
2. **编写** `protobench.config.js` 与 `versions/v1/`，再迭代 `v2`、`v3`（绝不改写已评审版本）。
3. **自检** —— `protobench.py screenshot <dir>`，查看 `report.md` 并亲自检查生成的 PNG。
4. **评审循环** —— `serve <dir>`，用 `notes <dir> --status open` 读取未处理批注，在 `v(N+1)` 中修复，再 `resolve <dir> <note-id> --status resolved --in-version v(N+1) --summary "..."`；不在本期范围的显式 `defer`。
5. **交接与文档同步** —— `handoff <dir> --approved vN --write-config`（大改动加 `--out docs/ui-decisions/<slug>.md --screenshots`）；此时把 PRD/设计文档（`specRefs`）**一次性**同步到已批准版本，把暂缓项记入 backlog，并在生产实现期间保留 `<dir>` 以便对照 `versions/vN/`。
6. **清理** —— 生产界面验收通过后再 `clean <dir> --dry-run`，随后 `clean <dir> --yes --keep-feedback docs/ui-decisions.md`。

## 新建一个原型工作台

```bash
python protobench.py init ./proto/checkout --title "结算页改版" --id checkout-redesign --locale auto
```

在真实仓库里放在哪里（按优先级）：

1. **仓库文档优先** —— `AGENTS.md`、`CONTRIBUTING.md` 或现有仓库文档指定了原型目录，就照它放。
2. **已有惯例** —— 仓库里已经有 `prototypes/` 目录时，放在 `prototypes/<slug>/`。
3. **默认** —— 否则用 `.protobench/<slug>/`（点号前缀，远离生产源码目录；ESLint、Prettier、Biome、Vite、Cargo、Ripgrep 等多数 linter/打包器默认跳过）。

除非用户明确要求把原型纳入版本库，否则别让临时工作台进入生产提交 —— 优先写入 `.git/info/exclude`（避免擅自改动受版本跟踪的 `.gitignore`），或先确认 `.gitignore` 已经忽略了 `.protobench/` / `prototypes/`。做原型时不要修改目标项目的 `package.json`、`Cargo.toml`、`tsconfig.json` 或源码树；如果放在 `prototypes/` 这类非点号目录，要避免仓库级 linter/格式化工具改写或报错于这些一次性原型文件。

该命令会生成 `index.html`、`workbench.css`、`workbench.js`、`bridge.js`、`snapshots.js`、`serve.py`（不可变外壳），一个起步版 `protobench.config.js`，`versions/v1/`（`index.html`、`styles.css`、`app.js`），一个 `.gitignore`（忽略 `_screenshots/`、`__pycache__/`、`*.pyc`、`*.tmp`，即使工作台被提交也不会误暂存截图或字节码），以及空的 `feedback.json`。

之后只修改两处：

1. **`protobench.config.js`** —— `catalog`（页面/分区）、`scenarios`、`viewports`、`versions`、`hotkeys`；设计令牌来源写在文件顶部注释或版本 `notices`/`labels` 里。
2. **`versions/vN/`** —— 真正可交互的 HTML/CSS/JS。注册 `window.ProtobenchDemo = { current, go, restore, getStateAnchors?, describeState?, getControls?, runControl? }`，最后加载 `<script defer src="../../bridge.js"></script>`，并给关键控件加上 `data-pb-id` / `data-pb-label`（必要时加 `data-pb-state`、`data-pb-overlay`）。模拟/测试触发器不要画进 Demo 界面，放到模拟器 `controls` 里。

完整 Schema 见 [`skills/protobench/references/contract.md`](skills/protobench/references/contract.md)。

### CLI 速查

| 命令 | 作用 |
| --- | --- |
| `init <dir> [--title ..] [--id ..] [--locale auto\|zh-CN\|en\|<bcp47>] [--force]` | 生成外壳 + 配置 + 起步 `v1` + `.gitignore` + 空的 `feedback.json`。`--locale` 默认 `auto`（跟随浏览器/系统语言）；接受任意 BCP-47 标签（如 `ja`、`ko`、`zh-TW`）。 |
| `upgrade-shell <dir>` | 仅刷新 6 个不可变外壳文件，不触碰配置、`.gitignore`、版本与反馈。 |
| `serve <dir> [--port 18474] [--no-open]` | 零依赖本地 HTTP 工作台，实时把批注持久化到 `feedback.json`，并提供 `POST /api/screenshot`（纯 Demo PNG → `_screenshots/` 或 base64）（也可 `python <dir>/serve.py`）。 |
| `notes <dir> [--status all\|open\|resolved\|deferred] [--version vN] [--json]` | 列出 `feedback.json` 中的批注。 |
| `resolve <dir> <note-id> --status resolved\|deferred\|open [--summary ".."] [--in-version vN] [--by agent\|user]` | 标记批注为已解决/暂缓/重新打开，并写入 Agent 修订说明。 |
| `export-md <dir> [--status ..] [--version vN] [--out -\|<path>]` | 按需渲染 Markdown（默认输出到 stdout，绝不自动写 `feedback.md`）。 |
| `handoff <dir> [--approved vN] [--write-config] [--out -\|<path>] [--screenshots] [--screenshots-dir <path>] [--viewports 1440x900] [--json]` | 输出已批准版本的 UI 交接决策包（决策摘要、已采纳方案、暂缓待办、未处理批注警告、实施与清理清单）。默认 stdout；`--write-config` 写入 `approvedVersion`；`--screenshots` 仅捕获批准版本的纯净 Demo 参考图。 |
| `screenshot <dir> [--versions latest\|all\|v1,v2] [--scenarios first\|all\|..] [--pages all\|..] [--viewports 1440x900,1280x800,390x844] [--out <dir>/_screenshots] [--browser <path>] [--wait-ms 350] [--timeout 20] [--fail-on-error]` | 无头多视口批量截图 + DOM 溢出/裁切/控制台错误自检（`report.json`、`report.md`）。 |
| `digest <dir> [--version vN] [--write]` | 计算/写入 SHA-256 摘要，用于快照完整性校验。 |
| `clean <dir> [--dry-run] [--keep-feedback <dest>] [--yes]` | 校验外壳护栏 meta 标记后移除临时原型目录（可先归档 `feedback.json` 或渲染的 `.md`）。 |

在仓库根目录运行的 `python protobench.py …` 是对 `skills/protobench/scripts/protobench.py` 的薄封装。

## 键盘与标注交互

| 操作 | 方式 | 说明 |
| --- | --- | --- |
| 正常操作演示 | 任意按键 / 点击 | 空闲时 100% 直通；没有单键快捷键，没有 `Alt+1..9`。 |
| 添加批注 | `Shift+Click`（默认）或顶栏触发修饰键下拉 | 触发修饰键可选 `Shift`、`Alt`、`Ctrl`（`Control`）或 `none`（`hotkeys.triggerModifier` 设默认值）。添加批注弹窗保持极简：位置标签、批注正文、保存。 |
| 从画布编辑或删除已有批注 | 触发点击任意已批注元素（`open`/`resolved`/`deferred`） | 悬停显示富文本提示（状态、批注预览、`+N more`、「点击编辑/删除」）。触发点击直接进入主批注的编辑（优先级 `open` > `deferred` > `resolved`，其次最新），不产生重复；提供直接 **删除** 按钮；`+ 在此元素再加一条` 在同一元素打开干净的添加批注弹窗。 |
| 渐进式批注编辑 | 编辑弹窗 | 状态选择器；`resolved` 才显示解决说明与在哪个版本解决，`deferred` 只显示暂缓原因，`open` 不显示额外字段（保存为 `open` 会清空 `resolution`）。 |
| 开关画布标记 | 顶栏 **标记** 按钮或命令面板 → `切换批注标记显示` | 持久化（`showMarkers`）。标记按状态着色并遵循顺延版本相关模型；跨版本标记只按 `data-pb-id` 精确匹配，删除的元素不会错位落针。 |
| 按当前版本圈定批注 | 批注抽屉 `仅当前版本相关`（`#onlyCurrent`，默认开启） | 显示当前面板版本提出/解决以及从旧版顺延（未处理/暂缓/返工）的批注，顺延卡片带 `延自 vN` 徽标；取消勾选即可查看全部历史档案。 |
| 仅显示当前页可见批注 | 批注抽屉 `仅当前页可见`（`#onlyVisible`，默认关闭） | 只保留裁剪后可见矩形仍在演示视口内的批注；偏好跨刷新保留。 |
| 实时连线 | 可见演示元素到批注卡片的弯曲 SVG 连线（`#connectorLayer`） | 按状态着色的贝塞尔曲线（琥珀实线 / 绿色虚线 / 灰蓝虚线）；悬停卡片高亮该曲线并淡化其余；关闭抽屉、隐藏标记或弹窗打开时清除。 |
| 从画布定位批注 | 直接点击角标（`#n` / 数量） | 打开批注抽屉，滚动并高亮该批注卡片（其他位置的普通点击仍原样抵达演示）。 |
| 不按键标注 | 顶栏 **标注模式** 开关 | 单击任意控件即标注；按 `Esc` 或再次点击开关退出。 |
| 打开命令面板 | `Ctrl+Shift+K` / `Cmd+Shift+K` | 可在偏好设置中自定义组合键或禁用（`hotkeys.paletteShortcut`、`hotkeys.paletteEnabled` 设置默认值）。 |
| 关闭命令面板 | `Esc` 或选择命令后 | 焦点立即回到演示。 |
| 跳回批注 | 在批注抽屉中点击某条批注 | 恢复版本、情景、页面、演示状态与滚动位置，并高亮目标控件。 |
| 切换版本 / 对比 | 顶栏版本选择器 + **双屏对比** | `A` 与 `B` 并排对比，可交换左右、同步情景/页面，并在右侧面板直接标注。 |
| 筛选 / 导出批注 | 批注抽屉状态筛选；底部工具栏：Copy MD、Export MD、Export JSON、刷新 | 导出工具栏与存储状态固定在抽屉底部、批注列表下方。`export-md` 按需渲染；`feedback.json` 始终是唯一事实来源。 |

## 示例：`examples/task-pulse`

完整的多版本示例（TaskPulse 发布与待办工作台）：`v1` 经典列表基线 → `v2` 分栏卡片 + 详情抽屉 → `v3` 紧凑工具栏 + 键盘优先，情景 `normal` / `crowded` / `empty`，页面 `inbox` / `board` / `settings`，并预置 4 条批注（1 条 `resolved` 含 Agent 修订说明、2 条 `open`、1 条 `deferred`）的 `feedback.json`。

```bash
python protobench.py serve examples/task-pulse
# 或
python examples/task-pulse/serve.py
# 或直接打开 examples/task-pulse/index.html
```

## 架构概览

```text
protobench.py                      → 仓库根入口，转发到 skills/protobench/scripts/protobench.py
skills/protobench/
├── SKILL.md                       → Agent Skill 指令（六阶段工作流，含交接与文档同步）
├── scripts/protobench.py          → 零依赖 CLI（仅标准库）：init/serve/notes/resolve/export-md/handoff/digest/screenshot/clean
├── assets/shell/                  → 复制到每个原型的不可变工作台外壳：
│   ├── index.html                 → 工作台框架 + `<meta name="protobench-shell" content="protobench-v1">`
│   ├── workbench.css
│   ├── workbench.js               → 版本管理、双屏对比、视口预设、批注抽屉、标记同步、命令面板
│   ├── bridge.js                  → iframe 内适配层：批注捕获、状态同步、持久画布标记、悬停提示、跳转编辑
│   ├── snapshots.js               → 状态/快照摘要辅助
│   └── serve.py                   → 零依赖本地 HTTP 服务，持久化反馈
└── references/
    ├── contract.md                → 完整 config / ProtobenchDemo / feedback.json / CLI 规范
    └── stack-fidelity.md          → 原型前审计清单 + 各技术栈护栏（Web、GPUI、Electron/Tauri、原生桌面）
examples/task-pulse/               → 自带的多版本示例工作台
tests/test_cli.py                  → 纯标准库 unittest：外壳不可变性、CLI 命令、示例与 HTTP API 检查
tests/test_browser_e2e.py          → 浏览器端到端检查（批注、双屏对比、国际化、截图 CLI）
```

每个原型目录都是自包含的：工作台外壳、`protobench.config.js`、`versions/vN/` 与 `feedback.json`。外壳从不携带项目专属样式，所有设计都存在于配置与各版本中。

## 许可证

[MIT](LICENSE)
