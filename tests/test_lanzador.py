"""Sakanet-Ayudante.exe: sólo acepta versiones firmadas (código, .exe) y nunca una más antigua."""
import base64
import hashlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'exe'))
try:
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    import lanzador
except ImportError:  # El coordinador Linux no necesita cryptography.
    lanzador = None


class Response(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


@unittest.skipIf(lanzador is None, 'cryptography no instalado')
class SignedReleaseTests(unittest.TestCase):
    def setUp(self):
        self.key = Ed25519PrivateKey.generate()
        raw = self.key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.patches = [mock.patch.object(lanzador, 'PUBLIC_KEY', base64.b64encode(raw).decode()),
                        mock.patch.object(lanzador, 'RELEASE', base / 'release.json'),
                        mock.patch.object(lanzador, 'CODE', base / 'codigo')]
        for patch in self.patches:
            patch.start()
        self.settings = dict(server='https://ejemplo', token='t')

    def tearDown(self):
        for patch in self.patches:
            patch.stop()
        self.tmp.cleanup()

    def signed(self, release, key=None):
        text = json.dumps(release, sort_keys=True)
        return dict(release=text, signature=base64.b64encode((key or self.key).sign(text.encode())).decode())

    def serve(self, offered, files=None):
        def fetch(server, token, path, timeout=60):
            if path == '/cluster/v1/firma':
                return Response(json.dumps(offered).encode())
            return Response(files[path[len('/cluster/v1/code/'):]])
        return mock.patch.object(lanzador, 'fetch', side_effect=fetch)

    def test_valid_signature_is_accepted_and_forged_ones_are_not(self):
        with self.serve(self.signed({'created': 1, 'code': {}})):
            self.assertEqual(lanzador.signed_release(self.settings)['created'], 1)
        with self.serve(self.signed({'created': 2, 'code': {}}, key=Ed25519PrivateKey.generate())):
            with self.assertRaises(lanzador.Unsigned):
                lanzador.signed_release(self.settings)
        forged = self.signed({'created': 3, 'code': {}})
        forged['release'] = forged['release'].replace('3', '4')
        with self.serve(forged), self.assertRaises(lanzador.Unsigned):
            lanzador.signed_release(self.settings)

    def test_older_signed_release_is_refused(self):
        with self.serve(self.signed({'created': 10, 'code': {}})):
            lanzador.signed_release(self.settings)
        with self.serve(self.signed({'created': 5, 'code': {}})), self.assertRaises(lanzador.Unsigned):
            lanzador.signed_release(self.settings)

    def test_code_folder_ends_exactly_as_signed(self):
        good = b'print("hola")\n'
        release = {'code': {'ayudante.py': hashlib.sha256(good).hexdigest()}}
        lanzador.CODE.mkdir(parents=True)
        (lanzador.CODE / 'intruso.py').write_text('x')
        with self.serve(None, {'ayudante.py': good}):
            lanzador.sync_code(self.settings, release)
        self.assertEqual(sorted(p.name for p in lanzador.CODE.iterdir()), ['ayudante.py'])
        (lanzador.CODE / 'ayudante.py').write_bytes(b'otro')
        with self.serve(None, {'ayudante.py': b'malicioso'}), self.assertRaises(lanzador.Unsigned):
            lanzador.sync_code(self.settings, release)
        self.assertEqual((lanzador.CODE / 'ayudante.py').read_bytes(), b'otro')  # nada a medias
        with self.assertRaises(lanzador.Unsigned):
            lanzador.sync_code(self.settings, {'code': {'../fuera.py': 'x'}})

    def test_exe_update_only_for_the_signed_exe(self):
        with mock.patch.object(lanzador, 'FROZEN', True), \
                mock.patch.object(lanzador, 'coordinator_info', return_value={'exe': {'sha256': 'b' * 64}}), \
                mock.patch.object(lanzador, 'fetch') as download:
            self.assertFalse(lanzador.update_exe(self.settings, {'exe': 'a' * 64}))
        download.assert_not_called()


if __name__ == '__main__':
    unittest.main()
