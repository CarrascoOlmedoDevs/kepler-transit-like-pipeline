"""Umbra.exe: programa de voluntario de Umbra (motor Sakanet) para Windows en un solo archivo, sin instalar Python.

- Es una aplicación de escritorio: ventana propia (WebView2) con el panel del voluntario, e icono
  junto al reloj. Cerrar la ventana deja Umbra trabajando; «Salir de Umbra» lo para del todo.
- La primera vez pide el token en la propia ventana. Cada proceso analiza una estrella.
- Se actualiza solo en dos niveles:
    * código del análisis: se sincroniza con el coordinador como en AYUDAR.bat (rápido, pocos KB);
    * el propio .exe (Python y librerías): si el coordinador ofrece otro, lo descarga, se sustituye
      y se relanza.
- Todo lo suyo vive en %LOCALAPPDATA%\\Umbra (código, caché, configuración).
- Seguridad: sólo ejecuta código, modelos y versiones del .exe que figuren en una versión firmada con
  la clave privada del coordinador (exe/firmar.py). Aunque alguien tomara el servidor, no podría hacer
  que este programa ejecute nada distinto.

    Umbra.exe           abrir Umbra (si ya está en marcha, muestra su ventana)
    Umbra.exe --inicio  arranque con Windows: empieza en segundo plano"""
import base64
import hashlib
import json
import multiprocessing
import os
from pathlib import Path
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
import re
import urllib.error
import urllib.request

LOCAL = Path(os.environ.get('LOCALAPPDATA') or Path.home())
APP = LOCAL / 'Umbra'
OLD_APP = LOCAL / 'SakanetAyudante'   # Nombre anterior: se migra solo.
CODE = APP / 'codigo'
DATA = APP / 'datos'
SETTINGS = APP / 'ayudante.json'
LAUNCHER = APP / 'lanzador.json'
DEFAULT_SERVER = 'https://codevs.live/umbra'
RESTART = 75
RUN_KEY = r'Software\Microsoft\Windows\CurrentVersion\Run'
RUN_NAME = 'Umbra'
OLD_RUN_NAME = 'SakanetAyudante'
FROZEN = getattr(sys, 'frozen', False)
RELEASE = APP / 'release.json'
# Clave pública de firma de Sakanet (la privada sólo está en el PC del coordinador).
PUBLIC_KEY = 'KImIJUcEp9lNyfSQjaavUfws91PzYcSJwG89Ifdvu/M='
# Mismas rutas que local_panel.cluster.CODE_FILE: nada fuera de la carpeta de código.
CODE_FILE = re.compile(r'(?!AYUDAR\.bat$)(?:[A-Za-z0-9_]+\.(?:py|bat)|requirements[a-z-]*\.txt|'
                       r'(?:kepler_detector|local_panel)/[A-Za-z0-9_]+\.py|'
                       r'local_panel/static/[A-Za-z0-9_.-]+\.(?:html|js|css|svg)|'
                       r'local_panel/static/fonts/[A-Za-z0-9_.-]+\.(?:woff2|txt))')


class Unsigned(Exception):
    """El coordinador no ofrece una versión con firma válida."""


def say(text=''):
    print(text, flush=True)


def load(path):
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.tmp')
    temporary.write_text(json.dumps(data, indent=2), encoding='utf-8')
    os.replace(temporary, path)


# --------------------------------------------------------------------------- coordinador
def fetch(server, token, path, timeout=60):
    request = urllib.request.Request(server.rstrip('/') + path)
    request.add_header('Authorization', f'Bearer {token}')
    return urllib.request.urlopen(request, timeout=timeout)


def coordinator_info(server, token):
    with fetch(server, token, '/cluster/v1/info') as response:
        return json.loads(response.read())


def normalize(server):
    server = server.strip().rstrip('/')
    if not server.startswith(('http://', 'https://')):
        server = 'https://' + server
    return server


# --------------------------------------------------------------------------- configuración
def configured():
    saved = load(SETTINGS)
    return bool(saved.get('server') and saved.get('token') and saved.get('workers'))


def apply_setup(data):
    """Configuración desde la ventana de Umbra (primera vez o «Cambiar token»)."""
    saved, launcher = load(SETTINGS), load(LAUNCHER)
    server = normalize(str(data.get('server') or saved.get('server') or DEFAULT_SERVER))
    token = str(data.get('token') or '').strip()
    if not token:
        raise ValueError('Pega tu token personal.')
    try:
        coordinator_info(server, token)
    except urllib.error.HTTPError as error:
        if error.code == 401:
            raise ValueError('Token incorrecto o bloqueado. Cópialo otra vez desde la web.') from None
        raise ValueError(f'El coordinador respondió con un error ({error.code}). Prueba en un momento.') from None
    except (OSError, ValueError):
        raise ValueError('No se pudo conectar con Umbra. Revisa la conexión a internet.') from None
    cores = max(1, min(8, os.cpu_count() or 2))
    workers = int(data.get('workers') or saved.get('workers') or max(1, cores // 2))
    saved.update(server=server, token=token, workers=max(1, min(cores, workers)),
                 name=saved.get('name') or socket.gethostname(),
                 helper=saved.get('helper') or secrets.token_hex(8), limite=saved.get('limite', 50))
    save(SETTINGS, saved)
    launcher['autostart'] = bool(data.get('autostart', True))
    save(LAUNCHER, launcher)
    set_autostart(launcher['autostart'])
    return dict(ok=True)


def set_autostart(enabled):
    if os.name != 'nt' or not FROZEN:
        return
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
            try:
                winreg.DeleteValue(key, OLD_RUN_NAME)  # Entrada del nombre anterior (Sakanet-Ayudante).
            except FileNotFoundError:
                pass
            if enabled:
                winreg.SetValueEx(key, RUN_NAME, 0, winreg.REG_SZ, f'"{sys.executable}" --inicio')
            else:
                try:
                    winreg.DeleteValue(key, RUN_NAME)
                except FileNotFoundError:
                    pass
    except OSError as error:
        say(f'No se pudo configurar el arranque automático: {error}')


def migrate():
    """Instalaciones con el nombre anterior (SakanetAyudante): se renombra la carpeta, sin perder nada."""
    if OLD_APP.is_dir() and not APP.exists():
        try:
            OLD_APP.rename(APP)
        except OSError as error:
            say(f'No se pudo renombrar {OLD_APP} ({error}); se empieza en {APP}.')


# --------------------------------------------------------------------------- una sola copia
_mutex = None


def single_instance():
    """False si ya hay otro Umbra en marcha en esta sesión."""
    global _mutex
    if os.name != 'nt':
        return True
    import ctypes
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.CreateMutexW.restype = ctypes.c_void_p
    # Una copia por carpeta de instalación (así también se puede probar en otra carpeta).
    _mutex = kernel.CreateMutexW(None, False, 'Local\\Umbra-' + hashlib.sha1(str(APP).lower().encode()).hexdigest()[:12])
    return ctypes.get_last_error() != 183  # ERROR_ALREADY_EXISTS


def release_instance():
    global _mutex
    if _mutex:
        import ctypes
        ctypes.WinDLL('kernel32').CloseHandle(ctypes.c_void_p(_mutex))
        _mutex = None


# --------------------------------------------------------------------------- actualización del .exe
_own_hash = None


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as stream:
        for block in iter(lambda: stream.read(1 << 20), b''):
            digest.update(block)
    return digest.hexdigest()


def clean_old_exe():
    if FROZEN:
        me = Path(sys.executable)
        for old in me.parent.glob(me.name + '.viejo*'):
            try:
                old.unlink()
            except OSError:
                pass  # Aún en uso por la copia anterior; se borrará la próxima vez.


def update_exe(settings, release):
    """Si la versión firmada trae otro .exe, lo descarga, se sustituye y lo lanza. True = salir."""
    global _own_hash
    if not FROZEN or not release.get('exe'):
        return False
    try:
        offered = coordinator_info(settings['server'], settings['token']).get('exe')
    except (OSError, ValueError):
        return False
    if not offered or offered.get('sha256') != release['exe']:
        return False  # Sólo el .exe que figura en la versión firmada.
    me = Path(sys.executable)
    if _own_hash is None:
        _own_hash = sha256_file(me)
    if offered['sha256'] == _own_hash:
        return False
    say(f'Hay una versión nueva del programa ({offered.get("size", 0) / 2**20:.0f} MB). Descargando…')
    new = me.with_name(me.name + '.nuevo')
    try:
        digest = hashlib.sha256()
        with fetch(settings['server'], settings['token'], '/cluster/v1/exe', timeout=600) as response, \
                open(new, 'wb') as stream:
            for block in iter(lambda: response.read(1 << 20), b''):
                digest.update(block)
                stream.write(block)
        if digest.hexdigest() != offered['sha256']:
            raise ValueError('la descarga llegó corrupta')
        old = me.with_name(f'{me.name}.viejo{int(time.time())}')
        os.replace(me, old)          # Windows deja renombrar un .exe en marcha, no sobrescribirlo.
        try:
            os.replace(new, me)
        except OSError:
            os.replace(old, me)
            raise
    except (OSError, ValueError) as error:
        say(f'No se pudo actualizar el programa ({error}); se sigue con esta versión.')
        try:
            new.unlink()
        except OSError:
            pass
        return False
    say('Programa actualizado. Reiniciando…')
    release_instance()
    # Sin esto, la copia nueva se creería hija de esta y usaría su carpeta temporal, que se borra al salir.
    subprocess.Popen([str(me), *sys.argv[1:]], env={**os.environ, 'PYINSTALLER_RESET_ENVIRONMENT': '1'})
    return True


# --------------------------------------------------------------------------- versión firmada
def verify(text, signature):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    from cryptography.exceptions import InvalidSignature
    try:
        Ed25519PublicKey.from_public_bytes(base64.b64decode(PUBLIC_KEY)).verify(
            base64.b64decode(signature), text.encode('utf-8'))
    except (InvalidSignature, ValueError):
        raise Unsigned('la firma de la versión no es válida') from None
    return json.loads(text)


def signed_release(settings):
    """Versión firmada que ofrece el coordinador, comprobada. Nunca acepta una más antigua."""
    try:
        with fetch(settings['server'], settings['token'], '/cluster/v1/firma') as response:
            offered = json.loads(response.read())
    except urllib.error.HTTPError as error:
        if error.code == 404:
            raise Unsigned('el coordinador todavía no ha publicado una versión firmada') from None
        raise
    release = verify(offered['release'], offered['signature'])
    previous = load(RELEASE)
    if previous and release.get('created', 0) < previous.get('created', 0):
        raise Unsigned('el coordinador ofrece una versión firmada más antigua que la instalada')
    save(RELEASE, release)
    return release


def sync_code(settings, release):
    """Deja la carpeta de código exactamente como dice la versión firmada."""
    wanted = release['code']
    if any(not CODE_FILE.fullmatch(name) for name in wanted):
        raise Unsigned('la versión firmada contiene rutas no permitidas')
    pending = {}
    for name, digest in wanted.items():
        path = CODE / name
        if path.is_file() and sha256_file(path) == digest:
            continue
        with fetch(settings['server'], settings['token'], '/cluster/v1/code/' + name, timeout=300) as response:
            content = response.read()
        if hashlib.sha256(content).hexdigest() != digest:
            raise Unsigned(f'el coordinador sirve un {name} distinto del firmado')
        pending[name] = content
    for name, content in pending.items():
        path = CODE / name
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(path.name + '.nuevo')
        temporary.write_bytes(content)
        os.replace(temporary, path)
    for path in list(CODE.rglob('*')):  # Nada que no esté firmado (incluidas cachés compiladas).
        name = path.relative_to(CODE).as_posix()
        if path.is_file() and name not in wanted:
            path.unlink()
    if pending:
        say(f'Código actualizado a la versión firmada ({len(pending)} archivos).')


def prepare(settings):
    """Versión firmada + código al día. Devuelve la versión, o None si hay que esperar."""
    try:
        release = signed_release(settings)
        if update_exe(settings, release):
            raise SystemExit(0)
        sync_code(settings, release)
        return release
    except Unsigned as error:
        say(f'No se puede trabajar todavía: {error}. Se reintenta en 10 min.')
    except (OSError, ValueError, KeyError) as error:
        say(f'Sin conexión con el coordinador ({error}). Se reintenta en 1 min.')
        return 'red'
    return None


# --------------------------------------------------------------------------- trabajo
def ensure_code():
    """Primera vez: copia el código que viene dentro del .exe; luego lo mantiene el coordinador."""
    if (CODE / 'ayudante.py').is_file():
        return
    bundled = Path(getattr(sys, '_MEIPASS', Path(__file__).resolve().parent)) / 'codigo'
    if bundled.is_dir():   # Sin copia de arranque, sync_code lo descarga todo de la versión firmada.
        shutil.copytree(bundled, CODE, dirs_exist_ok=True)


def work(argv):
    """Proceso nuevo en cada vuelta: así carga siempre el código recién sincronizado."""
    sys.dont_write_bytecode = True   # La carpeta de código sólo contiene lo firmado.
    if sys.stdout is None or FROZEN:
        sys.stdout = sys.stderr = open(APP / 'umbra.log', 'a', encoding='utf-8', buffering=1, errors='replace')
    os.environ['SAKANET_RELEASE'] = str(RELEASE)
    os.environ['UMBRA_HISTORY'] = str(APP)   # Historial y gráficas de este PC para el panel.
    os.environ['UMBRA_LOG'] = str(APP / 'umbra.log')   # Registro que muestra el panel («Actividad»).
    sys.path.insert(0, str(CODE))
    os.chdir(CODE)
    import ayudante
    sys.exit(ayudante.main(argv))


def draw_curve(mission, kic, period, epoch, duration):
    """Proceso aparte: usa el código firmado para descargar y dibujar la curva de una estrella."""
    sys.dont_write_bytecode = True
    if sys.stdout is None or FROZEN:
        sys.stdout = sys.stderr = open(APP / 'umbra.log', 'a', encoding='utf-8', buffering=1, errors='replace')
    sys.path.insert(0, str(CODE))
    os.chdir(CODE)
    import ayudante
    from kepler_detector.utils import setup
    ayudante.plot_curve(setup(DATA), mission, kic, APP / 'curvas' / f'{mission}_{kic}', period, epoch, duration)


def title(text):
    if os.name == 'nt':
        import ctypes
        ctypes.windll.kernel32.SetConsoleTitleW(text)


class Control:
    """Estado compartido entre la ventana, el icono de la bandeja, el panel y el trabajo."""
    def __init__(self):
        self.paused = threading.Event()
        self.restart = threading.Event()
        self.ready = threading.Event()      # Hay token y ajustes: se puede trabajar.
        self.process = None
        self.window = None
        self.tray = None
        self.quitting = False
        self.hinted = False
        if configured():
            self.ready.set()

    def running(self):
        return self.process is not None and self.process.is_alive()

    def is_configured(self):
        return self.ready.is_set()

    @staticmethod
    def set_autostart(enabled):
        set_autostart(enabled)

    def setup(self, data):
        result = apply_setup(data)
        if self.ready.is_set():
            self.restart.set()          # Token o servidor nuevos: se relanza el trabajo.
        self.ready.set()
        return result

    _curve_lock = threading.Lock()

    def make_curve(self, mission, kic, record):
        """Dibuja la curva de una estrella antigua (la descarga de MAST si hace falta). Hasta 3 min."""
        with self._curve_lock:
            process = multiprocessing.Process(target=draw_curve, args=(
                mission, kic, record.get('period'), record.get('epoch'), record.get('duration')), name='curva')
            process.start()
            process.join(timeout=180)
            if process.is_alive():
                kill_tree(process.pid)
                return False
            return process.exitcode == 0

    def toggle_pause(self):
        if self.paused.is_set():
            self.paused.clear()
        else:
            self.paused.set()

    def show(self):
        if self.window is not None:
            self.window.show()
            self.window.restore()

    def quit(self):
        if self.quitting:
            return
        self.quitting = True
        self.paused.set()                   # El supervisor para el trabajo y termina.
        if self.process is not None and self.process.is_alive():
            kill_tree(self.process.pid)
        if self.tray is not None:
            try:
                self.tray.stop()
            except Exception:
                pass
        if self.window is not None:
            try:
                self.window.destroy()
            except Exception:
                pass


def kill_tree(pid):
    """Para el trabajo y todos sus procesos (las estrellas en curso vuelven a la cola del coordinador)."""
    subprocess.run(['taskkill', '/F', '/T', '/PID', str(pid)], capture_output=True,
                   creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))


def setup_log():
    """El .exe no tiene consola: todo lo que se escribiría en ella va a %LOCALAPPDATA%\\Umbra\\umbra.log."""
    if not FROZEN and sys.stdout is not None:
        return
    APP.mkdir(parents=True, exist_ok=True)
    path = APP / 'umbra.log'
    try:
        if path.exists() and path.stat().st_size > 5 << 20:
            os.replace(path, APP / 'umbra.log.1')
    except OSError:
        pass
    stream = open(path, 'a', encoding='utf-8', buffering=1, errors='replace')
    sys.stdout = sys.stderr = stream


def supervise(control):
    """Hilo de trabajo. Si algo falla de forma inesperada, se anota y se vuelve a intentar."""
    import traceback
    while not control.quitting:
        try:
            return supervise_once(control)
        except Exception:
            traceback.print_exc()
            say('Error inesperado en Umbra; se reintenta en 60 s.')
            for _ in range(60):
                if control.quitting:
                    return
                time.sleep(1)


def supervise_once(control):
    """Versión firmada, código al día y el ayudante en un proceso aparte."""
    control.ready.wait()
    if control.quitting:
        return
    settings = load(SETTINGS)
    set_autostart(load(LAUNCHER).get('autostart', False))
    ensure_code()
    say('=== Umbra: buscando planetas ===')
    failures = 0
    try:
        while not control.quitting:
            if control.paused.is_set():
                say('En pausa.')
                while control.paused.is_set() and not control.quitting:
                    time.sleep(1)
                if control.quitting:
                    return
                say('Reanudado.')
            control.restart.clear()
            settings = load(SETTINGS) or settings
            release = prepare(settings)
            if not isinstance(release, dict):
                for _ in range(60 if release == 'red' else 600):
                    if control.quitting or control.restart.is_set():
                        break
                    time.sleep(1)
                continue
            process = multiprocessing.Process(target=work, args=(
                ['--settings', str(SETTINGS), '--root', str(DATA)],), name='ayudante')
            process.start()
            control.process = process
            while process.is_alive():
                if control.paused.is_set() or control.restart.is_set() or control.quitting:
                    kill_tree(process.pid)
                    process.join(timeout=30)
                    break
                process.join(timeout=1)
            if control.quitting:
                return
            if control.paused.is_set() or control.restart.is_set():
                if control.restart.is_set():
                    say('Ajustes nuevos: relanzando el trabajo.')
                failures = 0
                continue
            if process.exitcode in (RESTART, 0):
                failures = 0
                time.sleep(2)
                continue
            failures += 1
            wait = min(600, 30 * failures)
            say(f'El trabajo se detuvo por un error (código {process.exitcode}). Reintento en {wait} s.')
            for _ in range(wait):
                if control.paused.is_set() or control.restart.is_set() or control.quitting:
                    break
                time.sleep(1)
    except SystemExit:
        control.quit()   # Programa actualizado: la versión nueva ya se ha lanzado.


def start_tray(control):
    """Icono junto al reloj: abrir, pausar o salir. Sin él, cerrar la ventana cierra Umbra."""
    try:
        import pystray
        from PIL import Image, ImageDraw
    except ImportError:
        return None
    image = Image.new('RGBA', (64, 64), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.ellipse((4, 4, 60, 60), fill=(255, 200, 107, 255))
    draw.ellipse((9, 24, 29, 44), fill=(6, 10, 31, 255))
    menu = pystray.Menu(
        pystray.MenuItem('Abrir Umbra', lambda icon, item: control.show(), default=True),
        pystray.MenuItem(lambda item: 'Reanudar' if control.paused.is_set() else 'Pausar',
                         lambda icon, item: control.toggle_pause()),
        pystray.MenuItem('Salir de Umbra', lambda icon, item: control.quit()))
    icon = pystray.Icon('Umbra', image, 'Umbra · buscando planetas', menu)
    try:
        icon.run_detached()
    except Exception as error:
        say(f'Sin icono en la bandeja: {error}')
        return None
    return icon


def run(argv):
    APP.mkdir(parents=True, exist_ok=True)
    setup_log()
    import panel_umbra
    if not single_instance():
        panel_umbra.show_existing(APP)   # Ya está en marcha: se muestra su ventana.
        return 0
    clean_old_exe()
    migrate()
    control = Control()
    panel = panel_umbra.Panel(control, APP, SETTINGS, LAUNCHER,
                              lambda: {k: load(SETTINGS).get(k, DEFAULT_SERVER if k == 'server' else '')
                                       for k in ('server', 'token')})
    url = panel.start()
    threading.Thread(target=supervise, args=(control,), daemon=True, name='trabajo').start()
    control.tray = start_tray(control)
    hidden = '--inicio' in argv and control.is_configured() and control.tray is not None
    try:
        import webview
        window = webview.create_window('Umbra', url, width=1200, height=880, min_size=(860, 620),
                                       hidden=hidden, background_color='#060a1f', text_select=True)
        control.window = window

        def closing():
            if control.quitting or control.tray is None:
                control.quit()
                return True
            window.hide()           # Sigue trabajando en segundo plano, con el icono junto al reloj.
            if not control.hinted:
                control.hinted = True
                try:
                    control.tray.notify('Umbra sigue buscando planetas en segundo plano. '
                                        'Ábrelo o ciérralo desde este icono.', 'Umbra')
                except Exception:
                    pass
            return False

        window.events.closing += closing
        webview.start(gui='edgechromium', private_mode=False, storage_path=str(APP / 'ventana'))
    except Exception as error:  # Sin WebView2: el mismo panel en el navegador.
        say(f'No se pudo abrir la ventana de Umbra ({error}); se abre en el navegador.')
        import webbrowser
        if not hidden:
            webbrowser.open(url)
        while not control.quitting:
            time.sleep(1)
    control.quit()
    return 0


if __name__ == '__main__':
    multiprocessing.freeze_support()  # Imprescindible en el .exe: los procesos hijos entran por aquí.
    try:
        code = run(sys.argv[1:])
    except KeyboardInterrupt:
        code = 0
    raise SystemExit(code)
