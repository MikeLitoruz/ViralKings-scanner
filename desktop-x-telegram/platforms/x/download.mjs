import fs from 'node:fs';
import path from 'node:path';
import os from 'node:os';
import {Readable} from 'node:stream';
import {pipeline} from 'node:stream/promises';

// A selected attachment supplies its own CDN asset, never a post-wide download.
function asset(row){
  const key=row.XMediaKeys?.find(value=>value.startsWith('path:'));
  if(!key||!/^path:\/(?!\/)[a-zA-Z0-9_./%-]+\.mp4$/i.test(key))throw Error('asset');
  const url=new URL(key.slice(5),'https://video.twimg.com');
  if(url.origin!=='https://video.twimg.com'||url.pathname!==key.slice(5))throw Error('asset');
  return url;
}
export async function fetchAsset(row,input){
  const url=asset(row);
  const response=await fetch(url,{signal:AbortSignal.timeout(300000),redirect:'error'});
  if(response.status!==200||!/^video\/mp4\b/i.test(response.headers.get('content-type')||'')){
    await response.body?.cancel();throw Error('asset');
  }
  await pipeline(Readable.fromWeb(response.body),fs.createWriteStream(input,{flags:'wx'}));
  const size=fs.statSync(input).size,expected=Number(response.headers.get('content-length'));
  if(!size||(expected&&expected!==size))throw Error('asset');
}
export async function downloadX(row,code,tools,delivery,folder,destination){
  const match=/^x\|(\d+)\|(\d+)$/.exec(row.PhysicalVideoKey);
  if(!match||String(row.XPostId)!==match[1])throw Error('selection');
  async function produce(output){
    const dir=fs.mkdtempSync(path.join(os.tmpdir(),'scanner-x-'));
    const input=path.join(dir,'source.mp4');
    try{
      await fetchAsset(row,input);
      await tools.exportVideo(input,output,{noOverwrite:true});
      return {ok:true,path:output};
    }finally{
      fs.rmSync(input,{force:true});
      fs.rmdirSync(dir);
    }
  }
  if(code==='local'){
    fs.mkdirSync(folder,{recursive:true});
    const output=row.SaveAsName?tools.namedOutputPath(folder,row.SaveAsName):path.join(folder,'X-'+match[1]+'-'+match[2]+'.mp4');
    if(fs.existsSync(output))throw Error('exists');
    return produce(output);
  }
  return delivery.deliverExport(row,destination,['x',match[1],match[2]],
    working=>produce(path.join(working,'verified-export.mp4')));
}
