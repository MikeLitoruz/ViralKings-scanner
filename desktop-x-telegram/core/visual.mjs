import fs from 'node:fs';
import {spawn} from 'node:child_process';
import {createHash} from 'node:crypto';
import {fileURLToPath} from 'node:url';
import {createInterface} from 'node:readline';
import {once} from 'node:events';
import {atomicWriteJson} from './state-io.mjs';

const file=rel=>fileURLToPath(new URL(rel,import.meta.url));
const target=file('../data/visual-labels.json');
const names=new Set(['footage','uncertain','studio','press','interview','bulletin']);
function cache(location){
  try{return JSON.parse(fs.readFileSync(location,'utf8'));}catch{return {};}
}
function valid(value){
  return value?.version===6&&value.at>Date.now()-30*86400000&&names.has(value.label);
}
const key=src=>createHash('sha256').update(src).digest('hex');
export function lookup(){
  const local=cache(target);
  return row=>{
    if(!row.ThumbnailUrl)return 'unknown';
    const item=local[key(row.ThumbnailUrl)];
    return valid(item)?item.label:'unknown';
  };
}
export async function review(rows,emit){
  const saved=cache(target);
  const oldX=cache(file('../../Viral-Scanner-X-Test/data/visual-labels.json'));
  const oldT=cache(file('../../Viral-Scanner-Telegram/data/visual-labels.json'));
  const labels=Object.fromEntries(Object.entries(saved).filter(([,v])=>valid(v)));
  const todo=new Map();
  for(const r of rows){
    const src=r.ThumbnailUrl;
    if(!src||!(/^(data:image\/(jpeg|png|webp);base64,|https:\/\/pbs\.twimg\.com\/)/.test(src)))continue;
    const digest=key(src);
    const previous=r.Platform==='X'?oldX[src]:oldT[r.PhysicalVideoKey];
    if(labels[digest])continue;
    if(valid(previous)&&(r.Platform==='X'||previous.digest===digest))
      labels[digest]={version:6,label:previous.label,at:previous.at};
    else todo.set(digest,src);
  }
  const ids=[...todo.keys()],total=ids.length;
  const flush=()=>atomicWriteJson(target,labels);
  flush();
  if(!total)return;
  const python=file('../../Viral-Scanner-Telegram/visual-runtime/Scripts/python.exe');
  const child=spawn(python,['-I',file('visual.py')],{windowsHide:true,stdio:['pipe','pipe','ignore']});
  const exit=once(child,'close').catch(()=>[-1]);
  child.stdin.on('error',()=>{});
  const input=createInterface({input:child.stdout});
  child.stdin.end(JSON.stringify([...todo.values()]));
  let done=0;
  emit({type:'review',done,total});
  for await(const line of input){
    const [index,label]=JSON.parse(line);
    if(!Number.isInteger(index)||!ids[index])continue;
    if(names.has(label))labels[ids[index]]={label,version:6,at:Date.now()};
    done++;
    if(done%100===0)flush();
    if(done%20===0||done===total)emit({type:'review',done,total});
  }
  flush();
  if((await exit)[0]!==0||done!==total)throw Error('review');
}
