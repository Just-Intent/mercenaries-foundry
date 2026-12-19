import json
import tempfile
import unittest
from pathlib import Path

from mercfoundry import configs, modbuild

XBOX = ("; top\nmipbias -0.88\n\n[Humans]\n"
        "AnimUpdateLow\t\t-1\t\t30\t0\nAnimUpdateLow\t\t10\t\t2\t0\n\n"
        "AnimUpdateMedium\t-1\t\t30\t0\nAnimUpdateMedium\t10\t\t2\t0\nAnimUpdateLow\t\t15\t\t4\t0\n"
        "AnimUpdateMedium\t60\t\t6\t0\n\n[FrontEndCanvas]\nPressStartNudgeX\t-2\n")
RETAIL = Path("external/Mercenaries-Recompiled/build/mercenaries/bin/Release/game_files/mercenaries-retail/xbox.ini")


class ConfigTests(unittest.TestCase):
    def test_set_lines_in_sections(self):
        out, changes = configs.apply(XBOX, {
            "": {"mipbias": "-0.5"},
            "Humans": {"AnimUpdateMedium": ["-1 30 0", "10 2 0", "15 4 0", "60 6 0"],
                       "AnimUpdateLow": ["-1 30 0", "10 2 0"]},
            "frontendcanvas": {"PressStartNudgeX": "0"}})
        self.assertIn("mipbias\t\t-0.5", out)
        humans = out.split("[Humans]")[1].split("[FrontEndCanvas]")[0]
        self.assertEqual([l.split()[0] for l in humans.splitlines() if l.strip()].count("AnimUpdateLow"), 2)
        self.assertIn("AnimUpdateMedium\t\t15 4 0", humans)
        self.assertIn("PressStartNudgeX\t\t0", out)
        self.assertEqual(changes[0], "mipbias")
        for bad in ({"Nope": {"x": "1"}},
                    {"Humans": {"AnimUpdateHigh": ["10 0 0"]}},                 # every 0 vblanks
                    {"Humans": {"AnimUpdateHigh": ["50 1 0", "30 2 0"]}},       # not ascending
                    {"Humans": {"AnimUpdateHigh": [f"{d} 1 0" for d in (1, 2, 3, 4, 5)]}},
                    {"Humans": {"AnimUpdateHigh": ["far 1 0"]}},
                    {"Humans": {"AnimUpdateHigh": ["10 1 2"]}}):
            with self.assertRaises(ValueError):
                configs.apply(XBOX, bad)

    @unittest.skipUnless(RETAIL.exists(), "needs the retail game files")
    def test_retail_medium_typo_fixed(self):
        text = RETAIL.read_bytes().decode("latin-1")
        fixed, _ = configs.apply(text, {"Humans": {
            "AnimUpdateLow": ["-1 30 0", "10 2 0", "15 4 0", "60 6 0", "1000 30 0"],
            "AnimUpdateMedium": ["-1 30 0", "10 2 0", "15 4 0", "60 6 0", "1000 15 0"]}})
        humans = fixed.split("[Humans]")[1].split("[FrontEndCanvas]")[0]
        rows = [l.split() for l in humans.splitlines() if l.strip().startswith("AnimUpdate")]
        self.assertEqual(sum(r[0] == "AnimUpdateMedium" for r in rows), 5)
        self.assertEqual(sum(r[0] == "AnimUpdateLow" for r in rows), 5)
        self.assertEqual(fixed.count("\r\n") > 0, text.count("\r\n") > 0)

    def test_build_writes_the_file_beside_dataxbox(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            (d / "game" / "DATAxbox").mkdir(parents=True)
            (d / "game" / "xbox.ini").write_text(XBOX, encoding="latin-1")
            mod = d / "mod"
            (mod / "config").mkdir(parents=True)
            (mod / "config" / "xbox.ini.json").write_text(json.dumps({"": {"mipbias": "-0.5"}}), encoding="utf-8")
            data = modbuild._Data(d / "game" / "DATAxbox")
            result = modbuild.Result()
            modbuild._apply_configs(data, mod, result)
            self.assertIn("mipbias\t\t-0.5", data.files["xbox.ini"].decode("latin-1"))
            self.assertEqual(result.changes, ["config xbox.ini: mipbias"])
            (mod / "config" / "options.ini.json").write_text("{}", encoding="utf-8")
            with self.assertRaises(ValueError):
                modbuild._apply_configs(data, mod, modbuild.Result())

    VEHICLES = "[ALL]\r\n\r\nKeepVehicle allies_veh_apache\r\nKeepVehicle civ_veh_daewoo\r\n\r\n"

    def test_keep_vehicles_adds_lines(self):
        out, new = configs.keep_vehicles(self.VEHICLES, ["mymod_heli", "Allies_Veh_Apache", "mymod_heli"])
        self.assertEqual(new, ["mymod_heli"])
        self.assertEqual(configs.kept_vehicles(out), ["allies_veh_apache", "civ_veh_daewoo", "mymod_heli"])
        self.assertEqual(out.count("\n"), out.count("\r\n"))
        self.assertEqual(configs.keep_vehicles(out, ["mymod_heli"]), (out, []))
        with self.assertRaises(ValueError):
            configs.keep_vehicles("[Other]\nx 1\n", ["mymod_heli"])

    def test_vehicles_ini_holds_what_the_reader_does(self):
        # [ALL], each line and an end mark: 1,024 entries in all
        fits, _ = configs.keep_vehicles("[ALL]\n; a comment\n", [f"m{i}" for i in range(1022)])
        self.assertEqual(configs.ini_entries(fits), 1024)
        configs.check_vehicles(fits)
        over, _ = configs.keep_vehicles(fits, ["one_more"])
        with self.assertRaisesRegex(ValueError, "1 too many"):
            configs.check_vehicles(over)

    def _locked(self, d, names, files=None):
        from unittest import mock
        from mercfoundry import dsk, model
        from mercfoundry.hashing import name_hash
        from mercfoundry.modbuild import objects
        (d / "game" / "DATAxbox").mkdir(parents=True, exist_ok=True)
        (d / "game" / "DATAxbox" / "locked.dsk").write_bytes(bytes(dsk.HEADER.size))
        data = modbuild._Data(d / "game" / "DATAxbox")
        data.files.update(files or {})
        data.locked_models = {name_hash(n): n for n in names}
        data.add["streamed.dsk"] = [(name_hash(n), k, n.encode()) for n in names for k in (model.MODEL, model.SEGMENTS)]
        result = modbuild.Result()
        with mock.patch.object(model, "has_collision", lambda body: b"bare" not in body):
            objects._write_locked(data, result)
        return data, result

    def test_locked_models_are_kept(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            with self.assertRaisesRegex(ValueError, "no vehicles.ini"):
                self._locked(d, ["mymod_heli"])
            (d / "game" / "vehicles.ini").write_bytes(self.VEHICLES.encode())
            data, result = self._locked(d, ["mymod_heli", "mymod_bare"])
            kept = configs.kept_vehicles(data.files["vehicles.ini"].decode())
            self.assertEqual(kept, ["allies_veh_apache", "civ_veh_daewoo", "mymod_bare", "mymod_heli"])
            self.assertEqual(len(data.add["locked.dsk"]), 4)
            self.assertIn("no collision of their own", " ".join(result.changes))
            # beside a mod's own config/vehicles.ini.json lines
            data, _ = self._locked(d, ["mymod_heli"], {"vehicles.ini": b"[ALL]\nKeepVehicle other_mod\n"})
            self.assertEqual(configs.kept_vehicles(data.files["vehicles.ini"].decode()), ["other_mod", "mymod_heli"])
            # nothing locked: the game's file stays the game's
            data, _ = self._locked(d, [])
            self.assertEqual(data.files, {})
            # too many, however they came
            many = "[ALL]\n" + "KeepVehicle x\n" * 1023
            with self.assertRaisesRegex(ValueError, "room for 1024"):
                self._locked(d, [], {"vehicles.ini": many.encode()})

    def test_kept_collision_crowding_is_warned(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            _, result = self._locked(d, [f"m{i}" for i in range(701)], {"vehicles.ini": b"[ALL]\n"})
            self.assertIn("leaving 323 of the game's 1024", " ".join(result.warnings))


if __name__ == "__main__":
    unittest.main()
