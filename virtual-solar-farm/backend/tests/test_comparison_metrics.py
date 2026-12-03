import pytest

from vsf_platform.comparison_metrics import compare


def test_inverter_peer_power_and_temperature_are_realtime():
    snapshot = {'inverter': {'a': {'state_code': 512, 'ac_power_kw': 100, 'internal_temp_c': 48},
                             'b': {'state_code': 512, 'ac_power_kw': 80, 'internal_temp_c': 80},
                             'c': {'state_code': 513, 'ac_power_kw': 1, 'internal_temp_c': 48}}}
    result = compare('inverter', snapshot['inverter']['b'], snapshot, {'efficiency': .983})
    assert result['delta']['peer_power_ratio'] == pytest.approx(80 / 90)
    assert result['delta']['temp_delta_c'] == 32
    assert result['baseline']['efficiency'] == .983


def test_meter_balances_at_night_without_percentage_explosion():
    snapshot = {'inverter': {'a': {'ac_power_kw': 0}},
                'ess': {'e': {'power_kw': -300}},
                'ac_distribution': {'l': {'active_power_kw': 2.5}}}
    result = compare('meter', {'active_power_kw': 297.5}, snapshot, {})
    assert result['delta']['balance_residual_pct'] == 0
    assert result['baseline']['expected_power_kw'] == 297.5
    snapshot['inverter']['a']['ac_power_kw'] = None
    assert compare('meter', {'active_power_kw': 297.5}, snapshot, {})['delta']['balance_residual_pct'] is None


def test_plant_expected_uses_ac_and_normalizes_watts():
    result = compare('plant', {'ac_power_kw': 1100, 'irradiance_w_m2': 500}, {},
                     {'pr': .8, 'capacity_kwp': 2756.16})
    assert result['baseline']['expected_ac_kw'] == pytest.approx(1102.464)


def test_night_emi_ratio_and_missing_reference_stay_unknown():
    result = compare('emi', {'irradiance_w_m2': 0}, {}, {'clear_sky_w_m2': 0})
    assert result['delta']['clear_sky_index'] is None
    result = compare('inverter', {'efficiency': .96}, {}, {})
    assert result['delta']['efficiency_delta'] is None


def test_efficiency_delta_is_percentage_points_and_load_is_night_valid():
    result = compare('inverter', {'efficiency': .963}, {}, {'efficiency': .983})
    assert result['delta']['efficiency_delta'] == pytest.approx(-2)
    result = compare('ac_distribution', {'active_power_kw': 4.5}, {}, {'load_kw': 2.5})
    assert result['delta']['load_delta_kw'] == 2


def test_historical_plant_reference_requires_three_covered_complete_days():
    from types import SimpleNamespace
    from vsf_platform.clock import timestamp
    from vsf_platform.comparison_metrics import plant_comparison
    at = timestamp('2026-12-05T12:00:00+08:00')
    records = {}
    for day in range(1, 4):
        for point in range(24):
            ts = at - day * 86400 + point * 300
            records[ts] = {'INV-01': {'state_code': 512, 'ac_power_kw': 400}}
    class Data:
        def series(self, kind, identity, start, end):
            return [(t, {'irradiance_w_m2': 500} if kind == 'emi' else rows[identity])
                    for t, rows in records.items() if start <= t <= end]
    platform = SimpleNamespace(data=Data(), source=SimpleNamespace(sim=SimpleNamespace(N=1)))
    result = plant_comparison(platform, {'as_of':'2026-12-05T12:00:00+08:00', 'ac_power_kw':400, 'irradiance_w_m2':500}, 1000)
    assert result['baseline']['pr'] == pytest.approx(.8)
    assert result['baseline']['expected_ac_kw'] == pytest.approx(400)
