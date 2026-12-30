# Viral Scanner X Telegram

Editors compare recent video posts across selected Telegram channels and X accounts and choose clips for further processing.

## Language

**Source**

A configured Telegram channel or X account. A source may be reachable yet have no qualifying videos.

**Scan window**

The publication interval ending at the start of a scan. A video can be older than that interval by the time the scanner finishes measuring it.

**Video row**

One selectable attachment. Several rows may share the same post and views.
_Avoid_ counting rows as unique posts.

**Observation**

One source-specific item with a measurement time and any available view count. One X post supplies the observation for all its attachments.

**Post views**

The reach reported for the post. On X this does not establish how many people watched a particular attachment.
_Avoid_ video plays, unique viewers.

**Measured growth**

The hourly rate of additional views between two usable observations of the same item.

**Lifetime average**

The average hourly reach since publication at the time of measurement.

**Score**

A rounded percentile of views per hour among eligible observations in the selected scan. An asterisk identifies an estimated rate.
_Avoid_ probability of going viral, global rank.

**Channel score**

The relative rank within one source, available in Details. The reference group can be narrower than the full account.

**Provisional channel score**

A rank based on a broader comparison group or a neutral value when evidence is sparse.
_Avoid_ treating a provisional 50 as proof of typical performance.

**Retained result**

An older result carried forward when a source was skipped or could not be fully refreshed.
_Avoid_ new measurement.

**Thumbnail review**

A classification of the available preview. It may differ from the first frame and can hide a result without deleting it.

**Direct reverse search**

A search for a better version of a selected video, with a better version saved to the chosen folder. That folder may feed a downstream workflow.

**Reverse intake**

A Telegram workflow that searches for a better source before routing the chosen file through the inbox.

**Local inbox**

The receiving folder for local files and staged Telegram jobs. It is an input to processing.

**Destination**

The folder selected for a completed export. Delivery to a watched destination may trigger further work.
