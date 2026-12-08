import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, os.path.join(ROOT, ".github", "release"))

from set_version import set_version  # noqa: E402


class SetVersionTest(unittest.TestCase):
    def setUp(self):
        handle, self.path = tempfile.mkstemp()
        os.write(handle, b'{\n  "name": "x",\n  "version": "0.1.0",\n  "keywords": ["a"]\n}\n')
        os.close(handle)
        self.addCleanup(os.unlink, self.path)

    def test_stable_and_prerelease(self):
        for version in ("0.2.0", "0.2.0-alpha.3"):
            set_version(self.path, version)
            with open(self.path) as handle:
                self.assertEqual(json.load(handle)["version"], version)

    def test_rejects_anything_else(self):
        for bad in ("v1.0.0", "1.0", '1.0.0", "x": "y', ""):
            with self.assertRaises(ValueError):
                set_version(self.path, bad)


if __name__ == "__main__":
    unittest.main()
