import os from 'node:os';
import {lookup} from '../../core/visual.mjs';
// Keep the installed Telegram app as the only session, export and intake owner.
import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath,pathToFileURL} from 'node:url';
import {spawn,execFileSync} from 'node:child_process';
import {createInterface} from 'node:readline';
import {once} from 'node:events';
import {readSources} from '../../core/sources.mjs';

export const root=fileURLToPath(new URL('../../',import.meta.url));
const owner=path.resolve(root,'../Viral-Scanner-Telegram');
const data=name=>path.join(owner,'data',name);
const moduleOf=name=>import(pathToFileURL(path.join(owner,name+'.mjs')).href);
const exists=file=>fs.existsSync(file);
function json(file,fallback){
  try{return JSON.parse(fs.readFileSync(file,'utf8'));}catch{return fallback;}
}
export const sessionAvailable=()=>exists(data('telegram-auth.dat'))&&exists(path.join(owner,'telegram-auth.mjs'));
export async function connect(){
  if(!sessionAvailable())throw Error('session');
  const {connectTelegram}=await moduleOf('telegram-auth');
  const {client}=await connectTelegram(owner);
  client.setLogLevel('none');
  return client;
}
export function legacy(){
  const allowed=new Set(readSources().telegram);
  const rows=json(data('last-run-results.json'),[]).filter(r=>r.Platform==='Telegram'&&
    r.TelegramSourceType==='public'&&allowed.has(String(r.TelegramUsername||'').toLowerCase().replace(/^@/,'')));
  const summary=json(data('summary-last.json'),{});
  return {legacy:true,startedAt:Date.parse(summary.startedAt||summary.generatedAt)||null,
    reports:[],rows,checkpoints:{},plans:summary.searchPlans,successful:summary.successfulPlans,failed:summary.failedPlans};
}
// Keep long captions compatible with the existing translator's 800-unit limit.
function parts(title){
  const out=[];
  while(title.length>800){
    const space=title.slice(0,800).lastIndexOf(' ');
    const end=space>=400?space:/[\uD800-\uDBFF]/.test(title[799])?799:800;
    out.push(title.slice(0,end).trim());title=title.slice(end).trim();
  }
  if(title)out.push(title);
  return out;
}
export function enrich(rows){
  const xCache=json(path.join(root,'../Viral-Scanner-X-Test/data/title-translations.json'),{}).translations||{};
  const translations={...json(data('title-translations.json'),{}).translations,
    ...json(path.join(root,'data/title-translations.json'),{}).translations};
  const lookupLabel=lookup();
  return rows.map(row=>{
    const title=String(row.Title||'').trim();
    let english=Object.hasOwn(translations,title)?translations[title]:row.Platform==='X'&&Object.hasOwn(xCache,title)?xCache[title]:'';
    if(!english&&title.length>800){
      const chunks=parts(title);
      if(chunks.every(c=>Object.hasOwn(translations,c))){
        english=chunks.every(c=>translations[c]===c)?title:chunks.map(c=>translations[c]).join(' ');
      }
    }
    const label=lookupLabel(row);
    return {...row,VisualLabel:label,TranslationCached:!!english,English:typeof english==='string'&&english.trim()!==title?english:'',
      HiddenByReview:['studio','press','bulletin','interview'].includes(label)};
  });
}
export async function translate(rows,emit){
  if(!exists(path.join(root,'translation-runtime/node_modules/google-translate-api-x/index.cjs')))throw Error('translation');
  const {translateBatch}=await moduleOf('title-translator');
  const seen=new Set(),titles=[];
  for(const row of enrich(rows)){
    if(row.Platform!=='X'&&(!row.TelegramUsername||row.TelegramSourceType==='private'||row.TelegramSourceKey?.startsWith('c/')))continue;
    const title=String(row.Title||'').trim();
    if(!title||row.TranslationCached||seen.has(title)||title==='Telegram video')continue;
    for(const part of parts(title))if(!seen.has(part)){seen.add(part);titles.push(part);}
  }
  let failures=0;
  for(let i=0;i<titles.length;i+=10){
    emit({type:'translating',done:i,total:titles.length});
    const result=await translateBatch(root,titles.slice(i,i+10));
    failures+=result.unavailable.length;
    if(result.unavailable.length===10)break;
  }
  return failures;
}
export async function locations(overrides=readSources().paths,validate=false){
  const {videoFolders,existingOutputFolder}=await moduleOf('watchfolder-save');
  const {pipelineSettings,validatePipelineSettings}=await moduleOf('telegram-inbox-contract');
  const settings=pipelineSettings(),base=videoFolders();
  const defaults={inbox:base.inbox,received:base.received,reverse:path.join(base.hub,'Reverse'),
    x:path.join(base.hub,'X'),telegram:path.join(base.hub,'telegram'),...settings.output_folders};
  const paths={...defaults,...overrides};
  const key=p=>path.resolve(p).toLowerCase();
  const within=(a,b)=>a===b||a.startsWith(b+path.sep);
  for(const [id,p] of Object.entries(paths)){
    if(!Object.hasOwn(overrides,id))continue;
    if(!exists(p)){if(validate)throw Error('folder');continue;}
    if(!fs.lstatSync(p).isDirectory()||fs.lstatSync(p).isSymbolicLink())throw Error('folder');
    paths[id]=fs.realpathSync.native(p);
    if(key(paths[id])===key(path.parse(p).root))throw Error('folder');
    if(id!=='inbox')existingOutputFolder(paths[id]);
    else if([os.homedir(),os.tmpdir(),base.hub,root,owner].some(d=>within(key(d),key(paths[id])))||
      [root,owner,path.join(base.hub,'Sources')].some(d=>within(key(paths[id]),key(d))))throw Error('folder');
  }
  for(const [id,p] of Object.entries(paths))if(id!=='inbox'&&
    (within(key(p),key(paths.inbox))||within(key(paths.inbox),key(p))))throw Error('overlap');
  // A direct reverse match may intentionally go to a numbered watch folder.
  const routes=['1','2','3'];
  if(new Set(routes.map(id=>key(paths[id]))).size!==3)throw Error('routes');
  const outputs=Object.entries(paths).filter(([id])=>id!=='reverse');
  if(new Set(outputs.map(([,p])=>key(p))).size!==outputs.length)throw Error('folder');
  const reverseRoute=routes.find(id=>key(paths[id])===key(paths.reverse))||null;
  const config=validatePipelineSettings({...settings,output_folders:{1:paths[1],2:paths[2],3:paths[3]}});
  return {paths,defaults,config,reverseRoute};
}
export async function health(){
  const info={session:sessionAvailable(),translation:exists(path.join(root,'translation-runtime/node_modules/google-translate-api-x/index.cjs')),
    receiver:exists(path.join(owner,'telegram-inbox.mjs')),routes:[],jobs:{},node:process.version};
  try{
    const {pipelineSettings}=await moduleOf('telegram-inbox-contract');
    const {outputFolderForCode,videoFolders}=await moduleOf('watchfolder-save');
    const {paths,defaults,config:settings,reverseRoute}=await locations();
    info.reverseRoute=reverseRoute;
    info.paths=paths;info.defaults=defaults;
    info.finder=exists(path.join(settings.finder_folder,'main.py'))&&exists(path.join(settings.finder_folder,'.venv/Scripts/python.exe'));
    info.reverse=!!settings.reverse_group;
    info.inbox=paths.inbox;
    info.routes=['1','2','3'].map((code,index)=>{
      let ready=false;
      try{ready=!!outputFolderForCode(code,settings.output_folders);}catch{}
      return {code,name:['Telegram','YouTube','YouTube + Telegram'][index],folder:settings.output_folders[code],ready};
    });
    for(const [code,folder] of Object.entries(paths))if(code.startsWith('extra'))
      info.routes.push({code,folder,name:path.basename(folder),ready:exists(folder)});
    const jobs=data('telegram-inbox/jobs');
    for(const f of exists(jobs)?fs.readdirSync(jobs):[]){
      if(!/^[a-f0-9]{64}\.json$/.test(f))continue;
      const state=json(path.join(jobs,f),{})?.state||'Unknown';
      info.jobs[state]=(info.jobs[state]||0)+1;
    }
  }catch{info.configError=true;}
  return info;
}
export async function saveVideo(row,code,name,expected){
  if(!row)throw Error('selection');
  if(name!=null){
    const tools=await moduleOf('telegram-video-export');
    try{tools.namedOutputPath(root,name);}catch{throw Error('filename');}
    row={...row,SaveAsName:name};
  }
  const {paths}=await locations();
  if(expected&&paths[code]!==expected)throw Error('folder');
  const delivery=await moduleOf('watchfolder-save');
  const destination=code==='local'?null:delivery.existingOutputFolder(/^(?:[123]|extra\d+)$/.test(code)?paths[code]:null);
  const local=paths[row.Platform.toLowerCase()];
  if(readSources().paths[row.Platform.toLowerCase()]&&!exists(local))throw Error('folder');
  if(row?.Platform==='X'){
    const {downloadX}=await import('../x/download.mjs');
    return downloadX(row,code,await moduleOf('telegram-video-export'),delivery,local,destination);
  }
  if(!row||row.Platform!=='Telegram'||!row.TelegramMessageId||!row.TelegramChannelId)throw Error('selection');
  const {downloadRow}=await moduleOf('telegram-auth');
  const [presented]=enrich([row]);
  row={...row,TitleEnglish:presented.English||''};
  if(code==='local')return downloadRow(owner,row,{outputDir:local});
  const {deliverExport,outputFolderForCode}=await moduleOf('watchfolder-save');
  const folder=destination;
  const id=String(row.TelegramChannelId).replace(/^-100(?=\d)/,'');
  return deliverExport(row,folder,['telegram',id,Number(row.TelegramMessageId)],
    working=>downloadRow(owner,{...row,SaveAsName:'verified-export'},{outputDir:working}));
}
function localBusy(){
  // The legacy local folder reader has no receiver lock. Fail closed if its owner cannot be checked.
  const query="$ErrorActionPreference='Stop'; @(Get-CimInstance Win32_Process | Where-Object {($_.Name -eq 'node.exe' -and $_.CommandLine -match 'local-inbox\\.mjs') -or ($_.Name -eq 'Viral Scanner.exe' -and $_.ExecutablePath -like '*\\Viral-Scanner-Telegram\\*')}).Count";
  try{return execFileSync('powershell.exe',['-NoProfile','-NonInteractive','-Command',query],{windowsHide:true,encoding:'utf8',timeout:8000}).trim()!=='0';}catch{return true;}
}
export async function intake(kind,signals,emit){
  const local=kind==='local';
  if(local&&localBusy())throw Error('busy');
  const {paths}=await locations(readSources().paths,true);
  if(!local&&!exists(paths.inbox))throw Error('folder');
  const child=spawn(process.execPath,['--import',pathToFileURL(path.join(root,'platforms/telegram/intake-bindings.mjs')).href,path.join(owner,local?'local-inbox.mjs':'telegram-inbox.mjs'),'watch'],
    {cwd:owner,stdio:['pipe','pipe','ignore'],windowsHide:true});
  const done=once(child,'close');
  child.stdin.on('error',()=>{});
  let stopping=false;
  const close=()=>{stopping=true;child.stdin.end();};
  signals.next().then(close,close);
  const reader=createInterface({input:child.stdout});
  reader.on('line',line=>{
    try{
      const data=JSON.parse(line);
      const phase=local?data.type:data.phase;
      if(/^[a-z_]{1,40}$/i.test(phase))emit({type:'intake',phase,hits:data.progress?.hits,verified:data.progress?.verified});
    }catch{}
  });
  const [code]=await done;
  if(code!==0||!stopping)throw Error('receiver');
}

export async function reverse(row,emit,confirmedFolder){
  const confirmed=await locations(readSources().paths,true);
  if(!confirmedFolder||confirmed.paths.reverse!==confirmedFolder)throw Error('folder');
  if(!row||!['X','Telegram'].includes(row.Platform))throw Error('selection');
  const {pipelineSettings}=await moduleOf('telegram-inbox-contract');
  const {findBetterSource}=await moduleOf('telegram-source-search');
  const tools=await moduleOf('telegram-video-export');
  const config=pipelineSettings();
  const work=fs.mkdtempSync(path.join(os.tmpdir(),'scanner-reverse-'));
  let client;
  try{
    let original;
    emit({type:'reverseProgress',stage:'Preparing reference'});
    if(row.Platform==='X'){
      const {fetchAsset}=await import('../x/download.mjs');
      original=path.join(work,'source.mp4');
      await fetchAsset(row,original);
    }else{
      const {downloadTelegramSource}=await moduleOf('telegram-auth');
      client=await connect();
      let entity;
      if(row.TelegramUsername)entity=await client.getEntity('@'+row.TelegramUsername);
      else for await(const d of client.iterDialogs({})){
        if(d.entity?.className==='Channel'&&String(d.entity.id)===String(row.TelegramChannelId)){entity=d.entity;break;}
      }
      if(!entity||String(entity.id)!==String(row.TelegramChannelId))throw Error('selection');
      const [message]=await client.getMessages(entity,{ids:[Number(row.TelegramMessageId)]});
      if(!message||String(message.document?.id??message.video?.id)!==row.TelegramDocumentId)throw Error('selection');
      original=(await downloadTelegramSource(client,message,row,work,tools.resolveVideoTool('ffprobe'))).source;
    }
    const controller=new AbortController();
    const publicPost=row.TelegramSourceType==='private'||row.TelegramSourceKey?.startsWith('c/')?'':row.URL;
    const outcome=await findBetterSource(original,config.finder_folder,work,controller.signal,
      p=>emit({type:'reverseProgress',stage:'Searching',hits:p.hits,verified:p.verified}),
      {post:publicPost,date:row.PublishedAt},client);
    const detail=outcome.details||{};
    let output='';
    if(outcome.status==='LIKELY_BETTER'&&outcome.source!==original){
      const {paths,reverseRoute}=await locations(readSources().paths,true);
      if(paths.reverse!==confirmedFolder||reverseRoute!==confirmed.reverseRoute)throw Error('folder');
      if(reverseRoute){
        const {deliverExport,existingOutputFolder}=await moduleOf('watchfolder-save');
        const result=await deliverExport(row,existingOutputFolder(paths.reverse),
          ['reverse',row.PhysicalVideoKey],(_work,target)=>tools.exportVideo(outcome.source,target,{noOverwrite:true}));
        output=result.path;
      }else{
        fs.mkdirSync(paths.reverse,{recursive:true});
        output=path.join(paths.reverse,'Reverse-'+Date.now()+'.mp4');
        await tools.exportVideo(outcome.source,output,{noOverwrite:true});
      }
    }
    emit({type:'reverseResult',status:outcome.status,output,hits:detail.hits,verified:detail.verified,
      items:(detail.items||[]).slice(0,20).map(i=>({platform:i.platform,reason:i.reason,
        link:/^https:\/\//.test(i.link)?i.link:''}))});
  }finally{
    try{fs.rmSync(work,{recursive:true,force:true});}catch{}
    if(client)await Promise.race([client.destroy().catch(()=>{}),new Promise(resolve=>setTimeout(resolve,5000))]);
  }
}
