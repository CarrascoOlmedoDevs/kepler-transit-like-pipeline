"""Equipo ayudante de Sakanet: pide estrellas al panel coordinador, las analiza y
devuelve los resultados. Usa el mismo código, configuración y modelos que el
coordinador (se sincronizan solos). Detener: Ctrl+C (la estrella en curso vuelve a la cola).

    python ayudante.py --server http://192.168.1.20:8769 --token XXXX [--workers 2]

La primera vez guarda servidor, token y nombre en ayudante.json."""
import argparse
import io
import json
import logging
import multiprocessing
import os
from pathlib import Path
import secrets
import socket
import threading
import time
import traceback
import urllib.error
import urllib.request
import zipfile

HERE = Path(__file__).resolve().parent
SETTINGS = HERE / 'ayudante.json'
log = logging.getLogger('ayudante')


def _plain(value):
    """Números de numpy (int64, float32…) a tipos JSON."""
    if hasattr(value, 'item'):
        return value.item()
    raise TypeError(f'No serializable: {type(value).__name__}')


RESTART = 75  # Código de salida: "me he actualizado, vuelve a lanzarme" (lo entiende AYUDAR.bat)
STUCK = 76    # Un proceso de trabajo se colgó analizando: el proceso principal lo relanza.
SCAN_LIMIT = 3600  # Segundos: una estrella normal tarda minutos; más de una hora es un cuelgue.


class Restart(Exception):
    """El coordinador tiene código más nuevo: actualizar y relanzar."""


class Rejected(Exception):
    """El coordinador rechazó la operación (409/400): no tiene sentido reintentar."""


class Client:
    def __init__(self, server, token, helper, name):
        self.server = server.rstrip('/')
        self.token = token
        self.helper = helper
        self.name = name

    def request(self, path, data=None, raw=None, headers=None, timeout=60):
        body = raw if raw is not None else (json.dumps(data, default=_plain).encode() if data is not None else None)
        request = urllib.request.Request(self.server + path, data=body, method='POST' if body else 'GET')
        request.add_header('Authorization', f'Bearer {self.token}')
        request.add_header('Content-Type', 'application/zip' if raw is not None else 'application/json')
        for key, value in (headers or {}).items():
            request.add_header(key, value)
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                content = response.read()
                kind = response.headers.get('Content-Type', '')
        except urllib.error.HTTPError as error:
            try:
                message = json.loads(error.read()).get('error', str(error))
            except Exception:
                message = str(error)
            if error.code == 401:
                raise SystemExit('Token incorrecto: cópialo de nuevo desde el panel coordinador.')
            if error.code in (400, 404, 409):
                raise Rejected(message) from None
            raise ConnectionError(message) from None
        return json.loads(content) if kind.startswith('application/json') else content

    def post(self, path, **data):
        return self.request(path, {'helper': self.helper, 'name': self.name, **data})


def retrying(operation, what, attempts=6):
    for attempt in range(attempts):
        try:
            return operation()
        except (ConnectionError, OSError, urllib.error.URLError) as error:
            if attempt == attempts - 1:
                raise
            wait = min(60, 2 ** (attempt + 1))
            log.warning('%s: sin conexión con el coordinador (%s); reintento en %ss', what, error, wait)
            time.sleep(wait)


_local_version = None


def local_code_version():
    """Versión del código con el que arrancó este proceso (misma cuenta que el coordinador)."""
    global _local_version
    if _local_version is None:
        import hashlib
        from local_panel.cluster import code_snapshot, code_version
        _local_version = code_version({name: hashlib.sha256(content).hexdigest()
                                       for name, content in code_snapshot(HERE).items()})
    return _local_version


def sync_code(client, code_dir=HERE):
    """Descarga del coordinador los archivos de código que difieren. Devuelve los cambiados.
    Sólo escribe rutas de la lista permitida, verifica cada sha256 y no deja nada a medias."""
    import hashlib
    from local_panel.cluster import CODE_FILE
    manifest = retrying(lambda: client.request('/cluster/v1/code'), 'código')['files']
    code_dir = Path(code_dir)
    pending = {}
    for name, wanted in manifest.items():
        if not CODE_FILE.fullmatch(name):
            raise ConnectionError(f'El coordinador ofrece un archivo no permitido: {name[:80]}')
        path = code_dir / name
        if path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == wanted:
            continue
        content = retrying(lambda: client.request('/cluster/v1/code/' + name, timeout=300), name)
        if hashlib.sha256(content).hexdigest() != wanted:
            raise ConnectionError(f'{name} llegó corrupto')
        pending[name] = content
    for name, content in pending.items():  # Todo descargado y verificado: ahora sí se escribe.
        path = code_dir / name
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(path.name + '.nuevo')
        temporary.write_bytes(content)
        os.replace(temporary, path)
    return sorted(pending)


def update_from_coordinator(client):
    """Si el coordinador ejecuta otra versión, la instala aquí. True si hay que relanzar."""
    import sys
    if getattr(sys, 'frozen', False):
        return False  # Sakanet-Ayudante.exe: el lanzador instala sólo código de la versión firmada.
    info = retrying(lambda: client.request('/cluster/v1/info'), 'info')
    wanted = info.get('code_version')
    if not wanted or wanted == local_code_version():
        return False
    print(f'El coordinador tiene una versión nueva de Sakanet ({wanted}). Actualizando…', flush=True)
    changed = sync_code(client)
    if not changed:
        return False
    print('Actualizados: ' + ', '.join(changed[:8]) + (f' y {len(changed) - 8} más' if len(changed) > 8 else ''), flush=True)
    if any(name.startswith('requirements') for name in changed):
        import subprocess
        import sys
        if getattr(sys, 'frozen', False):  # Sakanet-Ayudante.exe: las librerías van dentro del .exe.
            print('Cambiaron las librerías: el .exe se actualizará cuando el coordinador ofrezca uno nuevo.', flush=True)
            return True
        print('Instalando dependencias nuevas…', flush=True)
        subprocess.run([sys.executable, '-m', 'pip', 'install', '-q', '-r', str(HERE / 'requirements.txt')], check=False)
    return True


def check_and_sync(client, root):
    """Comprueba versión y sincroniza modelos/catálogos con los del coordinador."""
    from kepler_detector import PIPELINE_VERSION, FEATURE_VERSION
    from kepler_detector.schema import FEATURE_SCHEMA_HASH
    from kepler_detector.utils import file_hash
    from local_panel.cluster import ASSETS, PROTOCOL
    info = retrying(lambda: client.request('/cluster/v1/info'), 'info')
    if info.get('application') != 'sakanet-cluster' or info.get('protocol') != PROTOCOL:
        raise SystemExit('El servidor no es un coordinador Sakanet compatible.')
    mine = dict(pipeline_version=PIPELINE_VERSION, feature_version=FEATURE_VERSION,
                feature_schema_hash=FEATURE_SCHEMA_HASH)
    for key, value in mine.items():
        if info.get(key) != value:
            raise SystemExit(f'Versión distinta al coordinador ({key}: {value} frente a {info.get(key)}). '
                             'Cierra y vuelve a abrir AYUDAR.bat para que se actualice solo.')
    signed = signed_assets()
    for name in ASSETS:
        path = root / name
        wanted = info['assets'].get(name)
        if signed is not None and wanted != signed.get(name):
            # Modelos (joblib = pickle) y catálogos: en el .exe de voluntario, sólo los firmados.
            raise SystemExit(f'El coordinador ofrece un {name} que no está en la versión firmada; '
                             'se esperará a que la publique.')
        if wanted is None:
            if path.exists():
                path.unlink()  # El coordinador no lo usa: tampoco aquí, o la firma no coincidiría.
            continue
        if path.exists() and file_hash(path) == wanted:
            continue
        log.info('Descargando %s del coordinador', name)
        content = retrying(lambda: client.request('/cluster/v1/assets/' + name, timeout=600), name)
        import hashlib
        if hashlib.sha256(content).hexdigest() != wanted:
            raise ConnectionError(f'{name} llegó corrupto')
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(path.name + '.tmp')
        temporary.write_bytes(content)
        os.replace(temporary, path)
    return info


def signed_assets():
    """Hashes firmados de modelos y catálogos (sólo en Sakanet-Ayudante.exe; None si no aplica)."""
    path = os.environ.get('SAKANET_RELEASE')
    if not path:
        return None
    return json.loads(Path(path).read_text(encoding='utf-8')).get('assets', {})


def pack(folder):
    from local_panel.cluster import RESULT_FILES
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(folder.iterdir()):
            if path.is_file() and RESULT_FILES.fullmatch(path.name):
                archive.write(path, path.name)
    return buffer.getvalue()


def watchdog(client, job, kic, stop, limit=None):
    """Si el análisis no termina en SCAN_LIMIT (p. ej. una descarga de MAST colgada sin timeout),
    suelta la estrella y termina este proceso para que se relance limpio."""
    if stop.wait(SCAN_LIMIT if limit is None else limit):
        return
    log.error('KIC %s: el análisis lleva más de %d min sin terminar; se reinicia este proceso',
              kic, SCAN_LIMIT // 60)
    try:
        client.post('/cluster/v1/release', job=job, kic=kic)
    except Exception:
        pass
    logging.shutdown()
    # Hijo de varios procesos: el principal lo relanza. Proceso único: AYUDAR.bat/systemd relanzan con 75.
    os._exit(STUCK if multiprocessing.parent_process() is not None else RESTART)


def process(client, root, task):
    from config import Config
    from kepler_detector.scanner import scan
    job, kic = task['job'], int(task['kic'])
    stop = threading.Event()

    def heartbeat():
        every = max(5, min(60, task.get('lease_seconds', 600) / 4))
        while not stop.wait(every):
            try:
                if not client.post('/cluster/v1/heartbeat', job=job, kic=kic).get('keep'):
                    log.warning('KIC %s: el coordinador la reasignó; se terminará igualmente', kic)
                    return
            except Exception as error:
                log.warning('Latido fallido: %s', error)

    beat = threading.Thread(target=heartbeat, daemon=True)
    beat.start()
    started = time.monotonic()
    if task.get('task') == 'build':
        return process_build(client, root, task, stop, started)
    threading.Thread(target=watchdog, args=(client, job, kic, stop), daemon=True).start()
    try:
        from kepler_detector import missions
        info = missions.get(task.get('mission', 'kepler'))
        log.info('%s: analizando…', info.label(kic))
        scan(root, kic, Config(), no_model=task.get('no_model', False), mission=info.key)
        folder = root / 'results' / info.folder(kic)
        meta = json.loads((folder / 'metadata.json').read_text(encoding='utf-8'))
        if meta.get('signature') != task['signature']:
            raise RuntimeError('La firma del análisis no coincide con la del coordinador '
                               '(modelos o versión distintos)')
        payload = pack(folder)
    except Exception as error:
        stop.set()
        traceback.print_exc()
        try:
            retrying(lambda: client.post('/cluster/v1/fail', job=job, kic=kic,
                                         error=f'{type(error).__name__}: {error}'), 'fallo')
        except Rejected as rejected:
            log.warning('KIC %s: %s', kic, rejected)
        return 'failed'
    stop.set()
    try:
        retrying(lambda: client.request('/cluster/v1/result', raw=payload, timeout=600, headers={
            'X-Helper': client.helper, 'X-Name': client.name.encode('ascii', 'replace').decode(),
            'X-Job': job, 'X-Kic': str(kic)}), 'envío')
    except Rejected as rejected:
        log.warning('KIC %s: resultado no aceptado: %s', kic, rejected)
        return 'rejected'
    log.info('KIC %s: enviado (%.0f s)', kic, time.monotonic() - started)
    remember(root, folder, info, kic, time.monotonic() - started)
    tidy(root, info, kic)
    return 'complete'


KEEP_CURVES = 300   # Estrellas cuyas gráficas guarda el panel de Umbra.exe (las más recientes).


def plot_curve(root, mission, kic, target, period=None, epoch=None, duration_hours=None):
    """Gráficas ligeras para el panel del voluntario: curva completa y, si hay señal, plegada.
    Usa la caché local; si ya no está, la descarga de MAST (como al analizar)."""
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    import numpy as np
    from kepler_detector import missions
    from kepler_detector.mast import download
    info = missions.get(mission)
    curve = download(Path(root), int(kic), mission=info.key)
    t, f = np.asarray(curve.time, float), np.asarray(curve.flux, float)
    ok = np.isfinite(t) & np.isfinite(f)
    t, f = t[ok], f[ok]
    target = Path(target)
    target.mkdir(parents=True, exist_ok=True)
    median = np.nanmedian(f)
    ppm = (f / median - 1) * 1e6 if median else f
    fig, ax = plt.subplots(figsize=(10, 3.2), dpi=110)
    ax.plot(t, ppm, ',', color='#3a4a8a', alpha=0.6)
    ax.set_xlabel('tiempo (BKJD, días)')
    ax.set_ylabel('flujo relativo (ppm)')
    low, high = np.nanpercentile(ppm, [0.5, 99.5])
    ax.set_ylim(low - 0.2 * (high - low), high + 0.2 * (high - low))
    ax.set_title(info.label(kic))
    fig.tight_layout()
    fig.savefig(target / 'lightcurve.png')
    plt.close(fig)
    if period and epoch is not None and period > 0:
        hours = (((t - epoch) / period + 0.5) % 1 - 0.5) * period * 24
        window = max(3 * (duration_hours or 6), 12)
        near = np.abs(hours) < window
        if near.sum() > 20:
            fig, ax = plt.subplots(figsize=(10, 3.2), dpi=110)
            ax.plot(hours[near], ppm[near], '.', ms=2, color='#8a93b8', alpha=0.6)
            bins = np.linspace(-window, window, 61)
            index = np.digitize(hours[near], bins)
            centers = [(bins[i - 1] + bins[i]) / 2 for i in range(1, len(bins)) if np.any(index == i)]
            means = [np.median(ppm[near][index == i]) for i in range(1, len(bins)) if np.any(index == i)]
            ax.plot(centers, means, '-', color='#e8952f', lw=2)
            ax.set_xlabel('horas desde el centro del tránsito')
            ax.set_ylabel('flujo relativo (ppm)')
            ax.set_title(f'{info.label(kic)} · plegada en P = {period:.4f} d')
            fig.tight_layout()
            fig.savefig(target / 'candidate_01_folded.png')
            plt.close(fig)


def remember(root, folder, info, kic, seconds):
    """Umbra.exe: apunta la estrella en el historial de este PC y guarda sus gráficas para su panel."""
    base = os.environ.get('UMBRA_HISTORY')
    if not base:
        return
    try:
        import csv
        import shutil

        def number(value):
            try:
                return round(float(value), 4)
            except (TypeError, ValueError):
                return None
        base = Path(base)
        rows = []
        if (folder / 'candidates.csv').exists():
            with (folder / 'candidates.csv').open(encoding='utf-8', newline='') as stream:
                rows = list(csv.DictReader(stream))
        best = rows[0] if rows else {}
        record = dict(kic=int(kic), mission=info.key, label=info.label(kic), t=round(time.time()),
                      seconds=round(seconds), signals=len(rows), period=number(best.get('period_days')),
                      snr=number(best.get('depth_snr')), depth=number(best.get('depth_ppm')),
                      epoch=number(best.get('epoch_bkjd')), duration=number(best.get('duration_hours')))
        target = base / 'curvas' / f'{info.key}_{int(kic)}'
        try:
            plot_curve(root, info.key, kic, target, record['period'], record['epoch'], record['duration'])
        except Exception as error:
            log.warning('KIC %s: no se pudo dibujar la curva para el panel: %s', kic, error)
        with (base / 'historial.jsonl').open('a', encoding='utf-8') as stream:
            stream.write(json.dumps(record) + '\n')
        kept = sorted((base / 'curvas').iterdir(), key=lambda path: path.stat().st_mtime)
        for old in kept[:-KEEP_CURVES]:
            shutil.rmtree(old, ignore_errors=True)
    except Exception as error:  # El panel es un extra: nunca debe impedir el análisis.
        log.warning('KIC %s: no se pudo guardar en el historial del panel: %s', kic, error)


def tidy(root, info, kic):
    """El coordinador ya guarda el resultado: el ayudante borra su copia y las curvas descargadas
    de esa estrella (cada estrella se analiza una sola vez, y así el disco no se llena)."""
    import shutil
    from kepler_detector.mast import cache_path
    try:
        shutil.rmtree(Path(root) / 'results' / info.folder(kic), ignore_errors=True)
        base = cache_path(Path(root), kic, None, info.key)
        for path in base.parent.glob(base.stem + '*'):
            path.unlink(missing_ok=True)
        ids = (f'{int(kic):09d}', f'{int(kic):016d}')
        for path in (Path(root) / 'cache' / 'mast').glob('mastDownload/*/*'):  # una carpeta por descarga
            if any(i in path.name for i in ids):
                shutil.rmtree(path, ignore_errors=True)
    except OSError as error:
        log.warning('KIC %s: no se pudo limpiar la copia local: %s', kic, error)


def watch_parent(pid):
    """Ayudante lanzado por el panel: termina si el panel se cierra."""
    from local_panel.jobs import alive
    while alive(pid):
        time.sleep(3)
    os._exit(0)


def process_build(client, root, task, stop, started):
    """Entrenamiento repartido: medir los KOI de una estrella y devolver sus variables."""
    from config import Config
    from kepler_detector.builder import star_records
    job, kic = task['job'], int(task['kic'])
    try:
        config = Config(**{**task['config'], 'durations': tuple(task['config']['durations'])})
        if config.to_dict() != Config().to_dict():
            raise RuntimeError('Configuración distinta a la de este equipo; actualiza Sakanet')
        log.info('KIC %s: midiendo %d KOI para entrenar…', kic, len(task['signals']))
        results = star_records(root, kic, [tuple(s) for s in task['signals']], config,
                               mission=task.get('mission', 'kepler'))
    except Exception as error:
        stop.set()
        traceback.print_exc()
        try:
            retrying(lambda: client.post('/cluster/v1/fail', job=job, kic=kic,
                                         error=f'{type(error).__name__}: {error}'), 'fallo')
        except Rejected as rejected:
            log.warning('KIC %s: %s', kic, rejected)
        return 'failed'
    stop.set()
    try:
        retrying(lambda: client.post('/cluster/v1/build_result', job=job, kic=kic, results=results), 'envío')
    except Rejected as rejected:
        log.warning('KIC %s: resultado no aceptado: %s', kic, rejected)
        return 'rejected'
    log.info('KIC %s: %d KOI enviados (%.0f s)', kic, len(results), time.monotonic() - started)
    return 'complete'


def run_worker(server, token, helper, name, root, idle_exit=False, max_tasks=None, parent=None):
    import sys
    if os.environ.get('UMBRA_LOG') and (sys.stderr is None or getattr(sys, 'frozen', False)):
        # Umbra.exe no tiene consola: cada proceso escribe en el registro que muestra su panel.
        # Antes que nada: los registros del análisis se atan a la salida que haya al crearse.
        sys.stdout = sys.stderr = open(os.environ['UMBRA_LOG'], 'a', encoding='utf-8', buffering=1, errors='replace')
    if parent:
        threading.Thread(target=watch_parent, args=(parent,), daemon=True).start()
    from kepler_detector.utils import setup
    root = setup(Path(root))
    logging.basicConfig(level=logging.INFO, format=f'%(asctime)s [{name}] %(message)s', datefmt='%H:%M:%S')
    client = Client(server, token, helper, name)
    # Versión del coordinador con la que arranca este proceso (main() ya se ha sincronizado con ella).
    accepted = check_and_sync(client, root).get('code_version')
    log.info('Conectado a %s', server)
    done, idle, current, short = 0, 0, None, False
    try:
        while max_tasks is None or done < max_tasks:
            from recursos import memory_ok
            if not memory_ok():
                if not short:
                    log.info('Poca memoria libre en este PC; espero antes de pedir otra estrella…')
                short = True
                time.sleep(15)
                continue
            short = False
            task = retrying(lambda: client.post('/cluster/v1/claim', caps=['build', 'missions', 'build-missions']), 'pedir trabajo', attempts=1000)
            if accepted and task.get('code_version') and task['code_version'] != accepted:
                # El coordinador se ha reiniciado con código nuevo: soltar la estrella y actualizarse.
                if task.get('job'):
                    try:
                        client.post('/cluster/v1/release', job=task['job'], kic=task['kic'])
                    except Exception:
                        pass
                raise Restart()
            if not task.get('job'):
                if idle_exit:
                    break
                idle = min(idle + 1, 6)
                if idle == 1:
                    log.info('Sin estrellas pendientes; esperando trabajo…')
                time.sleep(5 * idle)
                continue
            if idle:
                check_and_sync(client, root)  # Tras una espera, el coordinador pudo cambiar de modelo.
            idle, current = 0, task
            if process(client, root, task) == 'rejected':
                check_and_sync(client, root)  # p. ej. el coordinador acaba de entrenar un modelo nuevo
            current = None
            done += 1
    except KeyboardInterrupt:
        if current:
            try:
                client.post('/cluster/v1/release', job=current['job'], kic=current['kic'])
                log.info('KIC %s devuelta a la cola', current['kic'])
            except Exception:
                pass
    return done


def _worker_process(*args):
    try:
        run_worker(*args)
    except Restart:
        raise SystemExit(RESTART)


def normalize_server(server):
    """'192.168.1.20' -> 'http://192.168.1.20:8769'. Una dirección con ruta o con puerto (p. ej.
    'https://codevs.live/sakanet', detrás de un proxy) se respeta tal cual, sin la barra final."""
    from urllib.parse import urlsplit
    server = server.strip().rstrip('/')
    if not server.startswith(('http://', 'https://')):
        server = 'http://' + server
    parts = urlsplit(server)
    if parts.scheme == 'http' and parts.port is None and not parts.path:
        server += ':8769'
    return server


def settings(args):
    path = args.settings
    saved = json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}
    server = args.server or saved.get('server')
    token = args.token or saved.get('token')
    if not server:
        server = input('Dirección del coordinador (ej. http://192.168.1.20:8769): ').strip()
    if not token:
        token = input('Token (lo muestra el panel coordinador): ').strip()
    server = normalize_server(server)
    name = args.name or saved.get('name') or socket.gethostname()
    helper = saved.get('helper') or secrets.token_hex(8)
    if args.limite is None:
        args.limite = saved.get('limite', 50)
    if args.workers is None:
        args.workers = saved.get('workers')
    if args.workers is None:
        cores = os.cpu_count() or 2
        suggested = max(1, min(8, cores // 2))
        answer = input(f'¿Cuántas estrellas a la vez? Este PC tiene {cores} hilos [{suggested}]: ').strip()
        args.workers = int(answer) if answer.isdigit() else suggested
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(dict(server=server, token=token, name=name, helper=helper,
                                    workers=args.workers, limite=args.limite), indent=2), encoding='utf-8')
    return server, token, name, helper


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--server')
    parser.add_argument('--token')
    parser.add_argument('--name', help='Nombre visible en el panel; por defecto el del PC')
    parser.add_argument('--workers', type=int, help='Estrellas en paralelo (1-8); se recuerda')
    parser.add_argument('--limite', type=float, help='Máximo %% de los recursos libres del PC que usa '
                        'el ayudante (por defecto 50; 100 = sin límite); se recuerda')
    parser.add_argument('--root', type=Path, default=HERE / 'ayudante_datos',
                        help='Carpeta de trabajo y caché de este ayudante')
    parser.add_argument('--idle-exit', action='store_true', help='Salir cuando no quede trabajo')
    parser.add_argument('--settings', type=Path, default=SETTINGS, help=argparse.SUPPRESS)
    parser.add_argument('--parent', type=int, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    server, token, name, helper = settings(args)
    if not 1 <= args.workers <= 8:
        parser.error('--workers debe estar entre 1 y 8')
    if not 5 <= args.limite <= 100:
        parser.error('--limite debe estar entre 5 y 100')
    try:
        if update_from_coordinator(Client(server, token, helper, name)):
            print('Sakanet actualizado. Reiniciando el ayudante…', flush=True)
            return RESTART
    except (ConnectionError, OSError, urllib.error.URLError) as error:
        print(f'No se pudo comprobar si hay actualización ({error}); se sigue con la versión actual.', flush=True)
    from recursos import limit
    print(f'Ayudante "{name}" -> {server} - {args.workers} proceso(s).', flush=True)
    print('Recursos: ' + limit(args.limite), flush=True)  # Antes de lanzar procesos: lo heredan.
    if args.workers == 1:
        try:
            run_worker(server, token, helper, name, args.root, args.idle_exit, parent=args.parent)
        except Restart:
            return RESTART  # Al relanzarse, main() descarga la versión nueva.
        return 0
    def spawn(n):
        process_ = multiprocessing.Process(target=_worker_process, args=(
            server, token, f'{helper}-{n}', f'{name} #{n}', args.root, args.idle_exit, None, args.parent))
        process_.start()
        return process_

    processes = []
    for n in range(1, args.workers + 1):
        processes.append(spawn(n))
        time.sleep(2)  # Escalonar la sincronización inicial.
    try:
        while any(process_.is_alive() for process_ in processes):
            for index, process_ in enumerate(processes):
                if not process_.is_alive() and process_.exitcode == STUCK:
                    print(f'{name} #{index + 1}: se colgó analizando; se relanza.', flush=True)
                    processes[index] = spawn(index + 1)
            time.sleep(5)
    except KeyboardInterrupt:
        for process_ in processes:
            process_.join(timeout=30)
    return RESTART if any(process_.exitcode == RESTART for process_ in processes) else 0


if __name__ == '__main__':
    raise SystemExit(main())
