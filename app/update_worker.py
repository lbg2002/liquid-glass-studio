"""One-shot helper. The settings window can leave at any point after confirmation."""
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/'sdk'), str(ROOT/'app')]
from liquid_island.software_update import worker


def emit(event, data):
    try:
        os.write(1, (json.dumps([event, data]) + '\n').encode())
    except BrokenPipeError:
        pass  # The user closed Settings while the verified download was running.


if __name__ == '__main__':
    worker(sys.argv[1], sys.argv[2], sys.stdin.buffer, emit)
