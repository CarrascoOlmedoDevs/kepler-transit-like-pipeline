import os
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import recursos  # noqa: E402


class CapTests(unittest.TestCase):
    def test_idle_pc_gets_half(self):
        cap = 0.5
        for _ in range(10):
            cap = recursos.next_cap(cap, busy=cap, ours=cap, fraction=0.5)
        self.assertAlmostEqual(cap, 0.5, places=3)

    def test_busy_pc_drops_at_once(self):
        # El resto del PC usa el 80 %: el ayudante debe bajar ya a la mitad del 20 % libre.
        self.assertAlmostEqual(recursos.next_cap(0.5, busy=0.95, ours=0.15, fraction=0.5), 0.10)

    def test_rises_gradually_and_never_stops(self):
        self.assertAlmostEqual(recursos.next_cap(0.1, busy=0.1, ours=0.1, fraction=0.5), 0.3)
        self.assertEqual(recursos.next_cap(0.5, busy=1.0, ours=0.0, fraction=0.5), recursos.MIN_CAP)

    def test_memory_rule(self):
        gib = 1 << 30
        self.assertTrue(recursos.memory_allows(2 * gib, 10 * gib, 0.5))
        self.assertFalse(recursos.memory_allows(5 * gib, 4 * gib, 0.5))

    def test_disabled(self):
        env = {k: v for k, v in os.environ.items() if k != recursos.ENV}
        env['PYTHONIOENCODING'] = 'utf-8'
        code = 'import recursos; print(recursos.limit(100), recursos.share(), recursos.memory_ok())'
        out = subprocess.run([sys.executable, '-c', code], cwd=ROOT, env=env, capture_output=True, text=True, encoding='utf-8')
        self.assertIn('sin límite', out.stdout)
        self.assertIn('None True', out.stdout)


if __name__ == '__main__':
    unittest.main()
