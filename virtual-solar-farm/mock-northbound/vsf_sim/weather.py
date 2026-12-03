"""Deterministic daily weather for a humid equatorial site: mostly sunny mornings,
passing cumulus, afternoon thunderstorms on some days, 1-minute resolution."""
import hashlib
import numpy as np

REGIMES = ["clear", "partly", "partly_dry", "convective", "overcast"]


def rng_for(*keys):
    h = hashlib.sha256("|".join(map(str, keys)).encode()).digest()
    return np.random.default_rng(int.from_bytes(h[:8], "little"))


def smooth_noise(r, n, corr_steps):
    """Value noise in [0,1] with roughly corr_steps correlation length."""
    knots = r.random(n // corr_steps + 3)
    x = np.arange(n) / corr_steps
    i = np.floor(x).astype(int)
    f = x - i
    f = f * f * (3 - 2 * f)
    return knots[i] * (1 - f) + knots[i + 1] * f


def weather_day(seed, date_iso, steps, step_s, regime=None):
    r = rng_for(seed, "wx", date_iso)
    if regime is None:
        regime = r.choice(["clear", "partly", "convective", "overcast"], p=[0.18, 0.47, 0.28, 0.07])
    h = np.arange(steps) * step_s / 3600.0
    base, amp = {"clear": (0.08, 0.16), "partly": (0.3, 0.75), "partly_dry": (0.26, 0.66),
                 "convective": (0.2, 0.6), "overcast": (0.72, 0.35)}[regime]
    slow = smooth_noise(r, steps, max(1, 900 // step_s))
    fast = smooth_noise(r, steps, max(1, 240 // step_s))
    # cumulus build up after late morning
    diurnal = np.clip((h - 9.5) / 3.0, 0, 1) * 0.15
    cloud = np.clip(base + diurnal + amp * (0.6 * slow + 0.4 * fast - 0.5), 0, 1)
    rain = np.zeros(steps)
    storm = None
    if regime == "convective":
        s0 = float(np.clip(r.normal(15.2, 0.8), 13.0, 17.5))
        dur = float(r.uniform(1.0, 2.3))
        ramp = np.clip(np.minimum((h - (s0 - 0.6)) / 0.6, ((s0 + dur + 0.5) - h) / 0.5), 0, 1)
        cloud = np.maximum(cloud, 0.97 * ramp)
        inside = (h >= s0) & (h <= s0 + dur)
        rain[inside] = r.uniform(8, 30) * (0.6 + 0.4 * fast[inside])
        storm = (s0, s0 + dur)
    elif regime == "overcast":
        wet = (h > 10) & (h < 16) & (slow > 0.55)
        rain[wet] = 2.0 * slow[wet]
    if regime == "clear":
        cloud = cloud * 0.5
    haze = 0.8 + 0.04 * (slow - 0.5)  # humid equatorial aerosol / water-vapour haze
    clear_index = haze * np.clip(1 - 0.8 * cloud ** 2.2 - 0.08 * fast * cloud, 0.08, 1.02)
    ta = 24.6 + 8.2 * np.clip(np.sin(np.pi * (h - 7.0) / 14.5), 0, None) - 1.2 * cloud
    if storm:
        cool = np.clip(np.minimum((h - storm[0]) / 0.4, 1), 0, 1) * np.exp(-np.clip(h - storm[1], 0, None) / 2.5)
        ta = ta - 4.5 * cool * (h >= storm[0])
    ta += {"clear": 0.4, "overcast": -1.6}.get(regime, 0.0)
    ws = np.clip(1.2 + 1.6 * np.clip(np.sin(np.pi * (h - 8) / 12), 0, None) + 1.2 * (fast - 0.5), 0.2, None)
    if storm:
        ws = ws + 6.0 * ((h >= storm[0] - 0.2) & (h <= storm[0] + 0.5))
    wd = (210 + 60 * (slow - 0.5) + 25 * (fast - 0.5)) % 360
    return {"regime": regime, "cloud": cloud, "clear_index": clear_index, "rain_mm_h": rain,
            "ta": ta, "ws": ws, "wd": wd, "storm": storm}
