"""Umbra v2-D (+ combinación A+B+C+D) · evaluada sobre resultados guardados, sin volver a analizar estrellas.

    .venv/bin/python analisis/v2d_revetting.py [--c <exp1> <exp2> ...] [--out nombre.json]

v2-D  Armónicos con coincidencia de tránsitos. La v1 (build_families) declara «armónico» a una señal cuyo
      periodo es N o 1/N veces el de otra (±1 %) y la quita de candidates.csv, sin mirar si sus tránsitos
      caen donde los de la otra. Dos planetas reales cerca de una conmensurabilidad (K02732.02 y .03, 4:1)
      tienen tránsitos en momentos distintos: no son la misma señal. La v2-D devuelve a candidatos cada
      «armónico» cuyos tránsitos no coinciden con los de la señal principal de su familia
      (desfase de época módulo el periodo corto > la mayor de las dos duraciones).

--c   Usa los resultados de la copia experimental v2-C (cada carpeta con results/KIC_*) en lugar de los
      de v1.0 para las estrellas que estén en ella. Sólo es comparable cuando la v2-C ha cubierto todas las
      estrellas de la campaña; el script avisa de cuántas faltan.

Escribe en un fichero nuevo (por defecto v2_variantes_d.json); nunca toca v2_variantes.json ni referencia_v1.0.
"""
import argparse
import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import analisis.campana_control as cc  # noqa: E402
import analisis.v2_revetting as rv  # noqa: E402
from kepler_detector import triage, vetting  # noqa: E402

D = 'v2-D'   # Marca: transformación a nivel de estrella (necesita detections.csv), no de fila
ORIGINAL_READ = cc.read_csv   # Lector tolerante (ficheros vacíos), antes de sustituirlo


def transits_coincide(a, b):
    """¿Caen los tránsitos de la señal más larga sobre tránsitos de la más corta?"""
    short, long_ = (a, b) if a['period_days'] <= b['period_days'] else (b, a)
    p = float(short['period_days'])
    offset = (float(long_['epoch_bkjd']) - float(short['epoch_bkjd'])) % p
    offset = min(offset, p - offset)
    tolerance = max(float(a['duration_hours']), float(b['duration_hours'])) / 24
    return offset <= tolerance


def restore_harmonics(frame, folder):
    """Añade a candidates.csv los «armónicos» v1 cuyos tránsitos no coinciden con su señal principal."""
    path = folder / 'detections.csv'
    if not path.exists():
        return frame
    raw = ORIGINAL_READ(path)
    if not len(raw) or 'family_relation' not in raw:
        return frame
    restored = []
    for _, row in raw[raw.family_relation == 'harmonic'].iterrows():
        family = raw[(raw.family_id == row.family_id) & (raw.family_relation == 'primary')]
        if not len(family) or transits_coincide(row, family.iloc[0]):
            continue
        record = row.drop(labels=['raw_rank'], errors='ignore').to_dict()
        flags = set(str(record.get('vetting_flags') or '').split('|')) - {'', 'nan', 'harmonic-duplicate'}
        record['vetting_flags'] = '|'.join(sorted(flags))
        record['family_relation'] = 'primary'
        record['is_family_primary'] = True
        record['harmonic_of'] = ''
        record['priority_score'] = vetting.priority_score(record, record.get('rf_probability'),
                                                          record['vetting_flags'])
        restored.append(record)
    if not restored:
        return frame
    frame = pd.concat([frame, pd.DataFrame(restored)], ignore_index=True)
    return frame.sort_values('priority_score', ascending=False, ignore_index=True)


VARIANTS = {
    'v1': [],
    'v2-A+B': [rv.variant_a, rv.variant_b],
    'v2-D': [D],
    'v2-A+B+D': [D, rv.variant_a, rv.variant_b],
}


def run(folder, steps, experiments):
    original_read, original_folder = cc.read_csv, cc.star_folder
    original_consistency = (cc.consistency_flags, triage.consistency_flags)
    row_steps = [s for s in steps if s != D]

    def read_csv(path):
        frame = original_read(path)
        if path.name != 'candidates.csv':
            return frame
        if D in steps:
            frame = restore_harmonics(frame, path.parent)
        return rv.apply(frame, row_steps)

    def consistency(row):
        return [f for f in original_consistency[0](row) if f != 'negative-transit' or not row_steps]

    def star_folder(state, star):
        for exp in experiments:
            candidate = exp / 'results' / f'KIC_{int(star)}'
            if (candidate / 'metadata.json').exists():
                return candidate
        return original_folder(state, star)

    cc.read_csv, cc.consistency_flags, triage.consistency_flags = read_csv, consistency, consistency
    if experiments:
        cc.star_folder = star_folder
    try:
        return rv.collect(folder)
    finally:
        cc.read_csv, cc.star_folder = original_read, original_folder
        cc.consistency_flags, triage.consistency_flags = original_consistency


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--campana', default='results/campanas/control_2026_12')
    parser.add_argument('--c', nargs='*', default=[], type=Path)
    parser.add_argument('--out', default='v2_variantes_d.json')
    args = parser.parse_args()
    folder = ROOT / args.campana
    out = folder / args.out
    if out.name in ('v2_variantes.json',) or out.parent.name == 'referencia_v1.0':
        sys.exit('no se sobrescriben resultados anteriores')
    if args.c:
        campaign = json.loads((folder / 'campana.json').read_text(encoding='utf-8'))
        stars = {k for v in campaign['grupos'].values() for k in v}
        covered = {k for k in stars if any((e / 'results' / f'KIC_{k}' / 'metadata.json').exists() for e in args.c)}
        print(f'v2-C cubre {len(covered)}/{len(stars)} estrellas de la campaña')
    reference = pd.read_csv(folder / 'referencia_v1.0' / 'planetas.csv')
    variants = {(f'{k}+C' if args.c and k != 'v1' else k): v for k, v in VARIANTS.items()}
    if args.c:
        variants['v2-C'] = []
    results, table = {}, []
    for name, steps in variants.items():
        s = run(folder, steps, args.c if name != 'v1' else [])
        results[name] = s
        conf, fp = s['confirmados'], s['falsos_positivos']
        k, n = conf['triaje_final']['n'], conf['total']
        kf, nf = fp['triaje_final']['n'], fp['total']
        table.append(dict(
            variante=name, planetas=f'{k}/{n}', recuperacion=round(100 * k / n, 1), ic95=rv.wilson(k, n),
            bls=conf['detectado_bls']['n'] if 'detectado_bls' in conf else None,
            fp_pasan=f'{kf}/{nf}', control=f"{s['control']['con_falsa_alarma']}/{s['control']['estrellas']}",
            senales_control=s['control']['senales'], usp=f"{s['usp']['triaje_final']['n']}/{s['usp']['total']}"))
        if name == 'v1':
            mine = s['planetas'].set_index('kepoi_name').triaje_final
            ref = reference.set_index('kepoi_name').triaje_final.reindex(mine.index)
            if not (mine == ref).all():
                raise SystemExit(f'v1 no reproduce la referencia: {int((mine != ref).sum())} diferencias')
    base = results['v1']['planetas'].set_index('kepoi_name').triaje_final
    changes = {}
    for name, s in results.items():
        now = s['planetas'].set_index('kepoi_name')
        b = base.reindex(now.index).fillna(False).astype(bool)
        gained, lost = now[now.triaje_final & ~b], now[~now.triaje_final & b]
        changes[name] = dict(
            ganados=[(r.Index, r.grupo, round(r.periodo, 3)) for r in gained.itertuples()],
            perdidos=[(r.Index, r.grupo, round(r.periodo, 3)) for r in lost.itertuples()])
    out.write_text(json.dumps(dict(tabla=table, cambios=changes), indent=1, ensure_ascii=False, default=str),
                   encoding='utf-8')
    print(pd.DataFrame(table).to_string(index=False))
    for name, c in changes.items():
        if name != 'v1':
            conf_lost = [x for x in c['perdidos'] if x[1] != 'falsos_positivos']
            fp_gained = [g for g in c['ganados'] if g[1] == 'falsos_positivos']
            print(f"{name}: +{len(c['ganados']) - len(fp_gained)} planetas, +{len(fp_gained)} FP, "
                  f"-{len(conf_lost)} planetas perdidos {conf_lost}, "
                  f"-{len(c['perdidos']) - len(conf_lost)} FP")


if __name__ == '__main__':
    main()
