"""Animations, bone moves and animation tables.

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


def _apply_animations(data, folder, result):
    from .. import animation, gltf_anim
    files = sorted(list((folder / "animations").glob("*.glb")) + list((folder / "animations").glob("*.gltf")))
    new_path = folder / "animations" / "new.json"
    new_clips = {}
    if new_path.exists():
        new_clips = {k.lower(): v for k, v in json.loads(new_path.read_text(encoding="utf-8")).items()}
    made = set()
    for f in files:
        clips = gltf_anim.clips(f)
        if not clips:
            result.warnings.append(f"animations/{f.name}: no animation clips")
        for name, tracks in clips.items():
            key = name_hash(name)
            hit = [(a, r) for a, r in data.records(animation.ANIMATION) if r.key == key]
            if name.lower() in new_clips:
                if hit:
                    raise ValueError(f"animations/new.json: {name!r} is already a game animation; "
                                     "leave it out of new.json to replace it")
                _add_animation(data, name, new_clips[name.lower()], tracks, result)
                made.add(name.lower())
                continue
            if not hit:
                result.warnings.append(f"animations/{f.name}: no game animation named {name!r}; "
                                       "add it to animations/new.json to make it a new one")
                continue
            for a, r in hit:
                base_rec = data.archive(a).read(r)
                base = animation.decode(base_rec)
                new = gltf_anim.to_animation(tracks, base)
                data.set(a, r, animation.encode(new, base_rec))
            touched = sum(1 for t in base.tracks if t.joint.lower() in tracks)
            result.changes.append(f"animation {name}: {new.frames} frames, {touched} of {len(base.tracks)} joints from the clip")


    for name in sorted(set(new_clips) - made):
        result.warnings.append(f"animations/new.json: no clip named {name!r} in the animation files")

def _add_animation(data, name, template, tracks, result):
    """Add a new animation built on a template clip's skeleton, and load it
    wherever the template is loaded."""
    from .. import animation, gltf_anim
    tkey = name_hash(template)
    hit = [(a, r) for a, r in data.records(animation.ANIMATION) if r.key == tkey]
    if not hit:
        raise ValueError(f"animations/new.json: template {template!r} isn't a game animation")
    a, r = hit[0]
    base_rec = data.current(a, r)
    base = animation.decode(base_rec)
    new = gltf_anim.to_animation(tracks, base)
    new.name = name
    data.new(a, name_hash(name), animation.ANIMATION, animation.encode(new, base_rec))
    # Load lists: "load <clip>" lines; add the new clip beside the template.
    from .. import aidata
    lists = 0
    for la, lr in data.records(aidata.LIST):
        text = data.current(la, lr).decode("latin-1")
        lines = text.split("\n")
        names = {ln.strip()[5:].strip().lower() for ln in lines if ln.strip().lower().startswith("load ")}
        if template.lower() not in names or name.lower() in names:
            continue
        out = []
        for ln in lines:
            out.append(ln)
            if ln.strip().lower() == f"load {template.lower()}":
                out.append(ln[:len(ln) - len(ln.lstrip())] + f"load {name}" + ("\r" if ln.endswith("\r") else ""))
        data.set(la, lr, "\n".join(out).encode("latin-1"))
        lists += 1
    touched = sum(1 for t in base.tracks if t.joint.lower() in tracks)
    result.changes.append(f"animation {name}: new, {new.frames} frames, {touched} of {len(base.tracks)} joints "
                          f"from the clip, built on {template}, added to {lists} load lists")

def _apply_bone_moves(data, folder, result):
    """Models this build moved joints of get clips of their own (bones.py),
    since the game's clips set every joint's translation."""
    from .. import bones
    moved, seen = {}, set()
    for a, r in data.records(model.MODEL):
        # this mod's changes only (with several mods, each step runs once per mod)
        if r.ident not in data.replace.get(a, {}) or r.key in seen or \
                data.changed_by.get((a, r.ident)) != data.project:
            continue
        seen.add(r.key)
        old, new = (model.skeleton(data.archive(a).read(r)), model.skeleton(data.current(a, r)))
        moves = bones.moved_joints(old, new)
        if moves:
            moved[model.model_name(data.current(a, r)) or f"{r.key:08X}"] = moves
    bones.apply(data, moved, result)

def _new_animtables(data, folder, result):
    """animtables/<name>.new.json {"base": <game table>, "fallback": <table>,
    "add": {<table>: [<handle or pattern>, ...]}}: an animation table under a
    new name, for a mod's own characters to name (AnimationTable), without
    changing the game's table for everyone else. It starts as a copy of the
    base; "fallback" (optional) names the table the game consults for
    handles it lacks (as retail's press and un_worker fall back on
    nk_civilian); "add" copies the entries of another table whose handles
    match (fnmatch patterns: "fb_carry_passenger_*"), each into the set of
    the same name, replacing the same handle. It loads where the base does:
    with the template layer every level loads (template_humans) when the
    base is there, else in each load list that loads the base; so a
    template naming it finds it on any map; the clips the added entries name must be
    loaded there too (a warning lists those no load list beside the base's
    loads)."""
    import fnmatch
    from .. import animtable, encounters
    from .. import missions
    d = folder / "animtables"
    specs = sorted(d.glob("*.new.json")) if d.is_dir() else []
    if not specs:
        return
    tables = {r.key: (a, r) for a, r in data.records(animtable.ANIMTABLE)}
    LIST = name_hash("list")
    # a fallback may be another of the mod's new tables (mymod_press -> mymod_civilian)
    own = {name_hash(p.name[:-len(".new.json")]) for p in specs}
    for f in specs:
        name = f.name[:-len(".new.json")]
        where = f"animtables/{f.name}"
        if not re.fullmatch(r"[A-Za-z0-9_]+", name):
            raise ValueError(f"{where}: a table name is letters, digits and _")
        key = name_hash(name)
        if key in tables or any(k == key and kind == animtable.ANIMTABLE for k, kind, _ in data.added()):
            raise ValueError(f"{where}: the game already has an animation table named {name!r} "
                             f"(change it with animtables/{name}.json or .changes.json)")
        spec = json.loads(f.read_text(encoding="utf-8"))
        if not isinstance(spec, dict):
            raise ValueError(f"{where}: give {{\"base\": <table>, \"fallback\": <table>, \"add\": {{<table>: [handles]}}}}")
        unknown = set(spec) - {"base", "fallback", "add", "set", "remove"}
        if unknown:
            raise ValueError(f"{where}: unknown keys {', '.join(sorted(unknown))} (base, fallback, add, set, remove)")

        def table(n, what):
            hit = tables.get(name_hash(str(n)))
            if not hit:
                raise ValueError(f"{where}: {what}: no animation table named {n!r}")
            return animtable.to_json(data.current(*hit))
        base = str(spec.get("base") or "")
        if not base:
            raise ValueError(f"{where}: \"base\" names the game table it starts from")
        doc = table(base, "\"base\"")
        doc["name"] = name
        fallback = spec.get("fallback")
        if fallback:
            if name_hash(str(fallback)) not in own:
                table(fallback, "\"fallback\"")
            if name_hash(str(fallback)) == key:
                raise ValueError(f"{where}: a table can't fall back on itself")
            doc["fallback"] = str(fallback)
        added = 0
        clips_added = set()
        add = spec.get("add") or {}
        if not isinstance(add, dict):
            raise ValueError(f"{where}: \"add\" is {{<table>: [<handle or pattern>, ...]}}")
        for src_name, patterns in add.items():
            if isinstance(patterns, str):
                patterns = [patterns]
            if not isinstance(patterns, list) or not patterns:
                raise ValueError(f"{where}: \"add\": {src_name}: give a list of handles or patterns")
            src = table(src_name, f"\"add\" {src_name}")
            hits = 0
            for st in src["sets"]:
                mine = next((s for s in doc["sets"] if s["name"].lower() == st["name"].lower()), None)
                for e in st["entries"]:
                    if not any(fnmatch.fnmatch(e["handle"].lower(), str(p).lower()) for p in patterns):
                        continue
                    e = {k: v for k, v in e.items() if k != "meaning"}
                    if "variants" in e:
                        # the source's variant clips, appended to this table's list
                        v = e["variants"]
                        clips_ = src["variants"][v["start"]:v["start"] + v["count"]]
                        e["variants"] = {"start": len(doc["variants"]), "count": len(clips_)}
                        doc["variants"].extend(clips_)
                        clips_added.update(clips_)
                    if "anim" in e:
                        clips_added.add(e["anim"])
                    if mine is None:
                        mine = {"name": st["name"], "entries": []}
                        doc["sets"].append(mine)
                    mine["entries"] = [x for x in mine["entries"] if x["handle"].lower() != e["handle"].lower()]
                    mine["entries"].append(e)
                    hits += 1
            if not hits:
                raise ValueError(f"{where}: \"add\": {src_name} has no handles matching {', '.join(map(str, patterns))}")
            added += hits
        # "set": {<handle>: <clip> | {"anim", "priority"?, "flags"?}}: the
        # handle plays that clip in every set that has it (its priority and
        # flags kept unless given), else it's added to "default" (priority
        # 40 and flags "0x5", loops at equal priority, unless given): a
        # working crew's idle and fidgets as a working loop
        sets_ = spec.get("set") or {}
        if not isinstance(sets_, dict):
            raise ValueError(f"{where}: \"set\" is {{<handle>: <clip> or {{\"anim\", \"priority\", \"flags\"}}}}")
        n_set = 0
        for handle, val in sets_.items():
            if isinstance(val, str):
                val = {"anim": val}
            if not isinstance(val, dict) or not isinstance(val.get("anim"), str) or not val["anim"] \
                    or not set(val) <= {"anim", "priority", "flags"}:
                raise ValueError(f"{where}: \"set\" {handle}: give a clip, or {{\"anim\", \"priority\", \"flags\"}}")
            hit = False
            # 0.362: "<set>/<handle>" touches that set alone (a bike's gunner
            # holding its SMG while the driver's fb_idle keeps the bars); a
            # set that doesn't have the handle gets it added
            only, name_ = None, str(handle)
            if "/" in name_:
                only, name_ = name_.split("/", 1)
                if not only or not name_:
                    raise ValueError(f"{where}: \"set\" {handle}: \"<set>/<handle>\"")
                if not any(st["name"].lower() == only.lower() for st in doc["sets"]):
                    raise ValueError(f"{where}: \"set\" {handle}: the table has no set {only!r} "
                                     f"(it has {', '.join(st['name'] for st in doc['sets'])})")
            for st in doc["sets"]:
                if only is not None and st["name"].lower() != only.lower():
                    continue
                for e in st["entries"]:
                    if e["handle"].lower() == name_.lower():
                        e.pop("variants", None)
                        e.pop("meaning", None)
                        e["anim"] = val["anim"]
                        for k in ("priority", "flags"):
                            if k in val:
                                e[k] = val[k]
                        hit = True
            if not hit:
                want_set = only or "default"
                default = next((s for s in doc["sets"] if s["name"].lower() == want_set.lower()), None)
                if default is None:
                    default = {"name": "default", "entries": []}
                    doc["sets"].insert(0, default)
                default["entries"].append({"handle": name_, "anim": val["anim"],
                                           "priority": val.get("priority", 40), "flags": str(val.get("flags", "0x5"))})
            clips_added.add(val["anim"])
            n_set += 1
        # "remove": [<handle or pattern>, ...]: those handles gone from every
        # set, so the game plays nothing for them (with no "fallback"), as a
        # table that never had them: a motorbike's rider on small_class's
        # get-in and get-out clips without its door opening and closing
        # (nk_veh_jeepmgun's table has no door handles; 0.345)
        remove = spec.get("remove") or []
        if isinstance(remove, str):
            remove = [remove]
        if not isinstance(remove, list) or not all(isinstance(x, str) and x for x in remove):
            raise ValueError(f"{where}: \"remove\" is [<handle or pattern>, ...]")
        n_removed = 0
        for pat in remove:
            hit = 0
            for st in doc["sets"]:
                keep = [e for e in st["entries"] if not fnmatch.fnmatch(e["handle"].lower(), pat.lower())]
                hit += len(st["entries"]) - len(keep)
                st["entries"] = keep
            if not hit:
                raise ValueError(f"{where}: \"remove\": {base} has no handle matching {pat!r}")
            n_removed += hit
        data.new("assets.dsk", key, animtable.ANIMTABLE, animtable.from_json(doc))
        # loaded where the base is: in the template layer every level loads
        # (LEVEL_TEMPLATE_LAYERS: template_humans has the people's tables)
        # when the base is there, only there; otherwise in each list that
        # loads the base. 0.253-0.254 added it to all 79 of a mod's lists
        # loading nk_civilian (and that map crashed drawing its first frame)
        lists = 0
        loaded_clips = set()
        always = {name_hash(n) for n in LEVEL_TEMPLATE_LAYERS}

        def loads_base(text):
            return base.lower() in {t.lower() for t in encounters.parse_list(text).get("animtable", [])}
        game_lists = [(a, r) for a, r in data.records(LIST) if loads_base(data.current(a, r).decode("latin-1"))]
        level = [(a, r) for a, r in game_lists if r.key in always][:1]
        for a, r in level or game_lists:
            text = data.current(a, r).decode("latin-1")
            data.set(a, r, missions.add_to_list(text, "animtable", name).encode("latin-1"))
            loaded_clips |= {c.lower() for c in encounters.parse_list(text).get("animation", [])}
            lists += 1
        for k, kind, _ in ([] if level else list(data.added())):
            if kind == LIST:
                text = data.find_added(k, LIST).decode("latin-1")
                sections = encounters.parse_list(text)
                if base.lower() in {t.lower() for t in sections.get("animtable", [])}:
                    data.replace_added(k, LIST, missions.add_to_list(text, "animtable", name).encode("latin-1"))
                    loaded_clips |= {c.lower() for c in sections.get("animation", [])}
                    lists += 1
        result.changes.append(f"animtable {name}: new, a copy of {base}"
                              + (f" falling back on {fallback}" if fallback else "")
                              + (f", {added} entries added from {', '.join(add)}" if added else "")
                              + (f", {n_set} handles set" if n_set else "")
                              + (f", {n_removed} entries removed" if n_removed else "")
                              + (f"; loads with {next(n for n in LEVEL_TEMPLATE_LAYERS if name_hash(n) == level[0][1].key)} on every level" if level else f"; loads where {base} does ({lists} load lists)"))
        if not lists:
            result.warnings.append(f"{where}: no load list loads {base}, so nothing loads {name}")
        unloaded = sorted(c for c in clips_added if c.lower() not in loaded_clips)
        known_clips = {r.key for _, r in data.records(name_hash("animation"))} | \
            {k for k, kind, _ in data.added() if kind == name_hash("animation")}
        missing = [c for c in unloaded if name_hash(c) not in known_clips]
        if missing:
            # (retail's own tables name a few clips the game lacks)
            result.warnings.append(f"{where}: no clip named {', '.join(missing[:6])} in the game or the mod")
        unloaded = [c for c in unloaded if c not in missing]
        if unloaded and level:
            # the clips the table names now load with it (template_humans)
            a, r = level[0]
            text = data.current(a, r).decode("latin-1")
            for c in unloaded:
                text = missions.add_to_list(text, "animation", c)
            data.set(a, r, text.encode("latin-1"))
            result.changes.append(f"animtable {name}: its clips {', '.join(unloaded[:6])}"
                                  f"{' ...' if len(unloaded) > 6 else ''} load with it")
        elif unloaded and lists:
            result.warnings.append(f"{where}: clips the added entries name that no list loading {base} loads "
                                   f"(they play only where something else loads them): {', '.join(unloaded[:6])}"
                                   + (" ..." if len(unloaded) > 6 else ""))

def _apply_animtables(data, folder, result):
    from .. import animtable
    from .. import modpack
    for f in sorted((folder / "animtables").glob("*.changes.json")):
        # Entries only (mod pack), applied to the table as earlier mods left it.
        changes = json.loads(f.read_text(encoding="utf-8"))
        name = changes.get("name") or f.name[:-len(".changes.json")]
        hit = [(a, r) for a, r in data.records(animtable.ANIMTABLE) if r.key == name_hash(name)]
        if not hit:
            raise ValueError(f"animtables/{f.name}: no animation table named {name!r}")
        for a, r in hit:
            doc = modpack.apply_animtable_changes(animtable.to_json(data.current(a, r)), changes)
            data.set(a, r, animtable.from_json(doc))
        result.changes.append(f"animtable {name}: {len(changes.get('entries', []))} entries changed by {f.name}")
    _new_animtables(data, folder, result)
    for f in sorted(p for p in (folder / "animtables").glob("*.json")
                    if not p.name.endswith((".changes.json", ".new.json"))):
        doc = json.loads(f.read_text(encoding="utf-8"))
        name = doc.get("name") or f.stem
        key = name_hash(name)
        hit = [(a, r) for a, r in data.records(animtable.ANIMTABLE) if r.key == key]
        if not hit:
            raise ValueError(f"animtables/{f.name}: no animation table named {name!r}")
        new = animtable.from_json(doc)
        norm = animtable.to_json(new)
        for a, r in hit:
            old = animtable.to_json(data.peek(a, r))
            data.set(a, r, new)
        old_map = {(st["name"], e["handle"]): e for st in old["sets"] for e in st["entries"]}
        changed = [f"{st['name']}/{e['handle']}" for st in norm["sets"] for e in st["entries"]
                   if old_map.get((st["name"], e["handle"])) != e]
        known = {r.key for _, r in data.records(name_hash("animation"))} | {k for k, _, _ in data.added()}
        # Only clips this mod newly refers to (some retail entries name clips the game lacks).
        missing = sorted(c for c in animtable.clips(norm) - animtable.clips(old) if name_hash(c) not in known)
        result.changes.append(f"animtable {name}: {len(changed)} entries changed"
                              + (f" ({', '.join(changed[:6])}{' ...' if len(changed) > 6 else ''})" if changed else ""))
        if missing:
            result.warnings.append(f"animtables/{f.name}: clips not in the game or this mod: {', '.join(missing[:6])}")


# names from the build's other parts (imported last: the parts use each other)
from .layers import (LEVEL_TEMPLATE_LAYERS)  # noqa: E402
