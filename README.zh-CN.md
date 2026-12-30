[English](README.md) | [简体中文](README.zh-CN.md)

# Protobench

[![CI](https://github.com/annoft/protobench/actions/workflows/ci.yml/badge.svg)](https://github.com/annoft/protobench/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

**在 AI 正式写业务代码之前，先用可交互的多版本原型做界面对比、锚定批注与定稿决策。**

零构建步骤，零 npm / pip 依赖（仅需 Python 3.9+ 标准库），适用于 **Web、React、GPUI、Electron、Tauri、Qt、WPF、SwiftUI** 等任意前端或桌面技术栈。

![Protobench 工作台](docs/images/workbench-zh.png)
*居中画布工具条（双屏对比至标记） · 窗格页头版本与定稿徽章（`v3 ✓ 定稿`） · 常驻多轮对话式批注栏（每轮 `我` / `Agent` 发言独立保留）与实时贝塞尔连线 · 画布外「演示模拟」栏。*

---

## 工作流程

```mermaid
flowchart LR
  A["1. 初始化 (init)"] --> B["2. 出 v1 / v2 + 截图自检"]
  B --> C["3. 评审标注 (Shift+点击 / 双屏)"]
  C -->|有未处理批注| B
  C -->|定稿 vN| D["4. 交接编码 (handoff)"]
  D --> E["5. 清理目录 (clean)"]
```

1. **先读真实设计规范**：画原型前，AI 先审计目标项目的真实样式 token 与控件能力边界（支持新项目探索，也支持已有软件的局部改版）。
2. **只增不改的版本迭代**：每轮修改产出新版本（`v1` → `v2` → `v3`），交给你看之前先由无头浏览器多视口截图自检溢界与报错。
3. **定稿后一次性对齐文档**：用 `handoff` 汇总已采纳决策与暂缓待办；编码期间保留原型作为对照，正式界面验收通过后再用 `clean --yes` 干净清理。

---

## 快速上手

### 作为 Agent Skill 安装

```bash
npx skills add annoft/protobench
```

*（可先运行 `npx skills add annoft/protobench --list` 预览；离线环境可直接将 `skills/protobench/` 复制到 `~/.claude/skills/`、`~/.codex/skills/` 或对应 Agent 的技能目录。）*

### 打开内置交互示例（`examples/task-pulse`）

```bash
python protobench.py serve examples/task-pulse
# 或直接用浏览器打开 examples/task-pulse/index.html（file:// 协议同样可用）
```

### 创建新的原型工作区

```bash
python protobench.py init .protobench/checkout --title "结账页改版"
```

---

## 核心能力

![双屏对比](docs/images/split-compare-zh.png)
*双屏对比支持左右（Side by Side）与上下（Top & Bottom）两种排列，适合宽屏桌面与横屏应用：冷蓝色高亮的最新版本窗格（`v3 ✓ 定稿`）对比暖琥珀只读的历史版本窗格（`v2` · `历史版本 · 只读`），双窗格贝塞尔连线实时对照，窗格页头各自控制版本 / 情景 / 页面。*

- **不可变外壳 + 极简接入**：6 个静态外壳文件托管任意数量的纯 HTML/CSS/JS 版本（`versions/vN/`），平时只需编写 `protobench.config.js` 和新版本页面；画布工具条居中排成一行，双屏对比到标记一键可达。
- **双屏对比 · 左右与上下**：支持左右并排或上下堆叠两种排列，宽屏桌面与横屏应用对照更从容。当前激活的最新版本窗格用冷蓝色描边，历史版本一律是暖琥珀只读窗格并标注「历史版本 · 只读」——可在最新版本上继续批注，历史版本严格只读。
- **锚定批注与实时连线**：`Shift+点击` 任意元素自动记录尺寸、样式、视口与交互状态，统一存入单真源 `feedback.json`（`open` → `resolved` / `deferred`）。卡片保持清爽（完整上下文导出给 Agent 使用）；点击已解决批注直达解决版本，并附带「回看」与「对比」按钮，双屏模式下同步画出双窗格贝塞尔连线。
- **常驻对话式批注**：批注栏始终可见，按迭代独立保留 `我` 与 `Agent` 的每一轮发言，编辑区仍是单一文本域。状态切换只更新状态、不伪造占位评论；历史版本严格只读（「历史版本 · 只读」）。
- **画布外「演示模拟」栏**：把「模拟新增数据、切换空态/主题」等测试触发器移出原型本体，通过 `ProtobenchDemo.controls` 声明后常驻停靠在画布顶部或左侧（无模拟控件时自动隐藏；双屏模式下同步触发）。
- **一键纯净截图 + 批量自检**：顶栏一键截取不含外壳与标注的纯原型 PNG（`POST /api/screenshot`），或用 `screenshot` 批量多视口拍图并生成溢界/报错报告 `report.md`。
- **100% 键盘透传 + 双语自适应**：空闲时不抢任何裸键与 `Alt+1..9`，工作台命令收进 `Ctrl+Shift+K` 命令面板；默认跟随浏览器语言（内置简中 / 英文），支持零改外壳扩展更多语言包。
- **定稿交接与安全清理**：标记 `approvedVersion` 定稿徽章，通过 `handoff` 输出决策交接包；完工后由带防误删校验的 `clean --yes` 清理临时目录。

---

## 常用交互与 CLI 速查

| 操作 | 方式 |
| --- | --- |
| 新增或编辑批注 | `Shift+点击` 任意元素（可在顶栏切换触发修饰键或开启标注模式） |
| 从画布定位到批注 | 直接点击元素右上角序号徽章（`#1`） |
| 打开命令面板 | `Ctrl+Shift+K` / `Cmd+Shift+K`（可改键或关闭，按 `Esc` 立即归还焦点） |
| 双版本并排对比 | 居中顶栏 **双屏对比**（支持左右 / 上下排列切换，窗格页头各自控制版本 / 情景 / 页面，可互换并支持独立 / 同步切换） |
| 截取纯原型画面 | 顶栏 **截图** 按钮（默认存 `_screenshots/`，可选浏览器下载或自定义目录） |

| 命令 | 用途 |
| --- | --- |
| `init <dir>` | 初始化工作台外壳、配置文件、初始 `v1`、`.gitignore` 与空 `feedback.json` |
| `serve <dir>` | 启动本地预览服务（实时写入 `feedback.json` + `POST /api/screenshot`） |
| `screenshot <dir>` | 无头 Chrome/Edge 多视口批量截图并输出 `report.md` 自检报告 |
| `notes <dir>` / `resolve <dir> <id>` | 查看批注，或回填 Agent 修订说明并更新状态为 `resolved` / `deferred` / `open` |
| `reply <dir> <id>` | 向批注的对话线程追加一轮发言（不覆盖历史轮次） |
| `add-note <dir>` | 以指定页面 / 分区 / 稳定目标锚点新建一条批注并设置初始状态 |
| `export-md <dir>` | 按需从 `feedback.json` 渲染 Markdown（不双写冗余文件） |
| `handoff <dir> --approved vN` | 输出定稿 UI 决策交接包（支持 `--write-config` / `--out` / `--screenshots` / `--json`） |
| `upgrade-shell <dir>` / `digest <dir>` | 升级 6 个不可变外壳文件 / 校验各版本 SHA-256 摘要 |
| `clean <dir> --yes` | 校验外壳标记后清理临时原型目录（支持 `--dry-run` 与 `--keep-feedback <路径>`） |

---

## 深入文档

- **Agent Skill 全周期工作流**（6 阶段闭环、目录落点、文档同步时机）：[`skills/protobench/SKILL.md`](skills/protobench/SKILL.md)
- **完整配置、桥接协议、i18n 与 CLI 参数**：[`skills/protobench/references/contract.md`](skills/protobench/references/contract.md)
- **跨技术栈保真约束**（Web、React、GPUI、Electron/Tauri、Qt、WPF、SwiftUI）：[`skills/protobench/references/stack-fidelity.md`](skills/protobench/references/stack-fidelity.md)
- **内置三版本交互示例**：[`examples/task-pulse/`](examples/task-pulse/)

## 开源协议

[MIT](LICENSE)
