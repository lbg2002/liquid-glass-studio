---
name: liquid-island
description: Operate a local Liquid Glass Studio island through liquid-ctl to display progress and notifications, read weather, inspect and change authorized appearance settings.
---
Run `liquid-ctl capabilities --json` and `liquid-ctl doctor --json` first. Use only the current command capabilities. Work in the user's local desktop session, never sudo or expose a remote port. For exact options use `liquid-ctl <command> --help` or repository docs/CLI.md.
 
Use notify for a short informational card; activity create/update/finish for ongoing tasks. Keep the returned management token private, pass through LIQUID_ACTIVITY_TOKEN, and do not log it. Use real progress only; no invented percentages. Keep TTL bounded and update at reasonable intervals (several seconds), not animation frames. Use config describe and dry-run before modifying settings; apply only changes the user requested. Do not change themes or system settings without approval. For weather read cached values and report missing data honestly. No ask/wait or executable card actions in 2.3. Do not claim local access from a cloud-only environment.
