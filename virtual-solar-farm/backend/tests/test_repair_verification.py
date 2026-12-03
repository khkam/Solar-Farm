from vsf_platform.clock import iso


def test_incident_cannot_close_during_isolation_or_without_observed_repair(platform):
    incident=platform.call('pe','create_incident',dict(title='Module issue',targets=['INV-12.PV03.M14']))['data']
    record=dict(isolation_id='ISO-TEST',target='INV-12.PV03',incident_id=incident['incident_id'],status='active',replacement=None)
    platform._save('isolations',record)
    result=platform.call('pe','update_incident',dict(incident_id=incident['incident_id'],status='resolved'))
    assert not result['ok'] and result['error']['code']=='conflict'
    record.update(status='completed',replacement=dict(module_id='INV-12.PV03.M14',completed_at=iso(platform.now())))
    platform._save('isolations',record)
    result=platform.call('pe','update_incident',dict(incident_id=incident['incident_id'],status='resolved'))
    assert not result['ok'] and result['error']['code']=='conflict'


def test_healthy_wrong_module_does_not_close_original_bad_module(platform,monkeypatch):
    incident=platform.call('pe','create_incident',dict(title='Module14 issue',targets=['INV-12.PV03.M14']))['data']
    platform._save('isolations',dict(isolation_id='ISO-WRONG',target='INV-12.PV03',incident_id=incident['incident_id'],status='completed',
        replacement=dict(module_id='INV-12.PV03.M13',completed_at=iso(platform.now()-600))))
    monkeypatch.setattr(platform,'_realtime',lambda identity:dict(as_of=iso(platform.now()),comparable=True,peer_ratio=.65 if identity.endswith('M14') else 1,temp_delta_c=18 if identity.endswith('M14') else 0))
    result=platform.call('pe','update_incident',dict(incident_id=incident['incident_id'],status='resolved'))
    assert not result['ok'] and result['error']['code']=='conflict'


def test_string_level_repair_must_not_hide_another_bad_module(platform,monkeypatch):
    incident=platform.call('pe','create_incident',dict(title='String hardware issue',targets=['INV-12.PV03']))['data']
    platform._save('isolations',dict(isolation_id='ISO-STRING',target='INV-12.PV03',incident_id=incident['incident_id'],status='completed',
        replacement=dict(module_id='INV-12.PV03.M13',completed_at=iso(platform.now()-600))))
    monkeypatch.setattr(platform,'_realtime',lambda identity:dict(as_of=iso(platform.now()),comparable=True,peer_ratio=1,temp_delta_c=0))
    monkeypatch.setattr(platform,'_optimizers',lambda sid:[dict(comparable=True,peer_ratio=.65 if i==14 else 1,temp_delta_c=18 if i==14 else 0) for i in range(1,23)])
    result=platform.call('pe','update_incident',dict(incident_id=incident['incident_id'],status='resolved'))
    assert not result['ok'] and result['error']['code']=='conflict'
