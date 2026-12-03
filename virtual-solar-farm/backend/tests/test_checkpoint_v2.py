import json
import sqlite3
import pytest
from vsf_platform import checkpoint
from vsf_platform.service import Platform


def test_snapshot_roundtrip_restores_events_tasks_approvals_and_cursor(history,tmp_path):
    settings,source=history
    p=Platform(settings,source)
    task=p.call('ops','create_task',dict(type='robot_cleaning',targets=['INV-09.PV07'],reason='wash',idempotency_key='once'))['data']
    before=p.db.events_since(0)
    p.close()
    saved=checkpoint.save_checkpoint(settings.database,tmp_path/'saved')
    assert saved['external_runtime_restored'] is False
    p=Platform(settings,source)
    p.call('human','decide_approval',dict(approval_id=task['approval_id'],decision='reject'))
    p.close()
    checkpoint.restore_checkpoint(settings.database,tmp_path/'saved')
    with sqlite3.connect(settings.database) as db:
        assert json.loads(db.execute('SELECT payload FROM tasks WHERE id=?',(task['task_id'],)).fetchone()[0])['status']=='pending_approval'
        assert db.execute('SELECT max(seq) FROM events').fetchone()[0]==before[-1]['seq']
        assert db.execute('SELECT count(*) FROM idempotency').fetchone()[0]==1


def test_live_platform_rejects_checkpoint(history,tmp_path):
    settings,source=history
    p=Platform(settings,source)
    try:
        with pytest.raises(ValueError,match='active'):
            checkpoint.save_checkpoint(settings.database,tmp_path/'saved')
    finally:p.close()


def test_restore_rejects_unrelated_db_and_tampered_snapshot(history,tmp_path):
    settings,source=history
    p=Platform(settings,source);p.close()
    checkpoint.save_checkpoint(settings.database,tmp_path/'saved')
    other=tmp_path/'other.db'
    with sqlite3.connect(other) as db:db.execute('CREATE TABLE precious(x)')
    with pytest.raises(ValueError):checkpoint.restore_checkpoint(other,tmp_path/'saved')
    with sqlite3.connect(settings.database) as db:db.execute("UPDATE meta SET value='\"different\"' WHERE key='source_identity'")
    with pytest.raises(ValueError,match='identity'):checkpoint.restore_checkpoint(settings.database,tmp_path/'saved')


def test_complete_runtime_requires_matching_companion(history,tmp_path):
    settings,source=history
    p=Platform(settings,source);p.close()
    with pytest.raises(ValueError,match='runtime'):
        checkpoint.save_checkpoint(settings.database,tmp_path/'missing',require_runtime=True)
    runtime=tmp_path/'runtime.json'
    runtime.write_text(json.dumps(dict(runtime_id='rehearsal',sim_now=settings.clock_start,source_identity=source.identity,state={'messages':['actual history']})))
    result=checkpoint.save_checkpoint(settings.database,tmp_path/'saved',runtime=runtime,require_runtime=True)
    assert result['runtime_included'] is True
    assert result['external_runtime_restored'] is False
    assert (tmp_path/'saved'/'runtime.json').exists()
