"""Inspect publisher pages until usable video evidence is found or time expires.

A Lens card supplies a *publisher URL*, not proof of playable video. Browser
inspection is deliberately separate from both Lens card navigation and the
final, file-based video identity/quality checks. Nothing here asserts identity.
"""
from __future__ import annotations

import time
from urllib.parse import urlparse, parse_qs

MEDIA_SUFFIXES = ('.mp4', '.webm', '.m4v', '.mov', '.m3u8', '.mpd')
SEGMENT_SUFFIXES = ('.ts', '.m4s', '.vtt', '.srt', '.jpg', '.jpeg', '.png', '.gif')
MEDIA_MIME = ('video/', 'application/vnd.apple.mpegurl',
              'application/x-mpegurl', 'application/dash+xml')

VIDEO_STATE_JS = r'''() => [...document.querySelectorAll('video')].map(v => {
 const rect=v.getBoundingClientRect(),css=getComputedStyle(v);
 return {ready:v.readyState,paused:v.paused,ended:v.ended,
   time:Number(v.currentTime||0),width:v.videoWidth,height:v.videoHeight,
   visible:rect.width>50&&rect.height>35&&css.display!=='none'&&css.visibility!=='hidden',
   src:v.currentSrc||v.src||'',error:v.error?v.error.code:null};
})'''

PLAYER_STATE_JS = r'''() => {
 const visible=e=>{const r=e.getBoundingClientRect(),s=getComputedStyle(e);
   return r.width>50&&r.height>35&&s.display!=='none'&&s.visibility!=='hidden';};
 const video=[...document.querySelectorAll('video')].some(visible);
 const iframe=[...document.querySelectorAll('iframe')].some(e=>visible(e)&&
    /youtube|vimeo|facebook|instagram|tiktok|twitter|player|video|embed|brightcove|jwplayer/i.test(e.src||''));
 const button=[...document.querySelectorAll('button,[role="button"],input[type="button"]')].some(e=>{
   const b=e.getBoundingClientRect(),css=getComputedStyle(e);
   if(b.width<=4||b.height<=4||css.display==='none'||css.visibility==='hidden')return false;
   const text=(e.getAttribute('aria-label')||e.getAttribute('title')||e.innerText||e.value||'').trim();
   return /^(play|play video|play now|watch video|start video|afspelen|video afspelen|bekijken|lecture|abspielen|▶)$/i.test(text);
 });
 return {video,iframe,button,visible:video||iframe||button};
}'''

PLAY_MARK_JS = r'''() => {
 document.querySelectorAll('[data-vsf-publisher-play]').forEach(e=>e.removeAttribute('data-vsf-publisher-play'));
 const visible=e=>{const r=e.getBoundingClientRect(),s=getComputedStyle(e);
   return r.width>4&&r.height>4&&s.visibility!=='hidden'&&s.display!=='none';};
 const text=e=>(e.getAttribute('aria-label')||e.getAttribute('title')||e.innerText||e.value||'').trim();
 const buttons=[...document.querySelectorAll('button,[role="button"],input[type="button"]')];
 const control=buttons.find(e=>visible(e)&&/^(play|play video|play now|watch video|start|start video|afspelen|video afspelen|bekijken|lecture|abspielen|▶)$/i.test(text(e)));
 if(!control)return false;
 control.setAttribute('data-vsf-publisher-play','yes');return true;
}'''

PUBLISHER_MEDIA_JS = r'''() => {
 const found=[];const add=(url,kind)=>{if(url&&/^https?:\/\//i.test(url))found.push({url,kind});};
 for(const v of document.querySelectorAll('video'))if(v.currentSrc)add(v.currentSrc,'media');
 for(const e of document.querySelectorAll('video[src],video source[src],source[src]'))add(e.src,'media');
 for(const e of document.querySelectorAll('iframe[src]'))add(e.src,'embed');
 for(const e of document.querySelectorAll('meta[property="og:video"],meta[property="og:video:url"],meta[property="og:video:secure_url"],meta[name="twitter:player"]'))add(e.content,'embed');
 for(const script of document.querySelectorAll('script[type="application/ld+json"]')){
  try{const scan=o=>{if(!o||typeof o!=='object')return;
   if(Array.isArray(o)){o.forEach(scan);return;}
   const typ=o['@type'];
   if(typ==='VideoObject'||(Array.isArray(typ)&&typ.includes('VideoObject'))){
    if(typeof o.contentUrl==='string')add(o.contentUrl,'media');
    if(typeof o.embedUrl==='string')add(o.embedUrl,'embed');
   }
   Object.values(o).forEach(x=>{if(x&&typeof x==='object')scan(x)});
  };scan(JSON.parse(script.textContent));}catch(e){}
 }
 for(const e of document.querySelectorAll('link[rel=canonical],meta[property="og:url"]'))
   add(e.href||e.content,'embed');
 for(const e of document.querySelectorAll('video[data-src],source[data-src],iframe[data-src]'))
   try{add(new URL(e.dataset.src,location.href).href,'embed')}catch{}
 for(const e of performance.getEntriesByType('resource'))
   if(/\.(m3u8|mpd)(?:\?|$)/i.test(e.name))add(e.name,'media');
 return found.slice(0,80);
}'''


def is_byte_fragment(url):
    parsed=urlparse(url)
    host=(parsed.hostname or '').lower()
    return (any(host==h or host.endswith('.'+h) for h in ('fbcdn.net','cdninstagram.com'))
            and bool({'bytestart','byteend'} & parse_qs(parsed.query,keep_blank_values=True).keys()))


def _media_request(url: str, resource_type: str = '', content_type: str = '') -> bool:
    """Recognize a potential full media stream, not playlist segments or widgets."""
    path = urlparse(url).path.lower()
    if path.endswith(SEGMENT_SUFFIXES):
        return False
    if path.endswith(MEDIA_SUFFIXES):
        return True
    mime = content_type.lower().split(';', 1)[0].strip()
    return mime.startswith(MEDIA_MIME) or resource_type == 'media'


def _plausible_embedded_player(url: str) -> bool:
    """Conservatively filter generic social/share widgets from player iframes."""
    parsed = urlparse(url)
    host = (parsed.hostname or '').lower().removeprefix('www.')
    path = parsed.path.lower()
    if path.endswith(MEDIA_SUFFIXES):
        return True
    if host in ('youtube.com', 'm.youtube.com', 'youtu.be', 'youtube-nocookie.com'):
        return host == 'youtu.be' or path.startswith(('/watch', '/shorts/', '/embed/'))
    if host == 'vimeo.com' or host == 'player.vimeo.com':
        return path.strip('/').isdigit() or path.startswith('/video/')
    if host.endswith('facebook.com'):
        return ('/videos/' in path or '/reel/' in path or '/posts/' in path
                or path.startswith('/watch'))
    if host in ('x.com', 'twitter.com'):
        return '/status/' in path
    if host.endswith('instagram.com'):
        return path.startswith(('/p/', '/reel/', '/tv/'))
    if host.endswith('tiktok.com'):
        return '/video/' in path
    if host.endswith('reddit.com'):
        return '/comments/' in path
    if host.endswith('dailymotion.com'):
        return path.startswith(('/video/', '/embed/video/'))
    if host.endswith('streamable.com'):
        return bool(path.strip('/'))
    return False


def _read_media(page, normalize) -> list[str]:
    """Only known media/player URLs, never an arbitrary HTML iframe."""
    out = []
    for frame in list(page.frames):
        try:
            entries = frame.evaluate(PUBLISHER_MEDIA_JS) or []
        except Exception:
            continue
        for entry in entries:
            url = normalize(entry.get('url', ''))
            if (entry.get('kind') == 'embed' and url and
                    not _plausible_embedded_player(url)):
                continue
            if url and url not in out:
                out.append(url)
    return out


def _states(page) -> list[dict]:
    out = []
    for frame in list(page.frames):
        try:
            out.extend(frame.evaluate(VIDEO_STATE_JS) or [])
        except Exception:
            continue
    return out


def _player_visible(page) -> bool:
    for frame in list(page.frames):
        try:
            if (frame.evaluate(PLAYER_STATE_JS) or {}).get('visible'):
                return True
        except Exception:
            continue
    return False


def _dismiss_all(page, dismiss) -> list[str]:
    out = []
    for frame in list(page.frames):
        try:
            out.extend(dismiss(frame, max_actions=2))
        except Exception:
            continue
    return out[:10]


def _try_play(page) -> bool:
    """Click a real control if available; a call to play() alone is not success."""
    for frame in list(page.frames):
        try:
            if frame.evaluate(PLAY_MARK_JS):
                frame.locator('[data-vsf-publisher-play="yes"]').click(timeout=1600)
                return True
        except Exception:
            continue
    for frame in list(page.frames):
        try:
            result = frame.evaluate('''() => {
              const v=[...document.querySelectorAll('video')].find(e=>
                e.getBoundingClientRect().width>50&&e.paused);
              if(!v)return false;
              v.muted=true;v.play().catch(()=>{});return true;
            }''')
            if result:
                return True  # attempt, not playback confirmation
        except Exception:
            continue
    return False


def inspect_publisher(ctx, url: str, *, clean, normalize, dismiss,
                      add_site_cookies, timeout_ms: int = 26000) -> tuple[list[str], str]:
    """Investigate a publisher in an isolated tab, prioritizing visible players.

    A player already in view stops auto-scrolling. The inspector waits for late
    injection, tries Play, polls media and playback progress, and closes only
    when it has an actionable URL or the bounded investigation is exhausted.
    An embed URL is a candidate for yt-dlp, not a claim of verified playback.
    """
    target = clean(url)
    if not target:
        return [], 'invalid_public_url'
    page = None
    start = time.monotonic()
    duration = max(6.0, min(35.0, timeout_ms / 1000.0))
    final_deadline = start + duration
    captured = []
    play_attempted = False
    play_attempts = 0
    playback_confirmed = False
    earliest_play_time = None
    scroll_count = 0
    last_scroll = start
    first_player_at = None
    try:
        add_site_cookies(ctx, target)
        page = ctx.new_page()

        def remember(raw, *, network_media=False):
            value = (clean(raw) if network_media else normalize(raw))
            if value and value not in captured:
                captured.append(value)

        def request_seen(req):
            try:
                if _media_request(req.url, req.resource_type):
                    remember(req.url, network_media=True)
            except Exception:
                pass

        def response_seen(resp):
            try:
                if _media_request(resp.url, content_type=resp.headers.get('content-type', '')):
                    remember(resp.url, network_media=True)
            except Exception:
                pass

        page.on('request', request_seen)
        page.on('response', response_seen)
        try:
            page.goto(target, wait_until='domcontentloaded', timeout=min(8000, timeout_ms))
        except Exception as exc:
            # Timeout after a successful navigation is common with slow sites.
            if (urlparse(page.url).hostname or '').lower() != (urlparse(target).hostname or '').lower():
                return [], 'page_navigation_failed: ' + str(exc).splitlines()[0][:130]

        if page.url!=target:
            resolved=normalize(page.url)
            if resolved and _plausible_embedded_player(resolved):
                remember(resolved)
        while time.monotonic() < final_deadline:
            now = time.monotonic()
            _dismiss_all(page, dismiss)
            visible = _player_visible(page)
            states = _states(page)
            if visible and first_player_at is None:
                first_player_at = now
            for state in states:
                if state.get('ready', 0) >= 2 and not state.get('paused', True) and not state.get('ended', False):
                    current = float(state.get('time') or 0)
                    if earliest_play_time is None:
                        earliest_play_time = current
                    elif current > earliest_play_time + 0.35:
                        playback_confirmed = True

            # Give the player a chance to become interactive. Retry boundedly
            # if the first attempted Play had no effect on loading or time.
            if visible and not playback_confirmed and play_attempts < 2:
                if now - (first_player_at or start) >= 0.30 and (
                        play_attempts == 0 or now - (last_play_attempt or start) >= 2.5):
                    play_attempts += 1
                    last_play_attempt = now
                    if _try_play(page):
                        play_attempted = True

            urls = list(dict.fromkeys(captured + _read_media(page, normalize)))
            urls=[u for u in urls if not is_byte_fragment(u) and u.split('#')[0]!=target.split('#')[0]]
            urls.sort(key=lambda u:not urlparse(u).path.lower().endswith(('.m3u8','.mpd')))
            if urls:
                # The downloader/matcher will test media and identity. No claim
                # that the page was successfully played unless progress advanced.
                return urls[:12], ('playback_confirmed' if playback_confirmed else
                                   'media_after_play' if play_attempted else 'media_found')

            # Never scroll a visible player off screen. Only search downward
            # when nothing resembling a playable player has appeared yet.
            if not visible and scroll_count < 3 and now - start >= 3.0 and now - last_scroll >= 2.5:
                try:
                    page.evaluate('() => window.scrollBy(0, Math.max(400, innerHeight*.65))')
                    scroll_count += 1
                    last_scroll = now
                except Exception:
                    pass
            # An existing player may take the full window. For empty articles,
            # avoid exhausting 26s after multiple inspected scroll positions.
            if not visible and scroll_count >= 3 and now - start >= min(16.0, duration*.70):
                break
            page.wait_for_timeout(350)

        if playback_confirmed:
            return [], 'playback_observed_no_extractable_media'
        if _player_visible(page) or _states(page):
            return [], 'player_seen_no_extractable_media'
        return [], 'no_video_found_after_wait'
    except Exception as exc:
        return [], 'page_inspection_error: ' + str(exc).splitlines()[0][:150]
    finally:
        if page is not None:
            try:
                page.close()
            except Exception:
                pass
