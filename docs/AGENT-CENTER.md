# Agent Center 2.6 candidate

Open Liquid Shell → 智能体. The native Adwaita page lists valid/expired grants, supports creating and explicitly replacing grants, editing scopes, revoking authorization and clearing local operation metadata. Refresh on page entry or with the refresh button; no new polling timer. CLI equivalents: liquid-agent status, liquid-agent clear-history, existing grant/list/revoke.

MCP servers hold a private process lease with an OS file lock. The status is a running local process, not proof of a connected remote model. Stale leases are removed when scanned. Direct Python SDK callers do not appear as running MCP processes. Expired/rotated/revoked grants continue to deny new calls; existing cards expire by TTL. The bounded journal retains up to 128 metadata events (40 shown in UI): timestamp, profile, fixed operation and outcome only. No arguments, tokens, messages, response text, or file content. Journal is best effort, not an immutable security audit. Clear-history deletes it; new calls can write new events. Same-UID processes remain trusted.

## Local or remote host boundary
Use existing local stdio MCP from a trusted host running in the desktop session. This candidate does NOT create a remote bridge, listen on a port, expose a cloud endpoint, configure SSH or pair ChatGPT Dots. A future remote bridge must authenticate a specific host, bind it to a revocable profile, limit request size/rate, avoid forwarding general shell/DBus, and be opt-in with user-visible connection status. Do not expose the session bus, grant files, or arbitrary shell to a cloud agent. See AGENT-MCP.md.

## Drop Hub
Path-backed items now have an additional folder-open button between open and remove. It calls the freedesktop FileManager1 ShowItems asynchronously, falls back to opening the parent directory when the service is unavailable, and never modifies the original file or selection. Text-only items have no folder button. For staged clipboard images the parent is the actual staging folder. Folder entries reveal the folder in its parent. Live file manager selection and GNOME/Wayland appearance remain manual acceptance checks.
