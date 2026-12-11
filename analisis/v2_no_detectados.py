"""Umbra v2-C · ¿Por qué BLS no encuentra 111 planetas confirmados de la campaña de control?

    .venv/bin/python analisis/v2_no_detectados.py [results/campanas/control_2026_12]

Sólo lee resultados. Para cada planeta no detectado mira cómo terminó la búsqueda en su estrella
(metadata.json: stop_reason) y qué ocuparon los huecos de detección (otros planetas conocidos,
armónicos, señales sin catálogo), y lo clasifica en una causa probable."""
import json
from collections import Counter
from pathlib import Path
import sys

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from analisis.campana_control import read_csv, star_folder  # noqa: E402
from kepler_detector.blind_metrics import assign, matching_edges  # noqa: E402


def main():
    folder = ROOT / (sys.argv[1] if len(sys.argv) > 1 else 'results/campanas/control_2026_12')
    campaign = json.loads((folder / 'campana.json').read_text(encoding='utf-8'))
    truth = pd.read_csv(folder / 'verdad_koi.csv').rename(columns={'koi_time0bk': 'koi_epoch'})
    params = pd.read_csv(folder / 'koi_dr25_parametros.csv')
    planets = pd.read_csv(folder / 'referencia_v1.0' / 'planetas.csv')
    planets = planets[(planets.disposicion == 'CONFIRMED') & (planets.estado == 'complete')]
    planets = planets.merge(params.drop(columns=['kepid']), on='kepoi_name', how='left')
    jobs = {g: json.loads((ROOT / 'results/local_panel' / j / 'state.json').read_text(encoding='utf-8'))
            for g, j in campaign['trabajos'].items()}
    rows = []
    for star, group in planets.groupby('kepid'):
        state = jobs[group.grupo.iloc[0]]
        out = star_folder(state, star)
        meta = json.loads((out / 'metadata.json').read_text(encoding='utf-8')) if (out / 'metadata.json').exists() else {}
        raw = read_csv(out / 'detections.csv')
        known_all = truth[truth.kepid == star]   # Todos los KOI de la estrella (también FP y candidatos)
        matched = assign(matching_edges(known_all, raw), 'detection_order') if len(raw) else {}
        used = {m['detection_order']: (name, m['match_type']) for name, m in matched.items()}
        slots = Counter()
        for order in (raw.detection_order if len(raw) else []):
            if order in used:
                slots['otro KOI' if used[order][1] == 'fundamental' else 'armónico de un KOI'] += 1
            else:
                slots['sin catálogo'] += 1
        max_snr_found = float(raw.depth_snr.min()) if len(raw) else float('nan')
        for p in group.itertuples():
            if p.detectado_bls:
                continue
            stop = meta.get('stop_reason', '?')
            n_known = int((group.disposicion == 'CONFIRMED').sum())
            if stop == 'max_detections reached':
                cause = 'huecos agotados (5 señales)'
            elif stop == 'insufficient residual data':
                cause = 'máscaras se comieron los datos'
            elif p.koi_model_snr < 10:
                cause = 'señal débil (SNR Kepler < 10)'
            elif p.periodo < 0.5:
                cause = 'periodo < 0,5 d (fuera de la búsqueda)'
            elif p.duracion_h < 1.2:
                cause = 'tránsito muy corto (< 1,2 h)'
            else:
                cause = 'la búsqueda paró antes (SNR propio < umbral)'
            rows.append(dict(
                kepoi_name=p.kepoi_name, kepid=star, grupo=p.grupo, periodo=round(p.periodo, 3),
                duracion_h=p.duracion_h, snr_kepler=p.koi_model_snr, profundidad_ppm=p.koi_depth,
                radio=p.koi_prad, planetas_conocidos=n_known, parada=stop, detecciones=len(raw),
                huecos=dict(slots), snr_minimo_encontrado=round(max_snr_found, 1), causa=cause))
    frame = pd.DataFrame(rows)
    frame.to_csv(folder / 'v2_no_detectados.csv', index=False)
    print(f'No detectados: {len(frame)} · en estrellas con varios planetas: {(frame.planetas_conocidos > 1).sum()}')
    print('\nCausa probable:')
    print(frame.causa.value_counts().to_string())
    print('\nCómo terminó la búsqueda:')
    print(frame.parada.value_counts().to_string())
    print('\nSNR de Kepler de los no detectados:')
    print(pd.cut(frame.snr_kepler, [0, 7.1, 10, 15, 25, 1e6]).value_counts().sort_index().to_string())
    exhausted = frame[frame.parada == 'max_detections reached']
    if len(exhausted):
        total = Counter()
        for h in exhausted.drop_duplicates('kepid').huecos:
            total.update(h)
        print('\nEn estrellas con los 5 huecos agotados, qué ocupaba los huecos:', dict(total))
    strong = frame[frame.snr_kepler >= 15].sort_values('snr_kepler', ascending=False)
    print('\nNo detectados con SNR de Kepler >= 15 (deberían salir):')
    print(strong[['kepoi_name', 'periodo', 'duracion_h', 'snr_kepler', 'profundidad_ppm', 'planetas_conocidos',
                  'parada', 'detecciones', 'huecos']].to_string(index=False))


if __name__ == '__main__':
    main()
