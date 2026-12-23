"""A contract's "ending" (0.624): the flight, the card and the credits."""
import unittest

from mercfoundry import ending, luacheck, luarun, missions

DOC = {"title": "The Last One", "map": "newmap", "contact": {"interior": "allies", "briefing": ["Go."]},
       "return_to": "allies",
       "ending": {"helicopter": "template_heli", "pilot": "template_pilot", "path": [[0, 50, 0], [900, 60, 0]],
                  "hour": 17, "load": 2,
                  "shots": [{"seconds": 6, "offset": [[-30, 5, 0], [-200, 60, 0]], "fade": True},
                            {"seconds": 4, "at": [10, 0, 20], "look": [[1, 2, 3], [4, 5, 6]], "ease": False}],
                  "card": {"text": ["It's over.", "Caf\u00e9"], "seconds": 5}}}


class Engine:
    """The timers, and what the ending asks the game for."""

    def __init__(self, heli=True, own_pilot=False, plugin=True):
        self.now, self.timers, self.calls, self.camera, self.notes = 0.0, [], [], [], []
        self.aboard, self.heli = False, heli
        c, _ = missions.contract("sw_allies23", DOC, "t", "d")
        self.lua = missions.contracts_script([c])
        it = self.it = luarun.Interpreter()
        g = it.globals

        def note(name, result=()):
            def f(*a):
                self.calls.append((name,) + a)
                return list(result)
            return f

        def rider(v=None, who=None, seat=None, *_):
            self.calls.append(("rider", who, seat))
            self.aboard = self.aboard or who == "player0"
            return []

        for n in ("Player_DisableControl", "Actor_SetInvincible", "Cinematic_FadeOut", "Cinematic_FadeIn",
                  "Utility_ReadLevelFile", "Video_LetterboxEffect", "Audio_StopMusic", "Actor_SetPosition",
                  "Utility_SetSporeAllowHibernation", "Ai_CommandClearAll", "Ai_CommandQueue", "Actor_Remove",
                  "Camera_DetachFromActor", "Camera_SetMode", "Utility_PlayMovie", "Cinematic_SignalStart",
                  "Utility_LoadUtilityScript", "Camera_SetInterestPosition"):
            g[n] = note(n)
        g["Event_RelativeTimer"] = lambda f, m, t, *a: self.timers.append((self.now + t, len(self.calls), f)) or [1]
        g["Utility_GetActorsVehicle"] = lambda *a: ["heli"] if self.aboard else [None]
        g["Utility_GetTerrainHeightAtXZ"] = lambda *a: [3.0]
        g["Utility_DoesActorExist"] = lambda a=None, *_: [self.heli]
        g["Actor_GetPosition"] = lambda *a: [self.now * 10, 50.0, 0.0]
        g["Actor_IsDormant"] = lambda *a: [self.now < 8]             # it wakes a moment later
        g["ActorVehicle_GetRiderList"] = lambda *a: [luarun.LuaTable({1: "own"} if own_pilot else {})]
        g["ActorVehicle_ReceiveRider"] = rider
        g["Camera_SetPosition"] = lambda *a: self.camera.append((self.now,) + a) or []
        if plugin:
            g["Foundry_Seconds"] = lambda *a: [self.now]
            g["Foundry_Card"] = note("Foundry_Card", (True,))
            g["Foundry_HudHide"] = note("Foundry_HudHide", (True, "hidden"))
            g["Foundry_SetHour"] = note("Foundry_SetHour")
            g["Foundry_HoldHour"] = note("Foundry_HoldHour")
            g["Foundry_Log"] = lambda t, *a: self.notes.append(t) or []
        it.run(self.lua, "contracts")
        it.run("tFoundryEnding = tFoundryContracts[1].ending foundry_EndingStart()", "start")

    def play(self, seconds):
        while self.timers and min(self.timers)[0] <= seconds:
            t = min(self.timers)
            self.timers.remove(t)
            # a timer comes on the next frame
            self.now = max(self.now + 1 / 60, t[0])
            self.it.call(t[2])

    def names(self, name):
        return [c for c in self.calls if c[0] == name]


class EndingTests(unittest.TestCase):
    def test_the_contract_ends_in_it(self):
        c, _ = missions.contract("sw_allies23", DOC, "t", "d")
        plain, _ = missions.contract("sw_allies22", dict(DOC, ending=None), "t", "d")
        lua = missions.contracts_script([c, plain])
        self.assertEqual(luacheck.check(lua), [])
        self.assertIn("c.ending then tFoundryEnding = c.ending bFoundryReturning = 1 "
                      "Event_RelativeTimer('foundry_EndingStart', 'b', 5.0)", lua)
        self.assertNotIn("function foundry_EndingStart", missions.contracts_script([plain]))
        self.assertNotIn("math.", ending.SCRIPT)

    def test_it_plays_through(self):
        e = Engine()
        e.play(200)
        self.assertEqual(e.names("Utility_PlayMovie"), [("Utility_PlayMovie", "foundry_credits")])     # once
        self.assertEqual(e.names("Foundry_Card"), [("Foundry_Card", "It's over.\nCaf\u00e9", 5.0)])
        self.assertEqual(e.names("rider"), [("rider", "foundry_ending_heli_pilot", "DRIVER"),
                                            ("rider", "player0", "PASSENGER")])
        self.assertIn(("Ai_CommandQueue", "foundry_ending_heli", "PathMove", "foundry_ending_path", 0.4, "oneway",
                       "closestnode", "hiPri"), e.calls)
        self.assertEqual([c[1] for c in e.names("Video_LetterboxEffect")], [True, False])
        # the camera: from the helicopter, eased; then the fixed spot, over the ground
        t, x, y, z = e.camera[0]
        self.assertAlmostEqual(x, t * 10 - 30, 3)
        self.assertAlmostEqual(y, 55, 3)
        last = [c for c in e.camera if c[2] > 5][-1]
        self.assertAlmostEqual(last[1], last[0] * 10 - 200, 0)
        self.assertEqual(e.camera[-1][1:], (10.0, 5.0, 20.0))
        self.assertAlmostEqual(e.camera[-1][0] - e.camera[0][0], 10, 0)              # both shots' seconds
        self.assertGreater(len(e.camera), 500)                                       # each frame

    def test_its_own_pilot(self):
        e = Engine(own_pilot=True)
        e.play(200)
        self.assertEqual(e.names("rider"), [("rider", "player0", "PASSENGER")])
        self.assertEqual(e.names("Actor_Remove"), [("Actor_Remove", "foundry_ending_heli_pilot")])

    def test_no_helicopter_no_plugin(self):
        for kw in ({"heli": False}, {"plugin": False}, {"heli": False, "plugin": False}):
            e = Engine(**kw)
            e.play(200)
            self.assertEqual(len(e.names("Utility_PlayMovie")), 1, kw)
            self.assertTrue(e.camera)

    def test_a_step_that_stops(self):
        e = Engine()
        e.timers = [t for t in e.timers if t[2] == "foundry_EndingGuard"]
        e.play(200)
        self.assertEqual(len(e.names("Utility_PlayMovie")), 1)
        self.assertTrue(any("NOT finished in time" in n for n in e.notes))

    def test_wrong_ones(self):
        ok = DOC["ending"]
        for bad in (dict(ok, path=[[0, 1, 2]]), dict(ok, shots=[]), dict(ok, helicopter=None), dict(ok, speed=0),
                    dict(ok, extra=1), dict(ok, card={"text": ["\u05e9"]}), dict(ok, card={"text": ["x" * 901]}),
                    dict(ok, shots=[{"seconds": 5}]), dict(ok, shots=[{"offset": [0, 0, 0]}]),
                    dict(ok, shots=[{"at": [1, 2, 3], "look": "north"}]),
                    dict(ok, shots=[{"at": [1, 2, 3], "offset": [1, 2, 3]}])):
            with self.assertRaises(ValueError):
                ending.parse(bad)
        self.assertIsNone(ending.parse(None))

    def test_the_layer(self):
        name, doc = ending.layer("sw_allies23", ending.parse(DOC["ending"]), "newmap")
        self.assertEqual((name, doc["map"]), ("sw_allies23_ending", "NEWMAP"))
        self.assertEqual([o["name"] for o in doc["objects"]], [ending.HELI, ending.HELI + "_pilot"])
        self.assertAlmostEqual(doc["objects"][0]["yaw"], 90)          # along the path


if __name__ == "__main__":
    unittest.main()
