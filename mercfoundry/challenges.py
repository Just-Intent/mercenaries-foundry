"""Side contracts (retail's challenges, the $ icons) on a mod's new map,
run by retail's own framework (0.397).

How retail's work (challenge.lua, challenge_tools/_common, the type modules
challenge_race/_destroy/_deliver/_homerun, sw_challenge.lua):
- Free roam (global's LoadNoMissionState, a timer: SetupChallenges) loads
  `challenge`, runs challenge_Init(quadrant, chapter), which loads
  "<quadrant>_challenge" and runs its challenge_LoadLayers, then its
  challenge_SetupEvents: g_tChallengeInstances, each passed to
  challenge_Recycler_Init (hidden while mission_accepted).
- An instance table: the starter (sStarterTemplate spawned at the location
  sStarterLocation as sStarterNameBase<n>; a vehicle is entered, a human
  talked to, a prop examined), the question box (sQuestionBoxWindowTitleKey,
  sQuestionBoxInsideTextKey, tGoals/tRules/tBonuses {sText, vValue}),
  vReward (a number or a function), iLevel, tFactionImprove, and
  sFuncNamePrefix: the framework calls <prefix>_Reinit, _QuestionBox,
  _Start, _End, _WaitForReinitOpportunity, _SetupAiInNamedVehicle, _Show,
  _Hide, _OnStarterSpent, _OnStarterBroken, which the quadrant script
  defines as one-line calls into it. Accepted, it runs sChallengeScriptName
  (Utility_RunLuaScript, its own Lua state), whose ScriptInit calls the
  type's init; the script says how it ended (challenge_CompleteStateSet(won,
  rewarded)); the framework pays (times challenge_BonusMult) and improves
  the factions.
- Records: Challenge_Read/WriteStat* by challenge name (script values,
  hashed: any name works, saved with the game); levels: scribble
  <name>_Level.
- Starters out of sight recycle (removed beyond 150 m, back within 160 m).

A mod's: challenges/<id>.json, played on its "map" (a mod's new map). The
build writes the map's <map>_challenge, one script per challenge
(<map>_challenge_<id>), and a layer of its locations (copies of
loc_playerstart: the starter's, checkpoints, spawn points, the destination,
the measuring point) that loads with the map; the map's master script runs
the framework when free roam starts there. Records and levels are under
<map>_challenge_<id>, so they're the map's own.
"""

import re

TYPES = ("race", "destroy", "deliver", "homerun", "taxi")
SCRIPTS = ("challenge", "challenge_tools", "challenge_common", "util_misc", "util_debug", "spawn", "table",
           # a passenger deliver and the taxi carry their rider with retail's deliver objective
           "hud", "mission", "mission_objective", "mission_objectivedeliver")
TYPE_SCRIPTS = {"race": "challenge_race", "destroy": "challenge_destroy", "deliver": "challenge_deliver",
                "homerun": "challenge_homerun", "taxi": "challenge_taxi"}
# 0.398: the taxi runs a copy of retail's challenge_taxi (taxi_script), whose
# district labels and car speeds are its own table's, not retail's NW ones
# retail's taxi fares (template_deliver_taxi01-03, nw_challenge_deliver_taxi)
# are its civilians with the general AI, held near their spot: the horn
# response (Ai_EnableHornResponse) is the general AI's, and a civilian-AI
# rider (aiType civilian, anchored 2 km out) runs from the car instead. The
# build gives each rider a copy with these (<rider>_fare).
TAXI_FARE = {"aiType": "general", "anchorDistance": "10", "anchorStrength": ".9"}
# the game's civilians (template_humans, loaded on every map); a district's
# "riders" names a mod's own
TAXI_RIDERS = ("template_civ_civilian01", "template_civ_civilian02", "template_civ_civilian03",
               "template_civ_civilian04")


def taxi_module(map_name):
    return f"{map_name}_foundry_taxi"


def taxi_script(retail_source):
    """retail's challenge_taxi, patched for a mod's districts: the labels of
    its districts (tPOI2MapLabel) come from the challenge's table when it
    gives them, and a car not in its speed table (a mod's copy) gets the
    challenge's top speed instead of stopping on a nil."""
    a = "tPOI2MapLabel = {"
    b = "Debug_Assert( sPlayersVehicleODF ~= nil"
    if retail_source.count(a) != 1 or retail_source.count(b) != 1:
        raise ValueError("the game's challenge_taxi isn't the one the toolkit knows (its label table or speed check moved)")
    src = retail_source.replace(a, "tPOI2MapLabel = tTaxi.tPOI2MapLabel or {")
    return src.replace(b, "if sPlayersVehicleODF == nil then sPlayersVehicleODF = 'foundry_any' "
                          "tODF2MaxSpeed.foundry_any = tTaxi.nMaxSpeed or 40 end\n" + b)
LOCATION = "loc_playerstart"          # a location object to copy (retail's maps all have one)
BLIPS = ("blip", "car", "human", "boat", "plane", "helicopter")


def _lua(v):
    from .missions import _lua as lua
    return lua(v)


def _xyz(v, what):
    try:
        p = [float(x) for x in v]
    except (TypeError, ValueError):
        p = []
    if len(p) != 3:
        raise ValueError(f"{what} is [x, y, z]")
    return p


def _spot(v, what):
    """{"position", "heading"?} or [x, y, z] -> (x, y, z, yaw)."""
    if isinstance(v, dict):
        return (*_xyz(v.get("position"), f"{what} \"position\""), float(v.get("heading") or 0))
    return (*_xyz(v, what), 0.0)


def _num(v, what, lo=0.0):
    if not isinstance(v, (int, float)) or isinstance(v, bool) or v < lo:
        raise ValueError(f"{what} is a number (at least {lo:g})")
    return float(v)


def parse(where, cid, doc, new_maps):
    """challenges/<id>.json checked: {"map", "type", "title", "description",
    "goals"?, "rules"?, "bonuses"? (texts), "starter": {"template",
    "position", "heading"?}, "reward": n | {"per_level": n, "max_level"?},
    "levels"? [per level: the time (race, deliver, destroy) or distance
    (homerun) to beat], "faction"? {faction: mood}, "honor_attitude"?,
    "after"? / "until"? (a contract's id: on offer from the free roam after
    it, or until then), "dependent"? [actors], "spawns"? [{"template", "position", "heading"?}],
    and the type's: race "checkpoints" [[x, y, z]...], "time", "laps"?;
    destroy "targets" {"template", "positions"} and/or "kinds" {model:
    count}, "time", "blip"?; deliver "to", "radius"?, "time", "object"?
    {"template", "position"} (else the starter vehicle itself), "get_out"?;
    homerun "time", "to"? (the measuring point; else the prop's start),
    "closest"?, "area"? {"position", "radius"}."""
    if not isinstance(doc, dict):
        raise ValueError(f"{where}: expected {{\"map\", \"type\", ...}}")
    if not re.fullmatch(r"[a-z0-9_]+", cid):
        raise ValueError(f"{where}: a side contract's id (its file name) is lower-case letters, digits and _")
    m = str(doc.get("map") or "").lower()
    if m not in new_maps:
        raise ValueError(f"{where}: \"map\" is one of the mod's new maps ({', '.join(sorted(new_maps)) or 'none'})")
    kind = doc.get("type")
    if kind not in TYPES:
        raise ValueError(f"{where}: \"type\" is one of {', '.join(TYPES)} (taxi isn't yet)")
    name = f"{m}_challenge_{cid}"
    c = {"id": cid, "map": m, "type": kind, "name": name, "prefix": f"foundry_ch_{m}_{cid}",
         "title": str(doc.get("title") or cid), "description": str(doc.get("description") or "")}
    for k in ("goals", "rules", "bonuses"):
        v = doc.get(k) or []
        if not isinstance(v, list) or not all(isinstance(t, str) for t in v):
            raise ValueError(f"{where}: \"{k}\" is a list of texts")
        c[k] = list(v)
    for k in ("after", "until"):
        v = doc.get(k)
        if v is not None and not (isinstance(v, str) and re.fullmatch(r"[A-Za-z0-9_]+", v)):
            raise ValueError(f"{where}: \"{k}\" is a contract's id (sw_allies21)")
        c[k] = v.lower() if v else None
    if c["after"] and c["after"] == c["until"]:
        raise ValueError(f"{where}: \"after\" and \"until\" are the same contract: it's never on offer")
    st = doc.get("starter")
    if not isinstance(st, dict) or not st.get("template"):
        raise ValueError(f"{where}: \"starter\" is {{\"template\", \"position\", \"heading\"?}} (a vehicle is "
                         "entered, a person talked to, a prop examined)")
    c["starter"] = (str(st["template"]), _spot(st, f"{where}: \"starter\""))
    rw = doc.get("reward", 0)
    if isinstance(rw, dict):
        c["reward"] = ("level", _num(rw.get("per_level"), f"{where}: \"reward\" \"per_level\""),
                       int(rw.get("max_level") or 0))
    else:
        c["reward"] = ("fixed", _num(rw, f"{where}: \"reward\""), 0)
    lv = doc.get("levels") or []
    if not isinstance(lv, list):
        raise ValueError(f"{where}: \"levels\" is a list (per level: the time or distance to beat)")
    c["levels"] = [_num(x, f"{where}: a level") for x in lv]
    fac = doc.get("faction") or {}
    if not isinstance(fac, dict):
        raise ValueError(f"{where}: \"faction\" is {{faction: mood}} (retail's tFactionImprove, e.g. 20)")
    c["faction"] = {str(k).lower(): _num(v, f"{where}: \"faction\" {k}", -100) for k, v in fac.items()}
    c["honor"] = bool(doc.get("honor_attitude"))
    c["dependent"] = [str(a) for a in doc.get("dependent") or []]
    c["spawns"] = []
    for i, s in enumerate(doc.get("spawns") or [], 1):
        if not isinstance(s, dict) or not s.get("template"):
            raise ValueError(f"{where}: spawn {i} is {{\"template\", \"position\", \"heading\"?}}")
        c["spawns"].append((str(s["template"]), _spot(s, f"{where}: spawn {i}")))
    c["time"] = _num(doc.get("time", 120), f"{where}: \"time\"", 1)
    if kind == "race":
        cps = doc.get("checkpoints") or []
        if not isinstance(cps, list) or len(cps) < 2:
            raise ValueError(f"{where}: a race needs \"checkpoints\": [[x, y, z], ...] (two or more)")
        c["checkpoints"] = [_xyz(p, f"{where}: checkpoint {i}") for i, p in enumerate(cps, 1)]
        c["laps"] = int(doc.get("laps") or 1)
        c["radius"] = _num(doc.get("radius", 10), f"{where}: \"radius\"", 1)
    elif kind == "destroy":
        t = doc.get("targets")
        c["targets"] = None
        if t is not None:
            if not isinstance(t, dict) or not t.get("template") or not t.get("positions"):
                raise ValueError(f"{where}: \"targets\" is {{\"template\", \"positions\": [[x, y, z], ...]}}")
            c["targets"] = (str(t["template"]), [_spot(p, f"{where}: target") for p in t["positions"]])
        kinds = doc.get("kinds") or {}
        if not isinstance(kinds, dict):
            raise ValueError(f"{where}: \"kinds\" is {{model: how many}} (retail's tTargetOdfs and quotas)")
        c["kinds"] = {str(k): int(_num(v, f"{where}: \"kinds\" {k}", 1)) for k, v in kinds.items()}
        if not c["targets"] and not c["kinds"]:
            raise ValueError(f"{where}: a destroy side contract needs \"targets\" or \"kinds\"")
        c["blip"] = str(doc.get("blip") or "car")
        if c["blip"] not in BLIPS:
            raise ValueError(f"{where}: \"blip\" is one of {', '.join(BLIPS)}")
    elif kind == "deliver":
        c["to"] = _spot(doc.get("to"), f"{where}: \"to\"")
        c["radius"] = _num(doc.get("radius", 5), f"{where}: \"radius\"", 1)
        o = doc.get("object")
        if o is not None and (not isinstance(o, dict) or not o.get("template")):
            raise ValueError(f"{where}: \"object\" is {{\"template\", \"position\", \"heading\"?}} (left out: the "
                             "starter vehicle itself is delivered)")
        c["object"] = (str(o["template"]), _spot(o, f"{where}: \"object\"")) if o else None
        c["get_out"] = bool(doc.get("get_out"))
    elif kind == "taxi":
        ds = doc.get("districts") or []
        if not isinstance(ds, list) or len(ds) < 2:
            raise ValueError(f"{where}: a taxi needs \"districts\": two or more [{{\"name\", \"centre\", "
                             "\"radius\", \"fares\", \"destinations\", \"riders\"?}}]")
        c["districts"] = []
        for i, d in enumerate(ds, 1):
            w = f"{where}: district {i}"
            if not isinstance(d, dict) or not d.get("name"):
                raise ValueError(f"{w}: needs \"name\" (shown as a fare's destination)")
            fares = [_xyz(p, f"{w}: a fare") for p in d.get("fares") or []]
            dests = [_xyz(p, f"{w}: a destination") for p in d.get("destinations") or []]
            if not fares or not dests:
                raise ValueError(f"{w}: give \"fares\" (where riders wait) and \"destinations\" (where they go)")
            c["districts"].append({"name": str(d["name"]), "centre": _xyz(d.get("centre"), f"{w}: \"centre\""),
                                   "radius": _num(d.get("radius", 250), f"{w}: \"radius\"", 10),
                                   "fares": fares, "dests": dests,
                                   "riders": [str(t) for t in d.get("riders") or TAXI_RIDERS]})
        c["max_fares"] = int(_num(doc.get("max_fares", 7), f"{where}: \"max_fares\"", 1))
        c["fare_distance"] = _num(doc.get("fare_distance", 350), f"{where}: \"fare_distance\"", 10)
        c["pay_per_metre"] = _num(doc.get("pay_per_metre", 15), f"{where}: \"pay_per_metre\"")
        c["metres_per_second"] = _num(doc.get("metres_per_second", 13), f"{where}: \"metres_per_second\"", 1)
        c["top_speed"] = _num(doc.get("top_speed", 40), f"{where}: \"top_speed\"", 1)
    elif kind == "homerun":
        c["to"] = _spot(doc.get("to"), f"{where}: \"to\"") if doc.get("to") is not None else None
        # 0.398: a thrown object of its own (retail's Hammer Toss: the starter's a
        # helicopter, the measured object spawns): {"template", "position"}
        o = doc.get("object")
        if o is not None and (not isinstance(o, dict) or not o.get("template")):
            raise ValueError(f"{where}: \"object\" is {{\"template\", \"position\", \"heading\"?}} (the thing "
                             "measured; left out: the starter prop)")
        c["object"] = (str(o["template"]), _spot(o, f"{where}: \"object\"")) if o else None
        c["closest"] = bool(doc.get("closest"))
        a = doc.get("area")
        c["area"] = (_spot(a, f"{where}: \"area\""), _num(a.get("radius"), f"{where}: \"area\" \"radius\"", 1)) \
            if isinstance(a, dict) else None
    return c


def loc(c, what):
    return f"{c['name']}_{what}"


def layer(c):
    """(layer name, encounters doc) of a side contract's locations."""
    objs = []

    def add(what, spot):
        objs.append({"from": LOCATION, "name": loc(c, what), "position": list(spot[:3]), "yaw": spot[3]})
    add("starter", c["starter"][1])
    for i, (_, s) in enumerate(c["spawns"], 1):
        add(f"spawn{i}", s)
    if c["type"] == "race":
        for i, p in enumerate(c["checkpoints"], 1):
            add(f"chk{i}", (*p, 0.0))
    elif c["type"] == "destroy" and c["targets"]:
        for i, s in enumerate(c["targets"][1], 1):
            add(f"target{i}", s)
    elif c["type"] == "deliver":
        add("dest", c["to"])
        if c["object"]:
            add("object", c["object"][1])
    elif c["type"] == "taxi":
        for n, d in enumerate(c["districts"], 1):
            for i, p in enumerate(d["fares"], 1):
                add(f"d{n}_fare{i}", (*p, 0.0))
            for i, p in enumerate(d["dests"], 1):
                add(f"d{n}_dest{i}", (*p, 0.0))
    elif c["type"] == "homerun":
        if c["to"]:
            add("point", c["to"])
        if c["object"]:
            add("object", c["object"][1])
        if c["area"]:
            add("area", c["area"][0])
    return c["name"], {"map": c["map"].upper(), "load": "map", "objects": objs}


def keys(c):
    base = f"challenge.{c['map']}.{c['id']}"
    return {"title": f"{base}.title", "description": f"{base}.description"}


def strings(c):
    k = keys(c)
    out = {k["title"]: c["title"], k["description"]: c["description"]}
    for what in ("goals", "rules", "bonuses"):
        for i, t in enumerate(c[what], 1):
            out[f"challenge.{c['map']}.{c['id']}.{what}{i}"] = t
    for n, d in enumerate(c.get("districts") or [], 1):
        out[f"challenge.{c['map']}.{c['id']}.district{n}"] = d["name"]
    return out


def _helpers(c):
    """Lua both scripts use: the level (scribble <name>_Level) and the goal."""
    P, N = c["prefix"], c["name"]
    lv = ", ".join(f"{v:g}" for v in c["levels"])
    stat = {"race": "BestTime", "deliver": "BestTime", "destroy": "BestTime", "taxi": "BestTime",
            "homerun": "ClosestDistance" if c.get("closest") else "FarthestDistance"}[c["type"]]
    default = "nil" if c["type"] == "homerun" else f"{c['time']:g}"
    return f"""-- steps to plugins.log (Foundry Console), as contracts' notes
function {P}Note(s)
if Foundry_Log then Foundry_Log('side contract {c["id"]}: ' .. tostring(s)) end
end
{P}tLevels = {{ {lv} }}
function {P}Level()
local i = Utility_ReadNumberFromScribbleMemory('{N}_Level')
if not i then i = 1 Utility_WriteNumberToScribbleMemory('{N}_Level', i) end
return i
end
-- the level's goal (a time, or a homerun's distance); past the levels, the record
function {P}Goal()
local g = {P}tLevels[{P}Level()]
if g then return g end
local r = Challenge_ReadStatFloat('{N}', '{stat}')
if r then return r end
return {default}
end
"""


# 0.619: accepting one side contract hides every one (challenge_HideAll), and
# retail's code looks at each starter without asking whether it's still there:
# "Tried to read non-Actor type as Actor UserData", and the accept stopped
# half way (the big mod's 37: one starter gone, none could be started). The
# same in ShowAll, which lost the markers of all those after it. A starter
# that's gone is passed over, logged, and put back as retail puts back a spent
# one: at its place, once the player is 160 m from it.
STARTERS = """-- a starter that's gone (destroyed, removed, never made)
function foundry_StarterGone(t)
local s = t.sCurrentChallengeStarter
return s ~= nil and not Utility_DoesActorExist(s)
end
function foundry_StarterNote(t, s)
if Foundry_Log then Foundry_Log('side contracts: ' .. tostring(t.sCurrentChallengeStarter) .. ': ' .. s) end
end
if challenge_Recycler_Show and not foundry_fStarterShow then
foundry_fStarterShow = challenge_Recycler_Show
foundry_fStarterDetect = challenge_Recycler_DetectStarterSpend
foundry_fStarterWait = challenge_Recycler_WaitForReinitOpportunity
function challenge_Recycler_Show(t, a, b)
if not foundry_StarterGone(t) then
t.nFoundryLost = nil
return foundry_fStarterShow(t, a, b)
end
if t.bFoundryWaits then return end
challenge_Recycler_ClearTable(t.tEventHandlesForDetectSpend)
challenge_Recycler_Unsetup(t)
t.bStarterIsSpent = nil
t.nFoundryLost = (t.nFoundryLost or 0) + 1
if t.nFoundryLost > 3 then
if t.nFoundryLost == 4 then foundry_StarterNote(t, 'the starter is gone again after 3 tries: left out (is its template loaded?)') end
return
end
foundry_StarterNote(t, 'the starter is gone; put back once the player is 160 m from its place')
challenge_Recycler_WaitForReinitOpportunity(t)
end
function challenge_Recycler_DetectStarterSpend(t)
if foundry_StarterGone(t) then
if not t.bFoundryWaits then foundry_StarterNote(t, 'the starter is gone: passed over') end
return
end
return foundry_fStarterDetect(t)
end
-- (one wait at a time, or two starters would come back)
function challenge_Recycler_WaitForReinitOpportunity(t)
if t.bFoundryWaits then return end
foundry_fStarterWait(t)
if not t.bIsSetup then t.bFoundryWaits = true end
end
end
function foundry_StarterKeep()
if not util_MissionOrChallengeAccepted() then
for i, t in ipairs(g_tChallengeInstances) do
if foundry_StarterGone(t) and not t.bFoundryWaits then challenge_Recycler_Show(t) end
end
end
Event_RelativeTimer('foundry_StarterKeep', 'b', 30)
end
"""


GATES = """-- "after" / "until": the ones on offer as this free roam starts
function foundry_ChallengesOpen(all)
local open, n, shut = {}, 0, 0
for i, t in ipairs(all) do
if (not t.sFoundryAfter or Utility_ReadNumberFromScribbleMemory('foundry_done_' .. t.sFoundryAfter))
and not (t.sFoundryUntil and Utility_ReadNumberFromScribbleMemory('foundry_done_' .. t.sFoundryUntil)) then
n = n + 1
open[n] = t
else
shut = shut + 1
end
end
if Foundry_Log then Foundry_Log('side contracts: ' .. n .. ' on offer, ' .. shut .. ' not yet or no more (after, until)') end
return open
end
"""


def quadrant_script(map_name, chs):
    """The map's <map>_challenge script, as retail's sw_challenge: its
    instances, challenge_SetupEvents/ShowAll/HideAll and each instance's
    callbacks into the framework."""
    M = map_name.upper()
    rows = []
    for c in chs:
        P = c["prefix"]
        k = keys(c)
        goals = []
        if c["type"] in ("race", "deliver", "destroy"):
            goals.append(f"{{ sText = '[challenge.goal.time]', vValue = {P}GoalText }}")
        goals += [f"{{ sText = '[challenge.{c['map']}.{c['id']}.goals{i}]' }}" for i in range(1, len(c["goals"]) + 1)]
        rules = [f"{{ sText = '[challenge.{c['map']}.{c['id']}.rules{i}]' }}" for i in range(1, len(c["rules"]) + 1)]
        bonuses = [f"{{ sText = '[challenge.{c['map']}.{c['id']}.bonuses{i}]' }}"
                   for i in range(1, len(c["bonuses"]) + 1)]
        kind, amount, top = c["reward"]
        if kind == "level":
            reward = (f"function {P}Value()\nlocal i = {P}Level()\n"
                      + (f"if i > {top} then i = {top} end\n" if top else "")
                      + f"return i * {amount:g}\nend\n")
        else:
            reward = f"function {P}Value() return {amount:g} end\n"
        goal_text = ("function {P}GoalText()\nlocal g = {P}Goal()\nif not g then return '<SKIP>' end\n"
                     "if g > 0 then return Utility_SecondsToClock(g) end\nreturn '<SKIP>'\nend\n").format(P=P)
        fac = ", ".join(f"{f} = {v:g}" for f, v in sorted(c["faction"].items()))
        spawns = ""
        if c["spawns"]:
            spawns = (f"tSpawnTemplates = {{ {', '.join(_lua(t) for t, _ in c['spawns'])} }},\n"
                      f"tSpawnLocations = {{ {', '.join(_lua(loc(c, f'spawn{i}')) for i in range(1, len(c['spawns']) + 1))} }},\n")
        dep = f"tDependentActors = {{ {', '.join(_lua(a) for a in c['dependent'])} }},\n" if c["dependent"] else ""
        gate = "".join(f"\n{k} = {_lua(c[f])}," for k, f in (("sFoundryAfter", "after"), ("sFoundryUntil", "until")) if c[f])
        rows.append(f"""-- {c['id']} ({c['type']}): challenges/{c['id']}.json
{_helpers(c)}{reward}{goal_text}t{P} = {{
sChallengeScriptName = {_lua(c['name'])},{gate}
vReward = {P}Value,
{f"iLevel = {P}Level," + chr(10) if c['levels'] else ""}
tFactionImprove = {{ {fac} }},
tGoals = {{ {', '.join(goals)} }},
tRules = {{ {', '.join(rules)} }},
tBonuses = {{ {', '.join(bonuses)} }},
sStarterLocation = {_lua(loc(c, 'starter'))},
sStarterTemplate = {_lua(c['starter'][0])},
sStarterNameBase = {_lua(c['name'] + '_starter_')},
sQuestionBoxWindowTitleKey = {_lua(k['title'])},
sQuestionBoxInsideTextKey = {_lua('[' + k['description'] + ']')},
bQuestionBoxPauseGame = true,
bHonorFactionAttitude = {'true' if c['honor'] else 'false'},
{spawns}{dep}sFuncNamePrefix = {_lua(P)}
}}
function {P}_Reinit() t{P}.bFoundryWaits = nil challenge_Recycler_Reinit(t{P}) end
function {P}_QuestionBox(a, b, c) {P}Note('offered (level ' .. tostring({P}Level()) .. ')') challenge_Recycler_QuestionBox(t{P}, a, b, c) end
function {P}_Start() {P}Note('accepted; starting ' .. {_lua(c['name'])}) challenge_Recycler_Start(t{P}) {P}Note('started') end
function {P}_End()
{P}Note('ending: completed ' .. tostring(challenge_CompleteStateCompletedGet()) .. ', paid ' .. tostring(challenge_CompleteStateRewardGet()) .. ', value ' .. tostring(Global_GetValue('nChallenge_Value')))
challenge_Recycler_End(t{P})
{P}Note('ended (reward and faction done)')
end
function {P}_WaitForReinitOpportunity() challenge_Recycler_WaitForReinitOpportunity(t{P}) end
function {P}_SetupAiInNamedVehicle(a, b, c) challenge_Recycler_Vehicle_Setup(t{P}, a, b) end
function {P}_Show(a, b, c) challenge_Recycler_Show(t{P}, a, b) end
function {P}_Hide(a, b, c) challenge_Recycler_Hide(t{P}, a, b) end
function {P}_OnStarterSpent() challenge_Recycler_OnStarterSpent(t{P}) end
function {P}_OnStarterBroken() challenge_Recycler_OnStarterBroken(t{P}) end
""")
    insts = ",\n".join(f"t{c['prefix']}" for c in chs)
    # 0.623: "after"/"until": one that's closed is left out of the framework's
    # table altogether (no starter, no marker) until free roam loads again
    gates = GATES if any(c["after"] or c["until"] for c in chs) else ""
    keep = "g_tChallengeInstances = foundry_ChallengesOpen(g_tChallengeInstances)\n" if gates else ""
    return f"""-- Generated by Mercenaries Foundry: {map_name}'s side contracts (challenges/*.json),
-- run by retail's challenge framework, as sw_challenge.
if {M}_CHALLENGE_LUA_LOADED then return end
{M}_CHALLENGE_LUA_LOADED = 1
{STARTERS}{gates}-- (their layers load with the map)
function challenge_LoadLayers(sQuadrant, iChapter)
challenge_LoadLayers = nil
end
{''.join(rows)}function challenge_SetupEvents(sQuadrant, iChapter)
g_tChallengeInstances = {{
{insts}
}}
{keep}for i, tChallengeInstance in ipairs(g_tChallengeInstances) do
challenge_Recycler_Init(tChallengeInstance)
end
if Utility_ReadNumberFromScribbleMemory('mission_accepted') then
challenge_HideAll()
end
Event_RelativeTimer('foundry_StarterKeep', 'b', 30)
challenge_SetupEvents = nil
end
function challenge_ShowAll()
if g_iChallengeInstanceIndex == nil then g_iChallengeInstanceIndex = 1 end
if g_tChallengeInstances[g_iChallengeInstanceIndex] then
challenge_Recycler_Show(g_tChallengeInstances[g_iChallengeInstanceIndex])
g_iChallengeInstanceIndex = g_iChallengeInstanceIndex + 1
Event_RelativeTimer('challenge_ShowAll', 'b', 0.1)
else
g_iChallengeInstanceIndex = nil
end
end
function challenge_HideAll()
for i, tChallengeInstance in ipairs(g_tChallengeInstances) do
challenge_Recycler_Hide(tChallengeInstance)
end
end
"""


def challenge_script(c):
    """A side contract's own script (sChallengeScriptName), as retail's
    sw_challenge_race01 and the rest: the type's init, and how it ended."""
    P, N, k = c["prefix"], c["name"], keys(c)
    head = (f"-- Generated by Mercenaries Foundry: side contract {c['id']} ({c['type']}) on {c['map']}\n"
            + _helpers(c)
            + f"""-- won: the level's goal beaten moves it on; past the levels, a record pays
function {P}Won(bRecord)
local i = {P}Level()
{P}Note('won at level ' .. tostring(i) .. (bRecord and ', a record' or ''))
if {P}tLevels[i] then
Utility_WriteNumberToScribbleMemory('{N}_Level', i + 1)
challenge_CompleteStateSet(true, true)
else
challenge_CompleteStateSet(true, bRecord)
end
end
function OnFail()
{P}Note('failed')
challenge_CompleteStateSet(false, false)
end
function OnQuit()
{P}Note('quit')
end
""")
    common = (f"funcOnComplete = OnComplete, funcOnFail = OnFail, funcOnQuit = OnQuit,\n"
              f"funcOnReadyToShutDown = ScriptDeinit,\n"
              f"sChallengeName = {_lua(N)}, sChallengeTitleLanguageKey = {_lua(k['title'])},\n")
    t = c["type"]
    if t == "race":
        cps = ", ".join(_lua(loc(c, f"chk{i}")) for i in range(1, len(c["checkpoints"]) + 1))
        laps = f"iTotalCheckPointsCnt = {len(c['checkpoints']) * c['laps']},\n" if c["laps"] > 1 else ""
        body = f"""function ScriptInit()
Debug_EnableCallStack(false)
Utility_LoadUtilityScript('challenge_tools')
Utility_LoadUtilityScript('challenge_race')
Utility_LoadUtilityScript('util_misc')
local v = Utility_GetActorsVehicle('player0')
if not v or Actor_GetType(v) == 'TYPE_VEHICLE_HUMAN_PLAYER' then Utility_CloseThisScript() return end
challenge_RaceInit{{
{common}guidVehicle = v,
tCheckpointLocationNames = {{ {cps} }},
{laps}fRequiredCheckpointProximity = {c['radius']:g},
fTimeLimitInSeconds = {P}Goal()
}}
end
function OnComplete(tData) {P}Won(tData.bNewRecordAcheived) end
"""
    elif t == "deliver":
        obj = ""
        if c["object"]:
            obj = (f"local x, y, z = Location_GetPosition({_lua(loc(c, 'object'))})\n"
                   f"g_sObject = challenge_GenerateUniqueName({_lua(N + '_object')})\n"
                   f"Mission_Spawn({_lua(c['object'][0])}, g_sObject, x, y, z, Location_GetYaw({_lua(loc(c, 'object'))}))\n")
        else:
            # the starter itself: a vehicle driven there, or (0.398) a person
            # carried there as retail's Press Photo Op (no vehicle of the player's)
            obj = "g_sObject = Global_GetValue('sChallengeStarterName')   -- the starter itself\n"
        body = f"""function ScriptInit()
Debug_EnableCallStack(false)
Utility_LoadUtilityScript('challenge_tools')
Utility_LoadUtilityScript('challenge_deliver')
Utility_LoadUtilityScript('util_misc')
Utility_LoadUtilityScript('mission')
Utility_LoadUtilityScript('mission_objective')
Utility_LoadUtilityScript('mission_objectivedeliver')
-- on foot (a person's the starter): no vehicle of the player's, as retail's Press Photo Op
local v = Utility_GetActorsVehicle('player0')
if v and Actor_GetType(v) == 'TYPE_VEHICLE_HUMAN_PLAYER' then v = nil end
{obj}challenge_DeliverInit{{
{common}guidVehicle = v,
sDeliverObjectName = g_sObject,
bDeliverObjectMarkInGPS = true, bDeliverObjectMarkInPDA = true, bDeliverObjectMarkInWorld = true,
bDestMarkInGPS = true, bDestMarkInPDA = true, bDestMarkInWorld = true,
bFailOnPlayerDeath = true,
sDestLocationName = {_lua(loc(c, 'dest'))},
fDestLocationRadius = {c['radius']:g},
bDeliverObjectMustExitVehicle = {'true' if c['get_out'] else 'false'},
fTimeLimitInSeconds = {P}Goal()
}}
end
function OnComplete(tData) {P}Won(tData.bNewRecordAcheived) end
"""
        if c["object"]:
            body += "function ScriptDeinit()\nif g_sObject then Actor_Remove(g_sObject) g_sObject = nil end\nUtility_CloseThisScript()\nend\n"
    elif t == "destroy":
        spawn = ""
        if c["targets"]:
            locs = ", ".join(_lua(loc(c, f"target{i}")) for i in range(1, len(c["targets"][1]) + 1))
            spawn = f"local tTargets = challenge_Spawn({_lua(N)}, {_lua(c['targets'][0])}, {{ {locs} }})\n"
        else:
            spawn = "local tTargets = nil\n"
        kinds = ""
        if c["kinds"]:
            ks = sorted(c["kinds"].items())
            kinds = (f"tTargetOdfs = {{ {', '.join(_lua(m) for m, _ in ks)} }},\n"
                     f"tiTargetOdfQuotas = {{ {', '.join(str(n) for _, n in ks)} }},\n")
        named = ("tTargetNames = tTargets,\niNamedTargetsQuota = table.getn(tTargets),\n" if c["targets"] else "")
        body = f"""function ScriptInit()
Debug_EnableCallStack(false)
Utility_LoadUtilityScript('challenge_tools')
Utility_LoadUtilityScript('challenge_common')
Utility_LoadUtilityScript('challenge_destroy')
{spawn}challenge_DestroyInit{{
{common}bFailOnPlayerDeath = true,
{named}{kinds}sTargetBlipType = {_lua(c['blip'])},
fTimeLimitInSeconds = {P}Goal()
}}
end
function OnComplete(tData) {P}Won(true) end
"""
    elif t == "taxi":
        ids = [f"{c['prefix']}_d{n}" for n in range(1, len(c["districts"]) + 1)]
        fare = ",\n".join(f"{i} = {{ {', '.join(_lua(loc(c, f'd{n}_fare{k}')) for k in range(1, len(d['fares']) + 1))} }}"
                          for n, (i, d) in enumerate(zip(ids, c["districts"]), 1))
        dest = ",\n".join(f"{i} = {{ {', '.join('{ sDestination = ' + _lua(loc(c, f'd{n}_dest{k}')) + ' }' for k in range(1, len(d['dests']) + 1))} }}"
                          for n, (i, d) in enumerate(zip(ids, c["districts"]), 1))
        poi = ",\n".join(f"{i} = {{ {', '.join(_lua(j) for j in ids)} }}" for i in ids)
        rider = ",\n".join(f"{i} = {{ {', '.join(_lua(r) for r in d['riders'])} }}" for i, d in zip(ids, c["districts"]))
        key = f"challenge.{c['map']}.{c['id']}.district"
        label = ",\n".join(f"{i} = {{ {_lua(key + str(n))} }}" for n, i in enumerate(ids, 1))
        watch = "".join(
            f"function {P}In{n}() Utility_WriteStringToScribbleMemory('tourguide_current_poi', {_lua(i)}) "
            f"Event_ActorToVectorProximity({_lua(P + 'Out' + str(n))}, 'b', 'player0', {d['centre'][0]:.2f}, "
            f"{d['centre'][1]:.2f}, {d['centre'][2]:.2f}, {d['radius']:g}, false, false) end\n"
            f"function {P}Out{n}() if Utility_ReadStringFromScribbleMemory('tourguide_current_poi') == {_lua(i)} then "
            f"Utility_WriteStringToScribbleMemory('tourguide_current_poi', 'none') end "
            f"Event_ActorToVectorProximity({_lua(P + 'In' + str(n))}, 'b', 'player0', {d['centre'][0]:.2f}, "
            f"{d['centre'][1]:.2f}, {d['centre'][2]:.2f}, {d['radius']:g}, true, false) end\n"
            for n, (i, d) in enumerate(zip(ids, c["districts"]), 1))
        arm = "".join(f"{P}Out{n}()\n" for n in range(1, len(ids) + 1))
        body = f"""-- The districts (retail's taxi gives fares in tourguide_current_poi, the
-- tour guide's region; this map's districts by their centre and radius)
{watch}function ScriptInit()
Debug_EnableCallStack(false)
Utility_LoadUtilityScript({_lua(taxi_module(c['map']))})
local v = Utility_GetActorsVehicle('player0')
if not v or Actor_GetType(v) == 'TYPE_VEHICLE_HUMAN_PLAYER' then Utility_CloseThisScript() return end
Utility_WriteStringToScribbleMemory('tourguide_current_poi', 'none')
{arm}Taxi_Init{{
sChallengeName = {_lua(N)},
sChallengeDisplayNameKey = {_lua(k['title'])},
nMaxActiveFares = {c['max_fares']},
nReward = 0,
nCreateFareDistance = {c['fare_distance']:g},
nDistance2ValueMultiplier = {c['pay_per_metre']:g},
nDistance2TimeDivisor = {c['metres_per_second']:g},
nSpeedThreshold = 0.75,
nMaxSpeed = {c['top_speed']:g},
guidPlayersVehicle = v,
funcOnReadyToShutDown = ScriptDeinit,
funcOnComplete = OnComplete, funcOnFail = OnFail, funcOnQuit = OnQuit,
tPOI2Fare = {{
{fare}
}},
tPOI2Dest = {{
{dest}
}},
tPOI2POI = {{
{poi}
}},
tPOI2Rider = {{
{rider}
}},
tPOI2MapLabel = {{
{label}
}}
}}
end
function OnComplete() {P}Won(true) end
function ScriptDeinit()
Utility_WriteStringToScribbleMemory('tourguide_current_poi', 'none')
Utility_CloseThisScript()
end
"""
    else:
        point = f"sMeasuringPointActor = {_lua(loc(c, 'point'))},\n" if c["to"] else ""
        area = (f"tAreaConstraintArgs = {{ sLocationName = {_lua(loc(c, 'area'))}, fRadius = {c['area'][1]:g}, "
                f"bUseXz = true, bFailOnExit = true, fBufferSeconds = 5 }},\n" if c["area"] else "")
        cmp = "<" if c["closest"] else ">"
        rec = "bNewClosestDistanceRecordAcheived" if c["closest"] else "bNewFarthestDistanceRecordAcheived"
        if c["object"]:
            # retail's Hammer Toss: the object spawns at its point, which is
            # also where it's measured from unless "to" says; the starter's the vehicle
            prop = (f"local tSpawned = challenge_Spawn({_lua(N)}, {{ {_lua(c['object'][0])} }}, "
                    f"{{ {_lua(loc(c, 'object'))} }}, {{ nil }})\n"
                    f"g_sObject = tSpawned and tSpawned[1]\n"
                    f"if not g_sObject then Utility_CloseThisScript() return end\n"
                    f"local sProp = g_sObject\n"
                    f"local vVehicle = Utility_GetActor(sStarter)\n")
            if not c["to"]:
                point = f"sMeasuringPointActor = {_lua(loc(c, 'object'))},\n"
        else:
            prop = "local sProp = sStarter\nlocal vVehicle = Utility_GetActorsVehicle('player0')\n"
        body = f"""function ScriptInit()
Debug_EnableCallStack(false)
Utility_LoadUtilityScript('challenge_tools')
Utility_LoadUtilityScript('challenge_common')
Utility_LoadUtilityScript('challenge_homerun')
local sStarter = Global_GetValue('sChallengeStarterName')
if not sStarter then Utility_CloseThisScript() return end
{prop}challenge_HomerunInit{{
{common}sPropName = sProp,
guidVehicle = vVehicle,
{point}{area}bTrackFarthestDistanceStat = {'false' if c['closest'] else 'true'},
bTrackClosestDistanceStat = {'true' if c['closest'] else 'false'},
fTimeLimitInSeconds = {c['time']:g}
}}
end
function OnComplete(tReturns)
local g = {P}tLevels[{P}Level()]
if g then
if tReturns.fDistance {cmp} g then {P}Won(true) else challenge_CompleteStateSet(true, false) end
else
{P}Won(tReturns.{rec})
end
end
"""
    if t == "homerun" and c["object"]:
        body += "function ScriptDeinit()\nif g_sObject and Utility_DoesActorExist(g_sObject) then Actor_Remove(g_sObject) end\nUtility_CloseThisScript()\nend\n"
    if "function ScriptDeinit()" not in body:
        body += "function ScriptDeinit()\nUtility_CloseThisScript()\nend\n"
    # notes: the script starting (after the type's init: it ran) and closing
    body = body.replace("function ScriptInit()\n", f"function ScriptInit()\n{P}Note('script starts')\n", 1)
    body = body.replace("function ScriptDeinit()\n", f"function ScriptDeinit()\n{P}Note('script closes')\n", 1)
    return head + body


def free_roam_lua(map_name):
    """The map's master script: retail's SetupChallenges, for this map, a
    moment after free roam starts (as global's)."""
    P = f"foundry_{map_name}_"
    return f"""-- Side contracts (challenges/*.json) by retail's framework, as global's SetupChallenges.
function {P}Challenges()
Utility_LoadUtilityScript('challenge')
local iChapter = Utility_ReadNumberFromScribbleMemory('chapter') or 1
if challenge_Init then challenge_Init({_lua(map_name)}, iChapter) end
if challenge_SetupEvents then challenge_SetupEvents({_lua(map_name)}, iChapter) end
end
"""
