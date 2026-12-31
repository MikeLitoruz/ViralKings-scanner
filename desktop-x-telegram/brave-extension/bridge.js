const host='nl.videokings.scanner';
function postId(raw){
  try{
    const url=new URL(raw);
    if(url.protocol!=='https:'||! /^(?:(?:www|mobile|m)\.)?(?:x|twitter)\.com$/.test(url.host))return;
    return url.pathname.match(/^\/(?:\w{1,15}\/status(?:es)?|i\/web\/status)\/([1-9]\d{0,19})(?:\/(?:video|photo)\/\d+)?\/?$/)?.[1];
  }catch{}
}
async function status(text,badge=''){
  await chrome.action.setTitle({title:'Viral Scanner · '+text});
  await chrome.action.setBadgeText({text:badge});
}
async function sync(selected,bookmark){
  // Persist the event before querying the reading list. The alarm retries pending IDs.
  if(bookmark){
    const {pending=[]}=await chrome.storage.local.get('pending');
    await chrome.storage.local.set({pending:[...new Set([...pending,bookmark])]});
  }
  if(!chrome.readingList)throw Error('Reading List API unavailable');
  const storage=chrome.storage.local;
  const {since,seen={},pending=[]}=await storage.get(null);
  const now=Date.now();
  const entries=await chrome.readingList.query({});
  const queue=new Set(pending);
  for(const entry of entries){
    const id=postId(entry.url);
    if(!id||seen[id])continue;
    seen[id]=true;
    if(since && entry.creationTime>=since)queue.add(id);
  }
  if(selected){
    if(!entries.some(e=>postId(e.url)===selected))
      await chrome.readingList.addEntry({url:'https://x.com/i/status/'+selected,title:'X video · '+selected,hasBeenRead:false});
    seen[selected]=true;
    queue.add(selected);
  }
  await storage.set({since:since||now,seen,pending:[...queue]});
  const ids=[...queue].slice(0,100);
  if(ids.length || !since || selected || !(await storage.get('connected')).connected){
    try{
      const reply=await chrome.runtime.sendNativeMessage(host,{ids});
      if(!reply?.ok)throw Error();
      await storage.set({pending:[...queue].slice(ids.length),connected:true});
    }catch{
      await storage.set({connected:false});
      await status('Check native host installation. Waiting: '+queue.size,'!');
      return 'Bridge offline · saved in reading list';
    }
  }
  await status('Listening · click to sync');
  return 'Saved · YouTube + Telegram';
}
let tail=Promise.resolve();
function run(id,bookmark){
  tail=tail.then(()=>sync(id,bookmark)).catch(async()=>{
    await status('Check reading list permissions','!');
    return 'Check Brave reading list access';
  });
  return tail;
}
function start(){
  chrome.alarms.create('sync',{periodInMinutes:1});
  run();
}
chrome.runtime.onInstalled.addListener(start);
chrome.runtime.onStartup.addListener(start);
chrome.alarms.onAlarm.addListener(()=>run());
chrome.action.onClicked.addListener(()=>run());
chrome.readingList?.onEntryAdded.addListener(()=>run());
// Only react to additions. Never enumerate the folder on install, restart or sync.
const bookmarkFolder=''; // Set the local Brave folder ID here before reloading.
function collectBookmark(node){
  if(node?.parentId!==bookmarkFolder)return;
  const id=postId(node.url);
  if(id)run(undefined,id);
}
chrome.bookmarks?.onCreated.addListener((_,node)=>collectBookmark(node));
chrome.bookmarks?.onMoved.addListener(async(id,move)=>{
  if(move.parentId!==bookmarkFolder||move.oldParentId===bookmarkFolder)return;
  try{
    const [node]=await chrome.bookmarks.get(id);
    collectBookmark(node);
  }catch{
    await status('Check bookmark access or re-add the bookmark','!');
  }
});
chrome.runtime.onMessage.addListener((msg,sender,reply)=>{
  if(sender.origin!=='https://x.com'||sender.frameId!==0||typeof msg.id!=='string'||! /^(?:[1-9]\d{0,19})$/.test(msg.id))return;
  run(msg.id).then(reply);
  return true;
});
