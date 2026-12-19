"""Object rules (set, move, copy, remove) and placed objects.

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


ACTIONS = ("set", "move", "position", "turn", "copy", "remove")

_COPIES = {}      # maps/<map>.json path -> (mtime, {game template (lower): its copy})

def map_copies(map_file):
    """0.441: maps/<map>.json "use_copies": the map's template copies its
    missions, encounters and challenges name in place of the game's templates.
    true: each copy named template_<map>_<rest> stands for template_<rest>
    (as a mod's tools name them); or {"template_nk_soldier":
    "template_mymod_nk_soldier", ...}. {} when the map has no such rule."""
    try:
        mtime = map_file.stat().st_mtime
    except OSError:
        return {}
    hit = _COPIES.get(str(map_file))
    if hit and hit[0] == mtime:
        return hit[1]
    doc = json.loads(map_file.read_text(encoding="utf-8"))
    rule, out = doc.get("use_copies"), {}
    copies = {str(t.get("as")).lower(): t for t in doc.get("templates") or [] if isinstance(t, dict) and t.get("as")}
    if rule is True:
        head = f"template_{map_file.stem.lower()}_"
        for as_, t in copies.items():
            if as_.startswith(head) and str(t.get("template", "")).lower() == "template_" + as_[len(head):]:
                out[str(t["template"]).lower()] = t["as"]
    elif isinstance(rule, dict):
        for base, copy in rule.items():
            if str(copy).lower() not in copies:
                raise ValueError(f"maps/{map_file.name}: \"use_copies\" names {copy!r}, which isn't one of its \"templates\" copies")
            out[str(base).lower()] = copy
    elif rule not in (None, False):
        raise ValueError(f"maps/{map_file.name}: \"use_copies\" is true or {{game template: its copy}}")
    _COPIES[str(map_file)] = (mtime, out)
    return out

def use_copies(doc, rename):
    """doc with every string naming a game template in `rename` naming its copy."""
    if isinstance(doc, dict):
        return {k: use_copies(v, rename) for k, v in doc.items()}
    if isinstance(doc, list):
        return [use_copies(v, rename) for v in doc]
    if isinstance(doc, str) and doc[:9].lower() == "template_":
        return rename.get(doc.lower(), doc)
    return doc

def _doc(f):
    """A mod's missions/, encounters/ or challenges/ file, its game templates
    swapped for its map's copies where the map says "use_copies" (0.441)."""
    doc = json.loads(f.read_text(encoding="utf-8"))
    if isinstance(doc, dict) and doc.get("map") and f.parent.name in ("missions", "encounters", "challenges"):
        rename = map_copies(f.parent.parent / "maps" / f"{str(doc['map']).lower()}.json")
        if rename:
            doc = use_copies(doc, rename)
    return doc

def _rules(folder, skip=()):
    for f in sorted((folder / "objects").glob("*.json")):
        if f.name in skip:
            continue
        doc = json.loads(f.read_text(encoding="utf-8"))
        for rule in doc if isinstance(doc, list) else [doc]:
            if not isinstance(rule, dict) or not any(k in rule for k in ACTIONS):
                raise ValueError(f"{f.name}: each rule needs one of {', '.join(ACTIONS)} (a mod made with a "
                                 f"newer toolkit may use actions this one doesn't know)")
            if "set" in rule and not isinstance(rule["set"], dict):
                raise ValueError(f"{f.name}: \"set\" must be an object of property -> value")
            if not (rule.get("name") or rule.get("template") or rule.get("model") or rule.get("near")):
                raise ValueError(f"{f.name}: each rule needs a \"name\", \"model\" or \"near\" to match")
            if "near" in rule and (not isinstance(rule["near"], list) or len(rule["near"]) != 3):
                raise ValueError(f"{f.name}: \"near\" must be [x, y, z]")
            if rule.get("remove") and any(k in rule for k in ("set", "move", "position", "turn", "copy")):
                raise ValueError(f"{f.name}: a \"remove\" rule can't also change or copy the object")
            if "map" in rule and not (isinstance(rule["map"], str) and rule["map"].strip()):
                raise ValueError(f"{f.name}: \"map\" names a map (\"sw\", or a mod's new map)")
            if rule.get("copy") and not rule.get("as"):
                raise ValueError(f"{f.name}: \"copy\" needs \"as\", the new object's name")
            for key in ("move", "position"):
                if key in rule and (not isinstance(rule[key], list) or len(rule[key]) != 3):
                    raise ValueError(f"{f.name}: \"{key}\" must be [x, y, z]")
            yield f.name, rule

def _turn(rotation, degrees):
    """Rotate an object's axes (rotation rows) about the vertical (Y) axis."""
    a = math.radians(degrees)
    c, s = math.cos(a), math.sin(a)
    return [[r[0] * c + r[2] * s, r[1], -r[0] * s + r[2] * c] for r in rotation]

MEDEVAC_LOC = "loc_medevac-"


def medevac_acts(medevac, where):
    """0.481: maps json "medevac" as {"position", "heading"?} or, by act, a
    list of them with "after"/"until" (a contract id: from its completion /
    until it), the first whose condition holds wins (as the Deck's acts).
    Returns (the default spot: loc_playerstart, moved there; [(location name,
    spot, after, until)] for the others, loc_medevac-<n>). The default is the
    last entry without a condition (else the last)."""
    if not medevac:
        return None, []
    if isinstance(medevac, dict):
        return medevac, []
    if not isinstance(medevac, list) or not all(isinstance(m, dict) for m in medevac):
        raise ValueError(f"{where}: \"medevac\" is {{\"position\", \"heading\"?}} or a list of them with "
                         f"\"after\"/\"until\" (a contract id)")
    for k, m in enumerate(medevac, 1):
        for key in ("after", "until"):
            if m.get(key) is not None and not (isinstance(m[key], str) and m[key]):
                raise ValueError(f"{where}: \"medevac\" {k}: \"{key}\" is a contract id")
    plain = [k for k, m in enumerate(medevac) if not m.get("after") and not m.get("until")]
    d = plain[-1] if plain else len(medevac) - 1
    acts = []
    for k, m in enumerate(medevac):
        if k != d:
            acts.append((f"{MEDEVAC_LOC}{k + 1}", m, (m.get("after") or "").lower() or None,
                         (m.get("until") or "").lower() or None))
    return medevac[d], acts


def check_spawn_points(medevac, hq_respawn, where):
    """maps json "medevac" and "hq_respawn" checked (the editor checks with
    this too); returns hq_respawn ({} if none)."""
    from .. import missions

    def checked(spot, what):
        if not isinstance(spot, dict) or not isinstance(spot.get("position"), (list, tuple)) \
                or len(spot["position"]) != 3:
            raise ValueError(f"{where}: {what} is {{\"position\": [x, y, z], \"heading\"?: degrees}}")
        return spot
    default, acts = medevac_acts(medevac, where)
    if default:
        checked(default, "\"medevac\"")
    for name, spot, _, _ in acts:
        checked(spot, f"\"medevac\" ({name})")
    hq_respawn = hq_respawn or {}
    if not isinstance(hq_respawn, dict):
        raise ValueError(f"{where}: \"hq_respawn\" is {{faction: {{\"position\", \"heading\"?}}}}")
    for f, spot in hq_respawn.items():
        if f not in missions.HQ_FACTIONS:
            raise ValueError(f"{where}: \"hq_respawn\": a faction is one of {', '.join(missions.HQ_FACTIONS)}")
        checked(spot, f"\"hq_respawn\" {f}")
    return hq_respawn

# 0.395: maps json "like": <another of the mod's new maps>: a mission map of
# that one's (retail's ace contracts' maps), sharing these of its settings
# (its own given win) and its template copies (<like>_templates, loaded
# there); its load list loads what the other's does, its moods are the
# other's, and a contract played there goes back to the other after
# ("after_mission").
LIKE_KEYS = ("template_overrides", "hud_textures", "relations", "own_moods", "collateral_fines", "allied_fines",
             "any_captive", "ai", "player", "civilian_deaths", "music")

def _map_doc(path):
    """A maps/<name>.json, with "like"'s settings filled in ("_like": that
    map's doc)."""
    doc = json.loads(path.read_text(encoding="utf-8"))
    like = doc.get("like")
    if like is None or not isinstance(doc, dict):
        return doc
    where = f"maps/{path.name}"
    if not isinstance(like, str) or not re.fullmatch(r"[A-Za-z0-9_]+", like) or like.lower() == path.stem.lower():
        raise ValueError(f"{where}: \"like\" names another of the mod's new maps (maps/<name>.json)")
    pf = next((f for f in path.parent.glob("*.json") if f.stem.lower() == like.lower()), None)
    if pf is None:
        raise ValueError(f"{where}: \"like\": no maps/{like}.json in the mod")
    parent = json.loads(pf.read_text(encoding="utf-8"))
    if parent.get("like"):
        raise ValueError(f"{where}: \"like\": {like} is itself \"like\" another map; name that one")
    out = dict(doc)
    for k in LIKE_KEYS:
        if k not in out and k in parent:
            out[k] = parent[k]
    out["_like"] = {"name": pf.stem.lower(), "doc": parent}
    return out

def _after_mission(where, name, doc):
    """(map, {faction: (x, y, z, yaw)}, default) for a "like" map's
    "after_mission": where a contract played there sends the player when it
    closes (done, failed, abandoned). Default: the other map, at the
    contract's faction's "hq_respawn" there (its "return_to" HQ, as retail's
    aces put you back on the main map), else its "medevac" or "start"."""
    from ..missions import player_yaw
    like = doc.get("_like")
    am = doc.get("after_mission")
    if not like and not am:
        return None
    if am is not None and not isinstance(am, dict):
        raise ValueError(f"{where}: \"after_mission\" is {{\"to\"?, \"position\"?, \"heading\"?}}")
    am = am or {}
    to = str(am.get("to") or (like or {}).get("name") or "").lower()
    if not to:
        raise ValueError(f"{where}: \"after_mission\" needs \"to\" (a map), or give the map \"like\"")
    pdoc = (like or {}).get("doc") if like and like["name"] == to else {}

    def spot(v):
        pos = [float(x) for x in (v or {}).get("position") or []]
        if len(pos) != 3:
            return None
        return (*pos, player_yaw((v or {}).get("heading")))
    by = {}
    for f, v in ((pdoc or {}).get("hq_respawn") or {}).items():
        at = spot(v)
        if at:
            by[str(f).lower()] = at
    default = spot(am) or spot(medevac_acts((pdoc or {}).get("medevac"), where)[0]) \
        or spot((pdoc or {}).get("start"))
    if am.get("position"):
        by = {}                      # one place for every contract
    if not default and not by:
        raise ValueError(f"{where}: \"after_mission\": give \"position\" (where on {to} the player goes back to)")
    return to, by, default

def _move_player_start(body, medevac, where, hq_respawn=None):
    """maps json "medevac": {"position", "heading"?}: where the player is put
    back on the map. The game respawns the player (a medevac from the pause
    menu, a contract given up after dying, free roam starting) at the
    location scribble memory's PlayerStartLocationName names, which retail's
    scripts set to 'loc_playerstart' (on SW the Allied MASH). A new map's
    copy of its source's world has the source's loc_playerstart (blank's at
    about -73, 20, -70); this moves it. heading: placed objects' yaw (0
    along +z).
    hq_respawn ({faction: {"position", "heading"?}}): locations
    loc_hq-<faction>-respawn, where a contract accepted from that faction
    respawns the player after a death (retail's scripts set
    PlayerStartLocationName to it while a contract runs). Copies of
    loc_playerstart, added after the layer's other objects (saves know
    objects by their place in the layer)."""
    hq_respawn = check_spawn_points(medevac, hq_respawn, where)
    doc = world.to_json(body)
    found = []

    def walk(n):
        if isinstance(n, dict):
            if n.get("tag") == "inst" and str(n.get("template") or "").lower() == "loc_playerstart":
                found.append(n)
            for v in n.values():
                walk(v)
        elif isinstance(n, list):
            for v in n:
                walk(v)
    walk(doc)
    if not found:
        raise ValueError(f"{where}: \"medevac\"/\"hq_respawn\": the map's world has no loc_playerstart "
                         f"(its \"from\" map has none)")

    def place(inst, spot):
        a = math.radians(float(spot.get("heading") or 0))
        inst["position"] = [float(v) for v in spot["position"]]
        inst["rotation"] = [[math.cos(a), 0.0, -math.sin(a)], [0.0, 1.0, 0.0], [math.sin(a), 0.0, math.cos(a)]]
    template = copy.deepcopy(found[0])
    medevac, acts = medevac_acts(medevac, where)
    if medevac:
        for inst in found:
            place(inst, medevac)
    names = {str(c.get("template") or "").lower() for c in doc["chunks"] if c.get("tag") == "inst"}
    last = max(i for i, c in enumerate(doc["chunks"]) if c.get("tag") == "inst")
    extra = [(f"loc_hq-{f}-respawn", spot, f) for f, spot in hq_respawn.items()]
    extra += [(name, spot, None) for name, spot, _, _ in acts]
    for name, spot, f in extra:
        if name in names:
            raise ValueError(f"{where}: " + (f"\"hq_respawn\" {f}" if f else "\"medevac\"")
                             + f": the map already has {name}")
        inst = copy.deepcopy(template)
        inst["template"] = name
        place(inst, spot)
        last += 1
        doc["chunks"].insert(last, inst)
    return world.from_json(doc)

def _to_marker(inst):
    """An object's place in its layer kept as an invisible, unnamed location
    marker: saved games know objects by their place in the layer."""
    inst.update(model="global_location", template="",
                properties=[["GeometryFile", "global_humanmarker"], ["objectType", "location"]])

def _seated_allies_chair(data):
    """missions.SEATED_ALLIES_CHAIR: retail's allieshq_chair with its seat
    joint at the pose its sitting clip holds (added once)."""
    from .. import missions
    key = name_hash(missions.SEATED_ALLIES_CHAIR)
    if data.find_added(key, model.MODEL) is not None:
        return
    for a, r in data.records(model.MODEL):
        if r.key == name_hash("allieshq_chair"):
            seg = next((r2 for a2, r2 in data.records(model.SEGMENTS) if a2 == a and r2.key == r.key), None)
            if seg is None:
                continue
            rot, pos = missions.SEATED_ALLIES_POSE
            mr = model.with_joint_pose(model.renamed(data.current(a, r), missions.SEATED_ALLIES_CHAIR),
                                       "k_chair", rot, pos)
            data.new("streamed.dsk", key, model.MODEL, mr)
            data.new("streamed.dsk", key, model.SEGMENTS, data.current(a, seg))
            return
    raise ValueError("the game data has no allieshq_chair (retail's allies HQ chair) to seat")

def _also_locked(data, key, mr, sr, spec_doc, where, result, name):
    """models/<name>.new.json "locked": true (0.356) also puts the new model in
    locked.dsk, as retail keeps every vehicle and every moving prop (657
    models: aircraft, cars, gates, fences, lamps, debris) in locked.dsk beside
    streamed.dsk. A mod's extraction Black Hawk, a copy of allies_veh_blackhawk
    in streamed.dsk alone, hovered 3-5 m over a physics body that sat on the
    ground. Locked models stay loaded: use it for what moves.

    0.597: and a KeepVehicle line in vehicles.ini, without which the game
    neither loads the locked copy nor keeps the model's collision when its
    geometry is unloaded (configs.py): the box is the model's bounds."""
    want = spec_doc.get("locked", False)
    if want not in (True, False):
        raise ValueError(f"{where}: \"locked\" is true or false")
    if not want:
        return
    if not (data.dir / "locked.dsk").exists():
        raise ValueError(f"{where}: \"locked\": the game data has no locked.dsk")
    # the records as the build ends (a copy's later edits included): _write_locked
    data.locked_models = getattr(data, "locked_models", {})
    data.locked_models[key] = name
    result.changes.append(f"model {name}: also in locked.dsk")

def _write_locked(data, result):
    from .. import configs
    locked = getattr(data, "locked_models", {})
    for key in locked:
        data.add.setdefault("locked.dsk", []).extend(
            [(key, kind, data.find_added(key, kind)) for kind in (model.MODEL, model.SEGMENTS)])
    ini = "vehicles.ini"
    bare = sorted(n for k, n in locked.items() if not model.has_collision(data.find_added(k, model.SEGMENTS)))
    if bare:
        result.changes.append(f"locked models with no collision of their own (the game uses a box of their bounds): {', '.join(bare)}")
    if locked:
        if ini in data.files:                    # a mod's config/vehicles.ini.json (or an earlier one's)
            text = data.files[ini].decode("latin-1")
        elif (data.dir.parent / ini).exists():
            text = (data.dir.parent / ini).read_bytes().decode("latin-1")
        else:
            raise ValueError(f"\"locked\" models ({', '.join(sorted(locked.values()))}): the game has no {ini} beside "
                             "DATAxbox, where each needs its KeepVehicle line")
        text, new = configs.keep_vehicles(text, sorted(locked.values()))
        if new:
            data.files[ini] = text.encode("latin-1")
            result.changes.append(f"{ini}: KeepVehicle for {len(new)} locked model{'s' if len(new) != 1 else ''} "
                                  "(collision kept for the whole level): "
                                  + ", ".join(f"{n} ({name_hash(n):08X})" for n in new))
    if ini not in data.files:
        return
    text = data.files[ini].decode("latin-1")
    configs.check_vehicles(text)
    shapes = _kept_shapes(data, configs.kept_vehicles(text))
    if shapes > configs.KEPT_SHAPES_WARN:
        result.warnings.append(f"{ini}: {shapes} kept models have collision (retail's: 588), leaving "
                               f"{configs.SHAPE_SLOTS - shapes} of the game's {configs.SHAPE_SLOTS} places for the buildings "
                               "and props loaded at one time; past that their collision is a box of their bounds")

def _kept_shapes(data, names):
    """How many of the kept models have collision in the built locked.dsk."""
    if not (data.dir / "locked.dsk").exists():
        return 0
    added = {k: body for k, kind, body in data.add.get("locked.dsk", ()) if kind == model.SEGMENTS}
    arc = data.archive("locked.dsk")
    have = {r.key: r for r in arc.records if r.kind == model.SEGMENTS}
    n = 0
    for key in {name_hash(x) for x in names}:
        body = added.get(key)
        if body is None and key in have:
            body = data.peek("locked.dsk", have[key])
        n += body is not None and model.has_collision(body)
    return n

def model_word_follows(inst):
    """Whether an object's model word follows a new GeometryFile: when it
    names the geometry it draws (or it has none). Otherwise the word is the
    kind of thing the game knows it as: retail's soldier is
    allies_hum_soldier drawing allies_hum_mgsoldier, its extraction
    helicopter allies_veh_blackhawkextr drawing allies_veh_blackhawk. A mod's
    copies that moved the word to their new model couldn't be shot (its
    soldiers) or wouldn't land (the extraction Black Hawk; 0.237)."""
    geo = next((str(v) for k, v in inst.get("properties") or [] if str(k).lower() == "geometryfile"), "")
    return not geo or str(inst.get("model") or "").lower() == geo.lower()

def _apply_rule(inst, rule):
    for prop, value in rule.get("set", {}).items():
        follows = prop.lower() == "geometryfile" and value and model_word_follows(inst)
        for pair in inst["properties"]:
            if pair[0].lower() == prop.lower():
                pair[1] = str(value)
                break
        else:
            inst["properties"].append([prop, str(value)])
        if follows:
            inst["model"] = str(value)           # it draws the model it names (its model word follows)
    if any(k in rule for k in ("move", "position", "turn")) and "position" not in inst:
        raise ValueError(f"object {inst['template']!r} has no transform to change")
    if "position" in rule:
        inst["position"] = [float(v) for v in rule["position"]]
    if "move" in rule:
        inst["position"] = [p + float(d) for p, d in zip(inst["position"], rule["move"])]
    if "turn" in rule:
        inst["rotation"] = _turn(inst["rotation"], float(rule["turn"]))
    if "rotation" in rule:                 # a full rotation (tilted, as to the ground's slope)
        from ..encounters import rotation_rows
        inst["rotation"] = rotation_rows(rule["rotation"])

# obstaclematerialtype values the game knows (0x12B5F0); anything else is 0 ("none")
MATERIALS = ("wood", "solidmetal", "sheetmetal", "vehicle", "dirt", "concrete", "rock", "plant",
             "snow", "glass", "rubber", "chain", "none")

def _material_warnings(rules):
    out = []
    for fname, rule in rules:
        for prop, value in rule.get("set", {}).items():
            if prop.lower() == "obstaclematerialtype" and str(value).lower() not in MATERIALS:
                out.append(f"objects/{fname}: obstaclematerialtype {value!r} isn't a material the game "
                           f"knows ({', '.join(MATERIALS)}); it will act as none")
    return out

def _load_models(data, layer_key, names):
    """A layer's load list with these models in its [model] section (those
    it doesn't load already)."""
    from .. import encounters
    LIST = name_hash("list")
    for a, r in data.records(LIST):
        if r.key != layer_key:
            continue
        text = data.current(a, r).decode("latin-1")
        have = {m.lower() for m in encounters.parse_list(text).get("model", [])}
        add = []
        for n in names:
            if n.lower() not in have and n.lower() not in {x.lower() for x in add}:
                add.append(n)
        if not add:
            continue
        nl = "\r\n" if "\r\n" in text else "\n"
        if "[model]" in text.lower():
            i = text.lower().index("[model]") + len("[model]")
            text = text[:i] + nl + "".join(f"load {n}{nl}" for n in add) + text[i:]
        else:
            text = text.rstrip() + f"{nl}{nl}[model]{nl}{nl}" + "".join(f"load {n}{nl}" for n in add)
        data.set(a, r, text.encode("latin-1"))

def _apply_objects(data, folder, result, skip=()):
    from .. import encounters
    # "map": <a mod's new map> rules change that map's template copies (the
    # maps step); "map": <a game map> ones only the layers its load list loads
    new_maps = getattr(data, "new_maps", set())
    rules = [(f, r) for f, r in _rules(folder, skip) if str(r.get("map") or "").lower() not in new_maps]
    if not rules:
        return
    map_layers = {}
    for _, rule in rules:
        m = str(rule.get("map") or "").lower()
        if m and m not in map_layers:
            lists = [data.current(a, r) for a, r in data.records(name_hash("list")) if r.key == name_hash(m)]
            if not lists:
                raise ValueError(f"\"map\": {rule['map']!r} is neither a game map nor a mod's new map")
            map_layers[m] = {name_hash(n) for body in lists
                             for n in encounters.parse_list(body.decode("latin-1")).get("world", [])}
    result.warnings += _material_warnings(rules)
    hits = [0] * len(rules)
    # models rules give objects (a new object's, its ruin, wheels, break-up pieces): their layer loads them
    given = [str(v) for _, rule in rules for k, v in (rule.get("set") or {}).items()
             if k.lower() in encounters.MODEL_PROPERTIES and v]
    for a, r in data.records(WORLD):
        doc = None
        for n, (fname, rule) in enumerate(rules):
            if rule.get("layer") and name_hash(rule["layer"]) != r.key:
                continue
            if rule.get("map") and r.key not in map_layers[str(rule["map"]).lower()]:
                continue
            if doc is None:
                doc = world.to_json(data.current(a, r))
            want = (rule.get("name") or rule.get("template") or "").lower()
            chunks = doc["chunks"]
            twins = []
            k = 0
            while k < len(chunks):
                c = chunks[k]
                k += 1
                if c.get("tag") != "inst" or "properties" not in c:
                    continue
                if want and c["template"].lower() != want:
                    continue
                if rule.get("model") and c["model"].lower() != rule["model"].lower():
                    continue
                if rule.get("near"):
                    if "position" not in c or math.dist(c["position"], rule["near"]) > float(rule.get("radius", 0.5)):
                        continue
                hits[n] += 1
                if rule.get("remove"):
                    # Kept as an invisible location marker rather than deleted,
                    # for the same reason copies go last: saved games know
                    # objects by their place in the layer.
                    named = c.get("template")
                    _to_marker(c)
                    if named:
                        result.warnings.append(f"{fname}: removed the named object {named!r}; "
                                               "scripts that use it by name will fail")
                elif rule.get("copy"):
                    # Copies go at the end of the layer: saved games keep each
                    # object's state by its place in the layer, so inserting
                    # one mid-layer hands every later object the saved state
                    # (position too) of the object before it.
                    twin = copy.deepcopy(c)
                    twin["template"] = rule["as"]
                    _apply_rule(twin, rule)
                    twins.append(twin)
                elif any(k in rule for k in ("move", "position", "turn")):
                    # Moved: placed again at the end of the layer, its old place
                    # kept as a marker. A saved game restores the state (position
                    # too) of the object in each place, so a moved gate would load
                    # back where the save had it; the new place is new to saves.
                    twin = copy.deepcopy(c)
                    _apply_rule(twin, rule)
                    twins.append(twin)
                    _to_marker(c)
                else:
                    _apply_rule(c, rule)
            chunks += twins          # later rules can still move them
        if doc is not None:
            data.set(a, r, world.from_json(doc))
            if given:
                _load_models(data, r.key, given)
    for (fname, rule), n in zip(rules, hits):
        what = rule.get("name") or rule.get("template") or rule.get("model") or f"object near {rule['near']}"
        if not n:
            raise ValueError(f"{fname}: no object matches {what!r}" +
                             (f" in layer {rule['layer']!r}" if rule.get("layer") else ""))
        verb = f"copied as {rule['as']!r}" if rule.get("copy") else "removed" if rule.get("remove") else "updated"
        result.changes.append(f"objects {what}: {n} instances {verb}")


# names from the build's other parts (imported last: the parts use each other)
from ._base import (WORLD)  # noqa: E402
