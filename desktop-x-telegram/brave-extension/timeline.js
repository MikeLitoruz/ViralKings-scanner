const post='article[data-testid="tweet"]';
const own=(a,selector)=>[...a.querySelectorAll(selector)].find(e=>e.closest(post)===a);
function identify(a){
  const href=own(a,'time')?.closest('a')?.getAttribute('href');
  // Never send the outer post for a video inside a quoted post.
  const video=own(a,'[data-testid="videoPlayer"],[data-testid="videoComponent"],video');
  if(!video||video.closest('div[role="link"]')||a.querySelector(post))return;
  return href?.match(/^\/\w+\/status\/(\d+)\/?$/)?.[1];
}
let timer,toast;
function show(text){
  toast?.remove();
  toast=document.createElement('div');
  toast.textContent=text;
  toast.style.cssText='position:fixed;bottom:64px;left:50%;transform:translateX(-50%);background:#123d39;color:white;border-radius:20px;padding:12px 20px;font:600 14px system-ui;z-index:2147483647;pointer-events:none';
  document.body.append(toast);
  clearTimeout(timer);
  timer=setTimeout(()=>toast.remove(),2600);
}
async function save(a){
  const id=identify(a);
  if(!id)return show('Open the original video post first');
  try{show(await chrome.runtime.sendMessage({id})||'Reload X to reconnect');}
  catch{show('Reload X to reconnect');}
}
window.addEventListener('keydown',e=>{
  if(!e.isTrusted||e.code!=='KeyV'||e.repeat||e.altKey||e.metaKey||e.ctrlKey||e.shiftKey||e.isComposing||
     e.target.isContentEditable||e.target.closest('input,textarea,select,[role="textbox"]')||document.querySelector('[role="dialog"]'))return;
  const a=document.querySelector(post+':hover');
  if(!a||!identify(a))return;
  e.preventDefault();e.stopImmediatePropagation();save(a);
},true);
function refresh(){
  for(const a of document.querySelectorAll(post)){
    const group=own(a,'[role="group"]');
    if(!group)continue;
    const existing=group.querySelector('[data-vk-save]');
    if(!identify(a)){existing?.remove();continue;}
    if(existing)continue;
    const b=document.createElement('button');
    b.dataset.vkSave='1';b.textContent='+ VK';b.type='button';
    b.title='Save to Viral Scanner (V)';
    b.style.cssText='background:none;border:0;color:#00a77b;cursor:pointer;font:700 13px system-ui;white-space:nowrap;padding:4px';
    b.onclick=e=>{e.preventDefault();e.stopPropagation();if(e.isTrusted)save(a);};
    group.append(b);
  }
}
let scheduled=false;
new MutationObserver(()=>{
  if(!scheduled)requestAnimationFrame(()=>{scheduled=false;refresh();});
  scheduled=true;
}).observe(document.body,{childList:true,subtree:true});
refresh();
