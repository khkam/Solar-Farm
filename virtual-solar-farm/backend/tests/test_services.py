from vsf_platform.clock import timestamp,iso
from vsf_platform.contracts import TOOLS, ROLES


def invoke(platform,role,tool,**args):
    return platform.call(role,tool,args)


def test_detection_inspection_approval_clean_and_observed_recovery(platform):
    platform.advance_to(timestamp('2026-11-29T10:25:00+08:00'))
    anomalies=invoke(platform,'pe','list_anomalies',plant_id='plant-a')['data']['items']
    assert len(anomalies)==1
    assert len(anomalies[0]['targets'])==6
    incident=anomalies[0]['incident_id']
    inspection=invoke(platform,'ops','create_task',type='drone_inspection',targets=anomalies[0]['targets'],
                      incident_id=incident,reason='Need evidence',asset_id='D-02',idempotency_key='inspect')['data']
    assert inspection['status']=='in_progress'
    assert inspection.get('result') is None
    repeat=invoke(platform,'ops','create_task',type='drone_inspection',targets=anomalies[0]['targets'],
                  incident_id=incident,reason='Need evidence',asset_id='D-02',idempotency_key='inspect')['data']
    assert repeat['task_id']==inspection['task_id']
    platform.advance_to(timestamp('2026-11-29T10:31:00+08:00'))
    result=invoke(platform,'pe','get_task',task_id=inspection['task_id'])['data']
    assert result['result']['finding']=='soiling'
    cleaning=invoke(platform,'ops','create_task',type='robot_cleaning',targets=anomalies[0]['targets'],
                    incident_id=incident,reason='Inspection confirmed dust',asset_id='R-09')['data']
    assert cleaning['status']=='pending_approval'
    assert cleaning['est_cost']==300
    assert invoke(platform,'pe','decide_approval',approval_id=cleaning['approval_id'],decision='approve')['error']['code']=='not_allowed'
    assert invoke(platform,'human','decide_approval',approval_id=cleaning['approval_id'],decision='approve')['ok']
    platform.advance_to(timestamp('2026-11-29T10:44:00+08:00'))
    assert invoke(platform,'ops','get_task',task_id=cleaning['task_id'])['data']['status']=='completed'
    platform.advance_to(timestamp('2026-11-29T10:45:00+08:00'))
    strings=invoke(platform,'pe','get_inverter_strings',inverter_id='INV-09')['data']['items']
    assert all(s['status']=='normal' for s in strings if s['string_id'] in anomalies[0]['targets'])
    platform.advance_to(timestamp('2026-11-29T11:10:00+08:00'))
    assert invoke(platform,'pe','list_anomalies',plant_id='plant-a',status='open')['data']['items']==[]


def test_permissions_identity_and_idempotency_conflicts(platform):
    assert len(TOOLS)==35
    assert [len(ROLES[r]) for r in ['pe','ops','mgr']]==[27,24,27]
    assert invoke(platform,'mgr','get_inverter_strings',inverter_id='INV-09')['error']['code']=='not_allowed'
    assert invoke(platform,'ops','log_step',incident_id='INC-1',kind='decision',text='x',agent='mgr')['error']['code']=='invalid_argument'
    args=dict(type='drone_inspection',targets=['INV-09.PV07'],reason='inspect',idempotency_key='same')
    assert invoke(platform,'ops','create_task',**args)['ok']
    args['targets']=['INV-09.PV08']
    assert invoke(platform,'ops','create_task',**args)['error']['code']=='conflict'


def test_human_controls_expiry_and_unsupported_actions(platform):
    command=invoke(platform,'pe','propose_command',type='inverter_power_limit',targets=['plant-a'],
                   params={'limit_kw':500,'until':'2026-11-29T13:00:00+08:00'},reason='grid request')['data']
    decision=dict(approval_id=command['approval_id'],decision='approve')
    assert invoke(platform,'mgr','decide_approval',**decision)['error']['code']=='not_allowed'
    assert invoke(platform,'human','decide_approval',**decision)['ok']
    unsupported=invoke(platform,'ops','create_task',type='crew_visit',targets=['INV-09.PV07'],reason='repair')
    assert unsupported['error']['code']=='not_supported'
    clean=invoke(platform,'ops','create_task',type='robot_cleaning',targets=['INV-09.PV07'],reason='wash')['data']
    platform.advance_to(timestamp('2026-11-29T11:45:00+08:00'))
    assert invoke(platform,'ops','get_task',task_id=clean['task_id'])['data']['status']=='cancelled'


def test_history_bounds_and_no_future_data(platform):
    result=invoke(platform,'pe','query_history',ids=['INV-09.PV07'],metrics=['current_a'],
                  start_time='2026-11-29T09:45:00+08:00',end_time='2026-11-29T12:00:00+08:00',interval='5m')
    assert len(result['data']['series'][0]['points'])==1
    invalid=invoke(platform,'pe','query_history',ids=['INV-09'],metrics=['ac_power_kw'],
                   start_time='2026-09-01T00:00:00+08:00',end_time='2026-11-29T12:00:00+08:00',interval='5m')
    assert invalid['error']['code']=='invalid_argument'


def test_power_control_changes_dc_strings_and_comparison_eligibility(platform):
    command=invoke(platform,'pe','propose_command',type='inverter_power_limit',targets=['plant-a'],
                   params={'limit_kw':500,'until':'2026-11-29T10:00:00+08:00'},reason='grid')['data']
    invoke(platform,'human','decide_approval',approval_id=command['approval_id'],decision='approve')
    platform.advance_to(timestamp('2026-11-29T09:50:00+08:00'))
    inverter=platform.data.latest('inverter','INV-09')
    strings=list(platform.data.previous['string'].values())
    assert inverter['state']=='limited'
    assert all(not row['comparable'] for row in strings)
    assert sum(r['power_kw'] for r in strings)<50
    assert abs(inverter['efficiency']-inverter['ac_power_kw']/inverter['dc_power_kw'])<.002


def test_agent_cannot_resolve_detected_incident_before_observed_recovery(platform):
    platform.advance_to(timestamp('2026-11-29T10:25:00+08:00'))
    anomaly=platform._objects('anomalies')[0]
    result=invoke(platform,'pe','update_incident',incident_id=anomaly['incident_id'],status='resolved')
    assert result['error']['code']=='conflict'


def test_all_tools_have_callable_business_paths(platform):
    with platform.db.transaction():
        incident=platform.create_incident({'title':'Investigate INV-09','targets':['INV-09.PV07']})
    iid=incident['incident_id']
    window=dict(start_time='2026-11-26T10:00:00+08:00',end_time='2026-11-29T09:45:00+08:00')
    clean=invoke(platform,'ops','create_task',type='robot_cleaning',targets=['INV-09.PV07'],reason='check',incident_id=iid)['data']
    command=invoke(platform,'pe','propose_command',type='inverter_power_limit',targets=['plant-a'],params={'limit_kw':500,'until':'2026-11-29T13:00:00+08:00'},reason='grid')['data']
    inputs={
        'get_plant_status':dict(plant_id='plant-a'), 'list_devices':dict(plant_id='plant-a',type='inverter'),
        'get_device_realtime':dict(device_id='INV-09'),'get_inverter_strings':dict(inverter_id='INV-09'),
        'rank_strings':dict(plant_id='plant-a'),'get_optimizers':dict(string_id='INV-12.PV03'),
        'query_history':dict(ids=['INV-09.PV07'],metrics=['current_a'],interval='1d',**window),
        'get_energy_report':dict(plant_id='plant-a',interval='1d',**window),
        'estimate_loss':dict(targets=['INV-09.PV07'],**window),'list_alarms':dict(plant_id='plant-a'),
        'list_anomalies':dict(plant_id='plant-a'),'get_weather_forecast':dict(plant_id='plant-a'),
        'list_assets':{},'get_incident':dict(incident_id=iid),'update_incident':dict(incident_id=iid,status='investigating'),
        'log_step':dict(incident_id=iid,kind='observation',text='Telemetry reviewed.'),
        'handoff':dict(incident_id=iid,to='ops',type='inspection_request',summary='Check PV07'),
        'create_task':dict(type='drone_inspection',targets=['INV-09.PV07'],reason='Inspect'),
        'get_task':dict(task_id=clean['task_id']),
        'propose_command':dict(type='inverter_power_limit',targets=['plant-a'],params={'limit_kw':700,'until':'2026-11-29T13:00:00+08:00'},reason='test'),
        'get_command':dict(command_id=command['command_id']),'list_approvals':{},
        'decide_approval':dict(approval_id=clean['approval_id'],decision='approve')}
    platform._save('tasks',dict(task_id='T-EVIDENCE',type='drone_inspection',targets=['INV-09.PV07'],status='completed',completed_at=iso(platform.now()),result={'finding':'hotspot'}))
    evidence=['task:T-EVIDENCE']
    ticket=invoke(platform,'ops','create_vendor_ticket',target='INV-09.PV07',symptom='hotspot',evidence=evidence)['data']
    active=invoke(platform,'ops','request_isolation',target='INV-09.PV07',reason='module replacement',duration_minutes=60)['data']
    invoke(platform,'mgr','decide_isolation',isolation_id=active['isolation_id'],decision='approve')
    pending=invoke(platform,'ops','request_isolation',target='INV-09.PV08',reason='other maintenance',duration_minutes=30)['data']
    inputs.update(
        search_history=dict(plant_id='plant-a'),get_optimizer_findings=dict(plant_id='plant-a'),rank_optimizers=dict(plant_id='plant-a',metric='peer_ratio'),
        create_incident=dict(title='Independent optimizer investigation',targets=['INV-12.PV03.M14']),
        create_vendor_ticket=dict(target='INV-09.PV07',symptom='hot module',evidence=evidence),get_vendor_ticket=dict(ticket_id=ticket['ticket_id']),
        request_isolation=dict(target='INV-09.PV09',reason='maintenance',duration_minutes=30),
        decide_isolation=dict(isolation_id=pending['isolation_id'],decision='reject'),get_isolation=dict(isolation_id=active['isolation_id']),
        complete_module_replacement=dict(isolation_id=active['isolation_id'],module_id='INV-09.PV07.M14',evidence=evidence),
        submit_report=dict(plant_id='plant-a',date='2026-11-29',content='Observed work and remaining investigations.',incident_ids=[iid]),list_reports=dict(plant_id='plant-a'))
    assert set(inputs)==set(TOOLS)
    for tool,args in inputs.items():
        role='human' if tool=='decide_approval' else next(r for r in ['pe','ops','mgr'] if tool in ROLES[r])
        result=invoke(platform,role,tool,**args)
        assert result['ok'],(tool,result)


def test_energy_report_computes_irradiation_theory_and_pr(platform):
    result=invoke(platform,'pe','get_energy_report',plant_id='plant-a',start_time='2026-11-26T00:00:00+08:00',
                  end_time='2026-11-26T23:59:00+08:00',interval='1d')['data']['items'][0]
    assert abs(result['irradiation_kwh_m2']-6/3.6)<.06
    assert result['theoretical_kwh']>4000
    assert result['performance_ratio'] is not None


def test_bootstrap_does_not_spend_simulated_time_loading(history):
    from vsf_platform.service import Platform
    settings,source=history
    settings.paused=False; settings.speed=60
    instance=Platform(settings,source)
    try:
        assert instance.now()-settings.clock_start<5
    finally:
        instance.close()


def test_missing_fresh_data_cannot_verify_power_command(platform):
    command=invoke(platform,'pe','propose_command',type='inverter_power_limit',targets=['plant-a'],
        params={'limit_kw':50,'until':'2026-11-29T09:51:00+08:00'},reason='grid')['data']
    invoke(platform,'human','decide_approval',approval_id=command['approval_id'],decision='approve')
    original=platform.source.snapshot
    platform.source.snapshot=lambda at,**kwargs: {} if at==timestamp('2026-11-29T09:50:00+08:00') else original(at,**kwargs)
    platform.advance_to(timestamp('2026-11-29T09:50:00+08:00'))
    assert platform._object('commands',command['command_id'])['status']=='applied'
    platform.advance_to(timestamp('2026-11-29T09:51:00+08:00'))
    assert platform._object('commands',command['command_id'])['status']=='failed'


def test_plant_does_not_relabel_yesterday_as_fresh_today(history):
    from vsf_platform.service import Platform
    settings,source=history
    settings.clock_start=timestamp('2026-11-29T00:05:00+08:00')
    instance=Platform(settings,source)
    try:
        value=invoke(instance,'pe','get_plant_status',plant_id='plant-a')['data']
        assert value['data_age_s']>3600
        assert value['as_of'].startswith('2026-11-28')
        assert value['energy_today_kwh'] is None
        assert value['performance_ratio_today'] is None
        assert value['health']=='disconnected'
    finally:
        instance.close()


def test_staggered_strings_merge_by_trigger_time(platform):
    original=platform.source.snapshot
    def snapshot(at,**kwargs):
        rows=original(at,**kwargs)
        if 'INV-09' in rows and at<=timestamp('2026-11-29T10:05:00+08:00'):
            rows['INV-09'][1]['pv8_i']=8
        return rows
    platform.source.snapshot=snapshot
    platform.advance_to(timestamp('2026-11-29T10:35:00+08:00'))
    anomalies=platform._objects('anomalies')
    assert len(anomalies)==1 and len(anomalies[0]['targets'])==6


def test_alarm_archive_respects_raise_and_clear_times(platform):
    platform.source.alarms=[dict(alarm_id='source-1',device_id='INV-09',name='Grid fault',severity='major',
        status='cleared',raised_at='2026-11-29T09:50:00+08:00',cleared_at='2026-11-29T10:00:00+08:00')]
    platform.advance_to(timestamp('2026-11-29T09:55:00+08:00'))
    rows=platform._objects('alarms')
    assert len(rows)==1 and rows[0]['status']=='active' and rows[0]['cleared_at'] is None
    platform.advance_to(timestamp('2026-11-29T10:00:00+08:00'))
    assert platform._objects('alarms')[0]['status']=='cleared'


def test_runtime_routines_and_tool_audit_are_observable(platform):
    assert any(e['type']=='routine.startup' for e in platform.db.events_since(0))
    with platform.db.transaction():
        incident=platform.create_incident({'title':'audit','targets':['INV-09.PV07']})
    invoke(platform,'pe','get_incident',incident_id=incident['incident_id'])
    steps=platform.incident(incident['incident_id'])['timeline']
    assert any(r['kind']=='action' and r['tool_call']['method']=='get_incident' for r in steps)
    invoke(platform,'pe','get_task',task_id='missing')
    assert any(not r['ok'] and 'latency_ms' in r for r in platform._objects('tool_calls'))
    platform.source.end=timestamp('2026-11-29T18:05:00+08:00')
    platform.advance_to(timestamp('2026-11-29T18:05:00+08:00'))
    assert any(e['type']=='routine.daily' and e['data']['agent']=='mgr' for e in platform.db.events_since(0,5000))
