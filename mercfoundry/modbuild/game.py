"""The game's config files, strings and factions.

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


def _apply_configs(data, folder, result):
    """config/<file>.json: lines of the game's root config files (xbox.ini,
    rs.ini, vehicles.ini, msh2temp.ini; see configs.py), written whole as
    loose files beside DATAxbox, which the launcher puts in place of the game's."""
    from .. import configs
    cdir = folder / "config"
    for f in sorted(cdir.glob("*.json")) if cdir.is_dir() else []:
        name = configs.file_name(f.name[:-len(".json")])
        if name is None:
            raise ValueError(f"config/{f.name}: name it after one of the game's root config files "
                             f"({', '.join(c + '.json' for c in configs.ROOT_CONFIGS)})")
        if name in data.files:
            text = data.files[name].decode("latin-1")
        elif (data.dir.parent / name).exists():
            text = (data.dir.parent / name).read_bytes().decode("latin-1")
        else:
            raise ValueError(f"config/{f.name}: the game has no {name} beside DATAxbox")
        new, changes = configs.apply(text, json.loads(f.read_text(encoding="utf-8")), f"config/{f.name}")
        data.files[name] = new.encode("latin-1")
        result.changes.append(f"config {name}: " + "; ".join(changes))

def game_strings(data):
    """Every English string as the build has it so far: {key: text}."""
    out = {}
    for name, rec in data.records(REGISTRY, ("english.dsk",)):
        try:
            out.update(registry.Registry(data.current(name, rec)).strings())
        except Exception:
            continue
    return out

def _apply_factions(data, folder, result):
    """factions.json: a faction's new names in the game's text (see factions.py)."""
    from .. import factions
    f = folder / "factions.json"
    if not f.exists():
        return
    doc = json.loads(f.read_text(encoding="utf-8"))
    seen_swaps = set()
    data.swapped_models = getattr(data, "swapped_models", {})
    edits = factions.plan(game_strings(data), factions._names_only(doc))
    if edits and doc.get("map"):
        # the new names on that map only (shown there with Foundry Console)
        n = _map_strings(data, str(doc["map"]), edits, "factions.json", keep_set=True)
        result.changes.append(f"factions: {n} strings renamed on {doc['map']} only")
    elif edits:
        changed, _ = _set_strings(data, edits)
        result.changes.append(f"factions: {changed} strings renamed")
    for faction, old, new in factions.looks(doc):
        loaded = _swap_model(data, old, new)
        extra = []
        # a vehicle: its working joints, and its ruin and wheel go with it
        from .. import model as _model
        try:
            jo = [j.name for j in _model.decode(*_model_bodies(data, old, before=True)).joints]
            jn = [j.name for j in _model.decode(*_model_bodies(data, new, before=True)).joints]
            gone = factions.missing_joints(jo, jn)
        except (KeyError, ValueError):
            gone = []
        if gone:
            result.warnings.append(f"factions.json: {faction}: {new} lacks {old}'s {', '.join(gone)} (its template's "
                                   f"seats, wheels or guns there have nothing to attach to)")
        for prop in ("geometrynameruined", "geometrynamewheel"):
            a, b = _template_prop(data, old, prop), _template_prop(data, new, prop)
            if a and b and a.lower() != b.lower() and a.lower() not in seen_swaps:
                seen_swaps.add(a.lower())
                _swap_model(data, a, b)
                extra.append(f"{a} as {b}")
        result.changes.append(f"factions: {faction}'s {old} looks like {new}"
                              + (f" (its textures load with {loaded} lists)" if loaded else "")
                              + (f"; with it {', '.join(extra)}" if extra else ""))


# names from the build's other parts (imported last: the parts use each other)
from ._base import (REGISTRY)  # noqa: E402
from .text import (_map_strings, _set_strings)  # noqa: E402
from .models import (_model_bodies, _swap_model, _template_prop)  # noqa: E402
