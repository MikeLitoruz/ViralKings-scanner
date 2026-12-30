"""Geometric and temporal identity matching. No title/resolution based acceptance."""
from __future__ import annotations
import json
import subprocess
from dataclasses import dataclass
from pathlib import Path
import cv2
import numpy as np


def probe(path: Path) -> dict:
    """Read real container and video-stream properties; never infer video bitrate from size.

    Container bitrate includes audio and overhead. Missing stream bitrate stays None.
    This is metadata evidence, not proof of perceptual picture quality.
    """
    p = subprocess.run(
        ['ffprobe', '-v', 'error', '-show_streams', '-show_format', '-of', 'json', str(path)],
        capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=35,
    )
    if p.returncode:
        raise RuntimeError('ffprobe: ' + p.stderr[-250:])
    result = json.loads(p.stdout)
    streams = result.get('streams', [])
    video = next((stream for stream in streams if stream.get('codec_type') == 'video'), None)
    if video is None:
        raise RuntimeError('Geen videostream')
    audio = next((stream for stream in streams if stream.get('codec_type') == 'audio'), None)
    container = result.get('format', {})
    duration = float(container.get('duration') or video.get('duration') or 0)
    if duration <= 0:
        raise RuntimeError('Onbruikbare videoduur')

    def positive_bitrate(value):
        try:
            rate = int(value)
            return rate if rate > 0 else None
        except (ValueError, TypeError):
            return None

    fps = None
    for rate in (video.get('avg_frame_rate'), video.get('r_frame_rate')):
        try:
            numerator, denominator = str(rate).split('/')
            value = float(numerator) / float(denominator)
            if 0 < value < 1000:
                fps = round(value, 3)
                break
        except (ValueError, ZeroDivisionError, AttributeError):
            continue

    size = path.stat().st_size
    stream_bitrate = positive_bitrate(video.get('bit_rate'))
    return {
        'duration': duration,
        'width': int(video['width']),
        'height': int(video['height']),
        'bitrate': positive_bitrate(container.get('bit_rate')) or 0,
        'size': size,
        'path': str(path),
        'video_codec': video.get('codec_name') or None,
        'video_bitrate': stream_bitrate,
        'audio_codec': audio.get('codec_name') if audio else None,
        'audio_bitrate': positive_bitrate(audio.get('bit_rate')) if audio else None,
        'frame_rate': fps,
        'average_total_bitrate': round(size * 8 / duration),
    }


class FrameReadError(RuntimeError):
    pass


def _read_frame(path, t, width):
    """Seek accurately, decoding one frame at a time to bound memory."""
    cmd=['ffmpeg','-hide_banner','-loglevel','error','-ss',f'{max(0,t):.3f}', '-i',str(path),'-frames:v','1',
         '-vf',f'scale={width}:-2:flags=fast_bilinear','-f','image2pipe','-vcodec','mjpeg','-q:v','4','pipe:1']
    p=subprocess.run(cmd,capture_output=True,timeout=75)
    if p.returncode or not p.stdout: raise FrameReadError(f'Frame op {t:.2f}s niet leesbaar: {p.stderr[-180:].decode(errors="replace")}')
    arr=cv2.imdecode(np.frombuffer(p.stdout,dtype=np.uint8),cv2.IMREAD_COLOR)
    if arr is None: raise FrameReadError('Frame kan niet worden gedecodeerd')
    return arr


def _frame_near(path, t, width):
    # Keep the actual seek time for temporal matching. Never count retries as extra evidence.
    for position in dict.fromkeys(max(0., t-d) for d in (0., .10, .25)):
        try:
            return _read_frame(path, position, width), position
        except FrameReadError as exc:
            last = exc
    raise last


def grab(path:Path,t:float,width:int=720)->np.ndarray:
    return _frame_near(path, t, width)[0]


def unmatte(im:np.ndarray)->np.ndarray:
    """Crop uniform letterboxing/pillarboxing, but not arbitrary dark content."""
    h,w=im.shape[:2]
    small=cv2.resize(im,(min(320,w),min(180,h)))
    h2,w2=small.shape[:2]
    bright=np.max(small,axis=2)>20
    goodx=np.flatnonzero(np.mean(bright,axis=0)>.09)
    goody=np.flatnonzero(np.mean(bright,axis=1)>.09)
    if goodx.size==0 or goody.size==0:return im
    l,r=int(goodx[0]),int(goodx[-1]+1)
    t,b=int(goody[0]),int(goody[-1]+1)
    if l < w2*.035:l=0
    if r > w2*.965:r=w2
    if t < h2*.035:t=0
    if b > h2*.965:b=h2
    if r-l < w2*.5 or b-t < h2*.5:return im
    return im[round(t*h/h2):round(b*h/h2),round(l*w/w2):round(r*w/w2)].copy()


def normalize(im:np.ndarray, width:int=480)->np.ndarray:
    im=unmatte(im)
    h,w=im.shape[:2]
    return cv2.resize(im,(width,max(2,round(h*width/w))),interpolation=cv2.INTER_AREA if w>=width else cv2.INTER_LINEAR)

@dataclass
class FrameFeatures:
    t:float
    image:np.ndarray
    desc:np.ndarray|None
    points:list
    thumb:np.ndarray
    hash:np.ndarray


def feature(im:np.ndarray,t:float)->FrameFeatures:
    n=normalize(im)
    gray=cv2.cvtColor(n,cv2.COLOR_BGR2GRAY)
    # CLAHE improves contrast matching between differently encoded videos.
    enhanced=cv2.createCLAHE(clipLimit=1.6,tileGridSize=(8,8)).apply(gray)
    orb=cv2.ORB_create(nfeatures=1250,scaleFactor=1.2,edgeThreshold=19,fastThreshold=12)
    kps,desc=orb.detectAndCompute(enhanced,None)
    thumb=cv2.resize(gray,(64,48),interpolation=cv2.INTER_AREA).astype(np.float32)/255
    g=cv2.resize(gray,(9,8),interpolation=cv2.INTER_AREA).astype(np.int16)
    return FrameFeatures(t,n,desc,kps,thumb,(g[:,1:]>g[:,:-1]).flatten())


def similarity(a:FrameFeatures,b:FrameFeatures)->tuple[float,int]:
    """Score 0..1 with verified homography. No acceptance from thumbnail alone."""
    # Cheap prefilter to avoid quadratic ORB+RANSAC work on unrelated frames.
    # A crop may alter the hash, so reject only when BOTH signals disagree.
    hash_dist=float(np.mean(a.hash != b.hash))
    rough=float(np.mean(np.abs(a.thumb-b.thumb)))
    if hash_dist>.46 and rough>.24:return 0.,0
    if a.desc is None or b.desc is None or len(a.desc)<12 or len(b.desc)<12:
        return 0.,0
    # Geometric verification on image features; robust to resolution/cropping.
    matcher=cv2.BFMatcher(cv2.NORM_HAMMING)
    matches=matcher.knnMatch(a.desc,b.desc,k=2)
    good=[m for pair in matches if len(pair)==2 for m,n in [pair] if m.distance < .76*n.distance]
    if len(good)<10:return 0.,0
    src=np.float32([a.points[m.queryIdx].pt for m in good]).reshape(-1,1,2)
    dst=np.float32([b.points[m.trainIdx].pt for m in good]).reshape(-1,1,2)
    h,mask=cv2.findHomography(src,dst,cv2.RANSAC,4.0)
    if h is None or mask is None:return 0.,0
    inliers=int(mask.sum());ratio=inliers/max(1,len(good))
    # Check matches span a meaningful area: text/logos should not suffice.
    kept=src[np.asarray(mask).reshape(-1).astype(bool),0,:]
    span_x=float(np.ptp(kept[:,0]))/a.image.shape[1] if len(kept) else 0
    span_y=float(np.ptp(kept[:,1]))/a.image.shape[0] if len(kept) else 0
    if inliers < 11 or ratio < .31 or span_x < .12 or span_y < .10:return 0.,inliers
    score=min(1.,(.6*ratio+.4*min(1.,inliers/65)))
    return score,inliers


def sample(path: Path, *, reference: bool = False,
           max_seconds: float | None = None) -> list[FrameFeatures]:
    """Sample across the video instead of silently truncating after 280 seconds.

    Long videos use a bounded coarse pass (at most 160 samples), then
    refine_video() can inspect a suspected matching interval at reference-frame
    granularity. Sparse sampling is explicitly reported rather than treated
    as proof that the clip is absent.
    """
    meta = probe(path)
    duration = meta['duration']
    if max_seconds is not None:
        duration = min(duration, max_seconds)
    if reference:
        n = 11 if duration > 12 else 7
        times = [min(duration - .05, max(0., duration * (i + .4) / n))
                 for i in range(n)]
    else:
        step = max(1.3, duration / 160)
        times = list(np.arange(min(.5, duration / 2), duration, step))[:160]
        if len(times) < 11:
            n = 11 if duration > 12 else 7
            times = sorted(set(times + [max(0., duration * (i + .4) / n) for i in range(n)]))
    frames = []
    failures = 0
    for t in times:
        try:
            image, position = _frame_near(path, float(t), 720)
        except FrameReadError:
            failures += 1
            if reference or failures > 1:
                raise
            continue
        if not frames or position > frames[-1].t:
            frames.append(feature(image, position))
    if not frames:
        raise FrameReadError('Geen leesbare frames')
    return frames


def verify(ref:list[FrameFeatures],cand:list[FrameFeatures], *, min_coverage:float=.50)->dict:
    """Multiple geometrically verified frames must align at a consistent offset.

    A reference subclip of longer source is allowed. No reversed or shuffled time order.
    """
    if len(ref)<5 or len(cand)<5:return {'verified':False,'reason':'Te weinig frames','coverage':0}
    # Keep only geometry-backed pairs, do not use raw hash distances as proof.
    pairs=[]
    for i,a in enumerate(ref):
        ranked=[]
        # Only the most plausible 18 timestamps receive expensive geometric matching.
        coarse=sorted(range(len(cand)),key=lambda j: .45*np.mean(a.hash!=cand[j].hash)+
                       .55*np.mean(np.abs(a.thumb-cand[j].thumb)))[:18]
        for j in coarse:
            b=cand[j]
            s,count=similarity(a,b)
            if s>=.38 and count>=11:ranked.append((s,j,count))
        ranked.sort(reverse=True)
        pairs.extend((i,j,s) for s,j,n in ranked[:5])
    # Robust time-offset voting (candidate t = reference t + offset).
    hypotheses=sorted(set(round(cand[j].t-ref[i].t,1) for i,j,_ in pairs))
    best=[];best_score=-1
    candidate_step=float(np.median(np.diff([x.t for x in cand])))
    time_tolerance=min(2.8, max(.65, .58*candidate_step+.15))
    for offset in hypotheses:
        chosen=[];used=set()
        for i,a in enumerate(ref):
            options=[(s,j) for ri,j,s in pairs if ri==i and j not in used
                     and abs(cand[j].t-a.t-offset)<=time_tolerance]
            if not options:continue
            s,j=max(options)
            used.add(j);chosen.append((i,j,s))
        if not chosen:continue
        # monotonic order and offset consistency
        chosen.sort()
        if any(chosen[k][1]>=chosen[k+1][1] for k in range(len(chosen)-1)):continue
        offsets=[cand[j].t-ref[i].t for i,j,_ in chosen]
        # A reverse video can share every still frame but has no consistent forward offset.
        if max(offsets)-min(offsets)>max(1.5,candidate_step*1.3):continue
        span=(ref[chosen[-1][0]].t-ref[chosen[0][0]].t)/max(.01,ref[-1].t-ref[0].t)
        grade=len(chosen)+np.mean([p[2] for p in chosen])*.5+span*.5
        if grade>best_score:best,best_score=chosen,grade
    coverage=len(best)/len(ref)
    span=(ref[best[-1][0]].t-ref[best[0][0]].t)/max(.01,ref[-1].t-ref[0].t) if len(best)>1 else 0.
    # Do not accept only a repeated logo or a few stationary shots.
    diversity=0
    if best:
        anchor=ref[best[0][0]].thumb
        diversity=sum(float(np.abs(anchor-ref[i].thumb).mean())>.055 for i,j,s in best[1:])
    # Direction of visible motion must agree: reversed footage may otherwise
    # match many static background features and falsely pass ORB geometry.
    motion=[]
    for (i,j,_),(k,l,_) in zip(best,best[1:]):
        da=(ref[k].thumb-ref[i].thumb).ravel()
        db=(cand[l].thumb-cand[j].thumb).ravel()
        norm=float(np.linalg.norm(da)*np.linalg.norm(db))
        if norm>.001:motion.append(float(np.dot(da,db)/norm))
    direction=float(np.median(motion)) if motion else 0.
    verified=bool(len(best)>=5 and coverage>=min_coverage and span>=.5 and (diversity>=2 or direction>=.45)
                  and direction>=.18 and sum(x>.15 for x in motion)>=max(2,len(motion)//2))
    return {'verified':verified,'coverage':round(coverage,3),'span':round(span,3),
            'matched':len(best),'motion_agreement':round(direction,3),'geometric_score':round(float(np.median([s for i,j,s in best])),3) if best else 0,
            'pairs':[{'reference_sec':round(ref[i].t,3),'candidate_sec':round(cand[j].t,3)} for i,j,s in best],
            'reason':'Meerdere overeenkomstige momenten in dezelfde volgorde' if verified else 'Onvoldoende geometrisch en temporeel bewijs'}


def check_missing_moments(reference, movie, verdict, duration):
    """Retry missed samples at the observed time offset, including clipped edges."""
    pairs=verdict['pairs']
    matched={p['reference_sec'] for p in pairs}
    idx=[i for i,f in enumerate(reference) if round(f.t,3) in matched]
    if not idx:
        return False
    offset=float(np.median([p['candidate_sec']-p['reference_sec'] for p in pairs]))
    missing=[]
    for i,f in enumerate(reference):
        if i in idx:
            continue
        edge=i<idx[0] or i>idx[-1]
        nearest=reference[min(max(i,idx[0]),idx[-1])]
        if edge and np.mean(np.abs(f.thumb-nearest.thumb))<=.055:
            continue
        target=f.t+offset
        times={round(max(0.,min(duration-.06,target+delta)),3) for delta in (0,-.2,.2)}
        for t in sorted(times,key=lambda x:abs(x-target)):
            try:
                other=feature(grab(movie,t),t)
                score,count=similarity(f,other)
                # Beyond the clip, require visual continuity as well as geometry.
                if score>=.38 and count>=11 and (0<=target<duration or np.mean(np.abs(f.thumb-other.thumb))<.10):
                    break
            except Exception:
                continue
        else:
            missing.append(f.t)
    verdict['unconfirmed_seconds']=[round(t,2) for t in missing]
    return not missing


def refine_video(reference: list[FrameFeatures], coarse: list[FrameFeatures],
                 candidate_path: Path, first: dict | None = None,
                 *, max_extra_frames: int = 28) -> dict:
    """Resolve promising but temporally uncertain matches with *aligned* frames.

    Coarse samples at 1.3s (or wider for long videos) often fall between two
    moving reference frames. Scoring those misaligned images as motion can
    falsely reject identical footage. Find provisional offsets cheaply using
    the already extracted grayscale thumbnails, then decode at matching times.
    Original strict geometry, sequence-order and motion checks remain intact.
    """
    verdict = first if first is not None else verify(reference, coarse)
    duration = probe(candidate_path)['duration']
    gaps = [coarse[i + 1].t - coarse[i].t for i in range(len(coarse) - 1)]
    max_gap = max(gaps, default=duration)
    span = max(.1, reference[-1].t - reference[0].t) if reference else 0.
    incomplete = max_gap > max(2., span / 2)
    if verdict.get('verified') or not reference or len(coarse) < 2:
        return {**verdict, 'sample_max_gap_s': round(max_gap, 2),
                'incomplete_sampling': bool(incomplete and not verdict.get('verified')),
                'refinement_frames': 0}

    # Reference and candidate feature thumbnails have the same normalized size.
    times = np.asarray([frame.t for frame in coarse])
    step = float(np.median(np.diff(times)))
    if not np.isfinite(step) or step <= 0:
        return {**verdict, 'sample_max_gap_s': round(max_gap, 2),
                'incomplete_sampling': incomplete, 'refinement_frames': 0}
    anchor = reference[0].t
    seeds = {round(float(frame.t - anchor + shift), 2)
             for frame in coarse for shift in (-step * .5, 0., step * .5)}
    # Seed additional hypotheses with geometric matches already found.
    for pair in verdict.get('pairs') or []:
        offset = float(pair['candidate_sec']) - float(pair['reference_sec'])
        seeds.update((round(offset - step * .5, 2), round(offset, 2),
                      round(offset + step * .5, 2)))
    observed=[p['candidate_sec']-p['reference_sec'] for p in verdict.get('pairs',[])]
    center=round(float(np.median(observed)),3) if len(observed)>=3 else None
    seeds.add(0.)
    if center is not None:
        seeds.add(center)
    ranked = []
    for offset in seeds:
        difference = []
        for ref_frame in reference:
            target = ref_frame.t + offset
            if not 0 <= target < duration-.04:
                continue
            index = int(np.argmin(np.abs(times - target)))
            difference.append(float(np.mean(np.abs(ref_frame.thumb - coarse[index].thumb))))
        if len(difference)>=5:
            ranked.append((float(np.mean(difference)), offset))
    ranked.sort()
    if not ranked:
        return {**verdict, 'sample_max_gap_s': round(max_gap, 2),
                'incomplete_sampling': incomplete, 'refinement_frames': 0}

    # Do not decode tens of extra frames for clearly unrelated content unless
    # earlier ORB verification has supplied several geometric matches.
    if ranked[0][0] > .095 and verdict.get('matched', 0) < 3:
        return {**verdict, 'sample_max_gap_s': round(max_gap, 2),
                'incomplete_sampling': incomplete, 'refinement_frames': 0}
    # Try the measured shift first, then independent thumbnail-based estimates.
    if center is not None:
        ranked.sort(key=lambda pair:pair[1]!=center)
    offsets = []
    for score, offset in ranked:
        if any(abs(offset - other) < max(.4, step * .65) for other in offsets):
            continue
        offsets.append(offset)
        if len(offsets) >= min(3, max_extra_frames // len(reference)):
            break

    decoded = 0
    for offset in offsets:
        aligned = []
        for ref_frame in reference:
            t = ref_frame.t + offset
            if not 0 <= t < duration-.04:
                continue
            try:
                aligned.append(feature(grab(candidate_path, t), t))
            except Exception:
                continue
            decoded += 1
        if len(aligned)<5:
            continue
        revised = verify(reference, aligned)
        if revised.get('verified') and revised.get('matched')==len(reference):
            return {**revised, 'sample_max_gap_s': round(max_gap, 2),
                    'incomplete_sampling': False, 'refinement_frames': decoded}
        if (revised.get('verified',False),revised.get('matched',0),revised.get('span',0)) > (
                verdict.get('verified',False),verdict.get('matched',0),verdict.get('span',0)):
            verdict = revised
    return {**verdict, 'sample_max_gap_s': round(max_gap, 2),
            'incomplete_sampling': incomplete, 'refinement_frames': decoded}


def assess_quality_scales(low_detail:float,low_edge:float,low_noise:float,
                          high_detail:float|None)->tuple[str,bool,str]:
    """Maintain existing 850px thresholds, veto contradictory 1920px evidence.

    No bonus for nominal pixels, and no new uncalibrated improvement threshold.
    High-resolution data must be based on two geometrically aligned frame pairs.
    """
    better=low_detail>1.20 and low_edge>1.04 and low_noise<1.35
    worse=low_detail<.83 and low_edge<.9
    agreement='unavailable'
    if high_detail is not None:
        if low_detail>1.05 and high_detail>1.05:
            agreement='both_favor_more_detail'
        elif low_detail<.95 and high_detail<.95:
            agreement='both_favor_less_detail'
        elif ((low_detail>1.05 and high_detail<.95) or
              (low_detail<.95 and high_detail>1.05)):
            agreement='conflict'
        else:
            agreement='inconclusive'
        if agreement=='conflict':
            better=False
            worse=False
    status='likely_better' if better else 'likely_worse' if worse else 'uncertain'
    return status,bool(better),agreement


def quality(ref_path:Path,cand_path:Path,matched:dict)->dict:
    """Conservative no-reference comparison of aligned moments at common scale.

    This is a heuristic, NOT an oracle for native resolution or genuine detail.
    """
    ratios=[];noise=[];edge=[]
    overlays=[]
    def corner_edges(gray):
        h,w=gray.shape
        edges=cv2.Canny(gray,80,170)>0
        region=np.zeros_like(edges)
        for y in (slice(0,h//4),slice(3*h//4,None)):
            for x in (slice(0,w//3),slice(2*w//3,None)):
                region[y,x]=True
        return edges & region
    high_ratios=[];high_noise=[];high_edge=[]
    # Identity verification and the existing three quality timestamps are unchanged.
    # Keep the existing 850px thresholds; 1920px can veto contradictions,
    # but never award an uncalibrated high-resolution bonus.
    # Choose only a few high-quality aligned moments; never unbounded RANSAC.
    selected=matched['pairs']
    selected=[selected[i] for i in sorted(set([0,len(selected)//2,len(selected)-1]))] if selected else []
    for pair in selected:
        a=normalize(grab(ref_path,pair['reference_sec'],width=1100),width=850)
        b=normalize(grab(cand_path,pair['candidate_sec'],width=1100),width=850)
        ag=cv2.cvtColor(a,cv2.COLOR_BGR2GRAY)
        bg=cv2.cvtColor(b,cv2.COLOR_BGR2GRAY)
        # Align crops/scale with feature registration.
        orb=cv2.ORB_create(nfeatures=1600)
        ka,da=orb.detectAndCompute(ag,None)
        kb,db=orb.detectAndCompute(bg,None)
        if da is None or db is None:continue
        good=[]
        for pr in cv2.BFMatcher(cv2.NORM_HAMMING).knnMatch(db,da,k=2):
            if len(pr)==2 and pr[0].distance < .74*pr[1].distance:good.append(pr[0])
        if len(good)<14:continue
        src=np.float32([kb[m.queryIdx].pt for m in good]).reshape(-1,1,2)
        dst=np.float32([ka[m.trainIdx].pt for m in good]).reshape(-1,1,2)
        H,mask=cv2.findHomography(src,dst,cv2.RANSAC,3.5,maxIters=250,confidence=.97)
        if H is None or int(mask.sum())<12:continue
        warped=cv2.warpPerspective(bg,H,(ag.shape[1],ag.shape[0]))
        valid=cv2.warpPerspective(np.full(bg.shape,255,dtype=np.uint8),H,(ag.shape[1],ag.shape[0]))>0
        # Erode to remove border and filtering artifacts.
        valid=cv2.erode(valid.astype(np.uint8),np.ones((7,7),np.uint8)).astype(bool)
        if valid.mean()<.25:continue
        # Fixed corner contours missing on the other aligned recording.
        # Require background movement and persistence across three moments.
        if not overlays or overlays[0][0].shape==ag.shape:
            def unique_edges(left,right):
                other=cv2.dilate(cv2.Canny(right,65,140),np.ones((7,7),np.uint8))
                return corner_edges(left) & valid & (other==0)
            overlays.append((unique_edges(ag,warped),unique_edges(warped,ag),ag))
        clean=valid & (cv2.dilate(cv2.absdiff(ag,warped),np.ones((5,5),np.uint8))<55)
        if clean.sum()>.75*valid.sum():
            valid=clean
        def measure(im, mask):
            f=im.astype(np.float32)
            low=cv2.GaussianBlur(f,(0,0),1.1)
            high=cv2.GaussianBlur(f,(0,0),2.2)
            texture=np.mean(np.abs(low-high)[mask])
            sharp=np.mean(np.abs(cv2.Laplacian(low,cv2.CV_32F))[mask])
            residual=np.mean(np.abs(f-low)[mask])
            return texture+.4*sharp,residual,sharp
        ra,na,ea=measure(ag,valid); rb,nb,eb=measure(warped,valid)
        if ra>.3:
            ratios.append(rb/ra);noise.append((nb+.3)/(na+.3));edge.append((eb+.3)/(ea+.3))
            # Measure the SAME moment and geometry at a higher common width.
            # A 480p upscale stays smooth; pixel count is never scored.
            # High-resolution extraction is supplemental and cannot cause
            # an otherwise valid 850px comparison to fail.
            try:
                ahi=normalize(grab(ref_path,pair['reference_sec'],width=1920),width=1920)
                bhi=normalize(grab(cand_path,pair['candidate_sec'],width=1920),width=1920)
                agh=cv2.cvtColor(ahi,cv2.COLOR_BGR2GRAY)
                bgh=cv2.cvtColor(bhi,cv2.COLOR_BGR2GRAY)
                sr=np.diag([agh.shape[1]/ag.shape[1],agh.shape[0]/ag.shape[0],1.])
                sc=np.diag([bg.shape[1]/bgh.shape[1],bg.shape[0]/bgh.shape[0],1.])
                hh=sr @ H @ sc
                bhw=cv2.warpPerspective(bgh,hh,(agh.shape[1],agh.shape[0]))
                vh=cv2.warpPerspective(np.full(bgh.shape,255,dtype=np.uint8),
                                       hh,(agh.shape[1],agh.shape[0]))>0
                vh=cv2.erode(vh.astype(np.uint8),np.ones((7,7),np.uint8)).astype(bool)
                vh &= cv2.resize(valid.astype(np.uint8),(vh.shape[1],vh.shape[0]),interpolation=cv2.INTER_NEAREST)>0
                if vh.mean()>=.25:
                    rh,nh,eh=measure(agh,vh)
                    rbh,nbh,ebh=measure(bhw,vh)
                    if rh>.3:
                        high_ratios.append(rbh/rh)
                        high_noise.append((nbh+.3)/(nh+.3))
                        high_edge.append((ebh+.3)/(eh+.3))
            except Exception:
                pass  # Keep the proven 850px result when this extra read fails.
    if len(ratios)<2:return {'status':'insufficient','improved':False,'reason':'Te weinig uitgelijnde frameparen'}
    r=float(np.median(ratios));n=float(np.median(noise));e=float(np.median(edge))
    # A contradiction reduces confidence; agreement is reported but never
    # manufactures a larger quality gain than the proven 850px heuristic.
    hi_r=float(np.median(high_ratios)) if len(high_ratios)>=2 else None
    hi_e=float(np.median(high_edge)) if len(high_edge)>=2 else None
    hi_n=float(np.median(high_noise)) if len(high_noise)>=2 else None
    status,better,agreement=assess_quality_scales(r,e,n,hi_r)
    overlay='unknown'
    if len(overlays)==3:
        def persistent(side):
            masks=[item[side] for item in overlays]
            fixed=masks[0] & masks[1] & masks[2]
            moving=cv2.absdiff(overlays[0][2],overlays[-1][2])>18
            nearby=cv2.blur(moving.astype(np.float32),(45,45))>.15
            return int((fixed & nearby).sum())
        left,right=persistent(0),persistent(1)
        if left>max(75,4*right):overlay='less'
        elif right>max(75,4*left):overlay='more'
    return {'status':status,'improved':bool(better),'overlay':overlay,
            'detail_ratio':round(r,3),'edge_ratio':round(e,3),
            'noise_ratio':round(n,3),'aligned_frames':len(ratios),
            'detail_ratio_1920':round(hi_r,3) if hi_r is not None else None,
            'edge_ratio_1920':round(hi_e,3) if hi_e is not None else None,
            'noise_ratio_1920':round(hi_n,3) if hi_n is not None else None,
            'aligned_frames_1920':len(high_ratios),
            'scale_agreement':agreement,
            'reason':('Beide analyseschalen spreken elkaar tegen; verbetering niet bewezen.'
                      if agreement=='conflict' else
                      '850px-basis met 1920px-consistentiecontrole; pixels geven geen kwaliteitsbonus.')}
