"""Panel del voluntario de Umbra.exe: una página local (sólo 127.0.0.1) con lo que aporta este PC,
su cuenta y la red, sus estrellas con sus curvas de luz, y los ajustes (procesos, límite, autoinicio,
tema y pausa). Va dentro del .exe (no se sincroniza): sólo cambia con una versión firmada nueva."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import secrets
import sys
import threading
import time
import urllib.error
import urllib.request

TYPES = {'.html': 'text/html; charset=utf-8', '.css': 'text/css; charset=utf-8',
         '.js': 'text/javascript; charset=utf-8', '.svg': 'image/svg+xml', '.woff2': 'font/woff2',
         '.png': 'image/png'}
STATIC = re.compile(r'[A-Za-z0-9_-]+\.(?:html|css|js|svg|woff2)')
CURVE = re.compile(r'(kepler|tess|k2)_([0-9]{1,12})/(lightcurve|candidate_01_folded)\.png')
THEMES = ('oscuro', 'claro', 'sistema')


def ui_dirs():
    """Carpetas de la interfaz: dentro del .exe, o en el repositorio al probar sin empaquetar."""
    here = Path(getattr(sys, '_MEIPASS', Path(__file__).resolve().parent))
    static = here / 'ui_static' if (here / 'ui_static').is_dir() else here.parent / 'local_panel' / 'static'
    return here / 'ui', static


class Panel:
    def __init__(self, control, app, settings_path, launcher_path, server_info):
        self.control = control            # Objeto del lanzador: paused, restart, running(), set_autostart()
        self.app = Path(app)
        self.settings_path = Path(settings_path)
        self.launcher_path = Path(launcher_path)
        self.server_info = server_info    # () -> dict(server, token)
        self.token = secrets.token_urlsafe(18)
        self.cache = {}
        self.server = None
        self.port = None

    # ------------------------------------------------------------------ datos
    @staticmethod
    def _read(path, default):
        try:
            return json.loads(Path(path).read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return default

    @staticmethod
    def _write(path, data):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(path.name + '.tmp')
        temporary.write_text(json.dumps(data, indent=2), encoding='utf-8')
        os.replace(temporary, path)

    def _remote(self, path, ttl, auth=True):
        """Petición al coordinador con caché (si falla, se devuelve lo último que se tuvo)."""
        cached = self.cache.get(path)
        if cached and time.time() - cached[0] < ttl:
            return cached[1]
        info = self.server_info()
        request = urllib.request.Request(info['server'].rstrip('/') + path)
        if auth:
            request.add_header('Authorization', f"Bearer {info['token']}")
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                value = json.loads(response.read())
            self.cache[path] = (time.time(), value)
            return value
        except (OSError, ValueError):
            return cached[1] if cached else None

    def history(self):
        records = []
        try:
            with (self.app / 'historial.jsonl').open(encoding='utf-8') as stream:
                for line in stream:
                    try:
                        records.append(json.loads(line))
                    except ValueError:
                        continue
        except OSError:
            pass
        return records

    def state(self):
        settings = self._read(self.settings_path, {})
        launcher = self._read(self.launcher_path, {})
        records = self.history()
        curves = self.app / 'curvas'
        recent = []
        for record in reversed(records[-80:]):
            folder = curves / f"{record.get('mission', 'kepler')}_{record.get('kic')}"
            recent.append(dict(record, local=(folder / 'lightcurve.png').exists()))
        cores = os.cpu_count() or 2
        return dict(
            red=self._remote('/cluster/v1/publico', 30, auth=False),
            cuenta=self._remote('/cluster/v1/yo', 60),
            pc=dict(estrellas=len(records), horas=round(sum(r.get('seconds', 0) for r in records) / 3600, 1),
                    senales=sum(r.get('signals', 0) for r in records), recientes=recent),
            ajustes=dict(workers=settings.get('workers', 1), limite=settings.get('limite', 50),
                         autostart=bool(launcher.get('autostart')), tema=launcher.get('tema', 'oscuro'),
                         max_workers=max(1, min(8, cores)), nombre=settings.get('name', '')),
            estado=dict(pausado=self.control.paused.is_set(), trabajando=self.control.running(),
                        configurado=self.control.is_configured(),
                        servidor=self.server_info()['server'], carpeta=str(self.app)))

    def save_settings(self, data):
        settings = self._read(self.settings_path, {})
        launcher = self._read(self.launcher_path, {})
        cores = max(1, min(8, os.cpu_count() or 2))
        restart = False
        if 'workers' in data:
            workers = int(data['workers'])
            if not 1 <= workers <= cores:
                raise ValueError(f'Entre 1 y {cores} estrellas a la vez')
            restart |= workers != settings.get('workers')
            settings['workers'] = workers
        if 'limite' in data:
            limit = int(data['limite'])
            if not 10 <= limit <= 100:
                raise ValueError('El límite debe estar entre 10 y 100 %')
            restart |= limit != settings.get('limite')
            settings['limite'] = limit
        if 'tema' in data:
            if data['tema'] not in THEMES:
                raise ValueError('Tema desconocido')
            launcher['tema'] = data['tema']
        if 'autostart' in data:
            launcher['autostart'] = bool(data['autostart'])
            self.control.set_autostart(launcher['autostart'])
        self._write(self.settings_path, settings)
        self._write(self.launcher_path, launcher)
        if restart:
            self.control.restart.set()  # El lanzador relanza el trabajo con los ajustes nuevos.
        return dict(ok=True, reinicio=restart)

    def activity(self, lines=60):
        """Últimas líneas del registro de Umbra (el .exe no tiene consola)."""
        try:
            with (self.app / 'umbra.log').open('rb') as stream:
                stream.seek(0, 2)
                stream.seek(max(0, stream.tell() - 20000))
                text = stream.read().decode('utf-8', 'replace')
        except OSError:
            return []
        keep = [line for line in text.splitlines()[1:] if line.strip() and 'Warning' not in line
                and 'warnings.warn' not in line and 'CloudAccess' not in line]
        return keep[-lines:]

    def set_paused(self, paused):
        if paused:
            self.control.paused.set()
        else:
            self.control.paused.clear()
        return dict(ok=True, pausado=paused)

    def curve(self, name):
        """Gráfica de una estrella de este PC; si ya no está, se pide al coordinador."""
        match = CURVE.fullmatch(name)
        if not match:
            return None
        path = self.app / 'curvas' / name
        if path.is_file():
            return path
        mission, kic, image = match.groups()
        info = self.server_info()
        request = urllib.request.Request(f"{info['server'].rstrip('/')}/cluster/v1/curva/{mission}/{kic}/{image}.png")
        request.add_header('Authorization', f"Bearer {info['token']}")
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                content = response.read()
            if content.startswith(b'\x89PNG'):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(content)
                return path
        except (OSError, urllib.error.HTTPError):
            pass
        # Ni aquí ni en el coordinador: se descarga de MAST y se dibuja en este PC.
        record = next((r for r in reversed(self.history())
                       if r.get('mission') == mission and str(r.get('kic')) == kic), {})
        if image == 'candidate_01_folded' and not record.get('period'):
            return None   # Sin señal no hay curva plegada que dibujar.
        if hasattr(self.control, 'make_curve') and self.control.make_curve(mission, int(kic), record):
            return path if path.is_file() else None
        return None

    # ------------------------------------------------------------------ servidor
    def start(self):
        panel = self
        ui, static = ui_dirs()

        class Handler(BaseHTTPRequestHandler):
            server_version = 'UmbraPanel/1'

            def log_message(self, *args):
                pass

            def allowed(self, api):
                if self.headers.get('Host') not in (f'127.0.0.1:{panel.port}', f'localhost:{panel.port}'):
                    return False
                origin = self.headers.get('Origin')
                if origin and origin not in (f'http://127.0.0.1:{panel.port}', f'http://localhost:{panel.port}'):
                    return False
                if not api:
                    return True
                from urllib.parse import parse_qs, urlsplit
                given = self.headers.get('X-Umbra-Token') or (  # Las <img> no pueden mandar cabeceras.
                    parse_qs(urlsplit(self.path).query).get('t', [''])[0])
                return secrets.compare_digest(given, panel.token)

            def send(self, value, status=200):
                body = json.dumps(value, ensure_ascii=False).encode('utf-8')
                self.send_response(status)
                self.send_header('Content-Type', 'application/json; charset=utf-8')
                self.send_header('Content-Length', str(len(body)))
                self.send_header('Cache-Control', 'no-store')
                self.end_headers()
                self.wfile.write(body)

            def send_file(self, path):
                content = path.read_bytes()
                self.send_response(200)
                self.send_header('Content-Type', TYPES.get(path.suffix, 'application/octet-stream'))
                self.send_header('Content-Length', str(len(content)))
                self.send_header('X-Content-Type-Options', 'nosniff')
                if path.suffix == '.html':
                    self.send_header('Content-Security-Policy', "default-src 'self'; img-src 'self' data:; "
                                     "frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
                    self.send_header('Cache-Control', 'no-store')
                self.end_headers()
                self.wfile.write(content)

            def do_GET(self):
                path = self.path.split('?', 1)[0]
                api = path.startswith('/api/')
                if not self.allowed(api):
                    return self.send({'error': 'No permitido'}, 403)
                try:
                    if path == '/api/estado':
                        return self.send(panel.state())
                    if path == '/api/registro':
                        return self.send(dict(lineas=panel.activity()))
                    if path.startswith('/api/curva/'):
                        found = panel.curve(path[len('/api/curva/'):])
                        return self.send_file(found) if found else self.send({'error': 'Sin gráfica'}, 404)
                    name = 'index.html' if path == '/' else path.lstrip('/')
                    if STATIC.fullmatch(name):
                        for folder in (ui, static, static / 'fonts'):
                            if (folder / name).is_file():
                                return self.send_file(folder / name)
                    return self.send({'error': 'No encontrado'}, 404)
                except OSError as error:
                    return self.send({'error': str(error)}, 500)

            def do_POST(self):
                if not self.allowed(True):
                    return self.send({'error': 'No permitido'}, 403)
                try:
                    length = int(self.headers.get('Content-Length') or 0)
                    if not 0 < length <= 4096:
                        raise ValueError('Petición inválida')
                    data = json.loads(self.rfile.read(length))
                    if not isinstance(data, dict):
                        raise ValueError('Petición inválida')
                    if self.path == '/api/ajustes':
                        return self.send(panel.save_settings(data))
                    if self.path == '/api/pausa':
                        return self.send(panel.set_paused(bool(data.get('pausado'))))
                    if self.path == '/api/configurar':
                        return self.send(panel.control.setup(data))
                    if self.path == '/api/mostrar':
                        panel.control.show()
                        return self.send(dict(ok=True))
                    if self.path == '/api/salir':
                        threading.Timer(0.5, panel.control.quit).start()
                        return self.send(dict(ok=True))
                    return self.send({'error': 'No encontrado'}, 404)
                except (ValueError, TypeError) as error:
                    return self.send({'error': str(error)}, 400)

        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.server.daemon_threads = True
        self.port = self.server.server_port
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self._write(self.app / 'panel.json', dict(port=self.port, token=self.token, pid=os.getpid()))
        return self.url

    @property
    def url(self):
        return f'http://127.0.0.1:{self.port}/?t={self.token}'


def show_existing(app):
    """Umbra ya está en marcha: se le pide que muestre su ventana. True si lo consiguió."""
    try:
        info = json.loads((Path(app) / 'panel.json').read_text(encoding='utf-8'))
        request = urllib.request.Request(f"http://127.0.0.1:{info['port']}/api/mostrar", data=b'{}', method='POST',
                                         headers={'Content-Type': 'application/json', 'X-Umbra-Token': info['token']})
        with urllib.request.urlopen(request, timeout=5):
            return True
    except (OSError, ValueError, KeyError):
        return False
