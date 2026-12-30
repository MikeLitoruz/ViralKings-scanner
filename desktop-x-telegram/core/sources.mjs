import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {atomicWriteJson} from './state-io.mjs';

const file=fileURLToPath(new URL('../config/sources.json',import.meta.url));
function handles(list,max){
  if(!Array.isArray(list))throw Error('format');
  return [...new Set(list.map(raw=>{
    if(typeof raw!=='string')throw Error('format');
    const id=raw.trim().replace(/^@/,'').toLowerCase();
    if(max===32&&/^c\/[1-9]\d{0,18}$/.test(id))return id;
    if(!/^[a-z0-9_]+$/.test(id)||id.length>max)throw Error('invalid');
    return id;
  }))];
}
function preferences(input){
  const paths={};
  for(const [key,value] of Object.entries(input.paths||{})){
    if(!/^(inbox|received|reverse|telegram|x|[123]|extra[0-9]+)$/.test(key)||typeof value!=='string'||
       !/^[a-z]:[\\/]/i.test(value)||/[\x00-\x1f]/.test(value))throw Error('folder');
    paths[key]=path.normalize(value);
  }
  const widths=(input.widths||[]).slice(0,4).map(n=>Math.max(85,Math.min(280,Number(n)||100)));
  const order=[...new Set([...(input.order||[]),1,2,3,4].filter(i=>[1,2,3,4].includes(i)))];
  const keywords=[...new Set((input.keywords||[]).map(t=>t.trim()).filter(Boolean))];
  return {paths,widths,order,keywords,dense:!!input.dense,theme:input.theme==='slate'?'slate':'navy',
    destination:/^(local|[123]|extra[0-9]+)$/.test(input.destination)?input.destination:'local'};
}
function normalize(input){
  if(input.version!==1||!Number.isSafeInteger(input.revision)||input.revision<0)throw Error('version');
  return {...preferences(input),version:1,revision:input.revision,translate:input.translate===true,telegram:handles(input.telegram,32),x:handles(input.x,15)};
}
export function readSources(){
  return normalize(JSON.parse(fs.readFileSync(file,'utf8')));
}
async function save(input){
  const value=normalize(input);
  if(JSON.stringify(value.paths)!==JSON.stringify(readSources().paths)){
    const {locations}=await import('../platforms/telegram/shared.mjs');
    await locations(value.paths,true);
  }
  const lock=file+'.lock';
  const fd=fs.openSync(lock,'wx');
  try{
    if(readSources().revision!==value.revision)throw Error('conflict');
    value.revision++;
    atomicWriteJson(file,value);
    return value;
  }finally{
    fs.closeSync(fd);
    fs.unlinkSync(lock);
  }
}
// Let module evaluation finish before shared.mjs imports readSources during a save.
async function cli(){
  try{
    let data='';
    for await(const part of process.stdin.setEncoding('utf8')){
      data+=part;
      if(data.length>500000)throw Error('size');
    }
    const request=JSON.parse(data);
    if(!['read','save'].includes(request.action))throw Error('action');
    console.log(JSON.stringify(request.action==='read'?readSources():await save(request.value)));
  }catch(error){
    process.exitCode=error.message==='conflict'?2:error.message==='routes'?3:error.message==='overlap'?4:1;
  }
}

if(process.argv[1]===fileURLToPath(import.meta.url))cli();
