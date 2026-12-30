"""Source Finder extension search. One send. UI completion and source drain are independent."""
import json, os, queue, re, secrets, shutil, threading, time, tempfile
from pathlib import Path
from finder_setup import RUNTIME
from finder_connection import Connection
from qwen_search import public_video
from qwen_sidebar import READ, SidebarSearch
from source_pages import review

PROMPT = 'Find the same video online but in higher quality. Versions with or without the watermark both suffice.'

OPEN = r"""
// Reuse only a blank extension landing tab; never hijack an existing chat.
const p=page;
if(p.url()!=='about:blank')return {status:'New tab required'};
await p.bringToFront();
p.__finder=key;
await p.goto('https://chat.qwen.ai/',{waitUntil:'domcontentloaded'});
const trusted=()=>/^https:\/\/chat\.qwen\.ai\/(?:chat\/?)?(?:[?#].*)?$/.test(p.url());
const editor=p.locator('textarea.message-input-textarea:visible').last();
const max=/Qwen[ -]*4(?:\.0)?[ -]*Max/i;
const picker=p.locator('.wms-trigger:visible').first();
const blocked=()=>p.locator('iframe[src*="challenges.cloudflare.com"]:visible,[id*="captcha" i]:visible').count();
try {
 await editor.waitFor({timeout:15000});
 await p.locator('button.user-menu-btn').first().waitFor({timeout:10000});
 if(!trusted())return {status:'New chat required'};
 if(!max.test(await picker.innerText())){
   await picker.click();
   const opt=p.locator('.wms-list__name-text:visible').filter({hasText:max}).first();
   if(await opt.isVisible() || await opt.waitFor({timeout:4000}).then(()=>true,()=>false)){
     await opt.click();
     await p.locator('.wms-trigger__text:visible').filter({hasText:max}).first().waitFor({timeout:20000});
   }else await p.keyboard.press('Escape');
 }
 const model=(await picker.innerText()).trim();
 if(!max.test(model)&&!/^Qwen[ -]*[4-9][0-9]*(?:\.\d+)?[ -]*Max$/i.test(model))return {status:'Model unavailable'};
 await editor.waitFor();
 if(await blocked())return {status:'Human verification required'};
 if(!trusted() || (await editor.inputValue()).trim())return {status:'New chat required'};
 return {status:'Ready',model};
} catch(e){return {status:await blocked()?'Human verification required':'Check Finder Qwen login or model'};}
"""
SELECT = r"""
const p=page.context().pages().find(t=>t.__finder===key);
if(!p || !p.url().startsWith('https://chat.qwen.ai/'))return {status:'Chat closed'};
"""
SEND = SELECT + r"""
const editor=p.locator('textarea.message-input-textarea:visible').last();
const current=async()=>/^https:\/\/chat\.qwen\.ai\/(?:chat\/?)?(?:[?#].*)?$/.test(p.url()) &&
 (await p.locator('.wms-trigger:visible').first().innerText()).trim()===model;
if(!await current()||(await editor.inputValue()).trim())return {status:'Chat changed'};
try {
 const tile=p.locator('.message-input-column-file .vision-item-container:not(.vision-item-container-uploading) .vision-item-video');
 await tile.first().waitFor({timeout:45000});
 if(!await current())return {status:'Chat changed'};
 await editor.fill(prompt);
 const send=p.locator('button.send-button:visible').last();
 if(await tile.count()!==1 || !await current() || await editor.inputValue()!==prompt)return {status:'Attachment not confirmed'};
 await send.click({timeout:15000});
 return {status:'Search requested'};
} catch(e){return {status:'Attachment or send unconfirmed'};}
"""
OBSERVE = SELECT + r"""
const panel=p.locator('.qwen-chat-thinking-and-sources-content').first();
const card=p.locator('.chat-left-panel .qwen-chat-thinking-status-card-title:visible').last();
if(!await panel.isVisible() && await card.isVisible())await card.click({timeout:2500}).catch(()=>{});
return await p.evaluate(()=>{
 if(location.origin!=='https://chat.qwen.ai') return {status:'Chat changed'};
 const cards=(READ_CARDS)();
 const area=document.querySelector('.chat-left-panel');
 const visible=e=>e&&e.getClientRects().length>0;
 const active=[...(area?.querySelectorAll('button[aria-label*="Stop"]')||[])].some(visible);
 const reply=area?.querySelectorAll('.qwen-markdown').length>0;
 const urls=[...(area?.querySelectorAll('a[href]')||[])].map(e=>e.href).filter(x=>x.startsWith('https://'));
 return {active,reply,urls,cards,conversation:location.pathname.startsWith('/c/')?location.pathname:null,panel:visible(document.querySelector('.qwen-chat-thinking-and-sources-content')),
 blocked:visible(document.querySelector('iframe[src*="challenges.cloudflare.com"],[id*="captcha"]'))};
});
""".replace('READ_CARDS',READ)


class ExtensionPage:
    """Snapshot of the dedicated tab obtained in one extension round trip."""
    url='https://chat.qwen.ai/'
    def __init__(self):
        self.data=None

    def is_closed(self):
        return self.data is None

    def evaluate(self,expression):
        if expression!=READ:
            raise ValueError('Unexpected source request')
        return self.data


class ExtensionSearch(SidebarSearch):
    def __init__(self,report,directory):
        super().__init__(report,directory)
        self.page=ExtensionPage()
        self.events=queue.SimpleQueue()
        self.finished=False
        self.scheduled=set()
        self.page_results={}
        self.jobs={}
        self.notes={}
        self.saved=None
        self.info.update(connection='Source Finder',status='Connecting extension')

    def start(self,browser,source,temporary,reference):
        self.started=time.monotonic()
        threading.Thread(target=self.worker,args=(source,temporary),daemon=True).start()

    def worker(self,source,temporary):
        conn=Connection()
        prefix='const key='+json.dumps(secrets.token_hex(16))+';'
        status='Extension unavailable'
        try:
            conn.reserve()
            conn.start()
            if not conn.run("return {blank:page.url()==='about:blank'}").get('blank'):
                tab=conn.rpc('tools/call',dict(name='browser_tabs',arguments=dict(action='new')))
                if tab.get('isError'):
                    status='New tab required'
                    return
            ready=conn.run(prefix+OPEN)
            status=ready['status']
            if status!='Ready':return
            self.events.put(dict(model=ready['model'],status='Attaching video'))
            # MCP scopes browser_file_upload to the server's working directory.
            # Do not expand file access or replay an uncertain upload.
            with tempfile.TemporaryDirectory(dir=RUNTIME,prefix='attachment-') as folder:
                safe=Path(folder)/('reference'+source.suffix.lower())
                try:os.link(source,safe)
                except OSError:shutil.copyfile(source,safe)
                values=dict(model=ready['model'],prompt=PROMPT)
                args=prefix+'const {model,prompt}='+json.dumps(values)+';'
                pick=args+SELECT+r"""
                if(page!==p || !/^https:\/\/chat\.qwen\.ai\/(?:chat\/?)?$/.test(p.url())
                   || (await p.locator('.wms-trigger:visible').first().innerText()).trim()!==model
                   || (await p.locator('textarea.message-input-textarea:visible').last().inputValue()).trim()
                   || await p.locator('.vision-item-container').count())return {opened:false};
                await p.bringToFront();await p.locator('.mode-select-open:visible').first().click();await p.locator('.mode-select-dropdown-item-name:visible').filter({hasText:/^Upload attachment$/i}).first().click({timeout:5000});return {opened:true};
                """
                status='Attachment picker unavailable'
                chooser=conn.rpc('tools/call',dict(name='browser_run_code_unsafe',
                                  arguments=dict(code='async (page)=>{'+pick+'}')))
                if chooser.get('isError') or 'browser_file_upload' not in str(chooser) or 'opened' not in str(chooser):
                    return
                status='Attachment upload failed'
                upload=conn.rpc('tools/call',dict(name='browser_file_upload',
                                arguments=dict(paths=[str(safe.resolve())])))
                if upload.get('isError'):return
                status='Send unconfirmed'
                result=conn.run(args+SEND)
            status=result['status']
            if status!='Search requested':return
            conn.share()
            self.events.put(result)
            idle=None
            conversation=None
            changed_at=None
            recovered=False
            previous=None
            while True:
                result=conn.run(prefix+OBSERVE)
                if result.get('blocked'):
                    status='Human verification required'
                    break
                if conversation and result.get('conversation')!=conversation:
                    # Ignore transient navigation. Never collect another chat's sources.
                    idle=None
                    changed_at=changed_at or time.monotonic()
                    if time.monotonic()-changed_at<6:
                        time.sleep(1)
                        continue
                    if recovered or not re.fullmatch(r'/c/[A-Za-z0-9_-]+',conversation):
                        status='Chat changed'
                        break
                    recovered=True
                    prefix='const key='+json.dumps(secrets.token_hex(16))+';'
                    restored=conn.run(prefix+'const path='+json.dumps(conversation)+r""";
                        const tab=await page.context().newPage();
                        tab.__finder=key;
                        await tab.goto('https://chat.qwen.ai'+path,{waitUntil:'domcontentloaded'});
                        return {ok:tab.url().split(/[?#]/)[0]==='https://chat.qwen.ai'+path};
                    """)
                    if not restored.get('ok'):
                        status='Chat recovery failed'
                        break
                    self.events.put(dict(status='Recovering sources',recovered=True))
                    changed_at=None
                    continue
                changed_at=None
                if 'status' in result:
                    status=result['status']
                    break
                conversation=result.get('conversation') or conversation
                self.events.put(result)
                signature=(result['cards'][0],len(result['cards'][2]),tuple(result['urls']))
                if result['active'] or not result['reply'] or signature!=previous:
                    idle=None
                else:
                    idle=idle or time.monotonic()
                    if time.monotonic()-idle>=10:
                        status='Completed'
                        break
                previous=signature
                time.sleep(1)
        except Exception as exc:
            status='Extension setup required' if 'setup required' in str(exc) else 'Extension disconnected'
        finally:
            try:
                if status=='Completed':
                    # Close only our tab, and only if it still shows our conversation.
                    conn.run(prefix+SELECT+'const expected='+json.dumps(conversation)+';'+
                        "if(expected&&new URL(p.url()).pathname===expected&&"
                        "!(await p.locator('textarea.message-input-textarea').last().inputValue({timeout:2000})).trim())"
                        "{await p.close();}return {released:true};")
            except Exception:
                pass
            finally:
                try:conn.close()
                finally:self.events.put(dict(final=status))

    def pending(self):
        return not self.finished or bool(self.jobs or self.todo)

    def poll(self):
        found=[]
        while not self.events.empty():
            event=self.events.get()
            if 'final' in event:
                self.finished=True
                self.final_status=event['final']
                self.info.update(status=event['final'],generating=False)
                break
            if 'status' in event:
                self.info.update(event)
                continue
            self.page.data=event['cards']
            rows=self.page.data[2]
            self.info.update(rows=len(rows),panel=event['panel'],generating=event['active'])
            for _,url,title,snippet,_ in rows:
                self.notes[url]=dict(title=title,snippet=snippet)
            for url in [x[1] for x in rows]+event['urls']:
                if url.startswith('https://www.google.com/goto?url=') and url not in self.redirects:
                    self.redirects.add(url)
                post=public_video(url)
                if url in self.notes or url in self.redirects:
                    if post:
                        self.page_results[url]=dict(state='post',posts=[post])
                    elif url not in self.scheduled:
                        self.scheduled.add(url)
                        self.todo.append(url)
                if post and post not in self.seen:
                    self.seen.add(post)
                    found.append(post)
            self.info.update(links=len(self.seen),redirects=len(self.redirects))
        return found

    def collect(self,pool):
        found=self.poll()
        for task,url in list(self.jobs.items()):
            if not task.done():continue
            del self.jobs[task]
            result=task.result() if not task.exception() else dict(state='request_failed')
            if url in self.redirects:
                self.info['checked']=self.info.get('checked',0)+1
                if result.get('google')==429:
                    self.paused=True
                    self.info['redirect_paused']=True
            for post in result.get('posts',[]):
                if post not in self.seen:
                    self.seen.add(post)
                    found.append(post)
                    if url in self.redirects:
                        self.info['via_google']=self.info.get('via_google',0)+1
            self.page_results[url]=result
        if self.todo and len(self.jobs)<2 and time.monotonic()-self.last_launch>=.5:
            url=self.todo.popleft()
            if self.paused and url in self.redirects:
                self.page_results[url]=dict(state='redirect_paused')
            else:
                self.jobs[pool.submit(review,url,self.notes.get(url,{}))]=url
                self.last_launch=time.monotonic()
        self.info['links']=len(self.seen)
        if found and not self.finished:self.info['status']='Sources found'
        if self.finished and self.pending():self.info['status']='Checking remaining sources'
        elif self.finished:self.info['status']=self.final_status
        try:
            self.snapshot()
            stamp=(len(self.ids),len(self.page_results),self.finished)
            if self.ids and stamp!=self.saved:
                data=[]
                for url,i in self.ids.items():
                    r=self.page_results.get(url,dict(state='pending'))
                    data.append(dict(id=i,**{k:v for k,v in r.items() if k not in ('page','id')}))
                dest=self.path.with_name('pages.json')
                tmp=dest.with_suffix('.tmp')
                tmp.write_text(json.dumps(data,indent=2),encoding='utf8')
                tmp.replace(dest)
                self.saved=stamp
        except Exception as exc:self.info['sidebar_error']=type(exc).__name__
        return found
