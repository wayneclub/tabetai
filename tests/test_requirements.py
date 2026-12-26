"""requirements.txt must cover every third-party runtime import, no more, no less."""
import subprocess
import sys
from pathlib import Path
from unittest import TestCase

ROOT = Path(__file__).resolve().parents[1]


class RequirementsTest(TestCase):
    def test_requirements_match_runtime_imports(self):
        result = subprocess.run(
            [sys.executable, str(ROOT / "tools" / "check_requirements.py")],
            capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
