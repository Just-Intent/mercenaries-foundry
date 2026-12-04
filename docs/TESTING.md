# How Foundry is checked

Foundry is developed with heavy AI assistance. That makes checking matter more, not less: a claim about how the game works is only as good as the evidence behind it. This page says what evidence Foundry uses, what each kind proves, and what still needs players.

## The five levels

From cheapest to most convincing:

| Level | What it proves | What it can't prove |
|---|---|---|
| **1. Unit tests** (`tests/`, about 670) | The toolkit reads and writes each format the way it's meant to, and every check and generator behaves on known input | That the game agrees |
| **2. Round trips against the game's own files** (`verify`) | Every record Foundry can decode in the retail archives encodes back byte for byte. Every archive a build writes is decoded and checked again before it's used. | That a *changed* record does what we expect in game |
| **3. Script checks** (`luacheck.py`) | Every Lua script a mod adds or the build generates compiles as the game's Lua 5.0 compiles it, and calls only functions the game has. 207 of the 208 retail scripts pass the same checker. | How a script behaves at run time |
| **4. A stand-in for the game** (`mod test-contracts`, `mod sim`) | Every contract in a built mod is played through, won and lost, against a stand-in engine. For a new map, its scripts also run through trips there and back, saves and reloads. | AI, physics, memory and the game's own crashes |
| **5. Playing it** | It works in the real game | Only the case that was played |

Each build runs levels 2 and 3 itself, and the launcher's build runs them before every modded launch. A build also flags what has crashed or frozen the game before (see [Crash risks](#crash-risks)).

## Where findings come from

Everything Foundry knows about the game's formats and engine comes from:
- the retail data;
- the retail code, with the addresses cited;
- a live test;
- or it's marked as inferred.

The leaked source code is never used ([PROVENANCE.md](PROVENANCE.md)). The [function map](FUNCTION_MAP.md) records how each named engine function was identified, and [formats/dsk.md](formats/dsk.md) says how each format field was established.

## What's been seen in game

[STATUS.md](STATUS.md), the changelog, says for every change how it was checked:
- "Tested in game", with the date, when it was played;
- "Not tested in game" or "not seen in game" when it wasn't.

At 0.448 it has about 430 entries:
- about 70 record in-game tests;
- about 50 say plainly that the change wasn't seen in game;
- the rest are toolkit or editor changes, checked at levels 1 to 4.

Most of the in-game testing so far comes from one large total-conversion mod. Its playtests have found most of the limits listed below.

**You can help most by playing.** If a feature you use says "not tested in game", try it and tell us on the issue tracker or Discord. A confirmation moves it to "tested", with your name on it.

## Crash risks

The game has fixed room for some things. Going past it crashes or freezes the game, often far from the cause. Each limit below was found in a playtest:

| Limit | What happens past it |
|---|---|
| 16,384 world objects | Objects crowd each other out |
| about 128 KB of geometry per model | The game waits forever for memory as the model streams in |
| about 512 KB per texture | The same |
| about 14 MB of textures listed by a new map | The same |
| 2,047 paths per map, mission layers included | The map hangs while loading |
| 1,024 traffic routes | Routes past that get no traffic |
| 64 contracts in all | The game hangs before the menu |
| an animation table not loaded by its object's layer, or made for another skeleton | Memory is overwritten when the character wakes, and the game crashes later |

How the build handles them:
- **Refused:** what always breaks, such as too many paths or contracts, or a missing model.
- **Flagged as a risk:** what breaks only sometimes. A modded launch then asks before starting the game.

The editor's **Limits** panel shows how close a mod is.

## Running the checks yourself

```bash
python -m unittest discover -s tests -t .                 # level 1, no game data needed
python -m mercfoundry verify game_files/DATAxbox         # level 2 on your own game files
python -m mercfoundry mod build my_mod --data game_files/DATAxbox --out build/my_mod
python -m mercfoundry mod sim build/my_mod --map my_map   # level 4, for a mod with a new map
python -m mercfoundry mod test-contracts build/my_mod --retail game_files/DATAxbox
```

GitHub runs level 1 on every push and pull request, on Windows with Python 3.10 and 3.12 (see the badge on the [README](../README.md)).
