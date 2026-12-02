import json
import struct
import tempfile
import unittest
from pathlib import Path

from mercfoundry.editor import placement as pl


def glb(path, lo, hi):
    """A .glb with one mesh whose POSITION accessor spans lo..hi (all _glb_box reads)."""
    doc = json.dumps({"meshes": [{"primitives": [{"attributes": {"POSITION": 0}}]}],
                      "accessors": [{"min": lo, "max": hi}]}).encode()
    doc += b" " * (-len(doc) % 4)
    path.write_bytes(b"glTF" + struct.pack("<II", 2, 20 + len(doc)) + struct.pack("<I", len(doc)) + b"JSON" + doc)


class FakeScene:
    def __init__(self, mod, game=()):
        self.mod, self.archives, self.game = mod, [], list(game)

    def objects(self, map_name):
        return self.game

    def all_objects(self):
        return self.game

    def terrain(self, map_name):
        raise KeyError(map_name)

    def height_at(self, map_name, x, z):
        return 10.0 if 200 <= x <= 210 else 0.0       # a ridge across x = 200..210


class PlacementTests(unittest.TestCase):
    """0.441: editor/placement.py (the Placement pane and /api/place/*)."""

    def mod(self, d):
        root = Path(d)
        for sub in ("models", "encounters", "terrain", "maps/isle"):
            (root / sub).mkdir(parents=True)
        glb(root / "models" / "hut.glb", [-5, 0, -5], [5, 4, 5])
        (root / "models" / "hut_red.new.json").write_text(json.dumps({"base": "hut"}), encoding="utf-8")
        (root / "encounters" / "isle_town.json").write_text(json.dumps({"map": "ISLE", "objects": [
            {"name": "hut1", "from": "model:hut", "position": [0, 0, 0]},
            {"name": "hut2", "from": "model:x", "set": {"GeometryFile": "hut_red"}, "position": [100, 0, 0], "yaw": 45},
            {"name": "jeep", "from": "template_china_jeep", "set": {"GeometryFile": "hut"}, "position": [50, 0, 50]},
        ]}), encoding="utf-8")
        (root / "encounters" / "isle_gis.json").write_text(json.dumps({"map": "ISLE", "unnamed": True, "objects": [
            {"from": "model:hut", "position": [300, 0, 300]},
            {"from": "model:hut", "position": [320, 0, 300]}]}, indent=1).replace("\n", "\r\n"), encoding="utf-8")
        (root / "terrain" / "isle.decals.json").write_text(json.dumps({"roads": [
            {"span": 8, "points": [[0, 20], [100, 20]]},
            {"span": 8, "points": [[100, 20], [100, 120]]},
            {"span": 8, "points": [[500, 500], [600, 500]]}]}), encoding="utf-8")
        (root / "maps" / "isle" / "boundaries.json").write_text(json.dumps({"boundaries": {"sea": {
            "properties": {"type": "water", "height": 1}, "points": [[-50, 0, -100], [50, 0, -100], [50, 0, -60],
                                                                     [-50, 0, -60]]}}}), encoding="utf-8")
        return root

    def test_footprints_open_ground_and_sight(self):
        with tempfile.TemporaryDirectory() as d:
            p = pl.Placement(FakeScene(self.mod(d)), "isle")
            names = {o[4] for o in p.objs} - {None}            # (and the two unnamed huts)
            self.assertEqual(names, {"hut1", "hut2"})                # a template's object moves: not a footprint
            self.assertEqual(p.box("hut_red"), (-5, -5, 5, 5))       # a re-skin uses its base's box
            self.assertEqual(p.blocked(0, 0), ("hut1", "isle_town"))
            self.assertIsNone(p.blocked(20, 0))
            self.assertTrue(p.blocked(100, 6.8))                     # hut2 turned 45 degrees: its corner
            self.assertTrue(p.wet(0, -80))
            self.assertTrue(p.on_road(50, 20))
            x, y, z = p.open_ground(0, 0, clear=1.5)
            self.assertFalse(p.blocked(x, z) or p.on_road(x, z))
            self.assertGreater(abs(x) + abs(z), 6)
            x, y, z = p.open_ground(0, -80, far=100)                 # out of the sea
            self.assertFalse(p.wet(x, z))
            with self.assertRaises(ValueError):
                p.open_ground(0, 0, far=1000)
            self.assertEqual(p.sight([-20, None, 0], [20, None, 0])["blocked_by"], "hut1")
            self.assertTrue(p.sight([-20, None, 30], [20, None, 30])["clear"])
            self.assertEqual(p.sight([150, None, 30], [250, None, 30])["blocked_by"], "the ground")

    def test_road_path(self):
        with tempfile.TemporaryDirectory() as d:
            p = pl.Placement(FakeScene(self.mod(d)), "isle")
            got = p.road_path([2, 0, 25], [98, 0, 118], step=10)
            self.assertAlmostEqual(got["length"], 198, delta=4)      # along the corner, not straight across
            self.assertLess(got["from_road"], 6)
            pts = got["points"]
            self.assertTrue(all(p.on_road(x, z, 1) for x, _, z in pts))
            self.assertLess(max(((a[0] - b[0]) ** 2 + (a[2] - b[2]) ** 2) ** 0.5 for a, b in zip(pts, pts[1:])), 10.5)
            with self.assertRaises(ValueError):                      # the far road isn't joined
                p.road_path([0, 0, 20], [600, 0, 500])

    def test_name_building(self):
        with tempfile.TemporaryDirectory() as d:
            root = self.mod(d)
            scene = FakeScene(root, game=[{"name": "taken_one"}])
            with self.assertRaises(ValueError):
                pl.name_building(scene, "isle", "taken_one", at=[300, 300])
            with self.assertRaises(ValueError):
                pl.name_building(scene, "isle", "hut1", at=[300, 300])      # a mod object's name too
            with self.assertRaises(ValueError):
                pl.name_building(scene, "isle", "depot", at=[0, 0])          # hut1's layer isn't unnamed
            got = pl.name_building(scene, "isle", "depot", at=[318, 302])
            self.assertEqual((got["layer"], got["from_layer"], got["position"]), ("isle_targets", "isle_gis", [320, 0, 300]))
            raw = (root / "encounters" / "isle_gis.json").read_bytes()
            self.assertIn(b"\r\n", raw)                                       # kept CRLF
            self.assertEqual(len(json.loads(raw)["objects"]), 1)
            t = json.loads((root / "encounters" / "isle_targets.json").read_text(encoding="utf-8"))
            self.assertEqual((t["map"], t["load"], t["objects"][0]["name"]), ("ISLE", "map", "depot"))
            with self.assertRaises(ValueError):
                pl.name_building(scene, "isle", "depot2", layer="isle_gis", at=[300, 300])


if __name__ == "__main__":
    unittest.main()
