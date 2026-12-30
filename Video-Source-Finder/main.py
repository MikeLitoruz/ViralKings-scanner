"""Video Source Finder, clean pipeline: Lens cards -> candidates -> verify -> quality.

Browser is optional (offline tests); all browser calls go through one Brave session.
Normal execution never runs tests, waits for Enter, or overwrites source files.
"""
from __future__ import annotations
import argparse
import threading
from concurrent.futures import Future, ThreadPoolExecutor, wait, FIRST_COMPLETED
from publisher import is_byte_fragment
import numpy as np
import hashlib
import json
import os
import re
import shutil
import tempfile
import time
from datetime import date
from pathlib import Path
from urllib.parse import urlparse, parse_qs
from matcher import FrameReadError,probe,grab,sample,verify,refine_video,quality,unmatte,check_missing_moments
from lens import Lens,canonical,clean_url
from downloader import download, DownloadFailure, runtime_info, redact
from report import write
import cv2

PLATFORMS=('youtube.com','youtu.be','x.com','twitter.com','vimeo.com','instagram.com',
           'facebook.com','tiktok.com','reddit.com','dailymotion.com','streamable.com')

def video_likelihood(url:str)->int:
    host=(urlparse(url).hostname or '').lower().removeprefix('www.')
    if host=='t.me' and re.fullmatch(r'/[a-zA-Z]\w{3,31}/\d+/?',urlparse(url).path):
        return 4
    if host in ('youtube.com','youtu.be'):return 5
    if host in ('x.com','twitter.com','vimeo.com','streamable.com','threads.com'):return 4
    if any(host==s or host.endswith('.'+s) for s in PLATFORMS):return 3
    if urlparse(url).path.lower().endswith(('.mp4','.mov','.webm','.mkv','.m4v','.m3u8','.mpd')):return 4
    return 0


def is_discovery_page(url:str)->bool:
    """Platform discovery/search listings are not individual video sources.

    A listing can contain a playable media item, but passing the listing to
    yt-dlp as a *single clip* wastes the bounded attempt budget.  Do not
    mistake actual TikTok /@user/video/ID or YouTube /watch URLs for listings.
    """
    parsed=urlparse(url)
    host=(parsed.hostname or '').lower().removeprefix('www.').removeprefix('m.')
    path=parsed.path.rstrip('/').lower()
    # A platform homepage, profile, consent or discovery listing is not a
    # video URL.  Do not confuse successful Lens navigation with a media item.
    if host in ('consent.youtube.com', 'myprivacy.dpgmedia.be'):
        return True
    if host in ('youtube.com', 'youtu.be', 'facebook.com', 'instagram.com',
                'tiktok.com', 'reddit.com', 'x.com', 'twitter.com') and path in ('', '/'):
        return True
    if host == 'tiktok.com' and (path in ('/discover', '/search', '/following', '/explore')
                                 or path.startswith(('/discover/', '/search/'))):
        return True
    if host == 'tiktok.com' and path.startswith('/@') and '/video/' not in path:
        return True
    if host == 'facebook.com' and path.count('/') == 1 and path not in (
            '/watch', '/reel', '/reels', '/videos', '/groups', '/posts'):
        return True  # page/profile, not a specific video or post
    if host == 'instagram.com' and path.count('/') == 1 and path not in (
            '/p', '/reel', '/reels', '/tv', '/stories'):
        return True  # profile
    if host == 'youtube.com' and (path.startswith(('/hashtag/', '/feed/', '/channel/', '/@'))
                                   or path in ('/hashtag', '/channel', '/shorts')):
        return True
    if host == 'reddit.com' and (path.count('/') == 2 and path.startswith('/r/')
                                 or path.startswith(('/user/', '/u/'))):
        return True
    if host == 'youtube.com' and path == '/watch' and not parse_qs(parsed.query).get('v'):
        return True
    if host == 'instagram.com' and (path.startswith('/explore/') or path == '/explore'):
        return True
    if host in ('x.com', 'twitter.com') and '/status/' not in path and path.count('/') <= 1:
        return True
    if host in ('youtube.com','youtu.be') and (path in ('/results','/feed','/playlist') or path.startswith('/results/')):
        return True
    if host=='reddit.com' and (path=='/search' or path.startswith('/search/') or
                                (path.startswith('/r/') and path.endswith('/search'))):
        return True
    return False


# Metadata-based relevance only changes investigation order. A short name or an
# inaccurate filename must never establish identity or exclude any candidate.
TOPIC_STOPWORDS={'video','footage','watch','clip','original','full','the','and','for',
                 'with','after','from','this','that','their','have','state','local',
                 'scene','news','part','near','over','into','under','source','best',
                 'mp4','mov','webm','youtube','facebook','instagram','twitter',
                 'today','yesterday','several','caught','camera','recording'}


def topic_relevance(reference_name:str, title:str)->float:
    """A soft title overlap score; does not prove two videos show the same shot."""
    def tokens(value):
        return {x for x in re.findall(r'[^\W_]{4,}',value.casefold())
                if x not in TOPIC_STOPWORDS and not x.isdigit()}
    ref=tokens(reference_name)
    candidate=tokens(title)
    if len(ref)<2 or not candidate:
        return 0.
    matches=len(ref & candidate)
    # One generic word must not beat genuine visual evidence.
    if matches<2:
        return 0.
    return round(matches / max(2, min(len(ref), len(candidate))), 4)


def _quality_rank(q:dict, verdict:dict)->tuple:
    low=q.get('detail_ratio') or 1.
    high=q.get('detail_ratio_1920') or low
    detail=.55*low+.45*high
    score=detail + {'less':.14,'more':-.14}.get(q.get('overlay'),0)
    score-=min(.2,max(0,(q.get('noise_ratio') or 1)-1.2)*.3)
    return (int(q['improved']),round(score,3),verdict.get('coverage',0),verdict.get('geometric_score',0))


def _bitrate_tie_preference(candidate:dict, incumbent:dict)->bool|None:
    """Use real video-stream bitrate only for nearly identical, comparable encodes.

    Different codecs/resolutions/frame rates are never compared via bitrate.
    A 10% stream-bitrate gap can break a genuine visual tie, not defeat a
    clearly better image. File size and container bitrate are report-only.
    """
    q = candidate['quality']
    prior = incumbent['quality']
    if bool(q.get('improved')) != bool(prior.get('improved')):
        return None
    if q.get('scale_agreement') == 'conflict' or prior.get('scale_agreement') == 'conflict':
        return None
    if any((item.get('aligned_frames_1920') or 0) < 2 for item in (q, prior)):
        return None
    for field in ('detail_ratio', 'detail_ratio_1920'):
        try:
            if abs(float(q[field]) - float(prior[field])) > 0.01:
                return None
        except (KeyError, ValueError, TypeError):
            return None

    a = candidate.get('technical') or {}
    b = incumbent.get('technical') or {}
    codec = a.get('video_codec')
    if not codec or codec != b.get('video_codec'):
        return None
    if (a.get('width'), a.get('height')) != (b.get('width'), b.get('height')):
        return None
    if not a.get('width') or not a.get('height'):
        return None
    try:
        if abs(float(a['duration']) - float(b['duration'])) > max(.15, .01 * float(b['duration'])):
            return None
        if abs(float(a['frame_rate']) - float(b['frame_rate'])) > .10:
            return None
        candidate_rate = float(a['video_bitrate'])
        incumbent_rate = float(b['video_bitrate'])
    except (ValueError, TypeError, KeyError):
        return None
    if min(candidate_rate, incumbent_rate) <= 0:
        return None
    if candidate_rate >= incumbent_rate * 1.10:
        return True
    if incumbent_rate >= candidate_rate * 1.10:
        return False
    return None


def _prefer_candidate(candidate:dict, incumbent:dict|None)->tuple[bool,str]:
    """Prefer measured visual quality; bitrate may decide a comparable tie."""
    if incumbent is None:
        return True, 'eerste geverifieerde kandidaat'
    if candidate['rank'][:2]!=incumbent['rank'][:2]:
        return candidate['rank']>incumbent['rank'], 'Beelddetail, ruis en vaste overlays'
    preference = _bitrate_tie_preference(candidate, incumbent)
    if preference is not None:
        return preference, 'videobitrate bij vrijwel gelijke beeldkwaliteit en identieke encoding-eigenschappen'
    return candidate['rank'] > incumbent['rank'], 'beeldkwaliteit 850/1920px en videomatch'



PLAYER_CHECKS = 15

MAX_ATTEMPTS = 24
MAX_EXTRA_ATTEMPTS = 12  # bounded allowance for repeated versions and identical bytes
RETRYABLE_FAILURES = ('DOWNLOAD_FAILED','MEDIA_UNREADABLE','FRAME_READ_FAILED','ANALYSIS_FAILED')
FAILED_STATES = ('AUTH_REQUIRED','MEDIA_INVALID_OR_ANALYSIS_FAILED') + RETRYABLE_FAILURES


def _analysis_failure(row, exc, phase):
    status = ('FRAME_READ_FAILED' if isinstance(exc, FrameReadError) else
              'MEDIA_UNREADABLE' if phase == 'probe' else
              'DOWNLOAD_FAILED' if phase == 'download' else 'ANALYSIS_FAILED')
    row.update(status=status, error_category=type(exc).__name__, failure_stage=phase)


def _budget_key(hit):
    origin = hit.get('origin_article') or ''
    if origin and _direct_media(hit['url']) and _source_family(origin) in ('instagram','facebook','x'):
        return canonical(origin)
    if _source_family(hit['url']) == 'x' and '/status/' in hit['url']:
        return canonical(hit['url'])
    return _media_identity(hit)

RELEASE = '3.3.0'


def _image_pixels(hit: dict) -> int:
    value = hit.get('image_resolution_hint') or ()
    try:
        return max(0, int(value[0]) * int(value[1]))
    except (IndexError, TypeError, ValueError):
        return 0


def _source_family(url: str) -> str:
    host = (urlparse(url).hostname or '').lower().removeprefix('www.')
    if host in ('x.com', 'twitter.com', 'video.twimg.com', 't.co'):
        return 'x'
    if host in ('youtube.com', 'youtu.be', 'm.youtube.com', 'youtube-nocookie.com'):
        return 'youtube'
    if host.endswith('.facebook.com') or host in ('facebook.com', 'fb.watch'):
        return 'facebook'
    if host.endswith('.instagram.com') or host == 'instagram.com':
        return 'instagram'
    if host.endswith('.tiktok.com') or host == 'tiktok.com':
        return 'tiktok'
    return host


def _direct_media(url: str) -> bool:
    return urlparse(url).path.casefold().endswith(('.mp4', '.webm', '.mov', '.m4v', '.mkv', '.m3u8', '.mpd'))


def _usable_media(url: str) -> bool:
    path = urlparse(url).path.casefold()
    # A media playlist can also be an audio rendition. Never spend a slot on one.
    if any(text in path for text in ('/aud/', '/mp4a/', '/audio/')):
        return False
    if path.endswith(('.mp3', '.m4a', '.aac', '.vtt', '.srt', '.ts', '.m4s', '.pdf')):
        return False
    return _direct_media(url) or bool(video_likelihood(url))


def _attempt_key(hit):
    key=canonical(hit['url'])
    if _source_family(hit['url'])=='t.me' and hit.get('playlist_item',1)>1:
        return key+'#album-'+str(hit['playlist_item'])
    return key


def _media_identity(hit: dict) -> str:
    """Group renditions of *one media item*, never all videos in a post.

    X may serve several distinct ext_tw_video IDs from one publication.
    The origin article is provenance and must not become video identity.
    """
    url = hit.get('url') or ''
    parsed = urlparse(url)
    host = (parsed.hostname or '').lower()
    if host=='t.me':
        return _attempt_key(hit)
    if host == 'video.twimg.com':
        media = re.search(r'/(?:ext_tw_video|amplify_video)/(\d+)/', parsed.path)
        if media:
            return 'x-media:' + media.group(1)
    if _source_family(url) == 'x' and '/status/' in parsed.path:
        return 'x-post:' + canonical(url)
    return canonical(url)


def _rendition_priority(hit: dict) -> tuple:
    """Prefer master playlists to fixed low-resolution or audio renditions."""
    url = hit.get('url') or ''
    path = urlparse(url).path.casefold()
    video_variant = re.search(r'/avc1/(\d+)x(\d+)/', path)
    height = int(video_variant.group(2)) if video_variant else 0
    return (int(path.endswith('.m3u8') and not video_variant),
            int(path.endswith(('.mp4', '.m3u8', '.mpd'))), height)


def _merge_hits(all_hits: list[dict]) -> list[dict]:
    """Keep strongest evidence for a URL, including multiple Lens frames/modes."""
    collected: dict[str, dict] = {}
    for hit in all_hits:
        url = clean_url(hit.get('url') or '')
        if not url:
            continue
        key = canonical(url)
        if key not in collected:
            collected[key] = {**hit, 'url': url,
                              'lens_modes': [hit.get('mode') or 'unknown'],
                              'lens_frames': [hit.get('search_frame')] if hit.get('search_frame') else [],
                              'lens_sightings': 1}
            continue
        row = collected[key]
        row['lens_sightings'] += 1
        mode = hit.get('mode') or 'unknown'
        if mode not in row['lens_modes']:
            row['lens_modes'].append(mode)
        frame = hit.get('search_frame')
        if frame and frame not in row['lens_frames']:
            row['lens_frames'].append(frame)
        if float(hit.get('thumbnail_score') or 0) > float(row.get('thumbnail_score') or 0):
            row['thumbnail_score'] = hit.get('thumbnail_score')
        if _image_pixels(hit) > _image_pixels(row):
            row['image_resolution_hint'] = hit.get('image_resolution_hint')
            if hit.get('title'):
                row['title'] = hit['title']
        if not row.get('title') and hit.get('title'):
            row['title'] = hit['title']
    for row in collected.values():
        value = _lens_date(row)
        row['lens_publication_date'] = (str(value) if value else '')
    return list(collected.values())


_MONTHS = {'jan':1,'feb':2,'mar':3,'mrt':3,'apr':4,'may':5,'mei':5,'jun':6,
           'jul':7,'aug':8,'sep':9,'oct':10,'okt':10,'nov':11,'dec':12}


def _lens_date(hit: dict) -> int:
    """Only a printed card date. Earlier is a weak provenance tie-breaker."""
    label = hit.get('title') or ''
    found = re.search(r'(?<!\d)(\d{1,2})\s+([A-Za-z]{3,})\.?\s+(20\d{2})(?!\d)',
                      label, re.IGNORECASE)
    if not found:
        return 0
    day, month, year = found.groups()
    number = _MONTHS.get(month[:3].lower())
    if not number:
        return 0
    try:
        date(int(year), number, int(day))
    except ValueError:
        return 0
    return int(year) * 10000 + number * 100 + int(day)


def _card_priority(hit: dict, reference_name: str = '') -> tuple:
    """Identity evidence first; image resolution is only a *small* source hint."""
    score = float(hit.get('thumbnail_score') or 0)
    modes = hit.get('lens_modes') or [hit.get('mode')]
    exact = 'exact' in modes
    strong = score >= .38
    topic = topic_relevance(reference_name, hit.get('title') or '')
    return (int(strong), round(score, 3),
            int(exact and _image_pixels(hit) >= 1280 * 720),
            int(exact), topic, min(_image_pixels(hit), 1920 * 1080),
            -_lens_date(hit) if _lens_date(hit) else -99999999,
            video_likelihood(hit.get('url') or ''))


def _inspect_shortlist(hits: list[dict], reference_name: str) -> list[dict]:
    """Only a small number of promising pages, never every Lens article."""
    choices = []
    for hit in hits:
        url = hit['url']
        if (urlparse(url).hostname=='auth.mediahuis.com' or is_discovery_page(url) or _direct_media(url) or
                _source_family(url) in ('youtube', 'vimeo.com', 'streamable.com')):
            # Directly supported extractors do not need a slow browser preflight.
            continue
        score = float(hit.get('thumbnail_score') or 0)
        exact = 'exact' in (hit.get('lens_modes') or [hit.get('mode')])
        # An actual X/FB/Instagram/TikTok video post is worth a player check
        # even when Google Lens did not provide a usable thumbnail score.
        social = _source_family(url) in ('x', 'facebook', 'instagram', 'tiktok')
        relevant = (score >= .38 or
                    (exact and _image_pixels(hit) >= 1280 * 720) or
                    (social and exact) or
                    topic_relevance(reference_name, hit.get('title') or '') >= .5)
        if relevant or social or '/video/' in urlparse(url).path:
            choices.append(hit)
    def priority(hit):
        modes = hit.get('lens_modes') or [hit.get('mode')]
        exact = 'exact' in modes
        strong = float(hit.get('thumbnail_score') or 0) >= .38
        social = _source_family(hit['url']) in ('x', 'facebook', 'instagram', 'tiktok')
        needs_post=_source_family(hit['url'])=='x' and '/status/' not in urlparse(hit['url']).path
        return (int(needs_post or '/video/' in urlparse(hit['url']).path),int(social and exact and _image_pixels(hit) >= 1280 * 720),
                int(strong), int(social and exact),
                *_card_priority(hit, reference_name))
    return sorted(choices, key=priority, reverse=True)[:PLAYER_CHECKS]


def _candidate_priority(hit: dict, reference_name: str) -> tuple:
    """A discovered *video stream* is more actionable than an untested image card.

    Prefer the direct stream obtained from an exact Lens result with a sizeable
    preview. Never infer actual stream resolution or content identity from it.
    """
    modes = hit.get('lens_modes') or [hit.get('mode')]
    exact = 'exact' in modes
    score = float(hit.get('thumbnail_score') or 0)
    embedded = hit.get('evidence') in ('player_extracted', 'download_fallback_media')
    hint = _image_pixels(hit)
    if embedded and exact and hint >= 1280 * 720:
        tier = 7
    elif score >= .38:
        tier = 6
    elif embedded and exact:
        tier = 5
    elif embedded:
        tier = 4
    elif exact and hint >= 1920 * 1080 and video_likelihood(hit['url']):
        tier = 3
    elif hit.get('evidence')=='qwen_public_post':
        tier = 3
    elif score >= .2:
        tier = 2
    else:
        tier = 1
    return (tier, score, int(exact),
            topic_relevance(reference_name, hit.get('title') or ''),
            min(hint, 1920 * 1080),
            -_lens_date(hit) if _lens_date(hit) else -99999999,
            video_likelihood(hit['url']),
            _rendition_priority(hit))


def _downloadable_candidate(hit: dict) -> dict | None:
    url = clean_url(hit.get('url') or '')
    if not url:
        return None
    parsed = urlparse(url)
    if _source_family(url)=='x' and not _direct_media(url) and '/status/' not in parsed.path:
        return None  # Resolve aliases through the browser rather than a post extractor.
    if parsed.hostname=='auth.mediahuis.com':
        return None
    if is_byte_fragment(url):
        origin = clean_url(hit.get('origin_article') or '')
        if (not origin or _source_family(origin) not in ('facebook','instagram') or _direct_media(origin)
                or is_discovery_page(origin)):
            return None
        return {**hit, 'url': origin, 'resolved_from_byte_range': True}
    if (not _usable_media(url) and hit.get('evidence') != 'article_extractor') or is_discovery_page(url):
        return None
    return {**hit, 'url': url}


def _order_candidates(hits: list[dict], reference_name: str) -> list[dict]:
    """Rank by evidence, keeping the strongest record per downloadable URL."""
    normalized = [candidate for hit in hits if (candidate := _downloadable_candidate(hit)) is not None]
    normalized.sort(key=lambda hit: _candidate_priority(hit, reference_name), reverse=True)
    unique = {}
    for hit in normalized:
        unique.setdefault(canonical(hit['url']), hit)
    ordered=list(unique.values())
    # Give a promising X post an early slot without removing stronger sources.
    for i,hit in enumerate(ordered):
        if _source_family(hit['url'])=='x' and (_candidate_priority(hit,reference_name)[0]>=2 or 'exact' in hit.get('lens_modes',[])):
            ordered.insert(min(i,1),ordered.pop(i))
            break
    return ordered


def _discover_media(browser, url: str, timeout_ms: int):
    try:
        return browser.discover_embedded(url, timeout_ms=timeout_ms)
    except TypeError as exc:
        # Older Lens adapters accept only the URL. Real browser errors are not
        # retried because that would double page inspections.
        if 'unexpected keyword argument' not in str(exc):
            raise
        return browser.discover_embedded(url)


def _verify_download(reference, source: Path, movie: Path, row: dict) -> dict:
    original=probe(source)
    candidate=row.get('technical') or probe(movie)
    if abs(candidate['duration']-original['duration'])>10:
        row['status']='DURATION_OUTSIDE_LIMIT'
        return {'verified':False}
    sequence = sample(movie, reference=False)
    verdict = verify(reference, sequence)
    # The extra, bounded refinement runs only for plausible alignments or
    # lengthy recordings whose coarse sampling is insufficient.
    deep = (len(sequence) > 1 and hasattr(sequence[0], 't') and
            hasattr(sequence[-1], 't') and sequence[-1].t - sequence[0].t > 280)
    if not verdict.get('verified') and (verdict.get('pairs') or deep):
        verdict = refine_video(reference, sequence, movie, verdict)
    elif verdict.get('verified') and (verdict['coverage']<.9 or verdict['span']<.9):
        try:
            revised=refine_video(reference,sequence,movie,{**verdict,'verified':False})
            if revised.get('verified') and revised['coverage']>=verdict['coverage'] and revised['span']>=verdict['span']:
                verdict=revised
        except Exception:
            pass  # Keep the original geometric evidence.
    row['verification'] = verdict
    if not verdict.get('verified'):
        row['status'] = ('UNVERIFIED_SPARSE_LONG_VIDEO'
                         if verdict.get('incomplete_sampling') else 'REJECTED_DIFFERENT_VIDEO')
        print(f'[AFGEWEZEN] {verdict.get("matched", 0)} momenten; geen bevestigde overeenkomende videosequentie.', flush=True)
        return verdict
    row['status'] = 'VERIFIED_SAME_VIDEO'
    print(f'[MATCH] {verdict["matched"]}/{len(reference)} momenten; dekking {verdict["coverage"]:.0%}', flush=True)
    # Measure quality even when a missing scene needs manual review.
    preserved=verdict['coverage']>=.9 and verdict['span']>=.9
    if not preserved:
        preserved=check_missing_moments(reference,movie,verdict,candidate['duration'])
    verdict['content_preserved']=preserved
    if not preserved:
        row['status']='PARTIAL_MATCH'
    try:
        q=quality(source,movie,verdict)
    except Exception as exc:
        q={'status':'insufficient','improved':False,'measurement_error':type(exc).__name__}
    detail=q.get('detail_ratio')
    high=q.get('detail_ratio_1920') or detail
    pixels=candidate['width']*candidate['height']/(original['width']*original['height'])
    q['pixel_ratio']=round(pixels,3)
    if detail is not None:
        clean=q.get('overlay')=='less' and min(detail,high)>=.91
        gain=(detail+high)/2>1.055 and min(detail,high)>.97 and q['noise_ratio']<1.38
        q['improved']=bool(q['improved'] or clean or gain)
        q['reason']=('Fewer likely overlays' if clean else 'More detail' if q['improved'] else 'No clear improvement')
    else:
        # A failed high-resolution registration need not discard good matches.
        # Compare central gradients of the already verified sample pairs.
        def texture(frame):
            image=frame.image
            h,w=image.shape[:2]
            gray=cv2.cvtColor(image[h//5:-h//5,w//5:-w//5],cv2.COLOR_BGR2GRAY)
            smooth=cv2.GaussianBlur(gray,(5,5),1)
            return float(np.mean(np.abs(cv2.Laplacian(smooth,cv2.CV_32F))))
        ratios=[]
        for pair in verdict['pairs']:
            a=min(reference,key=lambda f:abs(f.t-pair['reference_sec']))
            b=min(sequence,key=lambda f:abs(f.t-pair['candidate_sec']))
            if abs(b.t-pair['candidate_sec'])<.1:
                ratios.append((texture(b)+1)/(texture(a)+1))
        if ratios:
            q['detail_ratio']=round(float(np.median(ratios)),3)
            q['improved']=len(ratios)>=2 and q['detail_ratio']>(1.02 if pixels>1 else 1.12)
        q['reason']='More sampled detail' if q['improved'] else 'Insufficient aligned detail'
    if q['improved']:
        q['status']='likely_better'
    row['quality']=q
    row['rank'] = _quality_rank(row['quality'], verdict)
    return verdict if preserved else {**verdict,'verified':False}


def search_frames(source, reference, temporary):
    frames=[]
    # Prefer textured and distinct moments, keeping the first frame available.
    choices=sorted(reference,key=lambda f:len(f.points),reverse=True)
    selected=[]
    for f in choices:
        if all(np.mean(np.abs(f.thumb-other.thumb))>.055 for other in selected):
            selected.append(f)
        if len(selected)==3:
            break
    for i,f in enumerate(selected):
        picture=temporary/f'search_{i}.jpg'
        try:
            image=unmatte(grab(source,f.t,width=1100))
        except Exception:
            image=f.image
        if i==0:
            primary=image
        cv2.imwrite(str(picture),image,[cv2.IMWRITE_JPEG_QUALITY,88])
        frames.append(picture)
    h,w=primary.shape[:2]
    crop=temporary/'center.jpg'
    cv2.imwrite(str(crop),primary[h//8:h-h//8,w//10:w-w//10])
    frames.append(crop)
    return frames


def run(source: Path, output: Path, *, show_browser: bool = False,
        search_budget: int = 300, telegram: bool = False, qwen: bool = False, candidate_files: list[Path] | None = None) -> dict:
    source, output = source.resolve(), output.resolve()
    if not source.is_file():
        raise RuntimeError(f'Videobestand bestaat niet: {source}')
    output.mkdir(parents=True, exist_ok=True)
    report = {'release': RELEASE, 'reference': probe(source), 'candidates': [],
              'downloads': 0, 'download_attempts': 0, 'search_seconds': 0,
              'search_status': 'NOT_STARTED', 'lens_frames_succeeded': 0,
              'lens_frames_failed': 0, 'lens_frames_skipped': 0,
              'lens_events': [],
              'publisher_events': [], 'selection_counts': {},
              'phases': {}, 'runtime': runtime_info(),
              'outcome': {'status': 'NO_VERIFIED_SOURCE', 'file': str(source),
                          'reason': 'Nog geen geverifieerde kandidaat'}, 'warnings': []}
    stale_best_files: list[Path] = []
    download_count = 0
    download_attempts = 0
    best = None
    ranked=[]
    attempted=set()
    budget_groups=set()
    refunded=0

    def budget_available():
        return (download_attempts < MAX_ATTEMPTS + MAX_EXTRA_ATTEMPTS
                and len(budget_groups) - refunded < MAX_ATTEMPTS)

    completed_groups=set()
    paused=set()
    pending={}
    identity_lock=threading.Lock()
    analyses={}
    extras=[]
    hits=[]
    discovery=None
    def receive_sources(late=False):
        if not discovery:
            return
        previous=(discovery.info.get('status'),discovery.info.get('rows'))
        try:
            urls=discovery.collect(redirect_pool)
        except Exception as exc:
            discovery.info['read_error']=type(exc).__name__
            return
        for url in urls:
            hit=dict(url=url,mode='qwen',evidence='qwen_public_post',title='',thumbnail_score=0)
            hits.append(hit)
            if late:
                extras.extend(_order_candidates([hit],source.stem))
        if urls or previous!=(discovery.info.get('status'),discovery.info.get('rows')):
            progress('Searching')

    def progress(stage):
        if telegram:
            print('VSF '+json.dumps(dict(stage=stage,qwen=report.get('qwen'),seconds=round(time.monotonic()-start),
                hits=len(hits),attempts=download_attempts,downloads=download_count,verified=sum(r.get('status') in ('VERIFIED_SAME_VIDEO','PARTIAL_MATCH') for r in report['candidates']),
                best=_source_family(best['source']) if best and best['quality']['improved'] else '')), flush=True)
    start = time.monotonic()
    phases = report['phases']
    search_elapsed = 0.0
    facebook_cookie_checked = False
    facebook_cookie_cache = None
    with tempfile.TemporaryDirectory(prefix='vsf-clean-',ignore_cleanup_errors=True) as tmp:
        temporary = Path(tmp)
        progress('Analyzing')
        print('[ANALYSE] Referentieframes extraheren...', flush=True)
        reference = sample(source, reference=True)
        phases['reference_s'] = round(time.monotonic() - start, 2)

        # Preserve a previously verified winner, but never trust a report alone.
        saved_json = output / 'results.json'
        if saved_json.is_file():
            try:
                old = json.loads(saved_json.read_text(encoding='utf-8'))
                old_ref, old_result = old.get('reference') or {}, old.get('outcome') or {}
                named = Path(old_result.get('file') or '').name
                saved_best = (output / 'best' / named if
                              named.startswith('beste-geverifieerde-versie.') and
                              Path(named).suffix.lower() in ('.mp4', '.mkv', '.webm', '.mov')
                              else None)
                if (saved_best is not None and saved_best.is_file() and
                        old_ref.get('path') == str(source) and
                        old_ref.get('size') == source.stat().st_size and
                        old_result.get('url') and
                        old_result.get('status') in ('LIKELY_BETTER', 'VERIFIED_BUT_NOT_PROVEN_BETTER')):
                    old_row = {}
                    if _verify_download(reference, source, saved_best, old_row).get('verified'):
                        best = {'rank': old_row['rank'], 'source': old_result['url'],
                                'path': saved_best, 'quality': old_row['quality'],
                                'technical': probe(saved_best),
                                'verification': old_row['verification']}
                        print('[BEHOUD] Eerdere winnaar opnieuw geverifieerd.', flush=True)
            except Exception as exc:
                report['warnings'].append('Bewaarde winnaar kon niet worden herbevestigd: ' + str(exc)[:150])

        def consider_movie(movie: Path, url: str, row: dict):
            nonlocal best, download_count
            row['technical'] = row.get('technical') or probe(movie)
            download_count += 1
            report['downloads'] = download_count
            print(f'[DOWNLOAD {download_count}] {movie.name}; videomatching...', flush=True)
            verdict = row.pop('_result',None) or _verify_download(reference, source, movie, row)
            if not verdict.get('verified'):
                return
            candidate = {'attempt':row.get('queue_position'),'rank': row['rank'], 'source': url, 'path': movie,
                         'published':row.get('metadata',{}).get('upload_date'),
                         'quality': row['quality'], 'technical': row['technical'],
                         'verification': row['verification']}
            if telegram and not candidate['quality']['improved']:
                return
            ranked.append(candidate)
            selected, reason = _prefer_candidate(candidate, best)
            row['quality_selection_reason'] = reason
            if selected:
                best = candidate

        def retrieve(row,number,kwargs):
            folder=temporary / f'download_attempt_{number}'
            logs=output / 'diagnostics' / 'downloads' / f'attempt_{number:02}'
            row['download_log_dir']=str(logs)
            phase='download'
            try:
                movie=download(row.get('playlist_post',row['url']),folder,log_dir=logs,
                               playlist_item=row.get('playlist_item',1),
                               reference_duration=report['reference']['duration'],**kwargs)
                phase='probe'
                route=folder/'route.txt'
                row['download_route']=route.read_text(encoding='ascii') if route.exists() else 'yt-dlp'
                # Compare exact bytes only within this run. Never persist the fingerprint.
                digest=hashlib.blake2b(digest_size=24)
                with movie.open('rb') as stream:
                    for part in iter(lambda:stream.read(1024*1024),b''):
                        digest.update(part)
                key=digest.digest()
                while True:
                    with identity_lock:
                        previous=analyses.get(key)
                        if previous is None:
                            ready=Future()
                            analyses[key]=ready
                            break
                    owner=previous.result()
                    if owner:
                        row.update(status='DUPLICATE_FILE',duplicate_of=owner['queue_position'],
                                   technical=owner['technical'])
                        movie.unlink(missing_ok=True)
                        return None
                try:
                    row['technical']=probe(movie)
                    phase='analysis'
                    row['_result']=_verify_download(reference,source,movie,row)
                except BaseException:
                    with identity_lock:
                        analyses.pop(key,None)
                    ready.set_result(None)
                    raise
                ready.set_result(row)
                return movie
            except DownloadFailure as exc:
                row.update(status=exc.code if exc.code in ('AUTH_REQUIRED','DURATION_METADATA','PHOTO_POST') else 'DOWNLOAD_FAILED',
                           error_category=exc.code,error=exc.reason,download_attempt_details=exc.attempts)
            except Exception as exc:
                _analysis_failure(row,exc,phase)
            finally:
                try:
                    if (logs/'attempts.json').exists():
                        row['download_attempt_details']=json.loads((logs/'attempts.json').read_text(encoding='utf-8'))
                    if (folder/'items.txt').exists():
                        counts=(folder/'items.txt').read_text(encoding='utf-8-sig').splitlines()
                        row['items']=max((int(n) for n in counts if n.isdecimal()),default=1)
                    stamp=(folder/'upload_date.txt').read_text(encoding='utf-8-sig').strip()
                    if re.fullmatch(r'\d{8}',stamp):
                        row['metadata']={'upload_date':stamp}
                except (ValueError,OSError,IndexError):
                    pass

        def submit(hit,kwargs,*,final_source=False):
            nonlocal download_attempts
            key=_attempt_key(hit)
            if key in attempted or (not final_source and not budget_available()):
                return
            group=_budget_key(hit)
            fresh=group not in budget_groups
            budget_groups.add(group)
            attempted.add(key)
            download_attempts+=1
            report['download_attempts']=download_attempts
            row={**hit,'status':'FOUND','queue_position':download_attempts,'new_budget_group':fresh}
            report['candidates'].append(row)
            pending[pool.submit(retrieve,row,download_attempts,kwargs)]=row
            progress('Downloading')

        def collect_ready(block=False):
            nonlocal refunded
            if pending and block:
                wait(pending,timeout=1.5,return_when=FIRST_COMPLETED)
            for future,row in list(pending.items()):
                if not future.done():
                    continue
                del pending[future]
                url=row['url']
                movie=future.result()
                if row['status']=='DUPLICATE_FILE' and row.get('new_budget_group'):
                    refunded+=1
                if movie:
                    consider_movie(movie,url,row)
                    if row['status']=='VERIFIED_SAME_VIDEO' and row['quality']['improved']:
                        completed_groups.add(_media_identity(row))
                    if row['status']!='VERIFIED_SAME_VIDEO' or (telegram and not row['quality']['improved']):
                        try:
                            movie.unlink(missing_ok=True)
                        except OSError:
                            pass  # TemporaryDirectory retries at run closure.
                if row.get('error_category')=='HTTP_429':
                    paused.add(_source_family(url))
                if _source_family(url)=='t.me' and not row.get('playlist_item') and row.get('items',0)>1:
                    extras.extend(dict(url=url,mode=row.get('mode'),evidence='telegram_album',playlist_item=n)
                                  for n in range(2,min(10,row['items'])+1))
                if _source_family(url)=='x' and row.get('items',0)>1 and not row.get('playlist_post'):
                    post=urlparse(url).path.rstrip('/')
                    if re.fullmatch(r'/[\w]+/status/\d+',post):
                        extras.extend(dict(url=f'https://x.com{post}/video/{i}',mode='exact',
                                           evidence='post_item',playlist_item=i,playlist_post=url,origin_article=url) for i in range(2,min(4,row['items'])+1))
                progress('Comparing')

        def excellent():
            if not best or not best['quality']['improved']:
                return False
            q=best['quality']
            return (best['verification']['coverage']>=.9 and
                    (q.get('detail_ratio',0)>1.2 or
                     (q.get('overlay')=='less' and q.get('detail_ratio',0)>=1)))

        if candidate_files is not None:
            report['search_status'] = 'OFFLINE'
            print('[OFFLINE] Geen browser of zoekmachine gebruikt.', flush=True)
            for local in candidate_files:
                local = local.resolve()
                row = {'url': local.as_uri(), 'mode': 'offline', 'status': 'LOCAL_CANDIDATE'}
                report['candidates'].append(row)
                try:
                    consider_movie(local, local.as_uri(), row)
                except Exception as exc:
                    _analysis_failure(row,exc,'analysis' if row.get('technical') else 'probe')
        else:
            search_budget = max(30, min(int(search_budget), 3600))
            prepare_started=time.monotonic()
            frames=search_frames(source, reference, temporary)
            lens_ok = 0
            lens_failed = 0
            browser = None
            if qwen:
                try:
                    from finder_search import ExtensionSearch
                    discovery=ExtensionSearch(report, output)
                    progress('Qwen')
                    discovery.start(None,source,temporary,report['reference'])
                except Exception as exc:
                    report['qwen']={'status':'Extension unavailable','error':type(exc).__name__}
                    discovery=None
            try:
                phases['frame_preparation_s']=round(time.monotonic()-prepare_started,2)
                opening=time.monotonic()
                progress('Opening browser')
                with ThreadPoolExecutor(max_workers=2) as pool, ThreadPoolExecutor(max_workers=2) as redirect_pool, Lens(show_browser=show_browser) as browser:
                    report['lens_session']=browser.session_mode
                    phases['browser_start_s']=round(time.monotonic()-opening,2)
                    finish=time.monotonic()+search_budget
                    def live_sources():
                        if not discovery:
                            return
                        receive_sources()
                        collect_ready()
                        for hit in hits:
                            if len(pending)>=2 or not budget_available() or time.monotonic()>=finish:
                                break
                            if hit.get('mode')!='qwen' or canonical(hit['url']) in attempted:
                                continue
                            if _source_family(hit['url']) in {'x','youtube','instagram','tiktok','t.me'}-paused:
                                submit(hit,{})
                    if discovery:
                        browser.on_discovery=live_sources
                    for index, frame in enumerate(frames):
                        for mode in ('exact', 'visual'):
                            collect_ready()
                            if (index and excellent()) or time.monotonic()>=finish-min(65,search_budget*.38):
                                report['stop_reason']='Strong match' if excellent() else 'Time budget'
                                break
                            progress('Searching')
                            if search_elapsed >= search_budget:
                                report['warnings'].append('Lens-zoekbudget bereikt; niet alle frames onderzocht.')
                                break
                            print(f'[LENS] {mode}, frame {index + 1}/{len(frames)}', flush=True)
                            begin = time.monotonic()
                            event = {'mode': mode, 'frame': index + 1, 'status': 'PENDING'}
                            remaining=max(0,finish-begin)
                            allowance=(min(42,remaining*.28) if mode=='visual' else 17)
                            deadline=min(finish-8,begin+allowance)
                            try:
                                try:
                                    rows = browser.collect(frame, mode,
                                        output / 'diagnostics' / f'{mode}_{index + 1}', deadline)
                                except Exception as exc:
                                    lower = str(exc).casefold()
                                    if any(s in lower for s in ('browser has been closed', 'target page',
                                                                  'context or browser', 'connection closed')):
                                        if time.monotonic() >= deadline:
                                            raise
                                        browser.restart()
                                        rows = browser.collect(frame, mode,
                                            output / 'diagnostics' / f'{mode}_{index + 1}',
                                            deadline)
                                    else:
                                        raise
                                lens_ok += 1
                                event.update(status='COMPLETED', urls=len(rows),**getattr(browser,'card_counts',{}))
                                for row in rows:
                                    hits.append({**row, 'mode': mode,'search_frame':index+1})
                                receive_sources()
                                collect_ready()
                                for hit in _order_candidates(_merge_hits(hits),source.stem):
                                    if len(pending)>=2 or not budget_available() or time.monotonic()>=finish:
                                        break
                                    url=hit['url']
                                    if (canonical(url) not in attempted and _source_family(url) in ('x','youtube','vimeo.com','tiktok','instagram')
                                            and _source_family(url) not in paused and video_likelihood(url)
                                            and not _direct_media(url) and not is_discovery_page(url)):
                                        submit(hit,{})
                                print(f'[LENS] {len(rows)} correct gekoppelde URL(s)', flush=True)
                            except Exception as exc:
                                lens_failed += 1
                                event.update(status='FAILED', error=str(exc)[:250])
                                report['warnings'].append(f'{mode} frame {index + 1}: {str(exc)[:200]}')
                                print('[LENS] Zoekframe niet voltooid; volgende frame.', flush=True)
                            finally:
                                elapsed = time.monotonic() - begin
                                event['seconds'] = round(elapsed, 2)
                                event['deadline_reached'] = time.monotonic() >= deadline
                                report['lens_events'].append(event)
                                search_elapsed += elapsed
                    report['lens_frames_succeeded'] = lens_ok
                    report['lens_frames_failed'] = lens_failed
                    report['lens_frames_skipped'] = max(0, len(frames) * 2 - lens_ok - lens_failed)
                    report['search_status'] = ('COMPLETE' if not lens_failed and
                                               not report['lens_frames_skipped'] else
                                               'PARTIAL' if lens_ok else 'FAILED')
                    limited = sum(bool(event.get('deadline_reached')) for event in report['lens_events'])
                    if limited:
                        report['warnings'].append(f'{limited} Lens-ronde(s) begrensd door de zoektijd.')
                    collect_ready()
                    browser.on_discovery=None
                    progress('Inspecting')
                    phases['lens_s'] = round(search_elapsed, 2)
                    receive_sources()
                    unique = _merge_hits(hits)
                    print(f'[SELECTIE] {len(hits)} Lens-vondsten, {len(unique)} unieke URL(s).', flush=True)
                    report['selection_counts'].update(lens_hits=len(hits), unique_urls=len(unique))

                    # Inspect a small shortlist of actual publisher/video posts.
                    # A successful extracted URL becomes a FIRST-CLASS candidate;
                    # it is not a forgotten attribute of the parent page.
                    media_hits = []
                    inspected = {}
                    page_started = time.monotonic()
                    shortlist = _inspect_shortlist(unique, source.stem)
                    shortlist.sort(key=lambda hit:(
                        not (_source_family(hit['url'])=='x' and '/status/' not in urlparse(hit['url']).path),
                        canonical(hit['url']) in completed_groups))
                    for number, hit in enumerate(shortlist, 1):
                        receive_sources(late=True)
                        collect_ready()
                        if excellent() or time.monotonic()>=finish-min(35,search_budget*.35):
                            break
                        if number>4 and (len({_media_identity(media) for media in media_hits})>=3 or
                                         time.monotonic()-page_started>45):
                            break
                        if _source_family(hit['url']) in paused:
                            continue
                        url = hit['url']
                        row = {**hit, 'status': 'ARTICLE_FOUND'}
                        report['candidates'].append(row)
                        inspection_started = time.monotonic()
                        try:
                            media, state = _discover_media(browser, url, 14500)
                        except Exception as exc:
                            media, state = [], 'page_inspection_error: ' + str(exc)[:150]
                        inspection_seconds = round(time.monotonic() - inspection_started, 2)
                        row['page_inspection'] = state
                        row['page_inspection_seconds'] = inspection_seconds
                        report['publisher_events'].append(
                            {'url': url, 'status': state, 'media_urls': len(media),
                             'seconds': inspection_seconds})
                        row['embedded_video_urls'] = media
                        inspected[canonical(url)] = (media, state)
                        row['status'] = 'ARTICLE_EMBED_FOUND' if media else 'ARTICLE_NO_VIDEO_EXTRACTED'
                        for direct in media:
                            if not clean_url(direct) or not _usable_media(direct):
                                continue
                            media_hits.append({**hit, 'url': direct, 'origin_article': url,
                                               'evidence': 'player_extracted'})
                    phases['publisher_s'] = round(time.monotonic() - page_started, 2)
                    represented_articles = {canonical(hit['origin_article']) for hit in media_hits}
                    candidate_pool = []
                    article_extractor_candidates = []
                    for hit in unique:
                        key = canonical(hit['url'])
                        if urlparse(hit['url']).hostname=='auth.mediahuis.com':
                            report['candidates'].append({**hit,'status':'LOGIN_PAGE_SKIPPED'})
                        elif is_discovery_page(hit['url']):
                            report['candidates'].append({**hit, 'status': 'NON_VIDEO_DISCOVERY_PAGE'})
                        elif key in represented_articles and _source_family(hit['url']) not in ('x','instagram','facebook'):
                            # An already extracted stream replaces its parent post;
                            # never burn a second slot downloading the same post.
                            continue
                        elif video_likelihood(hit['url']):
                            candidate_pool.append(hit)
                        elif key not in inspected:
                            # Some article URLs are supported directly by yt-dlp;
                            # preserve up to three high-evidence articles as late
                            # fallback candidates rather than silently discarding.
                            if (float(hit.get('thumbnail_score') or 0) >= .38 or
                                    ('exact' in (hit.get('lens_modes') or []) and
                                     _image_pixels(hit) >= 1280 * 720)):
                                article_extractor_candidates.append({**hit, 'evidence': 'article_extractor'})
                            else:
                                report['candidates'].append({**hit, 'status': 'ARTICLE_NOT_INSPECTED'})
                    article_extractor_candidates.sort(
                        key=lambda h: _card_priority(h, source.stem), reverse=True)
                    candidate_pool.extend(article_extractor_candidates[:3])
                    for hit in article_extractor_candidates[3:]:
                        report['candidates'].append({**hit, 'status': 'ARTICLE_NOT_INSPECTED'})
                    candidate_pool.extend(media_hits)
                    queue = _order_candidates(candidate_pool, source.stem)
                    report['selection_counts'].update(
                        player_checks=len(inspected), media_stream_hits=len(media_hits),
                        queued_candidates=len(queue),
                        articles_not_inspected=sum(1 for row in report['candidates']
                                                   if row.get('status') == 'ARTICLE_NOT_INSPECTED'))
                    print(f'[SELECTIE] {len(queue)} downloadbare kandidaten; {len(inspected)} pagina-inspecties; geen videovoorbeelden.', flush=True)
                    download_started = time.monotonic()
                    # Recover embedded sources after a post extractor failed.
                    def recover():
                        for row in list(report['candidates']):
                            if row['status'] not in RETRYABLE_FAILURES or row.get('error_category') in ('DRM','MEMBERS_ONLY'):
                                continue
                            url=row['url']
                            key=canonical(url)
                            if (_direct_media(url) or key in inspected or _source_family(url) in paused
                                    or time.monotonic()>=finish-12 or excellent()):
                                continue
                            try:
                                alternatives,state=_discover_media(browser,url,11000)
                                row['fallback_page_inspection']=state
                                extras.extend(_order_candidates([{'mode':row.get('mode'),'url':direct,'origin_article':url,
                                    'evidence':'download_fallback_media'} for direct in alternatives
                                    if clean_url(direct) and _usable_media(direct)],source.stem))
                            except Exception:
                                row['fallback_page_inspection']='error'
                            inspected[key]=True
                            break

                    i=0
                    strong_until=None
                    while True:
                        collect_ready()
                        receive_sources(late=True)
                        now=time.monotonic()
                        if excellent() and strong_until is None:
                            strong_until=now+12
                        if len(pending)>=2:
                            collect_ready(True)
                            continue
                        if extras:
                            queue[i:i]=extras
                            extras.clear()
                        # The last in-flight file can still refund its slot.
                        if (not budget_available() and pending
                                and download_attempts < MAX_ATTEMPTS + MAX_EXTRA_ATTEMPTS):
                            collect_ready(True)
                            continue
                        if not budget_available() or (strong_until and now>=strong_until):
                            report['stop_reason']='Strong match' if excellent() else 'Attempt limit'
                            break
                        if now>=finish:
                            report['stop_reason']='Lens search budget'
                            break
                        elif not pending and (i>=len(queue) or (i%4==0 and not queue[i].get('origin_article'))):
                            recover()
                            if extras:
                                continue
                        if i>=len(queue):
                            if not pending:
                                if not excellent() and time.monotonic()<finish-12 and any(
                                    r['status'] in RETRYABLE_FAILURES
                                    and r.get('error_category') not in ('DRM','MEMBERS_ONLY')
                                    and not _direct_media(r['url']) and canonical(r['url']) not in inspected
                                    and _source_family(r['url']) not in paused for r in report['candidates']):
                                    continue
                                break
                            collect_ready(True)
                            continue
                        # Defer another rendition while an unseen publication is ready.
                        if now < finish and _budget_key(queue[i]) in budget_groups:
                            fresh=next((j for j in range(i+1,len(queue))
                                        if _budget_key(queue[j]) not in budget_groups
                                        and _attempt_key(queue[j]) not in attempted
                                        and _source_family(queue[j]['url']) not in paused
                                        and _media_identity(queue[j]) not in completed_groups),None)
                            if fresh is not None:
                                queue.insert(i,queue.pop(fresh))
                        hit=queue[i]
                        i+=1
                        url=hit['url']
                        key=_attempt_key(hit)
                        group=_media_identity(hit)
                        if key in attempted:
                            continue
                        if any(_media_identity(active)==group for active in pending.values()):
                            i-=1
                            collect_ready(True)
                            continue
                        if group in completed_groups or _source_family(url) in paused:
                            status='PLATFORM_PAUSED' if _source_family(url) in paused else 'DUPLICATE_RENDITION_SKIPPED'
                            report['candidates'].append({**hit,'status':status})
                            continue
                        fb_options = {}
                        if (_source_family(url) == 'facebook' and
                                not (os.getenv('VSF_COOKIE_FILE') and Path(os.environ['VSF_COOKIE_FILE']).is_file()) and
                                hasattr(browser, 'facebook_auth_cookies')):
                            if not facebook_cookie_checked:
                                facebook_cookie_cache = browser.facebook_auth_cookies(temporary)
                                facebook_cookie_checked = True
                            if facebook_cookie_cache:
                                fb_options['facebook_cookie_file'] = facebook_cookie_cache
                        referer = hit.get('origin_article') if _direct_media(url) else None
                        kwargs = {**fb_options, **({'referer': referer} if referer else {})}
                        submit(hit,kwargs)
                    while pending:
                        collect_ready(True)
                    phases['download_and_match_s'] = round(time.monotonic() - download_started, 2)
                    for hit in queue[i:]:
                        url = hit.get('url') or ''
                        if _attempt_key(hit) in attempted or _media_identity(hit) in completed_groups:
                            continue
                        report['candidates'].append({**hit, 'status': 'WAITING_DOWNLOAD_BUDGET'})
            except Exception as exc:
                report['search_status'] = 'FAILED'
                report['browser_error'] = str(exc)[:600]
                report['warnings'].append('Brave/Google Lens niet beschikbaar: ' + str(exc)[:200])
                print(f'[BROWSER] {str(exc)[:170]}', flush=True)

        while pending:
            collect_ready(True)
        # Discovery budgets limit browser work, not the review of posts already found.
        waiting=[r for r in report['candidates'] if r['status']=='WAITING_DOWNLOAD_BUDGET'
                 and (_direct_media(r['url']) or video_likelihood(r['url']))]
        if (discovery and discovery.started) or (telegram and (waiting or extras)):
            # Join the independent search even if Lens stopped early or failed.
            # Do not let the Lens attempt budget discard a late Qwen post.
            with ThreadPoolExecutor(max_workers=2) as pool, ThreadPoolExecutor(max_workers=2) as redirect_pool:
                cursor=0
                next_progress=0
                while True:
                    collect_ready()
                    receive_sources()
                    while len(pending)<2 and (cursor<len(hits) or extras or waiting):
                        if cursor<len(hits):
                            item=hits[cursor]
                            cursor+=1
                            if item.get('mode')!='qwen':
                                continue
                        elif extras:
                            item=extras.pop(0)
                            if item.get('evidence') not in ('telegram_album','post_item'):
                                continue
                        else:
                            item=waiting.pop(0)
                        if _attempt_key(item) in attempted:
                            continue
                        identity=_media_identity(item)
                        if identity in completed_groups:
                            item['status']='DUPLICATE_RENDITION_SKIPPED'
                            continue
                        if any(_media_identity(active)==identity for active in pending.values()):
                            waiting.insert(0,item)
                            break
                        if _source_family(item['url']) in paused:
                            if item.get('status')=='WAITING_DOWNLOAD_BUDGET':
                                item['status']='PLATFORM_PAUSED'
                            else:
                                report['candidates'].append({**item,'status':'PLATFORM_PAUSED'})
                            continue
                        referer=item.get('origin_article') if _direct_media(item['url']) else None
                        submit(item,{'referer':referer} if referer else {},final_source=True)
                    if pending:
                        collect_ready(True)
                    elif discovery and discovery.pending():
                        if time.monotonic()>=next_progress:
                            progress('Qwen')
                            next_progress=time.monotonic()+10
                        time.sleep(.5)
                    else:
                        break
                report['candidates'][:]=[r for r in report['candidates']
                    if r['status']!='WAITING_DOWNLOAD_BUDGET' or _attempt_key(r) not in attempted]
                if discovery:
                    report['lens_stop_reason']=report.get('stop_reason')
                    report['stop_reason']='Qwen: '+discovery.info['status']
        progress('Selecting')
        if candidate_files is None and report['search_status'] == 'NOT_STARTED':
            report['search_status'] = 'FAILED'
        report['search_seconds'] = round(search_elapsed, 1)
        report['run_seconds'] = round(time.monotonic() - start, 1)
        if best:
            # Compare to the visual winner once, so successive ties cannot erode quality.
            if best.get('published'):
                peers=[c for c in ranked if c.get('published') and c['rank'][0]==best['rank'][0]
                       and c['rank'][1]>=best['rank'][1]-.03 and c['published']<best['published']]
                if peers:
                    best=min(peers,key=lambda c:(c['published'],-c['rank'][1]))
                    report['selection_reason']='Earlier publication at comparable visual quality'
            target = output / 'best' / ('beste-geverifieerde-versie' + best['path'].suffix.lower())
            target.parent.mkdir(parents=True, exist_ok=True)
            if best['path'].resolve() != target.resolve():
                shutil.copy2(best['path'], target)
            stale_best_files = [p for p in target.parent.glob('beste-geverifieerde-versie.*')
                                if p.is_file() and p.resolve() != target.resolve()
                                and p.suffix.lower() in ('.mp4', '.mkv', '.webm', '.mov')]
            q = best['quality']
            report['outcome'] = {'status': 'LIKELY_BETTER' if q['improved'] else 'VERIFIED_BUT_NOT_PROVEN_BETTER',
                                 'file': str(target), 'url': best['source'],
                                 'technical': best['technical'],
                                 'reason': q.get('reason') or q['status']}
            if telegram and q['improved']:
                report['choices']=[{'file':str(target),'url':best['source'],'attempt':best.get('attempt')}]
                for alt in sorted(ranked,key=lambda c:c['rank'],reverse=True):
                    if alt is best or not alt['quality']['improved']:
                        continue
                    dest=target.parent/('alternative-'+str(len(report['choices']))+alt['path'].suffix.lower())
                    try:
                        shutil.copy2(alt['path'],dest)
                        report['choices'].append({'file':str(dest),'url':alt['source'],'attempt':alt['attempt']})
                    except OSError:
                        report['warnings'].append('Alternatieve versie kon niet worden bewaard.')
        else:
            status = ('VERIFIED_BUT_NOT_PROVEN_BETTER' if any(r['status']=='VERIFIED_SAME_VIDEO' for r in report['candidates']) else
                      'SEARCH_FAILED' if report['search_status'] == 'FAILED' else
                      'SEARCH_INCOMPLETE' if report['search_status'] == 'PARTIAL' else
                      'NO_SEARCH_RESULTS' if candidate_files is None and not hits else
                      'NO_VERIFIED_SOURCE')
            if any(r['status']=='PARTIAL_MATCH' for r in report['candidates']):
                status='PARTIAL_MATCH'
            report['outcome'] = {
                'status': status, 'file': None,
                'reason': ('Overeenkomst gevonden, beeldbehoud onzeker. Zie analyse per kandidaat.' if status=='PARTIAL_MATCH'
                           else 'Zelfde opname gevonden zonder bewezen kwaliteitswinst.' if status=='VERIFIED_BUT_NOT_PROVEN_BETTER'
                           else f'{download_count} succesvol gedownloade kandidaten, '
                           f'{download_attempts} downloadpogingen, geen nieuwe geverifieerde overeenkomst. '
                           'Nog niet onderzochte bronnen kunnen overeenkomen.'),
            }
            if (output / 'best').exists():
                report['warnings'].append(
                    'Een ouder bestand in best/ is niet de actieve winnaar van deze run.')
    if discovery:
        report['selection_counts']['unique_urls']=len(_merge_hits(hits))
    report['selection_counts'].update(budget_groups=len(budget_groups),duplicate_refunds=refunded)
    report['selection_counts'].update(cards=sum(e.get('cards',0) for e in report['lens_events']),
                                      resolved=sum(e.get('resolved',0) for e in report['lens_events']))
    report['platforms']={}
    for row in report['candidates']:
        family=_source_family(row.get('url') or '')
        counts=report['platforms'].setdefault(family,dict(attempts=0,verified=0,failed=0,waiting=0))
        counts['attempts']+=int('queue_position' in row)
        counts['verified']+=int(row['status'] in ('VERIFIED_SAME_VIDEO','PARTIAL_MATCH'))
        counts['failed']+=int(row['status'] in FAILED_STATES)
        counts['waiting']+=int(row['status']=='WAITING_DOWNLOAD_BUDGET')
    phases['total_s'] = round(time.monotonic() - start, 2)
    report['run_seconds']=phases['total_s']
    write(output, report)
    for stale in stale_best_files:
        try:
            stale.unlink()
        except OSError:
            # A locked Windows file cannot block a successful report/winner.
            print(f'[WAARSCHUWING] Oude winnaar niet verwijderbaar: {stale.name}', flush=True)
    print(f'[GEREED] {report["outcome"]["status"]}: {output / "quality_report.html"}', flush=True)
    return report


def diagnose_url(url: str, output: Path, *, referer: str | None = None) -> dict:
    """Optional same-URL download probe, bypassing Lens and the video matcher.

    Use the same URL/cookies as Youwee to isolate extractor/download issues.
    This is a diagnostic, not a new video search algorithm.
    """
    output.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    result = {'release': RELEASE, 'mode': 'DOWNLOAD_ONLY', 'url': redact(url),
              'runtime': runtime_info(), 'status': 'PENDING'}
    log_dir = output / 'diagnostics' / 'downloads'
    try:
        movie = download(url, output / 'download',
                         referer=referer, log_dir=log_dir)
        result['status'] = 'DOWNLOADED'
        result['file'] = str(movie)
        result['technical'] = probe(movie)
        print(f'[DOWNLOAD] Voltooid: {movie}', flush=True)
    except DownloadFailure as exc:
        result['status'] = 'DOWNLOAD_FAILED'
        result['category'] = exc.code
        result['error'] = exc.reason
        result['attempts'] = exc.attempts
        print(f'[DOWNLOAD] {exc.code}: {exc.reason}', flush=True)
    except Exception as exc:
        result['status'] = 'DIAGNOSTIC_FAILED'
        result['error'] = str(exc)[:450]
        print(f'[DOWNLOAD] {result["error"]}', flush=True)
    result['duration_s'] = round(time.monotonic() - started, 2)
    (output / 'download_diagnostic.json').write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    print(f'[DIAGNOSE] {output / "download_diagnostic.json"}', flush=True)
    return result


def main():
    parser = argparse.ArgumentParser(description='Zoek dezelfde video in hogere aantoonbare beeldkwaliteit.')
    parser.add_argument('video', type=Path, nargs='?')
    parser.add_argument('--download-url', help='Alleen downloaderdiagnose voor een concrete video-URL')
    parser.add_argument('--referer', help='Optionele Referer voor de downloaderdiagnose')
    parser.add_argument('--show-browser', action='store_true')
    parser.add_argument('--out', type=Path)
    parser.add_argument('--telegram',action='store_true')
    parser.add_argument('--qwen',action='store_true',help='Send the Reverse reference to Qwen in the Finder profile')
    parser.add_argument('--search-seconds', type=int, default=300)
    parser.add_argument('--candidate-file', action='append', type=Path,
                        help='Offline verificatie, herhaal per kandidaat')
    args = parser.parse_args()
    tool_dir = Path(__file__).resolve().parent / 'bin'
    if all((tool_dir / f'{tool}.exe').is_file() for tool in ('ffmpeg', 'ffprobe')):
        os.environ['PATH'] = str(tool_dir) + os.pathsep + os.environ.get('PATH', '')
    for tool in ('ffmpeg', 'ffprobe'):
        if not shutil.which(tool):
            parser.error(f'{tool} niet gevonden in PATH')
    if args.download_url:
        if not urlparse(args.download_url).scheme in ('http', 'https'):
            parser.error('Download-URL moet HTTP(S) zijn')
        token = hashlib.sha256(args.download_url.encode('utf-8')).hexdigest()[:10]
        output = args.out or Path(__file__).parent / 'resultaten' / ('download_diagnostic_' + token)
        result = diagnose_url(args.download_url, output, referer=args.referer)
        if result['status'] != 'DOWNLOADED':
            raise SystemExit(2)
        return
    if args.video is None:
        parser.error('Geef een referentievideo op, of gebruik --download-url')
    if args.out:
        output = args.out
    else:
        token = hashlib.sha256(str(args.video.resolve()).encode()).hexdigest()[:8]
        label = ''.join(c if c.isalnum() or c in '_-' else '_' for c in args.video.stem)[:44]
        output = Path(__file__).parent / 'resultaten' / f'{label}_{token}'
    run(args.video, output, show_browser=args.show_browser,
        search_budget=args.search_seconds, telegram=args.telegram, qwen=args.qwen and args.telegram and not args.candidate_file, candidate_files=args.candidate_file)


if __name__ == '__main__':
    import sys
    sys.stdout.reconfigure(encoding='utf-8', errors='backslashreplace')
    sys.stderr.reconfigure(encoding='utf-8', errors='backslashreplace')
    try:
        main()
    except KeyboardInterrupt:
        raise SystemExit('Onderbroken door gebruiker')
    except Exception as exc:
        raise SystemExit('FOUT: ' + str(exc))
