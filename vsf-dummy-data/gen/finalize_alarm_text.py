"""Apply the generator's causal alarm wording to an already generated new bundle."""
import sqlite3
import sys
from pathlib import Path

for folder in sys.argv[1:]:
    path=Path(folder)/'vsf_data.db'
    if not path.is_file():raise SystemExit('Missing generated database: '+str(path))
    with sqlite3.connect(path) as c:
        result=c.execute("UPDATE alarms SET cause='Low insulation resistance; morning dew suspected' WHERE cause='Morning dew; self-cleared after drying'")
        print(str(path)+': '+str(result.rowcount)+' causal alarm messages corrected')
