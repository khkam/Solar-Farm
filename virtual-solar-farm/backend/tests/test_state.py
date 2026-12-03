import tempfile
import unittest
from pathlib import Path

from vsf_platform.clock import SimClock
from vsf_platform.store import Store


class StateTests(unittest.TestCase):
    def test_pause_advance_and_backward_rejection(self):
        clock = SimClock(1000, paused=True)
        self.assertEqual(clock.now(), 1000)
        clock.advance(300)
        self.assertEqual(clock.now(), 1300)
        with self.assertRaises(ValueError):
            clock.set(at=1200)

    def test_transaction_rollback_and_persistent_event_sequence(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'state.sqlite'
            db = Store(path)
            db.write('CREATE TABLE sample (n INTEGER)')
            with self.assertRaises(RuntimeError):
                with db.transaction() as tx:
                    tx.execute('INSERT INTO sample VALUES (1)')
                    raise RuntimeError('rollback')
            self.assertEqual(db.read('SELECT * FROM sample'), [])
            first = db.emit(1000, 'telemetry.tick', {'power': 10})
            db.close()
            db = Store(path)
            second = db.emit(1300, 'task.completed', {'task_id': 'T-1'})
            self.assertEqual(second, first + 1)
            self.assertEqual(db.events_since(first)[0]['data']['task_id'], 'T-1')
            db.close()


if __name__ == '__main__':
    unittest.main()
