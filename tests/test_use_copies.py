import json
import tempfile
import unittest
from pathlib import Path

from mercfoundry import modbuild


class UseCopiesTests(unittest.TestCase):
    """0.441: maps/<map>.json "use_copies": the map's missions, encounters and
    challenges are built naming its template copies."""

    def mod(self, d, rule):
        root = Path(d)
        for sub in ("maps", "missions", "encounters", "challenges", "objects"):
            (root / sub).mkdir()
        (root / "maps" / "isle.json").write_text(json.dumps({"use_copies": rule, "templates": [
            {"template": "template_nk_soldier", "as": "template_isle_nk_soldier", "set": {}},
            {"template": "template_china_jeep", "as": "template_mymod_technical", "set": {}}]}), encoding="utf-8")
        return root

    def write(self, root, sub, doc):
        p = root / sub / "x.json"
        p.write_text(json.dumps(doc), encoding="utf-8")
        return p

    def test_true_uses_the_maps_own_named_copies(self):
        with tempfile.TemporaryDirectory() as d:
            root = self.mod(d, True)
            doc = {"map": "isle", "actions": [{"do": "spawn", "template": "Template_NK_Soldier"},
                                              {"do": "spawn", "template": "template_china_jeep"}]}
            for sub in ("missions", "encounters", "challenges"):
                out = modbuild._doc(self.write(root, sub, doc))
                self.assertEqual(out["actions"][0]["template"], "template_isle_nk_soldier")
                self.assertEqual(out["actions"][1]["template"], "template_china_jeep")   # not named template_isle_...
            # other folders and other maps are left alone
            self.assertEqual(modbuild._doc(self.write(root, "objects", doc)), doc)
            self.assertEqual(modbuild._doc(self.write(root, "missions", dict(doc, map="sw"))), dict(doc, map="sw"))

    def test_explicit_copies_and_bad_rules(self):
        with tempfile.TemporaryDirectory() as d:
            root = self.mod(d, {"template_china_jeep": "template_mymod_technical"})
            out = modbuild._doc(self.write(root, "encounters", {"map": "ISLE", "squads": [["template_china_jeep", 2]]}))
            self.assertEqual(out["squads"], [["template_mymod_technical", 2]])
        with tempfile.TemporaryDirectory() as d:
            root = self.mod(d, {"template_china_jeep": "template_nope"})
            with self.assertRaises(ValueError):
                modbuild._doc(self.write(root, "missions", {"map": "isle", "t": "template_china_jeep"}))


if __name__ == "__main__":
    unittest.main()
