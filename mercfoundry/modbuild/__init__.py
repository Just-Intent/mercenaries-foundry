"""Build an install-ready mod from a folder of readable edits.

Project layout (every part optional):

    mod.json              {"name": ..., "description": ...}
    text/*.json           {"dotted.key": "new text", ...}; unknown keys are added
    scripts/<name>.lua    replaces the script <name>, or adds it if it's new
    objects/*.json        object rules, a rule or a list of rules. Match on
                          "name" (the object's name; "template" also works)
                          and/or "model", and/or "near" [x, y, z] (within
                          "radius" metres, default 0.5), optionally within
                          one "layer".
                          Actions: "set" {property: value} (new properties
                          are appended), "move" [dx, dy, dz], "position"
                          [x, y, z] (metres), "turn" degrees about the
                          vertical axis, and "copy": true with "as": a new
                          name, to place a duplicate (other actions then
                          apply to the copy).
    encounters/<layer>.json  a new world layer: objects copied from existing
                          ones, encounters, point sets and squads (see
                          docs/ENCOUNTERS.md); load it from a script
    missions/<map>_<faction><n>.json  a new contract: added to the
                          faction's arc, its script listed in the map, a
                          mission.ini section (supply the script and layer)
    textures/<name>.png   replaces the texture <name>, or adds it if it's new
    loading/<map>/<name>.png  a loading picture of that map's own (512x512)
    models/<name>.obj|.glb|.gltf  an edited export from the `model` command
    models/<name>.collision.json  {"shapes": {"0": 7}}: sets collision
                          shape flags (see docs/formats/dsk.md)
    models/<name>.new.json   {"base": <game model>} with models/<name>.glb: a
                          new model on the base's skeleton; "collision": "base"
                          keeps the base's own collision (an aircraft's tuned
                          boxes) instead of a box fitted to each new piece, and
                          "mesh" the pieces' own triangles (rocks, rubble),
                          simplified to 400 at most as retail's
                          ("mesh_triangles": n changes that), leaving out
                          the pieces "nocoll" names;
                          "joints": {<joint>: [x, y, z]} moves joints (from
                          their parent; pieces bound to them follow): a
                          vehicle's seat, dock points and wheels;
                          "nocoll": ["rooftop*", "net"] gives those pieces
                          no collision box (as "nocoll" in a piece's name);
                          "locked": true also puts it in locked.dsk
                          (always loaded), where retail keeps its vehicles,
                          and gives it a KeepVehicle line in vehicles.ini, so
                          its collision stays loaded (a vehicle without it can
                          get one box of its bounds);
                          "centre_line": true on a wheel model draws the
                          wheels of vehicles using it at x 0 (a motorbike)
    animations/*.glb|.gltf   clips replace the game animations with the same
                          names (export them with `model --glb --anim`)
    animations/new.json   {"new clip": "template clip"}: clips with these
                          names are added as new animations, built on the
                          template's skeleton and loaded wherever it is
    terrain/<name>.heights.png  replaces a terrain's heights (from the
                          `terrain` command; keep the .heights.json beside it);
                          <name>.heights.changes.json (the editor's samples)
                          is applied after it
    terrain/<name>.layerNN.*.png  repaints ground layer NN (from `terrain`);
                          <name>.layers.json changes or adds layer textures;
                          <name>.decals.json replaces decals or lays roads
    animtables/<name>.json   replaces a character's animation table (from
                          the `animtable` command): point handles at clips
    animtables/<name>.new.json  a new table: {"base": <game table>,
                          "fallback": <table>, "add": {<table>: [handles]}}
                          (loads wherever the base does)
    layout/<layer>.<kind>.json  replaces a layer's path, lineregion, region
                          or encounter data (from `layout` or `extract
                          --decode`); layout/<layer>.list.txt replaces its
                          asset load list

`build` writes only the archives that change into the output folder, which
can be dropped into Mercenaries Recompiled's mods/ folder as is.
"""

# The build is split by area into the modules beside this one; every
# name stays importable from here (modbuild.build, modbuild._risk...).

import copy
import json
import math
import re
import struct
from dataclasses import dataclass, field
from pathlib import Path

from .. import dsk, model, model_import, png, registry, script, texture, ucfb, world
from ..hashing import name_hash

from ._base import (
    _Data,
    _risk,
    _version,
    ARCHIVES,
    check_requires,
    EXAMPLE_README,
    MAX_LAYER_NAMES,
    new_project,
    project_name,
    REGISTRY,
    Result,
    SCRIPT,
    WORLD,
)

from .text import (
    _apply_deck,
    _apply_text,
    _map_strings,
    _set_strings,
    _write_like_lists,
    _write_map_cues,
    _write_map_templates,
    map_voice_pairs,
    _write_map_text,
    _write_shops,
    MAP_TEXT_PREFIX,
    SHOP_URL_MAX,
)

from .scripts import (
    _apply_scripts,
    _check_lua,
    _check_new_scripts,
    retail_lua_names,
)

from .objects import (
    _after_mission,
    _also_locked,
    _apply_objects,
    _apply_rule,
    _COPIES,
    _doc,
    _load_models,
    _map_doc,
    _material_warnings,
    _move_player_start,
    _rules,
    _seated_allies_chair,
    _to_marker,
    _turn,
    _write_locked,
    ACTIONS,
    check_spawn_points,
    LIKE_KEYS,
    map_copies,
    MATERIALS,
    model_word_follows,
    use_copies,
)

from .layers import (
    _add_traffic,
    _apply_encounters,
    _edge_wall_model,
    _edge_walls,
    _load_textures_with_map,
    _map_templates,
    _object_loads,
    _source_terrain_size,
    _trim_like_loads,
    _world_index,
    EDGE_CENTRE_Y,
    EDGE_HALF,
    EDGE_MODEL,
    EDGE_ROCK,
    EDGE_STEP,
    edge_wall_positions,
    LEVEL_TEMPLATE_LAYERS,
    NEW_MAP_TEMPLATE_LAYERS,
)

from .contracts import (
    _add_fixed_mail,
    _apply_contracts,
    _apply_deck_mails,
    _apply_hq_sequence,
    _apply_map_layers,
    _apply_missions,
    _apply_welcome_mail,
    _mission_names,
    _mission_order,
    _travel_pilots,
    _usable_chairs,
    check_mission,
    default_arrive,
    EXIT_TEMPLATE,
    mission_drafts,
    mission_resolvers,
    TRAVEL_PILOT,
)

from .limits import (
    _check_animation_tables,
    _check_map_paths,
    _check_model_sizes,
    _check_models_exist,
    _count_paths,
    _geometry_size,
    _map_texture_total,
    _path_names,
    _ROUTE,
    _skeleton_fits,
    _vehicle_class_table,
    _warn_big_texture,
    BIG_GEOMETRY,
    BIG_TEXTURE,
    map_path_count,
    MAP_PATH_ROOM,
    map_route_count,
    MAP_TEXTURE_BUDGET,
    PATH,
    PATH_TABLE,
    ROUTE_CAP,
)

from .maps import (
    _all_level_skies,
    _ambience_span,
    _apply_maps,
    _apply_sky,
    _decal_detail,
    _detail_for_texture,
    _gates_lua,
    _map_ambience,
    _map_detail,
    _map_radar,
    _radar_image,
    _radar_names,
    _radar_tiles,
    _renamed_record,
    _set_config_line,
    _sky_texts,
    _sky_textures,
    _trim_map_skies,
    AMBIENCE_TYPES,
    detail_given,
    DETAIL_TEXTURES,
    DETAIL_TYPES,
    MAP_KINDS,
    map_script,
    OBJECTIVE_SLOTS,
    RADAR_GRID,
    RADAR_SIZE,
    road_mesh_doc,
)

from .textures import (
    _apply_loading,
    _apply_textures,
)

from .animations import (
    _add_animation,
    _apply_animations,
    _apply_animtables,
    _apply_bone_moves,
    _new_animtables,
)

from .ground import (
    _apply_layout,
    _apply_surfaces,
    _apply_terrain,
    _sun_angle,
    LAYOUT_KINDS,
)

from .models import (
    _apply_collision_flags,
    _apply_models,
    _copy_model,
    _glb_textures,
    _is_skipped,
    _load_copied_model_textures,
    _mesh_collision,
    _model_bodies,
    _model_records,
    _move_joints,
    _new_models,
    _obj_settings,
    _swap_model,
    _template_prop,
    _texture_names,
    MESH_TRIANGLES,
    rotor_warnings,
    ROTOR_WOBBLE,
    simplify_mesh,
)

from .effects import (
    _apply_effects,
    _apply_game_squads,
    _apply_sounds,
    _fx_body,
    _fx_pairs,
)

from .game import (
    _apply_configs,
    _apply_factions,
    game_strings,
)

from ._run import (
    build,
    STEPS,
)
