// Controlled browser-only fixture. Never included in dist; never invokes a model.
import http from 'node:http';
import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { resolve, extname } from 'node:path';
import { fileURLToPath } from 'node:url';
const dist=fileURLToPath(new URL('../dist/',import.meta.url));
const report='<h1>Controlled report</h1><p>Sandbox preview.</p>';
const server=http.createServer((req,res)=>{
  const path=resolve(dist,'.'+new URL(req.url,'http://localhost').pathname);
  if(!path.startsWith(dist)){res.writeHead(403).end();return;}
  try{const body=readFileSync(path.endsWith('/')?path+'index.html':path);res.setHeader('Content-Type',({'.js':'text/javascript','.css':'text/css','.html':'text/html','.woff2':'font/woff2'})[extname(path)]||'application/octet-stream');res.end(body);}catch{res.writeHead(404).end();}
});
let created=false;
const sample={success:true,run_id:'fixture_r1',status:'completed',task:{name:'[受控测试] 报告',output:{kind:'html'}},actual_stages:['baseline','optimization','verification','selection'],progress:{calls_started:5,calls_completed:5},config:{model_refs:{target:'fixture',optimizer:'fixture',judge:'fixture'},algorithm_params:{max_attempts:1,candidate_limit:1},verification:{executions_per_version:1,judgments_per_version:1}},calls:[{call_id:'fixture_target',role:'target',status:'completed'}],versions:[{version_ref:'fixture_baseline',label:'baseline',total:50,valid:true,major_error:'none',dimensions:[{name:'证据',score:5,max_score:10}]},{version_ref:'fixture_candidate',label:'candidate',total:60,valid:true,major_error:'none',dimensions:[{name:'证据',score:6,max_score:10}]}],checks:{executions_complete:true,conditions_comparable:true,scope_valid:true,source_unchanged:true,output_valid:true,evidence_complete:true},comparison:{baseline_total:50,candidate_total:60,delta:10},selection:{status:'recorded',selected_ref:'fixture_candidate',local_loaded:null,reason_codes:[]},missing:[],limitations:['受控浏览器测试数据，非真实模型验收']};
function dispatch(frame){
 if(frame.method==='plugin.flash_rsi_lab.meta')return {success:true,plugin:'flash-rsi-lab',readiness:{ready:true,missing:[]}};
 const {path,body,query}=frame.params;
 if(path==='/api/bootstrap')return {success:true,readiness:{ready:true,missing:[]},capabilities:{terminate:true,docker:false},catalog:{models:{fixture:{label:'[受控测试] 模型引用'}},execution_profiles:[],algorithms:{flashrsi_task_patch_v1:{available:true}}}};
 if(path==='/api/runs')return {success:true,runs:[{run_id:'fixture_r1',name:'[受控测试] 报告',status:'completed',engine:'FlashRSI',algorithm:'flashrsi_task_patch_v1',selected_ref:'fixture_candidate'}],has_more:false};
 if(path==='/api/run')return sample;
 if(path==='/api/events')return {success:true,events:query.after_seq?[]:[{seq:1,type:'run.completed',stage:'selection',artifact_refs:['fixture_report']}],has_more:false};
 if(path==='/api/call-record')return {success:true,record:{call_id:'fixture_target',role:'target',output:'Controlled native response',artifact_refs:['fixture_report']}};
 if(path==='/api/artifact')return {success:true,artifact_id:query.artifact_id,media_type:'text/html',encoding:'text',content:report,total_bytes:Buffer.byteLength(report),next_offset:Buffer.byteLength(report)};
 if(path==='/api/experiment'&&body.action==='preview')return {success:true,preview:{valid:true,draft_id:'fixture_draft',revision:'fixture_revision',effective_config:body,field_sources:{},digests:{}}};
 if(path==='/api/experiment'&&body.action==='create'){created=true;return {success:true,created:{run_id:'fixture_r2',status:'created',plan_digest:'fixture_sha'}};}
 return {success:false,code:'FIXTURE_ONLY',error:'受控测试网关未提供此操作'};
}
server.on('upgrade',(req,socket)=>{
 if(req.url!=='/ws'){socket.destroy();return;}
 const accept=createHash('sha1').update(req.headers['sec-websocket-key']+'258EAFA5-E914-47DA-95CA-C5AB0DC85B11').digest('base64');
 socket.write('HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: '+accept+'\r\n\r\n');
 let buffered=Buffer.alloc(0);
 socket.on('data',chunk=>{buffered=Buffer.concat([buffered,chunk]);while(buffered.length>=6){const opcode=buffered[0]&15;let size=buffered[1]&127,offset=2;if(size===126){if(buffered.length<8)return;size=buffered.readUInt16BE(2);offset=4;}if(size===127){socket.destroy();return;}const mask=buffered.subarray(offset,offset+4);offset+=4;if(buffered.length<offset+size)return;const body=Buffer.from(buffered.subarray(offset,offset+size));buffered=buffered.subarray(offset+size);if(opcode===8){socket.end();return;}for(let i=0;i<body.length;i++)body[i]^=mask[i%4];if(opcode!==1)continue;try{const frame=JSON.parse(body.toString());const payload=Buffer.from(JSON.stringify({type:'res',id:frame.id,ok:true,payload:dispatch(frame)}));let head;if(payload.length<126)head=Buffer.from([0x81,payload.length]);else{head=Buffer.alloc(4);head[0]=0x81;head[1]=126;head.writeUInt16BE(payload.length,2);}socket.write(Buffer.concat([head,payload]));}catch(error){socket.destroy();}}});
 socket.on('error',()=>{});
});
server.listen(0,'127.0.0.1',()=>console.log(`Controlled fixture only: http://127.0.0.1:${server.address().port}/index.html`));
