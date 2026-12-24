"""The build itself: every step, in order.

Part of the mod build (see __init__.py)."""


import copy
import json
import math
import re
import struct
from dataclasses import dataclass, field
from pathlib import Path

from .. import dsk, model, model_import, png, registry, script, texture, ucfb, world
from ..hashing import name_hash


from ._base import (Result)


from .text import (_apply_deck, _apply_text)


from .scripts import (_apply_scripts)


from .objects import (_apply_objects)


from .layers import (_apply_encounters)


from .contracts import (_apply_missions)


from .limits import (_map_texture_total)


from .maps import (_apply_maps, _apply_sky, _trim_map_skies)


from .textures import (_apply_loading, _apply_textures)


from .animations import (_apply_animations, _apply_animtables, _apply_bone_moves)


from .ground import (_apply_layout, _apply_terrain)


from .models import (_apply_collision_flags, _apply_models)


from .effects import (_apply_effects, _apply_game_squads, _apply_sounds)


from .game import (_apply_configs, _apply_factions)


def _check_stages(data, folder, result):
    """0.623: the contracts (or milestones, 0.625) that side contracts, HQ
    lines, voices, prices, loading pictures, layers and contracts wait for
    ("after", "until", "price_after", "requires") are in the build: a mistyped
    one would never come."""
    named = []
    for f in sorted((folder / "encounters").glob("*.json")):
        doc = json.loads(f.read_text(encoding="utf-8"))
        if isinstance(doc, dict) and doc.get("load") == "map":
            named += [(f"encounters/{f.name}: \"{k}\"", doc[k]) for k in ("after", "until") if doc.get(k)]
    for f in sorted((folder / "missions").glob("*.json")):
        named += [(f"missions/{f.name}: \"requires\"", c)
                  for c in json.loads(f.read_text(encoding="utf-8")).get("requires") or []]
    for f in sorted((folder / "challenges").glob("*.json")):
        doc = json.loads(f.read_text(encoding="utf-8"))
        named += [(f"challenges/{f.name}", doc[k]) for k in ("after", "until") if doc.get(k)]
    for f in sorted((folder / "maps").glob("*.json")):
        doc = json.loads(f.read_text(encoding="utf-8"))
        if not isinstance(doc, dict):
            continue
        where = f"maps/{f.name}"
        for i in (doc.get("interiors") or {}).values():
            named += [(f"{where}: \"stages\"", s["after"]) for s in i.get("stages") or []]
        named += [(f"{where}: \"voices_after\"", s["after"]) for s in doc.get("voices_after") or []]
        shop = doc.get("shop") or {}
        for p in [shop.get("price_after")] + [i.get("price_after") for i in shop.get("items") or []]:
            named += [(f"{where}: \"price_after\"", c) for c in p or {}]
    for d in sorted((folder / "loading").glob("*/*after_*")):
        if d.is_dir():
            named.append((f"loading/{d.parent.name}/{d.name}", d.name.lower().split("after_", 1)[1]))
    if not named:
        return
    have = data.contract_ids | set(data.milestones)
    for where, c in dict.fromkeys((w, str(c)) for w, c in named):
        if c.lower() not in have:
            result.warnings.append(f"{where}: the mod has no contract {c!r} (missions/{c}.json) or milestone of that name "
                                   f"(mod.json): it's never done")


STEPS = (_apply_text, _apply_deck, _apply_scripts, _apply_objects, _apply_encounters, _apply_missions,
         _apply_textures, _apply_loading, _apply_models, _apply_collision_flags, _apply_layout, _apply_game_squads,
         _apply_animations, _apply_animtables, _apply_bone_moves, _apply_maps, _apply_terrain, _apply_sounds, _apply_effects, _apply_sky,
         _trim_map_skies, _map_texture_total,
         _apply_factions, _apply_configs, _check_stages)

def build(projects, data_dir, out_dir, name=None, description=None) -> Result:
    """Build one mod folder, or several in load order (later ones win where
    they change the same thing; such conflicts are reported as warnings),
    into one install-ready folder."""
    projects = [Path(projects)] if isinstance(projects, (str, Path)) else [Path(p) for p in projects]
    out = Path(out_dir)
    for project in projects:
        if not project.is_dir():
            raise FileNotFoundError(f"{project} is not a folder")
        check_requires(project)
    mod_names = [project_name(p) for p in projects]
    if len(set(mod_names)) != len(mod_names):
        raise ValueError("two mods have the same name: " + ", ".join(mod_names))
    data = _Data(data_dir)
    # the mods' new maps (maps/<name>.json), for layers that load with them
    data.new_maps = {f.stem.lower() for p in projects if (p / "maps").is_dir() for f in (p / "maps").glob("*.json")}
    from .. import milestones
    data.contract_ids = milestones.contract_ids(projects)
    data.milestones = milestones.load(projects)
    result = Result()
    result.changes += [f"milestone {n}: done after {c} of {len(ids)} contracts ({', '.join(ids)})"
                       for n, (ids, c) in sorted(data.milestones.items())]
    contracts = []
    for step in STEPS:
        if step is _apply_missions:
            # Across mods, in the order their arcs need (not load order).
            jobs = [(project, pname, [f]) for project, pname, f in _mission_order(zip(projects, mod_names))]
        else:
            jobs = [(project, pname, None) for project, pname in zip(projects, mod_names)]
        for project, pname, files in jobs:
            data.project = pname
            part = Result()
            try:
                found = step(data, project, part, files) if files else step(data, project, part)
            except ValueError as err:
                raise ValueError(f"{pname}: {err}" if len(projects) > 1 else str(err)) from err
            if step is _apply_missions and found:
                contracts += found
            prefix = f"{pname}: " if len(projects) > 1 else ""
            result.changes += [prefix + c for c in part.changes]
            result.warnings += [prefix + w for w in part.warnings]
            result.risks += [prefix + w for w in part.risks]     # 0.523: a step's risks were dropped here
        if step is _apply_missions:
            data.project = "Foundry"
            insertions = getattr(data, "hq_insertions", [])
            if contracts or insertions:
                _apply_contracts(data, contracts, result, insertions)
            if insertions:
                _apply_hq_sequence(data, insertions, result)
            for project, pname in zip(projects, mod_names):
                _apply_welcome_mail(data, project, pname, result)
            _apply_deck_mails(data, result)
            # new maps' "relations" (the maps step, later, checks and writes
            # them): the game's maps put them back
            from .. import missions as _missions
            for project in projects:
                mdir = Path(project) / "maps"
                for mf in sorted(mdir.glob("*.json")) if mdir.is_dir() else []:
                    try:
                        mdoc_ = _map_doc(mf)
                        rel = _missions.map_relations(f"maps/{mf.name}", mdoc_)
                        own = _missions.own_moods(f"maps/{mf.name}", mdoc_) is not None
                    except (ValueError, json.JSONDecodeError):
                        rel, own = [], False   # the maps step reports it
                    if rel:
                        data.map_relations = getattr(data, "map_relations", {})
                        data.map_relations[mf.stem.lower()] = rel
                    if own:
                        # "own_moods" too: the maps step, later, records it,
                        # so foundry_layers was written without the game's
                        # moods put back (SW and a new map shared one set, 0.301)
                        data.map_own_moods = getattr(data, "map_own_moods", set())
                        data.map_own_moods.add(mf.stem.lower())
            has_global = any(r.key == name_hash("global") for _, r in data.records(SCRIPT))
            if getattr(data, "map_layers", None) or getattr(data, "travel_arrive", False) \
                    or getattr(data, "welcome", None) or getattr(data, "decks", None) \
                    or getattr(data, "map_own_moods", None) \
                    or (getattr(data, "map_relations", None) and has_global):
                _apply_map_layers(data, result)
            elif getattr(data, "map_relations", None):
                result.warnings.append("new maps' \"relations\": no global script, so the game's maps won't "
                                       "put the factions' moods back")
    # after every step: the Lua check (the maps step writes new maps' master
    # scripts after the missions step), and a new map's step lists the
    # scripts it runs
    _load_copied_model_textures(data, result)
    _usable_chairs(data, result)
    _map_cue_subtitles(data, result)
    _write_map_text(data, result)
    _write_map_templates(data, result)
    _write_map_cues(data, result)
    _write_cue_levels(data, result)
    _write_like_lists(data, result)
    _write_shops(data, result)
    _check_lua(data, result)
    _check_new_scripts(data, result)
    _check_map_paths(data, result)
    _check_map_names(data, result)
    _check_model_sizes(data, result)
    _check_script_lists(data, result)
    _check_models_exist(data, result)
    _check_animation_tables(data, result)
    from .. import sounds
    data.project = "Foundry"
    sounds.finish(data, result)
    result.warnings += [f"conflict: {c}" for c in data.conflicts]
    _write_locked(data, result)
    names = sorted(set(data.replace) | set(data.add))
    names = [n for n in names if data.replace.get(n) or data.add.get(n)]
    out.mkdir(parents=True, exist_ok=True)
    # Fail before writing anything if the game has the files open.
    for n in names + sorted(data.files):
        target = out / n
        if target.exists():
            try:
                with target.open("r+b"):
                    pass
            except PermissionError as err:
                raise PermissionError(f"can't replace {target}: it's in use (close the game first)") from err
    for n in names:
        dsk.write_modified(data.archive(n), out / n, data.replace.get(n, {}), data.add.get(n, ()))
        result.written.append(n)
        result.records[n] = set(data.replace.get(n, {})) | {(k, kind) for k, kind, _ in data.add.get(n, ())}
    # Archives written by an earlier build but no longer changed would
    # silently override the game; remove them.
    for n in ARCHIVES:
        if n not in names and (out / n).exists() and (out / "foundry-mod.json").exists():
            (out / n).unlink()
    # Loose game files (level configs); remove ones an earlier build wrote
    # that this one doesn't.
    previous = []
    if (out / "foundry-mod.json").exists():
        previous = json.loads((out / "foundry-mod.json").read_text(encoding="utf-8")).get("files", [])
    for rel in previous:
        if rel not in data.files and (out / rel).is_file():
            (out / rel).unlink()
    for rel, body in sorted(data.files.items()):
        (out / rel).parent.mkdir(parents=True, exist_ok=True)
        (out / rel).write_bytes(body)
        result.files.append(rel)
    meta = {}
    if len(projects) == 1 and (projects[0] / "mod.json").exists():
        meta = json.loads((projects[0] / "mod.json").read_text(encoding="utf-8"))
    (out / "foundry-mod.json").write_text(json.dumps({
        "name": name or meta.get("name", mod_names[0] if len(mod_names) == 1 else "Foundry Mods"),
        "description": description if description is not None else meta.get("description", ""),
        "built_by": "mercfoundry",
        "sources": mod_names,
        "archives": result.written,
        "files": sorted(data.files),
        "changes": result.changes,
    }, indent=1) + "\n", encoding="utf-8")
    return result


# names from the build's other parts (imported last: the parts use each other)
from ._base import (_Data, ARCHIVES, check_requires, project_name, SCRIPT)  # noqa: E402
from .text import (_map_cue_subtitles, _write_cue_levels, _write_like_lists, _write_map_cues, _write_map_templates, _write_map_text, _write_shops)  # noqa: E402
from .scripts import (_check_lua, _check_new_scripts)  # noqa: E402
from .objects import (_map_doc, _write_locked)  # noqa: E402
from .contracts import (_apply_contracts, _apply_deck_mails, _apply_hq_sequence, _apply_map_layers,
    _apply_welcome_mail, _mission_order, _usable_chairs)  # noqa: E402
from .limits import (_check_animation_tables, _check_map_names, _check_map_paths, _check_model_sizes, _check_models_exist,  # noqa: E402
                     _check_script_lists)
from .models import (_load_copied_model_textures)  # noqa: E402
