"""The example is rebuilt with the engine as it stands, and every step must pass."""

import subprocess
import sys
import unittest
from pathlib import Path

BUILD = Path(__file__).resolve().parent.parent / 'examples' / 'build.py'


class Example(unittest.TestCase):
    def test_the_example_rebuilds_and_every_step_passes(self):
        out = subprocess.run([sys.executable, str(BUILD), '--check'], capture_output=True, text=True, timeout=600)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn('retrieval 5/5', out.stdout)
