import pytest


def test_missing_or_zero_benefit_escalates_and_human_decision_is_audited(platform):
    task = platform.call('ops', 'create_task', dict(type='robot_cleaning', targets=['INV-09.PV07'], reason='wash'))['data']
    approval = platform._object('approvals', task['approval_id'])
    assert approval['approver_role'] == 'human'
    assert not platform.call('mgr','decide_approval',dict(approval_id=task['approval_id'],decision='approve'))['ok']
    result = platform.call('human','decide_approval',dict(approval_id=task['approval_id'],decision='reject',comment='Insufficient payback'))
    assert result['ok'] and result['data']['decision']['by'] == 'human'
    assert platform._object('tasks',task['task_id'])['status'] == 'cancelled'


@pytest.mark.parametrize('cost,benefit,role', [(300,300,'mgr'),(300,299.99,'human'),(300.01,1000,'human'),(300,None,'human')])
def test_approval_policy_exact_boundaries(platform, monkeypatch, cost, benefit, role):
    monkeypatch.setattr(platform,'_benefit',lambda targets,cost:dict(projected_30d_benefit=benefit))
    identity = platform._approval('task','test','ops',cost,None,['INV-09.PV07'])
    assert platform._object('approvals',identity)['approver_role'] == role


def test_projection_uses_only_known_history_and_states_assumptions(platform):
    result = platform._benefit(['INV-09.PV07'],50)
    assert result['horizon_days'] == 30
    assert result['evidence_end'] <= '2026-11-29T09:45:00+08:00'
    assert result['assumptions']
    assert result['projected_30d_benefit'] == 30 * result['loss_per_day']


def test_partial_cleaning_reports_four_recovered_two_remaining(platform):
    from vsf_platform.clock import timestamp
    platform.advance_to(timestamp('2026-11-29T10:25:00+08:00'))
    anomaly=platform._objects('anomalies')[0]
    task=platform.call('ops','create_task',dict(type='robot_cleaning',targets=anomaly['targets'][:4],reason='wash'))['data']
    assert platform.call('human','decide_approval',dict(approval_id=task['approval_id'],decision='approve'))['ok']
    platform.advance_to(timestamp('2026-11-29T11:10:00+08:00'))
    updated=platform._object('anomalies',anomaly['anomaly_id'])
    assert updated['status']=='open'
    assert set(updated['recovered_targets'])==set(anomaly['targets'][:4])
    assert set(updated['remaining_targets'])==set(anomaly['targets'][4:])
    assert updated['recovery_evidence_at']<='2026-11-29T11:10:00+08:00'


def test_sqlite_bundle_defaults_to_demo_checkpoint_without_overriding_explicit_clock(tmp_path,monkeypatch):
    from vsf_platform.config import Settings
    from vsf_platform.clock import timestamp
    (tmp_path/'vsf_data.db').touch()
    monkeypatch.setenv('VSF_CREDENTIALS_FILE',str(tmp_path/'unused.json'))
    monkeypatch.setenv('VSF_DATA_DIR',str(tmp_path))
    monkeypatch.delenv('VSF_CLOCK_START',raising=False)
    assert Settings.from_env().clock_start==timestamp('2026-12-05T09:45:00+08:00')
    assert Settings(data_dir=tmp_path).clock_start==timestamp('2026-12-05T09:45:00+08:00')
    monkeypatch.setenv('VSF_CLOCK_START','2026-12-02T18:00:00+08:00')
    assert Settings.from_env().clock_start==timestamp('2026-12-02T18:00:00+08:00')


def test_current_six_point_loss_updates_forecast_using_only_historical_weather(platform):
    from vsf_platform.clock import timestamp
    targets=[f'INV-09.PV{i:02d}' for i in range(7,13)]
    before=platform._benefit(targets,300)
    platform.advance_to(timestamp('2026-11-29T10:25:00+08:00'))
    result=platform._benefit(targets,300)
    assert result['projected_30d_benefit']>before['projected_30d_benefit']
    assert result['projection_method']=='current_deficit_historical_weather'
    assert result['current_evidence_end']=='2026-11-29T10:25:00+08:00'
    assert result['loss_per_day']>0


def test_legacy_manager_routing_cannot_bypass_current_economic_policy(platform):
    task=platform.call('ops','create_task',dict(type='robot_cleaning',targets=['INV-09.PV07'],reason='legacy'))['data']
    approval=platform._object('approvals',task['approval_id'])
    approval['approver_role']='mgr'
    approval['benefit']={'loss_per_day':0}
    platform._save('approvals',approval)
    result=platform.call('mgr','decide_approval',dict(approval_id=task['approval_id'],decision='approve'))
    assert result['error']['code']=='not_allowed'


def test_incomplete_plant_inverter_observations_are_not_a_valid_ac_sum(platform):
    assert platform._plant_status()['ac_power_kw'] is None


def test_plant_pr_delta_is_unavailable_under_curtailment(platform,monkeypatch):
    from vsf_platform import service
    monkeypatch.setattr(platform.source.sim,'N',1)
    original=platform.data.latest
    def latest(kind,identity,*args):
        row=original(kind,identity,*args)
        return dict(row,state_code=513) if kind=='inverter' and row else row
    monkeypatch.setattr(platform.data,'latest',latest)
    monkeypatch.setattr(service,'plant_comparison',lambda *args:dict(baseline={'expected_ac_kw':100},delta={'pr_delta':.2}))
    result=platform._plant_status()
    assert result['baseline']['expected_ac_kw']==100
    assert result['delta']['pr_delta'] is None
