"""Local, card-level evidence for the Finder Qwen search, independent of URL selection."""
from pathlib import Path
import json
import re
import time
from urllib.parse import urlsplit
from qwen_search import QwenSearch, public_video

READ = r"""() => {
 const panel='.qwen-chat-thinking-and-sources-content', item='.sources-item';
 let s=window.__finderCards;
 if(!s){
   s=window.__finderCards={cards:new Map(),total:0,version:0};
   const read=e=>{
     const text=sel=>e.querySelector(sel)?.textContent.trim()||'';
     const n=parseInt(text('.sources-item-index span'),10), url=text('.host-name-text');
     if(!(n>0)||!url)return;
     const card=[n,url,text('.content-item-des-title'),text('.snippet-text'),text('.date-text')];
     const key=n+'|'+url;
     if(JSON.stringify(s.cards.get(key))!==JSON.stringify(card)){
       s.cards.set(key,card);s.version++;
     }
   };
   const scan=root=>{
     if(root?.nodeType!==1)return;
     if(root.matches(item))read(root);
     root.querySelectorAll(item).forEach(read);
   };
   s.refresh=()=>{
     const box=document.querySelector(panel);
     if(!box)return;
     const count=parseInt(box.querySelector('.qwen-chat-web-search-origins-header-count')?.textContent,10);
     if(count>s.total){s.total=count;s.version++}
     scan(box);
   };
   new MutationObserver(records=>{
     for(const m of records){
       const el=m.target.nodeType===1?m.target:m.target.parentElement;
       if(el?.closest(panel)){
         const card=el.closest(item);if(card)read(card);
         m.addedNodes.forEach(scan);m.removedNodes.forEach(scan);
       }else for(const node of [...m.addedNodes,...m.removedNodes]){
         if(node.nodeType===1 && (node.matches(panel)||node.querySelector(panel)))scan(node);
       }
     }
   }).observe(document.body,{subtree:true,childList:true,characterData:true});
 }
 s.refresh();
 return [s.total,s.version,[...s.cards.values()]];
}"""


def clean(text):
    text = re.sub(r'https?://\S+|\S+@\S+|(?<!\w)\+?\d[\d ()-]{8,}\d', '[…]', text)
    return ' '.join(text.split())


class SidebarSearch(QwenSearch):
    def __init__(self, report, directory):
        super().__init__(report)
        self.path = Path(directory) / 'sources.json'
        self.history = []
        self.cards = {}
        self.ids = {}
        self.expected = 0
        self.last_snapshot = None

    def snapshot(self, historical=False):
        if not self.trusted() or self.page.is_closed():
            return
        total, version, rows = self.page.evaluate(READ)
        signature = (total, version, len(rows), self.info['links'], self.info['status'])
        if signature == self.last_snapshot or not rows:
            return
        self.expected = max(self.expected, total)
        elapsed = None if historical else round(time.monotonic()-self.started, 2)
        for n, url, title, snippet, date in rows:
            key = n, url
            if key not in self.cards:
                self.ids.setdefault(url, len(self.ids)+1)
                try:
                    parsed = urlsplit(url)
                    host = parsed.hostname if parsed.scheme in ('http','https') else None
                except ValueError:
                    host = None
                post = public_video(url)
                self.cards[key] = dict(number=n, source_id=self.ids[url], first_seen_s=elapsed,
                    domain=host, post=post, kind='post' if post else
                    'redirect' if url.startswith('https://www.google.com/goto?url=') else 'other')
            card = self.cards[key]
            for field,value in (('title',title),('snippet',snippet),('date_label',date)):
                if value:
                    card[field] = clean(value)
        numbers = {n for n,_ in self.cards}
        missing = sorted(set(range(1,self.expected+1))-numbers)
        summary = dict(displayed=self.expected, captured=len(numbers), unique_urls=len(self.ids),
                       missing=len(missing), candidates=self.info['links'])
        self.info.update(source_rows=len(numbers), unique_source_urls=len(self.ids),
                         missing_rows=len(missing) if self.expected else None)
        if not historical:
            self.history.append(dict(seconds=elapsed, **summary))
        report = dict(**summary, missing_numbers=missing, timeline=self.history,
                      cards=sorted(self.cards.values(),key=lambda c:c['number']))
        temp = self.path.with_suffix('.tmp')
        temp.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
        temp.replace(self.path)
        self.last_snapshot = signature

    def collect(self, pool):
        found = super().collect(pool)
        if self.started:
            try:
                self.snapshot()
            except Exception as exc:
                self.info['sidebar_error'] = type(exc).__name__
        return found
