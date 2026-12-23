import json
import tempfile
import unittest
import unittest.mock
from pathlib import Path

from mercfoundry import dsk, model, modbuild, png, registry, script, texture, world
from mercfoundry.hashing import name_hash
from tests.test_decoders import text_record, world_record
from tests.test_dsk import build
from tests.test_model_import import edit_obj, sample
from tests.test_texture import texture_record

SCRIPT, WORLD, REGISTRY = name_hash("script"), name_hash("world"), name_hash("registry")


def red(w, h):
    return bytes((255, 0, 0, 255)) * (w * h)


class ModBuildTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = Path(self.tmp.name)
        self.data, self.project, self.out = d / "DATAxbox", d / "proj", d / "out"
        self.data.mkdir()
        mr, sr = sample()
        self.mr, self.sr = mr, sr
        tex = texture.encode(texture.replace_image(
            texture.decode(texture_record("tex", 8, 8, 1, texture.DXT1, b"\0" * 32)), 8, 8, red(8, 8)))
        build(self.data / "assets.dsk", [
            (name_hash("mission"), SCRIPT, script.encode(script.new("mission", "x = 1\n"))),
            (name_hash("base_layer"), WORLD, world_record()),
        ])
        build(self.data / "english.dsk", [(name_hash("english"), REGISTRY, text_record())])
        build(self.data / "streamed.dsk", [
            (name_hash("sample"), model.MODEL, mr), (name_hash("sample"), model.SEGMENTS, sr),
            (name_hash("tex"), texture.TEXTURE, tex),
        ])
        build(self.data / "locked.dsk", [(name_hash("sample"), model.MODEL, mr),
                                         (name_hash("sample"), model.SEGMENTS, sr)])
        modbuild.new_project(self.project, "Test")

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, rel, data):
        p = self.project / rel
        p.write_bytes(data if isinstance(data, bytes) else data.encode("utf-8"))

    def records(self, name):
        arc = dsk.Archive(self.out / name)
        return {r.ident: arc.read(r) for r in arc.records}

    def test_new_model(self):
        # models/<name>.new.json + <name>.glb: a model under a new name, on a game model's skeleton
        from mercfoundry import gltf
        from tests.test_gltf_model import write_glb
        m = model.decode(self.mr, self.sr)
        doc, binary = gltf.read(gltf.export(m))
        for n in doc["nodes"]:
            if "mesh" in n:
                n["name"] = "new_" + n["name"]                      # all new pieces
        write_glb(self.project / "models" / "thing.glb", doc, binary)
        self.write("models/thing.new.json", json.dumps({"base": "sample"}))
        result = modbuild.build(self.project, self.data, self.out)
        self.assertTrue(any(c.startswith("model thing: new, from thing.glb on sample's skeleton") for c in result.changes))
        arc = dsk.Archive(self.out / "streamed.dsk")
        recs = {r.kind: arc.read(r) for r in arc.records if r.key == name_hash("thing")}
        new = model.decode(recs[model.MODEL], recs[model.SEGMENTS])
        self.assertEqual(new.name, "thing")
        self.assertEqual(len(new.pieces), len([n for n in doc["nodes"] if "mesh" in n]))   # none of the base's left
        # the base stays as it was
        self.assertEqual(self.records("streamed.dsk")[(name_hash("sample"), model.MODEL)], self.mr)
        for spec, msg in (({"base": "nothere"}, "names no game model"), ({"base": "sample"}, "already has a model")):
            p = self.project / "models"
            for f in p.glob("*"):
                f.unlink()
            name = "sample" if "already" in msg else "thing"
            write_glb(p / f"{name}.glb", doc, binary)
            (p / f"{name}.new.json").write_text(json.dumps(spec))
            with self.assertRaisesRegex(ValueError, msg):
                modbuild.build(self.project, self.data, self.out)

    def test_new_vehicle_keeps_what_bullets_hit(self):
        # 0.598: on a vehicle base the new model's boxes, fitted or its own,
        # take the base's kinds: a body (9) and a hull (6), or one body of 15
        from mercfoundry import collision, gltf
        from tests.test_gltf_model import write_glb
        bare = model.without_collision(self.sr)
        joint = model.decode(self.mr, self.sr).joints[0].name
        box = [((0, 1, 0), (1, 1, 1))]
        two = collision.split_vehicle_boxes(collision.new_block(9, name_hash(joint), box))
        one = collision.new_block(15, name_hash(joint), box)
        hull = collision.body_as_hull(two)[0]                  # a jeep's: a hull body, as retail's
        build(self.data / "streamed.dsk", [
            (name_hash(n), kind, body) for n, block in (("x_veh_heli", two), ("x_veh_lorry", one), ("x_barrel", one),
                                                        ("x_veh_jeep", hull))
            for kind, body in ((model.MODEL, model.renamed(self.mr, n)),
                               (model.SEGMENTS, collision.segments_with_block(bare, block)))])
        doc, binary = gltf.read(gltf.export(model.decode(self.mr, self.sr)))
        for n in doc["nodes"]:
            if "mesh" in n:
                n["name"] = "new_" + n["name"]
        want = {"x_veh_heli": [9, 6], "x_veh_lorry": [15], "x_barrel": [7], "x_veh_jeep": [9, 6]}
        for base in want:
            for how in ({}, {"collision": "boxes", "boxes": [[0, 0, 0, 2, 2, 2]]}):
                name = f"{base}_{'own' if how else 'fitted'}"
                write_glb(self.project / "models" / f"{name}.glb", doc, binary)
                self.write(f"models/{name}.new.json", json.dumps({"base": base, **how}))
        modbuild.build(self.project, self.data, self.out)
        recs = self.records("streamed.dsk")
        for base, materials in want.items():
            for how in ("fitted", "own"):
                key = name_hash(f"{base}_{how}")
                shapes = model.decode(recs[(key, model.MODEL)], recs[(key, model.SEGMENTS)]).collision
                self.assertEqual([s.material for s in shapes], materials, f"{base} {how}")
                self.assertTrue(all(b.material == s.material for s in shapes for b in s.boxes))
                # 0.613: a body as the base's: a convex hull on a jeep (people
                # on foot bumped box bodies into rolling), boxes on the helicopter
                self.assertEqual([s.kind for s in shapes][:1], [5] if base == "x_veh_jeep" else [shapes[0].kind])
                if base == "x_veh_jeep":
                    self.assertTrue(shapes[1].boxes and not shapes[0].boxes)
                    corners = [p for b in shapes[1].boxes for p in b.corners()]
                    self.assertLessEqual(collision.hull_error(shapes[0].planes, corners), collision.HULL_TOLERANCE)
                elif base == "x_veh_heli":
                    self.assertTrue(shapes[0].boxes)

    def test_new_model_poses_joints(self):
        # 0.614: "joints": {"arm": {"position", "axis"}} turns the joint so its
        # local y (what the game spins a rotor about) points along the axis;
        # the file's pieces on it stay where it draws them. The bare [x, y, z]
        # moves the joint and its pieces with it, as before
        from mercfoundry import gltf
        from tests.test_gltf_model import write_glb
        m = model.decode(self.mr, self.sr)
        doc, binary = gltf.read(gltf.export(m))
        for n in doc["nodes"]:
            if "mesh" in n:
                n["name"] = "new_" + n["name"]
        drawn = sorted(tuple(round(c, 5) + 0 for c in v) for p in m.pieces if p.joint == name_hash("arm") for v in p.positions)
        poses = {"posed": {"arm": {"position": [0, 2, -3], "axis": [0, 0, -1]}},
                 "turned": {"arm": {"rotation": [0, 0, 0, 2]}},
                 "moved": {"arm": [0, 2, -3]}}
        for name, joints in poses.items():
            write_glb(self.project / "models" / f"{name}.glb", doc, binary)
            self.write(f"models/{name}.new.json", json.dumps({"base": "sample", "joints": joints}))
        result = modbuild.build(self.project, self.data, self.out)
        recs = self.records("streamed.dsk")

        def built(name):
            nm = model.decode(recs[(name_hash(name), model.MODEL)], recs[(name_hash(name), model.SEGMENTS)])
            rot, pos = model.joint_transforms(nm.joints)[name_hash("arm")]
            pts = sorted(tuple(round(c, 5) + 0 for c in v) for p in nm.pieces if p.joint == name_hash("arm") for v in p.positions)
            return model._qrot(rot, (0.0, 1.0, 0.0)), pos, pts
        for name in ("posed", "turned"):
            axis, pos, pts = built(name)
            self.assertEqual(len(pts), len(drawn))
            for a, b in zip(pts, drawn):                                    # where the file draws them
                self.assertTrue(all(abs(x - y) < 1e-4 for x, y in zip(a, b)), (name, a, b))
        axis, pos, _ = built("posed")
        self.assertTrue(all(abs(x - y) < 1e-5 for x, y in zip(axis, (0, 0, -1))), axis)
        self.assertTrue(all(abs(x - y) < 1e-5 for x, y in zip(pos, (0, 2, -3))), pos)
        axis, pos, _ = built("turned")
        self.assertTrue(all(abs(x - y) < 1e-5 for x, y in zip(axis, (0, 1, 0))), axis)
        self.assertTrue(all(abs(x - y) < 1e-5 for x, y in zip(pos, (5, 0, 0))), pos)
        _, pos, pts = built("moved")                                         # the pieces went with it
        self.assertTrue(all(abs(x - y) < 1e-5 for x, y in zip(pos, (0, 2, -3))), pos)
        self.assertTrue(all(abs(a[i] - b[i] - (0, 2, -3)[i] + (5, 0, 0)[i]) < 1e-4
                            for a, b in zip(pts, drawn) for i in range(3)))
        self.assertIn("model posed: joints posed, its pieces drawn on them (arm)", result.changes)
        for bad, msg in (({"arm": {"axis": [0, 0, 0]}}, "direction"), ({"arm": {"axis": [0, 1, 0], "rotation": [0, 0, 0, 1]}}, "not both"),
                         ({"arm": {"spin": 1}}, "not spin"), ({"arm": {"rotation": [1, 2]}}, "quaternion")):
            self.write("models/posed.new.json", json.dumps({"base": "sample", "joints": bad}))
            with self.assertRaisesRegex(ValueError, msg):
                modbuild.build(self.project, self.data, self.out)

    def test_new_model_keeps_unedited_pieces(self):
        # a file with the base's pieces as exported (p<n> names, untouched, as
        # a reskinned character's): they stay, drawn at every level of detail
        from mercfoundry import gltf
        from tests.test_gltf_model import write_glb
        m = model.decode(self.mr, self.sr)
        doc, binary = gltf.read(gltf.export(m))
        write_glb(self.project / "models" / "same.glb", doc, binary)
        self.write("models/same.new.json", json.dumps({"base": "sample"}))
        modbuild.build(self.project, self.data, self.out)
        arc = dsk.Archive(self.out / "streamed.dsk")
        recs = {r.kind: arc.read(r) for r in arc.records if r.key == name_hash("same")}
        new = model.decode(recs[model.MODEL], recs[model.SEGMENTS])
        self.assertEqual(len(new.pieces), len([n for n in doc["nodes"] if "mesh" in n]))
        lods = 0
        for p in m.pieces:
            lods |= p.lod_mask
        self.assertEqual({p.lod_mask for p in new.pieces}, {lods})

    def test_new_model_shares_a_mod_texture(self):
        # a new model whose material names a texture the mod adds (textures/)
        # loads it wherever the model loads, not only where its maker does
        from mercfoundry import encounters as enc, gltf
        from tests.test_gltf_model import write_glb
        m = model.decode(self.mr, self.sr)
        doc, binary = gltf.read(gltf.export(m))
        for n in doc["nodes"]:
            if "mesh" in n:
                n["name"] = "new_" + n["name"]
        doc["materials"] = [{"name": "shared_tex"}]
        for mesh in doc["meshes"]:
            for prim in mesh["primitives"]:
                prim["material"] = 0
        write_glb(self.project / "models" / "thing.glb", doc, binary)
        self.write("models/thing.new.json", json.dumps({"base": "sample"}))
        (self.project / "textures").mkdir(exist_ok=True)
        (self.project / "textures" / "shared_tex.png").write_bytes(png.encode(4, 4, b"\x80" * 64, 4))
        (self.project / "encounters").mkdir(exist_ok=True)
        self.write("encounters/town.json", json.dumps({"map": "swn", "copy_loads": False, "objects": [
            {"from": "jeep_template", "name": "b0", "position": [0, 0, 0], "set": {"GeometryFile": "thing"}}]}))
        modbuild.build(self.project, self.data, self.out)
        lists = [enc.parse_list(body.decode("latin-1")) for (key, kind), body in self.records("streamed.dsk").items()
                 if kind == name_hash("list") and key == name_hash("town")]
        lists += [enc.parse_list(body.decode("latin-1")) for (key, kind), body in self.records("assets.dsk").items()
                  if kind == name_hash("list") and key == name_hash("town")]
        self.assertTrue(lists)
        self.assertIn("thing", lists[0].get("model", []))
        self.assertIn("shared_tex", lists[0].get("texture", []))

    def test_new_model_loads_a_game_texture_it_names(self):
        # a new model whose material names one of the game's own textures
        # (a tank's track texture) loads it wherever the model loads, even on
        # a map that never loaded the game model drawing it
        from mercfoundry import encounters as enc, gltf
        from tests.test_gltf_model import write_glb
        m = model.decode(self.mr, self.sr)
        doc, binary = gltf.read(gltf.export(m))
        for n in doc["nodes"]:
            if "mesh" in n:
                n["name"] = "new_" + n["name"]
        doc["materials"] = [{"name": "tex"}]
        for mesh in doc["meshes"]:
            for prim in mesh["primitives"]:
                prim["material"] = 0
        write_glb(self.project / "models" / "thing.glb", doc, binary)
        self.write("models/thing.new.json", json.dumps({"base": "sample"}))
        (self.project / "encounters").mkdir(exist_ok=True)
        self.write("encounters/town.json", json.dumps({"map": "swn", "copy_loads": False, "objects": [
            {"from": "jeep_template", "name": "b0", "position": [0, 0, 0], "set": {"GeometryFile": "thing"}}]}))
        modbuild.build(self.project, self.data, self.out)
        lists = [enc.parse_list(body.decode("latin-1")) for arc in ("streamed.dsk", "assets.dsk")
                 for (key, kind), body in self.records(arc).items()
                 if kind == name_hash("list") and key == name_hash("town")]
        self.assertTrue(lists)
        self.assertIn("thing", lists[0].get("model", []))
        self.assertIn("tex", lists[0].get("texture", []))

    def test_factions(self):
        # factions.json renames a faction in the game's text (after the mod's own text)
        self.write("text/t.json", json.dumps({"interface.datapod.mafia": "RUSSIAN MAFIA ", "veh.jeep": "Mafia jeep"}))
        self.write("factions.json", json.dumps({"mafia": {"name": "Yakuza"}}))
        result = modbuild.build(self.project, self.data, self.out)
        self.assertIn("factions: 1 strings renamed", result.changes)
        strings = {}
        for (key, kind), body in self.records("english.dsk").items():
            if kind == REGISTRY:
                strings.update(registry.Registry(body).strings())
        self.assertEqual(strings["interface.datapod.mafia"], "YAKUZA ")
        self.assertEqual(strings["veh.jeep"], "Mafia jeep")                     # not the interface's: kept

    def test_new_map(self):
        # maps/<name>.json: a copy of a game map under a new name, and its level
        from mercfoundry import ucfb
        tern = ucfb.wrap(b"tern", ucfb.pack_chunk(b"NAME", b"blank\0") + ucfb.pack_chunk(b"INFO", b"\0" * 8))
        wrld = ucfb.wrap(b"wrld", ucfb.pack_chunk(b"NAME", b"blank\0") + ucfb.pack_chunk(b"TNAM", b"blank\0"))
        build(self.data / "assets.dsk", [
            (name_hash("mission"), SCRIPT, script.encode(script.new("mission", "x = 1\n"))),
            (name_hash("blank"), SCRIPT, script.encode(script.new("blank", "function ScriptInit()\nend\n"))),
            (name_hash("blank"), name_hash("Terrain"), tern), (name_hash("blank"), WORLD, wrld),
            (name_hash("blank"), name_hash("list"), b"\n[terrain]\n\nload blank\n\n[world]\n\nload blank\n\n[model]\n\nload blankish\n"),
            (name_hash("sw"), name_hash("list"), b"\n[animation]\n\nload walk\n\n[terrain]\n\nload sw\n\n[world]\n\nload sw\n\n"
                                                 b"[model]\n\nload blankish\nload jeep\n"),
        ])
        (self.data / "levels.ini").write_text("[LevelNamesList]\n\nLevelName\tLV_blank\n\n[LV_blank]\nName\t\t\tblank\n"
                                              "Path\t\t\t\\TEST\\\nConfigFile\t\t\\TEST\\blank.ini\n", encoding="latin-1")
        (self.data / "TEST").mkdir()
        (self.data / "TEST" / "blank.ini").write_text("SkyTexture\t\tsky\n", encoding="latin-1")
        (self.project / "maps").mkdir(exist_ok=True)
        self.write("maps/island.json", json.dumps({"from": "blank"}))
        result = modbuild.build(self.project, self.data, self.out)
        self.assertTrue(any(c.startswith("map island: new, from blank") for c in result.changes))
        recs = self.records("assets.dsk")
        self.assertIn(b"NAME\x07\x00\x00\x00island\x00\x00INFO", recs[(name_hash("island"), name_hash("Terrain"))])   # padded
        self.assertIn(b"TNAM", recs[(name_hash("island"), WORLD)])
        self.assertNotIn(b"blank", recs[(name_hash("island"), WORLD)])
        # its own layers, and what free roam (sw) loads but sw's terrain and layers: any template works on it
        self.assertEqual(recs[(name_hash("island"), name_hash("list"))],
                         b"\n[terrain]\n\nload island\n\n[world]\n\nload island\n\n[model]\n\nload blankish\nload jeep\n"
                         b"\n[animation]\n\nload walk\n")
        levels = (self.out / "DATAxbox" / "levels.ini").read_text(encoding="latin-1")
        self.assertIn("LevelName\tLV_blank\nLevelName\tLV_island\n", levels)
        self.assertIn("[LV_island]\nName\t\t\tisland\n", levels)
        self.assertIn("ConfigFile\t\t\\TEST\\island.ini", levels)
        # it runs its own script (blank's config names none, so blank's never ran)
        self.assertEqual((self.out / "DATAxbox" / "TEST" / "island.ini").read_text(encoding="latin-1"),
                         "MainMasterScript\tisland\n\nSkyTexture\t\tsky\n")
        # blank has no Xbox config: its copy gets the terrain's near detail
        # textures (else the game draws a default stipple near the player)
        xbox = (self.out / "DATAxbox" / "TEST" / "island_XBOX.ini").read_text(encoding="latin-1")
        self.assertIn("detailType 2 detail_rock01\n", xbox)
        self.assertIn("layerDetail 0 2\n", xbox)
        self.assertIn("layerDetail 16 1\n", xbox)
        # terrain/<map>.surfaces.json reaches the new map's own config
        (self.project / "terrain").mkdir(exist_ok=True)
        self.write("terrain/island.surfaces.json", json.dumps({"textures": [{"slot": 0, "surface": "dirt"}]}))
        result = modbuild.build(self.project, self.data, self.out)
        self.assertIn("terrainPhysicsType", (self.out / "DATAxbox" / "TEST" / "island.ini").read_text(encoding="latin-1"))
        self.assertTrue(any(c.startswith("surfaces island") for c in result.changes))
        (self.project / "terrain" / "island.surfaces.json").unlink()
        # its master script (its load list loads one of its own name; a missing one hangs the game)
        self.assertEqual(script.decode(recs[(name_hash("island"), SCRIPT)]).source, "function ScriptInit()\nend\n")
        # a mod's own scripts/island.lua wins
        (self.project / "scripts").mkdir(exist_ok=True)
        self.write("scripts/island.lua", "function ScriptInit()\nUi_PrintHudMessage( 'Island' )\nend\n")
        modbuild.build(self.project, self.data, self.out)
        self.assertIn("'Island'", script.decode(self.records("assets.dsk")[(name_hash("island"), SCRIPT)]).source)
        # where you arrive, a message, and the layers that load with it
        (self.project / "scripts" / "island.lua").unlink()
        self.write("maps/island.json", json.dumps({"from": "blank", "start": {"position": [10, 5, -20], "heading": 90},
                                                  "message": "Welcome to the island"}))
        self.write("encounters/isle_camp.json", json.dumps({"map": "island", "load": "map", "objects": [],
                                                            "traffic": {"isle-peds": {"density": 30, "spawn": ["template_civ_a"]}},
                                                            "paths": {"p_isle-peds_01": {"points": [[0, 0, 0], [9, 0, 0]],
                                                                                         "properties": {"width": 3}}}}))
        result = modbuild.build(self.project, self.data, self.out)
        # its traffic zones go in its own config
        self.assertIn("[TrafficZone]\r\nName\t\t\tisle-peds\r\nDensity\t\t\t30\r\nSpawnObject\t\ttemplate_civ_a\r\n",
                      (self.out / "DATAxbox" / "TEST" / "island.ini").read_bytes().decode("latin-1"))
        source = script.decode(self.records("assets.dsk")[(name_hash("island"), SCRIPT)]).source
        self.assertIn("Utility_ReadLevelFile('isle_camp')\nActor_SetPosition('player0', 10.00, 5.00, -20.00)\n"
                      "Actor_SetYaw('player0', 90.0)\nUi_PrintHudMessage('Welcome to the island')\n"
                      # the HUD on again a moment after the start, however it started
                      "Event_RelativeTimer('foundry_island_HudOn', 'b', 1.0)\n"
                      "Event_RelativeTimer('foundry_island_HudOn', 'b', 3.0)\nend\n"
                      "function foundry_island_HudOn()\n", source)
        self.assertIn("Utility_ReadLevelFile('\\\\TEMPLATE\\\\template_vehicles_ch2')", source)
        from mercfoundry import luacheck
        self.assertEqual(luacheck.check(source), [])
        self.assertFalse(any("isle_camp" in w for w in result.warnings))
        self.assertTrue(any("loads with the new map island" in c for c in result.changes))
        # its paths at load are counted: the game's path table hangs when full
        self.assertIn("map island: loads 1 paths of the game's 2047 (isle_camp 1)", result.changes)
        with unittest.mock.patch.object(modbuild.limits, "PATH_TABLE", 1):
            with self.assertRaisesRegex(ValueError, "it loads 1 paths"):
                modbuild.build(self.project, self.data, self.out)
        self.assertFalse(any("path list holds" in w for w in result.warnings))
        with unittest.mock.patch.object(modbuild.limits, "PATH_LIST", 100):     # 0.519: past the path list
            r2 = modbuild.build(self.project, self.data, self.out)
        self.assertTrue(any("map island: 1 paths at load; the game's path list holds 100" in w for w in r2.warnings))
        # and its traffic routes (t_/p_ paths) against the game's 1,024
        self.assertIn("map island: 1 traffic routes of the game's 4096 (isle_camp 1)", result.changes)
        with unittest.mock.patch.object(modbuild.limits, "ROUTE_CAP", 0):
            result = modbuild.build(self.project, self.data, self.out)
        self.assertTrue(any("never join their zones" in w for w in result.warnings))
        # "scripts": a mod script run after the master script's own set-up
        self.write("scripts/isle_events.lua", "function isle_events_Start()\nend\n")
        self.write("maps/island.json", json.dumps({"from": "blank", "message": "Welcome to the island",
                                                  "scripts": ["isle_events"]}))
        result = modbuild.build(self.project, self.data, self.out)
        self.assertFalse([w for w in result.warnings if "isle_events.lua is new" in w])
        recs = self.records("assets.dsk")
        source = script.decode(recs[(name_hash("island"), SCRIPT)]).source
        self.assertIn("Ui_PrintHudMessage('Welcome to the island')\nUtility_LoadUtilityScript('isle_events')\n"
                      "if isle_events_Start then isle_events_Start() end\n"
                      "Event_RelativeTimer('foundry_island_HudOn', 'b', 1.0)\n", source)
        self.assertEqual(luacheck.check(source), [])
        self.assertIn(b"load isle_events", recs[(name_hash("island"), name_hash("list"))])
        self.write("maps/island.json", json.dumps({"from": "blank", "scripts": ["isle_nothing"]}))
        with self.assertRaisesRegex(ValueError, "no script isle_nothing"):
            modbuild.build(self.project, self.data, self.out)
        (self.project / "scripts" / "isle_events.lua").unlink()
        self.write("maps/island.json", json.dumps({"from": "blank"}))
        # its radar (PDA map and minimap): textures/rdr<map>.png cut into the
        # 16 x 16 tiles the game draws, named in its config
        img = bytearray(512 * 512 * 4)
        for y in range(512):
            for x in range(512):
                img[(y * 512 + x) * 4:(y * 512 + x) * 4 + 4] = bytes((x // 2, y // 2, 0, 255))
        (self.project / "textures").mkdir(exist_ok=True)
        (self.project / "textures" / "rdrisland.png").write_bytes(png.encode(512, 512, bytes(img)))
        result = modbuild.build(self.project, self.data, self.out)
        self.assertTrue(any("radar rdrisland from textures/rdrisland.png (256 tiles)" in c for c in result.changes))
        self.assertFalse(any(c.startswith("texture rdrisland") for c in result.changes))
        conf = (self.out / "DATAxbox" / "TEST" / "island.ini").read_text(encoding="latin-1")
        self.assertTrue(conf.startswith("RadarTexture\trdrisland\n"))
        tiles = self.records("streamed.dsk")
        self.assertNotIn((name_hash("rdrisland"), texture.TEXTURE), tiles)
        t = texture.decode(tiles[(name_hash("rdrisland_x15y2"), texture.TEXTURE)])
        self.assertEqual((t.width, t.height, t.mips, t.format), (32, 32, 1, texture.DXT1))
        r, g, b, _ = t.rgba()[2][:4]          # its top-left pixel: column 15 x 32, row 2 x 32
        self.assertEqual((abs(r - 240) < 8, abs(g - 32) < 8), (True, True))
        self.write("maps/island.json", json.dumps({"from": "blank", "radar": "rdrnowhere"}))
        (self.project / "textures" / "rdrisland.png").unlink()
        with self.assertRaisesRegex(ValueError, "the game has no radar rdrnowhere"):
            modbuild.build(self.project, self.data, self.out)
        self.write("maps/island.json", json.dumps({"from": "blank"}))
        # maps/<name>/boundaries.json: zones in the map's own lineregion record
        # (blank has none here: one is made)
        from mercfoundry import aidata
        sea = {"points": [[0, 19, 0], [100, 19, 0], [100, 19, 100], [0, 19, 100]],
               "properties": {"type": "water", "height": "19"}}
        (self.project / "maps" / "island").mkdir()
        self.write("maps/island/boundaries.json", json.dumps({"boundaries": {"island_sea": sea}}))
        result = modbuild.build(self.project, self.data, self.out)
        doc = aidata.to_json(self.records("assets.dsk")[(name_hash("island"), name_hash("lineregion"))], "lineregion")
        names = [n for t, n, _ in aidata.items(doc) if t == "lrg_"]
        self.assertEqual(names, ["island_sea"])
        self.write("maps/blank.json", json.dumps({"from": "blank"}))
        with self.assertRaisesRegex(ValueError, "already a map"):
            modbuild.build(self.project, self.data, self.out)

    def test_new_map_leaves_out_scenery_and_skies(self):
        # "loads_like" sw copies sw's list but not what only sw's own layer
        # draws (and only that), nor skies its own config doesn't name
        from mercfoundry import ucfb

        def layer(name, objs):
            strings = sorted({name} | {s for o in objs for s in [o["model"], o["template"]] + sum(o["properties"], [])})
            return world.from_json({"format": "mercfoundry-world-1", "name": name, "strings": strings, "chunks": [
                {"tag": "NAME"}, {"tag": "TABL"}] + [dict(o, tag="inst") for o in objs]})
        prop = {"model": "sample", "template": "", "properties": []}
        tern = ucfb.wrap(b"tern", ucfb.pack_chunk(b"NAME", b"blank\0") + ucfb.pack_chunk(b"INFO", b"\0" * 8))
        wrld = ucfb.wrap(b"wrld", ucfb.pack_chunk(b"NAME", b"blank\0") + ucfb.pack_chunk(b"TNAM", b"blank\0"))
        recs = [
            (name_hash("blank"), name_hash("Terrain"), tern), (name_hash("blank"), WORLD, wrld),
            (name_hash("blank"), SCRIPT, script.encode(script.new("blank", "x = 1\n"))),
            (name_hash("blank"), name_hash("list"), b"\n[world]\n\nload blank\n\n[texture]\n\nload skyother\nload sky\n"),
            (name_hash("sw"), name_hash("list"), b"\n[world]\n\nload sw\n\n[model]\n\nload sample\nload coded\n\n"
                                                 b"[texture]\n\nload tex\nload tex_nm\nload effect\n"),
            (name_hash("sw"), WORLD, layer("sw", [prop])),
        ]
        build(self.data / "assets.dsk", recs)
        (self.data / "levels.ini").write_text("[LevelNamesList]\n\nLevelName\tLV_blank\n\n[LV_blank]\nName\t\t\tblank\n"
                                              "Path\t\t\t\\TEST\\\nConfigFile\t\t\\TEST\\blank.ini\n", encoding="latin-1")
        (self.data / "TEST").mkdir()
        (self.data / "TEST" / "blank.ini").write_text("SkyTexture\t\tsky\n", encoding="latin-1")
        (self.data / "TEST" / "other.ini").write_text("SkyTexture\t\tskyother\n", encoding="latin-1")
        (self.project / "maps").mkdir(exist_ok=True)
        self.write("maps/island.json", json.dumps({"from": "blank"}))
        result = modbuild.build(self.project, self.data, self.out)
        loads = self.records("assets.dsk")[(name_hash("island"), name_hash("list"))].decode("latin-1")
        # sample is only sw's scenery: it and the textures only it draws go; a
        # model no object names (the code's) and a texture no model draws stay
        self.assertNotIn("load sample", loads)
        self.assertNotIn("load tex\n", loads)
        self.assertNotIn("load tex_nm", loads)
        self.assertIn("load coded", loads)
        self.assertIn("load effect", loads)
        # another level's sky goes; the one its config names stays
        self.assertNotIn("skyother", loads)
        self.assertIn("load sky\n", loads)
        self.assertTrue(any("not sw's scenery: 1 models, 2 textures" in c for c in result.changes))
        total = [c for c in result.changes if "its list loads" in c]
        self.assertEqual(len(total), 1, result.changes)
        self.assertNotIn("MB of textures", " ".join(result.warnings))
        with unittest.mock.patch.object(modbuild.limits, "MAP_TEXTURE_BUDGET", -1):
            result = modbuild.build(self.project, self.data, self.out)
        self.assertTrue(any("MB of textures" in w for w in result.warnings), result.warnings)
        self.assertTrue(any("doesn't load the skies skyother" in c for c in result.changes))
        # a template that draws it (spawnable anywhere) keeps it
        recs.append((name_hash("template_vehicles"), WORLD,
                     layer("template_vehicles", [dict(prop, template="template_thing")])))
        build(self.data / "assets.dsk", recs)
        modbuild.build(self.project, self.data, self.out)
        loads = self.records("assets.dsk")[(name_hash("island"), name_hash("list"))].decode("latin-1")
        self.assertIn("load sample", loads)
        self.assertIn("load tex\n", loads)

    def test_new_map_templates(self):
        # "templates": copies of templates a new map doesn't load, with the
        # templates they name unless every map has them, and only their loads
        from mercfoundry import ucfb

        def layer(name, objs):
            return world.from_json({"format": "mercfoundry-world-1", "name": name, "strings": [], "chunks": [
                {"tag": "NAME"}, {"tag": "TABL"}] + [dict(o, tag="inst") for o in objs]})
        tank = {"model": "sample", "template": "template_tank",
                "properties": [["GeometryFile", "sample"], ["weapon_A", "template_wep_big"],
                               ["RiderOccupant_A", "template_allies_driver"], ["weapon_B", "template_wep_small"]]}
        tern = ucfb.wrap(b"tern", ucfb.pack_chunk(b"NAME", b"blank\0") + ucfb.pack_chunk(b"INFO", b"\0" * 8))
        wrld = ucfb.wrap(b"wrld", ucfb.pack_chunk(b"NAME", b"blank\0") + ucfb.pack_chunk(b"TNAM", b"blank\0"))
        build(self.data / "assets.dsk", [
            (name_hash("blank"), name_hash("Terrain"), tern), (name_hash("blank"), WORLD, wrld),
            (name_hash("blank"), SCRIPT, script.encode(script.new("blank", "x = 1\n"))),
            (name_hash("blank"), name_hash("list"), b"\n[world]\n\nload blank\n"),
            (name_hash("template_vehicles_ch3"), WORLD, layer("template_vehicles_ch3", [tank])),
            (name_hash("template_vehicles_ch3"), name_hash("list"),
             b"\n[world]\n\nload template_vehicles_ch3\n\n[model]\n\nload sample\nload other\n\n"
             b"[texture]\n\nload tex\nload other_tex\n"),
            (name_hash("template_special"), WORLD, layer("template_special", [
                {"model": "", "template": "template_wep_big", "properties": [["ammo", "big"]]}])),
            (name_hash("template_humans"), WORLD, layer("template_humans", [
                {"model": "", "template": "template_allies_driver", "properties": []}])),
            (name_hash("template_vehicles_ch2"), WORLD, layer("template_vehicles_ch2", [
                {"model": "", "template": "template_wep_small", "properties": []}])),
        ])
        (self.data / "levels.ini").write_text("[LevelNamesList]\n\nLevelName\tLV_blank\n\n[LV_blank]\nName\t\t\tblank\n"
                                              "Path\t\t\t\\TEST\\\nConfigFile\t\t\\TEST\\blank.ini\n", encoding="latin-1")
        (self.data / "TEST").mkdir()
        (self.data / "TEST" / "blank.ini").write_text("SkyTexture\t\tsky\n", encoding="latin-1")
        (self.project / "maps").mkdir(exist_ok=True)
        self.write("maps/island.json", json.dumps({"from": "blank", "loads_like": None, "templates": ["template_tank"]}))
        result = modbuild.build(self.project, self.data, self.out)
        recs = self.records("assets.dsk")
        objs = list(world.iter_objects(recs[(name_hash("island_templates"), WORLD)]))
        # what it names comes too, but not what every map loads already
        # (the level loader's template layers, and ch2 from the map's script)
        self.assertEqual([o["name"] for o in objs], ["template_tank", "template_wep_big"])
        self.assertEqual(list(objs[0]["properties"][0]), ["GeometryFile", "sample"])
        loads = recs[(name_hash("island_templates"), name_hash("list"))].decode("latin-1")
        self.assertIn("[world]\n\nload island_templates\n", loads)
        self.assertIn("load sample\n", loads)
        self.assertIn("load tex\n", loads)
        self.assertNotIn("other", loads)
        self.assertIn("Utility_ReadLevelFile('island_templates')",
                      script.decode(recs[(name_hash("island"), SCRIPT)]).source)
        self.assertTrue(any("1 templates in island_templates (and 1 they name: template_wep_big)" in c
                            for c in result.changes))
        # one every map has isn't copied
        self.write("maps/island.json", json.dumps({"from": "blank", "loads_like": None,
                                                  "templates": ["template_allies_driver"]}))
        result = modbuild.build(self.project, self.data, self.out)
        self.assertNotIn((name_hash("island_templates"), WORLD), self.records("assets.dsk"))
        self.assertTrue(any("1 templates load on every map already, not copied (template_allies_driver)" in c
                            for c in result.changes))
        self.write("maps/island.json", json.dumps({"from": "blank", "loads_like": None, "templates": ["template_nothing"]}))
        with self.assertRaisesRegex(ValueError, "no game template named 'template_nothing'"):
            modbuild.build(self.project, self.data, self.out)
        # a copy under a name of its own, even of one every map has, with its
        # own properties; and a "map" rule changing the map's copies only
        self.write("maps/island.json", json.dumps({"from": "blank", "loads_like": None, "templates": [
            "template_tank",
            {"template": "template_allies_driver", "as": "template_island_driver", "set": {"GeometryFile": "sample"}}]}))
        (self.project / "objects").mkdir(exist_ok=True)
        self.write("objects/island.json", json.dumps([
            {"map": "island", "model": "sample", "set": {"armour": "7"}},
            {"map": "island", "template": "template_wep_small", "set": {"ammo": "1"}}]))
        result = modbuild.build(self.project, self.data, self.out)
        recs = self.records("assets.dsk")
        objs = {o["name"]: dict(o["properties"]) for o in
                world.iter_objects(recs[(name_hash("island_templates"), WORLD)])}
        self.assertEqual(set(objs), {"template_tank", "template_wep_big", "template_island_driver"})
        self.assertEqual(objs["template_island_driver"]["GeometryFile"], "sample")
        self.assertEqual(objs["template_tank"]["armour"], "7")          # the rule, on the copy
        self.assertEqual(objs["template_island_driver"]["armour"], "7")
        # the game's templates stay as they were
        for lay in ("template_vehicles_ch3", "template_humans"):
            for o in world.iter_objects(recs[(name_hash(lay), WORLD)]):
                self.assertNotIn("armour", dict(o["properties"]))
        # an object placed from the copy's name (built before the copies are):
        # the game template with the copy's properties, under its name
        (self.project / "encounters").mkdir(exist_ok=True)
        self.write("encounters/isle_things.json", json.dumps({"map": "island", "load": "map", "objects": [
            {"from": "template_island_driver", "name": "isle_guard_1", "position": [1, 2, 3], "yaw": 0}]}))
        result = modbuild.build(self.project, self.data, self.out)
        placed = {o["name"]: dict(o["properties"]) for o in
                  world.iter_objects(self.records("assets.dsk")[(name_hash("isle_things"), WORLD)])}
        self.assertEqual(placed["isle_guard_1"]["GeometryFile"], "sample")
        loads = self.records("assets.dsk")[(name_hash("isle_things"), name_hash("list"))].decode("latin-1")
        self.assertIn("load sample", loads)
        (self.project / "encounters" / "isle_things.json").unlink()
        # template_wep_small loads on every map: not copied, so the rule warns
        self.assertTrue(any("objects/island.json: \"map\": island: no template island copies matches "
                            "'template_wep_small'" in w for w in result.warnings))
        for bad, msg in (({"template": "template_tank", "set": {"a": 1}}, "\"set\" needs \"as\""),
                         ({"template": "template_tank", "as": "tank2"}, "isn't a template name"),
                         ({"template": "template_tank", "as": "template_wep_big"}, "already has an object")):
            self.write("maps/island.json", json.dumps({"from": "blank", "loads_like": None, "templates": [bad]}))
            with self.assertRaisesRegex(ValueError, msg):
                modbuild.build(self.project, self.data, self.out)
        self.write("maps/island.json", json.dumps({"from": "blank", "loads_like": None}))
        self.write("objects/island.json", json.dumps([{"map": "island", "model": "sample", "move": [0, 1, 0]}]))
        with self.assertRaisesRegex(ValueError, "can't move, copy or remove"):
            modbuild.build(self.project, self.data, self.out)
        (self.project / "objects" / "island.json").unlink()
        # "template_overrides": a template the game spawns by name (support,
        # the shop) spawns as the map's own there: a property set makes a copy
        # (template_<map>_<rest>), a name uses that template; the master
        # script tells Foundry Console
        self.write("maps/island.json", json.dumps({"from": "blank", "loads_like": None, "template_overrides": {
            "template_allies_driver": {"GeometryFile": "sample"},
            "template_tank": "template_allies_driver"}}))
        result = modbuild.build(self.project, self.data, self.out)
        recs = self.records("assets.dsk")
        objs = {o["name"]: dict(o["properties"]) for o in
                world.iter_objects(recs[(name_hash("island_templates"), WORLD)])}
        self.assertEqual(objs["template_island_allies_driver"]["GeometryFile"], "sample")
        master = script.decode(recs[(name_hash("island"), SCRIPT)]).source
        self.assertIn("Foundry_MapTemplate('template_allies_driver', 'template_island_allies_driver')", master)
        self.assertIn("Foundry_MapTemplate('template_tank', 'template_allies_driver')", master)
        self.assertLess(master.index("function ScriptInit()"), master.index("Foundry_MapTemplate("))
        self.assertTrue(any("2 game templates spawn with the map's own properties there" in c for c in result.changes))
        for bad, msg in (({"template_nothing": {"a": "1"}}, "no template 'template_nothing'"),
                         ({"template_tank": "template_nothing"}, "no template 'template_nothing'"),
                         ({"template_tank": {}}, "no properties"),
                         ({"tank": {"a": "1"}}, "isn't a template name")):
            self.write("maps/island.json", json.dumps({"from": "blank", "loads_like": None, "template_overrides": bad}))
            with self.assertRaisesRegex(ValueError, msg):
                modbuild.build(self.project, self.data, self.out)
        # "any_captive": the master script turns the game's switch on there
        self.write("maps/island.json", json.dumps({"from": "blank", "loads_like": None, "any_captive": True}))
        result = modbuild.build(self.project, self.data, self.out)
        master = script.decode(self.records("assets.dsk")[(name_hash("island"), SCRIPT)]).source
        self.assertLess(master.index("function ScriptInit()"), master.index("Foundry_MapCaptives(TRUE)"))
        self.assertTrue(any("any subdued human counts as a captive" in c for c in result.changes))
        self.write("maps/island.json", json.dumps({"from": "blank", "loads_like": None, "any_captive": "yes"}))
        with self.assertRaisesRegex(ValueError, "true or false"):
            modbuild.build(self.project, self.data, self.out)
        # layers gated on a contract ("until" / "after"): an outpost that changes hands
        lua = modbuild._gates_lua("foundry_island_", {"outpost": {"until": "sw_sk22", "names": ["g1"], "zones": ["z1"]},
                                                      "held": {"after": "sw_sk22", "names": [], "zones": []}})
        self.assertIn("['outpost'] = { untilc = 'sw_sk22', afterc = nil, names = { 'g1' }, zones = { 'z1' } }", lua)
        self.assertIn("for i, n in g.names do if Utility_DoesActorExist(n) then Actor_Remove(n) end end", lua)
        from mercfoundry import luacheck
        self.assertEqual(luacheck.check(lua), [])
        src = modbuild.map_script("island", {}, ["outpost", "camp"], gates={"outpost": {"until": "sw_sk22"}})
        self.assertIn("if foundry_island_GateOpen('outpost') then Utility_ReadLevelFile('outpost') "
                      "foundry_island_GateLoaded['outpost'] = 1 end", src)
        self.assertIn("Utility_ReadLevelFile('camp')", src)
        self.assertIn("foundry_island_Gates()", src)
        # "collateral_fines": false: no fine for deaths the player causes there
        self.write("maps/island.json", json.dumps({"from": "blank", "loads_like": None, "collateral_fines": False}))
        modbuild.build(self.project, self.data, self.out)
        master = script.decode(self.records("assets.dsk")[(name_hash("island"), SCRIPT)]).source
        self.assertLess(master.index("function ScriptInit()"), master.index("Foundry_MapFines(FALSE)"))
        self.write("maps/island.json", json.dumps({"from": "blank", "loads_like": None, "collateral_fines": "no"}))
        with self.assertRaisesRegex(ValueError, "collateral_fines"):
            modbuild.build(self.project, self.data, self.out)
        # 0.443: "allied_fines": false, no money lost for killing the Allies there
        self.write("maps/island.json", json.dumps({"from": "blank", "loads_like": None, "allied_fines": False}))
        modbuild.build(self.project, self.data, self.out)
        master = script.decode(self.records("assets.dsk")[(name_hash("island"), SCRIPT)]).source
        self.assertLess(master.index("function ScriptInit()"), master.index("Foundry_MapAlliedFines(FALSE)"))
        self.assertNotIn("Foundry_MapFines(FALSE)", master)
        self.assertEqual(luacheck.check(master), [])
        self.write("maps/island.json", json.dumps({"from": "blank", "loads_like": None, "allied_fines": "no"}))
        with self.assertRaisesRegex(ValueError, "allied_fines"):
            modbuild.build(self.project, self.data, self.out)
        # 0.474: "player": {"airstrike_reaction": false}: no duck near airstrikes there
        self.write("maps/island.json", json.dumps({"from": "blank", "loads_like": None,
                                                   "player": {"airstrike_reaction": False}}))
        modbuild.build(self.project, self.data, self.out)
        master = script.decode(self.records("assets.dsk")[(name_hash("island"), SCRIPT)]).source
        self.assertLess(master.index("function ScriptInit()"), master.index("Foundry_MapAirstrikeReaction(FALSE)"))
        self.assertEqual(luacheck.check(master), [])
        for bad in ({"airstrike_reaction": "no"}, {"duck": False}, False):
            self.write("maps/island.json", json.dumps({"from": "blank", "loads_like": None, "player": bad}))
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "\"player\""):
                modbuild.build(self.project, self.data, self.out)
        # 0.486: "ai": {"airstrike_reaction": false}: no one ducks there
        self.write("maps/island.json", json.dumps({"from": "blank", "loads_like": None,
                                                   "ai": {"airstrike_reaction": False}}))
        modbuild.build(self.project, self.data, self.out)
        master = script.decode(self.records("assets.dsk")[(name_hash("island"), SCRIPT)]).source
        self.assertLess(master.index("function ScriptInit()"), master.index("Foundry_MapAirstrikeReaction(FALSE, TRUE)"))
        self.assertNotIn("Foundry_MapAi(", master)
        self.assertEqual(luacheck.check(master), [])
        self.write("maps/island.json", json.dumps({"from": "blank", "loads_like": None,
                                                   "ai": {"airstrike_reaction": "no"}}))
        with self.assertRaisesRegex(ValueError, "airstrike_reaction"):
            modbuild.build(self.project, self.data, self.out)
        # 0.483: "civilian_deaths": per-faction scales of a civilian kill's mood change
        self.write("maps/island.json", json.dumps({"from": "blank", "loads_like": None,
                                                   "civilian_deaths": {"allies": 0, "mafia": 0}}))
        modbuild.build(self.project, self.data, self.out)
        master = script.decode(self.records("assets.dsk")[(name_hash("island"), SCRIPT)]).source
        self.assertLess(master.index("function ScriptInit()"), master.index("Foundry_MapCivilianMood(0, 1, 0, 1)"))
        self.assertEqual(luacheck.check(master), [])
        for bad in ({"nk": 0}, {"allies": -1}, {"allies": True}, {}):
            self.write("maps/island.json", json.dumps({"from": "blank", "loads_like": None, "civilian_deaths": bad}))
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "civilian_deaths"):
                modbuild.build(self.project, self.data, self.out)
        # 0.500: "fog": the world fog's colour and range there (Foundry_MapFog)
        self.write("maps/island.json", json.dumps({"from": "blank", "loads_like": None,
                                                   "fog": {"colour": [190, 196, 200], "start": 600, "end": 1400}}))
        result = modbuild.build(self.project, self.data, self.out)
        master = script.decode(self.records("assets.dsk")[(name_hash("island"), SCRIPT)]).source
        self.assertLess(master.index("function ScriptInit()"), master.index("Foundry_MapFog(190, 196, 200, 600, 1400)"))
        self.assertEqual(luacheck.check(master), [])
        self.assertTrue(any("fog 190 196 200, clear to 600, full at 1400" in c for c in result.changes))
        self.write("maps/island.json", json.dumps({"from": "blank", "loads_like": None, "fog": {"off": True}}))
        modbuild.build(self.project, self.data, self.out)
        master = script.decode(self.records("assets.dsk")[(name_hash("island"), SCRIPT)]).source
        self.assertIn("Foundry_MapFog(FALSE)", master)
        for bad in ({"colour": [300, 0, 0], "start": 1, "end": 2}, {"colour": [1, 2, 3], "start": 500, "end": 400},
                    {"colour": [1, 2], "start": 1, "end": 2}, {"off": True, "start": 5}, {"far": 1}, "grey"):
            self.write("maps/island.json", json.dumps({"from": "blank", "loads_like": None, "fog": bad}))
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "fog"):
                modbuild.build(self.project, self.data, self.out)
        # 0.621: "cycle": the map's day and night (Foundry_SkyCycle), its presets checked
        self.write("maps/island.json", json.dumps({"from": "blank", "loads_like": None}))
        sky = {"presets": {"noon": {"AmbientRGB": "90 90 90"}, "dark": {"AmbientRGB": "10 10 20"}},
               "cycle": {"hours": {"6": "noon", "20": {"preset": "dark", "night": 1}}}, "decline": {"grey": 0.5}}
        self.write("sky/island.json", json.dumps(sky))
        result = modbuild.build(self.project, self.data, self.out)
        master = script.decode(self.records("assets.dsk")[(name_hash("island"), SCRIPT)]).source
        self.assertLess(master.index("function ScriptInit()"),
                        master.index("Foundry_SkyCycle('m 48;s 9;h 6 1 noon 0 1 1 0 0 0 0 0 0 0 0 0;h 20 1 dark 1 "))
        self.assertEqual(luacheck.check(master), [])
        self.assertTrue(any("day and night, a day in 48 minutes" in c for c in result.changes))
        sky["cycle"]["hours"]["20"] = "darkest"
        self.write("sky/island.json", json.dumps(sky))
        with self.assertRaisesRegex(ValueError, "no preset 'darkest'"):
            modbuild.build(self.project, self.data, self.out)
        sky["cycle"]["hours"]["20"], sky["glow"] = "dark", ["not_a_texture"]
        self.write("sky/island.json", json.dumps(sky))
        with self.assertRaisesRegex(ValueError, "no texture 'not_a_texture'"):
            modbuild.build(self.project, self.data, self.out)
        (self.project / "sky/island.json").unlink()
        # 0.472: "ai": the AI scheduler's time a frame and the dead kept there
        self.write("maps/island.json", json.dumps({"from": "blank", "loads_like": None,
                                                   "ai": {"budget_ms": 12, "bodies": 40}}))
        result = modbuild.build(self.project, self.data, self.out)
        master = script.decode(self.records("assets.dsk")[(name_hash("island"), SCRIPT)]).source
        self.assertLess(master.index("function ScriptInit()"), master.index("Foundry_MapAi(12, 40)"))
        self.assertEqual(luacheck.check(master), [])
        self.assertTrue(any("AIs get 12 ms a frame" in c and "40 dead stay" in c for c in result.changes))
        # 0.617: the kept dead asleep far off, and civilians' the last to go
        self.write("maps/island.json", json.dumps({"from": "blank", "loads_like": None, "ai": {
            "bodies": 40, "bodies_asleep": 600, "bodies_last": "civilians"}}))
        result = modbuild.build(self.project, self.data, self.out)
        master = script.decode(self.records("assets.dsk")[(name_hash("island"), SCRIPT)]).source
        self.assertIn("Foundry_MapAi(0, 40, 600, TRUE)", master)
        self.assertTrue(any("600 asleep far off, civilians' the last to go" in c for c in result.changes))
        # 0.473: "ai" "hibernation": every squad member on the map, unless its layer says otherwise
        self.write("maps/island.json", json.dumps({"from": "blank", "loads_like": None, "ai": {"hibernation": 700}}))
        (self.project / "encounters").mkdir(exist_ok=True)
        squad = {"name": "E", "points": {"A": [[0, 0, 0]]}, "squads": [{"name": "S", "points": ["A"], "members": [
            {"from": "template_tank", "name": "isle_hib_1", "position": [0, 0, 0]}]}]}
        self.write("encounters/isle_hib.json", json.dumps({"map": "island", "load": "map", "encounters": [squad]}))
        self.write("encounters/isle_hib2.json", json.dumps({"map": "island", "load": "map", "hibernation": "default",
                                                            "encounters": [dict(squad, name="F", squads=[dict(
                                                                squad["squads"][0], members=[dict(
                                                                    squad["squads"][0]["members"][0], name="isle_hib_2")])])]}))
        result = modbuild.build(self.project, self.data, self.out)
        placed = {o["name"]: dict(o["properties"]) for lay in ("isle_hib", "isle_hib2") for o in
                  world.iter_objects(self.records("assets.dsk")[(name_hash(lay), WORLD)])}
        self.assertEqual(placed["isle_hib_1"].get("hibernationdistance"), "700")
        self.assertNotIn("hibernationdistance", placed["isle_hib_2"])
        self.assertFalse(any("Foundry_MapAi" in c for c in result.changes))
        for f in ("isle_hib", "isle_hib2"):
            (self.project / "encounters" / f"{f}.json").unlink()
        for bad in ({"bodies_asleep": 50}, {"bodies": 9, "bodies_asleep": 0}, {"bodies": 9, "bodies_last": "nk"},
                    {"budget_ms": 80}, {"bodies": -1}, {"bodies": 2.5}, {"speed": 1}, {"hibernation": 9}, 5):
            self.write("maps/island.json", json.dumps({"from": "blank", "loads_like": None, "ai": bad}))
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "\"ai\""):
                modbuild.build(self.project, self.data, self.out)
        # "shop_url": the PDA shop's address bar there
        self.write("maps/island.json", json.dumps({"from": "blank", "loads_like": None,
                                                   "shop_url": "www.island-shop.com/%s"}))
        modbuild.build(self.project, self.data, self.out)
        master = script.decode(self.records("assets.dsk")[(name_hash("island"), SCRIPT)]).source
        self.assertIn("Foundry_ShopUrl('www.island-shop.com/%s')", master)
        for bad in ("www.island-shop.com/", "www.a-very-long-shop-name.com/%s", "a%s%s"):
            self.write("maps/island.json", json.dumps({"from": "blank", "loads_like": None, "shop_url": bad}))
            with self.assertRaisesRegex(ValueError, "shop_url"):
                modbuild.build(self.project, self.data, self.out)
        # "relations": the map's faction moods, kept and put back on the game's maps
        self.write("maps/island.json", json.dumps({"from": "blank", "loads_like": None, "relations": {
            "mafia": {"civ": "hostile", "allies": "friendly"}, "allies": {"civ": -30}}}))
        modbuild.build(self.project, self.data, self.out)
        recs = self.records("assets.dsk")
        master = script.decode(recs[(name_hash("island"), SCRIPT)]).source
        self.assertIn("Faction_SetRelation('mafia', 'civ', -80)", master)
        self.assertIn("Faction_SetRelation('mafia', 'allies', 60)", master)
        self.assertIn("Faction_SetRelation('allies', 'civ', -30)", master)
        self.assertIn("Utility_WriteNumberToScribbleMemory('foundry_rel_keep_mafia_civ', Faction_GetRelation('mafia', 'civ'))", master)
        self.assertLess(master.index("foundry_island_Relations()"), master.index("function foundry_island_HudOn()"))
        from mercfoundry import missions
        layers = missions.layers_script([], relations=missions.map_relations("m", {"relations": {"mafia": {"civ": "hostile"}}}))
        self.assertIn("Faction_SetRelation('mafia', 'civ', Utility_ReadNumberFromScribbleMemory('foundry_rel_keep_mafia_civ'))", layers)
        for bad in ({"mafia": {"civilians": "hostile"}}, {"mafia": {"civ": "angry"}}, {"mafia": {"mafia": "hostile"}}):
            self.write("maps/island.json", json.dumps({"from": "blank", "loads_like": None, "relations": bad}))
            with self.assertRaises(ValueError):
                modbuild.build(self.project, self.data, self.out)

    def test_map_text(self):
        # text/*.json with "map": the game's text stays; the new map's own
        # goes in beside it, and the map's master script asks Foundry
        # Console to show it there
        from mercfoundry import ucfb
        tern = ucfb.wrap(b"tern", ucfb.pack_chunk(b"NAME", b"blank\0") + ucfb.pack_chunk(b"INFO", b"\0" * 8))
        wrld = ucfb.wrap(b"wrld", ucfb.pack_chunk(b"NAME", b"blank\0") + ucfb.pack_chunk(b"TNAM", b"blank\0"))
        build(self.data / "assets.dsk", [
            (name_hash("blank"), name_hash("Terrain"), tern), (name_hash("blank"), WORLD, wrld),
            (name_hash("blank"), SCRIPT, script.encode(script.new("blank", "function ScriptInit()\nx = 1\nend\n"))),
            (name_hash("blank"), name_hash("list"), b"\n[world]\n\nload blank\n"),
        ])
        (self.data / "levels.ini").write_text("[LevelNamesList]\n\nLevelName\tLV_blank\n\n[LV_blank]\nName\t\t\tblank\n"
                                              "Path\t\t\t\\TEST\\\nConfigFile\t\t\\TEST\\blank.ini\n", encoding="latin-1")
        (self.data / "TEST").mkdir()
        (self.data / "TEST" / "blank.ini").write_text("SkyTexture\t\tsky\n", encoding="latin-1")
        (self.project / "maps").mkdir(exist_ok=True)
        self.write("maps/island.json", json.dumps({"from": "blank", "loads_like": None}))
        (self.project / "text").mkdir(exist_ok=True)
        self.write("text/island.json", json.dumps({"map": "island", "strings": {
            "veh.jeep": "Island Jeep", "island.new": "Only here"}}))
        result = modbuild.build(self.project, self.data, self.out)
        self.assertTrue(any("2 strings of island's own" in c for c in result.changes), result.changes)
        arc = dsk.Archive(self.out / "english.dsk")
        strings = registry.Registry(arc.read(arc.records[0])).strings()
        self.assertEqual(strings["veh.jeep"], "Jeep")                         # the game's, as it was
        self.assertEqual(strings["veh.jeep.foundry_map_island"], "Island Jeep")
        self.assertEqual(strings["island.new"], "Only here")
        recs = self.records("assets.dsk")
        lua = script.decode(recs[(name_hash("foundry_maptext_island"), SCRIPT)]).source
        self.assertIn("'veh.jeep', 'veh.jeep.foundry_map_island',", lua)
        self.assertIn("if not Foundry_MapText then return 0 end", lua)
        master = script.decode(recs[(name_hash("island"), SCRIPT)]).source
        self.assertIn("function ScriptInit()\nUtility_LoadUtilityScript('foundry_maptext_island')\nfoundry_MapText()\n",
                      master)
        self.assertIn("load foundry_maptext_island", recs[(name_hash("island"), name_hash("list"))].decode("latin-1"))
        # "hud_textures": the HUD draws the map's own art there (loaded with it)
        self.write("textures/isle_flags.png", png.encode(8, 8, red(8, 8)))
        self.write("maps/island.json", json.dumps({"from": "blank", "loads_like": None,
                                                  "hud_textures": {"tex": "isle_flags"}}))
        modbuild.build(self.project, self.data, self.out)
        recs = self.records("assets.dsk")
        lua = script.decode(recs[(name_hash("foundry_maptext_island"), SCRIPT)]).source
        self.assertIn("tFoundryMapHud = {\n'tex', 'isle_flags',\n}", lua)
        self.assertIn("if not Foundry_MapTexture then return 0 end", lua)
        self.assertIn("foundry_MapText()\nfoundry_MapHud()\n", script.decode(recs[(name_hash("island"), SCRIPT)]).source)
        self.assertIn("load isle_flags", recs[(name_hash("island"), name_hash("list"))].decode("latin-1"))
        self.write("maps/island.json", json.dumps({"from": "blank", "loads_like": None,
                                                  "hud_textures": {"tex": "nothing"}}))
        with self.assertRaisesRegex(ValueError, "no texture named 'nothing'"):
            modbuild.build(self.project, self.data, self.out)
        # 0.469: "portraits": a bank's (or speaker's) picture beside its voiced subtitles
        self.write("maps/island.json", json.dumps({"from": "blank", "loads_like": None,
                                                  "portraits": {"isle_boss": "isle_flags"}}))
        result = modbuild.build(self.project, self.data, self.out)
        self.assertTrue(any("1 speakers' portraits beside their subtitles (isle_boss)" in c for c in result.changes),
                        result.changes)
        self.assertTrue(any("no voiced line on island has speaker or bank 'isle_boss'" in w for w in result.warnings))
        arc = dsk.Archive(self.out / "english.dsk")
        strings = registry.Registry(arc.read(arc.records[0])).strings()
        self.assertEqual(strings["interface.subtitleportrait.isle_boss"], "isle_flags")
        recs = self.records("assets.dsk")
        self.assertIn("load isle_flags", recs[(name_hash("island"), name_hash("list"))].decode("latin-1"))
        for bad, msg in (({"Abu Khalil": "isle_flags"}, "isn't a speaker"), ({"isle_boss": "nope"}, "no texture named"),
                         (["isle_flags"], "\"portraits\" is")):
            self.write("maps/island.json", json.dumps({"from": "blank", "loads_like": None, "portraits": bad}))
            with self.assertRaisesRegex(ValueError, msg):
                modbuild.build(self.project, self.data, self.out)
        self.write("maps/island.json", json.dumps({"from": "blank", "loads_like": None}))
        self.write("text/island.json", json.dumps({"map": "sw", "strings": {"veh.jeep": "x"}}))
        with self.assertRaisesRegex(ValueError, "isn't a mod's new map"):
            modbuild.build(self.project, self.data, self.out)

    def test_map_rule_on_a_game_map(self):
        # "map": <a game map>: only the layers its load list loads
        build(self.data / "assets.dsk", [
            (name_hash("mission"), SCRIPT, script.encode(script.new("mission", "x = 1\n"))),
            (name_hash("base_layer"), WORLD, world_record()),
            (name_hash("other_layer"), WORLD, world_record()),
            (name_hash("sw"), name_hash("list"), b"\n[world]\n\nload base_layer\n"),
        ])
        name = next(world.iter_objects(world_record()))["name"]
        (self.project / "objects").mkdir(exist_ok=True)
        self.write("objects/r.json", json.dumps([{"map": "sw", "name": name, "set": {"mark": "1"}}]))
        modbuild.build(self.project, self.data, self.out)
        recs = self.records("assets.dsk")
        self.assertEqual(dict(next(world.iter_objects(recs[(name_hash("base_layer"), WORLD)]))["properties"])["mark"], "1")
        self.assertNotIn("mark", dict(next(world.iter_objects(recs[(name_hash("other_layer"), WORLD)]))["properties"]))
        self.write("objects/r.json", json.dumps([{"map": "nowhere", "name": name, "set": {"mark": "1"}}]))
        with self.assertRaisesRegex(ValueError, "neither a game map nor a mod's new map"):
            modbuild.build(self.project, self.data, self.out)

    def test_copied_model(self):
        # "copy": the base as it is under a new name, drawing the mod's texture;
        # wherever it's loaded, its textures are too
        self.write("textures/tex2.png", png.encode(8, 8, red(8, 8)))
        self.write("models/guy.new.json", json.dumps({"base": "sample", "copy": True, "textures": {"tex": "tex2"}}))
        build(self.data / "assets.dsk", [
            (name_hash("mission"), SCRIPT, script.encode(script.new("mission", "x = 1\n"))),
            (name_hash("base_layer"), WORLD, world_record()),
            (name_hash("sw"), name_hash("list"), b"\n[model]\n\nload sample\nload guy\n\n[texture]\n\nload tex\n"),
        ])
        result = modbuild.build(self.project, self.data, self.out)
        self.assertIn("model guy: a copy of sample, drawing tex as tex2", result.changes)
        arc = dsk.Archive(self.out / "streamed.dsk")
        recs = {r.kind: arc.read(r) for r in arc.records if r.key == name_hash("guy")}
        new = model.decode(recs[model.MODEL], recs[model.SEGMENTS])
        base = model.decode(self.mr, self.sr)
        self.assertEqual(new.name, "guy")
        self.assertEqual(len(new.pieces), len(base.pieces))
        self.assertEqual(new.joints, base.joints)
        self.assertEqual(len(new.collision), len(base.collision))
        self.assertEqual(model.texture_hashes(recs[model.SEGMENTS]), [name_hash("tex2")])
        self.assertEqual(self.records("streamed.dsk")[(name_hash("sample"), model.SEGMENTS)], self.sr)  # base unchanged
        loads = self.records("assets.dsk")[(name_hash("sw"), name_hash("list"))].decode("latin-1")
        self.assertIn("load tex2", loads)
        # models/guy.glb edits the copy (as it would a game model), and the
        # copy's textures hold on the pieces it edits
        from mercfoundry import gltf
        from tests.test_gltf_model import write_glb
        doc, binary = gltf.read(gltf.export(base))
        nodes = [n for n in doc["nodes"] if "mesh" in n]
        nodes[0]["name"] = "decal_" + nodes[0]["name"]                  # one piece added
        write_glb(self.project / "models" / "guy.glb", doc, binary)
        result = modbuild.build(self.project, self.data, self.out)
        self.assertTrue(any(c.startswith("model guy (a copy): ") and "1 added" in c for c in result.changes),
                        result.changes)
        arc = dsk.Archive(self.out / "streamed.dsk")
        recs = {r.kind: arc.read(r) for r in arc.records if r.key == name_hash("guy")}
        self.assertNotIn(name_hash("tex"), model.texture_hashes(recs[model.SEGMENTS]))
        self.assertEqual(self.records("streamed.dsk")[(name_hash("sample"), model.SEGMENTS)], self.sr)
        # 0.356: "locked": true also puts it in locked.dsk (retail's vehicles
        # are in both), as the build ends: the glb's edit included
        build(self.data / "locked.dsk", [(name_hash("other"), model.MODEL, self.mr)])
        (self.data.parent / "vehicles.ini").write_text("[ALL]\nKeepVehicle other\n")
        self.write("models/guy.new.json", json.dumps({"base": "sample", "copy": True, "textures": {"tex": "tex2"},
                                                      "locked": True}))
        result = modbuild.build(self.project, self.data, self.out)
        self.assertIn("model guy: also in locked.dsk", result.changes)
        # 0.597: and kept in vehicles.ini, beside DATAxbox
        self.assertIn("KeepVehicle guy", (self.out / "vehicles.ini").read_text())
        locked = dsk.Archive(self.out / "locked.dsk")
        lrecs = {r.kind: locked.read(r) for r in locked.records if r.key == name_hash("guy")}
        arc = dsk.Archive(self.out / "streamed.dsk")
        srecs = {r.kind: arc.read(r) for r in arc.records if r.key == name_hash("guy")}
        self.assertEqual(lrecs, srecs)
        (self.data / "locked.dsk").unlink()
        self.write("models/guy.new.json", json.dumps({"base": "sample", "copy": True, "textures": {"tex": "tex2"}}))
        (self.project / "models" / "guy.glb").unlink()
        for spec, msg in (({"base": "sample", "copy": True, "textures": {"nope": "tex2"}}, "doesn't draw a texture named 'nope'"),
                          ({"base": "sample", "copy": True, "textures": {"tex": "missing"}}, "no texture named 'missing'")):
            self.write("models/guy.new.json", json.dumps(spec))
            with self.assertRaisesRegex(ValueError, msg):
                modbuild.build(self.project, self.data, self.out)

    def test_rule_wheels_and_break_up_pieces_load(self):
        # a rule giving an object wheels or helicopter break-up pieces: its
        # layer's list loads those models too (a Hilux's wheels were invisible)
        build(self.data / "assets.dsk", [
            (name_hash("mission"), SCRIPT, script.encode(script.new("mission", "x = 1\n"))),
            (name_hash("base_layer"), WORLD, world_record()),
            (name_hash("base_layer"), name_hash("list"), b"\n[world]\n\nload base_layer\n\n[model]\n\nload jeep_model\n"),
        ] + [(name_hash(m), model.MODEL, b"") for m in ("hilux", "hilux_wheel", "global_invisible", "thrown_round")])
        (self.project / "objects").mkdir(exist_ok=True)
        self.write("objects/hilux.json", json.dumps([{"template": "jeep_template", "set": {
            "GeometryFile": "hilux", "geometrynamewheel": "hilux_wheel", "geometryNameRuinA": "global_invisible",
            "GeometryFileDependent": "thrown_round"}}]))
        modbuild.build(self.project, self.data, self.out)
        loads = self.records("assets.dsk")[(name_hash("base_layer"), name_hash("list"))].decode("latin-1")
        for m in ("hilux", "hilux_wheel", "global_invisible", "thrown_round"):
            self.assertIn(f"load {m}\n", loads)
        # a model that exists nowhere is refused: a character drawn with the
        # game's stand-in corrupted memory once it woke (a mod's number cards)
        self.write("objects/hilux.json", json.dumps([{"template": "jeep_template", "set": {"GeometryFile": "no_such_model"}}]))
        with self.assertRaisesRegex(ValueError, "no_such_model .*don't exist|don't exist.*no_such_model"):
            modbuild.build(self.project, self.data, self.out)

    def test_defend_post_marker_in_the_missions_layer(self):
        # 0.479: a defend "post" point gives the mission's own layer a marker there
        (self.project / "encounters").mkdir(exist_ok=True)
        (self.project / "missions").mkdir(exist_ok=True)
        self.write("encounters/sw_sk20.json", json.dumps({"map": "swn", "objects": [
            {"from": "jeep_template", "name": "sk20_rep", "position": [0, 0, 0]}]}))
        self.write("missions/sw_sk20.json", json.dumps({"objectives": [
            {"type": "defend", "text": "Film", "targets": ["sk20_rep"], "seconds": 45, "on_foot": True,
             "post": [12, 3, 40], "watch": [12, 3, 80], "back_in": False}]}))
        from mercfoundry.modbuild import _run
        steps = tuple(s for s in _run.STEPS if s is not _run._apply_missions)   # (the fixture has no mission scripts)
        from mercfoundry import missions as _ms
        # 0.479: a marker copied from retail's journalist's filming spot (the fixture's jeep stands in)
        with unittest.mock.patch.object(_run, "STEPS", steps), \
                unittest.mock.patch.object(_ms, "POST_MARKER_FROM", "jeep_template"):
            modbuild.build(self.project, self.data, self.out)
        recs = self.records("assets.dsk")
        paths = [v for (k, kind), v in recs.items() if k == name_hash("sw_sk20") and b"foundry_post_sw_sk20_1" in v]
        self.assertTrue(paths, [kind for (k, kind) in recs if k == name_hash("sw_sk20")])
        # 0.592: in an "unnamed" layer too (Lifeline's follower had no marker: written without its name)
        self.write("encounters/sw_sk20.json", json.dumps({"map": "swn", "unnamed": True, "objects": [
            {"from": "jeep_template", "name": "sk20_rep", "named": True, "position": [0, 0, 0]},
            {"from": "jeep_template", "name": "sk20_crate", "position": [5, 0, 0]}]}))
        with unittest.mock.patch.object(_run, "STEPS", steps), \
                unittest.mock.patch.object(_ms, "POST_MARKER_FROM", "jeep_template"):
            modbuild.build(self.project, self.data, self.out)
        body = b"".join(v for (k, kind), v in self.records("assets.dsk").items() if k == name_hash("sw_sk20"))
        self.assertIn(b"foundry_post_sw_sk20_1", body)
        self.assertNotIn(b"sk20_crate", body)

    def test_layer_name_limit(self):
        # more names than the game's named-object table can take are refused
        # (a full table hangs it); "unnamed" scenery is fine
        objs = [{"from": "jeep_template", "name": f"b{i}", "position": [i, 0, 0]}
                for i in range(modbuild.MAX_LAYER_NAMES + 1)]
        (self.project / "encounters").mkdir(exist_ok=True)
        self.write("encounters/town.json", json.dumps({"map": "swn", "objects": objs}))
        with self.assertRaisesRegex(ValueError, "named-object table"):
            modbuild.build(self.project, self.data, self.out)
        self.write("encounters/town.json", json.dumps({"map": "swn", "unnamed": True, "objects": objs}))
        modbuild.build(self.project, self.data, self.out)
        # 0.463: an object's "named": true keeps its name in an unnamed layer
        # (a script removes it: Gaza's intact landmarks once their ruins are in)
        objs[0]["named"] = True
        self.write("encounters/town.json", json.dumps({"map": "swn", "unnamed": True, "objects": objs}))
        modbuild.build(self.project, self.data, self.out)
        arc = dsk.Archive(self.out / "assets.dsk")
        rec = next(arc.read(r) for r in arc.records if r.kind == WORLD and r.key == name_hash("town"))
        names = [inst["name"] for inst in world.iter_objects(rec)]
        self.assertEqual(names[0], "b0")
        self.assertEqual(set(names[1:]), {""})
        objs[0]["named"] = "yes"
        self.write("encounters/town.json", json.dumps({"map": "swn", "unnamed": True, "objects": objs}))
        with self.assertRaisesRegex(ValueError, "\"named\" is true or false"):
            modbuild.build(self.project, self.data, self.out)

    def test_rule_new_model(self):
        # a rule giving an object another model (GeometryFile): the fixture's
        # word (jeep_model) isn't its geometry's (jeep.msh), so it's the kind
        # of thing the game knows it as and stays, as retail's soldier
        # (allies_hum_soldier drawing allies_hum_mgsoldier)
        self.write("objects/o.json", json.dumps({"template": "jeep_template", "set": {"GeometryFile": "foundry_crate"}}))
        modbuild.build(self.project, self.data, self.out)
        arc = dsk.Archive(self.out / "assets.dsk")
        rec = next(arc.read(r) for r in arc.records if r.kind == WORLD)
        inst = next(world.iter_objects(rec))
        self.assertEqual(inst["model"], "jeep_model")
        self.assertIn(("GeometryFile", "foundry_crate"), [tuple(p) for p in inst["properties"]])

    def test_model_word_follows_only_geometry(self):
        crate = {"model": "barrel", "properties": [["GeometryFile", "barrel"]]}
        modbuild._apply_rule(crate, {"set": {"GeometryFile": "foundry_crate"}})
        self.assertEqual(crate["model"], "foundry_crate")                 # the word named its geometry
        soldier = {"model": "allies_hum_soldier", "properties": [["GeometryFile", "allies_hum_mgsoldier"]]}
        modbuild._apply_rule(soldier, {"set": {"GeometryFile": "newmap_allies_hum_mgsoldier"}})
        self.assertEqual(soldier["model"], "allies_hum_soldier")          # the kind: kept (shots hit it)
        self.assertTrue(modbuild.model_word_follows({"model": "x", "properties": []}))

    def test_interior_follow_camera(self):
        from mercfoundry import luacheck, missions
        doc = {"interiors": {"allies": {"guard": {"position": [1, 2, 3]}, "room": {"position": [10, 0, 10], "heading": 90},
                                        "leaders": ["boss"],
                                        "camera": {"bounds": [[5, 0, 5], [15, 0, 13]], "distance": 2}}}}
        one = missions.interiors("maps/newmap.json", "newmap", doc)["allies"]
        fw = one["follow"]
        self.assertEqual((fw["distance"], fw["height"], fw["look"], fw["bounds"]), (2.0, 2.1, 1.3, [5.3, 5.3, 14.7, 12.7]))
        self.assertAlmostEqual(fw["facing"][0], 1.0)                      # heading 90: facing +x
        text = modbuild.map_script("newmap", {}, [], contacts=True, inside={"allies": one})
        self.assertEqual(luacheck.check(text), [])
        self.assertIn("follow = { dist = 2.00, up = 2.10, look = 1.30, fx = 1.0000, fz = 0.0000, x0 = 5.30, z0 = 5.30, x1 = 14.70, z1 = 12.70 }", text)
        self.assertIn("if h.follow then foundry_newmap_HqFollowOn(h) return end", text)
        self.assertIn("Event_RelativeTimer('foundry_newmap_HqFollow', 'b', 0.033)", text)
        self.assertNotIn("math.", text)                                  # the game's Lua has no math library
        # eased, looking at the chest (not the feet: it framed knees and boots)
        self.assertIn("Camera_SetInterestPosition(l[1], l[2], l[3])", text)
        # trailing: keeps its own side of the player, pulled to the distance (following his facing swung it)
        self.assertIn("tx, tz = x + dx / l * fw.dist, z + dz / l * fw.dist", text)
        self.assertNotIn("Camera_MoveToPosition", text)
        # the HUD back on every way out and on the map's start (0.241 lost it for good)
        rel = text[text.index("function foundry_newmap_HqRelease()"):]
        self.assertIn("foundry_newmap_HqHud(true, 'out of the HQ')", rel[:rel.index("if not foundry_newmap_HqHeld then return end")])
        self.assertIn("Ui_EnableHud(TRUE)", text[:text.index("\nend\n")])
        # "fixed": the 0.231 camera at its spot
        doc["interiors"]["allies"]["camera"] = {"mode": "fixed", "position": [12, 2, 12]}
        self.assertIsNone(missions.interiors("maps/newmap.json", "newmap", doc)["allies"]["follow"])
        for bad in ({"mode": "orbit"}, {"distance": 20}, {"bounds": [[1, 1]]}, {"bounds": [[1, 1], [1.2, 1.2]]}):
            doc["interiors"]["allies"]["camera"] = bad
            with self.assertRaises(ValueError):
                missions.interiors("maps/newmap.json", "newmap", doc)

    def test_sky(self):
        # sky/<map>.json: the base sky and atmosphere presets in the map's level config files
        (self.data / "levels.ini").write_text("[LV_SW]\r\nName\t\tSW\r\nConfigFile\t\t\\SW\\SW.ini\r\n", encoding="latin-1")
        (self.data / "SW").mkdir()
        (self.data / "SW" / "SW.ini").write_bytes(b"SkyTexture\t\tskySummer\r\nFogRGBA\t\t1 2 3 4\r\n\r\n[SoundAmbience]\r\n")
        (self.data / "SW" / "SW_XBOX.ini").write_bytes(b"[atmosphere]\r\nName\t\tsummer1\r\nRainChance\t0.0\r\n")
        (self.project / "sky").mkdir(exist_ok=True)
        self.write("sky/sw.json", json.dumps({"base": {"FogRGBA": "9 9 9 9"},
                                              "presets": {"summer1": {"RainChance": "1"},
                                                          "storm": {"copy": "summer1", "SnowChance": "1"}}}))
        result = modbuild.build(self.project, self.data, self.out)
        config = (self.out / "DATAxbox" / "SW" / "SW.ini").read_bytes().decode("latin-1")
        xbox = (self.out / "DATAxbox" / "SW" / "SW_XBOX.ini").read_bytes().decode("latin-1")
        self.assertIn("FogRGBA\t\t9 9 9 9", config)
        self.assertIn("RainChance\t\t1", xbox)
        self.assertIn("Name\t\tstorm\r\nRainChance\t\t0.0\r\nSnowChance\t\t1", xbox)
        self.assertTrue(any(c.startswith("sky sw: ") for c in result.changes))
        self.write("sky/nowhere.json", "{}")
        with self.assertRaises(ValueError):
            modbuild.build(self.project, self.data, self.out)

    def test_lua_checked(self):
        # a mod's scripts are checked as the game's Lua 5.0 will compile them
        self.write("scripts/mission.lua", "if x then\n  y = #t\nend\n")
        self.write("scripts/brand_new.lua", "Not_A_Game_Function(1)\nEvent_X('helper', 'b')\n")
        # 0.548: a script the game can't compile fails the build
        with self.assertRaises(ValueError) as cm:
            modbuild.build(self.project, self.data, self.out)
        self.assertIn("script mission: line 2: unexpected character '#' (the length operator # came with Lua 5.1; "
                      "use table.getn)", str(cm.exception))
        self.write("scripts/mission.lua", "local " + ", ".join(f"a{i}" for i in range(201)) + "\n")
        with self.assertRaisesRegex(ValueError, "script mission: line 1: the script's main chunk has 201 local "
                                                "variables at once: Lua 5.0 allows 200"):
            modbuild.build(self.project, self.data, self.out)
        self.write("scripts/mission.lua", "if x then\n  y = table.getn(t)\nend\n")
        result = modbuild.build(self.project, self.data, self.out)
        self.assertIn("script brand_new: line 1: calls Not_A_Game_Function, which nothing defines "
                      "(not this script, not the game's)", result.warnings)
        self.assertIn("script brand_new: line 2: an event calls back helper, which nothing defines", result.warnings)
        self.write("scripts/brand_new.lua", "function helper() end\n")
        result = modbuild.build(self.project, self.data, self.out)
        self.assertFalse([w for w in result.warnings if w.startswith("script brand_new: line")])

    def test_empty_project_writes_nothing(self):
        result = modbuild.build(self.project, self.data, self.out)
        self.assertEqual(result.written, [])
        self.assertTrue((self.out / "foundry-mod.json").exists())

    def test_big_texture_warns(self):
        # 1024x1024 opaque builds as DXT1 with mips, about 699 KB: over retail's 512 KB
        self.write("textures/big_tex.png", png.encode(1024, 1024, red(1024, 1024), 4))
        self.write("textures/small_tex.png", png.encode(256, 256, red(256, 256), 4))
        result = modbuild.build(self.project, self.data, self.out)
        big = [w for w in result.warnings if "main heap" in w]
        self.assertEqual(len(big), 1, result.warnings)
        self.assertIn("textures/big_tex.png", big[0])

    def test_edge_wall_positions(self):
        # a 1024-cell map spans x -4096..4088, z -4088..4096: walls just outside, every 128 m or less
        walls = modbuild.edge_wall_positions(1024)
        self.assertEqual(len(walls), 4 * 64)
        t = modbuild.EDGE_HALF[2]
        north = sorted(x for x, z, yaw in walls if z == 4096 + t)
        east = sorted(z for x, z, yaw in walls if x == 4088 + t)
        self.assertEqual(len(north), 64)
        self.assertEqual(len(east), 64)
        self.assertTrue(all(yaw == 90.0 for x, z, yaw in walls if x == 4088 + t))
        self.assertLessEqual(max(b - a for a, b in zip(north, north[1:])), modbuild.EDGE_STEP)
        # each wall reaches its neighbour: no gap between them
        self.assertGreaterEqual(2 * modbuild.EDGE_HALF[0], max(b - a for a, b in zip(north, north[1:])))
        self.assertLess(north[0] - modbuild.EDGE_HALF[0], -4096)
        self.assertGreater(north[-1] + modbuild.EDGE_HALF[0], 4088)

    def test_everything(self):
        self.write("text/t.json", json.dumps({"veh.jeep": "Buggy", "veh.boat": "Boat"}))
        self.write("scripts/mission.lua", "x = 2\r\n")
        self.write("scripts/brand_new.lua", "y = 1\n")
        self.write("objects/o.json", json.dumps({"template": "jeep_template",
                                                 "set": {"Faction": "Allies", "hitPoints": "999"}}))
        self.write("textures/tex.png", png.encode(8, 8, bytes((0, 0, 255, 255)) * 64, 4))
        self.write("textures/new_tex.png", png.encode(4, 4, bytes((0, 255, 0, 128)) * 16, 4))
        obj, _ = model.to_obj(model.decode(self.mr, self.sr), 0)
        self.write("models/sample.obj", edit_obj(obj, lambda n, x, y, z: (x, y + 1, z) if n.startswith("p000") else (x, y, z)))

        result = modbuild.build(self.project, self.data, self.out)
        self.assertEqual(sorted(result.written), ["assets.dsk", "english.dsk", "locked.dsk", "streamed.dsk"])

        strings = registry.Registry(self.records("english.dsk")[(name_hash("english"), REGISTRY)]).strings()
        self.assertEqual((strings["veh.jeep"], strings["veh.boat"]), ("Buggy", "Boat"))

        assets = self.records("assets.dsk")
        self.assertEqual(script.decode(assets[(name_hash("mission"), SCRIPT)]).source, "x = 2\n")
        self.assertEqual(script.decode(assets[(name_hash("brand_new"), SCRIPT)]).source, "y = 1\n")
        inst = [c for c in world.to_json(assets[(name_hash("base_layer"), WORLD)])["chunks"] if c["tag"] == "inst"][0]
        self.assertIn(["Faction", "Allies"], inst["properties"])
        self.assertIn(["hitPoints", "999"], inst["properties"])

        streamed = self.records("streamed.dsk")
        self.assertEqual(texture.decode(streamed[(name_hash("tex"), texture.TEXTURE)]).rgba()[2][:4], bytes((0, 0, 255, 255)))
        new_tex = texture.decode(streamed[(name_hash("new_tex"), texture.TEXTURE)])
        self.assertEqual((new_tex.name, new_tex.format_name), ("new_tex", "DXT3"))
        for archive in ("streamed.dsk", "locked.dsk"):
            recs = self.records(archive)
            m = model.decode(recs[(name_hash("sample"), model.MODEL)], recs[(name_hash("sample"), model.SEGMENTS)])
            self.assertAlmostEqual(m.pieces[0].positions[0][1], 1.0, places=3)  # moved up from 0
            self.assertNotEqual(recs[(name_hash("sample"), model.SEGMENTS)], self.sr)

        summary = json.loads((self.out / "foundry-mod.json").read_text())
        self.assertEqual(summary["name"], "Test")

    def test_only_changed_archives_and_cleanup(self):
        self.write("text/t.json", json.dumps({"veh.jeep": "Buggy"}))
        modbuild.build(self.project, self.data, self.out)
        self.assertEqual(sorted(p.name for p in self.out.glob("*.dsk")), ["english.dsk"])
        (self.project / "text" / "t.json").unlink()
        self.write("scripts/mission.lua", "x = 3\n")
        modbuild.build(self.project, self.data, self.out)
        self.assertEqual(sorted(p.name for p in self.out.glob("*.dsk")), ["assets.dsk"])

    def test_unchanged_values_write_nothing(self):
        self.write("text/t.json", json.dumps({"veh.jeep": "Jeep"}))
        self.write("objects/o.json", json.dumps({"template": "jeep_template", "set": {"Faction": "China"}}))
        self.assertEqual(modbuild.build(self.project, self.data, self.out).written, [])

    def test_requires_newer_toolkit(self):
        meta = json.loads((self.project / "mod.json").read_text(encoding="utf-8"))
        (self.project / "mod.json").write_text(json.dumps({**meta, "requires": "99.0"}), encoding="utf-8")
        with self.assertRaises(ValueError) as cm:
            modbuild.build(self.project, self.data, self.out)
        self.assertIn("needs Mercenaries Foundry 99.0 or newer", str(cm.exception))
        (self.project / "mod.json").write_text(json.dumps({**meta, "requires": "0.1"}), encoding="utf-8")
        modbuild.build(self.project, self.data, self.out)

    def test_remove_object(self):
        self.write("objects/o.json", json.dumps({"template": "jeep_template", "remove": True}))
        result = modbuild.build(self.project, self.data, self.out)
        self.assertIn("objects jeep_template: 1 instances removed", result.changes)
        self.assertTrue(any("scripts that use it by name" in w for w in result.warnings))
        doc = world.to_json(self.records("assets.dsk")[(name_hash("base_layer"), WORLD)])
        # Its place in the layer is kept (saved games know objects by place),
        # as an invisible, unnamed location marker.
        insts = [c for c in doc["chunks"] if c.get("tag") == "inst"]
        self.assertEqual([(c["model"], c["template"]) for c in insts], [("global_location", "")])
        self.assertIn(["objectType", "location"], insts[0]["properties"])
        self.write("objects/o.json", json.dumps({"template": "jeep_template", "remove": True, "turn": 5}))
        with self.assertRaises(ValueError):
            modbuild.build(self.project, self.data, self.out)

    def test_errors(self):
        self.write("objects/o.json", json.dumps({"template": "nothing_like_this", "set": {"a": "b"}}))
        with self.assertRaises(ValueError):
            modbuild.build(self.project, self.data, self.out)
        (self.project / "objects" / "o.json").unlink()
        self.write("models/missing.obj", "o p000\nv 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n")
        with self.assertRaises(ValueError):
            modbuild.build(self.project, self.data, self.out)

    def test_write_modified_keeps_untouched_records(self):
        arc = dsk.Archive(self.data / "streamed.dsk")
        rec = arc.records[2]
        dsk.write_modified(arc, self.out / "x.dsk", {rec.ident: b"new"}, [(1, 2, b"added")])
        out = dsk.Archive(self.out / "x.dsk")
        self.assertEqual(out.read(out.records[0]), arc.read(arc.records[0]))
        self.assertEqual(out.read(out.records[2]), b"new")
        self.assertEqual(out.read(out.records[3]), b"added")
        with self.assertRaises(ValueError):
            dsk.write_modified(arc, self.out / "y.dsk", add=[(rec.key, rec.kind, b"dup")])

class TravelPilotSetTests(unittest.TestCase):
    def test_travel_and_return_set(self):
        # 0.476: a travel or return pilot's "set" goes on its copy (a model of the mod's own)
        from types import SimpleNamespace
        from mercfoundry.modbuild import contracts
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "maps").mkdir()
            (root / "maps" / "isle.json").write_text(json.dumps({
                "travel": [{"map": "sw", "position": [1, 2, 3], "set": {"GeometryFile": "isle_pilot"}}],
                "return": {"position": [4, 5, 6], "set": {"GeometryFile": "isle_pilot2"}}}))
            out = contracts._travel_pilots(SimpleNamespace(), root, modbuild.BuildResult()
                                           if hasattr(modbuild, "BuildResult") else SimpleNamespace(changes=[], warnings=[]))
            sets = {actor: obj.get("set") for actor, _, obj in out}
            self.assertEqual(sets["foundry_travel_isle_1"], {"GeometryFile": "isle_pilot"})
            self.assertEqual(sets["foundry_return_isle"], {"GeometryFile": "isle_pilot2"})
            (root / "maps" / "isle.json").write_text(json.dumps({
                "travel": [{"map": "sw", "position": [1, 2, 3], "set": ["GeometryFile"]}]}))
            with self.assertRaisesRegex(ValueError, "travel 1: \"set\""):
                contracts._travel_pilots(SimpleNamespace(), root, SimpleNamespace(changes=[], warnings=[]))


class SpeakerNameTests(unittest.TestCase):
    def test_speaker_names_are_the_maps_own_text(self):
        from unittest import mock
        from types import SimpleNamespace
        from mercfoundry.modbuild import contracts
        data = SimpleNamespace(new_maps={"gaza"})
        result = SimpleNamespace(warnings=[])
        key = "interface.subtitlename.par"
        with mock.patch.object(contracts, "_map_strings") as per_map,                 mock.patch.object(contracts, "_set_strings") as everywhere:
            contracts._speaker_names(data, "missions/a.json", "gaza_allies1", "gaza", {key: "Colonel :"}, result)
            per_map.assert_called_once_with(data, "gaza", {key: "Colonel :"}, "missions/a.json")
            # the same name again on the map is fine; another clashes
            contracts._speaker_names(data, "missions/b.json", "gaza_allies2", "gaza", {key: "Colonel :"}, result)
            with self.assertRaises(ValueError) as e:
                contracts._speaker_names(data, "missions/c.json", "gaza_china1", "gaza", {key: "Imam :"}, result)
            self.assertIn("gaza_allies2", str(e.exception))
            # another map may name the bank its own way; a game map's changes it everywhere, with a warning
            contracts._speaker_names(data, "missions/d.json", "sw_china9", "sw", {key: "Imam :"}, result)
            everywhere.assert_called_once()
            self.assertTrue(result.warnings)



if __name__ == "__main__":
    unittest.main()


class SeveralModsTests(ModBuildTests):
    """Mods built together, in load order."""

    def second(self):
        p = Path(self.tmp.name) / "proj2"
        modbuild.new_project(p, "Second")
        return p

    def test_text_from_both_mods(self):
        self.write("text/t.json", json.dumps({"veh.jeep": "Buggy"}))
        p2 = self.second()
        (p2 / "text" / "t.json").write_text(json.dumps({"veh.boat": "Raft"}), encoding="utf-8")
        result = modbuild.build([self.project, p2], self.data, self.out, name="Both")
        strings = registry.Registry(self.records("english.dsk")[(name_hash("english"), REGISTRY)]).strings()
        self.assertEqual((strings["veh.jeep"], strings["veh.boat"]), ("Buggy", "Raft"))
        self.assertFalse([w for w in result.warnings if w.startswith("conflict")])
        meta = json.loads((self.out / "foundry-mod.json").read_text(encoding="utf-8"))
        self.assertEqual((meta["name"], meta["sources"]), ("Both", ["Test", "Second"]))

    def test_same_script_replaced_is_a_conflict(self):
        self.write("scripts/mission.lua", "x = 2\n")
        p2 = self.second()
        (p2 / "scripts" / "mission.lua").write_text("x = 3\n", encoding="utf-8")
        result = modbuild.build([self.project, p2], self.data, self.out)
        rec = self.records("assets.dsk")[(name_hash("mission"), SCRIPT)]
        self.assertEqual(script.decode(rec).source, "x = 3\n")
        conflicts = [w for w in result.warnings if w.startswith("conflict")]
        self.assertEqual(len(conflicts), 1)
        self.assertIn("Second replaces", conflicts[0])
        self.assertIn("Test", conflicts[0])

    def test_same_new_script_is_an_error(self):
        self.write("scripts/brand_new.lua", "y = 1\n")
        p2 = self.second()
        (p2 / "scripts" / "brand_new.lua").write_text("y = 2\n", encoding="utf-8")
        with self.assertRaises(ValueError) as cm:
            modbuild.build([self.project, p2], self.data, self.out)
        self.assertIn("both add", str(cm.exception))


class SyncTests(unittest.TestCase):
    def test_read_loader_utf16_and_sources(self):
        from mercfoundry import sync
        with tempfile.TemporaryDirectory() as tmp:
            game = Path(tmp)
            text = ("[Loader]\r\nCount=3\r\n\r\n[Mod.1]\r\nFolder=\"B\"\r\nEnabled=0\r\n\r\n"
                    "[Mod.0]\r\nFolder=\"A Mod\"\r\nEnabled=1\r\n\r\n[Mod.2]\r\nFolder=\"Built\"\r\nEnabled=1\r\n")
            (game / "mod-loader.ini").write_bytes(b"\xff\xfe" + text.encode("utf-16-le"))
            mods = sync.read_loader(game)
            self.assertEqual([(m.folder, m.enabled) for m in mods], [("A Mod", True), ("B", False), ("Built", True)])
            src = game / "mods" / "A Mod"
            modbuild.new_project(src, "A Mod")
            built = game / "mods" / "Built"
            built.mkdir()
            (built / "assets.dsk").write_bytes(b"")
            (built / "foundry-mod.json").write_text("{}", encoding="utf-8")
            self.assertTrue(sync.is_source(src))
            self.assertFalse(sync.is_source(built))

    def test_set_enabled_keeps_order_and_settings(self):
        from mercfoundry import sync
        with tempfile.TemporaryDirectory() as tmp:
            game = Path(tmp)
            sync.write_loader(game, [sync.Mod("A", True), sync.Mod("B", False)], separate_saves=False)
            self.assertTrue(sync.set_enabled(game, sync.OUTPUT, True))
            self.assertFalse(sync.set_enabled(game, sync.OUTPUT, True))
            mods = sync.read_loader(game)
            self.assertEqual([(m.folder, m.enabled) for m in mods], [("A", True), ("B", False), (sync.OUTPUT, True)])
            self.assertFalse(sync._separate_saves(game))
            self.assertTrue((game / "mod-loader.ini").read_bytes().startswith(b"\xff\xfe"))

    def test_sync_turns_on_the_bigger_heap(self):
        # the built mod brings the port's memory options, the bigger main heap
        # among them (the launcher then writes none of its own)
        from mercfoundry import sync
        with tempfile.TemporaryDirectory() as tmp:
            game = Path(tmp)
            modbuild.new_project(game / "mods" / "A Mod", "A Mod")
            sync.write_loader(game, [sync.Mod("A Mod", True)])
            data = game / "game_files" / "DATAxbox"
            data.mkdir(parents=True)

            def fake_build(sources, data_dir, out, **kw):
                out.mkdir(parents=True, exist_ok=True)
                (out / "foundry-mod.json").write_text(json.dumps({"archives": [], "files": []}), encoding="utf-8")
            with unittest.mock.patch.object(modbuild, "build", fake_build), \
                    unittest.mock.patch("mercfoundry.funcprofile.write_handoff", lambda g: "ok"):
                sync.sync(game, data, enable=True)
            out = game / "mods" / sync.OUTPUT
            self.assertIn("expanded_game_heap=1", (out / "modcompatibility.ini").read_text(encoding="utf-8"))
            self.assertIn("extended_graphics_memory=1", (out / "modcompatibility.ini").read_text(encoding="utf-8"))
            self.assertIn("modcompatibility.ini", json.loads((out / "foundry-mod.json").read_text())["files"])
            self.assertTrue(sync._remove_output(out))
            self.assertFalse(out.exists())


    def test_sync_uses_a_packaged_build_only_when_its_contents_match(self):
        """0.525: a playtest package's own build (sync.package_build) is used on
        another PC only when the toolkit, the game's archives and every source
        file match by content (file times differ there); else it's rebuilt,
        and the log says which file."""
        import os
        import shutil
        from mercfoundry import sync
        with tempfile.TemporaryDirectory() as tmp:
            here, there = Path(tmp) / "here", Path(tmp) / "there"
            modbuild.new_project(here / "mods" / "A Mod", "A Mod")
            (here / "mods" / "A Mod" / "notes.txt").write_text("one", encoding="utf-8")
            data = here / "game_files" / "DATAxbox"
            data.mkdir(parents=True)
            (data / "assets.dsk").write_bytes(b"retail")
            pyz = Path(tmp) / "toolkit.pyz"
            pyz.write_bytes(b"toolkit")
            builds = []

            def fake_build(sources, data_dir, out, **kw):
                builds.append(out)
                out.mkdir(parents=True, exist_ok=True)
                (out / "foundry-mod.json").write_text(json.dumps({"archives": [], "files": []}), encoding="utf-8")
            with unittest.mock.patch.object(modbuild, "build", fake_build), \
                    unittest.mock.patch("mercfoundry.funcprofile.write_handoff", lambda g: "ok"), \
                    unittest.mock.patch.object(sync, "toolkit_content_id",
                                               lambda pyz=None: "pyz:" + sync._file_sha(Path(tmp) / "toolkit.pyz")):
                built, cid = sync.package_build([here / "mods" / "A Mod"], data, here / "out", pyz)
                # unzipped on another PC: the same contents, other file times
                for which in ("match", "edited"):
                    shutil.rmtree(there, ignore_errors=True)
                    shutil.copytree(here / "mods", there / "mods")
                    shutil.copytree(here / "game_files", there / "game_files")
                    shutil.copytree(here / "out", there / "mods" / sync.OUTPUT)
                    for f in (there / "mods" / "A Mod").rglob("*"):
                        os.utime(f, (1, 1))
                    sync.write_loader(there, [sync.Mod("A Mod", True), sync.Mod(sync.OUTPUT, True)])
                    if which == "edited":
                        (there / "mods" / "A Mod" / "notes.txt").write_text("two", encoding="utf-8")
                    builds.clear()
                    res = sync.sync(there, there / "game_files" / "DATAxbox")
                    notes = " | ".join(res.notes)
                    if which == "match":
                        self.assertTrue(res.up_to_date)
                        self.assertEqual(builds, [])
                        self.assertIn(f"using the packaged build {cid} (sources match", notes)
                        self.assertTrue(sync.sync(there, there / "game_files" / "DATAxbox").up_to_date)   # and after
                        (there / "mods" / "A Mod" / "notes.txt").touch()     # changed later: rebuilt as ever
                        res = sync.sync(there, there / "game_files" / "DATAxbox")
                        self.assertTrue(res.built)
                        self.assertIn("rebuilding: the sources, the toolkit or the game's archives changed",
                                      " | ".join(res.notes))
                    else:
                        self.assertTrue(res.built)
                        self.assertIn(f"rebuilding: A Mod/notes.txt differs (the packaged build {cid} doesn't match)",
                                      notes)
            self.assertEqual(sync.records_differ({"toolkit": "a", "data": {}, "mods": []},
                                                 {"toolkit": "b", "data": {}, "mods": []}),
                             "the toolkit differs from the one that built it")


class PackTests(unittest.TestCase):
    def setUp(self):
        self.base = ModBuildTests("test_empty_project_writes_nothing")
        self.base.setUp()

    def tearDown(self):
        self.base.tearDown()

    def test_pack_script_and_texture_as_changes(self):
        from mercfoundry import modpack
        b = self.base
        b.write("scripts/mission.lua", "x = 1\ny = 2\n")
        w, h, rgba = texture.decode(dsk.Archive(b.data / "streamed.dsk").read(
            next(r for r in dsk.Archive(b.data / "streamed.dsk").records if r.kind == texture.TEXTURE))).rgba()
        edited = bytearray(rgba)
        edited[0:4] = bytes((1, 2, 3, 255))
        b.write("textures/tex.png", png.encode(w, h, bytes(edited), 4))
        packed = Path(b.tmp.name) / "packed"
        report = modpack.pack(b.project, packed, b.data)
        self.assertTrue((packed / "scripts" / "mission.lua.diff").exists())
        self.assertFalse((packed / "scripts" / "mission.lua").exists())
        self.assertTrue((packed / "textures" / "tex.changes.png").exists())
        self.assertFalse((packed / "textures" / "tex.png").exists())
        self.assertEqual(len(report["converted"]), 2)
        self.assertEqual(modpack.check(b.project, packed, b.data), [])


class ObjectLoadsTests(unittest.TestCase):
    def test_only_what_one_object_needs_from_a_map_list(self):
        # an object copied from a map's own layer: not that map's whole list (its terrain above all)
        full = {"terrain": ["nw"], "model": ["shed", "shed_ruin", "barn"], "animtable": ["large_class", "nk_civilian"],
                "texture": ["shed_wall", "barn_wall"], "script": ["global"]}
        obj = {"model": "shed", "properties": [("GeometryNameRuined", "shed_ruin"), ("AnimationTable", "large_class")]}
        self.assertEqual(modbuild._object_loads(obj, full, []),
                         {"model": ["shed", "shed_ruin"], "animtable": ["large_class"]})


class MapTextureLoadTests(unittest.TestCase):
    def test_ground_textures_load_with_the_map(self):
        class FakeData:
            def __init__(self):
                self.added = {(name_hash("isle"), name_hash("list")): b"\n[texture]\n\nload nk_tt_dirt\n"}

            def find_added(self, key, kind):
                return self.added.get((key, kind))

            def replace_added(self, key, kind, body):
                self.added[(key, kind)] = body

            def records(self, kind):
                return []
        data = FakeData()
        modbuild._load_textures_with_map(data, "isle", ["nk_tt_dirt", "nw_tt_snow"])
        self.assertEqual(data.added[(name_hash("isle"), name_hash("list"))],
                         b"\n[texture]\n\nload nk_tt_dirt\nload nw_tt_snow\n")

    def test_decal_textures_set_their_detail(self):
        class FakeData:
            files = {"DATAxbox/TEST/isle_XBOX.ini": b"layerDetail 15 2\nlayerDetail 16 1\nlayerDetail 17 1\nlayerDetail 18 1\n"}
        data = FakeData()
        modbuild.detail_given["isle"] = {18}          # maps json "detail" gave 18
        try:
            got = modbuild._decal_detail(data, "isle", ["newmap_decal_track", "sw_decal_road_straight", "farm_grass"])
        finally:
            modbuild.detail_given.pop("isle")
        self.assertEqual(got, ["16 rock", "17 concrete"])     # 18 as given
        self.assertEqual(data.files["DATAxbox/TEST/isle_XBOX.ini"],
                         b"layerDetail 15 2\nlayerDetail 16 2\nlayerDetail 17 1\nlayerDetail 18 1\n")
        # a map whose config the build didn't write: left alone
        self.assertEqual(modbuild._decal_detail(data, "other", ["newmap_decal_track"]), [])

class RotationRuleTests(unittest.TestCase):
    def test_rule_rotation_replaces_the_whole_rotation(self):
        inst = {"template": "x", "properties": [], "position": [0, 0, 0],
                "rotation": [[1, 0, 0], [0, 1, 0], [0, 0, 1]]}
        modbuild._apply_rule(inst, {"rotation": [[1, 0, 0], [0, 0.98, -0.2], [0, 0.2, 0.98]]})
        self.assertEqual(inst["rotation"][1], [0.0, 0.98, -0.2])
        with self.assertRaises(ValueError):
            modbuild._apply_rule(inst, {"rotation": [[1, 0], [0, 1]]})


class ModelSizeTests(unittest.TestCase):
    def test_big_geometry_warns(self):
        # a model's geometry unpacks into one heap block as it streams in; a
        # 158 KB one froze a big new map on a heap whose largest gap was 138 KB
        import struct
        from mercfoundry import ucfb
        seg = lambda n: ucfb.wrap(b"CSEG", struct.pack("<II", n, 4) + b"\0" * 4)
        data = unittest.mock.Mock(replace={})
        data.add = {"streamed.dsk": [(1, model.SEGMENTS, seg(158_176)), (2, model.SEGMENTS, seg(90_000)),
                                     (3, model.MODEL, b"")]}
        data.label = lambda key, kind: f"segments block_{key}"
        result = modbuild.Result()
        modbuild._check_model_sizes(data, result)
        self.assertEqual(len(result.warnings), 1)
        self.assertIn("block_1 154 KB", result.warnings[0])
        self.assertNotIn("block_2", result.warnings[0])


class EffectsTests(unittest.TestCase):
    def test_effects_json(self):
        # effects.json: values in the game's effects table, changed in place,
        # added (a string to STRG, a number to FLOT) or removed (null)
        from mercfoundry import ucfb
        c = ucfb.pack_chunk
        fx = c(b"fx3_", c(b"INFO", b"name\0littlebird_l\0num_components\x000\0") +
               c(b"FLOT", b"num_rotor_blades\x005.000000\0") +
               c(b"STRG", b"category\0helicopter_low_detail\0rotor\0base.vehicle_smallheli_rotor\0npc_exit\0x\0"))
        with tempfile.TemporaryDirectory() as tmp:
            data, mod, out = Path(tmp) / "data", Path(tmp) / "mod", Path(tmp) / "out"
            data.mkdir()
            build(data / "assets.dsk", [(name_hash("effects"), name_hash("effects"), c(b"ucfb", fx))])
            modbuild.new_project(mod, "fx")
            (mod / "effects.json").write_text(json.dumps({"littlebird_l": {
                "rotor": "vh_lbird.air_heli_engine", "npc_exit": None, "pitch": 1.5}}))
            result = modbuild.build(mod, data, out)
            self.assertTrue(any(ch.startswith("effects littlebird_l") for ch in result.changes))
            arc = dsk.Archive(out / "assets.dsk")
            body = arc.read(arc.records[0])
            self.assertIn(b"category\0helicopter_low_detail\0rotor\0vh_lbird.air_heli_engine\0", body)
            self.assertNotIn(b"npc_exit", body)
            self.assertIn(b"num_rotor_blades\x005.000000\0pitch\x001.500000\0", body)
            (mod / "effects.json").write_text(json.dumps({"nothing_here": {"a": "b"}}))
            with self.assertRaisesRegex(ValueError, "no entry 'nothing_here'"):
                modbuild.build(mod, data, out)
            # "copy": a new entry, a copy of a game one; the game's stays
            (mod / "effects.json").write_text(json.dumps({"isle_heli_l": {
                "copy": "littlebird_l", "rotor": "vh_lbird.isle_engine"}}))
            result = modbuild.build(mod, data, out)
            self.assertIn("effects isle_heli_l: new, a copy of littlebird_l", result.changes)
            arc = dsk.Archive(out / "assets.dsk")
            root = ucfb.parse(arc.read(arc.records[0]))[0]
            self.assertEqual(len(root.children), 2)
            body = arc.read(arc.records[0])
            self.assertIn(b"rotor\0base.vehicle_smallheli_rotor\0", body)          # littlebird_l as it was
            self.assertIn(b"name\0isle_heli_l\0num_components\x000\0", body)
            self.assertIn(b"rotor\0vh_lbird.isle_engine\0", body)
            for bad, msg in (({"littlebird_l": {"copy": "littlebird_l"}}, "already has an entry"),
                             ({"x_l": {"copy": "nope"}}, "no entry 'nope' to copy")):
                (mod / "effects.json").write_text(json.dumps(bad))
                with self.assertRaisesRegex(ValueError, msg):
                    modbuild.build(mod, data, out)


class AmbienceTests(unittest.TestCase):
    def test_copy_add_and_default(self):
        # maps json "ambience": a game map's soundscapes into the new map's
        # config; "ambience_add" more; "ambience_default" the Default line
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            (d / "levels.ini").write_text("[LevelNamesList]\nLevelName\tLV_sw\n\n[LV_sw]\nName\t\t\tsw\n"
                                          "Path\t\t\t\\SW\\\nConfigFile\t\t\\SW\\SW.ini\n", encoding="latin-1")
            (d / "SW").mkdir()
            (d / "SW" / "SW.ini").write_text(
                "SkyTexture\tsky\n\n[SoundAmbience]\n\nDefault\t\tdeserted\n\nThresholds\tdeserted 0.3 0.3 0.4\n"
                "Ambience\tdeserted TYPE_NORMAL\t\t\tambient.dsrtd_dist_war\n\nThresholds\tfarm 0.3 0.3 0.4\n"
                "Ambience\tfarm TYPE_NORMAL\t\t\tambient.farm_dist_war\n\n;----\n; HELICOPTER TRAFFIC\n;----\n\n"
                "[TrafficZone]\nname\t\t\th-a\n", encoding="latin-1")
            data = SimpleNamespace(dir=d, files={})
            made = []
            out = modbuild._map_ambience(data, "isle", {
                "ambience": "sw", "ambience_default": "farm",
                "ambience_add": {"market": {"TYPE_NORMAL": "ambient.city_s_dist_war"}}},
                "maps/isle.json", "MainMasterScript\tisle\n", made)
            self.assertIn("[SoundAmbience]\n\nDefault\t\tfarm\n", out)
            self.assertIn("Ambience\tfarm TYPE_NORMAL\t\t\tambient.farm_dist_war\n", out)
            self.assertIn("Thresholds\tmarket 0.3 0.3 0.4\nAmbience\tmarket TYPE_NORMAL\t\t\tambient.city_s_dist_war\n", out)
            self.assertNotIn("HELICOPTER", out)
            self.assertNotIn("TrafficZone", out)
            with self.assertRaisesRegex(ValueError, "no soundscape 'beach'"):
                modbuild._map_ambience(data, "isle", {"ambience": "sw", "ambience_default": "beach"},
                                       "maps/isle.json", "x\n", [])
            with self.assertRaisesRegex(ValueError, "no map with soundscapes"):
                modbuild._map_ambience(data, "isle", {"ambience": "nowhere"}, "maps/isle.json", "x\n", [])


class MapScriptTests(unittest.TestCase):
    def test_map_music_set(self):
        # 0.484: "music" starts the map's music set first thing, before a contract's start
        from mercfoundry import luacheck
        text = modbuild.map_script("isle", {"from": "blank", "music": "ace_general"}, [], contacts=True)
        self.assertEqual(luacheck.check(text), [])
        self.assertLess(text.index("Audio_PlayFactionMusic('ace_general')"), text.index("foundry_isle_Mission()"))
        self.assertNotIn("Audio_PlayFactionMusic", modbuild.map_script("isle", {"from": "blank", "music": False}, []))
        with self.assertRaisesRegex(ValueError, "\"music\""):
            modbuild.map_script("isle", {"from": "blank", "music": "a b"}, [])

    def test_medevac_by_act(self):
        # 0.481: the first medevac whose "after"/"until" holds; the default moves loc_playerstart
        from mercfoundry import luacheck
        from mercfoundry.modbuild import objects
        med = [{"until": "sw_china20", "position": [1, 2, 3], "heading": 85.8},
               {"position": [4, 5, 6]}]
        default, acts = objects.medevac_acts(med, "maps/isle.json")
        self.assertEqual(default["position"], [4, 5, 6])
        self.assertEqual([(n, a, u) for n, _, a, u in acts], [("loc_medevac-1", None, "sw_china20")])
        text = modbuild.map_script("isle", {"from": "blank", "medevac": med}, [])
        self.assertEqual(luacheck.check(text), [])
        self.assertIn("foundry_isle_Medevac()", text)
        self.assertIn("{ loc = 'loc_medevac-1', after = nil, till = 'sw_china20' },", text)
        self.assertIn("Utility_WriteStringToScribbleMemory('PlayerStartLocationName', pick)", text)
        # 0.615: a loaded save's player goes to that point too, not "start" (a first trip's)
        from mercfoundry import luarun
        lua = modbuild.map_script("isle", {"from": "blank", "start": {"position": [9, 9, 9]}, "medevac": med}, [],
                                  contacts=True)
        self.assertEqual(luacheck.check(lua), [])
        at = lua.index("if Utility_ReadNumberFromScribbleMemory('foundry_resume_black') and not")
        self.assertLess(lua.index("Actor_SetPosition('player0', 9"), at)
        part = lua[at:lua.index("\nend\nend\n", at) + 8]
        for mem, want in (({"foundry_resume_black": 1}, (1.0, 2.0, 3.0)),
                          ({"foundry_resume_black": 1, "foundry_done_sw_china20": 1}, (4.0, 5.0, 6.0)),
                          ({"foundry_resume_black": 1, "mission_accepted": 1}, None), ({}, None)):
            put = []
            it = luarun.Interpreter()
            it.globals["Utility_ReadNumberFromScribbleMemory"] = lambda k, *_: [mem.get(k)]
            it.globals["Actor_SetPosition"] = lambda a, *p: put.append(p) or []
            it.globals["Actor_SetYaw"] = lambda *_: []
            it.run(part, "resume")
            self.assertEqual(put, [want] if want else [])
        # the world: loc_playerstart at the default, loc_medevac-1 beside it
        doc = {"format": world.FORMAT, "name": "isle", "strings": [], "chunks": [
            {"tag": "NAME"}, {"tag": "TNAM", "hex": "00"}, {"tag": "INFO", "rest": "0000000000000000"}, {"tag": "TABL"},
            {"tag": "inst", "model": "global_location", "template": "loc_playerstart", "properties": [],
             "position": [0, 0, 0], "rotation": [[1, 0, 0], [0, 1, 0], [0, 0, 1]], "chunks": ["INFO", "XFRM", "PROP"]}]}
        out = world.to_json(modbuild._move_player_start(world.from_json(doc), med, "maps/isle.json"))
        insts = {c["template"]: c["position"] for c in out["chunks"] if c.get("tag") == "inst"}
        self.assertEqual(insts["loc_playerstart"], [4.0, 5.0, 6.0])
        self.assertEqual(insts["loc_medevac-1"], [1.0, 2.0, 3.0])
        with self.assertRaises(ValueError):
            objects.medevac_acts([{"until": 3, "position": [1, 2, 3]}], "m")

    def test_mission_map_like_another(self):
        # 0.395: an ace's mission map ("like" the main map): the main map's
        # settings, templates, moods and texts; a contract there goes back after
        from mercfoundry import deck, luacheck, missions
        with tempfile.TemporaryDirectory() as tmp:
            mdir = Path(tmp) / "maps"
            mdir.mkdir()
            main = {"from": "blank", "hud_textures": {"a": "b"}, "own_moods": {"allies": 0}, "templates": [
                        {"template": "template_x", "as": "template_newmap_x"}],
                    "template_overrides": {"template_y": "template_newmap_x"}, "shop": {"items": []},
                    "hq_respawn": {"allies": {"position": [1, 2, 3], "heading": 90}},
                    "medevac": {"position": [4, 5, 6], "heading": 0}}
            (mdir / "newmap.json").write_text(json.dumps(main))
            (mdir / "newmap_ace.json").write_text(json.dumps({"from": "blank", "like": "newmap", "collateral_fines": True}))
            doc = modbuild._map_doc(mdir / "newmap_ace.json")
            self.assertEqual(doc["hud_textures"], {"a": "b"})
            self.assertEqual(doc["template_overrides"], {"template_y": "template_newmap_x"})
            self.assertTrue(doc["collateral_fines"])                     # its own wins
            self.assertNotIn("shop", doc)                                # only LIKE_KEYS
            self.assertNotIn("templates", doc)                           # loaded as newmap_templates instead
            self.assertEqual(doc["_like"]["name"], "newmap")
            to, by, default = modbuild._after_mission("maps/newmap_ace.json", "newmap_ace", doc)
            self.assertEqual((to, by["allies"][:3], default[:3]), ("newmap", (1.0, 2.0, 3.0), (4.0, 5.0, 6.0)))
            # a deck with no "map": the main map, not the mission map
            d = deck.parse("deck/clubs.json", {"suit": "clubs", "cards": [{"card": "A", "name": "x"}]},
                           {"newmap", "newmap_ace"}, Path(tmp))
            self.assertEqual(d["map"], "newmap")
            for bad in ({"like": "newmap_ace"}, {"like": "nowhere"}, {"like": 3}):
                (mdir / "bad.json").write_text(json.dumps(bad))
                with self.assertRaises(ValueError):
                    modbuild._map_doc(mdir / "bad.json")
            # the mission map: the main map's moods, a back trip in its FreeRoam
            back = ("newmap", by, default)
            text = modbuild.map_script("newmap_ace", doc, [], contacts=True, back=back)
            self.assertEqual(luacheck.check(text), [])
            self.assertIn("foundry_MoodsEnter('newmap', ", text)
            free = text[text.index("function foundry_newmap_ace_FreeRoamNow()"):]
            self.assertTrue(free.startswith("function foundry_newmap_ace_FreeRoamNow()\nif foundry_newmap_ace_Back() then return end"))
            b = text[text.index("function foundry_newmap_ace_Back()"):]
            self.assertLess(b.index("local f = Utility_ReadStringFromScribbleMemory('foundry_active_faction')"),
                            b.index("foundry_ReturnFromContract()"))       # read before it's settled (and erased)
            self.assertIn("Utility_ResetToBaseLayerOnly('newmap')", text)
            self.assertIn("foundry_newmap_ace_tBack = { allies = { 1.00, 2.00, 3.00, ", text)
            # the main map puts the player there when they're back
            main_text = modbuild.map_script("newmap", dict(main, start={"position": [9, 9, 9]}), [], back_in=True)
            self.assertEqual(luacheck.check(main_text), [])
            self.assertLess(main_text.index("Actor_SetPosition('player0', 9.00, 9.00, 9.00)"),
                            main_text.index("foundry_newmap_BackIn()"))
            self.assertIn("Utility_ReadNumberFromScribbleMemory('foundry_back_x')", main_text)
        # the giver on the main map's HQ interior, the contract played on the mission map
        c, _ = missions.contract("sw_allies21", {"map": "newmap_ace", "contact": {"interior": "allies", "map": "newmap"}}, "t", "d")
        self.assertEqual((c["map"], c["play"]), ("newmap", "newmap_ace"))

    def test_weather_on_arrival(self):
        # a new map can force one of the weather presets as the player arrives
        # (the one on in the map they came from otherwise stays)
        text = modbuild.map_script("newmap", {"weather": "newmap", "start": {"position": [1, 2, 3]}}, [])
        self.assertIn("Mission_EnableAtmosphere('newmap', true)", text)
        from mercfoundry import luacheck
        self.assertEqual(luacheck.check(text), [])
        self.assertNotIn("Mission_EnableAtmosphere", modbuild.map_script("newmap", {}, []))

    def test_own_moods(self):
        # a new map's factions' moods kept apart from the game's
        from mercfoundry import luacheck, missions
        text = modbuild.map_script("newmap", {"own_moods": {"allies": "friendly", "sk": -20}}, [])
        self.assertEqual(luacheck.check(text), [])
        self.assertLess(text.index("foundry_MoodsEnter('newmap', { allies = 60, sk = -20 })"),
                        text.index("Debug_EnableCallStack(false)"))
        self.assertIn("function foundry_MoodsLeave()", text)
        self.assertIn("foundry_MoodsEnter('newmap', nil)", modbuild.map_script("newmap", {"own_moods": True}, []))
        self.assertNotIn("MoodsEnter", modbuild.map_script("newmap", {}, []))
        with self.assertRaises(ValueError):
            missions.own_moods("w", {"own_moods": {"nk": 10}})
        layers = missions.layers_script([], moods=True)
        self.assertEqual(luacheck.check(layers), [])
        self.assertLess(layers.index("foundry_MoodsLeave()   --"), layers.index("function foundry_MoodsEnter"))
        # the free-roam resume goes by the script's own map, not SkipTo_Map
        self.assertIn("if not m or sFoundryOnMap then return false end", layers)

    def _interiors(self):
        from mercfoundry import missions
        doc = {"interiors": {"allies": {
            "guard": {"position": [10, 0, 20], "heading": 90, "name": "Allied HQ Guard"},
            "room": {"position": [500, -50, 500], "heading": 180},
            "exit": {"object": "allied_door"},
            "leaders": ["allied_chief", "allied_second"],
            "greeting": [{"speaker": "Chief", "text": "Sit down.", "seconds": 3}],
            "idle": ["Nothing today."]}}}
        return missions.interiors("maps/newmap.json", "newmap", doc)

    def test_hq_flags_and_interiors_without_contracts(self):
        from mercfoundry import luacheck, missions
        inside = self._interiors()
        self.assertEqual(inside["allies"]["guard"], "foundry_hqguard_newmap_allies")
        hqs = missions.hq_flags("maps/newmap.json", {"allies": [1, 2, 3], "china": [4, 5, 6]})
        text = modbuild.map_script("newmap", {}, [], hqs=hqs, inside=inside)
        self.assertEqual(luacheck.check(text), [])
        init = text[:text.index("\nend\n")]
        self.assertIn("foundry_newmap_HqFlags()", init)
        self.assertIn("foundry_newmap_HqArm()", init)
        self.assertIn("sFoundryOnMap = 'newmap'", text)
        # every HQ point gets its flag, guard or not (a far guard may not exist
        # yet); a guard whose HQ has a point is ringed in the world only
        self.assertIn("Objective_SetTargetVector('foundry_hq_allies'", text)
        self.assertIn("marker = 'ring'", text)
        self.assertIn("'OBJECTIVE_TYPE_PRIMARY', h.guard, h.name, h.ttype, FALSE, FALSE, TRUE, h.blip)", text)   # gold, no blip
        # the guards are looked for for as long as free roam lasts
        self.assertIn("Event_RelativeTimer('foundry_newmap_HqLook', 'b', 5.0)", text)
        self.assertNotIn("HqWaits < 15", text)
        # the game's Lua has no string library (string.upper stopped the guards' set-up)
        from mercfoundry import luacheck as lc
        self.assertFalse([n for n, _ in lc.names(text)[1] if n.startswith(("string.", "math.", "os."))])
        solo = modbuild.map_script("newmap", {}, [], inside=inside)          # no "hqs": the guard is the flag
        self.assertIn("marker = 'hq'", solo)
        # a fixed camera in the room (never the follow camera behind its walls):
        # on the boss while lines play, on the player otherwise, off on leaving
        self.assertIn("Camera_SetMode('RS_SCRIPT_VIEW')", text)
        self.assertIn("Camera_SetMode('RS_ACTOR_VIEW')", text)
        self.assertRegex(text, r"cx = [-\d.]+, cy = [-\d.]+, cz = [-\d.]+")
        self.assertIn("foundry_newmap_HqCam(h.leaders[1])", text)
        # the greeting on the first visit only (per save), then the briefing
        self.assertIn("local sKey = 'foundry_hq_greeted_' .. foundry_newmap_HqIn", text)
        self.assertIn("if Utility_ReadNumberFromScribbleMemory(sKey) == 1 or table.getn(h.greeting) == 0 then", text)
        # retail's visit (docs/HQS.md): music stopped, then on leaving the room's
        # ambience and HUD put back; a greeting by mood every visit; the
        # dateline; nags; the HQ respawn point on accepting; the guard's moods
        self.assertIn("Audio_StopMusic()", text)
        self.assertIn("function foundry_newmap_HqMoodGreeting()", text)
        self.assertNotIn("Ui_DisplayDateline", text)                  # retail's is the briefing scene's: it stayed on screen
        self.assertIn("function foundry_newmap_HqNag()", text)
        self.assertIn("'PlayerStartLocationName', 'loc_hq-' .. foundry_newmap_HqIn .. '-respawn'", text)
        self.assertIn("Actor_PlayHumanAnimationByHandle(Utility_GetActor(h.guard), anim)", text)
        self.assertIn("moods = TRUE", text)                   # a bouncer template: moods on by default
        # util_objectives needs util_misc (util_SetDefault), which a new map doesn't load
        self.assertLess(text.index("Utility_LoadUtilityScript('util_misc')"),
                        text.index("Utility_LoadUtilityScript('util_objectives')"))
        self.assertIn("Objective_SetTargetVector('foundry_hq_china', 'foundry_hq_china', "
                      "Utility_GetStringById('standardMission.bouncer.china.tgtCaption'), 'TARGET_TYPE_HQ_CHINA', "
                      "'hqchina', x, y, z, TRUE, TRUE, FALSE)", text)    # blip, then x, y, z (sw_sk2's order)
        self.assertIn("foundry_HqFlagAt('china')\nlocal x, y, z = 4.00, 5.00, 6.00", text)
        self.assertIn("Event_RelativeTimer('foundry_newmap_HqFlagsLater', 'b', 2.0)", text)     # once more, later
        self.assertIn("text = 'Chief: Sit down.', seconds = 3", text)
        # a faction whose contracts inside are all done: no flag, no ring or "Enter HQ"
        self.assertIn("function foundry_HqFinished(f)", text)
        self.assertIn("if at == 'none' then\nObjective_Remove('foundry_hq_china')", text)
        self.assertIn("if Utility_DoesActorExist(h.guard) and foundry_newmap_HqIn ~= f and bQuiet then", text)
        self.assertIn("local bQuiet = foundry_HqFinished(f)", text)
        self.assertIn("Objective_Remove(h.guard)\nfoundry_newmap_HqUnuse(h.guard)", text)
        # one greeting per visit, then the briefing; a new set of lines stops the one playing
        self.assertIn("foundry_newmap_HqSay(h.greeting, foundry_newmap_HqOffer, 'greeting (first visit)')", text)
        self.assertIn("if foundry_newmap_HqNextTimer then Event_CancelEvent(foundry_newmap_HqNextTimer)", text)
        self.assertIn("foundry_newmap_HqNextTimer = Event_RelativeTimer('foundry_newmap_HqNext', 'b', t)", text)
        # 0.459: a voiced line holds for its cue; the speaker's look and clip
        self.assertIn("local _, n = Audio_PlayVoiceoverCB(l.sound, 'foundry_newmap_HqVoiced')", text)
        self.assertIn("Actor_LookAtActor(o, l.actor)", text)
        self.assertIn("Actor_LookAtActor(o, 'player0')", text)

    def test_interior_atmosphere_and_poses(self):
        from mercfoundry import luacheck, missions
        doc = {"interiors": {"allies": {
            "guard": {"position": [10, 0, 20], "heading": 90},
            "room": {"position": [500, -50, 500], "heading": 180},
            "exit": {"object": "allied_door"}, "leaders": ["allied_chief", "allied_second"],
            "atmosphere": "allies_interior",
            "poses": {"allied_second": "all_rmafia_terrorist_ehuman_mgsoldier_couch_idle"}}}}
        inside = missions.interiors("maps/newmap.json", "newmap", doc)
        text = modbuild.map_script("newmap", {}, [], inside=inside)
        self.assertEqual(luacheck.check(text), [])
        self.assertIn("atmos = 'allies_interior'", text)
        self.assertIn("Mission_EnableAtmosphere(h.atmos, TRUE)", text)
        self.assertIn("Mission_EnableAtmosphere(foundry_newmap_HqAtmosOn, FALSE)", text)
        self.assertIn("poses = { ['allied_second'] = 'all_rmafia_terrorist_ehuman_mgsoldier_couch_idle' }", text)
        self.assertIn("Actor_PlayHumanAnimation(a, c, RS_AFLG_LOOP + RS_AFLG_NOHEAD)", text)
        self.assertIn("Actor_StopAnimation(a)", text)
        for bad in ({"poses": ["x"]}, {"poses": {"a": "bad clip"}}, {"atmosphere": "no spaces"}):
            d = {"interiors": {"allies": dict(doc["interiors"]["allies"], **bad)}}
            with self.assertRaises(ValueError):
                missions.interiors("maps/newmap.json", "newmap", d)

    def test_hq_guard_fights_during_a_contract(self):
        """0.545: a guard with "fights" keeps its template's hostile range while its contract runs."""
        from mercfoundry import luacheck, missions
        base = {"guard": {"position": [10, 0, 20], "heading": 90}, "room": {"position": [500, -50, 500], "heading": 180},
                "exit": {"object": "allied_door"}, "leaders": ["allied_chief"]}
        for fights, row in ((False, "gfights = FALSE"), (True, "gfights = TRUE"),
                            (["sw_mafia20"], "gfights = { ['sw_mafia20'] = true }")):
            doc = {"interiors": {"allies": dict(base, guard=dict(base["guard"], fights=fights))}}
            text = modbuild.map_script("newmap", {}, [], inside=missions.interiors("maps/newmap.json", "newmap", doc))
            self.assertEqual(luacheck.check(text), [])
            self.assertIn(row, text)
            self.assertIn("foundry_newmap_HqRules(h.guard, not h.gsafe, h.gfights)", text)
            self.assertIn("' fights during ' .. c", text)
        for bad in ("yes", [], [1]):
            doc = {"interiors": {"allies": dict(base, guard=dict(base["guard"], fights=bad))}}
            with self.assertRaises(ValueError):
                missions.interiors("maps/newmap.json", "newmap", doc)

    def test_interior_contract_in_free_roam(self):
        from mercfoundry import luacheck, missions
        inside = self._interiors()
        text = modbuild.map_script("newmap", {}, [], contacts=True, inside=inside)
        free = text[text.index("function foundry_newmap_FreeRoam()"):]
        self.assertIn("if foundry_SetupContracts then foundry_SetupContracts() end\nfoundry_newmap_HqArm()\nend", free)
        doc = {"title": "Tunnel job", "map": "newmap",
               "contact": {"interior": "allies", "briefing": [{"speaker": "Chief", "text": "Find the tunnel."}]}}
        c, _ = missions.contract("sw_allies12", doc, "t.key", "d.key")
        self.assertEqual((c["map"], c["interior"]), ("newmap", "allies"))
        lua = missions.contracts_script([c])
        self.assertIn("interior = 'allies', title = 't.key', descr = 'd.key'", lua)
        self.assertIn("tFoundryStart = { ['sw_allies12'] = foundry_Start_sw_allies12 }", lua)
        start = lua[lua.index("function foundry_Start_sw_allies12()"):]
        self.assertNotIn("Objective_Remove", start[:start.index("\nend")])     # no contact of its own
        self.assertEqual(luacheck.check(lua + text), [])
        with self.assertRaises(ValueError):
            missions.contract("sw_allies12", {"contact": {"interior": "allies"}}, "t", "d")   # no "map"
        with self.assertRaises(ValueError):
            missions.interiors("maps/newmap.json", "newmap", {"interiors": {"allies": {"guard": {"position": [1, 2, 3]}}}})

    def test_interiors_play_as_retail_hqs(self):
        from mercfoundry import luacheck, missions
        inside = self._interiors()
        self.assertEqual(inside["allies"]["starter"], "allied_second")       # the second leader takes the contract
        self.assertTrue(inside["allies"]["bribe"])
        text = modbuild.map_script("newmap", {}, [], contacts=True, inside=inside)
        self.assertEqual(luacheck.check(text), [])
        # leaders stand and never fight: cinematic control, as retail's briefing boss
        lead = text[text.index("function foundry_newmap_HqLeader(a)"):]
        self.assertIn("Actor_EnableCinematicControl(a, TRUE)", lead[:lead.index("\nend\n")])
        # retail's briefing controls inside, put back on leaving or taking the contract
        hold = text[text.index("function foundry_newmap_HqHold()"):]
        self.assertIn("Player_EnableControl(13)", hold)
        self.assertIn("if Foundry_HqMode then Foundry_HqMode(TRUE) end", hold)
        for fn in ("function foundry_newmap_HqOutside()", "function foundry_newmap_HqYes()"):
            body = text[text.index(fn):]
            self.assertIn("foundry_newmap_HqRelease()", body[:body.index("\nend\n")])
        # the starter's ring and prompt, the door's after its delay
        self.assertIn("Objective_SetTargetActor('foundry_newmap_obj_starter', h.starter, '', h.ttype", text)
        self.assertIn("Objective_SetTargetActor('foundry_newmap_obj_exit', door, '', h.ttype", text)
        self.assertIn("Mission_Spawn(h.door, spawned, h.dx, ry, h.dz, 0)", text)     # a spawned cube, as retail's
        self.assertIn("exitdelay = 5.0", text)
        self.assertIn("doordist = 3.0", text)
        self.assertIn("Actor_EnableScriptedUse(name, TRUE, prompt, FALSE, dist)", text)
        # 0.549: the HUD hidden for the whole visit, as retail's briefing rooms
        # (an interior's "hide_hud": false keeps it)
        self.assertIn("if h.hidehud and not foundry_newmap_HqHudOff then\nfoundry_newmap_HqHud(false, ", text.replace("\r\n", "\n"))
        self.assertIn("hidehud = TRUE", text)
        self.assertIn("function foundry_newmap_HqLog()", text)
        self.assertIn("starter = 'allied_second', acceptprompt = 'Accept contract'", text)
        # a hostile faction's guard offers retail's bribe
        self.assertIn("Faction_GetAttitude(f, 'prokat') == 0", text)
        self.assertIn("function foundry_newmap_HqBribe_allies() foundry_newmap_HqBribe('allies') end", text)
        self.assertIn("Faction_SetRelation(foundry_newmap_HqBribing, 'prokat', util_GetPostBribeMood())", text)
        doc = {"interiors": {"allies": {"guard": {"position": [1, 2, 3]}, "room": {"position": [4, 5, 6]},
                                        "leaders": ["boss"], "bribe": {"cost": 5000}, "exit": {"delay": 0}}}}
        one = missions.interiors("maps/newmap.json", "newmap", doc)["allies"]
        self.assertEqual((one["starter"], one["bribe_cost"], one["exit_delay"]), ("", 5000, 0.0))
        lua = missions.interiors_lua("p_", {"allies": one})
        self.assertIn("starter = false", lua)
        self.assertIn("bribecost = 5000", lua)
        doc["interiors"]["allies"]["bribe"] = "lots"
        with self.assertRaises(ValueError):
            missions.interiors("maps/newmap.json", "newmap", doc)
        # "parking": the player's last vehicle is put there on going in
        doc["interiors"]["allies"]["bribe"] = True
        doc["interiors"]["allies"]["parking"] = {"position": [10, 2, 30], "heading": 90}
        one = missions.interiors("maps/newmap.json", "newmap", doc)["allies"]
        lua = missions.interiors_lua("p_", {"allies": one})
        self.assertIn("park = { 10.00, 2.00, 30.00, 90.0 }", lua)
        self.assertIn("Event_AiInVehicle('p_HqCarIn', 'b', 'player0', TRUE)", lua)
        self.assertIn("p_HqPark(h)\np_HqHold()", lua)
        # 0.452: back 1 s into a load, then set down if it hangs over its spot
        self.assertIn("Event_RelativeTimer('p_HqParked', 'b', 1.0)", lua)
        self.assertIn("Event_RelativeTimer('p_HqParkDrop', 'b', 9.0)", lua)
        self.assertIn("function p_HqParkDrop()", lua)
        # 0.482: the map's template for its model kept as a fallback, tried when its own isn't loaded
        self.assertIn("Utility_WriteStringToScribbleMemory('foundry_hq_parkalt_' .. p_HqIn, alt or '')", lua)
        self.assertIn("if p_HqParkTry(h, name, t) then return name end", lua)
        self.assertIn("p_HqParkFails[f] >= 10", lua)
        self.assertEqual(luacheck.check(lua), [])
        doc["interiors"]["allies"]["parking"] = [10, 2, 30]
        with self.assertRaises(ValueError):
            missions.interiors("maps/newmap.json", "newmap", doc)

    def test_interior_stages(self):
        # 0.623: lines by contract: the last stage done, what it leaves out kept
        from mercfoundry import luacheck, missions
        from mercfoundry.luarun import Interpreter
        doc = {"interiors": {"allies": {
            "guard": {"position": [1, 2, 3]}, "room": {"position": [4, 5, 6]}, "leaders": ["boss"],
            "exit": {"object": "door"}, "greetings": {"friendly": ["hello"], "neutral": ["hm"]}, "idle": ["later"],
            "stages": [{"after": "SW_a1", "greetings": {"friendly": ["tired"]}, "nags": ["go"]},
                       {"after": "sw_a2", "idle": ["it is over"]}]}}}
        one = missions.interiors("maps/m.json", "m", doc)["allies"]
        lua = missions.interiors_lua("p_", {"allies": one})
        self.assertEqual(luacheck.check(lua), [])
        for done, want in ((set(), ("hello", "hm", "later", 0)), ({"sw_a1"}, ("tired", "hm", "later", 1)),
                           ({"sw_a1", "sw_a2"}, ("tired", "hm", "it is over", 1))):
            it = Interpreter()
            it.globals["Utility_LoadUtilityScript"] = lambda *_: ()
            it.globals["Utility_ReadNumberFromScribbleMemory"] = lambda k, *_: (1.0 if k[13:] in done else None,)
            it.run(lua, "hq")
            it.globals["p_HqTrace"] = lambda *_: ()
            h = it.globals["p_Hq"].get("allies")
            it.call("p_HqStage", h)
            line = lambda t: t.get(1).get("text")
            self.assertEqual((line(h.get("gmood").get("friendly")), line(h.get("gmood").get("neutral")),
                              line(h.get("idle")), h.get("nags").getn()), want)
        for bad in ({"after": "sw_a1"}, {"idle": ["x"]}, {"after": "sw_a1", "greeting": ["x"]},
                    {"after": "sw_a1", "greetings": {"angry": ["x"]}}):
            doc["interiors"]["allies"]["stages"] = [bad]
            with self.assertRaises(ValueError):
                missions.interiors("maps/m.json", "m", doc)

    def test_interior_deck_greetings(self):
        from mercfoundry import luacheck, missions
        doc = {"interiors": {"allies": {"guard": {"position": [1, 2, 3]}, "room": {"position": [4, 5, 6]},
                                        "leaders": ["boss"],
                                        "deck_greetings": [{"card": "clubs:K", "lines": [
                                            {"speaker": "Boss", "text": "You got Sabbah."}]},
                                            {"card": "hearts:7", "lines": ["Good work on the seven."]}]}}}
        one = missions.interiors("maps/newmap.json", "newmap", doc)["allies"]
        self.assertEqual([k for k, _ in one["deck_greetings"]], ["clubs13", "hearts7"])
        lua = missions.interiors_lua("p_", {"allies": one})
        self.assertIn("gdeck = { { card = 'clubs13', lines = ", lua)
        self.assertIn("You got Sabbah.", lua)
        self.assertIn("'foundry_hq_deck_' .. f .. '_' .. g.card", lua)
        self.assertEqual(luacheck.check(lua), [])
        for bad in ([{"card": "clubs:Z", "lines": ["x"]}], [{"card": "cups:K", "lines": ["x"]}],
                    [{"card": "clubs:K"}], [{"card": "clubs:K", "lines": ["x"]}, {"card": "clubs:K", "lines": ["y"]}],
                    {"card": "clubs:K"}):
            doc["interiors"]["allies"]["deck_greetings"] = bad
            with self.assertRaises(ValueError):
                missions.interiors("maps/newmap.json", "newmap", doc)

    def test_interior_chair_seats_as_retail(self):
        from mercfoundry import luacheck, missions
        inside = self._interiors()
        self.assertIsNone(inside["allies"]["chair"])
        self.assertIn("chair = false", missions.interiors_lua("p_", inside))
        self.assertEqual(missions.chair_clips(inside), [])
        doc = {"interiors": {"sk": {"guard": {"position": [1, 2, 3]}, "room": {"position": [4, 5, 6]},
                                    "leaders": ["boss"], "chair": {"object": "sk_chair", "position": [7, 8, 9],
                                                                    "heading": 90}}}}
        inside = missions.interiors("maps/newmap.json", "newmap", doc)
        c = inside["sk"]["chair"]
        self.assertEqual((c["style"], c["auto"], c["durations"]), ("sk", True, [3.0, 1.667]))
        self.assertEqual(missions.chair_clips(inside), ["sk_interact_getup_chair_player", "sk_interact_sitdown_chair_player",
                                                        "sk_interact_sitting_chair_player"])
        text = modbuild.map_script("newmap", {}, [], contacts=True, inside=inside)
        self.assertEqual(luacheck.check(text), [])
        self.assertIn("chair = { obj = 'sk_chair', x = 7.00, y = 8.00, z = 9.00, yaw = ", text)
        self.assertIn("sit = 'sk_interact_sitdown_chair_player', loop = 'sk_interact_sitting_chair_player', "
                      "stand = 'sk_interact_getup_chair_player', dsit = 3.000, dstand = 1.667, auto = TRUE, "
                      "sitprompt = 'actions.sitdown', standprompt = 'actions.standup' }", text)
        # retail's three stages: sit down, the seated loop with use-only control
        # and "Stand up", then up again with control mode 13
        sitting = text[text.index("function foundry_newmap_HqSitting()"):]
        self.assertIn("Player_EnableUseOnlyControl()", sitting[:sitting.index("\nend\n")])
        self.assertIn("RS_AFLG_LOOP + RS_AFLG_NOHEAD", sitting[:sitting.index("\nend\n")])
        self.assertIn("if h.chair.auto then foundry_newmap_HqSit() else", text)
        rel = text[text.index("function foundry_newmap_HqRelease()"):]
        self.assertIn("foundry_newmap_HqUnseat()", rel[:rel.index("\nend\n")])     # out of it on leaving or accepting
        # another faction's style, and the errors
        doc["interiors"]["sk"]["chair"]["style"] = "mafia"
        self.assertEqual(missions.interiors("maps/newmap.json", "newmap", doc)["sk"]["chair"]["clips"][2],
                         "mafia_getupchair_player")
        # no "object": the build places retail's chair of the style in the
        # player's frame (yaw = heading + 180; mafia's 0.56 m behind (0.616))
        doc["interiors"]["sk"]["chair"] = {"position": [10, 0, 20], "heading": 0, "style": "mafia"}
        placed = missions.interiors("maps/newmap.json", "newmap", doc)["sk"]["chair"]
        self.assertTrue(placed["place"])
        tpl, pos, yaw = missions.chair_placement(placed)
        self.assertEqual((tpl, yaw), ("template_hq-mafia-chair", 0.0))      # a prop at Y reads Actor_GetYaw 180 - Y: -heading
        self.assertAlmostEqual(pos[2], 19.44)
        # the allies' chair where retail's measured (0.244's hq dump in its
        # briefing): at the player's spot with the player's yaw, drawn seated
        doc["interiors"]["sk"]["chair"] = {"position": [3700, 87.54, 3702.6], "heading": 180, "style": "allies"}
        rig = missions.interiors("maps/newmap.json", "newmap", doc)
        tpl, pos, yaw = missions.chair_placement(rig["sk"]["chair"])
        self.assertEqual((tpl, pos, yaw), ("template_hq-allies-chair", [3700, 87.54, 3702.6], 180.0))   # reads 0, as the player (measured)
        self.assertEqual(missions.SEATED_ALLIES_CHAIR, "foundry_allieshq_chair_seated")
        self.assertNotIn("allies_interact_sitdown_chair_chair", missions.chair_clips(rig))
        for bad in ({"object": "c"}, {"object": "c", "position": [1, 2, 3], "style": "marines"}):
            doc["interiors"]["sk"]["chair"] = bad
            with self.assertRaises(ValueError):
                missions.interiors("maps/newmap.json", "newmap", doc)

    def test_welcome_mail(self):
        from mercfoundry import luacheck, missions
        mail = missions.welcome_mail("Newmap Expansion", {"sender": "Broker", "subject": "Hi", "body": "Go."})
        self.assertEqual(mail[0], "foundry_welcome_newmapexpansion")
        self.assertEqual(mail[1], "MissionInfo.FoundryMail.WelcomeNewmapExpansion.Sender")
        self.assertEqual(mail[4][mail[1]], "Broker")
        self.assertEqual(mail[5], "sw")
        game = missions.welcome_mail("x", {"sender": "mail.senders.techgal", "subject": "a", "body": "b"})
        self.assertEqual(game[1], "mail.senders.techgal")
        self.assertNotIn(game[1], game[4])
        lua = missions.layers_script([], welcome=[mail])
        self.assertEqual(luacheck.check(lua), [])
        self.assertIn("foundry_Welcome()", lua)
        self.assertIn("Utility_WriteNumberToScribbleMemory('foundry_mail_' .. m.id, m.posted)\nMail_Post(m.id)", lua)
        # a save's inbox is places in emails.ini: the flag holds the place (+ 2,
        # so an older build's 1 posts it again)
        placed = missions.layers_script([], welcome=[mail + (7,)])
        self.assertIn("posted = 9 }", placed)
        with self.assertRaises(ValueError):
            missions.welcome_mail("x", {"subject": "a"})

    def test_welcome_mail_goes_before_mission_mails(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            (root / "DATAPOD").mkdir()
            retail = "[Mail]\r\nId\t\tretail_a\r\n\r\n[Mail]\r\nId\t\tretail_b\r\n"
            (root / "DATAPOD" / "emails.ini").write_bytes(retail.encode("latin-1"))
            data = modbuild._Data(root)
            mpath = "DATAxbox/DATAPOD/emails.ini"
            data.files[mpath] = (retail + "\r\n[Mail]\r\nId\t\tsw_allies20_initial\r\n").encode("latin-1")
            mod = root / "mod"
            mod.mkdir()
            (mod / "mod.json").write_text('{"welcome_mail": {"subject": "Hi", "body": "Go."}}')
            seen = {}
            modbuild.contracts._set_strings = lambda d, e, _o=modbuild.contracts._set_strings: seen.update(e) or (0, 0)
            try:
                modbuild._apply_welcome_mail(data, mod, "Newmap", modbuild.Result())
            finally:
                modbuild.contracts._set_strings = modbuild.contracts._set_strings.__defaults__[0]
            text = data.files[mpath].decode("latin-1")
            ids = [l.split()[1] for l in text.splitlines() if l.startswith("Id")]
            self.assertEqual(ids, ["retail_a", "retail_b", "foundry_welcome_newmap", "sw_allies20_initial"])
            self.assertEqual(data.welcome[0][6], 2)              # its place among the mails


class TextParentTests(unittest.TestCase):
    def test_a_contracts_play_map_shows_its_givers_texts_and_cards(self):
        # 0.462: Gaza's ace (sw_allies21, given on gaza, played on gaza_tunnels)
        # showed the game's photo when verified: the play map takes the giver's
        from types import SimpleNamespace
        from mercfoundry.modbuild import text
        data = SimpleNamespace(new_maps={"gaza", "gaza_tunnels", "isle"}, map_likes={"isle2": "isle"},
                               all_contracts=[{"id": "sw_allies21", "map": "gaza", "play": "gaza_tunnels"},
                                              {"id": "sw_allies22", "map": "gaza", "play": "gaza"},
                                              {"id": "sw_china9", "map": "sw", "play": "isle"}])
        self.assertEqual(text._text_parents(data), {"isle2": "isle", "gaza_tunnels": "gaza"})


class ScriptGroupTests(unittest.TestCase):
    def test_lists_with_more_scripts_than_a_group_holds(self):
        # 0.464: Gaza's map list loaded 181 scripts into a group made for 128
        from types import SimpleNamespace
        from mercfoundry.modbuild import limits
        lst = name_hash("list")
        body = lambda n: ("[script]\n" + "".join(f"load s{i}\n" for i in range(n))).encode("latin-1")
        data = SimpleNamespace(add={"assets.dsk": [(name_hash("gaza"), lst, body(181)), (name_hash("isle"), lst, body(90))]},
                               replace={}, label=lambda key, kind: "list gaza" if key == name_hash("gaza") else "list isle")
        result = modbuild.Result()
        limits._check_script_lists(data, result)
        self.assertEqual(len(result.warnings), 1)
        self.assertIn("gaza 181", result.warnings[0])
        self.assertNotIn("isle", result.warnings[0])
        data.add["assets.dsk"][1] = (name_hash("isle"), lst, body(1100))
        with self.assertRaisesRegex(ValueError, "holds 1024"):
            limits._check_script_lists(data, modbuild.Result())


class NameTableTests(unittest.TestCase):
    def test_map_name_count(self):
        # 0.467/0.468: a new map's named objects (the game's table holds
        # 2047); a contract's "until" and "after" layers never load together
        from types import SimpleNamespace
        from mercfoundry import encounters
        from mercfoundry.modbuild import limits
        src = {"tag": "inst", "model": "m", "template": "T", "info_offset": 2,
               "rotation": [[1, 0, 0], [0, 1, 0], [0, 0, 1]], "position": [0, 0, 0],
               "chunks": ["INFO", "XFRM", "PROP"], "properties": [["objectType", "prop"]]}

        def layer(prefix, n, **doc):
            doc["objects"] = [{"from": "T", "name": f"{prefix}{i}", "position": [0, 0, 0]} for i in range(n)]
            return encounters.build(prefix, doc, lambda _: src)[encounters.WORLD]
        recs = {"town": layer("town", 5), "post": layer("post", 4), "held": layer("held", 3),
                "crowd": layer("crowd", 6, unnamed=True)}
        data = SimpleNamespace(
            find_added=lambda key, kind: next((b for n, b in recs.items() if name_hash(n) == key), None),
            records=lambda kind: [], new_map_names=["isle"],
            new_map_layers={"isle": list(recs)},
            layer_gates={"post": {"until": "c1"}, "held": {"after": "c1"}})
        old = limits.NEW_MAP_TEMPLATE_LAYERS
        limits.NEW_MAP_TEMPLATE_LAYERS = ()
        try:
            counts, total = limits.map_name_count(data, "isle")
            self.assertEqual(counts, {"town": 5, "post": 4, "held": 3})
            self.assertEqual(total, 9)
            result = modbuild.Result()
            limits._check_map_names(data, result)
            self.assertFalse(result.warnings)
            self.assertIn("isle: 9 named objects", " ".join(result.changes))
        finally:
            limits.NEW_MAP_TEMPLATE_LAYERS = old
