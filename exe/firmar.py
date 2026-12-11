"""Firma la versión de Sakanet que aceptarán los .exe de los voluntarios.

    .venv\\Scripts\\python.exe exe\\firmar.py --generar     (una sola vez: crea la clave)
    .venv\\Scripts\\python.exe exe\\firmar.py               (tras cada despliegue en el coordinador)

La clave privada vive SOLO en este PC (C:\\Users\\<usuario>\\sakanet_firma\\privada.pem). Haz una copia
de seguridad fuera del ordenador: si se pierde, los .exe repartidos ya no aceptarán actualizaciones.

Qué se firma: el código que sirve el coordinador (debe ser idéntico al de esta carpeta), los modelos y
catálogos que reparte, y el .exe que ofrece. El .exe del voluntario rechaza todo lo que no coincida."""
import argparse
import base64
import hashlib
import json
from pathlib import Path
import sys
import time
import urllib.request

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
KEY = Path.home() / 'sakanet_firma' / 'privada.pem'
sys.path.insert(0, str(ROOT))


def generate():
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    if KEY.exists():
        raise SystemExit(f'Ya existe {KEY}; no se sobrescribe.')
    key = Ed25519PrivateKey.generate()
    KEY.parent.mkdir(parents=True, exist_ok=True)
    KEY.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                      serialization.NoEncryption()))
    print('Clave creada en', KEY)
    print('Clave pública (va dentro de exe/lanzador.py):', public_key(key))


def public_key(key):
    from cryptography.hazmat.primitives import serialization
    raw = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return base64.b64encode(raw).decode()


def call(server, token, path, data=None):
    request = urllib.request.Request(server.rstrip('/') + path, method='POST' if data else 'GET',
                                     data=json.dumps(data).encode() if data else None,
                                     headers={'Authorization': f'Bearer {token}', 'Content-Type': 'application/json'})
    with urllib.request.urlopen(request, timeout=120) as response:
        return json.loads(response.read())


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--generar', action='store_true')
    parser.add_argument('--server', default='https://codevs.live/sakanet')
    parser.add_argument('--settings', type=Path, default=ROOT / 'ayudante.json',
                        help='JSON con el token maestro (campo "token")')
    args = parser.parse_args()
    if args.generar:
        return generate()
    from cryptography.hazmat.primitives import serialization
    from local_panel.cluster import code_snapshot
    key = serialization.load_pem_private_key(KEY.read_bytes(), password=None)
    token = json.loads(args.settings.read_text(encoding='utf-8'))['token']
    local = {name: hashlib.sha256(content).hexdigest() for name, content in code_snapshot(ROOT).items()}
    served = call(args.server, token, '/cluster/v1/code')
    if served['files'] != local:
        differ = sorted(n for n in set(local) | set(served['files']) if local.get(n) != served['files'].get(n))
        raise SystemExit('El código del coordinador no coincide con el de este PC; no se firma.\n  '
                         + '\n  '.join(differ[:30]))
    info = call(args.server, token, '/cluster/v1/info')
    exe = info.get('exe') or {}
    built = HERE / 'dist' / 'Umbra.exe'
    if exe and built.exists() and hashlib.sha256(built.read_bytes()).hexdigest() != exe['sha256']:
        raise SystemExit('El .exe del coordinador no es el de exe/dist; súbelo antes de firmar.')
    release = dict(created=time.time(), code_version=served['version'], code=local,
                   assets=info.get('assets', {}), exe=exe.get('sha256'),
                   pipeline_version=info.get('pipeline_version'))
    text = json.dumps(release, sort_keys=True, indent=1)
    signature = base64.b64encode(key.sign(text.encode('utf-8'))).decode()
    call(args.server, token, '/cluster/v1/firma', dict(release=text, signature=signature))
    print(f'Versión firmada y publicada: código {served["version"]}, {len(local)} archivos, '
          f'{len(release["assets"])} modelos/catálogos, .exe {"sí" if release["exe"] else "no"}.')


if __name__ == '__main__':
    main()
