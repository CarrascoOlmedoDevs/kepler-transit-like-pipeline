"""Voluntarios: alta pública, tokens propios, bloqueo y validación cruzada de resultados."""
import json
import unittest
import urllib.error
import urllib.request
from unittest.mock import patch

import ayudante
from local_panel import voluntarios as vol
from local_panel.jobs import read
from test_cluster import ClusterBase


def post(url, data, token=None):
    request = urllib.request.Request(url, data=json.dumps(data).encode(), method='POST',
                                     headers={'Content-Type': 'application/json'})
    if token:
        request.add_header('Authorization', f'Bearer {token}')
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read())


def get(url, token=None):
    request = urllib.request.Request(url)
    if token:
        request.add_header('Authorization', f'Bearer {token}')
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, response.read(), response.headers
    except urllib.error.HTTPError as error:
        return error.code, error.read(), error.headers


class RegistrationTests(ClusterBase):
    def test_signup_gives_a_working_personal_token(self):
        status, person = post(self.url + '/cluster/v1/registro', {'alias': 'Vega'})
        self.assertEqual(status, 201)
        self.assertTrue(person['token'].startswith('v-'))
        self.assertEqual(get(self.url + '/cluster/v1/info', person['token'])[0], 200)
        self.assertEqual(get(self.url + '/cluster/v1/info', 'inventado')[0], 401)
        # Sólo se guarda el hash del token.
        stored = (self.root / 'results/local_panel/voluntarios.json').read_text(encoding='utf-8')
        self.assertNotIn(person['token'], stored)

    def test_bad_alias_duplicates_and_flooding_are_refused(self):
        self.assertEqual(post(self.url + '/cluster/v1/registro', {'alias': 'x'})[0], 400)
        self.assertEqual(post(self.url + '/cluster/v1/registro', {'alias': '<script>'})[0], 400)
        self.assertEqual(post(self.url + '/cluster/v1/registro', {'alias': 'Altair'})[0], 201)
        self.assertEqual(post(self.url + '/cluster/v1/registro', {'alias': 'altair'})[0], 400)
        self.assertEqual(post(self.url + '/cluster/v1/registro', {'alias': 'Deneb'})[0], 201)
        self.assertEqual(post(self.url + '/cluster/v1/registro', {'alias': 'Rigel'})[0], 201)
        self.assertEqual(post(self.url + '/cluster/v1/registro', {'alias': 'Sirius'})[0], 429)  # 4.ª desde la misma IP

    def test_blocked_volunteer_is_locked_out(self):
        person = self.cluster.register('Mira', '10.0.0.1')
        self.cluster.set_volunteer_blocked(person['id'], True)
        self.assertEqual(get(self.url + '/cluster/v1/info', person['token'])[0], 401)
        self.cluster.set_volunteer_blocked(person['id'], False)
        self.assertEqual(get(self.url + '/cluster/v1/info', person['token'])[0], 200)

    def test_volunteer_cannot_hijack_another_helper_or_publish_versions(self):
        person = self.cluster.register('Mira', '10.0.0.1')
        self.cluster.claim('aaaaaaaa11111111', 'PC propio')            # helper del coordinador
        status, _ = post(self.url + '/cluster/v1/heartbeat',
                         {'helper': 'aaaaaaaa11111111', 'job': 'x', 'kic': 1}, person['token'])
        self.assertEqual(status, 400)
        status, _ = post(self.url + '/cluster/v1/firma', {'release': '{}', 'signature': 'AA=='}, person['token'])
        self.assertEqual(status, 403)

    def test_public_stats_need_no_token_and_show_aliases_not_hosts(self):
        person = self.cluster.register('Mira', '10.0.0.1')
        self.manager.create('123', distributed=True)
        self.cluster.claim('bbbbbbbb22222222', 'PC-de-casa #1', who=person['id'])
        status, body, _ = get(self.url + '/cluster/v1/publico')
        stats = json.loads(body)
        self.assertEqual(status, 200)
        self.assertEqual((stats['voluntarios'], stats['voluntarios_conectados'], stats['en_curso']), (1, 1, 1))
        names = [h['name'] for h in self.cluster.details()['helpers']]
        self.assertEqual(names, ['Mira #1'])

    def test_public_page_is_served_with_security_headers(self):
        status, body, headers = get(self.url + '/')
        self.assertEqual(status, 200)
        self.assertIn(b'Umbra', body)
        self.assertIn("default-src 'self'", headers['Content-Security-Policy'])
        self.assertEqual(get(self.url + '/publico/../cluster.json')[0], 404)


class ValidationTests(ClusterBase):
    def payload(self, task, period=12.5, depth=300.0):
        csv = ('kepid,period_days,depth_ppm,depth_snr,rf_probability\n'
               f'{task["kic"]},{period},{depth},12.0,0.1\n')
        meta = json.dumps({'status': 'complete', 'kic': task['kic'], 'signature': task['signature']})
        return self.zip_of({'candidates.csv': csv, 'metadata.json': meta, 'lightcurve.png': b'\x89PNG prueba'})

    def run_star(self, helper, who, **result):
        task = self.cluster.claim(helper, helper, who=who)
        if task is None:
            return None
        return self.cluster.submit(helper, task['job'], task['kic'], self.payload(task, **result), who=who)

    def setUp(self):
        super().setUp()
        self.job = self.manager.create('123', distributed=True)
        self.a = self.cluster.register('Vega', '10.0.0.1')['id']
        self.b = self.cluster.register('Deneb', '10.0.0.2')['id']
        self.c = self.cluster.register('Altair', '10.0.0.3')['id']
        self.sample = patch.object(vol, 'needs_validation', return_value='sorteo')
        self.sample.start()

    def tearDown(self):
        self.sample.stop()
        super().tearDown()

    def state(self):
        return read(self.root / f'results/local_panel/{self.job}/state.json')

    def test_master_results_are_never_held_back(self):
        self.assertEqual(self.run_star('mmmmmmmm00000000', vol.MASTER), {'ok': True})
        self.assertEqual(self.state()['stars']['123'], 'complete')

    def test_two_volunteers_that_agree_validate_the_star(self):
        self.assertEqual(self.run_star('aaaaaaaa11111111', self.a), {'ok': True, 'validating': True})
        self.assertEqual(self.state()['stars']['123'], 'pending')
        self.assertIsNone(self.run_star('aaaaaaaa22222222', self.a))       # nunca se valida a sí mismo
        self.assertEqual(self.run_star('bbbbbbbb11111111', self.b, depth=301.0), {'ok': True})
        state = self.state()
        self.assertEqual(state['stars']['123'], 'complete')
        self.assertEqual(state['validated']['123'], 'dos voluntarios')
        people = self.cluster.volunteers.people
        self.assertEqual((people[self.a]['validated'], people[self.b]['validated']), (1, 1))

    def test_disagreement_is_settled_by_an_own_computer(self):
        self.run_star('aaaaaaaa11111111', self.a)
        self.assertEqual(self.run_star('bbbbbbbb11111111', self.b, period=40.0), {'ok': True, 'validating': True})
        self.assertIsNone(self.run_star('cccccccc11111111', self.c))       # ya sólo un equipo propio
        self.assertEqual(self.run_star('mmmmmmmm00000000', vol.MASTER), {'ok': True})
        people = self.cluster.volunteers.people
        self.assertEqual((people[self.a]['strikes'], people[self.b]['strikes']), (0, 1))
        self.assertEqual(self.state()['validated']['123'], 'equipo propio')

    def test_repeated_disagreement_blocks_the_volunteer(self):
        self.cluster.volunteers.people[self.b]['strikes'] = vol.STRIKES_TO_BLOCK - 1
        self.run_star('aaaaaaaa11111111', self.a)
        self.run_star('bbbbbbbb11111111', self.b, period=40.0)
        self.run_star('mmmmmmmm00000000', vol.MASTER)
        self.assertTrue(self.cluster.volunteers.people[self.b]['blocked'])
        self.assertIsNone(self.cluster.identify('v-cualquiera'))

    def test_volunteers_only_hold_a_few_stars_and_never_training(self):
        self.manager.create('124 125', distributed=True)
        with patch.object(vol, 'MAX_LEASES', 1):
            self.assertIsNotNone(self.cluster.claim('aaaaaaaa11111111', 'x', who=self.a))
            self.assertIsNone(self.cluster.claim('aaaaaaaa22222222', 'x', who=self.a))
            self.assertIsNotNone(self.cluster.claim('bbbbbbbb11111111', 'x', who=self.b))
        with self.assertRaises(LookupError):
            self.cluster.submit_build('aaaaaaaa11111111', self.job, 123, [], who=self.a)


class VolunteerPanelTests(ValidationTests):
    def test_account_history_and_only_own_light_curves(self):
        self.sample.stop()
        with patch.object(vol, 'needs_validation', return_value=None):
            self.run_star('aaaaaaaa11111111', self.a)
        self.sample.start()
        token_a = self.cluster.volunteers.people[self.a]
        mine = self.cluster.account(self.a)
        self.assertEqual((mine['alias'], mine['estrellas'], mine['puesto']), ('Vega', 1, 1))
        self.assertEqual(self.cluster.result_image(self.a, 'kepler', '123', 'lightcurve.png').read_bytes(),
                         b'\x89PNG prueba')
        with self.assertRaises(LookupError):
            self.cluster.result_image(self.b, 'kepler', '123', 'lightcurve.png')   # no la analizó
        with self.assertRaises(ValueError):
            self.cluster.result_image(self.a, 'kepler', '123', '../cluster.json')
        self.assertIsNotNone(self.cluster.result_image(vol.MASTER, 'kepler', '123', 'lightcurve.png'))
        self.assertNotIn('historial', self.cluster.details()['volunteers'][0])
        del token_a

    def test_volunteer_can_delete_own_account_with_token(self):
        self.sample.stop()
        with patch.object(vol, 'needs_validation', return_value=None):
            self.run_star('aaaaaaaa11111111', self.a)
        self.sample.start()
        token = self.cluster.register('Borrable', '10.0.0.9')
        self.assertEqual(post(self.url + '/cluster/v1/baja', {}, 'v-inventado')[0], 401)
        self.assertEqual(post(self.url + '/cluster/v1/baja', {}, token['token']), (200, {'ok': True}))
        self.assertEqual(get(self.url + '/cluster/v1/info', token['token'])[0], 401)
        self.assertNotIn(token['id'], self.cluster.volunteers.people)
        self.cluster.delete_volunteer(self.a)
        state = read(self.root / f'results/local_panel/{self.job}/state.json')
        self.assertEqual(state['done_by']['123'], 'voluntario dado de baja')
        log = (self.root / f'results/local_panel/{self.job}/worker.log').read_text(encoding='utf-8')
        self.assertNotIn('Vega', log)
        with self.assertRaises(LookupError):
            self.cluster.delete_volunteer(vol.MASTER)

    def test_control_campaign_stays_out_of_public_figures(self):
        self.run_star('mmmmmmmm00000000', vol.MASTER)                 # estrella normal
        before = self.cluster.public_stats()['estrellas']
        job = self.manager.create('124', distributed=True, campaign='control')
        self.assertEqual(read(self.root / f'results/local_panel/{job}/state.json')['campaign'], 'control')
        task = self.cluster.claim('mmmmmmmm00000000', 'propio')
        self.cluster.submit('mmmmmmmm00000000', task['job'], task['kic'], self.payload(task))
        self.cluster._public = (0.0, None)
        self.assertEqual(self.cluster.public_stats()['estrellas'], before)

    def test_public_results_without_token(self):
        status, body, _ = get(self.url + '/cluster/v1/resultados')
        self.assertEqual(status, 200)
        self.assertIsInstance(json.loads(body), dict)


class AgreementTests(unittest.TestCase):
    def test_tolerances(self):
        one = [dict(period=100.0, depth=80.0, snr=10.0)]
        self.assertTrue(vol.agree(one, [dict(period=100.1, depth=84.0, snr=10.5)]))
        self.assertFalse(vol.agree(one, [dict(period=101.0, depth=80.0, snr=10.0)]))
        self.assertFalse(vol.agree(one, one * 2))
        self.assertTrue(vol.agree([], []))


if __name__ == '__main__':
    unittest.main()
