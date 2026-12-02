import unittest

from mercfoundry import luacheck, missions


class LuaCheckTests(unittest.TestCase):
    def test_valid_lua_50(self):
        src = """-- a comment
--[[ a long
comment ]]
local a, b = 1, 2
t = { 1, 2; x = 3, ['y'] = [[long
string [[nested]] ]], f = function(...) return arg end }
function M.f(self, x) return x end
function g(x, ...)
  for i = 1, 10, 2 do if i == 3 then break end end
  for k, v in pairs(t) do print(k, v) end
  while a < b do a = a + 1 end
  repeat a = a - 1 until a <= 0
  if not x then return elseif x == 1 then return 1 else return -x .. 's' end
end
local function h() return { } end
g{ 1 } g'str' t.f(1):upper()
x = 0x1F + 1e3 + .5 - 2 ^ 2
"""
        self.assertEqual(luacheck.check(src), [])

    def test_syntax_errors(self):
        for src, want in [
            ("x = #t", "the length operator # came with Lua 5.1"),
            ("x = a % b", "% came with Lua 5.1"),
            ("if x then y = 1", "'end' expected (to close 'if' at line 1)"),
            ("if x y = 1 end", "'then' expected"),
            ("x = 'open", "unfinished string"),
            ("f()\n(g)()", "ambiguous syntax"),
            ("x", "a statement is a call or an assignment"),
            ("f() = 1", "cannot assign to a function call"),
            ("t = { 1 2 }", "'}' expected"),
            ("x = [[ never closed", "unfinished long string"),
        ]:
            problems = luacheck.check(src)
            self.assertEqual(len(problems), 1, src)
            self.assertIn(want, problems[0], src)

    def test_names(self):
        src = """function foundry_A() end
local function private() end
helper = function() end
function t.method() end
Event_ActorInBoundary('foundry_A', 'b', 'player0', 'zone', true)
Event_RelativeTimer('foundry_Missing', 'b', 2)
Event_RelativeTimer(sDynamic, 'b', 2)
Undefined_Native(1)
private()
local function f(x) x() end
"""
        defined, called, callbacks = luacheck.names(src)
        self.assertEqual(sorted(defined), ["foundry_A", "helper"])
        self.assertIn(("Undefined_Native", 8), called)
        self.assertNotIn("private", [n for n, _ in called])         # a local
        self.assertNotIn("x", [n for n, _ in called])               # a parameter
        self.assertEqual(callbacks, [("foundry_A", 5), ("foundry_Missing", 6)])
        problems = luacheck.unknown(src, {"Event_ActorInBoundary", "Event_RelativeTimer"})
        self.assertEqual(problems, ["line 8: calls Undefined_Native, which nothing defines (not this script, not the game's)",
                                    "line 6: an event calls back foundry_Missing, which nothing defines"])
        self.assertEqual(luacheck.known_names([src]) >= {"foundry_A", "Undefined_Native", "foundry_Missing"}, True)

    def test_library_calls_must_be_the_games(self):
        # the game's Lua is cut down: a library function counts only if the
        # retail scripts call it (string.len stopped a mission's start)
        retail = luacheck.known_names(["n = table.getn(t) table.insert(t, 1) s = tostring(n)"])
        self.assertEqual(retail, {"table.getn", "table.insert", "tostring", "n", "s"})     # (and what it assigns)
        src = "local s = 'x'\nn = string.len(s)\nm = table.getn(t)\nok = pcall(f)\nlocal string = {}\nstring.len(s)\n"
        self.assertEqual(luacheck.unknown(src, retail), [
            "line 2: calls string.len, which the game's scripts never use (its Lua may not have it)",
            "line 4: calls pcall, which the game's scripts never use (its Lua may not have it)"])

    def test_generated_mission_script(self):
        # every feature at once: the script must be Lua 5.0 the game compiles,
        # and every function and callback it names its own (or the game's)
        doc = {
            "ini": {"BonusFee": 1000}, "start": {"position": [1, 2, 3], "heading": 90},
            "mood": {"allies": 20, "sk": -10},
            "support": [{"item": "template_support_gunship", "count": 1}, {"item": "template_support_crate_SK"}],
            "objectives": [
                {"type": "goto", "text": "Go 'there'", "zone": "z1"},
                {"type": "destroy", "text": "Kill", "squad": "e:S", "targets": ["tank1"], "together": True},
                {"type": "escort", "text": "Escort", "squad": "e:S", "zone": "z2"},
                {"type": "deliver", "text": "Deliver", "vehicle": "car1", "zone": "z2"},
                {"type": "subdue", "text": "Take", "targets": ["gen"], "extract": True},
                {"type": "subdue", "text": "Take2", "targets": ["gen2"]},
                {"type": "subdue", "text": "Take3", "targets": ["gen3"], "deliver": "z2", "extract": True},
                {"type": "subdue", "text": "Take4", "targets": ["gen4"], "deliver": "z3"},
                {"type": "hold", "text": "Hold", "zone": "z3", "seconds": 60},
                {"type": "use", "text": "Use", "targets": ["box"], "prompt": "Plant"},
                {"type": "verify", "text": "Verify", "targets": ["ace"], "blip": "spades", "alive": 5000},
                {"type": "goto", "text": "Bonus", "zone": "z4", "bonus": 2000, "reveal": "done:1"},
                {"type": "destroy", "text": "Bonus2", "targets": ["x"], "bonus": 1000, "reveal": "zone:z5"},
            ],
            "fail": [
                {"type": "dies", "squad": "e:S"},
                {"type": "timer", "seconds": 300, "from": "starts:3", "until": "done:4"},
                {"type": "leave", "zone": "z1", "from": "zone:z1"},
                {"type": "alarm", "targets": ["alarm1"]},
                {"type": "spotted", "faction": "sk", "from": "done:2"},
                {"type": "hostile", "targets": ["guard"]},
            ],
            "radio": [{"when": "start", "text": "Hi"}, {"when": "done:1", "sound": "fio.S10START", "text": "Go"},
                      {"when": "zone:z2", "text": "Zone"}],
            "waves": [{"when": "starts:3", "squad": "e:W"}],
            "orders": [{"when": "start", "squad": "e:S", "do": "attack"},
                       {"when": "zone:z3", "squad": "e:W", "do": "path", "to": "p1"},
                       {"when": "done:2", "squad": "e:S", "do": "move", "to": "B"},
                       {"when": "start", "squad": "e:S", "do": "close"}, {"when": "start", "squad": "e:S", "do": "hold"}],
        }
        lua = missions.objectives_script("sw_allies11", doc, lambda squad: ["m1", "m2"], ["layer_a"], lambda z: [1, 2, 3])
        self.assertEqual(luacheck.check(lua), [])
        defined, called, callbacks = luacheck.names(lua)
        own = [n for n, _ in called + callbacks if n.startswith("foundry_")]
        # foundry_deck's meter: the script loads foundry_deck for it (on a deck's map only)
        loaded = {"foundry_DeckMeter"} if "Utility_LoadUtilityScript('foundry_deck')" in lua else set()
        self.assertEqual([n for n in own if n not in defined and n not in loaded], [])
        self.assertEqual(luacheck.choices(lua), [])          # every order and word is one the game has
        self.assertEqual(luacheck.check(missions.contracts_script([])), [])
        self.assertEqual(luacheck.check(missions.layers_script([{"map": "sw", "layer": "layer_a"}])), [])

    def test_ai_commands(self):
        # the game reads the command by its name's hash: any case works, an
        # unknown name gives an empty command, and Operate an unknown seat none
        src = "\n".join([
            "function f(cmd)",
            "  Ai_Command('guy', 'Atack', 'player0', 'hiPri')",
            "  Ai_CommandQueue('guy', 'patrol', 'p1', '1.0', 'hiPri')",
            "  Squad_Command('enc', 'Squad1', 'TacticalMove', 'A', 'hiPri')",
            "  Squad_CommandDefault('enc', 'Squad1', 'Sleep')",
            "  Ai_Command('guy', 'Operate', 'tank1', 'driverr')",
            "  Ai_Command('guy', 'OPERATE', 'tank1', 'Gunner', 'hiPri')",
            "  Ai_Command('guy', 'Operate', 'tank1', 'hiPri')",
            "  Ai_Command('guy', cmd, 'x')",
            "  Ai_Command('guy', 'Wa' .. 'it')",
            "end"])
        self.assertEqual(luacheck.ai_commands(src), [
            "line 2: Ai_Command gives the command 'Atack', which the game doesn't have (it has "
            + ", ".join(luacheck.AI_COMMANDS) + ")",
            "line 5: Squad_CommandDefault gives the command 'Sleep', which the game doesn't have (it has "
            + ", ".join(luacheck.AI_COMMANDS) + ")",
            "line 6: Operate's seat 'driverr' isn't one the game has (driver, gunner, passenger, nodriver, "
            "nogunner, nopassenger), so it's taken as no seat given"])

    def test_choices(self):
        # commands that take a word from a fixed set: compared by hash, so
        # case doesn't matter; the four objective types no retail script
        # names are taken by their hash; words in variables aren't checked
        src = "\n".join([
            "function f(kind)",
            "  Objective_SetTargetActor('o', 'guy', '', 'target_type_hq_sk', 'blip', true, true, true)",
            "  Objective_SetTargetVector('o', 't', '', 'TARGET_TYPE_PRIMARY', 1, 2, 3)",
            "  Effect_Explosion(x, y, z, 'Large')",
            "  Effect_Explosion(x, y, z, 'huge')",
            "  Building_SpawnerSetAlertState('sp', 'normal')",
            "  Building_SpawnerSetAlertState('sp', 'alert')",
            "  t = Utility_GetActorsInRange('TYPE_VEHICLE_BOAT_GENERAL', x, y, z, 50)",
            "  Event_OdfToVectorProximity('cb', 'b', 'veh', kind, x, y, z, 10)",
            "  Ai_Command('guy', 'Atack', 'player0')",
            "end"])
        got = luacheck.choices(src)
        self.assertEqual([g.split(",")[0] for g in got], [
            "line 3: Objective_SetTargetVector takes 'TARGET_TYPE_PRIMARY'",
            "line 5: Effect_Explosion takes 'huge'",
            "line 7: Building_SpawnerSetAlertState takes 'alert'",
            "line 8: Utility_GetActorsInRange takes 'TYPE_VEHICLE_BOAT_GENERAL'",
            "line 10: Ai_Command gives the command 'Atack'"])
        self.assertTrue(got[1].endswith("(small, medium, large), so there's no explosion"))

    def test_object_kind_comparisons(self):
        # Actor_GetType gives the 33 kind names exactly; retail itself tests
        # for TYPE_VEHICLE_HUMAN_CIVILIAN, which never comes back
        src = "\n".join([
            "local t = Actor_GetType(a)",
            "if t == 'TYPE_VEHICLE_TANKS_GENERAL' then x = 1 end",
            "if 'TYPE_VEHICLE_HUMAN_CIVILIAN' ~= t then x = 2 end",
            "if t == 'TYPE_VEHICLE_HUMAN_GENERAL' or b.sType == 'TYPE_BOUNDARY_FACTION' then x = 3 end",
            "s = 'TYPE_NOT_COMPARED'"])
        self.assertEqual(luacheck.choices(src), [
            "line 2: compares with 'TYPE_VEHICLE_TANKS_GENERAL', a type Actor_GetType never gives, so it's never "
            "equal (the nearest it gives: TYPE_VEHICLE_TANK_GENERAL)",
            "line 3: compares with 'TYPE_VEHICLE_HUMAN_CIVILIAN', a type Actor_GetType never gives, so it's never equal"])
        self.assertEqual(len(luacheck.OBJECT_KINDS), 33)

    def test_guarded_calls_and_plugin_commands(self):
        # 0.441/0.443: a call guarded by `if X then` or `elseif X then` isn't reported
        src = ("function f()\nif Foundry_Nope then Foundry_Nope() end\n"
               "if a then a() elseif Foundry_Other then Foundry_Other() end\nFoundry_Bare()\nend\n")
        found = luacheck.unknown(src, set())
        self.assertEqual([e for e in found if "Foundry_" in e and "Bare" not in e], [])
        self.assertTrue(any("Foundry_Bare" in e for e in found))           # an unguarded one still is
        # every Lua command Foundry Console registers is known to the check
        import re
        from pathlib import Path
        c = Path(__file__).resolve().parent.parent / "plugins" / "foundry-console" / "foundry_console.c"
        if c.exists():
            cmds = set(re.findall(r'add_lua_command\(h->context, "(\w+)"', c.read_text(encoding="utf-8", errors="replace")))
            self.assertEqual(sorted(cmds - set(luacheck.PLUGIN_COMMANDS)), [])


if __name__ == "__main__":
    unittest.main()
