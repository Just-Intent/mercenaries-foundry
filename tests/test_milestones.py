import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from mercfoundry import luacheck, milestones, missions, modbuild
from mercfoundry.luarun import Interpreter
from mercfoundry.modbuild import _run

IDS = {"sw_a1", "sw_a2", "sw_a3"}
SPEC = {"Act2": {"any": ["SW_a1", "sw_a2", "sw_a3"], "count": 2}}
TWO = {"act2": (["sw_a1", "sw_a2", "sw_a3"], 2)}


def engine(memory):
    lua = Interpreter()
    G = lua.globals
    G["TRUE"], G["FALSE"] = True, False
    G["Utility_ReadNumberFromScribbleMemory"] = lambda k=None, *_: (memory.get(k),)
    G["Utility_ReadStringFromScribbleMemory"] = lambda k=None, *_: (memory.get(k),)
    G["Utility_WriteNumberToScribbleMemory"] = lambda k=None, v=None, *_: memory.__setitem__(k, v)
    G["Utility_WriteStringToScribbleMemory"] = lambda k=None, v=None, *_: memory.__setitem__(k, v)
    G["Utility_EraseValueFromScribbleMemory"] = lambda k=None, *_: memory.pop(k, None) and None
    G["Utility_LoadUtilityScript"] = lambda *_: None
    return lua


class Milestones(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(milestones.parse("m", SPEC, IDS), TWO)
        self.assertEqual(milestones.parse("m", None, IDS), {})
        self.assertEqual(milestones.parse("m", {"x": {"any": ["sw_a1"]}}, IDS), {"x": (["sw_a1"], 1)})
        for bad, why in (({"x": {"any": ["sw_a9"]}}, "no contract sw_a9"), ({"sw_a1": {"any": ["sw_a2"]}}, "has that id"),
                         ({"x": {"any": ["sw_a1"], "count": 2}}, "1 to 1"), ({"x": {"any": ["sw_a1"], "count": 0}}, "1 to 1"),
                         ({"x": {"any": ["sw_a1"], "count": True}}, "1 to 1"), ({"x": {"any": []}}, "list of contract ids"),
                         ({"x": {"any": ["sw_a1", "SW_A1"]}}, "twice"), ({"a b": {"any": ["sw_a1"]}}, "letters, digits"),
                         ({"x" * 33: {"any": ["sw_a1"]}}, "32 at most"), ({"x": {"all": ["sw_a1"]}}, "is {"),
                         ({"x": {"any": ["sw_a1"]}, "X": {"any": ["sw_a1"]}}, "named twice"), (["x"], "is {name")):
            with self.subTest(bad), self.assertRaisesRegex(ValueError, why):
                milestones.parse("m", bad, IDS)

    def test_counts_and_follows_a_changed_list(self):
        memory = {"foundry_done_sw_a1": 1}
        lua = engine(memory)
        lua.run(milestones.script(TWO))
        lua.call("foundry_Milestones")
        self.assertNotIn("foundry_done_act2", memory)
        memory["foundry_done_sw_a3"] = 1
        lua.call("foundry_Milestones")
        self.assertEqual(memory["foundry_done_act2"], 1)
        del memory["foundry_done_sw_a3"]          # as if the mod now asked for more
        lua.call("foundry_Milestones")
        self.assertNotIn("foundry_done_act2", memory)

    def test_the_contract_that_reaches_it(self):
        # done as that contract settles, before its givers are set up again
        memory = {"foundry_done_sw_a1": 1, "foundry_active_contract": "sw_a2", "foundry_active_faction": "allies",
                  "JustCompletedStandardMission": "sw_a2"}
        src = missions.contracts_script([], milestones=TWO)
        self.assertEqual(luacheck.check(src), [])
        lua = engine(memory)
        lua.run(src)
        lua.call("foundry_ReturnFromContract")
        self.assertEqual((memory["foundry_done_sw_a2"], memory["foundry_done_act2"]), (1, 1))
        # a save from before the mod had it: free roam with no contract behind it
        memory = {"foundry_done_sw_a1": 1, "foundry_done_sw_a2": 1}
        lua = engine(memory)
        lua.run(src)
        lua.call("foundry_ReturnFromContract")
        self.assertEqual(memory["foundry_done_act2"], 1)
        self.assertNotIn("foundry_Milestones", missions.contracts_script([]))

    def test_a_new_map_counts_first(self):
        gates = {"ruins": {"after": "act2", "names": [], "zones": []}}
        src = modbuild.map_script("isle", {}, ["ruins"], gates=gates, milestones=TWO)
        self.assertEqual(luacheck.check(src), [])
        self.assertLess(src.index("function ScriptInit()\nfoundry_Milestones()\n"), src.index("GateOpen('ruins')"))
        self.assertIn("function foundry_Milestones()", src)
        self.assertNotIn("foundry_Milestones", modbuild.map_script("isle", {}, []))

    def test_the_build_knows_them(self):
        with tempfile.TemporaryDirectory() as t:
            mod = Path(t)
            for d in ("missions", "encounters", "challenges", "loading/isle/2_after_act2", "loading/isle/3_after_act3"):
                (mod / d).mkdir(parents=True)
            for i in IDS:
                (mod / "missions" / f"{i}.json").write_text(json.dumps({"requires": ["act2"] if i == "sw_a3" else []}))
            (mod / "mod.json").write_text(json.dumps({"milestones": SPEC}))
            for n, a in (("ok", "act2"), ("bad", "atc2")):
                (mod / "encounters" / f"{n}.json").write_text(json.dumps({"load": "map", "after": a}))
            (mod / "challenges" / "race.json").write_text(json.dumps({"after": "act2", "until": "sw_a3"}))
            data = SimpleNamespace(milestones=milestones.load([mod]), contract_ids=milestones.contract_ids([mod]))
            self.assertEqual(data.milestones, TWO)
            result = SimpleNamespace(warnings=[])
            _run._check_stages(data, mod, result)
            self.assertEqual([w.split(":")[0] for w in result.warnings], ["encounters/bad.json", "loading/isle/3_after_act3"])


if __name__ == "__main__":
    unittest.main()
