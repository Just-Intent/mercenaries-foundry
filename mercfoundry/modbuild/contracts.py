"""Contracts, mails, HQ sequences, travel pilots and map layers' load hooks.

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


TRAVEL_PILOT = "template_allies_teleport_pilot"      # retail's quadrant pilot

EXIT_TEMPLATE = "template_hq-allies-useable"     # retail's HQ exit and starter trigger: an invisible usable cube

def default_arrive(pilot_position):
    """Where a player coming back lands when the pilot that brought them
    says nowhere ("arrive"): just beside it, a little above the ground."""
    x, y, z = (float(v) for v in pilot_position)
    return [round(x + 1.5, 2), round(y + 0.5, 2), round(z, 2)]

def _pilot_set(f, where, spec):
    """0.476: a travel or return pilot's "set": property overrides on the
    copy (a model of the mod's own: {"GeometryFile": ...}, which then loads
    with the pilot's layer), as an encounter object's "set"."""
    s = spec.get("set")
    if s is None:
        return {}
    if not isinstance(s, dict) or not all(isinstance(k, str) and isinstance(v, (str, int, float)) and
                                          not isinstance(v, bool) for k, v in s.items()):
        raise ValueError(f"maps/{f.name}: {where}: \"set\" is {{property: value}}")
    return {"set": dict(s)}


def _travel_pilots(data, folder, result):
    """Travel pilots from the mod's maps/<name>.json: "travel" [{map (sw or
    nw), position, heading, template?}] stand on those maps and take the
    player to the new map (to its "start"); "return" {position, heading,
    to (sw or nw), template?} stands on the new map and takes them back
    (next to the pilot that brought them). Records the pilots for the
    scripts (data.travel_pilots for free roam, data.new_map_pilots[map]);
    returns [(layer, map, object)]."""
    from .. import missions
    mdir = folder / "maps"
    out = []
    for f in sorted(mdir.glob("*.json")) if mdir.is_dir() else []:
        name = f.stem.lower()
        mdoc = _map_doc(f)
        title = str(mdoc.get("title") or name.capitalize())
        brought = {}
        for k, t in enumerate(mdoc.get("travel") or [], 1):
            m = str(t.get("map") or "sw").lower()
            if m not in missions.FREE_ROAM_MAPS:
                raise ValueError(f"maps/{f.name}: travel {k}: a pilot stands on {', '.join(missions.FREE_ROAM_MAPS)}"
                                 f" (free roam), not {m!r}")
            pos = [float(v) for v in t.get("position") or []]
            if len(pos) != 3:
                raise ValueError(f"maps/{f.name}: travel {k}: \"position\" is [x, y, z]")
            actor = f"foundry_travel_{name}_{k}"
            out.append((actor, m, {"from": t.get("template") or TRAVEL_PILOT, "name": actor, "position": pos,
                                   "yaw": float(t.get("heading") or 0), **_pilot_set(f, f"travel {k}", t)}))
            data.travel_pilots = getattr(data, "travel_pilots", []) + [{
                "map": m, "actor": actor, "to": name, "prompt": str(t.get("prompt") or f"Travel to {title}"),
                "title": title, "question": str(t.get("question") or f"Travel to {title}?")}]
            # back where its "arrive" says, else beside this pilot
            arrive = t.get("arrive") or {}
            brought.setdefault(m, ([float(v) for v in arrive["position"]] if arrive.get("position")
                                   else default_arrive(pos), float(arrive.get("heading", t.get("heading") or 0))))
            result.changes.append(f"travel pilot {actor}: on {m.upper()}, takes you to {name}")
        back = mdoc.get("return")
        if back:
            to = str(back.get("to") or next(iter(brought), "sw")).lower()
            if to not in missions.FREE_ROAM_MAPS:
                raise ValueError(f"maps/{f.name}: return: \"to\" is {' or '.join(missions.FREE_ROAM_MAPS)}, not {to!r}")
            pos = [float(v) for v in back.get("position") or []]
            if len(pos) != 3:
                raise ValueError(f"maps/{f.name}: return: \"position\" is [x, y, z]")
            actor = f"foundry_return_{name}"
            out.append((actor, name, {"from": back.get("template") or TRAVEL_PILOT, "name": actor, "position": pos,
                                      "yaw": float(back.get("heading") or 0), **_pilot_set(f, "return", back)}))
            data.new_map_pilots = getattr(data, "new_map_pilots", {})
            region = {"sw": "the South", "nw": "the North"}[to]
            data.new_map_pilots.setdefault(name, []).append({
                "map": name, "actor": actor, "to": to, "prompt": str(back.get("prompt") or f"Travel back to {region}"),
                "title": region[4:], "question": str(back.get("question") or f"Travel back to {region}?"),
                "arrive": brought[to][0] if to in brought else None,
                "arrive_heading": brought[to][1] if to in brought else None})
            data.travel_arrive = True
            result.changes.append(f"travel pilot {actor}: on {name}, takes you back to {to.upper()}"
                                  + (" (beside the pilot there)" if brought.get(to) else ""))
        # tunnels ("tunnels", 0.384): each end in a layer of its own that
        # loads with the map, like the pilots
        tun = missions.tunnels(f"maps/{f.name}", name, mdoc)
        for t in tun:
            for e in t["ends"]:
                out.append((e["actor"], name, {"from": e["template"] or EXIT_TEMPLATE, "name": e["actor"],
                                               "position": e["position"], "yaw": e["heading"]}))
            result.changes.append(f"tunnel {t['name']} on {name}: both ways"
                                  + (f", open after {t['after']}" if t["after"] else ""))
        if tun:
            data.new_map_tunnels = getattr(data, "new_map_tunnels", {})
            data.new_map_tunnels[name] = tun
        # HQ interiors ("interiors"): each faction's guard, the way in, in a
        # layer of its own that loads with the map, like the pilots.
        inside = missions.interiors(f"maps/{f.name}", name, mdoc)
        for fac, i in inside.items():
            out.append((i["guard"], name, {"from": i["template"], "name": i["guard"], "position": i["gpos"],
                                           "yaw": i["gheading"]}))
            ch = i.get("chair")
            if ch and ch.get("place"):
                # no chair of the mod's: retail's of its style, in the player's
                # frame (missions.chair_placement)
                tpl, pos, yaw = missions.chair_placement(ch)
                ch["object"] = f"foundry_hqchair_{name.lower()}_{fac}"
                spec = {"from": tpl, "name": ch["object"], "position": pos, "yaw": yaw}
                if ch["style"] == "allies":
                    _seated_allies_chair(data)
                    spec["set"] = {"GeometryFile": missions.SEATED_ALLIES_CHAIR}
                out.append((ch["object"], name, spec))
            if i.get("exit_position") and not i.get("door"):
                # an exit point: retail's way out there, an invisible usable
                # cube (template_hq-<faction>-useable, allieshq_cube) with a
                # gold ring, used to leave (briefing_utilities' EnableExit)
                door = f"foundry_hqexit_{name.lower()}_{fac}"
                # retail's cube as it is: usable with E (0.245). Drawn as
                # global_invisible it wasn't (0.247), and no ring showed on
                # either; the game draws these rings on characters only (an
                # exit "object" that's a person by the door gets one)
                out.append((door, name, {"from": EXIT_TEMPLATE, "name": door, "position": i["exit_position"],
                                         "yaw": 0.0}))
                i["door"] = door
            result.changes.append(f"HQ interior {fac} on {name}: guard {i['guard']} ({i['template']}), "
                                  f"{len(i['leaders'])} leaders, out by {i['door']}")
        if inside:
            data.new_map_interiors = getattr(data, "new_map_interiors", {})
            data.new_map_interiors[name] = inside
    return out

def _mission_order(projects):
    """(project, mod name, mission file) for every mod's missions, ordered so
    a mission that goes "after" another mod's mission is added after it."""
    from .. import missions
    items = []
    for project, pname in projects:
        d = project / "missions"
        for f in sorted(d.glob("*.json")) if d.is_dir() else []:
            map_, faction, number = missions.parse_id(f.stem.lower())
            after = json.loads(f.read_text(encoding="utf-8")).get("after")
            items.append(((map_, faction, number), (map_, faction, after), project, pname, f))
    provided = {it[0] for it in items}
    done, ordered = set(), []
    while len(ordered) < len(items):
        progress = False
        for it in items:
            if it[0] in done:
                continue
            if it[1] in provided and it[1] not in done and it[1] != it[0]:
                continue
            ordered.append(it)
            done.add(it[0])
            progress = True
        if not progress:
            raise ValueError("missions go after each other in a loop: " +
                             ", ".join(it[4].stem for it in items if it[0] not in done))
    return [(project, pname, f) for _, _, project, pname, f in ordered]

def mission_drafts(doc):
    """What a mission file has left unfinished (no squad, zone, time...): the
    build writes no script for it until these are done."""
    drafts = [f"objective {i}" for i, o in enumerate(doc.get("objectives") or [], 1)
              if (o.get("type") in ("destroy", "escort", "subdue", "use", "verify") and not (o.get("squad") or o.get("targets") or o.get("squads")))
              or (o.get("type") in ("goto", "escort", "deliver", "hold") and not o.get("zone"))
              or (o.get("type") in ("hold", "fast") and not o.get("seconds"))
              or (o.get("type") == "deliver" and not (o.get("vehicle") or o.get("vehicles")))
              or str(o.get("reveal") or "") in ("zone:", "dead:")]
    drafts += [f"wave {k}" for k, w in enumerate(doc.get("waves") or [], 1) if not w.get("squad") and not w.get("objects")]
    drafts += [f"fail condition {k}" for k, c in enumerate(doc.get("fail") or [], 1)
               if (c.get("type") in ("dies", "hostile") and not (c.get("squad") or c.get("targets")))
               or (c.get("type") == "alarm" and not c.get("targets"))
               or (c.get("type") == "spotted" and not c.get("faction"))
               or (c.get("type") == "leave" and not c.get("zone"))
               or (c.get("type") == "timer" and not c.get("seconds"))
               or str(c.get("from") or "") in ("zone:", "dead:")]
    return drafts

def _mission_names(doc):
    """(zones, paths, named objects) a mission file uses."""
    objs = doc.get("objectives") or []
    zones = {o.get("zone") for o in objs} | {c.get("zone") for c in doc.get("fail") or []}
    for key, items in (("reveal", objs), ("when", doc.get("radio") or []), ("when", doc.get("orders") or []),
                       ("when", doc.get("waves") or []), ("from", doc.get("fail") or [])):
        zones |= {str(x[key])[5:] for x in items if str(x.get(key) or "").startswith("zone:")}
    zones.discard(None)
    zones.discard("")
    paths = {o.get("to") for o in doc.get("orders") or [] if o.get("do") == "path"}
    objects = {t.lower() for o in objs for t in (o.get("targets") or [])}
    objects |= {t.lower() for o in objs for t in (o.get("with") or [])}
    objects |= {o["vehicle"].lower() for o in objs if o.get("vehicle")}
    return zones, paths, objects

def _crew_resolver(data, folder, layers):
    """0.596: crew(name, template=False) -> {"d": template, "g": template}: who
    a vehicle comes with at the wheel and at the gun (RiderOccupant_X by
    RiderType_X), from where the mission's layers place it ("from", "set") or
    from a template: the mod's own (its maps' "templates") over the game's."""
    from .. import find
    folder = Path(folder)
    own = {}
    for f in sorted((folder / "maps").glob("*.json")) if (folder / "maps").is_dir() else []:
        for t in _doc(f).get("templates") or []:
            if isinstance(t, dict) and t.get("as") and t.get("template"):
                own[str(t["as"]).lower()] = t

    def props(template, depth=0):
        t = own.get(template.lower())
        if t and depth < 8:
            out = dict(props(str(t["template"]), depth + 1))
            out.update({str(k).lower(): str(v) for k, v in (t.get("set") or {}).items()})
            return out
        if getattr(data, "_template_props", None) is None:
            arcs = [data.archive(n) for n in ARCHIVES if (data.dir / n).exists()]
            data._template_props = {}
            for o in find.objects(arcs):
                if o["name"].lower().startswith("template_"):
                    data._template_props.setdefault(o["name"].lower(), {str(k).lower(): str(v) for k, v in o["properties"]})
        return data._template_props.get(template.lower()) or {}

    def crew(name, template=False):
        if template:
            p = props(name)
        else:
            p = {}
            for _, ldoc in layers:
                for o in ldoc.get("objects") or []:
                    if str(o.get("name", "")).lower() == name.lower() and o.get("from"):
                        p = dict(props(str(o["from"])))
                        p.update({str(k).lower(): str(v) for k, v in (o.get("set") or {}).items()})
        out = {}
        for c in "abcdefg":
            seat = {"driver": "d", "gunner": "g"}.get(p.get(f"ridertype_{c}", "").strip().lower())
            occ = p.get(f"rideroccupant_{c}", "").strip()
            if seat and occ.lower().startswith("template_"):
                out.setdefault(seat, occ)
        return out
    return crew

def mission_resolvers(folder, asset_id, map_, doc, fname):
    """(squad_members, zone_centre, used, layers) for writing a mission's
    script: squads and zones come from the mission's own layer or a layer of
    the mod that loads with the map; "used" collects those map layers (they
    load only in free roam, so the script loads them)."""
    layers = []
    for lf in sorted((folder / "encounters").glob("*.json")) if (folder / "encounters").is_dir() else []:
        ldoc = _doc(lf)
        if lf.stem.lower() == asset_id or ((ldoc.get("map") or "").lower() == map_ and ldoc.get("load") == "map"):
            layers.append((lf.stem, ldoc))
    used = set()

    def squad_members(name):
        # "encounter:squad", or a squad name alone (every squad of that name).
        enc, _, sq = name.rpartition(":")
        found, there = [], False
        for stem, ldoc in layers:
            sqs = [(e["name"], s) for e in ldoc.get("encounters", []) for s in e.get("squads", [])]
            sqs += [(s.get("encounter", ""), s) for s in ldoc.get("game_squads", [])]
            hits = [s for en, s in sqs if s.get("name", "").lower() == sq.lower() and (not enc or en.lower() == enc.lower())]
            got = [mm["name"] for s in hits for mm in s.get("members", [])]
            if hits and stem.lower() != asset_id:
                used.add(stem)
            there = there or bool(hits)
            found += got
        if not found and there and enc:
            # 0.517: a squad with no placed men (its men join as the mission runs)
            return []
        if not found:
            raise ValueError(f"missions/{fname}: no squad {name!r} in encounters/{asset_id}.json "
                             "or a layer of this mod that loads with the map")
        return found

    zones, paths, objects = _mission_names(doc)
    for stem, ldoc in layers:
        if stem.lower() != asset_id and (zones & set(ldoc.get("boundaries") or {})
                                         or paths & set(ldoc.get("paths") or {})
                                         or objects & {str(x.get("name", "")).lower() for x in ldoc.get("objects") or []}):
            used.add(stem)

    # 0.471: the people of the mission's own layer (its squads' members), which
    # "max_alive" counts as the contract runs
    squad_members.own = [mm["name"] for stem, ldoc in layers if stem.lower() == asset_id
                         for s in [s for e in ldoc.get("encounters", []) for s in e.get("squads", [])]
                         + list(ldoc.get("game_squads", [])) for mm in s.get("members", []) if mm.get("name")]

    # 0.548: everyone and everything the mission's own layer places (its
    # squads' members and its named objects: its wave layers are split from
    # it), removed if the contract fails or is cancelled (foundry_Cleanup)
    squad_members.layer_all = list(dict.fromkeys(
        [mm["name"] for stem, ldoc in layers if stem.lower() == asset_id
         for s in [s for e in ldoc.get("encounters", []) for s in e.get("squads", [])]
         + list(ldoc.get("game_squads", [])) for mm in s.get("members", []) if mm.get("name")]
        + [str(o["name"]) for stem, ldoc in layers if stem.lower() == asset_id
           for o in ldoc.get("objects") or [] if o.get("name")]))

    def placed(name):
        # 0.580: "encounter:squad"'s placed members and where ("spawn_log")
        enc, _, sq = name.rpartition(":")
        squad_members(name)   # raises if there's no such squad
        out = []
        for _, ldoc in layers:
            sqs = [(e["name"], s) for e in ldoc.get("encounters", []) for s in e.get("squads", [])]
            sqs += [(s.get("encounter", ""), s) for s in ldoc.get("game_squads", [])]
            out += [(mm["name"], mm.get("position")) for en, s in sqs
                    if s.get("name", "").lower() == sq.lower() and (not enc or en.lower() == enc.lower())
                    for mm in s.get("members", []) if mm.get("name")]
        return out
    squad_members.placed = placed

    # 0.605: name (lower) -> the path it's placed with, which a guarded zone's
    # people get back at the stand-down
    squad_members.patrols = {}
    for _, ldoc in layers:
        for mm in [m for s in [s for e in ldoc.get("encounters", []) for s in e.get("squads", [])]
                   + list(ldoc.get("game_squads", [])) for m in s.get("members", [])] + list(ldoc.get("objects") or []):
            path = next((v for k, v in (mm.get("set") or {}).items() if str(k).lower() == "path"), None)
            if mm.get("name") and isinstance(path, str) and path.strip().lower() not in ("", "none"):
                squad_members.patrols.setdefault(str(mm["name"]).lower(), path)

    def zone_centre(name):
        for _, ldoc in layers:
            zone = (ldoc.get("boundaries") or {}).get(name)
            pts = zone.get("points") if isinstance(zone, dict) else None
            if pts:
                return [sum(p[k] for p in pts) / len(pts) for k in range(3)]
        return None

    def point_centre(enc, name):
        # 0.514: the middle of an encounter's point set ("distance_log" "to")
        for _, ldoc in layers:
            for e in ldoc.get("encounters", []):
                if str(e.get("name", "")).lower() == enc.lower():
                    pts = (e.get("points") or {}).get(name)
                    if pts:
                        return [sum(p[k] for p in pts) / len(pts) for k in range(3)]
        return None
    zone_centre.point = point_centre

    def zone_points(name):
        # 0.580: a zone's corners (a remove action's "check_zone")
        for _, ldoc in layers:
            zone = (ldoc.get("boundaries") or {}).get(name)
            pts = zone.get("points") if isinstance(zone, dict) else None
            if pts:
                return [list(p) for p in pts]
        return None
    zone_centre.points = zone_points

    def path_end(name):
        # 0.580: a path's last point (a oneway path order's arrival by distance)
        for _, ldoc in layers:
            p = (ldoc.get("paths") or {}).get(name)
            pts = p.get("points") if isinstance(p, dict) else p if isinstance(p, list) else None
            if pts and isinstance(pts[-1], list) and len(pts[-1]) == 3:
                return list(pts[-1])
        return None
    zone_centre.path_end = path_end

    def path_points(name):
        # 0.588: a path's points (a runner's speed change re-issued only with
        # the nearest node ahead of him: closestnode turned him back)
        for _, ldoc in layers:
            p = (ldoc.get("paths") or {}).get(name)
            pts = p.get("points") if isinstance(p, dict) else p if isinstance(p, list) else None
            if pts and all(isinstance(q, list) and len(q) == 3 for q in pts):
                return [list(q) for q in pts]
        return None
    zone_centre.path_points = path_points

    def path_rest(name):
        # 0.602: a path's longest pause at a point, seconds (0: none)
        for _, ldoc in layers:
            p = (ldoc.get("paths") or {}).get(name)
            if isinstance(p, dict) and p.get("pauses"):
                ps = p["pauses"]
                return max([float(v) for v in (ps.values() if isinstance(ps, dict) else ps)
                            if isinstance(v, (int, float))] or [0.0])
        return 0.0
    zone_centre.path_rest = path_rest

    return squad_members, zone_centre, used, layers

def check_mission(folder, asset_id, known=None):
    """The editor's Check: what would stop this mission's script being
    written, or break it in game, as the build sees it. {"problems": [...],
    "notes": [...]}; no problems means the build writes its script. known:
    the names the game's scripts define or call, to check the script's calls."""
    from .. import missions, hqsequence, luacheck
    folder = Path(folder)
    problems, notes = [], []
    p = folder / "missions" / f"{asset_id}.json"
    if not p.exists():
        return {"problems": [f"no mission file missions/{asset_id}.json yet (save it first)"], "notes": []}
    doc = _doc(p)
    try:
        map_, faction, number = missions.parse_id(asset_id)
    except ValueError as e:
        return {"problems": [str(e)], "notes": []}
    if not doc.get("objectives"):
        problems.append("no objectives yet")
    drafts = mission_drafts(doc)
    if drafts:
        problems.append(f"not finished: {', '.join(drafts)}")
    if (folder / "scripts" / f"{asset_id}.lua").exists():
        notes.append(f"scripts/{asset_id}.lua is the mod's own script: the objectives aren't used")
    if not (folder / "encounters" / f"{asset_id}.json").exists():
        notes.append(f"no layer encounters/{asset_id}.json yet (Add squad or Add zone makes it)")
    if doc.get("objectives") and not drafts:
        squad_members, zone_centre, used, layers = mission_resolvers(folder, asset_id, map_, doc, p.name)
        try:
            body = missions.objectives_script(asset_id, doc, squad_members, sorted(used), zone_centre)
        except ValueError as e:
            problems.append(str(e))
        else:
            # as the game's Lua will compile it (known: the game's own names, to check calls too)
            lua = luacheck.check(body) or (luacheck.unknown(body, known) if known else []) + luacheck.choices(body)
            problems += [f"the script it writes: {p}" for p in lua]
        zones, paths, _ = _mission_names(doc)
        known_zones = set().union(*[set(l.get("boundaries") or {}) for _, l in layers]) if layers else set()
        known_paths = set().union(*[set(l.get("paths") or {}) for _, l in layers]) if layers else set()
        for z in sorted(zones - known_zones):
            problems.append(f"zone {z!r} isn't in the mission's layer or a map layer of this mod")
        for x in sorted(paths - known_paths):
            problems.append(f"path {x!r} isn't in the mission's layer or a map layer of this mod")
        if used:
            notes.append(f"loads the map layers {', '.join(sorted(used))} during the mission")
    if doc.get("waves"):
        lp = folder / "encounters" / f"{asset_id}.json"
        try:
            missions.split_waves(asset_id, doc, _doc(lp) if lp.exists() else {})
        except ValueError as e:
            problems.append(str(e))
    contact = doc.get("contact")
    if isinstance(contact, dict) and contact.get("position"):
        try:
            missions.marker_type(contact, faction)
        except ValueError as e:
            problems.append(str(e))
    if doc.get("hq"):
        try:
            hqsequence.plan(asset_id, doc, missions.parse_id)
        except ValueError as e:
            problems.append(str(e))
    if doc.get("test_from"):
        notes.append(f"TESTING: it starts at objective {doc['test_from']} (the ones before are skipped); "
                     "set it back to the first before sharing the mod")
    if contact is False and not doc.get("hq"):
        notes.append("no mission giver: it starts only from its Lua line")
    return {"problems": problems, "notes": notes}

def _speaker_names(data, where, asset_id, on, names, result):
    """0.459: voiced lines' speaker names (interface.subtitlename.<bank>, as
    missions.speaker_name sets them) are the game's own keys: a new map's go
    in as its own text (shown while it's loaded, Foundry_MapText), so the
    game's maps keep retail's names; one name per bank across a map's
    missions (two would show one mission's under the other's lines)."""
    banks = data.speaker_banks = getattr(data, "speaker_banks", {})
    for k, v in names.items():
        had = banks.get((on, k.lower()))
        if had and had[0] != v:
            raise ValueError(f"{where}: speaker {v[:-2]!r} on bank {k.rsplit('.', 1)[1]}, but {had[1]} (on {on} "
                             f"too) speaks there as {had[0][:-2]!r}: the game names a voiced line's speaker by "
                             f"its bank, one name per map")
        banks[(on, k.lower())] = (v, asset_id)
    if on in getattr(data, "new_maps", set()):
        _map_strings(data, on, names, where)
    else:
        _set_strings(data, names)
        # (an unrecorded line's bank is its own: no voice of the game's has it)
        names = {k: v for k, v in names.items() if not k.startswith("interface.subtitlename.fs")}
    if names and on not in getattr(data, "new_maps", set()):
        result.warnings.append(f"{where}: speaker names on {on}, a game map, rename those banks' speakers "
                               f"everywhere ({', '.join(sorted(names))})")


def _apply_missions(data, folder, result, files=None):
    """missions/<map>_<faction><n>.json: a new contract in a faction's arc."""
    from .. import missions
    if files is None:
        files = sorted((folder / "missions").glob("*.json")) if (folder / "missions").is_dir() else []
    contracts = []
    for f in files:
        asset_id = f.stem.lower()
        map_, faction, number = missions.parse_id(asset_id)
        doc = _doc(f)
        play = missions.play_map(asset_id, doc)
        if play:
            if play in missions.MAPS:
                raise ValueError(f"missions/{f.name}: \"map\": {play!r} is a free-roam map; a mission is played "
                                 f"on its own arc's map ({map_}) or on a mod's new map")
            if play not in getattr(data, "new_maps", ()):
                raise ValueError(f"missions/{f.name}: \"map\": {play!r} isn't a mod's new map (maps/{play}.json)")
            data.map_missions = getattr(data, "map_missions", {})
            data.map_missions.setdefault(play, []).append(asset_id)
        hit = [(a, r) for a, r in data.records(SCRIPT) if r.key == name_hash("util_misc")]
        if not hit:
            raise ValueError("the game data has no util_misc script (needed for mission arcs)")
        from .. import hqsequence
        try:
            insertion = hqsequence.plan(asset_id, doc, missions.parse_id)
        except ValueError as e:
            raise ValueError(f"missions/{f.name}: {e}") from None
        for k, (a, r) in enumerate(hit):
            old = script.decode(data.current(a, r))
            before = missions.arc(old.source, faction, map_)
            if k == 0 and doc.get("after") is not None and doc["after"] != (before[-1] if before else None) \
                    and number not in before:
                # Once a number in the middle of the arc; that shifts every
                # later retail position (chapters, face cards, aces, the end).
                result.warnings.append(f"missions/{f.name}: \"after\": {doc['after']} is ignored; the mission goes "
                                       f"at the end of the {faction} {map_} arc. To have the HQ offer it between "
                                       f"retail contracts, use \"hq\": {{\"after\": <arc position>}}")
            text = missions.add_to_arc(old.source, faction, map_, number)
            data.set(a, r, script.encode(script.with_source(old, text)))
        lists = [(a, r) for a, r in data.records(name_hash("list")) if r.key == name_hash(map_)]
        if not lists:
            raise ValueError(f"the game data has no {map_} load list")
        for a, r in lists:
            text_list = missions.add_to_list(data.current(a, r).decode("latin-1"), "script", asset_id)
            data.set(a, r, text_list.encode("latin-1"))
        path = "DATAxbox/mission.ini"
        ini = data.files[path].decode("latin-1") if path in data.files else \
            (data.dir / "mission.ini").read_bytes().decode("latin-1")
        _, probe_section = missions.add_to_mission_ini(ini, asset_id)       # the section name only
        strings, ini_text, mail = missions.text_plan(asset_id, doc, probe_section)
        overrides = {**ini_text, **(doc.get("ini") or {})}
        if doc.get("objectives"):
            overrides["BonusFee"] = ini_text["BonusFee"]     # flat bonus + bonus objectives' rewards
        if insertion and not any(k.lower() == "chapter" for k in (doc.get("ini") or {})):
            # the copied section has the faction's first mission's chapter
            overrides["Chapter"] = hqsequence.ini_chapter(insertion["chapter"])
        ini, section = missions.add_to_mission_ini(ini, asset_id, overrides)
        listed = missions.mission_count(ini)
        if listed > missions.MAX_MISSIONS:
            raise ValueError(
                f"mission {asset_id}: mission.ini would list {listed} contracts, and the game holds "
                f"{missions.MAX_MISSIONS}: past that it hangs at start-up, before the main menu (its mission "
                f"table, read at boot, asks for the same entry forever). Retail lists 52, so the mods turned "
                f"on can add {missions.MAX_MISSIONS - 52} new contracts in all")
        data.files[path] = ini.encode("latin-1")
        done = missions.done_mail(asset_id, doc, probe_section.replace("_", ""))      # as text_plan keyed it
        extra = [m[:4] for m in missions.action_mails(asset_id, doc, probe_section.replace("_", ""))]
        for m in [x for x in (mail, done) if x] + extra:
            mpath = "DATAxbox/DATAPOD/emails.ini"
            mails = data.files[mpath].decode("latin-1") if mpath in data.files else \
                (data.dir / "DATAPOD" / "emails.ini").read_bytes().decode("latin-1")
            data.files[mpath] = missions.add_mail(mails, *m).encode("latin-1")
        # Titles and descriptions go in the always-loaded missioninfo text;
        # the mission's own strings (mail, objectives) in a text record named
        # after the mission, which its layer loads, as retail missions do.
        shared = {k: v for k, v in strings.items() if k.lower().startswith("missioninfo.")
                  or (k.lower().startswith("mail.") and k.lower().endswith(".dateline"))}    # with retail's, in "mail"
        own = {k: v for k, v in strings.items() if k not in shared}
        # 0.459: voiced lines' speaker names: the map's own text (_speaker_names)
        names = {k: v for k, v in own.items() if k.lower().startswith("interface.subtitlename.")}
        if names:
            own = {k: v for k, v in own.items() if k not in names}
            _speaker_names(data, f"missions/{f.name}", asset_id, (play or map_).lower(), names, result)
        if shared:
            _set_strings(data, shared)
        if own:
            if any(r.key == name_hash(asset_id) for _, r in data.records(REGISTRY, ("english.dsk",))):
                raise ValueError(f"missions/{f.name}: english.dsk already has text named {asset_id}")
            reg = registry.Registry(registry.new_record())
            reg.apply(own)
            data.new("english.dsk", name_hash(asset_id), REGISTRY, reg.to_bytes())
            layer_list = data.find_added(name_hash(asset_id), name_hash("list"))
            if layer_list is None:
                result.warnings.append(f"missions/{f.name}: its strings are in text {asset_id}, which only loads "
                                       f"with layer {asset_id} (add encounters/{asset_id}.json)")
            else:
                text_list = missions.add_to_list(layer_list.decode("latin-1"), "registry", asset_id)
                data.replace_added(name_hash(asset_id), name_hash("list"), text_list.encode("latin-1"))
        known = {r.key for _, r in data.records(SCRIPT)} | {k for k, kind, _ in data.added() if kind == SCRIPT}
        drafts = mission_drafts(doc)
        if drafts:
            # 0.548: an error, not a warning: the contract was listed with no
            # script and started in game with nothing (sw_allies24, 0.538-0.546)
            raise ValueError(f"missions/{f.name}: {', '.join(drafts)} isn't finished (no squad, zone, time or "
                             "vehicle yet): the contract would be offered in game with no script. Finish it, "
                             "or move the file out of missions/ until it is")
        if doc.get("objectives") and not drafts and name_hash(asset_id) not in known:
            # No script of the mod's own: one written from the objectives.
            # Squads: in the mission's layer, or a layer of the mod that loads
            # with the map (there during the mission too).
            squad_members, zone_centre, used, _ = mission_resolvers(folder, asset_id, map_, doc, f.name)
            squad_members.crew = _crew_resolver(data, folder, _)      # 0.596: who chasing vehicles come with
            missions.objectives_script(asset_id, doc, squad_members)          # finds the layers used
            body = missions.objectives_script(asset_id, doc, squad_members, sorted(used), zone_centre)
            data.new("assets.dsk", name_hash(asset_id), SCRIPT, script.encode(script.new(asset_id, body)))
            known.add(name_hash(asset_id))
            extras_script = f"script written from {len(doc['objectives'])} objectives, "
            result.warnings += [f"missions/{f.name}: {w}" for w in missions.people_warnings(doc, squad_members)]
        else:
            extras_script = ""
        # 0.610: caught here, not in a playtest
        result.warnings += [f"missions/{f.name}: radio line {k} has no recording (a subtitle with no voice): "
                            f"{(who + ': ') if who else ''}{text[:60]}" for k, who, text in missions.unrecorded(doc)]
        if name_hash(asset_id) not in known:
            result.warnings.append(f"missions/{f.name}: no script {asset_id} (add scripts/{asset_id}.lua)")
        if not (folder / "encounters" / f"{asset_id}.json").exists():
            result.warnings.append(f"missions/{f.name}: no layer {asset_id} (mission_GenericInit loads it; "
                                   f"add encounters/{asset_id}.json)")
        arc = missions.arc(text, faction, map_)
        extras = (f"{len(strings)} strings, " if strings else "") + ("opening mail, " if mail else "") + extras_script
        if doc.get("contact", True) is not False:
            contact, contact_strings = missions.contract(
                asset_id, doc, missions.section_value(ini, section, "MissionTitleDbKey"),
                missions.section_value(ini, section, "ShortDescriptionDbKey"))
            contracts.append(contact)
            _set_strings(data, contact_strings)
            extras += (f"offered inside the {faction} HQ on {contact['map']}, " if contact.get("interior")
                       else f"a contact at the {faction} HQ, ")
        if insertion:
            insertion["title_key"] = missions.section_value(ini, section, "MissionTitleDbKey")
            insertion["description_key"] = missions.section_value(ini, section, "ShortDescriptionDbKey")
            data.hq_insertions = getattr(data, "hq_insertions", []) + [insertion]
            extras += (f"offered by the {faction} HQ bouncer after its contract {insertion['after']} "
                       f"(chapter {insertion['chapter']}), ")
            result.warnings += [f"missions/{f.name}: \"hq\": {n}" for n in insertion["notes"]]
        if play:
            extras += f"played on {play} (the contract takes the player there), "
        result.changes.append(f"mission {asset_id}: [{section}] in mission.ini, {extras}script listed in {map_}, "
                              f"{faction} {map_} arc now {arc} "
                              f"(start it with DebugSkipToMission('{faction}', {number}))")
    return contracts

def _apply_contracts(data, contracts, result, insertions=()):
    """Contacts at faction HQs that offer mod missions, and missions the HQ
    bouncers offer in their contract sequence ("hq"; see _apply_hq_sequence)."""
    from .. import missions
    data.contract_maps = {c["map"] for c in contracts} | {c["play"] for c in contracts if c.get("play")}
    # a contract played on a new map: its layer (named for the mission) loads there
    data.play_layers = {c["id"].lower(): c["play"].lower() for c in contracts if c.get("play")}
    data.interior_contracts = [c for c in contracts if c.get("interior")]
    data.all_contracts = list(contracts)
    body = missions.contracts_script(contracts, insertions, getattr(data, "milestones", None))
    key = name_hash(missions.CONTRACTS_SCRIPT)
    if any(r.key == key for _, r in data.records(SCRIPT)):
        raise ValueError(f"the game already has a script named {missions.CONTRACTS_SCRIPT}")
    data.new("assets.dsk", key, SCRIPT, script.encode(script.new(missions.CONTRACTS_SCRIPT, body)))
    for map_ in sorted({c["map"] for c in contracts} | {"sw", "nw"}):
        for a, r in data.records(name_hash("list")):
            if r.key == name_hash(map_):
                text_list = missions.add_to_list(data.current(a, r).decode("latin-1"), "script",
                                                 missions.CONTRACTS_SCRIPT)
                data.set(a, r, text_list.encode("latin-1"))
    hit = [(a, r) for a, r in data.records(SCRIPT) if r.key == name_hash("global")]
    if not hit:
        raise ValueError("the game data has no global script to hook the contacts into")
    for a, r in hit:
        old = script.decode(data.current(a, r))
        data.set(a, r, script.encode(script.with_source(old, missions.patch_global(old.source))))
    if contracts:
        result.changes.append(f"contacts: {', '.join(c['id'] for c in contracts)} offered at faction HQs "
                              f"(global's LoadNoMissionState runs {missions.CONTRACTS_SCRIPT})")

def _apply_hq_sequence(data, insertions, result):
    """Mod missions offered by their faction's own HQ bouncer between its
    retail contracts: text patches into util_misc, bouncer, global and
    gameflow (hqsequence.PATCHES), which foundry_contracts' functions drive."""
    from .. import hqsequence
    for name, patch in hqsequence.PATCHES:
        hit = [(a, r) for a, r in data.records(SCRIPT) if r.key == name_hash(name)]
        if not hit:
            raise ValueError(f"the game data has no {name} script (needed for \"hq\" missions)")
        for a, r in hit:
            old = script.decode(data.current(a, r))
            data.set(a, r, script.encode(script.with_source(old, patch(old.source))))
    result.changes.append("HQ sequence: " + "; ".join(
        f"{c['id']} after {c['faction']} contract {c['after']} on {c['map'].upper()} (chapter {c['chapter']})"
        for c in insertions) + " (util_misc, bouncer, global and gameflow patched)")

def _apply_welcome_mail(data, folder, pname, result):
    """mod.json "welcome_mail" {sender, subject, body, map?}: a mail in
    emails.ini, its strings, and foundry_layers posting it once per save
    when free roam first starts on its map (missions.welcome_mail)."""
    from .. import missions
    meta = Path(folder) / "mod.json"
    if not meta.exists():
        return
    m = json.loads(meta.read_text(encoding="utf-8")).get("welcome_mail")
    if not m:
        return
    mail = missions.welcome_mail(pname, m)
    slot = _add_fixed_mail(data, mail[:4])
    mail = mail + (slot,)
    _set_strings(data, mail[4])
    data.welcome = getattr(data, "welcome", []) + [mail]
    result.changes.append(f"welcome mail {mail[0]}: posted once per save when free roam starts on {mail[5].upper()}")

def _add_fixed_mail(data, mail):
    """A mail (id, sender, subject key, body key) in emails.ini right after
    the game's own and the mails added this way before it; returns its place.
    A save keeps its inbox as positions in emails.ini (Mail_Post 0xCE860 ->
    0xCE010 stores the mail's table index), so a mail that moves shows as
    another one. These go ahead of mission mails (which come and go as a mod
    grows), and their place goes in the "posted" flag: a save holding another
    place posts it again."""
    from .. import missions
    mpath = "DATAxbox/DATAPOD/emails.ini"
    retail = (data.dir / "DATAPOD" / "emails.ini").read_bytes().decode("latin-1")
    mails = data.files[mpath].decode("latin-1") if mpath in data.files else retail
    at = getattr(data, "welcome_end", None)
    head = retail.rstrip("\r\n")
    if at is None:
        at = len(head) if mails.startswith(head) else len(mails.rstrip("\r\n"))
    added = missions.add_mail(mails[:at], *mail)
    rest = mails[at:]
    nl = "\r\n" if "\r\n" in mails else "\n"
    slot = len(re.findall(r"^\[Mail\]", added, re.M)) - 1
    added = added.rstrip("\r\n")
    data.welcome_end = len(added)
    data.files[mpath] = (added + (rest if rest.strip() else nl)).encode("latin-1")
    if re.search(r"^Id\s+%s\s*$" % re.escape(mail[0]), rest, re.M | re.I):
        raise ValueError(f"emails.ini already has a mail {mail[0]!r}")
    return slot

def _usable_chairs(data, result):
    """Each interior's chair (maps json "interiors" "chair" "object") made
    usable as retail's HQ chairs are (template_hq-<faction>-chair:
    objectType building, isusable TRUE): a static prop never shows a use
    prompt, so a player seated in it could never stand up (a mod's chairs,
    copies of a static tent, did that)."""
    want = {}
    for m, inside in (getattr(data, "new_map_interiors", {}) or {}).items():
        for f, i in inside.items():
            if i.get("chair"):
                want[i["chair"]["object"].lower()] = (m, f)
    if not want:
        return
    found = set()
    for arch, recs in data.add.items():
        for n, (key, kind, body) in enumerate(recs):
            if kind != WORLD:
                continue
            try:
                doc = world.to_json(body)
            except Exception:                      # noqa: BLE001 - not ours to judge here
                continue
            changed = False
            for c in doc["chunks"]:
                name = str(c.get("template") or "").lower()
                if c.get("tag") != "inst" or name not in want:
                    continue
                found.add(name)
                props = [list(p) for p in c.get("properties") or []]
                for k, v in (("objectType", "building"), ("isusable", "TRUE")):
                    hit = [p for p in props if str(p[0]).lower() == k.lower()]
                    if hit and str(hit[0][1]).lower() == v.lower():
                        continue
                    if hit:
                        hit[0][1] = v
                    else:
                        props.append([k, v])
                    changed = True
                c["properties"] = props
            if changed:
                recs[n] = (key, kind, world.from_json(doc))
    for name in sorted(found):
        result.changes.append(f"HQ chair {name}: usable, as retail's (objectType building, isusable TRUE)")
    for name in sorted(set(want) - found):
        m, f = want[name]
        result.warnings.append(f"maps/{m}.json: {f}'s chair {name!r} isn't an object this mod places: the player "
                               f"isn't seated (nothing would take the \"Stand up\" prompt)")

def _apply_deck_mails(data, result):
    """Each mod deck's "unlock_mail" (deck.py unlock_mail): in emails.ini
    after the welcome mails, its strings, and foundry_deck written again to
    post it when the suit's meter reaches its mark."""
    from .. import deck as deckmod
    decks = getattr(data, "decks", None) or []
    mails = {}
    for d in decks:
        mail = deckmod.unlock_mail(d)
        if not mail:
            continue
        mails[(d["map"], d["suit"])] = (mail[0], _add_fixed_mail(data, mail[:4]))
        _set_strings(data, mail[4])
        result.changes.append(f"deck {d['suit']} on {d['map']}: unlock mail {mail[0]}, posted once per save when "
                              f"its intel meter reaches {d['unlock_mail']['mark']}")
    # 0.393: each number card's intel mail (retail's mail_cardinfo_<suit><rank>,
    # in the Deck folder), posted after a contract on the map
    intel = {}
    for d in decks:
        sent = []
        for rank, mid, sender, subj, body, strings, after in deckmod.intel_mails(d):
            intel[(d["map"], d["suit"], rank)] = (mid, _add_fixed_mail(data, (mid, sender, subj, body,
                                                                                deckmod.INTEL_FOLDER)), after)
            _set_strings(data, strings)
            sent.append(f"{rank}" + (f" (after {after})" if after else ""))
        if sent:
            result.changes.append(f"deck {d['suit']} on {d['map']}: intel mails for cards {', '.join(sent)}, one "
                                  f"posted after each contract done there")
    if mails or intel:
        key = name_hash(deckmod.SCRIPT)
        data.replace_added(key, SCRIPT, script.encode(script.new(deckmod.SCRIPT, deckmod.script(decks, mails, intel))))

def _apply_map_layers(data, result):
    """Mod layers marked "load": "map": a generated foundry_layers script loads
    them when free roam starts on their map (hooked into global's
    LoadNoMissionState, like the HQ contacts)."""
    from .. import missions
    key = name_hash(missions.LAYERS_SCRIPT)
    if any(r.key == key for _, r in data.records(SCRIPT)):
        raise ValueError(f"the game already has a script named {missions.LAYERS_SCRIPT}")
    data.new("assets.dsk", key, SCRIPT, script.encode(script.new(missions.LAYERS_SCRIPT,
                                                                missions.layers_script(getattr(data, "map_layers", []),
                                                                getattr(data, "travel_pilots", []),
                                                                getattr(data, "travel_arrive", False),
                                                                getattr(data, "welcome", []),
                                                                deck=bool(getattr(data, "decks", None)),
                                                                relations=[p for ps in getattr(data, "map_relations", {}).values()
                                                                           for p in ps],
                                                                moods=bool(getattr(data, "map_own_moods", None))))))
    for map_ in missions.FREE_ROAM_MAPS:
        for a, r in data.records(name_hash("list")):
            if r.key == name_hash(map_):
                text_list = missions.add_to_list(data.current(a, r).decode("latin-1"), "script", missions.LAYERS_SCRIPT)
                if getattr(data, "decks", None):
                    text_list = missions.add_to_list(text_list, "script", "foundry_deck")
                data.set(a, r, text_list.encode("latin-1"))
    hit = [(a, r) for a, r in data.records(SCRIPT) if r.key == name_hash("global")]
    if not hit:
        raise ValueError("the game data has no global script to hook map layers into")
    for a, r in hit:
        old = script.decode(data.current(a, r))
        data.set(a, r, script.encode(script.with_source(old, missions.patch_global_layers(old.source))))
    by_map = {}
    for l in getattr(data, "map_layers", []):
        by_map.setdefault(l["map"], []).append(l["layer"])
    result.changes.append("layers loaded with their map in free roam: " +
                          "; ".join(f"{m.upper()}: {', '.join(ls)}" for m, ls in sorted(by_map.items())))


# names from the build's other parts (imported last: the parts use each other)
from ._base import (ARCHIVES, REGISTRY, SCRIPT, WORLD)  # noqa: E402
from .text import (_map_strings, _set_strings)  # noqa: E402
from .objects import (_doc, _map_doc, _seated_allies_chair)  # noqa: E402
