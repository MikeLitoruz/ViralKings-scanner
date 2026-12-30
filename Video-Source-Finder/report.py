"""Write truthful per-stage results, download diagnostics and video-quality evidence."""
from __future__ import annotations

import csv
import html
import json
from pathlib import Path


def _technical_view(meta: dict | None) -> dict:
    data = meta or {}
    size = data.get('size')
    video_bitrate = data.get('video_bitrate')
    total = data.get('average_total_bitrate') or data.get('bitrate')
    duration = data.get('duration')
    fps = data.get('frame_rate')
    return {
        'file_size_mb': f'{size / 1_000_000:.2f}' if isinstance(size, (int, float)) and size >= 0 else '',
        'video_codec': data.get('video_codec') or '',
        'video_bitrate_mbps': f'{video_bitrate / 1_000_000:.3f}' if isinstance(video_bitrate, (int, float)) and video_bitrate > 0 else '',
        'total_bitrate_mbps': f'{total / 1_000_000:.3f}' if isinstance(total, (int, float)) and total > 0 else '',
        'duration_s': f'{duration:.3f}' if isinstance(duration, (int, float)) and duration > 0 else '',
        'fps': f'{fps:.3f}' if isinstance(fps, (int, float)) and fps > 0 else '',
    }


def _candidate_row(record: dict) -> dict:
    metadata = record.get('metadata') or {}
    tech = record.get('technical') or {}
    match = record.get('verification') or {}
    quality = record.get('quality') or {}
    resolution = record.get('image_resolution_hint')
    return {
        'mode': record.get('mode') or '',
        'url': record.get('url') or '',
        'status': record.get('status') or '',
        'title': metadata.get('title') or record.get('title') or '',
        'upload_date': metadata.get('upload_date') or 'niet gecontroleerd',
        'lens_publication_date': record.get('lens_publication_date') or '',
        'lens_image_resolution': f'{resolution[0]}x{resolution[1]}' if resolution else '',
        'video_resolution': f'{tech.get("width") or metadata.get("width") or "?"}x{tech.get("height") or metadata.get("height") or "?"}',
        **_technical_view(tech),
        'article_inspection': record.get('page_inspection') or record.get('fallback_page_inspection') or '',
        'embedded_urls': ' | '.join(record.get('embedded_video_urls') or record.get('fallback_embedded_urls') or []),
        'original_post': record.get('origin_article') or '',
        'overlay': quality.get('overlay',''),
        'comparison': quality.get('reason',''),
        'unconfirmed_seconds': ' / '.join(map(str,match.get('unconfirmed_seconds',[]))),
        'duplicate_of': record.get('duplicate_of',''),
        'match_coverage': match.get('coverage'),
        'incomplete_sampling': match.get('incomplete_sampling'),
        'refinement_frames': match.get('refinement_frames'),
        'detail_ratio': quality.get('detail_ratio'),
        'detail_ratio_1920': quality.get('detail_ratio_1920'),
        'quality_selection_reason': record.get('quality_selection_reason') or '',
        'error_category': record.get('error_category') or '',
        'error': record.get('error') or '',
        'download_log_dir': record.get('download_log_dir') or '',
        'download_attempts': json.dumps(record.get('download_attempt_details') or [], ensure_ascii=False),
    }


def write(out: Path, report: dict) -> None:
    out.mkdir(parents=True, exist_ok=True)
    (out / 'results.json').write_text(
        json.dumps(report, ensure_ascii=False, indent=2, default=str), encoding='utf-8')
    records = [_candidate_row(item) for item in report.get('candidates', [])]
    columns = list(records[0]) if records else list(_candidate_row({}))
    with (out / 'candidates.csv').open('w', newline='', encoding='utf-8-sig') as file:
        writer = csv.DictWriter(file, fieldnames=columns, extrasaction='ignore')
        writer.writeheader()
        writer.writerows(records)

    esc = lambda value: html.escape(str(value if value is not None else ''), quote=True)
    summary = report.get('outcome') or {}
    best = _technical_view(summary.get('technical'))
    warnings = report.get('warnings') or []
    warning_html = ('<ul>' + ''.join(f'<li>{esc(item)}</li>' for item in warnings) + '</ul>'
                    if warnings else '<p>Geen geregistreerde waarschuwingen.</p>')
    stages = report.get('phases') or {}
    stages_html = ''.join(f'<tr><td>{esc(name)}</td><td>{esc(seconds)}</td></tr>'
                          for name, seconds in stages.items())
    runtime = report.get('runtime') or {}
    runtime_html = ''.join(f'<tr><td>{esc(name)}</td><td>{esc(value)}</td></tr>'
                           for name, value in runtime.items())
    headings = [('mode','Zoekmodus'),('url','Bron'),('status','Status'),
                ('lens_publication_date','Lens-kaartdatum'),('upload_date','Uploaderdatum'),
                ('lens_image_resolution','Lens-afbeelding'),('video_resolution','Videobestand'),
                ('duration_s','Duur (s)'),('file_size_mb','MB'),('video_codec','Codec'),
                ('article_inspection','Pagina-inspectie'),('match_coverage','Matchdekking'),
                ('detail_ratio','Detail 850'),('detail_ratio_1920','Detail 1920'),
                ('unconfirmed_seconds','Onzeker (s)'),('duplicate_of','Gelijk aan poging'),('overlay','Overlay'),('comparison','Vergelijking'),('error_category','Foutcategorie'),('error','Diagnose'),
                ('download_log_dir','Logmap')]
    header = ''.join(f'<th>{esc(label)}</th>' for key, label in headings)
    rows = []
    for record in records:
        cells = []
        for key, _ in headings:
            value = record.get(key)
            if key == 'url' and value:
                cells.append(f'<td><a href="{esc(value)}" target="_blank" rel="noreferrer">{esc(value)}</a></td>')
            else:
                cells.append(f'<td>{esc(value)}</td>')
        rows.append('<tr>' + ''.join(cells) + '</tr>')
    details = []
    for record in records:
        raw = record.get('download_attempts') or '[]'
        if raw == '[]':
            continue
        try:
            entries = json.loads(raw)
        except json.JSONDecodeError:
            entries = []
        for attempt in entries:
            details.append('<tr>' + ''.join(f'<td>{esc(value)}</td>' for value in (
                record.get('url'), attempt.get('number'), attempt.get('category'),
                attempt.get('seconds'), attempt.get('cookies'), attempt.get('reason'),
                attempt.get('log'))) + '</tr>')
    details_header = ''.join('<th>' + esc(t) + '</th>' for t in (
        'URL', 'Poging', 'Categorie', 'Duur (s)', 'Cookies', 'Oorzaak', 'Uitvoerlog'))
    document = f'''<!doctype html><html lang="nl"><head><meta charset="utf-8">
    <title>Video Source Finder {esc(report.get('release'))}</title>
    <style>body{{font:14px system-ui,sans-serif;max-width:1650px;margin:2rem auto;padding:0 1rem;line-height:1.5}}
    table{{border-collapse:collapse;width:100%;font-size:12px}}td,th{{border-bottom:1px solid #ddd;padding:8px;text-align:left;word-break:break-word;vertical-align:top}}
    thead{{background:#f2f2f2}}h2{{margin-top:2rem}}.warning{{border-left:3px solid #999;padding-left:1rem}}
    .scroll{{overflow-x:auto}}code{{overflow-wrap:anywhere}}</style></head><body>
    <h1>Video Source Finder {esc(report.get('release'))}</h1>
    <p><b>Referentie:</b> {esc((report.get('reference') or {}).get('path'))}</p>
    <p><b>Eindstatus:</b> {esc(summary.get('status'))} · <b>Zoekstatus:</b> {esc(report.get('search_status'))}</p>
    <p><b>Actieve winnaar:</b> {esc(summary.get('file'))} · <b>Bron:</b> {esc(summary.get('url'))}</p>
    <p><b>Toelichting:</b> {esc(summary.get('reason'))}</p>
    <p><b>Geverifieerde kandidaat:</b> {esc(best['duration_s'])} s · {esc(best['file_size_mb'])} MB · {esc(best['video_codec'])}</p>
    <p><b>Downloadsucces:</b> {esc(report.get('downloads'))} · <b>Downloadpogingen:</b> {esc(report.get('download_attempts'))}
    · <b>Lens-frames geslaagd:</b> {esc(report.get('lens_frames_succeeded'))}
    · <b>Lens-frames mislukt:</b> {esc(report.get('lens_frames_failed'))}
    · <b>Lens-frames overgeslagen:</b> {esc(report.get('lens_frames_skipped'))}</p>
    <h2>Waarschuwingen en onvolledige zoekfasen</h2><div class="warning">{warning_html}</div>
    <h2>Duur per fase (seconden)</h2><table><tr><th>Fase</th><th>Seconden</th></tr>{stages_html}</table>
    <h2>Downloader-omgeving</h2><table><tr><th>Component</th><th>Versie</th></tr>{runtime_html}</table>
    <h2>Downloadpogingen en oorzaken</h2><div class="scroll"><table><tr>{details_header}</tr>{''.join(details)}</table></div>
    <p>De volledige per-poging uitvoer staat in de gerapporteerde lokale logmap. Getekende URL-tokens zijn daar afgeschermd.</p>
    <h2>Bronnen en videoverificatie</h2>
    <p>Een Lens-thumbnail is geen bewijs van dezelfde videobeelden. Publicatiedata zijn herkomstsignalen, geen bewijs van beeldkwaliteit.
    Een afgewezen kandidaat kan een niet-gevonden fragment bevatten; ononderzochte bronnen zijn geen bewezen negatieve resultaten.</p>
    <div class="scroll"><table><thead><tr>{header}</tr></thead><tbody>{''.join(rows)}</tbody></table></div>
    <p>Beeldkwaliteit is een voorzichtige beoordeling op uitgelijnde frameparen, geen bevestiging van oorspronkelijke native resolutie.</p>
    </body></html>'''
    (out / 'quality_report.html').write_text(document, encoding='utf-8')
