"""Optional MCP stdio adapter. No network transport, no generic command tool."""
from .client import AgentSession
def build_server(session):
    from mcp.server.fastmcp import FastMCP
    mcp=FastMCP('Liquid Island')
    @mcp.tool()
    def capabilities() -> dict:
        """Discover granted local capabilities and limits."""
        return session.capabilities()
    @mcp.tool()
    def weather(period: str='current') -> dict:
        """Read cached weather: current, hourly or weekly."""
        return session.weather(period)
    @mcp.tool()
    def refresh_weather() -> dict:
        """Request asynchronous weather refresh."""
        return session.refresh_weather()
    @mcp.tool()
    def notify(title: str, body: str='', ttl: int=15) -> dict:
        """Display a direct local island notification, not a system notification."""
        return session.notify(title,body,ttl)
    @mcp.tool()
    def activity_create(title: str, progress: float|None=None, ttl: int=120) -> dict:
        """Display a task; omit progress if unknown. Returns an opaque session handle."""
        return session.activity(title,progress,ttl)
    @mcp.tool()
    def activity_update(handle: str, progress: float|None=None, subtitle: str='', ttl: int=120) -> dict:
        """Update your own task, without a new banner. Omit progress to keep the previous value."""
        return session.update(handle,progress,subtitle,ttl)
    @mcp.tool()
    def activity_finish(handle: str, title: str) -> dict:
        """Finish your own progress activity."""
        return session.finish(handle,title)
    @mcp.tool()
    def card_show(title: str, components: list[dict], body: str='', color: str='#8EDBFF', ttl: int=120) -> dict:
        """Show bounded text, metric, list, checklist, progress and optional button components. Buttons require interact scope."""
        return session.card(title,components,body,color,ttl)
    @mcp.tool()
    def ask(title: str, mode: str='confirm', body: str='', options: list[dict]|None=None, placeholder: str='', ttl: int=120) -> dict:
        """Request confirm/choice/multi/form/input/approve; for choice, multi (several selections) or form (short non-secret fields) pass 2–3 objects {"id":"code","label":"编写代码"} in options. Return handle to result, wait_seconds 0–5; never choose for user. Never request secrets."""
        return session.ask(title,mode,body,options,placeholder,ttl)
    @mcp.tool()
    def result(handle: str, wait_seconds: float=0) -> dict:
        """Read a one-shot answer; wait up to five seconds. Pending/denied/timeout is not consent."""
        return session.result(handle,wait_seconds)
    @mcp.tool()
    def clear(handle: str) -> dict:
        """Clear only a card/activity created in this session."""
        return session.clear(handle)
    @mcp.tool()
    def config_get(key: str) -> dict:
        """Read an allowlisted appearance setting."""
        return session.config_get(key)
    @mcp.tool()
    def config_set(key: str, value: str|bool|int|float, dry_run: bool=True) -> dict:
        """Validate or change an allowlisted setting. Defaults to dry run; only apply user-requested changes."""
        return session.config_set(key,value,dry_run)
    @mcp.tool()
    def island_view(mode: str) -> dict:
        """Expand or collapse the local island; requires view scope."""
        return session.view(mode)
    return mcp

def serve(profile):
    session=AgentSession(profile)
    with session.monitor.session(profile,session.generation):
        try:build_server(session).run(transport='stdio')
        finally:session.close()
