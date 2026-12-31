# Viral Scanner X Telegram 0.10.0

Windows source snapshot, 30 December 2026. The mobile app at repository root is separate. This folder does not contain a standalone installer. The launcher expects a separately installed Neutralino runtime, Node dependencies, local configuration and sibling services. See [Video Source Finder](../Video-Source-Finder/README.md) for reverse search. Shared Telegram modules, local translation and visual runtimes, operational records and user settings are excluded. Never commit sessions or source lists.

The public copy starts with an empty short-caption account set in resources/ui/topics.js. That rule needs a local selection to match. Keep local changes containing account names out of Git. See [migration coverage](docs/Parity.md) and [scoring](docs/Scoring.md).

This is the combined Windows desktop for Telegram and X. Keep changes in this directory. The two sibling installations are separate products. The common executable name alone cannot identify the correct one.

## Desktop interface update | 31 December 2026

The desktop interface updates navigation, table and grid controls, notices and shared styles. Existing mobile files and local source lists are outside this update.


## Original Published (0.10.0)

Choose Original Published and enter a public HTTPS post or drop one MP4 up to 1 GiB. With both, the file is the reference. The submitted URL must match to contribute a date. Only Start search launches the sibling Finder Python runtime and an isolated temporary Brave profile. Stop cancels this job. Leave the app open until it finishes. Clear resets the session view. No receiver, export, Qwen or personal profile is involved.

Google Lens receives selected frames. Text searches can send public titles and optional event context to Google. Use public, non-sensitive material only. Retrieval uses the Finder environment's public yt-dlp extractors without personal cookies. Inaccessible posts, private channels, albums, CAPTCHAs and unsupported sites can limit coverage. Try an MP4 if the link fails.

The optional review runs first. It searches for AI, CGI, simulations, staging and fact checks. Review the linked excerpts. Even first-person disclosures in matching posts may be quoted. The tool does not independently certify an event or perform forensic AI detection. A repost alone is neutral.

The date is the earliest dated match found within the search budget. Platform dates and X timestamps take precedence over estimates from search text. A post can predate an edit. Expand the source list to inspect partial matches and unconfirmed leads. Up to 12 images, 180 seconds of primary Lens collection, three earlier-date rounds and a 20-minute overall worker limit. Browser and download delays affect coverage.

Ownership: resources/index.html, resources/published.css and resources/published.js own the tab. resources/app.js routes the fixed command and guards app close. core/published.py receives bounded file chunks over stdin, supervises the Windows job and cleans temporary data. core/provenance.py owns public retrieval, Finder Lens and matching integration, evidence classification and dating. No operational configuration or database changes.

## + VK for iPhone (0.9.0)

1. Use the same Telegram account as the scanner. Create a dedicated private broadcast channel you own. No other people or discussion group. Post exactly `+VK START` as the channel. Keep it and copy its private message link. Only subsequent messages count.
2. In @BotFather use /newbot. Add this dedicated bot to that channel as administrator with Post Messages only. Keep the token secret. Never paste the token in the scanner, the channel, the script source or a shared Shortcut.
3. Copy the contents of [iphone/VK.js](iphone/VK.js) into a Scriptable script named VK on iPhone. Run it in Scriptable without input. Enter the token and marker link into the setup form. Run again without input to replace settings.
4. Create an Apple Shortcut named + VK. Enable Show in Share Sheet for URLs and Text. Add Scriptable Run Script, choose VK, pass Shortcut Input as the Parameter. Add Show Result with the script output. Share the post link, not a video file. Only a single unique direct X or Twitter post ID is accepted.
5. In Intake paste the same private marker link. Leave X queue delivery stopped. Start + VK manually. Verify one intended post in Telegram and the queue counters before starting delivery. Telegram acknowledgement does not confirm desktop delivery. Stop + VK to free the Telegram session for the normal scanner. The bot can continue collecting messages offline from the desktop.
6. Only start X queue when ready to deliver every pending Brave and + VK item through route 3. No automatic startup. Use a new dedicated channel if the current one is compromised. Stop collection and delivery before changing settings. Revoke a leaked token in BotFather.

### Mobile ownership

- iphone/VK.js owns the iOS Scriptable Keychain setup, share input parsing and Bot API HTTPS sendMessage. Telegram receives the selected numeric ID with the +VK prefix. Telegram channel posts are cloud messages. Other scripts in Scriptable may access its keychain.
- platforms/telegram/mobile.mjs owns the marker check and manual session reader. The shared connection enumerates dialogs to resolve the channel. Only the matching owned private channel is used for history. Only original plain +VK commands are accepted. Anyone able to post there can submit work. Channel privacy and ownership are rechecked per batch. First check on start, then every 30 seconds. On failure restart manually. %LOCALAPPDATA%/Viral Scanner X Telegram/mobile-intake.json stores the current marker link and last processed message ID. The ReadingList directory is the shared idempotent queue. Do not remove its receipts to replay a post.
- platforms/telegram/worker.mjs owns session exclusion and lifetime. resources/app.js and index.html own manual binding and delivery confirmation. The App Store app Scriptable and the user-created Apple Shortcut wrapper are required on iPhone.

## Brave reading list and bookmarks

Bookmark intake is off by default. In the Brave bookmark manager open the desired folder. Copy just the numeric id from the address bar into the empty bookmarkFolder string in your local brave-extension/bridge.js. Keep this value private and specific to that profile. Reload the existing unpacked extension at brave://extensions and allow bookmark access. Brave grants access across bookmarks. The bridge only processes new X post links created or moved directly into the selected folder. It never scans existing bookmarks, subfolders or missed events while disabled. Reordering and editing links do not trigger intake. Removing a bookmark does not cancel queued work. Start X queue delivery separately when ready for all pending items.

1. Use the synced desktop profile after mobile entries have appeared. The current Windows user registration is shared by Chrome and Brave. Register-Brave.ps1 owns that opt-in registration. Only register again after moving the installation with explicit permission. The native launcher uses the installed Node.js in Program Files.
2. Open brave://extensions, enable Developer mode, choose Load unpacked and select the brave-extension directory next to this README. Pin Viral Scanner Bridge and reload existing X tabs. A ! badge indicates a permissions or native host problem. Hover over the extension icon for details. Click it to sync again.
3. Existing entries are skipped at first setup. Use V while hovering over a video post or click + VK to select it explicitly, even if it is already listed. On mobile add a new public X post link to the synced reading list. Use the original post for quoted videos. All direct video attachments in a post are selected. Thumbnails, unrelated links and short redirect URLs are ignored.
4. Open Intake in the combined desktop. Check route 3 in Manage folders. Start X queue delivery and confirm the exact destination only when ready for downstream processing. Stop waits for the current operation. No automatic startup. Removing a reading list entry does not cancel queued work.
5. The extension stores seen and pending post IDs locally. It checks additions, startup and once per minute while Brave runs. The native host writes only IDs to %LOCALAPPDATA%\Viral Scanner X Telegram\ReadingList. Listening indicates a running scanner receiver, not proof of browser connectivity. Review held jobs against the shared delivery receipts before any retry. No automatic deletion or read status changes.

### Bridge ownership

- brave-extension/manifest.json defines the extension identity and permissions. timeline.js owns trusted X page actions. bridge.js filters synced URLs and sends IDs to the allowlisted native host.
- platforms/brave/host.json, host.cmd and host.mjs own the Windows native message boundary. queue.mjs defines the local directory and ID format. intake.mjs owns status lookup, retry, per-attachment progress and route 3 delivery through shared.mjs. The existing export profile may remux compatible streams. The existing delivery owner guards duplicate and uncertain transfers.
- To disconnect, stop Brave intake and disable the extension. The registration is the current user's Software\Google\Chrome\NativeMessagingHosts\nl.videokings.scanner key. Removing the extension resets its local baseline and unsent queue. It does not erase the scanner queue.

## Desktop workflow

Open [START-VIRAL-SCANNER.cmd](START-VIRAL-SCANNER.cmd) when authorized. It selects this directory and runs the local executable in directory mode. Node.js must be on PATH. The manual intake bindings require Node module hooks. Keep the existing Node 24 installation and sibling Telegram runtime available.

- **Dashboard** shows only fresh results of the latest run, initially ordered by views per hour. An asterisk on Score means the rate is an estimate. See Details for the separate channel score. Start scan selects the configured providers via its arrow. Telegram supports 24 or 48 hours and X uses 24 hours. Refresh reads local data. No background scan refreshes the rates. Remote preview images may load when displayed.
- **Filters → Edit keywords** and **Settings → Keywords** open the same editor. Save one phrase per line, then check entries under My keywords. Any selected phrase or topic can match. Matching uses normalized original and English captions locally. Custom keywords do not issue provider searches, change scores or edit built-in topics. Use column headings to reverse order. Drag a metric heading to reorder and use its edge to resize. Save layout changes in Settings. Right-click a row or press Shift + F10 for Details, exports and reverse search.
- **Current** includes previous results retained after skipped or incomplete scans. **Archive** shows the selected run without retained rows. Earlier non-empty snapshots appear after replacement. The list excludes runs older than 30 days. Expiry runs on replacement.
- **Settings** manages accounts, private channel selection, captions, local filters, appearance and default destination. The Telegram session stays with its original owner. Translation sends eligible public captions to Google when requested or enabled for scans.
- **Intake → Manage folders** shows the actual paths and lets you select dedicated existing directories. A local inbox and a delivery destination must be separate. Additional destinations are manual export choices. Changing a setting does not move earlier files.
- **Diagnostics** reports local resources, counts and coverage. Local presence cannot establish an active session, successful publication or provider availability.

## Reverse search from a video

1. Open **Intake → Manage folders** and check **Reverse search results**. A numbered VideOps destination can trigger real processing. For a separate local result, choose a dedicated output folder outside the inbox and other managed folders.
2. Finish active work and stop Telegram intake, + VK and X queue delivery. Right-click a video and choose **Reverse video search…**. Check the destination in the confirmation. The search can share frames with Google Lens and the reference video with Qwen.
3. Check the result dialog. **Saved locally** identifies the exported file. **No new file was saved** means there was no export. Hits and verified candidates are search counts. Neither establishes delivery or publication.

Direct search exports only a distinct, better candidate. It never substitutes the reference when the search is inconclusive. The Telegram Reverse group has its own fallback policy. If the destination or its route changes while searching, delivery stops. Check the folder again before retrying.

[Video Source Finder](../Video-Source-Finder/README.md#combined-scanner-integration) owns the search. The combined scanner owns confirmation and final export. The temporary search report is removed with the job folder.

## Code map

| Change | Entry points and responsibility |
| --- | --- |
| Startup and native permissions | [Launcher](START-VIRAL-SCANNER.cmd), [Neutralino configuration](neutralino.config.json), [markup and About](resources/index.html). The bundled client is under resources/js. |
| Presentation and actions | [app.js](resources/app.js) owns navigation, process requests, row actions, history, folder editing, selection and sorting. [styles.css](resources/styles.css) layers on [tokens](resources/ui/tokens.css) and [components](resources/ui/components.css). [Icons](resources/ui/icons.js) owns the inline symbols. |
| Scan coordination | [worker.mjs](platforms/telegram/worker.mjs) handles both platforms despite its directory. It reads a request on stdin, emits structured events, handles locks, merges partial results, saves snapshots and dispatches explicit actions. |
| Telegram source | [scan.mjs](platforms/telegram/scan.mjs) reads channels, checkpoints and captions. [media.mjs](platforms/telegram/media.mjs) owns media handling. [shared.mjs](platforms/telegram/shared.mjs) bridges the existing session and services. |
| X source | [scan.mjs](platforms/x/scan.mjs) handles account media pages, limits, time boundaries and attachment identity. [download.mjs](platforms/x/download.mjs) handles the selected MP4 asset. |
| Scores and filtering | [scoring.mjs](core/scoring.mjs) owns rank and velocity. [topics.js](resources/ui/topics.js) owns multilingual rules and X grouping. App rendering applies local filters and chooses a visible representative. |
| Preview review | [visual.mjs](core/visual.mjs) manages the V6 cache and Python process. [visual.py](core/visual.py) handles preview decoding and CPU classification. Missing and uncertain results remain visible. |
| Captions and downloads | [shared.mjs](platforms/telegram/shared.mjs) handles cached titles, translation batches, Save as, verified delivery, reverse search and receiver startup. The local translation-runtime supplies translation dependencies. |
| Intake | [intake-bindings.mjs](platforms/telegram/intake-bindings.mjs) scopes module resolution to manual receiver processes. [receiver-paths.mjs](platforms/telegram/receiver-paths.mjs) supplies this installation's paths while preserving the original contract and job checks. |
| Configuration and persistence | [sources.mjs](core/sources.mjs) validates and revision-checks settings. [state-io.mjs](core/state-io.mjs) owns atomic writes. Use the owning UI or worker, never edit runtime records as a shortcut. |

## Storage and service boundaries

- **config/sources.json** holds installation choices, channel identifiers, keywords, paths, layout and revision. It sits outside the served resources. Treat private channel IDs and paths as private.
- **data/current.json** holds the latest snapshot. **data/run-*.json.gz** holds prior snapshots. **data/feedback.json**, **data/title-translations.json** and **data/visual-labels.json** are separate stores. Never include these records in documentation or commits.
- **Viral-Scanner-Telegram** supplies the session, original receiver contracts and journals, video export tools and visual runtime. **Viral-Scanner-X-Test** supplies compatible cache entries when available. Do not copy session files or edit either installation. See [the ownership decision](docs/adr/0001-shared-telegram.md).
- **Direct Reverse** uses Video Source Finder and can send frames to Google Lens and the clip to Qwen after confirmation. It writes a better match to the displayed Reverse folder. Reverse can share one numbered VideOps route. When it does, the app uses the verified delivery workflow and the destination may start processing. Check the displayed folder before confirmation. No better match can mean no file. **Telegram Reverse** stages the selected source through the local inbox and the numbered job route. A search failure can leave the original as the selected source. Do not assume both workflows write the same file.
- **VideOps** owns downstream work. Starting a receiver or delivering to a watched folder can process real media. Never infer authorization from a path, a previous session or this guide.
