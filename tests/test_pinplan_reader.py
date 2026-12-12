import sqlite3
import sys
from tempfile import TemporaryDirectory
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'extension/island'))
from pinplan import recent

with TemporaryDirectory() as root:
    path = Path(root)/'notes.db'
    db = sqlite3.connect(path)
    db.execute('CREATE TABLE notes(title,kind,content,trashed_at,updated_at)')
    db.executemany('INSERT INTO notes VALUES(?,?,?,?,?)', [
        ('私人','note','deleted',1,3),
        ('任务','plan','{"items":[{"text":"done","done":true},{"text":"paper"}]}',None,2),
        ('正文','note','{"blocks":[{"runs":[{"text":"test"}]}]}',None,1)])
    db.commit()
    db.close()
    before = path.read_bytes()
    assert recent(path) == [['任务','☐ paper'],['正文','test']]
    assert path.read_bytes() == before
print('PINPLAN_READ_ONLY_OK')
