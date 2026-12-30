"""Read cookie-free public pages for post links. No navigation to arbitrary model-provided hosts."""
import re
from html import unescape
from urllib.parse import urlsplit
from qwen_search import public_video
from source_review import resolve, request

PUBLIC_SITES=set("""racurs.ua t.me telegram.me x.com www.facebook.com facebook.com uk.tgstat.com
kyiv.tsn.ua www.bbc.com kyivindependent.com 24tv.ua glavcom.ua uatv.ua www.auc.org.ua
kyivcity.gov.ua ukrtelegram.com trustat.me www.kyivpost.com news.liga.net archive.kyivpost.com
telemoon.app www.aljazeera.com www.latimes.com www.afp.com vechirniy.kyiv.ua www.2news.com
abcnews.com apnews.com telemetr.me www.slovoidilo.ua harriman.columbia.edu
works.raqsmediacollective.net internationaleonline.org lascreenplayawards.com""".split())


def review(url, card):
    if not url.startswith('https://www.google.com/goto?url=') and (
        not url.startswith('https://') or '\\' in url or len(url)>8192):
        return dict(state='unsupported')
    if url.startswith('https://www.google.com/goto?url=') and not re.fullmatch(
            r'https://www\.google\.com/goto\?url=[A-Za-z0-9_%.=&+/-]{1,8100}',url):
        return dict(state='invalid_redirect')
    return inspect_page(resolve((url,0)),card)


def words(s):return set(re.findall(r'\w{4,}',s.lower()))
def inspect_page(row,card):
 if 'page' not in row:return row
 row=row.copy()
 try:
  url=row['page']
  if row['domain'] not in PUBLIC_SITES or not url.startswith('https://'+row['domain']+'/'):
   return dict(row,state='unreviewed_host')
  code,target,text=request(url,True)
  row.update(http=code,state='page_no_post' if text else 'no_html')
  urls=set()
  if target and public_video(target):urls.add(public_video(target))
  if text:
   text=unescape(text).replace('\\/','/')
   if row['domain'] in ('t.me','telegram.me'):
    ref=words(card.get('snippet','')+' '+card.get('title',''))
    blocks=re.split(r'(?=data-post="[\w]+/\d+")',text)
    for block in blocks[1:]:
     link=public_video('https://t.me/'+block.split('"')[1])
     if not link or 'tgme_widget_message_video' not in block:continue
     body=words(re.sub('<[^>]*>',' ',block))
     if len(body&ref)>=3:urls.add(link)
   else:
    for link in re.findall(r'(?<![\w./-])(?:https://)?t\.me/[A-Za-z]\w{3,31}/\d+\b',text):
     post=public_video(link if link.startswith('https://') else 'https://'+link)
     if post:urls.add(post)
    for m in re.finditer(r"""(?:src|content|data-src)\s*=\s*["'](https?://[^"'\s<>]+)""",text,re.I):
     u=m[1]
     if re.search(r'(youtube.com|youtube-nocookie.com)/embed/[\w-]{11}',u):u='https://youtu.be/'+urlsplit(u).path.split('/')[2]
     if public_video(u):urls.add(public_video(u))
    row['media_hint']=bool(re.search(r'<video\b|og:video|VideoObject',text,re.I))
  if urls:row.update(posts=sorted(urls),state='page_links')
 except Exception as e:row['state']=type(e).__name__
 return row

