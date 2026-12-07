import test from 'node:test';
import assert from 'node:assert/strict';
import { JSDOM } from 'jsdom';
import * as page from '../src/index.js';

const bootstrap = { success: true, catalog: { models: { local: { label: '本机模型' } }, execution_profiles: [], algorithms: { flashrsi_task_patch_v1: { available: true } }, checks: ['evidence_complete'] }, defaults: {}, capabilities: { terminate: true, docker: false }, readiness: { ready: true, missing: [] } };
function dom(hash = '#/') { return new JSDOM('<!doctype html><div id="flash-rsi-lab"></div>', { url: `http://localhost:8080/plugins/flash-rsi-lab/index.html${hash}` }); }
function apiFixture(overrides = {}) {
  const calls = [];
  const methods = {
    meta: () => ({ success: true, plugin: 'flash-rsi-lab' }), bootstrap: () => bootstrap,
    runs: () => ({ success: true, runs: [{ run_id: 'r1', status: 'completed' }], has_more: false }),
    run: () => ({ success: true, run_id: 'r1', config: {}, calls: [], versions: [], checks: {}, selection: { status: 'missing' }, missing: ['final'] }),
    events: () => ({ success: true, events: [], has_more: false }),
    ...overrides,
  };
  const api = Object.fromEntries(Object.entries(methods).map(([name, fn]) => [name, async (...args) => { calls.push([name, ...args]); return fn(...args); }]));
  return { api, calls };
}
function appFor(d, fixture) {
  assert.equal(typeof page.createLabApp, 'function', 'real DOM application must exist');
  return page.createLabApp({ window: d.window, root: d.window.document.querySelector('#flash-rsi-lab'), api: fixture.api, pollDelay: 100000 });
}
function fill(document, name, value) { const input = document.querySelector(`[name="${name}"]`); assert.ok(input, `${name} input exists`); input.value = value; input.dispatchEvent(new document.defaultView.Event('input', { bubbles: true })); }
const settle = () => new Promise(resolve => setTimeout(resolve, 5));
async function waitUntil(predicate, description, timeoutMs = 2000) {
  const deadline = Date.now() + timeoutMs;
  while (!predicate()) {
    if (Date.now() >= deadline) throw new Error(`Timed out waiting for ${description} (${timeoutMs} ms)`);
    await new Promise(resolve => setTimeout(resolve, 10));
  }
}

test('material check displays five environment categories and concrete missing state', async () => {
  const categories={runtime_model:{status:'partial',detail:'系统提示：未采集'},runtime_plugins:{status:'partial',detail:'专家：未采集'},runtime_tools:{status:'partial',detail:'权限：未采集'},runtime_connectors:{status:'missing',detail:'连接器及授权：未采集'},runtime_subagents:{status:'missing',detail:'子代理：未采集'}};
  const d=dom();const f=apiFixture({taskSources:()=>({success:true,sessions:[{session_id:'s',title:'任务'}]}),taskTurns:()=>({success:true,turns:[{request_id:'r',prompt:'任务'}]}),checkMaterials:()=>({success:true,inspection:{digest:'d',categories,limitations:[]}})});
  const app=appFor(d,f);await app.start();await app.navigate('#/new');await settle();const doc=d.window.document;
  fill(doc,'source_session','s');doc.querySelector('[name="source_session"]').dispatchEvent(new d.window.Event('change',{bubbles:true}));await settle();
  const box=doc.querySelector('[data-material-turn]');box.checked=true;box.dispatchEvent(new d.window.Event('change',{bubbles:true}));
  doc.querySelector('[data-action="check-materials"]').click();await settle();
  for (const expected of ['执行模型与模式','插件、技能与专家','可用工具与权限','连接器与授权','子代理','系统提示：未采集','权限：未采集']) assert.ok(doc.body.textContent.includes(expected),expected);
  app.destroy();d.window.close();
});

test('missing connector metadata is unknown, not an empty connector set', async () => {
  const d=dom();
  const f=apiFixture({
    taskSources:()=>({success:true,sessions:[{session_id:'s',title:'任务'}]}),
    taskTurns:()=>({success:true,turns:[{request_id:'r',prompt:'任务'}]}),
    checkMaterials:()=>({success:true,inspection:{digest:'d',categories:{},limitations:[],
      equipment:{metadata_available:false,connectors_known:false,plugins:[],connectors:[]}}}),
  });
  const app=appFor(d,f); await app.start(); await app.navigate('#/new'); await settle();
  const doc=d.window.document; fill(doc,'source_session','s');
  doc.querySelector('[name="source_session"]').dispatchEvent(new d.window.Event('change',{bubbles:true}));
  await settle(); const box=doc.querySelector('[data-material-turn]'); box.checked=true;
  box.dispatchEvent(new d.window.Event('change',{bubbles:true}));
  doc.querySelector('[data-action="check-materials"]').click(); await settle();
  assert.match(doc.body.textContent,/会话记录的连接器：未知/);
  assert.doesNotMatch(doc.body.textContent,/会话记录的连接器：无/);
  app.destroy(); d.window.close();
});

test('mount renders overview, new form, records and real missing capability states without execution', async () => {
  const d = dom(); const f = apiFixture(); const app = appFor(d, f);
  await app.start();
  assert.ok(d.window.document.querySelector('.workbench-nav'));
  assert.match(d.window.document.body.textContent, /概览/);
  assert.match(d.window.document.body.textContent, /完整 SkillOpt/);
  await app.navigate('#/new');
  for (const name of ['task_name', 'task_prompt', 'source_ref', 'rubric_input', 'model_target', 'model_optimizer', 'model_judge', 'max_wall_seconds']) assert.ok(d.window.document.querySelector(`[name="${name}"]`));
  assert.match(d.window.document.body.textContent, /要优化哪次任务/);
  assert.match(d.window.document.body.textContent, /按什么标准评好坏/);
  assert.match(d.window.document.body.textContent, /选择所用模型/);
  assert.doesNotMatch(d.window.document.body.textContent, /本机进程 · Apple Silicon/);
  await app.navigate('#/runs');
  assert.match(d.window.document.body.textContent, /r1/);
  assert.ok(f.calls.every(([name]) => !['create', 'start', 'preview'].includes(name)));
  app.destroy(); d.window.close();
});

test('form preserves task/output/materials, three references and budgets, rejecting malformed input before RPC', async () => {
  const d = dom(); const app = appFor(d, apiFixture()); await app.start(); await app.navigate('#/new');
  assert.equal(typeof page.collectDraft, 'function');
  const form = d.window.document.querySelector('form');
  assert.throws(() => page.collectDraft(form), /任务/);
  fill(d.window.document, 'task_name', '报告'); fill(d.window.document, 'task_prompt', '分析材料'); fill(d.window.document, 'source_ref', 'mine'); fill(d.window.document, 'editable_paths', 'SKILL.md'); fill(d.window.document, 'export_paths', 'SKILL.md');
  fill(d.window.document, 'rubric_input', '{broken');
  assert.throws(() => page.collectDraft(form), /JSON/);
  fill(d.window.document, 'rubric_input', JSON.stringify({ dimensions: [] }));
  for (const role of ['target', 'optimizer', 'judge']) fill(d.window.document, `model_${role}`, 'local');
  const draft = page.collectDraft(form);
  assert.equal(draft.task_input.prompt, '分析材料'); assert.equal(draft.source_ref, 'mine');
  assert.equal(draft.task_input.output.relative_path, 'report.md');
  assert.deepEqual(draft.model_refs, { target: 'local', optimizer: 'local', judge: 'local' });
  assert.deepEqual(draft.editable_paths, ['SKILL.md']); assert.equal(draft.algorithm_params.candidate_limit, 1);
  fill(d.window.document, 'per_call_timeout_seconds', '99999');
  assert.throws(() => page.collectDraft(form), /预算/);
  app.destroy(); d.window.close();
});

test('preview then create never starts a model and edits invalidate preview', async () => {
  const d = dom(); const f = apiFixture({ preview: () => ({ success: true, preview: { valid: true, draft_id: 'd', revision: 'rev', effective_config: { model_refs: { target: 'local' } } } }), create: () => ({ success: true, created: { run_id: 'r2', plan_digest: 'sha', status: 'created' } }), start: () => ({ success: true, state: 'running' }) });
  const app = appFor(d, f); await app.start(); await app.navigate('#/new');
  for (const [k, v] of Object.entries({task_name:'报告',task_prompt:'分析',source_ref:'mine',editable_paths:'SKILL.md',export_paths:'SKILL.md',rubric_input:'{}',model_target:'local',model_optimizer:'local',model_judge:'local'})) fill(d.window.document,k,v);
  d.window.document.querySelector('[data-action="preview"]').click(); await settle();
  assert.match(d.window.document.body.textContent, /校验通过/);
  assert.equal(d.window.document.querySelector('[data-action="create"]').disabled, false);
  fill(d.window.document, 'task_name', '改名'); assert.equal(d.window.document.querySelector('[data-action="create"]').disabled, true);
  d.window.document.querySelector('[data-action="preview"]').click(); await settle();
  d.window.document.querySelector('[data-action="create"]').click(); await settle();
  assert.equal(f.calls.filter(([name]) => name === 'create').length, 1);
  assert.equal(f.calls.filter(([name]) => name === 'start').length, 0);
  assert.ok(d.window.document.querySelector('[data-action="start"]'));
  d.window.document.querySelector('[data-action="start"]').click(); await settle();
  assert.deepEqual(f.calls.find(([name]) => name === 'start'), ['start', 'r2', 'sha']);
  app.destroy(); d.window.close();
});

test('detail renders recorded lower-score selection, unknown usage, dimensions and lazy call/artifact safely', async () => {
  const d = dom('#/run/r1'); const evil = '<img src=x onerror=alert(1)>';
  const f = apiFixture({ run: () => ({ success: true, run_id: 'r1', calls: [{ call_id: 'c1', role: 'target', status: 'completed' }], versions: [{ version_ref: 'v-high', label: evil, total: 99, dimensions: [] }, { version_ref: 'v-chosen', label: 'candidate', total: 80, dimensions: [{ name: '质量', score: 8, max_score: 10 }] }], comparison: { delta: 10 }, selection: { status: 'recorded', selected_ref: 'v-chosen', local_loaded: null }, checks: { evidence_complete: null }, missing: [] }), events: () => ({ success: true, events: [{ seq: 1, type: 'run.completed', artifact_refs: ['report'] }], has_more: false }), callRecord: () => ({ success: true, record: { output: evil } }), artifact: () => ({ success: true, artifact_id: 'report', media_type: 'text/html', encoding: 'text', content: '<h1>Report</h1><script>alert(1)</script>', next_offset: 40, total_bytes: 40 }) });
  const app = appFor(d, f); await app.start();
  const doc = d.window.document;
  assert.equal(doc.querySelector('[data-selected="true"]').getAttribute('data-version'), 'v-chosen');
  assert.match(doc.body.textContent, /质量/); assert.match(doc.body.textContent, /未知/); assert.equal(doc.querySelector('img'), null);
  assert.equal(f.calls.filter(([name]) => name === 'callRecord').length, 0);
  doc.querySelector('[data-call="c1"]').click(); await settle(); assert.match(doc.body.textContent, /onerror/); assert.equal(doc.querySelector('img'), null);
  doc.querySelector('[data-artifact="report"]').click(); await settle();
  const iframe = doc.querySelector('iframe'); assert.ok(iframe); assert.equal(iframe.getAttribute('sandbox'), ''); assert.match(iframe.srcdoc, /Report/); assert.equal(doc.querySelector('h1')?.textContent, undefined);
  assert.equal(doc.querySelector('[data-action="export"]').disabled, true, 'unknown gate cannot export');
  app.destroy(); d.window.close();
});

test('detail explains failure role and reason in user language', async () => {
  const d=dom('#/run/r1');const f=apiFixture({run:()=>({success:true,run_id:'r1',status:'failed',outcome:'inconclusive',failure:{role:'judge',stage:'baseline',reason:'connection_error',exit_confirmed:true},calls:[],versions:[],checks:{},selection:{status:'missing'},missing:[]}),events:()=>({success:true,events:[{seq:1,type:'run.failed'}],has_more:false})});
  const app=appFor(d,f);await app.start();await settle();const body=d.window.document.body.textContent;
  assert.match(body,/评分模型/);assert.match(body,/连接失败/);assert.match(body,/基线/);assert.match(body,/未完成/);
  app.destroy();d.window.close();
});

test('export remains disabled when candidate acceptance is false or unknown', async () => {
  for (const accepted of [false, undefined]) {
    const d=dom('#/run/r1');
    const checks=Object.fromEntries(['executions_complete','conditions_comparable','scope_valid','source_unchanged','output_valid','evidence_complete'].map(x=>[x,true]));
    const f=apiFixture({run:()=>({success:true,run_id:'r1',status:'completed',versions:[{version_ref:'c',label:'candidate',total:90,valid:true,major_error:'none'}],checks,selection:{status:'recorded',selected_ref:'c',accepted},missing:[]})});
    const app=appFor(d,f);await app.start();await settle();
    assert.equal(d.window.document.querySelector('[data-action="export"]').disabled,true);
    app.destroy();d.window.close();
  }
});

test('invalid evaluation is presented as unfinished comparison rather than successful completion', async () => {
  const d=dom('#/run/r1');const f=apiFixture({run:()=>({success:true,run_id:'r1',status:'completed',outcome:'invalid',limitations:['评价标准存在子项待核或不适用，不能输出正式总分；未启动候选。'],calls:[],versions:[{version_ref:'v0',label:'baseline',evaluation:{gate_status:'pending'}}],checks:{},selection:{status:'missing'},missing:[]}),events:()=>({success:true,events:[{seq:1,type:'run.completed'}],has_more:false})});
  const app=appFor(d,f);await app.start();await settle();const body=d.window.document.body.textContent;
  assert.match(body,/未完成有效对比/);assert.match(body,/待核/);
  assert.match(body,/业务门禁：待核/);
  app.destroy();d.window.close();
});

test('event poller retries from persisted prefix, handles pagination and stops after terminal or destroy', async () => {
  assert.equal(typeof page.createEventPoller, 'function');
  const timers = new Map(); let n = 0; let fail = true; const after = []; const updates = [];
  const poller = page.createEventPoller({ runId: 'r', api: { events: async (_r, seq) => { after.push(seq); if (fail) { fail = false; throw Error('offline'); } return seq === 0 ? { events: [{seq:1,type:'call.started'}], has_more:true } : { events:[{seq:2,type:'run.completed'}],has_more:false }; }, run: async () => ({ missing:['final'] }) }, onUpdate: value => updates.push(value), onError: () => {}, setTimer: fn => { timers.set(++n, fn); return n; }, clearTimer: id => timers.delete(id) });
  await poller.start(); assert.equal(timers.size,1);
  const retry = [...timers.values()][0]; timers.clear(); await retry();
  assert.deepEqual(after,[0,0,1]); assert.equal(poller.state().lastSeq,2); assert.equal(timers.size,0);
  poller.stop(); await poller.start(); assert.deepEqual(after,[0,0,1]);
  assert.ok(updates.length);
});

test('leaving detail cancels scheduled polling and stale async detail cannot overwrite new page', async () => {
  const d = dom(); let resolveDetail;
  const f = apiFixture({ run: () => new Promise(resolve => { resolveDetail = resolve; }) });
  const app = appFor(d,f); await app.start(); const pending = app.navigate('#/run/r1');
  await settle(); await app.navigate('#/new'); resolveDetail({ success:true,run_id:'r1',missing:['final'] }); await pending;
  assert.ok(d.window.document.querySelector('form')); assert.equal(d.window.document.querySelector('[data-detail]'),null);
  app.destroy(); d.window.close();
});

class Socket {
  static instances=[];
  constructor(url) { this.url=url; this.readyState=0; this.listeners={}; Socket.instances.push(this); }
  addEventListener(name,fn) { (this.listeners[name]??=[]).push(fn); }
  emit(name, data={}) { if(name==='open')this.readyState=1; if(name==='close')this.readyState=3; for(const fn of this.listeners[name]??[])fn(data); }
  send(data) { const frame=JSON.parse(data); this.sent??=[]; this.sent.push(frame); const payload=frame.method.endsWith('.meta')?{success:true,plugin:'flash-rsi-lab'}:frame.params.path==='/api/bootstrap'?bootstrap:{success:true,runs:[],has_more:false}; queueMicrotask(()=>this.emit('message',{data:JSON.stringify({type:'res',id:frame.id,ok:true,payload})})); }
  close() { this.emit('close'); }
}

test('actual page bootstrap uses same-origin /ws request frames without host globals', async () => {
  assert.equal(typeof page.boot, 'function');
  const d=dom(); d.window.WebSocket=Socket; Socket.instances=[];
  const app=page.boot(d.window); await settle(); const socket=Socket.instances[0]; assert.equal(socket.url,'ws://localhost:8080/ws'); socket.emit('open'); await app.ready;
  assert.ok(socket.sent.some(frame=>frame.method==='plugin.flash_rsi_lab.meta'));
  assert.ok(socket.sent.some(frame=>frame.method==='plugin.flash_rsi_lab.http'&&frame.params.path==='/api/bootstrap'));
  assert.match(d.window.document.body.textContent,/暂无/);
  app.destroy(); d.window.close();
});

test('bridge rejects close-before-open and reconnects next read; business failure remains failure', async () => {
  assert.equal(typeof page.createWsBridge,'function'); Socket.instances=[]; const d=dom();
  const bridge=page.createWsBridge({window:d.window,WebSocket:Socket});
  const pending=bridge.call({rpc:'plugin.flash_rsi_lab.meta',params:{}}); Socket.instances[0].close(); await assert.rejects(pending,/断开/);
  const next=bridge.call({rpc:'plugin.flash_rsi_lab.meta',params:{}}); Socket.instances[1].emit('open'); assert.equal((await next).plugin,'flash-rsi-lab');
  bridge.close(); d.window.close();
});

test('unconfirmed stop stays stopping, retaining an active event reader until navigation', async () => {
  const d=dom('#/run/r1'); const f=apiFixture({ runs:()=>({success:true,runs:[{run_id:'r1',status:'running'}]}), stop:()=>({success:true,requested:true,exit_confirmed:false,state:'stopping'}) });
  const app=appFor(d,f); await app.start(); const doc=d.window.document;
  assert.equal(doc.querySelector('[data-action="stop"]').disabled,false);
  doc.querySelector('[data-action="stop"]').click();
  doc.querySelector('[data-action="confirm-stop"]').click(); await settle();
  assert.match(doc.body.textContent,/正在停止/); assert.match(doc.body.textContent,/尚未确认/);
  assert.doesNotMatch(doc.querySelector('[data-detail]').textContent,/状态：已确认停止/);
  await app.navigate('#/new'); app.destroy(); d.window.close();
});

test('business failure from a successful transport is displayed and cannot create a draft', async () => {
  const d=dom(); const f=apiFixture({ bootstrap:()=>({success:false,code:'RUNTIME_NOT_READY',error:'缺少本机配置'}) });
  const app=appFor(d,f); await app.start();
  assert.match(d.window.document.body.textContent,/RUNTIME_NOT_READY/);
  assert.equal(d.window.document.querySelector('form'),null);
  app.destroy(); d.window.close();
});

test('export reads registered chunks, verifies digest, and leaves local loading unknown', async () => {
  const d=dom('#/run/r1'); const { webcrypto }=await import('node:crypto'); Object.defineProperty(d.window.crypto,'subtle',{value:webcrypto.subtle});
  const bytes=new TextEncoder().encode('zip-content'); const digest=Array.from(new Uint8Array(await webcrypto.subtle.digest('SHA-256',bytes)),x=>x.toString(16).padStart(2,'0')).join('');
  d.window.HTMLAnchorElement.prototype.click = function () {};
  let downloaded=false; d.window.URL.createObjectURL=()=>{downloaded=true;return 'blob:fixture';}; d.window.URL.revokeObjectURL=()=>{};
  const f=apiFixture({run:()=>({success:true,run_id:'r1',calls:[],missing:[],versions:[{version_ref:'chosen',label:'candidate',total:80,valid:true,major_error:'none'}],checks:Object.fromEntries(['executions_complete','conditions_comparable','scope_valid','source_unchanged','output_valid','evidence_complete'].map(x=>[x,true])),selection:{status:'recorded',selected_ref:'chosen',accepted:true,reason_codes:[],export_event_complete:true,local_loaded:null}}),exportCandidate:()=>({success:true,exported:true,artifact_id:'chosen.zip',digest,local_loaded:null}),artifact:(_r,id,{offset})=>({success:true,artifact_id:id,media_type:'application/zip',digest,encoding:'base64',content:Buffer.from(bytes.slice(offset,offset+4)).toString('base64'),offset,next_offset:Math.min(offset+4,bytes.length),total_bytes:bytes.length})});
  const app=appFor(d,f); await app.start(); const doc=d.window.document;
  assert.equal(doc.querySelector('[data-action="export"]').disabled,false);
  doc.querySelector('[data-action="export"]').click(); await waitUntil(() => downloaded, 'export download');
  assert.equal(downloaded,true); assert.equal(f.calls.filter(([name])=>name==='artifact').length,3);
  assert.match(doc.body.textContent,/核对摘要/); assert.match(doc.body.textContent,/本地加载状态未知/);
  app.destroy(); d.window.close();
});

function callItem(doc, callId) { return doc.querySelector(`[data-call="${callId}"]`).closest('.lab-call'); }
function traceDetail() { return { success:true, run_id:'r1', calls:[{call_id:'c1',role:'target',status:'completed'},{call_id:'c2',role:'judge',status:'completed'}], missing:[], versions:[], selection:{status:'missing'} }; }

test('call trace loads one page per click, follows cursor and keeps each call cache separate without duplicates', async () => {
  const d=dom('#/run/r1'); const f=apiFixture({run:traceDetail,callRecord:(_run,id,query={})=>{
    if(id==='c2') return {success:true,record:{call_id:id},native_events:[{sequence:1,payload:{text:'only-call-two'}}],next_cursor:'0:20',has_more:false,missing:[]};
    const next = query.cursor === '0:20' ? 2 : query.cursor === '0:40' ? 3 : 1;
    return {success:true,record:{call_id:id},native_events:[{sequence:next,payload:{text:`trace-page-${next} <img src=x onerror=alert(1)>`}}],next_cursor:`0:${next*20}`,has_more:next<3,missing:[]};
  }});
  const app=appFor(d,f); await app.start(); const doc=d.window.document;
  doc.querySelector('[data-call="c1"]').click(); await settle();
  assert.equal(f.calls.filter(([name])=>name==='callRecord').length,1,'never auto-drain pages');
  let more=callItem(doc,'c1').querySelector('[data-call-more="c1"]'); assert.ok(more,'explicit load-more button exists');
  more.click(); more.click(); await settle();
  assert.equal(f.calls.filter(([name])=>name==='callRecord').length,2,'double click fetches one page');
  assert.equal(f.calls.filter(([name])=>name==='callRecord')[1][3].cursor,'0:20');
  doc.querySelector('[data-call="c2"]').click(); await settle();
  assert.match(callItem(doc,'c2').textContent,/only-call-two/); assert.doesNotMatch(callItem(doc,'c2').textContent,/trace-page/);
  doc.querySelector('[data-call="c1"]').click(); await settle();
  assert.equal(f.calls.filter(([name])=>name==='callRecord').length,3,'reopening call keeps loaded pages');
  callItem(doc,'c1').querySelector('[data-call-more="c1"]').click(); await settle();
  const text=callItem(doc,'c1').textContent;
  for(const n of [1,2,3]) assert.equal(text.split(`trace-page-${n}`).length-1,1);
  assert.equal(callItem(doc,'c1').querySelector('[data-call-more="c1"]'),null);
  assert.equal(doc.querySelector('img'),null,'native text stays text');
  app.destroy(); d.window.close();
});

test('call trace explains incomplete tail and retries only from its saved cursor', async () => {
  const d=dom('#/run/r1'); const f=apiFixture({run:traceDetail,callRecord:(_run,id,query={})=>({success:true,record:{call_id:id},native_events:query.cursor?[{sequence:2,payload:{text:'tail-now-complete'}}]:[{sequence:1,payload:{text:'prefix-only'}}],next_cursor:query.cursor?'0:40':'0:20',has_more:false,incomplete_tail:!query.cursor,missing:query.cursor?[]:['native_events_incomplete']})});
  const app=appFor(d,f); await app.start(); const doc=d.window.document;
  doc.querySelector('[data-call="c1"]').click(); await settle();
  assert.match(callItem(doc,'c1').textContent,/原生轨迹尾帧不完整/);
  const retry=callItem(doc,'c1').querySelector('[data-call-retry="c1"]'); assert.ok(retry);
  retry.click(); await settle();
  assert.equal(f.calls.filter(([name])=>name==='callRecord')[1][3].cursor,'0:20');
  assert.match(callItem(doc,'c1').textContent,/prefix-only/); assert.match(callItem(doc,'c1').textContent,/tail-now-complete/);
  assert.doesNotMatch(callItem(doc,'c1').textContent,/原生轨迹尾帧不完整/);
  assert.equal(callItem(doc,'c1').querySelector('[data-call-retry="c1"]'),null);
  app.destroy(); d.window.close();
});

test('call trace rejects a mismatched call receipt before showing its native events', async () => {
  const d=dom('#/run/r1'); const f=apiFixture({run:traceDetail,callRecord:()=>({success:true,record:{call_id:'unrelated-call'},native_events:[{payload:{text:'DO-NOT-SHOW'}}],has_more:false})});
  const app=appFor(d,f); await app.start(); const doc=d.window.document;
  doc.querySelector('[data-call="c1"]').click(); await settle();
  assert.match(doc.body.textContent,/调用回执身份不匹配/); assert.doesNotMatch(doc.body.textContent,/DO-NOT-SHOW/);
  app.destroy(); d.window.close();
});

test('role selectors show WorkSwarm model display names and refresh without losing task', async () => {
  const d=dom(); let calls=0;
  const f=apiFixture({bootstrap:()=>({ ...bootstrap, catalog:{...bootstrap.catalog, models: ++calls===1 ? {} : {'workswarm:m1':{display_name:'智控模型',configured:true},'workswarm:m2':{display_name:'不支持的模型',available:false}}} })});
  const app=appFor(d,f); await app.start(); await app.navigate('#/new');
  fill(d.window.document,'task_name','保留任务');
  d.window.document.querySelector('[data-action="refresh-models"]').click(); await settle();
  assert.equal(d.window.document.querySelector('[name="task_name"]').value,'保留任务');
  for (const role of ['target','optimizer','judge']) {
    const select=d.window.document.querySelector(`[name="model_${role}"]`);
    assert.match(select.textContent,/智控模型/);
    assert.equal(select.querySelector('[value="workswarm:m2"]').disabled,true);
  }
  app.destroy(); d.window.close();
});

test('new experiment can select a completed WorkSwarm turn and shows missing material limitations', async () => {
  const d=dom(); const f=apiFixture({taskSources:()=>({success:true,sessions:[{session_id:'s1',title:'企业分析'}]}), taskTurns:()=>({success:true,turns:[{request_id:'r1',prompt:'生成企业画像',has_prior_context:false}]})});
  const app=appFor(d,f); await app.start(); await app.navigate('#/new'); await settle();
  const doc=d.window.document;
  fill(doc,'source_session','s1'); doc.querySelector('[name="source_session"]').dispatchEvent(new d.window.Event('change', {bubbles:true})); await settle();
  fill(doc,'source_turn','r1'); doc.querySelector('[name="source_turn"]').dispatchEvent(new d.window.Event('change', {bubbles:true})); await settle();
  assert.equal(doc.querySelector('[name="task_prompt"]').value,'生成企业画像');
  assert.match(doc.body.textContent,/未自动恢复/);
  assert.ok(doc.querySelector('details[data-advanced]'));
  assert.equal(doc.querySelector('details[data-advanced]').open,false);
  doc.querySelector('[data-action="preview"]').click(); await settle();
  assert.match(doc.body.textContent,/冻结所选材料/);
  assert.ok(f.calls.every(([name]) => name !== 'preview'));
  app.destroy(); d.window.close();
});

test('selected task and evaluation turns can be inspected and frozen without starting optimization', async () => {
  const d=dom(); const f=apiFixture({taskSources:()=>({success:true,sessions:[{session_id:'s1',title:'企业分析'}]}),
    taskTurns:()=>({success:true,turns:[{request_id:'r1',prompt:'生成报告',answer_excerpt:'原报告'},{request_id:'r2',prompt:'评价报告',answer_excerpt:'评分'}]}),
    checkMaterials:()=>({success:true,inspection:{digest:'sha',categories:{delivery:{status:'missing',detail:'报告未捕获'}},limitations:['证据包尚不能直接用于优化']}}),
    freezeMaterials:()=>({success:true,submission:{submission_id:'m1',relative_path:'material-submissions/m1',optimization_ready:false}})});
  const app=appFor(d,f); await app.start(); await app.navigate('#/new'); await settle(); const doc=d.window.document;
  fill(doc,'source_session','s1'); doc.querySelector('[name="source_session"]').dispatchEvent(new d.window.Event('change',{bubbles:true})); await settle();
  const boxes=doc.querySelectorAll('[data-material-turn]'); assert.equal(boxes.length,2);
  for(const box of boxes) {box.checked=true;box.dispatchEvent(new d.window.Event('change',{bubbles:true}));}
  doc.querySelector('[data-action="check-materials"]').click(); await settle();
  assert.match(doc.body.textContent,/报告未捕获/); assert.equal(doc.querySelector('[data-action="freeze-materials"]').disabled,false);
  doc.querySelector('[data-action="freeze-materials"]').click(); await settle();
  assert.match(doc.body.textContent,/material-submissions\/m1/);
  assert.deepEqual(f.calls.find(([name])=>name==='freezeMaterials'),['freezeMaterials','s1',['r1','r2'],'sha']);
  assert.ok(f.calls.every(([name])=>!['start','preview','create'].includes(name)));
  app.destroy();d.window.close();
});

test('chat handoff opens the current session, loads its turns, and never starts optimization', async () => {
  const d = new JSDOM('<!doctype html><div id="flash-rsi-lab"></div>', {url:'http://localhost/plugins/flash-rsi-lab/index.html?source_session=s-current#/new'});
  const f = apiFixture({taskSources:()=>({success:true,sessions:[{session_id:'s-current',title:'当前任务'}]}),taskTurns:()=>({success:true,turns:[{request_id:'r1',prompt:'分析企业',answer_excerpt:'报告完成'}]})});
  const app=appFor(d,f); await app.start(); await settle(); await settle();
  const doc=d.window.document;
  assert.equal(doc.querySelector('[name="source_session"]').value,'s-current');
  assert.equal(doc.querySelectorAll('[data-material-turn]').length,1);
  assert.equal(doc.querySelector('[data-material-turn]').checked,false);
  assert.ok(f.calls.some(([name,id])=>name==='taskTurns' && id==='s-current'));
  assert.ok(f.calls.every(([name])=>!['preview','create','start','checkMaterials','freezeMaterials'].includes(name)));
  app.destroy(); d.window.close();
});

test('preview reports historical baseline blocker beside button instead of appearing inert', async () => {
  const d=dom(); const f=apiFixture({taskSources:()=>({success:true,sessions:[{session_id:'s1',title:'任务'}]}),taskTurns:()=>({success:true,turns:[{request_id:'r1',prompt:'原任务'}]})});
  const app=appFor(d,f); await app.start(); await app.navigate('#/new'); await settle(); const doc=d.window.document;
  fill(doc,'source_session','s1'); doc.querySelector('[name="source_session"]').dispatchEvent(new d.window.Event('change',{bubbles:true})); await settle();
  fill(doc,'source_turn','r1'); doc.querySelector('[name="source_turn"]').dispatchEvent(new d.window.Event('change',{bubbles:true}));
  doc.querySelector('[data-action="preview"]').click(); await settle();
  assert.match(doc.querySelector('.lab-preview').textContent,/冻结/);
  assert.match(doc.querySelector('.lab-preview').textContent,/不能创建/);
  assert.equal(doc.querySelector('[data-action="create"]').disabled,true);
  assert.ok(f.calls.every(([name])=>!['preview','create','start'].includes(name)));
  app.destroy();d.window.close();
});

test('historical preview uses the frozen submission and experiment settings, never client task data', async () => {
  const d=dom();const f=apiFixture({taskSources:()=>({success:true,sessions:[{session_id:'s',title:'任务'}]}),taskTurns:()=>({success:true,turns:[{request_id:'r',prompt:'原任务'}]}),checkMaterials:()=>({success:true,inspection:{digest:'sha',categories:{},limitations:[]}}),freezeMaterials:()=>({success:true,submission:{submission_id:'material_1',relative_path:'material-submissions/material_1'}}),preview:()=>({success:true,preview:{valid:true,draft_id:'d',revision:'rev',environment_equivalence:{verified:true,missing:[]},component_mapping:{plugin_name:'plugin-A',plugin_path:'skills/a/SKILL.md',runtime_path:'skills/a/SKILL.md',warning:'运行副本修改不会自动变更原插件，禁止直接发布'},limitations:['历史装备等价未核实，候选不能自动采纳']}})});
  const app=appFor(d,f);await app.start();await app.navigate('#/new');await settle();const doc=d.window.document;
  fill(doc,'source_session','s');doc.querySelector('[name="source_session"]').dispatchEvent(new d.window.Event('change',{bubbles:true}));await settle();
  const box=doc.querySelector('[data-material-turn]');box.checked=true;box.dispatchEvent(new d.window.Event('change',{bubbles:true}));
  doc.querySelector('[data-action="check-materials"]').click();await settle();doc.querySelector('[data-action="freeze-materials"]').click();await settle();
  for(const role of ['target','optimizer','judge'])fill(doc,`model_${role}`,'local');
  doc.querySelector('[data-action="preview"]').click();await settle();
  const request=f.calls.find(([name])=>name==='preview')[1];
  assert.equal(request.material_submission_id,'material_1');assert.deepEqual(request.model_refs,{target:'local',optimizer:'local',judge:'local'});
  assert.equal(request.task_input,undefined);assert.equal(request.rubric_input,undefined);assert.equal(request.source_ref,undefined);
  assert.equal(doc.querySelector('[data-action="create"]').disabled,false);
  assert.match(doc.querySelector('.lab-preview').textContent,/历史装备等价未核实/);
  assert.match(doc.querySelector('.lab-preview').textContent,/plugin-A/);
  assert.match(doc.querySelector('.lab-preview').textContent,/禁止直接发布/);
  box.checked=false;box.dispatchEvent(new d.window.Event('change',{bubbles:true}));
  assert.equal(doc.querySelector('[data-action="create"]').disabled,true);
  app.destroy();d.window.close();
});

test('historical preview cannot create when environment equivalence is unproven', async () => {
  const d=dom();const f=apiFixture({taskSources:()=>({success:true,sessions:[{session_id:'s',title:'任务'}]}),taskTurns:()=>({success:true,turns:[{request_id:'r',prompt:'原任务'}]}),checkMaterials:()=>({success:true,inspection:{digest:'sha',categories:{},limitations:[]}}),freezeMaterials:()=>({success:true,submission:{submission_id:'material_1',relative_path:'material-submissions/material_1'}}),preview:()=>({success:true,preview:{valid:true,draft_id:'d',revision:'rev',environment_equivalence:{verified:false,missing:['原任务工具与插件版本未核实']}}})});
  const app=appFor(d,f);await app.start();await app.navigate('#/new');await settle();const doc=d.window.document;
  fill(doc,'source_session','s');doc.querySelector('[name="source_session"]').dispatchEvent(new d.window.Event('change',{bubbles:true}));await settle();
  const box=doc.querySelector('[data-material-turn]');box.checked=true;box.dispatchEvent(new d.window.Event('change',{bubbles:true}));
  doc.querySelector('[data-action="check-materials"]').click();await settle();doc.querySelector('[data-action="freeze-materials"]').click();await settle();
  for(const role of ['target','optimizer','judge'])fill(doc,`model_${role}`,'local');
  doc.querySelector('[data-action="preview"]').click();await settle();
  assert.equal(doc.querySelector('[data-action="create"]').disabled,true);
  assert.match(doc.querySelector('.lab-preview').textContent,/工具与插件版本未核实/);
  assert.match(doc.querySelector('.lab-preview').textContent,/环境一致性未证明/);
  app.destroy();d.window.close();
});

test('preview displays research progress and never treats pending research as approval', async () => {
  const d=dom();const timer=d.window.setTimeout.bind(d.window);d.window.setTimeout=(fn,ms)=>timer(fn,ms===1500?1:ms);
  const f=apiFixture({taskSources:()=>({success:true,sessions:[{session_id:'s',title:'任务'}]}),taskTurns:()=>({success:true,turns:[{request_id:'r',prompt:'原任务'}]}),checkMaterials:()=>({success:true,inspection:{digest:'sha',categories:{},limitations:[]}}),freezeMaterials:()=>({success:true,submission:{submission_id:'material_1',relative_path:'material-submissions/material_1'}}),preview:()=>({success:true,preview:{valid:true,draft_id:'d',revision:'rev',environment_equivalence:{verified:true,missing:[]},research_job:{material_submission_id:'material_1',model_ref:'local',status:'running',official_ready:false}}}),researchStatus:()=>({success:true,research_job:{material_submission_id:'material_1',model_ref:'local',status:'research_complete_pending_host_certification',official_ready:false}})});
  const app=appFor(d,f);await app.start();await app.navigate('#/new');await settle();const doc=d.window.document;
  fill(doc,'source_session','s');doc.querySelector('[name="source_session"]').dispatchEvent(new d.window.Event('change',{bubbles:true}));await settle();
  const box=doc.querySelector('[data-material-turn]');box.checked=true;box.dispatchEvent(new d.window.Event('change',{bubbles:true}));
  doc.querySelector('[data-action="check-materials"]').click();await settle();doc.querySelector('[data-action="freeze-materials"]').click();await settle();
  for(const role of ['target','optimizer','judge'])fill(doc,`model_${role}`,'local');
  doc.querySelector('[data-action="preview"]').click();await waitUntil(()=>doc.querySelector('.lab-preview').textContent.includes('独立研究已完成'),'research progress');
  assert.match(doc.querySelector('.lab-preview').textContent,/仍待宿主认证/);assert.equal(doc.querySelector('[data-action="create"]').disabled,true);
  assert.ok(f.calls.some(([name,mid,model])=>name==='researchStatus' && mid==='material_1' && model==='local'));app.destroy();d.window.close();
});

test('verified known sample still does not claim the whole rubric is scored', async () => {
  const d=dom();const f=apiFixture({taskSources:()=>({success:true,sessions:[{session_id:'s',title:'任务'}]}),taskTurns:()=>({success:true,turns:[{request_id:'r',prompt:'原任务'}]}),checkMaterials:()=>({success:true,inspection:{digest:'sha',categories:{},limitations:[]}}),freezeMaterials:()=>({success:true,submission:{submission_id:'material_1',relative_path:'material-submissions/material_1'}}),preview:()=>({success:true,preview:{valid:true,draft_id:'d',revision:'rev',environment_equivalence:{verified:true,missing:[]},research_job:{material_submission_id:'material_1',model_ref:'local',status:'research_sample_verified_pending_scoring',sample_denominator:1,other_subitems_status:'unknown',official_ready:false}}})});
  const app=appFor(d,f);await app.start();await app.navigate('#/new');await settle();const doc=d.window.document;
  fill(doc,'source_session','s');doc.querySelector('[name="source_session"]').dispatchEvent(new d.window.Event('change',{bubbles:true}));await settle();const box=doc.querySelector('[data-material-turn]');box.checked=true;box.dispatchEvent(new d.window.Event('change',{bubbles:true}));
  doc.querySelector('[data-action="check-materials"]').click();await settle();doc.querySelector('[data-action="freeze-materials"]').click();await settle();for(const role of ['target','optimizer','judge'])fill(doc,`model_${role}`,'local');doc.querySelector('[data-action="preview"]').click();await settle();
  assert.match(doc.querySelector('.lab-preview').textContent,/已核验 1 条已知样本/);assert.match(doc.querySelector('.lab-preview').textContent,/其他子项仍待核/);assert.equal(doc.querySelector('[data-action="create"]').disabled,true);app.destroy();d.window.close();
});

test('frozen material shows provisional benchmark collection without claiming completion', async () => {
  const d=dom();const f=apiFixture({taskSources:()=>({success:true,sessions:[{session_id:'s',title:'任务'}]}),taskTurns:()=>({success:true,turns:[{request_id:'r',prompt:'原任务'}]}),checkMaterials:()=>({success:true,inspection:{digest:'sha',categories:{},limitations:[]}}),freezeMaterials:()=>({success:true,submission:{submission_id:'material_1',relative_path:'material-submissions/material_1',benchmark_job:{material_submission_id:'material_1',status:'sources_ready',source_count:2,pending_count:2,denominator:0,official_ready:false}}})});
  const app=appFor(d,f);await app.start();await app.navigate('#/new');await settle();const doc=d.window.document;
  fill(doc,'source_session','s');doc.querySelector('[name="source_session"]').dispatchEvent(new d.window.Event('change',{bubbles:true}));await settle();
  const box=doc.querySelector('[data-material-turn]');box.checked=true;box.dispatchEvent(new d.window.Event('change',{bubbles:true}));
  doc.querySelector('[data-action="check-materials"]').click();await settle();doc.querySelector('[data-action="freeze-materials"]').click();await settle();
  assert.match(doc.body.textContent,/找到 2 份来源/);assert.match(doc.body.textContent,/待核/);assert.match(doc.body.textContent,/尚不能用于正式评分/);
  assert.ok(f.calls.every(([name])=>!['start','create'].includes(name)));app.destroy();d.window.close();
});

test('late benchmark status from previous session cannot appear in new session', async () => {
  const d=dom();const timer=d.window.setTimeout.bind(d.window);d.window.setTimeout=(fn,ms)=>timer(fn,ms===1500?1:ms);
  let resolveStatus;const pending=new Promise(resolve=>{resolveStatus=resolve});
  const f=apiFixture({taskSources:()=>({success:true,sessions:[{session_id:'s',title:'任务'},{session_id:'other',title:'其他'}]}),taskTurns:()=>({success:true,turns:[{request_id:'r',prompt:'原任务'}]}),checkMaterials:()=>({success:true,inspection:{digest:'sha',categories:{},limitations:[]}}),freezeMaterials:()=>({success:true,submission:{submission_id:'material_1',relative_path:'material-submissions/material_1',benchmark_job:{material_submission_id:'material_1',status:'running',official_ready:false}}}),benchmarkStatus:()=>pending});
  const app=appFor(d,f);await app.start();await app.navigate('#/new');await settle();const doc=d.window.document;
  fill(doc,'source_session','s');doc.querySelector('[name="source_session"]').dispatchEvent(new d.window.Event('change',{bubbles:true}));await settle();const box=doc.querySelector('[data-material-turn]');box.checked=true;box.dispatchEvent(new d.window.Event('change',{bubbles:true}));
  doc.querySelector('[data-action="check-materials"]').click();await settle();doc.querySelector('[data-action="freeze-materials"]').click();await waitUntil(()=>f.calls.some(([name])=>name==='benchmarkStatus'),'benchmark status');
  fill(doc,'source_session','other');doc.querySelector('[name="source_session"]').dispatchEvent(new d.window.Event('change',{bubbles:true}));await settle();
  resolveStatus({success:true,benchmark_job:{material_submission_id:'material_1',status:'sources_ready',source_count:99,pending_count:99,official_ready:false}});await settle();
  assert.doesNotMatch(doc.body.textContent,/找到 99 份来源/);app.destroy();d.window.close();
});

test('running benchmark collection updates the same frozen material when the job completes', async () => {
  const d=dom();const timer=d.window.setTimeout.bind(d.window);d.window.setTimeout=(fn,ms)=>timer(fn,ms===1500?1:ms);
  const f=apiFixture({taskSources:()=>({success:true,sessions:[{session_id:'s',title:'任务'}]}),taskTurns:()=>({success:true,turns:[{request_id:'r',prompt:'原任务'}]}),checkMaterials:()=>({success:true,inspection:{digest:'sha',categories:{},limitations:[]}}),freezeMaterials:()=>({success:true,submission:{submission_id:'material_1',relative_path:'material-submissions/material_1',benchmark_job:{material_submission_id:'material_1',status:'running',official_ready:false}}}),benchmarkStatus:()=>({success:true,benchmark_job:{material_submission_id:'material_1',status:'sources_ready',source_count:3,pending_count:3,official_ready:false}})});
  const app=appFor(d,f);await app.start();await app.navigate('#/new');await settle();const doc=d.window.document;
  fill(doc,'source_session','s');doc.querySelector('[name="source_session"]').dispatchEvent(new d.window.Event('change',{bubbles:true}));await settle();
  const box=doc.querySelector('[data-material-turn]');box.checked=true;box.dispatchEvent(new d.window.Event('change',{bubbles:true}));
  doc.querySelector('[data-action="check-materials"]').click();await settle();doc.querySelector('[data-action="freeze-materials"]').click();
  await waitUntil(()=>doc.body.textContent.includes('已找到 3 份来源'),'completed benchmark status');
  assert.match(doc.body.textContent,/3 项待核；尚不能用于正式评分/);app.destroy();d.window.close();
});

test('unrecognized independent-benchmark requirements do not show collection failure', async () => {
  const d=dom();const f=apiFixture({taskSources:()=>({success:true,sessions:[{session_id:'s',title:'任务'}]}),taskTurns:()=>({success:true,turns:[{request_id:'r',prompt:'原任务'}]}),checkMaterials:()=>({success:true,inspection:{digest:'sha',categories:{},limitations:[]}}),freezeMaterials:()=>({success:true,submission:{submission_id:'material_1',relative_path:'material-submissions/material_1',benchmark_job:{material_submission_id:'material_1',status:'requirement_unknown',official_ready:false}}})});
  const app=appFor(d,f);await app.start();await app.navigate('#/new');await settle();const doc=d.window.document;
  fill(doc,'source_session','s');doc.querySelector('[name="source_session"]').dispatchEvent(new d.window.Event('change',{bubbles:true}));await settle();
  const box=doc.querySelector('[data-material-turn]');box.checked=true;box.dispatchEvent(new d.window.Event('change',{bubbles:true}));
  doc.querySelector('[data-action="check-materials"]').click();await settle();doc.querySelector('[data-action="freeze-materials"]').click();await settle();
  assert.match(doc.body.textContent,/未识别到独立基准要求，未启动公开来源采集/);assert.doesNotMatch(doc.body.textContent,/公开来源采集未完成/);app.destroy();d.window.close();
});

test('historical preview explains unavailable plugin and missing environment evidence', async () => {
  const d=dom();const f=apiFixture({taskSources:()=>({success:true,sessions:[{session_id:'s',title:'任务'}]}),taskTurns:()=>({success:true,turns:[{request_id:'r',prompt:'原任务'}]}),checkMaterials:()=>({success:true,inspection:{digest:'sha',categories:{},limitations:[]}}),freezeMaterials:()=>({success:true,submission:{submission_id:'material_1',relative_path:'material-submissions/material_1'}}),preview:()=>({success:false,code:'HISTORICAL_MATERIAL_INVALID',error:'插件快照不可用'})});
  const app=appFor(d,f);await app.start();await app.navigate('#/new');await settle();const doc=d.window.document;
  fill(doc,'source_session','s');doc.querySelector('[name="source_session"]').dispatchEvent(new d.window.Event('change',{bubbles:true}));await settle();
  const box=doc.querySelector('[data-material-turn]');box.checked=true;box.dispatchEvent(new d.window.Event('change',{bubbles:true}));
  doc.querySelector('[data-action="check-materials"]').click();await settle();doc.querySelector('[data-action="freeze-materials"]').click();await settle();
  for(const role of ['target','optimizer','judge'])fill(doc,`model_${role}`,'local');
  doc.querySelector('[data-action="preview"]').click();await settle();
  const preview=doc.querySelector('.lab-preview').textContent;
  assert.match(preview,/插件快照不可用/);assert.match(preview,/环境一致性未证明/);assert.match(preview,/工具/);
  assert.match(preview,/重复检查和冻结不能补齐任务执行时的插件版本/);
  assert.doesNotMatch(preview,/请检查并冻结所选对话和评价资料/);
  assert.equal(doc.querySelector('[data-action="create"]').disabled,true);
  assert.ok(f.calls.every(([name])=>!['create','start'].includes(name)));
  app.destroy();d.window.close();
});

test('historical preview explains missing task-time capture without presenting current equipment as historical', async () => {
  const d=dom();const f=apiFixture({taskSources:()=>({success:true,sessions:[{session_id:'s',title:'任务'}]}),taskTurns:()=>({success:true,turns:[{request_id:'r',prompt:'原任务'}]}),
    checkMaterials:()=>({success:true,inspection:{digest:'sha',categories:{},limitations:[],runtime_capture:[{session_id:'s',request_id:'r',status:'unknown'}],equipment:{metadata_available:true,connectors_known:true,connectors:[],plugins:[{name:'p',version:'1',snapshot_status:'unavailable'}]}}}),
    freezeMaterials:()=>({success:true,submission:{submission_id:'material_1',relative_path:'material-submissions/material_1'}}),preview:()=>({success:false,code:'HISTORICAL_MATERIAL_INVALID',error:'插件快照不可用'})});
  const app=appFor(d,f);await app.start();await app.navigate('#/new');await settle();const doc=d.window.document;
  fill(doc,'source_session','s');doc.querySelector('[name="source_session"]').dispatchEvent(new d.window.Event('change',{bubbles:true}));await settle();
  const box=doc.querySelector('[data-material-turn]');box.checked=true;box.dispatchEvent(new d.window.Event('change',{bubbles:true}));
  doc.querySelector('[data-action="check-materials"]').click();await settle();
  assert.match(doc.body.textContent,/任务执行时运行环境记录未采集/);
  assert.match(doc.body.textContent,/当前会话装备不能证明任务执行时的配置/);
  doc.querySelector('[data-action="freeze-materials"]').click();await settle();
  for(const role of ['target','optimizer','judge'])fill(doc,`model_${role}`,'local');
  doc.querySelector('[data-action="preview"]').click();await settle();
  const preview=doc.querySelector('.lab-preview').textContent;
  assert.match(preview,/任务执行时运行环境记录未采集/);
  assert.match(preview,/系统提示/);assert.match(preview,/工具.*权限/);assert.match(preview,/连接器.*授权/);assert.match(preview,/子代理/);
  assert.match(preview,/当前会话装备不能证明任务执行时的配置/);
  assert.equal(doc.querySelector('[data-action="create"]').disabled,true);
  app.destroy();d.window.close();
});

for (const [name, captures, isUnknown] of [
  ['legacy response omits capture', undefined, true],
  ['empty capture list', [], true],
  ['unrecognized capture status', [{request_id:'r',status:'unexpected'}], true],
  ['valid partial capture', [{request_id:'r',status:'partial'}], false],
]) test(`material inspection describes ${name} accurately`, async () => {
  const inspection={digest:'sha',categories:{},limitations:[]};
  if (captures !== undefined) inspection.runtime_capture=captures;
  const d=dom();const f=apiFixture({taskSources:()=>({success:true,sessions:[{session_id:'s',title:'任务'}]}),taskTurns:()=>({success:true,turns:[{request_id:'r',prompt:'原任务'}]}),checkMaterials:()=>({success:true,inspection})});
  const app=appFor(d,f);await app.start();await app.navigate('#/new');await settle();const doc=d.window.document;
  fill(doc,'source_session','s');doc.querySelector('[name="source_session"]').dispatchEvent(new d.window.Event('change',{bubbles:true}));await settle();
  const box=doc.querySelector('[data-material-turn]');box.checked=true;box.dispatchEvent(new d.window.Event('change',{bubbles:true}));
  doc.querySelector('[data-action="check-materials"]').click();await settle();
  assert.equal(doc.body.textContent.includes('任务执行时运行环境记录未采集或不可用'),isUnknown);
  app.destroy();d.window.close();
});

test('historical created plan cannot start if equivalence is absent or false', async () => {
  for (const proof of [undefined,{verified:false,missing:['原任务运行环境未核实']}]) {
    const d=dom('#/run/r1');const f=apiFixture({run:()=>({success:true,run_id:'r1',status:'created',historical:true,environment_equivalence:proof,plan_digest:'sha',calls:[],versions:[],checks:{},selection:{status:'missing'},missing:[]}),events:()=>({success:true,events:[],has_more:false}),start:()=>({success:true,state:'running'})});
    const app=appFor(d,f);await app.start();await settle();const doc=d.window.document;
    assert.equal(doc.querySelector('[data-action="start"]').disabled,true);
    assert.match(doc.body.textContent,/环境一致性未证明/);
    doc.querySelector('[data-action="start"]').click();await settle();assert.ok(f.calls.every(([name])=>name!=='start'));
    app.destroy();d.window.close();
  }
});

test('editing evaluation after freeze invalidates material submission before preview', async () => {
  const d=dom();const f=apiFixture({taskSources:()=>({success:true,sessions:[{session_id:'s',title:'任务'}]}),taskTurns:()=>({success:true,turns:[{request_id:'r',prompt:'原任务'}]}),checkMaterials:()=>({success:true,inspection:{digest:'sha',categories:{},limitations:[]}}),freezeMaterials:()=>({success:true,submission:{submission_id:'material_1',relative_path:'material-submissions/material_1'}}),preview:()=>({success:true,preview:{valid:true}})});
  const app=appFor(d,f);await app.start();await app.navigate('#/new');await settle();const doc=d.window.document;
  fill(doc,'source_session','s');doc.querySelector('[name="source_session"]').dispatchEvent(new d.window.Event('change',{bubbles:true}));await settle();
  const box=doc.querySelector('[data-material-turn]');box.checked=true;box.dispatchEvent(new d.window.Event('change',{bubbles:true}));
  doc.querySelector('[data-action="check-materials"]').click();await settle();doc.querySelector('[data-action="freeze-materials"]').click();await settle();
  for(const role of ['target','optimizer','judge'])fill(doc,`model_${role}`,'local');
  fill(doc,'rubric_input','评价资料已变化');doc.querySelector('[data-action="preview"]').click();await settle();
  assert.match(doc.querySelector('.lab-preview').textContent,/冻结/);
  assert.ok(f.calls.every(([name])=>name!=='preview'));
  app.destroy();d.window.close();
});

test('changing an evaluation file while freezing rejects the stale freeze receipt', async () => {
  let completeFreeze;const pending=new Promise(resolve=>{completeFreeze=resolve;});
  const d=dom();const f=apiFixture({taskSources:()=>({success:true,sessions:[{session_id:'s',title:'任务'}]}),taskTurns:()=>({success:true,turns:[{request_id:'r',prompt:'原任务'}]}),checkMaterials:()=>({success:true,inspection:{digest:'sha',categories:{},limitations:[]}}),freezeMaterials:()=>pending,preview:()=>({success:true,preview:{valid:true}})});
  const app=appFor(d,f);await app.start();await app.navigate('#/new');await settle();const doc=d.window.document;
  fill(doc,'source_session','s');doc.querySelector('[name="source_session"]').dispatchEvent(new d.window.Event('change',{bubbles:true}));await settle();
  const box=doc.querySelector('[data-material-turn]');box.checked=true;box.dispatchEvent(new d.window.Event('change',{bubbles:true}));
  doc.querySelector('[data-action="check-materials"]').click();await settle();doc.querySelector('[data-action="freeze-materials"]').click();await settle();
  const file=doc.querySelector('[data-action="supplement-evaluation"]');Object.defineProperty(file,'files',{value:[new d.window.File(['标准'],'标准.txt',{type:'text/plain'})],configurable:true});file.dispatchEvent(new d.window.Event('change',{bubbles:true}));
  completeFreeze({success:true,submission:{submission_id:'old',relative_path:'material-submissions/old'}});await settle();
  for(const role of ['target','optimizer','judge'])fill(doc,`model_${role}`,'local');
  doc.querySelector('[data-action="preview"]').click();await settle();
  assert.ok(f.calls.every(([name])=>name!=='preview'));
  assert.match(doc.querySelector('.lab-preview').textContent,/冻结/);
  app.destroy();d.window.close();
});

test('preview asks for a task instead of requiring hidden manual task fields', async () => {
  const d=dom(); const f=apiFixture(); const app=appFor(d,f); await app.start(); await app.navigate('#/new');
  const doc=d.window.document; doc.querySelector('[data-action="preview"]').click(); await settle();
  assert.match(doc.querySelector('.lab-preview').textContent,/选择.*任务/);
  assert.ok(f.calls.every(([name])=>name!=='preview'));
  app.destroy();d.window.close();
});

test('only evaluation standards can be supplemented in the task input area', async () => {
  const d=dom(); const f=apiFixture(); const app=appFor(d,f); await app.start(); await app.navigate('#/new');
  const doc=d.window.document;
  assert.ok(doc.querySelector('[data-action="supplement-evaluation"]'));
  assert.ok(doc.querySelector('[data-evaluation-supplement] [name="rubric_input"]'));
  assert.equal(doc.querySelector('[data-advanced]').hidden,true);
  assert.equal(doc.querySelector('[data-evaluation-supplement] [name="task_prompt"]'),null);
  assert.ok(doc.querySelector('[data-advanced-algorithm]'));
  app.destroy(); d.window.close();
});

test('default budgets honor the 1200 second per-call limit', async () => {
  const d=dom();const f=apiFixture();const app=appFor(d,f);await app.start();await app.navigate('#/new');const doc=d.window.document;
  assert.equal(doc.querySelector('[name="per_call_timeout_seconds"]').value,'1200');
  assert.equal(doc.querySelector('[name="max_wall_seconds"]').value,'4800');
  assert.equal(doc.querySelector('[name="target_max_turns"]').value,'100');
  app.destroy();d.window.close();
});

test('task origin follows the first selected conversation even when evaluation is checked first', async () => {
  const d=dom(); const f=apiFixture({taskSources:()=>({success:true,sessions:[{session_id:'s',title:'任务'}]}), taskTurns:()=>({success:true,turns:[{request_id:'r1',prompt:'原任务',execution_model:{name:'first'}},{request_id:'r2',prompt:'评价',execution_model:{name:'second'}}]})});
  const app=appFor(d,f); await app.start(); await app.navigate('#/new'); await settle(); const doc=d.window.document;
  fill(doc,'source_session','s');doc.querySelector('[name="source_session"]').dispatchEvent(new d.window.Event('change',{bubbles:true}));await settle();
  const boxes=doc.querySelectorAll('[data-material-turn]');boxes[1].checked=true;boxes[1].dispatchEvent(new d.window.Event('change',{bubbles:true}));
  boxes[0].checked=true;boxes[0].dispatchEvent(new d.window.Event('change',{bubbles:true}));
  assert.equal(doc.querySelector('[name="source_turn"]').value,'r1');
  assert.match(doc.body.textContent,/本次起点：原任务/);
  app.destroy(); d.window.close();
});

test('material inspection shows selected plugin and observed skill as distinct evidence', async () => {
  const d=dom(); const f=apiFixture({taskSources:()=>({success:true,sessions:[{session_id:'s1',title:'业务'}]}),
    taskTurns:()=>({success:true,turns:[{request_id:'r1',prompt:'任务'}]}),
    checkMaterials:()=>({success:true,inspection:{digest:'d',categories:{},limitations:[],equipment:{plugins:[{name:'plugin-A',version:'1.0',snapshot_status:'unavailable',reason:'插件文件尚无可信安全采集机制，未复制；不能验证任务时版本',historical_identity_verified:false,observed_skills:['skill-A'],files:[]}],connectors:[],unmatched_observed_skills:[]}}})});
  const app=appFor(d,f);await app.start();await app.navigate('#/new');await settle();const doc=d.window.document;
  fill(doc,'source_session','s1');doc.querySelector('[name="source_session"]').dispatchEvent(new d.window.Event('change',{bubbles:true}));await settle();
  const box=doc.querySelector('[data-material-turn]');box.checked=true;box.dispatchEvent(new d.window.Event('change',{bubbles:true}));
  doc.querySelector('[data-action="check-materials"]').click();await settle();
  assert.match(doc.body.textContent,/plugin-A/);assert.match(doc.body.textContent,/skill-A/);
  assert.match(doc.body.textContent,/当前安装版本/);assert.match(doc.body.textContent,/任务时版本.*未核实/);
  assert.match(doc.body.textContent,/无法冻结：插件文件尚无可信安全采集机制，未复制/);
  app.destroy();d.window.close();
});

test('material inspection shows the linked current report and its provenance limitation', async () => {
  const d=dom();const f=apiFixture({taskSources:()=>({success:true,sessions:[{session_id:'s',title:'任务'}]}),taskTurns:()=>({success:true,turns:[{request_id:'r',prompt:'任务'}]}),checkMaterials:()=>({success:true,inspection:{digest:'d',categories:{},limitations:[],reports:[{name:'report.html',sha256:'abc123',historical_content_verified:false}]}})});
  const app=appFor(d,f);await app.start();await app.navigate('#/new');await settle();const doc=d.window.document;
  fill(doc,'source_session','s');doc.querySelector('[name="source_session"]').dispatchEvent(new d.window.Event('change',{bubbles:true}));await settle();
  const box=doc.querySelector('[data-material-turn]');box.checked=true;box.dispatchEvent(new d.window.Event('change',{bubbles:true}));
  doc.querySelector('[data-action="check-materials"]').click();await settle();
  assert.match(doc.body.textContent,/report.html/);assert.match(doc.body.textContent,/历史.*未核实/);
  app.destroy();d.window.close();
});

test('checked task defaults execution model from its own recorded usage and imports selected rubric', async () => {
  const d=dom(); const rubric={schema_version:'workswarm.task-rubric.v1',rubric_id:'biz',revision:'1',dimensions:[{id:'d',name:'业务质量',max_score:10}],major_error_rules:['重大错误']};
  const catalog={...bootstrap.catalog,models:{'workswarm:run':{display_name:'任务执行',model_name:'actual',configured:true},'workswarm:judge':{display_name:'评审',model_name:'judge',configured:true}}};
  const f=apiFixture({bootstrap:()=>({...bootstrap,catalog}),taskSources:()=>({success:true,sessions:[{session_id:'s1',title:'任务'}]}),taskTurns:()=>({success:true,turns:[{request_id:'r1',prompt:'分析',execution_model:{name:'actual',source:'request_usage_summary'}}]}),
    checkMaterials:()=>({success:true,inspection:{digest:'d',categories:{},limitations:[],rubric:{status:'found',value:rubric,format:'json',source:{request_id:'r1'}}}})});
  const app=appFor(d,f);await app.start();await app.navigate('#/new');await settle();const doc=d.window.document;
  fill(doc,'source_session','s1');doc.querySelector('[name="source_session"]').dispatchEvent(new d.window.Event('change',{bubbles:true}));await settle();
  const box=doc.querySelector('[data-material-turn]');box.checked=true;box.dispatchEvent(new d.window.Event('change',{bubbles:true}));
  assert.equal(doc.querySelector('[name="source_turn"]').value,'r1');
  assert.equal(doc.querySelector('[name="model_target"]').value,'workswarm:run');
  doc.querySelector('[data-action="check-materials"]').click();await settle();
  assert.deepEqual(JSON.parse(doc.querySelector('[name="rubric_input"]').value),rubric);
  assert.match(doc.body.textContent,/已从所选对话识别评价标准/);
  assert.equal(doc.querySelector('[name="rubric_input"]').closest('details').open,false);
  app.destroy();d.window.close();
});

test('business markdown candidate is imported without JSON encoding or rewriting', async () => {
  const text='# 业务标准\n## 评价细则\n### 1. 事实（10分）\n规则\n## 质量门禁\n- **事实门禁**：待核';
  const d=dom();const f=apiFixture({taskSources:()=>({success:true,sessions:[{session_id:'s',title:'任务'}]}),taskTurns:()=>({success:true,turns:[{request_id:'r',prompt:'任务'}]}),checkMaterials:()=>({success:true,inspection:{digest:'d',categories:{},limitations:[],rubric:{status:'found',value:text,format:'business_markdown',source:{kind:'supplement'}}}})});
  const app=appFor(d,f);await app.start();await app.navigate('#/new');await settle();const doc=d.window.document;
  fill(doc,'source_session','s');doc.querySelector('[name="source_session"]').dispatchEvent(new d.window.Event('change',{bubbles:true}));await settle();
  const box=doc.querySelector('[data-material-turn]');box.checked=true;box.dispatchEvent(new d.window.Event('change',{bubbles:true}));
  doc.querySelector('[data-action="check-materials"]').click();await settle();
  assert.equal(doc.querySelector('[name="rubric_input"]').value,text);
  assert.equal(doc.querySelector('[name="rubric_format"]').value,'business_markdown');
  app.destroy();d.window.close();
});

test('duplicate model names and conflicting rubrics are not guessed', async () => {
  const d=dom();const catalog={...bootstrap.catalog,models:{a:{model_name:'same',configured:true},b:{model_name:'same',configured:true}}};
  const f=apiFixture({bootstrap:()=>({...bootstrap,catalog}),taskSources:()=>({success:true,sessions:[{session_id:'s',title:'任务'}]}),taskTurns:()=>({success:true,turns:[{request_id:'r',prompt:'任务',execution_model:{name:'same',source:'request_usage_summary'}}]}),checkMaterials:()=>({success:true,inspection:{digest:'d',categories:{},limitations:[],rubric:{status:'ambiguous',count:2}}})});
  const app=appFor(d,f);await app.start();await app.navigate('#/new');await settle();const doc=d.window.document;
  fill(doc,'source_session','s');doc.querySelector('[name="source_session"]').dispatchEvent(new d.window.Event('change',{bubbles:true}));await settle();
  const box=doc.querySelector('[data-material-turn]');box.checked=true;box.dispatchEvent(new d.window.Event('change',{bubbles:true}));
  assert.equal(doc.querySelector('[name="model_target"]').value,'');assert.match(doc.body.textContent,/无法唯一匹配/);
  doc.querySelector('[data-action="check-materials"]').click();await settle();assert.equal(doc.querySelector('[name="rubric_input"]').value,'');assert.match(doc.body.textContent,/多个不同评价标准/);
  app.destroy();d.window.close();
});

test('supplementary evaluation file is checked and frozen without inventing a rubric', async () => {
  const d=dom();
  // Reproduce a slow FileReader while keeping the real JSDOM implementation.
  const readAsDataURL=d.window.FileReader.prototype.readAsDataURL;
  d.window.FileReader.prototype.readAsDataURL=function(file) { setTimeout(()=>readAsDataURL.call(this,file),30); };
  const f=apiFixture({taskSources:()=>({success:true,sessions:[{session_id:'s',title:'任务'}]}),taskTurns:()=>({success:true,turns:[{request_id:'r',prompt:'任务'}]}),
    checkMaterials:()=>({success:true,inspection:{digest:'checked',categories:{},limitations:[],rubric:{status:'supplement_unparsed'}}}),
    freezeMaterials:()=>({success:true,submission:{relative_path:'material-submissions/a'}})});
  const app=appFor(d,f);await app.start();await app.navigate('#/new');await settle();const doc=d.window.document;
  fill(doc,'source_session','s');doc.querySelector('[name="source_session"]').dispatchEvent(new d.window.Event('change',{bubbles:true}));await settle();
  const box=doc.querySelector('[data-material-turn]');box.checked=true;box.dispatchEvent(new d.window.Event('change',{bubbles:true}));
  const input=doc.querySelector('[data-action="supplement-evaluation"]');assert.ok(input);
  const file=new d.window.File(['业务参考资料'], '评价资料.md', {type:'text/markdown'});
  Object.defineProperty(input,'files',{value:[file],configurable:true});input.dispatchEvent(new d.window.Event('change',{bubbles:true}));
  await waitUntil(() => doc.body.textContent.includes('已添加 1 份评价资料'), 'supplement file read');
  doc.querySelector('[data-action="check-materials"]').click();
  await waitUntil(() => f.calls.some(([name]) => name === 'checkMaterials') && !doc.querySelector('[data-action="freeze-materials"]').disabled, 'material inspection');
  const check=f.calls.find(([name])=>name==='checkMaterials');
  assert.equal(check[3][0].name,'评价资料.md');assert.equal(Buffer.from(check[3][0].content_base64,'base64').toString(),'业务参考资料');
  assert.equal(doc.querySelector('[name="rubric_input"]').value,'');assert.match(doc.body.textContent,/未生成评价标准/);
  doc.querySelector('[data-action="freeze-materials"]').click();
  await waitUntil(() => f.calls.some(([name]) => name === 'freezeMaterials'), 'material freeze call');
  const frozen=f.calls.find(([name])=>name==='freezeMaterials');assert.deepEqual(frozen[4],check[3]);
  assert.ok(f.calls.every(([name])=>!['start','create','preview'].includes(name)));
  app.destroy();d.window.close();
});

test('manually supplied evaluation text is bound to inspection and freeze', async () => {
  const d=dom();const f=apiFixture({taskSources:()=>({success:true,sessions:[{session_id:'s',title:'任务'}]}),taskTurns:()=>({success:true,turns:[{request_id:'r',prompt:'任务'}]}),checkMaterials:()=>({success:true,inspection:{digest:'d',categories:{},limitations:[],rubric:{status:'supplement_unparsed'}}}),freezeMaterials:()=>({success:true,submission:{relative_path:'material-submissions/a'}})});
  const app=appFor(d,f);await app.start();await app.navigate('#/new');await settle();const doc=d.window.document;
  fill(doc,'source_session','s');doc.querySelector('[name="source_session"]').dispatchEvent(new d.window.Event('change',{bubbles:true}));await settle();
  const box=doc.querySelector('[data-material-turn]');box.checked=true;box.dispatchEvent(new d.window.Event('change',{bubbles:true}));
  fill(doc,'rubric_input','客户经理评价准则');doc.querySelector('[data-action="check-materials"]').click();await settle();
  const check=f.calls.find(([name])=>name==='checkMaterials'); assert.equal(Buffer.from(check[3][0].content_base64,'base64').toString(),'客户经理评价准则');
  doc.querySelector('[data-action="freeze-materials"]').click();await settle();assert.deepEqual(f.calls.find(([name])=>name==='freezeMaterials')[4],check[3]);
  app.destroy();d.window.close();
});

test('task rubric takes priority and a previously supplied standard remains frozen as additional evidence', async () => {
  const d=dom(); const rubric={schema_version:'workswarm.task-rubric.v1',rubric_id:'task',revision:'1',dimensions:[{id:'d',name:'任务准则',max_score:10}],major_error_rules:['错误']};
  const f=apiFixture({taskSources:()=>({success:true,sessions:[{session_id:'s',title:'任务'}]}),taskTurns:()=>({success:true,turns:[{request_id:'r',prompt:'任务'}]}),checkMaterials:()=>({success:true,inspection:{digest:'d',categories:{},limitations:[],rubric:{status:'found',format:'json',value:rubric,source:{request_id:'r'}}}}),freezeMaterials:()=>({success:true,submission:{relative_path:'material-submissions/a'}})});
  const app=appFor(d,f);await app.start();await app.navigate('#/new');await settle();const doc=d.window.document;
  fill(doc,'source_session','s');doc.querySelector('[name="source_session"]').dispatchEvent(new d.window.Event('change',{bubbles:true}));await settle();
  const box=doc.querySelector('[data-material-turn]');box.checked=true;box.dispatchEvent(new d.window.Event('change',{bubbles:true}));
  fill(doc,'rubric_input','手动补充的资料');doc.querySelector('[data-action="check-materials"]').click();await settle();
  assert.equal(JSON.parse(doc.querySelector('[name="rubric_input"]').value).rubric_id,'task');
  const checked=f.calls.find(([name])=>name==='checkMaterials')[3];
  doc.querySelector('[data-action="freeze-materials"]').click();await settle();assert.deepEqual(f.calls.find(([name])=>name==='freezeMaterials')[4],checked);
  app.destroy();d.window.close();
});

test('unverified final or incomplete terminal evidence cannot enable export', async () => {
  for (const selection of [
    {status:'missing',selected_ref:'candidate',accepted:true,reason_codes:[]},
    {status:'recorded',selected_ref:'candidate',accepted:true,reason_codes:[],export_event_complete:false},
    {status:'conflict',selected_ref:'candidate',accepted:true,reason_codes:[],export_event_complete:true},
    {status:'recorded',selected_ref:'candidate',accepted:false,reason_codes:['MAJOR_ERROR'],export_event_complete:true},
  ]) {
    const d=dom('#/run/r1');const f=apiFixture({run:()=>({success:true,run_id:'r1',calls:[],missing:[],versions:[{version_ref:'candidate',label:'candidate',total:80,valid:true,major_error:'none'}],checks:Object.fromEntries(['executions_complete','conditions_comparable','scope_valid','source_unchanged','output_valid','evidence_complete'].map(x=>[x,true])),selection})});
    const app=appFor(d,f);await app.start();
    assert.equal(d.window.document.querySelector('[data-action="export"]').disabled,true,JSON.stringify(selection));
    assert.equal(f.calls.filter(([name])=>name==='exportCandidate').length,0);
    app.destroy();d.window.close();
  }
});

test('final-only retained baseline is shown as unconfirmed without claiming an event', async () => {
  const d=dom('#/run/r1');const f=apiFixture({run:()=>({success:true,run_id:'r1',calls:[],missing:[],versions:[{version_ref:'base',label:'baseline',total:70}],checks:{},selection:{status:'missing',selected_ref:'base',accepted:false,reason_codes:['PATCH_INVALID'],source_refs:[],export_event_complete:false}})});
  const app=appFor(d,f);await app.start();const doc=d.window.document;
  assert.match(doc.body.textContent,/最终记录含版本，选择事件未确认/);
  assert.match(doc.body.textContent,/selected_ref：base/);
  assert.equal(doc.querySelector('[data-version="base"]').dataset.selected,'false');
  assert.equal(doc.querySelector('[data-action="export"]').disabled,true);
  app.destroy();d.window.close();
});

test('patch-invalid final preserves baseline and explicitly lacks selection event', async () => {
  const d=dom('#/run/r1');const f=apiFixture({run:()=>({success:true,run_id:'r1',calls:[],missing:[],versions:[{version_ref:'base',label:'baseline',total:70}],checks:{},selection:{status:'final_only',selected_ref:'base',accepted:false,reason_codes:['PATCH_INVALID'],source_refs:[],export_event_complete:false}})});
  const app=appFor(d,f);await app.start();const doc=d.window.document;
  assert.match(doc.body.textContent,/保留基线/);assert.match(doc.body.textContent,/未产生选择事件/);
  assert.doesNotMatch(doc.querySelector('[data-version="base"]').textContent,/真实选中/);
  assert.equal(doc.querySelector('[data-action="export"]').disabled,true);
  app.destroy();d.window.close();
});

test('candidate export button identifies preliminary checks and rejects unknown checks', async () => {
  const checks=Object.fromEntries(['executions_complete','conditions_comparable','scope_valid','source_unchanged','output_valid','evidence_complete'].map(x=>[x,true]));
  for (const extra of [false,true]) {
    const d=dom('#/run/r1');const f=apiFixture({run:()=>({success:true,run_id:'r1',calls:[],missing:[],versions:[{version_ref:'candidate',label:'candidate',valid:true,major_error:'none'}],checks:{...checks,...(extra?{future_check:true}:{})},selection:{status:'recorded',selected_ref:'candidate',accepted:true,reason_codes:[],export_event_complete:true}})});
    const app=appFor(d,f);await app.start();const doc=d.window.document;
    assert.equal(doc.querySelector('[data-action="export"]').disabled,extra);
    assert.match(doc.body.textContent,/仅代表初步条件/);assert.match(doc.body.textContent,/导出时.*完整核验/);
    app.destroy();d.window.close();
  }
});

test('export action explicitly says check before export', async () => {
  const d=dom('#/run/r1');const f=apiFixture();const app=appFor(d,f);await app.start();
  assert.equal(d.window.document.querySelector('[data-action="export"]').textContent,'检查并导出选中候选');
  app.destroy();d.window.close();
});

test('condition wait fails explicitly within configured timeout', async () => {
  await assert.rejects(waitUntil(() => false, 'never-ready fixture', 30), /Timed out waiting for never-ready fixture \(30 ms\)/);
});

test('invalid rubric explains that no model started', async () => {
  const d=dom('#/run/r1');
  const f=apiFixture({run:()=>({success:true,run_id:'r1',status:'failed',outcome:'invalid',failure:{reason:'rubric_invalid',native_started:false},calls:[],versions:[],checks:{},selection:{status:'missing'},missing:[]}),events:()=>({success:true,events:[{seq:1,type:'run.failed'}],has_more:false})});
  const app=appFor(d,f);await app.start();await settle();
  assert.match(d.window.document.body.textContent,/评价标准无效.*模型未启动/);
  assert.doesNotMatch(d.window.document.body.textContent,/调用进程退出尚未确认/);
  app.destroy();d.window.close();
});

test('judge input preparation failure explains no judge model started', async () => {
  const d=dom('#/run/r1');
  const f=apiFixture({run:()=>({success:true,run_id:'r1',status:'failed',outcome:'inconclusive',failure:{role:'judge',stage:'verification',reason:'judge_input_preparation_failed',native_started:false},calls:[],versions:[],checks:{},selection:{status:'missing'},missing:[]}),events:()=>({success:true,events:[{seq:1,type:'run.failed'}],has_more:false})});
  const app=appFor(d,f);await app.start();await settle();
  assert.match(d.window.document.body.textContent,/评分材料准备失败，评分模型未启动/);
  assert.doesNotMatch(d.window.document.body.textContent,/调用进程已退出|调用进程退出尚未确认/);
  app.destroy();d.window.close();
});
