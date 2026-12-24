"""Text: strings, a new map's texts, the Deck of 52's cards, shops and the map's lists.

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


def _apply_text(data, folder, result):
    files = sorted((folder / "text").glob("*.json"))
    if not files:
        return
    edits = {}
    for f in files:
        doc = json.loads(f.read_text(encoding="utf-8"))
        if not isinstance(doc, dict):
            raise ValueError(f"{f.name}: expected an object of key -> text")
        if "map" in doc:
            # {"map": <a mod's new map>, "strings": {key: text}}: text there only
            strings = doc.get("strings")
            if not isinstance(strings, dict):
                raise ValueError(f"text/{f.name}: with \"map\", the texts go in \"strings\": {{key: text}}")
            n = _map_strings(data, str(doc["map"]), {str(k): str(v) for k, v in strings.items()},
                             f"text/{f.name}")
            result.changes.append(f"text/{f.name}: {n} strings of {doc['map']}'s own (the game's stay elsewhere)")
            continue
        edits.update({str(k): str(v) for k, v in doc.items()})
    if edits:
        changed, added = _set_strings(data, edits)
        result.changes.append(f"text: {changed} strings changed, {added} entries added")

MAP_TEXT_PREFIX = "foundry_map_"

def _map_strings(data, map_name, edits, where, keep_set=False):
    """Texts a mod's new map shows instead of the game's (text/*.json or
    factions.json with "map"): each game key's text goes in beside it under
    <key>.foundry_map_<map> (the same string table), and the map's master
    script asks Foundry Console to show it for the key while the map is
    loaded (Foundry_MapText; put back on the next level load). A key the
    game hasn't is simply added. keep_set: leave keys the map already has
    text for (factions.json's renames of the game's texts run after the
    deck: they put retail's bios back, renamed, over the deck's own).
    Returns the count."""
    m = map_name.lower()
    if keep_set:
        done = {k for k, _ in (getattr(data, "map_text", {}).get(m) or {}).items()}
        edits = {k: v for k, v in edits.items() if k.lower() not in done}
    if m not in getattr(data, "new_maps", set()):
        raise ValueError(f"{where}: \"map\": {map_name!r} isn't a mod's new map (maps/<name>.json); "
                         f"text only for a game map isn't possible yet")
    have = game_strings(data)
    lower = {k.lower(): k for k in have}
    plain, alt = {}, {}
    pairs = data.map_text = getattr(data, "map_text", {})
    for key, text in edits.items():
        game_key = lower.get(key.lower())
        if game_key is None:
            plain[key] = text
            continue
        other = f"{game_key}.{MAP_TEXT_PREFIX}{m}"
        alt[other] = text
        pairs.setdefault(m, {})[game_key.lower()] = (game_key, other)
    if plain or alt:
        _set_strings(data, {**plain, **alt})
    return len(plain) + len(alt)

def _apply_deck(data, folder, result):
    """deck/<suit>.json: a mod's own Deck of 52 on its new map (deck.py): the
    cards' texts and portraits shown there instead of the game's (map text,
    HUD art), and foundry_deck, which swaps the PDA's card states while free
    roam is there and arms its number cards."""
    from .. import deck as deckmod
    files = sorted((folder / "deck").glob("*.json"))
    if not files:
        return
    mod_maps = {f.stem.lower() for f in (folder / "maps").glob("*.json")} if (folder / "maps").is_dir() else set()
    data.decks = getattr(data, "decks", [])
    mine = []
    for f in files:                     # several suits on a map: one file each
        where = f"deck/{f.name}"
        d = deckmod.parse(where, json.loads(f.read_text(encoding="utf-8")), mod_maps, folder)
        if any(o["map"] == d["map"] and o["suit"] == d["suit"] for o in data.decks + [m for _, m in mine]):
            raise ValueError(f"{where}: {d['map']} already has a {d['suit']} deck")
        mine.append((where, d))
    for where, d in mine:
        _map_strings(data, d["map"], deckmod.strings(d), where)
        faces = 0
        for c in d["cards"]:
            if not c["face"]:
                continue
            path = folder / c["face"]
            if not path.is_file():
                raise ValueError(f"{where}: no {c['face']} (the {deckmod.RANK_NAMES[c['rank']].lower()}'s portrait)")
            w, h, rgba = png.decode(path.read_bytes())
            if (w, h) != (128, 128):
                result.warnings.append(f"{where}: {c['face']} is {w}x{h}; the game's card portraits are 128x128 "
                                       "(the PDA draws them at that shape)")
            tname = deckmod.face_texture(d["map"], d["suit"], c["rank"])
            built = texture.encode(texture.new(tname, w, h, rgba))
            data.new("streamed.dsk", name_hash(tname), texture.TEXTURE, built)
            data.map_hud = getattr(data, "map_hud", {})
            data.map_hud.setdefault(d["map"], {})[f"{d['suit']}{c['rank']}_face"] = tname
            faces += 1
        data.decks.append(d)
        number = [c for c in d["cards"] if c["rank"] <= 10]
        placed = [c for c in number if c["actor"]]
        result.changes.append(
            f"{where}: {d['suit']} on {d['map']}: {len(d['cards'])} cards' texts, {faces} portraits, "
            f"{len(placed)} of {len(number)} number cards placed (verify objectives in free roam there)")
        for c in number:
            if not c["actor"]:
                result.warnings.append(f"{where}: the {deckmod.RANK_NAMES[c['rank']].lower()} has no \"actor\" "
                                       "(its placed character): it can't be found or verified yet")
    # "others" (one deck file per map gives it): the suits no deck on the map uses
    for where, d in mine:
        o = d.get("others")
        if not o:
            continue
        used = {x["suit"] for x in data.decks if x["map"] == d["map"]}
        _map_strings(data, d["map"], deckmod.others_strings(o, used), where)
        if o["face"]:
            path = folder / o["face"]
            if not path.is_file():
                raise ValueError(f"{where}: no {o['face']} (\"others\" \"face\")")
            w, h, rgba = png.decode(path.read_bytes())
            tname = deckmod.other_face_texture(d["map"])
            if data.find_added(name_hash(tname), texture.TEXTURE) is None:
                data.new("streamed.dsk", name_hash(tname), texture.TEXTURE,
                         texture.encode(texture.new(tname, w, h, rgba)))
            data.map_hud = getattr(data, "map_hud", {})
            for suit in deckmod.SUITS:
                if suit not in used:
                    for rank in range(2, 15):
                        data.map_hud.setdefault(d["map"], {})[f"{suit}{rank}_face"] = tname
        result.changes.append(f"{where}: \"others\" for {', '.join(x for x in deckmod.SUITS if x not in used)} "
                              f"on {d['map']}")
    key = name_hash(deckmod.SCRIPT)
    src = deckmod.script(data.decks)
    if data.find_added(key, SCRIPT) is not None:
        data.replace_added(key, SCRIPT, script.encode(script.new(deckmod.SCRIPT, src)))
    else:
        data.new("assets.dsk", key, SCRIPT, script.encode(script.new(deckmod.SCRIPT, src)))

def _text_parents(data):
    """{map: the map whose texts and HUD art it shows too}: a "like" map's
    other (0.395), and (0.462) a new map a contract plays on, its giver's
    new map's (the deck's cards verified there)."""
    out = dict(getattr(data, "map_likes", {}))
    new = getattr(data, "new_maps", set())
    for c in getattr(data, "all_contracts", []):
        play, giver = (c.get("play") or "").lower(), (c.get("map") or "").lower()
        if play and giver and play != giver and play in new and giver in new and play not in out:
            out[play] = giver
    return out


PORTRAIT_KEY = "interface.subtitleportrait."


def _write_portraits(data, result):
    """0.469: maps json "portraits" {<speaker or bank>: <texture>}: each
    becomes interface.subtitleportrait.<bank> = <texture> (the port puts that
    texture in the game's video-portrait box while a voiced line of the bank
    shows its subtitle), a speaker named as their lines' "speaker" set it
    (one bank each: missions.speaker_name). Returns {map: {texture}} for the
    maps' load lists."""
    have = {r.key for _, r in data.records(texture.TEXTURE)} | \
        {k for k, kind, _ in data.added() if kind == texture.TEXTURE}
    spoken = getattr(data, "speaker_banks", {})
    out = {}
    for m, faces in sorted(getattr(data, "map_portraits", {}).items()):
        where = f"maps/{m}.json: \"portraits\""
        banks = {k.split(".", 2)[2]: v[0][:-2] for (on, k), v in spoken.items() if on == m}
        strings = {}
        for who, tex in sorted(faces.items()):
            if name_hash(tex) not in have:
                raise ValueError(f"{where}: no texture named {tex!r} (add textures/{tex}.png)")
            hits = [b for b, label in banks.items() if label == who.strip()] or \
                ([who.lower()] if re.fullmatch(r"[A-Za-z0-9_]+", who) else [])
            if not hits:
                raise ValueError(f"{where}: {who!r} isn't a speaker of a voiced line on {m}, nor a sound bank")
            if who.lower() not in banks and not any(banks.get(b) == who.strip() for b in hits):
                result.warnings.append(f"{where}: no voiced line on {m} has speaker or bank {who!r}: "
                                       f"its portrait shows for that bank's lines only")
            for b in hits:
                strings[PORTRAIT_KEY + b] = tex
        _map_strings(data, m, strings, where)
        data.map_text.setdefault(m, {})
        out[m] = set(faces.values())
        result.changes.append(f"maps/{m}.json: {len(strings)} speakers' portraits beside their subtitles "
                              f"({', '.join(sorted(k[len(PORTRAIT_KEY):] for k in strings))})")
    return out


def _write_map_text(data, result):
    """After every step: each new map with texts of its own (_map_strings)
    gets a script, foundry_maptext_<map>, listing them, that its master
    script runs first thing (with Foundry Console; without it the game's
    texts show)."""
    from .. import missions
    have = {r.key for _, r in data.records(texture.TEXTURE)} | \
        {k for k, kind, _ in data.added() if kind == texture.TEXTURE}
    # 0.395: a "like" map shows the other's texts too (its deck's cards: an
    # ace verified there shows the map's own name and bio), its own winning
    texts = data.map_text = getattr(data, "map_text", {})
    huds = data.map_hud = getattr(data, "map_hud", {})
    faces = _write_portraits(data, result)
    for child, parent in sorted(_text_parents(data).items()):
        if parent in faces:
            faces[child] = faces[child] | faces[parent] if child in faces else set(faces[parent])
            texts.setdefault(child, {})
        if parent in texts:
            texts[child] = {**texts[parent], **texts.get(child, {})}
        # 0.462: and its HUD art (the deck's card portraits): an ace verified on
        # the map its contract plays on showed the game's photo (Gaza's
        # sw_allies21 on gaza_tunnels)
        if parent in huds:
            huds[child] = {**huds[parent], **huds.get(child, {})}
            texts.setdefault(child, {})
    for m, pairs in sorted(getattr(data, "map_text", {}).items()):
        name = f"foundry_maptext_{m}"
        hud = getattr(data, "map_hud", {}).get(m, {})
        for old, new in hud.items():
            for t in (old, new):
                if name_hash(t) not in have:
                    raise ValueError(f"maps/{m}.json: \"hud_textures\": no texture named {t!r}"
                                     + (f" (add textures/{t}.png)" if t == new else ""))
        rows = "".join(f"{missions._lua(k)}, {missions._lua(o)},\n" for k, o in sorted(pairs.values()))
        hud_rows = "".join(f"{missions._lua(k)}, {missions._lua(o)},\n" for k, o in sorted(hud.items()))
        src = (f"-- Generated by Mercenaries Foundry: {m}'s own texts (Foundry Console puts the game's back\n"
               f"-- when another level loads)\n"
               f"tFoundryMapText = {{\n{rows}}}\n"
               f"function foundry_MapText()\n"
               f"if not Foundry_MapText then return 0 end\n"
               f"local n = 0\n"
               f"for i = 1, table.getn(tFoundryMapText), 2 do\n"
               f"if Foundry_MapText(tFoundryMapText[i], tFoundryMapText[i + 1]) then n = n + 1 end\n"
               f"end\n"
               f"return n\n"
               f"end\n"
               f"-- the HUD and PDA draw these textures as the second ones (their sprites' texture\n"
               f"-- hashes, put back on the next level load)\n"
               f"tFoundryMapHud = {{\n{hud_rows}}}\n"
               f"function foundry_MapHud()\n"
               f"if not Foundry_MapTexture then return 0 end\n"
               f"local n = 0\n"
               f"for i = 1, table.getn(tFoundryMapHud), 2 do\n"
               f"if Foundry_MapTexture(tFoundryMapHud[i], tFoundryMapHud[i + 1]) then n = n + 1 end\n"
               f"end\n"
               f"return n\n"
               f"end\n")
        data.new("assets.dsk", name_hash(name), SCRIPT, script.encode(script.new(name, src)))
        from ..missions import add_to_list
        LIST = name_hash("list")
        body = data.find_added(name_hash(m), LIST)
        if body is None:
            raise ValueError(f"maps/{m}.json: no load list for the map's texts")
        ltext = add_to_list(body.decode("latin-1"), "script", name)
        for new in list(hud.values()) + sorted(faces.get(m, ())):   # loaded with the map, or nothing draws
            ltext = add_to_list(ltext, "texture", new)
        data.replace_added(name_hash(m), LIST, ltext.encode("latin-1"))
        master = data.find_added(name_hash(m), SCRIPT)
        if master is None:
            raise ValueError(f"maps/{m}.json: no master script for the map's texts")
        old = script.decode(master)
        text = old.source
        at = text.find("function ScriptInit()")
        if at < 0:
            raise ValueError(f"maps/{m}.json: its master script has no ScriptInit for the map's texts")
        at = text.index("\n", at) + 1
        nl = "\r\n" if "\r\n" in text else "\n"
        call = (f"Utility_LoadUtilityScript('{name}'){nl}"
                f"foundry_MapText(){nl}"
                f"foundry_MapHud(){nl}")
        data.replace_added(name_hash(m), SCRIPT, script.encode(script.with_source(old, text[:at] + call + text[at:])))
        result.changes.append(f"maps/{m}.json: {len(pairs)} texts" + (f" and {len(hud)} HUD textures" if hud else "")
                              + f" of its own, shown there with Foundry Console ({name})")

SHOP_URL_MAX = 23      # the game's "http://www.menace.ru/%s" and its terminator: 24 bytes

def _write_like_lists(data, result):
    """After every step: a "like" map's load list loads what the other map's
    loads (models, textures, scripts, animations...), all but its terrain and
    layers, so its templates' and HUD art's assets are in (0.395)."""
    from .. import encounters, missions
    skip = {k.lower() for k in encounters.LAYER_KINDS} | {"terrain"}
    for child, parent in sorted(getattr(data, "map_likes", {}).items()):
        pbody, cbody = data.find_added(name_hash(parent), name_hash("list")), data.find_added(name_hash(child), name_hash("list"))
        if pbody is None or cbody is None:
            continue
        text = cbody.decode("latin-1")
        n = 0
        for kind, names in encounters.parse_list(pbody.decode("latin-1")).items():
            if kind.lower() in skip:
                continue
            for nm in names:
                new = missions.add_to_list(text, kind, nm)
                n += new != text
                text = new
        data.replace_added(name_hash(child), name_hash("list"), text.encode("latin-1"))
        result.changes.append(f"maps/{child}.json: like {parent}: {n} of {parent}'s loads added to its load list")

CUES_PER_CALL = 200               # pairs per Foundry_MapCues call (one Lua string each)


def map_voice_pairs(where, voices, lib, new_cues):
    """[(from cue, to cue)] a map's "voices" asks for. new_cues {bank lower:
    {cue lower: name}} are the mod's new cues (sounds/<bank>/new/)."""
    pairs = []
    for key, value in voices.items():
        if "." in key:
            if "." not in value:
                raise ValueError(f"{where}: \"voices\": {key}: give the cue to play instead as <bank>.<cue>")
            for full in (key, value):
                bank, _, cue = full.partition(".")
                mine = new_cues.get(bank.lower(), {})
                try:
                    known = cue.lower() in mine or lib.sound_bank(bank).cue(cue) is not None
                except KeyError:
                    raise ValueError(f"{where}: \"voices\": the game has no sound bank {bank!r}") from None
                if not known:
                    raise ValueError(f"{where}: \"voices\": no cue {full!r} (the game's, or the mod's "
                                     f"sounds/{bank}/new/)")
            pairs.append((key, value))
            continue
        bank, prefix = key, value
        try:
            sb = lib.sound_bank(bank)
        except KeyError:
            raise ValueError(f"{where}: \"voices\": the game has no sound bank {bank!r}") from None
        mine = new_cues.get(bank.lower(), {})
        found = 0
        for cue in sb.cues:
            name = mine.get((prefix + cue.name).lower())
            if name:
                pairs.append((f"{bank}.{cue.name}", f"{bank}.{name}"))
                found += 1
        if not found:
            raise ValueError(f"{where}: \"voices\": {bank}: the mod has no new cue named {prefix}<a cue of {bank}> "
                             f"(sounds/{bank}/new/{prefix}<cue>.wav or .json)")
    return pairs


def _map_cue_pairs(data):
    """{map: (where, [(game cue, cue played instead)])}: each new map's
    "voices", and (0.477) a "like" map's or a contract's play map's other's
    (its own winning), as map text does (_text_parents)."""
    maps = getattr(data, "map_voices", {})
    if not maps:
        return {}
    lib = getattr(data, "sound_library", None)
    if lib is None:
        from .. import sounds
        lib = sounds._library(data)
    new_cues = {b: {k: v[0] for k, v in cues.items()} for b, cues in getattr(data, "sound_new", {}).items()}
    out = {m: (where, map_voice_pairs(where, voices, lib, new_cues)) for m, (where, voices) in maps.items()}
    for child, parent in _text_parents(data).items():
        if parent in out:
            where, pairs = out.get(child, (out[parent][0], []))
            mine = {a.lower() for a, _ in pairs}
            out[child] = (where, pairs + [(a, b) for a, b in out[parent][1] if a.lower() not in mine])
    return out


def _map_cue_stages(data):
    """0.623: {map: [(contract id, [(game cue, cue played instead)])]}: each new
    map's "voices_after", a "like" map's before its own."""
    maps = getattr(data, "map_voices_after", {})
    if not maps:
        return {}
    lib = getattr(data, "sound_library", None)
    if lib is None:
        from .. import sounds
        lib = sounds._library(data)
    new_cues = {b: {k: v[0] for k, v in cues.items()} for b, cues in getattr(data, "sound_new", {}).items()}
    out = {m: [(c, map_voice_pairs(f"{where} (after {c})", v, lib, new_cues)) for c, v in stages]
           for m, (where, stages) in maps.items()}
    for child, parent in _text_parents(data).items():
        if parent in maps:
            out[child] = out[parent] + (out[child] if child in maps else [])
    return out


def _map_cue_subtitles(data, result):
    """0.477: a cue a map's "voices" plays instead shows its own subtitle
    there: the game shows vo.<the cue asked for> (Gaza's Fiona saying her own
    line under retail's "Agent Mitchell Buford isn't going to be happy about
    this"), so vo.<the game's cue> becomes vo.<the map's cue>'s text on that
    map, unless the map's text already sets it. Before _write_map_text."""
    pairs = _map_cue_pairs(data)
    if not pairs:
        return
    have = game_strings(data)
    lower = {k.lower(): k for k in have}
    for m, (where, cues) in sorted(pairs.items()):
        if m not in getattr(data, "new_maps", set()):
            continue
        done = {k for k in (getattr(data, "map_text", {}).get(m) or {})}
        edits = {}
        for a, b in cues:
            src = lower.get(f"vo.{b}".lower())
            if src and f"vo.{a}".lower() not in done:
                edits[f"vo.{a}"] = have[src]
        if edits:
            _map_strings(data, m, edits, where)
            result.changes.append(f"{where}: {len(edits)} of its voices' subtitles shown in place of the game's on {m}")


def _write_map_cues(data, result):
    """After every step: a new map with "voices" has its master script's
    ScriptInit give Foundry Console the cues to play in place of the game's
    while it's loaded (Foundry_MapCues; forgotten on the next level load;
    without Foundry Console the game's own)."""
    from .. import missions
    base, stages = _map_cue_pairs(data), _map_cue_stages(data)
    texts = {k.lower(): v for k, v in game_strings(data).items()} if stages else {}
    for m in sorted(set(base) | set(stages)):
        where, pairs = base.get(m) or (f"maps/{m}.json", [])
        later = stages.get(m, [])
        master = data.find_added(name_hash(m), SCRIPT)
        if master is None:
            raise ValueError(f"{where}: no master script for its \"voices\"")
        old = script.decode(master)
        text = old.source
        at = text.find("function ScriptInit()")
        if at < 0:
            raise ValueError(f"{where}: its master script has no ScriptInit for \"voices\"")
        at = text.index("\n", at) + 1
        nl = "\r\n" if "\r\n" in text else "\n"
        first = "foundry_Milestones()" + nl          # counted before the voices that wait for one
        if text.startswith(first, at):
            at += len(first)
        calls = []

        def swap(some):
            for i in range(0, len(some), CUES_PER_CALL):
                chunk = " ".join(f"{name_hash(a):08x}:{name_hash(b):08x}" for a, b in some[i:i + CUES_PER_CALL])
                calls.append(f"Foundry_MapCues({missions._lua(chunk)}){nl}")

        swap(pairs)
        shown = {a.lower(): b for a, b in pairs}
        for c, some in later:                    # 0.623: over the ones before, as the map loads
            calls.append(f"if Utility_ReadNumberFromScribbleMemory('foundry_done_{c}') then{nl}")
            swap(some)
            calls.append(f"end{nl}")
            result.changes.append(f"{where}: {len(some)} more of its own cues after {c}")
            wrong = [a for a, b in some if texts.get(f"vo.{b}".lower())
                     and texts[f"vo.{b}".lower()] != texts.get(f"vo.{shown.get(a.lower(), a)}".lower())]
            if wrong:
                result.warnings.append(f"{where}: \"voices_after\" {c}: {len(wrong)} cue(s) with a subtitle of their own "
                                       f"({', '.join(wrong[:3])}): the one of the voice before it still shows")
        # 0.546: the cues' names, for the plugin's log ("aso.541336aso played as
        # aso.gz541336aso"); a plugin without Foundry_MapCueNames logs hashes
        names = {}
        for a, b in pairs + [p for _, some in later for p in some]:
            names.setdefault(name_hash(a), a)
            names.setdefault(name_hash(b), b)
        rows = [f"{h:08x}={n}" for h, n in sorted(names.items())]
        for i in range(0, len(rows), CUES_PER_CALL):
            calls.append(f"if Foundry_MapCueNames then Foundry_MapCueNames({missions._lua(' '.join(rows[i:i + CUES_PER_CALL]))}) end{nl}")
        call = f"if Foundry_MapCues then{nl}" + "".join(calls) + f"end{nl}"
        data.replace_added(name_hash(m), SCRIPT, script.encode(script.with_source(old, text[:at] + call + text[at:])))
        banks = sorted({a.partition(".")[0].lower() for a, _ in pairs})
        result.changes.append(f"{where}: {len(pairs)} of the game's cues play the map's own there "
                              f"({', '.join(banks)}), with Foundry Console")


def _write_cue_levels(data, result):
    """0.540: after every step, before the scripts are checked: the mod's new
    voice lines levelled to retail radio (sounds.prepare), and their volumes
    in the global script (tFoundryCueVol), so the voice log says what volume
    each line played at."""
    from .. import sounds
    if getattr(data, "sound_library", None) is None:
        return
    project, data.project = data.project, "Foundry"
    try:
        sounds.prepare(data, result)
        levels = sounds.levels_lua(data)
        text = levels + sounds.streams_lua(data)     # 0.559: and each new voice cue's stream
        if not text:
            return
        hit = [(a, r) for a, r in data.records(SCRIPT) if r.key == name_hash("global")]
        if not hit:
            result.warnings.append("levelled voice lines: no global script, so the voice log won't say their volume")
            return
        for a, r in hit:
            old = script.decode(data.current(a, r))
            nl = "\r\n" if "\r\n" in old.source else "\n"
            data.set(a, r, script.encode(script.with_source(old, text.replace("\n", nl) + old.source)))
        if levels:
            result.changes.append(f"global script: the volumes of {len(data.sound_level)} levelled voice "
                                  "line(s) for the voice log (tFoundryCueVol)")
        if text != levels:
            result.changes.append("global script: each new voice cue's stream (vo or vo2) for the voice log "
                                  "(tFoundryCueStream)")
    finally:
        data.project = project


def _write_map_templates(data, result):
    """After every step: a new map with "template_overrides" has its master
    script's ScriptInit tell Foundry Console which templates spawn with which
    one's properties while it's loaded (Foundry_MapTemplate; forgotten on the next level load;
    without Foundry Console the game's spawn)."""
    from .. import missions
    for m, swaps in sorted(getattr(data, "map_template_swaps", {}).items()):
        master = data.find_added(name_hash(m), SCRIPT)
        if master is None:
            raise ValueError(f"maps/{m}.json: no master script for its \"template_overrides\"")
        old = script.decode(master)
        text = old.source
        at = text.find("function ScriptInit()")
        if at < 0:
            raise ValueError(f"maps/{m}.json: its master script has no ScriptInit for \"template_overrides\"")
        at = text.index("\n", at) + 1
        nl = "\r\n" if "\r\n" in text else "\n"
        call = (f"if Foundry_MapTemplate then{nl}"
                + "".join(f"Foundry_MapTemplate({missions._lua(t)}, {missions._lua(to)}){nl}" for t, to in swaps)
                + f"end{nl}")
        data.replace_added(name_hash(m), SCRIPT, script.encode(script.with_source(old, text[:at] + call + text[at:])))
        result.changes.append(f"maps/{m}.json: {len(swaps)} game templates spawn with the map's own properties there "
                              f"({', '.join(f'{t} as {to}' for t, to in swaps)}), in place with Foundry Console")
    for attr, key, command, what, *args in (
            ("map_no_fines", "collateral_fines", "Foundry_MapFines", "no fine for deaths the player causes there"),
            # 0.443: "allied_fines": false, no fine for killing the Allies
            ("map_no_allied_fines", "allied_fines", "Foundry_MapAlliedFines", "no fine for killing the Allies there"),
            # 0.474: "player": {"airstrike_reaction": false}
            ("map_no_strike_duck", "player", "Foundry_MapAirstrikeReaction",
             "the player doesn't duck or slow down near airstrikes there"),
            # 0.486: "ai": {"airstrike_reaction": false}: no human ducks there
            ("map_no_ai_strike_duck", "ai", "Foundry_MapAirstrikeReaction",
             "no one ducks for airstrikes there (the player and every AI)", "TRUE")):
        for m in sorted(getattr(data, attr, ())):
            master = data.find_added(name_hash(m), SCRIPT)
            if master is None:
                raise ValueError(f"maps/{m}.json: no master script for its \"{key}\"")
            old = script.decode(master)
            text = old.source
            at = text.find("function ScriptInit()")
            if at < 0:
                raise ValueError(f"maps/{m}.json: its master script has no ScriptInit for \"{key}\"")
            at = text.index("\n", at) + 1
            nl = "\r\n" if "\r\n" in text else "\n"
            call = f"if {command} then{nl}{command}({', '.join(['FALSE'] + args)}){nl}end{nl}"
            data.replace_added(name_hash(m), SCRIPT, script.encode(script.with_source(old, text[:at] + call + text[at:])))
            result.changes.append(f"maps/{m}.json: {what}, with Foundry Console")
    # 0.483: "civilian_deaths" (Foundry_MapCivilianMood)
    for m, scales in sorted(getattr(data, "map_civilian_mood", {}).items()):
        master = data.find_added(name_hash(m), SCRIPT)
        if master is None:
            raise ValueError(f"maps/{m}.json: no master script for its \"civilian_deaths\"")
        old = script.decode(master)
        text = old.source
        at = text.find("function ScriptInit()")
        if at < 0:
            raise ValueError(f"maps/{m}.json: its master script has no ScriptInit for \"civilian_deaths\"")
        at = text.index("\n", at) + 1
        nl = "\r\n" if "\r\n" in text else "\n"
        call = (f"if Foundry_MapCivilianMood then{nl}Foundry_MapCivilianMood({', '.join(f'{s:g}' for s in scales)}){nl}"
                f"end{nl}")
        data.replace_added(name_hash(m), SCRIPT, script.encode(script.with_source(old, text[:at] + call + text[at:])))
        result.changes.append(f"maps/{m}.json: a civilian killed changes the moods of allies, sk, mafia, china "
                              f"x{', x'.join(f'{s:g}' for s in scales)}, with Foundry Console")
    # 0.500: "fog" (Foundry_MapFog)
    for m, fog in sorted(getattr(data, "map_fog", {}).items()):
        master = data.find_added(name_hash(m), SCRIPT)
        if master is None:
            raise ValueError(f"maps/{m}.json: no master script for its \"fog\"")
        old = script.decode(master)
        text = old.source
        at = text.find("function ScriptInit()")
        if at < 0:
            raise ValueError(f"maps/{m}.json: its master script has no ScriptInit for \"fog\"")
        at = text.index("\n", at) + 1
        nl = "\r\n" if "\r\n" in text else "\n"
        args = ", ".join(f"{v:g}" for v in fog) if fog else "FALSE"
        call = f"if Foundry_MapFog then{nl}Foundry_MapFog({args}){nl}end{nl}"
        data.replace_added(name_hash(m), SCRIPT, script.encode(script.with_source(old, text[:at] + call + text[at:])))
        result.changes.append(f"maps/{m}.json: " + (f"fog {fog[0]} {fog[1]} {fog[2]}, clear to {fog[3]:g}, full at "
                                                    f"{fog[4]:g}" if fog else "no fog in sight")
                              + " (the game's 48 56 64, 200 to 400), with Foundry Console")
    for m, (ms, bodies, asleep, civs) in sorted(getattr(data, "map_ai", {}).items()):
        master = data.find_added(name_hash(m), SCRIPT)
        if master is None:
            raise ValueError(f"maps/{m}.json: no master script for its \"ai\"")
        old = script.decode(master)
        text = old.source
        at = text.find("function ScriptInit()")
        if at < 0:
            raise ValueError(f"maps/{m}.json: its master script has no ScriptInit for \"ai\"")
        at = text.index("\n", at) + 1
        nl = "\r\n" if "\r\n" in text else "\n"
        more = f", {asleep}, {'TRUE' if civs else 'FALSE'}" if asleep or civs else ""
        call = f"if Foundry_MapAi then{nl}Foundry_MapAi({ms:g}, {bodies}{more}){nl}end{nl}"
        data.replace_added(name_hash(m), SCRIPT, script.encode(script.with_source(old, text[:at] + call + text[at:])))
        what = []
        if ms:
            what.append(f"AIs get {ms:g} ms a frame (the game's 5)")
        if bodies:
            what.append(f"{bodies} dead stay, on screen or off (the game's 10), and {asleep or 400} asleep far off"
                        + (", civilians' the last to go" if civs else ""))
        result.changes.append(f"maps/{m}.json: {', '.join(what)}, with Foundry Console")
    for m, url in sorted(getattr(data, "map_shop_url", {}).items()):
        master = data.find_added(name_hash(m), SCRIPT)
        if master is None:
            raise ValueError(f"maps/{m}.json: no master script for its \"shop_url\"")
        old = script.decode(master)
        text = old.source
        at = text.find("function ScriptInit()")
        if at < 0:
            raise ValueError(f"maps/{m}.json: its master script has no ScriptInit for \"shop_url\"")
        at = text.index("\n", at) + 1
        nl = "\r\n" if "\r\n" in text else "\n"
        call = f"if Foundry_ShopUrl then{nl}Foundry_ShopUrl({missions._lua(url)}){nl}end{nl}"
        data.replace_added(name_hash(m), SCRIPT, script.encode(script.with_source(old, text[:at] + call + text[at:])))
        result.changes.append(f"maps/{m}.json: the PDA shop's address bar reads {url} there, with Foundry Console")
    wheels = sorted(getattr(data, "centre_wheels", ()))
    for m in sorted(getattr(data, "new_maps", ())) if wheels else ():
        master = data.find_added(name_hash(m), SCRIPT)
        if master is None:
            continue
        old = script.decode(master)
        text = old.source
        at = text.find("function ScriptInit()")
        if at < 0:
            continue
        at = text.index("\n", at) + 1
        nl = "\r\n" if "\r\n" in text else "\n"
        names = ", ".join(missions._lua(w) for w in wheels)
        call = f"if Foundry_CentreWheels then{nl}Foundry_CentreWheels({names}){nl}end{nl}"
        data.replace_added(name_hash(m), SCRIPT, script.encode(script.with_source(old, text[:at] + call + text[at:])))
        result.changes.append(f"maps/{m}.json: vehicles with wheel model {', '.join(wheels)} draw their wheels on the "
                              f"centre line, with Foundry Console")
    for m in sorted(getattr(data, "map_any_captive", ())):
        master = data.find_added(name_hash(m), SCRIPT)
        if master is None:
            raise ValueError(f"maps/{m}.json: no master script for its \"any_captive\"")
        old = script.decode(master)
        text = old.source
        at = text.find("function ScriptInit()")
        if at < 0:
            raise ValueError(f"maps/{m}.json: its master script has no ScriptInit for \"any_captive\"")
        at = text.index("\n", at) + 1
        nl = "\r\n" if "\r\n" in text else "\n"
        call = f"if Foundry_MapCaptives then{nl}Foundry_MapCaptives(TRUE){nl}end{nl}"
        data.replace_added(name_hash(m), SCRIPT, script.encode(script.with_source(old, text[:at] + call + text[at:])))
        result.changes.append(f"maps/{m}.json: any subdued human counts as a captive there, with Foundry Console")

def _write_shops(data, result):
    """After every step: new maps' stores ("shop", shop.py) in the PDA
    shop's catalogue (DATAxbox/DATAPOD/itemshop.ini, loose: the game's items
    then the maps'), their texts, their pictures in the datapod load list and
    their icons in the hud list."""
    from .. import shop
    LIST = name_hash("list")
    icons = sorted(getattr(data, "map_hud_icons", ()) or ())
    if icons:
        # new maps' copies' own HUD icons (HudTextureName), the mod's textures
        # among them, load with the HUD as the game's (the hud load list)
        mod_tex = {k for k, kind, _ in data.added() if kind == texture.TEXTURE}
        mine = [n for n in icons if name_hash(n) in mod_tex]
        for a, r in data.records(LIST):
            if r.key == name_hash("hud") and mine:
                new = shop.add_textures_to_list(data.current(a, r).decode("latin-1"), mine)
                if new is not None:
                    data.set(a, r, new.encode("latin-1"))
                    result.changes.append(f"HUD icons of the maps' own templates load with the HUD: {', '.join(mine)}")
                break
        game_tex = {r.key for _, r in data.records(texture.TEXTURE)}
        for n in icons:
            if name_hash(n) not in mod_tex and name_hash(n) not in game_tex:
                result.warnings.append(f"maps' \"templates\": HudTextureName {n!r} is no texture (add textures/{n}.png)")
    shops = getattr(data, "map_shops", None)
    if not shops:
        return
    every = [it for m in sorted(shops) for it in shops[m]]
    game = (data.dir / "DATAPOD" / "itemshop.ini").read_bytes().decode("latin-1")
    data.files[shop.CATALOGUE] = shop.catalogue_text(game, every).encode("latin-1")
    _set_strings(data, shop.strings(every))
    have = {r.key for _, r in data.records(texture.TEXTURE)} |         {k for k, kind, _ in data.added() if kind == texture.TEXTURE}
    for list_name, field in (("datapod", "picture"), ("hud", "icon")):
        names = [it[field] for it in every if it.get(field)]
        for n in names:
            if name_hash(n) not in have:
                result.warnings.append(f"\"shop\": no texture named {n!r} (the {field} of an item; add "
                                       f"textures/{n}.png): it draws nothing")
        key = name_hash(list_name)
        for a, r in data.records(LIST):
            if r.key == key:
                new = shop.add_textures_to_list(data.current(a, r).decode("latin-1"), names)
                if new is not None:
                    data.set(a, r, new.encode("latin-1"))
                break
        else:
            result.warnings.append(f"\"shop\": the game's {list_name} load list wasn't found")
    for m in sorted(shops):
        result.changes.append(f"maps/{m}.json: its store sells {len(shops[m])} items there (the game's shop "
                              f"items hidden there, with Foundry Console): "
                              + ", ".join(f"{it['id']} ${it['price']:,}" for it in shops[m]))

def _set_strings(data, edits):
    """Set text strings (key -> text) in english.dsk; new keys go into the
    registry record holding the key with the longest shared prefix.
    Returns (changed, added)."""
    regs = [(name, rec, registry.Registry(data.current(name, rec)))
            for name, rec in data.records(REGISTRY, ("english.dsk",))]
    if not regs:
        raise ValueError("no text archive (english.dsk) found")
    owner = {}
    for i, (_, _, reg) in enumerate(regs):
        for key in reg.strings():
            owner.setdefault(key, i)
    plans = {i: {} for i in range(len(regs))}
    for key, text in edits.items():
        if key in owner:
            plans[owner[key]][key] = text
            continue
        # New key: put it with the existing key sharing the longest prefix.
        best, best_len = 0, -1
        parts = key.split(".")
        for existing, i in owner.items():
            n = 0
            for a, b in zip(parts, existing.split(".")):
                if a.lower() != b.lower():
                    break
                n += 1
            if n > best_len:
                best, best_len = i, n
        plans[best][key] = text
    changed = added = 0
    for i, (name, rec, reg) in enumerate(regs):
        if plans[i]:
            c, a = reg.apply(plans[i])
            changed, added = changed + c, added + a
            data.set(name, rec, reg.to_bytes())
    return changed, added


# names from the build's other parts (imported last: the parts use each other)
from ._base import (REGISTRY, SCRIPT)  # noqa: E402
from .game import (game_strings)  # noqa: E402
