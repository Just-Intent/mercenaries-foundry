"""A contract's "ending" (0.624): once it's done, after the pay screen, the
player flown out in a helicopter over the map while a list of camera shots
plays, a closing card, the game's own credits, then its main menu.

missions/<id>.json:
  "ending": {
    "helicopter": "template_...",     a crewed helicopter to copy
    "pilot": "template_...",          put at the controls if its own crew isn't there
    "path": [[x, y, z], ...],         the way it flies, from the first point
    "speed": 0.4,                     PathMove's speed (retail's helicopters: 0.2 to 0.5)
    "takeoff": false,                 true: the first point is on the ground
    "hour": 17.5,                     on a map with a day "cycle"
    "shots": [{"seconds": 12,
               "offset": [[x, y, z], [x, y, z]],   from the helicopter, first to last
               or "at": [[x, y, z], [x, y, z]],    a place on the map
               "look": "helicopter", [x, y, z] or [[x, y, z], [x, y, z]],
               "ease": true, "fade": false}],
    "card": {"text": ["line", ...], "seconds": 10}}

The helicopter and its path are in a layer of their own (<id>_ending), read
as the ending starts: nothing of it is in memory before. It all starts from a
black screen and ends in one, and a guard timer goes on to the credits if any
step stops.
"""
import math

KEYS = {"helicopter", "pilot", "path", "speed", "takeoff", "hour", "shots", "card", "load"}
SHOT_KEYS = {"seconds", "offset", "at", "look", "ease", "fade"}
HELI, PATH = "foundry_ending_heli", "foundry_ending_path"
CREDITS = "foundry_credits"           # Utility_PlayMovie's name for them (the port, 0.624)
CARD_CHARS = 900                      # what Foundry_Card takes


def _number(v, what, low, high):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not low <= v <= high:
        raise ValueError(f"{what} is a number, {low:g} to {high:g}")
    return float(v)


def _point(v, what):
    if not isinstance(v, (list, tuple)) or len(v) != 3 or any(
            isinstance(n, bool) or not isinstance(n, (int, float)) for n in v):
        raise ValueError(f"{what} is [x, y, z]")
    return tuple(float(n) for n in v)


def _move(v, what):
    """[x, y, z] (still) or [[x, y, z], [x, y, z]] as (first, last)."""
    if isinstance(v, (list, tuple)) and len(v) == 2:
        return _point(v[0], what), _point(v[1], what)
    p = _point(v, f"{what} is [[x, y, z], [x, y, z]], or, still,")
    return p, p


def _shot(s, what):
    if not isinstance(s, dict) or set(s) - SHOT_KEYS:
        raise ValueError(f"{what}: a shot has {', '.join(sorted(SHOT_KEYS))}")
    if ("offset" in s) == ("at" in s):
        raise ValueError(f"{what}: \"offset\" (from the helicopter) or \"at\" (a place on the map), one of them")
    follow = "offset" in s
    first, last = _move(s["offset"] if follow else s["at"], f"{what}: \"{'offset' if follow else 'at'}\"")
    look = s.get("look", "helicopter")
    if look == "helicopter":
        if follow and (0.0, 0.0, 0.0) in (first, last):
            raise ValueError(f"{what}: an offset of 0, 0, 0 is inside the helicopter it looks at")
        look = None
    elif isinstance(look, str):
        raise ValueError(f"{what}: \"look\" is \"helicopter\", [x, y, z] or [[x, y, z], [x, y, z]]")
    else:
        look = _move(look, f"{what}: \"look\"")
    for k in ("ease", "fade"):
        if not isinstance(s.get(k, True), bool):
            raise ValueError(f"{what}: \"{k}\" is true or false")
    return {"seconds": _number(s.get("seconds", 10), f"{what}: \"seconds\"", 1, 120), "follow": follow,
            "first": first, "last": last, "look": look, "ease": s.get("ease", True), "fade": s.get("fade", False)}


def parse(spec):
    """The checked "ending" of a mission, or None when it has none."""
    if not spec:
        return None
    if not isinstance(spec, dict) or set(spec) - KEYS:
        raise ValueError(f"\"ending\" has {', '.join(sorted(KEYS))}")
    heli = spec.get("helicopter")
    if not isinstance(heli, str) or not heli:
        raise ValueError("\"ending\": \"helicopter\" is a crewed helicopter's template")
    pilot = spec.get("pilot")
    if pilot is not None and (not isinstance(pilot, str) or not pilot):
        raise ValueError("\"ending\": \"pilot\" is a person's template")
    path = spec.get("path")
    if not isinstance(path, list) or len(path) < 2:
        raise ValueError("\"ending\": \"path\" is a list of at least two [x, y, z]")
    path = [_point(p, f"\"ending\": path point {i + 1}") for i, p in enumerate(path)]
    if path[0][0::2] == path[1][0::2]:
        raise ValueError("\"ending\": the path's first two points are the same place")
    if not isinstance(spec.get("takeoff", False), bool):
        raise ValueError("\"ending\": \"takeoff\" is true or false")
    shots = spec.get("shots")
    if not isinstance(shots, list) or not 1 <= len(shots) <= 20:
        raise ValueError("\"ending\": \"shots\" is a list of 1 to 20 camera shots")
    card = spec.get("card")
    if card is not None:
        lines = card.get("text") if isinstance(card, dict) and not set(card) - {"text", "seconds"} else None
        lines = [lines] if isinstance(lines, str) else lines
        if not isinstance(lines, list) or not lines or not all(isinstance(x, str) for x in lines):
            raise ValueError("\"ending\": \"card\" is {\"text\": [\"line\", ...], \"seconds\": 10}")
        text = "\n".join(lines)
        try:
            size = len(text.encode("cp1252"))
        except UnicodeEncodeError as e:
            raise ValueError(f"\"ending\": the card can't show {text[e.start]!r}") from None
        if size > CARD_CHARS:
            raise ValueError(f"\"ending\": the card's text is {size} characters, {CARD_CHARS} at most")
        card = {"text": text, "seconds": _number(card.get("seconds", 10), "\"ending\": the card's \"seconds\"", 2, 60)}
    return {"helicopter": heli, "pilot": pilot, "path": path, "takeoff": spec.get("takeoff", False),
            "speed": _number(spec.get("speed", 0.4), "\"ending\": \"speed\"", 0.05, 4),
            "hour": None if spec.get("hour") is None else _number(spec["hour"], "\"ending\": \"hour\"", 0, 23.99),
            "load": _number(spec.get("load", 4), "\"ending\": \"load\"", 1, 20),
            "shots": [_shot(s, f"\"ending\": shot {i + 1}") for i, s in enumerate(shots)], "card": card}


def layer_name(asset_id):
    return f"{asset_id.lower()}_ending"


def layer(asset_id, e, map_):
    """(name, encounters doc) of the layer with the helicopter and its path."""
    a, b = e["path"][0], e["path"][1]
    yaw = math.degrees(math.atan2(b[0] - a[0], b[2] - a[2]))
    doc = {"map": map_.upper(), "objects": [
        {"from": e["helicopter"], "name": HELI, "position": list(a), "yaw": yaw}],
        "paths": {PATH: {"points": [list(p) for p in e["path"]]}}}
    if e["pilot"]:
        # beside it, so what a pilot's made of loads with the layer; taken away if not needed
        doc["objects"].append({"from": e["pilot"], "name": HELI + "_pilot",
                               "position": [a[0] + 12, a[1], a[2] + 12], "yaw": yaw})
    return layer_name(asset_id), doc


def _lua(s):
    out = ""
    for b in s.encode("cp1252"):
        out += chr(b) if 32 <= b < 127 and chr(b) not in "'\\" else f"\\{b:03d}"
    return f"'{out}'"


def _xyz(p):
    return "{ %.2f, %.2f, %.2f }" % tuple(p)


def seconds(e):
    return sum(s["seconds"] for s in e["shots"]) + (e["card"]["seconds"] if e["card"] else 0)


def table(asset_id, e):
    """The contract's "ending" field in foundry_contracts."""
    shots = []
    for s in e["shots"]:
        shots.append("{ secs = %g, a = %s, b = %s%s%s%s%s }" % (
            s["seconds"], _xyz(s["first"]), _xyz(s["last"]), ", follow = 1" if s["follow"] else "",
            ", la = %s, lb = %s" % (_xyz(s["look"][0]), _xyz(s["look"][1])) if s["look"] else "",
            ", ease = 1" if s["ease"] else "", ", fade = 1" if s["fade"] else ""))
    return ("{ id = %s, layer = %s, at = %s, speed = %g, load = %g, secs = %g%s%s%s%s,\n  shots = {\n  %s } }" % (
        _lua(asset_id), _lua(layer_name(asset_id)), _xyz(e["path"][0]), e["speed"], e["load"], seconds(e),
        ", pilot = 1" if e["pilot"] else "", ", takeoff = 1" if e["takeoff"] else "",
        ", hour = %g" % e["hour"] if e["hour"] is not None else "",
        ", card = %s, cardsecs = %g" % (_lua(e["card"]["text"]), e["card"]["seconds"]) if e["card"] else "",
        ",\n  ".join(shots)))


SCRIPT = f"""
-- 0.624: a contract's "ending" (mercfoundry/ending.py), started 5 s after its
-- free roam load (after the pay screen) in place of the return to an HQ. Each
-- step is a timer; foundry_EndingCredits runs once, by its own turn or by the
-- guard set here if a step stopped.
function foundry_EndNote(s)
if Foundry_Log then Foundry_Log('ending: ' .. s) end
end
function foundry_EndingStart()
local e = tFoundryEnding
if not e or e.on then return end
e.on = 1
foundry_EndNote('starts after ' .. e.id .. ' (' .. table.getn(e.shots) .. ' shots, ' .. e.secs .. ' s with the card)')
Event_RelativeTimer('foundry_EndingGuard', 'b', e.secs + e.load + 45)
Player_DisableControl()
Actor_SetInvincible('player0', true)
Cinematic_FadeOut(1.0)
Event_RelativeTimer('foundry_EndingSet', 'b', 1.2)
end
function foundry_EndingGuard()
local e = tFoundryEnding
if e.over then return end
foundry_EndNote('NOT finished in time (step ' .. tostring(e.step) .. '): on to the credits')
foundry_EndingCredits()
end
-- behind the black screen: the layer, the HUD, the light, the player under the helicopter
function foundry_EndingSet()
local e = tFoundryEnding
e.step = 'layer'
Utility_ReadLevelFile(e.layer)
if not (Foundry_HudHide and Foundry_HudHide(1, 'ending')) then Cinematic_SignalStart() end
Video_LetterboxEffect(true)
Audio_StopMusic()
if e.hour and Foundry_SetHour then Foundry_SetHour(e.hour) Foundry_HoldHour(true) end
local v = Utility_GetActorsVehicle('player0')
if v then ActorVehicle_KickoutPassenger(v, 'player0') end
foundry_EndingUnder(e.at[1], e.at[3], e.at[2])
e.tries = 0
Event_RelativeTimer('foundry_EndingBoard', 'b', 1.0)
end
-- the player on the ground there: what's round them is what's loaded
function foundry_EndingUnder(x, z, y)
local g = Utility_GetTerrainHeightAtXZ(x, z)
Actor_SetPosition('player0', x, (g or y) + 1, z)
end
function foundry_EndingAboard()
return Utility_GetActorsVehicle('player0') ~= nil
end
function foundry_EndingBoard()
local e = tFoundryEnding
local h = '{HELI}'
e.step = 'boarding'
if not (Utility_DoesActorExist(h) and Actor_GetPosition(h) and not Actor_IsDormant(h)) then
e.tries = e.tries + 1
if e.tries < 20 then Event_RelativeTimer('foundry_EndingBoard', 'b', 0.5) return end
foundry_EndNote('the helicopter is NOT there (after 10 s): the shots play without it')
else
e.heli = h
Utility_SetSporeAllowHibernation(h, false)
Actor_SetInvincible(h, true)
Ai_CommandClearAll(h)
Ai_CommandQueue(h, 'Wait', 'hiPri')
local n = 0
for i, r in pairs(ActorVehicle_GetRiderList(h, true, false, false) or {{}}) do n = n + 1 Utility_SetSporeAllowHibernation(r, false) end
if e.pilot and Utility_DoesActorExist('{HELI}_pilot') then
if n == 0 then
Utility_SetSporeAllowHibernation('{HELI}_pilot', false)
ActorVehicle_ReceiveRider(h, '{HELI}_pilot', 'DRIVER')
else
Actor_Remove('{HELI}_pilot')
end
end
ActorVehicle_ReceiveRider(h, 'player0', 'PASSENGER')
foundry_EndNote('the helicopter is there; pilot ' .. (n > 0 and 'its own' or (e.pilot and 'put in' or 'NONE (it won\\'t fly: give a "pilot")')))
end
Event_RelativeTimer('foundry_EndingRoll', 'b', e.load)
end
function foundry_EndingRoll()
local e = tFoundryEnding
e.step = 'shots'
if e.heli then
Ai_CommandClearAll(e.heli)
if e.takeoff then Ai_CommandQueue(e.heli, 'TakeOff', 0.9) end
Ai_CommandQueue(e.heli, 'PathMove', '{PATH}', e.speed, 'oneway', 'closestnode', 'hiPri')
foundry_EndNote('flying; the player is ' .. (foundry_EndingAboard() and 'aboard' or 'NOT aboard: kept on the ground under it'))
end
Camera_DetachFromActor()
Camera_SetMode('RS_SCRIPT_VIEW')
e.i, e.t, e.under = 1, 0, 0
e.hx, e.hy, e.hz = e.at[1], e.at[2], e.at[3]
Cinematic_FadeIn(1.5)
foundry_EndingTick()
end
-- one step of the camera, each frame (Foundry_Seconds: the time gone by)
function foundry_EndingTick()
local e = tFoundryEnding
if e.over then return end
local now = Foundry_Seconds and Foundry_Seconds()
local dt = 0.033
if now and e.last then dt = now - e.last elseif now then dt = 0 end
if dt < 0 then dt = 0 elseif dt > 0.1 then dt = 0.1 end
e.last = now
e.t = e.t + dt
local s = e.shots[e.i]
if e.t >= s.secs then
e.i, e.t = e.i + 1, 0
if not e.shots[e.i] then foundry_EndingBlack() return end
if s.fade then Cinematic_FadeIn(0.5) end
s = e.shots[e.i]
foundry_EndNote('shot ' .. e.i .. '; the helicopter at ' .. e.hx .. ', ' .. e.hy .. ', ' .. e.hz)
elseif s.fade and not s.out and e.shots[e.i + 1] and e.t > s.secs - 0.6 then
s.out = 1
Cinematic_FadeOut(0.5)
end
if e.heli then
local x, y, z = Actor_GetPosition(e.heli)
if x then e.hx, e.hy, e.hz = x, y, z end
e.under = e.under + dt
if e.under > 1 then
e.under = 0
if not foundry_EndingAboard() then foundry_EndingUnder(e.hx, e.hz, e.hy) end
end
end
local k = e.t / s.secs
if s.ease then k = k * k * (3 - 2 * k) end
local cx, cy, cz = s.a[1] + (s.b[1] - s.a[1]) * k, s.a[2] + (s.b[2] - s.a[2]) * k, s.a[3] + (s.b[3] - s.a[3]) * k
if s.follow then cx, cy, cz = cx + e.hx, cy + e.hy, cz + e.hz end
local g = Utility_GetTerrainHeightAtXZ(cx, cz)
if g and cy < g + 2 then cy = g + 2 end
Camera_SetPosition(cx, cy, cz)
if s.la then
Camera_SetInterestPosition(s.la[1] + (s.lb[1] - s.la[1]) * k, s.la[2] + (s.lb[2] - s.la[2]) * k, s.la[3] + (s.lb[3] - s.la[3]) * k)
else
Camera_SetInterestPosition(e.hx, e.hy, e.hz)
end
Event_RelativeTimer('foundry_EndingTick', 'b', 0.01)
end
function foundry_EndingBlack()
tFoundryEnding.step = 'card'
Cinematic_FadeOut(2.0)
Event_RelativeTimer('foundry_EndingCard', 'b', 2.3)
end
function foundry_EndingCard()
local e = tFoundryEnding
if e.over then return end
if e.card and Foundry_Card then
Foundry_Card(e.card, e.cardsecs)
Event_RelativeTimer('foundry_EndingCredits', 'b', e.cardsecs)
else
if e.card then foundry_EndNote('no Foundry_Card (Foundry Console 0.624): the card is NOT shown') end
foundry_EndingCredits()
end
end
function foundry_EndingCredits()
local e = tFoundryEnding
if e.over then return end
e.over = 1
foundry_EndNote('the credits')
Video_LetterboxEffect(false)
Utility_PlayMovie('{CREDITS}')
end
"""
