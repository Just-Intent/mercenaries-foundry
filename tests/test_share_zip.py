"""modpack.share_zip: a mod zipped to send, packed, without .git or .trash."""
import json
import tempfile
import unittest
import unittest.mock
import zipfile
from pathlib import Path

from mercfoundry import modbuild, modpack


class ShareZipTests(unittest.TestCase):
    def _mod(self, root):
        mod = root / "mods" / "My Mod"
        modbuild.new_project(mod, "My Mod")
        (mod / "encounters" / "my_mod_sw.json").write_text(json.dumps({"map": "SW", "objects": []}), encoding="utf-8")
        (mod / ".git").mkdir()
        (mod / ".git" / "config").write_text("[core]\n", encoding="utf-8")
        (mod / ".trash").mkdir()
        (mod / ".trash" / "old.json").write_text("{}", encoding="utf-8")
        return mod

    def test_zip_holds_the_packed_mod_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            mod = self._mod(root)
            data = root / "DATAxbox"
            data.mkdir()
            seen = {}

            def fake_pack(src, out, data_dir):
                seen["src"] = Path(src)
                import shutil
                shutil.copytree(src, out)
                (Path(out) / "scripts" / "global.lua.diff").write_text("--- a\n", encoding="utf-8")
                return {"converted": ["scripts/global.lua -> global.lua.diff"], "dropped": [], "warnings": []}

            with unittest.mock.patch.object(modpack, "pack", fake_pack):
                first = modpack.share_zip(mod, data, root / "Shared Mods")
                second = modpack.share_zip(mod, data, root / "Shared Mods")
            self.assertTrue(first["zip"].endswith(".zip"))
            self.assertNotEqual(first["zip"], second["zip"])          # a second share doesn't overwrite
            self.assertTrue(second["zip"].endswith("-2.zip"))
            names = zipfile.ZipFile(first["zip"]).namelist()
            self.assertIn("My Mod/mod.json", names)
            self.assertIn("My Mod/encounters/my_mod_sw.json", names)
            self.assertIn("My Mod/scripts/global.lua.diff", names)
            self.assertFalse([n for n in names if "/.git/" in n or "/.trash/" in n])
            self.assertEqual(first["files"], len(names))
            self.assertEqual(first["converted"], ["scripts/global.lua -> global.lua.diff"])
            self.assertFalse((seen["src"] / ".git").exists())
            self.assertTrue((mod / ".git" / "config").exists())        # the mod itself is untouched

    def test_not_a_source_mod(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                modpack.share_zip(Path(tmp), Path(tmp), Path(tmp) / "out")


if __name__ == "__main__":
    unittest.main()
