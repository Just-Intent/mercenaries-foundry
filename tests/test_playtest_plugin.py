"""0.478: packaging/playtest.py refuses a stale or misplaced Foundry Console."""
import importlib.util
import os
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("playtest", ROOT / "packaging" / "playtest.py")
playtest = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(playtest)


class PluginProblemsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.release = root / "Release"
        (self.release / "mods" / "Foundry Console").mkdir(parents=True)
        self.src, self.out = root / "src", root / "out"
        self.src.mkdir()
        self.out.mkdir()
        (self.src / "foundry_console.c").write_text("c")
        self.built = self.out / "foundry_console.dll"
        self.built.write_bytes(b"x Foundry_MapAi\0 Foundry_MapCues\0")
        self.installed = self.release / "mods" / "Foundry Console" / "foundry_console.dll"
        self.installed.write_bytes(self.built.read_bytes())
        os.utime(self.src / "foundry_console.c", (1000, 1000))
        self._old = playtest.CONSOLE_SRC, playtest.CONSOLE_OUT
        playtest.CONSOLE_SRC, playtest.CONSOLE_OUT = self.src, self.out

    def tearDown(self):
        playtest.CONSOLE_SRC, playtest.CONSOLE_OUT = self._old
        self.tmp.cleanup()

    def problems(self, commands=("Foundry_MapAi",)):
        return playtest.plugin_problems(self.release, ["Foundry Console"], commands)

    def test_the_built_plugin_installed_is_fine(self):
        self.assertEqual(self.problems(), [])

    def test_an_old_install_a_loose_dll_and_a_missing_command(self):
        self.installed.write_bytes(b"old Foundry_MapCues\0")
        (self.release / "mods" / "foundry_console.dll").write_bytes(b"stray")
        got = " | ".join(self.problems(("Foundry_MapAi", "Foundry_MapAirstrikeReaction")))
        self.assertIn("loose in", got)
        self.assertIn("isn't the plugin built here", got)
        self.assertIn("lacks commands", got)
        self.assertIn("Foundry_MapAirstrikeReaction", got)

    def test_a_build_older_than_its_source(self):
        os.utime(self.built, (500, 500))
        self.assertIn("older than its source", " ".join(self.problems()))


if __name__ == "__main__":
    unittest.main()
