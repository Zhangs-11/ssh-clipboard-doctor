import subprocess
import sys
import unittest
from pathlib import Path

import ssh_clipboard_doctor as tool


class Checks(unittest.TestCase):
    def test_remote_entry_via_stdin(self):
        import json

        out = subprocess.check_output(
            [sys.executable, "-", "--json"], input=tool.open_source()
        )
        self.assertEqual(
            json.loads(out)["local"]["checks"]["system"], tool.platform.system()
        )

    def test_help(self):
        out = subprocess.check_output([sys.executable, tool.__file__, "--help"])
        self.assertIn(b"--help", out)

    def test_local(self):
        result = tool.inspect()
        self.assertTrue(result["checks"]["system"])
        self.assertEqual(tool.open_source(), Path(tool.__file__).read_bytes())
        with self.assertRaises(ValueError):
            tool.remote("-v")
