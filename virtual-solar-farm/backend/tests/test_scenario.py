from vsf_platform.scenario import Scene
from vsf_platform.clock import timestamp


def test_partial_cleaning_only_removes_soiling_after_completion():
    start = timestamp('2026-11-29T10:00:00+08:00')
    scene = Scene({'faults':[
        {'type':'soiling','targets':['INV-09.PV07','INV-09.PV08'],'start': '2026-11-26T06:00:00+08:00', 'loss_ratio':.2},
        {'type':'shading','targets':['INV-09.PV07'],'start': '2026-11-26T06:00:00+08:00'}]})
    scene.apply_clean(['INV-09.PV07'], start+600, 'T-1')
    assert scene.current_factor('INV-09.PV07', start) == 1
    assert abs(scene.current_factor('INV-09.PV07',start+600)-1.25) < 1e-9
    assert scene.current_factor('INV-09.PV08',start+600) == 1
    scene.apply_clean(['INV-09.PV07'], start+600, 'T-1')
    assert abs(scene.current_factor('INV-09.PV07',start+900)-1.25) < 1e-9
    assert scene.inspection(['INV-09.PV07'],start+900)['finding'] == 'shading'


def test_damage_is_not_cured_and_missing_evidence_is_explicit():
    start = timestamp('2026-11-29T10:00:00+08:00')
    scene = Scene({'faults':[{'type':'string_open','targets':['INV-05.PV14'], 'start':'2026-11-18T09:20:00+08:00'}]})
    scene.apply_clean(['INV-05.PV14'],start,'T-2')
    assert scene.current_factor('INV-05.PV14',start) == 1
    assert scene.inspection(['INV-05.PV14'],start)['finding'] == 'damaged_connector'
    assert Scene(None).inspection(['INV-01.PV01'],start) is None


def test_static_dust_does_not_reappear_after_a_clean_day():
    start=timestamp('2026-11-29T10:00:00+08:00')
    scene=Scene({'faults':[{'type':'soiling','targets':['INV-09.PV07'],'start':'2026-11-26T06:00:00+08:00','loss_ratio':.2}]})
    scene.apply_clean(['INV-09.PV07'],start,'T-1')
    assert scene.inspection(['INV-09.PV07'],start+2*86400)['finding']=='no_anomaly'
