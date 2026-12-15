"""Loudness of voice lines (0.540), and the steps that level them.

Gaza's mission radio was heard but too quiet under the game's other sounds.
Its takes were louder than retail's, but full-range: a third of their energy
under 300 Hz, where explosions and music cover it. Retail's radio (Fiona,
fio) is band-limited, about 5% under 300 Hz. So loudness is measured as
people hear it, ITU-R BS.1770 (LUFS: K-weighted, gated), not as peak or plain
RMS, and a line can be given retail's radio sound (radio_filter).

Pure Python (the toolkit has no numpy): K-weighting is two biquads, run over
16-bit PCM at the wave's own rate.
"""
import array
import math
import struct

# Retail radio's level (0.540), as played: lufs() of each of Fiona's (fio)
# lines plus its cue's volume (most are -3 dB), the median over every third
# of her 1,334 lines (445; 80% of them within 2 dB of it).
# tests/test_loudness.py measures it again when the game's files are here.
RADIO_LUFS = -18.8
# 0.577: a mod's own voice lines, by default: retail radio's level was too
# quiet over the game's other sounds (Gaza: "very hard to hear"); a mod's
# voice.json "lufs" sets its own
MOD_VOICE_LUFS = -15.0


def _biquad(x, b, a):
    b0, b1, b2 = b
    _, a1, a2 = a
    out = array.array("d", bytes(8 * len(x)))
    x1 = x2 = y1 = y2 = 0.0
    for i, v in enumerate(x):
        y = b0 * v + b1 * x1 + b2 * x2 - a1 * y1 - a2 * y2
        x2, x1, y2, y1 = x1, v, y1, y
        out[i] = y
    return out


def _shelf(rate):
    """BS.1770's pre-filter (a +4 dB high shelf near 1.5 kHz) at any rate."""
    g, q, fc = 3.999843853973347, 0.7071752369554196, 1681.974450955533
    k = math.tan(math.pi * fc / rate)
    vh = 10 ** (g / 20)
    vb = vh ** 0.4996667741545416
    a0 = 1 + k / q + k * k
    b = ((vh + vb * k / q + k * k) / a0, 2 * (k * k - vh) / a0, (vh - vb * k / q + k * k) / a0)
    a = (1.0, 2 * (k * k - 1) / a0, (1 - k / q + k * k) / a0)
    return b, a


def _highpass(rate, fc=38.13547087602444, q=0.5003270373238773):
    """A second-order high pass (BS.1770's RLB filter at its own fc and q)."""
    k = math.tan(math.pi * fc / rate)
    a0 = 1 + k / q + k * k
    b = (1.0, -2.0, 1.0)
    a = (1.0, 2 * (k * k - 1) / a0, (1 - k / q + k * k) / a0)
    return b, a


def _lowpass(rate, fc, q=0.7071067811865476):
    k = math.tan(math.pi * fc / rate)
    a0 = 1 + k / q + k * k
    b = (k * k / a0, 2 * k * k / a0, k * k / a0)
    a = (1.0, 2 * (k * k - 1) / a0, (1 - k / q + k * k) / a0)
    return b, a


def _bhp(rate, fc, q=0.7071067811865476):
    """A Butterworth-style second-order high pass with unity passband gain."""
    k = math.tan(math.pi * fc / rate)
    a0 = 1 + k / q + k * k
    b = (1 / a0, -2 / a0, 1 / a0)
    a = (1.0, 2 * (k * k - 1) / a0, (1 - k / q + k * k) / a0)
    return b, a


def samples(pcm, channels):
    """16-bit PCM as floats in -1..1, channels mixed to one (as the game's
    mono voice banks play them)."""
    a = array.array("h")
    a.frombytes(pcm[:len(pcm) // 2 * 2])
    if channels == 1:
        return array.array("d", (v / 32768.0 for v in a))
    return array.array("d", (sum(a[i:i + channels]) / (32768.0 * channels) for i in range(0, len(a), channels)))


def lufs(x, rate):
    """Integrated loudness (LUFS) of mono samples: K-weighted, 400 ms blocks
    (75% overlap), gated at -70 LUFS then 10 LU under the mean. None when
    it's silent or shorter than a block."""
    b, a = _shelf(rate)
    y = _biquad(x, b, a)
    b, a = _highpass(rate)
    y = _biquad(y, b, a)
    block, step = int(0.4 * rate), int(0.1 * rate)
    if len(y) < block or not block:
        return None
    sq = array.array("d", (v * v for v in y))
    run = [0.0]
    for v in sq:
        run.append(run[-1] + v)
    z = [(run[i + block] - run[i]) / block for i in range(0, len(y) - block + 1, step)]
    loud = [p for p in z if p > 0 and -0.691 + 10 * math.log10(p) > -70]
    if not loud:
        return None
    gate = -0.691 + 10 * math.log10(sum(loud) / len(loud)) - 10
    kept = [p for p in loud if -0.691 + 10 * math.log10(p) > gate]
    return -0.691 + 10 * math.log10(sum(kept) / len(kept))


def peak_db(x):
    p = max((abs(v) for v in x), default=0.0)
    return 20 * math.log10(p) if p > 0 else -120.0


def radio_filter(x, rate):
    """Retail's radio sound: band-limited as Fiona's lines are (a 24 dB/octave
    high pass at 300 Hz, a 12 dB/octave low pass at 4.5 kHz)."""
    for b, a in (_bhp(rate, 300), _bhp(rate, 300), _lowpass(rate, min(4500, rate * 0.45))):
        x = _biquad(x, b, a)
    return x


def to_pcm(x, gain=1.0):
    """Floats back to 16-bit PCM (clipped at full scale)."""
    out = array.array("h", bytes(2 * len(x)))
    for i, v in enumerate(x):
        s = int(round(v * gain * 32768))
        out[i] = 32767 if s > 32767 else -32768 if s < -32768 else s
    return out.tobytes()


def wav(pcm, rate):
    """A mono 16-bit .wav."""
    return (b"RIFF" + struct.pack("<I", 36 + len(pcm)) + b"WAVEfmt " +
            struct.pack("<IHHIIHH", 16, 1, 1, rate, rate * 2, 2, 16) + b"data" + struct.pack("<I", len(pcm)) + pcm)


def level(x, rate, target=RADIO_LUFS, ceiling=-1.0):
    """How to play mono samples at `target` LUFS: (cue dB, wave gain dB, its
    loudness). The cue's volume can only cut (0 dB at most, in the bank's
    1/6 dB steps), so a quiet take is raised in the wave itself, up to a
    peak at `ceiling` dBFS; what's still missing stays missing (the line
    plays quieter than the target). None for a silent take."""
    have = lufs(x, rate)
    if have is None:
        return None
    want = target - have
    if want <= 0:
        return round(want * 6) / 6, 0.0, have
    raise_by = min(want, ceiling - peak_db(x))
    return 0.0, max(0.0, raise_by), have
