
# 2.5 Local agent ecosystem (candidate)

The MCP adapter starts only when a trusted local host launches it over stdio. It uses the existing local CLI and session D-Bus; it opens no TCP/HTTP listener and adds no daemon. The optional official MCP Python SDK is pinned to 1.29.1 (v1 maintenance API for compatibility). No installation downloads occur in install.sh.

## Install and grant (desktop owner, not the agent)
Run in the actual logged-in GNOME user's terminal, from the repository root:
```bash
./install.sh
/usr/bin/python3 -m venv ~/.local/share/liquid-shell/mcp-venv
~/.local/share/liquid-shell/mcp-venv/bin/pip install -r sdk/requirements-mcp.txt
liquid-agent grant xiaote --scope display --scope interact --scope weather.read --hours 8
liquid-agent list
```
A grant expires after 1–24 hours; replacing a grant rotates its generation, invalidating running sessions. To revoke:
```bash
liquid-agent revoke xiaote
```
Grants are private owner-managed JSON files under XDG_CONFIG_HOME/liquid-shell/agent-grants (default ~/.config). No grant/revoke tools are exposed to MCP. The host, not the model, selects the profile at launch. An unauthorized or expired profile cannot start a server. All operations recheck scope and grant generation. Read results are checked again after waiting; a write already dispatched cannot be undone by revocation. Existing displayed cards may remain until their bounded TTL (max 120 seconds); revoke does not forcibly remove them. There is no cross-process security boundary against malicious same-UID programs or agents with unrestricted shell access. Do not give a remote model arbitrary execution.

## Example MCP host configuration
Replace /home/YOU with actual absolute home path; the installed liquid-agent symlink resolves the checkout.
```json
{
  "mcpServers": {
    "liquid-island": {
      "command": "/home/YOU/.local/share/liquid-shell/mcp-venv/bin/python",
      "args": ["/home/YOU/.local/bin/liquid-agent", "serve", "--profile", "xiaote"]
    }
  }
}
```
Use a host that supports local stdio MCP, running as the same logged-in desktop user with its session bus. Host configuration format varies. Cloud-only Dots/ChatGPT or web clients cannot launch this local process just by installing this repository. No cloud relay or SSH service is included; a separate trusted local host/bridge and user authorization are necessary. No remote HTTP endpoint is provided.

## Scope table
- display: notify, create/update/finish progress, passive cards, own handles.
- interact: ask, read own replies; cards with buttons require both display and interact.
- weather.read: cached current/hourly/weekly weather.
- weather.refresh: request refresh.
- config.read: read narrow allowlist of appearance settings.
- config.write: set allowlisted appearance settings; dry run by default.
- view: expand/collapse.

No arbitrary file reading, shell execution, generic GSettings, themes, global notification listing, or system actions are exposed. Each session owns opaque handles; D-Bus tokens stay internal. Limit 8 active/retained handles and 2 mutations/sec per process; TTL <=120 seconds. Result calls wait <=5 seconds and never interpret pending as agreement. A new server session cannot recover old handles; existing cards expire. Profile rate limits are per process, not global. User must trust the local host to enforce profile boundaries.

## Python SDK
No third-party SDK dependency for direct usage; PYTHONPATH=sdk python3 sdk/examples/local_agent.py.
```python
from liquid_island import AgentSession
a=AgentSession("xiaote")
handle=a.ask("是否开始整理？",ttl=60)["handle"]
print(a.result(handle,wait_seconds=5))
```
The Python SDK and MCP use identical scopes and transport. The backend uses the existing system Python/CLI with validated args and subprocess timeouts; no shell. Tokens are passed privately via child environment; same-UID inspection is possible. Payload text may be visible in process arguments. Never send secrets. For progress update, wait at least 500 ms between mutations; use seconds rather than animation frames.

## Validation
CI tests policy, private file modes, expiry/revoke/rotation, handle ownership, refusal of ungranted settings, rate limiting, actual MCP stdio handshake and tools/call via isolated D-Bus fixture. Live GNOME rendering, host-specific setup, desktop focus and power remain separate manual acceptance checks. No formal release until desktop verification.

2.6: graphical grant management and process status are available in the native settings app; see [AGENT-CENTER.md](AGENT-CENTER.md). No remote endpoint is included.

2.7 candidate: see [LOCAL-INTEGRATION.md](LOCAL-INTEGRATION.md). Local-only direction; optional direct Gio transport and 0–168 hour grants (0 until revoked). Existing Python SDK/CLI remain supported.
