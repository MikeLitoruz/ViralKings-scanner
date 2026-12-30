"""Process the open Qwen source set. No browser cookies or raw responses persisted."""
from urllib.parse import urlsplit, parse_qs, urljoin
from concurrent.futures import ThreadPoolExecutor
from html import unescape
import http.client, json, re, time
from qwen_search import public_video


def request(url, body=False):
    p=urlsplit(url)
    con=http.client.HTTPSConnection(p.hostname, timeout=9)
    try:
        con.request('GET',url[len('https://'+p.netloc):] or '/',headers={'User-Agent':'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36'})
        res=con.getresponse()
        text=res.read(2000000).decode('utf8','ignore') if body and res.status==200 and 'html' in res.getheader('Content-Type','') else ''
        return res.status,res.getheader('Location',''),text
    finally:
        con.close()


def resolve(pair):
    url,i=pair
    item=dict(id=i)
    try:
        if url.startswith('https://www.google.com/goto?url='):
            code,target,_=request(url)
            item['google']=code
            if not target:
                return dict(item,state='no_redirect')
            url=target
        p=urlsplit(url)
        if p.scheme not in ('http','https') or not p.hostname or p.username or p.password or p.port:
            return dict(item,state='unsupported')
        item['domain']=p.hostname
        u=public_video(url)
        if u:
            return dict(item,state='post',posts=[u])
        return dict(item,state='review',page='https://'+p.hostname+p.path)
    except Exception as e:
        return dict(item,state=type(e).__name__)


def resolve_all(ids,out):
    result=[]
    with ThreadPoolExecutor(2) as pool:
        tasks=[]
        for pair in ids.items():
            tasks.append(pool.submit(resolve,pair))
            if pair[0].startswith('https://www.google.com/goto?url='):
                time.sleep(.55)
        result=[f.result() for f in tasks]
    (out/'resolved.json').write_text(json.dumps(result,indent=2),encoding='utf8')
