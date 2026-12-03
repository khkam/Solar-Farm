import hashlib

import pytest

from vsf_platform.__main__ import reset_database
from vsf_platform.service import Platform


def test_reset_clears_owned_state_keeps_raw_data_and_event_sequence(history):
    settings,source=history
    raw=settings.data_dir/'history'/'inverter_5min.csv'
    before=hashlib.sha256(raw.read_bytes()).hexdigest()
    first=Platform(settings,source)
    try:
        with first.db.transaction():
            first.create_incident({'title':'old run','targets':['INV-09.PV07']})
        sequence=first.db.read('SELECT max(seq) AS seq FROM events')[0]['seq']
    finally:
        first.close()
    reset_database(settings.database)
    second=Platform(settings,source)
    try:
        assert second._objects('incidents')==[]
        assert second.scene.actions==[]
        seq=second.db.emit(second.now(),'test',{})
        assert seq>sequence
        assert hashlib.sha256(raw.read_bytes()).hexdigest()==before
    finally:
        second.close()


def test_reset_refuses_unrelated_database(tmp_path):
    import sqlite3
    path=tmp_path/'other.sqlite'
    with sqlite3.connect(path) as connection:
        connection.execute('CREATE TABLE customer_data(id INTEGER)')
    with pytest.raises(ValueError): reset_database(path)
