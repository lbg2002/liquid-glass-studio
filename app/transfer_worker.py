"""One short-lived sender per job. No GTK or desktop client."""
import dataclasses
import json
from pathlib import Path
import sys
import threading

sys.path.insert(0, str(Path(__file__).resolve().parent))
from localsend_client import LocalSendClient, LocalSendDevice
from transfer_service import BASE, settings


def main():
    request = json.loads(sys.stdin.readline())
    device = LocalSendDevice(**request['device'])
    cfg = settings()
    if cfg['mode'] == 'off' or device.protocol != 'https':
        raise ValueError('仅支持已开启的 HTTPS 流转')
    stop = threading.Event()
    def watch():
        # Avoid holding a buffered stdin lock during interpreter shutdown.
        import os
        os.read(0, 64)
        stop.set()
    threading.Thread(target=watch, daemon=True).start()
    def report(progress):
        print(json.dumps(dict(dataclasses.asdict(progress), peer=device.alias)), flush=True)
    client = LocalSendClient(alias=cfg['alias'], cache_dir=BASE)
    client.send_files(device, request['paths'], report, stop, request.get('pin'))


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        print(json.dumps(dict(phase='error', message=str(exc)[:180])), flush=True)
