"""Create a fresh unpacked browser extension; no browser config writes."""
import argparse
from pathlib import Path
import shutil

ROOT=Path(__file__).resolve().parent
CHANNELS=("chrome","chromium","edge","firefox")
FILES=("shared/downloads.mjs","shared/nativePort.mjs","chromium/events.mjs","chromium/worker.mjs","chromium/options.html","chromium/options.css","chromium/options.mjs")
def build(channel,destination):
    if channel not in CHANNELS:raise ValueError("Unknown browser")
    target=Path(destination)
    target.mkdir(mode=0o700,parents=False,exist_ok=False)
    manifest=ROOT/("firefox/manifest.json" if channel=="firefox" else "manifest.json")
    shutil.copyfile(manifest,target/"manifest.json")
    for name in FILES:
        out=target/name;out.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(ROOT/name,out)
    return target
if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("channel",choices=CHANNELS);p.add_argument("destination",type=Path)
    a=p.parse_args();build(a.channel,a.destination)
