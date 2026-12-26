// protobench.config.js - the only project config file for this workbench.
// It is a pure-JSON object assigned to window.ProtobenchConfig so both the
// shell (file:// or served) and the Python CLI can read it.
// Run `protobench digest <dir> --write` to refresh versions[].digest.
window.ProtobenchConfig = {
  "schemaVersion": 1,
  "id": "task-pulse",
  "title": "TaskPulse · 发布与待办工作台",
  "subtitle": "发布分诊与待办收件箱 · 3 个迭代版本",
  "titleLabels": {
    "zh-CN": "TaskPulse · 发布与待办工作台",
    "en": "TaskPulse · Release & To-do Workbench"
  },
  "subtitleLabels": {
    "zh-CN": "发布分诊与待办收件箱 · 3 个迭代版本",
    "en": "Release triage and to-do inbox · 3 iteration versions"
  },
  "locale": "auto",
  "approvedVersion": "v3",
  "hotkeys": {
    "triggerModifier": "Shift",
    "paletteShortcut": "Mod+Shift+K",
    "paletteEnabled": true
  },
  "viewports": [
    {
      "id": "1440x900",
      "label": "1440×900",
      "labelEn": "1440×900",
      "width": 1440,
      "height": 900
    },
    {
      "id": "1280x800",
      "label": "1280×800",
      "labelEn": "1280×800",
      "width": 1280,
      "height": 800
    },
    {
      "id": "1024x768",
      "label": "1024×768",
      "labelEn": "1024×768",
      "width": 1024,
      "height": 768
    },
    {
      "id": "768x1024",
      "label": "768×1024",
      "labelEn": "768×1024",
      "width": 768,
      "height": 1024
    },
    {
      "id": "390x844",
      "label": "390×844",
      "labelEn": "390×844",
      "width": 390,
      "height": 844
    },
    {
      "id": "320x800",
      "label": "320×800",
      "labelEn": "320×800",
      "width": 320,
      "height": 800
    }
  ],
  "catalog": [
    {
      "page": "inbox",
      "section": "all",
      "label": "收件箱 · 全部任务",
      "labelEn": "Inbox · All tasks"
    },
    {
      "page": "board",
      "section": "release",
      "label": "发布看板 · 里程碑",
      "labelEn": "Release board · Milestones"
    },
    {
      "page": "settings",
      "section": "general",
      "label": "工作区设置 · 通用",
      "labelEn": "Workspace settings · General"
    },
    {
      "page": "settings",
      "section": "shortcuts",
      "label": "工作区设置 · 快捷键",
      "labelEn": "Workspace settings · Shortcuts"
    }
  ],
  "scenarios": {
    "normal": {
      "label": "日常工作流",
      "labelEn": "Daily workflow",
      "labels": {
        "zh-CN": "日常工作流",
        "en": "Daily workflow"
      }
    },
    "crowded": {
      "label": "高密度压力态",
      "labelEn": "High-density stress",
      "labels": {
        "zh-CN": "高密度压力态",
        "en": "High-density stress"
      }
    },
    "empty": {
      "label": "空态 / 首次引导",
      "labelEn": "Empty / First-run",
      "labels": {
        "zh-CN": "空态 / 首次引导",
        "en": "Empty / First-run"
      }
    }
  },
  "defaultScenario": "normal",
  "defaultViewport": "1440x900",
  "versions": [
    {
      "id": "v1",
      "label": "v1 — 经典列表基线",
      "labelEn": "v1 — Classic list baseline",
      "name": "经典列表基线",
      "nameEn": "Classic list baseline",
      "entry": "index.html",
      "aliases": {
        "shortcuts": "general"
      },
      "notices": {
        "settings/shortcuts": "v1 尚未提供独立的快捷键分区，已回退到通用设置。",
        "board": "v1 只有基础看板占位，分栏与抽屉在 v2 引入。"
      },
      "scenarios": {
        "normal": {
          "label": "日常工作流",
          "labelEn": "Daily workflow",
          "labels": {
            "zh-CN": "日常工作流",
            "en": "Daily workflow"
          }
        },
        "crowded": {
          "label": "高密度压力态",
          "labelEn": "High-density stress",
          "labels": {
            "zh-CN": "高密度压力态",
            "en": "High-density stress"
          }
        },
        "empty": {
          "label": "空态 / 首次引导",
          "labelEn": "Empty / First-run",
          "labels": {
            "zh-CN": "空态 / 首次引导",
            "en": "Empty / First-run"
          }
        }
      },
      "files": [
        "index.html",
        "styles.css",
        "app.js"
      ],
      "digest": "fdaec522b2c355a97aa0297e3e0efe899932856e2866fa911a50a07f8767a752",
      "file": "versions/v1/index.html"
    },
    {
      "id": "v2",
      "label": "v2 — 分栏卡片 + 详情抽屉",
      "labelEn": "v2 — Split cards + detail drawer",
      "name": "分栏卡片 + 详情抽屉",
      "nameEn": "Split cards + detail drawer",
      "entry": "index.html",
      "aliases": {},
      "notices": {
        "inbox": "新增分栏卡片、详情抽屉、发布看板与快捷键面板。",
        "board": "新增发布里程碑看板（三列泳道）。"
      },
      "scenarios": {
        "normal": {
          "label": "日常工作流",
          "labelEn": "Daily workflow",
          "labels": {
            "zh-CN": "日常工作流",
            "en": "Daily workflow"
          }
        },
        "crowded": {
          "label": "高密度压力态",
          "labelEn": "High-density stress",
          "labels": {
            "zh-CN": "高密度压力态",
            "en": "High-density stress"
          }
        },
        "empty": {
          "label": "空态 / 首次引导",
          "labelEn": "Empty / First-run",
          "labels": {
            "zh-CN": "空态 / 首次引导",
            "en": "Empty / First-run"
          }
        }
      },
      "files": [
        "index.html",
        "styles.css",
        "app.js"
      ],
      "digest": "7b297de97a5634aff38557e55c7ddcc4eac64be295b5f833d060824fd6f4931b",
      "file": "versions/v2/index.html"
    },
    {
      "id": "v3",
      "label": "v3 — 紧凑工具栏 + 键盘优先",
      "labelEn": "v3 — Compact toolbar + keyboard first",
      "name": "紧凑工具栏 + 键盘优先",
      "nameEn": "Compact toolbar + keyboard first",
      "entry": "index.html",
      "aliases": {},
      "notices": {
        "inbox": "紧凑对齐工具栏、等宽计数与 390px 响应式布局。",
        "board": "看板卡片收敛为两行，窄屏切换为横向泳道。"
      },
      "scenarios": {
        "normal": {
          "label": "日常工作流",
          "labelEn": "Daily workflow",
          "labels": {
            "zh-CN": "日常工作流",
            "en": "Daily workflow"
          }
        },
        "crowded": {
          "label": "高密度压力态",
          "labelEn": "High-density stress",
          "labels": {
            "zh-CN": "高密度压力态",
            "en": "High-density stress"
          }
        },
        "empty": {
          "label": "空态 / 首次引导",
          "labelEn": "Empty / First-run",
          "labels": {
            "zh-CN": "空态 / 首次引导",
            "en": "Empty / First-run"
          }
        }
      },
      "files": [
        "index.html",
        "styles.css",
        "app.js"
      ],
      "digest": "5004d3fee185d4c503de5a91d4bcb839424a05f4e15cf58fe516b8f30388916b",
      "file": "versions/v3/index.html"
    }
  ]
};


