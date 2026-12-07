# Liquid Glass Studio 3.0.0

First public 3.0 release for owner desktop acceptance. CI must pass before publication. Local-only agent CLI, MCP (standard and optional Lite), SDK, scoped grants, task aggregation, interactive cards, Codex/ZCode integrations and Hooks; weather, glass effects and Drop Hub folder reveal. About page now supports explicit installation and rollback through a one-shot helper. No network listener, remote bridge or new persistent service. 

## Install/update
For existing Git checkouts with the 2.9.3 About page: check stable release, stage and apply after closing settings, Drop Hub and agent hosts and disabling the extension. 3.0 adds the graphical install button for subsequent updates. For older installations, use the documented Git update once. Source archive includes install.sh; no automatic updates for archive installs. Log out and log back in before enabling the extension. SHA256SUMS verifies release asset integrity, not publisher signature.

## Validation and known limitations
CI covers JS/GJS logic, strict GSettings schemas, GTK widgets in Xvfb, isolated real session D-Bus, MCP official client, scoped hooks and integration configuration, temporary Git rollback and short resource benchmarks. No actual GNOME 50 Wayland desktop, physical GPU or hour-long power acceptance; no live Codex/ZCode/DSH host tests. DSH remains profile snippet/manual import, not fully automated. Rust native MCP not implemented; Lite Python/Gio is optional and remains above 10 MiB RSS. No background automatic update. Existing trusted checkout required for in-app Git update; no cryptographic publisher signature verification. Backup user data and verify on actual desktop before relying on the release. Keep previous version available for rollback.
