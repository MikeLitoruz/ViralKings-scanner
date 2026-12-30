# How the scanner calculates scores

The implementation lives in [core/scoring.mjs](../core/scoring.mjs). See the [glossary](../CONTEXT.md) and [decision on scoring units](adr/0002-scoring-unit.md).

## Dashboard popularity from 0.7.0

Dashboard answers one question. Which posts attracted the most views per hour at the last scan? It orders fresh observations by unrounded rate, highest first. Score sorting uses the same rate so that rounding cannot reorder close results. The screen does not poll providers between manual scans.

- Use the change in views divided by elapsed hours for the same item measured at least 60 seconds apart with non-decreasing counts. This rate is an interval average, not necessarily the last 60 minutes. A valid measurement does not need five peers for Dashboard. New scans store it independently of the channel ranking.
- If unavailable, use post views divided by age in hours with a one-minute minimum denominator. An asterisk indicates this estimate. It can overstate early momentum and cannot show a recent slowdown. Older snapshots can only reuse a growth rate that was saved. No retrospective raw readings are invented.
- Rank all eligible fresh observations across the platforms scanned, once per X post or Telegram physical item within its source. Before any display filters, calculate 100 times (count below + half the count tied) divided by the total, rounded to the nearest integer. Zero rate gets zero. A missing rate gets a dash. Multiple attachments can share one post rate. Several top posts may round to 100. For exact order compare Views/h.
- Neither an account baseline nor keywords raise Dashboard popularity. A high score is relative to that run and can change when the source mix changes. Telegram and X count reach differently. X figures refer to post views.
- Dashboard clears when a scan starts. Only fresh rows from the latest run qualify. Current also exposes retained rows with no current rate or popularity. Archive uses the chosen run's fresh observations. If every selected source fails, the worker preserves prior rows as retained, archives the previous non-empty snapshot and publishes an empty fresh set. A launch or storage error before a snapshot is saved is not a completed run.

The [ranking decision](adr/0003-current-popularity.md) explains why the original comparison survives separately.

## Channel score in Details

The following steps describe the original per-source calculation only.

1. Identify the platform and account. Use the X post ID or Telegram physical video key within that source. Keep one observation per key. A current observation replaces its prior entry after the growth calculation.
2. Calculate age in hours at measurement time. When age is positive and views are known, the lifetime rate is views divided by the greater of age and one minute expressed in hours. Missing views stay unknown. Zero views are valid.
3. Prefer a valid supplied growth rate when present. Otherwise calculate the difference in views divided by elapsed hours if both observations have valid times, at least 60 seconds separate them and views did not decline. Equal counts give zero growth. A reset or very short gap cannot establish growth.
4. Choose the age band using the first upper bound strictly above the age. Boundaries in hours are 1, 3, 6, 12, 24, 48 and 168, followed by an open-ended band. Exactly three hours belongs to the three-to-six-hour band.
5. Use the same age band if it contains at least five valid averages. Otherwise broaden to the entire source pool and mark the result provisional. Use measured growth only when the item and at least five observations in the chosen pool have growth. Otherwise use lifetime averages. This rate belongs to the channel comparison. Dashboard can use a different rate.
6. Count eligible observations, including the item itself. Score equals 100 times (number below + half the number tied) divided by the reference count, rounded to the nearest integer with halves rounded up. Fewer than five eligible observations give 50 with an asterisk. Missing velocity gives no score. The asterisk denotes provisional status, not the method.
7. Display sorting, keyword filtering, feedback, visual review and X media grouping happen after scoring. Sorting uses unrounded values. Details shows the method and sample size. An older retained row may keep its historical channel score in Details.

## Channel score interpretation and limitations

A score of 90 means roughly a top-tenth rate for that source and comparison group. It says nothing about total reach across sources. Two videos can have a similar score despite different view counts. A fresh post can use its lifetime rate while another uses growth. Even the fastest item in a five-item group scores 90 without ties.

The comparison pool is not necessarily the visible list or exactly the scan window. [Telegram](../platforms/telegram/scan.mjs) passes prior non-stale rows published inside the selected window. [X](../platforms/x/scan.mjs) passes the entire previous X snapshot, including entries outside the new window. Prior-only entries may contribute averages using their previous age. Stale rows cannot supply growth. The archive is not a rolling training set. When a platform fails or is skipped, the worker can retain its previous snapshot. Check freshness separately from the score.

This difference between X and Telegram matters for small groups and accounts that fail repeatedly. Aligning the two pools would change scores. Preserve the current behavior until a scoring change is explicitly chosen.

## Historical channel score audit of the saved 29 December 2026 run at 07:50

This audit predates Dashboard popularity. Its counts apply only to the per-source scores.

| Evidence | X | Telegram |
| --- | ---: | ---: |
| Rows in snapshot | 4,979 | 568 |
| Retained rows excluded from audit | 565 | 0 |
| Fresh observations after grouping | 4,322 | 568 |
| Non-provisional ranks reproduced | 3,838 | 516 |
| Provisional ranks reproduced from averages | 79 | 10 |
| Neutral scores verified | 114 | 6 |
| Scores without enough evidence for complete replay | 290 | 36 |
| Missing score | 1 | 0 |

All 4,563 checked scores agreed with the independent calculation. The check used the recorded views and millisecond timestamps for averages, and stored velocities for growth ranks. All 944 available lifetime rates matched. No conflicting scores were found across fresh attachments of the same X post. Of the 326 scores outside the replay, 22 non-provisional X scores had a larger recorded comparison group than could be reconstructed. The other 304 were provisional.

This checks arithmetic and consistency, not provider accuracy. There was no preceding archived snapshot for this run, so measured growth could not be independently recomputed from both raw readings. For a future audit use consecutive authorized snapshots, include prior-only peers, compare raw timestamps before rounding, and report observations separately from displayed rows. Never rewrite saved scores during an audit.
