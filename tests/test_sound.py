import math
import struct
import tempfile
import unittest
from pathlib import Path

from mercfoundry import dsk, modbuild, sounds, ucfb, xsb, xwb
from mercfoundry.hashing import name_hash
from tests.test_dsk import build


def tone(n, freq=440.0, rate=22050, amp=9000):
    return struct.pack(f"<{n}h", *[int(amp * math.sin(2 * math.pi * freq * i / rate)) for i in range(n)])


def make_xwb(name, waves, alignment=4, streaming=False, names=None):
    """waves: [(format, data)]."""
    count = len(waves)
    bank_data = struct.pack("<II16sIII", (1 if streaming else 0) | (0x10000 if names else 0), count,
                            name.encode(), 24, 64, alignment) + b"\0" * 4
    meta_at = 40 + len(bank_data)
    names_blob = b"".join(n.encode().ljust(64, b"\0") for n in names) if names else b""
    names_at = meta_at + 24 * count
    wave_at = names_at + len(names_blob)
    wave_at += -wave_at % alignment
    body, entries = bytearray(), bytearray()
    for fmt, data in waves:
        body += b"\0" * (-len(body) % alignment)
        entries += struct.pack("<6I", 0x10000, fmt, len(body), len(data), 0, 0)
        body += data
    body += b"\0" * (-len(body) % alignment)
    head = b"WBND" + struct.pack("<I", 3)
    head += struct.pack("<8I", 40, len(bank_data), meta_at, 24 * count,
                        names_at if names else 0, len(names_blob), wave_at, len(body))
    out = bytearray(head + bank_data + entries + names_blob)
    out += b"\0" * (wave_at - len(out))
    return bytes(out + body)


def adpcm_format(channels=1, rate=22050):
    return xwb.XBOX_ADPCM | channels << 2 | rate << 5 | 1 << 31


def make_xsb(wave_banks, cues, sounds_):
    """cues: [(name, sound)]; sounds_: [("simple", wave, bank) | ("variation", [(wave, bank)])
    | ("tracks", [[events]])] with events (type, body bytes)."""
    ncue, nsound = len(cues), len(sounds_)
    names_at = 0x38 + 20 * ncue + 20 * nsound
    extra_at = names_at + 16 * len(wave_banks)
    extra = bytearray()
    records = []
    for s in sounds_:
        if s[0] == "simple":
            records.append(struct.pack("<IHHBBBB8x", s[1] | s[2] << 16, 0, 0, 1, 0, 1, xsb.SIMPLE))
        elif s[0] == "variation":
            at = extra_at + len(extra)
            n = len(s[1])
            extra += struct.pack("<HH", n, 2 * n)
            for i, (w, b) in enumerate(s[1]):
                extra += struct.pack("<4H", w, b, i * 10000 // n, (i + 1) * 10000 // n)
            records.append(struct.pack("<IHHBBBB8x", at, 0, 0, 1, 0, 1, xsb.VARIATION))
        else:
            tracks = s[1]
            table_at = extra_at + len(extra)
            extra += b"\0" * (4 * len(tracks))
            for t, events in enumerate(tracks):
                ev_at = extra_at + len(extra)
                for kind, body in events:
                    extra += bytes([kind]) + b"\0\0\0" + body
                struct.pack_into("<I", extra, table_at - extra_at + 4 * t, len(events) | ev_at << 8)
            records.append(struct.pack("<IHHBBBB8x", table_at, 0, 0, len(tracks), 0, 1, 0))
    name_blob = bytearray()
    cue_names_at = extra_at + len(extra)
    cue_recs = bytearray()
    for i, (name, sound) in enumerate(cues):
        cue_recs += struct.pack("<HHIIII", 0, sound, cue_names_at + len(name_blob), 0xFFFFFFFF, 0, 0x07FFFFFF)
        name_blob += name.encode() + b"\0"
    end = cue_names_at + len(name_blob)
    head = b"SDBK" + struct.pack("<HH", 11, 0) + struct.pack("<4I", names_at, extra_at, extra_at, end)
    head += struct.pack("<6H", 0, 0x10, nsound, ncue, 0, len(wave_banks))
    head += b"\0" * (0x38 - len(head))
    banks = b"".join(b.encode().ljust(16, b"\0") for b in wave_banks)
    return bytes(head + cue_recs + b"".join(records) + banks + extra + name_blob)


def registry_record(bank, cue, wave, tag=b"xsl_"):
    """An assets.dsk sound registry record with one simple cue, as the game
    lists them (tag xsh_: a 3D one)."""
    c = ucfb.pack_chunk
    full = f"{bank}.{cue}".encode()
    xcl = (c(b"INFO", b"name\0" + full + b"\0num_components\x001\0") + c(b"FLOT", b"positional\x000\0") +
           c(b"STRG", b"bank\0" + bank.encode() + b"\0") +
           c(b"SSET", c(b"INFO", b"name\0sound_set\0num_elements\x001\0") + c(b"SNDS", c(b"REC_", b"name\0" + full + b"\0"))))
    play = c(b"INFO", b"num_elements\x001\0") + c(b"WAVE", c(b"REC_", b"name\0%s.%s\0bank\0%s\0wave_entry_index\x000\0" % (
        bank.encode(), wave.encode(), bank.encode())))
    positional = b"1" if tag == b"xsh_" else b"0"
    xsl = (c(b"INFO", b"name\0" + full + b"\0num_components\x001\0") +
           c(b"FLOT", b"positional\0" + positional + b"\0volume\x00-300\0") +
           c(b"STRG", b"bank\0" + bank.encode() + b"\0category\0voiceover\0") +
           c(b"TSET", c(b"INFO", b"name\0track_set\0num_elements\x001\0") + c(b"TRKS", c(b"REC_", c(b"PLAY", play)))))
    return c(b"ucfb", c(b"xcl_", xcl) + c(tag, xsl))


class AdpcmTest(unittest.TestCase):
    def test_round_trip_mono_and_stereo(self):
        n = 2000
        mono = tone(n)
        dec = xwb.decode_adpcm(xwb.encode_adpcm(mono, 1), 1)
        a, b = struct.unpack(f"<{n}h", mono), struct.unpack(f"<{n}h", dec[:2 * n])
        self.assertLess(math.sqrt(sum((x - y) ** 2 for x, y in zip(a, b)) / n), 300)
        stereo = b"".join(struct.pack("<hh", v, -v // 2) for v in a)
        dec = xwb.decode_adpcm(xwb.encode_adpcm(stereo, 2), 2)
        c = struct.unpack(f"<{len(dec) // 2}h", dec)
        rms = lambda d: math.sqrt(sum(v * v for v in d) / n)
        self.assertLess(rms([a[i] - c[2 * i] for i in range(n)]), 300)
        self.assertLess(rms([-a[i] // 2 - c[2 * i + 1] for i in range(n)]), 300)

    def test_blocks(self):
        self.assertEqual(len(xwb.encode_adpcm(tone(64), 1)), 36)
        self.assertEqual(len(xwb.encode_adpcm(tone(65), 1)), 72)
        self.assertEqual(len(xwb.encode_adpcm(tone(64) * 2, 2)), 72)   # 64 stereo frames: 36 bytes a channel

    def test_convert(self):
        pcm = tone(1000, rate=44100)
        out = xwb.convert(b"".join(pcm[i:i + 2] * 2 for i in range(0, len(pcm), 2)), 2, 44100, 1, 22050)
        self.assertEqual(len(out), 1000)        # 500 mono frames


class WaveBankTest(unittest.TestCase):
    def setUp(self):
        self.waves = [(adpcm_format(), xwb.encode_adpcm(tone(640), 1)),
                      (adpcm_format(), xwb.encode_adpcm(tone(320, 220), 1))]
        self.data = make_xwb("fx", self.waves, names=["beep", "boop"])

    def test_parse(self):
        b = xwb.parse(self.data)
        self.assertEqual((b.name, len(b.entries)), ("fx", 2))
        self.assertEqual([e.name for e in b.entries], ["beep", "boop"])
        e = b.entries[0]
        self.assertEqual((e.codec, e.channels, e.rate), (xwb.XBOX_ADPCM, 1, 22050))
        self.assertEqual(len(xwb.to_pcm16(b, e)), 640 * 2)

    def test_rebuild_same(self):
        self.assertEqual(xwb.rebuild(xwb.parse(self.data), {}), self.data)
        streamed = make_xwb("st", self.waves, alignment=2048, streaming=True)
        self.assertEqual(xwb.rebuild(xwb.parse(streamed), {}), streamed)

    def test_rebuild_add(self):
        b = xwb.parse(self.data)
        extra = xwb.encode_adpcm(tone(200, 990), 1)
        out = xwb.parse(xwb.rebuild(b, {}, [(adpcm_format(), extra, "bip")]))
        self.assertEqual([e.name for e in out.entries], ["beep", "boop", "bip"])
        self.assertEqual(out.wave(out.entries[2]), extra)
        self.assertEqual(out.wave(out.entries[0]), b.wave(b.entries[0]))
        st = xwb.parse(make_xwb("st", self.waves, alignment=2048, streaming=True))
        out = xwb.parse(xwb.rebuild(st, {}, [(adpcm_format(), extra, "bip")]))
        self.assertEqual(len(out.entries), 3)
        self.assertEqual(out.regions[3][0] % 2048, 0)
        self.assertTrue(all(e.offset % 2048 == 0 for e in out.entries))
        self.assertEqual(out.wave(out.entries[2]), extra)

    def test_rebuild_replace(self):
        b = xwb.parse(make_xwb("st", self.waves, alignment=2048, streaming=True))
        new = xwb.encode_like(b.entries[0], xwb.wav(tone(5000, 330), 1, 22050))
        out = xwb.parse(xwb.rebuild(b, {0: new}))
        self.assertEqual(out.wave(out.entries[0]), new)
        self.assertEqual(out.wave(out.entries[1]), b.wave(b.entries[1]))
        self.assertTrue(all(e.offset % 2048 == 0 for e in out.entries))


class SoundBankTest(unittest.TestCase):
    def test_parse(self):
        play = struct.pack("<IHH", 4, 1, 0)
        data = make_xsb(["fx"], [("one", 0), ("pick", 1), ("seq", 2), ("quiet", 0xFFFF)], [
            ("simple", 0, 0),
            ("variation", [(0, 0), (1, 0)]),
            ("tracks", [[(4, b"\0" * 12), (0, play), (3, b"\0" * 4)],
                        [(16, struct.pack("<I", 8) + b"\0" * 8), (1, struct.pack("<IHH", 4, 0, 0) + b"\0" * 12)]]),
        ])
        sb = xsb.parse(data)
        self.assertEqual(sb.wave_banks, ["fx"])
        self.assertEqual([c.name for c in sb.cues], ["one", "pick", "seq", "quiet"])
        self.assertEqual(sb.cue_waves(sb.cue("ONE")), [("fx", 0)])
        self.assertEqual(sb.cue_waves(sb.cue("pick")), [("fx", 0), ("fx", 1)])
        self.assertEqual(sb.cue_waves(sb.cue("seq")), [("fx", 1), ("fx", 0)])
        self.assertEqual(sb.cue_waves(sb.cue("quiet")), [])
        self.assertEqual(sb.problems, [])

    def test_a_copy_of_a_random_pick(self):
        # 0.456: the voice banks' lines pick one of several waves at random;
        # a copy gets its own table, the same weights, its own waves where given
        data = make_xsb(["vo"], [("pick", 0), ("one", 1)], [
            ("variation", [(5, 0), (6, 0), (7, 0)]), ("simple", 9, 0)])
        out = xsb.add_cues(data, [("gzpick", {(5, 0): 20, (7, 0): 21}, 0, 0)])
        sb = xsb.parse(out)
        self.assertEqual(sb.problems, [])
        self.assertEqual(sb.cue_waves(sb.cue("gzpick")), [("vo", 20), ("vo", 6), ("vo", 21)])
        self.assertEqual(sb.cue_waves(sb.cue("pick")), [("vo", 5), ("vo", 6), ("vo", 7)])
        self.assertEqual(sb.cue_waves(sb.cue("one")), [("vo", 9)])
        old = xsb.parse(data)
        weights = lambda b, s: [struct.unpack_from("<4H", b, struct.unpack_from("<I", b, 0x38 + 20 * len(xsb.parse(b).cues) + 20 * s)[0] + 4 + 8 * i)[2:]
                                for i in range(3)]
        self.assertEqual(weights(out, 2), weights(data, 0))
        self.assertEqual(len(old.cues), 2)

    def test_registry(self):
        waves, sounds_ = xsb.read_registry("[ResidentWaveBanks]\nbank fx\tdataxbox/sound/sfx/fx.xwb\n"
                                           "[SoundBanks]\nbank fx\tdataxbox/sound/sfx/fx.xsb\n")
        self.assertEqual(waves, {"fx": "sound/sfx/fx.xwb"})
        self.assertEqual(sounds_, {"fx": "sound/sfx/fx.xsb"})


GAME_AMBIENT = Path(__file__).resolve().parent.parent / "game_files" / "DATAxbox" / "SOUND" / "ambient" / "ambient.xsb"


class TracksCueTest(unittest.TestCase):
    @unittest.skipUnless(GAME_AMBIENT.exists(), "needs the game's ambient.xsb")
    def test_new_cue_copies_a_looped_track(self):
        # ambient's cues are all tracks (a streamed wave looped by its play
        # event): a new one copies a template's tracks, playing its own wave
        data = GAME_AMBIENT.read_bytes()
        bank = xsb.parse(data)
        template = bank.cue("city_dense_dist_war")
        out = xsb.add_cues(data, [("mymod_city", 80, 0, template.sound), ("mymod_market", 81, 0, template.sound)])
        new = xsb.parse(out)
        self.assertEqual(new.problems, [])
        self.assertEqual(xsb.crc(out), struct.unpack_from("<H", out, 6)[0])
        for name, wave in (("mymod_city", 80), ("mymod_market", 81)):
            s = new.sounds[new.cue(name).sound]
            self.assertEqual((s.kind, s.waves), ("tracks", [("ambient", wave)]))
        for c in bank.cues:                  # the game's own are unchanged
            self.assertEqual(new.sounds[new.cue(c.name).sound].waves, bank.sounds[c.sound].waves)


class RuntimeControlTest(unittest.TestCase):
    """Banks with runtime controls (the helicopter banks' rotor_speed, stick
    and damage): they stay last and find their curves after a cue is added
    (0.306: a mod's vh_lbird lost them and entering a helicopter crashed)."""

    def bank_with_controls(self):
        base = bytearray(make_xsb(["fx"], [("engine", 0), ("one", 1)],
                                  [("tracks", [[(0, struct.pack("<IHH", 0, 0, 0)), (3, b"\0" * 4)]]),
                                   ("simple", 1, 0)]))
        at = len(base)
        curves = [("rotor_speed", 3), ("stick", 2)]
        table, blob = bytearray(), bytearray()
        off = at + 24 * len(curves)
        for i, (name, points) in enumerate(curves):
            table += struct.pack("<II", points << 24 | 5, off + len(blob)) + name.encode().ljust(16, b"\0")
            blob += bytes((i * 31 + k) % 251 for k in range(24 * points))
        data = base + table + blob
        struct.pack_into("<I", data, 0x14, at)
        struct.pack_into("<H", data, 0x20, len(curves))
        return bytes(data)

    def test_controls_survive_new_cues(self):
        data = self.bank_with_controls()
        before = xsb.controls(data)
        self.assertEqual([n for n, _ in before], ["rotor_speed", "stick"])
        bank = xsb.parse(data)
        out = xsb.add_cues(data, [("heli", {(0, 0): 2}, 0, bank.cue("engine").sound), ("beep", 1, 0, 1)])
        self.assertEqual(xsb.controls(out), before)       # same curves, still last, still found
        new = xsb.parse(out)
        self.assertEqual(new.problems, [])
        self.assertEqual(new.sounds[new.cue("heli").sound].waves, [("fx", 2)])
        self.assertEqual(new.sounds[new.cue("engine").sound].waves, [("fx", 0)])
        self.assertEqual(xsb.crc(out), struct.unpack_from("<H", out, 6)[0])

    def test_a_bank_without_controls_still_ends_at_0x14(self):
        data = make_xsb(["fx"], [("one", 0)], [("simple", 0, 0)])
        out = xsb.add_cues(data, [("two", 1, 0, 0)])
        self.assertEqual(struct.unpack_from("<I", out, 0x14)[0], len(out))
        self.assertEqual(xsb.controls(out), [])


class CopiedCueTest(unittest.TestCase):
    """new/<cue>.json {"like": <cue>}: a copy of a multi-track cue (as a
    helicopter engine's), its own waves where given, the rest shared."""

    def test_copy_of_a_tracks_cue(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        data = root / "game" / "DATAxbox"
        (data / "SOUND" / "sfx").mkdir(parents=True)
        waves = [(adpcm_format(), xwb.encode_adpcm(tone(640), 1)), (adpcm_format(), xwb.encode_adpcm(tone(320, 220), 1))]
        (data / "SOUND" / "sfx" / "fx.xwb").write_bytes(make_xwb("fx", waves))
        play = lambda w: (0, struct.pack("<IHH", 0, w, 0))
        (data / "SOUND" / "sfx" / "fx.xsb").write_bytes(make_xsb(
            ["fx"], [("engine", 0), ("one", 1)],
            [("tracks", [[play(0), (3, b"\0" * 4)], [play(1), (3, b"\0" * 4)]]), ("simple", 0, 0)]))
        (data.parent / "rsm_xbox.ini").write_text(
            "[ResidentWaveBanks]\nbank fx\tdataxbox/sound/sfx/fx.xwb\n[SoundBanks]\nbank fx\tdataxbox/sound/sfx/fx.xsb\n")
        c = ucfb.pack_chunk
        rec = lambda w, i: c(b"REC_", c(b"PLAY", c(b"INFO", b"num_elements\x001\0loop_count\0-1\0") + c(
            b"WAVE", c(b"REC_", b"name\0fx.%s\0bank\0fx\0wave_entry_index\0%d\0" % (w, i)))))
        xcl = (c(b"INFO", b"name\0fx.engine\0num_components\x001\0") + c(b"FLOT", b"positional\x001\0") +
               c(b"STRG", b"bank\0fx\0") + c(b"SSET", c(b"INFO", b"name\0sound_set\0num_elements\x001\0") +
                                             c(b"SNDS", c(b"REC_", b"name\0fx.engine_snd\0"))))
        xsh = (c(b"INFO", b"name\0fx.engine_snd\0num_components\x001\0") + c(b"FLOT", b"positional\x001\0") +
               c(b"STRG", b"bank\0fx\0") + c(b"TSET", c(b"INFO", b"name\0track_set\0num_elements\x002\0") +
                                             c(b"TRKS", rec(b"slow", 0) + rec(b"fast", 1))))
        build(data / "assets.dsk", [(name_hash("sounds"), sounds.REGISTRY, c(b"ucfb", c(b"xcl_", xcl) + c(b"xsh_", xsh)))])
        mod = root / "mod"
        new = mod / "sounds" / "fx" / "new"
        new.mkdir(parents=True)
        (new / "heli.json").write_text('{"like": "engine"}')
        (new / "heli.2.wav").write_bytes(xwb.wav(tone(3000, 660), 1, 22050))
        out = root / "out"
        result = modbuild.build(mod, data, out)
        self.assertIn("sound fx.heli: 1 of fx.engine's 2 waves its own, 1 shared with it", result.changes)
        sb = xsb.parse((out / "DATAxbox/SOUND/sfx/fx.xsb").read_bytes())
        self.assertEqual(sb.problems, [])
        self.assertEqual(sb.sounds[sb.cue("heli").sound].waves, [("fx", 0), ("fx", 2)])
        self.assertEqual(sb.sounds[sb.cue("engine").sound].waves, [("fx", 0), ("fx", 1)])     # the game's as it was
        self.assertEqual(len(xwb.parse((out / "DATAxbox/SOUND/sfx/fx.xwb").read_bytes()).entries), 3)
        arc = dsk.Archive(out / "assets.dsk")
        raw = arc.read(arc.records[0])
        added = raw[len(c(b"ucfb", c(b"xcl_", xcl) + c(b"xsh_", xsh))):]
        self.assertIn(b"name\0fx.heli\0", added)
        self.assertIn(b"name\0fx.slow\0bank\0fx\0wave_entry_index\x000\0", added)          # shared
        self.assertIn(b"name\0fx.heli_2\0bank\0fx\0wave_entry_index\x002\0", added)        # its own
        self.assertNotIn(b"fx.engine_snd", added)
        (new / "heli.3.wav").write_bytes(xwb.wav(tone(3000, 660), 1, 22050))
        with self.assertRaisesRegex(ValueError, "plays 2 waves, not 3"):
            modbuild.build(mod, data, out)


class SoundModTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.data = root / "game" / "DATAxbox"
        (self.data / "SOUND" / "sfx").mkdir(parents=True)
        self.waves = [(adpcm_format(), xwb.encode_adpcm(tone(640), 1)),
                      (adpcm_format(), xwb.encode_adpcm(tone(320, 220), 1))]
        (self.data / "SOUND" / "sfx" / "fx.xwb").write_bytes(make_xwb("fx", self.waves))
        (self.data / "SOUND" / "sfx" / "fx.xsb").write_bytes(make_xsb(
            ["fx"], [("one", 0), ("pick", 1)], [("simple", 0, 0), ("variation", [(0, 0), (1, 0)])]))
        (self.data.parent / "rsm_xbox.ini").write_text(
            "[ResidentWaveBanks]\nbank fx\tdataxbox/sound/sfx/fx.xwb\n[SoundBanks]\nbank fx\tdataxbox/sound/sfx/fx.xsb\n")
        build(self.data / "assets.dsk", [(name_hash("sounds"), sounds.REGISTRY, registry_record("fx", "one", "beep"))])
        self.mod = root / "mod"
        (self.mod / "sounds" / "fx").mkdir(parents=True)
        self.lib = xsb.Library(self.data)

    def tearDown(self):
        self.tmp.cleanup()

    def test_export_names(self):
        out = Path(self.tmp.name) / "export"
        written = sounds.export(self.lib, "fx", out)
        self.assertEqual(sorted(p.name for p in written), ["one.wav", "pick.1.wav", "pick.2.wav"])

    def test_targets(self):
        self.assertEqual(sounds.targets(self.lib, "fx", "pick")[1], [("fx", 0), ("fx", 1)])
        self.assertEqual(sounds.targets(self.lib, "fx", "pick.2")[1], [("fx", 1)])
        with self.assertRaises(ValueError):
            sounds.targets(self.lib, "fx", "pick.3")
        with self.assertRaises(ValueError):
            sounds.targets(self.lib, "fx", "nope")

    def test_build_replaces_wave(self):
        (self.mod / "sounds" / "fx" / "pick.1.wav").write_bytes(xwb.wav(tone(4410, 880, 44100), 1, 44100))
        out = Path(self.tmp.name) / "out"
        result = modbuild.build(self.mod, self.data, out)
        self.assertEqual(result.files, ["DATAxbox/SOUND/sfx/fx.xwb"])
        built = xwb.parse((out / "DATAxbox/SOUND/sfx/fx.xwb").read_bytes())
        self.assertEqual(built.wave(built.entries[1]), self.waves[1][1])
        self.assertEqual(built.entries[0].length, -(-2205 // 64) * 36)
        self.assertTrue(any("converted" in w for w in result.warnings))
        self.assertTrue(any("also plays for fx.one" in w for w in result.warnings))

    def test_unchanged_export_is_skipped(self):
        sounds.export(self.lib, "fx", self.mod / "sounds" / "fx", ["one"])
        self.assertTrue(sounds.unchanged(self.lib, self.mod / "sounds" / "fx" / "one.wav"))
        result = modbuild.build(self.mod, self.data, Path(self.tmp.name) / "out")
        self.assertEqual(result.files, [])

    def test_sounds_only_mod_is_a_source(self):
        from mercfoundry import sync
        (self.mod / "mod.json").write_text('{"name": "Sounds"}')
        self.assertTrue(sync.is_source(self.mod))

    def test_new_cue(self):
        (self.mod / "sounds" / "fx" / "new").mkdir()
        (self.mod / "sounds" / "fx" / "new" / "extra.wav").write_bytes(xwb.wav(tone(3000, 660), 1, 22050))
        out = Path(self.tmp.name) / "out"
        result = modbuild.build(self.mod, self.data, out)
        self.assertEqual(sorted(result.files), ["DATAxbox/SOUND/sfx/fx.xsb", "DATAxbox/SOUND/sfx/fx.xwb"])
        wb = xwb.parse((out / "DATAxbox/SOUND/sfx/fx.xwb").read_bytes())
        self.assertEqual(len(wb.entries), 3)
        self.assertEqual(wb.wave(wb.entries[0]), self.waves[0][1])
        raw = (out / "DATAxbox/SOUND/sfx/fx.xsb").read_bytes()
        sb = xsb.parse(raw)
        self.assertEqual([c.name for c in sb.cues], ["one", "pick", "extra"])
        self.assertEqual(sb.cue_waves(sb.cue("extra")), [("fx", 2)])
        self.assertEqual(sb.cue_waves(sb.cue("pick")), [("fx", 0), ("fx", 1)])
        self.assertEqual(struct.unpack_from("<H", raw, 6)[0], xsb.crc(raw))
        size = struct.unpack_from("<H", raw, 0x1A)[0]
        self.assertEqual(size, 16)
        for i, c in enumerate(sb.cues):
            self.assertEqual(struct.unpack_from("<H", raw, 0x38 + 20 * i + 14)[0], xsb.name_slot(c.name, size))
        arc = dsk.Archive(out / "assets.dsk")
        root = ucfb.parse(arc.read(arc.records[0]))[0]
        self.assertEqual([c.tag for c in root.children], [b"xcl_", b"xsl_", b"xcl_", b"xsl_"])
        raw_rec = arc.read(arc.records[0])
        added = raw_rec[len(registry_record("fx", "one", "beep")):]
        self.assertNotIn(b"fx.one", added)
        self.assertIn(b"name\0fx.extra\0bank\0fx\0wave_entry_index\x002\0", added)

    def test_new_cue_in_3d(self):
        # a bank whose first simple cue is 3D (xsh_): the new cue is too
        build(self.data / "assets.dsk", [(name_hash("sounds"), sounds.REGISTRY, registry_record("fx", "one", "beep", b"xsh_"))])
        (self.mod / "sounds" / "fx" / "new").mkdir()
        (self.mod / "sounds" / "fx" / "new" / "extra.wav").write_bytes(xwb.wav(tone(3000, 660), 1, 22050))
        out = Path(self.tmp.name) / "out"
        result = modbuild.build(self.mod, self.data, out)
        # 0.530: a voice line (category voiceover) plays flat: radio and HQ lines are played with
        # no speaker, and a 3D one sounded at the world's origin, out of earshot (Gaza)
        self.assertTrue(any("voice lines played flat" in c for c in result.changes), result.changes)
        self.assertIn("sound check: all 1 new cue reach their waves in game (1 voice line played flat)", result.changes)
        arc = dsk.Archive(out / "assets.dsk")
        root = ucfb.parse(arc.read(arc.records[0]))[0]
        self.assertEqual([c.tag for c in root.children], [b"xcl_", b"xsh_", b"xcl_", b"xsh_"])

        def flot(entry):
            return next(k.data for k in entry.children if k.tag == b"FLOT")
        self.assertIn(b"positional\x001\x00", flot(root.children[1]))      # the game's own stays 3D
        self.assertIn(b"positional\x000\x00", flot(root.children[2]))      # the new cue: flat
        self.assertIn(b"positional\x000\x00", flot(root.children[3]))
        # {"3d": true} keeps it 3D
        (self.mod / "sounds" / "fx" / "new" / "extra.json").write_text('{"3d": true}')
        out2 = Path(self.tmp.name) / "out2"
        modbuild.build(self.mod, self.data, out2)
        arc = dsk.Archive(out2 / "assets.dsk")
        root = ucfb.parse(arc.read(arc.records[0]))[0]
        self.assertIn(b"positional\x001\x00", flot(root.children[3]))

    def test_flat_voice_line_levelled_and_not_3d_in_the_bank(self):
        """0.540: Gaza's radio was heard but quiet. A flat voice line copied from a 3D one kept the
        bank's 3D flag (retail: set exactly when positional 1); now cleared, and the line is levelled
        to retail radio's loudness: the cue's volume byte and its registry volume."""
        build(self.data / "assets.dsk", [(name_hash("sounds"), sounds.REGISTRY, registry_record("fx", "one", "beep", b"xsh_"))])
        path = self.data / "SOUND" / "sfx" / "fx.xsb"
        raw = bytearray(path.read_bytes())
        ncue = struct.unpack_from("<H", raw, 0x1E)[0]
        rec = 0x38 + 20 * ncue                  # sound 0, the template: made 3D at -7 dB as retail's leaders' lines
        raw[rec + 11] |= xsb.THREE_D
        raw[rec + 4] = 43
        struct.pack_into("<H", raw, 6, xsb.crc(raw))
        path.write_bytes(bytes(raw))
        self.lib = xsb.Library(self.data)
        (self.mod / "sounds" / "fx" / "new").mkdir()
        loud = tone(22050 * 2, 660, amp=16000)  # -9 LUFS or so: the cue cuts it
        (self.mod / "sounds" / "fx" / "new" / "extra.wav").write_bytes(xwb.wav(loud, 1, 22050))
        out = Path(self.tmp.name) / "out"
        result = modbuild.build(self.mod, self.data, out)
        line = next(c for c in result.changes if c.startswith("sound bank fx: 1 new voice line played flat"))
        self.assertIn("levelled to -15.0 LUFS as played (the mod's voice target, the default; retail radio is -18.8)", line)
        self.assertIn("no global script", " ".join(result.warnings))

        def sound_of(built, name):
            sb = xsb.parse(built)
            n = struct.unpack_from("<H", built, 0x1E)[0]
            at = 0x38 + 20 * n + 20 * sb.cue(name).sound
            return built[at:at + 20]
        built = (out / "DATAxbox/SOUND/sfx/fx.xsb").read_bytes()
        new, own = sound_of(built, "extra"), sound_of(built, "one")
        self.assertEqual(own[11] & xsb.THREE_D, xsb.THREE_D)            # the game's own: untouched
        self.assertEqual(own[4], 43)
        self.assertEqual(new[11] & xsb.THREE_D, 0)                      # the new line: not 3D
        from mercfoundry import loudness
        have = loudness.lufs(loudness.samples(loud, 1), 22050)
        self.assertEqual(new[4], sounds.volume_byte(loudness.MOD_VOICE_LUFS - have))
        arc = dsk.Archive(out / "assets.dsk")
        root = ucfb.parse(arc.read(arc.records[0]))[0]
        flot = next(k.data for k in root.children[3].children if k.tag == b"FLOT")
        self.assertIn(b"volume\x00%d\x00" % round(sounds.byte_db(new[4]) * 100), flot)
        self.assertIn(b"positional\x000\x00", flot)
        # "level": false keeps the template's volume; still not 3D
        (self.mod / "sounds" / "fx" / "voice.json").write_text('{"level": false}')
        out2 = Path(self.tmp.name) / "out2"
        modbuild.build(self.mod, self.data, out2)
        new = sound_of((out2 / "DATAxbox/SOUND/sfx/fx.xsb").read_bytes(), "extra")
        self.assertEqual((new[4], new[11] & xsb.THREE_D), (43, 0))
        (self.mod / "sounds" / "fx" / "voice.json").write_text('{"level": "loud"}')
        with self.assertRaises(ValueError):
            modbuild.build(self.mod, self.data, Path(self.tmp.name) / "out3")
        # 0.577: the bank's own target, logged in the build
        (self.mod / "sounds" / "fx" / "voice.json").write_text('{"lufs": -12}')
        out4 = Path(self.tmp.name) / "out4"
        result = modbuild.build(self.mod, self.data, out4)
        line = next(c for c in result.changes if c.startswith("sound bank fx: 1 new voice line played flat"))
        self.assertIn("levelled to -12.0 LUFS as played (the mod's voice target)", line)
        new = sound_of((out4 / "DATAxbox/SOUND/sfx/fx.xsb").read_bytes(), "extra")
        self.assertEqual(new[4], sounds.volume_byte(-12.0 - have))
        for bad in ('{"lufs": -3}', '{"lufs": "loud"}', '{"lufs": true}'):
            (self.mod / "sounds" / "fx" / "voice.json").write_text(bad)
            with self.assertRaises(ValueError):
                modbuild.build(self.mod, self.data, Path(self.tmp.name) / "out5")

    def test_category_takes_a_long_sound_off_the_voice_lines(self):
        """0.541: Gaza's call to prayer (a voice bank's cue) was cut by a strike's radio line;
        "category": "sfx_loud" plays it as the ambient streams are: not a voice line, so not flat
        or levelled, and the sound record's category (byte 10) and the registry's say so."""
        build(self.data / "assets.dsk", [(name_hash("sounds"), sounds.REGISTRY, registry_record("fx", "one", "beep", b"xsh_"))])
        (self.mod / "sounds" / "fx" / "new").mkdir()
        (self.mod / "sounds" / "fx" / "new" / "adhan.wav").write_bytes(xwb.wav(tone(22050, 660, amp=16000), 1, 22050))
        (self.mod / "sounds" / "fx" / "new" / "adhan.json").write_text('{"category": "sfx_loud"}')
        out = Path(self.tmp.name) / "out"
        result = modbuild.build(self.mod, self.data, out)
        self.assertFalse(any("played flat" in c and "levelled" in c for c in result.changes), result.changes)
        built = (out / "DATAxbox/SOUND/sfx/fx.xsb").read_bytes()
        sb = xsb.parse(built)
        n = struct.unpack_from("<H", built, 0x1E)[0]
        rec = built[0x38 + 20 * n + 20 * sb.cue("adhan").sound:][:20]
        self.assertEqual(rec[10], sounds.CATEGORIES["sfx_loud"])
        arc = dsk.Archive(out / "assets.dsk")
        root = ucfb.parse(arc.read(arc.records[0]))[0]
        strg = next(k.data for k in root.children[3].children if k.tag == b"STRG")
        flot = next(k.data for k in root.children[3].children if k.tag == b"FLOT")
        self.assertIn(b"category\x00sfx_loud\x00", strg)
        self.assertIn(b"positional\x001\x00", flot)                  # not a voice line: keeps its 3D
        # 0.542: with "3d": false it plays flat (2D in the bank, positional 0), still not levelled as radio
        (self.mod / "sounds" / "fx" / "new" / "adhan.json").write_text('{"category": "sfx_loud", "3d": false}')
        out3 = Path(self.tmp.name) / "out3"
        result = modbuild.build(self.mod, self.data, out3)
        self.assertFalse(any("levelled to" in c for c in result.changes), result.changes)
        self.assertIn("sound bank fx: 1 new sound that isn't a voice line (its \"category\"), played flat as its json "
                      "asks, not levelled as radio", result.changes)
        built = (out3 / "DATAxbox/SOUND/sfx/fx.xsb").read_bytes()
        rec = built[0x38 + 20 * n + 20 * xsb.parse(built).cue("adhan").sound:][:20]
        self.assertEqual((rec[10], rec[11] & xsb.THREE_D), (sounds.CATEGORIES["sfx_loud"], 0))
        arc = dsk.Archive(out3 / "assets.dsk")
        root = ucfb.parse(arc.read(arc.records[0]))[0]
        self.assertIn(b"positional\x000\x00", next(k.data for k in root.children[3].children if k.tag == b"FLOT"))
        (self.mod / "sounds" / "fx" / "new" / "adhan.json").write_text('{"category": "loud"}')
        with self.assertRaises(ValueError):
            modbuild.build(self.mod, self.data, Path(self.tmp.name) / "out2")

    def test_soldier_chatter_stays_3d(self):
        """0.531: a new voice line in a soldiers' or crowd's chatter bank (aso...) keeps its 3D."""
        build(self.data / "assets.dsk", [(name_hash("sounds"), sounds.REGISTRY, registry_record("aso", "one", "beep", b"xsh_"))])
        self.assertIn("aso", sounds.CROWD_BANKS)
        data = type("D", (), {"sound_3d": {}})()
        self.assertFalse(sounds._plays_flat(data, "aso", "aso.x", True))
        self.assertTrue(sounds._plays_flat(data, "leu", "leu.x", True))
        self.assertFalse(sounds._plays_flat(data, "leu", "leu.x", False))
        data.sound_3d = {"aso.x": False, "leu.x": True}
        self.assertTrue(sounds._plays_flat(data, "aso", "aso.x", True))
        self.assertFalse(sounds._plays_flat(data, "leu", "leu.x", True))
        data.sound_3d = {"son.adhan": False}                           # 0.542: not a voice line, "3d": false
        self.assertTrue(sounds._plays_flat(data, "son", "son.adhan", False))

    def test_voice_lines_logged_as_played(self):
        """0.530: the scripts log each voice line the game plays (a length) or doesn't."""
        from mercfoundry import luarun, luacheck
        from mercfoundry.missions import VO_LOG_LUA
        self.assertEqual(luacheck.check(VO_LOG_LUA), [])
        log, got = [], []
        it = luarun.Interpreter()
        g = it.globals
        g["Foundry_Log"] = lambda m, *_: log.append(m) or []
        g["Audio_PlayVoiceover"] = lambda *a: got.append(len(a)) or ([12, 3.5] if a[0] == "leu.gzh1" else [0, 0])
        g["Audio_PlayVoiceoverCB"] = lambda *a: [13, 2.0]
        it.run(VO_LOG_LUA + "Audio_PlayVoiceover('leu.gzh1')\nAudio_PlayVoiceover('leu.nope', 'sw_x')\n"
               "local h, t = Audio_PlayVoiceoverCB('ser.gzh2', 'cb')\nT = t\n", "vo")
        self.assertEqual(got, [1, 2])                    # called with the arguments it was given, no more
        self.assertEqual(log[0], "sound: leu.gzh1 playing (Audio_PlayVoiceover, handle 12, 3.5 s, no speaker)")
        self.assertEqual(log[1], "sound: leu.nope NOT played (Audio_PlayVoiceover: handle 0, length 0): "
                                 "no such cue, or no voice free")
        self.assertIn("sound: ser.gzh2 playing (Audio_PlayVoiceoverCB, handle 13, 2 s", log[2])
        self.assertEqual(g["T"], 2.0)
        # 0.540: a levelled line says its cue volume (tFoundryCueVol, in the global script)
        log.clear()
        it.run("tFoundryCueVol = { ['leu.gzh1'] = -5.3 }\nAudio_PlayVoiceover('leu.gzh1')\n", "vo2")
        self.assertEqual(log[0], "sound: leu.gzh1 playing (Audio_PlayVoiceover, handle 12, 3.5 s, no speaker, "
                                 "cue volume -5.3 dB, levelled to the mod voice target)")
        # 0.541: a sound a voice line stops is logged (Gaza's call to prayer)
        log.clear()
        playing = {7: True}
        timers = []
        g["Audio_PlaySound"] = lambda *a: [7]
        g["Audio_SoundIsPlaying"] = lambda h: [playing.get(h, False)]
        g["Event_RelativeTimer"] = lambda *a: timers.append(a[0]) or []
        g["fFoundryPlaySound"] = None
        it.run(VO_LOG_LUA + "Audio_PlaySound('son.gaza_adhan', 'minaret')\nAudio_PlayVoiceover('ap3.roger')\n", "vo3")
        self.assertEqual(timers, ["foundry_VoCutCheck"])
        playing[7] = False
        it.run("foundry_VoCutCheck()\n", "vo4")
        self.assertIn("sound: son.gaza_adhan stopped by ap3.roger", " | ".join(log))
        # 0.615: a long sound another one on its stream stops is named as such
        log.clear()
        playing[7] = True
        it.run("tFoundryCueStream = { ['son.adhan'] = 'vo3', ['son.pass'] = 'vo3', ['son.other'] = 'vo4' }\n"
               "Audio_PlaySound('son.adhan')\nAudio_PlaySound('son.pass')\n", "vo5")
        self.assertEqual(log, ["sound: son.adhan stopped by son.pass (both play from stream vo3)"])
        it.run("Audio_PlaySound('son.other')\n", "vo6")
        self.assertEqual(len(log), 1)

    def test_new_cue_that_exists(self):
        (self.mod / "sounds" / "fx" / "new").mkdir()
        (self.mod / "sounds" / "fx" / "new" / "ONE.wav").write_bytes(xwb.wav(tone(100), 1, 22050))
        with self.assertRaises(ValueError):
            modbuild.build(self.mod, self.data, Path(self.tmp.name) / "out")

    def test_name_slot_and_crc(self):
        # Retail values: XACT's name hash and CRC-16/X.25.
        self.assertEqual(xsb.name_slot("wpn_dryfire_small", 16), 15)
        self.assertEqual(xsb.name_slot("engine_stop", 16), 12)
        self.assertEqual(xsb.crc(b"\0" * 8 + b"123456789"), 0x906E)

    def test_unknown_cue(self):
        (self.mod / "sounds" / "fx" / "nope.wav").write_bytes(xwb.wav(tone(100), 1, 22050))
        with self.assertRaises(ValueError):
            modbuild.build(self.mod, self.data, Path(self.tmp.name) / "out")


class VoiceStreamTest(unittest.TestCase):
    """0.559: every voice bank plays from one streamed bank, vo.xwb, one wave
    at a time; HQ lines and new sounds that aren't voice lines (Gaza's call to
    prayer) go on a second streamed bank, vo2.xwb, registered beside it."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.data = root / "game" / "DATAxbox"
        vo = self.data / "SOUND" / "vo"
        (vo / "leu").mkdir(parents=True)
        waves = [(adpcm_format(), xwb.encode_adpcm(tone(640), 1))]
        (vo / "vo.xwb").write_bytes(make_xwb("vo", waves, alignment=2048, streaming=True))
        (vo / "leu" / "leu.xsb").write_bytes(make_xsb(["vo"], [("one", 0)], [("simple", 0, 0)]))
        (self.data.parent / "rsm_xbox.ini").write_text(
            "[StreamingWaveBanks]\nbank ambient\tdataxbox/sound/ambient/ambient.xwb\nbank vo\tdataxbox/sound/vo/vo.xwb\n\n"
            "[SoundBanks]\nbank leu\tdataxbox/sound/vo/leu/leu.xsb\n")
        build(self.data / "assets.dsk", [(name_hash("sounds"), sounds.REGISTRY, registry_record("leu", "one", "hi"))])
        self.mod = root / "mod"
        (self.mod / "sounds" / "leu" / "new").mkdir(parents=True)

    def tearDown(self):
        self.tmp.cleanup()

    def test_second_stream(self):
        new = self.mod / "sounds" / "leu" / "new"
        for n in ("radio1", "adhan", "drone", "hq1"):
            (new / f"{n}.wav").write_bytes(xwb.wav(tone(4000, 500), 1, 22050))
        (new / "adhan.json").write_text('{"category": "sfx_loud", "3d": false}')
        (new / "drone.json").write_text('{"category": "sfx_loud", "3d": false}')
        (new / "hq1.json").write_text('{"stream": "vo2"}')
        out = Path(self.tmp.name) / "out"
        result = modbuild.build(self.mod, self.data, out)
        lines = [c for c in result.changes if c.startswith("voice streams:")]
        self.assertIn("1 new cue on the second voice stream, vo2 (dataxbox/sound/vo/vo2.xwb", lines[0])
        self.assertIn("leu.hq1", lines[0])
        # 0.615: a stream plays one wave at a time, so each long sound has its own
        self.assertIn("1 new cue on a sound stream, vo3 (dataxbox/sound/vo/vo3.xwb", lines[1])
        self.assertIn("1 new cue on a sound stream, vo4 (dataxbox/sound/vo/vo4.xwb", lines[2])
        ini = (out / "rsm_xbox.ini").read_text()
        self.assertIn("bank vo\tdataxbox/sound/vo/vo.xwb\nbank vo2\tdataxbox/sound/vo/vo2.xwb\n"
                      "bank vo3\tdataxbox/sound/vo/vo3.xwb\nbank vo4\tdataxbox/sound/vo/vo4.xwb\n\n[SoundBanks]", ini)
        for s in ("vo2", "vo3", "vo4"):
            wb = xwb.parse((out / f"DATAxbox/SOUND/vo/{s}.xwb").read_bytes())
            self.assertEqual((wb.name, wb.streaming, wb.alignment, len(wb.entries)), (s, True, 2048, 1))
        sb = xsb.parse((out / "DATAxbox/SOUND/vo/leu/leu.xsb").read_bytes())
        self.assertEqual(sorted(sb.wave_banks), ["vo", "vo2", "vo3", "vo4"])
        self.assertEqual(sb.cue_waves(sb.cue("one")), [("vo", 0)])
        self.assertEqual(sb.cue_waves(sb.cue("radio1")), [("vo", 1)])           # radio stays on vo
        self.assertEqual([sb.cue_waves(sb.cue(c)) for c in ("hq1", "adhan", "drone")],
                         [[("vo2", 0)], [("vo3", 0)], [("vo4", 0)]])
        self.assertEqual(len(xwb.parse((out / "DATAxbox/SOUND/vo/vo.xwb").read_bytes()).entries), 2)
        arc = dsk.Archive(out / "assets.dsk")
        reg = arc.read(arc.records[0])
        for s in (b"vo2", b"vo3", b"vo4"):
            self.assertIn(b"bank\0" + s + b"\0wave_entry_index\0", reg)
        # a stream that isn't one
        (new / "hq1.json").write_text('{"stream": "vo9"}')
        with self.assertRaises(ValueError):
            modbuild.build(self.mod, self.data, Path(self.tmp.name) / "out2")

    def test_hq_lines_found(self):
        data = type("D", (), {})()
        data.new_map_interiors = {"gaza": {"allies": {"greeting": "{ { text = 'x', seconds = 3, sound = 'leu.gzh1' } }",
                                                      "idle": "{ { text = \"it's\", seconds = 3, sound = 'kan.Gzh2' } }"}}}
        data.hq_insertions = [{"lines": ["{ { text = 'y', sound = 'ser.gzh3' } }"]}]
        self.assertEqual(sounds.hq_cues(data), {"leu.gzh1", "kan.gzh2", "ser.gzh3"})

    def test_register_stream_once(self):
        text = "[StreamingWaveBanks]\r\nbank vo\tdataxbox/sound/vo/vo.xwb\r\n[ResidentWaveBanks]\r\n"
        once = sounds._register_stream(text, "vo2", "dataxbox/sound/vo/vo2.xwb")
        self.assertEqual(once, "[StreamingWaveBanks]\r\nbank vo\tdataxbox/sound/vo/vo.xwb\r\n"
                               "bank vo2\tdataxbox/sound/vo/vo2.xwb\r\n[ResidentWaveBanks]\r\n")
        self.assertEqual(sounds._register_stream(once, "vo2", "dataxbox/sound/vo/vo2.xwb"), once)

    def test_add_wave_bank_keeps_tracks(self):
        body = make_xsb(["a"], [("one", 0), ("t", 1)],
                        [("simple", 0, 0), ("tracks", [[(0, struct.pack("<IHH", 0, 1, 0)), (3, b"\0" * 4)]])])
        out, i = xsb.add_wave_bank(body, "vo2")
        sb = xsb.parse(out)
        self.assertEqual((i, sb.wave_banks, sb.cue_waves(sb.cue("t"))), (1, ["a", "vo2"], [("a", 1)]))
        self.assertEqual(xsb.add_wave_bank(out, "VO2"), (out, 1))

    def test_stream_in_the_voice_log(self):
        from mercfoundry import luarun
        from mercfoundry.missions import VO_LOG_LUA
        log = []
        it = luarun.Interpreter()
        it.globals["Foundry_Log"] = lambda m, *_: log.append(m) or []
        it.globals["Audio_PlayVoiceover"] = lambda *a: [12, 3.5]
        it.run("tFoundryCueStream = { ['leu.hq1'] = 'vo2', ['leu.r1'] = 'vo' }\n" + VO_LOG_LUA
               + "Audio_PlayVoiceover('leu.hq1')\nAudio_PlayVoiceover('leu.r1')\nAudio_PlayVoiceover('fio.x')\n", "st")
        self.assertEqual(log, ["sound: leu.hq1 playing (Audio_PlayVoiceover, handle 12, 3.5 s, no speaker, stream vo2)",
                               "sound: leu.r1 playing (Audio_PlayVoiceover, handle 12, 3.5 s, no speaker, stream vo)",
                               "sound: fio.x playing (Audio_PlayVoiceover, handle 12, 3.5 s, no speaker)"])


class _Cue:
    def __init__(self, name):
        self.name = name


class _Bank:
    def __init__(self, names):
        self.cues = [_Cue(n) for n in names]

    def cue(self, name):
        return next((c for c in self.cues if c.name.lower() == name.lower()), None)


class _Lib:
    banks = {"aso": _Bank(["541403aso", "541396aso", "ASOSTAG1"]), "civ": _Bank(["541287civ"])}

    def sound_bank(self, name):
        return self.banks[name.lower()]


class MapVoicesTest(unittest.TestCase):
    """0.456: a map's "voices" (the map's own recordings in place of the
    game's speech while it's loaded, Foundry_MapCues)."""
    NEW = {"aso": {"gz541403aso": "gz541403aso", "gzasostag1": "GZASOSTAG1", "other": "other"}}

    def test_a_bank_prefix_takes_the_mods_cues_named_after_the_games(self):
        pairs = modbuild.map_voice_pairs("maps/gaza.json", {"aso": "gz"}, _Lib(), self.NEW)
        self.assertEqual(pairs, [("aso.541403aso", "aso.gz541403aso"), ("aso.ASOSTAG1", "aso.GZASOSTAG1")])

    def test_one_cue_for_another(self):
        pairs = modbuild.map_voice_pairs("m", {"civ.541287civ": "aso.other"}, _Lib(), self.NEW)
        self.assertEqual(pairs, [("civ.541287civ", "aso.other")])

    def test_mistakes_say_what_is_wrong(self):
        with self.assertRaisesRegex(ValueError, "the mod has no new cue named gz<a cue of civ>"):
            modbuild.map_voice_pairs("m", {"civ": "gz"}, _Lib(), self.NEW)
        with self.assertRaisesRegex(ValueError, "no sound bank 'zzz'"):
            modbuild.map_voice_pairs("m", {"zzz": "gz"}, _Lib(), self.NEW)
        with self.assertRaisesRegex(ValueError, "no cue 'aso.nothing'"):
            modbuild.map_voice_pairs("m", {"aso.541403aso": "aso.nothing"}, _Lib(), self.NEW)
        with self.assertRaisesRegex(ValueError, "as <bank>.<cue>"):
            modbuild.map_voice_pairs("m", {"aso.541403aso": "gz"}, _Lib(), self.NEW)

    def test_more_after_a_contract(self):
        # 0.623: "voices_after": over the map's own from the load after the contract
        from types import SimpleNamespace
        from unittest import mock
        from mercfoundry import script
        from mercfoundry.hashing import name_hash
        from mercfoundry.modbuild import text as T
        made = {}
        data = SimpleNamespace(
            map_voices={"m": ("maps/m.json", {"aso.541403aso": "aso.gz541403aso"})},
            map_voices_after={"m": ("maps/m.json", [("sw_a1", {"aso.541403aso": "aso.other"})])},
            sound_library=_Lib(), sound_new={"aso": {k: (v,) for k, v in self.NEW["aso"].items()}},
            new_maps={"m"}, map_likes={},
            find_added=lambda *_: script.encode(script.new("m", "function ScriptInit()\nend\n")),
            replace_added=lambda k, t, body: made.__setitem__(k, script.decode(body).source))
        result = SimpleNamespace(changes=[], warnings=[])
        with mock.patch.object(T, "game_strings", lambda d: {"vo.aso.other": "Later"}):
            T._write_map_cues(data, result)
        src = made[name_hash("m")]
        first = f"Foundry_MapCues('{name_hash('aso.541403aso'):08x}:{name_hash('aso.gz541403aso'):08x}')"
        then = f"Foundry_MapCues('{name_hash('aso.541403aso'):08x}:{name_hash('aso.other'):08x}')"
        gate = "if Utility_ReadNumberFromScribbleMemory('foundry_done_sw_a1') then"
        self.assertLess(src.index(first), src.index(gate))
        self.assertLess(src.index(gate), src.index(then))
        self.assertIn("=aso.other", src)
        self.assertTrue(any("subtitle of their own" in w for w in result.warnings))

    def test_subtitles_follow_and_like_maps_inherit(self):
        # 0.477: vo.<game cue> shows the map's cue's text there; a "like" map
        # (and a contract's play map) plays its other's voices too
        from types import SimpleNamespace
        from unittest import mock
        from mercfoundry.modbuild import text as T
        data = SimpleNamespace(map_voices={"gaza": ("maps/gaza.json", {"aso.541403aso": "aso.other"})},
                               sound_library=_Lib(), sound_new={"aso": {"other": ("other", b"", "m", "f")}},
                               new_maps={"gaza", "gaza_tunnels"}, map_likes={"gaza_tunnels": "gaza"},
                               map_text={"gaza_tunnels": {}})
        got = {}
        strings = {"vo.aso.541403aso": "Retail line", "vo.aso.other": "Gaza line"}
        with mock.patch.object(T, "game_strings", lambda d: strings), \
                mock.patch.object(T, "_map_strings", lambda d, m, e, w: got.setdefault(m, {}).update(e) or len(e)):
            pairs = T._map_cue_pairs(data)
            self.assertEqual(pairs["gaza_tunnels"][1], [("aso.541403aso", "aso.other")])
            T._map_cue_subtitles(data, SimpleNamespace(changes=[]))
        self.assertEqual(got["gaza"], {"vo.aso.541403aso": "Gaza line"})
        self.assertEqual(got["gaza_tunnels"], {"vo.aso.541403aso": "Gaza line"})
        # the map's own text for it wins
        data.map_text = {"gaza": {"vo.aso.541403aso": ("vo.aso.541403aso", "x")}}
        got.clear()
        with mock.patch.object(T, "game_strings", lambda d: strings), \
                mock.patch.object(T, "_map_strings", lambda d, m, e, w: got.setdefault(m, {}).update(e) or len(e)):
            T._map_cue_subtitles(data, SimpleNamespace(changes=[]))
        self.assertNotIn("gaza", got)


if __name__ == "__main__":
    unittest.main()
