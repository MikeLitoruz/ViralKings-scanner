"""Public post adapters. Only Scanner owns the connected Telegram client."""
import html
import json
import os
from pathlib import Path
import re
import secrets
import sys
import threading
from urllib.parse import urlparse

_pipe = threading.Lock()


def _outside():
    from downloader import DownloadFailure
    raise DownloadFailure('DURATION_METADATA',[{'reason':'Duration outside range before download'}])


def telegram(url, directory, item, reference):
    if os.getenv('VSF_TG_PIPE') != '1' or not re.fullmatch(
            r'https://t.me/[a-zA-Z]\w{3,31}/[1-9]\d{0,9}/?', url):
        return None
    key = secrets.token_hex(16)
    with _pipe:
        request=json.dumps(dict(stage='TelegramMedia',url=url,item=item,key=key,reference=reference))
        os.write(sys.stdout.fileno(),('\nVSF '+request+'\n').encode('ascii'))
        reply = json.loads(sys.stdin.readline(512))
    if reply.get('key') == key and reply.get('outside'):
        (directory/'items.txt').write_text(str(reply['count']),encoding='ascii')
        _outside()
    if reply.get('key') != key or not reply.get('ok'):
        return None
    source = Path(os.environ['TMPDIR'])/(key+'.mp4')
    target = directory/'telegram.mp4'
    if source.is_symlink() or source.stat().st_size != reply['size']:
        return None
    (directory/'items.txt').write_text(str(reply['count']),encoding='ascii')
    source.replace(target)
    return target


def public_player(url, directory, download, reference):
    from curl_cffi import requests
    from qwen_search import public_video
    post = public_video(url)
    if not post:
        return None
    host = urlparse(post).hostname
    if host == 'reddit.com':
        player = post.replace('https://reddit.com/', 'https://embed.reddit.com/')+'/?embed=true'
        response = requests.get(player,impersonate='chrome',timeout=15,allow_redirects=False)
        ids = set(re.findall(r'v\.redd\.it/([a-z0-9]+)\b',html.unescape(response.text)))
        if response.status_code == 200 and len(ids)==1:
            return download('https://v.redd.it/'+ids.pop()+'/DASHPlaylist.mpd',directory)
    if host != 'threads.com':
        return None
    target = post.split('/post/')[1].split('/')[0]
    response = requests.get(post.replace('https://threads.com/','https://www.threads.com/'),
                            impersonate='chrome',timeout=15,allow_redirects=False)
    if response.status_code != 200:
        return None
    options = []
    # Match the containing post, never an adjacent suggestion or reply.
    def inspect(obj):
        if obj.get('code') == target and isinstance(obj.get('video_versions'),list):
            options.extend(dict(v,seconds=obj.get('video_duration')) for v in obj['video_versions'])
        return obj
    for script in re.findall(r'<script\b[^>]*type="application/json"[^>]*>(.*?)</script>',response.text,re.S):
        try:
            json.loads(script,object_hook=inspect)
        except (ValueError,RecursionError):
            continue
    return _save_video(options,directory/'threads.mp4',reference)


def _save_video(options,path,reference):
    from curl_cffi import requests
    if reference and reference>0 and options:
        # Allow rounded metadata. Unknown lengths still reach FFprobe.
        options=[v for v in options if not (
            isinstance(v.get('seconds'),(int,float)) and v['seconds']>0
            and abs(v['seconds']-reference)>11)]
        if not options:
            _outside()
    for version in sorted(options,key=lambda v:v.get('width',0),reverse=True):
        address = version.get('url','')
        p = urlparse(address)
        if p.scheme!='https' or p.port or p.username or not (p.hostname or '').endswith(('.cdninstagram.com','.fbcdn.net')):
            continue
        try:
            with requests.Session(impersonate='chrome') as session:
                with session.stream('GET',address,timeout=60,allow_redirects=False) as media:
                    if media.status_code!=200:
                        continue
                    with path.open('wb') as out:
                        for chunk in media.iter_content():
                            out.write(chunk)
                    if path.stat().st_size and path.stat().st_size==int(media.headers.get('Content-Length',path.stat().st_size)):
                        return path
        except Exception:
            pass
        path.unlink(missing_ok=True)
    return None


def instagram(url,directory,reference):
    from qwen_search import public_video
    from finder_connection import run_in_finder
    post=public_video(url)
    if not post or urlparse(post).hostname!='instagram.com':
        return None
    address=post.replace('https://instagram.com/','https://www.instagram.com/')+'/'
    args='const code='+json.dumps(post.split('/')[-1])+',url='+json.dumps(address)+';'
    result=run_in_finder(args+r"""
const p=await page.context().newPage();
const opts=[],types=[],pending=[];
function inspect(o){
 if(!o||typeof o!=='object')return;
 if(o.code===code||o.shortcode===code){
  types.push(o.media_type||o.__typename||'post');
  for(const item of o.carousel_media||[o]){
   if(item.video_versions?.length)opts.push(...item.video_versions.map(v=>({...v,seconds:item.video_duration})));
   else if(item.video_url)opts.push({url:item.video_url,width:item.dimensions?.width||0});
  }
 }
 for(const v of Object.values(o))if(typeof v==='object'&&v)inspect(v);
}
try{
 p.on('response',r=>{
  if(new URL(r.url()).hostname==='www.instagram.com'&&r.headers()['content-type']?.includes('application/json'))
   pending.push(r.json().then(inspect).catch(()=>{}));
 });
 await p.goto(url,{waitUntil:'domcontentloaded',timeout:30000});
 await p.waitForTimeout(4500);
 for(const s of await p.locator('script[type="application/json"]').allTextContents())try{inspect(JSON.parse(s))}catch{}
 await Promise.allSettled(pending);
 const same=new URL(p.url());
 if(same.origin!=='https://www.instagram.com'||!same.pathname.split('/').includes(code))return {versions:[]};
 const versions=[...new Map(opts.map(v=>[v.url,{width:v.width||0,url:v.url,seconds:v.seconds}])).values()];
 return {photo:types.includes(1)&&!versions.length,versions:versions.sort((a,b)=>b.width-a.width).slice(0,4)};
}finally{await p.close()}
""")
    if result.get('photo'):
        (directory/'photo.txt').touch()
    return _save_video(result['versions'],directory/'instagram.mp4',reference)
