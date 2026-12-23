import unittest

from mercfoundry import challenges, luacheck
from mercfoundry.gamesim import side_contract_starts
from mercfoundry.hashing import name_hash

RACE = {"map": "newmap", "type": "race", "title": "Coast Road Run", "description": "To the harbour.",
        "rules": ["Stay in the vehicle."], "starter": {"template": "template_mymod_technical_empty",
                                                       "position": [1, 2, 3], "heading": 90},
        "reward": 5000, "time": 150, "checkpoints": [[10, 0, 10], [20, 0, 20], [30, 0, 30]], "laps": 2,
        "faction": {"mafia": 10}}


class ChallengeTests(unittest.TestCase):
    def test_race_as_retails(self):
        c = challenges.parse("challenges/coast_road_run.json", "coast_road_run", RACE, {"newmap"})
        self.assertEqual((c["name"], c["prefix"]), ("newmap_challenge_coast_road_run", "foundry_ch_newmap_coast_road_run"))
        layer, doc = challenges.layer(c)
        self.assertEqual(layer, "newmap_challenge_coast_road_run")
        names = [o["name"] for o in doc["objects"]]
        self.assertEqual(names, ["newmap_challenge_coast_road_run_starter"] +
                         [f"newmap_challenge_coast_road_run_chk{i}" for i in (1, 2, 3)])
        self.assertTrue(all(o["from"] == "loc_playerstart" for o in doc["objects"]))
        self.assertEqual(doc["objects"][0]["yaw"], 90.0)
        q = challenges.quadrant_script("newmap", [c])
        self.assertEqual(luacheck.check(q), [])
        # retail's instance table and its ten callbacks into the framework
        for part in ("sChallengeScriptName = 'newmap_challenge_coast_road_run'",
                     "sStarterLocation = 'newmap_challenge_coast_road_run_starter'",
                     "sStarterTemplate = 'template_mymod_technical_empty'",
                     "sQuestionBoxWindowTitleKey = 'challenge.newmap.coast_road_run.title'",
                     "sQuestionBoxInsideTextKey = '[challenge.newmap.coast_road_run.description]'",
                     "tFactionImprove = { mafia = 10 }",
                     "{ sText = '[challenge.goal.time]', vValue = foundry_ch_newmap_coast_road_run GoalText }".replace(" GoalText", "GoalText"),
                     "{ sText = '[challenge.newmap.coast_road_run.rules1]' }",
                     "sFuncNamePrefix = 'foundry_ch_newmap_coast_road_run'",
                     "function challenge_SetupEvents(sQuadrant, iChapter)",
                     "challenge_Recycler_Init(tChallengeInstance)"):
            self.assertIn(part, q)
        for cb in ("Reinit", "QuestionBox", "Start", "End", "WaitForReinitOpportunity", "SetupAiInNamedVehicle",
                   "Show", "Hide", "OnStarterSpent", "OnStarterBroken"):
            self.assertIn(f"function foundry_ch_newmap_coast_road_run_{cb}(", q)
        self.assertNotIn("foundry_ChallengesOpen", q)    # no "after" or "until": as retail's
        self.assertNotIn("iLevel =", q)                  # no levels: no level in the title
        s = challenges.challenge_script(c)
        self.assertEqual(luacheck.check(s), [])
        self.assertIn("challenge_RaceInit{", s)
        self.assertIn("iTotalCheckPointsCnt = 6,", s)     # two laps of three
        self.assertIn("sChallengeName = 'newmap_challenge_coast_road_run'", s)   # its records are the map's own
        self.assertIn("Challenge_ReadStatFloat('newmap_challenge_coast_road_run', 'BestTime')", s)
        st = challenges.strings(c)
        self.assertEqual(st["challenge.newmap.coast_road_run.title"], "Coast Road Run")
        self.assertEqual(st["challenge.newmap.coast_road_run.rules1"], "Stay in the vehicle.")

    def test_other_types_and_levels(self):
        hunt = {"map": "newmap", "type": "destroy", "starter": {"template": "t_officer", "position": [0, 0, 0]},
                "reward": {"per_level": 10000, "max_level": 3}, "levels": [300, 240, 180],
                "targets": {"template": "t_truck", "positions": [[1, 0, 1], [2, 0, 2]]}, "kinds": {"rockettruck": 2}}
        aid = {"map": "newmap", "type": "deliver", "starter": {"template": "t_truck_empty", "position": [0, 0, 0]},
               "to": {"position": [5, 0, 5]}, "radius": 8, "get_out": True}
        push = {"map": "newmap", "type": "homerun", "starter": {"template": "t_wreck", "position": [0, 0, 0]},
                "levels": [25, 50], "time": 60, "closest": False,
                "spawns": [{"template": "t_d9", "position": [3, 0, 3]}], "area": {"position": [0, 0, 0], "radius": 80}}
        cs = [challenges.parse(f"challenges/{k}.json", k, d, {"newmap"})
              for k, d in (("hunt", hunt), ("aid", aid), ("push", push))]
        q = challenges.quadrant_script("newmap", cs)
        self.assertEqual(luacheck.check(q), [])
        self.assertIn("iLevel = foundry_ch_newmap_huntLevel,", q)
        self.assertIn("if i > 3 then i = 3 end\nreturn i * 10000", q)
        self.assertIn("tSpawnTemplates = { 't_d9' },\ntSpawnLocations = { 'newmap_challenge_push_spawn1' },", q)
        for c in cs:
            self.assertEqual(luacheck.check(challenges.challenge_script(c)), [], c["id"])
        hs = challenges.challenge_script(cs[0])
        self.assertIn("challenge_Spawn('newmap_challenge_hunt', 't_truck', { 'newmap_challenge_hunt_target1', "
                      "'newmap_challenge_hunt_target2' })", hs)
        self.assertIn("tTargetOdfs = { 'rockettruck' },\ntiTargetOdfQuotas = { 2 },", hs)
        self.assertIn("Utility_WriteNumberToScribbleMemory('newmap_challenge_hunt_Level', i + 1)", hs)
        ds = challenges.challenge_script(cs[1])
        self.assertIn("g_sObject = Global_GetValue('sChallengeStarterName')   -- the starter itself", ds)
        self.assertIn("bDeliverObjectMustExitVehicle = true", ds)
        # 0.398: a person starter is carried as a passenger (retail's Press Photo Op): on foot is fine
        self.assertIn("if v and Actor_GetType(v) == 'TYPE_VEHICLE_HUMAN_PLAYER' then v = nil end", ds)
        self.assertNotIn("Utility_CloseThisScript() return end\ng_sObject", ds)
        ps = challenges.challenge_script(cs[2])
        self.assertIn("if tReturns.fDistance > g then", ps)
        self.assertIn("tAreaConstraintArgs = { sLocationName = 'newmap_challenge_push_area', fRadius = 80", ps)
        self.assertIn("challenge_Init('newmap', iChapter)", challenges.free_roam_lua("newmap"))
        # 0.398: a homerun's own thrown object (retail's Hammer Toss), the starter its vehicle
        toss = challenges.parse("challenges/toss.json", "toss", {
            "map": "newmap", "type": "homerun", "starter": {"template": "t_heli", "position": [0, 0, 0]},
            "object": {"template": "t_tank", "position": [5, 0, 5]}}, {"newmap"})
        ts = challenges.challenge_script(toss)
        self.assertEqual(luacheck.check(ts), [])
        self.assertIn("challenge_Spawn('newmap_challenge_toss', { 't_tank' }, { 'newmap_challenge_toss_object' }, { nil })", ts)
        self.assertIn("local vVehicle = Utility_GetActor(sStarter)", ts)
        self.assertIn("sMeasuringPointActor = 'newmap_challenge_toss_object',", ts)
        self.assertIn("newmap_challenge_toss_object", [o["name"] for o in challenges.layer(toss)[1]["objects"]])
        # 0.398: taxi, its districts by centre and radius (tourguide_current_poi), labels its own
        taxi = challenges.parse("challenges/cab.json", "cab", {
            "map": "newmap", "type": "taxi", "starter": {"template": "t_civic", "position": [0, 0, 0]},
            "districts": [{"name": "Old Town", "centre": [0, 0, 0], "radius": 300, "fares": [[1, 0, 1]],
                           "destinations": [[2, 0, 2]]},
                          {"name": "Harbour", "centre": [500, 0, 0], "fares": [[501, 0, 1]], "destinations": [[502, 0, 2]],
                           "riders": ["t_r"]}]}, {"newmap"})
        xs = challenges.challenge_script(taxi)
        self.assertEqual(luacheck.check(xs), [])
        self.assertIn("Utility_LoadUtilityScript('newmap_foundry_taxi')", xs)
        self.assertIn("foundry_ch_newmap_cab_d1 = { 'challenge.newmap.cab.district1' }", xs)
        self.assertIn("Utility_WriteStringToScribbleMemory('tourguide_current_poi', 'foundry_ch_newmap_cab_d2')", xs)
        self.assertEqual(challenges.strings(taxi)["challenge.newmap.cab.district2"], "Harbour")
        retail = "local x\ntPOI2MapLabel = {\na = 1 }\nDebug_Assert( sPlayersVehicleODF ~= nil, 'x' )\n"
        patched = challenges.taxi_script(retail)
        self.assertIn("tPOI2MapLabel = tTaxi.tPOI2MapLabel or {", patched)
        self.assertIn("tODF2MaxSpeed.foundry_any = tTaxi.nMaxSpeed or 40 end", patched)
        with self.assertRaises(ValueError):
            challenges.taxi_script("nothing to patch")
        for bad in ({"type": "taxi"}, {"map": "sw"}, {"starter": {}}, {"checkpoints": [[0, 0, 0]]},
                    {"reward": "lots"}, {"faction": ["allies"]}):
            with self.assertRaises(ValueError, msg=bad):
                challenges.parse("challenges/x.json", "x", dict(RACE, **bad), {"newmap"})
        with self.assertRaises(ValueError):
            challenges.parse("challenges/X.json", "Bad-Name", RACE, {"newmap"})

    def test_after_and_until(self):
        # 0.623: on offer from the free roam after a contract, or until one
        from mercfoundry.luarun import Interpreter, LuaTable
        made = [challenges.parse("w", i, dict(RACE, **k), {"newmap"}) for i, k in
                (("always", {}), ("later", {"after": "SW_allies21"}), ("early", {"until": "sw_allies21"}),
                 ("between", {"after": "sw_allies21", "until": "sw_allies22"}))]
        q = challenges.quadrant_script("newmap", made)
        self.assertEqual(luacheck.check(q), [])
        for done, want in ((set(), ["always", "early"]), ({"sw_allies21"}, ["always", "later", "between"]),
                           ({"sw_allies21", "sw_allies22"}, ["always", "later"])):
            it, got = Interpreter(), []
            it.globals.update({
                "Utility_ReadNumberFromScribbleMemory": lambda k, *_: (1.0 if k[13:] in done else None,),
                "Event_RelativeTimer": lambda *_: (),
                "challenge_Recycler_Init": lambda t, *_: (got.append(t.get("sChallengeScriptName")[17:]), ())[1]})
            it.run(q, "q")
            it.call("challenge_SetupEvents", "newmap", 1.0)
            self.assertEqual(got, want)
            self.assertEqual(it.globals["g_tChallengeInstances"].getn(), len(want))
        for bad in ({"after": 3}, {"until": "a b"}, {"after": "sw_x1", "until": "sw_x1"}):
            with self.assertRaises(ValueError):
                challenges.parse("w", "x", dict(RACE, **bad), {"newmap"})

    def test_a_start_with_another_starter_gone(self):
        # 0.619: the framework's own order, in short: a start hides every one, and
        # looks at each starter's type without asking whether it's there
        util_misc = """function util_GetActorClass(a)
local t = Actor_GetType(a)
if t == 'TYPE_VEHICLE_HUMAN_GENERAL' then return 'HUMAN' end
end
function util_MissionOrChallengeAccepted() return nil end
"""
        framework = """function challenge_Init(q)
Utility_LoadUtilityScript('util_misc')
Utility_LoadUtilityScript(q .. '_challenge')
end
function challenge_Recycler_Init(t)
for i, s in ipairs({'Start', 'End', 'Reinit'}) do t['sFuncName' .. s] = t.sFuncNamePrefix .. '_' .. s end
challenge_Recycler_Spawn(t)
end
function challenge_Recycler_Reinit(t) challenge_Recycler_Spawn(t) end
function challenge_Recycler_Spawn(t)
t.sCurrentChallengeStarter = t.sStarterNameBase .. '0'
Mission_Spawn(t.sStarterTemplate, t.sCurrentChallengeStarter)
t.bIsSetup = nil
challenge_Recycler_Show(t)
end
function challenge_Recycler_ClearTable(t) end
function challenge_Recycler_Unsetup(t) t.bIsSetup = nil end
function challenge_Recycler_Show(t)
util_GetActorClass(Utility_GetActor(t.sCurrentChallengeStarter))
t.bIsSetup = true
end
function challenge_Recycler_Hide(t) challenge_Recycler_Unsetup(t) challenge_Recycler_DetectStarterSpend(t) end
function challenge_Recycler_DetectStarterSpend(t)
util_GetActorClass(Utility_GetActor(t.sCurrentChallengeStarter))
end
function challenge_Recycler_WaitForReinitOpportunity(t)
Event_ActorToLocationProximity(t.sFuncNameReinit, 'b', 'player0', t.sStarterLocation, 160, false, true)
end
function challenge_Recycler_Start(t)
challenge_HideAll()
g_Launch = t
Event_RelativeTimer('challenge_Recycler_Launch', 'b', 0)
end
function challenge_Recycler_Launch() Utility_RunLuaScript(g_Launch.sFuncNameEnd, g_Launch.sChallengeScriptName) end
function challenge_Recycler_End(t) Event_RelativeTimer('challenge_ShowAll', 'b', 0) end
"""
        chs = [challenges.parse(f"challenges/{i}.json", i, RACE, {"newmap"}) for i in ("one", "two", "three")]
        script = challenges.quadrant_script("newmap", chs)
        self.assertEqual(luacheck.check(script), [])
        built = {name_hash("challenge"): framework, name_hash("util_misc"): util_misc,
                 name_hash("newmap_challenge"): script}
        problems, report = side_contract_starts(built, "newmap")
        self.assertEqual(problems, [])
        self.assertIn("3 side contract(s)", report[0])
        # and the check does catch the old script
        built[name_hash("newmap_challenge")] = script.replace(challenges.STARTERS, "function foundry_StarterKeep() end\n")
        problems, report = side_contract_starts(built, "newmap")
        self.assertIn("newmap_challenge_one: accepted with newmap_challenge_two's starter gone, it never starts", problems)
        self.assertTrue(report[0].startswith("BAD"))
