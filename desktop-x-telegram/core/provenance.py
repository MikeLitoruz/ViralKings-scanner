"""Public evidence only. Keep page hints separate from verified footage dates."""
import datetime as dt
import ipaddress
import json
import re
import shutil
import socket
import subprocess
import sys
import time
from urllib.parse import urlparse, urlencode
import cv2
import numpy as np
from lens import Lens, canonical, clean_url, is_blocked
from matcher import sample, verify, grab, feature, refine_video

AI = re.compile(r'\b(?:ai[- ]generated|generated (?:by|with|using) ai|deepfake|synthetic media|gemaakt met ai|sora|veo [23]|kling ai|gegenereerd met)\b|#aigenerated', re.I)
STAGED = re.compile(r'\b(?:staged|scripted|skit|prank|satire|parody|geënsceneerd|reenactment)\b', re.I)
FX = re.compile(r'\b(?:cgi|vfx|simulation|digital effects|visual effects|simulatie|computer.generated)\b', re.I)
CLAIM = re.compile(r'\b(?:fact.?check|false claim|debunked|misleading|out of context|hoax|misleidend|ontkracht)\b', re.I)


def public(raw):
    try:
        url = clean_url(raw)
        if not url or len(url) > 2048 or re.search(r'[\s\\]', url):
            return
        p = urlparse(url)
        if p.scheme != "https" or p.port not in (None, 443) or "." not in p.hostname:
            return
        if re.search(r'[?&](?:token|access_token|signature|sig|key|x-amz-[^=]+)=', url, re.I):
            return
        return url
    except Exception:
        return


def day(raw):
    try:
        value = dt.date.fromisoformat(str(raw)[:10])
        if dt.date(1990, 1, 1) <= value <= dt.date.today() + dt.timedelta(days=1):
            return value.isoformat()
    except ValueError:
        pass


def hint(text):
    for pattern, fmt in [(r'\b\d{4}-\d\d-\d\d\b', '%Y-%m-%d'),
                         (r'\b\d{1,2} [A-Za-z]{3} \d{4}\b', '%d %b %Y'),
                         (r'\b[A-Za-z]{3} \d{1,2}, \d{4}\b', '%b %d, %Y'),
                         (r'\b[A-Za-z]+ \d{1,2}, \d{4}\b', '%B %d, %Y'),
                         (r'\b\d{1,2} [A-Za-z]+ \d{4}\b', '%d %B %Y')]:
        found = re.search(pattern, text)
        if found:
            try:
                return day(dt.datetime.strptime(found[0], fmt).date())
            except ValueError:
                pass


def media(url, folder):
    if not all(ipaddress.ip_address(x[4][0]).is_global for x in
               socket.getaddrinfo(urlparse(url).hostname, 443)):
        raise ValueError()
    folder.mkdir()
    cmd = [sys.executable, "-IB", "-X", "utf8", "-m", "yt_dlp", "--ignore-config", "--no-playlist",
           "--playlist-items", "1", "--no-progress", "--no-warnings", "--no-simulate",
           "--socket-timeout", "10", "--retries", "1", "--fragment-retries", "1",
           "--max-filesize", "1G", "--match-filters", "!is_live",
           "-f", "bv*[height<=720]/b/bv*", "-o", "video.%(ext)s",
           "--print", "after_move:%(.{filepath,title,description,upload_date,extractor_key})j", "--", url]
    out = subprocess.run(cmd, cwd=folder, capture_output=True, timeout=90, check=True)
    data = json.loads(out.stdout)
    path = (folder / data["filepath"]).resolve()
    if path.parent != folder.resolve() or not path.is_file():
        raise ValueError()
    stamp = str(data.get('upload_date') or '')
    date = day(stamp[:4]+'-'+stamp[4:6]+'-'+stamp[6:]) if len(stamp)==8 and data.get('extractor_key')!='Generic' else None
    return path, date, str(data.get("title") or "")[:160], str(data.get("description") or "")[:4000]


def frames(path, ref, root):
    selected, images = [], []
    for frame in sorted(ref, key=lambda x: abs(x.t-ref[len(ref)//2].t)):
        if any(np.abs(frame.thumb-other.thumb).mean() < .045 for other in selected):
            continue
        im = grab(path, frame.t, 900)
        if im.std() < 9:
            continue
        selected.append(frame)
        images.append(im)
    if not images:
        images.append(grab(path, ref[0].t, 900))
    images.sort(key=lambda im: cv2.Laplacian(im, cv2.CV_64F).var(), reverse=True)
    h,w = images[0].shape[:2]
    images.append(images[0][h//8:h-h//8,w//8:w-w//8])
    paths = []
    for i, im in enumerate(images[:12]):
        target = root / f"frame{i}.jpg"
        target.write_bytes(cv2.imencode('.jpg', im)[1].tobytes())
        paths.append(target)
    return paths


def compare(path, ref):
    candidate = sample(path)
    for group in [ref] + ([ref[:6], ref[-6:]] if len(ref) >= 10 else []):
        result = verify(group, candidate)
        if group is ref and not result['verified'] and result.get('matched', 0) >= 2:
            result = refine_video(ref, candidate, path, result, max_extra_frames=16)
        if result['verified']:
            return 'Matching footage' if group is ref and result['coverage'] >= .8 else 'Partial match'
    mirrored = [feature(cv2.flip(f.image, 1), f.t) for f in candidate] if len(candidate)<=24 else []
    if mirrored and verify(ref, mirrored)['verified']:
        return 'Mirrored match'
    return ''


def search(browser, query):
    page = browser.ctx.new_page()
    try:
        page.goto("https://www.google.com/search?"+urlencode({"q":query, "hl":"en", "num":10}),
                  wait_until="domcontentloaded", timeout=16000)
        page.wait_for_timeout(900)
        if is_blocked(page):
            raise ValueError()
        return page.locator("a:has(h3)").evaluate_all("""links => links.slice(0,12).map(a =>
            ({url:a.href,title:a.querySelector('h3').innerText.slice(0,180)}))""")
    finally:
        page.close()


def research(root, request, send):
    url = public(request.get('url',''))
    if request.get('url') and not url:
        return send(error="Use a public HTTPS link without credentials or temporary access tokens.")
    ai = bool(request.get('ai'))
    warnings, rows, signals = set(), {}, []
    refpath = root / "reference.mp4"
    source = None
    if url:
        send(status="Retrieving the public video and upload information…")
        try:
            source = media(url, root / "submitted")
        except Exception:
            warnings.add("Submitted URL inaccessible. Its publication date was excluded.")
    if not refpath.exists():
        if not source:
            return send(error="Cannot retrieve this public video. Drop the MP4 to search by footage.")
        refpath = source[0]
    send(status="Selecting distinct reference frames…")
    try:
        ref = sample(refpath, reference=True)
        images = frames(refpath, ref, root)
    except Exception:
        return send(error="Cannot read this video. Check the MP4 and Finder media tools.")

    def add(link, title, origin):
        link = public(link)
        if not link:
            return
        key = canonical(link)
        row = rows.setdefault(key, dict(url=link, title=title[:180], origin=origin,
                                        match='', date=None, basis='', checked=False))
        parsed = urlparse(link)
        if parsed.hostname in ('x.com','www.x.com','twitter.com','www.twitter.com'):
            post = re.search(r'/status/(\d{16,19})(?:/|$)',parsed.path)
            if post:
                stamp = (int(post[1]) >> 22) + 1288834974657
                when = day(dt.datetime.fromtimestamp(stamp/1000, dt.timezone.utc).date())
                if when:
                    row.update(date=when, basis='Post timestamp (UTC)')
        if not row['date'] and hint(title):
            row.update(date=hint(title), basis='Search date estimate')
        return row

    def inspect(row, info, submitted=False):
        path, date, title, description = info
        row['checked'] = True
        match = 'Submitted footage' if path == refpath else compare(path, ref)
        if submitted and not match:
            warnings.add("Could not verify the submitted URL against the MP4. Its date is excluded.")
        if date and row['basis'] != 'Post timestamp (UTC)':
            row.update(date=date, basis="Platform upload date")
        row.update(match=match, title=title or row['title'])
        if ai and match:
            evidence(row, title+' '+description, "Matching upload")

    def evidence(row, text, kind):
        if kind == "Matching upload":
            # Report only an explicit first-person disclosure, never infer truth from keywords.
            for label, pattern in [
                ('AI', r'\b(?:I|we) (?:made|created|generated) (?:this|the) (?:video|clip|footage) (?:using|with|in) (?:AI\b|Sora\b|Veo\b|Kling\b|Runway\b)'),
                ('Staging', r'\b(?:I|we) (?:staged|scripted) (?:this|the) (?:video|clip|scene|prank)\b'),
                ('CGI / simulation', r'\b(?:I|we) (?:rendered|animated) (?:this|the) (?:video|clip|scene) (?:using|with|in) (?:Blender|Unreal Engine|Cinema 4D)\b')]:
                found = re.search(pattern,text,re.I)
                if found:
                    signals.append(dict(label=label, url=row['url'], kind="Upload disclosure", excerpt=found[0]))
        for regex, label in [(AI,'AI'),(FX,'CGI / simulation'),(STAGED,'Staging'),(CLAIM,'Context')]:
            found = regex.search(text)
            if found:
                item = dict(label=label, url=row['url'], kind=kind,
                            excerpt=' '.join(text[max(0,found.start()-55):found.end()+75].split()))
                if item not in signals:
                    signals.append(item)

    if source:
        try:
            inspect(add(url,source[2],'Input'),source,True)
        except Exception:
            warnings.add("Could not compare the URL and local video.")
    claim = ' '.join(str(request.get("context","")).split())[:180] if ai else ''
    def topic(use_claim=True):
        if claim and use_claim:
            return claim
        for row in rows.values():
            if row['match'] and len(row['title']) >= 12 and not row['title'].startswith('http'):
                return row['title'][:100]
        for row in rows.values():
            if len(row['title']) >= 18 and row['origin']=='Lens':
                return row['title'][:95]
        return ''

    def collect(browser, image, mode, budget):
        try:
            results = browser.collect(image, mode, root / (image.stem+mode), budget)
            if not browser.card_counts.get('cards'):
                warnings.add("Some Lens views returned no readable cards.")
            for hit in results:
                row = add(hit['url'],hit.get('title') or '', 'Lens')
                if ai and row:
                    evidence(row,hit.get('title') or '', 'Lens lead')
        except Exception:
            warnings.add("Lens search incomplete. Check the Finder browser or Google verification.")

    def lookup(browser, query, origin):
        try:
            hits = search(browser,query)
            if not hits:
                warnings.add("Some web searches returned no readable results.")
            for hit in hits:
                row = add(hit['url'],hit['title'],origin)
                if ai and row:
                    evidence(row,hit['title'],'Web lead')
        except Exception:
            warnings.add("Web search incomplete. Google may require verification.")

    def ordered():
        return sorted(rows.values(),key=lambda x:x['date'] or '9999')

    def check_one(row, folder):
        row['checked'] = True
        try:
            inspect(row,media(row['url'],folder))
        except Exception:
            row['unavailable'] = True
        finally:
            shutil.rmtree(folder,ignore_errors=True)

    def check_batch(limit, focus=False):
        queue = [r for r in ordered() if not r['checked']]
        if focus:
            queue = [r for r in queue if r['origin']=='Earlier search'] + [r for r in queue if r['origin']!='Earlier search']
        else:
            queue.sort(key=lambda r:r['origin']=='Authenticity')
        pending = queue[:limit]
        for i,row in enumerate(pending,1):
            send(status=f"Comparing footage {i} of {len(pending)} · {len(rows)} unique sources")
            check_one(row, root / ('candidate'+str(sum(r['checked'] for r in rows.values()))))

    try:
        send(status="Opening an isolated Finder browser…")
        with Lens(show_browser=True, profile=root/'brave') as browser:
            if ai:
                send(status="Checking for AI, staged footage and misleading claims…")
                collect(browser,images[0],'exact',time.monotonic()+35)
                if not topic():
                    collect(browser,images[0],'visual',time.monotonic()+30)
                subject = topic()
                if subject:
                    for terms in ['"AI generated" OR deepfake OR CGI OR simulation',
                                  'staged OR scripted OR skit OR prank',
                                  '"fact check" OR debunked OR misleading OR hoax',
                                  'original footage news eyewitness']:
                        lookup(browser,subject+' '+terms,'Authenticity')
                else:
                    warnings.add("No searchable event description. Add context for a targeted authenticity search.")
                # Verify a few promising disclosure hits before the chronology pass.
                leads = {s['url'] for s in signals}
                for n, row in enumerate([r for r in rows.values() if r['url'] in leads and not r['checked']][:3]):
                    send(status=f"Checking authenticity lead {n+1} against the video…")
                    check_one(row,root / ('review'+str(n)))
                send(signals=signals,status="Preliminary review complete. Looking for earlier publications…")
            end = time.monotonic()+180
            for i,image in enumerate(images):
                if time.monotonic() >= end:
                    break
                send(status=f"Google Lens · frame {i+1} of {len(images)} · {len(rows)} unique sources")
                for mode in ('exact','visual'):
                    if ai and not i and (root/(image.stem+mode)).exists():
                        continue
                    if time.monotonic() < end:
                        collect(browser,image,mode,min(end,time.monotonic()+24))
            check_batch(12)
            seen = set()
            for iteration in range(3):
                dates = [r['date'] for r in ordered() if r['match'] and r['date']]
                subject = topic(False)
                if not subject or not dates:
                    break
                query = subject+" before:"+dates[0]
                if query in seen:
                    break
                seen.add(query)
                send(status=f"Searching before {dates[0]} · round {iteration+1} of 3")
                lookup(browser,query,'Earlier search')
                check_batch(6, True)
    except Exception:
        warnings.add("Finder browser unavailable or interrupted. Results are incomplete.")
    if any(r.get('unavailable') for r in rows.values()):
        warnings.add("Some sources could not be retrieved or compared.")
    if ai and not signals:
        warnings.add("No relevant labels found in the accessible sources. Authenticity remains unknown.")
    send(done=True, rows=ordered(), signals=signals, warnings=sorted(warnings))
