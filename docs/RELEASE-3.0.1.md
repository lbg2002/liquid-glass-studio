# Liquid Glass Studio 3.0.1

- Automatic chat lifecycle Hooks are paused for legacy registrations; opt in explicitly or uninstall only the managed groups. Model-initiated MCP operations unchanged.
- Clarify choice option JSON schema and error codes, test Chinese three-option MCP interaction end to end with an isolated D-Bus fixture and simulated click, avoid reparenting live native card action containers.
- Fix NMC future time-slot extraction using publication date, explicit day labels, duplicate blocks, and station check; preserve actual three-hour intervals and weather source labels. Do not use observation history as future forecast.
- System Python CLI entrypoints, stale runtime API detection, and GNOME surface lifecycle/ScrollView guards.
- Wind speed unit and hourly diagnostic fields.

Update from 3.0.0 using About. Close ZCode/Codex/DSH and Drop Hub before applying; log out and log in, then enable extension. For updated Skill text, use agent integration repair while the host is closed. Existing authorization and MCP configuration are preserved. Do not re-enable automatic Hooks unless desired.

CI verification is isolated, not live GNOME 50 Wayland desktop acceptance. Owner reported notify/progress/weather/view succeeded after relogin; real native choice interaction and live station hourly retrieval need retest after update. NMC may serve stale/unavailable pages; no invented forecasts. Rust and automatic DSH profile adaptation remain deferred.
