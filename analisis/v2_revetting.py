"""Umbra v2 · variantes de las pruebas automáticas evaluadas sobre la campaña de control congelada (v1.0).

    .venv/bin/python analisis/v2_revetting.py [results/campanas/control_2026_12]

No vuelve a analizar ninguna estrella: las pruebas automáticas se aplican después de la búsqueda, así que
cada variante recalcula sus alertas, la puntuación de prioridad y el triaje a partir de las señales ya
medidas (candidates.csv) y repite el embudo de analisis/campana_control.py. La variante «v1» debe
reproducir exactamente la referencia congelada; si no, el resto no es comparable y el script se detiene.

Variantes (cada una por separado, y después combinadas):
  A  Cobertura de tránsitos adaptativa: la fracción de tránsitos observados se mide sólo sobre el tiempo
     en que la estrella tiene datos (Kepler pierde trimestres enteros en algunos módulos) y, en tránsitos
     de menos de dos cadencias, no se exigen dos puntos por tránsito que el muestreo no puede dar.
  B  Tránsito negativo robusto: con muchos tránsitos, un único evento «al revés» (una fulguración, un salto
     del instrumento) ya no descarta la señal; hacen falta dos. Con pocos tránsitos se mantiene la regla v1.
"""
import json
import math
from pathlib import Path
import sys

import numpy as np
import pandas as pd
from scipy.special import ndtri

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import analisis.campana_control as cc  # noqa: E402
from kepler_detector import triage, vetting  # noqa: E402

CADENCE_DAYS = 29.4244 / 1440          # Cadencia larga de Kepler
FEW_TRANSITS = 10                       # B: hasta aquí, un tránsito negativo basta (regla v1)


def flags_of(row):
    return set(str(row.get('vetting_flags') or '').split('|')) - {''}


# ---------------------------------------------------------------- variante A
def coverage_ok(row):
    """¿Cobertura suficiente, contando sólo el tiempo con datos y lo que la cadencia permite ver?"""
    coverage = vetting.finite(row, 'transit_coverage', 1)
    phase_cov = vetting.finite(row, 'phase_coverage', 1)
    baseline = vetting.finite(row, 'baseline_days', 0)
    points = vetting.finite(row, 'number_of_points', 0)
    duty = min(1.0, points * CADENCE_DAYS / baseline) if baseline > 0 and points > 0 else 1.0
    cadences = vetting.finite(row, 'duration_hours', 0) / 24 / CADENCE_DAYS
    # Probabilidad de que un tránsito de n cadencias reciba >= 2 puntos: ~ n - 1 (entre 0,2 y 1).
    sampling = float(np.clip(cadences - 1, 0.2, 1.0))
    adjusted = coverage / max(duty * sampling, 1e-9)
    return adjusted >= 0.5 and phase_cov >= 0.5


def variant_a(row, flags):
    flags.discard('poor-transit-coverage')
    if not coverage_ok(row):
        flags.add('poor-transit-coverage')
    return flags


# ---------------------------------------------------------------- variante B
def negative_robust(row):
    snrs = vetting._series(row.get('individual_transit_snr'))
    snrs = snrs[np.isfinite(snrs) & (np.abs(snrs) > 1e-9)]
    if not len(snrs):
        return False
    below = int(np.sum(snrs < ndtri(vetting.DEPTH_PVALUE / len(snrs))))
    return below >= (1 if len(snrs) <= FEW_TRANSITS else 2)


def variant_b(row, flags):
    flags.discard('negative-transit')
    if negative_robust(row):
        flags.add('negative-transit')
    return flags


def unchanged(row, flags):
    return flags


VARIANTS = {
    'v1': [],
    'v1-recalculada': [unchanged],   # Control: recalcular sin cambiar nada debe dar lo mismo que v1.
    'v2-A': [variant_a],
    'v2-B': [variant_b],
    'v2-A+B': [variant_a, variant_b],
}


def apply(frame, steps):
    """Recalcula alertas, prioridad y deja la etiqueta lista para el triaje (que no se toca)."""
    if not steps or not len(frame):
        return frame
    frame = frame.copy()
    frame['vetting_flags'] = frame['vetting_flags'].astype(object)
    for i, row in frame.iterrows():
        record = row.to_dict()
        flags = flags_of(record)
        for step in steps:
            flags = step(record, flags)
        joined = '|'.join(sorted(flags))
        frame.at[i, 'vetting_flags'] = joined
        frame.at[i, 'priority_score'] = vetting.priority_score(record, record.get('rf_probability'), joined)
    return frame


def run(folder, steps):
    """Embudo completo de la campaña con la variante aplicada a cada candidates.csv."""
    original_read = cc.read_csv
    original_consistency = (cc.consistency_flags, triage.consistency_flags)

    def read_csv(path):
        frame = original_read(path)
        return apply(frame, steps) if path.name == 'candidates.csv' else frame

    # Las alertas de consistencia ya van en vetting_flags (desde la v2.1); recalcularlas aquí
    # devolvería la regla v1 de tránsito negativo. Sólo se conserva inconsistent-depths.
    def consistency(row):
        return [f for f in original_consistency[0](row) if f != 'negative-transit' or not steps]

    cc.read_csv, cc.consistency_flags, triage.consistency_flags = read_csv, consistency, consistency
    try:
        summary = collect(folder)
    finally:
        cc.read_csv = original_read
        cc.consistency_flags, triage.consistency_flags = original_consistency
    return summary


def collect(folder):
    campaign = json.loads((folder / 'campana.json').read_text(encoding='utf-8'))
    truth = pd.read_csv(folder / 'verdad_koi.csv').rename(columns={'koi_time0bk': 'koi_epoch'})
    planets, controls = [], []
    for group, job in campaign['trabajos'].items():
        state = json.loads((ROOT / 'results/local_panel' / job / 'state.json').read_text(encoding='utf-8'))
        for kic in campaign['grupos'][group]:
            if state['stars'].get(str(kic)) != 'complete':
                continue
            if group == 'control_sin_transitos':
                controls.append(cc.control_star(state, kic))
                continue
            wanted = 'FALSE POSITIVE' if group == 'falsos_positivos' else 'CONFIRMED'
            known = truth[(truth.kepid == kic) & (truth.koi_disposition == wanted)]
            planets += [dict(grupo=group, **row) for row in cc.evaluate_known(state, kic, known)]
    planets, controls = pd.DataFrame(planets), pd.DataFrame(controls)
    confirmed = planets[planets.disposicion == 'CONFIRMED']
    fps = planets[planets.grupo == 'falsos_positivos']
    return dict(
        planetas=planets,
        confirmados=cc.funnel(confirmed),
        falsos_positivos=cc.funnel(fps),
        control=dict(estrellas=len(controls), con_falsa_alarma=int(controls.falsa_alarma.sum()),
                     senales=int(controls.senales.sum())),
        usp=cc.funnel(confirmed[confirmed.periodo < 1]),
    )


def wilson(k, n, z=1.96):
    if not n:
        return (float('nan'),) * 2
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return round(100 * (c - h), 1), round(100 * (c + h), 1)


def main():
    folder = ROOT / (sys.argv[1] if len(sys.argv) > 1 else 'results/campanas/control_2026_12')
    reference = pd.read_csv(folder / 'referencia_v1.0' / 'planetas.csv')
    results, table = {}, []
    for name, steps in VARIANTS.items():
        s = run(folder, steps)
        results[name] = s
        conf, fp = s['confirmados'], s['falsos_positivos']
        k, n = conf['triaje_final']['n'], conf['total']
        kf, nf = fp['triaje_final']['n'], fp['total']
        table.append(dict(
            variante=name, planetas=f'{k}/{n}', recuperacion=round(100 * k / n, 1), ic95=wilson(k, n),
            pruebas=conf['supera_pruebas']['porcentaje'], fp_pasan=f'{kf}/{nf}', fp_pct=round(100 * kf / nf, 1),
            control=f"{s['control']['con_falsa_alarma']}/{s['control']['estrellas']}",
            usp=f"{s['usp']['triaje_final']['n']}/{s['usp']['total']}",
            precision=round(100 * k / (k + kf), 2) if k + kf else None))
        if name in ('v1', 'v1-recalculada'):
            mine = s['planetas'].set_index('kepoi_name').triaje_final
            ref = reference.set_index('kepoi_name').triaje_final.reindex(mine.index)
            if not (mine == ref).all():
                raise SystemExit(f'v1 no reproduce la referencia: {int((mine != ref).sum())} diferencias')
    base = results['v1']['planetas'].set_index('kepoi_name').triaje_final
    changes = {}
    for name, s in results.items():
        now = s['planetas'].set_index('kepoi_name')
        gained = now[now.triaje_final & ~base.reindex(now.index)]
        lost = now[~now.triaje_final & base.reindex(now.index)]
        changes[name] = dict(
            ganados=[(r.Index, r.grupo, round(r.periodo, 3)) for r in gained.itertuples()],
            perdidos=[(r.Index, r.grupo, round(r.periodo, 3)) for r in lost.itertuples()])
    out = folder / 'v2_variantes.json'
    out.write_text(json.dumps(dict(tabla=table, cambios=changes), indent=1, ensure_ascii=False, default=str),
                   encoding='utf-8')
    print(pd.DataFrame(table).to_string(index=False))
    for name, c in changes.items():
        if not name.startswith('v1'):
            fp_gained = [g for g in c['ganados'] if g[1] == 'falsos_positivos']
            print(f"{name}: +{len(c['ganados']) - len(fp_gained)} planetas, +{len(fp_gained)} FP, "
                  f"-{len(c['perdidos'])} perdidos")


if __name__ == '__main__':
    main()
