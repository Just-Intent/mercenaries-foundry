"""Encounter layers: objects, squads, traffic and a new map's edge walls.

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


def _world_index(data, archives):
    """Every world object in the game's archives, by name and (unnamed ones)
    by model, in archive order; built once per build, since scanning all
    objects takes seconds."""
    if getattr(data, "world_index", None) is None:
        from .. import find
        by_name, by_model = {}, {}
        for obj in find.objects(archives):
            if obj.get("name"):
                by_name.setdefault(obj["name"].lower(), []).append(obj)
            elif obj.get("model"):
                by_model.setdefault(obj["model"].lower(), []).append(obj)
        data.world_index = (by_name, by_model)
    return data.world_index

def _load_textures_with_map(data, map_name, textures):
    """A map's load list loads these textures too (ground layers added to its
    terrain: a texture from another map's ground isn't loaded otherwise)."""
    from ..missions import add_to_list
    LIST, key = name_hash("list"), name_hash(map_name)
    body = data.find_added(key, LIST)
    if body is not None:
        text = body.decode("latin-1")
        for t in textures:
            text = add_to_list(text, "texture", t)
        data.replace_added(key, LIST, text.encode("latin-1"))
        return
    for a, r in data.records(LIST):
        if r.key == key:
            text = data.current(a, r).decode("latin-1")
            new = text
            for t in textures:
                new = add_to_list(new, "texture", t)
            if new != text:
                data.set(a, r, new.encode("latin-1"))

def _trim_like_loads(data, more, own_layers):
    """What a new map copies from another map's list ("loads_like"), less
    what only that map's own layers draw: models that a game object names
    (its model or a property: ruin, wheels...) but no object outside those
    layers does now (after the mod's rules, so a vehicle a mod gives another
    model drops its old one), and textures that only those models draw (with
    each one's _nm), and textures only the shipped look of a model on the
    list drew (a mod replaced the model with one drawing others: its old
    textures and _nm). Models no object names (ones the code loads by name)
    and textures no model on the list draws (effects, interface, skies) stay.
    Returns (loads, "N models, M textures") or (loads, "") when nothing goes."""
    from .. import find, model as model_mod
    own = {name_hash(n) for n in own_layers}
    archives = [data.archive(n) for n in ARCHIVES if (data.dir / n).exists()]

    def names(obj):
        yield str(obj.get("model") or "").lower()
        for _, v in obj.get("properties") or []:
            yield str(v).lower()
    ever = {n for obj in find.objects(archives) for n in names(obj)}        # the game's objects, as shipped
    # what can be on the new map, as built: the shared template layers'
    # objects (spawned anywhere: by scripts, spawners, support, traffic) and
    # the mods' own layers; the game's other layers (other maps', missions',
    # with their own templates) bring their own lists
    now = set()
    for a, r in data.records(WORLD):
        if r.key not in own:
            for obj in world.iter_objects(data.current(a, r)):
                if str(obj.get("layer") or "").lower().startswith("template"):
                    now.update(names(obj))
    for recs in data.add.values():
        for key, kind, body in recs:
            if kind == WORLD and key not in own:
                for obj in world.iter_objects(body):
                    now.update(names(obj))
    mkey = next((k for k in more if k.lower() == "model"), None)
    tkey = next((k for k in more if k.lower() == "texture"), None)
    if not mkey:
        return more, ""
    gone = [m for m in more[mkey] if m.lower() in ever and m.lower() not in now]

    def draws(found):
        out = set()
        try:
            for p in model_mod.decode(*found()).pieces:
                out.add(p.texture)
                out.update(w for w in p.material if w)
        except (KeyError, ValueError, IndexError):
            return None
        return out
    gone_set = {m.lower() for m in gone}
    # textures the list's models drew as shipped, and those the kept ones (as
    # the mod built them: a replaced model may draw others) and the mod's own
    # models draw now; a texture only the first drew is the old look's
    shipped_draw, kept_draw = set(), set()
    for m in more[mkey]:
        shipped = draws(lambda: model_mod.find(archives, m))
        built = draws(lambda: data.built_model(m))
        if shipped is None or built is None:
            gone_set.discard(m.lower())            # can't tell what it draws: keep it and what it may draw
            kept_draw.update(shipped or ())
            kept_draw.update(built or ())
            continue
        shipped_draw.update(shipped)
        if m.lower() not in gone_set:
            kept_draw.update(built)
    for k, kind, _ in data.added():
        if kind == model.MODEL:
            body, seg = data.find_added(k, kind), data.find_added(k, model.SEGMENTS)
            if seg is not None:
                kept_draw.update(draws(lambda: (body, seg)) or ())
    only_old = shipped_draw - kept_draw
    out = dict(more)
    out[mkey] = [m for m in more[mkey] if m.lower() not in gone_set]
    n_tex = 0
    if tkey:
        def only_theirs(t):
            h = name_hash(t)
            return h in only_old or (t.lower().endswith("_nm") and name_hash(t[:-3]) in only_old
                                     and h not in kept_draw)
        out[tkey] = [t for t in more[tkey] if not only_theirs(t)]
        n_tex = len(more[tkey]) - len(out[tkey])
    n_mod = len(more[mkey]) - len(out[mkey])
    return out, f"{n_mod} models, {n_tex} textures" if n_mod or n_tex else ""

# The template layers the level loader (Level_Load, 0x184890) reads for every
# level, and the one a new map's own script loads (map_script): their
# templates are there already (tried in game on a big new map, 2026-11-18: a
# template_vehicles one spawned, a template_vehicles_ch3 one wasn't loaded).
LEVEL_TEMPLATE_LAYERS = ("template_weapons", "template_humans", "template_vehicles", "template_ruin", "template_misc")

NEW_MAP_TEMPLATE_LAYERS = LEVEL_TEMPLATE_LAYERS + ("template_vehicles_ch2",)

def _map_templates(data, name, wanted, where, rules=()):
    """maps/<name>.json "templates": copies of game templates, under their own
    names, in a layer of their own that loads with the map (<name>_templates),
    for templates a new map doesn't have: those in the chapter layers
    (template_vehicles_ch1, _ch3, _ch4) and missions' layers (the shared
    ones, NEW_MAP_TEMPLATE_LAYERS, load on every map). The world layer loader
    makes a template of any loaded object named template_* (it registers its
    properties and doesn't place it), so the copies spawn like the game's.
    They are copied as the build has them (with a mod's rules applied), with
    only their own loads (models, ruins, wheels, the textures those draw), and
    with the weapon, ammunition and crew templates they name that aren't in
    those shared layers. A listed template that is in them isn't copied
    (it's reported). Returns (layer, template names, shared ones listed,
    records, unused rules); layer and records are None when there's nothing
    to copy.

    An entry {"template": <game template>, "as": <new name>, "set": {...}}
    is a copy under a name of its own (template_...), with those properties
    (GeometryFile: the model it draws, a copied model of the mod's own), even
    of a template every map has: this map's own version of it, for its
    encounters and missions, leaving the game's alone.
    rules: objects rules with "map": <this map> (file, rule), applied to the
    copies they match (by "template" or "model"): changes on this map only;
    the ones that matched no copy come back (for a warning)."""
    from .. import encounters
    archives = [data.archive(n) for n in ARCHIVES if (data.dir / n).exists()]
    by_name, _ = _world_index(data, archives)
    always = {n.lower() for n in NEW_MAP_TEMPLATE_LAYERS}
    layer_docs, lists = {}, {}

    def source(t):
        """(layer, its inst) of template t as built: a shared template layer's first, else any layer's."""
        hits = [h for h in by_name.get(t.lower(), []) if t.lower().startswith("template_")]
        if not hits:
            raise ValueError(f"{where}: \"templates\": no game template named {t!r}")
        hits.sort(key=lambda h: not h["layer"].lower().startswith("template"))
        lay = hits[0]["layer"]
        if lay not in layer_docs:
            a, r = next((a, r) for a, r in data.records(WORLD) if r.key == name_hash(lay))
            layer_docs[lay] = world.to_json(data.current(a, r))
        inst = next(c for c in layer_docs[lay]["chunks"]
                    if c.get("tag") == "inst" and c.get("template", "").lower() == t.lower())
        return lay, inst

    def in_always(t):
        return any(h["layer"].lower() in always for h in by_name.get(t.lower(), []))

    specs = []
    for w in wanted:
        if isinstance(w, dict):
            t, as_, set_ = str(w.get("template") or ""), w.get("as"), w.get("set") or {}
            if not t:
                raise ValueError(f"{where}: \"templates\": an entry {{...}} names its game \"template\"")
            if as_ is not None:
                as_ = str(as_)
                if not re.fullmatch(r"template_[A-Za-z0-9_]+", as_):
                    raise ValueError(f"{where}: \"templates\": \"as\": {as_!r} isn't a template name "
                                     f"(template_ then letters, digits and _)")
                if by_name.get(as_.lower()):
                    raise ValueError(f"{where}: \"templates\": the game already has an object named {as_!r}")
            elif set_:
                raise ValueError(f"{where}: \"templates\": {t}: \"set\" needs \"as\", a name of its own "
                                 f"(the game's {t} stays as it is)")
            if not isinstance(set_, dict):
                raise ValueError(f"{where}: \"templates\": {t}: \"set\" is {{property: value}}")
            specs.append((t, as_, set_))
        else:
            specs.append((str(w), None, None))
    for t, _, _ in specs:
        source(t)                          # each must be a game template
    news = [a.lower() for _, a, _ in specs if a]
    if len(set(news)) != len(news):
        raise ValueError(f"{where}: \"templates\": two copies with the same \"as\"")
    shared = [t for t, a, _ in specs if not a and in_always(t)]
    todo = [(t, a, st) for t, a, st in specs if a or not in_always(t)]
    done, insts, loads = set(), [], {}
    used = [False] * len(rules)
    while todo:
        t, as_, set_ = todo.pop(0)
        if (as_ or t).lower() in done:
            continue
        done.add((as_ or t).lower())
        lay, inst = source(t)
        inst = copy.deepcopy(inst)
        if as_:
            inst["template"] = as_
        if set_:
            _apply_rule(inst, {"set": set_})
        for k, (fname, rule) in enumerate(rules):
            want = (rule.get("template") or rule.get("name") or "").lower()
            if want and want not in (t.lower(), (as_ or "").lower()):
                continue
            if rule.get("model") and str(inst.get("model") or "").lower() != rule["model"].lower():
                continue
            _apply_rule(inst, {"set": rule.get("set") or {}})
            used[k] = True
        insts.append(inst)
        if lay not in lists:
            hit = [(a, r) for a, r in data.records(name_hash("list")) if r.key == name_hash(lay)]
            body = data.current(*hit[0]) if hit else data.find_added(name_hash(lay), name_hash("list"))
            lists[lay] = encounters.parse_list(body.decode("latin-1")) if body else {}
        found = _object_loads({"model": inst.get("model"), "properties": inst.get("properties")},
                              lists[lay], archives)
        # and the models it draws by name (a mod's rule may give it ones its layer's list doesn't load)
        found.setdefault("model", []).extend(str(v) for k, v in inst.get("properties") or []
                                             if str(k).lower() in encounters.MODEL_PROPERTIES and v)
        for kind, names_ in found.items():
            have = loads.setdefault(kind, [])
            for n in names_:
                if n.lower() not in {h.lower() for h in have}:
                    have.append(n)
        # the templates it names (its weapons, its crew), unless every map has them
        for _, v in inst.get("properties") or []:
            v = str(v)
            if v.lower().startswith("template_") and v.lower() not in done and by_name.get(v.lower()) \
                    and not in_always(v):
                todo.append((v, None, None))
    unused = [r for r, u in zip(rules, used) if not u]
    if not insts:
        return None, [], shared, None, unused
    layer = f"{name}_templates"
    wdoc = {"format": world.FORMAT, "name": layer, "strings": [], "chunks": [
        {"tag": "NAME"}, {"tag": "TNAM", "hex": (name.upper().encode("ascii") + b"\0").hex()},
        {"tag": "INFO", "rest": "0000000000000000"}, {"tag": "TABL"}] + insts}
    sections = {"world": [layer]}
    for kind, names_ in loads.items():
        if kind.lower() not in encounters.LAYER_KINDS:
            sections.setdefault(kind, []).extend(names_)
    text = "".join(f"\n[{k}]\n\n" + "".join(f"load {n}\n" for n in sections[k]) for k in sorted(sections))
    return layer, [t["template"] for t in insts], shared, \
        {WORLD: world.from_json(wdoc), name_hash("list"): text.encode("latin-1")}, unused

def _object_loads(obj, full, archives):
    """What one object needs from a load list that loads much more (a map's):
    entries its model or properties name (its model, ruin model, animation
    table...), and the textures those models draw (by the texture hashes in
    their materials, with each one's _nm normal map)."""
    from .. import model as model_mod
    # an animationTable value names an animation table only: vehicles' are
    # named after their game model (a redrawn Abrams keeps "allies_veh_m1a2")
    props = obj.get("properties") or []
    anim = {str(v).lower() for k, v in props if str(k).lower() == "animationtable"}
    wanted = {str(obj.get("model") or "").lower()} | {str(v).lower() for k, v in props
                                                      if str(k).lower() != "animationtable"}
    out = {}
    for kind, names in full.items():
        if kind.lower() in ("texture", "terrain"):
            continue
        want = wanted | anim if kind.lower() == "animtable" else wanted
        keep = [n for n in names if n.lower() in want]
        if keep:
            out[kind] = keep
    hashes = set()
    for m in out.get("model", []):
        try:
            for p in model_mod.decode(*model_mod.find(archives, m)).pieces:
                hashes.add(p.texture)
                hashes.update(w for w in p.material if w)
        except (KeyError, ValueError, IndexError):
            continue
    tex = [n for n in full.get("texture", []) if name_hash(n) in hashes
           or (n.lower().endswith("_nm") and name_hash(n[:-3]) in hashes)]
    if tex:
        out["texture"] = tex
    return out

def _add_traffic(data, f, layer, doc, result):
    """A layer's "traffic" zones, declared in its map's level config (a loose
    DATAxbox file, like terrain surfaces)."""
    from .. import encounters, terrain_surfaces
    map_ = doc.get("map") or ""
    if map_.lower() in getattr(data, "new_maps", ()):
        # a mod's new map: its config is written later (the maps step), with these
        data.new_map_traffic = getattr(data, "new_map_traffic", {})
        zones = data.new_map_traffic.setdefault(map_.lower(), {})
        for zone, spec in doc["traffic"].items():
            if zone.lower() in (z.lower() for z in zones):
                raise ValueError(f"encounters/{f.name}: traffic zone {zone} is declared twice")
            encounters.add_traffic_zones("", {zone: spec})          # checks it as the config will
            zones[zone] = spec
        for zone in doc["traffic"]:
            if not encounters.zone_paths(doc, zone):
                result.warnings.append(f"encounters/{f.name}: traffic zone {zone} has no routes; name paths "
                                       f"t_{zone}_01 (vehicles) or p_{zone}_01 (people)")
        result.changes.append(f"layer {layer}: traffic zone{'s' if len(doc['traffic']) != 1 else ''} "
                              f"{', '.join(doc['traffic'])} declared in the new map {map_.lower()}'s config")
        return
    levels = data.dir / "levels.ini"
    config = terrain_surfaces.level_config(levels.read_text(encoding="latin-1"), map_) if levels.exists() else None
    if not config or not (data.dir / config).exists():
        raise ValueError(f"encounters/{f.name}: traffic needs the layer's \"map\" to be a level (e.g. SW); "
                         f"no level config for {map_!r}")
    path = "DATAxbox/" + config.replace("\\", "/")
    ini = data.files[path].decode("latin-1") if path in data.files else \
        (data.dir / config).read_bytes().decode("latin-1")
    try:
        ini = encounters.add_traffic_zones(ini, doc["traffic"])
    except ValueError as err:
        raise ValueError(f"encounters/{f.name}: {err}") from err
    data.files[path] = ini.encode("latin-1")
    for zone in doc["traffic"]:
        routes = encounters.zone_paths(doc, zone)
        if not routes:
            result.warnings.append(f"encounters/{f.name}: traffic zone {zone} has no routes; name paths "
                                   f"t_{zone}_01 (vehicles) or p_{zone}_01 (people)")
    result.changes.append(f"layer {layer}: traffic zone{'s' if len(doc['traffic']) != 1 else ''} "
                          f"{', '.join(doc['traffic'])} declared in {config}")

def _apply_encounters(data, folder, result):
    """encounters/<layer>.json: a new world layer (objects, encounter, list)."""
    from .. import encounters, find
    files = sorted((folder / "encounters").glob("*.json")) if (folder / "encounters").is_dir() else []
    # A mission giver placed on the map stands in a layer of its own that
    # loads with the map: copied from its template (with the template's
    # model and texture loads), so any character works, even one whose
    # template lives in a mission's layer the game loads only then.
    givers = []
    mission_docs = {}            # mission id -> its file (for squads that appear later: "waves")
    for mf in sorted((folder / "missions").glob("*.json")) if (folder / "missions").is_dir() else []:
        mdoc = _doc(mf)
        mission_docs[mf.stem.lower()] = mdoc
        c = mdoc.get("contact")
        if isinstance(c, dict) and c.get("position"):
            from .. import missions as _ms
            map_, faction, _ = _ms.parse_id(mf.stem.lower())
            map_ = _ms.play_map(mf.stem.lower(), mdoc) or map_        # played on a new map: it stands there
            if c.get("map"):
                map_ = str(c["map"]).lower()                           # 0.395: or on the map its "contact" names
            givers.append((f"{mf.stem.lower()}_giver", {
                "map": map_.upper(), "load": "map",
                "objects": [{"from": c.get("template") or f"template_{faction}_bouncer",
                             "name": _ms.contact_actor(mf.stem.lower()),
                             "position": [float(v) for v in c["position"]], "yaw": float(c.get("heading", 0))}]}))
        if mdoc.get("ending"):                       # 0.624: its helicopter and path, read by the ending itself
            from .. import ending as _end, missions as _ms
            try:
                e = _end.parse(mdoc["ending"])
            except ValueError as err:
                raise ValueError(f"missions/{mf.name}: {err}") from None
            givers.append(_end.layer(mf.stem.lower(), e, _ms.play_map(mf.stem.lower(), mdoc)
                                     or _ms.parse_id(mf.stem.lower())[0]))
    # 0.397: side contracts (challenges/<id>.json): their locations' layers
    from .. import challenges as _chal
    new_maps_ = {f.stem.lower() for f in (folder / "maps").glob("*.json")} if (folder / "maps").is_dir() else set()
    data.challenges = getattr(data, "challenges", [])
    cdir = folder / "challenges"
    for cf in sorted(cdir.glob("*.json")) if cdir.is_dir() else []:
        ch = _chal.parse(f"challenges/{cf.name}", cf.stem.lower(), _doc(cf), new_maps_)
        if any(o["name"] == ch["name"] for o in data.challenges):
            raise ValueError(f"challenges/{cf.name}: {ch['name']} twice")
        data.challenges.append(ch)
        givers.append(_chal.layer(ch))
    if not files and not givers and not any((folder / "maps").glob("*.json")):
        return                  # (maps: their travel pilots and HQ guards are layers too)
    archives = [data.archive(n) for n in ARCHIVES if (data.dir / n).exists()]
    existing = {r.key for _, r in data.records(WORLD)}
    layers = {}

    current_map = [""]
    by_name, by_model = _world_index(data, archives)
    # a new map's own templates ("templates" {"template", "as", "set"}): built
    # in the maps step, after this one, so an object copied from one here is
    # its game template with the copy's properties, under the copy's name
    aliases = {}
    for mf in sorted((folder / "maps").glob("*.json")) if (folder / "maps").is_dir() else []:
        try:
            tdoc = _map_doc(mf)
        except ValueError:
            continue
        for t in tdoc.get("templates") or []:
            if isinstance(t, dict) and t.get("as") and t.get("template"):
                aliases[str(t["as"]).lower()] = (str(t["as"]), str(t["template"]), t.get("set") or {})

    # 0.473: a map's "ai" "hibernation", for every layer on it without its own
    map_hibernation = {}
    for mf in sorted((folder / "maps").glob("*.json")) if (folder / "maps").is_dir() else []:
        try:
            ai = _map_doc(mf).get("ai")
        except ValueError:
            continue
        if isinstance(ai, dict) and ai.get("hibernation") is not None:
            map_hibernation[mf.stem.lower()] = ai["hibernation"]

    def with_map_hibernation(d):
        m = str(d.get("map") or "").lower()
        if m in map_hibernation and "_map_hibernation" not in d:
            d = dict(d, _map_hibernation=map_hibernation[m])
        return d

    def source_hit(name):
        """The object to copy: a named one, or for "model:<model>" the first
        unnamed scenery object with that model (preferring this map's layers)."""
        if name.lower() in aliases and not by_name.get(name.lower()):
            return source_hit(aliases[name.lower()][1])
        if name.lower().startswith("model:"):
            m = name[6:]
            hits = sorted(by_model.get(m.lower(), []),
                          key=lambda h: not h["layer"].lower().startswith(current_map[0]))
            if not hits:
                raise ValueError(f"no world object with model {m!r} to copy")
        else:
            hits = by_name.get(name.lower(), [])
            if not hits:
                raise ValueError(f"no world object named {name!r} to copy")
        return hits[0]

    def find_source(name):
        if name.lower() in aliases and not by_name.get(name.lower()):
            as_, base, set_ = aliases[name.lower()]
            inst = copy.deepcopy(find_source(base))
            inst["template"] = as_
            if set_:
                _apply_rule(inst, {"set": set_})
            return inst
        hit = source_hit(name)
        layer = hit["layer"]
        if layer not in layers:
            a, r = next((a, r) for a, r in data.records(WORLD) if r.key == name_hash(layer))
            layers[layer] = world.to_json(data.current(a, r))
        insts = [c for c in layers[layer]["chunks"] if c.get("tag") == "inst"]
        if name.lower().startswith("model:"):
            return insts[hit["index"]]
        return next(c for c in insts if c.get("template", "").lower() == name.lower())

    lists = {}

    map_keys = {r.key for _, r in data.records(name_hash("Terrain"))}

    def source_loads(name):
        if name.lower() in aliases and not by_name.get(name.lower()):
            as_, base, set_ = aliases[name.lower()]
            loads = {k: list(v) for k, v in source_loads(base).items()}
            # the models its "set" gives it (a copied character's, ...)
            for k, v in set_.items():
                if str(k).lower() in encounters.MODEL_PROPERTIES and v and \
                        str(v).lower() not in {m.lower() for m in loads.get("model", [])}:
                    loads.setdefault("model", []).append(str(v))
            return loads
        obj = source_hit(name)
        layer = obj["layer"]
        if layer not in lists:
            hit = [(a, r) for a, r in data.records(name_hash("list")) if r.key == name_hash(layer)]
            lists[layer] = encounters.parse_list(data.current(*hit[0]).decode("latin-1")) if hit else {}
        if name_hash(layer) in map_keys or str(layer).lower().startswith("template_hq-"):
            # a map's own layer (sw, nw): its list loads the whole map, terrain
            # and all; and an HQ's briefing templates (template_hq-<faction>)
            # load its whole room. Take only what this object needs (0.237's
            # exit cubes brought the allies' whole HQ to a new map, four times, and
            # the game crashed drawing on arrival)
            return _object_loads(obj, lists[layer], archives)
        return lists[layer]

    # 0.509: an actor and a boundary, path or region of the same name: the
    # game finds one of them by that name, not always the one meant
    # (a vehicle named after its own path is retail's way, allies2_tank01: a warning)
    clashes = encounters.name_clashes({f"encounters/{f.name}": _doc(f) for f in files})
    zones_ = [c for c in clashes if "boundary in" in c or "region in" in c]
    if zones_:
        raise ValueError("names used by an actor and by a zone (the game finds the zone for the actor's name, "
                         "so a script asking for the actor gets the zone; rename one): " + "; ".join(zones_))
    for c in clashes:
        result.warnings.append(f"an actor and a path share a name: {c} (fine for a vehicle given its own path, "
                               f"as retail's allies2_tank01)")
    for f in files:
        layer = f.stem
        if name_hash(layer) in existing:
            raise ValueError(f"encounters/{f.name}: the game already has a layer named {layer!r}")
        doc = _doc(f)
        named = len(encounters.member_names(doc)) - len(encounters.unnamed_names(doc))
        if named > MAX_LAYER_NAMES:
            raise ValueError(
                f"encounters/{f.name}: {named} named objects; the game's named-object table holds 2048 in all "
                f"(its own layers use over a thousand) and a full one hangs the game while the layer loads. "
                f"For scenery add \"unnamed\": true to the layer (its objects then have no names in game), "
                f"and \"unnamed_members\": true for its squads' people")
        current_map[0] = (doc.get("map") or "").lower()
        if layer.lower() in mission_docs:
            # 0.479: a defend objective's "post" as a point: its marker here
            # (retail's journalist's filming spot, run to with MoveToActor)
            from .. import missions as _ms
            posts = _ms.post_markers(layer.lower(), mission_docs[layer.lower()])
            # 0.522: and each drop's marker at its path's last node (its fallback when the path stalls)
            posts += _ms.drop_markers(layer.lower(), mission_docs[layer.lower()], doc.get("paths"))
            # 0.578: and each parking follow's marker, moved behind its target as its vehicles come in
            posts += _ms.follow_markers(layer.lower(), mission_docs[layer.lower()], doc)
            # 0.608: and the one its wedged runners are sent back to
            posts += _ms.back_markers(layer.lower(), mission_docs[layer.lower()], doc)
            # 0.592: named whatever the layer says: an "unnamed" one's was written without
            # its name (Lifeline), so the script never found it and drove at the player
            posts = [dict(p, named=True) for p in posts]
            if posts:
                doc = dict(doc, objects=list(doc.get("objects") or []) + posts)
        if layer.lower() in mission_docs and mission_docs[layer.lower()].get("waves"):
            # a mission's squads that appear later go in layers of their own
            from .. import missions as _ms
            doc, waves = _ms.split_waves(layer.lower(), mission_docs[layer.lower()], doc)
            for wl, wdoc in waves:
                if "hibernation" in doc and "hibernation" not in wdoc:
                    wdoc = dict(wdoc, hibernation=doc["hibernation"])
                wdoc = with_map_hibernation(wdoc)
                if name_hash(wl) in existing:
                    raise ValueError(f"the game already has a layer named {wl!r} (for a squad that appears later)")
                for kind, body in encounters.build(wl, wdoc, find_source, source_loads).items():
                    data.new("assets.dsk", name_hash(wl), kind, body)
                who = (wdoc["encounters"][0]["squads"][0]["name"] if wdoc.get("encounters")
                       else ", ".join(str(o.get("name")) for o in wdoc.get("objects") or []))
                result.changes.append(f"layer {wl}: {who}, which appears later in mission {layer}")
        records = encounters.build(layer, with_map_hibernation(doc), find_source, source_loads)
        for kind, body in records.items():
            data.new("assets.dsk", name_hash(layer), kind, body)
        if doc.get("traffic"):
            _add_traffic(data, f, layer, doc, result)
        if doc.get("load"):
            if doc["load"] != "map":
                raise ValueError(f"encounters/{f.name}: \"load\" is \"map\" (load with its map in free roam)")
            from .. import missions
            m = (doc.get("map") or "").lower()
            if m in getattr(data, "new_maps", ()):
                # a mod's new map: its master script loads the layer (_apply_maps)
                data.new_map_layers = getattr(data, "new_map_layers", {})
                data.new_map_layers.setdefault(m, []).append(layer)
                # "until" / "after": a contract (its id) ends or begins the layer
                # (an outpost that changes hands with a face card's contract)
                gate = {}
                for k in ("until", "after"):
                    v = doc.get(k)
                    if v is None:
                        continue
                    if not isinstance(v, str) or not re.fullmatch(r"[A-Za-z0-9_]+", v):
                        raise ValueError(f"encounters/{f.name}: \"{k}\" names a contract (its id, like sw_sk22)")
                    gate[k] = v.lower()
                if gate:
                    # (an "unnamed" layer's plain objects, and "unnamed_members"
                    # people, have no names to remove)
                    plain = encounters.unnamed_names(doc)
                    if plain and doc.get("until"):
                        result.warnings.append(
                            f"encounters/{f.name}: {len(plain)} objects without names stay when "
                            f"{doc['until']} ends (a gate removes by name) until the map loads again: "
                            f"give those that must go \"named\": true")
                    gate["names"] = [n for n in encounters.member_names(doc) if n not in plain]
                    gate["zones"] = sorted((doc.get("boundaries") or {}).keys())
                    data.layer_gates = getattr(data, "layer_gates", {})
                    data.layer_gates[layer.lower()] = gate
            elif m not in missions.FREE_ROAM_MAPS:
                result.warnings.append(f"encounters/{f.name}: \"load\": \"map\" works on the free-roam maps "
                                       f"({', '.join(missions.FREE_ROAM_MAPS).upper()}), not {m.upper() or 'no map'}; "
                                       f"load this layer from a script")
            else:
                gone = encounters.unnamed_names(doc)
                names = [n for n in encounters.member_names(doc) if n not in gone]
                data.map_layers = getattr(data, "map_layers", []) + [
                    {"map": m, "layer": layer, "check": names[0] if names else None}]
        n = len(encounters.member_names(doc))
        loads = (f"loads with the {(doc.get('map') or '').upper()} map in free roam" if doc.get("load") == "map"
                 and (doc.get("map") or "").lower() in ("sw", "nw")
                 else f"loads with the new map {(doc.get('map') or '').lower()} (its master script)"
                 if doc.get("load") == "map" and (doc.get("map") or "").lower() in getattr(data, "new_maps", ())
                 else f"load it from a script with Utility_ReadLevelFile('{layer}')")
        result.changes.append(f"layer {layer}: {n} objects, {len(doc.get('encounters', []))} encounters ({loads})")
    for layer, doc in givers:
        if name_hash(layer) in existing:
            raise ValueError(f"the game already has a layer named {layer!r} (for a mission giver)")
        current_map[0] = doc["map"].lower()
        try:
            records = encounters.build(layer, doc, find_source, source_loads)
        except ValueError as e:
            raise ValueError(f"missions/{layer.rsplit('_', 1)[0]}.json: the "
                             f"{'ending' if layer.endswith('_ending') else 'mission giver'}: {e}") from None
        for kind, body in records.items():
            data.new("assets.dsk", name_hash(layer), kind, body)
        if layer.endswith("_ending"):
            result.changes.append(f"layer {layer}: the ending's helicopter, a copy of {doc['objects'][0]['from']}, and its "
                                  f"path of {len(doc['paths']['foundry_ending_path']['points'])} points (read as the ending starts)")
            continue
        if doc["map"].lower() in ("sw", "nw"):
            data.map_layers = getattr(data, "map_layers", []) + [
                {"map": doc["map"].lower(), "layer": layer, "check": doc["objects"][0]["name"]}]
        else:                    # on a mod's new map: its own script loads it
            data.new_map_layers = getattr(data, "new_map_layers", {})
            data.new_map_layers.setdefault(doc["map"].lower(), []).append(layer)
        what = (f"side contract {layer}'s {len(doc['objects'])} locations" if "_challenge_" in layer
                else f"the mission giver, a copy of {doc['objects'][0]['from']}")
        result.changes.append(f"layer {layer}: {what} (loads with the {doc['map']} map in free roam)")
    # Travel pilots for the mod's new maps (maps/<name>.json "travel" and
    # "return"): each in a layer of its own that loads with its map.
    for layer, map_, obj in _travel_pilots(data, folder, result):
        if name_hash(layer) in existing:
            raise ValueError(f"the game already has a layer named {layer!r} (for a travel pilot)")
        current_map[0] = map_
        doc = {"map": map_.upper(), "objects": [obj]}
        try:
            records = encounters.build(layer, doc, find_source, source_loads)
        except ValueError as e:
            raise ValueError(f"maps: the travel pilot {obj['name']}: {e}") from None
        for kind, body in records.items():
            data.new("assets.dsk", name_hash(layer), kind, body)
        if map_ in ("sw", "nw"):
            data.map_layers = getattr(data, "map_layers", []) + [{"map": map_, "layer": layer, "check": obj["name"]}]
        else:
            data.new_map_layers = getattr(data, "new_map_layers", {})
            data.new_map_layers.setdefault(map_, []).append(layer)
    # Walls round a new map's edge (maps/<name>.json "edge": "wall", the
    # default): a layer of its own that loads with the map.
    for layer, map_, doc in _edge_walls(data, folder, result):
        if name_hash(layer) in existing:
            raise ValueError(f"the game already has a layer named {layer!r} (for the map's edge)")
        current_map[0] = map_
        records = encounters.build(layer, doc, find_source, source_loads)
        for kind, body in records.items():
            data.new("assets.dsk", name_hash(layer), kind, body)
        data.new_map_layers = getattr(data, "new_map_layers", {})
        data.new_map_layers.setdefault(map_, []).append(layer)
        result.changes.append(f"layer {layer}: {len(doc['objects'])} invisible walls round the map's edge")

# A new map's edge: retail maps (all 512 cells or fewer) end in sea and
# mountains; a new one ends at its terrain's edge, which the player could walk
# or drive off. Invisible walls stand along it: copies of an indestructible
# rock (EDGE_ROCK) drawn as EDGE_MODEL, a collision box and no visible
# triangles, every EDGE_STEP m (a static's collision comes with its model,
# which streams in by distance, so many short walls rather than four long).
EDGE_MODEL = "foundry_edge_wall"

EDGE_ROCK = "summer_env_rock02"

EDGE_STEP = 128.0

EDGE_HALF = (EDGE_STEP / 2 + 2.0, 400.0, 2.0)     # along, up, across (m)

EDGE_CENTRE_Y = 150.0                             # -250 m to 550 m

def _edge_wall_model(data):
    """Add EDGE_MODEL once: retail's global_invisible (one small cube) with
    its triangles collapsed to a point and one box shape (flags 7: solid,
    hit by bullets, blocks sight) EDGE_HALF in size."""
    from .. import collision
    key = name_hash(EDGE_MODEL)
    if data.find_added(key, model.MODEL) is not None:
        return
    mr, sr = data.built_model("global_invisible")
    mr = model.renamed(mr, EDGE_MODEL)
    m = model.decode(mr, sr)
    text, _ = model.to_obj(m, 0)
    text = re.sub(r"(?m)^v .*$", "v 0 0 0", text)
    mr, sr, _ = model_import.import_obj(mr, sr, text, collision=False)
    joint = name_hash(m.joints[0].name)
    sr = collision.add_segments_box_block(sr, 7, joint, [((0.0, EDGE_CENTRE_Y, 0.0), EDGE_HALF)])
    data.new("streamed.dsk", key, model.MODEL, mr)
    data.new("streamed.dsk", key, model.SEGMENTS, sr)

def edge_wall_positions(size, spacing=8.0):
    """[(x, z, yaw)] for walls along a size-cell map's edge, each just
    outside it (its inner face on the edge). The terrain spans x from
    -size*spacing/2 to size*spacing/2 - spacing and z from -(size*spacing/2 -
    spacing) to size*spacing/2 (the game's own offsets, terrain.py)."""
    half = size * spacing / 2
    x0, x1, z0, z1 = -half, half - spacing, -(half - spacing), half
    t = EDGE_HALF[2]
    out = []
    n = max(1, math.ceil((x1 - x0) / EDGE_STEP))
    for i in range(n):
        x = x0 + (i + 0.5) * (x1 - x0) / n
        out += [(x, z0 - t, 0.0), (x, z1 + t, 0.0)]
    n = max(1, math.ceil((z1 - z0) / EDGE_STEP))
    for i in range(n):
        z = z0 + (i + 0.5) * (z1 - z0) / n
        out += [(x0 - t, z, 90.0), (x1 + t, z, 90.0)]
    return out

def _edge_walls(data, folder, result):
    """(layer, map, layer doc) for each of this mod's new maps with walls round its edge."""
    out = []
    mdir = folder / "maps"
    for mf in sorted(mdir.glob("*.json")) if mdir.is_dir() else []:
        mdoc = _map_doc(mf)
        edge = mdoc.get("edge", "wall")
        if edge in (False, "none", "open"):
            continue
        if edge not in (True, "wall"):
            raise ValueError(f"maps/{mf.name}: \"edge\" is \"wall\" (the default) or \"open\", not {edge!r}")
        name = mf.stem.lower()
        size = int(mdoc.get("size") or _source_terrain_size(data, mdoc.get("from") or "blank"))
        try:
            _edge_wall_model(data)
        except KeyError:
            result.warnings.append(f"maps/{mf.name}: no walls at the map's edge (the game data has no "
                                   f"global_invisible model to make them from)")
            continue
        if not any(r.key == name_hash(EDGE_ROCK) for _, r in data.records(model.MODEL)):
            result.warnings.append(f"maps/{mf.name}: no walls at the map's edge (the game data has no {EDGE_ROCK})")
            continue
        objects = [{"from": f"model:{EDGE_ROCK}", "name": f"{name}_edge{i}", "position": [round(x, 2), 0.0, round(z, 2)],
                    "yaw": yaw, "set": {"GeometryFile": EDGE_MODEL}}
                   for i, (x, z, yaw) in enumerate(edge_wall_positions(size))]
        out.append((f"{name}_edge", name, {"map": name.upper(), "load": "map", "unnamed": True, "objects": objects}))
    return out

def _source_terrain_size(data, source):
    from .. import terrain as _terrain
    hit = next(((a, r) for a, r in data.records(name_hash("Terrain")) if r.key == name_hash(source)), None)
    try:
        return _terrain.parse_info(_terrain.tern_chunks(data.peek(*hit))[b"INFO"])["size"]
    except (TypeError, KeyError, ValueError, struct.error):
        return 512


# names from the build's other parts (imported last: the parts use each other)
from ._base import (ARCHIVES, MAX_LAYER_NAMES, WORLD)  # noqa: E402
from .objects import (_apply_rule, _doc, _map_doc)  # noqa: E402
from .contracts import (_travel_pilots)  # noqa: E402
