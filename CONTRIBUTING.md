# Contributing to Mercenaries Foundry

Thanks for helping. You don't need to write code to make a big difference: **playing a feature and reporting what happened** is the most valuable thing right now ([docs/TESTING.md](docs/TESTING.md)).

## Ground rules

Read [docs/PROVENANCE.md](docs/PROVENANCE.md) first. In short:

- **Never commit game data:**
  - archives (`.dsk`), the executable (`.xbe`), disc images;
  - extracted models, textures, sounds or scripts;
  - memory dumps.
  `.gitignore` blocks the usual paths. Check your diff anyway.
- **Never use the leaked source code**, or anything checked against it. This includes tools, notes or code from other projects that were.
- **Say how you know.** A finding about the game's formats or engine comes from one of:
  - the retail data;
  - the retail code, with the addresses;
  - a live test;
  - or it's marked as inferred.

## Reporting a problem

1. Run `Collect-Logs.cmd`. It writes a zip into `Foundry Logs`.
2. If the game froze, leave it open and run `Freeze-Snapshot.cmd` first.
3. Open an issue with:
   - what you did;
   - what you expected;
   - what happened;
   - the zip.

Mods that reproduce the problem help a lot. Share the mod's source folder, never a build.

## Confirming a feature in game

[docs/STATUS.md](docs/STATUS.md) marks what hasn't been seen in game yet. If you try one, open an issue titled `Tested in game: <feature>` and say:
- what you did;
- whether it worked;
- your toolkit version.

The changelog then records it, with your name.

## Working on the code

```bash
git clone --recurse-submodules https://github.com/Just-Intent/mercenaries-foundry
cd mercenaries-foundry
python -m unittest discover -s tests -t .
```

- **Python 3.10 or newer**, standard library only. The toolkit ships as a single `.pyz` with an embedded Python, so no packages.
- **Layout:**
  - `mercfoundry/`: the toolkit, one module per format (`dsk.py`, `model.py`, `texture.py`, `terrain*.py`, ...).
  - `mercfoundry/modbuild/`: the mod build, by area: `text`, `scripts`, `objects`, `layers` (encounters), `contracts`, `maps`, `ground` (terrain), `models`, `textures`, `animations`, `effects`, `game` (configs, factions), `limits` (the game's limits and crash risks), with `_run.py` running every step in order. `modbuild.X` works for any of their names.
  - `mercfoundry/editor/`: the browser editor. A small HTTP server (`server.py`, `scene.py`) and plain JavaScript with three.js (`static/`).
  - `plugins/`: Foundry Console (C, built with `plugins\build.cmd`) and the plugin API tests.
  - `port/`: Foundry's patches to the port, a submodule at `external/Mercenaries-Recompiled`.
  - `docs/`: guides. `STATUS.md` is the changelog.
- **Tests:** add a test with every change. Tests must run without game data; a test that needs the retail files skips itself (`@unittest.skipUnless(RETAIL.exists(), ...)`). GitHub runs them on every pull request.
- **A change the game sees:**
  - say in your pull request whether you tried it in game;
  - add a STATUS.md entry: what changed, how it was checked, and what's not yet seen in game.
- **Style:** match the code around you. Comments say *why*, and cite the retail address or test that established a fact.

## Pull requests

- Keep each one to one change.
- Say what it does, how you checked it, and anything you couldn't check.
- A maintainer reviews every pull request before it's merged.

By contributing you agree that your work is released under the project's [MIT licence](LICENSE).

## On AI assistance

Much of Foundry was written with AI assistance, and AI-assisted contributions are welcome. The rules don't change:
- you're responsible for what you submit;
- it needs tests;
- every claim about the game needs its evidence.

"The model said so" isn't evidence.
