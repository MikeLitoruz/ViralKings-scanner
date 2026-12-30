import fs from 'node:fs';
import path from 'node:path';
import {queue,valid} from './queue.mjs';
import manifest from './host.json' with {type:'json'};

// One bounded native message per connection. Only accept decimal post IDs.
async function receive(){
  if(process.argv[2]!==manifest.allowed_origins[0])return false;
  let data=Buffer.alloc(0);
  for await(const part of process.stdin){
    data=Buffer.concat([data,part]);
    if(data.length<4)continue;
    const length=data.readUInt32LE();
    if(length>4096)return false;
    if(data.length<4+length)continue;
    const {ids}=JSON.parse(data.subarray(4).toString());
    if(!Array.isArray(ids)||ids.length>100||!ids.every(valid))return false;
    const dir=queue();
    for(const id of ids)fs.mkdirSync(path.join(dir,id),{recursive:true});
    return true;
  }
  return false;
}
const body=Buffer.from(JSON.stringify({ok:await receive().catch(()=>false)}));
const header=Buffer.alloc(4);
header.writeUInt32LE(body.length);
process.stdout.write(Buffer.concat([header,body]),()=>process.exit(0));
