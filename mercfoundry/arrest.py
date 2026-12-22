"""A scripted arrest (0.618): Foundry_Arrest and Foundry_Grieve, two Lua
functions a mod's own script can call. The build adds the text below to the
end of any scripts/<name>.lua that names either (with_helper).

The acts themselves are Foundry Console's: Foundry_Strike, Foundry_Subdue and
Foundry_SeatCaptive (docs/OVERLAY.md). This is their order, their waits, and
what ends it early. The game has no clip of a soldier carrying someone (only
the player's), so the captive goes from the ground to his seat in a cut, held
up to 6 s for a moment the player isn't looking."""

import re

NAMES = ("Foundry_Arrest", "Foundry_Grieve")

LUA = r"""
-- added by mercfoundry (arrest.py): Foundry_Arrest, Foundry_Grieve
foundry_tArrests = foundry_tArrests or {}
foundry_tGrief = foundry_tGrief or {}
function foundry_ArrestLog(s)
if Foundry_Log then Foundry_Log(s) end
end
function foundry_ArrestD2(a, b)
local ax, ay, az = Actor_GetPosition(a)
local bx, by, bz = Actor_GetPosition(b)
if not ax or not bx then return 1000000 end
return (ax - bx) * (ax - bx) + (az - bz) * (az - bz)
end
function foundry_ArrestOk(a)
return a and Utility_DoesActorExist(a) and Actor_IsAlive(a)
end
-- in a vehicle (Utility_GetActorsVehicle gives someone on foot themself)
function foundry_ArrestIn(a, v)
local w = Utility_GetActorsVehicle(a)
if not w then return false end
w = Utility_GetActorAsInt(w)
if v then return w == Utility_GetActorAsInt(v) end
return w ~= Utility_GetActorAsInt(a)
end
function foundry_ArrestStep(t, step, text)
t.step = step
t.at = 0
t.asked = nil
foundry_ArrestLog(t.name .. ': ' .. step .. ': ' .. text)
end
function foundry_ArrestEnd(t, result)
t.over = true
if foundry_ArrestOk(t.victim) then Actor_SetInvincible(t.victim, false) end
if result ~= 'done' then
for i, s in ipairs(t.men) do
if foundry_ArrestOk(s) then Ai_CommandClearAll(s) end
end
end
foundry_ArrestLog(t.name .. ': over: ' .. result)
if t.done then t.done(result, t.victim, t.vehicle) end
end
-- Foundry_Arrest(soldier1, soldier2, victim, vehicle[, options]): true, or
-- false and why. Options (a table, all optional): path, speed (0.6): the way
-- off; wife, cue, every: Foundry_Grieve for her as he is first struck; near
-- (15): metres from him the vehicle stops; seat: his passenger seat, a letter
-- ('C' for RiderType_C); else a back one; name (for the log); done:
-- function(result, victim, vehicle), result 'done' or why it ended early;
-- keep = true: nobody is removed at the end.
function Foundry_Arrest(s1, s2, victim, vehicle, o)
o = o or {}
foundry_nArrest = (foundry_nArrest or 0) + 1
local name = 'arrest ' .. (o.name or foundry_nArrest)
local why
if not (Foundry_Strike and Foundry_Subdue and Foundry_SeatCaptive) then why = 'Foundry Console is older than 0.618'
elseif not foundry_ArrestOk(victim) then why = 'no living victim'
elseif not foundry_ArrestOk(vehicle) then why = 'no vehicle'
elseif not foundry_ArrestOk(s1) and not foundry_ArrestOk(s2) then why = 'no living soldier' end
if why then
foundry_ArrestLog(name .. ': refused: ' .. why)
return false, why
end
local t = { name = name, men = {}, victim = victim, vehicle = vehicle, path = o.path, speed = o.speed or 0.6,
wife = o.wife, cue = o.cue, every = o.every, near = o.near or 15, seat = o.seat, done = o.done, keep = o.keep, swings = 0 }
if s1 then table.insert(t.men, s1) end
if s2 then table.insert(t.men, s2) end
for i, a in ipairs({ victim, vehicle, s1 or vehicle, s2 or vehicle }) do Utility_SetSporeAllowHibernation(a, false) end
Actor_SetInvincible(victim, true)
Ai_CommandClearAll(victim)
Ai_CommandQueue(victim, 'Wait', 300, 'hiPri')
table.insert(foundry_tArrests, t)
foundry_ArrestStep(t, 'coming', 'the vehicle to within ' .. t.near .. ' m of him')
if not foundry_bArrestTick then
foundry_bArrestTick = true
Event_RelativeTimer('foundry_ArrestTick', 'b', 0.25)
end
return true
end
function foundry_ArrestTick()
local left = {}
for i, t in ipairs(foundry_tArrests) do
t.at = t.at + 0.25
foundry_ArrestRun(t)
if not t.over then table.insert(left, t) end
end
foundry_tArrests = left
if table.getn(left) > 0 then Event_RelativeTimer('foundry_ArrestTick', 'b', 0.25)
else foundry_bArrestTick = nil end
end
-- the soldier nearest the victim swings at him, the other one than last time
-- if he's in reach (2.5 m) too; nil if nobody is
function foundry_ArrestSwing(t, last)
local best, d
for i, s in ipairs(t.men) do
local e = foundry_ArrestD2(s, t.victim)
if s == last then e = e + 6.3 end
if (e <= 6.3 or (s == last and e <= 12.6)) and (not best or e < d) then best = s d = e end
end
if not best then
foundry_ArrestLog(t.name .. ': strike ' .. (t.swings + 1) .. ': nobody within 2.5 m of him')
return nil
end
local ok, how = Foundry_Strike(best, t.victim)
foundry_ArrestLog(t.name .. ': strike ' .. (t.swings + 1) .. ': ' .. tostring(best) .. ': ' .. tostring(how))
if not ok then return nil end
return best
end
function foundry_ArrestRun(t)
local men = {}
for i, s in ipairs(t.men) do
if foundry_ArrestOk(s) then table.insert(men, s) end
end
if table.getn(men) < table.getn(t.men) then foundry_ArrestLog(t.name .. ': a soldier is dead, ' .. table.getn(men) .. ' left') end
t.men = men
if not foundry_ArrestOk(t.victim) then foundry_ArrestEnd(t, 'the victim is dead or gone') return end
if not foundry_ArrestOk(t.vehicle) then foundry_ArrestEnd(t, 'the vehicle is destroyed or gone') return end
if table.getn(men) == 0 then foundry_ArrestEnd(t, 'both soldiers are dead') return end
if t.step == 'coming' then
if foundry_ArrestD2(t.vehicle, t.victim) <= t.near * t.near then
Ai_CommandClearAll(t.vehicle)
Ai_CommandQueue(t.vehicle, 'Wait', 300, 'hiPri')
foundry_ArrestStep(t, 'stopping', 'the vehicle told to wait')
elseif t.at >= 90 then foundry_ArrestEnd(t, 'the vehicle never came near him (90 s)') end
elseif t.step == 'stopping' then
if t.at >= 2 then
for i, s in ipairs(men) do Ai_Command(s, 'Exit', 'hiPri') end
foundry_ArrestStep(t, 'out', table.getn(men) .. ' told to get out')
end
elseif t.step == 'out' then
local aboard = 0
for i, s in ipairs(men) do if foundry_ArrestIn(s) then aboard = aboard + 1 end end
if aboard == 0 then foundry_ArrestStep(t, 'walk', 'both on foot, going to him')
elseif t.at >= 15 then
if aboard == table.getn(men) then foundry_ArrestEnd(t, 'nobody got out (15 s)') else
foundry_ArrestStep(t, 'walk', aboard .. ' still aboard after 15 s, going on') end
end
elseif t.step == 'walk' then
if not t.asked or t.at - t.asked >= 6 then
t.asked = t.at
for i, s in ipairs(men) do
if not foundry_ArrestIn(s) then
Ai_CommandClearAll(s)
Ai_CommandQueue(s, 'MoveToActor', t.victim, 0.5, 1.2, 'hiPri')
end
end
end
local close = 0
for i, s in ipairs(men) do if foundry_ArrestD2(s, t.victim) <= 5 then close = close + 1 end end
if close == table.getn(men) or (close > 0 and (t.first or t.at) + 3 <= t.at) then
foundry_ArrestStep(t, 'strike', close .. ' at him')
elseif close > 0 then t.first = t.first or t.at
elseif t.at >= 40 then foundry_ArrestEnd(t, 'nobody reached him (40 s)') end
elseif t.step == 'strike' then
-- a swing, his hit clip 0.5 s in, the other man's at 1.5 s, down at 2.5 s
if t.swings == 0 or (t.swings == 1 and t.at >= t.hit + 1) then
local by = foundry_ArrestSwing(t, t.by)
t.by = by
t.swings = t.swings + 1
t.hit = t.at + 0.5
t.owed = true
if t.swings == 1 and t.wife then Foundry_Grieve(t.wife, t.cue, t.every) end
elseif t.owed and t.at >= t.hit then
t.owed = nil
Foundry_Subdue(t.victim, true)
elseif t.swings == 2 and not t.owed and t.at >= t.hit + 0.5 then
local ok, how = Foundry_Subdue(t.victim)
if ok then foundry_ArrestStep(t, 'down', 'subdued')
elseif t.at >= 8 then foundry_ArrestEnd(t, 'he could not be subdued: ' .. tostring(how)) end
end
elseif t.step == 'down' then
if t.at >= 3 then foundry_ArrestStep(t, 'load', 'to his seat, once the player looks away (6 s at most)') end
elseif t.step == 'load' then
local seen = Foundry_Sees and Foundry_Sees('player0', t.victim)
if not seen or t.at >= 6 then
local ok, how
if t.seat then ok, how = Foundry_SeatCaptive(t.vehicle, t.victim, t.seat) end
if not ok then ok, how = Foundry_SeatCaptive(t.vehicle, t.victim) end
if not ok then foundry_ArrestEnd(t, 'no seat for him: ' .. tostring(how)) return end
Actor_SetInvincible(t.victim, false)
foundry_ArrestStep(t, 'board', how .. (seen and ' (in the player\'s sight)' or ' (unseen)') .. '; the soldiers told to get in')
end
elseif t.step == 'board' then
local out = 0
for i, s in ipairs(men) do
if not foundry_ArrestIn(s, t.vehicle) then
out = out + 1
if t.at >= 20 then
ActorVehicle_ReceiveRider(t.vehicle, s, 'PASSENGER')
elseif not t.asked or t.at - t.asked >= 8 then
Ai_CommandClearAll(s)
Ai_CommandQueue(s, 'Operate', t.vehicle, 'passenger', 'hiPri')
end
end
end
if not t.asked or t.at - t.asked >= 8 then t.asked = t.at end
if out == 0 or t.at >= 20 then
Ai_CommandClearAll(t.vehicle)
if t.path then Ai_CommandQueue(t.vehicle, 'PathMove', t.path, t.speed, 'oneway', 'closestnode', 'hiPri') end
foundry_ArrestStep(t, 'away', (out > 0 and (out .. ' put aboard after 20 s; ') or '') .. (t.path and ('driving off along ' .. t.path) or 'no path given: the script drives it'))
if not t.keep and Foundry_RemoveUnseen then
for i, s in ipairs(men) do Foundry_RemoveUnseen(s, 40, 250) end
Foundry_RemoveUnseen(t.victim, 40, 250)
Foundry_RemoveUnseen(t.vehicle, 40, 250)
end
foundry_ArrestEnd(t, 'done')
end
end
end
-- Foundry_Grieve(actor[, cue[, every]]): she crouches where she is (retail's
-- inspectors' cower, fb_crouch_idle) for as long as she lives, and cries cue
-- each `every` s (5) while the player is within 60 m. Foundry_Grieve(actor,
-- false) ends it.
function Foundry_Grieve(a, cue, every)
local id = Utility_GetActorAsInt(a)
if cue == false then
if foundry_tGrief[id] then
foundry_tGrief[id] = nil
if foundry_ArrestOk(a) then Ai_CommandClearAll(a) end
foundry_ArrestLog('grief: ' .. tostring(a) .. ' let go')
end
return true
end
if not foundry_ArrestOk(a) then
foundry_ArrestLog('grief: ' .. tostring(a) .. ': refused: not there, or dead')
return false
end
Ai_CommandClearAll(a)
foundry_tGrief[id] = { a = a, cue = cue, every = every or 5, wait = 0, crouch = 0 }
foundry_ArrestLog('grief: ' .. tostring(a) .. ' crouched, ' .. (cue and ('crying ' .. cue .. ' each ' .. (every or 5) .. ' s') or 'no cue given'))
if not foundry_bGriefTick then
foundry_bGriefTick = true
foundry_GriefTick()
end
return true
end
function foundry_GriefTick()
local left = false
for id, g in pairs(foundry_tGrief) do
if not foundry_ArrestOk(g.a) then foundry_tGrief[id] = nil
else
left = true
if not Actor_IsDormant(g.a) then
g.crouch = g.crouch - 1
if g.crouch <= 0 then
g.crouch = 30
Ai_CommandDefault(g.a, 'Wait', 600, 'crouched', 'medPri')
end
g.wait = g.wait - 1
if g.cue and g.wait <= 0 and foundry_ArrestD2(g.a, 'player0') <= 3600 then
g.wait = g.every
Audio_PlaySound(g.cue, g.a)
end
end
end
end
if left then Event_RelativeTimer('foundry_GriefTick', 'b', 1) else foundry_bGriefTick = nil end
end
"""


def uses(source):
    """Whether a script calls either (a comment's or its own definition's
    mention isn't a call)."""
    code = re.sub(r"--\[\[.*?\]\]|--[^\n]*", "", source, flags=re.S)
    return any(re.search(rf"(?<!function )\b{n}\b", code) and not re.search(rf"\bfunction\s+{n}\b", code) for n in NAMES)


def with_helper(source):
    """The script, with the functions at its end if it uses them."""
    return source.rstrip() + "\n" + LUA if uses(source) else source
