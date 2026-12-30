import {scoreVideos} from '../../core/scoring.mjs';
function preview(value){
  try{
    const u=new URL(value);
    if(u.origin==='https://pbs.twimg.com'&&!u.username&&!u.password)return u.href;
  }catch{}
  return '';
}

export async function scanX(accounts,end,previous,emit){
  const plans=accounts.map(account=>({account})),cutoff=end-86400000;
  let completed=0;
  const report=source=>emit({type:'xprogress',source,done:completed,total:accounts.length,videos:found.size});
  const found=new Map(),sourceStats=Object.create(null);
  let httpRequests=0,paused=false;
  const wait=ms=>new Promise(resolve=>setTimeout(resolve,ms));
  let limit=4,active=0,resumeAt=0,streak=0;
  const fail=publicMessage=>Object.assign(Error(publicMessage),{publicMessage});
  const stopped=()=>fail('FxTwitter HTTP 429: remaining requests paused.');
  async function request(url){
    for(let attempt=0;attempt<2;attempt++){
      while(!paused&&(active>=limit||Date.now()<resumeAt))
        await wait(Math.max(60,resumeAt-Date.now()));
      if(paused)throw stopped();
      active++;
      let status=0,reason='Network error',retryAfter=0;
      try{
        httpRequests++;
        const res=await fetch(url,{signal:AbortSignal.timeout(15000),redirect:'error',headers:{Accept:'application/json'}});
        status=res.status;
        if(res.ok){
          const data=await res.json();
          status=Number(data?.code??200);
          if(status===200&&data){
            if(++streak>=12){limit=Math.min(4,limit+1);streak=0;}
            return data;
          }
          reason='FxTwitter response code '+status;
        }else{
          reason='FxTwitter HTTP '+status;
          const header=res.headers.get('retry-after');
          if(header)retryAfter=Number.isFinite(Number(header))?Number(header)*1000:Date.parse(header)-Date.now();
          await res.body?.cancel().catch(()=>{});
        }
      }catch(e){
        status=0;
        reason=e.name==='TimeoutError'?'Timeout after 15 seconds':e.name==='SyntaxError'?'Invalid JSON response':'Network error';
      }finally{active--;}
      if(status===429){
        limit=1;streak=0;
        if(attempt||retryAfter>30000){paused=true;throw stopped();}
        resumeAt=Math.max(resumeAt,Date.now()+Math.max(5000,retryAfter||0));
      }else if(!status||status===408||status>=500){
        limit=Math.max(1,Math.floor(limit/2));streak=0;
        if(attempt)throw fail(reason+' after retry.');
        await wait(800);
      }else throw fail(reason+'.');
    }
  }
  const deferred=[];
  async function scanPlan(i,retry=false){
    const {account}=plans[i];
    const label='@'+account;
    report(label);
    let cursor='',fetched=0,complete=false;
    let added=0,pages=0,previousTime=Infinity,ordered=true,stopReason='page limit reached';
    const cursors=new Set();
    try{
      if(paused)throw stopped();
      let missed=0;
      for(let page=0;page<30;page++){
        pages=page+1;
        const url=new URL('https://api.fxtwitter.com/2/profile/'+account+'/media');
        if(cursor)url.searchParams.set('cursor',cursor);
        const data=await request(url);
        if(!Array.isArray(data.results))throw fail('Missing media list.');
        const now=Date.now(),stamp=new Date(now).toISOString();
        let older=0,recent=0,oldTail=0;
        for(const post of data.results){
          fetched++;
          const name=String(post?.author?.screen_name||'').toLowerCase();
          if(!/^[a-z0-9_]{1,15}$/.test(name)||(account&&name!==account)||post.reposted_by||post.author.protected)continue;
          const time=Number(post.created_timestamp)*1000||Date.parse(post.created_at);
          if(!Number.isFinite(time)||time>now||!/^\d+$/.test(post.id))continue;
          const pinned=post.pinned===true||post.is_pinned===true||post.isPinned===true;
          if(!pinned){
            if(time>previousTime)ordered=false;
            previousTime=time;
            if(time<cutoff){older++;oldTail++;}else{recent++;oldTail=0;}
          }
          if(time<cutoff||time>end)continue;
          // /video/N uses the position among ALL attachments, including photos.
          const videos=post.media?.all?.length?post.media.all:post.media?.videos;
          if(!post.media?.all?.length&&post.media?.photos?.length&&videos?.length){
            missed++;
            continue;
          }
          if(!Array.isArray(videos))continue;
          for(const [n,v] of videos.entries()){
            if(v?.type!=='video')continue;
            const key='x|'+post.id+'|'+(n+1);
            if(found.has(key))continue;
            const mediaIds=[];
            const id=typeof v.id==='string'&&v.id.match(/^(?:\d+_)?([1-9]\d*)$/)?.[1];
            if(id)mediaIds.push('media:'+id);
            try{
              const media=new URL(v.url);
              if(media.origin==='https://video.twimg.com'&&media.pathname.length>1){
                const asset=media.pathname.match(/^\/(?:ext_tw_video|amplify_video)\/([1-9]\d*)\//)?.[1];
                if(asset)mediaIds.push('media:'+asset);
                mediaIds.push('path:'+media.pathname);
              }
            }catch{}
            const views=Number.isFinite(post.views)&&post.views>=0?post.views:null;
            added++;
            found.set(key,{Platform:'X',XMediaWarning:post.possibly_sensitive===true||post.is_sensitive===true||v.possibly_sensitive===true,XMediaKeys:[...new Set(mediaIds)],XHandle:account,VideoId:key,PhysicalVideoKey:key,XPostId:post.id,
              XAccountId:String(post.author.id||name),ChannelName:'X · @'+name,
              URL:'https://x.com/'+name+'/status/'+post.id+'/video/'+(n+1),
              Title:String(post.text||'').replace(/https:\/\/t\.co\/\w+/g,'').trim()||'@'+name+' · '+post.id,
              PublishedAt:new Date(time).toISOString(),MetricsObservedAt:stamp,LastSeenAt:stamp,
              AgeHours:(now-time)/3600000,Views:views,DurationSeconds:Number(v.duration)||null,
              ThumbnailUrl:preview(v.thumbnail_url),VelocitySource:'X post views'});
          }
        }

        const next=data.cursor?.bottom;
        // Read the entire page. One old pinned or out-of-order post is not a boundary.
        if(!next||!data.results.length||(ordered&&oldTail>=2)||(!ordered&&older>=2&&!recent)){
          complete=true;break;
        }
        if(cursors.has(next)){stopReason='repeated page cursor';break;}
        cursors.add(next);
        cursor=next;
      }
      sourceStats[account]={read:fetched,pages,count:added,complete:complete&&!missed,
        reason:missed?'Unknown attachment order':complete?'':stopReason};
    }catch(e){
      // A profile may return a transient 404. Defer one retry behind untouched accounts.
      if(account&&!retry&&!paused&&pages===1&&e.publicMessage==='FxTwitter HTTP 404.'){
        deferred.push(i);
        return;
      }
      sourceStats[account]={read:fetched,pages,count:added,complete:false,reason:e.publicMessage||'Unexpected response'};
    }
    completed++;
    report(label);
  }
  const indices=plans.map((_,i)=>i);
  let cursor=0;
  async function worker(){
    while(cursor<indices.length)await scanPlan(indices[cursor++]);
  }
  await Promise.all(Array.from({length:Math.min(4,accounts.length)},worker));
  if(deferred.length){
    if(!paused)await wait(1000);
    let next=0;
    async function recheck(){
      while(next<deferred.length)await scanPlan(deferred[next++],true);
    }
    await Promise.all(Array.from({length:Math.min(4,deferred.length)},recheck));
  }
  const reports=accounts.map(account=>({source:'X @'+account,platform:'X',...sourceStats[account]}));
  const history=previous.filter(r=>r.Platform==='X');
  const fresh=scoreVideos([...found.values()],history);
  const retained=history.filter(r=>sourceStats[r.XHandle]?.complete===false&&
    Date.parse(r.PublishedAt)>=cutoff&&Date.parse(r.PublishedAt)<=end&&!found.has(r.PhysicalVideoKey))
    .map(r=>({...r,MetricsStale:true}));
  return {rows:[...fresh,...retained],reports,httpRequests};
}
