export const ORTHOGONAL_STRATEGIES = [
  { id: 'gepa', bizName: '精准修补弱项', code: 'GEPA', desc: '盯住扣分项与遗漏点，有针对性地打补丁', defaultOn: true },
  { id: 'opro', bizName: '参考高分规律跃迁', code: 'OPRO', desc: '总结之前得分高的写法，提出全新思路', defaultOn: true },
  { id: 'ace', bizName: '精准策展与精简优化', code: 'ACE', desc: '保留有效做法，定向修订冗余并补齐薄弱规则', defaultOn: true },
  { id: 'evoprompt', bizName: '融合两版优点', code: 'EvoPrompt', desc: '把两个较好版本的长处合并成一个新版本', defaultOn: false },
  { id: 'skilladam', bizName: '记住错题避免踩坑', code: 'SkillAdam', desc: '记录历史失败教训，防止反复犯同类错误', defaultOn: false },
  { id: 'skillopt', bizName: '多技能协同调优', code: 'SkillOpt', desc: '同时协调助手内多个业务技能联动改进', defaultOn: false },
];

export function initialRunState() {
  return { lastSeq: 0, events: [], gap: null };
}

export function applyEvent(state, event) {
  if (!event || typeof event.seq !== 'number' || event.seq < 1) {
    return state;
  }
  if (event.seq <= state.lastSeq) {
    return state;
  }
  if (event.seq !== state.lastSeq + 1) {
    return { ...state, gap: { expected: state.lastSeq + 1, received: event.seq } };
  }
  return {
    lastSeq: event.seq,
    events: [...state.events, event],
    gap: null,
  };
}

export function summarizeRun(detail) {
  const selection = detail?.selection ?? {
    status: 'missing',
    selected_ref: null,
    reason_codes: [],
    local_loaded: null,
  };
  const versions = detail?.versions ?? [];
  const recorded = selection.status === 'recorded'
    && typeof selection.selected_ref === 'string' && selection.selected_ref.length > 0;
  const finalOnly = selection.status === 'final_only' && selection.accepted === false
    && typeof selection.selected_ref === 'string' && selection.selected_ref.length > 0;
  const selected = recorded || finalOnly ? versions.find((item) => item.version_ref === selection.selected_ref) ?? null : null;
  return {
    status: selection.status ?? 'missing',
    selectedRef: selection.selected_ref ?? null,
    selectedTotal: selected ? selected.total : null,
    accepted: (recorded || finalOnly) && typeof selection.accepted === 'boolean' ? selection.accepted : null,
    reasonCodes: selection.reason_codes ?? [],
    localLoaded: selection.local_loaded ?? null,
    outcome: detail?.outcome ?? null,
  };
}

export function formatParameters(config) {
  const params = config?.algorithm_params ?? {};
  const verification = config?.verification ?? {};
  const isBeam = config?.algorithm_ref === 'flashrsi_shared_beam_v1'
    || params.candidates_per_round !== undefined
    || params.beam_width !== undefined;
  if (isBeam) {
    const ops = Array.isArray(params.operators) ? params.operators : ['gepa', 'opro', 'ace'];
    return [
      { key: 'max_rounds', label: '优化轮数', value: params.max_rounds ?? 2 },
      { key: 'candidates_per_round', label: '每轮探索思路数', value: params.candidates_per_round ?? 3 },
      { key: 'beam_width', label: '每轮保留优版数', value: params.beam_width ?? 1 },
      { key: 'elitism', label: '自动保留历史优版', value: params.elitism !== false ? '已开启' : '未开启' },
      { key: 'operators', label: '探索策略组合', value: ops.join(' + ') },
    ];
  }
  return [
    { key: 'max_attempts', label: '优化尝试', value: params.max_attempts ?? null },
    { key: 'candidate_limit', label: '候选数', value: params.candidate_limit ?? null },
    {
      key: 'executions_per_version',
      label: '每版执行',
      value: verification.executions_per_version ?? null,
    },
    {
      key: 'judgments_per_version',
      label: '每版评分',
      value: verification.judgments_per_version ?? null,
    },
  ];
}

export function computeSlotAllocations(beamWidth = 1, operators = ['gepa', 'opro', 'ace']) {
  const bw = Math.max(1, Math.min(3, Number(beamWidth) || 1));
  const ops = Array.isArray(operators) && operators.length ? operators.slice(0, 3) : ['gepa'];
  const parents = bw === 1 ? ['当前最优版本'] : bw === 2 ? ['当前最优版本', '次优入围版本'] : ['第 1 名版本', '第 2 名版本', '第 3 名版本'];
  return [0, 1, 2].map((idx) => {
    const opId = ops[idx % ops.length];
    const meta = ORTHOGONAL_STRATEGIES.find((s) => s.id === opId) || { id: opId, bizName: opId, code: opId };
    return { slot: idx + 1, parentLabel: parents[idx % parents.length], operatorId: meta.id, bizName: meta.bizName, code: meta.code };
  });
}

export function extractProgressFromEvents(events = []) {
  const rounds = new Map();
  const verRound = new Map();
  let currentRound = 0, budgetExhausted = false, lastEventType = null;
  const ensureRound = (r) => {
    if (!rounds.has(r)) rounds.set(r, { round: r, slots: [], selected: [], retainedParents: [], elitism: false });
    return rounds.get(r);
  };
  const findOrAddSlot = (rec, vid, patch = {}) => {
    let slot = rec.slots.find((s) => s.versionRef === vid);
    if (!slot) {
      slot = { versionRef: vid, operator: null, parentRef: null, status: 'running', completedTurns: 0, gateStatus: null };
      rec.slots.push(slot);
    }
    Object.assign(slot, patch);
    return slot;
  };
  for (const ev of events) {
    if (!ev || typeof ev !== 'object') continue;
    const type = ev.event_type ?? ev.type ?? '';
    const data = ev.data ?? ev.payload ?? ev;
    lastEventType = type;
    if (type === 'round.started') {
      const r = Number(data.round ?? 0);
      currentRound = Math.max(currentRound, r);
      const rec = ensureRound(r);
      if (Array.isArray(data.slots)) {
        for (const sl of data.slots) {
          const sIdx = sl.slot_index ?? sl.slot ?? rec.slots.length;
          const vid = sl.version_id ?? sl.version_ref ?? (sl.operator ? `r${r}_s${sIdx}_${sl.operator}` : `r${r}_s${sIdx}`);
          verRound.set(vid, r);
          findOrAddSlot(rec, vid, { operator: sl.operator ?? null, parentRef: sl.parent_version_id ?? sl.parent_ref ?? null, status: 'scheduled' });
        }
      }
    } else if (type === 'candidate.proposed') {
      const vid = data.version_id ?? data.version_ref ?? null;
      const r = Number(data.round ?? (vid && verRound.has(vid) ? verRound.get(vid) : currentRound));
      if (vid) verRound.set(vid, r);
      findOrAddSlot(ensureRound(r), vid, { operator: data.operator ?? null, parentRef: data.parent_version_id ?? data.parent_ref ?? null, status: 'proposed' });
    } else if (type === 'turn.completed') {
      const vid = data.version_id ?? data.version_ref ?? null;
      const r = Number(data.round ?? (vid && verRound.has(vid) ? verRound.get(vid) : currentRound));
      const slot = findOrAddSlot(ensureRound(r), vid);
      slot.completedTurns = (slot.completedTurns ?? 0) + 1;
    } else if (type === 'gate.evaluated' || type === 'evaluation.completed') {
      const vid = data.version_id ?? data.version_ref ?? null;
      const r = Number(data.round ?? (vid && verRound.has(vid) ? verRound.get(vid) : currentRound));
      const gs = data.score_summary?.gate_status ?? data.gate_status ?? data.status ?? null;
      const total = data.score_summary?.total ?? data.total ?? null;
      const patch = { ...(gs ? { gateStatus: gs } : {}) };
      if (type === 'evaluation.completed') {
        patch.status = 'evaluated';
        if (total != null) patch.total = total;
      }
      if (vid && r > 0) findOrAddSlot(ensureRound(r), vid, patch);
    } else if (type === 'round.selected') {
      const r = Number(data.round ?? currentRound);
      const rec = ensureRound(r);
      rec.selected = Array.isArray(data.accepted_version_ids) ? data.accepted_version_ids : Array.isArray(data.selected_refs) ? data.selected_refs : (data.winner_ref ? [data.winner_ref] : []);
      rec.retainedParents = Array.isArray(data.retained_parents) ? data.retained_parents : [];
      rec.elitism = Boolean(data.elitism_carry || data.elitism_retained || rec.retainedParents.length > 0);
    }
    if (data.outcome === 'budget_exhausted') budgetExhausted = true;
  }
  return { currentRound, rounds: [...rounds.values()].sort((a, b) => a.round - b.round), budgetExhausted, lastEventType };
}

export function stopState(result) {
  if (result?.exit_confirmed === true) {
    return { state: 'terminated', confirmed: true };
  }
  return { state: 'unconfirmed', confirmed: false };
}
