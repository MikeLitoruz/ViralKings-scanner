// Open only a previously configured local directory, never a post URL or a file.
import fs from 'node:fs';
import path from 'node:path';
import {spawn} from 'node:child_process';
import {once} from 'node:events';
import {locations} from '../platforms/telegram/shared.mjs';

try {
  let input='';
  for await(const chunk of process.stdin.setEncoding('utf8')){
    input+=chunk;
    if(input.length>65536)throw Error();
  }
  const {key,expected}=JSON.parse(input);
  const {paths,defaults}=await locations();
  const matches=table=>Object.hasOwn(table,key)&&table[key]===expected;
  if(typeof key!=='string'||typeof expected!=='string'||!(matches(paths)||matches(defaults)))throw Error();
  const local=value=>/^[a-z]:[\\/][^:"<>|?*\x00-\x1f]+$/i.test(value);
  if(!local(expected)||!fs.lstatSync(expected).isDirectory())throw Error();
  const directory=fs.realpathSync.native(expected);
  if(!local(directory)||!fs.statSync(directory).isDirectory())throw Error();
  const explorer=spawn(path.join(process.env.SystemRoot,'explorer.exe'),[directory],
    {shell:false,stdio:'ignore',detached:true});
  await once(explorer,'spawn');
  explorer.unref();
} catch {
  process.exitCode=1;
}
