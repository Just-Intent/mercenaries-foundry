# Retail contract mechanics and toolkit support

Toolkit 0.431, 2026-12-02. This is an inventory of the 46 retail faction contracts' scripts: allies, china,
mafia and sk, both maps.

Each mechanic is marked by whether a contract JSON can express it:
- **yes:** it can, with the option named.
- **partial:** it can in part; the row says what's missing.
- **no:** it can't yet.

A hand-written `scripts/<id>.lua` can still call any retail function.

"Moment" means the `when`/`reveal` values: `start`, `starts:N`, `done:N`, `zone:`, `dead:`, `near:`, plus
`delay`. Rows marked "unsure" are unsettled; trying them in a build will settle them.

| mission | mechanic (retail functions) | toolkit |
|---|---|---|
| sw_allies2 "First Sortie" | Fly a provided UH-60: an "enter the heli" objective; losing it fails (mission_ObjectiveAction copter, Event_AiInNamedVehicle) | partial (unsure): `dies` on the heli; a player-boards objective isn't documented |
| sw_allies2 | AI door gunners board the player's heli (Ai_CommandDefault 'Operate' gunner) | yes: `board` order, `"seat": "gunner"` |
| sw_allies2 | Pick up 4 soldiers by heli and drop them at an LZ; one dead or subdued fails (mission_ObjectiveDeliver) | partial: `escort` + `dies`; subdued isn't a fail |
| sw_allies3 "Out of the Woodwork" | Tunnels are troop spawners on alert until destroyed (Building_SpawnerSetAlertState) | no |
| sw_allies3 | Jeep ambushes on entering trigger zones | yes: `zone:` + `close`/`attack` |
| sw_allies3 | Traffic routes off for the contract (Traffic_SetPathEnabled) | no |
| sw_allies5 "Embedded" | Journalist escorted to 6 towns in turn, each leg on its own clock | yes: `escort` chain + `timer` fails with `from`/`until` |
| sw_allies5 | Bonus pays $ per second left on each leg (fBonusFee) | no (`fast` is a flat bonus) |
| sw_allies5 | Journalist boards the player's current vehicle; films 5 s at each stop | partial: `follow` yes; no "board the player's vehicle" |
| sw_allies5 | Straying too far from the journalist fails (Event_ActorToActorProximity) | no |
| sw_allies5 | Set pieces at each stop: helis land, trucks leave, firefight (Mission_Spawn, 'Land', PathMove) | partial: `waves` + `path`; no Land |
| sw_allies5 | Jeep ambushes when within 175 m | yes: `near:` + `attack` |
| sw_allies6 "Downed Bird in Enemy Nest" | Find the crash by proximity or by looking at it (Event_ActorInFocus) | partial: `goto`; look-at no |
| sw_allies6 | Rescue survivors before NK arrive; they follow to HQ; hostility fails (mission_ObjectiveDeliver, Event_ActorIsHostileToward) | yes: `escort` + `timer` + `hostile` (no icon bar) |
| sw_allies6 | Bonus offered by a mid-mission mail (Mail_Post) | partial: bonus `reveal` at a moment; no mid-mission mail |
| sw_allies6 | Scripted retreat: NK helis chase, a bridge is blown, APC drop (APCDrop_Create) | partial: waves / `attack` / `strike`; no landing drop |
| sw_allies7 "Silence Is Golden" | Allied post with a health bar, scripted damage while the player is far (Ui_ObjectiveTrayPrint '[bar]', Actor_SetHitPoints) | partial: `defend` on a clock; no health bar or scripted damage |
| sw_allies7 | Tank battalions respawn from tunnels until each tunnel dies (Building_SpawnerEnable, Event_SquadStatus) | no |
| sw_allies7 | "Line breached" when enemy tanks cross boundaries | partial: `morale` "zone" breaches (0.431); no general enemy-in-zone moment |
| nw_allies1 "Inspect and Verify" | Escort 4 inspectors to 3 sites in any order, then HQ | yes: `escort` + `together` |
| nw_allies1 | Progress bar fills while inspectors stand at their posts (DisplayProgressBar) | partial: `defend`/`hold` clocks only |
| nw_allies2 "Humanitarian Efforts" | Take the vaccine from a medic to the MASH doctor; either killed fails | yes: `use` + `dies` |
| nw_allies2 | Civilian casualty counter; too many fails (Event_OdfHitPointsLessThan) | partial: kind counting only in `kill`, not as a limit |
| nw_allies3 "Reactor Retrieval" | Stealth rescue: alarm, detection, a found body or the clock make guards execute hostages | partial: `alarm`/`spotted`/`timer` only fail; no "alerted" moment |
| nw_allies3 | Bait vehicle drives a path and unloads at the end (Event_AiCommandStatus) | partial: `path` + `exit` by delay; no path-end moment |
| nw_allies5 "Reactor Recon" | Recon, then answer a distress call against a clock | yes: `goto` + `timer` |
| nw_allies5 | Defend stranded soldiers while clearing a roadblock; convoy leaves after | yes: `defend` + `destroy` `together`; `path` at `done:N` |
| nw_allies6 "15 Minutes of Fame" | Extract 3 targets by helicopter | yes: `subdue` `"extract": true` |
| nw_allies6 | The press must film an extraction (Event_PlayerIsBeingFilmed) | no |
| nw_allies7 "Hitting Too Close to Home" | Endless random NK insertions; helis land and unload | partial: waves load once; no landing |
| nw_allies7 | Each spotter has a countdown; if he lives, artillery hits a building (Mission_SpawnAirstrike) | no |
| nw_allies7 | Buildings as a % bar; 0 fails | partial: `defend` `need`; no bar |
| sw_china1 "Pest Control" | Artillery tutorial: waits for the player to equip it (Utility_MessageBox) | no |
| sw_china1 | Barracks spawners; destroying them is a bonus added by mail | partial: bonus `reveal`; spawners and mail no |
| sw_china2 "No One Will Ever Know" | Bonus "evade detection" lost when spotted | partial: `spotted` fails the contract, can't lose only a bonus |
| sw_china2 | Contact appears after; report to him; killing or subduing him fails | yes: wave + `use` + `dies` (subdue no) |
| sw_china3 "Under New Management" | Nampo traffic refilled with armour (Traffic_AddZoneSpawner, SetZoneDensity) | no |
| sw_china3 | Clear LZs; backup and pickups respawn | partial: waves once |
| sw_china3 | Verify the Queen; fails if she falls in the water | partial: `verify`; water fail no |
| sw_china4 "Escort Service" | Officer runs off when the player nears, then is escorted | yes: `near:` + `path` + `escort` |
| sw_china4 | Route-dependent ambushes; cancelled if the player flies | partial: `zone:` waves; no either/or or vehicle check |
| sw_china5 "Persuasion" | Scripted battle on a countdown; killing the heli skips ahead | partial: delayed radio/waves/orders; no skip-ahead |
| sw_china5 | Cruise-missile strikes on the village (Mission_SpawnAirstrike) | partial: `strike` on named targets; no aircraft |
| sw_china5 | SK APC drops (APCDrop_Create) | partial: `path` + `exit` |
| sw_china5 | Dead defenders respawn behind the player | no |
| sw_china5 | China and SK hostile for the battle (Faction_SetRelation) | partial: map-wide `relations` only |
| sw_china5 | "Get back to the village" warnings; officers subdued fail | partial: `leave` fail; `morale` "leave_text" warns (0.431) |
| sw_china6 "Knock Knock" | Gate, artillery, then the King flees by vehicle | yes: `destroy` → `verify` + `escapes` + `path` |
| sw_china6 | Weapon pickups spawn as the player nears | partial (unsure): waves are squads |
| nw_china1 "Manipulate the Data" | Use a computer and stay within 5 m until it's done | yes: `use` + `hold` |
| nw_china1 | Spotted after: alarms on, barracks spawn elites (Building_AlarmSetAlarmActive) | no |
| nw_china2 "Exit Strategy" | Armour attacks along paths on zone entry; Comanches spawn | yes: `zone:` + `path`/`attack`, waves |
| nw_china3 "Chain Reaction" | Battle progress by vehicle kinds destroyed, then verify | yes: `kill` (`kinds`, `need`) → `verify` |
| nw_china3 | Battle traffic zones fed with armour | no |
| nw_china4 "An Eye for an Eye" | Protect artillery and AA against ground, then air, waves | yes: `defend` + `waves` |
| nw_china4 | Stray too far and a smart bomb destroys what you protect | no |
| nw_china4 | Spawn routes change when bridges are destroyed | no (`dead:` takes squads) |
| nw_china5 "Chokepoint" | GPS jammer while it's awake (Mission_EnableGlobalGpsJammer) | no |
| nw_china5 | Alarms scramble helicopters | partial: `alarm` only fails |
| nw_china5 | Destroy cargo planes and a freighter | yes: `destroy` |
| nw_china6 "Two Degrees of Separation" | Talk to the leader; subduing him fails | partial: `use` + `dies` |
| nw_china6 | Ambush triggers armed only after the talk (Boundary_Enable) | partial: `zone:` moments are live from the start |
| nw_china6 | Queen with tank and APC escort, verify | yes: wave + `verify` |
| sw_mafia1 "Foothold" | Steal a transport and deliver it, or sell it (Event_OdfSold) | partial: `deliver`; selling no |
| sw_mafia1 | Opens the Mafia shop (Shop_SetShopLocked) | partial: `unlocks`; opening the shop no |
| sw_mafia2 "Gimme My Money" | Fly a Littlebird, winch a crate to the warehouse | partial (unsure): `deliver` for the copter; winched crate unsure |
| sw_mafia3 "Bait and Switch" | Thugs hijack a FROG truck, then deliver or sell it | partial: `board` orders + `deliver`; no sell |
| sw_mafia4 "Playing the Odds" | Drive the SK morale bar to zero, points by kind | partial: `morale` (0.431) fails at empty; this one completes at empty and scores by kind |
| sw_mafia4 | Bribe bonus: pay $50,000 for support and an unlock | partial: bonus `use`; no payment, no conditional unlock |
| sw_mafia4 | Reinforcements spawned far off on a road path; copter drops | no |
| sw_mafia5 "Omertá" | Detection by guards or press makes a target panic and flee | no |
| sw_mafia5 | Each target escapes by car or heli | partial: `escapes` + `path`; not triggered by panic |
| sw_mafia5 | Picking up planted weapons tips off the target | no |
| sw_mafia6 "It's Who You Know" | Journalist calls directions at boundaries; abandoning him fails | partial: radio at `zone:`, `escort`; no distance fail |
| sw_mafia6 | The Queen flees across a bridge; destroying it reroutes her | partial: `path` + `escapes`; no reroute |
| sw_mafia6 | Scripted massacre; bonus: kill the "journalist" | yes: `attack` `target_squad` (0.430); bonus `destroy` |
| nw_mafia1 "In the Neighborhood" | Each hideout destroyed costs SK mood at once | partial: `mood` only at completion |
| nw_mafia1 | Stealing the tank starts a clock; at zero, jets destroy it (Mission_SpawnAirplaneFlyby) | no |
| nw_mafia1 | A soldier runs to the alarm; the alarm sends Humvees | partial: `alarm` only fails |
| nw_mafia2 "106 Miles to Sinuiju" | Contract value ticks down; time added per pickup; empty fails | no |
| nw_mafia2 | Collect contraband from 5 contacts | yes: `use` |
| nw_mafia2 | Roadblock jeeps turn hostile and chase | partial: `near:` + `attack`/`follow`; no hostile moment |
| nw_mafia3 "Raw Materials" | King invincible until he reaches his jeep, then flees | partial: `escapes` + `path`; no invincible window |
| nw_mafia4 "Internal Affairs" | Escort Josef with a health bar; leaving him fails | partial: `escort` + `dies`; no bar or distance fail |
| nw_mafia4 | Ambush with helicopter troop drops and an APC | partial: orders + waves; no landing |
| nw_mafia5 "Housekeeping" | Identify renegades by aiming at them; they flee by convoy (Event_ActorInFocus) | partial: `escapes` + `path`; identify no |
| nw_mafia5 | Bonus: kill no loyal Mafia soldiers | partial: `dies` fails the contract, not only the bonus |
| nw_mafia6 "Loose Ends" | Defend HQ from bombers; HQ health bar | partial: as sw_allies7 |
| sw_sk1 "Stem the Tide" (Defend Kaesong) | SK morale meter | yes: `morale` (0.431) |
| sw_sk1 | Defence moves to the next position; NK APC drops; SK cavalry must survive | partial: chained `morale` objectives + waves + `dies`; no landing drop |
| sw_sk2 "A Proper Function of Government" | Disguise / gate / trespass tutorials | no |
| sw_sk2 | When spotted, a soldier runs to the nearest alarm | no |
| sw_sk2 | Search a marked spot, bring the agent to safety | yes: `goto` + `escort` |
| sw_sk3 "A Farewell to Kings" | A heli flies in; the King boards and escapes | partial: `path`/`board` by delay + `escapes`; no arrived/boarded moments |
| sw_sk4 "A Hot Time in Nampo" | Destroy any N fuel trucks by kind | partial: `kill`; extras no |
| sw_sk4 | Bonus is payout × seconds left; at expiry helis and tanks launch | partial: `fast` is flat; delayed waves |
| sw_sk5 "First Principles" | Intercept a truck carrying the pilot before its route ends | partial: `board` + `path` + `escapes` |
| sw_sk5 | Mid-mission mail updates the target | partial: no mid-mission mail |
| sw_sk6 "Master of None" | Casualty counter rises while artillery lives; the limit fails | no |
| nw_sk1 "Repo Man" | Reach the trading post within 5 minutes | yes: `goto` + `timer` |
| nw_sk1 | Destroy OR recover the KIFV | no (no alternative outcomes) |
| nw_sk2 "Clear Channel" | Clear roadblocks and tents; each tent's spawner stops with it | partial: `destroy`; spawners no |
| nw_sk3 "The Acid Queen" | SAM bonus by mail after 60 s; $50,000 per SAM at once | partial: bonus `reveal` with delay; paid at completion |
| nw_sk4 "In and Out" | Mole disguised as Chinese, faction re-set each time he wakes | partial: order `"faction"` applies once |
| nw_sk4 | Bring the mole through ambushes | yes: `escort` + waves |
| nw_sk5 "BOOM!" | GPS jammed near the jammer building | no |
| nw_sk6 "Titular Regius" | Examine 3 sites; the King is revealed once his elite squad dies | partial: `goto` `together` + `dead:`; no random site |
| nw_sk6 | Protect the silo; verify the King | yes: `defend` + `verify` |

## Recurring gaps, most valuable first

1. **Troop-spawning buildings**, switched by alarms or set to a template (Building_SpawnerEnable / SetAlertState /
   SetSpawnType / Reset): sw_allies3, sw_allies7, sw_china1, nw_china1, nw_sk1, nw_sk2, nw_mafia1, sw_sk6.
2. **Repeating waves** until something is destroyed (Event_SquadStatus, Mission_Spawn loops): sw_allies7,
   nw_allies7, sw_china5, sw_mafia6.
3. **A protected target with a health bar and scripted damage** (Ui_ObjectiveTrayPrint '[bar]',
   Actor_Get/SetHitPoints): sw_allies7, nw_mafia4, nw_mafia6, nw_allies7.
4. **Too far from the escortee** as a warning or fail (Event_ActorToActorProximity): sw_allies5, sw_china4,
   sw_mafia6, nw_mafia4, nw_china4.
5. **Alarm or detection as a moment, not only a fail** (Event_AlarmUsed, Actor_IsDetectedByFaction; a soldier
   running to the alarm): nw_allies3, nw_china1/5, nw_mafia1/3, nw_sk1, sw_sk2, sw_sk6, sw_mafia5.
6. **Landing troop drops and a path-end moment** (APCDrop_Create, 'Land', Event_AiCommandStatus): sw_allies6,
   sw_china5, sw_sk1/3, nw_allies7, nw_mafia4, sw_mafia4.
7. **Airstrikes and flybys at a location** (Mission_SpawnAirstrike template_sam_artillery / cruisemissile /
   smartbomb, Mission_SpawnAirplaneFlyby): sw_china5, nw_china4, nw_allies7, nw_mafia1.
8. **Traffic control during a contract** (Traffic_SetZoneEnabled, AddZoneSpawner, SetZoneDensity, SetPathEnabled):
   about 25 of the 46.
9. **Money mechanics:**
   - pay scaled by seconds left, or a value that ticks down: sw_allies5, sw_sk4, nw_mafia2;
   - payments in mid-contract: sw_mafia4, nw_sk3;
   - selling a vehicle to complete (Event_OdfSold): sw_mafia1/3, nw_mafia1/2.
10. **Look-at identification and being filmed by the press** (Event_ActorInFocus, Event_PlayerIsBeingFilmed):
    sw_allies6, sw_mafia3/5, nw_mafia5, nw_allies6. This fits a mod's press faction.

0.438 covers the ten (docs/ENCOUNTERS.md, "World events, world moments and more objectives"): 1 `spawner`
actions and `"alarm:"` moments; 2 a repeating `spawn` with `"until"`; 3 defend's `"bar"` and the `damage` action;
4 escort's `"too_far"`; 5 the `alarm` / `"detected:"` moments and the `alarm` action; 6 the `drop` action and
`"arrived:"`; 7 `airstrike` and `flyby`; 8 `traffic`; 9 fast's `"scaled"`, `pay`, the `sell` objective and
`"sold:"`; 10 the `identify` objective, `"seen:"` and `"filmed"`. Played through by the contract tester, not yet in
game.

0.439 adds the two smaller ones: the `mail` and `popup` world events.

0.440 adds: a fail condition that loses only a bonus, casualty limits, either/or objectives, skip ahead (`complete`), a bonus lost at a moment, relations for the contract, mood at once, invincible windows, zones armed later, the GPS jammer, the shop opened, time added, and the destroyed / hostile / boarded / entered moments. Still not covered: one of several sites picked at random, a progress bar filled while people hold their posts, and morale that completes at empty scored by kind (sw_mafia4).

Smaller gaps: mid-mission mails (Mail_Post) and tutorial popups (Utility_MessageBox). A radio text line is the nearest
substitute today.

## Damage: armour types against damage types

Read 2026-12-15 (0.580) from retail's `rs.ini`, section `[damage]`: `DamageTableValue <ARMOR_TYPE> <DAMAGE_TYPE> <multiplier>`. Damage is the ammo's `DirectDamage` (fading past `DamageFadeDistance`, never under `DirectDamageMinimum`) or `SplashDamage` within `SplashRadius`, times the target's row. An object's armour is its `armorType` property (spelt ArmorType, armorType or armortype in retail: keys are case-insensitive). Not run in game.

| Armour | BULLET | BIGBULLET | SNIPER | EXPLOSION | ROCKET | MISSILE | BIGMISSILE | C4 | BUNKERBUSTER |
|---|---|---|---|---|---|---|---|---|---|
| HERO, RADIATION (player, elites) | 0.15 | 0.2 | 2.0 | 0.7 | 0.7 | 0.8 | 1.0 | | 1.0 |
| DEFAULT (humans) | 0.65 | 1.2 | 2.0 | | | | | | |
| VEHICLE (cars, jeeps) | 0.2 | 0.4 | 0.4 | 0.8 | 1.0 | 1.0 | 1.0 | | 1.0 |
| LIGHT (armoured cars, helicopters) | 0.05 | 0.2 | 0.2 | 0.5 | 0.5 | 1.0 | 1.0 | | 1.0 |
| MEDIUM (tracked APCs) | 0 | 0 | 0 | 0.3 | 0.75 | 1.0 | 1.0 | | 1.0 |
| HEAVY (tanks) | 0 | 0 | 0 | 0.1 | 0.72 | 1.0 | 1.0 | | 1.0 |
| ABRAMS | 0 | 0 | 0 | 0.1 | 0.2 | 0.2 | 0.7 | | 1.0 |
| BUILDING ("ignores bullets") | 0 | 0 | 0 | 0.1 | 0.5 | 0.5 | 1.0 | 1.0 | 2.2 |
| BUNKER | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1.0 |
| PROP ("Cam wants props to be indestructable") | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| CRATE | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 |
| EXPLOSIVE | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 | | 1.0 |

(Blank: no row; what the game uses then isn't known. PHYSICAL_COLLISION, TANK_CRUSHING and RADIATION rows left out.) Some ammo: AK-47 28 (BULLET), M4 22, LMG 25, HMG 33 (BIGBULLET), minigun 30 (BIGBULLET), frag grenade 250 splash over 12 m (EXPLOSION), C4 1200 splash over 8 m (EXPLOSION_C4), RPG 200 + 250 splash (ROCKET), tank shells 250-330 + 250 splash (MISSILE). So a building (house02: 1000 hit points) shrugs off gunfire and grenades; one that gunfire should break (Gaza's Crossroads mortars) gets `"armorType": "ARMOR_TYPE_CRATE"` and a few hundred hit points in its `set`, and bullets need collision bit 2 on its shape.
