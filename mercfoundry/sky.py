"""Sky and weather: a map's atmosphere presets and base sky settings.

They live in the map's loose level config files (DATAxbox), not in the
archives. levels.ini names each level's ConfigFile (SW\\SW.ini); next to
it, an Xbox-only file (SW\\SW_XBOX.ini) holds most of the named presets:

    [atmosphere]
    Name        summer1
    SunlightRGB 158 167 175
    FogRGBA     53 56 48 32
    SkyTexture  sky_chemicalplant
    RainChance  0.3
    ...

A preset comes on inside a lineregion boundary named after it with property
type=atmosphere (weather zones), or when a script forces it
(Mission_EnableAtmosphere(name, true), as the prison and the C-17 do). The
config file's top block holds the base sky (SunAngle, FogRGBA, SkyTexture,
Rain, ...) and how water looks (the Wtr* keys).

blank's config (and so every new map's) has season sections, [Winter],
[Fall] and [Summer], each with its own sky colours and SkyTexture: "seasons"
sets their keys ("all" for every one).

A mod changes them with sky/<map>.json:

    {"base": {"FogRGBA": "120 120 120 32"},
     "presets": {"summer1": {"RainChance": "1.0"},
                 "mystorm": {"copy": "summer1", "RainChance": "1", "FogRGBA": "40 40 48 96"}}}

Values are the ini's own text (numbers separated by spaces). A preset that
isn't the map's is new: "copy" names the one it starts from, and it goes
at the end of the file that holds the presets.
"""
import re

from . import terrain_surfaces

KEY = re.compile(r"[A-Za-z][A-Za-z0-9_]*$")
NAME = re.compile(r"[A-Za-z0-9_\-]+$")

# How water looks on the map, also in the config's top block (every retail
# level config has them; the same values on SW, NW and blank): the surface's
# specular colour and strength, its colour at the shore and over deep water,
# the alpha range (min, max: shallow water is clearer), and the scrolling
# ripple and specular-speckle layers.
WATER_KEYS = ("WtrMainSpecRGBA", "WtrMainBorderAmbRGB", "WtrMainDeepMinAmbRGB", "WtrMainDeepMaxAmbRGB",
              "WtrMainAmbMinMaxA", "WtrMainAAnimSpeed", "WtrMainScrollSpeeds", "WtrMainCoordShift",
              "WtrSpeclesSpecRGBA", "WtrSpeclesAmbRGBA", "WtrSpeclesScrollSpeed", "WtrLightAzimAndElevParts",
              "WtrSpeclesBlendSpeed", "WtrSpeclesCoordShift")

# The keys a preset has (the editor's fields, in the files' own order), and
# the base sky keys in the config file's top block.
PRESET_KEYS = ("Fadetime", "SunlightRGB", "AmbientRGB", "HorizonRGB", "SkyRGB", "ZenithRGB", "SunRGB", "SunSize",
               "SunFlareSize", "SunRaySize", "SunDiscSize", "SnowChance", "RainChance", "LeafParticlesPerSecond",
               "AshParticlesPerSecond", "FogRGBA", "SkyTexture", "SkyRotationsPerMinute", "GlowRadius", "GlowDarken",
               "GlowAdd", "ProcessRGBA", "TerrCloudsTexture", "TerrCloudsScale", "TerrCloudsSpeed", "TerrCloudsRGBA",
               "FlatSkyRGB", "NormMapSpecRGB", "NormMapBackSpecRGB")
BASE_KEYS = ("SunAngle", "SunRGB", "AmbientRGB", "NormalSkyRGB", "NormalSunRGB", "NormalSunSize", "DarkSkyRGB",
             "DarkSunRGB", "DarkSunSize", "FogRGBA", "SkyTexture", "Rain", "FogFunction", "Atmospherefade") + WATER_KEYS


def level_files(levels_ini, map_name, exists):
    """[config, xbox config] for a map ("SW/SW.ini", "SW/SW_XBOX.ini"), the
    second only if it's there. exists(rel) says whether a DATAxbox-relative
    path is (matching case as the Xbox does)."""
    config = terrain_surfaces.level_config(levels_ini, map_name)
    if not config:
        return []
    config = config.replace("\\", "/")
    out = [config]
    stem, dot, ext = config.rpartition(".")
    for cand in (f"{stem}_XBOX.{ext}", f"{stem}_xbox.{ext}"):
        hit = exists(cand)
        if hit:
            out.append(hit)
            break
    return out


def find(data_dir, rel):
    """A DATAxbox-relative path as it is on disk (matching case as the Xbox
    does), or None."""
    p = data_dir
    for part in rel.split("/"):
        hit = next((c for c in p.iterdir() if c.name.lower() == part.lower()), None) if p.is_dir() else None
        if hit is None:
            return None
        p = hit
    return p.relative_to(data_dir).as_posix()


def level_texts(data_dir, map_name, files=None):
    """{"DATAxbox/SW/SW.ini": text, "DATAxbox/SW/SW_XBOX.ini": text}: a
    map's level config files (files: loose files a build has already
    changed, by that path), or {} if the map isn't a level."""
    from pathlib import Path
    data_dir = Path(data_dir)
    files = files or {}
    levels = data_dir / "levels.ini"
    if "DATAxbox/levels.ini" in files:
        levels_text = files["DATAxbox/levels.ini"].decode("latin-1")
    elif levels.exists():
        levels_text = levels.read_text(encoding="latin-1")
    else:
        return {}
    added = {p[len("DATAxbox/"):].lower(): p[len("DATAxbox/"):] for p in files}

    def where(rel):            # a file a build added (a new map's config), or on disk
        return added.get(rel.lower()) or find(data_dir, rel)
    out = {}
    for rel in level_files(levels_text, map_name, where):
        rel = where(rel)
        if not rel:
            continue
        path = "DATAxbox/" + rel
        out[path] = files[path].decode("latin-1") if path in files else (data_dir / rel).read_bytes().decode("latin-1")
    return out


def _lines(text):
    return text.splitlines()


def parse(text):
    """The presets in a level config's text: [{"name", "start", "end",
    "keys": [(key, value), ...]}] (start/end: line indexes of the section,
    end exclusive)."""
    lines = _lines(text)
    out, cur = [], None
    for i, line in enumerate(lines + ["[end]"]):
        s = line.strip()
        if s.startswith("["):
            if cur:
                cur["end"] = i
                out.append(cur)
            cur = {"name": None, "start": i, "keys": []} if s.lower() == "[atmosphere]" else None
            continue
        if cur is None or not s or s.startswith(";") or s.startswith("//"):
            continue
        parts = s.split(None, 1)
        key, value = parts[0], (parts[1].strip() if len(parts) > 1 else "")
        if key.lower() == "name":
            cur["name"] = value
        else:
            cur["keys"].append((key, value))
    return [p for p in out if p["name"]]


def base(text):
    """The base sky keys in a config's top block (before its first section): {key: value}."""
    out = {}
    for line in _lines(text):
        s = line.strip()
        if s.startswith("["):
            break
        parts = s.split(None, 1)
        if len(parts) == 2 and parts[0].lower() in {k.lower() for k in BASE_KEYS}:
            out[parts[0]] = parts[1].strip()
    return out


def _check(where, key, value):
    if not KEY.match(key):
        raise ValueError(f"{where}: {key!r} isn't a setting name")
    if not isinstance(value, (str, int, float)) or "\n" in str(value) or "[" in str(value):
        raise ValueError(f"{where}: {key} is one line of numbers or a name, not {value!r}")


def _set_keys(lines, start, end, changes, where):
    """Set keys in lines[start:end] (replacing the first line of each, adding
    the rest at the end of the block). Returns the new lines."""
    block = lines[start:end]
    # trailing blank lines stay after the block
    tail = 0
    while tail < len(block) and not block[len(block) - 1 - tail].strip():
        tail += 1
    body, blank = block[:len(block) - tail], block[len(block) - tail:]
    for key, value in changes.items():
        # a list: a setting that repeats (ProcessRGBA: five colour grades), one line each
        values = [str(v).strip() for v in value] if isinstance(value, list) else [str(value).strip()]
        for v in values:
            _check(where, key, v)
        at = [j for j, line in enumerate(body)
              if line.strip().split(None, 1)[:1] and line.strip().split(None, 1)[0].lower() == key.lower()]
        name = body[at[0]].strip().split(None, 1)[0] if at else key
        new = [f"{name}\t\t{v}" for v in values]
        if at:
            body = body[:at[0]] + new + [l for j, l in enumerate(body[at[0]:], at[0]) if j not in at]
        else:
            body += new
    return lines[:start] + body + blank + lines[end:]


def apply_base(text, changes):
    """The config text with base sky keys set (in its top block)."""
    nl = "\r\n" if "\r\n" in text else "\n"
    lines = _lines(text)
    first = next((i for i, l in enumerate(lines) if l.strip().startswith("[")), len(lines))
    for key in changes:
        if key.lower() not in {k.lower() for k in BASE_KEYS}:
            raise ValueError(f"base: {key!r} isn't a base sky setting ({', '.join(BASE_KEYS)})")
    lines = _set_keys(lines, 0, first, changes, "base")
    return nl.join(lines) + nl


def apply_presets(text, changes, where="presets"):
    """The text with the named presets' keys set ({name: {key: value}}), for
    presets this text has (case-insensitive names). Returns (text, the names done)."""
    nl = "\r\n" if "\r\n" in text else "\n"
    done = set()
    for name, keys in changes.items():
        found = [p for p in parse(nl.join(_lines(text))) if p["name"].lower() == name.lower()]
        if not found:
            continue
        p = found[0]
        lines = _set_keys(_lines(text), p["start"] + 1, p["end"],
                          {k: v for k, v in keys.items() if k != "copy"}, f"{where} {name}")
        text = nl.join(lines) + nl
        done.add(name)
    return text, done


def add_preset(text, name, keys, where="presets"):
    """The text with a new preset at its end."""
    if not NAME.match(name):
        raise ValueError(f"{where}: a preset name is letters, digits, _ and -, not {name!r}")
    nl = "\r\n" if "\r\n" in text else "\n"
    block = ["", "[atmosphere]", "", f"Name\t\t{name}"]
    for key, value in keys:
        _check(f"{where} {name}", key, value)
        block.append(f"{key}\t\t{str(value).strip()}")
    return text.rstrip("\r\n") + nl + nl.join(block) + nl


def presets_of(texts):
    """{name lower: {"name", "file", "keys": [(key, value)]}} from {file: text}."""
    out = {}
    for f, text in texts.items():
        for p in parse(text):
            out.setdefault(p["name"].lower(), {"name": p["name"], "file": f, "keys": p["keys"]})
    return out


SEASONS = ("Winter", "Fall", "Summer")


def seasons(text):
    """The config's season sections ([Winter], [Fall], [Summer]: blank's and so
    every new map's, each with its own sky colours and SkyTexture), as
    {name: {key: value}}."""
    out, cur = {}, None
    for line in _lines(text):
        s_ = line.strip()
        if s_.startswith("["):
            name = s_.strip("[]").strip()
            cur = next((n for n in SEASONS if n.lower() == name.lower()), None)
            if cur:
                out[cur] = {}
            continue
        parts = s_.split(None, 1)
        if cur and len(parts) == 2:
            out[cur].setdefault(parts[0], parts[1].strip())
    return out


def apply_seasons(text, changes, where="seasons"):
    """The config text with season sections' keys set ({"Summer": {key: value}};
    "all" sets every season the config has)."""
    nl = "\r\n" if "\r\n" in text else "\n"
    have = seasons(text)
    todo = {}
    for name, keys in changes.items():
        if not isinstance(keys, dict):
            raise ValueError(f"{where}: {name!r} is an object of settings")
        names = list(have) if name.lower() == "all" else [n for n in have if n.lower() == name.lower()]
        if not names:
            raise ValueError(f"{where}: the map's config has no [{name}] section (it has {', '.join(have) or 'none'})")
        for n in names:
            todo.setdefault(n, {}).update(keys)
    lines = _lines(text)
    for name, keys in todo.items():
        start = next(i for i, l in enumerate(lines) if l.strip().strip("[]").strip().lower() == name.lower()
                     and l.strip().startswith("["))
        end = next((i for i in range(start + 1, len(lines)) if lines[i].strip().startswith("[")), len(lines))
        lines = _set_keys(lines, start + 1, end, keys, f"{where} {name}")
    return nl.join(lines) + nl


def _number(value, low, high, where, what):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
        raise ValueError(f"{where}: {what} is a number from {low:g} to {high:g}, not {value!r}")
    return float(value)


def _cycle_fog(fog, where):
    if not isinstance(fog, dict) or set(fog) != {"colour", "start", "end"} or not (
            isinstance(fog["colour"], list) and len(fog["colour"]) == 3):
        raise ValueError(f"{where}: \"fog\" is {{\"colour\": [r, g, b], \"start\": metres, \"end\": metres}}")
    out = [_number(v, 0, 255, where, "a fog colour") for v in fog["colour"]]
    out += [_number(fog[k], 0, 100000, where, f"fog \"{k}\"") for k in ("start", "end")]
    if out[4] <= out[3]:
        raise ValueError(f"{where}: fog \"end\" (full fog) is beyond \"start\" (clear up to it)")
    return out


HOUR_KEYS = ("preset", "fade", "night", "people", "vehicles", "fog", "sun")
DECLINE_KEYS = ("light_day", "light_night", "grey", "people", "vehicles", "fog")


def cycle(doc, where="sky"):
    """A sky/<map>.json's "cycle" and "decline" (0.621), checked:
    {"minutes", "start", "hours": [{"at", "preset", ...}] by time, "decline"},
    or None without a "cycle".

        "cycle": {"day_minutes": 48, "start": 9,
                  "hours": {"5": "dawn", "19.5": {"preset": "night", "night": 1, "people": 0.2}}},
        "decline": {"light_day": 0.75, "grey": 0.5}

    An hour's change starts then and takes "fade" hours (1), and has to be
    over before the next one's."""
    if doc.get("cycle") is None:
        for k in ("decline", "glow"):
            if doc.get(k) is not None:
                raise ValueError(f"{where}: \"{k}\" goes with a \"cycle\"")
        return None
    c = doc["cycle"]
    if not isinstance(c, dict) or set(c) - {"day_minutes", "start", "hours"} or not isinstance(c.get("hours"), dict):
        raise ValueError(f"{where}: \"cycle\" is {{\"day_minutes\": 48, \"start\": 9, \"hours\": {{\"5\": \"a preset\"}}}}")
    hours = []
    for at, entry in c["hours"].items():
        w = f"{where}: cycle hour {at!r}"
        try:
            hour = float(at)
        except ValueError:
            hour = -1.0
        if not 0 <= hour < 24:
            raise ValueError(f"{w}: an hour is from 0 to under 24 (\"19.5\" is half past seven in the evening)")
        entry = {"preset": entry} if isinstance(entry, str) else entry
        if not isinstance(entry, dict) or set(entry) - set(HOUR_KEYS) or not isinstance(entry.get("preset"), str) \
                or not NAME.match(entry["preset"]) or len(entry["preset"]) > 60:
            raise ValueError(f"{w}: a preset's name, or {{\"preset\": its name}} with any of {', '.join(HOUR_KEYS[1:])}")
        h = {"at": hour, "preset": entry["preset"], "fade": _number(entry.get("fade", 1), 0, 24, w, "\"fade\""),
             "night": _number(entry.get("night", 0), 0, 1, w, "\"night\""),
             "people": _number(entry.get("people", 1), 0, 2, w, "\"people\""),
             "vehicles": _number(entry.get("vehicles", 1), 0, 2, w, "\"vehicles\""),
             "fog": _cycle_fog(entry["fog"], w) if "fog" in entry else None, "sun": None}
        if "sun" in entry:
            sun = entry["sun"]
            if not isinstance(sun, dict) or set(sun) != {"bearing", "height"}:
                raise ValueError(f"{w}: \"sun\" is {{\"bearing\": degrees, \"height\": degrees above the horizon}}")
            h["sun"] = [_number(sun["bearing"], 0, 360, w, "the sun's \"bearing\""),
                        _number(sun["height"], 1, 90, w, "the sun's \"height\"")]
        hours.append(h)
    hours.sort(key=lambda h: h["at"])
    if not 2 <= len(hours) <= 16 or len({h["at"] for h in hours}) != len(hours):
        raise ValueError(f"{where}: a cycle has 2 to 16 hours, each once")
    for h, after in zip(hours, hours[1:] + hours[:1]):
        gap = (after["at"] - h["at"]) % 24
        if h["fade"] > gap:
            raise ValueError(f"{where}: cycle hour {h['at']:g}: its change takes {h['fade']:g} hours, but the next hour's "
                             f"starts {gap:g} after it")
    if len({h["sun"] is None for h in hours}) != 1:
        raise ValueError(f"{where}: every hour of a cycle has a \"sun\", or none does (the map's stays)")
    d = doc.get("decline")
    if d is not None and (not isinstance(d, dict) or set(d) - set(DECLINE_KEYS)):
        raise ValueError(f"{where}: \"decline\" has any of {', '.join(DECLINE_KEYS)}")
    d = d or {}
    w = f"{where}: decline"
    decline = {k: _number(d.get(k, 0 if k == "grey" else 1), 0, top, w, f'"{k}"')
               for k, top in (("light_day", 2), ("light_night", 2), ("grey", 1), ("people", 2), ("vehicles", 2))}
    decline["fog"] = _cycle_fog(d["fog"], w) if "fog" in d else None
    glow = doc.get("glow") or {}
    if isinstance(glow, list) and all(isinstance(g, str) for g in glow):
        glow = {g: 1 for g in glow}
    if not isinstance(glow, dict) or len(glow) > 64 or not all(NAME.match(g) and len(g) <= 60 for g in glow):
        raise ValueError(f"{where}: \"glow\" is a list of texture names (64 at most), or {{name: strength}}")
    glow = {g: _number(v, 0, 2, f"{where}: glow {g}", "the strength") for g, v in glow.items()}
    return {"glow": glow, "minutes": _number(c.get("day_minutes", 48), 1, 1440, where, "\"day_minutes\""),
            "start": _number(c.get("start", 9), 0, 23.999, where, "\"start\""), "hours": hours, "decline": decline}


def cycle_text(c):
    """A checked cycle as Foundry_SkyCycle's text (plugins/foundry-console/sky_cycle.h sky_parse)."""
    def fog(f):
        return "1 " + " ".join(f"{v:g}" for v in f) if f else "0 0 0 0 0 0"
    out = [f"m {c['minutes']:g}", f"s {c['start']:g}"]
    for h in c["hours"]:
        sun = f"1 {h['sun'][0]:g} {h['sun'][1]:g}" if h["sun"] else "0 0 0"
        out.append(f"h {h['at']:g} {h['fade']:g} {h['preset']} {h['night']:g} {h['people']:g} {h['vehicles']:g} "
                   f"{fog(h['fog'])} {sun}")
    d = c["decline"]
    out.append(f"d {d['light_day']:g} {d['light_night']:g} {d['grey']:g} {d['people']:g} {d['vehicles']:g} {fog(d['fog'])}")
    out += [f"g {name} {v:g}" for name, v in c["glow"].items()]
    text = ";".join(out)
    if len(text) > 8000:
        raise ValueError("a cycle's hours and glowing textures are too long together (8,000 characters of names and numbers)")
    return text


def apply(texts, doc, where="sky"):
    """{file: text} with a sky/<map>.json applied: the base keys go in the
    first file (the config), preset changes where each preset is, and new
    presets (copied from "copy") at the end of the file holding the presets.
    Returns ({file: new text}, [changes])."""
    texts = dict(texts)
    files = list(texts)
    changes = []
    if doc.get("base"):
        texts[files[0]] = apply_base(texts[files[0]], doc["base"])
        changes.append(f"base sky: {', '.join(doc['base'])}")
    if doc.get("seasons"):
        texts[files[0]] = apply_seasons(texts[files[0]], doc["seasons"], f"{where}: seasons")
        changes.append("seasons: " + ", ".join(f"{n} ({', '.join(k)})" for n, k in doc["seasons"].items()))
    known = presets_of(texts)
    home = files[-1]                                  # the Xbox file, where retail keeps its presets
    for name, keys in (doc.get("presets") or {}).items():
        if not isinstance(keys, dict):
            raise ValueError(f"{where}: preset {name!r} is an object of settings")
        hit = known.get(name.lower())
        if hit:
            texts[hit["file"]], _ = apply_presets(texts[hit["file"]], {hit["name"]: keys}, where)
            changes.append(f"preset {hit['name']}: {', '.join(k for k in keys if k != 'copy')}")
            continue
        base_name = keys.get("copy")
        src = known.get(str(base_name or "").lower())
        if base_name and not src:
            raise ValueError(f"{where}: new preset {name!r} copies {base_name!r}, which the map hasn't")
        merged = list(src["keys"]) if src else []
        for key, value in keys.items():
            if key == "copy":
                continue
            values = value if isinstance(value, list) else [value]
            at = [j for j, (k, _) in enumerate(merged) if k.lower() == key.lower()]
            new = [(merged[at[0]][0] if at else key, v) for v in values]
            if at:
                merged = merged[:at[0]] + new + [kv for j, kv in enumerate(merged[at[0]:], at[0]) if j not in at]
            else:
                merged += new
        texts[home] = add_preset(texts[home], name, merged, where)
        changes.append(f"new preset {name}" + (f" (from {src['name']})" if src else ""))
        known = presets_of(texts)
    return texts, changes
