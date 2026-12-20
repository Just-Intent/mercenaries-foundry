import struct
import unittest

from mercfoundry import cmop, collision, model, model_import as mi, script, ucfb
from mercfoundry.hashing import name_hash
from tests.test_model import QUAD, joint, model_record, segm, segments_record


def box_shape(material, joint_name, boxes, kind=0):
    sinf = struct.pack("<4I", material, name_hash(joint_name), kind | len(boxes) << 16, 0)
    cbox = b"".join(collision.pack_box(material, c, h) for c, h in boxes)
    return ucfb.pack_chunk(b"shap", ucfb.pack_children([(b"sinf", sinf), (b"CBOX", cbox)]))


def cshp(shapes, total_boxes, kinds=(0, 0, 0, 0)):
    """kinds: (kind 2/3 box shapes, trees, kind-4 meshes, kind-5 hulls) for cinf."""
    k23, trees, k4, k5 = kinds
    cinf = struct.pack("<7H", len(shapes), k23, trees, total_boxes, k4, k5, 0)
    return ucfb.pack_chunk(b"cshp", ucfb.pack_chunk(b"cinf", cinf) + b"".join(shapes))


class CollisionTests(unittest.TestCase):
    def test_parse_and_corners(self):
        block = cshp([box_shape(7, "root", [((0, 1, 0), (1, 2, 3))])], 1)
        (shape,) = collision.parse(list(ucfb.iter_chunks(block))[0][1])
        self.assertEqual((shape.material, shape.joint, shape.kind, shape.is_mesh), (7, name_hash("root"), 0, False))
        corners = shape.boxes[0].corners()
        self.assertEqual(min(c[1] for c in corners), -1)
        self.assertEqual(max(c[2] for c in corners), 3)

    def test_set_shape_flags(self):
        body = list(ucfb.iter_chunks(cshp([box_shape(7, "a", [((0, 0, 0), (1, 1, 1))] * 2),
                                           box_shape(9, "b", [((0, 0, 0), (1, 1, 1))])], 3)))[0][1]
        new = collision.set_shape_flags(body, {0: 2})
        a, b = collision.parse(new)
        self.assertEqual((a.material, [x.material for x in a.boxes]), (2, [2, 2]))
        self.assertEqual((b.material, b.boxes[0].material), (9, 9))
        self.assertEqual(len(new), len(body))
        with self.assertRaises(ValueError):
            collision.set_shape_flags(body, {5: 1})

    def test_rotated_box_rows(self):
        # Rows are the box's axes: a box turned 90 degrees about Y swaps X and Z extents.
        b = collision.Box(1, (2, 1, 1), (0, 0, -1, 0, 1, 0, 1, 0, 0), (0, 0, 0))
        xs = [c[0] for c in b.corners()]
        zs = [c[2] for c in b.corners()]
        self.assertAlmostEqual(max(xs), 1)
        self.assertAlmostEqual(max(zs), 2)

    def test_add_box_shape_updates_counts(self):
        body = list(ucfb.iter_chunks(cshp([box_shape(7, "root", [((0, 0, 0), (1, 1, 1))])], 1)))[0][1]
        body = collision.add_box_shape(body, 9, name_hash("arm"), [((1, 1, 1), (0.5, 0.5, 0.5)), ((2, 2, 2), (1, 1, 1))])
        items = list(ucfb.iter_chunks(body))
        shapes, kind23, _, boxes = struct.unpack_from("<4H", items[0][1])
        self.assertEqual((shapes, kind23, boxes), (2, 1, 3))
        added = collision.parse(body)[1]
        self.assertEqual((added.material, added.joint, added.kind, len(added.boxes)), (9, name_hash("arm"), 2, 2))

    def test_new_block(self):
        body = collision.new_block(7, name_hash("root"), [((0, 0, 0), (1, 1, 1))])
        self.assertEqual(struct.unpack_from("<4H", list(ucfb.iter_chunks(body))[0][1]), (1, 1, 0, 1))
        self.assertEqual(len(collision.parse(body)[0].boxes), 1)


    def test_mesh_block(self):
        # "collision": "mesh": one kind-4 triangle-mesh shape with its tree,
        # laid out as retail's single-mesh blocks (cinf 1 shape, 0 box shapes,
        # 1 tree, 0 boxes, 1 mesh of kind 4; then vertex and triangle totals)
        verts = [(0, 0, 0), (2, 0, 0), (0, 0, 2), (0, 1, 0)]
        tris = [(0, 1, 2), (0, 3, 1), (0, 2, 3), (1, 3, 2)]
        body = collision.mesh_block(verts, tris, name_hash("root"))
        cinf = list(ucfb.iter_chunks(body))[0][1]
        self.assertEqual(struct.unpack_from("<9H", cinf), (1, 0, 1, 0, 1, 0, 0, 4, 4))
        shape = collision.parse(body)[0]
        self.assertEqual((shape.kind, shape.material, shape.is_mesh, shape.has_tree), (4, 7, True, True))
        self.assertEqual((len(shape.vertices), shape.triangles), (4, tris))
        piece = segm(QUAD, [0, 1, 2, 3], "root")
        rec = collision.segments_with_block(segments_record([piece, cshp([box_shape(9, "root", [((0, 1, 0), (1, 2, 3))])], 1)]), body)
        cseg = ucfb.unwrap(rec, b"CSEG")
        size, _ = struct.unpack_from("<II", cseg)
        items = list(ucfb.iter_chunks(list(ucfb.iter_chunks(script.decompress(cseg[8:], size)))[0][1]))
        self.assertEqual([t for t, _ in items], [b"segm", b"cshp"])        # replaced, still last
        self.assertEqual(items[-1][1], body)

    def test_own_boxes(self):
        # 0.510: "collision": "boxes": the modder's boxes in the .glb's frame (x and z
        # negated into the model's), on the root joint (its rest pose undone),
        # turned by a 7th number about the box's vertical centre line
        from mercfoundry.modbuild.models import _boxes_collision
        mr = model_record("house", [joint("root", (0, 0, 0, 1), (0, 1, 0), "")])
        sr = segments_record([segm(QUAD, [0, 1, 2, 3], "root"), cshp([box_shape(5, "root", [((0, 1, 0), (1, 2, 3))])], 1)])
        block, n = _boxes_collision(mr, sr, [[0, 0, 0, 2, 3, 4], [-1, 0, -1, 1, 2, 3, 90]], "models/house.new.json")
        self.assertEqual(n, 2)
        (shape,) = collision.parse(block)
        self.assertEqual((shape.material, shape.joint, len(shape.boxes)), (5, name_hash("root"), 2))
        a, b = shape.boxes
        corners = a.corners()
        for k, (lo, hi) in enumerate(((-2, 0), (-1, 2), (-4, 0))):     # x, z negated; y less the root's 1 m
            self.assertAlmostEqual(min(c[k] for c in corners), lo, places=5)
            self.assertAlmostEqual(max(c[k] for c in corners), hi, places=5)
        corners = b.corners()       # 2 x 2 x 4 m turned 90 degrees: 4 m along x, 2 m along z
        self.assertAlmostEqual(max(c[0] for c in corners) - min(c[0] for c in corners), 4, places=5)
        self.assertAlmostEqual(max(c[2] for c in corners) - min(c[2] for c in corners), 2, places=5)
        self.assertAlmostEqual(sum(c[2] for c in corners) / 8, -1, places=5)
        for bad in ([], [[0, 0, 0, 1, 1]], [[0, 0, 0, 0, 1, 1]], [[0, 0, 0, 1, 1, "x"]], [[0, 0, 0, 1, 1, 1]] * 257, None):
            with self.assertRaises(ValueError):
                _boxes_collision(mr, sr, bad, "models/house.new.json")

    def test_own_boxes_on_a_vehicle(self):
        # 0.598: on a vehicle's two shapes (a hull of 6, a body of 9) the boxes
        # are written as both, else bullets pass through; on a wreck's 15, as 15
        from mercfoundry.modbuild.models import _boxes_collision
        mr = model_record("heli", [joint("root", (0, 0, 0, 1), (0, 0, 0), "")])
        sr = segments_record([segm(QUAD, [0, 1, 2, 3], "root")])       # the base's collision is off by now
        boxes = [[0, 0, 0, 2, 3, 4], [-1, 0, -1, 1, 2, 3, 90]]

        def base(*materials):
            return [collision.parse(collision.new_block(m, name_hash("root"), [((0, 1, 0), (1, 2, 3))]))[0]
                    for m in materials]
        for shapes in (base(6, 9), base(9, 6)):
            block, n = _boxes_collision(mr, sr, boxes, "m", shapes)
            self.assertEqual(n, 2)
            body, hull = collision.parse(block)
            self.assertEqual((body.material, hull.material, len(body.boxes), len(hull.boxes)), (9, 6, 2, 2))
            self.assertEqual({b.material for b in hull.boxes}, {6})
            self.assertEqual([b.corners() for b in body.boxes], [b.corners() for b in hull.boxes])
            self.assertEqual(body.joint, hull.joint)
        many = [[k * 3, 0, 0, k * 3 + 2, 1, 1] for k in range(30)]     # no tree: two plain shapes, as "fitted" makes
        block, _ = _boxes_collision(mr, sr, many, "m", base(6, 9))
        self.assertEqual([(s.kind, len(s.boxes)) for s in collision.parse(block)], [(2, 30), (2, 30)])
        for shapes, want in ((base(15), 15), (base(7), 7), (base(11), 7), ((), 7)):
            (shape,) = collision.parse(_boxes_collision(mr, sr, boxes, "m", shapes)[0])
            self.assertEqual(shape.material, want)

    def test_own_boxes_pitch(self):
        # 0.512: an 8th number pitches a box about its own x, + lifting its
        # +z end (a stair ramp); the .glb's +z is the model's -z
        from mercfoundry.modbuild.models import _boxes_collision
        mr = model_record("block", [joint("root", (0, 0, 0, 1), (0, 0, 0), "")])
        sr = segments_record([segm(QUAD, [0, 1, 2, 3], "root")])
        block, _ = _boxes_collision(mr, sr, [[0, 0, 0, 2, 0.2, 6, 0, 30]], "m")
        corners = collision.parse(block)[0].boxes[0].corners()
        low_z = min(corners, key=lambda c: c[2])      # the .glb's +z end
        high_z = max(corners, key=lambda c: c[2])
        self.assertAlmostEqual(low_z[1] - high_z[1], 6 * 0.5 - 0.2 * 0.866, places=2)
        with self.assertRaises(ValueError):
            _boxes_collision(mr, sr, [[0, 0, 0, 2, 0.2, 6, 0, 95]], "m")

    def test_own_boxes_tree(self):
        # 0.510: 25 boxes or more get retail's kind-3 shape with a CMOP tree
        # (sinf, CBOX, CMOP; cinf 1 shape, 1 box shape, 1 tree, the boxes, the
        # tree's size), and every box is found by the tree at its centre
        from mercfoundry.modbuild.models import _boxes_collision
        mr = model_record("block", [joint("root", (0, 0, 0, 1), (0, 0, 0), "")])
        sr = segments_record([segm(QUAD, [0, 1, 2, 3], "root")])
        boxes = [[x * 3, 0, z * 3, x * 3 + 2, 4, z * 3 + 2] for x in range(6) for z in range(5)]
        block, n = _boxes_collision(mr, sr, boxes, "models/block.new.json")
        items = list(ucfb.iter_chunks(block))
        self.assertEqual(struct.unpack_from("<7H", items[0][1]), (1, 1, 1, 30, 0, 0, 0))
        self.assertEqual(len(items[0][1]), 18)
        self.assertEqual([t for t, _ in ucfb.iter_chunks(items[1][1])], [b"sinf", b"CBOX", b"CMOP"])
        (shape,) = collision.parse(block)
        self.assertEqual((shape.kind, len(shape.boxes), shape.has_tree), (3, 30, True))
        tree = dict(ucfb.iter_chunks(items[1][1]))[b"CMOP"]
        for i, b in enumerate(shape.boxes):
            self.assertIn(i, cmop.query(tree, b.centre, 0.5))
        few, _ = _boxes_collision(mr, sr, boxes[:24], "models/block.new.json")
        self.assertFalse(collision.parse(few)[0].has_tree)

    def test_simplify_mesh(self):
        # 0.400: "collision": "mesh" keeps retail's size (404 triangles at
        # most): a dense 40 x 40 m bumpy sheet (3,200 triangles) comes down
        # under the limit, keeps its corners (points of its own) and extent
        from mercfoundry.modbuild import simplify_mesh, MESH_TRIANGLES
        n = 41
        verts = [(x, 0.3 * ((x * 7 + z * 3) % 5), z) for z in range(n) for x in range(n)]
        tris = []
        for z in range(n - 1):
            for x in range(n - 1):
                a = z * n + x
                tris += [(a, a + 1, a + n), (a + 1, a + n + 1, a + n)]
        v2, t2 = simplify_mesh(verts, tris, MESH_TRIANGLES)
        self.assertLessEqual(len(t2), MESH_TRIANGLES)
        self.assertGreater(len(t2), MESH_TRIANGLES // 3)
        for k in (0, 2):
            self.assertEqual((min(v[k] for v in v2), max(v[k] for v in v2)), (0, 40))
        self.assertTrue(set(v2) <= set(verts))
        self.assertTrue(all(len(set(t)) == 3 and max(t) < len(v2) for t in t2))
        self.assertEqual(simplify_mesh(verts, tris[:10], 400), (verts, tris[:10]))   # small: untouched
        body = collision.mesh_block(v2, t2, name_hash("root"))
        shape = collision.parse(body)[0]
        self.assertEqual(len(shape.triangles), len(t2))
        # a thin mast (0.2 x 30 x 0.2 m, 1,200 triangles) keeps a body
        mast = [(x * 0.2, y * 0.5, z * 0.2) for y in range(61) for x in range(2) for z in range(2)]
        mt = []
        for y in range(60):
            for k in range(4):
                a, b = y * 4 + k, y * 4 + (k + 1) % 4
                mt += [(a, b, a + 4), (b, b + 4, a + 4)] * 3
        mv2, mt2 = simplify_mesh(mast, mt, 100)
        self.assertTrue(0 < len(mt2) <= 100)
        self.assertEqual((min(v[1] for v in mv2), max(v[1] for v in mv2)), (0, 30))

    def test_mesh_skips_nocoll_pieces(self):
        # 0.403: "collision": "mesh" leaves out the pieces "nocoll" names (the
        # import reports them by point count and bounds), so drawn detail
        # beside collision pieces of its own doesn't go into the mesh
        from types import SimpleNamespace as NS
        from mercfoundry.modbuild import _is_skipped
        detail = NS(positions=[(0, 0, 0), (2, 0, 0), (0, 3, 1)])
        wall = NS(positions=[(0, 0, 0), (2, 0, 0), (0, 3, 1.5)])
        skip = [(3, (0.005, 0, 0, 2, 3, 1.01))]
        self.assertTrue(_is_skipped(detail, skip))
        self.assertFalse(_is_skipped(wall, skip))                 # other bounds
        self.assertFalse(_is_skipped(NS(positions=detail.positions[:2]), skip))   # other point count
        self.assertFalse(_is_skipped(detail, ()))

    def test_rotor_warnings(self):
        # 0.401: a rotor drawn flat while its joint spins it on a canted axis
        # (a mod's UH-60 tail rotor) is warned; one square to its axis isn't
        import math as _m
        from types import SimpleNamespace as NS
        from mercfoundry.modbuild import rotor_warnings
        a = _m.radians(12.4) / 2
        q = (0.0, 0.0, _m.sin(a - _m.pi / 4), _m.cos(a - _m.pi / 4))     # local y -> about (0.98, 0.21, 0)
        joints = [NS(name="root", parent="", rotation=(0, 0, 0, 1), translation=(0, 0, 0)),
                  NS(name="Tailrotor", parent="root", rotation=q, translation=(0, 4, 8))]

        def disc(normal):
            u = (0.0, 0.0, 1.0)
            v = (normal[1] * u[2] - normal[2] * u[1], normal[2] * u[0] - normal[0] * u[2], normal[0] * u[1] - normal[1] * u[0])
            return [(0 + 1.6 * (_m.cos(t) * u[0] + _m.sin(t) * v[0]), 4 + 1.6 * (_m.cos(t) * u[1] + _m.sin(t) * v[1]),
                     8 + 1.6 * (_m.cos(t) * u[2] + _m.sin(t) * v[2])) for t in [k * _m.tau / 12 for k in range(12)]]

        from mercfoundry import model as _model
        xf = _model.joint_transforms(joints)
        ax = _model._qrot(xf[name_hash("Tailrotor")][0], (0.0, 1.0, 0.0))
        self.assertAlmostEqual(ax[1], _m.sin(_m.radians(12.4)), places=3)
        flat = NS(joints=joints, pieces=[NS(joint=name_hash("Tailrotor"), positions=disc((1.0, 0.0, 0.0)))])
        square = NS(joints=joints, pieces=[NS(joint=name_hash("Tailrotor"), positions=disc(ax))])
        self.assertEqual(len(rotor_warnings(flat)), 1)
        self.assertIn("wobble", rotor_warnings(flat)[0])
        self.assertEqual(rotor_warnings(square), [])

    def test_with_collision_of(self):
        # a new model keeping its base's collision ("collision": "base" in its
        # .new.json): its own fitted shapes go, the base's come in whole
        piece = segm(QUAD, [0, 1, 2, 3], "root")
        base = segments_record([piece, cshp([box_shape(9, "root", [((0, 1, 0), (1, 2, 3))]),
                                             box_shape(6, "root", [((0, 4, 0), (4, 0.2, 4))])], 2)])
        fitted = segments_record([piece, piece, cshp([box_shape(7, "root", [((0, 4, 0), (8, 0.3, 8))])], 1)])
        out = model.with_collision_of(fitted, base)

        def parts(rec):
            cseg = ucfb.unwrap(rec, b"CSEG")
            size, _ = struct.unpack_from("<II", cseg)
            return list(ucfb.iter_chunks(list(ucfb.iter_chunks(script.decompress(cseg[8:], size)))[0][1]))

        kinds = [t for t, _ in parts(out)]
        self.assertEqual(kinds, [b"segm", b"segm", b"cshp"])               # its own pieces, one collision block
        self.assertEqual(parts(out)[-1], parts(base)[-1])                     # the base's, byte for byte

    def test_split_vehicle_boxes(self):
        # one generated shape (7) on a vehicle becomes its body (9) and a hull
        # copy (6) bullets hit, as retail vehicles have
        body = collision.new_block(7, name_hash("root"), [((0, 1, 0), (1, 0.5, 2)), ((0, 2, 0), (0.5, 0.5, 1))])
        self.assertFalse(collision.is_vehicle_collision(collision.parse(body)))
        split = collision.split_vehicle_boxes(body)
        shapes = collision.parse(split)
        self.assertEqual([sh.material for sh in shapes], [9, 6])
        self.assertEqual([[b.material for b in sh.boxes] for sh in shapes], [[9, 9], [6, 6]])
        self.assertEqual([b.centre for b in shapes[0].boxes], [b.centre for b in shapes[1].boxes])
        self.assertEqual(struct.unpack_from("<4H", list(ucfb.iter_chunks(split))[0][1]), (2, 2, 0, 4))
        self.assertTrue(collision.is_vehicle_collision(shapes))
        with self.assertRaises(ValueError):
            collision.split_vehicle_boxes(split)

    def test_convex_hull(self):
        cube = [(x, y, z) for x in (0, 1) for y in (0, 2) for z in (0, 3)]
        verts, planes = collision.convex_hull(cube + [(0.5, 1, 1.5), (1, 1, 1.5), (0.5, 2, 3)])
        self.assertEqual(sorted(verts), sorted(cube))                     # inner and face points left out
        self.assertEqual(len(planes), 6)                                  # a face's two triangles one plane
        for p in planes:
            self.assertAlmostEqual(sum(c * c for c in p[:3]), 1)
            self.assertLessEqual(max(p[0] * v[0] + p[1] * v[1] + p[2] * v[2] + p[3] for v in cube), 1e-6)
        self.assertLess(collision.hull_error(planes, [(0.5, 1, 1)]), 0)
        self.assertAlmostEqual(collision.hull_error(planes, [(0.5, 2.5, 1)]), 0.5)
        with self.assertRaises(ValueError):
            collision.convex_hull([(0, 0, 0), (1, 0, 0), (0, 1, 0), (1, 1, 0)])   # flat

    def test_simplified_hull(self):
        # a round can: many points; dropped while none stands out over the
        # tolerance, and to `most` whatever that costs
        import math as m
        can = [(m.cos(a / 12 * 2 * m.pi), y, m.sin(a / 12 * 2 * m.pi)) for a in range(12) for y in (0, 1)]
        v, pl, e = collision.simplified_hull(can)
        self.assertEqual((len(v), e), (24, 0))                            # none could go
        # a box with a 1 cm bump: the bump goes; 5 cm stays
        box = [(x, y, z) for x in (0, 1) for y in (0, 1) for z in (0, 1)]
        v, pl, e = collision.simplified_hull(box + [(0.5, 1.01, 0.5)])
        self.assertEqual(sorted(v), sorted(box))
        self.assertAlmostEqual(e, 0.01, places=4)
        self.assertAlmostEqual(collision.hull_error(pl, box + [(0.5, 1.01, 0.5)]), e, places=6)
        self.assertEqual(len(collision.simplified_hull(box + [(0.5, 1.05, 0.5)])[0]), 9)
        v, pl, e = collision.simplified_hull(can, most=8)
        self.assertLessEqual(len(v), 8)
        self.assertGreater(e, collision.HULL_TOLERANCE)
        v, _, _ = collision.simplified_hull(can, planes_most=10)
        self.assertLessEqual(len(collision.convex_hull(v)[1]), 10)

    def test_body_as_hull(self):
        # 0.613: a jeep's box body as one convex hull (kind 5), laid out as
        # retail's hull body with a box bullet hull: cinf 2 shapes, 1 box
        # shape, no tree, the hull's boxes, 0 meshes, 1 hull, then its points
        boxes = [((0, 0.5, 0), (1, 0.5, 2)), ((0, 1.25, -0.5), (0.8, 0.25, 1))]
        split = collision.split_vehicle_boxes(collision.new_block(9, name_hash("root"), boxes))
        block, corners, error = collision.body_as_hull(split)
        shapes = collision.parse(block)
        self.assertEqual([(s.material, s.kind, len(s.boxes)) for s in shapes], [(9, 5, 0), (6, 2, 2)])
        self.assertEqual(len(shapes[0].vertices), corners)
        self.assertAlmostEqual(error, 0, places=6)
        cinf = list(ucfb.iter_chunks(block))[0][1]
        self.assertEqual(struct.unpack("<9H", cinf), (2, 1, 0, 2, 0, 1, 0, corners, 0))
        parts = dict(ucfb.iter_chunks(list(ucfb.iter_chunks(block))[1][1]))
        self.assertEqual(struct.unpack_from("<4I", parts[b"sinf"]), (9, name_hash("root"), 5, 1))
        self.assertEqual(struct.unpack_from("<IHHH", parts[b"CMSH"]), (9, corners, 0, len(shapes[0].planes)))
        for b in shapes[1].boxes:
            self.assertLessEqual(collision.hull_error(shapes[0].planes, b.corners()), 1e-5)
        self.assertTrue(collision.has_hull_body(shapes))
        self.assertFalse(collision.has_hull_body(collision.parse(split)))
        self.assertTrue(collision.is_vehicle_collision(shapes))
        with self.assertRaises(ValueError):
            collision.body_as_hull(block)                                  # no box body left

class ImportCollisionTests(unittest.TestCase):
    def setUp(self):
        joints = [joint("root", (0, 0, 0, 1), (0, 0, 0), ""), joint("arm", (0, 0, 0, 1), (5, 0, 0), "root")]
        self.mr = model_record("thing", joints)
        self.sr = segments_record([segm(QUAD, [0, 1, 2, 3], "root")])
        self.m = model.decode(self.mr, self.sr)

    def obj_with(self, names):
        obj, _ = model.to_obj(self.m, 0)
        lines = obj.splitlines()
        for n, name in enumerate(names):
            nv = sum(1 for l in lines if l.startswith("v "))
            lines += [f"o {name}", "usemtl tex"]
            lines += [f"v {-x} {y} {-z}" for x, y, z in ((5, 0, 0), (6, 0, 0), (5, 2, 1))]   # OBJ = game turned half round
            lines.append(f"f {nv + 1} {nv + 2} {nv + 3}")
        return "\n".join(lines) + "\n"

    def test_new_piece_gets_box_in_joint_space(self):
        nm, ns, rep = mi.import_obj(self.mr, self.sr, self.obj_with(["new_arm", "new_arm_nocoll"]))
        self.assertEqual(rep.collision_boxes, 1)
        m2 = model.decode(nm, ns)
        (shape,) = m2.collision
        self.assertEqual(shape.joint, name_hash("arm"))
        box = shape.boxes[0]
        # Model-space x 5..6 is 0..1 in the arm joint's space (arm sits at x = 5).
        self.assertAlmostEqual(box.centre[0], 0.5, places=3)
        self.assertAlmostEqual(box.half[1], 1.0, places=3)
        tris = m2.collision_triangles()
        self.assertAlmostEqual(max(v[0] for t in tris for v in t), 6.0, places=3)

    def test_solid_box_round_a_scattered_piece_is_warned(self):
        # 0.350: a crown of leaves (points spread through its box) made one
        # solid block; a box-shaped piece (every point on a face) is fine
        obj, _ = model.to_obj(self.m, 0)
        lines = obj.splitlines()
        nv = sum(1 for l in lines if l.startswith("v "))
        pts = [(5, 0, 0), (8, 0, 0), (5, 3, 0), (5, 0, 3), (8, 3, 3)] + [(6.5, 1.5, 1.5), (6, 1, 2), (7, 2, 1), (6.2, 1.8, 1.1)] * 2
        lines += ["o leaves", "usemtl tex"] + [f"v {-x} {y} {-z}" for x, y, z in pts]
        lines += [f"f {nv + i + 1} {nv + i + 2} {nv + i + 3}" for i in range(0, len(pts) - 2, 3)]
        nm, ns, rep = mi.import_obj(self.mr, self.sr, "\n".join(lines) + "\n")
        self.assertEqual(rep.collision_boxes, 1)
        self.assertTrue(any("solid collision box leaves 3.0 x 3.0 x 3.0 m" in w for w in rep.warnings), rep.warnings)
        cube = [(5, 0, 0), (8, 0, 0), (5, 3, 0), (5, 0, 3), (8, 3, 3), (8, 3, 0), (8, 0, 3), (5, 3, 3)]
        lines = obj.splitlines() + ["o block", "usemtl tex"] + [f"v {-x} {y} {-z}" for x, y, z in cube]
        lines += [f"f {nv + 1} {nv + 2} {nv + 3}", f"f {nv + 4} {nv + 5} {nv + 6}", f"f {nv + 6} {nv + 7} {nv + 8}"]
        nm, ns, rep = mi.import_obj(self.mr, self.sr, "\n".join(lines) + "\n")
        self.assertFalse(any("solid collision box" in w for w in rep.warnings), rep.warnings)

    def test_nocoll_patterns_name_pieces_without_a_box(self):
        # 0.352: "nocoll" in models/<name>.new.json, without renaming pieces
        nm, ns, rep = mi.import_obj(self.mr, self.sr, self.obj_with(["new_arm", "rooftop0"]), no_collision=["Rooftop*"])
        self.assertEqual(rep.collision_boxes, 1)
        nm, ns, rep = mi.import_obj(self.mr, self.sr, self.obj_with(["new_arm"]), no_collision=["net"])
        self.assertEqual(rep.collision_boxes, 1)
        self.assertTrue(any("'net' matches no new piece" in w for w in rep.warnings), rep.warnings)

    def test_fresh_bounds_are_the_pieces_alone(self):
        # 0.353: a new model kept its base's bounds (the bike the Daewoo's)
        body, pads = ucfb.unwrap(self.mr, b"modl", with_pad=True)
        items, last = ucfb.split(body)
        info = bytearray(dict(items)[b"INFO"])
        struct.pack_into("<6f", info, 32, -50, -50, -50, 50, 50, 50)
        big = ucfb.wrap(b"modl", ucfb.pack_children([(t, bytes(info) if t == b"INFO" else b) for t, b in items], last), pads)
        text = self.obj_with(["new_arm"])
        grown = model.decode(*mi.import_obj(big, self.sr, text)[:2]).bounds
        fresh = model.decode(*mi.import_obj(big, self.sr, text, fresh_bounds=True)[:2]).bounds
        self.assertEqual(tuple(grown[0]), (-50, -50, -50))
        self.assertLess(max(abs(v) for v in fresh[0] + fresh[1]), 10)
        self.assertAlmostEqual(fresh[1][0], 6.0, places=3)

    def test_template_is_the_usual_material_across_joints(self):
        # 0.357: civ_veh_bus's first pane is opaque (0x100), the rest
        # translucent (0x101), each on its own joint: the new glass copies 0x101
        from types import SimpleNamespace as P
        panes = [P(texture=5, material=(9, 100, 100, 5, 0, 0x100, 0x21)),
                 P(texture=5, material=(9, 101, 101, 5, 0, 0x101, 0x21)),
                 P(texture=5, material=(9, 102, 102, 5, 0, 0x101, 0x21))]
        self.assertEqual(mi.template_piece(panes, 5).material[5], 0x101)

    def test_template_skips_far_panes_and_ties_go_translucent(self):
        # 0.405: civ_veh_unaidtruck: an opaque pane drawn far (lod_mask 2)
        # first, a translucent one near (1): the near one's material
        from types import SimpleNamespace as P
        far = P(texture=5, lod_mask=2, material=(9, 100, 100, 5, 0, 0x100, 0x21))
        near = P(texture=5, lod_mask=1, material=(9, 101, 101, 5, 0, 0x101, 0x21))
        self.assertIs(mi.template_piece([far, near], 5), near)
        # a tie among near pieces goes to the translucent one
        opaque = P(texture=5, lod_mask=1, material=(9, 102, 102, 5, 0, 0x100, 0x21))
        self.assertIs(mi.template_piece([opaque, near], 5), near)

    def test_collision_can_be_turned_off(self):
        nm, ns, rep = mi.import_obj(self.mr, self.sr, self.obj_with(["new_arm"]), collision=False)
        self.assertEqual(rep.collision_boxes, 0)
        self.assertEqual(model.decode(nm, ns).collision, [])


if __name__ == "__main__":
    unittest.main()


def mesh_shape(material, joint_name, kind=5):
    sinf = struct.pack("<4I", material, name_hash(joint_name), kind, 1)
    cmsh = struct.pack("<IHHH", 0, 3, 1, 0) + struct.pack("<9f", 0, 0, 0, 1, 0, 0, 0, 1, 0) + struct.pack("<3H", 0, 1, 2)
    return ucfb.pack_chunk(b"shap", ucfb.pack_children([(b"sinf", sinf), (b"CMSH", cmsh)]))


def segments_with_collision(segms, cshp_chunk):
    from mercfoundry import script
    tree = ucfb.pack_chunk(b"ucfb", b"".join(segms) + cshp_chunk)
    packed = script.compress(tree)
    return ucfb.wrap(b"CSEG", struct.pack("<II", len(tree), len(packed)) + packed)


class ShapeLimitTests(unittest.TestCase):
    """New boxes must never give a model a third collision shape."""

    def setUp(self):
        self.joints = [joint("root", (0, 0, 0, 1), (0, 0, 0), ""), joint("arm", (0, 0, 0, 1), (5, 0, 0), "root")]
        self.mr = model_record("thing", self.joints)

    def run_import(self, cshp_chunk):
        sr = segments_with_collision([segm(QUAD, [0, 1, 2, 3], "root")], cshp_chunk)
        m = model.decode(self.mr, sr)
        obj, _ = model.to_obj(m, 0)
        lines = obj.splitlines()
        nv = sum(1 for l in lines if l.startswith("v "))
        lines += ["o new_arm", "usemtl tex", "v -5 0 0", "v -6 0 0", "v -5 2 -1", f"f {nv + 1} {nv + 2} {nv + 3}"]
        nm, ns, rep = mi.import_obj(self.mr, sr, "\n".join(lines) + "\n")
        self.last_sr = ns
        return model.decode(nm, ns), rep

    def test_edited_piece_collision_follows_it(self):
        # A box around the quad (its own) and one far off (another part's).
        plain = model.decode(self.mr, segments_with_collision([segm(QUAD, [0, 1, 2, 3], "root")],
                                                              cshp([box_shape(7, "root", [((0, 0, 0), (1, 1, 1))])], 1)))
        pts = plain.pieces[0].positions
        lo = [min(p[a] for p in pts) for a in range(3)]
        hi = [max(p[a] for p in pts) for a in range(3)]
        own = (tuple((lo[a] + hi[a]) / 2 for a in range(3)), tuple(max((hi[a] - lo[a]) / 2, 0.01) for a in range(3)))
        far = ((40.0, 0.0, 0.0), (1.0, 1.0, 1.0))
        sr = segments_with_collision([segm(QUAD, [0, 1, 2, 3], "root")], cshp([box_shape(7, "root", [own, far])], 2))
        m = model.decode(self.mr, sr)
        obj, _ = model.to_obj(m, 0)
        # Move the piece 3 m along the game's +x (the OBJ's -x).
        lines = [f"v {float(l.split()[1]) - 3} " + " ".join(l.split()[2:]) if l.startswith("v ") else l
                 for l in obj.splitlines()]
        nm, ns, rep = mi.import_obj(self.mr, sr, "\n".join(lines) + "\n")
        self.assertEqual((rep.edited, rep.collision_boxes_moved, rep.collision_boxes), ([0], 1, 0))
        (shape,) = model.decode(nm, ns).collision
        centres = sorted(round(b.centre[0], 2) for b in shape.boxes)
        self.assertEqual(centres, sorted([round(own[0][0] + 3, 2), 40.0]))     # far box kept, own box moved
        # An edit that keeps the outline (here none) leaves collision alone.
        nm2, ns2, rep2 = mi.import_obj(self.mr, sr, obj)
        self.assertEqual((ns2, rep2.collision_boxes_moved), (sr, 0))

    def test_appends_into_existing_box_shape(self):
        block = cshp([mesh_shape(6, "root", kind=4), box_shape(9, "root", [((0, 0, 0), (1, 1, 1))], kind=2)], 1)
        m2, rep = self.run_import(block)
        self.assertEqual(len(m2.collision), 2)            # shape count unchanged
        box_shape_ = m2.collision[1]
        self.assertEqual(len(box_shape_.boxes), 2)
        added = box_shape_.boxes[1]
        self.assertEqual(added.material, 9)
        # Built in the arm's space (x 0..1), stored in the root's space (x 5..6).
        self.assertAlmostEqual(added.centre[0], 5.5, places=3)
        self.assertEqual(rep.collision_boxes, 1)

    def test_converts_convex_hull_to_boxes(self):
        # Like the Humvee: a triangle hull mesh with a tree, and a convex hull.
        block = cshp([tree_mesh_shape(6, "root"), hull_shape(9, "root")], 0, kinds=(0, 1, 1, 1))
        m2, rep = self.run_import(block)
        self.assertEqual(len(m2.collision), 2)            # shape count unchanged
        mesh, boxes = m2.collision
        self.assertEqual((len(mesh.vertices), len(mesh.triangles)), (3, 1))   # mesh untouched
        self.assertEqual((boxes.kind, boxes.material, boxes.is_mesh), (2, 9, False))
        self.assertEqual(rep.collision_boxes, 1)
        # Hull slices stay inside the hull's bounds (unit corner, 0..1)...
        for b in boxes.boxes[:-1]:
            for c in b.corners():
                self.assertTrue(all(-1e-6 <= c[k] <= 1 + 1e-6 for k in range(3)))
        # ...and the new box is stored in the root's space: the arm piece sits at x 5..6.
        self.assertAlmostEqual(boxes.boxes[-1].centre[0], 5.5, places=3)
        cinf = list(ucfb.iter_chunks(raw_cshp(self.last_sr)))[0][1]
        shapes, kind23, trees, total, k4, k5 = struct.unpack_from("<6H", cinf)
        self.assertEqual((shapes, kind23, trees, total, k4, k5), (2, 1, 1, len(boxes.boxes), 1, 0))
        verts, tris = struct.unpack_from("<HH", cinf, 14)
        self.assertEqual((verts, tris), (3, 1))           # hull points no longer counted

    def test_hull_only_model_is_converted(self):
        m2, rep = self.run_import(cshp([hull_shape(6, "root")], 0, kinds=(0, 0, 0, 1)))
        self.assertEqual(len(m2.collision), 1)
        self.assertEqual((m2.collision[0].kind, m2.collision[0].material), (2, 6))

    def test_triangle_mesh_is_last_resort(self):
        block = cshp([tree_mesh_shape(6, "root"), tree_mesh_shape(9, "root")], 0, kinds=(0, 2, 2, 0))
        m2, rep = self.run_import(block)
        self.assertEqual(len(m2.collision), 2)
        mesh = m2.collision[0]
        self.assertEqual((len(mesh.vertices), len(mesh.triangles)), (3 + 8, 1 + 12))
        self.assertTrue(any("triangle mesh" in w for w in rep.warnings))
        # Stored in the root's space: the arm piece sits at x 5..6.
        self.assertAlmostEqual(max(v[0] for v in mesh.vertices), 6.0, places=3)
        # The rebuilt tree finds the new triangles, and cinf totals follow.
        body = raw_cshp(self.last_sr)
        tree = shape_part(body, 0, b"CMOP")
        hits = cmop.query(tree, (5.5, 1.0, 0.0), 0.1)
        self.assertTrue(hits and all(1 <= h < 13 for h in hits))
        cinf = list(ucfb.iter_chunks(body))[0][1]
        verts, tris, size = struct.unpack_from("<HHI", cinf, 14)
        self.assertEqual((verts, tris), (11 + 3, 13 + 1))
        sizes = [struct.unpack_from("<I", shape_part(body, i, b"CMOP"), 16)[0] for i in (0, 1)]
        self.assertEqual(size, sum((n + 0x30 + 15) // 16 * 16 for n in sizes))


class TreeTests(unittest.TestCase):
    def test_build_and_query(self):
        import random
        random.seed(3)
        prims = []
        for _ in range(300):
            c = [random.uniform(-20, 20) for _ in range(3)]
            h = [random.uniform(0.05, 1.5) for _ in range(3)]
            prims.append(([c[k] - h[k] for k in range(3)], [c[k] + h[k] for k in range(3)]))
        data = cmop.build(prims)
        self.assertEqual(sorted(cmop.query(data, (0, 0, 0), 100)), list(range(300)))
        for _ in range(200):
            c = [random.uniform(-22, 22) for _ in range(3)]
            r = random.uniform(0.1, 6)
            got = set(cmop.query(data, c, r))
            for i, (a, b) in enumerate(prims):
                d = sum(max(a[k] - c[k], 0, c[k] - b[k]) ** 2 for k in range(3)) ** 0.5
                if d < r:
                    self.assertIn(i, got)

    def test_walker_opcodes(self):
        def tree(stream):  # min (0,0,0); scale makes one 8-bit cell 1 m
            return struct.pack("<4fI", 0, 0, 0, 65536.0, len(stream)) + bytes(stream)
        # Split on x: left (max 10) is leaf 0; right (min 20) adds 2 to the base, then leaf 7.
        s = [0x10, 10, 20, 1, 0x30, 0x09, 2, 0x50, 7]
        self.assertEqual(cmop.query(tree(s), (5, 0, 0), 1), [0])
        self.assertEqual(cmop.query(tree(s), (30, 0, 0), 1), [9])
        self.assertEqual(sorted(cmop.query(tree(s), (15, 0, 0), 8)), [0, 9])
        # A failed bounds test ends the stream; a 16-bit jump skips bytes.
        self.assertEqual(cmop.query(tree([0x27, 50, 60, 0x31]), (0, 0, 0), 1), [])
        self.assertEqual(cmop.query(tree([0x06, 0, 1, 0xFF, 0x32]), (0, 0, 0), 1), [2])


def tree_mesh_shape(material, joint_name):
    verts = [(0, 0, 0), (1, 0, 0), (0, 1, 0)]
    sinf = struct.pack("<4I", material, name_hash(joint_name), 4, 1)
    cmsh = struct.pack("<IHHH", 6, 3, 1, 0) + b"".join(struct.pack("<3f", *v) for v in verts)
    cmsh += struct.pack("<3H", 0, 1, 2)
    tree = cmop.build([([0, 0, 0], [1, 1, 0])])
    return ucfb.pack_chunk(b"shap", ucfb.pack_children([(b"sinf", sinf), (b"CMSH", cmsh), (b"CMOP", tree)]))


def hull_shape(material, joint_name):
    verts = [(0, 0, 0), (1, 0, 0), (0, 1, 0), (0, 0, 1)]
    planes = [(-1, 0, 0, 0), (0, -1, 0, 0), (0, 0, -1, 0), (0.577, 0.577, 0.577, -0.577)]
    sinf = struct.pack("<4I", material, name_hash(joint_name), 5, 1)
    cmsh = struct.pack("<IHHH", 9, 4, 0, 4) + b"".join(struct.pack("<3f", *v) for v in verts)
    cmsh += b"".join(struct.pack("<4f", *pl) for pl in planes)
    return ucfb.pack_chunk(b"shap", ucfb.pack_children([(b"sinf", sinf), (b"CMSH", cmsh)]))


def raw_cshp(segments_record):
    cseg = ucfb.unwrap(segments_record, b"CSEG")
    size, _ = struct.unpack_from("<II", cseg)
    root = list(ucfb.iter_chunks(script.decompress(cseg[8:], size)))[0][1]
    return next(b for t, b in ucfb.iter_chunks(root) if t == b"cshp")


def shape_part(body, index, tag):
    shapes = [b for t, b in ucfb.iter_chunks(body) if t == b"shap"]
    return dict(ucfb.iter_chunks(shapes[index]))[tag]


class BulletCrownTests(unittest.TestCase):
    def test_crown_box_and_bullet_shape(self):
        trunk = collision.Box(7, (0.2, 5.6, 0.2), (1, 0, 0, 0, 1, 0, 0, 0, 1), (0, 5.6, 0))
        centre, half = collision.crown_box(((-5, 0, -5), (5, 18, 5)), trunk)
        self.assertEqual(centre, (0.0, 11.8, 0.0))
        self.assertEqual(half, (3.5, 6.2, 3.5))          # from the trunk box's middle to the top, 70% as wide
        # a segments record with a trunk shape gets a shape only bullets hit, its own
        block = cshp([box_shape(7, "root", [((0, 5.6, 0), (0.2, 5.6, 0.2))])], 1)
        tree = ucfb.pack_chunk(b"ucfb", block)
        packed = script.compress(tree)
        seg = ucfb.wrap(b"CSEG", struct.pack("<II", len(tree), len(packed)) + packed)
        new = collision.add_segments_bullet_boxes(seg, name_hash("root"), [(centre, half)])
        cseg = ucfb.unwrap(new, b"CSEG")
        size, _ = struct.unpack_from("<II", cseg)
        items = list(ucfb.iter_chunks(list(ucfb.iter_chunks(script.decompress(cseg[8:], size)))[0][1]))
        body = dict(items)[b"cshp"]
        trunk_shape, crown = collision.parse(body)
        self.assertEqual(trunk_shape.material, 7)
        self.assertEqual((crown.material, crown.kind, crown.joint), (collision.BULLETS_ONLY, 2, name_hash("root")))
        self.assertEqual(tuple(round(v, 3) for v in crown.boxes[0].half), (3.5, 6.2, 3.5))
