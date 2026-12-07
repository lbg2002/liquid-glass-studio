"""Run with PYTHONPATH=sdk python3 sdk/examples/local_agent.py after granting display."""
from liquid_island import AgentSession
agent=AgentSession('xiaote')
print(agent.notify('小特已连接','通过本地 SDK 展示消息',ttl=15))
