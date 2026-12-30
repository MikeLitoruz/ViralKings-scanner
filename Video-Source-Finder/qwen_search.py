"""Optional Qwen source discovery in Finder's existing persistent Brave context."""
import os
import http.client
from collections import deque
import re
import shutil
import time
from urllib.parse import urlparse, parse_qs

HOME = 'https://chat.qwen.ai/'
PREFERRED = re.compile(r'\bQwen[\s-]*4(?:\.0)?[\s-]*Max\b', re.I)
PROMPT = """Find the same video online but in higher quality. Versions with or without the watermark both suffice.

Reference details: """


def public_video(raw):
    """Only public post paths, never arbitrary model-generated download URLs."""
    try:
        p = urlparse(raw.rstrip('.,);]>'))
        if len(raw)>8192 or any(ord(c)<32 for c in raw) or '\\' in raw:
            return None
        if p.scheme != 'https' or p.username or p.password or p.port:
            return None
        host = (p.hostname or '').removeprefix('www.').removeprefix('m.')
        path = p.path.rstrip('/')
        if host == 'youtube.com' and path == '/watch':
            ident = parse_qs(p.query).get('v',[''])[0]
            if re.fullmatch(r'[\w-]{11}', ident):
                return 'https://www.youtube.com/watch?v='+ident
        if host == 'facebook.com' and path == '/watch':
            ident = parse_qs(p.query).get('v',[''])[0]
            if ident.isdigit():
                return 'https://www.facebook.com/watch/?v='+ident
        if host=='t.me' and path.startswith('/s/'):
            path=path[2:]
        if host == 'twitter.com':
            host = 'x.com'
        pattern = {
            'x.com':r'/\w+/status/\d+(?:/video/\d+)?',
            'facebook.com':r'/(?:reel|(?:[\w.-]+/)?videos(?:/[^/?#]+)?)/\d+',
            'instagram.com':r'/(?:p|reels?|tv)/[\w-]+',
            'tiktok.com':r'/@[\w.]+/video/\d+',
            'youtube.com':r'/shorts/[\w-]+',
            'youtu.be':r'/[\w-]+',
            't.me':r'/[a-zA-Z]\w{3,31}/\d+',
            'reddit.com':r'/r/\w+/comments/[a-zA-Z0-9]+(?:/[\w-]+)?',
            'threads.com':r'/@[\w.]+/post/[\w-]+(?:/[\w-]+)?',
        }.get(host)
        if pattern and re.fullmatch(pattern,path):
            return 'https://'+host+path
    except (ValueError,TypeError):
        pass
    return None


def resolve_google(address):
    """Read one Google response, without cookies or following its target."""
    if not re.fullmatch(r'https://www\.google\.com/goto\?url=[A-Za-z0-9_%.=&+/-]{1,8100}',address):
        return None
    direct=public_video(parse_qs(urlparse(address).query).get('url',[''])[0])
    if direct:
        return direct
    conn=http.client.HTTPSConnection('www.google.com',timeout=3)
    try:
        conn.request('GET',address[len('https://www.google.com'):])
        response=conn.getresponse()
        if response.status==429:
            return 'pause'
        if response.status in (301,302,303,307,308):
            return public_video(response.getheader('Location',''))
    except (OSError,http.client.HTTPException,ValueError):
        pass
    finally:
        conn.close()
    return None


WATCH = r"""() => {
  if (window.__vsfSources) return;
  const panel='.qwen-chat-thinking-and-sources-content';
  const titles='.chat-left-panel .qwen-chat-thinking-status-card-title-text';
  const source='.sources-item .host-name-text';
  const state=window.__vsfSources={urls:new Set(),changes:0,labels:[],versions:0,signature:''};
  const remember=value=>{
    if(value && value.length<=8192 && value.startsWith('https://')) state.urls.add(value);
  };
  function collect(root) {
    if(!root || root.nodeType!==1)return;
    if(root.matches(source))remember(root.textContent.trim());
    root.querySelectorAll(source).forEach(n=>remember(n.textContent.trim()));
  }
  function update(){
    // Only toolbar labels are observed. No reasoning or chat body is collected.
    const labels=[...document.querySelectorAll(titles)].map(n=>n.textContent.trim())
      .filter(s=>/^(thinking(?: completed)?|searching the web|web search|reading sources?|sources? read)(?:\s*\d+)?[.…]*$/i.test(s));
    const signature=labels.join('|');
    const changed=signature!==state.signature;
    if(changed){
      state.signature=signature;state.changes++;
      for(const label of labels)if(!state.labels.includes(label))state.labels.push(label);
    }
    const box=document.querySelector(panel);
    if(!box)return;
    collect(box);
    const rows=box.querySelectorAll('.sources-item').length;
    if(rows!==state.rows || changed || state.size!==state.urls.size){
      state.rows=rows;state.size=state.urls.size;state.versions++;
      if(rows)box.scrollTop=box.scrollHeight;
    }
  }
  let timer;
  new MutationObserver(records=>{
    for(const r of records){
      const el=r.target.nodeType===1?r.target:r.target.parentElement;
      if(el?.closest(panel)){
        if(el.matches(source))remember(el.textContent.trim());
        for(const n of r.addedNodes)collect(n);
        for(const n of r.removedNodes)collect(n);
      }
    }
    if(!timer)timer=setTimeout(()=>{timer=0;update()},180);
  }).observe(document.body,{subtree:true,childList:true,characterData:true,attributes:true,attributeFilter:['href','aria-expanded']});
  update();
}"""

class QwenSearch:
    def __init__(self, report):
        self.info = report['qwen'] = dict(status='Not started', model='', links=0)
        self.page = None
        self.seen = set()
        self.redirects = set()
        self.todo=deque()
        self.resolving=set()
        self.paused=False
        self.last_launch=0.
        self.started=None
        self.last_click=0.
        self.last_change=0
        self.idle_since=None
        self.active_seen=False
        self.last_check=0.

    def trusted(self):
        return self.page.url.startswith(HOME)

    def verification_visible(self):
        try:
            page = self.page
            return bool(page and not page.is_closed() and (
                page.locator('iframe[src*="challenges.cloudflare.com"]:visible, '
                             'iframe[title*="challenge" i]:visible, '
                             '[id*="captcha" i]:visible').count()
                or page.get_by_text(re.compile(
                    r'^(?:verify (?:that )?you are human|confirm you are human|'
                    r'controleer of je (?:een )?mens bent|bevestig dat je (?:een )?mens bent)'
                    r'[ .…!]*$', re.I)).first.is_visible()))
        except Exception:
            return False

    def start(self, browser, source, temporary, reference):
        try:
            self._start(browser, source, temporary, reference)
        except Exception as exc:
            self.info['error'] = type(exc).__name__
        finally:
            if not self.started and self.verification_visible():
                self.info['status']='Human verification required'
            try:
                browser.page.bring_to_front()
            except Exception:
                pass

    def _start(self, browser, source, temporary, reference):
        self.info['status']='Chat unavailable'
        page=self.page=browser.ctx.new_page()
        page.goto(HOME,wait_until='domcontentloaded',timeout=20000)
        if not self.trusted():
            self.info['status']='Login required'
            return
        self.info['status']='Composer unavailable'
        editor=page.locator('textarea.message-input-textarea').last
        editor.wait_for(timeout=12000)
        self.info['status']='Login required'
        page.locator('button.user-menu-btn').wait_for(timeout=9000)
        self.info['status']='Model unavailable'
        picker=page.locator('.wms-trigger:visible').first
        picker.wait_for(timeout=6000)
        # A fresh chat can briefly show the default Plus before loading the saved Max.
        try:
            page.locator('.wms-trigger__text').filter(has_text=PREFERRED).first.wait_for(timeout=6000)
        except Exception:
            picker.click(timeout=2000)
            option=page.locator('.wms-list__name-text:visible').filter(has_text=PREFERRED).first
            try:
                option.wait_for(timeout=4000)
            except Exception:
                page.keyboard.press('Escape')
            else:
                option.click(timeout=5000)
                # The model switch can remount the whole composer.
                page.locator('.wms-trigger__text:visible').filter(has_text=PREFERRED).first.wait_for(timeout=20000)
                editor.wait_for(timeout=15000)
        label=picker.inner_text(timeout=1500).strip()
        match=PREFERRED.search(label) or re.fullmatch(r'Qwen[ -]*[4-9][0-9]*(?:\.\d+)?[ -]*Max',label,re.I)
        if not match:
            return
        thinking=page.locator('.qwen-thinking-selector').first
        if thinking.is_visible():
            self.info['thinking']=thinking.inner_text(timeout=1500).strip()[:30]
        self.info['model']=match.group()
        self.info['status']='New chat required'
        if not self.trusted() or urlparse(page.url).path not in ('/','/chat','/chat/'):
            return
        if not editor.evaluate("e=>!(e.value||e.innerText||'').trim()"):
            return
        self.info['status']='Attachment unavailable'
        upload=page.locator('input[type=file]').evaluate_all("""els=>els.findIndex(e=>
          !e.accept||/video|mp4|webm|mov|\\*\\/\\*/i.test(e.accept))""")
        if upload<0:
            attach=page.locator('button[aria-label*="attach" i],button[aria-label*="upload" i],button[class*="upload"]').filter(visible=True).first
            if not attach.is_visible():
                return
            with page.expect_file_chooser(timeout=3000) as pending:
                attach.click(timeout=2000)
            chooser=pending.value
        safe=temporary/('reference'+source.suffix.lower())
        try:
            os.link(source,safe)
        except OSError:
            shutil.copyfile(source,safe)
        context=f"{reference['width']}x{reference['height']}, {reference['duration']:.2f} seconds."
        post=public_video(os.getenv('VSF_PUBLIC_POST',''))
        if post and post.startswith('https://t.me/'):
            channel=urlparse(post).path.split('/')[1]
            context+=f' Telegram channel: @{channel}. Post: {post}'
            date=os.getenv('VSF_POST_DATE','')
            if re.fullmatch(r'\d{4}-\d\d-\d\d',date):
                context+=f' Posted {date} UTC. Look for earlier uploads in higher quality.'
        if not self.trusted():
            return
        if self.verification_visible():
            self.info['status']='Human verification required'
            return
        self.info['status']='Attachment not confirmed'
        if upload<0:
            chooser.set_files(str(safe),timeout=5000)
        else:
            page.locator('input[type=file]').nth(upload).set_input_files(str(safe),timeout=5000)
        # Qwen renders a video tile without the filename. Wait until its
        # uploading state disappears, before altering the composer.
        tile=page.locator('.message-input-column-file .vision-item-container:not(.vision-item-container-uploading) .vision-item-video')
        tile.wait_for(state='visible',timeout=45000)
        if not self.trusted():
            return
        self.info['status']='Send not confirmed'
        editor.fill(PROMPT+context,timeout=3000)
        send=page.locator('button.send-button:visible').last
        # Ignore pre-existing links. Never resolve a previous chat's sources.
        self.seen.update(self.links())
        self.todo.clear()
        self.redirects.clear()
        if not self.trusted():
            return
        if tile.count()!=1 or picker.inner_text(timeout=1500).strip()!=label:
            return
        send.click(timeout=20000)
        page.locator('.chat-left-panel button[aria-label*="Stop"]:visible,.chat-left-panel .qwen-chat-thinking-status-card-title:visible').first.wait_for(timeout=12000)
        self.started=time.monotonic()
        self.info['status']='Search requested'
        page.evaluate(WATCH)

    def links(self):
        values=self.page.evaluate("""()=>Array.from(document.querySelectorAll(
            '.chat-left-panel a[href],.qwen-chat-thinking-and-sources-content .sources-item .host-name-text'
        )).map(e=>e.href||e.innerText.trim()).filter(x=>x.startsWith('https://'))""")
        state=self.page.evaluate('''()=>{const s=window.__vsfSources;
          return s?{urls:Array.from(s.urls),changes:s.changes,labels:s.labels,versions:s.versions}:null}''')
        if state:
            values.extend(state.pop('urls'))
            self.info.update(state)
        found=[]
        for value in values:
            if value.startswith('https://www.google.com/goto?url='):
                if value not in self.redirects:
                    self.redirects.add(value)
                    self.todo.append(value)
            url=public_video(value)
            if url and url not in found:
                found.append(url)
        self.info['redirects']=len(self.redirects)
        return found

    def pending(self):
        if not self.started or self.page.is_closed():
            return False
        active=self.info['status'] in ('Search requested','Sources found')
        return bool(self.resolving or (self.todo and not self.paused) or
                    (active and (self.active_seen or time.monotonic()-self.started<35)))

    def collect(self, pool):
        found=self.poll()
        for task in list(self.resolving):
            if not task.done():
                continue
            self.resolving.remove(task)
            self.info['checked']=self.info.get('checked',0)+1
            url=task.result() if not task.exception() else None
            if url=='pause':
                self.paused=True
                self.info['redirect_paused']=True
            elif url and url not in self.seen:
                self.seen.add(url)
                found.append(url)
                self.info['links']+=1
                self.info['via_google']=self.info.get('via_google',0)+1
        if not self.paused and self.todo and len(self.resolving)<2 and time.monotonic()-self.last_launch>=.5:
            self.resolving.add(pool.submit(resolve_google,self.todo.popleft()))
            self.last_launch=time.monotonic()
        return found

    def poll(self):
        if self.info['status'] not in ('Search requested','Sources found') or time.monotonic()-self.last_check<1.:
            return []
        self.last_check=time.monotonic()
        if self.page is None or self.page.is_closed():
            self.info['status']='Chat closed'
            return []
        try:
            if not self.trusted():
                self.info['status']='Chat unavailable'
                return []
            panel=self.page.locator('.qwen-chat-thinking-and-sources-content').first
            # Individual Thinking/Web Search steps complete and restart.
            # Only the stop control belongs to the whole response.
            active=self.page.locator('.chat-left-panel button[aria-label*="Stop"]:visible').count()>0
            if active:
                self.active_seen=True
                self.idle_since=None
            elif self.active_seen:
                self.idle_since=self.idle_since or time.monotonic()
            self.info['generating']=active
            self.page.evaluate(WATCH)
            change=self.page.evaluate('()=>window.__vsfSources.changes')
            if (not panel.is_visible() or change!=self.last_change) and time.monotonic()-self.last_click>2:
                trigger=self.page.locator('.chat-left-panel .qwen-chat-thinking-status-card-title:visible').last
                if trigger.is_visible():
                    trigger.click(timeout=1500)
                    self.last_click=time.monotonic()
                    self.last_change=change
            if panel.is_visible():
                self.info['panel']=True
                self.info['rows']=panel.locator('.sources-item').count()
                # Read every mounted source row, including those outside the viewport.
                # The observer also sees replacement rows with unchanged counts.
            new=[url for url in self.links() if url not in self.seen]
            self.seen.update(new)
            if new:
                self.info['status']='Sources found'
                self.info['links']+=len(new)
            if self.idle_since and time.monotonic()-self.idle_since>=9:
                self.info['status']='Completed'
            return new
        except Exception as exc:
            self.info['read_error']=type(exc).__name__
            return []
