"""The build's shared pieces: the result, the game data being changed, a new project.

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


SCRIPT, WORLD, REGISTRY = name_hash("script"), name_hash("world"), name_hash("registry")

ARCHIVES = ("assets.dsk", "english.dsk", "locked.dsk", "streamed.dsk")

# Most named objects one encounter layer may add: the game's named-object
# table holds 2048 in all, and a full one hangs it (HashTable_Find).
MAX_LAYER_NAMES = 500

EXAMPLE_README = """# {name}

Edit the files in this folder, then build:

    python -m mercfoundry mod build . --data path/to/DATAxbox --out path/to/mods/{name}

- text/*.json: {{"interface.shell.newgame": "NEW GAME"}}; new keys are added.
- scripts/<name>.lua: replaces or adds the script <name>.
- objects/*.json: {{"template": "player_humvee", "set": {{"physicsenginetorque": "3400"}}}}
- textures/<name>.png: replaces or adds the texture <name> (power-of-two sizes).
- models/<name>.obj (or .glb/.gltf): an edited export from `python -m mercfoundry model`.
- sounds/<sound bank>/<cue>.wav: replaces the sound a cue plays (export them with `sound export`).

Get the originals to edit with `extract --decode`, `texture`, `model` and `sound export`.
"""

@dataclass
class Result:
    written: list = field(default_factory=list)      # archive file names
    files: list = field(default_factory=list)        # loose game files, "DATAxbox/..."
    records: dict = field(default_factory=dict)      # archive -> {(key, kind)} changed or added
    changes: list = field(default_factory=list)      # human-readable lines
    warnings: list = field(default_factory=list)
    # the warnings about what has crashed or frozen the game before (heap
    # gaps, tables, the path table): also in warnings; a modded launch asks
    # before starting the game with them (mod sync --ask)
    risks: list = field(default_factory=list)

def _risk(result, text):
    """A warning about something that has crashed or frozen the game."""
    result.warnings.append(text)
    result.risks.append(text)

class _Data:
    """Original archives, opened on demand, with pending changes."""

    def __init__(self, data_dir):
        self.dir = Path(data_dir)
        self.archives = {}
        self.replace = {}   # archive name -> {(key, kind): bytes}
        self.add = {}       # archive name -> [(key, kind, bytes)]
        self.files = {}     # loose game files, "DATAxbox/SW/SWN.ini" -> bytes
        # Several mods built together: which mod is applying, which mod last
        # changed each record, and which records each mod read first. A mod
        # that changes a record another mod changed without reading it
        # replaces that change (reported in self.conflicts).
        self.project = None
        self.changed_by = {}    # (archive, ident) -> mod name
        self.added_by = {}      # (key, kind) -> mod name
        self.reads = set()      # (mod name, archive, ident)
        self.conflicts = []
        self._names = None
        self._small = {}        # (archive, ident) -> an original small record's bytes

    def _original(self, name, rec):
        """An original record's bytes; small ones (load lists, scripts) read
        from disk once."""
        if rec.size > 65536:
            return self.archive(name).read(rec)
        k = (name, rec.ident)
        b = self._small.get(k)
        if b is None:
            b = self._small[k] = self.archive(name).read(rec)
        return b

    def archive(self, name):
        if name not in self.archives:
            path = self.dir / name
            if not path.exists():
                raise FileNotFoundError(f"{path} not found; --data should point at DATAxbox")
            self.archives[name] = dsk.Archive(path)
        return self.archives[name]

    def records(self, kind, names=ARCHIVES):
        """Yield (archive name, record) for every record of a kind."""
        for name in names:
            if (self.dir / name).exists():
                for r in self.archive(name).records:
                    if r.kind == kind:
                        yield name, r

    def current(self, name, rec):
        self.reads.add((self.project, name, rec.ident))
        pending = self.replace.get(name, {}).get(rec.ident)
        return pending if pending is not None else self._original(name, rec)

    def peek(self, name, rec):
        """Like current(), for a step that replaces the record outright (so
        building on it doesn't count as merging with earlier mods)."""
        pending = self.replace.get(name, {}).get(rec.ident)
        return pending if pending is not None else self._original(name, rec)

    def set(self, name, rec, data):
        prev = self.changed_by.get((name, rec.ident))
        if prev is not None and prev != self.project and (self.project, name, rec.ident) not in self.reads:
            self.conflicts.append(f"{self.project} replaces {self.label(rec.key, rec.kind)}, which {prev} "
                                  f"also changes; {prev}'s change to it is lost")
        if data != self._original(name, rec):
            self.replace.setdefault(name, {})[rec.ident] = data
            self.changed_by[(name, rec.ident)] = self.project
        else:
            self.replace.get(name, {}).pop(rec.ident, None)

    def new(self, name, key, kind, data):
        prev = self.added_by.get((key, kind))
        if prev is not None:
            raise ValueError(f"{prev} and {self.project} both add {self.label(key, kind)}" if prev != self.project
                             else f"{self.label(key, kind)} is added twice")
        self.added_by[(key, kind)] = self.project
        self.add.setdefault(name, []).append((key, kind, data))

    def label(self, key, kind):
        """'<kind> <name>' for messages, naming the record from the archives."""
        if self._names is None:
            from ..hashing import type_book
            self._names = type_book()
            for n in ARCHIVES:
                if (self.dir / n).exists():
                    dsk.collect_names(self.archive(n), self._names)
            for recs in self.add.values():
                for k, kd, body in recs:
                    found = dsk.record_name(body)
                    if found:
                        self._names.add(found)
        return f"{dsk.label(self._names, kind)} {dsk.label(self._names, key)}"

    def replace_added(self, key, kind, data):
        """Change the body of a record added earlier in this build."""
        for recs in self.add.values():
            for i, (k, kd, _) in enumerate(recs):
                if k == key and kd == kind:
                    recs[i] = (k, kd, data)
                    return True
        return False

    def find_added(self, key, kind):
        for recs in self.add.values():
            for k, kd, body in recs:
                if k == key and kd == kind:
                    return body
        return None

    def built_model(self, name):
        """(model record, segments record) of a model as this build has it so
        far: added by a mod, else replaced, else the game's. KeyError if missing."""
        key = name_hash(name)
        found = {}
        for kind in (model.MODEL, model.SEGMENTS):
            body = self.find_added(key, kind)
            if body is None:
                hit = next(((a, r) for a, r in self.records(kind) if r.key == key), None)
                if hit:
                    body = self.peek(*hit)
            if body is not None:
                found[kind] = body
        if len(found) < 2:
            raise KeyError(f"model not found: {name}")
        return found[model.MODEL], found[model.SEGMENTS]

    def added(self):
        """(key, kind, archive name) of every record added so far."""
        return [(k, kind, a) for a, recs in self.add.items() for k, kind, _ in recs]

def new_project(folder, name=None):
    folder = Path(folder)
    name = name or folder.resolve().name
    for sub in ("text", "scripts", "objects", "encounters", "missions", "textures", "models", "layout", "animations",
                "animtables", "terrain", "sounds", "sky", "maps"):
        (folder / sub).mkdir(parents=True, exist_ok=True)
    meta = folder / "mod.json"
    if not meta.exists():
        meta.write_text(json.dumps({"name": name, "description": ""}, indent=1) + "\n", encoding="utf-8")
    readme = folder / "README.md"
    if not readme.exists():
        readme.write_text(EXAMPLE_README.format(name=name), encoding="utf-8")
    return folder

def _version(text):
    return tuple(int(p) for p in re.findall(r"\d+", str(text))[:3])

def check_requires(folder):
    """mod.json "requires": the oldest toolkit version that builds the mod."""
    from .. import __version__
    meta = Path(folder) / "mod.json"
    if not meta.exists():
        return
    need = json.loads(meta.read_text(encoding="utf-8")).get("requires")
    if need and _version(need) > _version(__version__):
        raise ValueError(f"{project_name(folder)} needs Mercenaries Foundry {need} or newer; "
                         f"this toolkit is {__version__} (update foundry\\mercfoundry.pyz)")

def project_name(folder) -> str:
    folder = Path(folder)
    meta = folder / "mod.json"
    if meta.exists():
        name = json.loads(meta.read_text(encoding="utf-8")).get("name")
        if name:
            return str(name)
    return folder.resolve().name
