from vsf_platform.clock import timestamp
from vsf_platform.service import Platform
import pytest


def test_restart_preserves_completed_cleaning_and_retry_identity(history):
    settings,source=history
    first=Platform(settings,source)
    args=dict(type='robot_cleaning',targets=['INV-09.PV07'],reason='Confirmed dust',idempotency_key='wash-once')
    try:
        task=first.call('ops','create_task',args)['data']
        first.call('human','decide_approval',{'approval_id':task['approval_id'],'decision':'approve'})
        first.advance_to(timestamp('2026-11-29T10:00:00+08:00'))
        before=first.data.latest('string','INV-09.PV07')['current_a']
    finally:
        first.close()
    second=Platform(settings,source)
    try:
        assert second.call('ops','get_task',{'task_id':task['task_id']})['data']['status']=='completed'
        assert second.call('ops','create_task',args)['data']['task_id']==task['task_id']
        assert second.data.latest('string','INV-09.PV07')['current_a']==before
        second.advance_to(timestamp('2026-11-29T10:05:00+08:00'))
        assert second.data.latest('string','INV-09.PV07')['current_a']==before
        assert second.data.latest('string','INV-09.PV08')['current_a']<before
    finally:
        second.close()


def test_changed_source_is_rejected_without_mixing_histories(history):
    from vsf_platform.service import Fault
    settings,source=history
    first=Platform(settings,source)
    first.close()
    source.identity='a-different-dataset'
    with pytest.raises(Fault) as error:
        Platform(settings,source)
    assert error.value.code=='conflict'


def test_failed_tick_rolls_back_observations_events_and_memory(platform):
    before=platform.data.last
    sequence=platform.db.read('SELECT max(seq) AS seq FROM events')[0]['seq']
    def fail(at): raise RuntimeError('injected detector failure')
    platform._detect=fail
    with pytest.raises(RuntimeError): platform.advance_to(before+300)
    assert platform.db.get_meta('last_ts')==before
    assert platform.db.get_meta('sim_now')==before
    assert platform.db.events_since(sequence)==[]
    assert platform.data.last==before
    assert platform.clock.paused
