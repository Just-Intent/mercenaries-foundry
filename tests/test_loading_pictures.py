import tempfile
import unittest
from pathlib import Path

from mercfoundry import modbuild, png, texture
from mercfoundry.dsk import Archive
from mercfoundry.hashing import name_hash
from tests.test_dsk import build as build_dsk


class LoadingPictureTests(unittest.TestCase):
    """loading/<map>/*.png: a map's own loading pictures (0.620)."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        d = Path(tmp.name)
        self.data, self.mod, self.out = d / "data", d / "mod", d / "out"
        self.data.mkdir()
        body = texture.encode(texture.new("ls01e", 4, 4, b"\x40" * 64))
        build_dsk(self.data / "streamed.dsk", [(name_hash("ls01e"), texture.TEXTURE, body)])
        self.game = body

    def picture(self, path, size=512):
        f = self.mod / "loading" / path
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(png.encode(size, size, b"\x80\x20\x20\xff" * (size * size), 4))
        return f

    def test_added_beside_the_games(self):
        self.picture("sw/One.png")
        self.picture("sw/two.png")
        result = modbuild.build(self.mod, self.data, self.out)
        self.assertIn("loading pictures: 2 of sw's own", result.changes)
        self.assertEqual((self.out / "DATAxbox/foundry/loading.txt").read_text(), "sw load_sw_one\nsw load_sw_two\n")
        a = Archive(self.out / "streamed.dsk")
        recs = {r.key: a.read(r) for r in a.records}
        self.assertEqual(recs[name_hash("ls01e")], self.game)
        t = texture.decode(recs[name_hash("load_sw_one")])
        self.assertEqual((t.width, t.height, t.mips, t.format, len(t.body)), (512, 512, 1, texture.DXT1, 131072))
        # and gone again with the pictures
        for f in (self.mod / "loading/sw").glob("*"):
            f.unlink()
        (self.mod / "effects").mkdir()
        modbuild.build(self.mod, self.data, self.out)
        self.assertFalse((self.out / "DATAxbox/foundry/loading.txt").exists())

    def test_stages(self):
        # 0.623: <n>_after_<contract>/: in place of the others once it's done
        self.picture("sw/one.png")
        self.picture("sw/1_after_sw_allies21/one.png")
        self.picture("sw/2_after_sw_allies23/one.png")
        result = modbuild.build(self.mod, self.data, self.out)
        self.assertIn("loading pictures: 1 of sw's own, 1 in 1_after_sw_allies21, 1 in 2_after_sw_allies23", result.changes)
        self.assertEqual((self.out / "DATAxbox/foundry/loading.txt").read_text(),
                         "sw load_sw_one\nsw load_sw_1_one 1 sw_allies21\nsw load_sw_2_one 2 sw_allies23\n")
        self.assertTrue(any("no contract 'sw_allies21'" in w for w in result.warnings))
        self.picture("sw/after_sw_allies24/one.png")            # a second stage 1
        with self.assertRaisesRegex(ValueError, "both stage 1"):
            modbuild.build(self.mod, self.data, self.out)

    def test_a_wrong_folder(self):
        self.picture("sw/later/one.png")
        with self.assertRaisesRegex(ValueError, "stage's folder"):
            modbuild.build(self.mod, self.data, self.out)

    def test_mistakes(self):
        for path, size, says in (("one.png", 512, "folder named after its map"), ("nowhere/one.png", 512, "no map of that name"),
                                 ("sw/one.png", 256, "512x512"), ("sw/a-b.png", 512, "letters, digits"),
                                 ("sw/" + "x" * 40 + ".png", 512, "at most")):
            f = self.picture(path, size)
            with self.assertRaisesRegex(ValueError, says):
                modbuild.build(self.mod, self.data, self.out)
            f.unlink()


if __name__ == "__main__":
    unittest.main()
