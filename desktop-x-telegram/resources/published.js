// Manual only. Transfer selected bytes through stdin, never through a command line.
const publication = (() => {
  const el = key => $('pub-'+key);
  let file, preview, running=false, cancelled=false, stop;
  const status = text => el('status').textContent=text;
  function add(parent,tag,text,cls){
    const node=document.createElement(tag);
    if(text)node.textContent=text;
    if(cls)node.className=cls;
    parent.append(node);
    return node;
  }
  function link(parent,url){
    if(new URL(url).protocol!=='https:')return;
    const a=add(parent,'a',url);
    a.href=url;
    a.target='_blank';
    a.rel='noopener noreferrer';
  }
  function copy(parent,label,value){
    const b=add(parent,'button',label,'secondary');
    b.type='button';
    b.onclick=async()=>{
      try{await navigator.clipboard.writeText(value);notice('Copied.');}
      catch{notice('Clipboard unavailable. Select the text to copy it.');}
    };
  }
  function reset(){
    el('review').hidden=true;
    el('result').replaceChildren();
    add(el('result'),'h2','Earliest known publication');
  }
  function choose(value){
    if(running)return;
    if(preview)URL.revokeObjectURL(preview);
    file=null;
    const video=el('preview');
    video.hidden=true;
    video.removeAttribute('src');
    video.load();
    reset();
    el('info').textContent='Use either input or both. The MP4 takes priority.';
    if(!value)return;
    if(!/\.mp4$/i.test(value.name)||!value.size||value.size>1024**3){
      el('file').value='';
      return status('Choose a non-empty MP4 up to 1 GB.');
    }
    file=value;
    video.src=preview=URL.createObjectURL(file);
    video.hidden=false;
    const name=file.name+' · '+(file.size/1048576).toFixed(1)+' MB';
    el('info').textContent=name;
    video.onloadedmetadata=()=>el('info').textContent=name+' · '+Math.round(video.duration)+' s';
    status('Ready to search.');
  }
  el('file').onchange=e=>choose(e.target.files[0]);
  const drop=el('drop');
  drop.ondragover=e=>{e.preventDefault();if(!running)drop.classList.add('over');};
  drop.ondragleave=()=>drop.classList.remove('over');
  drop.ondrop=e=>{
    e.preventDefault();drop.classList.remove('over');
    if(running)return;
    el('file').value='';
    choose(e.dataTransfer.files[0]);
  };
  el('ai').onchange=()=>{el('context').hidden=!el('ai').checked;reset();};
  el('url').oninput=el('context').oninput=()=>{reset();status('Ready to search.');};
  el('form').onreset=()=>{choose(null);el('context').hidden=true;status('Ready for a manual search.');};
  function review(signals){
    const box=el('review');
    box.replaceChildren();box.hidden=false;
    add(box,'h2','AI & authenticity');
    add(box,'p','Event unverified. Mentions can include denials or unrelated clips. Open the sources before drawing conclusions.');
    for(const label of ['AI','CGI / simulation','Staging','Context']){
      const group=signals.filter(x=>x.label===label);
      if(!group.length){add(box,'p',label+' · Inconclusive');continue;}
      const list=add(box,'details');
      const disclosure=group.find(x=>x.kind==='Upload disclosure');
      add(list,'summary',label+' · '+(disclosure?'Disclosed in a matching post':group.length+' leads to review'));
      list.open=!!disclosure;
      for(const row of group.sort((a,b)=>a.kind.localeCompare(b.kind))){
        const div=add(list,'div',null,'pub-row');
        add(div,'strong',row.kind);
        add(div,'span',row.excerpt);
        link(div,row.url);
      }
    }
  }
  function render({rows,warnings}){
    const box=el('result');
    const matches=rows.filter(r=>r.match&&r.date);
    const best=matches.find(r=>r.basis!=='Search date estimate')||matches[0];
    if(best){
      const estimate=best.basis==='Search date estimate';
      add(box,'div',(estimate?'Approx. ':'')+best.date,'pub-date');
      add(box,'p',best.match+' · '+best.basis+(estimate?' · Low confidence':''));
      add(box,'strong',best.title);
      link(add(box,'p'),best.url);
      const buttons=add(box,'div',null,'pub-links');
      copy(buttons,'Copy URL',best.url);
      copy(buttons,'Copy date + URL',(estimate?'Approx. ':'')+best.date+' · '+best.url);
      add(box,'p','The first upload may be earlier. The date describes this publication, not the event.');
      if(rows.some(r=>r.date&&r.date<best.date))add(box,'p','Earlier unconfirmed dates appear in the source list.');
    }else add(box,'p','No dated video match established.');
    for(const text of warnings)add(box,'p',text,'pub-warning');
    if(!rows.length)return;
    const list=add(box,'details');
    add(list,'summary',rows.filter(r=>r.match).length+' matches · '+rows.length+' sources');
    for(const r of rows){
      const div=add(list,'div',null,'pub-row');
      add(div,'strong',(r.date||'Undated')+' · '+(r.match||(r.unavailable?'Unavailable':r.checked?'Match unconfirmed':'Unchecked lead')));
      add(div,'small',[r.basis,r.origin,r.title].filter(Boolean).join(' · '));
      link(div,r.url);
    }
  }
  el('stop').onclick=()=>{
    cancelled=true;el('stop').disabled=true;status('Stopping search…');stop?.();
  };
  el('form').onsubmit=async e=>{
    e.preventDefault();
    if(running)return;
    const url=el('url').value.trim(),ai=el('ai').checked;
    if(!file&&!url)return status('Select an MP4 or enter a public URL.');
    if(url&&!/^https:\/\//i.test(url))return status('Use a public HTTPS link.');
    running=true;cancelled=false;reset();
    el('preview').pause();
    el('input').disabled=el('clear').disabled=el('start').hidden=true;
    el('progress').hidden=el('stop').hidden=el('stop').disabled=false;
    status('Preparing the Finder worker…');
    let complete=false;
    try{
      await processRequest('published',{url,ai,size:file?.size||0,context:ai?el('context').value:''},msg=>{
        if(cancelled)return;
        if(msg.status)status(msg.status);
        if(ai&&msg.signals)review(msg.signals);
        if(msg.error){complete=true;status(msg.error);}
        if(msg.done){complete=true;render(msg);status('Search finished.');}
      },async(end,write)=>{
        stop=()=>end().catch(()=>status('Unable to signal stop. Waiting for the worker.'));
        if(cancelled)return stop();
        const step=192*1024;
        for(let i=0;file&&i<file.size&&!cancelled;i+=step){
          const bytes=new Uint8Array(await file.slice(i,i+step).arrayBuffer());
          let raw='';
          for(let offset=0;offset<bytes.length;offset+=8192)
            raw+=String.fromCharCode(...bytes.subarray(offset,offset+8192));
          if(cancelled)break;
          await write(btoa(raw));
          status('Preparing MP4 · '+Math.min(100,Math.round((i+bytes.length)*100/file.size))+'%');
        }
      });
      if(!complete)status('Search ended without a result. Check the Finder installation.');
    }catch{status('Search interrupted. Check the Finder Python runtime and temporary storage.');}
    finally{
      if(cancelled)status('Search stopped.');
      running=false;stop=null;
      el('input').disabled=el('clear').disabled=el('start').hidden=false;
      el('progress').hidden=el('stop').hidden=true;
    }
  };
  return {busy:()=>running};
})();
