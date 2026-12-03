# Can all of a total-conversion mod be made in the editor? (2026-12-02, toolkit 0.432)

This is an audit of a big total-conversion mod's files (a big new map) against what the Foundry editor can create and
change. A subagent read the mod, its git history and the editor's code; spot checks confirmed it.

## The short answer

No. The mod was made almost entirely by Python generators, not the editor:
- 260 of the mod's 282 commits change `tools/*.py`. That folder holds 74 generators, chained by
  `tools/after_gis.py` after `mercfoundry gis build`.
- `mod.json` "generated" marks as tool-written:
  - every mission and the mymod_* / sw_* encounters;
  - the mymod_* scripts;
  - `terrain/newmap.decals.json` and the heights;
  - the mymod_* models and textures, `gis/newmap*.json` and the deck portraits;
  - maps/newmap.json's hqs, interiors, medevac and template overrides.

## Fixed in 0.432

- Saving a mission from the Missions pane dropped every objective, order, wave, radio and fail key not on a fixed
  list, and rewrote the mail subject. Now every key is kept. All 22 of the mod's missions round-trip with nothing lost.
- The Missions pane has these now:
  - objective types **board** and **morale**;
  - lost, on_foot / foot_text, deliver_text and label;
  - orders follow / board / exit / strike, with targets, target, target_squad, faction, vehicle, seat, speed, oneway
    and spacing;
  - a wave's objects.
- The pane lists missions without waiting for the map's ground.

## Fixed in 0.433

- Missions pane: mail subject and sender, closes_after, requires_intel, deck_mail, delete_mails, remove; a placed giver briefing in an HQ interior; the giver's map; briefing speakers kept.
- Map pane: the pilot back's and travel pilots' prompt and question, the scripts list, tunnels.

## Fixed in 0.434

- A Map rules pane: relations, own_moods, any_captive, collateral_fines, detail, ambience, ambience_default, ambience_add, template_overrides, templates, shop, shop_url.

## Fixed in 0.435

- A Side contracts pane: challenges/*.json, every type and field.

## Fixed in 0.436

- Layer options (Map pane), squad size and member properties (encounters), the Deck's act, unlock mail and card intel.

## Fixed in 0.437

- Model settings (mesh collision, nocoll, joints, centre line, locked, textures) and re-skins; traffic zones (weights, urgency, civilians, air zones); a Scripts pane with a check, and tools/*.py run from the editor.

## Still missing, in priority order

1. ~~Mission top-level fields~~ (0.433).
2. **Map settings** (mapset.js): size / like / edge for a new map (prompts, scripts and tunnels: 0.433).
3. ~~Map rules~~ (0.434: the Map rules pane). Was:
   - relations, own_moods, any_captive, collateral_fines, detail;
   - ambience, ambience_default, ambience_add;
   - template_overrides.
4. ~~Template copies~~ (0.434, Map rules). maps "templates" [{template, as, set}], 131 in the mod. Written by make_look.py today.
5. ~~Shop~~ (0.434, Map rules). shop {open, mood, items[...]} and shop_url. Written by make_shop.py.
6. ~~Challenges pane~~ (0.435: Side contracts). Was: challenges/*.json, 38 in the mod (destroy, race, deliver, homerun, taxi). Written by
   make_challenges.py.
7. ~~Layer options~~ (0.436). Was:
   - in mapset.js: after, until, loads, copy_loads, unnamed, note;
   - in encounters.js: squad size and member set.
8. ~~Deck extras~~ (0.436; look / model / textures / landmark / contract / offset / at are the mod's tools' inputs, not read by the build: kept). Was:
   - faction, after, until, unlock_mail, note;
   - per card: where, look, model, textures, intel, landmark, contract, offset, at, portrait.
9. ~~Model specs~~ (0.437; new animation tables and clip import still to do). Was:
   - collision "mesh", nocoll[], copy + textures re-skins, joints, centre_line;
   - new animation tables (animtables/*.new.json) and clip import.
10. ~~Ground~~ (0.442: Edit roads and Ground settings in the Terrain pane; tidy and unsquared are the mod's tools'
    inputs, kept as they are). Was:
    - height painting over a heights.png map (the save refused);
    - selecting, editing and deleting existing roads (tidy, unsquared, ribbons, junctions_at, mesh);
    - layers.json max_patch_layers and keep_patch_layers;
    - surfaces.json.
11. ~~Traffic~~ (0.437). Was: spawn weights, urgency, civ_density, air zones (drones, helicopters).
12. ~~Scripts and bulk generation~~ (0.437: the Scripts pane and its Tools). Was:
    - the 7 generated Lua scripts (events, pager, moto, life, extraction, drones, border);
    - about 40 after_gis generators (ruins, camps, peds, bases, events, ambience, radar, roads).

    The smallest editor answer is a Scripts pane (edit scripts/*.lua, checked by luacheck) plus a "Run generator"
    section that runs `gis build` and named tools. Rebuilding each generator as its own pane is far larger.

Procedural models, textures and sounds can stay external: the editor already imports them (models/new, texture
upload, sound save).
