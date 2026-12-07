# Local integration (candidate)
Open Liquid Shell → 智能体 → 本地智能体集成. Choose one-click configuration, review the paths, confirm, then explicitly grant scopes in the existing form. No automatic network dependency install or authorization. Restart host after changes. Owner CLI:
```sh
liquid-agent integration list
liquid-agent integration plan codex
liquid-agent integration install codex
liquid-agent integration uninstall codex
liquid-agent grant codex --scope display --scope interact --scope weather.read --hours 0
```
0 = until revoked; 1–168 hours supported. Revoke as before. Use zcode/dsh IDs for other hosts. Install does not replace grants. Uninstall leaves grants unchanged; revoke separately. Only default documented user paths supported; custom homes require manual integration. Codex uses ~/.agents/skills and a managed TOML block in ~/.codex/config.toml. ZCode uses ~/.zcode/skills and ~/.zcode/cli/config.json (mcp.servers); if native entry would shadow shared ~/.agents/mcp.json, setup refuses. DSH uses ~/.dsh/skills and a YAML snippet for the actual profile manager; no automatic modification of profile patch. For MCP environment, from repository root:
```sh
/usr/bin/python3 -m venv --system-site-packages ~/.local/share/liquid-shell/mcp-venv
~/.local/share/liquid-shell/mcp-venv/bin/pip install -r sdk/requirements-mcp.txt
```
Existing venv without Gio uses compatible subprocess transport. Recreate or configure it for system site packages explicitly; no automatic changes to existing environments. Direct Gio uses one process with the original CLI validation, no extra CLI process per tool. No Rust binary yet. Backups in private grant directory can contain existing configuration secrets; never share them. Managed changes are rolled back on ordinary exceptions, not guaranteed atomic across crashes. On conflict, stop and review manually. Config editing should be done with host closed to avoid concurrent writes. No arbitrary shell or network access.
Sources: https://zcode.z.ai/cn/docs/skill ; https://zcode.z.ai/cn/docs/mcp-services ; https://developers.openai.com/api/reference/cli ; https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/mcp/mcp-client/README.md

After granting the selected profile, click 测试 or run `liquid-agent integration test codex` (or zcode/dsh). This starts a temporary local stdio MCP process, negotiates the protocol and reads capabilities; it does not send notifications, run the host, or verify actual host configuration loading. The test runs only on demand. `tests/bench_local_transport.py` records median/P95 against an isolated D-Bus fixture, not live GNOME or idle power measurements. Custom CODEX_HOME/DSH_HOME are rejected rather than silently modifying default paths.

## 2.8 candidate
Settings → 智能体 → 安装环境 or `liquid-agent integration runtime-install` explicitly creates a separate `~/.local/share/liquid-shell/mcp-runtime-v1` venv with system Gio and pinned MCP dependencies. It downloads wheels only after explicit invocation. No sudo; an existing legacy venv is unchanged. `runtime-status` is a cheap file check, not a live health check. On failure the newly created runtime is removed; existing incomplete directories are refused. After install, upgrade managed integrations to switch their command; test then verifies the registered command. ZCode CLI now declares `type: stdio` and refuses explicit `features.mcp: false`. Existing integrations are upgraded using the old manifest. DSH remains snippet-only; see upstream manager README. Source: https://github.com/zai-org/ZCode/blob/main/apps/zcode-cli/docs/usage/07-mcp.md . SDK separates 8 active from 32 total retained handles and caches CLI parser definitions per worker. No timer or service added.

Repeated adjacent successful progress updates and pending result reads are coalesced over a five-second metadata journal window, not via a timer. Denials remain recorded; terminal results are not subject to the five-second coalescing. `bench_mcp_resources.py` measures actual MCP process RSS and idle CPU over five seconds, verifies process exit on stdio close; it is not a whole-system power measurement. The previous P95 was 6.771 ms for direct transport vs 78.687 ms for subprocess transport in the v2.7 CI fixture (20 requests each).

2.9.2: explicit `liquid-agent integration install codex --mode lite` selects system Python and serve-lite. Existing profiles preserve their mode on repair; switch back with --mode standard. Lite self-test uses bounded standard library stdio negotiation, no MCP SDK install. DSH still generates a snippet rather than modifying the active profile. Host-specific acceptance pending.
