// Business-first live progress visualization for long-running FlashRSI experiments.
// 100% general (arbitrary N rounds, M slots, K turns; zero domain/plugin hardcoding; zero innerHTML).

import { extractProgressFromEvents } from './flashLabState.js';
import { operatorBizLabel } from './flashLabPresentation.js';

const ACTION_CATEGORY_FALLBACK = {
  skill: '正在调用业务技能',
  search: '正在检索外部或系统资料',
  read: '正在读取并核查资料',
  write: '正在生成或更新交付内容',
  subagent: '正在协同子助手并行处理',
  evaluate: '正在对照评价标准逐项核验打分',
  propose: '正在分析失分项并构思规则改进方案',
  process: '正在执行任务处理步骤',
};

const ROLE_DEFAULT_LABEL = {
  target: '正在试跑任务并生成交付结果',
  judge: '正在对照评价标准逐项核验打分',
  optimizer: '正在分析失分项并构思规则改进方案',
};

function mk(doc, tag, attrs = {}, ...kids) {
  const n = doc.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v == null || v === false) continue;
    if (k === 'class') n.className = v;
    else if (k === 'text') n.textContent = String(v);
    else if (k.startsWith('on') && typeof v === 'function') n.addEventListener(k.slice(2), v);
    else n.setAttribute(k, v === true ? '' : String(v));
  }
  for (const c of kids.flat()) {
    if (c != null && c !== false) n.appendChild(c.nodeType ? c : doc.createTextNode(String(c)));
  }
  return n;
}

function parseTsMs(value) {
  if (typeof value === 'number' && Number.isFinite(value)) {
    return value > 1e12 ? value : value * 1000;
  }
  if (typeof value === 'string' && value.trim()) {
    const parsed = Date.parse(value);
    if (Number.isFinite(parsed)) return parsed;
  }
  return null;
}

export function formatDurationZh(seconds) {
  const sec = Math.max(0, Math.round(Number(seconds) || 0));
  if (sec < 60) return `${sec} 秒`;
  const mins = Math.floor(sec / 60);
  const rem = sec % 60;
  if (mins < 60) return rem ? `${mins} 分 ${rem} 秒` : `${mins} 分`;
  const hrs = Math.floor(mins / 60);
  const remMins = mins % 60;
  return `${hrs} 小时 ${String(remMins).padStart(2, '0')} 分`;
}

export function formatBytesZh(bytes) {
  const n = Number(bytes) || 0;
  if (n <= 0) return '';
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / (1024 * 1024)).toFixed(2)} MB`;
}

export function classifyHeartbeat(idleSeconds) {
  if (idleSeconds == null || !Number.isFinite(Number(idleSeconds))) {
    return { tone: 'blue', symbol: '○', label: '正在连接并等待最新进展' };
  }
  const sec = Math.max(0, Math.round(Number(idleSeconds)));
  if (sec <= 60) {
    return { tone: 'blue', symbol: '●', label: `刚刚活跃 · ${sec} 秒前有新进展` };
  }
  if (sec <= 180) {
    return { tone: 'blue', symbol: '◐', label: `深度处理中 · 最近活动 ${formatDurationZh(sec)}前` };
  }
  return {
    tone: 'amber',
    symbol: '▲',
    label: `较长时间无新动态（已静默 ${formatDurationZh(sec)}），可展开技术详情核查或继续等待`,
  };
}

const SVG_NS = 'http://www.w3.org/2000/svg';

function svgMk(doc, tag, attrs = {}, ...kids) {
  const n = doc.createElementNS(SVG_NS, tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v != null && v !== false) n.setAttribute(k, String(v));
  }
  for (const c of kids.flat()) if (c) n.appendChild(c);
  return n;
}

function makeSonar(doc, tone = 'blue') {
  return mk(doc, 'span', { class: `fr-sonar ${tone}`, 'aria-hidden': 'true' },
    mk(doc, 'span', { class: 'fr-sonar-ring' }),
    mk(doc, 'span', { class: 'fr-sonar-core' }));
}

function makeOrbitalSpinner(doc) {
  return svgMk(doc, 'svg', { class: 'fr-orbital', viewBox: '0 0 24 24', fill: 'none', 'aria-hidden': 'true' },
    svgMk(doc, 'circle', { cx: 12, cy: 12, r: 9, stroke: 'currentColor', 'stroke-opacity': '0.22', 'stroke-width': '2.2' }),
    svgMk(doc, 'path', { class: 'arc-outer', d: 'M12 3a9 9 0 0 1 9 9', stroke: 'currentColor', 'stroke-width': '2.4', 'stroke-linecap': 'round' }),
    svgMk(doc, 'path', { class: 'arc-inner', d: 'M12 18a6 6 0 0 1-6-6', stroke: 'var(--fr-blue)', 'stroke-width': '2', 'stroke-linecap': 'round' }));
}

function safeActionLabel(activity) {
  const raw = typeof activity?.action_label === 'string' ? activity.action_label.trim() : '';
  if (raw) return raw;
  const cat = String(activity?.action_category || '').trim();
  if (ACTION_CATEGORY_FALLBACK[cat]) return ACTION_CATEGORY_FALLBACK[cat];
  return ROLE_DEFAULT_LABEL[activity?.role] || ACTION_CATEGORY_FALLBACK.process;
}

function mergeLiveActivities({ detail, events, nowMs }) {
  const byKey = new Map();
  const completedCalls = new Set();

  for (const ev of events) {
    const cid = ev?.call_id || ev?.payload?.call_id;
    if (!cid) continue;
    if (['call.completed', 'call.failed', 'call.cancelled', 'call.terminated'].includes(ev.type)) {
      completedCalls.add(cid);
      byKey.delete(cid);
    } else if (ev.type === 'call.started' && !completedCalls.has(cid)) {
      const p = ev.payload || {};
      const startedMs = parseTsMs(p.started_at ?? ev.ts ?? ev.timestamp);
      const elapsed = startedMs != null ? Math.max(0, Math.round((nowMs - startedMs) / 1000)) : 0;
      byKey.set(cid, {
        role: p.role || 'target',
        version_id: p.version_id || ev.version_ref || (p.round_index === 0 ? 'b0' : null),
        round_index: typeof p.round_index === 'number' ? p.round_index : (p.version_id === 'b0' ? 0 : null),
        slot_index: typeof p.slot_index === 'number' ? p.slot_index : null,
        started_at: p.started_at ?? ev.ts ?? null,
        last_activity_at: p.started_at ?? ev.ts ?? null,
        elapsed_seconds: elapsed,
        idle_seconds: startedMs != null ? elapsed : null,
        steps_completed: 0,
        step_budget: null,
        turn_current: 1,
        turn_total: 1,
        active_skill: null,
        action_category: p.role === 'judge' ? 'evaluate' : p.role === 'optimizer' ? 'propose' : 'process',
        action_label: ROLE_DEFAULT_LABEL[p.role] || ACTION_CATEGORY_FALLBACK.process,
        output_files_count: 0,
        output_bytes: 0,
        proposal_summary: '',
      });
    } else if (ev.type === 'call.progress' && !completedCalls.has(cid)) {
      const p = ev.payload || {};
      const prev = byKey.get(cid) || {};
      const lastMs = parseTsMs(p.last_activity_at ?? ev.ts ?? ev.timestamp);
      const startMs = parseTsMs(p.started_at ?? prev.started_at);
      const computedIdle = lastMs != null ? Math.max(0, Math.round((nowMs - lastMs) / 1000)) : null;
      const mergedIdle = computedIdle != null
        ? Math.max(typeof p.idle_seconds === 'number' ? p.idle_seconds : 0, computedIdle)
        : (typeof p.idle_seconds === 'number' ? p.idle_seconds : prev.idle_seconds ?? null);
      byKey.set(cid, {
        ...prev,
        ...p,
        elapsed_seconds: typeof p.elapsed_seconds === 'number' ? p.elapsed_seconds : (startMs != null ? Math.max(0, Math.round((nowMs - startMs) / 1000)) : prev.elapsed_seconds ?? 0),
        idle_seconds: mergedIdle,
      });
    }
  }

  const liveFromDetail = Array.isArray(detail?.live_activity) ? detail.live_activity : [];
  for (const item of liveFromDetail) {
    if (!item || typeof item !== 'object') continue;
    const key = item.call_id || `${item.role || 'target'}:${item.version_id || 'b0'}:${item.slot_index ?? 'x'}`;
    const prev = byKey.get(key) || {};
    byKey.set(key, { ...prev, ...item });
  }

  return [...byKey.values()];
}

function buildBusinessFeed(events = [], activities = []) {
  const items = [];
  const fmtClock = (ts) => {
    const ms = parseTsMs(ts);
    if (ms == null) return '';
    const d = new Date(ms);
    return `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}:${String(d.getSeconds()).padStart(2, '0')}`;
  };
  for (const ev of events) {
    const p = ev?.payload || {};
    const time = fmtClock(ev?.ts ?? ev?.timestamp ?? p.last_activity_at ?? p.started_at);
    if (ev.type === 'run.started') {
      items.push({ time, text: '实验已启动，正在复跑优化前原版以建立可比基准' });
    } else if (ev.type === 'round.started') {
      const slotCount = Array.isArray(p.slots) ? p.slots.length : 0;
      items.push({ time, text: `进入第 ${p.round ?? 1} 轮探索${slotCount ? `（并行探索 ${slotCount} 种改进思路）` : ''}` });
    } else if (ev.type === 'candidate.proposed') {
      const opLabel = operatorBizLabel(p.operator);
      const summary = typeof p.proposal_summary === 'string' && p.proposal_summary.trim()
        ? `：${p.proposal_summary.trim().slice(0, 80)}`
        : '，开始试跑任务';
      items.push({ time, text: `${opLabel} 已提出改进思路${summary}` });
    } else if (ev.type === 'turn.completed') {
      const tIdx = p.turn_index ?? p.completed_turns;
      if (tIdx != null) items.push({ time, text: `连续对话试跑已完成第 ${tIdx} 轮` });
    } else if (ev.type === 'evaluation.completed') {
      const score = p.score_summary?.total ?? p.total;
      const vid = p.version_id || ev.version_ref;
      const who = vid === 'b0' ? '原版基线' : '候选方案';
      items.push({ time, text: `${who}已完成业务打分${score != null ? `（${score} 分）` : ''}` });
    } else if (ev.type === 'round.selected') {
      items.push({ time, text: `第 ${p.round ?? 1} 轮筛选完成，已保留当前更优版本` });
    } else if (ev.type === 'call.progress' && p.action_label) {
      items.push({ time, text: String(p.action_label) });
    }
  }
  for (const act of activities) {
    const label = safeActionLabel(act);
    const time = fmtClock(act.last_activity_at);
    if (!items.length || items[items.length - 1].text !== label) {
      items.push({ time, text: label });
    }
  }
  return items.slice(-5).reverse();
}

export function buildLiveProgressModel({ detail = {}, events = [], versions = [], nowMs = Date.now() } = {}) {
  const prog = extractProgressFromEvents(events);
  const cfg = detail?.config || {};
  const algParams = cfg.algorithm_params || {};
  const algRef = cfg.algorithm_ref || detail?.algorithm || '';
  const statusVal = String(detail?.status || '');
  const isTerminal = ['completed', 'failed', 'terminated', 'incomplete'].includes(statusVal);
  const isCompletedOk = statusVal === 'completed';
  const observedRoundCount = prog.rounds.length;
  const maxRounds = Math.max(
    1,
    Number(algParams.max_rounds ?? cfg.max_rounds ?? (observedRoundCount || 1)) || 1,
  );
  const latestRoundObj = prog.rounds[prog.rounds.length - 1] || null;
  const observedSlotCount = latestRoundObj?.slots?.length || 0;
  const candidatesPerRound = Math.max(
    1,
    Number(algParams.candidates_per_round ?? (observedSlotCount || (algRef === 'flashrsi_shared_beam_v1' ? 3 : 1))) || 1,
  );
  const actualVersionsCount = versions.length > 1 ? versions.length : 0;
  const totalVersions = isTerminal && actualVersionsCount > 0 ? actualVersionsCount : (1 + maxRounds * candidatesPerRound);

  const doneVersionIds = new Set();
  for (const v of versions) {
    if (v?.total != null || v?.valid === false || v?.vetoed) {
      doneVersionIds.add(v.versionId || v.ref);
    }
  }
  for (const ev of events) {
    if (ev.type === 'evaluation.completed' || ev.type === 'candidate.failed') {
      const vid = ev.payload?.version_id || ev.version_ref;
      if (vid) doneVersionIds.add(vid);
    }
  }
  const completedVersions = isCompletedOk && actualVersionsCount > 0
    ? Math.min(totalVersions, Math.max(doneVersionIds.size, versions.length))
    : Math.min(totalVersions, doneVersionIds.size);

  const baselineDone = doneVersionIds.has('b0') || versions.some((v) => v.round === 0 && v.total != null) || prog.currentRound > 0 || isCompletedOk;
  const currentRound = prog.currentRound;
  const milestones = [
    { key: 'baseline', label: '原版测底', doneCount: baselineDone ? 1 : 0, totalCount: 1, state: baselineDone ? 'done' : (isTerminal ? 'pending' : 'active') },
  ];
  for (let r = 1; r <= maxRounds; r += 1) {
    const rObj = prog.rounds.find((item) => item.round === r);
    const rDone = rObj
      ? rObj.slots.filter((sl) => sl.status === 'evaluated' || (sl.versionRef && doneVersionIds.has(sl.versionRef))).length
      : versions.filter((v) => v.round === r && (v.total != null || v.valid === false || v.vetoed)).length;
    const isDone = rDone >= candidatesPerRound || r < currentRound || (isCompletedOk && versions.some((v) => v.round === r));
    const isActive = !isTerminal && !isDone && (r === currentRound || (baselineDone && r === 1 && currentRound === 0));
    milestones.push({
      key: `round_${r}`,
      label: `第 ${r} 轮探索`,
      doneCount: isDone ? Math.max(candidatesPerRound, rDone) : Math.min(candidatesPerRound, rDone),
      totalCount: candidatesPerRound,
      state: isDone ? 'done' : isActive ? 'active' : 'pending',
    });
  }
  milestones.push({
    key: 'finalize',
    label: '总结定版',
    doneCount: isCompletedOk ? 1 : 0,
    totalCount: 1,
    state: isCompletedOk ? 'done' : 'pending',
  });

  const activeActivities = isTerminal ? [] : mergeLiveActivities({ detail, events, nowMs });

  const startCandidates = [
    parseTsMs(detail?.started_at),
    ...events.map((e) => parseTsMs(e?.payload?.started_at ?? e?.ts ?? e?.timestamp ?? e?.payload?.last_activity_at)),
    ...activeActivities.map((a) => parseTsMs(a?.started_at)),
  ].filter((ms) => ms != null);
  const runStartMs = startCandidates.length ? Math.min(...startCandidates) : null;
  const endCandidates = isTerminal
    ? [
      parseTsMs(detail?.completed_at),
      parseTsMs(detail?.ended_at),
      parseTsMs(detail?.updated_at),
      ...events.map((e) => parseTsMs(e?.ts ?? e?.timestamp)),
    ].filter((ms) => ms != null)
    : [];
  const runEndMs = endCandidates.length ? Math.max(...endCandidates) : nowMs;
  const fallbackElapsed = activeActivities.reduce((mx, a) => (typeof a.elapsed_seconds === 'number' && a.elapsed_seconds > mx ? a.elapsed_seconds : mx), 0);
  const runElapsedSeconds = runStartMs != null
    ? Math.max(0, Math.round((runEndMs - runStartMs) / 1000))
    : (fallbackElapsed > 0 ? fallbackElapsed : null);

  let minIdle = null;
  for (const act of activeActivities) {
    let actIdle = null;
    if (act.last_activity_at) {
      const ms = parseTsMs(act.last_activity_at);
      if (ms != null) actIdle = Math.max(0, Math.round((nowMs - ms) / 1000));
    }
    if (typeof act.idle_seconds === 'number' && Number.isFinite(act.idle_seconds)) {
      actIdle = actIdle != null ? Math.max(actIdle, act.idle_seconds) : act.idle_seconds;
    }
    if (actIdle != null) minIdle = minIdle == null ? actIdle : Math.min(minIdle, actIdle);
  }
  if (minIdle == null && detail?.live_heartbeat_at) {
    const ms = parseTsMs(detail.live_heartbeat_at);
    if (ms != null) minIdle = Math.max(0, Math.round((nowMs - ms) / 1000));
  }
  if (minIdle == null && events.length) {
    const lastEv = events[events.length - 1];
    const lastMs = parseTsMs(lastEv?.ts ?? lastEv?.timestamp ?? lastEv?.payload?.last_activity_at ?? lastEv?.payload?.started_at);
    if (lastMs != null) minIdle = Math.max(0, Math.round((nowMs - lastMs) / 1000));
  }

  const evalByVersion = new Map();
  for (const ev of events) {
    if (ev.type === 'evaluation.completed') {
      const p = ev.payload || {};
      const vid = p.version_id || ev.version_ref;
      if (vid) {
        evalByVersion.set(vid, {
          total: p.score_summary?.total ?? p.total ?? null,
          valid: p.valid ?? p.score_summary?.valid ?? null,
          gateStatus: p.score_summary?.gate_status ?? p.gate_status ?? null,
        });
      }
    }
  }
  const baselineScore = versions.find((v) => v.round === 0)?.total ?? evalByVersion.get('b0')?.total ?? null;
  const baselineActivity = activeActivities.find((a) => a.version_id === 'b0' || a.round_index === 0)
    || (!baselineDone ? activeActivities[0] || null : null);

  const proposalByVersion = new Map();
  for (const ev of events) {
    if (ev.type === 'candidate.proposed' && ev.payload?.version_id && ev.payload?.proposal_summary) {
      proposalByVersion.set(ev.payload.version_id, String(ev.payload.proposal_summary));
    }
  }

  const slots = latestRoundObj
    ? latestRoundObj.slots.map((sl, idx) => {
      const act = activeActivities.find((a) =>
        (sl.versionRef && a.version_id === sl.versionRef)
        || (a.round_index === latestRoundObj.round && a.slot_index === idx),
      ) || null;
      const ver = versions.find((v) => (sl.versionRef && (v.versionId === sl.versionRef || v.ref === sl.versionRef))
        || (v.round === latestRoundObj.round && v.operator === sl.operator)) || null;
      const evalInfo = sl.versionRef ? evalByVersion.get(sl.versionRef) : null;
      const score = ver?.total ?? evalInfo?.total ?? sl.total ?? null;
      const scored = score != null || Boolean(evalInfo) || sl.status === 'evaluated';
      const stepIndex = scored ? 4 : act?.role === 'judge' ? 3 : (act?.role === 'target' || sl.versionRef) ? 2 : 1;
      return {
        index: idx + 1,
        operator: sl.operator,
        bizName: operatorBizLabel(sl.operator),
        versionRef: ver?.ref || sl.versionRef || null,
        stepIndex,
        scored,
        score,
        delta: score != null && baselineScore != null ? Number((score - baselineScore).toFixed(1)) : null,
        gateStatus: ver?.gateStatus ?? evalInfo?.gateStatus ?? sl.gateStatus ?? null,
        proposalSummary: act?.proposal_summary || (sl.versionRef ? proposalByVersion.get(sl.versionRef) : '') || '',
        activity: act,
      };
    })
    : [];

  const numericCands = versions.filter((v) => (v.round ?? 0) > 0 && typeof v.total === 'number' && !v.vetoed);
  const bestCand = versions.find((v) => v.selected)
    || numericCands.slice().sort((a, b) => b.total - a.total)[0]
    || null;
  const bestScore = bestCand?.total ?? null;

  return {
    totalVersions,
    completedVersions,
    maxRounds,
    candidatesPerRound,
    currentRound,
    baselineDone,
    baselineScore,
    bestScore,
    bestRef: bestCand?.ref ?? null,
    bestTitle: bestCand ? (bestCand.label || bestCand.ref) : '',
    isTerminal,
    terminalStatus: statusVal,
    baselineActivity,
    milestones,
    slots,
    activeActivities,
    runElapsedSeconds,
    heartbeat: classifyHeartbeat(minIdle),
    budgetExhausted: prog.budgetExhausted,
    feed: buildBusinessFeed(events, activeActivities),
  };
}

function renderActivityMeta(doc, act) {
  if (!act) return null;
  const parts = [];
  if (typeof act.elapsed_seconds === 'number' && act.elapsed_seconds > 0) {
    parts.push(`已用时 ${formatDurationZh(act.elapsed_seconds)}`);
  }
  if (typeof act.steps_completed === 'number' && act.steps_completed > 0) {
    parts.push(act.step_budget ? `已推进 ${act.steps_completed} / ${act.step_budget} 步` : `已推进 ${act.steps_completed} 步`);
  }
  if (typeof act.turn_total === 'number' && act.turn_total > 1) {
    parts.push(`连续对话第 ${act.turn_current ?? 1} / ${act.turn_total} 轮`);
  }
  if (typeof act.output_files_count === 'number' && act.output_files_count > 0) {
    const sizeTxt = formatBytesZh(act.output_bytes);
    parts.push(`已产出 ${act.output_files_count} 份文件${sizeTxt ? `（${sizeTxt}）` : ''}`);
  }
  return parts.length ? mk(doc, 'div', { class: 'hint', text: parts.join(' · ') }) : null;
}

export function renderLiveProgressSection(doc, model, {
  onSelectVersion = null,
  completed = false,
  compact = false,
  onGotoResult = null,
  onOpenFullProcess = null,
} = {}) {
  const isDoneView = Boolean(completed || model.isTerminal);
  const isSuccessEnd = model.terminalStatus === 'completed' || (completed && !['failed', 'terminated', 'incomplete'].includes(model.terminalStatus));
  const section = mk(doc, 'section', {
    class: 'panel fr-live-card',
    'data-live-progress': 'true',
    ...(isDoneView ? { 'data-completed-process': 'true' } : {}),
    'aria-live': 'polite',
    'aria-busy': isDoneView ? 'false' : 'true',
  });

  const elapsedPart = model.runElapsedSeconds != null
    ? ` · ${isDoneView ? '总耗时' : '已运行'} ${formatDurationZh(model.runElapsedSeconds)}`
    : '';
  const headingText = isDoneView
    ? (compact ? '优化运行过程记录' : '运行过程与演化监控')
    : (model.currentRound > 0 ? `实时优化进展 · 第 ${model.currentRound} 轮探索中` : '实时优化进展 · 正在建立原版基准');
  const subText = isDoneView
    ? `已完成 ${model.completedVersions} / ${model.totalVersions} 个版本评估${elapsedPart}${model.budgetExhausted ? ' · 预算收口' : ''}`
    : `已完成 ${model.completedVersions} / ${model.totalVersions} 个版本${elapsedPart}${model.budgetExhausted ? ' · 已达预算上限自动收口' : ''}`;
  const statusPill = isDoneView
    ? mk(doc, 'span', { class: `fr-badge ${isSuccessEnd ? 'green' : 'amber'}`, text: isSuccessEnd ? '实验已结束' : '实验未完成' })
    : mk(doc, 'span', { class: `fr-badge fr-heartbeat ${model.heartbeat.tone}` },
      model.heartbeat.tone === 'amber' ? mk(doc, 'span', { class: 'fr-pulse-dot', 'aria-hidden': 'true', text: model.heartbeat.symbol }) : makeSonar(doc, 'blue'),
      mk(doc, 'span', { text: model.heartbeat.label }));

  const headRight = mk(doc, 'div', { class: 'fr-row' },
    statusPill,
    ...(typeof onGotoResult === 'function' ? [mk(doc, 'button', { type: 'button', class: 'btn primary sm', 'data-action': 'goto-result', text: '进入结论与差异 →', onclick: onGotoResult })] : []),
    ...(typeof onOpenFullProcess === 'function' ? [mk(doc, 'button', { type: 'button', class: 'btn ghost sm', 'data-action': 'open-full-process', text: '展开运行过程视图 →', onclick: onOpenFullProcess })] : []));

  const head = mk(doc, 'div', { class: 'panel-head' },
    mk(doc, 'div', {},
      mk(doc, 'h2', { text: headingText }),
      mk(doc, 'p', { class: 'hint', text: subText })),
    headRight);
  section.appendChild(head);

  const body = mk(doc, 'div', { class: 'lab-panel-body' });

  // 0. Progress Summary Bar on completed runs
  if (isDoneView && model.totalVersions > 0) {
    const pct = Math.min(100, Math.round((model.completedVersions / model.totalVersions) * 100));
    const scorePairTxt = (model.baselineScore != null && model.bestScore != null)
      ? `战绩对比：原版 ${model.baselineScore} → 最优 ${model.bestScore}`
      : (model.baselineScore != null ? `原版基线：${model.baselineScore}` : '');
    body.appendChild(mk(doc, 'div', { class: 'fr-progress-summary' },
      mk(doc, 'div', { class: 'fr-between' },
        mk(doc, 'span', { class: 'hint', text: `总体进度：${pct}%（已完成 ${model.completedVersions}/${model.totalVersions} 个版本）` }),
        ...(scorePairTxt ? [mk(doc, 'span', { class: 'fr-badge green', text: scorePairTxt })] : [])),
      mk(doc, 'div', { class: 'fr-progress-bar' },
        mk(doc, 'div', { class: 'fr-progress-fill', style: `width:${pct}%` }))));
  }

  // 1. Dynamic Connected Stage Pipeline
  const stepper = mk(doc, 'div', { class: 'fr-stepper', role: 'list', 'aria-label': '实验阶段进度' });
  model.milestones.forEach((m, idx) => {
    const icon = m.state === 'done'
      ? mk(doc, 'span', { 'aria-hidden': 'true', text: '✓' })
      : m.state === 'active'
        ? makeSonar(doc, 'blue')
        : mk(doc, 'span', { 'aria-hidden': 'true', text: '○' });
    stepper.appendChild(mk(doc, 'div', {
      class: `fr-step-pill ${m.state}`,
      role: 'listitem',
    }, icon, mk(doc, 'span', { text: m.totalCount > 1 ? `${m.label} (${m.doneCount}/${m.totalCount})` : m.label })));
    if (idx < model.milestones.length - 1) {
      const next = model.milestones[idx + 1];
      const conn = svgMk(doc, 'svg', { class: 'fr-stage-conn', viewBox: '0 0 32 14', 'aria-hidden': 'true' },
        svgMk(doc, 'line', { class: `fr-conn-line${m.state === 'done' ? ' done' : ''}`, x1: 2, y1: 7, x2: 30, y2: 7 }));
      if (!isDoneView && (m.state === 'active' || (m.state === 'done' && next.state === 'active'))) {
        conn.appendChild(svgMk(doc, 'line', { class: 'fr-conn-beam', x1: 2, y1: 7, x2: 30, y2: 7 }));
      }
      stepper.appendChild(conn);
    }
  });
  body.appendChild(stepper);

  // 2. Expectation reassurance strip (only while actively running)
  if (!isDoneView) {
    body.appendChild(mk(doc, 'div', { class: 'fr-callout blue' },
      mk(doc, 'div', { class: 'fr-row' },
        makeOrbitalSpinner(doc),
        mk(doc, 'span', { text: '长报告或多轮对话任务单轮通常需要数分钟至十余分钟；实验在后台独立运行，您可以安全切换页面或继续其他对话，随时回来查看最新进展。' }))));
  }

  // 3. Baseline card (when b0 running) OR Concurrent M-slot cards
  const renderStepProgressBar = (act) => {
    const budget = Number(act?.step_budget);
    const doneSteps = Number(act?.steps_completed);
    if (!Number.isFinite(budget) || budget <= 0 || !Number.isFinite(doneSteps) || doneSteps <= 0) return null;
    const pct = Math.min(100, Math.round((doneSteps / budget) * 100));
    return mk(doc, 'div', { class: 'fr-progress-bar' },
      mk(doc, 'div', { class: 'fr-progress-fill active', style: `width:${pct}%` }));
  };

  if (!model.slots.length && !isDoneView) {
    const act = model.baselineActivity;
    const stepIdx = act?.role === 'judge' ? 2 : 1;
    const bCard = mk(doc, 'div', { class: 'fr-callout fr-slot-card running', 'data-live-baseline': 'true' },
      mk(doc, 'div', { class: 'fr-between' },
        mk(doc, 'strong', { text: '原版测底 · 复跑优化前助手以建立可比基准分' }),
        mk(doc, 'span', { class: 'fr-badge blue' }, makeSonar(doc, 'blue'), mk(doc, 'span', { text: stepIdx === 2 ? '业务打分中' : '试跑原版中' }))),
      mk(doc, 'div', { class: 'fr-micro-steps' },
        mk(doc, 'span', { class: `fr-micro-step ${stepIdx > 1 ? 'done' : 'active'}` },
          stepIdx > 1 ? '✓ ' : makeOrbitalSpinner(doc), mk(doc, 'span', { text: '试跑原版任务' })),
        mk(doc, 'span', { class: `fr-micro-step ${stepIdx === 2 ? 'active' : 'pending'}` },
          stepIdx === 2 ? makeOrbitalSpinner(doc) : '○ ', mk(doc, 'span', { text: '业务标准打分' }))),
      mk(doc, 'p', { text: `当前动作：${safeActionLabel(act)}` }),
      renderStepProgressBar(act),
      renderActivityMeta(doc, act));
    body.appendChild(bCard);
  } else if (model.slots.length && !compact) {
    const stepNames = ['想改法', '试跑任务', '业务打分', '已出分'];
    const gridClass = model.slots.length === 2 ? 'fr-grid2' : 'fr-grid3';
    const grid = mk(doc, 'div', { class: gridClass },
      ...model.slots.map((sl) => {
        const badgeTone = sl.scored ? (sl.delta != null && sl.delta > 0 ? 'green' : 'blue') : 'blue';
        const badgeText = sl.scored
          ? `${sl.score ?? '—'} 分${sl.delta != null ? ` (${sl.delta >= 0 ? '+' : ''}${sl.delta})` : ''}`
          : stepNames[sl.stepIndex - 1];
        const slotBadge = sl.scored
          ? mk(doc, 'span', { class: `fr-badge ${badgeTone}`, text: badgeText })
          : mk(doc, 'span', { class: 'fr-badge blue' }, makeSonar(doc, 'blue'), mk(doc, 'span', { text: `${badgeText}中` }));
        const card = mk(doc, 'div', { class: `fr-callout fr-slot-card${!sl.scored && !isDoneView ? ' running' : ''}`, 'data-live-slot': String(sl.index) },
          mk(doc, 'div', { class: 'fr-between' },
            mk(doc, 'strong', { text: `思路 ${sl.index} · ${sl.bizName}` }),
            slotBadge),
          mk(doc, 'div', { class: 'fr-micro-steps' },
            ...stepNames.map((name, i) => {
              const st = (i + 1) < sl.stepIndex ? 'done' : (i + 1) === sl.stepIndex ? (sl.scored ? 'done' : 'active') : 'pending';
              const icon = st === 'done' ? '✓ ' : st === 'active' ? makeOrbitalSpinner(doc) : '○ ';
              return mk(doc, 'span', { class: `fr-micro-step ${st}` }, icon, mk(doc, 'span', { text: name }));
            })),
          sl.proposalSummary ? mk(doc, 'div', { class: 'hint', text: `改进思路：${sl.proposalSummary}` }) : null,
          !sl.scored ? mk(doc, 'div', { text: `当前动作：${safeActionLabel(sl.activity)}` }) : null,
          !sl.scored ? renderStepProgressBar(sl.activity) : null,
          renderActivityMeta(doc, sl.activity),
          sl.scored && sl.versionRef && typeof onSelectVersion === 'function'
            ? mk(doc, 'div', { class: 'lab-actions', style: 'margin-top:6px' },
              mk(doc, 'button', {
                type: 'button',
                class: 'btn ghost small',
                'data-preview-version': sl.versionRef,
                text: isDoneView ? '查看此方案改动与得分' : '提前查看此方案改动与得分',
                onclick: () => onSelectVersion(sl.versionRef),
              }))
            : null);
        return card;
      }));
    body.appendChild(grid);
  }

  // 4. Compact Business Activity Feed (recent 5)
  if (model.feed.length) {
    body.appendChild(mk(doc, 'div', { class: 'fr-feed-box' },
      mk(doc, 'span', { class: 'hint', text: isDoneView ? '执行过程动态记录' : '最近业务动态' }),
      mk(doc, 'ul', { class: 'fr-feed-list' },
        ...model.feed.map((item, idx) => mk(doc, 'li', { class: !isDoneView && idx === 0 ? 'is-new' : '' },
          !isDoneView && idx === 0 ? makeSonar(doc, 'blue') : null,
          item.time ? mk(doc, 'span', { class: 'hint fr-feed-time', text: item.time }) : null,
          mk(doc, 'span', { text: item.text }))))));
  }

  section.appendChild(body);
  return section;
}
