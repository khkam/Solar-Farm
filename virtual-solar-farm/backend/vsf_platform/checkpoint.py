"""Offline SQLite replay snapshots; external runtime restoration remains explicit."""
import hashlib
import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path

OWNED={'vendor_tickets','isolations','reports','meta','events','incidents','tasks','commands','approvals','anomalies','alarms','tool_calls',
       'idempotency','incident_timeline','baseline_daily','effect_energy','inverter_5m','string_5m','emi_5m','meter_5m','ess_5m','acd_5m','optimizer_5m'}


class DatabaseLease:
    """OS advisory lease held for the entire Platform lifetime (released on crash)."""
    def __init__(self,path):
        lock=Path(str(Path(path).resolve())+'.lock')
        lock.parent.mkdir(parents=True,exist_ok=True)
        self.stream=lock.open('a+b')
        try:
            self.stream.seek(0)
            if not self.stream.read(1):self.stream.write(b'0');self.stream.flush()
            self.stream.seek(0)
            if os.name=='nt':
                import msvcrt
                msvcrt.locking(self.stream.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(self.stream.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError:
            self.stream.close()
            raise ValueError('Database has an active platform or checkpoint operation; stop the service first.') from None
    def close(self):
        if not self.stream.closed:
            self.stream.close()
    def __enter__(self):return self
    def __exit__(self,*args):self.close()


def _read(path):
    if not Path(path).is_file():raise ValueError('Platform database does not exist.')
    return sqlite3.connect(Path(path).resolve().as_uri()+'?mode=ro',uri=True)


def _identity(db):
    tables={r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
    if not tables<=OWNED or not {'meta','events','tasks','approvals'}<=tables:
        raise ValueError('Refusing an unrecognized platform database.')
    meta={key:json.loads(value) for key,value in db.execute('SELECT key,value FROM meta')}
    if not meta.get('source_identity') or 'sim_now' not in meta:
        raise ValueError('Database has no valid source identity or replay clock.')
    if meta.get('last_ts',meta['sim_now'])>meta['sim_now']:raise ValueError('Published data exceeds replay clock.')
    return meta


def _digest(path):
    digest=hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda:stream.read(1024*1024),b''):digest.update(block)
    return digest.hexdigest()


def _runtime(path,meta):
    value=json.loads(Path(path).read_text())
    if not value.get('runtime_id') or 'state' not in value or value.get('sim_now')!=meta['sim_now'] or value.get('source_identity')!=meta['source_identity']:
        raise ValueError('External runtime companion must match source identity and replay clock.')
    def check(item):
        if isinstance(item,dict):
            if any(str(k).lower() in {'api_key','token','access_token','refresh_token','password','credentials','authorization'} for k in item):
                raise ValueError('Credentials must not be included in runtime snapshots.')
            for child in item.values():check(child)
        elif isinstance(item,list):
            for child in item:check(child)
    check(value)
    return value


def save_checkpoint(database,folder,runtime=None,require_runtime=False,expected_time=None):
    if require_runtime and runtime is None:raise ValueError('A matching external runtime companion is required.')
    folder=Path(folder)
    with DatabaseLease(database),closing(_read(database)) as source:
        meta=_identity(source)
        if expected_time is not None and meta['sim_now']!=expected_time:raise ValueError('Replay clock does not match requested checkpoint time.')
        companion=_runtime(runtime,meta) if runtime else None
        folder.mkdir(parents=True,exist_ok=False)
        target=folder/'platform.sqlite'
        with closing(sqlite3.connect(target)) as dest:source.backup(dest)
        manifest=dict(version=1,source_identity=meta['source_identity'],sim_now=meta['sim_now'],
                      database_sha256=_digest(target),runtime_included=companion is not None,
                      external_runtime_restored=False,
                      limitation='Platform state only restored automatically; separately restore runtime.json in the external agent runtime before resuming. Cross-process replay is not verified.')
        if companion is not None:
            (folder/'runtime.json').write_text(json.dumps(companion,indent=2))
            manifest['runtime_sha256']=_digest(folder/'runtime.json')
        (folder/'manifest.json').write_text(json.dumps(manifest,indent=2))
        return manifest


def restore_checkpoint(database,folder,require_runtime=False):
    folder=Path(folder)
    manifest=json.loads((folder/'manifest.json').read_text())
    snapshot=folder/'platform.sqlite'
    if manifest.get('version')!=1 or manifest.get('database_sha256')!=_digest(snapshot):raise ValueError('Checkpoint integrity validation failed.')
    if require_runtime and not manifest.get('runtime_included'):raise ValueError('External runtime companion is required.')
    if Path(database).resolve()==snapshot.resolve():raise ValueError('Cannot restore over the checkpoint itself.')
    with DatabaseLease(database),closing(_read(database)) as target,closing(_read(snapshot)) as source:
        target_meta=_identity(target);source_meta=_identity(source)
        if target_meta['source_identity']!=source_meta['source_identity'] or source_meta['source_identity']!=manifest.get('source_identity') or source_meta['sim_now']!=manifest.get('sim_now'):
            raise ValueError('Source identity or replay clock mismatch; refusing restore.')
        if manifest.get('runtime_included'):
            if _digest(folder/'runtime.json')!=manifest.get('runtime_sha256'):raise ValueError('External runtime integrity validation failed.')
            _runtime(folder/'runtime.json',source_meta)
        # Backup API replaces all tables and sequence counters, including WAL state.
        with closing(sqlite3.connect(database)) as dest:source.backup(dest)
    return dict(manifest,external_runtime_restored=False)
