# Video Source Finder 3.3.0

Filtered Windows sources, 30 December 2026. The standalone entry point is run.cmd. Review run.ps1 before launching. It can install dependencies and start a real media search. Use Windows, PowerShell 7, Python 3.11 or newer, Brave, FFmpeg and FFprobe. Python packages are listed in requirements.txt. The extension route requires a separate local Node and Playwright MCP installation under finder-extension and local browser setup. Binaries and credentials are excluded.

Search may share frames with Google Lens. Optional Qwen processing can send the reference clip. Use only material authorized for those services. Keep browser profiles, authentication, logs, results and media outside Git.

## Combined scanner integration

Video Source Finder 3.3.0 can run independently. For a selected X or Telegram video, follow the [combined desktop instructions](../desktop-x-telegram/README.md#reverse-search-from-a-video). For Telegram group intake, use the original receiver documentation (separate installation). These paths have different fallback rules.

- The combined app prepares a local reference in `platforms/telegram/shared.mjs`. Its shared adapter in `../Viral-Scanner-Telegram/telegram-source-search.mjs` calls `main.py` with a separate output directory, a 180-second search budget, a visible browser, Telegram integration and Qwen. The search budget excludes some preparation and export work.
- Finder writes `results.json` in the job directory. The adapter checks the reference path and evaluates the returned choices. A `LIKELY_BETTER` decision alone does not establish that a file was delivered.
- For direct searches the combined app checks the confirmed folder and route again, exports a distinct better candidate and removes its temporary work directory. Check the scanner result dialog for the final file path. Finder does not publish to VideOps.
- If the scanner cannot find Finder, check Diagnostics and the configured Finder folder. If a candidate appears without a saved file, check the selection outcome and destination before repeating an external search.

Reviewed against the local callers on 30 December 2026. No new search, media processing or delivery was performed. Earlier test observations below retain their original scope.

## Release notes | 2026-12-30

The standalone Qwen stage now accepts an omitted `--seconds` option and waits for completion. Explicit time limits must be positive. Lens retains its 300-second default. No search was run during this update.
