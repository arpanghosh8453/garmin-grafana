import contextlib
import io
import stat
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pulseboard import setup


class SetupTests(unittest.TestCase):
    def test_credentials_are_private_and_never_overwritten(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with patch.object(setup, '__file__', str(root / 'pulseboard/setup.py')), contextlib.redirect_stdout(io.StringIO()):
                setup.main()
                env = root / '.env'
                contents = env.read_text()
                self.assertEqual(stat.S_IMODE(env.stat().st_mode), 0o600)
                with self.assertRaises(FileExistsError):
                    setup.main()
                self.assertEqual(env.read_text(), contents)

if __name__ == '__main__':
    unittest.main()
