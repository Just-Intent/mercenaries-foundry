"""Sounds, effects and the game's own squads.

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


def _apply_sounds(data, folder, result):
    from .. import sounds
    sounds.apply(data, folder, result)

def _fx_pairs(body):
    parts = body.split(b"\0")
    return [(parts[i].decode("latin-1"), parts[i + 1].decode("latin-1")) for i in range(0, len(parts) - 1, 2)
            if parts[i]]

def _fx_body(pairs):
    return b"".join(k.encode("latin-1") + b"\0" + v.encode("latin-1") + b"\0" for k, v in pairs)

def _apply_effects(data, folder, result):
    """effects.json {"<entry>": {"<key>": value or null}}: values in the
    game's effects table (assets.dsk "effects": sound and effect sets such as
    a helicopter's littlebird_l, chatter events, impact effects). A string
    goes in the entry's STRG pairs, a number in its FLOT ones; null removes
    the key. E.g. {"littlebird_l": {"rotor": "vh_lbird.air_heli_engine"}}
    gives littlebird_set its high-detail engine at a distance too."""
    from .. import ucfb
    f = folder / "effects.json"
    if not f.exists():
        return
    doc = json.loads(f.read_text(encoding="utf-8"))
    hit = [(a, r) for a, r in data.records(name_hash("effects"), ("assets.dsk",)) if r.key == name_hash("effects")]
    if not hit:
        raise ValueError("effects.json: the game data has no effects table")
    a, r = hit[0]
    roots = ucfb.parse(data.current(a, r))
    entries = {}
    for c in roots[0].children:
        info = next((k for k in c.children if k.tag == b"INFO"), None)
        name = dict(_fx_pairs(info.data)).get("name") if info else None
        if name:
            entries[name.lower()] = c
    for entry, values in doc.items():
        if not isinstance(values, dict):
            raise ValueError(f"effects.json: {entry}: give an object of keys and values")
        c = entries.get(entry.lower())
        if values.get("copy") is not None:
            # a new entry: a copy of a game one under this name (a helicopter
            # sound set of a mod's own, for its templates' effectset)
            src = entries.get(str(values["copy"]).lower())
            if c is not None:
                raise ValueError(f"effects.json: the effects table already has an entry {entry!r}")
            if src is None:
                raise ValueError(f"effects.json: {entry}: no entry {values['copy']!r} to copy")
            if not re.fullmatch(r"[A-Za-z0-9_]+", entry):
                raise ValueError(f"effects.json: {entry!r}: name new entries with letters, digits and _")
            c = ucfb.Chunk(src.tag, src.data, [ucfb.Chunk(k.tag, k.data, []) for k in src.children])
            info = next(k for k in c.children if k.tag == b"INFO")
            info.data = _fx_body([(k, entry if k == "name" else v) for k, v in _fx_pairs(info.data)])
            roots[0].children.append(c)
            entries[entry.lower()] = c
            result.changes.append(f"effects {entry}: new, a copy of {values['copy']}")
            values = {k: v for k, v in values.items() if k != "copy"}
        if c is None:
            raise ValueError(f"effects.json: the effects table has no entry {entry!r}")
        for key, value in values.items():
            if any(ch.isspace() or ch == "\0" for ch in key) or key.lower() in ("name", "num_components"):
                raise ValueError(f"effects.json: {entry}: {key!r} can't be set")
            if value is not None and not isinstance(value, (str, int, float)):
                raise ValueError(f"effects.json: {entry}: {key}: a string, a number or null")
            want = None if value is None else (b"STRG" if isinstance(value, str) else b"FLOT")
            text = None if value is None else (value if isinstance(value, str) else f"{float(value):.6f}")
            placed = False
            for tag in (b"STRG", b"FLOT"):
                chunk = next((k for k in c.children if k.tag == tag), None)
                if chunk is None:
                    continue
                pairs = []
                for k, v in _fx_pairs(chunk.data):
                    if k.lower() != key.lower():
                        pairs.append((k, v))
                    elif tag == want:               # changed where it was
                        pairs.append((k, text))
                        placed = True
                chunk.data = _fx_body(pairs)
            if want and not placed:
                chunk = next((k for k in c.children if k.tag == want), None)
                if chunk is None:
                    chunk = ucfb.Chunk(want, b"", [])
                    c.children.append(chunk)
                chunk.data = _fx_body(_fx_pairs(chunk.data) + [(key, text)])
        result.changes.append(f"effects {entry}: " + ", ".join(f"{k} {v}" for k, v in values.items()))

    # always three levels (ucfb > fx3_ > INFO/FLOT/STRG): leaves by their data,
    # whatever parse guessed about them
    body = b"".join(ucfb.pack_chunk(e.tag, b"".join(ucfb.pack_chunk(k.tag, k.data) for k in e.children))
                    for e in roots[0].children)
    data.set(a, r, ucfb.pack_chunk(roots[0].tag, body))

def _apply_game_squads(data, folder, result):
    """encounters/*.json "game_squads": squad records added to the game's own
    encounters (after layout changes, which replace whole encounters); their
    members were built into the mod's layer with it."""
    from .. import aidata, encounters
    by_layer = {}
    for f in sorted((folder / "encounters").glob("*.json")) if (folder / "encounters").is_dir() else []:
        for sq in json.loads(f.read_text(encoding="utf-8")).get("game_squads", []):
            by_layer.setdefault(sq["layer"], []).append(sq)
    for layer, squads in by_layer.items():
        hit = [(a, r) for a, r in data.records(name_hash("encounter")) if r.key == name_hash(layer)]
        if not hit:
            raise ValueError(f"game_squads: no encounter record for layer {layer!r}")
        for a, r in hit:
            doc = aidata.to_json(data.current(a, r), "encounter")
            encounters.add_game_squads(doc, squads)
            data.set(a, r, aidata.from_json(doc))
        for sq in squads:
            result.changes.append(f"encounter {sq['encounter']} ({layer}): squad {sq['name']} added, "
                                  f"{len(sq.get('members', []))} members")
