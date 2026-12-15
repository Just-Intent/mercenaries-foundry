"""0.569: the build cache is on disk by default for any caller."""
import os
import tempfile
import unittest
from pathlib import Path

from mercfoundry import buildcache


class DefaultOnTest(unittest.TestCase):
    def test_an_unconfigured_caller_gets_the_default_folder(self):
        old = (buildcache._dir, buildcache._configured, dict(buildcache._memory), os.environ.get("MERCFOUNDRY_CACHE"))
        with tempfile.TemporaryDirectory() as d:
            try:
                os.environ["MERCFOUNDRY_CACHE"] = d
                buildcache._dir, buildcache._configured = None, False
                calls = []
                v = buildcache.cached("t", buildcache, [b"in"], lambda: calls.append(1) or b"out")
                self.assertEqual(v, b"out")
                self.assertEqual(buildcache._dir, Path(d))
                self.assertTrue(any(p.is_file() for p in Path(d).rglob("*")))
                buildcache._memory.clear()               # a new process: read back from disk
                self.assertEqual(buildcache.cached("t", buildcache, [b"in"], lambda: calls.append(1) or b"x"), b"out")
                self.assertEqual(len(calls), 1)
                buildcache.configure(None)               # a caller that says memory only stays so
                buildcache._memory.clear()
                buildcache.cached("t", buildcache, [b"in"], lambda: calls.append(1) or b"out")
                self.assertIsNone(buildcache._dir)
            finally:
                buildcache._dir, buildcache._configured = old[0], old[1]
                buildcache._memory.clear()
                buildcache._memory.update(old[2])
                if old[3] is None:
                    os.environ.pop("MERCFOUNDRY_CACHE", None)
                else:
                    os.environ["MERCFOUNDRY_CACHE"] = old[3]
