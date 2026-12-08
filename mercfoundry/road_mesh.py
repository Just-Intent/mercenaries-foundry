"""Road meshes (0.412): roads drawn as their own triangles instead of decals.

A decal covers one 8 m cell with one texture mapping (the game keeps three
corners' coordinates and makes the fourth affine), so a curving road, a
junction at any angle or two roads metres apart come out as cut bands and
stepped blocks. Here a decals file's "roads" (with "mesh": true) become
ribbons and junction surfaces, cut against the terrain's own triangles (a
cell's two triangles meet on its (x+1, z) - (x, z+1) diagonal), and the port
draws them with each patch's decals, through the game's terrain shader. Each
piece lies inside one terrain triangle, so the port puts it on that
triangle's plane from the live heights (craters too): no floating, sinking or
z-fighting near or far.

  ribbon:   u runs across the whole texture width (0 at the left edge, 2048
            at the right: the "span", see-through margins included, as the
            decals), v along the centre line at the same scale; joins are
            mitred (clamped where a bend is sharp; the inner side doesn't fold).
  junction: where roads meet (find_junctions), arms run in to the meeting
            point and a surface is laid over them: the asphalt polygon where
            the arms meet in "junction_texture" (opaque, tileable asphalt with
            no markings), mapped in world space at the road's scale, and a
            fringe round it in the widest road's own texture, across that
            texture's edge (where its asphalt ends to its side). The arms'
            centre lines stop under it.
  order:    within a patch, tracks, alleys, streets, paved roads, junctions
            ("kind"; priority below 0 counts as a track), so each covers what
            it should.

Output (write): the patches' triangle lists for the port, keyed to the map by
a fingerprint of its terrain, in the file the port reads
(DATAxbox/foundry/roads.bin; see ROADS_FILE).
"""

import math
import struct

from . import terrain_decals as td
from . import terrain_layers as tl

ROADS_FILE = "foundry/roads.bin"           # under DATAxbox (the game's D:\)
MAGIC = b"FRD1"
KINDS = {"track": 0, "alley": 1, "street": 2, "paved": 3}
JUNCTION_LAYER = 4
MITRE_LIMIT = 2.5           # a join's offset at most this many half-widths out (sharper bends: clamped)
# 0.414: where the road texture stops being opaque and where it has faded out,
# as shares of its width (sw_decal_road_straight's column alpha: 255 to 0.62,
# 163 at 0.72, 0 from 0.75); a decals file's "junction_fade": [from, to] for
# another texture. The junction's polygon reaches the first, its fringe fades
# across to the second (MARGIN, 0.21, is the clear share outside that)
JUNCTION_FADE = (0.62, 0.75)
JUNCTION_TOLERANCE = 5.0   # m: a road ending this near another meets it (mapped roads often stop short)
JUNCTION_REACH = 1.5        # spans: how far from the meeting point a junction surface may reach along an arm


def _kind(road):
    if float(road.get("priority", 0)) < 0:
        return 0
    return KINDS.get(road.get("kind", "paved"), 3)


def _clean(pts):
    out = []
    for x, z in pts:
        p = (float(x), float(z))
        if not out or math.hypot(p[0] - out[-1][0], p[1] - out[-1][1]) > 1e-6:
            out.append(p)
    return out


def ribbon(road):
    """[(p0, p1, p2) with p = (x, z, u, v)]: one road's strip as triangles,
    wound clockwise seen from above (+y), as the terrain's."""
    pts = _clean(road["points"])
    if len(pts) < 2:
        return []
    span = float(road.get("span", 25.0))
    half = span / 2
    n = len(pts)
    dirs = []
    for (ax, az), (bx, bz) in zip(pts, pts[1:]):
        l = math.hypot(bx - ax, bz - az)
        dirs.append(((bx - ax) / l, (bz - az) / l, l))
    along = [0.0]
    for _, _, l in dirs:
        along.append(along[-1] + l)
    left, right = [], []
    for i, (x, z) in enumerate(pts):
        if i == 0:
            dx, dz = dirs[0][0], dirs[0][1]
            scale = 1.0
        elif i == n - 1:
            dx, dz = dirs[-1][0], dirs[-1][1]
            scale = 1.0
        else:
            ax, az = dirs[i - 1][0], dirs[i - 1][1]
            bx, bz = dirs[i][0], dirs[i][1]
            dx, dz = ax + bx, az + bz
            l = math.hypot(dx, dz)
            if l < 1e-9:                         # doubling back: no join
                dx, dz, scale = bx, bz, 1.0
            else:
                dx, dz = dx / l, dz / l
                cos = dx * bx + dz * bz          # cos of half the turn
                scale = min(1.0 / max(cos, 1e-6), MITRE_LIMIT)
        # left of travel (seen from above, +x right, +z down the image as the map): (-dz, dx)
        nx, nz = -dz * half * scale, dx * half * scale
        left.append((x + nx, z + nz))
        right.append((x - nx, z - nz))
    # the inner side mustn't run backwards (a bend tighter than half the
    # width): such points fall back to the previous one
    for side in (left, right):
        for i in range(1, n):
            dx, dz = dirs[i - 1][0], dirs[i - 1][1]
            if (side[i][0] - side[i - 1][0]) * dx + (side[i][1] - side[i - 1][1]) * dz < 0:
                side[i] = side[i - 1]
    tris = []
    for i in range(n - 1):
        v0, v1 = along[i] / span * 2048, along[i + 1] / span * 2048
        a = (*left[i], 0.0, v0)
        b = (*right[i], 2048.0, v0)
        c = (*left[i + 1], 0.0, v1)
        d = (*right[i + 1], 2048.0, v1)
        tris += [_cw(a, b, c), _cw(b, d, c)]
    return [t for t in tris if _area(t) > 1e-6]


def _area(t):
    (ax, az, *_), (bx, bz, *_), (cx, cz, *_) = t
    return abs((bx - ax) * (cz - az) - (bz - az) * (cx - ax)) / 2


def _cw(a, b, c):
    """The triangle wound clockwise seen from above (x right, z toward the
    viewer's bottom: the cross product of (b - a) and (c - a) is negative in
    x, z)."""
    cross = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
    return (a, c, b) if cross > 0 else (a, b, c)


def _hull(points):
    pts = sorted(set(points))
    if len(pts) < 3:
        return pts

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])
    lower, upper = [], []
    for p in pts:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    for p in reversed(pts):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    return lower[:-1] + upper[:-1]          # counter-clockwise in x, z


def junction_surface(roads, junction, fade=JUNCTION_FADE):
    """([inner], [fringe]) triangles for one find_junctions entry: the opaque
    polygon where its arms' asphalt meets (world-mapped), and a fringe round
    it in the road's texture across that texture's fade (fade: the u shares
    where it stops being opaque and where it's clear)."""
    x, z, dirs, span, straight, ids = junction
    asphalt = span * (fade[0] - 0.5)          # the opaque half-width
    edge = span * (fade[1] - fade[0])         # the fade's width
    # each arm: the asphalt's corners where the next arm's asphalt meets it
    corners = []
    for a in dirs:
        ux, uz = math.cos(a), math.sin(a)
        px, pz = -uz, ux
        # how far along this arm another arm's asphalt still covers it
        reach = asphalt
        for b in dirs:
            if b == a:
                continue
            gap = abs((a - b + math.pi) % (2 * math.pi) - math.pi)
            s = math.sin(gap)
            if s > 1e-3 and math.degrees(gap) < td.STRAIGHT_THROUGH:     # a road going straight on covers nothing more
                reach = max(reach, asphalt / s + asphalt * abs(math.cos(gap)) / s)
        reach = min(reach, span * JUNCTION_REACH)
        for side in (1, -1):
            corners.append((x + ux * reach + px * side * asphalt, z + uz * reach + pz * side * asphalt))
    # where neighbouring arms' facing asphalt edges meet (the outside of a
    # bend: the arms end at the meeting point and leave that wedge bare)
    order = sorted(a % (2 * math.pi) for a in dirs)
    for i, a in enumerate(order):
        b = order[(i + 1) % len(order)] + (2 * math.pi if i == len(order) - 1 else 0)
        gap = b - a
        if 1e-3 < gap < 2 * math.pi - 1e-3:
            mid = a + gap / 2
            d = min(asphalt / math.sin(gap / 2), span * JUNCTION_REACH)
            corners.append((x + math.cos(mid) * d, z + math.sin(mid) * d))
    hull = _hull(corners)
    if len(hull) < 3:
        return [], []
    inner = []

    def plain(p):
        # world-mapped at the road's scale: the junction texture tiles (opaque asphalt, no markings)
        return (p[0], p[1], p[0] / span * 2048, p[1] / span * 2048)
    centre = plain((x, z))
    for i in range(len(hull)):
        a, b = hull[i], hull[(i + 1) % len(hull)]
        inner.append(_cw(centre, plain(a), plain(b)))
    # the fringe, in the road's own texture: each hull edge pushed out by the
    # margin, u across the texture's edge (from where its asphalt ends to its
    # side), v along the hull's outline; corners rounded
    tris = []
    u_in, u_out = fade[0] * 2048, fade[1] * 2048
    n = len(hull)
    normals = []
    for i in range(n):
        a, b = hull[i], hull[(i + 1) % n]
        dx, dz = b[0] - a[0], b[1] - a[1]
        l = math.hypot(dx, dz) or 1.0
        normals.append((dz / l, -dx / l))        # outward for a counter-clockwise hull
    def on_arm(px_, pz_):
        """Whether a point lies on one of the arms' opaque asphalt (past the meeting point)."""
        rx, rz = px_ - x, pz_ - z
        for d in dirs:
            ux, uz = math.cos(d), math.sin(d)
            if rx * ux + rz * uz > 0 and abs(rx * uz - rz * ux) < asphalt:
                return True
        return False
    # 0.414: only the hull's edges facing open ground get a fringe; one across
    # an arm (where it enters) would lay the texture's edge band over asphalt
    open_ = []
    for i in range(n):
        a, b = hull[i], hull[(i + 1) % n]
        nx, nz = normals[i]
        mx_, mz_ = (a[0] + b[0]) / 2 + nx * edge / 2, (a[1] + b[1]) / 2 + nz * edge / 2
        open_.append(not on_arm(mx_, mz_))
    s = 0.0
    for i in range(n):
        a, b = hull[i], hull[(i + 1) % n]
        nx, nz = normals[i]
        l = math.hypot(b[0] - a[0], b[1] - a[1])
        va, vb = s / span * 2048, (s + l) / span * 2048
        s += l
        if not open_[i]:
            continue
        ao = (a[0] + nx * edge, a[1] + nz * edge)
        bo = (b[0] + nx * edge, b[1] + nz * edge)
        pa, pb = (a[0], a[1], u_in, va), (b[0], b[1], u_in, vb)
        qa, qb = (ao[0], ao[1], u_out, va), (bo[0], bo[1], u_out, vb)
        tris += [_cw(pa, pb, qb), _cw(pa, qb, qa)]
        # the round corner at b, between this edge's normal and the next's
        # (when the next edge is open too)
        if not open_[(i + 1) % n]:
            continue
        mx, mz = normals[(i + 1) % n]
        a0, a1 = math.atan2(nz, nx), math.atan2(mz, mx)
        turn = (a1 - a0) % (2 * math.pi)
        steps = max(1, int(math.ceil(turn / (math.pi / 8))))
        prev = qb
        for k in range(1, steps + 1):
            ang = a0 + turn * k / steps
            q = (b[0] + math.cos(ang) * edge, b[1] + math.sin(ang) * edge, u_out, vb)
            tris.append(_cw(pb, prev, q))
            prev = q
    keep = lambda ts: [t for t in ts if _area(t) > 1e-6]
    return keep(inner), keep(tris)


def _clip(poly, a, b, c):
    """Clip a convex polygon of (x, z) to the half-plane left of edge a->b of
    a triangle whose third corner c is inside."""
    def side(p):
        return (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])
    inside = side(c) > 0
    out = []
    for i in range(len(poly)):
        p, q = poly[i], poly[(i + 1) % len(poly)]
        sp, sq = side(p), side(q)
        pin = sp >= 0 if inside else sp <= 0
        qin = sq >= 0 if inside else sq <= 0
        if pin:
            out.append(p)
        if pin != qin:
            t = sp / (sp - sq)
            out.append((p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t))
    return out


def _bary(t, x, z):
    (ax, az, *_), (bx, bz, *_), (cx, cz, *_) = t
    den = (bz - cz) * (ax - cx) + (cx - bx) * (az - cz)
    l0 = ((bz - cz) * (x - cx) + (cx - bx) * (z - cz)) / den
    l1 = ((cz - az) * (x - cx) + (ax - cx) * (z - cz)) / den
    return l0, l1, 1.0 - l0 - l1


def cut(tri, size, spacing):
    """{(patch x, patch z): [(p0, p1, p2)]}: a triangle cut along the terrain
    grid's cells and their diagonals, each piece inside one terrain triangle,
    its (u, v) carried affinely."""
    half = size * spacing / 2
    ox, oz = half, half - spacing
    xs = [p[0] for p in tri]
    zs = [p[1] for p in tri]
    c0, c1 = int(math.floor((min(xs) + ox) / spacing)), int(math.floor((max(xs) + ox) / spacing))
    r0, r1 = int(math.floor((min(zs) + oz) / spacing)), int(math.floor((max(zs) + oz) / spacing))
    poly0 = [(p[0], p[1]) for p in tri]
    out = {}
    for r in range(max(r0, 0), min(r1, size - 2) + 1):
        for c in range(max(c0, 0), min(c1, size - 2) + 1):
            x0, z0 = c * spacing - ox, r * spacing - oz
            x1, z1 = x0 + spacing, z0 + spacing
            # the cell's two triangles: (x0,z0) (x1,z0) (x0,z1) and (x1,z0) (x1,z1) (x0,z1)
            for t in (((x0, z0), (x1, z0), (x0, z1)), ((x1, z0), (x1, z1), (x0, z1))):
                poly = poly0
                for i in range(3):
                    poly = _clip(poly, t[i], t[(i + 1) % 3], t[(i + 2) % 3])
                    if len(poly) < 3:
                        break
                if len(poly) < 3:
                    continue
                pts = []
                for x, z in poly:
                    l0, l1, l2 = _bary(tri, x, z)
                    pts.append((x, z, l0 * tri[0][2] + l1 * tri[1][2] + l2 * tri[2][2],
                                l0 * tri[0][3] + l1 * tri[1][3] + l2 * tri[2][3]))
                key = (c // tl.PATCH, r // tl.PATCH)
                for i in range(1, len(pts) - 1):
                    piece = _cw(pts[0], pts[i], pts[i + 1])
                    if _area(piece) > 1e-4:
                        out.setdefault(key, []).append(piece)
    return out


def mesh_roads(doc):
    """The roads a decals document draws as meshes: its "roads" with "mesh":
    true (laid as decals too, the fallback the port hides) and its "ribbons"
    (meshes only)."""
    roads = (list(doc.get("roads", [])) if doc.get("mesh") else []) + list(doc.get("ribbons", []))
    return [r for r in roads if len(_clean(r.get("points", []))) >= 2]


def hidden_textures(doc):
    """The decal textures the port hides where it draws road meshes: the
    "mesh" roads' own (their decals are only the fallback), and (0.418) their
    family's junction pieces (_t, _cross: the fallback's T and cross pieces
    and plain-patch middles, whose dark shoulders showed past the meshes'
    soft edges as wedges at the junctions)."""
    if not doc.get("mesh"):
        return set()
    out = set()
    for r in doc.get("roads", []):
        t = r["texture"]
        out.add(t.lower())
        for kind in ("t", "cross"):
            j = td.junction_texture(t, kind)
            if j:
                out.add(j.lower())
    return out


def deck_squares(doc):
    """0.470: a decals document's "under_decks" ([x, z, ux, uz, half along,
    half across] each: a bridge's deck, its middle, its line's direction and
    half its length and width; more values after these are the map's own)
    as four-corner squares. No road is drawn
    inside one, mesh or decal (the deck carries the road over a cut the road
    would otherwise drape into)."""
    out = []
    for d in doc.get("under_decks", []):
        x, z, ux, uz, ha, hw = (float(v) for v in d[:6])
        ln = math.hypot(ux, uz) or 1.0
        ux, uz = ux / ln, uz / ln
        out.append([(x + ux * a - uz * w, z + uz * a + ux * w) for a, w in ((-ha, -hw), (ha, -hw), (ha, hw), (-ha, hw))])
    return out


def in_square(square, x, z):
    """Whether (x, z) lies inside a convex four-corner square."""
    sides = [(b[0] - a[0]) * (z - a[1]) - (b[1] - a[1]) * (x - a[0]) for a, b in zip(square, square[1:] + square[:1])]
    return all(v >= 0 for v in sides) or all(v <= 0 for v in sides)


PIECE_ARMS = {"cross": 4, "t": 3}
PIECE_SLACK = 10.0          # degrees: a listed junction's arm may be this far off angle + k x 90
# 0.429: where retail's _t and _cross pieces (sw, nw, nk, ne alike) aren't see-through,
# as shares of the square: the road across them spans u 66 to 190 of 256 (all of v),
# the arms v 64 to 188 (the rest of u). Their alpha is 0 outside down to the 4x4 mip;
# the 2x2 and 1x1 levels are 119 to 187 throughout, so a far-off square drew its
# corners as sand (the squares that went away up close)
PIECE_BARS = ((66 / 256, 191 / 256), (64 / 256, 189 / 256))


def _arms(pts, x, z, span):
    """The directions (radians) a polyline leaves (x, z) by, as find_junctions
    counts them: along it half a span (at least 4 m) each way, where it goes on."""
    d, _, s = td._nearest_on(pts, x, z)
    total = td._length(pts)
    step = max(span / 2, 4.0)
    out = []
    for t in (s + step, s - step):
        if 0 <= t <= total and (t > s and total - s > span / 4 or t < s and s > span / 4):
            px, pz = td._point_at(pts, t)
            out.append(math.atan2(pz - z, px - x))
    return d, out


def listed_piece(doc, entry):
    """(square corners, triangles, None) for one "junctions_at" entry, or
    (None, None, reason) when its arms don't fit the piece: a square "span" a
    side centred on (x, z), mapped as retail's decal pieces (2048 to the side,
    u along "angle", v square to it; a T's stem leaves by u+)."""
    allr = list(doc.get("roads", [])) + list(doc.get("ribbons", []))
    x, z = float(entry["x"]), float(entry["z"])
    span = float(entry.get("span", 26.0))
    tex = str(entry.get("texture", ""))
    kind = "cross" if tex.lower().endswith("_cross") else "t" if tex.lower().endswith("_t") else None
    if not kind:
        return None, None, f"texture {tex!r} is neither a _cross nor a _t piece"
    ang = math.radians(float(entry.get("angle", 0.0)))
    dirs = []
    for k in entry.get("roads", []):
        if not 0 <= int(k) < len(allr):
            return None, None, f"road {k} isn't in roads + ribbons"
        pts = _clean(allr[int(k)].get("points", []))
        if len(pts) < 2:
            continue
        d, arms = _arms(pts, x, z, span)
        if d > JUNCTION_TOLERANCE:
            return None, None, f"road {k} passes {d:.1f} m from the junction"
        for a in arms:
            if not any(abs((a - b + math.pi) % (2 * math.pi) - math.pi) < math.radians(td.ARM_MERGE) for b in dirs):
                dirs.append(a)
    if len(dirs) != PIECE_ARMS[kind]:
        return None, None, f"{len(dirs)} arms for a {kind} piece"
    steps = set()
    for a in dirs:
        rel = math.degrees((a - ang) % (2 * math.pi))
        k = int(round(rel / 90.0)) % 4
        if abs(rel - round(rel / 90.0) * 90.0) > PIECE_SLACK:
            return None, None, f"an arm at {math.degrees(a):.0f} degrees is off the piece's square ({math.degrees(ang):.0f} + k x 90)"
        steps.add(k)
    if kind == "t" and steps != {0, 1, 3}:
        return None, None, "the T's stem doesn't leave along its angle (u+) with the road it joins across it"
    if len(steps) != len(dirs):
        return None, None, "two arms leave by the same side"
    ux, uz = math.cos(ang), math.sin(ang)
    vx, vz = -uz, ux
    h = span / 2

    def corner(su, sv):
        a, b = (su - 0.5) * span, (sv - 0.5) * span
        px, pz = x + ux * a + vx * b, z + uz * a + vz * b
        return (px, pz, su * 2048, sv * 2048)
    square = [(x + ux * a + vx * b, z + uz * a + vz * b) for a, b in ((-h, -h), (h, -h), (h, h), (-h, h))]
    # 0.429: only the road part of the piece (PIECE_BARS), not its see-through
    # corners, which the texture's last mip levels turn sand-coloured at a distance
    (u0, u1), (v0, v1) = PIECE_BARS
    rects = [(u0, 0.0, u1, 1.0), (u1, v0, 1.0, v1)]         # the road across, the arm leaving by u+
    if kind == "cross":
        rects.append((0.0, v0, u0, v1))
    tris = []
    for a0, b0, a1, b1 in rects:
        c00, c10, c11, c01 = corner(a0, b0), corner(a1, b0), corner(a1, b1), corner(a0, b1)
        tris += [_cw(c00, c10, c11), _cw(c00, c11, c01)]
    return square, tris, None


def _outside(tri, square):
    """The parts of a triangle outside a convex square (counter-clockwise or
    not), as triangles carrying (u, v) affinely."""
    poly = [(p[0], p[1]) for p in tri]
    cx = sum(p[0] for p in square) / 4
    cz = sum(p[1] for p in square) / 4
    out = []
    for i in range(4):
        a, b = square[i], square[(i + 1) % 4]
        # the far side of edge a-b (away from the centre), then go on with the near side
        mirror = (a[0] + b[0] - cx, a[1] + b[1] - cz)       # the centre reflected across the edge
        far = _clip(poly, a, b, mirror)
        if len(far) >= 3:
            out.append(far)
        poly = _clip(poly, a, b, (cx, cz))
        if len(poly) < 3:
            break
    tris = []
    for piece in out:
        pts = []
        for px, pz in piece:
            ls = _bary(tri, px, pz)
            pts.append((px, pz, sum(l * p[2] for l, p in zip(ls, tri)), sum(l * p[3] for l, p in zip(ls, tri))))
        for i in range(1, len(pts) - 1):
            t = _cw(pts[0], pts[i], pts[i + 1])
            if _area(t) > 1e-4:
                tris.append(t)
    return tris


def build(doc, size, spacing, warnings=None):
    """{(px, pz): [(layer, texture, [triangles])]} for a decals document's
    mesh roads (mesh_roads), in drawing order. warnings: a list for
    "junctions_at" entries that fell back to the plain surface."""
    roads = mesh_roads(doc)
    groups = {}

    def add(layer, texture, tris):
        for t in tris:
            for key, pieces in cut(t, size, spacing).items():
                groups.setdefault(key, {}).setdefault((layer, texture), []).extend(pieces)
    # 0.419: listed junctions ("junctions_at") with the game's own marked pieces
    pieces = []
    for n, entry in enumerate(doc.get("junctions_at", [])):
        square, tris, why = listed_piece(doc, entry)
        if square is None:
            if warnings is not None:
                warnings.append(f"junctions_at[{n}] ({entry.get('x')}, {entry.get('z')}): {why}; "
                                f"laid as the plain surface")
            continue
        pieces.append((float(entry["x"]), float(entry["z"]), float(entry.get("span", 26.0)), square))
        add(JUNCTION_LAYER, entry["texture"], tris)
    # 0.432: each piece's bounding box, so a triangle is clipped only by the
    # pieces it can touch (every triangle against every piece took a big map's 209
    # junctions minutes)
    boxes = [(min(p[0] for p in sq), min(p[1] for p in sq), max(p[0] for p in sq), max(p[1] for p in sq), sq)
             for _, _, _, sq in pieces]
    boxes += [(min(p[0] for p in sq), min(p[1] for p in sq), max(p[0] for p in sq), max(p[1] for p in sq), sq)
              for sq in deck_squares(doc)]                # 0.470: no road under a bridge's deck
    for road in roads:
        out = []
        for t in ribbon(road):
            x0, x1 = min(p[0] for p in t), max(p[0] for p in t)
            z0, z1 = min(p[1] for p in t), max(p[1] for p in t)
            tris = [t]
            for bx0, bz0, bx1, bz1, square in boxes:     # the arms stop at the piece's edge
                if x1 < bx0 or x0 > bx1 or z1 < bz0 or z0 > bz1:
                    continue
                tris = [p for u in tris for p in _outside(u, square)]
            out += tris
        add(_kind(road), road["texture"], out)
    surface = doc.get("junction_texture")
    if doc.get("junctions", True) and surface:
        for j in td.find_junctions(roads, JUNCTION_TOLERANCE):
            if any(math.hypot(j[0] - px, j[1] - pz) < sp / 2 for px, pz, sp, _ in pieces):
                continue        # 0.419: a listed junction's piece covers it
            dirs = j[2]
            turn = abs(math.degrees((dirs[0] - dirs[1] + math.pi) % (2 * math.pi) - math.pi))
            if len(dirs) == 2 and turn >= td.STRAIGHT_ENDS:
                continue        # 0.417: two road pieces meeting end to end, nearly straight: no surface
            inner, fringe = junction_surface(roads, j, tuple(doc.get("junction_fade", JUNCTION_FADE)))
            add(JUNCTION_LAYER, surface, inner)
            add(JUNCTION_LAYER, j[4], fringe)        # the widest road's own texture
    return {key: [(layer, tex, tris) for (layer, tex), tris in sorted(g.items(), key=lambda kv: kv[0])]
            for key, g in groups.items()}


def fingerprint(size, spacing, heights):
    """What the port checks a loaded map against: size, spacing and eight
    heights (m) at fixed grid vertices."""
    picks = [(size * i // 9 + 1, size * ((i * 5) % 9) // 9 + 1) for i in range(1, 9)]
    return size, spacing, [(c, r, heights[r][c]) for c, r in picks]


def game_colour(c):
    """A COLR word (X1R5G5B5) as the game's terrain vertex colour (D3DCOLOR,
    0x21CE6B: its low five bits become red, its high five blue; alpha FF)."""
    return 0xFF000000 | (c & 31) << 19 | ((c >> 5) & 31) << 11 | ((c >> 10) & 31) << 3


def _vertex_colour(colours, side, px, pz, x, z, spacing, ox, oz):
    """The terrain's lighting at world (x, z) in patch (px, pz): its
    triangle's three vertex colours (that patch's COLR copy) blended."""
    gx, gz = (x + ox) / spacing - px * tl.PATCH, (z + oz) / spacing - pz * tl.PATCH
    i, j = min(max(int(math.floor(gx)), 0), tl.PATCH - 1), min(max(int(math.floor(gz)), 0), tl.PATCH - 1)
    fx, fz = gx - i, gz - j
    vals = colours[pz * side + px]

    def rgb(a, b):
        c = game_colour(vals[(j + b) * tl.VERTS + i + a])
        return (c >> 16) & 255, (c >> 8) & 255, c & 255
    if fx + fz <= 1:
        w = ((1 - fx - fz, rgb(0, 0)), (fx, rgb(1, 0)), (fz, rgb(0, 1)))
    else:
        w = ((1 - fz, rgb(1, 0)), (1 - fx, rgb(0, 1)), (fx + fz - 1, rgb(1, 1)))
    r, g, b = (min(255, max(0, int(round(sum(k * c[n] for k, c in w))))) for n in range(3))
    return 0xFF000000 | r << 16 | g << 8 | b


def pack(meshes, textures, size, spacing, heights, colours=None, hide=()):
    """The bytes of one map's section of the roads file:
        "FRD1", u32 section bytes, u16 size, u16 hide (a DTEX bit mask: the
        decal textures the port leaves undrawn on patches it draws roads on),
        f32 spacing,
        8 x (u16 col, u16 row, f32 height),
        u16 patch count, u16 0, then per patch:
          u16 px, u16 pz, u16 batch count, u16 0, per batch:
            u8 DTEX index, u8 layer, u16 0, u32 vertex count (a triangle list),
            per vertex: f32 x, f32 z, s16 u, s16 v (1/2048ths; u, v made
            small per triangle, as the texture repeats every 2048),
            u32 colour (the game's D3DCOLOR: the terrain's lighting there,
            from COLR; white without).
    textures: the map's DTEX list (a batch's texture must be in it);
    colours: the map's COLR (terrain_layers.decode_colr), per patch."""
    half = size * spacing / 2
    ox, oz = half, half - spacing
    side = size // tl.PATCH
    size_, spacing_, picks = fingerprint(size, spacing, heights)
    names = [t.lower() for t in textures]
    mask = 0
    for t in hide:
        if t.lower() in names and names.index(t.lower()) < 16:
            mask |= 1 << names.index(t.lower())
    body = [struct.pack("<HHf", size_, mask, spacing_)]
    for c, r, h in picks:
        body.append(struct.pack("<HHf", c, r, h))
    body.append(struct.pack("<HH", len(meshes), 0))
    for (px, pz), batches in sorted(meshes.items()):
        body.append(struct.pack("<HHHH", px, pz, len(batches), 0))
        for layer, tex, tris in batches:
            if tex.lower() not in names:
                raise ValueError(f"road texture {tex!r} isn't among the map's decal textures")
            body.append(struct.pack("<BBHI", names.index(tex.lower()), layer, 0, len(tris) * 3))
            for t in tris:
                du = math.floor(min(p[2] for p in t) / 2048) * 2048
                dv = math.floor(min(p[3] for p in t) / 2048) * 2048
                for x, z, u, v in t:
                    c = _vertex_colour(colours, side, px, pz, x, z, spacing, ox, oz) if colours else 0xFFFFFFFF
                    body.append(struct.pack("<ffhhI", x, z, _s16(u - du), _s16(v - dv), c))
    data = b"".join(body)
    return MAGIC + struct.pack("<I", len(data) + 8) + data


def _s16(v):
    return max(-32768, min(32767, int(round(v))))
