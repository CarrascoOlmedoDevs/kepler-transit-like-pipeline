import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import ayudante  # noqa: E402
from kepler_detector import missions  # noqa: E402


class TidyTests(unittest.TestCase):
    def test_removes_only_that_star(self):
        root = Path(tempfile.mkdtemp())
        files = ['results/KIC_6881353/candidates.csv', 'cache/lightcurves/KIC_06881353.npz',
                 'cache/lightcurves/KIC_06881353_q3.npz',
                 'cache/mast/mastDownload/Kepler/kplr006881353_lc_Q11/a.fits',
                 'results/KIC_1161345/candidates.csv', 'cache/lightcurves/KIC_01161345.npz',
                 'cache/mast/mastDownload/Kepler/kplr001161345_lc_Q11/b.fits']
        for name in files:
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            (root / name).write_text('x')
        ayudante.tidy(root, missions.get('kepler'), 6881353)
        left = sorted(p.relative_to(root).as_posix() for p in root.rglob('*') if p.is_file())
        self.assertEqual(left, sorted(files[4:]))


if __name__ == '__main__':
    unittest.main()
