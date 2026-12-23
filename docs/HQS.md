# Faction HQs: retail, and a new map's interiors

How the game's own HQ visits work, from its scripts (bouncer.lua,
briefing.lua, briefing_utilities.lua, briefing_config.lua,
briefing_interactions.lua, global.lua) and the recompiled code; then what a
mod's new map does instead (maps json `"interiors"`, missions.py
interiors_lua), and where the two still differ.

## Retail

### The way in: the bouncer (bouncer.lua)

- Each faction's HQ guard is `template_<faction>_bouncer`, spawned at
  `loc_hq-<faction>-bouncer` when free roam starts, if the faction has a
  contract left in the chapter's arc (and the map is one of its maps).
- It carries the faction's HQ objective (`TARGET_TYPE_HQ_<FACTION>`, blip
  `hq<faction>`), an `Event_ActorHitPointsLessThan` (killed: it respawns once
  the player is 300 m away) and an `Event_FactionAttitudeChange` (the use
  prompt switches between enter and bribe).
- Within 15 m it plays a mood animation every 5-10 s: `fb_mood_friendly`,
  `_neutral` or `_unfriendly` (none when hostile).
- Hostile: using it offers a bribe (`util_GetBribeCost(chapter)`; paid, the
  faction's mood goes to `util_GetPostBribeMood()`).
- Using it: the player and bouncer turn invincible, control is taken away,
  `current_faction` is written, the music stops and a bouncer banter line plays
  (`aso.bouaso01-05`, `sks.bousks0N`, `cso.boucso0N`, `mso.boumso0N`; the ace
  bouncer has chapter lines). When it ends: fade out (0.5 s), then
  `Briefing_Entry()`, every bouncer removed, the map's `mainkillbox` turned
  off, `Utility_OpenBriefingDataSets()`, and the briefing's layers read:
  `template_hq-<faction>` (the room), `<faction>_briefing`,
  `ch<chapter>_<faction>_briefing` and `<map>_<faction><n>_briefing`. The
  faction's briefing sound bank (`brief_un`, `brief_sk`, `brief_ch`,
  `brief_ru`), then `Briefing_Init('ignored', 'briefing')`.

### Inside: the briefing (briefing.lua, briefing_utilities.lua)

The HQ is its own scene: the room (`template_hq-<faction>-interior`) with
the boss, the second in command ("starter"), the starter trigger, the exit,
a chair and the faction's props. Its script:

- **Set-up** (`ScriptInit`): the room's atmosphere
  (`Mission_EnableAtmosphere('<faction>_interior')`), ambient light 80, 80,
  80, the HUD off (`Ui_EnableHud(FALSE)`), the music stopped, the mission's
  dateline (`Ui_DisplayDateline('mail.<asset>.dateline')`).
- **The player sits.** With no "aside" scene the player is seated in the
  chair at once (`AutoInteractWithChair`). The chair is a three-stage
  interaction: a sit-down animation, then a seated loop with use-only control
  (`Player_EnableUseOnlyControl`) and a "Stand up" prompt, then a stand-up
  animation. The player is attached to the room (`hp_player_chair`) and the
  **camera plays the room's own animation** (`Camera_ScriptPlayAnimation`,
  e.g. `allieshq_sitting_bosschair_camera`) in `CINEMATIC` mode. The follow
  camera only returns (`Camera_SetMode('MARIO64', blend)`) when the player
  stands up, with control mode 13.
- **What plays**: an aside (if the briefing has one), the greeting (from
  `ch<chapter>_<faction>_greetings`: friendly, neutral or unfriendly by the
  faction's mood toward the player; the allies always friendly), then the
  briefing body: voice lines and the boss's and starter's animations, played
  as a cinematic sequence (`Cinematic_BeginSequence`), the boss under
  cinematic control. Afterwards both look at the player. If the player does
  nothing, the boss nags: 3 times, after 4 s then 8 s.
- **Props**: one per contract has a voiced interaction (vending machine,
  coffee maker, dartboard...: briefing_config.lua); using a prop seats the
  player in its animation with its own camera.
- **The starter**: `starter_trigger` is usable (`actions.briefingstarter`,
  1.5 m) with a ring (`TARGET_TYPE_UNDEFINED`). Using it: `mission_accepted`
  = 1, `PlayerStartLocationName` = `loc_hq-<faction>-respawn` (or
  `loc_playerstart` for the playable intro and ace missions), the starter's
  closing lines, then out.
- **The exit**: usable after 5 s (`actions.briefingexit`, 0.5 m, a ring).
  Using it erases `current_faction` and sets `PlayerStartLocationName` =
  `loc_hq-<faction>-respawn`.
- **Out**: fade out, the atmosphere off, music and voice stopped,
  `Briefing_Deinit()`, the briefing sound bank unloaded. The world loads again
  and global.lua puts the player at `PlayerStartLocationName` (the
  faction's respawn point by the HQ); an accepted contract starts.

### In the engine

- `Briefing_Init` (0x175B10) sets the player up: control mode 13 (move,
  look, use: `Player_EnableControl` is a mode switch at 0xA3F80), the weapon
  put away (0x5CA70), the run permission cleared (+0x817), vtable +0x290.
  `Briefing_Deinit` (0x1758D0) undoes them.
- The follow camera (`MARIO64` / `RS_ACTOR_VIEW`, state at 0x9D840) looks
  from about 4 m behind and 0.8-1.9 m above the player, a distance fixed per
  actor kind. It casts a ray from its focus and tests every body whose
  collision shares a bit with 0x107, but it never comes closer than 0.75 m
  to its focus, and a ray starting inside a box ignores that box. Script
  commands can't change its distance (`Camera_SetZoom` and `SetOrbit` drive
  only the scripted camera).
- The scripted camera: `Camera_DetachFromActor`, `Camera_SetMode('RS_SCRIPT_VIEW')`,
  `Camera_SetPosition(x, y, z)`, `Camera_SetInterestActor(actor)` or
  `Camera_SetInterestPosition`; back with `Camera_SetMode('RS_ACTOR_VIEW')`
  (retail missions: aheart, allies1).

## A new map's interiors

A new map has no briefing scene of its own: its HQ room is a place on the
map, and using the guard fades out and moves the player there (missions.py
interiors_lua, from maps json `"interiors"`).

| Retail | A new map's interior | |
|---|---|---|
| Bouncer: enter, or bribe when hostile | The guard: same prompts, retail's bribe cost and mood | same |
| Bouncer banter line before entering | `"banter"`: true (the faction's retail lines) or cues; then in (0.232) | same |
| Bouncer mood animations within 15 m | `"guard_moods"` (on for bouncer templates): retail's fb_mood_* by attitude, about every 5 s (0.232) | same |
| Player and bouncer invincible while entering | leaders invincible | partly |
| Separate briefing scene, world reloaded after | a room on the map; fade and move, fade and move back | by design |
| `mainkillbox` off while inside | not needed (the room is in the map) | - |
| Control mode 13, weapon away, walking | the same (Foundry_HqMode) | same |
| Seated in a chair, camera on the room's authored shot | **0.234: `"chair"`**: retail's three stages with the faction's HQ clips (sit down; seated with use-only control and "Stand up"; up again, mode 13), seated on coming in; the fixed camera (0.231) frames it | closer |
| Follow camera once standing (rooms built for it) | **0.237:** a camera behind the way the player walks (`"camera"` mode follow, the default), kept inside the floor's corners (`"bounds"`); `"mode": "fixed"` keeps the 0.231 spot | closer |
| An HQ with no work left (retail: the boss's last mission done, the HQ still there) | **0.262:** once every contract offered inside a faction's room on this map is done (not repeatable) or lost, its flag (`"hqs"`) and its guard's ring and "Enter HQ" go; looked at whenever free roam starts on the map (after each contract too). A faction with no contracts inside keeps them | by request (a mod) |
| One greeting, then the briefing | **0.263:** the first visit's `"greeting"`, else the one by mood (`"greetings"`), then the briefing or `"idle"`; one set of lines at a time | same |
| The bouncer can be shot (invincible only through the bribe) | **0.264:** the guard outside can be shot (until 0.264 it was invincible and bullets passed through it); `"invincible": true` in `"guard"` keeps it safe. Leaders inside can't be hurt. **0.545:** the HQ code holds the guard's fire (hostile range 0); `"fights": true` in `"guard"` (or `["sw_mafia20", ...]`, those contracts only) leaves its template's hostile range while such a contract runs (scribble `foundry_active_contract`), so it fights attackers in its compound; logged "hq: <guard> fights during <contract>" | same |
| The vehicle you came in (lost with the world's reload) | **0.267:** `"parking"` {position, heading}: the last vehicle the player drove, if within 80 m of the guard, is put there as they go in (HQs panel: Parking) | by request |
| HUD off | off for the whole visit, as retail's briefing rooms; `"hide_hud": false` keeps it (then off only while the leaders speak). 0.553: by `Cinematic_SignalStart()` / `Cinematic_SignalEnd()`, the signals the HUD hides itself on for a cutscene: the release game's `Ui_EnableHud` does nothing (0x115990 only prints the call stack), so 0.549-0.552 never hid it. Logged "hq mode: HUD hidden on entry (allies) (Cinematic_SignalStart ...)" and "hq mode: HUD back (out of the HQ; Cinematic_SignalEnd)". 0.561: that didn't keep it away in Gaza's HQs; with Foundry Console, `Foundry_HudHide` keeps every HUD widget's hidden flag set ("hq mode: HUD hidden by widget flags ..."), the signal only without it | by default |
| Outside sound | 0.552: ducked while inside (`Audio_SetCinematicDuckQuiet(1)`, as retail's intro cinematic under its own ambience; back on leaving), and sounds the scripts played that are still on (`Audio_PlaySound`: a call to prayer) stopped; logged "hq mode: outside sound ducked ..., room ambience <cue>; stopped <cues>". Give the room an indoor `"ambience"`: retail's are `ambient.hq_un`, `hq_china`, `hq_mafia`, `hq_sk` (and `_war` versions) | always |
| Room atmosphere, ambient light 80 | **0.459:** `"atmosphere"`: a preset turned on inside and off on leaving (Mission_EnableAtmosphere, as retail); its AmbientRGB lights the room (retail's 80 80 80) | same |
| Music stopped, room ambience cue | music stopped; `"ambience"` cue (Briefing_SetAmbientSoundCue), off on leaving (0.232) | same |
| Dateline shown | none: shown in a room on the map (0.232) it stayed on screen, as retail's is the briefing scene's and cleared by the world's reload (0.236) | by design |
| Greeting by faction mood (friendly, neutral, unfriendly) | `"greeting"` on the first visit, then `"greetings"` by mood every visit (0.232) | same |
| Briefing as a cinematic sequence (VO, boss and starter animations) | subtitled lines with optional voice, held for the cue's length; **0.459:** a line's `"actor"` and `"anim"`/`"anims"`: the camera on the speaker, their clip, the others looking at them | closer |
| Boss nags (3 times) | `"nags"`: one line each, after 4 s then every 8 s, until accepted or left (0.232) | same |
| Voiced prop interactions | none | gap |
| Starter: ring, 1.5 m, `mission_accepted`, `PlayerStartLocationName` | ring and accept prompt; `loc_hq-<faction>-respawn` when the map has that faction's `"hq_respawn"` (0.232) | same |
| Exit after 5 s, ring, 0.5 m | an exit point gets retail's invisible usable cube (`template_hq-allies-useable`) with a gold ring: step in and use it (0.237) | same |
| Out: back at `loc_hq-<faction>-respawn` | back where the player stood by the guard | differs |

### The camera (0.231)

The complaint was a wall between the camera and the player inside. Retail
never shows the follow camera while you're being briefed: you sit, and the
camera plays a shot authored with the room. A room on the map gets the
follow camera, which is pushed past the walls in tight spots (above). The
interior now takes a camera spot (`"camera": {"position": [x, y, z]}`; the
editor's HQs panel sets it, 1.8 m above the view's centre) and uses
retail's scripted camera from there for the whole visit: on the boss while
lines play, on the player otherwise; leaving or taking the contract gives
the follow camera back. Without a spot it stands 1.2 m behind and 1.8 m
above the room spot. Put it high in a corner, clear of the walls.

### Still different

- The chair's camera: retail plays a camera animation authored with its
  room (`allieshq_sitting_bosschair_camera`, relative to the briefing scene);
  a room on a map keeps its fixed camera. The chair itself doesn't animate
  (retail's allies chair has clips of its own, made for its model).
- Props with voiced interactions.
- The way out puts the player back by the guard, not at the respawn point
  (the world doesn't reload).

### The chair (0.234)

An interior's `"chair"`: `{"object": <the placed chair>, "position": [x, y, z],
"heading": <deg>, "style"?: allies | china | mafia | sk, "auto"?: true}`.

- The position is where the player's feet go, facing the way they sit.
  Retail puts the player on the briefing scene's `hp_player_chair` hardpoint
  instead.
- The chair object is made usable as retail's chairs are (`objectType`
  building, `isusable` TRUE; 0.236): a static prop never shows a use
  prompt. Without the object, the player isn't seated.
- On coming in, the player is put there and sits. With `"auto": false`,
  "Sit down" goes on the chair instead.
- Seated, only "use" works, and the chair says "Stand up". Standing puts
  "Sit down" back on the chair.
- Leaving the room or taking the contract while seated stands the player up
  at once.
- The clips are the style's retail ones (the interior's faction unless
  set). The build adds them to the map's load list under `[animation]`, as
  `<faction>_briefing` lists them.

All of these are set in the editor's HQs panel (an interior's Chair, Lines,
Atmosphere and The guard sections).

### Staged lines, poses and the room's light (0.459)

A line (greeting, greetings, nags, idle, and a contract's briefing inside)
can say who speaks and how:

```json
{"speaker": "Colonel", "text": "Sit down.", "sound": "par.S01BRIEF",
 "actor": "idf_colonel", "anims": ["sw_allies01_body01_boss", "sw_allies01_body02_boss"]}
```

- `"sound"`: the line holds for the cue's length (Audio_PlayVoiceoverCB
  gives it, as retail's banter reads it); `"seconds"` overrides that.
- `"actor"`: the camera turns to them (the fixed camera's spot); the room's
  other leaders look at them (Actor_LookAtActor), then back at the player
  when the next line starts.
- `"anim"` (one clip) or `"anims"` (taken in turn, line by line) plays on
  the actor (RS_AFLG_NOHEAD, as retail's briefing). The build adds the clips
  to the map's load list.

### Lines by contract (0.623)

`"stages"`: other lines once a contract is done:

```json
"stages": [
 {"after": "sw_allies21", "greetings": {"friendly": ["..."]}, "idle": ["..."], "nags": ["..."]},
 {"after": "sw_allies23", "idle": ["..."]}
]
```

In story order. Each stage whose contract is done replaces what it names (a
mood's greeting, the idle lines, the nags); the rest stays as it was. The
first visit's `"greeting"` and `"deck_greetings"` are the interior's own. The
lines take the same keys as other lines. The editor keeps `"stages"` but only
edits it as JSON.

### A greeting that remarks on the Deck (0.469)

`"deck_greetings"`: lines for a verified Deck card, played once instead of
the mood greeting on the first visit after the card is verified (killed or
captured):

```json
"deck_greetings": [
 {"card": "clubs:K", "lines": [{"speaker": "Colonel", "text": "You got Sabbah.", "actor": "idf_colonel"}]},
 {"card": "hearts:7", "lines": ["Good work on the seven."]}
]
```

The first in the list whose card is verified and not yet remarked on plays;
the next visit can take the next one. The card's state is the PDA's on this
map (its own deck's, if it has one). A card is `<suit>:<rank>` (2 to 10, J,
Q, K, A). The lines take the same keys as other lines. The first visit's
`"greeting"` still comes first. Remarked cards are kept per save
(`foundry_hq_deck_<faction>_<card>`).

A clip moves joints by name, so it only plays on a character whose skeleton
has them. `python -m mercfoundry briefing-clips DATAxbox --model <model>`
lists every briefing layer's clips by skeleton and says which fit the given
models. Retail's talking clips are on 33 to 36-joint skeletons (the
leaders'); a 25-joint civilian (nk_hum_civilian02) fits only the idles and
fidgets.

`"atmosphere"`: a preset (the map's sky presets, as `allies_interior`)
turned on while the player is inside and off on leaving. Its AmbientRGB is
the room's light: retail's rooms use 80 80 80. (Renderer_SetAmbientLight
has no way back to the world's light, so it isn't used.)

`"poses"`: `{"<actor>": "<looping clip>"}`: people held in a clip while the
player is inside (seated at a table: retail's couch and chair idles, such as
`all_rmafia_terrorist_ehuman_mgsoldier_couch_idle`), stopped on leaving. A
posed speaker with an `"anim"` goes back to the pose at the next line. Put
the actor where the clip's seat is (the clip doesn't move them).

All three are in the editor's HQs panel (Atmosphere, Poses) and the lines'
JSON.