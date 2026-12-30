import {nativeVideoInfo,preferredTelegramThumbnail} from './media.mjs';
import {scoreVideos} from '../../core/scoring.mjs';

const key=row=>row.PhysicalVideoKey;
const time=row=>Date.parse(row.PublishedAt);
async function previews(client,jobs,emit){
  let next=0,done=0;
  const report=()=>emit({type:'previews',done,total:jobs.length});
  if(jobs.length)report();
  async function worker(){
    while(next<jobs.length){
      const {message,row}=jobs[next++];
      try{row.ThumbnailUrl=(await preferredTelegramThumbnail(client,message)).url;}catch{}
      done++;
      if(done%8===0||done===jobs.length)report();
    }
  }
  await Promise.all(Array.from({length:Math.min(4,jobs.length)},worker));
}
async function privateChannels(client,ids){
  const found=new Map();
  if(ids.size)for await(const dialog of client.iterDialogs({})){
    const entity=dialog.entity,id=String(entity?.id);
    if(entity?.className==='Channel'&&ids.has(id))found.set(id,entity);
    if(found.size===ids.size)break;
  }
  return found;
}

export async function scan(client,sources,hours,previous,emit,end=Date.now()){
  if(![24,48].includes(hours)||!sources.length)throw Error('setup');
  const cutoff=end-hours*3600000;
  const old=previous.rows.filter(row=>time(row)>=cutoff&&time(row)<=end);
  const history=new Map(old.map(row=>[key(row),row]));
  const found=new Map(),reports=[],jobs=[],checkpoints={};
  const ids=new Set(sources.filter(s=>s.startsWith('c/')).map(s=>s.slice(2)));
  let dialogs,paused=false;
  try{dialogs=await privateChannels(client,ids);}catch{dialogs=new Map();}
  for(const source of sources){
    const status={source,complete:false,count:0,read:0};
    reports.push(status);
    const report=()=>emit({type:'channel',...status,index:reports.length,total:sources.length,videos:found.size});
    report();
    const local=[],captions=new Map();
    const prior=previous.checkpoints[source];
    let id,highest=0;
    try{
      if(paused)throw Error('paused');
      const entity=source.startsWith('c/')?dialogs.get(source.slice(2)):await client.getEntity('@'+source);
      if(entity?.className!=='Channel'||!entity.id)throw Error('channel');
      id=String(entity.id);
      status.channelId=id;
      const label=String(entity.title||source);
      // Always start at the head to refresh views. No advancing cursor over gaps.
      const limit=2000;
      for await(const message of client.iterMessages(entity,{limit:limit+1})){
        const at=message.date instanceof Date?message.date.getTime():Number(message.date)*1000;
        if(!Number.isFinite(at)||at<=0)throw Error('date');
        if(at<cutoff)break;
        if(status.read>=limit)throw Error('limit');
        status.read++;
        if(status.read%100===0)report();
        if(at>end)continue;
        highest=Math.max(highest,Number(message.id));
        const caption=String(message.message||'').trim();
        const album=message.groupedId==null?'':String(message.groupedId);
        if(caption&&album)captions.set(album,caption);
        const info=nativeVideoInfo(message);
        if(!info)continue;
        const identity='telegram|'+id+'|'+message.id;
        const now=Date.now(),views=message.views;
        const documentId=String(message.document?.id??message.video?.id??'');
        const cached=history.get(identity);
        const row={Platform:'Telegram',TelegramChannelId:id,TelegramMessageId:message.id,
          TelegramUsername:entity.username||'',TelegramSourceKey:source,ChannelName:label,TelegramSourceType:source.startsWith('c/')?'private':'public',
          PhysicalVideoKey:identity,VideoId:identity,Title:caption,DurationSeconds:info.durationSeconds,
          PublishedAt:new Date(at).toISOString(),MetricsObservedAt:new Date(now).toISOString(),
          AgeHours:(now-at)/3600000,Views:views==null?null:Number(views),
          ThumbnailUrl:documentId&&cached?.TelegramDocumentId===documentId?cached.ThumbnailUrl||'':'',
          TelegramDocumentId:documentId,
          URL:'https://t.me/'+(entity.username||'c/'+id)+'/'+message.id};
        local.push({message,row,album});
      }
      status.complete=true;
      checkpoints[source]={id,highest,through:end,from:cutoff};
    }catch(error){
      if(/FLOOD_WAIT|FloodWait/i.test(String(error.errorMessage||error.message||error)))paused=true;
      status.reason=paused?'Telegram rate limit':error.message==='limit'?'Message limit reached':
        id?'Incomplete history':'Channel unavailable';
      if(prior&&(!id||prior.id===id))checkpoints[source]=prior;
    }
    status.count=local.length;
    for(const entry of local){
      const {row,album}=entry;
      row.Title ||= captions.get(album)||'Telegram video';
      if(found.has(key(row)))continue;
      found.set(key(row),row);
      if(!row.ThumbnailUrl)jobs.push(entry);
    }
    report();
  }
  if(!reports.some(s=>s.complete)&&!found.size){
    emit({type:'failures',reports});
    throw Error('allFailed');
  }
  if(!paused)await previews(client,jobs,emit);
  const fresh=scoreVideos([...found.values()],old.filter(r=>!r.MetricsStale));
  const incomplete=new Map(reports.filter(s=>!s.complete).map(s=>[s.source,s.channelId]));
  const retained=old.filter(r=>incomplete.has(r.TelegramSourceKey)&&
    (!incomplete.get(r.TelegramSourceKey)||incomplete.get(r.TelegramSourceKey)===r.TelegramChannelId)&&!found.has(key(r)))
    .map(r=>({...r,MetricsStale:true}));
  const rows=[...fresh,...retained].sort((a,b)=>time(b)-time(a));
  return {version:1,startedAt:end,hours,reports,checkpoints,rows};
}
