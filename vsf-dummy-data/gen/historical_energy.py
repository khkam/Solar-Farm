"""Counterfactual old-fault losses from the exact same seeded weather/physics."""
import json
import numpy as np


def reconcile(connection, generator, write=True):
    g=generator
    plans=g.build_plans();ess=g.build_ess();load=g.build_load()
    # Calibrated k is stored at four decimals; recover the exact calibration
    # with the same search rather than introducing a loss from truncation.
    mapping={'HI-0909':('2026-09-09T10:00:00+08:00','2026-09-10T11:00:00+08:00',[g.sidx(5,14)]),
             'HI-0918':('2026-09-18T11:30:00+08:00','2026-09-18T14:00:00+08:00',list(range(g.NSTR))),
             'HI-1004':('2026-10-02T00:00:00+08:00','2026-10-06T14:00:00+08:00',[g.sidx(3,p) for p in range(1,7)]),
             'HI-1015':('2026-10-15T07:40:00+08:00','2026-10-17T15:30:00+08:00',[g.sidx(2,1),g.sidx(2,2)]),
             'HI-1027':('2026-10-27T11:00:00+08:00','2026-10-29T14:00:00+08:00',list(range(10*18,11*18))),
             'HI-1121':('2026-11-20T00:00:00+08:00','2026-11-24T10:30:00+08:00',[g.sidx(7,p) for p in range(10,16)])}
    losses={key:0.0 for key in mapping}
    for i in range(g.NDAYS):
        date=g.day(i).isoformat()
        active=[(key,value) for key,value in mapping.items() if value[0][:10]<=date<=value[1][:10]]
        if not active:continue
        p=plans[i];nz=g.Noise(i);w=g.weather_series(i,p);sun=g.sun(g.day(i))
        target_ac=(p['target']+(load[i].sum()+ess[i]['p'].sum())/12)/.988
        lo,hi=.15,2.0
        for _ in range(40):
            k=(lo+hi)/2
            if g.healthy_ac_total(sun,w,k,nz)<target_ac:lo=k
            else:hi=k
        s=g.simulate(i,p,(lo+hi)/2,'main',ess,load,nz)
        _,healthy_i=g.strings(s['poa'],s['tmod'],nz)
        for key,(start,end,targets) in active:
            alt=s['I'].copy();alt[targets]=healthy_i[targets]
            _,_,ac,fac=g.ac_from(s['V'],alt,np.full((g.NI,g.NT),g.PCAP))
            delta=np.maximum((ac*fac-s['ac']).sum(0),0)*.988
            times=[g.tsstr(g.day(i),t) for t in range(g.NT)]
            mask=np.array([start<=t<end for t in times])
            losses[key]+=float(delta[mask].sum()/12)
    if write:
        for key,loss in losses.items():
            connection.execute('UPDATE hist_incidents SET loss_kwh=? WHERE incident_id=?',(round(loss,3),key))
        connection.execute("INSERT OR REPLACE INTO meta VALUES('historical_loss_method',?)",('Counterfactual healthy target vs faulted target using identical seeded weather; AC export-equivalent kWh including0.988 transformer factor. Excludes unrelated targets.',))
    return losses
