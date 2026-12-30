// Keep the original receiver's session, lock, validation, journal and exact destination checks.
export * from '../../../Viral-Scanner-Telegram/watchfolder-save.mjs';
export * from '../../../Viral-Scanner-Telegram/telegram-inbox-contract.mjs';
import {videoFolders as base} from '../../../Viral-Scanner-Telegram/watchfolder-save.mjs';
import {pipelineSettings as original,validatePipelineSettings} from '../../../Viral-Scanner-Telegram/telegram-inbox-contract.mjs';
import {readSources} from '../../core/sources.mjs';
import fs from 'node:fs';
const paths=readSources().paths;
export function videoFolders(){
  const folders=base();
  for(const name of ['inbox','received'])if(paths[name]){
    if(!fs.lstatSync(paths[name]).isDirectory())throw Error('Unavailable folder');
    folders[name]=fs.realpathSync.native(paths[name]);
  }
  if(paths.inbox)folders.oneDrive=null;
  return folders;
}
export function pipelineSettings(){
  const config=original();
  const current=readSources().paths;
  if(JSON.stringify(current)!==JSON.stringify(paths))throw Error('Restart intake after folder changes');
  for(const code of ['1','2','3'])if(paths[code])config.output_folders[code]=paths[code];
  return validatePipelineSettings(config);
}
