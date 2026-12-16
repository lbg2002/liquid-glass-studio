import os
from pathlib import Path
import subprocess
import sys
import tempfile
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"sdk"))
from liquid_island.bridge_policy import BridgeGrantStore

with tempfile.TemporaryDirectory() as d:
    root=Path(d)/"liquid-shell"/"bridge-grants"/"v1"
    store=BridgeGrantStore(root)
    grant=store.issue_local("browser.chrome",["downloads.read"],confirmed=True)
    subprocess.run(["gjs","-m",str(ROOT/"tests/lb_grant_source_fixture.js"),
        str(ROOT/"integrations/native-host/grant_snapshot.py"),str(root),grant["profileRef"]],
        env=dict(os.environ,XDG_CONFIG_HOME=d),check=True,timeout=10)
