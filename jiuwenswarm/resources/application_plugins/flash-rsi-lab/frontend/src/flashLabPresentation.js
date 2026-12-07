import { formatParameters, summarizeRun, ORTHOGONAL_STRATEGIES } from './flashLabState.js';

export function rubricRows(rubric) {
  return (rubric?.dimensions ?? []).map((dimension) => ({
    id: dimension.id,
    name: dimension.name,
    maxScore: dimension.max_score,
    minScore: dimension.min_score ?? 0,
    weight: dimension.weight ?? null,
    applicability: dimension.applicability ?? 'always',
  }));
}

export function parameterRows(config) {
  return formatParameters(config);
}

export function capabilityNotes(catalog, capabilities) {
  const algorithms = catalog?.algorithms ?? {};
  const notes = [];
  if (!algorithms.skillopt_full?.available) {
    notes.push('完整 SkillOpt 多轮算法未接入');
  }
  notes.push('MCP 授权继承未验证');
  if (capabilities?.docker === false) {
    notes.push('本方案不使用 Docker');
  }
  return notes;
}

const BUILTIN_GATE_LABELS = {
  major_error: '重大错误拦截',
  zero_score_item: '核心项零分拦截',
  blocked_or_unverifiable: '受阻或无法核验拦截',
  customer_facing_manual_review: '对客内容需人工复核',
  forbidden_terms: '违规禁用词拦截',
  factual_accuracy: '事实准确性底线',
  compliance: '合规底线检查',
  compliance_redline: '合规红线拦截',
  hallucination: '严禁编造事实',
  data_fabrication: '严禁编造数据',
  privacy_leak: '严禁泄露隐私信息',
};

const RAW_ASCII_CODE_RE = /^[a-z][a-z0-9_.-]*$/i;

export function formatGateLabel(gate) {
  if (!gate) return '底线规则';
  if (typeof gate === 'string') {
    const trimmed = gate.trim();
    if (!trimmed) return '底线规则';
    if (BUILTIN_GATE_LABELS[trimmed]) return BUILTIN_GATE_LABELS[trimmed];
    return trimmed;
  }
  const candidates = [
    gate.title,
    gate.label,
    gate.display_name,
    gate.name,
    gate.summary,
    gate.description,
    gate.rule,
  ];
  for (const raw of candidates) {
    const text = typeof raw === 'string' ? raw.trim() : '';
    if (!text) continue;
    if (!RAW_ASCII_CODE_RE.test(text)) {
      return text.length > 32 ? `${text.slice(0, 31)}…` : text;
    }
  }
  const code = String(gate.id || gate.gate_id || gate.name || '').trim();
  if (BUILTIN_GATE_LABELS[code]) return BUILTIN_GATE_LABELS[code];
  if (code && RAW_ASCII_CODE_RE.test(code)) return `底线规则（${code.replace(/[_-]+/g, ' ')}）`;
  return code || '底线规则';
}

export function formatRedlineSummary(rubricIr) {
  const gates = Array.isArray(rubricIr?.gates) ? rubricIr.gates.filter(Boolean) : [];
  if (gates.length > 0) {
    return `一票否决红线：${gates.map(formatGateLabel).join('、')}`;
  }
  const majorRules = Array.isArray(rubricIr?.major_error_rules)
    ? rubricIr.major_error_rules
      .map((r) => String(r ?? '').replace(/^[#*\-\s]+/, '').replace(/\*\*/g, '').replace(/\s+/g, ' ').trim())
      .filter(Boolean)
    : [];
  if (majorRules.length > 0) {
    const first = majorRules[0].length > 48 ? `${majorRules[0].slice(0, 47)}…` : majorRules[0];
    return `一票否决 / 重大错误规则（共 ${majorRules.length} 条）：${first}`;
  }
  return '';
}

const EVIDENCE_BASIS_LABELS = {
  report_self: '成果正文',
  trace: '执行轨迹',
  public_knowledge: '公开常识',
  task_input: '任务输入',
  rubric: '评价标准',
  deliverable: '交付产物',
  dialogue: '对话内容',
  unknown: '未记录',
};

export function formatEvidenceBasis(basis) {
  const key = String(basis ?? '').trim();
  if (!key || key === '—') return '—';
  return EVIDENCE_BASIS_LABELS[key] || key;
}

export function formatDecisionText(raw) {
  const text = String(raw ?? '').trim();
  if (!text) return '';
  return text
    .replace(/\bglobal winner\b/gi, '全局推荐版本')
    .replace(/\bcandidate accepted\b/gi, '已采纳更优候选')
    .replace(/\brejected\s*\(/gi, '未采纳（')
    .replace(/\btask_patch\b/gi, '单轮快速补丁')
    .replace(/\bPRUNED_BY_BEAM\b/g, '本轮未进入下一轮')
    .replace(/\bNO_IMPROVEMENT\b/g, '未超过原版')
    .replace(/\bBELOW_BASELINE\b/g, '未超过原版')
    .replace(/\bINVALID_SCORE\b/g, '评分无效')
    .replace(/\bPATCH_INVALID\b/g, '规则改动未命中目标内容')
    .replace(/\bMAJOR_ERROR\b/g, '触发重大红线')
    .replace(/\brunner_excluded_by_frozen_mask\b/gi, '固定评测集过滤（本轮未纳入）')
    .replace(/\bbaseline retained\b/gi, '保留原版')
    .replace(/\bround\s+(\d+)\s+accepted\s+into\s+beam\b/gi, '第 $1 轮入围下一轮')
    .replace(/\bretained\s+by\s+Elitism\s+in\s+round\s+(\d+)\s*\(from\s+round\s+(\d+)\)/gi, '第 $2 轮优版跨轮保留（第 $1 轮未超越）')
    .replace(/\bround\s+(\d+)\s+rejected\s*:\s*/gi, '第 $1 轮未采纳：')
    .replace(/\bmode=chat_response\b/gi, '多轮对话交付')
    .replace(/\bmode=file\b/gi, '文件产物交付')
    .replace(/\btotal=None\b/gi, '尚未出分')
    .replace(/\btotal=(\d+(?:\.\d+)?)\b/gi, '总分 $1')
    .replace(/\bturns=(\d+)\b/gi, '$1 轮对话')
    .replace(/\bfiles=(\d+)\b/gi, '$1 份文件')
    .replace(/\br(\d+)_s(\d+)_([a-z0-9]+)\b/gi, (_, r, s) => `第 ${r} 轮路线\u00A0${Number(s) + 1}`)
    .replace(/\bbaseline\b/gi, '原版');
}

export function formatCardRejectionReason(raw) {
  const text = String(raw ?? '').trim();
  if (!text) return '未完成有效评分';
  const isRuntimeBlob = /NATIVE_PROCESS_FAILED|RUNTIME_ERROR|mcp\s*server|server_config=|cleanup_errors|LLM stream timeout|APIConnectionError/i.test(text);
  if (isRuntimeBlob) {
    if (/mcp\s*server|server_config=|bma_knowledge/i.test(text)) {
      return '执行异常：知识服务连接中断（已隔离）';
    }
    if (/timeout|timed out/i.test(text)) {
      return '执行异常：模型响应超时（已隔离）';
    }
    if (/APIConnectionError|connect|cancelled/i.test(text)) {
      return '执行异常：运行链路中断（已隔离）';
    }
    return '执行异常：评估进程中断（已隔离）';
  }
  const withoutJson = text.replace(/\{[\s\S]*\}/g, '').replace(/\s+/g, ' ').trim();
  const formatted = formatDecisionText(withoutJson || text).trim();
  if (!formatted) return '执行异常：运行环境中断（已隔离）';
  return formatted.length > 48 ? `${formatted.slice(0, 45)}…` : formatted;
}

export function formatVersionBizTitle(ver) {
  if (!ver) return '未记录';
  if (ver.label === 'baseline' || ver.round === 0 || ver.operator === 'baseline') return '优化前原版';
  const rawLabel = String(ver.label ?? '').trim();
  if (rawLabel && !/^[a-z0-9_.-]+$/i.test(rawLabel)) return rawLabel;
  const op = ver.operatorLabel || operatorBizLabel(ver.operator);
  const slotMatch = /_s(\d+)_/i.exec(rawLabel || String(ver.versionId ?? ''));
  const slotSuffix = slotMatch ? ` · 路线\u00A0${Number(slotMatch[1]) + 1}` : '';
  return ver.round > 0 ? `第 ${ver.round} 轮 · ${op}${slotSuffix}` : op;
}

export function formatGateHeadline(activeVer) {
  if (!activeVer) return { tone: '', text: '尚未完成检查' };
  if (activeVer.gateStatus === 'failed' || activeVer.majorError === 'present') {
    return { tone: 'rose', text: '触发底线否决' };
  }
  if (activeVer.gateStatus === 'pending') {
    return { tone: 'amber', text: '存在待人工确认项' };
  }
  if (activeVer.gateStatus === 'passed') {
    return { tone: 'green', text: '底线检查通过' };
  }
  if (activeVer.gateStatus === 'not_defined' && activeVer.majorError !== 'present') {
    return { tone: 'green', text: '未触发重大红线' };
  }
  return { tone: '', text: '尚未完成检查' };
}

const FAILURE_CODE_GUIDE = {
  TURN_LIMIT_EXCEEDED: { label: '单次执行达到最大步数上限', recoveryHint: '可点击下方「复用原配置重新发起」，在高级设置调大单次最大步数后重试。' },
  BUDGET_EXHAUSTED: { label: '已达到实验时间或预算上限', recoveryHint: '可复用配置调大总时限，或直接查看已完成的候选版本。' },
  SHUTDOWN_FAILED: { label: '任务进程退出回收超时', recoveryHint: '请点击「复用原配置重新发起」重新运行。' },
  NATIVE_PROCESS_FAILED: { label: '助手隔离运行进程异常中止', recoveryHint: '可展开技术详情查看原因，或点击「复用原配置重新发起」重试。' },
  JUDGE_EVIDENCE_NOT_READ: { label: '评审阶段读取或调用模型受阻', recoveryHint: '通常是上游模型偶发波动导致，建议点击「复用原配置重新发起」重试。' },
  APIConnectionError: { label: '模型服务连接失败', recoveryHint: '请确认网络或模型额度正常后点击「复用原配置重新发起」重试。' },
  '181001': { label: '上游模型服务偶发调用失败（181001）', recoveryHint: '属上游模型瞬时波动，建议点击「复用原配置重新发起」重试。' },
  PLUGIN_SELECTION_REQUIRED: { label: '会话包含多个技能插件，需指定优化目标', recoveryHint: '请返回新建优化页在步骤 ① 下拉选择目标插件后重试。' },
  RUBRIC_INVALID: { label: '评价标准无效或无法读取；模型未启动', recoveryHint: '请检查上传的评价标准文档内容后重新发起。' },
  JUDGE_INPUT_PREPARATION_FAILED: { label: '评分材料准备失败，评分模型未启动', recoveryHint: '请检查所选对话产物是否完整后重新发起。' },
};

export function formatFailureSummary(failure) {
  if (!failure || typeof failure !== 'object') {
    return { label: '运行未完成，原因未确认', recoveryHint: '可点击「复用原配置重新发起」重试。' };
  }
  if (failure.label) {
    return {
      label: String(failure.label),
      recoveryHint: String(failure.recovery_hint || '可点击「复用原配置重新发起」重试。'),
    };
  }
  const code = String(failure.code || failure.reason || '').trim();
  const detailText = String(failure.detail || failure.message || '');
  for (const [k, info] of Object.entries(FAILURE_CODE_GUIDE)) {
    if (code === k || code.toUpperCase() === k.toUpperCase() || detailText.includes(k)) {
      return info;
    }
  }
  const reasonMap = {
    connection_error: FAILURE_CODE_GUIDE.APIConnectionError,
    timeout: { label: '模型调用超时', recoveryHint: '可点击「复用原配置重新发起」，在高级设置调大单次超时后重试。' },
    authentication_error: { label: '模型身份验证失败', recoveryHint: '请检查登录态或模型密钥配置后重新发起。' },
  };
  if (reasonMap[failure.reason]) return reasonMap[failure.reason];
  return {
    label: detailText ? `运行失败：${detailText.slice(0, 80)}` : '运行未完成，原因未确认',
    recoveryHint: '可展开底部技术详情核查，或点击「复用原配置重新发起」重试。',
  };
}

export function operatorBizLabel(operatorId) {
  if (!operatorId || operatorId === 'baseline') return '优化前原版';
  if (operatorId === 'task_patch') return '单轮快速补丁';
  const hit = ORTHOGONAL_STRATEGIES.find((s) => s.id === operatorId);
  return hit ? hit.bizName : String(operatorId);
}

export function outcomeBizLabel(outcome, status = null) {
  const map = {
    completed: '优化已完成',
    improvement: '已找到更优版本',
    improved: '已找到更优版本',
    no_improvement: '未超过原版 · 已保留原版',
    budget_exhausted: '已达预算上限 · 自动保留当前优版',
    inconclusive: '未完成有效对比',
    invalid: '评分无效 · 未完成对比',
    failed: '优化未完成',
    terminated: '已确认停止',
  };
  if (outcome && map[outcome]) return map[outcome];
  if (outcome) return String(outcome);
  if (status === 'completed') return '优化已完成';
  if (status === 'failed' || status === 'incomplete') return '优化未完成';
  if (status === 'terminated') return '已确认停止';
  return '进行中';
}

export function resultRows(detail) {
  const selection = detail?.selection ?? {};
  const versions = detail?.versions ?? [];
  const idToRef = new Map();
  for (const v of versions) {
    if (v?.version_id && v?.version_ref) idToRef.set(v.version_id, v.version_ref);
    if (v?.version_ref) idToRef.set(v.version_ref, v.version_ref);
  }
  return versions.map((version, idx) => {
    const ref = version.version_ref;
    const versionId = version.version_id ?? ref;
    const isBaseline = version.label === 'baseline' || version.round === 0 || (idx === 0 && !version.parent_version_id && !version.parent_ref);
    const selected = selection.status === 'recorded'
      && typeof selection.selected_ref === 'string'
      && selection.selected_ref.length > 0
      && (ref === selection.selected_ref || versionId === selection.selected_ref);
    const retained = selection.status === 'final_only' && version.label === 'baseline'
      && ref === selection.selected_ref;
    const gateStatus = version.gate_status ?? version.evaluation?.gate_status ?? (version.major_error === 'present' ? 'failed' : 'passed');
    const vetoed = gateStatus === 'failed' || version.major_error === 'present' || version.valid === false;
    const rawParent = version.parent_version_id ?? version.parent_ref ?? null;
    const rawSecParent = version.secondary_parent_version_id ?? version.secondary_parent_ref ?? null;
    const parentRef = rawParent ? (idToRef.get(rawParent) ?? rawParent) : (isBaseline ? null : (versions[0]?.version_ref ?? null));
    const secondaryParentRef = rawSecParent ? (idToRef.get(rawSecParent) ?? rawSecParent) : null;
    const rawPatchFiles = version.patch?.files ?? version.patch_files ?? version.diff_files ?? [];
    const patchFiles = rawPatchFiles.map((f) => ({ path: f.path ?? '', diff: f.unified_diff ?? f.diff ?? '', before: f.before_sha256 ?? null, after: f.after_sha256 ?? null }));
    const deliverables = Array.isArray(version.deliverables) ? version.deliverables : [];
    const turnOutputs = deliverables.flatMap((d) => (Array.isArray(d?.turn_outputs) ? d.turn_outputs : []));
    const reportArtifactId = deliverables.find((d) => d?.artifact_id)?.artifact_id ?? null;
    return {
      ref,
      versionId,
      label: version.label ?? versionId ?? ref,
      round: typeof version.round === 'number' ? version.round : (isBaseline ? 0 : 1),
      operator: version.operator ?? (isBaseline ? 'baseline' : 'gepa'),
      operatorLabel: operatorBizLabel(version.operator ?? (isBaseline ? 'baseline' : 'gepa')),
      parentRef,
      secondaryParentRef,
      elitismRetained: Boolean(version.elitism_retained || (Array.isArray(version.retained_in_rounds) && version.retained_in_rounds.length > 0)),
      roundStatus: version.round_status ?? (selected ? 'selected' : isBaseline ? 'baseline' : vetoed ? 'vetoed' : 'pruned'),
      rejectionReason: version.rejection_reason ?? null,
      gateStatus,
      vetoed,
      total: version.total,
      valid: version.valid,
      majorError: version.major_error,
      decisionChain: version.decision_chain ?? null,
      dimensions: version.dimensions ?? version.dimension_scores ?? [],
      gates: version.gates ?? version.evaluation?.gates ?? [],
      patchFiles,
      turnOutputs: turnOutputs.length ? turnOutputs : (version.turn_outputs ?? []),
      reportArtifactId,
      selected,
      retained,
    };
  });
}

export function selectionLabel(selection) {
  const status = selection?.status ?? 'missing';
  if (status === 'recorded') return '已记录选择';
  if (status === 'conflict') return '选择记录冲突';
  if (status === 'final_only') return '保留基线 · 未产生选择事件';
  if (selection?.selected_ref) return '最终记录含版本，选择事件未确认';
  return '未记录选择';
}

export function allocateProportional100(rawValues) {
  const nums = (Array.isArray(rawValues) ? rawValues : []).map((v) => {
    const n = Number(v);
    return Number.isFinite(n) && n > 0 ? n : 0;
  });
  if (!nums.length) return [];
  const total = nums.reduce((a, b) => a + b, 0);
  if (total <= 0) return allocateProportional100(nums.map(() => 1));
  const exact = nums.map((v) => (v * 100) / total);
  if (exact.every((v) => Math.abs(v - Math.round(v)) < 1e-6)) {
    return exact.map((v) => Math.round(v));
  }
  const tenths = exact.map((v) => Math.floor(v * 10));
  const rem = 1000 - tenths.reduce((a, b) => a + b, 0);
  const order = exact
    .map((v, idx) => ({ idx, frac: v * 10 - tenths[idx] }))
    .sort((a, b) => b.frac - a.frac);
  for (let i = 0; i < Math.max(0, rem) && i < order.length; i += 1) {
    tenths[order[i].idx] += 1;
  }
  return tenths.map((t) => Number((t / 10).toFixed(1)));
}

export function normalizeRubricIrToCategory100(ir) {
  if (!ir || typeof ir !== 'object') return ir;
  const dims = Array.isArray(ir.dimensions) ? ir.dimensions : [];
  if (!dims.length) return ir;
  const agg = ir.aggregation && typeof ir.aggregation === 'object' ? ir.aggregation : {};
  const isWeighted = agg.kind === 'weighted_avg';
  const rawWeights = dims.map((d) => {
    const w = Number(d?.weight);
    if (Number.isFinite(w) && w > 0) return w;
    const m = Number(d?.max_score);
    return Number.isFinite(m) && m > 0 ? m : 1;
  });
  const rawMaxSum = dims.reduce((a, d) => {
    const m = Number(d?.max_score);
    return Number.isFinite(m) && m > 0 ? a + m : a;
  }, 0);
  const needAlloc = isWeighted || Math.abs(rawMaxSum - 100) > 0.05;
  const allocs = needAlloc
    ? allocateProportional100(isWeighted ? rawWeights : dims.map((d) => {
      const m = Number(d?.max_score);
      return Number.isFinite(m) && m > 0 ? m : 1;
    }))
    : dims.map((d) => Number(d.max_score));
  const origMax = agg.original_scale_max ?? agg.scale_max ?? (isWeighted ? 100 : (rawMaxSum > 0 ? rawMaxSum : 100));
  const nextDims = dims.map((d, idx) => {
    const maxScore = allocs[idx] ?? Number(d.max_score) ?? 0;
    const oldRules = Array.isArray(d.scoring_rules)
      ? d.scoring_rules.filter((r) => !String(r).includes('【百分制'))
      : [];
    return {
      ...d,
      min_score: 0,
      max_score: maxScore,
      weight: Number((maxScore / 100).toFixed(4)),
      scoring_rules: [
        ...oldRules,
        `【百分制分类配分】总分 100 分，本项满分 ${maxScore} 分（占比 ${maxScore}%），请在 0–${maxScore} 分区间内打分。`,
      ],
    };
  });
  return {
    ...ir,
    aggregation: {
      ...agg,
      kind: 'sum',
      max_total: 100,
      scale_min: 0,
      scale_max: 100,
      ...(isWeighted ? { original_aggregation_kind: 'weighted_avg' } : {}),
      ...(origMax != null && Math.abs(Number(origMax) - 100) > 1e-6 ? { original_scale_max: origMax } : {}),
    },
    dimensions: nextDims,
  };
}

export function normalizeDetailTo100Scale(detail) {
  if (!detail || typeof detail !== 'object') return detail;
  const agg = detail?.rubric_ir?.aggregation;
  if (!agg || typeof agg !== 'object') return detail;
  const isWeighted = agg.kind === 'weighted_avg';
  const rawMax = (typeof agg.scale_max === 'number' && Number.isFinite(agg.scale_max))
    ? agg.scale_max
    : (agg.kind === 'sum' && typeof agg.max_total === 'number' && Number.isFinite(agg.max_total) ? agg.max_total : null);
  const factor = (rawMax != null && rawMax > 0 && Math.abs(rawMax - 100) > 1e-6) ? (100 / rawMax) : 1;
  if (factor === 1 && !isWeighted) return detail;
  const scaleNum = (v, mult = factor) => {
    if (typeof v !== 'number' || !Number.isFinite(v)) return v;
    const rounded = Number((v * mult).toFixed(1));
    return Object.is(rounded, -0) ? 0 : rounded;
  };

  const rubricWeightsById = new Map();
  const rubricWeightsByName = new Map();
  if (Array.isArray(detail.rubric_ir?.dimensions)) {
    for (const rdim of detail.rubric_ir.dimensions) {
      if (rdim && typeof rdim.weight === 'number' && Number.isFinite(rdim.weight) && rdim.weight > 0) {
        if (rdim.id) rubricWeightsById.set(String(rdim.id), rdim.weight);
        if (rdim.name) rubricWeightsByName.set(String(rdim.name), rdim.weight);
      }
    }
  }
  const activeAllocById = new Map();
  const activeAllocByName = new Map();

  const convertWeightedDims = (dims) => {
    if (!Array.isArray(dims) || !dims.length) return dims;
    const activeSet = new Set();
    const activeList = [];
    for (let i = 0; i < dims.length; i += 1) {
      const d = dims[i];
      if (!d || typeof d !== 'object') continue;
      if (d.state !== 'not_applicable' && !(typeof d.effective_weight === 'number' && d.effective_weight === 0)) {
        activeSet.add(i);
        activeList.push(d);
      }
    }
    const targetList = activeList.length ? activeList : dims.filter((d) => d && typeof d === 'object');
    if (!activeList.length) dims.forEach((d, i) => { if (d && typeof d === 'object') activeSet.add(i); });
    const weights = targetList.map((d) => {
      if (typeof d.effective_weight === 'number' && d.effective_weight > 0) return d.effective_weight;
      if (typeof d.weight === 'number' && d.weight > 0) return d.weight;
      if (d.id && rubricWeightsById.has(String(d.id))) return rubricWeightsById.get(String(d.id));
      if (d.name && rubricWeightsByName.has(String(d.name))) return rubricWeightsByName.get(String(d.name));
      return 1;
    });
    const allocs = allocateProportional100(weights);
    const allocByIdx = new Map();
    let ptr = 0;
    for (let i = 0; i < dims.length; i += 1) {
      if (activeSet.has(i)) {
        const d = dims[i];
        const alloc = allocs[ptr];
        allocByIdx.set(i, alloc);
        if (d.id && !activeAllocById.has(String(d.id))) activeAllocById.set(String(d.id), alloc);
        if (d.name && !activeAllocByName.has(String(d.name))) activeAllocByName.set(String(d.name), alloc);
        ptr += 1;
      }
    }
    return dims.map((d, i) => {
      if (!d || typeof d !== 'object') return d;
      if (!activeSet.has(i)) return { ...d, min_score: 0, max_score: 0 };
      const alloc = allocByIdx.get(i) ?? 0;
      const origDimMax = (typeof d.max_score === 'number' && d.max_score > 0) ? d.max_score : (rawMax || 100);
      return {
        ...d,
        min_score: 0,
        max_score: alloc,
        ...(typeof d.score === 'number' ? { score: scaleNum((d.score / origDimMax) * alloc, 1) } : {}),
      };
    });
  };

  const scaleDims = (dims) => {
    if (!Array.isArray(dims)) return dims;
    if (isWeighted) return convertWeightedDims(dims);
    return dims.map((d) => {
      if (!d || typeof d !== 'object') return d;
      return {
        ...d,
        ...(typeof d.score === 'number' ? { score: scaleNum(d.score) } : {}),
        ...(typeof d.max_score === 'number' ? { max_score: scaleNum(d.max_score) } : {}),
        ...('min_score' in d && typeof d.min_score === 'number' ? { min_score: 0 } : {}),
      };
    });
  };
  const next = { ...detail };
  if (Array.isArray(detail.versions)) {
    next.versions = detail.versions.map((ver) => {
      if (!ver || typeof ver !== 'object') return ver;
      return {
        ...ver,
        ...(typeof ver.total === 'number' && factor !== 1 ? { total: scaleNum(ver.total) } : {}),
        ...(Array.isArray(ver.dimensions) ? { dimensions: scaleDims(ver.dimensions) } : {}),
        ...(Array.isArray(ver.dimension_scores) ? { dimension_scores: scaleDims(ver.dimension_scores) } : {}),
      };
    });
  }
  if (detail.comparison && typeof detail.comparison === 'object' && factor !== 1) {
    const comp = { ...detail.comparison };
    if (typeof comp.baseline_total === 'number') comp.baseline_total = scaleNum(comp.baseline_total);
    if (typeof comp.candidate_total === 'number') comp.candidate_total = scaleNum(comp.candidate_total);
    if (typeof comp.baseline_total === 'number' && typeof comp.candidate_total === 'number') {
      const d = Number((comp.candidate_total - comp.baseline_total).toFixed(1));
      comp.delta = Object.is(d, -0) ? 0 : d;
    } else if (typeof comp.delta === 'number') {
      comp.delta = scaleNum(comp.delta);
    }
    next.comparison = comp;
  }
  if (detail.rubric_ir && typeof detail.rubric_ir === 'object') {
    const nextAgg = {
      ...agg,
      kind: 'sum',
      max_total: 100,
      scale_min: 0,
      scale_max: 100,
      ...(isWeighted ? { original_aggregation_kind: 'weighted_avg' } : {}),
      ...(rawMax != null && Math.abs(rawMax - 100) > 1e-6 ? { original_scale_max: rawMax } : {}),
    };
    let nextRDims = detail.rubric_ir.dimensions;
    if (Array.isArray(nextRDims)) {
      if (isWeighted) {
        if (activeAllocById.size || activeAllocByName.size) {
          nextRDims = nextRDims.map((rd) => {
            if (!rd || typeof rd !== 'object') return rd;
            const alloc = (rd.id && activeAllocById.get(String(rd.id))) ?? (rd.name && activeAllocByName.get(String(rd.name))) ?? 0;
            return { ...rd, min_score: 0, max_score: alloc };
          });
        } else {
          const fallbackAllocs = allocateProportional100(nextRDims.map((rd) => (typeof rd?.weight === 'number' && rd.weight > 0 ? rd.weight : 1)));
          nextRDims = nextRDims.map((rd, idx) => ({ ...rd, min_score: 0, max_score: fallbackAllocs[idx] ?? 0 }));
        }
      } else if (factor !== 1) {
        nextRDims = scaleDims(nextRDims);
      }
    }
    next.rubric_ir = {
      ...detail.rubric_ir,
      aggregation: nextAgg,
      ...(Array.isArray(nextRDims) ? { dimensions: nextRDims } : {}),
    };
  }
  return next;
}

export function viewModel(detail) {
  const normalized = normalizeDetailTo100Scale(detail);
  return {
    summary: summarizeRun(normalized),
    label: selectionLabel(normalized?.selection),
    outcomeLabel: outcomeBizLabel(normalized?.outcome, normalized?.status),
    versions: resultRows(normalized),
    comparison: normalized?.comparison ?? {},
    checks: normalized?.checks ?? {},
    limitations: normalized?.limitations ?? [],
  };
}
