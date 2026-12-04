# Your first mod

In about ten minutes you'll make a mod that parks an Apache helicopter outside the Allied HQ, then fly it in the game. Along the way you'll use the editor, the launcher's build and the in-game result: the same loop every Foundry mod goes through.

## Before you start

- **Install Foundry.** Unzip the release package and run `Mercenaries Recompiled.exe` once to pick your ISO ([README](../README.md#getting-started)).
- **Have a save in free roam.** Play the game's opening mission once, until you're free to roam the south. Your edits show in free roam, not during the scripted opening.

## 1. Make a mod

1. Run **`Foundry Editor.cmd`** in the Foundry folder. A page opens in your browser. It's served from your own PC; nothing goes online.
2. Under the list of mods, type a name such as `My First Mod` and click **Make it and open**.

The editor opens on your new mod. The button at the top left names it: everything you save goes into `mods\My First Mod`. The launcher's mod list now has it, turned on.

## 2. Go to the Allied HQ

1. Set **Map** (top bar) to `sw`, the southern free-roam map. It takes a few seconds to load.
2. Click the **Find** box, type `loc_hq-allies-respawn` and press **Enter**. This is the spot where the game puts you at the Allied HQ. The view jumps to the HQ's front steps.
3. Scroll the mouse wheel to zoom out a little.
   - **Drag** to orbit the view.
   - **Right-drag** to pan.
   - **Double-click** the ground to look there.

## 3. Place an Apache

1. In the tool rail on the left, under **WORLD**, click the box at the top and type `template_allies_apache`. The list suggests names as you type. A *template* is one of the game's ready-made vehicles, characters or props.
2. Click **Place** (or press **P**), then click open ground in front of the HQ.

The Apache appears, selected. The panel on the right shows its name (`allies_apache_1`), its layer (`my_first_mod_sw`) and its position. To adjust it:

| To... | Do this |
|---|---|
| move it | **Move** (or **W**), then drag an arrow |
| turn it | **Turn** (or **E**), then drag the ring, or type a **Heading** |
| set it on the ground | **Drop to ground** (or **G**) |
| take it back | **Undo** (Ctrl+Z) |

Leave room around the rotors: a helicopter parked against a wall can't take off.

## 4. Save

Click **Save** in the top bar. The status line says where it went: `encounters/my_first_mod_sw.json`, a small text file in your mod's folder. That file is your mod. It holds the Apache's template, name and position, and no game data.

## 5. Play it

1. Close the editor's browser tab, and close the editor's window.
2. Run `Mercenaries Recompiled.exe` and choose **Launch Modded**.
3. Load your free-roam save and head to the Allied HQ. The Apache is waiting outside.

Before the game starts, the launcher builds every enabled Foundry mod from your own game files, into a mod called **Foundry Mods**. Keep both your mod and Foundry Mods turned on. The first build takes a minute or two; later ones redo only what changed.

## 6. Change it, live (optional)

With the game running, open the editor again. When Foundry Console is on, the button at the top right changes from **Live (no game)** to **Live: off**. Click it for **Live: on**, and the editor and the game see each other:
- **To player** shows where you are.
- **Player here** moves you to the middle of the view.
- Moving the Apache in the editor moves it in the game, as long as the game has it loaded nearby.

**Save** still matters: the live link changes this run of the game, and the saved file is what the next launch builds.

## 7. Turn it off, or share it

- **Turn it off:** untick your mod in the launcher. The next modded launch builds without it.
- **Share it:** in the editor, click your mod's name (top left), then **Make a zip to share**. The zip lands in the game's `Shared Mods` folder (**Show the folder** opens it); send that. Never share `mods\Foundry Mods`: that's a build, and it holds copies of the game's own files. Whoever gets it unzips it into their `mods\`, turns it on and launches; their launcher builds it from their own copy of the game. The zip is packed as `mod pack` does: edits of the game's own scripts, terrain and textures go in as just your changes ([MODDING.md](MODDING.md#sharing-mods)).

## If something goes wrong

| What you see | What to check |
|---|---|
| The Apache isn't there | Is your save in free roam, not the opening mission? Was **Map** set to `sw` when you placed it? Did you click **Save**? Is the mod ticked in the launcher? |
| A box: *your mods may crash the game* | The build found something in your enabled mods that has crashed or frozen the game before, such as a model or texture too big for the game's memory. **Yes** launches anyway, and it won't ask again until a mod changes. **No** cancels. The details are in `foundry-sync.log` beside the launcher. |
| *foundry-sync.cmd failed (exit code 2)* | You answered **No** to that box. |
| *foundry-sync.cmd failed* with another code | The build stopped on an error. `foundry-sync.log` beside the launcher says what and where. |
| Anything else | Run `Collect-Logs.cmd`, then open an issue and attach the newest zip in `Foundry Logs`. |

## Where next

- **A faster vehicle:** [examples/faster-humvee](../examples/faster-humvee) changes the Humvee's engine and a menu name. Copy it into `mods\` and turn it on.
- **Your own contract:** in the editor, click **Missions** to build a contract with objectives, waves, radio lines and a payout. See [ENCOUNTERS.md](ENCOUNTERS.md).
- **The ground:** **Terrain** raises, lowers and paints it ([EDITOR.md](EDITOR.md)).
- **A new map:** **Map** makes a map of your own, with its own HQs, shops and Deck of 52.
- **Everything a mod can hold:** [MODDING.md](MODDING.md).

Before building something big, read **Limits** in the editor's tool rail. The game has fixed room for objects, paths, textures and model sizes, and the build warns when a mod comes close.
