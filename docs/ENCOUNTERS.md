# Layers, encounters and missions

How missions put soldiers and vehicles into the world, and how a mod adds its own layers and contract missions. Established from retail data and scripts. Tested in game (2026-11-08).

## How the game does it

- **Layers.** A world layer is a set of records with one name: `world` (objects), `encounter`, `path`, `lineregion`, `region` and a `list`. Mission and gameflow scripts load a layer with `Utility_ReadLevelFile('<layer>')` (`'\SW\<layer>'` in gameflow). This reads the layer's list, which names what to load: `[world]` / `[encounter]` / `[path]` ... `load <layer>`, plus the models, textures and animations it needs. The opening mission (`playable_intro_mission`) reads `swn_allies0` and its `_enc_` layers, then calls `Allies0Init()` and later `Allies0Begin()` from the `allies0` script.
- **Encounters.** An encounter has named point sets (`A`, `B`, ...) and named squads. A squad records how many members it has and which point sets it uses. Objects join a squad through their own `encounter` and `squad` properties; there is no separate squad-type table.
- **Scripts** command squads by name: `Squad_Command(encounter, squad, 'TacticalMove', 'A', 'hiPri')`, `Squad_CommandQueue`, `Squad_GetAllActors`, `Squad_ReportStatus`, `Squad_SetHostileRange`. Single actors take `Ai_Command(name, ...)`.

## Adding a layer in a mod

`encounters/<layer>.json` describes a new layer. The build writes its world, encounter and list records into `assets.dsk`:

```json
{
 "map": "SWN",
 "encounters": [{
   "name": "FoundryAmbush",
   "points": {"A": [[1534.0, -1.0, 1830.0], [1538.0, -1.0, 1830.0]]},
   "squads": [{
     "name": "Squad1", "points": ["A"],
     "members": [
       {"from": "RoadblockRunner", "name": "FoundryAmbushNk01", "position": [1532.4, -1.6, 1787.8], "yaw": 0},
       {"from": "RoadblockRunner", "name": "FoundryAmbushNk02", "position": [1538.2, -1.8, 1788.8], "yaw": 0, "set": {"hitPoints": "500"}}
     ]}]}],
 "objects": [{"from": "jeep7", "name": "FoundryJeep", "position": [1540, -1, 1800], "yaw": 90}]
}
```

- **Copying objects:** `from` names any existing world object, a `template_*` or a placed one. For unnamed scenery, `"from": "model:global_sandbagsstraight"` copies the first placed object with that model, preferring the layer's own map. Its model and all its properties are copied. Members get `encounter`, `squad` and `path: none`, and `set` overrides any property. Names must be new and unique.
- **Squads in the game's own encounters:** `"game_squads": [{"layer": "sw_poi_kaesong", "encounter": "poi_kaesong", "name": "Squad1", "points": ["A"], "members": [...]}]`. The members are built into this layer (give it `"load": "map"`, or load it from a script); the squad record is added to the game's encounter by name, after layout changes. Its point sets must be ones the encounter has. Scripts then command it like the game's own: `Squad_Command('poi_kaesong', 'Squad1', 'TacticalMove', 'B', 'hiPri')`.
- **Assets:** copy objects whose assets are already loaded where the layer is used, for example soldiers from a layer the same mission loads. Otherwise list what to load under `"loads": {"model": [...], "texture": [...], "animation": [...]}`.
- **Positions:** world x, y, z in metres (Foundry Console's Position line). Yaw is in degrees. Lower z is north.
- **Map:** `map` is the layer's terrain tag (`SWN` for the opening map).
- **Names and the game's limit:** a level's named objects all go in one table of 2047 names (every layer it loads, templates too). Past that, a name is left out: before the 0.467 port the load hung for ever.  
  - `"unnamed": true` writes the layer's objects without names, as retail's buildings are.
  - `"unnamed_members": true` (0.467) does the same for its squads' members. Retail has 1,640 people in squads with no name: a squad finds its members by their encounter and squad, not by name.
  - A member or object with `"named": true` keeps its name: one a script or a mission names, or a gate (`until`) removes. An unnamed one in an `until` layer stays until the map loads again, and the build warns.
  - The build's log gives each new map's count and warns past 1,897. It counts the map's layers, challenge locations (they load with the map) and the template layers (each named template takes a name). For each contract it counts only the larger of its `until` and `after` layers, since those never load together. A contract's own layers add theirs while it runs.

A layer can also have paths, for patrols and routes:

```json
"paths": {
 "foundry_patrol": {
  "points": [[1530, -1, 1855], [1545, -1, 1855], [1545, -1, 1870], [1530, -1, 1870]],
  "pauses": {"0": 3.0},
  "links": [{"path": "foundry_patrol", "their_point": 0, "our_point": 3}]
 }
}
```

- **Pauses:** seconds to wait at a point.
- **Links:** join one of this path's points (`our_point`, default its last) to a point on another path (`their_point`, default its first). Retail paths chain this way, and linking the last point back to the first makes a loop.
- **Following a path:** send an actor along it with `Ai_Command('<actor>', 'Patrol', 'foundry_patrol', '1.0', 'hiPri')`. Objects can also carry a `path` property.

Tested in game (2026-11-08): an allied soldier copied into a new layer patrolled such a loop when ordered.

A layer can also have boundaries: named polygons that scripts watch and switch on and off.

```json
"boundaries": {
 "foundry_m9_zone": {"points": [[1470, 31, 785], [1502, 31, 785], [1502, 31, 815], [1470, 31, 815]]},
 "my_killbox": {"points": [[...], [...], [...]], "properties": {"type": "killbox", "TestInside": "false"}}
}
```

- **Plain triggers.** Without properties a boundary is a trigger zone. About half of the 518 retail boundaries are like this.
- **Typed areas.** `type` gives an area behaviour. Retail uses:
  - `killbox`: restricted area; air strikes come when you're outside it with `TestInside` false;
  - `radiation`, with `RateOfDamagePerSecond`;
  - `water`;
  - `atmosphere`;
  - `ambience`, with `sound` and `width`;
  - `faction`, with `faction`.
- **Overlapping ambience zones.** The game plays one ambience zone: the first in load order that the player is in. There's no blend, and a smaller zone doesn't win on its own.
  - A zone turns on when you step inside it. It stays on until you're `width` metres outside its edge.
  - The build writes each ambience zone that lies inside another before it, deepest first. So a room's zone inside a town's zone just works. The build log says which zones it moved.
  - This order holds within one record: a map's `boundaries.json`, or one layer. A zone in another layer has no set order against these.
  - Give an indoor zone a small `width` (about 5), or the room's sound follows you down the street.
  - The game's sound list holds 64 entries. Ambience zones share them with script sounds, and a zone past the 64th is silent.
  - Retail has one nested pair: `snd_nkbase` inside `snd_sariwon`, listed after it. So the base's own ambience never plays there.
- **Scripts:** `Event_ActorInBoundary('Func', 'b', 'player0', 'foundry_m9_zone', TRUE)` calls `Func` when the actor enters (FALSE: when it leaves). `Boundary_Enable('my_killbox', TRUE)` switches a boundary on.

Retail boundaries all have the same chunks (`lrg_`: `NAME`, `INFO` = `u16` 0, `u16` properties, `u16` points, then `PROP` name/value pairs and `PNTS`). The build writes them in that order and adds `[lineregion]` to the layer's list.

Tested in game (2026-11-08): a trigger zone in the test mission's layer showed its message when the player entered it.

Regions are boxes and spheres in a layer, written to its `region` record:

```json
"regions": {"foundry_m10_site": {"type": "box", "position": [1525, 31, 830], "size": [20, 10, 20], "yaw": 0}}
```

`size` is `[x, y, z]`, or one number for all three; `properties` adds more name/value pairs. Retail has 42 regions. Most are map-wide effect areas (`fx_leaves`, `fx_ash`) and sound areas. Missions use a few as places:

- `Region_GetPosition('foundry_m10_site')` returns its centre. `util_SetupSingleTargetRegionObjective` uses it to put an objective marker there.
- `Event_ActorToLocationProximity('Func', 'b', 'player0', 'foundry_m10_site', 25, TRUE, TRUE)` calls `Func` when the actor comes within 25 m. Delivery objectives use it this way.

Scripts don't use regions as trigger zones; use a boundary for that.

Tested in game (2026-11-09): a box in the test contract's layer. `Region_GetPosition` returned its position and the proximity event fired within 25 m.

A layer can also load by itself with its map:

```json
{"map": "SW", "load": "map", "objects": [...]}
```

The build generates a script, `foundry_layers`, that loads such layers
whenever free roam starts on their map. It's hooked into `global`'s
`LoadNoMissionState`, right after the HQ bouncers spawn. A layer is loaded
again only if it's gone: when its first named object no longer exists, for
example after a mission reset the map. This works on the free-roam maps (`SW`,
`NW`). The editor marks the layers it makes this way.

Load the layer and command it from a script (a mod's `scripts/<name>.lua`). For example, in a copy of `allies0`:

```lua
function Allies0Init()
Utility_ReadLevelFile('foundry_ambush')
...
function FoundryAmbushGo()
Squad_Command('FoundryAmbush', 'Squad1', 'TacticalMove', 'A', 'hiPri')
end
```

Tested in game (2026-11-08): the layer above (three NK soldiers copied from the roadblock runner) loaded from the opening mission's script, and the soldiers appeared and attacked.

## New missions

How a contract runs, all in the game's scripts:

1. **The arc.** Each faction has an ordered list of missions per map, in `util_GetMissionArcTable()` in the `util_misc` script. Allies on `sw` is `{ 1, 3, 4, 5, 6, 8 }`. `current_<faction>_mission` (scribble memory) holds the position in that list.
2. **Launch.** `global`'s `LoadMission(map, faction, position)` turns the position into an asset ID (`sw_allies3`) and runs the script of that name.
3. **Script list.** The game only runs scripts that a loaded list names under `[script]`. Each map's own list (`sw`, `nw`) names its mission scripts.
4. **Start-up.** The mission script's `ScriptInit()` calls `mission_GenericInit()`. That reads the mission's `mission.ini` section (fee, title and description string keys) and loads the layer named after the mission.
5. **End.** The script finishes with `mission_MissionComplete()` or `mission_MissionFailure()`. Optional hooks such as `custom_InitialNotifications`, `post_InitialNotifications` and `pre_MissionComplete` change the standard flow.

A mod mission is three files named after its asset ID, `<map>_<faction><number>`:

- `missions/sw_allies9.json`:

  ```json
  {
   "after": 8,
   "title": "Foundry Field Test",
   "description": "Clear an NK squad near the Allied HQ.",
   "mail": {"sender": "mail.senders.techgal", "subject": "Contract: 'Foundry Field Test'",
            "body": "An NK squad has dug in just north of our HQ..."},
   "strings": {"sw.allies9.obj.killsquad.start": "Eliminate the NK squad north of the HQ"},
   "ini": {"ContractFee": 50000}
  }
  ```

  The build:
  - adds 9 to the allies `sw` arc, after mission 8 (at the end without `after`);
  - lists `sw_allies9` under `[script]` in the `sw` list;
  - adds `[SW_Allies9]` and its `MissionName` to `mission.ini` (written into the mod as `DATAxbox/mission.ini`), copied from the faction's first mission on the map, with `ini` applied;
  - puts `title` and `description` in the always-loaded `missioninfo` text, under the keys retail uses (`MissionInfo.MissionTitle.SWAllies9`), and points the section at them;
  - adds the opening mail, `sw_allies9_initial`, to `DATAPOD/emails.ini`. `mission_GenericInit` posts it when the contract starts.

  The mail's subject and body and the `strings` (objective texts, messages) go in a new text record named after the mission. The mission's layer loads it under `[registry]`, as retail missions do with theirs. Strings filed anywhere else aren't loaded during the mission, and `Utility_GetStringById` returns nothing.
- `scripts/sw_allies9.lua`: the mission script. One with an objective:

  ```lua
  tSquad = { 'FoundryM9Nk01', 'FoundryM9Nk02', 'FoundryM9Nk03' }
  iDown = 0
  function ScriptInit()
  Utility_LoadUtilityScript('mission')
  Utility_LoadUtilityScript('mission_objective')
  Utility_LoadUtilityScript('mission_objectiveverb')
  Utility_LoadUtilityScript('util_misc')
  mission_GenericInit()
  end
  function post_InitialNotifications()   -- after the contract mail
  sObj = Utility_GetStringById('sw.allies9.obj.killsquad.start')
  mission_ObjectiveDestroy{ callbackFunc = SoldierDown, objectiveName = 'killsquad',
                            objectiveDesc = sObj, actorName = tSquad }
  util_ObjMsgPrint{ sMsg = sObj, sType = 'PRI_OBJ_ADD', vIdx = 1,
                    tCounter = { vCurr = 0, vLim = 3 }, sObjective = 'killsquad' }
  end
  function SoldierDown(sActor, bComplete, sObjName)
  iDown = iDown + 1
  util_ObjMsgPrint{ sMsg = sObj, sType = iDown >= 3 and 'PRI_OBJ_CMPL' or 'PRI_OBJ_UPD_POS', vIdx = 1,
                    tCounter = { vCurr = iDown, vLim = 3 }, sObjective = 'killsquad' }
  if iDown >= 3 then mission_RemoveObjective('killsquad') mission_MissionComplete() end
  end
  ```

  `mission_ObjectiveDestroy` marks its targets in the world and on the minimap. `util_ObjMsgPrint` shows the objective line and counter. The `mission_objectiveverb` script also offers `mission_ObjectiveAction`, `mission_ObjectiveSubdue`, `mission_ObjectiveExtract` and `mission_ObjectiveDisable`.
- `encounters/sw_allies9.json`: the mission's layer. Copied objects bring their own layer's model, texture and animation loads, so soldiers from any mission work (`"copy_loads": false` turns that off).

The build warns about any new script that no list names: the game silently ignores those.

### Objectives without a script

A mission file with `"objectives"` and no `scripts/<id>.lua` gets its script from the build (the editor's Missions panel writes these files):

```json
{
 "title": "Clear the crossing", "description": "...", "mail": {...}, "ini": {"ContractFee": 150000},
 "objectives": [
  {"type": "goto", "text": "Go to the marked area", "zone": "foundry_zone1"},
  {"type": "destroy", "text": "Destroy the squad", "squad": "sw_china9encounter1:sw_china9squad1"}
 ],
 "start": {"position": [-1312.45, 20.27, 1109.05], "heading": 0}
}
```

- Main objectives run one after another, and then the contract completes. The script is Lua 5.0, as the game's are.
- `"bonus": <dollars>` makes an objective a bonus objective, as retail's (`BON_OBJ_ADD`, `OBJECTIVE_TYPE_SECONDARY` and secondary markers): optional and active from the start alongside the main ones. When the main objectives are done, open bonus objectives show `BON_OBJ_FAIL`, and the script sets the payout (`Utility_WriteMissionData{ fBonusFee = ... }`, as `nw_allies2` and `nw_china2` do) to the flat bonus plus the rewards of those done. `mission.ini`'s `BonusFee` holds the most it can pay, the flat bonus plus every reward. A mission needs at least one main objective.
- `destroy` takes a squad, as `"encounter:squad"` (or a squad's name when it is unique), or `"targets"`, a list of actor names. It uses `mission_ObjectiveDestroy`, which marks each target in the world and on the minimap, with a counter.
- `goto` takes a zone (a boundary), done when the player enters it (`Event_ActorInBoundary`). The zone's centre gets a marker on the minimap and GPS, as `sw_sk2` marks its spots (`Objective_SetTargetVector` with `'location'`, not drawn in the world). `"marker": false` leaves it unmarked.
- Squads and zones can sit in the mission's own layer or in the mod's map layers (`"load": "map"`). Map layers load only in free roam, so the script loads the ones its objectives use (`Utility_ReadLevelFile`).
- `"start"` moves the player there at the start of the mission and turns them to `heading` (degrees; 0 faces +z, as placed objects' yaw and the editor's markers: the generated `Actor_SetYaw` gets 180 - heading, as an actor's yaw reads 180 - a placed object's; before 0.474 it got heading + 180, right only at 0 and 180), as retail missions do (`Actor_SetPosition`, `Actor_SetYaw`).
- The objective texts become strings in the mission's text record (`<map>.<faction><n>.obj.foundry<k>`).
- `mission.ini`'s section is copied from the faction's first mission on the map, and that one's `BonusFee` (10000 for `SW_China1`) is meant for retail optional objectives: scripts zero it when they're missed. A mission with objectives gets no copied bonus: its flat bonus is the `"ini"` `BonusFee` (the editor's Flat bonus), else 0.

Tested in game (2026-11-14): `sw_china9`, made in the editor (a go-to zone in the mod's map layer, then 20 civilians, and in a second run 20 NK soldiers, in the mission's layer). The contract mail arrived, the player started at the set point, the zone's marker showed on the minimap, the destroy objective marked the squad and counted it down, and the contract completed and paid its fee. A bonus objective added later paid its reward on top when done.

### More objectives, fail conditions and radio lines

The generated script also handles:

- `{"type": "escort", "squad": ..., "zone": ...}`: the squad follows the player (their earlier orders cleared, then `Ai_CommandDefault(actor, 'Follow', 'player0', 'medPri')`, 0.425; retail's downed pilots use loPri); done when every survivor is in the zone (entering it, or found there by a look each second, 0.425: one riding in a vehicle counts); the mission fails when they all die (the message is `"lost"`, or a default).
- `{"type": "destroy", "targets": [names]}`: named objects (a building, a vehicle) as well as, or instead of, a `"squad"`. Any number: the game has 32 marker slots for everything marked at once, so a destroy marks 8 at a time and the next as one goes down (0.445); every target counts, including any already dead when it starts. `"need": 10` makes a destroy objective done after that many (its counter counts to it); on an escort objective (0.425) it's done once that many have arrived, and the mission fails once fewer than that many can still arrive.
- A deliver objective whose vehicle was destroyed before it started (0.550; during the objective before, whose watch that was) is lost at once, as its destruction would have been: "foundry<N>: <vehicle> was destroyed before it started: lost" (it waited forever before).
- `{"type": "board", "squad": ... or "targets": ...}` (0.394): done when every one of them is aboard a vehicle at the same time (0.425: `Ai_IsPassenger` looked at twice a second; one getting out comes off the count); one killed first fails it. Give them a `board` order to get them in.
- `"type": "morale"` (0.431): retail's Kaesong meter (sw_sk1), a bar on the HUD from 0 to 100 (`"meter"`: its label, default "Morale"; retail's `[bar%02d]` line via Ui_ObjectiveTrayPrint). Each second it loses `"drain"` (default 0.5); each of `"foes"` (`"encounter:squad"` or a list, waves included) seen alive and then dead adds `"gain"` (2); each of `"friends"` killed takes `"loss"` (3); each foe getting into `"zone"` takes `"breach"` (12.5) once; once the player has been in `"stay"` (default the zone), more than 5 s outside it takes `"abandon"` (10) a second and shows `"leave_text"`. Empty fails the contract with `"lost"`. Done after `"seconds"`, or with `"foes_dead": true` once every foe is dead (both: whichever comes first). `"start"` (1 to 100) sets where it begins; without it a morale objective carries on from the last one's value (100 for the first), so a chain of them (each its own position and text, with waves and orders on `starts:N`) is retail's "Defend the next position!". Retail's numbers on this scale: an NK soldier killed +2, a jeep +4, a BTR +7.5, an SK soldier -3, a breach -12.5, away -10/s, drain 0.5/s. Not a bonus.
- `"on_foot": true` (0.428) on a defend objective: its clock runs only while every living target is on foot; while one is aboard a vehicle it stops (keeping what's left) and `"foot_text"` is shown (default "Get them out of the vehicle."). On an escort objective, a member riding into the zone hasn't arrived until they're on foot there.
- `"post": [x, y, z]` (0.475, a defend objective with `"on_foot"`; Gaza's Eyewitness reporter): out of the vehicle (an `Exit` order if they're aboard), each target runs to the post (0.479: `MoveToActor` to a marker the build puts there in the mission's own layer, `foundry_post_<id>_<n>`, a copy of retail's sw_allies5 journalist's filming spot, as that mission moves its journalist; at `"post_speed"`, above 0 to 1, default 1, a run; or `"post_path"`, a path of yours ending there, with `PathMove`; 0.480: ordered again when they've got no closer in 5 s, and after 20 s without getting there they film where they stand, the clock running; the log says how far they are, and whether the order was refused or the marker is missing). One who gets back in on their own mid-post (the player's horn) rides along with the clock stopped, and gets out again once the vehicle stands still within 30 m of the post (or of where it was parked) for 10 s; 0.482: if the vehicle is driven 40 m from where it was parked while they run or film, they go back to it as a passenger (clock stopped, asked again every 10 s), ride along, and run to the post again once it's back, holds there (`Wait`), faces `"watch"` (a spot, a zone's centre, or an actor where it is then) and loops `"film_clip"` (default `all_american_ub_law_upright_aim_idle`, the press camera's aim: retail's press table plays it for its cameraman's aim and fire; `false` for none; 0.490: played again every 2 s, since the AI's own upper-body updates replace it; 0.496: with "watch" a spot, the build puts a second invisible marker there, `foundry_watch_<id>_<n>`, and while filming the target's AI has its attention turned to it, or to a "watch" actor, each second, as retail's press AI turns to what happens near it (Foundry Console's `Foundry_AiLookAt`; the log says "aiming at <marker> (attention type, handle, wanted, distance)" or "NOT aiming at"), and 0.486: faced again each second when more than 15 degrees off, the post's marker itself turned toward "watch"). 0.497: all that holding is now only with `"film_free": false`; by default (`true`) they're left to their own AI while filming: no `Wait` order, no clip (unless `"film_clip"` is given, played once), no turning back, just faced to "watch" on arrival and the AI's attention turned to it each second, and within 12 m of the post counts as there (Gaza's ambient press, with no orders, point their cameras; the held reporter never did). The log's arrival line ends "left to his own AI (no orders)" or "held (Wait)". The clock runs only while they're at the post (within 4 m); one knocked or led off is sent back and the clock stops. When it runs out they go back into `"vehicle"` as a passenger (default: the vehicle of the last deliver objective before it; `Operate ... 'passenger'`, asked again every 10 s), and the objective is done once they're all seated (`"back_in": false`: done as the clock runs out). The mission log notes each step ("running to the post", "at the post", "filming done, back to the vehicle", "back in the vehicle"); contracttest plays it (Exit, the run, the boarding take a few seconds each) and says when the post's marker isn't in the build's layers. 0.541: held (`"film_free": false`), the camera's raise is the handle `ub_upright_aim_stand` of his animation table (`"film_handle"`; the press table's aim, its clip `all_american_ub_law_upright_aim_idle` looped at priority 40), played with `Actor_PlayHumanAnimationByHandleInGame` as retail plays animations on actors in the world; the clip by name (`Actor_PlayHumanAnimation`, retail's cutscene call) was replaced by the AI's idle, and Gaza's reporter never raised his camera. `"film_clip"` still plays a clip by name. Logged "film: <actor> playing handle ub_upright_aim_stand facing <target>", or "refused (not in his animation table?)". 0.554: that handle plays once (the game's call takes no loop flag; the 0.551 reporter lowered his camera after 2 s and raised it again on each replay), so once it ends `"film_hold"` (default `all_american_ub_law_upright_aim_idle`; `false` for the old replay) plays by name, looped, and is left playing ("film: <actor> raise ended after 2.1 s; holding with <clip> looped", then "holding (no replay)"); if that too stops, the raise plays again. Turned back to "watch" only past 30 degrees, and not again when the game reads the same yaw back after setting it ("yaw reads 0 again after being set to 225: not set again"). Once the post takes them, the escort's Follow default on the player is replaced by a `Wait` default (retail's way) and their pace and a "vehicle": "player" ride are held until the post is done (the game's follow had put the reporter back in the player's car: "got back in (the horn?)"); logged "board: held off while <actor> films (<objective>): follow default dropped (Wait), pace off, ride held". A "watch" list none of whose actors is there yet falls back to the "watch" spot. 0.555: the handle is played through Foundry Console's `Foundry_PlayHeld(actor, handle, 45)`: the press table's aim loops (flags 0x2015) at priority 40, but those flags let a play of equal priority replace it, and the AI's own upper-body entries are 40; played at 45 it stays up until `Actor_StopAnimation` ("film: <actor> playing handle ub_upright_aim_stand held at priority 45"; the plugin logs "play held: ..."). Without the plugin, the 0.554 way. **0.562 replaces all of that for a held post** (Gaza's reporter still cycled his camera about each second: our own per-tick calls and his AI kept restarting it): once at the post he is put under cinematic control (`Actor_EnableCinematicControl`, as retail's briefing does to its boss and starter, so his AI stops driving him), faced to "watch" once, and the `"film_hold"` clip is played once, looped by name (without a hold clip: the handle, held at 45). Nothing else reaches him until filming ends: no Wait order, no attention refresh, no replay, no yaw correction, only reads (logged at 2 s and 10 s: "film: <actor> held 2 s, pose still playing (read only)"). Leaving the post for any reason (filming done, back in, the vehicle left, knocked off) or the contract ending releases him: the clip stopped, cinematic control off ("film: <actor> released (<why>) after N s"). contracttest reports any call other than a read that reaches him between "held" and "released". The horn response is off while the post holds them, as retail's sw_allies5 journalist (`Ai_EnableHornResponse`), back on when done. Editor: the defend objective's Post and Watch (Set here), speed, clip, route, vehicle and Done once back in.
  0.507 `"film_anchor"` (metres, default 1, the game's least; `false`: none; `"film_anchor_strength"` 0 to 1, default 1): one left to their own AI (`"film_free"`, the default) is put on the post when they arrive 1 to 6 m off it, then anchored there (`Ai_Anchor`: the anchor centres on where they stand, as a template's anchorDistance/anchorStrength; Gaza's shelterers stay put on 2 and 1), with no orders, so the press AI keeps the camera and aim but can't walk off; `Ai_Unanchor` (back to 2,000 m, the templates' own) before each move away (the vehicle left, back in, off the post, filming done). More than 4 m off the post they run back and are anchored again. While filming, a log line each second: metres from the post, the anchor, aiming or NOT aiming (Foundry_AiLookAt). Retail's press, journalist included, are all anchorDistance 2000, .45: free to walk where the action is.
  0.508: `"watch"` may be a list of actors (`"watch_pick"`: `"first"` alive, the default, or `"nearest"` alive); `"face"` ([x, y, z]) is the spot the post's marker and the target face (default: `"watch"` when a spot). Foundry_AiLookAt takes actors only (people, vehicles): a placed marker isn't one (Lua_ArgActor refuses it), so a spot "watch" turns them to face it but can't take the attention; the log says "not done: the target is not an actor", and when the attention is on something else, "his attention on <name | a template | player0>".
- `"label": true` on any objective (0.427): its text is drawn over the people and vehicles it marks (a deliver's vehicle, a defend's or collect's targets, a captive being brought in). By default the ring and blip show without text, as retail's verbs mark their targets.
- `{"type": "deliver", "vehicle": name, "zone": ...}`: done when the vehicle enters the zone (`Event_ActorInBoundary` on the vehicle); failed if it's destroyed.
  0.538: `"vehicles": [names], "need": n` (instead of `"vehicle"`; need defaults to all): every vehicle is marked while
  the objective runs (the zone keeps its own marker); done once `need` of them are in the zone; a destroyed one's marker
  goes and it fails only once fewer than `need` are left (an arrived one destroyed later still counts). Log: "deliver: 3 of
  3 vehicles marked, 1 to reach <zone>", "deliver: <name> reached <zone> (1 of 1); 2 of 3 alive", "deliver: <name>
  destroyed; 2 of 3 alive, 0 of 1 arrived", "deliver: <obj> lost: only 0 of 3 vehicles left, 1 needed", and a WARNING
  for one not in the world as it starts. JSON only (no editor fields yet).
  0.539: `"landed": true` (with `"vehicle"`): an aircraft counts only once set down in the zone: under 1 m/s and within
  3 m of the ground (the terrain, or the zone's own height, for a pad on a roof) for a second, looked at each half
  second. Log: "deliver: <v> landed at <zone>, 4.2 m from the spot (0.3 m/s, 0.8 m up)", and every 5 s while it's in
  the zone still flying "deliver: <v> in <zone> still flying (6.1 m/s, 12 m up): not landed yet".
- `{"type": "subdue", "squad": ... or "targets": ...}`: capture alive (`mission_ObjectiveSubdue`); killing one fails a main objective and loses a bonus one. With `"extract": true` it's retail's extract verb instead (`mission_ObjectiveExtract`, as `nw_allies6`): done when they're flown out (`Event_ActorCaptured`). With `"deliver": <zone>` subduing isn't enough: the captive must be brought into the zone alive (carried, in a vehicle or dropped there); once he's down he's marked again, the zone is pointed at, and `"deliver_text"` is shown (default "Bring the prisoner to the marked area.", 0.404).
- `{"type": "hold", "zone": ..., "seconds": 60}`: a clock counts down while the player is in the zone (`HUD_AddTrayDisplay`); leaving stops it, and it starts again from the top on coming back.
  0.607: `"with": [actors]` and/or `"with_squad": "encounter:squad"`: the clock runs only while the player and every living one of them
  is in the zone, on foot or in a vehicle; it stops when any of them leaves and starts again from the top. Looked at each second, so
  one there first counts; a dead one isn't waited for (use a `dies` fail). `"with_text"` (default "Bring everyone into the zone.") is
  shown once each time the player comes in, after 2 s without them. Log: "<objective>: player in the zone, waiting for <who> (34 m
  off)", "all in, clock running", "<who> left the zone, clock stopped". test-contracts fails one whose clock runs with the player alone.
- A `"verify"` objective with `"card": "J", "suit": "clubs"` (and `"bounty"`) is a Deck of 52 card, as a face card's contract: verified, it writes the card's state where the PDA reads it (and a new map's own deck's, `foundry_deck_<map>_*`, while that deck is shown), shows the verify screen, and pays `"bounty"` for a kill, double alive. The bounty is paid as the screen closes. When the card is the last main objective, the contract completes 2 s after that (0.603); nothing can fail it while it waits. The log has `verify screen: ... started`, `closed`, `bounty: ... paid` and then `COMPLETE`.
- The end screens (0.609): if the win or lose screen never comes (the pause menu opened as it was asked for), the contract ends without it after 10 s of game time. If a screen is up and takes no button, press confirm three times once it has been up 10 s, or type `/continue` in F7; both need the 0.609 Foundry Console. `plugins.log` says what happened in its `result screen:` lines.
- The moment `"held:<n>"` (0.611): every main objective is done and the end waits for bonus n ("hold_completion"), any verify screen closed. Its objective shows again as a message then; give someone a line there, as a `done:` one would also play when the bonus was done already. `"end"` lines wait for the verify screen too.
- `"catch_up"` with a `"path"` (0.611): one behind goes on from the path's next node ahead of him, by straight line; keep a path from doubling back close beside itself. Needs the 0.611 Foundry Console, else the game may start him at the path's first node.
- Radio lines with no recording (0.610): a "text" with no "sound" shows as the game's subtitle with the "speaker" in front, held 2.5 to 12 s by its length, and the build warns of each. Needs the 0.610 Foundry Console, else it's a message at the top.
- A giver of an HQ's own ("contact" with "position", "interior" and the gold marker): while the HQ's room has nothing to offer and the giver does, the HQ's flag is at the giver on both maps; there's one flag a faction.
- `"requires_cards": {"suit": "clubs", "cards": ["J", "Q", "K"]}` (beside `"requires"`) offers a contract only once those cards are verified: the contract's map's own deck for a mod's new map, the game's deck on SW and NW.
- **Milestones** (0.625): a name that counts as done once enough of a list of contracts are. In mod.json: `"milestones": {"act2": {"any": ["sw_allies22", "sw_china23", "sw_sk24"], "count": 2}}` (`"count"`: 1 if left out). `act2` then works wherever a contract's id does: `"requires"` and `"closes_after"`; `"after"` and `"until"` of a layer, a side contract, a medevac point or a deck suit; an HQ's `"stages"`; `"voices_after"`; `"price_after"` and a store's `"unlock": "after act2"`; `loading/<map>/<n>_after_act2/`. A script asks as it does for a contract: `Utility_ReadNumberFromScribbleMemory('foundry_done_act2')`, nil until it's done.
  - It's counted as each contract ends and as a new map loads, so a save made before the mod had it (or before its list or count changed) is put right. plugins.log says when one is reached: "milestone act2: done".
  - The build stops if a milestone names a contract the mod hasn't got, and warns of an `"after"`, `"until"` or `"requires"` that is neither a contract nor a milestone. A milestone can't count other milestones.
  - The editor's mission panel keeps one in `"requires"` but only lists contracts to add.
- `"ending"` (0.624, beside `"requires"`; port and Foundry Console 0.624): the contract that ends the game. 5 s after its last pay screen the screen fades out and, in place of `"return_to"`, a flight plays, then a closing card, the game's own credits (holding A speeds them up; A at their end opens the main menu) and the main menu. A save made on the map loads into free roam as ever.
  ```json
  "ending": {
    "helicopter": "template_mymod_blackhawk", "pilot": "template_mymod_pilot",
    "path": [[x, y, z], [x, y, z]], "speed": 0.4, "hour": 17,
    "shots": [
      {"seconds": 14, "offset": [[-25, 6, 10], [-90, 45, 30]]},
      {"seconds": 12, "offset": [[-90, 45, 30], [-160, 110, 40]], "look": [[x, y, z], [x, y, z]], "fade": true}],
    "card": {"text": ["First line", "", "Second line"], "seconds": 10}}
  ```
  - The helicopter is a copy of `"helicopter"` (crewed, in the air at the path's first point; `"takeoff": true` if that's on the ground), flown with PathMove at `"speed"` (retail's: 0.2 to 0.5) along `"path"`, the player its passenger. `"pilot"` is put at the controls if it has nobody there. Make the path longer than the shots need: at its end it hovers. It and the path are in a layer of their own (`<id>_ending`), read as the ending starts.
  - A shot's camera goes from the first point to the second in `"seconds"`: `"offset"`, metres from the helicopter along the map's x, y, z, or `"at"`, a place on the map (one point: it stays). `"look"` is the helicopter, a place, or from one place to another. Slow at both ends unless `"ease": false` (use that where one shot carries on from another). `"fade": true` goes to the next through black, not a cut. The camera is kept 2 m over the ground, not out of buildings.
  - What's drawn is what's loaded round the player, so keep `"at"` shots near the path, and the camera low rather than far.
  - `"hour"` sets the clock (a map with a sky `"cycle"`), or a contract finished at night ends in the dark. `"load"` (4) is the seconds of black before the first shot. The card's text is up to 900 Western European characters, long lines wrapped.
  - plugins.log lines start "ending:": who's aboard, each shot. If a step stops, a guard goes on to the credits 45 s after the ending should be over.
- `{"type": "use", "targets": [names], "prompt": "Plant charge"}`: walk up and use each one (`mission_ObjectiveAction`, the prompt is its `actionCaption`, a string `<map>.<faction><n>.act.foundry<k>`). The targets can't be destroyed while it lasts (Actor_SetInvincible); with `"breakable": true` they can, and destroying one fails it, as retail's action verb.
- `{"type": "verify", "squad": ... or "targets": ..., "blip": "spades", "alive": 20000}`: retail's verify (`mission_ObjectiveVerify`, one per target): kill and photograph the body, or capture alive. `"blip"` is the marker (`human` (default), `scope`, `blip`, `clubs`, `diamond`, `hearts`, `spades`); `"alive"` is paid on completion for each target taken alive, and counts toward `BonusFee`, the most the contract pays.
- `{"type": "fast", "seconds": 300, "bonus": 20000}`: a bonus for completing the contract before a HUD clock (`HUD_AddTrayDisplay`) runs out, counting from when it's shown; when it runs out first, the bonus is lost (`BON_OBJ_FAIL`). One per mission.
- 0.504 `{"type": "unless", "text": "Don't get seen", "bonus": 25000}`: a bonus with no target and no marker, listed with
  the others; paid as the contract completes ("kept to the end") unless a `lose` action or a fail condition's `"bonus"`
  took it first. For "never seen", "nobody killed": not a bonus subdue on someone, which marks them as a bonus target.
- `{"type": "defend", "squad": ... or "targets": ..., "seconds": 120, "need": 2}`: keep them alive (each marked, `Objective_SetTargetActor`) while a HUD clock counts down; done when it runs out. Each one lost is counted (`Event_ActorHitPointsLessThan(..., 1)`); once fewer than `"need"` (default: all of them) can still be alive when it does, a main objective fails the mission (`<id>.obj.foundry<k>.lost`, "What you had to defend was destroyed.") and a bonus one is lost. Several can run at once (each clock's callback names its own display, `HUD_AddTrayDisplay`'s handle).
- `{"type": "collect", "targets": [names], "need": 2}`: pick them up (each marked). The game has no pickup event for things in general, so the script looks once a second (`Utility_DoesActorExist`): one gone from the world counts as collected, and the objective is done after `"need"` (default: all). Destroying one counts too, so make them things that can't be destroyed.
- `{"type": "kill", "kinds": ["nk_hum_soldier", "nk_veh_type62tank"], "need": 10}`: so many of some kinds of thing die, anywhere and however they die (by model, as retail's destroy challenges count them: `Event_OdfHitPointsLessThan(..., kind, 1, true)` keeps firing with how many died). A counter shows how many so far.
- A main objective with `"together": true` starts with the main objective before it (`foundry_NextObjective` starts the group; the next one waits until they're all done, in any order).
- `"debug": true` shows each step on screen (`util_ObjMsgPrint`, `GENERAL`). Every generated script keeps its last steps (about 400 characters) in scribble memory as `foundry_log`; `foundry_Log()` (in the mission's script and in `foundry_contracts`, which stays loaded) returns them.
- `"test_from": 4`: for testing, start at that main objective; the main objectives before it are skipped (`iFoundryStep` set before the first `foundry_NextObjective`). The editor's Check notes it.
- `"keep_if_hostile": true`: the contract goes on when its faction turns hostile. `mission.lua`'s `mission_FactionAttitudeChange` cancels it otherwise; it calls `custom_FactionAttitudeChange` instead when a script defines one, which the generated script then does (no retail mission uses that hook). Tested in game (2026-11-15).
- `"music"`: `[{"when": ..., "play": "music.Card_Ace", "delay": 5}]`, or `"play": "normal"`: `Audio_PlayMusic` at the moment (as retail's card fights), or back to the faction's own (`Audio_PlayFactionMusic` of `current_faction`, as retail's `StopCardMusic`), which also happens when the contract completes or fails. The tracks are the `music` sound bank's cues.
- `"weather"`: `[{"when": ..., "preset": "summer1", "delay": 5}]`, or `"preset": "normal"`: forces one of the map's atmosphere presets (`Mission_EnableAtmosphere(preset, true)`, as the prison and the C-17 do; the one forced before is switched off first), or lets the map's own weather zones decide again. The contract ending (done or failed) switches it off too.
- A weather zone is a boundary named after a preset, with `"properties": {"type": "atmosphere"}` (98 retail ones).
- `"mood"`: `{"china": 20, "allies": -10}`, faction moods changed on completion (-100 to 100). The contract's own faction's is retail's `iMissionMoodReward` (`mission.lua` adds it in `mission_MissionComplete3`); the others go through `Faction_ModifyRelation(faction, HERO_FACTION, n)` as the contract completes (as `nw_mafia1`'s -10 to the SK). Without it, completing the mission changes no mood.
- `"unlocks": ["template_support_deliverH2"]`: shop items unlocked when the contract completes (`Shop_UnlockItem` in `post_MissionComplete`, as `nw_mafia1` and `nw_mafia3`).
- `"delete_mails": ["sw_allies20_done", ...]` (0.423): mails taken from the inbox when the contract completes (`Mail_Delete` in `post_MissionComplete`; a contract's follow-up mail is `<id>_done`).
- `"remove": ["sw_sk20_officer", ...]` (0.423): actors removed when the contract completes (after its end radio, payout and follow-up mail; `Objective_Remove` and `Actor_Remove`, nothing if the actor is gone). A captive lying, carried or delivered goes too. An actor from a layer the map loads again comes back with it on the next load; a mission's own squads don't.
- When a contract fails or is cancelled (0.548), nothing of it is left: every actor and named object of the mission's own layer (its waves' too: they're split from it) and everyone it spawned is removed as its script closes (`Objective_Remove`, `Actor_Remove`), so a retry starts clean. The vehicle the player sits in stays; one riding with the player goes by Foundry_RemoveUnseen (out of the seat, a carried captive let go of) a second later. Logged "cleanup: <contract> failed|cancelled, removed N (names)". A completed contract keeps them (only `"remove"`).
  0.535: `"max_wait": 15` on a `{"targets": [...]}` entry: removed that many seconds after COMPLETE even in the
  player's sight or near him (never while it rides with him: it's got out first). One riding with the player is
  told to get out every 2 s (`Ai_Command` Exit, as retail's `actor_ExitVehicle`; from the second try
  `ActorVehicle_KickoutPassenger` too, as retail's sw_mafia5). Log: "remove: <n> waits: still aboard (try 2: Exit
  and kicked out, vehicle speed 0 m/s)", "remove: <n> out of the vehicle at (x, z), 6 m from the player, after 2
  tries", "remove: removed <n>, 40 m from the player, 15 s after COMPLETE (max_wait 15 s: ...)".
  0.576: at COMPLETE each target is let go of first: its orders cleared and a Wait default in place of any
  Follow (an escort's, a follow order's, a pace's), its pace or catch-up, follow and drive watches, crouched hold,
  ride watch and film hold ended ("end: <n> released (orders cleared, default Wait; ended: pace)"). A vehicle's
  riders (its template crew and anyone boarded) go with it, never the player. When it goes: "end: <n> removed (32 m
  from the player, unseen; waited 41 s; its crew of 2 with it)". test-contracts fails a contract whose remove
  target still has a Follow default after COMPLETE.
  A delivered captive (`"deliver"`) gets the same during the contract: "<obj>: <n> still aboard (try 2: Exit and
  kicked out, vehicle speed 3.2 m/s)", "<obj>: <n> out of the vehicle at (x, z) after 2 tries", or a WARNING after 15.
  0.512 (Gaza's The Exchange: the truck and captives were to go after the contract, not in front of the player): each waits until the player can't see it go, by default. The contract's script is closed by then, so the Foundry Console plugin keeps the list (`Foundry_RemoveUnseen`) and checks each once a second: kept while the player is in it or rides in the vehicle it's in, within `"near"` m (25), or within `"far"` m (80) and in his sight (140 degrees, a clear line); then `Objective_Remove` and `Actor_Remove`. Entries are names or `{"targets": [names], "when": "unseen" | "now", "near": 25, "far": 80}` (`"now"`: at once, as before; without the plugin, at once). Forgotten as a level loads. Log: "remove: <a> to go once the player cannot see it ..." (the contract's), "remove: <a> queued", "remove: <a> waits: the player is in it | it rides with the player | the player within 25 m (<m> m) | in the player's sight, <m> m" (when the reason changes and every 15 s), "remove: <a> removed, the player <m> m off and not looking (waited <s> s)", "remove: <n> left in the world as the level unloads".
- `"done_mail": {"subject": ..., "body": ...}`: a mail posted when the contract completes (`Mail_Post('<id>_done')` in `post_MissionComplete`; its `emails.ini` block is added beside the opening mail's, and its strings go in the always-loaded missioninfo text, `MissionInfo.FoundryMail.<section>.Subject` / `.Body`, since it's read after the mission's own text has gone).
- A radio line with `"when": "end"` plays as the contract completes; the completion waits for it.
- `"support"`: `[{"item": "template_support_gunship", "count": 1}, {"item": "template_support_crate_SK"}]`, written as retail's `tSupport` (as `nw_sk1`'s and `nw_allies1`'s): `mission.lua` adds each as the mission starts (`Support_AddItem(item, count)`, or `(item)` with no count) and calls `util_DefaultSupport()` when it ends.
- `"waves"`: `[{"when": ..., "squad": "encounter:squad"}]`, squads of the mission's layer that arrive later. The build moves each into a layer of its own (`<id>_w<k>`, its encounter `<encounter>_w<k>` with the encounter's points), which the script loads (`Utility_ReadLevelFile`) at `"when"`.
- `"orders"`: `[{"when": ..., "squad": "encounter:squad", "do": ...}]` with `"do"` one of `attack` (`Squad_Command(..., 'Attack', 'player0')`; 0.430: `"target"`, an actor, attacks them instead, and `"target_squad": "encounter:squad"` attacks that squad's living members one at a time, the next once the last is down, looked at every 3 s, until they all are; 0.515: with `"pick": "seen"` it picks instead, every 3 s, the nearest living foe one of them can see (Foundry_Sees, any way they face, a clear line, within `"range"` metres, default 150), else the nearest, and gives Attack again when the pick changes (and every 12 s), with `"player": true` the player one of the foes too; each pick logged "attack: enc:squad on <name> (seen | nearest), d m"; 0.545: `"target_squad"` may be a list of squads, one order over every wave of attackers (it waits until any of their waves is up, and goes on when any of them has someone again), and `"pick": "seen_only"` gives no order while none of them sees a foe within the range, so defenders keep their posts, logged once "attack: enc:squad sees no foe within N m: no order, left at their posts (nearest d m)"; named `"targets"` such as crewed tanks take it after what they're doing, a path, as retail's sw_china5 tank), `hold` (`Wait`), `move` (`TacticalMove` to the point set `"to"`; 0.514: `"priority"` hi (default), med, lo or none: none queues it with no priority, as retail's sw_sk1 advances, so they fight whoever they meet on the way, where a hiPri move walks through fire), `close` (`MoveToActor` the player) and `path` (each member `Ai_CommandQueue(..., 'PathMove', "to")`, a path's name). Orders for a wave's squad are given two seconds after its layer loads.
  - 0.580: a oneway `path` whose path the build can read (the mission's layer, or one loading with the map) arrives within 30 m of its last point: an aircraft there at once (a helicopter's PathMove stays at command status 2 at its end, so Air Superiority's wingmen never "arrived" and their follow orders never came), a ground vehicle once it has stopped there. Logged "drive: <v> arrived (N m from the end of its path; command status S)", and its `arrived:` moment comes. test-contracts' model never ends an aircraft's command, as the game didn't.
  - `wing` (0.580, Air Superiority: wingmen flew low, into each other, and never fought): `{"when": ..., "targets": [aircraft], "do": "wing", "target": "player0", "spacing": 40, "altitude": 40, "stack": 8, "separation": 25, "engage": ["encounter:squad" or names], "range": 250, "leash": 300}`. Each aircraft (in order) gets a slot behind the target, alternately left and right: 1st and 2nd `spacing` m back and `spacing` m aside, 3rd and 4th twice that, and so on, along the way the target last moved (2 m or more a second). Its height is `altitude` m over the terrain there (Utility_GetTerrainHeightAtXZ: roofs aren't known), never under the target's, plus `stack` m for each wingman before it. Each second an invisible marker (one per wingman, in the mission's layer) is moved to the slot and the aircraft is told `MoveToActor` it (speed 1.0, radius 8, hiPri) when the slot has moved 15 m or 4 s on. 0.585: of two closing (within `separation` m now, or in 3 s at the rate they close), the later wingman holds where it is and climbs 20 m (or breaks off its attack) until 10 m beyond it, while the earlier goes on; near the target's aircraft, the wingman gives way. With `engage`, every 2 s the nearest living foe within `range` m of the aircraft (and within `leash` m of the target) gets `Attack` (hiPri), 0.585: one no other wingman is on when there is one, and none while the wingman itself is beyond `leash` (on its way to a new target); back to the slot once it's down, the target is beyond `leash`, the foe beyond 1.5x `range`, or 40 s on. Logged: "wing: <v> with <t>, slot ...", every 5 s "wing: <v> N m over the ground (y Y), N m from its slot, <t> N m, nearest aircraft <a> N m, in formation, alert A, speed S", "wing: <v> attacking <f> at N m", "wing: <v>'s target <f> down | breaking off: ... (after N s, H drop(s) in its health seen while attacked)", "wing: <v> within N m of <a>[, M m in 3 s at this rate]: holding and climbing 20 m", and "wing: <v> destroyed at (x, z), likely a collision: <a> N m off | likely the ground or a roof | likely shot down, attacking <f> | cause not seen" (the game's Lua sees no cause: read from the last look). Shots fired aren't readable in Lua; health drops on the foe while attacked are the stand-in. test-contracts flies aircraft (straight at a MoveToActor target at up to 40 m/s, closing to 80 m on an Attack) and fails one within 15 m of another or the player, or under 20 m over the ground, after its first 10 s. 0.585: every placed actor and squad member starts at its placed position (it was the origin), so a wing on a placed marker flies there and finds its foes where they stand.
  - 0.394: `"targets": [names]` instead of `"squad"` gives the order to named actors (placed vehicles, people; `move` and `close` stay squad orders). A placed vehicle copied from a crewed template (`template_mymod_allies_apache`, not an `_empty` one) has its crew, and takes `path` and `follow` itself, its crew driving or flying, as retail's convoys and helicopters (`Ai_CommandQueue(vehicle, 'PathMove', path, speed, 'oneway')`).
  - `path`: `"speed"` (0 to 4, default 1) and `"oneway": true` (stops at the path's end; 0.498: from the path's nearest
    node, `'closestnode'`, as retail's drive-ins; `"anchor"`: metres a vehicle is held within where it stops, `true` for
    retail's 45, Ai_Anchor).
  - `follow`: their standing behaviour (0.396: `Ai_CommandClearAll`, then `Ai_CommandDefault(..., 'Follow', "target")`, as retail's followers), the player (`player0`, the default) or any named actor, a vehicle included: wingmen, a convoy.
    0.511 (The Exchange: the PIJ escort's jeeps and bikes circled the player, then were lost): a ground vehicle following
    (`"park"`, default true; not people or aircraft) follows at its own distance across `"ring"` ([10, 20] m: the first named
    nearest, the last farthest; retail's follow takes a distance, follow.lua's nDistance); within that distance (+8 m) of the
    target while the target moves under 2 m/s it parks: Ai_CommandClearAll and Ai_Anchor 3 m where it stands, no re-path,
    until the target is `"resume"` m off (default 30). It's kept awake (Utility_SetSporeAllowHibernation false); a follow
    standing still 5 s more than 15 m past its distance is given again, as when the player gets in or out of a vehicle;
    more than `"catch_up"` m behind (default 150; false: never) it's put on the target's own route where the target was
    60 to 120 m back (a road it drove; the route kept every 2 s, 3 minutes) and follows from there. Log: "follow: <v>
    following <t> at <m> m (...)", "parked at <m> m from <t> (<t> at <s> m/s)", "resuming (<t> <m> m off)",
    "follow given again: standing <m> m from <t> for 5 s | the player got in a vehicle | got out", "caught up: <m> m
    behind <t>, put on its route at (x, z), <m> m back (checked in 1 s)", "LOST: gone from the world (despawned or removed) | destroyed".
    0.527: a catch-up is checked 1 s later, "caught up and held" or "caught up but did NOT hold (<k>): back at (x, z), ...";
    one that didn't hold waits 5, 10, 20 s before the next try, put nearer (40 to 80, then 25 to 60 m back), and after 4
    there are no more (a car's Actor_SetPosition moves the actor, not its physics body, so a driven one can spring back).
    A follower coming in fast parks up to 15 m sooner ("parked early") and resumes only once the target is 10 m further
    than where it parked.
    0.578 (Lifeline's second aid truck didn't slow, ran into the player or drove round him before stopping): the engine's
    Follow drives at its target flat out, and the 1 s look parked it too late. Now every 0.25 s, once the target is under
    4 m/s (over the last second) and the vehicle is within 3x the ring's outer radius, or its braking distance plus 10 m
    if further, the Follow gives way to an approach: `MoveToActor` (retail's speed factor and arrival radius) to an
    invisible marker the build puts in the mission's layer (`foundry_follow_<id>_<order>`, a copy of the post marker),
    kept the ring's inner distance behind the target, back along its route, or on the side the vehicle comes from if it
    hasn't moved. The speed factor is what it can still stop from by its ring at 3 m/s2 (1, 0.8, 0.6, 0.45, 0.3, ordered
    again only when that changes or the marker moves 4 m); it's parked at its ring less the braking it still needs, at
    its place behind, or at once if ever within 60% of the inner ring (3 m at least). The target moving off again hands
    it back to Follow. Log: "follow: <v> slowing at N m from <t> (...): MoveToActor its marker, kept behind <t>",
    "slower, N m from <t>: speed s", "follow: <v> slowing at N m, stopped at M m from <t>, B m behind (at its ring |
    at its place behind <t> | TOO CLOSE: stopped at once; nearest N m)". test-contracts has a drive model for this
    (`FOLLOW_DRIVE`, tests only): vehicles accelerate, brake and turn every 0.1 s, under the engine's Follow or a
    MoveToActor, and a follower that comes within 3 m of the player, inside 60% of its ring, or turns over 270 degrees
    within 40 m of him is reported (the engine's Follow alone rams in it).
    Editor: the follow order's Vehicles park round it, ring, resume and bring-up distances.
  - `board`: `Ai_CommandQueue(..., 'Operate', "vehicle", "seat")`, `"seat"` `passenger` (default), `driver` or `gunner` (retail's way into a vehicle); `exit`: `Ai_Command(..., 'Exit')`.
  - `board` with `"vehicle": "player"` (0.550): whatever the player drives. While the player is in a vehicle they board it (`Operate`, asked again every 10 s); when the player changes vehicle they get out of the old one and into the new; on foot they wait. It holds until another order for them, and a filming post (`"post"`) has them while it runs. `"expect": "<name>"` (optional) is the vehicle the contract had in mind, for the log: "board: <who> boards|aboard vehicle N (the player's, not <expect>)", or "<expect> (the player's)". A defend post's `"vehicle": "player"` sends them back to the vehicle the player last sat in. Gaza's Eyewitness: drives as escort objectives (one riding counts in the zone), so the trip goes on in any vehicle.
  - `strike`: each target blown up in turn (`Actor_KillWithMortar`: the explosion, then it's destroyed), `"spacing"` seconds apart (default 1), after the order's `"delay"`.
  - `"faction"` on any order: its members change sides first (`Ai_SetFaction`), so a friendly party can turn on the player without costing that faction's mood (killing them then counts against the new faction).
- A bonus objective's `"reveal"`: `"start"` (default), `"starts:N"` / `"done:N"` (when objective N starts or is done), `"zone:<name>"`, `"dead:<encounter>:<squad>"` (when every member of that squad is dead; the script watches each with `Event_ActorHitPointsLessThan`, from the start, or once the squad has appeared if it's one that appears later) or `"near:<metres>:<encounter>:<squad>"` (when the player comes within that many metres of one of the squad: `Event_ActorToActorProximity(..., member, 'player0', metres, true)`, watched the same way; with a `path` order, a target that runs when you get close), or (0.494) `"spotted:<metres>:<encounter>:<squad>"` (when one of the squad sees the player: alive, not subdued, facing the player within that many metres in a 120-degree cone, or within 4 m whichever way; Foundry Console's `Foundry_Sees`, looked at twice a second; 0.509: a clear line of sight too, by the AI's own perception ray (collision flag 4, which props, ruins and hulls carry, not fences); the log says "spotted: <member> saw the player at N m (in the 120 degree cone, line clear | within 4 m), he at (x, z), the player at (x, z)", and within the metres, why not ("outside the cone (n degrees off his facing)", "line blocked at (x, y, z), n m from him"; each at most every 5 s, 40 lines); without Foundry Console it never happens and the log says so; for a stealth contract where the faction stays friendly, which retail's detection doesn't cover). Radio lines, waves, orders and fail conditions' `"from"` take the same moments. Radio lines (not the end's), waves and orders take `"delay"`: seconds after their moment (`Event_RelativeTimer` calls the item's own callback, `foundry_Later<R|W|O><k>`). One never shown pays nothing and isn't marked failed.
- `"fail"`: a list of conditions, each with an optional `"text"` (the failure screen's reason, set as `sReasonForFailure` before `mission_MissionFailure()`, as retail does) , `"from"` (when it begins: `"start"` (default), `"starts:N"`, `"done:N"` or `"zone:<name>"`; its events and a timer's clock start then) and `"until": "done:N"`:
  - `{"type": "dies", "squad": ...}` or `"targets"`: fail if any of them dies (`Event_ActorHitPointsLessThan(..., 1)`);
  - `{"type": "timer", "seconds": 300}`: an on-screen clock (`HUD_AddTrayDisplay{ { DisplayClock = true, ... } }`, as `sw_allies5`);
  - `{"type": "leave", "zone": ...}`: fail on leaving the zone (`Event_ActorInBoundary(..., false)`, as retail's "out of area" checks);
  - `{"type": "alarm", "targets": [alarm names]}`: fail when one sounds (`Event_AlarmUsed(..., true)`, as `chemplant` and `nw_allies3`);
  - `{"type": "spotted", "faction": "sk"}`: fail when that faction spots the player trespassing (`Event_ActorSpottedTrespassing`, as `nw_china1`);
  - `{"type": "hostile", "squad": ...}` or `"targets"`: fail when one of them turns hostile to the player (`Event_ActorIsHostileToward(..., 'player0', true)`, as `nw_allies3`'s inspectors);
  - `{"type": "attacked", "squad": ...}` or `"targets"` (0.493): fail when the player hits one of them: shoots, blasts or rams them, on foot or from the vehicle they're in (one within 10 m of the seated player). Unlike `"hostile"`, a disguise, a mood change or a re-made actor doesn't trip it. The port notes each of the player's hits; Foundry Console's `Foundry_PlayerHit` reads them twice a second (without Foundry Console it is off, and the log says so). Support the player calls in (airstrikes) doesn't count. The log notes "damage: hit N by the player ..." and "fail condition attacked: the player hit X". Editor: + Player attacks them.
  - `{"type": "escapes", "squad": ... or "targets": ..., "zone": ...}`: fail when one of them reaches the zone (`Event_ActorInBoundary(..., true)`). With a destroy objective on them and a `path` order towards the zone, a chase.
    0.534: `"flee_speed"`: how they run while the player chases (each second, while the player is within 150 m
    and moving over 2 m/s, and they're moving on a `path` order). `"catchable"` (the default) keeps them faster
    than a walk but a bit slower than the player, so he gains on them steadily: their path order is given again
    from its nearest node at a new speed (at most every 3 s), slower while they keep over 0.92 of the player's
    speed and faster while under 0.7 of it, between 0.3 and 2 on foot (4 in a vehicle), and at first never under
    a run (1) on foot. `"run"`: never under their order's speed or a run. `"walk"`: as their orders say. Log
    (every change, else every 10 s): "flee: <name> running 4.9 m/s, player 5.8 m/s, 22 m ahead (path <p> at speed
    0.85, catchable)". In the editor: the fail condition's Pace.
    0.504: a captive (subdued, carried) or one riding while the player rides doesn't escape: "escape: <a> entered
    <zone>, ignored (captive)"; looked at each second while still in it (free there: it fails), watched again once
    out. `"aboard": "<vehicle>"`: only while in that vehicle (its rider list). The log says "escape check armed: N must
    not reach <zone> free|aboard <v>" and "escape: <a> entered <zone>, free[ and aboard <v>]: fail".
    0.579 (The Crossroads): each escapes target, and each verify target, is looked at every second, and once it's killed,
    subdued or gone the log says "stopped: <a> (killed|subdued|gone) at (x, z), N m from <escape zone>, on foot | aboard
    <vehicle>" (the vehicle from the rider lists of every vehicle the contract names; "a vehicle (not one the contract
    names)" for another). An `entered:<zone>:<actor>` moment says who came in, where, on foot or aboard: "entered: <a>
    entered <zone> at (x, z), on foot". A drive watch's end line adds the distance driven (summed from its 3 s looks):
    "drive: <v> arrived at (x, z), N m from where it started, M m driven".

  These events don't say which condition they're for, so each condition gets its own callback (`foundry_Failed<k>`).
- `"radio"`: lines `{"when": ..., "sound": "<bank>.<cue>", "text": ...}`. `"when"` takes the same values as `"reveal"`. A voiced line goes through the banter queue (`banter_Add`, which `Radio_QueueMessage` wraps for Fiona's bank) 3.5 s late so the objective message it comes with doesn't hide its subtitle (`vo.<bank>.<cue>`); a line with no sound shows its text as a message (`util_ObjMsgPrint`, `GENERAL`). The contract completes after the last voiced line has played. 0.616: `"from": "<actor>"` on a voiced line has that actor say it, heard from where they stand (`Audio_PlayVoiceoverCB` with the actor, as retail's Ace says his lines), not through the banter queue, so it can overlap a radio line; if they're dead or gone it plays on the radio as usual. Give its cue `{"3d": true}` (a leader's bank plays flat, and a flat cue sounds the same wherever it's played from), and no radio band.

Zones and squads these use load from the mod's map layers like the objectives'.

Tested in game (2026-11-15): a radio line's text, a bonus objective shown on its reveal, and a time limit's clock. Escort, protect, stay-in-zone, destroying objects, deliver, subdue, hold, use, verify, waves, squad orders, support items, mood changes, extract and the alarm, spotted and hostile conditions weren't tested at first. The editor's feature test mission (0.108) then confirmed in game (2026-11-15): goto, hold, destroy with a count, objectives together, use, subdue, deliver, verify (alive pay), finish fast, waves and an attack order, a squad wiped out as a moment, delays, a timer that begins later, weather, music, radio, support, a shop unlock and the follow-up mail. Still untested: escort, extract, protect, stay in zone, alarm, spotted, hostile, and the other order types.

The editor's Check (`modbuild.check_mission`, `GET /api/missions/check/<id>`) runs these checks on a saved mission without building.

### World events, world moments and more objectives (0.438)

Retail's contracts do much of their work outside objectives: buildings send troops, a helicopter lands a squad, an
airstrike hits, the traffic stops, money changes hands. `"actions"` does these at a moment:
`[{"when": ..., "do": ..., "delay": 5}]`, `"when"` taking the moments radio lines take (and the new ones below).

- `spawner`: `"targets"` (troop-spawning buildings), `"state"` `on` / `off` / `danger` / `normal` / `reset`
  (Building_SpawnerEnable, SpawnerSetAlertState, SpawnerReset) and/or `"template"` (who they send,
  Building_SpawnerSetSpawnType).
- `alarm`: `"targets"` (alarms) sound (Building_AlarmSetAlarmActive).
- `airstrike`: `"template"` (template_sam_artillery (default), template_sam_artillery3, template_sam_cruisemissile,
  template_sam_smartbomb, template_sam_tankbuster, template_sam_airsuperiority) at `"at"` ([x, y, z]) or on
  `"target"` (an actor, where it is then), `"heading"` (Mission_SpawnAirstrike).
- `flyby`: `"plane"` (F22 (default), template_f22_for_killbox, template_china_support_frogfoot, template_c17_ext)
  over `"at"` or `"target"`, `"height"` metres above it (default 40), `"heading"` (Mission_SpawnAirplaneFlyby).
- `traffic`: `"zones"` and/or `"paths"`; `"on"` true or false (Traffic_SetZoneEnabled, SetPathEnabled),
  `"density"` (SetZoneDensity), `"spawn"`: templates the zones add (AddZoneSpawner).
- `pay`: `"amount"` paid now (taken if below 0; Player_AdjustMoney), as retail's mid-contract payments.
- `damage`: `"targets"` or `"squad"`; `"hp"` sets their hit points, or `"lose"` (1 to 99) takes that percent of
  theirs (Actor_SetHitPoints): a wounded VIP, a damaged truck.
- `drop`: `"vehicle"` (crewed, its riders aboard) along `"path"` at `"speed"` (default 0.8), one way; a helicopter
  then lands. Once there its riders get out, and with `"attack": true` go for the player (retail's APC drops).
  0.498: `"anchor"` as for a path order. The log says "drop: <vehicle> unloaded N at (x, z)".
  0.516, as retail's APCDrop_DropCallback: `"squad": "encounter:squad"` puts each rider in that squad
  (Ai_SetSquad) before Exit, and `"node"` (a point set of its encounter) then queues TacticalMove there; `"out"`
  (a path) sends the vehicle away after the drop (Ai_CommandQueue PathMove out `"out_speed"` (default 0.8) 'hiPri', as
  retail) and Actor_SetDieUponHibernation, so it's gone once it sleeps (not with `"anchor"`). Logged: "drop: <v>'s
  riders join enc:squad, then TacticalMove N" and "drop: <v> leaves on <path> ...".
- 0.498, the drive watch: a vehicle given a path order or a drop is kept awake while it drives
  (Utility_SetSporeAllowHibernation false, as retail's SpawnVeh and APCDrop; true again on arrival) and logged every
  3 s (the first three times, on any change, then every 15 s): "drive: <v> driving, moved d m in 3 s, D m from where
  it started, speed s, driver <d>, P m from the player (<order>)" or "drive: <v> NOT moving: <why>, ..." where why is
  no driver, driver dead, dormant (Actor_IsDormant) and the command's status (Ai_CommandStatus; 3 is done). It ends
  with "drive: <v> arrived (command status 3) at (x, z), ..." / "landed" / "NOT moving: dead". People given a path
  aren't watched (Actor_GetType TYPE_VEHICLE_HUMAN_*). 0.499: the "ordered" line also gives the PathMove handle (nil:
  refused) and who's aboard: "driver <d> | none, gunners N (...), passengers N (...), seats cur of max"
  (ActorVehicle_GetRiderList, ActorVehicle_GetSeatInfo); a drop whose vehicle is dead or missing says so.
- `spawn`: `"template"` at `"at"` or `"target"`, `"count"` (1 to 20) at a time, `"attack"` (default true). With
  `"every"` (5 s or more) it comes again until `"until"` (a moment) or `"most"` in all; one of the two is needed.
  Named `<id>_s<k>_<n>` (Mission_Spawn): retail's endless waves until something is destroyed. A drive-in (with `"path"`, 0.508) takes `"squad": "encounter:squad"` (0.516): the vehicle joins it
  (Ai_SetSquad after its PathMove, as retail's sw_sk1 SpawnVeh); logged "drive-in: <v> joins squad enc:squad".
  0.508 drive-in, as retail's sw_sk1 SpawnVeh: with `"path"` the template (a crewed vehicle) is made on that path `"distance"` m from the player (default 150; Utility_GetDistantSpawnPointOnPath, as util_Mission_SpawnAlongPath), facing along it, and drives it one way (`PathMove` `"speed"`, 0.1 to 1, default 0.5, `'oneway'`, `'closestnode'`, no priority), kept awake and watched as a path order's vehicle ("drive: ..." lines), with `"anchor"` at the end. `"at"`/`"target"` are optional: used when no point is found, otherwise tried again every 3 s (20 times). `"name"` (one vehicle) names it for moments such as `arrived:<name>`; `"attack"` defaults to false. Log: "drive-in: <name> (<template>) made on <path>, <d> m from the player at (x, z), PathMove ..." or "NOT made".
- `mail` (0.439): a mail in the inbox now (Mail_Post). `"subject"`, `"body"` and `"sender"` (default the
  contract mail's) make a new one (`<id>_m<k>` in emails.ini, its text in the always-loaded missioninfo text, since
  the inbox is read after the mission's text has gone); `"id"` posts one the game or the mod already has instead
  (retail's help mails: help_support, help_laser, help_disguise, ...).
- `popup` (0.439): retail's tutorial box with `"title"` and `"text"` (Utility_MessageBox; the game pauses until the
  player closes it). Its strings are the mission's own (`<map>.<faction><n>.popup.foundry<k>` and `.title`).
- 0.440: `relation`: `"factions"` (two of allies, china, mafia, sk, nk) set to `"value"` (-100 to 100;
  Faction_SetRelation), put back when the contract ends unless `"keep": true` (sw_china5's China against SK).
- 0.440: `mood`: `"faction"`'s mood toward the player changed by `"amount"` now (Faction_ModifyRelation), as
  nw_mafia1's hideouts.
- 0.440: `invincible`: `"targets"` or `"squad"` can't be killed (`"on": false`: can again; Actor_SetInvincible).
- 0.440: `zones`: `"zones"`' events on or off (`"on"`, default true; Boundary_Enable): a zone moment armed later.
  0.503: one switched on goes off again when the contract ends, however it ends (`"restore": false` keeps it on);
  `"faction"` names its owner (a faction area, `"type": "faction"`), whose spotting the player trespassing is logged
  ("player spotted trespassing by allies (n)", again at most every 15 s). The log says "zone <z> on (TYPE_..., owner),
  off again when the contract ends; the game counts the player inside it: yes|no" (Boundary_GetProperties,
  Boundary_GetEnclosingBoundaries), "player entered <z>" / "player left <z>", and "zone <z> off (contract over)".
  Boundary_Enable adds or takes the boundary off the game's update list (its +0x78 node, 0x1EA080 / 0x1FA1D0):
  that drives its events and a killbox's or radiation's effect; whether a faction area's trespassing goes with it
  isn't proven, which is what the "counts the player inside it" part of the off line shows in game.
  0.509 `"guards"` (Gaza's The Informants: the IDF never reacted to trespass on their switched-on ground): retail's
  sw_sk2 trespass, done by the script, sure and logged. `true`: the zone's `"faction"`'s people within `"range"` m
  of the player (default 60; Utility_GetActorsInRange, Ai_GetFaction, alive, not subdued, as AlarmSendSoldier),
  or a list of actors and `"encounter:squad"` names. While the player is inside, once one of them sees him
  (Foundry_Sees within `"see"` m, default 40, a clear line; without Foundry Console, Actor_IsObservedByFaction)
  he's warned (`"warn_voice"`: a voice cue that guard says, Audio_PlayVoiceover); still inside `"warn"` s later
  (default 5) they're hostile: each Ai_AddEnemy (5 s, renewed each second) and an Attack order, newcomers too;
  out `"calm"` s (default 3) they stand down. 0.605: the Attack replaces what he was on (the game's orders are a
  queue, first in first out whatever the priority, so one behind a hold or a looping path never ran), and is given
  again every 3 s while his AI isn't on the player (Foundry_AiTarget), never to one who is, nor to a dead or subdued
  one. An order the contract gives him meanwhile is logged and the attack goes on over it; at the stand-down he's
  given the last hold, path, follow or move order the contract gave him, else the path he was placed with. A
  `true` zone's people from outside the contract go back to their own AI (the contract can't tell their path).
  test-contracts plays each zone with named guards: all on the player 3 s after turning hostile and 10 s later.
  Log: "guard <name>: Attack given (he was on type 2, Wait)", "attacking the player (12 m, grudge 3600)", "not on the
  player (type 12, Follow): Attack given again (2)", "follow order while hostile: ...", "back to patrol <path>"
  (8 lines a guard at most); "trespass: <z> guarded by ...",
  "warned by <guard> (<m>, in the 120 degree cone, line clear, he at (x, z), the player at (x, z)); <s> s to leave",
  "inside, not seen yet", "left before the warning ran out", "hostile while inside (...)", "hostile while inside, <n>
  guards, <m> on the player (<new> new)" (on a change, 30 lines at most), "stood down (left, out <s> s), <n> guards back to their own" (also when
  the zone is switched off or the contract ends). Editor: the zones action's owner, Guarded by the faction or guards,
  and the times.
- 0.440: `jammer`: the player's GPS jammed (`"on"`; Mission_EnableGlobalGpsJammer), off when the contract ends.
- 0.440: `shop`: the faction's shop `"open"` (default true) or closed (Shop_SetShopLocked).
- 0.440: `time`: `"seconds"` added to the running time limit and finish-fast clocks (less than 0: taken).
- 0.440: `complete`: `"objective"` N done now; one not started yet is done as it starts (skip ahead).
- 0.440: `lose`: bonus `"objective"` N lost now (one not shown yet never will be).
- `smoke` (0.579, The Crossroads: bodyguards pop smoke to cover his run): `{"when": ..., "do": "smoke", "at": [[x, y, z],
  ...], "spacing": 1}`: a smoke grenade at each point, `"spacing"` seconds apart (0 to 30, default 1), spawned 0.3 m up
  with Foundry Console's `Foundry_SpawnTemplate` as `foundry_smoke_<id>_<action>_<firing>_<n>`. The grenade is retail's
  `template_amm_smokegrenade` (`"template"` for another): the weapons layer's AmmoProjectile, SpecialEffectSet
  SmokeFlare, `detonateUponStop`, so spawned at rest it should go off where it lies (not yet seen in game). Each pop is
  logged: "smoke: popped 2 of 3 at (x, z), N m from the player (<template> as <name>)", or "NOT popped ...: <template>
  not loaded (Foundry_SpawnTemplate refused it)" or ": no Foundry Console".
- `remove` (0.580, Dry Season: the destroyed blocker's wreck must not stay in the lane the tanker leaves by): `{"when": "destroyed:<n>", "delay": 4, "do": "remove", "targets": [names], "unseen": false, "check_zone": "<zone>", "ignore": [names], "also": [names]}`. Takes its targets out of the world mid-contract (a vehicle's riders with it, its marker off): at once, or with `"unseen": true` once the player can't see them go (Foundry Console's Foundry_RemoveUnseen; `"near"` 25, `"far"` 80, `"max_wait"` seconds as for the end's `"remove"`). Each logged "remove: <n> removed at (x, z) (wreck|alive)". With `"check_zone"`, once they've gone (looked at each second, two minutes at most): "remove: zone <z> clear (none of N named objects in it; ...)" or "remove: zone <z> NOT clear: <n> (wreck|alive), ...", over the named objects of the mission's layer plus `"also"`, less `"ignore"` (the vehicle that is to drive through); traffic and unnamed wrecks aren't looked at. test-contracts fails a contract whose check zone is NOT clear.
- `drive_test` (0.513; Gaza: placed and dropped vehicles given PathMove sat at command status 2, crawling, while Follow drove): `{"when": "start", "do": "drive_test", "vehicle": "<crewed vehicle>", "path": "<path>", "seconds": 12}`. First the path as the game finds it (Utility_GetDistantSpawnPointOnPath from the vehicle, 0, 50 and 200 m on: the point and its heading, or NONE), the vehicle's type, yaw, driver and dormancy; then 8 forms in turn, the vehicle put back where it stood (ClearAll, Unanchor, Actor_SetPosition, Actor_SetYaw) before each: queued PathMove 1.0 oneway closestnode hiPri (Foundry's before 0.513), PathMove '1.0' medPri (retail's most common), 1.0 oneway firstnode medPri, 1.0 oneway closestnode with no priority (retail's drive-in), PathMove alone (defaults), the same order to the driver, and two controls, MoveToActor player0 and Follow player0. Each: "drive test <i>: <form>: handle <h>", lines at 2 s and at the end (metres from the start, m/s, status, yaw), and a summary "drive test result <i>: DROVE | did not drive <m> m (top <s> m/s, status <st>, handle <h>): <form>" (DROVE: 10 m or more).
  0.513, path orders: PathMove's words as the game reads them (Lua_ArgAiCommand, 0x11F920): the path (not found: no command at all, a nil handle), the speed (default 0.5), a mode word (`roundtrip`, `loop`, anything else one way), then `closestnode` (anything else: the first node), the priority last. Before 0.513 a path order without "oneway" passed 'hiPri' in the mode's place and so drove once; it now passes 'loop'. New keys: `"priority"` hi (default), med, lo or none; `"node"` closest (default) or first; `"now": true` gives it with Ai_Command (replacing what it's doing) instead of Ai_CommandQueue. Editor: the path order's Priority, Start and At once.
- `pursue` (0.512; Gaza's The Exchange: the IDF lost the player in seconds on a second run): a chase that engages every run. `{"when": "done:3", "do": "pursue", "targets": [names], "spawn": [{"template": "template_...", "count": 2, "air": true}], "faction": "nk", "target": "player0", "seconds": 60, "range": 400, "every": 4, "catch_up": 300}`. Named ones (already in the world) and/or made ones: `"air"` ones behind the player (`Utility_GetPointBehindPlayer`) 250 m on (50 m more each, to 400), 50 m over the ground, as retail's nw_china6 Hind and allies5 Little Bird; ground ones on the player's route 120 to 250 m back (where he was, kept from the contract's start), else 150 m behind him. All are kept awake, put on `"faction"` (riders too: killing them then counts against it, not their own side), given `Attack` (hiPri) on the target at once and again every `"every"` s while within `"range"`, for `"seconds"` (then on their last orders); a ground one more than `"catch_up"` m behind (false: never) is put on the target's route 120 to 250 m back. Log: "pursue: <n> (<template>) made flying 50 m up, <m> m behind the player" (or on the route of the player, or behind him with no route that far back yet), "pursue: <k> after <t> as <side> for <s> s", every 3 s "pursue: <n> at (x, z), <m> m from <t>, Attack <s> s ago, engaging" (Foundry_IsEngaging), "beyond <r> m: no Attack", "caught up: <m> m behind <t>, put on its route at (x, z)", "destroyed", "LOST: gone from the world", "over, all <k> down or gone", "<s> s up, <k> left on their last orders". JSON only (no editor fields yet).
- 0.471: `clear`: `"squad"` (`<encounter>:<squad>`) or `"squads"`: their living members are removed quietly
  (Actor_Remove), to keep a long contract's numbers down once the player has gone past them. Anyone within
  `"beyond"` metres of the player (default 40) stays, and so does anyone in front of the player within `"view"`
  metres (default 120; Actor_IsFacing, the player's body facing; 0 or `"unseen": false` drops that check). Those
  who stay are tried again every `"retry"` seconds (default 5; 0: once) until gone or the contract is over.
  Removed people fire no death events: a `dead:` moment, a fail condition and a kill objective don't count them
  (so a squad cleared before it's wiped out never makes its `dead:` moment). The build warns when a main
  objective needs a cleared squad. Members are found by name and by Squad_GetAllActors. The mission log notes
  each clear ("clear: 6 removed, 2 in view or near"). Pair it with the moment the player reaches the next part
  (`"zone:<zone>"`, `"near:30:<encounter>:<squad>"`): `{"when": "zone:section3", "do": "clear", "squad":
  "sw_allies21_enc:Section1"}`.

Squads read as the mission runs (0.517): a squad named by a destroy (`"squad"`, `"squads"`), a morale objective's
`"foes"`/`"friends"`, an attack's `"target_squad"`, `"distance_log"` or a squad moment (`dead:`, `near:`, `spotted:`)
starts with its placed members and gains anyone who joins it: whoever the game lists in it (Squad_GetAllActors,
looked at every 3 s) and whoever the contract puts in it (a drop's `"squad"`: its riders from the moment it sets off,
so men killed aboard count; a drive-in's or a spawn's `"squad"`). Logged "squad: enc:squad +<name> (how), N in it, M
alive". A squad may have no placed men at all (`"members"` empty in its encounter): then a destroy on it needs
`"expect"`, how many there will be in all (it's done once that many are down; the tray counts to it), and a morale
objective's `"foes_dead"` needs its `"expect"` (foes in all). An attack on a squad with nobody in it yet waits, and an
attack that found the squad all down goes on when someone joins it. A `"spawn"` without `"path"` takes `"squad"`
too. Retail's form for a crewed lorry (sw_sk1 SpawnAPC): an empty squad, a crewed template made on its path (a
drive-in) and a drop on it with `"squad"`.
0.518: squad orders (`exit`, `board`, `path`, `follow`, and an order with `"faction"`) read the squad as it runs too,
so `{"do": "exit", "squad": "enc:Lorry1"}` reaches the riders a drop counted, even if the lorry stalls before it
lands. The contract sim (`mod test-contracts`) seats a vehicle's crew as the game does: each `RiderOccupant_X` (not
none) in its seat by `RiderType_X` (driver, gunner, else passenger), as `<vehicle>_crew<k>`, for vehicles made by
Mission_Spawn and placed ones; ActorVehicle_GetRiderList gives one list of the seats asked for, as the game's.
0.522: `hold`, `move`, `close` and `attack` orders on a drop's squad also reach each rider still aboard, by name
(the game's squad gets him only as he gets out), and an `exit` order puts each rider into the squad as he gets out.
A drop whose vehicle stalls (under 1 m in 3 s) drives by MoveToActor to a marker the build places at its path's
last node (`foundry_drop_<mission>_<action number>`; to the player if the path isn't in the mission's layer) and
lands within 30 m of it, or where it stands if still stuck 12 s later. Every watched vehicle (a path, a drop, a
follow order) and its crew are kept awake; with a `"distance_log"` each gets a line every 3 s (where, how far from
the log's point, order, command status). `mod test-contracts --stall-drops` rehearses stalled paths.

`"distance_log"` (0.514, a mission key): `{"squads": ["encounter:squad", ...], "to": ..., "every": 5}`. Every "every" seconds (1 to 60), for each listed squad that is up (a wave's once it has arrived), the log gets "distance: enc:squad, N alive, nearest X m, farthest Y m from <to>; moving M of N (over 0.5 m/s), <first member> S m/s", and "none alive" once when they're all down. "to" is a point set (`"A"`, of the first squad's encounter, or `"encounter:A"`; the build puts in its middle), an actor's name, or `[x, z]`. For a playtest: standing or advancing.

`"spawn_log"` (0.580, a mission key, Dry Season): `{"squads": ["encounter:squad", ...], "check": 5}`. For each placed member of those squads (its layer's men, with their spots): "spawned: <name> at (x, y, z), placed at (px, py, pz) (enc:squad)" when he first exists, then "check" seconds later (0.5 to 60) "spawn: <name> on its spot (y ok, Y)", or "fell to y Y (N m below its spot)", "rose to y Y (N m above its spot)" and/or "moved N m from its spot" (1 m either way), with ", dead" if he is. "spawn: <name> NOT spawned (...)" if his squad is up "check" seconds and he isn't in the world; "spawn: <squad> none in the world yet, T s in (the player N m from its first spot)" at 30 s and each minute after, five times, while none of a squad is. For a playtest: men placed on roofs, tanks or ledges, and whether they stand on the collision there.

`"result_lines"` (0.617, a mission key): up to 4 rows of the mission's own under the pay on the contract-complete
screen, in its font, the value at the right edge (a row too wide is narrowed to fit):

```json
"result_lines": [{"text": "Killed in the area during the contract", "deaths": "all"},
                 {"text": "Homes destroyed", "value": 3},
                 {"text": "Bulletins heard"}],
"deaths_area": {"at": [1200, -340], "within": 300}
```

`"text"` is up to 60 plain characters, `"value"` a number or up to 30 characters. `"deaths"` counts the bodies that
fell since the contract began: `"all"`, `"civ"`, or a faction (`allies`, `china`, `mafia`, `sk`, `nk`);
`"deaths_area"` (x, z and metres) counts only those there. Someone whose body the game never keeps in its list (a
target set not to be cleaned up) isn't counted, nor
is anyone only subdued. Any script can set a row's value by its text before the screen
shows: `if Foundry_ResultLine then Foundry_ResultLine('Bulletins heard', 14) end`; a text no row has adds one. The
lose screen has no such rows. Needs Foundry Console.

`"max_alive"` (0.471, a mission key): how many of the contract's own people may be alive at once. The build
warns when its layer's squads and its spawns add up to more (before any `clear`), and the script counts its own
living people every 5 s and notes each new peak over it in the mission log ("alive: 31, over max_alive 25").
From 0.472 it also warns above 100 people alive at once (check the port's `ai:` log lines on the test PC) and above
4096 (the port's limit on awake AIs).

### How many AIs, and what happens to them away from the player (0.472)

The retail game has no limit of 25. What it has:

- **An active AI list of 256** (0x3219D8, appended by 0x65160 without a check) and **an AI name table of 256**
  (0x321E90, whose add probes for an empty slot for ever): the 257th AI awake at once wrote past the list and
  then hung the game. The port (0.472) moves the list to 4096 entries in guest heap, checked on append (an AI past
  it isn't scheduled, logged), and keeps the name table on the host (8191 names). Nothing for a mod to set.
- **A time budget of 5 ms a frame** for the AI scheduler (0x67060, [0x30D8E4]). Past it, AIs think less often
  (their level at AI+0x4B8 drops from 4 to 2 or 1): this, not a count, is what limited retail's crowds. A map sets
  its own: `maps/<name>.json` `"ai": {"budget_ms": 12}` (1 to 50; Foundry Console's `Foundry_MapAi`).
- **The dead**: 10 bodies in the corpse FIFO (rs.ini `CorpseCleanUpFifoSize`) and settled bodies removed once off
  screen (0x562E0). There's no timer. `"ai": {"bodies": 60}` keeps that many and stops the off-screen removal while
  the map is loaded. From 0.617 those kept also outlive the player's leaving: retail makes a street's or a script's
  dead vanish at the hibernation distance (212 m; their record says "die on sleeping"), and now they sleep and come
  back dead, as a layer's own people do. `"bodies"` is how many are in the world near the player, `"bodies_asleep"`
  (1 to 3000; 400 without it) how many more are remembered far off. Past either, the farthest and oldest goes (a
  second dead counts 0.2 m), those off screen before those in sight. `"bodies_last": "civilians"` takes every other
  faction's first, even one in sight. They last until the level is loaded again: a contract on a map of its own, a
  retry or a loaded save starts with none. Log: "bodies: N (N civilians'), N of them asleep; ... taken for room ...".
- **Hibernation**: a placed person farther than 212 m from the player (2D, 1.05 slack) is taken out of the world:
  its spore keeps alive, dead or subdued, its seat, hostage and verifiable state, and on coming back the game
  makes it again from its properties, so orders, alertness and ammunition start over. A layer's (or one squad's)
  `"hibernation": 600` writes `hibernationdistance` 600 on each squad member (50 to 5000 m): they stay in the
  world, as they are, that far out. Loose `"objects"` keep the game's; give one `"set": {"hibernationdistance":
  "600"}`. A map's `"ai": {"hibernation": 600}` (0.473) is the default for every layer on that map; a layer's
  and then a squad's own win, and `0` or `"default"` keeps the game's 212 m (for big crowds). Past 400 m off screen an awake AI still sleeps (0x505C0) but keeps its state.
- **The 64-slot wheeled-vehicle table** (0x320120): its add would hang at 64; the port (0.472) refuses the 64th
  instead (logged). Vehicles past 30 of the player's own clean-up list (`MaxVehicles`) go as in retail.

The port logs every 5 s under guest-snapshot: `ai: 143 awake (peak 151), thinking less often 37 (peak 52); AI
update 6.80 ms a frame (max 9.10), frame 16.9 ms (max 24.0), budget 12.0 ms, 143 named`.

New moments, for `"when"`, `"reveal"` and `"from"`:

- `"alarm:<alarm>"`: it sounds (Event_AlarmUsed).
- `"detected:<faction>"`: that faction detects the player (Actor_IsDetectedByFaction, looked at each second).
- 0.504 `"<moment> after <moment>"`: a `near:`, `spotted:` or world moment watched only once the other has happened
  (`starts:N`, `done:N`, or a moment), e.g. `"spotted:15:enc:Guards after starts:3"`: a guard seeing the player
  during objective 1 doesn't count. Use the same text everywhere it's meant (orders, actions, radio, a fail's
  `"from"`). The log says "watch spotted:15:enc:Guards after starts:3 starts". (The editor shows these as text only.)
- 0.594 `alerted:<encounter:squad>` or `alerted:<actor>`: one of them is at danger (alert 2) over the player, whether or not
  he ever saw them: the player is the enemy his AI found, or he was told of them (a comrade's shout) or hit by them and nobody
  else is his enemy. Caution (1) doesn't count, nor danger over anything else (a strike, someone else's fight), logged
  "alerted: not counted: ...". Looked at twice a second; one dead or captive doesn't count. Works with " after ". Log:
  "alerted: <who>, alert 2, N m from the player, <why> (acting on type T, target <name>, grudge against the player G)".
  Needs Foundry Console 0.594 (`Foundry_AiTarget`): without it the moment never comes, and the log says so.
- 0.594 `"unless"` on an order, action or radio line: `"subdued:<actor>"` (taken captive, and since held, carried or delivered),
  `"dead:<actor>"`, or a list of them. Looked at when its turn comes, after its "delay"; if one is true it's skipped for good,
  logged "radio line <x> skipped: <actor> is a captive already". An `escapes` fail needs none: it ignores a captive.
- 0.593 `unboarded:<actor>:<vehicle>`: his `board` order failed: 20 s on he's alive, free and not in it, and it is still there
  (send him on by foot). Not fired if the vehicle was destroyed first (`destroyed:` is), or he's dead or a captive. test-contracts
  doesn't count what's keyed to it as missed. A driverless vehicle is never given a captive for a driver, and once anyone has
  been aboard it, or been told to board it, only those may drive. `escapes` without `"aboard"` ignores someone riding only
  when he's in the player's own vehicle (`Ai_IsPassenger` is true in every seat, the driver's too).
- 0.592 follow orders, one ground vehicle each: `"trail": true` (or the metres behind, 12 to 60; true is 20) keeps it on the
  route the target itself took, that far behind (more at speed: 39 m at 15 m/s, 85 m at 25), instead of the engine's
  Follow, which aims at the target and picks its own roads. It drives to the order's marker, moved along that route and
  never put at the target; the route is cut where the target comes back over it. It stops when it's there, when the target comes back
  toward it, and whenever it couldn't stop 8 m short at 3 m/s2; off again once the route is 6 m longer than the gap.
  No `"catch_up"` unless given (no car's has ever held in a log: its position moves, its physics body doesn't); it
  remembers 1.2 km of the route and drives it. `"park"` and `"resume"` aren't used (leave `"park"` out). Logged: "follow: <v> on the route: ..." every
  5 s (gap straight and along the route, both speeds, metres off the route), "UNDER 8 m: ..." each time (and who was
  moving), "stopping, ... (why)", "stood still N m on from V m/s", "off again".
- 0.591 path orders: `"keep_crew": true` locks the vehicle (ActorVehicle_Lock 'prokat', retail's convoys; the player can't take it); `"must_arrive": true` makes test-contracts fail a run in which it never arrives (and wait for its arrival before wrecking it for a destroy). A stalled drive (driver back, or NOT moving 6 s with one in) is given its path again, up to 3 times, logged.
- 0.602 someone an `escapes` fail or a `verify` names, on foot on a oneway path (any `flee_speed`), standing (under 0.5 m/s) 3 s is given the path again at the same speed ("flee: <a> standing 3 s on <path> (command status S, alert A): path given again (N), nearest node k of n, ahead|behind him, D m from its end"), his `arrived:` moment watched on the new order. Anyone told to `board` a named vehicle likewise (6 s within 6 m of it): "board: <a> standing 3 s, D m off <v> (...): told to board again (N)". Each try waits 2 s more, up to 10, and from 3 again once he's gone on for 3 s; there's no last try. Not one asleep, subdued, aboard, at the path's end (standing within 3 m of it is arriving) or given another order; a path with `pauses` waits its longest pause more. `unboarded:` comes after 20 s, or 10 s after he was last told again, 28 at most. The game goes for the path's nearest node, or the next if that one is behind the way he faces. test-contracts plays each such contract once more with the runner losing his path order half way and his board order once, and fails if he doesn't get there ("rehearsal (a runner ducks and loses his order): ...").
- 0.608 one of those still at the same spot (under 0.5 m moved) at the 2nd try is wedged: he's sent back to the node before the nearest one (2 m sideways if there's none, or on his way to board a vehicle), then on along the path; stuck there again (within 2 m), from the 4th try he's put on the next node ahead once the player doesn't face him (the character, not the camera) or is over 25 m off, at the 6th whatever the player does. Log: "flee: <a> wedged at (x, z): sent back to node 7 | sent 2 m sideways | placed on node 9, 3.1 m on, player 31 m off, not looking". The build adds one marker to the contract's layer for it (foundry_back_<contract>). test-contracts plays it again with each runner stopped for good half way between two nodes.
- 0.590 a runner an `escapes` fail watches, sent down a path, must not have the civilian AI (a civilian template's aiType: it panics under fire, running in circles or home): test-contracts fails it; give it `"set": {"aiType": "general"}`. A fleeing runner going round in place (30 m+ run in 12 s, under 8 m got) is logged "flee: <a> circling: ..." (test-contracts fails on it). A paced runner's "arrived:" moment survives the pacing's PathMove re-issues (each watched again; within 3 m of the oneway path's end counts), and a board order to a named vehicle logs "boarded" or "failed to board <v>: why". `"when": "aboard:<actor>:<vehicle>"` is an NPC getting in (`boarded:<vehicle>` is only the player; keyed to a vehicle an NPC boards, test-contracts fails it).
- 0.589 deliver `"landed": true, "exit": true` (optional `"exit_text"`, default "Get out of the helicopter."): done once the aircraft is set down in the zone AND the player is out of it. While landed with him aboard the line shows once ("deliver: <v> landed, the player still aboard: waiting for him to get out"); getting out logs "deliver: player out of <v> (on foot at (x, z), N m from it)" and completes it; lifting off first logs "deliver: <v> lifted off again: not landed" and the landing starts over. With it the player is never aboard when the objective completes, so a remove action on its done moment can take the aircraft at once.
- 0.588 `"flee_speed": "catchable"` (the default) re-issues its runner's PathMove (closestnode) only when the node nearest him is ahead (the build passes each path order its nodes, a looping one too): just past a node, the closest one is behind and he ran back to it (Tunnel Rat). Logged "flee: <a> speed change held: nearest node k of n is behind him", and "flee: <a> turned back: N m further from the end of <path> than at his closest (D m), nearest node k of n, behind him|ahead" for one moving away from his path's end for 2 s (test-contracts fails on it).
- 0.587 escorts and followers with the civilian AI: test-contracts fails an escort objective's target, or a `follow` order's follower, whose built aiType is civilian (as template_civ_prisoner's): the game's civilian AI runs home under fire rather than following. Give them `"set": {"aiType": "general"}`. An escort straying back is logged "escort <a> strayed N m toward (x, z), where they were freed (H m from it, the player D m), called back: <order> (alert A, hit (health X to Y), hit by the player, the player aboard <v>, order status S)", each reason only when the Lua sees it.
- 0.586 a `dies` fail condition logs who it lost and where, before FAILED: "fail condition dies: <who> killed|destroyed at (x, z), Y m up, the player N m off".
- 0.584 `Foundry_ContractGuard(x, z, r)`: every contract's Lua defines it for map scripts. It returns the nearest live actor the running contract needs within r m of (x, z), and its distance, or nil (none, or the contract over). "Needs" means objectives' and fail conditions' targets, vehicles and squads, and those its orders move. Gaza's ambient airstrikes ask it with 70 m before each strike and log "strike skipped: building at (x, z) N m from <actor>" (a strike had killed sw_china22's courier).
- 0.583 timed legs (Gaza's Lifeline): a `timer` fail condition takes `"leg": "Gate->Shati"` (its name in the log; else "<from>-><until>"), and `"route_m"` (the leg's length by road, measured) with `"test_speed"` (m/s). The log says "leg <name>: on, limit L s, <vehicle> N m (straight line) from <zone>", then "leg <name>: limit L s, made in T s (S s spare)" at its "until", or "leg <name>: limit L s run out, <vehicle> still N m (straight line) from <zone>; missed by about M s at its pace so far (C m/s closing, D m from its start)". The vehicle and zone are the "until" objective's, when that's a deliver. test-contracts drives a leg with "route_m" in route_m / test_speed seconds from the leg's start (it must be made: "leg <name> at its test_speed: missed (...)"), then plays it again at half that speed, which must miss ("leg <name>: made at half its test_speed (...): not brisk"); the margin is in its notes.
- 0.581 `"after"` on an order, action or radio line (The Crossroads: a `destroyed:` moment came long before the breach it was meant to follow, and the runner left early): `{"when": "destroyed:sw_mafia22_getaway", "after": "done:4", ...}`. Its moment counts only once the "after" has happened (`starts:N`, `done:N` or a moment); before that it's skipped, logged "order path to <who> skipped: destroyed:<actor> came before done:4" (or "action <kind> ...", "radio line N ..."), and it can still come later. test-contracts (0.582) holds a gated moment until its "after" has happened, as the game would (he boards, the car is wrecked, after the breach). Unlike `"<moment> after <moment>"` (below), which starts watching only then, so a vehicle destroyed earlier still counts the moment the watch starts. A `destroyed:` moment now logs what fired it: "destroyed: <actor> health H, alive|dead at (x, z) | NOT in the world (removed or never there)[; made invincible by the contract], the player N m off"; an `invincible` action on someone not yet in the world logs "NOT made invincible".
- 0.596 chasing vehicles have their driver and gunner: every ground vehicle of a `pursue` (targets and spawned ones), and of a
  `drop` with `"attack": true`, that comes with one (its RiderOccupant for a driver or gunner seat) is looked after from the
  contract's start. An empty seat gets its own man back if he's on foot within 15 m, else a new one from the same template, out
  of the player's sight (over 150 m off, or not faced) unless the chase has been on for 4 s. One killed or taken captive is
  never replaced. 0.599: one gone from the world without that ("crew: <v>: its gunner (...) gone, not killed, N s into the chase:
  another is put in"), or out and over 15 m off for 6 s ("its gunner got out and is D m off: another is put in"), is; at most
  6 seated a chase, and three in a row not seated end it ("given up"). 0.600 logs each seat found empty ("crew: <v>: its gunner
  (...) out of the seat, asleep|awake, D m off (N s into the chase, D m from the player, vehicle health H)", or "no gunner in the
  seat, none seen there before"), and every chaser's crew each 30 s ("crew: <v> now (N s): ...; put in K, gunner lost").
  0.601: one killed or taken captive before the chase is replaced once it starts ("crew: <v> had no gunner: its gunner was killed
  before the chase: a new one (<template>), ..."); one lost once it's on still isn't. `"crewed": false` on the action turns it off. Logged "crew: <v> at the start of the chase (pursue): driver
  ..., gunners N ...", "crew: <v> had no gunner: a new one (<template>), D m from the player, before the chase; seated (...)",
  "crew: <v>: its gunner killed, not replaced" and "crew: <v> 8 s into the chase: ...". test-contracts fails one still short
  of a driver or gunner then that it didn't lose.
- 0.606 the gunners of chasing vehicles fire: for every vehicle of a `pursue` while it lasts, and of a `drop` with `"attack": true`
  from its start, each man at a gun is given a grudge against the target and the vehicle they're in (`Ai_AddEnemy`, 5 s, renewed
  each second) and an `Attack` of his own, again every 3 s while he isn't on them; one put in later too. Whatever the faction of
  the player's vehicle: an `Attack` given to a vehicle reaches its own AI only, and its gunner judges someone driving by the
  vehicle's faction. The `relations` aren't touched. Logged "gunner: <v>: on player0 N s into the pursue, D m off (...)", and one
  line a vehicle every 10 s of the first 60: "gunner: <v> N s into the pursue, D m from player0: on the player or their vehicle,
  type 7 <what>, grudge G, Attack given K times; on them T of the last 10 s; their vehicle at H health (H0 at the last line)", or
  "NOBODY at the gun". Whether he fired isn't known to a script: the health is what shows it. test-contracts fails a chase whose
  gunner isn't on the player.
- `horn` (0.595, an action): `{"when": "start", "do": "horn", "targets": [people or vehicles], "squads": ["enc:Squad"], "on": false}`:
  they don't answer the player's horn (`Ai_EnableHornResponse`: in the game they get into the vehicle that honks). A vehicle
  named means everyone aboard it. Given again every 2 s, so it holds for one who wakes, joins the squad or boards later.
  The last action to name someone wins; everyone answers again when the contract ends. Logged "horn: N ignore the horn of the
  player", then "horn: <a> ignores it too (...)" for each later one.
- 0.595 a parked follower (ring or trail) is stopped: no Follow under it, anchored at 0 m, until `resume`. Over 2 m from where
  it stood is logged (at most every 10 s, 40 a contract) and it's held again: "follow: <v> parked but moved N m, at S m/s, D m
  from <target> (its AI on: <what> (type), target <who>, alert A); held again where it is". The AI part needs Foundry Console 0.594.
- `lock` (0.581, an action): `{"when": ..., "do": "lock", "targets": [vehicles], "on": true}`: the player can't get in (retail's `ActorVehicle_Lock(v, 'prokat')`, sw_mafia5's helicopter); `"on": false` unlocks (`'none'`). Logged "lock: <v> locked: the player cannot get in" / "unlocked".
- 0.504 markers in the log: each `Objective_SetTargetActor` / `SetTargetVector` (retail's objective code's too) as
  "marker: <objective> on <target> (primary|secondary, <icon>; map, pda, world on|off)", and "marker off: ..." /
  "markers off: <objective>" for a marked one taken off (`Objective_RemoveTarget`, `Objective_Remove`).
- 0.503 `"trespass:<faction>"`: that faction spots the player trespassing on its ground (Event_ActorSpottedTrespassing,
  as retail's sk4, sk1 and mafia contracts).
- `"filmed"`: the press films the player (Event_PlayerIsBeingFilmed).
- `"seen:<actor>"`: the player looks at them (Event_ActorInFocus).
- `"arrived:<vehicle>"`: a vehicle given a one-way `path` order (or a drop) reaches its end (Event_AiCommandStatus).
- `"sold:<kind>"`: one of that kind is sold at a shop (Event_OdfSold).
- 0.440: `"destroyed:<actor>"`: it's destroyed or killed (a bridge, a building; Event_ActorHitPointsLessThan).
- 0.606: `"subdued:<actor>"`: they are taken captive, by anyone; looked at twice a second. One taken before the moment's
  " after " has come counts as soon as it has. E.g. `{"when": "subdued:officer", "do": "invincible", "targets": ["officer"]}`.
- 0.440: `"hostile:<actor>"`: they turn hostile to the player (Event_ActorIsHostileToward).
- 0.440: `"boarded:<vehicle>"`: the player gets into it (Event_AiInNamedVehicle).
- 0.440: `"entered:<zone>:<actor>"` or `"entered:<zone>:<encounter>:<squad>"`: one of them enters the zone
  (Event_ActorInBoundary on each, once they're there): "the line is breached".

New objectives and options:

- `{"type": "identify", "targets": [...]}` or `"squad"`: look at each (Event_ActorInFocus), as retail's "identify the
  target" with the binoculars.
- `{"type": "sell", "kind": "nk_veh_frog7", "need": 2}`: sell that many of a kind at a shop (Event_OdfSold), as
  sw_mafia1's stolen vehicles.
- Escort's `"too_far": 80`: further than that many metres from the farthest of them still on the way shows
  `"far_text"`; with `"far_fail": 20`, that many seconds away fails it (`"far_lost"`, default "You left them
  behind.").
- **Followers keep pace (0.534):** `"follow_speed"` on a `follow` order and on an escort objective: `"match"` (the
  default), `"run"` or `"walk"`. The engine's Follow takes no speed and lets people fall behind. With `"match"`,
  one on foot more than 6 m behind is given `MoveToActor` at 1 (a run), at 2 (a sprint) when over 20 m back or the
  target is going over 6 m/s, and Follow again within 3.5 m; one not getting 2 m closer in 4 s is given it again.
  `"run"` never sprints. One aboard a vehicle is left to it. A following vehicle (`"park"`) more than 40 m past its
  place in the ring behind a target going over 2 m/s drives flat out (`MoveToActor` at 2) and follows again within
  15 m of its place or when the target slows; one that doesn't move on it in 6 s goes back to Follow and isn't
  chased again (the catch-up from `"catch_up"` m stays the backstop). `"walk"` is the engine's own Follow, for
  deliberate slow escorts. An escort with `"catch_up"` keeps that instead. Log: "follow: <name> running
  (MoveToActor 1), 14 m behind, player0 6.2 m/s, it 5.8 m/s" (sprinting, walking with <target> (Follow), still
  running, again), "follow: <vehicle> driving flat out (MoveToActor 2), ...", "matching pace again: ...". A new
  order to them ends it. In the editor: Pace on follow orders and escort objectives.
- Escort's `"catch_up": {"beyond": 10, "speed": 1, "every": 3}` (0.485; `true` for those defaults): the
  engine's Follow lets them fall behind, so one still on the way, alive and on foot, more than `"beyond"`
  metres from the player runs to them (`MoveToActor` at `"speed"`, 1 a run), asked again every `"every"`
  seconds while not getting 2 m closer; within half of `"beyond"` (4 m at least) they follow again. Each order
  is a mission-log note ("catching up", "asked again", "caught up").
  0.506: `"path": "<path>"` (and `"path_speed"`, 0 to 4, default 2) sends one behind along a path instead
  (`PathMove` from its nearest node, one way), for corners `MoveToActor` finds no way round (tunnels): lay it
  from where they're held toward the escort's zone.
- 0.506, every escort: a log line every 3 s for each one still on the way ("<obj>: <actor> following|catching
  up|aboard|in zone, <d> m from the player, <h> m from where they were freed, command status <n> (<command>)";
  `Ai_CommandStatus` of the catch-up move, "none (Follow)" while following). One following whose distance from
  where the escort started them fell by over 4 m in those 3 s while the player got further away "went back
  toward where they were held": it is sent to the player again (as catch-up, which an escort without `catch_up`
  takes on from then, 10 m), and the line says with what. Placed civilians (aiType civilian) flee home under
  fire; retail's followers (admnd's pilots, sk2's spy) are aiType general.
- Defend's `"bar": true` (or a label, default "Health"): their hit points as retail's bar (`[bar%02d]`).
- Fast's `"scaled": true`: the bonus paid is scaled by the share of its time left (retail's sw_allies5).
- 0.440: `"either": true` on a main objective: it and the main objective before it start together, and the first
  one done completes the step; the other is dropped (its markers taken down, unpaid). Retail's nw_sk1: destroy the
  KIFV or recover it.
- 0.440: any fail condition's `"bonus": N` (a bonus objective's number): instead of failing the contract it loses
  that bonus, as retail's "evade detection" bonuses.
- 0.440: `{"type": "casualties", "kinds": ["civ_hum_man", ...], "most": 3, "label": "Civilians"}`: deaths of
  those kinds (however they die) are counted on screen (`"label": n of most allowed`); one more than `"most"` fails
  (or, with `"bonus"`, loses a bonus).

The Missions pane has these as World events (each with a "Set here" for a point) and in every moment picker. The
contract tester plays them all through; they haven't been tried in game yet.

### Testing contracts without the game

`python -m mercfoundry mod test-contracts <build> --retail <DATAxbox> [--map <new map>] [--only <id>] [-v]` (0.426, `mercfoundry/contracttest.py`) plays every contract in a built mod against a stand-in for the game, and exits 1 if any has a problem:

- **Start**: as the giver's yes starts it (free roam on its map, `foundry_Start_<id>`, the level again, the map's script running the contract's in its own Lua state), with the game's own mission scripts from the build.
- **Played through**: each running objective is done as a player would, 15 s after it starts (its zone entered, targets killed, subdued, used, boarded or brought in, its clock run down); the player also visits every zone a moment waits on and comes near every squad a "near" moment watches. The contract must reach `post_MissionComplete`, pay (mission.ini's ContractFee), post its follow-up mail, take back `delete_mails`, remove `remove`, unlock `unlocks`, and every radio line, wave and order must have come. It must also be noted done in `foundry_contracts`.
- **Fail runs**: each fail condition gets a run of its own. Once it's armed it happens (the protected one dies, the clock runs out, the player leaves the zone, the alarm, spotted, hostile, escapes), and the contract must fail. One never armed in a full run is a note.
- **Names**: every actor, zone, path and layer the contract's tables name must be in the build's layers. An `"unnamed": true` layer (the GIS buildings) has no names in game, so its objects can't be targets. An object with `"named": true` keeps its name there (0.463): a target, or one a script removes (`Actor_Remove`) or a gate takes away.
- **Code**: Lua errors; calls to a function the game doesn't have, or one from a game script the contract didn't load; event callbacks that aren't defined; mails missing from emails.ini or whose subject or body text is missing (blank in game).
- `--map` also starts, wins and loses that map's side contracts, as `mod sim` does.
- **Faster (0.568)**: contracts play across worker processes (`--jobs N`, default the CPU count up to 8; the report stays in order). A contract whose inputs are as at its last pass is reported from a results cache, `contract-results.json` in the build cache's folder, and not played again. Its key hashes every script except the other contracts' own mission scripts, everything the stand-in reads of the build's layers, the text, mission.ini and mails, the game's script names, the options, and the whole toolkit's code. Only passes are kept, so a failing contract plays every time. `--all` plays every one; `-v` always plays.
- Orders: `{"do": "hold", "stance": "crouched"}` on named targets holds them crouched (retail's cower, re-armed when they wake) until a later order or an escort (0.570). A mission's `"damage_log": {"targets": [...], "until": "done:N"}` logs each hit on them and, at that moment, each one's faction, health, weapon and last command.
- A bonus objective with `"hold_completion": true` holds the contract's completion while it is started and still under way, until it is done or lost (its own lose conditions still end it; its marker stays). Logged "complete: waiting for bonus foundryN (escort)", then "complete: foundryN done, completing" (or lost). Only on a bonus objective. Whether or not it holds, the COMPLETE line names each bonus that started and wasn't earned: "bonus foundryN (escort) started, not earned (lost)" or "(still under way)" (0.572).
- A hold objective with someone riding along (0.568): the player steps out at its zone and stands there. The riders get out and stand 2.4 m off, in the zone, so the on-foot ride block runs ("board: X with the player at <objective> (<zone>): 2.4 m, in the zone").

`python -m mercfoundry mod check <mod> --data <DATAxbox> --out <build> [--map gaza] [--tool "tools/check_collision.py {out}" ...] [--all] [--no-build]` (0.568) builds the mod, then runs test-contracts, the sim and each `--tool` script (run in the mod's folder; `{out}` is the build) side by side. Each stage's output is printed in a fixed order with its wall time, then a stage-times line and "all checks passed" or "FAILED: <stages>". `mod build`, `mod sim` and `test-contracts` also print their own time before their last line.

Each contract gets a line (`ok`, or `BAD` with its problems; `-v` adds its steps). The engine is a stand-in, so AI, physics, whether a squad really follows and the game's crashes still need a playtest.

### Mission givers

A mission file's `"contact"` decides who offers it:

- Absent or an object without `"position"`: a contact beside the faction's HQ bouncer (below).
- With `"position"` and `"heading"`: a giver placed on the map. The build puts the giver in a layer of its own, `<id>_giver`, that loads with the map in free roam, copied from `"template"` (default the faction's bouncer) with that template's loads, so any character works, even one whose template lives in a mission's layer (the Ace of Clubs is in `aclubs_mission1`, loaded only during that mission; spawning from it in free roam fails). The contracts script waits for the actor (up to 15 s: it can appear a moment after its layer loads), then:
  - sets its side, `"side"` (default `"civ"`), with `Ai_SetFaction` and `Ai_SetHostileRange(name, 0)`, again each time it wakes (a side set while it is dormant doesn't hold; `nw_sk4` does the same for its mole);
  - makes it no card to verify (`Actor_SetVerifiable(name, FALSE)`: an Ace template is verifiable), and with `"stay": true` holds it in place (`Ai_CommandQueue(name, 'Wait', 'hiPri')`, as retail holds its helicopters), with `"invincible": true` makes it unhurtable (`Actor_SetInvincible`), and with `"lose_if_killed": true` withdraws the contract for good when it's killed (scribble memory `foundry_lost_<id>`; otherwise it's back the next time the map loads);
  - marks it per `"marker"`: `"gold"` (the HQ bouncers' target type, default), `"primary"`, `"secondary"` or `"none"`, with a plain blip (the faction's HQ blip would move the faction's HQ icon to it);
  - and lets the player use it once at a time (saying no re-arms it).
- `false`: no one (the mission starts from its Lua line, or from the HQ sequence below).

`"requires": ["sw_china9", ...]`: the contact or giver appears only once those missions are done (`foundry_done_<id>`), for chains of side contracts.

Tested in game (2026-11-15): a placed giver copied from the Ace of Clubs stood where placed, with a gold marker and its name, and didn't attack.

### Offering the mission at the HQ

The HQ's own contract order can't reach a new mission. The bouncers (`bouncer` script) offer the current arc position only while it is within the chapter's range (`util_GetLastMissionNumberInChapterArc`). Positions are also fixed in several other places: ace missions at 3 and 6 for allies (`util_IsAceMission`), chapter starts, the final mission, and gameflow's layer rules. So appending a mission puts it after the province's last contract, and inserting one would shift all of those.

Instead, each mod mission gets a contact at its faction's HQ, a side contract you can take whenever no contract is running:

- **Where it comes from.** The build patches one line into `global`'s `LoadNoMissionState`, right after `SpawnBouncers(TRUE)`. That line runs a generated script, `foundry_contracts`, listed in `sw` and `nw`. The script spawns each contact on its map.
- **How it looks.** The contact uses the faction's bouncer template and stands 3 m from `loc_hq-<faction>-bouncer`, facing the way that spot faces. It is marked like a bouncer (`util_SetupSingleTargetActorObjective` with `TARGET_TYPE_HQ_<FACTION>`): a gold ring, a name above it and an HQ blip.
- **Using it.** The prompt reads "Discuss contract: <title>". Using the contact asks yes/no with the mission's title and description (`Utility_QuestionBox`). Yes starts the mission through `DebugSkipToMission`; no leaves the contact there.
- **Campaign progress is kept.** Starting a mission through `DebugSkipToMission` makes it the faction's current arc position, and finishing it adds to `current_<faction>_mission` and the completed-mission counters (`mission_MissionComplete2`). So the contact saves `current_<faction>_mission`, `total_missions_completed<faction>` and `num_std_missions_cmpl_<faction>` before starting. A second hook, the first line of `LoadNoMissionState`, puts them back when the contract ends, however it ends. A failure with a retry isn't an end: `Retry` queues the same mission (`SkipTo_MissionNumber`) before the script closes, and the retried mission reads the arc position again in `mission_GenericInit`, so the values stay until the retried contract ends. (Putting them back there erased China's position on a first China contract, and the retry's script stopped on its first line.) The game runs `LoadNoMissionState` when a mission script closes; it is the first argument of `LoadMission`'s `Utility_RunLuaScript`.
- **Completions are remembered.** If the mission just completed (`JustCompletedStandardMission`, read before `LoadNoMissionState` erases it), the scribble value `foundry_done_<id>` is set and the contact no longer appears. `"repeatable": true` in the mission file keeps offering it.
- **Settings.** Change the contact with `"contact": {"name": "Major Kim", "prompt": "Ask about the job", "template": ..., "location": ..., "offset": [3, 0, 0], "yaw": 0}`. Leave it out with `"contact": false`.

### In the faction's HQ contract sequence

`"hq": {"after": <arc position of the retail contract it follows>}` (0: before the first; `"chapter"` when the position is a chapter's last, as China's 3 on `sw`) has the faction's own HQ bouncer offer the mission at that point of its contracts on the map. Retail campaign rules are tied to arc positions (`current_<f>_mission`): ace and face-card missions, chapter starts and ends, the final mission, gameflow's layer rules. So the retail positions never change. The mission is a sub-step at the position of the contract it comes before: while it runs, a scribble flag (`foundry_ins_active`) makes `util_MissionSeqNumToMissionAssetNum` give its number. The build patches (only when a mod mission uses `"hq"`; `mercfoundry/hqsequence.py`):

- `util_misc`: the asset lookup as above, and `util_IsAceMission`, `util_IsFaceCardMission`, `util_IsFinalMission` and `util_IsPlayableIntro` say no while it runs;
- `bouncer`: the bouncer also appears past the chapter's last contract when an insertion is waiting there, and offers it with a yes/no box (the briefing room has no table for a mod mission);
- `global` (`SetupChapter`): keeps the chapter while an insertion or a side contract runs (their arc positions would otherwise switch chapter and reset the other factions);
- `gameflow`: retail in-mission layer rules don't apply while it runs.

The campaign values are saved and put back as for a side contract, and a completed insertion is counted (`foundry_ins_done_*`) so the bouncer moves on. The mission's number is still appended to the arc, so `DebugSkipToMission` and contacts work too. The old `"after"` (inserting a number into the arc) shifted every retail position after it and broke chapters, aces and the final mission; it now appends and warns.

Limits: not before sw allies' first contract (the playable intro); `sw` has no bouncers in chapters 3 and 4; for allies, an insertion after the chapter's last contract sits beside the ace bouncer, and taking the ace first skips it. Not tested in game yet: the build's patches apply to the retail scripts, and the editor offers each faction's points with their contract titles.

To reach free roam at a faction HQ from Skip Intro (Foundry Console's Lua box):

```lua
Utility_WriteStringToScribbleMemory('SkipTo_Map','sw') Utility_EraseValueFromScribbleMemory('SkipTo_Faction') Utility_EraseValueFromScribbleMemory('SkipTo_MissionNumber') Utility_EraseValueFromScribbleMemory('mission_accepted') Utility_WriteStringToScribbleMemory('PlayerStartLocationName','loc_hq-allies-respawn') Utility_ResetToBaseLayerOnly('sw')
```

Tested in game (2026-11-08): the contact stood beside the allies bouncer with a ring, its name and the right facing, offered the contract, and started it. After the contract was completed, `current_allies_mission` was still 2, as before, and the contact was gone.

To try a mission without playing up to it, run this in Foundry Console's Lua box. It works from anywhere, including Skip Intro, and reloads the `sw` map at the faction's HQ with the contract accepted:

```lua
Utility_WriteStringToScribbleMemory('SkipTo_Map','sw') Utility_WriteStringToScribbleMemory('SkipTo_Faction','allies') Utility_WriteNumberToScribbleMemory('SkipTo_MissionNumber',9) Utility_WriteStringToScribbleMemory('skipto_via_cheating','true') Utility_EraseValueFromScribbleMemory('mission_accepted') Utility_ResetToBaseLayerOnly('sw')
```

This is what `global`'s `DebugSkipToMission` does, plus the map switch. Use a throwaway session.

Tested in game (2026-11-08): `sw_allies9` (three NK soldiers copied from a mission-6 template, placed north of the allies HQ), started from the skip line above. The contract mail arrived, the objective showed its text with markers on the soldiers and a 0/3 counter, and the counter rose to 3/3 before the mission completed.

### Path events

A path can make the characters following it play an animation when they reach
a point, such as a guard fidgeting at each end of his beat:

```json
"paths": {"guard_beat": {"points": [[x, y, z], [x, y, z], [x, y, z]],
                         "events": {"0": ["all_allies_fb_fidget01"],
                                    "2": [{"anim": "all_allies_fb_fidget03", "value": 50},
                                          {"anim": "all_allies_fb_idle", "value": 50}]}}}
```

- **Animations** are clip names, such as `all_allies_fb_fidget01` or
  `all_sk_fb_fidget02`. Load them with the layer's `"loads": {"animation": [...]}`
  if nothing else does.
- **`value`** is the chance in percent. A bare clip name gets 100.
- The game stores events per point in the path's `EVNT` chunk. Each point has
  a list of entries: the clip name, the chance, and a word the game reads as a
  float and treats as on above 0 (all retail events leave it at 0).
- Retail barely uses events: 11 of 3,367 paths have them, mostly in developer
  test layers. The one shipped event, NW Mafia 1's `mafia1_pskat1`, has a
  chance of 0, so it never plays.

Tested in game (2026-11-10), on the test range. A soldier patrolling a path
with `"value": 0` walked without fidgeting. With 100, he fidgeted at both ends.

### Traffic zones

The game's traffic is people and vehicles that walk and drive set routes: the
civilians around towns, convoys, patrols, helicopters. It's organised in
zones. A mod layer can add its own zone:

```json
"paths": {
  "p_foundry-range_01a": {"points": [[x, y, z], ...], "properties": {"width": 3.0},
                          "links": [{"path": "p_foundry-range_02a", "their_point": 0}]},
  "...": {}
},
"traffic": {"foundry-range": {"density": 10, "urgency": 10}}
```

- **Zones are declared by the map.** The map's level config (`SW\SW.ini` for
  the south map) lists every zone as a `[TrafficZone]` section: `Name`,
  `Density`, `Urgency`, `CivDensity`, and for vehicle zones `Encounter` and
  `Squad`. The game reads it when the map loads. The south map declares 100
  zones, the north 66, and the game keeps at most 150. `"traffic"` adds
  sections to the layer's map config, written into the mod as a loose file.
  Keys: `density`, `urgency`, `civ_density`, `encounter`, `squad`.
- **Routes are paths named for their zone.** A path named `t_<zone>_<id>` is a
  vehicle route and `p_<zone>_<id>` a pedestrian route, for example
  `p_dmz-peds_01a`. They join their zone when their layer loads. The zone name
  is the part between the first two underscores. Routes have a `width` and
  link end to end. A mission's routes can arrive with its layer after the map
  loads, as NW Allies 7's `t_a7-NKground_*` routes do. The game keeps at most
  1,024 routes; the south map's own use about 700.
- **Scripts fill the zone.**
  - `Traffic_AddZoneSpawner('<zone>', '<template>')` adds a template to spawn.
    An optional third argument is a cap; the default is 10,000.
  - `Traffic_AddZoneCivSpawner` adds a civilian template.
  - `Traffic_ResetZoneSpawners` and `Traffic_ResetZoneCivSpawners` clear the
    lists.
  - `Traffic_SetZoneDensity` and `Traffic_SetZoneEnabled` set the density and
    switch the zone on or off.

  The template must be loaded where the zone is used. A copy of a template in
  the mission's own layer works: `{"from": "template_allies_gunner", "name":
  "template_my_soldier"}`.
- **Where traffic appears.** The game spawns traffic only within about 45 m
  ahead of the camera: 20 m ahead with a 25 m radius on foot, 30 m and 38 m
  in a vehicle (0x16A800). So routes need to pass in front of the player.
  Short routes right beside the player stay empty.
- **Density is metres of route for each one** (0.621, the game's code: the
  route's length over the density + 5), so a *higher* number is *emptier*;
  `CivDensity` is the same for civilians on foot, without the 5. To thin a
  whole map out, use `Foundry_CrowdScale` (OVERLAY.md).
- **Density isn't a count.** With density 10, a 400 m loop on the test range
  filled up gradually: 7 soldiers, then 17 as the player looked around.
  Without any spawner, a zone spawns the game's civilians.

Foundry Console's `Foundry_TrafficZone('<zone>')` shows the game's view of a
zone: whether it exists, its density, whether it's enabled, its spawners and
their resolved templates, and how many routes joined it.

Tested in game (2026-11-10), on the [test range](#test-range): a walking
loop in the range layer, declared with `"traffic"`. It was filled from a copy
of the allied gunner template in the same layer, and allied soldiers walked
it.

### Test range

`python -m mercfoundry test-range DATAxbox "<port>/mods/Foundry Test Range"`
writes a source mod, built from your own game files. It holds:

- a flat 240 m pad on the south map, centred on (-480, 500) at 135 m;
- the range layer;
- `range.lua`.

The site is 220 m or more from every traffic route, soldier and vehicle in the
game, inside the playable area, so whatever moves there belongs to the test.

In game (free roam on the south map), run `Foundry_Range()` in Foundry Console.
It runs `range.lua`:

1. It loads the range layer once.
2. It moves you to the pad's north edge. The game's north is −z.
3. After 3 seconds it calls `FoundryRangeTest()`.

Edit `range.lua` in the mod folder to change the test; the change applies the
next time you run the command. Layer changes need a relaunch.

### Radio lines

A mission can have voiced radio lines with subtitles, as the game's own
contracts do. Each line needs three parts:

- **The voice:** `sounds/fio/new/<cue>.wav` adds a new cue to Fiona's bank (any
  bank works; see [SOUND.md](SOUND.md)).
- **The subtitle:** a string `vo.<bank>.<cue>` in the mission file's
  `"strings"`, e.g. `"vo.fio.S10START": "Foundry here. ..."`. It goes into the
  mission's own text record, as retail subtitles do. The speaker's name comes
  from `interface.subtitlename.<bank>` ("Fiona :").
- **Playing it:** `Radio_QueueMessage('<cue>', pre, post, delay)` from the
  `util_banter` script (load it with `Utility_LoadUtilityScript('util_banter')`).
  It plays `fio.<cue>` through the game's banter queue, so lines never overlap.
  `post` names a function to run when the line ends, for example to complete
  the mission after the last line.

Give each line a delay of 3 to 4 seconds when it starts with an objective
message (`util_ObjMsgPrint`). The game doesn't show a subtitle while that
message is up, so a line that starts with one plays without its subtitle.

`dev-mods/second-contract` has three lines: a briefing when the objective
appears, one after the first kill, and one after the last. The last line
completes the contract:

```lua
Radio_QueueMessage('S10DONE', nil, 'FoundryContractDone', 3.5)
```

Tested in game (2026-11-09): all three lines played with their subtitles. With no
delay, none showed one; the same line played with no objective message
up did show its subtitle.

Not yet decoded: path animation events (`EVNT`), how traffic zones pick encounters (`Traffic_SetZoneEncounter`), and the first `INFO` word of point sets (always 1).
