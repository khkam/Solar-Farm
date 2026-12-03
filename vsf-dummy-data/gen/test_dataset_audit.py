import unittest
import datetime as dt
import numpy as np
import generate as g


class DatasetAuditTests(unittest.TestCase):
    def test_north_facing_clear_sky_in_northern_winter(self):
        ghi,rb=g.sun(dt.date(2026,12,5))
        self.assertLess(rb[int(np.argmax(ghi))],1)

    def test_forecasts_have_full_horizon_and_no_negative_wind(self):
        weather=[(np.zeros(288),np.zeros(288),np.zeros(288)) for _ in range(g.NDAYS)]
        rows=g.forecasts(weather,g.build_plans())
        self.assertEqual(len(rows),g.NDAYS*24*24)
        self.assertTrue(all(r[5]>=0 for r in rows))
        self.assertEqual(rows[-1][1],'2026-12-08T23:00:00+08:00')

    def test_drone_capabilities_and_causal_history(self):
        _,fields,_,_,inc,_,_,_=g.static_tables()
        self.assertTrue(all('thermal' in f[3] and 'rgb' in f[3] for f in fields if f[1]=='drone'))
        byid={r[0]:r for r in inc}
        self.assertNotIn('82%',byid['HI-1004'][6])
        self.assertNotIn('10:40',byid['HI-1108'][6])

    def test_public_views_mask_future_completion(self):
        import sqlite3
        c=sqlite3.connect(':memory:');c.executescript(g.DATA_SCHEMA)
        c.execute("INSERT INTO clock VALUES(1,'2026-09-09T10:30:00+08:00',1,1,'main')")
        for row in g.static_tables()[4]:c.execute('INSERT INTO hist_incidents VALUES('+','.join('?'*13)+')',row)
        c.executescript(g.views_sql())
        row=c.execute("SELECT closed_at,diagnosis,resolution,loss_kwh,status FROM v_hist_incidents WHERE incident_id='HI-0909'").fetchone()
        self.assertEqual(row,(None,None,None,None,'open'))


if __name__=='__main__':unittest.main()
