"""Source-backed field assets and private, observation-only flight checks."""
import json
import math

from .clock import iso, timestamp


def finite(value):
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def forecast_public(row):
    """Normalize an already publication-filtered forecast; allowlist public fields."""
    def value(public, raw, factor=1):
        number = finite(row.get(public)) if public in row else finite(row.get(raw))
        return number if public in row or number is None else number * factor
    return dict(time=row.get('time', row.get('valid_at')), issued_at=row.get('issued_at'),
                rain_probability=value('rain_probability', 'rain_prob', .01),
                cloud_cover=value('cloud_cover', 'cloud_pct', .01),
                wind_speed_m_s=value('wind_speed_m_s', 'wind'),
                rain_mm=value('rain_mm', 'rain_mm'),
                irradiance_forecast_w_m2=value('irradiance_forecast_w_m2', 'irradiance_forecast_w_m2'))


def fresh(row, at):
    label = row.get('ts') or row.get('as_of') or row.get('time')
    try:
        return 0 <= at - timestamp(label) <= 600
    except (TypeError, ValueError):
        return False


class FieldOpsMixin:
    def field_assets(self):
        bundle = getattr(self.source, 'bundle', None)
        if bundle is None:
            return None
        state = self.db.get_meta('field_asset_state', {})
        busy = {task['asset_id'] for task in self._objects('tasks') if task['status'] == 'in_progress'}
        result = []
        changed = False
        for raw in bundle.rows('field_assets'):
            identity = raw['asset_id']
            if identity not in state:
                # Explicit simulated operational state, persisted for replay/checkpoints.
                state[identity] = dict(battery=.86 if raw['type'] == 'drone' else .9,
                                       status='available', location=raw.get('home'))
                changed = True
            operational = state[identity]
            capabilities = raw.get('capabilities') or []
            if isinstance(capabilities, str):
                capabilities = json.loads(capabilities)
            home = raw.get('home')
            inverter = home[4:] if home and home.startswith('row-INV-') else None
            assigned = sorted(key for key, item in self.resources.items()
                              if item['type'] == 'string' and inverter and key.startswith(inverter + '.'))
            result.append(dict(asset_id=identity, type=raw['type'], model=raw.get('model'),
                               capabilities=capabilities, home=home, max_wind_m_s=raw.get('max_wind_m_s'),
                               battery=operational.get('battery'),
                               status='busy' if identity in busy else operational.get('status', 'available'),
                               location=operational.get('location', home), assigned_rows=assigned,
                               operational_state_source='simulated'))
        if changed:
            self.db.set_meta('field_asset_state', state)
        return result

    def check_drone_start(self, task, at):
        if task.get('type') != 'drone_inspection':
            return True, None
        provider = getattr(self.source, 'field_weather_at', None)
        bundle = getattr(self.source, 'bundle', None)
        if provider is not None:
            weather = provider(at) or {}
            emi = weather
        elif bundle is not None:
            observed = bundle.weather_at(at)
            weather = observed[0] if observed else {}
            identity = next((key for key, item in self.resources.items() if item['type'] == 'emi'), 'EMI-01')
            emi = self.data.latest('emi', identity, at) or {}
        elif not getattr(self.source, 'data_dir', None):
            # The legacy simulator's current sample is observed; never inspect future slices.
            date, index = self.source.sim.index(at)
            sample = self.source.sim.day(date).weather
            weather = dict(ts=iso(at), rain_mm=sample['rain_mm_h'][index]/60,
                           condition='light_rain' if sample['rain_mm_h'][index] > 0 else 'clear',
                           wind_speed_m_s=sample['ws'][index])
            emi = weather
        else:
            return False, 'Flight weather is unavailable: no current rain observation.'
        if not fresh(weather, at):
            return False, 'Flight weather is unavailable or older than 10 minutes.'
        if not fresh(emi, at) or emi.get('online') is False:
            return False, 'Flight wind observation is unavailable or older than 10 minutes.'
        wind = finite(emi.get('wind_speed_m_s', emi.get('wind_speed')))
        if wind is None or wind < 0:
            return False, 'Flight wind speed is unavailable.'
        rain = finite(weather.get('rain_mm'))
        condition = weather.get('condition')
        if rain is None or rain < 0 or condition not in {'clear','partly_cloudy','cloudy','overcast','light_rain','heavy_rain','thunderstorm','haze'}:
            return False, 'Flight precipitation observation is unavailable.'
        if rain > 0 or condition in {'light_rain','heavy_rain','thunderstorm'}:
            return False, 'Drone flight is blocked by observed rain.'
        gust = finite(weather.get('gust_m_s'))
        if 'gust_m_s' in weather and (gust is None or gust < 0):
            return False, 'Flight gust observation is unavailable.'
        assets = self.field_assets()
        asset = next((row for row in assets or [] if row['asset_id'] == task.get('asset_id')), None)
        limit = finite(asset.get('max_wind_m_s')) if asset else None
        limit = min(limit, 8) if limit is not None and limit > 0 else 8
        if wind > limit or gust is not None and gust > limit:
            return False, f'Drone flight is blocked by wind or gusts above {limit:g} m/s.'
        return True, None
