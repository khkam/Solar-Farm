"""Observed comparisons, separate from automatic string incident rules.

Ratios are fractions; efficiency_delta is percentage points and balance residual
is percent. Missing or non-coincident telemetry stays unknown, never zero.
"""
import math
from collections import defaultdict
from datetime import datetime
from statistics import median

from .clock import TZ, timestamp


def _median(values):
    values = [v for v in values if v is not None and math.isfinite(v)]
    return median(values) if values else None


def _sum(rows, key):
    values = [r.get(key) for r in rows.values()]
    return sum(values) if values and all(v is not None for v in values) else None


def compare(kind, current, snapshot, reference):
    baseline, delta = {}, {}
    if kind == 'inverter':
        rows = list(snapshot.get('inverter', {}).values())
        power = _median([r.get('ac_power_kw') for r in rows if r.get('state_code') == 512])
        temperature = _median([r.get('internal_temp_c') for r in rows])
        efficiency = reference.get('efficiency')
        baseline.update(peer_power_kw=power, peer_temperature_c=temperature, efficiency=efficiency)
        delta.update(peer_power_ratio=current.get('ac_power_kw') / power
                     if power and current.get('ac_power_kw') is not None and current.get('state_code') == 512 else None,
                     temp_delta_c=current['internal_temp_c'] - temperature
                     if temperature is not None and current.get('internal_temp_c') is not None else None,
                     efficiency_delta=100 * (current['efficiency'] - efficiency)
                     if efficiency is not None and current.get('efficiency') is not None else None)
    elif kind == 'meter':
        ac = _sum(snapshot.get('inverter', {}), 'ac_power_kw')
        ess = _sum(snapshot.get('ess', {}), 'power_kw')
        load = _sum(snapshot.get('ac_distribution', {}), 'active_power_kw')
        expected = ac * .988 - ess - load if all(v is not None for v in (ac, ess, load)) else None
        residual = current['active_power_kw'] - expected if expected is not None and current.get('active_power_kw') is not None else None
        baseline.update(expected_power_kw=expected, residual_normalization_floor_kw=50)
        delta.update(balance_residual_kw=residual,
                     balance_residual_pct=100 * abs(residual) / max(abs(ac * .988), 50) if residual is not None else None)
    elif kind == 'ess':
        expected = reference.get('schedule_kw')
        soc = reference.get('soc')
        baseline.update(schedule_kw=expected, soc=soc)
        delta.update(schedule_delta_kw=current['power_kw'] - expected if expected is not None and current.get('power_kw') is not None else None,
                     soc_delta=current['soc'] - soc if soc is not None and current.get('soc') is not None else None)
    elif kind == 'ac_distribution':
        load = reference.get('load_kw')
        baseline['load_kw'] = load
        delta['load_delta_kw'] = current['active_power_kw'] - load if load is not None and current.get('active_power_kw') is not None else None
    elif kind == 'plant':
        poa, pr, capacity = current.get('irradiance_w_m2'), reference.get('pr'), reference.get('capacity_kwp')
        expected = poa / 1000 * capacity * pr if all(v is not None for v in (poa, pr, capacity)) else None
        actual_pr = current['ac_power_kw'] / (poa / 1000 * capacity) if poa and capacity and current.get('ac_power_kw') is not None else None
        baseline.update(expected_ac_kw=expected, pr=pr)
        delta['pr_delta'] = actual_pr - pr if actual_pr is not None and pr is not None else None
    elif kind == 'emi':
        clear = reference.get('clear_sky_w_m2')
        inferred = reference.get('inferred_irradiance_w_m2')
        observed = current.get('irradiance_w_m2')
        baseline.update(clear_sky_w_m2=clear, inferred_irradiance_w_m2=inferred)
        delta.update(clear_sky_index=observed / clear if clear and clear > 1 and observed is not None else None,
                     sensor_consistency=abs(observed - inferred) / inferred if inferred and inferred > 1 and observed is not None else None)
    return dict(baseline=baseline, delta=delta)


def historical_reference(platform, kind, identity, at):
    """Cache completed-day references, not instantaneous peer values."""
    day = int(datetime.fromtimestamp(at, TZ).replace(hour=0, minute=0, second=0, microsecond=0).timestamp())
    cache = getattr(platform, '_comparison_reference_cache', {})
    # Load reference depends on local time of day as well as date.
    key = (kind, identity, day, (at - day) // 300 if kind == 'ac_distribution' else None)
    if key in cache:
        return cache[key]
    reference = {}
    if kind in {'inverter', 'ac_distribution'}:
        grouped = defaultdict(list)
        for ts, row in platform.data.series(kind, identity, day - 14 * 86400, day - 1):
            if kind == 'inverter':
                if row.get('state_code') == 512 and (row.get('load_ratio') or 0) > .3 and row.get('efficiency') is not None:
                    grouped[ts // 86400].append(row['efficiency'])
            elif ts % 86400 == at % 86400 and row.get('active_power_kw') is not None:
                grouped[ts // 86400].append(row['active_power_kw'])
        days = [median(v) for v in grouped.values() if kind != 'inverter' or len(v) >= 24]
        if len(days) >= 3:
            samples = sorted(v for values in grouped.values() if len(values) >= 24 for v in values)
            reference['efficiency' if kind == 'inverter' else 'load_kw'] = samples[math.ceil(.9 * len(samples)) - 1] if kind == 'inverter' else median(days)
    if len(cache) > 1000:
        cache = {}
    cache[key] = reference
    platform._comparison_reference_cache = cache
    return reference


def device_comparison(platform, kind, identity, row):
    at = timestamp(row['as_of'])
    snapshot = {k: {name: r for name, r in rows.items() if r.get('as_of') == row['as_of']}
                for k, rows in platform.data.previous.items()}
    # A missing inverter must invalidate plant energy balance, not reduce the sum.
    if kind == 'meter' and len(snapshot.get('inverter', {})) != platform.source.sim.N:
        snapshot['inverter'] = {}
    reference = historical_reference(platform, kind, identity, at)
    if kind == 'emi':
        from vsf_sim.solar import sun_position, irradiance
        plant = platform.source.plant
        zenith, azimuth = sun_position(at - 150, plant['station']['latitude'], plant['station']['longitude'])
        _, clear = irradiance(zenith, azimuth, 1, plant['array']['tilt_deg'], plant['array']['azimuth_deg'], plant['array']['albedo'])
        reference['clear_sky_w_m2'] = float(clear)
        inverters = snapshot.get('inverter', {})
        capacity = platform.source.sim.N * plant['array']['strings_per_inverter'] * plant['array']['modules_per_string'] * plant['module']['pmax_w'] / 1000
        if len(inverters) == platform.source.sim.N and all(r.get('state_code') == 512 and r.get('ac_power_kw') is not None
                and not (r.get('strings_summary') or {}).get('low') for r in inverters.values()):
            ac = sum(r['ac_power_kw'] for r in inverters.values())
            pr = plant_comparison(platform,dict(as_of=row['as_of'],ac_power_kw=ac,irradiance_w_m2=row.get('irradiance_w_m2')),capacity)['baseline']['pr']
            reference['inferred_irradiance_w_m2'] = ac / (capacity * pr) * 1000 if pr else None
    if kind == 'ess':
        previous = platform.data.latest('ess', identity, at - 300)
        if previous and timestamp(previous['as_of']) == at - 300 and previous.get('soc') is not None:
            soc = previous['soc']
            hour = datetime.fromtimestamp(at, TZ).hour + datetime.fromtimestamp(at, TZ).minute / 60
            # Approved dummy schedule; interval-ending boundary values follow source.
            desired = 250 if 10.5 < hour <= 14.5 else -300 if 19 < hour <= 22 else 0
            efficiency, minimum, maximum = .95, .12, .98
            expected = min(desired, max(0, (maximum - soc) * 1000 * 12 / efficiency)) if desired > 0 else max(desired, -max(0, (soc - minimum) * 1000 * efficiency * 12))
            reference = dict(schedule_kw=expected, soc=soc + (expected * efficiency if expected >= 0 else expected / efficiency) / 12 / 1000)
    return compare(kind, row, snapshot, reference)


def plant_comparison(platform, row, capacity):
    at = timestamp(row['as_of'])
    day = int(datetime.fromtimestamp(at, TZ).replace(hour=0, minute=0, second=0, microsecond=0).timestamp())
    cache = getattr(platform, '_plant_pr_cache', None)
    if cache is None or cache[0] != day:
        start = day - 14 * 86400
        irradiance = {t:r['irradiance_w_m2'] for t,r in platform.data.series('emi','EMI-01',start,day-1)
                      if r.get('irradiance_w_m2') is not None and r['irradiance_w_m2'] >= 300}
        points = defaultdict(list)
        for inv in range(1, platform.source.sim.N+1):
            for t,r in platform.data.series('inverter',f'INV-{inv:02d}',start,day-1):
                if t in irradiance and r.get('state_code') == 512 and r.get('ac_power_kw') is not None:
                    points[t].append(r['ac_power_kw'])
        daily = defaultdict(list)
        for t, powers in points.items():
            if len(powers) == platform.source.sim.N:
                date = datetime.fromtimestamp(t,TZ).date()
                daily[date].append((sum(powers), irradiance[t]))
        ratios = sorted(sum(p for p,g in samples)/(sum(g for p,g in samples)/1000*capacity)
                        for samples in daily.values() if len(samples) >= 24)
        pr = ratios[math.ceil(.9*len(ratios))-1] if len(ratios) >= 3 else None
        platform._plant_pr_cache = (day, pr)
    pr = platform._plant_pr_cache[1]
    return compare('plant',row,{},dict(pr=pr,capacity_kwp=capacity))
