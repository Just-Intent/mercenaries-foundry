import tempfile
import unittest
import zipfile
from pathlib import Path

from mercfoundry import logs


class CollectTest(unittest.TestCase):
    def test_gathers_logs_from_the_mod_cache_and_skips_saves(self):
        with tempfile.TemporaryDirectory() as d:
            game = Path(d)
            (game / "foundry-sync.log").write_text("sync ok")
            (game / "mod-loader.ini").write_bytes(
                ("﻿[Mod.0]\r\nFolder=\"Mercenaries Gaza\"\r\nEnabled=1\r\n").encode("utf-16-le"))
            run = game / "mod-cache" / ("ab" * 32) / "runtime"
            (run / "preview-logs").mkdir(parents=True)
            (run / "preview-logs" / "preview-1.log").write_text("frame")
            cache = game / "mod-cache" / ("ab" * 32) / "storage" / "Cache"
            cache.mkdir(parents=True)
            (cache / "PoiDump.htm").write_text("<html>")
            (game / "saves").mkdir()
            (game / "saves" / "slot1.sav").write_text("save")
            (game / "hangsnap").mkdir()
            (game / "hangsnap" / "hangsnap-1.txt").write_text("stacks")
            path = logs.collect(game)
            self.assertEqual(path.parent, game / "Logs for Claude")
            with zipfile.ZipFile(path) as z:
                names = set(z.namelist())
                about = z.read("about.txt").decode()
            self.assertIn("foundry-sync.log", names)
            self.assertIn("mod-cache/abababababab/preview-logs/preview-1.log", names)
            self.assertIn("mod-cache/abababababab/PoiDump.htm", names)
            self.assertIn("hangsnap/hangsnap-1.txt", names)
            self.assertFalse(any("sav" in n for n in names))
            self.assertIn("mods on: Mercenaries Gaza", about)


class CaptureTourTest(unittest.TestCase):
    def test_newest_tour_is_collected(self):
        with tempfile.TemporaryDirectory() as d:
            game = Path(d)
            for name in ("tour-20261129-100000", "tour-20261130-090000"):
                (game / "captures" / name).mkdir(parents=True)
                (game / "captures" / name / "000_x1_z2_h120.bmp").write_bytes(b"BM")
                (game / "captures" / name / "tour.txt").write_text("0 000_x1_z2_h120.bmp 1 2 120")
            with zipfile.ZipFile(logs.collect(game)) as z:
                names = set(z.namelist())
            self.assertIn("captures/tour-20261130-090000/000_x1_z2_h120.bmp", names)
            self.assertIn("captures/tour-20261130-090000/tour.txt", names)
            self.assertFalse(any("tour-20261129" in n for n in names))

    def test_points_from_junctions_or_a_grid(self):
        from mercfoundry.cli import tour_points
        doc = {"roads": [{"texture": "a", "points": [[-50, 0], [50, 0]], "span": 20},
                         {"texture": "a", "points": [[0, -50], [0, 50]], "span": 20}]}
        self.assertEqual(tour_points(doc), [(0.0, 0.0)])
        self.assertEqual(len(tour_points(doc, 50)), 9)                      # -50..50 both ways
        self.assertEqual(tour_points({}, 10, (0, 0, 10, 0)), [(0, 0), (10, 0)])
