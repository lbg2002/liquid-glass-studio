"""On-demand, read-only adapter for PinPlan Notes."""
import json
import sqlite3
import sys
from contextlib import closing
from pathlib import Path


def preview(kind, content):
    try:
        data = json.loads(content)
        if kind == 'plan':
            tasks = [i for i in data['items'] if i.get('text') and not i.get('done')]
            return ' · '.join('☐ ' + i['text'] for i in tasks[:3]) or '暂无待办'
        return ' '.join(''.join(r['text'] for r in b.get('runs', [])) for b in data['blocks'])
    except (TypeError, AttributeError, KeyError, ValueError, RecursionError):
        return '在轻笺中查看' if content.startswith('{') else content


def recent(path):
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro', uri=True, timeout=0.2)) as db:
        db.execute('PRAGMA query_only=ON')
        rows = db.execute("""SELECT substr(title,1,60), kind, substr(content,1,65536)
                             FROM notes WHERE trashed_at IS NULL ORDER BY updated_at DESC LIMIT 4""")
        return [[title or ('计划' if kind == 'plan' else '便签'),
                 ' '.join(preview(kind, body).split())[:100]] for title, kind, body in rows]


if __name__ == '__main__':
    try:
        print(json.dumps(recent(Path(sys.argv[1]))))
    except (sqlite3.Error, ValueError):
        sys.exit(1)
