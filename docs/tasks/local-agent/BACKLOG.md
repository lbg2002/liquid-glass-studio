# Backlog
- CORE-01/02: Rust direct D-Bus/MCP (pending, compare against direct Gio baseline)
- CORE-05: in-process Gio transport (implemented)
- CORE-06: 0–168h / until revoked (implemented)
- INT-01/03/04/06/08/09/10: default paths, managed skills, Codex/ZCode MCP, conflict-safe uninstall (candidate)
- INT-05: DSH Skill + profile snippet; automatic profile registration blocked pending real version verification
- INT-07/11/12: host-side handshake, version probes, custom paths (pending)
- CORE-08: real performance measurement pending.

- INT runtime setup: explicit managed venv and UI/CLI (candidate).
- CORE latency: v2.7 direct Gio P95 6.771 ms vs CLI 78.687 ms (isolated CI); v2.8 parser reuse and active handle accounting.
- Rust implementation not selected as default; compare only if measurable improvement. DSH actual profile automation and true host verification pending.
