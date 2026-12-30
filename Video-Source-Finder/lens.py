"""One persistent Brave context; unofficial Google Lens card extraction.

Do not guess URLs from unrelated page anchors. Each result URL must be obtained
from the same image card, its new popup, or its own preview's Visit control.
"""
from __future__ import annotations
import hashlib
import ipaddress
import json
import os
import shutil
import re
import time
from pathlib import Path
from urllib.parse import urlparse,parse_qs
import cv2
import numpy as np
from matcher import feature,similarity

class LensError(RuntimeError):pass


def brave_path() -> str:
    explicit=os.getenv('VSF_BRAVE_PATH')
    paths=[Path(explicit)] if explicit else []
    if not explicit:
        for binary in ('brave.exe','brave-browser','brave'):
            p=shutil.which(binary)
            if p:paths.append(Path(p))
        for k in ('PROGRAMFILES','PROGRAMFILES(X86)','LOCALAPPDATA'):
            if os.getenv(k):paths.append(Path(os.environ[k])/'BraveSoftware/Brave-Browser/Application/brave.exe')
    for p in paths:
        if p.is_file() and p.name.lower() in ('brave.exe','brave-browser','brave'):
            return str(p.resolve())
    raise LensError('Brave niet gevonden; geen andere browser wordt gebruikt. Optioneel VSF_BRAVE_PATH instellen.')


def _is_google_host(host:str)->bool:
    """Google search/login domains, including country variants such as google.nl.

    Use a whole-host match: `notgoogle.nl` or `google.nl.example.org` is
    not a Google service.  Keep YouTube and external publishers untouched.
    """
    host=host.lower().rstrip('.')
    return bool(re.search(r'(?:^|\.)google\.(?:[a-z]{2,3})(?:\.[a-z]{2})?$',host))


def clean_url(raw:str)->str|None:
    try:
        p=urlparse(raw)
        if p.hostname and _is_google_host(p.hostname) and p.path in ('/url','/imgres','/goto'):
            q=parse_qs(p.query)
            raw=next((q[k][0] for k in ('url','q','imgrefurl') if q.get(k)),raw)
            p=urlparse(raw)
        if p.scheme not in ('https','http') or not p.hostname or p.username or p.password:return None
        host=p.hostname.lower().rstrip('.')
        if host=='localhost' or host.endswith(('.local','.internal','.localhost')):return None
        if _is_google_host(host):return None
        if any(host==x or host.endswith('.'+x) for x in ('gstatic.com','googleusercontent.com')):return None
        try:
            if not ipaddress.ip_address(host).is_global:return None
        except ValueError:pass
        return raw.split('#')[0]
    except Exception:return None


def canonical(url:str)->str:
    p=urlparse(url)
    if (p.hostname or '').lower() in ('instagram.com','www.instagram.com','m.instagram.com'):
        post=re.fullmatch(r'/(?:p|reels?|tv)/([\w-]+)/?',p.path)
        if post:return 'instagram:post:'+post[1]
    if (p.hostname or '').lower() in ('www.youtube.com','m.youtube.com','youtube.com','youtu.be'):
        video_id=p.path[1:] if p.hostname=='youtu.be' else (parse_qs(p.query).get('v') or [None])[0]
        if p.path.startswith('/shorts/'):
            video_id=p.path.split('/')[2]
        if video_id:return 'youtube:'+video_id
    # The same news article in two translated variants is ONE source, not two video candidates.
    host=(p.hostname or '').lower().removeprefix('www.')
    if host=='stheadline.com':
        m=re.search(r'/realtime-world/(\d+)/',p.path)
        if m:return 'stheadline:article:'+m.group(1)
    # Facebook and X links can use multiple URL aliases for the same video.
    if host.endswith('facebook.com'):
        m=re.search(r'/videos/(?:[^/]+/)?(\d+)(?:/|$)',p.path)
        if m:return 'facebook:video:'+m.group(1)
    if host in ('x.com','twitter.com'):
        m=re.search(r'/status/(\d+)(?:/video/(\d+))?',p.path)
        if m:return 'x:status:'+m.group(1)+(':'+m.group(2) if m.group(2) else '')
    return url.rstrip('/')


def resolution_hint(text:str)->tuple[int,int]|None:
    """Lens displays IMAGE dimensions, not necessarily playable video dimensions."""
    for a,b in re.findall(r'(?<!\d)([\d.,]{3,7})\s*[x×]\s*([\d.,]{3,7})(?!\d)',text or '',flags=re.I):
        try:
            w,h=int(re.sub(r'[^0-9]','',a)),int(re.sub(r'[^0-9]','',b))
            if 240<=w<=16384 and 180<=h<=16384:return (w,h)
        except ValueError:pass
    return None


def thumb_similarity(reference_feature, screenshot:bytes)->float|None:
    try:
        arr=(screenshot if isinstance(screenshot,np.ndarray) else
             cv2.imdecode(np.frombuffer(screenshot,dtype=np.uint8),cv2.IMREAD_COLOR))
        if arr is None:return None
        cur=feature(arr,0)
        s,n=similarity(reference_feature,cur)
        # Feature score controls priority; no thumbnail ever proves video identity.
        if n>=11 and s>.15:return round(s,3)
        # approximate coarse similarity for low-feature thumbnails, weaker signal
        a,b=reference_feature.thumb,cur.thumb
        mae=float(np.mean(np.abs(a-b)))
        return round(max(0., min(.35,(.28-mae)*1.2)),3)
    except Exception:return None


def viewport_thumbnail_similarity(reference_feature, screenshot_image: np.ndarray,
                                  bounds: dict | None) -> float | None:
    """Score an image tile from a single screenshot shared by all visible cards.

    The source rectangle is expressed in CSS pixels; callers MUST request
    page.screenshot(scale='css'). Reject substantially clipped thumbnails.
    A missing or covered tile falls back to the original element screenshot.
    """
    if screenshot_image is None or not isinstance(bounds, dict):
        return None
    try:
        x, y, width, height = (float(bounds[k]) for k in ('x', 'y', 'width', 'height'))
        if not all(np.isfinite(n) for n in (x, y, width, height)):
            return None
        if width < 78 or height < 54 or float(bounds.get('visibleFraction', 1)) < .70:
            return None
        screen_h, screen_w = screenshot_image.shape[:2]
        left, top = max(0, round(x)), max(0, round(y))
        right, bottom = min(screen_w, round(x + width)), min(screen_h, round(y + height))
        if right <= left or bottom <= top:
            return None
        if (right - left) * (bottom - top) < .70 * width * height:
            return None
        # Copy prevents downstream image processing from mutating the viewport.
        crop = screenshot_image[top:bottom, left:right].copy()
        return thumb_similarity(reference_feature, crop)
    except (KeyError, ValueError, TypeError, OverflowError):
        return None

# Identify a *card containing exactly one visible image* and its own anchor.
# Never tie links to a shared container that includes multiple thumbnails.
CARDS_JS=r'''() => {
  // A visual Lens result is a tile: its image and title are siblings.  Read
  // links and mark click targets *inside that tile*, not from the whole page.
  const found=[];const images=[...document.querySelectorAll('img')];let seq=0;
  const visible=e=>{const r=e.getBoundingClientRect(),s=getComputedStyle(e);
    return r.width>0&&r.height>0&&s.display!=='none'&&s.visibility!=='hidden';};
  // A thumbnail can be inside a clipped internal scroller while its DOM
  // rectangle still lies within the browser viewport. Do not score the blank
  // clipped region as if it were the thumbnail. The old locator is fallback.
  const visibleFraction=(im,r)=>{
    let left=Math.max(0,r.left),top=Math.max(0,r.top);
    let right=Math.min(innerWidth,r.right),bottom=Math.min(innerHeight,r.bottom);
    for(let p=im.parentElement;p&&p!==document.documentElement;p=p.parentElement){
      const style=getComputedStyle(p);
      if(/hidden|auto|scroll|clip/.test(style.overflowX+' '+style.overflowY)){
        const b=p.getBoundingClientRect();
        left=Math.max(left,b.left);top=Math.max(top,b.top);
        right=Math.min(right,b.right);bottom=Math.min(bottom,b.bottom);
      }
    }
    return Math.max(0,right-left)*Math.max(0,bottom-top)/Math.max(1,r.width*r.height);
  };
  for(const im of images){
    const r=im.getBoundingClientRect();
    if(r.width<78||r.height<54||r.bottom<0||r.top>innerHeight*1.25||r.left>innerWidth*.78)continue;
    let card=im;
    for(let k=0;k<8;k++){
      const parent=card.parentElement;if(!parent)break;
      const big=[...parent.querySelectorAll('img')].filter(x=>{
        const z=x.getBoundingClientRect();return z.width>=78&&z.height>=54;
      });
      if(big.length>1)break; // Never link two different thumbnails.
      card=parent;
      const text=(card.innerText||'').trim();
      if(text.length>16&&(card.matches('a[href]')||card.querySelector('a[href]')))break;
      if(text.length>35&&/\d[.,]?\d{2,4}\s*[x×]\s*\d/.test(text))break;
      // Visual tiles have a title below the image, not a Visit button.
      if(text.length>24&&[...card.querySelectorAll('a,[role="link"],[jsaction]')]
          .some(x=>x!==im&&visible(x)&&(x.innerText||x.getAttribute('aria-label')||'').trim().length>12))break;
    }
    const id='vsf_card_'+seq++;
    card.setAttribute('data-vsf-card',id);im.setAttribute('data-vsf-img',id);
    const anchors=[...card.querySelectorAll('a[href]')];
    if(card.matches('a[href]'))anchors.unshift(card);
    const dataLinks=[...card.querySelectorAll('[data-url],[data-href],[role="link"][href]')]
      .flatMap(e=>[e.getAttribute('data-url'),e.getAttribute('data-href'),e.getAttribute('href')]);
    const links=anchors.map(a=>a.href).concat(dataLinks,[card.getAttribute('data-url'),card.getAttribute('data-href')]).filter(Boolean);
    const clickable=[...card.querySelectorAll('a[href],[role="link"],[jsaction],button,[role="button"]')]
      .filter(x=>visible(x)&&x!==im&&!x.contains(im));
    const label=x=>(x.innerText||x.getAttribute('aria-label')||'').trim();
    // Prefer the real title link, then a title-sized clickable element.
    const title=clickable.find(x=>x.matches('a[href],[role="link"]')&&label(x).length>=10)
      ||clickable.find(x=>label(x).length>=12&&!/^(inloggen|sign in|login)$/i.test(label(x)));
    if(title)title.setAttribute('data-vsf-title',id);
    const text=(card.innerText||im.alt||card.getAttribute('aria-label')||'').trim().slice(0,320);
    const src=(im.currentSrc||im.src||'').slice(0,320);
    found.push({id,text,src,sig:src+'::'+text,links:[...new Set(links)].slice(0,16),titleTarget:!!title,
      bounds:{x:r.left,y:r.top,width:r.width,height:r.height,visibleFraction:visibleFraction(im,r)}});
    if(found.length>=100)break;
  }
  return found;
}'''
VISUAL_CARDS_JS=r'''() => {
  // Each result tile contains one large image.  A Google image-preview link
  // can sit *inside* that tile, while the publisher/title anchor is its
  // sibling.  Never stop climbing merely because an inner anchor has text.
  const results=[];
  const visible=e=>{const b=e.getBoundingClientRect(),s=getComputedStyle(e);
    return b.width>0&&b.height>0&&s.display!=='none'&&s.visibility!=='hidden';};
  const isPhoto=e=>{const b=e.getBoundingClientRect();return visible(e)&&b.width>=78&&b.height>=54;};
  const label=e=>(e.innerText||e.getAttribute('aria-label')||e.getAttribute('title')||'').trim();
  // A thumbnail can be inside a clipped internal scroller while its DOM
  // rectangle still lies within the browser viewport. Do not score the blank
  // clipped region as if it were the thumbnail. The old locator is fallback.
  const visibleFraction=(im,r)=>{
    let left=Math.max(0,r.left),top=Math.max(0,r.top);
    let right=Math.min(innerWidth,r.right),bottom=Math.min(innerHeight,r.bottom);
    for(let p=im.parentElement;p&&p!==document.documentElement;p=p.parentElement){
      const style=getComputedStyle(p);
      if(/hidden|auto|scroll|clip/.test(style.overflowX+' '+style.overflowY)){
        const b=p.getBoundingClientRect();
        left=Math.max(left,b.left);top=Math.max(top,b.top);
        right=Math.min(right,b.right);bottom=Math.min(bottom,b.bottom);
      }
    }
    return Math.max(0,right-left)*Math.max(0,bottom-top)/Math.max(1,r.width*r.height);
  };
  const googleLink=raw=>{
    try{const h=new URL(raw,location.href).hostname.toLowerCase();
      return /(^|\.)google\.(?:[a-z]{2,3})(?:\.[a-z]{2})?$/.test(h)||
             /(^|\.)gstatic\.com$/.test(h)||/(^|\.)googleusercontent\.com$/.test(h);
    }catch(e){return true;}
  };
  const choices=e=>{
    const elements=[...e.querySelectorAll('a[href],[role="link"],[data-url],[data-href],[jsaction],button,[role="button"]')];
    if(e.matches('a[href],[role="link"],[data-url],[data-href],[jsaction]'))elements.unshift(e);
    return [...new Set(elements)].filter(visible);
  };
  const nativeHref=e=>e.getAttribute('href')||e.getAttribute('data-href')||e.getAttribute('data-url')||'';
  for(const im of document.querySelectorAll('img')){
    const b=im.getBoundingClientRect();
    if(!isPhoto(im)||b.bottom<=0||b.top>innerHeight*1.25||b.left>innerWidth*.78)continue;
    let current=im, selected=null, fallback=null, depth=0;
    for(let i=0;i<13;i++){
      const parent=current.parentElement;if(!parent)break;
      const photos=[...parent.querySelectorAll('img')].filter(isPhoto);
      if(photos.length!==1||photos[0]!==im)break; // Do not merge neighbours.
      const bounds=parent.getBoundingClientRect();
      if(parent===document.body||parent===document.documentElement||
         bounds.width>Math.max(520,b.width*2.2))break; // Never bind page-wide links.
      current=parent;depth=i+1;
      const text=label(current), controls=choices(current);
      const publisher=controls.some(x=>x!==im&&!x.contains(im)&&nativeHref(x)&&
        !googleLink(nativeHref(x)));
      const title=controls.some(x=>x!==im&&!x.contains(im)&&label(x).length>=12);
      if(text.length>=6||controls.length)fallback=current;
      if(publisher||title){selected=current;break;}
    }
    const card=selected||fallback;
    if(!card)continue;
    const id='vsf_card_'+results.length;
    card.setAttribute('data-vsf-card',id);im.setAttribute('data-vsf-img',id);
    const controls=choices(card);
    const links=controls.flatMap(e=>[e.getAttribute('href'),e.getAttribute('data-href'),e.getAttribute('data-url')])
      .filter(Boolean).map(u=>{try{return new URL(u,location.href).href;}catch(e){return '';}})
      .filter(Boolean);
    // Prioritise a visible publisher/title element in this very tile.  The
    // image-preview anchor itself is not a title click target.
    const titleControls=controls.filter(x=>x!==im&&!x.contains(im)&&label(x).length>=8&&
      !/^(inloggen|sign in|login)$/i.test(label(x)));
    const title=titleControls.find(x=>nativeHref(x)&&!googleLink(nativeHref(x)))
      ||titleControls.find(x=>x.matches('a[href],[role="link"]'))||titleControls[0];
    if(title)title.setAttribute('data-vsf-title',id);
    const text=(card.innerText||im.alt||card.getAttribute('aria-label')||'').trim().slice(0,320);
    const src=(im.currentSrc||im.src||'').slice(0,320);
    results.push({id,text,src,sig:src+'::'+text+'::'+[...new Set(links)].sort().join('|'),
      links:[...new Set(links)].slice(0,20),titleTarget:!!title,
      linkCount:links.length,level:depth,
      bounds:{x:b.left,y:b.top,width:b.width,height:b.height,visibleFraction:visibleFraction(im,b)}});
    if(results.length>=100)break;
  }
  return results;
}'''

# Lens keeps DOM nodes from earlier scroll positions.  Remove *all* previous
# instrumentation before each inventory/restore pass.  Reusing labels on old
# nodes caused genuine Playwright strict-mode violations in the user logs.
CLEAR_MARKERS_JS=r'''() => {
 for(const attr of ['data-vsf-card','data-vsf-img','data-vsf-title']){
  document.querySelectorAll('['+attr+']').forEach(e=>e.removeAttribute(attr));
 }
}'''

# Click only a visible consent-dismissal button in an identifiable cookie
# dialog/banner, or a close/later control in another dialog. Never click
# purchase, sign-in, verification or age-check confirmations.
CONSENT_ACTION_JS=r'''() => {
 const visible=e=>{const r=e.getBoundingClientRect(),s=getComputedStyle(e);
   return r.width>0&&r.height>0&&s.visibility!=='hidden'&&s.display!=='none';};
 document.querySelectorAll('[data-vsf-consent-action]').forEach(e=>e.removeAttribute('data-vsf-consent-action'));
 const scopes=[...document.querySelectorAll(
   '[role="dialog"],[aria-modal="true"],dialog,[id*="cookie" i],[class*="cookie" i],'+
   '[id*="consent" i],[class*="consent" i],[id*="privacy" i],[class*="privacy" i]')].filter(visible);
 const cookie=/cookie|consent|privacy|tracking|gegevens|datenschutz|toestemming|gdpr|rodo|rgpd/i;
 const reject=/^(reject all|reject optional|decline|decline all|only necessary|necessary only|essential only|refuse all|alles weigeren|weigeren|alleen noodzakelijke|afwijzen|tout refuser|alle ablehnen)$/i;
 const accept=/^(accept|accept all|allow all|agree|agree and continue|i agree|ok|okay|got it|accept cookies|akkoord|accepteren|alles accepteren|alle cookies accepteren|toestaan|tout accepter|alle akzeptieren)$/i;
 const close=/^(close|dismiss|not now|maybe later|later|sluiten|niet nu|fermer|schliessen)$/i;
 for(const scope of scopes){
  const label=((scope.innerText||'')+' '+(scope.id||'')+' '+(String(scope.className)||'')).slice(0,3200);
  const isCookie=cookie.test(label);
  const controls=[...scope.querySelectorAll('button,[role="button"],input[type="button"],input[type="submit"]')].filter(visible);
  const name=e=>(e.getAttribute('aria-label')||e.getAttribute('title')||e.value||e.innerText||'').trim();
  let action=null;
  if(isCookie)action=controls.find(e=>reject.test(name(e)))||controls.find(e=>accept.test(name(e)));
  if(!action)action=controls.find(e=>close.test(name(e)));
  if(action){action.setAttribute('data-vsf-consent-action','yes');return name(action).slice(0,100);}
 }
 return null;
}'''



def dismiss_overlays(page, max_actions:int=2)->list[str]:
    """Try bounded, auditable dismissals; never bypass a login/CAPTCHA."""
    actions=[]
    for _ in range(max_actions):
        try:
            label=page.evaluate(CONSENT_ACTION_JS)
            if not label:break
            page.locator('[data-vsf-consent-action="yes"]').click(timeout=1700)
            actions.append(label)
            page.wait_for_timeout(250)
        except Exception:
            break
    return actions

RESET_SCROLL_JS=r'''() => {
  window.scrollTo(0,0);
  for(const e of document.querySelectorAll('*')){
    if(e.scrollTop>0&&e.scrollHeight>e.clientHeight+180)e.scrollTop=0;
  }
}'''
SCROLL_JS=r'''() => {
  const possible=[...document.querySelectorAll('*')].filter(e=>{
    const s=getComputedStyle(e),r=e.getBoundingClientRect();
    return e.scrollHeight>e.clientHeight+180&&e.clientHeight>180&&r.left<innerWidth*.78&&
      (s.overflowY==='auto'||s.overflowY==='scroll');
  }).sort((a,b)=>b.clientHeight-a.clientHeight);
  if(possible.length){const e=possible[0];e.scrollTop+=Math.max(450,e.clientHeight*.8);return e.scrollTop;}
  window.scrollBy(0,innerHeight*.8);return window.scrollY;
}'''

# Locate a previously inventoried card at its scroll position. This is only a
# fast path: the original six-position scan remains available if Google moves
# or dynamically replaces a tile between inventory and click.
JUMP_SCROLL_JS=r'''(step) => {
  const possible=[...document.querySelectorAll('*')].filter(e=>{
    const s=getComputedStyle(e),r=e.getBoundingClientRect();
    return e.scrollHeight>e.clientHeight+180&&e.clientHeight>180&&r.left<innerWidth*.78&&
      (s.overflowY==='auto'||s.overflowY==='scroll');
  }).sort((a,b)=>b.clientHeight-a.clientHeight);
  window.scrollTo(0,0);
  if(possible.length){
    const e=possible[0];e.scrollTop=Math.max(0,step)*Math.max(450,e.clientHeight*.8);
    return e.scrollTop;
  }
  window.scrollTo(0,Math.max(0,step)*innerHeight*.8);
  return window.scrollY;
}'''

# SafeSearch is inspected only on the first real Google Lens results page.
# A settings-page visit would destroy that search session.
SAFE_RESULTS_STATE_JS=r'''() => {
  const visible=e=>{const r=e.getBoundingClientRect(),s=getComputedStyle(e);
    return r.width>0&&r.height>0&&s.visibility!=='hidden'&&s.display!=='none';};
  const all=[...document.querySelectorAll('button,a,label,[role="radio"],[role="option"],[role="menuitem"],input[type="radio"],[role="button"]')].filter(visible);
  const label=e=>(e.getAttribute('aria-label')||e.getAttribute('title')||e.innerText||e.textContent||'').trim().toLowerCase();
  const safe=/safe\s*search|veilig\s*zoeken/i;
  const safeItems=all.filter(e=>safe.test(label(e)));
  const scopes=[...document.querySelectorAll('[role="menu"],[role="dialog"],[role="radiogroup"],aside')].filter(e=>visible(e)&&safe.test((e.innerText||'').slice(0,1600)));
  const hasOff=el=>{const txt=label(el);if(!/^(off|uit|uitschakelen)$/.test(txt))return false;
    return el.checked===true||el.getAttribute('aria-checked')==='true'||el.getAttribute('aria-selected')==='true'||el.getAttribute('aria-pressed')==='true'||!!el.querySelector('input:checked');};
  const selectedOff=scopes.some(group=>[...group.querySelectorAll('button,label,[role="radio"],[role="option"],input[type="radio"]')].some(e=>visible(e)&&hasOff(e)));
  const labelledOff=safeItems.some(e=>/safe\s*search\s*(?:is\s*)?(?:now\s*)?(?:off|uit)|veilig\s*zoeken\s*(?:staat\s*)?uit/i.test(label(e)));
  const labelledBlur=safeItems.some(e=>/safe\s*search\s*(?:is\s*)?(?:blur|blurring|vervagen)|veilig\s*zoeken\s*(?:staat\s*)?op\s*vervagen/i.test(label(e)));
  const labelledFilter=safeItems.some(e=>/safe\s*search\s*(?:is\s*)?(?:filter|filtering)|veilig\s*zoeken\s*(?:staat\s*)?op\s*filteren/i.test(label(e)));
  return {status:selectedOff||labelledOff?'off':labelledBlur?'blur':labelledFilter?'filter':'unknown',
    safeVisible:safeItems.length>0,offOption:scopes.some(g=>[...g.querySelectorAll('button,label,[role="radio"],[role="option"]')].some(e=>visible(e)&&/^(off|uit)$/.test(label(e))))};
}'''

# Mark a supported in-page control for a real Playwright click. Never click a
# SafeSearch hyperlink that navigates away from the Lens search result.
SAFE_RESULTS_ACTION_JS=r'''(action) => {
 const visible=e=>{const r=e.getBoundingClientRect(),s=getComputedStyle(e);
   return r.width>0&&r.height>0&&s.visibility!=='hidden'&&s.display!=='none';};
 const label=e=>(e.getAttribute('aria-label')||e.getAttribute('title')||e.innerText||e.textContent||'').trim().toLowerCase();
 const safe=/safe\s*search|veilig\s*zoeken/i;
 const candidates=[...document.querySelectorAll('button,[role="button"],label,[role="radio"],[role="option"],[role="menuitem"]')].filter(visible);
 let target=null;
 if(action==='gear')target=candidates.find(e=>e.matches('button,[role="button"]')&&
   /^(settings|instellingen|search settings|zoekinstellingen|quick settings|snelle instellingen)$/.test(label(e)));
 if(action==='safe')target=candidates.find(e=>e.matches('button,[role="button"],[role="menuitem"]')&&
   safe.test(label(e))&&!e.closest('a[href]')&&!e.hasAttribute('href'));
 if(action==='off'){
   const groups=[...document.querySelectorAll('[role="dialog"],[role="menu"],[role="radiogroup"],aside')].filter(e=>visible(e));
   const plausible=groups.filter(g=>safe.test((g.innerText||'').slice(0,1600)));
   for(const group of plausible){
     target=[...group.querySelectorAll('button,label,[role="radio"],[role="option"],[role="menuitem"]')]
       .find(e=>visible(e)&&/^(off|uit)$/.test(label(e))&&!e.closest('a[href]'));
     if(target)break;
   }
 }
 if(!target)return false;
 document.querySelectorAll('[data-vsf-safe-action]').forEach(e=>e.removeAttribute('data-vsf-safe-action'));
 target.setAttribute('data-vsf-safe-action',action);
 return true;
}'''

TAB_JS=r'''(which) => {
 const opts=which==='exact'?['exact matches','exacte overeenkomsten']:['visual matches','visuele overeenkomsten'];
 for(const e of document.querySelectorAll('a,button,[role="tab"]')){
  const text=(e.getAttribute('aria-label')||e.innerText||'').trim().toLowerCase();
  if(opts.some(v=>text===v||text.startsWith(v+' ('))){e.click();return true;}
 }
 return false;
}'''

VISIT_JS=r'''() => {
 // Read the actual visible Visit control.  A link only belongs to the clicked
 // card if it was absent before selecting that card or its destination changed.
 // Do not constrain to the right half of the screen; Lens has several layouts.
 return [...document.querySelectorAll('a[href], [role="link"][data-href]')].filter(a=>{
   const t=(a.innerText||a.getAttribute('aria-label')||'').trim().toLowerCase();
   const r=a.getBoundingClientRect();
   return r.width>0&&r.height>0&&r.bottom>0&&r.top<innerHeight&&
     /^(visit|bezoeken|website bezoeken|view site|visit website|go to website)(?:\s|$)/i.test(t);
 }).map(a=>a.href||a.getAttribute('data-href')).filter(Boolean).slice(0,12);
}'''



def is_blocked(page)->bool:
    if any(w in page.url.lower() for w in ('/sorry/','/recaptcha','/captcha')):return True
    try:
        text=str(page.evaluate("() => (document.body?.innerText||'').slice(0,1000)")).lower()
        return any(t in text for t in ('unusual traffic','not a robot','geen robot','verify you are human'))
    except Exception:return False


class Lens:
    def __init__(self,show_browser=False,profile:Path|None=None):
        self.show_browser=show_browser
        self.on_discovery=None
        default=(Path(os.getenv('LOCALAPPDATA') or str(Path.home()/'.config'))/'VideoSourceFinderClean')
        self.profile=profile or (default/'brave-profile')
        self._driver=None;self._cm=None;self.ctx=None;self.page=None
        self.upload_digest=None
        self.upload_requests=0
        self.upload_reuses=0
        self.last_upload_reused=False
        self._safe_checked=False
        self.safesearch_warning=None
    def __enter__(self):
        try:
            from patchright.sync_api import sync_playwright
        except ImportError as e:raise LensError('patchright niet geïnstalleerd') from e
        self.profile.mkdir(parents=True,exist_ok=True)
        self._cm=sync_playwright();self._driver=self._cm.__enter__()
        try:
            # A persistent context owns a private pipe. Never share that pipe,
            # close another owner's window or remove Chromium's lock files.
            options=dict(executable_path=brave_path(),headless=not self.show_browser,
                         locale='en-US',no_viewport=self.show_browser,
                         args=['--no-first-run','--no-default-browser-check'])
            self.session_mode='persistent'
            try:
                self.ctx=self._driver.chromium.launch_persistent_context(str(self.profile),**options)
            except Exception:
                # The profile may already belong to an interactive Brave window.
                # Use a separate persistent Finder profile without copying cookies.
                spare=self.profile.with_name(self.profile.name+'-lens-only')
                spare.mkdir(parents=True,exist_ok=True)
                self.session_mode='separate_profile'
                self.ctx=self._driver.chromium.launch_persistent_context(str(spare),**options)
            self.page=self.ctx.new_page()
            return self
        except Exception:
            self.__exit__(None,None,None);raise
    def __exit__(self,*args):
        try:
            if self.ctx:
                try:self.ctx.close()
                except Exception:
                    if self.ctx.browser and self.ctx.browser.is_connected():raise
        finally:
            self.ctx=None;self.page=None
            if self._cm:self._cm.__exit__(*args)
            self._cm=None;self._driver=None
    def _check_safesearch_in_results_once(self):
        """Inspect SafeSearch *after* the first Lens result appears, on that page.

        Google's persistent Brave cookies retain the preference. Never visit
        /safesearch, never interrupt uploads, and never assert Off without
        an explicit status in the visible result-screen UI.
        """
        if self._safe_checked:return
        self._safe_checked=True  # one attempt per run, even when UI unavailable
        original=self.page.url
        if '/search' not in original:
            self.safesearch_warning='Nog geen Google Lens-resultaatscherm.'
            print('[SAFESEARCH] Controle niet mogelijk; Lens-zoekactie gaat door.',flush=True)
            return
        try:
            state=self.page.evaluate(SAFE_RESULTS_STATE_JS)
            if state.get('status')=='off':
                print('[SAFESEARCH] Uit bevestigd in Lens-resultaten; geen wijziging nodig.',flush=True)
                return
            # Google's results UI may place SafeSearch in a settings overlay.
            # Open that overlay; do not navigate to a separate settings page.
            if not state.get('safeVisible'):
                self._safe_results_click('gear')
                self.page.wait_for_timeout(250)
                state=self.page.evaluate(SAFE_RESULTS_STATE_JS)
            if state.get('status')=='off':
                print('[SAFESEARCH] Uit bevestigd in Lens-resultaten; geen wijziging nodig.',flush=True)
                return
            if not state.get('offOption') and state.get('safeVisible'):
                self._safe_results_click('safe')
                self.page.wait_for_timeout(250)
                state=self.page.evaluate(SAFE_RESULTS_STATE_JS)
            if state.get('status')=='off':
                print('[SAFESEARCH] Uit bevestigd in Lens-resultaten; geen wijziging nodig.',flush=True)
                return
            if state.get('offOption') and self._safe_results_click('off'):
                self.page.wait_for_timeout(450)
                if '/search' in self.page.url:
                    state=self.page.evaluate(SAFE_RESULTS_STATE_JS)
                    if state.get('status')=='off':
                        print('[SAFESEARCH] Uit bevestigd in Lens-resultaten; voorkeur opgeslagen in Brave.',flush=True)
                        return
                self.safesearch_warning='Uit geselecteerd, maar niet zichtbaar bevestigd.'
                print('[SAFESEARCH] Uit geselecteerd; bevestiging niet zichtbaar, zoeken gaat door.',flush=True)
                return
            self.safesearch_warning='Geen veilige SafeSearch-Uit-bediening op deze Lens-resultatenpagina gevonden.'
            print('[SAFESEARCH] Status niet bevestigd op Lens-resultaten; zoeken gaat door.',flush=True)
        except Exception as exc:
            self.safesearch_warning=str(exc)[:230]
            print('[SAFESEARCH] Controle mislukt; zoeken gaat door.',flush=True)
        finally:
            try:
                if '/search' not in self.page.url:
                    self.page.goto(original,wait_until='domcontentloaded',timeout=12000)
                else:
                    self.page.keyboard.press('Escape')
            except Exception:pass

    def _safe_results_click(self,action:str)->bool:
        if not self.page.evaluate(SAFE_RESULTS_ACTION_JS,action):return False
        try:
            self.page.locator(f'[data-vsf-safe-action="{action}"]').click(timeout=1800)
            return True
        except Exception:return False

    def upload(self,frame:Path):
        from PIL import Image
        from io import BytesIO
        digest=hashlib.sha256(frame.read_bytes()).hexdigest()
        self.last_upload_reused=False
        if digest==self.upload_digest and '/search' in self.page.url:
            self.upload_reuses+=1
            self.last_upload_reused=True
            return
        self.page.goto('https://www.google.com/?hl=en',wait_until='domcontentloaded',timeout=45000)
        if is_blocked(self.page):raise LensError('Google-verificatie vereist; zoekactie niet beschikbaar')
        with Image.open(frame) as im:
            im=im.convert('RGB');im.thumbnail((1600,1600))
            b=BytesIO();im.save(b,format='JPEG',quality=86,optimize=True);payload=b.getvalue()
        self.page.evaluate('''() => {const f=document.createElement('form');f.id='vsf_form';
          f.method='POST';f.action='https://lens.google.com/v3/upload';f.enctype='multipart/form-data';
          const input=document.createElement('input');input.type='file';input.name='encoded_image';f.append(input);
          const src=document.createElement('input');src.type='hidden';src.name='sbisrc';src.value='Google Chrome';f.append(src);
          document.body.append(f);}''')
        self.page.locator('#vsf_form input[type=file]').set_input_files({'name':'frame.jpg','mimeType':'image/jpeg','buffer':payload})
        try:self.page.evaluate("() => document.querySelector('#vsf_form').submit()")
        except Exception as e:
            if 'Execution context was destroyed' not in str(e):raise
        self.page.wait_for_url(lambda u: '/search' in str(u),timeout=35000,wait_until='domcontentloaded')
        self.upload_digest=digest
        self.upload_requests+=1
        self._check_safesearch_in_results_once()

    def tab(self,mode:str)->bool:
        if self.page.evaluate(TAB_JS,mode):
            self.page.wait_for_timeout(1100);return True
        # Fallback only when Google provided a known Lens result token.
        from urllib.parse import urlparse,parse_qsl,urlencode,urlunparse
        u=urlparse(self.page.url)
        q=dict(parse_qsl(u.query,keep_blank_values=True))
        if u.path=='/search' and q.get('vsrid') and u.hostname and u.hostname.endswith('google.com'):
            q['udm']='48' if mode=='exact' else '26'
            self.page.goto(urlunparse(u._replace(query=urlencode(q))),wait_until='domcontentloaded',timeout=20000)
            self.page.wait_for_timeout(1400)
            return True
        return False

    def facebook_auth_cookies(self,temporary:Path)->Path|None:
        """Export only Facebook cookies of our *isolated VSF Brave profile*.

        Use an authenticated session only when it already exists. Consent
        cookies alone don't grant access to private Facebook posts.
        Credentials never appear in the report and this file is deleted by
        the run's TemporaryDirectory cleanup.
        """
        try:
            cookies=self.ctx.cookies(['https://www.facebook.com'])
            names={c.get('name') for c in cookies}
            if not {'c_user','xs'}.issubset(names):return None
            target=temporary/'facebook-session.cookies.txt'
            lines=['# Netscape HTTP Cookie File']
            for c in cookies:
                domain=c.get('domain','')
                if domain not in ('facebook.com','.facebook.com','www.facebook.com','m.facebook.com'):
                    continue
                name=c.get('name','');value=c.get('value','')
                if not name or '\t' in value or '\n' in value:continue
                path=c.get('path') or '/'
                secure='TRUE' if c.get('secure') else 'FALSE'
                expiry=str(max(0,int(c.get('expires') or 0)))
                domain_field=('#HttpOnly_' if c.get('httpOnly') else '')+domain
                lines.append('\t'.join([domain_field,'TRUE' if domain.startswith('.') else 'FALSE',path,secure,expiry,name,value]))
            if len(lines)<3:return None
            target.write_text('\n'.join(lines)+'\n',encoding='utf-8')
            try:target.chmod(0o600)
            except OSError:pass
            return target
        except Exception:return None

    def discover_embedded(self,url:str,timeout_ms:int=26000)->tuple[list[str],str]:
        # The Lens-card click only captures a destination; this independent
        # inspection is the actual publisher/Play/media check.
        print(f'[PAGINA] Bron laden en videospeler onderzoeken: {url[:105]}',flush=True)
        videos,state=discover_embedded_from_page(self,url,timeout_ms=timeout_ms)
        print(f'[PAGINA] {state}; {len(videos)} mogelijke media-URL(s)',flush=True)
        return videos,state

    def restart(self):
        """Reopen a crashed Brave session with the existing isolated profile.

        Restarting does not silently change the browser or cookie source. The
        caller must retry the incomplete Lens frame, not mark it as searched.
        """
        try:
            self.__exit__(None,None,None)
        except Exception:
            # A crashed Chromium process may refuse its close command.
            # __exit__ still releases the driver in its finally block.
            pass
        return self.__enter__()

    def _cards(self,mode:str)->list[dict]:
        self.page.evaluate(CLEAR_MARKERS_JS)
        return self.page.evaluate(CARDS_JS if mode=='exact' else VISUAL_CARDS_JS) or []

    def _inventory(self,deadline:float,mode:str,reference_feature=None)->list[dict]:
        """Inventory cards and score their images in batches by scroll position.

        A viewport screenshot is shared by every visible card at that position.
        A screenshot failure does not discard cards or their direct publisher URLs.
        Unscored cards retain the reliable per-element screenshot fallback.
        """
        seen={}
        self._last_inventory_stats={'viewport_screenshots':0,
                                    'batched_scores':0,
                                    'viewport_failures':0}
        try:self.page.evaluate(RESET_SCROLL_JS)
        except Exception:pass
        for step in range(5):
            if self.on_discovery:self.on_discovery()
            if step and time.monotonic()>deadline:break
            rows=self._cards(mode)
            pending=[]
            for card in rows:
                card['scroll_step']=step
                card['score']=None
                existing=seen.get(card['sig'])
                if existing is None or existing.get('score') is None:
                    pending.append(card)
            if pending and reference_feature is not None:
                try:
                    # CSS pixels exactly match getBoundingClientRect(). A single
                    # decoded screenshot replaces many Playwright locator shots.
                    screenshot=self.page.screenshot(
                        scale='css',full_page=False,animations='disabled',timeout=3000)
                    screen=cv2.imdecode(np.frombuffer(screenshot,dtype=np.uint8),cv2.IMREAD_COLOR)
                    if screen is None:raise ValueError('Onleesbare viewport-opname')
                    self._last_inventory_stats['viewport_screenshots']+=1
                    for card in pending:
                        card['score']=viewport_thumbnail_similarity(
                            reference_feature,screen,card.get('bounds'))
                        if card['score'] is not None:
                            self._last_inventory_stats['batched_scores']+=1
                except Exception:
                    self._last_inventory_stats['viewport_failures']+=1
            for card in rows:
                current=seen.get(card['sig'])
                if current is not None:
                    links=list(dict.fromkeys(current.get('links',[])+card.get('links',[])))
                    current['links']=card['links']=links
                if current is None or (current.get('score') is None and card.get('score') is not None):
                    seen[card['sig']]=card
            if len(seen)>=75:break
            try:self.page.evaluate(SCROLL_JS);self.page.wait_for_timeout(300)
            except Exception:break
        try:self.page.evaluate(RESET_SCROLL_JS)
        except Exception:pass
        return list(seen.values())[:75]

    def _restore(self,card:dict,lens_url:str,mode:str)->str|None:
        """Find the same card with a fast scroll hint and the original fallback."""
        if self.page.url!=lens_url:
            self.page.goto(lens_url,wait_until='domcontentloaded',timeout=16000)
            self.tab(mode)

        def current_match():
            for row in self._cards(mode):
                if row['sig']==card['sig']:
                    return row['id']
            return None

        # Most cards are still visible after the previous card click.
        identity=current_match()
        if identity:return identity
        step=card.get('scroll_step')
        if isinstance(step,int) and 0<=step<5:
            try:
                self.page.evaluate(JUMP_SCROLL_JS,step)
                self.page.wait_for_timeout(100)
                identity=current_match()
                if identity:return identity
            except Exception:pass
        # Google may have reordered cards, rendered an internal scroller or
        # changed the page after opening a preview. Preserve the old search.
        self.page.evaluate(RESET_SCROLL_JS)
        for i in range(6):
            identity=current_match()
            if identity:return identity
            self.page.evaluate(SCROLL_JS)
            self.page.wait_for_timeout(200)
        return None

    def _open_card(self,card:dict,lens_url:str,mode:str)->list[str]:
        """Follow one identified tile, retrying independent click routes.

        Every route re-identifies that same card in the current DOM; it never
        arbitrarily picks the first matching selector or a global Visit link.
        """
        self._last_card_reason='CARD_NOT_FOUND_AFTER_RESTORE'
        self._last_card_errors=[]
        found=[];clicked=0
        routes=['title','image','card'] if mode=='visual' else ['card','image','title']
        for route in routes:
            if found:break
            for retry in range(2):
                try:
                    if self.page.url==lens_url and retry:
                        dismiss_overlays(self.page)
                    identity=self._restore(card,lens_url,mode)
                    if identity is None:
                        self._last_card_errors.append('Card not restored: '+str(card.get('sig',''))[:70])
                        break
                    selectors={'title':f'[data-vsf-title="{identity}"]',
                               'image':f'img[data-vsf-img="{identity}"]',
                               'card':f'[data-vsf-card="{identity}"]'}
                    target=self.page.locator(selectors[route])
                    count=target.count() if hasattr(target,'count') else 1
                    if count!=1:
                        self._last_card_errors.append(f'{route}: expected one target, found {count}')
                        break
                    known_pages=set(self.ctx.pages)
                    try:before_visits=set(filter(None,(clean_url(u) for u in (self.page.evaluate(VISIT_JS) or []))))
                    except Exception:before_visits=set()
                    seen_pages=[]
                    def new_page(p):seen_pages.append(p)
                    def navigated(frame):
                        try:
                            if frame==self.page.main_frame:
                                u=clean_url(frame.url)
                                if u:found.append(u)
                        except Exception:pass
                    def requested(request):
                        try:
                            if not request.is_navigation_request():return
                            frame=request.frame
                            if frame.parent_frame is not None:return
                            if frame.page in known_pages and frame.page is not self.page:return
                            u=clean_url(request.url)
                            if u:found.append(u)
                        except Exception:pass
                    registered=[]
                    try:
                        if hasattr(self.ctx,'on'):
                            self.ctx.on('page',new_page);registered.append((self.ctx,'page',new_page))
                            self.ctx.on('request',requested);registered.append((self.ctx,'request',requested))
                        if hasattr(self.page,'on'):
                            self.page.on('framenavigated',navigated)
                            registered.append((self.page,'framenavigated',navigated))
                        try:
                            target.click(timeout=2000)
                            clicked+=1
                        except Exception as exc:
                            self._last_card_errors.append(f'{route}: '+str(exc).split('\n')[0][:160])
                            continue
                        until=time.monotonic()+2.1
                        while time.monotonic()<until:
                            external=clean_url(self.page.url)
                            if external:found.append(external)
                            for page in set(self.ctx.pages)|set(seen_pages):
                                if page in known_pages:continue
                                try:
                                    u=clean_url(page.url)
                                    if u:found.append(u)
                                except Exception:pass
                            if not found and self.page.url==lens_url:
                                try:
                                    visits=set(filter(None,(clean_url(u) for u in (self.page.evaluate(VISIT_JS) or []))))
                                    found.extend(sorted(visits-before_visits))
                                except Exception:pass
                            if found:break
                            try:self.page.wait_for_timeout(150)
                            except Exception:break
                    finally:
                        for obj,event,callback in registered:
                            try:obj.remove_listener(event,callback)
                            except Exception:pass
                        for page in set(self.ctx.pages)|set(seen_pages):
                            if page in known_pages:continue
                            try:page.close()
                            except Exception:pass
                    if found:break
                    # A preview may have opened a modal, restore clean state.
                    try:self.page.keyboard.press('Escape')
                    except Exception:pass
                except Exception as exc:
                    self._last_card_errors.append(f'{route}: '+str(exc).split('\n')[0][:160])
            # An unsuccessful route does not terminate this card or the run.
        if self.page.url!=lens_url:
            try:self.page.goto(lens_url,wait_until='domcontentloaded',timeout=16000);self.tab(mode)
            except Exception:pass
        self._last_card_reason=('DESTINATION_CAPTURED' if found else
                                ('CLICKED_BUT_NO_EXTERNAL_URL' if clicked else 'CARD_CLICK_FAILED'))
        return list(dict.fromkeys(found))

    def collect(self,ref_frame:Path,mode:str,diag:Path,deadline:float)->list[dict]:
        if mode not in ('exact','visual'):raise ValueError(mode)
        diag.mkdir(parents=True,exist_ok=True)
        self.card_counts={}
        self.upload(ref_frame)
        reused_upload=self.last_upload_reused
        if not self.tab(mode):
            (diag/'summary.json').write_text(json.dumps({'mode':mode,'error':'result tab not found'}),encoding='utf-8')
            return []
        if is_blocked(self.page):raise LensError('Google toont menselijke verificatie')
        self.page.wait_for_timeout(1200)
        lens_url=self.page.url
        ref=feature(cv2.imread(str(ref_frame)),0)
        cards=self._inventory(deadline,mode,ref)
        # Only tiles that were clipped or could not be read in a shared
        # screenshot use the original locator screenshot method.
        fallback_shots=0
        # Reserve time for cards whose actual destination requires a click.
        shot_limit=time.monotonic()+max(0,deadline-time.monotonic())*.12
        if not hasattr(self,'_resolved_cards'):
            self._resolved_cards={}
        for card in cards:
            card['resolution_hint']=resolution_hint(card['text'])
            card['direct']=[u for raw in card['links'] if (u:=clean_url(raw))]
            if card.get('score') is not None or card['direct'] or time.monotonic()>=shot_limit:
                continue
            try:
                ident=self._restore(card,lens_url,mode)
                if ident:
                    target=self.page.locator(f'img[data-vsf-img="{ident}"]')
                    if target.count()==1:
                        shot=target.screenshot(timeout=1200)
                        card['score']=thumb_similarity(ref,shot)
                        fallback_shots+=1
            except Exception:pass
        # Restore v2.0 preference for VISUAL evidence over large Lens IMAGE previews.
        def rank(card):
            text=card.get('text','')
            media=bool(re.search(r'facebook|youtube|x.com|twitter|tiktok|instagram|video|vimeo',text,re.I))
            return (int((card.get('score') or 0)>=.38),float(card.get('score') or 0),int(media))
        cards.sort(key=rank,reverse=True)
        # Interleave strong social previews with the overall visual ranking.
        social=[c for c in cards if not c['direct'] and re.search(r'\b(?:x\.com|twitter|instagram|facebook)\b',c.get('text',''),re.I)]
        for i,c in enumerate(social[:4]):
            pos=cards.index(c)
            cards.insert(min(pos,2*i+1),cards.pop(pos))
        if mode=='visual' and cards:
            deadline=max(deadline,time.monotonic()+min(12,len(cards)*.45))
        hits=[];audited=[];clicked=0;errors=[]
        for card in cards:
            if self.on_discovery:self.on_discovery()
            # Direct destinations and previously resolved cards are free even
            # after the browser click deadline. Only reuse stable image identities.
            cache_key=(card.get('text',''),card.get('sig',''))
            reusable=bool(cache_key[0] and card.get('src'))
            targets=list(card['direct'])
            if not targets and reusable:
                targets=self._resolved_cards.get(cache_key,[])
            method='card_direct' if targets else 'card_preview'
            attempted=False
            # Continue within the actual per-frame deadline; a fixed 22-click
            # cut-off previously discarded relevant cards despite spare time.
            if not targets and time.monotonic()<deadline-1:
                attempted=True
                try:targets=self._open_card(card,lens_url,mode)
                except Exception as exc:errors.append(str(exc)[:100])
                clicked+=1
                if targets and reusable:
                    self._resolved_cards[cache_key]=targets
            audited.append({'text':card['text'][:140],
                            'resolution_hint':card['resolution_hint'],
                            'url_count':len(targets),
                            'inspected':bool(targets),
                            'attempted':attempted,
                            'method':method if targets else 'NO_URL',
                            'reason': (self._last_card_reason if attempted and not targets else None),
                            'native_link_count':card.get('linkCount',len(card.get('links',[]))),
                            'title_click_target':bool(card.get('titleTarget')),
                            'click_errors':list(getattr(self,'_last_card_errors',[]))[:3] if attempted else []})
            for url in dict.fromkeys(targets):
                hits.append({'url':url,'title':card['text'],'mode':mode,
                             'thumbnail_score':card.get('score'),
                             'image_resolution_hint':card['resolution_hint'],
                             'evidence':method,'search_frame':ref_frame.name})
        unique={}
        for hit in hits:
            key=canonical(hit['url'])
            if key not in unique or (hit.get('thumbnail_score') or 0)>(unique[key].get('thumbnail_score') or 0):
                unique[key]=hit
        summary={'mode':mode,'cards':len(cards),'clicked':clicked,'source_urls':len(unique),
                 'image_upload_reused':reused_upload,
                 'viewport_screenshots':self._last_inventory_stats['viewport_screenshots'],
                 'batched_thumbnail_scores':self._last_inventory_stats['batched_scores'],
                 'viewport_failures':self._last_inventory_stats['viewport_failures'],
                 'individual_thumbnail_screenshots':fallback_shots,
                 'cards_inspected':sum(bool(x['inspected']) for x in audited),
                 'cards_attempted':sum(bool(x['attempted']) for x in audited),
                 'card_audit':audited,'errors':errors[:15],
                 'cards_with_native_links':sum(bool(x.get('native_link_count')) for x in audited),
                 'cards_with_title_target':sum(bool(x.get('title_click_target')) for x in audited)}
        self.card_counts={'cards':len(cards),'resolved':summary['cards_inspected']}
        (diag/'summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf-8')
        print(f'[LENS {mode}] kaarten={len(cards)}, onderzocht={summary["cards_inspected"]}, kaartkliks={clicked}, URLs={len(unique)}',flush=True)
        if self.show_browser:
            try:self.page.screenshot(path=str(diag/'lens.png'))
            except Exception:pass
        return list(unique.values())




def normalize_media_embed(raw:str)->str|None:
    """Normalize recognized player embed URLs into supported yt-dlp URLs."""
    url=clean_url(raw)
    if not url:return None
    p=urlparse(url);host=(p.hostname or '').lower()
    if (host.endswith('youtube.com') or host.endswith('youtube-nocookie.com')) and p.path.startswith(('/embed/','/shorts/')):
        ident=p.path.split('/')[2]
        return 'https://www.youtube.com/watch?v='+ident if re.fullmatch(r'[\w-]{6,}',ident) else None
    if host=='player.vimeo.com' and p.path.startswith('/video/'):
        ident=p.path.split('/')[2]
        return 'https://vimeo.com/'+ident if ident.isdigit() else None
    if host.endswith('facebook.com') and p.path=='/plugins/video.php':
        nested=parse_qs(p.query).get('href',[None])[0]
        return clean_url(nested) if nested else None
    # An X/Twitter widget document is not a playable video. Extract an actual
    # status identifier only from the supported Embed URL; otherwise reject it.
    if host=='platform.twitter.com':
        ident=parse_qs(p.query).get('id',[None])[0]
        if p.path=='/embed/Tweet.html' and ident and re.fullmatch(r'\d{8,25}',ident):
            return 'https://x.com/i/status/'+ident
        return None
    if any(host==v or host.endswith('.'+v) for v in
           ('youtube.com','youtu.be','vimeo.com','facebook.com','x.com','twitter.com',
            'instagram.com','tiktok.com','reddit.com','dailymotion.com','streamable.com')):
        return url
    if p.path.lower().endswith(('.mp4','.webm','.mov','.mkv','.m4v','.m3u8','.mpd')):return url
    return None


def use_explicit_site_cookies(ctx, target_url:str)->int:
    """Use explicit Netscape cookies for publisher inspection, not Google Lens.

    Domains are restricted to known video/social platforms; cookies never
    appear in diagnostics.  This does not override CAPTCHA, private content,
    payment or server-side access control.
    """
    name=os.getenv('VSF_COOKIE_FILE')
    if not name:return 0
    path=Path(name)
    if not path.is_file():return 0
    host=(urlparse(target_url).hostname or '').lower().removeprefix('www.')
    services=('facebook.com','instagram.com','tiktok.com','x.com','twitter.com',
              'youtube.com','youtu.be','reddit.com','vimeo.com')
    if not any(host==domain or host.endswith('.'+domain) for domain in services):return 0
    selected=[]
    now=int(time.time())
    try:
        for line in path.read_text(encoding='utf-8-sig',errors='replace').splitlines():
            if not line or (line.startswith('#') and not line.startswith('#HttpOnly_')):continue
            parts=line.split('\t')
            if len(parts)!=7:continue
            domain,subdomains,where,secure,expiry,cookie_name,value=parts
            http_only=domain.startswith('#HttpOnly_')
            domain=domain.removeprefix('#HttpOnly_').lower().strip()
            stripped=domain.lstrip('.')
            if not (host==stripped or host.endswith('.'+stripped)):continue
            if not cookie_name or not stripped or not value:continue
            try:until=int(expiry)
            except ValueError:continue
            if until>0 and until<=now:continue
            item={'name':cookie_name,'value':value,'domain':domain,
                  'path':where if where.startswith('/') else '/',
                  'secure':secure.upper()=='TRUE','httpOnly':http_only}
            if until>0:item['expires']=until
            selected.append(item)
            if len(selected)>=180:break
        if selected:ctx.add_cookies(selected)
        return len(selected)
    except Exception:
        return 0


def discover_embedded_from_page(lens:Lens,url:str,timeout_ms:int=26000)->tuple[list[str],str]:
    """Inspect the publisher in a separate tab, including Play and late media.

    Google Lens tile discovery only captures the publisher URL. The publisher
    inspector performs the actual, bounded media investigation; yt-dlp and the
    matcher determine whether its extracted media is valid and relevant.
    """
    from publisher import inspect_publisher
    if lens.ctx is None:
        return [],'browser_context_unavailable'
    return inspect_publisher(lens.ctx,url,clean=clean_url,
                             normalize=normalize_media_embed,
                             dismiss=dismiss_overlays,
                             add_site_cookies=use_explicit_site_cookies,
                             timeout_ms=timeout_ms)
