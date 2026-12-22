"""Lua scripts: replaced and new ones, and the Lua check.

Part of the mod build (see __init__.py)."""


import copy
import json
import math
import re
import struct
from dataclasses import dataclass, field
from pathlib import Path

from .. import arrest, dsk, model, model_import, png, registry, script, texture, ucfb, world
from ..hashing import name_hash


def _apply_scripts(data, folder, result):
    # scripts/<name>.lua.diff: a change to a game script (mod pack writes
    # these). It applies to the script as earlier mods left it, so two mods'
    # diffs to one script both apply when they touch different lines.
    from .. import modpack
    for f in sorted((folder / "scripts").glob("*.lua.diff")):
        name = f.name[:-len(".lua.diff")]
        hit = [(a, r) for a, r in data.records(SCRIPT) if r.key == name_hash(name)]
        if not hit:
            raise ValueError(f"scripts/{f.name}: no game script named {name!r} to change")
        diff = f.read_bytes().decode("latin-1")
        for a, r in hit:
            old = script.decode(data.current(a, r))
            try:
                text = modpack.apply_diff(old.source, diff)
            except ValueError as err:
                raise ValueError(f"scripts/{f.name}: {err}") from err
            data.set(a, r, script.encode(script.with_source(old, text)))
        result.changes.append(f"script {name}: changed by {f.name}")
    for f in sorted((folder / "scripts").glob("*.lua")):
        name = f.stem
        source = f.read_bytes().decode("latin-1")
        if arrest.uses(source):            # 0.618: Foundry_Arrest, Foundry_Grieve
            source = arrest.with_helper(source.replace("\r\n", "\n"))
        key = name_hash(name)
        hit = [(a, r) for a, r in data.records(SCRIPT) if r.key == key]
        if hit:
            for a, r in hit:
                old = script.decode(data.peek(a, r))
                text = source if b"\r\n" in old.text else source.replace("\r\n", "\n")
                data.set(a, r, script.encode(script.with_source(old, text)))
            result.changes.append(f"script {name}: replaced")
        else:
            data.new("assets.dsk", key, SCRIPT, script.encode(script.new(name, source.replace("\r\n", "\n"))))
            result.changes.append(f"script {name}: added")

def _check_new_scripts(data, result):
    """The game only runs scripts that a load list names under [script]."""
    from .. import encounters
    new = {k: None for k, kind, _ in data.added() if kind == SCRIPT}
    if not new:
        return
    listed = set()
    for a, r in data.records(name_hash("list")):
        for n in encounters.parse_list(data.current(a, r).decode("latin-1")).get("script", []):
            listed.add(name_hash(n))
    for recs in data.add.values():
        for key, kind, body in recs:
            if kind == name_hash("list"):
                for n in encounters.parse_list(body.decode("latin-1")).get("script", []):
                    listed.add(name_hash(n))
    for archive, recs in data.add.items():
        for key, kind, body in recs:
            if kind == SCRIPT and key not in listed:
                name = script.decode(body).name
                result.warnings.append(f"scripts/{name}.lua is new but no load list names it under [script], so "
                                       f"the game won't find it (missions/ lists mission scripts in their map)")

def retail_lua_names(data):
    """Every global the game's own scripts define or call (luacheck.known_names):
    the names a mod's script can count on."""
    from .. import luacheck
    if getattr(data, "_retail_names", None) is None:
        sources = []
        for a, r in data.records(SCRIPT):
            try:
                sources.append(script.decode(data.archive(a).read(r)).source)
            except Exception:
                continue
        data._retail_names = luacheck.known_names(sources) | luacheck.PLUGIN_COMMANDS
    return data._retail_names

def _check_lua(data, result):
    """The scripts this build adds or changes, checked as the game's Lua 5.0
    will compile them when they load: syntax errors (which lose the whole
    script in game, silently), and calls or event callbacks that nothing
    defines (a misspelt name)."""
    from .. import luacheck
    mine = []
    for archive, recs in data.replace.items():
        mine += [body for (key, kind), body in recs.items() if kind == SCRIPT]
    for archive, recs in data.add.items():
        mine += [body for key, kind, body in recs if kind == SCRIPT]
    if not mine:
        return
    scripts = []
    for body in mine:
        s = script.decode(body)
        scripts.append((s.name, s.source))
    known = set(retail_lua_names(data))
    for _, source in scripts:          # what the mod's scripts define, for each other
        try:
            known |= set(luacheck.names(source)[0])
        except luacheck.LuaSyntaxError:
            pass
    # 0.548: a script the game can't compile is an error, not a warning: in
    # game it's lost whole, and all the game says is "ran <name>: false"
    # (syntax, and Lua 5.0's limits: locals, upvalues, registers, nesting)
    from .. import lua50limits
    fatal = []
    for name, source in scripts:
        problems = luacheck.check(source)
        if problems:
            fatal += [f"script {name}: {p}" for p in problems]
            continue
        fatal += [f"script {name}: {p}" for p in lua50limits.check(source)]
        result.warnings += [f"script {name}: {p}" for p in luacheck.unknown(source, known) + luacheck.choices(source)]
    if fatal:
        raise ValueError("the game's Lua 5.0 can't compile these scripts (each would be lost whole in game):\n  "
                         + "\n  ".join(fatal))


# names from the build's other parts (imported last: the parts use each other)
from ._base import (SCRIPT)  # noqa: E402
