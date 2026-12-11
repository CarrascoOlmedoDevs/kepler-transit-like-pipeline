r"""
KIC 6881353 — ¿la señal de 233,95 d es real o ruido?
Línea 1: probabilidad de falsa alarma (FAP) con curvas barajadas por trimestres e invertidas.
         Inyección-recuperación de un tránsito de 63 ppm / 12,2 h a 234 d.
Línea 2: robustez (ventana de detrending 2/3/5 d, PDCSAP vs SAP) y sistemáticas cerca de cada tránsito.

Uso:  .venv\Scripts\python.exe -u fap_kic6881353.py
"""
import time, functools, warnings
import numpy as np
import lightkurve as lk
from astropy.timeseries import BoxLeastSquares

warnings.filterwarnings("ignore")
print = functools.partial(print, flush=True)
T_START = time.time()
def ts(): return f"[{time.time()-T_START:.0f} s]"

P0, T00, DUR0, DEPTH0 = 233.94975552017507, 349.89510359109715, 12.2304 / 24, 62.7e-6
PMIN, PMAX = 150.0, 300.0
DURS = np.array([0.30, 0.40, 0.50, 0.60])
N_PERM, N_INJ = 100, 40
RNG = np.random.default_rng(1)

try:
    from wotan import flatten as wflat
    HAVE_WOTAN = True
except Exception:
    HAVE_WOTAN = False
print(f"wotan disponible: {HAVE_WOTAN} (si no, mediana móvil)")

def detrend(t, f, window):
    if HAVE_WOTAN:
        return wflat(t, f, method="biweight", window_length=window)
    import pandas as pd
    s = pd.Series(f, index=pd.to_datetime(t, unit="D"))
    med = s.rolling(f"{int(window*24)}h", center=True, min_periods=5).median().values
    return f / med

# ---------- datos ----------
print("Descargando curvas de Kepler...", ts())
coll = lk.search_lightcurve("KIC 6881353", author="Kepler", cadence="long").download_all(quality_bitmask="default")
segs = []
for lc in coll:
    t = lc.time.value
    d = {"q": lc.quarter, "t": t,
         "pdc": lc.pdcsap_flux.value / np.nanmedian(lc.pdcsap_flux.value),
         "sap": lc.sap_flux.value / np.nanmedian(lc.sap_flux.value),
         "qual": lc.quality.value}
    segs.append(d)
print(f"{len(segs)} trimestres", ts())

def build(kind="pdc", window=3.0, segorder=None, invert=False):
    T, F = [], []
    order = segorder if segorder is not None else range(len(segs))
    for k, s in enumerate(segs):
        src = segs[order[k]]
        f = src[kind].copy()
        # barajado: se colocan los flujos del trimestre 'src' en los tiempos del trimestre 's'
        n = min(len(f), len(s["t"]))
        t = s["t"][:n]; f = f[:n]
        ok = np.isfinite(t) & np.isfinite(f)
        t, f = t[ok], f[ok]
        fl = detrend(t, f, window)
        T.append(t); F.append(fl)
    t = np.concatenate(T); f = np.concatenate(F)
    ok = np.isfinite(f)
    t, f = t[ok], f[ok]
    if invert: f = 2 - f
    # recorte 7 sigma
    r = f - np.median(f); s = 1.4826 * np.median(np.abs(r))
    ok = np.abs(r) < 7 * s
    return t[ok], f[ok]

PERIODS = None
def bin1h(t, f, w=1/24):
    k = np.floor((t - t.min()) / w).astype(int)
    n = np.bincount(k); ok = n > 0
    return (np.bincount(k, t)[ok] / n[ok]), (np.bincount(k, f)[ok] / n[ok])

def bls_max(t, f, pmin=PMIN, pmax=PMAX):
    global PERIODS
    t, f = bin1h(t, f)
    bls = BoxLeastSquares(t, f, dy=np.full(len(f), 1.4826*np.median(np.abs(f-np.median(f)))))
    if PERIODS is None:
        base = t.max() - t.min()
        df = DURS.min() / (pmax * base) / 2          # deriva de fase < media duración en todo el baseline
        freqs = np.arange(1 / pmax, 1 / pmin, df)
        PERIODS = np.sort(1 / freqs)
        print(f"Rejilla BLS: {len(PERIODS)} periodos")
    res = bls.power(PERIODS, DURS, objective="snr")
    i = np.argmax(res.depth_snr)
    return res.depth_snr[i], res.period[i], res, bls

def snr_at(t, f, P=P0, T0=T00, dur=DUR0):
    bls = BoxLeastSquares(t, f, dy=np.full(len(f), 1.4826*np.median(np.abs(f-np.median(f)))))
    st = bls.compute_stats(P, dur, T0)
    d, e = st["depth"]
    return d / e, d

# ---------- señal real ----------
t, f = build()
snr_obs, d_obs = snr_at(t, f)
mx, pmx, _, _ = bls_max(t, f)
print(f"\nSEÑAL REAL: SNR en 233,95 d = {snr_obs:.2f}, profundidad = {d_obs*1e6:.0f} ppm", ts())
print(f"Máximo BLS {PMIN:.0f}-{PMAX:.0f} d: SNR {mx:.2f} a P = {pmx:.2f} d")
SNR_REF = mx  # se compara el máximo de la búsqueda con los máximos de las pruebas nulas

# ---------- línea 2: robustez ----------
print("\n--- ROBUSTEZ ---")
for kind in ("pdc", "sap"):
    for w in (2.0, 3.0, 5.0):
        tt, ff = build(kind, w)
        s, d = snr_at(tt, ff)
        print(f"{kind.upper():4s} ventana {w:.0f} d: SNR {s:5.2f}  profundidad {d*1e6:5.0f} ppm")

print("\n--- SISTEMÁTICAS CERCA DE CADA TRÁNSITO (±1 d) ---")
for n in range(-1, 8):
    tc = T00 + n * P0
    for s in segs:
        tt = s["t"]
        if np.nanmin(tt) - 1 < tc < np.nanmax(tt) + 1:
            m = np.abs(tt - tc) < 1.0
            q = s["qual"][m].astype(int)
            gaps = np.diff(np.sort(tt[m & np.isfinite(tt)])) if m.sum() > 1 else np.array([9])
            edge = min(tc - np.nanmin(tt), np.nanmax(tt) - tc)
            flags = sorted({b for b in range(20) for v in q if v & (1 << b)})
            print(f"Q{s['q']:2d} tc={tc:8.2f}  puntos={m.sum():3d}  hueco máx={gaps.max()*24:5.1f} h  "
                  f"a {edge:5.1f} d del borde  bits de calidad: {flags or '-'}")

# ---------- línea 1: FAP ----------
print(f"\n--- FAP: {N_PERM} barajados de trimestres + curva invertida ---", ts())
null = []
n = len(segs)
for k in range(N_PERM):
    perm = RNG.permutation(n)
    tt, ff = build(segorder=perm, invert=bool(k % 2))
    null.append(bls_max(tt, ff)[0])
    if (k + 1) % 10 == 0:
        a = np.array(null)
        print(f"  {k+1}/{N_PERM}: máx nulo mediana {np.median(a):.2f}, p95 {np.percentile(a,95):.2f}, "
              f"FAP provisional {(a >= SNR_REF).mean():.3f}", ts())
null = np.array(null)
fap = (np.sum(null >= SNR_REF) + 1) / (len(null) + 1)
print(f"\nFAP = {fap:.3f}  (fracción de pruebas nulas con SNR máx >= {SNR_REF:.2f})")
print(f"Nulos: mediana {np.median(null):.2f}, p90 {np.percentile(null,90):.2f}, "
      f"p99 {np.percentile(null,99):.2f}, máx {null.max():.2f}")

# ---------- inyección-recuperación ----------
print(f"\n--- INYECCIÓN de {DEPTH0*1e6:.0f} ppm / {DUR0*24:.1f} h a {P0:.2f} d ({N_INJ} veces) ---", ts())
t, f = build()
mask = np.abs(((t - T00 + P0/2) % P0) - P0/2) < 1.0      # quitar los tránsitos reales
t, f = t[~mask], f[~mask]
rec, snrs = 0, []
for k in range(N_INJ):
    T0i = RNG.uniform(t.min(), t.min() + P0)
    ph = np.abs(((t - T0i + P0/2) % P0) - P0/2)
    fi = f - DEPTH0 * (ph < DUR0 / 2)
    s, d = snr_at(t, fi, P0, T0i)
    mxi, pmi, _, _ = bls_max(t, fi)
    ok = abs(pmi - P0) < 1.0
    rec += ok; snrs.append(s)
print(f"Recuperada como pico máximo: {rec}/{N_INJ} ({100*rec/N_INJ:.0f} %)")
print(f"SNR inyectada: mediana {np.median(snrs):.2f} (16-84 %: {np.percentile(snrs,16):.2f}-{np.percentile(snrs,84):.2f})")

print("\n=========== VEREDICTO ===========")
if fap < 0.01:
    print(f"FAP {fap:.3f} < 1 %: la señal es estadísticamente significativa.")
elif fap < 0.05:
    print(f"FAP {fap:.3f}: marginal (1-5 %). Ni descartar ni dar por buena.")
else:
    print(f"FAP {fap:.3f} >= 5 %: compatible con ruido -> archivar como falsa alarma probable.")
print("FIN", ts())
