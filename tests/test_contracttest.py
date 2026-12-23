"""Contract tests (contracttest): a contract's generated script played
through against the stand-in engine, with a small stand-in for the game's
mission scripts (mission.lua, the destroy verb, hud.lua's clock, the banter
queue), so a contract that stalls, never pays, posts a blank mail, names
something the build doesn't have or calls a function the game lacks shows
up without the retail archives."""

import math
import re
import unittest
import unittest.mock
from pathlib import Path

from mercfoundry import contracttest as ct, luacheck, missions
from mercfoundry.hashing import name_hash

FRAMEWORK = {
    "mission": """
function mission_GenericInit()
sQuadrant = Utility_ReadStringFromScribbleMemory('SkipTo_Map')
sFaction = Utility_ReadStringFromScribbleMemory('current_faction')
iMission = Utility_ReadNumberFromScribbleMemory('current_' .. sFaction .. '_mission')
sMissionAssetID = sQuadrant .. '_' .. sFaction .. iMission
HERO_FACTION = 'prokat'
Utility_SetCurrentMissionData(sMissionAssetID)
Event_RelativeTimer('mission_Init2', 'b', 1)
end
function mission_Init2() Mail_Post(sMissionAssetID .. '_initial') post_InitialNotifications() end
function mission_MissionComplete()
if pre_MissionComplete then pre_MissionComplete() end   -- as retail's
Desktop_BeginWinSequence('mission_MissionComplete3')
end
function mission_MissionComplete3()
post_MissionComplete()
local t = Utility_ReadMissionData()
Player_AdjustMoney(t.fContractFee)
if pre_MissionCleanup then pre_MissionCleanup() end
Utility_CloseThisScript()
end
function mission_MissionFailure()
if pre_MissionFailure then pre_MissionFailure() end
Desktop_BeginLoseSequence('mission_MissionFailureRetryNo', 'mission_MissionFailureRetryYes', sReasonForFailure)
end
function mission_MissionFailureRetryYes() end
function mission_MissionFailureRetryNo() if pre_MissionCleanup then pre_MissionCleanup() end Utility_CloseThisScript() end
function mission_RemoveObjective(s) end
function mission_RemoveObjectiveTarget(s, a) end
""",
    "mission_objectiveverb": """
tVerb = {}
function mission_ObjectiveDestroy(t)
for i, a in ipairs(t.actorName) do
local sMsg = 'Adding target actor ' .. a .. ' to objective ' .. t.objectiveName   -- as retail's (0.520)
tVerb[a] = t Event_ActorHitPointsLessThan('verb_Down', 'b', a, 1)
end
end
function verb_Down(a) local t = tVerb[a] t.callbackFunc(a, true, t.objectiveName) end
""",
    "mission_objective": "", "mission_objectiveverify": """
tVerify = {}
function mission_ObjectiveVerify(t)
tVerify[t.actorName] = t
Event_ActorVerified('verify_Dead', 'b', t.actorName)
Event_ActorCaptured('verify_Taken', 'b', t.actorName)
end
function verify_Dead(a) tVerify[a].callbackFunc(a, true) end
function verify_Taken(a) tVerify[a].callbackFunc(a, false) end
""",
    "util_misc": """
function util_ObjMsgPrint(t) end
function util_MissionAssetNumToMissionSeqNum(q, f, n) return n end
function util_MissionAssetNumToMissionSeqNum(q, f, n) return n end
""",
    "hud": """
HUD = { STATE = { LIMIT = 3 }, STYLE = { NORMAL = 1 } }
tHud = {}
iHud = 0
function HUD_AddTrayDisplay(t)
local l = t[1]
iHud = iHud + 1
local h = iHud
tHud[h] = t
if l.DisplayClock then
l.nValue, l.t0 = l.nStart, Mission_GetTime()
Event_RelativeTimer(function() if tHud[h] then l.fCallback(h, HUD.STATE.LIMIT) end end, 'b', l.nStart)
end
return h
end
function HUD_RemoveTrayDisplay(h) tHud[h] = nil end
function HUD_GetTrayDisplay(h)
local t = tHud[h]
if t and t[1].DisplayClock then t[1].nValue = t[1].nStart - (Mission_GetTime() - t[1].t0) end
return t
end
function HUD_TrayUpdate() end
""",
    "util_banter": """
function banter_Add(t) Audio_PlayVoiceoverCB(t[1], 'x') Event_RelativeTimer(function() t.callback() end, 'b', 2) end
""",
}

DOC = {
    "objectives": [{"type": "goto", "text": "Go", "zone": "lz"},
                   {"type": "destroy", "text": "Blow it up", "targets": ["tank1", "tank2"]}],
    "radio": [{"when": "starts:2", "text": "Now!", "delay": 6}],
    "fail": [{"type": "dies", "targets": ["doc"]}],
    "done_mail": {"subject": "Thanks", "body": "Well done"},
    "unlocks": ["template_support_x"],
}


def build(doc=DOC, extra="", squads=None):
    squads = squads or {}
    src = missions.objectives_script("sw_sk30", doc, lambda n: list(squads.get(n, [])), [],
                                     lambda z: [1.0, 2.0, 3.0]) + extra
    scripts = {name_hash(k): v for k, v in FRAMEWORK.items()}
    scripts[name_hash("sw_sk30")] = src
    w = ct.BuildWorld()
    w.known = True
    w.actors = {"tank1", "tank2", "doc"}
    w.zones = {"lz"}
    w.strings = {"mail.a.subject": "Thanks", "mail.a.body": "Well done"}
    w.emails = {"sw_sk30_initial": ("mail.a.subject", "mail.a.body"),
                "sw_sk30_done": ("mail.a.subject", "mail.a.body")}
    w.mission_ini = "[SW_SK30]\nContractFee\t\t5000\n"
    return scripts, w


def with_markers(scripts, world):
    """0.592: the world with the markers every real build adds for the
    contract's posts, drops, follows and wings (these worlds are made by hand)."""
    world.actors |= set(re.findall(r"foundry_(?:follow|wing|post|watch|drop)_sw_sk30_[0-9_]+", scripts[name_hash("sw_sk30")]))
    return world


def retail(scripts, missing=()):
    """The game's names as the framework and the contract use them: every
    call no script defines is the engine's, except `missing`."""
    from mercfoundry import luacheck
    defined, called = set(), set()
    for src in scripts.values():
        d, c, cb = luacheck.names(src)
        defined |= set(d)
        called |= {n for n, _ in c}
    own = set(missions_defined(scripts))
    # (0.504: the contract wraps a few of the engine's own, Objective_SetTargetActor's
    # kind, to log them: still the engine's)
    return {"defined": defined - own, "called": called,
            "engine": (called - (defined - own)) - set(missing)}


def missions_defined(scripts):
    from mercfoundry import luacheck
    return luacheck.names(scripts[name_hash("sw_sk30")])[0]


class ContractTestTests(unittest.TestCase):
    def run_one(self, scripts, world, missing=(), markers=True):
        if markers:
            with_markers(scripts, world)
        return ct.test_contract("sw_sk30", scripts, world, retail(scripts, missing), {})

    def test_a_contract_played_through(self):
        scripts, world = build()
        rep = self.run_one(scripts, world)
        self.assertEqual(rep.problems, [])
        steps = " | ".join(rep.steps)
        for s in ("foundry1 done", "radio: sw.sk30.radio.foundry1 text only, no recording, subtitle for ", "foundry2: 2 of 2 down", "COMPLETE"):
            self.assertIn(s, steps)
        self.assertIn("paid 5,000; mails sw_sk30_initial, sw_sk30_done; unlocked template_support_x", rep.steps[-1])

    def test_a_line_said_by_someone_there(self):
        """0.616: a radio line "from" an actor is said by them (the game's call with the actor); with them
        dead it goes on the radio; the end waits for it either way."""
        for dead, said in ((False, "radio: kan.gzh1 said by doc"), (True, "radio: kan.gzh1: doc is gone, so on the radio")):
            doc = dict(DOC, radio=[{"when": "end", "sound": "kan.gzh1", "from": "doc"}], fail=[])
            scripts, world = build(doc)
            if dead:
                scripts[name_hash("sw_sk30")] += "\nlocal fA = Actor_IsAlive\nfunction Actor_IsAlive(a) if a == 'doc' then return false end return fA(a) end\n"
            rep = self.run_one(scripts, world)
            self.assertEqual(rep.problems, [])
            steps = " | ".join(rep.steps)
            self.assertIn(said, steps)
            self.assertIn("COMPLETE", steps)

    def test_a_zone_the_build_lacks_stalls_and_is_named(self):
        doc = dict(DOC, objectives=[{"type": "goto", "text": "Go", "zone": "lzz"}] + DOC["objectives"][1:])
        scripts, world = build(doc)
        rep = self.run_one(scripts, world)
        self.assertIn("objective foundry1 zone 'lzz' isn't in the build's layers", rep.problems)
        # (the stand-in player walks into any zone, so it isn't a stall here; a
        # target that doesn't exist is)
        doc = dict(DOC, objectives=[DOC["objectives"][0], {"type": "destroy", "text": "x", "targets": ["tank9"]}])
        scripts, world = build(doc)
        rep = self.run_one(scripts, world)
        self.assertTrue(any(p.startswith("stalled at foundry2 (destroy)") for p in rep.problems), rep.problems)
        self.assertIn("objective foundry2 target 'tank9' isn't in the build's layers", rep.problems)

    def test_each_fail_condition_fails_it(self):
        scripts, world = build()
        rep = self.run_one(scripts, world)
        self.assertFalse([p for p in rep.problems if "fail condition" in p])
        # one that can't fail the contract: its callback goes nowhere
        scripts, world = build(extra="function foundry_Fail(s) end\n")
        rep = self.run_one(scripts, world)
        self.assertIn("fail condition 1 (dies) happened, but the contract didn't fail", rep.problems)

    def test_calls_the_game_lacks_and_lua_errors(self):
        scripts, world = build(extra="function foundry_NextObjectiveX() end\n"
                                     "local f = foundry_Start\nfunction foundry_Start(o) Bogus_Call(o.name) f(o) end\n")
        rep = self.run_one(scripts, world, missing={"Bogus_Call"})
        self.assertIn("calls Bogus_Call, which the game doesn't have", rep.problems)
        scripts, world = build(extra="local f = foundry_Done\nfunction foundry_Done(o) local t = {} t() f(o) end\n")
        rep = self.run_one(scripts, world)
        self.assertTrue(any("Lua error" in p and "call a table value" in p for p in rep.problems), rep.problems)

    def test_mails(self):
        scripts, world = build()
        world.strings.pop("mail.a.body")
        rep = self.run_one(scripts, world)
        self.assertIn("the mail sw_sk30_done's body (mail.a.body) has no text: it shows blank", rep.problems)
        scripts, world = build()
        world.emails.pop("sw_sk30_done")
        rep = self.run_one(scripts, world)
        self.assertIn("posts the mail sw_sk30_done, which emails.ini doesn't have", rep.problems)

    def test_no_contract_fee_is_no_payout(self):
        scripts, world = build()
        world.mission_ini = ""
        rep = self.run_one(scripts, world)
        self.assertTrue(any(p.startswith("no payout") for p in rep.problems), rep.problems)

    def test_on_foot_defend_waits_for_them_out(self):
        # 0.428: aboard, the clock stops (and says so); out, it runs from there
        doc = {"objectives": [{"type": "board", "text": "In", "targets": ["tank1"]},
                              {"type": "defend", "text": "Film", "targets": ["tank1"], "seconds": 30,
                               "on_foot": True}]}
        scripts, world = build(doc)
        world.strings["sw.sk30.obj.foundry2.foot"] = "Get them out"
        rep = self.run_one(scripts, world)
        self.assertEqual(rep.problems, [])
        steps = " | ".join(rep.steps)
        self.assertIn("foundry2: one of them is in a vehicle, clock stopped | foundry2: all on foot, clock running", steps)
        self.assertIn("foundry2 done", steps)
        # without getting out it never ends
        g = ct.ContractGame(scripts, world, set(), set())
        ct.start(g, "sw_sk30", {})
        g.advance(5)
        g.passengers.add("tank1")
        g.advance(200)
        self.assertNotIn("post_MissionComplete", g.flags)
        self.assertIn("foundry2 (defend) starts", " ".join(g.notes))

    def test_spotted_moment(self):
        # 0.494: a squad member seeing the player is a moment (here a radio line)
        doc = dict(DOC, radio=[{"when": "spotted:25:house:Guards", "text": "They saw you!"}])
        src = missions.objectives_script("sw_sk30", doc, lambda n: ["tank1"], [], lambda z: [1.0, 2.0, 3.0])
        self.assertIn("{ kind = 'spotted', key = '25:house:Guards', metres = 25, cb = 'foundry_Near1', "
                      "members = foundry_Sub({  }, { { 'house', 'Guards', { 'tank1' } } }), rk = 'house:Guards' }", src)
        self.assertIn("local d, why, wx, wz, px, pz = Foundry_Sees(a, 'player0', n.metres, 120, 4, 1, true)", src)
        scripts, world = build(doc)
        scripts[name_hash("sw_sk30")] = src
        rep = self.run_one(scripts, world)
        steps = " | ".join(rep.steps)
        # 0.509: why it counts and where they both stand
        self.assertIn("spotted: tank1 saw the player at 5 m (in the 120 degree cone, line clear), he at (0, 0), "
                      "the player at (5, 0)", steps)
        self.assertIn("player spotted: 25:house:Guards", steps)
        # 0.495: a "destroyed:" moment on the same guard doesn't kill him before he can see the player
        doc2 = dict(DOC, radio=[{"when": "spotted:25:house:Guards", "text": "They saw you!"},
                                {"when": "destroyed:tank1", "text": "Down"}])
        scripts, world = build(doc2)
        scripts[name_hash("sw_sk30")] = missions.objectives_script("sw_sk30", doc2, lambda n: ["tank1"], [],
                                                                   lambda z: [1.0, 2.0, 3.0])
        rep = self.run_one(scripts, world)
        self.assertEqual(rep.problems, [])
        self.assertIn("spotted: tank1 saw the player at 5 m", " | ".join(rep.steps))
        with self.assertRaises(ValueError):
            missions.objectives_script("sw_sk30", dict(DOC, radio=[{"when": "spotted:house:Guards", "text": "x"}]),
                                       lambda n: ["tank1"])

    def test_attacked_fail(self):
        # 0.493: the player's hit on one of them fails it; nothing else does
        doc = dict(DOC, fail=[{"type": "attacked", "targets": ["doc"]}])
        scripts, world = build(doc)
        rep = self.run_one(scripts, world)
        self.assertFalse([p for p in rep.problems if "fail condition" in p], rep.problems)
        g = ct.ContractGame(scripts, world, set(), set())
        ct.start(g, "sw_sk30", {})
        g.advance(3)
        g.pulses.append(("hostile", "doc"))
        g.advance(3)
        self.assertNotIn("FAILED", " ".join(g.notes))
        g.player_hits.append("tank1")
        g.advance(3)
        self.assertNotIn("FAILED", " ".join(g.notes))
        g.player_hits.append("doc")
        g.advance(3)
        self.assertIn("fail condition attacked: the player hit doc", " ".join(g.notes))

    def test_dies_fail_on_someone_boarded(self):
        # 0.477: a board objective on the same person took the "dies" fail's
        # place in the watch: once aboard, their death didn't fail the contract
        doc = {"objectives": [{"type": "board", "text": "In", "targets": ["doc"]},
                              {"type": "goto", "text": "Go", "zone": "lz"}],
               "fail": [{"type": "dies", "targets": ["doc"]}],
               "orders": [{"when": "start", "targets": ["doc"], "do": "board", "vehicle": "tank1"}]}
        scripts, world = build(doc)
        rep = self.run_one(scripts, world)
        self.assertEqual(rep.problems, [])

    def test_civilian_ai_escorts_and_followers_fail(self):
        """0.587 (Tunnel Rat: hostages from template_civ_prisoner ran back to
        their cell): an escort's or follower's built aiType civilian fails."""
        doc = {"objectives": [{"type": "escort", "text": "Bring", "targets": ["doc"], "zone": "lz"}],
               "orders": [{"when": "start", "targets": ["tank2"], "do": "follow"}]}
        scripts, world = build(doc)
        world.aitypes = {"doc": ("civilian", "civ_hum_prisoner"), "tank2": ("civilian", "civ_hum_a")}
        rep = ct.test_contract("sw_sk30", scripts, with_markers(scripts, world), retail(scripts), {})
        self.assertEqual(len(rep.problems), 2, rep.problems)
        self.assertTrue(rep.problems[0].startswith("escort foundry1: doc has the civilian AI (aiType civilian, model civ_hum_prisoner)"))
        self.assertIn('"aiType": "general"', rep.problems[0])
        self.assertTrue(rep.problems[1].startswith("order 1 (follow): tank2 has the civilian AI"))
        world.aitypes = {"doc": ("general", "civ_hum_prisoner"), "tank2": ("general", "")}
        self.assertEqual(ct.test_contract("sw_sk30", scripts, with_markers(scripts, world), retail(scripts), {}).problems, [])

    def test_civilian_ai_runner_fails_and_circling_is_logged(self):
        """0.590 (Sanctuary: a courier ran three circles at the market's west end
        before making for his bike): a runner an escapes fail watches, sent down
        a path, with the civilian AI fails; one running round in place is logged."""
        doc = {"objectives": [{"type": "goto", "text": "Go", "zone": "lz"}],
               "orders": [{"when": "start", "targets": ["runner"], "do": "path", "to": "flee_path", "oneway": True}],
               "fail": [{"type": "escapes", "targets": ["runner"], "zone": "lz"}]}
        scripts, world = build(doc)
        world.actors |= {"runner"}
        world.paths.add("flee_path")
        world.aitypes = {"runner": ("civilian", "civ_hum_civilian03")}
        rep = ct.test_contract("sw_sk30", scripts, world, retail(scripts), {})
        self.assertEqual(len(rep.problems), 1, rep.problems)
        self.assertTrue(rep.problems[0].startswith("order 1 (path flee_path): runner runner has the civilian AI "
                                                   "(aiType civilian, model civ_hum_civilian03): it panics under fire"))
        world.aitypes = {"runner": ("general", "civ_hum_civilian03")}
        self.assertEqual(ct.test_contract("sw_sk30", scripts, world, retail(scripts), {}).problems, [])
        src = scripts[name_hash("sw_sk30")]
        self.assertEqual(luacheck.check(src), [])
        g = ct.ContractGame(scripts, world, set(), set())
        g.positions.update({"player0": (0.0, 0.0, 0.0), "runner": (0.0, 0.0, -40.0)})
        ct.start(g, "sw_sk30", {})
        g.advance(2)
        ring = [(4.0, 0.0), (0.0, 4.0), (-4.0, 0.0), (0.0, -4.0)]   # 5.7 m a second, round a 4 m ring
        for t in range(16):
            dx, dz = ring[t % 4]
            g.positions["runner"] = (dx, 0.0, -40.0 + dz)
            g.advance(1)
        self.assertRegex(" | ".join(g.notes), r"flee: runner circling: \d+(\.\d)? m run in 12 s, \d+(\.\d)? m got, "
                                              r"at \(.*\) on flee_path")

    def ducking(self, more=(), **fail):
        """A runner with a path, then a car to board: (scripts, world)."""
        doc = {"objectives": [{"type": "destroy", "text": "Take him", "targets": ["runner"]}],
               "orders": [{"when": "start", "targets": ["runner"], "do": "path", "to": "flee_path", "oneway": True},
                          {"when": "arrived:runner", "targets": ["runner"], "do": "board", "vehicle": "car", "seat": "driver"}] + list(more),
               "fail": [dict({"type": "escapes", "targets": ["runner"], "zone": "away", "flee_speed": "walk"}, **fail)]}
        nodes = [[4.0 * i, 0.0, -40.0] for i in range(12)]
        zc = lambda z: [1.0, 2.0, 3.0]
        zc.path_end = lambda n: nodes[-1] if n == "flee_path" else None
        zc.path_points = lambda n: nodes if n == "flee_path" else None
        scripts, world = build(doc)
        scripts[name_hash("sw_sk30")] = src = missions.objectives_script("sw_sk30", doc, lambda n: [], [], zc)
        self.assertEqual(luacheck.check(src), [])
        world.actors |= {"runner", "car"}
        world.zones |= {"away"}
        world.vehicles["car"] = "TYPE_VEHICLE_CAR_GENERAL"
        world.paths.add("flee_path")
        world.placed = dict(getattr(world, "placed", {}), runner=(0.0, 0.0, -40.0), car=(60.0, 0.0, -40.0))
        return scripts, world

    def duck_game(self, drops=1, **fail):
        scripts, world = self.ducking(**fail)
        g = ct.ContractGame(scripts, world, set(), set())
        g.RUN_PATHS, g.RUN_DROPS = True, drops
        ct.start(g, "sw_sk30", {})
        return g

    def test_a_runner_who_ducks_and_stands_is_sent_on(self):
        """0.602 (Signal, in game: an airstrike near him, he ducked, then stood
        there for good): his path, and his board order, given again."""
        for speed in ("walk", "catchable"):
            g = self.duck_game(flee_speed=speed)
            g.advance(45)
            notes = " | ".join(g.notes)
            self.assertRegex(notes, r"flee: runner standing 3 s on flee_path \(command status nil.*?\): path given again \(1\), "
                                    r"nearest node \d+ of 12")
            self.assertEqual(notes.count("path given again"), 1, notes)      # once he's going it's left alone
            self.assertRegex(notes, r"board: runner standing 3 s, [\d.]+ m off car .*told to board again \(1\)")
            self.assertEqual(g.riding.get("runner"), "car", notes)
        # again and again: never given up, the tries further apart
        g = self.duck_game(drops=1000)
        g.advance(120)
        notes = [n for n in g.notes if "path given again" in n]
        self.assertGreaterEqual(len(notes), 9)
        self.assertIn("standing 10 s", notes[-1])
        # taken captive, asleep, or given another order: not
        for how in ("subdued", "asleep", "other"):
            hold = [{"when": "start", "delay": 4, "targets": ["runner"], "do": "hold"}] if how == "other" else []
            g = self.duck_game(drops=1000, more=hold)
            g.advance(3)
            if how != "other":
                getattr(g, how).add("runner")
            g.advance(40)
            notes = " | ".join(g.notes)
            self.assertNotIn("path given again", notes, how)
            self.assertEqual("order hold to" in notes, how == "other")
        # told something else on his way to the car: not told to board again
        g = self.duck_game(more=[{"when": "start", "delay": 20, "targets": ["runner"], "do": "hold"}])
        g.no_board = ("runner",)
        g.advance(60)
        notes = " | ".join(g.notes)
        self.assertIn("board: runner failed to board car: another order since (hold)", notes)
        self.assertNotIn("told to board again", notes.split("order hold to")[1])
        # nothing waits on his not boarding: he's told again for as long as he stands
        g = self.duck_game()
        g.no_board = ("runner",)
        g.advance(100)
        notes = " | ".join(g.notes)
        self.assertEqual(notes.count("runner failed to board car"), 1)
        self.assertGreaterEqual(notes.split("failed to board car")[1].count("told to board again"), 4)

    def test_the_standing_rehearsal(self):
        """0.602: test-contracts plays it again with the runner losing his order."""
        scripts, world = self.ducking()
        rep = ct.test_contract("sw_sk30", scripts, world, retail(scripts), {})
        self.assertEqual(rep.problems, [])
        src = scripts[name_hash("sw_sk30")]
        for off, what in (("function foundry_StandStep(a, w)", "standing on flee_path"),
                          ("function foundry_BoardStand(a, w)", "standing on his way to board car")):
            broken = dict(scripts)
            broken[name_hash("sw_sk30")] = src.replace(off, off + " if true then return true end")
            self.assertNotEqual(broken[name_hash("sw_sk30")], src)
            rep = ct.test_contract("sw_sk30", broken, world, retail(scripts), {})
            self.assertEqual([p for p in rep.problems if "rehearsal" in p],
                             [f"rehearsal (a runner ducks and loses his order): runner never got there: {what}"]
                             + [f"rehearsal (a runner is wedged half way): runner never got there: {what}"], rep.problems)

    def test_a_wedged_runner_gets_past(self):
        """0.608 (PA 3, in game: the ace against a bench, given the same path six
        times into it): sent back to the node before, then put on the next one."""
        def run(facing=False, near=False, marker=True, t=90, **world_):
            scripts, world = self.ducking()
            if marker:
                world.actors.add(missions.back_marker_name("sw_sk30"))
            g = ct.ContractGame(scripts, world, set(), set())
            g.RUN_PATHS, g.RUN_WEDGE, g.facing = True, True, facing
            ct.start(g, "sw_sk30", {})
            for _ in range(t):
                g.positions["player0"] = (22.0, 0.0, -40.0) if near else (200.0, 0.0, -40.0)
                g.advance(1.0)
            return g, " | ".join(g.notes)
        g, notes = run()
        self.assertIn("flee: runner wedged at (22, -40): sent back to node 5 | ", notes)
        self.assertIn("flee: runner sent on along flee_path from there", notes)
        self.assertEqual(notes.count("sent back"), 1, notes)
        self.assertIn("flee: runner wedged at (22, -40): placed on node 7, 2 m on, player 178 m off, not looking", notes)
        self.assertEqual(g.riding.get("runner"), "car", notes)
        # 0.611: kept to his node from the start, and to the one he's put on
        self.assertEqual([a for n, a in g.calls if n == "Foundry_PathNode"],
                         [("runner", "flee_path", 1.0), ("runner", "flee_path", 7.0)])
        # near and looking: only at the 6th try; near and not looking: at the 4th
        seen, hidden = run(True, True)[1], run(False, True)[1]
        self.assertIn("placed on node 7, 2 m on, player 0 m off, looking", seen)
        self.assertIn("player 0 m off, not looking", hidden)
        before = lambda s: s.split("placed on node")[0].count("path given again")
        self.assertEqual((before(hidden), before(seen)), (2, 4))
        # without its marker (an older build) he's still put on
        g, notes = run(marker=False)
        self.assertNotIn("sent back", notes)
        self.assertEqual(g.riding.get("runner"), "car", notes)
        # who gets one, and the paths' heights only there
        scripts, world = self.ducking()
        self.assertIn(", py = {", scripts[name_hash("sw_sk30")])
        doc = {"orders": [{"when": "start", "targets": ["a"], "do": "path", "to": "p", "oneway": True}]}
        self.assertEqual(missions.back_markers("sw_sk30", doc, {}), [])
        doc["fail"] = [{"type": "escapes", "targets": ["a"], "zone": "z"}]
        self.assertEqual([m["name"] for m in missions.back_markers("sw_sk30", doc, {})], ["foundry_back_sw_sk30"])

    def test_a_wedged_runner_told_to_attack_since(self):
        """0.608 (sw_china22): an attack order 25 s on is the contract's own way out."""
        doc = {"objectives": [{"type": "destroy", "text": "Take him", "targets": ["runner"]}],
               "orders": [{"when": "start", "targets": ["runner"], "do": "path", "to": "flee_path", "oneway": True},
                          {"when": "start", "delay": 10, "targets": ["runner"], "do": "attack"}],
               "fail": [{"type": "escapes", "targets": ["runner"], "zone": "away", "flee_speed": "walk"}]}
        _, world = self.ducking()
        zc = lambda z: [1.0, 2.0, 3.0]
        nodes = [[4.0 * i, 0.0, -40.0] for i in range(12)]
        zc.path_end, zc.path_points = (lambda n: nodes[-1]), (lambda n: nodes)
        scripts = {**build(doc)[0], name_hash("sw_sk30"): missions.objectives_script("sw_sk30", doc, lambda n: [], [], zc)}
        rep = ct.test_contract("sw_sk30", scripts, world, retail(scripts), {})
        self.assertEqual([p for p in rep.problems if "rehearsal" in p], [])

    def test_one_wedged_on_his_way_to_board(self):
        """0.608: sent 2 m aside, one side then the other."""
        scripts, world = self.ducking()
        world.actors.add(missions.back_marker_name("sw_sk30"))
        g = ct.ContractGame(scripts, world, set(), set())
        g.RUN_PATHS, g.no_board = True, ("runner",)
        ct.start(g, "sw_sk30", {})
        g.advance(120)
        notes = " | ".join(g.notes)
        self.assertGreaterEqual(notes.count("sent 2 m sideways"), 2)
        self.assertIn("board: runner told to board car again from there", notes)
        self.assertTrue(g.where("runner")[2] != -40.0)

    def test_a_paced_runner_still_arrives_and_boards(self):
        """0.590 (Sanctuary: courier3's bike waited on "arrived:", watched on his
        first PathMove's handle; the pacing's re-issues left it on a cleared
        command and he never boarded): each re-issue watches the new handle,
        and at his path's end he has arrived whatever the status; the board
        order is watched ("boarded" or "failed to board ...: why")."""
        doc = {"objectives": [{"type": "goto", "text": "Go", "zone": "lz"}],
               "orders": [{"when": "start", "targets": ["runner"], "do": "path", "to": "flee_path", "oneway": True},
                          {"when": "arrived:runner", "targets": ["runner"], "do": "board", "vehicle": "bike",
                           "seat": "driver"}],
               "fail": [{"type": "escapes", "targets": ["runner"], "zone": "lz"}]}
        nodes = [[3.0 * i, 0.0, -40.0] for i in range(20)]
        zc = lambda z: [1.0, 2.0, 3.0]
        zc.path_end = lambda n: nodes[-1] if n == "flee_path" else None
        zc.path_points = lambda n: nodes if n == "flee_path" else None
        src = missions.objectives_script("sw_sk30", doc, lambda n: [], [], zc)
        self.assertEqual(luacheck.check(src), [])
        scripts, world = build(doc)
        scripts[name_hash("sw_sk30")] = src
        world.actors |= {"runner", "bike"}
        world.vehicles.update({"bike": "TYPE_VEHICLE_CAR_GENERAL"})
        world.paths.add("flee_path")
        # the game: a path command's status never comes (as a cleared one's)
        class NoStatus(ct.ContractGame):
            def _ready(self, e, pulses):
                if e["kind"] == "Event_AiCommandStatus" and e["args"] and str(e["args"][0]) == "runner":
                    return None
                return super()._ready(e, pulses)
        g = NoStatus(scripts, world, set(), set())
        g.positions.update({"player0": (0.0, 0.0, 0.0), "runner": (0.5, 0.0, -40.0), "bike": (57.0, 0.0, -40.0)})
        ct.start(g, "sw_sk30", {})
        g.advance(2)
        for t in range(1, 10):                 # just short of each next node, the player gaining
            g.positions["player0"] = (6.0 * t, 0.0, 0.0)
            g.positions["runner"] = (6.0 * t - 0.5, 0.0, -40.0)
            g.advance(1)
        arms = [e for e in g.events.values() if e["kind"] == "Event_AiCommandStatus" and str(e["args"][0]) == "runner"]
        self.assertGreaterEqual(len(arms), 2, "each re-issue watched again")
        notes = " | ".join(g.notes)
        self.assertIn("(path flee_path at speed 0.6, catchable)", notes)
        self.assertNotIn("order board", notes)
        g.positions["runner"] = (56.0, 0.0, -40.0)   # at the end
        g.advance(8)
        notes = " | ".join(g.notes)
        self.assertIn("flee: runner at the end of flee_path (1 m): arrived, its moment given", notes)
        self.assertIn("board: runner told to board bike (driver), 1 m off", notes)
        self.assertRegex(notes, r"board: runner boarded bike \(driver\) after \d+ s")
        # the bike destroyed first: failed, and why
        g2 = NoStatus(scripts, world, set(), set())
        g2.positions.update(g.positions)
        g2.positions["runner"] = (0.5, 0.0, -40.0)
        ct.start(g2, "sw_sk30", {})
        g2.advance(2)
        g2.kill("bike")
        g2.positions["runner"] = (56.0, 0.0, -40.0)
        g2.advance(4)
        self.assertIn("board: runner failed to board bike: bike is destroyed or gone", " | ".join(g2.notes))

    def test_aboard_moment_and_boarded_by_an_npc_flagged(self):
        """0.590 (Crossroads' face card, Sanctuary's courier: "boarded:" is the
        player getting in): "aboard:<actor>:<vehicle>" comes when he is in it;
        "boarded:<v>" keyed to a vehicle an NPC board order fills is a problem."""
        orders = [{"when": "start", "targets": ["runner"], "do": "board", "vehicle": "bike", "seat": "driver"},
                  {"when": "aboard:runner:bike", "targets": ["bike"], "do": "path", "to": "away", "oneway": True}]
        doc = {"objectives": [{"type": "goto", "text": "Go", "zone": "lz"}], "orders": orders}
        scripts, world = build(doc)
        src = scripts[name_hash("sw_sk30")]
        self.assertIn("kind = 'aboard', name = 'runner:bike', cb = 'foundry_Moment1', who = 'runner', veh = 'bike'", src)
        self.assertEqual(luacheck.check(src), [])
        world.actors |= {"runner", "bike"}
        world.vehicles.update({"bike": "TYPE_VEHICLE_CAR_GENERAL"})
        world.paths.add("away")
        rep = ct.test_contract("sw_sk30", scripts, world, retail(scripts), {})
        self.assertEqual(rep.problems, [])
        steps = " | ".join(rep.steps)
        self.assertIn("aboard: runner is in bike", steps)
        self.assertLess(steps.index("aboard: runner is in bike"), steps.index("order path to bike"))
        bad = dict(doc, orders=[orders[0], dict(orders[1], when="boarded:bike")])
        scripts, world2 = build(bad)
        world2.actors, world2.vehicles, world2.paths = world.actors, world.vehicles, world.paths
        rep = ct.test_contract("sw_sk30", scripts, world2, retail(scripts), {})
        self.assertIn("boarded:bike is the player getting in, not runner (order 1 boards them): it never comes "
                      "when they do; key on aboard:runner:bike", rep.problems)
        with self.assertRaises(ValueError):
            build(dict(doc, orders=[orders[0], dict(orders[1], when="aboard:runner")]))

    def test_must_arrive_keep_crew_and_drive_again(self):
        """0.591 (Crossroads: the settler tech's driver got out mid-path and,
        put back, it never drove on; the getaway "destroyed" by the model before
        its drive): "must_arrive" fails a run it doesn't arrive in and keeps it
        whole till then; "keep_crew" locks it; a stuck drive is given again."""
        orders = [{"when": "start", "targets": ["tech"], "do": "path", "to": "in", "oneway": True,
                   "must_arrive": True, "keep_crew": True}]
        doc = {"objectives": [{"type": "destroy", "text": "Wreck it", "targets": ["tech"]}], "orders": orders}
        scripts, world = build(doc)
        src = scripts[name_hash("sw_sk30")]
        self.assertIn("keepcrew = true, mustarrive = true", src)
        self.assertEqual(luacheck.check(src), [])
        world.actors |= {"tech"}
        world.vehicles.update({"tech": "TYPE_VEHICLE_CAR_GENERAL"})
        world.paths.add("in")
        rep = ct.test_contract("sw_sk30", scripts, world, retail(scripts), {})
        steps = " | ".join(rep.steps)
        self.assertIn("drive: tech locked (keep_crew: ActorVehicle_Lock prokat)", steps)
        self.assertEqual([p for p in rep.problems if "must_arrive" in p], [])
        self.assertLess(steps.index("drive: tech arrived"), steps.index("foundry1 done"))
        with self.assertRaises(ValueError):
            build(dict(doc, orders=[dict(orders[0], keep_crew="yes")]))
        # stuck with a driver in: given again; driverless, then back: given again
        class Stuck(ct.ContractGame):
            def _ready(self, e, pulses):
                if e["kind"] == "Event_AiCommandStatus" and e["args"] and str(e["args"][0]) == "tech":
                    return None
                return super()._ready(e, pulses)
        doc2 = {"objectives": [{"type": "goto", "text": "Go", "zone": "lz"}],
                "orders": [dict(orders[0], must_arrive=False)]}
        scripts, world2 = build(doc2)
        world2.actors, world2.vehicles, world2.paths = world.actors, world.vehicles, world.paths
        world2.crews = {"tech": [("driver", "template_x")]}
        g = Stuck(scripts, world2, set(), set())
        g.positions.update({"tech": (0.0, 0.0, 0.0)})
        ct.start(g, "sw_sk30", {})
        g.advance(13)
        notes = " | ".join(g.notes)
        self.assertRegex(notes, r"drive: tech NOT moving 6 s: [^|]*, path in given again \(1\)")
        self.assertNotIn("given again (4)", notes)

    def test_a_dies_fail_says_where(self):
        """0.586 (Air Superiority: where the Apache went down): a "dies" fail
        logs who was lost, killed or destroyed, where, before FAILED."""
        doc = {"objectives": [{"type": "goto", "text": "Go", "zone": "lz"}],
               "fail": [{"type": "dies", "targets": ["tank1"]}]}
        scripts, world = build(doc)
        world.vehicles = {"tank1": "TYPE_VEHICLE_HELICOPTER_GENERAL"}
        world.placed = {"tank1": (1816.0, 80.0, -1654.0)}
        g = ct.ContractGame(scripts, world, set(), set())
        ct.start(g, "sw_sk30", {})
        g.advance(1.0)
        g.kill("tank1")
        g.advance(1.0)
        notes = " | ".join(g.notes)
        self.assertIn("fail condition dies: tank1 destroyed at (1816, -1654), 80 m up, the player 2456.3 m off", notes)
        self.assertLess(notes.index("fail condition dies: tank1"), notes.index("FAILED:"))

    def test_path_ordered_vehicle_watched(self):
        # 0.501: a placed vehicle (its objectType) given a oneway path is kept
        # awake and watched; a person given the same order isn't; no math.mod
        doc = {"objectives": [{"type": "goto", "text": "Go", "zone": "lz"}],
               "orders": [{"when": "start", "targets": ["tank1", "doc"], "do": "path", "to": "p1", "oneway": True,
                           "anchor": True}]}
        scripts, world = build(doc)
        world.vehicles = {"tank1": "TYPE_VEHICLE_TANK_GENERAL"}
        world.paths.add("p1")
        rep = self.run_one(scripts, world)
        self.assertEqual(rep.problems, [])
        steps = " | ".join(rep.steps)
        self.assertIn("drive: tank1 ordered: path p1 (TYPE_VEHICLE_TANK_GENERAL, PathMove handle", steps)
        self.assertIn("anchored 45 m at the end); driver none", steps)
        self.assertNotIn("drive: doc", steps)
        src = scripts[name_hash("sw_sk30")]
        tick = src[src.index("function foundry_DriveTick"):src.index("-- Attack (0.430)")]
        self.assertNotIn("math.mod", tick)

    def test_defend_post_runs_films_and_comes_back(self):
        # 0.475 (Gaza's Eyewitness reporter): out of the vehicle, a run to the
        # post, the clock only while filming there, then back into the vehicle
        doc = {"objectives": [{"type": "board", "text": "In", "targets": ["tank1"]},
                              {"type": "defend", "text": "Film", "targets": ["tank1"], "seconds": 30,
                               "on_foot": True, "post": [50, 0, 50], "watch": [50, 0, 90], "vehicle": "tank2"}]}
        scripts, world = build(doc)
        world.strings["sw.sk30.obj.foundry2.foot"] = "Let him out"
        world.actors.add("foundry_post_sw_sk30_2")
        rep = self.run_one(scripts, world)
        self.assertEqual(rep.problems, [])
        steps = " | ".join(rep.steps)
        for line in ("m from the post, running to it (MoveToActor foundry_post_sw_sk30_2)", "foundry2: tank1 at the post, filming",
                     "foundry2: at the post, filming, clock running", "foundry2: filming done, back to the vehicle",
                     "foundry2: back in the vehicle", "foundry2 done"):
            self.assertIn(line, steps)
        self.assertLess(steps.index("at the post, filming"), steps.index("filming done"))
        self.assertNotIn("film: ", steps)                         # left to his own AI: no clip
        # 0.541: held ("film_free": false): the camera raised by the press table's handle, in game
        doc["objectives"][1]["film_free"] = False
        scripts2, world2 = build(doc)
        world2.strings["sw.sk30.obj.foundry2.foot"] = "Let him out"
        world2.actors.add("foundry_post_sw_sk30_2")
        rep2 = self.run_one(scripts2, world2)
        self.assertEqual(rep2.problems, [])
        # 0.562: held under cinematic control, faced and posed once, then only
        # read until released; the check says if anything else reaches him
        steps2 = " | ".join(rep2.steps)
        self.assertIn("foundry2: tank1 at the post, filming, held under cinematic control", steps2)
        self.assertIn("film: tank1 held: cinematic control on, yaw set to ", steps2)
        self.assertIn("playing all_american_ub_law_upright_aim_idle looped (by name)", steps2)
        self.assertIn("film: tank1 held 2 s, pose still playing (read only)", steps2)
        self.assertIn("film: tank1 released (filming done) after ", steps2)
        self.assertNotIn("camera raised again", steps2)
        self.assertNotIn("turned back to film", steps2)
        self.assertNotIn("aiming at", steps2)
        self.assertLess(steps2.index("film: tank1 held:"), steps2.index("film: tank1 released"))
        # anything else reaching him while held is a problem
        key = next(k for k, v in scripts2.items() if isinstance(v, str) and "function foundry_PostHeldCheck(o, a)" in v)
        scripts3 = dict(scripts2)
        scripts3[key] = scripts2[key].replace("function foundry_PostHeldCheck(o, a)\n",
                                              "function foundry_PostHeldCheck(o, a)\nActor_SetYaw(a, 0)\n")
        world3 = world2
        rep3 = self.run_one(scripts3, world3)
        self.assertIn("touches a held filmer between 'held' and 'released': Actor_SetYaw on tank1", rep3.problems)
        # its path missing from the build's layers: said
        world.actors.discard("foundry_post_sw_sk30_2")
        rep = self.run_one(scripts, world, markers=False)
        self.assertTrue(any("post marker 'foundry_post_sw_sk30_2'" in p for p in rep.problems), rep.problems)

    def test_defend_post_held_once_he_has_stopped(self):
        """0.616 (Signal: back on the post from ducking, held mid-stride, his legs running): a held filmer
        reaching the post still moving is told to wait and held once he's stopped (3 s at most)."""
        for moving, line in ((2, "tank1 stopped after "), (99, "tank1 stopped after 3 s (3 m/s)")):
            doc = {"objectives": [{"type": "board", "text": "In", "targets": ["tank1"]},
                                  {"type": "defend", "text": "Film", "targets": ["tank1"], "seconds": 30,
                                   "on_foot": True, "post": [50, 0, 50], "watch": [50, 0, 90], "vehicle": "tank2",
                                   "film_free": False}]}
            scripts, world = build(doc)
            world.strings["sw.sk30.obj.foundry2.foot"] = "Let him out"
            world.actors.add("foundry_post_sw_sk30_2")
            key = name_hash("sw_sk30")
            src = "nFast = %d\n" % moving + scripts[key]
            src = src.replace("Actor_GetVelocity(a) or 0) or 0",
                              "(function() nFast = nFast - 1 if nFast >= 0 then return 3 end return 0 end)()) or 0")
            self.assertIn("nFast = nFast - 1", src)
            scripts[key] = src
            rep = self.run_one(scripts, world)
            self.assertEqual(rep.problems, [])
            steps = " | ".join(rep.steps)
            self.assertIn("tank1 at the post at 3 m/s: held once he has stopped", steps)
            self.assertIn(line, steps)
            self.assertLess(steps.index("held once he has stopped"), steps.index("film: tank1 held:"))

    def _post_doc(self):
        doc = {"objectives": [{"type": "board", "text": "In", "targets": ["tank1"]},
                              {"type": "defend", "text": "Film", "targets": ["tank1"], "seconds": 30,
                               "on_foot": True, "post": [50, 0, 50], "watch": [50, 0, 90], "vehicle": "tank2"}]}
        scripts, world = build(doc)
        world.strings["sw.sk30.obj.foundry2.foot"] = "Let him out"
        world.actors.add("foundry_post_sw_sk30_2")
        return scripts, world

    def test_defend_post_anchors_him_on_the_post(self):
        # 0.507: left to his own AI (the camera his), put on the post and anchored
        # there (Ai_Anchor 1 m), a line each second, unanchored before he leaves
        # 0.508: watching actors (the first alive), facing "face"
        doc = {"objectives": [{"type": "board", "text": "In", "targets": ["tank1"]},
                              {"type": "defend", "text": "Film", "targets": ["tank1"], "seconds": 30,
                               "on_foot": True, "post": [50, 0, 50], "watch": ["gone1", "doc"], "face": [50, 0, 90],
                               "vehicle": "tank2"}]}
        scripts, world = build(doc)
        world.strings["sw.sk30.obj.foundry2.foot"] = "Let him out"
        world.actors.add("foundry_post_sw_sk30_2")
        self.assertIn("wactors = { 'gone1', 'doc' }, wpick = 'first', wyaw = 180.0", scripts[name_hash("sw_sk30")])
        with unittest.mock.patch.object(ct.ContractGame, "POST_OFFSET", 3.0):
            rep = self.run_one(scripts, world)
        self.assertEqual(rep.problems, [])
        steps = " | ".join(rep.steps)
        for line in ("left to his own AI (no orders), put on the post from 3 m, anchored 1 m (strength 1)",
                     "tank1 0 m from the post, anchored 1 m (strength 1), aiming at doc",
                     "tank1 unanchored (filming done)", "foundry2 done"):
            self.assertIn(line, steps)
        self.assertGreaterEqual(steps.count("m from the post, anchored 1 m"), 25)     # each second of 30
        self.assertLess(steps.index("unanchored (filming done)"), steps.index("filming done, back to the vehicle"))
        # a spot to watch: the marker isn't an actor, the line says so
        scripts2, world2 = self._post_doc()
        world2.actors.add("foundry_watch_sw_sk30_2")
        rep2 = self.run_one(scripts2, world2)
        self.assertIn("NOT aiming at foundry_watch_sw_sk30_2 (attention type nil, handle nil, wanted nil, distance ? m), "
                      "not done: the target is not an actor", " | ".join(rep2.steps))
        # the vehicle drives off: unanchored first, then back to it
        with unittest.mock.patch.object(ct.ContractGame, "DRIVE_OFF_AT_FILM", True):
            rep = self.run_one(scripts, world)
        steps = " | ".join(rep.steps)
        self.assertLess(steps.index("unanchored (the vehicle left the post)"), steps.index("goes back to it"))
        # held ("film_free": false) has no anchor; an anchor on one held is refused
        with self.assertRaises(ValueError):
            build({"objectives": [{"type": "defend", "text": "F", "targets": ["t"], "seconds": 5, "on_foot": True,
                                   "post": [1, 0, 1], "film_free": False, "film_anchor": 2}]})

    def test_drive_in_spawned_on_its_path(self):
        # 0.508: retail's SpawnVeh: made on the path, PathMove with no priority, watched
        doc = {"objectives": [{"type": "goto", "text": "Go", "zone": "lz"}],
               "actions": [{"when": "start", "do": "spawn", "template": "template_tech", "path": "inpath",
                            "distance": 120, "speed": 0.6, "name": "tech9", "anchor": 45}]}
        scripts, world = build(doc)
        world.paths.add("inpath")
        src = scripts[name_hash("sw_sk30")]
        self.assertIn("path = 'inpath', pspeed = '0.6', pdist = 120, vname = 'tech9', anchor = 45", src)
        self.assertIn("Ai_CommandQueue(sName, 'PathMove', a.path, a.pspeed, 'oneway', 'closestnode')\n", src)
        rep = self.run_one(scripts, world)
        self.assertEqual(rep.problems, [])
        steps = " | ".join(rep.steps)
        self.assertIn("drive-in: tech9 (template_tech) made on inpath, 120 m from the player at (120, 0), "
                      "PathMove inpath 0.6 oneway closestnode, no priority", steps)
        self.assertIn("drive: tech9 ordered: drive-in inpath", steps)
        # no point on the path and no spot: tried again
        with unittest.mock.patch.object(ct.ContractGame, "DRIVE_IN_NO_POINT", True):
            rep = self.run_one(scripts, world)
        self.assertIn("drive-in template_tech: no point on inpath 120 m from the player, again in 3 s", " | ".join(rep.steps))
        # a missing path is a problem; a named one comes once
        scripts, world = build(doc)
        self.assertTrue(any("drive-in path 'inpath'" in p for p in self.run_one(scripts, world).problems))
        with self.assertRaises(ValueError):
            build({"objectives": [{"type": "goto", "text": "Go", "zone": "lz"}],
                   "actions": [{"do": "spawn", "template": "template_t", "path": "p", "name": "v", "count": 2}]})

    def test_defend_post_stalled_films_where_he_stands(self):
        # 0.480: a move that goes nowhere is asked again, then after 20 s he films there
        scripts, world = self._post_doc()
        with unittest.mock.patch.object(ct.ContractGame, "STALL_MOVES", True):
            rep = self.run_one(scripts, world)
        self.assertEqual(rep.problems, [])
        steps = " | ".join(rep.steps)
        for line in ("not getting closer, ordered again", "tank1 stalled", "tank1 filming where he stands",
                     "at the post, filming, clock running", "foundry2 done"):
            self.assertIn(line, steps)

    def test_defend_post_honk_rides_along_then_out_again(self):
        # 0.480: back in on the horn mid-post: the clock stops; out again once
        # the vehicle stands at the post, and the objective still finishes
        scripts, world = self._post_doc()
        with unittest.mock.patch.object(ct.ContractGame, "HONK_AT_FILM", True):
            rep = self.run_one(scripts, world)
        self.assertEqual(rep.problems, [])
        steps = " | ".join(rep.steps)
        for line in ("tank1 got back in (the horn?)", "the vehicle stands at the post, tank1 gets out again",
                     "filming done, back to the vehicle", "foundry2 done"):
            self.assertIn(line, steps)
        self.assertLess(steps.index("got back in"), steps.index("gets out again"))

    def test_defend_post_drive_off_takes_him_along(self):
        # 0.481: the vehicle leaves the post: he boards, rides, and is out again at the post
        scripts, world = self._post_doc()
        with unittest.mock.patch.object(ct.ContractGame, "DRIVE_OFF_AT_FILM", True):
            rep = self.run_one(scripts, world)
        self.assertEqual(rep.problems, [])
        steps = " | ".join(rep.steps)
        for line in ("the vehicle left the post, tank1 goes back to it", "tank1 back in to go along",
                     "the vehicle stands at the post, tank1 gets out again", "foundry2 done"):
            self.assertIn(line, steps)

    def test_escort_catch_up(self):
        # 0.485: one far behind runs to the player, then follows again
        doc = {"objectives": [{"type": "escort", "text": "Bring him", "targets": ["doc"], "zone": "lz",
                               "catch_up": {"beyond": 10}}]}
        scripts, world = build(doc)
        with unittest.mock.patch.object(ct.ContractGame, "ESCORT_FAR", True):
            rep = ct.test_contract("sw_sk30", scripts, world, retail(scripts), {})
        self.assertEqual(rep.problems, [])
        steps = " | ".join(rep.steps)
        for line in ("doc 30 m behind, catching up", "doc caught up (2 m), following", "COMPLETE"):
            self.assertIn(line, steps)

    def test_escort_log_and_went_back(self):
        # 0.506: a walked escort logs each one every 3 s; one turning back toward
        # where it was held is sent to the player again, along the catch-up path
        doc = {"objectives": [{"type": "escort", "text": "Bring them", "targets": ["doc", "nurse"], "zone": "lz",
                               "catch_up": {"beyond": 30, "speed": 1, "every": 3, "path": "tun_out"}}]}
        scripts, world = build(doc)
        world.actors |= {"nurse"}
        with unittest.mock.patch.object(ct.ContractGame, "ESCORT_WALK", True), \
                unittest.mock.patch.object(ct.ContractGame, "WENT_BACK", True):
            rep = ct.test_contract("sw_sk30", scripts, world, retail(scripts), {})
        self.assertEqual(rep.problems, [])
        steps = " | ".join(rep.steps)
        for line in ("nurse following, ", " m from the player, ", " m from where they were freed, command status none (Follow)",
                     "escort doc strayed ", " m toward (", "), where they were freed (", "called back: PathMove tun_out (alert ", ", order status none (Follow))",
                     "doc caught up", "COMPLETE"):
            self.assertIn(line, steps)
        self.assertNotIn("escort nurse strayed", steps)
        self.assertLess(steps.index("strayed"), steps.index("doc caught up"))
        # no path: MoveToActor; and an escort with no catch_up still re-orders one that went back
        doc["objectives"][0].pop("catch_up")
        scripts, world = build(doc)
        world.actors |= {"nurse"}
        with unittest.mock.patch.object(ct.ContractGame, "ESCORT_WALK", True), \
                unittest.mock.patch.object(ct.ContractGame, "WENT_BACK", True):
            rep = ct.test_contract("sw_sk30", scripts, world, retail(scripts), {})
        self.assertEqual(rep.problems, [])
        steps = " | ".join(rep.steps)
        for line in ("called back: MoveToActor player0 (", "doc caught up", "COMPLETE"):
            self.assertIn(line, steps)
        with self.assertRaises(ValueError):
            build({"objectives": [{"type": "escort", "text": "B", "targets": ["doc"], "zone": "lz",
                                   "catch_up": {"path": "p", "path_speed": 9}}]})

    def test_catch_up_path_from_the_next_node_ahead(self):
        # 0.611 (Tunnel Rat): the game starts someone on foot at a path's first
        # node; the contract picks the next ahead and Foundry Console holds him to it
        doc = {"objectives": [{"type": "escort", "text": "Bring him", "targets": ["doc"], "zone": "lz",
                               "catch_up": {"path": "tun_out"}}]}
        scripts, world = build(doc)
        g = ct.ContractGame(scripts, world, set(), set())
        ct.start(g, "sw_sk30", {})
        g.advance(3)
        o = g.mission_globals()["tFoundryObjectives"].get(1.0)
        g.mission_globals()["tNodes"] = None
        o.set("cpts", ct.LuaTable())
        for i, v in enumerate((10, 0, 20, 0, 40, 0, 80, 0), 1):
            o.get("cpts").set(float(i), float(v))
        for x, node in ((0, 1), (12, 2), (39, 3), (41, 4), (79, 4), (90, 4)):
            g.positions["doc"] = (float(x), 0.0, 0.0)
            g.invoke(g.mission, "foundry_EscortGo", o, "doc", 1.0)
            self.assertEqual([a for n, a in g.calls if n == "Foundry_PathNode"][-1], ("doc", "tun_out", float(node)), x)
            self.assertIn(f"doc sent along tun_out from node {node} of 4, the next ahead of him", g.notes[-1])

    def test_a_deliver_whose_vehicle_died_earlier_is_lost(self):
        # 0.550: Gaza's sw_sk20: the van destroyed while he filmed (the objective
        # before), so the next drive's destroyed event never fired: it hung
        doc = {"objectives": [{"type": "goto", "text": "Go", "zone": "lz"},
                              {"type": "deliver", "text": "Drive", "vehicle": "van", "zone": "lz",
                               "lost": "The car was destroyed."}]}
        scripts, world = build(doc)
        world.actors |= {"van"}
        g = ct.ContractGame(scripts, world, set(), set())
        ct.start(g, "sw_sk30", {})
        g.kill("van")
        ct.play(g)
        notes = " | ".join(g.notes)
        self.assertIn("foundry2: van was destroyed before it started: lost", notes)
        self.assertIn("FAILED: sw.sk30.obj.foundry2.lost", notes)

    def test_board_whatever_the_player_drives(self):
        # 0.550: "vehicle": "player": the reporter rides in the player's vehicle
        # (not the van the contract had in mind), and the escort drive completes
        doc = {"objectives": [{"type": "escort", "text": "Take him", "targets": ["doc"], "zone": "lz"}],
               "orders": [{"when": "start", "targets": ["doc"], "do": "board", "vehicle": "player", "expect": "van"}]}
        scripts, world = build(doc)
        world.actors |= {"van"}
        g = ct.ContractGame(scripts, world, set(), set())
        ct.start(g, "sw_sk30", {})
        ct.play(g)
        notes = " | ".join(g.notes)
        self.assertIn("board: doc rides with the player (boards whatever the player drives)", notes)
        self.assertRegex(notes, r"board: doc boards vehicle \d+ \(the player's, not van\)")
        self.assertRegex(notes, r"board: doc aboard vehicle \d+ \(the player's, not van\)")
        self.assertIn("COMPLETE", notes)
        # 0.551: the name check takes "player" (and checks "expect")
        rep = ct.test_contract("sw_sk30", scripts, world, retail(scripts), {})
        self.assertFalse([p for p in rep.problems if "isn't in the build's layers" in p], rep.problems)
        world.actors.discard("van")
        rep = ct.test_contract("sw_sk30", scripts, world, retail(scripts), {})
        self.assertIn("order 1's \"expect\" vehicle 'van' isn't in the build's layers", rep.problems)
        with self.assertRaises(ValueError):
            build({"objectives": doc["objectives"],
                   "orders": [{"when": "start", "targets": ["doc"], "do": "board", "vehicle": "van", "expect": "van"}]})

    def test_rider_stays_with_the_player_on_foot(self):
        # 0.565 (Gaza's sw_sk22): the player out of the vehicle, the rider out too:
        # kept by the player (Follow), called back past 6 m, not left to film
        doc = {"objectives": [{"type": "goto", "text": "Go", "zone": "lz"}],
               "orders": [{"when": "start", "targets": ["doc"], "do": "board", "vehicle": "player"}]}
        scripts, world = build(doc)
        g = ct.ContractGame(scripts, world, set(), set())
        ct.start(g, "sw_sk30", {})
        g.advance(20)
        self.assertRegex(" | ".join(g.notes), r"board: doc aboard vehicle \d+")
        g.PLAYER_CAR = None                             # the player gets out, and so does he
        g.get_out("doc")
        g.positions.update({"player0": (0.0, 0.0, 0.0), "doc": (20.0, 0.0, 0.0)})
        g.advance(3)
        notes = " | ".join(g.notes)
        self.assertIn("board: doc stays with the player on foot (Follow default)", notes)
        self.assertIn("board: doc strayed 20 m, called back", notes)
        self.assertNotIn("board: doc boards", notes.split("stays with the player on foot")[1])

    def test_hold_with_someone(self):
        """0.607 (sw_sk22, user: "both the player and the journalist be within the objective zone")."""
        doc = {"objectives": [{"type": "hold", "text": "Read", "zone": "lz", "seconds": 20, "with": ["doc"],
                               "with_text": "Bring the reporter into the zone"}]}
        scripts, world = build(doc)
        self.assertEqual(luacheck.check(scripts[name_hash("sw_sk30")]), [])
        new = lambda s=scripts: ct.ContractGame(s, world, set(), set())
        g = new()
        ct.start(g, "sw_sk30", {})
        g.positions.update({"player0": (0.0, 0.0, 0.0), "doc": (34.0, 0.0, 0.0)})
        notes = lambda: " | ".join(g.notes)
        o = lambda: _items(g.mission_globals()["tFoundryObjectives"])[0]
        src = scripts[name_hash("sw_sk30")]         # (its line counted as it's shown)
        src = src.replace("o.waitsaid = true", "o.waitsaid = true foundry_Note('line shown')")
        g = new({**scripts, name_hash("sw_sk30"): src})
        ct.start(g, "sw_sk30", {})
        g.positions.update({"player0": (0.0, 0.0, 0.0), "doc": (34.0, 0.0, 0.0)})
        g.enter("player0", "lz")
        g.advance(30)
        self.assertIn("player in the zone, waiting for doc (34 m off)", notes())
        self.assertEqual(notes().count("waiting for doc"), 1)
        self.assertNotIn("clock running", notes())
        self.assertEqual(notes().count("line shown"), 1)
        g.enter("doc", "lz")
        g.advance(15)
        self.assertIn("all in, clock running", notes())
        g.leave("doc", "lz")
        g.advance(3)
        self.assertIn("doc left the zone, clock stopped", notes())
        g.enter("doc", "lz")
        g.advance(12)                       # (from the top again: 15 + 12 s isn't 20)
        self.assertNotIn("win", g.flags)
        g.leave("player0", "lz")
        g.advance(3)
        self.assertIn("player left the zone, clock stopped", notes())
        g.enter("player0", "lz")            # the other there first
        g.advance(3)
        self.assertEqual(notes().count("all in, clock running"), 3)
        # a dead one isn't waited for
        g = new()
        ct.start(g, "sw_sk30", {})
        g.advance(2)
        g.kill("doc")
        g.enter("player0", "lz")
        g.advance(3)
        self.assertIn("all in, clock running", notes())
        # the whole contract, and one whose clock doesn't care
        self.assertEqual(ct.test_contract("sw_sk30", scripts, world, retail(scripts), {}).problems, [])
        key = name_hash("sw_sk30")
        bad = {**scripts, key: scripts[key].replace("elseif not out then\nif not o.holding", "elseif true then\nif not o.holding")}
        self.assertNotEqual(bad[key], scripts[key])
        self.assertIn("with the player alone in lz, without doc",
                      " | ".join(ct.test_contract("sw_sk30", bad, world, retail(bad), {}).problems))
        for wrong in ({"with": "doc"}, {"with": []}, {"with_text": "x"}, {"with": ["player0"]}):
            with self.assertRaises(ValueError):
                build({"objectives": [{"type": "hold", "text": "Read", "zone": "lz", "seconds": 20, **wrong}]})

    def test_rider_logged_with_the_player_at_each_hold(self):
        # 0.568 (Gaza's sw_sk22, each reading): the player steps out at a hold's
        # zone with the reporter along; where he stands is logged once, and
        # again, flagged, when he's off
        doc = {"objectives": [{"type": "hold", "text": "Read", "zone": "lz", "seconds": 20},
                              {"type": "hold", "text": "Read again", "zone": "lz2", "seconds": 20}],
               "orders": [{"when": "start", "targets": ["doc"], "do": "board", "vehicle": "player"}]}
        scripts, world = build(doc)
        world.zones |= {"lz2"}
        g = ct.ContractGame(scripts, world, set(), set())
        ct.start(g, "sw_sk30", {})
        self.assertFalse(ct.play(g), g.notes[-4:])
        notes = " | ".join(g.notes)
        for n in ("1", "2"):
            self.assertRegex(notes, r"board: doc with the player at \S*" + n + r"\S* \((lz|lz2)\): 2\.4 m, in the zone")
        self.assertNotIn("FLAGGED", notes)
        # off: out of the zone and 9 m away, at a third reading
        g2 = ct.ContractGame(scripts, world, set(), set())
        ct.start(g2, "sw_sk30", {})
        g2.advance(20)
        g2.on_foot = True
        g2.get_out("doc")
        g2.positions.update({"player0": (0.0, 0.0, 0.0), "doc": (9.0, 0.0, 0.0)})
        g2.enter("player0", "lz")
        g2.advance(8)
        notes = " | ".join(g2.notes)
        self.assertIn("m, out of the zone -- FLAGGED (over 6 m, out of the zone)", notes)

    def test_a_crouched_hold_and_the_damage_log(self):
        # 0.570 (Gaza's sw_allies21 hostages): held crouched (retail's cower),
        # ended by the escort; every hit on them logged, then their state
        doc = {"objectives": [{"type": "goto", "text": "Go", "zone": "lz"},
                              {"type": "escort", "text": "Out", "targets": ["doc"], "zone": "lz"}],
               "orders": [{"when": "start", "targets": ["doc"], "do": "hold", "stance": "crouched"}],
               "damage_log": {"targets": ["doc", "tank1"], "until": "done:1"}}
        scripts, world = build(doc)
        src = scripts[name_hash("sw_sk30")]
        self.assertIn("stance = 'crouched'", src)
        g = ct.ContractGame(scripts, world, set(), set())
        ct.start(g, "sw_sk30", {})
        g.advance(3)
        g.hp["tank1"] = 60.0
        g.advance(1)
        self.assertFalse(ct.play(g), g.notes[-4:])
        notes = " | ".join(g.notes)
        self.assertIn("hold: doc crouched (Wait default)", notes)
        self.assertIn("damage log: watching 2 (doc, tank1) until foundry1 done", notes)
        self.assertIn("damage: tank1 hit, health 100 -> 60 (by whom: not known)", notes)
        self.assertNotIn("damage: doc", notes)
        self.assertIn("damage log: 1 hit(s) on the 2 watched, at foundry1 done", notes)
        self.assertRegex(notes, r"damage log state: doc: faction \S+, alive, health 100 of 100, weapon none, "
                                r"command hold crouched \(crouched\), hits 0")
        self.assertIn("hold: doc no longer crouched (escort foundry2)", notes)
        self.assertIn("Ai_CommandDefault(a, 'Wait', 600, 'crouched', 'medPri')", src)   # retail's cower

    def test_a_stance_needs_a_hold_of_named_people(self):
        for o in ({"when": "start", "targets": ["doc"], "do": "move", "to": "A", "stance": "crouched"},
                  {"when": "start", "targets": ["doc"], "do": "hold", "stance": "prone"}):
            with self.assertRaises(ValueError):
                build({"objectives": [{"type": "goto", "text": "Go", "zone": "lz"}], "orders": [o]})

    def test_an_escort_counts_with_a_dies_fail_armed_as_it_starts(self):
        # 0.573 (Gaza's sw_allies21): a bonus "dies" on the hostages from the
        # moment the escort starts took the escort's watch, so reaching the zone
        # was never counted and hold_completion waited for ever
        doc = {"objectives": [
            {"type": "goto", "text": "Go", "zone": "lz"},
            {"type": "escort", "text": "Out", "targets": ["doc"], "zone": "lz", "bonus": 150000,
             "reveal": "done:1", "hold_completion": True},
            {"type": "goto", "text": "Leave", "zone": "lz"}],
            "fail": [{"type": "dies", "targets": ["doc"], "from": "done:1", "until": "done:2", "bonus": 2,
                      "text": "Killed."}]}
        scripts, world = build(doc)
        g = ct.ContractGame(scripts, world, set(), set())
        ct.start(g, "sw_sk30", {})
        self.assertFalse(ct.play(g), g.notes[-6:])
        notes = " | ".join(g.notes)
        self.assertIn("foundry2 done", notes)
        self.assertRegex(notes, r"COMPLETE, earned 150000 in bonuses; last objective done at [\d.]+ s, "
                                r"completed at [\d.]+ s \|")

    def test_a_remove_target_is_let_go_of_at_complete(self):
        # 0.576 (Gaza's Eyewitness): the escorted reporter kept the escort's
        # Follow default after COMPLETE and trailed the player, never unseen
        doc = {"objectives": [{"type": "escort", "text": "Out", "targets": ["doc"], "zone": "lz"}],
               "remove": [{"targets": ["doc"], "near": 10, "far": 40}]}
        scripts, world = build(doc)
        g = ct.ContractGame(scripts, world, set(), set())
        ct.start(g, "sw_sk30", {})
        g.advance(5.0)
        src = dict(g.mission_globals())
        self.assertFalse(ct.play(g), g.notes[-6:])
        g.advance(10.0)
        notes = " | ".join(g.notes)
        self.assertIn("end: doc released (orders cleared, default Wait)", notes)
        self.assertEqual(g.ai_default.get("doc"), "Wait")
        self.assertEqual([p for p in ct._results(g, "sw_sk30", src) if "doc" in p], [])
        g.ai_default["doc"] = "Follow"           # as before 0.576
        self.assertIn("doc is to be removed but still has a Follow default after COMPLETE (it trails the player)",
                      ct._results(g, "sw_sk30", src))

    def test_hold_completion_waits_for_a_started_bonus(self):
        # 0.572 (Gaza's sw_allies21): the last primary done while the hostages'
        # escort (a bonus) is still under way: with "hold_completion" the end
        # waits for it; without, the COMPLETE line names it unearned
        for hold in (True, False):
            esc = {"type": "escort", "text": "Out", "targets": ["doc"], "zone": "lz", "bonus": 150000,
                   "reveal": "start"}
            if hold:
                esc["hold_completion"] = True
            doc = {"objectives": [{"type": "goto", "text": "Go", "zone": "lz"}, esc]}
            scripts, world = build(doc)
            g = ct.ContractGame(scripts, world, set(), set())
            ct.start(g, "sw_sk30", {})
            g.advance(2)
            g.invoke(g.mission, "foundry_Finish")
            g.advance(2)
            notes = " | ".join(g.notes)
            if hold:
                self.assertIn("complete: waiting for bonus foundry2 (escort)", notes)
                self.assertNotIn("COMPLETE", notes)
                self.assertFalse(ct.play(g), g.notes[-4:])
                notes = " | ".join(g.notes)
                self.assertIn("complete: foundry2 done, completing", notes)
                self.assertRegex(notes, r"COMPLETE, earned 150000 in bonuses; last objective done at [\d.]+ s, "
                                        r"completed at [\d.]+ s \|")
            else:
                self.assertIn("bonus foundry2 (escort) started, not earned (still under way)", notes)
        with self.assertRaises(ValueError):
            build({"objectives": [{"type": "goto", "text": "Go", "zone": "lz", "hold_completion": True}]})

    def test_a_held_end_is_told(self):
        # 0.611 (Tunnel Rat: the ace verified, then silence, the hostages inside):
        # once his screen has closed, the bonus shown again and its "held:" lines
        objs = [dict(CARD_DOC["objectives"][0]), {"type": "escort", "text": "Out", "targets": ["nurse"], "zone": "lz",
                                                  "bonus": 150000, "reveal": "start", "hold_completion": True}]
        doc = dict(CARD_DOC, objectives=objs, radio=[{"when": "held:2", "text": "They're still inside."},
                                                     {"when": "end", "text": "Good work."}])
        scripts, world = build(doc)
        world.actors |= {"nurse"}
        rep = ct.test_contract("sw_sk30", scripts, world, retail(scripts), {})
        self.assertEqual(rep.problems, [])
        g = ct.ContractGame(scripts, world, set(), set())
        g.HOLD_BACK = True
        ct.start(g, "sw_sk30", {})
        g.advance(5)
        self.assertIsNone(ct.play(g))
        notes = " | ".join(g.notes)
        order = [notes.index(s) for s in ("complete: waiting for bonus foundry2", "verify screen: clubs2 closed",
                                          "complete: foundry2 shown again", "radio.foundry1 ", "complete: foundry2 done",
                                          "complete: the lines for the end", "radio.foundry2 ", "COMPLETE")]
        self.assertEqual(order, sorted(order), notes)
        self.assertEqual(notes.count("shown again"), 1)
        # not told, or the last lines over the verify screen: caught
        key = name_hash("sw_sk30")
        for old, new, want in (("held.heldSaid = true\n", "held.heldSaid = true\nif true then return end\n", "stalled at"),):
            bad = dict(scripts)
            self.assertIn(old, bad[key])
            bad[key] = bad[key].replace(old, new)
            rep = ct.test_contract("sw_sk30", bad, world, retail(bad), {})
            self.assertTrue(any(want in p for p in rep.problems), rep.problems)
        with self.assertRaisesRegex(ValueError, "never waits"):
            build(dict(doc, radio=[{"when": "held:1", "text": "x"}]))

    def test_lines_for_the_end_wait_for_the_last_card(self):
        # 0.611 (PIJ 3): the last line played between the verify screen and the completion
        doc = dict(CARD_DOC, radio=[{"when": "end", "text": "Good work."}])
        scripts, world = build(doc)
        rep = ct.test_contract("sw_sk30", scripts, world, retail(scripts), {})
        self.assertEqual(rep.problems, [])
        key, gate = name_hash("sw_sk30"), "if not tFoundryCards[1] then foundry_EndSaid() end"
        bad = dict(scripts)
        self.assertIn(gate, bad[key])
        bad[key] = bad[key].replace(gate, "foundry_EndSaid()")
        rep = ct.test_contract("sw_sk30", bad, world, retail(bad), {})
        self.assertIn("its lines for the end started before the last verify screen closed", rep.problems)

    def test_a_captive_or_bystander_never_drives(self):
        """0.593 (Signal's getaway): its driver out and subdued beside it isn't put back at the wheel, nor is a passer-by."""
        doc = {"objectives": [{"type": "goto", "text": "Go", "zone": "lz"}],
               "orders": [{"when": "start", "targets": ["runner"], "do": "board", "vehicle": "truck", "seat": "driver"},
                          {"when": "aboard:runner:truck", "targets": ["truck"], "do": "path", "to": "away", "oneway": True}]}
        def drive():
            scripts, world = build(doc)
            world.actors |= {"truck", "runner", "passer"}
            world.vehicles["truck"] = "TYPE_VEHICLE_CAR_GENERAL"
            world.paths.add("away")
            g = ct.ContractGame(scripts, world, set(), set())
            ct.start(g, "sw_sk30", {})
            g.advance(8)
            self.assertEqual(g.riding.get("runner"), "truck")
            g.riding.pop("runner"); g.seats.pop("runner", None); g.passengers.discard("runner")      # he bails out
            return g
        g = drive()
        g.near_people = ("passer",)
        g.advance(12)
        self.assertNotIn("told to drive truck", " | ".join(g.notes))
        self.assertIn("(nobody on foot within 15 m who was aboard or told to board, and is free)", " | ".join(g.notes))
        g.near_people = ("passer", "runner")                    # free and by it: he may
        g.advance(12)
        self.assertIn("board: runner, ", " | ".join(g.notes))
        g = drive()
        g.near_people = ("runner",)
        g.subdued.add("runner")
        g.advance(20)
        self.assertNotIn("told to drive truck", " | ".join(g.notes))
        self.assertNotIn("runner", g.riding)
        g = drive()                                             # subdued after he was told to
        g.near_people, g.no_board = ("runner",), ("runner",)
        while "runner, " not in " | ".join(g.notes):
            g.advance(1)
        g.subdued.add("runner")
        g.advance(20)
        self.assertIn("board: runner is a captive now: not put in truck", " | ".join(g.notes))
        self.assertNotIn("runner", g.riding)

    def test_unboarded_moment(self):
        """0.593: a board order that failed, he and the vehicle still there: its own moment."""
        doc = {"objectives": [{"type": "goto", "text": "Go", "zone": "lz"}],
               "orders": [{"when": "start", "targets": ["runner"], "do": "board", "vehicle": "truck", "seat": "driver"},
                          {"when": "unboarded:runner:truck", "targets": ["runner"], "do": "path", "to": "away", "oneway": True}]}
        def play(**kw):
            scripts, world = build(doc)
            world.actors |= {"truck", "runner"}
            world.vehicles["truck"] = "TYPE_VEHICLE_CAR_GENERAL"
            world.paths.add("away")
            self.assertEqual(luacheck.check(scripts[name_hash("sw_sk30")]), [])
            g = ct.ContractGame(scripts, world, set(), set())
            for k, v in kw.items():
                setattr(g, k, v)
            ct.start(g, "sw_sk30", {})
            return g, scripts, world
        g, scripts, world = play(no_board=("runner",))
        g.advance(30)
        notes = " | ".join(g.notes)
        self.assertIn("runner failed to board truck", notes)
        self.assertIn("order path to runner", notes)
        g, _, _ = play()                                        # he boards: not sent on foot
        g.advance(30)
        self.assertNotIn("order path to runner", " | ".join(g.notes))
        for gone in ("dead", "subdued"):
            g, _, _ = play(no_board=("runner",))
            getattr(g, gone).add("runner" if gone == "subdued" else "truck")
            g.advance(30)
            self.assertIn("runner failed to board truck", " | ".join(g.notes))
            self.assertNotIn("order path to runner", " | ".join(g.notes))
        # the normal run never needs it: not a problem
        self.assertEqual(ct.test_contract("sw_sk30", scripts, world, retail(scripts), {}).problems, [])

    def test_a_driver_escapes_while_the_player_chases(self):
        """0.593: riding only excuses him in the player's own vehicle."""
        doc = {"objectives": [{"type": "goto", "text": "Go", "zone": "lz"}],
               "fail": [{"type": "escapes", "targets": ["officer"], "zone": "away"}]}
        for his, lost in (("humvee", True), ("jeep", False)):
            scripts, world = build(doc)
            world.actors |= {"officer", "humvee", "jeep"}
            world.zones |= {"lz", "away"}
            g = ct._new_game(scripts, world, retail(scripts))
            ct.start(g, "sw_sk30", {})
            g.advance(5.0)
            g.passengers |= {"officer", "player0"}
            g.riding.update({"officer": his, "player0": "jeep"})
            g.enter("officer", "away")
            g.advance(2.0)
            self.assertEqual("lose" in g.flags, lost, " | ".join(g.notes))

    def test_a_driverless_follower_gets_its_crew_back_in(self):
        # 0.565 (Gaza's sw_sk21 truck 2): its civilian driver stood behind it; the
        # follow seats him (Operate 'driver'); with nobody by it, a problem
        doc = {"objectives": [{"type": "goto", "text": "Go", "zone": "lz"}],
               "orders": [{"when": "start", "targets": ["truck"], "do": "follow"}]}
        scripts, world = build(doc)
        world.actors |= {"truck"}
        world.vehicles["truck"] = "TYPE_VEHICLE_CAR_GENERAL"
        world.crews["truck"] = [("driver", "template_civ_driver")]
        world.types = {"template_civ_driver": "type_vehicle_human_civilian"}
        g = ct.ContractGame(scripts, world, set(), set())
        self.assertEqual(g.stood_by, {"truck_crew1": "truck"})
        ct.start(g, "sw_sk30", {})
        g.advance(15)
        notes = " | ".join(g.notes)
        self.assertIn("board: truck_crew1, ", notes)
        self.assertIn("told to drive truck (it has no driver)", notes)
        self.assertIn("board: truck_crew1 aboard truck (driver)", notes)
        self.assertNotIn("a driven or following vehicle has no driver: truck", ct._code_problems(g, set()))
        # nobody by it: given up after 30 s, and the contract test says so
        g = ct.ContractGame(scripts, world, set(), set())
        g.stood_by.clear()
        ct.start(g, "sw_sk30", {})
        g.advance(40)
        notes = " | ".join(g.notes)
        self.assertIn("board: no driver for truck (nobody on foot within 15 m)", notes)
        self.assertIn("board: no driver for truck after 30 s", notes)
        self.assertIn("a driven or following vehicle has no driver: truck", ct._code_problems(g, set()))

    def test_a_later_order_ends_a_follow_and_who_got_out_never_drives(self):
        # 0.567 (Gaza's sw_china22): car2 followed the player, then its crew got
        # out (an "exit" order) and it was told to hold: the hold ends the watch,
        # and the men ordered out are never picked to drive
        doc = {"objectives": [{"type": "goto", "text": "Go", "zone": "lz"}],
               "orders": [{"when": "start", "targets": ["truck"], "do": "follow"},
                          {"when": "start", "targets": ["pij3"], "do": "exit"}]}
        scripts, world = build(doc)
        world.actors |= {"truck", "pij3"}
        world.vehicles["truck"] = "TYPE_VEHICLE_CAR_GENERAL"
        g = ct.ContractGame(scripts, world, set(), set())
        g.near_people = ("pij3",)
        ct.start(g, "sw_sk30", {})
        g.advance(10)
        notes = " | ".join(g.notes)
        self.assertIn("board: no driver for truck (nobody on foot within 15 m)", notes)
        self.assertNotIn("told to drive truck", notes)
        g.invoke(g.mission, "foundry_OrderEnds", "truck", "hold")
        g.advance(10)
        notes = " | ".join(g.notes)
        self.assertIn("follow: truck ended (order hold)", notes)
        self.assertIn("drive: truck watch ended (order hold)", notes)
        after = notes.split("watch ended (order hold)")[1]
        self.assertNotIn("drive: truck", after)
        self.assertNotIn("follow: truck", after)

    def test_attack_works_through_a_squad(self):
        # 0.430: "target_squad": one member at a time, the next once it's down
        doc = {"objectives": [{"type": "goto", "text": "Go", "zone": "lz"}],
               "orders": [{"when": "start", "targets": ["tank1"], "do": "attack", "target_squad": "enc:Foes"},
                          {"when": "start", "squad": "enc:Friends", "do": "attack", "target": "doc"}]}
        members = {"enc:Foes": ["f1", "f2"], "enc:Friends": ["s1"]}
        scripts, world = build()
        scripts[name_hash("sw_sk30")] = missions.objectives_script("sw_sk30", doc, lambda n: members[n], [],
                                                                   lambda z: [1.0, 2.0, 3.0])
        world.actors |= {"f1", "f2", "s1"}
        g = ct.ContractGame(scripts, world, set(), set())
        ct.start(g, "sw_sk30", {})
        g.advance(3)
        notes = " | ".join(g.notes)
        self.assertIn("order attack: tank1 on f1", notes)
        self.assertIn("order attack to enc:Friends", notes)
        g.kill("f1")
        g.advance(4)
        self.assertIn("order attack: tank1 on f2", " | ".join(g.notes))
        g.kill("f2")
        g.advance(4)
        self.assertIn("order attack: enc:Foes all down", " | ".join(g.notes))

    def test_stage_starts_with_joined_men_dead_and_gone(self):
        """0.521 (Gaza's 0.518 crash): men joined a squad, then one died and one
        was removed before a destroy on it started; morale, the distance log, an
        attack and a dead: moment read the squad all along. Nothing is asked of
        the game about the one who's gone (only Utility_DoesActorExist), the
        dead one counts, and no Lua error."""
        doc = {"objectives": [{"type": "goto", "text": "Go", "zone": "z1"},
                              {"type": "destroy", "text": "Kill them", "squads": ["enc1:Lorry1"], "expect": 3}],
               "radio": [{"when": "dead:enc1:Lorry1", "text": "All down"}],
               "orders": [{"when": "start", "squad": "enc1:Fence", "do": "attack", "target_squad": "enc1:Lorry1",
                           "pick": "seen"}],
               "distance_log": {"squads": ["enc1:Lorry1"], "to": [0, 0], "every": 3}}
        members = {"enc1:Lorry1": [], "enc1:Fence": ["f1"]}
        scripts, world = build()
        scripts[name_hash("sw_sk30")] = missions.objectives_script("sw_sk30", doc, lambda n: members[n], [],
                                                                   lambda z: [1.0, 2.0, 3.0])
        world.actors |= {"f1", "r1", "r2", "r3"}
        world.zones.add("z1")
        g = ct.ContractGame(scripts, world, set(), set())
        g.positions.update({"player0": (0.0, 0.0, 0.0), "f1": (0.0, 0.0, 0.0), "r1": (30.0, 0.0, 0.0),
                            "r2": (40.0, 0.0, 0.0), "r3": (50.0, 0.0, 0.0)})
        ct.start(g, "sw_sk30", {})
        g.squads["enc1:Lorry1"] = ["r1", "r2", "r3"]
        g.advance(7)
        g.kill("r1")
        g.removed.add("r2")                   # gone from the world (despawned, removed)
        g.advance(7)
        g.enter("player0", "z1")              # the destroy starts now
        g.advance(8)
        notes = " | ".join(g.notes)
        self.assertEqual(g.errors, [])
        self.assertEqual(sorted(g.gone_calls), [])
        self.assertIn("foundry2 (destroy) starts", notes)
        self.assertIn("foundry2: 2 of 3 down", notes)             # r1 dead, r2 gone (seen before): both count
        g.kill("r3")
        g.advance(4)
        notes = " | ".join(g.notes)
        self.assertIn("foundry2 done", notes)
        self.assertEqual(sorted(g.gone_calls), [])

    def test_squads_read_as_the_mission_runs(self):
        """0.517: a squad with no placed men gains them as it runs (the game's
        list, a spawn's "squad"); destroy "squads" with "expect", the attack,
        the distance log and the squad's dead: moment all count them."""
        doc = {"objectives": [{"type": "destroy", "text": "Kill them", "squads": ["enc1:Lorry1"], "expect": 3}],
               "radio": [{"when": "dead:enc1:Lorry1", "text": "All down"}],
               "orders": [{"when": "start", "squad": "enc1:Fence", "do": "attack", "target_squad": "enc1:Lorry1",
                           "pick": "seen"}],
               "actions": [{"when": "start", "delay": 4, "do": "spawn", "template": "template_x", "at": [50, 0, 0],
                            "attack": False, "squad": "enc1:Lorry1"}],
               "distance_log": {"squads": ["enc1:Lorry1"], "to": [0, 0], "every": 5}}
        members = {"enc1:Lorry1": [], "enc1:Fence": ["f1"]}
        scripts, world = build()
        scripts[name_hash("sw_sk30")] = missions.objectives_script("sw_sk30", doc, lambda n: members[n], [],
                                                                   lambda z: [1.0, 2.0, 3.0])
        world.actors |= {"f1", "r1", "r2"}
        g = ct.ContractGame(scripts, world, set(), set())
        g.positions.update({"player0": (0.0, 0.0, 0.0), "f1": (0.0, 0.0, 0.0), "r1": (30.0, 0.0, 0.0), "r2": (40.0, 0.0, 0.0)})
        ct.start(g, "sw_sk30", {})
        g.advance(2)
        self.assertNotIn("foundry1 done", " | ".join(g.notes))
        g.squads["enc1:Lorry1"] = ["r1", "r2"]          # the game now lists two in it (a drop's riders)
        g.advance(8)
        notes = " | ".join(g.notes)
        r1 = f"actor {int(g.ids['r1'])}"                  # the game's list gives handles, logged by their number
        self.assertEqual(g.errors, [])
        for s in (f"squad: enc1:Lorry1 +{r1} (listed in the squad), 1 in it, 1 alive",
                  "squad: enc1:Lorry1 +sw_sk30_s1_1 (spawned)",
                  f"attack: enc1:Fence on {r1} (nearest), 30 m",
                  "distance: enc1:Lorry1, 3 alive"):
            self.assertIn(s, notes)
        g.kill("r1")
        g.kill("r2")
        g.advance(4)
        notes = " | ".join(g.notes)
        self.assertIn("foundry1: 2 of 3 down", notes)
        self.assertNotIn("squad wiped out: enc1:Lorry1", notes)
        # 0.520: retail's verb (which concatenates each actor) gets names only; the
        # game's handles are marked and counted by Foundry (Gaza's crash at the stage start)
        from mercfoundry.luarun import Handle
        self.assertEqual(g.errors, [])           # the stand-in verb concatenates as retail's
        self.assertTrue(any(name == "Objective_SetTargetActor" and isinstance(args[1], Handle)
                            for name, args in g.calls))
        g.kill("sw_sk30_s1_1")
        g.advance(4)
        notes = " | ".join(g.notes)
        self.assertIn("foundry1: 3 of 3 down", notes)
        self.assertIn("squad wiped out: enc1:Lorry1", notes)
        # no placed men and no "expect": refused (it would be done at the first death)
        with self.assertRaises(ValueError):
            missions.objectives_script("sw_sk30", dict(doc, objectives=[{"type": "destroy", "text": "K", "squads": ["enc1:Lorry1"]}]),
                                       lambda n: members[n], [], lambda z: [1.0, 2.0, 3.0])

    def test_crewed_spawn_drop_into_an_empty_squad(self):
        """0.518: retail's SpawnAPC form in the sim: a template's crew is seated
        as it's made (RiderOccupant_X by RiderType_X), the drop puts the
        passengers in an empty squad, an exit order on that squad reaches them,
        and a destroy with "expect" counts them."""
        doc = {"objectives": [{"type": "destroy", "text": "Kill them", "squads": ["enc1:Lorry1"], "expect": 3}],
               "actions": [{"when": "start", "do": "spawn", "template": "template_lorry", "path": "inpath",
                            "name": "lorry1"},
                           {"when": "start", "delay": 1, "do": "drop", "vehicle": "lorry1", "path": "inpath",
                            "squad": "enc1:Lorry1", "node": "A"}],
               "orders": [{"when": "start", "delay": 2, "squad": "enc1:Lorry1", "do": "exit"}]}
        scripts, world = build()
        scripts[name_hash("sw_sk30")] = missions.objectives_script("sw_sk30", doc, lambda n: [], [],
                                                                   lambda z: [1.0, 2.0, 3.0])
        world.paths.add("inpath")
        world.crews["template_lorry"] = [("driver", "template_d"), ("passenger", "template_s"),
                                         ("passenger", "template_s"), ("gunner", "template_g")]
        g = ct.ContractGame(scripts, world, set(), set())
        g.positions.update({"player0": (0.0, 0.0, 0.0)})
        ct.start(g, "sw_sk30", {})
        g.advance(6)
        notes = " | ".join(g.notes)
        self.assertEqual(g.errors, [])
        for s in ("driver guid: 0x", "gunners 1 (guid: 0x", "passengers 2 (guid: 0x",    # handles, as the game's
                  f"squad: enc1:Lorry1 +actor {int(g.ids['lorry1_crew2'])} (aboard lorry1), 1 in it, 1 alive",
                  f"squad: enc1:Lorry1 +actor {int(g.ids['lorry1_crew3'])} (aboard lorry1), 2 in it, 2 alive",
                  "order exit to enc1:Lorry1"):
            self.assertIn(s, notes)
        self.assertNotIn(f"actor {int(g.ids.get('lorry1_crew1', -1))} (aboard", notes)   # the driver isn't a rider of the drop
        self.assertIn("act = 'exit', enc = 'enc1', squad = 'Lorry1', members = foundry_Sub({  }, { { 'enc1', 'Lorry1', {  } } })",
                      scripts[name_hash("sw_sk30")])         # the exit order reads the squad as it runs
        self.assertNotIn("lorry1_crew2", g.riding)               # out
        self.assertEqual(g.riding.get("lorry1_crew1"), "lorry1")   # the driver stays
        for r in ("lorry1_crew2", "lorry1_crew3"):
            g.kill(r)
        g.advance(3)
        self.assertIn("foundry1: 2 of 3 down", " | ".join(g.notes))

    def test_stalled_drop_drives_to_its_marker_and_lands(self):
        """0.522: a drop whose PathMove never ends (Gaza's 0.521 paths weren't
        loaded) drives to the marker at its path's last node by MoveToActor,
        lands within 30 m, and its riders join the squad, get out and go on;
        squad orders given while they're aboard reach them by name."""
        doc = {"objectives": [{"type": "destroy", "text": "Kill them", "squads": ["enc1:Lorry1"], "expect": 3}],
               "actions": [{"when": "start", "do": "spawn", "template": "template_lorry", "path": "inpath",
                            "name": "lorry1"},
                           {"when": "start", "delay": 1, "do": "drop", "vehicle": "lorry1", "path": "inpath",
                            "squad": "enc1:Lorry1", "attack": True}],
               "orders": [{"when": "start", "delay": 2, "squad": "enc1:Lorry1", "do": "close"}]}
        scripts, world = build()
        scripts[name_hash("sw_sk30")] = missions.objectives_script("sw_sk30", doc, lambda n: [], [],
                                                                   lambda z: [1.0, 2.0, 3.0])
        world.paths.add("inpath")
        mark = missions.drop_marker_name("sw_sk30", 2)
        world.actors.add(mark)
        world.placed[mark] = (100.0, 0.0, 0.0)
        world.crews["template_lorry"] = [("driver", "template_d"), ("passenger", "template_s"),
                                         ("passenger", "template_s")]
        g = ct.ContractGame(scripts, world, set(), set())
        g.STALL_DROPS = True
        g.positions.update({"player0": (120.0, 0.0, 0.0), "lorry1": (400.0, 0.0, 0.0)})
        ct.start(g, "sw_sk30", {})
        g.advance(30)
        notes = " | ".join(g.notes)
        self.assertEqual(g.errors, [])
        for s in ("order close: also 2 of enc1:Lorry1 still aboard (not in its squad yet), by name",
                  f"drop: lorry1 stalled on inpath, drives to {mark}, the path's last node by MoveToActor",
                  f"drop: lorry1 within 30 m of {mark} (10 m): landed (by MoveToActor)",
                  "drop: lorry1 unloaded 2", "m from the player, at (270, 0)"):
            self.assertIn(s, notes)
        self.assertIn(("drive to", ("lorry1", mark)), g.calls)
        self.assertNotIn("lorry1_crew2", g.riding)               # out
        self.assertEqual(world.placed[mark], (100.0, 0.0, 0.0))
        # the marker is made by the build, at the path's last node
        self.assertEqual(missions.drop_markers("sw_sk30", doc, {"inpath": {"points": [[0, 0, 0], [5, 1, 9]]}}),
                         [{"from": missions.POST_MARKER_FROM, "name": mark, "position": [5.0, 1.0, 9.0], "yaw": 0.0}])

    def test_attack_picks_a_foe_they_can_see(self):
        """0.515: "pick": "seen": the nearest foe one of them sees, else the
        nearest; picked again every 3 s; the player too with "player"."""
        doc = {"objectives": [{"type": "goto", "text": "Go", "zone": "lz"}],
               "orders": [{"when": "start", "squad": "enc:Att", "do": "attack", "target_squad": "enc:Def",
                           "pick": "seen", "player": True}]}
        members = {"enc:Def": ["d1", "d2"], "enc:Att": ["a1", "a2"]}
        scripts, world = build()
        scripts[name_hash("sw_sk30")] = missions.objectives_script("sw_sk30", doc, lambda n: members[n], [],
                                                                   lambda z: [1.0, 2.0, 3.0])
        world.actors |= {"d1", "d2", "a1", "a2"}
        g = ct.ContractGame(scripts, world, set(), set())
        g.positions.update({"player0": (200.0, 0.0, 0.0), "a1": (0.0, 0.0, 0.0), "a2": (10.0, 0.0, 0.0),
                            "d1": (20.0, 0.0, 0.0), "d2": (60.0, 0.0, 0.0)})
        g.sees.add("a1>d2")                       # d1 is nearer, behind a wall; d2 is in sight
        ct.start(g, "sw_sk30", {})
        g.advance(2)
        self.assertIn("attack: enc:Att on d2 (seen), 50 m", " | ".join(g.notes))
        g.sees.discard("a1>d2")                   # nobody in sight: the nearest
        g.advance(4)
        self.assertIn("attack: enc:Att on d1 (nearest), 10 m", " | ".join(g.notes))
        g.kill("d1")
        g.kill("d2")
        g.advance(4)
        self.assertIn("attack: enc:Att on player0 (nearest), 190 m", " | ".join(g.notes))
        for bad in ({"pick": "first"}, {"pick": "seen", "target_squad": None, "target": "doc"},
                    {"pick": "seen", "range": 5}, {"pick": "seen", "player": "yes"}):
            o = dict(doc["orders"][0], **bad)
            o = {k: v for k, v in o.items() if v is not None}
            with self.assertRaises(ValueError):
                missions.objectives_script("sw_sk30", dict(doc, orders=[o]), lambda n: members[n], [], lambda z: [1.0, 2.0, 3.0])

    def test_a_big_destroy_marks_in_sets_and_counts_everyone(self):
        # 0.445 (a mod's defend contract): 23 targets, 2 dead before it starts;
        # the engine's marker slots are few, so at most 8 marked at once, each
        # set under its own name; deaths count even when the verb never calls back
        names = [f"t{i}" for i in range(1, 24)]
        doc = {"objectives": [{"type": "goto", "text": "Go", "zone": "lz"},
                              {"type": "destroy", "text": "Hold", "targets": names}]}
        scripts, world = build()
        scripts[name_hash("sw_sk30")] = missions.objectives_script("sw_sk30", doc, lambda n: [], [],
                                                                   lambda z: [1.0, 2.0, 3.0])
        scripts[name_hash("mission_objectiveverb")] = """
tSets = {}
function mission_ObjectiveDestroy(t)
table.insert(tSets, t.objectiveName .. '=' .. table.getn(t.actorName))
end
"""
        world.actors |= set(names)
        g = ct.ContractGame(scripts, world, set(), set())
        ct.start(g, "sw_sk30", {})
        g.advance(3)
        g.kill("t1")
        g.kill("t2")
        g.enter("player0", "lz")
        g.advance(3)
        notes = " | ".join(g.notes)
        self.assertIn("foundry2: 2 of 23 down", notes)
        G = g.mission.globals
        first = [ct._s(v) for v in ct._items(G.get("tSets"))]
        self.assertEqual(first, ["foundry2=8"])
        for n in names[2:]:
            g.kill(n)
            g.advance(2)
        notes = " | ".join(g.notes)
        self.assertIn("foundry2: 23 of 23 down", notes)
        self.assertIn("foundry2 done", notes)
        made = [ct._s(v) for v in ct._items(G.get("tSets"))]
        self.assertTrue(all(int(m.split("=")[1]) <= 8 for m in made), made)
        self.assertEqual(sum(int(m.split("=")[1]) for m in made), 21)
        self.assertEqual(len(set(m.split("=")[0] for m in made)), len(made))

    def test_a_target_gone_before_its_destroy_counts(self):
        # 0.452 (Gaza's sw_mafia20): a placed technical killed during an earlier
        # objective leaves the world; a later destroy counted it "not there yet" for good
        doc = {"objectives": [{"type": "goto", "text": "Go", "zone": "lz"},
                              {"type": "destroy", "text": "Hold", "targets": ["f1", "tech"]}]}
        scripts, world = build()
        scripts[name_hash("sw_sk30")] = missions.objectives_script("sw_sk30", doc, lambda n: [], [],
                                                                   lambda z: [1.0, 2.0, 3.0])
        world.actors |= {"f1", "tech"}
        g = ct.ContractGame(scripts, world, set(), set())
        ct.start(g, "sw_sk30", {})
        g.advance(4)                       # the roll call sees it
        g.removed.add("tech")              # destroyed: the vehicle leaves the world
        g.advance(3)
        g.enter("player0", "lz")
        g.advance(5)
        g.kill("f1")
        g.advance(3)
        notes = " | ".join(g.notes)
        self.assertIn("foundry2: 2 of 2 down", notes)
        self.assertIn("foundry2 done", notes)

    def test_identify_targets_killed_first_count(self):
        # 0.461 (Gaza's Air Superiority): the launchers blown up before the player
        # looked at them, and the contract stalled; one dead, one gone since the
        # roll call saw it, one looked at: done
        doc = {"objectives": [{"type": "goto", "text": "Go", "zone": "lz"},
                              {"type": "identify", "text": "Spot them", "targets": ["l1", "l2", "l3"]},
                              {"type": "goto", "text": "Out", "zone": "lz2"}]}
        scripts, world = build()
        scripts[name_hash("sw_sk30")] = missions.objectives_script("sw_sk30", doc, lambda n: [], [],
                                                                   lambda z: [1.0, 2.0, 3.0])
        world.actors |= {"l1", "l2", "l3"}
        g = ct.ContractGame(scripts, world, set(), set())
        ct.start(g, "sw_sk30", {})
        g.advance(4)                       # the roll call sees them
        g.removed.add("l2")                # blown up: gone from the world
        g.advance(3)
        g.enter("player0", "lz")
        g.advance(2)
        g.kill("l1")
        g.advance(2)
        notes = " | ".join(g.notes)
        self.assertIn("foundry2: gone 1 of 3", notes)
        self.assertIn("foundry2: dead 2 of 3", notes)
        self.assertNotIn("foundry2 done", notes)
        g.pulses.append(("focus", "l3"))
        g.advance(2)
        notes = " | ".join(g.notes)
        self.assertIn("foundry2: identified 3 of 3", notes)
        self.assertIn("foundry2 done", notes)

    def morale_game(self, **extra):
        obj = dict({"type": "morale", "text": "Hold", "foes": "enc:Foes", "friends": ["enc:Friends"], "zone": "lz",
                    "seconds": 60, "meter": "Village morale"}, **extra)
        doc = {"objectives": [obj], "fail": []}
        members = {"enc:Foes": ["f1", "f2"], "enc:Friends": ["s1"]}
        scripts, world = build()
        scripts[name_hash("sw_sk30")] = missions.objectives_script("sw_sk30", doc, lambda n: members[n], [],
                                                                   lambda z: [1.0, 2.0, 3.0])
        world.actors |= {"f1", "f2", "s1"}
        world.strings["sw.sk30.obj.foundry1.meter"] = "[yellow]Village morale:[n][bar%02d]"
        world.strings["sw.sk30.obj.foundry1.leave"] = "Back!"
        world.strings["sw.sk30.obj.foundry1.lost"] = "Morale gone"
        return scripts, world

    def test_morale_held_out(self):
        # 0.431: the player kills the foes as they come and stays: it holds
        scripts, world = self.morale_game()
        rep = self.run_one(scripts, world)
        self.assertEqual(rep.problems, [])
        steps = " | ".join(rep.steps)
        self.assertIn("foundry1: f1 down, morale", steps)
        self.assertIn("foundry1: held out", steps)

    def test_morale_meter_moves_and_empties(self):
        scripts, world = self.morale_game(start=40, seconds=600)
        g = ct.ContractGame(scripts, world, set(), set())
        ct.start(g, "sw_sk30", {})
        g.enter("player0", "lz")
        g.advance(3)
        g.enter("f1", "lz")                      # a foe gets in: -12.5 once
        g.advance(2)
        g.kill("s1")                             # a friend down: -3
        g.advance(2)
        notes = " | ".join(g.notes)
        self.assertIn("foundry1: f1 got into lz, morale", notes)
        self.assertIn("foundry1: s1 down, morale", notes)
        g.kill("f1")                             # a foe down: +2
        g.advance(2)
        self.assertIn("foundry1: f1 down, morale", " | ".join(g.notes))
        g.leave("player0", "lz")                 # away: after 5 s, -10 a second
        g.advance(12)
        self.assertIn("foundry1: the player left lz", " | ".join(g.notes))
        self.assertIn("foundry1: morale gone", " | ".join(g.notes))
        self.assertIn("lose", g.flags)

    def test_morale_foes_dead_and_carried_on(self):
        doc = {"objectives": [{"type": "morale", "text": "A", "foes": "enc:Foes", "foes_dead": True, "start": 50},
                              {"type": "morale", "text": "B", "seconds": 10, "drain": 1}]}
        lua = missions.objectives_script("sw_sk30", doc, lambda n: ["f1"], [], lambda z: [1.0, 2.0, 3.0])
        self.assertIn("foes = foundry_Sub({  }, { { 'enc', 'Foes', { 'f1' } } }), friends = {  }, start = 50, drain = 0.5, gain = 2, loss = 3, breach = 12.5, "
                      "abandon = 10, meter = 'sw.sk30.obj.foundry1.meter'", lua)
        self.assertIn("foesdead = true", lua)
        self.assertIn("drain = 1, gain = 2", lua)
        self.assertIn("o.value = o.start or fFoundryMorale or 100", lua)
        strings, _, _ = missions.text_plan("sw_sk30", dict(doc, objectives=[dict(doc["objectives"][0], meter="Villagers")]),
                                           "SW_SK30")
        self.assertEqual(strings["sw.sk30.obj.foundry1.meter"], "[yellow]Villagers:[n][bar%02d]")
        for bad in ({"type": "morale", "text": "x", "foes": "enc:Foes"},                 # no end
                    {"type": "morale", "text": "x", "foes_dead": True},                   # no foes
                    {"type": "morale", "text": "x", "seconds": 5, "start": 0},
                    {"type": "morale", "text": "x", "seconds": 5, "foes": "Foes"},
                    {"type": "morale", "text": "x", "seconds": 5, "bonus": 100}):
            with self.assertRaises(ValueError, msg=bad):
                missions.objectives_script("sw_sk30", {"objectives": [bad]}, lambda n: ["f1"], [], lambda z: [1.0, 2.0, 3.0])

    def test_contracts_in_finds_generated_scripts(self):
        scripts, _ = build()
        self.assertEqual([c for c, _ in ct.contracts_in(scripts)], ["sw_sk30"])


RETAIL = Path(__file__).resolve().parents[1] / "external/Mercenaries-Recompiled/game_files/mercenaries-retail/DATAxbox"


@unittest.skipUnless(RETAIL.exists(), "needs the retail game files")
class RetailNamesTests(unittest.TestCase):
    def test_engine_names_are_the_calls_no_script_defines(self):
        from mercfoundry.gamesim import built_scripts
        names = ct.retail_names(built_scripts(RETAIL))
        self.assertIn("Event_ActorInBoundary", names["engine"])
        self.assertIn("mission_GenericInit", names["defined"])
        self.assertNotIn("mission_GenericInit", names["engine"])


MECHANICS = {      # 0.438: the retail mechanics, all in one contract
    "objectives": [
        {"type": "goto", "text": "Go", "zone": "lz"},
        {"type": "identify", "text": "Find him", "targets": ["doc"]},
        {"type": "sell", "text": "Sell two", "kind": "nk_veh_frog7", "need": 2},
        {"type": "escort", "text": "Bring him", "targets": ["vip"], "zone": "lz", "too_far": 50, "far_fail": 10},
        {"type": "defend", "text": "Keep him alive", "targets": ["doc"], "seconds": 30, "bar": "Doc"},
        {"type": "fast", "text": "Quick", "bonus": 10000, "seconds": 600, "scaled": True}],
    "radio": [{"when": w, "text": f"r{k}"} for k, w in enumerate(
        ["alarm:alarm1", "detected:nk", "filmed", "seen:doc", "arrived:heli1", "sold:nk_veh_frog7"], 1)],
    "actions": [
        {"when": "start", "do": "spawner", "targets": ["bunker1"], "state": "on", "template": "template_nk_soldier"},
        {"when": "done:1", "do": "alarm", "targets": ["alarm1"]},
        {"when": "starts:2", "delay": 5, "do": "airstrike", "at": [1, 2, 3], "template": "template_sam_artillery"},
        {"when": "start", "do": "flyby", "target": "doc"},
        {"when": "start", "do": "traffic", "zones": ["nk-peds"], "on": False, "density": 50},
        {"when": "done:3", "do": "pay", "amount": 25000},
        {"when": "starts:5", "do": "damage", "targets": ["doc"], "lose": 50},
        {"when": "start", "do": "drop", "vehicle": "heli1", "path": "p1", "attack": True},
        {"when": "start", "do": "spawn", "template": "template_nk_soldier", "at": [0, 0, 0], "count": 2,
         "every": 10, "until": "done:5"}],
    "fail": [{"type": "dies", "targets": ["doc"], "from": "starts:5", "until": "done:5"}],
}


class RetailMechanicsTests(unittest.TestCase):
    def test_every_new_mechanic_played_through(self):
        scripts, world = build(MECHANICS)
        world.actors |= {"vip", "alarm1", "bunker1", "heli1"}
        rep = ct.test_contract("sw_sk30", scripts, with_markers(scripts, world), retail(scripts), {})
        self.assertEqual(rep.problems, [])
        steps = " | ".join(rep.steps)
        for s in ("action spawner", "action flyby", "action traffic", "drop landed: heli1", "moment: arrived heli1",
                  "moment: alarm alarm1", "moment: filmed", "moment: seen doc", "moment: sold nk_veh_frog7",
                  "moment: detected nk", "foundry2: identified 1 of 1", "foundry3: sold 2 of 2", "action pay",
                  "action damage", "foundry6: paid for", "COMPLETE",
                  "+ timer 0:30 + meter doc 100%", "hud: nothing"):      # 0.536: both in the tray, logged
            self.assertIn(s, steps)
        for k in range(1, 7):
            self.assertIn(f"radio: sw.sk30.radio.foundry{k} text only, no recording", steps)
        self.assertIn("paid 30,000", rep.steps[-1])          # the fee and the mid-contract payment

    def test_drop_drive_watched(self):
        """0.498: a drop's vehicle kept awake and watched; how many got out, where; anchored on landing."""
        import copy
        doc = copy.deepcopy(MECHANICS)
        doc["actions"][7]["anchor"] = True
        scripts, world = build(doc)
        world.actors |= {"vip", "alarm1", "bunker1", "heli1"}
        rep = ct.test_contract("sw_sk30", scripts, with_markers(scripts, world), retail(scripts), {})
        self.assertEqual(rep.problems, [])
        steps = " | ".join(rep.steps)
        for s in ("drive: heli1 ordered: drop along p1 (TYPE_VEHICLE_CAR_GENERAL, PathMove handle 4, kept awake, its crew too, "
                  "anchored 45 m at the end); driver none, gunners 0, passengers 0, seats ? of ?",
                  "drop: heli1 unloaded 0 at (0, 0)", "drive: heli1 landed at (0, 0)",
                  # 0.521: the contract's paths looked up at the start (no Foundry Console here)
                  "paths (start): 1 of 1 of the contract's paths found; by spawn points (no Foundry Console)"):
            self.assertIn(s, steps)
        self.assertRegex(steps, r"drive: heli1 landed at \(0, 0\), 0 m from where it started, [\d.]+ m driven")  # 0.579
        self.assertNotIn("drive: doc", steps)        # people aren't watched

    def test_drop_squad_node_out_and_drive_in_squad(self):
        """0.516: retail's APCDrop_DropCallback (the riders' squad, Exit, TacticalMove,
        the vehicle out on a path and gone when it sleeps) and SpawnVeh's Ai_SetSquad."""
        import copy
        doc = copy.deepcopy(MECHANICS)
        doc["actions"][7].update({"squad": "enc1:Riders", "node": "B", "out": "p2", "out_speed": 0.6})
        doc["actions"].append({"when": "start", "do": "spawn", "template": "template_tech", "path": "inpath",
                               "name": "tech9", "squad": "enc1:Vehicles"})
        scripts, world = build(doc)
        world.actors |= {"vip", "alarm1", "bunker1", "heli1"}
        world.paths |= {"inpath", "p2"}
        src = scripts[name_hash("sw_sk30")]
        self.assertIn("dsq = { 'enc1', 'Riders' }, dnode = 'B', out = 'p2', ospeed = '0.6'", src)
        self.assertIn("vsq = { 'enc1', 'Vehicles' }", src)
        self.assertIn("Ai_CommandQueue(r, 'TacticalMove', a.dsq[1], a.dnode)", src)
        rep = ct.test_contract("sw_sk30", scripts, with_markers(scripts, world), retail(scripts), {})
        self.assertEqual(rep.problems, [])
        steps = " | ".join(rep.steps)
        for s in ("drop: heli1's riders join enc1:Riders, then TacticalMove B",
                  "drop: heli1 leaves on p2 (PathMove 0.6 hiPri, as retail), gone when it sleeps",
                  "drive: heli1 ordered: drop out p2", "drive-in: tech9 joins squad enc1:Vehicles"):
            self.assertIn(s, steps)
        for bad in ({"node": "B", "squad": None}, {"squad": "Riders"}, {"out": "p2", "anchor": True}, {"out_speed": 0.5}):
            d = copy.deepcopy(MECHANICS)
            d["actions"][7].update({k: v for k, v in bad.items() if v is not None})
            with self.assertRaises(ValueError):
                build(d)

    def test_more_contract_mechanics(self):
        """0.440: either/or, skip ahead, bonus-only losses, casualty limits, world changes, new moments."""
        doc = {"objectives": [
                   {"type": "goto", "text": "Go", "zone": "lz"},
                   {"type": "destroy", "text": "Kill it", "targets": ["tank1"]},
                   {"type": "goto", "text": "Or take it home", "zone": "lz", "either": True},
                   {"type": "destroy", "text": "Bonus", "targets": ["tank2"], "bonus": 5000},
                   {"type": "hold", "text": "Hold", "zone": "lz", "seconds": 600}],
               "fail": [{"type": "casualties", "kinds": ["civ_hum_man"], "most": 2},
                        {"type": "spotted", "faction": "sk", "bonus": 4}],
               "actions": [{"when": "start", "do": "relation", "factions": ["china", "sk"], "value": -100},
                           {"when": "start", "do": "mood", "faction": "sk", "amount": -5},
                           {"when": "start", "do": "invincible", "targets": ["doc"]},
                           {"when": "start", "do": "zones", "zones": ["z2"], "on": False},
                           {"when": "start", "do": "jammer"},
                           {"when": "start", "do": "shop"},
                           {"when": "start", "do": "time", "seconds": 30},
                           {"when": "done:1", "do": "complete", "objective": 5}],
               "radio": [{"when": "destroyed:tank3", "text": "a"}, {"when": "hostile:doc", "text": "b"},
                         {"when": "boarded:heli1", "text": "c"}, {"when": "entered:lz:vip", "text": "d"}]}
        scripts, world = build(doc)
        world.actors |= {"vip", "heli1", "tank3"}
        world.zones |= {"z2"}
        rep = ct.test_contract("sw_sk30", scripts, world, retail(scripts), {})
        self.assertEqual(rep.problems, [])
        steps = " | ".join(rep.steps)
        for s in ("moment: destroyed tank3", "moment: hostile doc", "moment: boarded heli1", "moment: entered lz:vip",
                  "dropped", "foundry5 will be done as it starts", "foundry5 skipped", "action relation",
                  "action jammer", "COMPLETE"):
            self.assertIn(s, steps)
        self.assertRegex(steps, r"entered: vip entered lz( at \([\d.-]+, [\d.-]+\))?, on foot")   # 0.579: who, where

    def test_bonus_objective_lost_is_not_a_fail(self):
        """0.527: a bonus escort or deliver whose target dies loses the bonus only
        (PA 2's second aid truck cancelled the contract)."""
        for kind, extra, who in (("escort", {"targets": ["doc"]}, "doc"), ("deliver", {"vehicle": "truck2"}, "truck2")):
            doc = {"objectives": [{"type": "goto", "text": "Go", "zone": "lz2"},
                                  dict({"type": kind, "text": "Bring him", "zone": "lz", "bonus": 5000}, **extra)]}
            scripts, world = build(doc)
            world.actors |= {who}
            g = ct.ContractGame(scripts, world, set(), set())
            ct.start(g, "sw_sk30", {})
            g.advance(3)
            g.kill(who)
            g.advance(3)
            steps = " | ".join(g.notes)
            self.assertIn("foundry2 lost: " + who + " ", steps, kind)
            self.assertIn("(bonus, not a fail)", steps, kind)
            self.assertNotIn("FAIL", steps.upper().replace("BON_OBJ_FAIL", "").replace("NOT A FAIL", ""), kind)
            # a main one still fails it
            src = scripts[name_hash("sw_sk30")]
            self.assertIn("if not o.bonus then foundry_Fail(sFail or o.lost) return end", src)

    def test_killed_counts_only_the_players_hits(self):
        """0.526: "killed:<actor>" fires when they die and the player (or their
        vehicle) hit them; a death by anyone else is logged and not counted."""
        doc = {"objectives": [{"type": "goto", "text": "Go", "zone": "lz"}],
               "actions": [{"when": "killed:guard1", "do": "pay", "amount": 1}]}
        scripts, world = build(doc)
        world.actors |= {"guard1"}
        rep = ct.test_contract("sw_sk30", scripts, world, retail(scripts), {})
        self.assertEqual(rep.problems, [])
        steps = " | ".join(rep.steps)
        for s in ("killed: guard1 (civ) by the player", "moment: killed guard1", "action pay"):
            self.assertIn(s, steps)
        # not by the player: the moment's callback with no hit noted
        from mercfoundry import missions
        src = scripts[name_hash("sw_sk30")]
        self.assertIn("died, not by the player (no hit by the player or their vehicle on them): not counted", src)
        self.assertIn("m.since = Foundry_PlayerHit and (Foundry_PlayerHit() or 0) or 0", src)
        self.assertEqual(missions.when_of("killed:guard1", 1, "x"), ("killed", "guard1"))

    def test_restricted_zone_for_the_contract(self):
        """0.503: a faction zone on for the contract only: off again however it ends,
        the player's comings and goings and the owner's spotting logged; "trespass:" moment."""
        doc = {"objectives": [{"type": "goto", "text": "Go", "zone": "lz"}],
               "actions": [{"when": "start", "do": "zones", "zones": ["idf_ground"], "faction": "allies"},
                           {"when": "trespass:allies", "do": "pay", "amount": 1}]}
        scripts, world = build(doc)
        world.zones |= {"idf_ground"}
        rep = ct.test_contract("sw_sk30", scripts, world, retail(scripts), {})
        self.assertEqual(rep.problems, [])
        steps = " | ".join(rep.steps)
        for s in ("zone idf_ground on", "off again when the contract ends", "moment: trespass allies",
                  "player spotted trespassing by allies (1)", "action pay", "zone idf_ground off (contract over)"):
            self.assertIn(s, steps)
        src = scripts[name_hash("sw_sk30")]
        self.assertIn("zones = { 'idf_ground' }, on = true, restore = true, faction = 'allies'", src)
        doc["actions"][0]["restore"] = False
        self.assertIn("on = true, faction = 'allies'", build(doc)[0][name_hash("sw_sk30")])
        with self.assertRaises(ValueError):
            build(dict(doc, actions=[dict(doc["actions"][0], faction="martians")]))

    def test_guarded_zone_warns_attacks_stands_down(self):
        """0.509: retail sw_sk2's trespass, sure and logged: seen inside, warned;
        still in after "warn" s, the faction's people near attack; out "calm" s, stood down."""
        doc = {"objectives": [{"type": "goto", "text": "Go", "zone": "lz"}],
               "actions": [{"when": "start", "do": "zones", "zones": ["idf_ground"], "faction": "allies",
                            "guards": True, "warn": 4, "calm": 2, "warn_voice": "aso.1aso"}]}
        scripts, world = build(doc)
        world.zones |= {"idf_ground"}
        world.actors |= {"guard1", "guard2", "farmer"}
        src = scripts[name_hash("sw_sk30")]
        self.assertIn("guard = true, gwarn = 4, gsee = 40, grange = 60, gcalm = 2, gmembers = {  }, gsquads = {  }, "
                      "gfaction = true, gvoice = 'aso.1aso'", src)
        g = ct.ContractGame(scripts, world, set(), set())
        g.near_people = ("guard1", "guard2", "farmer")
        g.factions = {"guard1": "allies", "guard2": "allies", "farmer": "civ"}
        g.sees = {"guard1"}
        ct.start(g, "sw_sk30", {})
        g.advance(3)
        g.enter("player0", "idf_ground")
        g.advance(8)
        g.leave("player0", "idf_ground")
        g.advance(5)
        steps = " | ".join(g.notes)
        for s in ("trespass: idf_ground guarded by allies's people within 60 m of the player",
                  "trespass: idf_ground: warned by guard1 (5 m, in the 120 degree cone, line clear, he at (0, 0), "
                  "the player at (5, 0); Actor_GetPosition (0, 0)); 4 s to leave, 2 guards",
                  "trespass: idf_ground: hostile while inside (still in 4 s after the warning)",
                  "trespass: idf_ground: hostile while inside, 2 guards, 0 on the player (2 new)",
                  "trespass: idf_ground: stood down (left, out 2 s), 2 guards back to their own"):
            self.assertIn(s, steps)
        self.assertLess(steps.index("warned by"), steps.index("hostile while inside ("))
        # 0.526: the same men aren't "new" (and ordered to attack) every second
        self.assertEqual(steps.count("2 guards, 0 on the player ("), 1, steps)
        # leaving inside the warning: no attack
        g = ct.ContractGame(scripts, world, set(), set())
        g.near_people, g.factions, g.sees = ("guard1",), {"guard1": "allies"}, {"guard1"}
        ct.start(g, "sw_sk30", {})
        g.advance(3)
        g.enter("player0", "idf_ground")
        g.advance(2)
        g.leave("player0", "idf_ground")
        g.advance(6)
        steps = " | ".join(g.notes)
        self.assertIn("left before the warning ran out", steps)
        self.assertNotIn("hostile while inside", steps)
        with self.assertRaises(ValueError):
            build(dict(doc, actions=[{"when": "start", "do": "zones", "zones": ["z"], "guards": True}]))

    GUARD_DOC = {
        "objectives": [{"type": "goto", "text": "Go", "zone": "lz"}],
        "orders": [{"when": "start", "targets": ["gate"], "do": "hold"},
                   {"when": "start", "targets": ["yard"], "do": "path", "to": "beat"},
                   {"when": "entered:far:player0", "targets": ["yard"], "do": "follow", "target": "doc"}],
        "actions": [{"when": "start", "do": "zones", "zones": ["ground"], "guards": ["gate", "yard", "walker"],
                     "warn": 1, "calm": 2}]}

    def guards(self, doc=None, squads=None):
        """A game with three guards seeing the player: one told to hold, one on
        a looping path the contract gave, one placed with a path."""
        members = lambda n: list((squads or {}).get(n, []))
        members.patrols = {"walker": "loop"}
        src = missions.objectives_script("sw_sk30", doc or self.GUARD_DOC, members, [], lambda z: [1.0, 2.0, 3.0])
        scripts, world = build(self.GUARD_DOC)
        scripts[name_hash("sw_sk30")] = src
        world.zones |= {"ground", "far"}
        world.actors |= {"gate", "yard", "walker"}
        world.paths |= {"beat", "loop"}
        world.patrols = {"walker": "loop"}
        g = ct.ContractGame(scripts, world, set(), set())
        g.GUARD_AI = True
        g.sees = {"gate", "yard", "walker"}
        ct.start(g, "sw_sk30", {})
        g.advance(3)
        return g

    def test_guards_attack_over_a_hold_and_a_looping_path(self):
        """0.605 (sw_china20: an Attack queued behind a Wait or a loop never ran)."""
        g = self.guards()
        self.assertEqual([g.guard_on(n)[0] for n in ("gate", "yard", "walker")], ["wait", "pathmove", "patrol"])
        g.enter("player0", "ground")
        g.advance(5)
        for wait in (0, 10):
            g.advance(wait)
            for n in ("gate", "yard", "walker"):
                self.assertEqual(g.guard_on(n), ("attack", "player0"), n)
                self.assertGreater(g.grudge_until[n], g.time)
        # one already fighting isn't ordered again
        self.assertEqual(sum(1 for n in g.notes if "Attack given" in n), 3, g.notes)
        self.assertTrue(any("guard gate: attacking the player (" in n and "grudge 3600" in n for n in g.notes), g.notes)
        self.assertTrue(any("3 guards, 3 on the player (0 new)" in n for n in g.notes), g.notes)
        g.leave("player0", "ground")
        g.advance(5)
        self.assertEqual([g.guard_on(n) for n in ("gate", "yard", "walker")],
                         [("wait", "hiPri"), ("pathmove", "beat"), ("patrol", "loop")])
        steps = " | ".join(g.notes)
        for s in ("guard gate: back to hold", "guard yard: back to path beat", "guard walker: back to patrol loop",
                  "3 guards back to their own"):
            self.assertIn(s, steps)

    def test_guard_ordered_away_or_lost_is_put_back_on_him(self):
        g = self.guards()
        g.enter("player0", "ground")
        g.advance(5)
        g.enter("player0", "far")           # a follow order, while hostile
        g.advance(3)
        self.assertEqual(g.guard_on("yard"), ("attack", "player0"))
        self.assertTrue(any("guard yard: follow order while hostile" in n for n in g.notes), g.notes)
        self.assertTrue(any(re.search(r"guard yard: not on the player \(type 12, Follow\): Attack given again \(2\)", n)
                            for n in g.notes), g.notes)
        # an Attack that ended by itself: given again, 3 s apart at least
        g.orders_of["gate"].clear()
        g.advance(1.5)
        self.assertEqual(g.guard_on("gate"), ("attack", "player0"))
        # one subdued is given nothing more, and nothing at the stand-down
        g.subdued.add("walker")
        g.orders_of["walker"].clear()
        n = len(g.notes)
        g.advance(8)
        g.leave("player0", "ground")
        g.advance(5)
        self.assertEqual(g.orders_of["walker"], [])
        self.assertFalse([x for x in g.notes[n:] if "guard walker" in x])
        self.assertEqual(g.guard_on("yard")[0], "follow")

    def test_guard_rehearsal_catches_guards_that_never_attack(self):
        g = self.guards()
        src = g.scripts[name_hash("sw_sk30")]
        mg = g.mission_globals()
        doc_run = lambda scripts: ct._guard_run("sw_sk30", mg, scripts, g.world, {"called": set(), "defined": set()}, {})
        self.assertEqual(doc_run(g.scripts), [])
        old = src.replace("r.cmd = Ai_Command(h, 'Attack'", "r.cmd = Ai_CommandQueue(h, 'Attack'")
        self.assertNotEqual(old, src)
        bad = " | ".join(doc_run({**g.scripts, name_hash("sw_sk30"): old}))
        for n in ("gate", "yard", "walker"):
            self.assertIn(f"{n} isn't attacking the player", bad)
        # a placed squad as the guards, as sw_china20 has
        doc = dict(self.GUARD_DOC, actions=[dict(self.GUARD_DOC["actions"][0], guards=["enc:Guards"])])
        g = self.guards(doc, squads={"enc:Guards": ["gate", "yard", "walker"]})
        mg = g.mission_globals()
        src = g.scripts[name_hash("sw_sk30")]
        self.assertEqual(doc_run(g.scripts), [])
        self.assertEqual(len(doc_run({**g.scripts, name_hash("sw_sk30"): src.replace(
            "r.cmd = Ai_Command(h, 'Attack'", "r.cmd = Ai_CommandQueue(h, 'Attack'")})), 6)

    def test_drive_test_tries_each_form(self):
        """0.513: a drive test: the path as the game finds it, then each form of
        order from the same spot, each summed up; path orders' PathMove words."""
        doc = {"objectives": [{"type": "goto", "text": "Go", "zone": "lz"}],
               "actions": [{"when": "start", "do": "drive_test", "vehicle": "tech1", "path": "drive1", "seconds": 4}]}
        scripts, world = build(doc)
        world.actors |= {"tech1"}
        world.vehicles.update({"tech1": "TYPE_VEHICLE_CAR_GENERAL"})
        g = ct.ContractGame(scripts, world, set(), set())
        g.positions.update({"player0": (0.0, 0.0, 0.0), "tech1": (30.0, 0.0, 0.0)})
        ct.start(g, "sw_sk30", {})
        g.advance(60)
        steps = " | ".join(g.notes)
        for s in ("drive test: tech1 (TYPE_VEHICLE_CAR_GENERAL) at (30, 0) yaw ", "8 forms, 4 s each, on drive1",
                  "drive test: path drive1, a point 200 m on: (230, 0, 0) heading 90",
                  "drive test 1: queued PathMove 1.0 oneway closestnode hiPri (Foundry before 0.513): handle",
                  "drive test 8 at 4 s: 20 m from the start", "drive test: done; 8 forms tried",
                  "drive test result 2: did not drive 0 m", "Follow player0 10 m hiPri (control"):
            self.assertIn(s, steps)
        # path orders: the mode word, then the node, then the priority
        lua = build({"objectives": doc["objectives"], "orders": [
            {"when": "start", "targets": ["tech1"], "do": "path", "to": "drive1", "oneway": True, "priority": "none",
             "node": "first", "now": True},
            {"when": "start", "targets": ["tech1"], "do": "path", "to": "drive1"}]})[0][name_hash("sw_sk30")]
        self.assertIn("pargs = { 'oneway', 'firstnode' }, now = true", lua)
        self.assertIn("pargs = { 'loop', 'closestnode', 'hiPri' }", lua)
        with self.assertRaises(ValueError):
            build({"objectives": doc["objectives"], "orders": [
                {"when": "start", "targets": ["tech1"], "do": "path", "to": "drive1", "priority": "top"}]})

    def test_distance_log_and_unprioritised_move(self):
        """0.514: "distance_log" every N s for each squad that's up; a "move"
        with "priority": "none" is queued with no priority (retail's advances)."""
        doc = {"objectives": [{"type": "goto", "text": "Go", "zone": "lz"}],
               "distance_log": {"squads": ["enc1:att"], "to": [100, 0], "every": 5}}
        scripts, world = build(doc, squads={"enc1:att": ["a1", "a2"]})
        world.actors |= {"a1", "a2"}
        g = ct.ContractGame(scripts, world, set(), set())
        g.positions.update({"player0": (0.0, 0.0, 0.0), "a1": (70.0, 0.0, 0.0), "a2": (100.0, 0.0, 40.0)})
        ct.start(g, "sw_sk30", {})
        g.advance(12)
        steps = " | ".join(g.notes)
        self.assertIn("distance: enc1:att, 2 alive, nearest 30 m, farthest 40 m from 100, 0; moving 0 of 2 (over 0.5 m/s), a1 0 m/s", steps)
        # a point set, resolved by the build: "A" of the first squad's encounter
        zc = lambda z: [1.0, 2.0, 3.0]
        zc.point = lambda enc, s: [604.0, 0.0, -163.0] if (enc, s) == ("enc1", "A") else None
        lua = missions.objectives_script("sw_sk30", dict(doc, distance_log={"squads": ["enc1:att"], "to": "A"}),
                                         lambda n: ["a1"], [], zc)
        self.assertIn("x = 604.0, z = -163.0, toName = 'enc1 point A (604, -163)'", lua)
        with self.assertRaises(ValueError):
            missions.objectives_script("sw_sk30", dict(doc, distance_log={"squads": ["enc1:att"], "to": "enc1:Q"}),
                                       lambda n: ["a1"], [], zc)
        for bad in ({"squads": ["att"], "to": "A"}, {"squads": ["e:a"], "to": "A", "every": 0}, {"squads": ["e:a"]}):
            with self.assertRaises(ValueError):
                missions.objectives_script("sw_sk30", dict(doc, distance_log=bad), lambda n: ["a1"], [], zc)
        # moves: none queued with no priority; the default still hiPri
        orders = [{"when": "start", "squad": "enc1:att", "do": "move", "to": "A", "priority": "none"},
                  {"when": "start", "squad": "enc1:att", "do": "move", "to": "B"}]
        lua = missions.objectives_script("sw_sk30", {"objectives": doc["objectives"], "orders": orders},
                                         lambda n: ["a1"], [], zc)
        self.assertIn("to = 'A', mpri = false", lua)
        self.assertIn("to = 'B', mpri = 'hiPri'", lua)
        self.assertIn("Squad_CommandQueue(o.enc, o.squad, 'TacticalMove', o.to)\n", lua)
        with self.assertRaises(ValueError):
            missions.objectives_script("sw_sk30", {"objectives": doc["objectives"], "orders": [dict(orders[0], priority="top")]},
                                       lambda n: ["a1"], [], zc)

    def test_pursuit_spawns_sides_attacks_catches_up(self):
        """0.512: a pursuit: named and made pursuers, on a side, Attack given
        again while in range, a ground one brought up, every 3 s a line each."""
        doc = {"objectives": [{"type": "goto", "text": "Go", "zone": "lz"}],
               "actions": [{"when": "start", "do": "pursue", "targets": ["hum1"], "faction": "nk",
                            "spawn": [{"template": "template_gaza_allies_apache", "count": 2, "air": True},
                                      {"template": "template_gaza_allies_humvee"}], "seconds": 20}]}
        scripts, world = build(doc)
        world.actors |= {"hum1"}
        world.vehicles.update({"hum1": "TYPE_VEHICLE_CAR_GENERAL"})
        g = ct.ContractGame(scripts, world, set(), set())
        g.positions.update({"player0": (0.0, 0.0, 0.0), "hum1": (30.0, 0.0, 0.0)})
        ct.start(g, "sw_sk30", {})
        for x in range(0, 900, 60):                     # the player drives off east; hum1 stays
            g.positions["player0"] = (float(x), 0.0, 0.0)
            g.advance(1)
        g.advance(30)
        steps = " | ".join(g.notes)
        for s in ("pursue: sw_sk30_p1_1_1 (template_gaza_allies_apache) made flying 50 m up, 250 m behind the player",
                  "pursue: sw_sk30_p1_1_2 (template_gaza_allies_apache) made flying 50 m up, 300 m behind the player",
                  "pursue: sw_sk30_p1_2_1 (template_gaza_allies_humvee) made 150 m behind the player (no route of his",
                  "pursue: 4 after player0 as nk for 20 s (Attack every 4 s within 400 m, ground ones brought up from 300 m behind)",
                  "pursue: hum1 at (30, 0), 30 m from player0, Attack 0 s ago, engaging ?",
                  "pursue: hum1 caught up: ", "beyond 400 m: no Attack", "pursue: 20 s up, 4 left on their last orders"):
            self.assertIn(s, steps)
        self.assertIn("pursue: sw_sk30_p1_1_1 at (0, -250), 250 m from player0, Attack 0 s ago", steps)
        self.assertEqual(g.stubbed_calls.get("Ai_SetFaction")[1], "nk")
        for bad in ({"faction": "idf"}, {"targets": [], "spawn": []}, {"spawn": [{"template": "x"}]}, {"catch_up": 50}):
            with self.assertRaises(ValueError):
                build(dict(doc, actions=[dict(doc["actions"][0], **bad)]))

    def test_followers_keep_pace_and_fleeing_stay_catchable(self):
        """0.534: one on foot following runs, then sprints, when behind and walks
        with the target near; a vehicle far behind drives flat out, and gives it up
        if it doesn't move; an escaping one on a path is held under the player's speed."""
        doc = {"objectives": [{"type": "goto", "text": "Go", "zone": "lz"}],
               "orders": [{"when": "start", "targets": ["pij1"], "do": "follow"},
                          {"when": "start", "targets": ["jeep1"], "do": "follow", "target": "transport"},
                          {"when": "start", "targets": ["runner"], "do": "path", "to": "flee_path", "oneway": True,
                           "speed": 0.5}],
               "fail": [{"type": "escapes", "targets": ["runner"], "zone": "lz"}]}
        scripts, world = build(doc)
        world.actors |= {"pij1", "jeep1", "transport", "runner"}
        world.paths.add("flee_path")
        world.vehicles.update({"jeep1": "TYPE_VEHICLE_CAR_GENERAL", "transport": "TYPE_VEHICLE_CAR_GENERAL"})
        g = ct.ContractGame(scripts, world, set(), set())
        g.positions.update({"player0": (0.0, 0.0, 0.0), "pij1": (2.0, 0.0, 0.0), "transport": (0.0, 0.0, 100.0),
                            "jeep1": (0.0, 0.0, 95.0), "runner": (0.0, 0.0, -40.0)})
        ct.start(g, "sw_sk30", {})
        g.advance(2)
        for t in range(1, 30):                          # the player runs off east at 6 m/s
            g.positions["player0"] = (6.0 * t, 0.0, 0.0)
            g.positions["pij1"] = (6.0 * t - 10.0 - t * 0.5, 0.0, 0.0)   # falling behind
            g.positions["transport"] = (10.0 * t, 0.0, 100.0)            # drives off; the jeep stands
            g.positions["runner"] = (6.0 * t, 0.0, -40.0)                # as fast as the player
            g.advance(1)
        steps = " | ".join(g.notes)
        self.assertIn("follow: pij1 running (MoveToActor 1), ", steps)
        self.assertIn("follow: pij1 sprinting (MoveToActor 2)", steps)
        self.assertIn("follow: jeep1 driving flat out (MoveToActor 2), ", steps)
        self.assertIn("follow: jeep1 did not drive on MoveToActor; Follow again, no more chasing", steps)
        self.assertIn("flee: runner running 6 m/s, player 6 m/s, ", steps)
        # raised to a run at first (its order said 0.5), then slowed while it kept the player's pace
        self.assertIn("(path flee_path at speed 1, catchable)", steps)
        self.assertIn("(path flee_path at speed 0.3, catchable)", steps)
        # walking with the player again once he's close
        g.positions["pij1"] = (g.positions["player0"][0] - 2.0, 0.0, 0.0)
        g.advance(2)
        self.assertIn("follow: pij1 walking with player0 (Follow)", " | ".join(g.notes))
        for bad in ({"follow_speed": "fast"},):
            with self.assertRaises(ValueError):
                build(dict(doc, orders=[dict(doc["orders"][0], **bad)]))
        with self.assertRaises(ValueError):
            build(dict(doc, fail=[dict(doc["fail"][0], flee_speed="slow")]))

    def test_a_runners_speed_change_never_turns_him_back(self):
        """0.588 (Tunnel Rat: the ace ran out, then back): a catchable runner's
        PathMove from the closest node is re-issued only with that node ahead
        of him; one getting further from his path's end for 2 s is logged."""
        doc = {"objectives": [{"type": "goto", "text": "Go", "zone": "lz"}],
               "orders": [{"when": "start", "targets": ["runner"], "do": "path", "to": "flee_path", "oneway": True,
                           "speed": 0.5}],
               "fail": [{"type": "escapes", "targets": ["runner"], "zone": "lz"}]}
        nodes = [[3.0 * i, 0.0, -40.0] for i in range(60)]
        zc = lambda z: [1.0, 2.0, 3.0]
        zc.path_end = lambda n: nodes[-1] if n == "flee_path" else None
        zc.path_points = lambda n: nodes if n == "flee_path" else None
        src = missions.objectives_script("sw_sk30", doc, lambda n: [], [], zc)
        self.assertIn("pts = { 0.0, -40.0, 3.0, -40.0, ", src)
        scripts, world = build(doc)
        scripts[name_hash("sw_sk30")] = src
        self.assertEqual(luacheck.check(src), [])
        world.actors |= {"runner"}
        world.paths.add("flee_path")
        g = ct.ContractGame(scripts, world, set(), set())
        g.positions.update({"player0": (0.0, 0.0, 0.0), "runner": (0.5, 0.0, -40.0)})
        ct.start(g, "sw_sk30", {})
        g.advance(2)
        for t in range(1, 12):                 # as fast as the player, always just past a node
            g.positions["player0"] = (6.0 * t, 0.0, 0.0)
            g.positions["runner"] = (6.0 * t + 0.5, 0.0, -40.0)
            g.advance(1)
        notes = " | ".join(g.notes)
        self.assertIn("flee: runner speed change held: nearest node ", notes)
        self.assertIn(" is behind him", notes)
        self.assertNotIn("(path flee_path at speed 1, catchable)", notes)
        for t in range(12, 30):                # now just short of the next node: changed
            g.positions["player0"] = (6.0 * t, 0.0, 0.0)
            g.positions["runner"] = (6.0 * t - 0.5, 0.0, -40.0)
            g.advance(1)
        notes = " | ".join(g.notes)
        self.assertIn("(path flee_path at speed 1, catchable)", notes)
        self.assertIn("(path flee_path at speed 0.6, catchable)", notes)
        self.assertNotIn("turned back", notes)
        for t in range(3):                     # he runs back 3 s
            g.positions["runner"] = (g.positions["runner"][0] - 6.0, 0.0, -40.0)
            g.advance(1)
        self.assertRegex(" | ".join(g.notes), r"flee: runner turned back: \d+(\.\d)? m further from the end of flee_path "
                                              r"than at his closest \(\d+(\.\d)? m\), nearest node \d+ of 60")

    def informants(self):
        """The Informants' shape: guards, an officer to grab, the unseen bonus."""
        seen, heard = "spotted:15:enc:Guards after starts:1", "alerted:enc:Guards after starts:1"
        doc = {"objectives": [{"type": "subdue", "text": "Grab him", "targets": ["officer"], "deliver": "home"},
                              {"type": "unless", "text": "Unseen", "bonus": 25000}],
               "fail": [{"type": "escapes", "targets": ["officer"], "zone": "away", "from": seen}],
               "orders": [{"when": seen, "targets": ["officer"], "do": "path", "to": "run", "oneway": True, "delay": 4,
                           "unless": ["subdued:officer", "dead:officer"]}],
               "radio": [{"when": seen, "text": "They've seen you! Don't let him reach it!", "unless": "subdued:officer"}],
               "actions": [{"when": seen, "do": "lose", "objective": 2}, {"when": heard, "do": "lose", "objective": 2}]}
        scripts, world = build(doc, squads={"enc:Guards": ["guard1", "guard2"]})
        world.actors |= {"officer", "guard1", "guard2"}
        world.zones |= {"home", "away"}
        world.paths.add("run")
        self.assertEqual(luacheck.check(scripts[name_hash("sw_sk30")]), [])
        return doc, scripts, world

    def play_informants(self):
        _, scripts, world = self.informants()
        g = ct.ContractGame(scripts, world, set(), set())
        ct.start(g, "sw_sk30", {})
        g.advance(3)
        return g

    def test_unless_the_officer_is_already_taken(self):
        """0.594 (The Informants, user: "he's already subdued"): a guard sees the
        player after the officer is taken: no warning, no run, the bonus still lost."""
        g = self.play_informants()
        g.subdued.add("officer")
        g.advance(2)
        g.subdued.discard("officer")            # carried off and gone from the world: still taken
        g.removed.add("officer")
        g.sees.add("guard1")
        g.advance(8)
        notes = " | ".join(g.notes)
        self.assertIn("player spotted: 15:enc:Guards after starts:1", notes)
        self.assertRegex(notes, r"radio line \S+ skipped: officer is a captive already")
        self.assertIn("order path to officer skipped: officer is a captive already", notes)
        self.assertNotIn("text only, no recording", notes)
        self.assertNotIn("order path to officer |", notes)
        self.assertIn("foundry2 lost", notes)
        # free, he runs and the line plays; taken during the order's 4 s delay, he doesn't run
        for taken in (False, True):
            g = self.play_informants()
            g.sees.add("guard1")
            g.advance(2)
            if taken:
                g.subdued.add("officer")
            g.advance(8)
            notes = " | ".join(g.notes)
            self.assertIn("text only, no recording", notes)
            self.assertEqual("order path to officer skipped: officer is a captive already" in notes, taken)

    def test_alerted_without_being_seen(self):
        """0.594 (The Informants, user: alerted by the officer, manning a gun,
        "it still didn't count"): told of the player, with no line of sight, counts."""
        told, strike = (2.0, 6.0, False, 20.0, "nobody"), (2.0, 6.0, False, 0.0, "nobody")
        other, his = (2.0, 7.0, False, 20.0, "tank1"), (2.0, 7.0, True, 0.0, "player0")
        for answer, lost in ((told, True), (his, True), (strike, False), (other, False), ((1.0, 6.0, False, 20.0, "nobody"), False)):
            g = self.play_informants()
            g.alerts["guard2"] = answer
            g.advance(4)
            notes = " | ".join(g.notes)
            self.assertEqual("foundry2 lost" in notes, lost, notes)
            self.assertNotIn("player spotted", notes)
            if lost:
                self.assertRegex(notes, r"alerted: guard2, alert 2, \S+ m from the player, ")
                self.assertIn("moment: alerted enc:Guards after starts:1", notes)
            elif answer[0] == 2:
                self.assertIn("alerted: not counted: guard2, alert 2, ", notes)
        g = self.play_informants()              # one already taken doesn't count
        g.subdued.add("guard2")
        g.alerts["guard2"] = told
        g.advance(4)
        self.assertNotIn("foundry2 lost", " | ".join(g.notes))

    def test_informants_whole_run_and_bad_unless(self):
        doc, scripts, world = self.informants()
        rep = ct.test_contract("sw_sk30", scripts, world, retail(scripts), {})
        self.assertEqual(rep.problems, [])
        self.assertIn("moment: alerted enc:Guards after starts:1", " | ".join(rep.steps))
        world.actors.discard("officer")
        self.assertTrue([p for p in ct.test_contract("sw_sk30", scripts, world, retail(scripts), {}).problems if "\"unless\"" in p])
        for bad in ("officer", "seen:officer", [], ["subdued:officer", 3]):
            with self.assertRaises(ValueError):
                build(dict(doc, radio=[dict(doc["radio"][0], unless=bad)]), squads={"enc:Guards": ["guard1"]})

    def test_a_second_path_is_not_a_retreat(self):
        """0.593 (Signal: his car wrecked, the runner sent on down the car's road):
        how near he got to the first path's end says nothing about the second."""
        doc = {"objectives": [{"type": "goto", "text": "Go", "zone": "lz"}],
               "orders": [{"when": "start", "targets": ["runner"], "do": "path", "to": "to_car", "oneway": True},
                          {"when": "destroyed:car", "targets": ["runner"], "do": "path", "to": "road", "oneway": True}],
               "fail": [{"type": "escapes", "targets": ["runner"], "zone": "lz"}]}
        paths = {"to_car": [[3.0 * i, 0.0, 0.0] for i in range(20)], "road": [[57.0 + 10.0 * i, 0.0, 0.0] for i in range(80)]}
        zc = lambda z: [1.0, 2.0, 3.0]
        zc.path_end = lambda n: paths[n][-1] if n in paths else None
        zc.path_points = lambda n: paths.get(n)
        scripts, world = build(doc)
        scripts[name_hash("sw_sk30")] = missions.objectives_script("sw_sk30", doc, lambda n: [], [], zc)
        world.actors |= {"runner", "car"}
        world.paths |= set(paths)
        g = ct.ContractGame(scripts, world, set(), set())
        g.positions.update({"player0": (-40.0, 0.0, 0.0), "runner": (50.0, 0.0, 0.0)})
        ct.start(g, "sw_sk30", {})
        g.advance(5)
        g.kill("car")
        g.advance(6)
        notes = " | ".join(g.notes)
        self.assertEqual(notes.count("order path to runner"), 2, notes)
        self.assertNotIn("turned back", notes)
        for t in range(4):                     # running back down the second one still is
            g.positions["runner"] = (g.positions["runner"][0] - 6.0, 0.0, 0.0)
            g.advance(1)
        self.assertIn("further from the end of road", " | ".join(g.notes))

    def test_a_following_vehicle_slows_and_stops_behind(self):
        """0.578 (Gaza's Lifeline: the aid truck didn't slow, ran into the player or drove round him):
        the drive model fails the engine's own Follow, and the approach stops behind him at its ring."""
        def run(park, start=(0.0, 0.0, -100.0), player_route=None, marker=False):
            doc = {"objectives": [{"type": "goto", "text": "Go", "zone": "lz"}],
                   "orders": [{"when": "start", "targets": ["truck"], "do": "follow", "park": park}]}
            scripts, world = build(doc)
            world.actors |= {"truck"} | ({missions.follow_marker_name("sw_sk30", 1)} if marker else set())
            world.vehicles.update({"truck": "TYPE_VEHICLE_CAR_GENERAL"})
            g = ct.ContractGame(scripts, world, set(), set())
            g.FOLLOW_DRIVE = True
            g.positions.update({"player0": (0.0, 0.0, 0.0), "truck": start})
            ct.start(g, "sw_sk30", {})
            for p in player_route or ():
                g.positions["player0"] = p
                g.advance(1)
            g.advance(40)
            return g
        old = run(False)
        self.assertTrue(old.drive_problems(10), "the engine's Follow alone should ram or overshoot in the model")
        new = run(True)
        self.assertEqual(new.drive_problems(10), [], " | ".join(new.notes))
        steps = " | ".join(new.notes)
        self.assertIn("follow: truck slowing at ", steps)
        self.assertRegex(steps, r"follow: truck slowing at [\d.]+ m, stopped at [\d.]+ m from player0, [\d.]+ m behind "
                                r"\(at its (ring|place behind player0)[^;]*; nearest [\d.]+ m\)")
        self.assertIn("slower, ", steps)                  # the speed stepped down as it came in
        self.assertLess(new.speeds["truck"], 0.5)          # and it stands
        # the player drove north and stopped: it stops behind him (south), not past him
        for marker in (False, True):
            new = run(True, start=(0.0, 0.0, -150.0), marker=marker,
                      player_route=[(0.0, 0.0, float(z)) for z in range(-60, 61, 12)])
            self.assertEqual(new.drive_problems(10), [], " | ".join(new.notes))
            self.assertLess(new.positions["truck"][2], new.positions["player0"][2])
        self.assertIn("MoveToActor its marker, kept behind player0", " | ".join(new.notes))
        # coming in from the side of a player who drove north: it goes round to behind him, not at him
        new = run(True, start=(-120.0, 0.0, 60.0), marker=True,
                  player_route=[(0.0, 0.0, float(z)) for z in range(-60, 61, 12)])
        self.assertEqual(new.drive_problems(10), [], " | ".join(new.notes))
        self.assertLess(new.positions["truck"][2], new.positions["player0"][2] - 3, " | ".join(new.notes))

    def crew_game(self, lost=(), crewed=True, facing=False, at=(0.0, 0.0, 60.0), catch=False):
        doc = {"objectives": [{"type": "goto", "text": "Go", "zone": "lz"}],
               "actions": [{"when": "start", "delay": 10, "do": "pursue", "targets": ["hum", "tank"], "faction": "nk",
                            "spawn": [{"template": "template_hum", "count": 1}], "seconds": 60, "catch_up": catch,
                            **({} if crewed else {"crewed": False})}]}

        def members(n):
            return []
        hum = {"d": "template_drv", "g": "template_gun"}
        members.crew = lambda n, template=False: {"hum": hum, "template_hum": hum, "tank": {"d": "template_drv"}}.get(n, {})
        _, world = build(doc)
        src = missions.objectives_script("sw_sk30", doc, members, [], lambda z: [1.0, 2.0, 3.0])
        scripts = {name_hash(k): v for k, v in FRAMEWORK.items()}
        scripts[name_hash("sw_sk30")] = src
        world.actors |= {"hum", "tank"}
        world.vehicles.update({"hum": "TYPE_VEHICLE_CAR_GENERAL", "tank": "TYPE_VEHICLE_TANK_GENERAL",
                               "sw_sk30_p1_1_1": "TYPE_VEHICLE_CAR_GENERAL"})
        both = [("driver", "template_drv"), ("gunner", "template_gun")]
        world.crews = {"hum": both, "template_hum": both, "tank": both[:1]}
        lost = frozenset(lost)
        Game = type("Game", (ct.ContractGame,), {"CREW_LOST": lost, "HANDLES_EXIST": True})
        g = Game(scripts, world, set(), set())
        g.facing = facing
        g.positions.update({"player0": (0.0, 0.0, 0.0), "hum": at, "tank": at})
        ct.start(g, "sw_sk30", {})
        return g

    def test_pursuers_caught_up_apart_and_out_of_sight(self):
        """0.616 (PIJ 2, user: the IDF Humvees and bikes "moving closer to me jump by jump, all overlapping
        each other, and with their sides facing me"): each ground one is put on the route well inside
        "catch_up", 20 m further back than the one before it, turned the way the player went, never in
        the player's sight, and not again for 8 s."""
        def run(facing):
            g = self.crew_game(at=(0.0, 0.0, -400.0), facing=facing, catch=150)
            for s in range(40):                  # the player drives off along +z at 10 m/s
                g.positions["player0"] = (0.0, 0.0, 10.0 * s)
                g.advance(1)
            return g, [n for n in g.notes if "pursue: " in n and "caught up" in n]
        g, puts = run(False)
        hum = [n for n in puts if "pursue: hum caught up" in n]
        tank = [n for n in puts if "pursue: tank caught up" in n]
        self.assertTrue(hum and tank, puts)
        self.assertIn("(52.5 to 90, checked in 1 s)", hum[0])
        self.assertIn("(72.5 to 110, checked in 1 s)", tank[0])
        self.assertNotEqual(g.positions["hum"], g.positions["tank"])
        self.assertLessEqual(len(hum), 4, puts)              # 30 s of chase: 8 s at least between two
        self.assertEqual(run(True)[1], [])                   # in sight: never

    def seat(self, g, v, seat):
        return [w for w, x in g.riding.items() if x == v and g.seats.get(w) == seat and w not in g.dead]

    def test_chasing_vehicles_have_their_crew(self):
        """0.596 (The Exchange, user: "the IDF Humvees that chase you need to have gunners in them"):
        an empty gun or wheel filled before the chase, out of sight; a killed gunner stays killed."""
        spawned = "sw_sk30_p1_1_1"
        g = self.crew_game(lost={("hum", "gunner"), ("hum", "driver"), (spawned, "gunner")})
        self.assertEqual(self.seat(g, "hum", "gunner"), [])
        g.advance(5)
        notes = lambda: " | ".join(n for n in g.notes if "crew: " in n)
        self.assertEqual((len(self.seat(g, "hum", "driver")), len(self.seat(g, "hum", "gunner"))), (1, 1), notes())
        self.assertRegex(notes(), r"crew: hum had no gunner: a new one \(template_gun\), 60 m from the player, before the chase; seated")
        g.advance(20)
        self.assertEqual(len(self.seat(g, spawned, "gunner")), 1, notes())
        self.assertRegex(notes(), r"crew: hum at the start of the chase \(pursue\): driver guid: \S+, gunners 1")
        self.assertEqual(self.seat(g, "tank", "gunner") + self.seat(g, "tank", "passenger"), [])      # no gun of its own
        gunner = self.seat(g, "hum", "gunner")[0]
        g.kill(gunner)
        g.advance(10)
        self.assertEqual(self.seat(g, "hum", "gunner"), [], notes())
        self.assertIn("crew: hum: its gunner killed, not replaced", notes())
        self.assertNotIn("foundry_crew_hum_g2", notes())
        # one who got out is put back, not doubled
        back = self.seat(g, spawned, "gunner")[0]
        g.get_out(back)
        g.advance(10)
        self.assertEqual(self.seat(g, spawned, "gunner"), [back], notes())

    def test_a_gunner_gone_in_the_chase_is_replaced(self):
        """0.599: gone from the world, not killed: another is put in; whoever sits there is kept awake."""
        g = self.crew_game()
        notes = lambda: " | ".join(n for n in g.notes if "crew: " in n)
        g.advance(14)
        first = self.seat(g, "hum", "gunner")[0]
        self.assertEqual(first, "hum_crew2")
        self.assertLessEqual({first, "hum_crew1", "tank_crew1", "sw_sk30_p1_1_1_crew2"}, g.kept_awake)
        g.vanish(first)
        g.advance(5)
        self.assertEqual(self.seat(g, "hum", "gunner"), ["foundry_crew_hum_g1"], notes())
        self.assertRegex(notes(), r"crew: hum: its gunner \(.*\) gone, not killed, \d+ s into the chase, .*: another is put in")
        self.assertNotIn("not replaced", notes())
        self.assertIn("foundry_crew_hum_g1", g.kept_awake)
        # the one put in, killed, stays killed
        g.kill("foundry_crew_hum_g1")
        g.advance(8)
        self.assertEqual(self.seat(g, "hum", "gunner"), [], notes())
        self.assertIn("crew: hum: its gunner killed, not replaced", notes())

    def test_a_gunner_gone_or_asleep_before_the_chase_is_replaced(self):
        """0.600 (user, playing 0.596: the Humvees still had no gunners): a handle always "exists",
        so one gone was taken for killed, and one asleep was put back for ever, which does nothing."""
        for how in ("gone", "asleep"):
            g = self.crew_game()
            g.advance(3)
            first = self.seat(g, "hum", "gunner")[0]
            g.vanish(first)
            if how == "asleep":
                g.removed.discard(first)
                g.asleep.add(first)
                g.positions[first] = g.positions["hum"]
            g.advance(5)
            notes = " | ".join(n for n in g.notes if "crew: " in n)
            self.assertEqual(self.seat(g, "hum", "gunner"), ["foundry_crew_hum_g1"], notes)
            self.assertNotIn("not replaced", notes)
            self.assertIn("its gunner (" if how == "gone" else "asleep out of the seat, taken away", notes)
            self.assertIn(first, g.removed)
            self.assertEqual(sorted(g.gone_calls), [])
            g.advance(40)
            self.assertRegex(" | ".join(g.notes), r"crew: hum now \(\d+ s\): driver .*gunners 1 .*; put in 1 \(")

    def test_a_gunner_lost_before_the_chase_is_replaced_when_it_starts(self):
        """0.601: killed (his body in the seat, or out of it) or captive before it: another once it's on."""
        for how in ("killed", "killed out", "taken captive", "killed at the start"):
            g = self.crew_game(at=(0.0, 0.0, 400.0))
            notes = lambda: " | ".join(n for n in g.notes if "crew: hum" in n)
            g.advance(3 if how != "killed at the start" else 9.5)
            first = self.seat(g, "hum", "gunner")[0]
            if how in ("killed out", "taken captive"):
                g.get_out(first)
                g.advance(1)
            g.subdued.add(first) if how == "taken captive" else g.kill(first)
            if how != "killed at the start":
                g.advance(4)
                self.assertEqual(self.seat(g, "hum", "gunner"), [], how + notes())      # not before it
                self.assertIn("before the chase: another when it starts", notes())
            g.advance(10)
            self.assertEqual(self.seat(g, "hum", "gunner"), ["foundry_crew_hum_g1"], how + notes())
            self.assertIn(f"its gunner was {how if how == 'taken captive' else 'killed'} before the chase: a new one", notes())
            self.assertEqual(first in g.removed, how in ("killed", "killed at the start"))     # only a body in the seat
            g.kill("foundry_crew_hum_g1")                   # in the chase: for good
            g.advance(15)
            self.assertEqual(self.seat(g, "hum", "gunner"), [], how + notes())
            self.assertIn("its gunner killed, not replaced", notes())
        g = self.crew_game(at=(0.0, 0.0, 400.0))            # the vehicle wrecked: left
        g.advance(3)
        g.kill("hum_crew2")
        g.kill("hum")
        g.advance(20)
        self.assertFalse([n for n in g.spawned if n.startswith("foundry_crew_hum")])

    def test_a_gunner_left_behind_is_replaced(self):
        g = self.crew_game()
        g.advance(14)
        first = self.seat(g, "hum", "gunner")[0]
        g.get_out(first)
        g.positions[first] = (300.0, 0.0, 0.0)
        g.advance(4)
        self.assertEqual(self.seat(g, "hum", "gunner"), [])             # time to come back
        g.advance(8)
        self.assertEqual(self.seat(g, "hum", "gunner"), ["foundry_crew_hum_g1"])

    def test_gunners_of_a_chase_attack_the_player(self):
        """0.606 (The Exchange, user: "the gunners don't shoot at you and your truck"): an Attack given to a
        vehicle isn't its gunner's; each has his own and a grudge, the vehicle's too, one put in later as well."""
        g = self.crew_game()
        g.GUARD_AI = True
        driven = g.positions["truck"] = (0.0, 0.0, 0.0)
        g.advance(9)
        gunner = self.seat(g, "hum", "gunner")[0]
        self.assertNotEqual(g.guard_on(gunner)[0], "attack")         # not before the chase
        g.riding["player0"], g.seats["player0"] = "truck", "driver"
        g.advance(6)
        notes = lambda: " | ".join(n for n in g.notes if "gunner: " in n)
        spawned = "sw_sk30_p1_1_1"
        for v in ("hum", spawned):
            for who in self.seat(g, v, "gunner"):
                self.assertEqual(g.guard_on(who), ("attack", "player0"), notes())
                self.assertGreater(g.grudge_until[who], g.time)
            self.assertGreater(g.grudge_until[v], g.time)
        driver = self.seat(g, "hum", "driver")[0]
        self.assertNotIn(driver, g.grudge_until)
        g.advance(9)
        self.assertRegex(notes(), r"gunner: hum: on player0 \d s into the pursue, 60 m off \(on the player or their vehicle, type 7")
        self.assertRegex(notes(), r"gunner: hum 10 s into the pursue, 60 m from player0: on the player .*grudge renewed; "
                                  r"on them \d+ of the last 10 s; .* at 100 health")
        self.assertIn("gunner: tank 10 s into the pursue, 60 m from player0: NOBODY at the gun", notes())
        # an order that took him off it, and one put in for another
        g.guard_queue(gunner).clear()
        g.vanish(gunner)
        g.advance(8)
        new = self.seat(g, "hum", "gunner")
        self.assertEqual(new, ["foundry_crew_hum_g1"])
        self.assertEqual(g.guard_on(new[0]), ("attack", "player0"), notes())
        # the pursue over (60 s): no more orders, nor lines past the first 60 s
        g.advance(60)
        g.guard_queue(new[0]).clear()
        g.advance(8)
        self.assertNotEqual(g.guard_on(new[0])[0], "attack")
        self.assertEqual(sum("gunner: hum " in n for n in g.notes), 6 if "60 s into" in notes() else 5, notes())
        self.assertEqual(driven, (0.0, 0.0, 0.0))

    def test_gunner_rehearsal_catches_one_that_never_attacks(self):
        g = self.crew_game()
        mg = g.mission_globals()
        run = lambda scripts: ct._gunner_run("sw_sk30", mg, scripts, g.world, {"called": set(), "defined": set()}, {})
        scripts = dict(g.scripts)
        self.assertEqual(run(scripts), [])
        bad = scripts[name_hash("sw_sk30")].replace("foundry_GunEnemy(r, q, ride)", "")
        self.assertNotEqual(bad, scripts[name_hash("sw_sk30")])
        out = " | ".join(run({**scripts, name_hash("sw_sk30"): bad}))
        self.assertIn("pursue (action 1): hum_crew2, the gunner of hum, isn't attacking the player 8 s in (he's on wait", out)

    def test_subdued_moment(self):
        """0.606 (sw_china20: the IDF shoot the captive their officer becomes): an order, action or
        radio line once someone is taken captive; one taken before its " after " counts when that comes."""
        doc = {"objectives": [{"type": "goto", "text": "Go", "zone": "lz"}],
               "actions": [{"when": "subdued:officer", "do": "invincible", "targets": ["officer"]}],
               "orders": [{"when": "subdued:officer after boarded:car", "targets": ["guard"], "do": "hold"}],
               "radio": [{"when": "subdued:officer", "text": "You have him."}]}
        scripts, world = build(doc)
        world.actors |= {"officer", "guard", "car"}
        self.assertEqual(luacheck.check(scripts[name_hash("sw_sk30")]), [])
        g = ct.ContractGame(scripts, world, set(), set())
        ct.start(g, "sw_sk30", {})
        g.advance(5)
        self.assertNotIn("action invincible", " | ".join(g.notes))
        g.subdued.add("officer")
        g.advance(2)
        said = " | ".join(g.notes)
        self.assertIn("moment: subdued officer", said)
        self.assertIn("action invincible", said)
        holds = lambda: "order hold to guard" in " | ".join(g.notes)
        self.assertFalse(holds())
        g.pulses.append(("boarded", "car"))
        g.advance(3)
        self.assertTrue(holds(), " | ".join(g.notes))
        self.assertEqual(ct.test_contract("sw_sk30", scripts, world, retail(scripts), {}).problems, [])
        with self.assertRaises(ValueError):
            missions.when_of("subdued:", 1, "x")
        # 0.607: one an objective captures isn't taken before his run
        doc = {"objectives": [{"type": "goto", "text": "Go", "zone": "lz"},
                              {"type": "subdue", "text": "Take him", "targets": ["officer"]}],
               "actions": [{"when": "subdued:officer", "do": "invincible", "targets": ["officer"]}],
               "orders": [{"when": "start", "delay": 8, "targets": ["officer"], "do": "path", "to": "run", "oneway": True,
                           "unless": "subdued:officer"}]}
        scripts, world = build(doc)
        world.actors |= {"officer"}
        for kept, objs in ((True, doc["objectives"]), (False, doc["objectives"][:1])):
            scripts, world = build(dict(doc, objectives=objs))
            world.actors |= {"officer"}
            g = ct.ContractGame(scripts, world, set(), set())
            ct.start(g, "sw_sk30", {})
            ct._visit_moments(g)
            self.assertNotIn("officer", g.subdued)      # 0.608: his run ("unless" names him) is still to come
            for _ in range(4):
                ct._visit_moments(g)
            self.assertEqual("officer" in g.subdued, not kept)

    def test_a_crew_that_cannot_be_seated_is_given_up(self):
        g = self.crew_game(lost={("hum", "gunner")})
        type(g).NO_SEATING = frozenset({"hum"})
        g.advance(30)
        made = [n for n in g.spawned if n.startswith("foundry_crew_hum")]
        self.assertEqual((len(made), len([n for n in made if n not in g.removed])), (6, 0), made)   # 3 before the chase, 3 in it
        self.assertEqual(sum("given up" in n for n in g.notes), 2)
        # the chase's own 3 are used; a later one has its own again
        type(g).NO_SEATING = frozenset()
        g.mission.globals["foundry_CrewHunt"]("hum", ct.LuaTable({"cd": "template_drv", "cg": "template_gun"}), None, "pursue")
        g.advance(4)
        self.assertEqual(len(self.seat(g, "hum", "gunner")), 1)

    def test_a_crew_is_not_filled_in_view(self):
        g = self.crew_game(lost={("hum", "gunner")}, facing=True)
        g.advance(9)
        self.assertEqual(self.seat(g, "hum", "gunner"), [])             # he's looking at it
        g.advance(8)
        self.assertEqual(len(self.seat(g, "hum", "gunner")), 1)         # the chase is on: filled anyway
        g = self.crew_game(lost={("hum", "gunner")}, facing=True, at=(0.0, 0.0, 400.0))
        g.advance(5)
        self.assertEqual(len(self.seat(g, "hum", "gunner")), 1)         # too far off to be seen
        g = self.crew_game(lost={("hum", "gunner")}, crewed=False)
        g.advance(30)
        self.assertEqual(self.seat(g, "hum", "gunner"), [])
        with self.assertRaisesRegex(ValueError, "crewed"):
            self.crew_game(crewed=True) and build({"objectives": [{"type": "goto", "text": "Go", "zone": "lz"}], "actions": [
                {"when": "start", "do": "pursue", "targets": ["hum"], "crewed": "yes"}]})

    def test_horn_action(self):
        """0.595 (The Exchange: soldiers got into the player's truck at his horn): people, squads and crews ignore
        it, later arrivals too, the last action to name someone wins, and it's back on after the contract."""
        doc = {"objectives": [{"type": "goto", "text": "Go", "zone": "lz"}],
               "actions": [{"when": "start", "do": "horn", "targets": ["car", "late"], "squads": ["enc:Party"], "on": False},
                           {"when": "start", "delay": 6, "do": "horn", "targets": ["p1"], "on": True}]}
        scripts, world = build(doc, squads={"enc:Party": ["p1", "p2"]})
        world.actors |= {"car", "p1", "p2", "crew1", "crew2"}
        world.vehicles.update({"car": "TYPE_VEHICLE_CAR_GENERAL"})
        g = ct.ContractGame(scripts, world, set(), set())
        g.riding.update({"crew1": "car", "player0": "car"})
        ct.start(g, "sw_sk30", {})
        g.advance(1)
        on = lambda: {a[0]: a[1] for n, a in g.calls if n == "Ai_EnableHornResponse"}
        self.assertEqual(on(), {"p1": False, "p2": False, "crew1": False})
        self.assertIn("horn: 3 ignore the horn of the player, 1 not in the world yet", " | ".join(g.notes))
        world.actors.add("late")
        g.riding["crew2"] = "car"
        g.advance(20)
        self.assertEqual(on(), {"p1": True, "p2": False, "crew1": False, "crew2": False, "late": False})
        notes = " | ".join(n for n in g.notes if "horn: " in n)
        self.assertEqual(notes.count("ignores it too"), 2, notes)       # once each, and no to and fro over p1
        self.assertEqual(notes.count("answers it too"), 0, notes)
        g.invoke(g.mission, "foundry_Fail", "test")
        self.assertEqual(on(), dict.fromkeys(("p1", "p2", "crew1", "crew2", "late"), True))
        for bad in ({}, {"squads": ["Party"]}, {"squads": "enc:Party"}):
            with self.assertRaisesRegex(ValueError, "squads"):
                build(dict(doc, actions=[{"when": "start", "do": "horn", **bad}]))

    def test_a_parked_follower_stands_still(self):
        """0.595 (The Exchange, user: "the two motorcycles and the technical still drive around when they get close"):
        parked is stopped, however it came to park, until the player is off again."""
        for trail in (False, True):
            for start, brake in (((0.0, 0.0, -100.0), 1.5), ((0.0, 0.0, -9.0), 6.0), ((0.0, 0.0, -40.0), 2.0)):
                with self.subTest(trail=trail, start=start):
                    doc = {"objectives": [{"type": "goto", "text": "Go", "zone": "lz"}],
                           "orders": [{"when": "start", "targets": ["bike"], "do": "follow", "ring": [14, 26], "resume": 40,
                                       **({"trail": True} if trail else {})}]}
                    scripts, world = build(doc)
                    world.actors |= {"bike", missions.follow_marker_name("sw_sk30", 1)}
                    world.vehicles.update({"bike": "TYPE_VEHICLE_MOTORCYCLE"})
                    g = ct.ContractGame(scripts, world, set(), set())
                    g.FOLLOW_DRIVE, g.DRIVE_BRAKE = True, brake
                    g.positions.update({"player0": (0.0, 0.0, 0.0), "bike": start})
                    ct.start(g, "sw_sk30", {})
                    g.advance(25)
                    was, run = g.positions["bike"], 0.0
                    for _ in range(300):
                        g.advance(.1)
                        x, _, z = g.positions["bike"]
                        run += math.hypot(x - was[0], z - was[2])
                        was = (x, 0.0, z)
                    notes = " | ".join(n for n in g.notes if "follow: " in n)
                    self.assertLess(run, 1.0, notes)
                    self.assertNotIn("parked but moved", notes)
                    # shoved 5 m (a hit, the player's bumper): said, and it stays where it ended up
                    g.positions["bike"] = (was[0] + 5.0, 0.0, was[2])
                    g.advance(12)
                    self.assertRegex(" | ".join(g.notes), r"follow: bike parked but moved 5 m, at 0 m/s")
                    self.assertAlmostEqual(g.positions["bike"][0], was[0] + 5.0, delta=1.0)
                    g.positions["player0"] = (0.0, 0.0, 90.0)        # off again
                    g.advance(12)
                    self.assertGreater(math.hypot(g.positions["bike"][0] - was[0] - 5, g.positions["bike"][2] - was[2]), 20)

    def test_a_trail_follower_keeps_to_the_route(self):
        """0.592 (Gaza's Lifeline: the second aid truck ran into the player or drove off in odd directions):
        "trail" drives the target's own route, stops short whatever he does, at either truck's brakes and top speed."""
        quarter = math.pi / 2
        # (seconds, m/s2, turn rad/s, speed to reach)
        routes = {
            "brakes hard": [(15, 3, 0, 15), (3, -9, 0, 0)],
            "stop and go": [(8, 3, 0, 15), (3, -8, 0, 0), (6, 0, 0, 0), (8, 3, 0, 15), (3, -8, 0, 0)],
            "U-turn past it": [(10, 3, 0, 14), (1.5, -6, 0, 6), (2.5, 0, math.pi / 2.5, 6), (20, 3, 0, 14), (3, -6, 0, 0)],
            "corners": [(8, 3, 0, 12), (1, 0, quarter, 9), (6, 3, 0, 12), (1, 0, -quarter, 9), (6, 3, 0, 12), (3, -6, 0, 0)],
        }
        doc = {"objectives": [{"type": "goto", "text": "Go", "zone": "lz"}],
               "orders": [{"when": "start", "targets": ["truck"], "do": "follow", "ring": [12, 22], "resume": 35, "trail": True}]}
        for (top, brake, turn, snapshot) in ((15.0, 6.0, 1.5, False), (25.0, 3.0, 1.0, True)):
            for name, legs in routes.items():
                with self.subTest(name, top=top):
                    scripts, world = build(doc)
                    world.actors |= {"truck", missions.follow_marker_name("sw_sk30", 1)}
                    world.vehicles.update({"truck": "TYPE_VEHICLE_CAR_GENERAL"})
                    g = ct.ContractGame(scripts, world, set(), set())
                    g.FOLLOW_DRIVE, g.DRIVE_SNAPSHOT = True, snapshot
                    g.DRIVE_TOP, g.DRIVE_BRAKE, g.DRIVE_TURN = top, brake, turn
                    g.positions.update({"player0": (0.0, 0.0, 0.0), "truck": (0.0, 0.0, -60.0)})
                    ct.start(g, "sw_sk30", {})
                    x = z = h = v = 0.0
                    route, off = [(0.0, float(k)) for k in range(-60, 1, 2)], 0.0
                    for secs, a, rate, to in legs + [(15, 0, 0, 0)]:
                        for _ in range(int(secs * 10)):
                            v = min(to, v + a * .1) if a > 0 else max(to, v + a * .1) if a < 0 else v
                            h += rate * .1
                            x, z = x + math.sin(h) * v * .1, z + math.cos(h) * v * .1
                            g.positions["player0"] = (x, 0.0, z)
                            g.advance(.1)
                            route.append((x, z))
                            tx, _, tz = g.positions["truck"]
                            off = max(off, min(math.hypot(tx - p, tz - q) for p, q in route))
                    notes = " | ".join(n for n in g.notes if "follow: " in n)
                    self.assertEqual(g.drive_problems(12), [], notes)
                    self.assertGreaterEqual(g.drive_nearest["truck"], 8, notes)      # (while it moves)
                    self.assertLess(off, 10, notes)                                  # no way of its own
                    tx, _, tz = g.positions["truck"]
                    self.assertLess(math.hypot(tx - x, tz - z), 35, notes)           # and it came along
                    self.assertLess(g.speeds["truck"], 0.5, notes)
                    self.assertRegex(notes, r"on the route: [\d.]+ m from player0")

    def test_a_marker_the_layers_lack_is_reported(self):
        """0.592: Lifeline's follow marker went into its "unnamed" layer without its name."""
        doc = {"objectives": [{"type": "goto", "text": "Go", "zone": "lz"}],
               "orders": [{"when": "start", "targets": ["truck"], "do": "follow"}]}
        scripts, world = build(doc)
        self.assertEqual(ct._lost_markers("sw_sk30", scripts, world) if not world.known else [], [])
        world.known = True
        self.assertRegex(" ".join(ct._lost_markers("sw_sk30", scripts, world)), "foundry_follow_sw_sk30_1' isn't in the build")
        world.actors.add("foundry_follow_sw_sk30_1")
        self.assertEqual(ct._lost_markers("sw_sk30", scripts, world), [])

    def test_a_trail_is_one_ground_vehicles_follow(self):
        def order(**kw):
            return {"objectives": [{"type": "goto", "text": "Go", "zone": "lz"}],
                    "orders": [{"when": "start", "targets": ["truck"], "do": "follow", **kw}]}
        build(order(trail=25))
        for bad in ({"trail": 5}, {"trail": "yes"}, {"trail": True, "park": False},
                    {"trail": True, "targets": ["truck", "jeep"]}):
            with self.assertRaisesRegex(ValueError, "trail"):
                build(order(**bad))

    def test_vehicle_follow_parks_resumes_catches_up(self):
        """0.511: vehicles following park round the target, resume when it's
        off, are brought up on its route when far behind, and losses are logged."""
        doc = {"objectives": [{"type": "goto", "text": "Go", "zone": "lz"}],
               "orders": [{"when": "start", "targets": ["jeep1", "moto1"], "do": "follow", "target": "transport",
                           "follow_speed": "walk"}]}      # (0.534: no flat-out chase here)
        scripts, world = build(doc)
        world.actors |= {"jeep1", "moto1", "transport"}
        world.vehicles.update({"jeep1": "TYPE_VEHICLE_CAR_GENERAL", "moto1": "TYPE_VEHICLE_CAR_GENERAL",
                               "transport": "TYPE_VEHICLE_CAR_GENERAL"})
        g = ct.ContractGame(scripts, world, set(), set())
        g.positions.update({"transport": (0.0, 0.0, 0.0), "jeep1": (40.0, 0.0, 0.0), "moto1": (50.0, 0.0, 0.0)})
        ct.start(g, "sw_sk30", {})
        g.advance(3)                                     # the transport stands; they're far: following
        g.positions.update({"jeep1": (8.0, 0.0, 0.0), "moto1": (0.0, 0.0, 15.0)})
        g.advance(3)                                     # close in: parked
        for x in range(10, 400, 20):                     # the transport drives off east, they stay
            g.positions["transport"] = (float(x), 0.0, 0.0)
            g.advance(1)
        g.advance(6)
        steps = " | ".join(g.notes)
        for s in ("follow: jeep1 following transport at 10 m (TYPE_VEHICLE_CAR_GENERAL; parks there when transport "
                  "is under 2 m/s, resumes past 30 m, brought up from 150 m behind)",
                  "follow: moto1 following transport at 20 m",
                  # 0.578: inside 3x the ring with the transport standing: the approach parks them
                  "follow: jeep1 slowing at 40 m from transport (transport at 0 m/s): MoveToActor ",
                  "follow: jeep1 slowing at 40 m, stopped at 8 m from transport, ",
                  "follow: moto1 slowing at 50 m, stopped at 15 m from transport, ",
                  "follow: jeep1 resuming (transport ",          # (0.578: a tick later than 0.511's 42 m)
                  "follow: jeep1 follow given again: standing ",
                  "follow: jeep1 caught up: "):
            self.assertIn(s, steps)
        self.assertIn("m back (checked in 1 s)", steps.split("follow: jeep1 caught up: ")[1].split(" | ")[0])
        self.assertIn("follow: jeep1 caught up and held: ", steps)
        # 0.527: a catch-up that springs back is logged, waited on and tried nearer, 4 at most
        g.notes.clear()
        n_puts = 0
        for k in range(120):
            g.positions["jeep1"] = (-500.0, 0.0, 0.0)    # stuck: every put springs back
            g.positions["transport"] = (390.0 + k * 0.1, 0.0, 0.0)
            g.advance(1)
        steps = " | ".join(g.notes)
        n_puts = steps.count("follow: jeep1 caught up: ")
        self.assertEqual(steps.count("follow: jeep1 caught up but did NOT hold ("), 4, steps)
        self.assertEqual(n_puts, 4)
        self.assertIn("1 s before, ", steps)
        self.assertIn("; next try in 5 s, nearer transport", steps)
        self.assertIn("; next try in 20 s, nearer transport", steps)
        self.assertIn("; no more catch-ups for it (it has to drive)", steps)
        g.removed.add("moto1")
        g.advance(2)
        self.assertIn("follow: moto1 LOST: gone from the world (despawned or removed)", " | ".join(g.notes))
        # ("park": false keeps the old follow; a ring inside out is refused)
        self.assertNotIn("park = true", build(dict(doc, orders=[dict(doc["orders"][0], park=False)]))[0][name_hash("sw_sk30")]
                         .split("tFoundryOrders")[1].split("}")[0])
        with self.assertRaises(ValueError):
            build(dict(doc, orders=[dict(doc["orders"][0], ring=[20, 10])]))
        with self.assertRaises(ValueError):
            build(dict(doc, orders=[dict(doc["orders"][0], resume=15)]))

    def test_informants_mechanics(self):
        """0.504: a bonus with no target kept to the end unless lost; an escape
        ignored for a captive driven through; a spotted watch that waits for an
        objective; markers in the log; a second subdue objective on the same one."""
        doc = {"objectives": [{"type": "goto", "text": "Meet", "zone": "lz"},
                              {"type": "goto", "text": "Wait", "zone": "lz2"},
                              {"type": "subdue", "text": "Grab him", "targets": ["officer"], "deliver": "home"},
                              {"type": "unless", "text": "Unseen", "bonus": 25000},
                              {"type": "unless", "text": "Nobody killed", "bonus": 10000}],
               "fail": [{"type": "escapes", "targets": ["officer"], "zone": "away",
                         "from": "spotted:15:enc:Guards after starts:3"}],
               "actions": [{"when": "spotted:15:enc:Guards after starts:3", "do": "lose", "objective": 4}]}
        scripts, world = build(doc, squads={"enc:Guards": ["guard1"]})
        world.actors |= {"officer", "guard1"}
        world.zones |= {"lz", "lz2", "home", "away"}
        src = scripts[name_hash("sw_sk30")]
        self.assertIn("gw = 'starts', gn = 'foundry3'", src)
        rep = ct.test_contract("sw_sk30", scripts, world, retail(scripts), {})
        self.assertEqual(rep.problems, [])
        steps = " | ".join(rep.steps)
        for s in ("foundry4: kept unless lost (no target, no marker)", "foundry3 (subdue) starts",
                  "watch spotted:15:enc:Guards after starts:3 starts", "escape check armed: 1 must not reach away free",
                  "[sim] officer driven through away as a captive", "escape: officer entered away, ignored (captive)",
                  "escape: officer left away; watched again", "foundry4 lost", "foundry5: kept to the end",
                  "COMPLETE, earned 10000",
                  "foundry3: officer delivered: told to get out of the vehicle"):     # 0.526
            self.assertIn(s, steps)
        self.assertNotIn("foundry4: kept to the end", steps)
        # the watch came after objective 3 started, not before
        self.assertLess(steps.index("foundry3 (subdue) starts"), steps.index("watch spotted:15:enc:Guards after starts:3 starts"))
        # an "unless" needs a bonus and no targets; "after" only on a watch or world moment
        for bad in ({"type": "unless", "text": "x"}, {"type": "unless", "text": "x", "bonus": 5, "targets": ["a"]}):
            with self.assertRaises(ValueError):
                build(dict(doc, objectives=doc["objectives"] + [bad]), squads={"enc:Guards": ["guard1"]})
        with self.assertRaises(ValueError):
            build(dict(doc, actions=[{"when": "done:1 after starts:2", "do": "lose", "objective": 4}]),
                  squads={"enc:Guards": ["guard1"]})

    def test_delivered_captive_gets_out(self):
        """0.535: a delivered captive is told to get out every 2 s, kicked out
        from the second try, and its getting out logged (Ace of Clubs)."""
        doc = {"objectives": [{"type": "subdue", "text": "Grab him", "targets": ["officer"], "deliver": "home"},
                              {"type": "goto", "text": "Leave", "zone": "lz"}]}
        scripts, world = build(doc)
        world.actors |= {"officer"}
        world.zones |= {"lz", "home"}
        rep = ct.test_contract("sw_sk30", scripts, world, retail(scripts), {})
        self.assertEqual(rep.problems, [])
        steps = " | ".join(rep.steps)
        self.assertIn("foundry1: officer delivered: told to get out of the vehicle", steps)
        self.assertIn("foundry1: officer out of the vehicle at (", steps)
        self.assertIn(") after 1 try", steps)
        # "remove": "max_wait" goes to the plugin; refused outside 0..3600
        src = build(dict(doc, remove=[{"targets": ["officer"], "max_wait": 15}]))[0][name_hash("sw_sk30")]
        self.assertIn("{ 'officer', true, 25, 80, 15 }", src)
        with self.assertRaises(ValueError):
            build(dict(doc, remove=[{"targets": ["officer"], "max_wait": -1}]))

    def test_wave_layers_wait_for_their_moment(self):
        """0.615: an order naming a wave's member made the script read that
        wave's layer at the start, in place of the map layers it uses."""
        doc = {"objectives": [{"type": "goto", "text": "Go", "zone": "lz"},
                              {"type": "destroy", "text": "Blow it up", "targets": ["tank1", "tank2"]}],
               "waves": [{"when": "starts:2", "objects": ["late"]}],
               "orders": [{"when": "starts:2", "targets": ["late"], "do": "hold"}]}
        src = missions.objectives_script("sw_sk30", doc, lambda n: [], ["isle_market"], lambda z: [1.0, 2.0, 3.0])
        starts = [l for l in src.splitlines() if l.endswith("-- its squads or zones")]
        self.assertEqual(starts, ["Utility_ReadLevelFile('isle_market')   -- its squads or zones"])
        self.assertIn("wave = 'sw_sk30_w1'", src)
        scripts, world = build(doc)
        world.actors.add("late")
        rep = ct.test_contract("sw_sk30", scripts, world, retail(scripts), {})
        self.assertEqual([p for p in rep.problems if "wave layer" in p], [])
        # the old script, reading it at the start, is reported
        h = name_hash("sw_sk30")
        at = scripts[h].index("tFoundryWaves = {")
        end = scripts[h].index("\n}\n", at) + 3
        scripts[h] = scripts[h][:end] + "Utility_ReadLevelFile('sw_sk30_w1')\n" + scripts[h][end:]
        rep = ct.test_contract("sw_sk30", scripts, world, retail(scripts), {})
        self.assertIn("wave layer sw_sk30_w1 read before its moment (when 'starts'): its people are there early", rep.problems)

    def test_deliver_several_vehicles(self):
        """0.538: "vehicles": each marked; done when "need" are in; a destroyed one's
        marker off, failed only once too few are left (Gaza's sw_allies24)."""
        doc = {"objectives": [{"type": "deliver", "text": "Get them there", "zone": "square",
                               "vehicles": ["tank1", "apc1", "apc2"], "need": 1}]}
        scripts, world = build(doc)
        world.actors |= {"tank1", "apc1", "apc2"}
        world.zones |= {"square"}
        src = scripts[name_hash("sw_sk30")]
        self.assertIn("targets = { 'tank1', 'apc1', 'apc2' }, need = 1, zone = 'square'", src)
        rep = ct.test_contract("sw_sk30", scripts, world, retail(scripts), {})
        self.assertEqual(rep.problems, [])
        steps = " | ".join(rep.steps)
        for s in ("deliver: 3 of 3 vehicles marked, 1 to reach square", "marker: foundry1v1 on tank1",
                  "marker: foundry1v3 on apc2", "deliver: tank1 reached square (1 of 1); 3 of 3 alive",
                  "foundry1 done", "COMPLETE"):
            self.assertIn(s, steps)
        # 0.615: once "need" are in, every vehicle's marker goes, not only the one that came
        g = ct._new_game(scripts, world, retail(scripts))
        self.assertFalse(ct.start(g, "sw_sk30", {}))
        g.advance(5.0)
        ct.play(g)
        gone = {str(a[0]) for n, a in g.calls if n == "Objective_Remove"}
        self.assertLessEqual({"foundry1v1", "foundry1v2", "foundry1v3"}, gone)
        # one missing of three, need 3: lost at once
        scripts, world = build(dict(doc, objectives=[dict(doc["objectives"][0], need=3)]))
        world.actors |= {"tank1", "apc1"}
        world.zones |= {"square"}
        rep = ct.test_contract("sw_sk30", scripts, world, retail(scripts), {})
        steps = " | ".join(rep.steps)
        self.assertIn("deliver: apc2 WARNING: not in the world", steps)
        self.assertIn("only 2 of 3 vehicles left, 3 needed", steps)
        for bad in ({"vehicles": []}, {"vehicles": ["a", "a"]}, {"vehicles": ["a"], "vehicle": "b"},
                    {"vehicles": ["a", "b"], "need": 3}):
            with self.assertRaises(ValueError):
                build({"objectives": [dict({"type": "deliver", "text": "x", "zone": "square"}, **bad)]})

    def test_deliver_landed(self):
        """0.539: "landed": done only once the aircraft is set down in the zone."""
        doc = {"objectives": [{"type": "deliver", "text": "Land it", "zone": "pad", "vehicle": "heli1", "landed": True}]}
        scripts, world = build(doc)
        world.actors |= {"heli1"}
        world.zones |= {"pad"}
        self.assertIn("landed = true }", scripts[name_hash("sw_sk30")])
        rep = ct.test_contract("sw_sk30", scripts, world, retail(scripts), {})
        self.assertEqual(rep.problems, [])
        steps = " | ".join(rep.steps)
        self.assertIn("deliver: heli1 landed at pad, ", steps)
        self.assertIn("foundry1 done", steps)
        with self.assertRaises(ValueError):
            build({"objectives": [dict(doc["objectives"][0], landed="yes")]})

    def test_deliver_landed_exit(self):
        """0.589 (Air Superiority: "require you get out of the apache"): "exit":
        landed with the player aboard isn't done (the line is shown); out, it
        is; lifting off again before getting out resets the landing."""
        doc = {"objectives": [{"type": "deliver", "text": "Land it", "zone": "pad", "vehicle": "heli1",
                               "landed": True, "exit": True}]}
        scripts, world = build(doc)
        src = scripts[name_hash("sw_sk30")]
        world.actors |= {"heli1"}
        world.zones |= {"pad"}
        self.assertIn("exit = true, exittext = 'sw.sk30.obj.foundry1.exit' }", src)
        self.assertEqual(luacheck.check(src), [])
        rep = ct.test_contract("sw_sk30", scripts, world, retail(scripts), {})
        self.assertEqual(rep.problems, [])
        steps = " | ".join(rep.steps)
        self.assertIn("deliver: heli1 landed at pad, ", steps)
        self.assertIn("deliver: heli1 landed, the player still aboard: waiting for him to get out", steps)
        self.assertRegex(steps, r"deliver: player out of heli1 \(on foot at \(.*\), 6 m from it\)")
        self.assertLess(steps.index("still aboard"), steps.index("player out of"))
        self.assertLess(steps.index("player out of"), steps.index("foundry1 done"))
        # landed, aboard, then lifted off again: reset
        g = ct._new_game(scripts, world, retail(scripts))
        ct.start(g, "sw_sk30", {})
        g.advance(2.0)
        g.riding["player0"] = "heli1"
        g.positions["heli1"] = (0.0, 0.0, 0.0)
        g.enter("heli1", "pad")
        g.advance(3.0)
        g.positions["heli1"] = (0.0, 20.0, 0.0)
        g.advance(1.0)
        notes = " | ".join(g.notes)
        self.assertIn("deliver: heli1 lifted off again: not landed (", notes)
        self.assertNotIn("foundry1 done", notes)
        for bad in ({"exit": "yes"}, {"landed": False}, {"exit_text": "Out!", "exit": False}):
            with self.assertRaises(ValueError):
                build({"objectives": [dict(doc["objectives"][0], **bad)]})
        s2, _ = build({"objectives": [dict(doc["objectives"][0], exit_text="Out!")]})
        self.assertIn("exittext = 'sw.sk30.obj.foundry1.exit'", s2[name_hash("sw_sk30")])

    def test_escape_aboard(self):
        """0.504: "aboard": only while in that vehicle; free and aboard fails."""
        doc = {"objectives": [{"type": "goto", "text": "Go", "zone": "lz"}],
               "fail": [{"type": "escapes", "targets": ["officer"], "zone": "away", "aboard": "humvee"}]}
        scripts, world = build(doc)
        world.actors |= {"officer", "humvee"}
        world.zones |= {"lz", "away"}
        self.assertIn("aboard = 'humvee'", scripts[name_hash("sw_sk30")])
        rep = ct.test_contract("sw_sk30", scripts, world, retail(scripts), {})
        self.assertEqual(rep.problems, [])
        # the fail run puts him in the humvee, free: that fails
        g = ct._new_game(scripts, world, retail(scripts))
        ct.start(g, "sw_sk30", {})
        g.advance(5.0)
        g.enter("officer", "away")                 # on foot: not aboard
        g.advance(2.0)
        g.leave("officer", "away")
        g.advance(2.0)
        g.passengers.add("officer")
        g.riding["officer"] = "humvee"
        g.enter("officer", "away")
        g.advance(2.0)
        notes = " | ".join(g.notes)
        self.assertIn("escape: officer entered away, ignored (not aboard humvee)", notes)
        self.assertIn("escape: officer left away; watched again", notes)
        self.assertIn("escape: officer entered away, free and aboard humvee: fail", notes)
        self.assertIn("lose", g.flags)

    def test_smoke_pops_at_each_point(self):
        """0.579 (The Crossroads): a smoke action pops a grenade at each point,
        spaced, each logged; a template that isn't loaded is logged as not popped."""
        doc = {"objectives": [{"type": "goto", "text": "Go", "zone": "lz"}],
               "actions": [{"when": "start", "do": "smoke", "at": [[10, 0, 0], [20, 0, 5], [30, 1, 10]], "spacing": 2}]}
        scripts, world = build(doc)
        self.assertEqual(luacheck.check(scripts[name_hash("sw_sk30")]), [])
        g = ct._new_game(scripts, world, retail(scripts))
        ct.start(g, "sw_sk30", {})
        g.advance(1.0)
        notes = " | ".join(g.notes)
        self.assertIn("smoke: popped 1 of 3 at (10, 0), 10 m from the player (template_amm_smokegrenade as "
                      "foundry_smoke_sw_sk30_1_1_1)", notes)
        self.assertNotIn("popped 2 of 3", notes)              # spaced 2 s
        g.advance(5.0)
        notes = " | ".join(g.notes)
        self.assertIn("smoke: popped 2 of 3 at (20, 5)", notes)
        self.assertIn("smoke: popped 3 of 3 at (30, 10)", notes)
        self.assertEqual(g.positions["foundry_smoke_sw_sk30_1_1_3"], (30.0, 1.3, 10.0))
        self.assertEqual(g.spawned_from["foundry_smoke_sw_sk30_1_1_2"], "template_amm_smokegrenade")
        g = ct._new_game(scripts, world, retail(scripts))
        g.not_loaded.add("template_amm_smokegrenade")
        ct.start(g, "sw_sk30", {})
        g.advance(6.0)
        self.assertIn("smoke: NOT popped 1 of 3 at (10, 0): template_amm_smokegrenade not loaded", " | ".join(g.notes))
        for bad in ({"at": [1, 2, 3]}, {"at": []}, {"spacing": -1}, {"template": "smoke"}):
            with self.assertRaises(ValueError):
                build(dict(doc, actions=[dict(doc["actions"][0], **bad)]))

    def test_a_fleeing_target_stopped_is_logged(self):
        """0.579 (The Crossroads): an escapes or verify target killed or subdued:
        "stopped: <a> (how) at (x, z), N m from <zone>, on foot | aboard <vehicle>"."""
        doc = {"objectives": [{"type": "verify", "text": "Kill or take him", "targets": ["hamid"]},
                              {"type": "verify", "text": "And his driver", "targets": ["driver"]}],
               "fail": [{"type": "escapes", "targets": ["hamid", "driver"], "zone": "away", "aboard": "car"}]}
        scripts, world = build(doc)
        world.actors |= {"hamid", "driver", "car"}
        world.zones |= {"away"}
        src = scripts[name_hash("sw_sk30")]
        self.assertIn("tFoundryStopVeh = { 'car' }", src)
        g = ct._new_game(scripts, world, retail(scripts))
        g.positions.update({"hamid": (30.0, 0.0, 40.0), "driver": (0.0, 0.0, 0.0)})
        ct.start(g, "sw_sk30", {})
        g.advance(3.0)
        g.subdued.add("hamid")
        g.passengers.add("driver")
        g.riding["driver"] = "car"
        g.dead.add("driver")
        g.advance(2.0)
        notes = " | ".join(g.notes)
        self.assertRegex(notes, r"stopped: hamid \(subdued\) at \(30, 40\), [\d.]+ m from away, on foot")
        self.assertIn("stopped: driver (killed) at (0, 0)", notes)
        self.assertIn(", aboard car", notes.split("stopped: driver")[1].split(" | ")[0])
        self.assertEqual(notes.count("stopped: hamid"), 1)        # once

    def test_result_lines_on_the_complete_screen(self):
        """0.617: "result_lines": rows set as the contract starts, one a script
        sets by its text, the dead counted as it's won, before the screen."""
        doc = {"objectives": [{"type": "goto", "text": "Go", "zone": "lz"}],
               "result_lines": [{"text": "Killed in the area", "deaths": "all"}, {"text": "Homes", "value": 3},
                                {"text": "Bulletins"}],
               "deaths_area": {"at": [10, -20], "within": 300}}
        src = missions.objectives_script("sw_sk30", doc, lambda n: [], [], lambda z: [1.0, 2.0, 3.0])
        self.assertEqual(luacheck.check(src), [])
        self.assertIn("tFoundryResultArea = { x = 10, z = -20, r = 300 }", src)
        scripts, world = build({"objectives": doc["objectives"]})
        self.assertIn('no "result_lines"', scripts[name_hash("sw_sk30")])
        scripts[name_hash("sw_sk30")] = src
        g = ct._new_game(scripts, world, retail(scripts))
        g.result_rows["left over"] = 1
        g.deaths["all"] = 5                      # before the contract
        ct.start(g, "sw_sk30", {})
        g.advance(1.0)
        self.assertEqual(g.result_rows, {"Killed in the area": "", "Homes": 3, "Bulletins": ""})
        g.deaths["all"] = 14
        g.result_line("Bulletins", 2)
        ct.play(g)
        self.assertTrue(any("end screen: win asked for" in n for n in g.notes), g.notes)
        self.assertEqual(g.result_rows, {"Killed in the area": 14, "Homes": 3, "Bulletins": 2})
        for rows, area in (([], None), ([{"text": "a"}] * 2, None), ([{"text": "a", "value": 1, "deaths": "all"}], None),
                           ([{"text": "a", "deaths": "nobody"}], None), ([{"text": "x" * 61}], None),
                           ([{"text": str(i)} for i in range(5)], None), ([{"text": "a", "value": 1}], {"at": [0, 0], "within": 5}),
                           ([{"text": "a", "deaths": "civ"}], {"at": [0], "within": 5})):
            bad = dict(doc, result_lines=rows, deaths_area=area)
            if area is None:
                bad.pop("deaths_area")
            with self.subTest(rows=rows, area=area), self.assertRaisesRegex(ValueError, "result|deaths_area"):
                missions.objectives_script("sw_sk30", bad, lambda n: [], [], lambda z: [1.0, 2.0, 3.0])

    def test_the_maps_clock(self):
        """0.621: a contract's script sets and holds the hour, the decline and the crowds."""
        scripts, world = build({"objectives": [{"type": "goto", "text": "Go", "zone": "lz"}]})
        scripts[name_hash("sw_sk30")] += """
        Foundry_SetHour(20); Foundry_SetHour(6); Foundry_HoldHour(true); Foundry_SetDecline(0.5, 60)
        local h, d = Foundry_Hour()
        local p, v = Foundry_CrowdScale(0.5, 0.25)
        Foundry_Log("clock " .. h .. " " .. d .. " " .. Foundry_Decline() .. " " .. p .. " " .. v)
        """
        g = ct._new_game(scripts, world, retail(scripts))
        ct.start(g, "sw_sk30", {})
        self.assertTrue(any("clock 6" in n and "0.25" in n for n in g.notes), g.notes)
        self.assertEqual((g.sky["day"], g.sky["held"], g.sky["decline"], g.sky["crowds"]), (2, True, 0.5, (0.5, 0.25)))

    def test_spawn_log_where_men_spawn_and_stay(self):
        """0.580 (Dry Season): "spawn_log" logs where each placed man of the
        listed squads first exists against his spot, then "check" s later
        whether he's still there (1 m), or NOT spawned if his squad is up."""
        spots = {"top1": [10.0, 45.78, 5.0], "top2": [20.0, 45.78, 5.0], "top3": [30.0, 45.78, 5.0],
                 "top4": [40.0, 45.78, 5.0]}

        def members(n):
            return list(spots) if n == "enc1:Tanks" else []
        members.placed = lambda n: [(m, spots[m]) for m in members(n)]
        doc = {"objectives": [{"type": "goto", "text": "Go", "zone": "lz"}],
               "spawn_log": {"squads": ["enc1:Tanks"], "check": 5}}
        src = missions.objectives_script("sw_sk30", doc, members, [], lambda z: [1.0, 2.0, 3.0])
        self.assertIn("px = 10, py = 45.78, pz = 5", src)
        scripts, world = build({k: v for k, v in doc.items() if k != "spawn_log"})
        scripts[name_hash("sw_sk30")] = src
        world.actors |= {"top1", "top2", "top4"}
        self.assertEqual(luacheck.check(src), [])
        g = ct._new_game(scripts, world, retail(scripts))
        g.positions.update({m: tuple(p) for m, p in spots.items()})
        ct.start(g, "sw_sk30", {})
        g.advance(1.0)
        notes = " | ".join(g.notes)
        self.assertIn("spawned: top1 at (10, 45.8, 5), placed at (10, 45.8, 5) (enc1:Tanks)", notes)
        self.assertNotIn("NOT spawned", notes)
        g.positions["top2"] = (20.0, 34.8, 5.0)
        g.positions["top4"] = (43.0, 45.78, 5.0)
        g.advance(6.0)
        notes = " | ".join(g.notes)
        self.assertIn("spawn: top1 on its spot (y ok, 45.8) at 5 s", notes)
        self.assertIn("spawn: top2 fell to y 34.8 (11 m below its spot) at 5 s", notes)
        self.assertIn("spawn: top4 moved 3 m from its spot at 5 s", notes)
        self.assertIn("spawn: top3 NOT spawned (enc1:Tanks up 5 s", notes)
        self.assertEqual(notes.count("spawned: top1"), 1)
        world.actors -= {"top1", "top2", "top4"}            # a squad that never comes
        g = ct._new_game(scripts, world, retail(scripts))
        g.positions.update({m: tuple(p) for m, p in spots.items()})
        g.positions["player0"] = (10.0, 0.0, 105.0)
        ct.start(g, "sw_sk30", {})
        g.advance(31.0)
        self.assertIn("spawn: enc1:Tanks none in the world yet, 30 s in (the player 100 m from its first spot)",
                      " | ".join(g.notes))
        for bad in ({"squads": ["Tanks"]}, {"squads": []}, {"squads": ["enc1:Tanks"], "check": 0}, []):
            with self.assertRaises(ValueError):
                missions.objectives_script("sw_sk30", dict(doc, spawn_log=bad), members, [], lambda z: [1.0, 2.0, 3.0])

    def test_remove_action_clears_a_wreck_and_checks_its_zone(self):
        """0.580 (Dry Season): a remove action takes a destroyed blocker's
        wreck out mid-contract, logged where and as what; "check_zone" then
        lists named objects still in that zone."""
        def members(n):
            return []
        members.own, members.layer_all = [], ["blocker", "tanker", "crate"]

        def zc(z):
            return [5.0, 0.0, 5.0]
        zc.points = lambda z: [[0, 0, 0], [10, 0, 0], [10, 0, 10], [0, 0, 10]] if z == "lane" else None
        doc = {"objectives": [{"type": "destroy", "text": "Wreck it", "targets": ["blocker"]},
                              {"type": "goto", "text": "Go", "zone": "lz"}],
               "actions": [{"when": "destroyed:blocker", "do": "remove", "targets": ["blocker"], "delay": 4,
                            "check_zone": "lane", "ignore": ["tanker"]}]}
        src = missions.objectives_script("sw_sk30", doc, members, [], zc)
        self.assertEqual(luacheck.check(src), [])
        scripts, world = build({"objectives": doc["objectives"]})
        scripts[name_hash("sw_sk30")] = src
        world.actors |= {"blocker", "tanker", "crate"}
        g = ct._new_game(scripts, world, retail(scripts))
        g.positions.update({"blocker": (4.0, 0.0, 6.0), "tanker": (5.0, 0.0, 5.0), "crate": (50.0, 0.0, 5.0)})
        ct.start(g, "sw_sk30", {})
        g.advance(2.0)
        g.dead.add("blocker")
        g.advance(2.0)
        self.assertNotIn("remove: blocker", " | ".join(g.notes))     # 4 s after
        g.advance(4.0)
        notes = " | ".join(g.notes)
        self.assertIn("remove: blocker removed at (4, 6) (wreck)", notes)
        self.assertIn("blocker", g.removed)
        self.assertIn("remove: zone lane clear (none of 2 named objects in it", notes)
        g = ct._new_game(scripts, world, retail(scripts))
        g.positions.update({"blocker": (4.0, 0.0, 6.0), "tanker": (5.0, 0.0, 5.0), "crate": (3.0, 0.0, 3.0)})
        g.dead.add("crate")
        ct.start(g, "sw_sk30", {})
        g.advance(1.0)
        g.dead.add("blocker")
        g.advance(7.0)
        self.assertIn("remove: zone lane NOT clear: crate (wreck)", " | ".join(g.notes))
        rep = ct.test_contract("sw_sk30", scripts, world, retail(scripts), {})
        # test-contracts: its player destroys the blocker, the action clears it, and a
        # named object still in the lane (the crate, at the origin there) fails the contract
        self.assertIn("remove: zone lane NOT clear: crate (alive)", rep.problems)
        for bad in ({"targets": []}, {"unseen": "yes"}, {"check_zone": "nowhere"}, {"near": 90}):
            with self.assertRaises(ValueError):
                missions.objectives_script("sw_sk30", dict(doc, actions=[dict(doc["actions"][0], **bad)]), members, [], zc)

    def test_wingmen_hold_slots_height_and_attack(self):
        """0.580 (Air Superiority): a "wing" order keeps each aircraft in its
        slot behind the player, over the ground and apart; a listed foe in
        reach is attacked, and it's back to its slot once he's down. In the air
        model: none within 15 m of another or under 20 m."""
        wings = ["w1", "w2", "w3"]
        doc = {"objectives": [{"type": "goto", "text": "Go", "zone": "lz"}],
               "orders": [{"when": "start", "targets": wings, "do": "wing", "engage": ["rpg1"], "range": 200}]}
        scripts, world = build(doc)
        src = scripts[name_hash("sw_sk30")]
        self.assertEqual(luacheck.check(src), [])
        marks = [missions.wing_marker_name("sw_sk30", 1, j) for j in (1, 2, 3)]
        world.actors |= set(wings) | set(marks) | {"rpg1"}
        for w in wings:
            world.vehicles[w] = "TYPE_VEHICLE_HELICOPTER_GENERAL"
        g = ct._new_game(scripts, world, retail(scripts))
        g.AIR_FLY = True
        g.positions.update({"player0": (0.0, 60.0, 0.0), "w1": (10.0, 0.0, -20.0), "w2": (10.0, 0.0, -44.0),
                            "w3": (10.0, 0.0, -68.0), "rpg1": (0.0, 30.0, 900.0)})
        ct.start(g, "sw_sk30", {})
        def fly(n):                             # the player flies north at 20 m/s
            for _ in range(n):
                x, y, z = g.positions["player0"]
                g.positions["player0"] = (x, y, z + 20.0)
                g.advance(1.0)
        fly(40)
        notes = " | ".join(g.notes)
        self.assertIn("wing: w1 with player0, slot 40 m behind, -40 m aside, 40 m over the ground (+0 m)", notes)
        self.assertRegex(notes, r"wing: w2 [\d.]+ m over the ground")
        self.assertIn("wing: w1 attacking rpg1", notes)          # in reach as they come up on him
        g.dead.add("rpg1")
        fly(20)
        notes = " | ".join(g.notes)
        self.assertRegex(notes, r"wing: w\d's target rpg1 down \(after \d+ s")
        self.assertRegex(notes.split("target rpg1 down")[-1], r"wing: w1 [\d.]+ m over the ground .* in formation")
        self.assertEqual(g.air_problems(), [])
        # too low: a slot at 15 m over the ground, none stacked, the player at the ground
        doc2 = {"objectives": doc["objectives"],
                "orders": [{"when": "start", "targets": wings, "do": "wing", "altitude": 15, "stack": 0}]}
        scripts2, _ = build(doc2)
        g = ct._new_game(scripts2, world, retail(scripts2))
        g.AIR_FLY = True
        g.positions.update({"player0": (0.0, 0.0, 0.0), "w1": (10.0, 0.0, -20.0), "w2": (10.0, 0.0, -44.0),
                            "w3": (10.0, 0.0, -68.0)})
        ct.start(g, "sw_sk30", {})
        g.advance(30.0)
        self.assertTrue(any("under 20 m" in p for p in g.air_problems()))
        g.positions["w1"] = g.positions["w2"]           # into each other
        g.advance(1.0)
        g.dead.add("w2")
        g.advance(2.0)
        self.assertRegex(" | ".join(g.notes), r"wing: w2 destroyed at \(.*\), likely a collision: w\d [\d.]+ m off")
        for bad in ({"targets": None, "squad": None}, {"spacing": 5}, {"engage": [3]}):
            with self.assertRaises(ValueError):
                build(dict(doc, orders=[dict(doc["orders"][0], **bad)]))

    def test_a_helicopter_at_its_paths_end_has_arrived(self):
        """0.580 (Air Superiority): a helicopter's PathMove never reached command
        status 3, so its "arrived:" moment (and the follow after it) never came;
        within 30 m of a oneway path's last point it has arrived."""
        doc = {"objectives": [{"type": "goto", "text": "Go", "zone": "lz"}],
               "orders": [{"when": "start", "targets": ["heli"], "do": "path", "to": "p1", "oneway": True},
                          {"when": "arrived:heli", "targets": ["heli"], "do": "hold"}]}

        def zc(z):
            return [1.0, 2.0, 3.0]
        zc.path_end = lambda n: [100.0, 50.0, 200.0] if n == "p1" else None
        src = missions.objectives_script("sw_sk30", doc, lambda n: [], [], zc)
        self.assertIn("pend = { 100.00, 200.00 }", src)
        scripts, world = build({"objectives": doc["objectives"]})
        scripts[name_hash("sw_sk30")] = src
        world.actors.add("heli")
        world.paths.add("p1")
        world.vehicles["heli"] = "TYPE_VEHICLE_HELICOPTER_GENERAL"
        g = ct._new_game(scripts, world, retail(scripts))
        g.positions["heli"] = (0.0, 50.0, 0.0)
        ct.start(g, "sw_sk30", {})
        g.advance(4.0)
        self.assertNotIn("order hold", " | ".join(g.notes))
        g.positions["heli"] = (90.0, 60.0, 195.0)
        g.advance(4.0)
        notes = " | ".join(g.notes)
        self.assertRegex(notes, r"drive: heli arrived \([\d.]+ m from the end of its path; command status")
        self.assertIn("order hold to heli", notes)

    def test_after_skips_a_moment_that_comes_too_soon(self):
        """0.580 (The Crossroads): an order, action or radio line with "after"
        counts its moment only once that has happened; before, it's skipped and
        logged. A "lock" action keeps the player out of a vehicle."""
        doc = {"objectives": [{"type": "goto", "text": "Go", "zone": "lz"},
                              {"type": "goto", "text": "Then", "zone": "lz2"}],
               "orders": [{"when": "destroyed:tank1", "after": "done:1", "targets": ["doc"], "do": "hold"}],
               "actions": [{"when": "destroyed:tank1", "after": "done:1", "do": "popup", "title": "T", "text": "Boom"},
                           {"when": "start", "do": "lock", "targets": ["tank2"]},
                           {"when": "done:1", "do": "lock", "targets": ["tank2"], "on": False}],
               "radio": [{"when": "destroyed:tank1", "after": "done:1", "text": "It's down!"}]}
        scripts, world = build(doc)
        world.zones |= {"lz2"}
        src = scripts[name_hash("sw_sk30")]
        self.assertEqual(luacheck.check(src), [])
        self.assertIn("aw = 'done', an = 'foundry1', atext = 'done:1'", src)
        g = ct._new_game(scripts, world, retail(scripts))
        ct.start(g, "sw_sk30", {})
        g.advance(1.0)
        g.dead.add("tank1")                          # before objective 1 is done
        g.advance(3.0)
        notes = " | ".join(g.notes)
        self.assertIn("order hold to doc skipped: destroyed:tank1 came before done:1", notes)
        self.assertIn("action popup skipped: destroyed:tank1 came before done:1", notes)
        self.assertIn("radio line 1 skipped: destroyed:tank1 came before done:1", notes)
        self.assertNotIn("order hold to doc |", notes + " |")
        self.assertIn("lock: tank2 locked: the player cannot get in", notes)
        # once done:1 has happened, the moment counts
        g = ct._new_game(scripts, world, retail(scripts))
        ct.start(g, "sw_sk30", {})
        g.advance(1.0)
        g.enter("player0", "lz")
        g.advance(2.0)
        g.dead.add("tank1")
        g.advance(3.0)
        notes = " | ".join(g.notes)
        self.assertIn("foundry1 done", notes)
        self.assertIn("lock: tank2 unlocked", notes)
        self.assertNotIn("skipped", notes)
        self.assertIn("order hold to doc", notes)
        with self.assertRaises(ValueError):
            build(dict(doc, orders=[dict(doc["orders"][0], after="soon")]))
        # 0.582: test-contracts holds a gated moment until its "after" has
        # happened (Crossroads: boarded/destroyed after the breach), so the
        # gated entries are given and not reported "never given"
        gated = dict(doc, actions=doc["actions"][1:],
                     orders=[{"when": "boarded:car", "after": "done:1", "targets": ["doc"], "do": "hold"}],
                     radio=[{"when": "boarded:car", "after": "done:1", "text": "In the car!"}])
        scripts, world = build(gated)
        world.zones |= {"lz2"}
        rep = ct.test_contract("sw_sk30", scripts, world, retail(scripts), {})
        self.assertEqual(rep.problems, [])
        self.assertNotIn("skipped", " | ".join(rep.notes))

    def test_placed_actors_stand_where_the_build_put_them(self):
        """0.585 (Gaza's Air Superiority, wings on a placed marker): an actor no
        command has moved reads its placed position, not the origin."""
        scripts, world = build(DOC)
        world.placed = {"tank1": (1816.0, 66.7, -1654.0)}
        g = ct.ContractGame(scripts, world, set(), set())
        ct.start(g, "sw_sk30", {})
        pos = g.mission.globals["Actor_GetPosition"]("tank1")
        self.assertEqual(tuple(pos)[:3], (1816.0, 66.7, -1654.0))
        self.assertEqual(tuple(g.mission.globals["Actor_GetPosition"]("tank2"))[:3], (0.0, 0.0, 0.0))
        g.positions["tank1"] = (1.0, 2.0, 3.0)                  # once moved, where it went
        self.assertEqual(tuple(g.mission.globals["Actor_GetPosition"]("tank1"))[:3], (1.0, 2.0, 3.0))

    def test_contract_guard_keeps_ambient_strikes_off_its_people(self):
        """0.584 (Gaza's sw_china22: a map airstrike killed the courier the
        player was after): Foundry_ContractGuard(x, z, r) names the nearest
        live actor the contract needs within r m, nil once it is over."""
        doc = {"objectives": [{"type": "destroy", "text": "Kill", "targets": ["tank1"]},
                              {"type": "deliver", "text": "Drive", "vehicle": "van", "zone": "lz"}],
               "fail": [{"type": "dies", "targets": ["doc"]}],
               "orders": [{"when": "start", "targets": ["tank2"], "do": "hold"}]}
        scripts, world = build(doc)
        world.actors |= {"van"}
        src = scripts[name_hash("sw_sk30")]
        self.assertEqual(luacheck.check(src), [])
        self.assertIn("tFoundryGuard = { 'tank1', 'van', 'doc', 'tank2' }", src)
        g = ct.ContractGame(scripts, world, set(), set())
        ct.start(g, "sw_sk30", {})
        g.advance(1.0)
        guard = g.mission.globals["Foundry_ContractGuard"]
        for a, at in {"tank1": (500.0, 0.0, 0.0), "van": (900.0, 0.0, 900.0),
                      "doc": (100.0, 0.0, 30.0), "tank2": (-900.0, 0.0, 0.0)}.items():
            g.positions[a] = at
        def ask(x, z, r=70.0):
            got = guard(x, z, r)
            got = got if isinstance(got, (list, tuple)) else (got,)
            return got[0], (round(float(got[1])) if len(got) > 1 and got[1] is not None else None)
        self.assertEqual(ask(100.0, 0.0), ("doc", 30))
        self.assertEqual(ask(300.0, 300.0), (None, None))
        g.dead.add("doc")
        self.assertEqual(ask(100.0, 0.0), (None, None))        # the dead aren't guarded
        self.assertEqual(ask(480.0, 0.0), ("tank1", 20))

    def test_timed_legs_logged_and_driven_briskly(self):
        """0.583 (Gaza's Lifeline): a timer from one deliver to the next logs
        its leg made (with time spare) or missed (how far the truck still was);
        test-contracts drives a leg with "route_m" at its "test_speed" (it must
        be made) and at half (it must be missed)."""
        def doc(seconds, legs=True):
            fail = {"type": "timer", "seconds": seconds, "from": "done:1", "until": "done:2"}
            if legs:
                fail.update({"leg": "Gate->Shati", "route_m": 1000, "test_speed": 20})
            return {"objectives": [{"type": "goto", "text": "Go", "zone": "lz"},
                                   {"type": "deliver", "text": "Drive", "vehicle": "van", "zone": "lz2"}],
                    "fail": [fail]}
        def run(d):
            scripts, world = build(d)
            world.actors |= {"van"}
            world.zones |= {"lz2"}
            self.assertEqual(luacheck.check(scripts[name_hash("sw_sk30")]), [])
            return ct.test_contract("sw_sk30", scripts, with_markers(scripts, world), retail(scripts), {})
        # 1000 m at 20 m/s: 50 s; at half, 100 s. A 75 s limit is brisk
        rep = run(doc(75))
        self.assertEqual(rep.problems, [])
        steps = " | ".join(rep.steps)
        self.assertIn("leg Gate->Shati: on, limit 75 s, van ", steps)
        self.assertRegex(steps, r"leg Gate->Shati: limit 75 s, made in 5\d(\.\d)? s \(2\d(\.\d)? s spare\)")
        self.assertIn("leg Gate->Shati: at 20 m/s 50 s of 75 s; missed at half speed", " | ".join(rep.notes))
        # 120 s: made at half speed too, not brisk
        rep = run(doc(120))
        self.assertTrue(any("leg Gate->Shati: made at half its test_speed" in p and "not brisk" in p
                            for p in rep.problems), rep.problems)
        # 40 s: missed at full speed, with how far the van still was
        rep = run(doc(40))
        self.assertTrue(any(p.startswith("leg Gate->Shati at its test_speed: missed (limit 40 s run out, van still ")
                            for p in rep.problems), rep.problems)
        # no "leg": named from its moments, logged all the same
        scripts, world = build(doc(75, legs=False))
        self.assertIn("leg = 'done:1->done:2'", scripts[name_hash("sw_sk30")])
        for bad in ({"route_m": 1000}, {"route_m": 0, "test_speed": 20}, {"leg": ""}):
            d = doc(75, legs=False)
            d["fail"][0].update(bad)
            with self.assertRaises(ValueError):
                build(d)

    def test_mails_and_popups_in_mid_contract(self):
        doc = {"objectives": [{"type": "goto", "text": "Go", "zone": "lz"}],
               "actions": [{"when": "start", "do": "mail", "subject": "Change of plan", "body": "Go north."},
                           {"when": "done:1", "do": "mail", "id": "help_support"},
                           {"when": "start", "do": "popup", "title": "Tip", "text": "Press Y."}]}
        scripts, world = build(doc)
        world.emails["sw_sk30_m1"] = ("mail.a.subject", "mail.a.body")
        world.emails["help_support"] = ("mail.a.subject", "mail.a.body")
        rep = ct.test_contract("sw_sk30", scripts, world, retail(scripts), {})
        self.assertEqual(rep.problems, [])
        steps = " | ".join(rep.steps)
        for s in ("action mail", "action popup", "COMPLETE"):
            self.assertIn(s, steps)
        del world.emails["help_support"]                     # a mail the build doesn't have is caught
        rep = ct.test_contract("sw_sk30", scripts, world, retail(scripts), {})
        self.assertTrue(any("help_support" in p for p in rep.problems), rep.problems)



CARD_DOC = {"objectives": [{"type": "verify", "text": "Verify him", "targets": ["doc"], "blip": "clubs",
                            "card": "2", "suit": "clubs", "bounty": 25000}]}


class CardScreen(unittest.TestCase):
    """0.603: a contract that ends on a Deck card waits for the verify screen and its bounty."""

    def game(self, doc=CARD_DOC, alter=lambda s: s, **kw):
        scripts, world = build(doc)
        scripts[name_hash("sw_sk30")] = alter(scripts[name_hash("sw_sk30")])
        r = retail(scripts)
        g = type("Game", (ct.ContractGame,), kw)(scripts, with_markers(scripts, world), r["called"], r["defined"])
        self.assertIsNone(ct.start(g, "sw_sk30", {}))
        g.advance(5.0)
        return g, dict(g.mission_globals())

    def order(self, g):
        return [(n, None if n.endswith("Sequence") else a[0]) for n, a in g.calls
                if n in ("Desktop_BeginVerify", "Player_AdjustMoney", "Desktop_BeginWinSequence", "Desktop_BeginLoseSequence")]

    def test_screen_then_bounty_then_complete(self):
        for alive, pays in ((False, 25000.0), (True, 50000.0)):
            g, mg = self.game(TAKE_ALIVE=alive)
            self.assertIsNone(ct.play(g))
            self.assertEqual(self.order(g), [("Desktop_BeginVerify", "clubs2"), ("Player_AdjustMoney", pays),
                                             ("Desktop_BeginWinSequence", None), ("Player_AdjustMoney", 5000.0)])
            self.assertEqual(ct._card_problems(g, mg, alive), [])
            notes = [n for n in g.notes if re.search("verify screen: |bounty: |COMPLETE", n)]
            for n, want in zip(notes, ("started", "closed", "paid", "COMPLETE"), strict=True):
                self.assertIn(want, n)

    def test_the_old_way_is_caught(self):
        g, mg = self.game(alter=lambda s: s.replace("if tFoundryCards[1] then\nfoundry_StopTimer()", "if nil then\n", 1))
        ct.play(g)
        bad = ct._card_problems(g, mg)
        self.assertTrue(any("cut off by the win screen" in b for b in bad), bad)
        self.assertTrue(any("0 times before the completion screen, not 1" in b for b in bad), bad)

    def test_no_callback_pays_once_and_completes(self):
        g, mg = self.game(VERIFY_LOST=True)
        self.assertIsNone(ct.play(g))
        self.assertEqual(ct._card_problems(g, mg), [])
        self.assertTrue(any("never reported closing" in n for n in g.notes))

    def test_verify_midway_then_complete_and_a_lost_end_screen(self):
        """0.609: a card verified mid-way, then COMPLETE; and the pause menu opened
        as the completion screen is asked for, so it never comes: the contract
        still ends, once."""
        doc = {"objectives": [CARD_DOC["objectives"][0],
                              {"type": "destroy", "text": "Destroy it", "targets": ["tank1"]}]}
        ends = ["end screen: win asked for", "end screen: win closed"]
        for paused in (False, True):
            g, mg = self.game(doc, PAUSE_AT_END=paused)
            ct.play(g)
            g.advance(15.0)
            self.assertEqual(ct._card_problems(g, mg), [])
            self.assertIn("post_MissionComplete", g.flags)
            said = [n for n in g.notes if "end screen: " in n]
            self.assertEqual(sum("win closed" in n for n in said), 1, said)
            self.assertEqual(any("never reported closing" in n for n in said), paused, said)
            for want in ends:
                self.assertTrue(any(want in n for n in said), said)

    def test_a_lost_lose_screen_and_the_old_way(self):
        g, mg = self.game(PAUSE_AT_END=True)
        g.invoke(g.mission, "mission_MissionFailure")
        g.advance(15.0)
        self.assertEqual(sum("end screen: lose closed (mission_MissionFailureRetryNo" in n for n in g.notes), 1, g.notes[-5:])
        # without its watch, test-contracts says so
        scripts, world = build(CARD_DOC)
        k = name_hash("sw_sk30")
        self.assertEqual(scripts[k].count("Event_RelativeTimer('foundry_EndTick'"), 1)
        scripts[k] = scripts[k].replace("Event_RelativeTimer('foundry_EndTick'", "local x = ('foundry_EndTick'")
        scripts[k] = scripts[k].replace("local x = ('foundry_EndTick', 'b', iFoundryEndWait)", "")
        self.assertIn("paused as its completion screen was asked for: the screen never came and the contract never ended",
                      ct.test_contract("sw_sk30", scripts, with_markers(scripts, world), retail(scripts), {}).problems)

    def test_two_cards_one_after_the_other(self):
        doc = {"objectives": [dict(CARD_DOC["objectives"][0], targets=["doc", "tank1"])]}
        g, mg = self.game(doc)
        self.assertIsNone(ct.play(g))
        self.assertEqual(ct._card_problems(g, mg), [])
        self.assertEqual([n for n, _ in self.order(g)], ["Desktop_BeginVerify", "Player_AdjustMoney"] * 2
                         + ["Desktop_BeginWinSequence", "Player_AdjustMoney"])

    def up(self, **kw):
        g, mg = self.game(**kw)
        g.kill("doc")
        g.verified.add("doc")
        g.advance(1.0)
        self.assertEqual(self.order(g), [("Desktop_BeginVerify", "clubs2")])
        return g, mg

    def test_cancelled_or_failed_while_it_is_up_pays_once(self):
        # cancelled: mission.lua calls pre_MissionFailure, then the lose screen
        g, mg = self.up()
        g.invoke(g.mission, "pre_MissionFailure")
        g.invoke(g.mission, "mission_MissionFailure")
        g.advance(20.0)
        self.assertEqual(self.order(g), [("Desktop_BeginVerify", "clubs2"), ("Player_AdjustMoney", 25000.0),
                                         ("Desktop_BeginLoseSequence", None)])
        # with more to do yet, a fail condition
        doc = dict(CARD_DOC, objectives=CARD_DOC["objectives"] + [{"type": "goto", "text": "Go", "zone": "lz"}])
        g, mg = self.up(doc=doc)
        g.invoke(g.mission, "foundry_Fail", "x")
        g.advance(20.0)
        self.assertEqual(self.order(g), [("Desktop_BeginVerify", "clubs2"), ("Player_AdjustMoney", 25000.0),
                                         ("Desktop_BeginLoseSequence", None)])

    def test_nothing_fails_it_while_the_end_waits(self):
        g, mg = self.up()
        g.invoke(g.mission, "foundry_Fail", "x")
        g.invoke(g.mission, "custom_FactionAttitudeChange")
        g.advance(20.0)
        self.assertIn("post_MissionComplete", g.flags)
        self.assertNotIn("lose", g.flags)
        # the player killed: it completes at once, paid
        g, mg = self.up()
        g.invoke(g.mission, "custom_HeroKilled")
        self.assertEqual(self.order(g)[:3], [("Desktop_BeginVerify", "clubs2"), ("Player_AdjustMoney", 25000.0),
                                             ("Desktop_BeginWinSequence", None)])
        g.advance(20.0)
        self.assertEqual(sum(n == "Desktop_BeginWinSequence" for n, _ in self.order(g)), 1)
        self.assertIn("post_MissionComplete", g.flags)


if __name__ == "__main__":
    unittest.main()


class MissingScriptTests(unittest.TestCase):
    """0.547: a contract foundry_contracts lists with no script is a problem
    (Ace's sw_allies24: its deliver with "vehicles" was taken for a draft, so
    the build wrote no script and test-contracts said "all contracts ok")."""

    def run_on(self, scripts, only=None):
        with unittest.mock.patch.object(ct, "built_scripts", return_value=scripts), \
                unittest.mock.patch.object(ct, "retail_names", return_value={}), \
                unittest.mock.patch.object(ct.BuildWorld, "read", return_value=None):
            return ct.run("out", only=only)

    def test_a_listed_contract_with_no_script_is_bad(self):
        rows = "{ id = 'sw_allies24', map = 'gaza', faction = 'allies', number = 24 },\n"
        bad, lines = self.run_on({name_hash("foundry_contracts"): rows})
        self.assertEqual(bad, 1)
        self.assertIn("BAD sw_allies24: 1 problem(s)", lines)
        self.assertTrue(any("wrote no script" in l for l in lines))

    def test_a_listed_contract_with_its_own_script_is_noted(self):
        rows = "{ id = 'sw_allies24', map = 'gaza', faction = 'allies', number = 24 },\n"
        bad, lines = self.run_on({name_hash("foundry_contracts"): rows, name_hash("sw_allies24"): "-- mine\n"})
        self.assertEqual(bad, 0)
        self.assertTrue(any("the mod's own" in l for l in lines))

    def test_only_matching_nothing_is_bad(self):
        bad, lines = self.run_on({}, only=["sw_allies99"])
        self.assertEqual(bad, 1)
        self.assertTrue(lines[-1].startswith("BAD no contract matches sw_allies99"))


class DraftTests(unittest.TestCase):
    def test_deliver_with_vehicles_is_finished(self):
        from mercfoundry.modbuild import mission_drafts
        doc = {"objectives": [{"type": "deliver", "vehicles": ["a", "b"], "need": 1, "zone": "z"}]}
        self.assertEqual(mission_drafts(doc), [])
        self.assertEqual(mission_drafts({"objectives": [{"type": "deliver", "zone": "z"}]}), ["objective 1"])


class ResultsCacheTests(unittest.TestCase):
    """0.568: test-contracts keeps each contract's last pass, keyed on what its
    run reads, and plays again only what changed; a failure is never kept."""

    def setUp(self):
        import tempfile
        self.tmp = tempfile.TemporaryDirectory()
        self.scripts, self.world = build()

    def tearDown(self):
        self.tmp.cleanup()

    def run_on(self, **kw):
        names = retail(self.scripts)
        with unittest.mock.patch.object(ct, "built_scripts", return_value=self.scripts), \
                unittest.mock.patch.object(ct, "retail_names", return_value=names), \
                unittest.mock.patch.object(ct.BuildWorld, "read", return_value=self.world):
            return ct.run("out", use_cache=True, cache_dir=self.tmp.name, jobs=1, **kw)

    def test_a_pass_is_reused_and_a_failure_never_is(self):
        bad, lines = self.run_on()
        self.assertEqual(bad, 0, lines)
        self.assertIn("(cache: 0 of 1 contract(s)", lines[-1])
        bad, lines2 = self.run_on()                       # nothing changed: reported from the cache
        self.assertEqual(bad, 0)
        self.assertIn("(cache: 1 of 1 contract(s)", lines2[-1])
        self.assertEqual(lines[:-1], lines2[:-1])
        self.world.actors.discard("doc")                  # broken: a name the contract needs is gone
        for _ in range(2):                                # played each time, never cached
            bad, lines3 = self.run_on()
            self.assertEqual(bad, 1, lines3)
            self.assertTrue(lines3[0].startswith("BAD sw_sk30"), lines3)
            self.assertIn("(cache: 0 of 1 contract(s)", lines3[-1])
        self.world.actors.add("doc")                      # back as it was: its pass is still known
        bad, lines4 = self.run_on()
        self.assertEqual(bad, 0)
        self.assertIn("(cache: 1 of 1 contract(s)", lines4[-1])

    def test_a_script_change_plays_it_again(self):
        self.run_on()
        k = name_hash("sw_sk30")
        self.scripts[k] = self.scripts[k] + "\n-- edited\n"
        bad, lines = self.run_on()
        self.assertEqual(bad, 0)
        self.assertIn("(cache: 0 of 1 contract(s)", lines[-1])

    def test_another_contracts_mission_script_doesnt_count_but_shared_ones_do(self):
        names = {"sw_sk30", "sw_sk31"}
        key = lambda: ct.contract_key("sw_sk30", self.scripts, self.world, {}, retail(self.scripts), names, ())
        k0 = key()
        self.scripts[name_hash("sw_sk31")] = "-- another contract's own\n"
        self.assertEqual(key(), k0)
        self.scripts[name_hash("util_banter")] += "\n-- shared\n"
        self.assertNotEqual(key(), k0)

    def test_verbose_and_no_cache_play_everything(self):
        self.run_on()
        names = retail(self.scripts)
        with unittest.mock.patch.object(ct, "built_scripts", return_value=self.scripts), \
                unittest.mock.patch.object(ct, "retail_names", return_value=names), \
                unittest.mock.patch.object(ct.BuildWorld, "read", return_value=self.world):
            bad, lines = ct.run("out", use_cache=False, cache_dir=self.tmp.name)
        self.assertFalse(any(l.startswith("(cache:") for l in lines))
