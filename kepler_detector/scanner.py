import json
import logging
import time
import multiprocessing
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import replace
from pathlib import Path
import numpy as np
import pandas as pd
from astropy.timeseries import BoxLeastSquares
from .mast import download, save_curve, Curve
from .preprocessing import preprocess
from .bls import (search, transit_mask, duplicate, harmonic_info, CandidateFamily)
from .features import extract, transit_consistency, FEATURES, CONSISTENCY_FEATURES
from .vetting import vet, priority_score
from .crossmatch import match
from .ml import load_model, predict, model_path
from .schema import FEATURE_SCHEMA_HASH
from .utils import setup, fingerprint, file_hash, atomic_csv, atomic_json
from . import FEATURE_VERSION, PIPELINE_VERSION
from . import plotting
from . import missions
from .tess import match_toi


def _local_bls_power(curve, candidate):
    if len(curve.time) < 50:
        return 0.0
    periods = np.linspace(candidate.period * 0.998, candidate.period * 1.002, 31)
    durations = np.unique(np.clip(candidate.duration * np.array([0.8, 1.0, 1.2]),
                                  1e-4, periods.min() * 0.25))
    try:
        result = BoxLeastSquares(curve.time, curve.flux, curve.error).power(
            periods, durations, objective='likelihood', oversample=5)
        return float(np.nanmax(result.power))
    except (ValueError, FloatingPointError):
        return 0.0


def adaptive_mask(curve, available, candidate, target_effectiveness=0.8,
                  min_width=1.5, max_removed_fraction=0.15):
    """Amplía con límites la ventana hasta suprimir el pico local."""
    residual = curve.subset(available)
    before = max(_local_bls_power(residual, candidate), 1e-12)
    best = None
    for width in (1.5, 2.0, 2.5, 3.0, 3.5, 4.0):
        if width < min_width:
            continue
        remove = transit_mask(curve.time, candidate, width) & available
        removed_fraction = float(remove.sum() / max(1, available.sum()))
        if removed_fraction > max_removed_fraction and best is not None:
            break
        proposed = available & ~remove
        after = _local_bls_power(curve.subset(proposed), candidate)
        effectiveness = float(np.clip(1 - after / before, 0, 1))
        state = (effectiveness, proposed, width, removed_fraction)
        if best is None or effectiveness > best[0]:
            best = state
        if effectiveness >= target_effectiveness:
            break
    return best[1], best[0], best[2], best[3]


def inverted_peaks(curve, config):
    """[(periodo, SNR)] de los "tránsitos" de la curva invertida.

    Invertida, ningún tránsito real puede aparecer como caída: lo que BLS encuentre es
    lo que el ruido de esta estrella fabrica por sí solo."""
    flipped = Curve(curve.time, 2.0 - curve.flux, curve.error, curve.segment, curve.metadata.copy())
    peaks, _ = search(flipped, config)
    found = []
    for peak in peaks:
        try:
            measured = extract(flipped, peak)
        except ValueError:
            continue
        if measured['number_of_transits'] >= config.min_transits and np.isfinite(measured['depth_snr']):
            found.append((float(peak.period), float(measured['depth_snr'])))
    return found


def noise_floor(peaks, period, span=3.0):
    """Mayor SNR invertido entre periodos comparables (factor `span`); NaN si no hay ninguno."""
    comparable = [snr for p, snr in peaks if 1 / span <= p / period <= span]
    return max(comparable) if comparable else float('nan')


def noise_floor_near(curve, flipped, period, config, span=3.0):
    """Suelo de ruido para `period`. Si la búsqueda invertida global sólo dejó picos lejanos
    (p. ej. la variabilidad de la estrella llena los 12 picos con periodos de pocos días), se
    repite la búsqueda invertida sólo en [P/span, P·span]: sin esto las señales de periodo
    largo se quedaban sin suelo de ruido y pasaban a «revisar» aunque fueran ruido."""
    floor = noise_floor(flipped, period, span)
    if np.isfinite(floor):
        return floor
    low = max(config.period_min, period / span)
    high = min(config.period_max, period * span)
    if high <= low * 1.01:
        return floor
    try:
        return noise_floor(inverted_peaks(curve, replace(config, period_min=low, period_max=high)), period, span)
    except ValueError:  # Configuración o curva no válidas para ese rango: sin suelo.
        return floor


PROTECT_WIDTH = 2.0  # Duraciones protegidas alrededor de cada tránsito (margen por error en D y T0).


def protected_measurement(raw, residual, protected, selected, config):
    """Vuelve a quitar la tendencia con los tránsitos excluidos y mide de nuevo la señal.

    Las features del RF se miden como en el entrenamiento (sin protección); estas columnas
    dan la profundidad/SNR sin la parte del tránsito absorbida por el filtro."""
    nan = float('nan')
    result = {'protected_depth_ppm': nan, 'protected_depth_snr': nan, 'depth_recovery_ratio': nan}
    try:
        protect = np.zeros(len(raw.time), dtype=bool)
        for candidate in [*protected, selected]:
            protect |= transit_mask(raw.time, candidate, PROTECT_WIDTH)
        refined = preprocess(raw, config, protect=protect)
        refined = refined.subset(np.isin(refined.time, residual.time))
        measured = extract(refined, selected)
    except ValueError:
        return result
    result.update(protected_depth_ppm=measured['depth_ppm'], protected_depth_snr=measured['depth_snr'])
    return result


def build_families(rows, candidates, time):
    """Agrupa globalmente aliases de periodo y armónicos N/1/N."""
    families = []
    order = sorted(range(len(rows)), key=lambda index: rows[index]['priority_score'], reverse=True)
    for index in order:
        candidate = candidates[index]
        matched = None
        relation = None
        harmonic = None
        for family in families:
            if any(duplicate(candidate, candidates[member], time) for member in family.detections):
                matched, relation = family, 'alias'
                break
        if matched is None:
            for family in families:
                info = harmonic_info(candidate.period, family.primary_period, tolerance=0.01, max_order=8)
                if info is not None:
                    matched, relation, harmonic = family, 'harmonic', info
                    break
        if matched is None:
            matched = CandidateFamily(f'F{len(families) + 1:03d}', candidate.period, index,
                                      detections=[index])
            families.append(matched)
            relation = 'primary'
        else:
            matched.detections.append(index)
            if relation == 'alias':
                matched.aliases.append(candidate.period)
            else:
                matched.harmonics.append({'period': candidate.period, 'ratio': harmonic[0],
                                          'error_percent': harmonic[1]})
        row = rows[index]
        row.update(family_id=matched.family_id, family_relation=relation,
                   harmonic_of=(matched.family_id if relation == 'harmonic' else ''),
                   harmonic_ratio=(harmonic[0] if harmonic else np.nan),
                   harmonic_error_percent=(harmonic[1] if harmonic else np.nan),
                   is_family_primary=(relation == 'primary'))
        if relation == 'harmonic':
            flags = set(row['vetting_flags'].split('|')) - {''}
            flags.add('harmonic-duplicate')
            row['vetting_flags'] = '|'.join(sorted(flags))
            row['priority_score'] = priority_score(row, row['rf_probability'], row['vetting_flags'])
    for family in families:
        primary = rows[family.best_candidate]
        aliases = [rows[index]['period_days'] for index in family.detections
                   if rows[index]['family_relation'] == 'alias']
        harmonics = [{'period': rows[index]['period_days'],
                      'ratio': rows[index]['harmonic_ratio'],
                      'error_percent': rows[index]['harmonic_error_percent']}
                     for index in family.detections if rows[index]['family_relation'] == 'harmonic']
        for index in family.detections:
            rows[index].update(primary_period=primary['period_days'],
                               best_candidate=primary['detection_order'],
                               aliases=json.dumps(aliases, separators=(',', ':')),
                               harmonics=json.dumps(harmonics, separators=(',', ':')),
                               n_detections=family.n_detections)
    return families


def read_candidates(path):
    """Una estrella sin candidatos guarda un CSV vacío; leerlo no debe fallar."""
    try:
        return pd.read_csv(path)
    except pd.errors.EmptyDataError:
        return pd.DataFrame()


def prune_images(output, result, raw, cnn_pending=None):
    """Guarda las imágenes sólo de las señales para revisar (prioritario/revisar); las del ruido
    se borran para no gastar disco ni red. Sin ninguna señal así, la estrella se queda sin imágenes
    (los CSV y metadata.json se conservan). Devuelve True si cambió algún plot_file."""
    from .triage import assess_candidate
    keep = set()
    for row in (result.to_dict('records') if len(result) else []):
        probe = dict(row)
        if pd.isna(probe.get('cnn_probability')) and int(probe.get('detection_order', 0)) in (cnn_pending or {}):
            probe['cnn_probability'] = 1.0  # La CNN la calcula luego el coordinador: no descartar todavía.
        assessment = assess_candidate(probe)
        # Sin RF (análisis sin modelos) el triage no puede juzgar: se conserva todo.
        if pd.isna(probe.get('rf_probability')) or assessment['triage_serious'] or assessment['triage_review']:
            keep.add(row.get('plot_file'))
    changed = False
    for frame in (result, raw):
        if len(frame) and 'plot_file' in frame:
            drop = ~frame['plot_file'].isin(keep)
            changed |= bool(drop.any())
            frame.loc[drop, 'plot_file'] = ''
    for image in output.glob('*.png'):
        if image.name not in keep and (not keep or image.name.startswith('candidate_')):
            image.unlink(missing_ok=True)
    return changed


def add_null_fap(result, raw, curve, cnn_pending=None):
    """FAP rápida (null_fap) para las señales largas que irían a prioritario/revisar. Si la FAP es
    alta, añade 'high-fap' a vetting_flags (alerta grave en el triage). Modifica ambos frames."""
    from .triage import assess_candidate
    from .null_fap import null_fap, MIN_PERIOD_DAYS, MAX_FAP
    for frame in (result, raw):
        if len(frame):
            frame['null_fap'] = np.nan
            frame['null_median_snr'] = np.nan
    if not len(result):
        return
    for index, row in result.iterrows():
        period = float(row.get('period_days', np.nan))
        if not period >= MIN_PERIOD_DAYS or pd.isna(row.get('rf_probability')):
            continue
        probe = dict(row)
        order = int(probe.get('detection_order', 0))
        if pd.isna(probe.get('cnn_probability')) and order in (cnn_pending or {}):
            probe['cnn_probability'] = 1.0
        assessment = assess_candidate(probe)
        if not (assessment['triage_serious'] or assessment['triage_review']):
            continue
        fap, median = null_fap(curve, period, float(row['epoch_bkjd']), float(row['duration_hours']) / 24, seed=order)
        same = raw['detection_order'] == order if 'detection_order' in raw else None
        for frame, where in ((result, index), (raw, same)):
            if where is None or (frame is raw and not where.any()):
                continue
            frame.loc[where, 'null_fap'] = fap
            frame.loc[where, 'null_median_snr'] = median
            if fap > MAX_FAP:
                flags = str(frame.loc[where, 'vetting_flags'].iloc[0] if frame is raw else frame.at[where, 'vetting_flags'])
                flags = '|'.join([f for f in flags.split('|') if f and f != 'nan'] + ['high-fap'])
                frame.loc[where, 'vetting_flags'] = flags
        logging.getLogger('kepler').info('Candidato P=%.3fd: FAP rápida %.2f (mediana nula %.1f)', period, fap, median)


def signature(root, config, no_model=False, mission='kepler'):
    model = model_path(root, mission)
    cnn_model = root / 'models/kepler_exominer_lite.keras'
    cnn_metadata = root / 'models/kepler_exominer_lite_metadata.json'
    catalog = root / 'data/koi_dr25.csv'
    return fingerprint({'config': config.to_dict(), 'feature_version': FEATURE_VERSION, 'pipeline_version': PIPELINE_VERSION,
                        'feature_schema_hash': FEATURE_SCHEMA_HASH,
                        'model': file_hash(model) if model.exists() and not no_model else None,
                        'cnn_model': file_hash(cnn_model) if cnn_model.exists() and not no_model else None,
                        'cnn_metadata': file_hash(cnn_metadata) if cnn_metadata.exists() and not no_model else None,
                        'catalog': file_hash(catalog) if catalog.exists() else None,
                        **({'mission': mission} if mission != 'kepler' else {}),
                        **({'toi_catalog': file_hash(root / 'data/tess_toi.csv')
                            if (root / 'data/tess_toi.csv').exists() else None} if mission == 'tess' else {})})


def scan(root, kic, config, force=False, no_model=False, semaphore=None, mission='kepler'):
    """`kic` es el identificador de la misión (KIC, EPIC o TIC)."""
    root = setup(root)
    info = missions.get(mission)
    mission = info.key
    name = info.label(kic)
    logger = logging.getLogger('kepler')
    started = time.monotonic()
    output = root / 'results' / info.folder(kic)
    output.mkdir(parents=True, exist_ok=True)
    (output / 'cnn_inputs.npz').unlink(missing_ok=True)  # entradas CNN de un análisis anterior
    meta_path = output / 'metadata.json'
    artifact = None if no_model else load_model(root, mission)
    # Probabilidades válidas sólo si el modelo se entrenó con datos de esta misión.
    rf_calibrated = bool(artifact) and artifact.get('mission', 'kepler') == mission
    cnn_predictor = None
    # Sin TensorFlow (ayudantes AMD) pero con modelo CNN: se guardan las entradas y el coordinador puntúa.
    cnn_deferred = False
    cnn_pending = {}
    if not no_model:
        try:
            from .cnn import load_predictor
            cnn_predictor = load_predictor(root)
        except RuntimeError as error:
            cnn_deferred = (root / 'models/kepler_exominer_lite.keras').exists()
            logger.warning('CNN no disponible: %s%s', error,
                           '; el coordinador la calculará' if cnn_deferred else '')
    sig = signature(root, config, no_model, mission)
    if not info.calibrated and not no_model and not rf_calibrated:
        logger.warning('%s: RF/CNN entrenados con Kepler; probabilidades no calibradas para %s',
                       name, info.lk_mission)
    elif not info.calibrated and not no_model:
        logger.info('%s: RF propio de %s; la CNN sigue siendo de Kepler', name, info.lk_mission)
    if meta_path.exists() and not force:
        previous = json.loads(meta_path.read_text(encoding='utf-8'))
        if previous.get('signature') == sig and previous.get('status') == 'complete':
            logger.info('%s: resultado recuperado del checkpoint', name)
            return read_candidates(output / 'candidates.csv')
    if artifact:
        if artifact.get('train_rows', 0) < 200:
            logger.warning('RF entrenado con sólo %d señales: modelo de prueba, sin rendimiento validado',
                           artifact.get('train_rows', 0))
        trained = artifact.get('build_manifest', {}).get('config', {})
        for key in ('flatten_window', 'detrend', 'sigma_clip', 'quarter'):
            # Modelos anteriores a la v2.2 no guardan 'detrend': se entrenaron con mediana.
            before = trained.get(key, 'median') if key == 'detrend' and trained else trained.get(key)
            if (key in trained or (key == 'detrend' and trained)) and before != config.to_dict()[key]:
                logger.warning('Distribución diferente al entrenamiento: %s (%s frente a %s)',
                               key, config.to_dict()[key], before)
    # Metadata de ejecución incompleta invalida un checkpoint previo antes de escribir figuras.
    atomic_json({'status': 'running', 'signature': sig}, meta_path)
    if semaphore is None:
        raw = download(root, kic, config.quarter, mission=mission)
    else:
        with semaphore:
            raw = download(root, kic, config.quarter, mission=mission)
    curve = preprocess(raw, config)
    plotting.lightcurve(raw, output / 'lightcurve.png', f'{name}: PDCSAP normalizado por segmento')
    plotting.lightcurve(curve, output / 'detrended_lightcurve.png', f'{name}: detrended')
    if config.save_curves:
        save_curve(raw, output / 'original.npz')
        save_curve(curve, output / 'detrended.npz')
    catalog = tce_catalog = toi_catalog = None
    if mission == 'tess' and (root / 'data/tess_toi.csv').exists():
        toi_catalog = pd.read_csv(root / 'data/tess_toi.csv')
    if mission == 'kepler':  # KOI/TCE DR25 sólo describen estrellas Kepler.
        catalog_path = root / 'data/koi_dr25.csv'
        catalog = pd.read_csv(catalog_path) if catalog_path.exists() else None
        tce_path = root / 'data/tce_dr25.csv'
        tce_catalog = pd.read_csv(tce_path) if tce_path.exists() else None
    available = np.ones(len(curve.time), dtype=bool)
    found, rows, first_result = [], [], None
    flipped = None  # Sólo se calcula si alguna señal supera los umbrales (cuesta una búsqueda BLS).
    stop_reason = 'max_detections reached'
    for iteration in range(config.max_planets):
        residual = curve.subset(available)
        if len(residual.time) < max(100, 0.2 * len(curve.time)):
            stop_reason = 'insufficient residual data'
            break
        peaks, power = search(residual, config)
        if first_result is None:
            first_result = power
        selected, features, consistency = None, None, None
        for peak in peaks:
            try:
                measured = extract(residual, peak)
                stability = transit_consistency(residual, peak)
            except ValueError as error:
                logger.debug('%s: pico %.6f no medible: %s', name, peak.period, error)
                continue
            selected, features, consistency = peak, measured, stability
            break
        if selected is None:
            stop_reason = 'no measurable independent peaks'
            break
        if features['depth_snr'] < config.min_snr or features['number_of_transits'] < config.min_transits:
            stop_reason = 'strongest remaining peak below SNR/event threshold'
            break
        rf = float(predict(artifact, [features])[0]) if artifact is not None else np.nan
        if flipped is None:
            flipped = inverted_peaks(curve, config)
        combined = {**features, **consistency,
                    'noise_floor_snr': noise_floor_near(curve, flipped, selected.period, config),
                    'inverted_max_snr': max((snr for _, snr in flipped), default=float('nan')),
                    **protected_measurement(raw, residual, found, selected, config)}
        if features['depth_ppm'] > 0:
            combined['depth_recovery_ratio'] = combined['protected_depth_ppm'] / features['depth_ppm']
        cnn_probability = np.nan
        if cnn_predictor is not None:
            try:
                from .cnn import predict_candidate
                cnn_probability = predict_candidate(cnn_predictor, residual, selected, features)
            except ValueError as error:
                logger.warning('%s: candidato CNN no medible: %s', name, error)
        elif cnn_deferred:
            try:
                from .cnn import candidate_inputs
                cnn_pending[iteration + 1] = candidate_inputs(residual, selected, features)
            except ValueError as error:
                logger.warning('%s: candidato CNN no medible: %s', name, error)
        vetting = vet(combined, config.min_snr, config.min_transits)
        ident = ({'kepid': int(kic)} if mission == 'kepler' else
                 {'mission': mission, 'target': name, 'target_id': int(kic),
                  'model_calibrated': rf_calibrated, 'cnn_calibrated': False})
        row = {**ident, 'detection_order': iteration + 1, 'epoch_bkjd': selected.epoch,
               **combined, 'rf_probability': rf, 'rf_available': artifact is not None,
               'cnn_probability': cnn_probability, 'cnn_available': cnn_predictor is not None,
               **vetting,
               'priority_score': priority_score(combined, rf, vetting['vetting_flags']),
               **match(kic, selected.period, catalog, config.match_tolerance, tce_catalog),
               **(match_toi(kic, selected.period, toi_catalog, config.match_tolerance) if mission == 'tess' else {})}
        row['plot_file'] = f'candidate_{iteration + 1:02d}_folded.png'
        plotting.folded(residual, selected, row, output / row['plot_file'], name)
        repeated = any(duplicate(selected, previous, curve.time) for previous in found)
        available, effectiveness, mask_width, removed_fraction = adaptive_mask(
            curve, available, selected, target_effectiveness=0.9 if repeated else 0.8,
            min_width=2.0 if repeated else 1.5,
            max_removed_fraction=0.20 if repeated else 0.15)
        row.update(mask_effectiveness=effectiveness, mask_width_duration=mask_width,
                   masked_fraction=removed_fraction)
        rows.append(row)
        found.append(selected)
        logger.info('%s: candidato P=%.6fd SNR=%.2f RF=%s CNN=%s',
                    name, selected.period, features['depth_snr'], rf, cnn_probability)
    if cnn_pending:
        from .cnn import save_pending_inputs
        save_pending_inputs(output / 'cnn_inputs.npz', cnn_pending)
    plotting.periodogram(first_result, output / 'bls_periodogram.png')
    families = build_families(rows, found, curve.time) if rows else []
    raw = pd.DataFrame(rows)
    if len(raw):
        raw = raw.sort_values('priority_score', ascending=False)
    if len(raw):
        raw.insert(0, 'raw_rank', np.arange(1, len(raw) + 1))
    atomic_csv(raw, output / 'detections.csv')
    primary_rows = [rows[family.best_candidate] for family in families]
    result = pd.DataFrame(primary_rows)
    if len(result):
        result = result.sort_values('priority_score', ascending=False)
        result.insert(0, 'rank', np.arange(1, len(result) + 1))
        result['raw_detection_count'] = len(rows)
        result['candidate_family_count'] = len(families)
        result['duplicates_removed'] = sum(row['family_relation'] == 'alias' for row in rows)
        result['harmonic_detections'] = sum(row['family_relation'] == 'harmonic' for row in rows)
    add_null_fap(result, raw, curve, cnn_pending)
    atomic_csv(raw, output / 'detections.csv')
    if prune_images(output, result, raw, cnn_pending):
        atomic_csv(raw, output / 'detections.csv')
    atomic_csv(result, output / 'candidates.csv')
    extra = {} if mission == 'kepler' else {
        'mission': mission, 'target': name, 'model_calibrated': rf_calibrated,
        'model_warning': ('RF propio entrenado con disposiciones TFOPWG; la CNN es de Kepler y no cuenta para el triage'
                          if rf_calibrated else
                          'RF/CNN entrenados con Kepler DR25: usar sus probabilidades sólo como orientación')}
    atomic_json({'status': 'complete', 'signature': sig, 'kic': int(kic), **extra, 'config': config.to_dict(),
                 'source': curve.metadata, 'feature_version': FEATURE_VERSION,
                 'raw_detections': len(rows), 'candidate_families': len(families),
                 'candidates': len(families),
                 'duplicates_removed': sum(row['family_relation'] == 'alias' for row in rows),
                 'harmonic_detections': sum(row['family_relation'] == 'harmonic' for row in rows),
                 'duration_at_boundary': sum(bool(row['duration_at_boundary']) for row in rows),
                 'inverted_peaks': [[round(p, 4), round(snr, 2)] for p, snr in flipped or []],
                 'stop_reason': stop_reason, 'seconds': time.monotonic() - started,
                 'rf_available': artifact is not None, 'mask_width_duration_range': [1.5, 4.0],
                 'cnn_available': cnn_predictor is not None,
                 'warning': 'Candidatos de tránsito; no confirmación ni descubrimiento planetario'}, meta_path)
    logger.info('%s finalizado: %d detecciones, %d familias, %.1fs',
                name, len(rows), len(families), time.monotonic() - started)
    return result


def _worker(root, kic, config, force, no_model, semaphore, mission='kepler'):
    try:
        result = scan(Path(root), kic, config, force, no_model, semaphore, mission)
        return {'status': 'complete', 'candidates': len(result)}
    except Exception as error:
        label = missions.get(mission).label(kic)
        logging.getLogger('kepler').debug('Batch %s error', label, exc_info=True)
        logging.getLogger('kepler').warning('%s falló: %s', label, error)
        return {'status': 'failed', 'error': str(error)}


def scan_list(root, input_path, config, limit=None, workers=1, force=False, no_model=False, retry_failed=False,
              mission='kepler'):
    info = missions.get(mission)
    mission = info.key
    if not 1 <= workers <= 4:
        raise ValueError('workers debe estar entre 1 y 4; máximo 2 descargas simultáneas')
    if limit is not None and limit < 1:
        raise ValueError('limit debe ser positivo')
    frame = pd.read_csv(input_path)
    column = next((c for c in info.id_columns if c in frame), None)
    if column is None:
        raise ValueError(f'CSV de entrada debe incluir una columna: {", ".join(info.id_columns)}')
    kics = list(dict.fromkeys(frame[column].dropna().astype(int)))[:limit]
    if not no_model:
        load_model(root, mission)  # Error global de configuración, antes de lanzar estrellas.
    suffix = '' if mission == 'kepler' else f'_{mission}'
    checkpoint = root / f'results/batch_progress{suffix}.json'
    progress = json.loads(checkpoint.read_text(encoding='utf-8')) if checkpoint.exists() else {}
    sig = signature(root, config, no_model, mission)
    pending = []
    for kic in kics:
        entry = progress.get(str(kic), {})
        has_result = (root / 'results' / info.folder(kic) / 'candidates.csv').exists()
        valid = entry.get('signature') == sig
        if force or not valid or (entry.get('status') == 'complete' and not has_result) or (
            entry.get('status') == 'failed' and retry_failed) or entry.get('status') not in ('complete', 'failed'):
            pending.append(kic)
    logging.getLogger('kepler').info('Batch: %d pendientes / %d objetivos', len(pending), len(kics))

    def checkpoint_result(kic, outcome):
        progress[str(kic)] = {**outcome, 'signature': sig}
        atomic_json(progress, checkpoint)

    if workers == 1:
        for kic in pending:
            checkpoint_result(kic, _worker(str(root), kic, config, force, no_model, None, mission))
    elif pending:
        with multiprocessing.Manager() as manager:
            semaphore = manager.BoundedSemaphore(2)
            with ProcessPoolExecutor(max_workers=workers) as pool:
                jobs = {pool.submit(_worker, str(root), kic, config, force, no_model, semaphore, mission): kic
                        for kic in pending}
                for future in as_completed(jobs):
                    kic = jobs[future]
                    try:
                        outcome = future.result()
                    except Exception as error:
                        outcome = {'status': 'failed', 'error': str(error)}
                    checkpoint_result(kic, outcome)
    tables = []
    for kic in kics:
        entry = progress.get(str(kic), {})
        if entry.get('signature') == sig and entry.get('status') == 'complete':
            table = read_candidates(root / 'results' / info.folder(kic) / 'candidates.csv')
            tables.append(table)
    id_column = 'kepid' if mission == 'kepler' else 'target'
    summary = pd.concat(tables, ignore_index=True) if tables else pd.DataFrame(columns=[id_column, 'priority_score'])
    summary = summary.sort_values('priority_score', ascending=False)
    atomic_csv(summary, root / f'results/batch_summary{suffix}.csv')
    return progress
