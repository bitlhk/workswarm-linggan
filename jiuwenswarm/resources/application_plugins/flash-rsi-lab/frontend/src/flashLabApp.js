import { collectDraft, collectHistoricalDraft } from './flashLabForm.js';
import { createEventPoller } from './flashLabPolling.js';
import {
  capabilityNotes,
  viewModel,
  normalizeDetailTo100Scale,
  normalizeRubricIrToCategory100,
  allocateProportional100,
  parameterRows,
  formatRedlineSummary,
  formatEvidenceBasis,
  formatDecisionText,
  formatVersionBizTitle,
  formatGateHeadline,
  formatFailureSummary,
  outcomeBizLabel,
} from './flashLabPresentation.js';
import { initialRunState, ORTHOGONAL_STRATEGIES, computeSlotAllocations, extractProgressFromEvents } from './flashLabState.js';
import { renderBizContent, renderBizMarkdown, renderDialogueComparison, renderReportSandbox, renderRowAlignedDialogueDiff } from './flashLabBizRender.js';
import { renderEvolutionFlowchart } from './flashLabFlowchart.js';
import { renderUpgradeDrawer, UPGRADE_STATE_LABELS, deriveUpgradeState } from './flashLabUpgrade.js';
import { saveExportArtifact } from './flashLabExport.js';
import { buildLiveProgressModel, renderLiveProgressSection } from './flashLabLiveProgress.js';
import {
  computeDimensionDiffs,
  extractExpectedImpact,
  extractFocusExcerpt,
  extractProposalSummary,
  extractRuleFiles,
  parseUnifiedDiff,
  summarizeDialogueDiff,
  summarizeDocumentDiff,
} from './flashLabDiffSummary.js';

const active = new Set(['queued', 'running', 'stopping']);
const labels = { created: '已创建 · 尚未开始', queued: '排队中', running: '运行中', stopping: '正在停止', completed: '已结束', failed: '失败', terminated: '已确认停止', incomplete: '记录不完整', unknown: '状态未知' };
const checks = ['executions_complete', 'conditions_comparable', 'scope_valid', 'source_unchanged', 'output_valid', 'evidence_complete'];
const known = value => value === null || value === undefined ? '未知' : typeof value === 'object' ? JSON.stringify(value) : String(value);
const json = value => JSON.stringify(value ?? null, null, 2);
function ensure(payload) {
  if (payload?.success === false) throw Object.assign(new Error(`${payload.code ?? 'LAB_ERROR'}：${payload.error ?? '请求失败'}`), { code: payload.code });
  return payload ?? {};
}

export function createLabApp({ window, root, api, pollDelay = 1500 }) {
  const doc = root.ownerDocument;
  const el = (tag, attrs = {}, ...children) => {
    const node = doc.createElement(tag);
    for (const [key, value] of Object.entries(attrs)) {
      if (key === 'class') node.className = value;
      else if (key.startsWith('on')) node.addEventListener(key.slice(2), value);
      else if (key in node && !key.startsWith('aria') && !key.startsWith('data-') && key !== 'form') node[key] = value;
      else node.setAttribute(key, value);
    }
    for (const child of children.flat()) if (child !== undefined && child !== null) node.append(child.nodeType ? child : doc.createTextNode(String(child)));
    return node;
  };
  const svgIcon = (name, cls = 'fr-icon') => {
    const ns = 'http://www.w3.org/2000/svg';
    const svg = doc.createElementNS(ns, 'svg');
    svg.setAttribute('class', cls);
    svg.setAttribute('viewBox', '0 0 24 24');
    svg.setAttribute('fill', 'none');
    svg.setAttribute('stroke', 'currentColor');
    svg.setAttribute('stroke-width', '1.7');
    svg.setAttribute('stroke-linecap', 'round');
    svg.setAttribute('stroke-linejoin', 'round');
    svg.setAttribute('aria-hidden', 'true');
    const addPath = (tag, attrs) => {
      const node = doc.createElementNS(ns, tag);
      for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, String(v));
      svg.appendChild(node);
    };
    const specs = {
      spark: [['path', { d: 'M12 3l1.9 4.6L18.5 9.5l-4.6 1.9L12 16l-1.9-4.6L5.5 9.5l4.6-1.9Z' }], ['path', { d: 'M19 15l.9 2.1L22 18l-2.1.9L19 21l-.9-2.1L16 18l2.1-.9Z' }]],
      trend: [['polyline', { points: '3 17 9 11 13 15 21 7' }], ['polyline', { points: '14 7 21 7 21 14' }]],
      shield: [['path', { d: 'M12 3l7 3v5c0 4.5-3 8.4-7 10-4-1.6-7-5.5-7-10V6Z' }], ['path', { d: 'M12 8v4' }], ['path', { d: 'M12 16h.01' }]],
      file: [['path', { d: 'M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8Z' }], ['polyline', { points: '14 2 14 8 20 8' }], ['line', { x1: 8, y1: 13, x2: 16, y2: 13 }], ['line', { x1: 8, y1: 17, x2: 13, y2: 17 }]],
      check: [['polyline', { points: '20 6 9 17 4 12' }]],
      scale: [['line', { x1: 12, y1: 3, x2: 12, y2: 21 }], ['path', { d: 'M5 21h14' }], ['path', { d: 'M5 7h14' }], ['path', { d: 'M3 13l2-6 2 6a2.5 2.5 0 0 1-4 0Z' }], ['path', { d: 'M17 13l2-6 2 6a2.5 2.5 0 0 1-4 0Z' }]],
      refresh: [['polyline', { points: '23 4 23 10 17 10' }], ['polyline', { points: '1 20 1 14 7 14' }], ['path', { d: 'M3.5 9a9 9 0 0 1 14.8-3.4L23 10' }], ['path', { d: 'M20.5 15a9 9 0 0 1-14.8 3.4L1 14' }]],
      revert: [['polyline', { points: '9 14 4 9 9 4' }], ['path', { d: 'M4 9h10.5a5.5 5.5 0 0 1 0 11H11' }]],
      clock: [['circle', { cx: 12, cy: 12, r: 9 }], ['polyline', { points: '12 7 12 12 15.5 14' }]],
      moon: [['path', { d: 'M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9Z' }]],
      sun: [['circle', { cx: 12, cy: 12, r: 4 }], ['path', { d: 'M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41' }]],
      prism: [['polygon', { points: '12 2 21 7 21 17 12 22 3 17 3 7 12 2' }], ['line', { x1: 12, y1: 22, x2: 12, y2: 12 }], ['polyline', { points: '21 7 12 12 3 7' }]],
    };
    for (const [tag, attrs] of (specs[name] ?? specs.spark)) addPath(tag, attrs);
    return svg;
  };
  const button = (text, fn, attrs = {}) => el('button', { type: 'button', class: 'btn ghost small', onclick: fn, ...attrs }, ...(Array.isArray(text) ? text : [text]));
  const panel = (title, ...children) => el('section', { class: 'panel' }, el('div', { class: 'panel-head' }, el('h2', {}, title)), el('div', { class: 'lab-panel-body' }, ...children));
  const pre = data => el('pre', { class: 'lab-pre' }, typeof data === 'string' ? data : json(data));
  const hint = text => el('p', { class: 'hint' }, text);
  let bootstrap = {}, meta = {}, generation = 0, poller = null, destroyed = false;
  let rows = [], cursor = 0, hasMore = false, draft = null, formRevision = 0;
  let draftValues = {}, route = '', loading = false;
  const pageParams = new URL(window.location.href).searchParams;
  let handoffSession = pageParams.get('source_session') || pageParams.get('session_id') || '';
  const receipts = new Map(), eventStates = new Map();
  const callRecords = new Map(), artifactViews = new Map(), openDetails = new Map(), autoLoadedArtifacts = new Set();
  let retryPrefill = null, confirmStopOpen = false, upgradePollTimer = null;
  function persistedDetails(key, attrs = {}, ...children) {
    const fullKey = `${currentRun}:${key}`;
    const isOpen = openDetails.has(fullKey) ? Boolean(openDetails.get(fullKey)) : Boolean(attrs.open);
    const node = el('details', { ...attrs, 'data-details-key': key, open: isOpen }, ...children);
    node.addEventListener('toggle', () => { openDetails.set(fullKey, Boolean(node.open)); });
    return node;
  }
  let detail = null, detailStatus = 'unknown', currentRun = '', detailState = initialRunState(), incompleteTail = false;
  let selectedVersionRef = null, selectedDimId = null, showRawJson = false, detailTab = 'why', dialogueFilterMode = 'changed', runPageTab = 'result', publishMode = 'hot';
  let upgradeOpen = false, upgradeStatus = null, upgradePreflight = null, upgradeChecks = {}, upgradeBusy = false, upgradeError = '';
  const scale100RowCache = new Map();
  try { for (const [key, value] of Object.entries(JSON.parse(window.sessionStorage.getItem('flashLabCreated') || '{}'))) receipts.set(key, value); } catch { /* Storage may be disabled. */ }
  function saveReceipt(receipt) { receipts.set(receipt.run_id, receipt); try { window.sessionStorage.setItem('flashLabCreated', JSON.stringify(Object.fromEntries(receipts))); } catch { /* The current page retains the receipt. */ } }
  const status = el('div', { class: 'health-strip', role: 'status', 'aria-live': 'polite', hidden: true });
  const staticTopbar = doc.getElementById('flashStaticTopbar');
  staticTopbar?.querySelector('#hostState')?.remove();
  const content = el('main', { class: 'layout lab-layout' });
  let lastFocusTrigger = null;
  const closeP5Drawer = () => {
    if (!upgradeOpen && p5Backdrop.hidden) return;
    upgradeOpen = false;
    p5Backdrop.hidden = true;
    if (upgradePollTimer) { window.clearTimeout(upgradePollTimer); upgradePollTimer = null; }
    const trigger = lastFocusTrigger;
    lastFocusTrigger = null;
    if (trigger && trigger.isConnected && typeof trigger.focus === 'function') {
      try { trigger.focus(); } catch { /* Optional in JSDOM. */ }
    }
  };
  const p5Backdrop = el('div', { class: 'fr-backdrop', hidden: true, onclick: (e) => { if (e.target === p5Backdrop) closeP5Drawer(); } });
  const staticNav = staticTopbar?.querySelector('#flashStaticNav') ?? null;
  const nav = staticNav ?? el('nav', { class: 'workbench-nav', 'aria-label': 'FinRSI 导航' });
  nav.replaceChildren(...[['#/', '概览'], ['#/new', '发起新优化'], ['#/runs', '实验记录']].map(([href, label]) => el('a', { href }, label)));
  const theme = doc.getElementById('themeToggle') ?? button(
    [svgIcon('moon', 'fr-icon fr-theme-icon'), el('span', { 'data-theme-label': 'true' }, '切换深色外观')],
    doc.querySelector('script[src*="theme.js"]') ? null : () => {
      const t = doc.documentElement.dataset.theme === 'light' ? 'dark' : 'light'; doc.documentElement.dataset.theme = t;
      try { window.localStorage.setItem('rsiLabTheme', t); } catch { /* Optional preference. */ }
    },
    { id: 'themeToggle', 'aria-label': '切换亮色或暗色主题' },
  );
  const syncThemeLabel = () => {
    if (!theme) return;
    const isDark = doc.documentElement.dataset.theme === 'dark';
    const labelSpan = theme.querySelector('[data-theme-label]');
    const nextText = isDark ? '切换浅色外观' : '切换深色外观';
    if (labelSpan) labelSpan.textContent = nextText;
    else theme.textContent = nextText;
    const oldIcon = theme.querySelector('.fr-theme-icon');
    if (oldIcon) oldIcon.replaceWith(svgIcon(isDark ? 'sun' : 'moon', 'fr-icon fr-theme-icon'));
  };
  syncThemeLabel();
  const themeObserver = typeof window.MutationObserver === 'function'
    ? new window.MutationObserver(() => syncThemeLabel())
    : null;
  themeObserver?.observe(doc.documentElement, { attributes: true, attributeFilter: ['data-theme'] });
  theme?.addEventListener('click', () => syncThemeLabel());
  const topbar = staticTopbar ? null : el('header', { class: 'topbar' }, el('div', { class: 'brand' }, el('span', { class: 'brand-mark', 'aria-hidden': 'true' }, svgIcon('prism')), el('span', { class: 'brand-name' }, 'FinRSI'), el('span', { class: 'brand-sub' }, '金融Harness自进化')), el('div', { class: 'topbar-right' }, theme));
  function message(text, bad = false) {
    const val = String(text ?? '').trim();
    status.textContent = val;
    status.hidden = !val;
    status.classList.toggle('lab-error', Boolean(bad && val));
  }
  async function act(fn) {
    if (loading || destroyed) return;
    loading = true;
    const token = generation;
    try { await fn(); } catch (error) { if (!destroyed && token === generation) message(error.message, true); }
    finally { loading = false; }
  }
  function renderReadiness() {
    const readiness = bootstrap.readiness ?? meta.readiness;
    const platformLabel = readiness?.platform || bootstrap.platform || meta.platform || '';
    const runtimeSummary = platformLabel ? `本机进程 · ${platformLabel} · 无需 Docker` : '本机进程 · 无需 Docker';
    return panel('本机运行环境', el('p', {}, runtimeSummary), el('span', { class: `chip ${readiness?.ready ? 'ok' : 'warn'}` }, readiness?.ready ? '预检就绪' : '环境未就绪'), hint(`缺项：${readiness?.missing?.length ? readiness.missing.join('、') : readiness?.ready ? '无' : '未记录'}`), ...capabilityNotes(bootstrap.catalog, bootstrap.capabilities).map(hint));
  }
  function resolveRunTitle(row, pluginTitle = '') {
    const summary = String(row?.task_summary ?? '').trim();
    if (summary && summary !== '任务') return summary;
    const rawName = String(row?.name ?? row?.task?.name ?? '').trim();
    if (rawName && rawName !== '任务' && !rawName.startsWith('run_')) return rawName;
    const prompt = String(row?.prompt_preview ?? row?.task?.prompt ?? '').replace(/\s+/g, ' ').trim();
    if (prompt) return prompt.length > 36 ? `${prompt.slice(0, 36)}…` : prompt;
    if (pluginTitle) return `${pluginTitle} · 优化实验`;
    return row?.run_id || '优化实验';
  }
  function runTable(list) {
    if (!list.length) return hint('暂无本插件实验。选择一次对话并上传评价标准，开始自动优化。');
    const table = el('table', { class: 'lab-table' }, el('thead', {}, el('tr', {}, ...['任务与目标助手', '进展与优化结论', '本机生效态', '更新时间'].map(x => el('th', {}, x)))));
    table.append(el('tbody', {}, ...list.map(row => {
      const pluginTitle = row.plugin_display_name || row.plugin_id || '';
      const displayTitle = resolveRunTitle(row, pluginTitle);
      const modeHint = row.turn_count > 1 ? `${row.turn_count} 轮对话` : row.output_mode === 'file' ? '文件产物' : '';
      const showPluginSub = pluginTitle && !displayTitle.startsWith(pluginTitle);
      const subParts = [showPluginSub ? `助手：${pluginTitle}` : '', modeHint].filter(Boolean).join(' · ');
      const taskCell = el('td', {},
        el('a', { href: `#/run/${encodeURIComponent(row.run_id)}` }, displayTitle),
        ...(subParts ? [el('div', { class: 'hint' }, subParts)] : []));
      let progressText = labels[row.status] ?? known(row.status);
      if (active.has(row.status) && row.live_summary) {
        const ls = row.live_summary;
        const curRound = ls.current_round ?? ls.round_index ?? 0;
        const roundPart = curRound > 0 ? `第 ${curRound} 轮` : '原版测底';
        const verPart = ls.total_versions ? ` · ${ls.completed_versions ?? 0}/${ls.total_versions} 版` : '';
        const idlePart = ls.idle_seconds != null ? ` · 心跳 ${Math.max(0, Math.round(Number(ls.idle_seconds)))} 秒前` : '';
        progressText = `进行中 · ${roundPart}${verPart}${idlePart}`;
      } else if (row.status === 'completed') {
        if (row.baseline_total != null && row.candidate_total != null) {
          const rowOrigMax = (typeof row.scale_max === 'number' && row.scale_max > 0 && Math.abs(row.scale_max - 100) > 1e-6)
            ? row.scale_max
            : null;
          const factor = rowOrigMax ? (100 / rowOrigMax) : (scale100RowCache.get(row.run_id) ?? 1);
          const round1 = (v) => {
            const n = Number((Number(v) * factor).toFixed(1));
            return Object.is(n, -0) ? 0 : n;
          };
          const bTotal = factor !== 1 ? round1(row.baseline_total) : row.baseline_total;
          const cTotal = factor !== 1 ? round1(row.candidate_total) : row.candidate_total;
          const d = factor !== 1
            ? Number((cTotal - bTotal).toFixed(1))
            : (row.delta ?? Number((Number(row.candidate_total) - Number(row.baseline_total)).toFixed(1)));
          progressText = `${bTotal} → ${cTotal} (${d >= 0 ? '+' : ''}${d}) · ${outcomeBizLabel(row.outcome, row.status)}`;
        } else {
          progressText = outcomeBizLabel(row.outcome, row.status);
        }
      } else if (row.failure_summary?.label) {
        progressText = `未完成 · ${row.failure_summary.label}`;
      }
      const upKey = row.upgrade_status && UPGRADE_STATE_LABELS[row.upgrade_status] ? row.upgrade_status : 'not_upgraded';
      const upLabel = UPGRADE_STATE_LABELS[upKey]?.text ?? '当前仍为原版';
      return el('tr', {},
        taskCell,
        el('td', {}, progressText),
        el('td', {}, el('span', { class: `fr-badge ${UPGRADE_STATE_LABELS[upKey]?.cls ?? ''}`.trim() }, upLabel)),
        el('td', {}, row.updated_at ? new Date(Number(row.updated_at) * 1000).toLocaleString() : '未知'));
    })));
    return el('div', { class: 'lab-table-scroll' }, table);
  }
  async function loadRows(append = false) {
    const result = ensure(await api.runs({ cursor: append ? cursor : 0, limit: 50 }));
    rows = append ? [...rows, ...(result.runs ?? [])] : result.runs ?? [];
    cursor = result.next_cursor ?? rows.length; hasMore = !!result.has_more;
  }
  function renderOverview() {
    const completedRows = rows.filter(row => row.status === 'completed');
    const improvedCount = completedRows.filter(row => row.accepted === true || row.outcome === 'improvement' || row.outcome === 'improved').length;
    const completedSub = improvedCount > 0 ? `已产出完整对比 · 其中 ${improvedCount} 次已提分` : '已产出完整对比与结论';
    const counters = [['进行中', rows.filter(row => active.has(row.status)).length, '正在自动探索优化思路', 'blue'], ['已完成', completedRows.length, completedSub, 'green'], ['未完成 / 已停止', rows.filter(row => ['failed', 'terminated', 'incomplete'].includes(row.status)).length, '失败、手动停止或记录不完整', 'amber']];
    const recentActions = el('div', { class: 'lab-actions' }, ...(rows.length > 5 ? [el('a', { class: 'btn ghost small', href: '#/runs' }, `查看全部记录（${rows.length}）`)] : []), el('a', { class: 'btn primary sm', href: '#/new' }, '发起新优化'));
    const recentHead = el('div', { class: 'panel-head' }, el('div', {}, el('h2', {}, '最近优化记录'), el('p', { class: 'hint' }, rows.length > 5 ? `当前展示最近 5 条，共 ${rows.length} 条持久记录（点击右侧查看全部）。` : hasMore ? '统计覆盖最近 50 条记录，完整记录见实验记录。' : `共 ${rows.length} 条本机持久记录。`)), recentActions);
    const recentPanel = el('section', { class: 'panel' }, recentHead, el('div', { class: 'lab-panel-body' }, runTable(rows.slice(0, 5))));
    const envFold = el('details', { class: 'fold' }, el('summary', {}, el('span', {}, '查看本机运行环境与能力说明'), el('span', { class: `fr-badge ${(bootstrap.readiness ?? meta.readiness)?.ready ? 'green' : 'amber'}` }, (bootstrap.readiness ?? meta.readiness)?.ready ? '环境就绪' : '需检查')), el('div', { class: 'fold-body' }, renderReadiness()));
    content.replaceChildren(el('section', { 'data-page': 'overview' }, el('section', { class: 'ticker lab-ticker' }, ...counters.map(([title, count, label, tone]) => el('div', { class: `tick fr-stat ${tone}` }, el('span', { class: 'tick-label' }, el('span', { class: `fr-stat-dot ${tone}`, 'aria-hidden': 'true' }), title), el('span', { class: 'tick-value' }, count), el('span', { class: 'tick-sub' }, label)))), recentPanel, envFold));
  }
  function renderRuns() {
    const head = el('div', { class: 'panel-head' }, el('h2', {}, '历史优化记录'), el('div', { class: 'lab-actions' }, button('刷新记录', () => act(async () => { await loadRows(); renderRuns(); }), { class: 'btn sm subtle' }), el('a', { class: 'btn primary sm', href: '#/new' }, '发起新优化')));
    content.replaceChildren(el('section', { class: 'panel' }, head, el('div', { class: 'lab-panel-body' }, hint('刷新只读取记录，不会重新运行。'), runTable(rows), ...(hasMore ? [button('加载更多', () => act(async () => { await loadRows(true); renderRuns(); }))] : []))));
  }
  const entries = input => Array.isArray(input) ? input.map(value => typeof value === 'string' ? [value, { label: value }] : [value.ref ?? value.id ?? value.name, value]) : Object.entries(input ?? {});
  function renderNew() {
    const defaults = bootstrap.defaults ?? {};
    const form = el('form', { class: 'lab-detail', onsubmit: event => event.preventDefault() });
    function field(name, label, { type = 'text', value = '', options, multiline = false, placeholder = '', required = false } = {}) {
      let input;
      const attrs = { name, id: `lab-${name}`, required };
      if (options) {
        input = el('select', attrs, el('option', { value: '' }, '请选择 / 待配置'), ...options.map(([ref, item]) => el('option', { value: ref, disabled: item.available === false || item.enabled === false }, `${item.label ?? item.display_name ?? item.name ?? ref}${item.available === false ? '（暂不支持或配置不完整）' : ''}`)));
        input.value = draftValues[name] ?? value;
      } else if (multiline) input = el('textarea', { ...attrs, rows: 6, placeholder, value: draftValues[name] ?? value });
      else input = el('input', { ...attrs, type, placeholder, value: draftValues[name] ?? value, ...(type === 'number' ? { min: '1', step: '1' } : {}) });
      return el('label', { class: 'field' }, el('span', {}, label), input);
    }
    const sessionSelect = el('select', { name: 'source_session', id: 'lab-source_session' }, el('option', { value: '' }, '选择 WorkSwarm 会话'));
    const turnSelect = el('select', { name: 'source_turn', id: 'lab-source_turn', disabled: true }, el('option', { value: '' }, '请先选择会话'));
    const importNotice = hint('');
    const baselineNotice = hint('新批次：用同一份冻结环境重新执行基线与候选；原报告仅作参考。');
    const modelNotice = hint('执行模型会从原任务的运行记录中识别。');
    const rubricNotice = hint('');
    const materialList = el('div', { class: 'lab-material-list' }, hint('选择会话后，勾选任务、交付和评价相关轮次。'));
    const materialResult = el('div', { 'aria-live': 'polite' });
    let materialInspection = null, materialSubmission = null, frozenEnvironmentNotes = [], materialRevision = 0, autoRubric = false, manualRubricBackup = '', supplements = [], parsedRubricIr = null, parsedRubricRawText = '', rubricConfirmed = false;
    let rubricHistory = null, rubricRev = 1, rubricPrevMaxMap = null, rubricStatusNote = '', revisePromptDraft = '';
    const stepModelError = el('div', { class: 'fr-step-alert', hidden: true });
    const stepTaskError = el('div', { class: 'fr-step-alert', hidden: true });
    const stepRubricError = el('div', { class: 'fr-step-alert', hidden: true });
    const clearStepErrors = () => { stepModelError.hidden = true; stepTaskError.hidden = true; stepRubricError.hidden = true; };
    const showStepError = (box, text) => {
      clearStepErrors();
      message('');
      box.textContent = text;
      box.hidden = false;
      try { box.scrollIntoView?.({ behavior: 'smooth', block: 'center' }); } catch { /* Optional in JSDOM. */ }
    };
    const boundJudgeBadge = el('span', { class: 'fr-badge rose', 'data-bound-judge-badge': 'true' }, '请先在步骤 ① 选择评价模型');
    const getSelectedJudgeInfo = () => {
      const sel = form.elements.namedItem('model_judge');
      const ref = sel?.value?.trim() || '';
      const rawOpt = sel?.selectedOptions?.[0]?.textContent?.trim() || '';
      const shortName = ref ? (rawOpt.split('（')[0].trim() || ref) : '';
      return { ref, name: shortName };
    };
    const syncBoundJudgeUi = () => {
      const { ref, name } = getSelectedJudgeInfo();
      boundJudgeBadge.textContent = ref ? `已绑定评价模型：${name}` : '请先在步骤 ① 选择评价模型';
      boundJudgeBadge.className = `fr-badge ${ref ? 'blue' : 'rose'}`;
      const revBtn = rubricPreviewBox.querySelector('[data-action="revise-rubric-llm"]');
      if (revBtn && revBtn.dataset.busy !== 'true') {
        revBtn.replaceChildren(
          svgIcon('spark'),
          doc.createTextNode(ref ? ` 让评价模型（${name}）二次修改` : ' 先在步骤 ① 选择评价模型后再修改'),
        );
      }
    };
    const rubricPreviewBox = el('div', { 'aria-live': 'polite' });
    const rubricCalcSum = (ir) => {
      const dims = ir?.dimensions ?? [];
      const sum = dims.reduce((acc, d) => acc + (Number.isFinite(Number(d?.max_score)) ? Math.max(0, Number(d.max_score)) : 0), 0);
      return Number(sum.toFixed(1));
    };
    const RUBRIC_STACK_COLORS = ['var(--fr-cat-1)', 'var(--fr-cat-2)', 'var(--fr-cat-3)', 'var(--fr-cat-4)', 'var(--fr-cat-5)', 'var(--fr-cat-6)'];
    const renderRubricPreviewCard = (ir, titlePrefix) => {
      const dims = ir?.dimensions ?? [];
      const origMax = ir?.aggregation?.original_scale_max;
      const origKind = ir?.aggregation?.original_aggregation_kind;
      const redlineSummary = formatRedlineSummary(ir);
      const parseModeLabel = ir?.parse_mode === 'llm_revised'
        ? '评价模型二次修订'
        : (ir?.parse_mode === 'llm_draft' ? '评价模型解析' : '确定性解析');
      const coarseHint = dims.length > 0 && dims.length <= 4 && !redlineSummary
        ? '提示：当前标准维度较少且无显式红线，若原版得分已较高可补充更细粒度的评分细则以提升区分度。'
        : '';
      const convHint = origKind === 'weighted_avg'
        ? `已将原加权评分标准（${origMax ? `${origMax} 分制` : '多维度'}）拆解为总分 100 分的分类配分`
        : (origMax && Math.abs(Number(origMax) - 100) > 1e-6 ? `已由原 ${origMax} 分制自动等比换算为总分 100 分的分类配分` : '');

      const card = el('div', { class: 'fr-rubric-alloc-card', 'data-rubric-confirm-card': 'true' });
      const sumBadge = el('span', { class: 'fr-badge green', 'data-rubric-sum-badge': 'true' }, '');
      const stackBar = el('div', { class: 'fr-stack-bar' });
      const confirmInput = el('input', { type: 'checkbox', 'data-rubric-confirm': 'true', checked: rubricConfirmed });
      const confirmHintEl = el('div', { class: 'hint', hidden: true });
      const pctBadges = [];
      const stackSegs = dims.map((_, idx) => {
        const seg = el('div', { class: 'fr-stack-seg', style: `width:0%;background:${RUBRIC_STACK_COLORS[idx % RUBRIC_STACK_COLORS.length]}` });
        stackBar.append(seg);
        return seg;
      });

      const refreshSumUi = () => {
        const total = rubricCalcSum(ir);
        const ok = Math.abs(total - 100) <= 0.05;
        const pctBase = total > 0 ? total : 100;
        dims.forEach((d, idx) => {
          const val = Number.isFinite(Number(d?.max_score)) ? Math.max(0, Number(d.max_score)) : 0;
          const pct = Math.round((val / pctBase) * 100);
          if (pctBadges[idx]) pctBadges[idx].textContent = `占 ${pct}%`;
          if (stackSegs[idx]) stackSegs[idx].style.width = `${Math.max(0, Math.min(100, (val / pctBase) * 100))}%`;
        });
        sumBadge.replaceChildren(...(ok ? [svgIcon('check'), doc.createTextNode(`合计 ${total} / 100 分`)] : [doc.createTextNode(`当前合计 ${total} 分（需等于 100 分）`)]));
        sumBadge.className = `fr-badge ${ok ? 'green' : 'rose'}`;
        card.className = `fr-rubric-alloc-card${ok ? '' : ' is-invalid'}`;
        confirmInput.disabled = !ok;
        if (!ok) {
          rubricConfirmed = false;
          if (ir) ir.business_confirmed = false;
          confirmInput.checked = false;
          confirmHintEl.textContent = `当前分类满分合计 ${total} 分，请调整至 100 分或点击「按比例自动折算为 100 分」。`;
          confirmHintEl.hidden = false;
        } else {
          confirmHintEl.hidden = true;
        }
      };

      const rows = dims.map((d, idx) => {
        const val = Number.isFinite(Number(d?.max_score)) ? Number(d.max_score) : 0;
        const pctEl = el('span', { class: 'fr-badge' }, '');
        pctBadges.push(pctEl);
        const prevVal = rubricPrevMaxMap ? (rubricPrevMaxMap.get(String(d.id || '')) ?? rubricPrevMaxMap.get(String(d.name || ''))) : undefined;
        const changed = rubricPrevMaxMap && prevVal !== undefined && Math.abs(Number(prevVal) - val) > 0.05;
        const isNewDim = rubricPrevMaxMap && prevVal === undefined;
        const diffBadge = isNewDim
          ? el('span', { class: 'fr-badge blue' }, '模型新增项')
          : (changed ? el('span', { class: 'fr-badge blue' }, `原 ${prevVal} → ${val} 分`) : null);
        const inputEl = el('input', {
          type: 'number',
          min: '0',
          max: '100',
          step: '0.5',
          class: 'fr-rubric-alloc-input',
          'data-rubric-dim-score': String(d.id ?? ''),
          'aria-label': `${d.name} 满分`,
          value: String(val),
          oninput: () => {
            const nextVal = Number(inputEl.value);
            const clean = Number.isFinite(nextVal) && nextVal >= 0 ? Number(nextVal.toFixed(1)) : 0;
            d.min_score = 0;
            d.max_score = clean;
            d.weight = Number((clean / 100).toFixed(4));
            const baseRules = Array.isArray(d.scoring_rules)
              ? d.scoring_rules.filter((r) => !String(r).includes('【百分制'))
              : [];
            baseRules.push(`【百分制分类配分】总分 100 分，本项满分 ${clean} 分（占比 ${clean}%），请在 0–${clean} 分区间内打分。`);
            d.scoring_rules = baseRules;
            if (ir?.aggregation && typeof ir.aggregation === 'object') {
              ir.aggregation.kind = 'sum';
              ir.aggregation.max_total = 100;
              ir.aggregation.scale_min = 0;
              ir.aggregation.scale_max = 100;
            }
            rubricConfirmed = false;
            if (ir) ir.business_confirmed = false;
            confirmInput.checked = false;
            stepRubricError.hidden = true;
            refreshSumUi();
            invalidate();
          },
        });
        return el('div', { class: `fr-rubric-alloc-row${(changed || isNewDim) ? ' changed' : ''}` },
          el('span', { style: `width:9px;height:9px;border-radius:3px;flex:none;background:${RUBRIC_STACK_COLORS[idx % RUBRIC_STACK_COLORS.length]}` }),
          el('div', { class: 'fr-rubric-alloc-info' },
            el('div', { class: 'fr-rubric-alloc-title' },
              el('span', { class: 'fr-rubric-alloc-name' }, d.name),
              ...(diffBadge ? [diffBadge] : [])),
            ...(d.definition ? [el('span', { class: 'hint' }, d.definition)] : [])),
          el('div', { class: 'fr-rubric-alloc-ctrl' },
            inputEl,
            el('span', {}, '分'),
            pctEl));
      });

      const revertBtn = button([svgIcon('revert'), doc.createTextNode('恢复上一版')], () => {
        if (!rubricHistory) return;
        const prevSnap = rubricHistory;
        rubricHistory = prevSnap.history ?? null;
        rubricRev = prevSnap.rev;
        rubricPrevMaxMap = prevSnap.prevMaxMap ?? null;
        rubricStatusNote = '已恢复上一版评分方案，请重新核对后勾选确认。';
        parsedRubricIr = prevSnap.ir;
        rubricConfirmed = false;
        if (parsedRubricIr) parsedRubricIr.business_confirmed = false;
        rubricPreviewBox.replaceChildren(renderRubricPreviewCard(parsedRubricIr, prevSnap.titlePrefix));
        invalidate();
      }, { 'data-action': 'revert-rubric', class: 'btn sm subtle', hidden: !rubricHistory });

      const autoBalanceBtn = button([svgIcon('scale'), doc.createTextNode('按比例自动折算为 100 分')], () => {
        const vals = dims.map((d) => {
          const v = Number(d?.max_score);
          return Number.isFinite(v) && v > 0 ? v : 0;
        });
        const allocs = allocateProportional100(vals);
        dims.forEach((d, idx) => {
          const nextMax = allocs[idx] ?? 0;
          d.min_score = 0;
          d.max_score = nextMax;
          d.weight = Number((nextMax / 100).toFixed(4));
          const baseRules = Array.isArray(d.scoring_rules)
            ? d.scoring_rules.filter((r) => !String(r).includes('【百分制'))
            : [];
          baseRules.push(`【百分制分类配分】总分 100 分，本项满分 ${nextMax} 分（占比 ${nextMax}%），请在 0–${nextMax} 分区间内打分。`);
          d.scoring_rules = baseRules;
        });
        rubricConfirmed = false;
        if (ir) ir.business_confirmed = false;
        rubricPreviewBox.replaceChildren(renderRubricPreviewCard(ir, titlePrefix));
        invalidate();
      }, { 'data-action': 'auto-balance-100', class: 'btn sm subtle' });

      // Evaluation-model second-pass revision panel
      const reviseStatusEl = el('span', { class: 'hint', 'data-rubric-revise-status': 'true' }, rubricStatusNote);
      const revisePromptEl = el('textarea', {
        rows: 2,
        'data-rubric-revise-prompt': 'true',
        placeholder: '对分类或分值不满意？输入修改提示让评价模型二次修订（例如：提高「合规与风险揭示」到 35 分，其余按比例调平，并补充禁止保本承诺红线）…',
        value: revisePromptDraft,
        oninput: () => { revisePromptDraft = revisePromptEl.value; },
      });
      const quickTips = [
        ['trend', '提高合规与核心专业占比', '提高合规风险把关与核心专业深度的分值权重，其余分类按比例调平使总分保持 100 分。'],
        ['spark', '细分或新增评价维度', '请细化表述不清的维度，或拆出一条更具体的可执行交付维度，并重新平衡全部维度总分为 100 分。'],
        ['shield', '补充一票否决红线', '保持 100 分分配结构，新增或强化业务合规一票否决红线规则。'],
      ];
      const chipRow = el('div', { class: 'fr-chip-row' }, ...quickTips.map(([iconName, label, tip]) => el('button', {
        type: 'button',
        class: 'fr-quick-chip',
        onclick: () => {
          revisePromptEl.value = tip;
          revisePromptDraft = tip;
          revisePromptEl.focus?.();
        },
      }, svgIcon(iconName), label)));

      const { ref: curJudgeRef, name: curJudgeName } = getSelectedJudgeInfo();
      const reviseBtn = button(
        [svgIcon('spark'), doc.createTextNode(curJudgeRef ? `让评价模型（${curJudgeName}）二次修改` : '先在步骤 ① 选择评价模型后再修改')],
        () => act(async () => {
          const { ref: judgeRef, name: judgeName } = getSelectedJudgeInfo();
          if (!judgeRef) {
            showStepError(stepModelError, '请先在步骤 ① 选择「评价模型」，再发起评分标准二次修改。');
            return;
          }
          if (typeof api.parseRubric !== 'function') {
            showStepError(stepRubricError, '当前环境暂不支持模型在线修订评分标准。');
            return;
          }
          const tip = revisePromptEl.value.trim();
          if (!tip) {
            reviseStatusEl.textContent = '请先输入修改提示或点击上方快捷建议。';
            revisePromptEl.focus?.();
            return;
          }
          reviseBtn.dataset.busy = 'true';
          reviseBtn.disabled = true;
          reviseBtn.replaceChildren(svgIcon('clock'), doc.createTextNode(`评价模型（${judgeName}）正在二次修改…`));
          reviseStatusEl.textContent = '正在调用评价模型重写 100 分分类方案…';
          const reqRev = materialRevision;
          try {
            const rawSrc = String(parsedRubricRawText || form.elements.namedItem('rubric_input')?.value || '').trim();
            const res = ensure(await api.parseRubric({
              content: rawSrc,
              format: 'auto',
              model_ref: judgeRef,
              current_rubric_ir: ir,
              revision_prompt: tip,
            }));
            if (reqRev !== materialRevision || !form.isConnected) return;
            const prevSnapshot = {
              rev: rubricRev,
              titlePrefix,
              prevMaxMap: rubricPrevMaxMap,
              history: rubricHistory,
              ir: JSON.parse(JSON.stringify(ir)),
            };
            const diffMap = new Map();
            for (const d of dims) {
              if (d?.id) diffMap.set(String(d.id), Number(d.max_score));
              if (d?.name) diffMap.set(String(d.name), Number(d.max_score));
            }
            rubricHistory = prevSnapshot;
            rubricRev += 1;
            revisePromptDraft = tip;
            const nextIr = res.rubric_ir ?? res.rubric ?? null;
            applyParsedRubric(nextIr, rawSrc, titlePrefix, {
              confirmed: false,
              prevMaxMap: diffMap,
              statusNote: '已根据您的修改意见完成二次修订，请核对变化项并重新勾选确认。',
              preserveHistory: true,
            });
            invalidate();
          } finally {
            reviseBtn.dataset.busy = 'false';
            reviseBtn.disabled = false;
            syncBoundJudgeUi();
          }
        }),
        { 'data-action': 'revise-rubric-llm', class: 'btn primary sm' },
      );

      const reuploadBtn = button([svgIcon('file'), doc.createTextNode('重新上传评分标准文件')], () => {
        supplementInput.click();
      }, { 'data-action': 'reupload-rubric', class: 'btn sm subtle' });

      const reviseBox = el('div', { class: 'fr-revise-box', 'data-rubric-revise-box': 'true' },
        el('div', { class: 'fr-between' },
          el('strong', {}, '不满意当前分类或分值？给出修改提示让评价模型二次修改，或重传文件'),
          reviseStatusEl),
        chipRow,
        revisePromptEl,
        el('div', { class: 'fr-between' },
          el('div', { class: 'fr-row' }, reviseBtn, reuploadBtn),
          el('span', { class: 'hint' }, '修改后将标出变化项并重置下方确认勾选')));

      confirmInput.addEventListener('change', () => {
        const total = rubricCalcSum(ir);
        if (Math.abs(total - 100) > 0.05) {
          confirmInput.checked = false;
          rubricConfirmed = false;
          return;
        }
        rubricConfirmed = confirmInput.checked;
        if (ir) ir.business_confirmed = rubricConfirmed;
        if (rubricConfirmed) stepRubricError.hidden = true;
        invalidate();
      });

      const confirmRow = el('label', { class: 'fr-check-row', 'data-rubric-confirm-row': 'true' },
        confirmInput,
        el('span', {}, '业务人员确认：我已核对以上分类名称、分值分配（总分 100 分）及底线红线，确认以此作为本次实验的冻结评分标准'));

      card.append(
        el('div', { class: 'fr-between' },
          el('div', { class: 'fr-row' },
            el('strong', {}, `${titlePrefix} · 分类评分方案（共 ${dims.length} 类 · 总分 100 分）`),
            el('span', { class: 'fr-badge' }, `第 ${rubricRev} 版 · ${parseModeLabel}`)),
          sumBadge),
        el('div', { class: 'hint' }, '总分 100 分，下面按业务分类分别赋分；业务人员可微调各分类分值或让评价模型二次修改后勾选确认。'),
        stackBar,
        el('div', { class: 'fr-rubric-alloc-list' }, ...rows),
        el('div', { class: 'fr-rubric-alloc-foot' },
          confirmHintEl,
          el('div', { class: 'fr-row' }, revertBtn, autoBalanceBtn)),
        ...(convHint ? [el('div', { class: 'hint' }, convHint)] : []),
        ...(redlineSummary ? [el('div', { class: 'hint' }, redlineSummary)] : []),
        ...(coarseHint ? [el('div', { class: 'hint' }, coarseHint)] : []),
        reviseBox,
        confirmRow);
      refreshSumUi();
      return card;
    };
    const applyParsedRubric = (rawIr, rawText, titlePrefix, { confirmed = false, prevMaxMap = null, statusNote = '', preserveHistory = false } = {}) => {
      if (!rawIr || typeof rawIr !== 'object') return null;
      if (!preserveHistory) {
        rubricHistory = null;
        rubricRev = 1;
      }
      rubricPrevMaxMap = prevMaxMap;
      rubricStatusNote = statusNote || '';
      parsedRubricIr = normalizeRubricIrToCategory100(rawIr);
      if (rawText) parsedRubricRawText = rawText;
      rubricConfirmed = Boolean(confirmed);
      parsedRubricIr.business_confirmed = rubricConfirmed;
      rubricSummaryBox.hidden = true;
      supplementNotice.textContent = '';
      rubricPreviewBox.replaceChildren(renderRubricPreviewCard(parsedRubricIr, titlePrefix));
      syncBoundJudgeUi();
      return parsedRubricIr;
    };
    const selectedMaterials = () => [...materialList.querySelectorAll('[data-material-turn]')].filter(box => box.checked).map(box => box.value);
    const selectedSupplements = () => {
      const text = autoRubric ? manualRubricBackup : form.elements.namedItem('rubric_input')?.value ?? '';
      if (!text.trim()) return supplements;
      const bytes = new TextEncoder().encode(text); let binary = '';
      for (let offset = 0; offset < bytes.length; offset += 8192) binary += String.fromCharCode(...bytes.subarray(offset, offset + 8192));
      return [...supplements, { name: '手动补充的评价标准.txt', content_base64: window.btoa(binary) }];
    };
    const supplementNotice = hint('');
    const supplementInput = el('input', { type: 'file', multiple: true, 'data-action': 'supplement-evaluation',
      accept: '.md,.txt,.json,.pdf,.docx,.xlsx', onchange: event => {
        const revision = ++materialRevision; const files = [...(event.target.files ?? [])];
        materialInspection = null; materialSubmission = null; frozenEnvironmentNotes = []; freezeButton.disabled = true; materialResult.replaceChildren();
        if (autoRubric) { form.elements.namedItem('rubric_input').value = manualRubricBackup; manualRubricBackup = ''; autoRubric = false; }
        supplements = []; parsedRubricIr = null; parsedRubricRawText = ''; rubricConfirmed = false; rubricHistory = null; rubricPrevMaxMap = null; rubricRev = 1; rubricStatusNote = ''; rubricPreviewBox.replaceChildren();
        if (loading) { supplementNotice.textContent = '当前操作尚未结束，请重新选择评价资料。'; return; }
        return act(async () => {
        if (files.length > 10 || files.some(file => file.size > 4 * 1024 * 1024) || files.reduce((sum, file) => sum + file.size, 0) > 4 * 1024 * 1024) {
          supplementNotice.textContent = '最多添加 10 个文件，总计不超过 4 MB。'; return;
        }
        const loaded = await Promise.all(files.map(file => new Promise((resolve, reject) => {
          const reader = new window.FileReader();
          reader.onload = () => resolve({ name: file.name, content_base64: String(reader.result).split(',').slice(1).join(',') });
          reader.onerror = () => reject(new Error('读取补充资料失败。'));
          reader.readAsDataURL(file);
        })));
        if (revision !== materialRevision || !form.isConnected) return;
        supplements = loaded;
        supplementNotice.textContent = loaded.length ? `已添加 ${loaded.length} 份评价资料，请重新检查；未识别前不会生成评价标准。` : '优先使用所选对话中的评价标准；没有时可补充原始资料，不会自动编造。';
        const firstText = loaded.find((s) => /\.(md|txt|json)$/i.test(s.name || ''));
        if (firstText && typeof api.parseRubric === 'function') {
          try {
            const bin = window.atob(firstText.content_base64);
            const rawText = new TextDecoder().decode(Uint8Array.from(bin, (ch) => ch.charCodeAt(0)));
            const res = await api.parseRubric({ content: rawText, format: 'auto', model_ref: form.elements.namedItem('model_judge')?.value || null });
            if (revision === materialRevision && res?.success !== false) {
              const rawIr = res.rubric_ir ?? res.rubric ?? null;
              applyParsedRubric(rawIr, rawText, `当前标准：${firstText.name}`, { confirmed: false });
            }
          } catch { /* Graceful fallback when parseRubric is unavailable or returns draft error. */ }
        }
        });
      } });
    const freezeButton = button('冻结已识别材料（不启动优化）', () => act(async () => {
      if (!materialInspection) throw new Error('请先检查所选材料。');
      const revision = materialRevision;
      const extras = selectedSupplements();
      const result = ensure(await api.freezeMaterials(sessionSelect.value, selectedMaterials(), materialInspection.digest, ...(extras.length ? [extras] : [])));
      if (revision !== materialRevision || !form.isConnected) return;
      const submission = result.submission;
      if (!submission?.submission_id) throw new Error('冻结回执缺少材料包编号。');
      materialSubmission = submission.submission_id;
      materialResult.append(hint(`已冻结所选对话及可捕获的当前报告：${submission.relative_path}/manifest.json；插件文件未复制，运行环境尚未核实。`));
      if (submission.benchmark_job) {
        const jobNotice=hint('');materialResult.append(jobNotice);
        const jobId=submission.submission_id;
        function showJob(job) {
          if (!job || job.material_submission_id!==jobId) { jobNotice.textContent='评价基准采集状态无法确认。';return false; }
          if (job.status==='sources_ready') jobNotice.textContent=`已找到 ${Number(job.source_count)||0} 份来源，${Number(job.pending_count)||0} 项待核；尚不能用于正式评分。`;
          else if (job.status==='running') jobNotice.textContent='正在自动查找公开来源；样本和评分尚未核验。';
          else if (job.status==='no_sources') jobNotice.textContent='本次没有取得可用来源，评价基准仍待核。';
          else if (job.status==='requirement_unknown') jobNotice.textContent='未识别到独立基准要求，未启动公开来源采集；如有相关要求仍需核验。';
          else if (job.status==='unsupported') jobNotice.textContent='当前任务的独立基准暂不支持自动采集，相关要求仍需核验。';
          else if (job.status==='failed' || job.status==='interrupted') jobNotice.textContent='公开来源采集未完成，评价基准仍待核。';
          else jobNotice.textContent='评价基准采集尚未启动。';
          return job.status==='running';
        }
        const pollJob=async()=>{
          if (!form.isConnected || materialSubmission!==jobId || revision!==materialRevision || typeof api.benchmarkStatus!=='function') return;
          try {
            const state=ensure(await api.benchmarkStatus(jobId)).benchmark_job;
            if (!form.isConnected || materialSubmission!==jobId || revision!==materialRevision) return;
            if (showJob(state)) window.setTimeout(pollJob,1500);
          } catch { if (form.isConnected && materialSubmission===jobId) jobNotice.textContent='评价基准采集状态暂时无法获取。'; }
        };
        if (showJob(submission.benchmark_job)) window.setTimeout(pollJob,1500);
      }
      materialInspection = null; freezeButton.disabled = true;
      invalidate();
    }), { 'data-action': 'freeze-materials', disabled: true });
    const checkButton = button('自动检查所选对话', () => act(async () => {
      if (!api.checkMaterials) throw new Error('宿主尚未提供材料检查接口。');
      const revision = materialRevision;
      const extras = selectedSupplements();
      const result = ensure(await api.checkMaterials(sessionSelect.value, selectedMaterials(), ...(extras.length ? [extras] : [])));
      if (revision !== materialRevision || !form.isConnected) return;
      materialInspection = result.inspection; freezeButton.disabled = false;
      const captures = materialInspection.runtime_capture;
      const selectedIds = selectedMaterials();
      const captureUnavailable = !Array.isArray(captures) || captures.length !== selectedIds.length ||
        selectedIds.some(id => captures.filter(row => row?.request_id === id && row?.status === 'partial').length !== 1);
      frozenEnvironmentNotes = captureUnavailable ? [
        '至少一个所选任务执行时运行环境记录未采集或不可用：其系统提示、插件文件版本、全部工具及权限、连接器授权和子代理配置均不能确认。',
        '当前会话装备不能证明任务执行时的配置，未采集不等于没有连接器或工具。',
      ] : [];
      const rubric = materialInspection.rubric;
      const rubricInput = form.elements.namedItem('rubric_input');
      if (rubric?.status === 'found') {
        const value = rubric.format === 'json' ? json(rubric.value) : rubric.value;
        if (!rubricInput.value || autoRubric || rubric.source?.kind !== 'supplement') {
          if (rubricInput.value && !autoRubric) manualRubricBackup = rubricInput.value;
          rubricInput.value = value; form.elements.namedItem('rubric_format').value = rubric.format;
          autoRubric = true;
          const source = rubric.source?.kind === 'supplement' ? '补充资料' : rubric.source?.event_type === 'chat.tool_result' ? '所选对话的工具结果' : '所选对话';
          rubricNotice.textContent = `已从${source}识别评价标准；请业务人员确认各分类 100 分配分后启动优化。`;
          if (rubric.format === 'json' && rubric.value && typeof rubric.value === 'object') {
            applyParsedRubric(rubric.value, value, `已从${source}识别标准`, { confirmed: false });
          } else if (typeof api.parseRubric === 'function') {
            try {
              const res = await api.parseRubric({ content: value, format: 'auto', model_ref: form.elements.namedItem('model_judge')?.value || null });
              if (revision === materialRevision && res?.success !== false) {
                applyParsedRubric(res.rubric_ir ?? res.rubric ?? null, typeof rubric.value === 'string' ? rubric.value : value, `已从${source}识别标准`, { confirmed: false });
              }
            } catch { /* Keep textual fallback notice. */ }
          }
          invalidate();
        } else rubricNotice.textContent = '所选对话中发现评价标准；当前保留已有的手动输入，请核对。';
      } else if (rubric?.status === 'ambiguous') rubricNotice.textContent = '所选对话或补充资料中发现多个不同评价标准，无法自动选择；请核对补充的评价标准。';
      else if (rubric?.status === 'supplement_unparsed') rubricNotice.textContent = '已收集补充评价资料，但暂无法识别为结构化量表；未生成评价标准。';
      else if (rubric) rubricNotice.textContent = '所选对话未识别到完整结构化评价标准；可补充资料或文字。';
      const categoryNames = { task_version:'任务与版本', execution:'逐次执行', delivery:'处理与交付', evaluation:'评价与归因', runtime_environment:'运行环境记录', runtime_model:'执行模型与模式', runtime_plugins:'插件、技能与专家', runtime_tools:'可用工具与权限', runtime_connectors:'连接器与授权', runtime_subagents:'子代理' };
      const equipment = materialInspection.equipment;
      materialResult.replaceChildren(...frozenEnvironmentNotes.map(hint), ...(materialInspection.reports ?? []).map(item => hint(`当前会话报告：${item.name} · SHA-256 ${item.sha256} · 历史文件内容${item.historical_content_verified ? '已核实' : '未核实'}`)), ...(equipment ? [el('h4', {}, '会话装备与任务调用'),
        ...(equipment.plugins ?? []).map(item => hint(`插件：${item.name} · 当前安装版本：${item.version || '未知'} · ${item.snapshot_status === 'captured_current_installation' ? `可冻结 ${item.files?.length ?? 0} 个文件` : `无法冻结：${item.reason || '未知原因'}`} · 任务时版本未核实${item.observed_skills?.length ? ` · 轨迹调用的技能：${item.observed_skills.join('、')}` : ''}`)),
        ...(equipment.plugins?.length ? [] : [hint(equipment.metadata_available ? '会话装备记录未列出插件。' : '无法读取会话装备记录。')]),
        hint(`会话记录的连接器：${equipment.connectors_known !== true ? '未知' : equipment.connectors?.length ? equipment.connectors.map(item => item.name).join('、') : '无'}；是否实际调用及授权尚未核实。`),
        ...(equipment.unmatched_observed_skills?.length ? [hint(`未关联到上述插件的技能调用：${equipment.unmatched_observed_skills.join('、')}`)] : [])] : []),
        ...Object.entries(materialInspection.categories ?? {}).map(([key, row]) => hint(`${categoryNames[key] ?? key} · ${row.status}：${row.detail}`)),
        ...(materialInspection.limitations ?? []).map(hint));
    }), { 'data-action': 'check-materials' });
    const materialSection = el('details', { open: true }, el('summary', {}, '选择相关对话并检查证据'), materialList,
      el('div', { class: 'lab-actions' }, checkButton, freezeButton), materialResult);
    const sourcePick = field('registered_source', '优化材料', { options: entries(bootstrap.catalog?.sources) });
    const advanced = el('details', { 'data-advanced': 'true', hidden: true }, el('summary', {}, '手动任务设置'),
      sourcePick, el('label', { class: 'field' }, el('span', {}, '调整实验起点（默认所选对话的首个完成轮次）'), turnSelect),
      field('task_name', '实验 / 任务名称', { required: true }), field('task_prompt', '任务说明', { multiline: true, required: true }),
      field('source_ref', '已登记材料 source_ref', { placeholder: '相对于插件 sources 的登记引用', required: true }),
      field('execution_profile_ref', '执行配置（可选）', { options: entries(bootstrap.catalog?.execution_profiles) }),
      field('editable_paths', '允许修改的规则文件', { multiline: true, placeholder: 'SKILL.md' }),
      field('export_paths', '候选包允许导出文件（每行一个）', { multiline: true, placeholder: 'SKILL.md' }),
      field('output_path', '报告相对路径', { value: 'report.md' }),
      field('output_kind', '报告类型', { value: 'text', options: [['text', {label:'文本 / Markdown'}], ['html', {label:'HTML（沙箱预览）'}]] }),
      field('goal', '改进目标（可选）', { multiline: true }));
    const handoffBanner = el('div', { class: 'fr-callout blue', hidden: true });
    let handoffActiveTitle = '';
    const taskSummaryBox = el('div', { class: 'fr-callout', hidden: true }, el('span', { class: 'hint' }, '请选择上方的历史对话，系统会自动带入您的任务内容与交付文件。'));
    const pluginBadge = el('span', { class: 'fr-badge blue' }, '自动识别目标助手');
    const materialFold = el('details', { class: 'fold' },
      el('summary', {}, el('span', {}, '查看或微调包含的对话与交付素材'), el('span', { class: 'fr-badge' }, '默认已按对话整理')),
      el('div', { class: 'fold-body' }, baselineNotice, materialSection, hint('材料须与原任务核对；未自动恢复历史附件或外部连接器状态。')));
    const step2TaskCard = el('section', { class: 'step-card' },
      el('div', { class: 'fr-between' }, el('div', { class: 'fr-row' }, el('span', { class: 'step-num' }, '2'), el('h3', {}, '要优化哪次任务')), pluginBadge),
      el('label', { class: 'field' }, el('span', {}, '选择业务对话'), sessionSelect),
      taskSummaryBox, importNotice, materialFold);

    const rubricFormatHidden = el('input', { type: 'hidden', name: 'rubric_format', value: 'json' });
    const evaluationSupplement = el('details', { class: 'fold', 'data-evaluation-supplement': 'true' },
      el('summary', {}, el('span', {}, '补充或微调评分标准原文（可选 · 自动识别格式）'), el('span', { class: 'fr-badge' }, '模型自动解析')),
      el('div', { class: 'fold-body' },
        rubricFormatHidden,
        field('rubric_input', '本次评分标准原文（支持任意 Markdown / TXT / JSON，无需手选格式）', { multiline: true, placeholder: '本任务的评价维度、各分类权重/配分与重大错误红线规则' })));
    const targetPluginSelect = el('select', { name: 'target_plugin_id', id: 'lab-target_plugin_id' }, el('option', { value: '' }, '自动识别目标插件（推荐）'));
    const targetPluginRow = el('label', { class: 'field', hidden: true }, el('span', {}, '目标技能插件（检测到多个插件时请显式选择）'), targetPluginSelect);
    function updateTargetPluginOptions(pluginIds = [], selectedId = '') {
      const ids = [...new Set(pluginIds.map((x) => (typeof x === 'string' ? x : x?.name || x?.id || '')).filter(Boolean))];
      if (ids.length >= 2 || selectedId) {
        const currentVal = selectedId || targetPluginSelect.value;
        targetPluginSelect.replaceChildren(
          el('option', { value: '' }, '自动识别目标插件（推荐）'),
          ...ids.map((id) => el('option', { value: id }, id)),
          ...(selectedId && !ids.includes(selectedId) ? [el('option', { value: selectedId }, selectedId)] : []),
        );
        targetPluginSelect.value = currentVal;
        targetPluginRow.hidden = false;
      }
    }
    let pendingRetryModelTarget = '', pendingRetryRubricRaw = '', pendingRetryRubricIr = null;
    const rubricSummaryBox = el('div', { class: 'fr-callout' }, '优先从对话中自动识别评分标准，或点击右上角上传评分标准文档（支持 .md / .txt / .json，将由评价模型自动按总分 100 分分类拆解）。');
    const step3UploadBtn = el('label', { class: 'btn sm subtle', 'data-action': 'upload-rubric-file' }, svgIcon('file'), ' 上传 / 更换评分标准文件', el('span', { style: 'display:none' }, supplementInput));
    const step3RubricCard = el('section', { class: 'step-card' },
      el('div', { class: 'fr-between' },
        el('div', { class: 'fr-row' }, el('span', { class: 'step-num' }, '3'), el('h3', {}, '按什么标准评好坏（一共 100 分 · 下面分类评分）'), boundJudgeBadge),
        step3UploadBtn),
      rubricSummaryBox, supplementNotice, rubricNotice, rubricPreviewBox, evaluationSupplement);
    let taskTurnRows = [], sessionRevision = 0;
    sourcePick.querySelector('select').addEventListener('change', event => {
      form.elements.namedItem('source_ref').value = event.target.value;
      invalidate();
    });
    sessionSelect.addEventListener('change', async () => {
      const revision = ++sessionRevision; const session = sessionSelect.value;
      materialRevision++; materialInspection = null; materialSubmission = null; frozenEnvironmentNotes = []; freezeButton.disabled = true;
      supplements = []; supplementInput.value = '';
      if (pendingRetryRubricRaw || pendingRetryRubricIr) {
        parsedRubricRawText = pendingRetryRubricRaw;
        const retryIr = pendingRetryRubricIr;
        pendingRetryRubricRaw = ''; pendingRetryRubricIr = null;
        if (retryIr) applyParsedRubric(retryIr, parsedRubricRawText, '原实验评分标准（请确认）', { confirmed: false });
      } else {
        parsedRubricIr = null; parsedRubricRawText = ''; rubricConfirmed = false; rubricHistory = null; rubricPrevMaxMap = null; rubricRev = 1; rubricStatusNote = ''; rubricPreviewBox.replaceChildren(); rubricSummaryBox.hidden = false;
      }
      if (autoRubric) { form.elements.namedItem('rubric_input').value = manualRubricBackup; manualRubricBackup = ''; autoRubric = false; }
      rubricNotice.textContent = '评价标准优先从勾选的对话识别；未识别时可补充资料或文字。';
      if (pendingRetryModelTarget) {
        form.elements.namedItem('model_target').value = pendingRetryModelTarget;
        pendingRetryModelTarget = '';
      } else {
        form.elements.namedItem('model_target').value = '';
      }
      modelNotice.textContent = '执行模型会从原任务的运行记录中识别。';
      materialResult.replaceChildren(); materialList.replaceChildren(hint('正在读取所选会话的完成轮次…'));
      form.elements.namedItem('task_prompt').value = '';
      form.elements.namedItem('task_name').value = '';
      importNotice.textContent = '请选择已完成任务；原任务材料仍需核对。';
      turnSelect.replaceChildren(el('option', { value: '' }, session ? '正在读取任务…' : '请先选择会话')); turnSelect.disabled = true;
      taskTurnRows = [];
      if (!session || !api.taskTurns) return;
      try {
        const response = ensure(await api.taskTurns(session));
        if (revision !== sessionRevision || destroyed || route !== '#/new') return;
        taskTurnRows = response.turns ?? [];
        materialList.replaceChildren(...(taskTurnRows.length ? taskTurnRows.map(row => {
          const box = el('input', { type: 'checkbox', value: row.request_id, 'data-material-turn': 'true', onchange: () => {
            materialRevision++; materialInspection = null; materialSubmission = null; frozenEnvironmentNotes = []; freezeButton.disabled = true; materialResult.replaceChildren();
            if (autoRubric) { form.elements.namedItem('rubric_input').value = manualRubricBackup; manualRubricBackup = ''; autoRubric = false; }
            rubricNotice.textContent = '对话选择已变化，请重新检查以识别评价标准。';
            const checked = selectedMaterials();
            const first = taskTurnRows.find(item => checked.includes(item.request_id));
            if (turnSelect.value !== (first?.request_id ?? '')) {
              turnSelect.value = first?.request_id ?? '';
              turnSelect.dispatchEvent(new window.Event('change', { bubbles: true }));
            }
          } });
          return el('label', { class: 'field' }, el('span', {}, box, ` 任务：${row.prompt.slice(0, 120)}`), hint(`回复：${row.answer_excerpt || '无可见回复摘要'}`));
        }) : [hint('此会话没有可检查的已完成轮次。')]));
        turnSelect.replaceChildren(el('option', { value: '' }, taskTurnRows.length ? '选择已完成任务' : '此会话没有可导入的已完成任务'),
          ...taskTurnRows.map(row => el('option', { value: row.request_id }, row.prompt.slice(0, 80))));
        turnSelect.disabled = !taskTurnRows.length;
        if (taskTurnRows.length) {
          const firstRow = taskTurnRows[0];
          const selText = sessionSelect.selectedOptions[0]?.textContent?.trim() || '';
          const promptText = String(firstRow.prompt || '').trim();
          const isDuplicateTitle = Boolean(selText && promptText && (promptText.startsWith(selText.slice(0, 18)) || selText.startsWith(promptText.slice(0, 18))));
          if (taskTurnRows.length > 1 || !isDuplicateTitle) {
            taskSummaryBox.hidden = false;
            taskSummaryBox.replaceChildren(el('strong', {}, '对话首轮摘要：'), renderBizMarkdown(doc, promptText.slice(0, 320)));
          } else {
            taskSummaryBox.hidden = true;
            taskSummaryBox.replaceChildren();
          }
          if (firstRow.plugin_name || firstRow.plugin_id) pluginBadge.textContent = `${firstRow.plugin_name || firstRow.plugin_id}`;
          importNotice.textContent = `已读取当前对话的 ${taskTurnRows.length} 轮已完成问答，无需手工准备测试题。`;
          if (handoffActiveTitle) {
            handoffBanner.hidden = false;
            handoffBanner.textContent = `已自动带入您刚才的对话任务（${handoffActiveTitle}），共 ${taskTurnRows.length} 轮对话，确认后点击「开始优化」即可启动。`;
          }
          const availModels = entries(bootstrap.catalog?.models).filter(([, item]) => item.configured === true && item.available !== false);
          const recName = firstRow.execution_model?.name;
          const targetSel = form.elements.namedItem('model_target');
          if (targetSel && !targetSel.value && recName) {
            const matched = availModels.filter(([, item]) => item.model_name === recName);
            if (matched.length === 1) { targetSel.value = matched[0][0]; modelNotice.textContent = `执行模型已沿用原任务记录：${recName}。`; }
          }
          for (const role of ['optimizer', 'judge']) {
            const sel = form.elements.namedItem(`model_${role}`);
            if (sel && !sel.value && availModels.length) sel.value = availModels[0][0];
          }
          syncBoundJudgeUi();
        }
      } catch (error) { if (revision === sessionRevision) importNotice.textContent = `读取任务失败：${error.message}`; }
    });
    turnSelect.addEventListener('change', () => {
      const selected = taskTurnRows.find(row => row.request_id === turnSelect.value);
      if (!selected) { form.elements.namedItem('task_prompt').value = ''; form.elements.namedItem('task_name').value = ''; form.elements.namedItem('model_target').value = ''; modelNotice.textContent = '执行模型会从原任务的运行记录中识别。'; invalidate(); return; }
      form.elements.namedItem('task_prompt').value = selected.prompt;
      form.elements.namedItem('task_name').value = sessionSelect.selectedOptions[0]?.textContent || '已有任务';
      const selText = sessionSelect.selectedOptions[0]?.textContent?.trim() || '';
      const promptText = String(selected.prompt || '').trim();
      const isDuplicateTitle = Boolean(selText && promptText && (promptText.startsWith(selText.slice(0, 18)) || selText.startsWith(promptText.slice(0, 18))));
      if (taskTurnRows.length > 1 || !isDuplicateTitle) {
        taskSummaryBox.hidden = false;
        taskSummaryBox.replaceChildren(el('strong', {}, '已选轮次摘要：'), renderBizMarkdown(doc, promptText.slice(0, 320)));
      } else {
        taskSummaryBox.hidden = true;
        taskSummaryBox.replaceChildren();
      }
      if (selected.plugin_name || selected.plugin_id) pluginBadge.textContent = `${selected.plugin_name || selected.plugin_id}`;
      const target = form.elements.namedItem('model_target');
      const recordedName = selected.execution_model?.name;
      const matches = entries(bootstrap.catalog?.models).filter(([, item]) => item.model_name === recordedName && item.configured === true && item.available !== false);
      target.value = matches.length === 1 && recordedName ? matches[0][0] : '';
      modelNotice.textContent = target.value ? `执行模型已沿用原任务记录：${recordedName}。` : recordedName ? `原任务模型 ${recordedName} 无法唯一匹配本机配置，请手动选择。` : '原任务运行记录中没有可唯一确认的执行模型，请手动选择。';
      importNotice.textContent = `本次起点：${selected.prompt.slice(0, 80)}。` + (selected.has_prior_context
        ? '已导入本轮任务文字；该会话有先前上下文，尚未自动恢复。'
        : '已导入任务文字；本批次将冻结新环境并重跑基线与候选，原报告仅供参考。');
      invalidate();
    });
    advanced.querySelector('[name="task_prompt"]').addEventListener('input', () => {
      if (turnSelect.value) {
        materialRevision++; materialSubmission = null; materialInspection = null; frozenEnvironmentNotes = []; freezeButton.disabled = true;
        turnSelect.value = '';
        importNotice.textContent = '任务文字已修改，已解除与原任务的绑定；请自行核对内容。';
      }
    });
    evaluationSupplement.querySelector('[name="rubric_input"]').addEventListener('input', () => {
      autoRubric = false; manualRubricBackup = ''; parsedRubricIr = null; parsedRubricRawText = ''; rubricConfirmed = false; rubricHistory = null; rubricPrevMaxMap = null; rubricRev = 1; rubricStatusNote = ''; rubricPreviewBox.replaceChildren(); materialRevision++; materialInspection = null; materialSubmission = null; frozenEnvironmentNotes = []; freezeButton.disabled = true; materialResult.replaceChildren();
    });
    if (api.taskSources) api.taskSources().then(ensure).then(response => {
      if (destroyed || route !== '#/new' || !form.isConnected) return;
      const rows = response.sessions ?? [];
      sessionSelect.replaceChildren(el('option', { value: '' }, rows.length ? '选择 WorkSwarm 会话' : '暂无本机会话'),
        ...rows.map(row => el('option', { value: row.session_id }, row.title || row.session_id)));
      if (handoffSession) {
        const session = handoffSession; handoffSession = '';
        const found = rows.find(row => row.session_id === session);
        if (!found) sessionSelect.append(el('option', { value: session }, '当前会话'));
        handoffActiveTitle = found?.title || session;
        handoffBanner.hidden = false;
        handoffBanner.textContent = `已自动带入您刚才的对话任务（${handoffActiveTitle}），正在读取对话内容…`;
        sessionSelect.value = session;
        sessionSelect.dispatchEvent(new window.Event('change', { bubbles: true }));
      }
    }).catch(error => { if (form.isConnected) importNotice.textContent = `读取会话失败：${error.message}`; });
    evaluationSupplement.querySelector('.fold-body')?.addEventListener('input', (event) => {
      if (event.target?.name === 'rubric_input') rubricSummaryBox.hidden = false;
    });
    const taskFile = el('input', { type: 'file', accept: '.json', 'aria-label': '导入任务包', onchange: event => act(async () => {
      const file = event.target.files?.[0]; if (!file) return;
      let pkg; try { pkg = JSON.parse(await file.text()); } catch { throw new Error('任务包 JSON 格式错误。'); }
      const updates = { task_name: pkg.task_input?.name, task_prompt: pkg.task_input?.prompt, output_path: pkg.task_input?.output?.relative_path, output_kind: pkg.task_input?.output?.kind, source_ref: pkg.source_ref, editable_paths: pkg.editable_paths?.join('\n'), export_paths: pkg.export_paths?.join('\n'), rubric_input: pkg.rubric_input === undefined ? undefined : typeof pkg.rubric_input === 'string' ? pkg.rubric_input : json(pkg.rubric_input), rubric_format: pkg.rubric_format };
      for (const [key,value] of Object.entries(updates)) if (value !== undefined && form.elements.namedItem(key)) form.elements.namedItem(key).value = value;
      invalidate(); message('已导入任务包，请核对三模型和预算后校验。');
    }) });
    advanced.append(el('label', { class: 'field' }, el('span', {}, '导入任务包（JSON）'), taskFile));
    const refreshModelsBtn = button('刷新模型', () => act(async () => {
      const updated = ensure(await api.bootstrap());
      bootstrap = updated;
      for (const role of ['target', 'optimizer', 'judge']) {
        const select = form.elements.namedItem(`model_${role}`), old = select.value;
        select.replaceChildren(el('option', { value: '' }, '请选择 / 待配置'), ...entries(updated.catalog?.models).map(([ref, item]) => el('option', { value: ref, disabled: item.available === false || item.enabled === false }, `${item.label ?? item.display_name ?? item.name ?? ref}${item.available === false ? '（暂不支持或配置不完整）' : ''}`)));
        select.value = old;
      }
      syncBoundJudgeUi();
      invalidate(); message('模型列表已刷新。');
    }), { 'data-action': 'refresh-models', class: 'btn sm subtle' });
    const makeModelCard = (role, label, helperTxt, isHero = false) => {
      const wrap = field(`model_${role}`, label, { value: defaults.model_refs?.[role] ?? '', options: entries(bootstrap.catalog?.models) });
      wrap.querySelector('select')?.setAttribute('data-role', role);
      if (isHero) {
        wrap.querySelector('span')?.append(' ', el('span', { class: 'fr-badge blue', style: 'margin-left:4px' }, '核心'));
      }
      return el('div', { class: isHero ? 'fr-model-hero' : 'fr-model-sub' }, wrap, el('p', { class: 'hint' }, helperTxt));
    };
    const modelSelects = [
      makeModelCard('judge', '评价模型（标准解析/二次修订与打分）', '先选评价模型：负责解析上传文档、按您的意见二次修改分类配分并严格评分。', true),
      makeModelCard('target', '助手回答模型', '负责按优化前/后的助手技能规则执行对话并生成交付物。', false),
      makeModelCard('optimizer', '提出改进思路的模型', '根据扣分根因自动推演 3 条互补改进思路并修改助手技能。', false),
    ];
    const remember = el('input', { type: 'checkbox', name: 'remember_defaults', checked: true });
    const rememberLabel = el('label', { class: 'fr-inline-check' }, remember, el('span', {}, '记住本次模型配置'));
    const step1ModelCard = el('section', { class: 'step-card' },
      el('div', { class: 'fr-between' }, el('div', { class: 'fr-row' }, el('span', { class: 'step-num' }, '1'), el('h3', {}, '选择所用模型（先指定「评价模型」）')), refreshModelsBtn),
      el('div', { class: 'fr-grid3' }, ...modelSelects),
      el('div', { class: 'fr-between fr-step-foot' }, modelNotice, rememberLabel));
    const ALGORITHM_LABELS = {
      flashrsi_shared_beam_v1: '多路共享预算演进（Shared Beam · 推荐）',
      flashrsi_task_patch_v1: '单轮快速补丁（Task Patch）',
    };
    const algEntries = entries(bootstrap.catalog?.algorithms)
      .filter(([key]) => key === 'flashrsi_shared_beam_v1' || key === 'flashrsi_task_patch_v1')
      .map(([key, item]) => [key, { ...(typeof item === 'object' && item ? item : {}), label: ALGORITHM_LABELS[key] ?? item?.label ?? key }]);
    const hasSharedBeam = algEntries.some(([key, item]) => key === 'flashrsi_shared_beam_v1' && item?.available !== false);
    const defaultAlg = hasSharedBeam ? 'flashrsi_shared_beam_v1' : 'flashrsi_task_patch_v1';
    const slotPreview = el('div', { class: 'fr-grid3', 'data-slot-preview': 'true' });
    const beamWidthInput = el('input', { type: 'hidden', name: 'beam_width', value: '1' });
    const stratLabel = el('span', {}, '选择探索思路（最多选 3 种，当前已选 3 种）');
    let stratGrid;
    const syncSlots = () => {
      const bw = Number(beamWidthInput.value || 1);
      const ops = [...(stratGrid?.querySelectorAll('input[name="beam_operators"]:checked') ?? [])].map((x) => x.value);
      stratLabel.textContent = `选择探索思路（最多选 3 种，当前已选 ${ops.length} 种）`;
      slotPreview.replaceChildren(...computeSlotAllocations(bw, ops).map((sl) => el('div', { class: 'fr-callout' }, el('strong', {}, `路线 ${sl.slot} · ${sl.bizName}`), el('div', { class: 'hint' }, `基于：${sl.parentLabel}`))));
    };
    const segBtns = [1, 2, 3].map((n) => el('button', { type: 'button', 'aria-pressed': String(n === 1), onclick: () => {
      beamWidthInput.value = String(n);
      segBtns.forEach((b, idx) => b.setAttribute('aria-pressed', String(idx + 1 === n)));
      syncSlots(); invalidate();
    } }, `保留前 ${n} 个${n === 1 ? '（默认）' : ''}`));
    const defaultOnCount = ORTHOGONAL_STRATEGIES.filter((s) => s.defaultOn).length;
    stratGrid = el('div', { class: 'fr-strat-grid' }, ...ORTHOGONAL_STRATEGIES.map((st) => {
      const box = el('input', {
        type: 'checkbox',
        name: 'beam_operators',
        value: st.id,
        checked: st.defaultOn,
        disabled: !st.defaultOn && defaultOnCount >= 3,
        onchange: () => {
          const all = [...stratGrid.querySelectorAll('input[name="beam_operators"]')];
          let on = all.filter((x) => x.checked);
          if (!on.length) {
            box.checked = true;
            on = [box];
          }
          if (on.length > 3) {
            box.checked = false;
            on = all.filter((x) => x.checked);
          }
          all.forEach((x) => {
            x.disabled = !x.checked && on.length >= 3;
            x.closest('.fr-strat-card')?.classList.toggle('checked', x.checked);
          });
          syncSlots();
        },
      });
      return el('label', { class: `fr-strat-card${st.defaultOn ? ' checked' : ''}` }, box, el('div', {}, el('strong', {}, `${st.bizName} `), el('span', { class: 'hint' }, st.code), el('div', { class: 'hint' }, st.desc)));
    }));
    const beamBox = el('div', { class: 'lab-detail', 'data-beam-config': 'true' },
      beamWidthInput,
      el('div', { class: 'fr-grid2' },
        el('div', { class: 'field' }, el('span', {}, '每轮保留进入下一轮的优版数（始终只试 3 个方向，不增加费用）'), el('div', { class: 'fr-seg' }, ...segBtns)),
        el('div', { class: 'field' }, el('span', {}, '防退化保护'), el('div', { class: 'fr-callout green' }, '已开启：若本轮新尝试都没超过当前版本，会自动保留当前版本（以本次评分为准）。'))),
      el('div', { class: 'field' }, stratLabel, stratGrid),
      el('div', { class: 'field' }, el('span', {}, '本轮 3 条探索路线预览'), slotPreview),
      field('max_rounds', '优化轮数（1–3，默认 2 轮）', { type: 'number', value: 2 }));
    const budgetFields = [
      ['max_wall_seconds', '实验总时限（秒）', 4800],
      ['per_call_timeout_seconds', '单次超时（秒）', 1200],
      ['target_max_turns', '单次最大步数', 100],
      ['optimizer_max_turns', '改进最大轮数', 10],
      ['judge_max_turns', '评分最大轮数', 8],
    ].map(([name, label, value]) => {
      const node = field(name, label, { type: 'number', value: defaults.budget?.[name] ?? value });
      node.querySelector('input')?.setAttribute('data-budget-field', name);
      return node;
    });
    const budgetGrid = el('div', { class: 'lab-detail' },
      el('div', { class: 'fr-grid3' }, ...budgetFields.slice(0, 3)),
      el('div', { class: 'fr-grid2' }, ...budgetFields.slice(3)));
    const maxWallInput = budgetGrid.querySelector('[data-budget-field="max_wall_seconds"]');
    const perCallInput = budgetGrid.querySelector('[data-budget-field="per_call_timeout_seconds"]');
    const maxTurnsInput = budgetGrid.querySelector('[data-budget-field="target_max_turns"]');
    let userEditedMaxWall = false, userEditedMaxTurns = false;
    maxWallInput?.addEventListener('input', () => { userEditedMaxWall = true; });
    maxTurnsInput?.addEventListener('input', () => { userEditedMaxTurns = true; });
    perCallInput?.addEventListener('change', () => {
      const perCall = Number(perCallInput.value);
      if (!Number.isSafeInteger(perCall) || perCall <= 0) return;
      if (maxWallInput && !userEditedMaxWall && Number(maxWallInput.value) < perCall * 4) {
        maxWallInput.value = String(perCall * 4);
      }
      if (maxTurnsInput && !userEditedMaxTurns && perCall >= 1800 && Number(maxTurnsInput.value) <= 100) {
        maxTurnsInput.value = '300';
      }
    });
    const taskPatchHint = el(
      'div',
      { class: 'fr-callout', 'data-task-patch-hint': 'true', hidden: defaultAlg === 'flashrsi_shared_beam_v1' },
      '单轮快速补丁模式：尝试 1 次，提出 1 条定向补丁；基线与候选各执行 1 次并独立评分（共 5 次调用），适合快速验证单点改动。',
    );
    const algField = field('algorithm_ref', '优化框架', { value: defaultAlg, options: algEntries });
    const algBadge = el(
      'span',
      { class: 'fr-badge', 'data-algorithm-badge': 'true' },
      defaultAlg === 'flashrsi_shared_beam_v1' ? '默认 2 轮 · 每轮 3 种思路 · 自动防退化' : '单轮快速补丁模式 · 1 次补丁验证',
    );
    const syncAlgorithmUi = () => {
      const cur = algField.querySelector('select')?.value || defaultAlg;
      const isBeam = cur === 'flashrsi_shared_beam_v1';
      beamBox.hidden = !isBeam;
      taskPatchHint.hidden = isBeam;
      algBadge.textContent = isBeam
        ? '默认 2 轮 · 每轮 3 种思路 · 自动防退化'
        : '单轮快速补丁模式 · 1 次补丁验证';
      if (isBeam) syncSlots();
    };
    algField.querySelector('select')?.addEventListener('change', () => {
      syncAlgorithmUi();
      invalidate();
    });
    const advancedFold = el('details', { class: 'fold', 'data-advanced-algorithm': 'true' },
      el('summary', {}, el('span', {}, '高级设置（已按最佳实践配好，通常无需修改）'), algBadge),
      el('div', { class: 'fold-body' },
        algField,
        ...(hasSharedBeam ? [beamBox] : []),
        taskPatchHint,
        budgetGrid,
        advanced));
    syncAlgorithmUi();
    step1ModelCard.querySelector('[name="model_judge"]').addEventListener('change', () => {
      syncBoundJudgeUi();
    });
    step1ModelCard.querySelector('[name="model_target"]').addEventListener('change', event => {
      const picked = event.target.value;
      if (picked) {
        for (const role of ['optimizer', 'judge']) {
          const sel = step1ModelCard.querySelector(`[name="model_${role}"]`);
          if (sel && !sel.value) sel.value = picked;
        }
      }
      syncBoundJudgeUi();
      modelNotice.textContent = picked ? '已选择执行模型（其余未选角色已同步填充，可按需分别调整）。' : '尚未选择助手回答模型。';
    });
    form.append(step1ModelCard, step2TaskCard, step3RubricCard, advancedFold);
    const output = el('div', { class: 'lab-preview', 'aria-live': 'polite' });
    const createButton = button('创建冻结实验', () => act(async () => {
      if (!draft?.valid) throw new Error('请先校验当前输入。');
      const receipt = ensure(await api.create({ draft_id: draft.draft_id, expected_revision: draft.revision, idempotency_key: draft.createKey, remember_defaults: remember.checked })).created;
      if (!receipt?.run_id) throw new Error('创建回执缺少 run_id。');
      saveReceipt(receipt); draft = null; await navigate(`#/run/${encodeURIComponent(receipt.run_id)}`); message('实验已冻结。只有点击“开始运行”才会派发调用。');
    }), { 'data-action': 'create', disabled: true });
    function buildRubricExtra() {
      const rawMd = String(parsedRubricRawText || '').trim();
      const targetPluginId = form.elements.namedItem('target_plugin_id')?.value?.trim() || '';
      const base = targetPluginId ? { target_plugin_id: targetPluginId } : {};
      if (parsedRubricIr) {
        const irPayload = rawMd ? { ...parsedRubricIr, raw_markdown: rawMd } : parsedRubricIr;
        return { ...base, rubric_ir: irPayload, ...(rawMd ? { rubric_raw_markdown: rawMd } : {}) };
      }
      return rawMd ? { ...base, rubric_raw_markdown: rawMd } : base;
    }
    let hasPreviewed = false;
    const previewButton = button('准备预览 / 校验', () => act(async () => {
      hasPreviewed = true;
      const revision = formRevision;
      previewButton.disabled = true;
      try {
        if (!turnSelect.value && !form.elements.namedItem('task_name').value) throw new Error('请先选择已完成的任务对话。');
        const request = turnSelect.value ? collectHistoricalDraft(form, materialSubmission, buildRubricExtra()) : collectDraft(form);
        const result = ensure(await api.preview(request)).preview;
        if (revision !== formRevision || destroyed || route !== '#/new') return;
        const freshPair = result?.baseline_strategy === 'fresh_pair';
        const environment = freshPair ? result?.execution_environment : result?.environment_equivalence;
        const missingEnvironment = Array.isArray(environment?.missing) ? environment.missing : [];
        const envReady = !turnSelect.value || ((freshPair ? environment?.ready === true : environment?.verified === true) && Array.isArray(environment?.missing) && missingEnvironment.length === 0);
        const research = result?.research_job;
        const researchReady = !research || research.status==='requirement_unknown';
        const valid = result?.valid === true && envReady && researchReady;
        draft = valid ? { ...result, createKey: window.crypto.randomUUID() } : null;
        createButton.disabled = !draft;
        output.removeAttribute('role');
        output.replaceChildren(el('h3', {}, valid ? '校验通过 · 尚未创建或运行' : '校验未通过'), ...(freshPair ? [hint('同批次基线与候选将重新执行；原报告仅作参考。')] : []), ...(!envReady ? [hint('环境一致性未证明，不能创建或启动实验。'), ...missingEnvironment.map(item => hint(`尚未验证：${known(item)}`))] : []), ...(result?.errors ?? []).map(error => hint(known(error))), ...(result?.missing ?? []).map(error => hint(`缺项：${known(error)}`)), ...(result?.unsupported ?? []).map(error => hint(`不支持：${known(error)}`)), ...(result?.limitations ?? []).map(limitation => hint(`限制：${known(limitation)}`)), ...(result?.component_mapping ? [hint(`任务插件：${known(result.component_mapping.plugin_name)}；运行组件：${known(result.component_mapping.runtime_path)}。${known(result.component_mapping.warning)}`)] : []), ...(result?.error ? [hint(result.error)] : []), el('details', { open: valid }, el('summary', {}, '请求 / 生效配置 / 来源 / 摘要'), pre({ requested_config: result?.requested_config, effective_config: result?.effective_config, field_sources: result?.field_sources, digests: result?.digests })));
        if (research) {
          const notice=hint('');output.append(notice);
          const mid=research.material_submission_id, model=research.model_ref;
          const current=()=>!destroyed && route==='#/new' && revision===formRevision && output.contains(notice) && materialSubmission===mid;
          const showResearch=state=>{
            if (!state || state.material_submission_id!==mid || state.model_ref!==model) { notice.textContent='独立研究状态无法确认。';return false; }
            if (state.status==='running') notice.textContent='正在独立研究公开来源，尚未完成核验。';
            else if (state.status==='research_complete_pending_host_certification') notice.textContent='独立研究已完成，来源、适用性与评分资格仍待宿主认证。';
            else if (state.status==='research_sample_verified_pending_scoring') notice.textContent=`已核验 ${Number(state.sample_denominator)||0} 条已知样本；其他子项仍待核，尚未评分。`;
            else if (state.status==='cutoff_unavailable') notice.textContent='任务未记录可信截止日；独立研究尚未启动。';
            else if (state.status==='requirement_unknown') notice.textContent='未识别独立基准要求，未启动独立研究；相关要求仍需核验。';
            else if (state.status==='unsupported') notice.textContent='当前任务的独立研究暂不支持，相关要求仍需核验。';
            else notice.textContent='独立研究未完成，来源和评分资格仍待核验。';
            return state.status==='running';
          };
          const pollResearch=async()=>{
            if (!current() || typeof api.researchStatus!=='function') return;
            try { const state=ensure(await api.researchStatus(mid,model)).research_job;
              if (current() && showResearch(state)) window.setTimeout(pollResearch,1500);
            } catch { if (current()) notice.textContent='独立研究状态暂时无法获取。'; }
          };
          if (showResearch(research)) window.setTimeout(pollResearch,1500);
        }
        message(valid ? '校验通过。创建会冻结计划，不会开始模型调用。' : !envReady ? '环境一致性未证明，不能创建实验。' : '实验校验未通过。', !valid);
      } catch (error) {
        if (revision !== formRevision || destroyed || route !== '#/new') return;
        draft = null; createButton.disabled = true;
        output.setAttribute('role', 'alert');
        const historicalMaterialError = Boolean(turnSelect.value) && error.code === 'HISTORICAL_MATERIAL_INVALID';
        const missingPluginSnapshot = historicalMaterialError && error.message.includes('插件快照不可用');
        output.replaceChildren(el('h3', { class: 'lab-error' }, '校验未通过 · 不能创建实验'),
          el('p', { class: 'lab-error' }, error.message),
          ...(historicalMaterialError ? [hint('环境一致性未证明，不能创建或启动实验。'),
            ...frozenEnvironmentNotes.map(hint),
            hint('原任务插件、工具、权限和连接器配置尚需完成等价验证。')] : []),
          ...(missingPluginSnapshot ? [hint('所选材料没有可用的插件文件快照，无法恢复或核实任务时的插件版本。')] : []),
          hint(missingPluginSnapshot ? '重复检查和冻结不能补齐任务执行时的插件版本；请等待运行环境自动冻结与验证能力接入。' : turnSelect.value ? '请检查并冻结所选对话和评价资料，按实际缺项提示处理。' : '请选择任务对话并检查证据。'));
        message(error.message, true);
      } finally { previewButton.disabled = false; }
    }), { 'data-action': 'preview', class: 'btn sm subtle' });
    const parseRubricBtn = typeof api.parseRubric === 'function' ? button([svgIcon('refresh'), doc.createTextNode('由评价模型解析为 100 分分类方案')], () => act(async () => {
      let rawText = form.elements.namedItem('rubric_input')?.value ?? '';
      if (!rawText.trim() && supplements.length) {
        const firstText = supplements.find((s) => /\.(md|txt|json)$/i.test(s.name || ''));
        if (firstText?.content_base64) {
          const bin = window.atob(firstText.content_base64);
          const bytes = Uint8Array.from(bin, (ch) => ch.charCodeAt(0));
          rawText = new TextDecoder().decode(bytes);
        }
      }
      if (!rawText.trim()) throw new Error('请先输入或上传评价标准文件后再解析。');
      const res = ensure(await api.parseRubric({ content: rawText, format: 'auto', model_ref: form.elements.namedItem('model_judge')?.value || null }));
      applyParsedRubric(res.rubric_ir ?? res.rubric ?? null, rawText, '已解析评价标准', { confirmed: false });
    }), { 'data-action': 'parse-rubric', class: 'btn sm subtle' }) : null;
    const setStartBusy = (busyState) => {
      quickStartButton.disabled = busyState;
      quickStartButton.textContent = busyState ? '正在启动优化…' : '开始优化';
    };
    const quickStartButton = button('开始优化', () => act(async () => {
      clearStepErrors();
      message('');
      if (sessionSelect.value && !selectedMaterials().length && taskTurnRows.length >= 1) {
        const userTarget = form.elements.namedItem('model_target')?.value || '';
        const boxes = [...materialList.querySelectorAll('[data-material-turn]')];
        for (const box of boxes) { box.checked = true; }
        if (boxes[0]) boxes[0].dispatchEvent(new window.Event('change', { bubbles: true }));
        const targetEl = form.elements.namedItem('model_target');
        if (userTarget && targetEl) targetEl.value = userTarget;
      }
      if (!form.elements.namedItem('model_judge')?.value || !form.elements.namedItem('model_target')?.value || !form.elements.namedItem('model_optimizer')?.value) {
        showStepError(stepModelError, '请先在步骤 ① 选择评价、执行与优化模型。');
        return;
      }
      if (!sessionSelect.value || !selectedMaterials().length) {
        showStepError(stepTaskError, '请先在步骤 ② 选择对话与要优化的任务轮次。');
        return;
      }
      setStartBusy(true);
      try {
        message('第 1/4 步：正在检查并冻结所选对话与评价资料…');
        const reqIds = selectedMaterials(), supps = selectedSupplements();
        if (!materialSubmission) {
          const checked = ensure(await api.checkMaterials(sessionSelect.value, reqIds, supps)).inspection;
          if (!checked?.digest) throw new Error('材料检查未返回有效摘要。');
          const eqPlugins = checked?.equipment?.plugins ?? [];
          if (eqPlugins.length >= 2) updateTargetPluginOptions(eqPlugins);
          const hasAnyRubric = checked?.rubric?.status === 'found' || Boolean(parsedRubricIr) || Boolean(parsedRubricRawText) || Boolean(form.elements.namedItem('rubric_input')?.value?.trim()) || supps.length > 0;
          if (!hasAnyRubric) {
            showStepError(stepRubricError, '请先在步骤 ③ 上传或输入评价标准文档，再开始优化。');
            return;
          }
          if (!parsedRubricIr && typeof api.parseRubric === 'function') {
            let candidateText = form.elements.namedItem('rubric_input')?.value ?? '';
            if (!candidateText.trim() && checked?.rubric?.status === 'found' && checked.rubric.value != null) {
              candidateText = typeof checked.rubric.value === 'string' ? checked.rubric.value : json(checked.rubric.value);
            }
            if (!candidateText.trim() && supps.length) {
              const firstText = supps.find((s) => /\.(md|txt|json)$/i.test(s.name || ''));
              if (firstText?.content_base64) {
                const bin = window.atob(firstText.content_base64);
                candidateText = new TextDecoder().decode(Uint8Array.from(bin, (ch) => ch.charCodeAt(0)));
              }
            }
            if (candidateText.trim()) {
              const parsedRes = await api.parseRubric({ content: candidateText, format: 'auto', model_ref: form.elements.namedItem('model_judge')?.value || null });
              if (parsedRes?.success !== false && (parsedRes?.rubric_ir || parsedRes?.rubric)) {
                applyParsedRubric(parsedRes.rubric_ir ?? parsedRes.rubric, candidateText, '已解析评价标准', { confirmed: false });
                showStepError(stepRubricError, '已按「总分 100 分、分类评分」解析上述评分标准，请业务人员在步骤 ③ 核对各分类分值并勾选确认后，再点击「开始优化」。');
                return;
              }
            }
          }
          if (parsedRubricIr) {
            const totalAlloc = rubricCalcSum(parsedRubricIr);
            if (Math.abs(totalAlloc - 100) > 0.05) {
              showStepError(stepRubricError, `各分类满分合计当前为 ${totalAlloc} 分，请调整至 100 分（或点击「按比例自动折算为 100 分」）后再确认启动。`);
              return;
            }
            if (!rubricConfirmed) {
              showStepError(stepRubricError, '请业务人员先在步骤 ③ 核对 100 分分类评分方案并勾选确认框，再点击「开始优化」。');
              return;
            }
          }
          const frozen = ensure(await api.freezeMaterials(sessionSelect.value, reqIds, checked.digest, supps)).submission;
          materialSubmission = frozen?.submission_id ?? null;
        } else if (parsedRubricIr) {
          const totalAlloc = rubricCalcSum(parsedRubricIr);
          if (Math.abs(totalAlloc - 100) > 0.05) {
            showStepError(stepRubricError, `各分类满分合计当前为 ${totalAlloc} 分，请调整至 100 分后再确认启动。`);
            return;
          }
          if (!rubricConfirmed) {
            showStepError(stepRubricError, '请业务人员先在步骤 ③ 核对 100 分分类评分方案并勾选确认框，再点击「开始优化」。');
            return;
          }
        }
        message('第 2/4 步：正在校验模型、环境与优化参数…');
        const req = collectHistoricalDraft(form, materialSubmission, buildRubricExtra());
        const prev = ensure(await api.preview(req)).preview;
        if (prev?.plugin_selection?.equipped_plugins?.length >= 2) updateTargetPluginOptions(prev.plugin_selection.equipped_plugins);
        const freshPair = prev?.baseline_strategy === 'fresh_pair';
        const env = freshPair ? prev?.execution_environment : prev?.environment_equivalence;
        const envOk = (freshPair ? env?.ready === true : env?.verified === true) && Array.isArray(env?.missing) && env.missing.length === 0;
        if (prev?.valid !== true || !envOk) {
          const errMsg = !envOk ? `环境尚未就绪：${(env?.missing ?? ['请检查运行环境']).join('、')}` : (prev?.errors ?? [prev?.error ?? '实验校验未通过']).join('；');
          if (/RUBRIC|量表|评价标准/i.test(errMsg)) { showStepError(stepRubricError, errMsg); return; }
          if (/PLUGIN_SELECTION_REQUIRED|插件/i.test(errMsg)) { showStepError(stepTaskError, errMsg); return; }
          throw new Error(errMsg);
        }
        message('第 3/4 步：正在创建冻结实验计划…');
        const created = ensure(await api.create({ draft_id: prev.draft_id, expected_revision: prev.revision, idempotency_key: window.crypto.randomUUID(), remember_defaults: remember.checked })).created;
        if (!created?.run_id || !created?.plan_digest) throw new Error('创建回执缺少 run_id 或计划摘要。');
        saveReceipt(created);
        message('第 4/4 步：正在启动优化运行…');
        await api.start(created.run_id, created.plan_digest).then(ensure);
        await navigate(`#/run/${encodeURIComponent(created.run_id)}`);
      } finally {
        setStartBusy(false);
      }
    }), { 'data-action': 'quick-start', class: 'btn primary' });
    function invalidate() {
      formRevision++; draft = null; createButton.disabled = true;
      draftValues = Object.fromEntries([...form.elements].filter(input=>input.name && input.type !== 'file').map(input=>[input.name,input.value]));
      output.removeAttribute('role');
      if (hasPreviewed) output.replaceChildren(hint('输入已改变，请重新校验。'));
      else output.replaceChildren();
    }
    form.addEventListener('input', invalidate); form.addEventListener('change', invalidate);
    const readiness = bootstrap.readiness ?? meta.readiness;
    const readinessBanner = readiness && readiness.ready === false
      ? el('div', { class: 'fr-callout rose' }, `本机运行环境尚未就绪：${readiness.missing?.join('、') || '请检查配置'}`)
      : null;
    step1ModelCard.append(stepModelError);
    step2TaskCard.append(targetPluginRow, stepTaskError);
    step3RubricCard.append(stepRubricError);
    if (retryPrefill) {
      const rp = retryPrefill;
      retryPrefill = null;
      if (rp.source_session) handoffSession = rp.source_session;
      if (rp.model_target) pendingRetryModelTarget = rp.model_target;
      if (rp.rubric_raw_markdown) {
        pendingRetryRubricRaw = rp.rubric_raw_markdown;
        parsedRubricRawText = rp.rubric_raw_markdown;
        rubricSummaryBox.replaceChildren(el('strong', {}, '已自动带回原实验的评价标准（可直接重新发起）'));
      }
      if (rp.rubric_ir) {
        pendingRetryRubricIr = rp.rubric_ir;
        applyParsedRubric(rp.rubric_ir, rp.rubric_raw_markdown || parsedRubricRawText, '原实验评分标准（请确认）', { confirmed: false });
      }
      if (rp.target_plugin_id) updateTargetPluginOptions([rp.target_plugin_id], rp.target_plugin_id);
      for (const [k, v] of [['model_target', rp.model_target], ['model_optimizer', rp.model_optimizer], ['model_judge', rp.model_judge]]) {
        const inputEl = form.elements.namedItem(k);
        if (v && inputEl) inputEl.value = v;
      }
      syncBoundJudgeUi();
      if (rp.budget && typeof rp.budget === 'object') {
        for (const [bk, bv] of Object.entries(rp.budget)) {
          const inputEl = form.elements.namedItem(bk);
          if (bv != null && inputEl) inputEl.value = String(bv);
        }
      }
      if (rp.algorithm_ref) {
        const algSel = algField.querySelector('select');
        if (algSel && [...algSel.options].some((o) => o.value === rp.algorithm_ref)) {
          algSel.value = rp.algorithm_ref;
        }
      }
      if (rp.algorithm_params && typeof rp.algorithm_params === 'object') {
        const ap = rp.algorithm_params;
        if (ap.max_rounds != null) {
          const mr = form.elements.namedItem('max_rounds');
          if (mr) mr.value = String(ap.max_rounds);
        }
        if (ap.beam_width != null) {
          const bw = Math.max(1, Math.min(3, Number(ap.beam_width) || 1));
          beamWidthInput.value = String(bw);
          segBtns.forEach((b, idx) => b.setAttribute('aria-pressed', String(idx + 1 === bw)));
        }
        if (Array.isArray(ap.operators) && ap.operators.length) {
          const pickedOps = new Set(ap.operators.slice(0, 3).map(String));
          const allBoxes = [...stratGrid.querySelectorAll('input[name="beam_operators"]')];
          const matchedCount = allBoxes.filter((x) => pickedOps.has(x.value)).length;
          if (matchedCount > 0) {
            allBoxes.forEach((x) => {
              x.checked = pickedOps.has(x.value);
              x.disabled = !x.checked && matchedCount >= 3;
              x.closest('.fr-strat-card')?.classList.toggle('checked', x.checked);
            });
          }
        }
      }
      syncAlgorithmUi();
    } else {
      syncBoundJudgeUi();
    }
    const flowGuide = el('div', { class: 'fr-flow-guide' },
      el('div', { class: 'fr-flow-item' }, el('span', { class: 'fr-flow-num' }, '1'), el('span', {}, '先选评价模型')),
      el('div', { class: 'fr-flow-item' }, el('span', { class: 'fr-flow-num' }, '2'), el('span', {}, '确认历史对话')),
      el('div', { class: 'fr-flow-item' }, el('span', { class: 'fr-flow-num' }, '3'), el('span', {}, '核对 100 分标准')));
    const heroHeader = el('div', { class: 'fr-page-head' },
      el('h2', {}, '发起一次优化实验'),
      el('p', { class: 'hint' }, '按业务工作流先选评价模型，再选定任务并确认总分 100 分的分类评分标准（无需手动选量表格式）。'));
    const topHeadRow = el('div', { class: 'fr-page-head-row' }, heroHeader, flowGuide);
    const supplementActions = el('div', { class: 'fr-row fr-fold-actions', style: 'justify-content:flex-end' },
      ...(parseRubricBtn ? [parseRubricBtn] : []));
    evaluationSupplement.querySelector('.fold-body')?.append(supplementActions);
    const devStagingFold = el('details', { class: 'fold fr-dev-fold', 'data-dev-staging': 'true' },
      el('summary', {}, el('span', {}, '分步校验与冻结创建（高级 / 调试）'), el('span', { class: 'fr-badge' }, '先校验后冻结')),
      el('div', { class: 'fold-body' },
        hint('常规使用请直接点击页面底部的「开始优化」；如需先核验环境并创建冻结计划，可使用以下分步控制。'),
        el('div', { class: 'lab-actions' }, previewButton, createButton),
        output));
    advancedFold.querySelector('.fold-body')?.append(devStagingFold);
    const submitBar = el('div', { class: 'fr-submit-bar' },
      el('div', { class: 'fr-submit-meta' },
        el('strong', {}, '确认以上 3 步信息后即可开始'),
        el('span', { class: 'hint' }, '系统将自动检查材料、冻结运行快照与 100 分分类评分标准并启动多轮演进。')),
      quickStartButton);
    content.replaceChildren(
      ...(readinessBanner ? [readinessBanner] : []),
      handoffBanner,
      topHeadRow,
      form,
      submitBar);
  }

  function exportAllowed() {
    const model = viewModel(detail);
    const selected = model.versions.find(version => version.selected);
    return model.summary.status === 'recorded' && model.summary.accepted === true
      && detail.selection?.export_event_complete === true
      && Array.isArray(detail.selection?.reason_codes) && detail.selection.reason_codes.length === 0
      && Boolean(selected && selected.label && selected.label !== 'baseline') && selected.valid === true && selected.majorError === 'none'
      && detail.checks && Object.keys(detail.checks).length === checks.length
      && checks.every(check => detail.checks?.[check] === true);
  }
  function renderDetail() {
    if (destroyed || route !== `#/run/${encodeURIComponent(currentRun)}`) return;
    const activeEl = doc.activeElement;
    const focusDescriptor = (activeEl && content.contains(activeEl)) ? {
      action: activeEl.getAttribute?.('data-action'),
      runTab: activeEl.getAttribute?.('data-run-tab'),
      nodeId: activeEl.getAttribute?.('data-node-id'),
      dimTab: activeEl.getAttribute?.('data-dim-tab'),
      tab: activeEl.getAttribute?.('data-tab'),
    } : null;
    content.querySelectorAll('.fr-graph-canvas').forEach((n) => n._cleanup?.());
    for (const existing of content.querySelectorAll('details[data-details-key]')) {
      openDetails.set(`${currentRun}:${existing.getAttribute('data-details-key')}`, Boolean(existing.open));
    }
    const prevScrollY = typeof window.scrollY === 'number' ? window.scrollY : 0;
    const model = viewModel(detail);
    const receipt = receipts.get(currentRun);
    const runId = currentRun;
    const missingEnvironment = Array.isArray(detail.environment_equivalence?.missing) ? detail.environment_equivalence.missing : [];
    const envReady = detail.historical !== true || (detail.environment_equivalence?.verified === true && Array.isArray(detail.environment_equivalence.missing) && missingEnvironment.length === 0);
    const actionToken = generation;
    const isCurrent = () => !destroyed && generation === actionToken;
    const isRunningNow = active.has(detailStatus);
    const upgradeAccepted = model.summary.accepted === true;
    const isTerminalFailed = !isRunningNow && (['failed', 'terminated', 'incomplete'].includes(detailStatus) || Boolean(detail.failure) || !model.versions.length);
    const openDeepAnalysis = (tabKey) => {
      runPageTab = 'result';
      detailTab = tabKey;
      const curFold = content.querySelector('[data-deep-fold="true"]');
      if (curFold) curFold.open = true;
      openDetails.set(`${currentRun}:deep-analysis-fold`, true);
      renderDetail();
      const target = content.querySelector('[data-deep-fold="true"]');
      if (target && typeof target.scrollIntoView === 'function') {
        try { target.scrollIntoView({ behavior: 'smooth', block: 'start' }); } catch { /* Ignore */ }
      }
    };
    const switchToPublishTab = () => act(async () => {
      runPageTab = 'publish';
      upgradeOpen = false;
      p5Backdrop.hidden = true;
      upgradeError = '';
      upgradeBusy = true;
      renderDetail();
      try {
        if (typeof api.pluginUpgradeStatus === 'function') {
          upgradeStatus = ensure(await api.pluginUpgradeStatus(runId)).plugin_upgrade ?? null;
        }
        const statusState = deriveUpgradeState(upgradeStatus ?? detail?.plugin_upgrade, null);
        if (typeof api.pluginUpgradePreflight === 'function' && upgradeAccepted && (statusState === 'not_upgraded' || statusState === 'exported_only')) {
          try { upgradePreflight = ensure(await api.pluginUpgradePreflight(runId)); }
          catch (e) { upgradePreflight = { success: false, code: e.code, error: e.message }; }
        } else {
          upgradePreflight = null;
        }
      } catch (e) { upgradeError = e.message; }
      finally { upgradeBusy = false; renderDetail(); }
    });
    const retryRunWithSameConfig = () => {
      retryPrefill = {
        source_session: detail.task?.source_task?.session_id ?? '',
        target_plugin_id: detail.plugin_id ?? detail.config?.plugin_id ?? '',
        model_target: detail.config?.model_refs?.target ?? '',
        model_optimizer: detail.config?.model_refs?.optimizer ?? '',
        model_judge: detail.config?.model_refs?.judge ?? '',
        budget: detail.config?.budget ?? null,
        algorithm_ref: detail.config?.algorithm_ref ?? detail.algorithm_ref ?? '',
        algorithm_params: detail.config?.algorithm_params ?? null,
        rubric_raw_markdown: detail.rubric_raw_markdown ?? detail.rubric_ir?.raw_markdown ?? detail.rubric?.raw_markdown ?? detail.config?.rubric_raw_markdown ?? (typeof detail.rubric === 'string' ? detail.rubric : ''),
        rubric_ir: (detail.rubric_ir && typeof detail.rubric_ir === 'object') ? detail.rubric_ir : (detail.rubric && typeof detail.rubric === 'object' ? detail.rubric : null),
      };
      navigate('#/new');
    };
    const actions = el('div', { class: 'lab-actions' }, el('a', { class: 'btn ghost small', href: '#/runs' }, '返回记录'), button('刷新详情', () => act(async () => { await navigate(route); })));
    if (detailStatus === 'created') actions.append(button('开始运行', () => act(async () => {
      if (!envReady) throw new Error('环境一致性未证明，不能启动实验。');
      const digest = detail.plan_digest ?? receipt?.plan_digest;
      if (!digest) throw new Error('缺少冻结计划摘要，请保留创建回执或补齐后端摘要读取。');
      const result = ensure(await api.start(runId, digest));
      if (!isCurrent()) return;
      detailStatus = result.state ?? result.status ?? 'unknown'; message(`开始请求已返回：${known(detailStatus)}。以持久事件为准。`);
      renderDetail(); startPolling();
    }), { class: 'btn primary', 'data-action': 'start', disabled: !envReady || !(detail.plan_digest ?? receipt?.plan_digest) || bootstrap.readiness?.ready !== true }));
    if (isRunningNow) {
      const stopBtn = button('停止运行', () => {
        confirmStopOpen = true;
        renderDetail();
      }, { 'data-action': 'stop', disabled: bootstrap.capabilities?.terminate !== true });
      actions.append(stopBtn);
    }
    if (confirmStopOpen && isRunningNow) {
      actions.append(el('span', { class: 'fr-row', 'data-stop-confirm': 'true' },
        button('确认停止运行', () => act(async () => {
          confirmStopOpen = false;
          const result = ensure(await api.stop(runId)); if (!isCurrent()) return;
          if (result.exit_confirmed === true) { detailStatus = 'terminated'; poller?.stop(); message('已确认进程退出。'); }
          else { if (result.requested) detailStatus = 'stopping'; message('停止意图已发送，退出尚未确认；继续读取持久状态。', true); }
          renderDetail();
        }), { class: 'btn small lab-error', 'data-action': 'confirm-stop' }),
        button('取消', () => { confirmStopOpen = false; renderDetail(); }, { class: 'btn ghost small' })));
    }
    actions.append(button(upgradeAccepted ? '升级或发布新版本' : '查看升级与发布状态', switchToPublishTab, {
      class: upgradeAccepted ? 'btn primary small' : 'btn ghost small',
      'data-action': 'open-upgrade',
    }));
    if (['failed', 'terminated', 'incomplete'].includes(detailStatus) || detail.failure || (!isRunningNow && !upgradeAccepted)) {
      actions.append(button('复用原配置重新发起', retryRunWithSameConfig, {
        class: (!isRunningNow && !upgradeAccepted) ? 'btn primary small' : 'btn small',
        'data-action': 'retry-config',
      }));
    }
    const exportBtn = button('检查并导出选中候选', () => act(async () => {
      if (!exportAllowed()) throw new Error('真实选择或门禁不满足候选导出要求。');
      const key = `export-${runId}-${model.summary.selectedRef}`;
      const result = ensure(await api.exportCandidate(runId, model.summary.selectedRef, key));
      if (!isCurrent()) return;
      if (!result.exported || !result.artifact_id) throw new Error('未收到候选导出回执。');
      message('已导出；本地加载状态未知。正在读取并核对下载字节。');
      await openArtifact(runId, result.artifact_id, result.digest, true);
    }), { class: 'btn small', 'data-action': 'export', disabled: !exportAllowed() });
    const exportActionRow = el('div', { class: 'fr-between fr-callout', 'data-export-box': 'true' },
      el('div', {},
        el('strong', {}, '导出候选安装包（技术审核）'),
        ...(model.versions.length > 0 ? [hint('导出按钮仅代表初步条件；导出时服务会对真实选择、候选文件和全部门禁进行完整核验。')] : [hint('完成真实选择与门禁核验后可导出。')])),
      exportBtn);
    const failure = detail.failure;
    const roleLabels = { target:'执行模型', optimizer:'优化模型', judge:'评分模型' };
    const stageLabels = { baseline:'基线', diagnosis:'归因', optimization:'优化', verification:'候选验证', selection:'选择' };
    const failureSummary = failure ? formatFailureSummary(failure) : null;
    const failureHint = failure ? el('div', {},
      el('strong', {}, `${failure.stage ? `${stageLabels[failure.stage] ?? failure.stage} · ` : ''}${failure.role ? `${roleLabels[failure.role] ?? failure.role}：` : ''}${failureSummary.label}`),
      hint(`${failureSummary.recoveryHint}${failure.exit_confirmed === false ? '（调用进程退出尚未确认）' : ''}`)) : null;
    const outcomeHint = ['invalid','inconclusive'].includes(detail.outcome) ? hint('本次未完成有效对比，不能据此采纳或发布候选。') : null;
    const activeRef = selectedVersionRef && model.versions.some((v) => v.ref === selectedVersionRef)
      ? selectedVersionRef
      : (model.summary.selectedRef || model.versions[model.versions.length - 1]?.ref || null);
    const activeVer = model.versions.find((v) => v.ref === activeRef) || model.versions[0] || null;
    const baselineVer = model.versions[0] || null;
    const upStateKey = deriveUpgradeState(upgradeStatus ?? detail.plugin_upgrade, upgradePreflight);
    const upInfo = UPGRADE_STATE_LABELS[upStateKey] || UPGRADE_STATE_LABELS.not_upgraded;
    const gateHead = formatGateHeadline(activeVer);
    const selectedVer = model.versions.find(v => v.selected);
    const pluginNameForHero = detail.plugin_display_name || detail.plugin_upgrade?.plugin_display_name || detail.plugin_id || detail.config?.plugin_id || '';
    const taskTitle = resolveRunTitle(detail, pluginNameForHero);
    const winnerVer = selectedVer || (upgradeAccepted ? activeVer : null);
    const winnerDiff = computeDimensionDiffs(baselineVer, winnerVer || baselineVer);
    const winnerProposal = winnerVer ? extractProposalSummary(winnerVer) : '';
    const verdictTone = isTerminalFailed ? 'failed' : (upgradeAccepted && winnerDiff.totalDelta > 0) ? 'improved' : 'neutral';
    const verdictKicker = isRunningNow
      ? '优化进行中'
      : isTerminalFailed
        ? '本次运行未完成'
        : upgradeAccepted
          ? (upStateKey === 'loaded_in_new_session' ? '推荐采纳新版 · 已在新对话生效' : '推荐采纳新版 · 通过全部业务决策安全检验')
          : '优化结论 · 建议保留原版（未达到自动升级条件）';
    const verdictHeadline = isRunningNow
      ? '正在自动探索更优方案，请查看下方实时进展'
      : isTerminalFailed
        ? '尚未选出优版 · 本次未完成有效对比'
        : upgradeAccepted
          ? `原版 ${known(winnerDiff.baselineTotal)} 分 → 优化版 ${known(winnerDiff.candidateTotal)} 分（+${winnerDiff.totalDelta} 分）`
          : `原版 ${known(baselineVer?.total)} 分 · 本次候选未实现净提分，已保留原版`;
    const safetyBadges = isRunningNow
      ? [
        el('span', { class: `fr-badge ${gateHead.tone}`.trim() }, `合规红线：${gateHead.text}`),
        el('span', { class: 'fr-badge blue' }, `运行阶段：${labels[detailStatus] ?? known(detailStatus)}`),
      ]
      : isTerminalFailed
        ? [
          el('span', { class: 'fr-badge rose' }, '未替换原版 · 可复用原配置重试'),
          el('span', { class: `fr-badge ${gateHead.tone}`.trim() }, `合规红线：${gateHead.text}`),
          el('span', { class: `fr-badge ${upInfo.cls}`.trim() }, `本机助手状态：${upInfo.text}`),
        ]
        : upgradeAccepted
          ? [
            el('span', { class: 'fr-badge green' }, winnerDiff.improved.length
              ? `核心提分：${winnerDiff.improved.map((d) => `「${d.name}」${d.baselineScore}→${d.candidateScore} (+${d.delta})`).join('、')}`
              : '综合表现优于原版'),
            el('span', { class: `fr-badge ${winnerDiff.regressed.length ? 'rose' : ''}`.trim() }, winnerDiff.regressed.length
              ? `需留意退化：${winnerDiff.regressed.map((d) => `「${d.name}」${d.baselineScore}→${d.candidateScore} (${d.delta})`).join('、')}`
              : `退化检查：其余 ${Math.max(0, winnerDiff.rows.length - winnerDiff.improved.length)} 项指标零退化`),
            el('span', { class: `fr-badge ${gateHead.tone}`.trim() }, `合规红线：${gateHead.text}`),
            el('span', { class: `fr-badge ${upInfo.cls}`.trim() }, `本机助手状态：${upInfo.text}`),
          ]
          : [
            el('span', { class: 'fr-badge' }, `净变化：与原版持平（${known(baselineVer?.total)} 分）`),
            ...(winnerDiff.unchangedBelowMax.length ? [el('span', { class: 'fr-badge amber' }, `仍有空间：${winnerDiff.unchangedBelowMax.map((d) => `「${d.name}」(${d.candidateScore}/${d.maxScore})`).join('、')}`)] : []),
            el('span', { class: 'fr-badge blue' }, '保护状态：已自动保留原版'),
            el('span', { class: `fr-badge ${gateHead.tone}`.trim() }, `合规红线：${gateHead.text}`),
          ];
    const anchorSummaryTxt = upgradeAccepted
      ? (winnerProposal || '已完成针对性规则加固，各评估维度未发现回归。')
      : (winnerDiff.unchangedBelowMax.length
        ? `原版主要待突破项：${winnerDiff.unchangedBelowMax.map((d) => `「${d.name}」(${d.candidateScore}/${d.maxScore})`).join('、')}；系统已保护原版不被覆盖。`
        : '系统已自动保护原版不被覆盖，可点击下方演化图谱查看各路探索详情。');
    const ruleAnchorNode = (!isRunningNow && !isTerminalFailed)
      ? el('div', { class: 'fr-rule-anchor', 'data-rule-anchor': 'true' },
        el('strong', {}, upgradeAccepted ? '改法摘要：' : '保护说明：'),
        el('span', {}, anchorSummaryTxt.length > 105 ? `${anchorSummaryTxt.slice(0, 105)}…` : anchorSummaryTxt),
        ...(winnerVer?.patchFiles?.length || activeVer?.patchFiles?.length || winnerProposal
          ? [el('button', { type: 'button', class: 'fr-link-btn', 'data-action': 'jump-rules-diff', onclick: () => openDeepAnalysis('rules') }, '查看规则改动 Diff →')]
          : []))
      : null;
    const verdictSide = (!isRunningNow && model.versions.length > 0)
      ? el('div', { class: 'fr-verdict-side' },
        button('详细分析 ↓', () => openDeepAnalysis('why'), { class: 'btn sm', 'data-action': 'jump-deep-why' }),
        el('div', { class: 'fr-trust-micro' }, upgradeAccepted
          ? (upStateKey === 'loaded_in_new_session' ? '新版已在 WorkSwarm 新对话生效 · 支持随时回退' : '升级前自动备份原版 · 支持一键回退 · 新开对话生效')
          : '未修改本地任何助手文件 · 原版持续稳定运行'))
      : null;
    const verdictBanner = el('div', { class: `fr-verdict-banner ${verdictTone}`, 'data-verdict-banner': 'true' },
      el('div', { class: 'fr-verdict-main' },
        el('div', { class: 'fr-verdict-kicker' }, verdictKicker),
        el('div', { class: 'fr-verdict-score' },
          el('span', {}, verdictHeadline),
          ...(winnerVer && upgradeAccepted ? [el('span', { class: 'fr-badge green' }, `推荐：${formatVersionBizTitle(winnerVer)}`)] : [])),
        el('div', { class: 'fr-safety-strip', 'data-safety-strip': 'true' }, ...safetyBadges),
        ...(ruleAnchorNode ? [ruleAnchorNode] : [])),
      ...(verdictSide ? [verdictSide] : []));
    const heroHeadingText = pluginNameForHero
      ? `${pluginNameForHero} · ${isRunningNow ? '正在自动优化中' : isTerminalFailed ? '运行未完成' : '优化结论'}`
      : `${taskTitle} · ${isRunningNow ? '正在自动优化中' : isTerminalFailed ? '运行未完成' : '优化结论'}`;
    const rawTaskPrompt = String(detail.task?.prompt ?? '').replace(/\s+/g, ' ').trim();
    const taskTurns = Array.isArray(detail.task?.turns) ? detail.task.turns.filter(Boolean) : [];
    const outputKindLabel = taskTurns.length > 1
      ? `${taskTurns.length} 轮连续对话`
      : detail.task?.output?.mode === 'file'
        ? `文件交付${detail.task?.output?.kind ? `（${detail.task.output.kind.toUpperCase()}）` : ''}`
        : '单轮对话';
    const rawTargetModelRef = detail.config?.model_refs?.target || '';
    const catalogModelEntry = rawTargetModelRef
      ? entries(bootstrap.catalog?.models).find(([ref, item]) => ref === rawTargetModelRef || item?.id === rawTargetModelRef)?.[1]
      : null;
    const targetModelName = catalogModelEntry?.label || catalogModelEntry?.display_name || catalogModelEntry?.model_name || catalogModelEntry?.name || detail.original_model_name || rawTargetModelRef;
    const rubricDims = detail.rubric_ir?.dimensions ?? [];
    const activeRubricDims = rubricDims.filter((d) => d?.max_score == null || Number(d.max_score) > 0);
    const displayDimCount = activeRubricDims.length || rubricDims.length;
    const rubricAggKind = detail.rubric_ir?.aggregation?.kind;
    const rubricOrigKind = detail.rubric_ir?.aggregation?.original_aggregation_kind;
    const rubricScaleMax = detail.rubric_ir?.aggregation?.scale_max;
    const rubricMaxSum = rubricDims.reduce((acc, d) => acc + (Number(d?.max_score) || 0), 0);
    const displayRubricMax = rubricAggKind === 'weighted_avg'
      ? (Number(rubricScaleMax) || 100)
      : (Number(rubricScaleMax) || rubricMaxSum);
    const rubricBadge = displayDimCount
      ? `评价标准：${displayDimCount} 项分类指标${displayRubricMax > 0 ? `（共 ${displayRubricMax} 分${(rubricAggKind === 'weighted_avg' || rubricOrigKind === 'weighted_avg') ? ' · 分类配分' : ''}）` : ''}`
      : '';
    const contextCard = (pluginNameForHero || rawTaskPrompt || targetModelName || rubricBadge)
      ? el('div', { class: 'fr-context-card', 'data-run-context': 'true' },
        el('div', { class: 'fr-context-meta' },
          ...(pluginNameForHero ? [el('span', { class: 'fr-badge blue' }, `目标助手：${pluginNameForHero}`)] : []),
          el('span', { class: 'fr-badge' }, `任务形态：${outputKindLabel}`),
          ...(targetModelName ? [el('span', { class: 'fr-badge' }, `模型：${targetModelName}`)] : []),
          ...(rubricBadge ? [el('span', { class: 'fr-badge' }, rubricBadge)] : [])),
        ...(rawTaskPrompt ? [el('p', { class: 'fr-context-prompt' }, `原始任务：${rawTaskPrompt.length > 140 ? `${rawTaskPrompt.slice(0, 140)}…` : rawTaskPrompt}`)] : []),
        ...((rawTaskPrompt.length > 140 || taskTurns.length > 1)
          ? [persistedDetails('task-context-full', { class: 'fr-context-more' },
            el('summary', {}, taskTurns.length > 1 ? `展开查看全部 ${taskTurns.length} 轮原始提问` : '展开查看完整原始任务说明'),
            el('div', { class: 'fr-context-turns' }, ...(taskTurns.length > 1
              ? taskTurns.map((t, idx) => el('div', {}, el('strong', {}, `第 ${idx + 1} 轮：`), String(t)))
              : [el('div', {}, String(detail.task?.prompt ?? ''))])))]
          : []))
      : null;
    const heroMetaRow = el('div', { class: 'fr-row', style: 'gap:8px;margin-top:4px;flex-wrap:wrap' },
      el('span', { class: 'fr-badge' }, outputKindLabel),
      ...(rubricBadge ? [el('span', { class: 'fr-badge' }, rubricBadge)] : []),
      ...(targetModelName ? [el('span', { class: 'fr-badge' }, `模型：${targetModelName}`)] : []),
      button('实验配置与任务原文 ▾', () => openDeepAnalysis('config'), { class: 'btn ghost small', 'data-action': 'open-config' }));
    const heroHead = el('div', { class: 'panel-head' },
      el('div', {},
        el('h2', {}, heroHeadingText),
        heroMetaRow),
      actions);
    const heroCard = el('section', { class: 'panel' }, heroHead, el('div', { class: 'lab-panel-body' },
      verdictBanner,
      ...(!envReady ? [el('div', { class: 'fr-callout rose' }, '环境一致性未证明，不能启动实验。', ...missingEnvironment.map(item => hint(`尚未验证：${known(item)}`)))] : []),
      ...(failureHint ? [el('div', { class: 'fr-callout rose' }, failureHint)] : []),
      ...(outcomeHint ? [el('div', { class: 'fr-callout amber' }, outcomeHint)] : [])));
    const usageText = detail.usage && typeof detail.usage === 'object'
      ? `请求 ${detail.usage.requests ?? '未知'} 次 · 输入 ${detail.usage.input_tokens ?? '未知'} / 输出 ${detail.usage.output_tokens ?? '未知'} Token`
      : known(detail.usage);
    const localLoadText = upStateKey === 'loaded_in_new_session' ? '已在新对话生效'
      : upStateKey === 'installed_pending_reload' ? '已安装待新对话加载'
      : model.summary.localLoaded === true ? '已加载'
      : model.summary.localLoaded === false ? '未加载' : '尚未升级';
    const auditOverview = panel(`运行审计摘要 · ${runId}`,
      el('p', {}, `状态：${labels[detailStatus] ?? known(detailStatus)} · 结果：${model.outcomeLabel}`),
      el('p', {}, `${model.label} · selected_ref：${model.summary.selectedRef ?? '未记录'} · 本地加载：${localLoadText}`),
      hint(`原因：${model.summary.reasonCodes.join('、') || '未记录'}；来源事件：${(detail.selection?.source_refs ?? []).join('、') || '未记录'}`),
      hint(`实际阶段：${(detail.actual_stages ?? []).join(' → ') || '尚未记录'}`),
      hint(`调用进展：${known(detail.progress?.calls_completed)} / ${known(detail.progress?.calls_started)}；模型请求次数与 Token：${usageText}；费用：${known(detail.usage?.cost)}`),
      ...(detail.baseline_strategy === 'fresh_pair' ? [hint(`同批次重新执行基线与候选；原报告仅供参考，SHA-256：${known(detail.reference_report_sha256)}。`)] : []),
      ...[...(detail.limitations ?? []), ...(detail.missing ?? []).map(item => `缺失记录：${item}`)].map(hint));
    const origScaleMax = detail.rubric_ir?.aggregation?.original_scale_max;
    const eventsForProgress = (typeof origScaleMax === 'number' && Number.isFinite(origScaleMax) && origScaleMax > 0 && Math.abs(origScaleMax - 100) > 1e-6)
      ? detailState.events.map((ev) => {
        if (ev?.type === 'evaluation.completed' && ev.payload && typeof ev.payload === 'object') {
          const scaleEvt = (v) => {
            if (typeof v !== 'number' || !Number.isFinite(v)) return v;
            const n = Number((v * (100 / origScaleMax)).toFixed(1));
            return Object.is(n, -0) ? 0 : n;
          };
          const nextPayload = {
            ...ev.payload,
            ...(typeof ev.payload.total === 'number' ? { total: scaleEvt(ev.payload.total) } : {}),
            ...(ev.payload.score_summary && typeof ev.payload.score_summary === 'object'
              ? {
                score_summary: {
                  ...ev.payload.score_summary,
                  ...(typeof ev.payload.score_summary.total === 'number' ? { total: scaleEvt(ev.payload.score_summary.total) } : {}),
                },
              }
              : {}),
          };
          return { ...ev, payload: nextPayload };
        }
        return ev;
      })
      : detailState.events;
    const liveModel = buildLiveProgressModel({ detail, events: eventsForProgress, versions: model.versions });
    const processPanel = renderLiveProgressSection(doc, liveModel, {
      completed: !isRunningNow,
      onSelectVersion: (ref) => { selectedVersionRef = ref; selectedDimId = null; dialogueFilterMode = 'changed'; runPageTab = 'result'; renderDetail(); },
      onGotoResult: !isRunningNow ? () => { runPageTab = 'result'; renderDetail(); } : null,
    });
    const bottomProcessPanel = !isRunningNow
      ? renderLiveProgressSection(doc, liveModel, {
        completed: true,
        compact: true,
        onSelectVersion: (ref) => { selectedVersionRef = ref; selectedDimId = null; dialogueFilterMode = 'changed'; renderDetail(); },
        onOpenFullProcess: () => {
          runPageTab = 'process';
          renderDetail();
          try { window.scrollTo?.(0, 0); } catch { /* Optional */ }
        },
      })
      : null;
    const hasElitism = model.versions.some((v) => v.elitismRetained);
    const candNumeric = model.versions.filter((v) => (v.round ?? 0) > 0 && typeof v.total === 'number');
    const maxCandScore = candNumeric.length ? Math.max(...candNumeric.map((v) => v.total)) : null;
    const tiedTopCount = maxCandScore != null ? candNumeric.filter((v) => v.total === maxCandScore).length : 0;
    const flowchartSub = tiedTopCount > 1
      ? '推荐理由：多条探索路线同获最高分时，系统优先推荐门禁合规、改动更聚焦且零冗余的路线；悬停高亮演化血缘，点击卡片联动上方对照'
      : '悬停或点击任意版本卡片，高亮演化脉络并联动上方「核心变化对照」与下方「详细分析」';
    const flowchartPanel = model.versions.length
      ? el('section', { class: 'panel' },
        el('div', { class: 'panel-head' },
          el('div', {}, el('h2', {}, '优化演化决策图'), el('p', { class: 'hint' }, flowchartSub)),
          el('div', { class: 'fr-row' }, el('span', { class: 'fr-badge blue' }, hasElitism ? '沿用优版·推荐' : '推荐采用'), el('span', { class: 'fr-badge green' }, '本轮入围'), el('span', { class: 'fr-badge rose' }, '未采纳'))),
        el('div', { class: 'lab-panel-body' }, renderEvolutionFlowchart(doc, model.versions, {
          selectedRef: activeRef,
          onSelect: (ref) => { selectedVersionRef = ref; selectedDimId = null; dialogueFilterMode = 'changed'; renderDetail(); },
        })))
      : null;

    // Build shared comparison & deep-analysis structures when activeVer exists
    let coreComparePanel = null;
    let deepWhyPane = null;
    let deepScorePane = null;
    let deepRulesPane = null;
    if (activeVer) {
      const origForSummary = (detail.versions ?? []).find(x => x.version_ref === activeVer.ref);
      const baseOrig = baselineVer ? (detail.versions ?? []).find(x => x.version_ref === baselineVer.ref) : null;
      const activeDiff = computeDimensionDiffs(baselineVer, activeVer);
      const activeProposal = extractProposalSummary(activeVer);
      const activeExpectedImpact = extractExpectedImpact(activeVer);
      const activeRuleFiles = extractRuleFiles(activeVer);
      const activeIsBaseline = !baselineVer || activeVer.ref === baselineVer.ref;
      const focusDims = [...activeDiff.improved, ...activeDiff.regressed];
      const scaleMax = activeDiff.totalMax || 100;
      const fmtDimScoreBadge = (score, maxScore, state) => {
        if (state === 'not_applicable') return '不涉及';
        if (state === 'error') return '评分失败';
        if (state === 'pending') return '待核实';
        if (typeof score === 'number') return maxScore != null ? `${score}/${maxScore}` : String(score);
        return '未出分';
      };

      const renderAttrRationale = (fullText, opts) => {
        const shortTxt = extractFocusExcerpt(fullText, opts);
        const fullClean = String(fullText ?? '').replace(/\s+/g, ' ').trim();
        const nodes = [el('div', {}, shortTxt)];
        if (fullClean && fullClean.length > shortTxt.length + 12) {
          nodes.push(el('details', { class: 'fr-context-more' }, el('summary', {}, '查看完整评审原话'), el('div', { class: 'hint', style: 'margin-top:4px;line-height:1.55' }, fullClean)));
        }
        return nodes;
      };

      const versionSwitcher = model.versions.length > 1
        ? el('select', {
          class: 'fr-compare-switcher',
          'aria-label': '切换对比候选版本',
          onchange: (e) => { selectedVersionRef = e.target.value; selectedDimId = null; dialogueFilterMode = 'changed'; renderDetail(); },
        }, ...model.versions.map((v) => el('option', { value: v.ref, selected: v.ref === activeVer.ref },
          `${formatVersionBizTitle(v)}（${v.total == null ? '未出分' : `${v.total}/${scaleMax}`}）`)))
        : null;
      const totalDeltaBadge = !activeIsBaseline && activeDiff.candidateTotal != null && activeDiff.baselineTotal != null
        ? el('span', { class: `fr-badge ${activeDiff.totalDelta > 0 ? 'green' : activeDiff.totalDelta < 0 ? 'rose' : ''}`.trim() },
          activeDiff.totalDelta > 0 ? `+${activeDiff.totalDelta} 分` : activeDiff.totalDelta < 0 ? `${activeDiff.totalDelta} 分` : '持平')
        : null;

      // Layer 2: Hero Core-Changes Side-by-Side Comparison Panel
      const focusTextsForDiff = [
        ...focusDims.map((d) => d.name),
        ...focusDims.map((d) => d.candidateRationale),
        ...focusDims.map((d) => d.baselineRationale),
        activeProposal,
      ].filter(Boolean);
      const compareBodyBits = [];
      if (!activeIsBaseline && !upgradeAccepted && activeDiff.totalDelta <= 0) {
        compareBodyBits.push(el('div', { class: 'fr-callout' }, '当前查看版本总分未超越原版，系统已自动保留原版；下方仅展示局部表述差异与原因供参考。'));
      }
      if (activeVer.turnOutputs?.length) {
        const dlgDiff = summarizeDialogueDiff(baselineVer?.turnOutputs ?? [], activeVer.turnOutputs, { focusTexts: focusTextsForDiff });
        if (!activeIsBaseline && baselineVer?.turnOutputs?.length) {
          const scoreAnchor = activeDiff.changedChips.length
            ? `总分变化 ${activeDiff.totalDelta > 0 ? `+${activeDiff.totalDelta}` : activeDiff.totalDelta} 分（${activeDiff.changedChips.join('、')}）`
            : `总分与原版持平（${known(activeVer.total)} 分）`;
          compareBodyBits.push(el('div', { class: 'fr-diff-exec', 'data-output-diff-summary': 'true' },
            el('div', { class: 'fr-between' },
              el('strong', {}, `真实产出差异重点总结（${scoreAnchor}）`),
              el('span', { class: 'hint' }, dlgDiff.topChangedTurns.length
                ? `共 ${dlgDiff.totalTurns} 轮对话，核心变化集中在第 ${dlgDiff.topChangedTurns.join('、')} 轮`
                : `共 ${dlgDiff.totalTurns} 轮对话，与原版整体接近`))));
        }
        compareBodyBits.push(renderRowAlignedDialogueDiff(doc, baselineVer?.turnOutputs ?? [], activeVer.turnOutputs, dlgDiff, {
          candidateLabel: formatVersionBizTitle(activeVer),
          baselineScore: activeDiff.baselineTotal,
          candidateScore: activeDiff.candidateTotal,
          totalDelta: activeDiff.totalDelta,
          activeIsBaseline,
          filterMode: dialogueFilterMode,
          onChangeFilter: (nextMode) => { dialogueFilterMode = nextMode; renderDetail(); },
          showRawJson,
          onToggleRaw: () => { showRawJson = !showRawJson; renderDetail(); },
        }));
      } else if (baselineVer?.reportArtifactId || activeVer.reportArtifactId) {
        const bArt = baselineVer?.reportArtifactId ? artifactViews.get(`${runId}:${baselineVer.reportArtifactId}`) : null;
        const cArt = activeVer.reportArtifactId ? artifactViews.get(`${runId}:${activeVer.reportArtifactId}`) : null;
        const bHtml = bArt?.text ?? '';
        const cHtml = cArt?.text ?? '';
        const needAutoLoad = [];
        if (baselineVer?.reportArtifactId && !bHtml && !autoLoadedArtifacts.has(`${runId}:${baselineVer.reportArtifactId}`)) {
          autoLoadedArtifacts.add(`${runId}:${baselineVer.reportArtifactId}`);
          needAutoLoad.push(baselineVer.reportArtifactId);
        }
        if (activeVer.reportArtifactId && !cHtml && !autoLoadedArtifacts.has(`${runId}:${activeVer.reportArtifactId}`)) {
          autoLoadedArtifacts.add(`${runId}:${activeVer.reportArtifactId}`);
          needAutoLoad.push(activeVer.reportArtifactId);
        }
        if (needAutoLoad.length && typeof api.artifact === 'function') {
          window.setTimeout(() => { for (const aid of needAutoLoad) { void openArtifact(runId, aid).catch(() => {}); } }, 0);
        }
        if (!bHtml && !cHtml) {
          compareBodyBits.push(el('div', { class: 'lab-actions' }, button('加载双栏报告对照', () => act(async () => {
            if (baselineVer?.reportArtifactId && !bHtml) await openArtifact(runId, baselineVer.reportArtifactId);
            if (activeVer.reportArtifactId && !cHtml) await openArtifact(runId, activeVer.reportArtifactId);
          }), { 'data-action': 'load-report-compare', class: 'btn sm primary' })));
        }
        if (bHtml || cHtml) {
          if (!activeIsBaseline && bHtml && cHtml) {
            const isHtmlReport = detail.task?.output?.kind === 'html' || /html/i.test(cArt?.media_type ?? bArt?.media_type ?? '') || /<!doctype\s+html|<html[\s>]/i.test(cHtml.slice(0, 512));
            const docDiff = summarizeDocumentDiff(bHtml, cHtml, { isHtml: isHtmlReport, focusTexts: focusTextsForDiff });
            const scoreAnchor = activeDiff.changedChips.length
              ? `总分变化 ${activeDiff.totalDelta > 0 ? `+${activeDiff.totalDelta}` : activeDiff.totalDelta} 分（${activeDiff.changedChips.join('、')}）`
              : `总分与原版持平（${known(activeVer.total)} 分）`;
            compareBodyBits.push(el('div', { class: 'fr-diff-exec', 'data-output-diff-summary': 'true' },
              el('strong', {}, `真实产出差异重点总结（${scoreAnchor}）`),
              el('div', { class: 'fr-doc-delta-strip' },
                el('div', { class: 'fr-doc-delta-card' }, el('span', { class: 'hint' }, '正文篇幅变化'), el('strong', {}, `${docDiff.charsBefore.toLocaleString()} → ${docDiff.charsAfter.toLocaleString()} 字（${docDiff.charDeltaPct >= 0 ? `+${docDiff.charDeltaPct}` : docDiff.charDeltaPct}%）`)),
                el('div', { class: 'fr-doc-delta-card' }, el('span', { class: 'hint' }, '结构标题变化'), el('strong', {}, `${docDiff.headingsBefore} → ${docDiff.headingsAfter} 处${docDiff.addedHeadings.length ? `（新增：${docDiff.addedHeadings[0]}）` : ''}`)),
                el('div', { class: 'fr-doc-delta-card' }, el('span', { class: 'hint' }, '可核验链接'), el('strong', {}, `${docDiff.urlsBefore} → ${docDiff.urlsAfter} 处`))),
              ...(docDiff.diffPairs.length
                ? docDiff.diffPairs.map((pair, pIdx) => el('article', { class: 'fr-turn-row is-key', 'data-doc-diff-pair': String(pIdx + 1) },
                  el('div', { class: 'fr-turn-row-bar' },
                    el('span', { class: 'fr-turn-prompt' }, `核心差异 ${pIdx + 1} · 与提分维度最相关的关键句对照`),
                    el('span', { class: 'fr-badge green' }, '核心变化')),
                  el('div', { class: 'fr-turn-grid' },
                    el('div', { class: 'fr-turn-cell' }, pair.before
                      ? el('div', { class: 'fr-diff-weak' }, el('span', { class: 'fr-diff-weak-tag' }, '原版表述'), pair.before)
                      : el('div', { class: 'hint' }, '原版此处未展开该约束/说明')),
                    el('div', { class: 'fr-turn-cell' }, pair.after
                      ? el('div', { class: 'fr-diff-ins' }, el('span', { class: 'fr-diff-ins-tag' }, '新版新增/强化'), pair.after)
                      : el('div', { class: 'hint' }, '新版已精简或合并该冗余表述')))))
                : []),
              ...(docDiff.identical ? [el('div', { class: 'hint' }, '两份产出正文内容完全一致。')] : [])));
          }
          const downloadArtId = activeVer.reportArtifactId || baselineVer?.reportArtifactId;
          compareBodyBits.push(persistedDetails(`full-output-compare:${activeVer.ref}`, { class: 'fold fr-raw-fold', open: false },
            el('summary', {}, el('span', {}, '展开完整报告原文左右对照（双栏全文预览 / 下载）'), el('span', { class: 'fr-badge' }, openDetails.get(`${currentRun}:full-output-compare:${activeVer.ref}`) ? '收起原文 ▴' : '默认收起 ▾')),
            el('div', { class: 'fold-body' }, renderReportSandbox(doc, {
              baselineHtml: bHtml, candidateHtml: cHtml, candidateLabel: formatVersionBizTitle(activeVer),
              baselineArtifactId: baselineVer?.reportArtifactId ?? '',
              candidateArtifactId: activeVer.reportArtifactId ?? '',
              outputKind: detail.task?.output?.kind ?? '',
              baselineMediaType: bArt?.media_type ?? '',
              candidateMediaType: cArt?.media_type ?? '',
              summary: formatDecisionText(activeProposal || activeVer.decisionChain?.selection_rationale || ''),
              onDownload: downloadArtId ? () => act(() => openArtifact(runId, downloadArtId, null, true)) : null,
            }))));
        }
      } else {
        compareBodyBits.push(hint('该版本暂无对话或报告产物可对比，可展开底部详细分析查看辅助记录。'));
      }

      coreComparePanel = el('section', { class: 'panel', 'data-core-compare': 'true' },
        el('div', { class: 'panel-head' },
          el('div', {},
            el('h2', {}, activeVer.turnOutputs?.length ? '推荐版 vs 原版 · 核心变化对照' : '推荐版 vs 原版 · 报告核心差异对照'),
            el('p', { class: 'hint' }, '默认聚焦影响评分的关键变化，一致内容或长报告全文已收起，点击即可展开全量核验')),
          el('div', { class: 'fr-row', style: 'gap:8px;align-items:center' },
            ...(totalDeltaBadge ? [totalDeltaBadge] : []),
            ...(versionSwitcher ? [versionSwitcher] : []))),
        el('div', { class: 'lab-panel-body' }, ...compareBodyBits));

      // Layer 4 Deep Analysis Tab Panes (Why + Scores + Rules)
      const compareBar = el('div', { class: 'fr-compare-bar' },
        el('div', { class: 'fr-compare-bar-title' },
          el('span', {}, activeIsBaseline
            ? `正在查看：原版基线 B0（${activeVer.total == null ? '未出分' : `${activeVer.total}/${scaleMax}`}）`
            : `正在对比：原版 B0（${activeDiff.baselineTotal == null ? '未出分' : `${activeDiff.baselineTotal}/${scaleMax}`}） VS ${formatVersionBizTitle(activeVer)}（${activeDiff.candidateTotal == null ? '未出分' : `${activeDiff.candidateTotal}/${scaleMax}`}）`),
          ...(totalDeltaBadge ? [totalDeltaBadge] : [])),
        ...(versionSwitcher ? [el('select', {
          class: 'fr-compare-switcher',
          'aria-label': '切换对比候选版本',
          onchange: (e) => { selectedVersionRef = e.target.value; selectedDimId = null; dialogueFilterMode = 'changed'; renderDetail(); },
        }, ...model.versions.map((v) => el('option', { value: v.ref, selected: v.ref === activeVer.ref },
          `${formatVersionBizTitle(v)}（${v.total == null ? '未出分' : `${v.total}/${scaleMax}`}）`)))] : []));

      const buildRootCauseBlock = () => {
        if (activeIsBaseline) return null;
        const baseDiff = computeDimensionDiffs(baselineVer, baselineVer);
        const baseWeak = baseDiff.unchangedBelowMax;
        const causeItems = baseWeak.length
          ? baseWeak.map((d) => `「${d.name}」(${fmtDimScoreBadge(d.candidateScore, d.maxScore, d.state)})：${extractFocusExcerpt(d.candidateRationale, { preferDeduction: true, maxLen: 95 })}`)
          : [formatDecisionText(activeVer.decisionChain?.problem_evidence || '基于原版评审反馈定位可改进项')];
        const actualOutcomeTxt = activeDiff.changedChips.length
          ? `实测结果：${activeDiff.changedChips.join('、')}（总分 ${activeDiff.totalDelta > 0 ? `+${activeDiff.totalDelta}` : activeDiff.totalDelta} 分）`
          : (activeDiff.candidateTotal == null ? '实测结果：本路未完成有效评分' : `实测结果：各维度与原版持平（总分 ${activeDiff.candidateTotal}/${scaleMax}）`);
        return el('div', { class: 'fr-root-cause', 'data-root-cause-card': 'true' },
          el('div', { class: 'fr-root-step cause' },
            el('strong', {}, '① 问题根因（原版为何扣分）'),
            ...causeItems.map((line) => el('div', {}, line))),
          el('div', { class: 'fr-root-step action' },
            el('strong', {}, '② 修改策略（为什么这么改）'),
            el('div', {}, activeProposal ? formatDecisionText(activeProposal) : '未记录修改说明'),
            ...(activeRuleFiles.length ? [el('div', { class: 'hint' }, `涉及文件：${activeRuleFiles.join('、')}`)] : [])),
          el('div', { class: 'fr-root-step effect' },
            el('strong', {}, '③ 预期影响与实测验证'),
            ...(activeExpectedImpact ? [el('div', {}, `预期改进：${activeExpectedImpact}`)] : []),
            el('div', { style: 'font-weight:600' }, actualOutcomeTxt)));
      };
      const rootCauseBlock = buildRootCauseBlock();

      const orderedDims = [
        ...activeDiff.improved,
        ...activeDiff.regressed,
        ...activeDiff.unchangedBelowMax,
        ...activeDiff.unchangedMax,
        ...(activeDiff.unscored ?? []),
      ];
      const currentDim = orderedDims.find((d) => String(d.id) === String(selectedDimId)) || orderedDims[0] || null;
      const dimTabBar = orderedDims.length
        ? el('div', { class: 'fr-dim-tabs', role: 'tablist', 'aria-label': '按评价维度切换前后对比', 'data-dim-tabs': 'true' },
          ...orderedDims.map((d) => {
            const isSel = currentDim && String(d.id) === String(currentDim.id);
            const cls = d.delta > 0 ? 'up' : d.delta < 0 ? 'down' : (d.maxScore != null && d.candidateScore != null && d.candidateScore < d.maxScore) ? 'below' : '';
            const cScoreTxt = fmtDimScoreBadge(d.candidateScore, d.maxScore, d.state);
            const tag = activeIsBaseline
              ? cScoreTxt
              : d.delta > 0
                ? `${d.baselineScore}→${d.candidateScore} (+${d.delta})`
                : d.delta < 0
                  ? `${d.baselineScore}→${d.candidateScore} (${d.delta})`
                  : d.candidateScore == null
                    ? cScoreTxt
                    : `${cScoreTxt} 持平`;
            const icon = d.delta > 0 ? '▲ ' : d.delta < 0 ? '▼ ' : d.candidateScore == null ? '• ' : (cls === 'below' ? '◎ ' : '✓ ');
            return el('button', {
              type: 'button',
              role: 'tab',
              class: `fr-dim-tab ${cls}`.trim(),
              'aria-selected': String(isSel),
              'data-dim-tab': String(d.id),
              onclick: () => { selectedDimId = String(d.id); renderDetail(); },
            }, `${icon}${d.name} · ${tag}`);
          }))
        : null;

      const activeDimCard = currentDim ? (() => {
        const d = currentDim;
        const bBadge = fmtDimScoreBadge(d.baselineScore, d.maxScore, d.baselineState);
        const cBadge = fmtDimScoreBadge(d.candidateScore, d.maxScore, d.state);
        if (activeIsBaseline) {
          return el('div', { class: 'fr-attr-box before', 'data-ba-compare': 'true' },
            el('div', { class: 'fr-attr-box-head' },
              el('span', {}, `优化前 · 原版 B0｜「${d.name}」`),
              el('span', { class: 'fr-badge' }, cBadge)),
            el('div', { class: 'fr-attr-box-body' },
              ...renderAttrRationale(d.candidateRationale, { preferDeduction: d.maxScore != null && d.candidateScore != null && d.candidateScore < d.maxScore, maxLen: 260 })));
        }
        const deltaText = d.candidateScore == null && d.baselineScore == null
          ? cBadge
          : d.delta > 0 ? `+${d.delta} 分` : d.delta < 0 ? `${d.delta} 分` : '持平';
        const deltaTone = d.delta > 0 ? 'green' : d.delta < 0 ? 'rose' : '';
        return el('div', { class: 'fr-ba-compare', 'data-ba-compare': 'true' },
          el('div', { class: 'fr-attr-box before' },
            el('div', { class: 'fr-attr-box-head' },
              el('span', {}, `优化前 · 原版 B0（${d.delta > 0 ? '为什么扣分' : '原版表现'}）`),
              el('span', { class: 'fr-badge amber' }, bBadge)),
            el('div', { class: 'fr-attr-box-body' },
              ...renderAttrRationale(d.baselineRationale, { preferDeduction: d.maxScore != null && d.baselineScore != null && d.baselineScore < d.maxScore, maxLen: 220 }))),
          el('div', { class: 'fr-ba-arrow', 'aria-hidden': 'true' },
            el('span', { class: `fr-badge ${deltaTone}`.trim() }, deltaText),
            el('span', {}, '→')),
          el('div', { class: `fr-attr-box ${d.delta < 0 ? 'regressed' : 'after'}` },
            el('div', { class: 'fr-attr-box-head' },
              el('span', {}, `优化后 · 当前版本（${d.delta > 0 ? '具体改进与提分依据' : d.delta < 0 ? '退化原因' : '复测评审依据'}）`),
              el('span', { class: `fr-badge ${deltaTone}`.trim() }, cBadge)),
            el('div', { class: 'fr-attr-box-body' },
              ...renderAttrRationale(d.candidateRationale, { preferDeduction: d.delta < 0 || (d.maxScore != null && d.candidateScore != null && d.candidateScore < d.maxScore), maxLen: 220 }))));
      })() : null;

      deepWhyPane = el('div', { class: 'fr-attr-panel', 'data-attribution-panel': 'true', hidden: detailTab !== 'why' },
        compareBar,
        ...(rootCauseBlock ? [rootCauseBlock] : []),
        ...(dimTabBar ? [el('div', { class: 'hint' }, '点击下方任意评分维度标签，切换查看该维度的「优化前 vs 优化后」逐项对比：'), dimTabBar] : []),
        ...(activeDimCard ? [activeDimCard] : []));

      const dimRows = origForSummary?.dimensions ?? [];
      const gateRows = origForSummary?.gates ?? origForSummary?.evaluation?.gates ?? [];
      const progChecks = origForSummary?.programmatic_checks ?? origForSummary?.evaluation?.programmatic_checks ?? [];
      deepScorePane = el('div', { class: 'lab-panel-body', hidden: detailTab !== 'score' },
        dimRows.length ? el('div', { class: 'lab-table-scroll' }, el('table', { class: 'lab-table fr-score-table' },
          el('thead', {}, el('tr', {}, ...['评价维度', '原版基线', '候选版本', '变化', '核验依据', '得分依据与扣分原因'].map(x => el('th', {}, x)))),
          el('tbody', {}, ...dimRows.map(r => {
            const bRow = (baseOrig?.dimensions ?? []).find((b) => (b.id && b.id === r.id) || b.name === r.name);
            const maxVal = r.max_score ?? bRow?.max_score;
            const fmtFrac = (rowObj) => {
              if (!rowObj) return '—';
              const st = rowObj.state ?? rowObj.status;
              if (st === 'not_applicable') return '不涉及';
              if (st === 'error') return '评分失败';
              if (st === 'pending') return '待人工核实';
              if (typeof rowObj.score === 'number') return maxVal != null ? `${rowObj.score}/${maxVal}` : String(rowObj.score);
              return known(rowObj.score);
            };
            const diffNum = (typeof r.score === 'number' && typeof bRow?.score === 'number' && !activeIsBaseline)
              ? Number((r.score - bRow.score).toFixed(1))
              : null;
            const deltaPill = diffNum == null
              ? el('span', { class: 'fr-badge' }, activeIsBaseline ? '基线' : '—')
              : diffNum > 0
                ? el('span', { class: 'fr-badge green' }, `+${diffNum}`)
                : diffNum < 0
                  ? el('span', { class: 'fr-badge rose' }, `${diffNum}`)
                  : el('span', { class: 'fr-badge' }, '持平');
            return el('tr', {},
              el('td', {}, r.name),
              el('td', {}, fmtFrac(bRow ?? r)),
              el('td', {}, fmtFrac(r)),
              el('td', {}, deltaPill),
              el('td', {}, formatEvidenceBasis(r.evidence_basis)),
              el('td', {}, formatDecisionText(r.rationale || r.reason || '') || '—'));
          })))) : hint('逐维评分未记录。'),
        ...(gateRows.length || progChecks.length ? [el('div', { class: 'fr-callout' },
          el('strong', {}, '底线门禁与规则检查明细'),
          ...gateRows.map((g) => hint(`红线：${g.title || g.name || g.id || '底线项'} — ${g.status === 'passed' ? '通过' : g.status === 'failed' ? '未通过' : g.status === 'pending' ? '待人工核实' : known(g.status)}${g.excerpt ? `（${formatDecisionText(g.excerpt)}）` : ''}`)),
          ...progChecks.map((c) => hint(`程序检查：${c.name || c.id || '规则项'} — ${c.passed === true ? '通过' : c.passed === false ? '未通过' : known(c.status)}`)))] : []));

      const rulePaneKids = [];
      if (!activeIsBaseline && (activeProposal || activeExpectedImpact)) {
        rulePaneKids.push(el('div', { class: 'fr-callout blue' },
          el('strong', {}, '为什么这样改（根因与修改意图）：'),
          formatDecisionText(activeProposal || ''),
          ...(activeExpectedImpact ? [el('div', { class: 'hint', style: 'margin-top:4px' }, `预期效果：${activeExpectedImpact}`)] : [])));
      }
      if (activeVer.patchFiles?.length) {
        rulePaneKids.push(el('strong', {}, `规则改了什么（${activeVer.patchFiles.length} 份文件）`));
        for (let fi = 0; fi < activeVer.patchFiles.length; fi += 1) {
          const f = activeVer.patchFiles[fi];
          const parsed = parseUnifiedDiff(f.diff ?? '');
          const diffBody = el('div', { class: 'fr-diff-code', 'data-colored-diff': 'true' },
            ...(parsed.lines.length
              ? parsed.lines.map((ln) => el('div', { class: `fr-diff-line ${ln.type}` }, ln.text || ' '))
              : [el('div', { class: 'fr-diff-line ctx' }, '（无文本行差异）')]));
          rulePaneKids.push(persistedDetails(`patch-diff:${activeVer.ref}:${fi}`, { class: 'fr-diff-file', open: fi < 2 },
            el('summary', {},
              el('span', {}, f.path || `规则文件 ${fi + 1}`),
              el('span', { class: 'fr-badge' }, `+${parsed.added} / -${parsed.removed} 行`)),
            diffBody));
        }
      } else {
        rulePaneKids.push(hint('该版本无规则文件改动。'));
      }
      deepRulesPane = el('div', { class: 'lab-panel-body', hidden: detailTab !== 'rules' }, ...rulePaneKids);
    }

    const versions = el('div', { class: 'lab-versions' }, ...model.versions.map(version => {
      const original = (detail.versions ?? []).find(item => item.version_ref === version.ref);
      const rows = original?.dimensions ?? [];
      const gate = original?.evaluation?.gate_status ?? original?.gate_status;
      const gateLabels = { passed:'通过', failed:'不通过', pending:'待核', unknown:'未知' };
      const dimVal = (row) => {
        const st = row.state ?? row.status;
        if (st === 'not_applicable') return '本次不涉及';
        if (st === 'error') return '未能完成评分';
        if (st === 'pending') return '待人工核实';
        if (typeof row.score === 'number' && typeof row.max_score === 'number') return `${row.score}/${row.max_score}`;
        return known(row.score);
      };
      return el('article', { class: 'section', 'data-version': version.ref, 'data-selected': String(version.selected) }, el('h3', {}, `${version.selected ? '● 真实选中 · ' : version.retained ? '保留基线 · ' : ''}${version.label}`), hint(`版本：${version.ref} · 分数：${known(version.total)} · 评分有效：${known(version.valid)} · 重大错误：${known(version.majorError)}`), ...(gate ? [hint(`业务门禁：${gateLabels[gate] ?? '未知'}`)] : []), el('table', { class: 'lab-table' }, el('thead', {}, el('tr', {}, ...['评价维度','得分','依据'].map(text => el('th',{},text)))), el('tbody',{},...rows.map(row=>el('tr',{},el('td',{},row.name),el('td',{},dimVal(row)),el('td',{},formatEvidenceBasis(row.evidence_basis)))))), ...(rows.length ? [] : [hint('逐维评分未记录。')]));
    }));
    const results = panel('原版 / 候选与真实选择', model.versions.length ? versions : hint('尚无可展示的版本；不会用分数或最新节点猜测选中。'), persistedDetails('tech-comparison-summary', {}, el('summary', {}, '查看技术对比摘要（供研发审计）'), pre({ comparison: detail.comparison ?? {}, checks: Object.fromEntries(checks.map(check => [check, detail.checks?.[check] ?? 'unknown'])) })));
    const calls = new Map((detail.calls ?? []).map(call => [call.call_id,call]));
    for (const event of detailState.events) if (event.call_id && event.type.startsWith('call.')) calls.set(event.call_id, { ...calls.get(event.call_id), call_id: event.call_id, role: event.payload?.role ?? calls.get(event.call_id)?.role, status: event.payload?.status ?? event.type, seq: event.seq, depends_on: event.payload?.depends_on });
    async function loadCallPage(callId, append = false) {
      const key = `${runId}:${callId}`;
      const cached = callRecords.get(key);
      if (cached && !append) return; // Reopening a call keeps its already-read prefix.
      const cursor = append ? cached?.next_cursor : undefined;
      if (append && (cursor === null || cursor === undefined)) throw new Error('调用轨迹分页回执缺少下一游标。');
      const response = ensure(await api.callRecord(runId, callId, append ? { cursor, limit: 100 } : {}));
      if (!isCurrent()) return;
      if (response.record?.call_id && response.record.call_id !== callId) throw new Error('调用回执身份不匹配，未展示其内容。');
      if (append && response.has_more && response.next_cursor === cursor) throw new Error('调用轨迹分页未前进，请重新核对记录。');
      callRecords.set(key, {
        ...response,
        record: response.record ?? cached?.record,
        native_events: [...(append ? cached?.native_events ?? [] : []), ...(response.native_events ?? [])],
      });
      renderDetail();
    }
    const callPanel = panel('调用轨迹 / 依赖', hint('按实际事件顺序展示。P0 顶层调用串行推进；只绘制记录中的显式依赖。'), ...[...calls.values()].map(call => {
      const item = el('div', { class: 'lab-call' }, button(`${call.call_id} · ${known(call.role)} · ${known(call.status)}`, () => act(() => loadCallPage(call.call_id)), { 'data-call': call.call_id }));
      const cached = callRecords.get(`${runId}:${call.call_id}`);
      if (cached) {
        item.append(hint(`已读取原生轨迹：${cached.native_events?.length ?? 0} 条；每次点击最多读取一页。`), pre(cached));
        if (cached.incomplete_tail) item.append(hint('原生轨迹尾帧不完整，仅展示完整前缀；尾帧不会作为执行事实。'));
        if (cached.missing?.length) item.append(hint(`原生轨迹缺项：${cached.missing.join('、')}`));
        if (cached.has_more) item.append(button('加载更多原生轨迹', () => act(() => loadCallPage(call.call_id, true)), { 'data-call-more': call.call_id }));
        else if (cached.incomplete_tail) item.append(button('重新读取尾帧', () => act(() => loadCallPage(call.call_id, true)), { 'data-call-retry': call.call_id }));
      }
      return item;
    }));
    const dependencies = [...calls.values()].flatMap(call => (Array.isArray(call.depends_on) ? call.depends_on : []).filter(ref => calls.has(ref)).map(ref => `${ref} → ${call.call_id}`));
    callPanel.append(dependencies.length ? pre(dependencies.join('\n')) : hint('未记录显式依赖，未绘连线。'));
    const artifacts = [...new Set([...(detail.artifacts ?? []).map(item => typeof item === 'string' ? item : item.artifact_id), ...detailState.events.flatMap(event => event.artifact_refs ?? []), ...[...callRecords.values()].flatMap(response => response.record?.artifact_refs ?? [])].filter(Boolean))];
    const artifactPanel = panel('报告与工件', hint('按已登记 artifact_id 懒读；HTML 在隔离沙箱展示。'), ...artifacts.map(id => el('div', { class: 'lab-artifact' }, button(id, () => act(() => openArtifact(runId,id)), { 'data-artifact': id }), artifactNode(`${runId}:${id}`))));
    if (!artifacts.length) artifactPanel.append(hint('尚未记录工件引用。'));
    const eventPanel = panel('持久事件', hint(`连续前缀 seq：${detailState.lastSeq}；${incompleteTail ? '尾帧不完整，等待补齐' : '按 seq 补拉，刷新不会重跑'}`), pre(detailState.events.map(event => ({ seq: event.seq, type: event.type, stage: event.stage, call_id: event.call_id, version_ref: event.version_ref }))));
    const configPanel = panel('冻结配置', persistedDetails('frozen-config', {}, el('summary', {}, '任务、模型、算法与预算'), ...parameterRows(detail.config).map(row=>hint(`${row.label}：${known(row.value)}`)), pre({ task: detail.task, config: detail.config })));
    const deepConfigPane = el('div', { class: 'lab-panel-body', hidden: detailTab !== 'config' },
      ...(contextCard ? [contextCard] : []),
      exportActionRow,
      configPanel);
    const deepTabDefs = [
      ['why', '为什么这么改（根因与维度对比）'],
      ['score', '评分与底线检查'],
      ['rules', '助手规则改了什么'],
      ['config', '实验配置与任务原文'],
    ];
    const deepTabBar = el('div', { class: 'fr-tabs' }, ...deepTabDefs.map(([tid, tlbl]) =>
      el('button', {
        type: 'button',
        'data-deep-tab': tid,
        'aria-selected': String(detailTab === tid),
        onclick: () => {
          detailTab = tid;
          const curFold = content.querySelector('[data-deep-fold="true"]');
          if (curFold) curFold.open = true;
          openDetails.set(`${currentRun}:deep-analysis-fold`, true);
          renderDetail();
        },
      }, tlbl)));
    const deepFold = persistedDetails('deep-analysis-fold', { class: 'fold fr-deep-fold', 'data-deep-fold': 'true' },
      el('summary', {},
        el('span', {}, '详细分析与辅助依据（按需展开：根因分析 / 维度对比 / 评分表 / 规则 Diff / 任务配置）'),
        el('span', { class: 'fr-badge' }, openDetails.get(`${currentRun}:deep-analysis-fold`) ? '收起详细分析 ▴' : '展开详细分析 ▾')),
      el('div', { class: 'fold-body' },
        deepTabBar,
        deepWhyPane ?? el('div', { class: 'lab-panel-body', hidden: detailTab !== 'why' }, hint('尚无可对比的版本详情。')),
        deepScorePane ?? el('div', { class: 'lab-panel-body', hidden: detailTab !== 'score' }, hint('逐维评分未记录。')),
        deepRulesPane ?? el('div', { class: 'lab-panel-body', hidden: detailTab !== 'rules' }, hint('暂无规则改动记录。')),
        deepConfigPane));
    const techFold = persistedDetails('tech-audit-fold', { class: 'fold' },
      el('summary', {}, el('span', {}, '查看技术详情与专业证据（供研发审计）'), el('span', { class: 'fr-badge' }, openDetails.get(`${currentRun}:tech-audit-fold`) ? '已展开' : '默认收起')),
      el('div', { class: 'fold-body' }, auditOverview, results, callPanel, artifactPanel, eventPanel));
    const switcherOpts = [];
    const seenSwitchIds = new Set();
    const pushSwitchOpt = (row) => {
      const id = row?.run_id;
      if (!id || seenSwitchIds.has(id)) return;
      seenSwitchIds.add(id);
      const pTitle = row.plugin_display_name || row.plugin_id || '';
      const rTitle = resolveRunTitle(row, pTitle);
      const stTxt = labels[row.status] ?? known(row.status);
      const opt = el('option', { value: id }, `${rTitle} · ${stTxt}`);
      if (id === runId) opt.selected = true;
      switcherOpts.push(opt);
    };
    pushSwitchOpt({
      run_id: runId,
      task_summary: detail.task_summary,
      name: detail.name,
      task: detail.task,
      plugin_display_name: pluginNameForHero,
      plugin_id: detail.plugin_id,
      status: detailStatus,
    });
    for (const row of rows) pushSwitchOpt(row);
    const runSwitcher = el('select', {
      class: 'fr-run-switcher',
      'data-action': 'switch-run',
      'aria-label': '快速切换不同实验',
      onchange: (e) => {
        const nextId = e.target.value;
        if (nextId && nextId !== runId) navigate(`#/run/${encodeURIComponent(nextId)}`);
      },
    }, ...switcherOpts);
    runSwitcher.value = runId;

    const runStatusPillCls = isRunningNow ? 'blue' : isTerminalFailed ? 'amber' : 'green';
    const runStatusPillTxt = labels[detailStatus] ?? known(detailStatus);
    const tabDefs = [
      ['process', '1. 运行过程', !isRunningNow && model.versions.length > 0],
      ['result', '2. 结论与差异', false],
      ['publish', '3. 升级与发布', upStateKey === 'loaded_in_new_session' || upStateKey === 'installed_pending_reload'],
    ];
    const runTabNodes = [];
    tabDefs.forEach(([tid, tlabel, isDoneMark], idx) => {
      runTabNodes.push(el('button', {
        type: 'button',
        role: 'tab',
        class: `fr-run-tab${isDoneMark ? ' done' : ''}`,
        'data-run-tab': tid,
        'aria-selected': String(runPageTab === tid),
        onclick: () => {
          if (tid === 'publish') switchToPublishTab();
          else { runPageTab = tid; renderDetail(); }
        },
      }, tlabel));
      if (idx < tabDefs.length - 1) {
        runTabNodes.push(el('span', { class: 'fr-run-tab-sep', 'aria-hidden': 'true' }, '›'));
      }
    });
    const workspaceHeader = el('section', { class: 'panel fr-run-shell', 'data-run-shell': 'true' },
      el('div', { class: 'fr-between fr-run-shell-top' },
        el('div', { class: 'fr-run-shell-info' },
          el('div', { class: 'fr-row' },
            el('a', { class: 'btn ghost sm', href: '#/runs' }, '← 返回实验列表'),
            el('span', { class: `fr-badge ${runStatusPillCls}` }, runStatusPillTxt),
            el('strong', { class: 'fr-run-shell-title' }, taskTitle)),
          el('div', { class: 'fr-row fr-run-shell-meta' },
            ...(pluginNameForHero ? [el('span', { class: 'hint' }, `助手：${pluginNameForHero}`)] : []),
            el('span', { class: 'hint' }, outputKindLabel),
            ...(rubricBadge ? [el('span', { class: 'hint' }, rubricBadge)] : []),
            ...(targetModelName ? [el('span', { class: 'hint' }, `模型：${targetModelName}`)] : []))),
        el('div', { class: 'fr-run-shell-right' }, runSwitcher)),
      el('div', { class: 'fr-run-tabs', role: 'tablist', 'aria-label': '实验阶段视图' }, ...runTabNodes));

    const publishVersionSummary = winnerVer
      ? `${formatVersionBizTitle(winnerVer)}（${known(winnerVer.total)} 分 · 原版 ${known(baselineVer?.total)} 分）`
      : (activeVer ? `${formatVersionBizTitle(activeVer)}（${known(activeVer.total)} 分）` : '暂无候选版本');
    const publishInlineSection = runPageTab === 'publish'
      ? renderUpgradeDrawer(doc, {
        ...buildUpgradeOpts(runId, model),
        inline: true,
        versionLabel: publishVersionSummary,
        publishMode,
        onChangePublishMode: (m) => { publishMode = m; renderDetail(); },
        exportNode: exportActionRow,
        onBackToResult: () => { runPageTab = 'result'; renderDetail(); },
      })
      : null;

    const orderedSections = runPageTab === 'process'
      ? [workspaceHeader, ...((isRunningNow || detailStatus === 'created') ? [heroCard] : []), processPanel, ...(flowchartPanel ? [flowchartPanel] : []), deepFold, techFold]
      : runPageTab === 'publish'
        ? [workspaceHeader, ...(publishInlineSection ? [publishInlineSection] : [])]
        : [workspaceHeader, heroCard, ...(coreComparePanel ? [coreComparePanel] : []), ...(flowchartPanel ? [flowchartPanel] : []), deepFold, ...(bottomProcessPanel ? [bottomProcessPanel] : []), techFold];
    content.replaceChildren(el('section', { 'data-detail': true, 'data-run-id': runId, class: 'lab-detail' }, ...orderedSections));
    if (focusDescriptor) {
      const sel = focusDescriptor.action ? `[data-action="${focusDescriptor.action}"]`
        : focusDescriptor.runTab ? `[data-run-tab="${focusDescriptor.runTab}"]`
          : focusDescriptor.nodeId ? `[data-node-id="${focusDescriptor.nodeId}"]`
            : focusDescriptor.dimTab ? `[data-dim-tab="${focusDescriptor.dimTab}"]`
              : focusDescriptor.tab ? `[data-tab="${focusDescriptor.tab}"]` : '';
      const targetEl = sel ? content.querySelector(sel) : null;
      if (targetEl && typeof targetEl.focus === 'function') {
        try { targetEl.focus({ preventScroll: true }); } catch { /* Optional in JSDOM. */ }
      }
    }
    if (prevScrollY > 0 && typeof window.scrollTo === 'function') {
      try { window.scrollTo(0, prevScrollY); } catch { /* Ignore in non-scrollable environments. */ }
    }
    if (upgradeOpen && runPageTab !== 'publish') renderP5Drawer(runId, model);
  }
  function buildUpgradeOpts(runId, model) {
    const win = model.versions.find((v) => v.selected) || model.versions[model.versions.length - 1];
    const pendingGates = (win?.gates ?? []).filter((g) => g.status === 'pending');
    const statusObj = upgradeStatus ?? detail?.plugin_upgrade ?? null;
    const pluginDisplayName = detail?.plugin_display_name
      ?? statusObj?.plugin_display_name
      ?? detail?.plugin_id
      ?? statusObj?.plugin_id
      ?? detail?.config?.plugin_id
      ?? '当前业务助手';
    return {
      runId,
      pluginLabel: pluginDisplayName,
      capabilities: bootstrap.capabilities ?? {},
      accepted: model.summary.accepted === true,
      statusData: statusObj,
      preflightData: upgradePreflight,
      pendingGates,
      checks: upgradeChecks,
      busy: upgradeBusy,
      errorText: upgradeError,
      onToggleCheck: (k, v) => {
        upgradeChecks = { ...upgradeChecks, [k]: v };
        if (runPageTab === 'publish') renderDetail();
        else renderP5Drawer(runId, model);
      },
      onPreflight: () => act(async () => {
        upgradeBusy = true; upgradeError = '';
        if (runPageTab === 'publish') renderDetail(); else renderP5Drawer(runId, model);
        try { upgradePreflight = ensure(await api.pluginUpgradePreflight(runId)); }
        catch (e) { upgradePreflight = { success: false, code: e.code, error: e.message }; upgradeError = e.message; }
        finally {
          upgradeBusy = false;
          if (runPageTab === 'publish') renderDetail(); else renderP5Drawer(runId, model);
        }
      }),
      onApply: () => act(async () => {
        upgradeBusy = true; upgradeError = '';
        if (runPageTab === 'publish') renderDetail(); else renderP5Drawer(runId, model);
        try {
          const res = ensure(await api.pluginUpgradeApply(runId, window.crypto.randomUUID()));
          upgradeStatus = res.plugin_upgrade ?? res; upgradePreflight = null;
          message('助手已升级，可点击按钮去 WorkSwarm 新开对话试用新版。');
        } catch (e) { upgradeError = e.message; }
        finally { upgradeBusy = false; renderDetail(); }
      }),
      onRollback: () => act(async () => {
        upgradeBusy = true; upgradeError = '';
        if (runPageTab === 'publish') renderDetail(); else renderP5Drawer(runId, model);
        try {
          const res = ensure(await api.pluginUpgradeRollback(runId, upgradeStatus?.backup_id));
          upgradeStatus = res.plugin_upgrade ?? res;
          message('已一键恢复至原版，新开对话生效。');
        } catch (e) { upgradeError = e.message; }
        finally { upgradeBusy = false; renderDetail(); }
      }),
      onRefreshStatus: () => act(async () => {
        upgradeBusy = true; upgradeError = '';
        if (runPageTab === 'publish') renderDetail(); else renderP5Drawer(runId, model);
        try {
          upgradeStatus = ensure(await api.pluginUpgradeStatus(runId)).plugin_upgrade ?? null;
          const refreshedState = deriveUpgradeState(upgradeStatus ?? detail?.plugin_upgrade, null);
          if (refreshedState !== 'not_upgraded' && refreshedState !== 'exported_only') upgradePreflight = null;
        }
        catch (e) { upgradeError = e.message; }
        finally { upgradeBusy = false; renderDetail(); }
      }),
      onOpenNewChat: () => {
        try {
          let targetOrigin = '*';
          try {
            const parentOrigin = window.parent?.location?.origin;
            if (parentOrigin && /^https?:\/\//i.test(parentOrigin)) targetOrigin = parentOrigin;
          } catch {
            try {
              const refOrigin = doc.referrer ? new URL(doc.referrer).origin : '';
              if (refOrigin && /^https?:\/\//i.test(refOrigin)) targetOrigin = refOrigin;
            } catch { /* Fallback to '*' — host validates event.origin + event.source. */ }
          }
          window.parent?.postMessage({
            type: 'flashrsi:open-new-chat',
            pluginId: detail?.plugin_id ?? statusObj?.plugin_id ?? detail?.config?.plugin_id ?? '',
            version: statusObj?.target_version ?? statusObj?.current_version ?? '',
          }, targetOrigin);
        } catch { /* Standalone preview without parent frame. */ }
      },
      onClose: closeP5Drawer,
    };
  }
  function renderP5Drawer(runId, model) {
    if (upgradeOpen && p5Backdrop.hidden && doc.activeElement && typeof doc.activeElement.focus === 'function') {
      lastFocusTrigger = doc.activeElement;
    }
    p5Backdrop.hidden = !upgradeOpen;
    if (upgradePollTimer) { window.clearTimeout(upgradePollTimer); upgradePollTimer = null; }
    if (!upgradeOpen) { p5Backdrop.replaceChildren(); return; }
    const statusObj = upgradeStatus ?? detail?.plugin_upgrade ?? null;
    const curState = deriveUpgradeState(statusObj, upgradePreflight);
    if ((curState === 'installed_pending_reload' || curState === 'rolled_back_pending_reload') && typeof api.pluginUpgradeStatus === 'function') {
      upgradePollTimer = window.setTimeout(async () => {
        if (destroyed || !upgradeOpen || currentRun !== runId) return;
        try {
          upgradeStatus = ensure(await api.pluginUpgradeStatus(runId)).plugin_upgrade ?? upgradeStatus;
          renderP5Drawer(runId, model);
          renderDetail();
        } catch { /* Silent background status check. */ }
      }, 4000);
    }
    p5Backdrop.replaceChildren(renderUpgradeDrawer(doc, buildUpgradeOpts(runId, model)));
  }
  function artifactNode(key) {
    const item = artifactViews.get(key); if (!item) return null;
    const node = el('div', { class: 'lab-artifact-view' }, hint(`${item.media_type} · ${item.bytes.length} 字节 · 摘要：${item.digest ?? '未提供'}`));
    if (item.html) node.append(el('iframe', { sandbox: '', title: 'HTML 报告沙箱预览', srcdoc: item.text, referrerPolicy: 'no-referrer' }));
    else node.append(pre(item.text));
    return node;
  }
  async function openArtifact(runId, artifactId, expectedDigest, download = false) {
    const token = generation;
    const chunks = []; let offset = 0, total = null, metadata;
    do {
      const result = ensure(await api.artifact(runId, artifactId, { offset, limit: 262144 }));
      if (destroyed || token !== generation) return;
      if (result.artifact_id && result.artifact_id !== artifactId) throw new Error('工件引用不匹配。');
      if (metadata && (result.digest !== metadata.digest || result.total_bytes !== total)) throw new Error('读取期间工件摘要或大小变化。');
      metadata = result; total = result.total_bytes;
      const bytes = result.encoding === 'base64' ? Uint8Array.from(window.atob(result.content), char => char.charCodeAt(0)) : new TextEncoder().encode(result.content ?? '');
      chunks.push(bytes);
      if (result.next_offset < offset || result.next_offset - offset !== bytes.length || result.next_offset > total || (result.next_offset === offset && offset !== total)) throw new Error('工件分页偏移无效。');
      offset = result.next_offset;
    } while (offset < total);
    const bytes = new Uint8Array(total); let position = 0; for (const chunk of chunks) { bytes.set(chunk,position); position += chunk.length; }
    const digest = expectedDigest ?? metadata.digest;
    if (digest) {
      if (!window.crypto.subtle) throw new Error('当前页面无法核对 SHA-256；请在可信同源宿主页打开。');
      const actual = [...new Uint8Array(await window.crypto.subtle.digest('SHA-256',bytes))].map(value => value.toString(16).padStart(2,'0')).join('');
      if (actual !== digest || (expectedDigest && metadata.digest !== expectedDigest)) throw new Error('工件下载摘要不一致。');
    }
    const text = new TextDecoder().decode(bytes);
    artifactViews.set(`${runId}:${artifactId}`, { ...metadata, bytes, text, html: metadata.media_type === 'text/html' || detail.task?.output?.kind === 'html' });
    if (download) {
      if (!digest) throw new Error('导出回执缺少摘要，无法核对下载。');
      const saveResult = await saveExportArtifact({
        window,
        doc,
        bytes,
        filename: artifactId,
        mediaType: metadata.media_type,
      });
      if (saveResult?.cancelled) message('已取消保存候选包。');
      else if (saveResult?.ok === false) throw new Error('保存文件失败，请重试。');
      else message('候选包已下载并核对摘要；本地加载状态未知。');
    }
    if (token === generation) renderDetail();
  }
  function startPolling() {
    poller?.stop();
    const token = generation;
    poller = createEventPoller({ api, runId: currentRun, initial: detailState, delay: pollDelay, setTimer: window.setTimeout.bind(window), clearTimer: window.clearTimeout.bind(window), onError(error) { if (token === generation) message(`事件读取暂不可用：${error.message}；保留连续 seq 后重试。`,true); }, onUpdate(update) {
      if (destroyed || token !== generation) return;
      detailState = update.state; eventStates.set(currentRun,detailState); detail = normalizeDetailTo100Scale(update.detail); incompleteTail = update.incompleteTail;
      const last = [...detailState.events].reverse().find(event=>['run.completed','run.failed','run.terminated'].includes(event.type));
      if (last) detailStatus = last.type.split('.')[1]; else if (detail.status) detailStatus = detail.status;
      if (status.classList.contains('lab-error')) message('');
      renderDetail();
    } });
    return poller.start();
  }
  async function navigate(next) {
    const token = ++generation; route = next; poller?.stop(); poller = null; loading = false;
    if (upgradePollTimer) { window.clearTimeout(upgradePollTimer); upgradePollTimer = null; }
    selectedVersionRef = null; selectedDimId = null; detailTab = 'why'; dialogueFilterMode = 'changed'; publishMode = 'hot'; upgradeOpen = false; confirmStopOpen = false; p5Backdrop.hidden = true; p5Backdrop.replaceChildren();
    upgradeStatus = null; upgradePreflight = null; upgradeChecks = {}; upgradeError = '';
    if (destroyed) return;
    if (window.location.hash !== next) window.history.replaceState(null,'',next);
    for (const link of nav.querySelectorAll('a')) { if (link.getAttribute('href') === next) link.setAttribute('aria-current','page'); else link.removeAttribute('aria-current'); }
    content.replaceChildren(hint('正在读取…')); message('');
    try {
      if (next === '#/new') { bootstrap = ensure(await api.bootstrap()); if (destroyed || token !== generation) return; renderNew(); return; }
      if (next.startsWith('#/run/')) {
        currentRun = decodeURIComponent(next.slice(6)); const runId = currentRun;
        const response = ensure(await api.run(runId)); if (destroyed || token !== generation) return;
        detail = normalizeDetailTo100Scale(response); detailState = eventStates.get(runId) ?? initialRunState();
        const rawRespMax = response?.rubric_ir?.aggregation?.scale_max;
        if (typeof rawRespMax === 'number' && Number.isFinite(rawRespMax) && rawRespMax > 0 && Math.abs(rawRespMax - 100) > 1e-6) {
          scale100RowCache.set(runId, 100 / rawRespMax);
        }
        const listing = ensure(await api.runs({ limit: 200 })); if (destroyed || token !== generation) return;
        if (Array.isArray(listing.runs)) rows = listing.runs;
        detailStatus = response.status ?? listing.runs?.find(row=>row.run_id===runId)?.status ?? receipts.get(runId)?.status ?? 'unknown';
        runPageTab = (active.has(detailStatus) || detailStatus === 'created') ? 'process' : 'result';
        renderDetail();
        // Even a terminal run needs one read of its persisted events; created runs do not poll indefinitely.
        if (detailStatus === 'created') {
          const result = ensure(await api.events(runId,detailState.lastSeq,200)); if (token !== generation) return;
          const { applyEvent } = await import('./flashLabState.js');
          for (const event of result.events ?? []) detailState = applyEvent(detailState,event);
          eventStates.set(runId,detailState); renderDetail();
        } else await startPolling();
        return;
      }
      await loadRows(); if (destroyed || token !== generation) return;
      if (next === '#/runs') renderRuns(); else renderOverview();
    } catch (error) {
      if (destroyed || token !== generation) return;
      message(error.message,true); content.replaceChildren(panel('读取未完成', hint(error.message), button('重新读取',()=>navigate(next))));
    }
  }
  const onHash = () => navigate(window.location.hash || '#/');
  const onHide = () => destroy();
  const onFocusRefreshUpgrade = () => {
    if (destroyed || !currentRun || route !== `#/run/${encodeURIComponent(currentRun)}`) return;
    const st = deriveUpgradeState(upgradeStatus ?? detail?.plugin_upgrade, upgradePreflight);
    if ((st === 'installed_pending_reload' || st === 'rolled_back_pending_reload') && typeof api.pluginUpgradeStatus === 'function') {
      void api.pluginUpgradeStatus(currentRun).then((res) => {
        if (destroyed) return;
        const nextStatus = res?.plugin_upgrade ?? null;
        if (nextStatus) {
          upgradeStatus = nextStatus;
          renderDetail();
        }
      }).catch(() => {});
    }
  };
  const onVisChange = () => { if (!doc.hidden) onFocusRefreshUpgrade(); };
  const onKeyDown = (e) => {
    if (e.key === 'Escape' && upgradeOpen && !p5Backdrop.hidden) {
      e.preventDefault();
      closeP5Drawer();
      return;
    }
    if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') {
      const activeTab = doc.activeElement;
      const tablist = activeTab?.closest?.('[role="tablist"]');
      if (tablist && activeTab?.getAttribute('role') === 'tab') {
        const tabs = [...tablist.querySelectorAll('[role="tab"]:not([disabled])')];
        const idx = tabs.indexOf(activeTab);
        if (idx >= 0 && tabs.length > 1) {
          e.preventDefault();
          const nextTab = tabs[(idx + (e.key === 'ArrowRight' ? 1 : -1) + tabs.length) % tabs.length];
          nextTab.focus();
          nextTab.click();
        }
      }
    }
  };
  function destroy() {
    destroyed = true; generation++; poller?.stop();
    if (upgradePollTimer) { window.clearTimeout(upgradePollTimer); upgradePollTimer = null; }
    themeObserver?.disconnect();
    content.querySelectorAll('.fr-graph-canvas').forEach((n) => n._cleanup?.());
    window.removeEventListener('hashchange', onHash);
    window.removeEventListener('pagehide', onHide);
    window.removeEventListener('focus', onFocusRefreshUpgrade);
    doc.removeEventListener('visibilitychange', onVisChange);
    doc.removeEventListener('keydown', onKeyDown);
  }
  return {
    async start() {
      root.replaceChildren(...(topbar ? [topbar] : []), ...(staticNav ? [] : [nav]), status, content, p5Backdrop);
      window.addEventListener('hashchange', onHash); window.addEventListener('pagehide', onHide);
      window.addEventListener('focus', onFocusRefreshUpgrade); doc.addEventListener('visibilitychange', onVisChange);
      doc.addEventListener('keydown', onKeyDown);
      try { [meta,bootstrap] = await Promise.all([api.meta().then(ensure),api.bootstrap().then(ensure)]); if (!destroyed) { await navigate(window.location.hash || '#/'); } }
      catch (error) { if (!destroyed) { message(error.message,true); content.replaceChildren(panel('连接未完成',hint(error.message),button('重试连接',()=>this.start()))); } }
    },
    navigate, destroy,
    hostState(text, kind) { if (kind === 'bad' || kind === 'warn') message(text, kind === 'bad'); },
  };
}
