import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from kepler_detector.scanner import prune_images  # noqa: E402

GOOD = dict(rf_probability=0.7, cnn_probability=0.7, priority_score=40, depth_snr=12, number_of_transits=5,
            transit_depth_consistency=0.8, vetting_flags='', period_days=20.0)
NOISE = dict(GOOD, rf_probability=0.2, cnn_probability=0.1, depth_snr=7.5, priority_score=10)


def folder(rows):
    tmp = Path(tempfile.mkdtemp())
    for name in ('lightcurve.png', 'detrended_lightcurve.png', 'bls_periodogram.png'):
        (tmp / name).write_bytes(b'x')
    frame = pd.DataFrame([dict(row, detection_order=n + 1, plot_file=f'candidate_{n + 1:02d}_folded.png')
                          for n, row in enumerate(rows)])
    for name in frame['plot_file']:
        (tmp / name).write_bytes(b'x')
    return tmp, frame


class PruneTests(unittest.TestCase):
    def test_noise_only_keeps_no_images(self):
        tmp, result = folder([NOISE, NOISE])
        raw = result.copy()
        self.assertTrue(prune_images(tmp, result, raw))
        self.assertEqual(sorted(p.name for p in tmp.glob('*.png')), [])
        self.assertEqual(list(result['plot_file']), ['', ''])

    def test_signal_to_review_keeps_its_images(self):
        tmp, result = folder([GOOD, NOISE])
        prune_images(tmp, result, result.copy())
        self.assertEqual(sorted(p.name for p in tmp.glob('*.png')),
                         ['bls_periodogram.png', 'candidate_01_folded.png', 'detrended_lightcurve.png',
                          'lightcurve.png'])
        self.assertEqual(list(result['plot_file']), ['candidate_01_folded.png', ''])

    def test_pending_cnn_is_not_discarded(self):
        pending = dict(GOOD, rf_probability=0.3, cnn_probability=np.nan, priority_score=30)
        tmp, result = folder([pending])
        prune_images(tmp, result, result.copy(), cnn_pending={1: object()})
        self.assertIn('candidate_01_folded.png', [p.name for p in tmp.glob('*.png')])

    def test_without_models_keeps_everything(self):
        tmp, result = folder([dict(NOISE, rf_probability=np.nan, cnn_probability=np.nan)])
        prune_images(tmp, result, result.copy())
        self.assertEqual(len(list(tmp.glob('*.png'))), 4)


if __name__ == '__main__':
    unittest.main()
