"""Umbra v2-C · congela el experimento completo en una carpeta nueva (nunca sobrescribe).

    .venv/bin/python analisis/v2c_congelar.py <destino> <exp_pz> <exp_codevs> [results/campanas/control_2026_12]

Guarda: huella del código (sha256 del scanner v1 y v2-C + diff), parámetros (Config), comparaciones
por KOI de cada máquina, pérdidas respecto a v1.0, cobertura de la comprobación y resultados por estrella
(tar sin imágenes)."""
import dataclasses
import difflib
import hashlib
import json
from pathlib import Path
import subprocess
import sys

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def main():
    dest, exp_pz, exp_cv = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
    campaign = ROOT / (sys.argv[4] if len(sys.argv) > 4 else 'results/campanas/control_2026_12')
    if dest.exists():
        sys.exit(f'{dest} ya existe: no se sobrescribe')
    dest.mkdir(parents=True)

    v1_code = ROOT / 'kepler_detector' / 'scanner.py'
    v2_code = exp_pz / 'kepler_detector' / 'scanner.py'
    cv_code = exp_cv.parent / 'v2exp_scanner_codevs.py'
    code = {'scanner_v1_sha256': sha(v1_code), 'scanner_v2c_sha256': sha(v2_code),
            'parche': 'analisis/v2c_parche.py', 'parche_sha256': sha(ROOT / 'analisis/v2c_parche.py')}
    if cv_code.exists():
        code['scanner_v2c_codevs_sha256'] = sha(cv_code)
        code['misma_version_en_ambas_maquinas'] = code['scanner_v2c_codevs_sha256'] == code['scanner_v2c_sha256']
    other = {}
    for name in ('bls.py', 'vetting.py', 'triage.py', 'features.py'):
        a, b = ROOT / 'kepler_detector' / name, exp_pz / 'kepler_detector' / name
        if a.exists() and b.exists():
            other[name] = 'idéntico' if sha(a) == sha(b) else 'DISTINTO'
    code['resto_del_detector_vs_v1'] = other
    (dest / 'scanner_v2c.py').write_bytes(v2_code.read_bytes())
    diff = difflib.unified_diff(v1_code.read_text(encoding='utf-8').splitlines(True),
                                v2_code.read_text(encoding='utf-8').splitlines(True), 'v1/scanner.py', 'v2c/scanner.py')
    (dest / 'scanner_v1_a_v2c.diff').write_text(''.join(diff), encoding='utf-8')

    sys.path.insert(0, str(exp_pz))
    from config import Config  # noqa: E402  (copia del experimento: mismos parámetros que v1)
    params = dataclasses.asdict(Config()) if dataclasses.is_dataclass(Config) else vars(Config())
    params = {k: (v if isinstance(v, (int, float, str, bool, type(None))) else str(v)) for k, v in params.items()}
    params.update(V2C_PEAK_TRIES=10, V2C_SAME_PERIOD=0.02, V2C_HARMONIC=0.005, V2C_FAMILY='1,2,3,1/2,1/3')

    frames = []
    for machine, exp in (('pz', exp_pz), ('codevs', exp_cv)):
        frame = pd.read_csv(exp / 'comparacion_v2c.csv')
        frame['maquina'] = machine
        frames.append(frame)
    koi = pd.concat(frames, ignore_index=True).drop_duplicates('kepoi_name', keep='first')
    koi.to_csv(dest / 'diferencias_por_koi.csv', index=False)
    conf, fp = koi[koi.grupo != 'falsos_positivos'], koi[koi.grupo == 'falsos_positivos']
    lost = koi[(koi.bls_v1 & ~koi.bls_v2) | (koi.final_v1 & ~koi.final_v2)]
    lost.to_csv(dest / 'perdidas_vs_v1.csv', index=False)

    ref = pd.read_csv(campaign / 'referencia_v1.0' / 'planetas.csv')
    ref_conf = ref[(ref.disposicion == 'CONFIRMED') & (ref.estado == 'complete')]
    recovered_v1 = ref_conf[ref_conf.triaje_final.astype(str).str.lower() == "true"]
    checked = recovered_v1.kepoi_name.isin(conf.kepoi_name)

    metrics = dict(
        estrellas={'pz': int(len(list((exp_pz / 'results').glob('KIC_*')))),
                   'codevs': int(len(list((exp_cv / 'results').glob('KIC_*'))))},
        confirmados=dict(n=len(conf), bls_v1=int(conf.bls_v1.sum()), bls_v2c=int(conf.bls_v2.sum()),
                         final_v1=int(conf.final_v1.sum()), final_v2c=int(conf.final_v2.sum())),
        falsos_positivos=dict(n=len(fp), bls_v1=int(fp.bls_v1.sum()), bls_v2c=int(fp.bls_v2.sum()),
                              final_v1=int(fp.final_v1.sum()), final_v2c=int(fp.final_v2.sum())),
        perdidas_confirmados=lost[lost.grupo != 'falsos_positivos'].kepoi_name.tolist(),
        cambios_falsos_positivos=lost[lost.grupo == 'falsos_positivos'].kepoi_name.tolist(),
        cobertura_perdidas=dict(recuperados_v1=len(recovered_v1), comprobados_con_v2c=int(checked.sum()),
                                sin_comprobar=int((~checked).sum())),
    )
    control = []
    for exp in (exp_pz, exp_cv):
        log = subprocess.run([sys.executable, str(ROOT / 'analisis/v2c_comparar.py'), str(exp)],
                             capture_output=True, text=True, cwd=ROOT).stdout
        control += [line for line in log.splitlines() if line.startswith('Control')]
    metrics['control'] = control
    (dest / 'resumen.json').write_text(json.dumps(dict(codigo=code, parametros=params, metricas=metrics),
                                                  indent=2, ensure_ascii=False), encoding='utf-8')
    for machine, exp in (('pz', exp_pz), ('codevs', exp_cv)):
        subprocess.run(['tar', 'czf', str(dest / f'resultados_{machine}.tar.gz'), '--exclude=*.png',
                        '-C', str(exp), 'results'], check=True)
    for path in dest.iterdir():
        path.chmod(0o444)
    print(json.dumps(metrics, indent=2, ensure_ascii=False))
    print(json.dumps(code, indent=2, ensure_ascii=False))


if __name__ == '__main__':
    main()
