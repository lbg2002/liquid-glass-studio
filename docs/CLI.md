# Agent CLI 2.4 (candidate)
All new commands print JSON on stdout; errors go to stderr and return nonzero (doctor returns its diagnostic report even if a check fails). Existing push/progress/timer/clear/share/status/hooks remain compatible. New commands require Python 3 + PyGObject (Ubuntu python3-gi); no new daemon or network listener. Use the desktop user's own session, no sudo.

## Discover
```sh
liquid-ctl capabilities --json
liquid-ctl doctor --json
liquid-ctl status --json
```
## Configure
```sh
liquid-ctl config list --json
liquid-ctl config describe island-weather-card-mode
liquid-ctl config set island-weather-card-mode hourly --dry-run
liquid-ctl config set island-weather-card-mode hourly
liquid-ctl config export island-backup.json
liquid-ctl config import island-backup.json --dry-run
liquid-ctl config import island-backup.json
liquid-ctl idle set signature --text '专注于创造' --color '#8EDBFF'
liquid-ctl idle set weather
liquid-ctl weather location '上海 闵行' --source auto
liquid-ctl theme list
liquid-ctl theme apply ultra-eco --dry-run
```
The export includes only agent-writable configuration; use the GUI for other settings. Batch changes validate the entire object before commit; dry run never writes. Export does not overwrite existing files. Theme apply uses trusted bundled presets and may alter other glass surfaces; explicit user approval recommended. The CLI does not grant OS-level privileges.

## Activities
```sh
liquid-ctl notify --app xiaote --title '论文整理完成' --body '发现3篇相关论文' --color '#8EDBFF' --ttl 15
liquid-ctl activity create xiaote:research --title '检索文献' --kind progress --progress 0.1 --ttl 120
# Store the returned token privately; set LIQUID_ACTIVITY_TOKEN to it (do not print it).
liquid-ctl activity update xiaote:research --progress 0.65 --subtitle '13 / 20'
liquid-ctl activity finish xiaote:research --title '整理完成'
liquid-ctl activity list --json
liquid-ctl activity clear xiaote:research
```
A create returns a random management token. Update, finish, clear require it via LIQUID_ACTIVITY_TOKEN or --token. Each ID is unique in managed namespace; updates retain unspecified fields, renew TTL and are silent. Max 32 managed active records, TTL 1–600 seconds, update minimum 250ms. Expiry/dismiss/disable clears records. Tokens are not included in list. Legacy external methods cannot overwrite/clear managed IDs. Same-user processes and legacy API are still trusted; this is not a hostile same-UID sandbox. Do not store tokens in logs, command history or remote prompts. No arbitrary markup, commands, file paths, or custom executable actions.

## Desktop controls
```sh
liquid-ctl weather current
liquid-ctl weather hourly
liquid-ctl weather weekly
liquid-ctl weather refresh
liquid-ctl island expand
liquid-ctl island collapse
liquid-ctl tool open weather
```
Weather reads cached data. Refresh acknowledges request submission, not successful retrieval. Missing forecasts return available:false. Expand uses existing shell actors without acquiring a modal grab; unavailable while locked or overview visible. Tool open requires corresponding enabled setting. For cloud agents a user-authorized local bridge is still required; no remote transport is included.

## Not implemented yet
Continuous multi-event streaming, per-agent policy UI, remote bridge, temporary theme preview, full media and drop controls. Do not advertise these as available.

The CI includes a real isolated session-bus round trip with the existing provider (not a mocked CLI), exercising creation, patch, token rejection, legacy namespace rejection, expiry, finish and clear. GNOME Shell rendering and actual desktop configuration are separate live acceptance tests.

## Interactive cards and questions (API 1.2)
```sh
liquid-ctl ask choice --app xiaote --title '如何整理文献？' --option 'pdf:下载 PDF' --option 'review:生成综述' --option 'save:保存链接' --timeout 120
liquid-ctl ask confirm --app xiaote --title '开始整理？' --timeout 60
liquid-ctl ask input --app xiaote --title '请输入关键词' --placeholder '研究方向' --timeout 120
liquid-ctl ask approve --app xiaote --title '确认操作请求' --body '将生成一份新的本地综述文件，不覆盖原文' --timeout 120
liquid-ctl card show --file skills/liquid-island/examples/research-card.json
# Store the returned token privately in LIQUID_ACTIVITY_TOKEN.
liquid-ctl watch xiaote:research-card --timeout 120 --json
```
ask waits by default, returns JSON status answered/denied/dismissed/timed_out/cancelled/unavailable; only explicit answered plus matching action is consent. --no-wait returns a token and ID for watch. watch is one-shot long-poll, no busy loop; returns pending on its own timeout without clearing activity. Replies are not broadcast or returned by list. Results retained in memory for 120 seconds, at most 128; do not reuse recent IDs. One waiter per active ID. Pending asks and interactive cards cannot be edited (cancel and create a new ID). All button actions are result IDs, not shell commands. Confirm/approve is informational user consent, never OS privilege or a substitute for a trusted approval broker. Do not request secrets through input. Cards use bounded text/metric/list/progress/button components; max 8 content rows, 3 buttons, 500-character reply; no HTML, CSS, script, arbitrary path, URI, or executable action. Passive cards can be patched using card update --file with the original token. Cards with buttons close on first action. Card schema and example are bundled under skills/liquid-island. GNOME 50 visual/keyboard acceptance remains necessary.

Retained replies are purged by a single next-expiry timer even when no client reads them. One-shot terminal results are not persisted. Reuse a unique ID for each interactive request; all managed IDs are reserved during the 120-second result window. This is a local protocol convenience, not a security boundary against malicious programs under the same UID.

## Local MCP and Python SDK (2.5 candidate)
See [AGENT-MCP.md](AGENT-MCP.md) for separate scoped local grants, `liquid-agent` and optional MCP installation. Direct desktop CLI remains unchanged and trusted; grant restrictions apply to the new SDK/MCP adapter, not arbitrary local terminal access.
