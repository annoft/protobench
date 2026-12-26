/* TaskPulse v3 — 紧凑工具栏 + 键盘优先候选版
 * Polished candidate: compact aligned toolbar, crisp status counters, responsive
 * at 1440 / 1280 / 390 with zero horizontal overflow. On narrow screens the card
 * list doubles as the detail inspector (no separate right column).
 */
(function () {
  'use strict';

  var PRIORITY_LABEL = { p0: '阻塞', p1: '高', p2: '普通' };
  var STATUS_LABEL = { todo: '待办', doing: '进行中', done: '已完成' };
  var FILTER_LABEL = { all: '全部', todo: '待办', doing: '进行中', done: '已完成', blocked: '阻塞/高优' };
  var PAGES = ['inbox', 'board', 'settings'];
  var BOARD_LIMIT = 3;

  var NORMAL_TASKS = [
    { id: 'task-101', title: '支付网关 2.4.0 灰度发布开关', priority: 'p0', status: 'doing', tags: ['发布', '支付'], owner: '林可', due: '今天 18:00', notes: '支付团队负责；灰度 5% → 50% → 100%。' },
    { id: 'task-102', title: '订单导出 CSV 编码修复', priority: 'p1', status: 'todo', tags: ['订单', 'Bug'], owner: '周衍', due: '明天', notes: 'Windows 版 Excel 打开出现乱码，需要补 BOM。' },
    { id: 'task-103', title: '优惠券叠加规则评审', priority: 'p1', status: 'doing', tags: ['营销'], owner: '许宁', due: '周四', notes: '满减券与折扣券是否可叠加，先和法务确认文案。' },
    { id: 'task-104', title: '新用户引导页文案校对', priority: 'p2', status: 'todo', tags: ['增长'], owner: '沈夏', due: '周五', notes: '中文与英文两份，英文待母语审校。' },
    { id: 'task-105', title: '退款状态回调重试机制', priority: 'p0', status: 'done', tags: ['支付', '稳定性'], owner: '林可', due: '已上线', notes: '已加入指数退避重试，最多 5 次。' },
    { id: 'task-106', title: '库存预警邮件模板更新', priority: 'p2', status: 'todo', tags: ['运营'], owner: '许宁', due: '下周一', notes: '模板里新增 SKU 缩略图与库存阈值。' }
  ];

  var CROWDED_TASKS = [
    { id: 'task-201', title: '支付网关 2.4.0 灰度发布开关 · 生产环境切流审批仍未完成，需要财务与风控双签', priority: 'p0', status: 'doing', tags: ['发布', '支付', '阻塞', '风控'], owner: '林可', due: '今天 18:00', notes: '阻塞：风控负责人出差，需要代理审批人。' },
    { id: 'task-202', title: '退款状态回调重试机制 · 生产环境出现 3 次重复回调导致重复退款', priority: 'p0', status: 'todo', tags: ['支付', '稳定性', '阻塞', '线上故障'], owner: '林可', due: '今天 12:00', notes: '线上故障：需要幂等键并在 30 分钟内热修复。' },
    { id: 'task-203', title: '订单导出 CSV 编码修复（Windows Excel 乱码）', priority: 'p1', status: 'todo', tags: ['订单', 'Bug', '国际化'], owner: '周衍', due: '明天', notes: '补充 UTF-8 BOM。' },
    { id: 'task-204', title: '优惠券叠加规则评审 · 满减券 + 折扣券 + 会员价 三方口径不一致', priority: 'p0', status: 'doing', tags: ['营销', '规则', '阻塞', '法务'], owner: '许宁', due: '周四', notes: '需要法务与财务同时确认。' },
    { id: 'task-205', title: '新用户引导页文案校对（zh-CN / en-US / ja-JP）', priority: 'p2', status: 'todo', tags: ['增长', '国际化'], owner: '沈夏', due: '周五', notes: '三语校对。' },
    { id: 'task-206', title: '库存预警邮件模板更新 · 新增 SKU 缩略图与阈值字段', priority: 'p2', status: 'todo', tags: ['运营'], owner: '许宁', due: '下周一', notes: '模板字段。' },
    { id: 'task-207', title: '结算对账任务在月末高峰超时（15 分钟窗口）', priority: 'p1', status: 'doing', tags: ['财务', '性能', '稳定性'], owner: '周衍', due: '本周内', notes: '拆分为分片任务。' },
    { id: 'task-208', title: '商家后台搜索纠错：拼音与错别字容错', priority: 'p2', status: 'todo', tags: ['搜索', '商家'], owner: '沈夏', due: '下周三', notes: '接入拼音词典。' },
    { id: 'task-209', title: '发布公告推送频控策略（每用户每日最多 3 条）', priority: 'p1', status: 'doing', tags: ['推送', '规则'], owner: '许宁', due: '周五', notes: '超过频控进入静默队列。' },
    { id: 'task-210', title: 'App 内 WebView 支付 SDK 升级到 5.2.1', priority: 'p1', status: 'todo', tags: ['客户端', '支付'], owner: '林可', due: '下周二', notes: 'Android 与 iOS 同步。' },
    { id: 'task-211', title: '优惠券过期提醒短信模板与退订链接', priority: 'p2', status: 'done', tags: ['营销', '短信'], owner: '沈夏', due: '已上线', notes: '已上线。' },
    { id: 'task-212', title: '退款失败工单自动派发到值班客服组', priority: 'p1', status: 'doing', tags: ['客服', '自动化'], owner: '周衍', due: '今天', notes: '按金额分级。' },
    { id: 'task-213', title: '大促压测：下单链路峰值 8k QPS 预案', priority: 'p0', status: 'todo', tags: ['大促', '性能', '阻塞', '压测'], owner: '林可', due: '周五', notes: '阻塞：压测环境资源未到位。' },
    { id: 'task-214', title: '发票抬头迁移到新版税控服务', priority: 'p1', status: 'todo', tags: ['财务', '发票'], owner: '许宁', due: '下周四', notes: '需要税控服务商配合。' },
    { id: 'task-215', title: '商家入驻审核 SLA 看板埋点', priority: 'p2', status: 'doing', tags: ['商家', '数据'], owner: '沈夏', due: '下周三', notes: '补 4 个埋点事件。' },
    { id: 'task-216', title: '灰度发布日志采样率调整（1% → 10%）', priority: 'p2', status: 'done', tags: ['发布', '可观测性'], owner: '周衍', due: '已上线', notes: '已上线。' },
    { id: 'task-217', title: '跨境结算汇率快照延迟告警', priority: 'p1', status: 'todo', tags: ['支付', '国际化', '告警'], owner: '林可', due: '下周二', notes: '延迟超过 5 分钟告警。' },
    { id: 'task-218', title: '会员积分过期规则文案与客服话术同步', priority: 'p2', status: 'todo', tags: ['客服', '会员'], owner: '许宁', due: '下周五', notes: '同步话术卡片。' }
  ];

  var SCENARIOS = {
    normal: {
      label: '日常工作流',
      tasks: NORMAL_TASKS,
      columns: [
        { id: 'todo', title: '待排期', tone: 'slate', cards: [
          { id: 'card-rel-2', title: '退款回调幂等补丁', meta: '支付核心 · 8 项检查', tag: '阻断', dot: 'blue' },
          { id: 'card-rel-3', title: '订单导出 CSV BOM 修复', meta: '订单后台 · 3 项检查', tag: '常规', dot: 'slate' },
          { id: 'card-rel-4', title: '新用户引导页三语文案', meta: '增长实验 · 待评审', tag: '常规', dot: 'slate' }
        ] },
        { id: 'doing', title: '进行中', tone: 'blue', cards: [
          { id: 'card-rel-1', title: '支付网关 2.4.0 灰度切流', meta: '林可 · 灰度 5% → 50%', tag: '阻断', dot: 'blue' },
          { id: 'card-rel-4b', title: '优惠券叠加规则评审', meta: '许宁 · 等待法务确认', tag: '高风险', dot: 'amber' }
        ] },
        { id: 'done', title: '已发布', tone: 'green', cards: [
          { id: 'card-rel-5', title: '退款重试指数退避', meta: '林可 · 已上线 2.3.8', tag: '已完成', dot: 'green' }
        ] }
      ]
    },
    crowded: {
      label: '高密度压力态',
      tasks: CROWDED_TASKS,
      columns: [
        { id: 'todo', title: '待排期', tone: 'slate', cards: [
          { id: 'card-rel-2', title: '重复退款热修复 · 幂等键缺失', meta: '林可 · 线上故障 · 30 分钟内', tag: '阻断', dot: 'red' },
          { id: 'card-rel-5', title: 'App WebView 支付 SDK 5.2.1', meta: '林可 · Android + iOS', tag: '常规', dot: 'slate' },
          { id: 'card-rel-6', title: '订单导出 CSV BOM 修复', meta: '周衍 · Win Excel 乱码', tag: 'Bug', dot: 'slate' },
          { id: 'card-rel-7', title: '发票抬头迁移新版税控服务', meta: '许宁 · 等待税控服务商', tag: '常规', dot: 'slate' },
          { id: 'card-rel-8', title: '大促压测 8k QPS 预案', meta: '林可 · 环境资源未到位', tag: '阻断', dot: 'red' }
        ] },
        { id: 'doing', title: '进行中', tone: 'blue', cards: [
          { id: 'card-rel-1', title: '支付网关灰度切流审批', meta: '林可 · 风控与财务双签', tag: '阻断', dot: 'red' },
          { id: 'card-rel-3', title: '优惠券叠加规则三方口径', meta: '许宁 · 法务 + 财务', tag: '高风险', dot: 'amber' },
          { id: 'card-rel-4', title: '大促对账任务分片', meta: '周衍 · 月末高峰 15 分钟', tag: '高风险', dot: 'amber' },
          { id: 'card-rel-9', title: '退款失败工单自动派发', meta: '周衍 · 按金额分级', tag: '常规', dot: 'slate' }
        ] },
        { id: 'done', title: '已发布', tone: 'green', cards: [
          { id: 'card-rel-10', title: '优惠券过期提醒短信', meta: '沈夏 · 已上线 2.3.7', tag: '已完成', dot: 'green' },
          { id: 'card-rel-11', title: '灰度日志采样率 1% → 10%', meta: '周衍 · 已上线 2.3.8', tag: '已完成', dot: 'green' }
        ] }
      ]
    },
    empty: { label: '空态 / 首次引导', tasks: [], columns: [] }
  };

  var WORKING = {};
  Object.keys(SCENARIOS).forEach(function (key) {
    WORKING[key] = SCENARIOS[key].tasks.map(function (t) { return Object.assign({}, t, { tags: t.tags.slice() }); });
  });

  var params = new URLSearchParams(location.search);
  var scenarioId = params.get('scenario') || 'normal';
  if (!Object.prototype.hasOwnProperty.call(SCENARIOS, scenarioId)) scenarioId = 'normal';

  var state = { page: 'inbox', section: 'all', selectedId: null, drawerOpen: false, filter: 'all', searchQuery: '' };
  var boardExpanded = {};

  function $(sel, root) { return (root || document).querySelector(sel); }
  function $$(sel, root) { return Array.prototype.slice.call((root || document).querySelectorAll(sel)); }
  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }
  function currentScenario() { return SCENARIOS[scenarioId]; }
  function tasks() { return WORKING[scenarioId]; }
  function findTask(id) {
    var list = tasks();
    for (var i = 0; i < list.length; i++) if (list[i].id === id) return list[i];
    return null;
  }

  function filteredTasks() {
    var list = tasks().slice();
    if (state.filter === 'todo' || state.filter === 'doing' || state.filter === 'done') {
      list = list.filter(function (t) { return t.status === state.filter; });
    } else if (state.filter === 'blocked') {
      list = list.filter(function (t) { return t.priority === 'p0'; });
    }
    var q = (state.searchQuery || '').trim().toLowerCase();
    if (q) {
      list = list.filter(function (t) {
        return (t.title + ' ' + t.tags.join(' ') + ' ' + t.owner + ' ' + t.id).toLowerCase().indexOf(q) >= 0;
      });
    }
    return list;
  }

  function setBodyRoute() {
    document.body.setAttribute('data-pb-page', state.page);
    document.body.setAttribute('data-pb-section', state.section);
    document.body.setAttribute('data-scenario', scenarioId);
  }

  function emitState() {
    try {
      var detail = { state: api.current() };
      document.dispatchEvent(new CustomEvent('protobench:statechange', { bubbles: true, detail: detail }));
      window.dispatchEvent(new CustomEvent('protobench:statechange', { detail: detail }));
    } catch (e) { /* ignore */ }
  }

  function prioBadge(p, text) {
    return '<span class="ta-prio ta-prio-' + p + '">' + (text || PRIORITY_LABEL[p] || p) + '</span>';
  }

  /* ---------------------------------------------------------------- *
   * Renderers
   * ---------------------------------------------------------------- */
  function renderCounters() {
    var all = tasks();
    var done = all.filter(function (t) { return t.status === 'done'; }).length;
    $('#taCountAll').textContent = String(all.length);
    $('#taCountOpen').textContent = String(all.filter(function (t) { return t.status !== 'done'; }).length);
    $('#taCountBlocked').textContent = String(all.filter(function (t) { return t.priority === 'p0' && t.status !== 'done'; }).length);
    $('#taCountDone').textContent = String(done);
  }

  function renderFilters() {
    var all = tasks();
    var filters = ['all', 'todo', 'doing', 'done', 'blocked'];
    $('#taFilters').innerHTML = filters.map(function (id) {
      var count = all.length;
      if (id === 'todo' || id === 'doing' || id === 'done') count = all.filter(function (t) { return t.status === id; }).length;
      else if (id === 'blocked') count = all.filter(function (t) { return t.priority === 'p0'; }).length;
      var active = state.filter === id;
      return '<button type="button" class="ta-chip' + (active ? ' active' : '') + '" data-pb-id="filter-' + id + '" data-pb-label="筛选：' + FILTER_LABEL[id] + '" data-pb-state="' + (active ? 'active' : 'closed') + '" data-filter="' + id + '" aria-pressed="' + (active ? 'true' : 'false') + '">' +
        '<span class="ta-chip-label">' + FILTER_LABEL[id] + '</span><span class="ta-chip-count">' + count + '</span></button>';
    }).join('');
  }

  function renderList() {
    var list = filteredTasks();
    var listEl = $('#taTaskList');
    var empty = $('#taEmptyState');
    if (!list.length) {
      listEl.innerHTML = '';
      empty.hidden = false;
      var firstTime = tasks().length === 0;
      $('#taEmptyTitle').textContent = firstTime ? '还没有任务' : '没有符合条件的任务';
      $('#taEmptyDesc').textContent = firstTime ? '新建第一条任务，或用快捷键 n 快速添加。' : '试试清空搜索词，或切换筛选。';
      var action = $('#taEmptyAction');
      action.textContent = firstTime ? '新建第一条任务' : '清空筛选';
      action.dataset.pbId = firstTime ? 'empty-new-task' : 'empty-clear-filter';
      action.dataset.pbLabel = firstTime ? '新建第一条任务' : '清空筛选';
      renderInspector();
      return;
    }
    empty.hidden = true;
    listEl.innerHTML = list.map(function (t, idx) {
      var sel = t.id === state.selectedId;
      return '<li class="ta-card' + (sel ? ' selected' : '') + '" role="option" tabindex="0" aria-selected="' + (sel ? 'true' : 'false') + '" data-pb-id="row-' + t.id + '" data-pb-label="任务卡片：' + esc(t.title) + '" data-pb-state="' + (sel ? 'selected' : 'closed') + '" data-task-id="' + t.id + '">' +
        '<span class="ta-card-index" aria-hidden="true">' + (idx + 1) + '</span>' +
        '<div class="ta-card-main">' +
          '<div class="ta-card-top">' + prioBadge(t.priority) + '<span class="ta-card-title">' + esc(t.title) + '</span></div>' +
          '<div class="ta-card-meta"><span>' + esc(t.owner) + '</span><span class="ta-dot">·</span><span>' + esc(t.due) + '</span>' +
            '<span class="ta-card-status ta-status-' + t.status + '">' + STATUS_LABEL[t.status] + '</span></div>' +
          '<div class="ta-tags">' + t.tags.map(function (g) { return '<span class="ta-tag">#' + esc(g) + '</span>'; }).join('') + '</div>' +
        '</div>' +
        '<div class="ta-card-side">' +
          '<button type="button" class="ta-iconbtn" data-pb-id="done-' + t.id + '" data-pb-label="切换完成：' + esc(t.title) + '" data-toggle="' + t.id + '" data-pb-state="' + (t.status === 'done' ? 'active' : 'closed') + '" aria-label="切换完成">' + (t.status === 'done' ? '↺' : '✓') + '</button>' +
          '<span class="ta-status-dot ta-status-dot-' + t.status + '" aria-hidden="true"></span>' +
        '</div>' +
      '</li>';
    }).join('');
    renderInspector();
  }

  function renderInspector() {
    var panel = $('#taDrawer');
    var task = state.selectedId ? findTask(state.selectedId) : null;
    var open = !!state.drawerOpen && !!task;
    if (open) {
      panel.setAttribute('data-pb-overlay', 'open');
      panel.hidden = false;
      $('#taDrawerTitle').textContent = task.title;
      $('#taDrawerBody').innerHTML =
        '<div class="ta-drawer-meta">' + prioBadge(task.priority) +
          '<span class="ta-drawer-state ta-status-' + task.status + '">' + STATUS_LABEL[task.status] + '</span>' +
          '<span class="ta-drawer-id">' + esc(task.id) + '</span></div>' +
        '<p class="ta-drawer-notes">' + esc(task.notes || '暂无补充说明。') + '</p>' +
        '<dl class="ta-drawer-grid">' +
          '<div><dt>负责人</dt><dd>' + esc(task.owner) + '</dd></div>' +
          '<div><dt>截止</dt><dd>' + esc(task.due) + '</dd></div>' +
          '<div><dt>标签</dt><dd>' + task.tags.map(function (g) { return '<span class="ta-tag">#' + esc(g) + '</span>'; }).join(' ') + '</dd></div>' +
        '</dl>' +
        '<div class="ta-drawer-actions">' +
          '<button type="button" class="ta-btn ta-btn-primary" data-pb-id="drawer-toggle-done" data-pb-label="抽屉：切换完成" data-toggle="' + task.id + '">' + (task.status === 'done' ? '重新打开' : '标记完成') + '</button>' +
          '<button type="button" class="ta-btn" data-pb-id="drawer-close" data-pb-label="关闭详情抽屉" data-drawer-close="1">关闭</button>' +
        '</div>';
      var toggle = $('#taDrawerToggle');
      if (toggle) toggle.setAttribute('aria-pressed', 'true');
    } else {
      panel.removeAttribute('data-pb-overlay');
      panel.hidden = true;
      var toggle2 = $('#taDrawerToggle');
      if (toggle2) toggle2.setAttribute('aria-pressed', 'false');
    }
  }

  function renderBoard() {
    var cols = currentScenario().columns;
    var board = $('#taBoard');
    var empty = $('#taBoardEmpty');
    if (!cols.length) {
      board.innerHTML = '';
      empty.hidden = false;
      return;
    }
    empty.hidden = true;
    board.innerHTML = cols.map(function (col) {
      var expanded = !!boardExpanded[col.id];
      var hiddenCount = expanded ? 0 : Math.max(0, col.cards.length - BOARD_LIMIT);
      var shown = expanded ? col.cards : col.cards.slice(0, BOARD_LIMIT);
      var more = hiddenCount > 0
        ? '<button type="button" class="ta-more" data-board-more="' + col.id + '" data-pb-id="board-more-' + col.id + '" data-pb-label="展开更多：' + esc(col.title) + '">还有 ' + hiddenCount + ' 项 · 展开</button>'
        : (expanded && col.cards.length > BOARD_LIMIT
          ? '<button type="button" class="ta-more" data-board-less="' + col.id + '" data-pb-id="board-less-' + col.id + '" data-pb-label="收起：' + esc(col.title) + '">收起</button>'
          : '');
      return '<section class="ta-col ta-col-' + col.tone + '" data-pb-id="board-col-' + col.id + '" data-pb-label="看板列：' + esc(col.title) + '">' +
        '<header class="ta-col-head" data-pb-id="board-col-head-' + col.id + '" data-pb-label="列头：' + esc(col.title) + '">' +
          '<h3>' + esc(col.title) + '</h3><span class="ta-col-count">' + col.cards.length + '</span>' +
        '</header>' +
        '<div class="ta-col-cards">' +
          shown.map(function (card) {
            return '<article class="ta-bcard" tabindex="0" data-pb-id="' + card.id + '" data-pb-label="发布卡片：' + esc(card.title) + '">' +
              '<div class="ta-bcard-tag"><span class="ta-bdot ta-bdot-' + card.dot + '"></span>' + esc(card.tag) + '</div>' +
              '<h4 class="ta-bcard-title">' + esc(card.title) + '</h4>' +
              '<p class="ta-bcard-meta">' + esc(card.meta) + '</p>' +
            '</article>';
          }).join('') +
          more +
        '</div>' +
      '</section>';
    }).join('');
  }

  function renderSettings() {
    var isShortcuts = state.section === 'shortcuts';
    $$('#taSettingsTabs button').forEach(function (b) {
      var active = b.dataset.settingsTab === (isShortcuts ? 'shortcuts' : 'general');
      b.classList.toggle('active', active);
      b.setAttribute('aria-selected', active ? 'true' : 'false');
      b.dataset.pbState = active ? 'active' : 'closed';
    });
    $$('[data-settings-panel]').forEach(function (el) {
      el.hidden = el.dataset.settingsPanel !== (isShortcuts ? 'shortcuts' : 'general');
    });
  }

  function renderRoute() {
    var pages = { inbox: $('#taInboxView'), board: $('#taBoardView'), settings: $('#taSettingsView') };
    Object.keys(pages).forEach(function (key) { pages[key].hidden = key !== state.page; });
    $$('#taNav button').forEach(function (btn) {
      var active = btn.dataset.navPage === state.page;
      btn.classList.toggle('active', active);
      btn.setAttribute('aria-pressed', active ? 'true' : 'false');
      btn.dataset.pbState = active ? 'active' : 'closed';
    });
    setBodyRoute();
  }

  function renderAll() {
    renderRoute();
    renderCounters();
    renderFilters();
    renderList();
    renderBoard();
    renderSettings();
    emitState();
  }

  /* ---------------------------------------------------------------- *
   * Actions
   * ---------------------------------------------------------------- */
  function selectTask(id) {
    state.selectedId = id;
    renderList();
    emitState();
  }

  function toggleDrawer() {
    if (!state.selectedId && filteredTasks().length) state.selectedId = filteredTasks()[0].id;
    if (!state.selectedId) return;
    state.drawerOpen = !state.drawerOpen;
    renderList();
    emitState();
  }

  function toggleDone(id) {
    var t = findTask(id);
    if (!t) return;
    t.status = t.status === 'done' ? 'todo' : 'done';
    renderAll();
  }

  /* ---------------------------------------------------------------- *
   * Demo Simulator (off-canvas mock controls; zero UI inside the page)
   * ---------------------------------------------------------------- */
  var simSeq = 0;
  var SIM_BURST_SEEDS = [
    { title: '发布回滚演练：灰度批次中止与流量回切', priority: 'p0', status: 'todo', tags: ['发布', '应急'], owner: '林可', due: '今天 20:00', notes: '演练回切脚本与值班通知。' },
    { title: '结算渠道对账文件补跑（昨日缺 2 个批次）', priority: 'p1', status: 'doing', tags: ['财务', '对账'], owner: '周衍', due: '明天', notes: '补跑后核对差额。' },
    { title: '商家入驻资料 OCR 识别字段错位', priority: 'p1', status: 'todo', tags: ['商家', 'Bug'], owner: '沈夏', due: '周四', notes: '营业执照编号与有效期列错位。' },
    { title: '推送触达频控灰度（每用户每日 3 条）', priority: 'p2', status: 'doing', tags: ['推送', '增长'], owner: '许宁', due: '周五', notes: '先对 5% 用户开放。' },
    { title: '会员积分过期提醒文案与客服话术同步', priority: 'p2', status: 'todo', tags: ['客服', '会员'], owner: '许宁', due: '下周一', notes: '同步话术卡片与 FAQ。' }
  ];

  function simLightOn() { return document.documentElement.classList.contains('light'); }
  function applySimTheme(on) {
    document.documentElement.classList.toggle('light', !!on);
    var btn = $('#taThemeBtn');
    if (btn) {
      btn.setAttribute('aria-pressed', on ? 'true' : 'false');
      btn.dataset.pbState = on ? 'active' : 'closed';
      btn.textContent = on ? '深色' : '主题';
    }
  }
  function simAddTasks(count) {
    var list = tasks();
    for (var i = 0; i < count; i++) {
      simSeq++;
      var seed = count > 1
        ? SIM_BURST_SEEDS[(simSeq - 1) % SIM_BURST_SEEDS.length]
        : {
            title: '模拟新增高优任务 #' + simSeq + '：生产退款回调幂等修复',
            priority: 'p0', status: 'todo', tags: ['发布', '阻塞', '高优'], owner: '林可',
            due: '今天 18:00', notes: '演示模拟注入：需补充幂等键并回归验证。'
          };
      list.push({
        id: 'task-sim-' + simSeq + '-' + count,
        title: seed.title + '（模拟 #' + simSeq + '）',
        priority: seed.priority, status: seed.status, tags: seed.tags.slice(),
        owner: seed.owner, due: seed.due, notes: seed.notes
      });
    }
    renderAll();
  }
  function simReset() {
    simSeq = 0;
    WORKING[scenarioId] = SCENARIOS[scenarioId].tasks.map(function (t) { return Object.assign({}, t, { tags: t.tags.slice() }); });
    state.selectedId = null;
    state.drawerOpen = false;
    renderAll();
  }

  function moveSelection(delta) {
    var list = filteredTasks();
    if (!list.length) return;
    var idx = -1;
    for (var i = 0; i < list.length; i++) if (list[i].id === state.selectedId) { idx = i; break; }
    var next = idx < 0 ? 0 : Math.max(0, Math.min(list.length - 1, idx + delta));
    state.selectedId = list[next].id;
    renderList();
    emitState();
    var el = document.querySelector('[data-pb-id="row-' + state.selectedId + '"]');
    if (el && el.scrollIntoView) { try { el.scrollIntoView({ block: 'nearest' }); } catch (e) { /* ignore */ } }
  }

  function newTask() {
    state.page = 'inbox';
    state.section = 'all';
    state.filter = 'all';
    state.searchQuery = '';
    if ($('#taSearch')) $('#taSearch').value = '';
    renderAll();
    var input = $('#taQuickAdd');
    if (input) input.focus();
  }

  // Quick-add: if the input holds text, create that task; otherwise just focus
  // the input so the user can type one.
  function quickAddOrFocus() {
    var input = $('#taQuickAdd');
    if (!input) return;
    var val = input.value.trim();
    if (!val) { input.focus(); return; }
    var list = tasks();
    if (state.page !== 'inbox') api.go('inbox', 'all');
    list.unshift({ id: 'task-' + (900 + list.length + 1), title: val, priority: 'p2', status: 'todo', tags: ['新建'], owner: '我', due: '待定', notes: '' });
    input.value = '';
    renderAll();
    input.focus();
  }

  function toggleTheme() {
    var on = document.documentElement.classList.toggle('light');
    var btn = $('#taThemeBtn');
    if (btn) {
      btn.setAttribute('aria-pressed', on ? 'true' : 'false');
      btn.dataset.pbState = on ? 'active' : 'closed';
      btn.textContent = on ? '深色' : '主题';
    }
  }

  // Clicking a task card selects it and opens its detail drawer (mouse path);
  // the Enter hotkey keeps toggling the drawer for the selected task.
  var notifySetting = true;

  function openTaskDetail(id) {
    state.selectedId = id;
    state.drawerOpen = true;
    renderList();
    emitState();
  }

  function toggleNotifySetting() {
    var btn = $('[data-pb-id="setting-notify-toggle"]');
    if (!btn) {
      notifySetting = !notifySetting;
      return;
    }
    notifySetting = btn.getAttribute('aria-pressed') !== 'true';
    btn.setAttribute('aria-pressed', notifySetting ? 'true' : 'false');
    btn.dataset.pbState = notifySetting ? 'active' : 'closed';
    btn.textContent = notifySetting ? '已开启' : '已关闭';
  }

  function switchPage(page) {
    if (PAGES.indexOf(page) < 0) return;
    state.page = page;
    if (page === 'inbox') state.section = 'all';
    if (page === 'board') state.section = 'release';
    if (page === 'settings' && state.section !== 'shortcuts') state.section = 'general';
    renderAll();
  }

  /* ---------------------------------------------------------------- *
   * window.ProtobenchDemo adapter
   * ---------------------------------------------------------------- */
  var api = {
    current: function () {
      return {
        page: state.page,
        section: state.section,
        selectedId: state.selectedId,
        drawerOpen: state.drawerOpen,
        filter: state.filter,
        searchQuery: state.searchQuery
      };
    },
    go: function (page, section) {
      if (typeof page === 'string' && PAGES.indexOf(page) >= 0) state.page = page;
      if (typeof section === 'string') state.section = section;
      if (state.page === 'inbox') state.section = 'all';
      if (state.page === 'board') state.section = 'release';
      if (state.page === 'settings') state.section = state.section === 'shortcuts' ? 'shortcuts' : 'general';
      renderAll();
      return true;
    },
    restore: function (next) {
      next = next || {};
      if (typeof next.filter === 'string') state.filter = next.filter;
      if (typeof next.searchQuery === 'string') {
        state.searchQuery = next.searchQuery;
        if ($('#taSearch')) $('#taSearch').value = state.searchQuery;
      }
      if (typeof next.selectedId === 'string' || next.selectedId === null) state.selectedId = next.selectedId;
      if (typeof next.drawerOpen === 'boolean') state.drawerOpen = next.drawerOpen;
      if (typeof next.page === 'string') api.go(next.page, typeof next.section === 'string' ? next.section : state.section);
      else renderAll();
      return true;
    },
    getStateAnchors: function () {
      return { activeFilter: state.filter, drawerOpen: state.drawerOpen, selectedTaskId: state.selectedId };
    },
    describeState: function (s) {
      s = s || api.current();
      var parts = [];
      if (s.drawerOpen) parts.push('详情抽屉展开');
      if (s.selectedId) parts.push('已选中任务 ' + s.selectedId);
      parts.push('筛选:' + (FILTER_LABEL[s.filter] || s.filter || '全部'));
      if (s.searchQuery) parts.push('搜索:' + s.searchQuery);
      return parts.join(' · ');
    },
    getControls: function () {
      return [
        { id: 'sim-add-urgent', kind: 'action', label: '模拟新增 1 条高优任务', labelEn: 'Simulate +1 urgent task', group: '列表数据', groupEn: 'List data', pages: ['inbox', 'board'] },
        { id: 'sim-burst-5', kind: 'action', label: '模拟涌入 5 条任务', labelEn: 'Simulate +5 tasks burst', group: '列表数据', groupEn: 'List data', pages: ['inbox', 'board'] },
        { id: 'sim-toggle-theme', kind: 'toggle', label: '浅色主题预览', labelEn: 'Light theme preview', group: '外观', groupEn: 'Appearance', value: simLightOn() },
        { id: 'sim-reset', kind: 'action', label: '重置模拟数据', labelEn: 'Reset mock data', group: '列表数据', groupEn: 'List data', tone: 'danger' }
      ];
    },
    runControl: function (id, value) {
      if (id === 'sim-add-urgent') { simAddTasks(1); return true; }
      if (id === 'sim-burst-5') { simAddTasks(5); return true; }
      if (id === 'sim-toggle-theme') { applySimTheme(typeof value === 'boolean' ? value : !simLightOn()); return true; }
      if (id === 'sim-reset') { simReset(); return true; }
      return false;
    }
  };
  window.ProtobenchDemo = api;

  /* ---------------------------------------------------------------- *
   * Keyboard shortcuts
   * ---------------------------------------------------------------- */
  function isTyping(target) {
    if (!target || !target.tagName) return false;
    var tag = target.tagName.toLowerCase();
    return tag === 'input' || tag === 'textarea' || tag === 'select' || target.isContentEditable;
  }

  document.addEventListener('keydown', function (ev) {
    if (ev.defaultPrevented) return;
    if (ev.altKey && !ev.ctrlKey && !ev.metaKey && !ev.shiftKey) {
      if (ev.key === '1') { ev.preventDefault(); switchPage('inbox'); return; }
      if (ev.key === '2') { ev.preventDefault(); switchPage('board'); return; }
      if (ev.key === '3') { ev.preventDefault(); switchPage('settings'); return; }
      if (ev.key === 'ArrowDown' || ev.key === 'ArrowUp') {
        ev.preventDefault();
        moveSelection(ev.key === 'ArrowDown' ? 1 : -1);
        return;
      }
      return;
    }
    if (isTyping(ev.target)) {
      if (ev.key === 'Escape' && ev.target.id === 'taSearch') {
        state.searchQuery = '';
        ev.target.value = '';
        renderList();
        emitState();
        ev.target.blur();
      }
      return;
    }
    if (ev.ctrlKey || ev.metaKey || ev.altKey) return;
    if (state.page === 'inbox') {
      if (ev.key === 'j' || ev.key === 'ArrowDown') { ev.preventDefault(); moveSelection(1); return; }
      if (ev.key === 'k' || ev.key === 'ArrowUp') { ev.preventDefault(); moveSelection(-1); return; }
      if (ev.key === 'Enter') { ev.preventDefault(); toggleDrawer(); return; }
      if (ev.key === ' ' || ev.key === 'Spacebar') {
        ev.preventDefault();
        if (state.selectedId) toggleDone(state.selectedId);
        return;
      }
    }
    if (ev.key === 'n') { ev.preventDefault(); newTask(); return; }
    if (ev.key === 'Escape') {
      if (state.drawerOpen) { state.drawerOpen = false; renderList(); emitState(); return; }
      if (state.searchQuery) {
        state.searchQuery = '';
        if ($('#taSearch')) $('#taSearch').value = '';
        renderList();
        emitState();
      }
    }
  });

  /* ---------------------------------------------------------------- *
   * Wiring
   * ---------------------------------------------------------------- */
  function init() {
    setBodyRoute();

    document.addEventListener('click', function (ev) {
      var target = ev.target && ev.target.closest ? ev.target.closest('[data-pb-id], [data-filter], [data-toggle], [data-nav-page], [data-settings-tab], [data-drawer-close], [data-board-more], [data-board-less]') : null;
      if (!target) return;
      if (target.dataset.boardMore) { boardExpanded[target.dataset.boardMore] = true; renderBoard(); return; }
      if (target.dataset.boardLess) { boardExpanded[target.dataset.boardLess] = false; renderBoard(); return; }
      if (target.dataset.navPage) { switchPage(target.dataset.navPage); return; }
      if (target.dataset.settingsTab) { api.go('settings', target.dataset.settingsTab); return; }
      if (target.dataset.drawerClose) { state.drawerOpen = false; renderList(); emitState(); return; }
      if (target.dataset.filter) {
        state.filter = target.dataset.filter;
        renderFilters();
        renderList();
        emitState();
        return;
      }
      if (target.dataset.toggle) { toggleDone(target.dataset.toggle); return; }
      if (target.dataset.pbId === 'setting-notify-toggle') { toggleNotifySetting(); return; }
      if (target.id === 'taNewTask') { ev.preventDefault(); newTask(); return; }
      if (target.id === 'taQuickAddBtn') { ev.preventDefault(); quickAddOrFocus(); return; }
      if (target.id === 'taEmptyAction') {
        if (target.dataset.pbId === 'empty-new-task') newTask();
        else { state.filter = 'all'; state.searchQuery = ''; if ($('#taSearch')) $('#taSearch').value = ''; renderAll(); }
        return;
      }
      if (target.id === 'taDrawerToggle') { toggleDrawer(); return; }
      if (target.dataset.taskId) { openTaskDetail(target.dataset.taskId); return; }
      if (target.id === 'taThemeBtn') { toggleTheme(); return; }
    });

    $('#taSearch').addEventListener('input', function (ev) {
      state.searchQuery = ev.target.value;
      renderList();
      emitState();
    });

    var quick = $('#taQuickAdd');
    if (quick) {
      quick.addEventListener('keydown', function (ev) {
        if (ev.key !== 'Enter') return;
        ev.preventDefault();
        quickAddOrFocus();
      });
    }

    renderAll();
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
