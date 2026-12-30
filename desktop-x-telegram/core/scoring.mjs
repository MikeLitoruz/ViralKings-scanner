// Each account has its own distribution. Multiple X attachments share one observation.
const number=v=>v==null||v===''||!Number.isFinite(+v)||+v<0?null:+v;
const ageGroup=h=>h==null?null:[1,3,6,12,24,48,168,Infinity].find(limit=>h<limit);
function observation(row){
  const x=row.Platform==='X';
  const account=x?row.XAccountId:row.TelegramChannelId||row.TelegramUsername||row.TelegramSourceKey;
  const post=x?row.XPostId:row.PhysicalVideoKey||row.VideoId;
  if((!x&&row.Platform!=='Telegram')||!account||!post)return null;
  const source=JSON.stringify([row.Platform,String(account).toLowerCase()]);
  const age=number(row.AgeHours), views=number(row.Views);
  return {source,key:JSON.stringify([source,String(post)]),group:ageGroup(age),
    time:row.MetricsStale?NaN:Date.parse(row.MetricsObservedAt),views,
    average:views!=null&&age>0?views/Math.max(age,1/60):null,
    growth:row.MetricsStale||views==null?null:number(row.DeltaViewsPerHour)};
}
function latest(rows){
  const map=new Map();
  for(const row of rows){
    const sample=observation(row);
    if(!sample)continue;
    const prev=map.get(sample.key);
    if(!prev||!Number.isFinite(prev.time)||sample.time>prev.time)map.set(sample.key,sample);
  }
  return map;
}
function rank(sample,peers){
  const same=peers.filter(p=>p.group===sample.group&&p.group!==null&&p.average!=null);
  const comparable=same.length>=5;
  const pool=comparable?same:peers;
  const measured=pool.filter(p=>p.growth!=null);
  const useGrowth=sample.growth!=null&&measured.length>=5;
  const metric=useGrowth?'growth':'average';
  const values=(useGrowth?measured:pool).map(p=>p[metric]).filter(v=>v!=null);
  const velocity=sample[metric],size=values.length;
  const points=values.reduce((sum,v)=>sum+(v<velocity?1:v===velocity?0.5:0),0);
  return {DeltaViewsPerHour:sample.growth,PlatformScore:velocity==null?null:size<5?50:Math.round(100*points/size),
    ScoreProvisional:velocity==null||!comparable||size<5,ScoreSampleSize:size,
    ScoreMethod:useGrowth?'MEASURED_GROWTH':'LIFETIME_AVERAGE',VelocityPerHour:velocity};
}
export function scoreVideos(rows,history=[]){
  const prior=latest(history),current=latest(rows),accounts=new Map(),scores=new Map();
  for(const item of current.values()){
    const old=prior.get(item.key);
    const hours=(item.time-old?.time)/3600000;
    if(item.growth==null&&hours>=1/60&&old.views!=null&&item.views!=null&&item.views>=old.views)
      item.growth=(item.views-old.views)/hours;
    prior.set(item.key,item);
  }
  for(const sample of prior.values()){
    if(!accounts.has(sample.source))accounts.set(sample.source,[]);
    accounts.get(sample.source).push(sample);
  }
  for(const item of current.values())scores.set(item.key,rank(item,accounts.get(item.source)));
  return rows.map(row=>({...row,...(scores.get(observation(row)?.key)??{
    PlatformScore:null,ScoreProvisional:true,ScoreSampleSize:0,ScoreMethod:null,VelocityPerHour:null
  })}));
}


// Project one scan, before local filters. The channel comparison stays intact in Details.
export function popularity(rows){
  const rates=new Map();
  for(const row of rows){
    if(row.MetricsStale)continue;
    const item=observation(row);
    if(!item||item.views==null)continue;
    const growth=item.growth??(row.ScoreMethod==='MEASURED_GROWTH'?number(row.VelocityPerHour):null);
    const rate=growth??item.average;
    if(rate!=null)rates.set(item.key,{rate,estimated:growth==null});
  }
  const sorted=[...rates.values()].sort((a,b)=>a.rate-b.rate);
  for(let i=0;i<sorted.length;){
    let j=i+1;
    while(j<sorted.length&&sorted[j].rate===sorted[i].rate)j++;
    const score=sorted[i].rate===0?0:Math.round(100*(i+j)/(2*sorted.length));
    for(let n=i;n<j;n++)sorted[n].score=score;
    i=j;
  }
  return rows.map(row=>{
    const point=row.MetricsStale?null:rates.get(observation(row)?.key);
    return {...row,Popularity:point?.score??null,Rate:point?.rate??null,
      Estimated:point?.estimated??false,PopularitySample:sorted.length};
  });
}
