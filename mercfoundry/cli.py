"""Command line: python -m mercfoundry <command> ..."""
import argparse
import collections
import sys
from pathlib import Path

from . import dsk, names as namelib, ucfb, verify
from .hashing import NameBook, name_hash, type_book


def _names(args) -> NameBook:
    book = NameBook()
    for path in getattr(args, "names", None) or []:
        book.add_many(Path(path).read_text(encoding="utf-8").splitlines())
    return book


def cmd_info(args):
    arc = dsk.Archive(args.archive)
    types = type_book()
    print(f"{arc.path.name}: {arc.count} records, extra word {arc.extra:#x}, "
          f"tail {arc.tail_kind()} ({arc.tail_size} bytes)")
    counts = collections.Counter(r.kind for r in arc.records)
    sizes = collections.Counter()
    for r in arc.records:
        sizes[r.kind] += r.size
    guesses = namelib.guess_types(k for k in counts if not types.get(k))
    for kind, n in counts.most_common():
        shown = types.get(kind) or (f"{guesses[kind]}?" if kind in guesses else f"{kind:08X}")
        print(f"  {shown:>10}  {n:6d} records  {sizes[kind]:12,d} bytes")
    if guesses:
        print("  (? = name guessed from its hash; check the records before trusting it)")


def cmd_list(args):
    arc = dsk.Archive(args.archive)
    names = _names(args)
    dsk.collect_names(arc, names)
    types = type_book()
    want = None
    if args.type:
        want = int(args.type, 16) if all(c in "0123456789abcdefABCDEF" for c in args.type) and len(args.type) == 8 else name_hash(args.type)
    guesses = namelib.guess_types({r.kind for r in arc.records})
    for r in arc.records:
        if want is not None and r.kind != want:
            continue
        kind = types.get(r.kind) or (f"{guesses[r.kind]}?" if r.kind in guesses else f"{r.kind:08X}")
        print(f"{r.index:5d}  {r.key:08X}  {kind:>10}  {r.size:10d}  {names.get(r.key) or ''}")


def cmd_extract(args):
    if args.textures and not args.decode:
        sys.exit("--textures needs --decode")
    if args.textures is True:
        print("decoding all textures; this can take a few minutes for streamed.dsk")
    m = dsk.extract(args.archive, args.out, _names(args), decode=args.decode, textures=args.textures)
    named = sum(1 for e in m["records"] if e["name"])
    print(f"extracted {len(m['records'])} records ({named} named) to {args.out}")
    if args.decode:
        done = sum(1 for e in m["records"] if e.get("decoded"))
        failed = [e for e in m["records"] if e.get("decode_error")]
        print(f"decoded {done} records into {args.out}/decoded")
        for e in failed[:10]:
            print(f"  could not decode {e['file']}: {e['decode_error']}")
        if len(failed) > 10:
            print(f"  ...and {len(failed) - 10} more (see manifest.json)")


def cmd_rebuild(args):
    changed = dsk.rebuild(args.folder)
    for f in changed:
        print(f"rebuilt {f}")
    print(f"{len(changed)} records rebuilt from decoded files")


def cmd_pack(args):
    if not args.no_rebuild:
        for f in dsk.rebuild(args.folder):
            print(f"rebuilt {f}")
    n = dsk.pack(args.folder, args.out)
    print(f"packed {n} records into {args.out}")


def cmd_diff(args):
    types = type_book()
    names = _names(args)
    for path in (args.a, args.b):
        dsk.collect_names(dsk.Archive(path), names)
    added, removed, changed = dsk.diff(args.a, args.b)
    for tag, rows in (("+", added), ("-", removed), ("~", changed)):
        for r in rows:
            print(f"{tag} {r.key:08X} {dsk.label(types, r.kind):>10} {names.get(r.key) or ''}")
    print(f"{len(added)} added, {len(removed)} removed, {len(changed)} changed")


def cmd_tree(args):
    arc = dsk.Archive(args.archive)
    names = _names(args)
    dsk.collect_names(arc, names)
    target = args.record
    for r in arc.records:
        if target.isdigit() and int(target) == r.index or \
           names.get(r.key) == target or f"{r.key:08X}" == target.upper():
            print("\n".join(ucfb.dump(ucfb.parse(arc.read(r)))))
            return
    sys.exit(f"record not found: {target}")


def cmd_verify(args):
    archives = verify.find_archives(args.target)
    if not archives:
        sys.exit(f"no .dsk archives found in {args.target}")
    bad = 0
    for path in archives:
        rep = verify.verify_archive(path)
        checked = ", ".join(f"{n} {label}" for label, n in sorted(rep.checked.items())) or "no decodable records"
        status = "OK" if rep.ok else "FAIL"
        print(f"{status}  {rep.archive}: {rep.records} records, layout {'ok' if rep.layout_ok else 'DIFFERS'}; checked {checked}")
        for index, label, error in rep.failures:
            print(f"      record {index} ({label}): {error}")
        bad += not rep.ok
    print(f"{len(archives) - bad} of {len(archives)} archives verified")
    sys.exit(1 if bad else 0)


def cmd_names(args):
    wanted = None
    if args.match:
        wanted = set()
        for path in args.match:
            for r in dsk.Archive(path).records:
                wanted.update((r.key, r.kind))
    book = namelib.harvest(args.sources, wanted)
    n = namelib.write(book, args.out)
    if wanted is not None:
        print(f"{n} names match {len(book)} of {len(wanted)} hashes in the given archives")
    else:
        print(f"{n} candidate names")
    print(f"wrote {args.out}; use it with --names")


def _data_archives(target):
    p = Path(target)
    paths = sorted(p.glob("*.dsk")) if p.is_dir() else [p]
    # Prefer locked over streamed when a model is in both.
    paths.sort(key=lambda q: (q.name.lower() != "locked.dsk", q.name.lower()))
    return [dsk.Archive(q) for q in paths]


def cmd_model(args):
    from . import model
    arcs = _data_archives(args.data)
    try:
        records = model.find(arcs, args.name)
    except KeyError:
        sys.exit(f"no model named {args.name!r}; list them with: list <archive> --type Model")
    m = model.decode(*records)
    names = _names(args)
    for arc in arcs:
        dsk.collect_names(arc, names)
    lods = m.lods()
    lod = args.lod if args.lod is not None else (lods[0] if lods else 0)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    tex_name = lambda h: names.get(h) or f"{h:08X}"
    obj, mtl = model.to_obj(m, lod, tex_name, args.damaged)
    (out / f"{m.name}.obj").write_text(obj, encoding="utf-8")
    (out / f"{m.name}.mtl").write_text(mtl, encoding="utf-8")
    pieces = m.at_lod(lod, args.damaged)
    tris = sum(len(p.triangles) for p in pieces)
    print(f"{m.name}: {len(m.joints)} joints, {len(m.pieces)} pieces, detail levels {lods}")
    print(f"wrote {out / (m.name + '.obj')} (level {lod}: {len(pieces)} pieces, {tris} triangles)")
    # the preview's wheels: --wheels <model>, else <name>_wheel when the data
    # has one and the model has wheel joints (a vehicle's own wheel model,
    # drawn by the game at each wheel_* joint; shop pictures showed none)
    wheel = None
    if args.preview and getattr(args, "wheels", None) != "none":
        offsets = model.wheel_offsets(m)
        wname = getattr(args, "wheels", None) or f"{m.name}_wheel"
        if offsets:
            try:
                wm = model.decode(*model.find(arcs, wname))
                wl = wm.lods()
                wheel = (wm, wl[0] if wl else 0, offsets)
                print(f"preview: {wname} drawn at {len(offsets)} wheel joints")
            except KeyError:
                if getattr(args, "wheels", None):
                    sys.exit(f"no wheel model named {wname!r}")
    textures, png_files = {}, {}
    if not args.no_textures:
        from . import texture
        wanted = {p.texture for p in pieces}
        if wheel:
            wanted |= {p.texture for p in wheel[0].at_lod(wheel[1])}
        for arc in arcs:
            with arc.path.open("rb") as f:
                for r in arc.records:
                    if r.kind == texture.TEXTURE and r.key in wanted and r.key not in textures:
                        f.seek(r.offset)
                        try:
                            t = texture.decode(f.read(r.size))
                            textures[r.key] = t.rgba()
                            w, h, px = textures[r.key]
                            from . import png as pngmod
                            png_files[r.key] = (pngmod.encode(w, h, px, 4),
                                                any(px[i] < 255 for i in range(3, len(px), 4)))
                            (out / f"{tex_name(r.key)}.png").write_bytes(png_files[r.key][0])
                        except ValueError as err:
                            print(f"  skipped texture {tex_name(r.key)}: {err}")
        missing = len(wanted - set(textures))
        print(f"wrote {len(textures)} textures" + (f" ({missing} not found)" if missing else ""))
    if args.glb:
        from . import gltf, gltf_check
        anims = []
        if args.anim:
            import fnmatch
            from . import animation
            for arc in arcs:
                with arc.path.open("rb") as f:
                    for r in arc.records:
                        if r.kind != animation.ANIMATION:
                            continue
                        f.seek(r.offset)
                        rec = f.read(r.size)
                        aname = ucfb.record_name(rec) or f"{r.key:08X}"
                        if any(fnmatch.fnmatchcase(aname.lower(), pat.lower()) for pat in args.anim):
                            anims.append(animation.decode(rec))
            joints = {j.name.lower() for j in m.joints}
            fitting = [a for a in anims if sum(t.joint.lower() in joints for t in a.tracks) >= len(a.tracks) // 2]
            if len(fitting) < len(anims):
                print(f"  skipped {len(anims) - len(fitting)} animations that don't fit this skeleton")
            anims = fitting
        data = gltf.export(m, lod, args.damaged, png_files, tex_name, anims, args.in_place)
        gltf_check.check(data, m, lod, args.damaged)
        path = out / f"{m.name}.glb"
        path.write_bytes(data)
        print(f"wrote {path} (glTF with {len(m.joints)} joints"
              + (", skinned" if any(p.bones for p in pieces) else "")
              + (", textures embedded" if png_files else "")
              + (f", {len(anims)} animations" if anims else "") + ")")
    if args.preview:
        png = out / f"{m.name}_preview.png"
        png.write_bytes(model.preview_png(m, lod, damaged=args.damaged, textures=textures,
                                          extra=[wheel] if wheel else None))
        print(f"wrote {png}")
    if args.collision:
        boxes = sum(len(s.boxes) for s in m.collision)
        meshes = sum(1 for s in m.collision if s.is_mesh)
        print(f"collision: {len(m.collision)} shapes ({boxes} boxes, {meshes} meshes)")
        if m.collision:
            png = out / f"{m.name}_collision.png"
            png.write_bytes(model.preview_png(m, lod, collision=True))
            print(f"wrote {png}")


def cmd_model_import(args):
    from . import model_import
    src = Path(args.obj)
    text = src if src.suffix.lower() in (".glb", ".gltf") else src.read_text(encoding="utf-8", errors="replace")
    try:
        # Material names are texture names; their hash is the texture key.
        results = model_import.import_into_folders(args.folders, args.name, text, args.lod, args.damaged,
                                                   collision=not args.no_collision)
    except KeyError as err:
        sys.exit(str(err.args[0]))
    for folder, r in results:
        if not r.changed:
            print(f"{folder}: no changes ({r.unchanged} pieces unchanged)")
            continue
        print(f"{folder}: {len(r.edited)} pieces edited, {len(r.added)} added, {len(r.removed)} removed, "
              f"{r.unchanged} unchanged" + ("; quantization box grew" if r.box_grew else "")
              + (f"; {r.collision_boxes} collision boxes added" if r.collision_boxes else "")
              + (f"; {r.collision_boxes_moved} collision boxes moved with edited pieces" if r.collision_boxes_moved else ""))
        for w in r.warnings:
            print(f"  warning: {w}")
    print("now run pack on each folder")


def cmd_mod_new(args):
    from . import modbuild
    folder = modbuild.new_project(args.folder, args.name)
    print(f"created mod project {folder}; see its README.md")


def cmd_mod_sim(args):
    """mod sim: gamesim.round_trip on a build's scripts."""
    import time
    from .gamesim import built_scripts, round_trip, side_contracts
    t0 = time.time()
    scripts = built_scripts(args.out)
    problems, report = round_trip(scripts, args.map.lower())
    p2, r2 = side_contracts(scripts, args.map.lower())
    problems, report = problems + p2, report + r2
    for line in report:
        print(line)
    for p in problems:
        print("problem:", p)
    print(f"(sim took {time.time() - t0:.1f} s)")
    print("no problems" if not problems else f"{len(problems)} problem(s)")
    return 1 if problems else 0


def cmd_mod_check(args):
    """0.568: mod check: the build, then the checks side by side (test-contracts,
    the sim, the mod's own --tool scripts), each one's output in a fixed order
    with its wall time; exits 1 if any stage fails."""
    import os
    import shlex
    import subprocess
    import time
    from concurrent.futures import ThreadPoolExecutor
    root = str(Path(__file__).resolve().parent.parent)      # the checkout, or the .pyz
    me = [sys.executable, root] if root.endswith(".pyz") else [sys.executable, "-m", "mercfoundry"]
    env = dict(os.environ)
    env["PYTHONPATH"] = root + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    folder, out = Path(args.folder).resolve(), str(Path(args.out).resolve())

    def stage(name, cmd, cwd=None):
        t0 = time.time()
        r = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True, encoding="utf-8",
                           errors="replace")
        return name, r.returncode, time.time() - t0, (r.stdout + r.stderr).rstrip()
    t_all = time.time()
    results = []
    if not args.no_build:
        results.append(stage("build", me + ["mod", "build", "--data", args.data, "--out", out, str(folder)]))
        print(f"== build ({results[0][2]:.1f} s, exit {results[0][1]})")
        print(results[0][3])
        if results[0][1] != 0 or not results[0][3].rstrip().endswith("verified"):
            print(f"FAILED: the build (stopped there; {time.time() - t_all:.1f} s)")
            return 1
    checks = [("test-contracts", me + ["mod", "test-contracts", out]
               + (["--all"] if args.all else []) + (["--jobs", str(args.jobs)] if args.jobs else []), None)]
    if args.map:
        checks.append(("sim", me + ["mod", "sim", "--map", args.map, out], None))
    for t in args.tool or []:
        parts = shlex.split(t.replace("{out}", out).replace("{data}", args.data or ""), posix=False)
        parts = [p.strip('"') for p in parts]
        if parts and parts[0].endswith(".py"):
            parts = [sys.executable] + parts
        checks.append((t.split()[0].split("/")[-1].split("\\")[-1], parts, str(folder)))
    with ThreadPoolExecutor(max_workers=len(checks)) as ex:
        futs = [ex.submit(stage, *c) for c in checks]
        for f in futs:                          # in the order given, whatever finishes first
            name, rc, secs, text = f.result()
            results.append((name, rc, secs, text))
            print(f"== {name} ({secs:.1f} s, exit {rc})")
            print(text)
    print("== stage times: " + ", ".join(f"{n} {s:.1f} s" for n, _, s, _ in results)
          + f"; all {time.time() - t_all:.1f} s")
    failed = [n for n, rc, _, _ in results if rc != 0]
    print("all checks passed" if not failed else "FAILED: " + ", ".join(failed))
    return 1 if failed else 0


def cmd_mod_test_contracts(args):
    """mod test-contracts: contracttest.run on a build."""
    from .contracttest import run
    import os
    import time
    t0 = time.time()
    jobs = args.jobs if args.jobs is not None else min(8, os.cpu_count() or 1)
    bad, lines = run(args.out, retail=args.retail, only=args.only, map_=(args.map or "").lower() or None,
                     verbose=args.verbose, stall_drops=args.stall_drops, use_cache=not args.all, jobs=jobs)
    for line in lines:
        print(line)
    print(f"(test-contracts took {time.time() - t0:.1f} s, {jobs} worker(s))")
    print("all contracts ok" if not bad else f"{bad} contract(s) with problems")
    return 1 if bad else 0


def cmd_mod_build(args):
    import time
    from . import buildcache, modbuild, verify as verifier
    t0 = time.time()
    buildcache.configure(buildcache.default_folder())
    try:
        result = modbuild.build(args.folder, args.data, args.out,
                                name=None if len(args.folder) == 1 else Path(args.out).name)
    except (ValueError, KeyError, FileNotFoundError, PermissionError) as err:
        sys.exit(f"build failed: {err}")
    buildcache.prune()
    print(f"  {buildcache.summary()}")
    for line in result.changes:
        print(f"  {line}")
    for w in result.warnings:
        if w not in result.risks:
            print(f"  warning: {w}")
    for w in result.risks:
        print(f"  RISK (has crashed or frozen the game): {w}")
    if not result.written and not result.files:
        print("nothing to build: no edits change the game")
        return
    print(f"wrote {', '.join(result.written + result.files)} to {args.out}")
    bad = 0
    for name in result.written:
        rep = verifier.verify_archive(Path(args.out) / name, only=result.records.get(name))
        bad += not rep.ok
        for index, label, error in rep.failures:
            print(f"  verify {name} record {index} ({label}): {error}")
    print(f"(build took {time.time() - t0:.1f} s)")
    print("verified" if not bad else "verification FAILED")
    if bad:
        sys.exit(1)


def cmd_mod_pack(args):
    from . import modpack
    try:
        report = modpack.pack(args.folder, args.out, args.data)
    except (ValueError, FileNotFoundError) as err:
        sys.exit(f"pack failed: {err}")
    for line in report["converted"]:
        print(f"  {line}")
    for line in report["dropped"]:
        print(f"  dropped {line}")
    for w in report["warnings"]:
        print(f"  warning: {w}")
    print(f"wrote {args.out}")
    if args.check:
        problems = modpack.check(args.folder, args.out, args.data)
        print("check: the packed mod builds the same" if not problems else "check FAILED: " + "; ".join(problems))
        if problems:
            sys.exit(1)


def cmd_mod_sync(args):
    from . import sync, verify as verifier
    ask = args.ask
    try:
        if args.install_hook:
            print(f"wrote {sync.install_hook(Path(args.game))}")
        elif sys.argv and sys.argv[0].lower().endswith(".pyz") and sync.hook_is_old(Path(args.game)):
            # an older toolkit's hook (this run is most likely it): bring it up
            # to date, and ask as the new one will
            print(f"updated {sync.install_hook(Path(args.game))}")
            ask = ask or args.enable
        res = sync.sync(args.game, args.data, args.force, args.enable or args.install_hook)
    except (ValueError, KeyError, FileNotFoundError, PermissionError) as err:
        sys.exit(f"sync failed: {err}")
    if not res.sources:
        print("no enabled source mods" + (f"; removed mods/{sync.OUTPUT}" if res.removed else ""))
        for n in res.notes:
            print(f"note: {n}")
        return
    print(f"source mods, in load order: {', '.join(res.sources)}")
    if res.up_to_date:
        print(f"mods/{sync.OUTPUT} is up to date")
    else:
        for line in res.build.changes:
            print(f"  {line}")
        for w in res.build.warnings:
            if w not in res.build.risks:
                print(f"  warning: {w}")
        for w in res.build.risks:
            print(f"  RISK (has crashed or frozen the game): {w}")
        out = Path(args.game) / "mods" / sync.OUTPUT
        bad = 0
        for name in res.build.written:
            rep = verifier.verify_archive(out / name, only=res.build.records.get(name))
            bad += not rep.ok
            for index, label, error in rep.failures:
                print(f"  verify {name} record {index} ({label}): {error}")
        print(f"wrote mods/{sync.OUTPUT}" + (" (verified)" if not bad else " (verification FAILED)"))
        if bad:
            sys.exit(1)
    for n in res.notes:
        print(f"note: {n}")
    if res.up_to_date and res.risks:
        for w in res.risks:
            print(f"  RISK (has crashed or frozen the game): {w}")
    if ask and res.risks and not res.risks_accepted:
        if not sync.ask_to_launch(res.risks):
            print("launch cancelled: the mods' risks above were shown and the launch was declined")
            sys.exit(2)
        sync.accept_risks(Path(args.game))
        print("launching with the risks above (asked; not asked again until the mods change)")


def cmd_edit(args):
    from .editor import picker, server
    from . import buildcache
    # 0.432: the build's disk cache, as `mod build` keeps it (the editor builds
    # the mods' ground: compressed textures and models it can reuse)
    buildcache.configure(buildcache.default_folder())
    folder = Path(args.folder) if args.folder else None
    if folder is not None and not folder.is_dir():
        sys.exit(f"{folder} is not a folder (make one with: mod new {folder})")
    # the game folder: given, else the one the mod is in (<game>/mods/<mod>),
    # else the one this toolkit is installed in, else the current one
    game = picker.find_game(args.game or (folder.resolve().parent.parent if folder else None))
    data = Path(args.data) if args.data else picker.find_data(game)
    if data is None or not Path(data).is_dir():
        if game is not None and not args.data:
            # the package unzipped, but the launcher hasn't set up the game yet
            sys.exit(f"The game's files aren't set up in {game} yet. Run \"Mercenaries Recompiled.exe\" once and "
                     "pick your Mercenaries ISO (it extracts the game data), then start the editor again.")
        sys.exit("no game data found: give --data <...\\DATAxbox> or --game <the game folder>")
    if folder is None and game is None:
        sys.exit("no game folder found: give a mod folder, or --game <folder with mods\\ and game_files\\>")
    server.serve(folder, data, args.port, not args.no_browser, game=game)


def cmd_texture(args):
    from . import texture
    arcs = _data_archives(args.data)
    try:
        t = texture.decode(texture.find(arcs, args.name))
    except KeyError:
        sys.exit(f"no texture named {args.name!r}; list them with: list <archive> --type Texture")
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    base = t.name or args.name
    for face in range(t.faces):
        path = out / (f"{base}.png" if t.faces == 1 else f"{base}_face{face}.png")
        path.write_bytes(t.to_png(args.mip, face))
        print(f"wrote {path}")
    print(f"{base}: {t.width}x{t.height} {t.format_name}, {t.mips} mip levels" + (", cube map" if t.faces == 6 else ""))


def cmd_find(args):
    import json as _json
    from . import find
    arcs = _data_archives(args.data)
    near = args.near
    if args.near_name:
        spots = find.locate(arcs, args.near_name, args.layer if args.layer and "*" not in args.layer else None)
        if not spots:
            sys.exit(f"no object named {args.near_name!r}")
        layer, near = spots[0]
        if len(spots) > 1:
            others = ", ".join(l for l, _ in spots[1:])
            print(f"note: {args.near_name} is in several layers; using {layer} (also in {others}; pick with --layer)")
    props = []
    for p in args.property or []:
        key, _, value = p.partition("=")
        props.append((key, value if "=" in p else None))
    radius = args.radius if args.radius is not None else (50.0 if near is not None else None)
    if args.layout:
        names = NameBook()
        for path in getattr(args, "names", None) or []:
            names.add_many(Path(path).read_text(encoding="utf-8").splitlines())
        for arc in arcs:
            dsk.collect_names(arc, names)
        layer_names = {k: n for k, n in names.items()}
        hits = find.search_layout(arcs, layer_names, args.name, args.layer, near, radius, args.limit)
        for h in hits:
            dist = f"{h['distance']:7.1f}m " if "distance" in h else ""
            first = " ".join(f"{v:9.2f}" for v in h["points"][0]) if h["points"] else ""
            print(f"{dist}{h['layer']:<30} {h['kind']:<10} {h['item']:<9} {h['name'] or '-':<28} "
                  f"{len(h['points']):4d} pts  {first}")
        print(f"{len(hits)} items")
        return
    hits = find.search(arcs, args.name, args.model, args.layer, near, radius, props, args.limit)
    if args.json or args.rule:
        out = []
        for h in hits:
            if args.rule:
                out.append(find.rule_for(h))
            else:
                h = dict(h)
                h["yaw"] = find.yaw(h["rotation"])
                out.append(h)
        if args.rule:
            print("[\n" + ",\n".join(" " + _json.dumps(r) for r in out) + "\n]")
        else:
            print(_json.dumps(out, indent=1))
        return
    for h in hits:
        pos = " ".join(f"{v:9.2f}" for v in h["position"]) if h["position"] else " " * 29 + "-"
        yaw = find.yaw(h["rotation"])
        dist = f"{h['distance']:7.1f}m " if "distance" in h else ""
        print(f"{dist}{h['layer']:<28} {h['model']:<34} {h['name'] or '-':<28} {pos}"
              + (f"  yaw {yaw:6.1f}" if yaw is not None else ""))
    print(f"{len(hits)} objects" + (" (limit reached)" if args.limit and len(hits) == args.limit else ""))


def cmd_animtable(args):
    import json as _json
    from . import animtable
    arcs = _data_archives(args.data)
    key = name_hash(args.name)
    for arc in arcs:
        for r in arc.records:
            if r.key == key and r.kind == animtable.ANIMTABLE:
                doc = animtable.to_json(arc.read(r))
                out = Path(args.out)
                out.mkdir(parents=True, exist_ok=True)
                path = out / f"{args.name}.json"
                path.write_text(_json.dumps(doc, indent=1) + "\n", encoding="utf-8")
                entries = sum(len(s["entries"]) for s in doc["sets"])
                print(f"wrote {path} ({len(doc['sets'])} sets, {entries} entries, "
                      f"{len(doc['variants'])} variants" + (f"; falls back to {doc['fallback']}" if doc.get("fallback") else "") + ")")
                return
    sys.exit(f"no animation table named {args.name!r}")


def cmd_briefing_clips(args):
    import json as _json
    from . import briefingclips
    doc = briefingclips.survey(_data_archives(args.data), args.model or ())
    if args.out:
        Path(args.out).write_text(_json.dumps(doc, indent=1) + "\n", encoding="utf-8")
        print(f"wrote {args.out}")
    for layer, rows in doc["layers"].items():
        print(f"{layer}: {len(rows)} clip{'s' if len(rows) != 1 else ''}")
        for r in rows:
            fits = f"; fits {', '.join(r['fits'])}" if r["fits"] else ""
            print(f"  {r['clip']}  {r['seconds']} s, skeleton {r['skeleton']}{fits}")
    for sid, sk in doc["skeletons"].items():
        print(f"skeleton {sid}: {sk['joints']} joints ({', '.join(sk['names'][:6])}...)")


def cmd_layout(args):
    from . import aidata
    arcs = _data_archives(args.data)
    key = name_hash(args.layer)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    wrote = 0
    for arc in arcs:
        with arc.path.open("rb") as f:
            for r in arc.records:
                if r.key != key:
                    continue
                kind = aidata.KINDS.get(r.kind) or ("list" if r.kind == aidata.LIST else None)
                if not kind:
                    continue
                f.seek(r.offset)
                data = f.read(r.size)
                if kind == "list":
                    path = out / f"{args.layer}.list.txt"
                    path.write_bytes(data)
                else:
                    doc = aidata.to_json(data, kind)
                    if not any(True for _ in aidata.items(doc)):
                        continue  # empty for this layer
                    path = out / f"{args.layer}.{kind}.json"
                    import json as _json
                    path.write_text(_json.dumps(doc, indent=1) + "\n", encoding="utf-8")
                print(f"wrote {path}")
                wrote += 1
    if not wrote:
        sys.exit(f"no path, boundary, region, encounter or list data for layer {args.layer!r}")
    print("copy the files you edit into a mod's layout/ folder")


def cmd_unpack_iso(args):
    from . import xiso
    n = xiso.extract(args.image, args.out)
    print(f"extracted {n} files to {args.out}")


PORT_ANALYSIS = "external/Mercenaries-Recompiled/ports/mercenaries/analysis/disasm"


def cmd_funcmap(args):
    import json as _json
    from . import funcmap
    if args.map_cmd == "build":
        doc = funcmap.build(args.xbe, args.analysis, args.manual)
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(_json.dumps(doc, indent=1) + "\n", encoding="utf-8")
        c = doc["counts"]
        print(f"wrote {out}: {c['named']} named functions ({c['lua_commands']} script commands, "
              f"{c['manual']} hand-curated), {c['with_file']} with a source file "
              f"({c['file_direct']} direct), {c['derived']} named after their script command, "
              f"{c['globals']} globals, {c['structures']} structures")
        if doc.get("unclassified_tables"):
            print("  new Lua tables to classify:", ", ".join(doc["unclassified_tables"]))
        return
    if args.map_cmd == "sampler-setup":
        from . import funcprofile
        line = funcprofile.write_handoff(args.game)
        print(line)
        if "sampler off" in line:
            sys.exit(1)
        return
    if not Path(args.map).exists():
        sys.exit(f"{args.map} not found; run `funcmap build` first")
    doc = funcmap.load(args.map)
    if args.map_cmd == "profile":
        return cmd_funcmap_profile(args, doc)
    if args.map_cmd == "find":
        hits = funcmap.find(doc, args.text)
        for e in hits[:args.limit]:
            extra = f"  [{e['file']}]" if e.get("file") else ""
            print(f"{e['address']}  {' / '.join(e.get('names', [])) or '(unnamed)'}{extra}")
        if len(hits) > args.limit:
            print(f"... {len(hits) - args.limit} more (use --limit)")
        if not hits:
            print("no matches")
    elif args.map_cmd == "show":
        lines = funcmap.show(doc, args.what, args.analysis if Path(args.analysis).exists() else None)
        if not lines:
            sys.exit(f"no function named {args.what!r}")
        print("\n".join(lines))
    elif args.map_cmd == "header":
        Path(args.out).write_text(funcmap.header(doc), encoding="utf-8")
        print(f"wrote {args.out}")
    elif args.map_cmd == "names":
        Path(args.out).write_text(_json.dumps(funcmap.ghidra_names(doc), indent=1) + "\n", encoding="utf-8")
        print(f"wrote {args.out} ({len(funcmap.ghidra_names(doc))} names, the port's ghidra_names.json format)")


def cmd_funcmap_profile(args, doc):
    from . import funcmap, funcprofile
    files = []
    for f in args.files:
        p = Path(f)
        files += sorted(p.glob("*.tsv")) if p.is_dir() else [p]
    if not files:
        sys.exit("no sample files")
    try:
        samples = funcprofile.read_samples(files)
    except (OSError, ValueError) as err:
        sys.exit(f"profile: {err}")
    if args.labels or not args.label:
        for lab in sorted(samples, key=lambda k: -sum(samples[k].values())):
            c = samples[lab]
            print(f"{lab}: {sum(c.values()):,} samples, {len(c):,} addresses")
        if not args.label:
            return
    analysis = funcprofile.load_analysis(args.analysis)
    xbe = None
    if args.xbe and Path(args.xbe).exists():
        xbe = funcmap.Xbe(args.xbe)
    describer = funcprofile.Describer(doc, analysis, xbe)
    try:
        rows, n_mine, n_theirs = funcprofile.rank(samples, args.label, args.against, args.min_count, args.only,
                                                  fold=describer.function_start if analysis else None)
    except ValueError as err:
        sys.exit(f"profile: {err}")
    against = " + ".join(args.against) if args.against else "every other label"
    for line in funcprofile.report(rows, describer, args.label, against, n_mine, n_theirs, args.limit):
        print(line)
    if not analysis:
        print(f"(no {args.analysis}/functions.json: callers and callees not shown)")
    if xbe is None:
        print(f"(no {args.xbe}: sections from the analysis, if any)")


PORT_GEN = "external/Mercenaries-Recompiled/ports/mercenaries/src/recomp/gen"


def cmd_port_hooks(args):
    from . import funcmap, porthooks
    doc = funcmap.load(args.map)
    names = {funcmap.name_of(e): int(e["address"], 16) for e in doc["functions"] if funcmap.name_of(e)}
    if args.only:
        addresses = []
        for item in args.only:
            if item in names:
                addresses.append(names[item])
            else:
                try:
                    addresses.append(int(item, 16))
                except ValueError:
                    sys.exit(f"{item!r} is neither a mapped function name nor an address")
    else:
        addresses = porthooks.map_addresses(doc)
    hooked, missing = porthooks.apply(args.gen, addresses, remove=args.remove)
    if args.remove:
        print("removed all hook wrappers; generated code restored")
        return
    print(f"{len(hooked)} functions hookable (wrappers in {Path(args.gen) / porthooks.HOOK_FILE})")
    if missing:
        print(f"  {len(missing)} have no generated definition (the port implements them by hand): "
              + ", ".join(f"0x{a:08X}" for a in missing[:8]) + (" ..." if len(missing) > 8 else ""))
    print("now rebuild the port")


def cmd_objectnames(args):
    from . import templates
    names = templates.object_names(_data_archives(args.data))
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(names) + "\n", encoding="utf-8")
    print(f"wrote {out}: {len(names)} object names")


def cmd_templates(args):
    from . import templates
    rows = templates.collect(_data_archives(args.data))
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(templates.to_tsv(rows), encoding="utf-8")
    print(f"wrote {out}: {len(rows)} templates")


def cmd_vehicles(args):
    import json as _json
    from . import vehicles
    found = vehicles.collect(_data_archives(args.data))
    if not args.model:
        print(f"{'type':<11} {'model':<34} {'objects':>7}  display name / templates")
        for model, e in found.items():
            if e["handling"]:
                print(f"{e['type']:<11} {model:<34} {e['objects']:>7}  {e['display']}  "
                      f"({', '.join(e['templates'][:3])}{' ...' if len(e['templates']) > 3 else ''})")
        print("export one as a mod rule: vehicles DATAxbox <model> -o objects/<model>.json")
        return
    e = found.get(args.model) or next((v for k, v in found.items() if k.lower() == args.model.lower()), None)
    if not e or not e["handling"]:
        sys.exit(f"no vehicle model {args.model!r} with handling values (list them with: vehicles DATAxbox)")
    model = next(k for k, v in found.items() if v is e)
    text = _json.dumps(vehicles.rule(model, e), indent=1) + "\n"
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(text, encoding="utf-8")
        print(f"wrote {args.out}: {len(e['handling'])} handling values for {e['objects']} {model} objects")
    else:
        print(text, end="")
    if e["varies"]:
        print(f"note: copies of {model} differ in {', '.join(e['varies'])}; the rule sets them all to these values",
              file=sys.stderr)


def cmd_gis(args):
    from . import gis
    mod = Path(args.mod)
    plan = gis.load_plan(mod / "gis" / f"{args.map}.json")
    if args.action == "fetch":
        gis.fetch(plan, mod / "gis" / "cache", only=args.district)
    else:
        gis.build(plan, mod)


def cmd_terrain(args):
    import json as _json
    from . import terrain
    key = name_hash(args.name)
    for arc in _data_archives(args.data):
        for r in arc.records:
            if r.key == key and r.kind == name_hash("Terrain"):
                chunks = terrain.tern_chunks(arc.read(r))
                image, meta = terrain.heightmap_png(chunks)
                meta["terrain"] = args.name
                out = Path(args.out)
                out.mkdir(parents=True, exist_ok=True)
                (out / f"{args.name}.heights.png").write_bytes(image)
                (out / f"{args.name}.heights.json").write_text(_json.dumps(meta, indent=1) + "\n", encoding="utf-8")
                info = terrain.parse_info(chunks[b"INFO"])
                print(f"wrote {out / (args.name + '.heights.png')} ({meta['size']} x {meta['size']}, "
                      f"{meta['size'] * info['spacing']:.0f} m across, heights {info['min']:.1f} to {info['max']:.1f} m) "
                      f"and {args.name}.heights.json")
                from . import png, terrain_paint
                table = terrain_paint.layer_table(chunks)
                (out / f"{args.name}.layers.json").write_text(_json.dumps({"terrain": args.name, "layers": table}, indent=1) + "\n",
                                                             encoding="utf-8")
                w, images = terrain_paint.layer_images(chunks)
                for k, t in enumerate(table):
                    (out / terrain_paint.layer_file(args.name, k, t["texture"])).write_bytes(png.encode(w, w, images[k], 1))
                from . import terrain_decals
                decals = terrain_decals.export(chunks)
                (out / f"{args.name}.decals.json").write_text(_json.dumps(decals, indent=None, separators=(",", ":"))
                                                             .replace('{"cell"', '\n{"cell"') + "\n", encoding="utf-8")
                print(f"wrote {args.name}.decals.json ({len(decals['decals'])} decals)")
                from . import terrain_surfaces
                data_dir = Path(args.data) if Path(args.data).is_dir() else Path(args.data).parent
                levels = data_dir / "levels.ini"
                config = terrain_surfaces.level_config(levels.read_text(encoding="latin-1"), args.name) \
                    if levels.exists() else None
                if config and (data_dir / config).exists():
                    ini = (data_dir / config).read_bytes().decode("latin-1")
                    surfaces = terrain_surfaces.export(ini, [t["texture"] for t in table], decals["textures"])
                    surfaces = {"config": config.replace("\\", "/"), **surfaces}
                    (out / f"{args.name}.surfaces.json").write_text(_json.dumps(surfaces, indent=1) + "\n", encoding="utf-8")
                    print(f"wrote {args.name}.surfaces.json (surface types and effects per texture, from {config})")
                else:
                    print(f"no level uses terrain {args.name!r}, so no surfaces.json")
                print(f"wrote {args.name}.layers.json and {len(table)} ground layer images ({w} x {w}, "
                      f"{args.name}.layer00.*.png ...); a mod needs only the ones you change")
                return
    sys.exit(f"no terrain named {args.name!r} (list them with list --type Terrain)")


def cmd_sound(args):
    from . import sounds, xsb
    lib = xsb.Library(args.data)
    if not lib.sound_paths:
        sys.exit(f"no sound banks under {args.data} (it should be the DATAxbox folder)")
    if args.sound_cmd == "events":
        import csv
        events, voices = sounds.chatter_events(args.data)
        rows = sounds.chatter_rows(lib, events)
        if args.out:
            with open(args.out, "w", newline="", encoding="utf-8") as f:
                w = csv.DictWriter(f, fieldnames=list(rows[0]))
                w.writeheader()
                w.writerows(rows)
            print(f"wrote {args.out}: {len(events)} events, {len(rows)} event cues")
        else:
            for r in rows:
                print(f"{r['event']:18} {r['voice']:4} {r['cue']:22} {r['waves']!s:>2} waves  "
                      f"{r['category']} (cooldown {r['cooldown']:g} s)")
        print("voices (a template's audioSet picks its column):")
        for code, names in voices.items():
            print(f"  {code}: {len(names)} templates, e.g. {', '.join(names[:4])}")
        return
    if args.sound_cmd == "list":
        if not args.bank:
            for name in sorted(lib.sound_paths):
                sb = lib.sound_bank(name)
                print(f"{name:10} {len(sb.cues):5} cues   {lib.rel(lib.sound_paths[name])}")
            return
        try:
            sb = lib.sound_bank(args.bank)
        except KeyError:
            sys.exit(f"no sound bank {args.bank!r} (list them with: sound list <data>)")
        for cue in sb.cues:
            waves = sb.cue_waves(cue)
            parts = []
            for wbank, index in waves:
                e = lib.wave_bank(wbank).entries[index]
                parts.append(f"{wbank} #{index} {e.seconds:.1f}s" + (f" {e.name}" if e.name else ""))
            kind = sb.sounds[cue.sound].kind if cue.sound < len(sb.sounds) else "none"
            print(f"{kind:9} {args.bank}.{cue.name}: " + ("; ".join(parts) or "(plays no wave)"))
        return
    try:
        written = sounds.export(lib, args.bank, Path(args.out) / args.bank.lower(), args.cues)
    except KeyError:
        sys.exit(f"no sound bank {args.bank!r} (list them with: sound list <data>)")
    if not written:
        sys.exit("no cue by that name" if args.cues else "the bank plays no waves")
    for path in written[:20]:
        print(f"wrote {path}")
    if len(written) > 20:
        print(f"... and {len(written) - 20} more")
    print(f"{len(written)} .wav files; put edited ones in a mod's sounds/{args.bank.lower()}/ under the same names")


def cmd_test_range(args):
    from . import testrange
    try:
        height = testrange.make(args.data, args.out)
    except (OSError, StopIteration) as err:
        sys.exit(f"couldn't make the range: {err}")
    print(f"wrote {args.out}: a flat pad at {height:.1f} m, centred on {testrange.CENTRE}")
    print("enable it in the launcher, then in game (south map, free roam) run Foundry_Range() in Foundry Console")


def cmd_hangsnap(args):
    from . import hangsnap
    exe = exe_dir = None
    if args.load:
        text = Path(args.load).read_text(encoding="utf-8")
        if not args.port_map:
            sys.exit("--load needs --port-map (the mercenaries_recomp.map of the build that was snapshotted)")
    else:
        if args.pid:
            pid = args.pid
        else:
            pids = hangsnap.find_game_pids()
            if not pids:
                sys.exit(f"{hangsnap.EXE_NAME} is not running")
            if len(pids) > 1:
                sys.exit(f"several {hangsnap.EXE_NAME} processes ({', '.join(map(str, pids))}); pick one with --pid")
            pid = pids[0]
        exe = hangsnap.process_path(pid)
        exe_dir = exe.parent if exe else None
    if args.port_map:
        map_path = Path(args.port_map)
        matches = exe is None or hangsnap.map_timestamp(map_path) == hangsnap.pe_timestamp(exe)
    elif exe:
        map_path, matches = hangsnap.find_port_map(exe)
    else:
        map_path, matches = None, False
    if not map_path or not map_path.exists():
        sys.exit(f"{hangsnap.MAP_NAME} not found next to {exe} or above it; pass --port-map")
    if not matches:
        print(f"warning: {map_path} is not from the build that is running; names will be wrong",
              file=sys.stderr)
    lmap = hangsnap.LinkerMap.load(map_path)
    if not args.load:
        print(f"{hangsnap.EXE_NAME} pid {pid}  ({exe})")
        text = hangsnap.run(pid, lmap, args.tool)
        if args.save:
            Path(args.save).write_text(text, encoding="utf-8")
            print(f"raw snapshot saved to {args.save}")
    xbe = Path(args.xbe) if args.xbe else hangsnap.find_xbe(exe_dir)
    if not xbe or not xbe.exists():
        print("note: default.xbe not found (pass --xbe); library sections won't be shown", file=sys.stderr)
    guest = hangsnap.GuestNames.load(args.map, xbe, lmap)
    snap = hangsnap.parse_snapshot(text)
    print("\n".join(hangsnap.report(snap, lmap, guest, recent=args.recent)))
    if not args.load and snap["base"] is not None:
        heap = hangsnap.read_heap(pid, snap["base"], lmap)
        if heap:
            print("\n" + "\n".join(heap))


def cmd_logs(args):
    from . import logs
    path = logs.collect(args.game, args.out)
    print(f"logs collected in {path}")
    if args.open:
        import os
        os.startfile(path.parent)


def tour_points(doc, step=None, bounds=None):
    """[(x, z)] for a capture tour (0.411): every junction of a decals
    document's roads, or with step, a grid over bounds (x0, z0, x1, z1;
    default: the roads' extent) every step metres."""
    from . import terrain_decals
    if not step:
        return [(round(x, 1), round(z, 1)) for x, z, *_ in terrain_decals.find_junctions(doc.get("roads", []))]
    if not bounds:
        pts = [p for r in doc.get("roads", []) for p in r.get("points", [])]
        if not pts:
            raise SystemExit("no roads to take the grid's extent from: give --bounds")
        bounds = (min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts))
    x0, z0, x1, z1 = bounds
    out, z = [], z0
    while z <= z1:
        x = x0
        while x <= x1:
            out.append((round(x, 1), round(z, 1)))
            x += step
        z += step
    return out


def cmd_capture_tour(args):
    import json
    doc = json.loads(Path(args.decals).read_text(encoding="utf-8")) if args.decals else {}
    pts = tour_points(doc, args.grid, tuple(args.bounds) if args.bounds else None)
    lines = [f"# capture tour: {len(pts)} points ({'grid every %g m' % args.grid if args.grid else 'road junctions'})",
             f"height {args.height:g}", f"wait {args.wait:g}"] + [f"{x:g} {z:g}" for x, z in pts]
    Path(args.out).write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"{len(pts)} points written to {args.out}; put it beside the game's exe (playtest.py ships it)")


def cmd_hash(args):
    for s in args.names:
        print(f"{name_hash(s):08X}  {s}")


def main(argv=None):
    p = argparse.ArgumentParser(prog="mercfoundry", description="Mercenaries modding tools")
    from . import __version__
    p.add_argument("--version", action="version", version=f"Mercenaries Foundry {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)

    def add(name, fn, help_):
        s = sub.add_parser(name, help=help_)
        s.set_defaults(fn=fn)
        return s

    def names_opt(s):
        s.add_argument("--names", action="append", help="text file of known names, one per line")

    s = add("info", cmd_info, "summarize an archive"); s.add_argument("archive")
    s = add("list", cmd_list, "list records"); s.add_argument("archive")
    s.add_argument("--type", help="only this type (name or 8-digit hex)"); names_opt(s)
    s = add("extract", cmd_extract, "extract every record plus a manifest")
    s.add_argument("archive"); s.add_argument("out"); names_opt(s)
    s.add_argument("--decode", action="store_true", help="also write readable scripts, world layers and text")
    s.add_argument("--textures", nargs="?", const=True, metavar="NAME_PART",
                   help="with --decode, also write textures as PNG (optionally only names containing NAME_PART)")
    s = add("rebuild", cmd_rebuild, "re-encode records from edited decoded files")
    s.add_argument("folder")
    s = add("pack", cmd_pack, "rebuild an archive from an extracted folder")
    s.add_argument("folder"); s.add_argument("out")
    s.add_argument("--no-rebuild", action="store_true", help="ignore edits to decoded files")
    s = add("diff", cmd_diff, "compare two archives"); s.add_argument("a"); s.add_argument("b"); names_opt(s)
    s = add("tree", cmd_tree, "show a record's chunk tree")
    s.add_argument("archive"); s.add_argument("record", help="index, name or key"); names_opt(s)
    s = add("verify", cmd_verify, "check that archives and decoded records rebuild exactly")
    s.add_argument("target", help="a .dsk file or a folder such as DATAxbox")
    s = add("names", cmd_names, "harvest names from the executable and data files")
    s.add_argument("sources", nargs="+", help="files to scan: default.xbe, .dsk archives, anything")
    s.add_argument("--match", action="append", help="keep only names whose hash appears in this archive")
    s.add_argument("-o", "--out", default="names.txt")
    s = add("model", cmd_model, "export a model to OBJ (with optional preview image)")
    s.add_argument("data", help="DATAxbox folder or a .dsk file")
    s.add_argument("name", help="model name or 8-digit key")
    s.add_argument("-o", "--out", default="models")
    s.add_argument("--lod", type=int, help="level of detail (default: most detailed)")
    s.add_argument("--damaged", action="store_true", help="show damaged body panels instead of pristine")
    s.add_argument("--preview", action="store_true", help="also write a shaded PNG preview")
    s.add_argument("--wheels", metavar="MODEL",
                   help="with --preview, draw this wheel model at each wheel_* joint (default: <name>_wheel "
                        "when there is one; 'none' for no wheels)")
    s.add_argument("--no-textures", action="store_true", help="don't export textures")
    s.add_argument("--collision", action="store_true", help="also write a preview of the collision shapes")
    s.add_argument("--glb", action="store_true", help="also write a glTF (.glb) with joints, skinning and textures")
    s.add_argument("--anim", action="append", metavar="PATTERN",
                   help="with --glb, add animations whose names match (wildcards ok); repeatable")
    s.add_argument("--in-place", action="store_true", help="drop root motion from animations")
    names_opt(s)
    s = add("model-import", cmd_model_import, "bring an edited OBJ or glTF back into extracted folders")
    s.add_argument("obj", help="edited .obj, .glb or .gltf (from the model command, edited in Blender etc.)")
    s.add_argument("name", help="model name or 8-digit key")
    s.add_argument("folders", nargs="+", help="extract output folders, e.g. work/locked work/streamed")
    s.add_argument("--lod", type=int, default=None,
                   help="level of detail the file was exported at (OBJ default 0; glTF records it)")
    s.add_argument("--damaged", action="store_true", default=None, help="the file was exported with --damaged")
    s.add_argument("--no-collision", action="store_true", help="don't give new pieces collision boxes")
    s = add("mod", None, "create or build a mod project")
    modsub = s.add_subparsers(dest="mod_cmd", required=True)
    m = modsub.add_parser("new", help="create an empty mod project")
    m.set_defaults(fn=cmd_mod_new)
    m.add_argument("folder"); m.add_argument("--name")
    m = modsub.add_parser("build", help="build a mod project into an install-ready folder")
    m.set_defaults(fn=cmd_mod_build)
    m.add_argument("folder", nargs="+", help="mod project folder (several build together, later ones win)")
    m.add_argument("--data", required=True, help="the game's DATAxbox folder")
    m.add_argument("--out", required=True, help="output folder, e.g. <port>/mods/<YourMod>")
    m = modsub.add_parser("sim", help="run a built mod's scripts through trips, saves and reloads, without the game")
    m.set_defaults(fn=cmd_mod_sim)
    m.add_argument("out", help="a mod build's output folder (its assets.dsk)")
    m.add_argument("--map", required=True, help="the new map to travel to (it needs a pilot on SW)")
    m = modsub.add_parser("check", help="build a mod, then run test-contracts, the sim and the mod's own check "
                                        "scripts side by side, each timed (exits 1 if any fails)")
    m.set_defaults(fn=cmd_mod_check)
    m.add_argument("folder", help="the mod project folder")
    m.add_argument("--data", required=True, help="the game's DATAxbox folder")
    m.add_argument("--out", required=True, help="the build's output folder")
    m.add_argument("--map", help="also mod sim with this map")
    m.add_argument("--tool", action="append", metavar="CMD",
                   help="a check of the mod's own, run in its folder; {out} is the build ({data} the DATAxbox), "
                        "e.g. \"tools/check_collision.py {out}\"; repeatable")
    m.add_argument("--all", action="store_true", help="test-contracts plays every contract (no results cache)")
    m.add_argument("--jobs", type=int, metavar="N", help="test-contracts' worker processes")
    m.add_argument("--no-build", action="store_true", help="check --out as it is")
    m = modsub.add_parser("test-contracts", help="play every contract in a built mod through against a stand-in "
                                                 "for the game: its start, objectives, payout, mails and fail "
                                                 "conditions (exits 1 on a problem)")
    m.set_defaults(fn=cmd_mod_test_contracts)
    m.add_argument("out", help="a mod build's output folder (its assets.dsk)")
    m.add_argument("--stall-drops", action="store_true",
                   help="every vehicle's path stalls (as when the game's path list was full): each drop must "
                        "still land, by its MoveToActor fallback; path drives without one won't arrive (0.522)")
    m.add_argument("--retail", help="the game's DATAxbox (its scripts tell which functions the game has; "
                                    "default: the build's own)")
    m.add_argument("--only", action="append", metavar="ID",
                   help="only this contract (wildcards ok, e.g. sw_sk2*); repeatable")
    m.add_argument("--map", help="also start, win and lose this map's side contracts (as mod sim does)")
    m.add_argument("-v", "--verbose", action="store_true", help="each contract's steps too (plays every contract)")
    m.add_argument("--all", action="store_true",
                   help="play every contract, even those whose inputs are as at their last pass (0.568: those "
                        "are otherwise reported from the results cache; a failure is never cached)")
    m.add_argument("--jobs", type=int, metavar="N",
                   help="worker processes for the contracts (default: the CPU count, at most 8; 1: in this one)")
    m = modsub.add_parser("pack", help="copy a mod with game-derived files rewritten as changes, for sharing")
    m.set_defaults(fn=cmd_mod_pack)
    m.add_argument("folder", help="mod project folder")
    m.add_argument("out", help="new folder for the shareable copy")
    m.add_argument("--data", required=True, help="the game's DATAxbox folder")
    m.add_argument("--check", action="store_true", help="build both and confirm they give the same result")
    m = modsub.add_parser("sync", help="build the launcher's enabled source mods into mods/Foundry Mods")
    m.set_defaults(fn=cmd_mod_sync)
    m.add_argument("game", help="the folder holding Mercenaries Recompiled.exe and mods/")
    m.add_argument("--data", help="the retail DATAxbox folder (default: the game's own game_files)")
    m.add_argument("--force", action="store_true", help="rebuild even if nothing changed")
    m.add_argument("--enable", action="store_true", help=f"turn on the built mod in the launcher's mod list")
    m.add_argument("--install-hook", action="store_true",
                   help="write foundry-sync.cmd so the launcher syncs before every modded launch")
    m.add_argument("--ask", action="store_true",
                   help="if the build has crash risks, ask in a Windows box before the game launches "
                        "(the launcher's hook passes it; exit code 2 cancels the launch)")
    s = add("edit", cmd_edit, "open the editor (a local web app) for a mod project")
    s.add_argument("folder", nargs="?", help="mod project folder (none: choose from the game's mods)")
    s.add_argument("--data", help="the game's DATAxbox folder (found from the game folder if left out)")
    s.add_argument("--game", help="the game folder (with mods\\ and game_files\\); found if left out")
    s.add_argument("--port", type=int, default=8740, help="local port (default 8740)")
    s.add_argument("--no-browser", action="store_true", help="don't open a browser tab")
    s = add("texture", cmd_texture, "export a texture to PNG")
    s.add_argument("data", help="DATAxbox folder or a .dsk file")
    s.add_argument("name", help="texture name or 8-digit key")
    s.add_argument("-o", "--out", default="textures")
    s.add_argument("--mip", type=int, default=0, help="mip level (0 = full size)")
    s = add("find", cmd_find, "find objects in the world by name, model, place or property")
    s.add_argument("data", help="DATAxbox folder or a .dsk file (e.g. a mod's assets.dsk)")
    s.add_argument("--name", help="object name (part, or wildcard pattern)")
    s.add_argument("--model", help="model name (part, or wildcard pattern)")
    s.add_argument("--layer", help="world layer (part, or wildcard pattern)")
    s.add_argument("--near", type=float, nargs=3, metavar=("X", "Y", "Z"), help="sort by distance from a point")
    s.add_argument("--near-name", help="sort by distance from a named object, e.g. loc_drop_start")
    s.add_argument("--radius", type=float, help="only within this many metres (default 50 with --near)")
    s.add_argument("--property", action="append", metavar="KEY[=VALUE]",
                   help="has this property (optionally with a matching value); repeatable")
    s.add_argument("--limit", type=int, default=200, help="most results to show (default 200, 0 = all)")
    s.add_argument("--json", action="store_true", help="print matches as JSON")
    s.add_argument("--rule", action="store_true", help="print a mod rule for each match, ready to edit")
    s.add_argument("--layout", action="store_true",
                   help="search paths, boundaries, regions and encounters instead of objects")
    names_opt(s)
    s = add("briefing-clips", cmd_briefing_clips, "the HQ briefing layers' clips (talk, gestures, idles) by skeleton")
    s.add_argument("data", help="DATAxbox folder")
    s.add_argument("--model", action="append", help="a model to check the clips against (repeat for more)")
    s.add_argument("-o", "--out", help="write it all as JSON")
    s = add("animtable", cmd_animtable, "export a character's animation table (handle -> clip) as JSON")
    s.add_argument("data", help="DATAxbox folder or a .dsk file")
    s.add_argument("name", help="table name, e.g. player_american (list them with list --type animtable)")
    s.add_argument("-o", "--out", default="animtables")
    s = add("layout", cmd_layout, "export a layer's paths, boundaries, regions, encounters and load list")
    s.add_argument("data", help="DATAxbox folder or a .dsk file")
    s.add_argument("layer", help="world layer name, e.g. swn_allies0")
    s.add_argument("-o", "--out", default="layout")
    s = add("unpack-iso", cmd_unpack_iso, "extract an Xbox disc image (.iso or .xiso)")
    s.add_argument("image"); s.add_argument("out")
    s = add("funcmap", None, "the function map: build it, search it, export it")
    fsub = s.add_subparsers(dest="map_cmd", required=True)
    f = fsub.add_parser("build", help="build map/functions.json from your default.xbe and the port's analysis")
    f.add_argument("--xbe", default="game_files/default.xbe")
    f.add_argument("--analysis", default=PORT_ANALYSIS, help="the port's analysis/disasm folder")
    f.add_argument("--manual", default="map/manual.json")
    f.add_argument("-o", "--out", default="map/functions.json")
    f.set_defaults(fn=cmd_funcmap)
    f = fsub.add_parser("find", help="search names, script commands, source files and notes")
    f.add_argument("text")
    f.add_argument("--limit", type=int, default=40)
    f.add_argument("--map", default="map/functions.json")
    f.set_defaults(fn=cmd_funcmap)
    f = fsub.add_parser("show", help="one function: evidence, source file, callers and callees")
    f.add_argument("what", help="name (e.g. Lua_Mission_Spawn) or address")
    f.add_argument("--map", default="map/functions.json")
    f.add_argument("--analysis", default=PORT_ANALYSIS)
    f.set_defaults(fn=cmd_funcmap)
    f = fsub.add_parser("header", help="C header with an address constant per named function")
    f.add_argument("-o", "--out", default="mercfoundry_functions.h")
    f.add_argument("--map", default="map/functions.json")
    f.set_defaults(fn=cmd_funcmap)
    f = fsub.add_parser("names", help="{address: name} JSON for the port's recompiler (ghidra_names.json format)")
    f.add_argument("-o", "--out", default="ghidra_names.json")
    f.add_argument("--map", default="map/functions.json")
    f.set_defaults(fn=cmd_funcmap)
    f = fsub.add_parser("sampler-setup",
                        help="tell Foundry Console where the port's current-function variable is (mod sync does this too)")
    f.add_argument("game", help="the folder holding mercenaries_recomp.exe and mercenaries_recomp.map")
    f.set_defaults(fn=cmd_funcmap)
    f = fsub.add_parser("profile", help="rank functions sampled more often under one label than others")
    f.add_argument("files", nargs="+", help="sample .tsv files, or folders of them (plugin-settings/foundry-console/samples)")
    f.add_argument("--label", help="the label to explain (e.g. tank); without it, list the labels")
    f.add_argument("--against", nargs="+", metavar="LABEL", help="compare with these labels (default: all others)")
    f.add_argument("--only", action="store_true", help="only functions never sampled under the other labels")
    f.add_argument("--min-count", type=int, default=20, help="fewest samples under the label (default 20)")
    f.add_argument("--limit", type=int, default=40)
    f.add_argument("--labels", action="store_true", help="also list the labels and their sample counts")
    f.add_argument("--map", default="map/functions.json")
    f.add_argument("--analysis", default=PORT_ANALYSIS, help="the port's analysis/disasm folder (callers, callees)")
    f.add_argument("--xbe", default="game_files/default.xbe", help="for the section of library code")
    f.set_defaults(fn=cmd_funcmap)
    s = add("port-hooks", cmd_port_hooks, "make the map's named functions hookable by plugins in the port's generated code")
    s.add_argument("--gen", default=PORT_GEN, help="the port's src/recomp/gen folder")
    s.add_argument("--map", default="map/functions.json")
    s.add_argument("--only", nargs="+", metavar="NAME_OR_ADDRESS", help="just these functions")
    s.add_argument("--remove", action="store_true", help="restore the generated code")
    s = add("objectnames", cmd_objectnames, "list every world object name (for tools that show objects by name)")
    s.add_argument("data", help="DATAxbox folder or a .dsk file")
    s.add_argument("-o", "--out", default="objectnames.txt")
    s = add("templates", cmd_templates, "list the game's object templates (what Spawner_SpawnTemplate spawns) as TSV")
    s.add_argument("data", help="DATAxbox folder or a .dsk file")
    s.add_argument("-o", "--out", default="templates.tsv")
    s = add("vehicles", cmd_vehicles, "list vehicle models, or export one's handling (physics*) as a mod object rule")
    s.add_argument("data", help="DATAxbox folder or a .dsk file")
    s.add_argument("model", nargs="?", help="vehicle model, e.g. allies_veh_humvee")
    s.add_argument("-o", "--out", help="write the rule here (e.g. a mod's objects/humvee.json)")
    s = add("terrain", cmd_terrain, "export a terrain's heightmap (16-bit PNG) and ground layers (greyscale PNGs) for a mod's terrain/ folder")
    s.add_argument("data", help="DATAxbox folder or assets.dsk")
    s.add_argument("name", help="terrain name, e.g. sw (the southern province) or nw")
    s.add_argument("-o", "--out", default="terrain")
    s = add("gis", cmd_gis, "a new map's ground, roads and buildings from real-world map data (OpenStreetMap, elevation)")
    s.add_argument("action", choices=["fetch", "build"], help="fetch: download the data the plan needs; build: write the mod files")
    s.add_argument("mod", help="mod folder holding gis/<map>.json")
    s.add_argument("map", help="the new map's name (its plan is gis/<map>.json)")
    s.add_argument("--district", action="append", help="fetch only this district (repeatable)")
    s = add("test-range", cmd_test_range, "write the Foundry Test Range mod: a flat pad far from the game's AI")
    s.add_argument("data", help="DATAxbox folder"); s.add_argument("out", help="the mod folder to write, e.g. <port>/mods/Foundry Test Range")
    s = add("sound", cmd_sound, "list the game's sound cues or export them as .wav")
    ssub = s.add_subparsers(dest="sound_cmd", required=True)
    t = ssub.add_parser("list", help="sound banks, or one bank's cues and the waves they play")
    t.add_argument("data", help="DATAxbox folder"); t.add_argument("bank", nargs="?", help="sound bank, e.g. fio")
    t = ssub.add_parser("events", help="the speech events (chat_*): each voice's cue, and the templates with each voice")
    t.add_argument("data", help="DATAxbox folder"); t.add_argument("-o", "--out", help="write a .csv instead")
    t = ssub.add_parser("export", help="write a sound bank's cues as .wav, named for a mod's sounds/ folder")
    t.add_argument("data", help="DATAxbox folder"); t.add_argument("bank", help="sound bank, e.g. fio")
    t.add_argument("cues", nargs="*", help="only these cues (default: all)")
    t.add_argument("-o", "--out", default="sounds")
    s = add("hangsnap", cmd_hangsnap, "snapshot a frozen game: every thread's stack and the guest's recent functions, named")
    s.add_argument("--pid", type=int, help=f"process id (default: the one running mercenaries_recomp.exe)")
    s.add_argument("--port-map", help="the port's linker map (default: mercenaries_recomp.map next to the running exe)")
    s.add_argument("--map", default="map/functions.json", help="function map for guest names")
    s.add_argument("--xbe", help="default.xbe, for library section names (default: game_files/ here or next to the exe)")
    s.add_argument("--recent", type=int, default=32, help="how many recent game functions to show (default 32)")
    s.add_argument("--save", metavar="FILE", help="also save hangsnap.exe's raw output")
    s.add_argument("--load", metavar="FILE", help="read a saved raw snapshot instead of running (needs --port-map)")
    s.add_argument("--tool", help="hangsnap.exe to run (default: tools/hangsnap/out/hangsnap.exe, built on first use)")
    s = add("logs", cmd_logs, "gather a game folder's logs into one zip to send for diagnosis")
    s.add_argument("game", help="the game folder (with Mercenaries Recompiled.exe)")
    s.add_argument("--out", help='folder for the zip (default: <game>/Foundry Logs)')
    s.add_argument("--open", action="store_true", help="open the folder afterwards")
    s = add("capture-tour", cmd_capture_tour, "write capture_tour.txt: the points the developer menu's Capture tour photographs")
    s.add_argument("decals", nargs="?", help="a decals file whose roads' junctions (or extent, with --grid) to use")
    s.add_argument("--grid", type=float, metavar="M", help="a grid every M metres instead of the junctions")
    s.add_argument("--bounds", type=float, nargs=4, metavar=("X0", "Z0", "X1", "Z1"), help="the grid's extent")
    s.add_argument("--height", type=float, default=120.0, help="camera height, world y in metres (default 120)")
    s.add_argument("--wait", type=float, default=5.0, help="seconds at each point before its picture (default 5)")
    s.add_argument("--out", default="capture_tour.txt")
    s = add("hash", cmd_hash, "hash names the way the game does"); s.add_argument("names", nargs="+")

    args = p.parse_args(argv)
    # 0.426: a command's return is the exit code (mod sim's and
    # test-contracts' 1 on a problem were dropped, so a check always passed)
    code = args.fn(args)
    if code:
        sys.exit(code)


if __name__ == "__main__":
    main()
