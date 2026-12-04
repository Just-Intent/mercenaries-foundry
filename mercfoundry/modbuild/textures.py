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


# names from the build's other parts (imported last: the parts use each other)
from .limits import (_warn_big_texture)  # noqa: E402
from .maps import (_radar_image, _radar_names, _radar_tiles, RADAR_GRID)  # noqa: E402
