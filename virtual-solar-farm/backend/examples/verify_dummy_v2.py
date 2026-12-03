"""Actual generated-bundle integration; deterministic tools, not autonomous AI.

Run: python examples/verify_dummy_v2.py --branch main
Preserves inputs and saves the verification database/report under var/verification-v2.
Full initial publication intentionally includes all 98 days (several minutes).
"""
import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from vsf_platform.clock import timestamp
from vsf_platform.config import Settings
from vsf_platform.service import Platform


def run(branch, bundle, output, resume=None):
    output.mkdir(parents=True, exist_ok=True)
    database = resume or output / f'{branch}-{time.time_ns()}.sqlite'
    start = time.monotonic()
    print(f'Bootstrapping {branch} complete observed history...', flush=True)
    p = Platform(Settings(database=database, data_dir=bundle, scenario=branch,
                          clock_start=timestamp('2026-12-05T09:45:00+08:00'), paused=True))
    print(f'Published history in {time.monotonic()-start:.1f}s', flush=True)
    def call(role, tool, **args):
        result = p.call(role, tool, args)
        assert result['ok'], (tool, result)
        return result['data']
    try:
        before = call('pe', 'get_device_realtime', device_id='INV-09')
        assert timestamp(before['as_of']) <= p.now()
        forecast = call('ops', 'get_weather_forecast', plant_id='plant-a', hours=6)
        assert 'branch' not in json.dumps(forecast)
        assert all(not r.get('issued_at') or timestamp(r['issued_at']) <= p.now() for r in forecast['items'])
        p.advance_to(max(p.now(), timestamp('2026-12-05T10:25:00+08:00')))
        anomaly = next(a for a in call('pe', 'list_anomalies', plant_id='plant-a', status='open')['items']
                       if 'INV-09.PV07' in a['targets'])
        assert anomaly['detected_at'] == '2026-12-05T10:25:00+08:00'
        targets, iid = anomaly['targets'], anomaly['incident_id']
        assert set(targets) == {f'INV-09.PV{k:02d}' for k in range(7, 13)}
        drone = call('ops', 'create_task', type='drone_inspection', targets=targets, incident_id=iid,
                     reason='v2 integration inspection', idempotency_key='v2-inspect')
        p.advance_to(max(p.now(), timestamp('2026-12-05T10:31:00+08:00')))
        inspected = call('ops', 'get_task', task_id=drone['task_id'])
        assert inspected['result']['finding'] == 'soiling'
        cleaning = call('ops', 'create_task', type='robot_cleaning', targets=targets, incident_id=iid,
                        reason='Observed removable soiling', idempotency_key='v2-clean-' + str(time.time_ns()))
        approval = p._object('approvals', cleaning['approval_id'])
        assert cleaning['est_cost'] == 300 and approval['approver_role'] == 'mgr', approval
        call('mgr', 'decide_approval', approval_id=cleaning['approval_id'], decision='approve',
             comment='Cost <=RM300 and known-history 30-day benefit covers cost.')
        p.advance_to(timestamp('2026-12-05T11:20:00+08:00'))
        strings = call('pe', 'get_inverter_strings', inverter_id='INV-09')['items']
        ratios = {r['string_id']: r['baseline_ratio'] for r in strings if r['string_id'] in targets}
        expected_remaining = {'INV-09.PV08', 'INV-09.PV11'} if branch == 'partial' else set()
        assert {sid for sid, ratio in ratios.items() if ratio < .85} == expected_remaining, ratios
        assert all(ratio >= .9 for sid, ratio in ratios.items() if sid not in expected_remaining)
        anomalies = call('pe', 'list_anomalies', plant_id='plant-a')['items']
        related = [a for a in anomalies if a['incident_id'] == iid]
        if branch == 'main':
            assert all(a['status'] == 'closed' for a in related), related
            call('pe', 'update_incident', incident_id=iid, status='resolved',
                 root_cause={'cause': 'soiling', 'evidence': [drone['task_id'], cleaning['task_id']]})
        else:
            assert any(a['status'] == 'open' for a in related)
            denied = p.call('pe', 'update_incident', dict(incident_id=iid, status='resolved'))
            assert not denied['ok']
        snapshot = p.data.previous
        ac = sum(r['ac_power_kw'] for r in snapshot['inverter'].values())
        meter = next(iter(snapshot['meter'].values()))['active_power_kw']
        ess = next(iter(snapshot['ess'].values()))['power_kw']
        load = next(iter(snapshot['ac_distribution'].values()))['active_power_kw']
        assert abs(ac*.988 - meter - ess - load) / max(ac*.988, 50) < .005
        report = dict(ok=True, branch=branch, ratios=ratios, approval=approval,
                      elapsed_seconds=round(time.monotonic()-start, 1), database=str(database),
                      scope='Deterministic tool integration; no paid model or external agent state.')
        (output / f'{branch}-report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
        print(json.dumps(report, ensure_ascii=False, indent=2), flush=True)
    finally:
        p.close()
        p.source.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--branch', choices=['main', 'partial'], default='main')
    parser.add_argument('--bundle', type=Path, default=Path(__file__).resolve().parents[3] / 'vsf-dummy-data' / 'out-v3')
    parser.add_argument('--output', type=Path, default=Path('var/verification-v3'))
    parser.add_argument('--resume', type=Path, help='Resume a verification database stopped before approval; never a production database')
    args = parser.parse_args()
    run(args.branch, args.bundle, args.output, args.resume)
