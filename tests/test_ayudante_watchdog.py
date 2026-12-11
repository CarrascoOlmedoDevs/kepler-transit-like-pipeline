import multiprocessing
import threading
import time
import unittest
from unittest import mock

import ayudante


class FakeClient:
    def __init__(self):
        self.calls = []

    def post(self, path, **data):
        self.calls.append((path, data))
        return {}


def _hang_with_watchdog():
    """Proceso hijo: el análisis 'se cuelga' y el vigilante debe terminarlo con STUCK."""
    stop = threading.Event()
    threading.Thread(target=ayudante.watchdog, args=(FakeClient(), 'job', 1, stop, 0.5), daemon=True).start()
    time.sleep(30)


class WatchdogTest(unittest.TestCase):
    def test_does_nothing_when_scan_finishes(self):
        stop = threading.Event()
        stop.set()
        client = FakeClient()
        with mock.patch.object(ayudante.os, '_exit') as exit_:
            ayudante.watchdog(client, 'job', 1, stop, limit=0.1)
        exit_.assert_not_called()
        self.assertEqual(client.calls, [])

    def test_releases_star_and_exits_when_scan_hangs(self):
        client = FakeClient()
        with mock.patch.object(ayudante.os, '_exit') as exit_:
            ayudante.watchdog(client, 'job', 7, threading.Event(), limit=0.1)
        self.assertEqual(client.calls, [('/cluster/v1/release', {'job': 'job', 'kic': 7})])
        exit_.assert_called_once_with(ayudante.RESTART)  # Proceso único: lo relanza AYUDAR.bat/systemd.

    def test_child_process_exits_with_stuck_code(self):
        child = multiprocessing.Process(target=_hang_with_watchdog)
        child.start()
        child.join(timeout=20)
        self.assertFalse(child.is_alive())
        self.assertEqual(child.exitcode, ayudante.STUCK)


if __name__ == '__main__':
    unittest.main()
