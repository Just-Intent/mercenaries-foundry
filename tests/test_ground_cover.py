import json
import os
import tempfile
import unittest
from pathlib import Path

from mercfoundry import ground_cover, modbuild, road_mesh, terrain, terrain_layers, terrain_light
from mercfoundry.hashing import name_hash
from tests.test_dsk import build as build_dsk
from tests.test_terrain import SIZE, hills, lit_colr, tern_record
from tests.test_terrain_lighting import LEVELS


class GroundCoverTests(unittest.TestCase):
    """terrain/<map>.cover.json: the ground drawn at a cover's heights (0.505)."""

    def test_parse_checks_the_vertices(self):
        self.assertEqual(ground_cover.parse({"vertices": [[3, 4, 10.5], [4, 4, 11]]}, 32),
                         {(3, 4): 10.5, (4, 4): 11.0})
        for bad in ({"points": []}, {"vertices": []}, {"vertices": [[1, 2]]}, {"vertices": [[1.5, 2, 3]]},
                    {"vertices": [[40, 2, 3]]}, {"vertices": [[1, 2, 9000]]},
                    {"vertices": [[1, 2, 3], [1, 2, 4]]}, {"vertices": [[True, 2, 3]]}):
            with self.assertRaises(ValueError, msg=bad):
                ground_cover.parse(bad, 32)

    def test_pack_and_read(self):
        heights = [[(x + z) * 0.35 for x in range(SIZE)] for z in range(SIZE)]
        cover = {(5, 6): 12.25, (6, 6): 12.5, (5, 7): 13.0}
        blob = ground_cover.pack(cover, SIZE, 8.0, heights)
        self.assertEqual(blob[:4], b"FGC1")
        self.assertEqual(len(blob), 84 + 8 * len(cover))
        # the same fingerprint as the road meshes', so the port matches the map the same way
        _, _, picks = road_mesh.fingerprint(SIZE, 8.0, heights)
        import struct
        for i, (c, r, h) in enumerate(picks):
            self.assertEqual(struct.unpack_from("<HHf", blob, 16 + 8 * i), (c, r, struct.unpack("<f", struct.pack("<f", h))[0]))
        (size, spacing, back), = ground_cover.read(blob + blob[:0])
        self.assertEqual((size, spacing, back), (SIZE, 8.0, cover))
        self.assertEqual(len(ground_cover.read(blob + blob)), 2)

    def test_build_writes_the_cover_and_lights_the_ground_as_drawn(self):
        units = hills()
        # a flat lid at 30 m over cells 8-15 x 8-15 (vertices 8-16)
        cover = {(c, r): 30.0 for c in range(8, 17) for r in range(8, 17)}
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            data = d / "data"
            (data / "TEST").mkdir(parents=True)
            (data / "levels.ini").write_text(LEVELS, encoding="latin-1")
            (data / "TEST" / "isle.ini").write_text("SunAngle\t\t140 180\n", encoding="latin-1")
            build_dsk(data / "assets.dsk", [(name_hash("isle"), name_hash("Terrain"), tern_record(units, lit_colr(units)))])
            mod = d / "mod"
            (mod / "terrain").mkdir(parents=True)
            (mod / "terrain" / "isle.cover.json").write_text(
                json.dumps({"vertices": [[c, r, h] for (c, r), h in cover.items()]}), encoding="utf-8")
            os.environ["MERCFOUNDRY_CACHE"] = str(d / "cache")
            try:
                result = modbuild.build(mod, data, d / "out")
                self.assertTrue(any("isle.cover.json" in w and "lighting" in w for w in result.warnings), result.warnings)
                self.assertTrue(any("cover: 81 vertices" in c for c in result.changes), result.changes)
                (mod / "terrain" / "isle.lighting.json").write_text(json.dumps({"shadow": 0.5}), encoding="utf-8")
                result = modbuild.build(mod, data, d / "out2")
            finally:
                del os.environ["MERCFOUNDRY_CACHE"]
            self.assertFalse([w for w in result.warnings if "cover" in w], result.warnings)
            self.assertTrue(any("lit as drawn over a cover of 81 vertices" in c for c in result.changes), result.changes)
            (size, spacing, back), = ground_cover.read((d / "out2" / "DATAxbox" / "foundry" / "cover.bin").read_bytes())
            self.assertEqual((size, back), (SIZE, cover))
            # the lid's inside is flat, so lit evenly: one colour (the hills' would vary)
            # (even base colours: the bake keeps a map's own tint, vertex by vertex)
            settings = terrain_light.lighting_settings({"shadow": 0.5}, "140 180")
            flat = terrain_layers.encode_colr([[terrain_layers.rgb_colr(160, 200, 224)] * 81] * 16)
            chunks = terrain.tern_chunks(tern_record(units, flat))
            body, _ = terrain_light.bake(chunks, settings, None, cover)
            plain, _ = terrain_light.bake(chunks, settings)
            cols, cols_plain = terrain_layers.decode_colr(body, 16), terrain_layers.decode_colr(plain, 16)

            def at(cs, x, z):
                px, pz = x // 8, z // 8
                return cs[pz * (SIZE // 8) + px][(z - pz * 8) * 9 + (x - px * 8)]
            inside = {at(cols, x, z) for x in range(9, 15) for z in range(9, 15)}
            self.assertEqual(len(inside), 1, inside)
            self.assertGreater(len({at(cols_plain, x, z) for x in range(9, 15) for z in range(9, 15)}), 1)


if __name__ == "__main__":
    unittest.main()
