import test from 'node:test';
import assert from 'node:assert/strict';

import {
  capabilityNotes,
  parameterRows,
  resultRows,
  rubricRows,
  selectionLabel,
  viewModel,
} from '../src/flashLabPresentation.js';

const RUBRIC_A = {
  dimensions: [
    { id: 'a01', name: '事实准确', max_score: 15 },
    { id: 'a02', name: '关键信息', max_score: 20 },
  ],
};
const RUBRIC_B = {
  dimensions: [
    { id: 'b01', name: '需求覆盖', max_score: 20 },
    { id: 'b02', name: '技术正确', max_score: 20 },
  ],
};

test('two rubrics render their own dimension names and maxima', () => {
  assert.deepEqual(rubricRows(RUBRIC_A).map((row) => row.name), ['事实准确', '关键信息']);
  assert.deepEqual(rubricRows(RUBRIC_B).map((row) => row.maxScore), [20, 20]);
  assert.notDeepEqual(rubricRows(RUBRIC_A), rubricRows(RUBRIC_B));
});

test('unsupported capabilities are stated, not hidden', () => {
  const notes = capabilityNotes(
    { algorithms: { flashrsi_task_patch_v1: { available: true } } },
    { docker: false },
  );
  assert.ok(notes.some((note) => note.includes('SkillOpt')));
  assert.ok(notes.some((note) => note.includes('MCP')));
  assert.ok(notes.some((note) => note.includes('Docker')));
});

test('result rows mark the recorded selection only', () => {
  const rows = resultRows({
    selection: { status: 'recorded', selected_ref: 'v3' },
    versions: [
      { version_ref: 'v2', total: 99, valid: true, major_error: 'none' },
      { version_ref: 'v3', total: 80, valid: true, major_error: 'none' },
    ],
    comparison: { baseline_total: 70, candidate_total: 80, delta: 10 },
    checks: { evidence_complete: true },
  });
  assert.deepEqual(rows.map((row) => [row.ref, row.selected]), [
    ['v2', false], ['v3', true],
  ]);
});

test('view model keeps conflict labels and parameters', () => {
  const model = viewModel({
    selection: { status: 'conflict', selected_ref: 'v1', reason_codes: ['CHECK_FAILED'] },
    versions: [{ version_ref: 'v1', total: 70 }],
    comparison: {},
    checks: {},
    limitations: ['未确认退出'],
  });
  assert.equal(model.label, '选择记录冲突');
  assert.equal(model.summary.accepted, null);
  assert.deepEqual(model.limitations, ['未确认退出']);
  assert.equal(parameterRows({ algorithm_params: { max_attempts: 1 } })[0].value, 1);
  assert.equal(selectionLabel({ status: 'missing' }), '未记录选择');
});

test('conflicting or missing selection never labels a version as truly selected', () => {
  const versions = [{version_ref:'baseline',label:'baseline'}, {version_ref:'candidate',label:'candidate'}, {version_ref:null}];
  for (const selection of [{status:'conflict',selected_ref:'candidate'}, {status:'missing',selected_ref:null}]) {
    const rows = resultRows({versions, selection});
    assert.ok(rows.every(row => row.selected === false));
  }
  const baseline = resultRows({versions,selection:{status:'recorded',selected_ref:'baseline'}});
  assert.equal(baseline.find(row => row.ref === 'baseline').selected, true);
  assert.equal(baseline.find(row => row.ref === 'candidate').selected, false);
});
