"""Read-only adapter for the generator bundle. Truth is private Scene input only."""
import hashlib
import json
import re
import sqlite3
from pathlib import Path

from .clock import iso, timestamp


def public_id(value):
    if not isinstance(value, str):
        return value
    value = re.sub(r'STR-(\d+)-(\d+)', r'INV-\1.PV\2', value)
    return re.sub(r'MOD-(\d+)-(\d+)-(\d+)', r'INV-\1.PV\2.M\3', value)


class SQLiteBundle:
    TABLES = {'inverter_5min': 1, 'emi_5min': 10, 'meter_5min': 17,
              'ess_5min': 41, 'acd_5min': 60010, 'optimizer_5min': 46}

    def __init__(self, directory, branch):
        self.directory = Path(directory)
        self.branch = 'main' if branch == 'demo' else branch
        if self.branch not in {'main', 'partial', 'shading', 'rain', 'comm', 'ess_bait'}:
            raise ValueError('Unsupported bundle branch')
        path = self.directory/'vsf_data.db'
        self.connection = self._open(path)
        self.tables = {r[0] for r in self.connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        bounds = self.connection.execute('SELECT min(ts),max(ts) FROM inverter_5min').fetchone()
        self.start, self.end = map(timestamp, bounds)
        files = [path, self.directory/'vsf_truth.db']
        fingerprint = '|'.join(f'{p.resolve()}:{p.stat().st_size}:{p.stat().st_mtime_ns}' for p in files if p.exists())
        self.identity = hashlib.sha256((fingerprint+'|'+self.branch).encode()).hexdigest()
        self.scene_config = None
        if files[1].exists():
            truth = self._open(files[1])
            try:
                selected = truth.execute('SELECT config FROM branches WHERE branch=?', (self.branch,)).fetchone()
                if selected is None:
                    raise ValueError('Bundle does not define selected branch')
                config = json.loads(selected[0])
                self.scene_config = dict(cleaning_effect={public_id(k): v for k,v in config.get('cleaning_effect',{}).items()}, faults=[])
                self.scene_config['vendor_schedule']=config.get('vendor',{})
                for row in truth.execute('SELECT * FROM faults'):
                    if row['branches'] != 'all' and self.branch not in row['branches'].split(','):
                        continue
                    params = json.loads(row['params'])
                    targets = [public_id(v) for v in json.loads(row['targets'])]
                    module_targets=[v for v in targets if '.M' in v]
                    targets = [v.rsplit('.M',1)[0] if '.M' in v else v for v in targets]
                    self.scene_config['faults'].append(dict(params,module_targets=module_targets, type={'micro_crack':'module_hotspot','open_circuit':'string_open'}.get(row['kind'],row['kind']),
                        targets=targets, start=row['start_at'], end=row['end_at']))
            finally:
                truth.close()
        self.forecast = [dict(row, time=row['valid_at'], rain_probability=row['rain_prob']/100) for row in self.rows('weather_forecast')]
        self.forecast.sort(key=lambda row: row['issued_at'], reverse=True)
        self.alarms = [dict(row, device_id=public_id(row['dev']), name=row['alarm_name'], severity=row['level']) for row in self.rows('alarms')]
        self.assets = self.rows('assets')
        self._incidents = self.rows('hist_incidents')

    @staticmethod
    def _open(path):
        connection = sqlite3.connect(path.resolve().as_uri()+'?mode=ro', uri=True, check_same_thread=False)
        connection.row_factory = sqlite3.Row
        connection.execute('PRAGMA query_only=ON')
        return connection

    def rows(self, table, where='', params=()):
        if table not in self.tables:
            return []
        result = [dict(r) for r in self.connection.execute(f'SELECT * FROM {table} '+where, params)]
        if result and 'branch' in result[0]:
            keys = ('issued_at','valid_at') if table=='weather_forecast' else ('ts','opt_id') if table=='optimizer_5min' else ('ts','dev') if table in self.TABLES else ('ts',)
            chosen = {}
            for row in result:
                if row['branch'] not in {'main',self.branch}:
                    continue
                key = tuple(row[k] for k in keys)
                if key not in chosen or row['branch']==self.branch:
                    chosen[key] = row
            result = list(chosen.values())
        return [{k:v for k,v in r.items() if k!='branch'} for r in result]

    def snapshot(self, at, optimizers=False):
        result = {}
        for table, tid in self.TABLES.items():
            if tid==46 and not optimizers:
                continue
            for row in self.rows(table, 'WHERE ts=?', (iso(at),)):
                name = row.get('dev', row.get('opt_id'))
                if tid==46:
                    row['optimizer_status'] = 1 if row.get('output_power') is not None else 0
                result[name] = (tid, row)
        return result

    def known_exclusions(self, at):
        excluded = set()
        for row in self._incidents:
            if timestamp(row['opened_at']) <= at and (not row['closed_at'] or at < timestamp(row['closed_at'])):
                for target in json.loads(row['targets']):
                    excluded.add(public_id(target))
        for row in self.alarms:
            if timestamp(row['raised_at'])<=at and (not row['cleared_at'] or at<timestamp(row['cleared_at'])):
                excluded.add(row['device_id'])
        return excluded

    def optimizer_history(self, start, end):
        """Internal bounded raw samples; callers must cap end at published replay time."""
        return self.rows('optimizer_5min','WHERE ts>=? AND ts<=? ORDER BY ts,opt_id',(iso(start),iso(end)))

    def weather_at(self, at):
        return self.rows('weather_obs', "WHERE ts<=? AND branch IN ('main',?) ORDER BY ts DESC LIMIT 2", (iso(at),self.branch))[:1]

    def history_at(self, at):
        result = {}
        for table, time_field in [('hist_incidents','opened_at'),('hist_tasks','created_at'),('hist_tickets','opened_at'),('hist_approvals','decided_at')]:
            records = self.rows(table, f'WHERE {time_field}<=?', (iso(at),))
            for record in records:
                for key in ('device','asset_id','targets','params','result','evidence'):
                    if key in record:
                        record[key] = public_id(record[key])
                for completion in ('closed_at','done_at'):
                    if record.get(completion) and timestamp(record[completion]) > at:
                        record[completion] = None
                        record['status'] = 'open' if completion=='closed_at' else 'scheduled'
                        for key in ('resolution','diagnosis','loss_kwh','cost_rm','result'):
                            if key in record: record[key] = None
                if record.get('replies'):
                    replies=json.loads(record['replies'])
                    record['replies']=json.dumps([reply for reply in replies if reply.get('ts') and timestamp(reply['ts'])<=at])
            result[table] = records
        return result

    def close(self):
        self.connection.close()
