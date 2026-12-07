import test from 'node:test';
import assert from 'node:assert/strict';

import {
  applyEvent,
  formatParameters,
  initialRunState,
  stopState,
  summarizeRun,
} from '../src/flashLabState.js';

test('events are applied in order and duplicates are ignored', () => {
  let state = initialRunState();
  state = applyEvent(state, { seq: 2, type: 'call.started' });
  assert.equal(state.events.length, 0);
  assert.deepEqual(state.gap, { expected: 1, received: 2 });
  state = applyEvent(state, { seq: 1, type: 'run.started' });
  assert.equal(state.lastSeq, 1);
  state = applyEvent(state, { seq: 1, type: 'run.started' });
  assert.equal(state.events.length, 1);
  state = applyEvent(state, { seq: 2, type: 'call.started' });
  assert.equal(state.events.length, 2);
  assert.equal(state.gap, null);
});

test('selection follows the recorded final, never the highest score', () => {
  const summary = summarizeRun({
    selection: { status: 'recorded', selected_ref: 'v3', accepted: true, reason_codes: [], local_loaded: null },
    versions: [
      { version_ref: 'v2', total: 99 },
      { version_ref: 'v3', total: 80 },
    ],
  });
  assert.equal(summary.selectedRef, 'v3');
  assert.equal(summary.selectedTotal, 80);
  assert.equal(summary.accepted, true);
  assert.equal(summary.localLoaded, null);
});

test('missing and conflicting selections stay visible', () => {
  assert.equal(summarizeRun({ selection: { status: 'missing' } }).selectedRef, null);
  const conflict = summarizeRun({
    selection: { status: 'conflict', selected_ref: 'v1', reason_codes: ['X'] },
    versions: [{ version_ref: 'v1', total: 10 }],
  });
  assert.equal(conflict.status, 'conflict');
  assert.equal(conflict.accepted, null);
  assert.deepEqual(conflict.reasonCodes, ['X']);
});

test('selection being recorded is distinct from candidate acceptance', () => {
  const retained = summarizeRun({selection:{status:'recorded', selected_ref:'baseline', accepted:false}, versions:[{version_ref:'baseline',total:70}]});
  assert.equal(retained.selectedRef, 'baseline');
  assert.equal(retained.accepted, false);
  const accepted = summarizeRun({selection:{status:'recorded', selected_ref:'candidate', accepted:true}});
  assert.equal(accepted.accepted, true);
  const unknown = summarizeRun({selection:{status:'recorded', selected_ref:'candidate'}});
  assert.equal(unknown.accepted, null);
});

test('parameters show the single-candidate budget exactly once', () => {
  const rows = formatParameters({
    algorithm_params: { max_attempts: 1, candidate_limit: 1 },
    verification: { executions_per_version: 1, judgments_per_version: 1 },
  });
  assert.deepEqual(rows.map((row) => row.value), [1, 1, 1, 1]);
  assert.equal(rows.length, 4);
});

test('stop without exit confirmation stays unconfirmed', () => {
  assert.deepEqual(stopState({ exit_confirmed: true }), { state: 'terminated', confirmed: true });
  assert.deepEqual(stopState({}), { state: 'unconfirmed', confirmed: false });
});

test('final-only baseline keeps score and rejection without claiming selection event', () => {
  const summary=summarizeRun({selection:{status:'final_only',selected_ref:'base',accepted:false,reason_codes:['PATCH_INVALID']},versions:[{label:'baseline',version_ref:'base',total:70}]});
  assert.equal(summary.accepted,false);
  assert.equal(summary.selectedTotal,70);
  assert.equal(summary.status,'final_only');
});
