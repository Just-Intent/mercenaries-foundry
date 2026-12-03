"""Foundry Console's name lists (0.446): written from the player's own game
data by mod sync when the plugin's folder lacks them, since a public package
can't carry the game's names."""

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from mercfoundry import sync


class ConsoleListsTests(unittest.TestCase):
    def run_lists(self, game, data):
        with mock.patch("mercfoundry.dsk.Archive", side_effect=lambda p: p.name), \
                mock.patch("mercfoundry.templates.collect", return_value=[{"name": "template_a"}]) as col, \
                mock.patch("mercfoundry.templates.to_tsv", return_value="name\ntemplate_a\n"), \
                mock.patch("mercfoundry.templates.object_names", return_value=["a", "b"]) as names:
            notes = sync.console_lists(game, data)
        return notes, col, names

    def test_written_when_missing_and_left_alone_after(self):
        with tempfile.TemporaryDirectory() as t:
            game, data = Path(t) / "game", Path(t) / "data"
            (game / "mods" / "Foundry Console").mkdir(parents=True)
            data.mkdir()
            for n in ("streamed.dsk", "locked.dsk", "assets.dsk"):
                (data / n).write_bytes(b"")
            notes, col, names = self.run_lists(game, data)
            self.assertEqual(len(notes), 2)
            self.assertEqual(col.call_args[0][0], ["locked.dsk", "assets.dsk", "streamed.dsk"])
            folder = game / "mods" / "Foundry Console"
            self.assertEqual((folder / "templates.tsv").read_text(encoding="utf-8"), "name\ntemplate_a\n")
            self.assertEqual((folder / "objectnames.txt").read_text(encoding="utf-8"), "a\nb\n")
            notes, col, names = self.run_lists(game, data)
            self.assertEqual(notes, [])
            col.assert_not_called()

    def test_nothing_without_the_plugin(self):
        with tempfile.TemporaryDirectory() as t:
            game = Path(t)
            (game / "mods").mkdir()
            notes, col, names = self.run_lists(game, game)
            self.assertEqual(notes, [])
            self.assertFalse((game / "mods" / "Foundry Console").exists())


if __name__ == "__main__":
    unittest.main()
