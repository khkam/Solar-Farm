"""SQLite: one writer thread, independent WAL readers, transactional event log."""
import json
import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from pathlib import Path
from types import SimpleNamespace

from .clock import iso


class Store:
    def __init__(self, path):
        self.path = str(path)
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.writer = ThreadPoolExecutor(max_workers=1, thread_name_prefix='vsf-sqlite')
        self.connection = self.writer.submit(sqlite3.connect, self.path).result()
        self.owner = None
        self.writer.submit(self._setup).result()

    def _setup(self):
        self.connection.row_factory = sqlite3.Row
        self.connection.execute('PRAGMA journal_mode=WAL')
        self.connection.executescript('''
            CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS events (
                seq INTEGER PRIMARY KEY AUTOINCREMENT, ts INTEGER NOT NULL,
                type TEXT NOT NULL, incident_id TEXT, payload TEXT NOT NULL);
        ''')
        self.connection.commit()

    def _execute(self, sql, params, commit):
        cursor = self.connection.execute(sql, params)
        if commit:
            self.connection.commit()
        return SimpleNamespace(lastrowid=cursor.lastrowid, rowcount=cursor.rowcount)

    def write(self, sql, params=()):
        with self.lock:
            return self.writer.submit(self._execute, sql, params, self.owner is None).result()

    def _query(self, sql, params):
        return [dict(row) for row in self.connection.execute(sql, params)]

    def read(self, sql, params=()):
        if self.owner == threading.get_ident():
            return self.writer.submit(self._query, sql, params).result()
        with closing(sqlite3.connect(self.path, timeout=30)) as reader:
            reader.row_factory = sqlite3.Row
            return [dict(row) for row in reader.execute(sql, params)]

    @contextmanager
    def transaction(self):
        with self.lock:
            if self.owner is not None:
                raise RuntimeError('Nested transactions are not supported')
            self.owner = threading.get_ident()
            self.writer.submit(self.connection.execute, 'BEGIN IMMEDIATE').result()
            try:
                yield SimpleNamespace(execute=self.write, read=self.read)
                self.writer.submit(self.connection.commit).result()
            except BaseException:
                self.writer.submit(self.connection.rollback).result()
                raise
            finally:
                self.owner = None

    def emit(self, ts, kind, data, incident_id=None):
        return self.write('INSERT INTO events(ts,type,incident_id,payload) VALUES(?,?,?,?)',
                          (int(ts), kind, incident_id, json.dumps(data, allow_nan=False))).lastrowid

    def events_since(self, seq, limit=500):
        return [dict(seq=row['seq'], type=row['type'], time=iso(row['ts']),
                     plant_id='plant-a', incident_id=row['incident_id'], data=json.loads(row['payload']))
                for row in self.read('SELECT * FROM events WHERE seq>? ORDER BY seq LIMIT ?', (seq, limit))]

    def get_meta(self, key, default=None):
        rows = self.read('SELECT value FROM meta WHERE key=?', (key,))
        return json.loads(rows[0]['value']) if rows else default

    def set_meta(self, key, value):
        self.write('INSERT OR REPLACE INTO meta VALUES(?,?)', (key, json.dumps(value, allow_nan=False)))

    def close(self):
        self.writer.submit(self.connection.close).result()
        self.writer.shutdown()
