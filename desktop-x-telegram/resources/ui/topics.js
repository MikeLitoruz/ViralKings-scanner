// Optional local short-caption allowlist. No source accounts are distributed.
const clipAccounts=new Set();
const xTopics={
  'Clip feeds':{'Short captions':'Specialist accounts|up to 8 words'},
  'WTF & near misses':{
    'Unexpected':'wtf|bizarre|unbelievable|unexpected|insane moment|what just happened|crazy moment|only in|incredibly lucky|instant karma|viral moment|increíble|insólito|inacreditável|невероятно|离谱|惊险|不可思议|奇跡|عجيب|غريب|अजीब|kejadian aneh',
    'Close calls':'close call|near miss|narrowly|barely escaped|seconds away|cheated death|miraculous escape|escaped death|brush with death|por poco|de milagro|por um triz|чуть не|险些|بأعجوبة|बाल बाल|ramak kala',
    'Animal encounters':'animal attack|attacked by|charges at|mauled|gored by|shark attack|elephant attack|ataque de un|atacado por|هجوم حيوان|野兽'
  },
  'Accidents & disasters':{
    'Freak accidents':'freak accident|accident|accidents|mishap|tragic incident|electrocuted|electrocution|crushed by|trapped under|struck by|hit by|fell from|falls from|fell into|plunged|dragged by|run over|workplace accident|acidente|accidente|atropellado|حادث|حادثہ|हादसा|दुर्घटना|事故|意外|несчастный случай|kecelakaan|kaza|อุบัติเหตุ',
    'Road & rail':'crash|crashes|crashed|collision|collided|slammed into|pileup|overturned|rollover|derailed|derailment|out of control|rammed|motorcyclist|head on|choque|volcadura|colisão|atropelamento|дтп|авария|车祸|撞车|交通事故|교통사고|دهس|تصادم|टक्कर|tabrakan|çarpışma',
    'Collapse & machinery':'collapsed|collapse|collapses|caved in|crane falls|machinery accident|industrial accident|elevator accident|structural failure|derrumbe|desabamento|обрушение|انهيار|坍塌|倒塌|sập|runtuh',
    'Fire & explosion':'explosion|explosions|explodes|exploded|blast|blasts|erupts|caught fire|burst into flames|engulfed in flames|inferno|explosión|explosão|incendio|incêndio|انفجار|حريق|взрыв|пожар|爆炸|火灾|火災|धमाका|विस्फोट|دھماکہ|patlama|ledakan',
    'Extreme weather':'tornado|landslide|landslides|flash flood|flooding|tsunami|earthquake|lightning strike|avalanche|inundación|deslizamiento|enchente|فيضانات|زلزال|землетрясение|地震|洪水|山体滑坡|banjir|deprem'
  },
  'Caught on camera':{
    'CCTV':'cctv|surveillance footage|security camera|security footage|surveillance camera|doorbell camera|cámara de seguridad|cámaras de seguridad|câmera de segurança|videovigilancia|камеры наблюдения|كاميرا مراقبة|كاميرات المراقبة|监控|監視カメラ|सीसीटीवी|güvenlik kamerası',
    'Dashcam & bodycam':'dashcam|dash cam|dashboard camera|bodycam|body cam|body worn camera|helmet cam|видеорегистратор|行车记录仪|ドラレコ|블랙박스|داش كام',
    'Eyewitness':'caught on camera|caught on video|captured on camera|caught on tape|filmed the moment|moment when|moment a|footage shows|eyewitness video|captado en video|quedó grabado|flagrado|момент|لحظة|瞬间|瞬間|terekam|kamerada'
  },
  'Graphic & uncensored':{
    'Sensitive flag':'Marked by source',
    'Content warning':'⚠|🔞|nsfw|nsfl|graphic warning|warning graphic|graphic content|graphic footage|graphic video|graphic images|graphic scenes|disturbing footage|disturbing video|disturbing images|viewer discretion|sensitive content|content warning|trigger warning|explicit footage|imágenes sensibles|imágenes fuertes|contenido sensible|cenas fortes|imagens fortes|مشاهد قاسية|مشاهد صادمة|تحذير|жесть|шокирующие кадры|慎入|閲覧注意|敏感内容|hassas içerik',
    'Uncensored':'uncensored|uncut footage|unblurred|unfiltered footage|no blur|sin censura|sem censura|sans censure|без цензуры|بدون رقابة|未删减|無修正|sansürsüz|tanpa sensor',
    'Graphic incidents':'gore|gruesome|graphic violence|severed|dismembered|fatal|fatally|horrific injuries|seriously injured|shot dead|stabbed|stabbing|brutal attack|linchamiento|asesinado|assassinado|مقتل|طعن|убийство|血腥|惨烈|हत्या|tewas'
  }
};
const foldX=s=>String(s||'').normalize('NFKC').toLowerCase().replace(/[\u064B-\u065F\u0640\uFE0F]/gu,'').replace(/[^\p{L}\p{M}\p{N}⚠🔞]+/gu,' ').trim();
const xAliases=new Map(Object.values(xTopics).flatMap(items=>Object.entries(items).map(([name,list])=>[name.toLowerCase(),list.split('|').map(foldX)])));
function matchesX(term,text,row,original){
  if(term.key==='short captions'){
    const account=String(row.ChannelName||'').split('@').pop().toLowerCase();
    const caption=foldX(original);
    return clipAccounts.has(account)&&caption.length<=80&&caption.split(' ').length<=8;
  }
  if(term.key==='sensitive flag')return row.XMediaWarning===true;
  const variants=xAliases.get(term.key);
  const has=word=>word.length>0&&(/[\p{Script=Han}\p{Script=Katakana}\p{Script=Thai}⚠🔞]/u.test(word)?text.includes(word):text.includes(' '+word+' '));
  return variants?variants.some(has):foldX(term.name).split(' ').every(has);
}
function videoGroups(rows){
  if(!document.getElementById('duplicates').checked)return rows.map(row=>[row]);
  const parent=rows.map((_,i)=>i),byKey=new Map();
  function root(i){
    while(parent[i]!==i){parent[i]=parent[parent[i]];i=parent[i];}
    return i;
  }
  rows.forEach((row,i)=>{
    if(String(row.Platform).toLowerCase()!=='x')return;
    const keys=[...(row.XMediaKeys||[])];
    const poster=String(row.ThumbnailUrl||'').match(/^https:\/\/pbs\.twimg\.com\/(?:ext_tw_video_thumb|amplify_video_thumb)\/([1-9]\d*)\//i);
    if(poster)keys.push('media:'+poster[1]);
    const clip=String(row.URL||'').match(/\/status\/(\d+)\/video\/(\d+)(?:[/?#]|$)/);
    if(clip)keys.push('clip:'+clip[1]+'/'+clip[2]);
    else if(row.VideoId)keys.push('video:'+row.VideoId);
    for(const key of keys){
      if(byKey.has(key))parent[root(i)]=root(byKey.get(key));
      else byKey.set(key,i);
    }
  });
  const groups=new Map();
  rows.forEach((row,i)=>{
    const id=root(i);
    if(!groups.has(id))groups.set(id,[]);
    groups.get(id).push(row);
  });
  return [...groups.values()];
}
