"""Logical reproducibility check independent of SQLite page layout/vacuum."""
import hashlib
import json
import sqlite3
import sys
from pathlib import Path


def hashes(path):
    c=sqlite3.connect(Path(path).resolve().as_uri()+'?mode=ro',uri=True)
    result={}
    for table, in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name").fetchall():
        digest=hashlib.sha256()
        for row in c.execute(f'SELECT * FROM "{table}" ORDER BY rowid'):
            digest.update((repr(row)+'\n').encode('utf-8'))
        result[table]=digest.hexdigest()
    c.close()
    return result


if __name__=='__main__':
    result={}
    for name in ('vsf_data.db','vsf_truth.db'):
        a=hashes(Path(sys.argv[1])/name);b=hashes(Path(sys.argv[2])/name)
        result[name]=dict(ok=a==b,hashes=a,differences=[key for key in a if a.get(key)!=b.get(key)])
    print(json.dumps(result,indent=2))
    raise SystemExit(0 if all(r['ok'] for r in result.values()) else 1)
