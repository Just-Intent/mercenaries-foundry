# Sound

The game's audio is XACT banks for the original Xbox in `DATAxbox/SOUND`:
wave banks (`.xwb`, the audio) and sound banks (`.xsb`, the cues the game
plays). `rsm_xbox.ini`, beside `DATAxbox`, registers the banks the game loads.
Wave banks are resident (loaded whole: effects, weapons, vehicles) or
streamed (`vo.xwb` holds all 4,873 voice lines, plus `music.xwb` and
`ambient.xwb`). 100 sound banks are registered, holding 5,252 cues.

Scripts and the engine play a cue by sound bank and name, such as
`Audio_PlayVoiceover('fio.SWNfio01')`: Fiona's first line in the opening
mission.

## Listing and exporting

```bash
python -m mercfoundry sound list game_files/DATAxbox            # the sound banks
python -m mercfoundry sound list game_files/DATAxbox fio        # fio's cues and their waves
python -m mercfoundry sound export game_files/DATAxbox fio SWNfio01 -o sounds
```

`sound list <bank>` shows each cue's kind and waves:

```
simple    fio.SWNFIO01: vo #3047 4.7s
variation fio.NOMONEY: vo #1014 1.0s; vo #1015 1.2s; vo #1016 0.9s
simple    w_ak47.wpn_ak47_clip: w_ak47 #1 0.2s wpn_ak47_clip
```

- A **simple** cue plays one wave.
- A **variation** cue picks one of several waves at random.
- A **tracks** cue plays waves in sequence or layered, with pitch and volume
  changes.

Resident banks also name their waves (the last column).

`sound export` writes 16-bit PCM `.wav` files at the game's own rate (22,050
Hz) into `<out>/<bank>/`. A cue with one wave is written as `<cue>.wav`. A cue
with several waves is written as `<cue>.1.wav`, `<cue>.2.wav` and so on. Leave
out the cue names to export the whole bank.

### What the characters say (speech events)

```bash
python -m mercfoundry sound events game_files/DATAxbox            # every event's cue for each voice
python -m mercfoundry sound events game_files/DATAxbox -o events.csv
```

The AI, the support pilots, the press and the hero speak through the game's
speech events: the `chat_*` entries of the effects table (assets.dsk
`effects`; 186 of them). Each has a category (`chatter_event_npc` for the
AI's barks, `chatter_event_support` for the pilots, `chatter_event_press`,
`chatter_event_hero` and others), a priority and a cooldown in seconds, and
one cue per voice: a key for each voice code with the cue it plays, such as
`ASO aso.541403aso` and `CV2 civ.541287civf` in `chat_hjck`. A character's
voice code is its template's `audioSet` (ASO the Allies, NKS North Korea,
CSO China, MSO the Mafia, SKS and SKE South Korea, NCS, CV1 and CV2
civilians, the heroes CHR, JEN and MAT, and others); the support pilots'
codes (AP1-3, CP1-2, MP1, SP1-3) belong to no template. The engine keeps
the code as a name hash (0x25B1B, 0x3F6E8), so a new code works the way the
game's do, once each event has a cue for it (`effects.json`).
`sound events` lists every event's cues with how many waves each picks from
and how long they are, and the templates that have each voice. Mood and
rank aren't conditions in the table: an event's name carries them (the
greetings `chat_fgrt`, `ngrt`, `ugrt`, `hgrt` read as friendly, neutral,
unfriendly, hostile).

A map can have voices of its own: `"voices"` in its map file plays the mod's
recordings in place of the game's cues there (EDITOR.md). From 0.477 the
subtitle follows: the game shows `vo.<the cue it asked for>`, so on that map
`vo.<game cue>` shows the text of `vo.<your cue>` (give it in `text/*.json`),
unless the map's own text sets `vo.<game cue>`. A map with `"like"` (and a new
map a contract plays on) plays its other map's voices too, its own winning.

Lines the game's own scripts say on any map, whatever the contract (retail
`mission.lua`): when a contract's faction turns hostile the contract is
cancelled with Fiona's line for that faction and a reason under "CONTRACT
CANCELLED". A new map with other factions wants its own:

| Faction | Fiona (cue) | Her line | Reason (text key) | Its text |
|---|---|---|---|---|
| allies | `fio.xfio122` | Colonel Garrett isn't going to be happy about this. | (none) | |
| china | `fio.xfio123` | Colonel Zhou Peng isn't going to be happy about this. | `vo.fio.xfio108` | The Chinese are now hostile towards you. |
| sk | `fio.xfio124` | Agent Mitchell Buford isn't going to be happy about this. | `vo.fio.xfio109` | The South Koreans are now hostile towards you. |
| mafia | `fio.xfio125` | Sergei isn't going to be happy about this. | `vo.fio.xfio110` | The Russians are now hostile towards you. |
| mafia (a contract numbered nw_mafia4 to 6) | `fio.xfio126` | Josef isn't going to be happy about this. | `vo.fio.xfio110` | |

The reasons take `text/*.json` `{"map": ..., "strings": {...}}`; Fiona's lines
the map's `"voices"` (`{"fio.xfio124": "fio.<yours>"}`), whose subtitles then
follow. A contract with `"keep_if_hostile"` isn't cancelled at all.

## Replacing and adding sounds in a mod

| Put this in your mod folder | To |
|---|---|
| `sounds/<bank>/<cue>.wav` | Replace every wave the cue can play |
| `sounds/<bank>/<cue>.<n>.wav` | Replace only the cue's n-th wave (as `sound export` names them) |
| `sounds/<bank>/new/<cue>.wav` | Add a new cue to the bank, played like any other: `Audio_PlayVoiceover('fio.MyLine01')` |
| `sounds/<bank>/new/<cue>.json` `{"like": "<cue>"}` | Add a copy of one of the bank's cues, every track and setting as it is (a helicopter engine's rotor-speed layers), under a new name; `sounds/<bank>/new/<cue>.<n>.wav` gives the copy its own n-th wave (numbered as `sound export` numbers the copied cue's), `<cue>.wav` all of them, and the rest stay the original's (shared). A copy of a cue that picks one of its waves at random (the voice banks' lines) gets its own pick table with the same weights (0.456): give every wave (`<cue>.1.wav` to `<cue>.<n>.wav`, the copied cue's count; one file may serve twice), or the original's lines stay in the pick |

The `.wav` must be PCM, 16-bit, at any rate, mono or stereo. The build converts
it to the replaced wave's own format: Xbox ADPCM, with that wave's channel
count and sample rate. It rebuilds the wave bank from your copy of the game and
writes the bank into the mod as a loose file, such as
`DATAxbox/SOUND/vo/vo.xwb`. The new sound can be longer or shorter than the
original.

The build warns in three cases:

- The replaced wave is shared with other cues. Many voice lines and effects
  are reused.
- The `.wav` had to be converted.
- Two mods replace the same wave. The later one in load order wins.

Some limits:

- A replaced voice line makes the mod's `vo.xwb` a full copy of the bank, about
  180 MB. It's built on the player's PC, so the shared mod only carries the
  `.wav`.
- A wave that looped over its whole length still loops. Other loop points are
  dropped.
- New cues play one wave, with the settings of the bank's first simple cue
  (its volume, category and 3D settings). For a cue that picks at random or
  plays several waves, copy one that does (`{"like"}`, above).
- **Leaders' voice lines play flat (0.530, 0.531).** A new cue in a
  character's voice bank (category `voiceover`: `leu`, `kan`, `ser`, `min`
  and the others) plays at full volume wherever it's played from, even when
  the cue it copies is 3D. The soldiers' and crowds' chatter banks (`aso`,
  `cso`, `mso`, `nks`, `ske`, `sks`, `civ`, `jou`) keep their 3D settings,
  as retail's speech events play them from the soldier who speaks. Those are
  the main banks of the voice codes many templates share. Radio lines
  (banter) and HQ lines are played with no speaker, and the game puts a 3D
  cue with no speaker at the world's origin, (0, 0, 0)
  (`Audio_PlayVoiceover` 0x118370 → 0x1FFA60). On a Gaza map that is far
  out of earshot, so those lines were silent. A line that should fade with
  distance from the character who says it gets `sounds/<bank>/new/<cue>.json`
  with `{"3d": true}` (and `"like"` if it copies a cue); `{"3d": false}`
  makes a chatter bank's line flat. The build logs each bank's split: "sound
  bank aso: 34 new voice lines: 34 3D, from soldiers and crowds (spoken where
  they stand)", "sound bank leu: 57 new voice lines: 57 flat, leaders', radio
  and HQ lines (heard wherever they're played)".
- **Voice lines are levelled to retail radio (0.540).** Gaza's mission radio
  was heard but too quiet under the game's other sounds. Two causes were
  found:
  - **Still 3D in the bank.** The flat copies (0.530) were flat only in the
    registry: their sound in the bank kept the copied cue's 3D flag, a pair
    retail never has. A flat line is now 2D in the bank too.
  - **Full-range takes.** Gaza's takes were louder than retail's (about -13
    LUFS against Fiona's -16), but a third of their energy is under 300 Hz,
    where explosions and music cover it. Retail's radio is band-limited:
    about 5% under 300 Hz.

  So every new voice line that plays flat is levelled to retail radio's
  loudness as played: **-18.8 LUFS**. That figure is the median of Fiona's
  (`fio`) lines, measured ITU-R BS.1770 style (K-weighted, gated), plus
  their cue volume (mostly -3 dB). A loud take is cut by its cue's volume,
  and the take itself is kept as recorded. A quiet one is raised in the wave,
  up to a -1 dBFS peak; past that the build warns "too quiet to reach retail
  radio's level without clipping: record them louder".

  `sounds/<bank>/voice.json` (the whole bank) or a new cue's own
  `sounds/<bank>/new/<cue>.json` takes these keys:
  - `"level": false` plays the line as recorded, with the copied cue's
    volume.
  - `"lufs": -15` (0.577) is the loudness its lines are levelled to, as
    played: -30 to -6, default -15 (retail radio, -18.8, was too quiet under
    the game's other sounds). The build's line names the target.
  - `"radio_filter": true` gives it retail radio's band-limited sound first:
    24 dB/octave under 300 Hz, 12 dB/octave over 4.5 kHz.

  The build reports each bank, for example "sound bank leu: 57 new voice
  lines played flat: 57 levelled to retail radio (-18.8 LUFS as played, as
  Fiona's mission radio): recorded -13.4 LUFS on average, played -18.8 LUFS
  (cue volume -5.5 dB on average)". The global script gets each levelled
  line's volume (`tFoundryCueVol`), and plugins.log's voice line says it:
  "sound: leu.gzh047a4c21 playing (Audio_PlayVoiceover, handle 12, 3.5 s, no
  speaker, cue volume -5.5 dB, levelled to retail radio)".
- **A new cue's category (0.541).** `sounds/<bank>/new/<cue>.json` takes
  `"category"`: `music`, `voiceover`, `interface`, `sfx_quiet`, `sfx_loud`,
  `sfx_very_loud` or `sfx_extremely_loud`. The build writes it to the sound
  record (byte 10: 0 music, 1 voiceover, 2 interface, 4 to 7 the sfx levels,
  as every retail sound's matches its registry entry) and to the registry. The
  game's voiceover lines stream from `vo.xwb` one at a time, so a long sound
  in a voice bank is cut by the next radio line. Gaza's call to prayer, a
  `son` cue, was cut by a strike's radio line. The ambient streams are
  `sfx_quiet` or `sfx_loud`. A cue that isn't voiceover isn't a voice line:
  it keeps its 3D settings and isn't levelled. When a voice line starts, the
  voice log looks at the sounds scripts played (`Audio_PlaySound`) half a
  second later, and logs one that stopped: "sound: son.gaza_adhan stopped by
  ap3.xxx".
  0.542: `"3d": false` beside it makes the sound flat (2D in the bank,
  positional 0 in the registry), and it still isn't levelled as radio. Use
  that for a long sound played far from its source: a 3D copy keeps the
  copied cue's reach, and `son`'s is 70 m (rolloff 0.5), so a call to prayer
  played 3D at a minaret is silent past it. `{"category": "sfx_loud",
  "3d": false}` is the call to prayer's and a drone's pass.
- **A second voice stream (0.559).** Every voice bank plays from one
  streamed wave bank, `vo.xwb`, and a streamed bank plays one wave at a
  time: a voice line cuts the one before it, and radio waits behind HQ lines.
  The game streams each bank listed in `rsm_xbox.ini`'s `[StreamingWaveBanks]`
  on its own (ambient, music and vo), from an XACT engine made for 20 streams.
  The build puts HQ lines' waves in a second streamed bank, `vo2.xwb`
  beside `vo.xwb`, registers it there (the mod ships `rsm_xbox.ini`) and adds
  `vo2` to those cues' sound banks' wave bank list:
  - HQ lines: a cue an interior's or HQ sequence's line plays (`"sound"`);
  Radio and mission lines stay on `vo`.
- **Long sounds have streams of their own (0.615).** New cues that aren't
  voice lines (their `"category"`: the call to prayer, a drone's pass) go on
  `vo3` to `vo6`, one each while there are any, then round again: two on one
  stream cut each other. `"stream": "vo"` or `"vo2"` to `"vo6"` in the cue's
  json decides for one cue. Copies of a cue (`"like"`) keep their cue's
  waves. The build says "voice streams: N new cues on ..." for each stream and
  lists them; the voice log says each new cue's stream, and a sound another
  stops: "sound: son.adhan stopped by son.pass (both play from stream vo3)".
  Two lines on one stream still cut each other.
- **The press trucks (0.617, how they work).** Any vehicle whose template's
  `audioSet` is `JOU_PROP` repeats one report every 3 to 8 s, aboard or not
  (0x46FF9): the event last given to `Audio_SetJournalistPropogandaEvent`,
  which retail's gameflow.lua sets as a card is verified
  (`chat_CCJOU2C`: C captured or K killed, then the card) and clears if it's
  taken back. Before the first card they're silent. Its cue plays within the
  event's range (75 m) once its cooldown (45 s) is over, if no other chatter
  line is playing: the game has one at a time. It follows the truck.
  New cues in `sounds/jou/new/` stand in for the 104 through the map's
  `"voices": {"jou": "<prefix>"}`, as for the other crowd banks.
  A script can give the trucks any `chat_` event's name.
- **A script's own bulletin (0.617).** `Audio_PlaySound(cue, actor)` stays
  where the actor was; follow a moving truck with
  `local h = Audio_PlaySound('jou.my1', truck)` and
  `if h and Foundry_SoundFollow then Foundry_SoundFollow(h, truck) end`. Give
  the cue `"stream": "vo3"` to `"vo6"`: a voice line's cue goes on `vo`
  without it, where the next radio line cuts it. Set the trucks' own event to
  '' so the two don't talk over each other.
- **The build checks every new cue (0.530):** that the built sound bank has
  it, that its wave is in a wave bank the game loads and within that bank,
  and that the registry lists it. A cue that fails any of these fails the
  build. On success it prints "sound check: all N new cues reach their
  waves in game (K voice lines played flat)".
- **plugins.log names every voice line played (0.530):** "sound: <cue>
  playing (Audio_PlayVoiceover, handle H, 3.2 s, no speaker | from <actor>)",
  or "sound: <cue> NOT played (...: handle H, length L): no such cue, or no
  voice free". Mission and map scripts wrap `Audio_PlayVoiceover` and
  `Audio_PlayVoiceoverCB`, so retail's banter is logged too.
- Whether a new cue fades with distance comes from that cue. Each cue's sound
  has one registry entry: `xsl_` plays the same everywhere (`positional 0`),
  `xsh_` is 3D (`positional 1`): full volume out to `minimum_distance` metres,
  then quieter by `rolloff_factor` x 6 dB each time the distance doubles. The
  build says "3D: fades with distance" for the second. `Audio_PlaySound(cue,
  actor)` plays a cue at the actor's position at that moment (it doesn't
  follow it). Without an actor, a 3D cue plays at the listener and a flat
  one plays flat. Banks whose first simple cue is 3D, with the longest reach:
  `son` (General Song's voice: 70 m, rolloff 0.5), `b_crane`, `vh_lbird`,
  `vh_heli2` (50 m, rolloff 1), and the faction voice banks `aso`, `cso`,
  `mso`, `nks`, `ske`, `sks` (35 m, rolloff 0.8).
- **Ambient (streamed loops):** banks with no simple cues are handled too, such as
  `ambient`, whose 81 cues are all "tracks". A new cue there copies a plain
  looping cue, `ambient.city_dense_dist_war`, and loops its wave whole for as
  long as it plays.
  - **How the copy works:** the cue gets its own track and events, with the
    play event (loop count -1) pointing at the new wave. Its registry entries
    are the cue's `xcl_` and the sound entry that cue names (city_d_dist_war),
    both renamed.
  - **File format:** `sounds/ambient/new/<cue>.wav` is any PCM .wav, mono or
    stereo, at any rate. It is converted to the bank's stereo 22,050 Hz Xbox
    ADPCM.
  - **Size:** about 24 KB a second on disk, so a 4-minute loop is about
    6 MB in `ambient.xwb`. It streams from disk, not through the game's heap.
  - **Using it:** name it in a map's soundscape with `"ambience_add"`
    (EDITOR.md).
  - **Loop seam:** make the ends of the recording meet (a short crossfade);
    the loop has no gap of its own.

### How a new cue is added

The build adds a new cue in three places, all from your copy of the game:

1. Its wave goes at the end of the wave bank the sound bank plays from
   (`vo.xwb` for voice banks). Existing waves keep their numbers.
2. The cue and a one-wave sound go at the end of the sound bank. Every offset
   after them moves, every cue's name slot is worked out again, and the
   checksum is rewritten.
3. The game's own entries for the cue go into `assets.dsk`: an `xcl_` cue and
   an `xsl_` sound chunk, copied from one of the bank's simple cues, in the
   record that lists the bank's cues.

Tested in game: a new Fiona cue, `fio.FOUNDRY01`, played from the console
with `Audio_PlayVoiceover`, and her existing lines still played.

`mod pack` drops `.wav` files that are unchanged exports of the game's audio.
Every other sound is shared as it is, so it has to be the author's own
recording, not edited game audio.

## Wave bank format (`.xwb`, version 3)

Read on every retail bank. A rebuild with nothing replaced is byte-for-byte
identical for all of them.

| Offset | Contents |
|---|---|
| 0x00 | `"WBND"`, u32 version (3) |
| 0x08 | 4 regions, (u32 offset, u32 length) each: bank data, entries, wave names, wave data |

**Bank data** holds these fields in order:

- u32 flags: bit 0 means streamed, bit 16 means the bank has wave names.
- u32 entry count.
- char name[16].
- u32 entry size (24).
- u32 name size (64).
- u32 alignment: 4 for resident banks, 2048 for streamed ones.
- u32 compact format.

**Entry** (24 bytes) holds these fields in order:

- u32 flags (0x10000).
- u32 format.
- u32 offset into the wave data.
- u32 length.
- u32 loop start.
- u32 loop length.

**Format** is a packed word:

| Bits | Meaning |
|---|---|
| 0–1 | Codec: 0 is PCM, 1 is Xbox ADPCM |
| 2–4 | Channels |
| 5–22 | Sample rate |
| 31 | Set for 16-bit samples |

**Xbox ADPCM** is IMA ADPCM in blocks of 36 bytes per channel:

- Each block starts with a 4-byte header: s16 first sample, u8 step index, u8 0.
- 32 bytes of 4-bit codes follow, giving 64 samples: the header's sample, then
  63 codes. The last code is unused.
- In stereo, the two headers come first, then the codes alternate in 4-byte
  runs per channel.

## Sound bank format (`.xsb`, `"SDBK"` version 11)

Worked out from the retail banks. Every reference in the 100 registered banks
resolves to a wave that exists, except two in `a_strike` that name a wave bank
one past the end (in the retail data itself). Cue-to-wave links were checked
against resident banks' wave names: `vh_jeep.engine_start` plays
`veh_jeep_engine_st`, and `hud.email_new` plays `ui_email_alert`.

| Offset | Contents |
|---|---|
| 0x00 | `"SDBK"`, u16 version (11), u16 checksum: CRC-16/X.25 of everything from byte 8 on. The game refuses a bank whose checksum doesn't match. |
| 0x08 | u32 wave bank names (16 bytes each), u32 track table, u32 variation and 3D data, u32 end |
| 0x18 | u16 ?, u16 name table size, u16 sound count, u16 cue count, u16 ?, u16 wave bank count |
| 0x38 | Cues, 20 bytes each, then sounds, 20 bytes each |

**Cue** (20 bytes) holds these fields in order:

- u16 flags.
- u16 sound index (0xFFFF means none).
- u32 name offset.
- u32 −1.
- u16 0, u16 name slot.
- u32 0x07FFFFFF.

**Name table.** The game finds a cue by name through a hash table built when
the bank loads (the lookup is at 0x27F5AE in the game). The table has
max(16, cue count) slots, the u16 at 0x1A. Each cue stores its slot, worked out
from its name like this:

- `h` starts at 0.
- For each byte `c` of the name: `h = c + (h >> 1) + 3h`, in 32 bits.
- The slot is `h` modulo the table size.

This matches all 5,252 retail cues. A wrong slot or table size makes cues
unplayable: when the size changes, every cue's slot changes with it.

**Sound** (20 bytes) holds these fields in order:

- u32 `what`.
- u8 volume: a cut, about 1/6.2 dB a step (6 is -1 dB, 18 is -3, 43 is -7,
  62 is -10, 93 is -15).
- u8 ?, u16 ?.
- u8 track count.
- u8 ?, u8 ?.
- u8 kind flags. Bit 0: 3D.
- u8 ?, u8 ?.
- u8 priority.
- u8 3D settings (an index; 0 for most 2D sounds).
- 4 bytes, unknown.

All 5,021 retail sounds with a registry entry agree with it (0.540): the
volume byte with the entry's `volume`, the priority with its `priority`, and
bit 0 is set exactly when the entry says `positional 1`.

The kind flags say what `what` means:

| Kind flags | `what` |
|---|---|
| Bit 3 set (simple) | u16 wave + u16 wave bank index |
| Bit 4 set (variation) | Offset of a variation table |
| Neither | Offset of `track count` tracks |

**Variation table:**

- u16 count: the low 12 bits; the rest are flags.
- u16 holding twice the count.
- `count` entries of (u16 wave, u16 wave bank, u16 weight from, u16 weight to).
  Weights run to 10,000.

**Track:** u8 event count, u24 offset of its events.

**Event:** u8 type, u24 time in ms, then a body that depends on the type:

| Type | Size | Body |
|---|---|---|
| 0 | 12 | Play wave: u32 flags, u16 wave + u16 wave bank. With flags bit 10 set, a u32 offset of a variation table instead. |
| 1 | 24 | Play wave with pitch and volume variation. Starts like type 0. |
| 3 | 8 | Loop or end; always the track's last event |
| 4, 5 | 16 | Pitch and volume |
| 12, 15 | 8 | Unknown |
| 8, 10, 11, 16 | 8 + n | u32 length n, then n bytes |

## The game's sound registry (`assets.dsk`)

Four `assets.dsk` records (type 0xFA83847D) list every cue and sound in
readable chunks. The game builds its cue table from them. That table maps
`HashName("<bank>.<cue>")` to an entry for `Audio_PlayVoiceover` and the
engine's other sound calls.

| Chunk | What it is |
|---|---|
| `xcl_` / `xch_` | A cue: `INFO` (name, e.g. `fio.SWNFIO01`), `FLOT` (positional), `STRG` (bank), `SSET` (its sounds by name) |
| `xsl_` / `xsh_` | A sound: `INFO`, `FLOT` (positional, priority, volume), `STRG` (bank, category, layer), `TSET` → `TRKS` → `PLAY` → `WAVE` entries (`name` such as `vo.01011FIO`, `bank`, `wave_entry_index`) |

These entries name waves even in the streamed voice bank, which has no name
table of its own. The game reads each cue's bank from them, but finds the cue
itself by name in the XACT sound bank. Every cue needs an entry here and in
its sound bank.

Wave bank names resolve through `rsm_xbox.ini`. Every voice sound bank names
`vo`, the shared streamed bank. The per-speaker wave banks in `SOUND/vo/<speaker>/`
(`fio.xwb` and others) aren't registered, so the game doesn't use them.

## A voiced line's speaker (0.459)

The HUD names a voiced line's speaker from `interface.subtitlename.<prefix>`,
the prefix being the cue's bank (`fio.S10START` → `Fiona :`; RsHud,
0xF5B80). A radio line's `"speaker"` with a `"sound"` sets that string for
the cue's bank. On a mod's new map it goes in as the map's own text
(Foundry_MapText, with Foundry Console), so retail's maps keep retail's
names; on a game map it renames the bank's speaker everywhere (a warning).

The name is per bank and per map: two speakers on one bank on the same map
is a build error, even in different missions. On a new map any retail
speaker's bank can be taken (the map's own voices, "voices", 0.456, replace
its cues there): retail names 29 (par, kan, son, leu, how, gar, pen, ser,
jen, buf, mat, chr, kim, yun, jos, jsp, jou, qdu and the soldiers' and
pilots'). Leave the banks the game still plays on your map alone: the
soldiers' chatter (aso, cso, mso, nks, sks), the pilots' (ap1, cp1, xp1),
and fio if your contracts keep retail's failure lines. An unvoiced line's
speaker goes in front of its text.

## A speaker's portrait (0.469)

The game has a video-call box: Lua's `Ui_DisplayLeftVideoPortrait(texture,
text, seconds)` (and Right) queues it (RsHud 0x101250 on the box at
0x362100), and it draws the texture at 64x64 with retail's `hud_noise`
static over it (0xF2390). A map's `"portraits"` puts a speaker's picture
there while their voiced lines' subtitles show:

```json
"portraits": {"Abu Khalil": "gaza_portrait_abukhalil", "par": "gaza_portrait_colonel"}
```

A key is a speaker's name, as their voiced lines' `"speaker"` has it on this
map, or a sound bank. The build writes `interface.subtitleportrait.<bank>`
(the texture's name) as the map's text and loads the textures with the map
(textures/<name>.png; 128 or 256 square: the box is 64x64). The port, when
the HUD starts a voiced subtitle (0x10A7D0, after 0xF5B80), looks that text
up for the cue's bank and queues the box for the subtitle's time (the HUD's
+0x78; 5 s if that's out of 0.5-30 s), on the left with no text of its own.
Logged under guest-snapshot ('subtitle portrait'). Unvoiced lines show no
portrait: they're messages, not subtitles.
