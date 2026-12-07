import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
import gi
gi.require_version('Gtk','4.0')
gi.require_version('Adw','1')
from nmc_locations import station_rows
rows=station_rows([{'code':'abc12','city':'闵行'},{'code':'abc12','city':'重复'},{'code':'abc13','city':'闵行'},{'code':'bad!','city':'非法'},None,{'code':'abc14','city':'浦东'}])
assert len(rows)==3 and ('abc12','闵行') in rows and ('abc13','闵行') in rows
assert station_rows({'data':[]})==[]
print('NMC_LOCATION_ROWS_OK')
