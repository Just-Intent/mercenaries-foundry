"""Models: a "Model" record (modl) plus a "segments" record with the same key.

modl (uncompressed):
    NAME   model name
    NODE   root node name
    INFO   u16 version (9), u16 piece count, u16 0, u16 flags (0x100),
           float[6] quantization box (min xyz, max xyz),
           float[6] bounds (min xyz, max xyz),
           u32 joint count, float[4] level-of-detail distances, float, u8
    SKEL   NBNS (u32 joint count), FSBI, JONT per joint:
           name\\0, quaternion (x y z w), translation (x y z), parent\\0

segments: CSEG = u32 size, u32 compressed size, compressed ucfb tree (same
scheme as scripts) of segm chunks, plus optional cshp (collision, not decoded):
    INFO   u32 vertex count, u32 index count, u32 stride (low 16 bits; bit 16 =
           vertices carry a bone index), u32 level-of-detail bitmask
    MTRL   u32 shader?, u32 joint name hash, u32 joint/state hash?, u32 texture
           name hash, then 3 words not understood
    VBUF   per vertex: s16 x3 position (relative to the quantization box),
           u16 bone index (0 unless flagged), u32 normal (11:11:10 signed),
           u8 x4 colour (BGRA), s16 x2 texture coordinates (/2048);
           28-byte vertices carry 8 more bytes, not understood
    IBUF   u16 triangle strip; repeated indices join strips

Each piece's positions are local to its joint; joints chain to the root.
Established from retail data: see docs/formats/dsk.md.
"""
import math
import struct
from dataclasses import dataclass, field

from . import script, ucfb
from .hashing import name_hash

MODEL = name_hash("Model")
SEGMENTS = name_hash("segments")


@dataclass
class Joint:
    name: str
    rotation: tuple   # quaternion x, y, z, w
    translation: tuple
    parent: str


@dataclass
class Piece:
    lod_mask: int
    joint: int          # joint name hash
    texture: int        # texture name hash
    material: tuple     # all MTRL words
    positions: list     # in model space (joint transforms applied)
    normals: list
    uvs: list
    colors: list        # (r, g, b, a) bytes
    bones: list         # per-vertex bone index, or None
    triangles: list     # (a, b, c) vertex indices


@dataclass
class Model:
    name: str
    node: str
    bounds: tuple
    lod_distances: tuple
    joints: list
    pieces: list = field(default_factory=list)
    collision: list = field(default_factory=list)   # collision.Shape

    def collision_triangles(self):
        """Collision boxes and meshes as model-space triangles."""
        from . import collision as coll
        xforms = joint_transforms(self.joints)
        out = []
        for shape in self.collision:
            rot, pos = xforms.get(shape.joint, ((0.0, 0.0, 0.0, 1.0), (0.0, 0.0, 0.0)))
            place = lambda p: tuple(a + b for a, b in zip(_qrot(rot, p), pos))
            for box in shape.boxes:
                out += [tuple(place(v) for v in t) for t in coll.box_triangles(box)]
            for a, b, c in shape.triangles:
                out.append((place(shape.vertices[a]), place(shape.vertices[b]), place(shape.vertices[c])))
        return out

    def lods(self):
        """Level numbers used by any piece (0 = most detailed)."""
        used = 0
        for p in self.pieces:
            used |= p.lod_mask
        return [i for i in range(32) if used >> i & 1]

    def at_lod(self, lod, damaged=False):
        """Pieces drawn at a level of detail. Vehicles carry pristine and
        damaged copies of body panels (joints named segment_pristine_* and
        segment_damage_*); only one state is returned."""
        names = {name_hash(j.name): j.name.lower() for j in self.joints}
        hide = "segment_pristine" if damaged else "segment_damage"
        out = []
        for p in self.pieces:
            if not p.lod_mask >> lod & 1:
                continue
            if names.get(p.joint, "").startswith(hide):
                continue
            out.append(p)
        return out


def _qmul(a, b):
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return (aw * bx + ax * bw + ay * bz - az * by,
            aw * by - ax * bz + ay * bw + az * bx,
            aw * bz + ax * by - ay * bx + az * bw,
            aw * bw - ax * bx - ay * by - az * bz)


def _qrot(q, v):
    x, y, z, w = q
    vx, vy, vz = v
    tx, ty, tz = 2 * (y * vz - z * vy), 2 * (z * vx - x * vz), 2 * (x * vy - y * vx)
    return (vx + w * tx + (y * tz - z * ty),
            vy + w * ty + (z * tx - x * tz),
            vz + w * tz + (x * ty - y * tx))


def _signed(v, bits):
    return v - (1 << bits) if v >= 1 << (bits - 1) else v


def unpack_normal(word):
    return (_signed(word & 0x7FF, 11) / 1023,
            _signed(word >> 11 & 0x7FF, 11) / 1023,
            _signed(word >> 22 & 0x3FF, 10) / 511)


def strip_to_triangles(indices):
    tris = []
    for i in range(2, len(indices)):
        a, b, c = indices[i - 2], indices[i - 1], indices[i]
        if a == b or b == c or a == c:
            continue
        tris.append((b, a, c) if i % 2 else (a, b, c))
    return tris


def read_joints(skel: bytes) -> list:
    out = []
    for tag, body in ucfb.iter_chunks(skel):
        if tag != b"JONT":
            continue
        end = body.index(b"\0")
        name = body[:end].decode("latin-1")
        rot = struct.unpack_from("<4f", body, end + 1)
        pos = struct.unpack_from("<3f", body, end + 17)
        parent = body[end + 29:].split(b"\0", 1)[0].decode("latin-1")
        out.append(Joint(name, rot, pos, parent))
    return out


def joint_transforms(joints) -> dict:
    """Model-space (rotation, translation) for each joint, keyed by name hash."""
    by_name = {j.name.lower(): j for j in joints}
    done = {}

    def resolve(name, depth=0):
        key = name.lower()
        if key in done:
            return done[key]
        j = by_name[key]
        # Stored quaternions are unit length only to ~1e-3; normalise so the
        # transform is a pure rotation (and exactly invertible on import).
        norm = math.sqrt(sum(c * c for c in j.rotation)) or 1.0
        rot, pos = tuple(c / norm for c in j.rotation), j.translation
        parent = j.parent.lower()
        if parent and parent in by_name and parent != key and depth < 64:
            prot, ppos = resolve(parent, depth + 1)
            pos = tuple(a + b for a, b in zip(_qrot(prot, pos), ppos))
            rot = _qmul(prot, rot)
        done[key] = (rot, pos)
        return done[key]

    return {name_hash(j.name): resolve(j.name) for j in joints}


def skeleton(model_record: bytes) -> list:
    """A model record's joints (none for a model without SKEL)."""
    fields = dict(ucfb.iter_chunks(ucfb.unwrap(model_record, b"modl")))
    return read_joints(fields[b"SKEL"]) if b"SKEL" in fields else []


def model_name(model_record: bytes) -> str:
    fields = dict(ucfb.iter_chunks(ucfb.unwrap(model_record, b"modl")))
    return fields.get(b"NAME", b"").split(b"\0", 1)[0].decode("latin-1")


def decode(model_record: bytes, segments_record: bytes) -> Model:
    fields = dict(ucfb.iter_chunks(ucfb.unwrap(model_record, b"modl")))
    info = fields[b"INFO"]
    box = struct.unpack_from("<12f", info, 8)
    qmin, qmax = box[0:3], box[3:6]
    lods = struct.unpack_from("<4f", info, 60) if len(info) >= 76 else ()
    joints = read_joints(fields[b"SKEL"]) if b"SKEL" in fields else []
    model = Model(
        name=fields[b"NAME"].split(b"\0", 1)[0].decode("latin-1"),
        node=fields.get(b"NODE", b"").split(b"\0", 1)[0].decode("latin-1"),
        bounds=(box[6:9], box[9:12]),
        lod_distances=lods,
        joints=joints,
    )
    xforms = joint_transforms(joints)
    centre = [(qmin[k] + qmax[k]) / 2 for k in range(3)]
    half = [(qmax[k] - qmin[k]) / 2 for k in range(3)]

    cseg = ucfb.unwrap(segments_record, b"CSEG")
    size, _ = struct.unpack_from("<II", cseg)
    tree = script.decompress(cseg[8:], size)
    roots = list(ucfb.iter_chunks(tree))
    if not roots or roots[0][0] != b"ucfb":
        raise ValueError("segments record does not hold a ucfb tree")
    for tag, body in ucfb.iter_chunks(roots[0][1]):
        if tag == b"cshp":
            from . import collision as coll
            model.collision += coll.parse(body)
            continue
        if tag != b"segm":
            continue
        seg = dict(ucfb.iter_chunks(body))
        nv, ni, stride_word, lod_mask = struct.unpack_from("<4I", seg[b"INFO"])
        stride = stride_word & 0xFFFF
        skinned = bool(stride_word & 0x10000)
        mtrl = struct.unpack(f"<{len(seg[b'MTRL']) // 4}I", seg[b"MTRL"])
        rot, pos = xforms.get(mtrl[1], ((0.0, 0.0, 0.0, 1.0), (0.0, 0.0, 0.0)))
        vb = seg[b"VBUF"]
        if len(vb) < nv * stride or stride < 20:
            raise ValueError(f"{model.name}: vertex buffer too short")
        piece = Piece(lod_mask, mtrl[1], mtrl[3] if len(mtrl) > 3 else 0, mtrl,
                      [], [], [], [], [] if skinned else None, [])
        for i in range(nv):
            o = i * stride
            qx, qy, qz, bone, nrm = struct.unpack_from("<3hHI", vb, o)
            local = (centre[0] + half[0] * qx / 32767,
                     centre[1] + half[1] * qy / 32767,
                     centre[2] + half[2] * qz / 32767)
            piece.positions.append(tuple(a + b for a, b in zip(_qrot(rot, local), pos)))
            piece.normals.append(_qrot(rot, unpack_normal(nrm)))
            b, g, r, a = vb[o + 12:o + 16]
            piece.colors.append((r, g, b, a))
            u, v = struct.unpack_from("<2h", vb, o + 16)
            piece.uvs.append((u / 2048, v / 2048))
            if skinned:
                piece.bones.append(bone)
        indices = struct.unpack(f"<{ni}H", seg[b"IBUF"][:ni * 2])
        if indices and max(indices) >= nv:
            raise ValueError(f"{model.name}: index out of range")
        piece.triangles = strip_to_triangles(indices)
        model.pieces.append(piece)
    return model


def find(archives, name):
    """Look up a model by name (or 8-digit key) across archives.
    Returns (model_record, segments_record)."""
    key = int(name, 16) if len(name) == 8 and all(c in "0123456789abcdefABCDEF" for c in name) else name_hash(name)
    found = {}
    for arc in archives:
        with arc.path.open("rb") as f:
            for r in arc.records:
                if r.key == key and r.kind in (MODEL, SEGMENTS) and r.kind not in found:
                    f.seek(r.offset)
                    found[r.kind] = f.read(r.size)
    if MODEL not in found or SEGMENTS not in found:
        raise KeyError(f"model not found: {name}")
    return found[MODEL], found[SEGMENTS]


def piece_object_name(model: Model, index: int) -> str:
    """OBJ object name for a piece: p<index>_<joint>. model-import matches
    edited objects back to pieces by the index."""
    names = {name_hash(j.name): j.name for j in model.joints}
    joint = names.get(model.pieces[index].joint, "")
    return f"p{index:03d}_{joint}" if joint else f"p{index:03d}"


def to_obj(model: Model, lod=0, texture_name=None, damaged=False) -> tuple:
    """Return (obj text, mtl text), turned half round (X and Z negated) as the
    glTF export: the game draws the decoded model that way round (front +z).
    Vertex colours are written as `v x y z r g b`."""
    texture_name = texture_name or (lambda h: f"{h:08X}")
    obj = [f"# {model.name}, level of detail {lod}" + (", damaged" if damaged else ""),
           f"mtllib {model.name}.mtl"]
    mtl, seen = [], set()
    base = 1
    chosen = {id(p) for p in model.at_lod(lod, damaged)}
    for index, p in enumerate(model.pieces):
        if id(p) not in chosen:
            continue
        tex = texture_name(p.texture)
        if tex not in seen:
            seen.add(tex)
            mtl += [f"newmtl {tex}", "Kd 1 1 1", f"map_Kd {tex}.png", ""]
        obj.append(f"o {piece_object_name(model, index)}")
        obj.append(f"usemtl {tex}")
        obj += [f"v {-x:.8f} {y:.8f} {-z:.8f} {c[0] / 255:.4f} {c[1] / 255:.4f} {c[2] / 255:.4f}"
                for (x, y, z), c in zip(p.positions, p.colors)]
        obj += [f"vt {u:.6f} {1 - v:.6f}" for u, v in p.uvs]
        obj += [f"vn {-x:.4f} {y:.4f} {-z:.4f}" for x, y, z in p.normals]
        for a, b, c in p.triangles:
            a, b, c = a + base, b + base, c + base  # a turn keeps the winding
            obj.append(f"f {a}/{a}/{a} {b}/{b}/{b} {c}/{c}/{c}")
        base += len(p.positions)
    return "\n".join(obj) + "\n", "\n".join(mtl)


def wheel_offsets(model: Model) -> list:
    """Model-space positions of a vehicle's wheel joints (wheel_fl, wheel_rr,
    ...): where the game draws its wheel model (geometrynameWheel), the same
    way on both sides (retail's wheel models are symmetric about x)."""
    tf = joint_transforms(model.joints)
    return [tf[name_hash(j.name)][1] for j in model.joints
            if j.name.lower().startswith("wheel_") and name_hash(j.name) in tf]


def preview_png(model: Model, lod=0, size=512, yaw=35.0, pitch=-25.0, damaged=False,
                textures=None, collision=False, extra=None) -> bytes:
    """Shaded preview image, no dependencies.

    textures: optional {texture hash: (width, height, RGBA bytes)}; pieces
    with a texture are drawn with it (nearest sample), others flat.
    extra: (Model, lod, [offset, ...]) more models drawn at those
    model-space offsets: a vehicle's wheels at its wheel joints."""
    from . import png
    textures = textures or {}
    tris = []
    if collision:
        tris = [(list(t), [(0, 0)] * 3, None) for t in model.collision_triangles()]
    for p in ([] if collision else model.at_lod(lod, damaged)):
        tex = textures.get(p.texture)
        for t in p.triangles:
            tris.append(([p.positions[i] for i in t], [p.uvs[i] for i in t], tex))
    for em, elod, offsets in ([] if collision else (extra or [])):
        for p in em.at_lod(elod):
            tex = textures.get(p.texture)
            for o in offsets:
                for t in p.triangles:
                    tris.append(([tuple(a + b for a, b in zip(p.positions[i], o)) for i in t],
                                 [p.uvs[i] for i in t], tex))
    cy, sy = math.cos(math.radians(yaw)), math.sin(math.radians(yaw))
    cp, sp = math.cos(math.radians(pitch)), math.sin(math.radians(pitch))

    def view(v):
        x, y, z = v
        x, z = x * cy - z * sy, x * sy + z * cy
        y, z = y * cp - z * sp, y * sp + z * cp
        return x, y, z

    tris = [([view(v) for v in pos], uv, tex) for pos, uv, tex in tris]
    pts = [v for pos, _, _ in tris for v in pos] or [(0, 0, 0)]
    xs, ys = [v[0] for v in pts], [v[1] for v in pts]
    span = max(max(xs) - min(xs), max(ys) - min(ys)) or 1
    scale = size * 0.9 / span
    ox, oy = (max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2
    depth = [float("inf")] * (size * size)
    img = bytearray(bytes((40, 44, 52)) * (size * size))
    light = (0.4, 0.8, -0.45)
    for (p0, p1, p2), uvs, tex in tris:
        ux, uy, uz = p1[0] - p0[0], p1[1] - p0[1], p1[2] - p0[2]
        vx, vy, vz = p2[0] - p0[0], p2[1] - p0[1], p2[2] - p0[2]
        nx, ny, nz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
        ln = math.sqrt(nx * nx + ny * ny + nz * nz) or 1
        shade = 0.35 + 0.65 * abs(nx * light[0] + ny * light[1] + nz * light[2]) / ln
        sx = [(p[0] - ox) * scale + size / 2 for p in (p0, p1, p2)]
        syy = [size / 2 - (p[1] - oy) * scale for p in (p0, p1, p2)]
        zs = (p0[2], p1[2], p2[2])
        area = (sx[1] - sx[0]) * (syy[2] - syy[0]) - (sx[2] - sx[0]) * (syy[1] - syy[0])
        if abs(area) < 1e-9:
            continue
        flat = bytes((int(240 * shade), int(228 * shade), int(204 * shade)))
        for py in range(max(0, int(min(syy))), min(size, int(max(syy)) + 1)):
            for px in range(max(0, int(min(sx))), min(size, int(max(sx)) + 1)):
                fx, fy = px + 0.5, py + 0.5
                w0 = ((sx[1] - fx) * (syy[2] - fy) - (sx[2] - fx) * (syy[1] - fy)) / area
                w1 = ((sx[2] - fx) * (syy[0] - fy) - (sx[0] - fx) * (syy[2] - fy)) / area
                w2 = 1 - w0 - w1
                if w0 < 0 or w1 < 0 or w2 < 0:
                    continue
                z = w0 * zs[0] + w1 * zs[1] + w2 * zs[2]
                k = py * size + px
                if z >= depth[k]:
                    continue
                if tex:
                    tw, th, data = tex
                    u = w0 * uvs[0][0] + w1 * uvs[1][0] + w2 * uvs[2][0]
                    v = w0 * uvs[0][1] + w1 * uvs[1][1] + w2 * uvs[2][1]
                    o = ((int(v * th) % th) * tw + int(u * tw) % tw) * 4
                    if data[o + 3] < 128:
                        continue  # transparent texel
                    colour = bytes(int(c * shade) for c in data[o:o + 3])
                else:
                    colour = flat
                depth[k] = z
                img[k * 3:k * 3 + 3] = colour
    return png.encode(size, size, bytes(img), 3)


def renamed(model_record: bytes, name: str) -> bytes:
    """The Model record under another name (its NAME chunk): a copy for a new model."""
    body, pads = ucfb.unwrap(model_record, b"modl", with_pad=True)
    items, pad_last = ucfb.split(body)
    items = [(t, name.encode("latin-1") + b"\0" if t == b"NAME" else b) for t, b in items]
    return ucfb.wrap(b"modl", ucfb.pack_children(items, pad_last), pads)


def with_joint_pose(model_record: bytes, joint: str, rotation, translation) -> bytes:
    """The Model record with one joint's rest pose (its local rotation
    quaternion x, y, z, w and translation) replaced: a rig drawn as a clip
    leaves it (retail's allies HQ chair, seated)."""
    body, pads = ucfb.unwrap(model_record, b"modl", with_pad=True)
    items, pad_last = ucfb.split(body)
    found = False
    out = []
    for t, b in items:
        if t == b"SKEL":
            skel_items, skel_pad = ucfb.split(b)
            new = []
            for st, sb in skel_items:
                if st == b"JONT":
                    end = sb.index(b"\0")
                    if sb[:end].decode("latin-1").lower() == joint.lower():
                        sb = (sb[:end + 1] + struct.pack("<4f", *rotation) + struct.pack("<3f", *translation)
                              + sb[end + 29:])
                        found = True
                new.append((st, sb))
            b = ucfb.pack_children(new, skel_pad)
        out.append((t, b))
    if not found:
        raise ValueError(f"the model has no joint {joint!r}")
    return ucfb.wrap(b"modl", ucfb.pack_children(out, pad_last), pads)


def without_shadow(model_record: bytes) -> bytes:
    """The Model record without its shadow mesh (modl's shdw chunk). 98
    retail models carry one (vehicles: the game draws their shadow from it,
    not from the drawn pieces); 2,199 have none. A new model built on a
    vehicle keeps the base's shadow unless this takes it out."""
    body, pads = ucfb.unwrap(model_record, b"modl", with_pad=True)
    items, pad_last = ucfb.split(body)
    items = [(t, b) for t, b in items if t != b"shdw"]
    return ucfb.wrap(b"modl", ucfb.pack_children(items, pad_last), pads)


def has_shadow(model_record: bytes) -> bool:
    return any(t == b"shdw" for t, _ in ucfb.iter_chunks(ucfb.unwrap(model_record, b"modl")))


def without_collision(segments_record: bytes) -> bytes:
    """The segments record with its collision (cshp) taken out: a new model
    made from another gets collision fitted to its own pieces instead."""
    cseg, cseg_pad = ucfb.unwrap(segments_record, b"CSEG", with_pad=True)
    size, _ = struct.unpack_from("<II", cseg)
    tree = script.decompress(cseg[8:], size)
    roots, tree_pad = ucfb.split(tree)
    items, pad_last = ucfb.split(roots[0][1])
    items = [(t, b) for t, b in items if t != b"cshp"]
    new_tree = ucfb.pack_children([(b"ucfb", ucfb.pack_children(items, pad_last))], tree_pad)
    packed = script.compress(new_tree)
    return ucfb.wrap(b"CSEG", struct.pack("<II", len(new_tree), len(packed)) + packed, cseg_pad)


def has_collision(segments_record: bytes) -> bool:
    """Whether the segments record holds collision (cshp)."""
    cseg = ucfb.unwrap(segments_record, b"CSEG")
    size, _ = struct.unpack_from("<II", cseg)
    roots = list(ucfb.iter_chunks(script.decompress(cseg[8:], size)))
    return any(t == b"cshp" for t, _ in ucfb.iter_chunks(roots[0][1]))


def with_collision_of(segments_record: bytes, base_segments_record: bytes) -> bytes:
    """The segments record with its own collision (cshp) replaced by another
    record's (a new model's base: same skeleton, its joints the same): for a
    look-alike whose base's collision was tuned by hand (an aircraft's
    fuselage boxes, which landing and loading checks use), not fitted box by
    box to the new pieces."""
    def tree_of(rec):
        cseg, pad = ucfb.unwrap(rec, b"CSEG", with_pad=True)
        size, _ = struct.unpack_from("<II", cseg)
        return script.decompress(cseg[8:], size), pad

    tree, cseg_pad = tree_of(segments_record)
    base_tree, _ = tree_of(base_segments_record)
    roots, tree_pad = ucfb.split(tree)
    items, pad_last = ucfb.split(roots[0][1])
    base_items, _ = ucfb.split(ucfb.split(base_tree)[0][0][1])
    shapes = [(t, b) for t, b in base_items if t == b"cshp"]
    items = [(t, b) for t, b in items if t != b"cshp"] + shapes
    new_tree = ucfb.pack_children([(b"ucfb", ucfb.pack_children(items, pad_last))], tree_pad)
    packed = script.compress(new_tree)
    return ucfb.wrap(b"CSEG", struct.pack("<II", len(new_tree), len(packed)) + packed, cseg_pad)


def texture_hashes(segments_record: bytes) -> list:
    """The texture hashes the pieces draw (each segm MTRL's word 3, and word 4
    where a piece has a second texture), in order, without repeats."""
    cseg = ucfb.unwrap(segments_record, b"CSEG")
    size, _ = struct.unpack_from("<II", cseg)
    tree = script.decompress(cseg[8:], size)
    roots = list(ucfb.iter_chunks(tree))
    out = []
    for t, b in ucfb.iter_chunks(roots[0][1]):
        if t != b"segm":
            continue
        for pt, pb in ucfb.iter_chunks(b):
            if pt == b"MTRL":
                words = struct.unpack(f"<{len(pb) // 4}I", pb)
                for w in words[3:5]:
                    if w and w not in out:
                        out.append(w)
    return out


def retextured(segments_record: bytes, mapping: dict) -> bytes:
    """The segments record with its pieces' textures swapped: each MTRL word 3
    (the piece's texture) and word 4 (a second texture) found in mapping (old
    hash -> new hash) takes the new one."""
    cseg, cseg_pad = ucfb.unwrap(segments_record, b"CSEG", with_pad=True)
    size, _ = struct.unpack_from("<II", cseg)
    tree = script.decompress(cseg[8:], size)
    roots, tree_pad = ucfb.split(tree)
    items, pad_last = ucfb.split(roots[0][1])
    out = []
    for t, b in items:
        if t == b"segm":
            parts, segm_pad = ucfb.split(b)
            new_parts = []
            for pt, pb in parts:
                if pt == b"MTRL":
                    words = list(struct.unpack(f"<{len(pb) // 4}I", pb))
                    for i in (3, 4):
                        if i < len(words) and words[i] in mapping:
                            words[i] = mapping[words[i]]
                    pb = struct.pack(f"<{len(words)}I", *words) + pb[len(words) * 4:]
                new_parts.append((pt, pb))
            b = ucfb.pack_children(new_parts, segm_pad)
        out.append((t, b))
    new_tree = ucfb.pack_children([(b"ucfb", ucfb.pack_children(out, pad_last))], tree_pad)
    if new_tree == tree:
        return segments_record
    packed = script.compress(new_tree)
    return ucfb.wrap(b"CSEG", struct.pack("<II", len(new_tree), len(packed)) + packed, cseg_pad)


def set_lod_masks(segments_record: bytes, mask: int) -> bytes:
    """The segments record with every piece drawn at these levels of detail
    (its segm INFO's fourth word)."""
    cseg, cseg_pad = ucfb.unwrap(segments_record, b"CSEG", with_pad=True)
    size, _ = struct.unpack_from("<II", cseg)
    tree = script.decompress(cseg[8:], size)
    roots, tree_pad = ucfb.split(tree)
    items, pad_last = ucfb.split(roots[0][1])
    out = []
    for t, b in items:
        if t == b"segm":
            parts, segm_pad = ucfb.split(b)
            parts = [(pt, pb[:12] + struct.pack("<I", mask) + pb[16:] if pt == b"INFO" else pb) for pt, pb in parts]
            b = ucfb.pack_children(parts, segm_pad)
        out.append((t, b))
    new_tree = ucfb.pack_children([(b"ucfb", ucfb.pack_children(out, pad_last))], tree_pad)
    if new_tree == tree:
        return segments_record
    packed = script.compress(new_tree)
    return ucfb.wrap(b"CSEG", struct.pack("<II", len(new_tree), len(packed)) + packed, cseg_pad)


def drop_pieces(model_record: bytes, segments_record: bytes, positions) -> tuple:
    """(model, segments) without the pieces at these positions (their segm
    chunks, in order), the model's piece count following."""
    drop = set(positions)
    cseg, cseg_pad = ucfb.unwrap(segments_record, b"CSEG", with_pad=True)
    size, _ = struct.unpack_from("<II", cseg)
    tree = script.decompress(cseg[8:], size)
    roots, tree_pad = ucfb.split(tree)
    items, pad_last = ucfb.split(roots[0][1])
    out, k = [], 0
    for t, b in items:
        if t == b"segm":
            k += 1
            if k - 1 in drop:
                continue
        out.append((t, b))
    count = sum(1 for t, _ in out if t == b"segm")
    new_tree = ucfb.pack_children([(b"ucfb", ucfb.pack_children(out, pad_last))], tree_pad)
    packed = script.compress(new_tree)
    segments = ucfb.wrap(b"CSEG", struct.pack("<II", len(new_tree), len(packed)) + packed, cseg_pad)
    body, pads = ucfb.unwrap(model_record, b"modl", with_pad=True)
    mitems, mpad_last = ucfb.split(body)
    new_items = []
    for t, b in mitems:
        if t == b"INFO":
            info = bytearray(b)
            struct.pack_into("<H", info, 2, count)
            b = bytes(info)
        new_items.append((t, b))
    return ucfb.wrap(b"modl", ucfb.pack_children(new_items, mpad_last), pads), segments
