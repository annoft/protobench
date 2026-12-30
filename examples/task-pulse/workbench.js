/* protobench workbench — immutable shell orchestrator.
 * Reads window.ProtobenchConfig (id, title, versions, catalog, scenarios, viewports, hotkeys).
 * Single source of truth: feedback.json (schema v2). Markdown is generated on demand only.
 */
(() => {
  'use strict';

  /* ------------------------------------------------------------------ *
   * 0. Config + tiny helpers
   * ------------------------------------------------------------------ */
  const CONFIG = window.ProtobenchConfig || {};
  const PROJECT_ID = String(CONFIG.id || 'protobench').replace(/[^A-Za-z0-9_-]/g, '-') || 'protobench';
  const VERSIONS = Array.isArray(CONFIG.versions) ? CONFIG.versions : [];
  // Optional "approved / 定稿" version id surfaced as a badge in 4 places.
  const APPROVED_VERSION = typeof CONFIG.approvedVersion === 'string' && CONFIG.approvedVersion.trim() ? CONFIG.approvedVersion.trim() : '';
  const isApprovedVersion = id => !!APPROVED_VERSION && id === APPROVED_VERSION;
  const CATALOG = Array.isArray(CONFIG.catalog) ? CONFIG.catalog : [];
  const GLOBAL_SCENARIOS = (CONFIG.scenarios && typeof CONFIG.scenarios === 'object') ? CONFIG.scenarios : {};
  const CHANNEL = 'protobench-v1';
  const ORIGIN = location.protocol === 'file:' ? '*' : location.origin;
  const MOD = /Mac|iPhone|iPad|iPod/i.test(navigator.platform || '') ? '⌘' : 'Ctrl';
  const NS = 'protobench:' + PROJECT_ID + ':';
  const STORE_KEY = NS + 'feedback.v2';
  const PREFS_KEY = NS + 'prefs.v1';
  const HIDDEN_KEY = NS + 'hidden.v1';
  const RELOAD_MARK = NS + 'reload';

  const $ = (selector, root = document) => root.querySelector(selector);
  const $$ = (selector, root = document) => Array.from(root.querySelectorAll(selector));
  const el = (tag, attrs = {}, ...children) => {
    const node = document.createElement(tag);
    for (const [key, value] of Object.entries(attrs || {})) {
      if (value === null || value === undefined || value === false) continue;
      if (key === 'class') node.className = value;
      else if (key === 'text') node.textContent = value;
      else if (key === 'dataset') Object.assign(node.dataset, value);
      else if (key.startsWith('on') && typeof value === 'function') node.addEventListener(key.slice(2), value);
      else node.setAttribute(key, value === true ? '' : String(value));
    }
    for (const child of children.flat()) {
      if (child === null || child === undefined || child === false) continue;
      node.append(child instanceof Node ? child : document.createTextNode(String(child)));
    }
    return node;
  };
  function makeOption(text, value) {
    const option = document.createElement('option');
    option.textContent = String(text);
    option.value = String(value);
    return option;
  }

  /* ------------------------------------------------------------------ *
   * 1. i18n — zero-dependency, extensible locale framework
   *
   *   Built-in packs: zh-CN (简体中文), en (English).
   *   Extension points (no shell edits required):
   *     - window.ProtobenchLocales = { 'ja': { label, dir?, fallback?, messages } }
   *       (declare BEFORE workbench.js boots — via an extra <script> or config)
   *     - CONFIG.locales = { 'ja': { label, dir?, fallback?, messages } }
   *       (inside window.ProtobenchConfig, pure JSON)
   *     - window.ProtobenchI18n.register(code, pack) at runtime
   *       (pack = { label, dir?, fallback?, messages } or a flat { key: text } map)
   *   Public API (window.ProtobenchI18n):
   *     register(code, pack), list(), resolve(requested), getPreference(),
   *     getLocale(), setLocale(codeOrAuto), t(key, vars), defaultFallback
   * ------------------------------------------------------------------ */
  const DEFAULT_FALLBACK_LOCALE = 'en';
  // BCP-47-ish tag: language[-script][-region][-variant]* (zh-CN, en, ja, zh-Hant-TW, es-419)
  const BCP47_RE = /^[A-Za-z]{2,3}(-[A-Za-z]{4})?(-([A-Za-z]{2}|[0-9]{3}))?(-[A-Za-z0-9]{4,8})*$/;
  const FORBIDDEN_LOCALE_KEYS = new Set(['__proto__', 'constructor', 'prototype']);
  const hasOwn = (obj, key) => Object.prototype.hasOwnProperty.call(obj, key);

  function canonicalLocaleTag(tag) {
    const parts = String(tag == null ? '' : tag).trim().replace(/_/g, '-').split('-').filter(Boolean);
    if (!parts.length) return '';
    const norm = parts.map((p, i) => {
      if (i === 0) return p.toLowerCase();
      if (p.length === 4) return p[0].toUpperCase() + p.slice(1).toLowerCase(); // script: Latn, Hans
      if (p.length === 2 && /^[A-Za-z]+$/.test(p)) return p.toUpperCase();      // region: CN, TW
      return p.toLowerCase();
    }).join('-');
    return BCP47_RE.test(norm) ? norm : '';
  }
  const localeBase = tag => {
    const s = typeof tag === 'string' ? tag : '';
    return s.split('-')[0].toLowerCase();
  };
  function isSafeKey(key) {
    return typeof key === 'string' && key.length > 0 && !FORBIDDEN_LOCALE_KEYS.has(key);
  }

  const BUILTIN_LOCALES = {
    'zh-CN': {
      brandFallback: '原型工作台',
      versionA: '版本', versionB: '版本 B', compareToggle: '双屏对比', compareToggleTitle: '同屏双版本对比', swapTitle: '交换左右版本',
      swapTitleVertical: '交换上下版本',
      compareLayoutTitle: '切换双屏对比的排列方式（左右 / 上下）',
      compareLayoutHorizontal: '左右', compareLayoutVertical: '上下',
      layoutHorizontal: '左右', layoutVertical: '上下',
      toastCompareLayout: '双屏排列：{layout}',
      toastCompareLayoutOff: '双屏对比未开启，先开启双屏对比再切换排列',
      compareLayoutCommand: '双屏对比 · 切换排列（左右 / 上下）',
      compareLayoutHCommand: '双屏对比 · 左右排列',
      compareLayoutVCommand: '双屏对比 · 上下排列',
      syncCompare: '同步联动', syncCompareTitle: '双屏时同步页面与情景',
      scenario: '情景', page: '页面', manage: '版本管理', manageTitle: '版本管理', viewport: '视口', zoom: '缩放',
      annotate: '标注', annotateTitle: '标注模式：开启后单击预览即可批注（Esc 退出）',
      markers: '标记', markersTitle: '批注标记：在画布上为已有批注的元素显示状态角标（点击角标可定位到批注）',
      toastMarkersOn: '已显示画布批注标记', toastMarkersOff: '已隐藏画布批注标记',
      toggleMarkers: '切换批注标记显示',
      markerHintEdit: '点击编辑/删除', markerHintAdd: '点击新建批注',
      markerMoreFmt: '另有 {n} 条', markerResolvedInFmt: '解决于 {v}',
      editorAddAnother: '+ 在此元素再加一条',
      addAnotherTitle: '此元素已有批注，继续添加一条新批注',
      editorDeleteBtn: '删除',
      editorDeleteReplyBtn: '删除此回复',
      editorConfirmDeleteReply: '确认删除回复',
      editorDeleteReplyTitle: '删除这条回复？',
      triggerSelectTitle: '单击触发批注所用的修饰键',
      triggerOptShift: 'Shift+点击', triggerOptAlt: 'Alt+点击', triggerOptControl: 'Ctrl+点击', triggerOptNone: '仅开关',
      triggerLabelShift: 'Shift+点击', triggerLabelAlt: 'Alt+点击', triggerLabelControl: 'Ctrl+点击', triggerLabelNone: '仅开关',
      toastTrigger: '批注触发键：{label}',
      command: '命令', paletteTitle: '命令面板', commandBarLabel: '命令面板…',
      notes: '批注', notesToggleTitle: '批注列表常驻显示，无需展开', notesPanelTitle: '批注', closeNotes: '退出双屏对比',
      historyBadge: '历史版本 · 只读',
      toastHistoryReadOnly: '历史版本只读，请切换到最新版本（{v}）再批注',
      toastHistoryPinReadOnly: '历史版本仅可查看，编辑请切换到最新版本（{v}）',
      toastAnnotationRevisit: '历史版本仅可查看批注，请切换到最新版本（{v}）再批注',
      historyReadOnlyHint: '历史版本仅可查看',
      historyReadOnlyTitle: '历史版本仅可查看 · 切换到最新版本（{v}）后可批注',
      latestVersionTag: '最新版本',
      annotateReadOnlyTitle: '当前未预览最新版本（{v}），无法批注',
      zoomFit: '适配', zoom50: '50%',
      filterAll: '全部', filterOpen: '未处理', filterResolved: '已解决', filterDeferred: '暂缓',
      onlyCurrent: '仅当前版本相关',
      onlyVisible: '仅当前页可见',
      onlyVisibleTitle: '只显示目标元素当前在演示页上可见的批注',
      carriedFromVersion: '延自 {v}',
      copyMd: '复制 MD', exportMd: '导出 MD', exportJson: '导出 JSON', refresh: '刷新', retry: '重新检测',
      notesTitle: '批注', cancel: '取消', save: '保存', ok: '确定',
      managerNote: '隐藏只影响本机版本列表，至少保留一个可用版本；所有批注均保留。',
      removalNote: '请选择当前工作台所在目录。文件一经删除无法撤销。',
      removalErase: '选择目录并永久删除',
      recorderTitle: '录制命令面板快捷键',
      recorderHint: '请按下你想要的组合键（需包含 Ctrl/Cmd 或 Alt）。',
      palettePlaceholder: '搜索命令、版本、页面、情景、筛选批注…',
      paletteFootHint: '↑↓ 选择 · Enter 执行 · Esc 关闭',
      paletteEmpty: '没有匹配的命令',
      groupVersions: '版本与对比', groupRoute: '页面与情景', groupView: '视口与缩放', groupAnnotate: '标注', groupNotes: '批注',
      groupPrefs: '偏好设置', groupLanguage: '语言', groupPalette: '命令面板',
      groupSimulator: '演示模拟', groupCapture: '一键截图',
      controlsSub: '仅作用于原型预览',
      controlsPanelTitle: '演示模拟', controlsPanelSub: '仅作用于原型预览',
      controlsSyncNote: '双屏同步触发',
      simDockPositionLabel: '停靠位置',
      simDockTop: '停靠到顶部',
      simDockLeft: '停靠到左侧',
      simDockTopCommand: '演示模拟：停靠到顶部',
      simDockLeftCommand: '演示模拟：停靠到左侧',
      approvedBadge: '定稿',
      captureBtn: '截图', captureBtnTitle: '截取 Demo 本体 → {target}',
      captureCommand: '截取当前 Demo 截图',
      captureTargetTitle: '选择截图保存位置',
      captureMenuLabel: '保存到', captureTargetProject: '项目内置目录 (_screenshots/)', captureTargetDownload: '浏览器下载目录', captureTargetCustom: '自定义目录…',
      captureChangeFolder: '更换自定义目录…',
      captureNeedsServerShort: '需本地服务器（serve.py）',
      toastCaptureSaved: '已保存截图：{path}',
      toastCaptureDownloaded: '已下载截图：{name}',
      toastCaptureSavedFolder: '已保存到 {folder}/{name}',
      toastCaptureNeedsServer: '一键截图需要本地服务器（serve.py / protobench serve），请用本地服务器打开工作台后重试',
      toastCaptureNoPane: '当前没有可截图的预览',
      toastCaptureFail: '截图失败',
      toastCaptureDirFail: '无法选择自定义目录',
      toastCaptureCustomUnsupported: '当前浏览器不支持自定义目录，已切换到浏览器下载',
      toastCaptureTargetCustom: '点击“截图”时将选择自定义目录',
      annotateModeOn: '标注模式', annotateModeOff: '关闭标注模式',
      openPalette: '打开命令面板',
      reply: '回复', send: '发送', messageEdit: '编辑', messageDelete: '删除',
      replyPlaceholder: '补充说明或回复…（Ctrl+Enter 发送）',
      you: '我', agent: 'Agent', messageEmpty: '内容不能为空',
      messageSaved: '回复已保存', messageDeleted: '已删除该条回复', noteReopened: '已重新打开批注',
      statusChangeOpen: '重开', statusChangeResolved: '已解决', statusChangeDeferred: '暂缓',
      editorAddRound: '添加新回复', editorAddNote: '添加批注', editorEditNote: '编辑批注',
      editorDeleteTitle: '删除这条批注？',
      editorHistoryTitle: '历史记录', editorResponseLabel: '回复内容',
      editorResolvedLabel: '解决说明', editorDeferredLabel: '暂缓原因',
      threadBadgeUser: '我', threadBadgeAgent: 'Agent',
      deletedTimes: '{n} 次修改',
      readOnlyNote: '只读', editRoundTitle: '编辑这条回复', deleteRound: '删除这条回复',
      editorStatusChangeNote: '仅切换状态不会追加消息；填写文字后会追加一条带状态标记的消息，历史记录全部保留',
      editorRoundOpen: '重开', editorRoundResolved: '标记为已解决', editorRoundDeferred: '标记为暂缓',
      editorRoundStatus: '状态变更',
      editorReplyToNote: '回复并补充一条消息（历史记录全部保留）',
      copyMdAction: '复制 Markdown（当前筛选）', exportMdAction: '导出 Markdown 文件', exportJsonAction: '导出 feedback.json',
      refreshAction: '刷新磁盘上的 feedback.json', syncAction: '同步 / 绑定本地目录',
      language: '语言', languageAuto: '跟随浏览器（{name}）',
      customizeShortcut: '自定义命令面板快捷键…', disableShortcut: '关闭命令面板快捷键', enableShortcut: '启用命令面板快捷键',
      closePanelShortcut: '关闭面板快捷键',
      statusOpen: '未处理', statusResolved: '已解决', statusDeferred: '暂缓',
      jump: '点击回跳到这个位置',
      edit: '编辑', del: '删除',
      editorAdd: '添加批注', editorEdit: '编辑批注', editorDeleteTitle: '删除这条批注？',
      editorSave: '保存批注', editorSaveEdit: '保存修改', editorConfirmDelete: '确认删除',
      editorTextPlaceholder: '写下你想调整的地方…',
      editorReplyRoundPlaceholder: '编辑这条回复…',
      editorResolveOptionalPlaceholder: '可选：填写解决说明（留空则仅切换状态）…',
      editorDeferredOptionalPlaceholder: '可选：填写暂缓原因（留空则仅切换状态）…',
      editorReplyOpenPlaceholder: '写下补充回复或调整说明…',
      editorReplyRoundLabel: '编辑回复',
      editorStatus: '状态', editorResolution: '解决说明', editorDeferral: '暂缓原因', editorResolvedIn: '在哪个版本解决',
      editorResolvedInNone: '不指定版本', editorResolutionPlaceholder: '简要说明如何解决…',
      editorDeferralPlaceholder: '简要说明为何暂缓…',
      editorRequired: '请填写批注内容',
      editorEmpty: '内容不能为空：请填写回复，或切换状态以仅更新状态',
      editorContext: '位置',
      resolutionTitle: '解决说明', resolvedIn: '解决于', byAgent: 'Agent', byUser: '用户',
      resView: '回看 {v}', resCompare: '对比 {a}↔{b}',
      resMoved: '{v} 移至「{page}」',
      syncCompareShort: '同步',
      paneVersionLabel: '版本 A', paneVersionBLabel: '版本 B',
      paneScenarioLabel: '情景 A', paneScenarioBLabel: '情景 B',
      panePageLabel: '页面 A', panePageBLabel: '页面 B',
      noteTime: '时间',
      removeVersionTitle: '永久删除 {v}？',
      removeVersionScope: '仅删除 versions/{id}/ 下的快照文件；批注保留。',
      noVersions: '暂无可用版本，请在版本管理中恢复或检查快照文件。',
      hidden: '已隐藏', visible: '可见', missing: '不可用', currentPreview: '当前预览',
      versionNoteCount: '{n} 条批注',
      versionNameSuffix: '{id} {name}',
      show: '显示', hide: '隐藏',
      permanently: '永久删除',
      filterVersionsPlaceholder: '按版本号或名称筛选',
      versionFilterEmpty: '没有匹配的版本',
      thisIsA: 'A', thisIsB: 'B',
      storedLampLocal: '仅存于本机浏览器 · 点击「同步」绑定本地目录或运行 serve.py',
      storedLampServer: '已连接本地服务 · 实时写入 feedback.json',
      storedLampFs: '已绑定本地目录 · 实时写入 feedback.json',
      storedLampSaved: '点击状态点恢复对本地目录的写入权限',
      syncServer: '已连接', syncPending: '待同步', syncFs: '已绑定', syncLocal: '同步',
      syncPendingCount: '待同步 ({n})', syncLocalCount: '仅本机 ({n})',
      toastCopied: '已复制 Markdown', toastCopyFailed: '复制失败，请手动导出 Markdown',
      toastExportedMd: '已生成 {name}', toastExportedJson: '已生成 {name}',
      toastSaved: '批注已保存', toastSavedServer: '已写入 feedback.json', toastSavedFs: '已写入 feedback.json',
      toastDeleted: '已删除批注', toastRefreshDone: '已刷新 feedback.json（{n} 条）',
      toastRefreshFailed: '刷新失败', toastSynced: '已同步 feedback.json', toastBindDir: '已绑定目录并写入 {n} 条批注',
      toastUnavailable: '请运行 serve.py 或使用支持目录授权的浏览器来落盘',
      toastPickDirFail: '未能绑定本地目录',
      toastDirLost: '目录写入权限失效，请重新授权',
      toastDiskWriteFail: '写入 feedback.json 失败',
      toastNoServ: '未检测到本地服务或目录写入',
      toastVersionCopied: '已复制 {v} 的 Markdown',
      toastLanguage: '语言已切换为 {name}',
      toastLanguageAuto: '语言已切换为 {name}（跟随浏览器）',
      toastPaletteDisabled: '已关闭命令面板快捷键',
      toastPaletteEnabled: '已启用命令面板快捷键',
      toastShortcutSaved: '快捷键已更新：{sc}',
      toastShortcutInvalid: '该组合键无效，需要包含 Ctrl/Cmd 或 Alt',
      toastAnnotateOn: '标注模式已开启：单击预览即可批注，Esc 退出',
      toastAnnotateOff: '标注模式已关闭',
      toastApprox: '原控件不可见，已回到附近位置',
      toastLocateFail: '无法回跳到该位置',
      toastStateUnregistered: '当前页面未注册，无法添加批注',
      toastVersionMissing: '版本 {v} 暂不可用',
      toastBlocked: '此批注对应的版本或页面不可用',
      toastPollError: '读取 feedback.json 失败',
      toastPollSynced: '已同步磁盘上的最新批注',
      toastNoChange: '没有新变更',
      toastRecording: '正在录制…',
      toastRecorded: '已记录：{sc}',
      toastRecorderNeedMod: '请包含 Ctrl/Cmd 或 Alt 修饰键',
      toastSyncPermLost: '同步权限失效',
      toastNeedServer: '请运行 serve.py 或使用目录授权',
      toastFSUnsupported: '当前浏览器不支持目录授权',
      toastHiddenMin: '至少保留一个可用版本',
      toastHiddenSet: '版本显示已更新',
      versionTestPlaceholder: '点击测试所选版本',
      remove: '移除',
      zoomLabel: '适配',
      titleSeparator: ' · ',
      arrow: '→',
      searchEmpty: '没有匹配项',
      paletteHint: '提示',
      selectorTrigger: '按住触发标注的修饰键',
      editorTextLabel: '批注内容',
      onlyCurrentTitle: '显示本版提出、本版解决以及从旧版顺延（未处理/暂缓/返工）的批注；已在更早版本解决的自动隐藏',
      close: '关闭',
      back: '返回',
      markdownEmpty: '（暂无批注）',
      markdownProject: '项目',
      markdownViewport: '视口',
      markdownText: '文本',
      markdownRect: '区域',
      markdownStyles: '样式',
      markdownStateAnchors: '状态锚点',
      markdownState: '状态',
      markdownProjectLine: '> 项目 / Project: `{project}` · {time}: {updated} · {n}',
      markdownBullet: '- {k}: {v}',
      markdownBulletMarkdown: '   - {k}：{v}',
      markdownBulletViewport: '   - 视口 `{preset}`{size}',
      markdownRectSize: '   - 区域 `{size}` @ ({x}, {y})',
      storageWriteFail: '无法写入本地存储，当前更改仅本次有效。',
      snapshotChanged: '版本清单或文件内容不一致，已停止。',
      snapshotWrongRoot: '目录不匹配，请选择当前打开的工作台目录。',
      snapshotInvalidId: '请使用唯一的 v 加数字版本号',
      snapshotCleanupFail: '无法安全移除临时校验文件',
      snapshotExtraFile: '目录内有额外文件或子目录，已停止。',
      snapshotNeedLocal: '请用支持目录授权的 Edge 或 Chrome 在本地打开工作台。',
      snapshotStateChanged: '版本状态已变化，请刷新后重试。',
      snapshotNoPerm: '没有目录读写权限。',
      snapshotRetainedBroken: '无法确认保留版',
      snapshotRetainedBrokenTail: '完整，未删除快照。',
      snapshotPartial: '清理未完成，已移除',
      snapshotPartialTail: '个文件，请检查版本目录。'
    },
    'en': {
      brandFallback: 'Prototype Workbench',
      versionA: 'Version', versionB: 'Version B', compareToggle: 'Split Compare', compareToggleTitle: 'Compare two versions side by side', swapTitle: 'Swap versions',
      swapTitleVertical: 'Swap versions (top & bottom)',
      compareLayoutTitle: 'Switch the Split Compare layout (side by side / top & bottom)',
      compareLayoutHorizontal: 'Side by side', compareLayoutVertical: 'Top & bottom',
      layoutHorizontal: 'Side by side', layoutVertical: 'Top & bottom',
      toastCompareLayout: 'Compare layout: {layout}',
      toastCompareLayoutOff: 'Split Compare is off; turn it on before switching the layout',
      compareLayoutCommand: 'Split Compare: Toggle layout (side by side / top & bottom)',
      compareLayoutHCommand: 'Split Compare: Side by side',
      compareLayoutVCommand: 'Split Compare: Top & bottom',
      syncCompare: 'Sync', syncCompareTitle: 'Sync page and scenario across panes',
      scenario: 'Scenario', page: 'Page', manage: 'Versions', manageTitle: 'Version Manager', viewport: 'Viewport', zoom: 'Zoom',
      annotate: 'Annotate', annotateTitle: 'Annotate mode: click preview to note (Esc exits)',
      markers: 'Pins', markersTitle: 'Annotation pins: show status corner badges on annotated elements (click a badge to focus its note)',
      toastMarkersOn: 'Canvas annotation pins shown', toastMarkersOff: 'Canvas annotation pins hidden',
      toggleMarkers: 'Toggle annotation pins',
      markerHintEdit: 'Click to edit or delete', markerHintAdd: 'Click to add a new note',
      markerMoreFmt: '+{n} more', markerResolvedInFmt: 'Resolved in {v}',
      editorAddAnother: '+ Add another note here',
      addAnotherTitle: 'This element already has notes; start another new note',
      editorDeleteBtn: 'Delete',
      editorDeleteReplyBtn: 'Delete reply',
      editorConfirmDeleteReply: 'Confirm delete reply',
      editorDeleteReplyTitle: 'Delete this reply?',
      triggerSelectTitle: 'Modifier that triggers annotation on click',
      triggerOptShift: 'Shift+Click', triggerOptAlt: 'Alt+Click', triggerOptControl: 'Ctrl+Click', triggerOptNone: 'Toggle only',
      triggerLabelShift: 'Shift+Click', triggerLabelAlt: 'Alt+Click', triggerLabelControl: 'Ctrl+Click', triggerLabelNone: 'Toggle only',
      toastTrigger: 'Annotation trigger: {label}',
      command: 'Command', paletteTitle: 'Command Palette', commandBarLabel: 'Command Palette…',
      notes: 'Notes', notesToggleTitle: 'The notes panel is always visible', notesPanelTitle: 'Notes', closeNotes: 'Exit Split Compare',
      historyBadge: 'History · Read-only',
      toastHistoryReadOnly: 'Historical version is read-only. Switch to latest ({v}) to annotate.',
      toastHistoryPinReadOnly: 'Historical version is view-only. Switch to latest ({v}) to edit.',
      toastAnnotationRevisit: 'Historical version is view-only. Switch to latest ({v}) to annotate.',
      historyReadOnlyHint: 'Read-only on historical version',
      historyReadOnlyTitle: 'Read-only on historical version · switch to latest ({v}) to annotate',
      latestVersionTag: 'Latest',
      annotateReadOnlyTitle: 'Not previewing the latest version ({v}); annotations are read-only',
      zoomFit: 'Fit', zoom50: '50%',
      filterAll: 'All', filterOpen: 'Open', filterResolved: 'Resolved', filterDeferred: 'Deferred',
      onlyCurrent: 'Relevant to version',
      onlyVisible: 'Visible on page only',
      onlyVisibleTitle: 'Only show notes whose target element is currently visible on the demo page',
      carriedFromVersion: 'from {v}',
      copyMd: 'Copy MD', exportMd: 'Export MD', exportJson: 'Export JSON', refresh: 'Refresh', retry: 'Retry',
      notesTitle: 'Notes', cancel: 'Cancel', save: 'Save', ok: 'OK',
      managerNote: 'Hiding only affects the local version list; at least one version stays visible. Notes are kept.',
      removalNote: 'Pick the current workbench directory. Deleted files cannot be restored.',
      removalErase: 'Choose directory and delete permanently',
      recorderTitle: 'Record palette shortcut',
      recorderHint: 'Press the chord you want (must include Ctrl/Cmd or Alt).',
      palettePlaceholder: 'Search commands, versions, pages, scenarios, filters…',
      paletteFootHint: '↑↓ select · Enter run · Esc close',
      paletteEmpty: 'No matching command',
      groupVersions: 'Versions & compare', groupRoute: 'Page & scenario', groupView: 'Viewport & zoom', groupAnnotate: 'Annotate', groupNotes: 'Notes',
      groupPrefs: 'Preferences', groupLanguage: 'Language', groupPalette: 'Command palette',
      groupSimulator: 'Demo Simulator', groupCapture: 'Screenshot',
      controlsSub: 'Preview-only mock controls',
      controlsPanelTitle: 'Demo Simulator', controlsPanelSub: 'Preview-only mock controls',
      controlsSyncNote: 'Synced across both panes',
      simDockPositionLabel: 'Dock position',
      simDockTop: 'Dock to top',
      simDockLeft: 'Dock to left',
      simDockTopCommand: 'Demo Simulator: Dock to top',
      simDockLeftCommand: 'Demo Simulator: Dock to left',
      approvedBadge: 'Approved',
      captureBtn: 'Shot', captureBtnTitle: 'Capture Demo canvas → {target}',
      captureCommand: 'Capture current Demo screenshot',
      captureTargetTitle: 'Choose where screenshots are saved',
      captureMenuLabel: 'Save to', captureTargetProject: 'Project folder (_screenshots/)', captureTargetDownload: 'Browser Downloads', captureTargetCustom: 'Custom folder…',
      captureChangeFolder: 'Change folder…',
      captureNeedsServerShort: 'Needs local server (serve.py)',
      toastCaptureSaved: 'Saved screenshot: {path}',
      toastCaptureDownloaded: 'Downloaded screenshot: {name}',
      toastCaptureSavedFolder: 'Saved to {folder}/{name}',
      toastCaptureNeedsServer: 'One-click capture needs the local server (serve.py / protobench serve). Open the workbench via the local server and retry.',
      toastCaptureNoPane: 'No preview to capture',
      toastCaptureFail: 'Screenshot failed',
      toastCaptureDirFail: 'Could not pick the custom folder',
      toastCaptureCustomUnsupported: 'Custom folders are unsupported in this browser; switched to Browser Downloads',
      toastCaptureTargetCustom: 'Pick a custom folder when you click Shot',
      annotateModeOn: 'Annotate mode', annotateModeOff: 'Turn off annotate mode',
      openPalette: 'Open command palette',
      reply: 'Reply', send: 'Send', messageEdit: 'Edit', messageDelete: 'Delete',
      replyPlaceholder: 'Add a reply… (Ctrl+Enter to send)',
      you: 'You', agent: 'Agent', messageEmpty: 'Message cannot be empty',
      messageSaved: 'Reply saved', messageDeleted: 'Reply deleted', noteReopened: 'Note reopened',
      statusChangeOpen: 'Reopened', statusChangeResolved: 'Resolved', statusChangeDeferred: 'Deferred',
      editorAddRound: 'Add reply', editorAddNote: 'Add note', editorEditNote: 'Edit note',
      editorDeleteTitle: 'Delete this note?',
      editorHistoryTitle: 'History', editorResponseLabel: 'Reply',
      editorResolvedLabel: 'Resolution', editorDeferredLabel: 'Deferral reason',
      threadBadgeUser: 'You', threadBadgeAgent: 'Agent',
      deletedTimes: 'edited {n}×',
      readOnlyNote: 'Read-only', editRoundTitle: 'Edit this reply', deleteRound: 'Delete this reply',
      editorStatusChangeNote: 'Switching status alone adds no message; adding text appends one status-tagged message and history is preserved',
      editorRoundOpen: 'Reopen', editorRoundResolved: 'Mark resolved', editorRoundDeferred: 'Mark deferred',
      editorRoundStatus: 'Status change',
      editorReplyToNote: 'Reply with a new message (history is preserved)',
      copyMdAction: 'Copy Markdown (filtered)', exportMdAction: 'Export Markdown file', exportJsonAction: 'Export feedback.json',
      refreshAction: 'Reload feedback.json from disk', syncAction: 'Sync / bind a local directory',
      language: 'Language', languageAuto: 'Follow browser ({name})',
      customizeShortcut: 'Customize palette shortcut…', disableShortcut: 'Disable palette shortcut', enableShortcut: 'Enable palette shortcut',
      closePanelShortcut: 'Disable panel shortcut',
      statusOpen: 'Open', statusResolved: 'Resolved', statusDeferred: 'Deferred',
      jump: 'Jump back to this spot',
      edit: 'Edit', del: 'Delete',
      editorAdd: 'Add note', editorEdit: 'Edit note', editorDeleteTitle: 'Delete this note?',
      editorSave: 'Save note', editorSaveEdit: 'Save changes', editorConfirmDelete: 'Delete',
      editorTextPlaceholder: 'Describe what should change…',
      editorReplyRoundPlaceholder: 'Edit this reply…',
      editorResolveOptionalPlaceholder: 'Optional: describe the resolution (leave blank to only change status)…',
      editorDeferredOptionalPlaceholder: 'Optional: explain why this is deferred (leave blank to only change status)…',
      editorReplyOpenPlaceholder: 'Write a reply or follow-up…',
      editorReplyRoundLabel: 'Edit reply',
      editorStatus: 'Status', editorResolution: 'Resolution', editorDeferral: 'Deferral reason', editorResolvedIn: 'Resolved in version',
      editorResolvedInNone: 'No specific version', editorResolutionPlaceholder: 'Brief summary of how it was resolved…',
      editorDeferralPlaceholder: 'Brief reason for deferring…',
      editorRequired: 'Please enter a note',
      editorEmpty: 'Nothing to save: enter a reply, or switch the status to change status only',
      editorContext: 'Location',
      resolutionTitle: 'Resolution', resolvedIn: 'Resolved in', byAgent: 'Agent', byUser: 'User',
      resView: 'View {v}', resCompare: 'Compare {a}↔{b}',
      resMoved: 'Moved to "{page}" in {v}',
      syncCompareShort: 'Sync',
      paneVersionLabel: 'Version A', paneVersionBLabel: 'Version B',
      paneScenarioLabel: 'Scenario A', paneScenarioBLabel: 'Scenario B',
      panePageLabel: 'Page A', panePageBLabel: 'Page B',
      noteTime: 'Time',
      removeVersionTitle: 'Permanently delete {v}?',
      removeVersionScope: 'Only versions/{id}/ snapshot files are removed; notes are kept.',
      noVersions: 'No available versions. Restore or check snapshot files in Versions.',
      hidden: 'Hidden', visible: 'Visible', missing: 'Unavailable', currentPreview: 'Previewing',
      versionNoteCount: '{n} notes',
      versionNameSuffix: '{id} {name}',
      show: 'Show', hide: 'Hide',
      permanently: 'Delete permanently',
      filterVersionsPlaceholder: 'Filter by id or name',
      versionFilterEmpty: 'No matching version',
      thisIsA: 'A', thisIsB: 'B',
      storedLampLocal: 'Local only · click to bind a directory or run serve.py',
      storedLampServer: 'Connected to local server · writing feedback.json',
      storedLampFs: 'Directory bound · writing feedback.json',
      storedLampSaved: 'Click the status dot to restore write access to the bound directory',
      syncServer: 'Connected', syncPending: 'Sync', syncFs: 'Bound', syncLocal: 'Sync',
      syncPendingCount: 'Sync ({n})', syncLocalCount: 'Local only ({n})',
      toastCopied: 'Markdown copied', toastCopyFailed: 'Copy failed; export Markdown instead',
      toastExportedMd: 'Saved {name}', toastExportedJson: 'Saved {name}',
      toastSaved: 'Note saved', toastSavedServer: 'Written to feedback.json', toastSavedFs: 'Written to feedback.json',
      toastDeleted: 'Note deleted', toastRefreshDone: 'Reloaded feedback.json ({n} notes)',
      toastRefreshFailed: 'Refresh failed', toastSynced: 'feedback.json synced', toastBindDir: 'Directory bound, {n} notes written',
      toastUnavailable: 'Run serve.py or use a browser with directory authorization',
      toastPickDirFail: 'Could not bind the local directory',
      toastDirLost: 'Directory permission lost; re-authorize',
      toastDiskWriteFail: 'Failed to write feedback.json',
      toastNoServ: 'No local server or directory sync available',
      toastVersionCopied: 'Copied Markdown for {v}',
      toastLanguage: 'Language switched to {name}',
      toastLanguageAuto: 'Language switched to {name} (following browser)',
      toastPaletteDisabled: 'Palette shortcut disabled',
      toastPaletteEnabled: 'Palette shortcut enabled',
      toastShortcutSaved: 'Shortcut updated: {sc}',
      toastShortcutInvalid: 'Invalid chord; include Ctrl/Cmd or Alt',
      toastAnnotateOn: 'Annotate mode on: click to note, Esc exits',
      toastAnnotateOff: 'Annotate mode off',
      toastApprox: 'Original control hidden; jumped nearby',
      toastLocateFail: 'Could not jump to that spot',
      toastStateUnregistered: 'Page not registered; cannot annotate',
      toastVersionMissing: 'Version {v} is unavailable',
      toastBlocked: 'This note’s version or page is unavailable',
      toastPollError: 'Could not read feedback.json',
      toastPollSynced: 'Synced latest notes from disk',
      toastNoChange: 'Nothing changed',
      toastRecording: 'Recording…',
      toastRecorded: 'Recorded: {sc}',
      toastRecorderNeedMod: 'Include Ctrl/Cmd or Alt',
      toastSyncPermLost: 'Sync permission lost',
      toastNeedServer: 'Run serve.py or bind a directory',
      toastFSUnsupported: 'Directory authorization unsupported',
      toastHiddenMin: 'At least one version must stay visible',
      toastHiddenSet: 'Version visibility updated',
      versionTestPlaceholder: 'Click to test the selected version',
      remove: 'Remove',
      zoomLabel: 'Fit',
      titleSeparator: ' · ',
      arrow: '→',
      searchEmpty: 'No match',
      paletteHint: 'Hint',
      selectorTrigger: 'Hold to trigger annotation',
      editorTextLabel: 'Note text',
      onlyCurrentTitle: 'Show notes raised or resolved in this version plus carried-forward open/deferred/rework items; hide items already settled earlier',
      close: 'Close',
      back: 'Back',
      markdownEmpty: '(no notes)',
      markdownProject: 'Project',
      markdownViewport: 'Viewport',
      markdownText: 'text',
      markdownRect: 'rect',
      markdownStyles: 'styles',
      markdownStateAnchors: 'stateAnchors',
      markdownState: 'state',
      markdownProjectLine: '> Project: `{project}` · {time}: {updated} · {n}',
      markdownBullet: '- {k}: {v}',
      markdownBulletMarkdown: '   - {k}: {v}',
      markdownBulletViewport: '   - viewport `{preset}`{size}',
      markdownRectSize: '   - rect `{size}` @ ({x}, {y})',
      storageWriteFail: 'Could not write local storage; changes are kept for this session only.',
      snapshotChanged: 'Version manifest or file contents differ; stopped.',
      snapshotWrongRoot: 'Not this workbench folder; pick the open workbench directory.',
      snapshotInvalidId: 'Use unique v plus a number for version ids',
      snapshotCleanupFail: 'Could not safely remove the temporary check file',
      snapshotExtraFile: 'Extra files or subfolders found; stopped.',
      snapshotNeedLocal: 'Open the workbench locally in Edge or Chrome with directory access.',
      snapshotStateChanged: 'Version state changed; refresh and retry.',
      snapshotNoPerm: 'No read/write directory permission.',
      snapshotRetainedBroken: 'Could not verify retained version',
      snapshotRetainedBrokenTail: 'is intact; snapshot not deleted.',
      snapshotPartial: 'Cleanup incomplete; removed',
      snapshotPartialTail: 'files; check the version folder.'
    }
  };

  // The registry holds normalized packs: { code, label, dir, fallback, messages }.
  const LOCALE_REGISTRY = new Map();
  const LOCALE_ALIASES = new Map(); // lower-cased tag -> canonical registered code
  let LOCALE = DEFAULT_FALLBACK_LOCALE;
  let localePreference = 'auto';
  let localeHooks = { apply: null, rerender: null };
  let localeBooted = false;

  function normalizeLocaleLabel(code, label) {
    if (typeof label === 'string' && label.trim()) return label.trim().slice(0, 64);
    if (code === 'zh-CN') return '简体中文';
    if (code === 'en') return 'English';
    return code;
  }
  function sanitizeMessages(raw) {
    const out = Object.create(null);
    if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return out;
    for (const [key, value] of Object.entries(raw)) {
      if (!isSafeKey(key)) continue;
      if (typeof value !== 'string') continue;
      if (value.length > 4000) continue;
      out[key] = value;
    }
    return out;
  }
  function rebuildLocaleAliases() {
    LOCALE_ALIASES.clear();
    for (const code of LOCALE_REGISTRY.keys()) LOCALE_ALIASES.set(code.toLowerCase(), code);
  }
  function registerLocalePack(rawCode, rawPack) {
    const tag = typeof rawCode === 'string' ? canonicalLocaleTag(rawCode) : '';
    if (!tag) return null;
    if (!rawPack || typeof rawPack !== 'object' || Array.isArray(rawPack)) return null;
    // Pack shape: { label, dir?, fallback?, messages } — or a flat { key: text } map.
    // A pack that only carries metadata (label / dir / fallback) merges into an
    // existing pack without wiping its messages.
    const hasDescriptor = hasOwn(rawPack, 'messages') || hasOwn(rawPack, 'label') || hasOwn(rawPack, 'dir') || hasOwn(rawPack, 'fallback');
    const explicitMessages = hasOwn(rawPack, 'messages') ? sanitizeMessages(rawPack.messages) : null;
    const existing = LOCALE_REGISTRY.get(tag) || null;
    const merged = Object.create(null);
    if (existing) for (const k of Object.keys(existing.messages)) merged[k] = existing.messages[k];
    if (hasDescriptor) {
      if (explicitMessages) Object.assign(merged, explicitMessages);
    } else {
      Object.assign(merged, sanitizeMessages(rawPack));
    }
    const fallbackRaw = typeof rawPack.fallback === 'string' ? canonicalLocaleTag(rawPack.fallback) : '';
    const fallback = fallbackRaw || (existing && existing.fallback) || DEFAULT_FALLBACK_LOCALE;
    const dirRaw = typeof rawPack.dir === 'string' ? rawPack.dir.toLowerCase() : '';
    const dir = dirRaw === 'rtl' || dirRaw === 'ltr' ? dirRaw : ((existing && existing.dir) || 'ltr');
    const label = normalizeLocaleLabel(tag, typeof rawPack.label === 'string' && rawPack.label.trim() ? rawPack.label : (existing && existing.label));
    const pack = { code: tag, label, dir, fallback, messages: merged };
    LOCALE_REGISTRY.set(tag, pack);
    rebuildLocaleAliases();
    return pack;
  }

  function readNavigatorLanguages() {
    try {
      if (Array.isArray(navigator.languages) && navigator.languages.length) return navigator.languages.slice();
      return navigator.language ? [navigator.language] : [];
    } catch { return []; }
  }
  // Exact (case-insensitive) -> primary subtag / closest sibling -> '' if none.
  function matchLocaleTag(raw, known) {
    const tag = canonicalLocaleTag(raw);
    if (!tag) return '';
    const lower = tag.toLowerCase();
    for (const p of known) if (p.code.toLowerCase() === lower) return p.code;
    const base = localeBase(tag);
    const siblings = known.filter(p => localeBase(p.code) === base);
    if (!siblings.length) return '';
    const parts = tag.split('-').slice(1);
    const script = parts.find(part => part.length === 4);
    if (script) {
      const sameScript = siblings.find(p => p.code.toLowerCase().endsWith('-' + script.toLowerCase()));
      if (sameScript) return sameScript.code;
    }
    const region = parts.find(part => part.length === 2);
    if (region) {
      const sameRegion = siblings.find(p => p.code.toLowerCase().endsWith('-' + region.toLowerCase()));
      if (sameRegion) return sameRegion.code;
    }
    if (base === 'zh') {
      const hans = siblings.find(p => p.code === 'zh-CN' || /-Hans$/i.test(p.code));
      if (hans) return hans.code;
    }
    return siblings[0].code;
  }
  function resolveLocaleTag(requested, list) {
    const known = list || listLocales();
    const raw = requested == null ? '' : String(requested).trim();
    if (raw && raw.toLowerCase() !== 'auto') return matchLocaleTag(raw, known) || DEFAULT_FALLBACK_LOCALE;
    for (const lang of readNavigatorLanguages()) {
      const hit = matchLocaleTag(lang, known);
      if (hit) return hit;
    }
    return DEFAULT_FALLBACK_LOCALE;
  }

  function t(key, vars) {
    const active = LOCALE_REGISTRY.get(LOCALE);
    const chain = [];
    const push = (code) => {
      if (code && !chain.includes(code) && LOCALE_REGISTRY.has(code)) chain.push(code);
    };
    push(LOCALE);
    if (active) push(active.fallback);
    push(DEFAULT_FALLBACK_LOCALE);
    push('zh-CN');
    let text = key;
    for (const code of chain) {
      const pack = LOCALE_REGISTRY.get(code);
      if (pack && typeof pack.messages[key] === 'string') { text = pack.messages[key]; break; }
    }
    if (vars) for (const [k, v] of Object.entries(vars)) text = text.replaceAll('{' + k + '}', String(v));
    return text;
  }
  function primarySubtag(code) {
    return localeBase(code || LOCALE);
  }
  function pickText(zh, en) {
    if (LOCALE.length >= 2 && LOCALE.slice(0, 2).toLowerCase() === 'zh') return zh || en || '';
    return en || zh || '';
  }
  // Localize an object such as a viewport: item.labels[LOCALE] -> item.labels[primary]
  // -> (zh* ? item.label : item.labelEn || item.label). Custom packs can set
  // labels: { "ja": "..." } on viewport / catalog items.
  function pickLabel(item) {
    if (item == null) return '';
    if (typeof item === 'string') return item;
    const labels = item.labels && typeof item.labels === 'object' ? item.labels : null;
    if (labels) {
      const exact = labels[LOCALE];
      if (typeof exact === 'string' && exact) return exact;
      const primary = primarySubtag();
      for (const [k, v] of Object.entries(labels)) {
        if (localeBase(k) === primary && typeof v === 'string' && v) return v;
      }
    }
    if (LOCALE === 'zh-CN') return item.label || item.labelEn || '';
    return item.labelEn || item.label || '';
  }

  function getLocalePreference() { return localePreference; }
  function getActiveLocale() { return LOCALE; }
  function listLocales() {
    return Array.from(LOCALE_REGISTRY.values()).map(p => ({ code: p.code, label: p.label, dir: p.dir }));
  }
  function resolveLocale(requested) {
    return resolveLocaleTag(requested == null ? 'auto' : requested, listLocales());
  }
  function activePackLabel(code) {
    const pack = LOCALE_REGISTRY.get(code) || LOCALE_REGISTRY.get(DEFAULT_FALLBACK_LOCALE);
    return pack ? pack.label : code;
  }
  function applyLocaleAttributes() {
    const pack = LOCALE_REGISTRY.get(LOCALE);
    const root = document.documentElement;
    root.lang = pack ? pack.code : LOCALE;
    root.dir = pack ? pack.dir : 'ltr';
    const title = (CONFIG.titleLabels && typeof CONFIG.titleLabels === 'object' ? pickLabel({ labels: CONFIG.titleLabels, label: CONFIG.title ? String(CONFIG.title) : '', labelEn: CONFIG.titleEn ? String(CONFIG.titleEn) : '' }) : (CONFIG.title ? String(CONFIG.title) : PROJECT_ID)) || PROJECT_ID;
    const subtitle = (CONFIG.subtitleLabels && typeof CONFIG.subtitleLabels === 'object' ? pickLabel({ labels: CONFIG.subtitleLabels, label: CONFIG.subtitle ? String(CONFIG.subtitle) : '', labelEn: CONFIG.subtitleEn ? String(CONFIG.subtitleEn) : '' }) : (CONFIG.subtitle ? String(CONFIG.subtitle) : PROJECT_ID)) || PROJECT_ID;
    const brand = $('#brand .brand-title');
    const sub = $('#brand .brand-sub');
    if (brand) brand.textContent = title;
    if (sub) sub.textContent = subtitle;
    const brandMark = $('#brand');
    if (brandMark) brandMark.title = subtitle && subtitle !== title ? `${title} — ${subtitle}` : title;
    document.title = title + ' · Protobench';
    for (const node of $$('[data-i18n]')) {
      const key = node.dataset.i18n;
      if (key) node.textContent = t(key);
    }
    for (const node of $$('[data-i18n-title]')) {
      const key = node.dataset.i18nTitle;
      if (key) node.title = t(key);
    }
    const attrMap = [
      ['[data-i18n-placeholder]', 'placeholder', 'i18nPlaceholder'],
      ['[data-i18n-aria-label]', 'aria-label', 'i18nAriaLabel']
    ];
    for (const [sel, attr, camel] of attrMap) {
      for (const node of $$(sel)) {
        const key = node.dataset[camel];
        if (key) node.setAttribute(attr, t(key));
      }
    }
    if (editorAddAnotherBtn && !editorAddAnotherBtn.hidden) editorAddAnotherBtn.title = t('addAnotherTitle');
    const lang = LOCALE_REGISTRY.get(LOCALE);
    if (lang && lang.dir === 'rtl') root.setAttribute('data-dir', 'rtl');
    else root.removeAttribute('data-dir');
  }
  function refreshLocaleUI() {
    applyLocaleAttributes();
    if (typeof localeHooks.apply === 'function') localeHooks.apply();
    if (typeof localeHooks.rerender === 'function') localeHooks.rerender();
  }
  function setLocaleInternal(rawRequest, notifyUser) {
    const raw = typeof rawRequest === 'string' ? rawRequest.trim() : '';
    let prefer = 'auto';
    if (raw && raw.toLowerCase() !== 'auto') {
      const tag = canonicalLocaleTag(raw);
      const exact = tag ? LOCALE_ALIASES.get(tag.toLowerCase()) : undefined;
      prefer = exact || tag || 'auto';
    }
    localePreference = prefer;
    LOCALE = resolveLocaleTag(prefer, listLocales());
    if (localeBooted) refreshLocaleUI();
    if (notifyUser) {
      const label = activePackLabel(LOCALE);
      if (localePreference === 'auto') notify(t('toastLanguageAuto', { name: label }));
      else notify(t('toastLanguage', { name: label }));
    }
    return LOCALE;
  }

  // Built-ins first, then declarative pre-registration from config + window.
  registerLocalePack('zh-CN', { label: '简体中文', dir: 'ltr', fallback: 'en', messages: BUILTIN_LOCALES['zh-CN'] });
  registerLocalePack(DEFAULT_FALLBACK_LOCALE, { label: 'English', dir: 'ltr', fallback: 'en', messages: BUILTIN_LOCALES.en });
  (function preRegisterExternalLocales() {
    const sources = [];
    if (CONFIG.locales && typeof CONFIG.locales === 'object' && !Array.isArray(CONFIG.locales)) sources.push(CONFIG.locales);
    try {
      if (window.ProtobenchLocales && typeof window.ProtobenchLocales === 'object') sources.push(window.ProtobenchLocales);
    } catch { /* ignore */ }
    for (const source of sources) {
      for (const [code, pack] of Object.entries(source)) registerLocalePack(code, pack);
    }
  })();

  const i18nApi = { get defaultFallback() { return DEFAULT_FALLBACK_LOCALE; } };
  i18nApi.register = function register(code, pack) {
    if (typeof code !== 'string' || String(code).toLowerCase() === 'auto') return null;
    const registered = registerLocalePack(code, pack);
    if (!registered) return null;
    if (localeBooted) {
      LOCALE = resolveLocaleTag(localePreference, listLocales());
      refreshLocaleUI();
    }
    return { code: registered.code, label: registered.label, dir: registered.dir, fallback: registered.fallback };
  };
  i18nApi.list = listLocales;
  i18nApi.resolve = requested => resolveLocaleTag(requested == null ? 'auto' : requested, listLocales());
  i18nApi.getPreference = getLocalePreference;
  i18nApi.getLocale = getActiveLocale;
  i18nApi.setLocale = function setLocale(codeOrAuto) {
    const next = setLocaleInternal(codeOrAuto, localeBooted);
    if (localeBooted) {
      try { prefsState.locale = localePreference; prefsLoaded.locale = localePreference; savePrefs(); } catch { /* prefs not ready */ }
    }
    return next;
  };
  i18nApi.t = t;
  try { window.ProtobenchI18n = i18nApi; } catch { /* ignore */ }


  /* ------------------------------------------------------------------ *
   * 2. Preferences (localStorage, per project)
   * ------------------------------------------------------------------ */
  const DEFAULT_VIEWPORTS = [
    { id: 'fit', label: '自适应', labelEn: 'Fill', width: null, height: null },
    { id: 'desktop-1280', label: '桌面 1280×800', labelEn: 'Desktop 1280×800', width: 1280, height: 800 },
    { id: 'desktop-1440', label: '宽屏 1440×900', labelEn: 'Wide 1440×900', width: 1440, height: 900 },
    { id: 'desktop-1920', label: '全高清 1920×1080', labelEn: 'Full HD 1920×1080', width: 1920, height: 1080 },
    { id: 'tablet-landscape', label: '平板横屏 1024×768', labelEn: 'Tablet Landscape 1024×768', width: 1024, height: 768 },
    { id: 'tablet-portrait', label: '平板竖屏 768×1024', labelEn: 'Tablet Portrait 768×1024', width: 768, height: 1024 },
    { id: 'mobile-390', label: '移动端 390×844', labelEn: 'Mobile 390×844', width: 390, height: 844 }
  ];
  const FIT_VIEWPORT = { id: 'fit', label: '自适应', labelEn: 'Fill', width: null, height: null };
  const VIEWPORTS = (() => {
    const list = (Array.isArray(CONFIG.viewports) && CONFIG.viewports.length ? CONFIG.viewports : DEFAULT_VIEWPORTS).map(v => ({
      id: String(v.id), label: String(v.label || v.id), labelEn: v.labelEn ? String(v.labelEn) : null,
      labels: v.labels && typeof v.labels === 'object' ? v.labels : null,
      width: Number.isFinite(v.width) ? v.width : null, height: Number.isFinite(v.height) ? v.height : null
    }));
    // Always ensure a Fill (fit) preset exists even when CONFIG.viewports is custom.
    if (!list.some(v => v.id === 'fit' || v.width == null || v.height == null)) list.unshift({ ...FIT_VIEWPORT });
    return list;
  })();
  const ZOOMS = [
    { id: 'fit', label: 'fit' }, { id: '0.5', label: '50%' }, { id: '0.75', label: '75%' },
    { id: '0.9', label: '90%' }, { id: '1', label: '100%' }, { id: '1.25', label: '125%' }
  ];

  const hot = CONFIG.hotkeys && typeof CONFIG.hotkeys === 'object' ? CONFIG.hotkeys : {};
  // Canonical hotkeys schema. The legacy `annotateModifier` / `palette` keys are
  // still honoured as a fallback for older configs.
  const DEFAULT_SHORTCUT = parseShortcut(String(hot.paletteShortcut || hot.palette || 'Mod+Shift+K')) || { mod: true, ctrl: false, alt: false, shift: true, meta: false, key: 'k' };
  const DEFAULT_TRIGGER = (() => {
    const raw = hot.triggerModifier !== undefined ? hot.triggerModifier : hot.annotateModifier;
    if (typeof raw !== 'string') return 'Shift';
    const norm = raw.trim().toLowerCase();
    if (norm === 'shift') return 'Shift';
    if (norm === 'alt' || norm === 'option') return 'Alt';
    if (norm === 'control' || norm === 'ctrl') return 'Control';
    if (norm === 'none') return 'none';
    return 'Shift';
  })();

  function parseShortcut(text) {
    if (typeof text !== 'string' || !text.trim()) return null;
    const parts = text.split('+').map(p => p.trim()).filter(Boolean);
    const spec = { mod: false, ctrl: false, alt: false, shift: false, meta: false, key: '' };
    for (const raw of parts) {
      const p = raw.toLowerCase();
      if (p === 'mod') spec.mod = true;
      else if (p === 'ctrl' || p === 'control') spec.ctrl = true;
      else if (p === 'alt' || p === 'option') spec.alt = true;
      else if (p === 'shift') spec.shift = true;
      else if (p === 'meta' || p === 'cmd' || p === 'command') spec.meta = true;
      else if (!spec.key) spec.key = raw.length === 1 ? raw.toLowerCase() : raw.toLowerCase();
    }
    if (!spec.key) return null;
    if (!spec.mod && !spec.ctrl && !spec.alt && !spec.meta) return null;
    return spec;
  }
  function formatShortcut(spec) {
    if (!spec) return '';
    const out = [];
    if (spec.mod) out.push(MOD);
    if (spec.ctrl) out.push('Ctrl');
    if (spec.alt) out.push('Alt');
    if (spec.shift) out.push('Shift');
    if (spec.meta) out.push('Meta');
    out.push(/^\w$/.test(spec.key) ? spec.key.toUpperCase() : spec.key);
    return out.join('+');
  }
  function shortcutMatches(event, spec) {
    if (!spec || !spec.key) return false;
    const want = String(spec.key).toLowerCase();
    const key = String(event.key || '').toLowerCase();
    let keyOk = key === want;
    if (!keyOk) {
      // Non-Latin layouts: fall back to the physical key (event.code).
      const code = String(event.code || '');
      if (/^Key[A-Z]$/.test(code)) keyOk = want === code.slice(3).toLowerCase();
      else if (/^Digit[0-9]$/.test(code)) keyOk = want === code.slice(5);
      else if (/^Numpad[0-9]$/.test(code)) keyOk = want === code.slice(6);
    }
    if (!keyOk) return false;
    const isMac = /Mac|iPhone|iPad|iPod/i.test(navigator.platform || '');
    // 'mod' means Ctrl on Windows/Linux and Cmd on macOS; any extra modifier
    // that the spec does not list disqualifies the chord.
    const wantCtrl = !!spec.ctrl || (!!spec.mod && !isMac);
    const wantMeta = !!spec.meta || (!!spec.mod && isMac);
    if (wantCtrl !== !!event.ctrlKey) return false;
    if (wantMeta !== !!event.metaKey) return false;
    if (!!spec.alt !== !!event.altKey) return false;
    if (!!spec.shift !== !!event.shiftKey) return false;
    return true;
  }

  const prefsState = { zoom: null, viewport: null, trigger: null, annotateMode: false, paletteEnabled: null, shortcut: null, locale: null, split: false, compareLayout: 'horizontal', sync: true, notesOpen: true, showMarkers: true, onlyCurrent: true, onlyVisible: false, controlsDock: 'top' };
  let prefsLoaded = {};
  function readPrefs() {
    try {
      const raw = JSON.parse(localStorage.getItem(PREFS_KEY) || '{}');
      if (raw && typeof raw === 'object') prefsLoaded = raw;
    } catch { prefsLoaded = {}; }
  }
  function savePrefs() {
    try { localStorage.setItem(PREFS_KEY, JSON.stringify(prefsLoaded)); } catch { /* private mode */ }
  }
  readPrefs();
  prefsState.trigger = ['Shift', 'Alt', 'Control', 'none'].includes(prefsLoaded.trigger) ? prefsLoaded.trigger : DEFAULT_TRIGGER;
  prefsState.annotateMode = !!prefsLoaded.annotateMode;
  prefsState.paletteEnabled = typeof prefsLoaded.paletteEnabled === 'boolean' ? prefsLoaded.paletteEnabled : hot.paletteEnabled !== false;
  prefsState.shortcut = prefsLoaded.shortcut && typeof prefsLoaded.shortcut === 'object' && prefsLoaded.shortcut.key ? prefsLoaded.shortcut : DEFAULT_SHORTCUT;
  // Locale preference priority: prefs (auto | registered code | resolvable tag)
  // -> CONFIG.locale (default 'auto') -> 'auto'. An explicit pref is honoured as
  // long as it resolves (e.g. 'ja' kept even before a pack registers); 'auto'
  // resolves via navigator.languages, falling back to 'en'.
  function isUsableLocalePreference(value) {
    if (typeof value !== 'string' || !value.trim()) return false;
    const v = value.trim();
    if (v.toLowerCase() === 'auto') return true;
    const tag = canonicalLocaleTag(v);
    if (tag && LOCALE_ALIASES.has(tag.toLowerCase())) return true;
    // Any well-formed BCP-47 tag is a valid explicit preference (resolves to
    // its pack if registered later, otherwise via primary subtag / 'en').
    return !!tag;
  }
  LOCALE = setLocaleInternal(
    isUsableLocalePreference(prefsLoaded.locale) ? prefsLoaded.locale
      : isUsableLocalePreference(CONFIG.locale) ? CONFIG.locale
      : 'auto',
    false
  );
  prefsState.locale = localePreference;
  prefsState.zoom = ZOOMS.some(z => z.id === prefsLoaded.zoom) ? prefsLoaded.zoom : 'fit';
  prefsState.viewport = VIEWPORTS.some(v => v.id === prefsLoaded.viewport) ? prefsLoaded.viewport : (VIEWPORTS.some(v => v.id === CONFIG.defaultViewport) ? CONFIG.defaultViewport : VIEWPORTS[0].id);
  prefsState.split = !!prefsLoaded.split && VERSIONS.length > 1;
  // AB compare layout: 'horizontal' (side by side, default) or 'vertical' (top & bottom).
  prefsState.compareLayout = prefsLoaded.compareLayout === 'vertical' ? 'vertical' : 'horizontal';
  prefsState.sync = prefsLoaded.sync !== false;
  // The notes panel is always visible (v1.2.0); legacy prefs may still say notesOpen:false.
  prefsState.notesOpen = true;
  prefsState.showMarkers = prefsLoaded.showMarkers !== false;
  // Carry-forward version-relevance filter is ON by default until explicitly
  // unchecked; "visible on page only" is OFF until explicitly checked.
  prefsState.onlyCurrent = prefsLoaded.onlyCurrent !== false;
  prefsState.onlyVisible = prefsLoaded.onlyVisible === true;
  // Demo Simulator dock: persisted 'top' | 'left', default 'top' (CONFIG.controlsDock
  // may override to 'left'). The docked simulator bar is always visible while the
  // active Demo declares >= 1 control (no toggle). Legacy persisted values such as
  // 'bottom' normalize cleanly to 'top'.
  prefsState.controlsDock = prefsLoaded.controlsDock === 'left' ? 'left'
    : (prefsLoaded.controlsDock === 'top' ? 'top'
      : (CONFIG.controlsDock === 'left' ? 'left' : 'top'));

  /* ---- Capture target prefs ---- */
  const CAPTURE_TARGETS = ['project', 'download', 'custom'];
  const simState = {
    captureTarget: CAPTURE_TARGETS.includes(prefsLoaded.captureTarget) ? prefsLoaded.captureTarget : 'project'
  };
  let customCaptureDirHandle = null;
  // Last simulator descriptors reported by each pane's bridge (sanitized there).
  const PANE_CONTROLS = { left: [], right: [] };
  const CONTROL_PAGE_MAP = { inbox: 'inbox', board: 'board', settings: 'settings' };

  /* ------------------------------------------------------------------ *
   * 3. State sanitizer (generic, no hardcoded project fields)
   * ------------------------------------------------------------------ */
  const FORBIDDEN = new Set(['__proto__', 'constructor', 'prototype']);
  function sanitizeValue(value, depth) {
    if (value === null) return null;
    const type = typeof value;
    if (type === 'boolean') return value;
    if (type === 'number') return Number.isFinite(value) ? value : undefined;
    if (type === 'string') return value.length > 240 ? value.slice(0, 240) : value;
    if (type !== 'object' || depth >= 5) return undefined;
    if (Array.isArray(value)) {
      if (value.length > 64) return undefined;
      const out = [];
      for (const item of value) {
        const cleaned = sanitizeValue(item, depth + 1);
        if (cleaned !== undefined) out.push(cleaned);
      }
      return out;
    }
    const keys = Object.keys(value);
    if (keys.length > 64) return undefined;
    const out = {};
    let count = 0;
    for (const key of keys) {
      if (count >= 64) break;
      if (FORBIDDEN.has(key)) continue;
      const cleaned = sanitizeValue(value[key], depth + 1);
      if (cleaned !== undefined) { out[key] = cleaned; count++; }
    }
    return out;
  }
  function sanitizeState(raw) {
    if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return null;
    const state = {};
    if (typeof raw.page === 'string' && raw.page.length <= 240) state.page = raw.page;
    if (typeof raw.section === 'string' && raw.section.length <= 240) state.section = raw.section;
    for (const key of Object.keys(raw)) {
      if (key === 'page' || key === 'section') continue;
      if (FORBIDDEN.has(key)) continue;
      const cleaned = sanitizeValue(raw[key], 1);
      if (cleaned !== undefined) state[key] = cleaned;
    }
    let text = '';
    try { text = JSON.stringify(state); } catch { return null; }
    while (text.length > 8192) {
      const keys = Object.keys(state);
      if (!keys.length) return null;
      let dropped = false;
      for (let i = keys.length - 1; i >= 0 && text.length > 8192; i--) {
        const k = keys[i];
        if (k === 'page' || k === 'section') continue;
        delete state[k];
        dropped = true;
        try { text = JSON.stringify(state); } catch { return null; }
      }
      if (!dropped) break;
    }
    return state;
  }

  /* ------------------------------------------------------------------ *
   * 4. Feedback schema v2 + legacy normalization + merge
   * ------------------------------------------------------------------ */
  const NOTE_MAX = 1500;
  const RES_MAX = 600;
  const STATUS_SET = new Set(['open', 'resolved', 'deferred']);
  const nowIso = () => new Date().toISOString();
  function parseIso(value) {
    const n = Date.parse(value);
    return Number.isFinite(n) ? n : 0;
  }
  const toInt = (n, fallback = 0) => (Number.isFinite(n) ? Math.round(n) : fallback);

  // Parse a "page/section" (or "page") route string into a state object.
  function parseResolvedRoute(raw) {
    if (typeof raw !== 'string' || !raw.trim()) return null;
    const parts = raw.trim().split('/');
    const page = (parts.shift() || '').trim();
    const section = parts.join('/').trim();
    if (!page) return null;
    const state = sanitizeState({ page, section });
    return state && state.page ? state : null;
  }

  // Optional `resolvedState` / `resolvedRoute` record where the element moved
  // when resolved (e.g. relocated to another page in the resolving version).
  // `resolvedState` may carry ANY valid custom interactive state keys
  // (drawerOpen, selectedId, filter, loggedIn, ...) besides page/section;
  // sanitizeState keeps them all within its depth/size bounds.
  function normalizeResolution(raw) {
    if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return null;
    const summary = typeof raw.summary === 'string' ? raw.summary.slice(0, RES_MAX) : '';
    const resolvedInVersion = typeof raw.resolvedInVersion === 'string' && raw.resolvedInVersion ? raw.resolvedInVersion.slice(0, 80) : null;
    const resolvedAt = typeof raw.resolvedAt === 'string' && raw.resolvedAt ? raw.resolvedAt : nowIso();
    const by = raw.by === 'agent' ? 'agent' : 'user';
    const out = { summary, resolvedInVersion, resolvedAt, by };
    if (raw.resolvedState && typeof raw.resolvedState === 'object' && !Array.isArray(raw.resolvedState)) {
      const st = sanitizeState(raw.resolvedState);
      if (st && Object.keys(st).length) out.resolvedState = st;
    }
    if (!out.resolvedState && typeof raw.resolvedRoute === 'string' && raw.resolvedRoute.trim()) {
      const st = parseResolvedRoute(raw.resolvedRoute);
      if (st) out.resolvedState = st;
    }
    return out;
  }

  function normalizeAnchor(raw) {
    if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return null;
    const anchor = {};
    const strings = ['noteId', 'noteLabel', 'tag', 'role', 'textSnippet'];
    for (const key of strings) {
      if (typeof raw[key] === 'string' && raw[key].trim()) anchor[key] = raw[key].trim().slice(0, 120);
    }
    if (Array.isArray(raw.path) && raw.path.length <= 64 && raw.path.every(n => Number.isInteger(n) && n >= 0 && n < 1000000)) anchor.path = raw.path.slice();
    if (Number.isFinite(raw.x)) anchor.x = Math.min(1, Math.max(0, raw.x));
    if (Number.isFinite(raw.y)) anchor.y = Math.min(1, Math.max(0, raw.y));
    if (Array.isArray(raw.scroll)) anchor.scroll = raw.scroll.slice(0, 16).filter(row => Array.isArray(row) && row.length === 3 && row.every(n => Number.isInteger(n) && n >= 0 && n < 1000000));
    if (raw.rect && typeof raw.rect === 'object') {
      anchor.rect = { x: toInt(raw.rect.x), y: toInt(raw.rect.y), width: toInt(raw.rect.width), height: toInt(raw.rect.height) };
    }
    if (raw.styles && typeof raw.styles === 'object' && !Array.isArray(raw.styles)) {
      const cleaned = sanitizeValue(raw.styles, 0);
      if (cleaned) anchor.styles = cleaned;
    }
    if (raw.stateAnchors && typeof raw.stateAnchors === 'object' && !Array.isArray(raw.stateAnchors)) {
      const cleaned = sanitizeValue(raw.stateAnchors, 0);
      if (cleaned) anchor.stateAnchors = cleaned;
    }
    if (raw.viewport && typeof raw.viewport === 'object') {
      anchor.viewport = { width: toInt(raw.viewport.width), height: toInt(raw.viewport.height), dpr: Number.isFinite(raw.viewport.dpr) ? raw.viewport.dpr : 1 };
    }
    return anchor;
  }

  function normalizeViewport(raw) {
    if (!raw || typeof raw !== 'object') return null;
    const preset = typeof raw.preset === 'string' ? raw.preset.slice(0, 80) : 'fit';
    const width = Number.isFinite(raw.width) ? raw.width : null;
    const height = Number.isFinite(raw.height) ? raw.height : null;
    return { preset, width, height };
  }

  const AUTHORS = ['user', 'agent'];
  const MAX_MESSAGES = 200;
  const MESSAGE_ID_RE = /^[A-Za-z0-9_.:-]{1,200}$/;
  const authorOf = value => (AUTHORS.includes(value) ? value : 'user');
  // One chat-style round message (mirrors serve.py / protobench.py normalize_message).
  function normalizeMessage(raw, ordinal, fallbackCreated) {
    if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return null;
    const text = typeof raw.text === 'string' ? raw.text.trim().slice(0, NOTE_MAX) : '';
    if (!text) return null;
    let id = typeof raw.id === 'string' && MESSAGE_ID_RE.test(raw.id) ? raw.id : `msg-${ordinal}`;
    const version = typeof raw.version === 'string' && raw.version.trim() ? raw.version.trim().slice(0, 80) : null;
    const created = typeof raw.createdAt === 'string' && raw.createdAt ? raw.createdAt.slice(0, 80) : fallbackCreated;
    const updated = typeof raw.updatedAt === 'string' && raw.updatedAt ? raw.updatedAt.slice(0, 80) : created;
    const msg = { id, author: authorOf(raw.author), version, text, createdAt: created, updatedAt: updated };
    if (STATUS_SET.has(raw.statusChange)) msg.statusChange = raw.statusChange;
    return msg;
  }
  function normalizeMessages(raw, fallbackCreated) {
    if (!Array.isArray(raw)) return [];
    const base = (typeof fallbackCreated === 'string' && fallbackCreated) ? fallbackCreated.slice(0, 80) : nowIso();
    const out = [];
    const seen = new Set();
    for (let i = 0; i < raw.length && out.length < MAX_MESSAGES; i++) {
      const msg = normalizeMessage(raw[i], i + 1, base);
      if (!msg) continue;
      if (seen.has(msg.id)) {
        let candidate = `${msg.id}-${i + 1}`.slice(0, 200);
        while (seen.has(candidate)) candidate += 'x';
        msg.id = candidate;
      }
      seen.add(msg.id);
      out.push(msg);
    }
    return out;
  }
  // Chat-style round history for a note. Notes without `messages` are auto-migrated:
  // msg-1 from the original text, msg-2 from a non-empty resolution.summary.
  function migrateMessages(note, rawAuthor, rawStatusChange) {
    const created = note.createdAt || nowIso();
    const msgs = [{
      id: 'msg-1',
      author: rawAuthor || 'user',
      version: note.version || null,
      text: note.text,
      createdAt: created,
      updatedAt: created
    }];
    const res = note.resolution;
    const resSummary = res && typeof res.summary === 'string' ? res.summary.trim() : '';
    if (res && resSummary) {
      const resAt = typeof res.resolvedAt === 'string' && res.resolvedAt ? res.resolvedAt.slice(0, 80) : (note.updatedAt || created);
      const resVer = typeof res.resolvedInVersion === 'string' && res.resolvedInVersion ? res.resolvedInVersion.slice(0, 80) : (note.version || null);
      const second = {
        id: 'msg-2',
        author: authorOf(res.by),
        version: resVer,
        text: resSummary.slice(0, NOTE_MAX),
        createdAt: resAt,
        updatedAt: resAt
      };
      if (note.status === 'resolved' || note.status === 'deferred') second.statusChange = note.status;
      else if (STATUS_SET.has(rawStatusChange)) second.statusChange = rawStatusChange;
      msgs.push(second);
    }
    return msgs;
  }
  // Optional single-message form: { author: 'agent', message: '...' } on add.
  function messageTextFrom(raw, fallback) {
    if (typeof raw.message === 'string' && raw.message.trim()) return raw.message.trim().slice(0, NOTE_MAX);
    if (fallback === undefined) return '';
    return fallback;
  }

  function normalizeNote(raw, ordinal) {
    if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return null;
    // Legacy field migration (mirrors protobench.py's _normalize_note):
    // comment -> text, target -> anchor.*, visual -> anchor.*, page/section -> state.
    const legacyAnchor = {};
    if (raw.target && typeof raw.target === 'object' && !Array.isArray(raw.target)) {
      const t = raw.target;
      legacyAnchor.noteId = t.pbId ?? t.noteId;
      legacyAnchor.noteLabel = t.label ?? t.noteLabel;
      legacyAnchor.tag = t.tag;
      legacyAnchor.role = t.role;
      legacyAnchor.textSnippet = t.text ?? t.textSnippet;
      if (t.selector) legacyAnchor.selector = t.selector;
    }
    if (raw.visual && typeof raw.visual === 'object' && !Array.isArray(raw.visual)) {
      for (const key of ['rect', 'styles', 'stateAnchors', 'viewport', 'scroll']) {
        if (key in raw.visual && !(key in legacyAnchor)) legacyAnchor[key] = raw.visual[key];
      }
    }
    const rawAnchor = raw.anchor && typeof raw.anchor === 'object' && !Array.isArray(raw.anchor) ? raw.anchor : {};
    const mergedAnchor = { ...legacyAnchor, ...rawAnchor };
    const rawText = typeof raw.text === 'string' ? raw.text : (typeof raw.comment === 'string' ? raw.comment : '');
    const explicitMessages = normalizeMessages(raw.messages, typeof raw.createdAt === 'string' ? raw.createdAt : '');
    if (!rawText.trim() && !explicitMessages.length) return null;
    const text = (rawText.trim() ? rawText : explicitMessages[0].text).slice(0, NOTE_MAX);
    let id = typeof raw.id === 'string' && raw.id ? raw.id.slice(0, 180) : '';
    if (!/^[A-Za-z0-9_.:-]{3,180}$/.test(id)) id = 'note-' + Date.now().toString(36) + '-' + ordinal.toString(36);
    const created = typeof raw.createdAt === 'string' && raw.createdAt ? raw.createdAt : (typeof raw.createdAt === 'number' && Number.isFinite(raw.createdAt) ? new Date(raw.createdAt).toISOString() : nowIso());
    const updated = typeof raw.updatedAt === 'string' && raw.updatedAt ? raw.updatedAt : created;
    const status = STATUS_SET.has(raw.status) ? raw.status : 'open';
    let rawState = raw.state && typeof raw.state === 'object' && !Array.isArray(raw.state) ? raw.state : null;
    if ((!rawState || !Object.keys(rawState).length) && ((raw.page ?? null) !== null || (raw.section ?? null) !== null)) {
      rawState = { page: raw.page == null ? '' : String(raw.page), section: raw.section == null ? '' : String(raw.section) };
    }
    const state = sanitizeState(rawState) || { page: '', section: '' };
    let anchor = normalizeAnchor(mergedAnchor) || {};
    const rawViewport = raw.viewport && typeof raw.viewport === 'object' && !Array.isArray(raw.viewport) ? raw.viewport : null;
    const viewport = rawViewport || (raw.anchor && raw.anchor.viewport && typeof raw.anchor.viewport === 'object' ? raw.anchor.viewport : null);
    const note = {
      id, status, createdAt: created, updatedAt: updated,
      version: typeof raw.version === 'string' ? raw.version.slice(0, 80) : '',
      scenario: typeof raw.scenario === 'string' ? raw.scenario.slice(0, 80) : '',
      viewport: normalizeViewport(viewport) || { preset: 'fit', width: null, height: null },
      scene: typeof raw.scene === 'string' ? raw.scene.slice(0, 400) : '',
      state, anchor, text,
      resolution: normalizeResolution(raw.resolution)
    };
    // Chat-style multi-round history (v1.2.0). Legacy notes (no `messages`) are
    // auto-migrated so every note always carries at least one round.
    const messages = explicitMessages.length
      ? explicitMessages
      : migrateMessages(note, AUTHORS.includes(raw.author) ? raw.author : null, STATUS_SET.has(raw.statusChange) ? raw.statusChange : null);
    note.author = AUTHORS.includes(raw.author) ? raw.author : (messages[0]?.author || 'user');
    note.messages = messages;
    // Keep legacy fields in lock-step for older readers / tooltips.
    note.text = messages.length ? messages[0].text : note.text;
    // A resolved/deferred note always carries a resolution object (derived from
    // its latest status-change round when the disk payload omitted it).
    if (!note.resolution && (note.status === 'resolved' || note.status === 'deferred')) {
      const round = [...messages].reverse().find(m => m.statusChange === note.status && m.author === 'agent')
        || [...messages].reverse().find(m => m.statusChange === note.status);
      if (round) {
        note.resolution = normalizeResolution({
          summary: round.text,
          resolvedInVersion: round.version || null,
          resolvedAt: round.updatedAt || round.createdAt,
          by: round.author
        });
      }
    }
    return note;
  }

  function normalizeNotes(list) {
    const out = [];
    const seen = new Set();
    let index = 0;
    for (const entry of Array.isArray(list) ? list : []) {
      index++;
      const note = normalizeNote(entry, index);
      if (!note) continue;
      if (seen.has(note.id)) note.id = note.id + '-' + index;
      seen.add(note.id);
      out.push(note);
    }
    return out;
  }

  function normalizeFeedback(raw, fallbackProject) {
    let data = raw;
    if (Array.isArray(data)) data = { notes: data };
    if (!data || typeof data !== 'object') data = {};
    const notes = normalizeNotes(data.notes);
    return {
      schemaVersion: 2,
      projectId: typeof data.projectId === 'string' && data.projectId ? data.projectId.slice(0, 120) : (fallbackProject || PROJECT_ID),
      updatedAt: typeof data.updatedAt === 'string' && data.updatedAt ? data.updatedAt : nowIso(),
      notes
    };
  }

  function mergeNotes(primary, secondary) {
    // Merge by note id, keeping the newer updatedAt. The primary list wins ties
    // (callers put the disk-authoritative list first), and ids only in the
    // secondary list are kept so freshly drafted local notes are never lost.
    const byId = new Map();
    const order = [];
    const kept = (note) => {
      if (!note || typeof note.id !== 'string') return;
      if (!byId.has(note.id)) { byId.set(note.id, note); order.push(note.id); return; }
      const existing = byId.get(note.id);
      const newer = parseIso(note.updatedAt) > parseIso(existing.updatedAt);
      if (newer) byId.set(note.id, note);
      else if (parseIso(note.updatedAt) === parseIso(existing.updatedAt) && note === existing) return;
      // Same note, identical timestamp, different rounds (e.g. a legacy file
      // without `messages` arrived next to a migrated local copy): keep the
      // richer history so a reply is never silently dropped.
      else if (parseIso(note.updatedAt) === parseIso(existing.updatedAt)
        && Array.isArray(note.messages) && Array.isArray(existing.messages)
        && note.messages.length > existing.messages.length) byId.set(note.id, note);
    };
    for (const note of primary) kept(note);
    for (const note of secondary) kept(note);
    return order.map(id => byId.get(id));
  }

  /* ------------------------------------------------------------------ *
   * 5. Local storage of notes
   * ------------------------------------------------------------------ */
  let feedback = { schemaVersion: 2, projectId: PROJECT_ID, updatedAt: nowIso(), notes: [] };
  let selectedNote = null;

  function readLocalFeedback() {
    try {
      const raw = localStorage.getItem(STORE_KEY);
      if (raw) return normalizeFeedback(JSON.parse(raw), PROJECT_ID);
      const legacy = localStorage.getItem(NS + 'notes.v1') || localStorage.getItem('protobench.notes.v1');
      if (legacy) return normalizeFeedback(JSON.parse(legacy), PROJECT_ID);
    } catch { /* ignore */ }
    return { schemaVersion: 2, projectId: PROJECT_ID, updatedAt: nowIso(), notes: [] };
  }
  function saveLocalFeedback() {
    // Record that a local mutation happened; server-mode disk is the source of
    // truth and pollOnce() / applyIncoming() must not overwrite until pushed.
    localMutationSeq++;
    pendingSave = true;
    try {
      feedback.updatedAt = nowIso();
      localStorage.setItem(STORE_KEY, JSON.stringify(feedback));
    } catch {
      const node = $('#storage');
      if (node) { node.className = 'drawer-storage warning'; node.textContent = t('storageWriteFail'); }
    }
  }
  feedback = readLocalFeedback();

  /* ------------------------------------------------------------------ *
   * 6. Version registry helpers (aliases, labels, scenarios)
   *    (`versions[].notices` in config is silently ignored; zero UI.)
   * ------------------------------------------------------------------ */
  const missing = new Set();
  const damaged = new Set();
  const hidden = new Set();
  function readHidden() {
    try {
      const saved = JSON.parse(localStorage.getItem(HIDDEN_KEY) || '[]');
      hidden.clear();
      if (Array.isArray(saved)) for (const value of saved) if (typeof value === 'string') hidden.add(value);
    } catch { /* ignore */ }
  }
  readHidden();
  const lookupVersion = id => VERSIONS.find(v => v.id === id);
  // Latest version (last configured entry): the ONLY version that accepts
  // annotations. Older snapshots are historical and strictly read-only.
  const latestVersion = () => (VERSIONS.length ? VERSIONS[VERSIONS.length - 1] : null);
  const latestVersionId = () => { const v = latestVersion(); return v ? v.id : null; };
  const isLatestVersion = id => !!id && id === latestVersionId();
  // Short label for toasts: latest version title when available.
  const latestVersionLabel = () => { const v = latestVersion(); return v ? versionTitle(v) : ''; };

  // Scenario label: optional labels map on either the global scenario entry or
  // the version scenario entry (string OR { label, labels: { "<locale>": "..." } }).
  function scenarioLabel(entry, locale) {
    if (typeof entry === 'string') return entry;
    if (!entry || typeof entry !== 'object') return '';
    const labels = entry.labels && typeof entry.labels === 'object' ? entry.labels : null;
    if (labels) {
      const hit = pickLabel({ labels, label: '', labelEn: '' });
      if (hit) return hit;
    }
    return typeof entry[locale] === 'string' ? entry[locale] : (entry.label || entry.labelEn || '');
  }
  function scenariosFor(v, locale) {
    const loc = locale || LOCALE;
    const source = (v && v.scenarios && typeof v.scenarios === 'object') ? v.scenarios
      : (v && v.scenarios === null) ? {} : GLOBAL_SCENARIOS;
    const out = {};
    for (const [id, entry] of Object.entries(source)) {
      const globalEntry = GLOBAL_SCENARIOS[id];
      let label = scenarioLabel(entry, loc);
      if (!label && globalEntry !== undefined) label = scenarioLabel(globalEntry, loc);
      out[id] = label || id;
    }
    return out;
  }
  const VERSION_DEFAULT_SCENARIO = 'normal';

  function routeKey(item) {
    return item.section ? item.page + '/' + item.section : item.page;
  }
  // Catalog / page label localization:
  //   item.labels[locale] | item.labels[primary] | version.labels[section]
  //   | version.labels[code] | item.label (and item.labelEn for non-zh locales)
  function localizedLabel(item, version) {
    const pageLabels = item && item.labels && typeof item.labels === 'object' ? item.labels : null;
    if (pageLabels) {
      const hit = pickLabel({ labels: pageLabels, label: '', labelEn: '' });
      if (hit) return hit;
    }
    const vLabels = version && version.labels && typeof version.labels === 'object' ? version.labels : null;
    if (vLabels && item) {
      const code = item.section ? routeKey(item) : item.page;
      for (const k of [LOCALE, primarySubtag(), code, item.page]) {
        if (typeof vLabels[k] === 'string' && vLabels[k]) return vLabels[k];
      }
    }
    if (item && LOCALE !== 'zh-CN' && typeof item.labelEn === 'string' && item.labelEn) return item.labelEn;
    return item ? item.label || '' : '';
  }
  function versionPages(v) {
    const aliases = v?.aliases && typeof v.aliases === 'object' ? v.aliases : {};
    return CATALOG
      // Only an explicit JSON null hides a page; truthy string aliases redirect it.
      .filter(item => !(item.section && Object.prototype.hasOwnProperty.call(aliases, item.section) && aliases[item.section] === null))
      .map(item => ({
        ...item,
        section: item.section && typeof aliases[item.section] === 'string' && aliases[item.section] ? aliases[item.section] : item.section,
        label: localizedLabel(item, v)
      }));
  }
  function findPage(pages, state, v) {
    if (!state) return null;
    const aliases = v?.aliases && typeof v.aliases === 'object' ? v.aliases : {};
    const section = state.section || '';
    const wantSection = Object.prototype.hasOwnProperty.call(aliases, section) ? aliases[section] : section;
    const exact = pages.find(item => item.page === state.page && (item.section === wantSection || (!item.section && !wantSection)));
    if (exact) return exact;
    return pages.find(item => item.page === state.page && !item.section) || null;
  }
  function matchRoute(state, v) {
    return findPage(versionPages(v), state, v);
  }
  const canonicalState = (state, v) => {
    const item = matchRoute(state, v);
    if (!item) return state;
    return { ...(state || {}), page: item.page, section: item.section || '' };
  };
  const sameRoute = (a, b) => !!a && !!b && a.page === b.page && (a.section || '') === (b.section || '');
  function isVersionAvailable(v) {
    return !!v && !hidden.has(v.id) && !missing.has(v.id);
  }
  function visibleVersions() {
    return VERSIONS.filter(isVersionAvailable);
  }
  function noteCountFor(id) {
    return feedback.notes.filter(n => n.version === id).length;
  }
  // State a resolved note points at on its resolving version: the note's own
  // captured state MERGED with the recorded resolvedState as override, so a
  // cross-page move (page/section in resolvedState) keeps the note's custom
  // interactive state (drawerOpen / selectedId / filter / loggedIn / ...)
  // unless resolvedState overrides it explicitly.
  function resolvedTargetStateFor(note) {
    const base = note?.state && typeof note.state === 'object' && !Array.isArray(note.state) ? note.state : null;
    const override = note?.resolution?.resolvedState;
    if (!override || typeof override !== 'object' || Array.isArray(override) || !Object.keys(override).length) {
      return base || null;
    }
    const merged = { ...(base || {}), ...override };
    // A recorded page change without its own section invalidates the note's
    // old section (it belongs to the old page and must not leak across pages).
    if (typeof override.page === 'string' && override.page && base && base.page !== override.page
        && !(typeof override.section === 'string' && override.section)) {
      delete merged.section;
    }
    return sanitizeState(merged) || base || null;
  }
  /* ---- chat-style note messages (v1.2.0) ---- */
  // Every note always exposes a non-empty `messages` array (msg-1 or richer).
  function noteMessages(note) {
    if (!note) return [];
    if (!Array.isArray(note.messages) || !note.messages.length) {
      // Notes created/mutated in memory before normalization (defensive).
      note.messages = migrateMessages(note, AUTHORS.includes(note.author) ? note.author : null, null);
    }
    return note.messages;
  }
  // Version a round was authored in (null version = first round).
  const messageVersion = (note, msg) => (msg && msg.version ? msg.version : (note && note.version ? note.version : null));
  function nextMessageId(note) {
    const used = new Set(noteMessages(note).map(m => m.id));
    let n = note.messages.length + 1;
    let id = `msg-${n}`;
    while (used.has(id)) id = `msg-${++n}`;
    return id;
  }
  // A round is editable only when the drawer is interactive (a pane shows the
  // latest version), the round was authored by the user, AND in the latest version.
  function messageEditable(note, msg) {
    if (!isDrawerInteractive()) return false;
    if (!msg || msg.author !== 'user') return false;
    return messageVersion(note, msg) === latestVersionId();
  }
  // Whole-note delete is allowed only for a latest-version user-only note whose
  // every round is a user round in the latest version (history is never erased).
  function canDeleteWholeNote(note) {
    if (!note || !isDrawerInteractive()) return false;
    if (note.version !== latestVersionId()) return false;
    const msgs = noteMessages(note);
    if (!msgs.length) return false;
    return msgs.every(m => m.author === 'user' && messageVersion(note, m) === latestVersionId());
  }
  // A single-round delete in the editor is never offered for whole-note-deletable
  // notes (those use the whole-note Delete flow), nor when deleting the round
  // would leave the note's messages empty (for example a carried-forward or
  // Agent-originated note that only has one editable user round in v3). Never
  // call this for a historical / agent round (messageEditable guards that path).
  function canDeleteRound(note, roundId) {
    if (!note || !roundId || !isDrawerInteractive()) return false;
    if (canDeleteWholeNote(note)) return false;
    const msgs = noteMessages(note);
    if (msgs.length <= 1) return false;
    const msg = msgs.find(m => m.id === roundId);
    if (!msg || !messageEditable(note, msg)) return false;
    return true;
  }
  // Keep legacy `note.text` / `note.resolution` in sync after a mutation.
  function messageDisplayTime(msg, note) {
    const iso = msg?.updatedAt || msg?.createdAt || note?.updatedAt || note?.createdAt || '';
    return formatTimestamp(iso);
  }
  const statusChangeLabel = change => (change === 'resolved' ? t('statusChangeResolved') : change === 'deferred' ? t('statusChangeDeferred') : change === 'open' ? t('statusChangeOpen') : '');
  // Resolution object for a resolved/deferred note derived from its latest
  // status-tagged round (or the latest agent round). A plain user reply never
  // becomes the resolution summary.
  function resolutionFromMessages(note, status, prevResolution) {
    const msgs = noteMessages(note);
    const tagged = [...msgs].reverse().find(m => m.statusChange === status);
    const prev = prevResolution || {};
    const agentRound = [...msgs].reverse().find(m => m.author === 'agent');
    const source = tagged || agentRound || null;
    // A bare status marker round ("已解决"/"暂缓"/"重开") carries no real
    // summary; keep the previous summary text in that case.
    const markerRound = tagged && (tagged.text === statusLabel(status) || tagged.text === statusLabel('open') || tagged.text === t('noteReopened'));
    const summaryText = markerRound ? (typeof prev.summary === 'string' ? prev.summary : '') : (source ? source.text : (typeof prev.summary === 'string' ? prev.summary : ''));
    // A deferred note never carries a resolvedInVersion (matches the v1.1
    // legacy save + protobench.py resolve: `resolvedInVersion: null`).
    const out = {
      summary: summaryText.slice(0, RES_MAX),
      resolvedInVersion: status === 'deferred' ? null : ((tagged && tagged.version) || prev.resolvedInVersion || null),
      resolvedAt: (tagged && (tagged.updatedAt || tagged.createdAt)) || nowIso(),
      by: tagged ? tagged.author : (agentRound ? 'agent' : (prev.by === 'agent' ? 'agent' : 'user'))
    };
    if (status === 'resolved' && prev.resolvedState && typeof prev.resolvedState === 'object'
      && (!tagged || out.resolvedInVersion === prev.resolvedInVersion)) {
      const st = sanitizeState(prev.resolvedState);
      if (st) out.resolvedState = st;
    }
    return normalizeResolution(out);
  }
  // Sync `note.text` (messages[0]) and `note.resolution` after any mutation.
  function syncNoteLegacyFields(note) {
    if (!note) return;
    const msgs = noteMessages(note);
    if (msgs.length) {
      note.author = msgs[0].author;
      note.text = msgs[0].text;
    }
    if (note.status === 'resolved' || note.status === 'deferred') {
      // Status-only transitions (card switcher, empty Editor submit, CLI
      // `resolve` without --summary) leave no status-tagged round behind.
      // Their resolution object is authoritative: keep it as-is instead of
      // re-deriving (and wiping) it from an older round. Only derive when the
      // note carries no resolution at all (e.g. a hand-written payload).
      if (!note.resolution) note.resolution = resolutionFromMessages(note, note.status, null);
    } else {
      note.resolution = null;
    }
  }
  // Index of a version in availableVersions() (oldest -> newest), or -1.
  function versionAvailableIndex(verId) {
    if (!verId) return -1;
    return availableVersions().findIndex(v => v.id === verId);
  }
  function previousVersionOf(verId) {
    const avail = availableVersions();
    const idx = avail.findIndex(v => v.id === verId);
    return idx > 0 ? avail[idx - 1] : null;
  }
  // Localized human label for a { page, section } route on a version.
  function routeLabelFor(state, v) {
    if (!state) return '';
    const item = v ? matchRoute(state, v) : null;
    if (item && item.label) return item.label;
    return [state.page, state.section].filter(Boolean).join(' / ');
  }

  /* ------------------------------------------------------------------ *
   * 7. Text helpers
   * ------------------------------------------------------------------ */
  function formatTimestamp(iso) {
    const d = iso ? new Date(iso) : new Date();
    if (!(d instanceof Date) || Number.isNaN(d.getTime())) return '';
    const p = n => String(n).padStart(2, '0');
    return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
  }
  const statusLabel = s => (s === 'resolved' ? t('statusResolved') : s === 'deferred' ? t('statusDeferred') : t('statusOpen'));

  function sceneOf(note) {
    const v = lookupVersion(note.version);
    const options = scenariosFor(v);
    const scenarioName = Object.hasOwn(options, note.scenario) ? options[note.scenario] : note.scenario;
    const item = matchRoute(note.state, v);
    const pageName = item ? item.label : [note.state?.page, note.state?.section].filter(Boolean).join(' / ');
    return [scenarioName, pageName].filter(Boolean).join(' · ');
  }
  function describeNote(note) {
    const v = lookupVersion(note.version);
    const options = scenariosFor(v);
    const scenarioName = Object.hasOwn(options, note.scenario) ? options[note.scenario] : note.scenario;
    const item = matchRoute(note.state, v);
    const pageName = item ? item.label : [note.state?.page, note.state?.section].filter(Boolean).join(' / ');
    return [note.version, scenarioName, pageName, note.anchor?.noteLabel || note.anchor?.noteId || note.anchor?.tag].filter(Boolean).join(' · ');
  }

  /* ------------------------------------------------------------------ *
   * 8. Markdown (on demand only — never written to disk)
   * ------------------------------------------------------------------ */
  function buildMarkdown(list) {
    const notes = Array.isArray(list) ? list : feedback.notes;
    const title = CONFIG.title ? String(CONFIG.title) : PROJECT_ID;
    const lines = [];
    lines.push(`# ${title} · ${t('notesTitle')}`);
    lines.push('');
    lines.push(t('markdownProjectLine', { project: PROJECT_ID, time: t('noteTime'), updated: formatTimestamp(feedback.updatedAt), n: notes.length }));
    lines.push('');
    if (!notes.length) { lines.push(t('markdownEmpty')); lines.push(''); return lines.join('\n'); }
    notes.forEach((note, i) => {
      const target = [note.anchor?.noteId, note.anchor?.tag].filter(Boolean).join(' / ');
      lines.push(`${i + 1}. **[${describeNote(note)}]** — ${statusLabel(note.status)}`);
      if (target) lines.push(t('markdownBulletMarkdown', { k: t('editorContext'), v: `\`${target}\`${note.anchor?.role ? ' (' + note.anchor.role + ')' : ''}` }));
      if (note.anchor?.textSnippet) lines.push(t('markdownBulletMarkdown', { k: t('markdownText'), v: '`' + String(note.anchor.textSnippet).replace(/`/g, "'") + '`' }));
      const rect = note.anchor?.rect;
      if (rect) {
        const vp = note.viewport || {};
        const rectLine = t('markdownRectSize', { size: rect.width + '×' + rect.height, x: rect.x, y: rect.y });
        const vpLine = vp.preset ? t('markdownBulletViewport', { preset: String(vp.preset), size: vp.width ? ' ' + vp.width + '×' + vp.height : '' }) : '';
        if (vpLine) lines.push(vpLine);
        lines.push(rectLine);
      }
      const styles = note.anchor?.styles;
      if (styles) {
        const keep = ['fontSize', 'fontWeight', 'lineHeight', 'color', 'backgroundColor', 'borderRadius', 'display', 'position', 'overflow', 'zIndex'];
        const pairs = keep.filter(k => styles[k] !== undefined && styles[k] !== '' && styles[k] !== null).map(k => `${k}: ${styles[k]}`);
        if (pairs.length) lines.push(t('markdownBulletMarkdown', { k: t('markdownStyles'), v: pairs.map(p => '`' + p + '`').join(' · ') }));
      }
      const anchors = note.anchor?.stateAnchors;
      if (anchors && typeof anchors === 'object') {
        const keep = Object.entries(anchors).filter(([, v]) => v === true || (typeof v === 'string' && v) || (Array.isArray(v) && v.length)).slice(0, 8).map(([k, v]) => `${k}: ${Array.isArray(v) ? v.join(', ') : v}`);
        if (keep.length) lines.push(t('markdownBulletMarkdown', { k: t('markdownStateAnchors'), v: keep.map(p => '`' + p + '`').join(' · ') }));
      }
      if (note.state) {
        const s = Object.entries(note.state).filter(([k, v]) => v !== '' && v !== null && v !== undefined && typeof v !== 'object').slice(0, 8).map(([k, v]) => `${k}=${v}`);
        if (s.length) lines.push(t('markdownBulletMarkdown', { k: t('markdownState'), v: '`' + s.join(' ') + '`' }));
      }
      // Multi-round chat history: every round with author, version and status change.
      const rounds = Array.isArray(note.messages) && note.messages.length
        ? note.messages
        : [{ id: 'msg-1', author: 'user', version: note.version || null, text: note.text, createdAt: note.createdAt }];
      rounds.forEach((msg, roundIndex) => {
        const tags = [];
        tags.push(msg.author === 'agent' ? t('agent') : t('you'));
        if (msg.version) tags.push(msg.version);
        if (msg.statusChange) tags.push(statusChangeLabel(msg.statusChange));
        const label = `${t('notesTitle')} ${roundIndex + 1} · ${tags.join(' · ')}`;
        lines.push(t('markdownBulletMarkdown', { k: label, v: String(msg.text || '').replace(/\r?\n/g, '\n     ') }));
      });
      if (note.resolution && (note.resolution.summary || note.resolution.resolvedInVersion)) {
        const resText = note.resolution.summary ? note.resolution.summary.replace(/\r?\n/g, ' ') : '';
        const resIn = note.resolution.resolvedInVersion ? ' · ' + t('resolvedIn') + ' ' + note.resolution.resolvedInVersion : '';
        lines.push(t('markdownBulletMarkdown', { k: t('resolutionTitle') + ' (' + (note.resolution.by === 'agent' ? t('byAgent') : t('byUser')) + resIn + ')', v: resText }));
      }
      lines.push('');
    });
    return lines.join('\n');
  }

  /* ------------------------------------------------------------------ *
   * 9. Sync layer (server / File System Access API / local only)
   * ------------------------------------------------------------------ */
  let syncMode = 'none';
  let dirHandle = null;
  let savedHandle = null;
  let syncBusy = false;
  let lastMtimeMs = -1;
  let lastSnapshot = '';
  let pollTimer = null;
  let pushTimer = null;
  const fsDbName = 'protobench-fs-' + PROJECT_ID;

  function openHandleDb() {
    return new Promise((resolve, reject) => {
      if (!window.indexedDB) return reject(new Error('no indexedDB'));
      const req = indexedDB.open(fsDbName, 1);
      req.onupgradeneeded = () => req.result.createObjectStore('handles');
      req.onsuccess = () => resolve(req.result);
      req.onerror = () => reject(req.error);
    });
  }
  async function loadSavedHandle() {
    try {
      const db = await openHandleDb();
      return await new Promise((resolve, reject) => {
        const req = db.transaction('handles', 'readonly').objectStore('handles').get('rootDir');
        req.onsuccess = () => resolve(req.result || null);
        req.onerror = () => reject(req.error);
      });
    } catch { return null; }
  }
  async function storeSavedHandle(handle) {
    try {
      const db = await openHandleDb();
      await new Promise((resolve, reject) => {
        const tx = db.transaction('handles', 'readwrite');
        tx.objectStore('handles').put(handle, 'rootDir');
        tx.oncomplete = () => resolve();
        tx.onerror = () => reject(tx.error);
      });
    } catch { /* ignore */ }
  }

  async function writeDirFile(dir, name, text) {
    const handle = await dir.getFileHandle(name, { create: true });
    const writer = await handle.createWritable();
    try { await writer.write(text); await writer.close(); }
    catch (error) { await writer.abort().catch(() => {}); throw error; }
  }
  async function readDirFeedback(dir) {
    try {
      const handle = await dir.getFileHandle('feedback.json');
      const file = await handle.getFile();
      const text = await file.text();
      return { data: normalizeFeedback(JSON.parse(text), PROJECT_ID), mtimeMs: Math.round(file.lastModified || 0) };
    } catch { return null; }
  }
  async function verifyWorkbenchDir(dir) {
    try {
      const html = await (await (await dir.getFileHandle('index.html')).getFile()).text();
      if (html.includes('<meta name="protobench-shell" content="protobench-v1">')) return true;
    } catch { /* fall through */ }
    return false;
  }

  let localMutationSeq = 0;   // bumped on every local note add/edit/delete/status change
  let pendingSave = false;    // true while a local mutation has not yet been pushed to disk

  // Mirror the authoritative in-memory notes into localStorage. This is a
  // best-effort cache only; in server mode the disk is the single source of truth.
  function cacheLocalFeedback() {
    try {
      feedback.updatedAt = nowIso();
      localStorage.setItem(STORE_KEY, JSON.stringify(feedback));
    } catch { /* private mode / quota */ }
  }

  function applyIncoming(disk, mtimeMs, source) {
    const diskData = normalizeFeedback(disk, PROJECT_ID);
    if (source === 'server') {
      // Disk feedback.json is the single source of truth: adopt it verbatim
      // (deleted notes stay deleted), unless a fresh local mutation is still
      // pending a push to the server.
      if (pendingSave) {
        if (Number.isFinite(mtimeMs) && mtimeMs > 0) lastMtimeMs = mtimeMs;
        return false;
      }
      const before = JSON.stringify(feedback.notes);
      const after = JSON.stringify(diskData.notes);
      const changed = before !== after;
      if (changed) {
        feedback.notes = diskData.notes;
        feedback.updatedAt = diskData.updatedAt || feedback.updatedAt;
        cacheLocalFeedback();
        renderAll();
      }
      if (Number.isFinite(mtimeMs) && mtimeMs > 0) lastMtimeMs = mtimeMs;
      lastSnapshot = after;
      return changed;
    }
    // file:// / directory-handle fallback keeps the union merge so notes drafted
    // in another tab of the same local store are never lost.
    const merged = mergeNotes(diskData.notes, feedback.notes);
    const changed = JSON.stringify(merged.map(n => [n.id, n.updatedAt, n.status])) !== JSON.stringify(feedback.notes.map(n => [n.id, n.updatedAt, n.status]));
    if (changed) {
      feedback.notes = merged;
      feedback.updatedAt = diskData.updatedAt || feedback.updatedAt;
      cacheLocalFeedback();
      renderAll();
    }
    if (Number.isFinite(mtimeMs) && mtimeMs > 0) lastMtimeMs = mtimeMs;
    lastSnapshot = JSON.stringify(feedback.notes);
    return changed;
  }

  async function persistToDisk(silent = false) {
    if (syncMode === 'server') {
      const seq = localMutationSeq;
      try {
        const payload = { schemaVersion: 2, projectId: PROJECT_ID, updatedAt: feedback.updatedAt, notes: feedback.notes.map(n => ({ ...n, scene: sceneOf(n) })) };
        const res = await fetch('/api/feedback', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) });
        if (!res.ok) throw new Error('HTTP ' + res.status);
        const body = await res.json().catch(() => ({}));
        if (Number.isFinite(body.mtimeMs)) lastMtimeMs = body.mtimeMs;
        if (Number.isFinite(body.count)) lastCount = body.count;
        if (seq === localMutationSeq) pendingSave = false;
        updateSyncUI();
        return true;
      } catch {
        flagSyncError();
        if (!silent) notify(t('toastDiskWriteFail'));
        return false;
      }
    }
    if (syncMode === 'fs' && dirHandle) {
      try {
        const payload = { schemaVersion: 2, projectId: PROJECT_ID, updatedAt: feedback.updatedAt, notes: feedback.notes.map(n => ({ ...n, scene: sceneOf(n) })) };
        await writeDirFile(dirHandle, 'feedback.json', JSON.stringify(payload, null, 2) + '\n');
        pendingSave = false;
        updateSyncUI();
        return true;
      } catch {
        syncMode = 'none'; dirHandle = null; updateSyncUI();
        if (!silent) notify(t('toastDirLost'));
        return false;
      }
    }
    pendingSave = false;
    updateSyncUI();
    return false;
  }
  let lastCount = null;

  function schedulePersist() {
    if (syncMode !== 'server' && syncMode !== 'fs') return;
    clearTimeout(pushTimer);
    pushTimer = setTimeout(() => { persistToDisk(true).then(() => refreshCommands()); }, 120);
  }

  async function activateDirHandle(handle, fromUser) {
    const perm = await handle.queryPermission({ mode: 'readwrite' });
    let granted = perm === 'granted';
    if (!granted && fromUser) granted = (await handle.requestPermission({ mode: 'readwrite' })) === 'granted';
    if (!granted) return false;
    const ok = await verifyWorkbenchDir(handle);
    if (!ok) throw new Error(t('toastPickDirFail'));
    dirHandle = handle; savedHandle = handle; syncMode = 'fs';
    await storeSavedHandle(handle);
    const disk = await readDirFeedback(handle);
    if (disk) applyIncoming(disk.data, disk.mtimeMs, 'fs');
    await persistToDisk(true);
    return true;
  }

  async function initSync() {
    if (location.protocol === 'http:' || location.protocol === 'https:') {
      try {
        const res = await fetch('/api/feedback', { cache: 'no-store' });
        if (res.ok) {
          const body = await res.json();
          if (body && body.mode === 'server' && body.data) {
            syncMode = 'server';
            pendingSave = false;
            // Disk is the single source of truth: load it directly; stale
            // localStorage cache (if any) is replaced, never merged.
            applyIncoming(body.data, body.mtimeMs, 'server');
            lastCount = feedback.notes.length;
            updateSyncUI();
            startPolling();
            return;
          }
        }
      } catch { /* fall through */ }
    }
    if (window.showDirectoryPicker) {
      savedHandle = await loadSavedHandle();
      if (savedHandle) {
        try { if (await activateDirHandle(savedHandle, false)) return; } catch { savedHandle = null; }
      }
    }
    updateSyncUI();
  }

  async function persistIfNeeded() {
    // Server mode: disk is authoritative. Only push when a local mutation is
    // still pending; never re-upload stale localStorage cache at boot.
    if ((syncMode === 'server' || syncMode === 'fs') && pendingSave) {
      await persistToDisk(true);
    }
    updateSyncUI();
  }

  async function refreshFromDisk(silent) {
    if (syncMode === 'server') {
      try {
        const res = await fetch('/api/feedback', { cache: 'no-store' });
        if (!res.ok) throw new Error('HTTP ' + res.status);
        const body = await res.json();
        if (!body || !body.data) throw new Error('bad payload');
        const changed = applyIncoming(body.data, body.mtimeMs, 'server');
        if (!silent) notify(changed ? t('toastRefreshDone', { n: feedback.notes.length }) : t('toastNoChange'));
        return changed;
      } catch {
        flagSyncError();
        if (!silent) notify(t('toastRefreshFailed'));
        return false;
      }
    }
    if (syncMode === 'fs' && dirHandle) {
      const disk = await readDirFeedback(dirHandle);
      if (!disk) { if (!silent) notify(t('toastRefreshFailed')); return false; }
      const changed = applyIncoming(disk.data, disk.mtimeMs, 'fs');
      if (!silent) notify(changed ? t('toastRefreshDone', { n: feedback.notes.length }) : t('toastNoChange'));
      return changed;
    }
    if (!silent) notify(t('toastNeedServer'));
    return false;
  }

  async function pollOnce() {
    if (syncMode !== 'server' || document.hidden) return;
    if (pendingSave) return; // never clobber unsaved local mutations
    try {
      const res = await fetch('/api/feedback', { cache: 'no-store' });
      if (!res.ok) return;
      const body = await res.json();
      if (pendingSave) return;
      if (body && body.data && Number.isFinite(body.mtimeMs) && body.mtimeMs !== lastMtimeMs) {
        const changed = applyIncoming(body.data, body.mtimeMs, 'server');
        if (changed) notify(t('toastPollSynced'));
      }
    } catch { /* ignore */ }
  }
  function startPolling() {
    clearInterval(pollTimer);
    pollTimer = setInterval(pollOnce, 5000);
  }
  window.addEventListener('focus', () => { pollOnce(); });
  document.addEventListener('visibilitychange', () => { if (!document.hidden) pollOnce(); });

  async function onSyncClick() {
    if (syncBusy) return;
    if (syncMode === 'server' || (syncMode === 'fs' && dirHandle)) {
      syncBusy = true;
      try { await persistToDisk(false); await refreshFromDisk(false); } finally { syncBusy = false; }
      return;
    }
    if (syncMode === 'fs' && savedHandle) {
      try { if (await activateDirHandle(savedHandle, true)) { notify(t('toastSynced')); return; } } catch { savedHandle = null; }
    }
    if (!window.showDirectoryPicker) return notify(t('toastUnavailable'));
    try {
      if (savedHandle) {
        try { if (await activateDirHandle(savedHandle, true)) { notify(t('toastSynced')); return; } } catch { savedHandle = null; }
      }
      const picked = await window.showDirectoryPicker({ mode: 'readwrite' });
      await activateDirHandle(picked, true);
      notify(t('toastBindDir', { n: feedback.notes.length }));
    } catch (error) {
      if (error?.name !== 'AbortError') notify(error?.message || t('toastPickDirFail'));
    }
  }


  /* ------------------------------------------------------------------ *
   * 10. DOM refs
   * ------------------------------------------------------------------ */
  const panesEl = $('#panes');
  const zoomSelect = $('#zoom');
  const presetSelect = $('#viewportPreset');
  const compareToggle = $('#compareToggle');
  const swapBtn = $('#swapBtn');
  const compareLayoutBtn = $('#compareLayoutBtn');
  const annotateCombo = $('#annotateCombo');
  // Version / scenario / page / sync / manage controls live inside each pane
  // header (.pane-head) and are created per pane in makePane(); see PANE_CTRL.
  const onlyCurrentInput = $('#onlyCurrent');
  const onlyVisibleInput = $('#onlyVisible');
  const connectorLayer = $('#connectorLayer');
  const threadEl = $('#thread');
  const stageEl = $('#stage');
  const paletteBtn = $('#paletteBtn');
  const paletteHint = $('#paletteHint');
  const notesCount = $('#count');
  const annotateToggle = $('#annotateToggle');
  const triggerSelect = $('#triggerSelect');
  const markersToggle = $('#markersToggle');
  const editorAddAnotherBtn = $('#editorAddAnother');
  const drawerEl = $('#drawer');
  const editorEl = $('#editor');
  const managerEl = $('#manager');
  const removalEl = $('#removal');
  const paletteEl = $('#palette');
  const recorderEl = $('#recorder');
  const statusEl = $('#status');
  const controlsPanel = $('#controlsPanel');
  const controlsList = $('#controlsList');
  const controlsSyncNote = $('#controlsSyncNote');
  const stageShell = $('#stageShell');
  const simDockTopBtn = $('#simDockTop');
  const simDockLeftBtn = $('#simDockLeft');
  const captureBtn = $('#captureBtn');
  const captureTargetBtn = $('#captureTargetBtn');
  const captureMenu = $('#captureMenu');
  const topbarCanvasEl = $('#topbarCanvas');

  /* ------------------------------------------------------------------ *
   * 11. Panes: single / split, viewport rendering, scaling, messaging
   * ------------------------------------------------------------------ */
  const PANES = { left: null, right: null };
  // Per-pane live control refs (created in makePane(), re-created with the pane head).
  const PANE_CTRL = { left: null, right: null };
  let activePane = 'left';
  let paneSeq = 0;
  let stateSyncLock = 0;
  let session = { splitLeft: null, splitRight: null, single: null, lastScenario: null, zoom: null };

  const activeViewport = () => VIEWPORTS.find(v => v.id === prefsState.viewport) || VIEWPORTS[0];
  const isFixedViewport = () => { const vp = activeViewport(); return !!(vp.width && vp.height); };
  const paneOrder = () => (prefsState.split ? ['left', 'right'] : ['left']);
  function versionTitle(v) {
    if (!v) return '';
    if (v.labels && typeof v.labels === 'object') {
      const hit = pickLabel({ labels: v.labels, label: '', labelEn: '' });
      if (hit) return hit;
    }
    if (typeof v.label === 'string' && v.label) {
      const hit = pickLabel(v);
      if (hit) return hit;
    }
    if (typeof v.labelEn === 'string' && v.labelEn && LOCALE !== 'zh-CN') return v.labelEn;
    return v.name ? (v.id + ' ' + v.name) : v.id;
  }
  // Version title + " · ✓ 定稿" suffix for selects (option value stays v.id).
  function versionOptionTitle(v) {
    const base = versionTitle(v);
    return isApprovedVersion(v?.id) ? `${base} · ✓ ${t('approvedBadge')}` : base;
  }

  function makePane(side) {
    const pane = {
      side, status: 'loading', token: 0, version: null, scenario: null,
      frame: null, frameWin: null, stage: null, canvas: null, head: null, root: null,
      ready: false, pendingNote: null, pendingCanvas: null, navigation: 0,
      scale: 1, zoomMode: 'fit', lastRoute: null, lastState: null, pendingRoute: null, startupTimer: null,
      markerLayout: new Map(),
      // Demo Simulator state: controls declared by the demo, latest replayable
      // action history (capped), and pending capture-context requests.
      controls: [], controlHistory: [], captureWaiters: new Map()
    };
    const isLeft = side === 'left';
    const badge = el('span', { class: 'pane-badge', text: isLeft ? 'A' : 'B' });
    // Inline pane-header controls: version select (+ manager on A / sync toggle on B),
    // scenario select and page select — all reflect THIS pane's version/route.
    const versionSelect = el('select', {
      id: isLeft ? 'versionA' : 'versionB',
      class: 'pane-select pane-version-select' + (isLeft ? ' pane-version-a' : ' pane-version-b'),
      'aria-label': t(isLeft ? 'paneVersionLabel' : 'paneVersionBLabel')
    });
    const scenarioSelect = el('select', {
      id: isLeft ? 'scenarioA' : 'scenarioB',
      class: 'pane-select pane-scenario-select',
      'aria-label': t(isLeft ? 'paneScenarioLabel' : 'paneScenarioBLabel')
    });
    const sceneSelect = el('select', {
      id: isLeft ? 'sceneA' : 'sceneB',
      class: 'pane-select pane-scene-select',
      'aria-label': t(isLeft ? 'panePageLabel' : 'panePageBLabel')
    });
    let manageBtn = null;
    let syncBtn = null;
    if (isLeft) {
      manageBtn = el('button', {
        id: 'manage', class: 'btn icon-btn pane-manage-btn', type: 'button', 'aria-haspopup': 'dialog',
        title: t('manageTitle'), 'aria-label': t('manage')
      });
      manageBtn.innerHTML = '<svg viewBox="0 0 20 20" aria-hidden="true"><path d="M4 6h12M4 10h12M4 14h12"/><circle cx="7" cy="6" r="1.6"/><circle cx="13" cy="10" r="1.6"/><circle cx="9" cy="14" r="1.6"/></svg>';
      manageBtn.addEventListener('click', (e) => { e.preventDefault(); openManager(); });
    } else {
      syncBtn = el('button', {
        id: 'syncToggle', class: 'btn toggle pane-sync-btn', type: 'button', 'aria-pressed': 'true',
        title: t('syncCompareTitle'), 'aria-label': t('syncCompareTitle')
      });
      syncBtn.innerHTML = '<svg viewBox="0 0 20 20" aria-hidden="true"><path d="M4 8a6 6 0 0 1 10.5-3.5M16 12a6 6 0 0 1-10.5 3.5"/><path d="M14.5 2.5v3h-3M5.5 17.5v-3h3"/></svg><span class="pane-sync-label"></span>';
      syncBtn.addEventListener('click', (e) => { e.preventDefault(); toggleSyncCompare(); });
    }
    const nav = el('div', { class: 'pane-nav' }, badge, versionSelect, manageBtn, syncBtn, scenarioSelect, sceneSelect);
    const historyBadge = el('span', { class: 'pane-history-badge', hidden: true, text: t('historyBadge') });
    const meta = el('span', { class: 'pane-meta' });
    const close = el('button', { class: 'btn icon-btn pane-close', type: 'button', title: t('closeNotes'), 'aria-label': t('closeNotes'), text: '×' });
    close.addEventListener('click', () => exitSplit());
    const head = el('div', { class: 'pane-head' }, nav, historyBadge, meta, close);
    // Keep the header from stealing pointer events from the native selects/buttons
    // while still marking this pane as active on any interaction inside it.
    head.addEventListener('pointerdown', () => { if (prefsState.split && activePane !== side) setActivePane(side); }, true);
    const stage = el('div', { class: 'pane-stage mode-fit' });
    const canvas = el('div', { class: 'pane-canvas' });
    stage.append(canvas);
    const root = el('section', { class: 'pane', dataset: { pane: side, ready: 'false', historical: 'false' } }, head, stage);
    pane.root = root; pane.head = head; pane.stage = stage; pane.canvas = canvas;
    pane.meta = meta; pane.closeBtn = close; pane.historyBadge = historyBadge;
    pane.nav = nav; pane.versionSelect = versionSelect; pane.scenarioSelect = scenarioSelect; pane.sceneSelect = sceneSelect;
    pane.manageBtn = manageBtn; pane.syncBtn = syncBtn;
    pane.sceneItems = [];
    // Route control handlers (per pane; sync vs independent handled at apply time).
    versionSelect.addEventListener('change', () => {
      if (prefsState.split && activePane !== side) setActivePane(side);
      switchVersion(side, versionSelect.value);
    });
    scenarioSelect.addEventListener('change', () => {
      applyScenarioChange(scenarioSelect.value, side);
    });
    sceneSelect.addEventListener('change', () => {
      applyPageChange(pane.sceneItems[sceneSelect.selectedIndex], side);
    });
    PANE_CTRL[side] = { versionSelect, scenarioSelect, sceneSelect, manageBtn, syncBtn };
    stage.addEventListener('scroll', () => syncView(pane), { passive: true });
    root.addEventListener('pointerdown', () => { if (activePane !== side) setActivePane(side); }, true);
    return pane;
  }

  function setActivePane(side) {
    if (!PANES[side] || activePane === side) return;
    activePane = side;
    for (const p of Object.values(PANES)) {
      if (!p) continue;
      p.root.classList.toggle('pane-focus', p.side === activePane);
      p.root.classList.toggle('active', p.side === activePane);
    }
    // Per-pane header selects always reflect their own pane, so focusing a pane
    // never needs to rebuild them (rebuilding mid-pointerdown would disturb an
    // opening native <select> dropdown). Only the simulator / palette follow focus.
    renderSimulator();
    renderControlsIfOpen();
    refreshCommands();
    if (paletteEl.open) refreshPalette();
  }

  function ensurePaneDom() {
    if (!PANES.left) PANES.left = makePane('left');
    if (prefsState.split && !PANES.right) PANES.right = makePane('right');
    if (!prefsState.split && PANES.right) { teardownPane(PANES.right); PANES.right = null; activePane = 'left'; }
    panesEl.classList.toggle('split', !!prefsState.split);
    applyCompareLayoutAttrs();
    for (const side of paneOrder()) {
      const pane = PANES[side];
      if (pane.root.parentElement !== panesEl) panesEl.append(pane.root);
    }
    for (const child of Array.from(panesEl.children)) {
      if (!Object.values(PANES).some(p => p && p.root === child)) child.remove();
    }
    for (const p of Object.values(PANES)) {
      if (!p) continue;
      p.closeBtn.hidden = !prefsState.split;
      const active = prefsState.split && p.side === activePane;
      p.root.classList.toggle('pane-focus', active);
      p.root.classList.toggle('active', active);
      if (!prefsState.split) { p.root.classList.remove('pane-focus'); p.root.classList.remove('active'); }
    }
    topbarCanvasEl?.classList.toggle('is-split', !!prefsState.split);
    renderSimulator();
  }

  function teardownPane(pane) {
    clearTimeout(pane.startupTimer);
    pane.frame?.remove();
    pane.frame = null; pane.frameWin = null; pane.ready = false;
    if (PANE_CTRL[pane.side] && PANE_CTRL[pane.side].versionSelect === pane.versionSelect) PANE_CTRL[pane.side] = null;
  }

  function buildSrc(v, scenario) {
    let rel;
    if (typeof v.file === 'string' && v.file.trim()) {
      rel = v.file.trim().replace(/^\/+/, '');
    } else if (typeof v.entry === 'string' && v.entry.trim()) {
      const entry = v.entry.trim().replace(/^\/+/, '');
      rel = entry.startsWith('versions/') ? entry : 'versions/' + v.id + '/' + entry;
    } else {
      rel = 'versions/' + v.id + '/index.html';
    }
    const path = rel.split('/').map(encodeURIComponent).join('/');
    return path + (scenario ? '?scenario=' + encodeURIComponent(scenario) : '');
  }
  function buildHtmlPath(v) {
    let rel;
    if (typeof v.file === 'string' && v.file.trim()) rel = v.file.trim().replace(/^\/+/, '');
    else if (typeof v.entry === 'string' && v.entry.trim()) {
      const entry = v.entry.trim().replace(/^\/+/, '');
      rel = entry.startsWith('versions/') ? entry : 'versions/' + v.id + '/' + entry;
    } else rel = 'versions/' + v.id + '/index.html';
    return '/' + rel.split('/').map(encodeURIComponent).join('/');
  }

  function resolveScenarioFor(v, desired, note) {
    const scenarios = scenariosFor(v) || {};
    const keys = Object.keys(scenarios);
    if (desired && Object.hasOwn(scenarios, desired)) return { scenario: desired, fallback: false };
    if (note && note.scenario && Object.hasOwn(scenarios, note.scenario)) return { scenario: note.scenario, fallback: false };
    const prefer = [CONFIG.defaultScenario, session.lastScenario, 'normal'].find(s => s && Object.hasOwn(scenarios, s));
    return { scenario: prefer || keys[0] || 'default', fallback: true };
  }

  function loadPane(pane, v, opts = {}) {
    if (!pane || !v) return;
    teardownPane(pane);
    pane.token++;
    const { scenario } = resolveScenarioFor(v, opts.scenario ?? null, opts.note || null);
    pane.version = v.id;
    pane.scenario = scenario;
    pane.ready = false;
    pane.navigation = 0;
    pane.lastRoute = null;
    pane.lastState = null;
    pane.pendingNote = opts.note || null;
    pane.pendingCanvas = opts.canvas || null;
    // The queued route carries the full target state (page/section plus custom
    // interactive keys); the ready handler prefers it over the pending note's
    // raw state, so pendingNote restores the merged state, never just the bare
    // route. Do NOT synthesize a pendingCanvas from it: canvas-only restores
    // locate with an anchor and would scroll the iframe.
    pane.pendingRoute = opts.route || null;
    pane.status = 'loading';
    pane.markerLayout = new Map();
    pane.controlHistory = [];
    pane.captureWaiters.forEach(resolve => resolve(null));
    pane.captureWaiters.clear();
    pane.root.dataset.ready = 'false';
    pane.root.classList.remove('errored');
    pane.root.dataset.historical = isLatestVersion(v.id) ? 'false' : 'true';

    const frame = document.createElement('iframe');
    frame.className = 'pane-frame';
    frame.title = versionTitle(v) + ' · ' + (scenariosFor(v)?.[scenario] || scenario);
    frame.referrerPolicy = 'no-referrer';
    frame.addEventListener('pointerleave', () => sendToPane(pane, { type: 'leavePreview' }));
    frame.addEventListener('load', () => { try { pane.frameWin = frame.contentWindow; } catch { pane.frameWin = null; } syncView(pane); });
    const token = pane.token;
    frame.src = buildSrc(v, scenario);
    pane.frame = frame;
    pane.frameWin = null;
    pane.canvas.replaceChildren(frame);
    renderPaneHead(pane);
    applyScaling(pane);
    renderVersionControls();
    renderPaneScenarioSelect(pane);
    renderPaneSceneSelect(pane);
    renderSimulator();
    // The pane's version/scenario scope changed: refresh the version-relevant
    // drawer list, the read-only annotate gate and the live connectors right away.
    renderNotes();
    syncAnnotateReadOnly();
    scheduleConnectors();

    if (!opts.note && !opts.canvas) {
      pane.startupTimer = setTimeout(() => {
        if (pane.ready || pane.token !== token || pane.version !== v.id) return;
        missing.add(v.id);
        pane.status = 'error';
        pane.root.classList.add('errored');
        pane.root.dataset.ready = 'false';
        renderPaneHead(pane);
        renderVersionControls();
        notify(t('toastVersionMissing', { v: v.id }), true);
      }, 6000);
    }
  }

  function renderPaneHead(pane) {
    const v = lookupVersion(pane.version);
    if (!v) { pane.meta.replaceChildren(); return; }
    pane.root.dataset.ready = pane.ready ? 'true' : 'false';
    // Historical (non-latest) versions are strictly read-only: warm amber frame
    // tint + pill so they stand out immediately from the neutral latest pane.
    const historical = !isLatestVersion(pane.version);
    pane.root.dataset.historical = historical ? 'true' : 'false';
    if (pane.historyBadge) {
      pane.historyBadge.hidden = !historical;
      pane.historyBadge.textContent = t('historyBadge');
      pane.historyBadge.title = t('historyReadOnlyTitle', { v: latestVersionLabel() });
    }
    pane.root.title = historical ? t('historyReadOnlyTitle', { v: latestVersionLabel() }) : '';
    const vp = activeViewport();
    const viewLabel = vp.width && vp.height ? `${vp.width}×${vp.height}` : t('zoomFit');
    const zoomLabel = vp.width && vp.height ? (prefsState.zoom === 'fit' ? Math.round(pane.scale * 100) + '%' : Math.round((Number(prefsState.zoom) || 1) * 100) + '%') : '';
    const nodes = [];
    if (isApprovedVersion(v.id)) nodes.push(el('span', { class: 'pane-approved-badge', dataset: { approvedVersion: v.id }, title: t('approvedBadge'), text: '✓ ' + t('approvedBadge') }));
    if (pane.status === 'error') nodes.push(el('span', { class: 'chip-badge', text: t('missing') }));
    nodes.push(el('span', { class: 'chip-badge', text: [viewLabel, zoomLabel].filter(Boolean).join(' · ') }));
    pane.meta.replaceChildren(...nodes);
    // Keep the version select's tooltip + status labels fresh.
    if (pane.versionSelect) pane.versionSelect.title = v ? versionOptionTitle(v) : '';
    if (pane.versionSelect) pane.versionSelect.setAttribute('aria-label', t(pane.side === 'left' ? 'paneVersionLabel' : 'paneVersionBLabel'));
    if (pane.scenarioSelect) pane.scenarioSelect.setAttribute('aria-label', t(pane.side === 'left' ? 'paneScenarioLabel' : 'paneScenarioBLabel'));
    if (pane.sceneSelect) pane.sceneSelect.setAttribute('aria-label', t(pane.side === 'left' ? 'panePageLabel' : 'panePageBLabel'));
    if (pane.syncBtn) {
      pane.syncBtn.title = t('syncCompareTitle');
      pane.syncBtn.setAttribute('aria-label', t('syncCompareTitle'));
      pane.syncBtn.setAttribute('aria-pressed', String(!!prefsState.sync));
      const lbl = pane.syncBtn.querySelector('.pane-sync-label');
      if (lbl) lbl.textContent = t('syncCompareShort');
    }
    if (pane.manageBtn) {
      pane.manageBtn.title = t('manageTitle');
      pane.manageBtn.setAttribute('aria-label', t('manage'));
      pane.manageBtn.setAttribute('aria-haspopup', 'dialog');
    }
  }

  function applyScaling(pane) {
    if (!pane || !pane.frame) return;
    const vp = activeViewport();
    const fixed = !!(vp.width && vp.height);
    const frame = pane.frame;
    if (!fixed) {
      pane.zoomMode = 'fit';
      pane.stage.className = 'pane-stage mode-fit';
      pane.canvas.removeAttribute('style');
      frame.className = 'pane-frame-fit';
      frame.removeAttribute('style');
      pane.scale = 1;
    } else {
      const W = vp.width, H = vp.height;
      pane.stage.className = 'pane-stage mode-fixed';
      const availW = Math.max(120, pane.stage.clientWidth);
      const availH = Math.max(120, pane.stage.clientHeight);
      let scale;
      if (prefsState.zoom === 'fit') {
        scale = Math.max(0.25, Math.min(1, availW / (W + 28), availH / (H + 40)));
        pane.canvas.dataset.fit = 'true';
      } else {
        scale = Math.max(0.25, Math.min(4, Number(prefsState.zoom) || 1));
        pane.canvas.dataset.fit = 'false';
      }
      pane.scale = scale;
      pane.canvas.style.width = Math.ceil(W * scale) + 'px';
      pane.canvas.style.height = Math.ceil(H * scale) + 'px';
      frame.className = 'device';
      frame.style.position = 'absolute';
      frame.style.left = '0px';
      frame.style.top = '0px';
      frame.style.width = W + 'px';
      frame.style.height = H + 'px';
      frame.style.transform = 'scale(' + scale + ')';
      frame.style.transformOrigin = 'top left';
      frame.style.borderRadius = '10px';
    }
    renderPaneHead(pane);
    syncView(pane);
  }

  function resizeAll() {
    for (const side of paneOrder()) {
      const pane = PANES[side];
      if (pane?.frame) applyScaling(pane);
    }
    // Pane (and drawer-driven) resizes move visible targets; redraw curves.
    scheduleConnectors();
  }

  function sendToPane(pane, payload) {
    if (!pane?.frameWin) return;
    try { pane.frameWin.postMessage({ channel: CHANNEL, ...payload }, ORIGIN); } catch { /* detached */ }
  }

  function syncView(pane) {
    if (!pane?.frame) return;
    try {
      if (!pane.frameWin) pane.frameWin = pane.frame.contentWindow;
      const rect = pane.frame.getBoundingClientRect();
      pane.frameWin?.postMessage({ channel: CHANNEL, type: 'view', view: { left: rect.left, top: rect.top, scale: pane.scale || 1 } }, ORIGIN);
    } catch { /* detached */ }
  }

  function broadcastSettings() {
    for (const side of paneOrder()) {
      const pane = PANES[side];
      if (pane) sendToPane(pane, paneSettingsPayload(pane));
    }
  }

  function focusActiveFrame() {
    const pane = PANES[prefsState.split ? (PANES[activePane] ? activePane : 'left') : 'left'];
    try { pane?.frame?.focus({ preventScroll: true }); } catch { /* ignore */ }
    try { pane?.frameWin?.focus?.(); } catch { /* ignore */ }
  }

  /* ---- persistent canvas markers: shell -> bridge `markers` message ---- */
  const MARKER_TEXT_MAX = 140;
  const markerStatus = s => (s === 'resolved' ? 'resolved' : s === 'deferred' ? 'deferred' : 'open');
  function noteRouteMatchesPane(note, pane, v) {
    if (!note.state || note.state.page === undefined) return true;
    if (!pane.lastState) return false;
    // Same route normalization as matchRoute(): canonical page/section first,
    // otherwise compare the raw values (state may carry fields the catalog omits).
    const noteItem = matchRoute(note.state, v);
    const paneItem = matchRoute(pane.lastState, v);
    if (noteItem && paneItem) return sameRoute(noteItem, paneItem);
    if (noteItem) return sameRoute(noteItem, pane.lastState);
    if (paneItem) return sameRoute(note.state, paneItem);
    return sameRoute(note.state, pane.lastState);
  }
  // Notes relevant to the pane's version: raised here, resolved here, or
  // carried forward (open / deferred / reworked later) from an earlier
  // version; notes settled in an earlier version never project onto later
  // panes. Cross-version items resolve by stable `data-pb-id` only.
  function markerItemsForPane(pane) {
    const v = lookupVersion(pane?.version);
    if (!pane || !pane.version || !v) return [];
    return feedback.notes.filter(note => {
      if (!isRelevantToVersion(note, pane.version)) return false;
      if (note.scenario && note.scenario !== pane.scenario) return false;
      return noteRouteMatchesPane(note, pane, v);
    });
  }
  /* ---- carry-forward version-relevance model ----
   * A note is relevant to `verId` when it was:
   *   1. raised in `verId` (born here), or
   *   2. resolved in `verId` (Rule 2: shows the landed outcome on v3), or
   *   3. carried forward from an EARLIER version and still unresolved:
   *      open / deferred items carry forward to every later version, and a
   *      note reworked later (resolved in a version AFTER `verId`) was still
   *      relevant during `verId`. A note already settled in an earlier
   *      version is NOT relevant to later versions.
   *   4. a future version (born after `verId`) is never relevant.
   */
  function versionIndex(verId) {
    if (!verId) return -1;
    return VERSIONS.findIndex(v => v.id === verId);
  }
  function isRelevantToVersion(note, verId) {
    if (!note) return false;
    if (!verId) return true;
    // Rule 1: born here.
    if (note.version === verId) return true;
    // Rule 1b: any chat round of this note was authored in this version.
    if (Array.isArray(note.messages) && note.messages.some(m => m && m.version === verId)) return true;
    // Rule 2: resolved here (outcome of an earlier note landed in this version).
    if (note.status === 'resolved' && note.resolution && note.resolution.resolvedInVersion === verId) return true;
    const curIdx = versionIndex(verId);
    const bornIdx = versionIndex(note.version);
    const fixedVer = note.status === 'resolved' ? (note.resolution && note.resolution.resolvedInVersion ? note.resolution.resolvedInVersion : '') : '';
    const fixedIdx = fixedVer ? versionIndex(fixedVer) : -1;
    // Rule 3: carried forward from an earlier version.
    if (bornIdx >= 0 && curIdx >= 0 && bornIdx < curIdx) {
      if (note.status === 'open') return true;
      if (note.status === 'deferred') return true;
      if (note.status === 'resolved' && fixedIdx > curIdx) return true;
      return false;
    }
    // Rule 4: future version (or a version not in the registry).
    return false;
  }
  // A carried-forward note is one authored on an earlier version than the
  // active pane and still relevant to it.
  function isCarriedForward(note, activeVersion) {
    if (!note || !activeVersion || note.version === activeVersion) return false;
    const bornIdx = versionIndex(note.version);
    const curIdx = versionIndex(activeVersion);
    return bornIdx >= 0 && curIdx >= 0 && bornIdx < curIdx && isRelevantToVersion(note, activeVersion);
  }

  function syncMarkersForPane(pane) {
    if (!pane || !pane.ready || !pane.frameWin) return;
    const visible = !!prefsState.showMarkers;
    const readOnly = !paneIsLatest(pane);
    const strings = {
      hintClickEdit: readOnly ? t('historyReadOnlyHint') : t('markerHintEdit'),
      hintClickAdd: readOnly ? t('historyReadOnlyHint') : t('markerHintAdd'),
      moreFmt: t('markerMoreFmt'),
      resolvedInFmt: t('markerResolvedInFmt'),
      readOnlyHint: readOnly ? t('historyReadOnlyHint') : ''
    };
    // Relevance to this pane's version (NOT pins visibility): layout reporting
    // for `#onlyVisible` and the connectors must work even with pins OFF.
    const items = markerItemsForPane(pane).map((note, i) => ({
      id: note.id,
      index: i + 1,
      status: markerStatus(note.status),
      statusLabel: statusLabel(note.status),
      text: String((note.messages && note.messages[0] ? note.messages[0].text : note.text) || '').trim().slice(0, MARKER_TEXT_MAX),
      summary: note.resolution && note.resolution.summary ? String(note.resolution.summary).trim().slice(0, MARKER_TEXT_MAX) : '',
      resolvedInVersion: note.resolution && note.resolution.resolvedInVersion ? note.resolution.resolvedInVersion : null,
      exactIdOnly: note.version !== pane.version,
      anchor: {
        noteId: note.anchor?.noteId || null,
        tag: note.anchor?.tag || null,
        path: Array.isArray(note.anchor?.path) ? note.anchor.path : null
      },
      updatedAt: parseIso(note.updatedAt)
    }));
    sendToPane(pane, { type: 'markers', visible, items, strings, readOnly });
    if (hoveredNoteId) sendToPane(pane, { type: 'hoverNote', noteId: hoveredNoteId });
  }
  function syncMarkersAll() {
    for (const side of paneOrder()) syncMarkersForPane(PANES[side]);
  }

  /* ---- viewport / zoom selects ---- */
  function fillViewportSelect() {
    presetSelect.replaceChildren(...VIEWPORTS.map(v => makeOption(pickLabel(v), v.id)));
    presetSelect.value = prefsState.viewport;
    zoomSelect.replaceChildren(...ZOOMS.map(z => makeOption(z.id === 'fit' ? t('zoomFit') : z.label, z.id)));
    zoomSelect.value = prefsState.zoom;
  }
  presetSelect.addEventListener('change', () => {
    prefsState.viewport = presetSelect.value;
    prefsLoaded.viewport = prefsState.viewport;
    savePrefs();
    resizeAll();
    refreshCommands();
  });
  zoomSelect.addEventListener('change', () => {
    prefsState.zoom = zoomSelect.value;
    prefsLoaded.zoom = prefsState.zoom;
    savePrefs();
    resizeAll();
    refreshCommands();
  });

  /* ---- version / scenario / page controls (per-pane inline in .pane-head) ---- */
  const availableVersions = () => VERSIONS.filter(isVersionAvailable);
  function fillVersionSelect(select, value) {
    if (!select) return;
    const options = availableVersions();
    select.replaceChildren(...options.map(v => makeOption(versionOptionTitle(v), v.id)));
    if (options.some(v => v.id === value)) select.value = value;
    else if (options.length) select.value = options[0].id;
    const picked = options.find(v => v.id === select.value);
    select.title = picked ? versionOptionTitle(picked) : '';
  }
  // Each pane shows its OWN version, and only Pane B shows the sync button.
  function renderVersionControls() {
    const options = availableVersions();
    if (!options.length) {
      showUnavailable(t('noVersions'));
      compareToggle.hidden = true;
      swapBtn.hidden = true;
      if (compareLayoutBtn) compareLayoutBtn.hidden = true;
      for (const side of ['left', 'right']) {
        const pane = PANES[side];
        if (!pane) { const c = PANE_CTRL[side]; if (c) { c.versionSelect.disabled = true; c.scenarioSelect.disabled = true; c.sceneSelect.disabled = true; } continue; }
        pane.versionSelect.disabled = true; pane.scenarioSelect.disabled = true; pane.sceneSelect.disabled = true;
        if (pane.syncBtn) pane.syncBtn.hidden = true;
      }
      return;
    }
    hideUnavailable();
    compareToggle.hidden = options.length < 2;
    compareToggle.setAttribute('aria-pressed', String(!!prefsState.split));
    swapBtn.hidden = !prefsState.split;
    if (compareLayoutBtn) compareLayoutBtn.hidden = !prefsState.split;
    const leftPane = PANES.left;
    if (leftPane) {
      fillVersionSelect(leftPane.versionSelect, leftPane.version || prefsState.leftVersion);
      leftPane.versionSelect.disabled = false;
    }
    if (prefsState.split && PANES.right) {
      fillVersionSelect(PANES.right.versionSelect, PANES.right.version || prefsState.rightVersion);
      PANES.right.versionSelect.disabled = false;
      if (PANES.right.syncBtn) {
        PANES.right.syncBtn.hidden = false;
        PANES.right.syncBtn.setAttribute('aria-pressed', String(!!prefsState.sync));
      }
    } else if (PANES.right?.syncBtn) {
      PANES.right.syncBtn.hidden = true;
    }
  }

  /* ---- scenario / page controls ---- */
  // Panes currently in view: left, and right when Split Compare is ON.
  function scopePanes() {
    return paneOrder().map(side => PANES[side]).filter(p => p && p.version);
  }

  // Populate one pane's scenario <select> from THAT pane's version scenarios.
  function renderPaneScenarioSelect(pane) {
    const select = pane?.scenarioSelect;
    if (!select) return;
    const v = lookupVersion(pane.version);
    if (!v) { select.replaceChildren(); select.disabled = true; return; }
    const options = scenariosFor(v) || {};
    const entries = Object.entries(options);
    select.replaceChildren(...entries.map(([id, text]) => makeOption(String(text), id)));
    const current = pane.scenario;
    const picked = entries.find(([id]) => id === current);
    if (picked) { select.value = current; select.title = String(picked[1]); }
    else if (entries.length) { select.selectedIndex = 0; select.title = String(entries[0][1]); }
    select.disabled = !entries.length;
  }

  // Populate one pane's page <select> from THAT pane's version catalog, matching its lastState.
  function renderPaneSceneSelect(pane) {
    const select = pane?.sceneSelect;
    if (!select) return;
    const v = lookupVersion(pane.version);
    if (!v) { select.replaceChildren(); select.disabled = true; pane.sceneItems = []; return; }
    const items = versionPages(v);
    select.replaceChildren(...items.map((item, i) => {
      const opt = makeOption(item.label, String(i));
      opt.dataset.page = item.page;
      if (item.section) opt.dataset.section = item.section;
      return opt;
    }));
    const currentState = pane.lastState || pane.pendingRoute || null;
    const item = currentState ? matchRoute(currentState, v) : null;
    // versionPages() allocates fresh objects on every call: match by route key.
    const key = item ? routeKey(item) : '';
    const index = key ? items.findIndex(it => routeKey(it) === key) : -1;
    select.selectedIndex = index >= 0 ? index : (items.length ? 0 : -1);
    select.disabled = !items.length;
    select.dataset.version = pane.version || '';
    select.title = index >= 0 ? items[index].label : '';
    pane.sceneItems = items;
  }

  function renderScenarioSelect() { for (const side of paneOrder()) renderPaneScenarioSelect(PANES[side]); }
  function renderSceneSelect() { for (const side of paneOrder()) renderPaneSceneSelect(PANES[side]); }
  function renderRouteControls() {
    renderScenarioSelect();
    renderSceneSelect();
  }

  /* ---- route changes from the pane headers (and command palette) ---- */
  // `sourceSide` is the pane whose control the user changed. When Sync is ON a
  // change applies to both panes; when OFF it applies ONLY to that pane.
  function routePanesFor(sourceSide) {
    if (!prefsState.split) return [PANES.left].filter(Boolean);
    if (prefsState.sync) return [PANES.left, PANES.right].filter(Boolean);
    const src = (sourceSide && PANES[sourceSide]) || null;
    return src ? [src] : [];
  }

  function applyScenarioChange(scenarioId, sourceSide = null) {
    selectedNote = null;
    const targets = routePanesFor(sourceSide);
    for (const pane of targets) {
      const v = lookupVersion(pane.version);
      if (!v) continue;
      const options = scenariosFor(v) || {};
      if (!Object.hasOwn(options, scenarioId)) continue;
      session.lastScenario = scenarioId;
      if (pane.scenario !== scenarioId) loadPane(pane, v, { scenario: scenarioId, route: pane.lastState || null });
    }
    renderAll();
  }

  function applyPageChange(item, sourceSide = null) {
    if (!item) return;
    selectedNote = null;
    const targets = routePanesFor(sourceSide);
    for (const pane of targets) {
      const v = lookupVersion(pane.version);
      if (!v) continue;
      const resolved = findPage(versionPages(v), item, v);
      if (!resolved) continue;
      if (!pane.ready || !pane.frameWin) {
        // Demo not ready yet: queue and apply on the next 'ready' handshake.
        pane.pendingRoute = { page: resolved.page, section: resolved.section || '' };
        pane.lastState = { ...(pane.lastState || {}), page: resolved.page, section: resolved.section || '' };
        pane.lastRoute = JSON.stringify([resolved.page, resolved.section || '']);
        continue;
      }
      pane.navigation++;
      pane.lastRoute = JSON.stringify([resolved.page, resolved.section || '']);
      pane.lastState = { ...(pane.lastState || {}), page: resolved.page, section: resolved.section || '' };
      sendToPane(pane, { type: 'go', page: resolved.page, section: resolved.section || '', navigation: pane.navigation });
    }
    renderRouteControls();
  }

  function showUnavailable(text) { $('#unavailableText').textContent = text; $('#unavailable').hidden = false; }
  function hideUnavailable() { $('#unavailable').hidden = true; }

  /* ------------------------------------------------------------------ *
   * 10b. Demo Simulator (off-canvas mock controls) + 1-click capture
   * ------------------------------------------------------------------ */
  const PANE_CONTROL_MAX = 40;
  function sanitizePaneControls(raw) {
    const out = [];
    if (!Array.isArray(raw)) return out;
    const seen = new Set();
    for (const entry of raw) {
      if (out.length >= PANE_CONTROL_MAX) break;
      if (!entry || typeof entry !== 'object') continue;
      if (typeof entry.id !== 'string' || !entry.id || seen.has(entry.id)) continue;
      seen.add(entry.id);
      const kind = entry.kind === 'toggle' || entry.kind === 'select' ? entry.kind : 'action';
      const options = [];
      if (kind === 'select' && Array.isArray(entry.options)) {
        for (const opt of entry.options.slice(0, 40)) {
          if (!opt || typeof opt !== 'object') continue;
          if (typeof opt.value !== 'string') continue;
          options.push({ value: opt.value, label: typeof opt.label === 'string' ? opt.label : opt.value, labelEn: typeof opt.labelEn === 'string' ? opt.labelEn : '', labels: opt.labels && typeof opt.labels === 'object' ? opt.labels : {} });
        }
      }
      let value = null;
      if (kind === 'toggle') value = !!entry.value;
      else if (kind === 'select') {
        value = typeof entry.value === 'string' ? entry.value : '';
        if (!options.some(o => o.value === value)) value = options[0]?.value || value;
      }
      out.push({
        id: entry.id, kind,
        label: typeof entry.label === 'string' && entry.label ? entry.label : entry.id,
        labelEn: typeof entry.labelEn === 'string' ? entry.labelEn : '',
        labels: entry.labels && typeof entry.labels === 'object' ? entry.labels : {},
        group: typeof entry.group === 'string' ? entry.group : '',
        groupEn: typeof entry.groupEn === 'string' ? entry.groupEn : '',
        pages: Array.isArray(entry.pages) ? entry.pages.filter(p => typeof p === 'string') : [],
        value, options,
        tone: entry.tone === 'danger' || entry.tone === 'primary' ? entry.tone : 'default'
      });
    }
    return out;
  }
  function controlText(control, key) {
    // Localized descriptor text: `labels` map > zh-CN label / en labelEn.
    const labels = control.labels && typeof control.labels === 'object' ? control.labels : null;
    if (labels && typeof labels[LOCALE] === 'string' && labels[LOCALE]) return labels[LOCALE];
    if (LOCALE === 'zh-CN') return control[key] || control.label || control.id;
    return control[key === 'label' ? 'labelEn' : 'label'] || control.labelEn || control.label || control.id;
  }
  function optionText(opt) {
    const labels = opt.labels && typeof opt.labels === 'object' ? opt.labels : null;
    if (labels && typeof labels[LOCALE] === 'string' && labels[LOCALE]) return labels[LOCALE];
    if (LOCALE === 'zh-CN') return opt.label || opt.labelEn || opt.value;
    return opt.labelEn || opt.label || opt.value;
  }
  function controlGroupName(control) {
    if (!control.group) return '';
    if (control.groupEn && LOCALE !== 'zh-CN') return control.groupEn;
    return control.group;
  }
  function sanitizePageToken(value) {
    const raw = String(value || '').trim().toLowerCase();
    if (!raw) return '';
    const base = raw.split(/[/:]/)[0];
    return CONTROL_PAGE_MAP[base] || base;
  }
  function controlVisibleForPage(control, page) {
    if (!control.pages || !control.pages.length) return true;
    const want = sanitizePageToken(page);
    return !!want && control.pages.some(p => sanitizePageToken(p) === want);
  }
  function paneStateOf(pane) {
    return pane?.lastState && typeof pane.lastState === 'object' ? pane.lastState : { page: '', section: '' };
  }
  function controlsForPane(pane) {
    if (!pane) return [];
    const page = paneStateOf(pane).page;
    return (pane.controls || []).filter(c => controlVisibleForPage(c, page));
  }
  function activePaneRef() {
    return PANES[prefsState.split ? activePane : 'left'] || PANES.left || null;
  }
  function syncPaneControls(pane) {
    renderSimulator();
    renderControlsIfOpen();
    refreshCommands();
    if (pane === activePaneRef() && paletteEl.open) refreshPalette();
  }
  function renderSimulator() {
    if (!controlsPanel) return;
    const pane = activePaneRef();
    const list = controlsForPane(pane);
    const hasAnyControls = list.length > 0;
    if (controlsSyncNote) {
      const splitSync = !!(prefsState.split && prefsState.sync && hasAnyControls);
      controlsSyncNote.hidden = !splitSync;
      controlsSyncNote.textContent = splitSync ? t('controlsSyncNote') : '';
    }
    syncControlsDock();
    if (!controlsPanel.hidden) renderControlsList();
  }
  // Apply the docked simulator visibility + dock position (top | left | none).
  // The bar is always visible while the active Demo declares >= 1 control; it
  // hides completely (0px, data-sim-dock="none") when a Demo declares none.
  function syncControlsDock() {
    if (!controlsPanel) return;
    const pane = activePaneRef();
    const hasControls = !!(pane && controlsForPane(pane).length);
    const dockSide = prefsState.controlsDock === 'left' ? 'left' : 'top';
    const dock = hasControls ? dockSide : 'none';
    const visible = hasControls;
    const wasVisible = !controlsPanel.hidden;
    const changed = wasVisible !== visible || stageShell?.dataset.simDock !== dock;
    controlsPanel.hidden = !visible;
    if (stageShell) stageShell.dataset.simDock = dock;
    if (simDockTopBtn) simDockTopBtn.setAttribute('aria-pressed', String(dockSide === 'top'));
    if (simDockLeftBtn) simDockLeftBtn.setAttribute('aria-pressed', String(dockSide === 'left'));
    // Any visibility / dock change refits preview scaling + redraws the Bezier
    // connectors right away and again on the next frame once layout has settled.
    if (changed) scheduleDockResize();
    return changed;
  }
  function renderControlsIfOpen() {
    syncControlsDock();
    if (controlsPanel && !controlsPanel.hidden) renderControlsList();
  }
  function renderControlsList() {
    if (!controlsList) return;
    const pane = activePaneRef();
    const list = controlsForPane(pane);
    if (!list.length) {
      controlsList.replaceChildren();
      return;
    }
    const nodes = [];
    const groups = new Map();
    for (const c of list) {
      const name = controlGroupName(c);
      if (!groups.has(name)) groups.set(name, []);
      groups.get(name).push(c);
    }
    for (const [name, items] of groups) {
      const body = el('div', { class: 'controls-group-body' });
      if (name) nodes.push(el('div', { class: 'controls-group' }, el('div', { class: 'controls-group-label', text: name }), body));
      for (const c of items) body.append(renderControlRow(c, pane));
      if (!name) nodes.push(body);
    }
    controlsList.replaceChildren(...nodes);
  }
  function renderControlRow(c, pane) {
    const label = controlText(c, 'label');
    if (c.kind === 'action') {
      const cls = 'sim-ctrl sim-action' + (c.tone === 'danger' ? ' is-danger' : c.tone === 'primary' ? ' is-primary' : '');
      const btn = el('button', { class: cls, type: 'button', title: label, 'data-control-id': c.id, text: label });
      btn.addEventListener('click', () => executeControl(c.id, true, pane));
      return el('div', { class: 'controls-row' }, btn);
    }
    if (c.kind === 'toggle') {
      const btn = el('button', { class: 'sim-ctrl sim-toggle', type: 'button', 'data-control-id': c.id, 'aria-pressed': String(!!c.value) }, el('span', { text: label }));
      btn.addEventListener('click', () => executeControl(c.id, !c.value, pane));
      return el('div', { class: 'controls-row' }, btn);
    }
    const select = el('select', { class: 'sim-select', 'aria-label': label, 'data-control-id': c.id });
    for (const opt of c.options) select.append(makeOption(optionText(opt), opt.value));
    if (c.value) select.value = c.value;
    select.addEventListener('change', () => executeControl(c.id, select.value, pane));
    return el('div', { class: 'controls-row' }, el('span', { class: 'controls-row-label', text: label }), select);
  }
  // Send a simulator control to the active pane (and, with Split Compare +
  // Sync ON, to the sibling too when it declares the same control id).
  function executeControl(id, value, sourcePane) {
    const pane = sourcePane || activePaneRef();
    if (!pane) return;
    const targets = [pane];
    if (prefsState.split && prefsState.sync) {
      const sibling = PANES[pane.side === 'left' ? 'right' : 'left'];
      if (sibling && (sibling.controls || []).some(c => c.id === id)) targets.push(sibling);
    }
    for (const target of targets) {
      if (!target.frame) continue;
      const history = Array.isArray(target.controlHistory) ? target.controlHistory : (target.controlHistory = []);
      history.push({ id, value });
      if (history.length > 64) history.splice(0, history.length - 64);
      sendToPane(target, { type: 'runControl', id, value });
    }
  }
  // Relayout after a dock show/hide/position change so iframe fit-scaling and the
  // SVG Bezier connectors settle with zero drift (immediate + next frame).
  let dockResizeRaf = 0;
  function scheduleDockResize() {
    resizeAll();
    scheduleConnectors();
    if (dockResizeRaf) cancelAnimationFrame(dockResizeRaf);
    dockResizeRaf = requestAnimationFrame(() => {
      dockResizeRaf = 0;
      resizeAll();
      scheduleConnectors();
    });
  }
  // Switch the docked simulator between the top strip (default) and the left rail.
  function setControlsDock(dock) {
    const next = dock === 'left' ? 'left' : 'top';
    const prev = prefsState.controlsDock;
    prefsState.controlsDock = next;
    prefsLoaded.controlsDock = next;
    savePrefs();
    if (next !== prev) {
      syncControlsDock();
      if (controlsPanel && !controlsPanel.hidden) renderControlsList();
      scheduleDockResize();
    } else {
      syncControlsDock();
    }
  }

  /* ---- 1-click screenshot with 3 save destinations ---- */
  function captureTargetLabel(target) {
    return target === 'download' ? t('captureTargetDownload') : target === 'custom' ? t('captureTargetCustom') : t('captureTargetProject');
  }
  function updateCaptureUI() {
    if (!captureBtn) return;
    const target = simState.captureTarget;
    const destLabel = target === 'custom' ? `${t('captureTargetCustom')}${customCaptureDirHandle?.name ? ' · ' + customCaptureDirHandle.name : ''}` : captureTargetLabel(target);
    captureBtn.title = t('captureBtnTitle', { target: destLabel });
    captureTargetBtn?.setAttribute('aria-expanded', String(!!captureMenu && !captureMenu.hidden));
  }
  function renderCaptureMenu() {
    if (!captureMenu) return;
    const items = [];
    items.push(el('div', { class: 'capture-menu-label', text: t('captureMenuLabel') }));
    for (const target of CAPTURE_TARGETS) {
      const checked = simState.captureTarget === target;
      const label = target === 'custom' && customCaptureDirHandle ? `${t('captureTargetCustom')} · ${customCaptureDirHandle.name}` : captureTargetLabel(target);
      const btn = el('button', { class: 'capture-menu-item', type: 'button', role: 'menuitemradio', 'aria-checked': String(checked) },
        el('span', { class: 'cm-check', 'aria-hidden': 'true', text: checked ? '✓' : '' }),
        el('span', { class: 'cm-text', text: label }));
      btn.addEventListener('click', () => { setCaptureTarget(target); closeCaptureMenu(); });
      items.push(btn);
    }
    if (simState.captureTarget === 'custom' && customCaptureDirHandle) {
      const change = el('button', { class: 'capture-menu-item', type: 'button', role: 'menuitem' },
        el('span', { class: 'cm-check', 'aria-hidden': 'true' }),
        el('span', { class: 'cm-text', text: t('captureChangeFolder') }));
      change.addEventListener('click', () => { closeCaptureMenu(); customCaptureDirHandle = null; updateCaptureUI(); captureDemoScreenshot({ pickNewFolder: true }); });
      items.push(change);
    }
    if (simState.captureTarget === 'project' && syncMode !== 'server') {
      items.push(el('div', { class: 'capture-menu-label', text: t('captureNeedsServerShort') }));
    }
    captureMenu.replaceChildren(...items);
  }
  function openCaptureMenu() {
    if (!captureMenu) return;
    renderCaptureMenu();
    captureMenu.hidden = false;
    updateCaptureUI();
  }
  function closeCaptureMenu() {
    if (!captureMenu || captureMenu.hidden) return;
    captureMenu.hidden = true;
    updateCaptureUI();
  }
  function setCaptureTarget(target) {
    if (!CAPTURE_TARGETS.includes(target)) return;
    simState.captureTarget = target;
    prefsLoaded.captureTarget = target;
    savePrefs();
    updateCaptureUI();
    refreshCommands();
    if (target === 'custom' && !customCaptureDirHandle) {
      // Picker opens later from the capture click itself (user gesture).
      notify(t('toastCaptureTargetCustom'));
    }
  }
  function captureViewportSize(pane) {
    const vp = activeViewport();
    if (vp.width && vp.height) return { width: Math.round(vp.width), height: Math.round(vp.height) };
    return {
      width: Math.max(1, Math.round(pane?.frame?.clientWidth || window.innerWidth || 1)),
      height: Math.max(1, Math.round(pane?.frame?.clientHeight || window.innerHeight || 1))
    };
  }
  function requestCaptureContext(pane) {
    return new Promise(resolve => {
      if (!pane?.frame || !pane.ready) { resolve(null); return; }
      const requestId = 'cap-' + Date.now().toString(36) + '-' + Math.random().toString(36).slice(2, 8);
      let settled = false;
      const finish = (value) => {
        if (settled) return;
        settled = true;
        clearTimeout(timer);
        pane.captureWaiters.delete(requestId);
        resolve(value);
      };
      const timer = setTimeout(() => finish(null), 400);
      pane.captureWaiters.set(requestId, finish);
      sendToPane(pane, { type: 'getCaptureContext', requestId });
    });
  }
  function base64ToBlob(b64, type) {
    const bin = atob(b64);
    const bytes = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
    return new Blob([bytes], { type });
  }
  function triggerDownload(blob, filename) {
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = filename;
    a.style.display = 'none';
    document.body.append(a);
    a.click();
    a.remove();
    setTimeout(() => { try { URL.revokeObjectURL(url); } catch { /* ignore */ } }, 4000);
  }
  async function captureDemoScreenshot(options = {}) {
    if (captureBtn?.getAttribute('aria-busy') === 'true') return;
    const pane = activePaneRef();
    if (!pane || !pane.version) { notify(t('toastCaptureNoPane')); return; }
    const target = simState.captureTarget;
    // Custom folder: ask for directory permission right inside the click gesture.
    if (target === 'custom' && (options.pickNewFolder || !customCaptureDirHandle)) {
      if (typeof window.showDirectoryPicker !== 'function') {
        notify(t('toastCaptureCustomUnsupported'), true);
        simState.captureTarget = 'download';
        prefsLoaded.captureTarget = 'download';
        savePrefs();
        updateCaptureUI();
        refreshCommands();
        return;
      }
      try {
        const handle = await window.showDirectoryPicker({ mode: 'readwrite' });
        if (options.pickNewFolder && customCaptureDirHandle) {
          // Swapping the bound folder only: keep going with the new handle.
        }
        customCaptureDirHandle = handle;
        updateCaptureUI();
        if (options.pickNewFolder) return;
      } catch (error) {
        if (error?.name === 'AbortError') return;
        notify(t('toastCaptureDirFail'));
        return;
      }
    }
    if (syncMode !== 'server') {
      notify(t('toastCaptureNeedsServer'), true);
      return;
    }
    setCaptureBusy(true);
    try {
      const { width, height } = captureViewportSize(pane);
      const live = await requestCaptureContext(pane);
      const ctx = live || {
        state: pane.lastState || { page: '', section: '' },
        scroll: { x: 0, y: 0 }
      };
      const res = await fetch('/api/screenshot', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          version: pane.version,
          scenario: pane.scenario,
          state: ctx.state,
          scroll: ctx.scroll,
          controlHistory: Array.isArray(pane.controlHistory) ? pane.controlHistory : [],
          width, height,
          saveTo: target === 'project' ? 'project' : 'bytes'
        })
      });
      const body = await res.json().catch(() => ({}));
      if (!res.ok || !body.ok) {
        notify(body.error || t('toastCaptureFail'), true);
        return;
      }
      const filename = typeof body.filename === 'string' && body.filename ? body.filename : 'screenshot.png';
      if (target === 'project') {
        const rel = body.path ? String(body.path).replace(/\\/g, '/') : '_screenshots/' + filename;
        notify(t('toastCaptureSaved', { path: rel }));
        return;
      }
      if (typeof body.pngBase64 !== 'string' || !body.pngBase64) {
        notify(t('toastCaptureFail'), true);
        return;
      }
      const blob = base64ToBlob(body.pngBase64, 'image/png');
      if (target === 'download') {
        triggerDownload(blob, filename);
        notify(t('toastCaptureDownloaded', { name: filename }));
        return;
      }
      // custom directory
      if (!customCaptureDirHandle) {
        triggerDownload(blob, filename);
        notify(t('toastCaptureDownloaded', { name: filename }));
        return;
      }
      const fileHandle = await customCaptureDirHandle.getFileHandle(filename, { create: true });
      const writable = await fileHandle.createWritable();
      await writable.write(blob);
      await writable.close();
      notify(t('toastCaptureSavedFolder', { folder: customCaptureDirHandle.name || t('captureTargetCustom'), name: filename }));
    } catch (error) {
      notify(error?.message || t('toastCaptureFail'), true);
    } finally {
      setCaptureBusy(false);
    }
  }
  function setCaptureBusy(busy) {
    if (!captureBtn) return;
    captureBtn.disabled = !!busy;
    if (busy) captureBtn.setAttribute('aria-busy', 'true'); else captureBtn.removeAttribute('aria-busy');
  }
  function wireSimulator() {
    simDockTopBtn?.addEventListener('click', () => setControlsDock('top'));
    simDockLeftBtn?.addEventListener('click', () => setControlsDock('left'));
    captureBtn?.addEventListener('click', () => captureDemoScreenshot());
    captureTargetBtn?.addEventListener('click', (event) => {
      event.stopPropagation();
      if (captureMenu.hidden) openCaptureMenu(); else closeCaptureMenu();
    });
    // The simulator is a persistent always-visible docked panel (top or left):
    // clicking the Demo canvas or Notes drawer and pressing Esc never hide it.
    document.addEventListener('pointerdown', (event) => {
      const target = event.target instanceof Element ? event.target : null;
      if (!target) return;
      if (!captureMenu.hidden && !captureMenu.contains(target) && !captureTargetBtn?.contains(target)) closeCaptureMenu();
    }, true);
    // Escape closes only the capture menu popover.
    document.addEventListener('keydown', (event) => {
      if (event.key !== 'Escape') return;
      if (!captureMenu.hidden) { event.preventDefault(); event.stopPropagation(); closeCaptureMenu(); captureTargetBtn?.focus(); }
    }, true);
    window.addEventListener('resize', () => { closeCaptureMenu(); });
    updateCaptureUI();
  }

  /* ---- incoming messages ---- */
  function onPaneMessage(pane, msg) {
    // `state` messages MUST be navigation-scoped too: a pane can still be
    // flushing its pre-navigation state (e.g. the initial `state` of a pane
    // that just became ready while a queued route is in flight). Accepting
    // that stale state would overwrite pane.lastState and let syncSibling()
    // bounce the sibling pane back to the old route (split-compare race).
    if (msg.type !== 'ready' && msg.type !== 'annotate' && msg.type !== 'palette' && msg.type !== 'exitAnnotate' && msg.type !== 'selectMarker') {
      if (msg.navigation !== pane.navigation) return;
    }
    switch (msg.type) {
      case 'ready': {
        if (pane.ready) break;
        clearTimeout(pane.startupTimer);
        pane.ready = true;
        pane.status = 'ready';
        pane.root.dataset.ready = 'true';
        try { pane.frameWin = pane.frame?.contentWindow || null; } catch { pane.frameWin = null; }
        syncView(pane);
        // Per-pane settings: historical panes receive readOnly:true and annotateMode:false.
        sendToPane(pane, paneSettingsPayload(pane));
        renderPaneHead(pane);
        syncAnnotateReadOnly();
        const pending = pane.pendingNote;
        const canvas = pane.pendingCanvas;
        pane.pendingNote = null; pane.pendingCanvas = null;
        pane.controls = sanitizePaneControls(msg.controls);
        syncPaneControls(pane);
        // The bridge's ready handshake carries the frame's initial state. Adopt
        // it before any marker sync so route relevance (noteRouteMatchesPane)
        // is never evaluated against a null lastState on this generation.
        const readyState = sanitizeState(msg.state);
        if (readyState && typeof readyState.page === 'string') {
          pane.lastState = readyState;
          pane.lastRoute = JSON.stringify([readyState.page, readyState.section || '']);
        }
        const pendingRoute = pane.pendingRoute;
        pane.pendingRoute = null;
        pane.navigation++;
        if (pending) {
          // A pending note normally locates at the state the shell queued for
          // it (pendingCanvas.state, e.g. the resolved target state merged
          // with the note's custom interactive state); when an explicit route
          // was queued too, use that merged route state, then the pending
          // canvas state, and only finally the note's own raw state.
          const locateState = sanitizeState(pendingRoute)
            || sanitizeState(canvas?.state)
            || sanitizeState(pending.state)
            || { page: '', section: '' };
          pane.lastState = locateState;
          pane.lastRoute = JSON.stringify([locateState.page, locateState.section || '']);
          sendToPane(pane, { type: 'locate', state: locateState, anchor: pending.anchor || {}, navigation: pane.navigation });
        } else if (canvas) {
          pane.lastState = sanitizeState(canvas.state) || { page: '', section: '' };
          pane.lastRoute = JSON.stringify([pane.lastState.page, pane.lastState.section || '']);
          sendToPane(pane, { type: 'locate', state: canvas.state || { page: '', section: '' }, anchor: canvas.anchor || {}, navigation: pane.navigation });
        } else if (pendingRoute) {
          const targetState = sanitizeState(pendingRoute) || { page: '', section: '' };
          pane.lastState = targetState;
          pane.lastRoute = JSON.stringify([targetState.page, targetState.section || '']);
          sendToPane(pane, { type: 'go', page: targetState.page, section: targetState.section || '', navigation: pane.navigation });
        } else {
          pane.navigation--;
        }
        renderPaneHead(pane);
        renderRouteControls();
        syncMarkersForPane(pane);
        renderSimulator();
        renderControlsIfOpen();
        refreshCommands();
        if (managerEl.open) listVersions();
        break;
      }
      case 'state': {
        const state = sanitizeState(msg.state) || { page: '', section: '' };
        pane.lastState = state;
        pane.lastRoute = JSON.stringify([state.page, state.section || '']);
        // Keep this pane's page <select> in step with the demo's current route.
        renderPaneSceneSelect(pane);
        renderPaneHead(pane);
        syncMarkersForPane(pane);
        renderSimulator();
        renderControlsIfOpen();
        if (prefsState.sync && prefsState.split) syncSibling(pane, state);
        break;
      }
      case 'controls': {
        pane.controls = sanitizePaneControls(msg.controls);
        syncPaneControls(pane);
        renderSimulator();
        renderControlsIfOpen();
        refreshCommands();
        break;
      }
      case 'captureContext': {
        const requestId = typeof msg.requestId === 'string' ? msg.requestId : '';
        const waiter = requestId ? pane.captureWaiters.get(requestId) : null;
        if (waiter) {
          pane.captureWaiters.delete(requestId);
          waiter({
            state: sanitizeState(msg.state) || pane.lastState || { page: '', section: '' },
            scroll: {
              x: Number.isFinite(msg.scroll?.x) ? Math.round(msg.scroll.x) : 0,
              y: Number.isFinite(msg.scroll?.y) ? Math.round(msg.scroll.y) : 0
            }
          });
        }
        break;
      }
      case 'annotate': {
        if (editorEl.open || managerEl.open || paletteEl.open) break;
        if (!pane.version) break;
        // Historical (non-latest) versions are strictly read-only: never open
        // the add dialog for them.
        if (!isLatestVersion(pane.version)) { noteToastReadOnly(); break; }
        const anchor = normalizeAnchor(msg.anchor || {});
        const state = sanitizeState(msg.state) || { page: '', section: '' };
        if (!anchor || !state.page) { notify(t('toastStateUnregistered')); break; }
        const vp = activeViewport();
        const scenario = pane.scenario || '';
        const note = {
          id: 'note-' + Date.now().toString(36) + '-' + Math.random().toString(36).slice(2, 7),
          status: 'open', createdAt: nowIso(), updatedAt: nowIso(),
          version: pane.version, scenario,
          viewport: { preset: vp.id, width: vp.width === null ? null : vp.width, height: vp.height === null ? null : vp.height },
          scene: sceneOf({ version: pane.version, scenario, state }),
          state, anchor, text: '', resolution: null
        };
        openEditor(note, 'add');
        break;
      }
      case 'selectMarker': {
        // Sent by the bridge for (a) a corner-badge click without the annotate
        // gesture (openEditor:false) or (b) an annotate click on an element
        // that already carries `open` notes (openEditor:true, captureData).
        // Trigger-clicking an existing pin on a historical pane must NOT open
        // the Edit dialog: focus the note card in read-only mode + toast.
        if (msg.openEditor && !isLatestVersion(pane.version)) {
          const note = feedback.notes.find(n => n.id === msg.noteId);
          if (note) focusNoteFromMarker(pane, msg, note.id);
          noteToastReadOnly();
          break;
        }
        if (msg.openEditor) {
          if (editorEl.open || managerEl.open || paletteEl.open) break;
          const note = feedback.notes.find(n => n.id === msg.noteId);
          if (!note) break;
          activateDrawerForNote(note);
          openEditor(note, 'edit', { addAnother: msg.captureData || null });
        } else {
          focusNoteFromMarker(pane, msg, msg.noteId || (Array.isArray(msg.noteIds) ? msg.noteIds[0] : ''));
        }
        break;
      }
      case 'located': {
        if (Number.isFinite(msg.x) && Number.isFinite(msg.y) && pane.frame) {
          const rect = pane.frame.getBoundingClientRect();
          const stageRect = pane.stage.getBoundingClientRect();
          const px = rect.left - stageRect.left + msg.x * pane.scale;
          const py = rect.top - stageRect.top + msg.y * pane.scale;
          pane.stage.scrollTo(px - pane.stage.clientWidth / 2, py - pane.stage.clientHeight / 2);
        }
        if (msg.approximate) notify(t('toastApprox'));
        break;
      }
      case 'palette':
        openPalette();
        break;
      case 'markerLayout': {
        // Per-note visible rects inside this pane's iframe. Drives the
        // drawer's `#onlyVisible` filter and the curved SVG connectors.
        const layout = new Map();
        for (const entry of Array.isArray(msg.layout) ? msg.layout : []) {
          if (!entry || typeof entry.id !== 'string' || !entry.id) continue;
          const r = entry.rect && typeof entry.rect === 'object' ? entry.rect : null;
          const rect = r && Number.isFinite(r.left) && Number.isFinite(r.top) && Number.isFinite(r.right) && Number.isFinite(r.bottom)
            ? { left: r.left, top: r.top, right: r.right, bottom: r.bottom, width: Number.isFinite(r.width) ? r.width : r.right - r.left, height: Number.isFinite(r.height) ? r.height : r.bottom - r.top }
            : null;
          layout.set(entry.id, {
            inView: entry.inView === true && !!rect,
            rect,
            status: entry.status === 'resolved' || entry.status === 'deferred' ? entry.status : 'open'
          });
        }
        pane.markerLayout = layout;
        if (onlyVisibleInput.checked) {
          // Re-run the drawer list only when the set of in-view note ids changed.
          const ids = new Set();
          for (const side of paneOrder()) {
            const paneLayout = PANES[side]?.markerLayout;
            if (!paneLayout) continue;
            for (const [noteId, entry] of paneLayout) if (entry && entry.inView === true) ids.add(noteId);
          }
          const signature = Array.from(ids).sort().join('|');
          const changed = signature !== lastVisibleSignature;
          lastVisibleSignature = signature;
          if (changed && !drawerEl.hidden) renderNotes();
        }
        scheduleConnectors();
        break;
      }
      case 'exitAnnotate':
        if (prefsState.annotateMode) setAnnotateMode(false);
        focusActiveFrame();
        break;
      case 'error':
        notify(t('toastLocateFail'));
        break;
      default: break;
    }
  }

  window.addEventListener('message', event => {
    const msg = event.data;
    if (!msg || msg.channel !== CHANNEL) return;
    if (ORIGIN !== '*' && event.origin !== ORIGIN) return;
    for (const side of ['left', 'right']) {
      const pane = PANES[side];
      if (pane && pane.frame && event.source === pane.frame.contentWindow) {
        onPaneMessage(pane, msg);
        return;
      }
    }
  });

  /* ---- split compare sync (re-entrancy guarded) ---- */
  function syncSibling(source, state) {
    if (Date.now() < stateSyncLock) return;
    const otherSide = source.side === 'left' ? 'right' : 'left';
    const other = PANES[otherSide];
    if (!other?.ready || !other.frameWin || other.ready === false) return;
    const targetVersion = lookupVersion(other.version);
    if (!targetVersion) return;
    const item = matchRoute(state, targetVersion);
    if (!item) return;
    const route = JSON.stringify([item.page, item.section || '']);
    if (other.lastRoute === route) return;
    stateSyncLock = Date.now() + 160;
    other.lastRoute = route;
    other.lastState = { ...(state || {}), page: item.page, section: item.section || '' };
    other.navigation++;
    sendToPane(other, { type: 'go', page: item.page, section: item.section || '', navigation: other.navigation });
  }


  /* ------------------------------------------------------------------ *
   * 12. Notes drawer: filters, cards, status machine, jump-back
   * ------------------------------------------------------------------ */
  let filter = 'all';
  let draft = null;
  let editorStatusChoice = 'open';

  // v1.2.0: the Notes panel is ALWAYS visible (no top-right toggle, no close
  // button). setDrawer() stays safe for legacy callers: it re-shows the panel
  // when hidden and never hides it.
  function setDrawer(open) {
    void open;
    prefsState.notesOpen = true;
    if (drawerEl.hidden) drawerEl.hidden = false;
    renderNotes();
    scheduleConnectors();
  }

  function passStatus(note) {
    if (filter === 'all') return true;
    return note.status === filter;
  }
  function passVersion(note) {
    if (!onlyCurrentInput.checked) return true;
    return paneOrder().some(side => isRelevantToVersion(note, PANES[side]?.version));
  }
  function passVisible(note) {
    if (!onlyVisibleInput.checked) return true;
    return paneOrder().some(side => PANES[side]?.markerLayout?.get(note.id)?.inView === true);
  }
  function filteredNotes() {
    return feedback.notes.filter(n => passStatus(n) && passVersion(n) && passVisible(n));
  }
  function countByStatus() {
    // Drawer chip counts follow the active version scope (and #onlyVisible)
    // so they always agree with the note cards the filters can show.
    const scoped = feedback.notes.filter(n => passVersion(n) && passVisible(n));
    const counts = { all: scoped.length, open: 0, resolved: 0, deferred: 0 };
    for (const n of scoped) counts[n.status] = (counts[n.status] || 0) + 1;
    return counts;
  }

  function renderCounts() {
    const counts = countByStatus();
    const open = counts.open;
    const total = counts.all;
    if (total === 0) {
      notesCount.className = 'count has-none';
      notesCount.textContent = '0';
      notesCount.title = t('notes');
    } else if (open === total) {
      notesCount.className = 'count';
      notesCount.textContent = String(total);
      notesCount.title = `${t('notes')} · ${t('filterOpen')} ${open}`;
    } else {
      notesCount.className = 'count';
      notesCount.innerHTML = '';
      notesCount.append(document.createTextNode(`${open} / ${total}`));
      notesCount.title = `${t('notes')} · ${t('filterOpen')} ${open} / ${total}`;
    }
    for (const node of $$('#filters [data-count]')) {
      const key = node.dataset.count;
      if (counts[key] !== undefined) node.textContent = String(counts[key]);
    }
    for (const chip of $$('#filters .chip')) {
      chip.setAttribute('aria-selected', String(chip.dataset.filter === filter));
    }
  }

  function noteBlocked(note) {
    const v = lookupVersion(note.version);
    if (!v || missing.has(note.version)) return t('missing');
    if (hidden.has(note.version)) return t('hidden');
    const scenarios = scenariosFor(v) || {};
    if (note.scenario && !Object.hasOwn(scenarios, note.scenario)) return t('missing');
    return '';
  }

  // Location line for a note card: "<scenario · page>" plus the target
  // element's name ("… · 新建任务"). The element name is trimmed/truncated so a
  // long button label can't blow up the line, and never duplicated if the
  // stored `scene` already carries it.
  function noteLocationText(note) {
    const base = String(note?.scene || '').trim();
    let target = String(note?.anchor?.noteLabel || note?.anchor?.textSnippet || note?.anchor?.noteId || '').trim().replace(/\s+/g, ' ');
    if (target.length > 40) target = target.slice(0, 39).trimEnd() + '…';
    if (!target) return base;
    if (!base) return target;
    if (base === target || base.includes(target)) return base;
    return `${base} · ${target}`;
  }

  function chipNodes(note) {
    const nodes = [];
    const v = lookupVersion(note.version);
    const scenarios = scenariosFor(v) || {};
    const scenarioName = Object.hasOwn(scenarios, note.scenario) ? scenarios[note.scenario] : note.scenario;
    const sceneName = sceneOf(note);
    if (scenarioName) nodes.push(el('span', { class: 'note-scene' }, el('span', { text: scenarioName + ' · ' }), el('span', { text: sceneName })));
    return nodes;
  }

  // A resolved note whose resolving version is available points "forward" to
  // that version and pairs it with the version just before it (v12 vs v11) —
  // never back to an older `note.version`. Returns null for the fallback path.
  function resolvedJumpTarget(note) {
    if (!note || note.status !== 'resolved') return null;
    const resId = note.resolution?.resolvedInVersion;
    if (!resId) return null;
    const resVer = lookupVersion(resId);
    if (!resVer || !isVersionAvailable(resVer)) return null;
    const prevVer = previousVersionOf(resVer.id);
    return { resVer, prevVer, state: resolvedTargetStateFor(note) };
  }

  // Is a resolved note's target on a different route than where it was raised?
  function resolvedMovedPage(note, resVer) {
    const resState = note?.resolution?.resolvedState;
    if (!resState || !note?.state) return '';
    const a = matchRoute(note.state, resVer) || note.state;
    const b = matchRoute(resState, resVer) || resState;
    if (!a || !b) return '';
    if (sameRoute(a, b)) return '';
    return routeLabelFor(resState, resVer);
  }

  function buildResolutionCallout(note, card) {
    if (!note.resolution || (note.status !== 'resolved' && note.status !== 'deferred')) return null;
    const isDeferred = note.status === 'deferred';
    // The resolution summary is typically already rendered as a chat round in
    // .note-thread. When an identical message exists there, collapse this block
    // into a compact metadata/navigation action bar instead of duplicating it.
    const summary = String(note.resolution.summary == null ? '' : note.resolution.summary).trim();
    const duplicateSummary = !!summary && noteMessages(note).some(msg => String(msg.text == null ? '' : msg.text).trim() === summary);
    const resId = note.resolution.resolvedInVersion;
    const target = resId ? resolvedJumpTarget(note) : null;
    const movedLabel = resId && target ? resolvedMovedPage(note, target.resVer) : '';
    // A deferred note without a summary has nothing to explain (the card header
    // already shows the 暂缓 badge): omit the empty box unless a resolving
    // version/jump applies.
    if (isDeferred && !summary && !resId) return null;
    const compact = duplicateSummary || !summary || isDeferred;
    const wrap = el('div', { class: 'resolution-callout' + (isDeferred ? ' deferred-view' : '') + (compact ? ' is-compact' : '') });
    const head = el('div', { class: 'res-head' });
    head.append(el('span', { text: '✓ ' + t('resolutionTitle') }));
    head.append(el('span', { class: 'res-by', text: note.resolution.by === 'agent' ? t('byAgent') : t('byUser') }));
    wrap.append(head);
    if (summary && !duplicateSummary && !isDeferred) wrap.append(el('div', { class: 'res-summary', text: note.resolution.summary }));
    if (resId) {
      const resVer = lookupVersion(resId);
      // Static version pill: "解决于 v12".
      wrap.append(el('div', { class: 'res-ver-row' },
        el('span', { class: 'res-ver-tag', title: resVer ? versionTitle(resVer) : resId }, `${t('resolvedIn')} `, el('b', { text: resId }))
      ));
      if (movedLabel) {
        wrap.append(el('div', { class: 'res-moved-row' },
          el('span', { class: 'res-moved-tag', title: t('resMoved', { v: resId, page: movedLabel }) }, t('resMoved', { v: resId, page: movedLabel }))
        ));
      }
      const actions = el('div', { class: 'res-actions' });
      if (target && target.prevVer) {
        const prevId = target.prevVer.id;
        const viewBtn = el('button', {
          type: 'button', class: 'res-jump res-prev',
          dataset: { targetVersion: prevId },
          title: t('resView', { v: prevId }),
          text: t('resView', { v: prevId })
        });
        viewBtn.addEventListener('click', (e) => {
          e.stopPropagation();
          jumpToVersion(note, prevId);
        });
        const cmpBtn = el('button', {
          type: 'button', class: 'res-jump res-compare',
          dataset: { resVersion: resId, prevVersion: prevId },
          title: t('resCompare', { a: prevId, b: resId }),
          text: t('resCompare', { a: prevId, b: resId })
        });
        cmpBtn.addEventListener('click', (e) => {
          e.stopPropagation();
          compareResolvedNote(note, resId, prevId);
        });
        actions.append(viewBtn, cmpBtn);
      } else {
        // No previous version (e.g. v1, hidden, or missing): keep a single jump.
        const jumpBtn = el('button', { type: 'button', class: 'res-jump res-prev', dataset: { targetVersion: resId }, title: t('jump'), text: `${t('resolvedIn')} ${resId}` });
        jumpBtn.addEventListener('click', (e) => {
          e.stopPropagation();
          jumpToVersion(note, resId);
        });
        actions.append(jumpBtn);
      }
      wrap.append(actions);
    }
    // stop clicks inside the callout from triggering the card jump button
    wrap.addEventListener('click', e => e.stopPropagation());
    return wrap;
  }

  /* ---- card / editor inline UI state (survives re-render) ---- */
  let replyDraftNoteId = null;        // note whose inline reply composer is open
  let messageEditing = null;          // { noteId, msgId } when a round is being edited inline
  let editorFocusRoundId = null;      // round highlighted in the editor dialog history
  let editorEditingRoundId = null;    // round being edited from the editor dialog
  let editorDeleteRoundId = null;     // round awaiting delete confirmation inside the editor

  // True when the drawer/canvas accepts mutations: at least one active visible
  // pane shows the latest version (single latest pane, or split with latest pane).
  function isDrawerInteractive() {
    return paneOrder().some(side => paneIsLatest(PANES[side]));
  }
  // Guard used by every drawer/editor mutation path.
  function ensureInteractive() {
    if (isDrawerInteractive()) return true;
    noteToastReadOnly();
    return false;
  }

  /* ---- chat-round mutations (all guarded by isDrawerInteractive) ---- */
  // Append a new user round in the latest version. By default (inline card
  // Reply) replying to a resolved or deferred note reopens it
  // (statusChange:'open'), clears `resolution` and keeps every prior round —
  // including agent resolutions — intact. `reopen:false` appends a plain user
  // round and leaves the note's status + resolution alone (the Editor's
  // unchanged-status save); see `appendUserRoundKeepingStatus`.
  function appendUserMessage(note, text, { reopen = true } = {}) {
    const value = String(text == null ? '' : text).trim();
    if (!value) return null;
    const latestId = latestVersionId();
    const now = nowIso();
    const msgs = noteMessages(note);
    const msg = { id: nextMessageId(note), author: 'user', version: latestId, text: value.slice(0, NOTE_MAX), createdAt: now, updatedAt: now };
    const wasSettled = note.status === 'resolved' || note.status === 'deferred';
    if (wasSettled && reopen) { msg.statusChange = 'open'; note.status = 'open'; }
    msgs.push(msg);
    syncNoteLegacyFields(note);
    note.updatedAt = now;
    return msg;
  }
  // Append ONE plain user round (no statusChange, status untouched) to a
  // settled note whose status the user chose to keep unchanged in the Editor.
  // `resolution` stays authoritative and is updated in place: `summary` takes
  // the text (truncated to RES_MAX), `resolvedInVersion` follows the picker for
  // `resolved` (unchanged/null for `deferred`), `resolvedState` is preserved
  // only when `resolvedInVersion` did not move, `resolvedAt`/`by` reflect this
  // edit.
  function appendUserRoundKeepingStatus(note, text, resolvedIn = null) {
    if (note.status !== 'resolved' && note.status !== 'deferred') return null;
    const msg = appendUserMessage(note, text, { reopen: false });
    if (!msg) return null;
    const prevRes = note.resolution || {};
    const prevResolvedIn = note.status === 'resolved' ? (prevRes.resolvedInVersion || null) : null;
    const nextResolvedIn = note.status === 'resolved'
      ? (typeof resolvedIn === 'string' && resolvedIn ? resolvedIn.slice(0, 80) : prevResolvedIn)
      : null;
    const out = {
      summary: msg.text.slice(0, RES_MAX),
      resolvedInVersion: nextResolvedIn,
      resolvedAt: nowIso(),
      by: 'user'
    };
    if (note.status === 'resolved' && prevRes.resolvedState && typeof prevRes.resolvedState === 'object' && prevResolvedIn === nextResolvedIn) {
      const st = sanitizeState(prevRes.resolvedState);
      if (st) out.resolvedState = st;
    }
    note.resolution = normalizeResolution(out);
    note.updatedAt = msg.createdAt;
    syncNoteLegacyFields(note);
    return msg;
  }
  // Change a note's status: appends a status-tagged user round when the note
  // already has rounds in the latest version, keeping the whole history.
  function changeNoteStatus(note, status, { summary = null, resolvedIn = null } = {}) {
    if (!note || !STATUS_SET.has(status)) return false;
    const summaryText = String(summary == null ? '' : summary).trim().slice(0, RES_MAX);
    const prev = note.resolution || null;
    const prevResolvedIn = status === 'resolved' ? ((prev && prev.resolvedInVersion) || null) : null;
    const nextResolvedIn = status === 'resolved'
      ? (typeof resolvedIn === 'string' && resolvedIn ? resolvedIn.slice(0, 80) : null)
      : null;
    const statusChanged = note.status !== status;
    const resolvedInChanged = status === 'resolved' && nextResolvedIn !== prevResolvedIn;
    // No-op when neither status nor (for resolved) the resolving version moves.
    if (!statusChanged && !resolvedInChanged) return false;
    const latestId = latestVersionId();
    const now = nowIso();
    const nextStatus = status;
    const msgs = noteMessages(note);
    // A status-tagged round is appended ONLY when the caller supplied real
    // summary text. Status-only transitions (card status buttons, an empty
    // Editor submit, CLI `resolve` without --summary) never fabricate a
    // placeholder round; the state lives on note.status / note.resolution.
    if (summaryText) {
      const tagged = {
        id: nextMessageId(note),
        author: 'user', version: latestId,
        text: summaryText, createdAt: now, updatedAt: now,
        statusChange: nextStatus
      };
      msgs.push(tagged);
    }
    note.status = nextStatus;
    note.updatedAt = now;
    // Maintain the legacy resolution object.
    if (nextStatus === 'resolved' || nextStatus === 'deferred') {
      const prevRes = prev || {};
      const resIn = nextStatus === 'deferred' ? null : (nextResolvedIn || (statusChanged ? (prevRes.resolvedInVersion || latestId) : null));
      const out = {
        summary: (summaryText || (prevRes.summary || '')).slice(0, RES_MAX),
        resolvedInVersion: resIn,
        resolvedAt: now,
        by: 'user'
      };
      if (nextStatus === 'resolved' && prevRes.resolvedState && typeof prevRes.resolvedState === 'object' && prevRes.resolvedInVersion === resIn) {
        const st = sanitizeState(prevRes.resolvedState);
        if (st) out.resolvedState = st;
      }
      note.resolution = normalizeResolution(out);
    } else {
      note.resolution = null;
    }
    // In re-open case, legacy fields: text stays messages[0].
    note.text = (msgs[0] && msgs[0].text) || note.text || '';
    return true;
  }
  function afterNoteMutation(note, message) {
    if (selectedNote && selectedNote.id !== note?.id) selectedNote = note;
    else if (note) selectedNote = note;
    saveLocalFeedback();
    renderAll();
    schedulePersist();
    if (message) notify(message);
  }
  function editNoteMessage(note, msgId, text) {
    const value = String(text == null ? '' : text).trim();
    if (!value) return false;
    const msg = noteMessages(note).find(m => m.id === msgId);
    if (!msg) return false;
    if (msg.text === value) return false;
    msg.text = value.slice(0, NOTE_MAX);
    msg.updatedAt = nowIso();
    note.updatedAt = msg.updatedAt;
    syncNoteLegacyFields(note);
    return true;
  }
  function deleteNoteMessage(note, msgId) {
    const msgs = noteMessages(note);
    const index = msgs.findIndex(m => m.id === msgId);
    if (index < 0) return false;
    const [removed] = msgs.splice(index, 1);
    if (!msgs.length) {
      // The round was the note's only content: delete the note itself.
      feedback.notes = feedback.notes.filter(n => n.id !== note.id);
      if (selectedNote && selectedNote.id === note.id) selectedNote = null;
      return true;
    }
    // Recompute updatedAt from the latest remaining round.
    const latest = msgs.reduce((acc, m) => Math.max(acc, parseIso(m.updatedAt || m.createdAt)), 0);
    note.updatedAt = latest ? new Date(latest).toISOString() : nowIso();
    syncNoteLegacyFields(note);
    // A status tagged on the removed round no longer applies: derive status
    // from the newest remaining statusChange (or fall back to 'open').
    if (removed.statusChange && removed.statusChange === note.status) {
      const prevTagged = [...msgs].reverse().find(m => m.statusChange);
      note.status = prevTagged ? prevTagged.statusChange : 'open';
      syncNoteLegacyFields(note);
    }
    return true;
  }

  function buildNoteMessage(note, msg, index) {
    const isAgent = msg.author === 'agent';
    const ver = messageVersion(note, msg);
    const editable = messageEditable(note, msg);
    const wrap = el('div', { class: 'note-msg ' + (isAgent ? 'is-agent' : 'is-user'), dataset: { msgId: msg.id, author: isAgent ? 'agent' : 'user', version: ver || '' } });
    const meta = el('div', { class: 'note-msg-meta' });
    meta.append(el('span', { class: 'note-msg-role', text: isAgent ? t('threadBadgeAgent') : t('threadBadgeUser') }));
    if (ver) meta.append(el('span', { class: 'note-msg-ver', text: ver, title: (lookupVersion(ver) ? versionTitle(lookupVersion(ver)) : ver) + (isLatestVersion(ver) ? ' · ' + t('latestVersionTag') : '') }));
    if (msg.statusChange) meta.append(el('span', { class: 'note-msg-status sc-' + msg.statusChange, text: statusChangeLabel(msg.statusChange), title: t('editorRoundStatus') }));
    meta.append(el('span', { class: 'note-msg-time', text: messageDisplayTime(msg, note) }));
    if (editable) {
      const tools = el('span', { class: 'note-msg-tools' });
      const editBtn = el('button', { type: 'button', class: 'msg-btn msg-edit', title: t('editRoundTitle'), text: t('messageEdit') });
      editBtn.addEventListener('click', (e) => { e.stopPropagation(); e.preventDefault(); messageEditing = { noteId: note.id, msgId: msg.id }; replyDraftNoteId = null; renderNotes(); });
      const delBtn = el('button', { type: 'button', class: 'msg-btn msg-del', title: t('deleteRound'), text: t('messageDelete') });
      delBtn.addEventListener('click', (e) => {
        e.stopPropagation(); e.preventDefault();
        if (!noteMessages(note).some(m => m.id === msg.id)) return;
        deleteNoteMessage(note, msg.id);
        afterNoteMutation(note, t('messageDeleted'));
      });
      tools.append(editBtn, delBtn);
      meta.append(tools);
    }
    wrap.append(meta);
    const editing = messageEditing && messageEditing.noteId === note.id && messageEditing.msgId === msg.id;
    if (editing) {
      const ta = el('textarea', { class: 'msg-edit-input', rows: '3', maxlength: String(NOTE_MAX), title: t('editRoundTitle') });
      ta.value = msg.text;
      const bar = el('div', { class: 'note-reply-actions' });
      const err = el('span', { class: 'note-reply-err', role: 'alert' });
      const save = el('button', { type: 'button', class: 'btn primary note-reply-send', text: t('save') });
      const cancel = el('button', { type: 'button', class: 'btn note-reply-cancel', text: t('cancel') });
      const commit = () => {
        const value = ta.value.trim();
        if (!value) { err.textContent = t('messageEmpty'); ta.focus(); return; }
        const changed = editNoteMessage(note, msg.id, value);
        messageEditing = null;
        if (changed) afterNoteMutation(note, t('messageSaved'));
        else renderNotes();
      };
      save.addEventListener('click', (e) => { e.stopPropagation(); commit(); });
      cancel.addEventListener('click', (e) => { e.stopPropagation(); messageEditing = null; renderNotes(); });
      ta.addEventListener('keydown', (e) => {
        if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); messageEditing = null; renderNotes(); }
        else if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); commit(); }
      });
      ta.addEventListener('click', (e) => e.stopPropagation());
      bar.append(err, cancel, save);
      wrap.append(ta, bar);
      setTimeout(() => { try { ta.focus(); ta.select(); } catch { /* ignore */ } }, 0);
    } else {
      wrap.append(el('div', { class: 'note-msg-text', text: msg.text }));
    }
    void index;
    return wrap;
  }

  function renderNotes() {
    const list = filteredNotes();
    const counts = countByStatus();
    renderCounts();
    const empty = $('#empty');
    const listEl = $('#notes');
    if (!feedback.notes.length) {
      empty.hidden = false;
      empty.innerHTML = '';
      empty.append(document.createTextNode(t('notesToggleTitle')));
      listEl.replaceChildren();
      scheduleConnectors();
      return;
    }
    if (!list.length) {
      empty.hidden = false;
      empty.textContent = t('searchEmpty');
      listEl.replaceChildren();
      scheduleConnectors();
      return;
    }
    empty.hidden = true;
    const activeVersion = PANES.left?.version || null;
    const interactive = isDrawerInteractive();
    const latestId = latestVersionId();
    const cards = list.map(note => {
      const card = el('li', { class: 'note' + (note === selectedNote ? ' current' : '') + (note.id === focusedNoteId ? ' note-focused' : '') + (interactive ? '' : ' is-readonly'), dataset: { noteId: note.id, status: note.status, interactive: interactive ? 'true' : 'false' } });
      const top = el('div', { class: 'note-top' });
      const pill = el('button', { type: 'button', class: 'status-pill ' + note.status, title: interactive ? t('editorStatus') : t('historyReadOnlyHint'), text: statusLabel(note.status), disabled: !interactive ? '' : null, 'aria-disabled': interactive ? 'false' : 'true' });
      pill.addEventListener('click', (e) => {
        e.stopPropagation();
        if (!isDrawerInteractive()) { noteToastReadOnly(); return; }
        cycleStatus(note);
      });
      top.append(pill);
      // A note authored on an earlier version that still applies here (or is
      // reworked later) shows a crisp "from vN" carry-forward badge.
      const carried = isCarriedForward(note, activeVersion);
      const versionBadge = el('span', {
        class: 'note-version' + (carried ? ' carried' : ''),
        title: carried ? t('carriedFromVersion', { v: note.version }) : note.version,
        dataset: carried ? { carriedFrom: note.version } : {},
        text: carried ? t('carriedFromVersion', { v: note.version }) : note.version
      });
      top.append(versionBadge);
      top.append(el('span', { class: 'note-time', text: formatTimestamp(note.updatedAt) }));
      card.append(top);
      const locationText = noteLocationText(note);
      if (locationText) card.append(el('div', { class: 'note-scene', text: locationText }));
      // The jump hit-area wraps the message thread (kept as a div, not a
      // <button>, so per-message Edit/Delete buttons are never nested).
      const jump = el('div', { class: 'note-jump', role: 'button', tabindex: '0', title: t('jump') });
      const doJump = () => {
        const target = resolvedJumpTarget(note);
        if (target) jumpToResolvedNote(note, target);
        else jumpToNote(note);
      };
      jump.addEventListener('click', (e) => {
        if (e.target instanceof Element && e.target.closest('button, textarea, input, select, a')) return;
        doJump();
      });
      jump.addEventListener('keydown', (e) => {
        if (e.key !== 'Enter' && e.key !== ' ') return;
        if (e.target !== jump) return;
        e.preventDefault();
        doJump();
      });
      // Chat-style thread: every round chronologically as its own message block.
      const thread = el('div', { class: 'note-thread' });
      const msgs = noteMessages(note);
      msgs.forEach((msg, i) => thread.append(buildNoteMessage(note, msg, i)));
      jump.append(thread);
      jump.setAttribute('aria-current', String(note === selectedNote));
      card.append(jump);
      const res = buildResolutionCallout(note, card);
      if (res) card.append(res);
      // ---- card actions: ONLY when a latest-version pane is on screen ----
      if (interactive) {
        const actions = el('div', { class: 'note-actions' });
        const switcher = el('div', { class: 'status-switcher' });
        for (const s of ['open', 'resolved', 'deferred']) {
          const seg = el('button', { type: 'button', class: 'seg', dataset: { status: s }, 'aria-pressed': String(note.status === s), title: statusLabel(s), text: statusLabel(s) });
          seg.addEventListener('click', (e) => { e.stopPropagation(); setStatus(note, s); });
          switcher.append(seg);
        }
        actions.append(switcher);
        const replyBtn = el('button', { type: 'button', class: 'btn note-btn-reply', dataset: { action: 'reply' }, 'aria-expanded': String(replyDraftNoteId === note.id), title: t('editorReplyToNote'), text: t('reply') });
        replyBtn.addEventListener('click', (e) => {
          e.stopPropagation();
          if (!isDrawerInteractive()) { noteToastReadOnly(); return; }
          messageEditing = null;
          replyDraftNoteId = replyDraftNoteId === note.id ? null : note.id;
          renderNotes();
          if (replyDraftNoteId === note.id) {
            const box = $('#notes .note[data-note-id="' + CSS.escape(note.id) + '"] .note-reply-input');
            if (box) { try { box.focus(); box.scrollIntoView({ block: 'nearest' }); } catch { /* ignore */ } }
          }
        });
        actions.append(replyBtn);
        const editBtn = el('button', { type: 'button', class: 'btn note-btn-edit', text: t('edit') });
        editBtn.addEventListener('click', (e) => { e.stopPropagation(); openEditor(note, 'edit'); });
        actions.append(editBtn);
        if (canDeleteWholeNote(note)) {
          const delBtn = el('button', { type: 'button', class: 'btn note-btn-del', text: t('del') });
          delBtn.addEventListener('click', (e) => { e.stopPropagation(); openEditor(note, 'delete'); });
          actions.append(delBtn);
        }
        card.append(actions);
        // Inline reply composer: appends a new latest-version round only.
        if (replyDraftNoteId === note.id) {
          const box = el('div', { class: 'note-reply-box' });
          const ta = el('textarea', { class: 'note-reply-input', rows: '2', maxlength: String(NOTE_MAX), placeholder: t('replyPlaceholder'), 'aria-label': t('reply') });
          const err = el('span', { class: 'note-reply-err', role: 'alert' });
          const bar = el('div', { class: 'note-reply-actions' });
          const send = el('button', { type: 'button', class: 'btn primary note-reply-send', text: t('send') });
          const cancel = el('button', { type: 'button', class: 'btn note-reply-cancel', text: t('cancel') });
          const commit = () => {
            if (!isDrawerInteractive()) { noteToastReadOnly(); return; }
            const value = ta.value.trim();
            if (!value) { err.textContent = t('messageEmpty'); ta.focus(); return; }
            const before = note.status;
            const msg = appendUserMessage(note, value);
            if (!msg) return;
            replyDraftNoteId = null;
            afterNoteMutation(note, before === 'open' ? t('messageSaved') : t('noteReopened'));
          };
          send.addEventListener('click', (e) => { e.stopPropagation(); commit(); });
          cancel.addEventListener('click', (e) => { e.stopPropagation(); replyDraftNoteId = null; renderNotes(); });
          ta.addEventListener('keydown', (e) => {
            if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); replyDraftNoteId = null; renderNotes(); }
            else if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); commit(); }
          });
          ta.addEventListener('click', (e) => e.stopPropagation());
          bar.append(err, cancel, send);
          box.append(ta, bar);
          card.append(box);
        }
      }
      // Hover / focus a card to spotlight its connector curve (and dim the rest).
      card.addEventListener('mouseenter', () => setHoveredNote(note.id));
      card.addEventListener('mouseleave', () => { if (hoveredNoteId === note.id) setHoveredNote(null); });
      card.addEventListener('focusin', () => { hoveredFocusNote = note.id; scheduleConnectors(); });
      card.addEventListener('focusout', (e) => {
        if (e.relatedTarget && card.contains(e.relatedTarget)) return;
        if (hoveredFocusNote === note.id) { hoveredFocusNote = null; scheduleConnectors(); }
      });
      void latestId;
      return card;
    });
    listEl.replaceChildren(...cards);
    // Keep the connector layer in sync (also after card re-renders that keep
    // the same hovered note mounted).
    scheduleConnectors();
  }

  /* ---- canvas marker -> notes drawer focus ---- */
  let focusedNoteId = null;
  let focusTimer = null;
  // Open the Notes drawer with the note visible (reset a hiding status filter
  // to 'all') and the pane-version scoping switched off when the note lives in
  // another version. Render first, then scroll + apply the focus ring.
  function activateDrawerForNote(note) {
    if (!note) return;
    if (filter !== 'all' && note.status !== filter) setFilter('all');
    // The note may be carried forward from an earlier version (e.g. a deferred
    // v1 item shown on v3): relevance already includes it. Only when it is not
    // relevant to any active pane do we open the version scope (and the
    // visible-on-page filter) so it is guaranteed to be listed.
    const relevant = paneOrder().some(side => PANES[side]?.version && isRelevantToVersion(note, PANES[side].version));
    if (onlyCurrentInput.checked && !relevant) {
      onlyCurrentInput.checked = false;
      prefsLoaded.onlyCurrent = false;
      savePrefs();
    }
    if (onlyVisibleInput.checked) {
      const inView = paneOrder().some(side => PANES[side]?.markerLayout?.get(note.id)?.inView === true);
      if (!inView) {
        onlyVisibleInput.checked = false;
        prefsLoaded.onlyVisible = false;
        savePrefs();
      }
    }
    if (drawerEl.hidden) setDrawer(true);
    else renderNotes();
    flashNoteCard(note.id);
  }
  function focusNoteCard(noteId) {
    const card = Array.from($('#notes').children).find(li => li.dataset && li.dataset.noteId === noteId);
    if (!card) return false;
    try { card.scrollIntoView({ block: 'center', inline: 'nearest' }); } catch { /* ignore */ }
    return true;
  }
  function flashNoteCard(noteId) {
    focusedNoteId = noteId;
    clearTimeout(focusTimer);
    // Re-render cards so the focused card picks up `.note-focused` right away
    // (the drawer may have just been populated by setDrawer(true)).
    if (!drawerEl.hidden) renderNotes();
    focusNoteCard(noteId);
    focusTimer = setTimeout(() => { if (focusedNoteId === noteId) { focusedNoteId = null; if (!drawerEl.hidden) renderNotes(); } }, 1700);
  }
  function focusNoteFromMarker(pane, msg, noteId) {
    const note = feedback.notes.find(n => n.id === noteId);
    if (!note) return;
    selectedNote = note;
    activateDrawerForNote(note);
    // Highlight the exact element the badge belongs to (pane already shows the
    // note's version/scenario/route; marker scope guarantees that).
    sendToPane(pane, { type: 'highlightMarker', noteId: note.id });
    refreshCommands();
  }

  function setStatus(note, status) {
    if (!note || !STATUS_SET.has(status)) return;
    if (!ensureInteractive()) return;
    if (note.status === status) return;
    if (!changeNoteStatus(note, status)) return;
    saveLocalFeedback();
    renderAll();
    schedulePersist();
    notify(t('toastSaved'));
  }

  function cycleStatus(note) {
    const order = ['open', 'resolved', 'deferred'];
    const next = order[(order.indexOf(note.status) + 1) % order.length];
    setStatus(note, next);
  }

  function editNoteField(note) {
    // keep the note text editable via the editor dialog
    void note;
  }

  /* ---- jump-back ---- */
  function locateInPane(pane, state, anchor) {
    if (!pane?.ready || !pane.frameWin) return false;
    // The bridge forwards this state to the demo's restore(state); keep the
    // full sanitized object (page/section + custom interactive keys) so the
    // located pane is restored to the exact recorded UI state.
    const target = sanitizeState(state) || { page: '', section: '' };
    pane.navigation++;
    pane.lastState = target;
    pane.lastRoute = JSON.stringify([target.page, target.section || '']);
    sendToPane(pane, { type: 'locate', state: target, anchor: anchor || {}, navigation: pane.navigation });
    pane.stage.scrollTo(0, 0);
    return true;
  }

  function paneShowing(pane, versionId) {
    return !!pane && pane.version === versionId && pane.ready;
  }

  // Load a version into `pane` and locate the given state/anchor there. The
  // pending note is only handed to the pane when the card's own anchor lives on
  // this version (prev/result versions reuse the note's anchor coordinates for
  // locating, without forcing unrelated marker state).
  function placeNoteInPane(pane, v, { scenario = null, state = null, anchor = null, note = null } = {}) {
    if (!pane || !v) return false;
    const hasScenario = scenario && Object.hasOwn(scenariosFor(v) || {}, scenario);
    const targetState = state || null;
    const needsLoad = pane.version !== v.id
      || pane.status !== 'ready'
      || (hasScenario && pane.scenario !== scenario);
    if (needsLoad) {
      loadPane(pane, v, {
        scenario: hasScenario ? scenario : undefined,
        route: targetState,
        note: note || undefined,
        canvas: (!note && anchor && targetState) ? { state: targetState, anchor } : undefined
      });
      return true;
    }
    if (targetState && pane.lastState && !sameRoute(pane.lastState, targetState)) {
      // Same demo/scenario but a different page state: reload onto the right page.
      loadPane(pane, v, { scenario: pane.scenario, route: targetState, canvas: { state: targetState, anchor: anchor || {} }, note: note || undefined });
      return true;
    }
    if (pane.ready) {
      locateInPane(pane, targetState || note?.state || pane.lastState, anchor || note?.anchor || {});
      if (note) pane.pendingNote = note;
      return true;
    }
    if (note) pane.pendingNote = note;
    pane.pendingCanvas = { state: targetState, anchor: anchor || {} };
    return true;
  }

  // Resolved-note card body click: focuses the resolving version (v12) with
  // its resolved target state; in Split Compare it pairs A=v12 / B=v11.
  function jumpToResolvedNote(note, target) {
    const { resVer, prevVer } = target;
    const resState = resolvedTargetStateFor(note);
    const scenario = targetScenarioFor(note, resVer);
    selectedNote = note;
    if (mediaMobile()) setDrawer(false);
    if (prefsState.split && PANES.left && PANES.right) {
      // Split Compare: Pane A = resolving version, Pane B = previous version.
      placeNoteInPane(PANES.left, resVer, { scenario, state: resState, anchor: note.anchor, note });
      if (prevVer) {
        placeNoteInPane(PANES.right, prevVer, { scenario: targetScenarioFor(note, prevVer), state: note.state, anchor: note.anchor, note });
      }
      setActivePane('left');
      renderAll();
      return;
    }
    const left = PANES.left;
    if (left) placeNoteInPane(left, resVer, { scenario, state: resState, anchor: note.anchor, note });
    renderAll();
  }

  // "对比 v11↔v12": enter Split Compare (if needed) and pair A=v12, B=v11.
  function compareResolvedNote(note, resId, prevId) {
    const resVer = lookupVersion(resId);
    const prevVer = lookupVersion(prevId);
    if (!resVer || !isVersionAvailable(resVer)) { notify(t('toastVersionMissing', { v: resId })); return; }
    if (!prevVer || !isVersionAvailable(prevVer)) { notify(t('toastVersionMissing', { v: prevId })); return; }
    selectedNote = note;
    if (mediaMobile()) setDrawer(false);
    if (!prefsState.split || !PANES.right) {
      prefsState.split = true; prefsLoaded.split = true;
      prefsState.rightVersion = prevVer.id; prefsLoaded.rightVersion = prevVer.id;
      ensurePaneDom();
      savePrefs();
      resizeAll();
    }
    const resState = resolvedTargetStateFor(note);
    placeNoteInPane(PANES.left, resVer, { scenario: targetScenarioFor(note, resVer), state: resState, anchor: note.anchor, note });
    if (PANES.right) placeNoteInPane(PANES.right, prevVer, { scenario: targetScenarioFor(note, prevVer), state: note.state, anchor: note.anchor, note });
    prefsState.leftVersion = resVer.id; prefsState.rightVersion = prevVer.id;
    prefsLoaded.leftVersion = prefsState.leftVersion; prefsLoaded.rightVersion = prefsState.rightVersion;
    savePrefs();
    setActivePane('left');
    renderAll();
    resizeAll();
    scheduleConnectors();
  }

  function findPaneForVersion(version) {
    for (const side of paneOrder()) {
      if (paneShowing(PANES[side], version)) return PANES[side];
    }
    return null;
  }

  function jumpToNote(note, options = {}) {
    const v = lookupVersion(note.version);
    if (!v || missing.has(note.version)) { notify(t('toastVersionMissing', { v: note.version })); return; }
    if (hidden.has(note.version)) { notify(t('toastBlocked')); return; }
    selectedNote = note;
    if (mediaMobile()) setDrawer(false);
    const targetPane = findPaneForVersion(note.version);
    const targetScenario = note.scenario && Object.hasOwn(scenariosFor(v) || {}, note.scenario) ? note.scenario : null;
    if (targetPane) {
      if (targetScenario && targetPane.scenario !== targetScenario) {
        loadPane(targetPane, v, { scenario: targetScenario, note });
      } else if (targetPane.ready && targetPane.lastState && note.state && !sameRoute(targetPane.lastState, note.state)) {
        // Same demo/scenario but a different page/state: reload so the note lands
        // on the right page before the located anchor is highlighted.
        loadPane(targetPane, v, { scenario: targetPane.scenario, note });
      } else if (targetPane.ready) {
        locateInPane(targetPane, note.state, note.anchor);
      } else {
        targetPane.pendingNote = note;
      }
      setActivePane(targetPane.side);
      renderAll();
      return;
    }
    if (prefsState.split) {
      // Load it into the left pane, preserving the right pane for comparison.
      const left = PANES.left;
      const needsLoad = !left || left.version !== note.version || (targetScenario && left.scenario !== targetScenario);
      if (needsLoad) loadPane(PANES.left, v, { scenario: targetScenario || undefined, note });
      else if (left.ready && left.lastState && note.state && !sameRoute(left.lastState, note.state)) loadPane(PANES.left, v, { scenario: left.scenario, note });
      else if (left.ready) locateInPane(left, note.state, note.anchor);
      setActivePane('left');
      renderAll();
      return;
    }
    const left = PANES.left;
    const needsLoad = !left || left.version !== note.version || (targetScenario && left.scenario !== targetScenario);
    if (needsLoad) loadPane(PANES.left, v, { scenario: targetScenario || undefined, note });
    else if (left.ready && left.lastState && note.state && !sameRoute(left.lastState, note.state)) loadPane(PANES.left, v, { scenario: left.scenario, note });
    else if (left.ready) locateInPane(left, note.state, note.anchor);
    renderAll();
  }

  function targetScenarioFor(note, v) {
    if (!note) return null;
    return note.scenario && Object.hasOwn(scenariosFor(v) || {}, note.scenario) ? note.scenario : null;
  }

  function jumpToVersion(note, versionId) {
    if (!versionId) return;
    const v = lookupVersion(versionId);
    if (!v || missing.has(versionId)) { notify(t('toastVersionMissing', { v: versionId })); return; }
    if (hidden.has(versionId)) { notify(t('toastBlocked')); return; }
    selectedNote = note || selectedNote;
    if (mediaMobile()) setDrawer(false);
    const targetScenario = targetScenarioFor(note, v);
    const pane = findPaneForVersion(versionId);
    if (pane) {
      if (targetScenario && pane.scenario !== targetScenario) {
        loadPane(pane, v, { scenario: targetScenario, note });
      } else if (pane.ready && pane.lastState && note?.state && !sameRoute(pane.lastState, note.state)) {
        loadPane(pane, v, { scenario: pane.scenario, note });
      } else if (pane.ready) {
        locateInPane(pane, note?.state, note?.anchor);
      } else {
        pane.pendingNote = note;
      }
      setActivePane(pane.side);
      renderAll();
      return;
    }
    if (prefsState.split) {
      const left = PANES.left;
      const needsLoad = !left || left.version !== versionId || (targetScenario && left.scenario !== targetScenario);
      if (needsLoad) loadPane(PANES.left, v, { scenario: targetScenario || undefined, note });
      else if (left?.ready && left.lastState && note?.state && !sameRoute(left.lastState, note.state)) loadPane(PANES.left, v, { scenario: left.scenario, note });
      else if (left?.ready) locateInPane(left, note?.state, note?.anchor);
      setActivePane('left');
    } else {
      const left = PANES.left;
      const needsLoad = !left || left.version !== versionId || (targetScenario && left.scenario !== targetScenario);
      if (needsLoad) loadPane(PANES.left, v, { scenario: targetScenario || undefined, note });
      else if (left?.ready && left.lastState && note?.state && !sameRoute(left.lastState, note.state)) loadPane(PANES.left, v, { scenario: left.scenario, note });
      else if (left?.ready) locateInPane(left, note?.state, note?.anchor);
    }
    renderAll();
  }

  function mediaMobile() {
    try { return matchMedia('(max-width: 920px)').matches; } catch { return false; }
  }

  /* ------------------------------------------------------------------ *
   * 13. Editor dialog (thread-aware: append round / edit round / status)
   * ------------------------------------------------------------------ */
  const editorTitle = $('#editorTitle');
  const editorContext = $('#context');
  const editorText = $('#editorText');
  const resolvedInRow = $('#resolvedInRow');
  const resolvedInVersion = $('#resolvedInVersion');
  const statusRow = $('#statusRow');
  const editorStatusLabel = $('#statusLabel');
  const resolvedInLabel = $('#resolvedInLabel');
  const editorDeletePreview = $('#editorDeletePreview');
  const editorError = $('#editorError');
  const editorConfirm = $('#editorConfirm');
  const editorCancel = $('#editorCancel');
  const editorFields = $('#editorFields');
  const editorDeleteBtn = $('#editorDeleteBtn');

  // Progressive disclosure for the editor dialog:
  //  - add mode: note text only (first user round in the latest version);
  //  - edit mode (trigger-click on an existing note): read-only history in
  //    #editorThread + reply/round textarea + status picker. #editorDeleteBtn
  //    deletes only the round being edited, or the whole note when the note
  //    qualifies for whole-note deletion (latest-version user-only note);
  //  - delete mode: the note text preview only;
  //  - readonly mode: history + text, no fields (historical pane, view-only).
  function syncEditorFields() {
    const mode = draft ? draft.mode : null;
    const editing = mode === 'edit';
    const interactive = isDrawerInteractive();
    const readOnlyMode = mode === 'readonly';
    const note = draft ? draft.note : null;
    const confirmingRoundDelete = !!(editing && note && editorDeleteRoundId && canDeleteRound(note, editorDeleteRoundId));
    editorFields.hidden = mode === 'delete' || readOnlyMode || confirmingRoundDelete;
    statusRow.hidden = !editing || !interactive || confirmingRoundDelete;
    // The editor carries ONE textarea (#editorText). When appending in Edit
    // mode its placeholder explains what the text means for the chosen status;
    // the separate resolution/deferral box was removed.
    const resolving = editorStatusChoice === 'resolved';
    resolvedInRow.hidden = !(editing && interactive && !confirmingRoundDelete && resolving);
    if (editing) {
      if (editorEditingRoundId) {
        editorText.placeholder = t('editorReplyRoundPlaceholder');
        editorText.setAttribute('aria-label', t('editorReplyRoundLabel'));
      } else {
        editorText.placeholder = editorStatusChoice === 'resolved' ? t('editorResolveOptionalPlaceholder')
          : editorStatusChoice === 'deferred' ? t('editorDeferredOptionalPlaceholder')
          : t('editorReplyOpenPlaceholder');
        editorText.setAttribute('aria-label', editorStatusChoice === 'resolved' ? t('editorResolvedLabel')
          : editorStatusChoice === 'deferred' ? t('editorDeferredLabel')
          : t('editorResponseLabel'));
      }
      resolvedInLabel.textContent = t('editorResolvedIn');
      editorStatusLabel.textContent = t('editorStatus');
      // Reflect the chosen status on the #statusPicker segmented buttons.
      for (const seg of $$('#statusPicker .seg')) {
        seg.setAttribute('aria-pressed', String(seg.dataset.status === editorStatusChoice));
      }
    }
    const roundMode = editing && !!note && !canDeleteWholeNote(note)
      && !!(editorEditingRoundId || confirmingRoundDelete);
    let canDelete = false;
    if (editing && interactive && note) {
      if (editorEditingRoundId) canDelete = canDeleteRound(note, editorEditingRoundId);
      else if (confirmingRoundDelete) canDelete = true;
      else canDelete = canDeleteWholeNote(note);
    }
    if (editorDeleteBtn) {
      if (confirmingRoundDelete) {
        // In the confirm preview the footer confirm button is the single
        // destructive action; hide the redundant delete button.
        editorDeleteBtn.hidden = true;
      } else {
        editorDeleteBtn.hidden = !canDelete;
        editorDeleteBtn.textContent = roundMode ? t('editorDeleteReplyBtn') : t('editorDeleteBtn');
        editorDeleteBtn.dataset.deleteKind = roundMode ? 'round' : 'note';
      }
    }
    if (editorDeletePreview) {
      if (confirmingRoundDelete) {
        const msg = noteMessages(note).find(m => m.id === editorDeleteRoundId);
        editorDeletePreview.textContent = msg ? msg.text : '';
        editorDeletePreview.hidden = false;
      } else if (mode === 'delete' && note) {
        editorDeletePreview.textContent = note.text;
        editorDeletePreview.hidden = false;
      } else {
        editorDeletePreview.textContent = '';
        editorDeletePreview.hidden = true;
      }
    }
    if (editorConfirm) {
      const confirming = confirmingRoundDelete || mode === 'delete';
      editorConfirm.textContent = mode === 'readonly' ? t('ok')
        : confirmingRoundDelete ? t('editorConfirmDeleteReply')
        : mode === 'delete' ? t('editorConfirmDelete')
        : editing ? t('send') : t('editorSave');
      editorConfirm.classList.toggle('danger', confirming);
      editorConfirm.classList.toggle('primary', !confirming);
    }
    if (editorTitle) {
      editorTitle.textContent = mode === 'readonly' ? t('editorHistoryTitle')
        : confirmingRoundDelete ? t('editorDeleteReplyTitle')
        : mode === 'delete' ? t('editorDeleteTitle')
        : editing ? t('editorEdit') : t('editorAdd');
    }
  }

  function buildEditorThread(note) {
    const threadEl = $('#editorThread');
    if (!threadEl) return;
    const msgs = noteMessages(note);
    if (!msgs.length) { threadEl.hidden = true; threadEl.replaceChildren(); return; }
    const interactive = isDrawerInteractive();
    const nodes = msgs.map(msg => {
      const isAgent = msg.author === 'agent';
      const ver = messageVersion(note, msg);
      const li = el('li', { class: 'editor-msg ' + (isAgent ? 'is-agent' : 'is-user'), dataset: { msgId: msg.id, version: ver || '' } });
      const meta = el('div', { class: 'editor-msg-meta' });
      meta.append(el('span', { class: 'note-msg-role', text: isAgent ? t('threadBadgeAgent') : t('threadBadgeUser') }));
      if (ver) meta.append(el('span', { class: 'note-msg-ver', text: ver }));
      if (msg.statusChange) meta.append(el('span', { class: 'note-msg-status sc-' + msg.statusChange, text: statusChangeLabel(msg.statusChange) }));
      meta.append(el('span', { class: 'note-msg-time', text: messageDisplayTime(msg, note) }));
      const editable = interactive && messageEditable(note, msg);
      if (editable) {
        if (editorEditingRoundId === msg.id) {
          meta.append(el('span', { class: 'editor-msg-editing', text: t('editRoundTitle') }));
        } else {
          const pick = el('button', { type: 'button', class: 'msg-btn editor-msg-pick', text: t('edit'), title: t('editRoundTitle') });
          pick.addEventListener('click', (e) => {
            e.preventDefault();
            if (!draft || draft.mode !== 'edit') return;
            editorEditingRoundId = msg.id;
            editorDeleteRoundId = null;
            editorText.value = msg.text;
            buildEditorThread(note);
            syncEditorFields();
            editorText.focus();
            try { editorText.setSelectionRange(editorText.value.length, editorText.value.length); } catch { /* ignore */ }
          });
          meta.append(pick);
        }
      }
      li.append(meta);
      li.append(el('div', { class: 'editor-msg-text', text: msg.text }));
      return li;
    });
    threadEl.replaceChildren(el('li', { class: 'editor-thread-title', text: t('editorHistoryTitle') + ' (' + msgs.length + ')' }), ...nodes);
    threadEl.hidden = false;
  }

  function openEditor(note, mode, options = {}) {
    if (editorEl.open) return;
    const deleting = mode === 'delete';
    const editing = mode === 'edit';
    const readOnlyMode = mode === 'readonly';
    const interactive = isDrawerInteractive();
    // Historical notes are strictly view-only: an 'edit' request degrades to
    // a read-only history preview, and an 'add'/'delete' request is refused.
    if (!interactive && (editing || deleting) && !options.force) mode = 'readonly';
    resetPreviewAll();
    editorFocusRoundId = null;
    editorEditingRoundId = null;
    const effectiveEditing = mode === 'edit';
    draft = { note, mode, adding: effectiveEditing && !!options.addAnother ? options.addAnother : null, at: nowIso() };
    editorDeleteRoundId = null;
    const latestId = latestVersionId();
    // "+ Add another note here": only while editing an existing note on a
    // captured element, so the add flow reuses that exact capture.
    if (effectiveEditing && options.addAnother && options.addAnother.anchor) editorAddAnotherBtn.hidden = false;
    else editorAddAnotherBtn.hidden = true;
    if (editorAddAnotherBtn && !editorAddAnotherBtn.hidden) editorAddAnotherBtn.title = t('addAnotherTitle');
    editorAddAnotherBtn.textContent = t('editorAddAnother');
    if (editorDeleteBtn) { editorDeleteBtn.textContent = t('editorDeleteBtn'); editorDeleteBtn.dataset.deleteKind = 'note'; }
    editorTitle.textContent = mode === 'readonly' ? t('editorHistoryTitle') : deleting ? t('editorDeleteTitle') : effectiveEditing ? t('editorEdit') : t('editorAdd');
    editorContext.textContent = describeNote(note);
    editorText.placeholder = effectiveEditing ? t('replyPlaceholder') : t('editorTextPlaceholder');
    editorText.setAttribute('aria-label', effectiveEditing ? t('editorResponseLabel') : t('editorTextLabel'));
    editorText.value = '';
    editorStatusChoice = effectiveEditing ? (note.status || 'open') : 'open';
    // Only available (non-hidden, non-missing) versions can be chosen.
    const available = availableVersions();
    resolvedInVersion.replaceChildren(makeOption(t('editorResolvedInNone'), ''), ...available.map(v => makeOption(versionTitle(v), v.id)));
    const fallbackVersion = latestId || (available.length ? available[available.length - 1].id : (note.version || ''));
    resolvedInVersion.value = note.resolution?.resolvedInVersion || fallbackVersion;
    buildEditorThread(note);
    editorError.textContent = '';
    syncEditorFields();
    editorEl.showModal();
    (deleting || mode === 'readonly') ? editorCancel.focus() : editorText.focus();
    refreshCommands();
    scheduleConnectors();
  }

  function closeEditor() { if (editorEl.open) editorEl.close(); }
  editorEl.addEventListener('close', () => {
    editorText.value = '';
    editorDeletePreview.textContent = '';
    editorAddAnotherBtn.hidden = true;
    if (editorDeleteBtn) editorDeleteBtn.hidden = true;
    draft = null;
    editorFocusRoundId = null;
    editorEditingRoundId = null;
    editorDeleteRoundId = null;
    const th = $('#editorThread');
    if (th) { th.hidden = true; th.replaceChildren(); }
    resetPreviewAll();
    focusActiveFrame();
    scheduleConnectors();
  });
  editorCancel.addEventListener('click', () => {
    if (editorDeleteRoundId) {
      // Cancel only backs out of the round-delete confirmation preview.
      editorDeleteRoundId = null;
      syncEditorFields();
      editorText.focus();
      return;
    }
    closeEditor();
  });
  // "+ Add another note here" (shown when an existing note on an element is
  // opened via Shift+Click / Annotate Mode): switch straight to a new note on
  // the SAME captured element of the SAME pane, keeping that exact capture.
  editorAddAnotherBtn.addEventListener('click', () => {
    if (!draft || draft.mode !== 'edit' || !draft.adding) return;
    if (!isDrawerInteractive()) { noteToastReadOnly(); return; }
    const { note, adding } = draft;
    // Build the fresh note BEFORE closing: the dialog's async `close` event
    // clears `draft`, so everything needed must be captured up front.
    const captured = adding.captureData || {};
    const anchor = normalizeAnchor(captured.anchor || note.anchor || {});
    const state = sanitizeState(captured.state) || sanitizeState(note.state) || { page: '', section: '' };
    const scenario = typeof captured.scenario === 'string' && captured.scenario ? captured.scenario : (note.scenario || '');
    const noteVersion = latestVersionId() || note.version;
    const fresh = {
      id: 'note-' + Date.now().toString(36) + '-' + Math.random().toString(36).slice(2, 7),
      status: 'open', createdAt: nowIso(), updatedAt: nowIso(),
      version: noteVersion, scenario,
      viewport: { preset: note.viewport?.preset || activeViewport().id, width: note.viewport ? note.viewport.width : null, height: note.viewport ? note.viewport.height : null },
      scene: sceneOf({ version: noteVersion, scenario, state }),
      state, anchor: anchor || {}, text: '', resolution: null
    };
    draft = null;
    closeEditor();
    // The `close` event fires asynchronously after showModal() dialogs close;
    // open the add editor once it has run (its cleanup resets the fields).
    editorEl.addEventListener('close', function reopen() {
      editorEl.removeEventListener('close', reopen);
      if (!editorEl.open) openEditor(fresh, 'add');
    });
  });
  // Direct delete (F1): deletes only the latest-version user round being edited
  // (after an explicit confirm preview — never one-click), or the whole note
  // when it qualifies (latest-version user-only note) via #editorConfirm.
  // Never offered for historical / agent content, nor when deleting the round
  // would leave a multi-round note empty.
  if (editorDeleteBtn) editorDeleteBtn.addEventListener('click', () => {
    if (!draft || draft.mode !== 'edit' || !isDrawerInteractive()) return;
    const note = draft.note;
    if (editorDeleteRoundId) {
      // Already in confirm preview: the button keeps confirming via submit.
      return;
    }
    if (editorEditingRoundId) {
      const roundId = editorEditingRoundId;
      if (!canDeleteRound(note, roundId)) return;
      editorDeleteRoundId = roundId;
      editorError.textContent = '';
      syncEditorFields();
      editorConfirm.focus();
      return;
    }
    if (!canDeleteWholeNote(note)) return;
    draft = null;
    closeEditor();
    editorEl.addEventListener('close', function reopenDelete() {
      editorEl.removeEventListener('close', reopenDelete);
      if (!editorEl.open) openEditor(note, 'delete');
    });
  });
  for (const seg of $$('#statusPicker .seg')) {
    seg.addEventListener('click', () => {
      editorStatusChoice = seg.dataset.status;
      syncEditorFields();
    });
  }
  $('#editor form').addEventListener('submit', event => {
    event.preventDefault();
    if (!draft) return;
    const { note, mode } = draft;
    if (mode === 'readonly') {
      // Read-only history preview (historical pane); nothing is mutated.
      closeEditor();
      noteToastReadOnly();
      return;
    }
    if (mode === 'delete') {
      if (!isDrawerInteractive()) { noteToastReadOnly(); return; }
      if (!canDeleteWholeNote(note)) { noteToastReadOnly(); return; }
      feedback.notes = feedback.notes.filter(n => n.id !== note.id);
      if (selectedNote && selectedNote.id === note.id) selectedNote = null;
      saveLocalFeedback();
      closeEditor();
      renderAll();
      schedulePersist();
      notify(t('toastDeleted'));
      return;
    }
    if (editorDeleteRoundId) {
      // Confirm round-delete preview: delete only that round, keep other rounds.
      const roundId = editorDeleteRoundId;
      if (!canDeleteRound(note, roundId)) { editorDeleteRoundId = null; syncEditorFields(); return; }
      editorDeleteRoundId = null;
      draft = null;
      deleteNoteMessage(note, roundId);
      closeEditor();
      afterNoteMutation(note, t('messageDeleted'));
      return;
    }
    if (!isDrawerInteractive()) { noteToastReadOnly(); return; }
    const text = editorText.value.trim();
    const editingRoundId = editorEditingRoundId;
    if (mode === 'add') {
      if (!text) { editorError.textContent = t('editorRequired'); editorText.focus(); return; }
      if (text.length > NOTE_MAX) { editorError.textContent = t('editorRequired'); return; }
      const now = nowIso();
      const vId = latestVersionId() || note.version || null;
      note.status = 'open';
      note.version = vId || note.version;
      note.author = 'user';
      note.messages = [{ id: 'msg-1', author: 'user', version: vId, text, createdAt: note.createdAt || now, updatedAt: note.createdAt || now }];
      note.text = text;
      note.resolution = null;
      note.updatedAt = now;
      feedback.notes.unshift(note);
      selectedNote = note;
      saveLocalFeedback();
      closeEditor();
      renderAll();
      $('#thread').scrollTop = 0;
      $('#notes').scrollTop = 0;
      flashNoteCard(note.id);
      schedulePersist();
      notify(t('toastSaved'));
      focusActiveFrame();
      return;
    }
    // mode === 'edit' (trigger-click on a note that carries rounds) ----
    if (editingRoundId) {
      // Editing a specific latest-version user round: only that round changes;
      // a changed status picker is applied as a status-only transition (never
      // as a fabricated placeholder round).
      if (!text) { editorError.textContent = t('messageEmpty'); editorText.focus(); return; }
      if (text.length > NOTE_MAX) { editorError.textContent = t('messageEmpty'); return; }
      const msg = noteMessages(note).find(m => m.id === editingRoundId);
      if (!msg || !messageEditable(note, msg)) { editorError.textContent = t('historyReadOnlyHint'); return; }
      editNoteMessage(note, editingRoundId, text);
      editorEditingRoundId = null;
      if (editorStatusChoice && editorStatusChoice !== note.status) {
        changeNoteStatus(note, editorStatusChoice, { resolvedIn: editorStatusChoice === 'resolved' ? (resolvedInVersion.value || null) : null });
      } else {
        syncNoteLegacyFields(note);
      }
    } else {
      // Appending from Edit mode: ONE textarea drives both the message and the
      // status. Status-only changes append nothing; real text + a status
      // change appends exactly one status-tagged user round. Real text with
      // the picker left on the note's CURRENT status never flips the status
      // behind the visible picker: on `open` it is a regular reply; on a
      // settled `resolved`/`deferred` note it appends ONE plain user round
      // (no statusChange) and updates the resolution summary in place.
      if (text.length > NOTE_MAX) { editorError.textContent = t('editorRequired'); return; }
      const targetStatus = editorStatusChoice || note.status || 'open';
      const statusChanged = targetStatus !== note.status;
      const resolvedIn = targetStatus === 'resolved' ? (resolvedInVersion.value || null) : null;
      const prevResolvedIn = note.status === 'resolved' ? (note.resolution?.resolvedInVersion || null) : null;
      const resolvedInChanged = targetStatus === 'resolved' && note.status === 'resolved' && resolvedIn !== prevResolvedIn;
      let appended = null;
      if (text && statusChanged) {
        changeNoteStatus(note, targetStatus, { summary: text, resolvedIn });
      } else if (!text && (statusChanged || resolvedInChanged)) {
        changeNoteStatus(note, targetStatus, { resolvedIn });
      } else if (text) {
        if (note.status === 'resolved' || note.status === 'deferred') {
          // Unchanged settled status: keep the status the picker shows.
          appended = appendUserRoundKeepingStatus(note, text, resolvedInChanged ? resolvedIn : null);
        } else {
          // Unchanged open status: regular reply round.
          appended = appendUserMessage(note, text);
        }
        if (!appended) { editorError.textContent = t('editorRequired'); return; }
      } else {
        editorError.textContent = t('editorEmpty');
        editorText.focus();
        return;
      }
    }
    note.updatedAt = nowIso();
    syncNoteLegacyFields(note);
    selectedNote = note;
    saveLocalFeedback();
    closeEditor();
    renderAll();
    schedulePersist();
    notify(t('toastSaved'));
    focusActiveFrame();
  });
  editorEl.addEventListener('cancel', () => { /* native Esc closes; 'close' handler runs */ });


  /* ------------------------------------------------------------------ *
   * 14. Command palette
   * ------------------------------------------------------------------ */
  let paletteItems = [];
  let paletteIndex = 0;
  let paletteQuery = '';
  let paletteFiltered = [];
  let paletteCloseReason = '';
  let recorderListening = false;
  let recorderResult = null;
  const debugMode = (() => {
    try { return new URLSearchParams(location.search).has('pbDebug'); } catch { return false; }
  })();
  if (debugMode) {
    window.__pbDebug = () => ({ annotateMode: !!prefsState.annotateMode, trigger: prefsState.trigger, paletteEnabled: !!prefsState.paletteEnabled, locale: LOCALE });
  }

  function commandGroups() {
    const commands = [];
    const add = (group, id, title, run, opts = {}) => commands.push({ group, id, title, run, ...opts });
    // Bilingual search keywords so a query in either language finds the command.
    const triggerKeywords = 'trigger modifier annotate 触发 修饰键 标注';
    const annotateKeywords = 'annotate mode 标注模式';
    const markersKeywords = 'markers pins pins toggle annotations 标记 批注标记 角标 显示 隐藏 toggle pins annotation pins';
    const paletteKeywords = 'palette shortcut 命令面板 快捷键';
    const routeScopeSide = prefsState.split ? (PANES[activePane] ? activePane : 'left') : 'left';
    const scopes = prefsState.split && !prefsState.sync
      ? [PANES[routeScopeSide]].filter(Boolean)
      : scopePanes();
    const scopeVersion = scopes.length === 1 ? scopes[0].version : null;

    // Versions
    const available = availableVersions();
    const layoutKeywords = 'layout horizontal vertical side by side top bottom compare split 排列 左右 上下 双屏 对比 布局';
    if (prefsState.split) {
      add(t('groupVersions'), 'split.off', t('compareToggle'), () => exitSplit(), { kind: 'action' });
      add(t('groupVersions'), 'split.swap', t('swapTitle'), () => swapVersions(), { kind: 'action' });
      add(t('groupVersions'), 'split.sync', t('syncCompare'), () => toggleSyncCompare(), { kind: 'action', checked: prefsState.sync });
      add(t('groupVersions'), 'split.layout.toggle', t('compareLayoutCommand'), () => toggleCompareLayout(), { kind: 'layout', checked: prefsState.compareLayout === 'vertical', keywords: layoutKeywords });
      add(t('groupVersions'), 'split.layout.horizontal', t('compareLayoutHCommand'), () => setCompareLayout('horizontal'), { kind: 'layout', checked: prefsState.compareLayout !== 'vertical', keywords: layoutKeywords });
      add(t('groupVersions'), 'split.layout.vertical', t('compareLayoutVCommand'), () => setCompareLayout('vertical'), { kind: 'layout', checked: prefsState.compareLayout === 'vertical', keywords: layoutKeywords });
    } else if (VERSIONS.length > 1) {
      add(t('groupVersions'), 'split.on', t('compareToggle'), () => enterSplit(), { kind: 'action' });
    }
    for (const v of available) {
      const currentA = PANES.left?.version === v.id;
      add(t('groupVersions'), 'verA.' + v.id, `${t('thisIsA')} · ${versionTitle(v)}`, () => switchVersion('left', v.id), { kind: 'version', checked: currentA && !prefsState.split, approved: isApprovedVersion(v.id) });
    }
    if (prefsState.split) {
      for (const v of available) {
        const currentB = PANES.right?.version === v.id;
        add(t('groupVersions'), 'verB.' + v.id, `${t('thisIsB')} · ${versionTitle(v)}`, () => switchVersion('right', v.id), { kind: 'version', checked: currentB, approved: isApprovedVersion(v.id) });
      }
    }
    add(t('groupVersions'), 'manage.open', t('manage'), () => openManager(), { kind: 'dialog' });

    // Route (scoped to the active pane's version; command palette applies to the active pane's scope)
    const scopeV = lookupVersion(scopeVersion || PANES[routeScopeSide]?.version || PANES.left?.version);
    const scenarioOptions = scenariosFor(scopeV) || {};
    for (const id of Object.keys(scenarioOptions)) {
      const active = scopes.every(p => p.scenario === id);
      add(t('groupRoute'), 'scenario.' + id, `${t('scenario')} · ${scenarioOptions[id]}`, () => applyScenarioChange(id, routeScopeSide), { kind: 'scenario', checked: active });
    }
    for (const item of versionPages(scopeV)) {
      add(t('groupRoute'), 'page.' + routeKey(item), `${t('page')} · ${item.label}`, () => applyPageChange(item, routeScopeSide), { kind: 'page' });
    }

    // View
    for (const vp of VIEWPORTS) {
      add(t('groupView'), 'vp.' + vp.id, `${t('viewport')} · ${pickLabel(vp)}`, () => setViewport(vp.id), { kind: 'viewport', checked: vp.id === prefsState.viewport });
    }
    for (const z of ZOOMS) {
      add(t('groupView'), 'zoom.' + z.id, `${t('zoom')} · ${z.id === 'fit' ? t('zoomFit') : z.label}`, () => setZoom(z.id), { kind: 'zoom', checked: z.id === prefsState.zoom });
    }

    // Annotate
    add(t('groupAnnotate'), 'annotate.toggle', t('annotateModeOn'), () => setAnnotateMode(!prefsState.annotateMode), { kind: 'toggle', checked: prefsState.annotateMode, keywords: annotateKeywords });
    add(t('groupAnnotate'), 'markers.toggle', t('toggleMarkers'), () => setMarkersVisible(!prefsState.showMarkers), { kind: 'toggle', checked: !!prefsState.showMarkers, keywords: markersKeywords });
    for (const trig of ['Shift', 'Alt', 'Control', 'none']) {
      const label = triggerLabel(trig);
      add(t('groupAnnotate'), 'trigger.' + trig, `${t('selectorTrigger')} · ${label}`, () => setTrigger(trig), { kind: 'trigger', checked: prefsState.trigger === trig, keywords: triggerKeywords });
    }

    // Demo Simulator (off-canvas mock controls) + 1-click screenshot
    const simKeywords = 'simulator demo mock controls 模拟 演示 假数据 面板';
    {
      const dockKeywords = 'simulator dock docked top left dockable 模拟 演示 停靠 顶部 左侧 面板';
      const visibleDock = !controlsPanel.hidden;
      if (visibleDock) {
        add(t('groupSimulator'), 'sim.dock.top', t('simDockTopCommand'), () => setControlsDock('top'), { kind: 'dock', checked: prefsState.controlsDock !== 'left', keywords: dockKeywords });
        add(t('groupSimulator'), 'sim.dock.left', t('simDockLeftCommand'), () => setControlsDock('left'), { kind: 'dock', checked: prefsState.controlsDock === 'left', keywords: dockKeywords });
      }
    }
    {
      const pane = activePaneRef();
      const visible = pane ? controlsForPane(pane) : [];
      for (const c of visible) {
        const label = controlText(c, 'label');
        if (c.kind === 'action') {
          add(t('groupSimulator'), 'sim.' + c.id, label, () => executeControl(c.id, true, pane), { kind: 'action', keywords: simKeywords });
        } else if (c.kind === 'toggle') {
          add(t('groupSimulator'), 'sim.' + c.id, label, () => executeControl(c.id, !c.value, pane), { kind: 'toggle', checked: !!c.value, keywords: simKeywords });
        } else if (c.kind === 'select') {
          for (const opt of c.options) {
            add(t('groupSimulator'), 'sim.' + c.id + '.' + opt.value, `${label} · ${optionText(opt)}`, () => executeControl(c.id, opt.value, pane), { kind: 'select', checked: c.value === opt.value, keywords: simKeywords });
          }
        }
      }
    }
    const captureKeywords = 'screenshot capture shot 截图 截屏 保存 下载';
    add(t('groupCapture'), 'capture.shot', t('captureCommand'), () => captureDemoScreenshot(), { kind: 'action', keywords: captureKeywords });
    for (const target of CAPTURE_TARGETS) {
      add(t('groupCapture'), 'capture.target.' + target, `${t('captureMenuLabel')} · ${captureTargetLabel(target)}`, () => setCaptureTarget(target), { kind: 'target', checked: simState.captureTarget === target, keywords: captureKeywords });
    }

    // Notes (the panel is always visible; no toggle / open / close commands)
    for (const key of ['all', 'open', 'resolved', 'deferred']) {
      const labelKey = key === 'all' ? 'filterAll' : key === 'open' ? 'filterOpen' : key === 'resolved' ? 'filterResolved' : 'filterDeferred';
      add(t('groupNotes'), 'filter.' + key, `${t('notesTitle')} · ${t(labelKey)}`, () => { setFilter(key); }, { kind: 'filter', checked: filter === key });
    }
    add(t('groupNotes'), 'notes.copy', t('copyMdAction'), () => copyMarkdown(), { kind: 'action' });
    add(t('groupNotes'), 'notes.exportMd', t('exportMdAction'), () => exportMarkdown(), { kind: 'action' });
    add(t('groupNotes'), 'notes.exportJson', t('exportJsonAction'), () => exportJson(), { kind: 'action' });
    add(t('groupNotes'), 'notes.refresh', t('refreshAction'), () => { refreshFromDisk(false); }, { kind: 'action' });
    add(t('groupNotes'), 'notes.sync', t('syncAction'), () => { onSyncClick(); }, { kind: 'action' });

    // Language — dynamic: follows the live registry (built-ins + custom packs)
    const langKeywords = 'language lang locale 语言 日本語 繁體中文 한국어 deutsch español français auto 跟随浏览器 follow browser';
    add(t('groupLanguage'), 'locale.auto', t('languageAuto', { name: activePackLabel(LOCALE) }), () => setLocale('auto'), { kind: 'language', checked: localePreference === 'auto', keywords: 'auto ' + langKeywords });
    for (const pack of LOCALE_REGISTRY.values()) {
      const extra = [pack.code, pack.label, pack.code.toLowerCase(), pack.label.toLowerCase()].join(' ');
      add(t('groupLanguage'), 'locale.' + pack.code, pack.label, () => setLocale(pack.code), { kind: 'language', checked: localePreference !== 'auto' && LOCALE === pack.code, keywords: extra + ' ' + langKeywords });
    }

    // Palette prefs
    add(t('groupPrefs'), 'palette.shortcut', t('customizeShortcut'), () => openRecorder(), { kind: 'dialog', keywords: paletteKeywords });
    add(t('groupPrefs'), 'palette.disable', t('disableShortcut'), () => setPaletteEnabled(false), { kind: 'toggle', checked: !prefsState.paletteEnabled, keywords: paletteKeywords });
    add(t('groupPrefs'), 'palette.enable', t('enableShortcut'), () => setPaletteEnabled(true), { kind: 'toggle', checked: prefsState.paletteEnabled, keywords: paletteKeywords });

    return commands;
  }

  function commandSearchText(c) {
    return [c.title, c.group, c.id, c.keywords || ''].join(' ').toLowerCase();
  }

  function filterCommands(query) {
    const q = query.trim().toLowerCase();
    const all = commandGroups();
    if (!q) return all;
    return all.filter(c => commandSearchText(c).includes(q));
  }

  function refreshPalette() {
    paletteFiltered = filterCommands(paletteQuery);
    paletteItems = paletteFiltered;
    if (paletteIndex >= paletteItems.length) paletteIndex = Math.max(0, paletteItems.length - 1);
    renderPaletteList();
    renderPaletteFoot();
  }

  function renderPaletteList() {
    const listEl = $('#paletteList');
    if (!paletteFiltered.length) {
      listEl.replaceChildren(el('li', { class: 'palette-empty', text: t('paletteEmpty') }));
      return;
    }
    const nodes = [];
    let lastGroup = null;
    paletteFiltered.forEach((cmd, index) => {
      if (cmd.group !== lastGroup) {
        lastGroup = cmd.group;
        nodes.push(el('li', { class: 'palette-group', role: 'presentation', text: cmd.group }));
      }
      const row = el('li', { class: 'palette-item' + (index === paletteIndex ? ' active' : ''), role: 'option', id: 'palette-item-' + index, 'aria-selected': String(index === paletteIndex) });
      if (cmd.id) row.dataset.command = cmd.id;
      if (cmd.checked) row.append(el('span', { class: 'pi-check', text: '✓' }));
      row.append(el('span', { class: 'pi-title', text: cmd.title }));
      if (cmd.approved) row.append(el('span', { class: 'pi-approved', dataset: { approvedVersion: APPROVED_VERSION }, text: '✓ ' + t('approvedBadge') }));
      if (cmd.kind) row.append(el('span', { class: 'pi-kind', text: cmd.kind }));
      row.addEventListener('mousemove', () => { if (paletteIndex !== index) { paletteIndex = index; renderPaletteList(); } });
      row.addEventListener('mousedown', (e) => { e.preventDefault(); });
      row.addEventListener('click', () => runPaletteIndex(index));
      nodes.push(row);
    });
    listEl.replaceChildren(...nodes);
  }

  function renderPaletteFoot() {
    const foot = $('#paletteFoot');
    foot.replaceChildren(
      el('span', { text: t('paletteFootHint') }),
      el('span', { text: prefsState.paletteEnabled ? formatShortcut(prefsState.shortcut) : t('closePanelShortcut') })
    );
  }

  function openPalette() {
    if (paletteEl.open) return;
    paletteQuery = '';
    paletteIndex = 0;
    resetPreviewAll();
    const input = $('#paletteInput');
    input.placeholder = t('palettePlaceholder');
    input.value = '';
    $('#paletteTitle').textContent = t('paletteTitle');
    paletteEl.showModal();
    refreshPalette();
    input.focus();
    input.select();
    scheduleConnectors();
  }

  function closePalette() {
    if (paletteEl.open) paletteEl.close();
  }

  function runPaletteIndex(index) {
    const cmd = paletteFiltered[index];
    if (!cmd) return;
    const mayOpenDialog = cmd.kind === 'dialog';
    closePalette();
    paletteIndex = 0;
    cmd.run();
    if (!mayOpenDialog && !editorEl.open && !managerEl.open && !removalEl.open && !recorderEl.open) focusActiveFrame();
  }

  paletteEl.addEventListener('close', () => {
    paletteQuery = '';
    paletteCloseReason = '';
    scheduleConnectors();
    // Native Esc inside a modal dialog fires 'cancel' then 'close'; return focus
    // unless a follow-up dialog (editor/manager/recorder) took over.
    setTimeout(() => {
      if (!paletteEl.open && !editorEl.open && !managerEl.open && !removalEl.open && !recorderEl.open) focusActiveFrame();
    }, 0);
  });
  paletteEl.addEventListener('cancel', event => {
    event.preventDefault();
    paletteCloseReason = 'escape';
    closePalette();
    focusActiveFrame();
  });

  function wirePaletteEvents() {
    const input = $('#paletteInput');
    input.addEventListener('input', () => { paletteQuery = input.value; paletteIndex = 0; refreshPalette(); });
    input.addEventListener('keydown', event => {
      if (event.key === 'ArrowDown') { event.preventDefault(); paletteIndex = Math.min(paletteItems.length - 1, paletteIndex + 1); renderPaletteList(); scrollActiveIntoView(); }
      else if (event.key === 'ArrowUp') { event.preventDefault(); paletteIndex = Math.max(0, paletteIndex - 1); renderPaletteList(); scrollActiveIntoView(); }
      else if (event.key === 'Enter') { event.preventDefault(); runPaletteIndex(paletteIndex); }
      else if (event.key === 'Escape') { event.preventDefault(); paletteCloseReason = 'escape'; closePalette(); focusActiveFrame(); }
    });
    paletteEl.addEventListener('mousedown', event => {
      if (event.target === paletteEl) { paletteCloseReason = 'backdrop'; closePalette(); focusActiveFrame(); }
    });
    paletteEl.addEventListener('click', event => {
      if (event.target === paletteEl) { closePalette(); focusActiveFrame(); }
    });
  }
  function scrollActiveIntoView() {
    const active = $('#paletteList .palette-item.active');
    active?.scrollIntoView({ block: 'nearest' });
  }

  /* ------------------------------------------------------------------ *
   * 15. Actions used by palette / top bar
   * ------------------------------------------------------------------ */
  function setViewport(id) {
    if (!VIEWPORTS.some(v => v.id === id)) return;
    prefsState.viewport = id; prefsLoaded.viewport = id; savePrefs();
    fillViewportSelect(); resizeAll(); refreshCommands();
    scheduleConnectors();
  }
  function setZoom(id) {
    if (!ZOOMS.some(z => z.id === id)) return;
    prefsState.zoom = id; prefsLoaded.zoom = id; savePrefs();
    fillViewportSelect(); resizeAll(); refreshCommands();
    scheduleConnectors();
  }
  function setAnnotateMode(on, { silent = false } = {}) {
    // Historical versions are strictly read-only: annotate mode cannot turn on
    // while no active visible pane is showing the latest version.
    if (on && !anyPaneShowingLatest()) {
      if (prefsState.annotateMode) {
        prefsState.annotateMode = false;
        prefsLoaded.annotateMode = false;
        savePrefs();
        annotateToggle.setAttribute('aria-pressed', 'false');
        annotateToggle.classList.remove('active');
        broadcastSettings();
        refreshCommands();
      }
      if (!silent) noteToastReadOnly();
      return;
    }
    prefsState.annotateMode = !!on;
    prefsLoaded.annotateMode = prefsState.annotateMode;
    savePrefs();
    annotateToggle.setAttribute('aria-pressed', String(prefsState.annotateMode));
    annotateToggle.classList.toggle('active', prefsState.annotateMode);
    broadcastSettings();
    syncAnnotateReadOnly();
    if (!silent) notify(prefsState.annotateMode ? t('toastAnnotateOn') : t('toastAnnotateOff'));
    if (!prefsState.annotateMode) focusActiveFrame();
    refreshCommands();
  }
  // Annotate controls (toggle + trigger select) are lockable: data-readonly="true"
  // when NO active visible pane shows the latest version; annotate mode is
  // auto-disabled whenever the user leaves the latest version.
  function syncAnnotateReadOnly() {
    const readOnly = !anyPaneShowingLatest();
    if (annotateCombo) {
      annotateCombo.dataset.readonly = readOnly ? 'true' : 'false';
      annotateCombo.classList.toggle('is-readonly', readOnly);
    }
    if (annotateToggle) {
      annotateToggle.dataset.readonly = readOnly ? 'true' : 'false';
      annotateToggle.setAttribute('aria-disabled', readOnly ? 'true' : 'false');
    }
    if (triggerSelect) triggerSelect.disabled = readOnly;
    if (readOnly && prefsState.annotateMode) setAnnotateMode(false, { silent: true });
    syncTriggerUI();
    return readOnly;
  }
  function setMarkersVisible(on) {
    prefsState.showMarkers = !!on;
    prefsLoaded.showMarkers = prefsState.showMarkers;
    savePrefs();
    syncMarkersToggle();
    syncMarkersAll();
    notify(prefsState.showMarkers ? t('toastMarkersOn') : t('toastMarkersOff'));
    refreshCommands();
    scheduleConnectors();
  }
  function syncMarkersToggle() {
    if (!markersToggle) return;
    const on = !!prefsState.showMarkers;
    markersToggle.setAttribute('aria-pressed', String(on));
    markersToggle.classList.toggle('active', on);
    markersToggle.title = t('markersTitle');
  }
  function setTrigger(trigger) {
    if (!['Shift', 'Alt', 'Control', 'none'].includes(trigger)) return;
    const changed = prefsState.trigger !== trigger;
    prefsState.trigger = trigger; prefsLoaded.trigger = trigger; savePrefs();
    syncTriggerUI();
    broadcastSettings();
    refreshCommands();
    if (changed) notify(t('toastTrigger', { label: triggerLabel(trigger) }));
  }
  function triggerLabel(trigger) {
    return trigger === 'Alt' ? t('triggerLabelAlt') : trigger === 'Control' ? t('triggerLabelControl') : trigger === 'none' ? t('triggerLabelNone') : t('triggerLabelShift');
  }
  function syncTriggerUI() {
    if (triggerSelect) triggerSelect.value = prefsState.trigger;
    annotateToggle.dataset.trigger = prefsState.trigger;
    const readOnly = !anyPaneShowingLatest();
    annotateToggle.title = readOnly
      ? t('annotateReadOnlyTitle', { v: latestVersionLabel() })
      : `${t('annotateTitle')} · ${triggerLabel(prefsState.trigger)}`;
    if (annotateCombo) annotateCombo.title = annotateToggle.title;
  }
  function setPaletteEnabled(enabled) {
    prefsState.paletteEnabled = !!enabled; prefsLoaded.paletteEnabled = prefsState.paletteEnabled; savePrefs();
    broadcastSettings();
    updatePaletteHint();
    notify(prefsState.paletteEnabled ? t('toastPaletteEnabled') : t('toastPaletteDisabled'));
  }
  function updatePaletteHint() {
    if (!prefsState.paletteEnabled) { paletteHint.textContent = ''; paletteHint.hidden = true; }
    else { paletteHint.textContent = formatShortcut(prefsState.shortcut); paletteHint.hidden = false; }
  }
  function switchVersion(side, id) {
    const pane = PANES[side];
    if (!pane) return;
    const v = lookupVersion(id);
    if (!v || missing.has(id)) { notify(t('toastVersionMissing', { v: id })); return; }
    if (prefsState.split && side === 'right') prefsState.rightVersion = id; else prefsState.leftVersion = id;
    prefsLoaded.leftVersion = prefsState.leftVersion;
    prefsLoaded.rightVersion = prefsState.rightVersion;
    savePrefs();
    loadPane(pane, v, { scenario: pane.scenario || session.lastScenario || undefined, route: pane.lastState || null });
    renderAll();
    refreshCommands();
  }
  function swapVersions() {
    if (!prefsState.split || !PANES.left || !PANES.right) return;
    const lvId = PANES.right.version;
    const rvId = PANES.left.version;
    const lv = lookupVersion(lvId);
    const rv = lookupVersion(rvId);
    const ls = PANES.left.scenario, rs = PANES.right.scenario;
    const lState = PANES.left.lastState || null;
    const rState = PANES.right.lastState || null;
    // Cross the scenarios/routes: Pane A (left) takes right's version/scenario/route
    // and Pane B takes left's. Version/manager stay in Pane A; sync stays in Pane B.
    if (lv) loadPane(PANES.left, lv, { scenario: rs || undefined, route: rState });
    if (rv) loadPane(PANES.right, rv, { scenario: ls || undefined, route: lState });
    if (PANES.left?.version) prefsState.leftVersion = PANES.left.version;
    if (PANES.right?.version) prefsState.rightVersion = PANES.right.version;
    prefsLoaded.leftVersion = prefsState.leftVersion;
    prefsLoaded.rightVersion = prefsState.rightVersion;
    savePrefs();
    renderAll();
    resizeAll();
    scheduleConnectors();
  }
  /* ---- AB compare layout: horizontal (左右) / vertical (上下) ---- */
  function applyCompareLayoutAttrs() {
    const vertical = prefsState.compareLayout === 'vertical';
    panesEl.dataset.compareLayout = vertical ? 'vertical' : 'horizontal';
    panesEl.classList.toggle('vertical', vertical);
  }
  function syncCompareLayoutUI() {
    applyCompareLayoutAttrs();
    const vertical = prefsState.compareLayout === 'vertical';
    if (compareLayoutBtn) {
      compareLayoutBtn.hidden = !prefsState.split;
      const label = vertical ? t('compareLayoutVertical') : t('compareLayoutHorizontal');
      const glyph = compareLayoutBtn.querySelector('.cmp-layout-glyph');
      if (glyph) glyph.textContent = vertical ? '⬒' : '◫';
      const text = compareLayoutBtn.querySelector('.cmp-layout-label');
      if (text) text.textContent = label;
      const tip = t('compareLayoutTitle');
      compareLayoutBtn.title = tip;
      compareLayoutBtn.setAttribute('aria-label', tip);
      compareLayoutBtn.setAttribute('aria-pressed', String(vertical));
      compareLayoutBtn.dataset.layout = vertical ? 'vertical' : 'horizontal';
    }
    if (swapBtn) {
      swapBtn.textContent = vertical ? '⇅' : '⇄';
      swapBtn.title = vertical ? t('swapTitleVertical') : t('swapTitle');
      swapBtn.setAttribute('aria-label', vertical ? t('swapTitleVertical') : t('swapTitle'));
    }
  }
  function setCompareLayout(layout, { notifyUser = true } = {}) {
    const next = layout === 'vertical' ? 'vertical' : 'horizontal';
    const changed = prefsState.compareLayout !== next;
    prefsState.compareLayout = next;
    prefsLoaded.compareLayout = next;
    savePrefs();
    syncCompareLayoutUI();
    resizeAll();
    scheduleConnectors();
    refreshCommands();
    if (notifyUser && changed) notify(t('toastCompareLayout', { layout: next === 'vertical' ? t('layoutVertical') : t('layoutHorizontal') }));
    return changed;
  }
  function toggleCompareLayout() {
    if (!prefsState.split) { notify(t('toastCompareLayoutOff')); return; }
    setCompareLayout(prefsState.compareLayout === 'vertical' ? 'horizontal' : 'vertical');
  }

  /* ---- latest vs historical (read-only) version helpers ---- */
  function paneIsLatest(pane) {
    return !!pane && !!pane.version && isLatestVersion(pane.version);
  }
  // True when at least one ACTIVE visible pane displays the latest version.
  function anyPaneShowingLatest() {
    return paneOrder().some(side => paneIsLatest(PANES[side]));
  }
  function noteToastReadOnly() {
    notify(t('toastHistoryReadOnly', { v: latestVersionLabel() }));
  }
  function paneSettingsPayload(pane) {
    const readOnly = !paneIsLatest(pane);
    return {
      type: 'settings',
      settings: {
        annotateMode: readOnly ? false : prefsState.annotateMode,
        trigger: prefsState.trigger,
        paletteEnabled: prefsState.paletteEnabled,
        paletteShortcut: prefsState.shortcut,
        readOnly
      }
    };
  }

  function enterSplit() {
    const avail = availableVersions();
    if (avail.length < 2 || prefsState.split) return;
    const leftState = PANES.left?.lastState || null;
    prefsState.split = true; prefsLoaded.split = true; savePrefs();
    const current = PANES.left?.version;
    const latest = avail[avail.length - 1]?.id;
    // Smart default pairing: on the latest version pair with its predecessor
    // (v12 -> v11, v3 -> v2); on an older/historical version compare against latest.
    let other = null;
    if (current === latest) other = previousVersionOf(latest);
    else if (current && lookupVersion(latest) && isVersionAvailable(lookupVersion(latest))) other = lookupVersion(latest);
    if (!other || other.id === current) other = avail.find(v => v.id !== current) || null;
    prefsState.rightVersion = other?.id || current;
    ensurePaneDom();
    if (other) loadPane(PANES.right, other, { scenario: PANES.left?.scenario || undefined, route: leftState });
    renderAll();
    resizeAll();
    scheduleConnectors();
  }
  function exitSplit() {
    if (!prefsState.split) return;
    // Keep whichever pane the user was looking at as the single pane.
    const keep = PANES[activePane] || PANES.left;
    const keepVersion = keep?.version || prefsState.leftVersion;
    const keepScenario = keep?.scenario || undefined;
    const keepState = keep?.lastState || null;
    prefsState.split = false; prefsLoaded.split = false; savePrefs();
    panesEl.classList.remove('split');
    if (keepVersion && PANES.left && PANES.left.version !== keepVersion) {
      const v = lookupVersion(keepVersion);
      if (v) loadPane(PANES.left, v, { scenario: keepScenario, route: keepState });
    }
    ensurePaneDom();
    renderAll();
    resizeAll();
    scheduleConnectors();
  }
  function toggleSyncCompare() {
    prefsState.sync = !prefsState.sync; prefsLoaded.sync = prefsState.sync; savePrefs();
    for (const side of ['left', 'right']) {
      const btn = PANES[side]?.syncBtn;
      if (btn) btn.setAttribute('aria-pressed', String(prefsState.sync));
    }
    renderRouteControls();
    refreshCommands();
  }
  function setFilter(key) {
    if (!['all', 'open', 'resolved', 'deferred'].includes(key)) return;
    filter = key;
    renderNotes();
    refreshCommands();
  }
  function setLocale(locale) {
    const raw = typeof locale === 'string' ? locale.trim() : '';
    if (!raw) return '';
    if (raw.toLowerCase() !== 'auto') {
      const tag = canonicalLocaleTag(raw);
      const exact = tag ? LOCALE_ALIASES.get(tag.toLowerCase()) : undefined;
      if (!exact && !matchLocaleTag(raw, listLocales())) return '';
    }
    return i18nApi.setLocale(raw);
  }

  /* ------------------------------------------------------------------ *
   * 16. Shortcut recorder
   * ------------------------------------------------------------------ */
  function openRecorder() {
    recorderListening = false;
    recorderResult = null;
    const box = $('#recorderBox');
    box.classList.remove('listening', 'disabled-state');
    box.classList.remove('listening');
    box.textContent = prefsState.paletteEnabled ? formatShortcut(prefsState.shortcut) : t('closePanelShortcut');
    $('#recorderHint').textContent = t('recorderHint');
    $('#recorderPreview').textContent = '';
    $('#recorderToggle').textContent = prefsState.paletteEnabled ? t('disableShortcut') : t('enableShortcut');
    recorderEl.showModal();
    box.focus();
    scheduleConnectors();
  }
  function closeRecorder() {
    recorderListening = false;
    if (recorderEl.open) recorderEl.close();
  }
  function wireRecorder() {
    const box = $('#recorderBox');
    const startListen = () => {
      recorderListening = true;
      recorderResult = null;
      box.classList.add('listening');
      box.classList.remove('disabled-state');
      box.textContent = '';
      $('#recorderPreview').textContent = t('toastRecording');
    };
    box.addEventListener('click', startListen);
    box.addEventListener('keydown', event => {
      if (!recorderListening) return;
      event.preventDefault();
      event.stopPropagation();
      if (event.key === 'Escape') { recorderListening = false; box.classList.remove('listening'); box.textContent = formatShortcut(prefsState.shortcut); return; }
      if (['Shift', 'Control', 'Alt', 'Meta'].includes(event.key)) return;
      const isMac = /Mac|iPhone|iPad|iPod/i.test(navigator.platform || '');
      // Derive the physical letter/digit key so Alt/Shift (which alter event.key
      // on Windows/macOS, e.g. Alt+K -> '˚', Shift+K -> 'K') still records 'k'.
      let key = String(event.key || '');
      const code = String(event.code || '');
      if (/^Key[A-Z]$/.test(code)) key = code.slice(3).toLowerCase();
      else if (/^Digit[0-9]$/.test(code)) key = code.slice(5);
      else if (/^Numpad[0-9]$/.test(code)) key = code.slice(6);
      const spec = {
        mod: false,
        ctrl: false,
        alt: event.altKey,
        shift: event.shiftKey,
        meta: false,
        key: key.toLowerCase()
      };
      if (!key) {
        $('#recorderPreview').textContent = t('toastRecorderNeedMod');
        return;
      }
      // Map platform modifiers: Cmd -> mod on macOS only; Ctrl -> mod on non-macOS
      // only. On macOS an explicit Ctrl stays ctrl, and Meta stays meta on non-macOS.
      if (isMac) {
        if (event.metaKey) spec.mod = true;
        else if (event.ctrlKey) spec.ctrl = true;
      } else {
        if (event.ctrlKey) spec.mod = true;
        else if (event.metaKey) spec.meta = true;
      }
      const hasMod = spec.mod || spec.ctrl || spec.alt || spec.meta;
      if (!hasMod) {
        $('#recorderPreview').textContent = t('toastRecorderNeedMod');
        return;
      }
      recorderResult = spec;
      recorderListening = false;
      box.classList.remove('listening');
      box.textContent = formatShortcut(spec);
      $('#recorderPreview').textContent = t('toastRecorded', { sc: formatShortcut(spec) });
    });
    $('#recorderToggle').addEventListener('click', () => {
      // toggle palette enablement from within the recorder
      setPaletteEnabled(!prefsState.paletteEnabled);
      $('#recorderToggle').textContent = prefsState.paletteEnabled ? t('disableShortcut') : t('enableShortcut');
      if (!recorderListening) box.textContent = prefsState.paletteEnabled ? formatShortcut(prefsState.shortcut) : t('closePanelShortcut');
    });
    $('#recorderCancel').addEventListener('click', closeRecorder);
    $('#recorderSave').addEventListener('click', () => {
      if (recorderResult) {
        prefsState.shortcut = recorderResult;
        prefsLoaded.shortcut = recorderResult;
        savePrefs();
        broadcastSettings();
        updatePaletteHint();
        notify(t('toastShortcutSaved', { sc: formatShortcut(recorderResult) }));
      }
      closeRecorder();
      refreshCommands();
    });
    recorderEl.addEventListener('close', () => {
      recorderListening = false;
      focusActiveFrame();
      scheduleConnectors();
    });
  }

  /* ------------------------------------------------------------------ *
   * 17. Markdown / JSON export
   * ------------------------------------------------------------------ */
  function copyMarkdown() {
    const text = buildMarkdown(filteredNotes());
    if (navigator.clipboard?.writeText) {
      navigator.clipboard.writeText(text).then(() => notify(t('toastCopied'))).catch(() => notify(t('toastCopyFailed')));
    } else {
      const ta = document.createElement('textarea');
      ta.value = text; document.body.append(ta); ta.select();
      try { document.execCommand('copy'); notify(t('toastCopied')); } catch { notify(t('toastCopyFailed')); }
      ta.remove();
    }
  }
  function downloadBlob(filename, content, type) {
    const blob = new Blob([content], { type });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url; a.download = filename;
    document.body.append(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 30000);
  }
  function exportMarkdown() {
    const name = PROJECT_ID + '-feedback.md';
    downloadBlob(name, buildMarkdown(filteredNotes()), 'text/markdown;charset=utf-8');
    notify(t('toastExportedMd', { name }));
  }
  function exportJson() {
    const name = PROJECT_ID + '-feedback.json';
    const payload = normalizeFeedback(feedback, PROJECT_ID);
    downloadBlob(name, JSON.stringify(payload, null, 2) + '\n', 'application/json;charset=utf-8');
    notify(t('toastExportedJson', { name }));
  }

  /* ------------------------------------------------------------------ *
   * 18. Version manager
   * ------------------------------------------------------------------ */
  function openManager() {
    resetPreviewAll();
    $('#managerFilter').value = '';
    $('#managerFilter').placeholder = t('filterVersionsPlaceholder');
    $('#managerResult').textContent = '';
    listVersions();
    managerEl.showModal();
    scheduleConnectors();
  }
  function listVersions() {
    const listEl = $('#versions');
    const q = ($('#managerFilter').value || '').trim().toLowerCase();
    const items = VERSIONS.filter(v => versionTitle(v).toLowerCase().includes(q));
    if (!items.length) { listEl.replaceChildren(el('li', { class: 'version-detail', text: t('versionFilterEmpty') })); return; }
    const rows = items.map(v => {
      const row = el('li', { class: 'version-row' });
      const main = el('div', { class: 'version-main' });
      const name = el('div', { class: 'version-name' }, el('span', { class: 'v-id', text: v.id }), el('span', { text: v.name || '' }));
      if (isApprovedVersion(v.id)) name.append(el('span', { class: 'v-approved', dataset: { approvedVersion: v.id }, text: '✓ ' + t('approvedBadge') }));
      const absent = missing.has(v.id);
      const off = hidden.has(v.id);
      const status = absent ? t('missing') : off ? t('hidden') : (PANES.left?.version === v.id || PANES.right?.version === v.id) ? t('currentPreview') : t('visible');
      main.append(name, el('small', { class: 'version-detail', text: `${status} · ${t('versionNoteCount', { n: noteCountFor(v.id) })}` }));
      row.append(main);
      if (!absent) {
        const toggle = el('button', { type: 'button', class: 'btn', text: off ? t('show') : t('hide') });
        toggle.disabled = !off && visibleVersions().length <= 1;
        toggle.addEventListener('click', () => {
          if (!off && visibleVersions().length <= 1) { $('#managerResult').textContent = t('toastHiddenMin'); return; }
          if (off) hidden.delete(v.id); else hidden.add(v.id);
          try { localStorage.setItem(HIDDEN_KEY, JSON.stringify([...hidden])); } catch { /* ignore */ }
          refreshAfterVisibilityChange();
          $('#managerResult').textContent = t('toastHiddenSet');
          listVersions();
        });
        row.append(toggle);
        if (off) {
          const erase = el('button', { type: 'button', class: 'btn danger', text: t('permanently') });
          erase.disabled = !(window.ProtobenchSnapshots && window.showDirectoryPicker);
          erase.addEventListener('click', () => confirmRemoval(v));
          row.append(erase);
        }
      }
      return row;
    });
    listEl.replaceChildren(...rows);
  }
  function refreshAfterVisibilityChange() {
    readHidden();
    renderVersionControls();
    resizeAll();
    renderAll();
  }
  function confirmRemoval(v) {
    const retainedPane = PANES[prefsState.split && PANES.right ? activePane : 'left'] || PANES.left;
    const retained = lookupVersion(retainedPane?.version);
    if (!retained || retained.id === v.id) { $('#managerResult').textContent = t('toastHiddenMin'); return; }
    $('#removalTitle').textContent = t('removeVersionTitle', { v: versionTitle(v) });
    $('#scope').textContent = t('removeVersionScope', { id: v.id });
    $('#removalErase').onclick = async () => {
      removalEl.close();
      try {
        await window.ProtobenchSnapshots.remove(v, retained, () => hidden.has(v.id) && !!lookupVersion(retainedPane?.version));
        missing.add(v.id);
        $('#managerResult').textContent = t('toastDeleted');
      } catch (error) {
        $('#managerResult').textContent = error?.message || String(error);
      }
      // Any pane still pointing at a deleted version goes to the nearest surviving one.
      // Prefer the pane's own version if it is still available, else the first available.
      const surviving = availableVersions();
      for (const side of ['left', 'right']) {
        const pane = PANES[side];
        if (!pane || pane.version !== v.id) continue;
        const chosen = surviving.find(x => x.id === retained?.id) || surviving[0];
        if (!chosen || chosen.id === v.id) continue;
        loadPane(pane, chosen, { scenario: pane.scenario || undefined });
      }
      renderVersionControls();
      resizeAll();
      renderAll();
      listVersions();
    };
    $('#removalAbort').onclick = () => removalEl.close();
    removalEl.showModal();
    $('#removalAbort').focus();
    scheduleConnectors();
  }

  /* ------------------------------------------------------------------ *
   * 18b. Live curved SVG Bezier connectors (#connectorLayer)
   *   Draws a cubic Bezier from a visible demo element's right edge (x1)
   *   to its Notes drawer card's left edge (x2) — only for notes whose
   *   target is ACTUALLY visible (clipped rect from `markerLayout`) and
   *   whose card is on screen in the drawer scroll viewport.
   * ------------------------------------------------------------------ */
  let hoveredNoteId = null;
  let hoveredFocusNote = null;
  let lastVisibleSignature = '';
  let connectorRaf = 0;

  function setHoveredNote(noteId) {
    if (hoveredNoteId === noteId) return;
    hoveredNoteId = noteId;
    for (const side of paneOrder()) sendToPane(PANES[side], { type: 'hoverNote', noteId: hoveredNoteId });
    scheduleConnectors();
  }
  function scheduleConnectors() {
    if (!connectorLayer) return;
    if (connectorRaf) return;
    connectorRaf = requestAnimationFrame(() => { connectorRaf = 0; renderConnectors(); });
  }
  function clearConnectors() {
    if (connectorLayer.childNodes.length) connectorLayer.replaceChildren();
  }
  function connectorDialogOpen() {
    return !!((editorEl && editorEl.open) || (paletteEl && paletteEl.open) || (managerEl && managerEl.open) ||
      (recorderEl && recorderEl.open) || (removalEl && removalEl.open));
  }
  // Map a rect from a pane's iframe coordinate space to top-window pixels,
  // intersected with the frame box, the pane wrapper, and the stage.
  function mapVisibleRectToWindow(pane, rect) {
    if (!pane || !pane.frame || !pane.root || !rect) return null;
    const frameRect = pane.frame.getBoundingClientRect();
    const frame = pane.frame;
    // Layout box (untransformed) vs rendered box (scaled by the fit/zoom transform).
    const baseW = frame.offsetWidth || frame.clientWidth;
    const baseH = frame.offsetHeight || frame.clientHeight;
    const scaleX = baseW ? (frameRect.width / baseW) : 1;
    const scaleY = baseH ? (frameRect.height / baseH) : 1;
    let left = frameRect.left + rect.left * scaleX;
    let right = frameRect.left + rect.right * scaleX;
    let top = frameRect.top + rect.top * scaleY;
    let bottom = frameRect.top + rect.bottom * scaleY;
    // Intersect with the frame's own rendered box.
    left = Math.max(left, frameRect.left);
    right = Math.min(right, frameRect.right);
    top = Math.max(top, frameRect.top);
    bottom = Math.min(bottom, frameRect.bottom);
    const clipTo = (box) => {
      if (!box) return;
      left = Math.max(left, box.left);
      right = Math.min(right, box.right);
      top = Math.max(top, box.top);
      bottom = Math.min(bottom, box.bottom);
    };
    clipTo(pane.root.getBoundingClientRect());
    clipTo(stageEl.getBoundingClientRect());
    if (right - left < 2 || bottom - top < 2) return null;
    return { left, top, right, bottom, width: right - left, height: bottom - top };
  }
  const clamp = (n, lo, hi) => Math.min(hi, Math.max(lo, n));

  function renderConnectors() {
    connectorRaf = 0;
    if (!connectorLayer) return;
    // Hide when the drawer is closed, pins are OFF, or a modal dialog is open.
    if (drawerEl.hidden || !prefsState.showMarkers || connectorDialogOpen()) {
      clearConnectors();
      return;
    }
    if (!stageEl || !threadEl) { clearConnectors(); return; }
    const threadRect = threadEl.getBoundingClientRect();
    if (!threadRect.width || !threadRect.height) { clearConnectors(); return; }
    const activeId = hoveredNoteId || hoveredFocusNote || null;
    const order = paneOrder();
    const cards = Array.from($$('#notes > li.note'));
    const cardInfo = cards.map(li => {
      const r = li.getBoundingClientRect();
      return { li, id: li.dataset.noteId || '', status: li.dataset.status || 'open', rect: r };
    });
    const ns = 'http://www.w3.org/2000/svg';
    const frag = document.createDocumentFragment();
    for (const card of cardInfo) {
      const c = card.rect;
      // Card must be on screen within the drawer scroll viewport.
      if (c.bottom <= threadRect.top + 6 || c.top >= threadRect.bottom - 6) continue;
      if (c.right <= threadRect.left + 1 || c.left >= threadRect.right - 1) continue;
      const x2 = c.left + 1;
      const y2 = clamp(c.top + Math.min(22, c.height / 2), threadRect.top + 8, threadRect.bottom - 8);
      // Collect EVERY active pane with a visible demo element for this note
      // (both panes in Split Compare -> dual curves converging on one card).
      const matches = [];
      for (const side of order) {
        const pane = PANES[side];
        const entry = pane?.markerLayout?.get(card.id);
        if (!entry || entry.inView !== true || !entry.rect) continue;
        const mapped = mapVisibleRectToWindow(pane, entry.rect);
        if (!mapped) continue;
        if (x2 <= mapped.right + 6) continue;
        matches.push({ side, vis: mapped, x1: mapped.right, y1: (mapped.top + mapped.bottom) / 2 });
      }
      if (!matches.length) continue;
      const g = document.createElementNS(ns, 'g');
      g.setAttribute('class', 'connector-group');
      g.setAttribute('data-note-id', card.id);
      g.setAttribute('data-status', card.status);
      g.setAttribute('data-dual', String(matches.length > 1));
      const active = !!activeId && activeId === card.id;
      const dimmed = !!activeId && !active;
      g.setAttribute('data-active', String(active));
      g.setAttribute('data-dimmed', String(dimmed));
      const dot2 = document.createElementNS(ns, 'circle');
      dot2.setAttribute('class', 'connector-dot connector-dot-card');
      dot2.setAttribute('cx', x2.toFixed(1));
      dot2.setAttribute('cy', y2.toFixed(1));
      dot2.setAttribute('r', '3');
      const dots = [];
      for (const m of matches) {
        const { x1, y1, side } = m;
        // Elegant Cubic Bezier S-curve.
        const ctrl = Math.max(40, Math.min(220, (x2 - x1) * 0.44));
        const d = `M ${x1.toFixed(1)} ${y1.toFixed(1)} C ${(x1 + ctrl).toFixed(1)} ${y1.toFixed(1)}, ${(x2 - ctrl).toFixed(1)} ${y2.toFixed(1)}, ${x2.toFixed(1)} ${y2.toFixed(1)}`;
        const path = document.createElementNS(ns, 'path');
        path.setAttribute('class', 'connector-path');
        path.setAttribute('data-pane-side', side);
        path.setAttribute('d', d);
        const dot1 = document.createElementNS(ns, 'circle');
        dot1.setAttribute('class', 'connector-dot');
        dot1.setAttribute('data-pane-side', side);
        dot1.setAttribute('cx', x1.toFixed(1));
        dot1.setAttribute('cy', y1.toFixed(1));
        dot1.setAttribute('r', '3');
        g.append(path);
        dots.push(dot1);
      }
      g.append(dot2);
      for (const dot of dots) g.append(dot);
      frag.append(g);
    }
    connectorLayer.replaceChildren(frag);
  }

  /* ------------------------------------------------------------------ *
   * 19. Top-bar wiring
   * ------------------------------------------------------------------ */
  function wireTopbar() {
    compareToggle.addEventListener('click', () => { if (prefsState.split) exitSplit(); else enterSplit(); });
    swapBtn.addEventListener('click', swapVersions);
    // Version / scenario / page / manage / sync controls are created per pane
    // inside makePane() and wired there (PANE_CTRL). Only topbar-level controls
    // are wired here.
    annotateToggle.addEventListener('click', () => {
      if (!anyPaneShowingLatest()) { noteToastReadOnly(); return; }
      setAnnotateMode(!prefsState.annotateMode);
    });
    if (triggerSelect) triggerSelect.addEventListener('change', () => setTrigger(triggerSelect.value));
    if (markersToggle) markersToggle.addEventListener('click', () => setMarkersVisible(!prefsState.showMarkers));
    if (editorAddAnotherBtn) editorAddAnotherBtn.title = t('addAnotherTitle');
    paletteBtn.addEventListener('click', () => openPalette());
    if (compareLayoutBtn) compareLayoutBtn.addEventListener('click', toggleCompareLayout);
    $('#retry').addEventListener('click', () => detect());
    $('#syncBtn').addEventListener('click', () => onSyncClick());
    $('#refreshBtn').addEventListener('click', () => { refreshFromDisk(false); });
    $('#copyMd').addEventListener('click', copyMarkdown);
    $('#exportMd').addEventListener('click', exportMarkdown);
    $('#exportJson').addEventListener('click', exportJson);
    onlyCurrentInput.addEventListener('change', () => { prefsLoaded.onlyCurrent = onlyCurrentInput.checked; savePrefs(); renderNotes(); });
    onlyVisibleInput.addEventListener('change', () => {
      prefsLoaded.onlyVisible = onlyVisibleInput.checked;
      savePrefs();
      renderNotes();
      scheduleConnectors();
    });
    // Live connectors follow drawer list scroll, stage scroll, resize and
    // card hover / focus. Throttled to one rAF per change.
    threadEl.addEventListener('scroll', scheduleConnectors, { passive: true });
    stageEl.addEventListener('scroll', scheduleConnectors, { capture: true, passive: true });
    panesEl.addEventListener('scroll', scheduleConnectors, { capture: true, passive: true });
    for (const chip of $$('#filters .chip')) {
      chip.addEventListener('click', () => setFilter(chip.dataset.filter));
    }
    $('#managerClose').addEventListener('click', () => managerEl.close());
    $('#managerFilter').addEventListener('input', listVersions);
    managerEl.addEventListener('close', () => { focusActiveFrame(); scheduleConnectors(); });
    removalEl.addEventListener('close', () => { focusActiveFrame(); scheduleConnectors(); });
  }

  /* ------------------------------------------------------------------ *
   * 20. Focus/visibility -> preview state
   * ------------------------------------------------------------------ */
  const resetPreviewAll = () => { for (const side of paneOrder()) sendToPane(PANES[side], { type: 'resetPreview' }); };
  window.addEventListener('blur', resetPreviewAll);
  window.addEventListener('pagehide', resetPreviewAll);
  document.addEventListener('visibilitychange', () => { if (document.hidden) resetPreviewAll(); });
  // Hold-to-preview triggers when the iframe doesn't have keyboard focus.
  for (const name of ['keydown', 'keyup']) {
    window.addEventListener(name, event => {
      if (event.repeat) return;
      if (event.key !== 'Shift' && event.key !== 'Alt' && event.key !== 'Control') return;
      if (editorEl.open || managerEl.open || paletteEl.open || recorderEl.open) return;
      for (const side of paneOrder()) sendToPane(PANES[side], { type: 'modifier', name: event.key, down: name === 'keydown' });
    }, true);
  }
  // Reposition preview/view coordinates when the shell scrolls or resizes.
  window.addEventListener('resize', () => { resizeAll(); for (const side of paneOrder()) syncView(PANES[side]); scheduleConnectors(); });

  /* ------------------------------------------------------------------ *
   * 21. Keyboard: the ONLY shell shortcut is the configured palette chord
   * ------------------------------------------------------------------ */
  function isEditableTarget(target) {
    if (!(target instanceof Element)) return false;
    const tag = target.localName;
    return tag === 'input' || tag === 'textarea' || tag === 'select' || target.isContentEditable;
  }
  window.addEventListener('keydown', event => {
    // Esc exits annotate mode but is NEVER intercepted otherwise.
    if (event.key === 'Escape' && prefsState.annotateMode && !paletteEl.open && !editorEl.open && !managerEl.open && !removalEl.open && !recorderEl.open) {
      setAnnotateMode(false);
      return;
    }
    if (prefsState.paletteEnabled && shortcutMatches(event, prefsState.shortcut)) {
      // Do not swallow the chord while typing in a dialog field.
      if (isEditableTarget(event.target) && !paletteEl.open) return;
      event.preventDefault();
      event.stopPropagation();
      openPalette();
    }
  }, true);

  window.addEventListener('storage', event => {
    if (event.key === HIDDEN_KEY || event.key === null) refreshAfterVisibilityChange();
    if (event.key === STORE_KEY || event.key === PREFS_KEY) {
      if (event.key === STORE_KEY) {
        const incoming = readLocalFeedback();
        const merged = mergeNotes(feedback.notes, incoming.notes);
        if (JSON.stringify(merged.map(n => [n.id, n.updatedAt, n.status])) !== JSON.stringify(feedback.notes.map(n => [n.id, n.updatedAt, n.status]))) {
          feedback.notes = merged;
          renderAll();
        }
      }
    }
  });

  /* ------------------------------------------------------------------ *
   * 22. Locale pass + renders
   * ------------------------------------------------------------------ */
  function applyLocale() {
    applyLocaleAttributes();
    renderSimulator();
    updateCaptureUI();
    if (!captureMenu.hidden) renderCaptureMenu();
    $('#empty').textContent = t('notesToggleTitle');
    const onlyCurrentLabel = $('#onlyCurrent')?.nextElementSibling;
    if (onlyCurrentLabel) onlyCurrentLabel.textContent = t('onlyCurrent');
    const onlyVisibleLabel = $('#onlyVisible')?.nextElementSibling;
    if (onlyVisibleLabel) onlyVisibleLabel.textContent = t('onlyVisible');
    const onlyVisibleWrap = $('#onlyVisible')?.closest('.only-visible');
    if (onlyVisibleWrap) onlyVisibleWrap.title = t('onlyVisibleTitle');
    const onlyCurrentWrap = $('#onlyCurrent')?.closest('.only-current');
    if (onlyCurrentWrap) onlyCurrentWrap.title = t('onlyCurrentTitle');
    for (const seg of $$('#statusPicker .seg')) {
      const s = seg.dataset.status;
      seg.textContent = s === 'resolved' ? t('statusResolved') : s === 'deferred' ? t('statusDeferred') : t('statusOpen');
    }
    const drawerHeading = drawerEl.querySelector('.drawer-head h2');
    if (drawerHeading) drawerHeading.textContent = t('notesTitle');
    drawerEl.setAttribute('aria-label', t('notesPanelTitle'));
    if (notesCount) notesCount.title = `${t('notesTitle')} · ${t('filterOpen')}`;
    renderVersionControls();
    renderRouteControls();
    renderPaneHeads();
    fillViewportSelect();
    annotateToggle.setAttribute('aria-pressed', String(!!prefsState.annotateMode));
    annotateToggle.classList.toggle('active', !!prefsState.annotateMode);
    syncCompareLayoutUI();
    syncAnnotateReadOnly();
    syncMarkersToggle();
    updatePaletteHint();
    renderNotes();
    syncMarkersAll();
    refreshCommands();
  }

  function renderPaneHeads() {
    for (const side of ['left', 'right']) if (PANES[side]) renderPaneHead(PANES[side]);
  }

  function renderAll() {
    renderVersionControls();
    renderRouteControls();
    renderPaneHeads();
    renderCounts();
    renderNotes();
    syncCompareLayoutUI();
    syncAnnotateReadOnly();
    syncMarkersAll();
    refreshCommands();
    updateSyncUI();
    scheduleConnectors();
  }

  function refreshCommands() {
    if (paletteEl.open) refreshPalette();
  }

  /* ------------------------------------------------------------------ *
   * 23. Sync UI lamp
   * ------------------------------------------------------------------ */
  function updateSyncUI(detail) {
    const btn = $('#syncBtn');
    const text = $('#syncText');
    const storage = $('#storage');
    if (!btn || !text) return;
    btn.classList.remove('synced', 'pending', 'error');
    // data-sync-state drives the compact Tier 1 status dot vs. expanded warning pill:
    //   'server' (healthy + writing to disk) -> quiet icon-only dot;
    //   'file'   (local/dir-bound/pending)   -> expanded text so the state is unmistakable;
    //   'error'  (write/refresh failed)      -> expanded red pill.
    let state = 'file';
    let title = t('storedLampLocal');
    if (syncMode === 'server') {
      btn.classList.add('synced'); title = t('storedLampServer'); text.textContent = t('syncServer');
      storage.className = 'drawer-storage'; storage.textContent = detail || t('storedLampServer');
      state = 'server';
    } else if (syncMode === 'fs' && dirHandle) {
      btn.classList.add('synced'); title = t('storedLampFs'); text.textContent = t('syncFs');
      storage.className = 'drawer-storage'; storage.textContent = detail || t('storedLampFs');
      state = 'file';
    } else if (savedHandle) {
      btn.classList.add('pending'); title = t('storedLampSaved'); text.textContent = feedback.notes.length ? t('syncPendingCount', { n: feedback.notes.length }) : t('syncPending');
      storage.className = 'drawer-storage'; storage.textContent = detail || t('storedLampSaved');
      state = 'file';
    } else {
      if (feedback.notes.length) btn.classList.add('pending');
      title = t('storedLampLocal');
      text.textContent = feedback.notes.length ? t('syncLocalCount', { n: feedback.notes.length }) : t('syncLocal');
      storage.className = 'drawer-storage'; storage.textContent = detail || t('storedLampLocal');
      state = 'file';
    }
    btn.dataset.syncState = state;
    btn.title = title;
    btn.setAttribute('aria-label', title);
  }
  function flagSyncError() {
    const btn = $('#syncBtn');
    if (!btn) return;
    btn.classList.remove('synced', 'pending');
    btn.classList.add('error');
    btn.dataset.syncState = 'error';
    const label = t('toastDiskWriteFail');
    btn.title = label;
    btn.setAttribute('aria-label', label);
  }

  /* ------------------------------------------------------------------ *
   * 24. Boot
   * ------------------------------------------------------------------ */
  function notify(message, sticky = false) {
    clearTimeout(notify.timer);
    statusEl.textContent = message;
    statusEl.hidden = false;
    if (!sticky) notify.timer = setTimeout(() => { statusEl.hidden = true; }, 3200);
  }

  async function detect() {
    // Over file:// sibling HTML cannot be fetched: trust the configured versions
    // (only hidden/removed ones are excluded). Over HTTP(S) probe each version's
    // actual entry HTML and mark it missing only on 404/410.
    if (location.protocol === 'http:' || location.protocol === 'https:') {
      await Promise.all(VERSIONS.map(async v => {
        if (damaged.has(v.id)) return;
        const id = v.id;
        try {
          const res = await fetch(buildHtmlPath(v), { method: 'HEAD', cache: 'no-store' });
          const panes = ['left', 'right'].map(side => PANES[side]).filter(Boolean);
          const paneReady = panes.some(p => p.version === id && p.ready);
          if (res.status === 404 || res.status === 410) {
            // Never mark a version missing once any pane has handshaked as ready.
            if (!paneReady) missing.add(id);
          } else if (res.ok) {
            if (!paneReady || !damaged.has(id)) missing.delete(id);
          }
        } catch { /* network error: leave availability as-is */ }
      }));
    } else {
      // file:// or other non-HTTP schemes: treat configured versions as available.
      for (const v of VERSIONS) { if (!damaged.has(v.id)) missing.delete(v.id); }
    }
    refreshAfterVisibilityChange();
  }

  function boot() {
    // preload session defaults
    const firstAvailable = availableVersions();
    const defaultLeft = [CONFIG.defaultVersion, prefsLoaded.leftVersion, prefsLoaded.single].find(id => id && availableVersions().some(v => v.id === id)) || firstAvailable[firstAvailable.length - 1]?.id || null;
    const defaultRight = [prefsLoaded.rightVersion, CONFIG.defaultCompareVersion].find(id => id && availableVersions().some(v => v.id === id) && id !== defaultLeft) || availableVersions().find(v => v.id !== defaultLeft)?.id || defaultLeft;
    prefsState.leftVersion = defaultLeft;
    prefsState.rightVersion = defaultRight;
    session.left = defaultLeft;
    session.right = defaultRight;

    fillViewportSelect();
    wirePaletteEvents();
    wireRecorder();
    wireTopbar();
    ensurePaneDom();
    wireSimulator();
    // v1.2.0: the Notes panel is always visible from the first paint.
    prefsState.notesOpen = true;
    drawerEl.hidden = false;
    onlyCurrentInput.checked = prefsState.onlyCurrent;
    onlyVisibleInput.checked = prefsState.onlyVisible;
    localeHooks.apply = applyLocale;
    localeHooks.rerender = renderAll;
    localeBooted = true;
    applyLocale();
    syncCompareLayoutUI();
    renderAll();

    if (prefsState.split && VERSIONS.length > 1 && defaultLeft && defaultRight) {
      const lv = lookupVersion(defaultLeft), rv = lookupVersion(defaultRight);
      if (lv) loadPane(PANES.left, lv, { scenario: session.lastScenario || undefined });
      if (rv) loadPane(PANES.right, rv, { scenario: session.lastScenario || undefined });
    } else if (defaultLeft) {
      const lv = lookupVersion(defaultLeft);
      if (lv) loadPane(PANES.left, lv, { scenario: session.lastScenario || undefined });
    } else {
      showUnavailable(t('noVersions'));
    }

    // resize observer for pane stages
    if (typeof ResizeObserver === 'function') {
      const ro = new ResizeObserver(() => resizeAll());
      ro.observe(panesEl);
      // The drawer showing / hiding changes the stage width; watch it too so
      // connectors & pane scaling settle in the same layout pass.
      try { ro.observe(drawerEl); } catch { /* ignore */ }
      // Showing / hiding / repositioning the docked simulator bar resizes #stage too.
      try { if (controlsPanel) ro.observe(controlsPanel); } catch { /* ignore */ }
    }
    initSync();
    detect();
  }

  boot();
})();
