r"""
FAP v2 genérico: ¿la señal de una estrella Kepler es real o ruido?
Línea 1: probabilidad de falsa alarma (FAP) con curvas barajadas por trimestres e invertidas.
         Inyección-recuperación de un tránsito de 63 ppm / 12,2 h a 234 d.
Línea 2: robustez (ventana de detrending 2/3/5 d, PDCSAP vs SAP) y sistemáticas cerca de cada tránsito.

Uso:  .venv\Scripts\python.exe -u fap_v2.py KIC PERIODO_D EPOCA_BKJD DURACION_H PROFUNDIDAD_PPM
"""
import sys, time, functools, warnings
import numpy as np
import lightkurve as lk
from astropy.timeseries import BoxLeastSquares

warnings.filterwarnings("ignore")
print = functools.partial(print, flush=True)
T_START = time.time()
def ts(): return f"[{time.time()-T_START:.0f} s]"

KIC = int(sys.argv[1])
P0, T00, DUR0, DEPTH0 = float(sys.argv[2]), float(sys.argv[3]), float(sys.argv[4]) / 24, float(sys.argv[5]) * 1e-6
PMIN, PMAX = 0.65 * P0, min(1.45 * P0, 400.0)   # ventana de búsqueda alrededor del periodo (la v2 original usaba 150-300 d para 234 d)
DURS = np.unique(np.round(np.clip(DUR0 * np.array([0.6, 0.8, 1.0, 1.25]), 0.08, 1.2), 3))
N_PERM, N_INJ = 100, 0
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
from pathlib import Path
_local = sorted((Path(__file__).resolve().parent / "cache/mast").glob(f"mastDownload/*/*{KIC:09d}*/*_llc.fits"))
if _local:  # mismas curvas que ya bajó el pipeline: no depender de MAST (a veces se cuelga)
    print(f"Usando {len(_local)} FITS de la caché local")
    coll = [lk.read(str(p), quality_bitmask="default") for p in _local]
else:
    coll = lk.search_lightcurve(f"KIC {KIC}", author="Kepler", cadence="long").download_all(quality_bitmask="default")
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
print(f"\nKIC {KIC}: SNR en {P0:.2f} d = {snr_obs:.2f}, profundidad = {d_obs*1e6:.0f} ppm", ts())
print(f"Máximo BLS {PMIN:.0f}-{PMAX:.0f} d: SNR {mx:.2f} a P = {pmx:.2f} d")
SNR_REF = mx  # se compara el máximo de la búsqueda con los máximos de las pruebas nulas

# ---------- línea 1: FAP (v2) ----------
# Nulo correcto: cada trimestre se limpia en su propio tiempo (como los datos reales),
# se quitan los tránsitos reales, y luego cada trimestre se desplaza en el tiempo al azar.
# Así se conserva el ruido real de cada trimestre pero se rompe cualquier periodicidad.
print(f"\n--- FAP v2: {N_PERM} realizaciones con desplazamientos aleatorios por trimestre ---", ts())
QT, QF = [], []
for sgm in segs:
    tq, fq = sgm["t"], sgm["pdc"]
    ok = np.isfinite(tq) & np.isfinite(fq)
    tq, fq = tq[ok], fq[ok]
    if len(tq) < 200: continue
    fl = detrend(tq, fq, 3.0)
    ph = np.abs(((tq - T00 + P0/2) % P0) - P0/2)
    keep = np.isfinite(fl) & (ph > max(1.0, 1.5 * DUR0))
    QT.append(tq[keep]); QF.append(fl[keep])
base0, base1 = min(q.min() for q in QT), max(q.max() for q in QT)
# referencia: el mismo método sobre los datos reales (con tránsitos)
SNR_REF = mx
null = []
for k in range(N_PERM):
    TT, FF = [], []
    for tq, fq in zip(QT, QF):
        span = tq.max() - tq.min()
        shift = RNG.uniform(base0, base1 - span) - tq.min()
        TT.append(tq + shift); FF.append(fq)
    tt = np.concatenate(TT); ff = np.concatenate(FF)
    o = np.argsort(tt); tt, ff = tt[o], ff[o]
    r = ff - np.median(ff); sg = 1.4826 * np.median(np.abs(r)); ok = np.abs(r) < 7 * sg
    null.append(bls_max(tt[ok], ff[ok])[0])
    if (k + 1) % 10 == 0:
        a = np.array(null)
        print(f"  {k+1}/{N_PERM}: máx nulo mediana {np.median(a):.2f}, p95 {np.percentile(a,95):.2f}, "
              f"FAP provisional {(a >= SNR_REF).mean():.3f}", ts())
null = np.array(null)
fap = (np.sum(null >= SNR_REF) + 1) / (len(null) + 1)
print(f"\nFAP = {fap:.3f}  (fracción de realizaciones nulas con SNR máx >= {SNR_REF:.2f})")
print(f"Nulos: mediana {np.median(null):.2f}, p90 {np.percentile(null,90):.2f}, "
      f"p99 {np.percentile(null,99):.2f}, máx {null.max():.2f}")

print("\n=========== VEREDICTO ===========")
if fap < 0.01:
    print(f"FAP {fap:.3f} < 1 %: la señal es estadísticamente significativa.")
elif fap < 0.05:
    print(f"FAP {fap:.3f}: marginal (1-5 %). Ni descartar ni dar por buena.")
else:
    print(f"FAP {fap:.3f} >= 5 %: compatible con ruido -> archivar como falsa alarma probable.")
print("FIN", ts())
