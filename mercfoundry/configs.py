"""The game's root config files, beside DATAxbox: xbox.ini, rs.ini,
vehicles.ini and msh2temp.ini.

A mod's config/<file>.json sets lines in one: {"<section>": {key: value}},
"" being the top block (before the first [section]). A value is the line's
text after the key; a list sets a key that repeats, one line each (it
replaces all of that key's lines in the section). The build writes the
whole file as a loose file, which the launcher puts in place of the game's.

Lines the game reads in xbox.ini's [Humans]: AnimUpdateLow, AnimUpdateMedium,
AnimUpdateHigh and AnimUpdateLender, how often a character's animations are
updated (read by 0x4C380 into 0x320678; AnimChannel_UpdateRate, 0x4E790,
picks the table by a playing clip's flags: High with 0x4000, Medium with
0x2000, else Low; Lender for a character lending its pose). Each line is
"<max distance> <update every N vblanks> <interpolation 0/1>"; a distance
below 0 is for characters outside the view; at most four distances, in
ascending order (the file's own comments). Retail's Medium table has a typo
(its 15 m line says AnimUpdateLow), so Medium has three distances.
"""

ROOT_CONFIGS = ("xbox.ini", "rs.ini", "vehicles.ini", "msh2temp.ini")
ANIM_UPDATE = ("AnimUpdateLow", "AnimUpdateMedium", "AnimUpdateHigh", "AnimUpdateLender")


def sections(text):
    """[(name, start, end)]: line ranges of the top block ("") and each [section]."""
    from .sky import _lines
    lines = _lines(text)
    heads = [i for i, l in enumerate(lines) if l.strip().startswith("[")]
    out = [("", 0, heads[0] if heads else len(lines))]
    for k, i in enumerate(heads):
        name = lines[i].strip().strip("[]").strip()
        out.append((name, i + 1, heads[k + 1] if k + 1 < len(heads) else len(lines)))
    return out


def _check_anim_update(key, value, where):
    rows = value if isinstance(value, list) else [value]
    dists = []
    for row in rows:
        parts = str(row).split()
        try:
            d, n, interp = float(parts[0]), int(parts[1]), int(parts[2])
        except (ValueError, IndexError):
            raise ValueError(f"{where}: each {key} line is \"<max distance> <every N vblanks> <interpolation 0/1>\", "
                             f"not {row!r}") from None
        if n < 1:
            raise ValueError(f"{where}: {key}: updating every {n} vblanks; the game needs 1 or more")
        if interp not in (0, 1):
            raise ValueError(f"{where}: {key}: interpolation is 0 or 1")
        if d >= 0:
            dists.append(d)
    if len(dists) > 4:
        raise ValueError(f"{where}: {key}: at most four distances (the game reads no more), not {len(dists)}")
    if dists != sorted(dists):
        raise ValueError(f"{where}: {key}: the distances go in ascending order")


def apply(text, doc, where="config"):
    """The config text with doc's lines set. Returns (text, [changes])."""
    from .sky import _lines, _set_keys
    if not isinstance(doc, dict):
        raise ValueError(f"{where}: an object of sections, each an object of settings")
    nl = "\r\n" if "\r\n" in text else "\n"
    changes = []
    for section, keys in doc.items():
        if not isinstance(keys, dict):
            raise ValueError(f"{where}: [{section}] is an object of settings")
        for key, value in keys.items():
            if key.lower() in {k.lower() for k in ANIM_UPDATE}:
                _check_anim_update(key, value, where)
        hit = next(((s, e) for name, s, e in sections(text) if name.lower() == str(section).lower()), None)
        if hit is None:
            have = ", ".join(f"[{n}]" for n, _, _ in sections(text) if n)
            raise ValueError(f"{where}: the file has no [{section}] section ({have or 'none'}; \"\" is the top block)")
        lines = _set_keys(_lines(text), hit[0], hit[1], keys, f"{where} [{section}]" if section else where)
        text = nl.join(lines) + nl
        changes.append((f"[{section}] " if section else "") + ", ".join(keys))
    return text, changes


# vehicles.ini's [ALL] "KeepVehicle <model>" lines (read once by 0x1798D0):
# the models whose collision the game keeps for the whole level. Each is loaded
# from locked.dsk with the map (0x17FDD0), and stays when its geometry is
# unloaded (0x179290 asked by 0x1F4CB0 and 0x1F5BD0). A vehicle built while its
# model has no collision loaded gets one box of the model's bounds (0x1319F0,
# 0x131D6C). The limits: the reader's line table holds 1,024 entries (0x2000
# bytes for 8 each, written unchecked by 0x1EF500), a section head, each line
# and an end mark; the names' hash table has 1,024 slots, and a search in a
# full one never ends.
KEEP = "KeepVehicle"
INI_ENTRIES = 1024
# The loaded models' collision (0x30E854) is one table for kept and streamed
# models, 1,024 in all; one more is dropped without a word (0x12D9C0) and what
# uses it gets the box. Retail's kept models take 588 of them.
SHAPE_SLOTS = 1024
KEPT_SHAPES_WARN = 700


def ini_entries(text):
    """How many entries the game's reader (0x1EF500) makes of an INI text."""
    heads = (line.strip()[:1] for line in text.splitlines())
    return 1 + sum(c == "[" or (c.isascii() and c.isalpha()) for c in heads)


def kept_vehicles(text):
    """The models vehicles.ini's [ALL] keeps, as written."""
    from .sky import _lines
    lines = _lines(text)
    rows = [l.split() for name, s, e in sections(text) if name.lower() == "all" for l in lines[s:e]]
    return [r[1] for r in rows if len(r) > 1 and r[0].lower() == KEEP.lower()]


def keep_vehicles(text, names, where="vehicles.ini"):
    """The text with a KeepVehicle line for each name [ALL] lacks (the lines
    there stay). Returns (text, [names added])."""
    from .sky import _lines
    hit = next(((s, e) for name, s, e in sections(text) if name.lower() == "all"), None)
    if hit is None:
        raise ValueError(f"{where}: the file has no [ALL] section, where the game reads its KeepVehicle lines")
    have = {n.lower() for n in kept_vehicles(text)}
    new = []
    for n in names:
        if n.lower() not in have:
            have.add(n.lower())
            new.append(n)
    if not new:
        return text, []
    nl = "\r\n" if "\r\n" in text else "\n"
    lines = _lines(text)
    at = hit[1]
    while at > hit[0] and not lines[at - 1].strip():
        at -= 1
    lines[at:at] = [f"{KEEP} {n}" for n in new]
    return nl.join(lines) + nl, new


def check_vehicles(text, where="vehicles.ini"):
    """Refuses a vehicles.ini the game's tables can't hold."""
    n = ini_entries(text)
    if n > INI_ENTRIES:
        raise ValueError(f"{where}: {len(kept_vehicles(text))} KeepVehicle lines make {n} entries; the game's reader has "
                         f"room for {INI_ENTRIES} and writes past it without a check. Lock fewer models "
                         f"({n - INI_ENTRIES} too many)")


def file_name(stem):
    """config/<stem>.json -> the root config file it changes (as the game spells it), or None."""
    return next((c for c in ROOT_CONFIGS if c.lower() == stem.lower()), None)


__all__ = ["ROOT_CONFIGS", "ANIM_UPDATE", "apply", "sections", "file_name", "keep_vehicles", "kept_vehicles", "check_vehicles",
           "ini_entries"]
