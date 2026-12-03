import pytest
from vsf_platform.scenario import Scene
from vsf_platform.clock import timestamp


def scene():
    return Scene({'faults':[dict(type='module_hotspot',targets=['INV-12.PV03'],module_targets=['INV-12.PV03.M14'],
        start='2026-11-25T00:00:00+08:00',power_ratio_after=.65,power_ratio_by_day={'2026-12-02':.70})]})


def test_isolation_and_repair_are_causal_and_do_not_fix_wrong_module():
    s=scene();at=timestamp('2026-12-05T14:00:00+08:00')
    s.apply_isolation('INV-12.PV03',at,at+3600,'ISO-1')
    assert s.current_factor('INV-12.PV03',at-1)==1
    assert s.current_factor('INV-12.PV03',at+1)==0
    s.apply_module_replace('INV-12.PV03.M13',at+1800,'bad')
    assert not s.is_module_replaced('INV-12.PV03.M14',at+3600)
    s.apply_module_replace('INV-12.PV03.M14',at+3600,'good')
    assert s.is_module_replaced('INV-12.PV03.M14',at+3600)
    assert s.current_factor('INV-12.PV03',at+3601)==pytest.approx(1/(1-.35/22))
    assert not s.is_module_replaced('INV-12.PV03.M14',at+3599)


def test_ending_isolation_early_preserves_interval_causality():
    s=scene();at=timestamp('2026-12-05T14:00:00+08:00')
    s.apply_isolation('INV-12.PV03',at,at+3600,'ISO-1')
    s.end_isolation('ISO-1',at+300)
    assert s.current_factor('INV-12.PV03',at+299)==0
    assert s.current_factor('INV-12.PV03',at+300)==1
    assert s.average_factor('INV-12.PV03',at-300,at)==1
    assert s.average_factor('INV-12.PV03',at,at+300)==0
