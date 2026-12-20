"""The game's limits: paths, routes, model and texture sizes, animation tables (crash risks).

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


# Every path a level loads (its own path record and each layer's) goes in one
# table of 2048 slots (made at 0x205427; filled by the path class's register
# method 0x124850 -> 0x2054C0). Adding a name probes for a free slot with no
# limit (0x1F2A60), so the 2048th path hangs the load for ever: a big map did, at
# 2,771 paths (2026-11-18). Retail's biggest path record has 150. It's a
# table of its own: named objects aren't in it. MAP_PATH_ROOM is kept free
# for paths mission layers load later.
PATH_TABLE = 2048

MAP_PATH_ROOM = 200

# 0.519: the same register method first puts each path in g_PathManager's list
# (PathManager_AddPath 0x1247F0), which the game looks paths up in
# (PathManager_FindPath: PathMove, Patrol, Utility_GetDistantSpawnPointOnPath).
# It holds 1,024 (an array inside the manager, set up by 0x122DC0), and a path
# past that is dropped without a word: Gaza's map loads 1,043, so no mission
# path existed and nothing drove. Foundry Console grows the list when it's
# full (its PathManager_AddPath hook); without it, keep a map under this.
PATH_LIST = 1024

PATH = name_hash("path")

def _path_names(data, layer):
    """The names of the paths a layer loads ([] if none)."""
    key = name_hash(layer)
    body = data.find_added(key, PATH)
    if body is None:
        hit = [(a, r) for a, r in data.records(PATH) if r.key == key]
        body = data.current(*hit[0]) if hit else None
    if not body:
        return []
    from .. import aidata
    try:
        return [n for t, n, _ in aidata.items(aidata.to_json(body, "path")) if t == "path"]
    except Exception:
        return []

def _count_paths(data, layer):
    return len(_path_names(data, layer))

# Traffic routes (paths named t_<zone>_<id> for vehicles, p_<zone>_<id> for
# walkers) join their zones only up to the game's 1,024; the rest never do
# (a big map's car lanes, after 1,020 walker routes, stayed empty: "0 of 1024 routes").
# 0.557: the Foundry port (Mercenaries-Recompiled 0.557) keeps 4,096
# ("[ROUTES] routes: traffic table 4096"); an older or stock exe 1,024.
ROUTE_CAP = 4096
RETAIL_ROUTE_CAP = 1024

_ROUTE = re.compile(r"(?i)^[tp]_[^_]+_")

def map_route_count(data, name):
    """{layer: traffic routes} a new map loads at once (as map_path_count)."""
    out = {}
    for layer in map_path_count(data, name):
        n = sum(1 for p in _path_names(data, layer) if p and _ROUTE.match(p))
        if n:
            out[layer] = n
    return out

def map_path_count(data, name):
    """{layer: paths} for what a new map loads at once: its own records, the
    layers its list and master script load, and the shared template layers."""
    from .. import encounters
    layers = [name]
    body = data.find_added(name_hash(name), name_hash("list"))
    if body is not None:
        layers += encounters.parse_list(body.decode("latin-1")).get("world", [])
    layers += getattr(data, "new_map_layers", {}).get(name.lower(), [])
    layers += list(NEW_MAP_TEMPLATE_LAYERS)
    counts = {}
    for l in layers:
        if l.lower() not in {k.lower() for k in counts}:
            counts[l] = _count_paths(data, l)
    return {l: n for l, n in counts.items() if n}

# Every named object a level loads (each layer's, templates' too) goes in the
# game's named-object table: 2048 slots at 0x63FD70 (values 0x63DD70, count
# 0x63DD68), filled by 0x1EC100 from WorldLayer_LoadObjects. Its find and add
# (0x1F2A20, 0x1F2A60) probe until they meet an empty slot, so with all 2048
# used the next new name spins for ever: Gaza's map hung loading
# (2026-12-06, 0.465) once a layer of 27 people went in. NAME_ROOM is kept
# free for what missions and spawns name later.
# 0.556: the Foundry port (Mercenaries-Recompiled 0.556) moves the table to
# 8192 slots ("names: table 8192" in its log); an older or stock exe keeps
# 2048 and leaves names past 2047 out (the 0.467 port) or hangs (stock), so a
# map past RETAIL_NAME_TABLE is noted as needing the new runtime.
NAME_TABLE = 8192
RETAIL_NAME_TABLE = 2048
NAME_ROOM = 150


def _layer_name_set(data, layer):
    """The object names a layer's world record holds (lower case)."""
    key = name_hash(layer)
    body = data.find_added(key, name_hash("world"))
    if body is None:
        hit = [(a, r) for a, r in data.records(name_hash("world")) if r.key == key]
        body = data.current(*hit[0]) if hit else None
    if not body:
        return set()
    try:
        return {o["name"].lower() for o in world.iter_objects(body) if o["name"]}
    except Exception:
        return set()


def map_name_count(data, name):
    """({layer: names}, total distinct) for what a new map loads at once: its
    own records, its list's and master script's layers (challenge locations
    included: they load with the map) and the shared template layers (each
    named object of a layer, a template's too, takes a name). A layer that a
    contract ends ("until") and one it begins ("after") never load together:
    for each contract only the larger side counts (0.468)."""
    from .. import encounters
    layers = [name]
    body = data.find_added(name_hash(name), name_hash("list"))
    if body is not None:
        layers += encounters.parse_list(body.decode("latin-1")).get("world", [])
    layers += getattr(data, "new_map_layers", {}).get(name.lower(), [])
    layers += list(NEW_MAP_TEMPLATE_LAYERS)
    gates = getattr(data, "layer_gates", {}) or {}
    seen, counts, always, sides = set(), {}, set(), {}
    for l in layers:
        if l.lower() in seen:
            continue
        seen.add(l.lower())
        names = _layer_name_set(data, l)
        if not names:
            continue
        counts[l] = len(names)
        g = gates.get(l.lower()) or {}
        if g.get("until"):
            sides.setdefault(g["until"], (set(), set()))[0].update(names)
        elif g.get("after"):
            sides.setdefault(g["after"], (set(), set()))[1].update(names)
        else:
            always |= names
    total = len(always) + sum(max(len(u - always), len(a - always)) for u, a in sides.values())
    return counts, total


def _check_map_names(data, result):
    for name in getattr(data, "new_map_names", []):
        counts, total = map_name_count(data, name)
        if not total:
            continue
        parts = ", ".join(f"{l} {n}" for l, n in sorted(counts.items(), key=lambda kv: -kv[1])[:12])
        result.changes.append(f"map {name}: {total} named objects of the game's {NAME_TABLE - 1} ({parts})")
        if total > RETAIL_NAME_TABLE - 1 - NAME_ROOM:
            result.changes.append(f"map {name}: {total} named objects needs the Foundry runtime 0.556 or later "
                                  f"(its table holds {NAME_TABLE - 1}; older runtimes {RETAIL_NAME_TABLE - 1}, "
                                  f"the names past it left out)")
        if total > NAME_TABLE - 1 - NAME_ROOM:
            # (0.467: the port leaves a name past 2047 out of the table, and
            # logs it, rather than hanging; a script can't find that object)
            _risk(result, f"map {name}: {total} named objects ({parts}); the game's named-object table holds "
                          f"{NAME_TABLE - 1} (a layer gated in or out, a challenge's and the template layers count "
                          f"here; less loads at one time). Past it, objects are left without names (scripts and "
                          f"gates can't find them): give scenery layers "
                          f"\"unnamed\": true and crowds \"unnamed_members\": true (one a script needs keeps "
                          f"\"named\": true)")


def _check_map_paths(data, result):
    for name in getattr(data, "new_map_names", []):
        counts = map_path_count(data, name)
        total = sum(counts.values())
        parts = ", ".join(f"{l} {n}" for l, n in sorted(counts.items(), key=lambda kv: -kv[1]))
        if total >= PATH_TABLE:
            raise ValueError(f"map {name}: it loads {total} paths ({parts}); the game holds {PATH_TABLE - 1} at "
                             f"most and hangs loading the map past that: use fewer (a traffic zone needs a few "
                             f"dozen; retail's busiest town has 56)")
        if total:
            result.changes.append(f"map {name}: loads {total} paths of the game's {PATH_TABLE - 1} ({parts})")
        if total > PATH_LIST - MAP_PATH_ROOM:
            result.warnings.append(
                f"map {name}: {total} paths at load; the game's path list holds {PATH_LIST} and drops the rest "
                f"without a word (PathMove, Patrol and drive-ins don't find them: missions' paths load last, so "
                f"theirs go first). Foundry Console grows the list (0.519 with the port's hook); without it, "
                f"keep the map under {PATH_LIST - MAP_PATH_ROOM}")
        if total > PATH_TABLE - 1 - MAP_PATH_ROOM:
            _risk(result, f"map {name}: {total} paths leave under {MAP_PATH_ROOM} for missions' layers "
                                   f"(the game hangs at {PATH_TABLE})")
        routes = map_route_count(data, name)
        rtotal = sum(routes.values())
        if rtotal:
            rparts = ", ".join(f"{l} {n}" for l, n in sorted(routes.items(), key=lambda kv: -kv[1]))
            result.changes.append(f"map {name}: {rtotal} traffic routes of the game's {ROUTE_CAP} ({rparts})")
            if rtotal > RETAIL_ROUTE_CAP:
                result.changes.append(f"map {name}: {rtotal} traffic routes needs the Foundry runtime 0.557 or later "
                                      f"(it keeps {ROUTE_CAP}; older runtimes {RETAIL_ROUTE_CAP}, the rest left empty)")
            if rtotal > ROUTE_CAP:
                result.warnings.append(f"map {name}: {rtotal} traffic routes (t_ and p_ paths: {rparts}); the game "
                                       f"keeps {ROUTE_CAP}, and the routes past that never join their zones (their "
                                       f"traffic stays empty): use fewer")

# A model's geometry (its segments record's CSEG) is unpacked into one block
# of the game's main heap when it streams in. Retail keeps nearly all of it
# under 138 KB (vehicles and the C-17 aside); a mod's 158 KB block, on a heap
# whose largest gap was 138 KB, froze the game waiting for memory forever.
BIG_GEOMETRY = 131_072

def _geometry_size(segments_record):
    """Unpacked size of a segments record's geometry, or None."""
    try:
        cseg = ucfb.unwrap(segments_record, b"CSEG")
    except (ValueError, KeyError, struct.error):
        return None
    return struct.unpack_from("<I", cseg)[0] if len(cseg) >= 4 else None

# 0.464: a level or mission load keeps its scripts in a script group made for
# 128 (0x112240, from 0x184B5x and 0x187E7x), and 0x112440 appended past it
# with no check: Gaza's map list of 181 wrote 53 pointers into the heap and the
# game crashed later in a free (0x1F6820). The port from 0.464 makes it 1024.
SCRIPT_GROUP_RETAIL = 128
SCRIPT_GROUP_PORT = 1024


def _check_script_lists(data, result):
    """Load lists with more [script] entries than a script group holds."""
    from .. import encounters
    lst = name_hash("list")
    bodies = [(key, body) for recs in data.add.values() for key, kind, body in recs if kind == lst]
    for name, pending in data.replace.items():
        by_ident = {r.ident: r for r in data.archive(name).records if r.kind == lst}
        bodies += [(by_ident[i].key, body) for i, body in pending.items() if i in by_ident]
    over = []
    for key, body in bodies:
        try:
            n = len(encounters.parse_list(body.decode("latin-1")).get("script", []))
        except ValueError:
            continue
        if n > SCRIPT_GROUP_RETAIL:
            over.append((n, data.label(key, lst).split(" ", 1)[-1]))
    if not over:
        return
    over.sort(reverse=True)
    listed = ", ".join(f"{w} {n}" for n, w in over)
    if over[0][0] > SCRIPT_GROUP_PORT:
        raise ValueError(f"load lists with more than {SCRIPT_GROUP_PORT} scripts ({listed}): the port's script group "
                         f"holds {SCRIPT_GROUP_PORT}")
    _risk(result,
        f"load lists with more than {SCRIPT_GROUP_RETAIL} scripts: {listed}. The game keeps a load's scripts in a "
        f"list made for {SCRIPT_GROUP_RETAIL} (retail's largest has 107) and wrote past it into the heap, crashing "
        f"later; the port from foundry 0.464 holds {SCRIPT_GROUP_PORT}. Play these with that exe or newer")


def _check_model_sizes(data, result):
    bodies = [(key, body) for recs in data.add.values() for key, kind, body in recs if kind == model.SEGMENTS]
    for name, pending in data.replace.items():
        by_ident = {r.ident: r for r in data.archive(name).records if r.kind == model.SEGMENTS}
        bodies += [(by_ident[i].key, body) for i, body in pending.items() if i in by_ident]
    big = []
    for key, body in bodies:
        size = _geometry_size(body)
        if size is not None and size > BIG_GEOMETRY:
            big.append((size, data.label(key, model.SEGMENTS).split(" ", 1)[-1]))
    if not big:
        return
    big.sort(reverse=True)
    listed = ", ".join(f"{n} {s // 1024} KB" for s, n in big[:12]) + (f" and {len(big) - 12} more" if len(big) > 12 else "")
    _risk(result,
        f"{len(big)} model(s) unpack to more than {BIG_GEOMETRY // 1024} KB of geometry: {listed}. The game "
        "unpacks each model's geometry into one block of its main heap as it streams in; retail keeps buildings "
        "under that, and on a busy map a bigger block may find no gap, freezing the game waiting for memory. "
        "Split big models into several, or cut vertices")

def _check_models_exist(data, result):
    """Every model a mod's load lists name (objects' models and their
    GeometryFile and ruin models, which the layers list) is the game's or one
    the mod builds. A character placed with a model that doesn't exist still
    spawns: the game draws a stand-in, and once the actor wakes (about 220 m
    away) animating its skeleton on the stand-in wrote out of bounds and
    crashed the game later in unrelated places (a mod's number cards, whose
    models/mymod_card_*.new.json had gone missing: nine crashes)."""
    from .. import encounters
    LIST = name_hash("list")
    known = {r.key for _, r in data.records(model.MODEL)} | \
        {k for k, kind, _ in data.added() if kind == model.MODEL}
    # names the game's own lists already give (a copied map's whole list) are
    # retail's business, missing or not; only names the mod brings are checked
    for a, r in data.records(LIST):
        for n in encounters.parse_list(data.archive(a).read(r).decode("latin-1")).get("model", []):
            known.add(name_hash(n))
    missing = {}
    for recs in data.add.values():
        for key, kind, body in recs:
            if kind == LIST:
                for n in encounters.parse_list(body.decode("latin-1")).get("model", []):
                    if name_hash(n) not in known:
                        missing.setdefault(n, []).append(data.label(key, LIST).split(" ", 1)[-1])
    for name, pending in data.replace.items():
        by_ident = {r.ident: r for r in data.archive(name).records if r.kind == LIST}
        for ident, body in pending.items():
            r = by_ident.get(ident)
            if r is None:
                continue
            before = {m.lower() for m in encounters.parse_list(
                data.archive(name).read(r).decode("latin-1")).get("model", [])}
            for n in encounters.parse_list(body.decode("latin-1")).get("model", []):
                if n.lower() not in before and name_hash(n) not in known:
                    missing.setdefault(n, []).append(data.label(r.key, LIST).split(" ", 1)[-1])
    if missing:
        listed = "; ".join(f"{n} (in {', '.join(sorted(set(where))[:4])}"
                           f"{' and more' if len(set(where)) > 4 else ''})" for n, where in sorted(missing.items())[:12])
        raise ValueError(
            f"{len(missing)} model(s) named by the mod's layers don't exist, in the game or the mod: {listed}"
            f"{' and more' if len(missing) > 12 else ''}. An object or character given a model that doesn't exist "
            f"(GeometryFile, a ruin model) still spawns, and a character animated on the game's stand-in corrupts "
            f"memory once it wakes and crashes the game. Add the model (models/<name>.glb or .new.json) or fix the name")

def _check_animation_tables(data, result):
    """An object a mod places with an AnimationTable its level doesn't load
    still spawns; when it wakes, the game animates it with no table (or a
    stale one) and writes past what it has: a mod's face-card men, copies of
    template_c3_CARD with sw_china3's clubs_facecards, scribbled index pairs
    (FFFF00xx) over the game's memory. Each new layer's objects: the table in
    the layer's own list, its map's list or a layer that loads with the map,
    or one every map loads. A warning: what a level loads in all can't be
    known exactly here."""
    from .. import encounters
    LIST = name_hash("list")
    lists = {}
    for a, r in data.records(LIST):
        lists[r.key] = encounters.parse_list(data.current(a, r).decode("latin-1"))
    for recs in data.add.values():
        for key, kind, body in recs:
            if kind == LIST:
                lists[key] = encounters.parse_list(body.decode("latin-1"))

    def tables(key):
        return {n.lower() for n in (lists.get(key) or {}).get("animtable", [])}

    shared = set()
    for n in NEW_MAP_TEMPLATE_LAYERS + ("global", "shared"):
        shared |= tables(name_hash(n))
    by_map = {}
    for m, ls in getattr(data, "new_map_layers", {}).items():
        have = tables(name_hash(m))
        for l in ls:
            have |= tables(name_hash(l))
        by_map[m.lower()] = have
    missing = {}
    pairs = {}                 # (animation table, model) -> layers
    for recs in data.add.values():
        for key, kind, body in recs:
            if kind != WORLD:
                continue
            try:
                doc = world.to_json(body)
            except Exception:                      # noqa: BLE001 - not ours to judge here
                continue
            layer = doc.get("name") or data.label(key, WORLD).split(" ", 1)[-1]
            tnam = ""
            for c in doc["chunks"]:
                if c.get("tag") == "TNAM" and c.get("hex"):
                    tnam = bytes.fromhex(c["hex"]).split(b"\0")[0].decode("latin-1").lower()
            # a contract played on a new map loads there, not on its arc's map
            tnam = getattr(data, "play_layers", {}).get(str(layer).lower(), tnam)
            have = tables(key) | shared | by_map.get(tnam, set()) | tables(name_hash(tnam))
            for c in doc["chunks"]:
                if c.get("tag") != "inst":
                    continue
                for k, v in c.get("properties") or []:
                    if str(k).lower() != "animationtable" or not v:
                        continue
                    if str(v).lower() not in have:
                        missing.setdefault((str(v), layer), []).append(c.get("template") or c.get("model") or "?")
                    # the skeleton is the drawn model's: GeometryFile when set (the
                    # model word can name a kind, as sk_hum_boss drawing another)
                    geo = next((str(gv) for gk, gv in c.get("properties") or []
                                if str(gk).lower() == "geometryfile" and gv), "") or str(c.get("model") or "")
                    if geo:
                        pairs.setdefault((str(v).lower(), geo.lower()), set()).add(layer)
    if missing:
        listed = "; ".join(f"{t} for {', '.join(sorted(set(o))[:3])} in {lay}"
                           for (t, lay), o in sorted(missing.items())[:10])
        _risk(result,
            f"{len(missing)} animation table(s) that their objects' layers and maps don't load: {listed}"
            f"{' and more' if len(missing) > 10 else ''}. An object animated with a table its level hasn't "
            f"loaded writes over memory when it wakes and crashes the game later. Copy the object from one "
            f"whose table loads there, or set its AnimationTable to one that does")
    # An animation table drives joints by their order in the skeleton it was
    # made for: a model whose skeleton differs (another character's, even
    # with the same joints in another order: nk_hum_clubqueencard and
    # nk_hum_clubncard from joint 7) gets the wrong bones, and a mod's
    # face-card men (clubncard copies with clubs_facecards) were where its
    # crashes were. Each table a mod pairs with a model: the model's
    # skeleton should be one retail uses that table with.
    if not pairs:
        return
    archives = [data.archive(n) for n in ARCHIVES if (data.dir / n).exists()]
    skel_cache = {}

    def joints(name):
        if name not in skel_cache:
            body = data.find_added(name_hash(name), model.MODEL)
            if body is None:
                try:
                    body = model.find(archives, name)[0]
                except (KeyError, ValueError):
                    body = None
            try:
                skel_cache[name] = tuple(j.name.lower() for j in model.skeleton(body)) if body else None
            except Exception:                      # noqa: BLE001 - an unreadable model isn't this check's business
                skel_cache[name] = None
        return skel_cache[name]

    wanted = {t for t, _ in pairs}
    retail = {}
    for a, r in data.records(WORLD):
        try:
            doc = world.to_json(data.archive(a).read(r))
        except Exception:                          # noqa: BLE001
            continue
        for c in doc["chunks"]:
            if c.get("tag") != "inst":
                continue
            props = {str(k).lower(): str(v) for k, v in c.get("properties") or []}
            table = props.get("animationtable", "").lower()
            if table not in wanted:
                continue
            # the models retail's own objects draw with it: the model word and
            # the GeometryFile (a template names its model there)
            for m in (c.get("model"), props.get("geometryfile")):
                if m:
                    retail.setdefault(table, set()).add(str(m).lower())
    wrong = []
    for (table, m), layers in sorted(pairs.items()):
        mine = joints(m)
        theirs = {joints(x) for x in retail.get(table, ())} - {None}
        if _vehicle_class_table(retail.get(table, ()), theirs):
            continue
        if mine and theirs and not _skeleton_fits(mine, theirs):
            wrong.append(f"{m} with {table} (made for {', '.join(sorted(retail[table])[:2])}; in "
                         f"{', '.join(sorted(layers)[:3])})")
    if wrong:
        _risk(result,
            f"{len(wrong)} model(s) animated with a table made for another skeleton: {'; '.join(wrong[:8])}"
            f"{' and more' if len(wrong) > 8 else ''}. A table drives joints by their order in its own "
            f"skeleton; on a different one it moves the wrong bones (and may write past them). Use the table "
            f"the model's own characters use (its AnimationTable in the game's objects)")

def _vehicle_class_table(models, skeletons) -> bool:
    """0.613: a vehicles' table retail itself puts on skeletons that don't fit
    each other isn't bound to one (large_class on the Allied and the North
    Korean cargo trucks, door_rf their 13th and 16th joint; the big mod's
    control truck was flagged with it). Characters' tables are, whatever
    retail does (clubs_facecards on its face cards, joints from the 8th in
    another order, was where a mod's crashes were)."""
    return bool(models) and all("_veh_" in m for m in models) and any(
        not _skeleton_fits(a, {b}) and not _skeleton_fits(b, {a}) for a in skeletons for b in skeletons)


def _skeleton_fits(mine, theirs) -> bool:
    """A model's skeleton (joint names in order) suits a table made for the
    skeletons `theirs`: one of them exactly, or one of them with joints only
    added after its last (the table drives joints by index up to its own
    count, so the extra end joints just keep their pose; a mod's bartender
    copy with mafia_hum_bartender's k_glass after the 25 civilian joints).
    Fewer joints, or the same ones in another order, don't fit."""
    return any(mine[:len(t)] == t for t in theirs)

# Retail's streamed textures are at most 524,372 bytes but one (699,124).
BIG_TEXTURE = 524_372

def _warn_big_texture(result, where, size):
    """The game streams each texture through its main heap in one piece: on a
    full heap a gap that big may not be free, and the game then waits for memory
    forever (seen on a new map with a 1024x1024 texture)."""
    if size > BIG_TEXTURE:
        _risk(result,
            f"{where}: {size // 1024} KB built, more than any retail texture but one "
            f"({BIG_TEXTURE // 1024} KB); the game loads each texture through its main heap "
            "in one piece, and on a busy map that can freeze it waiting for memory. "
            "Halve its size if you can")

# A dense new map (2026-11-18): no freezes reported at 13.2 MB of listed
# textures; froze waiting for memory at 18-19 MB and at 24 MB.
MAP_TEXTURE_BUDGET = 14_000_000

def _map_texture_total(data, folder, result):
    """Report each new map's listed texture total, and warn past MAP_TEXTURE_BUDGET."""
    from .. import encounters
    maps = sorted(f.stem.lower() for f in (folder / "maps").glob("*.json")) if (folder / "maps").is_dir() else []
    LIST = name_hash("list")
    sizes = None
    for name in maps:
        body = data.find_added(name_hash(name), LIST)
        if body is None:
            continue
        if sizes is None:
            sizes = {}
            for a, r in data.records(texture.TEXTURE):
                if r.key not in sizes:
                    pending = data.replace.get(a, {}).get(r.ident)
                    sizes[r.key] = len(pending) if pending is not None else r.size
            for k, kind, _ in data.added():
                if kind == texture.TEXTURE:
                    sizes[k] = len(data.find_added(k, kind))
        names = {t.lower() for k, v in encounters.parse_list(body.decode("latin-1")).items()
                 if k.lower() == "texture" for t in v}
        total = sum(sizes.get(name_hash(t), 0) for t in names)
        result.changes.append(f"map {name}: its list loads {len(names)} textures, {total / 1e6:.1f} MB")
        if total > MAP_TEXTURE_BUDGET:
            _risk(result,
                f"maps/{name}.json: its list loads {total / 1e6:.1f} MB of textures. A big new map froze "
                f"waiting for memory at 18 MB and more and ran at 13 MB; keep a dense map under "
                f"{MAP_TEXTURE_BUDGET / 1e6:.0f} MB (smaller skins on vehicles seen only from afar)")


# names from the build's other parts (imported last: the parts use each other)
from ._base import (_risk, ARCHIVES, WORLD)  # noqa: E402
from .layers import (NEW_MAP_TEMPLATE_LAYERS)  # noqa: E402
