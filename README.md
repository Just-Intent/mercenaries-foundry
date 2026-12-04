# Mercenaries Foundry

[![tests](https://github.com/Just-Intent/mercenaries-foundry/actions/workflows/tests.yml/badge.svg)](https://github.com/Just-Intent/mercenaries-foundry/actions/workflows/tests.yml)

**Modding tools for *Mercenaries: Playground of Destruction* (2005), on top of the [Mercenaries Recompiled](https://github.com/KraftMacAndChee/Mercenaries-Recompiled) PC port.**

Foundry opens the game up for modding. It reads and writes the game's archives, scripts, world layers, text, models, textures, animations, sounds and terrain. It has a visual editor in your browser, makes new contracts and new maps, and adds a plugin interface and in-game developer console to the port. Mods are shared as small source folders and built on each player's PC from their own copy of the game, so no game data ever changes hands.

> No game data is included. You need your own **USA retail Xbox** copy of Mercenaries as an ISO (a PS2 disc won't do). See [docs/PROVENANCE.md](docs/PROVENANCE.md) for the project's clean-room rules.

## Download

Get the latest **`Mercenaries-Foundry-<version>-win64.zip`** from [Releases](https://github.com/Just-Intent/mercenaries-foundry/releases/latest). It's a complete package for Windows 10/11 x64:

- the Mercenaries Recompiled launcher and a game exe built with Foundry's port patches (plugins, hooks, script commands, the mod sync hook);
- the Foundry toolkit, with Python included (nothing to install);
- the Foundry editor;
- the Foundry Console plugin;
- an example mod.

### Getting started

1. Unzip it anywhere you can write to (not `Program Files`).
2. Run `Mercenaries Recompiled.exe` and pick your Mercenaries ISO. It extracts and checks the game data once.
3. Choose **Launch Modded**. **F7** opens Foundry Console's window and **F8** its in-game panel: an object inspector, spawning any of the game's templates by name, and a Lua line.
4. Run **`Foundry Editor.cmd`** to make mods. The editor is a page in your browser, served from your own PC.

**New to modding? [Your first mod](docs/FIRST_MOD.md)** takes about ten minutes: park an Apache outside the Allied HQ, then fly it in the game.

If Windows refuses to start the game, Smart App Control or antivirus blocked the unsigned exe. This is the same for the upstream port.

## What you can do

- **Edit the world in 3D** with the [editor](docs/EDITOR.md):
  - move, copy and remove objects; reshape and paint terrain; lay and edit roads;
  - draw patrol paths and trigger zones; place squads;
  - with the game running and Foundry Console on, see your edits live in game.
- **Make contracts**: objectives (destroy, defend, escort, deliver, collect, subdue, verify, hold a zone, morale and more), waves, radio lines, fail conditions, mails and payouts, written as Lua for you. See [docs/ENCOUNTERS.md](docs/ENCOUNTERS.md).
- **Make new maps**: a copy of a game map under a new name, with its own terrain, sky and weather, HQs, shops, Deck of 52, traffic and challenges.
- **Replace or add assets**:
  - models (OBJ and glTF, from and back to Blender), textures (PNG), animations (glTF clips);
  - sounds (WAV), text and mails;
  - vehicle handling, sky and weather, the game's config files.
- **Script the game**: edit or add Lua scripts. Every script is checked as the game's Lua 5.0 compiles it, with warnings for calls the game doesn't have.
- **Extend the engine**: [plugins](docs/PLUGINS.md) call game functions, hook them, add Lua commands and draw overlays. The [function map](docs/FUNCTION_MAP.md) names the engine code behind every script command.
- **Share mods safely**: `mod pack` turns edits of game files into changes only. The launcher builds every enabled mod together, in load order, from each player's own data, and merges what it can.

## Making a mod

The quickest start is the editor, and [Your first mod](docs/FIRST_MOD.md) walks through it. From the command line it looks like this (`python -m mercfoundry` with a source checkout, or `foundry\python\python.exe foundry\mercfoundry.pyz` in the release package):

```bash
python -m mercfoundry mod new my_mod
# add files: text/*.json, objects/*.json, scripts/*.lua, textures/*.png, models/*.glb, missions/*.json ...
python -m mercfoundry mod build my_mod --data game_files/DATAxbox --out "<port>/mods/My Mod"
```

Or put the source folder in the game's `mods/`, turn it on in the launcher and choose Launch Modded; it's built for you. [examples/faster-humvee](examples/faster-humvee) is a small working mod.

**[docs/MODDING.md](docs/MODDING.md) is the full reference.** It covers every kind of file a mod can hold, sharing mods, the archive tool, model export and import, and diagnosing freezes.

## Documentation

| Guide | What's in it |
|---|---|
| [FIRST_MOD.md](docs/FIRST_MOD.md) | Your first mod, step by step |
| [MODDING.md](docs/MODDING.md) | Mod folders, building, sharing, the archive tool, models |
| [EDITOR.md](docs/EDITOR.md) | The visual editor |
| [ENCOUNTERS.md](docs/ENCOUNTERS.md) | World layers, squads, paths, zones and contract missions |
| [HQS.md](docs/HQS.md), [SHOP.md](docs/SHOP.md) | HQs, interiors and shops on new maps |
| [VEHICLES.md](docs/VEHICLES.md), [SOUND.md](docs/SOUND.md) | Vehicle handling; sound banks and voice lines |
| [PLUGINS.md](docs/PLUGINS.md), [OVERLAY.md](docs/OVERLAY.md) | The plugin interface and Foundry Console |
| [FUNCTION_MAP.md](docs/FUNCTION_MAP.md), [RETAIL_MECHANICS.md](docs/RETAIL_MECHANICS.md) | Named engine functions; how the game's systems work |
| [formats/dsk.md](docs/formats/dsk.md) | The `.dsk` archive and record formats |
| [FEASIBILITY.md](docs/FEASIBILITY.md) | What can and can't be changed, and why |
| [DIAGNOSTICS.md](docs/DIAGNOSTICS.md) | Crashes, freezes and logs |
| [TESTING.md](docs/TESTING.md) | How Foundry is checked, the game's limits, and how to help test |
| [STATUS.md](docs/STATUS.md) | Changelog: every feature, how it was tested, what's not yet seen in game |

## Status

Foundry is young and moves fast. Most features are tested by unit tests and a stand-in for the game that plays every contract through. Many have also been tried in game, but not all of them; [STATUS.md](docs/STATUS.md) says which, and [TESTING.md](docs/TESTING.md) explains the checks.

Foundry is developed with heavy AI assistance. Every change comes with tests, every claim about the game cites its evidence (retail data, retail code addresses or a live test), and the clean-room rules below apply to all of it.

Expect rough edges, and please report them. When the enabled mods contain something that has crashed or frozen the game before (a model or texture too big for its memory, too many paths), a modded launch asks before starting. Include the zip that `Collect-Logs.cmd` makes; if the game froze, use `Freeze-Snapshot.cmd` while it's still open.

## Building from source

The toolkit needs Python 3.10+ and nothing else.

```bash
git clone --recurse-submodules https://github.com/Just-Intent/mercenaries-foundry
cd mercenaries-foundry
python -m mercfoundry unpack-iso "Mercenaries.iso" game_files
python -m unittest discover -s tests -t .
python packaging/build.py            # dist/mercfoundry.pyz
```

The port is a submodule, `external/Mercenaries-Recompiled`. It's [Just-Intent/Mercenaries-Recompiled](https://github.com/Just-Intent/Mercenaries-Recompiled), a fork of the upstream port, on branch `foundry-plugin-calls`. It builds with the port's own script and the free Visual Studio 2022 Build Tools. Foundry's changes are kept as patches in [port/](port/README.md), and [port/UPSTREAM.md](port/UPSTREAM.md) covers taking upstream's changes. `python packaging/playtest.py --public` makes the release package from a built port.

Layout:

- `mercfoundry/`: the toolkit and the editor;
- `plugins/`: Foundry Console and the plugin tests;
- `map/`: the function map;
- `docs/`: guides and formats;
- `packaging/`: the release and playtest packagers;
- `tools/`: small native helpers.

## Contributing

Issues and pull requests are welcome, and so is playing a feature marked "not tested in game" and saying what happened. See [CONTRIBUTING.md](CONTRIBUTING.md), and read [docs/PROVENANCE.md](docs/PROVENANCE.md) first. In short:

- never commit game data or extracted assets;
- never use the leaked source code;
- say how each finding was established (retail data, retail code with addresses, a live test, or inferred).

## Credits and licence

Foundry is MIT licensed ([LICENSE](LICENSE)).

Mercenaries Recompiled is by Trenton Turner (KraftMacAndChee), building on sp00nz's xboxrecomp and work from the Xbox emulation and modding communities. The release package carries its licences and those of its dependencies. Format research also draws on the Star Wars Battlefront modding community's public tools and docs ([docs/RESOURCES.md](docs/RESOURCES.md)).

An unofficial fan project, not affiliated with or endorsed by the game's developer or publisher. *Mercenaries* and its content belong to their owners.
