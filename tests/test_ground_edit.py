import json
import tempfile
import unittest
from pathlib import Path

from mercfoundry.editor.scene import Scene


class RoadSetTests(unittest.TestCase):
    """0.442: the Terrain pane's Edit roads saves the roads as a whole."""

    def scene(self, d):
        sc = Scene.__new__(Scene)
        sc.mod, sc._terrain = Path(d), "cached"
        return sc

    def test_road_set_round_trip(self):
        with tempfile.TemporaryDirectory() as d:
            sc = self.scene(d)
            (Path(d) / "terrain").mkdir()
            p = Path(d) / "terrain" / "isle.decals.json"
            doc = {"textures": [], "decals": [{"x": 1}], "mesh": True, "junction_texture": "jt",
                   "roads": [{"texture": "r", "span": 26, "points": [[0, 0], [10, 0]], "tidy": True, "unsquared": [[0, 0]]}],
                   "ribbons": [{"texture": "r", "span": 8, "points": [[10, 0], [10, 10]]}],
                   "junctions_at": [{"x": 10, "z": 0, "roads": [0, 1], "texture": "t", "angle": 0, "span": 26}]}
            p.write_bytes(json.dumps(doc, indent=1).replace("\n", "\r\n").encode())
            got = sc.road_set("isle")
            self.assertEqual((len(got["roads"]), len(got["ribbons"]), got["mesh"], got["junctions"]), (1, 1, True, True))
            got["roads"][0]["points"][1] = [12.345, 0.5]
            got["roads"][0]["kind"] = "street"
            done = sc.save_road_set("isle", {k: got[k] for k in ("roads", "ribbons", "junctions_at", "mesh")})
            self.assertEqual((done["roads"], done["ribbons"], sc._terrain), (1, 1, None))
            raw = p.read_bytes()
            self.assertIn(b"\r\n", raw)
            new = json.loads(raw)
            self.assertEqual(new["decals"], [{"x": 1}])                       # other keys stay
            self.assertEqual(new["junction_texture"], "jt")
            self.assertEqual(new["roads"][0]["points"][1], [12.35, 0.5])
            self.assertEqual((new["roads"][0]["tidy"], new["roads"][0]["kind"]), (True, "street"))
            for bad in ({"roads": [{"texture": "r", "points": [[0, 0]]}]},
                        {"roads": [{"texture": "", "points": [[0, 0], [1, 1]]}]},
                        {"roads": [{"texture": "r", "kind": "motorway", "points": [[0, 0], [1, 1]]}]},
                        {"junctions_at": [{"x": 0, "z": 0, "roads": [0, 2]}]}):
                with self.assertRaises(ValueError):
                    sc.save_road_set("isle", bad)
            sc.save_road_set("isle", {"junction_texture": ""})
            self.assertNotIn("junction_texture", json.loads(p.read_text()))


class GroundSettingsTests(unittest.TestCase):
    def scene(self, d, ini):
        sc = Scene.__new__(Scene)
        sc.mod, sc._terrain = Path(d), "cached"
        sc.terrain_look = lambda name: ({"layers": [{"texture": "sand", "scale": 8, "axis": 0},
                                                    {"texture": "asphalt", "scale": 8, "axis": 0}]}, b"", b"")
        sc._level_ini = lambda name: ini
        return sc

    def test_limits_and_surfaces(self):
        with tempfile.TemporaryDirectory() as d:
            sc = self.scene(d, "terrainPhysicsType 0 dirt\nTerrainDust 1 dust_road\n")
            got = sc.ground_settings("isle")
            self.assertEqual([(l["surface"], l["dust"], l["surface_own"]) for l in got["layers"]],
                             [("dirt", None, False), (None, "dust_road", False)])
            got = sc.save_ground_settings("isle", {"max_patch_layers": 4, "keep_patch_layers": ["asphalt"],
                                                   "surfaces": {"1": {"surface": "road", "dust": ""}}})
            layers = json.loads((Path(d) / "terrain" / "isle.layers.json").read_text())
            self.assertEqual((layers["max_patch_layers"], layers["keep_patch_layers"], len(layers["layers"])),
                             (4, ["asphalt"], 2))
            surf = json.loads((Path(d) / "terrain" / "isle.surfaces.json").read_text())
            self.assertEqual(surf, {"textures": [{"slot": 1, "surface": "road"}]})
            self.assertEqual((got["layers"][1]["surface"], got["layers"][1]["surface_own"]), ("road", True))
            sc.save_ground_settings("isle", {"max_patch_layers": None, "keep_patch_layers": [],
                                             "surfaces": {"1": {"surface": ""}}})
            layers = json.loads((Path(d) / "terrain" / "isle.layers.json").read_text())
            self.assertNotIn("max_patch_layers", layers)
            self.assertEqual(json.loads((Path(d) / "terrain" / "isle.surfaces.json").read_text()), {"textures": []})
            for bad in ({"max_patch_layers": 0}, {"keep_patch_layers": ["mud"]}, {"surfaces": {"5": {"surface": "dirt"}}},
                        {"surfaces": {"0": {"colour": "red"}}}, {"surfaces": {"0": {"dust": "two words"}}}):
                with self.assertRaises(ValueError):
                    sc.save_ground_settings("isle", bad)


if __name__ == "__main__":
    unittest.main()
