# Changes to Mercenaries Recompiled

Mercenaries Foundry needs a few additions to the port's runtime. They live here as patches against the port (MIT; see its license) until they're upstreamed. All were made against port commit `f513ae4` (v1.1.1).

| Patch | What it adds |
|---|---|
| `0001-Plugin-guest-calls-...patch` | Plugin guest calls: `call_guest`, `guest_scratch` and `in_gameplay` on `MercPluginHost`. |
| `0002-Plugin-function-hooks.patch` | Plugin function hooks: `hook_guest`, and the runtime side of the hook wrappers. Also makes `read_guest`/`write_guest` fast enough for hooks on hot functions. |
| `0003-Plugin-script-commands.patch` | Plugin script commands: `add_lua_command`, trampolines at reserved guest addresses, and registration on every script's Lua state. |
| `0004-Plugin-tool-windows.patch` | `set_tool_window`: while a plugin's tool window is open the game leaves exclusive fullscreen and ignores game input, as for the F9 panel. |
| `0005-Plugin-overlays.patch` | `set_overlay`: a plugin image drawn into the game's frames each present, after the F9 overlay (the port's host-overlay composite), so it shows in exclusive fullscreen. |
| `0006-Plugin-text-input.patch` | `set_text_input` / `read_text_input`: a plugin takes the keyboard for an in-game console. The game ignores its input without a display change, and the window procedure hands typing to the plugin. |
| `0007-Launcher-sync-hook.patch` | Before a modded launch, the launcher runs `foundry-sync.cmd` beside it (if present), then reads the mod selection again. `mod sync --install-hook` writes that file, so enabled source mods are built from the player's own game data every time the selection changes. |
| `0008-Vehicle-mouse-gain.patch` | Mouse turning for tanks, mounted guns and helicopters: `[Controls] VehicleMouseGain` (percent, default 200) scales the mouse on top of `MouseSensitivity`, and movement past full stick in one update carries into the next ones (up to a quarter second of full turn) instead of being dropped. Their controls are a joystick capped at full deflection, so at the same sensitivity they turned far slower than the on-foot camera. Scopes are unchanged. |
| `0009-Optional-expanded-main-heap-expanded_game_heap-1.patch` | `expanded_game_heap=1` in `[Mods]` of `modcompatibility.ini` gives the game's main heap (0x1806A0) 16 MiB more, 35 MiB instead of 18.6 MiB, and 16,384 block descriptors instead of 7,000. It needs `extended_graphics_memory=1`, which moves the retail graphics pool out of the lower 64 MiB and leaves that room. Big maps then stream without the allocator's endless retry. `mod sync` turns all three on for the built Foundry mods. Its generated-code part is in `Patch-Generated.py`, so re-run that, or apply its two "Optional expanded main heap" patches, after regenerating. |

See [docs/PLUGINS.md](../docs/PLUGINS.md) for the API.

[UPSTREAM.md](UPSTREAM.md) plans how these could be offered to Mercenaries Recompiled.

## Apply and build

From this repository's root in Git Bash, with the port checked out and built once in `external/Mercenaries-Recompiled`:

```bash
git -C external/Mercenaries-Recompiled am ../../port/patches/*.patch
```

Make the function map's named functions hookable. This rewrites the port's generated code (`src/recomp/gen`), so run it again whenever the port regenerates that code:

```bash
python -m mercfoundry port-hooks
```

Re-run CMake's configure step once so it sees the new `foundry_hooks.c`, then build the runtime:

```bash
external/Mercenaries-Recompiled/.venv/Scripts/cmake.exe external/Mercenaries-Recompiled/build/mercenaries
```

```bash
external/Mercenaries-Recompiled/.venv/Scripts/cmake.exe --build external/Mercenaries-Recompiled/build/mercenaries --config Release --target mercenaries_recomp -- -m -v:minimal
```

If that stops at ZERO_CHECK (CMake can't find the Build Tools instance to reconfigure), build the project with MSBuild instead, from `external/Mercenaries-Recompiled/build/mercenaries`: `MSBuild.exe mercenaries_recomp.vcxproj -p:Configuration=Release -p:Platform=x64 -p:BuildProjectReferences=false`. Check the exe's time changed: a failed build leaves the old one in place.

Only the runtime (`mercenaries_recomp.exe`) changes. Close the game before building. `python -m mercfoundry port-hooks --remove` restores the generated code.
