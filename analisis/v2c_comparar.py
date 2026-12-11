"""Umbra v2-C · compara la búsqueda experimental (copia en /home/sakanet/v2exp) con la referencia v1.0.

    .venv/bin/python analisis/v2c_comparar.py /home/sakanet/v2exp [results/campanas/control_2026_12]

Para cada estrella que la copia experimental ya analizó: qué KOI encuentra BLS en v1 y en v2-C, qué
etiqueta final reciben (mismo emparejamiento y mismo triaje que analisis/campana_control.py) y, en las
estrellas de control, si aparece alguna falsa alarma nueva."""
import json
from pathlib import Path
import sys

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import analisis.campana_control as cc  # noqa: E402

STAR_FOLDER = cc.star_folder   # Carpeta v1, antes de cualquier sustitución


def evaluate(folder_of, state, kic, known):
    original = cc.star_folder
    cc.star_folder = lambda _state, star: folder_of(star)
    try:
        return cc.evaluate_known(state, kic, known)
    finally:
        cc.star_folder = original


def control(folder_of, kic):
    frame = cc.read_csv(folder_of(kic) / 'candidates.csv')
    labels = [cc.assess_candidate(r)['triage_label'] for r in frame.to_dict('records')] if len(frame) else []
    return dict(senales=len(labels), falsa_alarma=any(x in ('prioritario', 'revisar') for x in labels))


def main():
    experiment = Path(sys.argv[1])
    campaign_dir = ROOT / (sys.argv[2] if len(sys.argv) > 2 else 'results/campanas/control_2026_12')
    campaign = json.loads((campaign_dir / 'campana.json').read_text(encoding='utf-8'))
    truth = pd.read_csv(campaign_dir / 'verdad_koi.csv').rename(columns={'koi_time0bk': 'koi_epoch'})
    done = {int(p.name.split('_')[1]) for p in (experiment / 'results').glob('KIC_*')
            if (p / 'metadata.json').exists() and
            json.loads((p / 'metadata.json').read_text(encoding='utf-8')).get('status') == 'complete'}
    rows, controls = [], []
    for group, job in campaign['trabajos'].items():
        state = json.loads((ROOT / 'results/local_panel' / job / 'state.json').read_text(encoding='utf-8'))
        for kic in campaign['grupos'][group]:
            if kic not in done or state['stars'].get(str(kic)) != 'complete':
                continue
            v1 = lambda star, s=state: STAR_FOLDER(s, star)  # noqa: E731
            v2 = lambda star: experiment / 'results' / f'KIC_{int(star)}'  # noqa: E731
            if group == 'control_sin_transitos':
                a, b = control(v1, kic), control(v2, kic)
                controls.append(dict(kepid=kic, senales_v1=a['senales'], senales_v2=b['senales'],
                                     fa_v1=a['falsa_alarma'], fa_v2=b['falsa_alarma']))
                continue
            wanted = 'FALSE POSITIVE' if group == 'falsos_positivos' else 'CONFIRMED'
            known = truth[(truth.kepid == kic) & (truth.koi_disposition == wanted)]
            for a, b in zip(evaluate(v1, state, kic, known), evaluate(v2, state, kic, known)):
                rows.append(dict(grupo=group, kepid=kic, kepoi_name=a['kepoi_name'], periodo=round(a['periodo'], 3),
                                 bls_v1=a['detectado_bls'], bls_v2=b['detectado_bls'],
                                 final_v1=a['triaje_final'], final_v2=b['triaje_final'],
                                 etiqueta_v2=b['etiqueta'], alertas_v2=b['alertas']))
    frame, controls = pd.DataFrame(rows), pd.DataFrame(controls)
    frame.to_csv(experiment / 'comparacion_v2c.csv', index=False)
    print(f'Estrellas comparadas: {len(done)}')
    if len(frame):
        for disposition, part in frame.groupby(frame.grupo == 'falsos_positivos'):
            name = 'Falsos positivos' if disposition else 'Planetas confirmados'
            print(f"{name}: {len(part)} · BLS v1 {part.bls_v1.sum()} → v2-C {part.bls_v2.sum()} · "
                  f"final v1 {part.final_v1.sum()} → v2-C {part.final_v2.sum()}")
        changed = frame[(frame.bls_v1 != frame.bls_v2) | (frame.final_v1 != frame.final_v2)]
        print(changed.to_string(index=False))
    if len(controls):
        print(f"Control: {len(controls)} estrellas · falsas alarmas v1 {controls.fa_v1.sum()} → v2-C "
              f"{controls.fa_v2.sum()} · señales v1 {controls.senales_v1.sum()} → v2-C {controls.senales_v2.sum()}")


if __name__ == '__main__':
    main()
