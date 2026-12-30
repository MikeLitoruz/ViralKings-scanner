import fs from 'node:fs';
import {popularity} from '../../core/scoring.mjs';
import {gzipSync,gunzipSync} from 'node:zlib';
import net from 'node:net';
import {fileURLToPath} from 'node:url';
import {createInterface} from 'node:readline';
import {once} from 'node:events';

import {readSources} from '../../core/sources.mjs';
import {atomicWriteJson} from '../../core/state-io.mjs';
import {review} from '../../core/visual.mjs';
import {reverse,connect,legacy,sessionAvailable,saveVideo,health,intake,translate,enrich} from './shared.mjs';
import {scan} from './scan.mjs';
import {mobileLink,receiveMobile} from './mobile.mjs';
import {scanX} from '../x/scan.mjs';


const file=name=>fileURLToPath(new URL('../../data/'+name,import.meta.url));
const snapshot=file('current.json');
const input=createInterface({input:process.stdin,crlfDelay:Infinity});
const iterator=input[Symbol.asyncIterator]();
const emit=event=>process.stdout.write(JSON.stringify(event).replace(/[\u0080-\uffff]/g,c=>
  '\\u'+c.charCodeAt(0).toString(16).padStart(4,'0'))+'\n');
const read=async()=>JSON.parse((await iterator.next()).value);
const current=()=>fs.existsSync(snapshot)?JSON.parse(fs.readFileSync(snapshot,'utf8')):
  {version:1,reports:[],rows:[],checkpoints:{}};
const history=()=>fs.readdirSync(file('.')).filter(n=>/^run-\d{13}\.json\.gz$/.test(n))
  .map(n=>Number(n.slice(4,17))).filter(t=>t>Date.now()-30*86400000).sort((a,b)=>b-a);
function archive(old){
  if(!old.rows.length||!Number.isSafeInteger(old.startedAt))return;
  const target=file('run-'+old.startedAt+'.json.gz');
  if(!fs.existsSync(target)){
    const tmp=target+'.'+process.pid+'.tmp';
    fs.writeFileSync(tmp,gzipSync(JSON.stringify(old),{level:2}),{flag:'wx',flush:true});
    fs.renameSync(tmp,target);
  }
  for(const name of fs.readdirSync(file('.')))if(/^run-\d{13}\.json\.gz$/.test(name)&&
      Number(name.slice(4,17))<=Date.now()-30*86400000)fs.unlinkSync(file(name));
}
let client,lock;
async function releaseClient(){
  if(!client)return;
  const closing=client;
  client=null;
  let timer;
  try{
    await Promise.race([closing.destroy().catch(()=>{}),new Promise(resolve=>{timer=setTimeout(resolve,5000);})]);
  }finally{clearTimeout(timer);}
}
const decisions=file('feedback.json');
const feedback=()=>fs.existsSync(decisions)?JSON.parse(fs.readFileSync(decisions,'utf8')):{};
async function present(result){
  const marks=feedback();
  const {rows,checkpoints,...summary}=result;
  emit({type:'summary',summary:{...summary,history:history()},total:rows.length,saved:sessionAvailable(),health:{...await health(),mobileLink:mobileLink()}});
  for(const row of enrich(popularity(summary.legacy?rows.map(r=>({...r,MetricsStale:true})):rows))){
    row.Decision=marks[row.PhysicalVideoKey]||'';
    if(!emit({type:'row',row}))await once(process.stdout,'drain');
  }
}
async function run(){
  const req=await read();
  const selected=()=>{
    if(req.archive==null)return fs.existsSync(snapshot)?current():legacy();
    if(!history().includes(req.archive))throw Error('selection');
    const data=JSON.parse(gunzipSync(fs.readFileSync(file('run-'+req.archive+'.json.gz'))));
    if(data.startedAt!==req.archive)throw Error('selection');
    return {...data,archive:req.archive};
  };
  if(req.action==='current')return present(selected());
  if(req.action==='health')return emit({type:'health',health:{...await health(),mobileLink:mobileLink()}});
  if(!['dialogs','feedback','scan','save','translate','intake','reverse','review'].includes(req.action))throw Error('setup');
  lock=net.createServer(socket=>socket.destroy());
  const brave=req.action==='intake'&&req.kind==='brave';
  const scope=brave?'brave':req.action==='feedback'?'feedback':req.action==='intake'&&req.kind==='local'?'folder':req.action==='translate'?'translation':'session';
  lock.listen('\\\\.\\pipe\\ViralScannerXTelegram_'+scope);
  try{await once(lock,'listening');}catch{throw Error('busy');}
  if(req.action==='dialogs'){
    client=await connect();
    for await(const d of client.iterDialogs({})){
      if(d.entity?.className==='Channel'&&!d.entity.username&&/^\d+$/.test(String(d.entity.id)))
        emit({type:'dialog',id:'c/'+d.entity.id,name:d.title||d.name||'Channel'});
    }
    return;
  }
  if(req.action==='intake'&&req.kind==='mobile'){
    client=await connect();
    return receiveMobile(client,iterator,emit,req.link);
  }
  if(brave){
    const {braveIntake}=await import('../brave/intake.mjs');
    return braveIntake(iterator,emit,req.destination);
  }
  if(req.action==='intake')return intake(req.kind,iterator,emit);
  if(req.action==='feedback'){
    if(!['relevant','irrelevant',''].includes(req.decision)||!req.key||
       !selected().rows.some(row=>row.PhysicalVideoKey===req.key))throw Error('selection');
    const marks=feedback();
    if(req.decision)marks[req.key]=req.decision;
    else delete marks[req.key];
    atomicWriteJson(decisions,marks);
    return emit({type:'marked',key:req.key,decision:req.decision});
  }
  if(req.action==='reverse')return reverse(selected().rows.find(row=>row.PhysicalVideoKey===req.key),emit,req.folder);
  if(req.action==='review'){
    const result=selected();
    await review(result.rows,emit);
    return present(result);
  }
  if(req.action==='save'){
    const row=selected().rows.find(row=>row.PhysicalVideoKey===req.key);
    const result=await saveVideo(row,req.code,req.name);
    emit({type:'saved',path:result?.path||result?.destination||''});
    return;
  }
  if(req.action==='translate'){
    const result=selected();
    const targets=Object.hasOwn(req,'key')?result.rows.filter(r=>r.PhysicalVideoKey===req.key):result.rows;
    if(!targets.length)throw Error('selection');
    result.translationFailures=await translate(targets,emit);
    return present(result);
  }
  const config=readSources();
  if(config.revision!==req.revision)throw Error('conflict');
  const previous=selected(),startedAt=Date.now();
  const telegram=req.telegram===true&&config.telegram.length>0;
  const x=req.x===true&&config.x.length>0;
  if(!telegram&&!x)throw Error('setup');
  const previousFor=platform=>previous.rows.filter(r=>r.Platform===platform);
  const oldTelegram={rows:previousFor('Telegram'),checkpoints:previous.checkpoints||{}};
  async function telegramJob(){
    let failures;
    try{
      client=await connect();
      return await scan(client,config.telegram,req.hours,oldTelegram,e=>{
        if(e.type==='failures')failures=e.reports;
        else emit(e);
      },startedAt);
    }catch(error){
      return {failed:true,reports:failures||config.telegram.map(source=>({source,count:0,read:0,
        complete:false,reason:error.message==='session'?'Session missing':'Telegram unavailable'}))};
    }finally{
      await releaseClient();
    }
  }
  const [tg,network]=await Promise.all([
    telegram?telegramJob():null,
    x?scanX(config.x,startedAt,previous.rows,emit).catch(()=>({failed:true,reports:config.x.map(name=>({
      source:'X @'+name,count:0,read:0,complete:false,reason:'X unavailable'}))})):null
  ]);
  const result={version:2,startedAt,hours:req.hours,xHours:24,checkpoints:tg?.checkpoints||oldTelegram.checkpoints,
    rows:[],reports:[],sources:{},xRequests:network?.httpRequests||0};
  for(const [name,part] of [['Telegram',tg],['X',network]]){
    const reports=part?.reports||[];
    const fresh=part&&!part.failed&&(reports.some(r=>r.complete)||part.rows.some(r=>!r.MetricsStale));
    const status=!part?'skipped':fresh?'updated':'failed';
    result.sources[name]={status,startedAt:fresh?startedAt:previous.sources?.[name]?.startedAt??previous.startedAt};
    result.reports.push(...reports.map(r=>({...r,platform:name})));
    const batch=fresh?part.rows:previousFor(name).map(row=>({...row,MetricsStale:true}));
    for(const row of batch)result.rows.push(row);
  }
  result.allFailed=!Object.values(result.sources).some(s=>s.status==='updated');
  if(fs.existsSync(snapshot))archive(previous);
  atomicWriteJson(snapshot,result);
  const freshRows=result.rows.filter(row=>!row.MetricsStale);
  if(freshRows.length)try{await review(freshRows,emit);}catch{result.reviewFailed=true;}
  if(req.translate===true&&freshRows.length){
    try{result.translationFailures=await translate(freshRows,emit);}
    catch{result.translationFailures=1;}
  }
  if(req.summaryOnly===true){
    emit({type:'complete',outcome:Object.entries(result.sources).map(([platform,s])=>({
      platform,status:s.status,complete:result.reports.filter(r=>r.platform===platform&&r.complete).length,
      videos:result.rows.filter(r=>r.Platform===platform&&!r.MetricsStale).length}))});
    return;
  }
  await present(result);
}
const known=new Set(['mobileOwner','mobileLink','mobileMarker','mobileState','folder','conflict','session','setup','selection','review','filename','asset','exists','translation','busy','receiver','allFailed']);
let exit=0;
try{await run();}
catch(error){exit=1;emit({type:'error',reason:known.has(error.message)?error.message:'unavailable'});}
finally{
  input.close();
  await releaseClient();
  if(lock?.listening)lock.close();
  process.stdout.write('',()=>process.exit(exit));
}
