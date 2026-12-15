"""Build the player's enabled source mods into one mod, from their own game data.

Mods are shared as source folders (mod.json plus text, scripts, objects,
models, ... as `mod new` lays out), installed in the game's mods folder like
any other mod and enabled and ordered in the launcher's mod selector. `mod
sync` reads that selection (mod-loader.ini), builds every enabled source mod
together in load order against the player's retail data, and writes the
result to mods/Foundry Mods, which the launcher loads like a normal mod. No
game data has to be shared, and mods that edit the same shared assets
(mission arcs, map lists, the HQ contact script, terrain) are merged instead
of overwriting each other.

The launcher copies a source mod's own files beside the game when it is
enabled (it treats them as native-mod files); the game never reads them.
"""
import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

OUTPUT = "Foundry Mods"
COMPAT = "modcompatibility.ini"
COMPAT_TEXT = ("; Written by mercfoundry mod sync for the built Foundry mods.\n"
               "[Mods]\n"
               "extended_graphics_memory=1\n"
               "expanded_world_properties=1\n"
               "; more main heap: big maps stream without running out of memory\n"
               "expanded_game_heap=1\n"
               "; MiB the expanded heap adds (4 to 40; retail heap 18.6 MiB). 32 crashed on\n"
               "; the opening screen (0.559 playtest); 16 boots. The runtime gives at most\n"
               "; what the lower 64 MiB has free less 12 MiB, and logs the lower bank\n"
               "; ([GAME-HEAP], [LOWER-BANK] in the preview log)\n"
               "game_heap_extra_mb=16\n")
SOURCE_DIRS = ("text", "scripts", "objects", "encounters", "missions", "textures", "models", "layout",
               "animations", "animtables", "terrain", "sounds")


@dataclass
class Mod:
    folder: str
    enabled: bool


@dataclass
class SyncResult:
    sources: list = field(default_factory=list)     # mod folder names, in load order
    built: bool = False
    up_to_date: bool = False
    removed: bool = False
    build: object = None                            # modbuild.Result
    notes: list = field(default_factory=list)
    risks: list = field(default_factory=list)       # the build's crash risks (kept while up to date)
    risks_accepted: bool = False                    # launched with these risks before (mod sync --ask)


def read_loader(game: Path) -> list:
    """The launcher's mod list (mod-loader.ini) in load order."""
    path = game / "mod-loader.ini"
    if not path.exists():
        return []
    raw = path.read_bytes()
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        text = raw.decode("utf-16")
    else:
        text = raw.decode("utf-8-sig", errors="replace")
    mods, section = {}, None
    for line in text.splitlines():
        line = line.strip()
        m = re.fullmatch(r"\[Mod\.(\d+)\]", line, re.I)
        if m:
            section = int(m.group(1))
            mods[section] = Mod("", False)
            continue
        if line.startswith("["):
            section = None
            continue
        if section is None or "=" not in line:
            continue
        key, value = (s.strip() for s in line.split("=", 1))
        if key.lower() == "folder":
            mods[section].folder = value.strip('"')
        elif key.lower() == "enabled":
            mods[section].enabled = value == "1"
    return [mods[k] for k in sorted(mods) if mods[k].folder]


def _separate_saves(game: Path) -> bool:
    path = game / "mod-loader.ini"
    if path.exists():
        raw = path.read_bytes()
        text = raw.decode("utf-16") if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else raw.decode("utf-8", "replace")
        m = re.search(r"^\s*SeparateSaves\s*=\s*(\d)", text, re.M | re.I)
        if m:
            return m.group(1) == "1"
    return True


def write_loader(game: Path, mods: list, separate_saves: bool = True):
    """Write mod-loader.ini as the launcher does (UTF-16 with a BOM)."""
    text = f"﻿[Loader]\r\nCount={len(mods)}\r\nSeparateSaves={1 if separate_saves else 0}\r\n"
    for i, m in enumerate(mods):
        text += f"\r\n[Mod.{i}]\r\nFolder=\"{m.folder}\"\r\nEnabled={1 if m.enabled else 0}\r\n"
    tmp = game / "mod-loader.ini.foundry"
    tmp.write_bytes(text.encode("utf-16-le"))
    tmp.replace(game / "mod-loader.ini")


def set_enabled(game: Path, folder: str, enabled: bool) -> bool:
    """Enable or disable a mod in the launcher's list (added last if new).
    Returns whether the file changed."""
    mods = read_loader(game)
    entry = next((m for m in mods if m.folder == folder), None)
    if entry is None:
        if not enabled:
            return False
        mods.append(Mod(folder, True))
    elif entry.enabled == enabled:
        return False
    else:
        entry.enabled = enabled
    write_loader(game, mods, _separate_saves(game))
    return True


HOOK = "foundry-sync.cmd"


def install_hook(game: Path) -> Path:
    """foundry-sync.cmd: the launcher runs it before a modded launch (port
    patch 0007), so enabled source mods are built every time they change."""
    import sys
    game = Path(game)
    pyz = Path(sys.argv[0]).resolve() if sys.argv and sys.argv[0].lower().endswith(".pyz") else None
    if pyz is not None:
        # The packaged mercfoundry.pyz: run it with a Python bundled beside it
        # (the embeddable package in python\), else this one.
        bundled = pyz.parent / "python" / "python.exe"
        python = bundled if bundled.exists() else Path(sys.executable)

        def where(p):
            # Inside the game folder: relative to the hook, so moving the
            # game folder keeps it working.
            try:
                return "%~dp0" + str(p.resolve().relative_to(game.resolve()))
            except ValueError:
                return str(p)
        setup, command = "", f"\"{where(python)}\" \"{where(pyz)}\""
    else:
        repo = Path(__file__).resolve().parent.parent
        setup, command = f"set PYTHONPATH={repo}\r\n", f"\"{Path(sys.executable)}\" -m mercfoundry"
    text = ("@echo off\r\n"
            "rem Written by mercfoundry: builds enabled source mods before a modded launch.\r\n"
            + setup +
            f"{command} mod sync \"%~dp0.\" --enable --ask > \"%~dp0foundry-sync.log\" 2>&1\r\n")
    path = game / HOOK
    path.write_text(text, encoding="ascii", newline="")
    return path


def hook_is_old(game: Path) -> bool:
    """foundry-sync.cmd written by an older toolkit (before --ask)."""
    path = Path(game) / HOOK
    try:
        text = path.read_text(encoding="ascii", errors="replace")
    except OSError:
        return False
    return "Written by mercfoundry" in text and " mod sync " in text and "--ask" not in text


def accept_risks(game: Path):
    """Remember that this build was launched with its risks (asked once a build)."""
    meta = Path(game) / "mods" / OUTPUT / "foundry-mod.json"
    doc = json.loads(meta.read_text(encoding="utf-8"))
    doc["risks_accepted"] = True
    meta.write_text(json.dumps(doc, indent=1) + "\n", encoding="utf-8")


RISK_TITLE = "Mercenaries Foundry: your mods may crash the game"


def risk_message(risks, log_name="foundry-sync.log") -> str:
    """The launch prompt's text: the risks, each shortened, and the question."""
    shown = []
    for r in risks[:5]:
        shown.append("- " + (r if len(r) <= 260 else r[:257].rstrip() + "..."))
    more = f"\n...and {len(risks) - 5} more." if len(risks) > 5 else ""
    return (f"The enabled mods built, but {len(risks)} thing(s) in them have crashed or frozen the game "
            f"before:\n\n" + "\n\n".join(shown) + more +
            f"\n\nThe full list is in {log_name} beside the launcher.\n\n"
            "Launch anyway? (Yes: launch, and don't ask again until the mods change. "
            "No: cancel the launch.)")


def ask_to_launch(risks) -> bool:
    """A Windows Yes/No box (the launcher runs the hook without a console).
    True to launch. Off Windows, or if the box can't show, launch."""
    try:
        import ctypes
        MB_YESNO, MB_ICONWARNING, MB_TOPMOST, MB_SETFOREGROUND, IDYES = 0x4, 0x30, 0x40000, 0x10000, 6
        answer = ctypes.windll.user32.MessageBoxW(None, risk_message(risks), RISK_TITLE,
                                                  MB_YESNO | MB_ICONWARNING | MB_TOPMOST | MB_SETFOREGROUND)
    except (AttributeError, OSError):
        return True
    return answer == IDYES or answer == 0


def is_source(folder: Path) -> bool:
    """A mod project (mod.json and source folders), not a built mod."""
    if not (folder / "mod.json").is_file() or (folder / "foundry-mod.json").exists():
        return False
    if any(folder.glob("*.dsk")):
        return False
    return any((folder / d).is_dir() for d in SOURCE_DIRS)


def retail_data(game: Path) -> Path:
    for p in (game / "game_files" / "mercenaries-retail" / "DATAxbox", game / "game_files" / "DATAxbox"):
        if (p / "assets.dsk").exists():
            return p
    raise FileNotFoundError(f"no retail game data under {game / 'game_files'} (pass --data)")


def _toolkit_stamp() -> str:
    """The toolkit's own code (the .pyz it runs from, or its source files), so
    a new toolkit rebuilds mods even when they and the version are unchanged."""
    here = Path(__file__).resolve()
    for parent in here.parents:
        if parent.is_file():                 # running from mercfoundry.pyz
            st = parent.stat()
            return f"pyz:{st.st_size}:{st.st_mtime_ns}"
    files = sorted(here.parent.rglob("*.py"))
    return "src:" + ":".join(f"{f.stat().st_size}:{f.stat().st_mtime_ns}" for f in files)


def _fingerprint(sources, data_dir: Path) -> str:
    h = hashlib.sha256()
    from . import __version__
    h.update(__version__.encode())
    h.update(_toolkit_stamp().encode())
    for name in ("assets.dsk", "english.dsk", "locked.dsk", "streamed.dsk"):
        p = data_dir / name
        if p.exists():
            st = p.stat()
            h.update(f"{name}:{st.st_size}:{st.st_mtime_ns}".encode())
    for src in sources:
        h.update(b"\0mod:" + src.name.encode())
        for f in sorted(p for p in src.rglob("*") if p.is_file()):
            st = f.stat()
            h.update(f"{f.relative_to(src).as_posix()}:{st.st_size}:{st.st_mtime_ns}".encode())
    return h.hexdigest()


def toolkit_content_id(pyz=None) -> str:
    """0.525: the toolkit by content: the .pyz's own bytes (the one running,
    or `pyz`), else its source files' (a checkout). A playtest package
    records its pyz's, so a test PC running that pyz matches."""
    if pyz is None:
        here = Path(__file__).resolve()
        pyz = next((q for q in here.parents if q.is_file()), None)
    if pyz is not None:
        return "pyz:" + hashlib.sha256(Path(pyz).read_bytes()).hexdigest()
    h = hashlib.sha256()
    root = Path(__file__).resolve().parent
    for f in sorted(root.rglob("*.py")):
        h.update(f.relative_to(root).as_posix().encode() + b"\0" + f.read_bytes().replace(b"\r\n", b"\n") + b"\0")
    return "src:" + h.hexdigest()


def _file_sha(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def content_records(sources, data_dir: Path, toolkit=None) -> dict:
    """0.525: what a build is made from, by content (file times differ on
    another PC): the toolkit, the game's archives, and each source mod's
    files (all but its package list and git's)."""
    rec = {"toolkit": toolkit or toolkit_content_id(), "data": {}, "mods": []}
    for name in ("assets.dsk", "english.dsk", "locked.dsk", "streamed.dsk"):
        q = Path(data_dir) / name
        if q.exists():
            rec["data"][name] = _file_sha(q)
    for src in sources:
        files = {}
        for f in sorted(q for q in Path(src).rglob("*") if q.is_file()):
            rel = f.relative_to(src).as_posix()
            if f.name == PACKAGE_LIST or ".git" in f.relative_to(src).parts:
                continue
            files[rel] = _file_sha(f)
        rec["mods"].append([Path(src).name, files])
    return rec


def records_differ(have, want) -> str:
    """The first difference between two content_records, in words; '' when
    none."""
    if not isinstance(have, dict):
        return "the packaged build records no contents"
    if have.get("toolkit") != want.get("toolkit"):
        return "the toolkit differs from the one that built it"
    for name in sorted(set(have.get("data", {})) | set(want.get("data", {}))):
        if have.get("data", {}).get(name) != want.get("data", {}).get(name):
            return f"the game's {name} differs"
    hm, wm = have.get("mods", []), want.get("mods", [])
    if [m[0] for m in hm] != [m[0] for m in wm]:
        return (f"the source mods differ (built from {', '.join(m[0] for m in hm) or 'none'}; "
                f"on now: {', '.join(m[0] for m in wm) or 'none'})")
    for (name, hf), (_, wf) in zip(hm, wm):
        for rel in sorted(set(hf) | set(wf)):
            if rel not in wf:
                return f"{name}/{rel} is gone"
            if rel not in hf:
                return f"{name}/{rel} is new"
            if hf[rel] != wf[rel]:
                return f"{name}/{rel} differs"
    return ""


def content_id(rec) -> str:
    return hashlib.sha256(json.dumps(rec, sort_keys=True).encode()).hexdigest()[:12]


def build_output(sources, data_dir: Path, out: Path, fingerprint: str):
    """The build "Foundry Mods" is: modbuild.build, the memory options, its
    foundry-mod.json (0.525: shared by the sync and playtest.py's packaged
    build). Returns the build result."""
    from . import modbuild
    build = modbuild.build(sources, data_dir, out, name=OUTPUT,
                           description="Built on this PC from: " + ", ".join(Path(s).name for s in sources))
    meta = out / "foundry-mod.json"
    doc = json.loads(meta.read_text(encoding="utf-8"))
    # The port's memory options for big mods. The launcher writes the first two
    # itself for any mod with archives, but only when no mod brings its own
    # modcompatibility.ini; this one adds the bigger main heap (16 MiB more,
    # port build 0.172+; older ports ignore the line).
    (out / COMPAT).write_text(COMPAT_TEXT, encoding="utf-8")
    doc["files"] = sorted(set(doc.get("files", [])) | {COMPAT})
    doc.update({"synced": True, "fingerprint": fingerprint, "risks": list(getattr(build, "risks", []))})
    doc.pop("risks_accepted", None)
    meta.write_text(json.dumps(doc, indent=1) + "\n", encoding="utf-8")
    return build


def package_build(sources, data_dir, out, pyz):
    """0.525, for playtest.py (private packages only): build "Foundry Mods"
    into `out` and mark it packaged, with the content it was made from (the
    toolkit as `pyz`), so a test PC's sync uses it when everything matches."""
    out = Path(out)
    build = build_output([Path(s) for s in sources], Path(data_dir), out, "packaged")
    rec = content_records([Path(s) for s in sources], Path(data_dir), toolkit_content_id(pyz))
    meta = out / "foundry-mod.json"
    doc = json.loads(meta.read_text(encoding="utf-8"))
    doc.update({"packaged": True, "content": rec, "content_id": content_id(rec)})
    meta.write_text(json.dumps(doc, indent=1) + "\n", encoding="utf-8")
    return build, content_id(rec)


def _remove_output(out: Path) -> bool:
    """Remove files an earlier sync wrote (only those)."""
    meta = out / "foundry-mod.json"
    if not meta.exists():
        return False
    doc = json.loads(meta.read_text(encoding="utf-8"))
    if not doc.get("synced"):
        return False
    for rel in list(doc.get("archives", [])) + list(doc.get("files", [])):
        p = out / rel
        if p.is_file():
            p.unlink()
    meta.unlink()
    for d in sorted((p for p in out.rglob("*") if p.is_dir()), key=lambda p: -len(p.parts)):
        if not any(d.iterdir()):
            d.rmdir()
    if out.is_dir() and not any(out.iterdir()):
        out.rmdir()
    return True


PACKAGE_LIST = ".foundry-package.json"


def prune_packaged(game, folder, result=None):
    """A mod unzipped from a playtest package lists its files (PACKAGE_LIST);
    files it has beyond those were left by an older package (the mod deleted
    them since) and are moved to the game's foundry-trash folder, so the
    build doesn't use them. A mod without the list (made or edited on this
    PC) is left alone. Returns the paths moved (relative)."""
    import datetime
    import shutil
    folder, game = Path(folder), Path(game)
    listing = folder / PACKAGE_LIST
    if not listing.is_file():
        return []
    try:
        keep = {str(f).replace("\\", "/") for f in json.loads(listing.read_text(encoding="utf-8")).get("files", [])}
    except (ValueError, AttributeError):
        return []
    stale = [p for p in folder.rglob("*") if p.is_file() and p != listing
             and p.relative_to(folder).as_posix() not in keep and ".git" not in p.relative_to(folder).parts]
    if not stale:
        return []
    trash = game / "foundry-trash" / f"{folder.name} (older package) {datetime.datetime.now():%Y%m%d-%H%M%S}"
    moved = []
    for p in stale:
        rel = p.relative_to(folder)
        (trash / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(p), str(trash / rel))
        moved.append(rel.as_posix())
    if result is not None:
        result.notes.append(f"{folder.name}: moved {len(moved)} files an older package left (not in this one) "
                            f"to {trash}")
    return moved


CONSOLE = "Foundry Console"


def console_lists(game: Path, data_dir: Path) -> list:
    """Foundry Console's name lists (templates.tsv for spawning by name,
    objectnames.txt for naming objects), written from the player's own game
    data when its folder is there without them: they are the game's names,
    so a public package doesn't carry them (0.446)."""
    from . import dsk, templates
    folder = Path(game) / "mods" / CONSOLE
    tsv, names = folder / "templates.tsv", folder / "objectnames.txt"
    if not folder.is_dir() or (tsv.exists() and names.exists()):
        return []
    paths = sorted(Path(data_dir).glob("*.dsk"), key=lambda q: (q.name.lower() != "locked.dsk", q.name.lower()))
    arcs = [dsk.Archive(q) for q in paths]
    notes = []
    if not tsv.exists():
        rows = templates.collect(arcs)
        tsv.write_text(templates.to_tsv(rows), encoding="utf-8")
        notes.append(f"{CONSOLE}: wrote templates.tsv ({len(rows)} templates) from this PC's game data")
    if not names.exists():
        found = templates.object_names(arcs)
        names.write_text("\n".join(found) + "\n", encoding="utf-8")
        notes.append(f"{CONSOLE}: wrote objectnames.txt ({len(found)} names) from this PC's game data")
    return notes


def sync(game, data_dir=None, force=False, enable=False) -> SyncResult:
    from . import modbuild
    game = Path(game)
    mods_dir = game / "mods"
    if not mods_dir.is_dir():
        raise FileNotFoundError(f"{mods_dir} not found; pass the folder holding Mercenaries Recompiled.exe")
    result = SyncResult()
    # The function sampler's address for this exe build (Foundry Console).
    from . import funcprofile
    try:
        result.notes.append(funcprofile.write_handoff(game))
    except OSError as err:
        result.notes.append(f"function sampler: couldn't write its address file: {err}")
    data_dir = Path(data_dir) if data_dir else retail_data(game)
    result.notes += console_lists(game, data_dir)
    loader = read_loader(game)
    sources = [mods_dir / m.folder for m in loader
               if m.enabled and m.folder != OUTPUT and is_source(mods_dir / m.folder)]
    result.sources = [s.name for s in sources]
    for s in sources:
        prune_packaged(game, s, result)
    out = mods_dir / OUTPUT
    if not sources:
        result.removed = _remove_output(out)
        if enable and set_enabled(game, OUTPUT, False):
            result.notes.append(f"disabled \"{OUTPUT}\" in the launcher's mod list")
        return result
    fp = _fingerprint(sources, data_dir)
    meta = out / "foundry-mod.json"
    why = "no build here yet" if not meta.exists() else "forced" if force else ""
    if not force and meta.exists():
        doc = json.loads(meta.read_text(encoding="utf-8"))
        if doc.get("synced") and doc.get("fingerprint") == fp:
            result.up_to_date = True
            result.risks = list(doc.get("risks", []))
            result.risks_accepted = bool(doc.get("risks_accepted"))
            _enable(game, loader, result, enable)
            return result
        if doc.get("packaged"):
            # 0.525: a playtest package's own build, used when it was made from
            # exactly these files (by content: file times differ here)
            diff = records_differ(doc.get("content"), content_records(sources, data_dir))
            if not diff:
                doc.update({"fingerprint": fp, "packaged": False, "adopted": doc.get("content_id")})
                meta.write_text(json.dumps(doc, indent=1) + "\n", encoding="utf-8")
                result.notes.append(f"using the packaged build {doc.get('content_id')} (sources match: the toolkit, "
                                    f"the game's archives and every file of {', '.join(result.sources)})")
                result.up_to_date = True
                result.risks = list(doc.get("risks", []))
                _enable(game, loader, result, enable)
                return result
            why = f"{diff} (the packaged build {doc.get('content_id')} doesn't match)"
        else:
            why = "the sources, the toolkit or the game's archives changed since the last build (file times)"
    result.notes.append(f"rebuilding: {why}")
    # the slow steps' results (textures, compression) kept beside the toolkit
    # in foundry/cache: the next preparation (a mod edit, a toolkit update)
    # redoes only what changed, and a playtest package can carry them
    from . import buildcache
    buildcache.configure(game / "foundry" / "cache")
    result.build = build_output(sources, data_dir, out, fp)
    buildcache.prune()
    result.notes.append(buildcache.summary())
    result.risks = list(getattr(result.build, "risks", []))
    result.built = True
    _enable(game, loader, result, enable)
    return result


def _enable(game, loader, result, enable):
    entry = next((m for m in loader if m.folder == OUTPUT), None)
    if entry is not None and entry.enabled:
        return
    if enable:
        set_enabled(game, OUTPUT, True)
        result.notes.append(f"enabled \"{OUTPUT}\" in the launcher's mod list")
    else:
        result.notes.append(f"enable \"{OUTPUT}\" in the launcher's mod list (it holds the built mods); "
                            "keep it after mods it should override")
