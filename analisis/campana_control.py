"""Campaña de control de Umbra: ¿en qué etapa pierde la red los planetas conocidos?

    .venv/bin/python analisis/campana_control.py [results/campanas/control_2026_12]

Para cada KOI de las estrellas de la campaña (todas fuera del entrenamiento de los modelos):
  1. Detectado por BLS        (emparejamiento de la evaluación ciega: periodo ±1 % y época; armónicos aparte)
  2. Supera pruebas automáticas (la señal emparejada no tiene alertas graves)
  3. La IA lo ve planetario    (RF ≥ 0,5 o CNN ≥ 0,5, como el umbral de «revisar»)
  4. Triaje final              (prioritario o revisar)
Grupos de planetas confirmados: cuantos más lleguen al final, mejor (sensibilidad).
Falsos positivos y estrellas de control: cuantos menos lleguen al final, mejor (falsas alarmas).
El análisis no cambia nada del detector: sólo lee sus resultados."""
import csv
import json
import math
from pathlib import Path
import sys

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from kepler_detector.blind_metrics import assign, matching_edges  # noqa: E402
from kepler_detector.triage import SEVERE_FLAGS, assess_candidate, consistency_flags, systematic_flag  # noqa: E402

STAGES = ('detectado_bls', 'supera_pruebas', 'ia_planetaria', 'triaje_final')
BASELINE_DAYS = 1470.0   # Kepler Q0–Q17


def number(value, default=float('nan')):
    try:
        value = float(value)
    except (TypeError, ValueError):
        return default
    return value if math.isfinite(value) else default


def blockers(row):
    flags = set(str(row.get('vetting_flags') or '').split('|')) - {''}
    flags.update(consistency_flags(row))
    if systematic_flag(row):
        flags.add('systematic-epochs')
    return sorted(flags & SEVERE_FLAGS)


def read_csv(path):
    if not path.exists():
        return pd.DataFrame()
    try:
        return pd.read_csv(path)
    except pd.errors.EmptyDataError:   # Estrella sin ninguna detección: CSV vacío.
        return pd.DataFrame()


def star_folder(state, kic):
    return ROOT / 'results/local_panel' / state['id'] / 'workspace/results' / f'KIC_{int(kic)}'


def stages_for(row):
    """Etapas superadas por una señal ya emparejada (fila de candidates.csv)."""
    if row is None:
        return dict(supera_pruebas=False, ia_planetaria=False, triaje_final=False, alertas='', etiqueta='')
    alerts = blockers(row)
    rf, cnn = number(row.get('rf_probability'), 0.0), number(row.get('cnn_probability'), 0.0)
    label = assess_candidate(row)['triage_label']
    passes = not alerts
    return dict(supera_pruebas=passes, ia_planetaria=passes and (rf >= 0.5 or cnn >= 0.5),
                triaje_final=label in ('prioritario', 'revisar'), alertas='|'.join(alerts), etiqueta=label,
                rf=rf, cnn=number(row.get('cnn_probability')), snr=number(row.get('depth_snr')))


def evaluate_known(state, kic, known):
    folder = star_folder(state, kic)
    raw, candidates = read_csv(folder / 'detections.csv'), read_csv(folder / 'candidates.csv')
    status = state['stars'].get(str(kic))
    rows = []
    edges = matching_edges(known, raw) if status == 'complete' and len(raw) else []
    matches = assign(edges, 'detection_order') if edges else {}
    by_order = {int(r['detection_order']): r for r in candidates.to_dict('records')} if len(candidates) else {}
    for koi in known.to_dict('records'):
        edge = matches.get(koi['kepoi_name'])
        candidate = by_order.get(edge['detection_order']) if edge else None
        period = float(koi['koi_period'])
        rows.append(dict(
            kepid=int(kic), kepoi_name=koi['kepoi_name'], disposicion=koi['koi_disposition'],
            periodo=period, duracion_h=number(koi.get('koi_duration')),
            transitos_esperados=math.floor(BASELINE_DAYS / period) if period > 0 else 0,
            estado=status, detectado_bls=bool(edge), tipo=edge['match_type'] if edge else 'ninguno',
            seleccionado=candidate is not None, **stages_for(candidate if edge else None)))
    return rows


def control_star(state, kic):
    """Estrellas sin planetas conocidos: ¿alguna señal llega al triaje final? (falsa alarma)."""
    candidates = read_csv(star_folder(state, kic) / 'candidates.csv')
    labels = [assess_candidate(r)['triage_label'] for r in candidates.to_dict('records')] if len(candidates) else []
    return dict(kepid=int(kic), estado=state['stars'].get(str(kic)), senales=len(labels),
                falsa_alarma=any(label in ('prioritario', 'revisar') for label in labels))


def star_type(row):
    """Clase espectral aproximada por temperatura; las evolucionadas (log g < 4) aparte."""
    teff, logg = number(row.get('koi_steff')), number(row.get('koi_slogg'))
    if not math.isfinite(teff):
        return 'desconocido'
    if math.isfinite(logg) and logg < 4.0:
        return 'subgigante o gigante'
    return 'M' if teff < 3900 else 'K' if teff < 5300 else 'G' if teff < 6000 else 'F'


def funnel(frame):
    total = len(frame)
    out = dict(total=total)
    for stage in STAGES:
        n = int(frame[stage].sum()) if total else 0
        out[stage] = dict(n=n, porcentaje=round(100 * n / total, 1) if total else None)
    out['armonicos'] = int((frame.tipo == 'harmonic').sum()) if total else 0
    return out


def segment(frame, column, bins, labels):
    groups = pd.cut(frame[column], bins=bins, labels=labels, right=False)
    return {str(label): funnel(frame[groups == label]) for label in labels}


def main():
    folder = ROOT / (sys.argv[1] if len(sys.argv) > 1 else 'results/campanas/control_2026_12')
    campaign = json.loads((folder / 'campana.json').read_text(encoding='utf-8'))
    truth = pd.read_csv(folder / 'verdad_koi.csv').rename(columns={'koi_time0bk': 'koi_epoch'})
    planets, controls, progress = [], [], {}
    for group, job in campaign['trabajos'].items():
        state = json.loads((ROOT / 'results/local_panel' / job / 'state.json').read_text(encoding='utf-8'))
        done = sum(v in ('complete', 'failed') for v in state['stars'].values())
        progress[group] = dict(terminadas=done, total=len(state['stars']),
                               fallidas=sum(v == 'failed' for v in state['stars'].values()))
        for kic in campaign['grupos'][group]:
            if state['stars'].get(str(kic)) not in ('complete', 'failed'):
                continue
            if group == 'control_sin_transitos':
                controls.append(dict(grupo=group, **control_star(state, kic)))
                continue
            wanted = 'FALSE POSITIVE' if group == 'falsos_positivos' else 'CONFIRMED'
            known = truth[(truth.kepid == kic) & (truth.koi_disposition == wanted)]
            for row in evaluate_known(state, kic, known):
                planets.append(dict(grupo=group, **row))
    planets = pd.DataFrame(planets, columns=None if planets else [
        'grupo', 'kepid', 'kepoi_name', 'disposicion', 'periodo', 'duracion_h', 'transitos_esperados', 'estado',
        'detectado_bls', 'tipo', 'seleccionado', *STAGES[1:], 'alertas', 'etiqueta'])
    controls = pd.DataFrame(controls, columns=None if controls else [
        'grupo', 'kepid', 'estado', 'senales', 'falsa_alarma'])
    planets.to_csv(folder / 'planetas.csv', index=False)
    controls.to_csv(folder / 'control.csv', index=False)
    confirmed = planets[planets.disposicion == 'CONFIRMED'] if len(planets) else planets
    completed = confirmed[confirmed.estado == 'complete'] if len(confirmed) else confirmed
    params_path = folder / 'koi_dr25_parametros.csv'   # NASA Exoplanet Archive, tabla q1_q17_dr25_koi
    if params_path.exists() and len(completed):
        params = pd.read_csv(params_path)
        completed = completed.merge(params.drop(columns=['kepid']), on='kepoi_name', how='left')
        completed['tipo_estrella'] = completed.apply(star_type, axis=1)
        completed.to_csv(folder / 'planetas_confirmados_parametros.csv', index=False)
    extra = {}
    if 'koi_prad' in completed:
        extra = dict(
            por_radio=segment(completed, 'koi_prad', [0, 1.25, 2, 4, 6, 15, 1000],
                              ['<1,25 R⊕', '1,25–2 R⊕', '2–4 R⊕', '4–6 R⊕', '6–15 R⊕', '>15 R⊕']),
            por_profundidad=segment(completed, 'koi_depth', [0, 100, 300, 1000, 3000, 1e7],
                                    ['<100 ppm', '100–300 ppm', '300–1000 ppm', '1000–3000 ppm', '>3000 ppm']),
            por_snr=segment(completed, 'koi_model_snr', [0, 10, 15, 25, 50, 1e6], ['<10', '10–15', '15–25', '25–50', '>50']),
            por_magnitud=segment(completed, 'koi_kepmag', [0, 12, 13, 14, 15, 30], ['<12', '12–13', '13–14', '14–15', '>15']),
            por_tipo_estrella={t: funnel(completed[completed.tipo_estrella == t])
                               for t in ('M', 'K', 'G', 'F', 'subgigante o gigante', 'desconocido')})
    summary = dict(
        progreso=progress,
        confirmados=funnel(completed),
        por_grupo={g: funnel(completed[completed.grupo == g]) for g in
                   ('confirmados_corto', 'confirmados_medio', 'confirmados_largo')},
        por_periodo=segment(completed, 'periodo', [0, 1, 3, 10, 30, 100, 301],
                            ['<1 d (USP)', '1–3 d', '3–10 d', '10–30 d', '30–100 d', '100–300 d']),
        por_transitos=segment(completed, 'transitos_esperados', [0, 3, 6, 20, 100, 10**6], ['2', '3–5', '6–19', '20–99', '≥100']),
        por_duracion=segment(completed, 'duracion_h', [0, 2, 4, 8, 12, 1000], ['<2 h', '2–4 h', '4–8 h', '8–12 h', '>12 h']),
        **extra,
        falsos_positivos=funnel(planets[(planets.grupo == 'falsos_positivos') & (planets.estado == 'complete')])
        if len(planets) else None,
        control=dict(estrellas=int((controls.estado == 'complete').sum()) if len(controls) else 0,
                     con_falsa_alarma=int(controls.falsa_alarma.sum()) if len(controls) else 0),
        nota='Etapas acumulativas: cada una exige las anteriores (salvo el triaje final, que es la etiqueta del '
             'detector). Grupos fuera del entrenamiento de RF y CNN. Radio, profundidad, SNR, magnitud y '
             'parámetros estelares: tabla q1_q17_dr25_koi del NASA Exoplanet Archive.')
    (folder / 'resumen.json').write_text(json.dumps(summary, indent=1, ensure_ascii=False), encoding='utf-8')
    c = summary['confirmados']
    print('Progreso:', {g: f"{p['terminadas']}/{p['total']}" for g, p in progress.items()})
    if c['total']:
        print(f"Planetas confirmados evaluados: {c['total']}")
        for stage in STAGES:
            print(f"  {stage:16s} {c[stage]['n']:5d}  {c[stage]['porcentaje']}%")
    print('Control: falsas alarmas', summary['control'])


if __name__ == '__main__':
    main()
