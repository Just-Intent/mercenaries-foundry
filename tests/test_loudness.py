"""0.540: loudness of voice lines and their levelling to retail radio."""
import array
import math
import statistics
import unittest
from pathlib import Path

from mercfoundry import loudness, sounds

GAME = Path(__file__).resolve().parents[1] / ("external/Mercenaries-Recompiled/build/mercenaries/bin/Release/"
                                              "game_files/mercenaries-retail/DATAxbox")


def sine(freq, amp, rate=22050, seconds=3.0):
    return array.array("d", (amp * math.sin(2 * math.pi * freq * i / rate) for i in range(int(rate * seconds))))


class LoudnessTest(unittest.TestCase):
    def test_bs1770_reference(self):
        # BS.1770: a full-scale 1 kHz sine reads -3.01 LUFS, at any sample rate
        for rate in (22050, 44100, 48000):
            self.assertAlmostEqual(loudness.lufs(sine(997, 1.0, rate), rate), -3.01, delta=0.1)
        self.assertAlmostEqual(loudness.lufs(sine(997, 0.1), 22050), -23.01, delta=0.1)
        self.assertIsNone(loudness.lufs(array.array("d", [0.0] * 22050), 22050))
        self.assertIsNone(loudness.lufs(sine(997, 1.0, seconds=0.2), 22050))

    def test_radio_filter_cuts_the_low_end(self):
        low = loudness.lufs(loudness.radio_filter(sine(100, 0.5), 22050), 22050)
        mid = loudness.lufs(loudness.radio_filter(sine(1000, 0.5), 22050), 22050)
        self.assertLess(low, loudness.lufs(sine(100, 0.5), 22050) - 20)
        self.assertAlmostEqual(mid, loudness.lufs(sine(1000, 0.5), 22050), delta=1.0)

    def test_level(self):
        # a loud take: the cue cuts it; a quiet one: raised in the wave, up to the peak ceiling
        cue, gain, have = loudness.level(sine(997, 0.5), 22050, target=-18.8)
        self.assertAlmostEqual(have, -9.03, delta=0.1)
        self.assertAlmostEqual(cue, -18.8 + 9.03, delta=0.2)
        self.assertEqual(gain, 0.0)
        cue, gain, have = loudness.level(sine(997, 0.01), 22050, target=-18.8)
        self.assertEqual(cue, 0.0)
        self.assertAlmostEqual(gain, -18.8 - have, delta=0.01)
        cue, gain, _ = loudness.level(sine(997, 0.5), 22050, target=0.0)
        self.assertAlmostEqual(gain, -1.0 + 6.02, delta=0.05)          # stopped at a -1 dBFS peak

    def test_volume_byte(self):
        # retail's pairs: 6 -1 dB, 18 -3, 31 -5, 43 -7, 62 -10, 93 -15
        for b, db in ((6, -1), (18, -3), (31, -5), (43, -7), (62, -10), (93, -15), (0, 0)):
            self.assertLessEqual(abs(sounds.volume_byte(db) - b), 1, db)
        self.assertEqual(sounds.volume_byte(5), 0)
        self.assertAlmostEqual(sounds.byte_db(18), -2.9, delta=0.05)

    def test_takes_levelled_together(self):
        """A cue's takes: the cue cuts what the loudest-needing one allows, each wave the rest."""
        loud = loudness.wav(loudness.to_pcm(sine(997, 0.5)), 22050)
        quiet = loudness.wav(loudness.to_pcm(sine(997, 0.05)), 22050)
        byte, waves, info = sounds._level_takes({0: (loud, "a"), 1: (quiet, "b")}, {})
        self.assertEqual(byte, 0)                                       # the quiet one needs a raise: no cut
        from mercfoundry import xwb
        for i in (0, 1):
            ch, rate, pcm = xwb.read_wav(waves[i][0])
            self.assertAlmostEqual(loudness.lufs(loudness.samples(pcm, ch), rate), loudness.MOD_VOICE_LUFS, delta=0.2)
        byte, waves, info = sounds._level_takes({0: (loud, "a")}, {})
        self.assertAlmostEqual(sounds.byte_db(byte), loudness.MOD_VOICE_LUFS + 9.03, delta=0.2)
        # 0.577: a mod's own target ("lufs")
        byte, waves, info = sounds._level_takes({0: (loud, "a")}, {"lufs": -20.0})
        self.assertAlmostEqual(sounds.byte_db(byte), -20.0 + 9.03, delta=0.2)
        self.assertEqual(info["target"], -20.0)
        self.assertEqual(waves[0][0], loud)                             # cut by the cue alone: the take as recorded
        byte, waves, info = sounds._level_takes({0: (loud, "a")}, {"level": False, "radio_filter": True})
        self.assertIsNone(byte)
        self.assertTrue(info["radio"])

    @unittest.skipUnless((GAME / "assets.dsk").exists(), "needs the game's files")
    def test_retail_radio_level(self):
        """RADIO_LUFS: Fiona's lines as the game plays them (wave + cue volume)."""
        import re
        from mercfoundry import ucfb, xsb, xwb
        from mercfoundry.modbuild._base import _Data
        lib, d = xsb.Library(GAME), _Data(GAME)
        vol = {}
        for a, r in d.records(sounds.REGISTRY, ("assets.dsk",)):
            roots, _ = ucfb.split(d.current(a, r))
            for t, b in ucfb.split(roots[0][1])[0]:
                if t in (b"xsl_", b"xsh_"):
                    m = re.search(rb"volume\0(-?\d+)\0", b)
                    vol[sounds._entry_name(b).lower()] = int(m.group(1)) / 100 if m else 0.0
        sb, played = lib.sound_bank("fio"), []
        for c in sb.cues[::40]:
            for wb, i in sb.cue_waves(c)[:1]:
                ch, rate, pcm = xwb.read_wav(sounds.decoded(lib, wb, i))
                v = loudness.lufs(loudness.samples(pcm, ch), rate)
                if v is not None:
                    played.append(v + vol.get(f"fio.{c.name}".lower(), 0.0))
        self.assertGreater(len(played), 20)
        self.assertAlmostEqual(statistics.median(played), loudness.RADIO_LUFS, delta=1.0)


if __name__ == "__main__":
    unittest.main()
