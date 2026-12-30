import fs from 'node:fs';
import path from 'node:path';
import {atomicWriteJson} from '../../core/state-io.mjs';
import {queue,valid} from '../brave/queue.mjs';

const stateFile=()=>path.join(process.env.LOCALAPPDATA,'Viral Scanner X Telegram','mobile-intake.json');
const pattern=/^https:\/\/t\.me\/c\/([1-9]\d{0,14})\/([1-9]\d{0,9})$/;
function parse(link){
  const match=typeof link==='string'&&link.match(pattern);
  if(!match||Number(match[2])>2147483647)throw Error('mobileLink');
  return {channel:match[1],marker:Number(match[2])};
}
function load(){
  if(!fs.existsSync(stateFile()))return null;
  const state=JSON.parse(fs.readFileSync(stateFile(),'utf8'));
  const {marker}=parse(state.link);
  if(!Number.isSafeInteger(state.cursor)||state.cursor<marker||state.cursor>2147483647)throw Error('mobileState');
  return state;
}
export function mobileLink(){
  try{return load()?.link||'';}catch{return '';}
}
function owned(entity,id){
  return entity?.className==='Channel'&&String(entity.id)===id&&entity.creator===true&&
    entity.broadcast===true&&!entity.username&&!entity.usernames?.some(u=>u.active)&&!entity.left;
}
function original(message,id){
  return message?.className==='Message'&&String(message.peerId?.channelId)===id&&
    message.post===true&&!message.fwdFrom&&!message.viaBotId&&!message.media;
}
export async function receiveMobile(client,signals,emit,link){
  const {channel,marker}=parse(link);
  const previous=load();
  const state=previous?.link===link?previous:{link,cursor:marker};
  let stopping=false,wake;
  const stop=()=>{stopping=true;wake?.();};
  signals.next().then(stop,stop);
  const report=phase=>emit({type:'intake',phase});
  report('Checking private channel');
  let entity;
  for await(const d of client.iterDialogs({})){
    if(stopping)return;
    if(owned(d.entity,channel)){entity=d.entity;break;}
  }
  if(!entity)throw Error('mobileOwner');
  const [start]=await client.getMessages(entity,{ids:[marker]});
  if(!original(start,channel)||start.id!==marker||start.message!=='+VK START')throw Error('mobileMarker');
  if(stopping)return;
  atomicWriteJson(stateFile(),state);
  const root=queue();
  let added=0,duplicates=0,ignored=0;
  while(!stopping){
    if(!owned(await client.getEntity(entity),channel))throw Error('mobileOwner');
    let count=0;
    for await(const message of client.iterMessages(entity,{reverse:true,minId:state.cursor,limit:100})){
      if(stopping)return;
      if(String(message.peerId?.channelId)!==channel||!Number.isSafeInteger(message.id)||message.id<=state.cursor)
        throw Error('mobileState');
      const id=original(message,channel)&&/^\+VK ([1-9]\d{0,19})$/.exec(message.message)?.[1];
      if(valid(id)){
        // The same atomic directory admission as the Brave bridge. Never reset receipts.
        if(fs.mkdirSync(path.join(root,id),{recursive:true}))added++;
        else duplicates++;
      }else ignored++;
      state.cursor=message.id;
      atomicWriteJson(stateFile(),state);
      count++;
    }
    report('Listening · '+added+' queued · '+duplicates+' already known · '+ignored+' ignored');
    if(count===100||stopping)continue;
    await new Promise(resolve=>{
      const timer=setTimeout(resolve,30000);
      wake=()=>{clearTimeout(timer);resolve();};
      if(stopping)wake();
    });
  }
}
