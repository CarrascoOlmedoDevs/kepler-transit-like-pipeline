"""Predictor CNN falso (sin TensorFlow) para probar la puntuación CNN que hace el coordinador."""
import unittest

import numpy as np

from kepler_detector.cnn import predict_inputs
from kepler_detector.schema import RF_FEATURE_COLUMNS


class FixedModel:
    """Modelo que siempre devuelve 0,73 y guarda la última entrada."""

    def predict(self, inputs, verbose=0):
        self.inputs = inputs
        return np.asarray([[0.73]], dtype=np.float32)


def predictor():
    n = len(RF_FEATURE_COLUMNS)
    return {'model': FixedModel(), 'median': np.zeros(n), 'mean': np.zeros(n), 'std': np.ones(n)}


class PredictorTests(unittest.TestCase):
    def test_fake_predictor_scores_pending_inputs(self):
        from test_cnn import synthetic
        from kepler_detector.cnn import candidate_inputs
        curve, candidate = synthetic()
        inputs = candidate_inputs(curve, candidate, {name: 0.0 for name in RF_FEATURE_COLUMNS})
        self.assertAlmostEqual(predict_inputs(predictor(), inputs), 0.73, places=5)


if __name__ == '__main__':
    unittest.main()
