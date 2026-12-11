import unittest

from ayudante import normalize_server


class NormalizeServerTest(unittest.TestCase):
    def test_lan_addresses_get_default_port(self):
        self.assertEqual(normalize_server('192.168.1.70'), 'http://192.168.1.70:8769')
        self.assertEqual(normalize_server('http://192.168.1.70'), 'http://192.168.1.70:8769')
        self.assertEqual(normalize_server('http://127.0.0.1:8769/'), 'http://127.0.0.1:8769')

    def test_proxy_url_with_path_is_kept(self):
        self.assertEqual(normalize_server('https://codevs.live/sakanet/'), 'https://codevs.live/sakanet')
        self.assertEqual(normalize_server(' https://codevs.live/sakanet '), 'https://codevs.live/sakanet')


if __name__ == '__main__':
    unittest.main()
