import math
import struct
import unittest

from mercfoundry import road_mesh as rm, terrain_decals as td
from tests.test_terrain import decal_chunks, SIZE

ST = "sw_decal_road_straight"


def cross(t):
    (ax, az, *_), (bx, bz, *_), (cx, cz, *_) = t
    return (bx - ax) * (cz - az) - (bz - az) * (cx - ax)


class RibbonTest(unittest.TestCase):
    def test_straight_road_maps_the_whole_texture_width(self):
        tris = rm.ribbon({"texture": ST, "points": [[0, 0], [40, 0]], "span": 20})
        self.assertEqual(len(tris), 2)
        for t in tris:
            self.assertLess(cross(t), 0)                       # the terrain's winding
            for x, z, u, v in t:
                self.assertAlmostEqual(u, 1024 + z / 20 * 2048 * -1, delta=1e-6)   # left of travel (+z side) is u 0
                self.assertAlmostEqual(v, x / 20 * 2048, delta=1e-6)

    def test_sharp_bend_doesnt_fold(self):
        tris = rm.ribbon({"texture": ST, "points": [[0, 0], [30, 0], [31, 3], [0, 6]], "span": 20})
        self.assertTrue(tris)
        self.assertTrue(all(cross(t) < 0 for t in tris))


class CutTest(unittest.TestCase):
    def test_pieces_lie_in_one_terrain_triangle_and_keep_the_mapping(self):
        tri = rm._cw((-3.0, -5.0, 0.0, 0.0), (21.0, 2.0, 2048.0, 0.0), (5.0, 19.0, 0.0, 2048.0))
        pieces = rm.cut(tri, SIZE, 8.0)
        half = SIZE * 8 / 2
        area = 0.0
        for (px, pz), ts in pieces.items():
            for t in ts:
                self.assertLess(cross(t), 0)
                area += abs(cross(t)) / 2
                cx = sum(p[0] for p in t) / 3 + half
                cz = sum(p[1] for p in t) / 3 + half - 8
                c, r = int(cx // 8), int(cz // 8)
                fx, fz = cx / 8 - c, cz / 8 - r
                lower = fx + fz <= 1
                self.assertEqual((px, pz), (c // 8, r // 8))
                for x, z, u, v in t:                       # every corner in the same terrain triangle
                    gx, gz = (x + half) / 8 - c, (z + half - 8) / 8 - r
                    self.assertTrue(-1e-6 <= gx <= 1 + 1e-6 and -1e-6 <= gz <= 1 + 1e-6)
                    self.assertTrue(gx + gz <= 1 + 1e-6 if lower else gx + gz >= 1 - 1e-6)
                    ls = rm._bary(tri, x, z)
                    self.assertAlmostEqual(u, sum(l * p[2] for l, p in zip(ls, tri)), delta=1e-3)
                    self.assertAlmostEqual(v, sum(l * p[3] for l, p in zip(ls, tri)), delta=1e-3)
        self.assertAlmostEqual(area, abs(cross(tri)) / 2, delta=1e-3)


class JunctionTest(unittest.TestCase):
    def test_bend_outer_wedge_is_covered(self):
        roads = [{"texture": ST, "points": [[-60, 0], [0, 0]], "span": 26},
                 {"texture": ST, "points": [[0, 0], [10, 60]], "span": 26}]
        j = td.find_junctions(roads, rm.JUNCTION_TOLERANCE)[0]
        inner, fringe = rm.junction_surface(roads, j)
        self.assertTrue(inner and fringe)
        # the outside of the bend, just past the meeting point, is in the surface
        a = math.atan2(60, 10)
        out = (math.pi + a) / 2 + math.pi                 # away from both arms
        x, z = math.cos(out) * 4, math.sin(out) * 4
        self.assertTrue(any(all(c >= -1e-9 for c in rm._bary(t, x, z)) for t in inner))
        self.assertTrue(all(cross(t) < 0 for t in inner + fringe))
        # 0.414: the fringe runs across the texture's fade, from opaque (0.62) to clear (0.75)
        us = {round(p[2]) for t in fringe for p in t}
        self.assertEqual(us, {round(0.62 * 2048), round(0.75 * 2048)})


class StraightOnTest(unittest.TestCase):
    def test_road_pieces_meeting_straight_get_no_surface(self):
        # 0.417: two pieces meeting end to end nearly straight (a big new map: squares mid-road)
        doc = {"mesh": True, "junction_texture": "plain",
               "roads": [{"texture": ST, "points": [[-60, 0], [0, 0]], "span": 26},
                         {"texture": ST, "points": [[0, 0], [60, 5]], "span": 26}]}
        self.assertFalse(any(tex == "plain" for b in rm.build(doc, SIZE, 8.0).values() for _, tex, _ in b))
        doc["roads"][1]["points"] = [[0, 0], [10, 60]]                     # a bend keeps its surface
        self.assertTrue(any(tex == "plain" for b in rm.build(doc, SIZE, 8.0).values() for _, tex, _ in b))


class ListedPieceTest(unittest.TestCase):
    def doc(self, texture="sw_decal_road_cross", angle=0, stem=True):
        roads = [{"texture": ST, "points": [[-80, 0], [80, 0]], "span": 26}]
        ribbons = [{"texture": ST, "points": [[0, 0], [0, 80]] if not stem else [[0, -80], [0, 80]], "span": 26}]
        return {"mesh": True, "junction_texture": "plain", "roads": roads, "ribbons": ribbons,
                "junctions_at": [{"x": 0, "z": 0, "roads": [0, 1], "texture": texture, "angle": angle, "span": 26}]}

    def test_cross_piece_replaces_the_surface_and_clips_the_arms(self):
        warnings = []
        meshes = rm.build(self.doc(), SIZE, 8.0, warnings)
        self.assertEqual(warnings, [])
        by = {}
        for b in meshes.values():
            for _, tex, tris in b:
                by.setdefault(tex, []).extend(tris)
        self.assertNotIn("plain", by)
        # 0.429: only the cross the texture draws, not its see-through corners
        (u0, u1), (v0, v1) = rm.PIECE_BARS
        area = sum(abs(cross(t)) / 2 for t in by["sw_decal_road_cross"])
        self.assertAlmostEqual(area, 26 * 26 * ((u1 - u0) + (v1 - v0) * (1 - (u1 - u0))), delta=1e-3)
        for t in by["sw_decal_road_cross"]:                 # retail's mapping: 2048 to the side, u along x
            for x, z, u, v in t:
                self.assertAlmostEqual(u, (x / 26 + 0.5) * 2048, delta=1e-3)
                self.assertAlmostEqual(v, (z / 26 + 0.5) * 2048, delta=1e-3)
            su = sum(p[2] for p in t) / 3 / 2048
            sv = sum(p[3] for p in t) / 3 / 2048
            self.assertTrue(u0 <= su <= u1 or v0 <= sv <= v1, (su, sv))      # no triangle in a corner
        for t in by[ST]:                                    # no ribbon under the piece
            cx, cz = sum(p[0] for p in t) / 3, sum(p[1] for p in t) / 3
            self.assertFalse(abs(cx) < 12.9 and abs(cz) < 12.9, (cx, cz))

    def test_t_piece_is_the_road_and_its_stem(self):
        meshes = rm.build(self.doc("sw_decal_road_t", angle=90, stem=False), SIZE, 8.0)
        tris = [t for b in meshes.values() for _, tex, ts in b if tex == "sw_decal_road_t" for t in ts]
        (u0, u1), (v0, v1) = rm.PIECE_BARS
        area = sum(abs(cross(t)) / 2 for t in tris)
        self.assertAlmostEqual(area, 26 * 26 * ((u1 - u0) + (v1 - v0) * (1 - u1)), delta=1e-3)
        for t in tris:
            su = sum(p[2] for p in t) / 3 / 2048
            self.assertGreater(su, u0 - 1e-9)                # nothing left of the road across

    def test_t_needs_its_stem_along_u(self):
        warnings = []
        rm.build(self.doc("sw_decal_road_t", angle=90, stem=False), SIZE, 8.0, warnings)
        self.assertEqual(warnings, [])                      # stem +z = angle 90
        warnings = []
        rm.build(self.doc("sw_decal_road_t", angle=0, stem=False), SIZE, 8.0, warnings)
        self.assertEqual(len(warnings), 1)

    def test_skewed_or_short_arms_fall_back(self):
        for doc in (self.doc(angle=20), self.doc("sw_decal_road_cross", stem=False)):
            warnings = []
            meshes = rm.build(doc, SIZE, 8.0, warnings)
            self.assertEqual(len(warnings), 1, warnings)
            self.assertIn("plain", {tex for b in meshes.values() for _, tex, _ in b})


class PackTest(unittest.TestCase):
    def test_layout(self):
        doc = {"mesh": True, "junction_texture": "plain",
               "roads": [{"texture": ST, "points": [[-60, 0], [60, 0]], "span": 26},
                         {"texture": ST, "points": [[0, -60], [0, 60]], "span": 26}]}
        meshes = rm.build(doc, SIZE, 8.0)
        heights = [[float(r) for c in range(SIZE)] for r in range(SIZE)]
        data = rm.pack(meshes, ["", ST, "plain"], SIZE, 8.0, heights)
        self.assertEqual(data[:4], b"FRD1")
        self.assertEqual(struct.unpack_from("<I", data, 4)[0], len(data))
        size, _, spacing = struct.unpack_from("<HHf", data, 8)
        self.assertEqual((size, spacing), (SIZE, 8.0))
        off = 16 + 8 * 8
        count = struct.unpack_from("<H", data, off)[0]
        self.assertEqual(count, len(meshes))
        off += 4
        layers = []
        for _ in range(count):
            px, pz, n, _ = struct.unpack_from("<HHHH", data, off)
            off += 8
            for _ in range(n):
                tex, layer, _, verts = struct.unpack_from("<BBHI", data, off)
                off += 8 + verts * 16
                self.assertEqual(verts % 3, 0)
                self.assertIn(tex, (1, 2))
                layers.append(layer)
        self.assertEqual(off, len(data))
        self.assertIn(rm.JUNCTION_LAYER, layers)
        with self.assertRaises(ValueError):
            rm.pack(meshes, [ST], SIZE, 8.0, heights)          # the junction texture isn't on DTEX

    def test_mesh_roads_keep_decals_ribbons_dont(self):
        # 0.413: "mesh" roads are laid as decals too (the fallback the port
        # hides); "ribbons" only as meshes; all their textures reach DTEX
        chunks = decal_chunks()
        doc = {"mesh": True, "junction_texture": "plain",
               "roads": [{"texture": "asphalt", "points": [[-60, 0], [60, 0]], "span": 26}],
               "ribbons": [{"texture": "dirt", "kind": "track", "points": [[0, -60], [0, 60]], "span": 8}]}
        replace, _ = td.apply(chunks, doc)
        out = td.export({**chunks, **replace})
        for t in ("asphalt", "plain", "dirt"):
            self.assertIn(t, out["textures"])
        laid = {d["texture"] for d in out["decals"]}
        self.assertIn("asphalt", laid)
        self.assertNotIn("dirt", laid)
        self.assertEqual(len(rm.mesh_roads(doc)), 2)
        self.assertEqual(rm.hidden_textures(doc), {"asphalt"})
        # 0.418: a road family's junction pieces are hidden with it
        self.assertEqual(rm.hidden_textures({"mesh": True, "roads": [{"texture": ST}]}),
                         {ST, "sw_decal_road_t", "sw_decal_road_cross"})
        data = rm.pack(rm.build(doc, SIZE, 8.0), out["textures"], SIZE, 8.0,
                       [[0.0] * SIZE for _ in range(SIZE)], None, rm.hidden_textures(doc))
        mask = struct.unpack_from("<H", data, 10)[0]
        self.assertEqual(mask, 1 << out["textures"].index("asphalt"))
        self.assertEqual(rm.mesh_roads({"roads": doc["roads"]}), [])          # no "mesh": decals only


class UnderDeckTest(unittest.TestCase):
    """0.470: "under_decks": no road mesh or decal under a bridge's deck."""
    def doc(self, decks):
        return {"mesh": True, "roads": [{"texture": "asphalt", "points": [[-60, 0], [60, 0]], "span": 26}],
                **({"under_decks": decks} if decks else {})}

    def test_mesh_and_decals_stop_at_the_deck(self):
        deck = [0, 0, 1, 0, 20, 14]
        for decks in ([], [deck]):
            meshes = rm.build(self.doc(decks), SIZE, 8.0)
            xs = [(t[0][0] + t[1][0] + t[2][0]) / 3 for b in meshes.values() for _, _, ts in b for t in ts]
            inside = [x for x in xs if abs(x) < 19]
            self.assertEqual(bool(inside), not decks)
            replace, _ = td.apply(decal_chunks(), self.doc(decks))
            out = td.export({**decal_chunks(), **replace})
            ox = SIZE * 8 / 2
            cells = [(d["cell"][0] + 0.5) * 8 - ox for d in out["decals"] if d["texture"] == "asphalt"]
            self.assertTrue(cells)
            self.assertEqual(any(abs(x) < 19 for x in cells), not decks)

    def test_a_turned_deck(self):
        sq = rm.deck_squares({"under_decks": [[10, 5, 0, 2, 20, 5]]})[0]
        self.assertTrue(rm.in_square(sq, 10, 24))
        self.assertFalse(rm.in_square(sq, 16, 5))
        self.assertFalse(rm.in_square(sq, 10, 26))

if __name__ == "__main__":
    unittest.main()
