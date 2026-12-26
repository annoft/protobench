/* TaskPulse v1 — 经典列表基线
 * Dense table baseline: cramped toolbar, bulky primary CTA, no split drawer,
 * no full board/settings pages. Intentionally omits the shortcuts section.
 */
(function () {
  'use strict';

  var PRIORITY_LABEL = { p0: '阻塞', p1: '高', p2: '普通' };
  var STATUS_LABEL = { todo: '待办', doing: '进行中', done: '已完成' };
  var FILTER_LABEL = { all: '全部', todo: '待办', doing: '进行中', done: '已完成', blocked: '阻塞/高优' };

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
      items: [
        { id: 'b1', title: '支付网关 2.4.0', desc: '灰度切流审批', status: 'doing', owner: '林可' },
        { id: 'b2', title: '退款回调幂等', desc: '补幂等键与重试上限', status: 'todo', owner: '林可' },
        { id: 'b3', title: '订单导出修复', desc: 'CSV 补 UTF-8 BOM', status: 'todo', owner: '周衍' },
        { id: 'b4', title: '优惠券规则评审', desc: '法务与财务确认', status: 'doing', owner: '许宁' },
        { id: 'b5', title: '退款重试机制', desc: '指数退避已上线', status: 'done', owner: '林可' }
      ]
    },
    crowded: {
      label: '高密度压力态',
      tasks: CROWDED_TASKS,
      items: [
        { id: 'b1', title: '支付网关 2.4.0 灰度', desc: '生产切流审批 · 风控阻塞', status: 'doing', owner: '林可' },
        { id: 'b2', title: '重复退款热修复', desc: '幂等键 · 30 分钟窗口', status: 'todo', owner: '林可' },
        { id: 'b3', title: '大促压测预案', desc: '8k QPS · 资源阻塞', status: 'todo', owner: '林可' },
        { id: 'b4', title: '对账任务分片', desc: '月末高峰 · 15 分钟超时', status: 'doing', owner: '周衍' },
        { id: 'b5', title: 'WebView SDK 5.2.1', desc: 'Android + iOS 同步', status: 'todo', owner: '林可' },
        { id: 'b6', title: '工单自动派发', desc: '按金额分级到值班组', status: 'doing', owner: '周衍' }
      ]
    },
    empty: { label: '空态 / 首次引导', tasks: [], items: [] }
  };

  // Working copies so edits never mutate the shared seeds.
  var WORKING = {};
  Object.keys(SCENARIOS).forEach(function (key) {
    WORKING[key] = SCENARIOS[key].tasks.map(function (t) { return Object.assign({}, t, { tags: t.tags.slice() }); });
  });

  var params = new URLSearchParams(location.search);
  var scenarioId = params.get('scenario') || 'normal';
  if (!Object.prototype.hasOwnProperty.call(SCENARIOS, scenarioId)) scenarioId = 'normal';

  var state = { page: 'inbox', section: 'all', selectedId: null, drawerOpen: false, filter: 'all', searchQuery: '' };

  function $(sel, root) { return (root || document).querySelector(sel); }
  function $$(sel, root) { return Array.prototype.slice.call((root || document).querySelectorAll(sel)); }
  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }
  function currentScenario() { return SCENARIOS[scenarioId]; }
  function tasks() { return WORKING[scenarioId]; }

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

  function renderFilters() {
    var all = tasks();
    var filters = ['all', 'todo', 'doing', 'done', 'blocked'];
    $('#tbFilters').innerHTML = filters.map(function (id) {
      var count = all.length;
      if (id === 'todo' || id === 'doing' || id === 'done') count = all.filter(function (t) { return t.status === id; }).length;
      else if (id === 'blocked') count = all.filter(function (t) { return t.priority === 'p0'; }).length;
      var active = state.filter === id;
      return '<button type="button" class="tb-chip' + (active ? ' active' : '') + '" data-pb-id="filter-' + id + '" data-pb-label="筛选：' + FILTER_LABEL[id] + '" data-pb-state="' + (active ? 'active' : 'closed') + '" data-filter="' + id + '" aria-pressed="' + (active ? 'true' : 'false') + '">' +
        FILTER_LABEL[id] + ' <span class="tb-chip-count">' + count + '</span></button>';
    }).join('');
  }

  function renderTable() {
    var list = filteredTasks();
    var empty = $('#tbEmptyState');
    var table = $('#tbTaskTable');
    if (!list.length) {
      table.hidden = true;
      empty.hidden = false;
      var firstTime = tasks().length === 0;
      $('#tbEmptyTitle').textContent = firstTime ? '还没有任务' : '没有符合条件的任务';
      $('#tbEmptyDesc').textContent = firstTime ? '新建第一条任务，开始今天的发布分诊。' : '试试清空搜索词，或切换筛选。';
      var action = $('#tbEmptyAction');
      action.textContent = firstTime ? '新建第一条任务' : '清空筛选';
      action.dataset.pbId = firstTime ? 'empty-new-task' : 'empty-clear-filter';
      action.dataset.pbLabel = firstTime ? '新建第一条任务' : '清空筛选';
      return;
    }
    empty.hidden = true;
    table.hidden = false;
    var body = table.querySelector('tbody');
    body.innerHTML = list.map(function (t) {
      var sel = t.id === state.selectedId;
      return '<tr class="tb-row' + (sel ? ' selected' : '') + '" data-pb-id="row-' + t.id + '" data-pb-label="任务：' + esc(t.title) + '" data-pb-state="' + (sel ? 'selected' : 'closed') + '" data-task-id="' + t.id + '">' +
        '<td><span class="tb-prio tb-prio-' + t.priority + '">' + (PRIORITY_LABEL[t.priority] || t.priority) + '</span></td>' +
        '<td class="tb-title-cell"><span class="tb-title">' + esc(t.title) + '</span><div class="tb-tags">' + t.tags.map(function (g) { return '<span class="tb-tag">#' + esc(g) + '</span>'; }).join('') + '</div></td>' +
        '<td><span class="tb-status tb-status-' + t.status + '">' + STATUS_LABEL[t.status] + '</span></td>' +
        '<td class="tb-owner">' + esc(t.owner) + '</td>' +
        '<td class="tb-due">' + esc(t.due) + '</td>' +
        '<td class="tb-row-actions"><button type="button" class="tb-mini" data-pb-id="done-' + t.id + '" data-pb-label="切换完成：' + esc(t.title) + '" data-toggle="' + t.id + '" data-pb-state="' + (t.status === 'done' ? 'active' : 'closed') + '">' + (t.status === 'done' ? '重新打开' : '完成') + '</button></td>' +
        '</tr>';
    }).join('');
  }

  function renderKpis() {
    var all = tasks();
    $('#kpiDue').textContent = String(all.filter(function (t) { return t.status !== 'done'; }).length);
    $('#kpiDoing').textContent = String(all.filter(function (t) { return t.status === 'doing'; }).length);
    $('#kpiBlocked').textContent = String(all.filter(function (t) { return t.priority === 'p0'; }).length);
  }

  function renderRoute() {
    var isInbox = state.page === 'inbox';
    $('#tbInboxView').hidden = !isInbox;
    $('#tbOtherView').hidden = isInbox;
    if (!isInbox) {
      if (state.page === 'board') {
        $('#tbOtherTitle').textContent = '发布看板（v1 占位）';
        $('#tbOtherDesc').textContent = 'v1 只提供列表；里程碑看板与泳道在 v2 才完整实现。当前情景共 ' + currentScenario().items.length + ' 个发布项。';
        $('#tbOtherList').innerHTML = currentScenario().items.map(function (b) {
          return '<li><b>' + esc(b.title) + '</b> — ' + esc(b.desc) + '（' + (STATUS_LABEL[b.status] || b.status) + '）</li>';
        }).join('') || '<li class="tb-muted">当前情景没有发布项。</li>';
      } else {
        if (state.section === 'shortcuts') {
          $('#tbOtherTitle').textContent = '快捷键设置（v1 未提供）';
          $('#tbOtherDesc').textContent = 'v1 没有独立的快捷键分区，已回退到「工作区设置 · 通用」。';
        } else {
          $('#tbOtherTitle').textContent = '工作区设置 · 通用';
          $('#tbOtherDesc').textContent = '工作区名称、默认视图与通知偏好。v1 仅有基础展示。';
        }
        $('#tbOtherList').innerHTML =
          '<li><b>工作区名称</b> — TaskPulse 发布与待办</li>' +
          '<li><b>默认视图</b> — 收件箱列表（' + esc(currentScenario().label) + '）</li>' +
          '<li><b>通知</b> — 高优任务与企业 IM 提醒（v1 仅展示，不可编辑）</li>';
      }
    }
    $$('#tbPageNav button').forEach(function (btn) {
      var active = btn.dataset.navPage === state.page;
      btn.classList.toggle('active', active);
      btn.setAttribute('aria-pressed', active ? 'true' : 'false');
      btn.dataset.pbState = active ? 'active' : 'closed';
    });
    setBodyRoute();
  }

  function renderAll() {
    renderRoute();
    renderFilters();
    renderKpis();
    renderTable();
    emitState();
  }

  function selectTask(id) {
    state.selectedId = state.selectedId === id ? null : id;
    renderTable();
    emitState();
  }

  function toggleDone(id) {
    var list = tasks();
    for (var i = 0; i < list.length; i++) {
      if (list[i].id === id) { list[i].status = list[i].status === 'done' ? 'todo' : 'done'; break; }
    }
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
    var btn = $('#tbThemeBtn');
    if (btn) {
      btn.setAttribute('aria-pressed', on ? 'true' : 'false');
      btn.dataset.pbState = on ? 'active' : 'closed';
      btn.setAttribute('aria-label', on ? '切换到深色主题' : '切换到浅色主题');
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
    renderAll();
  }

  function newTask() {
    state.page = 'inbox';
    state.section = 'all';
    state.filter = 'all';
    state.searchQuery = '';
    if ($('#tbSearch')) $('#tbSearch').value = '';
    renderAll();
    var input = $('#tbQuickAdd');
    if (input) input.focus();
  }

  // Quick-add: if the input holds text, create that task; otherwise just focus
  // the input so the user can type one.
  function quickAddOrFocus() {
    var input = $('#tbQuickAdd');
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

  /* ---------------------------------------------------------------- *
   * window.ProtobenchDemo adapter
   * ---------------------------------------------------------------- */
  var api = {
    current: function () {
      return {
        page: state.page,
        section: state.section,
        selectedId: state.selectedId,
        drawerOpen: false,
        filter: state.filter,
        searchQuery: state.searchQuery
      };
    },
    go: function (page, section) {
      if (typeof page === 'string' && ['inbox', 'board', 'settings'].indexOf(page) >= 0) state.page = page;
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
        if ($('#tbSearch')) $('#tbSearch').value = state.searchQuery;
      }
      if (typeof next.selectedId === 'string' || next.selectedId === null) state.selectedId = next.selectedId;
      if (typeof next.page === 'string') api.go(next.page, typeof next.section === 'string' ? next.section : state.section);
      else renderAll();
      return true;
    },
    getStateAnchors: function () {
      return { activeFilter: state.filter, drawerOpen: false, selectedTaskId: state.selectedId };
    },
    describeState: function (s) {
      s = s || api.current();
      var parts = [];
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
   * Wiring
   * ---------------------------------------------------------------- */
  function init() {
    setBodyRoute();

    document.addEventListener('click', function (ev) {
      var target = ev.target && ev.target.closest ? ev.target.closest('[data-pb-id], [data-filter], [data-toggle], [data-nav-page]') : null;
      if (!target) return;
      if (target.dataset.navPage) {
        api.go(target.dataset.navPage, '');
        return;
      }
      if (target.id === 'tbThemeBtn') {
        document.documentElement.classList.toggle('light');
        return;
      }
      if (target.dataset.filter) {
        state.filter = target.dataset.filter;
        renderFilters();
        renderTable();
        emitState();
        return;
      }
      if (target.dataset.toggle) {
        toggleDone(target.dataset.toggle);
        return;
      }
      if (target.id === 'tbNewTask') {
        ev.preventDefault();
        newTask();
        return;
      }
      if (target.id === 'tbQuickAddBtn') {
        ev.preventDefault();
        quickAddOrFocus();
        return;
      }
      if (target.id === 'tbEmptyAction') {
        if (target.dataset.pbId === 'empty-new-task') newTask();
        else { state.filter = 'all'; state.searchQuery = ''; if ($('#tbSearch')) $('#tbSearch').value = ''; renderAll(); }
        return;
      }
      if (target.dataset.taskId) {
        selectTask(target.dataset.taskId);
        return;
      }
    });

    if ($('#tbSearch')) {
      $('#tbSearch').addEventListener('input', function (ev) {
        state.searchQuery = ev.target.value;
        renderTable();
        emitState();
      });
    }

    var quick = $('#tbQuickAdd');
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
