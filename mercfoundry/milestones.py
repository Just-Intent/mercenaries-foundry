"""Milestones (0.625): a name that counts as done once enough of a list of
contracts are, for whatever waits for a contract. mod.json:

    "milestones": {"act2": {"any": ["sw_allies22", "sw_china23", "sw_sk24"], "count": 2}}

It's kept as a contract's completion is (scribble foundry_done_<name>), so
every "after", "until" and "requires", and a script's own look at that value,
takes one as it takes a contract's id. Counted again as each new map loads
and as a contract ends, so a save made before the mod had the milestone, or
before its list changed, is right too."""
import json
import re
from pathlib import Path

NAME_MAX = 32       # the port's loading pictures read names of up to 39


def _lua(s):
    return "'" + s + "'"        # names and ids: letters, digits and _


def parse(where, spec, contracts):
    """mod.json's "milestones" as {name: (contract ids, count)}. contracts:
    the ids of every contract in the build."""
    if spec is None:
        return {}
    if not isinstance(spec, dict):
        raise ValueError(f"{where}: \"milestones\" is {{name: {{\"any\": [contract ids], \"count\": n}}, ...}}")
    out = {}
    for name, m in spec.items():
        w = f"{where}: milestone {name!r}"
        low = name.lower()
        if not re.fullmatch(r"[a-z0-9_]+", low) or len(low) > NAME_MAX:
            raise ValueError(f"{w}: a name is letters, digits and _, {NAME_MAX} at most")
        if low in contracts:
            raise ValueError(f"{w}: a contract has that id")
        if low in out:
            raise ValueError(f"{w}: named twice")
        if not isinstance(m, dict) or set(m) - {"any", "count", "note"}:
            raise ValueError(f"{w} is {{\"any\": [contract ids], \"count\": n}}")
        ids = m.get("any")
        if not isinstance(ids, list) or not ids or not all(isinstance(i, str) for i in ids):
            raise ValueError(f"{w}: \"any\" is a list of contract ids")
        ids = [i.lower() for i in ids]
        twice = sorted({i for i in ids if ids.count(i) > 1})
        if twice:
            raise ValueError(f"{w}: {', '.join(twice)} is in \"any\" twice")
        gone = [i for i in ids if i not in contracts]
        if gone:
            raise ValueError(f"{w}: the mod has no contract {', '.join(gone)} (missions/<id>.json)")
        n = m.get("count", 1)
        if isinstance(n, bool) or not isinstance(n, int) or not 1 <= n <= len(ids):
            raise ValueError(f"{w}: \"count\" is how many of them, 1 to {len(ids)}")
        out[low] = (ids, n)
    return out


def contract_ids(projects):
    return {f.stem.lower() for p in projects for f in (Path(p) / "missions").glob("*.json")}


def load(projects):
    """Every mod's milestones, checked."""
    contracts, out = contract_ids(projects), {}
    for p in projects:
        f = Path(p) / "mod.json"
        if not f.is_file():
            continue
        for name, m in parse(f"{Path(p).name}/mod.json", json.loads(f.read_text(encoding="utf-8")).get("milestones"),
                             contracts).items():
            if name in out and out[name] != m:
                raise ValueError(f"{Path(p).name}/mod.json: another mod has a milestone {name!r} of its own")
            out[name] = m
    return out


def script(milestones):
    """Lua: foundry_Milestones(), which counts each and keeps or clears it."""
    if not milestones:
        return ""
    rows = ",\n".join(f"{{ name = {_lua(n)}, count = {c}, any = {{ {', '.join(map(_lua, ids))} }} }}"
                      for n, (ids, c) in sorted(milestones.items()))
    return f"""-- mod.json "milestones": done once enough of their contracts are
tFoundryMilestones = {{
{rows}
}}
function foundry_Milestones()
for i, m in tFoundryMilestones do
local n = 0
for k, id in m.any do
if Utility_ReadNumberFromScribbleMemory('foundry_done_' .. id) then n = n + 1 end
end
local key = 'foundry_done_' .. m.name
local had = Utility_ReadNumberFromScribbleMemory(key)
if n >= m.count and not had then
Utility_WriteNumberToScribbleMemory(key, 1)
if Foundry_Log then Foundry_Log('milestone ' .. m.name .. ': done (' .. n .. ' of its contracts, ' .. m.count .. ' needed)') end
elseif n < m.count and had then
Utility_EraseValueFromScribbleMemory(key)
if Foundry_Log then Foundry_Log('milestone ' .. m.name .. ': not done (' .. n .. ' of its contracts, ' .. m.count .. ' needed)') end
end
end
end
"""
