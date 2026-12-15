"""Package the game folder for playtesting on another PC.

    python packaging\\playtest.py                  dist/playtest/<name>.zip
    python packaging\\playtest.py --mods "My Mod" "Foundry Console"
    python packaging\\playtest.py --exe dist\\playtest\\<older>.zip --tag STABLE
    python packaging\\playtest.py --public       dist/release/<name>.zip

--public makes the package for anyone (a GitHub release): Foundry Console
only (no other mods), this PC's settings, the build cache and the game's
names left out, a README for new players, the example mod, and where the
source is.

A private package also carries "Foundry Mods" built here from exactly the
files it carries (--no-packaged-build leaves it out): the test PC's sync
uses it, building nothing, when its toolkit, game archives and every source
file match by content ("using the packaged build <id>" in foundry-sync.log),
else rebuilds ("rebuilding: <file> differs ..."). Never in --public.

The toolkit in it (foundry/mercfoundry.pyz and the build cache's keys) is
as committed at HEAD (--toolkit REF for another commit, --toolkit worktree
for the working tree): uncommitted edits in this shared checkout stay out.

--exe pins the game exe (and its map) from an older package or an exe file,
everything else as now: for playing on a port build known to run while a newer
one is traced. The README and the name say which.

Takes the port's Release folder (the launcher, the game exe and its DLLs, the
bundled Python and toolkit) and the mods turned on in its launcher, and writes
one zip. On the other PC: unzip it anywhere, run Mercenaries Recompiled.exe,
pick the Mercenaries ISO the first time (the launcher extracts and checks it),
then Launch Modded. Foundry source mods are built from that PC's own game data
before the first modded launch (a few minutes for a big mod).

No game data, saves or disc images go in the zip. Unzipping a newer package
over an older one keeps the imported game data, saves and logs. Each mod in
it lists its files (.foundry-package.json): files an older package left that
the mod no longer has are moved to foundry-trash by the launcher's sync,
before the mod is built.

Two scripts in the package, for sending results back:
- Collect-Logs.cmd   gathers every log into "Foundry Logs\\logs-<time>.zip"
- Freeze-Snapshot.cmd  while the game is frozen: snapshots its threads and
                       memory into hangsnap\\, then collects the logs
"""
import argparse
import datetime
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RELEASE = ROOT / "external" / "Mercenaries-Recompiled" / "build" / "mercenaries" / "bin" / "Release"
BUILT_MOD = "Foundry Mods"          # rebuilt from source mods on the other PC
ROOT_FILES = ("Mercenaries Recompiled.exe", "mercenaries_recomp.exe", "mercenaries_recomp.map",
              "developer.ini", "modcompatibility.ini", "mercenaries_recomp.ini", "foundry-sync.cmd",
              "mercenaries-build-provenance.json", "SDL2-LICENSE.txt",
              "Foundry Editor.cmd", "capture_tour.txt")
ROOT_DIRS = ("compat", "tools", "licenses")
SKIP_SUFFIXES = (".bak", ".preparing")
DEV_MODS = ("Foundry Editor Test", "Foundry Playtest")

FREEZE = r"""@echo off
rem Run this while the game is frozen (before closing it). It snapshots the
rem game's threads and memory into the hangsnap folder, then collects the logs.
setlocal
cd /d "%~dp0"
if not exist hangsnap mkdir hangsnap
for /f %%t in ('powershell -NoProfile -Command "Get-Date -Format yyyyMMdd-HHmmss"') do set T=%%t
echo Taking a snapshot of the frozen game...
"foundry\python\python.exe" "foundry\mercfoundry.pyz" hangsnap --tool "foundry\hangsnap.exe" --map "foundry\map\functions.json" --save "hangsnap\raw-%T%.txt" > "hangsnap\hangsnap-%T%.txt" 2>&1
type "hangsnap\hangsnap-%T%.txt" | more
"foundry\python\python.exe" "foundry\mercfoundry.pyz" logs . --open
echo.
echo Send the newest zip in "Foundry Logs". You can close the game now.
pause
"""

COLLECT = r"""@echo off
rem Gathers every log into one zip in "Foundry Logs" and opens that folder.
cd /d "%~dp0"
"foundry\python\python.exe" "foundry\mercfoundry.pyz" logs . --open
echo.
echo Send the newest zip in "Foundry Logs".
pause
"""

README = """Mercenaries Foundry playtest build {name}
{rule}

Toolkit {version}, game exe sha256 {exe_hash}
Mods: {mods}

First time on a PC
  1. Unzip this folder anywhere (not inside Program Files).
  2. Run "Mercenaries Recompiled.exe" and pick your Mercenaries ISO when it
     asks. It extracts and checks the game data once.
  3. The mods above are already turned on: choose Launch Modded. The first
     modded launch builds the Foundry mods from your game data, which takes a
     few minutes ("Preparing..."); later launches are quick.

Updating to a newer playtest build
  Unzip the new one over this folder and replace files when asked. Your game
  data, saves and logs stay.

Making or editing mods
  Run "Foundry Editor.cmd": a page opens in your browser with this game's
  mods. Open one, or make a new one.

Sending results back
  - Something went wrong (crash, odd behaviour, a launch error): run
    Collect-Logs.cmd and send the newest zip in "Foundry Logs".
  - The game froze (stopped responding): leave it open, run
    Freeze-Snapshot.cmd, then send the newest zip in "Foundry Logs".
  Logging is on in developer.ini. F8 in game marks a moment in the logs;
  F9 opens the developer menu.
  - A capture tour (when this build has capture_tour.txt): in game, stand
    somewhere safe, press F9 and click Capture tour. The camera flies over
    each point looking down and saves a picture; it ends by itself (F11
    stops it early). Then run Collect-Logs.cmd and send the newest zip.

If Windows blocks the game ("could not start" in the launcher), Smart App
Control or antivirus refused the unsigned exe on that PC.
"""


PUBLIC_README = """Mercenaries Foundry {version} for Mercenaries Recompiled (Windows x64)
{rule}

Modding tools for Mercenaries: Playground of Destruction, on top of the
Mercenaries Recompiled PC port. This package holds the port's launcher and a
game exe built with Foundry's port patches (plugin calls, hooks and script
commands, the mod sync hook), the Foundry toolkit with Python included, the
Foundry editor and the Foundry Console plugin.

No game data is included. You need your own USA retail Xbox copy of
Mercenaries as an ISO.

Getting started
  1. Unzip this folder anywhere you can write to (not Program Files).
  2. Run "Mercenaries Recompiled.exe" and pick your Mercenaries ISO when it
     asks. It extracts and checks the game data once.
  3. Choose Launch Modded. Foundry Console is on: F7 opens its window, F8
     its in-game panel (inspector, spawning by name, a Lua line). Its name
     lists are written from your game data on that first modded launch.

Your first mod (10 minutes; the full guide is docs/FIRST_MOD.md at
{repo})
  1. Play the game's opening mission once, so your save is in free roam.
  2. Run "Foundry Editor.cmd". Type a name (My First Mod) and click
     "Make it and open".
  3. Set Map to sw. Type loc_hq-allies-respawn in Find and press Enter: the
     view goes to the Allied HQ's door.
  4. Type template_allies_apache in the box under WORLD, click Place, then
     click the open ground in front of the HQ. Click Save.
  5. Close the editor, run "Mercenaries Recompiled.exe" and choose Launch
     Modded. Load your save: an Apache waits outside the Allied HQ.

Making mods
  Run "Foundry Editor.cmd": the editor opens in your browser (a local page;
  nothing leaves your PC). Pick a mod or make a new one, edit, and save; the
  launcher builds Foundry mods from your own game data before each modded
  launch (into a mod called "Foundry Mods"). examples\\faster-humvee is a
  small mod to start from: copy it into mods\\, turn it on in the launcher.
  The command line toolkit: foundry\\python\\python.exe foundry\\mercfoundry.pyz --help

Sharing mods
  In the editor, click the mod's name (top left), then "Make a zip to
  share": a zip in the "Shared Mods" folder, safe to send. Players unzip it
  into mods\\ and turn it on in the launcher. Never share mods\\Foundry Mods
  (a build: it holds copies of the game's archives). From the command line:
    foundry\\python\\python.exe foundry\\mercfoundry.pyz mod pack <mod> <out> --data game_files\\mercenaries-retail\\DATAxbox --check
  to turn edits of game files into changes only. Players drop the folder
  into mods\\ and turn it on in the launcher.

If a launch asks "your mods may crash the game"
  The build found something in the enabled mods that has crashed or frozen
  the game before (a model or texture too big for the game's memory, too
  many paths, an animation table that doesn't fit). Yes launches anyway; No
  cancels. The details are in foundry-sync.log beside the launcher.

Reporting a problem
  - Run Collect-Logs.cmd and attach the newest zip in "Foundry Logs".
  - If the game froze, leave it open, run Freeze-Snapshot.cmd, then attach
    the newest zip.
  Logging is on in developer.ini (set logging=0 to turn it off).

Updating
  Unzip a newer package over this folder. Your game data, saves and mods
  stay.

Source, documentation, licences
  Foundry (MIT): {repo}
  The port, with Foundry's patches: {port_repo} at {port_commit}
  Mercenaries Recompiled is by KraftMacAndChee (Trenton Turner), building
  on sp00nz's xboxrecomp; this build carries its licences (licenses\\,
  compat\\, tools\\, SDL2-LICENSE.txt). Python: foundry\\python\\LICENSE.txt.
  An unofficial fan project, not affiliated with the game's publishers.

If Windows blocks the game ("could not start" in the launcher), Smart App
Control or antivirus refused the unsigned exe.
"""
REPO = "https://github.com/Just-Intent/mercenaries-foundry"
PORT_REPO = "https://github.com/Just-Intent/Mercenaries-Recompiled"
PUBLIC_MODS = ["Foundry Console"]
# never in a public package: this PC's settings, game-derived files
PUBLIC_SKIP_ROOT = ("capture_tour.txt", "mercenaries_recomp.ini")
PUBLIC_SKIP_MOD = ("templates.tsv", "objectnames.txt")     # the game's names: written on the player's PC


def enabled_mods(release: Path):
    raw = (release / "mod-loader.ini").read_bytes()
    text = raw.decode("utf-16") if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else raw.decode("utf-8", "replace")
    on, folder = [], None
    for line in text.splitlines():
        line = line.strip()
        if line.lower().startswith("folder="):
            folder = line.split("=", 1)[1].strip('"')
        elif line.lower() == "enabled=1" and folder:
            on.append(folder)
    return on


def loader_ini(mods):
    lines = ["[Loader]", f"Count={len(mods)}", "SeparateSaves=1", ""]
    for i, m in enumerate(mods):
        lines += [f"[Mod.{i}]", f'Folder="{m}"', "Enabled=1", ""]
    return ("﻿" + "\r\n".join(lines)).encode("utf-16-le")


def _ignored(src: Path):
    """A test for paths (relative, posix) the folder's .gitignore leaves out,
    plus git's own files: downloads and editor scratch don't ship."""
    import fnmatch
    pats = [".git/", ".git", ".gitignore", "__pycache__/"]
    gi = src / ".gitignore"
    if gi.is_file():
        pats += [l.strip() for l in gi.read_text(encoding="utf-8", errors="replace").splitlines()
                 if l.strip() and not l.lstrip().startswith(("#", "!"))]

    pats = [p.strip("/") for p in pats]

    def test(rel):
        parts = rel.split("/")
        for pat in pats:
            if "/" in pat:                       # a path from the folder's top
                if rel == pat or rel.startswith(pat + "/") or fnmatch.fnmatch(rel, pat):
                    return True
            elif any(fnmatch.fnmatch(part, pat) for part in parts):
                return True
        return False
    return test


def _shipped(src: Path, skip=()):
    """The files of a folder a package carries (relative, posix), in order."""
    ignored = _ignored(src)
    out = []
    for p in sorted(src.rglob("*")):
        rel = p.relative_to(src).as_posix()
        if p.is_file() and not p.name.endswith(SKIP_SUFFIXES) and ".bak-" not in p.name and not ignored(rel) \
                and rel not in skip:
            out.append(rel)
    return out


def _add_tree(z, src: Path, arc: str, skip=()):
    written = _shipped(src, skip)
    for rel in written:
        z.write(src / rel, f"{arc}/{rel}")
    return written


def _snapshot(release: Path, mods, dest: Path):
    """0.568: each mod's shipped files copied (not linked: an edit made in
    place would show through a hard link) to dest/<mod> before anything is
    built or zipped, so other sessions need pause only for the copy, and
    nothing changes mid-package. The same files _add_tree would zip (the
    .gitignore's dev-only paths, .git and backups left out)."""
    import shutil
    import time
    from concurrent.futures import ThreadPoolExecutor
    t0 = time.time()
    pairs = []
    for m in mods:
        src = release / "mods" / m
        for rel in _shipped(src):
            d = dest / m / rel
            d.parent.mkdir(parents=True, exist_ok=True)
            pairs.append((src / rel, d))

    def copy(pair):
        shutil.copy2(*pair)
        return pair[1].stat().st_size
    with ThreadPoolExecutor(max_workers=8) as ex:       # (the disk, not the CPU: a few at once)
        sizes = list(ex.map(copy, pairs))
    n, size = len(pairs), sum(sizes)
    print(f"snapshot: {n} files ({size / 1048576:.0f} MB) of {len(mods)} mod(s) copied in {time.time() - t0:.1f} s; "
          f"the mod folders can change from here")
    return dest


def _stage(src: Path, dest: Path):
    """0.525: the files a package carries of a mod, hard-linked (else copied)
    into dest, so the packaged build is made from exactly those."""
    import os
    import shutil
    for rel in _shipped(src):
        d = dest / rel
        d.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.link(src / rel, d)
        except OSError:
            shutil.copy2(src / rel, d)


PACKAGED_BUILD = """import sys
from pathlib import Path
from mercfoundry import buildcache, sync
buildcache.configure(buildcache.default_folder())
data, out, pyz = sys.argv[1:4]
build, cid = sync.package_build([Path(s) for s in sys.argv[4:]], data, out, pyz)
buildcache.prune()
print(buildcache.summary())
print("packaged build " + cid)
"""


PACKAGE_LIST = ".foundry-package.json"      # mercfoundry.sync.PACKAGE_LIST


CONSOLE_MOD = "Foundry Console"
CONSOLE_SRC = ROOT / "plugins" / "foundry-console"
CONSOLE_OUT = ROOT / "plugins" / "out" / "foundry-console"


def plugin_problems(release: Path, mods, commands=None):
    """0.478: why the Foundry Console a package would carry isn't this
    checkout's (0.472 and 0.474 went into mods\\ itself, not mods\\Foundry
    Console\\, and the Gaza playtest shipped a Dec 6 plugin without
    Foundry_MapAirstrikeReaction: the map's calls, guarded, did nothing).
    commands: the plugin's Lua commands the toolkit calls (luacheck)."""
    out = []
    mods_dir = release / "mods"
    stray = sorted(f.name for f in mods_dir.glob("*.dll")) if mods_dir.is_dir() else []
    if stray:
        out.append(f"plugin DLLs loose in {mods_dir} (not in a mod's folder, so the game doesn't load them; "
                   f"an install that missed its folder?): {', '.join(stray)}. Install with "
                   f"plugins\\build.cmd plugins\\foundry-console \"{mods_dir / CONSOLE_MOD}\"")
    if CONSOLE_MOD not in mods:
        return out
    dll = mods_dir / CONSOLE_MOD / "foundry_console.dll"
    if not dll.is_file():
        return out + [f"{CONSOLE_MOD} has no foundry_console.dll"]
    have = dll.read_bytes()
    built = CONSOLE_OUT / "foundry_console.dll"
    srcs = sorted(CONSOLE_SRC.glob("*.c")) if CONSOLE_SRC.is_dir() else []
    if built.is_file():
        if any(s.stat().st_mtime > built.stat().st_mtime for s in srcs):
            out.append(f"{built} is older than its source ({', '.join(s.name for s in srcs)}): rebuild it "
                       f"(plugins\\build.cmd plugins\\foundry-console \"{mods_dir / CONSOLE_MOD}\")")
        if built.read_bytes() != have:
            out.append(f"{dll} isn't the plugin built here ({built}, "
                       f"{'newer' if built.stat().st_mtime > dll.stat().st_mtime else 'older'}): install it with "
                       f"plugins\\build.cmd plugins\\foundry-console \"{mods_dir / CONSOLE_MOD}\"")
    missing = [c for c in (commands or ()) if c.encode() + b"\0" not in have]
    if missing:
        out.append(f"{dll} lacks commands the toolkit's scripts call (they'd quietly do nothing): "
                   + ", ".join(missing))
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--release", default=str(RELEASE), help="the port's Release folder")
    ap.add_argument("--mods", nargs="+", help="mod folders to include (default: those on in the launcher)")
    ap.add_argument("--out", default=str(ROOT / "dist" / "playtest"), help="folder for the zip")
    ap.add_argument("--exe", help="the game exe from an older playtest zip (or an exe file; its .map beside it)")
    ap.add_argument("--tag", help="added to the package's name")
    ap.add_argument("--stale-plugin-ok", action="store_true",
                    help="package even if Foundry Console isn't the plugin built from this checkout")
    ap.add_argument("--toolkit", default="HEAD", metavar="REF",
                    help="the toolkit as committed at this git ref (default HEAD: other sessions' uncommitted "
                         "edits stay out); \"worktree\" for the working tree as it is")
    ap.add_argument("--no-packaged-build", action="store_true",
                    help="leave the built \"Foundry Mods\" out of a private package (the test PC builds it)")
    ap.add_argument("--public", action="store_true",
                    help="a package for anyone: Foundry Console only, nothing of this PC's or the game's")
    args = ap.parse_args()
    public = args.public
    if public and args.out == str(ROOT / "dist" / "playtest"):
        args.out = str(ROOT / "dist" / "release")
    # the toolkit packaged: as committed at --toolkit (an export), so a
    # session's half-done edits in this shared checkout don't ship
    import tempfile as _tf
    if args.toolkit == "worktree":
        src_root = ROOT
    else:
        sys.path.insert(0, str(ROOT / "packaging"))
        import build as _build
        src_root = _build.export(args.toolkit, Path(_tf.mkdtemp(prefix="foundry-toolkit-")))
        print(f"toolkit: as committed at {args.toolkit} "
              + subprocess.run(["git", "rev-parse", "--short", args.toolkit], cwd=ROOT,
                               capture_output=True, text=True).stdout.strip())
    sys.path.insert(0, str(src_root))
    from mercfoundry import __version__
    import hashlib

    release = Path(args.release)
    # the toolkit's own scratch and checklist mods stay out unless asked for:
    # their test contracts count against the game's 64 (0.217's package hung at boot)
    if public:
        mods = args.mods or list(PUBLIC_MODS)
    else:
        mods = args.mods or [m for m in enabled_mods(release) if m != BUILT_MOD and m not in DEV_MODS]
    missing = [m for m in mods if not (release / "mods" / m).is_dir()]
    if missing:
        sys.exit(f"not in {release / 'mods'}: {', '.join(missing)}")
    from mercfoundry import luacheck
    bad = plugin_problems(release, mods, luacheck.PLUGIN_COMMANDS)
    if bad:
        print("\n".join(f"PLUGIN: {b}" for b in bad), file=sys.stderr)
        if not args.stale_plugin_ok:
            sys.exit("refusing to package a stale or misplaced Foundry Console (--stale-plugin-ok to anyway)")
    if args.mods is None and not public and BUILT_MOD in enabled_mods(release):
        loader = [m for m in enabled_mods(release) if m in mods or m == BUILT_MOD]   # same order; the sync re-creates it
    else:
        loader = list(mods)

    # the toolkit as committed here, not whatever copy the launcher has
    subprocess.run([sys.executable, str(ROOT / "packaging" / "build.py"), "--src", str(src_root)],
                   check=True, capture_output=True)
    pyz = ROOT / "dist" / "mercfoundry.pyz"
    hang = ROOT / "tools" / "hangsnap" / "out" / "hangsnap.exe"

    # The build cache (mercfoundry/buildcache.py) filled for these mods, in
    # foundry/cache: the test PC's first launch then reuses the slow steps'
    # results (textures, compression) instead of making them all again. Its
    # keys include the toolkit's source, so they match the packaged pyz.
    # 0.525: and the build itself, "Foundry Mods", made from exactly the files
    # the package carries (staged) by the packaged toolkit, kept in a private
    # package: the test PC's sync uses it when the toolkit, its game archives
    # and every source file match by content (sync.package_build), else
    # rebuilds. Never in a public one (it holds what was made from the game's data).
    from mercfoundry import sync as _sync
    import tempfile as _tf2
    snap = _snapshot(release, mods, Path(_tf2.mkdtemp(prefix="foundry-snapshot-")))
    snap_of = {m: snap / m for m in mods}
    sources = [snap_of.get(m, release / "mods" / m) for m in loader
               if m != BUILT_MOD and _sync.is_source(release / "mods" / m)]
    packaged = None
    if sources and not public:      # the cache holds what was made from the game's data
        import os
        import shutil
        import tempfile
        env = dict(os.environ, MERCFOUNDRY_CACHE=str(release / "foundry" / "cache"))
        stage = Path(tempfile.mkdtemp(prefix="foundry-packaged-"))
        for s_ in sources:
            _stage(s_, stage / "mods" / s_.name)
        r = subprocess.run([sys.executable, "-c", PACKAGED_BUILD, str(_sync.retail_data(release)),
                            str(stage / "out"), str(pyz)] + [str(stage / "mods" / s_.name) for s_ in sources],
                           cwd=src_root, env=env, capture_output=True, text=True)
        line = next((l.strip() for l in r.stdout.splitlines() if "build cache:" in l), "")
        print(f"cache for the first launch: {line or 'not filled (the build failed: ' + (r.stdout + r.stderr)[-400:] + ')'}")
        cid = next((l.split()[-1] for l in r.stdout.splitlines() if l.startswith("packaged build ")), None)
        if r.returncode == 0 and cid and not args.no_packaged_build:
            packaged = stage / "out"
            print(f"packaged build {cid}: the test PC uses it when its sources match")
            if BUILT_MOD not in loader:
                loader.append(BUILT_MOD)
        elif not args.no_packaged_build:
            print("no packaged build (the build failed): the test PC builds the mods")

    pinned = {}                     # root file name -> bytes, in place of the Release folder's
    if args.exe:
        src = Path(args.exe)
        if src.suffix.lower() == ".zip":
            with zipfile.ZipFile(src) as old:
                for f in ("mercenaries_recomp.exe", "mercenaries_recomp.map"):
                    hit = [n for n in old.namelist() if n.split("/")[-1] == f]
                    if hit:
                        pinned[f] = old.read(hit[0])
        else:
            pinned["mercenaries_recomp.exe"] = src.read_bytes()
            if src.with_suffix(".map").is_file():
                pinned["mercenaries_recomp.map"] = src.with_suffix(".map").read_bytes()
        if "mercenaries_recomp.exe" not in pinned:
            sys.exit(f"no mercenaries_recomp.exe in {src}")
    exe_bytes = pinned.get("mercenaries_recomp.exe") or (release / "mercenaries_recomp.exe").read_bytes()
    exe_hash = hashlib.sha256(exe_bytes).hexdigest()
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M")
    name = f"Mercenaries-Foundry-Playtest-{__version__}-{stamp}" + (f"-{args.tag}" if args.tag else "")
    if public:
        name = f"Mercenaries-Foundry-{__version__}-win64" + (f"-{args.tag}" if args.tag else "")
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"{name}.zip"
    top = "Mercenaries Foundry Playtest"
    readme = README.format(name=name, rule="=" * (31 + len(name)), version=__version__, exe_hash=exe_hash,
                           mods=", ".join(mods) or "(none)")
    if public:
        top = "Mercenaries Foundry"
        port = ROOT / "external" / "Mercenaries-Recompiled"
        port_commit = subprocess.run(["git", "-C", str(port), "rev-parse", "HEAD"], capture_output=True,
                                     text=True).stdout.strip() or "(unknown)"
        dirty = subprocess.run(["git", "-C", str(port), "status", "--porcelain", "--untracked-files=no"],
                               capture_output=True, text=True).stdout.strip()
        if dirty:
            print("warning: the port has uncommitted changes; the exe may not match the published source",
                  file=sys.stderr)
        title = f"Mercenaries Foundry {__version__} for Mercenaries Recompiled (Windows x64)"
        readme = PUBLIC_README.format(version=__version__, rule="=" * len(title), repo=REPO, port_repo=PORT_REPO,
                                      port_commit=port_commit)
    if args.exe:
        readme = readme.replace("Mods: ", f"Game exe pinned from {Path(args.exe).name}\nMods: ", 1)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        if not (release / "Foundry Editor.cmd").is_file():      # the editor's starter, from packaging/
            z.write(ROOT / "packaging" / "Foundry Editor.cmd", f"{top}/Foundry Editor.cmd")
        for f in ROOT_FILES:
            if public and f in PUBLIC_SKIP_ROOT:
                continue
            if f in pinned:
                z.writestr(f"{top}/{f}", pinned[f])
            elif f == "foundry-sync.cmd" and (release / f).is_file():
                # an older toolkit's hook gains --ask (a build with crash risks
                # asks before the game starts)
                hook = (release / f).read_text(encoding="ascii", errors="replace")
                if "--ask" not in hook:
                    hook = hook.replace(" --enable ", " --enable --ask ", 1)
                z.writestr(f"{top}/{f}", hook)
            elif (release / f).is_file():
                z.write(release / f, f"{top}/{f}")
        for p in sorted(release.glob("*.dll")):
            z.write(p, f"{top}/{p.name}")
        for d in ROOT_DIRS:
            if (release / d).is_dir():
                _add_tree(z, release / d, f"{top}/{d}")
        foundry = release / "foundry"
        for p in sorted(foundry.rglob("*")):
            rel = p.relative_to(foundry).as_posix()
            if p.is_file() and rel != "mercfoundry.pyz" and ".bak" not in p.name \
                    and not (public and (rel.split("/")[0] == "cache" or rel == "README.txt")):
                z.write(p, f"{top}/foundry/{rel}")
        z.write(pyz, f"{top}/foundry/mercfoundry.pyz")
        if hang.is_file():
            z.write(hang, f"{top}/foundry/hangsnap.exe")
        for m in ("functions.json", "manual.json"):
            z.write(ROOT / "map" / m, f"{top}/foundry/map/{m}")
        for m in mods:
            # the mod's files, listed: unzipped over an older package, the
            # launcher's sync moves the files a mod no longer has (deleted
            # since) to foundry-trash before building it
            files = _add_tree(z, snap_of[m], f"{top}/mods/{m}",
                              skip=PUBLIC_SKIP_MOD if public else ())
            import json
            z.writestr(f"{top}/mods/{m}/{PACKAGE_LIST}",
                       json.dumps({"package": name, "files": files}, indent=0) + "\n")
        if packaged is not None:
            if public:          # (never: it's only made for private packages)
                sys.exit("refusing to put the packaged build in a public package")
            _add_tree(z, packaged, f"{top}/mods/{BUILT_MOD}")
        z.writestr(f"{top}/mod-loader.ini", loader_ini(loader))
        z.writestr(f"{top}/Freeze-Snapshot.cmd", FREEZE.replace("\n", "\r\n"))
        z.writestr(f"{top}/Collect-Logs.cmd", COLLECT.replace("\n", "\r\n"))
        if public:
            z.writestr(f"{top}/README.txt", readme.replace("\n", "\r\n"))
            z.write(ROOT / "LICENSE", f"{top}/LICENSE-Foundry.txt")
            _add_tree(z, ROOT / "examples" / "faster-humvee", f"{top}/examples/faster-humvee")
        else:
            z.writestr(f"{top}/README-PLAYTEST.txt", readme.replace("\n", "\r\n"))
        z.writestr(f"{top}/Foundry Logs/README.txt",
                   "Collect-Logs.cmd and Freeze-Snapshot.cmd put zips here. Send the newest one.\r\n")
    print(f"wrote {path} ({path.stat().st_size / 1048576:.0f} MB)")
    print(f"mods: {', '.join(mods)}" + (f"; and {BUILT_MOD}, built (used when its sources match)" if packaged else ""))
    import shutil
    if packaged is not None:
        shutil.rmtree(packaged.parent, ignore_errors=True)
    shutil.rmtree(snap, ignore_errors=True)
    if args.exe:
        print(f"game exe pinned from {args.exe} (sha256 {exe_hash[:8]})")
    if not hang.is_file():
        print("note: tools/hangsnap/out/hangsnap.exe not built; Freeze-Snapshot.cmd won't work", file=sys.stderr)


if __name__ == "__main__":
    main()
