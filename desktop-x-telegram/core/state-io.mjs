import fs from 'node:fs';
import path from 'node:path';

export function safeReadJson(file,fallback=null){
  try{return JSON.parse(fs.readFileSync(file,'utf8'));}catch{return fallback;}
}

function fsyncDirectoryBestEffort(dir){
  let fd=null;
  try{fd=fs.openSync(dir,'r');fs.fsyncSync(fd);}catch{}finally{if(fd!=null)try{fs.closeSync(fd);}catch{}}
}

export function atomicWriteText(file,value){
  const dir=path.dirname(file);
  fs.mkdirSync(dir,{recursive:true});
  const tmp=path.join(dir,`.${path.basename(file)}.${process.pid}.${Date.now()}.tmp`);
  let fd=null;
  try{
    fd=fs.openSync(tmp,'w');
    fs.writeFileSync(fd,String(value),'utf8');
    fs.fsyncSync(fd);
    fs.closeSync(fd);fd=null;
    fs.renameSync(tmp,file);
    fsyncDirectoryBestEffort(dir);
  }catch(err){
    if(fd!=null)try{fs.closeSync(fd);}catch{}
    try{fs.rmSync(tmp,{force:true});}catch{}
    throw err;
  }
}

export function atomicWriteJson(file,value){atomicWriteText(file,JSON.stringify(value,null,2)+'\n');}

export function atomicPublishDirectory(tempDir,finalDir){
  if(!fs.existsSync(tempDir))throw new Error(`Pending directory ontbreekt: ${tempDir}`);
  // Run snapshots are immutable. Replacing an existing run directory would make
  // a historical run silently change, so publication must fail instead.
  if(fs.existsSync(finalDir))throw new Error(`Run snapshot bestaat al en wordt niet overschreven: ${finalDir}`);
  fs.renameSync(tempDir,finalDir);
  fsyncDirectoryBestEffort(path.dirname(finalDir));
}

export function cleanupPendingDirectories(parent,prefix='.pending-'){
  if(!fs.existsSync(parent))return [];
  const removed=[];
  for(const e of fs.readdirSync(parent,{withFileTypes:true})){
    if(!e.isDirectory()||!e.name.startsWith(prefix))continue;
    const p=path.join(parent,e.name);
    fs.rmSync(p,{recursive:true,force:true});
    removed.push(e.name);
  }
  return removed;
}
