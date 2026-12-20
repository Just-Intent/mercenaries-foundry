import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from mercfoundry.editor.scene import Scene


class ModelSpecTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = Path(self.tmp.name) / "mod"
        (d / "models").mkdir(parents=True)
        self.s = SimpleNamespace(mod=d, archives=[], _models={})
        self.s.model_specs = lambda: Scene.model_specs(self.s)

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, name, doc):
        (self.s.mod / "models" / f"{name}.new.json").write_text(json.dumps(doc), encoding="utf-8")

    def read(self, name):
        return json.loads((self.s.mod / "models" / f"{name}.new.json").read_text(encoding="utf-8"))

    def test_mesh_collision_and_the_other_settings_round_trip(self):
        self.write("ruin", {"base": "bld_a", "collision": "mesh", "nocoll": ["sign*"], "joints": {"top": [0, 1, 2]}})
        spec = Scene.model_specs(self.s)[0]
        self.assertEqual((spec["collision"], spec["nocoll"], spec["joints"]), ("mesh", ["sign*"], {"top": [0, 1, 2]}))
        # sent back as it is: nothing lost (0.436 dropped "mesh")
        Scene.save_model_spec(self.s, "ruin", spec["collision"], spec["shadow"], nocoll=spec["nocoll"],
                              joints=spec["joints"], mesh_triangles=spec["mesh_triangles"],
                              centre_line=spec["centre_line"], locked=spec["locked"], textures=spec["textures"])
        self.assertEqual(self.read("ruin"), {"base": "bld_a", "collision": "mesh", "nocoll": ["sign*"], "joints": {"top": [0, 1, 2]}})
        Scene.save_model_spec(self.s, "ruin", mesh_triangles=200, centre_line=True, locked=True, nocoll=[], joints={})
        self.assertEqual(self.read("ruin"), {"base": "bld_a", "collision": "mesh", "mesh_triangles": 200,
                                             "centre_line": True, "locked": True})
        Scene.save_model_spec(self.s, "ruin", "fitted", mesh_triangles=None)
        self.assertNotIn("collision", self.read("ruin"))
        for bad in ({"collision": "box"}, {"mesh_triangles": 1}, {"joints": {"a": [1, 2]}},
                    {"joints": {"a": {"axis": [0, 1, 0], "rotation": [0, 0, 0, 1]}}}, {"joints": {"a": {"spin": [1, 2, 3]}}},
                    {"textures": {"a b": "c"}}, {"colour": 1}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                Scene.save_model_spec(self.s, "ruin", **bad)

    def test_posed_joints_are_kept(self):
        # 0.614: a joint turned as well as moved
        self.write("drone", {"base": "veh_heli"})
        joints = {"rotor": {"position": [0, 1.56, -4.72], "axis": [0, 0, -1]}, "hp_seat": [0, 1, 0]}
        Scene.save_model_spec(self.s, "drone", joints=joints)
        self.assertEqual(self.read("drone")["joints"], joints)

    def test_a_copy_keeps_its_collision_and_swaps_textures(self):
        self.write("hmmwv_idf", {"base": "veh_hmmwv", "copy": True})
        with self.assertRaises(ValueError):
            Scene.save_model_spec(self.s, "hmmwv_idf", "base")
        out = Scene.save_model_spec(self.s, "hmmwv_idf", textures={"veh_hmmwv_body": "idf_body"})
        self.assertEqual(out["spec"]["kind"], "copy")
        self.assertEqual(self.read("hmmwv_idf"), {"base": "veh_hmmwv", "copy": True, "textures": {"veh_hmmwv_body": "idf_body"}})


class TrafficZoneTests(unittest.TestCase):
    def test_settings_and_weights_round_trip_and_delete(self):
        from mercfoundry.editor import content
        with tempfile.TemporaryDirectory() as d:
            mod = Path(d)
            (mod / "encounters").mkdir()
            doc = {"map": "newmap", "load": "map",
                   "traffic": {"air": {"density": 600, "spawn": ["template_drone"], "note": "kept"}},
                   "paths": {"t_air_01": {"points": []}, "other": {"points": []}}}
            (mod / "encounters" / "newmap_drones.json").write_text(json.dumps(doc), encoding="utf-8")
            z = content.traffic_zones(mod, "NEWMAP")[0]
            self.assertEqual((z["zone"], z["routes"], z["spawn"], z["other"]),
                             ("air", 1, [{"template": "template_drone", "weight": 1}], {"note": "kept"}))
            content.save_traffic_zone(mod, "newmap_drones", "air", {"density": 300, "urgency": 10, "spawn": [
                {"template": "template_drone", "weight": 1}, {"template": "template_heli", "weight": 3}]})
            read = lambda: json.loads((mod / "encounters" / "newmap_drones.json").read_text(encoding="utf-8"))  # noqa: E731
            self.assertEqual(read()["traffic"]["air"], {"density": 300, "spawn": [
                "template_drone", {"template": "template_heli", "weight": 3}], "note": "kept", "urgency": 10})
            for bad in ({"density": -1}, {"spawn": [{"template": "civ", "weight": 1}]},
                        {"spawn": [{"template": "template_x", "weight": 16}]}):
                with self.subTest(bad=bad), self.assertRaises(ValueError):
                    content.save_traffic_zone(mod, "newmap_drones", "air", bad)
            out = content.save_traffic_zone(mod, "newmap_drones", "air", {}, delete=True)
            self.assertEqual(out["routes"], 1)
            self.assertEqual(read(), {"map": "newmap", "load": "map", "paths": {"other": {"points": []}}})


class ScriptsPaneTests(unittest.TestCase):
    def test_scripts_saved_checked_and_tools_run(self):
        from mercfoundry.editor import content
        with tempfile.TemporaryDirectory() as d:
            mod = Path(d)
            (mod / "scripts").mkdir()
            (mod / "tools").mkdir()
            (mod / "scripts" / "my_town.lua").write_bytes(b"function my_town_Start()\r\nend\r\n")
            (mod / "tools" / "make_town.py").write_text(
                "import sys\nopen('scripts/my_town.lua', 'w').write('-- made\\n')\nprint('made', *sys.argv[1:])\n",
                encoding="utf-8")
            listed = content.scripts_list(mod)
            self.assertEqual(listed["scripts"], [{"name": "my_town", "size": 31, "tools": ["make_town.py"]}])
            self.assertEqual(content.script_read(mod, "my_town")["source"], "function my_town_Start()\nend\n")
            # saved with its CRLF kept; a call nothing defines is reported
            out = content.script_save(mod, "my_town", "function my_town_Start()\n  Nobody_Has(1)\nend\n", {"Event_Timer"})
            self.assertEqual((mod / "scripts" / "my_town.lua").read_bytes(),
                             b"function my_town_Start()\r\n  Nobody_Has(1)\r\nend\r\n")
            self.assertEqual(len(out["problems"]), 1)
            self.assertIn("Nobody_Has", out["problems"][0])
            self.assertIn("expected", content.script_check(mod, "function x(", set())[0])
            for bad in (("my town", "x"), ("../x", "x"), ("t", "“quoted”")):
                with self.subTest(bad=bad), self.assertRaises(ValueError):
                    content.script_save(mod, *bad, set())
            with self.assertRaises(ValueError):
                content.script_save(mod, "my_town", "x = 1", set(), new=True)
            ran = content.run_tool(mod, "make_town.py", "a 'b c'")
            self.assertEqual((ran["code"], ran["output"].strip()), (0, "made a b c"))
            self.assertEqual((mod / "scripts" / "my_town.lua").read_text(encoding="utf-8"), "-- made\n")
            for bad in ("../x.py", "nope.py"):
                with self.subTest(tool=bad), self.assertRaises(ValueError):
                    content.run_tool(mod, bad)


if __name__ == "__main__":
    unittest.main()
