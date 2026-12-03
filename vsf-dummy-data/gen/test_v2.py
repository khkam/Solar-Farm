import unittest
import datetime as dt
import numpy as np
import generate
import importlib.util
import tempfile
import sqlite3
import json
from pathlib import Path
from overlay import Overlay


class GeneratorTests(unittest.TestCase):
    def test_acceptance_rules(self):
        self.assertIsNotNone(importlib.util.find_spec('acceptance'), 'Acceptance rules must be independently testable')
        from acceptance import daily_median, baseline, first_run, optimizer_hit
        points = [(f'2026-12-01T{10+i//12:02d}:{i%12*5:02d}:00+08:00', 1.0 if i<20 else 10.0) for i in range(24)]
        self.assertEqual(daily_median(points), 1.0)
        self.assertIsNone(daily_median(points[:23]))
        self.assertIsNone(daily_median(points[:23]+points[:1]))
        self.assertEqual(baseline({'2026-11-16':99, '2026-11-17':1, '2026-11-18':2, '2026-11-19':3}, '2026-12-01'), 3)
        self.assertIsNone(baseline({'2026-11-01':99, '2026-11-18':2, '2026-11-19':3}, '2026-12-01'))
        ts = [p[0] for p in points]
        self.assertEqual(first_run([(t,.8) for t in ts[:6]]), ts[5])
        self.assertIsNone(first_run([(t,.8) for t in ts[:3]+ts[4:7]]))
        self.assertIsNone(first_run([(t,1.0 if i==3 else .8) for i,t in enumerate(ts[:7])]))
        self.assertIsNone(first_run([(t,None if i==3 else .8) for i,t in enumerate(ts[:7])]))
        self.assertFalse(optimizer_hit([(0.7,11)]*7, 15))
        self.assertTrue(optimizer_hit([(0.7,11)]*8, 15))
        self.assertFalse(optimizer_hit([(0.7,9)]*12+[(0.9,11)]*12, 5))

    def test_soc_clips_power_at_operating_bounds(self):
        days = generate.build_ess()
        previous = 15.0
        for day in days:
            self.assertGreaterEqual(float(min(day['soc'])), 12.0)
            self.assertLessEqual(float(max(day['soc'])), 98.0)
            for power, soc in zip(day['p'], day['soc']):
                expected = previous + power / 12 * (0.95 if power > 0 else 1 / 0.95) / 10
                self.assertAlmostEqual(soc, expected, places=9)
                previous = soc

    def test_interval_ending_at_schedule_start_is_not_charging(self):
        self.assertEqual(generate.build_ess()[0]['p'][126], 0)

    def test_overlay_retry_and_completed_interval(self):
        with tempfile.TemporaryDirectory() as directory:
            data, truth = Path(directory)/'data.db', Path(directory)/'truth.db'
            conn = sqlite3.connect(truth)
            conn.executescript(generate.TRUTH_SCHEMA)
            faults, branches = generate.truth_tables()
            conn.executemany('INSERT INTO faults VALUES (?,?,?,?,?,?,?,?,?)', faults)
            conn.executemany('INSERT INTO branches VALUES (?,?)', branches)
            conn.execute("INSERT INTO active_branch VALUES (1,'main')")
            conn.commit(); conn.close()
            ov = Overlay(data, truth)
            at = '2026-12-05T10:45:00+08:00'
            a = ov.add('cleaning',['STR-09-07'],at,source_task_id='retry')
            b = ov.add('cleaning',['STR-09-07'],at,source_task_id='retry')
            self.assertEqual(a,b)
            self.assertEqual(ov._string_factor('STR-09-07',at,ov.interventions(at)), 1)
            later = '2026-12-05T10:50:00+08:00'
            self.assertAlmostEqual(ov._string_factor('STR-09-07',later,ov.interventions(later)), 1.25)
            ov.add('cleaning',['STR-09-07'],at,source_task_id='second-task')
            self.assertAlmostEqual(ov._string_factor('STR-09-07',later,ov.interventions(later)), 1.25)
            ov.d.close(); ov.t.close()

    def test_overlay_meter_integrates_effective_power(self):
        with tempfile.TemporaryDirectory() as directory:
            data, truth = Path(directory)/'data.db', Path(directory)/'truth.db'
            conn = sqlite3.connect(data)
            conn.executescript(generate.DATA_SCHEMA)
            conn.execute("INSERT INTO clock VALUES (1,'2026-12-05T12:00:00+08:00',1,1,'main')")
            for i in range(3):
                ts = f'2026-12-05T10:{40+i*5}:00+08:00'
                conn.execute('INSERT INTO meter_5min VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)',(ts,'METER-01',100,1,1,1,1,1,1,1,1000+i*100/12,0,'main'))
                conn.execute('INSERT INTO inverter_5min VALUES ('+','.join('?'*48)+')',(ts,'INV-09',512,100,0,1,50,98,40,102,100,*([800]*18),*([8]*18),'main'))
            conn.executescript(generate.views_sql()); conn.commit(); conn.close()
            conn = sqlite3.connect(truth); conn.executescript(generate.TRUTH_SCHEMA)
            faults, branches = generate.truth_tables()
            conn.executemany('INSERT INTO faults VALUES (?,?,?,?,?,?,?,?,?)',faults)
            conn.executemany('INSERT INTO branches VALUES (?,?)',branches)
            conn.execute("INSERT INTO active_branch VALUES (1,'main')"); conn.commit(); conn.close()
            ov = Overlay(data,truth)
            try:
                ov.add('cleaning',['STR-09-07'],'2026-12-05T10:45:00+08:00')
                before=ov.meter('2026-12-05T10:45:00+08:00'); after=ov.meter('2026-12-05T10:50:00+08:00')
                self.assertAlmostEqual(after['active_cap']-before['active_cap'],after['active_power']/12,places=2)
            finally:
                ov.d.close(); ov.t.close()


if __name__ == '__main__':
    unittest.main()
