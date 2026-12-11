"""Ground drawn over a cover (0.505): the terrain's own look on a lid.

A map dug into a pit under a tunnel network (Gaza's gaza_tunnels) keeps the
pit for physics: the ground under the floors. A model lid over it never
looked like the ground round it, since the game lights and blends its ground
in its own passes (up to four layer textures in one pass, the rest one a
pass, each with its paint's alpha, times the baked COLR colours, modulate 2x,
the terrain's fog). So instead the port draws the terrain itself at the
cover's heights: while the game builds a patch's drawn geometry (its layer,
single-pass and decal vertices: 0x21BCF0, 0x21BE90, 0x21CDD0 and the other
terrain vertex writers, each calling the height lookup 0x146A10 by grid
column and row), a listed vertex reads the cover's height instead. Physics,
AI and everything else asking 0x146A10 still get the pit.

The mod gives terrain/<map>.cover.json:

    {"vertices": [[column, row, height], ...]}

column and row index terrain/<map>.heights.png (the terrain's grid), height
in metres (the game's own heights, as the heights' JSON gives them). Every
cell whose four corners are listed is drawn wholly at the cover; a cell with
some corners listed leans between the cover and the ground.

The build writes them to DATAxbox/foundry/cover.bin for the port, keyed to
the map by the same fingerprint as the road meshes (size, spacing, eight
physics heights), and bakes the map's lighting (terrain/<map>.lighting.json)
on the drawn heights, so the cover and the ground round it are lit as one
surface: no dark ring where the ground's normals once fell into the pit.

    "FGC1", u32 section bytes, u16 size, u16 0, f32 spacing,
    8 x (u16 col, u16 row, f32 height),
    u32 count, count x (u16 col, u16 row, f32 height)
"""

import struct

from . import road_mesh

COVER_FILE = "foundry/cover.bin"            # under DATAxbox (the game's D:\)
MAGIC = b"FGC1"


def parse(doc, size, what="cover"):
    """{(col, row): height} from a cover document, checked."""
    if not isinstance(doc, dict) or set(doc) - {"vertices"}:
        raise ValueError(f'{what}: {{"vertices": [[column, row, height], ...]}}')
    out = {}
    for n, v in enumerate(doc.get("vertices") or []):
        if (not isinstance(v, (list, tuple)) or len(v) != 3
                or not all(isinstance(k, (int, float)) and not isinstance(k, bool) for k in v)):
            raise ValueError(f"{what}: vertex {n} is [column, row, height], not {v!r}")
        c, r, h = v
        if c != int(c) or r != int(r) or not (0 <= c < size and 0 <= r < size):
            raise ValueError(f"{what}: vertex {n}'s column and row are whole numbers 0-{size - 1} "
                             f"(the heights image's pixels), not {c!r}, {r!r}")
        if not -1000 <= h <= 4000:
            raise ValueError(f"{what}: vertex {n}'s height {h!r} m is out of the game's range")
        key = (int(c), int(r))
        if key in out and out[key] != float(h):
            raise ValueError(f"{what}: vertex {key} is listed twice with different heights")
        out[key] = float(h)
    if not out:
        raise ValueError(f"{what}: no vertices")
    return out


def pack(cover, size, spacing, heights):
    """The bytes of one map's section of the cover file (heights: the map's
    physics heights, rows of metres, for the fingerprint)."""
    size_, spacing_, picks = road_mesh.fingerprint(size, spacing, heights)
    body = [struct.pack("<HHf", size_, 0, spacing_)]
    for c, r, h in picks:
        body.append(struct.pack("<HHf", c, r, h))
    body.append(struct.pack("<I", len(cover)))
    for (c, r), h in sorted(cover.items(), key=lambda kv: (kv[0][1], kv[0][0])):
        body.append(struct.pack("<HHf", c, r, h))
    data = b"".join(body)
    return MAGIC + struct.pack("<I", len(data) + 8) + data


def read(blob):
    """[(size, spacing, {(col, row): height})] from a cover file (for tests and tools)."""
    out, at = [], 0
    while at + 8 <= len(blob) and blob[at:at + 4] == MAGIC:
        n = struct.unpack_from("<I", blob, at + 4)[0]
        size, _, spacing = struct.unpack_from("<HHf", blob, at + 8)
        count = struct.unpack_from("<I", blob, at + 16 + 64)[0]
        cover = {}
        for i in range(count):
            c, r, h = struct.unpack_from("<HHf", blob, at + 84 + 8 * i)
            cover[(c, r)] = h
        out.append((size, spacing, cover))
        at += n
    return out


def drawn_heights(heights, cover):
    """The heights the game draws: the physics heights with the cover's on top."""
    H = [list(row) for row in heights]
    for (c, r), h in cover.items():
        H[r][c] = h
    return H
