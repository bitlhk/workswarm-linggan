import test from 'node:test';
import assert from 'node:assert/strict';
import { JSDOM } from 'jsdom';
import { createLabApp } from '../src/index.js';
import { collectHistoricalDraft } from '../src/flashLabForm.js';

const tick=()=>new Promise(resolve=>setTimeout(resolve,10));
async function fixture(environment) {
  const d=new JSDOM('<div id="flash-rsi-lab"></div>',{url:'http://localhost/#/new'});
  const calls=[];
  const response={success:true,catalog:{models:{local:{label:'本机模型'}},algorithms:{flashrsi_task_patch_v1:{available:true}}},defaults:{},capabilities:{},readiness:{ready:true,missing:[]}};
  const api={bootstrap:async()=>response,meta:async()=>({success:true}),taskSources:async()=>({success:true,sessions:[{session_id:'s',title:'原任务'}]}),taskTurns:async()=>({success:true,turns:[{request_id:'r',prompt:'原始任务'}]}),checkMaterials:async()=>({success:true,inspection:{digest:'sha',categories:{},limitations:[]}}),freezeMaterials:async()=>({success:true,submission:{submission_id:'material_test'}}),preview:async(body)=>{calls.push(body);return {success:true,preview:{valid:true,draft_id:'d',revision:'rev',baseline_strategy:'fresh_pair',execution_environment:environment,environment_equivalence:{verified:false,missing:['旧环境未采集']}}};}};
  const app=createLabApp({window:d.window,root:d.window.document.querySelector('#flash-rsi-lab'),api,pollDelay:100000});
  await app.start();await app.navigate('#/new');await tick();
  const doc=d.window.document;
  const session=doc.querySelector('[name=source_session]');session.value='s';session.dispatchEvent(new d.window.Event('change',{bubbles:true}));await tick();
  const box=doc.querySelector('[data-material-turn]');box.checked=true;box.dispatchEvent(new d.window.Event('change',{bubbles:true}));
  doc.querySelector('[data-action=check-materials]').click();await tick();doc.querySelector('[data-action=freeze-materials]').click();await tick();
  for(const role of ['target','optimizer','judge'])doc.querySelector(`[name=model_${role}]`).value='local';
  return {d,doc,app,calls};
}

test('imported task explicitly requests a new baseline and candidate batch',async()=>{
  const f=await fixture({ready:true,missing:[]});
  try{
    const request=collectHistoricalDraft(f.doc.querySelector('form'),'material_test');
    assert.equal(request.baseline_strategy,'fresh_pair');
    assert.equal(request.baseline_input,undefined);
    assert.equal(request.task_input,undefined);
    assert.match(f.doc.body.textContent,/原报告.*参考/);
  }finally{f.app.destroy();f.d.window.close();}
});

test('fresh pair creation uses new environment readiness rather than missing old snapshot',async()=>{
  const f=await fixture({ready:true,missing:[]});
  try{
    f.doc.querySelector('[data-action=preview]').click();await tick();
    assert.equal(f.doc.querySelector('[data-action=create]').disabled,false);
    assert.match(f.doc.querySelector('.lab-preview').textContent,/同批次/);
  }finally{f.app.destroy();f.d.window.close();}
});

for(const environment of [{ready:false,missing:['连接器恢复暂不支持']},{ready:true,missing:['配置缺失']},{ready:true},undefined]){
  test(`fresh pair remains blocked for incomplete environment ${JSON.stringify(environment)}`,async()=>{
    const f=await fixture(environment);
    try{
      f.doc.querySelector('[data-action=preview]').click();await tick();
      assert.equal(f.doc.querySelector('[data-action=create]').disabled,true);
    }finally{f.app.destroy();f.d.window.close();}
  });
}

test('run detail labels the old report as reference rather than executed baseline',async()=>{
  const d=new JSDOM('<div id="flash-rsi-lab"></div>',{url:'http://localhost/#/'});
  const api={bootstrap:async()=>({success:true,catalog:{},defaults:{},capabilities:{},readiness:{ready:true,missing:[]}}),
    runs:async()=>({success:true,runs:[]}),
    run:async()=>({success:true,run_id:'r',status:'created',baseline_strategy:'fresh_pair',reference_report_sha256:'a'.repeat(64),config:{},calls:[],versions:[],checks:{},selection:{status:'missing'},missing:[]}),
    events:async()=>({success:true,events:[],has_more:false})};
  const app=createLabApp({window:d.window,root:d.window.document.querySelector('#flash-rsi-lab'),api,pollDelay:100000});
  try{
    await app.start();await app.navigate('#/run/r');await tick();
    assert.match(d.window.document.querySelector('[data-detail]').textContent,/同批次.*原报告仅供参考/);
    assert.match(d.window.document.querySelector('[data-detail]').textContent,/a{64}/);
  }finally{app.destroy();d.window.close();}
});
