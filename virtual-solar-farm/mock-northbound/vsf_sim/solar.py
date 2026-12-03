"""Sun position (NOAA approximation), clear-sky irradiance and plane-of-array transposition."""
import numpy as np

D2R = np.pi / 180.0


def sun_position(epoch_s, lat, lon):
    """Return (zenith_deg, azimuth_deg) for UTC epoch seconds. Azimuth is clockwise from north."""
    jd = epoch_s / 86400.0 + 2440587.5
    T = (jd - 2451545.0) / 36525.0
    L0 = (280.46646 + T * (36000.76983 + T * 0.0003032)) % 360
    M = 357.52911 + T * (35999.05029 - 0.0001537 * T)
    e = 0.016708634 - T * (0.000042037 + 0.0000001267 * T)
    Mr = M * D2R
    C = (np.sin(Mr) * (1.914602 - T * (0.004817 + 0.000014 * T))
         + np.sin(2 * Mr) * (0.019993 - 0.000101 * T) + np.sin(3 * Mr) * 0.000289)
    omega = 125.04 - 1934.136 * T
    lam = (L0 + C - 0.00569 - 0.00478 * np.sin(omega * D2R)) * D2R
    eps0 = 23 + (26 + (21.448 - T * (46.815 + T * (0.00059 - T * 0.001813))) / 60) / 60
    eps = (eps0 + 0.00256 * np.cos(omega * D2R)) * D2R
    decl = np.arcsin(np.sin(eps) * np.sin(lam))
    y = np.tan(eps / 2) ** 2
    L0r = L0 * D2R
    eot = 4 / D2R * (y * np.sin(2 * L0r) - 2 * e * np.sin(Mr) + 4 * e * y * np.sin(Mr) * np.cos(2 * L0r)
                     - 0.5 * y * y * np.sin(4 * L0r) - 1.25 * e * e * np.sin(2 * Mr))
    utc_min = (epoch_s % 86400) / 60.0
    tst = utc_min + eot + 4 * lon
    ha = (tst / 4 - 180) * D2R
    latr = lat * D2R
    cosz = np.sin(latr) * np.sin(decl) + np.cos(latr) * np.cos(decl) * np.cos(ha)
    zen = np.arccos(np.clip(cosz, -1, 1))
    az = (np.arctan2(np.sin(ha), np.cos(ha) * np.sin(latr) - np.tan(decl) * np.cos(latr)) / D2R + 180) % 360
    return zen / D2R, az


def irradiance(zen_deg, az_deg, clear_index, tilt_deg, surf_az_deg, albedo):
    """Haurwitz clear sky scaled by a clear-sky index, Erbs split, isotropic transposition.
    Returns (ghi, poa) in W/m2."""
    cz = np.cos(zen_deg * D2R)
    up = cz > 0.01
    czc = np.where(up, cz, 1.0)
    ghi_cs = np.where(up, 1098.0 * czc * np.exp(-0.057 / czc), 0.0)
    ghi = ghi_cs * clear_index
    kt = np.clip(np.where(up, ghi / (1361.0 * np.maximum(czc, 0.05)), 0), 0, 1)
    df = np.where(kt <= 0.22, 1 - 0.09 * kt,
                  np.where(kt <= 0.8, 0.9511 - 0.1604 * kt + 4.388 * kt**2 - 16.638 * kt**3 + 12.336 * kt**4, 0.165))
    dhi = ghi * df
    dni = np.clip(np.where(up, (ghi - dhi) / np.maximum(czc, 0.05), 0), 0, 1050)
    b = tilt_deg * D2R
    cos_aoi = cz * np.cos(b) + np.sin(zen_deg * D2R) * np.sin(b) * np.cos((az_deg - surf_az_deg) * D2R)
    poa = dni * np.clip(cos_aoi, 0, None) + dhi * (1 + np.cos(b)) / 2 + ghi * albedo * (1 - np.cos(b)) / 2
    return ghi, np.where(up, poa, 0.0)
