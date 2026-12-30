import fs from 'node:fs';
import path from 'node:path';
import {queue,valid} from './queue.mjs';
import {locations,saveVideo} from '../telegram/shared.mjs';

async function resolvePost(id){
  const res=await fetch('https://api.fxtwitter.com/status/'+id,{
    redirect:'error',signal:AbortSignal.timeout(20000),
    headers:{Accept:'application/json','User-Agent':'ViralScanner/0.8.0'}
  });
  if(!res.ok){
    await res.body?.cancel();
    throw Error(res.status===429?'limit':'lookup');
  }
  const {tweet}=await res.json();
  if(tweet?.id!==id)throw Error('lookup');
  const media=tweet.media;
  if(!media?.all?.length&&media?.photos?.length&&media?.videos?.length)throw Error('order');
  const videos=[];
  for(const [index,v] of (media?.all?.length?media.all:media?.videos||[]).entries()){
    if(v.type!=='video')continue;
    const options=[...(Array.isArray(v.variants)?v.variants:[]),v]
      .filter(x=>typeof x.url==='string'&&/^https:\/\/video\.twimg\.com\/[\w./%-]+\.mp4(?:\?|$)/i.test(x.url))
      .sort((a,b)=>(Number(b.bitrate)||0)-(Number(a.bitrate)||0));
    if(!options.length)throw Error('asset');
    const key='x|'+id+'|'+(index+1);
    videos.push({Platform:'X',XPostId:id,VideoId:key,PhysicalVideoKey:key,
      URL:'https://x.com/i/status/'+id+'/video/'+(index+1),
      Title:String(tweet.text||'').trim()||'X video '+id,
      XMediaKeys:['path:'+new URL(options[0].url).pathname]});
  }
  return videos;
}
export async function braveIntake(signals,emit,expected){
  const root=queue();
  const report=phase=>emit({type:'intake',phase});
  let stopping=false,wake;
  const stop=()=>{stopping=true;wake?.();};
  signals.next().then(stop,stop);
  const pause=ms=>new Promise(resolve=>{
    const timer=setTimeout(resolve,ms);
    wake=()=>{clearTimeout(timer);resolve();};
    if(stopping)wake();
  });
  const retry=new Map();
  let delivered=0,previous='';
  while(!stopping){
    let held=0,waiting=0;
    for(const entry of fs.readdirSync(root,{withFileTypes:true})){
      const id=entry.name;
      if(stopping)return;
      if(!entry.isDirectory()||!valid(id))continue;
      const dir=path.join(root,id),done=path.join(dir,'done');
      if(fs.existsSync(done))continue;
      if(fs.existsSync(path.join(dir,'review'))){held++;continue;}
      if(retry.get(id)>Date.now()){waiting++;continue;}
      try{
        report('Looking up X post');
        const rows=await resolvePost(id);
        for(const row of rows){
          if(stopping)return;
          const item=path.join(dir,row.PhysicalVideoKey.split('|')[2]);
          if(fs.existsSync(item+'.sent'))continue;
          if(!expected||(await locations()).paths['3']!==expected)throw Error('folder');
          report('Downloading and exporting to YouTube + Telegram');
          // The shared owner serializes the exact identity and holds uncertain deliveries.
          const result=await saveVideo(row,'3',null,expected);
          if(!result?.ok||!result.path)throw Error('delivery');
          fs.writeFileSync(item+'.sent','',{flag:'wx',flush:true});
          if(!result.alreadyDelivered)delivered++;
        }
        fs.writeFileSync(done,'',{flag:'wx'});
        retry.delete(id);
      }catch(error){
        if(/Previous delivery is uncertain|Delivery could not be confirmed|save for this source is active or was interrupted/.test(error.message)){
          fs.writeFileSync(path.join(dir,'review'),'');
          held++;
          continue;
        }
        if(error.message==='limit'){
          report('X rate limit · waiting 5 minutes');
          await pause(300000);
        }
        retry.set(id,Date.now()+300000);
        waiting++;
      }
      previous='';
      await pause(1200);
    }
    const message='Listening · '+delivered+' delivered · '+waiting+' retrying · '+held+' need review';
    if(previous!==message)report(message);
    previous=message;
    await pause(4000);
  }
}
