"""Independent Finder stages. No Scanner intake, publishing or automatic chaining."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import shutil
import tempfile
import time

import main as finder
from qwen_search import public_video
from contextlib import nullcontext


def checkpoint(out, report):
    tmp = out / 'stage.tmp'
    tmp.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf8')
    tmp.replace(out / 'stage.json')


def search(args, root, report):
    started = time.monotonic()
    links = report['links'] = []
    skipped = report['unexported'] = {}
    seen = set()

    def record(raw, mode):
        url = public_video(raw)
        if not url:
            try:
                family = finder._source_family(raw)
                if family not in ('x','youtube','t.me','facebook','instagram','tiktok'):
                    family = 'other'
            except ValueError:
                family = 'invalid'
            skipped[family] = skipped.get(family, 0) + 1
        elif url not in seen:
            seen.add(url)
            links.append(dict(url=url, origin=mode, seconds=round(time.monotonic()-started, 2)))

    source = args.video.resolve(strict=True)
    ref = finder.probe(source)
    frames = [] if args.stage == 'qwen' else finder.search_frames(
        source, finder.sample(source, reference=True), root)
    with (nullcontext() if args.stage=='qwen' else finder.Lens(show_browser=True)) as browser:
        if args.stage == 'qwen':
            from finder_search import ExtensionSearch
            engine = ExtensionSearch(report, args.out)
            engine.start(browser, source, root, ref)
            if not engine.started:
                return 'FAILED'
            with ThreadPoolExecutor(max_workers=2) as pool:
                while True:
                    before = len(links)
                    for url in engine.collect(pool):
                        record(url, 'qwen')
                    if len(links) != before:
                        checkpoint(args.out, report)
                    if not engine.pending():
                        break
                    time.sleep(.5)
            if engine.info['status'] != 'Completed' or engine.paused:
                return 'INCOMPLETE'
        else:
            end = time.monotonic() + args.seconds
            events = report['events'] = []
            for index, frame in enumerate(frames, 1):
                for mode in ('exact', 'visual'):
                    now = time.monotonic()
                    if now >= end:
                        return 'TIME_LIMIT'
                    key = f'{mode}-{index}'
                    event = dict(frame=index, mode=mode)
                    events.append(event)
                    try:
                        rows = browser.collect(frame, mode, root / key,
                                               min(end, now + (17 if mode == 'exact' else 42)))
                        for row in rows:
                            record(row['url'], key)
                        event['rows'] = len(rows)
                    except Exception as exc:
                        event['error'] = type(exc).__name__
                    checkpoint(args.out, report)
            if any('error' in event for event in events):
                return 'INCOMPLETE'
    return 'COMPLETE' if links else 'NO_PUBLIC_LINKS'


def batch(args, root, report):
    urls = {}
    for path in args.inputs:
        text = path.read_text(encoding='utf-8-sig')
        raw = text.splitlines()
        if path.suffix.lower() == '.json':
            data = json.loads(text)
            if 'links' in data:
                raw = [row['url'] for row in data['links']]
            else:
                failures = finder.FAILED_STATES
                raw = []
                for row in data['candidates']:
                    if row.get('status') not in failures and not (
                            args.waiting and row.get('status') == 'WAITING_DOWNLOAD_BUDGET'):
                        continue
                    direct = row.get('playlist_post') or row['url']
                    raw.append(public_video(direct) or row.get('origin_article') or direct)
        for line in raw:
            if not line.strip():
                continue
            url = public_video(line.strip())
            if url:
                if not args.only_x or finder._source_family(url) == 'x':
                    urls[url] = None
            else:
                report['unsupported'] = report.get('unsupported', 0) + 1
    report['unique_posts'] = len(urls)
    rows = report['attempts'] = []
    for url in urls:
        item = total = 1
        while item <= total:
            row = dict(url=url, item=item)
            rows.append(row)
            folder = root / str(len(rows))
            start = time.monotonic()
            try:
                phase = 'download'
                movie = finder.download(url, folder, playlist_item=item)
                phase = 'probe'
                meta = finder.probe(movie)
                row.update(status='DOWNLOADED', width=meta['width'], height=meta['height'],
                           duration=meta['duration'])
                if args.keep:
                    dest = args.out / (f'candidate-{len(rows):04d}' + movie.suffix)
                    shutil.move(movie, dest)
                    row['file'] = dest.name
            except finder.DownloadFailure as exc:
                row.update(status='DOWNLOAD_FAILED', category=exc.code)
            except Exception as exc:
                finder._analysis_failure(row, exc, phase)
            counts = folder / 'items.txt'
            if item == 1 and counts.is_file():
                values = counts.read_text(encoding='utf-8-sig').splitlines()
                total = min(10, max([1]+[int(v) for v in values if v.isdecimal()]))
            row['seconds'] = round(time.monotonic()-start, 2)
            checkpoint(args.out, report)
            if folder.exists():
                shutil.rmtree(folder)
            item += 1
    report['downloads'] = sum(r['status']=='DOWNLOADED' for r in rows)
    if not rows:
        return 'NO_PUBLIC_LINKS'
    if report.get('unsupported') or any(r['status'] != 'DOWNLOADED' for r in rows):
        return 'INCOMPLETE'
    return 'COMPLETE'


def main():
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest='stage', required=True)
    for name in ('lens', 'qwen', 'download', 'compare'):
        cmd = commands.add_parser(name)
        cmd.add_argument('--out', type=Path, required=True, help='New directory')
        if name != 'download':
            cmd.add_argument('video', type=Path)
        if name == 'lens':
            cmd.add_argument('--seconds', type=int, default=300)
        elif name == 'qwen':
            cmd.add_argument('--seconds', type=int, help='Legacy option, Qwen waits for completion')
        else:
            cmd.add_argument('inputs', nargs='+', type=Path)
        if name == 'download':
            cmd.add_argument('--waiting', action='store_true', help='Include candidates left in the queue')
            cmd.add_argument('--only-x', action='store_true')
            cmd.add_argument('--keep', action='store_true')
    args = parser.parse_args()
    if getattr(args, 'seconds', None) is not None and args.seconds <= 0:
        parser.error('Positive search time required')
    tools = Path(__file__).resolve().parent / 'bin'
    if all((tools / (tool + '.exe')).is_file() for tool in ('ffmpeg','ffprobe')):
        os.environ['PATH'] = str(tools) + os.pathsep + os.environ.get('PATH','')
    args.out.mkdir(parents=True, exist_ok=False)
    report = dict(stage=args.stage, version=finder.RELEASE, status='RUNNING')
    start = time.monotonic()
    try:
        with tempfile.TemporaryDirectory(prefix='vsf-stage-') as tmp:
            if args.stage == 'compare':
                files = []
                for path in args.inputs:
                    if path.is_dir():
                        files.extend(sorted(f for f in path.glob('candidate-*') if f.is_file()
                                            and not f.is_symlink() and f.stem[10:].isdecimal()))
                    else:
                        files.append(path)
                if not files:
                    raise ValueError('No candidate files')
                result = finder.run(args.video, args.out, candidate_files=files)
                report['compared'] = len(result['candidates'])
                report['outcome'] = result['outcome']['status']
                status = 'INCOMPLETE' if any(r['status'] in finder.FAILED_STATES
                                            for r in result['candidates']) else 'COMPLETE'
            elif args.stage == 'download':
                status = batch(args, Path(tmp), report)
            else:
                status = search(args, Path(tmp), report)
        report['status'] = status
    except Exception as exc:
        report.update(status='FAILED', error=type(exc).__name__)
    except KeyboardInterrupt:
        report['status'] = 'INTERRUPTED'
    finally:
        report['seconds'] = round(time.monotonic()-start, 2)
        checkpoint(args.out, report)
        print(report['status'], args.out / 'stage.json')
    return 0 if report['status'] == 'COMPLETE' else 1


if __name__ == '__main__':
    raise SystemExit(main())
