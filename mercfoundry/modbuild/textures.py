"""Textures: replaced and new ones.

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


def _apply_textures(data, folder, result):
    from .. import modpack
    radars = _radar_names(folder)       # new maps' radar images: the maps step cuts them
    for f in sorted((folder / "textures").glob("*.png")):
        low = f.name.lower()
        if low.endswith(".mask.png"):
            continue
        if f.stem.lower() in radars:
            continue
        if low.endswith(".changes.png"):
            # Changed pixels only (mod pack): laid over the game's texture.
            name = f.name[:-len(".changes.png")]
            mask_path = f.with_name(name + ".mask.png")
            if not mask_path.exists():
                raise ValueError(f"textures/{f.name}: {mask_path.name} is missing")
            hit = [(a, r) for a, r in data.records(texture.TEXTURE) if r.key == name_hash(name)]
            if not hit:
                raise ValueError(f"textures/{f.name}: no game texture named {name!r} to change")
            w, h, pix = png.decode(f.read_bytes())
            mw, mh, mask = png.decode(mask_path.read_bytes())
            for a, r in hit:
                tex = texture.decode(data.archive(a).read(r))
                bw, bh, base = tex.rgba()
                if (bw, bh) != (w, h) or (mw, mh) != (w, h):
                    raise ValueError(f"textures/{f.name}: the game's {name} is {bw}x{bh}, the changes are {w}x{h}")
                rgba = modpack.apply_rgba_changes(base, pix, mask)
                data.set(a, r, texture.encode(texture.replace_image(tex, w, h, rgba)))
            result.changes.append(f"texture {name}: changed by {f.name}")
            continue
        name = f.stem
        w, h, rgba = png.decode(f.read_bytes())
        key = name_hash(name)
        hit = [(a, r) for a, r in data.records(texture.TEXTURE) if r.key == key]
        if hit:
            for a, r in hit:
                tex = texture.decode(data.archive(a).read(r))
                built = texture.encode(texture.replace_image(tex, w, h, rgba))
                data.set(a, r, built)
            result.changes.append(f"texture {name}: replaced ({w}x{h})")
            # a game radar (rdrnw...): the maps draw its tiles, not it
            tiles = {r.key: (a, r) for a, r in data.records(texture.TEXTURE)}
            if name_hash(f"{name}_x0y0") in tiles:
                rw, rrgba = _radar_image(f, f"textures/{f.name}")
                for tname, body in _radar_tiles(name, rw, rrgba):
                    if name_hash(tname) in tiles:
                        data.set(*tiles[name_hash(tname)], body)
                result.changes.append(f"texture {name}: its {RADAR_GRID * RADAR_GRID} radar tiles too")
        else:
            built = texture.encode(texture.new(name, w, h, rgba))
            data.new("streamed.dsk", key, texture.TEXTURE, built)
            result.changes.append(f"texture {name}: added ({w}x{h})")
        _warn_big_texture(result, f"textures/{f.name}", len(built))


LOADING_FILE = "DATAxbox/foundry/loading.txt"    # the port reads it (loading_pictures.h)


def _apply_loading(data, folder, result):
    """loading/<map>/*.png (0.620): the pictures shown while that map loads, in
    place of the game's ls01..ls83, and while a save made on it does. Each is
    a streamed texture of its own, load_<map>_<file name>, made as the game's
    are (512 x 512, DXT1, no smaller sizes), and listed for the port.
    0.623: loading/<map>/<n>_after_<contract id>/*.png (or after_<id>/ when
    there's one): these in place of the map's others once that contract is done
    in the save being loaded, the highest n first."""
    root = folder / "loading"
    if not root.is_dir():
        return
    loose = sorted(f.name for f in root.glob("*.png"))
    if loose:
        raise ValueError(f"loading/{loose[0]}: put it in a folder named after its map (loading/<map>/{loose[0]})")
    maps = {"sw", "nw"} | set(getattr(data, "new_maps", ()))
    lines = data.files.get(LOADING_FILE, b"").decode("ascii").splitlines()
    taken = {r.key for _, r in data.records(texture.TEXTURE)}
    for d in sorted(p for p in root.iterdir() if p.is_dir()):
        files = [(f, 0, "") for f in sorted(d.glob("*.png"))]
        stages = {}
        for sub in sorted(p for p in d.iterdir() if p.is_dir()):
            if not any(sub.glob("*.png")):
                continue
            hit = re.fullmatch(r"(?:([1-9][0-9]?)_)?after_([a-z0-9_]{1,39})", sub.name.lower())
            if not hit:
                raise ValueError(f"loading/{d.name}/{sub.name}: a stage's folder is <n>_after_<contract id> (1_after_sw_allies21)")
            n = int(hit[1] or 1)
            if n in stages:
                raise ValueError(f"loading/{d.name}: {stages[n]} and {sub.name} are both stage {n}: number them in story "
                                 f"order (1_after_..., 2_after_...)")
            stages[n] = sub.name
            files += [(f, n, hit[2]) for f in sorted(sub.glob("*.png"))]
        if not files:
            continue
        m = d.name.lower()
        if m not in maps:
            raise ValueError(f"loading/{d.name}: no map of that name ({', '.join(sorted(maps))})")
        for f, stage, after in files:
            where = f"loading/{f.relative_to(root).as_posix()}"
            lead = f"load_{m}_{stage}_" if stage else f"load_{m}_"
            name = lead + f.stem.lower()
            if not re.fullmatch(r"[a-z0-9_]{1,39}", name):
                raise ValueError(f"{where}: name it with letters, digits and _, {39 - len(lead)} at most")
            w, h, rgba = png.decode(f.read_bytes())
            if (w, h) != (512, 512):
                raise ValueError(f"{where}: it's {w}x{h}; a loading picture is 512x512 (the game stretches it to the screen)")
            key = name_hash(name)
            line = f"{m} {name}"
            if stage:
                line += f" {stage} {after}"
            if key in taken or line in lines:
                raise ValueError(f"{where}: there's a texture named {name} already")
            taken.add(key)
            info = struct.pack("<6H3I", w, h, 1, 1, 1, 1, texture.DXT1, 0, 0)
            blank = texture.Texture(name, w, h, 1, texture.DXT1, info, b"", 1, ())
            data.new("streamed.dsk", key, texture.TEXTURE, texture.encode(texture.replace_image(blank, w, h, rgba)))
            lines.append(line)
        result.changes.append(f"loading pictures: {sum(not s for _, s, _ in files)} of {m}'s own"
                              + "".join(f", {sum(s == n for _, s, _ in files)} in {stages[n]}" for n in sorted(stages)))
        if len(lines) > 1024:
            raise ValueError("loading/: more than 1,024 loading pictures")
    if lines:
        data.files[LOADING_FILE] = ("\n".join(lines) + "\n").encode("ascii")


# names from the build's other parts (imported last: the parts use each other)
from .limits import (_warn_big_texture)  # noqa: E402
from .maps import (_radar_image, _radar_names, _radar_tiles, RADAR_GRID)  # noqa: E402
