import struct
import unittest

from mercfoundry import aidata, encounters, ucfb, world

SOURCE = {"tag": "inst", "model": "nk_hum_soldier_easy", "template": "RoadblockRunner", "info_offset": 2,
          "rotation": [[1, 0, 0], [0, 1, 0], [0, 0, 1]], "position": [0, 0, 0], "chunks": ["INFO", "XFRM", "PROP"],
          "properties": [["objectType", "human"], ["faction", "nk"], ["encounter", "none"], ["squad", "none"],
                         ["path", "p_somewhere"]]}

DOC = {"map": "swn",
       "encounters": [{"name": "Ambush", "points": {"A": [[1, 2, 3], [4, 5, 6]], "B": [[7, 8, 9]]},
                       "squads": [{"name": "Squad1", "points": ["A", "B"],
                                   "members": [{"from": "RoadblockRunner", "name": "Nk01", "position": [10, 0, 20], "yaw": 90},
                                               {"from": "RoadblockRunner", "name": "Nk02", "position": [12, 0, 20],
                                                "set": {"hitPoints": "999"}}]}]}],
       "objects": [{"from": "RoadblockRunner", "name": "Loner", "position": [0, 0, 0]}]}


class EncounterTests(unittest.TestCase):
    def build(self, doc=DOC):
        return encounters.build("my_layer", doc, lambda name: SOURCE)

    def test_actor_and_zone_names_clash(self):
        # 0.509: an actor named as a boundary or path (any layer, case ignored) is listed
        from mercfoundry import encounters
        a = {"objects": [{"from": "x", "name": "Yard"}],
             "encounters": [{"name": "e", "squads": [{"name": "s", "members": [{"from": "x", "name": "guard1"}]}]}]}
        b = {"boundaries": {"yard": {"points": []}}, "paths": {"guard1": {"points": []}, "walk": {"points": []}}}
        self.assertEqual(encounters.name_clashes({"a.json": a, "b.json": b}),
                         ["guard1 (actor in a.json; path in b.json)", "Yard (actor in a.json; boundary in b.json)"])
        self.assertEqual(encounters.name_clashes({"a.json": a}), [])

    def test_new_model_copy(self):
        # a copy given another model (a new object's GeometryFile) draws and loads it
        doc = {"map": "swn", "objects": [{"from": "RoadblockRunner", "name": "Crate", "position": [0, 0, 0],
                                           "set": {"GeometryFile": "foundry_crate", "geometrynameruined": "foundry_crate_ruin",
                                                   "geometryNameWheel": "foundry_wheel",
                                                   "geometryNameRuinA": "foundry_tail", "nodeNameRuinA": "k_tail"}}]}
        recs = self.build(doc)
        inst = [c for c in world.to_json(recs[encounters.WORLD])["chunks"] if c.get("tag") == "inst"][0]
        self.assertEqual(inst["model"], "foundry_crate")
        models = encounters.parse_list(recs[encounters.LIST].decode("latin-1"))["model"]
        # its ruin, wheels and break-up pieces load too (a node name isn't a model)
        self.assertEqual(models, ["foundry_crate", "foundry_crate_ruin", "foundry_wheel", "foundry_tail"])

    def test_squad_members_models_load(self):
        # a squad member drawn as a model of the mod's own (a card man in a
        # squad wave) loads it with the layer, as an object's does
        doc = {"map": "swn", "encounters": [{"name": "E", "points": {"A": [[0, 0, 0]]}, "squads": [
            {"name": "Runner", "points": ["A"], "members": [
                {"from": "RoadblockRunner", "name": "Card", "position": [0, 0, 0],
                 "set": {"GeometryFile": "mymod_card_clubs11"}}]}]}],
               "game_squads": [{"encounter": "x", "name": "y", "members": [
                   {"from": "RoadblockRunner", "name": "G1", "position": [1, 0, 0], "set": {"GeometryFile": "own_guard"}}]}]}
        models = encounters.parse_list(self.build(doc)[encounters.LIST].decode("latin-1"))["model"]
        self.assertEqual(models, ["mymod_card_clubs11", "own_guard"])

    def test_hibernation(self):
        # 0.472: "hibernation" (a layer's, a squad's over it): metres as each
        # squad member's hibernationdistance; loose objects keep the game's
        def squad(name, **kw):
            return {"name": name, "points": ["A"], **kw, "members": [
                {"from": "RoadblockRunner", "name": name + "1", "position": [0, 0, 0]}]}
        doc = {"map": "swn", "hibernation": 600, "encounters": [{"name": "E", "points": {"A": [[0, 0, 0]]},
               "squads": [squad("Near"), squad("Far", hibernation=1500)]}],
               "game_squads": [{"encounter": "x", "name": "y", "members": [
                   {"from": "RoadblockRunner", "name": "G1", "position": [1, 0, 0]}]}],
               "objects": [{"from": "RoadblockRunner", "name": "Loose", "position": [2, 0, 0]}]}
        insts = [c for c in world.to_json(self.build(doc)[encounters.WORLD])["chunks"] if c.get("tag") == "inst"]
        dist = {i["template"]: dict(i["properties"]).get("hibernationdistance") for i in insts}
        self.assertEqual(dist, {"Near1": "600", "Far1": "1500", "G1": "600", "Loose": None})
        for bad in (10, 9000, "far", True):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "hibernation"):
                self.build(dict(doc, hibernation=bad))
        # 0.473: the map's default (layers.py passes it as "_map_hibernation");
        # the layer's and squad's win, and 0 / "default" keep the game's
        mapped = dict(doc, _map_hibernation=900)
        del mapped["hibernation"]
        insts = [c for c in world.to_json(self.build(mapped)[encounters.WORLD])["chunks"] if c.get("tag") == "inst"]
        dist = {i["template"]: dict(i["properties"]).get("hibernationdistance") for i in insts}
        self.assertEqual(dist, {"Near1": "900", "Far1": "1500", "G1": "900", "Loose": None})
        for keep in (0, "default"):
            insts = [c for c in world.to_json(self.build(dict(mapped, hibernation=keep))[encounters.WORLD])["chunks"]
                     if c.get("tag") == "inst"]
            dist = {i["template"]: dict(i["properties"]).get("hibernationdistance") for i in insts}
            self.assertEqual(dist, {"Near1": None, "Far1": "1500", "G1": None, "Loose": None})

    def test_copied_object_leaves_its_encounter(self):
        # a copy of an encounter's actor (a Deck card: encounter clubs3, squad
        # Squad1) outside any squad says "none" for both, as retail's loose
        # actors; its path stays, and "set" still wins
        card = dict(SOURCE, properties=[["objectType", "human"], ["encounter", "clubs3"], ["squad", "Squad1"],
                                        ["path", "p_patrol"]])
        doc = {"map": "swn", "objects": [{"from": "deck_clubs03", "name": "Card", "position": [0, 0, 0]},
                                         {"from": "deck_clubs03", "name": "Kept", "position": [1, 0, 0],
                                          "set": {"squad": "Squad2"}}]}
        rec = encounters.build("my_layer", doc, lambda name: card)[encounters.WORLD]
        insts = [c for c in world.to_json(rec)["chunks"] if c.get("tag") == "inst"]
        props = dict(insts[0]["properties"])
        self.assertEqual((props["encounter"], props["squad"], props["path"]), ("none", "none", "p_patrol"))
        self.assertEqual(dict(insts[1]["properties"])["squad"], "Squad2")
        # a source with no such properties gets none added
        bare = dict(SOURCE, properties=[["objectType", "prop"]])
        rec = encounters.build("my_layer", {"map": "swn", "objects": doc["objects"][:1]}, lambda name: bare)
        inst = [c for c in world.to_json(rec[encounters.WORLD])["chunks"] if c.get("tag") == "inst"][0]
        self.assertEqual([k for k, _ in inst["properties"]], ["objectType"])

    def test_shared_models_load_once(self):
        # thousands of copies sharing a few models list each model once
        objs = [{"from": "RoadblockRunner", "name": f"C{k}", "position": [k, 0, 0],
                 "set": {"GeometryFile": f"crate_{k % 3}", "geometryNameRuined": f"crate_{k % 3}_ruin"}}
                for k in range(30)]
        recs = self.build({"map": "swn", "objects": objs})
        models = encounters.parse_list(recs[encounters.LIST].decode("latin-1"))["model"]
        self.assertEqual(sorted(models), ["crate_0", "crate_0_ruin", "crate_1", "crate_1_ruin", "crate_2", "crate_2_ruin"])

    def test_unnamed_layer(self):
        # "unnamed": plain objects go in without names (squad members keep theirs)
        rec = self.build(dict(DOC, unnamed=True))[encounters.WORLD]
        insts = [c for c in world.to_json(rec)["chunks"] if c.get("tag") == "inst"]
        self.assertEqual([i["template"] for i in insts], ["Nk01", "Nk02", ""])

    def test_world(self):
        rec = self.build()[encounters.WORLD]
        doc = world.to_json(rec)
        self.assertEqual(doc["name"], "my_layer")
        insts = [c for c in doc["chunks"] if c.get("tag") == "inst"]
        self.assertEqual([i["template"] for i in insts], ["Nk01", "Nk02", "Loner"])
        props = {k: v for k, v in insts[0]["properties"]}
        self.assertEqual((props["encounter"], props["squad"], props["path"]), ("Ambush", "Squad1", "none"))
        self.assertEqual(dict(insts[1]["properties"])["hitPoints"], "999")
        self.assertEqual(dict(insts[2]["properties"])["encounter"], "none")       # plain objects keep theirs
        self.assertAlmostEqual(insts[0]["rotation"][0][2], -1.0, places=5)        # yaw 90
        self.assertEqual(insts[0]["position"], [10.0, 0.0, 20.0])
        tnam = [c for c in doc["chunks"] if c.get("tag") == "TNAM"][0]
        self.assertEqual(bytes.fromhex(tnam["hex"]), b"SWN\0")
        self.assertEqual(world.from_json(doc), rec)                              # round-trips
        self.assertEqual(SOURCE["template"], "RoadblockRunner")                   # source untouched

    def test_encounter(self):
        rec = self.build()[encounters.ENCOUNTER]
        doc = aidata.to_json(rec, "encounter")
        self.assertEqual(aidata.from_json(doc), rec)
        enc = doc["tree"][0]["children"][0]
        kids = {c["tag"]: c for c in enc["children"]}
        self.assertEqual(kids["NAME"]["text"], "Ambush")
        self.assertEqual(struct.unpack("<4H", bytes.fromhex(kids["INFO"]["hex"]))[2:], (2, 1))
        psets = kids["PSTS"]["children"]
        self.assertEqual([p["children"][0]["text"] for p in psets], ["A", "B"])
        self.assertEqual(struct.unpack_from("<H", bytes.fromhex(psets[0]["children"][1]["hex"]), 4)[0], 2)
        sq = {c["tag"]: c for c in kids["SQDS"]["children"][0]["children"]}
        self.assertEqual(struct.unpack("<HHI", bytes.fromhex(sq["INFO"]["hex"])), (2, 0, 2))
        self.assertEqual(sq["FPNT"]["sets"], ["A", "B"])

    def test_game_squads(self):
        # A squad for a game encounter: members in this layer, the record
        # added to the game's encounter (here one built from DOC).
        doc = {"map": "swn", "game_squads": [{"layer": "game_layer", "encounter": "Ambush", "name": "Extra",
                                             "points": ["B"],
                                             "members": [{"from": "RoadblockRunner", "name": "Nk09",
                                                          "position": [1, 0, 1]}]}]}
        insts = [c for c in world.to_json(self.build(doc)[encounters.WORLD])["chunks"] if c.get("tag") == "inst"]
        props = dict(insts[0]["properties"])
        self.assertEqual((insts[0]["template"], props["encounter"], props["squad"]), ("Nk09", "Ambush", "Extra"))
        self.assertNotIn(encounters.ENCOUNTER, self.build(doc))       # no encounter of its own
        game = aidata.to_json(self.build()[encounters.ENCOUNTER], "encounter")
        encounters.add_game_squads(game, doc["game_squads"])
        game = aidata.to_json(aidata.from_json(game), "encounter")      # rebuilt
        enc = {c["tag"]: c for c in game["tree"][0]["children"][0]["children"]}
        self.assertEqual(struct.unpack("<4H", bytes.fromhex(enc["INFO"]["hex"]))[2:], (2, 2))
        sq = {c["tag"]: c for c in enc["SQDS"]["children"][1]["children"]}
        self.assertEqual((sq["NAME"]["text"], sq["FPNT"]["sets"]), ("Extra", ["B"]))
        self.assertEqual(struct.unpack("<HHI", bytes.fromhex(sq["INFO"]["hex"])), (1, 0, 1))
        for bad in ({"points": ["Z"]}, {"encounter": "Nope"}, {"name": "Squad1"}):
            with self.assertRaises(ValueError):
                encounters.add_game_squads(game, [{**doc["game_squads"][0], **bad}])

    def test_list(self):
        text = self.build()[encounters.LIST].decode()
        self.assertEqual(text, "\n[encounter]\n\nload my_layer\n\n[world]\n\nload my_layer\n")

    def test_paths(self):
        doc = {"paths": {"loop": {"points": [[0, 0, 0], [10, 0, 0], [10, 0, 10]], "pauses": {"1": 2.5},
                                  "links": [{"path": "loop"}]}}}
        recs = self.build(doc)
        self.assertIn("[path]\n\nload my_layer\n", recs[encounters.LIST].decode())
        pdoc = aidata.to_json(recs[encounters.PATH], "path")
        self.assertEqual(aidata.from_json(pdoc), recs[encounters.PATH])
        kids = {c["tag"]: c for c in pdoc["tree"][0]["children"][0]["children"]}
        self.assertEqual([c["tag"] for c in pdoc["tree"][0]["children"][0]["children"]],
                         ["NAME", "INFO", "PROP", "PSTM", "PNTS", "ORNT", "JNCT"])
        self.assertEqual(kids["PSTM"]["at_points"], [[1, 2.5]])
        self.assertEqual(dict(kids["PROP"]["values"])["num_pause_times"], 1)
        self.assertEqual(kids["JNCT"]["links"], [{"path": "loop", "their_point": 0, "our_point": 2}])
        self.assertEqual(struct.unpack("<3H", bytes.fromhex(kids["INFO"]["hex"])), (3, 0, 3))
        with self.assertRaises(ValueError):
            self.build({"paths": {"bad": {"points": [[0, 0, 0], [1, 0, 0]], "pauses": {"5": 1}}}})

    def test_boundaries(self):
        doc = {"boundaries": {"zone": {"points": [[0, 0, 0], [10, 0, 0], [10, 0, 10], [0, 0, 10]],
                                       "properties": {"type": "killbox", "TestInside": "false"}},
                              "trigger": {"points": [[0, 0, 0], [5, 0, 0], [5, 0, 5]]}}}
        recs = self.build(doc)
        self.assertIn("[lineregion]\n\nload my_layer\n", recs[encounters.LIST].decode())
        bdoc = aidata.to_json(recs[encounters.LINEREGION], "lineregion")
        self.assertEqual(aidata.from_json(bdoc), recs[encounters.LINEREGION])
        zone, trigger = bdoc["tree"][0]["children"]
        kids = {c["tag"]: c for c in zone["children"]}
        self.assertEqual([c["tag"] for c in zone["children"]], ["NAME", "INFO", "PROP", "PNTS"])
        self.assertEqual(kids["PROP"]["pairs"], [["type", "killbox"], ["TestInside", "false"]])
        self.assertEqual(struct.unpack("<3H", bytes.fromhex(kids["INFO"]["hex"])), (0, 2, 4))
        tkids = {c["tag"]: c for c in trigger["children"]}
        self.assertEqual(struct.unpack("<3H", bytes.fromhex(tkids["INFO"]["hex"])), (0, 0, 3))
        with self.assertRaises(ValueError):
            self.build({"boundaries": {"line": {"points": [[0, 0, 0], [1, 0, 0]]}}})

    def test_unnamed_members(self):
        # "unnamed_members": squad members have no name in game (as 1,640 of
        # retail's), unless "named": true; the squad finds them by property
        import copy
        doc = copy.deepcopy(DOC)
        doc["unnamed_members"] = True
        doc["encounters"][0]["squads"][0]["members"][1]["named"] = True
        objs = list(world.iter_objects(self.build(doc)[encounters.WORLD]))
        by = {o["name"]: o for o in objs}
        self.assertEqual(sorted(by), ["", "Loner", "Nk02"])
        props = dict(by[""]["properties"])
        self.assertEqual((props["encounter"], props["squad"]), ("Ambush", "Squad1"))
        self.assertEqual(encounters.unnamed_names(doc), {"Nk01"})
        doc["encounters"][0]["squads"][0]["members"][0]["named"] = "yes"
        with self.assertRaises(ValueError):
            self.build(doc)

    def test_ambience_inside_another_comes_first(self):
        # the game keeps the first ambience zone in load order a player is
        # in: a room's zone inside a town's goes before it, deepest first;
        # other zones keep their order and slots
        def sq(x0, x1):
            return [[x0, 0, x0], [x1, 0, x0], [x1, 0, x1], [x0, 0, x1]]
        doc = {"boundaries": {
            "town": {"points": sq(0, 100), "properties": {"type": "ambience", "sound": "town", "width": "20"}},
            "kill": {"points": sq(0, 10), "properties": {"type": "killbox"}},
            "other": {"points": sq(200, 300), "properties": {"type": "ambience", "sound": "open"}},
            "hall": {"points": sq(10, 50), "properties": {"type": "ambience", "sound": "hall", "width": "5"}},
            "room": {"points": sq(20, 30), "properties": {"type": "ambience", "sound": "room", "width": "5"}}}}
        bdoc = aidata.to_json(self.build(doc)[encounters.LINEREGION], "lineregion")
        names = [c["children"][0]["text"] for c in bdoc["tree"][0]["children"]]
        self.assertEqual(names, ["room", "kill", "hall", "town", "other"])
        # already in order: nothing moved
        kids = [encounters._boundary_node(n, doc["boundaries"][n]) for n in ("room", "hall", "town", "other")]
        self.assertEqual(encounters.ambience_order(kids), [])

    def test_regions(self):
        doc = {"regions": {"site": {"type": "box", "position": [1, 2, 3], "size": [20, 10, 20], "yaw": 90},
                           "ball": {"type": "sphere", "position": [0, 0, 0], "size": 5,
                                    "properties": {"layer": "3"}}}}
        recs = self.build(doc)
        self.assertIn("[region]\n\nload my_layer\n", recs[encounters.LIST].decode())
        rdoc = aidata.to_json(recs[encounters.REGION], "region")
        self.assertEqual(aidata.from_json(rdoc), recs[encounters.REGION])
        rgns = rdoc["tree"][0]["children"][0]
        self.assertEqual(struct.unpack("<2I", bytes.fromhex(rgns["children"][0]["hex"])), (2, 5))
        site, ball = rgns["children"][1:]
        kids = {c["tag"]: c for c in site["children"]}
        self.assertEqual([c["tag"] for c in site["children"]], ["INFO", "XFRM", "SIZE", "PROP"])
        self.assertEqual(kids["PROP"]["pairs"], [["type", "box"], ["name", "site"]])
        self.assertEqual(kids["XFRM"]["position"], [1.0, 2.0, 3.0])
        self.assertAlmostEqual(kids["XFRM"]["rotation"][0][2], -1.0)
        bkids = {c["tag"]: c for c in ball["children"]}
        self.assertEqual(bkids["SIZE"]["size"], [5.0, 5.0, 5.0])
        self.assertEqual(bkids["PROP"]["pairs"], [["type", "sphere"], ["name", "ball"], ["layer", "3"]])
        with self.assertRaises(ValueError):
            self.build({"regions": {"cone": {"type": "cone", "position": [0, 0, 0]}}})

    def test_traffic_zones(self):
        ini = "[TrafficZone]\r\nName\t\t\tdmz-peds\r\nDensity\t\t\t50\r\n"
        out = encounters.add_traffic_zones(ini, {"foundry-m10": {"density": 100, "civ_density": 20},
                                                 "foundry-air": {}})
        self.assertTrue(out.startswith(ini))
        self.assertEqual(encounters.traffic_zone_names(out), ["dmz-peds", "foundry-m10", "foundry-air"])
        self.assertIn("[TrafficZone]\r\nName\t\t\tfoundry-m10\r\nDensity\t\t\t100\r\nCivDensity\t\t20\r\n", out)
        with self.assertRaises(ValueError):
            encounters.add_traffic_zones(ini, {"DMZ-PEDS": {}})
        many = "".join(f"[TrafficZone]\r\nName\t\t\tz{i}\r\n" for i in range(150))
        with self.assertRaises(ValueError):
            encounters.add_traffic_zones(many, {"one-more": {}})
        # a zone's own templates (SpawnObject; a weight repeats the line), at most 15
        out = encounters.add_traffic_zones("", {"town-peds": {"density": 30, "spawn": [
            "template_civ_civilian01", {"template": "template_civ_civilian02", "weight": 2}]}})
        self.assertIn("Name\t\t\ttown-peds\r\nDensity\t\t\t30\r\nSpawnObject\t\ttemplate_civ_civilian01\r\n"
                      "SpawnObject\t\ttemplate_civ_civilian02\r\nSpawnObject\t\ttemplate_civ_civilian02\r\n", out)
        for bad in (["civ"], [{"template": "template_a", "weight": 16}]):
            with self.assertRaises(ValueError):
                encounters.add_traffic_zones("", {"z": {"spawn": bad}})
        doc = {"paths": {"p_foundry-m10_01a": {}, "t_foundry-m10_02": {}, "p_foundry-m100_01": {}, "other": {}}}
        self.assertEqual(encounters.zone_paths(doc, "foundry-m10"), ["p_foundry-m10_01a", "t_foundry-m10_02"])

    def test_path_events(self):
        doc = {"paths": {"walk": {"points": [[0, 0, 0], [5, 0, 0], [10, 0, 0]],
                                  "events": {"2": ["all_allies_fb_fidget03"],
                                             "0": [{"anim": "all_allies_fb_fidget01", "value": 50},
                                                   "all_allies_fb_idle"]}}}}
        recs = self.build(doc)
        pdoc = aidata.to_json(recs[encounters.PATH], "path")
        self.assertEqual(aidata.from_json(pdoc), recs[encounters.PATH])
        kids = pdoc["tree"][0]["children"][0]["children"]
        self.assertEqual([c["tag"] for c in kids], ["NAME", "INFO", "PROP", "EVNT", "PNTS", "ORNT", "JNCT"])
        ev = kids[3]["nodes"]
        self.assertEqual([n["point"] for n in ev], [0, 2])
        self.assertEqual(ev[0]["events"][0], {"anim": "all_allies_fb_fidget01", "value": 50.0, "flags": 0})
        self.assertEqual(ev[0]["events"][1]["value"], 100.0)     # a bare clip name always plays
        self.assertEqual(dict(kids[2]["values"])["num_nodes_with_events"], 2.0)
        with self.assertRaises(ValueError):
            self.build({"paths": {"bad": {"points": [[0, 0, 0], [1, 0, 0]], "events": {"5": ["x"]}}}})
        with self.assertRaises(ValueError):
            self.build({"paths": {"both": {"points": [[0, 0, 0], [1, 0, 0]], "events": {"0": ["x"]},
                                           "pauses": {"1": 2}}}})

    def test_junction_codec(self):
        body = struct.pack("<H", 2) + b"t_a\0" + struct.pack("<HH", 0, 11) + b"t_b\0" + struct.pack("<HH", 2, 1)
        node = aidata._decode_leaf(b"JNCT", body, b"path")
        self.assertEqual(node["links"], [{"path": "t_a", "their_point": 0, "our_point": 11},
                                         {"path": "t_b", "their_point": 2, "our_point": 1}])
        self.assertEqual(aidata._encode_leaf(node), body)
        rotn = b"1\0" + struct.pack("<4f", 0, 1, 0, 0) + b"10\0" + struct.pack("<4f", 0, 0, 0, 1)
        node = aidata._decode_leaf(b"ROTN", rotn, b"path")
        self.assertEqual(node["facings"], [[1, 0.0, 1.0, 0.0, 0.0], [10, 0.0, 0.0, 0.0, 1.0]])
        self.assertEqual(aidata._encode_leaf(node), rotn)

    def test_errors(self):
        bad = {"encounters": [{"name": "E", "points": {}, "squads": [{"name": "S", "points": ["Z"], "members": []}]}]}
        with self.assertRaises(ValueError):
            self.build(bad)
        dup = {"objects": [{"from": "x", "name": "Same", "position": [0, 0, 0]},
                           {"from": "x", "name": "Same", "position": [1, 0, 0]}]}
        with self.assertRaises(ValueError):
            self.build(dup)


if __name__ == "__main__":
    unittest.main()
