import math
import unittest
from unittest import mock

import numpy as np
import pandas as pd

from kepler_detector import null_fap as nf
from kepler_detector import scanner
from kepler_detector.mast import Curve
from kepler_detector.triage import assess_candidate


def review_row(**extra):
    row = {'period_days': 200.0, 'epoch_bkjd': 150.0, 'duration_hours': 12.0, 'depth_snr': 12.0,
           'number_of_transits': 5, 'priority_score': 60, 'rf_probability': 0.6, 'cnn_probability': 0.2,
           'transit_depth_consistency': 0.8, 'vetting_flags': '', 'detection_order': 1,
           'plot_file': 'candidate_01_folded.png'}
    row.update(extra)
    return row


class TriageHighFapTest(unittest.TestCase):
    def test_high_fap_demotes_review_to_weak(self):
        self.assertEqual(assess_candidate(review_row())['triage_label'], 'revisar')
        result = assess_candidate(review_row(vetting_flags='high-fap', null_fap=0.6))
        self.assertEqual(result['triage_label'], 'débil')
        self.assertIn('60%', result['triage_reason'])

    def test_high_fap_does_not_block_priority(self):
        row = review_row(vetting_flags='high-fap', null_fap=0.6, rf_probability=0.9, cnn_probability=0.9)
        self.assertEqual(assess_candidate(row)['triage_label'], 'prioritario')


class AddNullFapTest(unittest.TestCase):
    def frames(self, **extra):
        row = review_row(**extra)
        return pd.DataFrame([row]), pd.DataFrame([dict(row)])

    def test_flags_review_signal_with_high_fap(self):
        result, raw = self.frames()
        with mock.patch.object(nf, 'null_fap', return_value=(0.7, 15.0)) as fap:
            scanner.add_null_fap(result, raw, curve=None)
        fap.assert_called_once()
        for frame in (result, raw):
            self.assertEqual(frame.loc[0, 'vetting_flags'], 'high-fap')
            self.assertAlmostEqual(frame.loc[0, 'null_fap'], 0.7)
        self.assertEqual(assess_candidate(result.iloc[0].to_dict())['triage_label'], 'débil')

    def test_low_fap_keeps_review(self):
        result, raw = self.frames()
        with mock.patch.object(nf, 'null_fap', return_value=(0.05, 9.0)):
            scanner.add_null_fap(result, raw, curve=None)
        self.assertEqual(result.loc[0, 'vetting_flags'], '')
        self.assertEqual(assess_candidate(result.iloc[0].to_dict())['triage_label'], 'revisar')

    def test_skips_short_periods_and_weak_signals(self):
        for extra in ({'period_days': 10.0}, {'rf_probability': 0.1}):
            result, raw = self.frames(**extra)
            with mock.patch.object(nf, 'null_fap') as fap:
                scanner.add_null_fap(result, raw, curve=None)
            fap.assert_not_called()
            self.assertTrue(math.isnan(result.loc[0, 'null_fap']))


class NullFapComputationTest(unittest.TestCase):
    def curve(self, depth):
        rng = np.random.default_rng(3)
        t = np.arange(0, 1400, 1 / 12)  # Cadencia de 2 h para que el test sea rápido.
        segment = (t // 90).astype(int)
        flux = 1 + rng.normal(0, 60e-6, len(t))
        phase = np.abs(((t - 100 + 100) % 200) - 100)
        flux[phase < 0.25] -= depth
        return Curve(t, flux, np.full(len(t), 60e-6), segment, {})

    def test_strong_transit_has_low_fap_and_pure_noise_does_not(self):
        fap, _ = nf.null_fap(self.curve(600e-6), 200.0, 100.0, 0.5, realizations=8, extended=8)
        self.assertLess(fap, 0.2)
        fap, _ = nf.null_fap(self.curve(0.0), 200.0, 100.0, 0.5, realizations=8, extended=8)
        self.assertGreater(fap, 0.2)

    def fake_snr(self, nulls):
        values = iter([10.0] + nulls)  # Primera llamada: la señal real; después, los nulos.
        return mock.patch.object(nf, '_max_snr', side_effect=lambda *a: next(values))

    def test_ambiguous_fap_is_refined_with_more_realizations(self):
        nulls = [12.0] * 5 + [5.0] * 15 + [5.0] * 80   # 20 primeras: FAP 6/21 ≈ 0.29, dudosa
        with self.fake_snr(nulls) as snr:
            fap, _ = nf.null_fap(self.curve(0.0), 200.0, 100.0, 0.5)
        self.assertEqual(snr.call_count, 1 + nf.EXTENDED)
        self.assertAlmostEqual(fap, 6 / 101)

    def test_clear_fap_stays_cheap(self):
        for nulls, expected in (([5.0] * 20, 1 / 21), ([12.0] * 20, 21 / 21)):
            with self.fake_snr(nulls) as snr:
                fap, _ = nf.null_fap(self.curve(0.0), 200.0, 100.0, 0.5)
            self.assertEqual(snr.call_count, 1 + nf.REALIZATIONS)
            self.assertAlmostEqual(fap, expected)


if __name__ == '__main__':
    unittest.main()
