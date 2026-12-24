"""New maps: their records, scripts, radar, ambience, detail textures and skies.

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


# The PDA map and the minimap draw a map's radar (its config's RadarTexture,
# "radar" when it names none) as 16 x 16 tiles, <radar>_X<i>Y<j> (0x2E7E94,
# loaded at level start by 0x181ED0): X along world x, Y along world z, each
# 1/16 of the terrain's own extent (size x spacing, centred on 0: 0xF89C0).
# Retail's are 32 x 32 DXT1 crops of a 512 x 512 image (rdrnw et al., which
# nothing draws whole). The image lies like the heightmap PNG: column = x,
# row = z.
RADAR_GRID = 16

RADAR_SIZE = 512

def _radar_tiles(rname, w, rgba):
    """(tile name, record) for each tile of a square radar image."""
    t = w // RADAR_GRID
    for x in range(RADAR_GRID):
        for y in range(RADAR_GRID):
            tile = b"".join(rgba[((y * t + j) * w + x * t) * 4:((y * t + j) * w + x * t + t) * 4] for j in range(t))
            tname = f"{rname}_x{x}y{y}"
            info = struct.pack("<6H3I", t, t, 1, 1, 1, 1, texture.DXT1, 0, 0)
            blank = texture.Texture(tname, t, t, 1, texture.DXT1, info, b"", 1, ())
            yield tname, texture.encode(texture.replace_image(blank, t, t, tile))

def _radar_image(path, where):
    w, h, rgba = png.decode(path.read_bytes())
    if w != h or w < 256 or w & (w - 1):
        raise ValueError(f"{where}: a radar image is square, 256, 512, 1024... pixels a side (this is {w}x{h})")
    while w > RADAR_SIZE:
        w, h, rgba = texture.downsample(rgba, w, h)
    return w, rgba

def _radar_names(folder):
    """Radar names of the mod's new maps (maps/<name>.json "radar", else rdr<name>)."""
    names = set()
    for f in sorted((folder / "maps").glob("*.json")) if (folder / "maps").is_dir() else []:
        try:
            given = json.loads(f.read_text(encoding="utf-8")).get("radar")
        except (ValueError, AttributeError):
            given = None
        names.add(str(given or f"rdr{f.stem}").lower())
    return names

def _map_radar(data, folder, name, mdoc, where, made):
    """The new map's radar: its image cut into tiles (maps/<name>.radar.png,
    else textures/<radar>.png), or a game radar it names. None for neither."""
    given = mdoc.get("radar")
    if given is not None and not re.fullmatch(r"[A-Za-z0-9_]+", str(given)):
        raise ValueError(f"{where}: \"radar\" is a texture name (letters, digits and _)")
    rname = str(given or f"rdr{name}")
    img = next((p for p in (folder / "maps" / f"{name}.radar.png", folder / "textures" / f"{rname}.png")
                if p.is_file()), None)
    game_has = any(r.key == name_hash(f"{rname}_x0y0") for _, r in data.records(texture.TEXTURE))
    if img is None:
        if given is None:
            return None
        if game_has:
            made.append(f"the game's radar {rname}")
            return rname
        raise ValueError(f"{where}: \"radar\": no maps/{name}.radar.png or textures/{rname}.png, "
                         f"and the game has no radar {rname}")
    if game_has:
        raise ValueError(f"{where}: the game already has a radar {rname}; name the map's own with \"radar\"")
    rel = img.relative_to(folder).as_posix()
    w, rgba = _radar_image(img, rel)
    for tname, body in _radar_tiles(rname, w, rgba):
        data.new("streamed.dsk", name_hash(tname), texture.TEXTURE, body)
    made.append(f"radar {rname} from {rel} ({RADAR_GRID * RADAR_GRID} tiles)")
    return rname

def _set_config_line(text, key, value):
    """A level config with `key value` (replaced, or added at the top)."""
    nl = "\r\n" if "\r\n" in text else "\n"
    line = f"{key}\t{value}"
    pat = re.compile(rf"(?im)^[ \t]*{re.escape(key)}\b[^\r\n]*")
    return pat.sub(lambda m: line, text, count=1) if pat.search(text) else line + nl + text

# A level config's [SoundAmbience]: soundscapes (Thresholds <name> a b c and
# up to six Ambience <name> TYPE_<weather/war> <bank.cue> lines) and the
# Default one; zones of type ambience (sound = a name, width = fade m) pick
# others. Retail SW, NW and CDDN define 21 each; blank none (silence).
AMBIENCE_TYPES = ("TYPE_NORMAL", "TYPE_DIST_WAR", "TYPE_HVY_WAR", "TYPE_RAIN", "TYPE_RAIN_DIST_WAR",
                  "TYPE_RAIN_HVY_WAR")

def _ambience_span(text):
    """(start, end) of a config's [SoundAmbience] section, without the
    comment lines that introduce the next section; None if it has none."""
    m = re.search(r"(?im)^\[SoundAmbience\][^\r\n]*\r?\n", text)
    if not m:
        return None
    nxt = re.search(r"(?m)^\[", text[m.end():])
    end = m.end() + nxt.start() if nxt else len(text)
    body = text[m.start():end]
    # trailing comments and blank lines belong to the next section
    trail = re.search(r"(?:(?:^[ \t]*(?:;[^\r\n]*)?\r?\n))*\Z", body, re.M)
    return m.start(), m.start() + (trail.start() if trail else len(body))

def _map_ambience(data, name, mdoc, where, conf_text, made):
    """The new map's config with "ambience" (a game map whose soundscapes it
    copies), "ambience_add" ({name: {TYPE_...: cue, "thresholds": [a, b, c]}})
    and "ambience_default" applied."""
    from .. import sky
    src, add, default = mdoc.get("ambience"), mdoc.get("ambience_add") or {}, mdoc.get("ambience_default")
    if not (src or add or default):
        return conf_text
    nl = "\r\n" if "\r\n" in conf_text else "\n"
    span = _ambience_span(conf_text)
    section = conf_text[span[0]:span[1]] if span else ""
    if src:
        texts = sky.level_texts(data.dir, str(src), data.files)
        span_src = _ambience_span(next(iter(texts.values()))) if texts else None
        if not span_src:
            raise ValueError(f"{where}: \"ambience\": {src!r} is no map with soundscapes (SW, NW and CDDN have them)")
        first = next(iter(texts.values()))
        section = first[span_src[0]:span_src[1]].replace("\r\n", "\n").replace("\n", nl)
        made.append(f"{src}'s soundscapes")
    if not section:
        section = f"[SoundAmbience]{nl}{nl}"
    for scape, lines in add.items():
        if not re.fullmatch(r"[A-Za-z0-9_]+", scape):
            raise ValueError(f"{where}: \"ambience_add\": {scape!r} isn't a soundscape name (letters, digits and _)")
        bad = [k for k in lines if k not in AMBIENCE_TYPES and k != "thresholds"]
        if bad:
            raise ValueError(f"{where}: \"ambience_add\": {scape}: {', '.join(bad)} isn't one of "
                             f"{', '.join(AMBIENCE_TYPES)} or thresholds")
        if "TYPE_NORMAL" not in lines:
            raise ValueError(f"{where}: \"ambience_add\": {scape} needs a TYPE_NORMAL cue")
        for k, cue in lines.items():
            if k != "thresholds" and not re.fullmatch(r"[A-Za-z0-9_]+\.[A-Za-z0-9_]+", str(cue)):
                raise ValueError(f"{where}: \"ambience_add\": {scape} {k}: {cue!r} isn't a bank.cue name")
        section = re.sub(rf"(?im)^[ \t]*(Thresholds|Ambience)[ \t]+{re.escape(scape)}\b[^\r\n]*\r?\n", "", section)
        th = lines.get("thresholds", [0.3, 0.3, 0.4])
        block = f"Thresholds\t{scape} {' '.join(str(v) for v in th)}{nl}" + "".join(
            f"Ambience\t{scape} {k}\t\t\t{lines[k]}{nl}" for k in AMBIENCE_TYPES if k in lines)
        section = section.rstrip("\r\n") + nl + nl + block
        made.append(f"soundscape {scape}")
    names = {m.lower() for m in re.findall(r"(?im)^[ \t]*(?:Thresholds|Ambience)[ \t]+(\S+)", section)}
    if default:
        if str(default).lower() not in names:
            raise ValueError(f"{where}: \"ambience_default\": no soundscape {default!r} "
                             f"(it has {', '.join(sorted(names)) or 'none'})")
        if re.search(r"(?im)^[ \t]*Default\b", section):
            section = re.sub(r"(?im)^[ \t]*Default\b[^\r\n]*", f"Default\t\t{default}", section, count=1)
        else:
            head = re.match(r"(?i)\[SoundAmbience\][^\r\n]*\r?\n", section)
            section = section[:head.end()] + f"{nl}Default\t\t{default}{nl}" + section[head.end():]
        made.append(f"ambience {default}")
    section = section.rstrip("\r\n") + nl + nl
    if span:
        return conf_text[:span[0]] + section + conf_text[span[1]:]
    return conf_text.rstrip("\r\n") + nl + nl + section

# The terrain's near-camera detail textures, from the Xbox level config
# (SW_XBOX.ini): detailType <n> <texture> (retail: 0 grass, 1 concrete, 2
# rock, 3 snow) and layerDetail <slot> <n> for every ground layer (0-15) and
# decal texture (16-31). Blank has no Xbox config, so a map copied from it
# had none and drew a default stipple near the player on every layer.
DETAIL_TYPES = ("grass", "concrete", "rock", "snow")

DETAIL_TEXTURES = ("detail_grass01", "detail_concrete01", "detail_rock01", "detail_snow01")

def _detail_for_texture(name):
    """A ground layer's detail type from its texture's name, as retail pairs
    them (SW: dirt, sand, stone and mountains rock; grass and farms grass;
    concrete concrete)."""
    n = name.lower()
    if any(k in n for k in ("grass", "field", "farm", "meadow", "crop")):
        return 0
    if any(k in n for k in ("concrete", "asphalt", "road", "street", "tarmac", "pave")):
        return 1
    if "snow" in n or "ice" in n:
        return 3
    return 2

# new maps whose Xbox config _map_detail wrote: map name -> the slots its
# maps json "detail" gave (the rest of 16-31 follow the decal textures)
detail_given = {}

def road_mesh_doc(doc):
    """Whether a decals document has roads drawn as meshes (0.412)."""
    return bool(doc.get("mesh") and doc.get("roads")) or bool(doc.get("ribbons"))

def _decal_detail(data, name, textures):
    """A new map's layerDetail for its decal slots (16 + the decal texture's
    index) from each texture's name (0.382: a dirt track drew concrete's
    detail), where its maps json "detail" didn't give one."""
    given = detail_given.get(name.lower())
    if given is None:
        return []
    path = next((k for k in data.files if k.lower().endswith(f"/{name.lower()}_xbox.ini")), None)
    if path is None:
        return []
    text = data.files[path].decode("latin-1")
    set_ = []
    for i, t in enumerate(textures[:16]):
        slot = 16 + i
        if not t or slot in given:
            continue
        kind = _detail_for_texture(t)
        text, n = re.subn(rf"(?im)^(\s*layerDetail\s+{slot}\s+)\d+", lambda m: m.group(1) + str(kind), text)
        if n:
            set_.append(f"{slot} {DETAIL_TYPES[kind]}")
    data.files[path] = text.encode("latin-1")
    return set_

def _map_detail(folder, name, mdoc, where, xbox_text, made):
    """The new map's Xbox config with detailType and layerDetail lines: from
    maps json "detail" ({slot: grass|concrete|rock|snow}), else, when the
    source config has none, each ground layer's from its texture name
    (terrain/<name>.layerNN.<texture>.png) and concrete for decals."""
    given = mdoc.get("detail")
    if not given and re.search(r"(?im)^\s*layerDetail\b", xbox_text or ""):
        return xbox_text
    layers = {}
    for p in (folder / "terrain").glob(f"{name}.layer*.png") if (folder / "terrain").is_dir() else []:
        m = re.fullmatch(rf"(?i){re.escape(name)}\.layer(\d+)\.(.+)\.png", p.name)
        if m:
            layers[int(m.group(1))] = m.group(2)
    slots = {s: (_detail_for_texture(layers[s]) if s in layers else 2) for s in range(16)}
    slots.update({s: 1 for s in range(16, 32)})
    for k, v in (given or {}).items():
        try:
            s = int(k)
        except ValueError:
            raise ValueError(f"{where}: \"detail\": {k!r} isn't a texture slot (0-31)") from None
        if not 0 <= s < 32 or str(v).lower() not in DETAIL_TYPES:
            raise ValueError(f"{where}: \"detail\": slot {k}: {v!r} isn't one of {', '.join(DETAIL_TYPES)}")
        slots[s] = DETAIL_TYPES.index(str(v).lower())
    text = xbox_text or ""
    text = re.sub(r"(?im)^\s*(detailType|layerDetail)\b[^\r\n]*\r?\n?", "", text)
    nl = "\r\n" if "\r\n" in text else "\n"
    block = "".join(f"detailType {i} {t}{nl}" for i, t in enumerate(DETAIL_TEXTURES)) + nl + \
        "".join(f"layerDetail {s} {slots[s]}{nl}" for s in range(32))
    made.append("terrain detail (" + ", ".join(f"{s} {DETAIL_TYPES[slots[s]]}" for s in sorted(layers) or [0]) + ")")
    # the decal slots (16-31) not given: the terrain step sets them from the
    # decal textures' names once their order is known (_decal_detail)
    detail_given[name.lower()] = {int(k) for k in (given or {})}
    return block + nl + text

MAP_KINDS = ("Terrain", "world", "encounter", "region", "lineregion", "path", "list")

def _renamed_record(body, new):
    """A map record (Terrain, world, ...) under a new name: its NAME chunk,
    and a world's TNAM (the terrain it's on)."""
    from .. import ucfb
    roots, outer_pad = ucfb.split(body)
    if len(roots) != 1 or roots[0][0] != b"ucfb":
        return body                      # a list's text, or nothing to rename
    kids, inner_pad = ucfb.split(roots[0][1])
    if len(kids) != 1:
        return body
    tag, inner = kids[0]
    items, pad_last = ucfb.split(inner)
    items = [(t, new.encode("latin-1") + b"\0" if t in (b"NAME", b"TNAM") else b) for t, b in items]
    return ucfb.wrap(tag, ucfb.pack_children(items, pad_last), (outer_pad, inner_pad))

OBJECTIVE_SLOTS = 16      # objectives the game holds at once (0x3C31B8, 0x1760 bytes each)

def _gates_lua(G, gates):
    """A new map's layers gated on contracts (encounters "until" / "after"):
    {G}GateOpen(layer), and {G}Gates() for free roam there: a layer whose
    contract is now done (its "until") has its named objects removed and its
    zones turned off; one now allowed (its "after") is loaded."""
    def lua(v):
        return "'" + str(v).replace("\\", "\\\\").replace("'", "\\'") + "'"
    rows = []
    for l, g in sorted(gates.items()):
        rows.append("[%s] = { untilc = %s, afterc = %s, names = { %s }, zones = { %s } }" % (
            lua(l), lua(g["until"]) if g.get("until") else "nil", lua(g["after"]) if g.get("after") else "nil",
            ", ".join(lua(n) for n in g.get("names", [])), ", ".join(lua(z) for z in g.get("zones", []))))
    out = [f"{G}GateLoaded = {G}GateLoaded or {{}}",
           f"{G}GateRows = {{",
           ",\n".join(rows),
           "}",
           f"function {G}GateOpen(l)",
           f"local g = {G}GateRows[l]",
           "if not g then return true end",
           "if g.untilc and Utility_ReadNumberFromScribbleMemory('foundry_done_' .. g.untilc) then return false end",
           "if g.afterc and not Utility_ReadNumberFromScribbleMemory('foundry_done_' .. g.afterc) then return false end",
           "return true",
           "end",
           f"function {G}Gates()",
           f"for l, g in {G}GateRows do",
           f"local bOpen = {G}GateOpen(l)",
           f"if bOpen and not {G}GateLoaded[l] then",
           "Utility_ReadLevelFile(l)",
           f"{G}GateLoaded[l] = 1",
           f"elseif not bOpen and {G}GateLoaded[l] then",
           "-- its contract is done: its people and things go, its zones turn off",
           "for i, n in g.names do if Utility_DoesActorExist(n) then Actor_Remove(n) end end",
           "for i, z in g.zones do Boundary_Enable(z, FALSE) end",
           f"{G}GateLoaded[l] = nil",
           "end",
           "end",
           "end"]
    return "\n".join(out) + "\n"

def _saved_at_lua(name, doc):
    """0.615: where a free-roam save made on this map puts the player once
    loaded: its medevac point ("medevac", by act), the first whose "after" is
    done and "until" isn't, else its default one (medevac_acts)."""
    from ..missions import _lua_str, player_yaw
    from .objects import medevac_acts
    default, acts = medevac_acts(doc.get("medevac"), f"maps/{name}.json")

    def done(c):
        return f"Utility_ReadNumberFromScribbleMemory({_lua_str('foundry_done_' + c)})"

    def put(loc, spot):
        x, y, z = (float(v) for v in spot["position"])
        return [f"Actor_SetPosition('player0', {x:.2f}, {y:.2f}, {z:.2f})",
                f"Actor_SetYaw('player0', {player_yaw(spot.get('heading')):.1f})",
                f"if Foundry_Log then Foundry_Log('map {name.lower()}: a loaded save, at the medevac point {loc}') end"]
    out = ["if Utility_ReadNumberFromScribbleMemory('foundry_resume_black')"
           " and not Utility_ReadNumberFromScribbleMemory('mission_accepted') then   -- a loaded save (foundry_ResumeAfter)"]
    for k, (loc, spot, after, until) in enumerate(acts):
        cond = " and ".join(([done(after)] if after else []) + ([f"not {done(until)}"] if until else [])) or "true"
        out += [f"{'elseif' if k else 'if'} {cond} then"] + put(loc, spot)
    out += (["else"] if acts else []) + put("loc_playerstart", default) + (["end"] if acts else [])
    return out + ["end"]


def map_script(name, doc, layers, pilots=(), contacts=False, extra=(), hqs=None, inside=None, deck=False, gates=None,
               back=None, back_in=False, challenges=False,
               tunnels=(), milestones=None):
    """A new map's master script (run as the map loads): blank's set-up, its
    layers, where the player arrives, a message, and its travel pilots
    (missions.travel_lua) armed. extra: scripts (maps json "scripts") loaded
    into it last (Utility_LoadUtilityScript: their functions become the
    master script's, so their timers' callbacks work), each started with its
    <script>_Start() if it has one. hqs: faction HQ flags ("hqs",
    missions.hq_flags_lua); inside: HQ interiors ("interiors",
    missions.interiors_lua); both set up when free roam starts there. deck:
    the map has a mod's Deck of 52 (deck/*.json): free roam there shows its
    cards in the PDA and arms its number cards (deck.script)."""
    from ..missions import _lua_str, travel_lua, VO_LOG_LUA
    lines = [f"-- {name}: written by mercfoundry from maps/{name}.json (scripts/{name}.lua replaces it)",
             "function ScriptInit()",
             # 0.364: the player's money back. Retail's maps call
             # Utility_LoadPlayerData in global's ScriptInit, which sets it from
             # the script value PlayerMoney (0x189490; Utility_SavePlayerData
             # and every save write it); a new map never did, so on a new map the
             # player kept a new actor's $0 after a load or a trip. Only the
             # money and the moods (below), not the call: it also loads the
             # shop's state, which a map's store sets itself
             "local nFoundryMoney = Utility_ReadNumberFromScribbleMemory('PlayerMoney')",
             "if nFoundryMoney then Player_SetMoney(nFoundryMoney) end   -- the player's money, as retail's maps restore it",
             # 0.454: and the moods. A level load sets them to the level's own
             # (0x96030), and only Utility_LoadPlayerData put the game's copy
             # back (FactionRelation<f>_1): a new map kept the level's (the IDF
             # friendly in a Gaza contract's first seconds, then the last
             # save's moods once its mission_GenericInit loaded the copy)
             "for i, t in { { 'allies', 6 }, { 'china', 5 }, { 'mafia', 4 }, { 'sk', 3 } } do "
             "local v = Utility_ReadNumberFromScribbleMemory('FactionRelation' .. t[2] .. '_1') "
             "if v then Faction_SetRelation(t[1], 'prokat', v * 100) end end   -- and the moods, as LoadPlayerData",
             "Debug_EnableCallStack(false)",
             "bDebugOutput = false",
             "bHudOutput = false",
             "Ui_EnableHud(TRUE)   -- the HUD on (a visit to an HQ room, a load or a death left it off)",
             "Utility_ReadLevelFile('\\\\TEMPLATE\\\\template_vehicles_ch2')   -- vehicle templates, as blank's"]
    if milestones:
        # before anything here that waits for a contract (0.625)
        lines.insert(2, "foundry_Milestones()")
    # 0.484: "music": the map's music set, started first thing as every retail
    # level does (SW's global.lua by faction or 'none', the ace maps'
    # StartAmbientMusic 'ace_general'); a new map never started any, and a
    # contract's own tracks were silent there (Gaza's Tunnel Rat). Before the
    # contract's start, so its "start" tracks play over it.
    music = doc.get("music")
    if music is not None:
        if music is False:
            pass
        elif not isinstance(music, str) or not music or not music.replace("_", "").isalnum():
            raise ValueError(f"maps/{name}.json: \"music\" is a music set (\"none\", \"ace_general\", "
                             f"\"ace_spades\", a faction such as \"allies\"), or false")
        else:
            lines.insert(lines.index("Debug_EnableCallStack(false)"),
                         f"Audio_PlayFactionMusic({_lua_str(music)})   -- the map's music set (\"music\")")
    # layers gated on a contract (encounters "until" / "after"): loaded only
    # while it holds; free roam here looks again (foundry_<map>_Gates)
    gates = gates or {}
    G = f"foundry_{name.lower()}_"
    for l in layers:
        g = gates.get(l.lower())
        if g:
            lines.append(f"if {G}GateOpen({_lua_str(l.lower())}) then Utility_ReadLevelFile({_lua_str(l)}) "
                         f"{G}GateLoaded[{_lua_str(l.lower())}] = 1 end")
        else:
            lines.append(f"Utility_ReadLevelFile({_lua_str(l)})")
    start = doc.get("start") or {}
    if start.get("position"):
        x, y, z = (float(v) for v in start["position"])
        lines.append(f"Actor_SetPosition('player0', {x:.2f}, {y:.2f}, {z:.2f})")
        lines.append(f"Actor_SetYaw('player0', {__import__('mercfoundry.missions', fromlist=['player_yaw']).player_yaw(start.get('heading')):.1f})")
    if doc.get("medevac") and contacts:
        # 0.615: a save made in free roam here, loaded: at the medevac point
        # its act has (as retail's: PlayerStartLocationName), not "start",
        # which is where a first trip arrives
        lines += _saved_at_lua(name, doc)
    if back_in:
        # 0.395: back from a contract on a "like" map of this one: where it said
        lines.append(f"foundry_{name.lower()}_BackIn()")
    if doc.get("message"):
        lines.append(f"Ui_PrintHudMessage({_lua_str(str(doc['message']))})")
    if doc.get("weather"):
        # a weather preset forced on arrival, as retail missions do: the one
        # last on (from the map the player came from) otherwise stays, over
        # this map's own sky
        lines.append(f"Mission_EnableAtmosphere({_lua_str(str(doc['weather']))}, true)")
    prefix = f"foundry_{name.lower()}_Travel"
    if pilots:
        lines.append(f"{prefix}Arm()")
    hq = []                       # free roam here: the HQ flags and interiors
    # (only for gates on this map's own layers: their function is written only then)
    if any(l.lower() in gates for l in layers):
        hq.append(f"{G}Gates()")
    if tunnels:
        # each load and each return to free roam: a contract done opens its tunnel
        hq.append(f"foundry_{name.lower()}_TunnelArm()")
    if hqs:
        hq.append(f"foundry_{name.lower()}_HqFlags()")
    if inside:
        hq.append(f"foundry_{name.lower()}_HqArm()")
        if any(i.get("parking") for i in inside.values()):
            # each load, a contract's too: the vehicle parked on going in, back
            lines.append(f"foundry_{name.lower()}_HqParkedSoon()")
    from .. import shop as _shop
    shop_items = _shop.items(f"maps/{name}.json", name, doc)
    if shop_items:
        # each load, a contract's too: the map's store and its unlocks
        lines.append(f"foundry_{name.lower()}_Shop()")
    from ..missions import own_moods, MOODS_LUA
    moods = own_moods(f"maps/{name}.json", doc)
    if moods is not None:
        # first thing: the map's own moods in the game's slots (every load, a
        # contract's too; nothing happens if they're in already)
        start_t = "{ " + ", ".join(f"{f} = {v}" for f, v in sorted(moods.items())) + " }" if moods else "nil"
        # a "like" map keeps the other's moods (0.395): one set of moods for both
        mood_map = (doc.get("_like") or {}).get("name") or name.lower()
        lines.insert(lines.index("Debug_EnableCallStack(false)"), f"foundry_MoodsEnter({_lua_str(mood_map)}, {start_t})")
    if challenges:
        # 0.397: side contracts a moment after free roam starts, as global's SetupChallenges
        hq.append(f"Event_RelativeTimer('foundry_{name.lower()}_Challenges', 'b', 1.0)")
    if deck:
        hq += ["Utility_LoadUtilityScript('foundry_deck')",
               f"foundry_DeckEnter({_lua_str(name.lower())})",
               f"foundry_DeckArm({_lua_str(name.lower())})"]
    if contacts:                  # a mission played here, else free roam with its contacts
        from ..missions import map_mission_lua
        start, funcs = map_mission_lua(name.lower(), hq, back=back)
        lines += start
        if deck:
            # 0.528: a contract here shows the number cards too (free roam
            # armed them; a contract's load didn't, so their blips were gone)
            lines += ["if not bFoundryDeckArmed then",
                      "Utility_LoadUtilityScript('foundry_deck')",
                      f"foundry_DeckEnter({_lua_str(name.lower())})",
                      f"foundry_DeckArm({_lua_str(name.lower())}, 'during contract ' .. tostring("
                      "Utility_ReadStringFromScribbleMemory('full_mission_id')))",
                      "end"]
    else:
        lines += hq
    for e in extra:
        lines.append(f"Utility_LoadUtilityScript({_lua_str(e)})")
        lines.append(f"if {e}_Start then {e}_Start() end")
    # the HUD on again a moment after the start, however the map started
    # (free roam, a contract, a retry): a contract accepted in an HQ room
    # arrived with no HUD although ScriptInit's Ui_EnableHud(TRUE) ran (0.260)
    hud_on = f"foundry_{name.lower()}_HudOn"
    from ..missions import map_relations, relations_lua
    relations = map_relations(f"maps/{name}.json", doc)
    if relations:
        # its factions' moods (again by the timers below: a contract's start
        # runs gameflow, which sets the game's by chapter)
        lines.append(f"foundry_{name.lower()}_Relations()")
    from .objects import medevac_acts
    _, med_acts = medevac_acts(doc.get("medevac"), f"maps/{name}.json")
    if med_acts:
        # 0.481: the medevac point by act, looked at each second
        lines.append(f"foundry_{name.lower()}_Medevac()")
    lines += [f"Event_RelativeTimer('{hud_on}', 'b', 1.0)", f"Event_RelativeTimer('{hud_on}', 'b', 3.0)"]
    text = "\n".join(lines + ["end", ""])
    if milestones:
        from ..milestones import script as milestones_script
        text += milestones_script(milestones)
    if med_acts:
        from ..missions import medevac_lua
        text += medevac_lua(name.lower(), med_acts)
    if back_in:
        from ..missions import back_in_lua
        text += back_in_lua(f"foundry_{name.lower()}_")
    if challenges:
        from ..challenges import free_roam_lua
        text += free_roam_lua(name.lower())
    if moods is not None:
        text += MOODS_LUA
    text += (f"function {hud_on}()\n"
             f"-- unless an HQ room here hides it (its \"hide_hud\")\n"
             f"if not foundry_{name.lower()}_HqHudOff then Ui_EnableHud(TRUE) end\n"
             + (f"foundry_{name.lower()}_Relations()\n" if relations else "")
             + "end\n")
    if relations:
        text += relations_lua(f"foundry_{name.lower()}_", relations)
    mine = {l: g for l, g in gates.items() if l in {x.lower() for x in layers}}
    if mine:
        text += _gates_lua(G, mine)
    if pilots:
        text += travel_lua(prefix, list(pilots), by_map=False, deck=deck)
    if tunnels:
        from ..missions import tunnels_lua
        text += tunnels_lua(f"foundry_{name.lower()}_Tunnel", list(tunnels))
    if contacts:
        text += funcs
    if hqs:
        from ..missions import hq_flags_lua
        text += hq_flags_lua(f"foundry_{name.lower()}_", hqs)
    if inside:
        from ..missions import interiors_lua
        if not contacts:
            text += f"sFoundryOnMap = {_lua_str(name.lower())}\n"
        # the map's own vehicle copies by model (GeometryFile), for parking a
        # vehicle its layers placed; an _empty copy first where two share one
        park_models = {}
        for tdef in doc.get("templates") or []:
            if not isinstance(tdef, dict) or not tdef.get("as"):
                continue
            gf = next((str(v) for k, v in (tdef.get("set") or {}).items() if str(k).lower() == "geometryfile"), None)
            if not gf:
                continue
            as_ = str(tdef["as"])
            old_t = park_models.get(gf.lower())
            if old_t is None or (not old_t.lower().endswith("_empty") and as_.lower().endswith("_empty")):
                park_models[gf.lower()] = as_
        text += interiors_lua(f"foundry_{name.lower()}_", inside, flagged=list(hqs or {}), park_models=park_models)
    if shop_items:
        from .. import shop as _shop
        text += _shop.lua(f"foundry_{name.lower()}_", name, shop_items,
                          _shop.is_open(f"maps/{name}.json", doc))
    # 0.530: its voice lines (an HQ's leaders, banter) logged as played or not
    text += VO_LOG_LUA
    return text

def _apply_maps(data, folder, result):
    """maps/<name>.json {"from": "blank"}: a new map, a copy of a game map
    under a new name: its terrain, world layer, encounters, regions, zones,
    paths and load list (the list loading the new name's own), a level in
    levels.ini and a copy of its level config. Reshape and paint it with
    terrain/<name>.* like any map; enter it from Foundry Console with
    Utility_ResetToBaseLayerOnly('<name>'). maps/<name>/boundaries.json adds
    zones to its own lineregion record (the game makes water only there)."""
    from .. import missions, sky
    mdir = folder / "maps"
    # 0.395: the maps a "like" map's contracts come back to
    backs_in = set()
    for f in sorted(mdir.glob("*.json")) if mdir.is_dir() else []:
        d_ = _map_doc(f)
        am = _after_mission(f"maps/{f.name}", f.stem.lower(), d_)
        if am:
            backs_in.add(am[0])
    data.map_backs_in = backs_in
    for f in sorted(mdir.glob("*.json")) if mdir.is_dir() else []:
        name = f.stem
        where = f"maps/{f.name}"
        if not re.fullmatch(r"[A-Za-z0-9_]+", name):
            raise ValueError(f"{where}: a map name is letters, digits and _")
        key = name_hash(name)
        if any(r.key == key for _, r in data.records(name_hash("Terrain"))) or \
                data.find_added(key, name_hash("Terrain")) is not None:
            raise ValueError(f"{where}: there's already a map named {name!r}")
        if (folder / "encounters" / f"{name}.json").is_file():
            raise ValueError(f"{where}: encounters/{name}.json is a layer of that name already: a map and a "
                             f"layer can't share a name (both are world records)")
        mdoc = _map_doc(f)
        data.new_map_names = getattr(data, "new_map_names", []) + [name]
        src = str(mdoc.get("from") or "blank")
        # What else it loads: everything a free-roam map's list loads but that
        # map's own terrain and layers (characters' animations, vehicles,
        # weapons, effects...), so any template placed on it works. blank's
        # own list has next to none of it. null: only the source's.
        like = mdoc.get("loads_like", "sw")
        made = []
        # maps/<name>/boundaries.json {"boundaries": {name: {points, properties}}}:
        # zones in the map's own lineregion record. The game makes water only
        # from a map's own record (every retail water zone is in one), not
        # from a layer's.
        bf = mdir / name / "boundaries.json"
        own_bounds = json.loads(bf.read_text(encoding="utf-8")).get("boundaries", {}) if bf.exists() else {}
        for kind in MAP_KINDS:
            hit = [(a, r) for a, r in data.records(name_hash(kind)) if r.key == name_hash(src)]
            if not hit and kind == "lineregion" and own_bounds:
                from .. import aidata, encounters
                bnodes = [encounters._boundary_node(n, s_) for n, s_ in own_bounds.items()]
                moved = encounters.ambience_order(bnodes)
                bdoc = {"format": aidata.FORMAT, "kind": "lineregion", "tree": [{"tag": "ucfb", "children": bnodes}]}
                if moved:
                    made.append(f"ambience zones inside others first ({', '.join(moved)})")
                ta, _ = next((a, r) for a, r in data.records(name_hash("Terrain")) if r.key == name_hash(src))
                data.new(ta, key, name_hash(kind), aidata.from_json(bdoc))
                made.append(f"lineregion ({len(own_bounds)} zones of its own)")
                continue
            if not hit:
                if kind in ("Terrain", "world", "list"):
                    raise ValueError(f"{where}: \"from\" names no game map ({src!r} has no {kind} record)")
                continue
            a, r = hit[0]
            body = data.current(a, r)
            if kind == "list":
                # the copy loads its own layer records, not the source's
                text = body.decode("latin-1")
                text = re.sub(rf"(?im)^load {re.escape(src)}[ \t]*(?=\r?$)", f"load {name}", text)
                if like and str(like).lower() != src.lower():
                    from .. import encounters
                    lhit = [(la, lr) for la, lr in data.records(name_hash("list")) if lr.key == name_hash(str(like))]
                    if not lhit:
                        raise ValueError(f"{where}: \"loads_like\" names no game map ({like!r} has no load list)")
                    skip = {k.lower() for k in encounters.LAYER_KINDS} | {"terrain"}
                    like_list = encounters.parse_list(data.current(*lhit[0]).decode("latin-1"))
                    more = {k: v for k, v in like_list.items() if k.lower() not in skip}
                    own_layers = [n for k, v in like_list.items() if k.lower() == "world" for n in v]
                    more, dropped = _trim_like_loads(data, more, own_layers)
                    if dropped:
                        made.append(f"not {like}'s scenery: {dropped}")
                    from ..missions import add_to_list
                    for kind_, names_ in more.items():
                        for n_ in names_:
                            text = add_to_list(text, kind_, n_)
                    made.append(f"loads what {like} loads")
                # its skies: only those its own config names (_trim_map_skies, after the sky step)
                data.like_skies = getattr(data, "like_skies", set())
                data.like_skies.add(name.lower())
                body = text.encode("latin-1")
            else:
                body = _renamed_record(body, name)
            if kind == "world" and (mdoc.get("medevac") or mdoc.get("hq_respawn")):
                body = _move_player_start(body, mdoc.get("medevac"), where, mdoc.get("hq_respawn"))
                made.append(", ".join((["its medevac point (loc_playerstart moved)"] if mdoc.get("medevac") else [])
                                      + ([f"HQ respawn points for {', '.join(mdoc['hq_respawn'])}"]
                                         if mdoc.get("hq_respawn") else [])))
            if kind == "lineregion" and own_bounds:
                from .. import aidata, encounters, modpack
                doc = aidata.to_json(body, "lineregion")
                doc = modpack.apply_layout_changes(doc, {"changed": [
                    encounters._boundary_node(n, s_) for n, s_ in own_bounds.items()]})
                moved = encounters.ambience_order(doc["tree"][0]["children"])
                if moved:
                    made.append(f"ambience zones inside others first ({', '.join(moved)})")
                body = aidata.from_json(doc)
                made.append(f"{len(own_bounds)} zones of its own")
            if kind == "Terrain" and mdoc.get("size"):
                # a size of its own: flat ground that size (the copy's layers kept)
                from .. import terrain as _terrain
                size = int(mdoc["size"])
                if size != _terrain.parse_info(_terrain.tern_chunks(body)[b"INFO"])["size"]:
                    try:
                        body = _terrain.flat_record(body, size)
                    except ValueError as e:
                        raise ValueError(f"{where}: {e}") from None
                    made.append(f"flat terrain {size} x {size}")
                    if src.lower() != "blank":
                        result.warnings.append(f"{where}: the copy of {src} has flat ground {size} cells a side: "
                                               f"{src}'s own objects and layers stand on its old ground")
            data.new(a, key, name_hash(kind), body)
            made.append(kind)
            if kind == "Terrain":
                data.new_map_terrain = getattr(data, "new_map_terrain", {})
                data.new_map_terrain[key] = body
        # Its master script: the copied load list loads a script of the map's
        # own name (blank's loads 'blank'), and the game hangs loading a
        # script that isn't there. A mod's scripts/<name>.lua (added by the
        # scripts step) wins; otherwise a copy of the source map's.
        # The map's file can say where the player arrives and what shows; its
        # layers ("load": "map") load with it.
        map_rules = [(fn, r) for fn, r in _rules(folder) if str(r.get("map") or "").lower() == name.lower()]
        for fn, r in map_rules:
            if any(k in r for k in ("move", "position", "turn", "copy", "remove")):
                raise ValueError(f"objects/{fn}: a rule with \"map\": {name} changes properties (\"set\") of the "
                                 f"map's template copies; it can't move, copy or remove")
        # "template_overrides": {<game template>: {<property>: value} or <template>}:
        # what the game spawns by name (the extraction helicopter, support
        # aircraft, the shop's deliveries) spawns as the map's own while it's
        # loaded: a property set makes a copy of the map's own
        # (template_<map>_<rest>), a name uses that template (the map's "as"
        # copy or a game template); Foundry Console gives the game's template
        # that one's properties in place (it keeps its name, which the
        # support code goes by)
        # "any_captive": true: while the map is loaded, every subdued human
        # counts as a captive (Foundry_MapCaptives: the game's own switch,
        # 0x32079C, read beside each human's IsVerifiable)
        any_captive = mdoc.get("any_captive", False)
        if any_captive not in (True, False):
            raise ValueError(f"{where}: \"any_captive\" is true or false")
        if any_captive:
            data.map_any_captive = getattr(data, "map_any_captive", set())
            data.map_any_captive.add(name.lower())
        # "collateral_fines": false: no fine for a death the player causes there
        # (Foundry_MapFines; the port's 0x56FD0 reads its switch)
        fines = mdoc.get("collateral_fines", True)
        if fines not in (True, False):
            raise ValueError(f"{where}: \"collateral_fines\" is true (the game's) or false (none on this map)")
        if not fines:
            data.map_no_fines = getattr(data, "map_no_fines", set())
            data.map_no_fines.add(name.lower())
        # 0.443: "allied_fines": false, no money lost for killing the Allies
        # there (Foundry_MapAlliedFines; the port's 0x14BC0 reads its switch)
        allied = mdoc.get("allied_fines", True)
        if allied not in (True, False):
            raise ValueError(f"{where}: \"allied_fines\" is true (the game's) or false (none on this map)")
        if not allied:
            data.map_no_allied_fines = getattr(data, "map_no_allied_fines", set())
            data.map_no_allied_fines.add(name.lower())
        # 0.483: "civilian_deaths": {"allies": 0, ...}: a civilian the player
        # kills changes those factions' moods by the game's amount times this
        # (0 none, 1 the game's), with Foundry Console (Foundry_MapCivilianMood)
        civ = mdoc.get("civilian_deaths")
        if civ is not None:
            if not isinstance(civ, dict) or not civ or set(civ) - set(CIVILIAN_MOOD_FACTIONS) or not all(
                    isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v <= 10 for v in civ.values()):
                raise ValueError(f"{where}: \"civilian_deaths\" is {{faction: scale}} for "
                                 f"{', '.join(CIVILIAN_MOOD_FACTIONS)} (0: no mood change, 1: the game's; "
                                 f"the game has no civilian-death mood for nk)")
            data.map_civilian_mood = getattr(data, "map_civilian_mood", {})
            data.map_civilian_mood[name.lower()] = tuple(float(civ.get(f, 1)) for f in CIVILIAN_MOOD_FACTIONS)
        # 0.500: "fog": {"colour": [r, g, b], "start": m, "end": m} or {"off": true}:
        # the world fog there (the game's is fixed: 48 56 64, clear to 200, full
        # at 400, whatever the sky), with Foundry Console (Foundry_MapFog)
        fog = mdoc.get("fog")
        if fog is not None:
            data.map_fog = getattr(data, "map_fog", {})
            data.map_fog[name.lower()] = map_fog(fog, where)
        # 0.472: "ai": {"budget_ms": 10, "bodies": 40}: the AI scheduler's
        # time a frame (retail 5 ms: past it AIs think less often) and how many
        # dead stay in the world (retail 10, and settled bodies off screen
        # go), with Foundry Console (Foundry_MapAi)
        ai = mdoc.get("ai")
        if ai is not None:
            if not isinstance(ai, dict) or set(ai) - {"budget_ms", "bodies", "bodies_asleep", "bodies_last", "hibernation", "airstrike_reaction"}:
                raise ValueError(f"{where}: \"ai\" is {{\"budget_ms\": 1 to 50, \"bodies\": 0 to 1000, "
                                 f"\"bodies_asleep\": 1 to 3000, \"bodies_last\": \"civilians\", "
                                 f"\"hibernation\": metres, \"airstrike_reaction\": false}}")
            # 0.486: "airstrike_reaction": false, no one ducks for airstrikes there
            # (Foundry_MapAirstrikeReaction(FALSE, TRUE): every human, the player too)
            if ai.get("airstrike_reaction", True) not in (True, False):
                raise ValueError(f"{where}: \"ai\" \"airstrike_reaction\" is false (no one ducks) or true (the game's)")
            if ai.get("airstrike_reaction") is False:
                data.map_no_ai_strike_duck = getattr(data, "map_no_ai_strike_duck", set())
                data.map_no_ai_strike_duck.add(name.lower())
            # 0.473: "hibernation": every layer's squads on this map (layers.py)
            from .. import encounters as _enc
            _enc._hibernation({"hibernation": ai.get("hibernation")}, {}, f"{where}: \"ai\"")
            ms, bodies = ai.get("budget_ms", 0), ai.get("bodies", 0)
            if isinstance(ms, bool) or not isinstance(ms, (int, float)) or not 0 <= ms <= 50:
                raise ValueError(f"{where}: \"ai\" \"budget_ms\" is milliseconds a frame, 1 to 50 (the game's 5), not {ms!r}")
            if isinstance(bodies, bool) or not isinstance(bodies, int) or not 0 <= bodies <= 1000:
                raise ValueError(f"{where}: \"ai\" \"bodies\" is how many dead stay, 0 to 1000 (the game's 10), not {bodies!r}")
            # 0.617: the kept dead sleep far off and come back, "bodies_asleep"
            # of them at most (400); "bodies_last": "civilians" go for room last
            asleep, last = ai.get("bodies_asleep", 0), ai.get("bodies_last")
            if "bodies_asleep" in ai and (isinstance(asleep, bool) or not isinstance(asleep, int) or not 1 <= asleep <= 3000):
                raise ValueError(f"{where}: \"ai\" \"bodies_asleep\" is how many dead are kept far from the player, 1 to 3000 "
                                 f"(400 without it), not {asleep!r}")
            if last not in (None, "civilians"):
                raise ValueError(f"{where}: \"ai\" \"bodies_last\" is \"civilians\": theirs go for room last, not {last!r}")
            if (asleep or last) and not bodies:
                raise ValueError(f"{where}: \"ai\" \"bodies_asleep\" and \"bodies_last\" need \"bodies\", how many stay near the player")
            if ms or bodies:
                data.map_ai = getattr(data, "map_ai", {})
                data.map_ai[name.lower()] = (float(ms), int(bodies), int(asleep), last == "civilians")
        # 0.474: "player": {"airstrike_reaction": false}: the player doesn't
        # duck (or slow down) near airstrikes there (Foundry_MapAirstrikeReaction)
        player = mdoc.get("player")
        if player is not None:
            if not isinstance(player, dict) or set(player) - {"airstrike_reaction"} or \
                    player.get("airstrike_reaction", True) not in (True, False):
                raise ValueError(f"{where}: \"player\" is {{\"airstrike_reaction\": false}} (the game's: true)")
            if player.get("airstrike_reaction") is False:
                data.map_no_strike_duck = getattr(data, "map_no_strike_duck", set())
                data.map_no_strike_duck.add(name.lower())
        # 0.456: "voices": the map's own recordings in place of the game's
        # speech while it's loaded (Foundry_MapCues, after every step:
        # _write_map_cues): {<bank>: <prefix>} plays the mod's new cue
        # <bank>.<prefix><cue> (sounds/<bank>/new/) for each game cue
        # <bank>.<cue> it has one for; {<bank>.<cue>: <bank>.<cue>} one cue
        voices = mdoc.get("voices")
        if voices is not None:
            if not isinstance(voices, dict) or not voices or not all(
                    isinstance(k, str) and isinstance(v, str) and k and v for k, v in voices.items()):
                raise ValueError(f"{where}: \"voices\" is {{<sound bank>: <the prefix of the mod's new cues there>}} "
                                 f"or {{<bank>.<cue>: <bank>.<cue> to play instead}}")
            data.map_voices = getattr(data, "map_voices", {})
            data.map_voices[name.lower()] = (where, dict(voices))
        # 0.623: "voices_after": [{"after": <contract id>, "voices": {...}}]: more
        # of them from the first load after that contract, over the others
        after = mdoc.get("voices_after")
        if after is not None:
            if not isinstance(after, list) or not all(
                    isinstance(s, dict) and set(s) <= {"after", "voices", "note"} and isinstance(s.get("after"), str)
                    and re.fullmatch(r"[A-Za-z0-9_]+", s["after"]) and isinstance(s.get("voices"), dict) and s["voices"]
                    and all(isinstance(v, str) and k and v for k, v in s["voices"].items()) for s in after):
                raise ValueError(f"{where}: \"voices_after\" is [{{\"after\": <contract id>, \"voices\": {{as \"voices\"}}}}, ...]")
            data.map_voices_after = getattr(data, "map_voices_after", {})
            data.map_voices_after[name.lower()] = (where, [(s["after"].lower(), dict(s["voices"])) for s in after])
        # "shop_url": the PDA shop's address bar there ("http://www.menace.ru/%s";
        # the page, topmenu.php and so on, goes in for %s): Foundry_ShopUrl
        url = mdoc.get("shop_url")
        if url is not None:
            ok = isinstance(url, str) and len(url) <= SHOP_URL_MAX and url.count("%") == 1 and "%s" in url and url.isascii()
            if not ok:
                raise ValueError(f"{where}: \"shop_url\" is text of at most {SHOP_URL_MAX} characters with one %s "
                                 f"where the page's name goes (\"www.frontier-sup.com/%s\")")
            data.map_shop_url = getattr(data, "map_shop_url", {})
            data.map_shop_url[name.lower()] = url
        # "relations": its factions' moods while it's loaded; the game's maps
        # put the pairs back (foundry_layers) as they were before
        relations = missions.map_relations(where, mdoc)
        if relations:
            data.map_relations = getattr(data, "map_relations", {})
            data.map_relations[name.lower()] = relations
        # "own_moods": the map's factions' moods kept apart from the game's
        # (missions.MOODS_LUA; the game's maps put the game's back)
        if missions.own_moods(where, mdoc) is not None:
            data.map_own_moods = getattr(data, "map_own_moods", set())
            data.map_own_moods.add(name.lower())
        overrides = mdoc.get("template_overrides") or {}
        if not isinstance(overrides, dict):
            raise ValueError(f"{where}: \"template_overrides\" is {{<game template>: {{<property>: value}} or <template>}}")
        templates_wanted = list(mdoc.get("templates") or [])
        own_copies = {str(t.get("as")).lower() for t in templates_wanted if isinstance(t, dict) and t.get("as")}
        like_ = mdoc.get("_like")
        if like_:
            like_t = [t for t in like_["doc"].get("templates") or [] if isinstance(t, dict)]
            own_copies |= {str(t.get("as")).lower() for t in like_t if t.get("as")}
            data.map_likes = getattr(data, "map_likes", {})
            data.map_likes[name.lower()] = like_["name"]
            if like_["doc"].get("templates"):
                # its template copies: the other map's layer, loaded here too
                data.new_map_layers = getattr(data, "new_map_layers", {})
                data.new_map_layers.setdefault(name.lower(), []).insert(0, f"{like_['name']}_templates")
                made.append(f"like {like_['name']}: its templates ({like_['name']}_templates), "
                            f"{', '.join(k for k in LIKE_KEYS if k in mdoc and k not in json.loads(f.read_text(encoding='utf-8')))}"
                            f", its load list and moods")
        # "shop": the map's own store, each item two template copies (shop.py);
        # the catalogue, texts and load lists after every step (_write_shops)
        from .. import shop as _shop
        shop_items = _shop.items(where, name, mdoc)
        if shop_items:
            by_name_s, _ = _world_index(data, [data.archive(n) for n in ARCHIVES if (data.dir / n).exists()])

            def props_of(t):
                hits = sorted(by_name_s.get(str(t).lower(), []), key=lambda h: not h["layer"].lower().startswith("template"))
                return {str(k).lower(): v for k, v in hits[0]["properties"]} if hits else None

            game_cat = _shop.catalogue_blocks((data.dir / "DATAPOD" / "itemshop.ini").read_bytes().decode("latin-1"))
            entries = _shop.template_entries(
                shop_items, game_cat, props_of,
                lambda t: t.lower() in own_copies or bool(by_name_s.get(t.lower())))
            for e in entries:
                if e["as"].lower() in own_copies or by_name_s.get(e["as"].lower()):
                    raise ValueError(f"{where}: \"shop\": a template named {e['as']} is already there")
                own_copies.add(e["as"].lower())
            templates_wanted += entries
            data.map_shops = getattr(data, "map_shops", {})
            data.map_shops[name.lower()] = shop_items
        swaps = []
        for t, spec in overrides.items():
            t = str(t)
            if not re.fullmatch(r"template_[A-Za-z0-9_]+", t):
                raise ValueError(f"{where}: \"template_overrides\": {t!r} isn't a template name")
            if isinstance(spec, dict):
                if not spec:
                    raise ValueError(f"{where}: \"template_overrides\": {t}: no properties to change")
                as_ = f"template_{name.lower()}_{t[len('template_'):]}"
                if as_.lower() in own_copies:
                    raise ValueError(f"{where}: \"template_overrides\": {t}: \"templates\" already has a copy named "
                                     f"{as_}; give that one the properties, or name it in the override")
                templates_wanted.append({"template": t, "as": as_, "set": spec})
                own_copies.add(as_.lower())
                swaps.append((t, as_))
            elif isinstance(spec, str) and spec:
                if not re.fullmatch(r"template_[A-Za-z0-9_]+", spec):
                    raise ValueError(f"{where}: \"template_overrides\": {t}: {spec!r} isn't a template name")
                swaps.append((t, spec))
            else:
                raise ValueError(f"{where}: \"template_overrides\": {t}: give {{<property>: value}} or a template's name")
        if swaps:
            by_name_, _ = _world_index(data, [data.archive(n) for n in ARCHIVES if (data.dir / n).exists()])
            known_templates = {k for k in by_name_ if k.startswith("template_")}
            for t, to in swaps:
                if t.lower() not in known_templates:
                    raise ValueError(f"{where}: \"template_overrides\": the game has no template {t!r}")
                if to.lower() not in own_copies and to.lower() not in known_templates:
                    raise ValueError(f"{where}: \"template_overrides\": {t}: no template {to!r} (a game template, "
                                     f"or one of this map's \"templates\" copies)")
            data.map_template_swaps = getattr(data, "map_template_swaps", {})
            data.map_template_swaps[name.lower()] = swaps
        # a copy's own HUD icon (HudTextureName: a weapon's, bottom right; a
        # support item's): loaded with the HUD after every step (_write_shops)
        for tdef in templates_wanted:
            if isinstance(tdef, dict):
                for k, v in (tdef.get("set") or {}).items():
                    if str(k).lower() == "hudtexturename" and v:
                        data.map_hud_icons = getattr(data, "map_hud_icons", set())
                        data.map_hud_icons.add(str(v))
        # 0.402: a taxi's riders as retail's fares (challenges.TAXI_FARE): a copy
        # of each, <rider>_fare, of the game template it comes from (through
        # this map's own copy, its changes kept), with the general AI
        from .. import challenges as _chal_f
        fare_of = {}
        own_defs = [t for t in templates_wanted if isinstance(t, dict) and t.get("as")]
        if like_:
            own_defs += [t for t in like_["doc"].get("templates") or [] if isinstance(t, dict) and t.get("as")]
        for ch in getattr(data, "challenges", []):
            if ch["type"] != "taxi" or str(ch["map"]).lower() != name.lower():
                continue
            for d in ch["districts"]:
                for r in d["riders"]:
                    if r.lower() in fare_of or r.lower().endswith("_fare"):
                        continue
                    as_ = f"{r}_fare"
                    if as_.lower() not in own_copies:
                        own = next((t for t in own_defs if str(t["as"]).lower() == r.lower()), None)
                        fare_src, base_set = (str(own["template"]), dict(own.get("set") or {})) if own else (r, {})
                        templates_wanted.append({"template": fare_src, "as": as_, "set": {**base_set, **_chal_f.TAXI_FARE}})
                        own_copies.add(as_.lower())
                    fare_of[r.lower()] = as_
                d["riders"] = [fare_of.get(r.lower(), r) for r in d["riders"]]
        if fare_of:
            made.append(f"taxi fares as retail's (general AI, held at their spot): {', '.join(sorted(set(fare_of.values())))}")
        if templates_wanted or map_rules:
            tlayer, tnames, tshared, trecs, unused = _map_templates(data, name, templates_wanted, where,
                                                                     map_rules)
            for fn, r in unused:
                what = r.get("template") or r.get("name") or r.get("model")
                result.warnings.append(
                    f"objects/{fn}: \"map\": {name}: no template {name} copies matches {what!r}, so the rule "
                    f"changes nothing there. A template every map loads (template_vehicles_ch2...) isn't copied: "
                    f"give {where} \"templates\" a copy under a name of its own ({{\"template\", \"as\", \"set\"}}) "
                    f"and use that name on {name}")
            if tshared:
                made.append(f"{len(tshared)} templates load on every map already, not copied "
                            f"({', '.join(tshared)})")
            if tlayer:
                if any(r.key == name_hash(tlayer) for _, r in data.records(WORLD)):
                    raise ValueError(f"{where}: the game already has a layer named {tlayer!r}")
                for kind_, body_ in trecs.items():
                    data.new("assets.dsk", name_hash(tlayer), kind_, body_)
                data.new_map_layers = getattr(data, "new_map_layers", {})
                data.new_map_layers.setdefault(name.lower(), []).insert(0, tlayer)
                listed = len(templates_wanted) - len(tshared)
                made.append(f"{listed} templates in {tlayer}" + (
                    f" (and {len(tnames) - listed} they name: {', '.join(tnames[listed:])})" if len(tnames) > listed else ""))
        layers = getattr(data, "new_map_layers", {}).get(name.lower(), [])
        pilots = getattr(data, "new_map_pilots", {}).get(name.lower(), [])
        tunnels = getattr(data, "new_map_tunnels", {}).get(name.lower(), [])
        played = getattr(data, "map_missions", {}).get(name.lower(), [])
        contacts = name.lower() in getattr(data, "contract_maps", set()) or bool(played)
        hqs = missions.hq_flags(where, mdoc["hqs"]) if mdoc.get("hqs") else None
        # "hud_textures": {<game HUD texture>: <texture>}: the HUD and PDA draw
        # the map's own art while it's loaded (Foundry Console; written with
        # the map's texts after every step, when every texture is in)
        hud = mdoc.get("hud_textures") or {}
        if not isinstance(hud, dict):
            raise ValueError(f"{where}: \"hud_textures\" is {{<game texture>: <texture>}}")
        if hud:
            data.map_hud = getattr(data, "map_hud", {})
            data.map_hud.setdefault(name.lower(), {}).update({str(k): str(v) for k, v in hud.items()})
            data.map_text = getattr(data, "map_text", {})
            data.map_text.setdefault(name.lower(), {})
        # 0.469: "portraits": {<speaker or bank>: <texture>}: the speaker's
        # picture in the game's video-portrait box beside their voiced lines'
        # subtitles (written after every step: text.py _write_portraits)
        faces = mdoc.get("portraits") or {}
        if not isinstance(faces, dict) or not all(isinstance(k, str) and isinstance(v, str) and v
                                                  for k, v in faces.items()):
            raise ValueError(f"{where}: \"portraits\" is {{<speaker name or sound bank>: <texture>}}")
        if faces:
            data.map_portraits = getattr(data, "map_portraits", {})
            data.map_portraits.setdefault(name.lower(), {}).update(faces)
            for t in set(faces.values()):
                p = folder / "textures" / f"{t}.png"
                if p.is_file():
                    w, h, _ = png.decode(p.read_bytes())
                    if w > 256 or h > 256:
                        result.warnings.append(f"{where}: \"portraits\": {t} is {w}x{h}; the box draws 64x64, "
                                               f"so 128 or 256 square is plenty (big textures cost the game's heap)")
        inside = getattr(data, "new_map_interiors", {}).get(name.lower())
        # 0.541: the HQ's voiced lines show as the game's subtitles (vo.<cue>), as
        # voiced radio does: each new cue's text, unless the mod's texts give one.
        # The speaker's name is the bank's (interface.subtitlename.<bank>, from
        # the radio lines' "speaker"), the same leader's.
        voices = missions.line_voices(inside or {}, [c for c in getattr(data, "interior_contracts", [])
                                                     if c.get("map") == name.lower()])
        if voices:
            from .game import game_strings
            from .text import _set_strings
            have = {k.lower() for k in game_strings(data)}
            edits = {f"vo.{cue}": text for cue, text, _ in voices if f"vo.{cue}".lower() not in have}
            if edits:
                _set_strings(data, edits)
            result.changes.append(f"{name}: {len(voices)} voiced HQ line(s) shown as the game's subtitles (vo.<cue>), "
                                  f"not in the message box ({len(edits)} subtitle text(s) written)")
        clips = missions.chair_clips(inside or {})
        # 0.459: and what the staged lines play (theirs and its contracts' briefings)
        clips = sorted(set(clips) | set(missions.line_clips(inside or {}, [c for c in getattr(data, "interior_contracts", [])
                                                                       if c.get("map") == name.lower()])))
        # 0.459: and the room's people's poses
        clips = sorted(set(clips) | {c for i in (inside or {}).values() for c in (i.get("poses") or {}).values()})
        if clips:
            # retail's chair animations load with the briefing's layers; here
            # the map's own list loads them ([animation], as <faction>_briefing)
            lkey = name_hash(name)
            body = data.find_added(lkey, name_hash("list"))
            if body is None:
                raise ValueError(f"{where}: no load list for the HQ's animations")
            ltext = body.decode("latin-1")
            for clip in clips:
                ltext = missions.add_to_list(ltext, "animation", clip)
            data.replace_added(lkey, name_hash("list"), ltext.encode("latin-1"))
            result.changes.append(f"{name}: the HQ chairs', poses' and staged lines' animations load with the map ({', '.join(clips)})")
        for c in getattr(data, "interior_contracts", []):
            if c["map"] == name.lower() and c["interior"] not in (inside or {}):
                raise ValueError(f"missions/{c['id']}.json: \"contact\" \"interior\": {c['interior']}, but "
                                 f"{where} has no \"interiors\" {c['interior']}")
        # The game holds 16 objectives at once (Objective_FindOrCreate's pool;
        # a full pool makes Objective_* calls do nothing): free roam here
        # marks each placed giver, each HQ flag and each marked guard.
        givers = [c for c in getattr(data, "all_contracts", []) if c["map"] == name.lower() and c.get("position")
                  and c.get("target_type")]
        guards = [f for f, i in (inside or {}).items() if i["marker"] == "hq"]
        marks = len(givers) + len(hqs or {}) + len(guards)
        if marks > OBJECTIVE_SLOTS:
            result.warnings.append(
                f"{where}: free roam here marks {marks} things ({len(givers)} mission givers, {len(hqs or {})} HQ "
                f"flags, {len(guards)} HQ guards), but the game holds {OBJECTIVE_SLOTS} objectives at once: the "
                f"rest get no marker (give some givers \"marker\": \"none\", or offer them inside an HQ)")
        deck = any(d["map"] == name.lower() for d in getattr(data, "decks", []))
        if deck:
            lkey = data.find_added(key, name_hash("list"))
            if lkey is not None:
                text = lkey.decode("latin-1")
                for s_ in ("mission_objective", "mission_objectiveverify", "util_misc", "util_debug", "foundry_deck"):
                    text = missions.add_to_list(text, "script", s_)
                data.replace_added(key, name_hash("list"), text.encode("latin-1"))
        if (hqs or inside) and not contacts:
            lkey = data.find_added(key, name_hash("list"))
            if lkey is not None:
                text = lkey.decode("latin-1")
                for s_ in ("util_misc", "util_objectives"):
                    text = missions.add_to_list(text, "script", s_)
                data.replace_added(key, name_hash("list"), text.encode("latin-1"))
        if contacts:
            # the scripts its missions and contacts run (in case its list doesn't
            # load what SW's does)
            lkey = data.find_added(key, name_hash("list"))
            if lkey is not None:
                text = lkey.decode("latin-1")
                for s_ in ["mission", "mission_objective", "mission_objectiveverb", "mission_objectiveverify",
                           "util_misc", "util_debug", "gameflow", "hud", "util_banter", "util_objectives",
                           missions.CONTRACTS_SCRIPT] + played:
                    if any(r.key == name_hash(s_) for _, r in data.records(SCRIPT)) or \
                            data.find_added(name_hash(s_), SCRIPT) is not None:
                        text = missions.add_to_list(text, "script", s_)
                data.replace_added(key, name_hash("list"), text.encode("latin-1"))
        # maps json "scripts": the mod's (or game's) scripts its master script
        # runs after its own set-up, in its load list
        extra = [str(e) for e in mdoc.get("scripts") or []]
        for e in extra:
            if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", e):
                raise ValueError(f"{where}: \"scripts\": {e!r} isn't a script name (letters, digits and _)")
            if e.lower() == name.lower():
                raise ValueError(f"{where}: \"scripts\": {e} is the map's own master script")
            if not any(r.key == name_hash(e) for _, r in data.records(SCRIPT)) and \
                    data.find_added(name_hash(e), SCRIPT) is None:
                raise ValueError(f"{where}: \"scripts\": no script {e} (add scripts/{e}.lua)")
        if extra:
            lbody = data.find_added(key, name_hash("list"))
            if lbody is not None:
                text = lbody.decode("latin-1")
                for e in extra:
                    text = missions.add_to_list(text, "script", e)
                data.replace_added(key, name_hash("list"), text.encode("latin-1"))
        # 0.397: its side contracts: <map>_challenge, one script each, the
        # framework's scripts in its list, its texts
        from .. import challenges as _chal
        chs = [c for c in getattr(data, "challenges", []) if c["map"] == name.lower()]
        if chs:
            qname = f"{name.lower()}_challenge"
            if any(r.key == name_hash(qname) for _, r in data.records(SCRIPT)):
                raise ValueError(f"{where}: the game already has a script named {qname}")
            data.new("assets.dsk", name_hash(qname), SCRIPT, script.encode(script.new(qname, _chal.quadrant_script(name.lower(), chs))))
            for c in chs:
                if any(r.key == name_hash(c["name"]) for _, r in data.records(SCRIPT)):
                    raise ValueError(f"challenges/{c['id']}.json: the game already has a script named {c['name']}")
                data.new("assets.dsk", name_hash(c["name"]), SCRIPT, script.encode(script.new(c["name"], _chal.challenge_script(c))))
                _set_strings(data, _chal.strings(c))
            extra_s = []
            if any(c["type"] == "taxi" for c in chs):
                # 0.398: retail's challenge_taxi, patched for this map's districts
                thit = [(a_, r_) for a_, r_ in data.records(SCRIPT) if r_.key == name_hash("challenge_taxi")]
                if not thit:
                    raise ValueError(f"{where}: a taxi side contract needs the game's challenge_taxi script")
                tname = _chal.taxi_module(name.lower())
                data.new("assets.dsk", name_hash(tname), SCRIPT, script.encode(script.new(
                    tname, _chal.taxi_script(script.decode(data.current(*thit[0])).source))))
                extra_s.append(tname)
            lbody = data.find_added(key, name_hash("list"))
            if lbody is not None:
                text = lbody.decode("latin-1")
                for s_ in list(_chal.SCRIPTS) + sorted({_chal.TYPE_SCRIPTS[c["type"]] for c in chs}) + [qname] + \
                        extra_s + [c["name"] for c in chs]:
                    text = missions.add_to_list(text, "script", s_)
                data.replace_added(key, name_hash("list"), text.encode("latin-1"))
            made.append(f"{len(chs)} side contracts ({', '.join(c['id'] + ' ' + c['type'] for c in chs)}) in {qname}")
            # their templates: the game's or this map's copies
            by_name_c, _ = _world_index(data, [data.archive(n) for n in ARCHIVES if (data.dir / n).exists()])
            for c in chs:
                for t in [c["starter"][0]] + [t for t, _ in c["spawns"]] + \
                        ([c["targets"][0]] if c.get("targets") else []) + ([c["object"][0]] if c.get("object") else []) + \
                        [r for d in c.get("districts") or [] for r in d["riders"]]:
                    if t.lower() not in own_copies and not by_name_c.get(t.lower()):
                        raise ValueError(f"challenges/{c['id']}.json: no template {t!r} (a game template, or one of "
                                         f"{where}'s \"templates\" copies)")
        if not any(r.key == key for _, r in data.records(SCRIPT)) and data.find_added(key, SCRIPT) is None:
            if mdoc.get("start") or mdoc.get("message") or mdoc.get("weather") or layers or pilots or contacts or extra or chs \
                    or tunnels or name.lower() in getattr(data, "map_backs_in", set()) or mdoc.get("_like") \
                    or hqs or inside or deck or mdoc.get("any_captive") or mdoc.get("relations") \
                    or mdoc.get("collateral_fines") is False or mdoc.get("allied_fines") is False or mdoc.get("shop_url") \
                    or name.lower() in getattr(data, "map_ai", {}) \
                    or name.lower() in getattr(data, "map_civilian_mood", {}) \
                    or name.lower() in getattr(data, "map_fog", {}) \
                    or _has_cycle(folder, name) \
                    or mdoc.get("music") \
                    or name.lower() in getattr(data, "map_no_strike_duck", set()) \
                    or name.lower() in getattr(data, "map_no_ai_strike_duck", set()):
                back = _after_mission(where, name.lower(), mdoc)
                source = map_script(name, mdoc, layers, pilots, contacts, extra, hqs, inside, deck=deck,
                                    gates=getattr(data, "layer_gates", {}), tunnels=tunnels, back=back,
                                    back_in=name.lower() in getattr(data, "map_backs_in", set()),
                                    challenges=bool(chs), milestones=getattr(data, "milestones", None))
                if back:
                    made.append(f"after a contract here: back to {back[0]}")
                made.append("script (" + ", ".join(
                    (["where you arrive"] if (mdoc.get("start") or {}).get("position") else [])
                    + ([f"loads {', '.join(layers)}"] if layers else [])
                    + (["a message"] if mdoc.get("message") else [])
                    + (["a pilot back"] if pilots else [])
                    + ([f"tunnels {', '.join(t['name'] for t in tunnels)}"] if tunnels else [])
                    + ([f"missions {', '.join(played)}" if played else "contracts"] if contacts else [])
                    + ([f"runs {', '.join(extra)}"] if extra else [])
                    + ([f"HQ flags for {', '.join(hqs)}"] if hqs else [])
                    + ([f"HQ interiors for {', '.join(inside)}"] if inside else [])
                    + (["its Deck of 52"] if deck else [])) + ")")
            else:
                hit = [(a, r) for a, r in data.records(SCRIPT) if r.key == name_hash(src)]
                source = script.decode(data.current(*hit[0])).source if hit else map_script(name, mdoc, [])
                made.append(f"script (a copy of {src}'s)" if hit else "script")
            data.new("assets.dsk", key, SCRIPT, script.encode(script.new(name, source.replace("\r\n", "\n"))))
        else:
            if layers:
                result.warnings.append(f"{where}: scripts/{name}.lua is its master script, so load "
                                       f"{', '.join(layers)} from it (Utility_ReadLevelFile)")
            if extra:
                result.warnings.append(f"{where}: scripts/{name}.lua is its master script, so run "
                                       f"{', '.join(extra)} from it (Utility_LoadUtilityScript)")
        # its level: a levels.ini section (as the source's) and a copy of its config
        lpath = "DATAxbox/levels.ini"
        levels = data.files[lpath].decode("latin-1") if lpath in data.files else \
            (data.dir / "levels.ini").read_bytes().decode("latin-1")
        texts = sky.level_texts(data.dir, src, data.files)
        if texts:
            conf_path = next(iter(texts))                       # DATAxbox/TEST/blank.ini
            conf_dir = conf_path.rsplit("/", 1)[0]
            new_conf = f"{conf_dir}/{name}.ini"
            # The level runs the script its config names (MainMasterScript):
            # blank's names none, so its script never ran. Name the map's own,
            # unless the source names one (sw's: global, free roam itself).
            def with_master(text):
                if re.search(r"(?im)^\s*MainMasterScript\b", text):
                    return text
                nl_ = "\r\n" if "\r\n" in text else "\n"
                return f"MainMasterScript\t{name}{nl_}{nl_}" + text
            master = re.search(r"(?im)^\s*MainMasterScript\s+(\S+)", texts[conf_path])
            if master and layers:
                result.warnings.append(f"{where}: {src}'s config runs the script {master.group(1)}, not "
                                       f"{name}'s, so {', '.join(layers)} won't load with it; load them from "
                                       f"{master.group(1)} or copy blank")
            conf_text = with_master(texts[conf_path])
            radar = _map_radar(data, folder, name, mdoc, where, made)
            if radar:
                conf_text = _set_config_line(conf_text, "RadarTexture", radar)
            conf_text = _map_ambience(data, name, mdoc, where, conf_text, made)
            traffic =getattr(data, "new_map_traffic", {}).get(name.lower())
            if traffic:
                from .. import encounters as _enc
                conf_text = _enc.add_traffic_zones(conf_text, traffic)
                made.append(f"{len(traffic)} traffic zone{'s' if len(traffic) != 1 else ''}")
            data.files[new_conf] = conf_text.encode("latin-1")
            xbox = next(iter(list(texts.values())[1:]), None)   # its Xbox config, if any
            xbox = _map_detail(folder, name, mdoc, where, with_master(xbox) if xbox else None, made)
            if xbox:
                data.files[f"{conf_dir}/{name}_XBOX.ini"] = xbox.encode("latin-1")
            rel = "\\" + new_conf[len("DATAxbox/"):].replace("/", "\\")
            nl = "\r\n" if "\r\n" in levels else "\n"
            if not re.search(rf"(?im)^\[LV_{re.escape(name)}\]", levels):
                section = (f"[LV_{name}]{nl}Name\t\t\t{name}{nl}Path\t\t\t\\{conf_dir[len('DATAxbox/'):]}\\{nl}"
                           f"AssetFile\t\t\\{conf_dir[len('DATAxbox/'):]}\\{name}.lvl{nl}"
                           f"TextureFile\t\t\\{conf_dir[len('DATAxbox/'):]}\\{name}t.lvl{nl}"
                           f"WorldFile\t\t\\{conf_dir[len('DATAxbox/'):]}\\{name}w.lvl{nl}ConfigFile\t\t{rel}{nl}")
                levels = levels.rstrip("\r\n") + nl + nl + section
                # and in the list of level names, as the game lists them
                m = re.search(r"(?im)^\[LevelNamesList\][^\[]*", levels)
                if m:
                    block = m.group(0).rstrip("\r\n")
                    levels = (levels[:m.start()] + block + nl + f"LevelName\tLV_{name}" + nl + nl
                              + levels[m.end():].lstrip("\r\n"))
                data.files[lpath] = levels.encode("latin-1")
        result.changes.append(f"map {name}: new, from {src} ({', '.join(made)}; a level in levels.ini"
                              + (f", config {name}.ini" if texts else "") + f"); enter it with "
                              f"Utility_ResetToBaseLayerOnly('{name}')")

def _sky_texts(data, map_name):
    """{"DATAxbox/SW/SW.ini": text, ...}: a map's level config files as the
    build has them so far (another step may have changed them)."""
    from .. import sky
    return sky.level_texts(data.dir, map_name, data.files)

def _apply_sky(data, folder, result):
    """sky/<map>.json: the map's base sky and its atmosphere presets (edited
    or new), written into its level config files (loose DATAxbox files)."""
    from .. import sky
    for f in sorted((folder / "sky").glob("*.json")) if (folder / "sky").is_dir() else []:
        texts = _sky_texts(data, f.stem)
        if not texts:
            raise ValueError(f"sky/{f.name}: no level named {f.stem!r} (its file is named after the map, e.g. sw.json)")
        doc = json.loads(f.read_text(encoding="utf-8"))
        new, changes = sky.apply(texts, doc, f"sky/{f.name}")
        for path, text in new.items():
            if text != texts[path]:
                data.files[path] = text.encode("latin-1")
        if changes:
            result.changes.append(f"sky {f.stem}: " + "; ".join(changes))
        _apply_cycle(data, f, doc, new, result)

def _has_cycle(folder, name):
    p = folder / "sky" / f"{name.lower()}.json"
    return p.exists() and bool(json.loads(p.read_text(encoding="utf-8")).get("cycle"))

def _apply_cycle(data, f, doc, texts, result):
    """0.621: a map's day and night ("cycle") and its "decline": a call to
    Foundry Console (Foundry_SkyCycle) as the map's own script starts."""
    from .. import script, sky
    c = sky.cycle(doc, f"sky/{f.name}")
    if c is None:
        return
    have = sky.presets_of(texts)
    for h in c["hours"]:
        if h["preset"].lower() not in have:
            raise ValueError(f"sky/{f.name}: cycle hour {h['at']:g}: the map has no preset {h['preset']!r} "
                             f"(it has {', '.join(sorted(p['name'] for p in have.values()))})")
    master = data.find_added(name_hash(f.stem), SCRIPT)
    if master is None:
        raise ValueError(f"sky/{f.name}: a \"cycle\" goes on a map of the mod's own (maps/{f.stem}.json)")
    old = script.decode(master)
    text = old.source
    at = text.find("function ScriptInit()")
    if at < 0:
        raise ValueError(f"sky/{f.name}: the map's own script has no ScriptInit for \"cycle\"")
    at = text.index("\n", at) + 1
    nl = "\r\n" if "\r\n" in text else "\n"
    call = f"if Foundry_SkyCycle then{nl}Foundry_SkyCycle('{sky.cycle_text(c)}'){nl}end{nl}"
    data.replace_added(name_hash(f.stem), SCRIPT, script.encode(script.with_source(old, text[:at] + call + text[at:])))
    data.cycle_skies = getattr(data, "cycle_skies", {})
    data.cycle_glows = getattr(data, "cycle_glows", {})
    data.cycle_glows[f.stem.lower()] = list(c["glow"])
    data.cycle_skies[f.stem.lower()] = sorted({v.lower() for h in c["hours"] for k, v in have[h["preset"].lower()]["keys"]
                                               if k.lower() == "skytexture"})
    result.changes.append(f"sky {f.stem}: day and night, a day in {c['minutes']:g} minutes from {c['start']:g} o'clock: "
                          + ", ".join(f"{h['at']:g} {h['preset']}" for h in c["hours"]) + ", with Foundry Console")
    if not any(h["night"] for h in c["hours"]):
        result.warnings.append(f"sky/{f.name}: no hour of the cycle has \"night\", so none is dark for the ground and "
                               f"buildings (\"night\": 1 on the night's preset)")

def _cycle_textures(data, result):
    """The skies a cycle's presets show, in the map's load list: an hour's
    comes in hours after the map loaded, so nothing else would have it there."""
    from .. import encounters, texture
    from ..missions import add_to_list
    for name, skies in sorted(getattr(data, "cycle_skies", {}).items()):
        key, LIST = name_hash(name), name_hash("list")
        body = data.find_added(key, LIST)
        if body is None:
            continue
        there = {r.key for _, r in data.records(texture.TEXTURE)} | {
            k for recs in data.add.values() for k, kind, _ in recs if kind == texture.TEXTURE}
        text = body.decode("latin-1")
        have = {t.lower() for k, v in encounters.parse_list(text).items() if k.lower() == "texture" for t in v}
        new = text
        for t in getattr(data, "cycle_glows", {}).get(name, []):
            if name_hash(t) not in there:
                raise ValueError(f"sky/{name}.json: \"glow\": no texture {t!r} in the game or the mod")
        for t in skies:
            if name_hash(t) not in there:
                raise ValueError(f"sky/{name}.json: the cycle's presets show the sky {t!r}, which isn't a texture")
            if t not in have:
                new = add_to_list(new, "texture", t)
        if new != text:
            data.replace_added(key, LIST, new.encode("latin-1"))
            result.changes.append(f"map {name}: loads the skies {', '.join(t for t in skies if t not in have)} for its "
                                  f"day and night")

def _sky_textures(texts):
    """The sky textures config files name (SkyTexture and FlatSkyTexture, in base skies and presets)."""
    return {m.group(1).lower() for t in texts.values()
            for m in re.finditer(r"(?im)^\s*(?:Flat)?SkyTexture\s+(\S+)", t)}

def _all_level_skies(data):
    """Every sky texture any level config names (the game's and this build's)."""
    texts = {str(p): p.read_bytes().decode("latin-1") for p in data.dir.rglob("*.ini")}
    texts.update({p: b.decode("latin-1") for p, b in data.files.items() if p.lower().endswith(".ini")})
    return _sky_textures(texts)

def _trim_map_skies(data, folder, result):
    """A new map's list loads the skies its source's and "loads_like" map's
    lists do (blank's: skytexture_peru2 and skytexture_nwwinter, other
    levels' skies, 512 KB each); keep only the sky textures its own config
    names, base sky and presets, as the sky steps left it."""
    _cycle_textures(data, result)
    from .. import encounters
    from ..missions import add_to_list
    for name in sorted(getattr(data, "like_skies", set())):
        key, LIST = name_hash(name), name_hash("list")
        body = data.find_added(key, LIST)
        if body is None:
            continue
        used = _sky_textures(_sky_texts(data, name))
        copied = _all_level_skies(data)
        text = body.decode("latin-1")
        have = {t.lower() for k, v in encounters.parse_list(text).items() if k.lower() == "texture" for t in v}
        drop = (copied - used) & have
        lines = [l for l in text.split("\n")
                 if not (l.strip().lower().startswith("load ") and l.strip()[5:].strip().lower() in drop)]
        new = "\n".join(lines)
        data.skies_dropped = getattr(data, "skies_dropped", {})
        gone = data.skies_dropped.setdefault(name, set())
        gone |= drop
        for t in sorted(gone & used):            # dropped for an earlier mod; a later mod's sky uses it
            new = add_to_list(new, "texture", t)
            gone.discard(t)
        if new != text:
            data.replace_added(key, LIST, new.encode("latin-1"))
            if drop:
                result.changes.append(f"map {name}: doesn't load the skies {', '.join(sorted(drop))} "
                                      f"(its own sky doesn't use them)")


# names from the build's other parts (imported last: the parts use each other)
from ._base import (ARCHIVES, SCRIPT, WORLD)  # noqa: E402
from .text import (_set_strings, SHOP_URL_MAX)  # noqa: E402
CIVILIAN_MOOD_FACTIONS = ("allies", "sk", "mafia", "china")   # Foundry_MapCivilianMood's order

def map_fog(fog, where):
    """0.500: a map's "fog" as Foundry_MapFog's arguments: (r, g, b, start,
    end), or () for {"off": true} (pushed out of sight)."""
    if not isinstance(fog, dict) or set(fog) - {"colour", "color", "start", "end", "off"}:
        raise ValueError(f"{where}: \"fog\" is {{\"colour\": [r, g, b], \"start\": metres, \"end\": metres}} "
                         f"or {{\"off\": true}}")
    if fog.get("off") is True:
        if set(fog) != {"off"}:
            raise ValueError(f"{where}: \"fog\" {{\"off\": true}} takes nothing else")
        return ()
    if "off" in fog and fog["off"] is not False:
        raise ValueError(f"{where}: \"fog\" \"off\" is true or false")
    colour = fog.get("colour", fog.get("color"))
    if not (isinstance(colour, list) and len(colour) == 3 and all(
            isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= 255 for v in colour)):
        raise ValueError(f"{where}: \"fog\" \"colour\" is [r, g, b], each 0 to 255 (the game's 48 56 64)")
    start, end = fog.get("start"), fog.get("end")
    for k, v in (("start", start), ("end", end)):
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 <= v <= 100000:
            raise ValueError(f"{where}: \"fog\" \"{k}\" is a distance, 0 to 100000 (the game's 200 and 400)")
    if end <= start:
        raise ValueError(f"{where}: \"fog\" \"end\" (full fog) is beyond \"start\" (clear up to it)")
    return (colour[0], colour[1], colour[2], float(start), float(end))


from .objects import (_after_mission, _map_doc, _move_player_start, _rules, LIKE_KEYS)  # noqa: E402
from .layers import (_map_templates, _trim_like_loads, _world_index)  # noqa: E402
