"""Crash risks: the build's warnings about what has crashed or frozen the
game, kept with the built mod and asked about before a modded launch."""
import argparse
import json
import tempfile
import unittest
import unittest.mock
from pathlib import Path

from mercfoundry import cli, modbuild, sync


def _game(tmp):
    game = Path(tmp)
    modbuild.new_project(game / "mods" / "A Mod", "A Mod")
    sync.write_loader(game, [sync.Mod("A Mod", True)])
    data = game / "game_files" / "DATAxbox"
    data.mkdir(parents=True)
    return game, data


def _fake_build(risks):
    def build(sources, data_dir, out, **kw):
        out.mkdir(parents=True, exist_ok=True)
        (out / "foundry-mod.json").write_text(json.dumps({"archives": [], "files": []}), encoding="utf-8")
        r = modbuild.Result()
        for text in risks:
            modbuild._risk(r, text)
        r.warnings.append("an ordinary warning")
        return r
    return build


def _args(game, ask=True):
    return argparse.Namespace(game=str(game), data=str(Path(game) / "game_files" / "DATAxbox"), force=False, enable=True, install_hook=False, ask=ask)


class RiskTests(unittest.TestCase):
    def setUp(self):
        p = unittest.mock.patch("mercfoundry.funcprofile.write_handoff", lambda g: "ok")
        p.start()
        self.addCleanup(p.stop)
        # the archives' check: nothing written here
        v = unittest.mock.patch("mercfoundry.verify.verify_archive")
        v.start()
        self.addCleanup(v.stop)

    def test_risk_is_also_a_warning(self):
        r = modbuild.Result()
        modbuild._risk(r, "big model")
        self.assertEqual(r.warnings, ["big model"])
        self.assertEqual(r.risks, ["big model"])

    def test_sync_keeps_risks_while_up_to_date(self):
        with tempfile.TemporaryDirectory() as tmp:
            game, data = _game(tmp)
            with unittest.mock.patch.object(modbuild, "build", _fake_build(["model x is 158 KB"])):
                first = sync.sync(game, data)
                second = sync.sync(game, data)
            self.assertTrue(first.built)
            self.assertEqual(first.risks, ["model x is 158 KB"])
            self.assertTrue(second.up_to_date)
            self.assertEqual(second.risks, ["model x is 158 KB"])
            self.assertFalse(second.risks_accepted)

    def test_launch_asks_once_a_build(self):
        with tempfile.TemporaryDirectory() as tmp:
            game, data = _game(tmp)
            asked = []
            with unittest.mock.patch.object(modbuild, "build", _fake_build(["texture y is 700 KB"])), \
                    unittest.mock.patch.object(sync, "ask_to_launch", lambda r: asked.append(r) or True), \
                    unittest.mock.patch("sys.stdout"):
                cli.cmd_mod_sync(_args(game))
                cli.cmd_mod_sync(_args(game))        # up to date and accepted: not asked again
            self.assertEqual(asked, [["texture y is 700 KB"]])
            meta = json.loads((game / "mods" / sync.OUTPUT / "foundry-mod.json").read_text(encoding="utf-8"))
            self.assertTrue(meta["risks_accepted"])

    def test_declining_cancels_the_launch(self):
        with tempfile.TemporaryDirectory() as tmp:
            game, data = _game(tmp)
            with unittest.mock.patch.object(modbuild, "build", _fake_build(["paths"])), \
                    unittest.mock.patch.object(sync, "ask_to_launch", lambda r: False), \
                    unittest.mock.patch("sys.stdout"):
                with self.assertRaises(SystemExit) as cm:
                    cli.cmd_mod_sync(_args(game))
            self.assertEqual(cm.exception.code, 2)

    def test_no_risks_or_no_ask_never_asks(self):
        with tempfile.TemporaryDirectory() as tmp:
            game, data = _game(tmp)
            boom = unittest.mock.Mock(side_effect=AssertionError("asked"))
            with unittest.mock.patch.object(sync, "ask_to_launch", boom), unittest.mock.patch("sys.stdout"):
                with unittest.mock.patch.object(modbuild, "build", _fake_build([])):
                    cli.cmd_mod_sync(_args(game))
                with unittest.mock.patch.object(modbuild, "build", _fake_build(["risk"])):
                    sync.sync(game, data, force=True)
                    cli.cmd_mod_sync(_args(game, ask=False))
            boom.assert_not_called()

    def test_hook_passes_ask_and_old_hooks_are_found(self):
        with tempfile.TemporaryDirectory() as tmp:
            game = Path(tmp)
            self.assertFalse(sync.hook_is_old(game))
            path = sync.install_hook(game)
            self.assertIn("--enable --ask", path.read_text(encoding="ascii"))
            self.assertFalse(sync.hook_is_old(game))
            path.write_text(path.read_text(encoding="ascii").replace(" --ask", ""), encoding="ascii")
            self.assertTrue(sync.hook_is_old(game))
            (game / sync.HOOK).write_text("@echo off\r\nmy own hook mod sync\r\n", encoding="ascii")
            self.assertFalse(sync.hook_is_old(game))   # not ours: left alone

    def test_message_shortens_and_counts(self):
        text = sync.risk_message(["a" * 400] + [f"r{i}" for i in range(6)])
        self.assertIn("7 thing(s)", text)
        self.assertIn("...and 2 more.", text)
        self.assertIn("a" * 257 + "...", text)
        self.assertNotIn("a" * 300, text)
        self.assertIn("Launch anyway?", text)


class SkeletonFitTests(unittest.TestCase):
    def test_exact_and_end_joints_fit(self):
        civ = ("root", "pelvis", "spine", "hp_weapons")
        self.assertTrue(modbuild._skeleton_fits(civ, {civ}))
        self.assertTrue(modbuild._skeleton_fits(civ + ("k_glass",), {civ}))

    def test_fewer_or_reordered_joints_dont_fit(self):
        civ = ("root", "pelvis", "spine", "hp_weapons")
        self.assertFalse(modbuild._skeleton_fits(civ[:3], {civ}))
        self.assertFalse(modbuild._skeleton_fits(("root", "spine", "pelvis", "hp_weapons"), {civ}))
        self.assertFalse(modbuild._skeleton_fits(("k_glass",) + civ, {civ}))

    def test_vehicle_class_tables_arent_bound_to_one_skeleton(self):
        # 0.613: retail's large_class drives cargo trucks whose joints are in
        # other orders; a character table stays bound whatever retail does
        allies = ("alliescargotruck", "fx_damagesmoke1", "door_rf")
        nk = ("cargotruck", "hp_cargomax", "door_rf")
        self.assertTrue(modbuild._vehicle_class_table({"allies_veh_cargotruck", "nk_veh_cargotruck"}, {allies, nk}))
        self.assertFalse(modbuild._vehicle_class_table({"allies_veh_cargotruck"}, {allies}))
        self.assertFalse(modbuild._vehicle_class_table({"nk_hum_clubncard", "nk_hum_clubqueencard"},
                                                       {("root", "a", "b"), ("root", "b", "a")}))
        self.assertFalse(modbuild._vehicle_class_table(set(), set()))


if __name__ == "__main__":
    unittest.main()
