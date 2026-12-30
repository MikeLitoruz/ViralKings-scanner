"""Small yt-dlp adapter: visible failure causes, bounded retries and safe diagnostics.

The downloader does not decide whether video footage matches the reference.
Every yt-dlp attempt is recorded independently. Logged URLs are stripped of
query strings and fragments to avoid publishing signed CDN tokens or cookies.
"""
from __future__ import annotations

import importlib.metadata
import importlib.util
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from urllib.parse import urlparse, urlsplit, urlunsplit

MEDIA_EXTENSIONS = ('.mp4', '.mkv', '.webm', '.mov', '.m4v')
WEB_URL = re.compile(r'https?://[^\s<>"\'`]+', re.I)
SECRET_FIELD = re.compile(r'(?i)(authorization|cookie|set-cookie|bearer|password|token|api[_-]?key)\s*[:=]\s*([^\s,;]+)')


def deno() -> str | None:
    override = os.getenv('VSF_DENO_PATH')
    if override and Path(override).is_file():
        return str(Path(override).resolve())
    for key in ('APPDATA', 'LOCALAPPDATA'):
        if os.getenv(key):
            for name in ('deno.exe', 'deno'):
                candidate = Path(os.environ[key]) / 'com.vanloctech.youwee' / 'bin' / name
                if candidate.is_file():
                    return str(candidate)
    return shutil.which('deno')


def _host(url: str) -> str:
    return (urlparse(url).hostname or '').lower()


def _on_site(url: str, site: str) -> bool:
    host = _host(url)
    return host == site or host.endswith('.' + site)


def is_facebook(url: str) -> bool:
    return _host(url) == 'fb.watch' or _on_site(url, 'facebook.com')


def is_facebook_reel(url: str) -> bool:
    return is_facebook(url) and urlparse(url).path.startswith(('/reel/', '/reels/'))


def is_youtube(url: str) -> bool:
    return _host(url) == 'youtu.be' or _on_site(url, 'youtube.com')


def _configured_cookies() -> list[str]:
    file = os.getenv('VSF_COOKIE_FILE')
    if file and Path(file).is_file():
        return ['--cookies', str(Path(file).resolve())]
    if os.getenv('VSF_USE_BRAVE_COOKIES') == '1':
        return ['--cookies-from-browser', 'brave']
    return []


def argv_base(url: str, *, cookies_mode: str = 'default',
              facebook_cookie_file: Path | None = None) -> list[str]:
    """Arguments for the same site extractors used by standalone yt-dlp."""
    args = [sys.executable, '-m', 'yt_dlp', '--no-config', '--newline',
            '--socket-timeout', '20', '--retries', '2', '--fragment-retries', '2',
            '--extractor-retries', '1', '--file-access-retries', '3']
    if is_youtube(url):
        runtime = deno()
        if runtime:
            args += ['--js-runtimes', f'deno:{runtime}']
            if os.getenv('VSF_REMOTE_EJS') == '1':
                args += ['--remote-components', 'ejs:npm']
    if cookies_mode == 'off':
        return args
    if cookies_mode == 'session':
        if facebook_cookie_file and Path(facebook_cookie_file).is_file():
            return args + ['--cookies', str(Path(facebook_cookie_file).resolve())]
        return args
    if cookies_mode not in ('default', 'configured'):
        raise ValueError('Onbekende cookiemodus')
    # Some public Facebook reels work without cookies while auth can hurt.
    if cookies_mode == 'default' and is_facebook_reel(url):
        return args
    return args + _configured_cookies()


def _cookie_enabled(args: list[str]) -> bool:
    return '--cookies' in args or '--cookies-from-browser' in args


def _needs_auth(message: str) -> bool:
    text = message.casefold()
    return any(marker in text for marker in (
        'authentication is required', 'you need to log in', 'login required',
        'login to', 'log in to', 'sign in to', 'cookies for the authentication',
        'confirm you are not a bot', 'use --cookies', 'cookies are required',
    ))


def _facebook_retry_needed(message: str) -> bool:
    text = message.casefold()
    return ('cannot parse data' in text or _needs_auth(message)
            or 'not available right now' in text)


def _tls_retry_needed(message: str) -> bool:
    text = message.casefold()
    return 'sslv3_alert_handshake_failure' in text or 'unsafe_legacy_renegotiation_disabled' in text


def _impersonation_retry_needed(message: str) -> bool:
    text = message.casefold()
    return any(marker in text for marker in ('http error 403', 'cloudflare', 'impersonat', 'cannot parse data'))


def _impersonation_available() -> bool:
    return importlib.util.find_spec('curl_cffi') is not None


def redact(value: str) -> str:
    """Remove signed query strings, credential arguments and common inline secrets."""
    def clean_url(match):
        raw = match.group(0)
        # Preserve trailing punctuation in diagnostic prose.
        tail = raw[-1] if raw.endswith((')', ']', ',', '.')) else ''
        candidate = raw[:-1] if tail else raw
        try:
            p = urlsplit(candidate)
            cleaned = urlunsplit((p.scheme, p.netloc.split('@')[-1], p.path, '', ''))
            return cleaned + ('?[REDACTED]' if p.query else '') + ('#[REDACTED]' if p.fragment else '') + tail
        except ValueError:
            return '[REDACTED_URL]' + tail
    value = WEB_URL.sub(clean_url, value)
    return SECRET_FIELD.sub(lambda m: m.group(1) + '=[REDACTED]', value)


def classify_error(error: str) -> str:
    text = error.casefold()
    checks = (
        ('MEMBERS_ONLY', ('join this channel to get access','members-only content')),
        ('UNSUPPORTED_URL', ('unsupported url:',)),
        ('DRM', ('drm protected', 'protected by drm', 'widevine', 'playready')),
        ('DEPENDENCY_MISSING', ('no module named yt_dlp', 'no module named yt-dlp')), 
        ('HTTP_429', ('http error 429', 'too many requests', 'rate limit exceeded')),
        ('HTTP_403', ('http error 403', '403 forbidden')),
        ('HTTP_404', ('http error 404', '404 not found')),
        ('GEO_BLOCKED', ('not available in your country', 'geo-restrict', 'not available in your region')),
        ('AUTH_REQUIRED', ('authentication is required', 'login required', 'you need to log in',
                           'sign in to', 'confirm you are not a bot', 'cookies are required')),
        ('COOKIE_ERROR', ('could not copy chrome cookie', 'cookies database', 'cookie file',
                          'could not decrypt', 'cookie encryption')),
        ('JS_RUNTIME', ('javascript runtime', 'deno', 'javascript challenge', 'js challenge',
                        'signature extraction failed')),
        ('FFMPEG_ERROR', ('ffmpeg not found', 'ffmpeg exited', 'postprocessing error',
                          'ffprobe not found', 'unable to merge')),
        ('FORMAT_UNAVAILABLE', ('requested format is not available', 'no video formats found',
                                'no formats found')),
        ('FILE_LIMIT', ('larger than max-filesize', 'file is larger than')),
        ('UNAVAILABLE', ('video unavailable', 'this video is unavailable', 'video has been removed',
                          'post not found', 'this content is not available')),
        ('NETWORK_ERROR', ('timed out', 'connection reset', 'network is unreachable',
                           'temporary failure in name resolution', 'http error 503', 'http error 502')),
    )
    for code, patterns in checks:
        if any(pattern in text for pattern in patterns):
            return code
    return 'EXTRACTION_FAILED'


def _short_reason(error: str) -> str:
    lines = [line.strip() for line in redact(error).splitlines() if line.strip()]
    errors = [line for line in lines if 'error:' in line.casefold()]
    text = (errors[-1] if errors else lines[-1] if lines else 'Geen fouttekst ontvangen')
    return text[:360]


class DownloadFailure(RuntimeError):
    def __init__(self, code: str, attempts: list[dict], diagnostic_dir: Path | None = None):
        self.code = code
        self.attempts = attempts
        self.diagnostic_dir = diagnostic_dir
        last = attempts[-1] if attempts else {}
        self.reason = last.get('reason') or 'Download mislukt'
        super().__init__(f'{code}: {self.reason}')


def _run_process(command: list[str], *, idle_timeout: int,
                 log_file: Path | None) -> tuple[int, str, str]:
    """Read subprocess output on Windows-compatible background thread.

    A slow download continues while it reports progress. A stalled process is
    killed with its Windows child processes and yields an explicit timeout.
    """
    flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
    process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                               text=True, encoding='utf-8', errors='replace', bufsize=1,
                               creationflags=flags)
    events: queue.Queue[object] = queue.Queue()
    finished = object()
    def reader():
        try:
            for line in process.stdout:
                events.put(line)
        finally:
            events.put(finished)
    thread = threading.Thread(target=reader, daemon=True)
    thread.start()
    last_output = time.monotonic()
    captured = []
    total_chars = 0
    stall = False
    completed = False
    log_handle = log_file.open('w', encoding='utf-8') if log_file else None
    logged = 0
    try:
        while not completed:
            now = time.monotonic()
            if now - last_output > idle_timeout:
                stall = True
                break
            try:
                item = events.get(timeout=0.35)
            except queue.Empty:
                continue
            if item is finished:
                completed = True
                break
            total_chars += len(item)
            if total_chars <= 4_000_000:
                captured.append(item)
            last_output = time.monotonic()
            if log_handle and logged < 4_000_000:
                line = redact(item)
                log_handle.write(line)
                logged += len(line)
        if stall:
            if os.name == 'nt':
                # yt-dlp may have launched ffmpeg. Stop the process tree, not
                # only the Python parent, to avoid orphaned Windows processes.
                try:
                    subprocess.run(['taskkill', '/PID', str(process.pid), '/T', '/F'],
                                   capture_output=True, timeout=7)
                except (OSError, subprocess.TimeoutExpired):
                    process.kill()
            else:
                process.kill()
        try:
            code = process.wait(timeout=4)
        except subprocess.TimeoutExpired:
            process.kill()
            code = process.wait(timeout=4)
        return code, ''.join(captured), 'TIMEOUT_IDLE' if stall else ''
    finally:
        if log_handle:
            log_handle.close()
        if process.poll() is None:
            process.kill()
            process.wait(timeout=4)
        thread.join(timeout=1)
        if process.stdout is not None:
            process.stdout.close()


def launch(url: str, flags: list[str], *, referer: str | None = None,
           facebook_cookie_file: Path | None = None, log_dir: Path | None = None) -> str:
    if urlparse(url).scheme not in ('http', 'https') or not urlparse(url).hostname:
        raise DownloadFailure('INVALID_URL', [{'reason': 'Geen geldige HTTP(S)-URL'}])
    if log_dir:
        log_dir.mkdir(parents=True, exist_ok=True)
    ref = ['--referer', referer] if referer and urlparse(referer).scheme in ('http', 'https') else []
    tried: set[tuple] = set()
    attempts: list[dict] = []
    raw_errors = []

    def invoke(mode: str = 'default', additions: tuple[str, ...] = (), *, album=False) -> tuple[bool, str, str]:
        signature = (mode, additions, album)
        if signature in tried:
            return False, '', raw_errors[-1] if raw_errors else 'Eerder geprobeerd'
        tried.add(signature)
        args = argv_base(url, cookies_mode=mode, facebook_cookie_file=facebook_cookie_file)
        options = flags
        if album:
            # Try the first video in a mixed Instagram carousel. One output only.
            options = ['--playlist-items','1:10','--max-downloads','1',
                       '-f','bv*+ba/b/bv'] + flags[4:]
            if '--match-filters' in options:
                options = options[:options.index('--no-quiet')]
            # The owning matcher still enforces the measured duration.
            options += ['--match-filter','vcodec!=none']
        command = args + list(additions) + ref + options + ['--', url]
        log_file = (log_dir / f'yt-dlp-attempt-{len(attempts) + 1:02}.log') if log_dir else None
        started = time.monotonic()
        try:
            code, output, timed_out = _run_process(
                command, idle_timeout=45, log_file=log_file)
            if album:
                # yt-dlp returns 101 after reaching --max-downloads.
                output_path = Path(options[options.index('--print-to-file')+2])
                if code in (0,101):
                    if output_path.is_file() and output_path.stat().st_size:
                        code = 0
                    else:
                        code, output = 1, 'Requested format is not available'
            if (not code and '--match-filters' in options and 'does not pass filter (' in output and 'duration <=?' in output):
                attempts.append({'number':len(attempts)+1,'category':'DURATION_METADATA',
                                 'reason':'Duration outside window before download'})
                if log_dir:
                    (log_dir/'attempts.json').write_text(json.dumps(attempts),encoding='utf-8')
                raise DownloadFailure('DURATION_METADATA',attempts,log_dir)
            error = output if code else ''
            category = timed_out or (classify_error(error) if code else 'OK')
        except (OSError, subprocess.SubprocessError) as exc:
            code, output, error, category = -1, '', str(exc), 'PROCESS_FAILED'
        attempt = {
            'number': len(attempts) + 1, 'stage': 'download',
            'cookies': 'provided' if _cookie_enabled(args) else 'off',
            'impersonation': '--impersonate' in additions,
            'fallback': 'instagram_video_item' if album else (' '.join(additions) if additions else 'default'),
            'exit_code': code, 'seconds': round(time.monotonic() - started, 2),
            'category': category, 'reason': 'OK' if code == 0 else _short_reason(error),
            'log': str(log_file) if log_file else None,
        }
        if timed_out:
            attempt['reason'] = 'yt-dlp stopte na geen uitvoer'
        attempts.append(attempt)
        if log_dir:
            (log_dir / 'attempts.json').write_text(json.dumps(attempts, indent=2, ensure_ascii=False), encoding='utf-8')
        if code == 0:
            return True, output, ''
        raw_errors.append(error)
        return False, '', error

    first_args = argv_base(url, facebook_cookie_file=facebook_cookie_file)
    ok, data, error = invoke()
    if ok:
        return data

    if (_on_site(url, 'instagram.com') and flags[:2] == ['--playlist-items','1']
            and classify_error(error) == 'FORMAT_UNAVAILABLE'):
        ok, data, error = invoke(album=True)
        if ok:
            return data

    if (_on_site(url, 'x.com') or _on_site(url, 'twitter.com')) and not _cookie_enabled(first_args):
        for api in ('syndication', 'legacy'):
            if classify_error(error) not in ('EXTRACTION_FAILED', 'FORMAT_UNAVAILABLE', 'UNAVAILABLE', 'HTTP_404'):
                break
            ok, data, error = invoke(additions=('--extractor-args', 'twitter:api=' + api))
            if ok:
                return data
    if _tls_retry_needed(error):
        ok, data, error = invoke(additions=('--legacy-server-connect',))
        if ok:
            return data
    if (is_youtube(url) and deno() and os.getenv('VSF_REMOTE_EJS') != '1'
            and any(marker in error.casefold() for marker in ('javascript', 'challenge', 'page needs to be reloaded'))):
        ok, data, error = invoke(additions=('--remote-components', 'ejs:npm'))
        if ok:
            return data
    if is_facebook(url) and _facebook_retry_needed(error):
        if _cookie_enabled(first_args):
            ok, data, error = invoke('off')
            if ok:
                return data
        else:
            mode = ('session' if facebook_cookie_file and Path(facebook_cookie_file).is_file()
                    else 'configured' if _configured_cookies() else None)
            if mode:
                ok, data, error = invoke(mode)
                if ok:
                    return data
    if _on_site(url, 'instagram.com') and _cookie_enabled(first_args) and _needs_auth(error):
        ok, data, error = invoke('off')
        if ok:
            return data
    if _impersonation_retry_needed(error) and _impersonation_available():
        ok, data, error = invoke('default', ('--impersonate', 'chrome'))
        if ok:
            return data

    raise DownloadFailure(attempts[-1]['category'], attempts, log_dir)




def download(url: str, directory: Path, *, reference_duration: float | None = None, playlist_item: int = 1, referer: str | None = None,
             facebook_cookie_file: Path | None = None,
             log_dir: Path | None = None) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    if _host(url) in ('t.me','reddit.com','www.reddit.com','threads.com','www.threads.com'):
        from post_media import telegram, public_player
        try:
            if _host(url)=='t.me':
                media=telegram(url,directory,playlist_item,reference_duration)
                route='Telegram API'
            else:
                media=public_player(url,directory,lambda link,folder:download(
                    link,folder,reference_duration=reference_duration,log_dir=log_dir),reference_duration)
                route='Reddit DASH' if 'reddit.com' in _host(url) else 'Threads video_versions'
            if media:
                (directory/'route.txt').write_text(route,encoding='ascii')
                return media
        except DownloadFailure as exc:
            if exc.code=='DURATION_METADATA':
                raise
        except Exception:
            pass  # Keep the existing public extractor available.
    location = directory / 'path.txt'
    flags = [
        '--playlist-items', str(playlist_item), '-f', 'bv*+ba/b', '--merge-output-format', 'mp4',
        '-P', str(directory), '-o', 'candidate.%(ext)s', '--force-overwrites',
        '--print-to-file', 'after_move:filepath', str(location),
        '--print-to-file', 'after_move:%(upload_date)s', str(directory / 'upload_date.txt'),
    ]
    if (_on_site(url,'x.com') or _on_site(url,'twitter.com')) and re.search(r'/status/\d+/video/\d+', urlparse(url).path):
        flags[:2] = ['--no-playlist']
    elif _on_site(url,'x.com') or _on_site(url,'twitter.com') or _on_site(url,'t.me'):
        flags += ['--print-to-file','video:%(playlist_count)s',str(directory / 'items.txt'),
                  '--print-to-file','playlist:%(playlist_count)s',str(directory / 'items.txt')]
    if reference_duration:
        # Keep unknown/rounded metadata. Exact ±10s is checked on the actual file.
        upper=int(reference_duration+11)
        lower=max(0,int(reference_duration-11))
        flags+=['--no-quiet','--match-filters',f'duration <=? {upper} & duration >=? {lower}',
                '--match-filters','duration = 0']
    try:
        launch(url, flags, referer=referer,
               facebook_cookie_file=facebook_cookie_file, log_dir=log_dir)
    except DownloadFailure as exc:
        if (_on_site(url,'instagram.com') and playlist_item==1 and
                exc.code not in ('DURATION_METADATA','HTTP_429')):
            from post_media import instagram
            try:
                movie=instagram(url,directory,reference_duration)
            except DownloadFailure:
                raise
            except Exception:
                movie=None
            if movie:
                (directory/'route.txt').write_text('Instagram Brave',encoding='ascii')
                return movie
            if (directory/'photo.txt').exists():
                raise DownloadFailure('PHOTO_POST',exc.attempts,log_dir) from None
        raise
    if location.is_file():
        for line in location.read_text(encoding='utf-8-sig').splitlines():
            file = Path(line.strip())
            if (file.is_file() and file.stat().st_size > 0
                    and file.resolve().parent == directory.resolve()
                    and file.suffix.lower() in MEDIA_EXTENSIONS):
                return file
    found = [file for file in directory.iterdir()
             if file.is_file() and file.stat().st_size > 0 and file.suffix.lower() in MEDIA_EXTENSIONS]
    if len(found) == 1:
        return found[0]
    raise DownloadFailure('OUTPUT_MISSING', [{'reason': 'Geen uniek, niet-leeg video-eindbestand'}], log_dir)


def runtime_info() -> dict:
    try:
        yt_version = importlib.metadata.version('yt-dlp')
    except importlib.metadata.PackageNotFoundError:
        yt_version = 'niet geïnstalleerd'
    try:
        ejs = importlib.metadata.version('yt-dlp-ejs')
    except importlib.metadata.PackageNotFoundError:
        ejs = 'niet geïnstalleerd'
    def version(program):
        if not program:
            return 'niet gevonden'
        try:
            proc = subprocess.run([program, '--version'], capture_output=True,
                                  text=True, timeout=5, errors='replace')
            return (proc.stdout.strip() or proc.stderr.strip()).splitlines()[0][:110]
        except Exception as exc:
            return type(exc).__name__
    deno_path = deno()
    return {'python': sys.version.split()[0], 'yt_dlp': yt_version,
            'yt_dlp_ejs': ejs, 'deno': version(deno_path),
            'ffmpeg': version(shutil.which('ffmpeg')),
            'ffprobe': version(shutil.which('ffprobe'))}
