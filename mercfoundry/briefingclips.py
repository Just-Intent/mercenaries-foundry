"""The game's HQ briefing clips, by skeleton (0.459).

Retail's briefings load their animations with the briefing layers' load lists
([animation]): <faction>_briefing (the room's props, the boss's and starter's
idles and fidgets, the chair), ch<n>_<faction>_briefing and
<map>_<faction><n>_briefing (each contract's talking clips: sw_allies01_
body01_boss). A clip drives joints by name, so it plays on a character whose
skeleton has every joint it moves; clips are grouped here by the joints they
move ("skeletons"), and checked against given models (fits).

    python -m mercfoundry briefing-clips DATAxbox [--model nk_hum_civilian02 ...] [-o clips.json]
"""

import hashlib

from . import animation, model as mdl
from .hashing import name_hash

FACTIONS = ("allies", "china", "mafia", "sk")
MAPS = ("sw", "nw", "swn", "e3n", "e3s", "shl")
LIST = name_hash("list")


def layer_names():
    """Every briefing layer name retail could use."""
    names = []
    for f in FACTIONS:
        names.append(f"{f}_briefing")
        names += [f"ch{c}_{f}_briefing" for c in range(1, 8)]
        names += [f"{m}_{f}{n}_briefing" for m in MAPS for n in range(0, 40)]
    return names


def _record(archives, key, kind):
    for a in archives:
        for r in a.records:
            if r.key == key and r.kind == kind:
                return a.read(r)
    return None


def clips_of_list(text):
    """The [animation] entries of a load list's text."""
    out, on = [], False
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("["):
            on = s.lower() == "[animation]"
            continue
        if on and s.lower().startswith("load "):
            out.append(s[5:].strip())
    return out


def survey(archives, models=()):
    """{"layers": {layer: [{clip, seconds, skeleton, fits}]}, "skeletons":
    {id: {joints, names}}, "models": {model: joint count}}."""
    fits_of = {}
    for m in models:
        body = _record(archives, name_hash(m), mdl.MODEL)
        if body is None:
            raise ValueError(f"no model named {m!r} in the game's data")
        fits_of[m] = {j.name.lower() for j in mdl.skeleton(body)}
    keys = {name_hash(n): n for n in layer_names()}
    lists = {}
    for a in archives:
        for r in a.records:
            if r.kind == LIST and r.key in keys and keys[r.key] not in lists:
                lists[keys[r.key]] = clips_of_list(a.read(r).decode("latin-1"))
    skeletons, layers, seen = {}, {}, {}
    for layer in sorted(lists):
        rows = []
        for clip in lists[layer]:
            if clip.lower() not in seen:
                try:
                    anim = animation.decode(animation.find(archives, clip))
                except (KeyError, ValueError, IndexError):
                    seen[clip.lower()] = None
                else:
                    joints = tuple(t.joint for t in anim.tracks)
                    sid = hashlib.sha1("|".join(joints).lower().encode()).hexdigest()[:8]
                    skeletons.setdefault(sid, {"joints": len(joints), "names": list(joints)})
                    low = {j.lower() for j in joints}
                    seen[clip.lower()] = {"clip": clip, "seconds": round(anim.duration, 2), "skeleton": sid,
                                          "fits": sorted(m for m, have in fits_of.items() if low <= have)}
            if seen[clip.lower()]:
                rows.append(seen[clip.lower()])
        if rows:
            layers[layer] = rows
    return {"layers": layers, "skeletons": skeletons, "models": {m: len(j) for m, j in fits_of.items()}}
