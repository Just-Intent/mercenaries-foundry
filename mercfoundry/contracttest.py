"""Contract tests (0.426): every contract a build has, played through
against a stand-in for the game, so a contract that won't run shows up
before a playtest (`mod test-contracts <build>`).

Each contract is started as the game starts it: free roam on its map (the
map's master script and foundry_contracts), the giver's yes
(foundry_Start_<id>), the level loaded again, the master script running the
contract's script in a Lua state of its own (Utility_RunLuaScript), and the
game's own mission scripts (mission.lua, the objective verbs, hud.lua, the
banter queue) from the build's archives. The engine is a stand-in:

- the world: who exists (the build's layers: placed objects, squads'
  members), who is dead, subdued, captured, aboard, in which zone, near the
  player; Utility_DoesActorExist, Actor_IsAlive, Boundary_GetEnclosingBoundaries
  and the rest read it;
- events (Event_*): recorded with their callbacks; one whose condition holds
  is called back (an actor dead, in a zone, a passenger...); getting out, going
  away and leaving a zone count only as they happen;
- timers, the clock (Mission_GetTime), fades and the end screens (their
  callbacks), the banter queue's voice lines (done after 3 s);
- script values, money, the shop, mails (Mail_Post: the mail must be in
  emails.ini with its subject and body text), text (Utility_GetStringById:
  a key the build's text doesn't have is noted).

A game function nothing models is a stub that records its call; a stubbed
name the game doesn't have (no retail script calls it), or a function of a
game script the contract didn't load, is a problem, as are Lua errors and
event callbacks that don't exist.

Then each contract is driven to completion: each running objective is done
the way a player would (its zone entered, its targets killed, subdued, used,
boarded, brought in, its clock run down), the player visits every zone and
comes near every squad a moment waits on. It must reach post_MissionComplete
with the payout, the follow-up mail, the mails taken back, the actors
removed and the shop unlocks, and every radio line, wave and order must have
come. Then each fail condition is tried on a run of its own: once it's armed,
it happens (the protected one dies, the clock runs out, the player leaves the
zone...) and the contract must fail.

Names are checked against the build: every actor, zone, path or point set
and layer a contract's tables name must be in the build's layers.

The stand-in doesn't model the engine: AI, physics, whether a squad really
follows or a helicopter lands; those still need the game.
"""

import re
from collections import Counter
from pathlib import Path

from . import luacheck
from .gamesim import Game, GAME_MAPS, built_scripts
from .hashing import name_hash
from .luarun import Handle, Interpreter, LuaError, LuaFunction, LuaTable, tostr, truthy

MISSION_RE = re.compile(r"^([a-z0-9]+)_(allies|china|mafia|sk)(\d+)$")
GENERATED = "written by mercfoundry from missions/"
# zone and nearness callbacks of a contract's moments (radio, waves, orders...):
# the player visits them all during a run
MOMENT_ZONES = ("foundry_RadioZone", "foundry_WaveZone", "foundry_OrderZone", "foundry_MusicZone",
                "foundry_WeatherZone", "foundry_RevealZone", "foundry_FailZone", "foundry_ActionZone")
VOICE_SECONDS = 3.0
# how long a player takes over an objective: done this long after it starts,
# so lines, waves and orders a few seconds after a moment ("delay") come first
PACE = 15.0
MAX_PASSES = 400


def _tbl(v):
    return v if isinstance(v, LuaTable) else None


def _items(t):
    """A Lua array's items."""
    t = _tbl(t)
    return [t.get(i) for i in range(1, t.getn() + 1)] if t else []


def _s(v):
    if isinstance(v, Handle):           # 0.520: an actor handle stands for its actor
        return v.name
    return None if v is None else tostr(v)


# 0.501: a placed object's objectType as the game's Actor_GetType (people are
# TYPE_VEHICLE_HUMAN_GENERAL): what the drive watch looks at
VEHICLE_TYPES = {"helicopter": "TYPE_VEHICLE_HELICOPTER_GENERAL", "tank": "TYPE_VEHICLE_TANK_GENERAL",
                 "airplane": "TYPE_VEHICLE_AIRPLANE_GENERAL", "jeep": "TYPE_VEHICLE_CAR_GENERAL",
                 "car": "TYPE_VEHICLE_CAR_GENERAL", "truck": "TYPE_VEHICLE_CAR_GENERAL",
                 "trucklarge": "TYPE_VEHICLE_CAR_GENERAL", "boat": "TYPE_VEHICLE_CAR_GENERAL",
                 "emplacedgun": "TYPE_VEHICLE_EMPLACED"}


class BuildWorld:
    """What a build's archives hold that a contract names: actors (placed
    objects and squads' members), zones, paths and point sets, layers; its
    text strings; mission.ini and emails.ini. Names are kept lower case."""

    def __init__(self):
        self.actors, self.zones, self.paths, self.layers, self.squads = set(), set(), set(), set(), set()
        self.strings = {}
        self.mission_ini = ""
        self.emails = {}            # mail id (lower) -> (subject key, body key)
        self.known = False          # the layers were read (else every name exists)
        self.vehicles = {}          # 0.501: name (lower) -> the game's Actor_GetType, from objectType
        self.crews = {}             # 0.518: name (lower) -> [(seat, template)]: its RiderOccupant_X, by RiderType_X
        self.types = {}             # 0.565: name (lower) -> objectType (lower), templates included
        self.obj_layer = {}         # 0.568: name (lower) -> its layer (lower)
        self.placed = {}            # 0.522: name (lower) -> (x, y, z) where it's placed
        self.patrols = {}           # 0.605: name (lower) -> the path it's placed with
        self.aitypes = {}           # 0.587: name (lower) -> its built aiType (lower), and its model

    @classmethod
    def read(cls, folder):
        from . import aidata, find, registry, world
        from .dsk import Archive
        w = cls()
        folder = Path(folder)
        arcs = [Archive(folder / n) for n in ("assets.dsk", "streamed.dsk", "locked.dsk") if (folder / n).exists()]
        for obj in find.objects(arcs):
            w.layers.add(obj["layer"].lower())
            if obj["name"]:
                w.obj_layer[obj["name"].lower()] = obj["layer"].lower()      # 0.568: for the results cache
                w.actors.add(obj["name"].lower())
                if obj.get("position"):
                    w.placed[obj["name"].lower()] = tuple(float(v) for v in obj["position"][:3])
                props = {str(k).lower(): str(v) for k, v in obj.get("properties") or []}
                if props.get("objecttype"):
                    w.types[obj["name"].lower()] = props["objecttype"].strip().lower()
                if props.get("aitype"):
                    w.aitypes[obj["name"].lower()] = (props["aitype"].strip().lower(), obj.get("model") or "")
                if props.get("path", "").strip().lower() not in ("", "none"):
                    w.patrols[obj["name"].lower()] = props["path"].strip()
                kind = VEHICLE_TYPES.get(props.get("objecttype", "").lower())
                if kind:
                    w.vehicles[obj["name"].lower()] = kind
                crew = _crew(props)
                if crew:
                    w.crews[obj["name"].lower()] = crew
        for arc in arcs:
            with arc.path.open("rb") as f:
                for r in arc.records:
                    kind = aidata.KINDS.get(r.kind)
                    if not kind:
                        continue
                    f.seek(r.offset)
                    try:
                        doc = aidata.to_json(f.read(r.size), kind)
                    except Exception:
                        continue
                    for tag, name, node in aidata.items(doc):
                        name = (name or "").lower()
                        if tag == "lrg_" or tag == "regn":
                            w.zones.add(name)
                        elif tag in ("path", "PSET"):
                            w.paths.add(name)
                        elif tag in ("SQD_", "enc_"):
                            w.squads.add(name)
                    for n in _member_names(doc):
                        w.actors.add(n.lower())
        w.known = bool(w.actors)
        eng = folder / "english.dsk"
        if eng.exists():
            from .modbuild import REGISTRY
            a = Archive(eng)
            for r in a.records:
                if r.kind != REGISTRY:
                    continue
                try:
                    for k, v in registry.Registry(a.read(r)).strings().items():
                        w.strings.setdefault(k.lower(), v)
                except Exception:
                    continue
        ini = folder / "DATAxbox" / "mission.ini"
        if ini.exists():
            w.mission_ini = ini.read_bytes().decode("latin-1")
        mails = folder / "DATAxbox" / "DATAPOD" / "emails.ini"
        if mails.exists():
            w.emails = _read_emails(mails.read_bytes().decode("latin-1"))
        return w


def _member_names(doc):
    """Names of the actors a layer's encounters spawn (squad members)."""
    out = []

    def walk(n, in_squad):
        if isinstance(n, dict):
            sq = in_squad or n.get("tag") == "SQD_" or "members" in n
            for k, v in n.items():
                if k in ("members", "member") and isinstance(v, list):
                    for m in v:
                        if isinstance(m, dict) and isinstance(m.get("name"), str) and m["name"]:
                            out.append(m["name"])
                walk(v, sq)
        elif isinstance(n, list):
            for v in n:
                walk(v, in_squad)
    walk(doc, False)
    return out


def _read_emails(text):
    out, cur = {}, None
    for line in text.splitlines():
        parts = line.split(None, 1)
        if not parts:
            continue
        key = parts[0].lower()
        val = parts[1].strip() if len(parts) > 1 else ""
        if key == "[mail]":
            cur = {}
        elif cur is not None and key == "id":
            cur["id"] = val
            out[val.lower()] = cur
        elif cur is not None and key in ("subject", "body"):
            cur[key] = val
    return {k: (v.get("subject"), v.get("body")) for k, v in out.items()}


# 0.565: retail's own callbacks named wrong (in the game too; not ours to fix):
# jeff.lua registers jeff_CostumeTentDestroyed for SW's costume tent, but
# defines jeff_costumeTentDestroyed. Seen once the sim had Utility_GetActor.
RETAIL_MISSING_CBS = {"jeff_CostumeTentDestroyed"}

# 0.562: calls that only read (allowed on a held filmer)
_READ_CALL = re.compile(r"_(Get|Is|Does|Has|Can)[A-Z]|^Utility_GetActorAsInt$|^Foundry_Log$|^Foundry_(Sees|PathFound|AiAlert|IsEngaging)$")


class _Interp(Interpreter):
    """The interpreter, with calls to globals nothing defines recorded."""

    def __init__(self, game, role):
        super().__init__()
        self.game, self.role = game, role

    def stub(self, name, args):
        self.game.stubbed_calls.setdefault(name, args)
        if self.game.exists_fn:
            self.game.check_gone(name, args)
        if name in ("Ai_CommandQueue", "Ai_Command"):
            self.game.ai_command(self, args)       # 0.475: the moves the world models
        if name == "Ai_CommandDefault" and len(args) >= 2:    # 0.576: each one's default order, last given
            self.game.ai_default[_s(args[0])] = _s(args[1])
        if self.game.FOLLOW_DRIVE:
            self.game.drive_order(name, args)
        if self.game.AIR_FLY:
            self.game.air_order(name, args)
        if self.game.GUARD_AI:
            self.game.guard_order(name, args)
        if name in ("Ai_CommandQueue", "Ai_Command"):   # 0.438: a command's handle (Event_AiCommandStatus waits on it); 0.590 Ai_Command too
            self.game.seq += 1
            self.game.cmd_time[self.game.seq] = self.game.time
            if self.game.RUN_PATHS:
                self.game.run_order(args, self.game.seq)
            return (self.game.seq,)
        if name == "Ai_CommandClearAll" and args and self.game.RUN_PATHS:
            self.game.runs.pop(_s(args[0]), None)

        return super().stub(name, args)


class ContractGame(Game):
    """gamesim.Game with the engine's world, events and Lua states for a
    contract run (a master script's state and the mission's)."""

    def __init__(self, scripts, world, retail_called, retail_defined):
        super().__init__(scripts)
        self.world = world
        self.ai_default = {}
        # 0.578: the drive model (FOLLOW_DRIVE)
        self.drive_default, self.drive_cmd, self.anchored, self.speeds, self.heading = {}, {}, {}, {}, {}
        self.wedged = set()         # 0.608: who met RUN_WEDGE's spot
        self.runs, self.run_drops, self.runs_stuck = {}, {}, []      # 0.602: the runner model (RUN_PATHS)
        self.drive_goal = {}        # 0.592: where each MoveToActor was aimed when given (DRIVE_SNAPSHOT)
        self.drive_nearest, self.drive_turned, self.drive_ring = {}, {}, {}
        # 0.580: the air model (AIR_FLY)
        self.air_cmd, self.air_vel, self.air_flown, self.air_close, self.air_low = {}, {}, {}, {}, {}
        self.retail_called, self.retail_defined = retail_called, retail_defined
        self.master = self.mission = None
        self.mission_name = None
        self.close_cb = None
        self.closing = False
        self.events = {}            # handle -> dict(kind, cb, args, lua, due)
        self.next_handle = 1
        self.seq = 0
        self.cmd_time = {}          # 0.591: a command handle -> when it was given
        self.ids = {}
        self.dead, self.subdued, self.captured, self.verified = set(), set(), set(), set()
        self.passengers, self.removed, self.spawned = set(), set(), set()
        self.not_loaded, self.spawned_from = set(), {}     # 0.579: Foundry_SpawnTemplate
        self.riding = {}            # 0.504: who rides in which named vehicle (ActorVehicle_GetRiderList)
        self.seats = {}             # 0.518: a rider's seat (driver, gunner; else passenger)
        self.gone_calls = set()     # 0.521: calls given a gone man's handle
        self.film_held = set()      # 0.562: held filming ("film: X held" to "film: X released")
        self.film_touches = set()   # calls other than reads that reached one held
        self.driven = set()         # 0.522: vehicles the sim drove to a MoveToActor target
        self.stood_by = {}          # 0.565: a civilian driver who got out, by his vehicle (name -> vehicle)
        self.crew_seats = {}        # 0.596: vehicle -> {the seats its crew comes in}
        self.asleep = set()         # 0.600, for tests: put to sleep (in the world, alive, not seated by anyone)
        self.kept_awake = set()     # 0.599: those not allowed to go to sleep
        self.facing = None          # 0.596, for tests: whether the player faces anyone (None: no one)
        self.crewed = set()         # 0.565: vehicles whose crew the sim knows (their template's or placement's)
        self.exists_fn = None
        for n in getattr(world, "crews", {}):    # 0.518: placed crewed vehicles have their crews aboard
            if not n.startswith("template_") and n in world.actors:
                self.seat_crew(n, n)
        self.zones = {}             # actor -> {zones it's in}
        self.near = set()           # actors the player is near
        self.positions = {}         # 0.475: actor -> (x, y, z), where a command took them
        self.near_player = set()    # 0.485: brought to the player (ESCORT_FAR)
        self.going_back = set()     # 0.506: walked escort targets heading back (ESCORT_WALK)
        self.detected = set()       # 0.438: factions that have detected the player
        self.pulses = []            # one-moment events: (kind, args) used, alarm...
        self.sky = {"hour": 9.0, "day": 1.0, "held": False, "decline": 0.0, "crowds": (1.0, 1.0)}     # 0.621
        self.result_rows = {}       # 0.617: Foundry_ResultLine's, text to value
        self.deaths = {}            # 0.617: Foundry_Deaths' answers by faction ("all" too), a test's to fill
        self.player_hits = []       # 0.493: actors the player hit, in order (Foundry_PlayerHit)
        self.held_captures = {}     # 0.608: passes a "subdued:" capture has waited
        self.with_problems = []     # 0.607: hold objectives whose clock ran without their "with" people
        self.alerts = {}            # 0.594: actor -> Foundry_AiTarget's answer (level, type, on the player, grudge, who)
        self.orders_of = {}         # 0.605 (GUARD_AI): actor -> [(command, target)], as the game queues them
        self.grudge_until = {}      # when the grudge Ai_AddEnemy gave it runs out
        self.sees = set()           # 0.494: actors that see the player (Foundry_Sees)
        self.squads = {}            # 0.517: "enc:squad" -> who's in it as it runs (Ai_SetSquad, Squad_GetAllActors)
        self.calls = []             # (name, args) of the calls the checks look at
        self.stubbed_calls = {}
        self.missing_text = set()
        self.missing_cbs = set()
        self.mission_data = {}
        self.flags = set()          # post_MissionComplete, lose, win...
        self.screen = None          # 0.603: the last verify/win/lose screen begun
        self.screens_cut = []       # verify screens another took over
        self.notes = []             # the contract's own log (foundry_Note via Foundry_Log)
        self.started = {}           # objective name -> when the driver first saw it running

    # ------------------------------------------------------------ Lua states
    def new_state(self, role):
        lua = _Interp(self, role)
        self._install(lua)
        self._install_engine(lua)
        return lua

    def load_level(self, m):
        while True:
            self._level(m)
            if not self.pending:
                return
            m, self.pending = self.pending, None

    def _level(self, m):
        m = m.lower()
        self.level = m
        self.log.append(f"[sim] level {m}")
        self.events = {h: e for h, e in self.events.items() if False}
        self.mission = None
        self.close_cb = None
        self.lua = self.master = self.new_state("master")
        self.scribble["SkipTo_Map"] = m
        if m in GAME_MAPS:
            for suit in ("clubs", "diamonds", "hearts", "spades"):
                self.scribble.setdefault("iCurrentIntel" + suit, "%f" % 0)
            self.load_player_data()
            if name_hash("foundry_layers") in self.scripts:
                self._run_in(self.master, "foundry_layers")
                self.invoke(self.master, "foundry_LoadMapLayers")
        else:
            self._run_in(self.master, m)
            self.invoke(self.master, "ScriptInit")

    def _run_in(self, lua, name):
        src = self.scripts.get(name_hash(name))
        if src is None:
            self.log.append(f"[sim] no script {name}")
            return False
        try:
            lua.run(src, name)
        except LuaError as e:
            self.errors.append(f"{name}: {e}")
            return False
        return True

    def invoke(self, lua, fn, *args):
        """Call a Lua function (by name or value) in a state, as the game calls
        a callback; Lua errors are noted. Then a level load or a script's
        close it asked for happens."""
        if lua is None:
            return
        f = fn
        if isinstance(fn, str):
            f = lua.globals.get(fn)
            if f is None:
                self.missing_cbs.add(f"{fn} ({lua.role})")
                return
        try:
            lua.steps = 0
            lua.call_value(f, list(args), 0)
        except LuaError as e:
            self.errors.append(f"{fn if isinstance(fn, str) else 'a callback'}: {e}")
        except RecursionError:
            self.errors.append(f"{fn if isinstance(fn, str) else 'a callback'}: calls itself without end")
        self.settle()

    def settle(self):
        if self.closing:
            self.closing = False
            self.mission = None
            self.events = {h: e for h, e in self.events.items() if e["lua"] is not None and e["lua"].role != "mission"}
            cb, self.close_cb = self.close_cb, None
            self.flags.add("closed")
            if cb:
                self.invoke(self.master, cb)
        if self.pending:
            m, self.pending = self.pending, None
            self.load_level(m)

    # ------------------------------------------------------------ the engine
    def _install_engine(self, lua):
        g = lua.globals
        G = self
        world = self.world

        def rec(name, *args):
            G.calls.append((name, args))

        def exists(a=None, *_):
            a = _s(a)
            if a is None:
                return (False,)
            low = a.lower()
            if a in G.removed:
                return (False,)
            if low == "player0" or a in G.spawned or not world.known:
                return (True,)
            return (low in world.actors,)

        def as_int(a=None, *_):
            a = _s(a)
            if a not in G.ids:
                G.ids[a] = float(len(G.ids) + 1)
            return (G.ids[a],)

        def zones_of(a=None, *_):
            return (LuaTable({i: z for i, z in enumerate(sorted(G.zones.get(_s(a), ())), 1)}),)

        def register(kind):
            def f(cb=None, mode=None, *args):
                h = float(G.next_handle)
                G.next_handle += 1
                G.events[h] = {"kind": kind, "cb": cb, "args": args, "lua": lua}
                if isinstance(cb, str) and lua.globals.get(cb) is None and cb not in RETAIL_MISSING_CBS:
                    G.missing_cbs.add(f"{cb} ({kind})")
                return (h,)
            return f

        def cancel(h=None, *_):
            G.events.pop(h, None)
            return (None,)

        def timer(cb=None, mode=None, secs=0, *_):
            h = float(G.next_handle)
            G.next_handle += 1
            G.seq += 1
            G.events[h] = {"kind": "timer", "cb": cb, "args": (), "lua": lua,
                           "due": G.time + float(secs or 0), "seq": G.seq}
            return (h,)

        def later(cb, secs, *args):
            if cb is None:
                return
            G.seq += 1
            G.events[float(G.next_handle)] = {"kind": "timer", "cb": cb, "args": args, "lua": lua,
                                              "due": G.time + secs, "seq": G.seq}
            G.next_handle += 1

        def fade_in(t=0, cb=None, *_):
            G.black = False
            later(cb, float(t or 0))
            return ()

        def fade_out(t=0, cb=None, *_):
            G.black = True
            later(cb, float(t or 0))
            return ()

        # 0.603: the game has one verify/win/lose screen with one callback: it
        # fades in for a few seconds before it shows, and another begun in that
        # time takes it over, the first's callback gone
        def screen(kind, what, cb, secs):
            old = G.screen
            if old and old["h"] in G.events and G.events[old["h"]] is old["e"]:
                G.events.pop(old["h"])
                if old["kind"] == "verify":
                    G.screens_cut.append(f"the verify screen of {old['what']} was cut off by the {kind} screen: "
                                         f"it never shows, and its callback never comes")
            h = float(G.next_handle)
            later(cb, secs)
            G.screen = {"kind": kind, "what": what, "h": h, "e": G.events.get(h)}

        def win(cb=None, *a):
            rec("Desktop_BeginWinSequence", cb)
            G.flags.add("win")
            if G.PAUSE_AT_END:          # 0.609: the pause menu took its place: no page, no callback
                return ()
            screen("win", "the contract", cb, 1.0)
            return ()

        def lose(no=None, yes=None, reason=None, *a):
            rec("Desktop_BeginLoseSequence", reason)
            G.flags.add("lose")
            if G.PAUSE_AT_END:
                return ()
            screen("lose", "the contract", no, 1.0)
            return ()

        def verify_screen(cb=None, suit=None, rank=None, state=None, final=None, *a):
            rec("Desktop_BeginVerify", f"{_s(suit)}{float(rank or 0):g}")
            if truthy(final):
                G.flags.add("win")          # (a face card mission's: the completion screen itself)
            if not G.VERIFY_LOST:
                screen("verify", f"{_s(suit)}{float(rank or 0):g}", cb, G.VERIFY_SECONDS)
            return ()

        def run_script(cb=None, name=None, *_):
            name = _s(name)
            G.mission_name = name
            G.mission = G.new_state("mission")
            G.close_cb = _s(cb)
            if not G._run_in(G.mission, name):
                return (False,)
            G._hook_mission(G.mission)
            G.invoke(G.mission, "ScriptInit")
            return (True,)

        def close(*_):
            if lua.role == "mission":
                G.closing = True
            return ()

        def read_data(*_):
            t = LuaTable(dict(G.mission_data))
            return (t,)

        def write_data(t=None, *_):
            if isinstance(t, LuaTable):
                for k, v in t.d.items():
                    G.mission_data[k] = v
                for k in ("fContractFee", "fBonusFee"):
                    v = t.get(k)
                    if v is not None:
                        G.mission_data[k] = v
            return ()

        def set_mission(asset=None, *_):
            G.mission_data = {"fContractFee": _contract_fee(world.mission_ini, _s(asset)), "fBonusFee": 0.0}
            return ()

        def string_by_id(k=None, *_):
            k = _s(k)
            if k is None:
                return ("",)
            v = world.strings.get(k.lower())
            if v is None:
                if world.strings:
                    G.missing_text.add(k)
                return ("",)
            return (v,)

        def mail_post(mid=None, *_):
            rec("Mail_Post", _s(mid))
            return ()

        def mail_delete(mid=None, *_):
            rec("Mail_Delete", _s(mid))
            return ()

        def adjust_money(v=0.0, *a):
            rec("Player_AdjustMoney", float(v or 0))
            G.money += float(v or 0)
            return ()

        def remove(a=None, *_):
            rec("Actor_Remove", _s(a))
            G.removed.add(_s(a))
            if G.HANDLES_EXIST:                  # 0.601: a removed rider's seat is free
                G.riding.pop(_s(a), None)
                G.seats.pop(_s(a), None)
            return ()

        def spawn(template=None, name=None, *a):
            if name is not None:
                G.spawned.add(_s(name))
                G.removed.discard(_s(name))
                if len(a) >= 3 and all(isinstance(v, (int, float)) for v in a[:3]):
                    G.positions[_s(name)] = (float(a[0]), float(a[1]), float(a[2]))   # 0.512: where it's made
                G.seat_crew(_s(name), _s(template))         # 0.518: made crewed, as its template says
            return ()

        def read_level(name=None, *_):
            rec("Utility_ReadLevelFile", _s(name))
            # 0.615: a wave's layer read before its moment (foundry_Wave marks
            # it loaded first): its people stand there from the start
            w = next((w for w in _items(_tbl(g.get("tFoundryWaves")) or LuaTable())
                      if isinstance(w, LuaTable) and _s(w.get("layer")).lower() == _s(name).lower()), None)
            if w is not None and not w.get("loaded"):
                p = f"wave layer {_s(name)} read before its moment (when {_s(w.get('when'))!r}): its people are there early"
                if p not in G.with_problems:
                    G.with_problems.append(p)
            return ()

        def unlock(t=None, *_):
            rec("Shop_UnlockItem", _s(t))
            G._unlock(_s(t), True)
            return ()

        def voice(sound=None, cb=None, who=None, *a):
            rec("Audio_PlayVoiceoverCB", *((_s(sound),) + ((_s(who),) if who is not None else ())))
            later(cb, VOICE_SECONDS)
            return (float(G.next_handle), VOICE_SECONDS)

        def question(title=None, text=None, yesno=None, yes=None, no=None, *_):
            later(yes, 0.5)
            return ()

        def flog(s=None, *_):
            G.log.append(tostr(s))
            if lua.role == "mission" or str(s).startswith("mission "):
                G.notes.append(tostr(s))
                m = re.search(r"(?:^|: )film: (\S+) (held|released)\b", tostr(s))
                if m:
                    (G.film_held.add if m.group(2) == "held" else G.film_held.discard)(m.group(1))
                m = re.search(r": (\S+) (?:at the post, filming|filming where he stands)", tostr(s))
                if m:
                    G.film_started(lua, m.group(1))
            return ()

        def vehicle_of(a=None, *_):
            a = _s(a)
            rides = _tbl(G.mission_globals().get("tFoundryRide")) if G.mission else None
            car = G.PLAYER_CAR if rides and rides.d else None
            if a == "player0" and car and not G.on_foot:
                return (car,)
            if a in G.riding:
                return (G.riding[a],)
            if a in G.passengers and car:
                return (car,)
            return (a,)

        engine = {
            # 0.600: true for any handle, as the game's (0x11B2A0)
            "Utility_DoesActorExist": lambda a=None, *_: (True,) if isinstance(a, Handle) and G.HANDLES_EXIST else exists(a),
            "Utility_GetActorAsInt": as_int,
            "Utility_GetActorGuidString": lambda a=None, *_: (_s(a),),
            # 0.565: an actor by name (foundry_PlayerVeh tells the player on foot by it)
            "Utility_GetActor": lambda a=None, *_: (_s(a),) if _s(a) == "player0" or exists(a)[0] else (),
            "Actor_IsAlive": lambda a=None, *_: (exists(a)[0] and _s(a) not in G.dead,),
            "Actor_IsSubdued": lambda a=None, *_: (_s(a) in G.subdued,),
            "Ai_IsPassenger": lambda a=None, *_: (_s(a) in G.passengers,),
            # 0.550: the stand-in player drives a car of their own while someone
            # rides with them (a "board" order with "vehicle": "player"); a
            # passenger sits in it; anyone else is on foot (the actor itself)
            "Utility_GetActorsVehicle": vehicle_of,
            # 0.518: one list, of the seats asked for (driver, gunner, passenger), as the game's
            # (before, three lists with everyone in the last: a drop's riders came out empty)
            "ActorVehicle_GetRiderList": lambda v=None, d=None, g=None, p=None, *_: (
                LuaTable({i: Handle(w) for i, w in enumerate(sorted(
                    w for w, x in G.riding.items() if x == _s(v)
                    and truthy({"driver": d, "gunner": g}.get(G.seats.get(w, "passenger"), p))), 1)}),),
            "Actor_GetHitPoints": lambda a=None, *_: (0.0 if _s(a) in G.dead else G.hp.get(_s(a), 100.0),),
            # 0.570: awake (retail's cower re-arms on waking); no weapon unless given one
            "Actor_IsDormant": lambda a=None, *_: (_s(a) in G.asleep,),
            "Actor_GetPrimaryEquipedItem": lambda a=None, *_: (G.weapons.get(_s(a)),),
            "Actor_GetMaxHitPoints": lambda *_: (100.0,),
            "Actor_IsDetectedByFaction": lambda a=None, f=None, *_: (_s(f) in G.detected,),
            "Boundary_GetEnclosingBoundaries": zones_of,
            # 0.504: the marker calls the contract wraps to log them (they exist in the game)
            "Objective_SetTargetActor": lambda *a: rec("Objective_SetTargetActor", *a) or (),
            "Objective_SetTargetVector": lambda *a: rec("Objective_SetTargetVector", *a) or (),
            "Objective_RemoveTarget": lambda *a: rec("Objective_RemoveTarget", *a) or (),
            "Objective_Remove": lambda *a: rec("Objective_Remove", *a) or (),
            "Event_CancelEvent": cancel, "Event_RelativeTimer": timer,
            "Cinematic_FadeIn": fade_in, "Cinematic_FadeOut": fade_out,
            "Desktop_BeginWinSequence": win, "Desktop_BeginLoseSequence": lose,
            "Desktop_BeginVerify": verify_screen,
            "Utility_RunLuaScript": run_script, "Utility_CloseThisScript": close,
            "Utility_ReadMissionData": read_data, "Utility_WriteMissionData": write_data,
            "Utility_SetCurrentMissionData": set_mission,
            "Utility_GetStringById": string_by_id,
            "Mail_Post": mail_post, "Mail_Delete": mail_delete,
            "Player_AdjustMoney": adjust_money,
            "Actor_Remove": remove, "Mission_Spawn": spawn,
            # 0.508: a drive-in's point on its path (no point when DRIVE_IN_NO_POINT)
            # 0.509: people near the player (a guarded zone's); their faction
            "Utility_GetActorsInRange": lambda ty=None, *_: (LuaTable({i: w for i, w in enumerate(sorted(
                (G.near_people if _s(ty) == "TYPE_VEHICLE_HUMAN_GENERAL" else ()) +
                tuple(sorted(G.stood_by)) * (_s(ty) in ("TYPE_VEHICLE_HUMAN_GENERAL", "TYPE_VEHICLE_HUMAN_CIVILIAN"))), 1)}),)
                if (_s(ty) == "TYPE_VEHICLE_HUMAN_GENERAL" and G.near_people) or (G.stood_by and _s(ty) in (
                    "TYPE_VEHICLE_HUMAN_GENERAL", "TYPE_VEHICLE_HUMAN_CIVILIAN")) else (),
            # 0.565: seated at once, in the seat asked for
            # 0.596: as the game's (0x117830): 'PASSENGER' is the free seat with the highest
            # priority (the gunner's, if it has one), any other word the driver's
            "ActorVehicle_ReceiveRider": lambda v=None, a=None, seat=None, *_: (G.receive(_s(a), _s(v), _s(seat)), ())[1],
            "Ai_GetFaction": lambda a=None, *_: (G.factions.get(_s(a), "civ"),),
            "Utility_GetDistantSpawnPointOnPath": lambda path=None, x=0.0, y=0.0, z=0.0, d=0.0, *_: (
                () if G.DRIVE_IN_NO_POINT else (True, float(x) + float(d), float(y), float(z), 90.0)),
            "Actor_GetPosition": lambda a=None, *_: () if _s(a) in G.removed else G.where(_s(a)),
            # 0.507: put somewhere (a reporter on his post)
            "Actor_SetPosition": lambda a=None, x=0.0, y=0.0, z=0.0, *_: (G.positions.__setitem__(_s(a), (float(x), float(y), float(z))), ())[1],
            # 0.578: the drive model's speed (0 without it, as before)
            "Actor_GetVelocity": lambda a=None, *_: (G.speeds.get(_s(a), 0.0),),
            "Utility_GetDistanceBetweenActors": lambda a=None, b=None, *_: (
                (G.distance(_s(a), _s(b)),) if G.ESCORT_WALK else
                # 0.522: a vehicle the sim drove (MoveToActor), measured from where it is
                (G.distance(_s(a), _s(b)),) if (_s(a) in G.driven or _s(b) in G.driven) else
                ((2.0 if _s(a) in G.near_player else 30.0),) if G.ESCORT_FAR else ()),
            "Utility_ReadLevelFile": read_level, "Shop_UnlockItem": unlock,
            "Audio_PlayVoiceoverCB": voice, "Utility_QuestionBox": question,
            # 0.530: a handle and the line's length, as the game (the scripts wrap it to log it)
            "Audio_PlayVoiceover": lambda sound=None, *_: (rec("Audio_PlayVoiceover", _s(sound)) or
                                                          (float(G.next_handle), VOICE_SECONDS)),
            "Foundry_Log": flog,
            # 0.498: vehicles are those the contract names as one (a drop's, an
            # objective's "vehicle"/"veh"); everyone else is a person
            "Actor_GetType": lambda a=None, *_: (
                G.world.vehicles.get(_s(a).lower())
                or ("TYPE_VEHICLE_CAR_GENERAL" if _s(a) in G.vehicle_names() else "TYPE_VEHICLE_HUMAN_GENERAL"),),
            # 0.496: the AI's attention taken (type 8, an actor; handles stand-ins)
            # 0.508: as the plugin: actors only (a placed marker is refused, as in game)
            "Foundry_PlayHeld": lambda a=None, h=None, *_: (True, "played"),
            # 0.618: a scripted arrest's acts
            "Foundry_Strike": lambda a=None, v=None, *_: (rec("Foundry_Strike", _s(a), _s(v)), (True, "swung"))[1],
            "Foundry_Subdue": lambda a=None, stun=False, *_: (truthy(stun) or G.subdued.add(_s(a)), (True, "struck" if truthy(stun) else "subdued"))[1],
            "Foundry_SeatCaptive": lambda v=None, a=None, *_: ((G.riding.__setitem__(_s(a), _s(v)), (True, "seated"))[1]
                                                               if _s(a) in G.subdued else (False, "not subdued")),
            # 0.579: a template spawned (a smoke grenade): there, by name, unless it's in not_loaded
            "Foundry_SpawnTemplate": lambda t=None, n=None, x=0.0, y=0.0, z=0.0, *_: (
                (False,) if _s(t) in G.not_loaded else
                (G.spawned.add(_s(n)), G.positions.__setitem__(_s(n), (float(x), float(y), float(z))),
                 G.spawned_from.__setitem__(_s(n), _s(t)), (True,))[3]),
            "Actor_IsFacing": lambda *_: (bool(G.facing),),
            # 0.599: who may sleep (a rider's own, apart from his vehicle's)
            "Utility_SetSporeAllowHibernation": lambda a=None, on=True, *_: (
                (G.kept_awake.discard if truthy(on) else G.kept_awake.add)(_s(a)), ())[1],
            "Ai_EnableHornResponse": lambda a=None, on=True, *_: (rec("Ai_EnableHornResponse", _s(a), truthy(on)) or ())[:0],
            # 0.611: someone on foot kept to a node of his path
            "Foundry_PathNode": lambda a=None, p=None, n=1, *_: (rec("Foundry_PathNode", _s(a), _s(p), float(n or 1)), (p is not None,))[1],
            # 0.621: the map's clock (it stands still here), its decline and its crowds
            "Foundry_SkyCycle": lambda text=None, *_: (True,),
            "Foundry_Hour": lambda *_: (G.sky["hour"], G.sky["day"]),
            "Foundry_SetHour": lambda h=0.0, *_: (G.sky.update(day=G.sky["day"] + (float(h or 0) % 24 < G.sky["hour"]),
                                                               hour=float(h or 0) % 24), (True,))[1],
            "Foundry_HoldHour": lambda on=None, *_: (G.sky.update(held=truthy(on)), (True,))[1],
            "Foundry_SetDecline": lambda v=0.0, *_: (G.sky.update(decline=min(1.0, max(0.0, float(v or 0)))), (True,))[1],
            "Foundry_Decline": lambda *_: (G.sky["decline"], G.sky["decline"]),
            "Foundry_CrowdScale": lambda *a: (a and G.sky.update(crowds=(float(a[0] or 0), float((a + (1.0,))[1] or 0))),
                                              G.sky["crowds"])[1],
            "Foundry_Subtitle": lambda cue=None, secs=None, *_: (cue is not None and float(secs or 0) > 0,),
            "Foundry_HudHide": lambda on=1, *_: (True, "hidden" if on else "back"),
            "Foundry_AiLookAt": lambda a=None, tgt=None, *_: (((False, None, None, None, "the target is not an actor (a person or vehicle; a placed marker isn't one)") if (_s(tgt) or "").startswith(("foundry_watch_", "foundry_post_")) else (True, 8, 1, 1, _s(tgt)))),
            # 0.509: as the plugin: the distance, why, the watcher's and the target's x, z
            # 0.512: a point behind the player (toward -z), the ground at 0
            "Utility_GetPointBehindPlayer": lambda d=0.0, h=0.0, *_: (
                G.where("player0")[0], G.where("player0")[1] + float(h or 0),
                G.where("player0")[2] - float(d or 0)),
            "Utility_GetTerrainHeightAtXZ": lambda *_: (float(G.GROUND_Y),),
            "Foundry_RemoveUnseen": lambda a=None, *r: rec("Foundry_RemoveUnseen", _s(a), *r) or (True,),
            # 0.517: squads gain men as it runs
            "Ai_SetSquad": lambda a=None, e=None, q=None, *_: (
                G.squads.setdefault(f"{_s(e)}:{_s(q)}", []).append(_s(a)) if _s(a) not in G.squads.get(f"{_s(e)}:{_s(q)}", []) else None, ())[1],
            "Squad_GetAllActors": lambda e=None, q=None, *_: (
                (LuaTable({i: Handle(m) for i, m in enumerate(G.squads[f"{_s(e)}:{_s(q)}"], 1)}),)   # handles, as the game's
                if f"{_s(e)}:{_s(q)}" in G.squads else ()),
            # (G.sees: a watcher who sees anyone, or "watcher>target" for one pair: 0.515)
            "Foundry_Sees": lambda a=None, b=None, *_: ((5.0, "in the 120 degree cone, line clear", 0.0, 0.0, 5.0, 0.0)
                                                if _s(a) in G.sees or f"{_s(a)}>{_s(b)}" in G.sees else (None, "30.0 m off, in the cone, line blocked")),
            "Foundry_AiTarget": lambda a=None, *_: G.guard_alert(_s(a)) if G.GUARD_AI else G.alerts.get(_s(a), (0.0, 0.0, False, 0.0, "nobody")),
            "Foundry_PlayerHit": lambda a=None, since=None, *_: (
                (len(G.player_hits),) if a is None else
                (_s(a) in G.player_hits[int(since or 0):],)),
            # 0.617: the contract-complete screen's own rows, and the count of the dead
            "Foundry_ResultLine": lambda t=None, v="", *_: (G.result_line(_s(t) if t is not None else None, v),),
            "Foundry_CountDeaths": lambda *_: (G.deaths.clear(), ())[1],
            "Foundry_Deaths": lambda f="all", *_: (float(G.deaths.get(_s(f), 0)),),
            # into the calling script's own Lua state (each script has one)
            "Utility_LoadUtilityScript": lambda name=None, *_: (G._run_in(lua, _s(name)), ())[1],
            "TRUE": True, "FALSE": False,
        }
        # every event the game's scripts register: recorded (those the world
        # models are called back when their condition holds)
        for name in self.retail_called:
            if name.startswith("Event_") and name not in engine:
                engine[name] = register(name)
        for name in ("Event_ActorHitPointsLessThan", "Event_ActorInBoundary", "Event_AiIsPassenger",
                     "Event_ActorToActorProximity", "Event_OdfHitPointsLessThan", "Event_ActorUsed",
                     "Event_AlarmUsed", "Event_ActorIsHostileToward", "Event_ActorSpottedTrespassing",
                     "Event_ActorIsSubdued", "Event_ActorCaptured", "Event_ActorVerified",
                     "Event_ActorInFocus", "Event_OdfSold", "Event_PlayerIsBeingFilmed", "Event_AiCommandStatus",
                     "Event_AiInNamedVehicle"):
            if name not in engine:
                engine[name] = register(name)
        # 0.591 "must_arrive": its path drive done (status 3) 6 s after it was
        # given (2 before); any other command's status isn't known (nil)
        def command_status(a=None, h=None, *_):
            if G.RUN_PATHS and _s(a) in G.runs:      # 0.602: the runner model: 2 running, 3 there; a dropped one: none
                r = G.runs[_s(a)]
                return (r["status"],) if r["h"] == h and r["status"] else ()
            if not G.RUN_PATHS and _s(a) in _standers(G):
                return (3,)                          # (as its event: a path's end comes at once)
            t0 = G.cmd_time.get(h)
            if t0 is None or _s(a) not in _must_arrive(G):
                return ()
            return (3 if G.time - t0 >= 6.0 else 2,)
        if "Ai_CommandStatus" not in engine:
            engine["Ai_CommandStatus"] = command_status
        # 0.521: a call (other than Utility_DoesActorExist) given the handle of
        # a man no longer in the world is noted as a problem: Gaza asked that
        # nothing be asked of one who's gone (after the 0.518 crash)
        for name, fn in list(engine.items()):
            # (0.600: nor the two that read a gone one safely, 0x116310 and 0x11D780)
            if callable(fn) and name not in ("Utility_DoesActorExist", "Actor_GetPosition", "Actor_IsAlive"):
                engine[name] = (lambda *a, _f=fn, _n=name: (G.check_gone(_n, a), _f(*a))[1])
        G.exists_fn = exists
        g.update(engine)

    def check_gone(self, name, args):
        for v in args:
            if isinstance(v, Handle) and not self.exists_fn(v)[0]:
                self.gone_calls.add(f"{name} on {v.name}, no longer in the world")
        if self.film_held and args and not _READ_CALL.search(name):
            who = args[0].name if isinstance(args[0], Handle) else args[0]
            if isinstance(who, str) and who in self.film_held:
                self.film_touches.add(f"{name} on {who}")

    def _hook_mission(self, lua):
        """The mission's post_MissionComplete and post_InitialNotifications,
        noted when the game's mission.lua calls them."""
        for name in ("post_MissionComplete", "post_InitialNotifications", "post_MissionFailure"):
            f = lua.globals.get(name)
            if f is None:
                continue

            def wrapped(*args, _f=f, _n=name):
                self.flags.add(_n)
                return tuple(lua.call_value(_f, list(args), 0))
            lua.globals[name] = wrapped

    # ------------------------------------------------------------ the world changes
    def fire_ready(self):
        """Call back every event whose condition holds now (and the one-moment
        ones that just happened); again until none does."""
        for _ in range(50):
            fired = False
            pulses, self.pulses = self.pulses, []
            for h, e in sorted(self.events.items()):
                if h not in self.events or e["kind"] == "timer":
                    continue
                out = self._ready(e, pulses)
                if out is None:
                    continue
                if not e.get("repeat") and not (e["kind"] == "Event_OdfHitPointsLessThan"):
                    self.events.pop(h, None)
                fired = True
                if e["lua"] is self.mission or e["lua"] is self.master:
                    self.invoke(e["lua"], e["cb"], *out)
            if not fired and not self.pulses:
                return

    def _ready(self, e, pulses):
        k, a = e["kind"], [(_s(x) if isinstance(x, (str, Handle)) else x) for x in e["args"]]
        who = a[0] if a else None
        if k == "Event_ActorHitPointsLessThan":
            return (who,) if who in self.dead else None
        if k == "Event_ActorIsSubdued":
            return (who,) if who in self.subdued else None
        if k == "Event_ActorCaptured":
            return (who,) if who in self.captured else None
        if k == "Event_ActorVerified":
            return (who,) if who in self.verified else None
        if k == "Event_ActorInBoundary":
            zone = a[1] if len(a) > 1 else None
            inside = truthy(a[2]) if len(a) > 2 else True
            # 0.609: the game passes in or out too (an escort's callback took it for its objective)
            if inside:
                return (who, zone, True) if zone in self.zones.get(who, ()) else None
            return (who, zone, False) if ("left", who, zone) in pulses else None
        if k == "Event_AiIsPassenger":
            want = truthy(a[1]) if len(a) > 1 else True
            if want:
                return (who, True) if who in self.passengers else None
            return (who, False) if ("out", who) in pulses else None
        if k == "Event_ActorToActorProximity":
            other = a[1] if len(a) > 1 else None
            want = truthy(a[3]) if len(a) > 3 else True
            pair = {who, other}
            if want and "player0" in pair and (pair - {"player0"}) & self.near:
                return (who, other, 1.0, True)
            return None
        if k == "Event_OdfHitPointsLessThan":
            hits = [p for p in pulses if p[0] == "odf" and p[1] == who]
            return (who, 0.0, True, "sim_" + str(who), 1) if hits else None
        if k == "Event_ActorUsed":
            return (who,) if ("used", who) in pulses else None
        if k == "Event_AlarmUsed":
            return (who,) if ("alarm", who) in pulses else None
        # 0.438: looked at, sold, filmed; a path or drop's end comes at once (no AI here)
        if k == "Event_ActorInFocus":
            return (who,) if ("focus", who) in pulses else None
        if k == "Event_OdfSold":
            return ("sim_" + str(who),) if ("sold", who) in pulses else None
        if k == "Event_PlayerIsBeingFilmed":
            return (True,) if ("filmed",) in pulses else None
        if k == "Event_AiCommandStatus":
            # 0.522: STALL_DROPS: a vehicle's path never ends (Gaza's 0.521 paths
            # weren't loaded): its drop falls back to MoveToActor
            if self.STALL_DROPS and self.is_vehicle(_s(who)):
                return None
            if self.RUN_PATHS and _s(who) in _standers(self):    # 0.602: the runner model says when
                r = self.runs.get(_s(who))
                return (who,) if r and r["status"] == 3 and len(a) > 1 and r["h"] == a[1] else None
            # 0.580: an aircraft's never does (Air Superiority's helicopters, PathMove
            # at command status 2 at the path's end): it arrives by distance there
            if self.is_aircraft(_s(who)):
                return None
            return (who,)
        if k == "Event_ActorIsHostileToward":
            return (who, "player0") if ("hostile", who) in pulses else None
        if k == "Event_AiInNamedVehicle":          # 0.440: someone (the player) gets into that vehicle
            vehicle = a[1] if len(a) > 1 else None
            return (who, vehicle) if ("boarded", vehicle) in pulses else None
        if k == "Event_ActorSpottedTrespassing":
            faction = a[1] if len(a) > 1 else None
            return ("player0", faction) if ("spotted", faction) in pulses else None
        return None

    def advance(self, seconds):
        """Time passes: timers come due (each settles the world after)."""
        end = self.time + seconds
        while True:
            self.fire_ready()
            due = [(e["due"], e["seq"], h) for h, e in self.events.items() if e["kind"] == "timer" and e["due"] <= end]
            if self.FOLLOW_DRIVE or self.AIR_FLY or self.RUN_PATHS:       # 0.578: the vehicles drive between the timers
                upto = min(due)[0] if due else end
                while self.time + self.DRIVE_STEP <= upto + 1e-9:
                    self.time += self.DRIVE_STEP
                    if self.FOLLOW_DRIVE:
                        self.drive_step(self.DRIVE_STEP)
                    if self.AIR_FLY:
                        self.air_step(self.DRIVE_STEP)
                    if self.RUN_PATHS:
                        self.run_step(self.DRIVE_STEP)
            if not due:
                break
            t, _, h = min(due)
            e = self.events.pop(h)
            self.time = max(self.time, t)
            self.invoke(e["lua"], e["cb"], *e["args"])
        self.time = end
        self.fire_ready()

    # 0.578, for tests: following vehicles drive (FOLLOW_DRIVE). Every 0.1 s a
    # vehicle with the engine's Follow default (flat out at its target until
    # within its distance, as the engine's does) or a MoveToActor (its speed
    # factor of 15 m/s, stopping at its radius) speeds up at 4 m/s2, brakes at
    # 6, and turns at most 1.5 rad/s toward where it's going; with nothing to
    # do it brakes. 0.595, as the game's code has it (0x678E0, 0x6B150): a
    # clear leaves the default command running, an anchor doesn't stop a
    # Follow, one over 1 m drives it back once it's further than that off, and
    # one of 1 m or less stops moves and never drives it back. What each does near the player is kept: its
    # nearest pass, how far inside its stop it went, how much it turned there.
    FOLLOW_DRIVE = False
    DRIVE_SNAPSHOT = False        # 0.592: a MoveToActor goes to where the actor was when it was given
    DRIVE_STEP, DRIVE_TOP, DRIVE_ACCEL, DRIVE_BRAKE, DRIVE_TURN = 0.1, 15.0, 4.0, 6.0, 1.5

    def drive_order(self, name, args):
        args = list(args)
        if not args:
            return
        v = _s(args[0])
        if name == "Ai_CommandDefault" and len(args) >= 2:
            cmd = (_s(args[1]) or "").lower()
            kind = getattr(self.world, "vehicles", {}).get(v.lower(), "")
            if cmd == "follow" and self.is_vehicle(v) and "HELICOPTER" not in kind and "AIRPLANE" not in kind:   # (ground vehicles)
                dist = args[3] if len(args) > 3 and isinstance(args[3], (int, float)) else 5.0
                self.drive_default[v] = ("follow", _s(args[2]), 1.0, float(dist))
                self.drive_ring[v] = float(dist)
            elif v in self.drive_default:
                self.drive_default[v] = None
        elif name in ("Ai_Command", "Ai_CommandQueue") and len(args) > 2 and (_s(args[1]) or "").lower() == "movetoactor" \
                and v in self.drive_default:
            f = float(args[3]) if len(args) > 3 and isinstance(args[3], (int, float)) else 1.0
            f = min(f, 1.0)             # (the vehicle's top speed: a factor over 1 is flat out, no faster)
            r = float(args[4]) if len(args) > 4 and isinstance(args[4], (int, float)) else 1.0
            self.drive_cmd[v] = ("moveto", _s(args[2]), f, r)
            self.drive_goal[v] = self.where(_s(args[2]))
        elif name == "Ai_Command" and len(args) > 1 and (_s(args[1]) or "").lower() == "wait" and v in self.drive_default:
            self.drive_cmd[v] = None
        elif name == "Ai_CommandClearAll":
            self.drive_cmd.pop(v, None)
        elif name == "Ai_Anchor":
            x, _, z = self.where(v)
            self.anchored[v] = (x, z, max(1.0, float(args[1])) if len(args) > 1 else 1.0)
        elif name == "Ai_Unanchor":
            self.anchored.pop(v, None)

    # 0.605, for the guards' rehearsal: each one's orders as the game keeps them
    # (0x65DB0, 0x64150, 0x1180D0): eight places, first in first out
    # whatever the priority; Ai_Command empties them first, a Wait, a looping
    # path, a Patrol, a Follow and an Attack never end by themselves, and the
    # default runs only with none left. One placed with a path starts on it.
    GUARD_AI = False
    GUARD_KINDS = {"wait": 2, "pathmove": 4, "movetoactor": 4, "tacticalmove": 5, "attack": 7,
                   "operate": 8, "takecover": 9, "patrol": 11, "follow": 12, "exit": 16}

    def guard_queue(self, who):
        path = getattr(self.world, "patrols", {}).get((who or "").lower())
        return self.orders_of.setdefault(who, [("patrol", path)] if path else [])

    def guard_order(self, name, args):
        args = list(args)
        who = _s(args[0]) if args else None
        if who is None:
            return
        if name == "Ai_AddEnemy" and len(args) > 2 and _s(args[1]) == "player0":
            self.grudge_until[who] = self.time + float(args[2])
        elif name == "Ai_CommandClearAll":
            self.guard_queue(who).clear()
        elif name in ("Ai_Command", "Ai_CommandQueue") and len(args) > 1:
            q = self.guard_queue(who)
            if name == "Ai_Command":
                q.clear()
            if len(q) < 7:
                q.append(((_s(args[1]) or "").lower(), _s(args[2]) if len(args) > 2 else None))

    def guard_on(self, who):
        """What one's AI is on: (command, its target or path)."""
        q = self.guard_queue(who)
        on = q[0] if q else ((self.ai_default.get(who) or "wait").lower(), None)
        # 0.616: a man at a gun with a grudge against the player fires on him
        # (0x664D0), no order of his own needed
        if on[0] != "attack" and self.seats.get(who) == "gunner" and self.grudge_until.get(who, 0.0) > self.time:
            return ("attack", "player0")
        return on

    def result_line(self, text, value):
        """Foundry_ResultLine: a row added or its value set (4 at most), all cleared without one."""
        if text is None:
            self.result_rows.clear()
            return None
        if text not in self.result_rows and len(self.result_rows) >= 4:
            return False
        self.result_rows[text] = value
        return True

    def guard_alert(self, who):
        cmd, at = self.guard_on(who)
        me = cmd == "attack" and at == "player0"
        left = max(0.0, self.grudge_until.get(who, 0.0) - self.time)
        return (2.0 if me or left else 0.0, float(self.GUARD_KINDS.get(cmd, 0)), me, 3600.0 if me else left, at or "nobody")

    # 0.602, for the standing rehearsal: whoever an escapes fail or a verify
    # names runs his oneway path (4 m/s, from its nearest node), and loses his
    # command once half way along it (a big mod's target, who ducked from an
    # airstrike and then stood there), and his board order once too.
    RUN_PATHS = False
    RUN_DROPS = 1                 # (how many times each loses it)
    RUN_SPEED = 4.0
    RUN_WEDGE = False             # 0.608: and stops for good half way between two nodes, whatever path he's given

    def drop_run(self, who, what):
        """False when this one is dropped (each kind RUN_DROPS times)."""
        n = self.run_drops.get((who, what), 0)
        if n >= self.RUN_DROPS:
            return True
        self.run_drops[(who, what)] = n + 1
        return False

    def run_order(self, args, h):
        args = list(args)
        who = _s(args[0]) if args else None
        if who not in _standers(self) or len(args) < 3:
            return
        if (_s(args[1]) or "").lower() == "attack":            # (told to fight since: not on his way any more)
            self.runs.pop(who, None)
            return
        if (_s(args[1]) or "").lower() == "movetoactor":       # 0.608: sent back, wedged
            x, _, z = self.where(_s(args[2]))
            self.runs[who] = {"h": h, "to": None, "pts": [(x, z)], "i": 0, "status": 2}
            return
        if (_s(args[1]) or "").lower() != "pathmove":
            return
        for o in _items(_tbl(self.mission_globals().get("tFoundryOrders")) or LuaTable()):
            if isinstance(o, LuaTable) and _s(o.get("act")) == "path" and truthy(o.get("oneway")) \
                    and _s(o.get("to")) == _s(args[2]) and o.get("pts") is not None:
                f = [float(v) for v in _items(o.get("pts"))]
                pts = list(zip(f[::2], f[1::2]))
                x, y, z = self.where(who)
                if who not in self.positions and who.lower() not in getattr(self.world, "placed", {}):
                    x, z = pts[0]
                    self.positions[who] = (x, y, z)
                i = min(range(len(pts)), key=lambda k: (pts[k][0] - x) ** 2 + (pts[k][1] - z) ** 2)
                self.runs[who] = {"h": h, "to": _s(args[2]), "pts": pts, "i": i, "status": 2}
                return

    def run_step(self, dt):
        for who, r in list(self.runs.items()):
            if r["status"] != 2 or who in self.dead or who in self.removed or who in self.subdued or who in self.riding:
                continue
            x, y, z = self.where(who)
            tx, tz = r["pts"][r["i"]]
            d = ((tx - x) ** 2 + (tz - z) ** 2) ** 0.5
            step = self.RUN_SPEED * dt
            if self.RUN_WEDGE and r["to"] and len(r["pts"]) > 1 and r["i"] == max(1, len(r["pts"]) // 2):
                (ax, az), (bx, bz) = r["pts"][r["i"] - 1], r["pts"][r["i"]]
                if 0.6 < d <= max(0.7, ((ax - bx) ** 2 + (az - bz) ** 2) ** 0.5 / 2 + step):
                    self.wedged.add(who)
                    continue
            if d > step:
                self.positions[who] = (x + (tx - x) / d * step, y, z + (tz - z) / d * step)
                continue
            self.positions[who] = (tx, y, tz)
            if r["i"] + 1 >= len(r["pts"]):
                r["status"] = 3
            elif not self.RUN_WEDGE and r["i"] + 1 >= len(r["pts"]) / 2 and not self.drop_run(who, r["to"]):
                r["status"] = None
                self.notes.append(f"[sim] {who} ducks at node {r['i'] + 1} of {len(r['pts'])} of {r['to']}: his path order is dropped")
            else:
                r["i"] += 1

    def distance_to(self, who, p):
        x, _, z = self.where(who)
        return ((x - p[0]) ** 2 + (z - p[1]) ** 2) ** 0.5

    def runs_left(self, live):
        """The runners not yet where they were sent, and why."""
        out = []
        for who in live:
            r = self.runs.get(who)
            if r and r["to"] is None:
                out.append((who, "on his way back"))
                continue
            if r and (self.distance_to(who, r["pts"][-1]) < 6.0 or _s((_tbl(self.mission_globals().get("tFoundryCmdOf"))
                                                                      or LuaTable()).get(who)) != f"path {r['to']}"):
                r = None                         # (there, by distance, or told something else since)
            if r and r["status"] != 3 and who not in self.riding:
                out.append((who, f"on {r['to']}"))
            elif who in self.riding:
                continue
            else:
                w = _tbl(_tbl(self.mission_globals().get("tFoundryBoardWatch")) or LuaTable())
                w = _tbl(w.get(who)) if w else None
                if w and w.get("newer") is None:
                    out.append((who, f"on his way to board {_s(w.get('v'))}"))
        return out

    def drive_step(self, dt):
        import math
        px, _, pz = self.where("player0")
        for v in list(self.drive_default):
            if v in self.dead or v in self.removed:
                continue
            mode = self.drive_cmd[v] if v in self.drive_cmd else self.drive_default.get(v)
            x, y, z = self.where(v)
            post = self.anchored.get(v)
            if post and post[2] <= 1 and mode and mode[0] == "moveto":
                mode = None
            elif post and post[2] > 1 and not mode and math.hypot(x - post[0], z - post[1]) > post[2]:
                mode = ("back", None, 0.45, 1.0)
            s = self.speeds.get(v, 0.0)
            h = self.heading.get(v)
            want = 0.0
            if mode:
                tx, _, tz = (post[0], 0.0, post[1]) if mode[0] == "back" else self.drive_goal[v] if self.DRIVE_SNAPSHOT and mode[0] == "moveto" else self.where(mode[1])
                d = math.hypot(tx - x, tz - z)
                if d > mode[3]:
                    want = self.DRIVE_TOP * mode[2]
                    aim = math.atan2(tx - x, tz - z)
                    if h is None:
                        h = aim
                    turn = (aim - h + math.pi) % (2 * math.pi) - math.pi
                    step = max(-self.DRIVE_TURN * dt, min(self.DRIVE_TURN * dt, turn))
                    if s > 0.5 and math.hypot(px - x, pz - z) < 40:
                        self.drive_turned[v] = self.drive_turned.get(v, 0.0) + abs(step)
                    h += step
            s = min(want, s + self.DRIVE_ACCEL * dt) if want > s else max(want, s - self.DRIVE_BRAKE * dt)
            if h is not None and s > 0:
                x, z = x + math.sin(h) * s * dt, z + math.cos(h) * s * dt
                self.positions[v] = (x, y, z)
            self.speeds[v], self.heading[v] = s, h
            dp = math.hypot(px - x, pz - z)
            # (0.592: while it moves; a player driving past one that stands isn't its doing)
            if dp < self.drive_nearest.get(v, 1e9) and (s > 0.5 or v not in self.drive_nearest):
                self.drive_nearest[v] = dp

    # 0.580, for tests: aircraft fly (AIR_FLY). A helicopter or plane told to
    # MoveToActor flies straight at that actor (its height too) at up to 40 m/s,
    # 8 m/s2 either way, stopping at its radius; told to Attack, it closes to
    # 80 m of the foe at its own height and hovers there. Over the flight (after
    # its first 10 s: the take-off) the nearest each came to another aircraft
    # or the player, and its lowest height over the ground (GROUND_Y), are kept.
    AIR_FLY = False
    LEG_SLOW = {}                 # 0.583: {fail condition k: slower by} (a timed leg's half-speed run)
    AIR_TOP, AIR_ACCEL, GROUND_Y = 40.0, 8.0, 0.0

    def is_aircraft(self, v):
        kind = getattr(self.world, "vehicles", {}).get((v or "").lower(), "")
        return "HELICOPTER" in kind or "AIRPLANE" in kind

    def air_order(self, name, args):
        args = list(args)
        if not args:
            return
        v = _s(args[0])
        if not self.is_aircraft(v):
            return
        if name in ("Ai_Command", "Ai_CommandQueue") and len(args) > 2:
            cmd = (_s(args[1]) or "").lower()
            if cmd == "movetoactor":
                r = float(args[4]) if len(args) > 4 and isinstance(args[4], (int, float)) else 1.0
                self.air_cmd[v] = ("moveto", _s(args[2]), r)
            elif cmd == "attack":
                self.air_cmd[v] = ("attack", _s(args[2]), 80.0)
            elif cmd == "pathmove":
                # to its path's end (a oneway path order's "pend", as the script has it)
                end = self.path_ends().get(_s(args[2]) or "")
                if end:
                    y = self.where(v)[1]
                    self.air_cmd[v] = ("point", (end[0], max(y, self.GROUND_Y + 40.0), end[1]), 5.0)
        elif name == "Ai_CommandClearAll":
            self.air_cmd.pop(v, None)

    def path_ends(self):
        if getattr(self, "_path_ends", None) is None:
            self._path_ends = {}
            for src in (self.scripts or {}).values():
                for m in re.finditer(r"to = '([^']+)'[^\n]*?pend = \{ ([-\d.]+), ([-\d.]+) \}", src or ""):
                    self._path_ends[m.group(1)] = (float(m.group(2)), float(m.group(3)))
        return self._path_ends

    def air_step(self, dt):
        import math
        flying = [v for v in self.air_cmd if v not in self.dead and v not in self.removed]
        for v in flying:
            mode = self.air_cmd[v]
            x, y, z = self.where(v)
            tx, ty, tz = mode[1] if mode[0] == "point" else self.where(mode[1])
            if mode[0] == "attack":
                ty = y
            dx, dy, dz = tx - x, ty - y, tz - z
            d = math.sqrt(dx * dx + dy * dy + dz * dz)
            want = (0.0, 0.0, 0.0)
            if d > mode[2]:
                sp = min(self.AIR_TOP, math.sqrt(2 * self.AIR_ACCEL * (d - mode[2])))
                want = (dx / d * sp, dy / d * sp, dz / d * sp)
            vx, vy, vz = self.air_vel.get(v, (0.0, 0.0, 0.0))
            ex, ey, ez = want[0] - vx, want[1] - vy, want[2] - vz
            e = math.sqrt(ex * ex + ey * ey + ez * ez)
            if e > self.AIR_ACCEL * dt:
                k = self.AIR_ACCEL * dt / e
                ex, ey, ez = ex * k, ey * k, ez * k
            vx, vy, vz = vx + ex, vy + ey, vz + ez
            self.air_vel[v] = (vx, vy, vz)
            self.positions[v] = (x + vx * dt, y + vy * dt, z + vz * dt)
            self.speeds[v] = math.sqrt(vx * vx + vy * vy + vz * vz)
            self.air_flown[v] = self.air_flown.get(v, 0.0) + dt
        up = [v for v in flying if self.air_flown.get(v, 0.0) > 10.0]
        for i, v in enumerate(up):
            x, y, z = self.positions[v]
            agl = y - self.GROUND_Y
            if agl < self.air_low.get(v, (1e9,))[0]:
                self.air_low[v] = (agl, round(self.time, 1))
            for u in up[i + 1:] + ["player0"]:
                ux, uy, uz = self.where(u)
                d = math.sqrt((ux - x) ** 2 + (uy - y) ** 2 + (uz - z) ** 2)
                key = (v, u)
                if d < self.air_close.get(key, (1e9,))[0]:
                    self.air_close[key] = (d, round(self.time, 1))

    def air_problems(self, sep=15.0, low=20.0):
        """An aircraft (after its take-off) within `sep` m of another or the
        player, or under `low` m over the ground."""
        out = []
        for (v, u), (d, t) in sorted(self.air_close.items()):
            if d < sep:
                out.append(f"air: {v} within {d:.1f} m of {'the player' if u == 'player0' else u} ({t:g} s in)")
        for v, (agl, t) in sorted(self.air_low.items()):
            if agl < low:
                out.append(f"air: {v} {agl:.1f} m over the ground ({t:g} s in): under {low:g} m")
        return out

    def drive_problems(self, ring_near=None):
        """A following vehicle that rammed the player (within 3 m), went well
        inside its ring (under 60% of ring_near, default its own follow
        distance) or drove round (turned over 270 degrees within 40 m of him)."""
        out = []
        import math
        for v in sorted(self.drive_default):
            near = self.drive_nearest.get(v)
            if near is None:
                continue
            ring = ring_near if ring_near is not None else self.drive_ring.get(v, 10.0)
            if near < 3:
                out.append(f"follow: {v} RAMMED the player: within {near:.1f} m")
            elif near < 0.6 * ring:
                out.append(f"follow: {v} overshot: {near:.1f} m from the player, inside its ring ({ring:g} m)")
            turned = math.degrees(self.drive_turned.get(v, 0.0))
            if turned > 270:
                out.append(f"follow: {v} drove round the player: turned {turned:.0f} degrees within 40 m of him")
        return out

    # 0.475: what an AI command does in the world, a few seconds on: Exit gets
    # them out, PathMove to a defend "post"'s path takes them to the post,
    # Operate as a passenger seats them
    AI_MOVE_SECONDS = 3.0
    # 0.480, for tests: a defend post's move goes nowhere (a stalled run), and
    # the player honks once a target starts filming (they board, the vehicle
    # standing where it was parked)
    STALL_MOVES = False
    STALL_DROPS = False
    HONK_AT_FILM = False
    DRIVE_OFF_AT_FILM = False   # 0.481: the vehicle leaves once they film, back 20 s later
    # 0.485, for tests: everyone starts 30 m from the player until a MoveToActor
    # to the player brings them to 2 m (an escort's "catch_up")
    ESCORT_FAR = False
    # 0.507, for tests: a post's run stops this many metres off the post (x)
    no_board = ()                    # 0.593: who never gets in when told to (Operate)
    near_people = ()                 # 0.509: who Utility_GetActorsInRange finds
    factions = {}                    # 0.509: Ai_GetFaction's answers
    DRIVE_IN_NO_POINT = False      # 0.508: no point on a drive-in's path
    POST_OFFSET = 0.0
    # 0.506: an escort walked: the player walks 3 m a second away from where
    # the targets were freed, each following 3 m behind; with WENT_BACK the
    # first turns back toward where it was held after 7 s (as a civilian's
    # flee home, at a run) until a move to the player (MoveToActor or PathMove) brings
    # it back
    ESCORT_WALK = False
    WENT_BACK = False
    HOLD_BACK = False               # 0.611: a "hold_completion" bonus is left until the end waits for it
    PLAYER_CAR = "sim_player_car"   # 0.550: the stand-in player's own car (someone rides with them)
    on_foot = False                 # 0.568: the player out of it (at a hold's zone)
    hp = {}                         # 0.570: health below 100 (a test's hits)
    weapons = {}                    # 0.570: who carries what (Actor_GetPrimaryEquipedItem)

    def where(self, a):
        """0.522: where an actor is: moved by the sim, else where it's placed."""
        return self.positions.get(a) or getattr(self.world, "placed", {}).get((a or "").lower()) or (0.0, 0.0, 0.0)

    def distance(self, a, b):
        (ax, _, az), (bx, _, bz) = self.where(a), self.where(b)
        return ((ax - bx) ** 2 + (az - bz) ** 2) ** 0.5

    def walk_escort(self, o, live, zone):
        """0.506: the player walks the escort away; targets follow (see ESCORT_WALK)."""
        self.going_back = set()
        self.positions["player0"] = (0.0, 0.0, 0.0)
        for step in range(1, 16):
            px = 3.0 * step
            self.positions["player0"] = (px, 0.0, 0.0)
            for n, t in enumerate(live):
                if self.WENT_BACK and n == 0 and step == 7:
                    self.going_back.add(t)
                    self.notes.append(f"[sim] {t} turns back toward where it was held")
                if t in self.going_back:
                    x = self.where(t)[0]
                    self.positions[t] = (max(x - 6.0, 0.0), 0.0, 0.0)   # running home
                else:
                    self.positions[t] = (max(px - 3.0 - n, 0.0), 0.0, 0.0)
            self.advance(1.0)
        self.notes.append(f"[sim] the player walked the escort {3.0 * 15:g} m to {zone}")

    def vehicle_names(self):
        out = set()
        g = self.mission_globals()
        for table in ("tFoundryActions", "tFoundryObjectives"):
            for o in _items(g.get(table)):
                for k in ("vehicle", "veh", "vname"):      # 0.508: a named drive-in
                    v = o.get(k) if hasattr(o, "get") else None
                    if isinstance(v, str):
                        out.add(v)
        return out

    def film_started(self, lua, who):
        """0.497: a post's target has started filming (its note: held or left to
        its own AI, both log it); the tests' horn and drive-off come then."""
        def at(secs, fn):
            self.seq += 1
            self.events[float(self.next_handle)] = {"kind": "timer", "cb": lambda *_: (fn(), ())[1], "args": (),
                                                    "lua": lua, "due": self.time + secs, "seq": self.seq}
            self.next_handle += 1

        if self.DRIVE_OFF_AT_FILM and not getattr(self, "honked", False):
            for o in _items(self.mission_globals().get("tFoundryObjectives")):
                if o.get("post") is not None and o.get("veh") is not None and \
                        who in [_s(x) for x in _items(o.get("targets"))]:
                    self.honked = True
                    post = tuple(float(v) for v in _items(o.get("post")))
                    veh = _s(o.get("veh"))
                    self.positions[veh] = (post[0] + 200.0, post[1], post[2])
                    at(20.0, lambda: self.positions.__setitem__(veh, post))
                    break
        elif self.HONK_AT_FILM and not getattr(self, "honked", False):
            for o in _items(self.mission_globals().get("tFoundryObjectives")):
                if o.get("post") is not None and who in [_s(x) for x in _items(o.get("targets"))]:
                    self.honked = True      # (the vehicle stays where it was parked)

                    def honk():
                        if who not in self.dead:
                            self.passengers.add(who)
                            self.positions.pop(who, None)
                    at(1.0, honk)
                    break

    def ai_command(self, lua, args):
        args = list(args)
        if len(args) < 2:
            return
        who, cmd = _s(args[0]), _s(args[1]).lower()

        def at(secs, fn):
            self.seq += 1
            self.events[float(self.next_handle)] = {"kind": "timer", "cb": lambda *_: (fn(), ())[1], "args": (),
                                                    "lua": lua, "due": self.time + secs, "seq": self.seq}
            self.next_handle += 1
        if cmd == "exit":
            at(1.0, lambda: self.get_out(who))
        elif cmd == "movetoactor" and self.FOLLOW_DRIVE and who in self.drive_default:
            pass                        # 0.578: the drive model takes it (drive_order)
        elif cmd == "movetoactor" and len(args) > 2 and self.is_vehicle(who):
            # 0.522: a vehicle driven to an actor (a drop's fallback, a close): there
            # after a while, 10 m short of it (where it stands then)
            target = _s(args[2])
            self.calls.append(("drive to", (who, target)))

            def arrive():
                tx, ty, tz = self.where(target)
                self.positions[who] = (tx + 10.0, ty, tz)
                self.driven.add(who)
            at(self.AI_MOVE_SECONDS * 2, arrive)
        elif cmd in ("movetoactor", "pathmove") and self.ESCORT_WALK:
            # 0.506: a walked escort's catch-up (to the player, or along the path)
            self.calls.append(("catch up", (who, cmd)))

            def back():
                self.going_back.discard(who)
                px = self.where("player0")[0]
                self.positions[who] = (px - 2.0, 0.0, 0.0)
            at(self.AI_MOVE_SECONDS, back)
        elif cmd == "movetoactor" and len(args) > 2 and _s(args[2]).lower() == "player0" and self.ESCORT_FAR:
            self.calls.append(("catch up", (who,)))
            at(self.AI_MOVE_SECONDS, lambda: self.near_player.add(who))
        elif cmd in ("pathmove", "movetoactor") and len(args) > 2:
            # 0.479: a defend post's marker (MoveToActor) or its own path
            path = _s(args[2]).lower()
            key = "ppath" if cmd == "pathmove" else "pmark"
            for o in _items(self.mission_globals().get("tFoundryObjectives")):
                if (_s(o.get(key)) or "").lower() == path and o.get("post") is not None:
                    post = tuple(float(v) for v in _items(o.get("post")))
                    if self.STALL_MOVES:
                        self.calls.append(("post stalled", (who, path)))
                        break
                    post = (post[0] + self.POST_OFFSET,) + post[1:]
                    at(self.AI_MOVE_SECONDS, lambda p=post: self.positions.__setitem__(who, p))
                    self.calls.append(("post", (who, path)))
                    break
        elif cmd == "operate" and len(args) > 3 and _s(args[3]).lower() == "driver":
            # 0.565: told to drive a vehicle: at the wheel a few seconds on
            v = _s(args[2])
            if who in self.no_board:
                return
            if self.RUN_PATHS and who in _standers(self) and not self.drop_run(who, "board"):
                self.notes.append(f"[sim] {who} ducks on his way to {v}: his board order is dropped")
                return
            at(self.AI_MOVE_SECONDS, lambda: self.seat_as(who, v, "driver"))
        elif cmd == "operate" and len(args) > 3 and _s(args[3]).lower() == "passenger":
            v = _s(args[2])
            def board():
                if who not in self.dead:
                    self.passengers.add(who)
                    self.positions.pop(who, None)
                    if v and v not in ("player0", self.PLAYER_CAR) and self.is_vehicle(v):
                        self.riding[who] = v        # 0.590: in that vehicle (a board order's watch sees him)
            at(self.AI_MOVE_SECONDS, board)

    def enter(self, who, zone):
        self.zones.setdefault(who, set()).add(zone)

    def leave(self, who, zone):
        self.zones.setdefault(who, set()).discard(zone)
        self.pulses.append(("left", who, zone))

    def seat_crew(self, vehicle, template):
        """0.518: a vehicle made or placed with its crew (RiderOccupant_X):
        each rider <vehicle>_crew<k>, in its seat."""
        if self.world.crews.get((template or "").lower()):
            self.crewed.add(vehicle)
            self.crew_seats[vehicle] = {seat for seat, _ in self.world.crews[template.lower()]}
        for k, (seat, occ) in enumerate(self.world.crews.get((template or "").lower(), ()), 1):
            r = f"{vehicle}_crew{k}"
            if (vehicle, seat) in self.CREW_LOST:         # 0.596: an empty seat, as in Gaza's logs
                continue
            self.spawned.add(r)
            if seat == "driver" and getattr(self.world, "types", {}).get(occ.lower()) == "type_vehicle_human_civilian":
                # 0.565: as Gaza's sw_sk21 truck 2 in game: its civilian driver
                # stood behind it, no one at the wheel
                self.stood_by[r] = vehicle
                continue
            self.riding[r] = vehicle
            self.seats[r] = seat
            self.passengers.add(r)

    CREW_LOST = frozenset()       # 0.596, for tests: {(vehicle, "gunner")}: its crew came without him
    # 0.600: the game's Utility_DoesActorExist is true for any handle, its actor gone or not. On in the
    # crew tests; off elsewhere: 0.521's guards on joined men rely on it and don't hold with it on.
    HANDLES_EXIST = False
    PAUSE_AT_END = False          # 0.609: the pause menu opened as the win or lose screen was asked for
    VERIFY_SECONDS = 4.0          # 0.603: from a verify screen's start to its callback
    VERIFY_LOST = False           # for tests: its callback never comes
    TAKE_ALIVE = False            # a card is captured and flown out, not killed and photographed
    NO_SEATING = frozenset()      # 0.599, for tests: vehicles nobody can be put in

    def vanish(self, who):
        """0.599, for tests: a rider gone from the world, not killed (put to sleep and not woken)."""
        self.riding.pop(who, None)
        self.seats.pop(who, None)
        self.passengers.discard(who)
        self.removed.add(who)

    def receive(self, who, vehicle, seat):
        """0.596: ActorVehicle_ReceiveRider; a seat that's taken takes nobody."""
        taken = {self.seats.get(w) for w, v in self.riding.items() if v == vehicle}
        if seat == "PASSENGER":
            seat = "gunner" if "gunner" in self.crew_seats.get(vehicle, ()) and "gunner" not in taken else "passenger"
        elif "driver" in taken:
            return
        else:
            seat = "driver"
        self.seat_as(who, vehicle, seat)

    def seat_as(self, who, vehicle, seat):
        """0.565: one put in a vehicle's seat (Operate 'driver', ActorVehicle_ReceiveRider)."""
        if not who or who in self.dead:
            return
        if vehicle in self.NO_SEATING or who in self.asleep:
            return
        seat = (seat or "passenger").lower()
        self.stood_by.pop(who, None)
        self.riding[who] = vehicle
        self.seats[who] = seat if seat in ("driver", "gunner") else "passenger"
        self.passengers.add(who)
        self.positions.pop(who, None)

    def is_vehicle(self, who):
        """0.522: a vehicle (placed with an objectType of one, or made with a crew)."""
        return (who or "").lower() in getattr(self.world, "vehicles", {}) or who in self.riding.values()

    def get_out(self, who):
        if who in self.riding:          # 0.518: a seated crewman gets out by the vehicle
            v = self.riding.pop(who)
            self.seats.pop(who, None)
            self.positions[who] = self.where(v)
        if who in self.passengers:
            self.passengers.discard(who)
            self.pulses.append(("out", who))

    def kill(self, who):
        if who not in self.dead:
            self.dead.add(who)
            self.passengers.discard(who)

    # ------------------------------------------------------------ looking
    def mission_globals(self):
        return self.mission.globals if self.mission else {}

    def player_events(self, cbs):
        """Zones the player is listened for entering, by these callbacks."""
        out = []
        for e in list(self.events.values()):
            if e["kind"] == "Event_ActorInBoundary" and e["cb"] in cbs and e["args"] \
                    and _s(e["args"][0]) == "player0" and (len(e["args"]) < 3 or truthy(e["args"][2])):
                out.append(_s(e["args"][1]))
        return out


def _contract_fee(ini, asset):
    from .missions import section_value
    if not ini or not asset:
        return 0.0
    v = section_value(ini, asset, "ContractFee")
    try:
        return float(v) if v is not None else 0.0
    except ValueError:
        return 0.0


# ---------------------------------------------------------------- driving

def _act(g, o):
    """Do what a running objective asks, as a player would."""
    kind = _s(o.get("kind"))
    targets = [_s(t) for t in _items(o.get("targets"))]
    live = [t for t in targets if t not in g.dead and t not in g.removed]
    zone = _s(o.get("zone"))
    if kind == "goto":
        g.enter("player0", zone)
    elif kind == "destroy" or kind == "verify":
        # 0.591: one whose path order says "must_arrive" gets there first (up to 30 s)
        for _ in range(30):
            if not [t for t in live if t in _must_arrive(g) and not _arrived(g, t)]:
                break
            g.advance(1.0)
        if g.RUN_PATHS:
            # 0.602: each runner gets where he's sent first, then into his vehicle (2 minutes at most, of his path's own length more)
            for _ in range(120 + int(sum(_path_len(r["pts"]) for r in g.runs.values()) / g.RUN_SPEED)):
                if not g.runs_left(live):
                    g.advance(2.0)               # (his next order, if one waits on it)
                    if not g.runs_left(live):
                        break
                g.advance(1.0)
            how = "is wedged half way" if g.RUN_WEDGE else "ducks and loses his order"
            g.runs_stuck += [f"rehearsal (a runner {how}): {w} never got there: standing {what}"
                             for w, what in g.runs_left(live)]
        if kind == "verify" and g.TAKE_ALIVE and o.get("rank") is not None:
            for t in live:
                g.subdued.add(t)
            g.advance(1.0)
            for t in live:
                g.captured.add(t)
            return
        for t in live:
            g.kill(t)
            if kind == "verify":
                g.verified.add(t)
    elif kind == "escort":
        if g.ESCORT_WALK:
            g.walk_escort(o, live, zone)
        for t in live:
            if truthy(o.get("foot")):
                g.get_out(t)
            g.enter(t, zone)
    elif kind == "deliver":
        _drive_leg(g, o)
        if targets:       # 0.538: several vehicles: the live ones, the first "need" of them
            for t in live[:int(o.get("need") or len(live))]:
                g.enter(t, zone)
        else:
            v = _s(o.get("vehicle"))
            g.enter(v, zone)
            if truthy(o.get("landed")):
                # 0.547: "landed" (0.539): the player sets the aircraft down in
                # the zone (on the ground, or the zone's own height), still
                x, _y, z = g.where(v)
                if o.get("x") is not None:
                    x, z = float(o.get("x")), float(o.get("z") or 0.0)
                g.positions[v] = (x, float(o.get("y") or 0.0), z)
                g.notes.append(f"[sim] {v} set down in {zone}")
                if truthy(o.get("exit")):
                    # 0.589 "exit": the player sits in it, landed, 3 s (not done
                    # yet), then gets out and stands 6 m off
                    g.riding["player0"] = v
                    g.positions["player0"] = (x, float(o.get("y") or 0.0), z)
                    seen = len(g.notes)
                    g.advance(3.0)
                    if any("deliver: player out of " in n or " done" in n and _s(o.get("name")) in n for n in g.notes[seen:]):
                        g.notes.append(f"[sim] deliver exit: done with the player still aboard {v}: PROBLEM")
                    g.riding.pop("player0", None)
                    g.positions["player0"] = (x + 6.0, float(o.get("y") or 0.0), z)
                    g.notes.append(f"[sim] the player gets out of {v}")
    elif kind == "subdue":
        for t in live:
            g.subdued.add(t)
            if truthy(o.get("extract")):
                g.captured.add(t)
            if o.get("dzone") is not None:
                g.passengers.add(t)
                # 0.504: driven through any zone an "escapes" fail watches them for
                # on the way (sw_china20's officer): a captive doesn't escape
                for f in _items(_tbl(g.mission_globals().get("tFoundryFail")) or LuaTable()):
                    if isinstance(f, LuaTable) and _s(f.get("kind")) == "escapes" and not truthy(f.get("off")) \
                            and t in [_s(x) for x in _items(f.get("targets"))]:
                        g.notes.append(f"[sim] {t} driven through {_s(f.get('zone'))} as a captive")
                        g.enter(t, _s(f.get("zone")))
                        g.advance(1.5)
                        g.leave(t, _s(f.get("zone")))
                        g.advance(1.5)
                g.enter(t, _s(o.get("dzone")))
    elif kind == "hold":
        # 0.568: with someone riding along, the player steps out at the zone and
        # stands there; the riders get out and stay by him (2.4 m, in the zone),
        # as the Follow default has them in game; back in after
        rides = _tbl(g.mission_globals().get("tFoundryRide")) if g.mission else None
        riders = sorted(_s(k) for k in rides.d) if rides and rides.d else []
        riders = [r for r in riders if r not in g.dead]
        # 0.607 "with": the player there alone first: the clock mustn't start
        mates = [m for m in (_s(x) for x in _items(o.get("with")))
                 if m not in g.dead and m not in g.removed] if o.get("with") is not None else []
        if mates:
            for m in mates:
                g.leave(m, zone)
            g.enter("player0", zone)
            g.advance(4.0)
            if truthy(o.get("holding")) or truthy(o.get("done")):
                g.with_problems.append(f"objective {_s(o.get('name'))}: its clock runs with the player alone in {zone}, "
                                       f"without {', '.join(mates)}")
            for m in mates:
                g.enter(m, zone)
        if riders:
            g.on_foot = True
            g.positions["player0"] = (0.0, 0.0, 0.0)
            for r in riders:
                g.get_out(r)
                g.positions[r] = (2.4, 0.0, 0.0)
                g.enter(r, zone)
        g.enter("player0", zone)
        g.advance(float(o.get("seconds") or 0) + (4 if mates else 2))
        for m in mates:
            g.leave(m, zone)
        if riders:
            g.on_foot = False
            for r in riders:
                if zone:
                    g.leave(r, zone)
    elif kind == "use":
        for t in live:
            g.pulses.append(("used", t))
    elif kind == "defend":
        if truthy(o.get("foot")):           # "on_foot": the player gets them out first
            for t in live:
                g.get_out(t)
            g.advance(1.0)
        g.advance(float(o.get("seconds") or 0) + 2)
    elif kind == "morale":
        # 0.431: stay where it wants the player, and kill each foe as it shows up
        # (every 5 s) until it holds out or they're all down; a meter that
        # still empties is the contract failing
        if o.get("stay") is not None:
            g.enter("player0", _s(o.get("stay")))
        foes = [_s(t) for t in _items(o.get("foes"))]
        end = g.time + float(o.get("seconds") or 600) + 2
        while g.time < end and not truthy(o.get("done")) and "lose" not in g.flags and g.mission is not None:
            for t in foes:
                if t not in g.dead and t not in g.removed and (not g.world.known or t.lower() in g.world.actors):
                    g.kill(t)
            g.advance(5.0)
    elif kind == "collect":
        for t in live:
            g.removed.add(t)
    elif kind == "kill":
        for k in _items(o.get("kinds")):
            for _ in range(int(float(o.get("need") or 1))):
                g.pulses.append(("odf", _s(k)))
    elif kind == "board":
        for t in live:
            g.passengers.add(t)
    elif kind == "identify":          # 0.438: the player looks at each one
        for t in live:
            g.pulses.append(("focus", t))
    elif kind == "sell":              # 0.438: one sold each pass
        g.pulses.append(("sold", _s(o.get("odf"))))


def _visit_moments(g):
    """The player goes where the contract's moments wait: their zones, and
    near everyone a "near" moment (or a verify target) waits on."""
    for z in g.player_events(MOMENT_ZONES):
        g.enter("player0", z)
    # 0.494: everyone a "spotted:" moment watches sees the player
    near = _tbl(g.mission_globals().get("tFoundryNear")) if g.mission is not None else None
    waiting = set()     # 0.495: members of a near/spotted moment not yet come: kept alive until it has
    for n in _items(near) if near else []:
        if not isinstance(n, LuaTable):
            continue
        if _s(n.get("kind")) == "spotted" and truthy(n.get("watching")):
            g.sees |= {_s(a) for a in _items(n.get("members"))}
        if not truthy(n.get("hit")):
            waiting |= {_s(a) for a in _items(n.get("members"))}
    # 0.591 "must_arrive": a path order's vehicles kept whole until they've arrived
    waiting |= {v for v in _must_arrive(g) if not _arrived(g, v)}
    for e in list(g.events.values()):
        if e["kind"] == "Event_ActorToActorProximity" and e["args"]:
            a = [_s(x) for x in e["args"][:2]]
            if "player0" in a:
                g.near |= set(a) - {"player0"}
    # 0.438: the world moments a contract waits on happen (an alarm sounds, the
    # player is detected, filmed, looks at someone, sells one of a kind)
    moments = _tbl(g.mission_globals().get("tFoundryMoments")) if g.mission is not None else None
    held = _held_moments(g)
    for m in _items(moments) if moments else []:
        if isinstance(m, LuaTable) and _s(m.get("kind")) == "alerted" and not truthy(m.get("hit")):
            waiting |= {_s(t) for t in _items(m.get("targets"))}        # kept alive until it has come
    for m in _items(moments) if moments else []:
        if not isinstance(m, LuaTable) or truthy(m.get("hit")):
            continue
        kind, name = _s(m.get("kind")), _s(m.get("name"))
        if kind == "alerted" and m.get("gw") is not None and not truthy(m.get("open")):
            continue
        if (kind, _s(m.get("key")) or name) in held:
            continue
        if kind == "alarm":
            g.pulses.append(("alarm", name))
        elif kind == "seen":
            g.pulses.append(("focus", name))
        elif kind == "sold":
            g.pulses.append(("sold", name))
        elif kind == "filmed":
            g.pulses.append(("filmed",))
        elif kind == "detected":
            g.detected.add(name)
        elif kind == "trespass":           # 0.503: that faction spots the player trespassing
            g.pulses.append(("spotted", name))
        # 0.440: something destroyed, someone turning hostile, the player boarding, someone entering a zone
        elif kind == "destroyed":
            # 0.495: not one a "spotted:" or "near:" moment still waits on
            # (sw_china20: guards killed for a "destroyed:" bonus loss before
            # any of them could see the player); a later pass kills them
            if name not in g.dead and name not in waiting:
                g.kill(name)
        elif kind == "killed":
            # 0.526: the player kills them (their hit noted first, as the port does)
            if name not in g.dead and name not in waiting:
                g.player_hits.append(name)
                g.kill(name)
        elif kind == "subdued":            # 0.606: the player takes them captive
            # (not one a subdue objective has yet to take: that takes them, after
            # they've had their run; 0.607, sw_china20's officer)
            later = {_s(t) for o in _items(_tbl(g.mission_globals().get("tFoundryObjectives")) or LuaTable())
                     if isinstance(o, LuaTable) and _s(o.get("kind")) == "subdue" and not truthy(o.get("done"))
                     for t in _items(o.get("targets"))}
            # 0.608: nor one an "unless" of something still to come names, for 3
            # passes (what it's for may wait on the capture itself)
            mg = g.mission_globals()
            due = sum(1 for tab, done in (("tFoundryOrders", "given"), ("tFoundryActions", "given"), ("tFoundryRadio", "said"))
                      for x in _items(_tbl(mg.get(tab)) or LuaTable())
                      if isinstance(x, LuaTable) and not truthy(x.get(done))
                      and any(isinstance(u, LuaTable) and _s(u.get("k")) == "subdued" and _s(u.get("a")) == name
                              for u in _items(_tbl(x.get("ul")) or LuaTable())))
            was, passes = g.held_captures.get(name, (None, 0))
            passes = passes + 1 if due == was else 1        # (3 passes with none of them coming)
            g.held_captures[name] = (due, passes)
            if due and passes <= 3:
                later.add(name)
            if name not in g.dead and name not in waiting | later:
                g.subdued.add(name)
        elif kind == "hostile":
            g.pulses.append(("hostile", name))
        elif kind == "boarded":
            g.pulses.append(("boarded", name))
        elif kind == "alerted":            # 0.594: a comrade's shout: at danger over the player, unseen
            for t in (_s(t) for t in _items(m.get("targets"))):
                if t not in g.dead and t not in g.subdued:
                    g.alerts[t] = (2.0, 6.0, False, 20.0, "nobody")
                    break
        elif kind == "entered":
            who = [_s(t) for t in _items(m.get("targets"))]
            if who and who[0] not in g.dead:
                g.enter(who[0], _s(m.get("zone")))


def _held_moments(g):
    """0.582: moments an order, action or radio line waits on with an "after"
    not yet happened: the player holds them until it has (in game he boards,
    or the car is wrecked, after the breach; fired at once they'd be skipped
    and never come again). {(kind, name)}."""
    glob = g.mission_globals()
    happened = _tbl(glob.get("tFoundryHappened"))
    done = set(_s(k) for k in happened.d.keys()) if happened else set()
    held = set()
    for t in ("tFoundryOrders", "tFoundryActions", "tFoundryRadio"):
        rows = _tbl(glob.get(t))
        for r in _items(rows) if rows else []:
            if not isinstance(r, LuaTable) or r.get("aw") is None:
                continue
            if f"{_s(r.get('aw'))}:{_s(r.get('an'))}" not in done:
                held.add((_s(r.get("when")), _s(r.get("after"))))
    return held


def _drive_leg(g, o):
    """0.583 (Lifeline): a deliver a timer with "route_m" times takes the
    route at its "test_speed" (g.LEG_SLOW[k]: that leg slower by so much)."""
    if truthy(o.get("legDriven")):
        return
    fails = _tbl(g.mission_globals().get("tFoundryFail"))
    for k, f in enumerate(_items(fails) if fails else [], 1):
        if not isinstance(f, LuaTable) or _s(f.get("kind")) != "timer" or f.get("route") is None:
            continue
        if _s(f.get("untilObj")) != _s(o.get("name")) or not truthy(f.get("armed")) or truthy(f.get("off")):
            continue
        o.set("legDriven", True)
        slow = g.LEG_SLOW.get(k, 1.0)
        secs = float(f.get("route")) / float(f.get("tspeed")) * slow
        # timed from the leg's start (its clock): the sim's own steps since aren't the drive
        spent = g.time - float(f.get("t0")) if f.get("t0") is not None else 0.0
        g.notes.append(f"[sim] leg {_s(f.get('leg'))}: {float(f.get('route')):g} m at "
                       f"{float(f.get('tspeed')) / slow:g} m/s, {secs:.0f} s from its start ({spent:.0f} s gone)")
        g.advance(max(0.5, secs - spent))
        return


def _active(g):
    act = _tbl(g.mission_globals().get("tFoundryActive"))
    if not act:
        return []
    out = []
    for k in sorted(act.d.keys(), key=str):
        o = act.get(k)
        if isinstance(o, LuaTable) and not truthy(o.get("done")) and o.get("waitFor") is None:
            out.append(o)
    return out


def _progress(g):
    return (len(g.notes), len(g.calls), g.time >= 0 and len(g.flags))


def play(g, stop=None):
    """Drive the running contract until it ends, stalls or `stop()` says.
    Returns None when it ended, else what it stalled on."""
    still = 0
    for _ in range(MAX_PASSES):
        if g.mission is None or "closed" in g.flags or "lose" in g.flags:
            return None
        if stop and stop():
            return None
        before = (len(g.notes), len(g.flags), len(g.calls))
        for o in _active(g):
            name = _s(o.get("name"))
            since = g.started.setdefault(name, g.time)
            if g.HOLD_BACK and truthy(o.get("hold")) and not any(f"complete: {name} shown again" in n for n in g.notes):
                continue                # 0.611: left until the end waits for it
            if g.time - since >= PACE:
                _act(g, o)
        _visit_moments(g)
        g.advance(2.0)
        if (len(g.notes), len(g.flags), len(g.calls)) == before and not any(
                g.time - g.started.get(_s(o.get("name")), g.time) < PACE + 2 for o in _active(g)):
            still += 1
            if still >= 4:
                break
        else:
            still = 0
    if g.mission is None or "closed" in g.flags:
        return None
    running = [f"{_s(o.get('name'))} ({_s(o.get('kind'))})" for o in _active(g)]
    waiting = []
    act = _tbl(g.mission_globals().get("tFoundryActive"))
    for k in (list(act.d.keys()) if act else []):
        o = act.get(k)
        if isinstance(o, LuaTable) and not truthy(o.get("done")) and o.get("waitFor") is not None:
            waiting.append(f"{_s(o.get('name'))} waits for {_s(o.get('waitFor'))}")
    what = ", ".join(running + waiting) or "no objective running"
    return what


# ---------------------------------------------------------------- one contract

class Contract:
    def __init__(self, asset_id, giver, play_map):
        self.id, self.giver, self.play_map = asset_id, giver, play_map


def contracts_in(scripts):
    """Every contract a build's scripts have: [(id, its source)], from the
    generated mission scripts."""
    out = []
    for key, src in scripts.items():
        m = re.search(r"^-- ([a-z0-9]+_(?:allies|china|mafia|sk)\d+): " + re.escape(GENERATED), src or "", re.M)
        if m:
            out.append((m.group(1), src))
    return sorted(out)


def _contract_rows(scripts):
    """foundry_contracts' rows: {id: {map, play, faction, number}}."""
    src = scripts.get(name_hash("foundry_contracts")) or ""
    rows = {}
    for m in re.finditer(r"\{ id = '([^']+)', map = '([^']*)', faction = '([^']*)', number = (\d+)(.*?)\},?$", src, re.M):
        play = re.search(r"play = '([^']+)'", m.group(5))
        rows[m.group(1)] = {"map": m.group(2), "faction": m.group(3), "number": int(m.group(4)),
                            "play": play.group(1) if play else None}
    return rows


def start(g, cid, rows):
    """Start a contract as its giver's yes does. Returns a problem or None."""
    row = rows.get(cid)
    q, f, n = MISSION_RE.match(cid).groups()
    g.scribble.update({"chapter": "%f" % 1, "SkipTo_Chapter": "%f" % 1})
    if row and row.get("play"):
        g.load_level(row["play"])
        if g.master.globals.get(f"foundry_Start_{cid}") is None:
            return f"foundry_contracts has no foundry_Start_{cid} on {row['play']}"
        g.invoke(g.master, f"foundry_Start_{cid}")
        if g.mission is None:
            said = g.scribble.get("foundry_map_start")
            return f"its script didn't start ({said or 'no start noted'})"
        return None
    # on a game map (SW): the mission's script straight away, as
    # DebugSkipToMission starts it there
    g.load_level(q if q in GAME_MAPS else "sw")
    util = g.new_state("util")
    g._run_in(util, "util_misc")
    seq = None
    fn = util.globals.get("util_MissionAssetNumToMissionSeqNum")
    if fn is not None:
        try:
            r = util.call_value(fn, [q, f, float(n)], 0)
            seq = r[0] if r else None
        except LuaError as e:
            return f"util_MissionAssetNumToMissionSeqNum: {e}"
    if seq is None:
        return f"not in the {f} {q} arc (util_misc)"
    g.scribble.update({"SkipTo_Map": q, "current_faction": f, f"current_{f}_mission": "%f" % float(seq),
                       "mission_accepted": "%f" % 1})
    g.master.globals["Utility_RunLuaScript"](None, cid)
    return None


def _results(g, cid, src_globals):
    """What a completed run must have done."""
    bad = []
    if "post_MissionComplete" not in g.flags:
        bad.append("never reached post_MissionComplete")
        return bad
    posts = [a[0] for n, a in g.calls if n == "Mail_Post"]
    deletes = [a[0] for n, a in g.calls if n == "Mail_Delete"]
    money = sum(a[0] for n, a in g.calls if n == "Player_AdjustMoney")
    unlocked = {str(a[0]).lower() for n, a in g.calls if n == "Shop_UnlockItem"}
    removed = {a[0] for n, a in g.calls if n == "Actor_Remove"}
    if money <= 0:
        bad.append("no payout (Player_AdjustMoney never paid; ContractFee in mission.ini?)")
    done = _s(src_globals.get("sFoundryDoneMail"))
    if done and done not in posts:
        bad.append(f"the follow-up mail {done} wasn't posted")
    for m in _items(src_globals.get("tFoundryDeleteMails")):
        if _s(m) not in deletes:
            bad.append(f"the mail {_s(m)} wasn't taken back")
    queued = {a[0] for n, a in g.calls if n == "Foundry_RemoveUnseen"}
    for r in _items(src_globals.get("tFoundryRemove")):
        tb = _tbl(r)
        a = _s(tb.get(1)) if tb else _s(r)
        if a not in removed and a not in queued and g.world.known and a.lower() in g.world.actors:
            bad.append(f"{a} wasn't removed")
        # 0.576: still told to follow, it would trail the player and never go unseen
        if g.ai_default.get(a) == "Follow" and a not in g.dead:      # a wreck or a body follows no one
            bad.append(f"{a} is to be removed but still has a Follow default after COMPLETE (it trails the player)")
    for u in _items(src_globals.get("tFoundryUnlocks")):
        if _s(u).lower() not in unlocked:
            bad.append(f"the shop item {_s(u)} wasn't unlocked")
    for i, r in enumerate(_items(src_globals.get("tFoundryRadio")), 1):
        if _s(r.get("when")) in ("unboarded", "held"):
            continue                    # (0.611: held: _held_run's) 0.593: a fallback for a board order that failed (here he boards)
        if not truthy(r.get("said")):
            bad.append(f"radio line {i} ({_s(r.get('when'))}{' ' + _s(r.get('after') or r.get('zone')) if r.get('after') or r.get('zone') else ''}) never came")
    for i, w in enumerate(_items(src_globals.get("tFoundryWaves")), 1):
        if _s(w.get("when")) != "held" and not truthy(w.get("loaded")):
            bad.append(f"wave {i} ({_s(w.get('layer'))}) never came")
    for i, o in enumerate(_items(src_globals.get("tFoundryOrders")), 1):
        if _s(o.get("when")) in ("unboarded", "held"):
            continue
        if not truthy(o.get("given")):
            bad.append(f"order {i} ({_s(o.get('act'))} to {_s(o.get('squad'))}) never given")
    for i, o in enumerate(_items(src_globals.get("tFoundryObjectives")), 1):
        if not truthy(o.get("done")):
            bad.append(f"main objective {_s(o.get('name'))} ({_s(o.get('kind'))}) not done")
    return bad


def _mail_problems(g):
    out = []
    if not g.world.emails:
        return out
    for n, a in g.calls:
        if n != "Mail_Post" or not a[0]:
            continue
        mail = g.world.emails.get(str(a[0]).lower())
        if mail is None:
            out.append(f"posts the mail {a[0]}, which emails.ini doesn't have")
            continue
        for part, key in zip(("subject", "body"), mail):
            if not key:
                out.append(f"the mail {a[0]} has no {part}")
            elif g.world.strings and not g.world.strings.get(key.lower()):
                out.append(f"the mail {a[0]}'s {part} ({key}) has no text: it shows blank")
    return sorted(set(out))


def _crew(props):
    """0.518: who a vehicle template or placed vehicle comes with: each
    RiderOccupant_X (not none), seated by its RiderType_X (driver, gunner,
    passenger), A to Z."""
    out = []
    for c in "abcdefghijklmnopqrstuvwxyz":
        occ = props.get(f"rideroccupant_{c}", "").strip()
        if occ and occ.lower() != "none":
            seat = props.get(f"ridertype_{c}", "passenger").strip().lower()
            out.append((seat if seat in ("driver", "gunner") else "passenger", occ))
    return out


def _names(globals_, world, made=()):
    """Names the contract's tables give that the build's layers don't have
    (0.517: or that the contract made as it ran: a squad's joiners)."""
    if not world.known:
        return []
    out = set()
    made = {m.lower() for m in made}

    def actor(n, what):
        if n and n.lower() not in world.actors and n.lower() not in made:
            out.add(f"{what} {n!r} isn't in the build's layers")

    def zone(n, what):
        if n and n.lower() not in world.zones:
            out.add(f"{what} zone {n!r} isn't in the build's layers")
    for tname in ("tFoundryObjectives", "tFoundryBonus"):
        for o in _items(globals_.get(tname)):
            what = f"objective {_s(o.get('name'))}"
            for t in _items(o.get("targets")):
                actor(_s(t), what + " target")
            actor(_s(o.get("vehicle")), what + " vehicle")
            # 0.475: a defend "post": its path, the vehicle back, what it films
            if (_s(o.get("veh")) or "").lower() != "player":      # 0.550: the player's vehicle, whichever
                actor(_s(o.get("veh")), what + " vehicle to go back to")
            actor(_s(o.get("wactor")), what + " \"watch\"")
            if o.get("pmark") is not None:
                actor(_s(o.get("pmark")), what + "'s post marker")
            pp = _s(o.get("ppath"))
            if pp and world.known and pp.lower() not in world.paths:
                out.add(f"{what}'s post path {pp!r} isn't in the build's layers (the mission's own layer, "
                        f"encounters/<id>.json, gets it from \"post\")")
            for k in ("zone", "dzone", "rzone"):
                zone(_s(o.get(k)), what)
    for i, f in enumerate(_items(globals_.get("tFoundryFail")), 1):
        for t in _items(f.get("targets")):
            actor(_s(t), f"fail condition {i} target")
        if _s(f.get("kind")) in ("leave", "escapes"):
            zone(_s(f.get("zone")), f"fail condition {i}")
        zone(_s(f.get("fzone")), f"fail condition {i}'s start")
    for tname, what in (("tFoundryRadio", "radio line"), ("tFoundryWaves", "wave"), ("tFoundryOrders", "order"),
                        ("tFoundryMusic", "music"), ("tFoundryWeather", "weather")):
        for i, r in enumerate(_items(globals_.get(tname)), 1):
            zone(_s(r.get("zone")), f"{what} {i}")
    # 0.594: who an "unless" asks about, and who an "alerted:" moment watches
    for tname, what in (("tFoundryRadio", "radio line"), ("tFoundryOrders", "order"), ("tFoundryActions", "action")):
        for i, r in enumerate(_items(globals_.get(tname)), 1):
            for u in _items(r.get("ul")):
                actor(_s(u.get("a")), f"{what} {i}'s \"unless\"")
    for m in _items(globals_.get("tFoundryMoments")):
        if _s(m.get("kind")) == "alerted":
            for t in _items(m.get("targets")):
                actor(_s(t), "\"alerted:\" watches")
    for i, o in enumerate(_items(globals_.get("tFoundryOrders")), 1):
        for m in _items(o.get("members")):
            actor(_s(m), f"order {i} member")
        if _s(o.get("act")) == "board" and not truthy(o.get("vplayer")):
            actor(_s(o.get("vehicle")), f"order {i} vehicle")
        if o.get("vexpect") is not None:
            actor(_s(o.get("vexpect")), f"order {i}'s \"expect\" vehicle")
        to = _s(o.get("to"))
        if to and _s(o.get("act")) == "path" and to.lower() not in world.paths:
            out.add(f"order {i}'s path {to!r} isn't in the build's layers")
        if to and _s(o.get("act")) == "move" and to.lower() not in world.paths and len(to) > 1:
            out.add(f"order {i}'s point set {to!r} isn't in the build's layers")
    # 0.508: a drive-in's path
    for i, a in enumerate(_items(globals_.get("tFoundryActions")), 1):
        dp = _s(a.get("path"))
        if dp and _s(a.get("act")) == "spawn" and world.known and dp.lower() not in world.paths:
            out.add(f"action {i}'s drive-in path {dp!r} isn't in the build's layers")
    for i, w in enumerate(_items(globals_.get("tFoundryWaves")), 1):
        layer = _s(w.get("layer"))
        if layer and layer.lower().strip("\\").split("\\")[-1] not in world.layers:
            out.add(f"wave {i}'s layer {layer!r} isn't in the build")
    for t in _items(globals_.get("tFoundryRemove")):
        actor(_s(_tbl(t).get(1)) if _tbl(t) else _s(t), "\"remove\"")
    return sorted(out)


def _code_problems(g, known_engine):
    out = []
    for name in sorted(g.stubbed_calls):
        if name in g.retail_defined:
            out.append(f"calls {name}, a function of a game script it didn't load")
        elif name not in known_engine:
            out.append(f"calls {name}, which the game doesn't have")
    out += [f"an event calls back {c}, which isn't defined" for c in sorted(g.missing_cbs)]
    out += [f"Lua error: {e}" for e in g.errors]
    out += [f"asks the game about a man who's gone: {c}" for c in sorted(g.gone_calls)]
    out += [f"touches a held filmer between 'held' and 'released': {c}" for c in sorted(g.film_touches)]
    # 0.565: a vehicle under a follow or drive order that never got a driver
    out += sorted({f"a driven or following vehicle has no driver: {m.group(1)}"
                   for n in g.notes for m in [re.search(r"board: no driver for (\S+) after", n)]
                   if m and m.group(1) in g.crewed})
    return out


class Report:
    def __init__(self, cid):
        self.id = cid
        self.problems, self.notes, self.steps = [], [], []

    @property
    def ok(self):
        return not self.problems


def _new_game(scripts, world, retail):
    return ContractGame(scripts, world, retail["called"], retail["defined"])


def _crew_due(g, note):
    """0.596: whether a vehicle in a crew note should have had who it lacks."""
    v = note.split()[1].rstrip(":")
    if " s into the chase" not in note:
        return True
    lost = {m.group(1) for n in g.notes for m in [re.search(rf"crew: {re.escape(v)}: its (\w+) .*not replaced", n)] if m}
    seats = g.crew_seats.get(v, set())
    return any(s in seats and s not in lost for s, short in (("driver", "driver none"), ("gunner", "gunners 0")) if short in note)


def _lost_markers(cid, scripts, world):
    """0.592: the markers the build makes for a contract's orders and posts
    (a follow's, a wing's, a post's, a drop's) that its script names and the
    built layers don't have: without it a follower drives at the player
    (Lifeline's second aid truck, its layer "unnamed")."""
    if not world.known:
        return []
    text = scripts.get(name_hash(cid)) or ""
    if isinstance(text, (bytes, bytearray)):
        text = text.decode("latin-1")
    names = set(re.findall(r"""["'](foundry_(?:follow|wing|post|watch|drop)_%s_[0-9_]+)["']""" % re.escape(cid.lower()), text))
    return [f"marker {n!r} isn't in the build's layers by that name: what drives to it has nowhere to go"
            for n in sorted(names) if n.lower() not in world.actors]


def test_contract(cid, scripts, world, retail, rows, stall_drops=False):
    """One contract: started, played to completion, then a failure run for
    each fail condition. Returns a Report. stall_drops (0.522): every drop's
    path stalls, as Gaza's did when its paths weren't loaded; each must still
    land (its MoveToActor fallback)."""
    rep = Report(cid)
    rep.problems += _lost_markers(cid, scripts, world)
    g = _new_game(scripts, world, retail)
    g.STALL_DROPS = stall_drops
    g.FOLLOW_DRIVE = True               # 0.578: following ground vehicles drive (drive_problems)
    g.AIR_FLY = True                    # 0.580: aircraft fly (air_problems)
    err = start(g, cid, rows)
    if err:
        rep.problems.append(f"start: {err}")
        rep.problems += _code_problems(g, retail["engine"])
        return rep
    g.advance(5.0)
    if "post_InitialNotifications" not in g.flags:
        rep.problems.append("its objectives never started (post_InitialNotifications wasn't called)")
    mg = dict(g.mission_globals()) if g.mission else {}
    stalled = play(g)
    if stalled:
        rep.problems.append(f"stalled at {stalled}; last steps: {' | '.join(n.split(': ', 1)[-1] for n in g.notes[-4:])}")
    elif "lose" in g.flags:
        rep.problems.append(f"failed on its own: {' | '.join(n.split(': ', 1)[-1] for n in g.notes[-3:])}")
    else:
        g.advance(10.0)
        rep.problems += _results(g, cid, mg)
        row = rows.get(cid)
        if row and row.get("play") and g.scribble.get(f"foundry_done_{cid}") is None:
            rep.problems.append("done, but foundry_contracts didn't note it (foundry_done_" + cid + ")")
    if stall_drops:
        rep.problems += _stalled_drops(g)
    rep.problems += g.drive_problems()
    rep.problems += g.air_problems()         # 0.580: wingmen apart and off the ground
    # 0.580: a remove action's "check_zone" still holding a named object (a
    # wreck in the lane a vehicle has to drive out by)
    rep.problems += [m.group(0) for m in (re.search(r"remove: zone \S+ NOT clear: .*", n) for n in g.notes) if m]
    # 0.588: a runner getting further from the end of his oneway path (Tunnel Rat)
    # 0.596: a chasing vehicle still short of its driver or gunner 8 s in (one killed or taken captive aside)
    rep.problems += [m.group(0) for m in (re.search(r"crew: \S+( \d+ s into the chase: (driver none|.*gunners 0).*|.* could NOT be made"
                                                    r"|: NO \w+ after .*)", n) for n in g.notes) if m and _crew_due(g, m.group(0))]
    rep.problems += [m.group(0) for m in (re.search(r"flee: \S+ (turned back|circling): .*", n) for n in g.notes) if m]
    rep.problems += _boarded_by_npc(mg)
    if "post_MissionComplete" in g.flags:
        for v in _must_arrive(g, mg):
            if not _arrived(g, v):
                rep.problems.append(f"{v}: its path order says \"must_arrive\", and it never arrived "
                                    f"({'destroyed' if v in g.dead else 'still driving'} at COMPLETE)")
    rep.problems += [m.group(0)[6:] for m in (re.search(r"\[sim\] deliver exit: .*", n) for n in g.notes) if m]
    rep.problems += _mail_problems(g)
    rep.problems += _civilian_followers(mg, world)
    rep.problems += _names(mg, world, g.spawned)
    rep.problems += _code_problems(g, retail["engine"])
    if g.missing_text:
        rep.notes.append("text it asks for that the build doesn't have: " + ", ".join(sorted(g.missing_text)[:6]))
    rep.steps = [n.split(": ", 1)[-1] if n.startswith("mission ") else n for n in g.notes]
    paid = sum(a[0] for n, a in g.calls if n == "Player_AdjustMoney")
    rep.steps.append(f"[sim] {g.time:.0f} s; paid {paid:,.0f}; mails "
                     + (", ".join(str(a[0]) for n, a in g.calls if n == "Mail_Post") or "none")
                     + "; unlocked " + (", ".join(str(a[0]) for n, a in g.calls if n == "Shop_UnlockItem") or "none")
                     + "; level " + str(g.level))
    rep.problems += g.with_problems
    rep.problems += _standing_run(cid, mg, scripts, world, retail, rows)
    rep.problems += _guard_run(cid, mg, scripts, world, retail, rows)
    rep.problems += _gunner_run(cid, mg, scripts, world, retail, rows)
    rep.problems += _card_problems(g, mg)
    rep.problems += _alive_run(cid, mg, scripts, world, retail, rows)
    rep.problems += _paused_run(cid, scripts, world, retail, rows)
    rep.problems += _held_run(cid, mg, scripts, world, retail, rows)
    # each fail condition on a run of its own
    for i, f in enumerate(_items(mg.get("tFoundryFail")), 1):
        rep.problems += _fail_run(cid, i, scripts, world, retail, rows, rep)
        if isinstance(f, LuaTable) and _s(f.get("kind")) == "timer" and f.get("route") is not None:
            rep.problems += _slow_leg(cid, i, f, scripts, world, retail, rows, rep)
    timed = {_s(f.get("leg")) for f in _items(mg.get("tFoundryFail"))
             if isinstance(f, LuaTable) and f.get("route") is not None}
    rep.problems += [f"leg {m.group(1)} at its test_speed: missed ({m.group(2)})"
                     for m in (re.search(r"leg (.+?): (limit .* run out.*)", n) for n in g.notes)
                     if m and m.group(1) in timed]
    return rep


def _slow_leg(cid, i, f, scripts, world, retail, rows, rep):
    """0.583 (Lifeline): a timed leg driven at half its test_speed must be
    missed; made, its clock isn't brisk."""
    g = _new_game(scripts, world, retail)
    g.LEG_SLOW = {i: 2.0}
    if start(g, cid, rows):
        return []
    g.advance(5.0)
    play(g)
    leg = _s(f.get("leg"))
    route, speed, secs = float(f.get("route")), float(f.get("tspeed")), float(f.get("seconds"))
    if not any(f"leg {leg}: limit" in n and "run out" in n for n in g.notes):
        made = [n.split(": ", 1)[-1] for n in g.notes if f"leg {leg}: limit" in n]
        return [f"leg {leg}: made at half its test_speed ({route:g} m at {speed / 2:g} m/s, "
                f"{2 * route / speed:.0f} s, limit {secs:g} s): not brisk"
                + (f" [{made[0]}]" if made else " (never timed: its deliver never came at half speed)")]
    rep.notes.append(f"leg {leg}: at {speed:g} m/s {route / speed:.0f} s of {secs:g} s; missed at half speed")
    return []


def _civilian_followers(mg, world):
    """0.587 (Gaza's Tunnel Rat: hostages placed from template_civ_prisoner
    kept running back to their cell): an escort's targets and a follow
    order's followers whose built aiType is civilian. The game's civilian AI
    flees home under fire, so they don't stay with the player; "aiType":
    "general" in their "set" keeps them. The model can't show it: static."""
    ai = getattr(world, "aitypes", {})
    if not ai:
        return []
    seen, out = set(), []
    def look(who, what):
        for t in who:
            k = _s(t).lower()
            got = ai.get(k)
            if got and got[0] == "civilian" and (k, what) not in seen:
                seen.add((k, what))
                out.append(f"{what}: {_s(t)} has the civilian AI (aiType civilian, model {got[1] or '?'}): "
                           f"it runs home under fire instead of following; give it \"set\": {{\"aiType\": \"general\"}}")
    for t in ("tFoundryObjectives", "tFoundryBonus"):
        for o in _items(_tbl(mg.get(t)) or LuaTable()):
            if isinstance(o, LuaTable) and _s(o.get("kind")) == "escort":
                look(_items(o.get("targets")), f"escort {_s(o.get('name'))}")
    for i, o in enumerate(_items(_tbl(mg.get("tFoundryOrders")) or LuaTable()), 1):
        if isinstance(o, LuaTable) and _s(o.get("act")) == "follow":
            look(_items(o.get("members")) if o.get("members") is not None else _items(o.get("targets")), f"order {i} (follow)")
    # 0.590 (Gaza's Sanctuary: a courier ran in circles at the market's west end
    # before making for his motorcycle): one an "escapes" fail watches, sent
    # down a path, panics with the civilian AI instead of running it
    flee = set()
    for f in _items(_tbl(mg.get("tFoundryFail")) or LuaTable()):
        if isinstance(f, LuaTable) and _s(f.get("kind")) == "escapes":
            flee |= {_s(t).lower() for t in _items(f.get("targets"))}
    for i, o in enumerate(_items(_tbl(mg.get("tFoundryOrders")) or LuaTable()), 1):
        if isinstance(o, LuaTable) and _s(o.get("act")) == "path":
            who = _items(o.get("members")) if o.get("members") is not None else _items(o.get("targets"))
            if o.get("squad") is not None and not who:
                who = [o.get("squad")]
            for t in who:
                k = _s(t).lower()
                got = ai.get(k)
                if k in flee and got and got[0] == "civilian" and (k, "flee") not in seen:
                    seen.add((k, "flee"))
                    out.append(f"order {i} (path {_s(o.get('to'))}): runner {_s(t)} has the civilian AI (aiType civilian, "
                               f"model {got[1] or '?'}): it panics under fire (runs in circles, or home) instead of "
                               f"running its path; give it \"set\": {{\"aiType\": \"general\"}}")
    return out


def _path_len(pts):
    return sum(((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5 for a, b in zip(pts, pts[1:]))


def _standers(g):
    """0.602: who the standing watch looks at: escapes and verify targets."""
    if g.mission is None:
        return set()
    return {_s(w.get("a")) for w in _items(_tbl(g.mission_globals().get("tFoundryStops")) or LuaTable())
            if isinstance(w, LuaTable)} - {v for v in getattr(g.world, "vehicles", {})}


def _card_problems(g, mg, alive=False):
    """0.603: every Deck card a contract verified: its screen not taken over, and
    its bounty (double alive) paid exactly once, before the completion screen."""
    if "post_MissionComplete" not in g.flags:
        return []
    due = Counter()
    for name in ("tFoundryObjectives", "tFoundryBonus"):
        for o in _items(_tbl(mg.get(name)) or LuaTable()):
            if isinstance(o, LuaTable) and o.get("rank") is not None and truthy(o.get("done")):
                n = float(o.get("cardpay") or 0) * (2 if alive else 1)
                if n > 0:
                    due[n] += int(float(o.get("down") or 0))
    out = list(g.screens_cut)
    # 0.611 (PIJ 3): the lines for the end come once the last card's screen has closed
    said = [i for i, n in enumerate(g.notes) if "complete: the lines for the end" in n]
    shut = [i for i, n in enumerate(g.notes) if re.search(r"verify screen: \S+ (closed|cut short|WARNING)", n)]
    if said and shut and said[0] < shut[-1]:
        out.append("its lines for the end started before the last verify screen closed")
    paid = Counter()
    for n, a in g.calls:
        if n == "Desktop_BeginWinSequence":
            break
        if n == "Player_AdjustMoney":
            paid[a[0]] += 1
    out += [f"a Deck card's bounty of {n:,.0f} was paid {paid[n]} times before the completion screen, not {want}"
            for n, want in due.items() if paid[n] != want]
    return out


def _paused_run(cid, scripts, world, retail, rows):
    """0.609: the contract played again, the pause menu opened as its completion
    screen is asked for: the screen never comes, nor its callback, and the
    contract must still end, once."""
    g = _new_game(scripts, world, retail)
    g.PAUSE_AT_END = True
    if start(g, cid, rows):
        return []                   # (the plain run says why)
    g.advance(5.0)
    play(g)
    if "win" not in g.flags:
        return []
    g.advance(15.0)
    if "post_MissionComplete" not in g.flags:
        return ["paused as its completion screen was asked for: the screen never came and the contract never ended"]
    n = sum("end screen: win closed" in x for x in g.notes)
    return [] if n == 1 else [f"paused as its completion screen was asked for: it ended {n} times, not once"]


def _held_run(cid, mg, scripts, world, retail, rows):
    """0.611: a contract with a "hold_completion" bonus, played again with the main
    objectives done first (Tunnel Rat's ace verified, the hostages still
    inside): the player is told what the end waits for, and it ends once that's done."""
    if not any(isinstance(o, LuaTable) and truthy(o.get("hold")) for o in _items(_tbl(mg.get("tFoundryBonus")) or LuaTable())):
        return []
    g = _new_game(scripts, world, retail)
    g.HOLD_BACK = True
    if start(g, cid, rows):
        return []                   # (the plain run says why)
    g.advance(5.0)
    mine = dict(g.mission_globals()) if g.mission else {}
    stalled = play(g)
    what = "with its held bonus left to the end"
    if stalled or "lose" in g.flags:
        return [f"{what}: {'stalled at ' + stalled if stalled else 'failed on its own'}; "
                f"last steps: {' | '.join(n.split(': ', 1)[-1] for n in g.notes[-3:])}"]
    g.advance(10.0)
    waited = {m.group(1) for m in (re.search(r"complete: waiting for bonus (\S+)", n) for n in g.notes) if m}
    out = [f"{what}: the end waited for {n} and the player wasn't told" for n in sorted(waited)
           if not any(f"complete: {n} shown again" in x for x in g.notes)]
    out += [f"{what}: radio line {i} (held {_s(r.get('after'))}) never came" for i, r in enumerate(_items(mine.get("tFoundryRadio")), 1)
            if _s(r.get("when")) == "held" and _s(r.get("after")) in waited and not truthy(r.get("said"))]
    return out + [f"{what}: {p}" for p in _card_problems(g, mine)]


def _alive_run(cid, mg, scripts, world, retail, rows):
    """0.603: a contract with a Deck card, played again with him taken alive and
    flown out (the plain run kills and photographs him)."""
    if not any(isinstance(o, LuaTable) and o.get("rank") is not None
               for t in ("tFoundryObjectives", "tFoundryBonus") for o in _items(_tbl(mg.get(t)) or LuaTable())):
        return []
    g = _new_game(scripts, world, retail)
    g.TAKE_ALIVE = True
    if start(g, cid, rows):
        return []                   # (the plain run says why)
    g.advance(5.0)
    mine = dict(g.mission_globals()) if g.mission else {}
    stalled = play(g)
    if stalled or "lose" in g.flags:
        return [f"with its Deck card taken alive: {'stalled at ' + stalled if stalled else 'failed on its own'}; "
                f"last steps: {' | '.join(n.split(': ', 1)[-1] for n in g.notes[-3:])}"]
    g.advance(10.0)
    return [f"with its Deck card taken alive: {p}" for p in _card_problems(g, mine, True)]


def _standing_run(cid, mg, scripts, world, retail, rows):
    """0.602: a contract with someone it names (escapes, verify) sent down a
    oneway path, played again with each losing his command half way, and his
    board order once: he must still get there, and aboard."""
    named = {_s(w.get("a")) for w in _items(_tbl(mg.get("tFoundryStops")) or LuaTable()) if isinstance(w, LuaTable)}
    runs = [o for o in _items(_tbl(mg.get("tFoundryOrders")) or LuaTable())
            if isinstance(o, LuaTable) and _s(o.get("act")) == "path" and truthy(o.get("oneway")) and o.get("pts") is not None
            and named & ({_s(t) for t in _items(o.get("members"))} - set(getattr(world, "vehicles", {})))]
    if not runs:
        return []
    out = []
    for wedge in (False, True):     # 0.608: and once wedged against something half way (a big mod's target, at a bench)
        g = _new_game(scripts, world, retail)
        g.RUN_PATHS, g.RUN_WEDGE = True, wedge
        if start(g, cid, rows):
            return []               # (the plain run says why)
        g.advance(5.0)
        play(g)
        out += g.runs_stuck
    return out


def _guard_run(cid, mg, scripts, world, retail, rows):
    """0.605 (sw_china20's guards said to be attacking, and never did): each
    guarded zone with named guards, on a run of its own: the player goes in
    seen and stays. Every guard must be on the player within 3 s of turning
    hostile and still 10 s later, and back on what he was on at the stand-down."""
    out = []
    for i, a in enumerate(_items(_tbl(mg.get("tFoundryActions")) or LuaTable()), 1):
        if not isinstance(a, LuaTable) or _s(a.get("act")) != "zones" or not truthy(a.get("guard")) or truthy(a.get("gfaction")):
            continue
        g = _new_game(scripts, world, retail)
        g.GUARD_AI = True
        if start(g, cid, rows) or not g.mission:
            return []               # (the plain run says why)
        g.advance(5.0)
        mine = g.mission_globals()
        act = _items(mine.get("tFoundryActions"))[i - 1]
        act.set("delay", None)
        g.invoke(g.mission, "foundry_Action", act)
        zone = _s(_items(a.get("zones"))[0])
        post = _tbl(mine.get("tFoundryGuardPost"))
        names = [_s(k) for k in post.d] if post else []
        men = [n for n in names if (not world.known or n.lower() in world.actors or n in g.spawned) and n not in g.removed]
        if not men:
            continue
        # the squads' placed men (one zone's squads together: the contract names them all)
        alone = {_s(m) for m in _items(a.get("gmembers"))}
        for j, q in enumerate(_items(a.get("gsquads"))):
            key = f"{_s(q.get(1))}:{_s(q.get(2))}"
            g.squads[key] = [n for n in men if n not in alone] if j == 0 else []
        before = {n: g.guard_on(n) for n in men}
        g.advance(2.0)
        g.sees |= set(men)
        g.enter("player0", zone)
        g.advance(float(a.get("gwarn") or 0) + 6.0)
        if "lose" in g.flags or truthy(mine.get("bFoundryOver")):
            continue                # (being seen there ends this one)
        for wait, when in ((0.0, "3 s after turning hostile"), (10.0, "10 s later")):
            g.advance(wait)
            for n in men:
                if n in g.dead or n in g.subdued:
                    continue
                cmd, at = g.guard_on(n)
                if (cmd, at) != ("attack", "player0"):
                    out.append(f"guarded zone {zone}: {n} isn't attacking the player {when} (he's on {cmd} {at or ''})".rstrip())
                elif g.grudge_until.get(n, 0) < g.time:
                    out.append(f"guarded zone {zone}: {n}'s grudge against the player has run out {when}")
        if out or truthy(mine.get("bFoundryOver")):
            continue
        g.leave("player0", zone)
        g.advance(float(a.get("gcalm") or 0) + 4.0)
        last = _tbl(mine.get("tFoundryOrderOf"))
        for n in men:
            o = last.get(n) if last else None
            if n in g.dead or n in g.subdued:
                continue
            if g.guard_on(n)[0] == "attack" and not (isinstance(o, LuaTable) and _s(o.get("act")) == "attack"):
                out.append(f"guarded zone {zone}: {n} still attacks after the stand-down")
            elif o is None and g.guard_on(n) != before[n]:
                out.append(f"guarded zone {zone}: {n} was on {before[n][0]} {before[n][1] or ''} and is on "
                           f"{g.guard_on(n)[0]} after the stand-down")
    return out


def _gunner_run(cid, mg, scripts, world, retail, rows):
    """0.606 (The Exchange: the gunners of the chasing vehicles never fired: an
    Attack given to a vehicle isn't its gunner's): each pursue and each drop
    that attacks, on a run of its own. Every living man at a gun must be on the
    target, with his grudge, 8 s in and 10 s later."""
    out = []
    for i, a in enumerate(_items(_tbl(mg.get("tFoundryActions")) or LuaTable()), 1):
        act = _s(a.get("act")) if isinstance(a, LuaTable) else None
        if act not in ("pursue", "drop") or (act == "drop" and not truthy(a.get("attack"))) \
                or (act == "pursue" and _s(a.get("target")) not in (None, "player0")):
            continue
        g = _new_game(scripts, world, retail)
        g.GUARD_AI = True
        if start(g, cid, rows) or not g.mission:
            return []               # (the plain run says why)
        g.advance(3.0)
        mine = g.mission_globals()
        row = _items(mine.get("tFoundryActions"))[i - 1]
        row.set("delay", None)
        g.invoke(g.mission, "foundry_Action", row)
        for wait, when in ((8.0, "8 s in"), (10.0, "18 s in")):
            g.advance(wait)
            if truthy(mine.get("bFoundryOver")):
                break
            on = {_s(v) for v in (_items(row.get("list")) if act == "pursue" and row.get("list") else [])} or {_s(a.get("vehicle"))}
            for who, v in sorted(g.riding.items()):
                if v not in on or g.seats.get(who) != "gunner" or {who, v} & (g.dead | g.removed | g.subdued):
                    continue
                cmd, at = g.guard_on(who)
                if (cmd, at) != ("attack", "player0"):
                    out.append(f"{act} (action {i}): {who}, the gunner of {v}, isn't attacking the player {when} "
                               f"(he's on {cmd} {at or ''})".rstrip())
                elif g.grudge_until.get(who, 0) < g.time:
                    out.append(f"{act} (action {i}): {who}, the gunner of {v}, has no grudge against the player {when}")
    return out


def _must_arrive(g, mg=None):
    """0.591: the vehicles of given path orders with "must_arrive"."""
    out = []
    if mg is None:
        mg = g.mission_globals() if g.mission is not None else {}
    for o in _items(_tbl(mg.get("tFoundryOrders")) or LuaTable()):
        if isinstance(o, LuaTable) and _s(o.get("act")) == "path" and truthy(o.get("mustarrive")) and truthy(o.get("given")):
            out += [_s(t) for t in (_items(o.get("members")) or _items(o.get("targets")))]
    return out


def _arrived(g, v):
    return any(f"drive: {v} arrived" in n or f"moment: arrived {v}" in n for n in g.notes)


def _boarded_by_npc(mg):
    """0.590 (Crossroads' getaway, Sanctuary's bike): "boarded:<vehicle>" is the
    PLAYER getting in (Event_AiInNamedVehicle on player0); keyed to a vehicle
    an NPC board order puts someone in, it never comes when he does."""
    boards = {}
    for i, o in enumerate(_items(_tbl(mg.get("tFoundryOrders")) or LuaTable()), 1):
        if isinstance(o, LuaTable) and _s(o.get("act")) == "board" and not truthy(o.get("vplayer")) and o.get("vehicle"):
            who = [_s(t) for t in (_items(o.get("members")) or _items(o.get("targets")))] or [_s(o.get("squad"))]
            boards.setdefault(_s(o.get("vehicle")).lower(), (i, who))
    out = []
    for m in _items(_tbl(mg.get("tFoundryMoments")) or LuaTable()):
        if isinstance(m, LuaTable) and _s(m.get("kind")) == "boarded" and _s(m.get("name")).lower() in boards:
            i, who = boards[_s(m.get("name")).lower()]
            v = _s(m.get("name"))
            out.append(f"boarded:{v} is the player getting in, not {', '.join(who)} (order {i} boards them): "
                       f"it never comes when they do; key on aboard:{who[0]}:{v}")
    return out


def _stalled_drops(g):
    """0.522 (--stall-drops): each drop whose vehicle was there landed, and
    where it ended (from its marker, the player)."""
    out = []
    for a in _items(g.mission_globals().get("tFoundryActions")):
        if _s(a.get("act")) != "drop":
            continue
        v = _s(a.get("vehicle"))
        if not (v in g.spawned or (v or "").lower() in g.world.actors) or v in g.dead:
            continue
        mark = _s(a.get("dmark"))
        where = f"{g.distance(v, mark):.0f} m from {mark}, {g.distance(v, 'player0'):.0f} m from the player"
        if not a.get("landed"):
            out.append(f"drop {v}: its path stalled and it never landed ({where})")
        else:
            g.notes.append(f"[sim] drop {v} landed with its path stalled, {where}")
    return out


def _fail_run(cid, i, scripts, world, retail, rows, rep):
    g = _new_game(scripts, world, retail)
    if start(g, cid, rows):
        return []
    g.advance(5.0)

    def cond():
        t = _tbl(g.mission_globals().get("tFoundryFail"))
        return t.get(i) if t else None

    def armed():
        f = cond()
        return f is not None and truthy(f.get("armed"))
    play(g, stop=armed)
    f = cond()
    if f is None or not truthy(f.get("armed")):
        rep.notes.append(f"fail condition {i} ({_s(f.get('kind')) if f else '?'}) was never armed in a full run")
        return []
    kind = _s(f.get("kind"))
    targets = [_s(t) for t in _items(f.get("targets"))]
    if kind == "dies":
        g.kill(targets[0])
    elif kind == "alarm":
        g.pulses.append(("alarm", targets[0]))
    elif kind == "hostile":
        g.pulses.append(("hostile", targets[0]))
    elif kind == "attacked":
        g.player_hits.append(targets[0])
        g.advance(1)
    elif kind == "spotted":
        g.pulses.append(("spotted", _s(f.get("faction"))))
    elif kind == "escapes":
        # 0.504: he gets free first (a captive doesn't escape), into the "aboard" vehicle if it names one
        g.subdued.discard(targets[0])
        g.passengers.discard(targets[0])
        if f.get("aboard"):
            g.passengers.add(targets[0])
            g.riding[targets[0]] = _s(f.get("aboard"))
        g.enter(targets[0], _s(f.get("zone")))
    elif kind == "timer":
        g.advance(float(f.get("seconds") or 0) + 5)
    elif kind == "leave":
        g.enter("player0", _s(f.get("zone")))
        g.leave("player0", _s(f.get("zone")))
    elif kind == "casualties":             # 0.440: one more dies than may
        kinds = [_s(k) for k in _items(f.get("kinds"))]
        for _ in range(int(float(f.get("most") or 0)) + 1):
            g.pulses.append(("odf", kinds[0]))
            g.advance(1.0)
    g.advance(5.0)
    lose = _s(f.get("lose")) if f.get("lose") else None
    if lose:
        # 0.440: it loses a bonus objective, and the contract goes on
        if "lose" in g.flags:
            return [f"fail condition {i} ({kind}) should lose bonus {lose}, but the contract failed"]
        bonus = [o for o in _items(_tbl(g.mission_globals().get("tFoundryBonus"))) if _s(o.get("name")) == lose]
        if not bonus or not truthy(bonus[0].get("lost")):
            return [f"fail condition {i} ({kind}) happened, but bonus {lose} wasn't lost"]
        return [f"fail run {i} ({kind}): {p}" for p in _code_problems(g, retail["engine"])]
    if "lose" not in g.flags:
        return [f"fail condition {i} ({kind}) happened, but the contract didn't fail"]
    return [f"fail run {i} ({kind}): {p}" for p in _code_problems(g, retail["engine"])]


def retail_names(scripts_retail):
    """The game's Lua: names its scripts define, and those they call that no
    script defines (the engine's own functions)."""
    defined, called = set(), set()
    for src in scripts_retail.values():
        try:
            d, c, cb = luacheck.names(src)
        except Exception:
            continue
        defined |= set(d)
        called |= {n for n, _ in c} | {n for n, _ in cb}
    engine = (called - defined) | set(luacheck.PLUGIN_COMMANDS)
    return {"defined": defined, "called": called, "engine": engine}


def _report_lines(cid, rep, verbose):
    out = [f"{'ok ' if rep.ok else 'BAD'} {cid}" + ("" if rep.ok else f": {len(rep.problems)} problem(s)")]
    out += [f"    {p}" for p in rep.problems]
    out += [f"    note: {n}" for n in rep.notes]
    if verbose:
        out += [f"      {s}" for s in rep.steps]
    return out


def _one(cid, scripts, world, names, rows, stall_drops, verbose):
    try:
        rep = test_contract(cid, scripts, world, names, rows, stall_drops=stall_drops)
    except Exception as e:          # the harness's own trouble: reported, not hidden
        rep = Report(cid)
        rep.problems.append(f"the test itself broke: {type(e).__name__}: {e}")
    return rep.ok, _report_lines(cid, rep, verbose)


_W = {}


def _worker_init(build, retail):
    scripts = built_scripts(build)
    base = built_scripts(retail) if retail else scripts
    _W.update(scripts=scripts, world=BuildWorld.read(build), rows=_contract_rows(scripts),
              names=retail_names({k: v for k, v in base.items() if GENERATED not in (v or "")}))


def _worker_one(args):
    cid, stall_drops, verbose = args
    return cid, _one(cid, _W["scripts"], _W["world"], _W["names"], _W["rows"], stall_drops, verbose)


def _play_all(build, retail, cids, stall_drops, verbose, jobs, scripts, world, names, rows):
    """0.568: {cid: (ok, lines)}, across `jobs` worker processes when more
    than one contract is to play (each worker reads the build once); in
    this process otherwise, or if the workers can't start."""
    out = {}
    if jobs > 1 and len(cids) > 1:
        try:
            from concurrent.futures import ProcessPoolExecutor
            with ProcessPoolExecutor(max_workers=min(jobs, len(cids)), initializer=_worker_init,
                                     initargs=(str(build), str(retail) if retail else None)) as ex:
                for cid, res in ex.map(_worker_one, [(c, stall_drops, verbose) for c in cids]):
                    out[cid] = res
            return out
        except Exception as e:          # (a worker that can't start: played here instead)
            print(f"(test-contracts: worker processes failed, {type(e).__name__}: {e}; playing them here)")
            out = {}
    for cid in cids:
        out[cid] = _one(cid, scripts, world, names, rows, stall_drops, verbose)
    return out


def _toolkit_digest():
    """The whole toolkit's code (from the .pyz too) and its version: any
    change to it plays every contract again."""
    import hashlib
    import pkgutil
    import sys
    from . import __version__
    h = hashlib.sha256(__version__.encode())
    pkg = sys.modules[__package__]
    for info in sorted(pkgutil.walk_packages(pkg.__path__, ""), key=lambda i: i.name):
        rel = info.name.replace(".", "/") + ("/__init__.py" if info.ispkg else ".py")
        try:
            h.update(rel.encode() + (pkgutil.get_data(__package__, rel) or b""))
        except OSError:
            h.update(b"?" + rel.encode())
    return h.hexdigest()


def contract_key(cid, scripts, world, rows, names, ids, opts):
    """0.568: a hash of everything one contract's run reads, erring wide: every
    script but the other contracts' own mission scripts; everything the
    stand-in reads of the world (BuildWorld: every object's name, type,
    vehicle and crew, the zones, paths, squads, layers, text, mission.ini and
    mails), and the placed positions too (unread today), but for objects on
    the other contracts' own layers; the game's script names, foundry_contracts'
    rows, the options and the whole toolkit's code."""
    import hashlib
    h = hashlib.sha256()

    def add(*parts):
        for p in parts:
            h.update(repr(p).encode("utf-8", "replace"))
            h.update(b"\0")
    others = {i for i in ids if i != cid}
    other_hashes = {name_hash(i) for i in others}

    def theirs(layer):
        return any(layer == o or layer.startswith(o + "_") for o in others) and not (
            layer == cid or layer.startswith(cid + "_"))
    add(_toolkit_digest(), cid, opts)
    for k in sorted(scripts):
        if k not in other_hashes:
            add(k, scripts[k])
    for n in sorted(world.actors):
        lay = world.obj_layer.get(n, "")
        if theirs(lay):
            add("name", n)
        else:
            add("obj", n, lay, world.placed.get(n), world.vehicles.get(n), world.crews.get(n), world.types.get(n),
                getattr(world, "aitypes", {}).get(n))
    add(sorted(world.crews.items()), sorted(world.types.items()), sorted(world.vehicles.items()))
    add(sorted(world.zones), sorted(world.paths), sorted(world.squads), sorted(world.layers))
    add(sorted(world.strings.items()), world.mission_ini, repr(world.emails))
    add(sorted((k, sorted(v)) for k, v in names.items()))
    add(sorted((k, sorted(v.items())) for k, v in rows.items()))
    return h.hexdigest()


class _ResultCache:
    """0.568: passes only, by key; a failure is never kept, so it is always
    played again. One json file in the build cache's folder."""

    def __init__(self, folder=None):
        import json
        import os
        from . import buildcache
        folder = folder or buildcache.default_folder()
        self.path = Path(folder) / "contract-results.json" if folder else None
        self.data, self.new = {}, {}
        if self.path and self.path.is_file():
            try:
                self.data = json.loads(self.path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                self.data = {}

    def get(self, key):
        v = self.data.get(key)
        return list(v) if isinstance(v, list) and v and v[0].startswith("ok ") else None

    def put(self, key, lines):
        self.new[key] = lines

    def save(self):
        import json
        if not self.path or not self.new:
            return
        self.data.update(self.new)
        if len(self.data) > 4000:           # oldest out (insertion order)
            self.data = dict(list(self.data.items())[-4000:])
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.data), encoding="utf-8")
            tmp.replace(self.path)
        except OSError:
            pass


def run(build, retail=None, only=None, side=True, map_=None, verbose=False, stall_drops=False,
        use_cache=False, cache_dir=None, jobs=1):
    """Test every contract in a build. build: its output folder; retail: the
    game's DATAxbox (for its scripts' names; default: the build's own
    archives). Returns (problem count, report lines)."""
    scripts = built_scripts(build)
    base = built_scripts(retail) if retail else scripts
    names = retail_names({k: v for k, v in base.items() if GENERATED not in (v or "")})
    world = BuildWorld.read(build)
    rows = _contract_rows(scripts)
    lines, bad = [], 0
    found = contracts_in(scripts)
    have = {cid for cid, _ in found}
    picked = 0
    # 0.547: a contract foundry_contracts lists with no script at all (the
    # build skipped it: an objective it took for unfinished) starts in game
    # with nothing: a problem, not a silent pass. A script of the mod's own
    # (scripts/<id>.lua) isn't generated, so isn't tested, only noted.
    for cid in sorted(rows):
        if cid in have or (only and not any(re.fullmatch(p.replace("*", ".*"), cid) for p in only)):
            continue
        picked += 1
        if scripts.get(name_hash(cid)):
            lines.append(f"ok  {cid}")
            lines.append(f"    note: its script is the mod's own (not generated), so it isn't tested here")
            continue
        bad += 1
        lines.append(f"BAD {cid}: 1 problem(s)")
        lines.append(f"    foundry_contracts lists it but the build wrote no script for it: it starts in game "
                     f"with nothing (see the build's warnings: an objective it took for unfinished?)")
    todo = [cid for cid, _src in found
            if not (only and not any(re.fullmatch(p.replace("*", ".*"), cid) for p in only))]
    picked += len(todo)
    # 0.568: a contract whose inputs are as at its last pass isn't played
    # again (cache); the rest across worker processes (jobs), reported in order
    cache = None if (verbose or not use_cache) else _ResultCache(cache_dir)
    keys, reused = {}, {}
    if cache is not None:
        ids = {cid for cid, _ in found}
        for cid in todo:
            keys[cid] = contract_key(cid, scripts, world, rows, names, ids, (stall_drops, bool(retail)))
            hit = cache.get(keys[cid])
            if hit is not None:
                reused[cid] = hit
    run_now = [cid for cid in todo if cid not in reused]
    results = _play_all(build, retail, run_now, stall_drops, verbose, jobs, scripts, world, names, rows)
    for cid in todo:
        if cid in reused:
            lines += reused[cid]
            continue
        ok, out = results[cid]
        bad += not ok
        lines += out
        if ok and cache is not None:
            cache.put(keys[cid], [l for l in out if not l.startswith("      ")])
    if cache is not None:
        cache.save()
        if todo:
            lines.append(f"(cache: {len(reused)} of {len(todo)} contract(s) unchanged since their last pass, not "
                         f"played again; --all plays every one)")
    if side and map_:
        from .gamesim import side_contracts
        p2, r2 = side_contracts(scripts, map_)
        lines += r2
        lines += [f"    {p}" for p in p2]
        bad += len({p.split(':', 1)[0] for p in p2})
    if only and not picked:
        bad += 1
        lines.append(f"BAD no contract matches {' '.join(only)} (none in foundry_contracts or the build's scripts)")
    return bad, lines
