"""
Imagen de diferencia con PRF de Kepler + limpieza tipo PLD
KIC 6881353 — ¿la señal de 233,95 d viene de la estrella o de la vecina (G=17,4, 2,6")?

Uso (en el venv de Sakanet):
    pip install lightkurve scipy
    python prf_diff_kic6881353.py

Qué hace, por cada tránsito:
  1. Baja el TPF del trimestre (long cadence).
  2. Limpia cada píxel con una regresión (tiempo cuadrático + PLD por PCA)
     ajustada SOLO fuera de tránsito, y predice el flujo durante el tránsito.
  3. Imagen de diferencia = predicción - observado (luz que "falta").
  4. Ajusta el PRF oficial de Kepler a la imagen fuera de tránsito (posición de la estrella)
     y a la imagen de diferencia (posición de la fuente que se apaga).
  5. Repite lo mismo en ~60 "tránsitos falsos" en fechas aleatorias para medir el error real.
  6. Además ajusta un modelo de 2 fuentes fijas (estrella + vecina) para ver qué fracción
     de la señal sale de cada una.
"""
import warnings, time, functools
print = functools.partial(print, flush=True)
T_START = time.time()
import numpy as np
import lightkurve as lk
from scipy.optimize import minimize
from astropy.coordinates import SkyCoord
import astropy.units as u

warnings.filterwarnings("ignore")
from lightkurve.prf import KeplerPRF  # el aviso de 'oktopus' es inofensivo aquí

# ---------------- parámetros ----------------
KIC = "KIC 6881353"
P = 233.94975552017507
T0 = 349.89510359109715          # BKJD
HALF_IN = 0.20                   # días: ventana en tránsito (duración ~12,2 h)
OUT_MIN, OUT_MAX = 0.40, 1.50    # días: ventana fuera de tránsito
N_FAKE = 15                      # tránsitos falsos por trimestre
N_PCA = 4                        # componentes PLD
RNG = np.random.default_rng(42)

TARGET = SkyCoord(296.575566905286 * u.deg, 42.3467157961747 * u.deg)   # Gaia DR3 (G=11,73)
NEIGH = SkyCoord(296.57552891846416 * u.deg, 42.34599591206341 * u.deg)  # Gaia DR3 (G=17,42)


def windows(t, tc):
    d = np.abs(t - tc)
    return d < HALF_IN, (d > OUT_MIN) & (d < OUT_MAX)


def diff_image(t, F, tc):
    """Devuelve (img fuera de tránsito, img diferencia, error por píxel) o None."""
    inn, out = windows(t, tc)
    if inn.sum() < 8 or out.sum() < 30:
        return None
    sel = inn | out
    tt, FF = t[sel] - tc, F[sel]
    inn_s, out_s = inn[sel], out[sel]
    # PLD: fracciones de flujo por píxel -> PCA
    tot = np.nansum(FF, axis=1, keepdims=True)
    frac = np.nan_to_num(FF / tot)
    frac -= frac[out_s].mean(axis=0)
    _, _, vt = np.linalg.svd(frac[out_s], full_matrices=False)
    pcs = frac @ vt[:N_PCA].T
    X = np.column_stack([np.ones_like(tt), tt, tt**2, pcs])
    npix = FF.shape[1]
    D, O, S = np.full(npix, np.nan), np.full(npix, np.nan), np.full(npix, np.nan)
    for p in range(npix):
        y = FF[:, p]
        ok = np.isfinite(y)
        if (ok & out_s).sum() < 30 or (ok & inn_s).sum() < 5:
            continue
        coef, *_ = np.linalg.lstsq(X[ok & out_s], y[ok & out_s], rcond=None)
        model = X @ coef
        res = (y - model)[ok & out_s]
        k = (ok & inn_s).sum()
        D[p] = np.mean(model[ok & inn_s] - y[ok & inn_s])
        O[p] = np.mean(y[ok & out_s])
        S[p] = np.std(res, ddof=X.shape[1]) / np.sqrt(k)
    return O, D, S


def fit_prf(prf, img, err, guess_col, guess_row):
    """Ajusta 1 fuente PRF (posición libre + flujo + fondo). Devuelve (col, row, flujo)."""
    m = np.isfinite(img) & np.isfinite(err) & (err > 0)

    def chi2(p):
        c, r, f, b = p
        mod = prf.evaluate(c, r, f, 1.0, 1.0, 0.0) + b
        return np.sum(((img - mod)[m] / err[m]) ** 2)

    f0 = np.nansum(img)
    best = minimize(chi2, [guess_col, guess_row, f0, 0.0], method="Nelder-Mead",
                    options={"maxiter": 4000, "xatol": 1e-4, "fatol": 1e-6})
    return best.x[:3]


def two_source(prf, img, err, pos_t, pos_n):
    """Diferencia = a_t*PRF(estrella) + a_n*PRF(vecina) + fondo, posiciones fijas."""
    m = np.isfinite(img) & np.isfinite(err) & (err > 0)
    Mt = prf.evaluate(pos_t[0], pos_t[1], 1.0, 1.0, 1.0, 0.0)[m]
    Mn = prf.evaluate(pos_n[0], pos_n[1], 1.0, 1.0, 1.0, 0.0)[m]
    A = np.column_stack([Mt, Mn, np.ones(m.sum())]) / err[m][:, None]
    coef, *_ = np.linalg.lstsq(A, img[m] / err[m], rcond=None)
    return coef[0], coef[1]


rows = []
search = lk.search_targetpixelfile(KIC, author="Kepler", cadence="long")
print(search)
for item in search:
    print(f'Descargando trimestre [{time.time()-T_START:.0f} s]')
    tpf = item.download(quality_bitmask="default")
    t = tpf.time.value
    F = tpf.flux.value.reshape(len(t), -1)
    good = np.isfinite(t) & np.all(np.isfinite(F) | np.isnan(F), axis=1)
    t, F = t[good], F[good]
    ny, nx = tpf.shape[1:]
    tcs = [T0 + n * P for n in range(-2, 10) if t[0] + 1.5 < T0 + n * P < t[-1] - 1.5]
    if not tcs:
        continue
    q = tpf.quarter
    prf = KeplerPRF(channel=tpf.channel, shape=(ny, nx), column=tpf.column, row=tpf.row)
    # posiciones Gaia en coordenadas de píxel del CCD
    xt, yt = tpf.wcs.world_to_pixel(TARGET)
    xn, yn = tpf.wcs.world_to_pixel(NEIGH)
    pos_t = (tpf.column + float(xt), tpf.row + float(yt))
    pos_n = (tpf.column + float(xn), tpf.row + float(yn))

    # Rejilla de modelos PRF precalculada (±1,5 px alrededor de la estrella, paso 0,1 px)
    offs = np.arange(-1.0, 1.001, 0.2)
    GRID = np.array([(pos_t[0] + dx, pos_t[1] + dy) for dy in offs for dx in offs])
    MOD = np.array([prf.evaluate(c, r, 1.0, 1.0, 1.0, 0.0).ravel() for c, r in GRID])
    print(f"Q{q}: rejilla PRF lista ({len(GRID)} posiciones) [{time.time()-T_START:.0f} s]")

    def grid_fit(img, err):
        """Mejor posición en la rejilla con flujo + fondo lineales. Devuelve (col, row, flujo)."""
        img, err = img.ravel(), err.ravel()
        m = np.isfinite(img) & np.isfinite(err) & (err > 0)
        y = img[m] / err[m]
        best = (np.inf, None, None)
        for g in range(len(GRID)):
            A = np.column_stack([MOD[g, m], np.ones(m.sum())]) / err[m][:, None]
            coef, *_ = np.linalg.lstsq(A, y, rcond=None)
            c2 = np.sum((y - A @ coef) ** 2)
            if c2 < best[0]:
                best = (c2, g, coef[0])
        return GRID[best[1]][0], GRID[best[1]][1], best[2]

    dneigh = (pos_n[0] - pos_t[0], pos_n[1] - pos_t[1])

    def measure(tc):
        r = diff_image(t, F, tc)
        if r is None:
            return None
        O, D, S = [a.reshape(ny, nx) for a in r]
        oc, orow, of = grid_fit(O, np.sqrt(np.abs(O)) + 1)
        dc, drow, df = grid_fit(D, S)
        at, an = two_source(prf, D, S, (oc, orow), (oc + dneigh[0], orow + dneigh[1]))
        return dict(dcol=dc - oc, drow=drow - orow, depth_ppm=1e6 * df / of,
                    depth2_ppm=1e6 * (at + an) / of,
                    frac_neigh=an / (at + an) if (at + an) != 0 else np.nan,
                    o_off=(oc - pos_t[0], orow - pos_t[1]))

    # tránsitos falsos para el error empírico
    mask_tr = np.zeros_like(t, bool)
    for tc in tcs:
        mask_tr |= np.abs(t - tc) < 2.0
    cand = t[~mask_tr]
    fakes = []
    for tc in RNG.choice(cand[(cand > t[0] + 1.6) & (cand < t[-1] - 1.6)], N_FAKE, replace=False):
        m = measure(tc)
        if m:
            fakes.append(m)
    fk = {k: np.array([f[k] for f in fakes]) for k in ("dcol", "drow", "depth_ppm")}

    for tc in tcs:
        m = measure(tc)
        if not m:
            continue
        m.update(quarter=q, tc=round(tc, 2),
                 sd_col=np.nanstd(fk["dcol"]), sd_row=np.nanstd(fk["drow"]),
                 sd_depth=np.nanstd(fk["depth_ppm"]),
                 neigh_dcol=pos_n[0] - pos_t[0], neigh_drow=pos_n[1] - pos_t[1])
        rows.append(m)
        print(f"Q{q} tc={tc:.2f}  prof={m['depth_ppm']:.0f}±{m['sd_depth']:.0f} ppm  "
              f"desplaz=({m['dcol']:+.2f}±{m['sd_col']:.2f}, {m['drow']:+.2f}±{m['sd_row']:.2f}) px  "
              f"vecina en ({m['neigh_dcol']:+.2f}, {m['neigh_drow']:+.2f}) px  "
              f"fracción vecina={m['frac_neigh']:.2f}  prof(2 fuentes)={m['depth2_ppm']:.0f} ppm  "
              f"PRF-vs-Gaia=({m['o_off'][0]:+.2f},{m['o_off'][1]:+.2f}) px")

# ---------------- combinación ----------------
print("\n=========== RESUMEN ===========")
if not rows:
    raise SystemExit("No hay tránsitos con datos.")
w = lambda s: 1 / np.asarray(s) ** 2
dep = np.array([r["depth_ppm"] for r in rows]); sdep = np.array([r["sd_depth"] for r in rows])
print(f"Profundidad en píxeles: {np.sum(dep*w(sdep))/np.sum(w(sdep)):.0f} ± {1/np.sqrt(np.sum(w(sdep))):.0f} ppm  "
      f"(fotometría: ~63 ppm)")

# Desplazamiento proyectado sobre la dirección de la vecina (0 = estrella, 1 = vecina)
proj, sproj = [], []
for r in rows:
    v = np.array([r["neigh_dcol"], r["neigh_drow"]]); L = np.linalg.norm(v); u_ = v / L
    proj.append(np.dot([r["dcol"], r["drow"]], u_) / L)
    sproj.append(np.hypot(r["sd_col"] * u_[0], r["sd_row"] * u_[1]) / L)
proj, sproj = np.array(proj), np.array(sproj)
pm = np.sum(proj * w(sproj)) / np.sum(w(sproj)); ps = 1 / np.sqrt(np.sum(w(sproj)))
print(f"Posición de la fuente a lo largo de la línea estrella→vecina: {pm:.2f} ± {ps:.2f}")
print("   (0 = tu estrella, 1 = la vecina)")
print(f"   Distancia a la estrella: {abs(pm)/ps:.1f}σ   |   distancia a la vecina: {abs(pm-1)/ps:.1f}σ")
fr = np.array([r["frac_neigh"] for r in rows])
print(f"Modelo de 2 fuentes, fracción de la señal en la vecina (mediana): {np.nanmedian(fr):.2f}")
if abs(pm - 1) / ps > 3 and abs(pm) / ps < 2:
    print("VEREDICTO: la vecina queda descartada como origen (>3σ).")
elif abs(pm) / ps > 3 and abs(pm - 1) / ps < 2:
    print("VEREDICTO: la señal parece venir de la VECINA -> falso positivo probable.")
else:
    print("VEREDICTO: no concluyente con estos datos.")
