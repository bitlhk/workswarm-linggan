const budgetNames = ['max_wall_seconds', 'per_call_timeout_seconds', 'target_max_turns', 'optimizer_max_turns', 'judge_max_turns'];

function readBeamParams(form, algorithmRef) {
  if (algorithmRef !== 'flashrsi_shared_beam_v1') {
    return { max_attempts: 1, candidate_limit: 1, edit_budget: 1 };
  }
  const rounds = Number(form.elements.namedItem('max_rounds')?.value || 2);
  const beamWidth = Number(form.elements.namedItem('beam_width')?.value || 1);
  if (!Number.isSafeInteger(rounds) || rounds < 1 || rounds > 3) throw new Error('优化轮数须为 1–3 的整数。');
  if (!Number.isSafeInteger(beamWidth) || beamWidth < 1 || beamWidth > 3) throw new Error('每轮保留优版数须为 1–3 的整数。');
  const checkedOps = [...form.querySelectorAll('input[name="beam_operators"]:checked')].map((el) => el.value);
  const operators = checkedOps.length ? checkedOps.slice(0, 3) : ['gepa', 'opro', 'ace'];
  return {
    max_rounds: rounds,
    candidates_per_round: 3,
    beam_width: beamWidth,
    elitism: true,
    operators,
  };
}

export function collectHistoricalDraft(form, submissionId, extra = {}) {
  const value = name => form.elements.namedItem(name)?.value?.trim() ?? '';
  const required = (name, label) => { const text = value(name); if (!text) throw new Error(`${label}尚未填写。`); return text; };
  if (!submissionId) throw new Error('请先检查并冻结所选材料。');
  const model_refs = Object.fromEntries(['target', 'optimizer', 'judge'].map(role => [role, required(`model_${role}`, `${role} 模型`)]));
  const budget = Object.fromEntries(budgetNames.map(name => {
    const number = Number(value(name));
    if (!Number.isSafeInteger(number) || number <= 0) throw new Error(`预算 ${name} 须为正整数。`);
    return [name, number];
  }));
  if (budget.per_call_timeout_seconds > budget.max_wall_seconds) throw new Error('单次超时不能大于总预算。');
  const algorithm_ref = required('algorithm_ref', '算法');
  return {
    material_submission_id: submissionId,
    baseline_strategy: 'fresh_pair',
    model_refs,
    algorithm_ref,
    algorithm_params: readBeamParams(form, algorithm_ref),
    verification: { executions_per_version: 1, judgments_per_version: 1 },
    budget,
    ...(extra.target_plugin_id ? { target_plugin_id: extra.target_plugin_id } : {}),
    ...(extra.rubric_ir ? { rubric_ir: extra.rubric_ir } : {}),
    ...(extra.rubric_raw_markdown ? { rubric_raw_markdown: extra.rubric_raw_markdown } : {}),
  };
}

export function collectDraft(form) {
  const value = name => form.elements.namedItem(name)?.value?.trim() ?? '';
  const required = (name, label) => { const text = value(name); if (!text) throw new Error(`${label}尚未填写。`); return text; };
  const taskName = required('task_name', '任务名称');
  const prompt = required('task_prompt', '任务说明');
  const source = required('source_ref', '已登记材料 source_ref');
  const raw = required('rubric_input', '本次任务评价标准');
  const format = value('rubric_format') || 'json';
  let rubric = raw;
  if (format === 'json') { try { rubric = JSON.parse(raw); } catch { throw new Error('量表 JSON 格式错误，请修正后校验。'); } }
  const paths = name => value(name).split(/\r?\n/).map(x => x.trim()).filter(Boolean);
  const editable = paths('editable_paths');
  if (editable.length !== 1) throw new Error('P0 允许修改范围须恰为一个相对文件路径。');
  const exported = paths('export_paths');
  const output = required('output_path', '报告相对路径');
  for (const path of [...editable, ...exported, output]) {
    if (/^(?:[\\/]|[a-zA-Z]:)/.test(path) || path.split(/[\\/]/).includes('..')) throw new Error('文件路径须为材料内的相对路径。');
  }
  const model_refs = Object.fromEntries(['target', 'optimizer', 'judge'].map(role => [role, required(`model_${role}`, `${role} 模型`)]));
  const budget = Object.fromEntries(budgetNames.map(name => {
    const number = Number(value(name));
    if (!Number.isSafeInteger(number) || number <= 0) throw new Error(`预算 ${name} 须为正整数。`);
    return [name, number];
  }));
  if (budget.per_call_timeout_seconds > budget.max_wall_seconds) throw new Error('单次超时不能大于总预算。');
  const sourceSession = value('source_session'), sourceTurn = value('source_turn');
  const algorithm_ref = required('algorithm_ref', '算法');
  return {
    task_input: { name: taskName, prompt, output: { relative_path: output, kind: value('output_kind') || 'text' },
      ...(sourceSession && sourceTurn ? { source_task: { session_id: sourceSession, request_id: sourceTurn } } : {}) },
    source_ref: source, rubric_input: rubric, rubric_format: format,
    execution_profile_ref: value('execution_profile_ref') || null,
    editable_paths: editable, export_paths: exported, edit_budget: 1,
    model_refs, algorithm_ref,
    algorithm_params: readBeamParams(form, algorithm_ref),
    verification: { executions_per_version: 1, judgments_per_version: 1 },
    budget, goal: value('goal'),
  };
}
