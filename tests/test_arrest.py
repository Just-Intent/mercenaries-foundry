"""Foundry_Arrest and Foundry_Grieve (0.618), run in the Lua interpreter
against a small stand-in for the engine: who is where, who is dead, who rides."""

import unittest

from mercfoundry import arrest, luacheck
from mercfoundry.luarun import Interpreter


class World:
    def __init__(self):
        self.lua = lua = Interpreter()
        self.t = 0.0
        self.pos = {"player0": (90.0, 0.0), "s1": (40.0, 0.0), "s2": (40.0, 0.0), "man": (0.0, 0.0),
                    "wife": (2.0, 2.0), "humvee": (40.0, 0.0)}
        self.ride = {"s1": "humvee", "s2": "humvee"}
        self.dead, self.subdued, self.awake, self.invincible = set(), set(), set(), set()
        self.log, self.timers, self.orders, self.acts, self.removed, self.sounds = [], [], [], [], [], []
        self.goal = {}
        self.letters, self.taken = [], ()
        self.seen = False
        self.stuck = set()          # soldiers who never move or board
        g = lua.globals
        ids = {}

        def order(a, what, *rest):
            self.orders.append((a, what) + rest)
            if a in self.stuck:
                return (1.0,)
            if what == "Exit":
                self.ride.pop(a, None)
                self.pos[a] = self.pos["humvee"]
            elif what == "MoveToActor":
                self.goal[a] = rest[0]
            elif what == "Operate" and self.close(a, rest[0], 60):
                self.ride[a] = rest[0]
            return (1.0,)

        def strike(a, v):
            self.acts.append((round(self.t, 2), "strike", a))
            return (True, "swung")

        def subdue(a, stun=None):
            self.acts.append((round(self.t, 2), "stun" if stun else "subdue", a))
            if not stun:
                self.subdued.add(a)
            return (True, "ok")

        def seat(v, a, letter=None):
            self.letters.append(letter)
            if letter in self.taken:
                return (False, "that seat is taken")
            if a not in self.subdued:
                return (False, "not subdued")
            self.acts.append((round(self.t, 2), "seat", a))
            self.ride[a] = v
            return (True, "seated in the prisoner seat (seat 3)")

        g.update({
            "Foundry_Log": lambda s: self.log.append(s) or (),
            "Foundry_Strike": strike, "Foundry_Subdue": subdue, "Foundry_SeatCaptive": seat,
            "Foundry_Sees": lambda a, b: (5.0,) if self.seen else (None, "behind"),
            "Foundry_RemoveUnseen": lambda a, *_: self.removed.append(a) or (True,),
            "Actor_GetPosition": lambda a: (self.pos[a][0], 0.0, self.pos[a][1]) if a in self.pos else (),
            "Actor_IsAlive": lambda a: (a not in self.dead,),
            "Actor_IsDormant": lambda a: (False,),
            "Actor_SetInvincible": lambda a, on: ((self.invincible.add if on else self.invincible.discard)(a), ())[1],
            "ActorVehicle_ReceiveRider": lambda v, a, s: (self.ride.__setitem__(a, v), ())[1],
            "Audio_PlaySound": lambda c, a=None: self.sounds.append((self.t, c, a)) or (1.0,),
            "Utility_DoesActorExist": lambda a: (a in self.pos,),
            "Utility_GetActorAsInt": lambda a: (float(ids.setdefault(a, len(ids) + 1)),),
            "Utility_GetActorsVehicle": lambda a: (self.ride.get(a, a),),
            "Utility_SetSporeAllowHibernation": lambda a, on: (self.awake.add(a), ())[1],
            "Ai_Command": order, "Ai_CommandQueue": order, "Ai_CommandDefault": order,
            "Ai_CommandClearAll": lambda a: (),
            "Event_RelativeTimer": lambda f, m, s: self.timers.append((self.t + s, f)) or (1.0,),
        })
        lua.run(arrest.LUA, "arrest")

    def close(self, a, b, d2):
        return sum((p - q) ** 2 for p, q in zip(self.pos[a], self.pos[b])) <= d2

    def run(self, secs):
        end = self.t + secs
        while self.t < end:
            self.t += 0.25
            for a, to in list(self.goal.items()):       # 2.4 m/s, to 1.2 m
                (x, z), (tx, tz) = self.pos[a], self.pos[to]
                d = ((tx - x) ** 2 + (tz - z) ** 2) ** 0.5
                if d > 1.2:
                    k = min(0.6, d - 1.2) / d
                    self.pos[a] = (x + (tx - x) * k, z + (tz - z) * k)
            due = [x for x in self.timers if x[0] <= self.t]
            self.timers = [x for x in self.timers if x[0] > self.t]
            for _, f in due:
                self.lua.call(f)

    def start(self, extra=""):
        self.lua.run("result = nil\nfunction Over(r) result = r end\nok, why = Foundry_Arrest('s1', 's2', 'man', 'humvee', "
                     "{ path = 'way_out', wife = 'wife', cue = 'civ.cry', name = 'one', done = Over" + extra + " })", "event")

    def result(self):
        return self.lua.globals.get("result")


class ArrestTests(unittest.TestCase):
    def test_the_whole_arrest(self):
        w = World()
        w.start()
        self.assertTrue(w.lua.globals["ok"])
        self.assertIn("man", w.invincible)
        w.run(5)
        self.assertEqual(w.acts, [])                     # waits for the vehicle
        w.pos["humvee"] = (10.0, 0.0)
        w.run(40)
        self.assertEqual(w.result(), "done", w.log)
        kinds = [a[1:] for a in w.acts]
        self.assertEqual([k[0] for k in kinds], ["strike", "stun", "strike", "stun", "subdue", "seat"])
        self.assertEqual({kinds[0][1], kinds[2][1]}, {"s1", "s2"})      # each of them once
        times = [a[0] for a in w.acts]
        self.assertAlmostEqual(times[1] - times[0], 0.5)
        self.assertGreaterEqual(times[5] - times[4], 3)
        self.assertEqual(w.ride, {"s1": "humvee", "s2": "humvee", "man": "humvee"})
        self.assertNotIn("man", w.invincible)
        self.assertEqual([o for o in w.orders if o[1] == "PathMove"],
                         [("humvee", "PathMove", "way_out", 0.6, "oneway", "closestnode", "hiPri")])
        self.assertEqual(set(w.removed), {"s1", "s2", "man", "humvee"})
        steps = [l.split(": ")[1] for l in w.log if l.startswith("arrest one: ") and "strike " not in l]
        self.assertEqual(steps, ["coming", "stopping", "out", "walk", "strike", "down", "load", "board", "away", "over"])

    def test_the_wife_stays_and_cries_near_the_player_only(self):
        w = World()
        w.start()
        w.pos["humvee"] = (10.0, 0.0)
        w.run(40)
        self.assertIn(("wife", "Wait", 600.0, "crouched", "medPri"), w.orders)
        self.assertEqual(w.sounds, [])                   # the player is 90 m off
        w.pos["player0"] = (30.0, 0.0)
        w.run(20)
        self.assertIn(len(w.sounds), (4, 5))
        self.assertEqual(w.sounds[0][1:], ("civ.cry", "wife"))
        w.lua.run("Foundry_Grieve('wife', false)", "event")
        n = len(w.sounds)
        w.run(20)
        self.assertEqual(len(w.sounds), n)
        self.assertEqual(w.timers, [])

    def test_seen_he_waits_for_the_seat_six_seconds(self):
        w = World()
        w.seen = True
        w.start()
        w.pos["humvee"] = (10.0, 0.0)
        w.run(45)
        t = {a[1]: a[0] for a in w.acts}
        self.assertGreaterEqual(t["seat"] - t["subdue"], 9)
        self.assertTrue(any("in the player's sight" in l for l in w.log))

    def test_the_seat_asked_for_or_another(self):
        for taken, asked in (((), ["C"]), (("C",), ["C", None])):
            w = World()
            w.taken = taken
            w.start(", seat = 'C'")
            w.pos["humvee"] = (10.0, 0.0)
            w.run(45)
            self.assertEqual((w.result(), w.letters), ("done", asked))

    def test_one_soldier_dead_the_other_goes_on(self):
        w = World()
        w.start()
        w.dead.add("s2")
        w.pos["humvee"] = (10.0, 0.0)
        w.run(45)
        self.assertEqual(w.result(), "done", w.log)
        self.assertEqual([a[2] for a in w.acts if a[1] == "strike"], ["s1", "s1"])

    def test_what_ends_it_early(self):
        for who, text in (("man", "the victim is dead"), ("humvee", "the vehicle is destroyed")):
            w = World()
            w.start()
            w.pos["humvee"] = (10.0, 0.0)
            w.run(4)
            w.dead.add(who)
            w.run(2)
            self.assertTrue(w.result().startswith(text), w.result())
            self.assertEqual(w.timers, [])
            self.assertNotIn("man", w.invincible - w.dead)
        w = World()
        w.start()
        w.run(100)
        self.assertIn("never came near", w.result())
        w = World()
        w.stuck = {"s1", "s2"}
        w.start()
        w.pos["humvee"] = (10.0, 0.0)
        w.run(30)
        self.assertIn("nobody got out", w.result())

    def test_refused(self):
        w = World()
        w.dead.add("man")
        w.start()
        self.assertEqual((w.lua.globals["ok"], w.lua.globals["why"]), (False, "no living victim"))
        w = World()
        del w.lua.globals["Foundry_Strike"]
        w.start()
        self.assertIn("older than 0.618", w.lua.globals["why"])

    def test_two_at_once(self):
        w = World()
        for a, b in (("t1", "s1"), ("t2", "s2"), ("boy", "man"), ("car", "humvee")):
            w.pos[a] = w.pos[b]
        w.pos["car"] = w.pos["t1"] = w.pos["t2"] = (10.0, 0.0)
        w.start()
        w.lua.run("Foundry_Arrest('t1', 't2', 'boy', 'car')", "event")
        w.pos["humvee"] = (10.0, 0.0)
        w.run(40)
        self.assertEqual(sum("over: done" in l for l in w.log), 2)

    def test_the_build_adds_it_where_its_used(self):
        self.assertFalse(arrest.uses("-- Foundry_Arrest one day\nfunction a() end"))
        self.assertTrue(arrest.uses("function a() Foundry_Arrest('a', 'b', 'c', 'd') end"))
        src = arrest.with_helper("function a() Foundry_Grieve('w') end\n")
        self.assertFalse(arrest.uses(src))               # once only
        self.assertIn("function Foundry_Grieve(", src)
        known = {"Actor_GetPosition", "Actor_IsAlive", "Actor_IsDormant", "Actor_SetInvincible", "Audio_PlaySound",
                 "ActorVehicle_ReceiveRider", "Utility_DoesActorExist", "Utility_GetActorAsInt", "Utility_GetActorsVehicle",
                 "Utility_SetSporeAllowHibernation", "Ai_Command", "Ai_CommandQueue", "Ai_CommandDefault", "Ai_CommandClearAll",
                 "Event_RelativeTimer", "table.insert", "table.getn", "ipairs", "pairs", "tostring"}
        self.assertEqual(luacheck.unknown(src, known), [])
        self.assertNotIn("math.", src)


if __name__ == "__main__":
    unittest.main()
