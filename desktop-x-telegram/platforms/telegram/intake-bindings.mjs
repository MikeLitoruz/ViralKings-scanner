// Process-local import wiring for the two unmodified, manually launched receivers.
import {registerHooks} from 'node:module';
import {pathToFileURL} from 'node:url';
import path from 'node:path';
const owner=new URL('../../../Viral-Scanner-Telegram/',import.meta.url);
const entry=pathToFileURL(path.resolve(process.argv[1])).href;
const receivers=['local-inbox.mjs','telegram-inbox.mjs'].map(name=>new URL(name,owner).href);
if(!receivers.includes(entry))throw Error('Unexpected receiver');
const contract=new URL('telegram-inbox-contract.mjs',owner).href;
registerHooks({
  resolve(specifier,context,next){
    const reader=receivers.includes(context.parentURL);
    if((reader&&specifier==='./telegram-inbox-contract.mjs')||
       ((reader||context.parentURL===contract)&&specifier==='./watchfolder-save.mjs'))
      return {url:new URL('./receiver-paths.mjs',import.meta.url).href,shortCircuit:true};
    return next(specifier,context);
  }
});
