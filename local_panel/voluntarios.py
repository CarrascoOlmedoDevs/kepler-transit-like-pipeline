"""Voluntarios de Sakanet: alta pública, un token por persona y validación cruzada de sus resultados.

- Cada voluntario recibe su propio token al darse de alta; aquí sólo se guarda su sha256.
- El coordinador puede bloquear a cualquiera desde el panel; dos discrepancias lo bloquean solo.
- Validación selectiva: si un resultado de un voluntario trae algo interesante (prioritario/revisar)
  o le toca por sorteo (10 %), la estrella la repite otro equipo. Si no coinciden, decide uno de los
  equipos propios (token maestro) y el voluntario que discrepó suma una falta."""
import csv
import hashlib
import io
import math
import random
import re
import secrets
import time

from local_panel.jobs import read, write

MASTER = 'master'
ALIAS = re.compile(r'[\w][\w .\-]{1,30}[\w]')
PER_IP_PER_DAY = 3
PER_DAY = 200
MAX_LEASES = 8          # Estrellas a la vez por voluntario (como mucho 8 procesos).
STRIKES_TO_BLOCK = 2
SAMPLE = 0.10           # Fracción de resultados normales que se validan por sorteo.
DAY = 86400


def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


class Volunteers:
    def __init__(self, path):
        self.path = path
        data = read(path, {}) or {}
        self.people = data.get('voluntarios', {})
        self.signups = [s for s in data.get('altas', []) if s[0] > time.time() - DAY]
        self.by_hash = {person['token_sha256']: vid for vid, person in self.people.items()}

    def _save(self):
        write(self.path, dict(voluntarios=self.people, altas=self.signups))

    # ------------------------------------------------------------------ alta e identidad
    def register(self, alias, ip, now=None):
        now = now or time.time()
        alias = ' '.join(str(alias or '').split())
        if not ALIAS.fullmatch(alias):
            raise ValueError('El alias debe tener de 3 a 32 letras, números, espacios, puntos o guiones.')
        if any(p['alias'].lower() == alias.lower() for p in self.people.values()):
            raise ValueError('Ese alias ya está en uso; elige otro.')
        self.signups = [s for s in self.signups if s[0] > now - DAY]
        if len(self.signups) >= PER_DAY:
            raise PermissionError('Hoy ya se han registrado muchos voluntarios; vuelve a intentarlo mañana.')
        if sum(1 for _, address in self.signups if address == ip) >= PER_IP_PER_DAY:
            raise PermissionError('Demasiadas altas desde esta conexión hoy; vuelve a intentarlo mañana.')
        token = 'v-' + secrets.token_urlsafe(24)
        vid = secrets.token_hex(6)
        self.people[vid] = dict(alias=alias, token_sha256=token_hash(token), created=now, ip=ip,
                                completed=0, validated=0, strikes=0, blocked=False, last_seen=None)
        self.by_hash[self.people[vid]['token_sha256']] = vid
        self.signups.append([now, ip])
        self._save()
        return dict(id=vid, alias=alias, token=token)

    def identify(self, token):
        """Id del voluntario (None si el token no existe o está bloqueado)."""
        vid = self.by_hash.get(token_hash(token))
        if vid is None or self.people[vid].get('blocked'):
            return None
        return vid

    def alias(self, vid):
        return self.people.get(vid, {}).get('alias', vid)

    def seen(self, vid):
        if vid in self.people:
            self.people[vid]['last_seen'] = time.time()  # Se guarda con el próximo cambio.

    # ------------------------------------------------------------------ cuentas
    HISTORY = 1000   # Últimas estrellas de cada voluntario (para su panel y para dejarle ver sus curvas).

    def analysed(self, vid, mission, kic):
        person = self.people.get(vid)
        if not person:
            return
        history = person.setdefault('historial', [])
        history.append([mission, str(kic), round(time.time())])
        del history[:-self.HISTORY]
        self._save()

    def has_analysed(self, vid, mission, kic):
        return any(m == mission and k == str(kic) for m, k, _ in self.people.get(vid, {}).get('historial', []))

    def summary(self, vid):
        person = self.people.get(vid)
        if not person:
            return None
        ranked = sorted((p for p in self.people.values() if not p.get('blocked')), key=lambda p: -p['completed'])
        position = next((i + 1 for i, p in enumerate(ranked) if p is person), None)
        return dict(alias=person['alias'], estrellas=person['completed'], validadas=person['validated'],
                    discrepancias=person['strikes'], puesto=position if person['completed'] else None,
                    voluntarios=len(ranked), desde=person['created'])

    def credit(self, vid, validated=False):
        if vid in self.people:
            self.people[vid]['completed'] += 1
            if validated:
                self.people[vid]['validated'] += 1
            self._save()

    def strike(self, vid):
        """Suma una discrepancia. True si con ella queda bloqueado."""
        person = self.people.get(vid)
        if not person:
            return False
        person['strikes'] += 1
        if person['strikes'] >= STRIKES_TO_BLOCK:
            person['blocked'] = True
        self._save()
        return person['blocked']

    def delete(self, vid):
        """Baja pedida por el propio voluntario (con su token): se borran alias, IP e historial."""
        person = self.people.pop(vid, None)
        if person is None:
            raise ValueError('Voluntario desconocido')
        self.by_hash.pop(person['token_sha256'], None)
        self._save()
        return person['alias']

    def set_blocked(self, vid, blocked):
        if vid not in self.people:
            raise ValueError('Voluntario desconocido')
        self.people[vid]['blocked'] = bool(blocked)
        if not blocked:
            self.people[vid]['strikes'] = 0
        self._save()

    def listing(self):
        return sorted(({k: v for k, v in dict(id=vid, **p).items() if k not in ('token_sha256', 'historial')}
                       for vid, p in self.people.items()), key=lambda p: -p['created'])

    def ranking(self, limit=10):
        people = [p for p in self.people.values() if not p.get('blocked') and p['completed']]
        return [dict(alias=p['alias'], estrellas=p['completed'])
                for p in sorted(people, key=lambda p: -p['completed'])[:limit]]

    def active_count(self):
        return sum(1 for p in self.people.values() if not p.get('blocked'))


# ---------------------------------------------------------------------- validación
def _rows(files):
    return list(csv.DictReader(io.StringIO(files['candidates.csv'].decode('utf-8'))))


def _float(row, name):
    try:
        value = float(row.get(name))
    except (TypeError, ValueError):
        return float('nan')
    return value


def summarize(files, limit=5):
    """Lo esencial de un resultado para comparar dos análisis de la misma estrella."""
    return [dict(period=_float(r, 'period_days'), depth=_float(r, 'depth_ppm'), snr=_float(r, 'depth_snr'))
            for r in _rows(files)[:limit]]


def _close(a, b, relative, absolute=0.0):
    if math.isnan(a) and math.isnan(b):
        return True
    return abs(a - b) <= max(absolute, relative * max(abs(a), abs(b)))


def agree(first, second):
    """Mismo código, datos y modelos: deberían coincidir salvo redondeos entre sistemas."""
    if len(first) != len(second):
        return False
    return all(_close(a['period'], b['period'], 0.002) and _close(a['depth'], b['depth'], 0.10, 5.0)
               and _close(a['snr'], b['snr'], 0.10, 0.5) for a, b in zip(first, second))


def interesting(files):
    """¿Alguna señal llegaría a prioritario/revisar? La CNN aún no está (la calcula el coordinador):
    se supone favorable, para no dejar sin validar nada que pueda acabar arriba."""
    from kepler_detector.triage import assess_candidate
    for row in _rows(files):
        row = dict(row)
        if not str(row.get('cnn_probability') or '').strip():
            row['cnn_probability'] = '1.0'
        if assess_candidate(row)['triage_label'] in ('prioritario', 'revisar'):
            return True
    return False


def needs_validation(files, chance=random.random):
    if interesting(files):
        return 'señal interesante'
    if chance() < SAMPLE:
        return 'sorteo'
    return None
