"""Game sounds for mods: export cues as .wav, replace them from a mod.

A mod replaces sounds with .wav files named after the cue the game plays:

    sounds/<sound bank>/<cue>.wav       every wave the cue can play
    sounds/<sound bank>/<cue>.<n>.wav   only its n-th wave (cues that pick
                                        one of several at random, or play
                                        several in turn)

    sounds/<sound bank>/new/<cue>.wav   a new cue in that bank

e.g. sounds/fio/SWNfio01.wav for Audio_PlayVoiceover('fio.SWNfio01'). The
build converts each .wav to the replaced wave's own format (Xbox ADPCM,
its channel count and sample rate), rebuilds that wave bank from the
player's copy and writes it to the mod as a loose DATAxbox/SOUND file.
`sound export` writes cues under the same names, so an exported file put
back in place round-trips.

A new cue is added in three places, all built from the player's files: its
wave at the end of the wave bank the sound bank plays from, the cue and a
one-wave sound at the end of the sound bank, and the game's own entries for
it (an xcl_ cue and xsl_ sound chunk, copied from one of the bank's simple
cues) in the assets.dsk record that lists the bank's cues. Scripts then play
it like any other: Audio_PlayVoiceover('fio.MyLine01').
"""
import json
import re
from pathlib import Path

from . import loudness, ucfb, xsb, xwb

REGISTRY = 0xFA83847D       # assets.dsk records listing every cue (xcl_/xch_) and sound (xsl_/xsh_)

# The game's cue table holds 8,192 cues: 0x1FF9B0 makes the xcl_ array (0x2000
# entries of 0x28 bytes) and the hash table at 0x690B38 (0x2000 slots) once,
# and the registry loader (0x1FF450) adds every cue with no check; a full hash
# table never finds a free slot. Retail registers 5,250 xcl_ and 2 xch_ cues.
CUE_TABLE = 8192
GAME_CUES = 5252
CUE_ROOM = 192                  # kept free, so lookups always reach an empty slot


def targets(lib: xsb.Library, bank: str, stem: str):
    """(cue, [(wave bank, wave index)]) a mod file name points at."""
    sb = lib.sound_bank(bank)
    cue = sb.cue(stem)
    if cue:
        return cue, sb.cue_waves(cue)
    base, _, n = stem.rpartition(".")
    cue = sb.cue(base) if base and n.isdigit() else None
    if cue is None:
        raise ValueError(f"sound bank {bank!r} has no cue {stem!r}")
    waves = sb.cue_waves(cue)
    if not 1 <= int(n) <= len(waves):
        raise ValueError(f"cue {cue.name} plays {len(waves)} wave{'s' if len(waves) != 1 else ''}, not {n}")
    return cue, [waves[int(n) - 1]]


def file_names(sb: xsb.SoundBank, cue):
    """[(file stem, (wave bank, index))] a cue exports as."""
    waves = sb.cue_waves(cue)
    if len(waves) == 1:
        return [(cue.name, waves[0])]
    return [(f"{cue.name}.{i + 1}", w) for i, w in enumerate(waves)]


def decoded(lib: xsb.Library, wave_bank: str, index: int) -> bytes:
    """A wave as a .wav file."""
    wb = lib.wave_bank(wave_bank)
    e = wb.entries[index]
    return xwb.wav(xwb.to_pcm16(wb, e), e.channels, e.rate)


def same_as_game(lib: xsb.Library, wave_bank: str, index: int, wav_data: bytes) -> bool:
    """Whether a .wav is exactly the game's wave (an unchanged export)."""
    wb = lib.wave_bank(wave_bank)
    e = wb.entries[index]
    channels, rate, pcm = xwb.read_wav(wav_data)
    return (channels, rate) == (e.channels, e.rate) and pcm == xwb.to_pcm16(wb, e)


def unchanged(lib: xsb.Library, path) -> bool:
    """Whether a mod's sounds/<bank>/<cue>.wav is the game's own sound."""
    path = Path(path)
    _, waves = targets(lib, path.parent.name, path.stem)
    body = path.read_bytes()
    return bool(waves) and all(same_as_game(lib, b, i, body) for b, i in waves)


def export(lib: xsb.Library, bank: str, out, cues=None):
    """Write a sound bank's cues (all, or those named) as .wav files; returns
    the paths written."""
    sb = lib.sound_bank(bank)
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    want = None if not cues else {c.lower() for c in cues}
    written = []
    for cue in sb.cues:
        if want is not None and cue.name.lower() not in want:
            continue
        for stem, (wbank, index) in file_names(sb, cue):
            path = out / f"{stem}.wav"
            path.write_bytes(decoded(lib, wbank, index))
            written.append(path)
    return written


def _library(data):
    if getattr(data, "sound_library", None) is None:
        data.sound_library = xsb.Library(data.dir)
        data.sound_waves = {}           # (wave bank, index) -> (.wav bytes, mod, file label)
        data.sound_new = {}             # sound bank -> {cue name lower: (name, .wav bytes, mod, file label)}
        data.sound_3d = {}              # "bank.cue" lower: a new cue's {"3d": true | false}
        data.sound_flat = {}            # "bank.cue" lower: "flat", "3d" (a voice line), "" (not a voice line)
        data.sound_opts = {}            # 0.540: "bank" or "bank.cue" lower: {"level", "radio_filter"}
        data.sound_level = {}           # 0.540: "bank.cue" lower: the cue's volume byte, levelled (prepare())
        data.sound_prepared = False
        data.sound_cat = {}             # 0.541: "bank.cue" lower: the category a new cue's json gives
        data.sound_stream = {}          # 0.559: "bank.cue" lower: a new cue's json "stream" (vo | vo2)
    return data.sound_library


def apply(data, folder, result):
    """sounds/<bank>/<cue>[.<n>].wav: queue wave replacements (written by finish())."""
    root = Path(folder) / "sounds"
    files = sorted(p for p in root.rglob("*") if p.is_file() and p.suffix.lower() == ".wav") if root.is_dir() else []
    likes = sorted(root.glob("*/new/*.json")) if root.is_dir() else []
    if not files and not likes:
        return
    lib = _library(data)
    # 0.540: sounds/<bank>/voice.json: how the bank's new voice lines are levelled
    for v in sorted(root.glob("*/voice.json")):
        bank, label = v.parent.name, f"sounds/{v.relative_to(root).as_posix()}"
        if bank.lower() not in lib.sound_paths:
            raise ValueError(f"{label}: the game has no sound bank {bank!r}")
        try:
            doc = json.loads(v.read_text(encoding="utf-8"))
        except ValueError:
            doc = None
        data.sound_opts[bank.lower()] = _voice_opts(doc, label, set())
    # sounds/<bank>/new/<cue>.json {"like": <a cue of the bank>}: a copy of
    # that cue as it is (all its tracks and settings), its own waves from
    # <cue>.<n>.wav (or <cue>.wav for every one), the rest the cue's
    copies = {}
    for j in likes:
        bank, label = j.parent.parent.name, f"sounds/{j.relative_to(root).as_posix()}"
        if bank.lower() not in lib.sound_paths:
            raise ValueError(f"{label}: the game has no sound bank {bank!r}")
        try:
            doc = json.loads(j.read_text(encoding="utf-8"))
            like = str(doc.get("like") or "")
            three_d = doc.get("3d")
        except (ValueError, AttributeError):
            raise ValueError(f"{label}: give {{\"like\": \"<a cue of {bank}>\"}} and/or {{\"3d\": true}}") from None
        cat = doc.get("category")
        if cat is not None and cat not in CATEGORIES:
            raise ValueError(f"{label}: \"category\" is one of " + ", ".join(CATEGORIES) + " (the game's own: "
                             "voiceover lines play one at a time; a long sound beside them, as the ambient "
                             "streams, is sfx_quiet or sfx_loud)")
        if cat is not None:
            data.sound_cat[f"{bank}.{j.stem}".lower()] = cat
        stream = doc.get("stream")
        if stream is not None and stream not in STREAMS:
            raise ValueError(f"{label}: \"stream\" is \"vo\" (the game's voice stream: radio and mission "
                             "lines), \"vo2\" (HQ lines) or \"vo3\" to \"vo6\" (long sounds: each stream plays "
                             "one at a time)")
        if stream is not None:
            data.sound_stream[f"{bank}.{j.stem}".lower()] = stream
        if not isinstance(three_d, (bool, type(None))) or set(doc) - {"like", "3d", "level", "radio_filter",
                                                                          "lufs", "category", "stream"}:
            raise ValueError(f"{label}: keys are \"like\" (a cue of {bank} to copy), \"3d\" (true: "
                             "a voice line fades with distance from where it's played, as the copied cue; "
                             "false: heard wherever it's played), \"level\", \"lufs\" and \"radio_filter\" (see voice.json)")
        opts = _voice_opts(doc, label, {"like", "3d", "category", "stream"})
        if opts:
            data.sound_opts[f"{bank}.{j.stem}".lower()] = opts
        if three_d is not None:
            data.sound_3d[f"{bank}.{j.stem}".lower()] = three_d
        if not like:
            continue
        sb = lib.sound_bank(bank)
        cue = sb.cue(like)
        if cue is None:
            raise ValueError(f"{label}: {bank} has no cue {like!r} to copy")
        copies[(bank.lower(), j.stem.lower())] = _queue_like(data, lib, bank, j.stem, cue, label, result)
    for f in files:
        rel = f.relative_to(root)
        new = len(rel.parts) == 3 and rel.parts[1].lower() == "new"
        if len(rel.parts) != 2 and not new:
            raise ValueError(f"sounds/{rel.as_posix()}: put it in sounds/<sound bank>/<cue>.wav "
                             "(or sounds/<sound bank>/new/<cue>.wav for a new cue)")
        bank, label = rel.parts[0], f"sounds/{rel.as_posix()}"
        if bank.lower() not in lib.sound_paths:
            raise ValueError(f"{label}: the game has no sound bank {bank!r}")
        body = f.read_bytes()
        try:
            xwb.read_wav(body)
        except ValueError as err:
            raise ValueError(f"{label}: {err}") from err
        if new:
            stem = f.stem
            base, _, n = stem.rpartition(".")
            copy_ = copies.get((bank.lower(), stem.lower())) or (
                copies.get((bank.lower(), base.lower())) if base and n.isdigit() else None)
            if copy_ is not None:
                waves = copy_["waves"]
                which = range(len(waves)) if stem.lower() == copy_["name"].lower() else [int(n) - 1]
                if not all(0 <= i < len(waves) for i in which):
                    raise ValueError(f"{label}: {bank}.{copy_['like']} plays {len(waves)} "
                                     f"wave{'s' if len(waves) != 1 else ''}, not {n}")
                for i in which:
                    copy_["files"][i] = (body, label)
                continue
            _queue_new(data, lib, bank, f.stem, body, label, result)
            continue
        cue, waves = targets(lib, bank, f.stem)
        for key in waves:
            prev = data.sound_waves.get(key)
            if prev and prev[1] != data.project:
                data.conflicts.append(f"{data.project}'s {label} replaces a sound {prev[1]}'s {prev[2]} "
                                      f"also replaces; {prev[1]}'s is lost")
            data.sound_waves[key] = (body, data.project, label)
            others = [f"{b}.{c}" for b, c in lib.users(*key) if not (b == bank.lower() and c == cue.name)]
            if others:
                result.warnings.append(f"{label}: the same wave also plays for " + ", ".join(others[:6]) +
                                       (f" and {len(others) - 6} more" if len(others) > 6 else ""))
        result.changes.append(f"sound {bank}.{cue.name}: {len(waves)} wave{'s' if len(waves) != 1 else ''} "
                              f"replaced ({', '.join(f'{b} #{i}' for b, i in waves)})")


def _queue_new(data, lib, bank, name, body, label, result):
    if not name or len(name) > 60 or not all(c.isalnum() or c == "_" for c in name):
        raise ValueError(f"{label}: name new cues with letters, digits and _ (60 at most)")
    sb = lib.sound_bank(bank)
    if sb.cue(name):
        raise ValueError(f"{label}: {bank} already has a cue {sb.cue(name).name}; to replace it, "
                         f"put the file in sounds/{bank}/{sb.cue(name).name}.wav")
    queued = data.sound_new.setdefault(bank.lower(), {})
    prev = queued.get(name.lower())
    if prev and prev[2] != data.project:
        data.conflicts.append(f"{data.project}'s {label} adds cue {bank}.{name}, which {prev[2]}'s {prev[3]} "
                              f"also adds; {prev[2]}'s is lost")
    queued[name.lower()] = (name, body, data.project, label)
    result.changes.append(f"sound {bank}.{name}: new cue (play it with Audio_PlayVoiceover('{bank}.{name}') "
                          "or as any other cue)")


def _queue_like(data, lib, bank, name, cue, label, result):
    """A copy of a cue under a new name (queued; written by finish())."""
    if not name or len(name) > 60 or not all(c.isalnum() or c == "_" for c in name):
        raise ValueError(f"{label}: name new cues with letters, digits and _ (60 at most)")
    sb = lib.sound_bank(bank)
    if sb.cue(name):
        raise ValueError(f"{label}: {bank} already has a cue {sb.cue(name).name}")
    if cue.sound >= len(sb.sounds):
        raise ValueError(f"{label}: {bank}.{cue.name} plays no sound to copy")
    queued = data.sound_new.setdefault(bank.lower(), {})
    prev = queued.get(name.lower())
    if prev and prev[2] != data.project:
        data.conflicts.append(f"{data.project}'s {label} adds cue {bank}.{name}, which {prev[2]}'s {prev[3]} "
                              f"also adds; {prev[2]}'s is lost")
    copy_ = {"name": name, "like": cue.name, "cue": cue, "waves": sb.cue_waves(cue), "files": {}}
    queued[name.lower()] = (name, copy_, data.project, label)
    result.changes.append(f"sound {bank}.{name}: new cue, a copy of {bank}.{cue.name} (name it where the game "
                          f"names a cue: an effects entry's \"rotor\", Audio_PlaySound...)")
    return copy_


def _voice_opts(doc, label, other):
    """0.540: {"level": bool, "radio_filter": bool} from a voice.json or a
    new cue's json (other: the json's other keys). 0.577: "lufs", the
    loudness its lines are levelled to (default loudness.MOD_VOICE_LUFS)."""
    lufs = doc.get("lufs") if isinstance(doc, dict) else None
    if not isinstance(doc, dict) or set(doc) - {"level", "radio_filter", "lufs"} - other or any(
            not isinstance(doc.get(k), (bool, type(None))) for k in ("level", "radio_filter")) or (
            lufs is not None and (isinstance(lufs, bool) or not isinstance(lufs, (int, float)) or not -30 <= lufs <= -6)):
        raise ValueError(f"{label}: give {{\"level\": true | false, \"lufs\": -15, \"radio_filter\": true | false}}: "
                         f"\"level\" (default true) plays a new voice line at \"lufs\" loudness (default "
                         f"{loudness.MOD_VOICE_LUFS:g} LUFS, -30 to -6; retail radio is {loudness.RADIO_LUFS:g}), false "
                         "as recorded; \"radio_filter\" (default false) gives it retail radio's band-limited sound first")
    out = {k: doc[k] for k in ("level", "radio_filter") if doc.get(k) is not None}
    if lufs is not None:
        out["lufs"] = float(lufs)
    return out


# 0.540: the volume byte of a sound record (byte 4) is its cut in about
# 1/6.2 dB steps: retail's banks pair 6 with -1 dB, 18 with -3, 31 with -5,
# 43 with -7, 62 with -10 and 93 with -15 in their registry entries.
VOLUME_STEP = 6.2


def volume_byte(db):
    return max(0, min(255, int(round(-db * VOLUME_STEP))))


def byte_db(b):
    return -b / VOLUME_STEP


def _cue_kind(data, lib, bank, kids, body):
    """Whether a queued new cue is a voice line (category voiceover), from
    the registry entry it copies."""
    if isinstance(body, dict):
        cue_entry = f"{bank}.{body['cue'].name}"
        ce = next((b for t, b in kids if t == b"xcl_" and _entry_name(b).lower() == cue_entry.lower()), None)
        ref = _sound_ref(ce) if ce else None
        tag = next((t for t, b in kids if t in (b"xsl_", b"xsh_") and ref and _entry_name(b).lower() == ref.lower()),
                   None)
        return bool(tag) and _is_voice(kids, tag, ref)
    _, tag, sound_entry = _template(lib, bank, kids)
    return _is_voice(kids, tag, sound_entry)


def prepare(data, result):
    """0.540: level the mod's new voice lines that play flat (radio, HQ) to
    retail radio's loudness (Gaza's mission radio was heard but too quiet
    under the game's other sounds). Each take is measured (LUFS, as people
    hear it); the cue's volume cuts a loud one, a quiet one is raised in the
    wave up to a -1 dBFS peak. "radio_filter" gives it retail radio's
    band-limited sound first. Runs before finish() and before the scripts are
    checked: the volumes go in the global script for the voice log."""
    if getattr(data, "sound_library", None) is None or data.sound_prepared:
        return
    data.sound_prepared = True
    lib = data.sound_library
    for bank, cues in sorted(data.sound_new.items()):
        _, _, kids, _ = _registry(data, bank)
        voice_of = {}
        stats = []
        for key, (name, body, mod, label) in sorted(cues.items()):
            full = f"{bank}.{name}"
            kind = "copy" if isinstance(body, dict) else "new"
            if kind not in voice_of:
                voice_of[kind] = None if kind == "copy" else _cue_kind(data, lib, bank, kids, body)
            voice = voice_of[kind] if kind == "new" else _cue_kind(data, lib, bank, kids, body)
            voice = _voice_here(data, full, voice)
            if not voice or not _plays_flat(data, bank, full, voice):
                continue          # (0.542: a flat sound that isn't a voice line isn't levelled as radio)
            opts = dict(data.sound_opts.get(bank, {}))
            opts.update(data.sound_opts.get(full.lower(), {}))
            if not opts.get("level", True) and not opts.get("radio_filter"):
                continue
            if isinstance(body, dict):
                if len(body["files"]) != len(body["waves"]):
                    result.warnings.append(f"{label}: not levelled: it plays some of {bank}.{body['like']}'s own waves")
                    continue
                takes = {i: f for i, f in body["files"].items()}
            else:
                takes = {0: (body, label)}
            done = _level_takes(takes, opts)
            if done is None:
                continue
            byte, waves, info = done
            if isinstance(body, dict):
                body["files"].update(waves)
            else:
                cues[key] = (name, waves[0][0], mod, label)
            if opts.get("level", True):
                data.sound_level[full.lower()] = byte
            stats.append((full, info, opts))
        if stats:
            _report_levels(bank, stats, result)


def _level_takes(takes, opts):
    """(cue volume byte, {i: (new .wav, label)}, info) for a cue's takes."""
    level = opts.get("level", True)
    radio = opts.get("radio_filter", False)
    xs = {}
    for i, (wav, flabel) in takes.items():
        ch, rate, pcm = xwb.read_wav(wav)
        x = loudness.samples(pcm, ch)
        if radio:
            x = loudness.radio_filter(x, rate)
        xs[i] = (x, rate, loudness.lufs(x, rate), flabel)
    have = [v[2] for v in xs.values() if v[2] is not None]
    if not have:
        return None
    target = float(opts.get("lufs", loudness.MOD_VOICE_LUFS))     # 0.577: was retail radio's (-18.8)
    wants = {i: target - v[2] for i, v in xs.items() if v[2] is not None}
    byte = volume_byte(min(0.0, max(wants.values()))) if level else None
    cue_db = byte_db(byte) if level else 0.0
    out, short = {}, 0.0
    for i, (x, rate, have_i, flabel) in xs.items():
        gain = (wants[i] - cue_db) if level and have_i is not None else 0.0
        if abs(gain) < 1 / VOLUME_STEP:
            gain = 0.0                  # within a step of the cue's volume: the take as recorded
        if gain > 0:
            room = -1.0 - loudness.peak_db(x)
            short = max(short, gain - max(0.0, room))
            gain = max(0.0, min(gain, room))
        if gain == 0 and not radio:
            out[i] = takes[i]
            continue
        out[i] = (loudness.wav(loudness.to_pcm(x, 10 ** (gain / 20)), rate), flabel)
    info = {"recorded": sum(have) / len(have), "cue_db": cue_db, "played": target - short,
            "short": short, "radio": radio, "level": level, "target": target}
    return byte, out, info


def _report_levels(bank, stats, result):
    n = len(stats)
    lv = [i for _, i, _ in stats if i["level"]]
    radio = sum(1 for _, i, _ in stats if i["radio"])
    parts = []
    if lv:
        rec = sum(i["recorded"] for i in lv) / len(lv)
        cue = sum(i["cue_db"] for i in lv) / len(lv)
        played = sum(i["played"] for i in lv) / len(lv)
        targets = sorted({i["target"] for i in lv})
        tgt = "/".join(f"{t:.1f}" for t in targets)
        parts.append(f"{len(lv)} levelled to {tgt} LUFS as played (the mod's voice target"
                     + ("" if any(t != loudness.MOD_VOICE_LUFS for t in targets)
                        else f", the default; retail radio is {loudness.RADIO_LUFS:.1f}")
                     + f"): recorded {rec:.1f} LUFS on average"
                     + (" after the radio filter" if radio else "")
                     + f", played {played:.1f} LUFS (cue volume {cue:.1f} dB on average)")
        short = [(f, i["short"]) for f, i, _ in stats if i["level"] and i["short"] > 0.25]
        if short:
            worst = max(short, key=lambda t: t[1])
            result.warnings.append(f"sound bank {bank}: {len(short)} voice line{'s' if len(short) != 1 else ''} "
                                   f"too quiet to reach their target ({tgt} LUFS) without clipping (e.g. {worst[0]}, "
                                   f"{worst[1]:.1f} dB under): record them louder")
    if radio:
        parts.append(f"{radio} with retail radio's band-limited sound (radio_filter)")
    if n - len(lv):
        parts.append(f"{n - len(lv)} as recorded (\"level\": false)")
    result.changes.append(f"sound bank {bank}: {n} new voice line{'s' if n != 1 else ''} played flat: "
                          + "; ".join(parts))


def levels_lua(data):
    """0.540: tFoundryCueVol, each levelled cue's volume in dB, for the voice
    log ("sound: leu.x playing (..., cue volume -5.3 dB)"); "" for none."""
    lv = getattr(data, "sound_level", None)
    if not lv:
        return ""
    names = {}
    for bank, cues in data.sound_new.items():
        for key, (name, *_) in cues.items():
            full = f"{bank}.{name}"
            if full.lower() in lv:
                names[full] = lv[full.lower()]
    rows = []
    for full, b in sorted(names.items()):
        db = round(byte_db(b), 1) + 0.0
        rows.append(f"['{full}'] = {db:g},")
        if full.lower() != full:
            rows.append(f"['{full.lower()}'] = {db:g},")
    return "-- 0.540: the mod's levelled voice lines' cue volumes (dB), for the voice log\ntFoundryCueVol = {\n" \
        + "\n".join(rows) + "\n}\n"


def _entry_name(body):
    info = next((b for t, b in ucfb.iter_chunks(body) if t == b"INFO"), b"")
    return info.split(b"\0")[1].decode("latin-1") if info.startswith(b"name\0") else ""


def _template(lib, bank, kids):
    """(cue, registry tag): the bank's first simple cue with plain registry
    entries, to copy settings from. Its sound entry is xsl_ for a sound that
    plays the same everywhere (positional 0) or xsh_ for a 3D one (positional
    1, with minimum_distance and rolloff_factor: it fades with distance)."""
    sb = lib.sound_bank(bank)
    sounds = {_entry_name(b).lower(): t for t, b in kids if t in (b"xsl_", b"xsh_")}
    for c in sb.cues:
        tag = sounds.get(f"{bank}.{c.name}".lower())
        if tag and c.sound < len(sb.sounds) and sb.sounds[c.sound].kind == "simple" and sb.sounds[c.sound].waves:
            return c, tag, f"{bank}.{c.name}"
    # Banks of streamed loops (ambient): every cue is a tracks sound that
    # plays one wave, looped; its cue entry names a sound entry of its own.
    # Prefer a plain loop (loop_count -1, one component: no volume curves,
    # as ambient.city_dense_dist_war) over a one-off like intro_jet.
    plain = []
    for c in sb.cues:
        if c.sound >= len(sb.sounds) or sb.sounds[c.sound].kind != "tracks" or len(sb.sounds[c.sound].waves) != 1:
            continue
        cue_entry = next((b for t, b in kids if t == b"xcl_" and _entry_name(b).lower() == f"{bank}.{c.name}".lower()),
                         None)
        ref = _sound_ref(cue_entry) if cue_entry else None
        body = next((b for t, b in kids if t in (b"xsl_", b"xsh_") and ref and _entry_name(b).lower() == ref.lower()),
                    b"")
        if b"loop_count\0-1\0" in body and b"num_components\x001\0" in body:
            plain.append(c)
    for c in plain + list(sb.cues):
        if c.sound >= len(sb.sounds) or sb.sounds[c.sound].kind != "tracks" or len(sb.sounds[c.sound].waves) != 1:
            continue
        cue_entry = next((b for t, b in kids if t == b"xcl_" and _entry_name(b).lower() == f"{bank}.{c.name}".lower()),
                         None)
        ref = _sound_ref(cue_entry) if cue_entry else None
        if ref and ref.lower() in sounds:
            return c, sounds[ref.lower()], ref
    raise ValueError(f"sound bank {bank} has no cue to base new cues on")


def _sound_ref(cue_entry):
    """The sound entry a cue entry (xcl_) plays: its SNDS REC_ name."""
    m = re.search(rb"SNDS.{4}REC_.{4}name\0([^\0]+)\0", cue_entry, re.S)
    return m.group(1).decode("latin-1") if m else None


def _registry(data, bank):
    """(archive, record, children, padding) of the assets.dsk record listing the bank's cues."""
    prefix = bank.lower() + "."
    for a, r in data.records(REGISTRY, ("assets.dsk",)):
        body = data.current(a, r)
        roots, outer = ucfb.split(body)
        kids, inner = ucfb.split(roots[0][1])
        if any(t == b"xcl_" and _entry_name(b).lower().startswith(prefix) for t, b in kids):
            return a, r, kids, (outer, inner)
    raise ValueError(f"no assets.dsk record lists sound bank {bank}'s cues")


def _flat_flot(d, volume=None):
    """A FLOT record made flat: positional 0, the entry's priority and volume
    (as every flat retail entry: those three only); volume (0.540): the
    levelled volume byte instead of the entry's."""
    pairs = d.split(b"\0")
    vals = dict(zip(pairs[0::2], pairs[1::2]))
    if b"positional" not in vals:
        return d
    if set(vals) - {b"positional", b""} == set() or b"priority" not in vals:
        d = d.replace(b"positional\x001\x00", b"positional\x000\x00")
        if volume is not None and b"volume" in vals:
            d = re.sub(rb"volume\x00-?\d+\x00", b"volume\x00%d\x00" % round(byte_db(volume) * 100), d)
        return d
    vol = b"%d" % round(byte_db(volume) * 100) if volume is not None else vals.get(b"volume", b"0")
    return b"positional\x000\x00priority\x00%s\x00volume\x00%s\x00" % (vals[b"priority"], vol)


# 0.531: the banks of the soldiers' and crowds' chatter: the main bank of each
# voice code (a template's audioSet) that many characters share, as retail's
# speech events (assets.dsk effects, chatter_event_npc/_press) play them from
# the soldier: ASO aso, CSO cso, MSO mso, NKS nks, SKE ske, SKS sks, CV1/CV2
# civ, JOU_PROP jou (the press trucks). A new voice line there stays 3D; one
# in a character's own bank (leu, kan, ser, min...: one template each, or
# none) plays flat, as radio and HQ lines are played with no speaker.
CROWD_BANKS = frozenset({"aso", "cso", "mso", "nks", "ske", "sks", "civ", "jou"})


def _plays_flat(data, bank, full, voice):
    """Whether a new cue plays flat: its json's "3d" if given (0.542: for
    any cue), else a voice line outside the soldiers' and crowds' chatter
    banks."""
    three_d = data.sound_3d.get(full.lower())
    if three_d is not None:
        # 0.542: given, it decides, a voice line or not ({"category": "sfx_loud",
        # "3d": false}: a long sound heard the same everywhere it's played)
        return not three_d
    return voice and bank.lower() not in CROWD_BANKS


# 0.559: the second voice stream. Every voice bank plays from one streamed
# wave bank, vo.xwb, and a streamed bank plays one wave at a time: a voice
# line cut the one before it (the big mod's call to prayer, a son cue, by a strike's
# radio line), and radio waited behind HQ lines. The game streams as many
# banks as rsm_xbox.ini's [StreamingWaveBanks] lists (ambient, music and vo,
# each its own), from an XACT engine made for 20 streams at once. The build
# puts some new voice-bank cues' waves in a second streamed bank, vo2.xwb
# beside vo.xwb, registered there, named in their sound banks: HQ lines (an
# interior's or HQ sequence's "sound"), and new cues that aren't voice lines
# (their "category": the adhan, a drone pass); a cue's json "stream" decides
# for it. Radio and mission lines stay on vo.
# 0.615: a streamed bank plays one wave at a time, so two long sounds on vo2
# cut each other (the big mod's call to prayer stopped the moment its drone pass
# started, or an HQ line). Sounds that aren't voice lines now get streams of
# their own, one each while there are any: vo3 to vo6, then round again.
SECOND_STREAM = "vo2"
SOUND_STREAMS = ("vo3", "vo4", "vo5", "vo6")
EXTRA_STREAMS = (SECOND_STREAM,) + SOUND_STREAMS
STREAMS = ("vo",) + EXTRA_STREAMS


def _strings(x):
    if isinstance(x, str):
        yield x
    elif isinstance(x, dict):
        for v in x.values():
            yield from _strings(v)
    elif isinstance(x, (list, tuple, set)):
        for v in x:
            yield from _strings(v)


def hq_cues(data):
    """Every cue an HQ line plays (new maps' interiors, retail HQ sequences),
    "bank.cue" lower."""
    out = set()
    for text in _strings([getattr(data, "new_map_interiors", {}), getattr(data, "hq_insertions", [])]):
        out.update(m.lower() for m in re.findall(r"sound = '([A-Za-z0-9_]+\.[A-Za-z0-9_]+)'", text))
    return out


def cue_streams(data):
    """{"bank.cue": "vo" | "vo2" ... "vo6"}: the stream of each new cue (not a
    copy) of a bank that plays from vo.xwb."""
    lib = getattr(data, "sound_library", None)
    if lib is None or not data.sound_new:
        return {}
    hq = hq_cues(data)
    out = {}
    for bank, cues in sorted(data.sound_new.items()):
        try:
            banks = [b.lower() for b in lib.sound_bank(bank).wave_banks]
        except KeyError:
            continue
        if "vo" not in banks:
            continue
        for _, (name, body, _, _) in sorted(cues.items()):
            if isinstance(body, dict):
                continue
            full = f"{bank}.{name}"
            asked = data.sound_stream.get(full.lower())
            cat = data.sound_cat.get(full.lower())
            if asked:
                out[full] = asked
            elif cat is not None and cat != "voiceover" and full.lower() not in hq:
                out[full] = None            # below: a stream of its own
            else:
                out[full] = SECOND_STREAM if full.lower() in hq else "vo"
    free = [s for s in SOUND_STREAMS if s not in out.values()] or list(SOUND_STREAMS)
    for k, full in enumerate(f for f, s in out.items() if s is None):
        out[full] = free[k % len(free)]
    return out


def streams_lua(data):
    """0.559: tFoundryCueStream, each new voice-bank cue's stream, for the
    voice log ("sound: leu.x playing (..., stream vo2)"); "" for none."""
    rows = []
    for full, st in sorted(cue_streams(data).items()):
        rows.append(f"['{full}'] = '{st}',")
        if full.lower() != full:
            rows.append(f"['{full.lower()}'] = '{st}',")
    if not rows:
        return ""
    return "-- 0.559: the voice stream of the mod's new voice-bank cues (vo; HQ lines vo2; long sounds vo3 to vo6), for the voice log\n" \
        "tFoundryCueStream = {\n" + "\n".join(rows) + "\n}\n"


def _register_stream(text, name, rel):
    """rsm_xbox.ini's text with `bank <name>\t<rel>` in [StreamingWaveBanks]
    (as it is if there)."""
    nl = "\r\n" if "\r\n" in text else "\n"
    lines = text.split(nl)
    try:
        at = next(i for i, l in enumerate(lines) if l.strip().lower() == "[streamingwavebanks]")
    except StopIteration:
        raise ValueError("rsm_xbox.ini has no [StreamingWaveBanks] section") from None
    end = at + 1
    while end < len(lines) and not lines[end].strip().startswith("["):
        if lines[end].split() [:2] == ["bank", name]:
            return text
        end += 1
    last = end
    while last > at + 1 and not lines[last - 1].strip():
        last -= 1
    lines.insert(last, f"bank {name}\t{rel}")
    return nl.join(lines)


# 0.541: the sound categories, by their index in a sound record (byte 10):
# every retail sound's matches its registry entry's "category". Voiceover
# lines stream from vo.xwb one at a time (the big mod's call to prayer, a son cue,
# was cut by a strike's radio line); the ambient streams are sfx_quiet/_loud.
CATEGORIES = {"music": 0, "voiceover": 1, "interface": 2, "sfx_quiet": 4, "sfx_loud": 5, "sfx_very_loud": 6,
              "sfx_extremely_loud": 7}


def _voice_here(data, full, voice):
    """Whether a new cue is a voice line: the copied entry's category, or
    its json's "category"."""
    cat = getattr(data, "sound_cat", {}).get(full.lower())
    return voice if cat is None else cat == "voiceover"


def _is_voice(kids, tag, entry):
    """Whether a registry sound entry is a voice line (category voiceover)."""
    body = next((b for t, b in kids if t == tag and _entry_name(b).lower() == entry.lower()), b"")
    return b"category\0voiceover\0" in body


def _copy_entry(kids, tag, old, new, wave=None, also=(), flat=False, volume=None, category=None):
    """A copy of a registry chunk renamed from old to new (and, for a sound,
    playing `wave` = (wave bank, index)); `also`: more (old, new) names in
    it to rename (a cue entry's sound entry). flat (0.530): positional 0 in
    its FLOT, so it plays at full volume wherever it's played from."""
    body = next((b for t, b in kids if t == tag and _entry_name(b).lower() == old.lower()), None)
    if body is None:
        raise ValueError(f"no {tag.decode()} entry for {old}")
    tree = ucfb.parse(ucfb.pack_chunk(tag, body))[0]

    def ser(c, parent, edit):
        if c.children:
            return ucfb.pack_chunk(c.tag, b"".join(ser(k, c.tag, edit) for k in c.children))
        if c.tag == b"FLOT" and flat and edit is not _same:
            return ucfb.pack_chunk(c.tag, _flat_flot(c.data, volume))
        if c.tag == b"STRG" and category and edit is not _same:
            d = edit(c.data, parent)
            d = (re.sub(rb"category\x00[^\x00]*\x00", b"category\x00%s\x00" % category.encode(), d)
                 if b"category\x00" in d else d + b"category\x00%s\x00" % category.encode())
            return ucfb.pack_chunk(c.tag, d)
        return ucfb.pack_chunk(c.tag, edit(c.data, parent))

    def _same(d, p):
        return d

    if ser(tree, None, _same) != ucfb.pack_chunk(tag, body):
        raise ValueError(f"the {tag.decode()} entry for {old} doesn't rebuild exactly")
    old_b, new_b = old.encode("latin-1"), new.encode("latin-1")

    def edit(d, parent):
        if parent == b"WAVE" and isinstance(wave, dict):
            # a copied sound: {(wave bank, old index): (new index, wave name)}
            m = re.match(rb"name\0[^\0]*\0bank\0([^\0]+)\0wave_entry_index\0(\d+)\0", d)
            hit = m and wave.get((m.group(1).decode("latin-1").lower(), int(m.group(2))))
            if hit:
                return b"name\0%s\0bank\0%s\0wave_entry_index\0%d\0" % (
                    hit[1].encode("latin-1"), m.group(1), hit[0]) + d[m.end():]
            return d
        if parent == b"WAVE" and wave:
            return b"name\0%s.%s\0bank\0%s\0wave_entry_index\0%d\0" % (
                wave[0].encode(), new_b.split(b".", 1)[1], wave[0].encode(), wave[1])
        d = d.replace(b"name\0" + old_b + b"\0", b"name\0" + new_b + b"\0")
        for o, n in also:
            d = d.replace(b"name\0" + o.encode("latin-1") + b"\0", b"name\0" + n.encode("latin-1") + b"\0")
        return d

    return ucfb.split(ser(tree, None, edit))[0][0]


def _add_copy(lib, data, bank, sb, kids, copy_, label, added, new_cues, new_kids, result):
    """A copied cue (new/<cue>.json "like"): its waves appended to their wave
    banks, its sound a copy of the cue's (every track) playing them, and its
    registry entries copies of the cue's (xcl_, and the sound entry it names,
    xsl_/xsh_, with those waves' WAVE records)."""
    cue, name = copy_["cue"], copy_["name"]
    remap, reg_map = {}, {}
    for i, (body, flabel) in sorted(copy_["files"].items()):
        wbank, old = copy_["waves"][i]
        e = lib.wave_bank(wbank).entries[old]
        try:
            wave = xwb.encode_like(e, body)
        except ValueError as err:
            raise ValueError(f"{flabel}: {err}") from err
        adds = added.setdefault(wbank.lower(), [])
        index = len(lib.wave_bank(wbank).entries) + len(adds)
        wname = f"{name}_{i + 1}"
        adds.append((e.format, wave, wname, e.flags))
        remap[(old, sb.wave_banks.index(wbank))] = index
        reg_map[(wbank.lower(), old)] = (index, f"{bank}.{wname}")
        ch, rate, _ = xwb.read_wav(body)
        if (ch, rate) != (e.channels, e.rate):
            result.warnings.append(f"{flabel}: converted from {ch} channel{'s' if ch != 1 else ''} at {rate} Hz "
                                   f"to the game's {e.channels} at {e.rate} Hz")
    cue_entry, full = f"{bank}.{cue.name}", f"{bank}.{name}"
    body = next((b for t, b in kids if t == b"xcl_" and _entry_name(b).lower() == cue_entry.lower()), None)
    if body is None:
        raise ValueError(f"{label}: the game registers no cue entry for {cue_entry}")
    sound_entry = _sound_ref(body)
    tag = next((t for t, b in kids if t in (b"xsl_", b"xsh_") and sound_entry
                and _entry_name(b).lower() == sound_entry.lower()), None)
    if tag is None:
        raise ValueError(f"{label}: no sound entry for {cue_entry} ({sound_entry})")
    other = [(sound_entry, full)] if sound_entry.lower() != cue_entry.lower() else []
    # 0.530: a voice line plays flat unless the mod asks for 3D ({"3d": true});
    # 0.531: one in a soldiers' or crowd's chatter bank stays 3D
    voice = _voice_here(data, full, _is_voice(kids, tag, sound_entry))
    flat = _plays_flat(data, bank, full, voice)
    volume = data.sound_level.get(full.lower()) if flat else None
    cat = data.sound_cat.get(full.lower())
    # 0.540: a flat one's sound isn't 3D in the bank either (retail: 3D there exactly when positional 1)
    new_cues.append((name, remap, None, cue.sound, {"flat": flat, "volume": volume,
                                                     "category": CATEGORIES.get(cat)}))
    new_kids.append(_copy_entry(kids, b"xcl_", cue_entry, full, also=other, flat=flat))
    new_kids.append(_copy_entry(kids, tag, sound_entry, full, reg_map, flat=flat, volume=volume, category=cat))
    data.sound_flat[full.lower()] = ("flat" if voice else "flat sound") if flat else "3d" if voice else ""
    shared = len(copy_["waves"]) - len(copy_["files"])
    result.changes.append(f"sound {bank}.{name}: {len(copy_['files'])} of {bank}.{cue.name}'s "
                          f"{len(copy_['waves'])} waves its own" + (f", {shared} shared with it" if shared else ""))


def finish(data, result):
    """Write every sound change into data.files: new cues into their sound
    banks and the registry, and wave banks with replaced or added waves."""
    if getattr(data, "sound_library", None) is None:
        return
    lib = data.sound_library
    prepare(data, result)
    total = sum(len(c) for c in data.sound_new.values())
    if GAME_CUES + total > CUE_TABLE - CUE_ROOM:
        raise ValueError(f"the mod adds {total} new sound cues; the game's cue table holds {CUE_TABLE}, "
                         f"{GAME_CUES} of them the game's: keep a mod's new cues under "
                         f"{CUE_TABLE - CUE_ROOM - GAME_CUES}")
    added = {}                  # wave bank -> [(format, data, name)]
    streams = cue_streams(data)
    beside = {}                 # stream -> its cues, for each stream beside vo
    for bank, cues in sorted(data.sound_new.items()):
        sb = lib.sound_bank(bank)
        bank_bytes = lib.sound_paths[bank].read_bytes()
        extra_index = {}        # stream -> its index in this sound bank's names
        a, r, kids, pad = _registry(data, bank)
        simple = any(not isinstance(body, dict) for _, body, _, _ in cues.values())
        if simple:
            template, tag, sound_entry = _template(lib, bank, kids)
            wbank, windex = sb.sounds[template.sound].waves[0]
            e = lib.wave_bank(wbank).entries[windex]
            cue_entry = f"{bank}.{template.name}"
            voice = _is_voice(kids, tag, sound_entry)
        new_cues, new_kids = [], []
        for name, body, _, label in cues.values():
            if isinstance(body, dict):
                _add_copy(lib, data, bank, sb, kids, body, label, added, new_cues, new_kids, result)
                continue
            try:
                wave = xwb.encode_like(e, body)
            except ValueError as err:
                raise ValueError(f"{label}: {err}") from err
            full = f"{bank}.{name}"
            plays_from = wbank
            if wbank.lower() == "vo" and streams.get(full) in EXTRA_STREAMS:
                # 0.559: its wave in a stream beside vo (vo2.xwb and on)
                plays_from = streams[full]
                if plays_from not in extra_index:
                    bank_bytes, extra_index[plays_from] = xsb.add_wave_bank(bank_bytes, plays_from)
                adds = added.setdefault(plays_from, [])
                index, bank_index = len(adds), extra_index[plays_from]
                beside.setdefault(plays_from, []).append(full)
            else:
                adds = added.setdefault(wbank.lower(), [])
                index, bank_index = len(lib.wave_bank(wbank).entries) + len(adds), sb.wave_banks.index(wbank)
            adds.append((e.format, wave, name, e.flags))
            other = [(sound_entry, full)] if sound_entry.lower() != cue_entry.lower() else []
            here = _voice_here(data, full, voice)
            flat = _plays_flat(data, bank, full, here)
            volume = data.sound_level.get(full.lower()) if flat else None
            cat = data.sound_cat.get(full.lower())
            new_cues.append((name, index, bank_index, template.sound,
                             {"flat": flat, "volume": volume, "category": CATEGORIES.get(cat)}))
            new_kids.append(_copy_entry(kids, b"xcl_", cue_entry, full, also=other, flat=flat))
            new_kids.append(_copy_entry(kids, tag, sound_entry, full,
                                        (plays_from, index),
                                        flat=flat, volume=volume,
                                        category=cat))
            data.sound_flat[full.lower()] = ("flat" if here else "flat sound") if flat else "3d" if here else ""
            ch, rate, _ = xwb.read_wav(body)
            if (ch, rate) != (e.channels, e.rate):
                result.warnings.append(f"{label}: converted from {ch} channel{'s' if ch != 1 else ''} at {rate} Hz "
                                       f"to the bank's {e.channels} at {e.rate} Hz")
        path = lib.sound_paths[bank]
        data.files[lib.rel(path)] = xsb.add_cues(bank_bytes, new_cues)
        body = ucfb.pack_chunk(b"ucfb", ucfb.pack_children(kids + new_kids, pad[1]), pad[0])
        data.set(a, r, body)
        if not simple:
            result.changes.append(f"sound bank {bank}: {len(new_cues)} new cue{'s' if len(new_cues) != 1 else ''} "
                                  f"(copies), registered in {a}")
            continue
        entry = next(b for t, b in kids if t == tag and _entry_name(b).lower() == sound_entry.lower())
        kind = sb.sounds[template.sound].kind
        three_d = tag == b"xsh_" and b"positional\x000\x00" not in entry
        result.changes.append(f"sound bank {bank}: {len(new_cues)} new cue{'s' if len(new_cues) != 1 else ''} "
                              f"(settings from {template.name}"
                              + (", 3D: fades with distance" if three_d and (not voice or bank.lower() in CROWD_BANKS)
                                 else ", voice lines played flat (heard wherever they're played; {\"3d\": true} keeps "
                                 "one 3D)" if three_d else "")
                              + (", looped whole" if kind == "tracks" else "") + f"), registered in {a}")
    by_bank = {}
    for (bank, index), (body, _, label) in data.sound_waves.items():
        by_bank.setdefault(bank.lower(), {})[index] = (body, label)
    for stream in EXTRA_STREAMS:
        if added.get(stream):
            _write_stream(data, lib, stream, added.pop(stream), beside[stream], result)
    for bank in sorted(set(by_bank) | set(added)):
        waves = by_bank.get(bank, {})
        wb = lib.wave_bank(bank)
        replace = {}
        for index, (body, label) in waves.items():
            e = wb.entries[index]
            if same_as_game(lib, bank, index, body):
                continue
            try:
                replace[index] = xwb.encode_like(e, body)
            except ValueError as err:
                raise ValueError(f"{label}: {err}") from err
            ch, rate, _ = xwb.read_wav(body)
            if (ch, rate) != (e.channels, e.rate):
                result.warnings.append(f"{label}: converted from {ch} channel{'s' if ch != 1 else ''} at {rate} Hz "
                                       f"to the game's {e.channels} at {e.rate} Hz")
        new = added.get(bank, [])
        if not replace and not new:
            result.changes.append(f"wave bank {bank}: unchanged (the sounds are the game's own)")
            continue
        data.files[lib.rel(lib.wave_paths[bank])] = xwb.rebuild(wb, replace, new)
        parts = [f"{len(replace)} wave{'s' if len(replace) != 1 else ''} replaced"] if replace else []
        parts += [f"{len(new)} wave{'s' if len(new) != 1 else ''} added"] if new else []
        result.changes.append(f"wave bank {bank}: " + ", ".join(parts))
    _check_reachable(data, lib, result)


def _write_stream(data, lib, stream, waves, cues, result):
    """0.559: vo2.xwb (0.615: to vo6.xwb) beside vo.xwb with that stream's waves, and
    rsm_xbox.ini registering it as a streamed bank."""
    vo_path = lib.wave_paths["vo"]
    path = vo_path.parent / f"{stream}.xwb"
    body = xwb.new_like(lib.wave_bank("vo"), stream, waves)
    data.files[lib.rel(path)] = body
    lib.wave_paths[stream] = path
    ini = "rsm_xbox.ini"
    if ini in data.files:
        text = data.files[ini].decode("latin-1")
    elif (data.dir.parent / ini).exists():
        text = (data.dir.parent / ini).read_bytes().decode("latin-1")
    else:
        raise ValueError("a stream beside vo: the game has no rsm_xbox.ini beside DATAxbox")
    rel = "dataxbox/" + path.relative_to(lib.dir).as_posix().lower()
    data.files[ini] = _register_stream(text, stream, rel).encode("latin-1")
    shown = sorted(cues)
    result.changes.append(f"voice streams: {len(cues)} new cue{'s' if len(cues) != 1 else ''} on "
                          f"{'the second voice stream, ' if stream == SECOND_STREAM else 'a sound stream, '}{stream} ({rel}, {len(body) // 1024} KB, registered in rsm_xbox.ini's "
                          "[StreamingWaveBanks]): it plays beside vo's line instead of cutting it or waiting; "
                          "radio and mission lines stay on vo: " + ", ".join(shown[:40])
                          + (f" and {len(shown) - 40} more" if len(shown) > 40 else ""))


def _check_reachable(data, lib, result):
    """0.530: every new cue, read back from what the build wrote: its sound
    bank names it, its sound's waves are in a wave bank the game loads
    (rsm_xbox.ini) and within that bank as built, and the registry lists its
    cue entry. A cue that can't reach its wave fails the build."""
    if not data.sound_new:
        return
    wave_counts, bad, n = {}, [], 0

    def waves_in(wbank):
        key = wbank.lower()
        if key not in wave_counts:
            path = lib.wave_paths.get(key)
            if path is None:
                wave_counts[key] = None
            else:
                body = data.files.get(lib.rel(path))
                wave_counts[key] = len((xwb.parse(body) if body is not None else lib.wave_bank(key)).entries)
        return wave_counts[key]
    for bank, cues in sorted(data.sound_new.items()):
        path = lib.sound_paths[bank]
        sb = xsb.parse(data.files.get(lib.rel(path)) or path.read_bytes())
        _, _, kids, _ = _registry(data, bank)
        listed = {_entry_name(b).lower() for t, b in kids if t == b"xcl_"}
        for name, _, _, label in cues.values():
            n += 1
            cue = sb.cue(name)
            if cue is None:
                bad.append(f"{label}: {bank}.{name} isn't in the built sound bank")
                continue
            waves = sb.cue_waves(cue)
            if not waves:
                bad.append(f"{label}: {bank}.{name} plays no wave")
            for wbank, index in waves:
                count = waves_in(wbank)
                if count is None:
                    bad.append(f"{label}: {bank}.{name} plays wave bank {wbank}, which the game doesn't load")
                elif index >= count:
                    bad.append(f"{label}: {bank}.{name} plays wave {index} of {wbank}, which has {count}")
            if f"{bank}.{name}".lower() not in listed:
                bad.append(f"{label}: the game's registry doesn't list {bank}.{name}")
    if bad:
        raise ValueError("new sound cues that can't reach their waves in game: " + "; ".join(bad[:8])
                         + (f"; and {len(bad) - 8} more" if len(bad) > 8 else ""))
    flat = sum(1 for v in data.sound_flat.values() if v == "flat")
    result.changes.append(f"sound check: all {n} new cue{'s' if n != 1 else ''} reach their waves in game "
                          f"({flat} voice line{'s' if flat != 1 else ''} played flat)")
    # 0.531: how each bank's new voice lines play
    split = {}
    for full, how in data.sound_flat.items():
        if how:
            c = split.setdefault(full.partition(".")[0], {})
            c[how] = c.get(how, 0) + 1
    for bank, c in sorted(split.items()):
        parts = []
        if c.get("3d"):
            parts.append(f"{c['3d']} 3D, " + ("from soldiers and crowds (spoken where they stand)" if bank in CROWD_BANKS
                                              else "as their json asks"))
        if c.get("flat"):
            parts.append(f"{c['flat']} flat, " + ("as their json asks" if bank in CROWD_BANKS
                                                 else "leaders', radio and HQ lines (heard wherever they're played)"))
        total = c.get("3d", 0) + c.get("flat", 0)
        if total:
            result.changes.append(f"sound bank {bank}: {total} new voice line{'s' if total != 1 else ''}: " + "; ".join(parts))
        # 0.543: and its new sounds that aren't voice lines, played flat ({"category", "3d": false})
        if c.get("flat sound"):
            one = c["flat sound"] == 1
            result.changes.append(f"sound bank {bank}: {c['flat sound']} new sound{'' if one else 's'} "
                                  + ("that isn't a voice line (its \"category\"), played flat as its json asks"
                                     if one else "that aren't voice lines (their \"category\"), played flat as "
                                     "their json asks") + ", not levelled as radio")


def chatter_events(data_dir):
    """The game's speech events: what the AI, support pilots, the press and
    the hero say when something happens. assets.dsk's effects table holds an
    entry per event (chat_<code>: category, priority, cooldown) with one cue
    per voice: a key for each voice code (ASO, NKS, CV1...), the cue it plays
    (aso.541403aso). A character's voice code is its template's audioSet
    (the engine keeps its name hash: 0x25B1B, 0x3F6E8). Returns (events,
    voices): events [{"event", "category", "priority", "cooldown", "cues":
    {code: cue}}] in table order; voices {code: [templates with that audioSet]}."""
    from pathlib import Path as _P
    from . import modbuild
    from .hashing import name_hash
    data = modbuild._Data(_P(data_dir))
    hit = [(a, r) for a, r in data.records(name_hash("effects"), ("assets.dsk",)) if r.key == name_hash("effects")]
    if not hit:
        raise ValueError("the game data has no effects table")
    events = []
    for c in ucfb.parse(data.current(*hit[0]))[0].children:
        kids = {k.tag: modbuild._fx_pairs(k.data) for k in c.children if k.tag in (b"INFO", b"STRG", b"FLOT")}
        info, strg, flot = dict(kids.get(b"INFO", [])), kids.get(b"STRG", []), dict(kids.get(b"FLOT", []))
        name = info.get("name", "")
        category = dict(strg).get("category", "")
        if not category.startswith("chatter_event"):
            continue
        events.append({"event": name, "category": category,
                       "priority": float(flot.get("priority", 0)), "cooldown": float(flot.get("cooldown", 0)),
                       "cues": {k: v for k, v in strg if k != "category"}})
    by_name, _ = modbuild._world_index(data, [data.archive(n) for n in modbuild.ARCHIVES if (data.dir / n).exists()])
    voices = {}
    for name, objs in by_name.items():
        if not name.startswith("template_"):
            continue
        for k, v in objs[0]["properties"]:
            if str(k).lower() == "audioset" and v:
                voices.setdefault(str(v).upper(), []).append(objs[0]["name"])
    return events, {k: sorted(v) for k, v in sorted(voices.items())}


def chatter_rows(lib, events):
    """events as rows for a sheet: event, category, priority, cooldown,
    voice, cue, how many waves it picks from, their seconds."""
    rows = []
    for e in events:
        for code, cue in e["cues"].items():
            bank, _, name = cue.partition(".")
            waves, secs = [], []
            try:
                sb = lib.sound_bank(bank)
                c = sb.cue(name)
                waves = sb.cue_waves(c) if c else []
                secs = [lib.wave_bank(b).entries[i].seconds for b, i in waves]
            except KeyError:
                c = None
            rows.append({"event": e["event"], "category": e["category"], "priority": e["priority"],
                         "cooldown": e["cooldown"], "voice": code, "cue": cue,
                         "waves": len(waves) if c else "", "seconds": " ".join(f"{x:.1f}" for x in secs)})
    return rows
