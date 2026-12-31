'use strict';
const $=id=>document.getElementById(id);
const platforms={telegram:'Telegram',x:'X'};
const editors=new Map();
let model,persisted, dirty=false;
let noticeTimer,scanTimer,hideProgress=false;
function notice(message){
  clearTimeout(noticeTimer);
  $('notice-message').textContent=message;
  $('notice').hidden=!message;
  if(message)noticeTimer=setTimeout(()=>notice(''),6500);
}
function scanMessage(message,finished=false){
  clearTimeout(scanTimer);
  $('scan-message').textContent=message;
  $('scan-status').hidden=!message||hideProgress;
  if(message&&finished)scanTimer=setTimeout(()=>scanMessage(''),8000);
}
$('dismiss-notice').onclick=()=>notice('');
$('dismiss-scan').onclick=()=>{hideProgress=true;scanMessage('');};
function show(view){
  document.querySelector('.help-panel:popover-open')?.hidePopover();
  notice('');
  for(const item of document.querySelectorAll('.view'))item.classList.toggle('active',item.id==='view-'+view);
  for(const el of document.querySelectorAll('[data-view]')){
    const active=el.dataset.view===view;
    el.classList.toggle('active',active);
    if(active)el.setAttribute('aria-current','page');
    else el.removeAttribute('aria-current');
  }
  if(['dashboard','current','archive'].includes(view)){
    $(view+'-list').append($('results'));
    if(view!=='archive'&&summary.archive&&!active)runTask('current');
    if(view==='archive')historyChoices();
    if(model)render();
  }
  document.querySelector('.launch').hidden=view!=='dashboard';
  document.querySelector('main').scrollTop=0;
  if(view==='diagnostics'||view==='intake')check();
}

// A fast process can emit output before spawnProcess returns its id.
async function processRequest(kind,payload,onMessage,onStart){
  const telegramWorker=kind==='scanner';
  const command=kind==='folder'?'node "./core/open-folder.mjs"':kind==='published'?'"../Video-Source-Finder/.venv/Scripts/python.exe" -IBu "./core/published.py"':telegramWorker?'node "./platforms/telegram/worker.mjs"':'node "./core/sources.mjs"';
  let id,buffer='',finish,broken=false;
  const early=[];
  const exited=new Promise(resolve=>{finish=resolve;});
  function receive(event){
    if(id===undefined){early.push(event);return;}
    if(event.id!==id)return;
    if(event.action==='stdOut'){
      buffer+=event.data;
      const lines=buffer.split('\n');
      buffer=lines.pop();
      for(const line of lines){
        if(!line.startsWith('{'))continue;
        try{onMessage(JSON.parse(line));}catch{broken=true;}
      }
    }
    if(event.action==='exit')finish(Number(event.data));
  }
  const listener=e=>receive(e.detail);
  await Neutralino.events.on('spawnedProcess',listener);
  try{
    const proc=await Neutralino.os.spawnProcess(command,{cwd:NL_PATH});
    id=proc.id;early.forEach(receive);
    const write=data=>Neutralino.os.updateSpawnedProcess(id,'stdIn',JSON.stringify(data)+'\n');
    const kill=()=>Neutralino.os.updateSpawnedProcess(id,'exit');
    const end=()=>Neutralino.os.updateSpawnedProcess(id,'stdInEnd');
    try{
      await write(payload);
      if(kind==='published')await onStart(end,write);else if(onStart)onStart(end);else await end();
    }catch(error){await kill().catch(()=>{});throw error;}
    const code=await exited;
    if(code===2)throw Error('conflict');
    if(kind==='sources'&&code===3)throw Error('routes');
    if(kind==='sources'&&code===4)throw Error('overlap');
    if(code!==0||broken)throw Error('worker');
  }finally{await Neutralino.events.off('spawnedProcess',listener);}
}
async function sources(action,value=model){
  let result;
  await processRequest('sources',{action,value},value=>{result=value;});
  if(!result)throw Error('settings');
  return result;
}
function edit(key){
  const card=$('editor').content.firstElementChild.cloneNode(true);
  const form=card.querySelector('form'),search=form.querySelector('input'),input=form.elements.handle;
  const list=card.querySelector('ul');
  input.maxLength=key==='x'?16:33;
  input.pattern='@?[a-zA-Z0-9_]{1,'+(input.maxLength-1)+'}';
  if(key==='telegram'){
    input.pattern='(@?[a-zA-Z0-9_]{1,32}|c/[1-9][0-9]{0,18})';
    const hint=document.createElement('p');
    hint.textContent='Public channels use @username. For private channels you belong to, enter c/ followed by the channel ID from the message link.';
    form.before(hint);
    input.placeholder='@channel or c/123456789';
    input.setAttribute('aria-label','Telegram username or private channel ID with c/ prefix');
  }
  function draw(){
    const visible=model[key].filter(name=>name.includes(search.value.trim().replace(/^@/,'').toLowerCase()));
    const count=search.value?visible.length+' / '+model[key].length:model[key].length;
    card.querySelector('summary').textContent=platforms[key]+(key==='x'?' accounts':' channels')+' · '+count;
    list.replaceChildren();
    for(const name of visible){
      const row=document.createElement('li'),remove=document.createElement('button');
      row.textContent=name.startsWith('c/')?name:'@'+name;
      remove.className='secondary';remove.textContent='Remove';
      remove.setAttribute('aria-label','Remove @'+name);
      remove.onclick=()=>{model[key]=model[key].filter(item=>item!==name);changed();};
      row.append(remove);
      list.append(row);
    }
  }
  function changed(){
    dirty=true;controls();
    $('save-settings').disabled=false;
    notice('Unsaved source changes');
    draw();
  }
  search.oninput=draw;
  form.onsubmit=event=>{
    event.preventDefault();
    const name=input.value.replace(/^@/,'').toLowerCase();
    if(model[key].includes(name)){notice('Already in this list.');return;}
    model[key].unshift(name);
    input.value=search.value='';
    changed();
    list.scrollTop=0;
  };
  $('sources').append(card);
  editors.set(key,draw);
  draw();
}
async function load(action){
  active='settings';controls();
  $('save-settings').disabled=true;
  try{
    model=await sources(action);persisted=structuredClone(model);preferences();customTopics();
    $('auto-translate').checked=model.translate;
    if(action==='read')Object.keys(platforms).forEach(edit);

    dirty=false;controls();
    notice(action==='save'?'Sources saved locally.':'');
  }catch(error){
    notice(error.message==='conflict'?'Another window saved changes. Reopen before editing.':
      action==='read'?'Unable to read local sources. Check Node.js and the configuration.':'Could not save. Your edits are still on screen.');
  }finally{
    active='';controls();
  }
}
ViralUiIcons.create({$}).installUiIcons();

for(const el of document.querySelectorAll('[data-view]'))el.onclick=()=>show(el.dataset.view);
let active='',rows=[],summary={},info={},selection,platformView='All';
const chosen={Telegram:true,X:true};
const topics=new Set();
let page=[],cursor=0;
function more(){
  const batch=page.slice(cursor,cursor+50);
  cursor+=batch.length;
  $('rows').append(...batch.map(video));
}
const table=$('rows').closest('.table-card');
table.addEventListener('scroll',()=>{
  if(cursor<page.length&&table.scrollHeight-table.clientHeight-table.scrollTop<800)more();
});
const receivers=new Map();
const telegramInUse=()=>receivers.has('telegram')||receivers.has('mobile');
function mobileSettings(){
  const field=$('mobile-link');
  if(!field.value&&!field.dataset.edited&&info.mobileLink)field.value=info.mobileLink;
  const match=field.value.trim().match(/^https:\/\/t\.me\/c\/([1-9]\d{0,14})\/([1-9]\d{0,9})$/);
  set('mobile-chat',match?'Shortcut chat_id = -100'+match[1]:field.value?'Use Copy Message Link on +VK START.':'');
  field.disabled=receivers.has('mobile');
  $('mobile-start').disabled=!receivers.has('mobile')&&(!match||!!active||!info.session||telegramInUse());
}
$('mobile-link').oninput=()=>{$('mobile-link').dataset.edited='yes';mobileSettings();};
const {uiIcon}=ViralUiIcons.create({$});
const fmt=new Intl.NumberFormat('en-US',{maximumFractionDigits:0});
const stamp=d=>new Date(d).toLocaleString('en-GB',{day:'2-digit',month:'short',hour:'2-digit',minute:'2-digit'});
const set=(id,text)=>{$(id).textContent=text;};
function controls(){
  const reading=active==='current'||(active==='settings'&&!model);
  $('reading').hidden=!reading;
  $('results').setAttribute('aria-busy',String(reading));
  const count=model?.telegram.length||0;
  const listening=telegramInUse();
  const x=model?.x.length||0;
  set('tg-count',count);set('x-count',x);
  set('plan',dirty?'Save changes first':listening&&chosen.Telegram?'Pause intake to scan Telegram':
    chosen.Telegram&&!info.session?'Telegram unavailable':chosen.X?'X · 24h':'Telegram only');
  for(const button of document.querySelectorAll('[data-scan]')){
    button.disabled=!!active;
    button.setAttribute('aria-pressed',String(chosen[button.dataset.scan]));
  }
  $('run-button').disabled=!!active||dirty||(!chosen.X&&!chosen.Telegram)||
    (chosen.Telegram&&(listening||!info.session||!count))||(chosen.X&&!x);
  $('hours').disabled=!!active||!chosen.Telegram;
  const scope=chosen.Telegram&&chosen.X?'Telegram + X':chosen.Telegram?'Telegram':'X';
  $('run-button').title='Scan '+scope;
  $('run-button').lastChild.textContent=chosen.Telegram&&chosen.X?'Start scan':'Scan '+scope;
  $('save-settings').disabled=!!active||!dirty;
  $('sources').inert=!!active;
  $('auto-translate').disabled=!!active||!model;
  $('review').disabled=!!active||!rows.length;
  $('translate').disabled=!!active||!info.translation||!rows.length;
  $('private-list').disabled=!!active||listening||!info.session;
  $('manage-keywords').disabled=$('edit-keywords').disabled=!!active||!model;
  $('refresh-button').disabled=!!active;
  $('runs').disabled=!!active;
  $('queue-save').disabled=!!active||queued||listening;
  for(const id of ['theme','dense','default-output','reset-columns'])$(id).disabled=!!active||!model;
  mobileSettings();
  $('telegram-start').disabled=!receivers.has('telegram')&&(listening||!!active||!info.session||info.configError||!info.receiver);
  $('brave-start').disabled=!receivers.has('brave')&&!info.routes?.some(r=>r.code==='3'&&r.ready);
  $('local-start').disabled=!receivers.has('local')&&(!info.inbox||!!active);
  set('side-status',active==='scan'?'Scanning':active==='save'?'Saving':active==='translate'?'Translating':receivers.size?'Intake active':info.session?'Ready':'No session');
  $('side-status-dot').classList.toggle('ready',!!info.session);
}
function node(tag,text,cls){
  const el=document.createElement(tag);
  if(text!=null)el.textContent=text;
  if(cls)el.className=cls;
  return el;
}
// Help is local and never invokes the action it describes.
const explanations={
  results:['Reading results','Dashboard shows fresh videos from the latest scan. Current also includes earlier results kept after incomplete or skipped sources. Archive shows fresh results from the selected run.','Views/h measures growth between readings. An asterisk marks an estimate from average views since publication. Score ranks hourly reach across the scan before filtering. X views belong to the post.','Right-click for actions or double-click a row for details. With a row focused, use the arrows to move, Space to select, Enter for details and Shift + F10 for actions.'],
  filters:['Filter saved results','Search checks captions, translations and source names. Any selected topic or keyword can match. Clear topics leaves search, feedback and visibility filters in place.','Hide duplicate X videos groups matching media. Studio and interview filtering uses local thumbnail labels. Missing or uncertain labels stay visible.'],
  scan:['Choose scan sources','Choose Telegram, X or both here. The platform buttons on the left only filter saved results. X always checks 24 hours. Telegram can check 24 or 48 hours.','Save pending settings first. Stop Telegram intake and + VK before a Telegram scan. A scan can also translate public captions if you enabled that in Settings.'],
  telegram:['Telegram intake','Publish sends the original to the inbox. Reverse first looks for a better copy using Video Source Finder, Google Lens and Qwen. If the search fails, the original may still be staged.','Start Local inbox separately for delivery. If it is already running, a staged file can move immediately. Stop Telegram intake before using + VK or scanning Telegram.'],
  inbox:['Local inbox','Keep the original Viral Scanner Telegram desktop closed. Use a dedicated folder. The receiver can process videos that were already there when you started it.','The job number selects the VideOps destination. Check the numbered folders below before starting. Stop the receiver before changing paths.'],
  mobile:['Collect X links from iPhone','Create a private broadcast channel you own and post +VK START. Copy that message link here. Never paste a bot token. Use the same marker for the + VK shortcut in Scriptable.','Only later commands are read. Keep X queue delivery stopped to collect without sending. If delivery is already running, new items can publish immediately.'],
  delivery:['Deliver the shared X queue','Brave and + VK feed one queue. Starting delivery processes existing and new items through route 3. Check the folder before confirming.','Removing a reading list entry does not cancel queued work. Stop waits for the current operation to finish.'],
  reverse:['Direct reverse search','Choose a clip from saved results. Video Source Finder downloads that clip and sends frames to Google Lens and the video to Qwen after confirmation.','Only a verified better match is saved. A shared VideOps folder can trigger further processing. Telegram Reverse uses the inbox and its numbered route instead.'],
  folders:['Folder roles','Local inbox receives staged jobs. Received holds processed local files. X and Telegram are local download folders. Reverse is the destination for direct searches.','Routes 1, 2 and 3 feed VideOps. Extra destinations are manual export folders. Changing a path does not move earlier files. Save new paths before opening them here.'],
  destination:['Default destination','This sets the initial choice in the download dialog. Check the path before confirming. VideOps folders can trigger publication. The selected-video queue downloads to local folders.'],
  columns:['Table layout','Click a heading to sort. Click again to reverse the order. Drag a metric heading to move it or drag its left edge to resize it.','With a heading focused, use Alt + Left or Right to move it or Shift + Left or Right to resize. Save changes in Settings to keep the layout.'],
  keywords:['Local keywords','Enter one phrase per line. Save keywords, then select them under Filters. Original and English text are both checked. No new scan or translation is needed.'],
  translation:['Translate captions','Translate current results requests English text for eligible public captions now. The checkbox applies to future scans. Cached translations appear alongside the original text.'],
  review:['Thumbnail review','The local model checks previews that still need a label. It does not delete videos. Turn off Hide studio & interviews under Filters to see excluded results.'],
  sources:['Choose sources','Expand Telegram or X below. Filter accounts searches the list. Add or remove names, then save changes. Removing a source changes future scans.','Choose channels requests your Telegram memberships. Stop Telegram intake and + VK first.'],
  health:['Local checks','Check again reads local files and settings. A session on disk does not guarantee access. A receiver shown here was started in this app.'],
  metrics:['Result counts','Counts refer to the loaded snapshot before filtering and grouping. Multiple attachments can share one post. Retained videos are earlier results preserved after a skipped or incomplete source.'],
  coverage:['Channel coverage','Compare messages read and videos found per source. A source may complete with zero videos. An incomplete source can have partial results.'],
  jobs:['Intake history','Counts come from recorded intake jobs. Delivery means the file reached its destination. Check the publishing service separately for public availability.'],
  published:['Original Published','Supply a public URL, an MP4 up to 1 GB, or both. The MP4 takes priority. Start search sends selected frames to Google Lens. Google Search may receive titles and optional context.','The earliest dated match is a lead. It cannot prove who recorded the original. This search does not export a file or send one to VideOps.'],
  authenticity:['AI and authenticity','Review possible AI use, staging and misleading context before comparing dates. Add a claimed event, place or date to narrow the research. Treat findings as leads, not proof.'],
  actions:['Video actions','Download MP4 starts a local download immediately. Save as lets you edit the filename and destination. Send to VideOps opens a delivery confirmation.','Translation sends a public caption to Google Translate. Relevance marks are saved locally for this attachment and appear under Filters.']
};
function installHelp(){
  for(const button of document.querySelectorAll('button[data-help]')){
    const [title,...lines]=explanations[button.dataset.help];
    const panel=node('div',null,'help-panel');
    panel.popover='auto';
    panel.id='help-'+button.dataset.help;
    panel.append(node('strong',title));
    for(const line of lines){
      const paragraph=node('p');
      for(const [index,part] of line.split(/(Video Source Finder|Viral Scanner Telegram|Google Lens|Google Translate|Save changes|Local inbox|Telegram intake|Views\/h|Score|Download MP4|route 3|VideOps)/g).entries()){
        paragraph.append(index%2?node('strong',part):part);
      }
      panel.append(paragraph);
    }
    (button.closest('dialog')||document.body).append(panel);
    button.type='button';
    button.innerHTML=uiIcon('about');
    button.setAttribute('aria-label','Help · '+title);
    button.popoverTargetElement=panel;
    button.closest('details,dialog')?.addEventListener(button.closest('details')?'toggle':'close',()=>{
      if(panel.matches(':popover-open'))panel.hidePopover();
    });
    panel.ontoggle=()=>{
      if(!panel.matches(':popover-open'))return;
      const rect=button.getBoundingClientRect();
      const left=Math.max(12,Math.min(rect.left-12,innerWidth-panel.offsetWidth-12));
      const below=rect.bottom+8;
      const top=below+panel.offsetHeight<=innerHeight-12?below:Math.max(12,rect.top-panel.offsetHeight-8);
      Object.assign(panel.style,{left:left+'px',top:top+'px'});
    };
  }
  function dismissHelp(event){
    const panel=document.querySelector('.help-panel:popover-open');
    if(panel&&!panel.contains(event.target))panel.hidePopover();
  }
  document.addEventListener('scroll',dismissHelp,true);
  window.addEventListener('resize',dismissHelp);
}
installHelp();

function folderLink(key,path){
  if(!path)return document.createTextNode('Folder unavailable');
  if(path!==info.paths?.[key]&&path!==info.defaults?.[key])return document.createTextNode(path+' · Save to enable opening');
  const button=node('button',path,'folder-link');
  button.type='button';
  button.title='Open in File Explorer';
  button.onclick=async()=>{
    if(button.disabled)return;
    button.disabled=true;
    button.parentElement.querySelector('.folder-problem')?.remove();
    try{
      await processRequest('folder',{key,expected:path},()=>{});
    }catch{
      const problem=node('span','Could not open this folder. Check the path in Manage folders.','folder-problem');
      problem.setAttribute('role','alert');button.after(problem);
    }finally{button.disabled=false;}
  };
  return button;
}
function facts(id,pairs){
  $(id).replaceChildren(...pairs.flatMap(([label,value])=>[node('dt',label),value instanceof Node?value:node('dd',value??'Unknown')]));
}
function diagnostics(){
  set('auth-status',info.session?'Existing Telegram session found. Authorization is checked when you scan.':'Connect in Viral Scanner Telegram, then refresh here.');
  set('checked','Local checks · '+stamp(Date.now()));
  facts('health',[
    ['Telegram session',info.session?'Found locally · not a network check':'Not found'],
    ['Telegram channels',model?.telegram.length],['X accounts',String(model?.x.length??0)+' · 24 hours'],
    ['Translation client',info.translation?'Installed':'Unavailable'],['Source Finder',info.finder?'Found':'Not found'],
    ['Intake configuration',info.configError?'Check shared settings':'Loaded'],
    ['Receivers started here',[...receivers.keys()].join(', ')||'None'],['Node.js',info.node]]);
  const reviewed=rows.filter(r=>r.VisualLabel&&r.VisualLabel!=='unknown').length;
  set('review-count',reviewed+' of '+rows.length+' thumbnails reviewed · '+rows.filter(r=>r.HiddenByReview).length+' hidden by default');
  set('reverse-config',info.finder?'':'Check the Video Source Finder folder in Viral Scanner Telegram.');
  set('group-config',info.reverse?'':'Check the Reverse group in Viral Scanner Telegram.');
  const reports=summary.reports||[];
  const valid=rows.filter(r=>r.PlatformScore!=null);
  const withImage=rows.filter(r=>r.ThumbnailUrl).length;
  facts('metrics',[
    ['Source',summary.legacy?'Telegram · saved public results':'X Telegram · local scan'],
    ['Scan started',summary.startedAt?stamp(summary.startedAt):'No scan yet'],
    ['X media requests',summary.xRequests??0],['X videos',rows.filter(r=>r.Platform==='X').length],['Channels completed',summary.legacy?(summary.successful??'Unknown')+' in original scan':reports.filter(r=>r.complete).length+' / '+reports.length],
    ['Incomplete channels',summary.legacy?summary.failed:reports.filter(r=>!r.complete).length],
    ['Videos',rows.length],['Thumbnails',withImage+' / '+rows.length],['English captions',rows.filter(r=>r.English).length],
    ['Thumbnails reviewed',reviewed],['Hidden by visual review',rows.filter(r=>r.HiddenByReview).length],['Provisional scores',valid.filter(r=>r.ScoreProvisional).length+' / '+valid.length],
    ['Measured growth',rows.filter(r=>r.ScoreMethod==='MEASURED_GROWTH').length],['Retained from previous scans',rows.filter(r=>r.MetricsStale).length]]);
  const groups=new Map();
  for(const row of rows)groups.set(row.ChannelName,(groups.get(row.ChannelName)||0)+1);
  const list=node('dl');
  const coverage=reports.length?reports.map(r=>[r.source,r.count+' videos · '+r.read+' messages · '+(r.reason||'Complete')]):
    [...groups].map(([name,n])=>[name,n+' saved videos']);
  for(const [a,b] of coverage)list.append(node('dt',a),node('dd',b));
  $('coverage').replaceChildren(coverage.length?list:node('p','No channel data yet.'));
  facts('jobs',Object.keys(info.jobs||{}).length?Object.entries(info.jobs):[['Recorded jobs','None found']]);
  $('direct-path').replaceChildren(info.reverseRoute?'VideOps route '+info.reverseRoute+' · May trigger delivery · ':'Save better matches to ',folderLink('reverse',info.paths?.reverse));
  const destinations=$('default-output');
  destinations.replaceChildren(new Option('Local download','local'));
  for(const item of info.routes||[])destinations.add(new Option(item.name,item.code));
  destinations.value=model?.destination||'local';
  const pathEntry=(key,path,status='')=>{
    const value=node('dd');
    value.append(status,folderLink(key,path));
    return value;
  };
  facts('routes',[
    ...['inbox','received','reverse','x','telegram'].map(k=>[locationNames[k],pathEntry(k,info.paths?.[k])]),
    ...(info.routes||[]).map(r=>[r.code+' · '+r.name,pathEntry(r.code,r.folder,r.ready?'Available · ':'Unavailable · ')])
  ]);
  $('inbox-path').replaceChildren(folderLink('inbox',info.inbox));
  $('queue-path').replaceChildren(folderLink('3',info.paths?.['3']));
}
function video(row){
  const tr=node('tr'),card=node('div',null,'video');
  tr.insertCell().append(card);
  const photo=node('div',null,'photo');
  if(row.ThumbnailUrl?.startsWith('data:image/jpeg;base64,')||/^https:\/\/pbs\.twimg\.com\//.test(row.ThumbnailUrl)){
    const img=new Image();img.loading='lazy';img.alt='';img.referrerPolicy='no-referrer';img.onerror=()=>img.replaceWith('No preview');img.src=row.ThumbnailUrl;
    photo.append(img);
  }else photo.textContent='No preview';
  if(row.DurationSeconds>0){
    const sec=Math.round(row.DurationSeconds);
    photo.append(node('span',Math.floor(sec/60)+':'+String(sec%60).padStart(2,'0')));
  }
  const pick=node('input',null,'pick-video');
  pick.type='checkbox';pick.value=row.PhysicalVideoKey;pick.checked=selectedKeys.has(pick.value);
  pick.setAttribute('aria-label','Select video from '+row.ChannelName);
  pick.onchange=()=>{if(pick.checked)selectedKeys.add(pick.value);else selectedKeys.delete(pick.value);updateQueue();};
  photo.append(pick);
  const copy=node('div',null,'caption');
  const link=original(row);
  const title=node(link?'a':'strong',row.Title||'Untitled video','title');
  title.dir='auto';title.title=title.textContent;
  if(link){title.href=row.URL;title.target='_blank';title.rel='noopener noreferrer';}
  copy.append(title);
  if(row.English){
    const line=node('div',null,'english');
    line.append(node('b','EN'),node('span',row.English));line.title=row.English;copy.append(line);
  }
  const source=node('small',row.ChannelName.replace(/^X · /,''));
  const platform=node('b','',row.Platform==='X'?'network-x':'network-tg');
  source.title=row.Platform+' · '+source.textContent;
  platform.title=row.Platform;
  platform.setAttribute('aria-label',row.Platform);
  if(row.Platform==='Telegram')platform.innerHTML=uiIcon('send');
  else platform.textContent='𝕏';
  source.prepend(platform);
  if(row.XMediaWarning)source.append(node('b','Content warning','warning-label'));
  if(row.MetricsStale)source.prepend(node('b','Previous scan · '));
  copy.append(source);card.append(photo,copy);
  const date=new Date(row.PublishedAt);
  const posted=tr.insertCell();
  posted.title=date.toLocaleString('en-GB');
  posted.textContent=date.toLocaleTimeString('en-GB',{hour:'2-digit',minute:'2-digit'});
  posted.append(node('small',date.toLocaleDateString('en-GB',{day:'2-digit',month:'short'})));
  tr.insertCell().textContent=row.Views==null?'—':fmt.format(row.Views);
  const rate=tr.insertCell(),score=tr.insertCell();
  rate.textContent=row.Rate==null?'—':fmt.format(row.Rate);
  score.textContent=row.Popularity==null?'—':row.Popularity+(row.Estimated?'*':'');
  score.title=rate.title=row.MetricsStale?'Previous scan':row.Rate==null?'No usable view count':
    (row.Estimated?'Estimated from average views since publication':'Measured growth between scans')+
    ' · '+row.PopularitySample+' observations in this scan';
  if(row.Popularity>=90)score.classList.add('top-score');
  const save=node('button',null,'save');
  save.innerHTML=uiIcon('download');save.title='Download video';
  save.setAttribute('aria-label','Download video from '+row.ChannelName);
  save.onclick=()=>choose(row);tr.insertCell().append(save);
  const cells=[...tr.cells];
  cells.forEach((cell,i)=>{
    cell.dataset.col=heads[i].dataset.col;
    if(i>=2&&i<=4)cell.dataset.label=sortNames[i];
  });
  for(const i of model.order)cells[5].before(cells[i]);
  tr.dataset.key=row.PhysicalVideoKey;
  bindVideo(tr,row);
  return tr;
}
function render(){
  const query=$('query').value.trim().toLowerCase();
  const sort=$('sort').value;
  heads.slice(0,5).forEach((th,i)=>th.setAttribute('aria-sort',contentKeys[i]===sort.slice(0,-1)?
    (sort.endsWith('+')?'ascending':'descending'):'none'));
  const mark=$('feedback').value;
  const current=$('view-current').classList.contains('active');
  const pending=!$('view-archive').classList.contains('active')&&(summary.archive||(!current&&waitingForScan));
  const matches=rows.filter(r=>!pending&&(current||!r.MetricsStale)&&(!mark||(r.Decision||'unmarked')===mark)&&topicMatches(r)&&(!$('filter').checked||!r.HiddenByReview)&&
    (!query||[r.Title,r.English,r.ChannelName,r.TelegramUsername].some(t=>t?.toLowerCase().includes(query))));
  matches.sort(compareVideos);
  const all=videoGroups(matches).map(group=>group[0]);
  const visible=all.filter(r=>platformView==='All'||r.Platform===platformView);
  set('count',all.length);
  set('only-tg',all.filter(r=>r.Platform==='Telegram').length);
  set('only-x',all.filter(r=>r.Platform==='X').length);
  set('topic-label',topics.size?'Filters · '+topics.size:'Filters');
  set('last-run',summary.startedAt?'Last scan '+stamp(summary.startedAt):'');
  set('empty',pending?(active==='scan'?'Scanning for new videos…':'No results loaded for this scan.'):
    !current&&summary.allFailed?'No sources completed. Previous results are in Current and Archive.':
    !current&&!rows.some(r=>!r.MetricsStale)?'No videos in this scan.':rows.length?'No videos match your filters.':'No videos available yet.');
  $('empty').hidden=!!visible.length;
  $('grid-selection').hidden=!table.classList.contains('grid')||!visible.length;
  $('rows').closest('.table-card').hidden=!visible.length;
  const keys=new Set(visible.map(r=>r.PhysicalVideoKey));
  for(const id of selectedKeys)if(!keys.has(id))selectedKeys.delete(id);
  page=visible;cursor=0;$('rows').replaceChildren();more();
  $('rows').closest('.table-card').scrollTop=0;
  $('results').hidden=false;updateQueue();
}
function choose(row,custom=false,delivery=false){
  if(active||telegramInUse())return notice('Finish the current task and stop Telegram or + VK intake before saving.');
  selection=row;
  $('save-video').returnValue='';
  $('name-field').hidden=!custom;
  $('filename').required=custom;
  $('filename').value=custom?(row.English||row.Title||'Video').replace(/[<>:"/\\|?*\x00-\x1F]/g,' ').slice(0,115).trim():'';
  set('save-title',custom?'Save as':delivery?'Send to VideOps':'Download video');
  set('confirm-save',custom?'Save MP4':delivery?'Send to VideOps':'Download video');
  set('selected-title',row.English||row.Title);
  const menu=$('destination');
  menu.replaceChildren(new Option('Local download','local'));
  if(delivery)menu.replaceChildren();
  for(const r of info.routes||[]){
    if(delivery&&r.code.startsWith('extra'))continue;
    const option=new Option(r.code.startsWith('extra')?r.name:r.code+' · '+r.name,r.code);option.disabled=!r.ready;menu.add(option);
  }
  if(!delivery&&[...menu.options].some(o=>o.value===model.destination&&!o.disabled))menu.value=model.destination;
  if(delivery){menu.selectedIndex=[...menu.options].findIndex(o=>!o.disabled);}
  if(delivery&&!menu.value)return notice('No VideOps folder is available.');
  menu.onchange=()=>{
    const local=menu.value==='local';
    const key=local?row.Platform.toLowerCase():menu.value;
    $('destination-note').replaceChildren(node('strong',local?'Save to ':'Delivery may start processing in '),folderLink(key,info.paths?.[key]));
  };
  menu.onchange();$('save-video').showModal();
}
$('save-video').onclose=()=>{
  if($('save-video').returnValue==='save'&&selection)runTask('save',{key:selection.PhysicalVideoKey,code:$('destination').value,name:$('name-field').hidden?null:$('filename').value.trim()});
  selection=null;
};
function issues(reports){
  const failed=reports.filter(r=>!r.complete);
  $('issues').hidden=!failed.length;
  $('issues').querySelector('summary').textContent=failed.length+' incomplete channels';
  $('issues').querySelector('ul').replaceChildren(...failed.map(r=>{
    const li=document.createElement('li');
    li.textContent=r.source+' · '+r.reason+' · '+r.count+' videos';
    return li;
  }));
}
async function runTask(action,fields={}){
  if(active)return;
  if(summary.archive&&!['current','scan'].includes(action))fields.archive=summary.archive;
  active=action;controls();
  if(action==='scan'){
    $('sort').value='Rate-';
    waitingForScan=true;
    selectedKeys.clear();closeActions();
    platformView='All';
    for(const button of document.querySelectorAll('[data-show]'))button.setAttribute('aria-pressed',String(button.dataset.show==='All'));
    render();
  }
  const transfer=action==='save'?[...$('rows').rows].find(r=>r.dataset.key===fields.key)?.querySelector('.save'):null;
  if(transfer){transfer.disabled=true;transfer.classList.add('transferring');transfer.title='Saving video';}
  const next=[];
  let tgDone=0,xDone=0,tgStatus='',xStatus='';
  let meta,reason,delivered=false;
  if(['scan','translate','review'].includes(action)){
    hideProgress=false;
    $('progress').hidden=false;$('progress').removeAttribute('value');
    scanMessage(action==='scan'?'Connecting to selected platforms…':action==='review'?'Reviewing thumbnails…':'Checking English translations…');
  }
  if(action==='save')notice('Saving video…');
  else if(!dirty&&model)notice('');
  function event(e){
    switch(e.type){
      case 'error':reason=e.reason;break;
      case 'summary':meta=e;break;
      case 'row':next.push(e.row);break;
      case 'marked':{
        const row=rows.find(r=>r.PhysicalVideoKey===e.key);
        if(row)row.Decision=e.decision;
        if($('feedback').value)render();
        notice(e.decision==='relevant'?'Marked relevant':e.decision?'Marked not relevant':'Feedback cleared');
        break;
      }
      case 'saved':delivered=e.path||true;break;
      case 'failures':issues(e.reports);break;
      case 'reverseProgress':notice(e.stage+' · '+(e.hits||0)+' hits · '+(e.verified||0)+' verified');break;
      case 'reverseResult':notice('');showReverse(e);break;
      case 'review':
      case 'translating':
        $('progress').max=e.total;$('progress').value=e.done;
        scanMessage((e.type==='review'?'Reviewing thumbnails · ':'Translating · ')+e.done+' / '+e.total);break;
      case 'channel':case 'xprogress':case 'previews':
        if(e.type==='xprogress'){
          xDone=e.done;xStatus='X '+e.done+'/'+e.total+' · '+e.videos+' videos';
        }else if(e.type==='channel'){
          tgDone=e.index-(e.complete||e.reason?0:1);tgStatus='Telegram '+tgDone+'/'+e.total+' · '+e.videos+' videos';
        }else tgStatus='Telegram previews '+e.done+'/'+e.total;
        $('progress').max=(fields.telegram?model.telegram.length:0)+(fields.x?model.x.length:0);
        $('progress').value=xDone+tgDone;
        scanMessage([tgStatus,xStatus].filter(Boolean).join('     /     '));break;
    }
  }
  try{
    await processRequest('scanner',{action,...fields},event);
    if(action==='reverse'||action==='feedback')return;
    if(action==='save'){
      if(!delivered)throw Error();
      notice(typeof delivered==='string'?'Saved to '+delivered:'Video saved or already delivered.');return true;
    }
    if(!meta||meta.total!==next.length)throw Error();
    if(action==='scan'||action==='current')selectedKeys.clear();
    if(action==='current'&&meta.summary.archive&&!$('view-archive').classList.contains('active')){
      if(summary.archive){active='';await runTask('current');}
      return;
    }
    if(action==='scan'||(action==='current'&&!meta.summary.archive))waitingForScan=false;
    summary=meta.summary;rows=next;info=meta.health;historyChoices();
    issues(summary.reports);render();diagnostics();
    scanMessage(summary.translationFailures?'Some captions could not be translated. Originals are shown.':'',true);
    if(summary.reviewFailed)scanMessage('Thumbnail review unavailable. Unreviewed videos remain visible.',true);
    if(action==='scan'&&!summary.reviewFailed&&!summary.translationFailures)scanMessage(summary.reports.filter(r=>r.complete).length+
      ' / '+summary.reports.length+' channels complete · '+rows.filter(r=>r.MetricsStale).length+' retained in Current',true);
  }catch{
    const messages={folder:'Folder unavailable. Check Manage folders in Intake.',filename:'Choose a valid Windows filename of up to 120 characters.',review:'Review interrupted. Saved labels are kept. Refresh to reload them.',asset:'The selected X video is not available from its original media URL.',exists:'This video is already in your X download folder.',translation:'Translation client unavailable. Check Diagnostics.',session:'Open Viral Scanner Telegram to restore the connection.',busy:'The shared receiver is busy. Stop intake before retrying.',
      conflict:'Sources changed in another window. Reopen this app.',allFailed:'No channels completed. Previous results were kept.'};
    notice(messages[reason]||(action==='reverse'?'Reverse search failed. Check Video Source Finder and the selected video.':action==='save'?'Save failed. Check the destination before retrying.':
      action==='scan'?'Scan failed. Check the Telegram connection and refresh.':'Could not load results. Check Diagnostics.'));
    scanMessage('');
  }finally{
    if(transfer){transfer.disabled=false;transfer.classList.remove('transferring');transfer.title='Download video';}
    active='';$('progress').hidden=true;controls();
    if(summary.archive&&['view-dashboard','view-current'].some(id=>$(id).classList.contains('active'))&&action!=='current')runTask('current');
  }
}
async function check(){
  try{await processRequest('scanner',{action:'health'},e=>{if(e.type==='health')info=e.health;});diagnostics();controls();}
  catch{notice('Unable to check local components.');}
}
async function receiver(kind){
  const button=$(kind+'-start'),label=kind+'-state';
  if(receivers.has(kind)){
    button.disabled=true;set(label,'Stopping after the current operation…');
    await receivers.get(kind)?.();return;
  }
  const mobile=kind==='mobile';
  const link=mobile?$('mobile-link').value.trim():undefined;
  const destination=kind==='brave'?info.routes?.find(r=>r.code==='3'&&r.ready)?.folder:null;
  if(kind==='brave'&&!destination)return notice('Check route 3 in Manage folders.');
  if(!confirm(mobile?'Read +VK commands after the linked marker in your own private channel? This adds X IDs to the shared queue. If delivery is active, videos may publish immediately.':kind==='brave'?'Process all queued and new X videos from Brave and + VK? Delivery may start publishing to YouTube + Telegram. Folder: '+destination:kind==='local'?'Start local intake in '+info.inbox+'? All videos here may be archived, moved and delivered.':
    'Start Telegram intake? New group videos may be downloaded, processed and sent to VideOps.'))return;
  let failure='',lastMobile='';
  receivers.set(kind,null);controls();button.disabled=true;set(label,'Starting…');
  try{
    await processRequest('scanner',{action:'intake',kind,destination,link},event=>{
      if(event.type==='error')failure=({
        busy:'Telegram session or receiver already in use.',
        mobileLink:'Use a private +VK START message link.',
        mobileOwner:'Use a private broadcast channel owned by this Telegram account.',
        mobileMarker:'Original +VK START message missing. Check the link and spelling.',
        mobileState:'Queue checkpoint unavailable. Check it before retrying.',
        session:'Telegram connection unavailable.'
      })[event.reason]||'Receiver unavailable. Check the connection and restart manually.';
      if(event.type==='intake'){
        if(mobile&&event.phase.startsWith('Listening'))lastMobile=event.phase;
        set(label,mobile?event.phase:event.phase.replaceAll('_',' ').toLowerCase());
        if(event.phase.startsWith('SEARCH'))set('reverse-state','Searching · '+(event.hits||0)+' hits · '+(event.verified||0)+' verified');
        else if(['SAVED','DELIVERED','HELD','STOPPED'].includes(event.phase))set('reverse-state',event.phase.toLowerCase());
      }
    },end=>{
      receivers.set(kind,end);button.disabled=false;button.textContent='Stop';
    });
    set(label,lastMobile?lastMobile.replace('Listening','Stopped'):'Stopped');
  }catch{set(label,failure||'Could not run intake. Check the original receiver and shared settings.');}
  finally{
    receivers.delete(kind);button.disabled=false;button.textContent=mobile?'Start + VK':kind==='local'?'Start inbox':kind==='brave'?'Start delivery':'Start intake';controls();check();
  }
}
for(const button of document.querySelectorAll('[data-scan]'))button.onclick=()=>{
  const key=button.dataset.scan;
  chosen[key]=!chosen[key];
  if(!chosen.Telegram&&!chosen.X)chosen[key==='X'?'Telegram':'X']=true;
  controls();
};
for(const button of document.querySelectorAll('[data-show]'))button.onclick=()=>{
  platformView=button.dataset.show;
  for(const other of document.querySelectorAll('[data-show]'))other.setAttribute('aria-pressed',String(other===button));
  render();
};
for(const [group,terms] of Object.entries(xTopics)){
  $('topic-list').append(node('strong',group));
  for(const name of Object.keys(terms)){
    const label=node('label'),input=node('input');input.type='checkbox';
    input.onchange=()=>{if(input.checked)topics.add(name);else topics.delete(name);render();};
    label.append(input,name);$('topic-list').append(label);
  }
}
function topicMatches(row){
  if(!topics.size)return true;
  const text=' '+foldX(row.Title+' '+row.English)+' ';
  return [...topics].some(name=>name.startsWith('custom:')?(!!foldX(name.slice(7))&&text.includes(foldX(name.slice(7)))):matchesX({key:name.toLowerCase(),name},text,row,row.Title));
}
$('clear-topics').onclick=()=>{topics.clear();for(const box of $('topics').querySelectorAll('#topic-list input, #my-options input'))box.checked=false;render();};
$('duplicates').onchange=render;
document.addEventListener('click',e=>{
  for(const id of ['topics','scope','issues'])if(!$(id).contains(e.target))$(id).open=false;
});
document.addEventListener('keydown',e=>{if(e.key==='Escape'&&!document.querySelector('dialog[open],.help-panel:popover-open')){
  for(const id of ['topics','scope','issues'])if($(id).open){
    $(id).open=false;$(id).querySelector('summary').focus();
  }
}});
$('save-settings').onclick=()=>load('save');
$('feedback').onchange=$('sort').onchange=$('filter').onchange=render;
$('layout').onclick=()=>{
  const grid=table.classList.toggle('grid');
  $('grid-selection').hidden=!grid||!page.length;
  $('layout').setAttribute('aria-pressed',String(grid));
  $('layout').title=grid?'Switch to list':'Switch to grid';
  $('layout').setAttribute('aria-label',$('layout').title);
  $('layout').innerHTML=uiIcon(grid?'columns':'dashboard');
  table.scrollTop=0;
};
$('query').oninput=render;
$('auto-translate').onchange=()=>{model.translate=$('auto-translate').checked;dirty=true;controls();notice('Unsaved preferences');};
$('refresh-button').onclick=()=>runTask('current');
$('run-button').onclick=()=>runTask('scan',{revision:model.revision,hours:Number($('hours').value),telegram:chosen.Telegram,x:chosen.X,translate:model.translate});
$('translate').onclick=()=>{show('dashboard');runTask('translate');};
$('recheck').onclick=check;
for(const kind of ['local','telegram','brave','mobile'])$(kind+'-start').onclick=()=>receiver(kind);
// Row actions are attached to the physical attachment, never a sorted row index.
const actions=$('video-actions');
let contextTarget;
function closeActions(focus=false){
  actions.hidden=true;
  if(focus)contextTarget?.focus({preventScroll:true});
}
function detail(row){
  set('full-title',row.Title);set('full-english',row.English||'');
  facts('detail-fields',[
    ['Platform',row.Platform],['Channel',row.ChannelName],['Published',new Date(row.PublishedAt).toLocaleString('en-GB')],
    ['Duration',row.DurationSeconds==null?'Unknown':Math.round(row.DurationSeconds)+' s'],
    [row.Platform==='X'?'Post views':'Views',row.Views==null?'Unavailable':fmt.format(row.Views)],['Views per hour',row.Rate==null?'Unavailable':fmt.format(row.Rate)],
    ['Score',row.Popularity==null?'Unavailable':row.Popularity+' / 100'],
    ['Rate basis',row.Rate==null?'Unavailable':row.Estimated?'Average since publication':'Growth between scans'],
    ['Scan sample',row.PopularitySample],
    ['Channel score',row.PlatformScore==null?'Unknown':row.PlatformScore+(row.ScoreProvisional?' · provisional':'')],
    ['Channel sample',row.ScoreSampleSize],['Channel method',row.ScoreMethod==='MEASURED_GROWTH'?'Measured growth':'Average views per hour'],
    ['Last measurement',stamp(row.MetricsObservedAt)],['Thumbnail review',row.VisualLabel||'Unknown'],
    ['Media warning',row.XMediaWarning?'Flagged':'No flag received'],['Post',row.XPostId||row.TelegramMessageId],
    ['Attachment',row.PhysicalVideoKey]]);
  $('details-link').hidden=!original(row);
  $('details-link').href=original(row);
  $('detail-view').showModal();
}
function original(row){
  return /^https:\/\/(?:x\.com\/\w+\/status\/\d+\/video\/\d+|t\.me\/(?:[A-Za-z0-9_]+|c\/\d+)\/\d+)$/.test(row.URL)?row.URL:'';
}
function askReverse(row){
  if(active||telegramInUse()||receivers.has('brave'))return notice('Stop Telegram, + VK and X queue intake and wait for active tasks to finish.');
  if(!info.finder)return notice('Video Source Finder is unavailable. Check Diagnostics.');
  $('reverse-folder').replaceChildren(info.reverseRoute?'VideOps '+info.reverseRoute+' · ':'Output folder · ',folderLink('reverse',info.paths?.reverse));
  set('reverse-title',row.English||row.Title);
  const dialog=$('reverse-confirm');
  dialog.returnValue='';
  dialog.onclose=()=>{
    if(dialog.returnValue==='search')runTask('reverse',{key:row.PhysicalVideoKey,folder:info.paths?.reverse});
  };
  dialog.showModal();
}
function openActions(row,tr,x,y){
  contextTarget=tr;
  actions.replaceChildren();
  const add=(icon,label,fn)=>{
    const button=node('button');
    button.type='button';button.setAttribute('role','menuitem');
    if(icon==='download'||icon==='search'||icon==='check')button.dataset.group='start';
    button.innerHTML=uiIcon(icon);button.append(label);
    if(icon==='download'||label==='Translate to English'){
      button.append(node('span',icon==='download'?'Starts now':'Google Translate','menu-hint'));
    }
    button.onclick=()=>{closeActions(true);fn();};
    actions.append(button);
  };
  add('eye','Details',()=>detail(row));
  if(original(row))add('external','Open original',()=>{
    const anchor=node('a');anchor.href=original(row);anchor.target='_blank';
    anchor.rel='noopener noreferrer';anchor.click();
  });
  add('download','Download MP4',()=>{
    if(active||telegramInUse())return notice('Finish the active task first.');
    runTask('save',{key:row.PhysicalVideoKey,code:'local'});
  });
  add('file','Save as…',()=>choose(row,true));
  add('send','Send to VideOps…',()=>choose(row,false,true));
  add('search','Reverse video search…',()=>askReverse(row));
  if(!row.TranslationCached&&row.TelegramSourceType!=='private'&&!row.TelegramSourceKey?.startsWith('c/'))
    add('layers','Translate to English',()=>runTask('translate',{key:row.PhysicalVideoKey}));
  const mark=decision=>runTask('feedback',{key:row.PhysicalVideoKey,decision});
  if(row.Decision!=='relevant')add('check','Mark relevant',()=>mark('relevant'));
  if(row.Decision!=='irrelevant')add('x','Mark not relevant',()=>mark('irrelevant'));
  if(row.Decision)add('layers','Clear feedback',()=>mark(''));
  actions.hidden=false;
  actions.style.left=Math.max(6,Math.min(x,innerWidth-actions.offsetWidth-8))+'px';
  actions.style.top=Math.max(6,Math.min(y,innerHeight-actions.offsetHeight-8))+'px';
  actions.firstElementChild.focus({preventScroll:true});
}
function bindVideo(tr,row){
  tr.tabIndex=0;
  tr.setAttribute('aria-keyshortcuts','Space Enter Shift+F10');
  tr.oncontextmenu=e=>{e.preventDefault();openActions(row,tr,e.clientX,e.clientY);};
  tr.onkeydown=e=>{
    if(e.target!==tr)return;
    if(e.key==='Enter'){e.preventDefault();detail(row);}
    if(e.key===' '){e.preventDefault();if(!e.repeat)tr.querySelector('.pick-video').click();}
    if(['ArrowDown','ArrowUp','ArrowLeft','ArrowRight'].includes(e.key)){
      const grid=table.classList.contains('grid');
      const horizontal=e.key==='ArrowRight'||e.key==='ArrowLeft';
      if(!grid&&horizontal)return;
      e.preventDefault();
      const columns=grid&&!horizontal?getComputedStyle(tr.parentElement).gridTemplateColumns.split(' ').length:1;
      const index=tr.sectionRowIndex+(['ArrowDown','ArrowRight'].includes(e.key)?columns:-columns);
      if(index>=cursor&&cursor<page.length)more();
      $('rows').rows[index]?.focus();
    }
    if(e.key==='ContextMenu'||(e.shiftKey&&e.key==='F10')){
      e.preventDefault();const box=tr.getBoundingClientRect();openActions(row,tr,box.left+60,box.top+18);
    }
  };
  tr.ondblclick=e=>{if(!e.target.closest('button,a,input'))detail(row);};
}
actions.onkeydown=e=>{
  if(e.key==='Escape'||e.key==='Tab'){closeActions(true);return;}
  if(e.key==='Home'||e.key==='End'){
    e.preventDefault();(e.key==='Home'?actions.firstElementChild:actions.lastElementChild).focus();return;
  }
  if(!['ArrowDown','ArrowUp'].includes(e.key))return;
  e.preventDefault();
  const next=e.key==='ArrowDown'?e.target.nextElementSibling||actions.firstElementChild:e.target.previousElementSibling||actions.lastElementChild;
  next.focus();
};
document.addEventListener('pointerdown',e=>{if(!actions.contains(e.target))closeActions();});
table.addEventListener('scroll',()=>closeActions());
window.addEventListener('blur',()=>closeActions());
function showReverse(result){
  const summary=result.status.replaceAll('_',' ').toLowerCase()+' · '+(result.hits||0)+' hits · '+(result.verified||0)+' verified';
  set('reverse-state',summary);set('reverse-status',summary);
  set('reverse-output',result.output?'Saved locally: '+result.output:'No new file was saved.');
  if(result.output&&info.paths?.reverse)$('reverse-output').append(node('br'),'Output folder · ',folderLink('reverse',info.paths.reverse));
  const list=$('matches');list.replaceChildren();
  for(const item of result.items||[]){
    const li=node('li',item.reason||'Checked');
    const link=node(item.link?'a':'span',item.platform||'Source');
    if(item.link){link.href=item.link;link.target='_blank';link.rel='noopener noreferrer';}
    li.prepend(link);list.append(li);
  }
  $('reverse-results').showModal();
}
$('review').onclick=()=>{show('dashboard');runTask('review');};
function listChoices(){
  const query=$('pick-query').value.trim().toLowerCase();
  const matches=rows.filter(r=>[r.Title,r.English,r.ChannelName,r.Platform].some(t=>t?.toLowerCase().includes(query)));
  const list=$('pick-list');
  list.replaceChildren();
  if(!matches.length)list.append(node('p','No matching videos'));
  let index=0;
  function moreChoices(){
    for(const row of matches.slice(index,index+30)){
      const button=node('button',row.English||row.Title||'Video');
      button.type='button';
      button.prepend(node('small',row.Platform+' · '+row.ChannelName));
      button.onclick=()=>{$('picker').close();askReverse(row);};
      list.append(button);
    }
    index+=30;
    if(index<matches.length){
      const next=node('button','Show more');next.type='button';
      next.onclick=()=>{next.remove();moreChoices();};list.append(next);
    }
  }
  moreChoices();list.scrollTop=0;
}
$('pick-query').oninput=listChoices;
$('pick-reverse').onclick=()=>{
  $('pick-query').value='';listChoices();$('picker').showModal();$('pick-query').focus();
};

function customTopics(){
  $('custom-topics').value=model.keywords.join('\n');
  $('my-options').replaceChildren();
  set('keyword-count',model.keywords.length+' saved · Filter original and English captions without a new scan.');
  if(!model.keywords.length)$('my-options').append(node('p','Add your own words or phrases here.'));
  for(const key of topics)if(key.startsWith('custom:')&&!model.keywords.includes(key.slice(7)))topics.delete(key);
  if(model.keywords.length){
    const box=node('div');box.id='custom-options';
    for(const word of model.keywords){
      const label=node('label'),check=node('input'),key='custom:'+word;
      check.type='checkbox';check.checked=topics.has(key);
      check.onchange=()=>{if(check.checked)topics.add(key);else topics.delete(key);render();};
      label.append(check,word);box.append(label);
    }
    $('my-options').append(box);
  }
  if(rows.length)render();
}
$('manage-keywords').onclick=$('edit-keywords').onclick=()=>{
  if(active||!model)return;
  $('custom-topics').value=model.keywords.join('\n');
  set('keyword-error','');
  $('keyword-editor').showModal();$('custom-topics').focus();
};
$('save-keywords').onclick=async()=>{
  const keys=new Map();
  for(const line of $('custom-topics').value.split(/\r?\n/)){
    const word=line.trim();
    if(!word)continue;
    const token=foldX(word);
    if(!token)return set('keyword-error','Use a word or phrase, not punctuation alone.');
    if(!keys.has(token))keys.set(token,word);
  }
  $('save-keywords').disabled=true;
  try{
    const saved=await sources('save',{...persisted,keywords:[...keys.values()]});
    persisted=structuredClone(saved);
    model.keywords=saved.keywords;model.revision=saved.revision;
    customTopics();$('keyword-editor').close();
    notice('Keywords saved. Select them in Filters.');
  }catch{set('keyword-error','Could not save keywords. Check whether another window changed Settings.');}
  finally{$('save-keywords').disabled=false;}
};
$('private-list').onclick=async()=>{
  if(active||telegramInUse())return;
  active='dialogs';controls();
  const options=$('private-options');options.replaceChildren();
  try{
    await processRequest('scanner',{action:'dialogs'},event=>{
      if(event.type!=='dialog'||model.telegram.includes(event.id))return;
      const label=node('label',null,'split'),box=node('input');box.type='checkbox';box.value=event.id;
      label.append(event.name,box);options.append(label);
    });
    if(!options.childElementCount)options.append(node('p','No additional private channels found.'));
    $('private-picker').returnValue='';$('private-picker').showModal();
  }catch{notice('Unable to read channels. Check the Telegram session.');}
  finally{active='';controls();}
};
$('private-picker').onclose=()=>{
  if($('private-picker').returnValue==='add'){
    for(const input of $('private-options').querySelectorAll('input:checked')){
      if(!model.telegram.includes(input.value)){model.telegram.push(input.value);dirty=true;}
    }
    editors.get('telegram')?.();controls();
  }
  $('private-options').replaceChildren();
};
const contentKeys=['Title','PublishedAt','Views','Rate','Popularity','ChannelName','DurationSeconds'];
const sortNames=['Video','Published','Views','Views/h','Score','Channel','Duration'];
const alphabet=new Intl.Collator(undefined,{numeric:true,sensitivity:'base'});
const heads=[...$('rows').closest('table').tHead.rows[0].cells];
heads.forEach((th,i)=>{
  th.scope='col';
  th.dataset.col=i===5?'Download':contentKeys[i];
});
const selectedKeys=new Set();
let dragIndex,queued=false,waitingForScan=false;
function setOrder(key,ascending){
  $('sort').value=key+(ascending?'+':'-');render();
}
function compareVideos(a,b){
  const key=$('sort').value.slice(0,-1);
  const metric=key==='Popularity'?'Rate':key;
  const x=a[metric],y=b[metric];
  if(x==null||y==null)return Number(x==null)-Number(y==null);
  const diff=key==='PublishedAt'?Date.parse(x)-Date.parse(y):
    ['Title','ChannelName'].includes(key)?alphabet.compare(x,y):Number(x)-Number(y);
  return ($('sort').value.endsWith('+')?1:-1)*diff;
}
function preferences(){
  document.body.dataset.colour=model.theme;
  document.body.classList.toggle('compact-rows',model.dense);
  $('theme').value=model.theme;$('dense').checked=model.dense;
  table.style.setProperty('--table-min',(420+model.order.reduce((sum,i)=>sum+(model.widths[i-1]||108),0))+'px');
  for(const i of model.order){
    heads[i].style.width=model.widths[i-1]?model.widths[i-1]+'px':'';
    heads[5].before(heads[i]);
  }
}
function changedLayout(){
  dirty=true;preferences();controls();notice('Layout changed. Save changes in Settings to keep it.');
}
$('reset-columns').onclick=()=>{model.widths=[];model.order=[1,2,3,4];changedLayout();render();};
$('dense').onchange=()=>{model.dense=$('dense').checked;changedLayout();};
$('theme').onchange=()=>{model.theme=$('theme').value;changedLayout();};
$('default-output').onchange=()=>{model.destination=$('default-output').value;dirty=true;controls();};
$('sort').replaceChildren();
contentKeys.forEach((key,i)=>{
  const text=i===0||i===5;
  for(const asc of [text,!text]){
    const label=i===1?(asc?'Oldest first':'Most recent'):sortNames[i]+' '+(text?(asc?'A–Z':'Z–A'):(asc?'↑':'↓'));
    $('sort').add(new Option(label,key+(asc?'+':'-')));
  }
  if(i>4)return;
  const th=heads[i],button=node('button',sortNames[i],'sort-link');
  if(i===0)th.replaceChildren($('select-page'));else th.replaceChildren();
  th.append(button);
  button.onclick=()=>setOrder(key,$('sort').value.slice(0,-1)===key?$('sort').value.endsWith('-'):text);
  th.onclick=e=>{if(e.target===th)button.click();};
  if(i===0)return;
  button.setAttribute('aria-keyshortcuts','Alt+ArrowLeft Alt+ArrowRight Shift+ArrowLeft Shift+ArrowRight');
  button.title='Sort · Drag to move · Alt + Left/Right moves · Shift + Left/Right resizes';
  button.onkeydown=e=>{
    if(!['ArrowLeft','ArrowRight'].includes(e.key)||(!e.altKey&&!e.shiftKey))return;
    e.preventDefault();
    const step=e.key==='ArrowLeft'?-1:1;
    if(e.shiftKey){
      model.widths=heads.slice(1,5).map(h=>h.offsetWidth);
      model.widths[i-1]=Math.min(280,Math.max(85,th.offsetWidth+step*8));
    }else{
      const at=model.order.indexOf(i);
      if(at+step<0||at+step>=model.order.length)return;
      model.order.splice(at,1);model.order.splice(at+step,0,i);
    }
    changedLayout();render();button.focus();
  };
  button.draggable=true;
  button.ondragstart=e=>{dragIndex=i;e.dataTransfer.setData('text/plain',key);};
  button.ondragend=()=>{dragIndex=null;document.querySelectorAll('.drop-target').forEach(el=>el.classList.remove('drop-target'));};
  th.ondragover=e=>{if(dragIndex){e.preventDefault();th.classList.add('drop-target');}};
  th.ondragleave=e=>{if(!th.contains(e.relatedTarget))th.classList.remove('drop-target');};
  th.ondrop=e=>{
    th.classList.remove('drop-target');e.preventDefault();if(!dragIndex)return;
    const order=model.order,at=order.indexOf(i);
    order.splice(order.indexOf(dragIndex),1);order.splice(at,0,dragIndex);dragIndex=null;
    changedLayout();render();
  };
  const grip=node('span',null,'col-grip');th.append(grip);
  grip.onpointerdown=e=>{
    if(e.button!==0)return;
    e.preventDefault();grip.setPointerCapture(e.pointerId);
    const start=e.clientX,width=th.offsetWidth;
    grip.onpointermove=event=>{th.style.width=Math.max(85,Math.min(280,width+start-event.clientX))+'px';};
    grip.onlostpointercapture=()=>{
      grip.onpointermove=null;
      if(th.offsetWidth===width)return;
      model.widths=heads.slice(1,5).map(h=>h.offsetWidth);changedLayout();
    };
  };
});
$('sort').value='Rate-';
function updateQueue(){
  const count=selectedKeys.size;
  $('queue').hidden=!count;
  $('queue-save').disabled=!!active||queued||telegramInUse();
  $('queue-clear').disabled=queued;
  set('queue-count',count+' selected');
  for(const id of ['select-page','select-grid']){
    $(id).checked=!!page.length&&count===page.length;
    $(id).indeterminate=count>0&&count<page.length;
  }
  for(const input of document.querySelectorAll('.pick-video'))input.checked=selectedKeys.has(input.value);
}
$('select-grid').onchange=$('select-page').onchange=e=>{
  selectedKeys.clear();
  if(e.target.checked)for(const r of page)selectedKeys.add(r.PhysicalVideoKey);
  updateQueue();
};
$('queue-clear').onclick=()=>{selectedKeys.clear();updateQueue();};
$('queue-save').onclick=async()=>{
  if(queued||active||telegramInUse())return;
  const keys=[...selectedKeys];
  if(!confirm('Download '+keys.length+' videos to the local folders? Existing files will be kept.'))return;
  queued=true;
  let completed=0;
  try{
    for(const [index,key] of keys.entries()){
      set('queue-count','Downloading '+(index+1)+' of '+keys.length);
      const ok=await runTask('save',{key,code:'local'});
      if(ok){completed++;selectedKeys.delete(key);}
    }
  }finally{queued=false;updateQueue();notice(completed+' saved · '+(keys.length-completed)+' unsuccessful');}
};
function historyChoices(){
  const runs=$('runs');
  runs.replaceChildren(new Option('Latest scan',''));
  for(const time of summary.history||[])runs.add(new Option(stamp(time),String(time)));
  runs.value=String(summary.archive||'');
  set('archive-note',runs.length===1?'Previous runs appear after the next scan.':'Last 30 days');
}
$('runs').onchange=()=>runTask('current',{archive:Number($('runs').value)||null});
const locationNames={inbox:'Local inbox · Telegram intake',received:'Received · local files',reverse:'Reverse search results',x:'X downloads',telegram:'Telegram downloads',1:'1 · Telegram',2:'2 · YouTube',3:'3 · YouTube + Telegram'};
let draft;
function editPaths(){
  if(active||receivers.size||dirty)return notice('Save changes and stop active tasks before editing folders.');
  draft={...model.paths};set('folder-error','');drawPaths();$('folders').showModal();
}
async function pickFolder(id){
  try{
    const path=await Neutralino.os.showFolderDialog('Choose '+(locationNames[id]||'an export destination'));
    if(path){draft[id]=path;drawPaths();}
  }catch{set('folder-error','Could not open the folder picker.');}
}
function drawPaths(){
  set('folder-error','');
  const comparable=id=>String(draft[id]||info.defaults?.[id]||'').replaceAll('/','\\').toLowerCase();
  const shared=['1','2','3'].find(id=>comparable('reverse')&&comparable(id)===comparable('reverse'));
  set('shared-route',shared?'Reverse uses VideOps '+locationNames[shared]+'. New matches can trigger processing.':'');
  const list=$('folder-list');list.replaceChildren();
  for(const id of ['inbox','received','reverse','x','telegram','1','2','3',...Object.keys(draft).filter(k=>k.startsWith('extra'))]){
    const row=node('div',null,'split'),copy=node('div');
    const pathLine=node('p');
    pathLine.append(folderLink(id,draft[id]||info.defaults?.[id]));
    copy.append(node('strong',locationNames[id]||'Extra destination'),pathLine);
    const change=node('button','Change','secondary');change.type='button';change.onclick=()=>pickFolder(id);
    row.append(copy,change);
    if(draft[id]){
      const reset=node('button',id.startsWith('extra')?'Remove':'Reset','secondary');
      reset.type='button';reset.onclick=()=>{delete draft[id];drawPaths();};row.append(reset);
    }
    list.append(row);
  }
}
$('edit-folders').onclick=$('manage-paths').onclick=editPaths;
$('add-output').onclick=()=>pickFolder('extra'+Date.now());
$('save-paths').onclick=async()=>{
  if(active||receivers.size)return;
  const next={...model,paths:draft};
  if(next.destination.startsWith('extra')&&!draft[next.destination])next.destination='local';
  $('save-paths').disabled=true;
  try{
    model=await sources('save',next);persisted=structuredClone(model);
    $('folders').close();await check();notice('Folders saved for this installation.');
  }catch(err){
    set('folder-error',err.message==='conflict'?'Settings changed. Reopen before editing.':err.message==='routes'?'Use different folders for VideOps routes 1, 2 and 3.':err.message==='overlap'?'Keep input and output folders separate.':'Check that folders exist and are accessible. Reverse may share an output. Other destinations must be distinct.');
  }finally{$('save-paths').disabled=false;}
};

for(const dialog of document.querySelectorAll('dialog')){
  const heading=dialog.querySelector('h2');
  if(!heading.id)heading.id=dialog.id+'-heading';
  dialog.setAttribute('aria-labelledby',heading.id);
}
show('dashboard');
Neutralino.init();
Neutralino.events.on('ready',async()=>{await load('read');await runTask('current');});
Neutralino.events.on('windowClose',async()=>{
  if(publication.busy()){notice('Stop Original Published before closing.');return;}
  if(receivers.size){notice('Stop active receivers in Intake & delivery before closing.');return;}
  if(active){notice('Wait for the current task to finish before closing.');return;}
  if(!dirty||confirm('Discard unsaved changes?'))Neutralino.app.exit();
});
