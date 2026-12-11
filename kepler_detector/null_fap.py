"""FAP rápida por desplazamiento de segmentos (la misma prueba que fap_v2.py, con menos realizaciones).

Para señales de período largo, el suelo de ruido de la curva invertida se queda corto: la
variabilidad de estrellas F/subgigantes fabrica "tránsitos" de 10-20 de SNR a cientos de días.
Aquí se quitan los tránsitos del candidato, cada segmento (trimestre) se mueve a un instante al
azar dentro del baseline y se busca con BLS en la misma ventana de períodos. Si el ruido así
barajado alcanza a menudo el máximo de los datos reales, la señal no destaca: FAP alta."""
import numpy as np
from astropy.timeseries import BoxLeastSquares

MIN_PERIOD_DAYS = 50.0   # Por debajo, el suelo de ruido invertido ya funciona bien.
REALIZATIONS = 20
MAX_FAP = 0.25           # Con 20 realizaciones: más de ~5 nulos >= la señal real => ruido.
# Con 20 realizaciones la FAP varía mucho: KIC 2166605 dio 0.19 (pasa) y 0.56 con 100. Si cae en
# la zona dudosa se completan hasta EXTENDED antes de decidir; lo claro sigue costando 20.
AMBIGUOUS = (0.10, 0.40)
EXTENDED = 100
BIN_DAYS = 1 / 24


def _bin(t, f):
    k = np.floor((t - t.min()) / BIN_DAYS).astype(int)
    n = np.bincount(k)
    ok = n > 0
    return np.bincount(k, t)[ok] / n[ok], np.bincount(k, f)[ok] / n[ok]


def _clip(t, f, sigma=7.0):
    r = f - np.median(f)
    s = 1.4826 * np.median(np.abs(r))
    # Sólo hacia arriba (fulguraciones, rayos cósmicos): un tránsito profundo nunca se recorta.
    ok = r < sigma * s if s > 0 else np.ones(len(f), dtype=bool)
    return t[ok], f[ok]


def _max_snr(t, f, periods, durations):
    t, f = _bin(*_clip(t, f))
    scatter = 1.4826 * np.median(np.abs(f - np.median(f)))
    if len(t) < 50 or not scatter > 0:
        return float('nan')
    result = BoxLeastSquares(t, f, dy=np.full(len(f), scatter)).power(periods, durations, objective='snr')
    return float(np.nanmax(result.depth_snr))


def null_fap(curve, period, epoch, duration, realizations=REALIZATIONS, seed=0, extended=EXTENDED):
    """(fap, mediana de los nulos). period/epoch/duration en días; NaN si no se puede medir.
    Si tras `realizations` la FAP queda en AMBIGUOUS, sigue hasta `extended` realizaciones."""
    nan = (float('nan'), float('nan'))
    t, f, seg = (np.asarray(a) for a in (curve.time, curve.flux, curve.segment))
    ok = np.isfinite(t) & np.isfinite(f)
    t, f, seg = t[ok], f[ok], seg[ok]
    if len(t) < 200 or not (period > 0 and duration > 0):
        return nan
    base0, base1 = t.min(), t.max()
    high = min(1.45 * period, (base1 - base0) / 2)
    low = 0.65 * period
    if high <= low:
        return nan
    durations = np.unique(np.round(np.clip(duration * np.array([0.6, 0.8, 1.0, 1.25]), 0.08, 1.2), 3))
    durations = durations[durations < low]
    if not len(durations):
        return nan
    step = durations.min() / (high * (base1 - base0)) / 2  # Deriva < media duración en todo el baseline.
    periods = np.sort(1 / np.arange(1 / high, 1 / low, step))
    real = _max_snr(t, f, periods, durations)
    if not np.isfinite(real):
        return nan
    phase = np.abs(((t - epoch + period / 2) % period) - period / 2)
    out = phase > max(1.0, 1.5 * duration)
    pieces = [(t[out & (seg == s)], f[out & (seg == s)]) for s in np.unique(seg)]
    pieces = [(pt, pf) for pt, pf in pieces if len(pt) >= 50]
    if len(pieces) < 2:
        return nan
    rng = np.random.default_rng(seed)
    nulls = []

    def draw(count):
        for _ in range(count):
            times, fluxes = [], []
            for pt, pf in pieces:
                span = pt.max() - pt.min()
                times.append(pt + rng.uniform(base0, max(base0, base1 - span)) - pt.min())
                fluxes.append(pf)
            tt, ff = np.concatenate(times), np.concatenate(fluxes)
            order = np.argsort(tt)
            value = _max_snr(tt[order], ff[order], periods, durations)
            if np.isfinite(value):
                nulls.append(value)

    def fap():
        values = np.array(nulls)
        return float((np.sum(values >= real) + 1) / (len(values) + 1))

    draw(realizations)
    if not nulls:
        return nan
    if extended > realizations and AMBIGUOUS[0] <= fap() <= AMBIGUOUS[1]:
        draw(extended - realizations)
    return fap(), float(np.median(nulls))
