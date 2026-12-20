"""Models: new, copied and edited ones, their collision and swaps.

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


def _obj_settings(text):
    first = next((l for l in text.splitlines() if l.startswith("#")), "")
    m = re.search(r"level of detail (\d+)", first)
    return (int(m.group(1)) if m else 0), ("damaged" in first)

def _glb_textures(data, name, f, result):
    """A glTF model's own textures (materials that aren't the game's
    textures) added as <model>_<material>, and loaded wherever the model is.
    Returns the import's material -> texture hash."""
    from .. import encounters, glb_textures
    have = getattr(data, "texture_keys", None)
    if have is None:
        have = data.texture_keys = {r.key for _, r in data.records(texture.TEXTURE)}
    have = have | {k for k, kind, _ in data.added() if kind == texture.TEXTURE}
    made, warnings = glb_textures.textures(f, name, lambda h: h in have)
    result.warnings += [f"model {name}: {w}" for w in warnings]
    for material, tex_name, w, h, rgba in made:
        key = name_hash(tex_name)
        body = texture.encode(texture.new(tex_name, w, h, rgba))
        if not data.replace_added(key, texture.TEXTURE, body):
            hit = [(a, r) for a, r in data.records(texture.TEXTURE) if r.key == key]
            if hit:
                for a, r in hit:
                    data.set(a, r, body)
            else:
                data.new("streamed.dsk", key, texture.TEXTURE, body)
        _warn_big_texture(result, f"model {name}: texture {tex_name}", len(body))
    # textures this file's materials name that the mod added for another
    # model (a damaged version sharing its building's texture), or the game's
    # own (a tank's track texture): they load wherever this model does too,
    # not only where that other model is
    added = {k for k, kind, _ in data.added() if kind == texture.TEXTURE}
    shared = []
    try:
        from .. import gltf_anim
        doc, _ = gltf_anim.load(f)
        for mat in doc.get("materials") or []:
            stem = re.sub(r"\.\d{3}$", "", mat.get("name", ""))
            if stem and name_hash(stem) in (added | have) and stem.lower() not in {t.lower() for _, t, *_ in made}:
                shared.append(stem)
    except (OSError, ValueError, KeyError):
        pass
    if made:
        result.changes.append(f"model {name}: textures from {f.name}: " + ", ".join(
            f"{t} ({w}x{h})" for _, t, w, h, _ in made))
    if made or shared:
        names = [t for _, t, *_ in made] + shared
        # every load list that loads the model loads them too (the mod's
        # layers, built earlier, and the game's own lists)
        LIST = name_hash("list")

        low_name = name.lower()

        def with_textures(text):
            if low_name not in text.lower():
                return None
            sections = encounters.parse_list(text)
            if name.lower() not in {m.lower() for m in sections.get("model", [])}:
                return None
            have_t = {t.lower() for t in sections.get("texture", [])}
            add = [t for t in names if t.lower() not in have_t]
            if not add:
                return None
            nl = "\r\n" if "\r\n" in text else "\n"
            if "texture" in sections:
                i = text.lower().index("[texture]") + len("[texture]")
                return text[:i] + nl + "".join(f"load {t}{nl}" for t in add) + text[i:]
            return text.rstrip() + f"{nl}{nl}[texture]{nl}{nl}" + "".join(f"load {t}{nl}" for t in add)
        for key, kind, archive in data.added():
            if kind == LIST:
                new = with_textures(data.find_added(key, LIST).decode("latin-1"))
                if new is not None:
                    data.replace_added(key, LIST, new.encode("latin-1"))
        for a, r in data.records(LIST):
            new = with_textures(data.current(a, r).decode("latin-1"))
            if new is not None:
                data.set(a, r, new.encode("latin-1"))
    return glb_textures.material_hash(made)

def _new_models(data, folder, result):
    """models/<name>.new.json {"base": "<a game model>"} with models/<name>.glb
    (or .gltf / .obj): a model under a new name. It starts as a copy of the
    base model (its skeleton and vertex format) without its collision; the
    file's pieces go in (pieces named p<n>, as an exported model's are, take
    the base's piece n's place; the base's other pieces go), with collision
    boxes fitted to them.
    Returns the names made (models/ then skips their files). On a vehicle
    base the boxes form a vehicle's two shapes (body and bullet hull)."""
    from .. import collision
    made = set()
    for spec in sorted((folder / "models").glob("*.new.json")) if (folder / "models").is_dir() else []:
        name = spec.name[:-len(".new.json")]
        where = f"models/{spec.name}"
        if not re.fullmatch(r"[A-Za-z0-9_\-]+", name):
            raise ValueError(f"{where}: a model name is letters, digits, _ and -")
        key = name_hash(name)
        if any(r.key == key and r.kind == model.MODEL for _, r in data.records(model.MODEL)):
            raise ValueError(f"{where}: the game already has a model named {name!r} (replace it with models/{name}.glb)")
        spec_doc = json.loads(spec.read_text(encoding="utf-8"))
        base = str(spec_doc.get("base") or "")
        # "shadow": false drops the base's shadow mesh (vehicles draw their
        # shadow from it: a drone on the Little Bird cast the Little Bird's)
        keep_shadow = spec_doc.get("shadow", True)
        if keep_shadow not in (True, False):
            raise ValueError(f"{where}: \"shadow\" is true (the base's, the default) or false (none)")
        # "centre_line": true on a wheel model: vehicles with it as their
        # geometryNameWheel draw their wheels at x 0 (a motorbike's pair as
        # one tyre; the physics wheels stay apart), with Foundry Console
        centre = spec_doc.get("centre_line", False)
        if centre not in (True, False):
            raise ValueError(f"{where}: \"centre_line\" is true or false")
        if centre:
            data.centre_wheels = getattr(data, "centre_wheels", set()) | {name}
        src = None
        for a in ("streamed.dsk", "locked.dsk"):
            if not (data.dir / a).exists():
                continue
            recs = {r.kind: r for r in data.archive(a).records
                    if r.key == name_hash(base) and r.kind in (model.MODEL, model.SEGMENTS)}
            if len(recs) == 2:
                src = (a, recs)
                break
        if not src:
            raise ValueError(f"{where}: \"base\" names no game model ({base!r})")
        if spec_doc.get("copy"):
            # not in made: models/<name>.glb (and .lod<N>.glb) then edit the
            # copy as they would edit a game model
            _copy_model(data, name, base, src, spec_doc, where, keep_shadow, result)
            continue
        files = [f for f in (folder / "models").glob(f"{name}.*") if f.suffix.lower() in (".glb", ".gltf", ".obj")]
        if not files:
            raise ValueError(f"{where}: no models/{name}.glb (or .gltf, .obj) with its pieces")
        f = files[0]
        a, recs = src
        # 0.352: "nocoll": ["rooftop*", "net"]: those pieces get no box (as
        # "nocoll" in a piece's name), without editing the file
        nocoll = spec_doc.get("nocoll") or []
        if isinstance(nocoll, str):
            nocoll = [nocoll]
        if not isinstance(nocoll, list) or not all(isinstance(p, str) for p in nocoll):
            raise ValueError(f"{where}: \"nocoll\" is a list of piece names (wildcards allowed)")
        mr = model.renamed(data.archive(a).read(recs[model.MODEL]), name)
        dropped_shadow = not keep_shadow and model.has_shadow(mr)
        if dropped_shadow:
            mr = model.without_shadow(mr)
        base_sr = data.archive(a).read(recs[model.SEGMENTS])
        base_shapes = model.decode(data.archive(a).read(recs[model.MODEL]), base_sr).collision
        vehicle = collision.is_vehicle_collision(base_shapes)
        # 0.598: a lorry or a wreck whose one body (15) does both jobs
        one_body = "_veh_" in base.lower() and bool(base_shapes) and all(sh.material == 15 for sh in base_shapes)
        sr = model.without_collision(base_sr)
        # none of the base's pieces stay: the file's pieces are all new
        empty = model.decode(mr, sr)
        if f.suffix.lower() == ".obj":
            text = f.read_text(encoding="utf-8", errors="replace")
            lod, damaged = _obj_settings(text)
            nm, ns, report = model_import.import_obj(mr, sr, text, lod, damaged, no_collision=nocoll,
                                                     fresh_bounds=True)
        else:
            from .. import gltf_model
            # 0.614: joints the .new.json poses with {"position", "rotation" or
            # "axis"} are posed first: the file's pieces bind to the new pose
            # and stay where it draws them (a drone's propeller on a rotor
            # joint turned to spin about the nose)
            mr, posed = _move_joints(mr, sr, spec_doc, where, posed_only=True)
            nm, ns, report = gltf_model.import_gltf(mr, sr, f, material_hash=_glb_textures(data, name, f, result),
                                                    no_collision=nocoll, fresh_bounds=True, fixed_joints=posed)
            if posed:
                result.changes.append(f"model {name}: joints posed, its pieces drawn on them ({', '.join(posed)})")
        # the base's pieces the file didn't take over (other levels of detail
        # or damage states the import left alone) go too; originals stay
        # first, in order, the file's new pieces after them
        kept = [i for i in range(len(empty.pieces)) if i not in set(report.removed)]
        in_file = set(report.edited) | set(report.kept)      # a piece the file has as exported stays too
        leftover = [j for j, i in enumerate(kept) if i not in in_file]
        if leftover:
            nm, ns = model.drop_pieces(nm, ns, leftover)
            # the base's other levels of detail went: what's left draws at all
            # of them (as the file's new pieces do), not only near ones
            all_lods = 0
            for p in empty.pieces:
                all_lods |= p.lod_mask
            ns = model.set_lod_masks(ns, all_lods)
        keep_base_collision = str(spec_doc.get("collision") or "").lower() == "base"
        if spec_doc.get("collision") not in (None, "base", "fitted", "mesh", "boxes"):
            raise ValueError(f"{where}: \"collision\" is \"base\" (keep the base model's), \"fitted\" "
                             f"(boxes fitted to the new pieces; the default), \"mesh\" (the pieces' own "
                             f"triangles, as retail's rocks and buildings) or \"boxes\" (your own \"boxes\")")
        if spec_doc.get("collision") != "boxes" and spec_doc.get("boxes") is not None:
            raise ValueError(f"{where}: \"boxes\" go with \"collision\": \"boxes\"")
        if spec_doc.get("collision") == "boxes":
            # 0.510: the modder's own boxes (Gaza's L-shaped houses: one fitted
            # box per piece filled the cut-out corner; a mesh was too big)
            block, nboxes = _boxes_collision(nm, ns, spec_doc.get("boxes"), where,
                                             base_shapes if vehicle or one_body else ())
            if vehicle and collision.has_hull_body(base_shapes):
                block = _hull_body(block, name, result)
            ns = collision.segments_with_block(ns, block)
        elif spec_doc.get("collision") == "mesh":
            # a triangle mesh of the coarsest level of detail's pieces (rocks,
            # rubble, landmarks: boxes square off round shapes and stand over
            # low ones as walls)
            block, simplified = _mesh_collision(nm, ns, where, spec_doc.get("mesh_triangles"),
                                                skip=report.no_collision_pieces)
            ns = collision.segments_with_block(ns, block)
            n_tris = getattr(_mesh_collision, "last_count", 0)
            if n_tris > RETAIL_MESH_MOST:
                # 0.523: the game's collision routine 0x1AA640 has crashed or frozen
                # only on meshes this size (0.291, 0.400; Gaza 2026-12-12 twice on
                # gis_01978, gaza_rubble_b at 1,400)
                _risk(result, f"model {name}: a collision mesh of {n_tris} triangles (\"mesh_triangles\": "
                              f"{spec_doc.get('mesh_triangles')}); retail's largest has {RETAIL_MESH_MOST}, and "
                              f"the game's collision code (0x1AA640) has crashed or frozen only on meshes "
                              f"over a thousand. Leave \"mesh_triangles\" out (400), or use \"boxes\"")
            if simplified:
                result.changes.append(f"model {name}: collision mesh simplified from {simplified[0]} to "
                                      f"{simplified[1]} triangles (retail's largest has 404; set "
                                      f"\"mesh_triangles\" to change the limit)")
        elif keep_base_collision:
            # the base's own shapes: an aircraft's tuned fuselage boxes, not one
            # box per piece (a rotor's box held the extraction Black Hawk off
            # the ground and off its passengers, and made landing "too risky")
            ns = model.with_collision_of(ns, base_sr)
        elif vehicle and report.collision_boxes and len(model.decode(nm, ns).collision) == 1:
            # a vehicle's boxes as its two bodies: one shape alone becomes the
            # driving body and bullets pass through (collision.VEHICLE_BODY)
            ns = collision.split_segments_vehicle_boxes(ns)
            if collision.has_hull_body(base_shapes):
                ns = collision._edit_segments(ns, lambda b: _hull_body(b, name, result))
        elif one_body and report.collision_boxes and len(model.decode(nm, ns).collision) == 1:
            ns = collision.set_segments_flags(ns, {0: 15})
        nm, moved = _move_joints(nm, ns, spec_doc, where, posed_too=f.suffix.lower() == ".obj")
        result.warnings += [f"model {name}: {w}" for w in rotor_warnings(model.decode(nm, ns))]
        data.new("streamed.dsk", key, model.MODEL, nm)
        data.new("streamed.dsk", key, model.SEGMENTS, ns)
        _also_locked(data, key, nm, ns, spec_doc, where, result, name)
        made.add(name.lower())
        if moved:
            result.changes.append(f"model {name}: joints moved ({', '.join(moved)})")
        result.changes.append(f"model {name}: new, from {f.name} on {base}'s skeleton: {len(report.added)} pieces, "
                              + (f"{base}'s own collision" if keep_base_collision else
                                 f"{nboxes} collision boxes of its own (\"boxes\")" if spec_doc.get("collision") == "boxes" else
                                 f"a collision mesh of its own triangles ({len(model.decode(nm, ns).collision[0].triangles)})"
                                 if spec_doc.get("collision") == "mesh" else
                                 f"{report.collision_boxes} collision boxes")
                              + (f", {len(report.edited) + len(report.kept)} of the base's pieces kept from the file"
                                 if report.edited or report.kept else "")
                              + f" ({len(empty.pieces) - len(in_file)} of the base's pieces left out)"
                              + (", without the base's shadow" if dropped_shadow else ""))
        result.warnings += [f"model {name}: {w}" for w in report.warnings
                            if not ((vehicle or spec_doc.get("collision") in ("base", "mesh", "boxes")) and "solid collision box" in w)]
    return made

def _texture_names(data):
    """Texture hash -> name, from every load list's [texture] entries (the
    game's and the mod's) and the textures the mod added."""
    if getattr(data, "texture_names", None) is None:
        from .. import encounters
        names = {}
        LIST = name_hash("list")
        bodies = [data.current(a, r) for a, r in data.records(LIST)]
        bodies += [data.find_added(k, LIST) for k, kind, _ in data.added() if kind == LIST]
        for body in bodies:
            for t in encounters.parse_list(body.decode("latin-1")).get("texture", []):
                names.setdefault(name_hash(t), t)
        data.texture_names = names
    return data.texture_names

# Retail's triangle-mesh collision stays at 404 triangles or fewer (226
# shapes; craters, rocks, vehicles). A big mod's two physics failures, a freeze
# (0.291) and a crash (0.400) in the same collision routine (0x1AA640), came
# beside its largest meshes (mymod_rubble_b 1,440, mymod_rubble_c 1,210).
MESH_TRIANGLES = 400
RETAIL_MESH_MOST = 404     # 0.523: retail's largest triangle-mesh shape

def simplify_mesh(verts, tris, most):
    """Fewer triangles by merging points on a grid (vertex clustering): the
    finest grid of cubes (m along the longest side; at least two across a
    thin side, so a mast keeps its width) that leaves at most `most`
    triangles. Each cell keeps its point farthest from the model's middle,
    so outer walls and corners stay where they were; triangles that
    collapse, or repeat another's corners, go. Returns (verts, tris)."""
    if len(tris) <= most:
        return verts, tris
    lo = [min(v[k] for v in verts) for k in range(3)]
    hi = [max(v[k] for v in verts) for k in range(3)]
    mid = [(lo[k] + hi[k]) / 2 for k in range(3)]
    size = max(hi[k] - lo[k] for k in range(3)) or 1.0
    far = [sum((v[k] - mid[k]) ** 2 for k in range(3)) for v in verts]

    def cluster(m):
        h = [min(size / m, (hi[k] - lo[k]) / 2 or size / m) for k in range(3)]
        cell_of, pick = {}, {}
        for i, v in enumerate(verts):
            c = tuple(int((v[k] - lo[k]) / h[k]) for k in range(3))
            cell_of[i] = c
            if c not in pick or far[i] > far[pick[c]]:
                pick[c] = i
        index, out_v = {}, []
        for c, i in pick.items():
            index[c] = len(out_v)
            out_v.append(verts[i])
        out_t, seen = [], set()
        for t in tris:
            a, b, c = (index[cell_of[i]] for i in t)
            if a == b or b == c or a == c:
                continue
            key = tuple(sorted((a, b, c)))
            if key in seen:
                continue
            seen.add(key)
            out_t.append((a, b, c))
        return out_v, out_t

    # the most cells per axis that stays under the limit (fewer cells, fewer
    # triangles, nearly always)
    lo_m, hi_m, best = 1, 4096, None
    while lo_m <= hi_m:
        m = (lo_m + hi_m) // 2
        got = cluster(m)
        if len(got[1]) <= most:
            if got[1]:
                best = got
            lo_m = m + 1
        else:
            hi_m = m - 1
    if best is None:
        raise ValueError(f"can't bring the collision mesh's {len(tris)} triangles down to {most}")
    return best

# a spinning rotor's pieces: thicker along the spin axis than this share of
# their reach wobble as they turn (retail's are at most 0.21: the Black Hawk's
# drooping main blades; a mod's flat UH-60 tail rotor on its 12-degree canted
# axis was 0.43, "like a broken fan")
ROTOR_WOBBLE = 0.3

def rotor_warnings(m):
    """Rotor pieces not square to the axis the game spins them on: a piece on
    a joint named *rotor* (not *_stop*) turns about that joint's local y axis,
    through the joint."""
    xf = model.joint_transforms(m.joints)
    names = {name_hash(j.name): j.name for j in m.joints}
    worst = {}
    for p in m.pieces:
        nm = names.get(p.joint, "")
        if "rotor" not in nm.lower() or "stop" in nm.lower() or p.joint not in xf or not p.positions:
            continue
        rot, pos = xf[p.joint]
        ax = model._qrot(rot, (0.0, 1.0, 0.0))
        along = [sum((v[i] - pos[i]) * ax[i] for i in range(3)) for v in p.positions]
        reach = max(math.sqrt(max(0.0, sum((v[i] - pos[i]) ** 2 for i in range(3)) - a * a))
                    for v, a in zip(p.positions, along))
        if reach < 1.0:
            continue
        r = (max(along) - min(along)) / reach
        if r > ROTOR_WOBBLE and r > worst.get(nm, (0,))[0]:
            worst[nm] = (r, ax, pos, reach)
    out = []
    for nm, (r, ax, pos, reach) in sorted(worst.items()):
        out.append(f"{nm}'s pieces aren't square to the axis the game spins them on: "
                   f"{r * reach:.2f} m deep along it over a {reach:.1f} m reach, so they wobble like a bent fan. "
                   f"The axis runs through the joint at ({pos[0]:.2f}, {pos[1]:.2f}, {pos[2]:.2f}) along "
                   f"({ax[0]:.3f}, {ax[1]:.3f}, {ax[2]:.3f}) (the joint's local y; in a glb, x and z are flipped); "
                   f"draw the rotor square to it, its hub on it")
    return out

def _is_skipped(piece, skip, tol=0.02):
    """Whether a decoded piece is one of the import's no-collision pieces
    (same number of points, the same bounds within tol)."""
    n = len(piece.positions)
    if not n:
        return False
    box = tuple(min(q[a] for q in piece.positions) for a in range(3)) + \
        tuple(max(q[a] for q in piece.positions) for a in range(3))
    return any(k == n and all(abs(x - y) <= tol for x, y in zip(b, box)) for k, b in skip)

MAX_OWN_BOXES = 256       # retail's largest model: 233 over two shapes


def _to_root(root):
    """Model space to the root joint's (its rest pose undone): a point, and a
    direction (rotation only)."""
    qx, qy, qz, qw = root.rotation
    tx, ty, tz = root.translation
    inv = (-qx, -qy, -qz, qw)

    def point(p):
        return model._qrot(inv, (p[0] - tx, p[1] - ty, p[2] - tz))

    def direction(v):
        return model._qrot(inv, v)
    return point, direction


def _boxes_collision(mr, sr, boxes, where, base=()):
    """0.510: a box shape on the root joint from "boxes": [[x0, y0, z0, x1, y1,
    z1(, yaw(, pitch))], ...], corners in the .glb's own coordinates (as its
    vertices; the import's half turn, x and z negated, applied here too), yaw
    in degrees about the box's vertical centre line; 0.512: pitch in degrees
    about the box's own x axis after the yaw, positive lifting its +z end (a
    walk-in landmark's stair ramp). The material is the one "fitted"
    picks (the model's collision's most used; 7 without any). Returns
    (block, how many).

    0.598: base, the base model's own shapes (taken off before this runs). On
    a moving vehicle's two, the boxes are written twice, as its body (9) and
    as the hull bullets hit (6): one shape of 7 becomes a body bullets pass
    through (collision.VEHICLE_BODY). On a wreck's one shape of 15, they are 15."""
    import math
    from .. import collision
    if not isinstance(boxes, list) or not boxes:
        raise ValueError(f"{where}: \"collision\": \"boxes\" needs \"boxes\": [[x0, y0, z0, x1, y1, z1], ...] "
                         f"(the .glb's coordinates; a 7th number turns one, degrees about its vertical centre line; "
                         f"an 8th tilts it, degrees about its own x axis, + lifting its +z end)")
    if len(boxes) > MAX_OWN_BOXES:
        raise ValueError(f"{where}: {len(boxes)} boxes; at most {MAX_OWN_BOXES}")
    m = model.decode(mr, sr)
    materials = [sh.material for sh in m.collision]
    material = 9 if 6 in materials else (max(set(materials), key=materials.count) if materials else 7)
    if base and all(sh.material == 15 for sh in base):
        material = 15
    point, direction = _to_root(m.joints[0])
    out = []
    for k, b in enumerate(boxes, 1):
        if (not isinstance(b, list) or len(b) not in (6, 7, 8)
                or not all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in b)):
            raise ValueError(f"{where}: box {k} is [x0, y0, z0, x1, y1, z1], with a 7th number its yaw in degrees, "
                             f"an 8th its pitch in degrees")
        if len(b) == 8 and not -89 <= b[7] <= 89:
            raise ValueError(f"{where}: box {k}: pitch {b[7]} degrees; -89 to 89")
        lo, hi = b[0:3], b[3:6]
        if any(hi[a] - lo[a] < 0.01 for a in range(3)):
            raise ValueError(f"{where}: box {k}: each of x1, y1, z1 must be more than x0, y0, z0 "
                             f"(by 1 cm at least): {b[0:6]}")
        yaw = math.radians(b[6]) if len(b) >= 7 else 0.0
        pitch = math.radians(b[7]) if len(b) == 8 else 0.0
        c, s = math.cos(yaw), math.sin(yaw)
        cp, sp = math.cos(pitch), math.sin(pitch)
        centre = tuple((lo[a] + hi[a]) / 2 for a in range(3))
        half = tuple((hi[a] - lo[a]) / 2 for a in range(3))
        # the .glb's axes turned by yaw about +y, then pitched about the box's
        # own x (its z end lifted), then into model space (x, z negated), then
        # into the root joint's
        axes = ((c, 0.0, -s), (-s * sp, cp, -c * sp), (s * cp, sp, c * cp))
        rows = []
        for ax in axes:
            rows += list(direction((-ax[0], ax[1], -ax[2])))
        out.append((point((-centre[0], centre[1], -centre[2])), half, tuple(rows)))
    joint = name_hash(m.joints[0].name)
    if collision.is_vehicle_collision(base):
        return collision.split_vehicle_boxes(collision.new_block(collision.VEHICLE_BODY, joint, out)), len(out)
    # as retail: up to 24 boxes plain, more with a search tree (kind 3, CMOP)
    if len(out) >= collision.TREE_FROM:
        return collision.new_tree_block(material, joint, out), len(out)
    return collision.new_block(material, joint, out), len(out)


def _hull_body(block, name, result):
    """0.613: a vehicle's box body as one convex hull, on a base whose body is
    one (collision.body_as_hull): people on foot bumped ours into rolling,
    retail's not. The boxes stay as its bullet hull."""
    from .. import collision
    block, corners, error = collision.body_as_hull(block)
    result.changes.append(f"model {name}: its body a convex hull of {corners} points around its boxes, as its "
                          f"base's (boxes stand out of it by {error * 100:.1f} cm at most)")
    if error > collision.HULL_WARN:
        result.warnings.append(f"model {name}: its body hull has {corners} points, and a box stands out "
                               f"of it by {error * 100:.0f} cm (a person or a car can go into that box); fewer or "
                               f"squarer boxes fit a hull better")
    return block


def _mesh_collision(mr, sr, where, most=None, skip=()):
    """A triangle-mesh collision block from a model's own pieces: those drawn
    at its coarsest level of detail, in its root joint's space (its rest
    pose undone), wound as retail's (cross product into the solid). Over
    `most` triangles (MESH_TRIANGLES by default) the mesh is simplified.
    Returns (block, (triangles before, after) or None). skip: the pieces
    "nocoll" names (Report.no_collision_pieces), left out (0.403: drawn
    detail beside collision pieces of its own: walk-in landmarks)."""
    from .. import collision
    m = model.decode(mr, sr)
    pieces = [p for p in m.pieces if p.triangles and not _is_skipped(p, skip)]
    if not pieces:
        raise ValueError(f"{where}: \"collision\": \"mesh\": the model has no triangles")
    top = max(p.lod_mask for p in pieces).bit_length() - 1
    pieces = [p for p in pieces if p.lod_mask >> top & 1] or pieces
    root = m.joints[0]
    qx, qy, qz, qw = root.rotation
    tx, ty, tz = root.translation

    def to_root(p):
        # inverse of the root's rest pose: q* (p - t) q
        v = (p[0] - tx, p[1] - ty, p[2] - tz)
        x, y, z, w = -qx, -qy, -qz, qw
        ix = w * v[0] + y * v[2] - z * v[1]
        iy = w * v[1] + z * v[0] - x * v[2]
        iz = w * v[2] + x * v[1] - y * v[0]
        iw = -x * v[0] - y * v[1] - z * v[2]
        return (ix * w + iw * -x + iy * -z - iz * -y,
                iy * w + iw * -y + iz * -x - ix * -z,
                iz * w + iw * -z + ix * -y - iy * -x)
    verts, tris, index = [], [], {}
    for p in pieces:
        local = []
        for pos in p.positions:
            q = tuple(round(c, 4) for c in to_root(pos))
            if q not in index:
                index[q] = len(verts)
                verts.append(q)
            local.append(index[q])
        for a, b, c in p.triangles:
            a, b, c = local[a], local[b], local[c]
            if a != b and b != c and a != c:
                tris.append((a, c, b))
    if most is None:
        most = MESH_TRIANGLES
    if not isinstance(most, int) or isinstance(most, bool) or most < 1:
        raise ValueError(f"{where}: \"mesh_triangles\" is a whole number of triangles (default {MESH_TRIANGLES})")
    simplified = None
    if len(tris) > most:
        before = len(tris)
        verts, tris = simplify_mesh(verts, tris, most)
        simplified = (before, len(tris))
    _mesh_collision.last_count = len(tris)
    return collision.mesh_block(verts, tris, name_hash(root.name)), simplified

def _is_xyz(v, n=3):
    return isinstance(v, (list, tuple)) and len(v) == n and all(
        isinstance(c, (int, float)) and not isinstance(c, bool) for c in v)


def _arc(a, b):
    """The shortest-turn unit quaternion (x, y, z, w) taking direction a onto b."""
    la, lb = math.sqrt(sum(c * c for c in a)), math.sqrt(sum(c * c for c in b))
    a, b = [c / la for c in a], [c / lb for c in b]
    d = sum(x * y for x, y in zip(a, b))
    if d < -1 + 1e-9:                       # opposite: half a turn about any axis square to a
        side = (1.0, 0.0, 0.0) if abs(a[0]) < 0.9 else (0.0, 0.0, 1.0)
        ax = (a[1] * side[2] - a[2] * side[1], a[2] * side[0] - a[0] * side[2], a[0] * side[1] - a[1] * side[0])
        n = math.sqrt(sum(c * c for c in ax))
        return (ax[0] / n, ax[1] / n, ax[2] / n, 0.0)
    ax = (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])
    q = (ax[0], ax[1], ax[2], 1 + d)
    n = math.sqrt(sum(c * c for c in q))
    return tuple(c / n for c in q)


def _move_joints(mr, sr, spec_doc, where, posed_only=False, posed_too=True):
    """models/<name>.new.json "joints": {<joint>: [x, y, z]}: each joint's
    rest translation (relative to its parent joint, as the skeleton keeps
    it) replaced, its rotation kept, and the pieces bound to it go with it:
    a vehicle's seat and dock points (hp_seat_lf, hp_dock_lf: where the
    rider sits and gets on) and its wheels (a motorcycle on a car's
    skeleton).

    0.614: {<joint>: {"position": [x, y, z], "rotation": [x, y, z, w]}} or
    {..., "axis": [x, y, z]} poses the joint: position from its parent as
    above (left out: kept), rotation its local quaternion as the skeleton
    keeps it, or axis the model-space direction its local y is to point
    along (the axis the game spins a rotor's pieces about), turned the
    least way there. On a glb model these are posed before the file is read
    (posed_only), so its pieces bind to the new pose where it draws them;
    the bare form moves afterwards, its pieces with it (posed_too=False).
    Returns (model record, names moved)."""
    joints = spec_doc.get("joints") or {}
    if not isinstance(joints, dict):
        raise ValueError(f"{where}: \"joints\" is {{<joint>: [x, y, z]}} (its position from its parent joint) "
                         f"or {{<joint>: {{\"position\": [x, y, z], \"axis\": [x, y, z]}}}}")
    if not joints:
        return mr, []
    js = model.decode(mr, sr).joints
    have = {j.name.lower(): j for j in js}
    moved = []
    for name, pose in joints.items():
        j = have.get(str(name).lower())
        if j is None:
            raise ValueError(f"{where}: \"joints\": the model has no joint {name!r} "
                             f"(it has {', '.join(sorted(have)[:12])}{' ...' if len(have) > 12 else ''})")
        posed = isinstance(pose, dict)
        if posed_only and not posed or not posed_too and posed:
            continue
        if not posed:
            if not _is_xyz(pose):
                raise ValueError(f"{where}: \"joints\" {name}: give [x, y, z] (metres from its parent joint)")
            mr = model.with_joint_pose(mr, j.name, j.rotation, [float(v) for v in pose])
            moved.append(j.name)
            continue
        extra = set(pose) - {"position", "rotation", "axis"}
        if extra or not pose:
            raise ValueError(f"{where}: \"joints\" {name}: give \"position\": [x, y, z] (metres from its parent "
                             f"joint) and/or \"rotation\": [x, y, z, w] (its local turn) or \"axis\": [x, y, z] "
                             f"(where its local y points, in model space)"
                             + (f", not {', '.join(sorted(map(str, extra)))}" if extra else ""))
        if "rotation" in pose and "axis" in pose:
            raise ValueError(f"{where}: \"joints\" {name}: \"rotation\" or \"axis\", not both")
        pos = j.translation
        if "position" in pose:
            if not _is_xyz(pose["position"]):
                raise ValueError(f"{where}: \"joints\" {name}: \"position\" is [x, y, z] (metres from its parent joint)")
            pos = tuple(float(v) for v in pose["position"])
        rot = j.rotation
        if "rotation" in pose:
            q = pose["rotation"]
            n = math.sqrt(sum(c * c for c in q)) if _is_xyz(q, 4) else 0
            if n < 1e-6:
                raise ValueError(f"{where}: \"joints\" {name}: \"rotation\" is a quaternion [x, y, z, w]")
            rot = tuple(float(c) / n for c in q)
        elif "axis" in pose:
            a = pose["axis"]
            if not _is_xyz(a) or sum(c * c for c in a) < 1e-12:
                raise ValueError(f"{where}: \"joints\" {name}: \"axis\" is a direction [x, y, z] in model space")
            xf = model.joint_transforms(js)
            world = xf[name_hash(j.name)][0]
            parent = xf.get(name_hash(j.parent)) if j.parent and j.parent.lower() != j.name.lower() else None
            new_world = model._qmul(_arc(model._qrot(world, (0.0, 1.0, 0.0)), [float(c) for c in a]), world)
            pr = parent[0] if parent else (0.0, 0.0, 0.0, 1.0)
            rot = model._qmul((-pr[0], -pr[1], -pr[2], pr[3]), new_world)
        mr = model.with_joint_pose(mr, j.name, rot, pos)
        js = model.decode(mr, sr).joints
        moved.append(j.name)
    return mr, moved

def _copy_model(data, name, base, src, spec_doc, where, keep_shadow, result):
    """models/<name>.new.json {"base": <game model>, "copy": true, "textures":
    {<base's texture>: <texture>}}: the base model as it is (pieces, skin,
    skeleton, collision) under a new name, drawing other textures: a new
    character or vehicle that looks its own without changing the base, for
    templates of the mod's own to name (GeometryFile). Each texture named is
    one the game has or the mod adds (textures/<name>.png). Wherever the copy
    is loaded, its textures are too (_load_copied_model_textures)."""
    a, recs = src
    mr = model.renamed(data.archive(a).read(recs[model.MODEL]), name)
    if not keep_shadow and model.has_shadow(mr):
        mr = model.without_shadow(mr)
    sr = data.archive(a).read(recs[model.SEGMENTS])
    swaps = spec_doc.get("textures") or {}
    if not isinstance(swaps, dict):
        raise ValueError(f"{where}: \"textures\" is {{<base's texture>: <texture>}}")
    drawn = model.texture_hashes(sr)
    have = {r.key for _, r in data.records(texture.TEXTURE)} | \
        {k for k, kind, _ in data.added() if kind == texture.TEXTURE}
    names = _texture_names(data)
    mapping = {}
    for old, new in swaps.items():
        old, new = str(old), str(new)
        if name_hash(old) not in drawn:
            raise ValueError(f"{where}: {base} doesn't draw a texture named {old!r} (it draws "
                             f"{', '.join(names.get(h, f'{h:08x}') for h in drawn)})")
        if name_hash(new) not in have:
            raise ValueError(f"{where}: no texture named {new!r} (add textures/{new}.png)")
        mapping[name_hash(old)] = name_hash(new)
        # its normal map, when the game has one for the old texture and the mod one for the new
        if name_hash(old + "_nm") in have and name_hash(new + "_nm") in have:
            mapping[name_hash(old + "_nm")] = name_hash(new + "_nm")
    sr = model.retextured(sr, mapping)
    data.copy_swaps = getattr(data, "copy_swaps", {})
    data.copy_swaps[name.lower()] = mapping
    key = name_hash(name)
    mr, moved = _move_joints(mr, sr, spec_doc, where)
    data.new("streamed.dsk", key, model.MODEL, mr)
    data.new("streamed.dsk", key, model.SEGMENTS, sr)
    _also_locked(data, key, mr, sr, spec_doc, where, result, name)
    if moved:
        result.changes.append(f"model {name}: joints moved ({', '.join(moved)})")
    textures_ = []
    for h in model.texture_hashes(sr):
        n = names.get(h) or next((str(v) for v in swaps.values() if name_hash(str(v)) == h), None)
        if n is None:
            # one the base draws that no list loads by name (or the game hasn't
            # at all): the copy draws it as the base does
            continue
        textures_.append(n)
        nm = n + "_nm"
        if name_hash(nm) in have:
            textures_.append(nm)
    data.copied_models = getattr(data, "copied_models", {})
    data.copied_models[name.lower()] = textures_
    result.changes.append(f"model {name}: a copy of {base}" + (
        ", drawing " + ", ".join(f"{o} as {n}" for o, n in swaps.items()) if swaps else " (its own textures unchanged)"))

def _load_copied_model_textures(data, result):
    """After every step: each load list that loads a copied model (a mod's
    layers, its new maps' lists and the game's) loads the textures it draws."""
    copies = getattr(data, "copied_models", None)
    if not copies:
        return
    from .. import encounters
    LIST = name_hash("list")

    def with_textures(text):
        sections = encounters.parse_list(text)
        want = []
        for m in sections.get("model", []):
            for t in copies.get(m.lower(), []):
                if t.lower() not in {x.lower() for x in want}:
                    want.append(t)
        have_t = {t.lower() for t in sections.get("texture", [])}
        add = [t for t in want if t.lower() not in have_t]
        if not add:
            return None
        nl = "\r\n" if "\r\n" in text else "\n"
        if "texture" in sections:
            i = text.lower().index("[texture]") + len("[texture]")
            return text[:i] + nl + "".join(f"load {t}{nl}" for t in add) + text[i:]
        return text.rstrip() + f"{nl}{nl}[texture]{nl}{nl}" + "".join(f"load {t}{nl}" for t in add)
    n = 0
    for key, kind, _ in list(data.added()):
        if kind == LIST:
            new = with_textures(data.find_added(key, LIST).decode("latin-1"))
            if new is not None:
                data.replace_added(key, LIST, new.encode("latin-1"))
                n += 1
    for a, r in data.records(LIST):
        new = with_textures(data.current(a, r).decode("latin-1"))
        if new is not None:
            data.set(a, r, new.encode("latin-1"))
            n += 1
    if n:
        result.changes.append(f"copied models: their textures load with them ({n} load lists)")

def _apply_models(data, folder, result):
    made = _new_models(data, folder, result)
    files = sorted(f for f in (folder / "models").glob("*") if f.suffix.lower() in (".obj", ".glb", ".gltf")
                   and re.sub(r"(?i)\.lod\d+$", "", f.stem).lower() not in made)
    # models/<name>.lod<N>.glb: an edit of the model's level of detail N
    # (exported with --lod N), beside models/<name>.glb for level 0; each
    # builds on the ones before it
    files.sort(key=lambda f: (re.sub(r"(?i)\.lod\d+$", "", f.stem).lower(),
                              int((re.search(r"(?i)\.lod(\d+)$", f.stem) or [0, 0])[1])))
    for f in files:
        name = f.stem
        is_changes = name.lower().endswith(".changes")     # mod pack output
        if is_changes:
            name = name[:-len(".changes")]
        level = re.search(r"(?i)\.lod(\d+)$", name)
        if level:
            name = name[:level.start()]
        is_gltf = f.suffix.lower() != ".obj"
        text = None if is_gltf else f.read_text(encoding="utf-8", errors="replace")
        lod, damaged = (None, None) if is_gltf else _obj_settings(text)
        if level:
            lod = int(level.group(1))
        key = name_hash(name)
        found = {}
        for a in ARCHIVES:
            if not (data.dir / a).exists():
                continue
            recs = {r.kind: r for r in data.archive(a).records if r.key == key and r.kind in (model.MODEL, model.SEGMENTS)}
            if len(recs) == 2:
                found[a] = recs
        copy_swaps = getattr(data, "copy_swaps", {}).get(name.lower())
        if not found and copy_swaps is not None:
            # a copied model (models/<name>.new.json "copy"): edit the copy
            mr, sr = data.find_added(key, model.MODEL), data.find_added(key, model.SEGMENTS)
            if is_changes and is_gltf:
                from .. import model_changes
                nm, ns, report = model_changes.import_changes(mr, sr, f)
            elif is_gltf:
                from .. import gltf_model
                nm, ns, report = gltf_model.import_gltf(mr, sr, f, lod, damaged,
                                                        material_hash=_glb_textures(data, name, f, result))
            else:
                nm, ns, report = model_import.import_obj(mr, sr, text, lod, damaged)
            # the copy's own textures, on edited pieces that name the base's again
            ns = model.retextured(ns, copy_swaps)
            data.replace_added(key, model.MODEL, nm)
            data.replace_added(key, model.SEGMENTS, ns)
            result.changes.append(f"model {name} (a copy): {len(report.edited)} pieces edited, {len(report.added)} "
                                  f"added, {len(report.removed)} removed, {report.collision_boxes} collision boxes "
                                  f"added (from {f.name})")
            result.warnings += [f"model {name}: {w}" for w in report.warnings]
            continue
        if not found:
            raise ValueError(f"models/{f.name}: no model named {name!r}")
        report = None
        hashes = None
        for a, recs in found.items():
            # as the build has it so far: another level's file may have edited it
            mr = data.peek(a, recs[model.MODEL])
            sr = data.peek(a, recs[model.SEGMENTS])
            if is_changes and is_gltf:
                from .. import model_changes
                nm, ns, report = model_changes.import_changes(mr, sr, f)
            elif is_gltf:
                from .. import gltf_model
                if hashes is None:
                    hashes = _glb_textures(data, name, f, result)
                nm, ns, report = gltf_model.import_gltf(mr, sr, f, lod, damaged, material_hash=hashes)
            else:
                nm, ns, report = model_import.import_obj(mr, sr, text, lod, damaged)
            data.set(a, recs[model.MODEL], nm)
            data.set(a, recs[model.SEGMENTS], ns)
        result.changes.append(f"model {name}: {len(report.edited)} pieces edited"
                              + (f" ({len(report.retextured)} to another texture)" if report.retextured else "")
                              + f", {len(report.added)} added, "
                              f"{len(report.removed)} removed, {report.collision_boxes} collision boxes added"
                              + (f", {report.collision_boxes_moved} moved with edited pieces" if report.collision_boxes_moved else "")
                              + f" (in {', '.join(found)})")
        result.warnings += [f"model {name}: {w}" for w in report.warnings]

def _apply_collision_flags(data, folder, result):
    """models/<name>.collision.json: {"shapes": {"0": 7, "1": 9}} sets collision
    shape flags (see docs/formats/dsk.md); "crown": true adds a box over a
    tree's branches that only bullets hit (a tree's collision is a thin box
    round its trunk, so shots into the branches pass), and "bullet_boxes":
    [{"centre": [x, y, z], "half": [x, y, z]}] such boxes placed by hand, in
    the model's space. Runs after models/ edits."""
    from .. import collision
    for f in sorted((folder / "models").glob("*.collision.json")) if (folder / "models").is_dir() else []:
        name = f.name[:-len(".collision.json")]
        doc = json.loads(f.read_text(encoding="utf-8"))
        flags = {int(k): int(v) for k, v in (doc.get("shapes") or {}).items()}
        hits = [(a, r) for a, r in data.records(model.SEGMENTS) if r.key == name_hash(name)]
        if not hits:
            raise ValueError(f"models/{f.name}: no model named {name!r}")
        notes = []
        if flags:
            for a, r in hits:
                data.set(a, r, collision.set_segments_flags(data.current(a, r), flags))
            notes.append("collision flags " + ", ".join(f"shape {k} = {v}" for k, v in sorted(flags.items())))
        boxes = [([float(v) for v in b["centre"]], [abs(float(v)) for v in b["half"]])
                 for b in doc.get("bullet_boxes") or []]
        if doc.get("crown") or boxes:
            for a, r in hits:
                seg = data.current(a, r)
                mr = next((data.current(ma, mr_) for ma, mr_ in data.records(model.MODEL) if mr_.key == r.key), None)
                if mr is None:
                    raise ValueError(f"models/{f.name}: no model record for {name!r}")
                m = model.decode(mr, seg)
                trunk = next((s for s in m.collision if s.boxes), None)
                joint = (trunk or (m.collision[0] if m.collision else None))
                joint = joint.joint if joint else 0
                these = list(boxes)
                if doc.get("crown"):
                    these.append(collision.crown_box(m.bounds, trunk.boxes[0] if trunk else None))
                data.set(a, r, collision.add_segments_bullet_boxes(seg, joint, these))
            notes.append(f"{len(boxes) + bool(doc.get('crown'))} box(es) only bullets hit"
                         + (" (over its branches)" if doc.get("crown") else ""))
        if notes:
            result.changes.append(f"model {name}: " + "; ".join(notes))

def _template_prop(data, geometry, prop):
    """A property of the first template that draws a model (its ruin model,
    its wheel model), as the game has it."""
    from .. import find
    if getattr(data, "_templates_by_geometry", None) is None:
        archives = [data.archive(n) for n in ARCHIVES if (data.dir / n).exists()]
        index = {}
        for o in find.objects(archives):
            if not o["name"].lower().startswith("template_"):
                continue
            props = {k.lower(): v for k, v in o["properties"]}
            g = str(props.get("geometryfile") or o["model"] or "").lower()
            if g:
                index.setdefault(g, props)
        data._templates_by_geometry = index
    return (data._templates_by_geometry.get(geometry.lower()) or {}).get(prop)

def _model_bodies(data, name, before=False):
    """(model, segments) bodies of a model; before: as the game had it,
    before this build's swaps (a model that stands in for another may
    itself have been swapped)."""
    from .. import model
    if before and name.lower() in getattr(data, "swapped_models", {}):
        return data.swapped_models[name.lower()]
    recs = _model_records(data, name)
    if model.MODEL not in recs or model.SEGMENTS not in recs:
        raise KeyError(name)
    return recs[model.MODEL][1], recs[model.SEGMENTS][1]

def _model_records(data, name):
    """{kind: (archive, record) or None (added by a mod) -> body} for a model's
    MODEL and SEGMENTS records, as the build has them now."""
    from .. import model
    out = {}
    for kind in (model.MODEL, model.SEGMENTS):
        hit = [(a, r) for a, r in data.records(kind) if r.key == name_hash(name)]
        if hit:
            out[kind] = (hit[0], data.current(*hit[0]))
        else:
            body = data.find_added(name_hash(name), kind)
            if body is not None:
                out[kind] = (None, body)
    return out

def _swap_model(data, old, new):
    """The model old drawn with new's geometry (and collision): old's records
    get new's under old's name, and every load list that loads old loads
    new's textures. Returns how many lists were given textures."""
    from .. import encounters, model
    from ..missions import add_to_list
    olds, news = _model_records(data, old), _model_records(data, new)
    for kind in (model.MODEL, model.SEGMENTS):
        if kind not in olds:
            raise ValueError(f"factions.json: no model named {old!r} (looks)")
        if kind not in news:
            raise ValueError(f"factions.json: no model named {new!r} to look like (looks)")
    data.swapped_models = getattr(data, "swapped_models", {})
    data.swapped_models.setdefault(old.lower(), (olds[model.MODEL][1], olds[model.SEGMENTS][1]))
    # new as the game had it, if this build swapped it already
    if new.lower() in data.swapped_models:
        news = {model.MODEL: (None, model.renamed(data.swapped_models[new.lower()][0], new)),
                model.SEGMENTS: (None, data.swapped_models[new.lower()][1])}
    for kind in (model.MODEL, model.SEGMENTS):
        body = news[kind][1]
        if kind == model.MODEL:
            body = model.renamed(body, old)
        where = olds[kind][0]
        if where is None:
            data.replace_added(name_hash(old), kind, body)
        else:
            data.set(where[0], where[1], body)
    # new's textures: the names (from the load lists) of the hashes its pieces draw
    m = model.decode(news[model.MODEL][1], news[model.SEGMENTS][1])
    hashes = set()
    for p in m.pieces:
        hashes.add(p.texture)
        hashes.update(w for w in p.material if w)
    LIST = name_hash("list")
    lists = [(a, r, data.current(a, r).decode("latin-1")) for a, r in data.records(LIST)]
    added = [(k, None, b.decode("latin-1")) for k, kind, _ in data.added() if kind == LIST
             for b in [data.find_added(k, LIST)]]
    names = {}
    for _, _, text in lists + added:
        for t in encounters.parse_list(text).get("texture", []):
            if name_hash(t) in hashes or (t.lower().endswith("_nm") and name_hash(t[:-3]) in hashes):
                names.setdefault(t.lower(), t)
    textures = sorted(names.values(), key=str.lower)
    n = 0
    for a, r, text in lists + added:
        if old.lower() not in {x.lower() for x in encounters.parse_list(text).get("model", [])}:
            continue
        new_text = text
        for t in textures:
            new_text = add_to_list(new_text, "texture", t)
        if new_text != text:
            n += 1
            if r is None:
                data.replace_added(a, LIST, new_text.encode("latin-1"))
            else:
                data.set(a, r, new_text.encode("latin-1"))
    return n


# names from the build's other parts (imported last: the parts use each other)
from ._base import (ARCHIVES, _risk)  # noqa: E402
from .objects import (_also_locked)  # noqa: E402
from .limits import (_warn_big_texture)  # noqa: E402
