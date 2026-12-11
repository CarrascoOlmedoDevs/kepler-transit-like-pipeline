import math
import unittest
from unittest import mock

from config import Config
from kepler_detector import scanner


class NoiseFloorNearTest(unittest.TestCase):
    def test_uses_global_peaks_when_comparable(self):
        with mock.patch.object(scanner, 'inverted_peaks') as search:
            floor = scanner.noise_floor_near(None, [(4.5, 20.0), (150.0, 9.0)], 200.0, Config())
        self.assertEqual(floor, 9.0)
        search.assert_not_called()

    def test_searches_near_period_when_global_peaks_are_far(self):
        calls = []

        def fake(curve, config):
            calls.append((config.period_min, config.period_max))
            return [(180.0, 12.5), (3.0, 30.0)]

        with mock.patch.object(scanner, 'inverted_peaks', side_effect=fake):
            floor = scanner.noise_floor_near(None, [(4.5, 20.0)], 200.0, Config())
        self.assertEqual(floor, 12.5)
        low, high = calls[0]
        self.assertAlmostEqual(low, 200.0 / 3)
        self.assertEqual(high, Config().period_max)

    def test_search_failure_leaves_floor_empty(self):
        with mock.patch.object(scanner, 'inverted_peaks', side_effect=ValueError('corta')):
            floor = scanner.noise_floor_near(None, [(4.5, 20.0)], 200.0, Config())
        self.assertTrue(math.isnan(floor))


if __name__ == '__main__':
    unittest.main()
