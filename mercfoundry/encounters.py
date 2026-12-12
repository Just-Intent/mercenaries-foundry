"""New world layers with encounters, from a short description.

How the game uses them (established from retail data and scripts):

  * A layer is a set of records sharing one name: world (objects), encounter,
    path, lineregion, region and a list.  Utility_ReadLevelFile('<layer>')
    (in mission and gameflow scripts) reads the layer's list, which names the
    records to load ("[world]" "load <layer>") and the assets they need.
  * An encounter (enc_) has point sets (PSET: a name like "A" and points)
    and squads (SQD_: a name, INFO = u16 point-set names, u16 0, u32 squad
    size, then FPNT = the point-set names).  Objects join a squad through
    their own "encounter" and "squad" properties.
  * Scripts command squads by name, e.g.
    Squad_Command('Encounter', 'Squad1', 'TacticalMove', 'A', 'hiPri').

A description (a mod's encounters/<layer>.json):

  {"map": "SWN",
   "encounters": [{"name": "FoundryAmbush",
                   "points": {"A": [[x, y, z], ...]},
                   "squads": [{"name": "Squad1", "points": ["A"],
                               "members": [{"from": "RoadblockRunner",
                                            "name": "FoundryNk01",
                                            "position": [x, y, z], "yaw": 90}]}]}],
   "objects": [{"from": ..., "name": ..., "position": ..., "yaw": ...}],
   "paths": {"foundry_patrol": {"points": [[x, y, z], ...],
                                "pauses": {"0": 3.0},
                                "links": [{"path": "other", "their_point": 0}]}}}

"boundaries": {"zone": {"points": [[x, y, z], ...], "properties": {"type": "killbox"}}}

"game_squads": squads for the game's own encounters: [{"layer": "sw_allies6",
"encounter": "enc_name", "name": "FoundrySquad1", "points": ["A"], "members":
[...as above]}]. The members are objects of this layer; the squad record is
added to that game encounter (after layout changes, which replace whole
encounters).
are polygons scripts watch (Event_ActorInBoundary(func, 'b', actor, 'zone',
TRUE)) and switch (Boundary_Enable('zone', TRUE)).  Without properties a
boundary is a plain trigger zone; retail types include killbox (restricted
area), radiation, water, atmosphere, ambience and faction.

"regions": {"foundry_site": {"type": "box", "position": [x, y, z],
"size": [x, y, z], "yaw": 0}} are boxes and spheres (region > rgns > regn).
Scripts read them as places: Region_GetPosition('foundry_site') (objective
markers: util_SetupSingleTargetRegionObjective) and
Event_ActorToLocationProximity(func, 'b', actor, 'foundry_site', radius,
TRUE, TRUE), as delivery objectives do.

"traffic": {"foundry-zone": {"density": 100}} declares traffic zones in the
map's level config ([TrafficZone] in e.g. SW\\SW.ini, which the game reads
when the map loads). A zone's routes are the layer's paths named
t_<zone>_<id> (vehicles) and p_<zone>_<id> (people), with a "width"
property and linked end to end. Scripts fill it:
Traffic_AddZoneSpawner('foundry-zone', 'template_...'), Traffic_SetZoneDensity;
or the zone names its own: "spawn": ["template_civ_civilian01", {"template":
..., "weight": 2}] (SpawnObject lines, at most 15 with weights, as retail
CDDN.ini's tenement-ped). On a mod's new map the zones go in its own config.
Retail's town pedestrian zones (haeju-peds: Density 150, Urgency 10,
CivDensity 20) have 25-56 paths of 4-9 points, 13-43 m apart, 3-5 km in all,
"width" 3, linked end to end (JNCT).

A path's "events": {"1": ["all_allies_fb_fidget01"]} plays animation clips
when a character following it reaches that point (EVNT). "value" is the
chance in percent (default 100; tested in game: 0 never plays, 100 always
does), so {"anim": ..., "value": 50} for one of two clips. Retail's one
shipped event (NW Mafia 1's mafia1_pskat1) has 0 and so never plays; test
layers use 100 and 50 + 50. "flags" is read by the game as a float, on when
above 0 (0x124870), and is 0 in all retail events. Events and pauses never
share a path in retail.

Paths (path > NAME, INFO, PROP, [PSTM | EVNT], PNTS, ORNT, JNCT) are what
Ai_Command(actor, 'Patrol', '<path>', '1.0', 'loPri') and an object's own
"path" property follow.  JNCT links join this path's point (default: its
last) to another path's point (default: its first), as most retail links do.

"from" names any world object (a template_* or a placed one), or "model:<name>"
for the first unnamed object with that model, whose model and properties are copied; "set" changes properties.  Copy objects whose assets
are already loaded where the layer is used, or add their models to "loads".

Every name goes into the game's named-object table, which holds 2048 (a
full one hangs the game in HashTable_Find while a layer loads). "unnamed":
true writes a layer's "objects" without names, as retail's scenery is;
their names in the file only tell them apart in the editor, and scripts
can't find them by name. An object's "named": true keeps its name there
(0.463: one a script removes or a gate takes away).
"""

import math
import struct

from . import aidata, world
from .hashing import name_hash

WORLD = name_hash("world")
ENCOUNTER = name_hash("encounter")
LIST = name_hash("list")


def rotation_rows(rows):
    """A full rotation given as three rows of three numbers."""
    out = [[float(v) for v in row] for row in rows]
    if len(out) != 3 or any(len(r) != 3 for r in out):
        raise ValueError("a rotation is three rows of three numbers")
    return out


def _rotation(yaw_degrees):
    a = math.radians(yaw_degrees)
    c, s = math.cos(a), math.sin(a)
    return [[c, 0.0, -s], [0.0, 1.0, 0.0], [s, 0.0, c]]


HIBERNATION_RANGE = (50, 5000)


def _hibernation(doc, squad, where):
    """0.472: a layer's (or a squad's) "hibernation": metres as each member's
    hibernationdistance property. The game takes a placed object out of the
    world (its spore keeps alive, dead or subdued and little else) once the
    player is farther than that (humans: 212 m, RedWorld 0x1EE610), and makes
    it again from its properties on coming back: its orders, alertness and
    ammunition start over. Farther, they stay as they are (the AI's own sleep,
    0x505C0, still rests them off-screen past 400 m).
    0.473: a squad's wins over its layer's, which wins over its map's ("ai"
    "hibernation", given to the layer as "_map_hibernation"); 0 or "default"
    keeps the game's."""
    v = squad.get("hibernation", doc.get("hibernation", doc.get("_map_hibernation")))
    if v is None or v == 0 or v == "default":
        return {}
    lo, hi = HIBERNATION_RANGE
    if not isinstance(v, (int, float)) or isinstance(v, bool) or not lo <= v <= hi:
        raise ValueError(f"{where}: \"hibernation\" is metres, {lo} to {hi} (the game's is 212 for people; "
                         f"0 or \"default\" keeps it), not {v!r}")
    return {"hibernationdistance": str(int(v))}


def _member(source, spec, extra=()):
    """An inst chunk (world JSON) copied from a source inst chunk."""
    inst = {k: (list(map(list, v)) if k == "properties" else v) for k, v in source.items()}
    inst["properties"] = [list(p) for p in source["properties"]]
    inst["template"] = spec["name"]
    sets = dict(extra)
    sets.update(spec.get("set", {}))
    # the model word follows a new GeometryFile only when it named the old one
    # (retail's extraction helicopter: word allies_veh_blackhawkextr, drawing
    # allies_veh_blackhawk; the word is how the game knows it)
    old_geo = next((str(v) for k, v in inst["properties"] if str(k).lower() == "geometryfile"), "")
    word_follows = not old_geo or str(inst.get("model") or "").lower() == old_geo.lower()
    for key, value in sets.items():
        for pair in inst["properties"]:
            if pair[0].lower() == key.lower():
                pair[1] = str(value)
                break
        else:
            inst["properties"].append([key, str(value)])
    # A copy given another model (GeometryFile, as a new object's) draws it:
    # the object's own model word follows, as in 4632 of SW's 4748 objects.
    for key, value in sets.items():
        if key.lower() == "geometryfile" and value and word_follows:
            inst["model"] = str(value)
    if spec.get("model"):
        inst["model"] = str(spec["model"])
    inst["position"] = [float(v) for v in spec["position"]]
    # "rotation" (three rows, as the world's): tilted, e.g. to the ground's slope; else upright at "yaw"
    inst["rotation"] = rotation_rows(spec["rotation"]) if spec.get("rotation") else _rotation(float(spec.get("yaw", 0)))
    chunks = inst.get("chunks", ["INFO", "XFRM", "PROP"])
    if "XFRM" not in chunks:
        chunks = ["INFO", "XFRM"] + [c for c in chunks if c != "INFO"]
    inst["chunks"] = chunks
    return inst


PATH = name_hash("path")
LINEREGION = name_hash("lineregion")


def _boundary_node(name, spec):
    """A boundary (lineregion > lrg_: NAME, INFO (u16 0, u16 properties,
    u16 points), PROP name/value pairs, PNTS polygon), as all 518 retail ones."""
    points = [[float(v) for v in p] for p in spec["points"]]
    if len(points) < 3:
        raise ValueError(f"boundary {name}: needs at least three points")
    pairs = [[str(k), str(v)] for k, v in (spec.get("properties") or {}).items()]
    return {"tag": "lrg_", "children": [
        {"tag": "NAME", "text": name},
        {"tag": "INFO", "hex": "000000000000", "auto": True},
        {"tag": "PROP", "pairs": pairs},
        {"tag": "PNTS", "points": points}]}


def _lrg_parts(node):
    """(properties, points) of a lrg_ node."""
    props, pts = {}, []
    for c in node.get("children", []):
        if c.get("tag") == "PROP":
            props = {str(k).lower(): v for k, v in (c.get("pairs") or [])}
        elif c.get("tag") == "PNTS":
            pts = c.get("points") or []
    return props, pts


def _inside(p, poly):
    """Is p ([x, y, z]) inside poly, on the ground plane (x, z)?"""
    x, z, c = p[0], p[2], False
    for i in range(len(poly)):
        a, b = poly[i], poly[i - 1]
        if (a[2] > z) != (b[2] > z) and x < (b[0] - a[0]) * (z - a[2]) / (b[2] - a[2]) + a[0]:
            c = not c
    return c


def ambience_order(children):
    """Put each ambience zone inside another one before it (in place, among
    the ambience zones' own slots); returns the names moved.

    The game keeps one ambience zone a player is in, the first in load order
    (0x152280 walks the sound manager's entries in the order the zones
    registered, 0x14AD00 as 0x14A340 loads the record): a zone inside a town's
    listed after it is never heard (retail's snd_nkbase, inside snd_sariwon,
    is). Nested zones first, deepest first; the rest keep their order."""
    slots = [i for i, n in enumerate(children) if n.get("tag") == "lrg_"
             and str(_lrg_parts(n)[0].get("type", "")).lower() == "ambience"]
    if len(slots) < 2:
        return []
    polys = [_lrg_parts(children[i])[1] for i in slots]
    depth = []
    for a, pa in enumerate(polys):
        depth.append(sum(1 for b, pb in enumerate(polys) if a != b and pa and len(pb) >= 3
                         and all(_inside(p, pb) for p in pa)))
    order = sorted(range(len(slots)), key=lambda k: -depth[k])
    if order == list(range(len(slots))):
        return []
    nodes = [children[i] for i in slots]
    for i, k in zip(slots, order):
        children[i] = nodes[k]

    def name(n):
        return next((c.get("text") for c in n.get("children", []) if c.get("tag") == "NAME"), "?")
    return [name(nodes[k]) for k in order if depth[k]]


REGION = name_hash("region")
REGION_TYPES = ("box", "sphere")


def _region_node(name, spec):
    """A region (rgns > regn: INFO (u16 properties), XFRM, SIZE, PROP with
    type and name first, as all 42 retail ones)."""
    kind = str(spec.get("type", "box")).lower()
    if kind not in REGION_TYPES:
        raise ValueError(f"region {name}: type is box or sphere, not {kind!r}")
    position = [float(v) for v in spec["position"]]
    size = spec.get("size", [10.0, 10.0, 10.0])
    size = [float(size)] * 3 if isinstance(size, (int, float)) else [float(v) for v in size]
    if len(position) != 3 or len(size) != 3:
        raise ValueError(f"region {name}: position and size are [x, y, z]")
    pairs = [["type", kind], ["name", name]]
    pairs += [[str(k), str(v)] for k, v in (spec.get("properties") or {}).items() if k.lower() not in ("type", "name")]
    return {"tag": "regn", "children": [
        {"tag": "INFO", "hex": struct.pack("<H", len(pairs)).hex(), "auto": True},
        {"tag": "XFRM", "rotation": _rotation(float(spec.get("yaw", 0))), "position": position},
        {"tag": "SIZE", "size": size},
        {"tag": "PROP", "pairs": pairs}]}


def _path_node(name, spec):
    """A path (retail chunk order: NAME INFO PROP [PSTM] PNTS ORNT JNCT)."""
    points = [[float(v) for v in p] for p in spec["points"]]
    if len(points) < 2:
        raise ValueError(f"path {name}: needs at least two points")
    pauses = sorted([int(p), float(s)] for p, s in (spec.get("pauses") or {}).items())
    for p, _ in pauses:
        if not 0 <= p < len(points):
            raise ValueError(f"path {name}: pause at point {p}, which doesn't exist")
    events = []
    for p, clips in sorted(((int(p), c) for p, c in (spec.get("events") or {}).items())):
        if not 0 <= p < len(points):
            raise ValueError(f"path {name}: events at point {p}, which doesn't exist")
        clips = [clips] if isinstance(clips, (str, dict)) else list(clips)
        events.append({"point": p, "events": [
            {"anim": c, "value": 100.0, "flags": 0} if isinstance(c, str) else
            {"anim": c["anim"], "value": float(c.get("value", 100.0)), "flags": int(c.get("flags", 0))}
            for c in clips]})
    if events and pauses:
        raise ValueError(f"path {name}: retail paths have pauses or events, never both")
    values = [[k, v] for k, v in (spec.get("properties") or {}).items()]
    values += [["num_respect_bridge_flags", 0], ["num_pause_times", len(pauses)], ["num_nodes_with_events", float(len(events)) if events else 0]]   # a float when set, as retail
    links = [{"path": k["path"], "their_point": int(k.get("their_point", 0)),
              "our_point": int(k.get("our_point", len(points) - 1))} for k in spec.get("links", [])]
    kids = [{"tag": "NAME", "text": name},
            {"tag": "INFO", "hex": "000000000000", "auto": True},
            {"tag": "PROP", "values": values}]
    if pauses:
        kids.append({"tag": "PSTM", "at_points": pauses})
    if events:
        kids.append({"tag": "EVNT", "nodes": events})
    kids += [{"tag": "PNTS", "points": points},
             {"tag": "ORNT", "rotations": [[1.0, 0.0, 0.0, 0.0]] * len(points)},
             {"tag": "JNCT", "links": links}]
    return {"tag": "path", "children": kids}


TRAFFIC_KEYS = {"density": "Density", "urgency": "Urgency", "civ_density": "CivDensity",
                "civdensity": "CivDensity", "encounter": "Encounter", "squad": "Squad"}
MAX_TRAFFIC_ZONES = 150         # the traffic manager's table (0x16A370 stops adding at 150)
# A zone's own templates: SpawnObject lines (retail CDDN.ini's tenement-ped:
# template_civ_civilian01-04), read by the zone reader (0x1692E9) into a table
# of 15 (template, number, live count), so a zone needs no script to fill it.
MAX_ZONE_SPAWNERS = 15


def _spawn_lines(zone, spawn):
    """SpawnObject lines for "spawn": ["template", {"template": ..., "weight": 3}]
    (a weight repeats the line, as gameflow's spawner weights repeat
    Traffic_AddZoneSpawner)."""
    lines = []
    for item in spawn if isinstance(spawn, list) else [spawn]:
        t, w = (item, 1) if isinstance(item, str) else (item.get("template"), int(item.get("weight", 1)))
        if not t or not str(t).lower().startswith("template_") or w < 1:
            raise ValueError(f"traffic zone {zone}: \"spawn\" lists templates (template_..., weight 1 or more)")
        lines += [f"SpawnObject\t\t{t}"] * w
    if len(lines) > MAX_ZONE_SPAWNERS:
        raise ValueError(f"traffic zone {zone}: {len(lines)} spawn entries (weights included); "
                         f"a zone keeps {MAX_ZONE_SPAWNERS}")
    return lines


def traffic_zone_names(ini_text):
    """Names of the [TrafficZone] sections in a level config."""
    names, in_zone = [], False
    for line in ini_text.splitlines():
        s = line.strip()
        if s.startswith("["):
            in_zone = s.lower() == "[trafficzone]"
        elif in_zone and s.lower().startswith("name"):
            parts = s.split(None, 1)
            if len(parts) == 2:
                names.append(parts[1].strip())
    return names


def add_traffic_zones(ini_text, zones):
    """The level config with [TrafficZone] sections added for
    {"zone": {"density": 100, "urgency": 10, "civ_density": 20,
    "encounter": ..., "squad": ..., "spawn": ["template_...", {"template": ..., "weight": 2}]}}. The zone's routes are paths named
    t_<zone>_<id> (vehicles) or p_<zone>_<id> (people)."""
    have = {n.lower() for n in traffic_zone_names(ini_text)}
    out = ini_text.rstrip("\r\n") + "\r\n"
    for name, spec in zones.items():
        if name.lower() in have:
            raise ValueError(f"traffic zone {name}: the map already has a zone with that name")
        if not name or any(c.isspace() for c in name):
            raise ValueError(f"traffic zone {name!r}: names have no spaces")
        have.add(name.lower())
        lines = [f"Name\t\t\t{name}"]
        for key, value in (spec or {}).items():
            if key.lower() == "spawn":
                lines += _spawn_lines(name, value)
                continue
            k = TRAFFIC_KEYS.get(key.lower(), key)
            lines.append(f"{k}{chr(9) * (3 if len(k) < 8 else 2)}{value}")
        out += "\r\n[TrafficZone]\r\n" + "\r\n".join(lines) + "\r\n"
    if len(have) > MAX_TRAFFIC_ZONES:
        raise ValueError(f"traffic zones: the map would have {len(have)}; the game keeps only {MAX_TRAFFIC_ZONES}")
    return out


def zone_paths(doc, zone):
    """The layer's paths belonging to a traffic zone (t_<zone>_<id>, p_<zone>_<id>)."""
    low = zone.lower()
    return [p for p in (doc.get("paths") or {})
            if p.lower().startswith(("t_" + low + "_", "p_" + low + "_"))]


def _all_squads(doc):
    for e in doc.get("encounters", []):
        yield from e.get("squads", [])
    yield from doc.get("game_squads", [])


def member_names(doc):
    out = [m["name"] for s in _all_squads(doc) for m in s.get("members", [])]
    return out + [o["name"] for o in doc.get("objects", [])]


def name_clashes(docs):
    """0.509: names used both by an actor (a squad member or an object) and
    by a boundary, path or region, across the given {where: doc}. The game
    looks names up in one table (case ignored), so a script asking for the
    actor may get the zone: Gaza's guard sw_china20_yard, named as a
    boundary was, "saw the player at 0.8 m" with him 115 m off. Returns
    "name (actor in X; boundary in Y)" lines."""
    actors, places = {}, {}
    for where, doc in docs.items():
        for n in member_names(doc):
            actors.setdefault(str(n).lower(), (n, where))
        for kind, key in (("boundary", "boundaries"), ("path", "paths"), ("region", "regions")):
            for n in (doc.get(key) or {}):
                places.setdefault(str(n).lower(), []).append(f"{kind} in {where}")
    return [f"{actors[k][0]} (actor in {actors[k][1]}; {', '.join(places[k])})"
            for k in sorted(actors) if k in places]


def unnamed_names(doc):
    """The names a layer writes without a name in game: its plain objects
    when "unnamed": true, its squads' members when "unnamed_members": true
    (0.467; each keeps its name with "named": true)."""
    out = set()
    if doc.get("unnamed"):
        out |= {o["name"] for o in doc.get("objects", []) if not o.get("named")}
    if doc.get("unnamed_members"):
        out |= {m["name"] for s in _all_squads(doc) for m in s.get("members", []) if not m.get("named")}
    return out


def _check_named(spec):
    if spec.get("named") is not None and not isinstance(spec.get("named"), bool):
        raise ValueError(f"object {spec.get('name')!r}: \"named\" is true or false")


def sources(doc):
    out = [m["from"] for s in _all_squads(doc) for m in s.get("members", [])]
    return sorted(set(out + [o["from"] for o in doc.get("objects", [])]), key=str.lower)


def squad_node(name, sets, size):
    """An SQD_ node: the squad's name, how many members, its point sets."""
    node = {"tag": "SQD_", "children": [
        {"tag": "NAME", "text": name},
        {"tag": "INFO", "hex": struct.pack("<HHI", len(sets), 0, size).hex()}]}
    if sets:
        node["children"].append({"tag": "FPNT", "sets": list(sets)})
    return node


def add_game_squads(doc, squads):
    """Add squads ({"encounter", "name", "points", "members"}) to a game
    layer's encounter document (aidata JSON), in place."""
    encs = {name: node for tag, name, node in aidata.items(doc) if tag == "enc_"}
    for sq in squads:
        enc = encs.get(sq["encounter"])
        if enc is None:
            raise ValueError(f"squad {sq['name']}: layer {sq['layer']} has no encounter {sq['encounter']!r}")
        kids = enc["children"]
        psts = next((c for c in kids if c["tag"] == "PSTS"), {"children": []})
        have = {next((c.get("text") for c in p["children"] if c["tag"] == "NAME"), "")
                for p in psts["children"] if p["tag"] == "PSET"}
        missing = [s for s in sq.get("points", []) if s not in have]
        if missing:
            raise ValueError(f"squad {sq['name']}: encounter {sq['encounter']} has no point set {', '.join(missing)}")
        sqds = next((c for c in kids if c["tag"] == "SQDS"), None)
        if sqds is None:
            sqds = {"tag": "SQDS", "children": []}
            kids.append(sqds)
        if any(n == sq["name"] for t, n, _ in aidata.items({"tree": [sqds]}) if t == "SQD_"):
            raise ValueError(f"encounter {sq['encounter']} already has a squad {sq['name']!r}")
        sqds["children"].append(squad_node(sq["name"], sq.get("points", []),
                                           int(sq.get("size", len(sq.get("members", []))))))


LAYER_KINDS = ("world", "encounter", "path", "lineregion", "region")
# Properties that name a model the object draws: its own, its ruin, its
# wheels, a helicopter's break-up pieces (geometryNameRuinA/B, with their
# nodeNameRuinA/B), a weapon's thrown round (GeometryFileDependent: the
# model its projectile draws; a mod's thrown pager was in no list, 0.323).
# A model one names must load wherever the object does.
MODEL_PROPERTIES = ("geometryfile", "geometrynameruined", "geometrynamewheel", "geometrynameruina", "geometrynameruinb",
                    "geometryfiledependent")


def parse_list(text):
    """{section: [names]} from a load list ("[model]" ... "load name")."""
    out, section = {}, None
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("[") and s.endswith("]"):
            section = s[1:-1]
            out.setdefault(section, [])
        elif section and s.lower().startswith("load "):
            out[section].append(s[5:].strip())
    return out


def build(layer, doc, find_source, source_loads=None):
    """{kind: record bytes} for a new layer.  find_source(name) returns the
    world-JSON inst chunk of an existing object; source_loads(name), when
    given, the asset loads ({section: [names]}) of that object's own layer,
    which are copied into the new layer's list (unless "copy_loads": false)
    so the copies' models, textures and animations are loaded wherever the
    layer is used."""
    names = member_names(doc)
    dup = sorted({n for n in names if names.count(n) > 1})
    if dup:
        raise ValueError(f"object names used twice: {', '.join(dup)}")
    insts = []
    enc_nodes = []
    for enc in doc.get("encounters", []):
        points = enc.get("points", {})
        psets = []
        for pname, pts in points.items():
            psets.append({"tag": "PSET", "children": [
                {"tag": "NAME", "text": pname},
                {"tag": "INFO", "hex": "010000000000", "auto": True},
                {"tag": "PNTS", "points": [[float(v) for v in p] for p in pts]}]})
        squads = []
        for sq in enc.get("squads", []):
            sets = list(sq.get("points", []))
            missing = [s for s in sets if s not in points]
            if missing:
                raise ValueError(f"encounter {enc['name']}, squad {sq['name']}: no point set {', '.join(missing)}")
            members = sq.get("members", [])
            squads.append(squad_node(sq["name"], sets, int(sq.get("size", len(members)))))
            for m in members:
                insts.append(_member(find_source(m["from"]), m,
                                     {"encounter": enc["name"], "squad": sq["name"], "path": "none",
                                      **_hibernation(doc, sq, f"encounter {enc['name']}, squad {sq['name']}")}))
                _check_named(m)
                if doc.get("unnamed_members") and not m.get("named"):
                    # 0.467: a squad member without a name, as 1,640 of
                    # retail's are (the squad finds its members by their
                    # encounter and squad, not by name): the named-object
                    # table holds 2048 names in all
                    insts[-1]["template"] = ""
        enc_nodes.append({"tag": "enc_", "children": [
            {"tag": "NAME", "text": enc["name"]},
            {"tag": "INFO", "hex": "0000000000000000", "auto": True},
            {"tag": "PSTS", "children": psets},
            {"tag": "SQDS", "children": squads}]})
    for sq in doc.get("game_squads", []):
        for m in sq.get("members", []):
            insts.append(_member(find_source(m["from"]), m,
                                 {"encounter": sq["encounter"], "squad": sq["name"], "path": "none",
                                  **_hibernation(doc, sq, f"game squad {sq['name']}")}))
            _check_named(m)
            if doc.get("unnamed_members") and not m.get("named"):
                insts[-1]["template"] = ""
    for o in doc.get("objects", []):
        source = find_source(o["from"])
        # An object copied out of an encounter (a Deck card, a squad's soldier)
        # keeps naming that encounter and squad, which the new layer doesn't
        # have: the actor crashed the game where it woke, about 220 m away
        # (eax -4 in 0x1F7D90; a mod's number cards copied from deck_clubsNN,
        # encounter clubsN, squad Squad1). Retail's actors outside any
        # encounter say "none" for both (2,908 objects).
        own = {k.lower() for k, _ in source.get("properties", [])}
        loose = {k: "none" for k in ("encounter", "squad") if k in own}
        inst = _member(source, o, loose)
        _check_named(o)
        if doc.get("unnamed") and not o.get("named"):
            # (0.463: an object with "named": true keeps its name: a script
            # removes it, as Gaza's intact landmarks once their ruins are in)
            # "unnamed": true writes the objects as unnamed scenery, as retail's
            # buildings are: the game's named-object table holds 2048 names
            # in all, and a full table hangs the game while a layer loads
            inst["template"] = ""
        insts.append(inst)
    wdoc = {"format": world.FORMAT, "name": layer, "strings": [], "chunks": [
        {"tag": "NAME"},
        {"tag": "TNAM", "hex": (doc.get("map", "SWN").upper().encode("ascii") + b"\0").hex()},
        {"tag": "INFO", "rest": "0000000000000000"},
        {"tag": "TABL"}] + insts}
    out = {WORLD: world.from_json(wdoc)}
    sections = {"world": [layer]}
    if enc_nodes:
        edoc = {"format": aidata.FORMAT, "kind": "encounter",
                "tree": [{"tag": "ucfb", "children": enc_nodes}]}
        out[ENCOUNTER] = aidata.from_json(edoc)
        sections["encounter"] = [layer]
    if doc.get("paths"):
        pdoc = {"format": aidata.FORMAT, "kind": "path",
                "tree": [{"tag": "ucfb", "children": [_path_node(n, s) for n, s in doc["paths"].items()]}]}
        out[PATH] = aidata.from_json(pdoc)
        sections["path"] = [layer]
    if doc.get("boundaries"):
        bnodes = [_boundary_node(n, s) for n, s in doc["boundaries"].items()]
        ambience_order(bnodes)
        bdoc = {"format": aidata.FORMAT, "kind": "lineregion",
                "tree": [{"tag": "ucfb", "children": bnodes}]}
        out[LINEREGION] = aidata.from_json(bdoc)
        sections["lineregion"] = [layer]
    if doc.get("regions"):
        rdoc = {"format": aidata.FORMAT, "kind": "region", "tree": [{"tag": "ucfb", "children": [
            {"tag": "rgns", "children": [{"tag": "INFO", "hex": "0000000000000000", "auto": True}] +
             [_region_node(n, s) for n, s in doc["regions"].items()]}]}]}
        out[REGION] = aidata.from_json(rdoc)
        sections["region"] = [layer]
    extra = []
    if source_loads is not None and doc.get("copy_loads", True):
        for name in sources(doc):
            for kind, names_ in source_loads(name).items():
                if kind.lower() not in LAYER_KINDS:
                    extra.append((kind, names_))
    extra += list((doc.get("loads") or {}).items())
    # models a copy is given (a new object's GeometryFile, its ruin) load with
    # the layer: objects' and squad members' alike (a squad wave's card man,
    # drawn as a model of the mod's own, spawned with nothing loading it and
    # crashed the game: sw_sk21_w1's Runner, mymod_card_clubs11)
    given = []
    members = [m for enc in doc.get("encounters", []) for sq in enc.get("squads", []) for m in sq.get("members", [])]
    members += [m for sq in doc.get("game_squads", []) for m in sq.get("members", [])]
    for o in list(doc.get("objects") or []) + members:
        for key, value in (o.get("set") or {}).items():
            if key.lower() in MODEL_PROPERTIES and value:
                given.append(str(value))
        if o.get("model"):
            given.append(str(o["model"]))
    if given:
        extra.append(("model", given))
    for kind, names_ in extra:
        # once each: thousands of objects sharing a few models must not
        # write thousands of loads (a list that long crashes the game)
        have = sections.setdefault(kind, [])
        seen = {h.lower() for h in have}
        for n in names_:
            if n.lower() not in seen:
                seen.add(n.lower())
                have.append(n)
    text = "".join(f"\n[{kind}]\n\n" + "".join(f"load {n}\n" for n in sections[kind]) for kind in sorted(sections))
    out[LIST] = text.encode("latin-1")
    return out
