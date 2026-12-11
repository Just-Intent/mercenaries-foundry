"""Terrain, surfaces and layout (paths, zones, regions).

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


def _apply_terrain(data, folder, result):
    from .. import png, terrain, terrain_decals, terrain_layers, terrain_light, terrain_paint
    tdir = folder / "terrain"
    work = {}       # terrain name -> {"heights": path, "table": path, "layers": {index: path}}
    tint_maps = set()       # images a <map>.lighting.json names as its tint map
    for lj in tdir.glob("*.lighting.json"):
        try:
            t = json.loads(lj.read_text(encoding="utf-8")).get("tint_map")
        except (ValueError, AttributeError):
            continue
        if t:
            tint_maps.add(Path(str(t)).name.lower())
    for f in sorted(tdir.glob("*.png")):
        if f.name.lower() in tint_maps:
            continue
        # <name>.layerNN.<texture>.changes.png: changed pixels only (mod pack).
        is_changes = f.name.lower().endswith(".changes.png")
        plain = f.name[:-len(".changes.png")] + ".png" if is_changes else f.name
        if plain.endswith(".heights.png") and not is_changes:
            work.setdefault(f.name[:-len(".heights.png")], {})["heights"] = f
        elif terrain_paint.parse_layer_file(plain):
            name, index = terrain_paint.parse_layer_file(plain)
            layers = work.setdefault(name, {}).setdefault("layers", {})
            if index in layers:
                raise ValueError(f"terrain/{f.name}: layer {index} has two images")
            layers[index] = f
        else:
            result.warnings.append(f"terrain/{f.name}: not a heights or layer image (name.heights.png, name.layerNN.png)")
    # 0.442: a heights.png and the editor's changes on top of it (both: the image, then the samples)
    for f in sorted(tdir.glob("*.heights.changes.json")):
        work.setdefault(f.name[:-len(".heights.changes.json")], {})["heights_changes"] = f
    for f in sorted(tdir.glob("*.layers.json")):
        work.setdefault(f.name[:-len(".layers.json")], {})["table"] = f
    for f in sorted(tdir.glob("*.decals.json")):
        work.setdefault(f.name[:-len(".decals.json")], {})["decals"] = f
    for f in sorted(tdir.glob("*.lighting.json")):
        work.setdefault(f.name[:-len(".lighting.json")], {})["lighting"] = f
    for f in sorted(tdir.glob("*.cover.json")):
        work.setdefault(f.name[:-len(".cover.json")], {})["cover"] = f
    for f in sorted(tdir.glob("*.surfaces.json")):
        _apply_surfaces(data, f, f.name[:-len(".surfaces.json")], result)
    for name, job in work.items():
        key = name_hash(name)
        hit = [(a, r) for a, r in data.records(name_hash("Terrain")) if r.key == key]
        if not hit and data.find_added(key, name_hash("Terrain")) is not None:
            hit = [(None, None)]                 # a new map's (maps/): its copied terrain
        if not hit:
            raise ValueError(f"terrain/{name}.*: no terrain named {name!r}")
        notes = []
        new_maps = getattr(data, "new_map_terrain", {})
        for a, r in hit:
            notes = []
            record = data.current(a, r) if a else data.find_added(key, name_hash("Terrain"))
            original = data.archive(a).read(r) if a else new_maps[key]
            chunks = terrain.tern_chunks(record)
            replace = {}
            if "heights" in job or "heights_changes" in job:
                f = job.get("heights")
                _, base, _ = terrain.decode_height_units(terrain.tern_chunks(original))
                units, meta = base, {}
                if f is not None:
                    meta_path = f.with_name(name + ".heights.json")
                    if not meta_path.exists():
                        raise ValueError(f"terrain/{f.name}: {meta_path.name} is missing (export both with the terrain command)")
                    meta = json.loads(meta_path.read_text(encoding="utf-8"))
                    units = terrain.units_from_png(f.read_bytes(), meta)
                if "heights_changes" in job:
                    from .. import modpack
                    cmeta = json.loads(job["heights_changes"].read_text(encoding="utf-8"))
                    units = modpack.apply_heights_changes(units, cmeta)
                    if f is None:
                        meta = cmeta
                # Apply only the samples this mod changed from the game's
                # heights, so mods built together keep each other's edits.
                _, cur, _ = terrain.decode_height_units(chunks)
                n = len(units)
                changed = overlap = 0
                for z in range(n):
                    for x in range(n):
                        if units[z][x] != base[z][x]:
                            changed += 1
                            overlap += cur[z][x] != base[z][x] and cur[z][x] != units[z][x]
                        else:
                            units[z][x] = cur[z][x]
                if overlap:
                    data.conflicts.append(f"{data.project} reshapes {overlap} height samples of terrain {name} "
                                          f"that an earlier mod also reshaped; {data.project}'s heights win there")
                replace = terrain.encode_height_units(chunks, units)
                note = "lighting kept (relight: false)"
                if "lighting" in job:
                    note = f"lit from {job['lighting'].name}"
                elif meta.get("relight", True):
                    colr, note = terrain_light.relight_chunks(chunks, replace)
                    if colr is not None:
                        replace[b"COLR"] = colr
                notes.append(f"{changed} height samples changed; {note}")
            if "table" in job or "layers" in job:
                table = most = None
                keep = []
                if "table" in job:
                    table_doc = json.loads(job["table"].read_text(encoding="utf-8"))
                    table = table_doc["layers"]
                    # 0.388: at most this many layers a patch (4: one pass)
                    most = table_doc.get("max_patch_layers")
                    if most is not None and (not isinstance(most, int) or isinstance(most, bool) or most < 1):
                        raise ValueError(f"terrain/{job['table'].name}: max_patch_layers is a whole number of 1 or more")
                    # 0.389: layers always kept (an index, or a texture name)
                    textures = [str(t.get("texture", "")).lower() for t in table]
                    for k in table_doc.get("keep_patch_layers") or []:
                        if isinstance(k, int) and not isinstance(k, bool) and 0 <= k < len(table):
                            keep.append(k)
                        elif isinstance(k, str) and k.lower() in textures:
                            keep.append(textures.index(k.lower()))
                        else:
                            raise ValueError(f"terrain/{job['table'].name}: keep_patch_layers: no layer {k!r} "
                                             f"(a layer index 0-{len(table) - 1} or one of {textures})")
                    # the game's textures, ones added so far, and the mod's own textures/*.png
                    known = {rec.key for _, rec in data.records(name_hash("Texture"))}
                    known |= {k for k, kind, _ in data.added() if kind == name_hash("Texture")}
                    tex_dir = folder / "textures"
                    known |= {name_hash(f.name[:-len(".png")]) for f in tex_dir.glob("*.png")
                              if not f.name.lower().endswith((".mask.png", ".changes.png"))} if tex_dir.is_dir() else set()
                    for t in table:
                        if name_hash(t["texture"]) not in known:
                            result.warnings.append(f"terrain/{job['table'].name}: no texture named {t['texture']!r} in the game or the mod")
                    _load_textures_with_map(data, name, [t["texture"] for t in table if t.get("texture")])
                images = {}
                if job.get("layers"):
                    # Only pixels this mod changed from the game's paint
                    # replace the current paint (other mods' included).
                    base_w, base_imgs = terrain_paint.layer_images(terrain.tern_chunks(original))
                    _, cur_imgs = terrain_paint.layer_images({**chunks, **replace})
                    # layers the table adds start unpainted (the original has none)
                    for k in range(len(table or [])):
                        base_imgs.setdefault(k, bytes(base_w * base_w))
                for index, f in job.get("layers", {}).items():
                    w, h, rgba = png.decode(f.read_bytes())
                    if w != h:
                        raise ValueError(f"terrain/{f.name}: layer images are square")
                    base_img, cur_img = base_imgs.get(index), cur_imgs.get(index)
                    if f.name.lower().endswith(".changes.png"):
                        from .. import modpack
                        if base_img is None or len(base_img) != w * h:
                            raise ValueError(f"terrain/{f.name}: the map has no layer {index} of this size to change")
                        img = modpack.apply_grey_changes(base_img, rgba)
                    else:
                        img = bytes(rgba[0::4])          # grey (or the red channel)
                    if base_img is not None and cur_img is not None and len(base_img) == len(img) == len(cur_img):
                        img = bytes(m if m != b else c for m, b, c in zip(img, base_img, cur_img))
                    images[index] = img
                paint, patches = terrain_paint.apply({**chunks, **replace}, images, table, most, keep)
                replace.update(paint)
                if table is not None:
                    notes.append(f"{len(table)} layers in the table")
                if most:
                    notes.append(f"at most {most} layers a patch" + (f", always keeping {sorted(set(keep))}" if keep else ""))
                if images or most:
                    notes.append(f"{patches} patches repainted")
                    heavy = sum(1 for p in terrain_layers.decode_ptch(replace.get(b"PTCH", chunks[b"PTCH"]))
                                if bin(p.layer_mask).count("1") > terrain_paint.RETAIL_MAX_PATCH_LAYERS)
                    if heavy:
                        result.warnings.append(
                            f"terrain {name}: {heavy} patches use more than {terrain_paint.RETAIL_MAX_PATCH_LAYERS} "
                            f"ground layers, more than any retail patch (paint fewer layers there if the ground looks wrong)")
            # 0.505: a cover the port draws the ground at (ground_cover): the
            # lighting baked on the drawn heights, the heights for the port
            cover = None
            if "cover" in job:
                from .. import ground_cover
                full = {**chunks, **replace}
                cinfo = terrain.parse_info(full[b"INFO"])
                try:
                    cover = ground_cover.parse(json.loads(job["cover"].read_text(encoding="utf-8")), cinfo["size"],
                                               f"terrain/{job['cover'].name}")
                except ValueError as err:
                    raise ValueError(str(err)) from err
                _, cheights = terrain.decode_heights(full)
                path = "DATAxbox/" + ground_cover.COVER_FILE
                data.files[path] = data.files.get(path, b"") + ground_cover.pack(cover, cinfo["size"], cinfo["spacing"],
                                                                                 cheights)
                lifted = sum(1 for (c, rr), h in cover.items() if h > cheights[rr][c] + 0.01)
                notes.append(f"cover: {len(cover)} vertices drawn at their own heights ({lifted} above the ground's)")
                if "lighting" not in job:
                    result.warnings.append(f"terrain/{job['cover'].name}: no terrain/{name}.lighting.json, so the ground "
                                           f"at the cover keeps the pit's baked lighting (add one to light it as drawn)")
            # 0.505: lit before the decals, so road meshes take the final colours
            if "lighting" in job:
                # the whole ground lit from a chosen sun, after its final heights
                try:
                    settings = terrain_light.lighting_settings(
                        json.loads(job["lighting"].read_text(encoding="utf-8")), _sun_angle(data, folder, name))
                except ValueError as err:
                    raise ValueError(f"terrain/{job['lighting'].name}: {err}") from err
                tint_rgb = None
                if settings.get("tint_map"):
                    tp = folder / "terrain" / settings["tint_map"]
                    if not tp.exists():
                        raise ValueError(f"terrain/{job['lighting'].name}: its tint_map terrain/{tp.name} is missing")
                    try:
                        tint_rgb = terrain_light.load_tint_map(tp, terrain.parse_info(chunks[b"INFO"])["size"])
                    except ValueError as err:
                        raise ValueError(f"terrain/{job['lighting'].name}: {err}") from err
                colr, note = terrain_light.bake({**chunks, **replace}, settings, tint_rgb, cover)
                replace[b"COLR"] = colr
                notes.append(note)
            if "decals" in job:
                doc = json.loads(job["decals"].read_text(encoding="utf-8"))
                decal_replace, count = terrain_decals.apply({**chunks, **replace}, doc)
                replace.update(decal_replace)
                # the game's textures, ones added so far (the mod's own textures/*.png)
                known = {rec.key for _, rec in data.records(name_hash("Texture"))}
                known |= {k for k, kind, _ in data.added() if kind == name_hash("Texture")}
                dtex = terrain_decals.export({**chunks, **replace})["textures"]
                for t in dtex:
                    if t and name_hash(t) not in known:
                        result.warnings.append(f"terrain/{job['decals'].name}: no texture named {t!r} in the game or the mod")
                # 0.382: on the map's load list, as ground layers' are (a
                # texture another map's decals use, or the mod's own, isn't
                # loaded with the map otherwise)
                _load_textures_with_map(data, name, [t for t in dtex if t])
                detail = _decal_detail(data, name, dtex)
                if detail:
                    notes.append("decal detail (" + ", ".join(detail) + ")")
                roads = len(doc.get("roads", []))
                if road_mesh_doc(doc):
                    # 0.412: the roads as meshes the port draws (road_mesh)
                    from .. import road_mesh
                    full = {**chunks, **replace}
                    spacing, size, _, _, _ = terrain_decals._info(full)
                    mesh_warnings = []
                    meshes = road_mesh.build(doc, size, spacing, mesh_warnings)
                    result.warnings += [f"terrain/{job['decals'].name}: {w}" for w in mesh_warnings]
                    _, heights = terrain.decode_heights(full)
                    side = size // terrain_layers.PATCH
                    colours = terrain_layers.decode_colr(full[b"COLR"], side * side) if b"COLR" in full else None
                    section = road_mesh.pack(meshes, dtex, size, spacing, heights, colours,
                                             road_mesh.hidden_textures(doc))
                    path = "DATAxbox/" + road_mesh.ROADS_FILE
                    data.files[path] = data.files.get(path, b"") + section
                    verts = sum(len(t) * 3 for b in meshes.values() for _, _, t in b)
                    n = len(road_mesh.mesh_roads(doc))
                    notes.append(f"{count} decals; {n} road{'s' if n != 1 else ''} as meshes "
                                 f"({verts} vertices over {len(meshes)} patches)")
                else:
                    notes.append(f"{count} decals" + (f" ({roads} road{'s' if roads != 1 else ''} laid)" if roads else ""))
            if a:
                data.set(a, r, terrain.rebuild(record, replace))
            else:
                data.replace_added(key, name_hash("Terrain"), terrain.rebuild(record, replace))
        result.changes.append(f"terrain {name}: " + "; ".join(notes))

def _sun_angle(data, folder, name):
    """The map's SunAngle: the mod's sky/<map>.json, else its level config's."""
    from .. import sky
    p = folder / "sky" / f"{name.lower()}.json"
    if p.exists():
        for k, v in (json.loads(p.read_text(encoding="utf-8")).get("base") or {}).items():
            if k.lower() == "sunangle":
                return v
    texts = sky.level_texts(data.dir, name, data.files)
    if texts:
        for k, v in sky.base(next(iter(texts.values()))).items():
            if k.lower() == "sunangle":
                return v
    return None

def _apply_surfaces(data, f, name, result):
    """terrain/<name>.surfaces.json -> the level config (a loose DATAxbox file)."""
    from .. import terrain_surfaces
    # levels.ini as the build has it: a mod's new map adds its level there
    # and its config is a loose file the build wrote
    levels = data.dir / "levels.ini"
    lpath = "DATAxbox/levels.ini"
    levels_text = data.files[lpath].decode("latin-1") if lpath in data.files else \
        (levels.read_text(encoding="latin-1") if levels.exists() else "")
    config = terrain_surfaces.level_config(levels_text, name) if levels_text else None
    path = "DATAxbox/" + config.replace("\\", "/").lstrip("/") if config else None
    if not config or not (path in data.files or (data.dir / config.lstrip("\\/")).exists()):
        raise ValueError(f"terrain/{f.name}: no level uses terrain {name!r}")
    config = config.lstrip("\\/")
    ini = data.files[path].decode("latin-1") if path in data.files else \
        (data.dir / config).read_bytes().decode("latin-1")
    text, changes, warnings = terrain_surfaces.apply(ini, json.loads(f.read_text(encoding="utf-8")))
    result.warnings += [f"terrain/{f.name}: {w}" for w in warnings]
    if changes:
        data.files[path] = text.encode("latin-1")
        result.changes.append(f"surfaces {name} ({config}): " + ", ".join(changes))

LAYOUT_KINDS = ("path", "lineregion", "region", "encounter", "list")

def _apply_layout(data, folder, result):
    from .. import aidata, modpack
    ldir = folder / "layout"
    # Changes files (mod pack): items or lines applied to the layer as
    # earlier mods left it.
    for f in sorted(ldir.glob("*.changes.json")):
        layer, _, kind = f.name[:-len(".changes.json")].rpartition(".")
        if kind not in LAYOUT_KINDS or not layer or kind == "list":
            raise ValueError(f"layout/{f.name}: name it <layer>.<kind>.changes.json")
        hit = [(a, r) for a, r in data.records(name_hash(kind)) if r.key == name_hash(layer)]
        if not hit:
            raise ValueError(f"layout/{f.name}: no {kind} record for layer {layer!r}")
        changes = json.loads(f.read_text(encoding="utf-8"))
        for a, r in hit:
            doc = modpack.apply_layout_changes(aidata.to_json(data.current(a, r), kind), changes)
            if kind == "lineregion":
                from .. import encounters
                moved = encounters.ambience_order(doc["tree"][0]["children"])
                if moved:
                    result.changes.append(f"layout {layer}: ambience zones inside others first ({', '.join(moved)})")
            data.set(a, r, aidata.from_json(doc))
        result.changes.append(f"layout {layer} {kind}: {len(changes.get('changed', []))} items changed or added, "
                              f"{len(changes.get('removed', []))} removed")
    for f in sorted(ldir.glob("*.list.txt.diff")):
        layer = f.name[:-len(".list.txt.diff")]
        hit = [(a, r) for a, r in data.records(name_hash("list")) if r.key == name_hash(layer)]
        if not hit:
            raise ValueError(f"layout/{f.name}: no load list for layer {layer!r}")
        for a, r in hit:
            try:
                text = modpack.apply_diff(data.current(a, r).decode("latin-1"), f.read_bytes().decode("latin-1"))
            except ValueError as err:
                raise ValueError(f"layout/{f.name}: {err}") from err
            data.set(a, r, text.encode("latin-1"))
        result.changes.append(f"layout {layer} list: changed by {f.name}")
    files = sorted([p for p in ldir.glob("*.json") if not p.name.endswith(".changes.json")]
                   + list(ldir.glob("*.list.txt")))
    for f in files:
        stem = f.name[:-len(".list.txt")] if f.name.endswith(".list.txt") else f.name[:-len(".json")]
        layer, _, kind = stem.rpartition(".") if not f.name.endswith(".list.txt") else (stem, ".", "list")
        if kind not in LAYOUT_KINDS or not layer:
            raise ValueError(f"layout/{f.name}: name it <layer>.<kind>.json with kind one of "
                             f"path, lineregion, region, encounter (or <layer>.list.txt)")
        key, kind_hash = name_hash(layer), name_hash(kind)
        hit = [(a, r) for a, r in data.records(kind_hash) if r.key == key]
        if not hit:
            raise ValueError(f"layout/{f.name}: no {kind} record for layer {layer!r}")
        if kind == "list":
            new = f.read_bytes()
        else:
            doc = json.loads(f.read_text(encoding="utf-8"))
            if doc.get("kind") != kind:
                raise ValueError(f"layout/{f.name}: file holds {doc.get('kind')!r} data, not {kind!r}")
            new = aidata.from_json(doc)
        for a, r in hit:
            data.set(a, r, new)
        result.changes.append(f"layout {layer} {kind}: replaced")


# names from the build's other parts (imported last: the parts use each other)
from .layers import (_load_textures_with_map)  # noqa: E402
from .maps import (_decal_detail, road_mesh_doc)  # noqa: E402
