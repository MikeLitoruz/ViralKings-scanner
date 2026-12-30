import path from 'node:path';
import fs from 'node:fs';

export const valid=id=>typeof id==='string'&&/^[1-9]\d{0,19}$/.test(id);
export function queue(){
  const dir=path.join(process.env.LOCALAPPDATA,'Viral Scanner X Telegram','ReadingList');
  fs.mkdirSync(dir,{recursive:true});
  return dir;
}
