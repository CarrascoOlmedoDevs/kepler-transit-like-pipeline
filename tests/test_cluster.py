"""Reparto en red local: coordinador real y ayudante real por HTTP, sin red externa."""
import io
import json
import os
import tempfile
import threading
import time
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pandas as pd

import ayudante
from kepler_detector.mast import save_curve
from kepler_detector.utils import setup, close_logging
from local_panel.cluster import Cluster, lan_addresses
from local_panel.jobs import Manager, read, write
from test_pipeline import synthetic


class FakeProcess:
    returncode = None

    def poll(self):
        return self.returncode


class ClusterBase(unittest.TestCase):
    def zip_of(self, files):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, 'w') as archive:
            for name, content in files.items():
                archive.writestr(name, content)
        return buffer.getvalue()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.root = setup(base / 'coordinador')
        self.helper_root = setup(base / 'ayudante')
        self.env = patch.dict(os.environ, {'KEPLER_EVIDENCE_DIR': str(base / 'escritorio')})
        self.env.start()
        self.manager = Manager(self.root, launcher=lambda *a, **k: FakeProcess())
        self.cluster = Cluster(self.manager, port=0, host='127.0.0.1')
        self.cluster.start()
        self.cluster.port = self.cluster.server.server_port
        self.url = f'http://127.0.0.1:{self.cluster.port}'
        # Config rápida para las pruebas en coordinador y ayudante por igual.
        from config import Config
        fast = Config(period_max=10, coarse_points=1000, refine_peaks=3, max_planets=2)
        self.config = patch('config.Config', side_effect=lambda **kw: fast)
        self.config.start()

    def tearDown(self):
        self.config.stop()
        self.cluster.stop()
        self.env.stop()
        if self.manager.log_stream:  # Windows no borra un worker.log abierto
            self.manager.log_stream.close()
        close_logging()
        self.tmp.cleanup()

    def helper(self, name='PC-salon', helper='aaaaaaaa11111111', **kw):
        return ayudante.run_worker(self.url, self.cluster.token, helper, name, self.helper_root,
                                   idle_exit=True, **kw)


class ProxiedNamesTest(unittest.TestCase):
    def test_proxied_cluster_names_helpers_by_their_own_name(self):
        from local_panel.cluster import Cluster as _Cluster
        cluster = _Cluster.__new__(_Cluster)
        cluster.helpers, cluster.proxied, cluster.owners = {}, True, {}
        entry = cluster._touch('aaaaaaaa11111111', name='AWS 203.0.113.7 #1', address='127.0.0.1')
        self.assertEqual(entry['name'], 'AWS 203.0.113.7 #1')
        entry = cluster._touch('bbbbbbbb22222222', address='127.0.0.1')
        self.assertEqual(entry['name'], 'bbbbbbbb')
        cluster.proxied = False
        entry = cluster._touch('cccccccc33333333', name='PC-salon', address='127.0.0.1')
        self.assertTrue(entry['name'].endswith('(este PC)'))


class ClusterTests(ClusterBase):

    def test_end_to_end_distributed_job(self):
        curve, _ = synthetic()
        save_curve(curve, self.helper_root / 'cache/lightcurves/KIC_00000123.npz')
        # El catálogo del coordinador se sincroniza al ayudante (y entra en la firma).
        pd.DataFrame([{'kepid': 123, 'kepoi_name': 'K00123.01', 'koi_period': 3.2,
                       'koi_disposition': 'CONFIRMED', 'koi_pdisposition': 'CANDIDATE'}]
                     ).to_csv(self.root / 'data/koi_dr25.csv', index=False)
        job = self.manager.create('123 124', distributed=True)
        # 124 no tiene curva en el ayudante (descarga simulada falla): dos intentos y fallida.
        with patch('kepler_detector.scanner.download', side_effect=lambda root, kic, *a, **k: (
                __import__('kepler_detector.mast', fromlist=['load_curve']).load_curve(
                    root / f'cache/lightcurves/KIC_{kic:08d}.npz') if kic == 123
                else (_ for _ in ()).throw(ValueError('MAST no encontró curvas')))):
            done = self.helper()
        self.assertEqual(done, 3)  # 123 + dos intentos de 124
        self.assertTrue((self.helper_root / 'data/koi_dr25.csv').exists())
        state = read(self.root / f'results/local_panel/{job}/state.json')
        self.assertEqual(state['stars'], {'123': 'complete', '124': 'failed'})
        self.assertEqual(state['status'], 'completed')
        self.assertEqual(state['done_by']['123'], f'{lan_addresses()[0] if lan_addresses() else "127.0.0.1"} (este PC)')
        self.assertEqual(self.cluster.details()['helpers'][0]['host'], 'PC-salon')
        result = self.root / f'results/local_panel/{job}/workspace/results/KIC_123'
        frame = pd.read_csv(result / 'candidates.csv')
        self.assertTrue(frame.known_koi.any())
        self.assertTrue((result / 'candidate_01_folded.png').exists())
        # El panel puede servir los resultados y el resumen de triage como siempre.
        self.assertTrue(self.manager.result_path(job, 123, 'candidates.csv').exists())
        self.assertIn('triage', self.manager.details(job))
        helpers = self.cluster.details()['helpers']
        self.assertEqual(helpers[0]['completed'], 1)
        self.assertEqual(helpers[0]['failed'], 2)

    def test_bad_token_is_refused(self):
        with self.assertRaises(SystemExit):
            ayudante.run_worker(self.url, 'mal', 'aaaaaaaa11111111', 'x', self.helper_root, idle_exit=True)

    def test_lease_expires_and_star_returns_to_queue(self):
        job = self.manager.create('123', distributed=True)
        self.cluster.lease_seconds = 0.05
        task = self.cluster.claim('aaaaaaaa11111111', 'A')
        self.assertEqual(task['kic'], 123)
        self.assertIsNone(self.cluster.claim('bbbbbbbb22222222', 'B'))
        time.sleep(0.1)
        again = self.cluster.claim('bbbbbbbb22222222', 'B')
        self.assertEqual(again['kic'], 123)
        # El primer equipo ya no puede entregar: la estrella es de otro.
        with self.assertRaises(LookupError):
            self.cluster.fail('aaaaaaaa11111111', job, 123, 'tarde')

    def test_malicious_or_mismatched_results_are_rejected(self):
        job = self.manager.create('123', distributed=True)
        task = self.cluster.claim('aaaaaaaa11111111', 'A')
        good_meta = json.dumps({'status': 'complete', 'kic': 123, 'signature': task['signature']})
        cases = {
            'ruta': {'../../evil.py': 'x'},
            'extra': {'candidates.csv': 'kepid\n', 'metadata.json': good_meta, 'run.bat': 'x'},
            'estrella': {'candidates.csv': 'kepid\n999\n', 'metadata.json': good_meta},
            'imagen': {'candidates.csv': 'kepid\n', 'metadata.json': good_meta, 'lightcurve.png': 'no-png'},
        }
        for name, files in cases.items():
            with self.subTest(name), self.assertRaises(ValueError):
                self.cluster.submit('aaaaaaaa11111111', job, 123, self.zip_of(files))
        with self.assertRaises(ValueError):
            self.cluster.submit('aaaaaaaa11111111', job, 123, b'no es zip')
        self.assertEqual(read(self.root / f'results/local_panel/{job}/state.json')['stars']['123'], 'running')
        # Otro equipo no puede entregar la estrella ajena.
        with self.assertRaises(LookupError):
            self.cluster.submit('bbbbbbbb22222222', job, 123,
                                self.zip_of({'candidates.csv': 'kepid\n', 'metadata.json': good_meta}))
        self.cluster.submit('aaaaaaaa11111111', job, 123,
                            self.zip_of({'candidates.csv': 'kepid\n', 'metadata.json': good_meta}))
        self.assertEqual(read(self.root / f'results/local_panel/{job}/state.json')['status'], 'completed')

    def test_pause_stop_and_restart(self):
        job = self.manager.create('123 124', distributed=True)
        self.cluster.claim('aaaaaaaa11111111', 'A')
        self.manager.action(job, 'pause')
        self.assertIsNone(self.cluster.claim('bbbbbbbb22222222', 'B'))
        self.manager.action(job, 'stop')
        state = read(self.root / f'results/local_panel/{job}/state.json')
        self.assertEqual(set(state['stars'].values()), {'pending'})
        self.manager.action(job, 'resume')
        self.cluster.claim('aaaaaaaa11111111', 'A')
        # Reinicio del panel: lo que estaba en curso vuelve a la cola y el reparto queda en pausa.
        restarted = Manager(self.root, launcher=lambda *a, **k: FakeProcess())
        state = read(self.root / f'results/local_panel/{job}/state.json')
        self.assertEqual(state['status'], 'paused')
        self.assertNotIn('running', state['stars'].values())
        with self.assertRaises(ValueError):  # Sin modo red no se puede reanudar.
            restarted.action(job, 'resume')

    def test_distributed_requires_lan_and_does_not_block_local(self):
        plain = Manager(Path(self.tmp.name) / 'otro', launcher=lambda *a, **k: FakeProcess())
        with self.assertRaises(ValueError):
            plain.create('123', distributed=True)
        self.manager.create('123', distributed=True)
        self.manager.create('456')  # Un análisis local puede convivir con un reparto.

    def test_discovery_batches_can_be_distributed(self):
        batches = self.root / 'data/discovery_batches'
        batches.mkdir(parents=True)
        for number, start in ((1, 1), (2, 11)):
            rows = 'queue_rank,kepid\n' + ''.join(f'{r},{1000 + r}\n' for r in range(start, start + 10))
            (batches / f'batch_{number:02d}.csv').write_text(rows, encoding='utf-8')
        self.cluster.set_distribute_discovery(True)
        with patch('kepler_detector.catalog.replenish_discovery_batches', side_effect=OSError('sin red')):
            self.manager.start_discovery()
            first = [s for s in self.manager.snapshot() if s.get('batch_index') == 1][0]
            self.assertEqual(first['kind'], 'cluster')
            self.assertIsNone(self.manager.process)
            # Repetir "Automatizar" no duplica el lote en curso.
            self.manager.start_discovery()
            self.assertEqual(len([s for s in self.manager.snapshot() if s.get('batch_index') == 1]), 1)
            good = lambda kic, sig: self.zip_of({'candidates.csv': 'kepid\n', 'metadata.json': json.dumps(
                {'status': 'complete', 'kic': kic, 'signature': sig})})
            while (task := self.cluster.claim('aaaaaaaa11111111', 'A')) and task['job'] == first['id']:
                self.cluster.submit('aaaaaaaa11111111', task['job'], task['kic'], good(task['kic'], task['signature']))
            second = [s for s in self.manager.snapshot() if s.get('batch_index') == 2]
            self.assertEqual(len(second), 1)
            self.assertEqual(second[0]['kind'], 'cluster')

    def test_automate_resumes_lot_paused_by_restart(self):
        batches = self.root / 'data/discovery_batches'
        batches.mkdir(parents=True)
        for number, start in ((1, 1), (2, 11)):
            rows = 'queue_rank,kepid\n' + ''.join(f'{r},{1000 + r}\n' for r in range(start, start + 10))
            (batches / f'batch_{number:02d}.csv').write_text(rows, encoding='utf-8')
        self.cluster.set_distribute_discovery(True)
        with patch('kepler_detector.catalog.replenish_discovery_batches', side_effect=OSError('sin red')):
            self.manager.start_discovery()
            first = [s for s in self.manager.snapshot() if s.get('batch_index') == 1][0]
            self.cluster.action(first['id'], 'pause')  # Como deja los lotes un reinicio del panel.
            self.manager.stop_discovery()
            # Antes: «Automatizar» esperaba para siempre al lote pausado y no repartía nada.
            self.manager.start_discovery()
            lots = [s for s in self.manager.snapshot() if s.get('batch_index')]
            self.assertEqual([(s['batch_index'], s['status']) for s in lots], [(1, 'running')])
            self.assertEqual(self.cluster.claim('aaaaaaaa11111111', 'A')['job'], first['id'])

    def test_next_lot_skips_lots_already_done(self):
        from local_panel.jobs import write as save
        batches = self.root / 'data/discovery_batches'
        batches.mkdir(parents=True)
        for number, start in ((1, 1), (2, 11), (3, 21)):
            rows = 'queue_rank,kepid\n' + ''.join(f'{r},{1000 + r}\n' for r in range(start, start + 10))
            (batches / f'batch_{number:02d}.csv').write_text(rows, encoding='utf-8')
        # El lote 2 ya se analizó (el reparto se adelantó mientras el 1 estaba pausado).
        ids = list(range(1011, 1021))
        save(self.root / 'results/local_panel/00000000000000aa/state.json', dict(
            id='00000000000000aa', kind='cluster', mission='kepler', name='lote 2', ids=ids,
            stars={str(k): 'complete' for k in ids}, status='completed', current=None, pid=None,
            error=None, created=time.time(), batch_index=2))
        self.cluster.set_distribute_discovery(True)
        with patch('kepler_detector.catalog.replenish_discovery_batches', side_effect=OSError('sin red')):
            self.manager.start_discovery()
            first = [s for s in self.manager.snapshot() if s.get('batch_index') == 1][0]
            good = lambda kic, sig: self.zip_of({'candidates.csv': 'kepid\n', 'metadata.json': json.dumps(
                {'status': 'complete', 'kic': kic, 'signature': sig})})
            while (task := self.cluster.claim('aaaaaaaa11111111', 'A')) and task['job'] == first['id']:
                self.cluster.submit('aaaaaaaa11111111', task['job'], task['kic'], good(task['kic'], task['signature']))
            lots = sorted(s['batch_index'] for s in self.manager.snapshot() if s.get('batch_index'))
            self.assertEqual(lots, [1, 2, 3])  # Sin repetir el lote 2


if __name__ == '__main__':
    unittest.main()


class DistributedTrainingTests(ClusterBase):
    def test_distributed_training_builds_dataset_and_model(self):
        from local_panel import training
        from test_pipeline import synthetic as make
        rows = []
        for n in range(8):
            rows.append({'kepid': 1001 + n, 'kepoi_name': f'K0{1001 + n}.01', 'koi_period': 3.2,
                         'koi_disposition': 'CANDIDATE', 'koi_pdisposition': 'CANDIDATE',
                         'koi_time0bk': 120.7, 'koi_duration': 3.8})
            rows.append({'kepid': 2001 + n, 'kepoi_name': f'K0{2001 + n}.01', 'koi_period': 3.2,
                         'koi_disposition': 'FALSE POSITIVE', 'koi_pdisposition': 'FALSE POSITIVE',
                         'koi_time0bk': 120.7, 'koi_duration': 3.8})
        pd.DataFrame(rows).to_csv(self.root / 'data/koi_dr25.csv', index=False)
        for n in range(8):
            curve, _ = make(depth=0.003 + 0.0002 * n)
            save_curve(curve, self.helper_root / f'cache/lightcurves/KIC_{1001 + n:08d}.npz')
            curve, _ = make(depth=0.006, secondary=0.002 + 0.0001 * n)
            save_curve(curve, self.helper_root / f'cache/lightcurves/KIC_{2001 + n:08d}.npz')
        with self.manager.lock:
            job = training.create_job(self.manager, 5)
        state = read(self.root / f'results/local_panel/{job}/state.json')
        self.assertEqual(len(state['ids']), 12)  # 5 por clase + 15 % de margen
        self.assertIsNone(self.cluster.claim('cccccccc33333333', 'viejo'))  # sin 'build': nada
        missing = state['ids'][0]
        (self.helper_root / f'cache/lightcurves/KIC_{missing:08d}.npz').unlink()
        real_download = __import__('kepler_detector.mast', fromlist=['download']).download

        def offline(root, kic, *a, **k):
            path = root / f'cache/lightcurves/KIC_{int(kic):08d}.npz'
            if not path.exists():
                raise ValueError('MAST no encontró curvas')
            return real_download(root, kic, *a, **k)
        with patch('kepler_detector.builder.download', side_effect=offline):
            self.helper()
        for _ in range(240):
            state = read(self.root / f'results/local_panel/{job}/state.json')
            if state['status'] in ('completed', 'error'):
                break
            time.sleep(0.5)
        log = (self.root / f'results/local_panel/{job}/worker.log').read_text(encoding='utf-8')
        self.assertEqual(state['status'], 'completed', log[-3000:])
        self.assertEqual(state['stars'][str(missing)], 'failed')
        data = pd.read_csv(self.root / 'data/training_features.csv')
        self.assertEqual(sorted(data.label.value_counts().to_dict().items()), [(0, 5), (1, 5)])
        self.assertTrue((self.root / 'models/kepler_rf.joblib').exists())
        self.assertTrue((self.root / 'models/kepler_rf_metrics.json').exists())
        manifest = json.loads((self.root / 'data/build_manifest.json').read_text())
        self.assertEqual(manifest['row_count'], 10)
        # El modelo nuevo se ofrece a los ayudantes y cambia la firma esperada.
        self.assertIn('models/kepler_rf.joblib', self.cluster.info()['assets'])
        self.assertFalse(self.cluster.no_model())

    def test_distributed_tess_training_writes_tess_model(self):
        from local_panel import training
        from test_pipeline import synthetic as make
        from kepler_detector.mast import cache_path
        rows = []
        for n in range(8):
            rows.append({'tic': 1001 + n, 'toi': f'{100 + n}.01', 'disposition': 'CP' if n % 2 else 'KP', 'period': 3.2})
            rows.append({'tic': 2001 + n, 'toi': f'{200 + n}.01', 'disposition': 'FP' if n % 2 else 'FA', 'period': 3.2})
        pd.DataFrame(rows).to_csv(self.root / 'data/tess_toi.csv', index=False)
        for n in range(8):
            curve, _ = make(depth=0.003 + 0.0002 * n)
            save_curve(curve, cache_path(self.helper_root, 1001 + n, mission='tess'))
            curve, _ = make(depth=0.006, secondary=0.002 + 0.0001 * n)
            save_curve(curve, cache_path(self.helper_root, 2001 + n, mission='tess'))
        with self.manager.lock:
            job = training.create_job(self.manager, 5, mission='tess')
        state = read(self.root / f'results/local_panel/{job}/state.json')
        self.assertEqual(state['mission'], 'tess')
        # Un ayudante que no sabe medir otras misiones no recibe estrellas TESS de entrenamiento.
        self.assertIsNone(self.cluster.claim('cccccccc33333333', 'viejo', caps=['build', 'missions']))
        self.helper()
        for _ in range(240):
            state = read(self.root / f'results/local_panel/{job}/state.json')
            if state['status'] in ('completed', 'error'):
                break
            time.sleep(0.5)
        log = (self.root / f'results/local_panel/{job}/worker.log').read_text(encoding='utf-8')
        self.assertEqual(state['status'], 'completed', log[-3000:])
        data = pd.read_csv(self.root / 'data/tess_training_features.csv')
        self.assertEqual(sorted(data.label.value_counts().to_dict().items()), [(0, 5), (1, 5)])
        self.assertTrue(data.kepoi_name.str.startswith('TOI-').all())
        self.assertTrue((self.root / 'models/tess_rf.joblib').exists())
        self.assertFalse((self.root / 'models/kepler_rf.joblib').exists())
        self.assertIn('models/tess_rf.joblib', self.cluster.info()['assets'])

    def test_result_with_old_models_goes_back_to_queue(self):
        job = self.manager.create('123', distributed=True)
        task = self.cluster.claim('aaaaaaaa11111111', 'A')
        stale = json.dumps({'status': 'complete', 'kic': 123, 'signature': 'firma-antigua'})
        with self.assertRaises(LookupError):
            self.cluster.submit('aaaaaaaa11111111', job, 123,
                                self.zip_of({'candidates.csv': 'kepid\n', 'metadata.json': stale}))
        self.assertEqual(read(self.root / f'results/local_panel/{job}/state.json')['stars']['123'], 'pending')


class TrainingResultTests(ClusterBase):
    def build_job(self):
        state = dict(id='abcdef0123456789', kind='cluster', task='build', mission='kepler', name='t', ids=[5],
                     stars={'5': 'pending'}, status='running', current=None, pid=None, error=None,
                     created=time.time(), build=dict(per_class=1, signals={'5': [['K1.01', 300.0, 0]]},
                                                     next_star=1, rounds=5))
        from local_panel.jobs import write as save
        save(self.root / 'results/local_panel/abcdef0123456789/state.json', state)
        return self.cluster.claim('aaaaaaaa11111111', 'A', caps=['build'])

    def test_nan_features_are_accepted(self):
        from kepler_detector.schema import RF_FEATURE_COLUMNS
        self.build_job()
        record = {'kepid': 5, 'kepoi_name': 'K1.01', 'label': 0,
                  **{c: float('nan') for c in RF_FEATURE_COLUMNS}, 'period_days': 300.0}
        with patch('local_panel.training.round_done', return_value=True):
            self.cluster.submit_build('aaaaaaaa11111111', 'abcdef0123456789', 5,
                                      [{'status': 'complete', 'record': record}])
        saved = read(self.root / 'results/local_panel/abcdef0123456789/build_results/5.json')
        self.assertIsNone(saved[0]['record']['odd_even_sigma'])
        self.assertEqual(saved[0]['record']['period_days'], 300.0)

    def test_invalid_result_counts_as_failure_not_loop(self):
        self.build_job()
        with self.assertRaises(LookupError):
            self.cluster.submit_build('aaaaaaaa11111111', 'abcdef0123456789', 5, [{'status': 'raro'}])
        state = read(self.root / 'results/local_panel/abcdef0123456789/state.json')
        self.assertEqual(state['stars']['5'], 'pending')
        self.assertEqual(state['attempts']['5'], 1)


class SelfUpdateTests(ClusterBase):
    def client(self):
        return ayudante.Client(self.url, self.cluster.token, 'aaaaaaaa11111111', 'PC')

    def test_helper_downloads_only_what_differs(self):
        import hashlib
        target = Path(self.tmp.name) / 'ayudante_codigo'
        changed = ayudante.sync_code(self.client(), target)
        self.assertEqual(set(changed), set(self.cluster.code_manifest))
        self.assertIn('ayudante.py', changed)
        self.assertNotIn('AYUDAR.bat', changed)          # Nunca se reescribe el .bat en ejecución
        self.assertFalse(any(name.startswith(('results', 'data', 'models')) for name in changed))
        for name, digest in self.cluster.code_manifest.items():
            self.assertEqual(hashlib.sha256((target / name).read_bytes()).hexdigest(), digest)
        self.assertEqual(ayudante.sync_code(self.client(), target), [])
        (target / 'config.py').write_text('# antiguo', encoding='utf-8')
        self.assertEqual(ayudante.sync_code(self.client(), target), ['config.py'])
        self.assertFalse(list(target.rglob('*.nuevo')))

    def test_exe_is_offered_with_hash_only_when_present(self):
        import hashlib
        client = self.client()
        self.assertIsNone(client.request('/cluster/v1/info')['exe'])
        with self.assertRaises(ayudante.Rejected):
            client.request('/cluster/v1/exe')
        from local_panel.cluster import EXE_FILE
        exe = self.root / EXE_FILE
        exe.parent.mkdir(parents=True, exist_ok=True)
        content = os.urandom(3 * 1024 * 1024 + 7)
        exe.write_bytes(content)
        offered = client.request('/cluster/v1/info')['exe']
        self.assertEqual(offered, dict(sha256=hashlib.sha256(content).hexdigest(), size=len(content)))
        self.assertEqual(client.request('/cluster/v1/exe'), content)

    def test_unexpected_paths_and_corrupt_files_are_refused(self):
        target = Path(self.tmp.name) / 'ayudante_codigo'
        self.cluster.code_manifest['../fuera.py'] = 'x'
        with self.assertRaises(ConnectionError):
            ayudante.sync_code(self.client(), target)
        del self.cluster.code_manifest['../fuera.py']
        self.cluster.code_manifest['config.py'] = '0' * 64   # hash que no coincide con el contenido
        with self.assertRaises(ConnectionError):
            ayudante.sync_code(self.client(), target)
        self.assertFalse(target.exists() and any(target.rglob('*.py')))  # nada a medias

    def test_worker_asks_to_restart_when_coordinator_version_changes(self):
        job = self.manager.create('123', distributed=True)
        real_claim = self.cluster.claim

        def claim_then_upgrade(*args, **kwargs):
            task = real_claim(*args, **kwargs)
            self.cluster.code_version = 'versionnueva0000'  # el panel se reinició con código nuevo
            return task
        with patch.object(self.cluster, 'claim', side_effect=claim_then_upgrade):
            with self.assertRaises(ayudante.Restart):
                self.helper()
        # La estrella que le tocó vuelve a la cola, no se pierde.
        self.assertEqual(read(self.root / f'results/local_panel/{job}/state.json')['stars']['123'], 'pending')


class HelperNameTests(ClusterBase):
    def test_panel_shows_helper_ip_instead_of_hostname(self):
        self.manager.create('1 2 3', distributed=True)
        self.cluster.claim('aaaaaaaa11111111', 'DESKTOP-AILPCVR', '192.168.1.44')
        self.cluster.claim('bbbbbbbb22222222', 'DESKTOP-8CI7A80 #2', '192.168.1.51')
        names = {h['host']: h['name'] for h in self.cluster.details()['helpers']}
        self.assertEqual(names, {'DESKTOP-AILPCVR': '192.168.1.44', 'DESKTOP-8CI7A80 #2': '192.168.1.51 #2'})
        log = (self.root / 'results/local_panel').glob('*/worker.log')
        self.assertIn('192.168.1.44: INICIO KIC', next(log).read_text(encoding='utf-8'))


class BatchOverlapTests(ClusterBase):
    def test_idle_helpers_take_stars_from_next_batch(self):
        batches = self.root / 'data/discovery_batches'
        batches.mkdir(parents=True)
        for number in range(1, 31):
            (batches / f'batch_{number:02d}.csv').write_text(
                'queue_rank,kepid\n' + ''.join(f'{r},{1000 + r}\n' for r in range(number * 10 - 9, number * 10 + 1)),
                encoding='utf-8')
        self.cluster.set_distribute_discovery(True)
        self.manager.start_discovery('kepler')
        tasks = [self.cluster.claim(f'{n:016x}', f'PC{n}', f'10.0.0.{n}') for n in range(1, 11)]
        first = tasks[0]['job']
        self.assertTrue(all(t['job'] == first for t in tasks))      # Lote 1 repartido entero
        extra = self.cluster.claim('ffffffffffffffff', 'libre', '10.0.0.99')
        self.assertIsNotNone(extra)                                   # El libre no se queda parado
        self.assertNotEqual(extra['job'], first)
        self.assertEqual(extra['kic'], 1011)                          # Primera estrella del lote 2
        batches_open = [s for s in self.manager.snapshot() if s.get('batch_index')]
        self.assertEqual(sorted(s['batch_index'] for s in batches_open), [1, 2])  # Sólo uno por delante
        # Si una estrella del lote 1 vuelve a la cola, se reparte antes que las del lote 2.
        self.cluster.release(f'{1:016x}', first, tasks[0]['kic'])
        again = self.cluster.claim('eeeeeeeeeeeeeeee', 'otro', '10.0.0.98')
        self.assertEqual((again['job'], again['kic']), (first, tasks[0]['kic']))


class ClaimRetryTests(ClusterBase):
    def test_claim_with_nothing_to_give_returns_none_without_recursion(self):
        from local_panel.jobs import write as save
        # Lote de descubrimiento en marcha sin estrellas pendientes y sin lote siguiente que lanzar.
        state = dict(id='0123456789abcdef', kind='cluster', mission='kepler', name='lote', ids=[7],
                     stars={'7': 'running'}, status='running', current=None, pid=None, error=None,
                     created=time.time(), batch_index=1)
        save(self.root / 'results/local_panel/0123456789abcdef/state.json', state)
        calls = []
        with patch.object(self.manager, '_advance_discovery', side_effect=lambda: calls.append(1)):
            self.assertIsNone(self.cluster.claim('aaaaaaaa11111111', 'A', caps=['build', 'missions']))
        self.assertEqual(len(calls), 1)


class HelperWithoutTensorFlowTests(ClusterBase):
    def test_coordinator_scores_cnn_for_helper_without_tensorflow(self):
        from test_cnn_scorer import predictor
        curve, _ = synthetic()
        save_curve(curve, self.helper_root / 'cache/lightcurves/KIC_00000123.npz')
        # Modelo CNN presente (se sincroniza al ayudante); el contenido no importa: nadie lo carga de verdad.
        import joblib
        from sklearn.dummy import DummyClassifier
        from kepler_detector.schema import RF_FEATURE_COLUMNS, schema_metadata
        features = pd.DataFrame(np.zeros((4, len(RF_FEATURE_COLUMNS))), columns=RF_FEATURE_COLUMNS)
        rf = DummyClassifier(strategy='prior').fit(features, [0, 1, 0, 1])
        joblib.dump({**schema_metadata(), 'model': rf, 'mission': 'kepler'}, self.root / 'models/kepler_rf.joblib')
        (self.root / 'models/kepler_exominer_lite.keras').write_bytes(b'modelo')
        (self.root / 'models/kepler_exominer_lite_metadata.json').write_text('{}', encoding='utf-8')
        self.cluster._hashes.clear()
        job = self.manager.create('123', distributed=True)
        loads = []

        def coordinator_or_helper(root):
            # El ayudante (AMD) no tiene TensorFlow; el coordinador sí.
            loads.append(Path(root))
            if Path(root) == self.helper_root:
                raise RuntimeError('ExoMiner-lite requiere TensorFlow opcional.')
            return predictor()

        with patch('kepler_detector.cnn.load_predictor', side_effect=coordinator_or_helper), \
                patch('kepler_detector.scanner.download', side_effect=lambda root, kic, *a, **k:
                      __import__('kepler_detector.mast', fromlist=['load_curve']).load_curve(
                          root / f'cache/lightcurves/KIC_{kic:08d}.npz')):
            self.assertEqual(self.helper(), 1)
            folder = self.root / f'results/local_panel/{job}/workspace/results/KIC_123'
            for _ in range(100):
                if not (folder / 'cnn_inputs.npz').exists():
                    break
                time.sleep(0.1)
        frame = pd.read_csv(folder / 'candidates.csv')
        self.assertTrue(len(frame))
        self.assertTrue(frame.cnn_probability.notna().all(), frame.cnn_probability.tolist())
        self.assertAlmostEqual(float(frame.cnn_probability.iloc[0]), 0.73)
        self.assertFalse((folder / 'cnn_inputs.npz').exists())
        self.assertIn(self.helper_root, loads)
