"""New contract missions.

How the game runs a mission (all in its scripts, established from retail):

  * Each faction has a mission arc per map: util_GetMissionArcTable() in the
    util_misc script lists asset numbers in play order, e.g. allies on sw
    { 1, 3, 4, 5, 6, 8 }.  'current_<faction>_mission' (scribble memory)
    holds the position in that list.
  * global's LoadMission(map, faction, n) turns the position into an asset ID
    ("sw_allies3") and runs the script of that name
    (Utility_RunLuaScript('LoadNoMissionState', 'sw_allies3')).
  * The mission script's ScriptInit() calls mission_GenericInit(), which reads
    the mission's mission.ini section (Utility_SetCurrentMissionData: contract
    fee, title and description string keys, ...) and loads the layer of the
    same name (Utility_ReadLevelFile('\\SW\\sw_allies3')).  The script ends the
    mission with mission_MissionComplete() or mission_MissionFailure().
  * DebugSkipToMission(faction, asset number) in global starts any mission in
    an arc (the port's F9 menu uses it for the retail ones).

A mod mission, missions/<map>_<faction><number>.json, e.g. sw_allies9.json:

  {"hq": {"after": 2}, "ini": {"ContractFee": 50000, "MissionTitleDbKey": "..."}}

adds the number at the end of the faction's arc on that map and a
mission.ini section copied from the faction's first mission on the map with
"ini" applied. "hq" has the faction's own HQ bouncer offer it after that
many of its retail contracts (see hqsequence).  The mod supplies the script
(scripts/sw_allies9.lua) and the layer (encounters/sw_allies9.json).
"""

import math
import re

from .hashing import name_hash

FACTIONS = ("allies", "china", "mafia", "sk")
MAPS = ("sw", "nw")
_ID = re.compile(r"^(sw|nw)_(allies|china|mafia|sk)(\d+)$", re.IGNORECASE)


def parse_id(asset_id):
    m = _ID.match(asset_id)
    if not m:
        raise ValueError(f"mission {asset_id!r}: name it <map>_<faction><number>, e.g. sw_allies9 "
                         f"(maps {', '.join(MAPS)}; factions {', '.join(FACTIONS)})")
    return m.group(1).lower(), m.group(2).lower(), int(m.group(3))


def arc(script_text, faction, map_):
    """The asset numbers of a faction's arc on a map, from util_misc."""
    m = _arc_match(script_text, faction, map_)
    return [int(v) for v in re.findall(r"\d+", m.group(2))]


def _arc_match(text, faction, map_):
    table = text.find("function util_GetMissionArcTable")
    start = re.compile(r"\b%s\s*=\s*\{" % faction).search(text, max(table, 0))
    if table < 0 or not start:
        raise ValueError(f"util_misc has no mission arc for {faction}")
    depth, end = 0, start.end() - 1
    for end in range(start.end() - 1, len(text)):           # the faction's matching brace
        depth += {"{": 1, "}": -1}.get(text[end], 0)
        if depth == 0:
            break
    m = re.compile(r"(\b%s\s*=\s*\{)([^}]*)(\})" % map_).search(text, start.end(), end)
    if not m:
        raise ValueError(f"util_misc has no {faction} arc for {map_}")
    return m


def add_to_arc(script_text, faction, map_, number):
    """util_misc text with the number at the end of the arc (unchanged if
    it's there). Always at the end: campaign rules count arc positions
    (chapters, face cards, aces, the final mission; see hqsequence), so a
    number in the middle would shift every later retail contract. The HQ
    offers a mission inside the sequence with the mission file's "hq"."""
    m = _arc_match(script_text, faction, map_)
    nums = [int(v) for v in re.findall(r"\d+", m.group(2))]
    if number in nums:
        return script_text
    nums.append(number)
    return script_text[:m.start(2)] + " " + ", ".join(map(str, nums)) + " " + script_text[m.end(2):]


def add_to_list(list_text, section, name):
    """A load list with "load <name>" added to [section] (made if missing).
    The game only runs scripts that a loaded list names: a map's own list
    (sw, nw) has every mission script under [script]."""
    lines = list_text.split("\n")
    head = next((i for i, l in enumerate(lines) if l.strip().lower() == f"[{section}]"), None)
    if head is None:
        return list_text.rstrip("\n") + f"\n\n[{section}]\n\nload {name}\n"
    end = next((i for i in range(head + 1, len(lines)) if lines[i].strip().startswith("[")), len(lines))
    loads = [i for i in range(head + 1, end) if lines[i].strip().lower().startswith("load ")]
    if any(lines[i].strip()[5:].strip().lower() == name.lower() for i in loads):
        return list_text
    at = (loads[-1] + 1) if loads else head + 2
    lines.insert(at, f"load {name}")
    return "\n".join(lines)


def done_mail(asset_id, doc, key):
    """(mail id, sender, subject key, body key) of a mission's follow-up mail
    ("done_mail": {"subject", "body"}, posted when the contract completes), or
    None. Its strings go in the always-loaded missioninfo text: the mail is
    read later, when the mission's own text has gone."""
    m = doc.get("done_mail")
    if not isinstance(m, dict) or not (m.get("subject") or m.get("body")):
        return None
    return (f"{asset_id}_done", m.get("sender", (doc.get("mail") or {}).get("sender", "mail.senders.techgal")),
            f"MissionInfo.FoundryMail.{key}.Subject", f"MissionInfo.FoundryMail.{key}.Body")


def action_mails(asset_id, doc, key):
    """0.439: (mail id, sender, subject key, body key, subject, body) of each
    mail a "mail" action writes ("subject" / "body"; one naming an existing
    mail's "id", as retail's help_* mails, writes none). Their strings go in
    the always-loaded missioninfo text, as the follow-up mail's: the inbox is
    read after the mission's own text has gone."""
    out = []
    for k, a in enumerate(doc.get("actions") or [], 1):
        if not isinstance(a, dict) or a.get("do") != "mail" or a.get("id"):
            continue
        if not (a.get("subject") or a.get("body")):
            continue
        out.append((f"{asset_id}_m{k}", a.get("sender") or (doc.get("mail") or {}).get("sender", "mail.senders.techgal"),
                    f"MissionInfo.FoundryMail.{key}M{k}.Subject", f"MissionInfo.FoundryMail.{key}M{k}.Body",
                    a.get("subject") or doc.get("title", asset_id), a.get("body") or ""))
    return out


def popup_key(asset_id, k):
    """0.439: a "popup" action's strings: sw.allies9.popup.foundry1(.title)."""
    map_, faction, number = parse_id(asset_id)
    return f"{map_}.{faction}{number}.popup.foundry{k}"


def add_mail(emails_ini, mail_id, sender, subject_key, body_key, folder=""):
    """DATAPOD/emails.ini with a [Mail] block (Id, Sender, Subject, Body are
    string keys).  mission_GenericInit posts '<mission>_initial' when the
    contract starts."""
    nl = "\r\n" if "\r\n" in emails_ini else "\n"
    if re.search(r"^Id\s+%s\s*$" % re.escape(mail_id), emails_ini, re.M | re.I):
        raise ValueError(f"emails.ini already has a mail {mail_id!r}")
    block = ["[Mail]", f"Id\t\t{mail_id}", f"Sender\t\t{sender}", f"Subject\t\t{subject_key}",
             f"Body\t\t{body_key}", f"FolderPath\t\t{folder}" if folder else "FolderPath",
             "Attachment1", "Attachment2", "Attachment3"]
    text = emails_ini.rstrip("\r\n") + nl + nl + nl.join(block) + nl
    return text


def text_plan(asset_id, doc, section):
    """(string edits, mission.ini overrides, mail) for a mission file's
    "title", "description", "mail" and "strings"."""
    key = section.replace("_", "")                     # SW_Allies9 -> SWAllies9, as retail keys
    strings = dict(doc.get("strings") or {})
    ini = {}
    if doc.get("objectives"):
        # The copied section's bonus pays for retail optional objectives; a
        # built mission's is its flat bonus ("ini" BonusFee, else none) plus
        # its bonus objectives' rewards (the script pays those earned).
        ini["BonusFee"] = bonus_fee(doc)
    if "title" in doc:
        strings[f"MissionInfo.MissionTitle.{key}"] = doc["title"]
        ini["MissionTitleDbKey"] = f"MissionInfo.MissionTitle.{key}"
        # the dateline retail shows on entering the HQ that offers it
        # (briefing_utilities: Ui_DisplayDateline('mail.<asset>.dateline'))
        strings.setdefault(f"mail.{asset_id.lower()}.dateline", f"'{doc['title']}'")
    if "description" in doc:
        strings[f"MissionInfo.Description.{key}"] = doc["description"]
        ini["ShortDescriptionDbKey"] = f"MissionInfo.Description.{key}"
    for i, o in enumerate(doc.get("objectives") or [], 1):
        strings[objective_key(asset_id, i)] = o.get("text") or f"Objective {i}"
        if o.get("type") in ("escort", "deliver", "subdue", "use", "defend"):
            strings[escort_lost_key(asset_id, i)] = o.get("lost") or FAIL_TEXT[o["type"]]
        if o.get("type") == "use":
            strings[use_prompt_key(asset_id, i)] = o.get("prompt") or "Use"
        if o.get("type") == "subdue" and o.get("deliver"):
            # 0.404: shown once the captive is down ("deliver_text")
            strings[bring_key(asset_id, i)] = o.get("deliver_text") or BRING_TEXT
        if o.get("type") == "deliver" and o.get("exit"):
            # 0.589: shown once it has landed and the player is still aboard ("exit_text")
            strings[exit_key(asset_id, i)] = o.get("exit_text") or EXIT_TEXT
        if o.get("type") == "hold" and (o.get("with") or o.get("with_squad")):
            # 0.607: shown while the player is in the zone and one of them isn't ("with_text")
            strings[with_key(asset_id, i)] = o.get("with_text") or WITH_TEXT
        if o.get("type") == "defend" and o.get("on_foot"):
            # 0.428: shown while one of them is aboard a vehicle ("foot_text")
            strings[foot_key(asset_id, i)] = o.get("foot_text") or FOOT_TEXT
        if o.get("type") == "escort" and o.get("too_far"):
            # 0.438: shown when they're too far behind; the failure's reason
            strings[far_key(asset_id, i)] = o.get("far_text") or FAR_TEXT
            if o.get("far_fail"):
                strings[far_key(asset_id, i) + ".lost"] = o.get("far_lost") or "You left them behind."
        if o.get("type") == "defend" and o.get("bar"):
            # 0.438: the health bar's line, as retail's ('[bar%d]')
            label = o.get("bar") if isinstance(o.get("bar"), str) else "Health"
            strings[objective_key(asset_id, i) + ".bar"] = f"[yellow]{label}:[n][bar%02d]"
        if o.get("type") == "morale":
            # 0.431: the meter's line, as retail's sw.sk1.skMorale ('[bar%02d]': the bar, its percent)
            strings[objective_key(asset_id, i) + ".meter"] = f"[yellow]{o.get('meter') or MORALE_METER}:[n][bar%02d]"
            strings[escort_lost_key(asset_id, i)] = o.get("lost") or FAIL_TEXT["morale"]
            strings[objective_key(asset_id, i) + ".leave"] = o.get("leave_text") or MORALE_LEAVE
    for k, c in enumerate(doc.get("fail") or [], 1):
        strings[fail_key(asset_id, k)] = c.get("text") or FAIL_TEXT.get(c.get("type"), "The mission failed.")
        if c.get("type") == "casualties":
            strings[fail_key(asset_id, k) + ".count"] = f"{c.get('label') or 'Casualties'}: %d of %d allowed"
    for k, line in enumerate(doc.get("radio") or [], 1):
        speaker = str(line.get("speaker") or "").strip()
        if line.get("text"):
            # a voiced line's subtitle (vo.<bank>.<cue>, as retail's), or a line's text
            # (its own name: 0.422, it was "key" and the done mail went under
            # the last radio line's, so the mail came blank)
            line_key = f"vo.{line['sound']}" if line.get("sound") else radio_key(asset_id, k)
            # 0.459: an unvoiced line's speaker in front of it, as a meter's label
            strings[line_key] = (f"[yellow]{speaker}:[n] {line['text']}" if speaker and not line.get("sound")
                                 else line["text"])
        if speaker and line.get("sound"):
            speaker_name(strings, str(line["sound"]), speaker, f"radio line {k}")
        if line.get("text") and not line.get("sound"):
            # 0.610: shown as a voiced line's subtitle (Foundry_Subtitle), under a
            # cue name no bank has; the name in front is the speaker's own bank's
            cue = silent_cue(asset_id, k, speaker)
            strings[f"vo.{cue}"] = line["text"]
            if speaker:
                speaker_name(strings, cue, speaker, f"radio line {k}")
    for m in action_mails(asset_id, doc, key):
        strings[m[2]], strings[m[3]] = m[4], m[5]
    for k, a in enumerate(doc.get("actions") or [], 1):
        if isinstance(a, dict) and a.get("do") == "popup":
            strings[popup_key(asset_id, k) + ".title"] = a.get("title") or ""
            strings[popup_key(asset_id, k)] = a.get("text") or ""
    done = done_mail(asset_id, doc, key)
    if done:
        strings[done[2]] = (doc.get("done_mail") or {}).get("subject") or f"Re: {doc.get('title', asset_id)}"
        strings[done[3]] = (doc.get("done_mail") or {}).get("body") or ""
    mail = None
    if doc.get("mail"):
        m = doc["mail"]
        mail_id = f"{asset_id}_initial"
        subject, body = f"mail.{mail_id}.subject", f"mail.{mail_id}.body"
        strings[subject] = m.get("subject", doc.get("title", asset_id))
        strings[body] = m.get("body", "")
        mail = (mail_id, m.get("sender", "mail.senders.techgal"), subject, body)
    return strings, ini, mail


def speaker_name(strings, sound, speaker, where):
    """0.459: the game's HUD names a voiced line's speaker from
    interface.subtitlename.<the cue's prefix> (RsHud, 0xF5B80: "Fiona :";
    retail's xp1 and yun cues name speakers of their own), so a "speaker"
    names the bank its cue is in; two speakers on one bank is an error."""
    prefix = sound.split(".", 1)[0].lower()
    key = f"interface.subtitlename.{prefix}"
    had = strings.get(key)
    if had is not None and had != f"{speaker} :":
        raise ValueError(f"{where}: speaker {speaker!r}, but bank {prefix} already speaks as {had[:-2]!r}: the game "
                         f"names a voiced line's speaker by its bank, so give each speaker a bank of their own")
    strings[key] = f"{speaker} :"


def fail_key(asset_id, k):
    """The string key of a generated fail condition's message: sw.allies9.fail.foundry1."""
    map_, faction, number = parse_id(asset_id)
    return f"{map_}.{faction}{number}.fail.foundry{k}"


def use_prompt_key(asset_id, i):
    """The prompt a "use" objective puts on its objects (actionCaption, a key
    in the mission's text, as nw_allies8's 'nw_allies8.act.missile')."""
    map_, faction, number = parse_id(asset_id)
    return f"{map_}.{faction}{number}.act.foundry{i}"


BRING_TEXT = "Bring the prisoner to the marked area."


def bring_key(asset_id, i):
    """A subdue-and-deliver objective's line once the captive is down."""
    return objective_key(asset_id, i) + ".bring"


FOOT_TEXT = "Get them out of the vehicle."
EXIT_TEXT = "Get out of the helicopter."
WITH_TEXT = "Bring everyone into the zone."


def with_key(asset_id, i):
    """0.607: a hold objective's line while the player is in and one of its "with" isn't."""
    return objective_key(asset_id, i) + ".with"


def exit_key(asset_id, i):
    """0.589: a landed deliver "exit" objective's line while the player is still aboard."""
    return objective_key(asset_id, i) + ".exit"


def foot_key(asset_id, i):
    """A defend "on_foot" objective's line while one of them rides."""
    return objective_key(asset_id, i) + ".foot"


def far_key(asset_id, i):
    """0.438: an escort objective's line when they're too far behind."""
    return objective_key(asset_id, i) + ".far"


def escort_lost_key(asset_id, i):
    """The message when everyone an escort objective protects is dead."""
    return objective_key(asset_id, i) + ".lost"


def objective_key(asset_id, i):
    """The string key of a generated objective's text: sw.allies9.obj.foundry1."""
    map_, faction, number = parse_id(asset_id)
    return f"{map_}.{faction}{number}.obj.foundry{i}"


def player_yaw(heading):
    """Actor_SetYaw's degrees for a mod's heading. A heading (mission "start",
    travel "arrive_heading", an interior's room) is the way the player faces,
    0 along +z, as placed objects' yaw and the editor's markers. Actor_SetYaw
    passes degrees * pi/180 to the actor's own SetYaw (vtable +0x68), and an
    actor's yaw is 180 - the placed yaw: a prop placed at yaw Y reads
    Actor_GetYaw 180 - Y (0.242-0.245 HQ dumps; Actor_SetYaw 180 faced +z in
    the 0.199 playtest). So the player is turned to 180 - heading.
    (0.474: before, heading + 180, which is right only at 0 and 180: heading
    90 faced west in Gaza's Tunnel Rat playtest, 2026-12-10.)"""
    return (180.0 - float(heading or 0)) % 360.0


def _lua_str(s):
    return "'" + str(s).replace("\\", "\\\\").replace("'", "\\'") + "'"


OBJECTIVE_TYPES = ("destroy", "goto", "escort", "deliver", "subdue", "hold", "use", "verify", "fast", "defend",
                   "collect", "kill", "board", "morale", "identify", "sell",
                   "unless")     # 0.504: a bonus with no target, paid at the end unless lost
# 0.438: moments from the world, beside the squads' "dead:" and "near:":
# an alarm sounds (Event_AlarmUsed), a faction detects the player
# (Actor_IsDetectedByFaction, looked at each second), the press films the
# player (Event_PlayerIsBeingFilmed), the player looks at someone
# (Event_ActorInFocus), someone reaches the end of a one-way path or a drop
# lands (Event_AiCommandStatus), a vehicle of a kind is sold (Event_OdfSold).
EVENT_MOMENTS = ("alarm", "detected", "filmed", "seen", "arrived", "sold",
                 "destroyed", "hostile", "boarded", "entered",      # 0.440: the last four
                 "trespass",     # 0.503: a faction spots the player trespassing (Event_ActorSpottedTrespassing)
                 "killed",       # 0.526: <actor> died and the player (or their vehicle) hit them (Foundry_PlayerHit)
                 "aboard",       # 0.590: "aboard:<actor>:<vehicle>", someone (not the player) is in that vehicle
                 "unboarded",    # 0.593: "unboarded:<actor>:<vehicle>", his board order failed, he and it still there
                 "subdued",      # 0.606: "subdued:<actor>", taken captive (by anyone)
                 "alerted")      # 0.594: "alerted:<actor>" or ":<encounter:squad>", one at danger over the player, seen or not
# 0.494: "spotted:<metres>:<encounter:squad>", one of a squad sees the player
# (Foundry Console's Foundry_Sees: facing them within the metres, a 120
# degree cone, or within 4 m any way), looked at twice a second
AFTER_MOMENTS = ("dead", "near", "spotted") + EVENT_MOMENTS
# 0.438: "actions", things done to the world at a moment (retail's
# Building_Spawner*, Building_AlarmSetAlarmActive, Mission_SpawnAirstrike,
# Mission_SpawnAirplaneFlyby, Traffic_*, Player_AdjustMoney,
# Actor_SetHitPoints, APCDrop's landing, Mission_Spawn)
ACTION_TYPES = ("spawner", "alarm", "airstrike", "flyby", "traffic", "pay", "damage", "drop", "spawn", "mail", "popup",
                "relation", "mood", "invincible", "zones", "jammer", "shop", "time", "complete", "lose", "clear",
                "pursue", "drive_test", "smoke", "remove", "lock", "horn")
ALL_FACTIONS = ("allies", "china", "mafia", "sk", "nk")      # 0.440: a relation between two of them
SPAWNER_STATES = ("on", "off", "danger", "normal", "reset")
# retail's Mission_SpawnAirstrike and Mission_SpawnAirplaneFlyby values (the editor's lists; others are allowed)
AIRSTRIKES = ("template_sam_artillery", "template_sam_artillery3", "template_sam_cruisemissile",
              "template_sam_smartbomb", "template_sam_tankbuster", "template_sam_airsuperiority")
FLYBY_PLANES = ("F22", "template_f22_for_killbox", "template_china_support_frogfoot", "template_c17_ext")
FAR_TEXT = "You're too far from them: go back."
# A verify objective's marker on its targets (retail's blipType: the card suits
# are the Deck of 52's).
VERIFY_BLIPS = ("human", "scope", "blip", "clubs", "diamond", "hearts", "spades")
FOLLOW_SPEEDS = ("match", "run", "walk")
FLEE_SPEEDS = ("catchable", "run", "walk")
FAIL_TYPES = ("dies", "timer", "leave", "alarm", "spotted", "hostile", "escapes", "casualties", "attacked")
# Squad orders (retail's own commands): attack the player, hold, move to one
# of the encounter's point sets, close in on the player, or walk a path.
ORDER_TYPES = ("attack", "hold", "move", "close", "path", "follow", "board", "exit", "strike", "wing")
# 0.394: the seats "board" takes (retail's Ai_CommandQueue(rider, 'Operate', vehicle, seat))
BOARD_SEATS = ("passenger", "driver", "gunner")
FAIL_TEXT = {"dies": "A target you had to protect was killed.", "timer": "You ran out of time.",
             "leave": "You left the mission area.", "escort": "Everyone you were escorting was killed.",
             "deliver": "The vehicle was destroyed.", "subdue": "The target was killed.",
             "use": "What you had to use was destroyed.", "alarm": "The alarm was raised.",
             "spotted": "You were spotted.", "hostile": "They turned on you.",
             "attacked": "You attacked them.",
             "defend": "What you had to defend was destroyed.", "escapes": "The target got away.",
             "morale": "The defenders' morale collapsed."}
MORALE_METER = "Morale"
MORALE_LEAVE = "Get back to the defence!"
# 0.431: retail's Kaesong meter (sw_sk1) on a 0 to 100 scale: it ran 200 to
# 0, a point a second; an NK soldier killed +4, a jeep +8, an SK soldier -6, an
# enemy getting into the city -25, the player 5 s out of it -20 a second
MORALE_DEFAULTS = {"start": 100.0, "drain": 0.5, "gain": 2.0, "loss": 3.0, "breach": 12.5, "abandon": 10.0}


def bonus_amount(o):
    """A bonus objective's reward in dollars (0: a main objective)."""
    try:
        return max(0, int(float(o.get("bonus") or 0)))
    except (TypeError, ValueError):
        return 0


def when_of(text, count, what, own=0):
    """("start",), ("starts" | "done", k) for objective k, or ("zone", name),
    from "start", "starts:3", "done:3" or "zone:<name>". own: an objective
    that can't name itself (0: none)."""
    r = str(text or "start")
    if " after " in r:
        # 0.504: "<moment> after <moment>": a near:, spotted: or world moment
        # watched only once the other has happened (a starts:/done: or a moment)
        base, _, gate = r.partition(" after ")
        b = when_of(base.strip(), count, what, own)
        if b[0] not in ("near", "spotted") + EVENT_MOMENTS:
            raise ValueError(f"{what}: only a near:, spotted: or world moment waits for another "
                             f"(\"<moment> after <moment>\"), not {base.strip()!r}")
        if " after " in gate:
            raise ValueError(f"{what}: one \"after\" in a moment, not {r!r}")
        g = when_of(gate.strip(), count, what)
        if g[0] not in ("starts", "done", "held") + AFTER_MOMENTS:
            raise ValueError(f"{what}: \"after\" names an objective starting or done, or a moment, not {gate.strip()!r}")
        return (b[0], f"{b[1]} after {when_text(g)}")
    if r == "start":
        return ("start",)
    when, _, rest = r.partition(":")
    if when in ("starts", "done", "held"):     # (0.611: "held:<n>": the end waits for that bonus)
        try:
            k = int(rest)
        except ValueError:
            k = 0
        if not 1 <= k <= count or k == own:
            raise ValueError(f"{what}: {r!r} names no {'other ' if own else ''}objective (1 to {count})")
        return (when, k)
    if when == "zone" and rest:
        return ("zone", rest)
    if when == "dead" and rest:
        return ("dead", rest)          # every member of the squad ("encounter:squad") is dead
    if when in ("near", "spotted") and rest:
        return (when, near_of(rest, what, when))
    if r == "filmed":
        return ("filmed", "")
    if when in ("alarm", "seen", "arrived", "sold", "destroyed", "hostile", "boarded", "killed", "subdued") \
            and re.fullmatch(r"[A-Za-z0-9_\-]+", rest):
        return (when, rest)
    if when in ("aboard", "unboarded") and re.fullmatch(r"[A-Za-z0-9_\-]+:[A-Za-z0-9_\-]+", rest):
        return (when, rest)            # 0.590 (Sanctuary's courier, Crossroads' face card): an NPC got in
    if when == "alerted" and re.fullmatch(r"[A-Za-z0-9_\-]+(:[A-Za-z0-9_\-]+)?", rest):
        return (when, rest)            # 0.594 (The Informants): fighting the player, or looking for them
    if when == "entered" and re.fullmatch(r"[A-Za-z0-9_\-]+:[^:]+(:[^:]+)?", rest):
        return (when, rest)            # 0.440: "<zone>:<actor>" or "<zone>:<encounter>:<squad>"
    if when in ("detected", "trespass") and re.fullmatch(r"[A-Za-z]+", rest):
        return (when, rest.lower())
    raise ValueError(f"{what}: when is start, starts:<n>, done:<n>, held:<n> (the end waits for that bonus), zone:<name>, dead:<squad>, "
                     f"near:<metres>:<squad>, spotted:<metres>:<squad>, alarm:<alarm>, detected:<faction>, trespass:<faction>, "
                     f"filmed, seen:<actor>, "
                     f"arrived:<actor>, sold:<kind>, destroyed:<actor>, killed:<actor>, hostile:<actor>, boarded:<vehicle> (the player), "
                     f"aboard:<actor>:<vehicle>, unboarded:<actor>:<vehicle> (his board order failed), "
                     f"subdued:<actor> (taken captive), alerted:<actor or encounter:squad> (after the player, seen or not) "
                     f"or entered:<zone>:<actor or encounter:squad>, not {r!r}")


def unless_field(item, what):
    """0.594: ', ul = {...}' for an order, action or radio line's "unless":
    "subdued:<actor>" (taken captive, whatever became of him since) or
    "dead:<actor>", or a list of them: any one true when its turn comes
    (after its delay), it's skipped and logged."""
    un = item.get("unless") if isinstance(item, dict) else None
    if un is None:
        return ""
    out = []
    for u in un if isinstance(un, list) and un else [un]:
        m = re.fullmatch(r"(subdued|dead):([A-Za-z0-9_\-]+)", u) if isinstance(u, str) else None
        if not m:
            raise ValueError(f"{what}: \"unless\" is subdued:<actor> or dead:<actor>, or a list of them, not {u!r}")
        out.append(f"{{ k = '{m.group(1)}', a = {_lua_str(m.group(2))} }}")
    return f", ul = {{ {', '.join(out)} }}"


def after_field(item, count, what):
    """0.580: ', aw = ..., an = ...' for an order, action or radio line's
    "after" (a starts:/done: or a moment): its moment counts only once that
    has happened, before it it's skipped and logged (Gaza's Crossroads: a
    destroyed: moment came long before the breach it was meant to follow)."""
    gate = item.get("after") if isinstance(item, dict) else None
    if gate is None:
        return ""
    if not isinstance(gate, str):
        raise ValueError(f"{what}: \"after\" is a moment (\"done:4\", \"starts:2\", \"destroyed:<actor>\", ...)")
    g = when_of(gate, count, f"{what}: \"after\"")
    if g[0] not in ("starts", "done", "held") + AFTER_MOMENTS:
        raise ValueError(f"{what}: \"after\" names an objective starting or done, or a moment, not {gate!r}")
    gn = f"foundry{g[1]}" if g[0] in ("starts", "done", "held") else g[1]
    return f", aw = '{g[0]}', an = {_lua_str(gn)}, atext = {_lua_str(when_text(g))}"


def when_text(when):
    """A when_of result back as its text ("starts:3", "spotted:15:enc:Guards", "filmed")."""
    if when[0] == "filmed":
        return "filmed"
    return f"{when[0]}:{when[1]}"


def split_after(name):
    """A moment's name and what it waits for: ("15:enc:Guards", "starts:3"), or (name, None)."""
    base, sep, gate = str(name).partition(" after ")
    return (base, gate if sep else None)


def near_of(rest, what, kind="near"):
    """"20:camp:Runner" (from "near:20:camp:Runner": the player comes within
    20 m of one of the squad; 0.494: "spotted:", one of them sees the player)
    checked, as is."""
    m = re.fullmatch(r"(\d+(?:\.\d+)?):([^:]+:[^:]+)", rest)
    if not m or float(m.group(1)) <= 0:
        raise ValueError(f"{what}: {kind} is {kind}:<metres>:<encounter:squad>, not {kind}:{rest}")
    return f"{float(m.group(1)):g}:{m.group(2)}"


def silent_cue(asset_id, k, speaker):
    """The made-up cue name an unrecorded radio line's subtitle goes by. The HUD
    reads the bank (under 16 letters) for the speaker's name."""
    bank = f"fs{name_hash(speaker.lower()):08x}" if speaker else "fsnobody"
    return f"{bank}.{asset_id}_r{k}".lower()


def subtitle_seconds(text):
    """How long a line with no recording stays: about as long as it takes to say."""
    plain = re.sub(r"\[[^\]]*\]", "", str(text))
    return max(2.5, min(12.0, 1.0 + len(plain) / 14.0))


def unrecorded(doc):
    """Radio lines with a text and no recording: [(line number, speaker, text)]."""
    return [(k, str(l.get("speaker") or "").strip(), str(l["text"])) for k, l in enumerate(doc.get("radio") or [], 1)
            if isinstance(l, dict) and l.get("text") and not str(l.get("sound") or "").strip()]


def radio_key(asset_id, k):
    """The string key of a generated radio line's text with no voice: sw.allies9.radio.foundry1."""
    map_, faction, number = parse_id(asset_id)
    return f"{map_}.{faction}{number}.radio.foundry{k}"


def reveal_of(o, count, i):
    """When a bonus objective shows: ("start",), ("starts" | "done", k) for
    objective k (1-based, another one), or ("zone", name). From its "reveal":
    "start" (default), "starts:3", "done:3" or "zone:<name>"."""
    r = str(o.get("reveal") or "start")
    if r == "start":
        return ("start",)
    if r == "filmed" or r.partition(":")[0] in EVENT_MOMENTS:
        return when_of(r, count, f"objective {i}: \"reveal\"")
    when, _, what = r.partition(":")
    if when in ("starts", "done"):
        try:
            k = int(what)
        except ValueError:
            k = 0
        if not 1 <= k <= count or k == i:
            raise ValueError(f"objective {i}: \"reveal\": {r!r} names no other objective (1 to {count})")
        return (when, k)
    if when == "zone" and what:
        return ("zone", what)
    if when == "dead" and what:
        return ("dead", what)
    if when in ("near", "spotted") and what:
        return (when, near_of(what, f"objective {i}: \"reveal\"", when))
    raise ValueError(f"objective {i}: \"reveal\" is start, starts:<n>, done:<n>, zone:<name>, dead:<squad> or "
                     f"near:<metres>:<squad>, not {r!r}")


def _actions(asset_id, doc, objs, when_of_, squad_after, zone_centre, squad_members, later_cbs, delay_of):
    """0.438: the Lua rows of "actions": [{"when", "delay", "do", ...}], things
    done to the world at a moment (ACTION_TYPES)."""
    rows = []
    name_re = re.compile(r"[A-Za-z0-9_\-]+")

    def names(a, field, what, need=True):
        v = a.get(field)
        if v is None and not need:
            return []
        if isinstance(v, str):
            v = [v]
        if not isinstance(v, list) or (need and not v) or not all(isinstance(n, str) and name_re.fullmatch(n) for n in v):
            raise ValueError(f"{what}: \"{field}\" is a list of names")
        return v

    def lua_list(v):
        return "{ " + ", ".join(_lua_str(x) for x in v) + " }"

    def crew_of(a, what, name, template=False):
        """0.596: ", cd = driver's template, cg = gunner's" of a chasing vehicle ("crewed": false leaves it be)."""
        if a.get("crewed", True) not in (True, False):
            raise ValueError(f"{what}: \"crewed\" is true (a missing driver or gunner is put back, the default) or false")
        find_crew = getattr(squad_members, "crew", None)
        c = find_crew(name, template) if find_crew and a.get("crewed", True) else {}
        return "".join(f", c{s} = {_lua_str(c[s])}" for s in "dg" if c.get(s))

    def moment(text, what, prefix=""):
        when = when_of_(text, len(objs), what)
        k = prefix + "When" if prefix else "when"
        row = f"{k} = '{when[0]}'"
        if when[0] in ("starts", "done", "held"):
            row += f", {prefix + 'After' if prefix else 'after'} = 'foundry{when[1]}'"
        elif when[0] in AFTER_MOMENTS:
            after = squad_after(when)
            row += after.replace(", after =", f", {prefix}After =") if prefix else after
        elif when[0] == "zone":
            row += f", {prefix + 'Zone' if prefix else 'zone'} = {_lua_str(when[1])}"
            if zone_centre:
                zone_centre(when[1])
        return row

    def place(a, what):
        if a.get("target") is not None:
            if not isinstance(a["target"], str) or not name_re.fullmatch(a["target"]):
                raise ValueError(f"{what}: \"target\" is an actor's name")
            return f", target = {_lua_str(a['target'])}"
        at = a.get("at")
        if not isinstance(at, list) or len(at) != 3 or not all(isinstance(v, (int, float)) for v in at):
            raise ValueError(f"{what}: give \"at\" ([x, y, z]) or \"target\" (an actor)")
        return f", x = {float(at[0]):.2f}, y = {float(at[1]):.2f}, z = {float(at[2]):.2f}"

    def num(a, field, what, lo=0, default=None, hi=None):
        v = a.get(field, default)
        if v is None:
            return None
        if not isinstance(v, (int, float)) or isinstance(v, bool) or v < lo or (hi is not None and v > hi):
            raise ValueError(f"{what}: \"{field}\" is a number" + (f", {lo} to {hi}" if hi is not None else f", {lo} or more"))
        return v

    for k, a in enumerate(doc.get("actions") or [], 1):
        what = f"action {k}"
        act = a.get("do")
        if act not in ACTION_TYPES:
            raise ValueError(f"{what}: \"do\" is one of {', '.join(ACTION_TYPES)}, not {act!r}")
        row = moment(a.get("when"), what) + f", act = '{act}'"
        if act == "spawner":
            state = a.get("state")
            if state is not None and state not in SPAWNER_STATES:
                raise ValueError(f"{what}: \"state\" is one of {', '.join(SPAWNER_STATES)}")
            t = a.get("template")
            if t is not None and (not isinstance(t, str) or not t.lower().startswith("template_")):
                raise ValueError(f"{what}: \"template\" is who the buildings send out (template_...)")
            if state is None and t is None:
                raise ValueError(f"{what}: give the buildings a \"state\" or a \"template\"")
            row += f", targets = {lua_list(names(a, 'targets', what))}"
            if state:
                row += f", state = '{state}'"
            if t:
                row += f", template = {_lua_str(t)}"
        elif act == "alarm":
            row += f", targets = {lua_list(names(a, 'targets', what))}"
        elif act in ("airstrike", "flyby"):
            row += place(a, what) + f", yaw = {float(num(a, 'heading', what, -360, 0, 360)):g}"
            if act == "airstrike":
                t = str(a.get("template") or "template_sam_artillery")
                if not t.lower().startswith("template_"):
                    raise ValueError(f"{what}: \"template\" is the strike (template_sam_artillery, ...)")
                row += f", template = {_lua_str(t)}"
            else:
                plane = str(a.get("plane") or "F22")
                if not name_re.fullmatch(plane):
                    raise ValueError(f"{what}: \"plane\" is the plane (F22, ...)")
                row += f", plane = {_lua_str(plane)}, height = {float(num(a, 'height', what, 0, 40)):g}"
        elif act == "traffic":
            zones, paths = names(a, "zones", what, need=False), names(a, "paths", what, need=False)
            spawn = a.get("spawn") or []
            if not isinstance(spawn, list) or not all(isinstance(t, str) and t.lower().startswith("template_") for t in spawn):
                raise ValueError(f"{what}: \"spawn\" lists templates the zones add (template_...)")
            if not zones and not paths:
                raise ValueError(f"{what}: name the traffic \"zones\" or \"paths\" it changes")
            on = a.get("on")
            if on is not None and not isinstance(on, bool):
                raise ValueError(f"{what}: \"on\" is true or false")
            density = num(a, "density", what)
            if on is None and density is None and not spawn:
                raise ValueError(f"{what}: turn the traffic on or off, or give a \"density\" or \"spawn\"")
            row += f", zones = {lua_list(zones)}, paths = {lua_list(paths)}, spawn = {lua_list(spawn)}"
            if on is not None:
                row += f", on = {'true' if on else 'false'}"
            if density is not None:
                row += f", density = {float(density):g}"
        elif act == "pay":
            amount = a.get("amount")
            if not isinstance(amount, (int, float)) or isinstance(amount, bool) or not amount:
                raise ValueError(f"{what}: \"amount\" is the money paid (taken, if less than 0)")
            row += f", amount = {float(amount):g}"
        elif act == "mail":
            # 0.439: a mail posted now (Mail_Post), its own or an existing one's id
            if a.get("id"):
                if not isinstance(a["id"], str) or not re.fullmatch(r"[A-Za-z0-9_]+", a["id"]):
                    raise ValueError(f"{what}: \"id\" is a mail's id in emails.ini (help_support, ...)")
                row += f", mail = {_lua_str(a['id'])}"
            elif a.get("subject") or a.get("body"):
                row += f", mail = {_lua_str(f'{asset_id}_m{k}')}"
            else:
                raise ValueError(f"{what}: give the mail a \"subject\" and \"body\", or an existing mail's \"id\"")
        elif act == "popup":
            # 0.439: retail's tutorial box (Utility_MessageBox), the game paused under it
            if not a.get("text"):
                raise ValueError(f"{what}: a popup needs \"text\" (and a \"title\")")
            row += f", ttl = {_lua_str(popup_key(asset_id, k) + '.title')}, txt = {_lua_str(popup_key(asset_id, k))}"
        elif act == "relation":
            # 0.440: two factions' relation for the contract (Faction_SetRelation), put back after
            fs = a.get("factions")
            if not isinstance(fs, list) or len(fs) != 2 or not all(f in ALL_FACTIONS for f in fs) or fs[0] == fs[1]:
                raise ValueError(f"{what}: \"factions\" is two of {', '.join(ALL_FACTIONS)}")
            value = num(a, "value", what, -100, None, 100)
            if value is None:
                raise ValueError(f"{what}: \"value\" is their relation, -100 (war) to 100")
            row += f", fa = '{fs[0]}', fb = '{fs[1]}', value = {float(value):g}" + (", keep = true" if a.get("keep") else "")
        elif act == "mood":
            # 0.440: a faction's mood toward the player changed now
            if a.get("faction") not in FACTIONS:
                raise ValueError(f"{what}: \"faction\" is one of {', '.join(FACTIONS)}")
            amount = num(a, "amount", what, -100, None, 100)
            if not amount:
                raise ValueError(f"{what}: \"amount\" is the change, -100 to 100")
            row += f", faction = '{a['faction']}', amount = {float(amount):g}"
        elif act == "invincible":
            # 0.440: can't be killed until turned off (Actor_SetInvincible)
            targets = names(a, "targets", what, need=False) + (squad_members(a["squad"]) if a.get("squad") else [])
            if not targets:
                raise ValueError(f"{what}: give \"targets\" or \"squad\"")
            row += f", targets = {lua_list(targets)}, on = {'false' if a.get('on') is False else 'true'}"
        elif act == "lock":
            # 0.580 (Crossroads' getaway car, until the breach): the player can't
            # get in (retail's ActorVehicle_Lock(v, 'prokat'), sw_mafia5's
            # helicopter), "on": false lets him again ('none')
            row += f", targets = {lua_list(names(a, 'targets', what))}, on = {'false' if a.get('on') is False else 'true'}"
        elif act == "horn":
            # 0.595 (The Exchange: IDF soldiers got into the player's truck when he
            # honked): they answer the player's horn or not (Ai_EnableHornResponse),
            # people, squads, and whoever is aboard the vehicles named
            who = names(a, "targets", what, need=False)
            squads = a.get("squads") or []
            if not isinstance(squads, list) or not all(isinstance(q, str) and re.fullmatch(r"[A-Za-z0-9_-]+:[A-Za-z0-9_-]+", q) for q in squads):
                raise ValueError(f"{what}: \"squads\" is a list of \"encounter:squad\"")
            if not who and not squads:
                raise ValueError(f"{what}: give \"targets\" (people or vehicles, their crews) or \"squads\"")
            row += f", targets = {_roster_expr(who, squads, squad_members)}, on = {'true' if a.get('on') is True else 'false'}"
            if squads:
                row += f", rks = {lua_list(squads)}"
        elif act == "zones":
            # 0.440: zones' events on or off (Boundary_Enable): a trigger armed later
            row += f", zones = {lua_list(names(a, 'zones', what))}, on = {'false' if a.get('on') is False else 'true'}"
            # 0.503: one switched on goes off again when the contract ends, however
            # it ends ("restore": false keeps it on); "faction": the zone's owner,
            # whose spotting the player trespassing is logged
            restore = a.get("restore", True)
            if restore not in (True, False):
                raise ValueError(f"{what}: \"restore\" is true (off again when the contract ends) or false")
            if restore and a.get("on") is not False:
                row += ", restore = true"
            fac = a.get("faction")
            if fac is not None:
                if not isinstance(fac, str) or fac.lower() not in ALL_FACTIONS + ("civ",):
                    raise ValueError(f"{what}: \"faction\" is the zone's owner: {', '.join(ALL_FACTIONS)}")
                row += f", faction = {_lua_str(fac.lower())}"
            # 0.509: guarded ground, as retail's sw_sk2 (AlarmSendSoldier: the
            # faction's people near the player, Ai_GetFaction, Attack), sure and
            # logged: seen inside (Foundry_Sees with sight, else
            # Actor_IsObservedByFaction) he's warned; still inside "warn" s later
            # the guards attack him (Ai_AddEnemy, Attack) while he's inside; out
            # for "calm" s they stand down, back to their hold or patrol (0.605)
            guards = a.get("guards")
            if guards is not None and guards is not False:
                if a.get("on") is False:
                    raise ValueError(f"{what}: \"guards\" go with zones switched on")
                gm, gs = [], []
                if guards is True:
                    if fac is None:
                        raise ValueError(f"{what}: \"guards\": true means the zone's \"faction\"'s people; give \"faction\"")
                else:
                    for g in guards if isinstance(guards, list) else [guards]:
                        if not isinstance(g, str) or not g:
                            raise ValueError(f"{what}: \"guards\" is true (the faction's people near) or a list of "
                                             f"actors and \"encounter:squad\" names")
                        if ":" in g:
                            e, s = g.split(":", 1)
                            gs.append(f"{{ {_lua_str(e)}, {_lua_str(s)} }}")
                        else:
                            gm.append(g)
                row += (f", guard = true, gwarn = {float(num(a, 'warn', what, 0, 5, 120)):g}, "
                        f"gsee = {float(num(a, 'see', what, 1, 40, 200)):g}, grange = {float(num(a, 'range', what, 5, 60, 300)):g}, "
                        f"gcalm = {float(num(a, 'calm', what, 0, 3, 120)):g}, gmembers = {lua_list(gm)}, gsquads = {{ {', '.join(gs)} }}"
                        + (", gfaction = true" if guards is True else ""))
                v = a.get("warn_voice")
                if v is not None:
                    if not isinstance(v, str) or not v:
                        raise ValueError(f"{what}: \"warn_voice\" is a voice cue the warner says (retail's 'cso.541515cso')")
                    row += f", gvoice = {_lua_str(v)}"
        elif act == "jammer":
            # 0.440: the player's GPS jammed (Mission_EnableGlobalGpsJammer); off when the contract ends
            row += f", on = {'false' if a.get('on') is False else 'true'}"
        elif act == "shop":
            # 0.440: the faction's shop opened or closed (Shop_SetShopLocked)
            row += f", on = {'false' if a.get('open') is False else 'true'}"
        elif act == "time":
            # 0.440: seconds added to the running clocks (a timer fail condition's, finish fast's)
            s = num(a, "seconds", what, -3600, None, 3600)
            if not s:
                raise ValueError(f"{what}: \"seconds\" are added to the clocks (taken, if less than 0)")
            row += f", seconds = {float(s):g}"
        elif act in ("complete", "lose"):
            # 0.440: an objective done now (skip ahead), or a bonus one lost
            n = a.get("objective")
            if not isinstance(n, int) or isinstance(n, bool) or not 1 <= n <= len(objs):
                raise ValueError(f"{what}: \"objective\" is an objective's number (1 to {len(objs)})")
            if act == "lose" and not bonus_amount(objs[n - 1]):
                raise ValueError(f"{what}: only a bonus objective can be lost")
            row += f", obj = 'foundry{n}'"
        elif act == "damage":
            targets = names(a, "targets", what, need=False)
            if a.get("squad"):
                targets += squad_members(a["squad"])
            if not targets:
                raise ValueError(f"{what}: give \"targets\" or \"squad\"")
            hp, lose = num(a, "hp", what, 1), num(a, "lose", what, 1, None, 99)
            if (hp is None) == (lose is None):
                raise ValueError(f"{what}: give \"hp\" (their hit points) or \"lose\" (a percent of theirs), one")
            row += f", targets = {lua_list(targets)}" + (f", hp = {float(hp):g}" if hp is not None else f", lose = {float(lose):g}")
        elif act == "drop":
            vehicle, path = a.get("vehicle"), a.get("path")
            if not isinstance(vehicle, str) or not name_re.fullmatch(vehicle) or not isinstance(path, str) or not name_re.fullmatch(path):
                raise ValueError(f"{what}: a drop needs \"vehicle\" (crewed, its riders aboard) and \"path\" (to where it lands)")
            later_cbs.append(f"function foundry_Dropped{k}() foundry_Dropped(tFoundryActions[{k}]) end")
            row += (f", vehicle = {_lua_str(vehicle)}, path = {_lua_str(path)}, dcb = 'foundry_Dropped{k}', "
                    f"dmark = {_lua_str(drop_marker_name(asset_id, k))}, "
                    f"speed = {float(num(a, 'speed', what, 0.1, 0.8, 4)):g}" + (", attack = true" if a.get("attack") else "")
                    + _anchor_field(a, what))
            c = crew_of(a, what, vehicle) if a.get("attack") else ""
            if c:
                row += f", crews = {{ {{ v = {_lua_str(vehicle)}{c} }} }}"
            # 0.516: retail's APCDrop_DropCallback: each rider Ai_SetSquad into
            # "squad", Exit, then TacticalMove to "node"; the vehicle then drives
            # "out" (PathMove out speed 'hiPri', as retail) and dies on hibernation
            row += _squad_field(a, what, "dsq")
            dnode = a.get("node")
            if dnode is not None:
                if not a.get("squad") or not isinstance(dnode, str) or not name_re.fullmatch(dnode):
                    raise ValueError(f"{what}: \"node\" is a point set of the \"squad\"'s encounter (it needs \"squad\")")
                row += f", dnode = {_lua_str(dnode)}"
            dout = a.get("out")
            if dout is not None:
                if not isinstance(dout, str) or not name_re.fullmatch(dout):
                    raise ValueError(f"{what}: \"out\" is the path it leaves by")
                if a.get("anchor") is not None:
                    raise ValueError(f"{what}: give \"anchor\" (it stays) or \"out\" (it leaves), not both")
                ospeed = f"{float(num(a, 'out_speed', what, 0.1, 0.8, 4)):g}"
                row += f", out = {_lua_str(dout)}, ospeed = {_lua_str(ospeed)}"
            elif a.get("out_speed") is not None:
                raise ValueError(f"{what}: \"out_speed\" is for \"out\"")
        elif act == "clear":
            # 0.471: a squad's survivors removed quietly (Actor_Remove): none the
            # player is near or facing; those are tried again every "retry" seconds
            squads = a.get("squads") or ([a["squad"]] if a.get("squad") else [])
            if isinstance(squads, str):
                squads = [squads]
            if not squads or not all(isinstance(s, str) and re.fullmatch(r"[^:\s]+:[^:\s]+", s) for s in squads):
                raise ValueError(f"{what}: \"squad\" (or \"squads\") is <encounter>:<squad>")
            members = []
            for s in squads:
                members += [m for m in squad_members(s) if m not in members]
            beyond = num(a, "beyond", what, 0, 40, 1000)
            view = num(a, "view", what, 0, 120, 2000)
            retry = num(a, "retry", what, 0, 5, 600)
            later_cbs.append(f"function foundry_Clear{k}() foundry_Clear(tFoundryActions[{k}]) end")
            row += (f", members = {lua_list(members)}, squads = {{ "
                    + ", ".join(f"{{ {_lua_str(s.split(':')[0])}, {_lua_str(s.split(':')[1])} }}" for s in squads)
                    + f" }}, beyond = {float(beyond):g}, view = {float(view) if a.get('unseen', True) is not False else 0.0:g}, "
                    f"retry = {float(retry):g}, ccb = 'foundry_Clear{k}'")
        elif act == "smoke":
            # 0.579 (The Crossroads: bodyguards pop smoke to cover a run): a
            # smoke grenade at each point, "spacing" seconds apart, spawned
            # with Foundry Console's Foundry_SpawnTemplate (retail's own
            # template_amm_smokegrenade: AmmoProjectile, SpecialEffectSet
            # SmokeFlare, detonateUponStop; spawned standing, it goes off)
            pts = a.get("at")
            if (not isinstance(pts, list) or not pts or not all(
                    isinstance(p, list) and len(p) == 3 and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in p)
                    for p in pts)):
                raise ValueError(f"{what}: \"at\" lists the points to smoke, [[x, y, z], ...]")
            t = a.get("template", "template_amm_smokegrenade")
            if not isinstance(t, str) or not name_re.fullmatch(t) or not t.lower().startswith("template_"):
                raise ValueError(f"{what}: \"template\" is the grenade's template (template_amm_smokegrenade)")
            spacing = num(a, "spacing", what, 0, 1.0, 30)
            later_cbs.append(f"function foundry_Smoke{k}() foundry_SmokeStep(tFoundryActions[{k}]) end")
            row += (f", pts = {{ " + ", ".join(f"{{ {float(p[0]):.2f}, {float(p[1]):.2f}, {float(p[2]):.2f} }}" for p in pts)
                    + f" }}, template = {_lua_str(t)}, spacing = {float(spacing):g}, scb = 'foundry_Smoke{k}', "
                    f"sname = {_lua_str(f'foundry_smoke_{asset_id.lower()}_{k}')}")
        elif act == "remove":
            # 0.580 (Dry Season: the destroyed blocker's wreck must not stay in
            # the lane the tanker drives out by): its targets taken out of the
            # world mid-contract (a vehicle's riders with it), at once or once
            # the player can't see them go (Foundry_RemoveUnseen); each logged
            # where and as what. "check_zone": once they've gone, what named
            # object of the layer (or "also") is still in that zone
            targets = names(a, "targets", what)
            unseen = a.get("unseen", False)
            if not isinstance(unseen, bool):
                raise ValueError(f"{what}: \"unseen\" is true (once the player can't see it go) or false (at once)")
            near, far = num(a, "near", what, 0, 25, 500), num(a, "far", what, 0, 80, 500)
            if near > far:
                raise ValueError(f"{what}: \"near\" is up to \"far\"")
            most = num(a, "max_wait", what, 0, 0, 3600)
            row += (f", targets = {lua_list(targets)}, unseen = {'true' if unseen else 'false'}, "
                    f"near = {float(near):g}, far = {float(far):g}, most = {float(most):g}")
            cz = a.get("check_zone")
            if cz is not None:
                if not isinstance(cz, str) or not name_re.fullmatch(cz):
                    raise ValueError(f"{what}: \"check_zone\" is a zone's name")
                pts = getattr(zone_centre, "points", None)
                poly = pts(cz) if pts else None
                if pts and not poly:
                    raise ValueError(f"{what}: no zone {cz!r} for \"check_zone\"")
                own = set(getattr(squad_members, "own", None) or [])
                cands = [n for n in (getattr(squad_members, "layer_all", None) or []) if n not in own]
                cands += [n for n in names(a, "also", what, need=False) if n not in cands]
                ignore = names(a, "ignore", what, need=False)
                cands = [n for n in cands if n not in ignore]
                row += (f", czone = {_lua_str(cz)}, cands = {lua_list(cands[:200])}, cpoly = {{ "
                        + ", ".join(f"{{ {float(p[0]):.2f}, {float(p[2]):.2f} }}" for p in (poly or []))
                        + f" }}, ccb = 'foundry_RemoveCheck{k}'")
                later_cbs.append(f"function foundry_RemoveCheck{k}() foundry_RemoveCheck(tFoundryActions[{k}]) end")
        elif act == "drive_test":
            # 0.513: why a scripted vehicle won't drive a path (Gaza: placed and
            # dropped vehicles at command status 2, crawling): one vehicle given
            # each form of order in turn from the same spot, each logged
            dv, dp = a.get("vehicle"), a.get("path")
            if not isinstance(dv, str) or not name_re.fullmatch(dv) or not isinstance(dp, str) or not name_re.fullmatch(dp):
                raise ValueError(f"{what}: a drive test needs \"vehicle\" (a crewed vehicle) and \"path\"")
            later_cbs.append(f"function foundry_DriveTest{k}() foundry_DriveTestTick(tFoundryActions[{k}]) end")
            row += (f", vehicle = {_lua_str(dv)}, path = {_lua_str(dp)}, "
                    f"seconds = {float(num(a, 'seconds', what, 4, 12, 60)):g}, tcb = 'foundry_DriveTest{k}'")
        elif act == "pursue":
            # 0.512: a pursuit that engages every run (Gaza's The Exchange: the
            # IDF's Humvees lost the player in seconds on a second run): named
            # vehicles or people and/or ones made round the player (helicopters
            # 250 to 400 m out and 50 m up, as retail's nw_china6 Hind and
            # allies5 Little Bird; ground ones on his route back), on a side,
            # Attack given again every "every" s while within "range", brought
            # up from "catch_up" m behind, each logged every 3 s
            targets = a.get("targets") or []
            if not isinstance(targets, list) or not all(isinstance(n, str) and name_re.fullmatch(n) for n in targets):
                raise ValueError(f"{what}: \"targets\" is a list of names (vehicles or people already in the world)")
            spawns = a.get("spawn") or []
            if not isinstance(spawns, list):
                raise ValueError(f"{what}: \"spawn\" is a list of {{\"template\", \"count\", \"air\"}}")
            srows = []
            for s in spawns:
                st = s.get("template") if isinstance(s, dict) else None
                if not isinstance(st, str) or not st.lower().startswith("template_"):
                    raise ValueError(f"{what}: each \"spawn\" has a \"template\" (template_..., a crewed vehicle or a person)")
                sc = s.get("count", 1)
                if not isinstance(sc, int) or isinstance(sc, bool) or not 1 <= sc <= 6:
                    raise ValueError(f"{what}: a spawn's \"count\" is 1 to 6")
                air = s.get("air", False)
                if air not in (True, False):
                    raise ValueError(f"{what}: a spawn's \"air\" is true (a helicopter, made flying) or false")
                srows.append(f"{{ template = {_lua_str(st)}, count = {sc}, air = {'true' if air else 'false'}"
                             + ("" if air else crew_of(a, what, st, True)) + " }")
            if not targets and not srows:
                raise ValueError(f"{what}: a pursuit needs \"targets\" or \"spawn\"")
            ptarget = a.get("target", "player0")
            if not isinstance(ptarget, str) or not name_re.fullmatch(ptarget):
                raise ValueError(f"{what}: \"target\" is who they chase (player0, the default)")
            side = a.get("faction")
            if side is not None and side not in RELATION_FACTIONS:
                raise ValueError(f"{what}: \"faction\" is one of {', '.join(RELATION_FACTIONS)}: their side "
                                 f"(killing them then counts against it, not their own)")
            secs = num(a, "seconds", what, 5, 60, 900)
            prange = num(a, "range", what, 50, 400, 3000)
            every = num(a, "every", what, 2, 4, 30)
            pcatch = a.get("catch_up", 300)
            if pcatch is not False and (not isinstance(pcatch, (int, float)) or isinstance(pcatch, bool) or pcatch < 100):
                raise ValueError(f"{what}: \"catch_up\" is metres behind (100 or more) before a ground pursuer is brought up, or false")
            crews = [f"{{ v = {_lua_str(n)}{c} }}" for n in targets for c in [crew_of(a, what, n)] if c]
            if crews:
                row += f", crews = {{ {', '.join(crews)} }}"
            later_cbs.append(f"function foundry_Pursue{k}() foundry_PursueTick(tFoundryActions[{k}]) end")
            row += (f", targets = {lua_list(targets)}, spawns = {{ {', '.join(srows)} }}, target = {_lua_str(ptarget)}, "
                    + (f"side = {_lua_str(side)}, " if side else "")
                    + f"seconds = {float(secs):g}, range = {float(prange):g}, every = {float(every):g}, "
                    f"catch = {float(pcatch) if pcatch is not False else 0:g}, prefix = {_lua_str(f'{asset_id.lower()}_p{k}_')}, "
                    f"pcb = 'foundry_Pursue{k}'")
        elif act == "spawn":
            t = a.get("template")
            if not isinstance(t, str) or not t.lower().startswith("template_"):
                raise ValueError(f"{what}: \"template\" is who appears (template_...)")
            count = int(num(a, "count", what, 1, 1, 20))
            every, most = num(a, "every", what, 5), num(a, "most", what, 1)
            dpath = a.get("path")
            if dpath is not None:
                # 0.508: retail's drive-in (sw_sk1 SpawnVeh: util_Mission_SpawnAlongPath,
                # then PathMove speed 'oneway' 'closestnode', no priority): a crewed
                # template made on its path "distance" m from the player, driving it
                if not isinstance(dpath, str) or not name_re.fullmatch(dpath):
                    raise ValueError(f"{what}: \"path\" is the path it drives in on")
                vname = a.get("name")
                if vname is not None and (not isinstance(vname, str) or not name_re.fullmatch(vname)):
                    raise ValueError(f"{what}: \"name\" is what the vehicle is called (for moments such as arrived:<name>)")
                if vname and (count != 1 or (every is not None and most != 1)):
                    raise ValueError(f"{what}: a named drive-in comes once (count 1, no repeats)")
                dspeed = f"{float(num(a, 'speed', what, 0.1, 0.5, 1)):g}"
                row += (place(a, what) if (a.get("at") is not None or a.get("target") is not None) else "")
                row += (f", template = {_lua_str(t)}, count = {count}, yaw = {float(num(a, 'heading', what, -360, 0, 360)):g}, "
                        f"prefix = {_lua_str(f'{asset_id.lower()}_s{k}_')}, path = {_lua_str(dpath)}, "
                        f"pspeed = {_lua_str(dspeed)}, "
                        f"pdist = {float(num(a, 'distance', what, 0, 150, 1000)):g}"
                        + (f", vname = {_lua_str(vname)}" if vname else "")
                        + (f", anchor = {float(num(a, 'anchor', what, 1, None, 2000)):g}" if a.get("anchor") is not None else "")
                        + (", attack = true" if a.get("attack", False) else "")
                        + _squad_field(a, what, "vsq"))      # 0.516: retail SpawnVeh's Ai_SetSquad
                if every is None:
                    later_cbs.append(f"function foundry_Respawn{k}() foundry_SpawnStep(tFoundryActions[{k}]) end")
                    row += f", rcb = 'foundry_Respawn{k}'"
            else:
                row += (place(a, what) + f", template = {_lua_str(t)}, count = {count}, yaw = {float(num(a, 'heading', what, -360, 0, 360)):g}, "
                        f"prefix = {_lua_str(f'{asset_id.lower()}_s{k}_')}" + (", attack = true" if a.get("attack", True) else "")
                        + _squad_field(a, what, "vsq"))      # 0.517: each one made joins it
            if every is not None:
                later_cbs.append(f"function foundry_Respawn{k}() foundry_SpawnStep(tFoundryActions[{k}]) end")
                row += f", every = {float(every):g}, rcb = 'foundry_Respawn{k}'"
                if most is None and not a.get("until"):
                    raise ValueError(f"{what}: a spawn that repeats needs \"until\" (a moment) or \"most\" (how many in all)")
            if most is not None:
                row += f", most = {int(most)}"
            if a.get("until"):
                row += ", " + moment(a["until"], f"{what}: \"until\"", prefix="until")
        row += after_field(a, len(objs), what) + unless_field(a, what)
        row += delay_of(a, what, "tFoundryActions", "foundry_Action", k, "A")
        rows.append(f"{{ {row} }}")
    return rows


def _squad_field(a, what, key):
    """0.516: "squad": "encounter:squad" (retail's Ai_SetSquad) as a Lua field."""
    sq = a.get("squad")
    if sq is None:
        return ""
    if not isinstance(sq, str) or not re.fullmatch(r"[A-Za-z0-9_\-]+:[A-Za-z0-9_\-]+", sq):
        raise ValueError(f"{what}: \"squad\" is \"encounter:squad\" (they join it, as retail's Ai_SetSquad)")
    enc, sqn = sq.split(":")
    return f", {key} = {{ {_lua_str(enc)}, {_lua_str(sqn)} }}"


def support_table(doc):
    """Lua for retail's tSupport from a mission's "support": [{"item":
    "template_support_gunship", "count": 1}, ...]. mission.lua adds them as
    the mission starts (Support_AddItem(item, count), or (item) with no
    count) and puts the default support back when it ends."""
    rows = []
    for k, s in enumerate(doc.get("support") or [], 1):
        item = str(s.get("item") or "")
        if not item.lower().startswith("template_"):
            raise ValueError(f"support item {k}: \"item\" is a template (template_support_...), not {item!r}")
        try:
            count = int(float(s.get("count") or 0))
        except (TypeError, ValueError):
            raise ValueError(f"support item {k}: \"count\" is a number") from None
        rows.append(f"{{ {_lua_str(item)}, {count} }}" if count > 0 else _lua_str(item))
    return ",\n".join("  " + r for r in rows)


def mood_lua(asset_id, doc):
    """Lua for a mission's "mood": {faction: change} on completion. The
    contract's own faction's is retail's iMissionMoodReward (mission.lua adds
    it; retail missions give 20 to 40); the others go through
    Faction_ModifyRelation (as nw_mafia1's -10 to the SK)."""
    _, own, _ = parse_id(asset_id)
    reward, others = None, []
    for f, v in sorted((doc.get("mood") or {}).items()):
        if f not in FACTIONS:
            raise ValueError(f"mood: {f!r} isn't a faction ({', '.join(FACTIONS)})")
        try:
            n = int(float(v))
        except (TypeError, ValueError):
            raise ValueError(f"mood: {f}'s change is a number, not {v!r}") from None
        if not -100 <= n <= 100:
            raise ValueError(f"mood: {f}'s change is -100 to 100, not {n}")
        if f == own:
            reward = n
        elif n:
            others.append(f"{f} = {n}")
    head = f"iMissionMoodReward = {reward}   -- the contract's faction, on completion (mission.lua)\n" if reward else ""
    return head + f"tFoundryMood = {{ {', '.join(others)} }}   -- other factions, on completion\n"


def alive_amount(o):
    """A verify objective's extra pay for a target captured alive (0: none)."""
    if o.get("type") != "verify":
        return 0
    try:
        return max(0, int(float(o.get("alive") or 0)))
    except (TypeError, ValueError):
        return 0


def bonus_fee(doc):
    """mission.ini BonusFee for a mission with objectives: its flat bonus
    ("ini" BonusFee, paid on completion) plus every bonus objective's reward,
    the most the contract can pay. The script pays the flat bonus plus the
    rewards of the bonus objectives done."""
    flat = int(float((doc.get("ini") or {}).get("BonusFee", 0) or 0))
    return flat + sum(bonus_amount(o) + alive_amount(o) for o in doc.get("objectives") or [])


# 0.472: the port's limits on AI-run people awake at once (recomp_manual.c
# "AI limits"): the active AI list holds 4096 (retail 256, and the 257th hung
# the game), the AI name table 8191. The scheduler's time a frame (a map's
# "ai" "budget_ms", the game's 5) is the practical limit: past it AIs think
# less often, which the port's log ("ai:") shows.
AI_AWAKE_LIMIT = 4096
AI_BUSY = 100     # past this many, check the log's "ai:" lines on the test PC


def _max_alive(doc):
    v = doc.get("max_alive")
    if v is None:
        return None
    if not isinstance(v, int) or isinstance(v, bool) or v < 1:
        raise ValueError(f"\"max_alive\" is how many of the contract's own people may be alive at once (1 or more), not {v!r}")
    return v


def _alive_lua(doc, squad_members):
    """0.471: with "max_alive", the contract counts its own living people (its
    layer's squads and its spawns) every 5 s and notes each new peak over it."""
    most = _max_alive(doc)
    if most is None:
        return "function foundry_CountAlive() end   -- no \"max_alive\"\n"
    own = list(getattr(squad_members, "own", None) or [])
    return (f"tFoundryOwn = {{ {', '.join(_lua_str(m) for m in own)} }}   -- 0.471: \"max_alive\" counts them\n"
            f"iFoundryMaxAlive, iFoundryPeak = {most}, 0\n"
            "function foundry_CountAlive()\n"
            "if bFoundryOver then return end\n"
            "local n = 0\n"
            "for i, m in ipairs(tFoundryOwn) do if Utility_DoesActorExist(m) and Actor_IsAlive(m) then n = n + 1 end end\n"
            "for i, a in ipairs(tFoundryActions) do\n"
            "if a.act == 'spawn' then\n"
            "for j = 1, (iFoundrySpawned or 0) do\n"
            "local s = a.prefix .. j\n"
            "if Utility_DoesActorExist(s) and Actor_IsAlive(s) then n = n + 1 end\n"
            "end\n"
            "end\n"
            "end\n"
            "if n > iFoundryPeak then\n"
            "iFoundryPeak = n\n"
            "if n > iFoundryMaxAlive then foundry_Note('alive: ' .. n .. ', over max_alive ' .. iFoundryMaxAlive) end\n"
            "end\n"
            "Event_RelativeTimer('foundry_CountAlive', 'b', 5.0)\n"
            "end\n")


VO_LOG_LUA = """-- 0.530: every voice line the game is asked to play, in plugins.log (Gaza:
-- its recorded radio and HQ lines were never heard, and nothing said whether
-- the game played them). Audio_PlayVoiceover and Audio_PlayVoiceoverCB give
-- a handle and the line's length; a length means the cue was found and a
-- voice started. Wrapped once per script (retail's banter calls them too).
-- 0.540: a voice line the build levelled says its cue volume (0.577: to the
-- mod's voice target, -15 LUFS by default, no longer retail radio's)
-- (tFoundryCueVol, put in the global script by the build). 0.559: a new
-- voice-bank cue says its stream: vo, or the second, vo2 (tFoundryCueStream).
function foundry_VoSaid(how, c, h, t, who)
if not Foundry_Log then return end
if type(t) == 'number' and t > 0 then
local v = tFoundryCueVol and tFoundryCueVol[c]
local st = tFoundryCueStream and tFoundryCueStream[c]
Foundry_Log('sound: ' .. tostring(c) .. ' playing (' .. how .. ', handle ' .. tostring(h) .. ', ' .. tostring(t) .. ' s, '
            .. (who and ('from ' .. tostring(who)) or 'no speaker')
            .. (v and (', cue volume ' .. v .. ' dB, levelled to the mod voice target') or '')
            .. (st and (', stream ' .. st) or '') .. ')')
else
Foundry_Log('sound: ' .. tostring(c) .. ' NOT played (' .. how .. ': handle ' .. tostring(h) .. ', length ' .. tostring(t)
            .. '): no such cue, or no voice free')
end
end
if Audio_PlayVoiceover and not fFoundryPlayVO then
fFoundryPlayVO = Audio_PlayVoiceover
function Audio_PlayVoiceover(...)
foundry_VoWatch(arg[1])
local h, t = fFoundryPlayVO(unpack(arg))
foundry_VoSaid('Audio_PlayVoiceover', arg[1], h, t, arg[2])
return h, t
end
end
if Audio_PlayVoiceoverCB and not fFoundryPlayVOCB then
fFoundryPlayVOCB = Audio_PlayVoiceoverCB
function Audio_PlayVoiceoverCB(...)
foundry_VoWatch(arg[1])
local h, t = fFoundryPlayVOCB(unpack(arg))
foundry_VoSaid('Audio_PlayVoiceoverCB', arg[1], h, t, arg[3])
return h, t
end
end
-- 0.541: the sounds scripts play (Audio_PlaySound) that are still playing
-- when a voice line starts are looked at again half a second later; one
-- that stopped is logged (Gaza's call to prayer, a voiceover cue, was cut
-- by a strike's radio line: the game streams one voiceover line at a time)
tFoundrySounds = tFoundrySounds or {}
if Audio_PlaySound and not fFoundryPlaySound then
fFoundryPlaySound = Audio_PlaySound
function Audio_PlaySound(...)
-- 0.615: a stream plays one wave at a time, so this one stops another long
-- sound still playing from the same stream (its cues' "stream")
local cue = tostring(arg[1])
local st = tFoundryCueStream and tFoundryCueStream[cue]
if st and Audio_SoundIsPlaying then
local cut = {}
for h, c in pairs(tFoundrySounds) do
if tFoundryCueStream[c] == st then table.insert(cut, h) end
end
for _, h in ipairs(cut) do
if Audio_SoundIsPlaying(h) and Foundry_Log then
Foundry_Log('sound: ' .. tFoundrySounds[h] .. ' stopped by ' .. cue .. ' (both play from stream ' .. st .. ')')
end
tFoundrySounds[h] = nil
end
end
local h = fFoundryPlaySound(unpack(arg))
if h and Audio_SoundIsPlaying then tFoundrySounds[h] = cue end
return h
end
end
function foundry_VoWatch(c)
if not Audio_SoundIsPlaying or not Foundry_Log then return end
local on, any = {}, false
for h, cue in pairs(tFoundrySounds) do
if Audio_SoundIsPlaying(h) then on[h], any = cue, true else tFoundrySounds[h] = nil end
end
if any then
tFoundryVoCut = { by = tostring(c), on = on }
Event_RelativeTimer('foundry_VoCutCheck', 'b', 0.5)
end
end
function foundry_VoCutCheck()
local w = tFoundryVoCut
tFoundryVoCut = nil
if not w then return end
for h, cue in pairs(w.on) do
if not Audio_SoundIsPlaying(h) then
tFoundrySounds[h] = nil
Foundry_Log('sound: ' .. cue .. ' stopped by ' .. w.by .. ' (a voice line, started half a second before, '
            .. 'on stream ' .. (tFoundryCueStream and tFoundryCueStream[w.by] or 'vo') .. '; the sound: '
            .. (tFoundryCueStream and tFoundryCueStream[cue] or 'vo') .. ')')
end
end
end
"""


ROSTER_LUA = """-- 0.517: squads read as the mission runs (Gaza's Hold the Fence: lorries
-- made crewed, their riders put in a squad on the drop, as retail's sw_sk1
-- SpawnAPC). Each squad a destroy, morale, attack, distance log or squad
-- moment names has a roster: its placed members, then anyone the game lists
-- in it (Squad_GetAllActors, every 3 s) or the contract puts in it
-- (Ai_SetSquad: a drop's riders, a drive-in, a spawn). Those lists are the
-- roster's own live tables (foundry_Sub), so a joiner counts for all of them.
tFoundryRoster = {}
function foundry_RosterOf(enc, sq)
local k = enc .. ':' .. sq
local r = tFoundryRoster[k]
if not r then
r = { enc = enc, sq = sq, key = k, list = {}, has = {}, ids = {}, idOf = {}, subs = {}, aboard = {} }
tFoundryRoster[k] = r
end
return r
end
-- 0.521: an actor's number (Utility_GetActorAsInt), asked of the game only
-- while it's in the world, and kept: after that, the kept number or nil.
-- Every look-up of a roster's man goes through here, so nothing is asked
-- about a man who's gone (Gaza asked, after the 0.518 crash).
tFoundryIdOf = {}
function foundry_Id(a)
if a == nil then return nil end
local id = tFoundryIdOf[a]
if id then return id end
if not Utility_DoesActorExist(a) then return nil end
id = Utility_GetActorAsInt(a)
if id then tFoundryIdOf[a] = id end
return id
end
function foundry_Name(a)
if type(a) == 'string' then return a end
local id = foundry_Id(a)
if id then return 'actor ' .. tostring(id) end
return 'a man no longer in the world'
end
function foundry_RosterKnows(r, a)
if r.has[a] then return true end
local id = foundry_Id(a)
if not id then return false end
if r.ids[id] then return true end
for j, m in ipairs(r.list) do
if not r.idOf[m] then
local mid = foundry_Id(m)
if mid then r.idOf[m] = mid r.ids[mid] = true end
end
end
return r.ids[id] == true
end
function foundry_RosterAdd(r, a)
local id = foundry_Id(a)
if id then
r.idOf[a] = id r.ids[id] = true
-- 0.521: he was in the world: gone later, a destroy counts him down
if tFoundryEverSeen then tFoundryEverSeen[a] = true end
end
r.has[a] = true
table.insert(r.list, a)
for j, s in ipairs(r.subs) do
if not s.set[a] then s.set[a] = true table.insert(s.t, a) end
end
end
-- a list read as the mission runs: tExtra (named), then each squad's members
-- ({ enc, squad, { its placed members } }), growing as they gain men
function foundry_Sub(tExtra, tSquads)
local t, set = {}, {}
for j, a in ipairs(tExtra) do if not set[a] then set[a] = true table.insert(t, a) end end
for j, q in ipairs(tSquads) do
local r = foundry_RosterOf(q[1], q[2])
for i, a in ipairs(q[3] or {}) do if not r.has[a] then foundry_RosterAdd(r, a) end end
for i, a in ipairs(r.list) do if not set[a] then set[a] = true table.insert(t, a) end end
table.insert(r.subs, { t = t, set = set })
end
return t
end
-- someone joins a squad as the mission runs: its lists gain him, and the
-- squad's moments ("dead:", "near:") watch him too
function foundry_Join(enc, sq, a, sHow, bAboard)
if not a then return end
local r = foundry_RosterOf(enc, sq)
if foundry_RosterKnows(r, a) then return end
foundry_RosterAdd(r, a)
-- 0.522: a drop's rider counted from the start isn't in the game's squad yet
-- (Ai_SetSquad comes as he gets out), so squad orders go to him by name too
if bAboard then local id = foundry_Id(a) if id then r.aboard[id] = a end end
local alive = 0
for j, m in ipairs(r.list) do if Utility_DoesActorExist(m) and Actor_IsAlive(m) then alive = alive + 1 end end
foundry_Note('squad: ' .. r.key .. ' +' .. foundry_Name(a) .. ' (' .. sHow .. '), ' .. table.getn(r.list) .. ' in it, ' .. alive .. ' alive')
for i, d in ipairs(tFoundryDead or {}) do
if d.rk == r.key and d.watching and not d.gone and Utility_DoesActorExist(a) then
d.left = d.left + 1
tFoundryDeadOf[foundry_Id(a)] = d
Event_ActorHitPointsLessThan('foundry_SquadMemberDown', 'b', a, 1)
end
end
-- an attack on this squad that found nobody left goes on (0.517)
for i, o in ipairs(tFoundryOrders or {}) do
if (o.foesquad == r.key or (o.fkeys and o.fkeys[r.key])) and o.given and not o.pending and not o.hunting and o.act == 'attack' then
o.hunting, o.cur, o.how = true, nil, nil
foundry_Note('attack: ' .. r.key .. ' has someone again, the attack goes on')
if not bFoundryAttackTick then bFoundryAttackTick = true Event_RelativeTimer('foundry_AttackTick', 'b', 3.0) end
end
end
for i, m in ipairs(tFoundryMoments or {}) do      -- 0.594: "alerted:" a squad counts its joiners
if m.kind == 'alerted' and m.rk == r.key then
local there = false
for j, t in ipairs(m.targets) do if foundry_Name(t) == foundry_Name(a) then there = true end end
if not there then table.insert(m.targets, a) end
end
end
for i, n in ipairs(tFoundryNear or {}) do
if n.rk == r.key and n.watching and n.kind ~= 'spotted' and not n.hit and Utility_DoesActorExist(a) then
Event_ActorToActorProximity(n.cb, 'b', a, 'player0', n.metres, true)
end
end
end
-- the contract puts someone in a squad (retail's Ai_SetSquad), and counts him
function foundry_SetSquad(a, enc, sq, sHow)
if not a or not Utility_DoesActorExist(a) then return end
Ai_SetSquad(a, enc, sq)
local id = foundry_Id(a)
if id then foundry_RosterOf(enc, sq).aboard[id] = nil end
foundry_Join(enc, sq, a, sHow)
foundry_RosterStart()
end
-- 0.522: a squad's riders counted aboard a drop and not yet in the game's
-- squad: each gets fn (a squad order by name, as Squad_Command can't reach him)
function foundry_Aboard(enc, sq, fn, sWhat)
local r = enc and tFoundryRoster[enc .. ':' .. sq]
if not r then return end
local n = 0
for id, a in pairs(r.aboard) do
if Utility_DoesActorExist(a) and Actor_IsAlive(a) then fn(a) n = n + 1 end
end
if n > 0 then foundry_Note('order ' .. sWhat .. ': also ' .. n .. ' of ' .. r.key .. ' still aboard (not in its squad yet), by name') end
end
function foundry_RosterStart()
if bFoundryRosterTick or not next(tFoundryRoster) then return end
bFoundryRosterTick = true
Event_RelativeTimer('foundry_RosterTick', 'b', 3.0)
end
-- how many a destroy (or the like) needs: "need", else all of them, or
-- "expect" while fewer have joined so far
function foundry_Need(o)
local n = table.getn(o.targets)
if o.expect and o.expect > n then n = o.expect end
return o.need or n
end
-- 0.521: the contract's own paths (drive-ins, drops, path orders, drive tests)
-- looked up as the game does, to prove its layer's paths loaded (Gaza: none
-- did, past the game's 1,024). Foundry_PathFound asks PathManager_FindPath and
-- gives the node count and the path list's count; without Foundry Console, a
-- point 0 m on the path from the player (Utility_GetDistantSpawnPointOnPath).
function foundry_PathCheck(sWhen)
local tNames, tSeen = {}, {}
local function add(p)
if type(p) == 'string' and p ~= '' and not tSeen[p] then tSeen[p] = true table.insert(tNames, p) end
end
for i, a in ipairs(tFoundryActions or {}) do add(a.path) add(a.out) end
for i, o in ipairs(tFoundryOrders or {}) do if o.act == 'path' then add(o.to) end end
if table.getn(tNames) == 0 then return end
local found, missing, sizes, count, cap = 0, '', '', nil, nil
local px, py, pz = Actor_GetPosition('player0')
for i, p in ipairs(tNames) do
local ok, nodes = false, nil
if Foundry_PathFound then
local c, k
ok, nodes, c, k = Foundry_PathFound(p)
count, cap = c, k
elseif px then
ok = Utility_GetDistantSpawnPointOnPath(p, px, py, pz, 0)
end
if ok then
found = found + 1
if nodes then sizes = sizes .. (sizes == '' and '' or ', ') .. p .. ' ' .. nodes end
else
missing = missing .. (missing == '' and '' or ', ') .. p
end
end
foundry_Note('paths (' .. sWhen .. '): ' .. found .. ' of ' .. table.getn(tNames) .. " of the contract's paths found"
             .. (missing ~= '' and (' (missing: ' .. missing .. ')') or '')
             .. (sizes ~= '' and ('; nodes: ' .. sizes) or '')
             .. (count and ("; the game's path list holds " .. count .. ' of ' .. cap) or
                 (Foundry_PathFound and '' or '; by spawn points (no Foundry Console)')))
end
function foundry_PathCheckLater() foundry_PathCheck('10 s in') end
function foundry_RosterTick()
if bFoundryOver then return end
for k, r in pairs(tFoundryRoster) do
local t = Squad_GetAllActors and Squad_GetAllActors(r.enc, r.sq)
if type(t) == 'table' then
for i, a in pairs(t) do foundry_Join(r.enc, r.sq, a, 'listed in the squad') end
end
end
Event_RelativeTimer('foundry_RosterTick', 'b', 3.0)
end
"""


def _roster_expr(extra, squads, squad_members):
    """0.517: Lua for a list of actors read as the mission runs: the named
    `extra`, then each "encounter:squad" in `squads` (its placed members to
    start with, then whoever joins it). A bare squad name (every squad of that
    name) stays the build's list."""
    extra = list(extra)
    rows = []
    for s in squads:
        enc, _, sq = s.rpartition(":")
        if enc:
            rows.append(f"{{ {_lua_str(enc)}, {_lua_str(sq)}, {{ {', '.join(_lua_str(m) for m in squad_members(s))} }} }}")
        else:
            extra += [m for m in squad_members(s) if m not in extra]
    if not rows:
        return f"{{ {', '.join(_lua_str(m) for m in extra)} }}"
    return f"foundry_Sub({{ {', '.join(_lua_str(m) for m in extra)} }}, {{ {', '.join(rows)} }})"


DISTLOG_LUA = """function foundry_DistLog()
if bFoundryOver then return end
local d = tFoundryDist
local tx, tz = d.x, d.z
if d.actor then
if not Utility_DoesActorExist(d.actor) then
foundry_Note('distance: ' .. d.actor .. ' is not in the world')
Event_RelativeTimer('foundry_DistLog', 'b', d.every)
return
end
local ax, ay, az = Actor_GetPosition(d.actor)
tx, tz = ax, az
end
for i, s in ipairs(d.squads) do
local n, near, far, moving, first, fspeed, seen = 0, nil, nil, 0, nil, 0, false
for j, m in ipairs(s.members) do
if Utility_DoesActorExist(m) then
seen = true
if Actor_IsAlive(m) then
n = n + 1
local x, y, z = Actor_GetPosition(m)
local dd = 0
if x and tx then dd = (x - tx) * (x - tx) + (z - tz) * (z - tz) end
if not near or dd < near then near = dd end
if not far or dd > far then far = dd end
local v = Actor_GetVelocity(m) or 0
if v > 0.5 then moving = moving + 1 end
if not first then first, fspeed = m, v end
end
end
end
if seen and not s.up then s.up = true end
if s.up and not s.gone then
if n == 0 then
s.gone = true
foundry_Note('distance: ' .. s.name .. ', none alive')
else
foundry_Note('distance: ' .. s.name .. ', ' .. n .. ' alive, nearest ' .. foundry_Tenths(foundry_Root(near))
.. ' m, farthest ' .. foundry_Tenths(foundry_Root(far)) .. ' m from ' .. d.toName .. '; moving ' .. moving .. ' of ' .. n
.. ' (over 0.5 m/s), ' .. foundry_Name(first) .. ' ' .. foundry_Tenths(fspeed) .. ' m/s; last order '
.. ((tFoundryLastOrder and tFoundryLastOrder[s.name]) or 'none'))
end
end
end
Event_RelativeTimer('foundry_DistLog', 'b', d.every)
end
"""


def _distlog_lua(doc, squad_members, zone_centre):
    """0.514: "distance_log": {"squads": ["enc:squad", ...], "to": ..., "every": 5}.
    Every "every" s, for each listed squad that's up (waves too): how many are
    alive, the nearest and farthest from "to", and how many are moving.
    "to": a point set ("A": of the first squad's encounter, or "enc:A"), an
    actor's name, or [x, z]."""
    dl = doc.get("distance_log")
    if dl is None:
        return "function foundry_DistLog() end   -- no \"distance_log\"\n"
    what = "\"distance_log\""
    if not isinstance(dl, dict):
        raise ValueError(f"{what} is {{\"squads\": [\"encounter:squad\", ...], \"to\": a point set, actor or [x, z], \"every\": seconds}}")
    sqs = dl.get("squads")
    if (not isinstance(sqs, list) or not sqs
            or not all(isinstance(s, str) and s.count(":") >= 1 and all(s.rpartition(":")[::2]) for s in sqs)):
        raise ValueError(f"{what}: \"squads\" is a list of \"encounter:squad\"")
    every = dl.get("every", 5)
    if not isinstance(every, (int, float)) or isinstance(every, bool) or not 1 <= every <= 60:
        raise ValueError(f"{what}: \"every\" is seconds (1 to 60)")
    to = dl.get("to")
    point = getattr(zone_centre, "point", None) if zone_centre else None
    fields = ""
    if (isinstance(to, list) and len(to) == 2
            and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in to)):
        fields = f"x = {float(to[0]):g}, z = {float(to[1]):g}, toName = '{float(to[0]):g}, {float(to[1]):g}'"
    elif isinstance(to, str) and re.fullmatch(r"[A-Za-z0-9_\-]+(:[A-Za-z0-9_\-]+)?", to):
        enc, _, pset = to.rpartition(":")
        enc = enc or sqs[0].rpartition(":")[0]
        c = point(enc, pset) if point else None
        if c:
            fields = (f"x = {c[0]:.1f}, z = {c[2]:.1f}, "
                      f"toName = {_lua_str(f'{enc} point {pset} ({c[0]:.0f}, {c[2]:.0f})')}")
        elif ":" in to:
            if point:
                raise ValueError(f"{what}: no point set {pset!r} in encounter {enc!r}")
            fields = f"x = 0, z = 0, toName = {_lua_str(to)}"
        else:
            fields = f"actor = {_lua_str(to)}, toName = {_lua_str(to)}"   # not a point set: an actor
    else:
        raise ValueError(f"{what}: \"to\" is a point set (\"A\", or \"encounter:A\"), an actor's name or [x, z]")
    rows = [f"{{ name = {_lua_str(s)}, members = {_roster_expr([], [s], squad_members)} }}" for s in sqs]
    return (f"tFoundryDist = {{ every = {float(every):g}, {fields},   -- 0.514: \"distance_log\"\n"
            f"  squads = {{ {', '.join(rows)} }} }}\n" + DISTLOG_LUA)


WING_LUA = """
-- 0.580: "wing" orders (Air Superiority): each aircraft flies to its slot
-- behind its target (a marker moved there each second: MoveToActor), its
-- slot's height at least "alt" over the ground there and no lower than the
-- target, wingmen stacked "stack" m apart; one within "sep" m of another
-- aircraft climbs 15 m more; one with a listed foe within "range" (and the
-- target within "leash") is told to Attack it, back to its slot once it's
-- down, out of reach or 40 s on. Logged every 5 s, and how each was lost.
tFoundryWings = {}
tFoundryWingHead = {}
function foundry_WingStart(o, v, j)
if not Utility_DoesActorExist(v) then return end
local m = o.marks[j]
local sl = o.slots[j]
tFoundryWings[v] = { o = o, j = j, mark = m, back = sl[1], lat = sl[2], up = sl[3], state = 'form', t = 0, said = 0 }
Utility_SetSporeAllowHibernation(v, false)
for k, r in pairs(ActorVehicle_GetRiderList(v, true, true, true) or {}) do Utility_SetSporeAllowHibernation(r, false) end
Ai_CommandClearAll(v)
foundry_Note('wing: ' .. v .. ' with ' .. o.target .. ', slot ' .. sl[1] .. ' m behind, ' .. sl[2] .. ' m aside, '
             .. o.alt .. ' m over the ground (+' .. sl[3] .. ' m), apart by ' .. o.sep .. ' m'
             .. (o.foes and (', attacking ' .. o.foenames .. ' within ' .. o.range .. ' m') or ', no foes listed')
             .. (Utility_DoesActorExist(m) and '' or ' (its marker ' .. tostring(m) .. ' NOT in the world: no slot to fly to)'))
if not bFoundryWingTick then bFoundryWingTick = true Event_RelativeTimer('foundry_WingTick', 'b', 1.0) end
end
function foundry_WingDist(a, b)
if not Utility_DoesActorExist(a) or not Utility_DoesActorExist(b) then return nil end
local ax, ay, az = Actor_GetPosition(a)
local bx, by, bz = Actor_GetPosition(b)
if not ax or not bx then return nil end
return foundry_Root((ax - bx) * (ax - bx) + (ay - by) * (ay - by) + (az - bz) * (az - bz))
end
function foundry_WingAgl(x, y, z)
if not x or not Utility_GetTerrainHeightAtXZ then return nil end
local g = Utility_GetTerrainHeightAtXZ(x, z)
if not g then return nil end
return y - g
end
-- the nearest other aircraft: the other wingmen, and the target's own
function foundry_WingNearest(v)
local best, bd = nil, nil
for u, w in pairs(tFoundryWings) do
if u ~= v and not w.dead then
local d = foundry_WingDist(v, u)
if d and (not bd or d < bd) then best, bd = u, d end
end
end
local w = tFoundryWings[v]
local tv = w and Utility_GetActorsVehicle and Utility_GetActorsVehicle(w.o.target)
if tv and Utility_GetActorAsInt(tv) ~= Utility_GetActorAsInt(v) and Utility_GetActorAsInt(tv) ~= Utility_GetActorAsInt(w.o.target) then
local d = foundry_WingDist(v, tv)
if d and (not bd or d < bd) then best, bd = w.o.target .. '\\'s aircraft', d end
end
return best, bd
end
-- 0.585: a foe another wing is not already on, if there is one (two on one
-- foe flew into each other in test-contracts); shared only when none is left
function foundry_WingFoe(v, w)
local o = w.o
if not o.foes then return nil end
local taken = {}
for u, x in pairs(tFoundryWings) do
if u ~= v and not x.dead and x.state == 'attack' and x.foe then taken[x.foe] = true end
end
local best, bd, shared, sd = nil, nil, nil, nil
for k, f in ipairs(o.foes) do
if Utility_DoesActorExist(f) and Actor_IsAlive(f) then
local d = foundry_WingDist(v, f)
local dt = foundry_WingDist(o.target, f)
if d and d <= o.range and (not dt or dt <= o.leash) then
if taken[f] then
if not sd or d < sd then shared, sd = f, d end
elseif not bd or d < bd then best, bd = f, d end
end
end
end
if best then return best, bd end
return shared, sd
end
function foundry_WingLost(v, w)
w.dead = true
local why = 'cause not seen (shot down?)'
if w.nd and w.nd < 20 then why = 'likely a collision: ' .. tostring(w.near) .. ' ' .. foundry_Tenths(w.nd) .. ' m off at the last look'
elseif w.agl and w.agl < 8 then why = 'likely the ground or a roof: ' .. foundry_Tenths(w.agl) .. ' m over the terrain at the last look'
elseif w.state == 'attack' then why = 'likely shot down, attacking ' .. tostring(w.foe) end
foundry_Note('wing: ' .. v .. ' destroyed' .. (w.x and (' at (' .. foundry_Tenths(w.x) .. ', ' .. foundry_Tenths(w.z) .. ')') or '')
             .. ', ' .. why .. ' (the game\\'s Lua sees no cause; read from the last look, 1 s before)')
end
function foundry_WingTick()
if bFoundryOver then bFoundryWingTick = false return end
local any = false
for v, w in pairs(tFoundryWings) do
if not w.dead then
if not Utility_DoesActorExist(v) or not Actor_IsAlive(v) then foundry_WingLost(v, w)
else
any = true
foundry_WingStep(v, w)
end
end
end
if any then Event_RelativeTimer('foundry_WingTick', 'b', 1.0) else bFoundryWingTick = false end
end
function foundry_WingStep(v, w)
local o = w.o
w.t = w.t + 1
local x, y, z = Actor_GetPosition(v)
w.x, w.y, w.z = x, y, z
w.agl = foundry_WingAgl(x, y, z)
local pnear, pnd = w.near, w.nd
w.near, w.nd = foundry_WingNearest(v)
-- 0.585: where the nearest will be in 2 s at the rate they close (test-contracts:
-- two crossing to new slots went from 35 m to 11 m in a second; 3 s ahead)
w.soon = w.nd
if w.nd and pnd and pnear == w.near and pnd > w.nd and pnd - w.nd < 60 then w.soon = w.nd - 3 * (pnd - w.nd) end   -- (no aircraft closes 60 m/s: a jump)
if w.soon and w.soon < 0 then w.soon = 0 end
local nw = w.near and tFoundryWings[w.near]
-- the later wing gives way (stops where it is and climbs, breaks off); the earlier goes on, so they part
w.yield = w.soon and w.soon < w.o.sep and (not nw or nw.dead or (nw.j or 0) < (w.j or 0)) or false
if not Utility_DoesActorExist(o.target) then return end
local tx, ty, tz = Actor_GetPosition(o.target)
-- the target's heading, from how it moved (kept while it hovers)
local hd = tFoundryWingHead[o.target]
if not hd then
local fx, fz = tx - x, tz - z
local l = foundry_Root(fx * fx + fz * fz)
if l < 1 then fx, fz, l = 0, 1, 1 end
hd = { lx = tx, lz = tz, fx = fx / l, fz = fz / l, t = -1 }
tFoundryWingHead[o.target] = hd
end
if hd.t ~= w.t then
local mx, mz = tx - hd.lx, tz - hd.lz
local l = foundry_Root(mx * mx + mz * mz)
if l > 2 then hd.fx, hd.fz = mx / l, mz / l end
hd.lx, hd.lz, hd.t = tx, tz, w.t
end
local td = foundry_WingDist(v, o.target)
-- attacking: until the foe is down, out of reach, or 40 s
if w.state == 'attack' then
local f = w.foe
local fd = foundry_WingDist(v, f)
local why = nil
if not Utility_DoesActorExist(f) or not Actor_IsAlive(f) then why = 'down'
elseif td and td > o.leash then why = 'breaking off: ' .. o.target .. ' ' .. foundry_Tenths(td) .. ' m away'
elseif fd and fd > o.range * 1.5 then why = 'breaking off: out of reach, ' .. foundry_Tenths(fd) .. ' m'
elseif w.yield then why = 'breaking off: within ' .. foundry_Tenths(w.nd) .. ' m of ' .. tostring(w.near) .. ', closing'   -- 0.585
elseif w.t - w.ft >= 40 then why = 'breaking off: not down in 40 s' end
if Utility_DoesActorExist(f) and Actor_GetHitPoints then
local hp = Actor_GetHitPoints(f)
if hp and w.fhp and hp < w.fhp then w.hits = w.hits + 1 end
w.fhp = hp
end
if why then
foundry_Note('wing: ' .. v .. '\\'s target ' .. f .. ' ' .. why .. ' (after ' .. (w.t - w.ft) .. ' s, ' .. w.hits
             .. ' drop(s) in its health seen while attacked); back to its slot')
w.state, w.foe, w.cmd = 'form', nil, nil
w.next = w.t + 3
else return end
end
-- a foe in reach: attack it (0.585: not while still on its way to the target,
-- beyond the leash, nor while too near another aircraft)
if o.foes and w.t >= (w.next or 0) and (not td or td <= o.leash) and not w.yield then
local f, fd = foundry_WingFoe(v, w)
w.next = w.t + 2
if f then
Ai_CommandClearAll(v)
Ai_Command(v, 'Attack', f, 'hiPri')
w.state, w.foe, w.ft, w.hits = 'attack', f, w.t, 0
w.fhp = Actor_GetHitPoints and Actor_GetHitPoints(f)
foundry_Note('wing: ' .. v .. ' attacking ' .. f .. ' at ' .. foundry_Tenths(fd) .. ' m (Attack, hiPri; '
             .. o.target .. ' ' .. foundry_Tenths(td) .. ' m off)')
return
end
end
-- in formation: the slot behind and aside, above the ground and the target
local rx, rz = hd.fz, -hd.fx
local sx = tx - hd.fx * w.back + rx * w.lat
local sz = tz - hd.fz * w.back + rz * w.lat
local g = Utility_GetTerrainHeightAtXZ and Utility_GetTerrainHeightAtXZ(sx, sz) or ty
local sy = g + o.alt
if ty > sy then sy = ty end
sy = sy + w.up
if w.yield or (w.close and w.nd and w.nd < o.sep + 10) then
-- 0.585: only the later of two climbs (both climbing kept them level), and
-- before they meet: at the rate they close, within the separation in 3 s;
-- it holds where it is meanwhile (crossing to its slot is what brought them together)
if w.yield then
sx, sz = x, z
if y > sy then sy = y end
end
sy = sy + 20
if not w.close then
w.close = true
foundry_Note('wing: ' .. v .. ' within ' .. foundry_Tenths(w.nd) .. ' m of ' .. tostring(w.near)
             .. (w.soon < w.nd and (', ' .. foundry_Tenths(w.soon) .. ' m in 3 s at this rate') or '') .. ': holding and climbing 20 m')
end
elseif w.close then w.close = false end
if Utility_DoesActorExist(w.mark) then
Actor_SetPosition(w.mark, sx, sy, sz)
local moved = w.cx and foundry_Root((sx - w.cx) * (sx - w.cx) + (sy - w.cy) * (sy - w.cy) + (sz - w.cz) * (sz - w.cz)) or 999
if not w.cmd or moved > 15 or w.t - w.cmd >= 4 then
Ai_Command(v, 'MoveToActor', w.mark, 1.0, 8, 'hiPri')
w.cmd, w.cx, w.cy, w.cz = w.t, sx, sy, sz
end
end
w.said = w.said + 1
if w.said >= 5 or w.t <= 1 then
w.said = 0
local sd = x and foundry_Root((x - sx) * (x - sx) + (y - sy) * (y - sy) + (z - sz) * (z - sz))
local al = Foundry_AiAlert and Foundry_AiAlert(v)
foundry_Note('wing: ' .. v .. ' ' .. (w.agl and (foundry_Tenths(w.agl) .. ' m over the ground') or 'height not known')
             .. ' (y ' .. foundry_Tenths(y) .. '), ' .. foundry_Tenths(sd) .. ' m from its slot, ' .. o.target .. ' '
             .. foundry_Tenths(td) .. ' m, nearest aircraft ' .. tostring(w.near) .. ' ' .. foundry_Tenths(w.nd) .. ' m, in formation'
             .. (al and (', alert ' .. tostring(al)) or '') .. ', speed ' .. foundry_Tenths(Actor_GetVelocity and Actor_GetVelocity(v)))
end
end
"""


SPAWNLOG_LUA = """
function foundry_SpawnLog()
local s = tFoundrySpawn
s.t = 0
foundry_Note('spawn log: watching ' .. table.getn(s.men) .. ' (' .. s.names .. '), each checked ' .. s.check
             .. ' s after he first exists (1 m off his spot in height or across counts)')
foundry_SpawnTick()
end
function foundry_SpawnXyz(x, y, z)
return '(' .. foundry_Tenths(x) .. ', ' .. foundry_Tenths(y) .. ', ' .. foundry_Tenths(z) .. ')'
end
function foundry_SpawnTick()
local s = tFoundrySpawn
if bFoundryOver then return end
s.t = s.t + 0.5
for i, q in ipairs(s.squads) do
if not q.upAt then
for j, m in ipairs(s.men) do
if m.sq == i and Utility_DoesActorExist(m.n) then q.upAt = s.t break end
end
if not q.upAt and s.t >= (q.next or 30) and (q.said or 0) < 5 then
-- none of the squad in the world yet: where the player is from its first spot
q.next, q.said = s.t + 60, (q.said or 0) + 1
local px, py, pz = Actor_GetPosition('player0')
local d = '?'
for j, m in ipairs(s.men) do
if m.sq == i then
if px then d = foundry_Tenths(foundry_Root((px - m.px) * (px - m.px) + (pz - m.pz) * (pz - m.pz))) end
break
end
end
foundry_Note('spawn: ' .. q.name .. ' none in the world yet, ' .. foundry_Tenths(s.t) .. ' s in (the player '
             .. d .. ' m from its first spot)')
end
end
end
local left = 0
for i, m in ipairs(s.men) do
if not m.done then
local q = s.squads[m.sq]
if not m.at then
if Utility_DoesActorExist(m.n) then
m.at = s.t
local x, y, z = Actor_GetPosition(m.n)
foundry_Note('spawned: ' .. m.n .. ' at ' .. foundry_SpawnXyz(x, y, z) .. ', placed at '
             .. foundry_SpawnXyz(m.px, m.py, m.pz) .. ' (' .. q.name .. ')')
elseif q.upAt and s.t - q.upAt >= s.check then
m.done = true
foundry_Note('spawn: ' .. m.n .. ' NOT spawned (' .. q.name .. ' up ' .. foundry_Tenths(s.t - q.upAt)
             .. ' s, he is not in the world; placed at ' .. foundry_SpawnXyz(m.px, m.py, m.pz) .. ')')
end
elseif s.t - m.at >= s.check then
m.done = true
if not Utility_DoesActorExist(m.n) then
foundry_Note('spawn: ' .. m.n .. ' gone before his check (' .. s.check .. ' s after he spawned)')
else
local x, y, z = Actor_GetPosition(m.n)
local dy = y - m.py
local dh = foundry_Root((x - m.px) * (x - m.px) + (z - m.pz) * (z - m.pz))
local parts = ''
if dy < -1 then
parts = 'fell to y ' .. foundry_Tenths(y) .. ' (' .. foundry_Tenths(-dy) .. ' m below its spot)'
elseif dy > 1 then
parts = 'rose to y ' .. foundry_Tenths(y) .. ' (' .. foundry_Tenths(dy) .. ' m above its spot)'
end
if dh > 1 then
if parts ~= '' then parts = parts .. ', ' end
parts = parts .. 'moved ' .. foundry_Tenths(dh) .. ' m from its spot'
end
if parts == '' then parts = 'on its spot (y ok, ' .. foundry_Tenths(y) .. ')' end
local dead = ''
if not Actor_IsAlive(m.n) then dead = ', dead' end
foundry_Note('spawn: ' .. m.n .. ' ' .. parts .. dead .. ' at ' .. s.check .. ' s; now at ' .. foundry_SpawnXyz(x, y, z))
end
end
if not m.done then left = left + 1 end
end
end
for i, q in ipairs(s.squads) do
if not q.upAt and (q.said or 0) < 5 then left = left + 1 end
end
if left > 0 then Event_RelativeTimer('foundry_SpawnTick', 'b', 0.5) end
end
"""


def _guardpost_lua(doc, squad_members):
    """0.605: a guarded zone's people by name, each with the path he was placed
    with (false: none), given back to him at the stand-down."""
    patrols = getattr(squad_members, "patrols", {})
    post, out = {}, False
    for a in doc.get("actions") or []:
        g = a.get("guards") if isinstance(a, dict) and a.get("do") == "zones" else None
        if g is None or g is False:
            continue
        out = True
        names = []
        if g is True:       # the faction's people near: the contract's own are known by name
            names = list(getattr(squad_members, "own", []))
        else:
            for n in g if isinstance(g, list) else [g]:
                if isinstance(n, str):
                    names += squad_members(n) if ":" in n else [n]
        for n in names:
            post.setdefault(n, patrols.get(n.lower()))
    if not out:
        return ""
    rows = ", ".join(f"[{_lua_str(n)}] = {_lua_str(p) if p else 'false'}" for n, p in post.items())
    return f"tFoundryGuardPost = {{ {rows} }}   -- 0.605: guards, and the path each was placed with\n"


def _spawnlog_lua(doc, squad_members):
    """0.580: "spawn_log": {"squads": ["encounter:squad", ...], "check": 5}.
    Each placed member of those squads: where he first exists against where
    the layer places him, then "check" s later whether he's still on that
    spot (1 m in height or across), or "NOT spawned" if his squad is up
    "check" s and he isn't."""
    sl = doc.get("spawn_log")
    if sl is None:
        return "function foundry_SpawnLog() end   -- no \"spawn_log\"\n"
    what = "\"spawn_log\""
    if not isinstance(sl, dict):
        raise ValueError(f"{what} is {{\"squads\": [\"encounter:squad\", ...], \"check\": seconds}}")
    sqs = sl.get("squads")
    if (not isinstance(sqs, list) or not sqs
            or not all(isinstance(s, str) and s.count(":") >= 1 and all(s.rpartition(":")[::2]) for s in sqs)):
        raise ValueError(f"{what}: \"squads\" is a list of \"encounter:squad\"")
    check = sl.get("check", 5)
    if not isinstance(check, (int, float)) or isinstance(check, bool) or not 0.5 <= check <= 60:
        raise ValueError(f"{what}: \"check\" is seconds (0.5 to 60)")
    placed = getattr(squad_members, "placed", None)
    men, squads = [], []
    for k, sq in enumerate(sqs, 1):
        squads.append(f"{{ name = {_lua_str(sq)} }}")
        got = placed(sq) if placed else [(m, None) for m in squad_members(sq)]
        if not got:
            raise ValueError(f"{what}: squad {sq!r} places no men")
        for name, pos in got:
            if not (isinstance(pos, list) and len(pos) == 3):
                pos = [0, 0, 0]
            men.append(f"{{ n = {_lua_str(name)}, sq = {k}, px = {float(pos[0]):g}, py = {float(pos[1]):g}, pz = {float(pos[2]):g} }}")
    return (f"tFoundrySpawn = {{ check = {float(check):g}, names = {_lua_str(', '.join(sqs))},   -- 0.580: \"spawn_log\"\n"
            f"  squads = {{ {', '.join(squads)} }},\n  men = {{ {', '.join(men)} }} }}\n" + SPAWNLOG_LUA)


RESULTS_LUA = """
-- 0.617: "result_lines", under the pay on the contract-complete screen (Foundry
-- Console draws them). Any script can set one's value by its text at any time
-- before the screen: Foundry_ResultLine('its text', 14)
function foundry_ResultsStart()
if not Foundry_ResultLine then
foundry_Note('result lines: need Foundry Console (Foundry_ResultLine), so none show')
return
end
Foundry_ResultLine()
if Foundry_CountDeaths then
if tFoundryResultArea then Foundry_CountDeaths(tFoundryResultArea.x, tFoundryResultArea.z, tFoundryResultArea.r)
else Foundry_CountDeaths() end
end
for i, r in ipairs(tFoundryResults) do Foundry_ResultLine(r.text, r.value or '') end
end
function foundry_Results()
if not Foundry_ResultLine then return end
for i, r in ipairs(tFoundryResults) do
if r.deaths and Foundry_Deaths then Foundry_ResultLine(r.text, Foundry_Deaths(r.deaths) or 0) end
end
end
"""


def _results_lua(doc):
    """0.617: "result_lines": [{"text": ..., "value": number or text} or
    {"text": ..., "deaths": "all" or a faction}], up to 4, and "deaths_area":
    {"at": [x, z], "within": metres}: only the dead there count."""
    rows, area = doc.get("result_lines"), doc.get("deaths_area")
    if area is not None and not any(isinstance(r, dict) and "deaths" in r for r in rows or []):
        raise ValueError("\"deaths_area\" is for a \"result_lines\" row with \"deaths\"")
    if rows is None:
        return ("function foundry_ResultsStart() if Foundry_ResultLine then Foundry_ResultLine() end end   -- no \"result_lines\"\n"
                "function foundry_Results() end\n")
    if not isinstance(rows, list) or not 1 <= len(rows) <= 4 or not all(isinstance(r, dict) for r in rows):
        raise ValueError("\"result_lines\" is a list of 1 to 4 {\"text\": ..., \"value\" or \"deaths\": ...}")
    out, seen = [], set()
    for k, r in enumerate(rows, 1):
        what = f"result line {k}"
        if set(r) - {"text", "value", "deaths"}:
            raise ValueError(f"{what}: only \"text\", \"value\" and \"deaths\", not {sorted(set(r) - {'text', 'value', 'deaths'})}")
        text, value, deaths = r.get("text"), r.get("value"), r.get("deaths")

        def plain(s, most):
            return isinstance(s, str) and len(s) <= most and all(32 <= ord(ch) < 127 for ch in s)
        if not plain(text, 60) or not text.strip():
            raise ValueError(f"{what}: \"text\" is up to 60 plain characters")
        if text in seen:
            raise ValueError(f"{what}: another has the text {text!r} (a line is known by it)")
        seen.add(text)
        if value is not None and deaths is not None:
            raise ValueError(f"{what}: \"value\" or \"deaths\", not both")
        row = f"text = {_lua_str(text)}"
        if deaths is not None:
            if deaths not in ("all", "civ") + ALL_FACTIONS:
                raise ValueError(f"{what}: \"deaths\" is \"all\", \"civ\" or a faction ({', '.join(ALL_FACTIONS)}), not {deaths!r}")
            row += f", deaths = {_lua_str(deaths)}"
        elif value is not None:
            if isinstance(value, bool) or not (isinstance(value, (int, float)) or plain(value, 30)):
                raise ValueError(f"{what}: \"value\" is a number or up to 30 plain characters")
            row += f", value = {_lua_str(value) if isinstance(value, str) else format(value, 'g')}"
        out.append(f"  {{ {row} }}")
    where = "nil"
    if area is not None:
        at, r = (area.get("at"), area.get("within")) if isinstance(area, dict) else (None, None)

        def num(v):
            return isinstance(v, (int, float)) and not isinstance(v, bool)
        if not (isinstance(at, list) and len(at) == 2 and all(map(num, at)) and num(r) and r > 0):
            raise ValueError("\"deaths_area\" is {\"at\": [x, z], \"within\": metres}")
        where = f"{{ x = {at[0]:g}, z = {at[1]:g}, r = {r:g} }}"
    return "tFoundryResults = {\n" + ",\n".join(out) + f"\n}}\ntFoundryResultArea = {where}\n" + RESULTS_LUA


DAMAGELOG_LUA = """
function foundry_DamageLog()
local d = tFoundryDmg
d.hp, d.n, d.hits = {}, 0, {}
foundry_Note('damage log: watching ' .. table.getn(d.who) .. ' (' .. d.names .. ')'
             .. (d.after and (' until ' .. d.after .. ' ' .. d.kind) or ' to the end')
             .. '; the game\\'s Lua sees health, not who fired: shots fired by one show as hits on the other side')
foundry_DamageTick()
end
function foundry_DamageLook(final)
local d = tFoundryDmg
for i, a in ipairs(d.who) do
if Utility_DoesActorExist(a) then
local hp = Actor_GetHitPoints(a)
local was = d.hp[a]
if was and hp and hp < was then
d.n = d.n + 1
d.hits[a] = (d.hits[a] or 0) + 1
if d.n <= 200 then
foundry_Note('damage: ' .. a .. ' hit, health ' .. foundry_Tenths(was) .. ' -> ' .. foundry_Tenths(hp)
             .. (hp <= 0 and ' (down)' or '') .. ' (by whom: not known)')
end
end
d.hp[a] = hp
end
end
end
function foundry_DamageState(why)
local d = tFoundryDmg
if d.stopped then return end
d.stopped = true
foundry_DamageLook()
foundry_Note('damage log: ' .. d.n .. ' hit(s) on the ' .. table.getn(d.who) .. ' watched, at ' .. why)
for i, a in ipairs(d.who) do
if Utility_DoesActorExist(a) then
local alive = Actor_IsAlive(a)
local hp, mx = Actor_GetHitPoints(a), Actor_GetMaxHitPoints and Actor_GetMaxHitPoints(a)
local wpn = Actor_GetPrimaryEquipedItem and Actor_GetPrimaryEquipedItem(a)
foundry_Note('damage log state: ' .. a .. ': faction ' .. tostring(Ai_GetFaction(a))
             .. ', ' .. (alive and 'alive' or 'dead') .. ', health ' .. (hp and foundry_Tenths(hp) or '?')
             .. (mx and (' of ' .. foundry_Tenths(mx)) or '')
             .. ', weapon ' .. ((wpn and wpn ~= '') and tostring(wpn) or 'none')
             .. ', command ' .. (tFoundryCmdOf[a] or 'none given by the contract')
             .. (tFoundryCrouch[a] and ' (crouched)' or '')
             .. ', hits ' .. (d.hits[a] or 0))
else
foundry_Note('damage log state: ' .. a .. ': not there (removed, or never came)')
end
end
end
function foundry_DamageTick()
local d = tFoundryDmg
if d.stopped then return end
if bFoundryOver then foundry_DamageState('the contract\\'s end') return end
if d.after then
local o = tFoundryActive[d.after]
if o and (d.kind == 'starts' or o.done) then foundry_DamageState(d.after .. ' ' .. d.kind) return end
end
foundry_DamageLook()
Event_RelativeTimer('foundry_DamageTick', 'b', 0.5)
end
"""


def _damagelog_lua(doc, squad_members):
    """0.570: "damage_log": {"targets": [name or "encounter:squad", ...],
    "until": "done:N" or "starts:N"}. Every half second, each hit (a fall in
    health) on one of them, with the health before and after; at "until" (else
    the contract's end) each one's faction, alive, health, weapon, the command
    the contract last gave and its hits. The game's Lua has no event for who
    fired: shots by one side show as hits on the other."""
    dl = doc.get("damage_log")
    if dl is None:
        return "function foundry_DamageLog() end   -- no \"damage_log\"\nfunction foundry_DamageState() end\n"
    what = "\"damage_log\""
    if not isinstance(dl, dict):
        raise ValueError(f"{what} is {{\"targets\": [name or \"encounter:squad\", ...], \"until\": \"done:N\"}}")
    ts = dl.get("targets")
    if not isinstance(ts, list) or not ts or not all(isinstance(t, str) and t for t in ts):
        raise ValueError(f"{what}: \"targets\" is a list of names or \"encounter:squad\"")
    names = [t for t in ts if ":" not in t]
    squads = [t for t in ts if ":" in t]
    after = ""
    u = dl.get("until")
    if u is not None:
        m = re.fullmatch(r"(done|starts):(\d+)", str(u))
        n = len(doc.get("objectives") or [])
        if not m or not 1 <= int(m.group(2)) <= n:
            raise ValueError(f"{what}: \"until\" is \"done:N\" or \"starts:N\", N an objective (1 to {n})")
        after = f", after = 'foundry{m.group(2)}', kind = '{m.group(1)}'"
    label = ", ".join(ts[:4]) + (" ..." if len(ts) > 4 else "")
    return (f"tFoundryDmg = {{ who = {_roster_expr(names, squads, squad_members)}, names = {_lua_str(label)}{after} }}"
            f"   -- 0.570: \"damage_log\"\n" + DAMAGELOG_LUA)


def people_warnings(doc, squad_members):
    """0.471: the build's warnings about a contract's people: more of its own
    than "max_alive" (before any "clear"), and a "clear" of a squad a main
    objective needs."""
    out = []
    most = _max_alive(doc)
    own = list(getattr(squad_members, "own", None) or [])
    spawned = 0
    for a in doc.get("actions") or []:
        if a.get("do") == "spawn":
            spawned += int(a.get("most") or a.get("count") or 1)
    total = len(own) + spawned
    clears = [a for a in doc.get("actions") or [] if a.get("do") == "clear"]
    if most is not None and total > most:
        out.append(f"up to {total} people of its own ({len(own)} in its squads, {spawned} spawned), "
                   f"over \"max_alive\" {most}" + (" unless its \"clear\" actions remove survivors in time"
                                                   if clears else ": a \"clear\" action removes a squad's survivors")
                   + "; its mission log notes each peak over it")
    if (most or total) > AI_AWAKE_LIMIT:
        out.append(f"up to {most or total} people alive at once: the port keeps {AI_AWAKE_LIMIT} AIs awake at most "
                   f"(more are left unscheduled, logged)")
    elif (most or total) > AI_BUSY:
        out.append(f"up to {most or total} people alive at once: once the AIs' time passes the map's \"ai\" "
                   f"\"budget_ms\" (the game's 5 ms a frame) they think less often; the log's \"ai:\" lines "
                   f"show how many, how long and the frame time")
    cleared = {str(s).lower() for a in clears for s in (a.get("squads") or [a.get("squad")]) if s}
    for i, o in enumerate(doc.get("objectives") or [], 1):
        if str(o.get("squad") or "").lower() in cleared and not bonus_amount(o) and o.get("type") not in ("goto",):
            out.append(f"objective {i} needs squad {o['squad']}, which a \"clear\" removes: "
                       f"once cleared, its members can't be found")
    return out


# 0.475: a defend "post": the camera's aim (the press's filming pose, the
# press table's ub_upright_aim_stand and ub_upright_fire: retail's cameraman
# raises his camera, template_pic_digicam, with it), looped there while the
# clock runs (0.490: played again every 2 s)
FILM_CLIP = "all_american_ub_law_upright_aim_idle"
# 0.541: the held reporter never raised his camera (Gaza's sw_sk20, Signal):
# Actor_PlayHumanAnimation plays a clip by name, as retail's cutscenes do,
# outside the actor's animation table, and the AI's own idle replaces an
# upper-body clip played that way. In the world retail plays a handle of
# the actor's table (Actor_PlayHumanAnimationByHandleInGame: casino clubs2's
# 'fb_danger_fidget'); the press table's ub_upright_aim_stand is that raise
# (all_american_ub_law_upright_aim_idle, priority 40, looped).
FILM_HANDLE = "ub_upright_aim_stand"
POST_SPEED = 1.0
# 0.479: what a post is, in the mission's own layer: a copy of retail's
# allies5 journalist's filming spot (an invisible location marker the
# journalist runs to with MoveToActor)
POST_MARKER_FROM = "allies5_dropoff1_film"          # PathMove's speed (0 to 4): urgent


def post_path_name(asset_id, i):
    """The path a defend objective's "post" makes in the mission's own layer
    (not p_ or t_: those are traffic routes)."""
    return f"foundry_post_{asset_id.lower()}_{i}"


def _anchor_field(o, what):
    """0.498 "anchor": metres a vehicle is held within where its path or drop
    ends (Ai_Anchor, as retail's MoveDone anchors its drive-ins at 45)."""
    v = o.get("anchor")
    if v is None or v is False:
        return ""
    if v is True:
        v = 45
    if not isinstance(v, (int, float)) or isinstance(v, bool) or not 0 < v <= 1000:
        raise ValueError(f"{what}: \"anchor\" is metres (above 0 to 1000; true: retail's 45) "
                         "the vehicle is held within where it stops")
    return f", anchor = {float(v):g}"


def watch_marker_name(asset_id, i):
    """0.496: the marker at a post's "watch" spot that the filming reporter's
    AI is turned to (Foundry_AiLookAt), as retail's press AI turns to what
    happens near it."""
    return f"foundry_watch_{asset_id.lower()}_{i}"


def drop_marker_name(asset_id, k):
    """0.522: the marker at a drop's path's last node (action k), that its
    vehicle drives to with MoveToActor when the path stalls."""
    return f"foundry_drop_{asset_id.lower()}_{k}"


def drop_markers(asset_id, doc, paths):
    """[object spec] for the mission's own layer (0.522): each drop whose path
    is in the layer gets the invisible location marker (as a defend post's) at
    its last node."""
    out = []
    for k, a in enumerate(doc.get("actions") or [], 1):
        if not isinstance(a, dict) or a.get("do") != "drop":
            continue
        pdoc = (paths or {}).get(a.get("path"))
        pts = pdoc.get("points") if isinstance(pdoc, dict) else None
        if pts:
            out.append({"from": POST_MARKER_FROM, "name": drop_marker_name(asset_id, k),
                        "position": [float(v) for v in pts[-1]], "yaw": 0.0})
    return out


def wing_marker_name(asset_id, k, j):
    """0.580: the marker wingman j of wing order k flies to (its slot)."""
    return f"foundry_wing_{asset_id.lower()}_{k}_{j}"


def follow_marker_name(asset_id, k):
    """0.578: the marker a parking follow (order k) keeps behind its target:
    its vehicles drive to it with MoveToActor, slowing, as they come in."""
    return f"foundry_follow_{asset_id.lower()}_{k}"


def back_marker_name(asset_id):
    """0.608: the marker someone wedged on his path is sent back to."""
    return f"foundry_back_{asset_id.lower()}"


def has_runner(doc):
    """0.608: someone the standing watch looks at (an escapes fail's or a
    verify's target) may be sent down a oneway path or to board a vehicle."""
    return (any(isinstance(c, dict) and c.get("type") == "escapes" for c in doc.get("fail") or [])
            or any(isinstance(o, dict) and o.get("type") == "verify" for o in doc.get("objectives") or [])) \
        and any(isinstance(o, dict) and (o.get("do") == "board" or (o.get("do") == "path" and o.get("oneway")))
                for o in doc.get("orders") or [])


def back_markers(asset_id, doc, layer_doc):
    """[object spec] for the mission's own layer (0.608): the one marker its
    wedged runners are sent back to, moved as it's needed."""
    if not has_runner(doc):
        return []
    return [{"from": POST_MARKER_FROM, "name": back_marker_name(asset_id),
             "position": _first_position(layer_doc), "yaw": 0.0}]


def _first_position(doc):
    """Any [x, y, z] "position" in a layer doc (where a follow's marker waits
    until it's first moved)."""
    stack = [doc]
    while stack:
        d = stack.pop(0)
        if isinstance(d, dict):
            p = d.get("position")
            if isinstance(p, list) and len(p) == 3 and all(
                    isinstance(v, (int, float)) and not isinstance(v, bool) for v in p):
                return [float(v) for v in p]
            stack.extend(d.values())
        elif isinstance(d, list):
            stack.extend(d)
    return [0.0, 0.0, 0.0]


def follow_markers(asset_id, doc, layer_doc):
    """[object spec] for the mission's own layer (0.578): each follow order
    whose vehicles park gets an invisible location marker (as a defend
    post's), moved behind the target as they come in."""
    out = []
    for k, o in enumerate(doc.get("orders") or [], 1):
        if isinstance(o, dict) and o.get("do") == "follow" and o.get("park", True) is True:
            out.append({"from": POST_MARKER_FROM, "name": follow_marker_name(asset_id, k),
                        "position": _first_position(layer_doc), "yaw": 0.0})
        if isinstance(o, dict) and o.get("do") == "wing":
            # 0.580: one per wingman, moved to its slot by the second
            for j, _t in enumerate(o.get("targets") or [], 1):
                out.append({"from": POST_MARKER_FROM, "name": wing_marker_name(asset_id, k, j),
                            "position": _first_position(layer_doc), "yaw": 0.0})
    return out


def post_markers(asset_id, doc):
    """[object spec] for the mission's own layer (0.479): each defend "post"
    without its own "post_path", a copy of retail's journalist's filming spot
    (an invisible location marker) named post_path_name, that the target runs
    to with MoveToActor as retail's sw_allies5 journalist does. (0.475 used a
    two-point path and PathMove, and Gaza's reporter just stood by the car.)"""
    out = []
    for i, o in enumerate(doc.get("objectives") or [], 1):
        p = o.get("post") if isinstance(o, dict) else None
        if o.get("type") == "defend" and isinstance(p, list) and len(p) == 3 and not o.get("post_path"):
            # 0.486: turned toward "watch" (a placed object's yaw is the heading),
            # as retail's film markers face the action: the journalist's
            # MoveToActor ..., 3 ends facing the way the marker does
            # (sw_allies5 sets no yaw), and a yaw of 0 left Gaza's reporter
            # filming along +z
            # 0.508: "face", a spot the marker faces (with actors to watch)
            w, yaw = o.get("face") or o.get("watch"), 0.0
            if isinstance(w, list) and len(w) == 3 and all(
                    isinstance(v, (int, float)) and not isinstance(v, bool) for v in w):
                yaw = round(math.degrees(math.atan2(float(w[0]) - float(p[0]), float(w[2]) - float(p[2]))), 1)
            out.append({"from": POST_MARKER_FROM, "name": post_path_name(asset_id, i),
                        "position": [float(v) for v in p], "yaw": yaw})
        if o.get("type") == "defend" and isinstance(p, list) and len(p) == 3:
            w = o.get("watch")
            if isinstance(w, list) and len(w) == 3 and all(
                    isinstance(v, (int, float)) and not isinstance(v, bool) for v in w):
                # 0.496: what the camera is pointed at (the same invisible marker)
                out.append({"from": POST_MARKER_FROM, "name": watch_marker_name(asset_id, i),
                            "position": [float(v) for v in w], "yaw": 0.0})
    return out


def _post(asset_id, i, o, objectives, zone_centre):
    """0.475: a defend objective's "post" (Gaza's Eyewitness reporter): the
    Lua fields that run the target there once out of the vehicle, film
    "watch" while the clock runs, and take them back to the vehicle."""
    if not o.get("on_foot"):
        raise ValueError(f"objective {i}: \"post\" needs \"on_foot\": true (the clock runs while they film there)")
    p = o["post"]
    if not (isinstance(p, list) and len(p) == 3 and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in p)):
        raise ValueError(f"objective {i}: \"post\" is [x, y, z], where they film from")
    x, y, z = (float(v) for v in p)
    path = o.get("post_path")
    if path is not None and (not isinstance(path, str) or not path):
        raise ValueError(f"objective {i}: \"post_path\" names a path in the mission's layer (its last point the post)")
    speed = o.get("post_speed", POST_SPEED)
    if isinstance(speed, bool) or not isinstance(speed, (int, float)) or not 0 < speed <= 1:
        raise ValueError(f"objective {i}: \"post_speed\" is the move's speed, above 0 to 1 (default {POST_SPEED:g}, "
                         f"a run; retail's journalist 1.0)")
    out = f", post = {{ {x:.2f}, {y:.2f}, {z:.2f} }}, "
    out += (f"ppath = {_lua_str(path)}" if path else f"pmark = {_lua_str(post_path_name(asset_id, i))}")
    out += f", pspeed = {speed:g}"
    w = o.get("watch")
    at = None
    if isinstance(w, list) and w and all(isinstance(v, str) and v for v in w):
        # 0.508: actors to film (the camera's attention takes actors only: people
        # and vehicles), the first alive or the nearest alive ("watch_pick")
        out += ", wactors = { " + ", ".join(_lua_str(v) for v in w) + " }"
        pick = o.get("watch_pick", "first")
        if pick not in ("first", "nearest"):
            raise ValueError(f"objective {i}: \"watch_pick\" is \"first\" (the first alive) or \"nearest\" (alive)")
        out += f", wpick = {_lua_str(pick)}"
    elif isinstance(w, list):
        if not (len(w) == 3 and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in w)):
            raise ValueError(f"objective {i}: \"watch\" is [x, y, z], a zone, an actor or a list of actors")
        at = [float(v) for v in w]
        out += f", wmark = {_lua_str(watch_marker_name(asset_id, i))}"
    elif isinstance(w, str) and w:
        at = zone_centre(w) if zone_centre else None
        if at is None:
            out += f", wactor = {_lua_str(w)}"      # an actor: faced from where it is then
    elif w is not None:
        raise ValueError(f"objective {i}: \"watch\" is [x, y, z], a zone, an actor or a list of actors")
    face = o.get("face")
    if face is not None:
        # 0.508: the way they face at the post (the post marker's yaw) when what
        # they watch is actors
        if not (isinstance(face, list) and len(face) == 3
                and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in face)):
            raise ValueError(f"objective {i}: \"face\" is [x, y, z], a spot they face at the post")
        at = [float(v) for v in face]
    if at is not None:
        # the way from the post to it as a heading (0 along +z, 90 along +x),
        # and an actor's yaw for it (180 - heading: missions.player_yaw)
        heading = math.degrees(math.atan2(at[0] - x, at[2] - z))
        out += f", wyaw = {player_yaw(heading):.1f}, wx = {at[0]:.2f}, wz = {at[2]:.2f}"
    # 0.497 "film_free" (default true): while filming they're left to their own
    # AI (no Wait order, clip or yaw corrections), its attention turned to
    # "watch": Gaza's ambient press, with no orders, point their cameras and
    # the held reporter didn't. false: the 0.490 hold (Wait, clip, yaw).
    free = o.get("film_free", True)
    if free not in (True, False):
        raise ValueError(f"objective {i}: \"film_free\" is true (their own AI films) or false (held: Wait, clip, yaw)")
    if not free:
        out += ", hold = true"
    # 0.507 "film_anchor" (metres, default 1; false: none): one left to their
    # own AI is put on the post and anchored there (Ai_Anchor: 0x11E790 sets
    # the AI's anchor at where they stand, 1 m at least, as the templates'
    # anchorDistance/anchorStrength do: Gaza's shelterers stay put on 2 and
    # 1), so the press AI aims the camera but can't walk off; unanchored
    # (Ai_Unanchor: 2,000 m, the templates' own) before each move away
    anchor = o.get("film_anchor", 1 if free else False)
    if anchor is not False:
        if not free:
            raise ValueError(f"objective {i}: \"film_anchor\" is for one left to their own AI (\"film_free\": true)")
        if isinstance(anchor, bool) or not isinstance(anchor, (int, float)) or not 1 <= anchor <= 50:
            raise ValueError(f"objective {i}: \"film_anchor\" is metres they're held within at the post, 1 to 50 "
                             f"(the game's least is 1), or false (none)")
        strength = o.get("film_anchor_strength", 1)
        if isinstance(strength, bool) or not isinstance(strength, (int, float)) or not 0 < strength <= 1:
            raise ValueError(f"objective {i}: \"film_anchor_strength\" is above 0, up to 1 (default 1; the game's .45)")
        out += f", anchor = {float(anchor):g}, astr = {float(strength):g}"
    clip = o.get("film_clip", False)
    if clip is not False:
        if not isinstance(clip, str) or not clip:
            raise ValueError(f"objective {i}: \"film_clip\" is a clip's name, or false (none)")
    handle = o.get("film_handle", FILM_HANDLE if not free and clip is False else False)
    if handle is not False and (not isinstance(handle, str) or not handle):
        raise ValueError(f"objective {i}: \"film_handle\" is a handle of the actor's animation table "
                         f"(default {FILM_HANDLE} when held), or false (none)")
    if handle is not False:
        out += f", clip = {_lua_str(handle)}, byhandle = true"
        # 0.554 "film_hold": the handle plays once (the game's
        # Actor_PlayHumanAnimationByHandleInGame takes no loop flag: Gaza's
        # reporter lowered the camera after 2 s, raised again on the replay);
        # once it ends, this clip by name, looped, holds the camera up
        hold = o.get("film_hold", FILM_CLIP)
        if hold is not False and (not isinstance(hold, str) or not hold):
            raise ValueError(f"objective {i}: \"film_hold\" is a clip's name, looped after the raise "
                             f"(default {FILM_CLIP}), or false (the raise played again each time it ends)")
        if hold is not False:
            out += f", holdclip = {_lua_str(hold)}"
    elif clip is not False:
        out += f", clip = {_lua_str(clip)}"
    vehicle = o.get("vehicle")
    if vehicle is None:
        # the vehicle of the last deliver before it (the one they came in)
        vehicle = next((p.get("vehicle") for p in reversed(objectives[:i - 1])
                        if isinstance(p, dict) and p.get("type") == "deliver" and p.get("vehicle")), None)
    if vehicle is not None and not (isinstance(vehicle, str) and vehicle):
        raise ValueError(f"objective {i}: \"vehicle\" names the vehicle they go back to")
    back = o.get("back_in", True)
    if back not in (True, False):
        raise ValueError(f"objective {i}: \"back_in\" is true (done once they're seated again) or false")
    if vehicle:
        out += f", veh = {_lua_str(vehicle)}"
        if back:
            out += ", backin = true"
    elif o.get("back_in"):
        raise ValueError(f"objective {i}: \"back_in\" needs a \"vehicle\" (or a deliver objective before it)")
    return out


def objectives_script(asset_id, doc, squad_members, layers=(), zone_centre=None):
    """A mission script (Lua 5.0) for a mission file's "objectives":

      {"type": "destroy", "text": ..., "targets": [names]} or "squad": "Squad1"
          (the squad's members, by squad_members(name)); marked in the world
          and on the minimap, with a counter;
      {"type": "goto", "text": ..., "zone": name}: reach a zone (boundary).

    Main objectives are done one after another, then the mission completes.
    An objective with "bonus": <dollars> is a bonus objective, as retail's
    (BON_OBJ_*, secondary markers): optional, active from the start alongside
    the main ones; when the contract completes it pays the flat bonus
    (mission.ini BonusFee before the rewards) plus the rewards of the bonus
    objectives done, and the rest are shown as failed.

    layers: other layers the objectives use (the mod's map layers, which
    otherwise load only in free roam); the script loads them at its start.
    zone_centre(name): the zone's centre [x, y, z], where a goto objective
    puts its marker (GPS and minimap), or None for no marker.
    """
    objs = doc.get("objectives") or []
    if not objs:
        raise ValueError("a mission needs an objective")
    if not any(not bonus_amount(o) for o in objs):
        raise ValueError("a mission needs a main objective (one without a bonus)")
    fast = [i for i, o in enumerate(objs, 1) if o.get("type") == "fast"]
    if len(fast) > 1:
        raise ValueError(f"objectives {', '.join(map(str, fast))}: a mission has one \"finish fast\" bonus")
    main, bonus = [], []
    main_at = {}            # objective number -> its place among the main objectives
    later_cbs = []          # the callbacks of delayed radio lines, waves and orders

    def delay_of(item, what, table, call, k, letter):
        """', delay = N, cb = ...' for an item with "delay" (seconds after its
        moment; Event_RelativeTimer calls its own callback, which then does it)."""
        if not item.get("delay"):
            return ""
        try:
            d = float(item["delay"])
        except (TypeError, ValueError):
            d = -1
        if d <= 0:
            raise ValueError(f"{what}: \"delay\" is a number of seconds, not {item['delay']!r}")
        cb = f"foundry_Later{letter}{k}"
        later_cbs.append(f"function {cb}() local x = {table}[{k}] x.due = true {call}(x) end")
        return f", delay = {d:g}, cb = '{cb}'"
    dead_sets = {}          # "encounter:squad" a moment waits on -> its members

    def dead_after(name):
        """', after = <squad>' for a "dead:" moment (foundry_Moment('dead', squad))."""
        if name not in dead_sets:
            dead_sets[name] = squad_members(name)
        return f", after = {_lua_str(name)}"
    near_sets = {}          # "<metres>:encounter:squad" a moment waits on -> its members

    moments = {}            # (kind, name) of a world moment (EVENT_MOMENTS) -> its number

    def squad_after(when):
        """', after = ...' for a squad's moment: "dead:" or "near:", or (0.438) a world one."""
        base, gate = split_after(when[1]) if len(when) > 1 else ("", None)
        if gate:
            # 0.504: what it waits for is watched too (a moment of its own)
            g = when_of(gate, len(objs), "a moment's \"after\"")
            if g[0] in AFTER_MOMENTS:
                squad_after(g)
        if when[0] in EVENT_MOMENTS:
            moments.setdefault((when[0], when[1]), len(moments) + 1)
            return f", after = {_lua_str(when[1])}"
        if when[0] == "dead":
            return dead_after(when[1])
        if (when[0], when[1]) not in near_sets:
            near_sets[(when[0], when[1])] = squad_members(base.split(":", 1)[1])
        return f", after = {_lua_str(when[1])}"

    def gate_fields(name):
        """', gw = ..., gn = ...' for a moment with "after" (what opens its watch), or ''."""
        gate = split_after(name)[1]
        if not gate:
            return ""
        g = when_of(gate, len(objs), "a moment's \"after\"")
        gn = f"foundry{g[1]}" if g[0] in ("starts", "done", "held") else g[1]
        return f", gw = '{g[0]}', gn = {_lua_str(gn)}"
    for i, o in enumerate(objs, 1):
        kind = o.get("type")
        if kind not in OBJECTIVE_TYPES:
            raise ValueError(f"objective {i}: type is one of {', '.join(OBJECTIVE_TYPES)}, not {kind!r}")
        head = f"kind = '{kind}', name = 'foundry{i}', key = {_lua_str(objective_key(asset_id, i))}"
        reward = bonus_amount(o)
        if o.get("hold_completion"):
            # 0.572: the contract doesn't complete while this bonus, once
            # started, is still under way (Gaza's sw_allies21: the hostages'
            # escort unpaid, the last primary done on the way out)
            if not reward:
                raise ValueError(f"objective {i}: \"hold_completion\" is for a bonus objective")
            head += ", hold = true"
        if reward:
            head += f", bonus = {reward}"
            when = reveal_of(o, len(objs), i)
            if when[0] in ("starts", "done", "held"):
                head += f", reveal = '{when[0]}', after = 'foundry{when[1]}'"
            elif when[0] == "zone":
                head += f", reveal = 'zone', rzone = {_lua_str(when[1])}"
            elif when[0] in AFTER_MOMENTS:
                head += f", reveal = '{when[0]}'" + squad_after(when)
        if kind in ("destroy", "escort", "subdue", "use", "verify", "board"):
            targets = list(o.get("targets") or [])
            dsquads = ([o["squad"]] if o.get("squad") else [])
            if o.get("squads") is not None:
                # 0.517: several squads, men who join them as it runs counted too
                if (kind != "destroy" or not isinstance(o["squads"], list) or not o["squads"]
                        or not all(isinstance(q, str) and re.fullmatch(r"[A-Za-z0-9_\-]+:[A-Za-z0-9_\-]+", q) for q in o["squads"])):
                    raise ValueError(f"objective {i}: \"squads\" (destroy) is a list of \"encounter:squad\"")
                dsquads += [q for q in o["squads"] if q not in dsquads]
            for q in dsquads:
                targets += [m for m in squad_members(q) if m not in targets]
            expect = o.get("expect")
            if expect is not None:
                if kind != "destroy" or not dsquads:
                    raise ValueError(f"objective {i}: \"expect\" (destroy) needs \"squad\" or \"squads\"")
                if not isinstance(expect, int) or isinstance(expect, bool) or not len(targets) <= expect <= 500 or expect < 1:
                    raise ValueError(f"objective {i}: \"expect\" is how many there will be in all, men who join "
                                     f"the squads as it runs included ({max(1, len(targets))} to 500)")
            if not targets and not expect:
                if kind == "destroy" and any(":" in q for q in dsquads):
                    raise ValueError(f"objective {i}: its squads have no placed men: give \"expect\" (how many "
                                     f"will join them), or it would be done at the first death")
                raise ValueError(f"objective {i}: nothing to {kind} (give \"targets\" or \"squad\")")
            if kind == "destroy" and any(":" in q for q in dsquads):
                row = f"{head}, targets = {_roster_expr(o.get('targets') or [], dsquads, squad_members)}"
                if expect:
                    row += f", expect = {expect}"
                    targets = targets + [None] * (expect - len(targets))     # (for "need")
            else:
                row = f"{head}, targets = {{ {', '.join(_lua_str(t) for t in targets)} }}"
            if kind in ("destroy", "escort") and o.get("need"):
                # destroy: done after this many; escort (0.425): done once this many have arrived,
                # failed once fewer than this many can
                try:
                    need = int(float(o["need"]))
                except (TypeError, ValueError):
                    need = 0
                if not 1 <= need <= len(targets):
                    raise ValueError(f"objective {i}: \"need\" is 1 to {len(targets)} (it has {len(targets)} "
                                     f"target{'s' if len(targets) > 1 else ''}), not {o['need']!r}")
                if need < len(targets):
                    row += f", need = {need}"
            if kind in ("subdue", "use", "board"):
                row += f", lost = {_lua_str(escort_lost_key(asset_id, i))}"     # killed / destroyed instead
            if kind == "subdue" and o.get("extract"):
                row += ", extract = true"                                       # done when flown out
            if kind == "subdue" and o.get("deliver"):
                # or brought into a zone alive (carried, in a vehicle or dropped there)
                zone = o["deliver"]
                if not isinstance(zone, str) or not re.fullmatch(r"[A-Za-z0-9_\-]+", zone):
                    raise ValueError(f"objective {i}: \"deliver\" names the zone to bring the captive into")
                at = zone_centre(zone) if zone_centre else None   # (checks the zone too)
                mark = f", dx = {at[0]:.2f}, dy = {at[1]:.2f}, dz = {at[2]:.2f}" if at else ""
                row += f", dzone = {_lua_str(zone)}{mark}, bring = {_lua_str(bring_key(asset_id, i))}"
            if kind == "use":
                row += f", act = {_lua_str(use_prompt_key(asset_id, i))}"      # the prompt on the object
                if not o.get("breakable"):
                    row += ", tough = true"      # can't be destroyed (only used): "breakable": true for retail's way
            if kind == "verify":
                blip = o.get("blip") or "human"
                if blip not in VERIFY_BLIPS:
                    raise ValueError(f"objective {i}: \"blip\" is one of {', '.join(VERIFY_BLIPS)}, not {blip!r}")
                row += f", blip = '{blip}'"
                if alive_amount(o):
                    row += f", alive = {alive_amount(o)}"                    # paid for each one taken alive
                if o.get("card") is not None:
                    # a Deck of 52 card (a face card's contract): its state, the
                    # verify screen and its bounty, as the deck's number cards
                    from .deck import RANKS, SUITS
                    rank = RANKS.get(str(o["card"]).upper())
                    suit = str(o.get("suit") or "").lower()
                    if rank is None or suit not in SUITS:
                        raise ValueError(f"objective {i}: a card is \"card\": 2 to 10, J, Q, K or A, with "
                                         f"\"suit\": one of {', '.join(SUITS)}")
                    bounty = o.get("bounty", 0)
                    if not isinstance(bounty, (int, float)) or bounty < 0:
                        raise ValueError(f"objective {i}: the card's \"bounty\" is money (paid for a kill; "
                                         "taken alive pays double)")
                    row += f", suit = '{suit}', rank = {rank}, cardpay = {int(bounty)}"
            if kind == "escort":
                # they follow the player; done when every survivor is in the zone
                if not o.get("zone"):
                    raise ValueError(f"objective {i}: an escort objective needs a \"zone\" to bring them to")
                at = zone_centre(o["zone"]) if zone_centre and o.get("marker", True) else None
                mark = f", x = {at[0]:.2f}, y = {at[1]:.2f}, z = {at[2]:.2f}" if at else ""
                row += f", zone = {_lua_str(o['zone'])}{mark}, lost = {_lua_str(escort_lost_key(asset_id, i))}"
                if o.get("too_far") is not None:
                    # 0.438: retail's "too far from the escortee" (sw_allies5, nw_mafia4: a
                    # warning, and a fail after "far_fail" seconds away)
                    far, fail_s = o.get("too_far"), o.get("far_fail", 0)
                    if not isinstance(far, (int, float)) or isinstance(far, bool) or far <= 0:
                        raise ValueError(f"objective {i}: \"too_far\" is metres from them")
                    if not isinstance(fail_s, (int, float)) or isinstance(fail_s, bool) or fail_s < 0:
                        raise ValueError(f"objective {i}: \"far_fail\" is seconds away before it fails (0: never)")
                    row += f", far = {float(far):g}, fartext = {_lua_str(far_key(asset_id, i))}"
                    if fail_s:
                        row += f", farfail = {float(fail_s):g}, farlost = {_lua_str(far_key(asset_id, i) + '.lost')}"
                cu = o.get("catch_up")
                if cu is not None and cu is not False:
                    # 0.485: the engine's Follow lets them fall behind; one too far
                    # back runs to the player (MoveToActor), then follows again
                    if cu is True:
                        cu = {}
                    if not isinstance(cu, dict) or set(cu) - {"beyond", "speed", "every", "path", "path_speed"}:
                        raise ValueError(f"objective {i}: \"catch_up\" is true or {{\"beyond\": metres, "
                                         f"\"speed\": 0 to 1, \"every\": seconds, \"path\": a path's name, "
                                         f"\"path_speed\": 0 to 4}}")
                    beyond, speed, every = cu.get("beyond", 10), cu.get("speed", 1), cu.get("every", 3)
                    for k, v, top in (("beyond", beyond, 500), ("speed", speed, 1), ("every", every, 60)):
                        if not isinstance(v, (int, float)) or isinstance(v, bool) or not 0 < v <= top:
                            raise ValueError(f"objective {i}: \"catch_up\" \"{k}\" is above 0, up to {top}"
                                             + (" (1: a run)" if k == "speed" else ""))
                    row += f", cbeyond = {float(beyond):g}, cspeed = {float(speed):g}, cevery = {float(every):g}"
                    if o.get("follow_speed") is not None:
                        raise ValueError(f"objective {i}: \"follow_speed\" or \"catch_up\", not both")
                    # 0.506: "path": one behind walks the path (PathMove from its
                    # nearest node, one way: toward the escort's end) where
                    # MoveToActor finds no way round, then follows again
                    if cu.get("path") is not None:
                        cpath, cps = cu["path"], cu.get("path_speed", 2)
                        if not isinstance(cpath, str) or not cpath.strip():
                            raise ValueError(f"objective {i}: \"catch_up\" \"path\" is a path's name, laid from "
                                             f"where they're held toward the escort's zone")
                        if not isinstance(cps, (int, float)) or isinstance(cps, bool) or not 0 < cps <= 4:
                            raise ValueError(f"objective {i}: \"catch_up\" \"path_speed\" is above 0, up to 4")
                        row += f", cpath = {_lua_str(cpath.strip())}, cpspeed = {float(cps):g}"
                        # 0.611: its nodes: one sent along it goes on from the next ahead of him
                        pp = getattr(zone_centre, "path_points", None) if zone_centre else None
                        pts = pp(cpath.strip()) if pp else None
                        if pts and 2 <= len(pts) <= 300:
                            row += ", cpts = { " + ", ".join(f"{float(q[0]):.1f}, {float(q[2]):.1f}" for q in pts) + " }"
                # 0.534: how they keep up (foundry_Pace); with "catch_up" that does
                pace = o.get("follow_speed", "match")
                if pace not in FOLLOW_SPEEDS:
                    raise ValueError(f"objective {i}: \"follow_speed\" is match (keep up with the player: the "
                                     f"default), run or walk (the engine's Follow)")
                if cu is None or cu is False:
                    row += f", pace = '{pace}'"
            row = f"{{ {row} }}"
        elif kind == "kill":
            # how many of some kinds of thing die (by model: Event_OdfHitPointsLessThan, as retail's
            # destroy challenges count them), wherever they are
            kinds = [str(k).strip().lower() for k in (o.get("kinds") or []) if str(k).strip()]
            if not kinds:
                raise ValueError(f"objective {i}: a kill objective needs \"kinds\" (model names, like "
                                 f"nk_hum_soldier)")
            try:
                need = int(float(o.get("need") or 0))
            except (TypeError, ValueError):
                need = 0
            if need < 1:
                raise ValueError(f"objective {i}: a kill objective needs \"need\" (how many), not {o.get('need')!r}")
            row = f"{{ {head}, kinds = {{ {', '.join(_lua_str(k) for k in kinds)} }}, need = {need} }}"
        elif kind == "identify":
            # 0.438: look at each of them (Event_ActorInFocus: retail's nw_mafia5 marks, the
            # Deck's unidentified cards), each marked; done when they're all seen
            targets = list(o.get("targets") or [])
            if o.get("squad"):
                targets += squad_members(o["squad"])
            if not targets:
                raise ValueError(f"objective {i}: nothing to identify (give \"targets\" or \"squad\")")
            row = f"{{ {head}, targets = {{ {', '.join(_lua_str(t) for t in targets)} }} }}"
        elif kind == "sell":
            # 0.438: sell a vehicle of a kind at a shop (Event_OdfSold, as sw_mafia1's)
            sold = str(o.get("kind") or "").strip()
            if not re.fullmatch(r"[A-Za-z0-9_\-]+", sold):
                raise ValueError(f"objective {i}: a sell objective needs \"kind\" (the vehicle's model, like "
                                 f"nk_veh_frog7)")
            try:
                need = int(float(o.get("need") or 1))
            except (TypeError, ValueError):
                need = 0
            if need < 1:
                raise ValueError(f"objective {i}: \"need\" is how many to sell (1 or more)")
            later_cbs.append(f"function foundry_Sold{i}() foundry_SoldHit('foundry{i}') end")
            row = f"{{ {head}, odf = {_lua_str(sold)}, need = {need}, scb = 'foundry_Sold{i}' }}"
        elif kind in ("defend", "collect"):
            targets = list(o.get("targets") or [])
            if o.get("squad"):
                targets += squad_members(o["squad"])
            if not targets:
                raise ValueError(f"objective {i}: nothing to {kind} (give \"targets\"" + (" or \"squad\")" if kind == "defend" else ")"))
            row = f"{head}, targets = {{ {', '.join(_lua_str(t) for t in targets)} }}"
            need = len(targets)
            if o.get("need"):
                # defend: this many must live; collect: done after this many
                try:
                    need = int(float(o["need"]))
                except (TypeError, ValueError):
                    need = 0
                if not 1 <= need <= len(targets):
                    raise ValueError(f"objective {i}: \"need\" is 1 to {len(targets)}, not {o['need']!r}")
            if kind == "defend":
                # keep them alive while a clock counts down; done when it runs out
                seconds = float(o.get("seconds") or 0)
                if seconds <= 0:
                    raise ValueError(f"objective {i}: a defend objective needs \"seconds\"")
                row += f", seconds = {seconds:g}, keep = {need}, lost = {_lua_str(escort_lost_key(asset_id, i))}"
                if o.get("bar"):
                    # 0.438: their health as retail's bar ('[bar%d]', nw_mafia4's Josef)
                    row += f", bar = {_lua_str(objective_key(asset_id, i) + '.bar')}"
            elif need < len(targets):
                row += f", need = {need}"
            row = f"{{ {row} }}"
        elif kind == "fast":
            # a bonus for completing the contract within "seconds" of it being shown (a clock counts down)
            seconds = float(o.get("seconds") or 0)
            if not reward or seconds <= 0:
                raise ValueError(f"objective {i}: a finish-fast objective is a bonus (\"bonus\") with \"seconds\"")
            row = f"{{ {head}, seconds = {seconds:g}" + (", scaled = true" if o.get("scaled") else "") + " }"
        elif kind == "unless":
            # 0.504: a bonus kept unless something loses it (a "lose" action, a
            # fail condition's "bonus"): no targets, no marker; paid as the contract completes
            if not reward:
                raise ValueError(f"objective {i}: an \"unless\" objective is a bonus (\"bonus\"), lost by a \"lose\" "
                                 f"action or a fail condition's \"bonus\"")
            if o.get("targets") or o.get("squad"):
                raise ValueError(f"objective {i}: an \"unless\" objective has no targets (nothing is marked)")
            row = f"{{ {head} }}"
        elif kind == "hold":
            # stay in a zone for "seconds"; leaving resets the clock
            seconds = float(o.get("seconds") or 0)
            if not o.get("zone") or seconds <= 0:
                raise ValueError(f"objective {i}: a hold objective needs a \"zone\" and \"seconds\"")
            at = zone_centre(o["zone"]) if zone_centre and o.get("marker", True) else None
            mark = f", x = {at[0]:.2f}, y = {at[1]:.2f}, z = {at[2]:.2f}" if at else ""
            # 0.607: "with": people who must be in it too for the clock to run
            mates = o.get("with") if o.get("with") is not None else []
            if not isinstance(mates, list) or not all(isinstance(a, str) and re.fullmatch(r"[A-Za-z0-9_\-]+", a) for a in mates):
                raise ValueError(f"objective {i}: \"with\" is a list of actors' names")
            mates = list(mates)
            if o.get("with_squad"):
                mates += [m for m in squad_members(o["with_squad"]) if m not in mates]
            if not mates and (o.get("with") is not None or o.get("with_squad")):
                raise ValueError(f"objective {i}: nobody in \"with\" / \"with_squad\"")
            if "player0" in mates:
                raise ValueError(f"objective {i}: \"with\" names the others; the player always has to be in the zone")
            if o.get("with_text") is not None and not (mates and isinstance(o["with_text"], str) and o["with_text"].strip()):
                raise ValueError(f"objective {i}: \"with_text\" is the line shown while they're missing (with \"with\" or \"with_squad\")")
            also = (f", with = {{ {', '.join(_lua_str(m) for m in mates)} }}, withtext = {_lua_str(with_key(asset_id, i))}"
                    if mates else "")
            row = f"{{ {head}, zone = {_lua_str(o['zone'])}{mark}, seconds = {seconds:g}{also} }}"
        elif kind == "deliver":
            # get a vehicle (a named object) into a zone; failed if it's destroyed.
            # 0.538: "vehicles": several, each marked; done when "need" (default
            # all) are in, failed once too few are left (Gaza's sw_allies24 column)
            vehs = o.get("vehicles")
            if vehs is not None and (o.get("vehicle") or not isinstance(vehs, list) or not vehs or not all(
                    isinstance(v, str) and re.fullmatch(r"[A-Za-z0-9_\-]+", v) for v in vehs) or len(set(vehs)) != len(vehs)):
                raise ValueError(f"objective {i}: \"vehicles\" is a list of different vehicle names (instead of \"vehicle\")")
            if not (o.get("vehicle") or vehs) or not o.get("zone"):
                raise ValueError(f"objective {i}: a deliver objective needs a \"vehicle\" (or \"vehicles\") and a \"zone\"")
            at = zone_centre(o["zone"]) if zone_centre and o.get("marker", True) else None
            mark = f", x = {at[0]:.2f}, y = {at[1]:.2f}, z = {at[2]:.2f}" if at else ""
            if vehs:
                need = o.get("need", len(vehs))
                if not isinstance(need, int) or isinstance(need, bool) or not 1 <= need <= len(vehs):
                    raise ValueError(f"objective {i}: \"need\" is how many of the vehicles must arrive (1 to {len(vehs)})")
                row = (f"{{ {head}, targets = {{ {', '.join(_lua_str(v) for v in vehs)} }}, need = {need}, "
                       f"zone = {_lua_str(o['zone'])}{mark}, lost = {_lua_str(escort_lost_key(asset_id, i))} }}")
            else:
                # 0.539: "landed": an aircraft counts only once set down in the zone
                landed = o.get("landed", False)
                if landed not in (True, False):
                    raise ValueError(f"objective {i}: \"landed\" is true (done only once it's set down in the zone) or false")
                # 0.589 (Air Superiority: "require you get out of the apache"): "exit":
                # done only once landed and the player is out of it
                ex = o.get("exit", False)
                if ex not in (True, False) or (ex and not landed):
                    raise ValueError(f"objective {i}: \"exit\" is true (done once landed and the player is out of it), with \"landed\": true")
                if o.get("exit_text") is not None and not (ex and isinstance(o["exit_text"], str) and o["exit_text"].strip()):
                    raise ValueError(f"objective {i}: \"exit_text\" is the line shown while landed with the player aboard (with \"exit\": true)")
                row = (f"{{ {head}, vehicle = {_lua_str(o['vehicle'])}, zone = {_lua_str(o['zone'])}{mark}, "
                       f"lost = {_lua_str(escort_lost_key(asset_id, i))}{', landed = true' if landed else ''}"
                       f"{(', exit = true, exittext = ' + _lua_str(exit_key(asset_id, i))) if ex else ''} }}")
        elif kind == "morale":
            # 0.431: retail's Kaesong meter (sw_sk1): it drains, foes killed raise it,
            # friends killed, foes getting into "zone" and the player away from
            # "stay" lower it; empty fails the contract. Done after "seconds" or
            # once every foe is dead ("foes_dead"). Unless "start" is given it
            # carries on from the last morale objective's value
            if reward:
                raise ValueError(f"objective {i}: a morale objective can't be a bonus")

            def squads(key):
                v = o.get(key) or []
                v = [v] if isinstance(v, str) else v
                if not isinstance(v, list) or not all(isinstance(s, str) and ":" in s for s in v):
                    raise ValueError(f"objective {i}: \"{key}\" is \"encounter:squad\" or a list of them")
                out = []
                for s in v:
                    out += [m for m in squad_members(s) if m not in out]
                return out, v
            (foes, foe_sqs), (friends, friend_sqs) = squads("foes"), squads("friends")
            # 0.517: "expect": foes there will be in all (men who join "foes" as it runs)
            mexpect = o.get("expect")
            if mexpect is not None and (not isinstance(mexpect, int) or isinstance(mexpect, bool) or not 1 <= mexpect <= 500
                                        or not foe_sqs):
                raise ValueError(f"objective {i}: \"expect\" is how many foes there will be in all (1 to 500; needs \"foes\")")
            nums = {}
            for k, d in MORALE_DEFAULTS.items():
                v = o.get(k, None if k == "start" else d)
                if v is None:
                    continue
                if not isinstance(v, (int, float)) or isinstance(v, bool) or v < 0 or (k == "start" and not 0 < v <= 100):
                    raise ValueError(f"objective {i}: \"{k}\" is a number" + (" above 0, at most 100" if k == "start" else ", 0 or more"))
                nums[k] = float(v)
            seconds = o.get("seconds")
            if seconds is not None and (not isinstance(seconds, (int, float)) or isinstance(seconds, bool) or seconds <= 0):
                raise ValueError(f"objective {i}: \"seconds\" is how long to hold out")
            if o.get("foes_dead") is not None and not isinstance(o["foes_dead"], bool):
                raise ValueError(f"objective {i}: \"foes_dead\" is true or false")
            if not seconds and not o.get("foes_dead"):
                raise ValueError(f"objective {i}: a morale objective ends after \"seconds\" or with \"foes_dead\": true")
            if o.get("foes_dead") and not foes and not mexpect:
                raise ValueError(f"objective {i}: \"foes_dead\" needs \"foes\"" + (" (their squads have no placed men: "
                                 "give \"expect\")" if foe_sqs else ""))
            row = (f"{head}, foes = {_roster_expr([], foe_sqs, squad_members)}, "
                   f"friends = {_roster_expr([], friend_sqs, squad_members)}, "
                   + (f"expect = {mexpect}, " if mexpect else "")
                   + ", ".join(f"{k} = {v:g}" for k, v in nums.items())
                   + f", meter = {_lua_str(objective_key(asset_id, i) + '.meter')}"
                   + f", lost = {_lua_str(escort_lost_key(asset_id, i))}")
            if seconds:
                row += f", seconds = {float(seconds):g}"
            if o.get("foes_dead"):
                row += ", foesdead = true"
            for key in ("zone", "stay"):
                z = o.get(key)
                if z is None:
                    continue
                if not isinstance(z, str) or not re.fullmatch(r"[A-Za-z0-9_\-]+", z):
                    raise ValueError(f"objective {i}: \"{key}\" is a zone's name")
                at = zone_centre(z) if zone_centre else None     # (checks it; its layer loads with the script)
                row += f", {key} = {_lua_str(z)}"
                if key == "zone" and at and o.get("marker", True):
                    row += f", x = {at[0]:.2f}, y = {at[1]:.2f}, z = {at[2]:.2f}"
            if o.get("stay") is None and o.get("zone"):
                row += f", stay = {_lua_str(o['zone'])}"
            if o.get("zone") or o.get("stay"):
                row += f", leavetext = {_lua_str(objective_key(asset_id, i) + '.leave')}"
            row = f"{{ {row} }}"
        else:
            if not o.get("zone"):
                raise ValueError(f"objective {i}: a goto objective needs a \"zone\"")
            at = zone_centre(o["zone"]) if zone_centre and o.get("marker", True) else None   # "marker": false: none
            mark = f", x = {at[0]:.2f}, y = {at[1]:.2f}, z = {at[2]:.2f}" if at else ""
            row = f"{{ {head}, zone = {_lua_str(o['zone'])}{mark} }}"
        if o.get("on_foot") is not None:
            # 0.428: defend's clock runs only while they're all on foot; an escort
            # member riding in a vehicle hasn't arrived
            if not isinstance(o["on_foot"], bool):
                raise ValueError(f"objective {i}: \"on_foot\" is true or false")
            if o["on_foot"] and kind not in ("defend", "escort"):
                raise ValueError(f"objective {i}: \"on_foot\" is for defend and escort objectives, not {kind}")
            if o["on_foot"]:
                extra = f", foot = true, foottext = {_lua_str(foot_key(asset_id, i))}" if kind == "defend" else ", foot = true"
                row = row[:-1].rstrip() + extra + " }"
        if o.get("post") is not None:
            if kind != "defend":
                raise ValueError(f"objective {i}: \"post\" is for defend objectives, not {kind}")
            row = row[:-1].rstrip() + _post(asset_id, i, o, list(doc.get("objectives") or []), zone_centre) + " }"
        if o.get("label") is not None:
            # 0.427: the objective's text over the people and vehicles it marks
            # (none by default: a long line hung over a reporter's head)
            if not isinstance(o["label"], bool):
                raise ValueError(f"objective {i}: \"label\" is true or false")
            if o["label"]:
                row = row[:-1].rstrip() + ", label = true }"
        if not reward and main and o.get("together"):
            # starts with the main objective before it; the next waits for both
            row = row[:-1].rstrip() + ", together = true }"
        if o.get("either"):
            # 0.440: it and the main objective before it are alternatives: either one done
            # completes the step, and the other is dropped (retail's nw_sk1: destroy or recover)
            if reward or not main:
                raise ValueError(f"objective {i}: \"either\" is for a main objective after another")
            row = row[:-1].rstrip() + (", either = true }" if o.get("together") else ", together = true, either = true }")
        (bonus if reward else main).append(row)
        if not reward:
            main_at[i] = len(main)
    fails = []
    for k, c in enumerate(doc.get("fail") or [], 1):
        kind = c.get("type")
        if kind not in FAIL_TYPES:
            raise ValueError(f"fail condition {k}: type is one of {', '.join(FAIL_TYPES)}, not {kind!r}")
        row = f"kind = '{kind}', reason = {_lua_str(fail_key(asset_id, k))}, cb = 'foundry_Failed{k}'"
        if kind in ("alarm", "hostile", "attacked"):
            # an alarm (a placed alarm box) sounded, or someone turned hostile to the player
            targets = list(c.get("targets") or []) + (squad_members(c["squad"]) if c.get("squad") else [])
            if not targets:
                raise ValueError(f"fail condition {k}: \"{kind}\" needs \"targets\"" + (" or \"squad\"" if kind in ("hostile", "attacked") else ""))
            row += f", targets = {{ {', '.join(_lua_str(t) for t in targets)} }}"
        elif kind == "spotted":
            if c.get("faction") not in FACTIONS:
                raise ValueError(f"fail condition {k}: \"spotted\" needs the \"faction\" ({', '.join(FACTIONS)})")
            row += f", faction = '{c['faction']}'"
        elif kind == "dies":
            targets = list(c.get("targets") or []) + (squad_members(c["squad"]) if c.get("squad") else [])
            if not targets:
                raise ValueError(f"fail condition {k}: nobody to protect (give \"targets\" or \"squad\")")
            row += f", targets = {{ {', '.join(_lua_str(t) for t in targets)} }}"
        elif kind == "timer":
            seconds = float(c.get("seconds") or 0)
            if seconds <= 0:
                raise ValueError(f"fail condition {k}: a timer needs \"seconds\"")
            row += f", seconds = {seconds:g}"
            # 0.583 (Gaza's Lifeline): each leg's time logged, made or missed,
            # with what was left; "route_m" / "test_speed" let test-contracts
            # drive the leg at that pace (it must be made) and at half (missed)
            label = c.get("leg")
            if label is not None and (not isinstance(label, str) or not label.strip()):
                raise ValueError(f"fail condition {k}: \"leg\" is the leg's name, e.g. \"Gate->Shati\"")
            label = label or f"{c.get('from') or 'start'}->{c.get('until') or 'end'}"
            row += f", leg = {_lua_str(label)}"
            rm, ts = c.get("route_m"), c.get("test_speed")
            if (rm is None) != (ts is None):
                raise ValueError(f"fail condition {k}: \"route_m\" and \"test_speed\" go together")
            if rm is not None:
                for key, v in (("route_m", rm), ("test_speed", ts)):
                    if isinstance(v, bool) or not isinstance(v, (int, float)) or v <= 0:
                        raise ValueError(f"fail condition {k}: \"{key}\" is a number over 0")
                if not c.get("until"):
                    raise ValueError(f"fail condition {k}: \"route_m\" needs the leg\'s \"until\" (the deliver it times)")
                row += f", route = {float(rm):g}, tspeed = {float(ts):g}"
            mu = re.fullmatch(r"done:(\d+)", str(c.get("until") or ""))
            if mu and 1 <= int(mu.group(1)) <= len(objs):
                lo = objs[int(mu.group(1)) - 1]
                veh = lo.get("vehicle") or (lo.get("vehicles") or [None])[0]
                if lo.get("type") == "deliver" and veh and lo.get("zone") and zone_centre:
                    at = zone_centre(lo["zone"])
                    row += f", lveh = {_lua_str(veh)}, lzone = {_lua_str(lo['zone'])}, lx = {at[0]:.1f}, lz = {at[2]:.1f}"
        elif kind == "casualties":
            # 0.440: so many of some kinds killed, however they die (retail's nw_allies2 civilians)
            kinds = c.get("kinds")
            if isinstance(kinds, str):
                kinds = [kinds]
            if not isinstance(kinds, list) or not kinds or not all(isinstance(x, str) and x for x in kinds):
                raise ValueError(f"fail condition {k}: \"casualties\" needs \"kinds\" (models, as kill's)")
            most = c.get("most")
            if not isinstance(most, int) or isinstance(most, bool) or most < 0:
                raise ValueError(f"fail condition {k}: \"most\" is how many may die (0 or more)")
            row += (f", kinds = {{ {', '.join(_lua_str(x) for x in kinds)} }}, most = {most}, "
                    f"ccb = 'foundry_Casualty{k}', count = {_lua_str(fail_key(asset_id, k) + '.count')}")
        elif kind == "escapes":
            # one of them reaches a zone (a target running for it: a chase)
            # 0.534: how they run (foundry_Flee): "catchable" (the default) keeps one on
            # a path just slower than the player, "run" at least a run, "walk" as ordered
            flee = c.get("flee_speed", "catchable")
            if flee not in FLEE_SPEEDS:
                raise ValueError(f"fail condition {k}: \"flee_speed\" is catchable (faster, but a bit slower than "
                                 f"the player: the default), run or walk (as their orders say)")
            row += f", flee = '{flee}'"
            targets = list(c.get("targets") or []) + (squad_members(c["squad"]) if c.get("squad") else [])
            if not targets or not c.get("zone"):
                raise ValueError(f"fail condition {k}: \"escapes\" needs \"targets\" or \"squad\", and the \"zone\" "
                                 f"they mustn't reach")
            if zone_centre:
                zone_centre(c["zone"])        # (its layer loads with the script)
            row += f", targets = {{ {', '.join(_lua_str(t) for t in targets)} }}, zone = {_lua_str(c['zone'])}"
            # 0.504: a captive (subdued, carried) or one riding with the player doesn't
            # escape; "aboard": only while in that vehicle
            row += f", ecb = 'foundry_EscapeIn{k}'"
            if c.get("aboard") not in (None, ""):
                if not isinstance(c["aboard"], str):
                    raise ValueError(f"fail condition {k}: \"aboard\" is the vehicle they escape in")
                row += f", aboard = {_lua_str(c['aboard'])}"
        else:
            if not c.get("zone"):
                raise ValueError(f"fail condition {k}: \"leave\" needs the \"zone\" the player must stay in")
            if zone_centre:
                zone_centre(c["zone"])        # (its layer loads with the script)
            row += f", zone = {_lua_str(c['zone'])}"
        if c.get("from") not in (None, "", "start"):
            # when it begins: an objective starts or is done, or the player enters a zone
            when = when_of(c["from"], len(objs), f"fail condition {k}")
            if when[0] in ("starts", "done", "held"):
                row += f", from = '{when[0]}', after = 'foundry{when[1]}'"
            elif when[0] in AFTER_MOMENTS:
                row += f", from = '{when[0]}'" + squad_after(when)
            else:
                row += f", from = 'zone', fzone = {_lua_str(when[1])}"
                if zone_centre:
                    zone_centre(when[1])        # (its layer loads with the script)
        if c.get("until"):
            m = re.fullmatch(r"done:(\d+)", str(c["until"]))
            if not m or not 1 <= int(m.group(1)) <= len(objs):
                raise ValueError(f"fail condition {k}: \"until\" is done:<objective number>, not {c['until']!r}")
            row += f", untilObj = 'foundry{int(m.group(1))}'"
        if c.get("bonus") is not None:
            # 0.440: it loses that bonus objective instead of failing the contract
            n = c["bonus"]
            if not isinstance(n, int) or isinstance(n, bool) or not 1 <= n <= len(objs) or not bonus_amount(objs[n - 1]):
                raise ValueError(f"fail condition {k}: \"bonus\" is the number of a bonus objective")
            row += f", lose = 'foundry{n}'"
        fails.append(f"{{ {row} }}")
    fail_table = ",\n".join("  " + r for r in fails)
    # 0.584 (Gaza's sw_china22: a map ambient airstrike killed the courier the
    # player was after): who the contract needs alive, for a map script to keep
    # its ambient strikes off (Foundry_ContractGuard): objectives' and fail
    # conditions' targets and vehicles, and those orders move or board
    guard = []
    def _guard_add(item):
        if not isinstance(item, dict):
            return
        for key in ("targets", "vehicles"):
            for t in item.get(key) or []:
                if isinstance(t, str) and t not in guard and re.fullmatch(r"[A-Za-z0-9_\-]+", t):
                    guard.append(t)
        for key in ("vehicle",):
            t = item.get(key)
            if isinstance(t, str) and t not in guard and t != "player" and re.fullmatch(r"[A-Za-z0-9_\-]+", t):
                guard.append(t)
        sq = item.get("squad")
        if isinstance(sq, str) and sq:
            try:
                for t in squad_members(sq):
                    if t not in guard:
                        guard.append(t)
            except (ValueError, KeyError, TypeError):
                pass
    for item in list(objs) + list(doc.get("fail") or []) + list(doc.get("orders") or []):
        _guard_add(item)
    guard_table = ", ".join(_lua_str(t) for t in guard[:400])
    # 0.579 (The Crossroads): who's watched to be "stopped" (an escapes target,
    # a verify target): killed or subdued, logged where, how far from the
    # zone they ran for, on foot or aboard what; the contract's vehicles named
    stop_rows, stop_seen = [], {}
    def _stop_add(who, zone):
        if who in stop_seen:
            if zone and not stop_seen[who]:
                stop_seen[who] = zone
            return
        stop_seen[who] = zone
    for c in doc.get("fail") or []:
        if isinstance(c, dict) and c.get("type") == "escapes" and c.get("zone"):
            for t in list(c.get("targets") or []) + (squad_members(c["squad"]) if c.get("squad") else []):
                _stop_add(str(t), str(c["zone"]))
    for o in objs:
        if isinstance(o, dict) and o.get("type") == "verify":
            for t in list(o.get("targets") or []) + (squad_members(o["squad"]) if o.get("squad") else []):
                _stop_add(str(t), None)
    for who, zone in stop_seen.items():
        r = f"{{ a = {_lua_str(who)}"
        at = zone_centre(zone) if zone and zone_centre else None
        if zone:
            r += f", zone = {_lua_str(zone)}"
        if at:
            r += f", zx = {at[0]:.2f}, zz = {at[2]:.2f}"
        stop_rows.append(r + " }")
    veh_names = []
    def _veh_walk(d):
        if isinstance(d, dict):
            for key, v in d.items():
                if key in ("vehicle", "vehicles", "aboard", "veh") :
                    for n in (v if isinstance(v, list) else [v]):
                        if isinstance(n, str) and re.fullmatch(r"[A-Za-z0-9_\-]+", n) and n.lower() != "player" \
                                and n not in veh_names:
                            veh_names.append(n)
                else:
                    _veh_walk(v)
        elif isinstance(d, list):
            for v in d:
                _veh_walk(v)
    if True:                            # (also what an "entered:" actor rides)
        _veh_walk(doc)
        for o in doc.get("orders") or []:
            if isinstance(o, dict) and o.get("do") in ("path", "follow"):
                for n in o.get("targets") or []:
                    if isinstance(n, str) and n not in veh_names:
                        veh_names.append(n)
    stop_table = ", ".join(stop_rows)
    veh_table = ", ".join(_lua_str(n) for n in veh_names[:40])
    # each condition's own callback (the events don't say which one they're for)
    fail_cbs = "".join(f"function foundry_Failed{k}() foundry_FailIf({k}) end\n" for k in range(1, len(fails) + 1))
    fail_cbs += "".join(f"function foundry_EscapeIn{k}(a, z) foundry_EscapeHit({k}, a, z) end\n"
                        for k, c in enumerate(doc.get("fail") or [], 1) if c.get("type") == "escapes")
    fail_cbs += "".join(f"function foundry_Casualty{k}(s, h, b, a, n) foundry_CasualtyHit({k}, n) end\n"
                        for k, c in enumerate(doc.get("fail") or [], 1) if c.get("type") == "casualties")
    # 0.611: "held:<n>" comes only for a bonus the end waits for
    for part in ("radio", "music", "weather", "waves", "orders", "actions"):
        for k, it in enumerate(doc.get(part) or [], 1):
            mh = re.search(r"\bheld:(\d+)", str((it.get("when") if isinstance(it, dict) else "") or ""))
            if mh and 1 <= int(mh.group(1)) <= len(objs) and not objs[int(mh.group(1)) - 1].get("hold_completion"):
                raise ValueError(f"{part} {k}: \"held:{mh.group(1)}\" needs objective {mh.group(1)} to be a bonus "
                                 f"with \"hold_completion\" (the end never waits for it)")
    radio = []
    for k, line in enumerate(doc.get("radio") or [], 1):
        # "end": as the contract completes (it waits for the line)
        when = ("end",) if line.get("when") == "end" else when_of(line.get("when"), len(objs), f"radio line {k}")
        row = f"when = '{when[0]}'"
        if when[0] in ("starts", "done", "held"):
            row += f", after = 'foundry{when[1]}'"
        elif when[0] in AFTER_MOMENTS:
            row += squad_after(when)
        elif when[0] == "zone":
            row += f", zone = {_lua_str(when[1])}"
            if zone_centre:
                zone_centre(when[1])          # (its layer loads with the script)
        sound = str(line.get("sound") or "").strip()
        if sound:
            if not re.fullmatch(r"[A-Za-z0-9_]+\.[A-Za-z0-9_]+", sound):
                raise ValueError(f"radio line {k}: \"sound\" is <bank>.<cue>, like fio.S10START, not {sound!r}")
            row += f", sound = {_lua_str(sound)}"
            # 0.616 (the big mod: its fighters' lines "sound like radio lines, rather than like they're coming
            # from the combatants speaking them"): "from": an actor who says it, heard from where they stand
            # (Audio_PlayVoiceoverCB with the actor, as retail's Ace says his lines from 'card'); radio as
            # before if they're gone. The cue has to be 3D for that ({"3d": true} in its json).
            who = line.get("from")
            if who is not None:
                if not isinstance(who, str) or not who.strip():
                    raise ValueError(f"radio line {k}: \"from\" is the actor who says it, a name, not {who!r}")
                row += f", from = {_lua_str(who.strip())}"
        elif line.get("from") is not None:
            raise ValueError(f"radio line {k}: \"from\" needs a \"sound\" (who says it out loud)")
        elif line.get("text"):
            row += (f", text = {_lua_str(radio_key(asset_id, k))}, "
                    f"cue = {_lua_str(silent_cue(asset_id, k, str(line.get('speaker') or '').strip()))}, "
                    f"secs = {subtitle_seconds(line['text']):.1f}")
        else:
            raise ValueError(f"radio line {k}: give a \"sound\", a \"text\" or both")
        if when[0] != "end":
            row += after_field(line, len(objs), f"radio line {k}") + unless_field(line, f"radio line {k}")
            row += delay_of(line, f"radio line {k}", "tFoundryRadio", "foundry_Say", k, "R")
        radio.append(f"{{ {row} }}")
    radio_table = ",\n".join("  " + r for r in radio)
    music = []
    for k, line in enumerate(doc.get("music") or [], 1):
        what = f"music {k}"
        play = str(line.get("play") or "").strip()
        if play != "normal" and not re.fullmatch(r"[A-Za-z0-9_]+\.[A-Za-z0-9_]+", play):
            raise ValueError(f"{what}: \"play\" is a track (music.Card_Ace) or \"normal\", not {play!r}")
        when = ("end",) if line.get("when") == "end" else when_of(line.get("when"), len(objs), what)
        row = f"when = '{when[0]}'"
        if when[0] in ("starts", "done", "held"):
            row += f", after = 'foundry{when[1]}'"
        elif when[0] in AFTER_MOMENTS:
            row += squad_after(when)
        elif when[0] == "zone":
            row += f", zone = {_lua_str(when[1])}"
            if zone_centre:
                zone_centre(when[1])
        row += f", play = {_lua_str(play)}"
        if when[0] != "end":
            row += delay_of(line, what, "tFoundryMusic", "foundry_PlayMusic", k, "M")
        music.append(f"{{ {row} }}")
    music_table = ",\n".join("  " + r for r in music)
    weather = []
    for k, line in enumerate(doc.get("weather") or [], 1):
        what = f"weather {k}"
        preset = str(line.get("preset") or "").strip()
        if not re.fullmatch(r"[A-Za-z0-9_\-]+", preset):
            raise ValueError(f"{what}: \"preset\" is one of the map's atmosphere presets (summer1) or \"normal\", "
                             f"not {preset!r}")
        when = ("end",) if line.get("when") == "end" else when_of(line.get("when"), len(objs), what)
        row = f"when = '{when[0]}'"
        if when[0] in ("starts", "done", "held"):
            row += f", after = 'foundry{when[1]}'"
        elif when[0] in AFTER_MOMENTS:
            row += squad_after(when)
        elif when[0] == "zone":
            row += f", zone = {_lua_str(when[1])}"
            if zone_centre:
                zone_centre(when[1])
        row += f", preset = {_lua_str(preset)}"
        if when[0] != "end":
            row += delay_of(line, what, "tFoundryWeather", "foundry_SetWeather", k, "S")
        weather.append(f"{{ {row} }}")
    weather_table = ",\n".join("  " + r for r in weather)
    # Squads that appear later: their own layers, loaded at "when".
    waves, wave_of, arrives = [], {}, {}
    for k, w in enumerate(doc.get("waves") or [], 1):
        what = f"wave {k}"
        if w.get("objects") is not None:
            # placed objects that appear later ("objects": [names]): a face
            # card's man only once his objective is up, as retail's card
            # missions bring theirs in
            names = [str(n) for n in w["objects"] or []]
            if not names or w.get("squad"):
                raise ValueError(f"{what}: give \"squad\" (\"encounter:squad\") or \"objects\" ([names]), not both")
            enc = sq = ""
        else:
            enc, _, sq = str(w.get("squad") or "").rpartition(":")
            if not enc or not sq:
                raise ValueError(f"{what}: \"squad\" is \"encounter:squad\" (or \"objects\": [names])")
            names = list(squad_members(w["squad"]) or [])
        for n in names:
            arrives[n] = wave_layer(asset_id, k)
        when = when_of(w.get("when"), len(objs), what)
        row = f"when = '{when[0]}'"
        if when[0] in ("starts", "done", "held"):
            row += f", after = 'foundry{when[1]}'"
        elif when[0] in AFTER_MOMENTS:
            row += squad_after(when)
        elif when[0] == "zone":
            row += f", zone = {_lua_str(when[1])}"
            if zone_centre:
                zone_centre(when[1])
        row += f", layer = {_lua_str(wave_layer(asset_id, k))}"
        row += delay_of(w, what, "tFoundryWaves", "foundry_Wave", k, "W")
        waves.append(f"{{ {row} }}")
        if sq:
            wave_of[(enc.lower(), sq.lower())] = (wave_encounter(enc, k), wave_layer(asset_id, k))
    wave_table = ",\n".join("  " + r for r in waves)
    # who arrives with which later layer: objectives and fail conditions on
    # them wait until it's up (foundry_WaitsFor)
    arrive_table = ", ".join(f"[{_lua_str(n)}] = {_lua_str(l)}" for n, l in sorted(arrives.items()))
    orders = []
    for k, o in enumerate(doc.get("orders") or [], 1):
        what = f"squad order {k}"
        act = o.get("do")
        if act not in ORDER_TYPES:
            raise ValueError(f"{what}: \"do\" is one of {', '.join(ORDER_TYPES)}, not {act!r}")
        # 0.394: "targets" (named actors: placed vehicles, people) instead of a squad
        named = [str(t) for t in (o.get("targets") or [])]
        if o.get("targets") is not None and (not isinstance(o["targets"], list) or not named
                                            or not all(re.fullmatch(r"[A-Za-z0-9_\-]+", t) for t in named)):
            raise ValueError(f"{what}: \"targets\" is a list of actor names")
        if named and o.get("squad"):
            raise ValueError(f"{what}: give \"squad\" or \"targets\", not both")
        if named:
            enc = sq = ""
            members = named
            if act in ("move", "close"):
                raise ValueError(f"{what}: \"{act}\" is a squad order (Squad_Command): give \"squad\"")
        else:
            enc, _, sq = str(o.get("squad") or "").rpartition(":")
            if not enc or not sq:
                raise ValueError(f"{what}: \"squad\" is \"encounter:squad\" (or \"targets\": [names])")
            members = squad_members(o["squad"])         # (and its layer loads with the script)
        when = when_of(o.get("when"), len(objs), what)
        row = f"when = '{when[0]}'"
        if when[0] in ("starts", "done", "held"):
            row += f", after = 'foundry{when[1]}'"
        elif when[0] in AFTER_MOMENTS:
            row += squad_after(when)
        elif when[0] == "zone":
            row += f", zone = {_lua_str(when[1])}"
            if zone_centre:
                zone_centre(when[1])
        if named:
            # named objects of a wave ("waves" "objects"): given once their layer is up
            # (0.615: its own name: `layers` are the ones the script reads at the start)
            up_with = sorted({arrives[n] for n in named if n in arrives})
            wave = ("", up_with[0]) if up_with else None
            row += f", act = '{act}', enc = false, squad = {_lua_str(', '.join(named))}"
        else:
            wave = wave_of.get((enc.lower(), sq.lower()))
            if wave:
                enc = wave[0]            # its own layer's copy of the encounter; given once it's there
            row += f", act = '{act}', enc = {_lua_str(enc)}, squad = {_lua_str(sq)}"
        if wave:
            row += f", wave = {_lua_str(wave[1])}"
        if o.get("stance") is not None:
            # 0.570: "stance": "crouched" on a hold of named people: retail
            # nw_allies3's inspectors (Ai_CommandDefault Wait, time, 'crouched'),
            # set again when they wake; a later order or an escort ends it
            if act != "hold" or str(o["stance"]).lower() != "crouched":
                raise ValueError(f"{what}: \"stance\" is \"crouched\", on a \"hold\" order")
            if not named:
                raise ValueError(f"{what}: \"stance\" needs \"targets\" by name (not a squad)")
            row += ", stance = 'crouched'"
        if act in ("move", "path"):
            if not o.get("to"):
                raise ValueError(f"{what}: \"{act}\" needs \"to\" (a point set letter, or a path's name)")
            row += f", to = {_lua_str(o['to'])}"
        if act == "move":
            # 0.514: "priority": "none" queues the move with no priority, as
            # retail's sw_sk1 MoveAPCSquads (Squad_CommandQueue ... 'TacticalMove',
            # 'M'): they fight whoever they meet on the way. A hiPri move (the
            # default) walks through fire.
            pri = str(o.get("priority") or "hi")
            pri = {"hipri": "hi", "medpri": "med", "lopri": "lo"}.get(pri.lower(), pri)
            if pri not in ("hi", "med", "lo", "none"):
                raise ValueError(f"{what}: \"priority\" is hi (the default: walks through fire), med, lo "
                                 f"or none (retail's advance: fights on the way)")
            row += f", mpri = '{pri}Pri'" if pri != "none" else ", mpri = false"
        if act == "path":
            speed = o.get("speed", 1.0)
            if not isinstance(speed, (int, float)) or isinstance(speed, bool) or not 0 < speed <= 4:
                raise ValueError(f"{what}: \"speed\" is 0 to 4 (1: the actor's normal pace)")
            # (a string, as the path order always gave it: '1.0', tried in game)
            row += f", speed = '{float(speed):.2g}'".replace("'1'", "'1.0'") + (", oneway = true" if o.get("oneway") else "")
            row += _anchor_field(o, what)
            # 0.513: PathMove's words, as the game reads them (Lua_ArgAiCommand
            # 0x11F920): path, speed, then a mode ('roundtrip', 'loop', any other
            # word one way), then 'closestnode' (any other: the first node);
            # the priority last. Before 0.513 a looping order passed 'hiPri' as
            # its mode, so it drove once and stopped.
            pri = o.get("priority", "hi")
            if pri not in ("hi", "med", "lo", "none"):
                raise ValueError(f"{what}: \"priority\" is hi, med, lo or none (retail's drive-ins give none)")
            node = o.get("node", "closest")
            if node not in ("closest", "first"):
                raise ValueError(f"{what}: \"node\" is closest (from the path's nearest point) or first")
            words = ["oneway" if o.get("oneway") else "loop", f"{node}node"] + ([f"{pri}Pri"] if pri != "none" else [])
            row += f", pargs = {{ {', '.join(_lua_str(w) for w in words)} }}" + (", now = true" if o.get("now") else "")
            # 0.591 (Crossroads: the settler tech's driver got out mid-path):
            # "keep_crew" locks the vehicle as retail's convoys are
            # (ActorVehicle_Lock 'prokat', center.lua; the player can't take it
            # either); "must_arrive": test-contracts fails a run it doesn't arrive in
            for flag in ("keep_crew", "must_arrive"):
                if o.get(flag) not in (None, True, False):
                    raise ValueError(f"{what}: \"{flag}\" is true or false")
            row += (", keepcrew = true" if o.get("keep_crew") else "") + (", mustarrive = true" if o.get("must_arrive") else "")
            # 0.580: a oneway path's last point: within 30 m of it counts as
            # arrived (Air Superiority: a helicopter's PathMove never reached
            # command status 3, its "arrived:" never came, and its follow never began)
            pe = getattr(zone_centre, "path_end", None) if zone_centre else None
            end = pe(str(o.get("to"))) if (pe and o.get("oneway")) else None
            if end:
                row += f", pend = {{ {float(end[0]):.2f}, {float(end[2]):.2f} }}"
            # 0.588: its nodes (x, z pairs), for a runner's pacing to re-issue
            # the path only with the nearest node ahead of him (Tunnel Rat)
            pp = getattr(zone_centre, "path_points", None) if zone_centre else None
            pts = pp(str(o.get("to"))) if pp else None      # (a looping one too: Signal, Zourob)
            if pts and 2 <= len(pts) <= 300:
                row += ", pts = { " + ", ".join(f"{float(q[0]):.1f}, {float(q[2]):.1f}" for q in pts) + " }"
                if o.get("oneway") and has_runner(doc):     # 0.608: their heights, for one put on a node
                    row += ", py = { " + ", ".join(f"{float(q[1]):.2f}" for q in pts) + " }"
            # 0.602: its longest pause: one standing that long at a point isn't stuck
            pr = getattr(zone_centre, "path_rest", None) if zone_centre else None
            rest = pr(str(o.get("to"))) if pr else 0
            if rest:
                row += f", rest = {float(rest):g}"
        if act == "wing":
            # 0.580 (Air Superiority: wingmen flew low, into each other, and
            # never fought): aircraft keep a slot each behind the target, a
            # height above the ground, apart from each other, and attack the
            # listed foes in range, back to their slots after
            if not named:
                raise ValueError(f"{what}: \"wing\" needs \"targets\" (the aircraft)")
            target = str(o.get("target") or "player0")
            if not re.fullmatch(r"[A-Za-z0-9_\-]+", target):
                raise ValueError(f"{what}: \"target\" is the actor they fly with (default player0)")

            def wnum(field, default, lo, hi):
                v = o.get(field, default)
                if not isinstance(v, (int, float)) or isinstance(v, bool) or not lo <= v <= hi:
                    raise ValueError(f"{what}: \"{field}\" is metres ({lo} to {hi})")
                return float(v)
            spacing, alt = wnum("spacing", 40, 20, 150), wnum("altitude", 40, 15, 150)
            stack, sep = wnum("stack", 8, 0, 40), wnum("separation", 25, 10, 80)
            rng, leash = wnum("range", 250, 50, 600), wnum("leash", 300, 100, 1000)
            slots = []
            for j in range(1, len(named) + 1):
                rank = (j + 1) // 2
                side = -1 if j % 2 else 1
                slots.append(f"{{ {spacing * rank:g}, {side * spacing * rank:g}, {stack * (j - 1):g} }}")
            eng = o.get("engage") or []
            if isinstance(eng, str):
                eng = [eng]
            if not isinstance(eng, list) or not all(isinstance(e, str) and re.fullmatch(r"[A-Za-z0-9_\-]+(:[A-Za-z0-9_\-]+)?", e) for e in eng):
                raise ValueError(f"{what}: \"engage\" lists \"encounter:squad\" or actor names (the foes they attack)")
            esq = [e for e in eng if ":" in e]
            enames = [e for e in eng if ":" not in e]
            row += (f", target = {_lua_str(target)}, slots = {{ {', '.join(slots)} }}, alt = {alt:g}, sep = {sep:g}, "
                    f"range = {rng:g}, leash = {leash:g}, marks = {{ "
                    + ", ".join(_lua_str(wing_marker_name(asset_id, k, j)) for j in range(1, len(named) + 1)) + " }"
                    + (f", foes = {_roster_expr(enames, esq, squad_members)}, foenames = {_lua_str(', '.join(eng))}" if eng else ""))
        if act == "follow":
            target = str(o.get("target") or "player0")
            if not re.fullmatch(r"[A-Za-z0-9_\-]+", target):
                raise ValueError(f"{what}: \"target\" is the actor to follow (default player0)")
            row += f", target = {_lua_str(target)}"
            # 0.511: vehicles park round the target and never get lost (The
            # Exchange: an escort circled the player, then was gone)
            park = o.get("park", True)
            if park not in (True, False):
                raise ValueError(f"{what}: \"park\" is true (vehicles park round the target; the default) or false")
            if not park and o.get("trail"):
                raise ValueError(f"{what}: \"trail\" parks behind the target by itself: leave \"park\" out")
            if park:
                ring = o.get("ring", [10, 20])
                if (not isinstance(ring, list) or len(ring) != 2
                        or not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in ring)
                        or not 3 <= ring[0] <= ring[1] <= 100):
                    raise ValueError(f"{what}: \"ring\" is [nearest, farthest] metres round the target (3 to 100)")
                resume = o.get("resume", 30)
                if not isinstance(resume, (int, float)) or isinstance(resume, bool) or not 5 <= resume <= 300:
                    raise ValueError(f"{what}: \"resume\" is metres (5 to 300): the target this far off, a parked one follows again")
                if resume <= ring[1]:
                    raise ValueError(f"{what}: \"resume\" ({resume} m) must be beyond the ring ({ring[1]} m)")
                # (0.592: a trail follower drives; a car's catch-up has never held
                # in any of Gaza's logs, its body staying where it was)
                catch = o.get("catch_up", False if o.get("trail") else 150)
                if catch is not False and (not isinstance(catch, (int, float)) or isinstance(catch, bool) or catch < resume + 20):
                    raise ValueError(f"{what}: \"catch_up\" is metres behind before it's brought up behind the target "
                                     f"(more than \"resume\" + 20), or false")
                row += (f", park = true, ring1 = {float(ring[0]):g}, ring2 = {float(ring[1]):g}, resume = {float(resume):g}, "
                        f"catch = {float(catch) if catch is not False else 0:g}, nmembers = {len(members)}")
                if act == "follow":
                    row += f", mark = {_lua_str(follow_marker_name(asset_id, k))}"     # 0.578: the approach's
                # 0.592 (Lifeline: the second aid truck ran into the player or
                # drove off in odd directions): "trail" keeps a ground vehicle on
                # the target's own route, a gap behind, never aimed at the target
                trail = o.get("trail", False)
                if trail is not False and trail is not True and (
                        isinstance(trail, bool) or not isinstance(trail, (int, float)) or not 12 <= trail <= 60):
                    raise ValueError(f"{what}: \"trail\" is true (20 m behind on the target's own route), "
                                     f"the metres behind (12 to 60), or false")
                if trail is not False:
                    if act != "follow" or len(members) != 1:
                        raise ValueError(f"{what}: \"trail\" is for a follow order with one vehicle (one order each)")
                    row += f", trail = {20.0 if trail is True else float(trail):g}"
        if act == "follow":
            # 0.534: how they keep up (foundry_Pace: people re-ordered to run or
            # sprint when behind; vehicles flat out when far behind)
            pace = o.get("follow_speed", "match")
            if pace not in FOLLOW_SPEEDS:
                raise ValueError(f"{what}: \"follow_speed\" is match (keep up with the target: the default), "
                                 f"run or walk (the engine's Follow)")
            row += f", pace = '{pace}'"
        elif o.get("follow_speed") is not None:
            raise ValueError(f"{what}: \"follow_speed\" is for \"follow\"")
        if o.get("target_squad") is not None and act != "attack":
            raise ValueError(f"{what}: \"target_squad\" is for \"attack\"")
        if o.get("target") is not None and act not in ("attack", "follow", "wing"):
            raise ValueError(f"{what}: \"target\" is for \"attack\", \"follow\" and \"wing\"")
        if act == "attack":
            # 0.430: someone other than the player (retail: sw_china5's tank on the
            # vehicles, sw_mafia2's squads on the helicopter), or a squad's members
            # one at a time, the next once the last is down (foundry_AttackTick)
            if o.get("target") is not None and o.get("target_squad") is not None:
                raise ValueError(f"{what}: give \"target\" or \"target_squad\", not both")
            if o.get("target") is not None:
                target = str(o["target"])
                if not re.fullmatch(r"[A-Za-z0-9_\-]+", target):
                    raise ValueError(f"{what}: \"target\" is the actor to attack (default player0)")
                row += f", target = {_lua_str(target)}"
            elif o.get("target_squad") is not None:
                # 0.545: a list too (one pick order over every wave of attackers)
                tss = o["target_squad"] if isinstance(o["target_squad"], list) else [o["target_squad"]]
                waves = []
                for ts in tss:
                    tenc, _, tsq = str(ts).rpartition(":")
                    if not isinstance(ts, str) or not tenc or not tsq:
                        raise ValueError(f"{what}: \"target_squad\" is \"encounter:squad\" or a list of them")
                    fwave = wave_of.get((tenc.lower(), tsq.lower()))
                    waves.append(fwave[1] if fwave else None)
                if not tss:
                    raise ValueError(f"{what}: \"target_squad\" is \"encounter:squad\" or a list of them")
                row += (f", foesquad = {_lua_str(', '.join(tss))}, fkeys = {{ {', '.join(f'[{_lua_str(t)}] = true' for t in tss)} }}, "
                        f"foes = {_roster_expr([], [str(t) for t in tss], squad_members)}")
                # waiting for the attackers to arrive: every squad a wave, none up yet
                if all(waves):
                    row += f", fwave = {{ {', '.join(_lua_str(w) for w in dict.fromkeys(waves))} }}"
            # 0.515: "pick": "seen" (Hold the Fence: attackers ran to the fence for a
            # defender behind a wall and stood): every 3 s the nearest living foe
            # one of them can see (Foundry_Sees, line of sight), else the nearest;
            # Attack again when the pick changes, as retail's KillEmAll
            pick = o.get("pick")
            if pick is not None or o.get("player") is not None or o.get("range") is not None:
                if pick not in ("seen", "seen_only"):
                    raise ValueError(f"{what}: \"pick\" is \"seen\" (the nearest foe one of them can see, looked at every 3 s, "
                                     f"else the nearest) or \"seen_only\" (0.545: no order while they see none)")
                if o.get("target_squad") is None:
                    raise ValueError(f"{what}: \"pick\" needs \"target_squad\" (the foes to pick from)")
                if o.get("player", False) not in (True, False):
                    raise ValueError(f"{what}: \"player\" is true (the player is one of the foes too) or false")
                rng = o.get("range", 150)
                if not isinstance(rng, (int, float)) or isinstance(rng, bool) or not 10 <= rng <= 400:
                    raise ValueError(f"{what}: \"range\" is metres they look (10 to 400)")
                row += (f", pick = true, prange = {float(rng):g}" + (", pplayer = true" if o.get("player") else "")
                        + (", ponly = true" if pick == "seen_only" else ""))
        if act == "board":
            if not o.get("vehicle") or not re.fullmatch(r"[A-Za-z0-9_\-]+", str(o["vehicle"])):
                raise ValueError(f"{what}: \"board\" needs \"vehicle\" (its name)")
            seat = str(o.get("seat") or "passenger").lower()
            if seat not in BOARD_SEATS:
                raise ValueError(f"{what}: \"seat\" is one of {', '.join(BOARD_SEATS)}")
            row += f", vehicle = {_lua_str(o['vehicle'])}, seat = '{seat}'"
            if str(o["vehicle"]).lower() == "player":
                # 0.550: whatever the player drives: boarded while the player
                # is in a vehicle, again when the player changes vehicle
                row += ", vplayer = true"
                if o.get("expect") is not None:
                    if not isinstance(o["expect"], str) or not re.fullmatch(r"[A-Za-z0-9_\-]+", o["expect"]):
                        raise ValueError(f"{what}: \"expect\" is the vehicle's name the contract had in mind (for the log)")
                    row += f", vexpect = {_lua_str(o['expect'])}"
            elif o.get("expect") is not None:
                raise ValueError(f"{what}: \"expect\" goes with \"vehicle\": \"player\"")
        if act == "strike":
            spacing = o.get("spacing", 1.0)
            if not isinstance(spacing, (int, float)) or isinstance(spacing, bool) or spacing < 0:
                raise ValueError(f"{what}: \"spacing\" is seconds between the blasts")
            cb = f"foundry_Strike{k}"
            later_cbs.append(f"function {cb}() foundry_StrikeStep(tFoundryOrders[{k}]) end")
            row += f", spacing = {float(spacing):g}, scb = '{cb}'"
        faction = o.get("faction")
        if faction is not None:
            if not isinstance(faction, str) or not re.fullmatch(r"[A-Za-z]+", faction):
                raise ValueError(f"{what}: \"faction\" is a faction name (allies, china, mafia, sk, nk, civ...)")
            row += f", faction = {_lua_str(faction.lower())}"
        if act in ("path", "follow", "board", "exit", "strike") or named or faction is not None or ", pick = true" in row:
            # 0.518: a squad's men as the mission runs (a drop's riders count from when it sets off)
            if not named and ":" in str(o.get("squad") or ""):
                row += f", members = {_roster_expr([], [o['squad']], squad_members)}"
            else:
                row += f", members = {{ {', '.join(_lua_str(m) for m in members)} }}"
        row += after_field(o, len(objs), what) + unless_field(o, what)
        row += delay_of(o, what, "tFoundryOrders", "foundry_Order", k, "O")
        orders.append(f"{{ {row} }}")
    order_table = ",\n".join("  " + r for r in orders)
    alive_lua = (_guardpost_lua(doc, squad_members) + _alive_lua(doc, squad_members) + _distlog_lua(doc, squad_members, zone_centre)
                 + _damagelog_lua(doc, squad_members) + _spawnlog_lua(doc, squad_members) + _results_lua(doc)
                 + (WING_LUA if any(isinstance(o, dict) and o.get("do") == "wing" for o in doc.get("orders") or []) else "function foundry_WingStart() end   -- no \"wing\" order\n"))
    action_table = ",\n".join("  " + r for r in _actions(asset_id, doc, objs, when_of, squad_after, zone_centre,
                                                           squad_members, later_cbs, delay_of))
    later_lua_near = []
    dead_rows = []
    for name, members in dead_sets.items():
        enc, _, sq = name.rpartition(":")
        wave = wave_of.get((enc.lower(), sq.lower()))
        dead_rows.append(f"{{ squad = {_lua_str(name)}, members = {_roster_expr([], [name], squad_members)}"
                         + (f", rk = {_lua_str(name)}" if enc else "")
                         + (f", wave = {_lua_str(wave[1])}" if wave else "") + " }")
    dead_table = ",\n".join("  " + r for r in dead_rows)
    near_rows = []
    for k, ((nkind, key), members) in enumerate(near_sets.items(), 1):
        metres, name = split_after(key)[0].split(":", 1)
        enc, _, sq = name.rpartition(":")
        wave = wave_of.get((enc.lower(), sq.lower()))
        near_rows.append(f"{{ kind = '{nkind}', key = {_lua_str(key)}, metres = {metres}, cb = 'foundry_Near{k}', "
                         f"members = {_roster_expr([], [name], squad_members)}" + (f", rk = {_lua_str(name)}" if enc else "")
                         + gate_fields(key)
                         + (f", wave = {_lua_str(wave[1])}" if wave else "") + " }")
        later_lua_near.append(f"function foundry_Near{k}() foundry_NearHit({k}) end")
    near_table = ",\n".join("  " + r for r in near_rows)
    moment_rows, arrive_cbs = [], []
    for (mk, mkey), n in sorted(moments.items(), key=lambda kv: kv[1]):
        mn = split_after(mkey)[0]       # 0.504: what's watched; the key (with "after") is what's said
        extra = gate_fields(mkey) + (f", key = {_lua_str(mkey)}" if mkey != mn else "")
        if mk == "entered":
            zone, _, who = mn.partition(":")
            members = squad_members(who) if ":" in who else [who]
            extra += f", zone = {_lua_str(zone)}, targets = {{ {', '.join(_lua_str(m) for m in members)} }}"
            if zone_centre:
                zone_centre(zone)
        if mk == "alerted":
            if ":" in mn:
                extra += f", rk = {_lua_str(mn)}, targets = {_roster_expr([], [mn], squad_members)}"
            else:
                extra += f", targets = {{ {_lua_str(mn)} }}"
        if mk in ("aboard", "unboarded"):
            who, _, veh = mn.partition(":")
            extra += f", who = {_lua_str(who)}, veh = {_lua_str(veh)}"
        moment_rows.append(f"{{ kind = '{mk}', name = {_lua_str(mn)}, cb = 'foundry_Moment{n}'{extra} }}")
        later_cbs.append(f"function foundry_Moment{n}(a, z) foundry_MomentHit({n}, a) end")
        if mk == "arrived" and mkey == mn:
            arrive_cbs.append(f"[{_lua_str(mn)}] = 'foundry_Moment{n}'")
    moment_table = ",\n".join("  " + r for r in moment_rows)
    later_lua = "".join(c + "\n" for c in later_cbs)
    main_table = ",\n".join("  " + r for r in main)
    bonus_table = ",\n".join("  " + r for r in bonus)
    flat = bonus_fee(doc) - sum(bonus_amount(o) + alive_amount(o) for o in objs)
    pays = "true" if bonus or any(alive_amount(o) for o in objs) else "false"   # writes fBonusFee
    # testing: start at a later main objective (the ones before are skipped)
    test_from = "nil"
    if doc.get("test_from"):
        try:
            n = int(doc["test_from"])
        except (TypeError, ValueError):
            n = 0
        if n not in main_at:
            raise ValueError(f"\"test_from\": {doc['test_from']!r} isn't a main objective "
                             f"({', '.join(map(str, main_at)) or 'none'})")
        test_from = str(main_at[n])
    unlocks = [str(u) for u in doc.get("unlocks") or [] if u]
    for u in unlocks:
        if not u.lower().startswith("template_"):
            raise ValueError(f"unlocks: {u!r} isn't a template (template_support_...)")
    done = done_mail(asset_id, doc, "x")
    # 0.423: on completion, mails taken from the inbox (an earlier contract's
    # follow-up, "<id>_done") and actors removed (a captive left behind)
    def names(field):
        v = doc.get(field) or []
        if not isinstance(v, list) or not all(isinstance(n, str) and re.fullmatch(r"[A-Za-z0-9_.]+", n) for n in v):
            raise ValueError(f"\"{field}\" is a list of names ([\"sw_allies20_done\", ...])")
        return v
    delete_mails = names("delete_mails")
    # 0.512: "remove" entries wait until the player can't see them go (the
    # Foundry Console plugin's Foundry_RemoveUnseen; without it, at once):
    # names, or {"targets": [...], "when": "unseen" (default) | "now",
    # "near": 25, "far": 80, "max_wait": seconds (0.535: gone then, seen or not)}
    removes = []
    if not isinstance(doc.get("remove") or [], list):
        raise ValueError("\"remove\" is a list of names, or of {\"targets\": [names], \"when\": \"unseen\" | \"now\"}")
    for r in doc.get("remove") or []:
        if isinstance(r, str):
            r = {"targets": [r]}
        if not isinstance(r, dict) or not isinstance(r.get("targets"), list) or not all(
                isinstance(n, str) and re.fullmatch(r"[A-Za-z0-9_.]+", n) for n in r["targets"]):
            raise ValueError("\"remove\" is a list of names, or of {\"targets\": [names], \"when\": \"unseen\" | \"now\"}")
        when = r.get("when", "unseen")
        if when not in ("unseen", "now"):
            raise ValueError(f"\"remove\": \"when\" is \"unseen\" (once the player can't see it go; the default) or \"now\", not {when!r}")
        near, far = r.get("near", 25), r.get("far", 80)
        if not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in (near, far)) or not 0 <= near <= far <= 500:
            raise ValueError("\"remove\": \"near\" and \"far\" are metres, near up to far (at most 500)")
        most = r.get("max_wait", 0)
        if not isinstance(most, (int, float)) or isinstance(most, bool) or not 0 <= most <= 3600:
            raise ValueError("\"remove\": \"max_wait\" is seconds after the contract completes (1 to 3600): removed then even in the player's sight")
        for n in r["targets"]:
            removes.append(f"{{ {_lua_str(n)}, {'true' if when == 'unseen' else 'false'}, {float(near):g}, {float(far):g}, {float(most):g} }}")
    loads ="".join(f"Utility_ReadLevelFile({_lua_str(n)})   -- its squads or zones\n" for n in layers)
    start = doc.get("start") or {}
    if start.get("position"):     # where the player begins (on foot, as retail missions move the player)
        x, y, z = (float(v) for v in start["position"])
        loads += f"Actor_SetPosition('player0', {x:.2f}, {y:.2f}, {z:.2f})\n"
        loads += f"Actor_SetYaw('player0', {player_yaw(start.get('heading')):.1f})   -- heading {float(start.get('heading') or 0):g}\n"
    return f"""-- {asset_id}: written by mercfoundry from missions/{asset_id}.json "objectives".
{ROSTER_LUA}{VO_LOG_LUA}tFoundryObjectives = {{    -- main objectives, in order
{main_table}
}}
tSupport = {{              -- support items for the mission (retail's: mission.lua adds them, and resets after)
{support_table(doc)}
}}
tFoundryBonus = {{         -- bonus objectives, shown at the start or on their "reveal"
{bonus_table}
}}
sFoundryBackMark = {_lua_str(back_marker_name(asset_id)) if has_runner(doc) else "nil"}     -- 0.608: where a wedged runner is sent back to
tFoundryStops = {{ {stop_table} }}     -- 0.579: watched for "stopped:" (escapes, verify targets)
tFoundryStopVeh = {{ {veh_table} }}    -- (the contract's vehicles: what one's aboard)
-- 0.584: who the contract needs alive; a map script asks Foundry_ContractGuard(x, z, r)
-- before an ambient strike there (Gaza's: a strike killed sw_china22's courier)
tFoundryGuard = {{ {guard_table} }}
function Foundry_ContractGuard(x, z, r)
if bFoundryOver then return nil end
local best, bestD = nil, nil
for i, a in ipairs(tFoundryGuard) do
if Utility_DoesActorExist(a) and Actor_IsAlive(a) then
local ax, ay, az = Actor_GetPosition(a)
if ax then
local d2 = (ax - x) * (ax - x) + (az - z) * (az - z)
if d2 < r * r and (not bestD or d2 < bestD) then best = a bestD = d2 end
end
end
end
if best then return best, foundry_Root(bestD) end
return nil
end
tFoundryFail = {{          -- the mission fails if one happens (until its objective is done)
{fail_table}
}}
{fail_cbs}tFoundryRadio = {{         -- radio lines: voiced (banter queue, with a subtitle) or text
{radio_table}
}}
iFoundryRadioPending = 0   -- voiced lines queued and not yet played
tFoundryMusic = {{         -- music: one of the game's tracks, or back to the faction's own ("normal")
{music_table}
}}
tFoundryWeather = {{       -- weather: one of the map's atmosphere presets, forced, or back to normal
{weather_table}
}}
tFoundryWaves = {{         -- squads that appear later: their layers, loaded when their moment comes
{wave_table}
}}
tFoundryWaveOf = {{ {arrive_table} }}   -- who arrives with which of those layers
tFoundryWaveUp = {{}}       -- a wave's layer -> its squad is there
tFoundryOrders = {{        -- squad orders, given when their moment comes
{order_table}
}}
tFoundryActions = {{       -- 0.438: things done to the world when their moment comes
{action_table}
}}
{alive_lua}tFoundryMoments = {{       -- world moments watched (0.438, 0.440)
{moment_table}
}}
tFoundryArriveCb = {{ {", ".join(arrive_cbs)} }}   -- someone whose arrival is a moment -> its callback
iFoundrySpawned = 0
{later_lua}tFoundryDead = {{          -- squads a moment waits on ("dead:"): watched from the start, or once their wave is there
{dead_table}
}}
tFoundryDeadOf = {{}}       -- actor (as int) -> the squad it counts for
tFoundryNear = {{          -- squads a moment waits on the player coming near ("near:")
{near_table}
}}
{"".join(c + chr(10) for c in later_lua_near)}
tFoundryActive = {{}}       -- started objectives by name
tFoundryWatch = {{}}        -- actor (as int) -> the fail condition or escort objective watching it
bFoundryOver = false
iFoundryStep = 0
iFoundryGroupLeft = 0       -- main objectives running together not done yet
iFoundryFlatBonus = {flat}
iFoundryEarned = 0
{mood_lua(asset_id, doc)}bFoundryPays = {pays}
bFoundryDebug = {"true" if doc.get("debug") else "false"}     -- each step shown on screen too (for testing)
iFoundryTestFrom = {test_from}      -- testing: the main objective it starts at (nil: the first)
bFoundryKeepHostile = {"true" if doc.get("keep_if_hostile") else "false"}   -- the contract goes on if its faction turns hostile
tFoundryLog = {{}}          -- the last steps, kept in scribble memory as foundry_log (foundry_Log() reads it)      -- the payout depends on what's done (bonus objectives, targets taken alive)
tFoundryVerify = {{}}       -- verify target (actor name) -> its objective
tFoundryLookAt = {{}}       -- 0.438: identify target (actor as int) -> its objective
tFoundryIdentify = {{}}     -- 0.461: identify objectives started (their dead and gone count)
tFoundryUnlocks = {{ {", ".join(_lua_str(u) for u in unlocks)} }}   -- shop items unlocked on completion
sFoundryDoneMail = {_lua_str(done[0]) if done else "nil"}   -- the follow-up mail
tFoundryDeleteMails = {{ {", ".join(_lua_str(m) for m in delete_mails)} }}   -- mails taken from the inbox on completion
tFoundryRemove = {{ {", ".join(removes)} }}   -- actors removed on completion (name, unseen, near, far)
tFoundryOwnActors = {{ {", ".join(_lua_str(n) for n in getattr(squad_members, "layer_all", None) or [])} }}   -- 0.548: its layer's, removed if it fails or is cancelled
tFoundryMade = {{}}         -- 0.548: who it spawned (Mission_Spawn), the same

function ScriptInit()
Utility_LoadUtilityScript('mission')
Utility_LoadUtilityScript('mission_objective')
Utility_LoadUtilityScript('mission_objectiveverb')
Utility_LoadUtilityScript('mission_objectiveverify')
Utility_LoadUtilityScript('util_misc')
Utility_LoadUtilityScript('hud')
Utility_LoadUtilityScript('util_banter')
mission_GenericInit()
{loads}end

-- The mission's steps, for finding out what happened in a test run: the last
-- eight are kept in scribble memory (they outlive the mission, failed or
-- done); foundry_Log() in Foundry Console's Lua box returns them, and with
-- "debug" each shows on screen as it happens.
function foundry_Note(s)
iFoundryNote = (iFoundryNote or 0) + 1
local line = iFoundryNote .. ': ' .. s
table.insert(tFoundryLog, line)
if table.getn(tFoundryLog) > 8 then table.remove(tFoundryLog, 1) end   -- short, as retail's scribble strings are
-- (only what retail scripts use: the game's Lua has no string library)
Utility_WriteStringToScribbleMemory('foundry_log', '{asset_id}: ' .. table.concat(tFoundryLog, ' | '))
-- 0.392: and to the plugin log (Foundry Console's), in the playtest's logs
if Foundry_Log then Foundry_Log('mission {asset_id} ' .. line) end
if bFoundryDebug then util_ObjMsgPrint{{ sMsg = '[{asset_id}] ' .. line, sType = 'GENERAL' }} end
end
function foundry_Log()
return Utility_ReadStringFromScribbleMemory('foundry_log') or 'no mission log yet'
end

-- The contract's faction turned hostile (mission.lua's
-- mission_FactionAttitudeChange calls this instead of cancelling the
-- contract, when it's there): with "keep_if_hostile" the contract goes on.
if bFoundryKeepHostile then
function custom_FactionAttitudeChange()
foundry_Note('the faction turned hostile: the contract goes on')
end
end

-- A squad is wiped out (every member dead): the things set for that moment.
function foundry_WatchSquads(sWave)
for i, d in ipairs(tFoundryDead) do
if d.wave == sWave and not d.watching then
d.watching = true
-- 0.521: only those in the world and alive are watched (and counted): nothing
-- is asked about one already gone
d.left = 0
for j, a in ipairs(d.members) do
local id = foundry_Id(a)
if id and Actor_IsAlive(a) then
d.left = d.left + 1
tFoundryDeadOf[id] = d
Event_ActorHitPointsLessThan('foundry_SquadMemberDown', 'b', a, 1)
end
end
end
end
end
-- The player comes within so many metres of one of a squad.
function foundry_WatchNear(sWave)
for i, n in ipairs(tFoundryNear) do
if n.wave == sWave and not n.watching and (not n.gw or n.open) then
n.watching = true
if n.kind == 'spotted' then
if not Foundry_Sees then
foundry_Note('spotted: ' .. n.key .. ' needs Foundry Console (Foundry_Sees), so it never happens')
elseif not bFoundrySpotTick then
bFoundrySpotTick = true
Event_RelativeTimer('foundry_SpotTick', 'b', 0.5)
end
else
for j, a in ipairs(n.members) do
if Utility_DoesActorExist(a) then Event_ActorToActorProximity(n.cb, 'b', a, 'player0', n.metres, true) end
end
end
end
end
end
-- 0.494: one of a squad sees the player: alive, not subdued, facing them
-- within its metres (a 120 degree cone), or within 4 m whichever way
function foundry_SpotTick()
local bAny = false
iFoundrySpotTicks = (iFoundrySpotTicks or 0) + 1
for i, n in ipairs(tFoundryNear) do
if n.kind == 'spotted' and n.watching and not n.hit and not bFoundryOver then
bAny = true
for j, a in ipairs(n.members) do
if Utility_DoesActorExist(a) and Actor_IsAlive(a) and not Actor_IsSubdued(a) then
-- 0.509: a clear line of sight too (the AI's own rays), and why it counts
-- or, within the metres, why not (each guard at most every 5 s, 40 lines)
local d, why, wx, wz, px, pz = Foundry_Sees(a, 'player0', n.metres, 120, 4, 1, true)
if d then
foundry_Note('spotted: ' .. foundry_Name(a) .. ' saw the player at ' .. foundry_Tenths(d) .. ' m (' .. tostring(why)
             .. '), he at (' .. foundry_Tenths(wx) .. ', ' .. foundry_Tenths(wz) .. '), the player at ('
             .. foundry_Tenths(px) .. ', ' .. foundry_Tenths(pz) .. ')' .. foundry_SeesCheck(a, wx, wz))
foundry_NearHit(i)
break
elseif why then      -- (nothing beyond the metres)
n.said = n.said or {{}}
local now = (iFoundrySpotTicks or 0) / 2       -- seconds, by the 0.5 s ticks
iFoundrySpotSaid = iFoundrySpotSaid or 0
if iFoundrySpotSaid < 40 and (not n.said[a] or now - n.said[a] >= 5) then
n.said[a] = now
iFoundrySpotSaid = iFoundrySpotSaid + 1
foundry_Note('spotted: ' .. foundry_Name(a) .. ' does not see the player: ' .. why)
end
end
end
end
end
end
if bAny and not bFoundryOver then Event_RelativeTimer('foundry_SpotTick', 'b', 0.5) else bFoundrySpotTick = false end
end
function foundry_NearHit(i)
local n = tFoundryNear[i]
if not n or n.hit or bFoundryOver then return end
n.hit = true
local k = n.kind or 'near'
foundry_Note('player ' .. k .. ': ' .. n.key)
foundry_Reveal(k, n.key)
foundry_Waves(k, n.key)
foundry_FailsFrom(k, n.key)
foundry_Radio(k, n.key)
foundry_Musics(k, n.key)
foundry_Weathers(k, n.key)
foundry_Orders(k, n.key)
foundry_Actions(k, n.key)
end
function foundry_SquadMemberDown(aActor)
local id = foundry_Id(aActor)          -- 0.521: nothing asked of one already gone
if not id then return end
if tFoundryCleared and tFoundryCleared[id] then return end   -- removed by a "clear"
local d = tFoundryDeadOf[id]
if not d or d.gone then return end
d.left = d.left - 1
if d.left > 0 then return end
d.gone = true
foundry_Note('squad wiped out: ' .. d.squad)
foundry_Reveal('dead', d.squad)
foundry_Waves('dead', d.squad)
foundry_FailsFrom('dead', d.squad)
foundry_Radio('dead', d.squad)
foundry_Musics('dead', d.squad)
foundry_Weathers('dead', d.squad)
foundry_Orders('dead', d.squad)
foundry_Actions('dead', d.squad)
end

function post_InitialNotifications()   -- after the contract mail
foundry_Note('started')
foundry_WatchSquads(nil)
foundry_WatchNear(nil)
foundry_SetupFail()
foundry_CountAlive()      -- 0.471: "max_alive"
foundry_DistLog()         -- 0.514: "distance_log"
foundry_DamageLog()       -- 0.570: "damage_log"
foundry_SpawnLog()        -- 0.580: "spawn_log"
foundry_ResultsStart()    -- 0.617: "result_lines"
foundry_RosterStart()     -- 0.517: squads read as the mission runs
foundry_PathCheck('start') -- 0.521: the contract's paths, as the game finds them
Event_RelativeTimer('foundry_PathCheckLater', 'b', 10.0)
if table.getn(tFoundryStops) > 0 and not bFoundryStopTick then bFoundryStopTick = true Event_RelativeTimer('foundry_StopTick', 'b', 1.0) end
for i, r in ipairs(tFoundryRadio) do
if r.when == 'zone' then Event_ActorInBoundary('foundry_RadioZone', 'b', 'player0', r.zone, true) end
end
for i, m in ipairs(tFoundryMusic) do
if m.when == 'zone' then Event_ActorInBoundary('foundry_MusicZone', 'b', 'player0', m.zone, true) end
end
for i, w in ipairs(tFoundryWeather) do
if w.when == 'zone' then Event_ActorInBoundary('foundry_WeatherZone', 'b', 'player0', w.zone, true) end
end
for i, o in ipairs(tFoundryOrders) do
if o.when == 'zone' then Event_ActorInBoundary('foundry_OrderZone', 'b', 'player0', o.zone, true) end
end
for i, a in ipairs(tFoundryActions) do
if a.when == 'zone' then Event_ActorInBoundary('foundry_ActionZone', 'b', 'player0', a.zone, true) end
if a.untilWhen == 'zone' then Event_ActorInBoundary('foundry_ActionZone', 'b', 'player0', a.untilZone, true) end
end
foundry_WatchMoments()
-- 0.512: a pursuit's ground vehicles come up on the player's route back
for i, a in ipairs(tFoundryActions) do if a.act == 'pursue' then foundry_CrumbsFor('player0') end end
foundry_CrewsStart()
for i, w in ipairs(tFoundryWaves) do
if w.when == 'zone' then Event_ActorInBoundary('foundry_WaveZone', 'b', 'player0', w.zone, true) end
end
foundry_Waves('start')
foundry_Radio('start')
foundry_Musics('start')
foundry_Weathers('start')
foundry_Orders('start')
foundry_Actions('start')
-- 0.533: a bonus that starts with the contract waits for the first main
-- objective's popup (Gaza: Eyewitness's bonus was announced first), and
-- starts at once after it (foundry_Arm), or in 10 s if none shows by then
tFoundryHeld = nil
for i, o in ipairs(tFoundryBonus) do
if not o.reveal then
if not tFoundryHeld then tFoundryHeld = {{}} end
table.insert(tFoundryHeld, o)
elseif o.reveal == 'zone' then Event_ActorInBoundary('foundry_RevealZone', 'b', 'player0', o.rzone, true) end
end
if tFoundryHeld then Event_RelativeTimer('foundry_HeldBonusLate', 'b', 10) end
if iFoundryTestFrom then           -- testing: the main objectives before it are skipped
iFoundryStep = iFoundryTestFrom - 1
foundry_Note('testing: starts at main objective ' .. iFoundryTestFrom)
end
foundry_NextObjective()
foundry_RollCall()
end

-- 0.452: every destroy target seen in the world, from the start, every 2 s
-- (a placed technical killed in objective 2 left the world and a later
-- destroy waited for it as "not there yet" for good: sw_mafia20 on Gaza).
-- One seen and gone since counts as down (foundry_DestroyArm).
tFoundryEverSeen = {{}}
function foundry_RollCall()
if bFoundryOver then return end
local left = false
for k, tl in ipairs({{ tFoundryObjectives, tFoundryBonus }}) do
for i, o in ipairs(tl) do
if (o.kind == 'destroy' or o.kind == 'identify') and not o.done then
for j, a in ipairs(o.targets) do
if not tFoundryEverSeen[a] then
if Utility_DoesActorExist(a) then tFoundryEverSeen[a] = true else left = true end
end
end
end
end
end
if left then Event_RelativeTimer('foundry_RollCall', 'b', 2.0) end
end

-- Bonus objectives shown later: when another objective starts or is done
-- ('starts' / 'done', its name), or when the player enters a zone.
function foundry_Reveal(sWhen, sName)
for i, o in ipairs(tFoundryBonus) do
if o.reveal == sWhen and o.after == sName and not tFoundryActive[o.name] and not o.done then foundry_Start(o) end
end
end
function foundry_RevealZone(playerActor, boundaryName)
for i, o in ipairs(tFoundryBonus) do
if o.reveal == 'zone' and o.rzone == boundaryName and not tFoundryActive[o.name] and not o.done then foundry_Start(o) end
end
end

-- Radio lines: when the mission starts, an objective starts or is done
-- (its name), or the player enters a zone. Voiced lines go through the
-- banter queue (no overlaps) 3.5 s late, so their subtitle isn't hidden by
-- the objective message they come with; the contract completes after the
-- last one has played.
function foundry_Radio(sWhen, sName)
foundry_Happened(sWhen, sName)
for i, r in ipairs(tFoundryRadio) do
if not r.said and r.when == sWhen and r.after == sName and foundry_AfterOk(r, 'radio line ' .. i) then foundry_Say(r) end
end
end
-- Music: Audio_PlayMusic as retail missions switch to a card or action
-- theme; "normal" goes back to the faction's own (Audio_PlayFactionMusic, as
-- retail's StopCardMusic). The contract ending puts it back too.
function foundry_Musics(sWhen, sName)
for i, m in ipairs(tFoundryMusic) do
if not m.played and m.when == sWhen and m.after == sName then foundry_PlayMusic(m) end
end
end
function foundry_MusicZone(playerActor, boundaryName)
for i, m in ipairs(tFoundryMusic) do
if not m.played and m.when == 'zone' and m.zone == boundaryName then foundry_PlayMusic(m) end
end
end
function foundry_PlayMusic(m)
if m.delay and not m.due then
if not m.waiting then m.waiting = true Event_RelativeTimer(m.cb, 'b', m.delay) end
return
end
m.played = true
foundry_Note('music ' .. m.play)
if m.play == 'normal' then foundry_NormalMusic()
else
bFoundryMusic = true
Audio_PlayMusic(m.play)
end
end
function foundry_NormalMusic()
bFoundryMusic = nil
local sFaction = Utility_ReadStringFromScribbleMemory('current_faction')
if sFaction ~= nil then Audio_PlayFactionMusic(sFaction) else Audio_PlayFactionMusic('none') end
end
-- Weather: one of the map's [Atmosphere] presets, forced as retail missions
-- do (Mission_EnableAtmosphere, as the prison and the C-17); "normal" lets
-- the map's own zones decide again. The contract ending does that too.
function foundry_Weathers(sWhen, sName)
for i, w in ipairs(tFoundryWeather) do
if not w.set and w.when == sWhen and w.after == sName then foundry_SetWeather(w) end
end
end
function foundry_WeatherZone(playerActor, boundaryName)
for i, w in ipairs(tFoundryWeather) do
if not w.set and w.when == 'zone' and w.zone == boundaryName then foundry_SetWeather(w) end
end
end
function foundry_SetWeather(w)
if w.delay and not w.due then
if not w.waiting then w.waiting = true Event_RelativeTimer(w.cb, 'b', w.delay) end
return
end
w.set = true
foundry_Note('weather ' .. w.preset)
foundry_NormalWeather()
if w.preset ~= 'normal' then
sFoundryWeather = w.preset
Mission_EnableAtmosphere(w.preset, true)
end
end
function foundry_NormalWeather()
if sFoundryWeather then Mission_EnableAtmosphere(sFoundryWeather, false) end
sFoundryWeather = nil
end
function foundry_RadioZone(playerActor, boundaryName)
for i, r in ipairs(tFoundryRadio) do
if not r.said and r.when == 'zone' and r.zone == boundaryName and foundry_AfterOk(r, 'radio line ' .. i) then foundry_Say(r) end
end
end
-- Squad orders: retail's Squad_Command verbs (Attack, Wait, TacticalMove to
-- a point set, MoveToActor) and, for a path, PathMove for each member.
function foundry_Orders(sWhen, sName)
foundry_Happened(sWhen, sName)
for i, o in ipairs(tFoundryOrders) do
if not o.given and o.when == sWhen and o.after == sName and foundry_AfterOk(o, 'order ' .. o.act .. ' to ' .. tostring(o.squad)) then foundry_Order(o) end
end
end
function foundry_OrderZone(playerActor, boundaryName)
for i, o in ipairs(tFoundryOrders) do
if not o.given and o.when == 'zone' and o.zone == boundaryName and foundry_AfterOk(o, 'order ' .. o.act .. ' to ' .. tostring(o.squad)) then foundry_Order(o) end
end
end
-- Squads that appear later: load their layer; the squad is there a moment
-- later (2 s), then its orders that came due meanwhile are given.
function foundry_Waves(sWhen, sName)
for i, w in ipairs(tFoundryWaves) do
if not w.loaded and w.when == sWhen and w.after == sName then foundry_Wave(w) end
end
end
function foundry_WaveZone(playerActor, boundaryName)
for i, w in ipairs(tFoundryWaves) do
if not w.loaded and w.when == 'zone' and w.zone == boundaryName then foundry_Wave(w) end
end
end
function foundry_Wave(w)
if w.delay and not w.due then             -- "delay" seconds after its moment
if not w.waiting then w.waiting = true Event_RelativeTimer(w.cb, 'b', w.delay) end
return
end
w.loaded = true
foundry_Note('squad arrives (' .. w.layer .. ')')
Utility_ReadLevelFile(w.layer)
Event_RelativeTimer('foundry_WavesUp', 'b', 2.0)
end
function foundry_WavesUp()
for i, w in ipairs(tFoundryWaves) do
if w.loaded and not tFoundryWaveUp[w.layer] then
tFoundryWaveUp[w.layer] = true
foundry_WatchSquads(w.layer)          -- its squad, if a moment waits on it
foundry_WatchNear(w.layer)
foundry_WatchMoments()                -- someone a moment looks at may have come with it
end
end
for i, o in ipairs(tFoundryOrders) do
if o.pending and tFoundryWaveUp[o.wave] then o.pending = nil foundry_Order(o) end
end
-- objectives and fail conditions waiting on who just arrived
for sName, o in pairs(tFoundryActive) do
if o.waitFor and not o.done and tFoundryWaveUp[o.waitFor] then
foundry_Note(o.name .. ': its targets are here')
foundry_Arm(o)
end
end
for i, f in ipairs(tFoundryFail) do
if f.waitFor and tFoundryWaveUp[f.waitFor] then f.waitFor = nil foundry_ArmFail(f) end
end
end
function foundry_Order(o)
if o.delay and not o.due then
if not o.waiting then o.waiting = true Event_RelativeTimer(o.cb, 'b', o.delay) end
return
end
if foundry_Unless(o, 'order ' .. o.act .. ' to ' .. tostring(o.squad)) then o.given = true return end
o.given = true
if o.wave and not tFoundryWaveUp[o.wave] then o.pending = true return end   -- not there yet
-- 0.534: a new order ends their pacing (follow) and their path's speed control
if o.members then for j, a in ipairs(o.members) do foundry_PaceOff(a) tFoundryPathOf[a] = nil foundry_RideOff(a, o.act) foundry_CrouchOff(a, 'order ' .. o.act) end end
foundry_StandOff(o)                        -- 0.602: nor is its last path or board order given again
foundry_GuardOrdered(o)                    -- 0.605: a guard who is hostile: his attack goes on
foundry_Note('order ' .. o.act .. ' to ' .. (o.enc and (o.enc .. ':') or '') .. o.squad)
if o.enc then tFoundryLastOrder[o.enc .. ':' .. o.squad] = o.act .. (o.to and (' ' .. o.to) or '') end   -- 0.522: for the distance log
-- 0.394: "faction": its members change sides first (retail's Ai_SetFaction), so
-- a friendly party can turn on the player without costing that faction's mood
if o.faction then
for j, a in ipairs(o.members) do if Utility_DoesActorExist(a) then Ai_SetFaction(a, o.faction) end end
end
if o.act == 'attack' and o.foes then
o.hunting = true
if o.pick then foundry_AttackPick(o) else foundry_AttackNext(o) end
if not bFoundryAttackTick then bFoundryAttackTick = true Event_RelativeTimer('foundry_AttackTick', 'b', 3.0) end
elseif o.act == 'attack' then foundry_AttackAt(o, o.target or 'player0')
elseif o.act == 'hold' and o.enc then
foundry_SquadFollowsEnd(o)
Squad_Command(o.enc, o.squad, 'Wait', 'hiPri')
foundry_Aboard(o.enc, o.squad, function(a) Ai_Command(a, 'Wait', 'hiPri') end, 'hold')
elseif o.act == 'move' and o.mpri == false then
-- 0.514: no priority, as retail's advances: they fight on the way
foundry_SquadFollowsEnd(o)
Squad_CommandQueue(o.enc, o.squad, 'TacticalMove', o.to)
foundry_Note('order move: ' .. o.enc .. ':' .. o.squad .. ' TacticalMove ' .. o.to .. ', queued, no priority')
foundry_Aboard(o.enc, o.squad, function(a) Ai_CommandQueue(a, 'TacticalMove', o.to) end, 'move')
elseif o.act == 'move' then
foundry_SquadFollowsEnd(o)
Squad_Command(o.enc, o.squad, 'TacticalMove', o.to, o.mpri or 'hiPri')
foundry_Note('order move: ' .. o.enc .. ':' .. o.squad .. ' TacticalMove ' .. o.to .. ', ' .. (o.mpri or 'hiPri'))
foundry_Aboard(o.enc, o.squad, function(a) Ai_Command(a, 'TacticalMove', o.to, o.mpri or 'hiPri') end, 'move')
elseif o.act == 'close' then
foundry_SquadFollowsEnd(o)
Squad_Command(o.enc, o.squad, 'MoveToActor', 'player0', 1.0, 1, 'hiPri')
foundry_Aboard(o.enc, o.squad, function(a) Ai_Command(a, 'MoveToActor', 'player0', 1.0, 1, 'hiPri') end, 'close')
elseif o.act == 'strike' then
o.i = 0
foundry_StrikeStep(o)
else
for j, a in ipairs(o.members) do
if Utility_DoesActorExist(a) then
foundry_OrderEnds(a, o.act)
tFoundryCmdOf[a] = o.act .. (o.to and (' ' .. o.to) or '') .. (o.stance and (' ' .. o.stance) or '')
if o.act == 'hold' and o.stance == 'crouched' then foundry_Crouch(a)
elseif o.act == 'hold' then Ai_CommandQueue(a, 'Wait', 'hiPri')
-- a vehicle takes it itself, its crew driving or flying (retail's convoys and helicopters)
elseif o.act == 'path' and o.oneway then
-- 0.498: from the path's nearest node, as retail's drive-ins (SpawnVeh, APCDrop)
local h = nil
if o.now then h = Ai_Command(a, 'PathMove', o.to, o.speed, unpack(o.pargs))
else h = Ai_CommandQueue(a, 'PathMove', o.to, o.speed, unpack(o.pargs)) end
foundry_PathOf(a, o)
if o.keepcrew then ActorVehicle_Lock(a, 'prokat') foundry_Note('drive: ' .. a .. ' locked (keep_crew: ActorVehicle_Lock prokat)') end
if h and tFoundryArriveCb[a] then Event_AiCommandStatus(tFoundryArriveCb[a], 'b', a, h, 3) end
foundry_StandAdd(a, h, o.rest)
foundry_DriveStart(a, h, 'path ' .. o.to, o.anchor)
if o.pend and tFoundryDrives[a] then tFoundryDrives[a].pend = o.pend end   -- 0.580: arrived within 30 m of its end
elseif o.act == 'path' then
local h = nil
if o.now then h = Ai_Command(a, 'PathMove', o.to, o.speed, unpack(o.pargs))
else h = Ai_CommandQueue(a, 'PathMove', o.to, o.speed, unpack(o.pargs)) end
foundry_PathOf(a, o)
foundry_DriveStart(a, h, 'path ' .. o.to .. ' (looping)', nil)
-- 0.396: their standing behaviour, as retail's followers (admnd's pilots, the
-- deliver verb): a queued Follow ended and the wingmen went their own way
elseif o.act == 'follow' then
Ai_CommandClearAll(a)
-- 0.511: a vehicle parks round its target (foundry_FollowTick)
if not (o.park and foundry_FollowStart(o, a, j)) then
Ai_CommandDefault(a, 'Follow', o.target, 'medPri')
foundry_PaceAdd(a, o.target, o.pace, 'follow')   -- 0.534: one on foot keeps up
end
-- 0.522: a vehicle on Follow is watched (and kept awake, its crew too) as a drive is
foundry_DriveStart(a, nil, 'follow ' .. tostring(o.target), nil)
elseif o.act == 'wing' then foundry_WingStart(o, a, j)   -- 0.580
elseif o.act == 'board' and o.vplayer then foundry_RideAdd(a, o)
elseif o.act == 'board' then foundry_BoardWatch(a, o.vehicle, o.seat, Ai_CommandQueue(a, 'Operate', o.vehicle, o.seat, 'hiPri'))
elseif o.act == 'exit' then
-- 0.522: a rider not yet in his squad joins it as he gets out (retail's APCDrop:
-- Ai_SetSquad, then Exit), so the squad's next orders reach him
local r = o.enc and tFoundryRoster[o.enc .. ':' .. o.squad]
local id = r and foundry_Id(a)
if id and r.aboard[id] then foundry_SetSquad(a, o.enc, o.squad, 'getting out') end
tFoundryOrderedOut[Utility_GetActorAsInt(a)] = true      -- 0.567: never picked to drive after
Ai_Command(a, 'Exit', 'hiPri')
end
end
end
end
end
-- 0.498: a vehicle driving a path or a drop, as retail's drive-ins: kept
-- awake (Utility_SetSporeAllowHibernation false, as SpawnVeh and APCDrop),
-- and watched every 3 s: moving (how far, Actor_GetVelocity, its driver) or
-- NOT moving and why (no driver, driver dead, dormant, the command's status).
-- On arrival (command status 3, as Event_AiCommandStatus): allowed to sleep
-- again and, with "anchor", Ai_Anchor'd there (retail's MoveDone: 45).
-- People (TYPE_VEHICLE_HUMAN_*) aren't watched.
tFoundryDrives = tFoundryDrives or {{}}
tFoundryLastOrder = tFoundryLastOrder or {{}}
tFoundryNotDriven = {{ TYPE_VEHICLE_HUMAN_GENERAL = true, TYPE_VEHICLE_HUMAN_PLAYER = true,
                      TYPE_VEHICLE_HUMAN_CIVILIAN = true, TYPE_VEHICLE_EMPLACED = true }}
function foundry_DriveStart(v, h, what, anchor)
if not Utility_DoesActorExist(v) then return end
local ty = Actor_GetType(v)
if not ty or tFoundryNotDriven[ty] then return end
Utility_SetSporeAllowHibernation(v, false)
-- 0.522: its crew too (asleep, a driver far from the player doesn't drive)
for j, r in pairs(ActorVehicle_GetRiderList(v, true, true, true) or {{}}) do
if Utility_DoesActorExist(r) then Utility_SetSporeAllowHibernation(r, false) end
end
local old = tFoundryDrives[v]
local x, y, z = Actor_GetPosition(v)
tFoundryDrives[v] = {{ h = h, what = what, anchor = anchor, x0 = x, z0 = z, lx = x, lz = z, ticks = 0,
                     air = (ty == 'TYPE_VEHICLE_HELICOPTER_GENERAL' or ty == 'TYPE_VEHICLE_AIRPLANE_GENERAL') }}
if old and old.drop then tFoundryDrives[v].drop = old.drop end
foundry_Note('drive: ' .. v .. ' ordered: ' .. what .. ' (' .. tostring(ty) .. (h and (', PathMove handle ' .. tostring(h)) or '')
             .. ', kept awake, its crew too' .. (anchor and (', anchored ' .. anchor .. ' m at the end') or '') .. '); '
             .. foundry_DriveRiders(v))
if not bFoundryDriveTick then bFoundryDriveTick = true Event_RelativeTimer('foundry_DriveTick', 'b', 3.0) end
end
-- 0.499: who's aboard (ActorVehicle_GetRiderList: drivers, gunners,
-- passengers; ActorVehicle_GetSeatInfo: riders of seats)
function foundry_DriveRiders(v)
local function list(d, g, p)
local t = ActorVehicle_GetRiderList(v, d, g, p)
local s, n = '', 0
if type(t) == 'table' then
for i, r in pairs(t) do
n = n + 1
s = s .. (n > 1 and ' ' or '') .. tostring(r) .. ((Actor_IsAlive(r) and '') or ' (dead)')
end
end
return n, s
end
local nd, sd = list(true, false, false)
local ng, sg = list(false, true, false)
local np, sp = list(false, false, true)
local seats = ActorVehicle_GetSeatInfo(v)
local cur, most = '?', '?'
if type(seats) == 'table' then cur, most = tostring(seats.iCurrentRiderCount), tostring(seats.iMaxRiders) end
return 'driver ' .. (nd > 0 and sd or 'none') .. ', gunners ' .. ng .. (ng > 0 and (' (' .. sg .. ')') or '')
       .. ', passengers ' .. np .. (np > 0 and (' (' .. sp .. ')') or '') .. ', seats ' .. cur .. ' of ' .. most
end
-- 0.567: a later order to a vehicle under follow or drive ends that watch
-- (Gaza's sw_china22: car2 told to hold once its crew got out stayed
-- watched, and 0.565's driver pick would have taken someone near it); a
-- follow's Follow default is replaced by a Wait one
tFoundryOrderedOut = tFoundryOrderedOut or {{}}
-- 0.595: a squad's own order to move or hold ends the follows its vehicles
-- are under (one parked can't move until it's let off)
function foundry_SquadFollowsEnd(o)
local r = tFoundryRoster[o.enc .. ':' .. o.squad]
if not r then return end
for j, a in ipairs(r.list) do
local n = foundry_Name(a)
if tFoundryFollows and tFoundryFollows[n] then foundry_OrderEnds(n, o.act) end
end
end
function foundry_OrderEnds(v, act)
local f = tFoundryFollows and tFoundryFollows[v]
local d = tFoundryDrives[v]
if not f and not d then return end
if f then
tFoundryFollows[v] = nil
Ai_Unanchor(v)
Ai_CommandClearAll(v)
Ai_CommandDefault(v, 'Wait', 'loPri')
foundry_Note('follow: ' .. v .. ' ended (order ' .. tostring(act) .. ')')
end
if d then
if d.crew then tFoundryCrewing[Utility_GetActorAsInt(d.crew)] = nil end
foundry_DriveEnd(v, 'watch ended (order ' .. tostring(act) .. ')')
end
end
function foundry_DriveEnd(v, why)
local d = tFoundryDrives[v]
if not d then return end
tFoundryDrives[v] = nil
if Utility_DoesActorExist(v) and Actor_IsAlive(v) then
Utility_SetSporeAllowHibernation(v, true)
if d.anchor then Ai_Anchor(v, d.anchor) end
local x, y, z = Actor_GetPosition(v)
local last = (x and d.lx) and foundry_Root((x - d.lx) * (x - d.lx) + (z - d.lz) * (z - d.lz)) or 0
foundry_Note('drive: ' .. v .. ' ' .. why .. ' at (' .. foundry_Tenths(x) .. ', ' .. foundry_Tenths(z) .. '), '
             .. foundry_DriveM(x, z, d.x0, d.z0) .. ' m from where it started, ' .. foundry_Tenths((d.total or 0) + last)
             .. ' m driven (as looked at every 3 s)'
             .. (d.anchor and (', anchored ' .. d.anchor .. ' m') or ''))
else
foundry_Note('drive: ' .. v .. ' ' .. why)
end
end
-- 0.502: the game's Lua has no math library (no "math" or "mod" in the
-- executable): a square root by Newton's steps, plain arithmetic
function foundry_Root(v)
if not v or v <= 0 then return 0 end
local r = v
if r < 1 then r = 1 end
for i = 1, 40 do r = (r + v / r) / 2 end
return r
end
function foundry_DriveM(x, z, x0, z0)
if not (x and x0) then return '?' end
return foundry_Tenths(foundry_Root((x - x0) * (x - x0) + (z - z0) * (z - z0)))
end
function foundry_DriveTick()
local any = false
for v, d in pairs(tFoundryDrives) do
any = true
if not Utility_DoesActorExist(v) or not Actor_IsAlive(v) then
foundry_DriveEnd(v, 'NOT moving: dead (destroyed or gone)')
else
local st = d.h and Ai_CommandStatus and Ai_CommandStatus(v, d.h)
local ex, ey, ez = Actor_GetPosition(v)
local pd = (d.pend and ex) and foundry_Root((ex - d.pend[1]) * (ex - d.pend[1]) + (ez - d.pend[2]) * (ez - d.pend[2])) or nil
if st == 3 then
foundry_DriveEnd(v, 'arrived (command status 3)')
elseif pd and pd < 30 and (d.air or (d.lx and (ex - d.lx) * (ex - d.lx) + (ez - d.lz) * (ez - d.lz) < 1)) then
-- 0.580: at its path's end, the command not done (a helicopter's PathMove
-- never is; a ground vehicle only once it has stopped there): arrived, its
-- "arrived:" moment given here
foundry_DriveEnd(v, 'arrived (' .. foundry_Tenths(pd) .. ' m from the end of its path; command status ' .. tostring(st) .. ')')
if tFoundryArriveCb[v] then Event_RelativeTimer(tFoundryArriveCb[v], 'b', 0.01) end
else
d.ticks = d.ticks + 1
local x, y, z = Actor_GetPosition(v)
local moved = foundry_DriveM(x, z, d.lx, d.lz)
local m = (x and d.lx) and foundry_Root((x - d.lx) * (x - d.lx) + (z - d.lz) * (z - d.lz)) or 0
d.total = (d.total or 0) + m      -- 0.579: driven in all (the end line says)
d.lx, d.lz = x, z
local tDrv = ActorVehicle_GetRiderList(v, true, false, false)
local drv = nil
if type(tDrv) == 'table' then for i, r in pairs(tDrv) do drv = r break end end
local going = m >= 1
local why = ''
if not going then
local bits = {{}}
if not drv then table.insert(bits, 'no driver')
elseif not Actor_IsAlive(drv) then table.insert(bits, 'driver dead') end
if Actor_IsDormant and Actor_IsDormant(v) then table.insert(bits, 'dormant') end
if st ~= nil then table.insert(bits, 'command status ' .. tostring(st)) end
-- 0.591: how hurt it is (a crew bails out of a wreck, and won't get back in)
local hp, mhp = Actor_GetHitPoints and Actor_GetHitPoints(v), Actor_GetMaxHitPoints and Actor_GetMaxHitPoints(v)
if hp and mhp and hp < mhp then table.insert(bits, 'health ' .. foundry_Tenths(hp) .. ' of ' .. foundry_Tenths(mhp)) end
for i, b in ipairs(bits) do why = why .. (i > 1 and ', ' or '') .. b end
if why == '' then why = 'no reason seen (driver in, awake)' end
end
-- (every 5th look, by a counter: the tester has no modulo)
d.since = (d.since or 0) + 1
-- 0.522: every 3 s with a "distance_log" (Hold the Fence's watch)
if d.ticks <= 3 or going ~= d.going or d.since >= 5 or tFoundryDist then
d.since = 0
local sp = Actor_GetVelocity and Actor_GetVelocity(v)
foundry_Note('drive: ' .. v .. (going and ' driving' or (' NOT moving: ' .. why)) .. ', moved ' .. moved
             .. ' m in 3 s, ' .. foundry_DriveM(x, z, d.x0, d.z0) .. ' m from where it started, speed '
             .. foundry_Tenths(sp) .. ', driver ' .. tostring(drv) .. ', '
             .. foundry_Tenths(Utility_GetDistanceBetweenActors(v, 'player0')) .. ' m from the player, at ('
             .. foundry_Tenths(x) .. ', ' .. foundry_Tenths(z) .. ')' .. foundry_DistTo(x, z) .. ' (' .. d.what
             .. (st ~= nil and (', command status ' .. tostring(st)) or '') .. ')')
end
d.going = going
if d.drop then foundry_DropWatch(v, d, going) end
foundry_CrewCheck(v, d, drv, x, y, z)
foundry_DriveAgain(v, d, drv, going, why)
end
end
end
if any and not bFoundryOver then Event_RelativeTimer('foundry_DriveTick', 'b', 3.0) else bFoundryDriveTick = false end
end
-- 0.565: a driven or following vehicle with no driver aboard (Gaza's
-- sw_sk21 truck 2: its civilian crewman stood behind it, the truck never
-- moved) gets one: the nearest person on foot within 15 m (its own crew,
-- got out), not the player and not anyone a ride, post or another truck
-- holds. First told to drive it (Operate 'driver'), then, still out after
-- two looks, seated (ActorVehicle_ReceiveRider, retail's way); another
-- picked after that. Looked at each 3 s, up to 10 times.
tFoundryCrewing = tFoundryCrewing or {{}}
-- 0.565: metres between two actors on the ground (from their positions)
function foundry_Apart(a, b)
local x1, y1, z1 = Actor_GetPosition(a)
local x2, y2, z2 = Actor_GetPosition(b)
if not (x1 and x2) then return nil end
return foundry_Root((x1 - x2) * (x1 - x2) + (z1 - z2) * (z1 - z2))
end
-- 0.593 (Signal's getaway: a captive beside the car he bailed out of would
-- have been put back at its wheel, and a bystander could be): never anyone
-- subdued (looked at again before he's seated); and once anyone has been
-- aboard, or been ordered aboard, only those
function foundry_CrewCheck(v, d, drv, x, y, z)
for i, r in pairs(ActorVehicle_GetRiderList(v, true, true, true) or {{}}) do
d.had = d.had or {{}}
d.had[Utility_GetActorAsInt(r)] = true
end
if d.crew and Utility_DoesActorExist(d.crew) and Actor_IsSubdued(d.crew) then
foundry_Note('board: ' .. tostring(d.crew) .. ' is a captive now: not put in ' .. v)
Ai_CommandClearAll(d.crew)
tFoundryCrewing[Utility_GetActorAsInt(d.crew)] = nil
d.crew, d.crewWait = nil, nil
end
if drv then
if d.crew then
foundry_Note('board: ' .. tostring(d.crew) .. ' aboard ' .. v .. ' (driver)')
tFoundryCrewing[Utility_GetActorAsInt(d.crew)] = nil
d.crew = nil
end
d.crewed = true
return
end
if d.crewGaveUp or not x then return end
d.crewTries = (d.crewTries or 0) + 1
if d.crewTries > 10 then
d.crewGaveUp = true
foundry_Note('board: no driver for ' .. v .. ' after 30 s' .. (d.crew and (' (' .. tostring(d.crew) .. ' never got in)') or ''))
if d.crew then tFoundryCrewing[Utility_GetActorAsInt(d.crew)] = nil end
return
end
if d.crew and Utility_DoesActorExist(d.crew) and Actor_IsAlive(d.crew) and not Ai_IsPassenger(d.crew) then
d.crewWait = (d.crewWait or 0) + 1
if d.crewWait == 2 then
Ai_CommandClearAll(d.crew)
ActorVehicle_ReceiveRider(v, d.crew, 'DRIVER')
-- 0.591 (Crossroads' settler tech: put in, yet "driver nil" each look after):
-- what the game says of its seats straight after
local si = ActorVehicle_GetSeatInfo and ActorVehicle_GetSeatInfo(v)
local tD = ActorVehicle_GetRiderList(v, true, false, false)
local now = nil
if type(tD) == 'table' then for i, r in pairs(tD) do now = r break end end
local hp, mhp = Actor_GetHitPoints and Actor_GetHitPoints(v), Actor_GetMaxHitPoints and Actor_GetMaxHitPoints(v)
foundry_Note('board: ' .. tostring(d.crew) .. ' put in ' .. v .. ' as driver (ActorVehicle_ReceiveRider; Operate did not take him in): '
             .. 'driver now ' .. tostring(now) .. ', he ' .. (Ai_IsPassenger(d.crew) and 'riding' or 'NOT riding')
             .. (type(si) == 'table' and (', seats ' .. tostring(si.iCurrentRiderCount) .. ' of ' .. tostring(si.iMaxRiders)) or '')
             .. ((hp and mhp) and (', its health ' .. foundry_Tenths(hp) .. ' of ' .. foundry_Tenths(mhp)) or ''))
return
elseif d.crewWait < 2 then
return
end
tFoundryCrewing[Utility_GetActorAsInt(d.crew)] = nil
d.crew = nil
end
local busy = {{}}
if tFoundryRide then for a in pairs(tFoundryRide) do busy[a] = true end end
if tFoundryFilmHeld then for a in pairs(tFoundryFilmHeld) do busy[a] = true end end
local best, bd = nil, nil
local only = d.had
local told = tFoundryBoarders and tFoundryBoarders[v]
if told then
only = {{}}
for k in pairs(d.had or {{}}) do only[k] = true end
for a in pairs(told) do if Utility_DoesActorExist(a) then only[Utility_GetActorAsInt(a)] = true end end
end
local P = Utility_GetActorAsInt('player0')
for k, ty in ipairs({{ 'TYPE_VEHICLE_HUMAN_GENERAL', 'TYPE_VEHICLE_HUMAN_CIVILIAN' }}) do
for i, c in pairs(Utility_GetActorsInRange(ty, x, y, z, 15) or {{}}) do
local ci = Utility_GetActorAsInt(c)
if ci ~= P and not busy[c] and not tFoundryCrewing[ci] and not tFoundryOrderedOut[ci] and Actor_IsAlive(c) and not Ai_IsPassenger(c)
   and not Actor_IsSubdued(c) and (not only or only[ci]) then
local dd = foundry_Apart(c, v)
if dd and (not bd or dd < bd) then best, bd = c, dd end
end
end
end
if not best then
if not d.crewSaid then
d.crewSaid = true
foundry_Note('board: no driver for ' .. v .. ' (nobody on foot within 15 m' .. (only and ' who was aboard or told to board, and is free' or '') .. '); looking again each 3 s')
end
return
end
d.crew, d.crewWait = best, 0
tFoundryCrewing[Utility_GetActorAsInt(best)] = true
Ai_CommandClearAll(best)
local h = Ai_Command(best, 'Operate', v, 'driver', 'hiPri')
foundry_Note('board: ' .. tostring(best) .. ', ' .. foundry_Tenths(bd) .. ' m off, told to drive ' .. v
             .. ' (it has no driver)' .. (h == false and ' (Operate REFUSED)' or ''))
end
-- 0.522: metres to the distance log's point ("distance_log" "to"), for drive lines
function foundry_DistTo(x, z)
local d = tFoundryDist
if not d or not x or not d.x then return '' end
return ', ' .. foundry_Tenths(foundry_Root((x - d.x) * (x - d.x) + (z - d.z) * (z - d.z))) .. ' m from ' .. d.toName
end
-- 0.522: a drop whose path stalls (under 1 m in 3 s: Gaza's paths never
-- loaded) drives to the marker at its path's last node (else to the player)
-- with MoveToActor; within 30 m of it, it has landed (foundry_Dropped: the
-- riders join, get out and go on). Still stuck 12 s after, it lands where it
-- stands, so its riders get out.
function foundry_DropWatch(v, d, going)
local a = d.drop
if a.landed then return end
if not d.fb then
if going then return end
local t = 'player0'
if a.dmark and Utility_DoesActorExist(a.dmark) then t = a.dmark end
d.fb, d.fbticks = t, 0
Ai_CommandClearAll(v)
d.h = Ai_Command(v, 'MoveToActor', t, 1.0, 20, 'hiPri')
d.what = 'drop to ' .. t .. ' (MoveToActor: its path ' .. a.path .. ' stalled)'
foundry_Note('drop: ' .. a.vehicle .. ' stalled on ' .. a.path .. ', drives to ' .. t
             .. (t == 'player0' and (a.dmark and (' (no marker ' .. a.dmark .. ')') or '') or ", the path's last node")
             .. ' by MoveToActor (handle ' .. tostring(d.h) .. ')')
return
end
local m = Utility_GetDistanceBetweenActors(v, d.fb)
if m and m <= 30 then
foundry_Note('drop: ' .. a.vehicle .. ' within 30 m of ' .. d.fb .. ' (' .. foundry_Tenths(m) .. ' m): landed (by MoveToActor)')
foundry_Dropped(a)
return
end
if going then d.fbticks = 0 return end
d.fbticks = d.fbticks + 1
if d.fbticks >= 4 then
foundry_Note('drop: ' .. a.vehicle .. ' stuck ' .. foundry_Tenths(m) .. ' m from ' .. d.fb .. ' after MoveToActor too: lands where it stands')
foundry_Dropped(a)
end
end
-- Attack (0.430): a squad by Squad_Command, named actors (crewed vehicles: the
-- gunner fires) each by Ai_CommandQueue, after what they're doing (a path),
-- as retail's sw_china5 tank. "target_squad": the first of its members still
-- alive, and the next once that one is down (looked at every 3 s, as
-- sw_china5's KillEmAll), until they all are.
function foundry_AttackAt(o, sTarget)
if o.enc then
Squad_Command(o.enc, o.squad, 'Attack', sTarget, 'hiPri')
foundry_Aboard(o.enc, o.squad, function(a) Ai_CommandQueue(a, 'Attack', sTarget, 'hiPri') end, 'attack')
return
end
for j, a in ipairs(o.members) do
if Utility_DoesActorExist(a) then Ai_CommandQueue(a, 'Attack', sTarget, 'hiPri') end
end
end
-- 0.545: the foes' waves (one or several): true once any of them is up
function foundry_FoesHere(o)
if not o.fwave then return true end
if type(o.fwave) ~= 'table' then return tFoundryWaveUp[o.fwave] end
for i, w in ipairs(o.fwave) do if tFoundryWaveUp[w] then return true end end
return false
end
function foundry_AttackNext(o)
o.cur = nil
if not foundry_FoesHere(o) then return end      -- they haven't arrived yet
for j, a in ipairs(o.foes) do
if Utility_DoesActorExist(a) and Actor_IsAlive(a) then o.cur = a break end
end
if not o.cur then
o.hunting = nil
foundry_Note('order attack: ' .. o.foesquad .. (table.getn(o.foes) == 0 and ' has nobody yet' or ' all down'))
return
end
foundry_Note('order attack: ' .. (o.enc and (o.enc .. ':') or '') .. o.squad .. ' on ' .. foundry_Name(o.cur))
foundry_AttackAt(o, o.cur)
end
-- 0.515: "pick": "seen": the nearest living foe one of the attackers can see
-- (Foundry_Sees, any way they face, a clear line), else the nearest; Attack
-- again when the pick changes, and every 12 s anyway (retail's KillEmAll
-- gives it every 5 s)
function foundry_AttackPick(o)
if not foundry_FoesHere(o) then return end
local tAt = {{}}
for j, a in ipairs(o.members) do
if Utility_DoesActorExist(a) and Actor_IsAlive(a) then
local x, y, z = Actor_GetPosition(a)
if x then table.insert(tAt, {{ a, x, z }}) end
end
end
local tFoes = {{}}
for j, f in ipairs(o.foes) do
if Utility_DoesActorExist(f) and Actor_IsAlive(f) then table.insert(tFoes, f) end
end
local nFoes = table.getn(tFoes)
if o.pplayer then table.insert(tFoes, 'player0') end
if nFoes == 0 and not o.pplayer then
o.hunting = nil
if table.getn(o.foes) == 0 then       -- 0.517: nobody in it yet: again when someone joins (foundry_Join)
foundry_Note('attack: ' .. (o.enc and (o.enc .. ':') or '') .. o.squad .. ', ' .. o.foesquad .. ' has nobody yet')
else
foundry_Note('attack: ' .. (o.enc and (o.enc .. ':') or '') .. o.squad .. ', ' .. o.foesquad .. ' all down')
end
return
end
if table.getn(tAt) == 0 then return end              -- none of them left (or not here yet)
local best, bestd, seenb, seend = nil, nil, nil, nil
for j, f in ipairs(tFoes) do
local fx, fy, fz = Actor_GetPosition(f)
if fx then
local dd, seer = nil, nil
for k, t in ipairs(tAt) do
local e = (t[2] - fx) * (t[2] - fx) + (t[3] - fz) * (t[3] - fz)
if not dd or e < dd then dd = e end
if not seer and Foundry_Sees and e <= o.prange * o.prange and Foundry_Sees(t[1], f, o.prange, 360, 4, 1) then seer = t[1] end
end
if dd and (not bestd or dd < bestd) then best, bestd = f, dd end
if seer and (not seend or dd < seend) then seenb, seend = f, dd end
end
end
local how = 'nearest'
if seenb then best, bestd, how = seenb, seend, 'seen' end
-- 0.545: "seen_only": none seen, no order (they keep their posts and their own AI)
if o.ponly and not seenb then
if o.how ~= 'none' then
o.cur, o.how, o.ticks = nil, 'none', 0
foundry_Note('attack: ' .. (o.enc and (o.enc .. ':') or '') .. o.squad .. ' sees no foe within ' .. o.prange
             .. ' m: no order, left at their posts (nearest ' .. (bestd and foundry_Tenths(foundry_Root(bestd)) or '?') .. ' m)')
end
return
end
if not best then return end
o.ticks = (o.ticks or 0) + 1
if best ~= o.cur or how ~= o.how then
o.cur, o.how, o.ticks = best, how, 0
foundry_Note('attack: ' .. (o.enc and (o.enc .. ':') or '') .. o.squad .. ' on ' .. foundry_Name(best) .. ' (' .. how .. '), '
             .. foundry_Tenths(foundry_Root(bestd)) .. ' m')
foundry_AttackAt(o, best)
elseif o.ticks >= 4 then
o.ticks = 0
foundry_AttackAt(o, best)
end
end
function foundry_AttackTick()
local bAny = false
for i, o in ipairs(tFoundryOrders) do
if o.hunting and o.pick then foundry_AttackPick(o)
elseif o.hunting then
if not (o.cur and Utility_DoesActorExist(o.cur) and Actor_IsAlive(o.cur)) then foundry_AttackNext(o) end
end
if o.hunting then
bAny = true
end
end
if bAny then Event_RelativeTimer('foundry_AttackTick', 'b', 3.0) else bFoundryAttackTick = false end
end
-- A strike (0.394): each target blown up in turn, "spacing" seconds apart
-- (retail's Actor_KillWithMortar: the explosion, then it's destroyed).
-- 0.487: a strike the mission calls is nobody's (Foundry_OwnerlessZone: no
-- blame, grudge, kill mood or fine for the player there)
function foundry_StrikeZone(x, z, r, s, all, what)
if Foundry_OwnerlessZone then
Foundry_OwnerlessZone(x, z, r, s, all)
local fx, fz = x, z
if math and math.floor then fx, fz = math.floor(x + 0.5), math.floor(z + 0.5) end
foundry_Note(what .. ': ownerless zone at ' .. fx .. ', ' .. fz .. ', ' .. r .. ' m for ' .. s .. ' s')
else
foundry_Note(what .. ': no Foundry Console, so the player may be blamed for it')
end
end
-- 0.487: a warning in the log when it lands within 60 m of someone a defend
-- objective under way keeps alive
function foundry_StrikeNear(x, z, what)
for sName, o in pairs(tFoundryActive) do
if o.kind == 'defend' and not o.done and o.targets then
for j, a in ipairs(o.targets) do
if Utility_DoesActorExist(a) and Actor_IsAlive(a) then
local ax, ay, az = Actor_GetPosition(a)
if ax and (ax - x) * (ax - x) + (az - z) * (az - z) < 3600 then
foundry_Note('WARNING: ' .. what .. ' lands within 60 m of ' .. tostring(a) .. ', whom ' .. o.name .. ' keeps alive')
end
end
end
end
end
end
function foundry_StrikeStep(o)
o.i = o.i + 1
local a = o.members[o.i]
if not a then return end
if Utility_DoesActorExist(a) then
-- 0.487: nobody's fault (Gaza: a contract's strike cost the player IDF mood
-- and cancelled a contract): all damage within 60 m
local x, y, z = Actor_GetPosition(a)
if x then
-- 0.508: 45 s (Gaza: deaths after the shells, from fire and falls, were charged to the player)
foundry_StrikeZone(x, z, 60, 45, true, 'strike on ' .. tostring(a))
foundry_StrikeNear(x, z, 'strike on ' .. tostring(a))
end
Actor_KillWithMortar(a)
end
if o.members[o.i + 1] then
if o.spacing > 0 then Event_RelativeTimer(o.scb, 'b', o.spacing) else foundry_StrikeStep(o) end
end
end
function foundry_Say(r)
if r.delay and not r.due then
if not r.waiting then r.waiting = true Event_RelativeTimer(r.cb, 'b', r.delay) end
return
end
if foundry_Unless(r, 'radio line ' .. tostring(r.sound or r.text)) then r.said = true return end
r.said = true
-- 0.541: a voiced line shows only as the game's subtitle (the banter queue's
-- Radio_QueueMessage, as retail's radio; the player's subtitle setting
-- decides). 0.610: so does a line with no recording, for about as long as it
-- takes to say (Foundry Console queues it in the game's subtitle box); without
-- Foundry Console it's the message at the top, as before
local bSub = not r.sound and r.cue and Foundry_Subtitle and Foundry_Subtitle(r.cue, r.secs)
foundry_Note(r.sound and ('radio: ' .. r.sound .. ' voiced, subtitle only')
             or ('radio: ' .. r.text .. ' text only, no recording' .. (bSub and (', subtitle for ' .. r.secs .. ' s') or ', as a message')))
if r.sound and r.from and Utility_DoesActorExist(r.from) and Actor_IsAlive(r.from) then
-- 0.616: said by someone in the world, from where they stand (its cue 3D)
iFoundryRadioPending = iFoundryRadioPending + 1
local _, n = Audio_PlayVoiceoverCB(r.sound, 'foundry_RadioDone', r.from)
foundry_Note('radio: ' .. r.sound .. ' said by ' .. r.from .. ' (' .. tostring(n) .. ' s)')
elseif r.sound then
if r.from then foundry_Note('radio: ' .. r.sound .. ': ' .. r.from .. ' is gone, so on the radio') end
iFoundryRadioPending = iFoundryRadioPending + 1
banter_Add{{ r.sound, prePad = 3.5, callback = foundry_RadioDone }}
elseif not bSub then
util_ObjMsgPrint{{ sMsg = Utility_GetStringById(r.text), sType = 'GENERAL' }}
end
end
function foundry_RadioDone()
iFoundryRadioPending = iFoundryRadioPending - 1
if iFoundryRadioPending <= 0 and bFoundryFinishing then foundry_Finish() end
end

-- Fail conditions: someone protected dies, the timer runs out, or the player
-- leaves a zone. sReasonForFailure is the string mission_MissionFailure shows.
-- Each begins at the start, or at its "from": an objective starts or is done
-- (foundry_FailsFrom), or the player enters a zone.
function foundry_SetupFail()
for i, f in ipairs(tFoundryFail) do
if not f.from then foundry_ArmFail(f)
elseif f.from == 'zone' then Event_ActorInBoundary('foundry_FailZone', 'b', 'player0', f.fzone, true) end
end
end
function foundry_FailsFrom(sWhen, sName)
for i, f in ipairs(tFoundryFail) do
if f.from == sWhen and f.after == sName then foundry_ArmFail(f) end
end
end
function foundry_FailZone(playerActor, boundaryName)
for i, f in ipairs(tFoundryFail) do
if f.from == 'zone' and f.fzone == boundaryName then foundry_ArmFail(f) end
end
end
function foundry_ArmFail(f)
if f.armed or f.off or bFoundryOver then return end
-- on someone who arrives later ("waves"): armed once they're there
local sWave = f.targets and foundry_WaitsFor(f.targets)
if sWave then f.waitFor = sWave foundry_Note('fail condition ' .. f.kind .. ' waits for ' .. sWave) return end
f.armed = true
foundry_Note('fail condition on: ' .. f.kind)
if f.kind == 'timer' then foundry_LegOn(f) end
if f.kind == 'dies' then
for j, a in ipairs(f.targets) do
-- 0.573: never in place of an objective watching them (foundry_Died looks at
-- every armed "dies" anyway): Gaza's sw_allies21 hostages' "dies" took the
-- escort's place, so their reaching the zone was never counted
local wid = Utility_GetActorAsInt(a)
if not tFoundryWatch[wid] or tFoundryWatch[wid].kind == 'dies' then tFoundryWatch[wid] = f end
Event_ActorHitPointsLessThan('foundry_Died', 'b', a, 1)
end
elseif f.kind == 'alarm' then
for j, a in ipairs(f.targets) do Event_AlarmUsed(f.cb, 'b', a, true) end
elseif f.kind == 'hostile' then
for j, a in ipairs(f.targets) do Event_ActorIsHostileToward(f.cb, 'b', a, 'player0', true) end
elseif f.kind == 'attacked' then
-- 0.493: the player (or the vehicle they're in) hit one of them: the port
-- notes the player's hits (Foundry Console's Foundry_PlayerHit), looked at
-- twice a second; an attitude change alone (a disguise, a mood) isn't one
if Foundry_PlayerHit then
f.since = Foundry_PlayerHit() or 0
if not bFoundryHitTick then bFoundryHitTick = true Event_RelativeTimer('foundry_HitTick', 'b', 0.5) end
else
foundry_Note('fail condition attacked: needs Foundry Console (Foundry_PlayerHit), so it is off')
end
elseif f.kind == 'spotted' then
Event_ActorSpottedTrespassing(f.cb, 'b', 'player0', f.faction, true)
elseif f.kind == 'escapes' then
for j, a in ipairs(f.targets) do foundry_FleeAdd(a, f.flee) end
-- 0.504: each entry looked at (foundry_EscapeHit): a captive or one riding with the player is let through
foundry_Note('escape check armed: ' .. table.getn(f.targets) .. ' must not reach ' .. f.zone
             .. (f.aboard and (' aboard ' .. f.aboard) or ' free'))
for j, a in ipairs(f.targets) do Event_ActorInBoundary(f.ecb, 'b', a, f.zone, true) end
elseif f.kind == 'casualties' then
f.events = {{}}
for j, k in ipairs(f.kinds) do table.insert(f.events, Event_OdfHitPointsLessThan(f.ccb, 'b', k, 1, true)) end
elseif f.kind == 'timer' then
tFoundryTimer = f
f.hud = HUD_AddTrayDisplay{{ {{ DisplayClock = true, nObjStyle = HUD.STYLE.NORMAL, nStart = f.seconds, nLimit = 0,
                                fCallback = foundry_TimeUp }} }}
else
Event_ActorInBoundary('foundry_Left', 'b', 'player0', f.zone, false)
end
end
function foundry_Fail(sReason)
if bFoundryOver then return end
bFoundryOver = true
foundry_Note('FAILED: ' .. tostring(sReason))
foundry_CardsFlush('the contract failed')
if foundry_PostReleaseAll then foundry_PostReleaseAll('the contract failed') end
foundry_StopTimer()
if bFoundryMusic then foundry_NormalMusic() end
foundry_NormalWeather()
sReasonForFailure = sReason
mission_MissionFailure()
end
function foundry_HitTick()
local bAny = false
for i, f in ipairs(tFoundryFail) do
if f.kind == 'attacked' and f.armed and not f.off and not bFoundryOver then
bAny = true
for j, a in ipairs(f.targets) do
if Utility_DoesActorExist(a) and Foundry_PlayerHit(a, f.since) then
foundry_Note('fail condition attacked: the player hit ' .. a)
foundry_FailIf(i)
break
end
end
end
end
if bAny and not bFoundryOver then Event_RelativeTimer('foundry_HitTick', 'b', 0.5) else bFoundryHitTick = false end
end
function foundry_FailIf(i)
local f = tFoundryFail[i]
if f and not f.off then foundry_FailCond(f) end
end
-- 0.504: an "escapes" target entered its zone. Not an escape while a captive
-- (subdued, which carried is too) or riding while the player rides; with
-- "aboard", only while in that vehicle. Let through, it's looked at each second
-- while it's still in the zone, and watched for coming in again once out.
function foundry_EscapeWhy(f, a)
if not Utility_DoesActorExist(a) or not Actor_IsAlive(a) then return 'gone' end
if Actor_IsSubdued(a) then return 'captive' end
if f.aboard then
local inside = false
if Utility_DoesActorExist(f.aboard) then
local tD, tG, tP = ActorVehicle_GetRiderList(f.aboard, true, true, true)
for k, t in ipairs({{ tD or {{}}, tG or {{}}, tP or {{}} }}) do
for j, r in pairs(t) do
if Utility_GetActorAsInt(r) == Utility_GetActorAsInt(a) then inside = true end
end
end
end
if not inside then return 'not aboard ' .. f.aboard end
return nil
end
-- 0.593: only in the player's own vehicle. Ai_IsPassenger is true in any seat,
-- the driver's too (0x83850, 0x7ED00): driving his own car in while the player
-- chased in another never counted as escaping
if Ai_IsPassenger(a) and Ai_IsPassenger('player0') then
local va = Utility_GetActorsVehicle and Utility_GetActorsVehicle(a)
local vp = Utility_GetActorsVehicle and Utility_GetActorsVehicle('player0')
if not va or not vp or Utility_GetActorAsInt(va) == Utility_GetActorAsInt(vp) then return 'riding with the player' end
end
return nil
end
function foundry_EscapeHit(i, a, z)
local f = tFoundryFail[i]
if not f or f.off or bFoundryOver then return end
local sWho = tostring(a)
local why = foundry_EscapeWhy(f, a)
if not why then
foundry_Note('escape: ' .. sWho .. ' entered ' .. f.zone .. ', free' .. (f.aboard and (' and aboard ' .. f.aboard) or '') .. ': fail')
foundry_FailCond(f)
return
end
if why == 'gone' then return end
foundry_Note('escape: ' .. sWho .. ' entered ' .. f.zone .. ', ignored (' .. why .. ')')
f.inside = f.inside or {{}}
f.inside[sWho] = true
if not bFoundryEscapeTick then bFoundryEscapeTick = true Event_RelativeTimer('foundry_EscapeTick', 'b', 1.0) end
end
-- 0.579: an escapes or verify target killed or subdued, logged once:
-- "stopped: <a> at (x, z), N m from <zone>, on foot | aboard <vehicle>"
function foundry_StopAboard(a)
local I = Utility_GetActorAsInt
local me = I(a)
for i, v in ipairs(tFoundryStopVeh) do
if Utility_DoesActorExist(v) then
for j, r in pairs(ActorVehicle_GetRiderList(v, true, true, true) or {{}}) do
if I(r) == me then return v end
end
end
end
if Ai_IsPassenger(a) then return 'a vehicle (not one the contract names)' end
return nil
end
function foundry_StopTick()
bFoundryStopTick = false
local any = false
for i, w in ipairs(tFoundryStops) do
if not w.done then
local how
if not Utility_DoesActorExist(w.a) then
if w.seen then how = 'gone' end
else
w.seen = true
local x, y, z = Actor_GetPosition(w.a)
if x then w.x, w.z = x, z end
if not Actor_IsAlive(w.a) then how = 'killed'
elseif Actor_IsSubdued(w.a) then how = 'subdued' end
if how then w.on = foundry_StopAboard(w.a) end
end
if how then
w.done = true
local s = 'stopped: ' .. w.a .. ' (' .. how .. ')'
if w.x then
s = s .. ' at (' .. foundry_Tenths(w.x) .. ', ' .. foundry_Tenths(w.z) .. ')'
if w.zx then s = s .. ', ' .. foundry_Tenths(foundry_Root((w.x - w.zx) * (w.x - w.zx) + (w.z - w.zz) * (w.z - w.zz))) .. ' m from ' .. w.zone end
end
if how ~= 'gone' then s = s .. ', ' .. (w.on and ('aboard ' .. w.on) or 'on foot') end
foundry_Note(s)
else
any = true
end
end
end
if any and not bFoundryOver then bFoundryStopTick = true Event_RelativeTimer('foundry_StopTick', 'b', 1.0) end
end
function foundry_EscapeTick()
bFoundryEscapeTick = false
if bFoundryOver then return end
local bAny = false
for i, f in ipairs(tFoundryFail) do
if f.kind == 'escapes' and f.inside and not f.off then
for sWho, on in pairs(f.inside) do
if on then
if not foundry_InZone(sWho, f.zone) then
f.inside[sWho] = nil
foundry_Note('escape: ' .. sWho .. ' left ' .. f.zone .. '; watched again')
Event_ActorInBoundary(f.ecb, 'b', sWho, f.zone, true)
else
local why = foundry_EscapeWhy(f, sWho)
if not why then
foundry_Note('escape: ' .. sWho .. ' in ' .. f.zone .. ', now free' .. (f.aboard and (' and aboard ' .. f.aboard) or '') .. ': fail')
foundry_FailCond(f)
return
end
if why ~= 'gone' then bAny = true else f.inside[sWho] = nil end
end
end
end
end
end
if bAny then bFoundryEscapeTick = true Event_RelativeTimer('foundry_EscapeTick', 'b', 1.0) end
end
function foundry_StopTimer()
if tFoundryTimer and tFoundryTimer.hud then HUD_RemoveTrayDisplay(tFoundryTimer.hud) tFoundryTimer.hud = nil end
if tFoundryFast and tFoundryFast.hud then HUD_RemoveTrayDisplay(tFoundryFast.hud) tFoundryFast.hud = nil end
for sName, o in pairs(tFoundryActive) do
if o.kind == 'defend' and o.hud then HUD_RemoveTrayDisplay(o.hud) o.hud = nil end
if o.kind == 'morale' and o.watching then foundry_MoraleEnd(o) end
if o.barOn then o.barOn = false foundry_TrayOff(o.name) end
end
end
-- Finish fast: the clock ran out first; the bonus is lost.
function foundry_TooSlow(hDisplay, eState)
if eState ~= HUD.STATE.LIMIT then return end
if foundry_ClockLater(foundry_TooSlow, hDisplay) then return end
local o = tFoundryFast
if not o or o.done or bFoundryOver then return end
o.done = true
if o.hud then HUD_RemoveTrayDisplay(o.hud) o.hud = nil end
foundry_Note(o.name .. ': too slow')
util_ObjMsgPrint{{ sMsg = o.text, sType = 'BON_OBJ_FAIL', vIdx = 2, sObjective = o.name }}
mission_RemoveObjective(o.name)
end
function foundry_Died(aActor)
if tFoundryCleared and tFoundryCleared[Utility_GetActorAsInt(aActor)] then return end   -- removed by a "clear"
local id = Utility_GetActorAsInt(aActor)
local w = tFoundryWatch[id]
-- 0.573: an escort of theirs, whatever holds the slot
local e = foundry_EscortOf(aActor, id)
if e and e ~= w then foundry_EscortLost(e, aActor) end
if w then
if w.kind == 'escort' then foundry_EscortLost(w, aActor)
elseif w.kind == 'defend' then foundry_DefendLost(w)
elseif w.kind == 'deliver' and w.targets then
if not w.done then foundry_DeliverLost(w, id) return end
elseif w.kind == 'deliver' or w.kind == 'board' then
if not w.done then foundry_ObjLost(w, foundry_TargetName(w, id) .. ' destroyed') return end
elseif not w.off then foundry_DiedAt(w, aActor) foundry_FailCond(w) return end
end
-- 0.477: a "dies" fail condition on them too: the watch holds one thing per
-- actor, and an objective on the same person (a board, once done) took its
-- place, so their death no longer failed the contract (Gaza's sw_china21 officer)
if bFoundryOver then return end
for i, f in ipairs(tFoundryFail) do
if f.kind == 'dies' and f ~= w and f.armed and not f.off then
for j, a in ipairs(f.targets) do
if Utility_GetActorAsInt(a) == id then foundry_DiedAt(f, a) foundry_FailCond(f) return end
end
end
end
end
-- 0.583: a timed leg (Lifeline): its clock from when it began, made with
-- so much to spare, or missed with the vehicle so far (straight line) from its zone
function foundry_LegOn(f)
f.t0 = Mission_GetTime()
if f.lveh and Utility_DoesActorExist(f.lveh) then
local x, y, z = Actor_GetPosition(f.lveh)
f.sx = x f.sz = z
end
foundry_Note('leg ' .. f.leg .. ': on, limit ' .. foundry_Tenths(f.seconds) .. ' s'
             .. (f.lveh and (', ' .. f.lveh .. ' ' .. foundry_Tenths(foundry_LegLeft(f) or 0) .. ' m (straight line) from ' .. f.lzone) or ''))
end
function foundry_LegLeft(f)
if not f.lveh or not Utility_DoesActorExist(f.lveh) then return nil end
local x, y, z = Actor_GetPosition(f.lveh)
return foundry_Root((x - f.lx) * (x - f.lx) + (z - f.lz) * (z - f.lz))
end
function foundry_LegMade(f)
local t = Mission_GetTime() - (f.t0 or Mission_GetTime())
foundry_Note('leg ' .. f.leg .. ': limit ' .. foundry_Tenths(f.seconds) .. ' s, made in ' .. foundry_Tenths(t)
             .. ' s (' .. foundry_Tenths(f.seconds - t) .. ' s spare)')
end
function foundry_LegMissed(f)
local left = foundry_LegLeft(f)
local s = 'leg ' .. f.leg .. ': limit ' .. foundry_Tenths(f.seconds) .. ' s run out'
if left then
s = s .. ', ' .. f.lveh .. ' still ' .. foundry_Tenths(left) .. ' m (straight line) from ' .. f.lzone
if f.sx then
local x, y, z = Actor_GetPosition(f.lveh)
local gone = foundry_Root((x - f.sx) * (x - f.sx) + (z - f.sz) * (z - f.sz))
local from = foundry_Root((f.sx - f.lx) * (f.sx - f.lx) + (f.sz - f.lz) * (f.sz - f.lz))
local made = from - left
if made > 1 and f.seconds > 0 then
s = s .. '; missed by about ' .. foundry_Tenths(left * f.seconds / made) .. ' s at its pace so far ('
      .. foundry_Tenths(made / f.seconds) .. ' m/s closing, ' .. foundry_Tenths(gone) .. ' m from its start)'
else s = s .. '; it got no closer' end
end
elseif f.lveh then s = s .. ', ' .. f.lveh .. ' not in the world' end
foundry_Note(s)
end
-- 0.615: a clock at its limit is told from inside the game's own loop over the
-- displays (hud.lua's HUD_TrayUpdate); taking one off and adding the next
-- there broke that loop ("invalid key for `next'"), so what follows waits
-- until it's over.
tFoundryClocksOut = {{}}
function foundry_ClockLater(fDone, hDisplay)
if bFoundryClockNow then return false end
table.insert(tFoundryClocksOut, {{ fDone, hDisplay }})
Event_RelativeTimer('foundry_ClocksOut', 'b', 0.01)
return true
end
function foundry_ClocksOut()
local t = tFoundryClocksOut
tFoundryClocksOut = {{}}
bFoundryClockNow = true
for i, c in ipairs(t) do c[1](c[2], HUD.STATE.LIMIT) end
bFoundryClockNow = false
end
function foundry_TimeUp(hDisplay, eState)
if eState ~= HUD.STATE.LIMIT then return end
if foundry_ClockLater(foundry_TimeUp, hDisplay) then return end
if tFoundryTimer and not tFoundryTimer.off then foundry_LegMissed(tFoundryTimer) foundry_FailCond(tFoundryTimer) end
end
function foundry_Left(playerActor, boundaryName)
for i, f in ipairs(tFoundryFail) do
if f.kind == 'leave' and f.zone == boundaryName and f.armed and not f.off then foundry_FailCond(f) end
end
end
-- An objective is done: the fail conditions that last until then end.
function foundry_EndFail(sName)
for i, f in ipairs(tFoundryFail) do
if f.untilObj == sName then
if f.kind == 'timer' and f.armed and not f.off then foundry_LegMade(f) end
f.off = true
if f == tFoundryTimer then foundry_StopTimer() end
end
end
end

-- Escort: they follow the player; done when every survivor has reached the
-- zone, failed when they're all dead.
-- 0.573: the escort objective with aActor among its targets (the watch slot
-- may hold something else of theirs)
function foundry_EscortOf(aActor, k)
local o = tFoundryWatch[k]
if o and o.kind == 'escort' and not o.done then return o end
for sName, e in pairs(tFoundryActive) do
if e.kind == 'escort' and e.watching and not e.done then
for j, a in ipairs(e.targets) do if Utility_GetActorAsInt(a) == k then return e end end
end
end
return nil
end
function foundry_EscortIn(aActor, boundaryName, oSeen)
-- 0.609: the zone's event passes a third value of its own (true), not an objective
if type(oSeen) ~= 'table' then oSeen = nil end
local k = Utility_GetActorAsInt(aActor)
local o = oSeen or foundry_EscortOf(aActor, k)
if not o or o.kind ~= 'escort' or o.done or o.zone ~= boundaryName or o.inZone[k] then return end
if o.foot and Ai_IsPassenger(aActor) then return end   -- 0.428 "on_foot": riding in doesn't count (the look each second finds them on foot)
o.inZone[k] = true
o.arrived = o.arrived + 1
if oSeen then
foundry_Note(o.name .. ': ' .. tostring(aActor) .. ' arrived (seen in the zone, no entry event) (' .. o.arrived .. ' there)')
else
foundry_Note(o.name .. ': ' .. tostring(aActor) .. ' reached ' .. boundaryName .. ' (' .. o.arrived .. ' there)')
end
foundry_EscortCheck(o)
end
function foundry_EscortTick()
bFoundryEscortTick = false
local waiting = false
for sName, o in pairs(tFoundryActive) do
if o.kind == 'escort' and o.watching and not o.done then
waiting = true
for j, a in ipairs(o.targets) do
if not o.inZone[Utility_GetActorAsInt(a)] and Utility_DoesActorExist(a) and Actor_IsAlive(a)
and foundry_InZone(a, o.zone) then foundry_EscortIn(a, o.zone, o) end
end
if o.far then foundry_FarCheck(o) end
if o.cbeyond then foundry_CatchUp(o) end
foundry_EscortLog(o)
end
end
if waiting and not bFoundryOver then bFoundryEscortTick = true Event_RelativeTimer('foundry_EscortTick', 'b', 1.0) end
end
-- Board (0.425): how many are aboard now; done when every living one is at once.
function foundry_BoardTick()
bFoundryBoardTick = false
local waiting = false
for sName, o in pairs(tFoundryActive) do
if o.kind == 'board' and o.watching and not o.done then
waiting = true
local n, all = 0, 0
for j, a in ipairs(o.targets) do
if Utility_DoesActorExist(a) and Actor_IsAlive(a) then
all = all + 1
if Ai_IsPassenger(a) then n = n + 1 end
end
end
if n ~= o.down then
local bUp = n > o.down
o.down = n
foundry_Note(o.name .. ': ' .. n .. ' of ' .. all .. ' aboard')
if n >= all and all > 0 then
foundry_Done(o)
else
local sMsg, iIdx = foundry_Kind(o)
util_ObjMsgPrint{{ sMsg = o.text, sType = sMsg .. (bUp and 'UPD_POS' or 'UPD_NEG'), vIdx = iIdx,
                  tCounter = {{ vCurr = n, vLim = all }}, sObjective = o.name }}
end
end
end
end
if waiting and not bFoundryOver then bFoundryBoardTick = true Event_RelativeTimer('foundry_BoardTick', 'b', 0.5) end
end
function foundry_EscortLost(o, aActor)
if o.done then return end
local k = Utility_GetActorAsInt(aActor)
if o.inZone[k] then o.arrived = o.arrived - 1 end
o.inZone[k] = nil
o.dead = o.dead + 1
if table.getn(o.targets) - o.dead < (o.need or 1) then
foundry_ObjLost(o, foundry_TargetName(o, k) .. ' died (' .. o.dead .. ' of ' .. table.getn(o.targets) .. ' lost)')
else foundry_EscortCheck(o) end
end
-- Subdue: a target was killed instead. A main objective fails the mission;
-- a bonus one is lost.
function foundry_TargetKilled(sActor, sObjName)
local o = tFoundryActive[sObjName]
if not o or o.done then return end
foundry_ObjLost(o, tostring(sActor) .. ' killed, not subdued')
end

-- Hold: in the zone, a clock counts down; leaving stops it (and it starts
-- again from the top on coming back).
function foundry_HoldIn(playerActor, boundaryName)
for sName, o in pairs(tFoundryActive) do
if o.kind == 'hold' and o.zone == boundaryName and not o.done and not o.holding then
foundry_HoldStart(o, 'in the zone, clock running')
Event_ActorInBoundary('foundry_HoldOut', 'b', 'player0', o.zone, false)
end
end
end
function foundry_HoldStart(o, why)
o.holding = true
tFoundryHolding = o
foundry_Note(o.name .. ': ' .. why)
o.hud = HUD_AddTrayDisplay{{ {{ DisplayClock = true, nObjStyle = HUD.STYLE.NORMAL, nStart = o.seconds, nLimit = 0,
                                fCallback = foundry_HoldDone }} }}
end
function foundry_HoldStop(o, why)
o.holding = false
foundry_Note(o.name .. ': ' .. why)
if o.hud then HUD_RemoveTrayDisplay(o.hud) o.hud = nil end
local sMsg, iIdx = foundry_Kind(o)
util_ObjMsgPrint{{ sMsg = o.text, sType = sMsg .. 'UPD_NEG', vIdx = iIdx, sObjective = o.name }}
end
-- 0.607: "with" (PA 3, user: "It should require that both the player and the
-- journalist be within the objective zone"): the clock runs while the player
-- and every living one of them is in. Who is in is looked at each second, not
-- waited for as an event, so one there first counts; on foot or in a vehicle
-- that is in it. A dead one, or one not in the world, isn't waited for.
function foundry_HoldAt(a, sZone)
if foundry_InZone(a, sZone) then return true end
local v = Utility_GetActorsVehicle and Utility_GetActorsVehicle(a)
return (v and foundry_InZone(v, sZone)) and true or false
end
function foundry_HoldTick()
bFoundryHoldTick = false
if bFoundryOver then return end
local any = false
for sName, o in pairs(tFoundryActive) do
if o.kind == 'hold' and o.with and not o.done then
any = true
local pin = foundry_HoldAt('player0', o.zone)
local out = nil
for j, a in ipairs(o.with) do
if not out and Utility_DoesActorExist(a) and Actor_IsAlive(a) and not foundry_HoldAt(a, o.zone) then out = a end
end
if not pin then
if o.holding then foundry_HoldStop(o, 'player left the zone, clock stopped') end
o.waitt, o.waitsaid, o.waitfor = nil, nil, nil
elseif not out then
if not o.holding then foundry_HoldStart(o, 'all in, clock running') end
o.waitt, o.waitfor = nil, nil
else
if o.holding then foundry_HoldStop(o, out .. ' left the zone, clock stopped') end
if o.waitfor ~= out then
o.waitfor = out
foundry_Note(o.name .. ': player in the zone, waiting for ' .. out .. ' (' .. foundry_Tenths(foundry_Apart(out, 'player0')) .. ' m off)')
end
o.waitt = (o.waitt or -1) + 1
if o.waitt >= 2 and not o.waitsaid then       -- (once each time the player comes in)
o.waitsaid = true
util_ObjMsgPrint{{ sMsg = Utility_GetStringById(o.withtext), sType = 'GENERAL' }}
end
end
end
end
if any then bFoundryHoldTick = true Event_RelativeTimer('foundry_HoldTick', 'b', 1.0) end
end
function foundry_HoldOut(playerActor, boundaryName)
local o = tFoundryHolding
if not o or o.done or not o.holding or o.zone ~= boundaryName then return end
foundry_HoldStop(o, 'left the zone, clock stopped')
Event_ActorInBoundary('foundry_HoldIn', 'b', 'player0', o.zone, true)
end
function foundry_HoldDone(hDisplay, eState)
if eState ~= HUD.STATE.LIMIT then return end
if foundry_ClockLater(foundry_HoldDone, hDisplay) then return end
local o = tFoundryHolding
if not o or o.done or not o.holding then return end
if o.hud then HUD_RemoveTrayDisplay(o.hud) o.hud = nil end
foundry_Done(o)
end

-- Deliver: the vehicle is in the zone.
function foundry_Delivered(aActor, boundaryName)
local id = Utility_GetActorAsInt(aActor)
local o = tFoundryWatch[id]
if not o or o.kind ~= 'deliver' or o.done or o.zone ~= boundaryName then return end
if not o.targets then
if o.landed then
-- 0.539: in, but done only once set down (foundry_LandTick)
if not o.landing then o.landing = true Event_RelativeTimer('foundry_LandTick', 'b', 0.5) end
return
end
foundry_Done(o)
return
end
-- 0.538: one of several
if o.inZone[id] then return end
o.inZone[id] = true
o.arrived = o.arrived + 1
local a = foundry_TargetName(o, id)
for j, t in ipairs(o.targets) do if t == a then Objective_Remove(o.name .. 'v' .. j) end end
local alive = table.getn(o.targets) - o.lostn
foundry_Note('deliver: ' .. a .. ' reached ' .. o.zone .. ' (' .. o.arrived .. ' of ' .. o.need .. '); '
.. alive .. ' of ' .. table.getn(o.targets) .. ' alive')
if o.arrived >= o.need then foundry_Done(o) end
end
-- 0.539: "landed": each half second while the objective runs, the aircraft
-- in the zone, under 1 m/s and within 3 m of the ground (the terrain, or the
-- zone's own height: a pad on a roof) for a second is landed. Entering, or
-- hovering, while still flying is logged.
function foundry_LandTick()
local o
for n, w in pairs(tFoundryActive) do if w.kind == 'deliver' and w.landed and w.landing and not w.done then o = w end end
if not o or bFoundryOver then return end
local v = o.vehicle
if Utility_DoesActorExist(v) and Actor_IsAlive(v) and foundry_InZone(v, o.zone) then
local x, y, z = Actor_GetPosition(v)
local sp = Actor_GetVelocity and Actor_GetVelocity(v) or 0
local g = Utility_GetTerrainHeightAtXZ and Utility_GetTerrainHeightAtXZ(x, z) or y
local up = y - g
if o.y and y - o.y < up then up = y - o.y end
if up < 0 then up = 0 - up end
if sp < 1 and up < 3 then
o.still = (o.still or 0) + 1
if o.still >= 2 then
if not o.setDown then
o.setDown = true
local d = 0
if o.x then d = foundry_Root((x - o.x) * (x - o.x) + (z - o.z) * (z - o.z)) end
foundry_Note('deliver: ' .. v .. ' landed at ' .. o.zone .. ', ' .. foundry_Tenths(d) .. ' m from the spot ('
.. foundry_Tenths(sp) .. ' m/s, ' .. foundry_Tenths(up) .. ' m up)')
end
if not o.exit then foundry_Done(o) return end
-- 0.589 "exit": done once the player is out of it, landed
local pv = Utility_GetActorsVehicle and Utility_GetActorsVehicle('player0')
local aboard = pv and Utility_GetActorAsInt(pv) == Utility_GetActorAsInt(v)
if not aboard then
local px, py, pz = Actor_GetPosition('player0')
local pd = px and foundry_Root((px - x) * (px - x) + (pz - z) * (pz - z))
foundry_Note('deliver: player out of ' .. v .. ' (' .. (foundry_OnFoot('player0') and 'on foot' or 'in another vehicle')
.. (px and (' at (' .. foundry_Tenths(px) .. ', ' .. foundry_Tenths(pz) .. '), ' .. foundry_Tenths(pd) .. ' m from it') or '') .. ')')
foundry_Done(o)
return
end
if not o.exitSaid then
o.exitSaid = true
foundry_Note('deliver: ' .. v .. ' landed, the player still aboard: waiting for him to get out')
util_ObjMsgPrint{{ sMsg = Utility_GetStringById(o.exittext), sType = 'GENERAL' }}
end
end
else
if o.setDown then
o.setDown, o.exitSaid = nil, nil
foundry_Note('deliver: ' .. v .. ' lifted off again: not landed (' .. foundry_Tenths(sp) .. ' m/s, ' .. foundry_Tenths(up) .. ' m up)')
end
o.still = 0
if not o.flyLogged or Mission_GetTime() - o.flyLogged >= 5 then
o.flyLogged = Mission_GetTime()
foundry_Note('deliver: ' .. v .. ' in ' .. o.zone .. ' still flying (' .. foundry_Tenths(sp) .. ' m/s, '
.. foundry_Tenths(up) .. ' m up): not landed yet')
end
end
else
if o.setDown then
o.setDown, o.exitSaid = nil, nil
foundry_Note('deliver: ' .. v .. ' lifted off again: not landed (out of ' .. o.zone .. ')')
end
o.still, o.flyLogged = 0, nil
end
Event_RelativeTimer('foundry_LandTick', 'b', 0.5)
end
-- 0.538: a vehicle of several destroyed: its marker off; failed only once
-- too few are left to reach "need"
function foundry_DeliverLost(o, id)
local a = foundry_TargetName(o, id)
if o.inZone[id] then
foundry_Note('deliver: ' .. a .. ' destroyed in ' .. o.zone .. ' (it had arrived; still counted)')
return
end
o.lostn = o.lostn + 1
for j, t in ipairs(o.targets) do if t == a then Objective_Remove(o.name .. 'v' .. j) end end
foundry_Note('deliver: ' .. a .. ' destroyed; ' .. (table.getn(o.targets) - o.lostn) .. ' of ' .. table.getn(o.targets)
.. ' alive, ' .. o.arrived .. ' of ' .. o.need .. ' arrived')
foundry_DeliverCheck(o)
end
function foundry_DeliverCheck(o)
if o.done then return end
local left = table.getn(o.targets) - o.lostn
if left < o.need then
local why = 'only ' .. left .. ' of ' .. table.getn(o.targets) .. ' vehicles left, ' .. o.need .. ' needed'
foundry_Note('deliver: ' .. o.name .. ' lost: ' .. why)
foundry_ObjLost(o, why)
end
end
function foundry_EscortCheck(o)
local iAlive = table.getn(o.targets) - o.dead
-- 0.425: "need": done once that many have arrived (else every survivor)
local iWant = iAlive
if o.need and o.need < iWant then iWant = o.need end
if o.arrived >= iWant and iWant > 0 then
foundry_Done(o)
else
local sMsg, iIdx = foundry_Kind(o)
util_ObjMsgPrint{{ sMsg = o.text, sType = sMsg .. 'UPD_POS', vIdx = iIdx,
                  tCounter = {{ vCurr = o.arrived, vLim = iWant }}, sObjective = o.name }}
end
end

-- The next main objective, with any marked "together" after it: they run at
-- once, and the one after waits until they're all done.
function foundry_NextObjective()
iFoundryStep = iFoundryStep + 1
local o = tFoundryObjectives[iFoundryStep]
if not o then
foundry_Finish()
return
end
local tGroup = {{ o }}
while tFoundryObjectives[iFoundryStep + 1] and tFoundryObjectives[iFoundryStep + 1].together do
iFoundryStep = iFoundryStep + 1
table.insert(tGroup, tFoundryObjectives[iFoundryStep])
end
iFoundryGroupLeft = table.getn(tGroup)
local bEither = false
for i, g in ipairs(tGroup) do if g.either then bEither = true end end
if bEither then for i, g in ipairs(tGroup) do g.peers = tGroup end end
for i, g in ipairs(tGroup) do if not g.done then foundry_Start(g) end end
end

-- Main objectives are primary (vIdx 1); bonus ones secondary (vIdx 2), as retail's.
function foundry_Kind(o)
if o.bonus then return 'BON_OBJ_', 2, 'OBJECTIVE_TYPE_SECONDARY', 'TARGET_TYPE_OBJECTIVE_SECONDARY' end
return 'PRI_OBJ_', 1, 'OBJECTIVE_TYPE_PRIMARY', 'TARGET_TYPE_OBJECTIVE_PRIMARY'
end

function foundry_Start(o)
o.text = Utility_GetStringById(o.key)
o.down = 0
tFoundryActive[o.name] = o
if o.skip then foundry_Note(o.name .. ' skipped') foundry_Done(o) return end
foundry_Note((o.bonus and 'bonus ' or '') .. o.name .. ' (' .. o.kind .. ') starts')
foundry_DamageAt(o.name, 'starts')
-- its targets arrive with a later layer (a "waves" entry, loaded at this
-- very moment, perhaps): wired up once they're there (foundry_WavesUp)
local sWave = o.targets and foundry_WaitsFor(o.targets)
if sWave then
o.waitFor = sWave
foundry_Note(o.name .. ' waits for ' .. sWave)
else
foundry_Arm(o)
end
foundry_Reveal('starts', o.name)
foundry_Waves('starts', o.name)
foundry_FailsFrom('starts', o.name)
foundry_Radio('starts', o.name)
foundry_Musics('starts', o.name)
foundry_Weathers('starts', o.name)
foundry_Orders('starts', o.name)
foundry_Actions('starts', o.name)
end
-- A later layer not yet up that one of these arrives with, or nil.
function foundry_WaitsFor(targets)
for j, a in ipairs(targets) do
local sLayer = tFoundryWaveOf[a]
if sLayer and not tFoundryWaveUp[sLayer] then return sLayer end
end
return nil
end
-- An objective's own set-up: its markers, events and message; the first
-- main one's lets the bonuses held for it start (0.533).
function foundry_Arm(o)
foundry_ArmNow(o)
if tFoundryHeld and not o.bonus then foundry_HeldBonus('primary ' .. o.name .. ' (' .. tostring(o.text) .. ')') end
end
function foundry_HeldBonusLate()
if tFoundryHeld then foundry_HeldBonus('no primary shown in 10 s') end
end
function foundry_HeldBonus(sFirst)
local held = tFoundryHeld
tFoundryHeld = nil
if bFoundryOver then return end
local names = ''
for i, o in ipairs(held) do names = names .. (i > 1 and ', ' or '') .. o.name .. ' (' .. tostring(Utility_GetStringById(o.key)) .. ')' end
foundry_Note('objective shown: ' .. sFirst .. ', then bonus ' .. names)
for i, o in ipairs(held) do
if not tFoundryActive[o.name] and not o.done then foundry_Start(o) end
end
end
function foundry_ArmNow(o)
o.waitFor = nil
local sMsg, iIdx, sObjType, sTargetType = foundry_Kind(o)
if o.kind == 'unless' then
-- 0.504: listed, nothing marked; done as the contract completes unless lost first (foundry_Finish)
foundry_Note(o.name .. ': kept unless lost (no target, no marker)')
util_ObjMsgPrint{{ sMsg = o.text, sType = sMsg .. 'ADD', vIdx = iIdx, sObjective = o.name }}
elseif o.kind == 'fast' then
-- done if the contract completes before its clock runs out (foundry_Finish)
o.since = Mission_GetTime()
util_ObjMsgPrint{{ sMsg = o.text, sType = sMsg .. 'ADD', vIdx = iIdx, sObjective = o.name }}
tFoundryFast = o
o.hud = HUD_AddTrayDisplay{{ {{ DisplayClock = true, nObjStyle = HUD.STYLE.NORMAL, nStart = o.seconds, nLimit = 0,
                                fCallback = foundry_TooSlow }} }}
elseif o.kind == 'verify' then
-- kill and photograph the body, or capture alive (retail's verify: the Deck of 52)
for j, a in ipairs(o.targets) do
tFoundryVerify[a] = o
mission_ObjectiveVerify{{ callbackFunc = foundry_Verified, objectiveName = o.name .. 'v' .. j, objectiveDesc = o.text,
                         actorName = a, objectiveType = sObjType, targetType = sTargetType, blipType = o.blip }}
end
util_ObjMsgPrint{{ sMsg = o.text, sType = sMsg .. 'ADD', vIdx = iIdx,
                  tCounter = {{ vCurr = 0, vLim = table.getn(o.targets) }}, sObjective = o.name }}
elseif o.kind == 'use' then
-- walk up and use it (retail's action verb); destroying it fails it, so unless
-- the objective is "breakable" the targets can't be destroyed
if o.tough then for j, a in ipairs(o.targets) do if Utility_DoesActorExist(a) then Actor_SetInvincible(a, true) end end end
mission_ObjectiveAction{{ callbackFunc = foundry_TargetDown, killCallbackFunc = foundry_TargetKilled,
                         objectiveName = o.name, objectiveDesc = o.text, actorName = o.targets,
                         actionCaption = o.act, objectiveType = sObjType, targetType = sTargetType }}
util_ObjMsgPrint{{ sMsg = o.text, sType = sMsg .. 'ADD', vIdx = iIdx,
                  tCounter = {{ vCurr = 0, vLim = table.getn(o.targets) }}, sObjective = o.name }}
elseif o.kind == 'subdue' and o.extract then
-- capture alive and fly them out (retail's extract verb, as nw_allies6); killing them fails it
mission_ObjectiveExtract{{ callbackFunc = foundry_TargetDown, killCallbackFunc = foundry_TargetKilled,
                          objectiveName = o.name, objectiveDesc = o.text, actorName = o.targets,
                          objectiveType = sObjType, targetType = sTargetType, blipType = 'human' }}
util_ObjMsgPrint{{ sMsg = o.text, sType = sMsg .. 'ADD', vIdx = iIdx,
                  tCounter = {{ vCurr = 0, vLim = table.getn(o.targets) }}, sObjective = o.name }}
if o.dzone then foundry_DeliverArm(o) end
elseif o.kind == 'subdue' then
-- capture alive (retail's subdue verb); killing them fails it. With "deliver"
-- subduing isn't enough: the captive must be brought into the zone
local fDown = foundry_TargetDown
if o.dzone then fDown = foundry_CaptiveTaken end
mission_ObjectiveSubdue{{ callbackFunc = fDown, killCallbackFunc = foundry_TargetKilled,
                         objectiveName = o.name, objectiveDesc = o.text, actorName = o.targets,
                         objectiveType = sObjType, targetType = sTargetType }}
util_ObjMsgPrint{{ sMsg = o.text, sType = sMsg .. 'ADD', vIdx = iIdx,
                  tCounter = {{ vCurr = 0, vLim = table.getn(o.targets) }}, sObjective = o.name }}
if o.dzone then foundry_DeliverArm(o) end
elseif o.kind == 'hold' then
util_ObjMsgPrint{{ sMsg = o.text, sType = sMsg .. 'ADD', vIdx = iIdx, sObjective = o.name }}
if o.x then
Objective_SetShortDescription(o.name, o.text)
Objective_SetType(o.name, sObjType)
Objective_SetTargetVector(o.name, o.zone, o.text, sTargetType, 'location', o.x, o.y, o.z, true, true, false)
end
if not o.with then Event_ActorInBoundary('foundry_HoldIn', 'b', 'player0', o.zone, true)
elseif not bFoundryHoldTick then bFoundryHoldTick = true Event_RelativeTimer('foundry_HoldTick', 'b', 1.0) end
elseif o.kind == 'board' then
-- 0.394: done when they're aboard a vehicle; one killed first fails it.
-- 0.425: all at once (Ai_IsPassenger looked at twice a second): one getting
-- out again comes off the count (Event_AiIsPassenger counted each once)
for j, a in ipairs(o.targets) do
tFoundryWatch[Utility_GetActorAsInt(a)] = o
Event_ActorHitPointsLessThan('foundry_Died', 'b', a, 1)
end
util_ObjMsgPrint{{ sMsg = o.text, sType = sMsg .. 'ADD', vIdx = iIdx,
                  tCounter = {{ vCurr = 0, vLim = table.getn(o.targets) }}, sObjective = o.name }}
o.watching = true
if not bFoundryBoardTick then bFoundryBoardTick = true Event_RelativeTimer('foundry_BoardTick', 'b', 0.5) end
elseif o.kind == 'deliver' and o.targets then
-- 0.538: several vehicles, each marked; "need" of them into the zone
o.arrived, o.lostn, o.inZone = 0, 0, {{}}
util_ObjMsgPrint{{ sMsg = o.text, sType = sMsg .. 'ADD', vIdx = iIdx, sObjective = o.name }}
for j, a in ipairs(o.targets) do
tFoundryWatch[Utility_GetActorAsInt(a)] = o
if Utility_DoesActorExist(a) and Actor_IsAlive(a) then
foundry_Mark(o.name .. 'v' .. j, a, o.text, sObjType, sTargetType, foundry_Caption(o, o.text))
else
o.lostn = o.lostn + 1
foundry_Note('deliver: ' .. a .. ' WARNING: not in the world (or destroyed) as the objective starts')
end
Event_ActorInBoundary('foundry_Delivered', 'b', a, o.zone, true)
Event_ActorHitPointsLessThan('foundry_Died', 'b', a, 1)
end
if o.x then
Objective_SetShortDescription(o.name, o.text)
Objective_SetType(o.name, sObjType)
Objective_SetTargetVector(o.name, o.zone, o.text, sTargetType, 'location', o.x, o.y, o.z, true, true, false)
end
foundry_Note('deliver: ' .. (table.getn(o.targets) - o.lostn) .. ' of ' .. table.getn(o.targets) .. ' vehicles marked, ' .. o.need .. ' to reach ' .. o.zone)
foundry_DeliverCheck(o)
elseif o.kind == 'deliver' then
tFoundryWatch[Utility_GetActorAsInt(o.vehicle)] = o
util_ObjMsgPrint{{ sMsg = o.text, sType = sMsg .. 'ADD', vIdx = iIdx, sObjective = o.name }}
Objective_SetShortDescription(o.name, o.text)
Objective_SetType(o.name, sObjType)
Objective_SetTargetActor(o.name, o.vehicle, foundry_Caption(o, o.text), sTargetType, 'blip', true, true, true)
if o.x then
Objective_SetTargetVector(o.name, o.zone, o.text, sTargetType, 'location', o.x, o.y, o.z, true, true, false)
end
Event_ActorInBoundary('foundry_Delivered', 'b', o.vehicle, o.zone, true)
Event_ActorHitPointsLessThan('foundry_Died', 'b', o.vehicle, 1)
-- 0.550: destroyed before this objective started (during the one before:
-- its watch was that one's, done, so nothing failed): lost now, as its
-- destruction would have (Gaza's sw_sk20: the van killed while he filmed)
if not Utility_DoesActorExist(o.vehicle) or not Actor_IsAlive(o.vehicle) then
foundry_Note(o.name .. ': ' .. o.vehicle .. ' was destroyed before it started: lost')
foundry_ObjLost(o, o.vehicle .. ' destroyed before it started')
end
elseif o.kind == 'escort' then
o.arrived, o.dead, o.inZone = 0, 0, {{}}
for j, a in ipairs(o.targets) do
tFoundryWatch[Utility_GetActorAsInt(a)] = o
-- 0.425: their earlier orders (board, exit) cleared first, as the "follow"
-- order does (0.396): a low-priority default waited behind them
if Utility_DoesActorExist(a) then
foundry_CrouchOff(a, 'escort ' .. o.name)
tFoundryCmdOf[a] = 'escort (Follow player0)'
Ai_CommandClearAll(a)
Ai_CommandDefault(a, 'Follow', 'player0', 'medPri')
-- 0.534: they keep up (no "catch_up" given)
if o.pace then foundry_PaceAdd(a, 'player0', o.pace, o.name, o, j) end
-- 0.506: where they start from (freed), for the escort log's "went back"
local hx, hy, hz = Actor_GetPosition(a)
if not o.home then o.home = {{}} end
if hx then o.home[Utility_GetActorAsInt(a)] = {{ x = hx, z = hz }} end
end
Event_ActorInBoundary('foundry_EscortIn', 'b', a, o.zone, true)
Event_ActorHitPointsLessThan('foundry_Died', 'b', a, 1)
end
util_ObjMsgPrint{{ sMsg = o.text, sType = sMsg .. 'ADD', vIdx = iIdx,
                  tCounter = {{ vCurr = 0, vLim = o.need or table.getn(o.targets) }}, sObjective = o.name }}
-- 0.425: also looked at each second (one already inside, or in a vehicle, counts)
o.watching = true
if not bFoundryEscortTick then bFoundryEscortTick = true Event_RelativeTimer('foundry_EscortTick', 'b', 1.0) end
if o.x then
Objective_SetShortDescription(o.name, o.text)
Objective_SetType(o.name, sObjType)
Objective_SetTargetVector(o.name, o.zone, o.text, sTargetType, 'location', o.x, o.y, o.z, true, true, false)
end
elseif o.kind == 'defend' then
-- keep them alive while a clock counts down (each marked); done when it runs out
o.dead = 0
for j, a in ipairs(o.targets) do
tFoundryWatch[Utility_GetActorAsInt(a)] = o
Event_ActorHitPointsLessThan('foundry_Died', 'b', a, 1)
foundry_Mark(o.name .. 'd' .. j, a, o.text, sObjType, sTargetType, foundry_Caption(o, o.text))
end
util_ObjMsgPrint{{ sMsg = o.text, sType = sMsg .. 'ADD', vIdx = iIdx, sObjective = o.name }}
if o.foot then
-- 0.428 "on_foot": the clock runs only while every living one is on foot
-- (it starts paused; foundry_FootTick runs and stops it)
o.left, o.paused, o.watching = o.seconds, true, true
if not bFoundryFootTick then bFoundryFootTick = true Event_RelativeTimer('foundry_FootTick', 'b', 0.5) end
else
o.hud = HUD_AddTrayDisplay{{ {{ DisplayClock = true, nObjStyle = HUD.STYLE.NORMAL, nStart = o.seconds, nLimit = 0,
                                fCallback = foundry_DefendDone }} }}
end
if o.bar then
-- 0.438: their health as retail's bar, looked at each second (foundry_BarTick)
o.full = {{}}
for j, a in ipairs(o.targets) do o.full[j] = Actor_GetHitPoints(a) end
o.barOn = true
foundry_BarTick()
end
elseif o.kind == 'morale' then
-- 0.431: retail's Kaesong meter (sw_sk1), looked at once a second (foundry_MoraleTick)
util_ObjMsgPrint{{ sMsg = o.text, sType = sMsg .. 'ADD', vIdx = iIdx, sObjective = o.name }}
if o.x then
Objective_SetShortDescription(o.name, o.text)
Objective_SetType(o.name, sObjType)
Objective_SetTargetVector(o.name, o.zone, o.text, sTargetType, 'location', o.x, o.y, o.z, true, true, false)
end
o.value = o.start or fFoundryMorale or 100
o.since = Mission_GetTime()
o.last = o.since
o.seen, o.gone, o.breached = {{}}, {{}}, {{}}
o.watching = true
foundry_MoraleShow(o)
if not bFoundryMoraleTick then bFoundryMoraleTick = true Event_RelativeTimer('foundry_MoraleTick', 'b', 1.0) end
elseif o.kind == 'identify' then
-- 0.438: look at each of them (Event_ActorInFocus), each marked; a counter
o.got, o.seen = 0, {{}}
for j, a in ipairs(o.targets) do
if Utility_DoesActorExist(a) then
tFoundryLookAt[Utility_GetActorAsInt(a)] = o
foundry_Mark(o.name .. 'i' .. j, a, o.text, sObjType, sTargetType, foundry_Caption(o, o.text))
Event_ActorInFocus('foundry_LookedAt', 'b', a)
end
end
util_ObjMsgPrint{{ sMsg = o.text, sType = sMsg .. 'ADD', vIdx = iIdx,
                  tCounter = {{ vCurr = 0, vLim = table.getn(o.targets) }}, sObjective = o.name }}
-- 0.461: one killed or gone before the player looked at them counts (as a
-- destroy's seen-and-gone, 0.452): the contract stalled when the launchers
-- were blown up first (Gaza's Air Superiority); looked at each second
table.insert(tFoundryIdentify, o)
if not bFoundryIdentifyTick then bFoundryIdentifyTick = true Event_RelativeTimer('foundry_IdentifyTick', 'b', 1.0) end
elseif o.kind == 'sell' then
-- 0.438: sell so many of a kind of vehicle at a shop (Event_OdfSold)
o.got = 0
util_ObjMsgPrint{{ sMsg = o.text, sType = sMsg .. 'ADD', vIdx = iIdx,
                  tCounter = {{ vCurr = 0, vLim = o.need }}, sObjective = o.name }}
Event_OdfSold(o.scb, 'b', o.odf)
elseif o.kind == 'kill' then
-- so many of some kinds (models) killed, however they die (counted as retail's destroy challenges do)
o.got, o.events = 0, {{}}
util_ObjMsgPrint{{ sMsg = o.text, sType = sMsg .. 'ADD', vIdx = iIdx,
                  tCounter = {{ vCurr = 0, vLim = o.need }}, sObjective = o.name }}
for j, k in ipairs(o.kinds) do
table.insert(o.events, Event_OdfHitPointsLessThan('foundry_KindDown', 'b', k, 1, true))
end
elseif o.kind == 'collect' then
-- pick them up (each marked); done when enough are gone, looked at once a second
o.got, o.gone = 0, {{}}
for j, a in ipairs(o.targets) do foundry_Mark(o.name .. 'c' .. j, a, o.text, sObjType, sTargetType, foundry_Caption(o, o.text)) end
util_ObjMsgPrint{{ sMsg = o.text, sType = sMsg .. 'ADD', vIdx = iIdx,
                  tCounter = {{ vCurr = 0, vLim = o.need or table.getn(o.targets) }}, sObjective = o.name }}
foundry_CollectTick()
elseif o.kind == 'destroy' then
o.objType, o.targetType = sObjType, sTargetType
-- 0.445: the line first: targets already dead count as it arms
util_ObjMsgPrint{{ sMsg = o.text, sType = sMsg .. 'ADD', vIdx = iIdx,
                  tCounter = {{ vCurr = 0, vLim = foundry_Need(o) }}, sObjective = o.name }}
foundry_DestroyArm(o)
foundry_DestroyWatch()
else
util_ObjMsgPrint{{ sMsg = o.text, sType = sMsg .. 'ADD', vIdx = iIdx, sObjective = o.name }}
if o.x then   -- a marker on the zone, as retail location objectives do (sw_sk2)
Objective_SetShortDescription(o.name, o.text)
Objective_SetType(o.name, sObjType)
Objective_SetTargetVector(o.name, o.zone, o.text, sTargetType, 'location',
                          o.x, o.y, o.z, true, true, false)   -- GPS and map; not in the world (as sw_sk2)
end
Event_ActorInBoundary('foundry_Arrived', 'b', 'player0', o.zone, true)
end
end

-- A marker on one thing an objective is about (GPS, map and in the world).
-- 0.427: sCap is the text drawn over it ('' none: the default, as retail's
-- verbs pass no caption; an objective's "label": true puts its text there)
function foundry_Mark(sName, aActor, sText, sObjType, sTargetType, sCap)
Objective_SetShortDescription(sName, sText)
Objective_SetType(sName, sObjType)
Objective_SetTargetActor(sName, aActor, sCap or '', sTargetType, 'blip', true, true, true)
end
function foundry_Caption(o, s)
if o.label then return s end
return ''
end

-- Morale (0.431), as retail's sw_sk1 MoraleUpdate: each second it drains;
-- a foe seen alive and then gone raises it, a friend lowers it, a foe inside
-- "zone" lowers it once, and the player outside "stay" for over 5 s (once
-- they've been in it) lowers it each second. Shown as retail's bar
-- (its own tray display, 0.536: foundry_TrayText); empty fails.
function foundry_MoraleShow(o)
foundry_TrayText(o.name, Utility_StringFormat(Utility_GetStringById(o.meter), o.value), 'meter ' .. o.name .. ' ' .. foundry_Tenths(o.value))
end
function foundry_MoraleAdd(o, fBy, sWhy)
o.value = o.value + fBy
if o.value < 0 then o.value = 0 elseif o.value > 100 then o.value = 100 end
foundry_Note(o.name .. ': ' .. sWhy .. ', morale ' .. o.value)
end
function foundry_MoraleCount(o, tList, fEach, bFoe)
local iLeft = 0
for j, a in ipairs(tList) do
if Utility_DoesActorExist(a) and Actor_IsAlive(a) then
o.seen[a] = true
if bFoe and o.zone and o.breach > 0 and not o.breached[a] and foundry_InZone(a, o.zone) then
o.breached[a] = true
foundry_MoraleAdd(o, -o.breach, foundry_Name(a) .. ' got into ' .. o.zone)
end
elseif o.seen[a] and not o.gone[a] then
o.gone[a] = true
if fEach ~= 0 then foundry_MoraleAdd(o, fEach, foundry_Name(a) .. ' down') end
end
if not o.gone[a] then iLeft = iLeft + 1 end
end
return iLeft
end
function foundry_MoraleTick()
bFoundryMoraleTick = false
if bFoundryOver then return end
for sName, o in pairs(tFoundryActive) do
if o.kind == 'morale' and o.watching and not o.done then
bFoundryMoraleTick = true
foundry_MoraleStep(o)
end
end
if bFoundryMoraleTick and not bFoundryOver then Event_RelativeTimer('foundry_MoraleTick', 'b', 1.0) end
end
function foundry_MoraleStep(o)
local now = Mission_GetTime()
local dt = now - o.last
o.last = now
local iFoes = foundry_MoraleCount(o, o.foes, o.gain, true)
foundry_MoraleCount(o, o.friends, -o.loss, false)
if o.stay and o.abandon > 0 then
if foundry_InZone('player0', o.stay) then
o.wasIn = true
if o.outSince then o.outSince = nil foundry_Note(o.name .. ': the player is back') end
elseif not o.wasIn then
-- (not there yet: getting there costs nothing)
elseif not o.outSince then
o.outSince = now
foundry_Note(o.name .. ': the player left ' .. o.stay)
util_ObjMsgPrint{{ sMsg = Utility_GetStringById(o.leavetext), sType = 'GENERAL' }}
elseif now - o.outSince > 5 then
o.value = o.value - o.abandon * dt
end
end
o.value = o.value - o.drain * dt
if o.value < 0 then o.value = 0 elseif o.value > 100 then o.value = 100 end
fFoundryMorale = o.value
foundry_MoraleShow(o)
if o.value <= 0 then
foundry_Note(o.name .. ': morale gone')
foundry_MoraleEnd(o)
foundry_ObjLost(o, 'morale gone')
elseif o.seconds and now - o.since >= o.seconds then
foundry_Note(o.name .. ': held out')
foundry_MoraleEnd(o)
foundry_Done(o)
elseif o.foesdead and iFoes == 0 and table.getn(o.foes) >= (o.expect or 0) then
foundry_Note(o.name .. ': every foe down')
foundry_MoraleEnd(o)
foundry_Done(o)
end
end
function foundry_MoraleEnd(o)
o.watching = false
foundry_TrayOff(o.name)
end

-- Defend: they live until the clock runs out (at least "keep" of them).
function foundry_DefendDone(hDisplay, eState)
if eState ~= HUD.STATE.LIMIT or bFoundryOver then return end
if foundry_ClockLater(foundry_DefendDone, hDisplay) then return end
for sName, o in pairs(tFoundryActive) do          -- several can run at once: the clock says which
if o.kind == 'defend' and not o.done and o.hud == hDisplay then
if o.post and not o.back then
-- 0.475: back to the vehicle; "back_in" waits for them to be seated
if o.hud then HUD_RemoveTrayDisplay(o.hud) o.hud = nil end
if foundry_PostBack(o) then return end
end
foundry_DefendEnd(o)
foundry_Done(o)
return
end
end
end
-- Defend "on_foot" (0.428): any living one aboard a vehicle stops the clock
-- (what's left is kept) and says so; all on foot again starts it from there.
function foundry_FootTick()
bFoundryFootTick = false
local waiting = false
for sName, o in pairs(tFoundryActive) do
if o.kind == 'defend' and o.foot and o.watching and not o.done then
waiting = true
local aboard = false
for j, a in ipairs(o.targets) do
if Utility_DoesActorExist(a) and Actor_IsAlive(a) and Ai_IsPassenger(a) then aboard = true end
end
-- 0.475 "post": the clock runs only while they're at the post, filming
local away = aboard
if o.post then away = foundry_PostTick(o, aboard) end
if aboard and not o.said then
o.said = true
foundry_Note(o.name .. ': one of them is in a vehicle, clock stopped')
util_ObjMsgPrint{{ sMsg = Utility_GetStringById(o.foottext), sType = 'GENERAL' }}
end
if away and not o.paused then
o.paused = true
o.left = o.left - (Mission_GetTime() - o.since)
if o.left < 1 then o.left = 1 end
if o.hud then HUD_RemoveTrayDisplay(o.hud) o.hud = nil end
elseif not away and o.paused then
o.paused, o.said = false, false
o.since = Mission_GetTime()
foundry_Note(o.name .. (o.post and ': at the post, filming, clock running' or ': all on foot, clock running'))
o.hud = HUD_AddTrayDisplay{{ {{ DisplayClock = true, nObjStyle = HUD.STYLE.NORMAL, nStart = o.left, nLimit = 0,
                                fCallback = foundry_DefendDone }} }}
end
end
end
if waiting and not bFoundryOver then bFoundryFootTick = true Event_RelativeTimer('foundry_FootTick', 'b', 0.5) end
end
-- 0.475: a defend "post": out of the vehicle, each runs to the post (PathMove
-- on o.ppath), holds there (Wait) facing what they film with the filming
-- clip; one knocked or led off is sent back. True while any isn't there.
-- 0.480: where target j films: the post, or where they stalled
function foundry_PostSpot(o, j)
return (o.spot and o.spot[j]) or o.post
end
function foundry_PostD2(a, p)
local x, y, z = Actor_GetPosition(a)
if not x then return nil end
return (x - p[1]) * (x - p[1]) + (z - p[3]) * (z - p[3])
end
function foundry_PostAt(a, o, j)
local d2 = foundry_PostD2(a, foundry_PostSpot(o, j))
-- 0.497: one left to their own AI may step about while filming (12 m);
-- 0.507: an anchored one is put back on the post beyond 4 m
local r2 = (not o.hold and not o.anchor and o.at and o.at[j] == 'film') and 144 or 16
return d2 ~= nil and d2 < r2
end
function foundry_PostM(d2)
if d2 then return foundry_Tenths(foundry_Root(d2)) end
return '?'
end
-- 0.481: the vehicle near the post or where it was parked when they got out
-- (within 30 m), and how far it has gone from that parking spot (squared)
-- 0.550: the player's vehicle (a handle), or the last one the player sat
-- in while on foot; nil if none yet
function foundry_PlayerVeh()
local I = Utility_GetActorAsInt
local v = Utility_GetActorsVehicle and Utility_GetActorsVehicle('player0')
if v and I(v) ~= I(Utility_GetActor('player0')) then
if I(v) ~= iFoundryLastPV then iFoundryLastPV = I(v) end
uFoundryLastPV = v
return v, true
end
return uFoundryLastPV, false
end
-- 0.550: a "board" order with "vehicle": "player": they board whatever the
-- player drives while the player is in it, and again when the player changes
-- vehicle (Gaza's sw_sk20: the press van destroyed, the reporter taken along
-- in another). Until another order for them, or a filming post holds them.
tFoundryRide = {{}}
function foundry_RideAdd(a, o)
tFoundryRide[a] = {{ seat = o.seat, expect = o.vexpect }}
foundry_Note('board: ' .. a .. ' rides with the player (boards whatever the player drives)')
if not bFoundryRideTick then bFoundryRideTick = true Event_RelativeTimer('foundry_RideTick', 'b', 1.0) end
end
-- 0.570: a crouched hold (Gaza's sw_allies21 hostages): retail nw_allies3's
-- inspectors, Ai_CommandDefault Wait 10 min 'crouched' medPri, set again each
-- time they wake (Event_ActorIsDormant, rescue_InspectorCower); a later order
-- or an escort ends it
tFoundryCrouch = tFoundryCrouch or {{}}
tFoundryCmdOf = tFoundryCmdOf or {{}}
function foundry_Crouch(a)
tFoundryCrouch[a] = true
Ai_CommandClearAll(a)
Ai_CommandDefault(a, 'Wait', 600, 'crouched', 'medPri')
foundry_Note('hold: ' .. a .. ' crouched (Wait default)')
Event_ActorIsDormant('foundry_CrouchWake', 'b', a, not Actor_IsDormant(a))
end
function foundry_CrouchWake(actor)
local I = Utility_GetActorAsInt
for a, on in pairs(tFoundryCrouch) do
if on and I(a) == I(actor) and not foundry_GuardIsHot(a) and Utility_DoesActorExist(a) and Actor_IsAlive(a) then
local dormant = Actor_IsDormant(a)
if not dormant then
Ai_CommandDefault(a, 'Wait', 600, 'crouched', 'medPri')
local n = (tFoundryCrouch.woke or 0) + 1
tFoundryCrouch.woke = n
if n <= 20 then foundry_Note('hold: ' .. a .. ' awake, crouched again (Wait default)') end
end
Event_ActorIsDormant('foundry_CrouchWake', 'b', a, not dormant)
end
end
end
function foundry_DamageAt(name, kind)
local d = tFoundryDmg
if d and d.after == name and d.kind == kind and d.hp then foundry_DamageState(name .. ' ' .. kind) end
end
function foundry_CrouchOff(a, why)
if a ~= 'woke' and tFoundryCrouch[a] then
tFoundryCrouch[a] = nil
if Utility_DoesActorExist(a) then Ai_CommandDefault(a, 'Wait', 'loPri') end
foundry_Note('hold: ' .. a .. ' no longer crouched (' .. why .. ')')
end
end
function foundry_RideOff(a, act)
if tFoundryRide[a] and act ~= 'board' then
tFoundryRide[a] = nil
foundry_Note('board: ' .. a .. ' no longer rides with the player (order ' .. act .. ')')
end
end
function foundry_RideName(r, pv)
local I = Utility_GetActorAsInt
if r.expect and Utility_DoesActorExist(r.expect) and I(Utility_GetActor(r.expect)) == pv then return r.expect .. " (the player's)" end
return 'vehicle ' .. pv .. " (the player's" .. (r.expect and (', not ' .. r.expect) or '') .. ')'
end
-- 0.568: proof per reading (Gaza's sw_sk22): while a hold objective is
-- current, the player on foot and in its zone (its clock running), where
-- each rider with the player is, once per objective after 5 s of that
-- (time to catch up), and again,
-- FLAGGED, when he's over 6 m off or out of the zone (and when he's back);
-- in the zone by Event_ActorInBoundary on him, re-armed each way
function foundry_RideAtHold(a, r, now)
local ho
for n, w in pairs(tFoundryActive) do if w.kind == 'hold' and not w.done then ho = w end end
if not ho then return end
if r.zw ~= ho.zone then
r.zw, r.zin = ho.zone, false
Event_ActorInBoundary('foundry_RideZoneIn', 'b', a, ho.zone, true)
end
if not ho.holding then r.hat = nil return end
r.hat = r.hat or now
if now - r.hat < 5 or now - (r.footat or now) < 5 then return end
local d = foundry_Apart(a, 'player0')
local bad = (d and d > 6) or not r.zin
r.hl = r.hl or {{}}
local prev = r.hl[ho.name]
if prev == (bad and 'bad' or 'ok') then return end
r.hn = (r.hn or 0) + 1
if r.hn > 20 then return end
r.hl[ho.name] = bad and 'bad' or 'ok'
foundry_Note('board: ' .. a .. ' with the player at ' .. ho.name .. ' (' .. tostring(ho.zone) .. '): '
             .. (d and (foundry_Tenths(d) .. ' m') or 'distance unknown') .. ', '
             .. (r.zin and 'in the zone' or 'out of the zone')
             .. (bad and (' -- FLAGGED (' .. ((d and d > 6) and 'over 6 m' or '')
                          .. ((d and d > 6 and not r.zin) and ', ' or '')
                          .. ((not r.zin) and 'out of the zone' or '') .. ')')
                 or (prev == 'bad' and ' (back)' or '')))
end
function foundry_RideZoneIn(actor, zone) foundry_RideZoneSet(actor, zone, true) end
function foundry_RideZoneOut(actor, zone) foundry_RideZoneSet(actor, zone, false) end
function foundry_RideZoneSet(actor, zone, inside)
local I = Utility_GetActorAsInt
for a, r in pairs(tFoundryRide) do
if r.zw == zone and I(a) == I(actor) then
r.zin = inside
Event_ActorInBoundary(inside and 'foundry_RideZoneOut' or 'foundry_RideZoneIn', 'b', a, zone, not inside)
end
end
end
function foundry_RideTick()
bFoundryRideTick = false
if bFoundryOver then return end
local I = Utility_GetActorAsInt
local pvh, inside = foundry_PlayerVeh()
local pv = inside and I(pvh)
-- held by a filming post (out to film, until it sends them back)
local busy = {{}}
for n, w in pairs(tFoundryActive) do
if w.post and not w.done and not w.back then for j, t in ipairs(w.targets) do busy[t] = w.name end end
end
local any, now = false, Mission_GetTime()
for a, r in pairs(tFoundryRide) do
if Utility_DoesActorExist(a) and Actor_IsAlive(a) then
any = true
if busy[a] and r.held ~= busy[a] then
r.held = busy[a]
foundry_Note('board: ' .. a .. ' not boarded while filming (' .. busy[a] .. ')')
elseif not busy[a] then r.held = nil end
if pv and not busy[a] then
local av = Utility_GetActorsVehicle(a)
local avi = av and I(av)
if Ai_IsPassenger(a) and avi == pv then
if r.said ~= pv then r.said = pv foundry_Note('board: ' .. a .. ' aboard ' .. foundry_RideName(r, pv)) end
elseif Ai_IsPassenger(a) then
-- in another vehicle (the one left behind): out first, then into the player's
if r.out ~= avi then
r.out, r.veh = avi, nil
Ai_CommandClearAll(a)
Ai_CommandQueue(a, 'Exit', 'hiPri')
foundry_Note('board: ' .. a .. ' gets out of vehicle ' .. tostring(avi) .. ' for the vehicle the player is in')
end
elseif r.veh ~= pv or now - (r.at or 0) > 10 then
r.veh, r.at, r.out = pv, now, nil
Ai_CommandClearAll(a)
local h = Ai_CommandQueue(a, 'Operate', pvh, r.seat, 'hiPri')
foundry_Note('board: ' .. a .. ' boards ' .. foundry_RideName(r, pv) .. (h and '' or ': Operate REFUSED'))
end
end
-- 0.565: the player on foot and the rider out: kept by the player (a
-- Follow default), not left to his own AI (Gaza's sw_sk22 reporter ran off
-- to film instead of staying in the reading's zone); past 6 m called back
-- (MoveToActor, 3 m), at most every 5 s. Boarding is as before once the
-- player drives again.
if not pv and not busy[a] and not Ai_IsPassenger(a) then
if not r.foot then
r.foot, r.said, r.footat = true, nil, now
Ai_CommandClearAll(a)
Ai_CommandDefault(a, 'Follow', 'player0', 'medPri')
foundry_Note('board: ' .. a .. ' stays with the player on foot (Follow default)')
end
foundry_RideAtHold(a, r, now)
local d = foundry_Apart(a, 'player0')
if d and d > 6 and now - (r.called or 0) >= 5 then
r.called = now
Ai_CommandClearAll(a)
local h = Ai_Command(a, 'MoveToActor', 'player0', 1.0, 3, 'hiPri')
r.strays = (r.strays or 0) + 1
if r.strays <= 10 then
foundry_Note('board: ' .. a .. ' strayed ' .. foundry_Tenths(d) .. ' m, called back' .. (h == false and ' (REFUSED)' or ''))
end
end
elseif pv then
r.foot, r.footat, r.hat = nil, nil, nil
end
end
end
if any and not bFoundryOver then bFoundryRideTick = true Event_RelativeTimer('foundry_RideTick', 'b', 1.0) end
end
-- a post's vehicle: its "vehicle", or the player's ("player")
function foundry_PostV(o)
if o.veh == 'player' then return (foundry_PlayerVeh()) end
return o.veh
end
function foundry_PostVeh(o)
local v = foundry_PostV(o)
if not v or (o.veh ~= 'player' and not Utility_DoesActorExist(v)) then return nil end
local x, y, z = Actor_GetPosition(v)
if not x then return nil end
local dp = (x - o.post[1]) * (x - o.post[1]) + (z - o.post[3]) * (z - o.post[3])
local dk = 0
if o.vpark then dk = (x - o.vpark[1]) * (x - o.vpark[1]) + (z - o.vpark[3]) * (z - o.vpark[3]) end
return dp < 900 or dk < 900, dk, x, y, z
end
function foundry_PostLeft(o)
local near, dk = foundry_PostVeh(o)
return dk ~= nil and dk > 1600
end
function foundry_PostRun(o, j, a, again)
Ai_CommandClearAll(a)
local h
if o.ppath then h = Ai_CommandQueue(a, 'PathMove', o.ppath, o.pspeed, 'oneway', 'closestnode', 'hiPri')
else h = Ai_CommandQueue(a, 'MoveToActor', o.pmark, o.pspeed, 3, 'hiPri') end
o.orderAt[j] = Mission_GetTime()
foundry_Note(o.name .. ': ' .. a .. ' ' .. foundry_PostM(foundry_PostD2(a, o.post)) .. ' m from the post, '
  .. (again and 'not getting closer, ordered again' or 'running to it') .. ' ('
  .. (o.ppath and ('PathMove ' .. o.ppath) or ('MoveToActor ' .. o.pmark))
  .. (h and '' or ', order refused') .. (o.pmark and not Utility_DoesActorExist(o.pmark) and ', the marker is missing' or '') .. ')')
end
-- 0.541: the camera raised: by the handle of his animation table, in game
-- (as retail plays animations on actors in the world), or a clip by name;
-- logged the first time and whenever the game's answer changes
function foundry_PostFilm(o, a, first)
if not o.clip then return end
-- 0.542: on the 2 s check, ask whether the pose still plays
-- (Actor_IsAnimating): still on, it isn't restarted; stopped, played again;
-- each change logged with how long it's been since it was played
o.filmAnim = o.filmAnim or {{}}
o.filmAt = o.filmAt or {{}}
if not first and Actor_IsAnimating then
local on = Actor_IsAnimating(a) and true or false
local since = o.filmAt[a] and (Mission_GetTime() - o.filmAt[a]) or 0
o.filmHold = o.filmHold or {{}}
if on then
if o.filmAnim[a] ~= on then
o.filmAnim[a] = on
foundry_Note('film: ' .. a .. (o.filmHold[a] and ' holding (no replay): ' .. o.holdclip .. ' looped' or (' still playing ' .. o.clip))
             .. ', ' .. foundry_Tenths(since) .. ' s after it was played (Actor_IsAnimating)')
end
return false
end
o.filmAnim[a] = on
-- 0.554: the raise ended (one-shot): the looped hold, once
if o.holdclip and o.byhandle and not o.filmHold[a] then
o.filmHold[a], o.filmAt[a] = true, Mission_GetTime()
local ok = Actor_PlayHumanAnimation(a, o.holdclip, RS_AFLG_LOOP)
foundry_Note('film: ' .. a .. ' raise ended after ' .. foundry_Tenths(since) .. ' s; holding with '
             .. o.holdclip .. ' looped' .. ((ok == nil or ok) and '' or ' (REFUSED)'))
return false
end
o.holds = (o.holds or 0) + 1
if o.holds <= 10 then
foundry_Note('film: ' .. a .. ' stopped, played again' .. (o.filmHold[a] and ' (the looped hold ended)' or '')
             .. '; ' .. o.clip .. ' ' .. foundry_Tenths(since) .. ' s after it was played (Actor_IsAnimating)')
end
o.filmHold[a] = nil
end
o.filmAt[a] = Mission_GetTime()
local ok, how
if o.byhandle then
how = 'handle ' .. o.clip
-- 0.555: above the AI's own priority (Foundry Console), so its walk and
-- idle entries (40, as the aim's) can't replace the looping aim
if Foundry_PlayHeld then
local why
ok, why = Foundry_PlayHeld(a, o.clip, 45)
how = how .. ' held at priority 45' .. (ok and '' or (' (' .. tostring(why) .. ')'))
if not ok and Actor_PlayHumanAnimationByHandleInGame then ok = Actor_PlayHumanAnimationByHandleInGame(a, o.clip) how = how .. ', played as usual' end
elseif Actor_PlayHumanAnimationByHandleInGame then ok = Actor_PlayHumanAnimationByHandleInGame(a, o.clip)
elseif Actor_PlayHumanAnimationByHandle then ok = Actor_PlayHumanAnimationByHandle(a, o.clip) how = how .. ' (not in game)' end
else
how = 'clip ' .. o.clip
ok = Actor_PlayHumanAnimation(a, o.clip, RS_AFLG_LOOP)
end
local said = ok and 'ok' or 'refused'
o.filmSaid = o.filmSaid or {{}}
if first or o.filmSaid[a] ~= said then
o.filmSaid[a] = said
local t = foundry_PostWatch(o, a)
if ok == nil or ok then
foundry_Note('film: ' .. a .. ' playing ' .. how .. ' facing ' .. tostring(t or 'the "face" spot')
             .. (ok == nil and ' (the game gave no answer)' or ''))
else
foundry_Note('film: ' .. a .. ': ' .. how .. ' refused (not in his animation table?) facing ' .. tostring(t))
end
end
return true
end
-- 0.562: held filming. Three fixes (0.554 replay, 0.555 held play, yaw
-- corrections) left Gaza's reporter cycling his camera about each second:
-- our own per-tick calls (the attention refresh, the replay check, the yaw
-- correction, the Wait order) and his AI restarting his idle. Now, once at
-- the post: cinematic control on (Actor_EnableCinematicControl, as retail's
-- briefing does to the boss and starter: the AI stops driving him), the yaw
-- set, the pose played once (the "film_hold" clip looped by name, as retail
-- plays clips on cinematic actors; else the handle, held at 45). Then
-- nothing reaches him but reads until foundry_PostRelease.
tFoundryFilmHeld = {{}}
function foundry_PostHold(o, a, yaw)
tFoundryFilmHeld[a] = {{ at = Mission_GetTime() }}
if Actor_EnableCinematicControl then Actor_EnableCinematicControl(a, TRUE) end
if yaw then Actor_SetYaw(a, yaw) end
local ok, how, why
local clip = o.holdclip or (not o.byhandle and o.clip)
if clip then
ok = Actor_PlayHumanAnimation(a, clip, RS_AFLG_LOOP)
how = clip .. ' looped (by name)'
elseif o.clip and Foundry_PlayHeld then
ok, why = Foundry_PlayHeld(a, o.clip, 45)
how = 'handle ' .. o.clip .. ' held at priority 45' .. (ok and '' or (' (' .. tostring(why) .. ')'))
elseif o.clip and Actor_PlayHumanAnimationByHandleInGame then
ok = Actor_PlayHumanAnimationByHandleInGame(a, o.clip)
how = 'handle ' .. o.clip
else
how = 'no pose'
end
foundry_Note('film: ' .. a .. ' held: cinematic control on' .. (yaw and (', yaw set to ' .. foundry_Deg(yaw)) or ', no yaw')
             .. ', playing ' .. how .. ((ok == nil or ok) and '' or ' (REFUSED)')
             .. ', facing ' .. tostring(foundry_PostWatch(o, a) or 'the "face" spot') .. '; nothing else until filming ends')
end
function foundry_PostHeldCheck(o, a)
local h = tFoundryFilmHeld[a]
if not h or not Actor_IsAnimating then return end
local since = Mission_GetTime() - h.at
local mark = (since >= 10 and 10) or (since >= 2 and 2)
if mark and h.said ~= mark then
h.said = mark
foundry_Note('film: ' .. a .. ' held ' .. foundry_Tenths(since) .. ' s, pose '
             .. (Actor_IsAnimating(a) and 'still playing' or 'NOT playing') .. ' (read only)')
end
end
function foundry_PostRelease(o, a, why)
if tFoundryFilmHeld[a] then
local since = Mission_GetTime() - tFoundryFilmHeld[a].at
tFoundryFilmHeld[a] = nil
foundry_Note('film: ' .. a .. ' released (' .. why .. ') after ' .. foundry_Tenths(since) .. ' s: cinematic control off')
Actor_StopAnimation(a)
if Actor_EnableCinematicControl then Actor_EnableCinematicControl(a, FALSE) end
elseif o.clip then
Actor_StopAnimation(a)
end
end
function foundry_PostReleaseAll(why)
foundry_FollowsOff()
foundry_HornEnd()
for a, h in pairs(tFoundryFilmHeld) do
tFoundryFilmHeld[a] = nil
foundry_Note('film: ' .. a .. ' released (' .. why .. '): cinematic control off')
if Utility_DoesActorExist(a) and Actor_IsAlive(a) then
Actor_StopAnimation(a)
if Actor_EnableCinematicControl then Actor_EnableCinematicControl(a, FALSE) end
end
end
end
-- 0.486: the yaw that faces "watch" from where they film (an actor: where it is now)
function foundry_PostYaw(o, j)
local yaw = o.wyaw
local p = foundry_PostSpot(o, j)
if o.wactor and Utility_DoesActorExist(o.wactor) and math and math.atan2 then
local wx, wy, wz = Actor_GetPosition(o.wactor)
if wx then yaw = 180 - math.deg(math.atan2(wx - p[1], wz - p[3])) end
elseif o.wx and o.spot[j] and math and math.atan2 then
yaw = 180 - math.deg(math.atan2(o.wx - p[1], o.wz - p[3]))
end
return yaw
end
function foundry_PostYawNote(a, yaw)
if not yaw then return ' (no "watch")' end
local cur = Actor_GetYaw and Actor_GetYaw(a)
return ', yaw ' .. foundry_Deg(cur) .. ' (wanted ' .. foundry_Deg(yaw) .. ')'
end
function foundry_Deg(v)
if not v then return '?' end
if math and math.floor then return tostring(math.floor(v + 0.5)) end
return tostring(v)
end
-- 0.496: the camera on what they film, the way retail's press AI points
-- it: the AI's attention turned to the "watch" marker (or actor) each
-- second (Foundry_AiLookAt: 0x65830, as the press AI's stimulus handler
-- does), and what it is on logged
-- 0.507: a line each second while filming: how far from the post (or
-- the spot they film from), the anchor in effect, aiming or not
-- 0.508: the actor to film: of "watch"'s list the first alive, or the nearest alive
function foundry_PostWatch(o, a)
if not o.wactors then return o.wmark or o.wactor end
local best, bd = nil, nil
for i, w in ipairs(o.wactors) do
if Utility_DoesActorExist(w) and Actor_IsAlive(w) then
if o.wpick ~= 'nearest' then return w end
local d = Utility_GetDistanceBetweenActors(a, w)
if d and (not bd or d < bd) then best, bd = w, d end
end
end
-- 0.554: none there (not spawned yet): the "watch" spot, if any
return best or o.wmark
end
function foundry_PostLook(a, o, j)
local t = foundry_PostWatch(o, a)
local where = foundry_PostM(foundry_PostD2(a, foundry_PostSpot(o, j))) .. ' m from '
  .. (o.spot and o.spot[j] and 'where he stalled' or 'the post') .. ', '
  .. (o.anch and o.anch[j] and ('anchored ' .. o.anchor .. ' m (strength ' .. o.astr .. ')')
      or (o.hold and 'held (Wait)' or 'no anchor')) .. ', '
if not t or not Foundry_AiLookAt or not Utility_DoesActorExist(t) then
foundry_Note(o.name .. ': ' .. a .. ' ' .. where .. 'NOT aiming: nothing to aim the camera at'
             .. (t and (' (' .. t .. ' is not there)') or ' (a "watch" spot or actor gives one)')
             .. (Foundry_AiLookAt and '' or ': needs Foundry Console (Foundry_AiLookAt)'))
return
end
local on, kind, h, want, what = Foundry_AiLookAt(a, t)
local d = Utility_GetDistanceBetweenActors and Utility_GetDistanceBetweenActors(a, t)
-- 0.508: what the attention is on when it isn't the target (by name), or
-- why the command did nothing
local on_what = ''
if not on then
if kind then on_what = ', his attention on ' .. tostring(what)
else on_what = ', not done: ' .. tostring(what) end
end
foundry_Note(o.name .. ': ' .. a .. ' ' .. where .. (on and 'aiming at ' or 'NOT aiming at ') .. t .. ' (attention type '
             .. tostring(kind) .. ', handle ' .. tostring(h) .. ', wanted ' .. tostring(want) .. ', distance '
             .. foundry_Tenths(d) .. ' m)' .. on_what)
o.lookOn = on
end
-- 0.507: anchored at the post: put on it (when 1 to 6 m off; not a spot
-- they stalled at), then Ai_Anchor there (the anchor is where they stand)
function foundry_PostAnchor(o, j, a)
if not o.anchor or o.hold then return '' end
o.anch = o.anch or {{}}
local p, put = foundry_PostSpot(o, j), ''
local d2 = foundry_PostD2(a, p)
if not (o.spot and o.spot[j]) and d2 and d2 > 1 and d2 < 36 then
Actor_SetPosition(a, p[1], p[2], p[3])
put = ', put on the post from ' .. foundry_PostM(d2) .. ' m'
end
Ai_Anchor(a, o.anchor, o.astr)
o.anch[j] = true
return put .. ', anchored ' .. o.anchor .. ' m (strength ' .. o.astr .. ')'
end
function foundry_PostUnanchor(o, j, a, why)
if o.anch and o.anch[j] then
o.anch[j] = nil
Ai_Unanchor(a)
foundry_Note(o.name .. ': ' .. a .. ' unanchored (' .. why .. ')')
end
end
function foundry_PostTick(o, aboard)
if o.back then return true end
o.at, o.spot, o.orderAt = o.at or {{}}, o.spot or {{}}, o.orderAt or {{}}
o.runAt, o.best, o.bestAt, o.still = o.runAt or {{}}, o.best or {{}}, o.bestAt or {{}}, o.still or {{}}
local now = Mission_GetTime()
local away = false
for j, a in ipairs(o.targets) do
if Utility_DoesActorExist(a) and Actor_IsAlive(a) then
-- 0.554: the drive before left them a Follow default on the player (the
-- escort's): the game's follow put the reporter back in the player's car
-- at the stop (Gaza's sw_sk20 "got back in (the horn?)"). Dropped (a Wait
-- default, as retail's) with their pace, the ride held, until done
o.took = o.took or {{}}
if not o.took[j] then
o.took[j] = true
Ai_CommandDefault(a, 'Wait', 'loPri')
-- 0.555: deaf to the horn while out to film, as retail's sw_allies5 journalist
if Ai_EnableHornResponse then Ai_EnableHornResponse(a, false) end
local paced = tFoundryPace and tFoundryPace[a] and tFoundryPace[a].kind ~= 'flee'
foundry_PaceOff(a)
foundry_Note('board: held off while ' .. a .. ' films (' .. o.name .. '): follow default dropped (Wait), horn off'
             .. (paced and ', pace off' or '') .. (tFoundryRide and tFoundryRide[a] and ', ride held' or ''))
end
if Ai_IsPassenger(a) then
away = true
if not o.at[j] then
o.at[j] = 'exit' Ai_CommandClearAll(a) Ai_CommandQueue(a, 'Exit', 'hiPri')
elseif o.at[j] == 'run' or o.at[j] == 'film' or o.at[j] == 'board' then
-- 0.480: back in on their own (the player's horn): the clock stops and they
-- ride along; out again once the vehicle stands near the post for 10 s
if o.at[j] == 'film' then foundry_PostRelease(o, a, 'got back in') end
foundry_PostUnanchor(o, j, a, 'got back in')
local how = o.at[j] == 'board' and ' back in to go along' or ' got back in (the horn?)'
o.at[j], o.still[j] = 'ride', nil
foundry_Note(o.name .. ': ' .. a .. how
  .. ': clock stopped; out again once the vehicle stands near the post 10 s')
elseif o.at[j] == 'ride' then
local near, dk, x, y, z = foundry_PostVeh(o)
local s = o.still[j]
if near and x and s and (x - s[1]) * (x - s[1]) + (z - s[3]) * (z - s[3]) < 4 then
if now - s[4] >= 10 then
o.at[j], o.still[j] = 'exit', nil
Ai_CommandClearAll(a)
Ai_CommandQueue(a, 'Exit', 'hiPri')
foundry_Note(o.name .. ': the vehicle stands at the post, ' .. a .. ' gets out again')
end
elseif x then
o.still[j] = {{ x, y, z, now }}
end
end
elseif o.at[j] == 'board' or ((o.at[j] == 'run' or o.at[j] == 'film') and o.vpark
  and foundry_PostLeft(o)) then
-- 0.481: the player drives off (the vehicle 40 m from where it stood when
-- they got out): they go back to it as a passenger, the clock stopped; once
-- it's back near the post they run to the post again
away = true
local near = foundry_PostVeh(o)
if o.at[j] ~= 'board' then
if o.at[j] == 'film' then foundry_PostRelease(o, a, 'the vehicle left the post') end
foundry_PostUnanchor(o, j, a, 'the vehicle left the post')
o.at[j], o.orderAt[j] = 'board', now
Ai_CommandClearAll(a)
Ai_CommandQueue(a, 'Operate', foundry_PostV(o), 'passenger', 'hiPri')
foundry_Note(o.name .. ': the vehicle left the post, ' .. a .. ' goes back to it')
elseif near then
o.at[j] = nil                    -- back near the post: run to it again (next look)
elseif now - o.orderAt[j] > 10 then
o.orderAt[j] = now
Ai_CommandClearAll(a)
Ai_CommandQueue(a, 'Operate', foundry_PostV(o), 'passenger', 'hiPri')
end
elseif foundry_PostAt(a, o, j) then
-- 0.616 (Signal: the reporter ducked from a strike, ran back and was held
-- mid-stride, his legs running in place, and never filmed): cinematic
-- control keeps whatever his legs were doing, so he's held once he has
-- stopped (told to wait; 3 s at most)
local spd = o.hold and o.at[j] ~= 'film' and Actor_GetVelocity and (Actor_GetVelocity(a) or 0) or 0
o.settle = o.settle or {{}}
if o.settle[j] and now - o.settle[j] > 6 then o.settle[j] = nil end    -- an old wait (he left the post since)
if spd > 0.5 and not (o.settle[j] and now - o.settle[j] > 3) then
if not o.settle[j] then
o.settle[j] = now
Ai_CommandClearAll(a)
Ai_CommandQueue(a, 'Wait', 'hiPri')
foundry_Note(o.name .. ': ' .. a .. ' at the post at ' .. foundry_Tenths(spd) .. ' m/s: held once he has stopped')
end
elseif o.at[j] ~= 'film' and o.hold then
if o.settle[j] then foundry_Note(o.name .. ': ' .. a .. ' stopped after ' .. foundry_Tenths(now - o.settle[j]) .. ' s (' .. foundry_Tenths(spd) .. ' m/s)') o.settle[j] = nil end
-- 0.562: held ("film_free": false): under cinematic control, as retail's
-- briefing actors, faced once and the pose played once; nothing else
-- touches him until filming ends (foundry_PostRelease)
o.at[j] = 'film'
Ai_CommandClearAll(a)
local yaw = foundry_PostYaw(o, j)
foundry_Note(o.name .. ': ' .. a .. (o.spot[j] and ' filming where he stands' or ' at the post, filming')
             .. ', held under cinematic control')
foundry_PostHold(o, a, yaw)
elseif o.at[j] ~= 'film' then
o.at[j] = 'film'
Ai_CommandClearAll(a)
-- 0.497: held (Wait) only with "film_free": false; else left to the AI
if o.hold then Ai_CommandQueue(a, 'Wait', 'hiPri') end
local put = foundry_PostAnchor(o, j, a)
local yaw = foundry_PostYaw(o, j)
if yaw then Actor_SetYaw(a, yaw) end
foundry_PostFilm(o, a, true)
o.clipAt = o.clipAt or {{}}
o.clipAt[j] = now
foundry_Note(o.name .. ': ' .. a .. (o.spot[j] and ' filming where he stands' or ' at the post, filming')
             .. foundry_PostYawNote(a, yaw) .. (o.clip and (', clip ' .. o.clip) or ', no clip')
             .. (o.hold and ', held (Wait)' or ', left to his own AI (no orders)') .. put)
foundry_PostLook(a, o, j)
elseif o.hold then
-- 0.562: held: only read (is the pose still on), logged at 2 s and 10 s
foundry_PostHeldCheck(o, a)
else
foundry_PostLook(a, o, j)
-- 0.490: the camera's raise played again every 2 s (an upper-body clip the
-- AI's own updates replace: retail's press table plays it only while aiming)
o.clipAt = o.clipAt or {{}}
if o.hold and o.clip and now - (o.clipAt[j] or 0) >= 2 then
o.clipAt[j] = now
if foundry_PostFilm(o, a, false) then
o.replays = (o.replays or 0) + 1
if o.replays == 1 or o.replays == 10 or o.replays == 50 then
foundry_Note(o.name .. ': ' .. a .. ' camera raised again (' .. o.replays .. ' times), clip ' .. o.clip)
end
end
end
-- 0.486: still facing what they film (the AI may turn them to the player
-- or a threat): turned back when more than 15 degrees off, each second
local yaw = o.hold and foundry_PostYaw(o, j)
local cur = yaw and Actor_GetYaw and Actor_GetYaw(a)
if cur then
-- (0.502: by steps of 360, the game's Lua has no math library)
local off = cur - yaw
while off > 180 do off = off - 360 end
while off < -180 do off = off + 360 end
if off < 0 then off = -off end
-- 0.554: only when really turned (30 degrees), and not again when the
-- set didn't take (the 0.551 log read yaw 0 each second after setting 225:
-- each set turned the reporter and dropped his camera)
o.yawSet = o.yawSet or {{}}
local ys = o.yawSet[j]
if off > 30 and not (ys and ys.dead) then
if ys and now - ys.at < 3 and ys.cur == cur then
ys.dead = true
foundry_Note(o.name .. ': ' .. a .. ' yaw reads ' .. foundry_Deg(cur) .. ' again after being set to '
             .. foundry_Deg(yaw) .. ': not set again (the game does not keep or report it)')
else
Actor_SetYaw(a, yaw)
o.yawSet[j] = {{ at = now, cur = cur }}
o.turns = (o.turns or 0) + 1
if o.turns <= 20 then
foundry_Note(o.name .. ': ' .. a .. ' turned back to film (yaw ' .. foundry_Deg(cur) .. ', wanted '
             .. foundry_Deg(yaw) .. ')')
end
end
end
end
end
else
away = true
local d2 = foundry_PostD2(a, o.post)
if o.at[j] ~= 'run' then
-- out of the vehicle (or knocked off): run to the post
if o.at[j] == 'film' then foundry_PostRelease(o, a, 'off the post') end
foundry_PostUnanchor(o, j, a, 'off the post, ' .. foundry_PostM(d2) .. ' m')
if o.at[j] ~= 'film' then
local _, _, vx, vy, vz = foundry_PostVeh(o)
if vx then o.vpark = {{ vx, vy, vz }} end
end
o.at[j], o.spot[j] = 'run', nil
o.runAt[j], o.best[j], o.bestAt[j] = now, d2, now
foundry_PostRun(o, j, a, false)
else
if d2 and (not o.best[j] or d2 < o.best[j] - 2) then o.best[j], o.bestAt[j] = d2, now end
if now - o.runAt[j] > 20 then
-- 0.480: not there in 20 s: films where they stand (the clock runs)
local x, y, z = Actor_GetPosition(a)
if x then
o.spot[j] = {{ x, y, z }}
foundry_Note(o.name .. ': ' .. a .. ' stalled ' .. foundry_PostM(d2) .. ' m from the post after 20 s')
end
elseif now - o.bestAt[j] > 5 and now - o.orderAt[j] > 5 then
foundry_PostRun(o, j, a, true)
end
end
end
end
end
return away
end
-- the clock out: back to the vehicle, into the passenger seat; with
-- "back_in", done once they're all seated (looked at each second)
function foundry_PostBack(o)
o.back, o.watching = true, false     -- (the foot clock's look stops: boarding isn't "one of them in a vehicle")
for j, a in ipairs(o.targets) do
if Utility_DoesActorExist(a) and Actor_IsAlive(a) then
foundry_PostRelease(o, a, 'filming done')
if Ai_EnableHornResponse then Ai_EnableHornResponse(a, true) end
foundry_PostUnanchor(o, j, a, 'filming done')
Ai_CommandClearAll(a)
if foundry_PostV(o) and (o.veh == 'player' or Utility_DoesActorExist(o.veh)) then Ai_CommandQueue(a, 'Operate', foundry_PostV(o), 'passenger', 'hiPri') end
end
end
foundry_Note(o.name .. ': filming done, back to the vehicle')
if o.backin then o.backAt = Mission_GetTime() Event_RelativeTimer('foundry_PostBackTick', 'b', 1.0) return true end
end
function foundry_PostBackTick()
for sName, o in pairs(tFoundryActive) do
if o.kind == 'defend' and o.backin and o.back and not o.done and not bFoundryOver then
local all = true
for j, a in ipairs(o.targets) do
if Utility_DoesActorExist(a) and Actor_IsAlive(a) and not Ai_IsPassenger(a) then
all = false
-- asked again every 10 s (a seat taken, the vehicle moved)
if Mission_GetTime() - o.backAt > 10 and foundry_PostV(o) and (o.veh == 'player' or Utility_DoesActorExist(o.veh)) then
Ai_CommandClearAll(a)
Ai_CommandQueue(a, 'Operate', foundry_PostV(o), 'passenger', 'hiPri')
end
end
end
if Mission_GetTime() - o.backAt > 10 then o.backAt = Mission_GetTime() end
if all then
foundry_Note(o.name .. ': back in the vehicle')
foundry_DefendEnd(o)
foundry_Done(o)
else
Event_RelativeTimer('foundry_PostBackTick', 'b', 1.0)
end
return
end
end
end
function foundry_DefendEnd(o)
if o.hud then HUD_RemoveTrayDisplay(o.hud) o.hud = nil end
for j, a in ipairs(o.targets) do Objective_Remove(o.name .. 'd' .. j) end
end
function foundry_DefendLost(o)
o.dead = o.dead + 1
if o.done then return end
local left = table.getn(o.targets) - o.dead
foundry_Note(o.name .. ': one lost, ' .. left .. ' left')
if left >= o.keep then return end
o.done = true
foundry_DefendEnd(o)
o.done = false
foundry_ObjLost(o, left .. ' of ' .. table.getn(o.targets) .. ' left, ' .. o.keep .. ' needed')
end

-- Kill: a thing of a counted kind died (sOdf: its model; n: how many).
function foundry_KindDown(sOdf, fHp, bFlag, aActor, n)
if bFoundryOver then return end
if aActor and tFoundryCleared and tFoundryCleared[Utility_GetActorAsInt(aActor)] then return end   -- removed by a "clear"
for sName, o in pairs(tFoundryActive) do
if o.kind == 'kill' and not o.done then
for j, k in ipairs(o.kinds) do
if k == sOdf then
o.got = o.got + (n or 1)
foundry_Note(o.name .. ': ' .. o.got .. ' of ' .. o.need)
if o.got >= o.need then
for e, h in ipairs(o.events) do Event_CancelEvent(h) end
foundry_Done(o)
else
local sMsg, iIdx = foundry_Kind(o)
util_ObjMsgPrint{{ sMsg = o.text, sType = sMsg .. 'UPD_POS', vIdx = iIdx,
                  tCounter = {{ vCurr = o.got, vLim = o.need }}, sObjective = o.name }}
end
end
end
end
end
end

-- Subdue with "deliver": a captive alive and subdued (or riding as a
-- passenger) inside the zone counts, carried, in a vehicle or dropped
-- there; looked at each second while such an objective is on.
function foundry_DeliverArm(o)
o.got = {{}}
if not bFoundryDeliverTick then
bFoundryDeliverTick = true
Event_RelativeTimer('foundry_DeliverTick', 'b', 1.0)
end
end
-- 0.404: the captive's down. Retail's subdue drops his ring, so mark him
-- again and the zone (the deliver objective's way), and say where to go.
function foundry_CaptiveTaken(sActor, bComplete, sObjName)
foundry_TakenMark('subdued', foundry_Name(sActor))
local o = tFoundryActive[sObjName]
-- 0.504: retail's objective code keys its targets by actor, so another subdue
-- objective on the same one calls this again for the same subdue: once only
if o and o.taken and o.taken[sActor] then
foundry_Note(sObjName .. ': ' .. sActor .. ' subdued again (another objective on them; counted once)')
return
end
foundry_Note(sObjName .. ': ' .. sActor .. ' subdued; bring them into the zone')
if not o or o.done or not o.dzone then return end
o.taken = o.taken or {{}}
o.taken[sActor] = true
local sMsg, iIdx, sObjType, sTargetType = foundry_Kind(o)
local sBring = o.bring and Utility_GetStringById(o.bring) or o.text
Objective_SetShortDescription(o.name, sBring)
Objective_SetType(o.name, sObjType)
if Utility_DoesActorExist(sActor) then
Objective_SetTargetActor(o.name, sActor, foundry_Caption(o, sBring), sTargetType, 'blip', true, true, true)
end
if o.dx and not o.marked then
o.marked = true
Objective_SetTargetVector(o.name, o.dzone, sBring, sTargetType, 'location', o.dx, o.dy, o.dz, true, true, false)
end
util_ObjMsgPrint{{ sMsg = sBring, sType = sMsg .. 'UPD_POS', vIdx = iIdx, sObjective = o.name }}
end
function foundry_InZone(sActor, sZone)
local t = Boundary_GetEnclosingBoundaries(sActor)
if not t then return false end
for i, b in ipairs(t) do
if b == sZone then return true end
end
return false
end
function foundry_DeliverTick()
bFoundryDeliverTick = false
local waiting = foundry_DeliverSweep()
if waiting and not bFoundryOver then
bFoundryDeliverTick = true
Event_RelativeTimer('foundry_DeliverTick', 'b', 1.0)
end
end
-- Each "deliver" captive in its zone now counts; true while any such
-- objective is still open. Also run as the contract finishes, so a captive
-- riding in with the player as the last objective ends it isn't missed.
tFoundryExitWatch = {{}}
bFoundryExitTick = false
function foundry_ExitTick()
bFoundryExitTick = false
local more = false
for a, w in pairs(tFoundryExitWatch) do
if not Utility_DoesActorExist(a) or not Actor_IsAlive(a) then
tFoundryExitWatch[a] = nil
elseif not Ai_IsPassenger(a) then
local x, y, z = Actor_GetPosition(a)
foundry_Note(w.name .. ': ' .. a .. ' out of the vehicle at (' .. foundry_Tenths(x) .. ', ' .. foundry_Tenths(z) .. ') after '
.. w.tries .. (w.tries == 1 and ' try' or ' tries'))
tFoundryExitWatch[a] = nil
elseif w.tries >= 15 then
foundry_Note(w.name .. ': ' .. a .. ' WARNING: still aboard after 15 tries (Exit, kicked out); the remove list or the end of the contract takes it from here')
tFoundryExitWatch[a] = nil
else
local v = Utility_GetActorsVehicle(a)
local sp = Actor_GetVelocity and v and Actor_GetVelocity(v)
w.tries = w.tries + 1
Ai_CommandClearAll(a)
Ai_Command(a, 'Exit', 'hiPri')
if v and ActorVehicle_KickoutPassenger then ActorVehicle_KickoutPassenger(v, a) end
foundry_Note(w.name .. ': ' .. a .. ' still aboard (try ' .. w.tries .. ': Exit and kicked out, vehicle speed '
.. (sp and foundry_Tenths(sp) or '?') .. ' m/s)')
more = true
end
end
if more and not bFoundryOver then bFoundryExitTick = true Event_RelativeTimer('foundry_ExitTick', 'b', 2.0) end
end
function foundry_DeliverSweep()
local waiting = false
for k, o in pairs(tFoundryActive) do
if o.dzone and o.got and not o.done then
waiting = true
for j, a in ipairs(o.targets) do
if not o.got[a] and Utility_DoesActorExist(a) and Actor_IsAlive(a)
and (Actor_IsSubdued(a) or Ai_IsPassenger(a)) and foundry_InZone(a, o.dzone) then
foundry_Note(o.name .. ': ' .. a .. ' brought into ' .. o.dzone)
foundry_TargetDown(a, true, o.name)
if Utility_DoesActorExist(a) and Ai_IsPassenger(a) then
-- 0.526: delivered: out of the player's vehicle, as retail's deliveries
-- (Gaza's The Informants: the officer rode along after it, never removed)
Ai_CommandClearAll(a)
Ai_Command(a, 'Exit', 'hiPri')
foundry_Note(o.name .. ': ' .. a .. ' delivered: told to get out of the vehicle')
-- 0.535: and again every 2 s, kicked out from the second try (Ace of
-- Clubs, sw_china20: the subdued officer never got out on Exit)
tFoundryExitWatch[a] = {{ tries = 1, name = o.name }}
if not bFoundryExitTick then bFoundryExitTick = true Event_RelativeTimer('foundry_ExitTick', 'b', 2.0) end
end
end
end
end
end
return waiting
end
-- Collect: picked up (gone from the world) counts; done after "need" (all).
function foundry_CollectTick()
local waiting = false
for sName, o in pairs(tFoundryActive) do
if o.kind == 'collect' and not o.done then
local got = 0
for j, a in ipairs(o.targets) do
if o.gone[j] or not Utility_DoesActorExist(a) then
got = got + 1
if not o.gone[j] then o.gone[j] = true Objective_Remove(o.name .. 'c' .. j) end
end
end
local all = o.need or table.getn(o.targets)
if got ~= o.got then
o.got = got
foundry_Note(o.name .. ': ' .. got .. ' of ' .. all .. ' collected')
if got >= all then
for j, a in ipairs(o.targets) do if not o.gone[j] then Objective_Remove(o.name .. 'c' .. j) end end
foundry_Done(o)
else
local sMsg, iIdx = foundry_Kind(o)
util_ObjMsgPrint{{ sMsg = o.text, sType = sMsg .. 'UPD_POS', vIdx = iIdx,
                  tCounter = {{ vCurr = got, vLim = all }}, sObjective = o.name }}
end
end
if not o.done then waiting = true end
end
end
if waiting and not bFoundryOver then Event_RelativeTimer('foundry_CollectTick', 'b', 1.0) end
end

function foundry_Done(o)
o.done = true
foundry_Note(o.name .. ' done')
foundry_DamageAt(o.name, 'done')      -- 0.570: "damage_log" "until", at that moment
foundry_EndFail(o.name)
local sMsg, iIdx = foundry_Kind(o)
util_ObjMsgPrint{{ sMsg = o.text, sType = sMsg .. 'CMPL', vIdx = iIdx, sObjective = o.name }}
mission_RemoveObjective(o.name)
foundry_RemoveParts(o)
foundry_Reveal('done', o.name)
foundry_Waves('done', o.name)
foundry_FailsFrom('done', o.name)
foundry_Radio('done', o.name)
foundry_Musics('done', o.name)
foundry_Weathers('done', o.name)
foundry_Orders('done', o.name)
foundry_Actions('done', o.name)
if o.bonus then
iFoundryEarned = iFoundryEarned + o.bonus
elseif o.peers then
-- 0.440: either of them: the others are dropped and the step is done
for i, p in ipairs(o.peers) do if p ~= o and not p.done then foundry_Drop(p) end end
iFoundryGroupLeft = 0
foundry_NextObjective()
else
iFoundryGroupLeft = iFoundryGroupLeft - 1
if iFoundryGroupLeft <= 0 then foundry_NextObjective() end
end
end

-- A destroy objective's targets, watched once they exist: retail's verb looks
-- each one up as the objective starts (Utility_GetActorAsInt, and the death
-- event on the actor then), while its marker follows the name, so a squad
-- member not spawned yet (an encounter squad appears as the player comes
-- near, as the objective's zone is reached) got its ring but never counted
-- (0.306: sw_allies20's Guards). Looked again every second.
--
-- 0.445 (a mod's defend contract: 23 targets, 10 marked, the rest never
-- counted): the engine has 32 marker slots for everything marked at once
-- (Objective_SetTargetActor, 0x160370: a slot per marked actor, 0x15FF30),
-- shared with every other objective, the HQ door and the starter. So a
-- destroy marks iFoundryDestroyMarks targets at most at a time; as one goes
-- down the next is marked. Each set is retail's verb under a name of its own
-- (o.name, then o.name .. 'p' .. k: the verb again on one name starts its
-- count again). Deaths are counted here as well, once a second (hit points
-- under 1, as retail's event, or gone once seen), each target once, so one
-- whose event never comes still counts. A target dead before the objective
-- starts counts at once: seen dead, or gone 2 s after its wave came.
iFoundryDestroyMarks = 8
tFoundryPart = {{}}        -- a destroy's marked set (objective name) -> the objective
tFoundryHandleTarget = {{}}  -- 0.520: a joined man Foundry marked itself (by Utility_GetActorAsInt) -> its objective
-- A destroy's other marked sets (0.445), taken down with it.
function foundry_RemoveParts(o)
for k = 2, (o.parts or 0) do mission_RemoveObjective(o.name .. 'p' .. k) end
-- 0.615: each target's and vehicle's own marker too: with "need" below their
-- number, the rest kept theirs until the contract ended
for j, a in ipairs(o.targets or {{}}) do
Objective_Remove(o.name .. 'v' .. j)
Objective_Remove(o.name .. 'd' .. j)
Objective_Remove(o.name .. 'c' .. j)
Objective_Remove(o.name .. 'i' .. j)
end
end
function foundry_DestroyArm(o)
if o.done then return end
if not o.armed then
o.armed, o.seen, o.counted, o.partOf, o.missed, o.live, o.parts, o.armTries = {{}}, {{}}, {{}}, {{}}, {{}}, 0, 0, 0
end
local ready, missing = {{}}, 0
for i, a in ipairs(o.targets) do
if not o.counted[a] and not o.armed[a] then
if Utility_DoesActorExist(a) then
o.seen[a] = true
tFoundryEverSeen[a] = true
if (Actor_GetHitPoints(a) or 1) < 1 then
foundry_TargetDown(a, false, o.name, true)          -- dead before it was watched
if o.done then return end
elseif o.live < iFoundryDestroyMarks then
table.insert(ready, a)
o.armed[a] = true
o.live = o.live + 1
end
else
local sLayer = tFoundryWaveOf[a]
if (sLayer and tFoundryWaveUp[sLayer]) or tFoundryEverSeen[a] then
-- its wave came, or it was seen earlier (0.452), and it's gone: killed
-- before the objective started
o.missed[a] = (o.missed[a] or 0) + 1
if o.missed[a] > 2 then
foundry_TargetDown(a, false, o.name, true)
if o.done then return end
end
else
missing = missing + 1
end
end
end
end
if table.getn(ready) > 0 then
o.parts = o.parts + 1
local sPart = o.name
if o.parts > 1 then sPart = o.name .. 'p' .. o.parts end
tFoundryPart[sPart] = o
-- 0.520: retail's verb takes names only: it writes 'Adding target actor ' .. actor, and
-- a squad's joined men are the game's handles (Squad_GetAllActors, rider lists), which
-- can't be concatenated (Gaza's Hold the Fence crashed the game there). Those Foundry
-- marks itself, and counts by its own event.
local named, handles = {{}}, {{}}
for i, a in ipairs(ready) do
o.partOf[a] = sPart
if type(a) == 'string' then table.insert(named, a) else table.insert(handles, a) end
end
if table.getn(named) > 0 then
mission_ObjectiveDestroy{{ callbackFunc = foundry_TargetDown, objectiveName = sPart, objectiveDesc = o.text,
                          actorName = named, objectiveType = o.objType, targetType = o.targetType }}
else
Objective_SetShortDescription(sPart, o.text)
Objective_SetType(sPart, o.objType)
end
for i, a in ipairs(handles) do
Objective_SetTargetActor(sPart, a, '', o.targetType, 'scope', true, true, true, 0)
tFoundryHandleTarget[foundry_Id(a)] = {{ o = o, a = a,
  ev = Event_ActorHitPointsLessThan('foundry_HandleDown', 'b', a, 1) }}
end
end
if missing > 0 then
o.armTries = o.armTries + 1
if o.armTries == 1 or o.armTries == 60 then
foundry_Note(o.name .. ': ' .. missing .. ' target(s) not there yet, looked for again')
end
elseif o.armTries > 0 then
foundry_Note(o.name .. ': all targets there after ' .. o.armTries .. ' look(s)')
o.armTries = 0
end
end
-- Once a second while a destroy runs: deaths counted, the next ones marked.
function foundry_DestroyWatch()
if bFoundryDestroyWatch then return end
bFoundryDestroyWatch = true
foundry_DestroyTick()
end
function foundry_DestroyTick()
bFoundryDestroyWatch = nil
if bFoundryOver then return end
local waiting = false
for sName, o in pairs(tFoundryActive) do
if o.kind == 'destroy' and o.armed and not o.done then
for i, a in ipairs(o.targets) do
if not o.counted[a] and o.seen[a] and (not Utility_DoesActorExist(a) or (Actor_GetHitPoints(a) or 1) < 1) then
foundry_TargetDown(a, false, o.name, true)
if o.done then break end
end
end
foundry_DestroyArm(o)
if not o.done then waiting = true end
end
end
if waiting then
bFoundryDestroyWatch = true
Event_RelativeTimer('foundry_DestroyTick', 'b', 1.0)
end
end

-- 0.520: a joined man (a handle) Foundry marked itself is down
function foundry_HandleDown(aActor)
local id = foundry_Id(aActor)
local t = tFoundryHandleTarget[id]
if not t then return end
foundry_TargetDown(t.a, false, t.o.name, true)
end
function foundry_TargetDown(sActor, bComplete, sObjName, bOwn)
local o = tFoundryActive[sObjName] or tFoundryPart[sObjName]
if not o or o.done then return end
-- 0.445: each target once (retail's event, the destroy's own look, a verify)
o.counted = o.counted or {{}}
if o.counted[sActor] then return end
o.counted[sActor] = true
if o.armed and o.armed[sActor] then
o.live = o.live - 1
-- counted here first: its marker off (retail's event takes it off itself)
if type(sActor) ~= 'string' then
-- 0.520: a handle Foundry marked: its marker and its event off here (retail's verb would
-- concatenate it)
local id = foundry_Id(sActor)
local t = id and tFoundryHandleTarget[id]
if t then
tFoundryHandleTarget[id] = nil
Event_CancelEvent(t.ev)
end
if o.partOf[sActor] then Objective_RemoveTarget(o.partOf[sActor], sActor) end
elseif bOwn and o.partOf[sActor] then mission_RemoveObjectiveTarget(o.partOf[sActor], sActor) end
end
if o.dzone then
-- "deliver": a captive counts once, flown out or brought into the zone
if o.got[sActor] then return end
o.got[sActor] = true
end
local iAll = foundry_Need(o)        -- "need": done after that many
o.down = o.down + 1
foundry_Note(o.name .. ': ' .. o.down .. ' of ' .. iAll .. ' down')
if o.down >= iAll then
foundry_Done(o)
else
local sMsg, iIdx = foundry_Kind(o)
util_ObjMsgPrint{{ sMsg = o.text, sType = sMsg .. 'UPD_POS', vIdx = iIdx,
                  tCounter = {{ vCurr = o.down, vLim = iAll }}, sObjective = o.name }}
end
end

-- Verify: a target was photographed dead or captured alive (bKilled false),
-- which pays the objective's "alive" extra.
function foundry_Verified(sActor, bKilled)
local o = tFoundryVerify[sActor]
foundry_Note('verified ' .. tostring(sActor) .. (bKilled and ' (killed)' or ' (alive)') .. (o and '' or ': no objective'))
if not o or o.done then return end
if not bKilled and o.alive then iFoundryEarned = iFoundryEarned + o.alive end
if o.rank then foundry_CardVerified(o, bKilled) end
foundry_TargetDown(sActor, true, o.name)
end
-- A Deck card verified ("card"): its state where the PDA reads it, and the
-- map's own when a mod's deck is shown (foundry_deck); the verify screen,
-- then its bounty (taken alive pays double), as the deck's number cards.
function foundry_CardVerified(o, bKilled)
local state = 'captured'
if bKilled then state = 'killed' end
local key = o.suit .. o.rank .. 'status'
Utility_WriteStringToScribbleMemory(key, state)
local m = Utility_ReadStringFromScribbleMemory('foundry_deck_on')
if m then
Utility_WriteStringToScribbleMemory('foundry_deck_' .. m .. '_' .. key, state)
-- the suit's intel meter fills from face cards too, as retail's
-- (gameflow_DeckCardVerified from mission_FaceCardVerified)
Utility_LoadUtilityScript('foundry_deck')
if foundry_DeckMeter then foundry_DeckMeter(o.suit) end
end
foundry_Note('card ' .. key .. ' ' .. state)
local pay = o.cardpay or 0
if not bKilled then pay = pay * 2 end
table.insert(tFoundryCards, {{ name = o.suit .. o.rank, suit = o.suit, rank = o.rank, state = state, pay = pay }})
if table.getn(tFoundryCards) == 1 then foundry_CardShow()
else foundry_Note('verify screen: ' .. o.suit .. o.rank .. ' waits for ' .. tFoundryCards[1].name .. "'s") end
end
-- 0.603 (the big mod: a contract ending on a card showed no verify screen and paid no
-- bounty). The verify, win and lose screens are one screen in the game with one
-- callback (0x42AB68: its kind at +0x14, the function's name at +0x2C). It
-- fades in for about 4 s, the game slowing to a stop, and only then shows; any
-- of them begun in the fade takes it over, and the callback with it. So one
-- card at a time, and the contract's end waits for the last (foundry_Finish),
-- then 2 s for its bounty to be seen. The bounty is paid as the screen closes,
-- or else by whatever ended it, once: the entry leaves the list as it's paid.
-- The game's clock, which script timers run on, stands still while the screen
-- is up, so 8 s of it without the callback means the screen is gone.
tFoundryCards = {{}}        -- cards verified and not paid yet, the first one's screen up
iFoundryCardWait = 8
function foundry_CardShow()
local c = tFoundryCards[1]
if not c or c.at then return end
c.at = Mission_GetTime()
foundry_Note('verify screen: ' .. c.name .. ' started (' .. c.state .. ', bounty ' .. c.pay .. ')')
if not bFoundryCardTick then bFoundryCardTick = true Event_RelativeTimer('foundry_CardTick', 'b', 1.0) end
Desktop_BeginVerify('foundry_CardPay', c.suit, c.rank, c.state, FALSE)
end
function foundry_CardPay() foundry_CardEnd('closed') end
function foundry_CardTick()
bFoundryCardTick = false
local c = tFoundryCards[1]
if c and c.at and Mission_GetTime() - c.at >= iFoundryCardWait then
foundry_CardEnd('WARNING: never reported closing')
end
if tFoundryCards[1] and not bFoundryCardTick then bFoundryCardTick = true Event_RelativeTimer('foundry_CardTick', 'b', 1.0) end
end
function foundry_CardEnd(how)
local c = tFoundryCards[1]
if not c or not c.at then return end
table.remove(tFoundryCards, 1)
foundry_CardMoney(c, how)
-- by timers: the game clears the callback once this one returns
if tFoundryCards[1] then Event_RelativeTimer('foundry_CardShow', 'b', 0.5)
elseif bFoundryCardHold then Event_RelativeTimer('foundry_CardsDone', 'b', 2.0) end
end
function foundry_CardMoney(c, how)
foundry_Note('verify screen: ' .. c.name .. ' ' .. how
             .. (c.at and (' (' .. foundry_Tenths(Mission_GetTime() - c.at) .. ' s of game time after it started)') or ''))
if c.pay > 0 then
Player_AdjustMoney(c.pay)
foundry_Note('bounty: ' .. c.name .. ' ' .. c.state .. ', paid ' .. c.pay)
end
end
-- The contract ends another way (failed, cancelled, the player killed): every
-- bounty still owed is paid now.
function foundry_CardsFlush(why)
while tFoundryCards[1] do
foundry_CardMoney(table.remove(tFoundryCards, 1), 'cut short: ' .. why)
end
end
function foundry_CardsDone()
if not bFoundryCardHold then return end
foundry_CardsRelease()
foundry_EndNow()
end
-- While the end waits the contract is done: nothing fails it (bFoundryOver),
-- not its faction turning hostile, and the player killed completes it at once,
-- as retail does for both in one moment (WinLoseOrDieDecision).
function foundry_CardsHold()
bFoundryCardHold = true
foundry_Note('complete: waiting for the verify screen (' .. tFoundryCards[1].name .. ')')
fFoundryOldAttitude, fFoundryOldKilled = custom_FactionAttitudeChange, custom_HeroKilled
function custom_FactionAttitudeChange()
foundry_Note('the faction turned hostile while the end waits: the contract is done')
end
function custom_HeroKilled()
foundry_CardsFlush('the player was killed')
foundry_CardsDone()
end
end
function foundry_CardsRelease()
bFoundryCardHold = false
custom_FactionAttitudeChange, custom_HeroKilled = fFoundryOldAttitude, fFoundryOldKilled
end
-- mission.lua calls this as the contract fails or is cancelled, before the lose screen
function pre_MissionFailure()
bFoundryCardHold = false
foundry_CardsFlush('the contract ended')
foundry_EndScreen('lose')
end
function pre_MissionComplete()
foundry_Results()   -- 0.617
foundry_EndScreen('win')
end
-- 0.609: the win or lose screen's own watch. The contract ends in the screen's
-- callback; one lost before it began (the pause menu opened in that moment
-- takes its place) never calls it. The game's clock stands still while the page is
-- up, so 10 s of it without the callback means there's no screen: the contract
-- ends without one (a lost one as if the retry was declined). Whichever comes
-- first ends it, once.
iFoundryEndWait = 10
function foundry_EndScreen(kind)
foundry_Note('end screen: ' .. kind .. ' asked for')
tFoundryEnd = {{ kind = kind, at = Mission_GetTime() }}
if not bFoundryEndWraps then
bFoundryEndWraps = true
local fWin, fNo, fYes = mission_MissionComplete3, mission_MissionFailureRetryNo, mission_MissionFailureRetryYes
function mission_MissionComplete3() if foundry_EndOnce('mission_MissionComplete3') then fWin() end end
function mission_MissionFailureRetryNo() if foundry_EndOnce('mission_MissionFailureRetryNo') then fNo() end end
function mission_MissionFailureRetryYes() if foundry_EndOnce('mission_MissionFailureRetryYes') then fYes() end end
end
Event_RelativeTimer('foundry_EndTick', 'b', iFoundryEndWait)
end
function foundry_EndOnce(name)
local t = tFoundryEnd
if not t then foundry_Note('end screen: ' .. name .. ' again, ignored') return false end
tFoundryEnd = nil
foundry_Note('end screen: ' .. t.kind .. ' closed (' .. name .. ', ' .. foundry_Tenths(Mission_GetTime() - t.at) .. ' s of game time after it was asked for)')
return true
end
function foundry_EndTick()
local t = tFoundryEnd
if not t then return end
foundry_Note('end screen: WARNING: ' .. t.kind .. ' never reported closing, ending the contract without it')
if t.kind == 'win' then mission_MissionComplete3() else mission_MissionFailureRetryNo() end
end

function foundry_Arrived(playerActor, boundaryName)
-- the zone's started objectives (main or bonus) that aren't done yet
for sName, o in pairs(tFoundryActive) do
if o.kind == 'goto' and o.zone == boundaryName and not o.done then foundry_Done(o) end
end
end

-- The main objectives are done: bonus objectives shown and still open have
-- failed (ones never shown are left out), and the contract pays the flat
-- bonus plus the rewards earned.
-- After the contract completes (mission.lua calls it, as retail missions
-- unlock shop items there): the shop unlocks and the follow-up mail.
-- 0.576: a "remove" target let go of at COMPLETE, before it waits to go
-- unseen: whatever the contract had it doing ends (Gaza's Eyewitness: the
-- escorted reporter kept the escort's Follow default after the script closed
-- and trailed the player within 10 m, never out of sight, never removed).
-- Its orders cleared and a Wait default in place of any Follow; its pace or
-- catch-up, follow and drive watches, crouched hold, ride watch and film hold
-- ended. One riding with the player still gets out by Foundry_RemoveUnseen.
function foundry_RemoveRelease(s)
local ended = {{}}
if tFoundryPace and tFoundryPace[s] then tFoundryPace[s] = nil table.insert(ended, 'pace') end
if tFoundryFollows and tFoundryFollows[s] then tFoundryFollows[s] = nil Ai_Unanchor(s) table.insert(ended, 'follow watch') end
if tFoundryDrives and tFoundryDrives[s] then foundry_DriveEnd(s, 'watch ended (removed after COMPLETE)') table.insert(ended, 'drive watch') end
if tFoundryCrouch and tFoundryCrouch[s] and foundry_CrouchOff then foundry_CrouchOff(s, 'removed after COMPLETE') table.insert(ended, 'crouched hold') end
if tFoundryRide and tFoundryRide[s] and foundry_RideOff then foundry_RideOff(s, 'remove') table.insert(ended, 'ride watch') end
if tFoundryFilmHeld and tFoundryFilmHeld[s] then
tFoundryFilmHeld[s] = nil
Actor_StopAnimation(s)
if Actor_EnableCinematicControl then Actor_EnableCinematicControl(s, FALSE) end
table.insert(ended, 'film hold')
end
if Actor_IsAlive(s) then
Ai_CommandClearAll(s)
Ai_CommandDefault(s, 'Wait', 'loPri')
end
foundry_Note('end: ' .. s .. ' released (orders cleared, default Wait'
             .. (table.getn(ended) > 0 and ('; ended: ' .. table.concat(ended, ', ')) or '') .. ')')
end
-- 0.576: a vehicle's riders go with it (never the player): ActorVehicle_GetRiderList
-- gives handles, removed here as the vehicle is
function foundry_RemoveCrew(s)
local n = 0
local t = ActorVehicle_GetRiderList and ActorVehicle_GetRiderList(s, true, true, true)
if type(t) ~= 'table' then return 0 end
local I = Utility_GetActorAsInt
local p = I(Utility_GetActor('player0'))
for j, r in pairs(t) do
if Utility_DoesActorExist(r) and I(r) ~= p then Actor_Remove(r) n = n + 1 end
end
return n
end
function post_MissionComplete()
if bFoundryMusic then foundry_NormalMusic() end
foundry_NormalWeather()
for i, s in ipairs(tFoundryUnlocks) do Shop_UnlockItem(s) end
if sFoundryDoneMail then Mail_Post(sFoundryDoneMail) end
for i, s in ipairs(tFoundryDeleteMails) do Mail_Delete(s) end
-- 0.512: by default once the player can't see it go (Foundry_RemoveUnseen
-- keeps the list after this script closes, and logs each wait)
for i, r in ipairs(tFoundryRemove) do
local s = r[1]
if Utility_DoesActorExist(s) then
foundry_RemoveRelease(s)
if r[2] and Foundry_RemoveUnseen and Foundry_RemoveUnseen(s, r[3], r[4], r[5]) then
foundry_Note('remove: ' .. s .. ' to go once the player cannot see it (within ' .. r[3] .. ' m, or ' .. r[4] .. ' m in sight, it waits'
.. (r[5] > 0 and ('; ' .. r[5] .. ' s at most') or '') .. ')')
else
local n = foundry_RemoveCrew(s)
Objective_Remove(s) Actor_Remove(s)
foundry_Note('remove: ' .. s .. ' removed now' .. (n > 0 and (', its crew of ' .. n .. ' with it') or '')
             .. (r[2] and ' (no Foundry Console plugin to wait until unseen)' or ''))
end
end
end
end

-- However the contract ends (done, failed, cancelled, retried), mission.lua's
-- mission_MissionCleanup calls this before closing the script: its markers and
-- use prompts outlive the script, and a contract played on a new map doesn't
-- reload the level after, so they'd stay on the targets (the world and the
-- radar). Every marker the objectives can have and every use prompt goes.
function pre_MissionCleanup()
foundry_CardsFlush('the contract closed')
if not bFoundryCompleted then foundry_Cleanup() end
foundry_StopTimer()
foundry_RestoreWorld()
if bFoundryMusic then foundry_NormalMusic() end
foundry_NormalWeather()
for k, tList in ipairs({{ tFoundryObjectives, tFoundryBonus }}) do
for i, o in ipairs(tList) do
Objective_Remove(o.name)
if o.targets then
for j, a in ipairs(o.targets) do
Objective_Remove(o.name .. 'v' .. j)
Objective_Remove(o.name .. 'd' .. j)
Objective_Remove(o.name .. 'c' .. j)
if Utility_DoesActorExist(a) then Actor_EnableScriptedUse(a, FALSE) end
end
end
if o.vehicle and Utility_DoesActorExist(o.vehicle) then Actor_EnableScriptedUse(o.vehicle, FALSE) end
end
end
end

-- 0.548: a contract that failed or was cancelled leaves nothing behind: its
-- layers (its own and its waves') and its spawns stay loaded on a new map
-- until the next full load, so a retry found them standing (Gaza's
-- sw_china22: the face card still in the church after a cancel). Each of
-- them still there is removed now, but the vehicle the player sits in; one
-- riding with the player goes by Foundry_RemoveUnseen (out of the seat, and
-- a carried captive let go of, first).
function foundry_Cleanup()
if bFoundryCleaned then return end
bFoundryCleaned = true
foundry_FollowsOff()
foundry_HornEnd()
local why = 'cancelled'
if bFoundryOver then why = 'failed' end
local I = Utility_GetActorAsInt
local p = I(Utility_GetActor('player0'))
local pv = Utility_GetActorsVehicle and I(Utility_GetActorsVehicle('player0'))
if pv == p then pv = nil end
local gone, kept, later, seen = {{}}, {{}}, {{}}, {{}}
local all = {{}}
for i, n in ipairs(tFoundryOwnActors) do table.insert(all, n) end
for i, n in ipairs(tFoundryMade) do table.insert(all, n) end
for i, n in ipairs(all) do
if not seen[n] and Utility_DoesActorExist(n) then
seen[n] = true
Objective_Remove(n)
local a = I(Utility_GetActor(n))
if pv and a == pv then
table.insert(kept, n)
elseif pv and I(Utility_GetActorsVehicle(n)) == pv and Foundry_RemoveUnseen and Foundry_RemoveUnseen(n, 0, 0, 1) then
table.insert(later, n)
else
Actor_Remove(n)
table.insert(gone, n)
end
end
end
local s = 'cleanup: {asset_id} ' .. why .. ', removed ' .. table.getn(gone)
if table.getn(gone) > 0 then s = s .. ' (' .. table.concat(gone, ', ') .. ')' end
if table.getn(later) > 0 then s = s .. '; riding with the player, out and removed in a second: ' .. table.concat(later, ', ') end
if table.getn(kept) > 0 then s = s .. '; left: ' .. table.concat(kept, ', ') .. ' (the player is in it)' end
foundry_Note(s)
end

function foundry_Tenths(v)
if not v then return '?' end
if math and math.floor then return tostring(math.floor(v * 10 + 0.5) / 10) end
-- 0.502: no math library in the game's Lua: rounded by halving steps
local s = 1
if v < 0 then s, v = -1, -v end
local n, r, p = v * 10 + 0.5, 0, 1073741824
if n >= p * 2 then return tostring(s * v) end
while p >= 1 do
if r + p <= n then r = r + p end
p = p / 2
end
return tostring(s * r / 10)
end

function foundry_FinishTick()
bFoundryFinishTick = false
if bFoundryOver then return end
foundry_Finish()
end
function foundry_Finish()
if bFoundryOver then return end
foundry_DeliverSweep()       -- a captive brought in with the player, before the bonuses settle
-- 0.572: "hold_completion": a started bonus still under way holds the end
-- until it's done or lost (its own lose conditions still end it)
local held = nil
for i, b in ipairs(tFoundryBonus) do
if b.hold and tFoundryActive[b.name] and not b.done then held = b break end
end
if held then
if tFoundryHeldBy ~= held.name then
tFoundryHeldBy = held.name
foundry_Note('complete: waiting for bonus ' .. held.name .. ' (' .. held.kind .. ')')
end
-- 0.611 (Tunnel Rat: the ace verified, then silence): said once a bonus, when
-- no verify screen is up: its objective again, and its "held:<n>" moment
if not held.heldSaid and not tFoundryCards[1] then
held.heldSaid = true
foundry_Note('complete: ' .. held.name .. ' shown again: the contract waits for it')
util_ObjMsgPrint{{ sMsg = held.text, sType = 'BON_OBJ_ADD', vIdx = 2, sObjective = held.name }}
foundry_Waves('held', held.name)
foundry_Actions('held', held.name) foundry_Orders('held', held.name)
foundry_Radio('held', held.name) foundry_Musics('held', held.name) foundry_Weathers('held', held.name)
end
if not bFoundryFinishTick then bFoundryFinishTick = true Event_RelativeTimer('foundry_FinishTick', 'b', 1.0) end
return
end
if tFoundryHeldBy then
local b = tFoundryActive[tFoundryHeldBy]
foundry_Note('complete: ' .. tFoundryHeldBy .. ' ' .. ((b and b.wasLost) and 'lost' or 'done') .. ', completing')
tFoundryHeldBy = nil
end
-- 0.611 (PIJ 3: the last line played between the verify screen and the
-- completion): with a card's screen up, the end's lines wait for foundry_EndNow
if not tFoundryCards[1] then foundry_EndSaid() end
-- 0.492: completed at once (Gaza: several seconds' wait after the last
-- objective). It used to wait for every queued radio line, its own "end"
-- lines too (each 3.5 s late in the banter queue, then the line itself);
-- they now play over the completion screen.
fFoundryLastDone = fFoundryLastDone or Mission_GetTime()
if iFoundryRadioPending > 0 then
foundry_Note(iFoundryRadioPending .. ' radio line(s) still queued: they play over the completion')
end
local o = tFoundryFast
if o and not o.done then          -- finished in time
if o.hud then HUD_RemoveTrayDisplay(o.hud) o.hud = nil end
if o.scaled and o.since then
-- 0.438: paid for the time left, as retail's sw_allies5 (baseBonusFee * timeLeft)
local fLeft = 1 - (Mission_GetTime() - o.since) / o.seconds
if fLeft < 0 then fLeft = 0 end
o.bonus = o.bonus * fLeft
foundry_Note(o.name .. ': paid for ' .. fLeft .. ' of its time left')
end
foundry_Done(o)
end
-- 0.504: the "unless" bonuses nothing lost
for i, u in ipairs(tFoundryBonus) do
if u.kind == 'unless' and tFoundryActive[u.name] and not u.done then
foundry_Note(u.name .. ': kept to the end')
foundry_Done(u)
end
end
bFoundryOver = true
if foundry_PostReleaseAll then foundry_PostReleaseAll('the contract is done') end
if tFoundryCards[1] then
foundry_StopTimer()
foundry_CardsHold()
else
foundry_EndNow()
end
end
-- the lines, music and weather for the end, once
function foundry_EndSaid()
if bFoundryEndSaid then return end
bFoundryEndSaid = true
foundry_Note('complete: the lines for the end')
foundry_Radio('end') foundry_Musics('end') foundry_Weathers('end')
end
function foundry_EndNow()
foundry_EndSaid()
bFoundryCompleted = true
-- 0.572: each bonus that started and wasn't earned, by name (lost, or still under way)
local sUnearned = ''
for i, b in ipairs(tFoundryBonus) do
if tFoundryActive[b.name] and (b.wasLost or not b.done) then
sUnearned = sUnearned .. '; bonus ' .. b.name .. ' (' .. b.kind .. ') started, not earned' .. (b.wasLost and ' (lost)' or ' (still under way)')
end
end
foundry_Note('COMPLETE, earned ' .. iFoundryEarned .. ' in bonuses; last objective done at '
             .. foundry_Tenths(fFoundryLastDone) .. ' s, completed at ' .. foundry_Tenths(Mission_GetTime()) .. ' s'
             .. sUnearned)
foundry_StopTimer()
for i, o in ipairs(tFoundryBonus) do
if tFoundryActive[o.name] and not o.done then
util_ObjMsgPrint{{ sMsg = o.text, sType = 'BON_OBJ_FAIL', vIdx = 2, sObjective = o.name }}
mission_RemoveObjective(o.name)
end
end
if bFoundryPays then
Utility_WriteMissionData( {{ fBonusFee = iFoundryFlatBonus + iFoundryEarned }} )
end
for sFaction, n in pairs(tFoundryMood) do Faction_ModifyRelation(sFaction, HERO_FACTION, n) end
mission_MissionComplete()
end
""" + MECHANICS_LUA


# 0.438: world moments, actions, and the objectives' new parts (identify, sell,
# too far from the escortees, a health bar). A plain string: no f-string braces.
MECHANICS_LUA = """
-- 0.580: what has happened (objectives starting and done, moments), for an
-- order's, action's or radio line's "after": its moment before that is skipped
tFoundryHappened = {}
function foundry_Happened(sWhen, sName)
if sWhen and sName then tFoundryHappened[sWhen .. ':' .. sName] = true end
end
function foundry_AfterOk(r, what)
if not r.aw or tFoundryHappened[r.aw .. ':' .. r.an] then return true end
foundry_Note(what .. ' skipped: ' .. r.when .. ':' .. tostring(r.zone or r.after) .. ' came before ' .. r.atext)
return false
end
-- 0.595: a horn action (The Exchange: soldiers got into the player's truck at
-- his horn). The answer is a bit of the AI (+0x4E0, 0x100, read by 0x87756), so
-- an AI made again (woken from hibernation, boarded later) has it back: given
-- again every 2 s to everyone named who is there, squads' joiners and the
-- vehicles' crews too. Back on when the contract ends.
tFoundryHorn = {}            -- actor (as int) -> { its name, answers }
tFoundryHornActs = {}
function foundry_HornStart(a)
table.insert(tFoundryHornActs, a)
if not Ai_EnableHornResponse then foundry_Note('horn: no Ai_EnableHornResponse') return end
local n, gone = foundry_HornGive(a)
foundry_Note('horn: ' .. n .. (a.on and ' answer' or ' ignore') .. ' the horn of the player'
             .. (gone > 0 and (', ' .. gone .. ' not in the world yet (given when they are)') or ''))
if not bFoundryHornTick then bFoundryHornTick = true Event_RelativeTimer('foundry_HornTick', 'b', 2.0) end
end
function foundry_IsVehicle(s)
local ty = Actor_GetType and Actor_GetType(s)
return ty and tFoundryNotDriven[ty] == nil
end
-- who each action means now, the last one to name someone winning, then given
-- to all; only = the action just started (its people counted, not each logged)
function foundry_HornGive(only)
local want, gone, n, me = {}, 0, 0, Utility_GetActorAsInt(Utility_GetActor('player0'))
local function one(s, a, how)
local id = foundry_Id(s)
if id and id ~= me and Actor_IsAlive(s) then want[id] = { s = s, a = a, how = how } end
end
for i, a in ipairs(tFoundryHornActs) do
local who = {}
for j, s in ipairs(a.targets) do table.insert(who, s) end
for j, k in ipairs(a.rks or {}) do
local r = tFoundryRoster[k]
if r then for m, s in ipairs(r.list) do table.insert(who, s) end end
end
for j, s in ipairs(who) do
if not Utility_DoesActorExist(s) then
if a == only then gone = gone + 1 end
elseif Actor_IsAlive(s) then
if not foundry_IsVehicle(s) then one(s, a)
elseif ActorVehicle_GetRiderList then
local t = ActorVehicle_GetRiderList(s, true, true, true)
if type(t) == 'table' then for m, r in pairs(t) do one(r, a, 'aboard ' .. foundry_Name(s)) end end
end
end
end
end
for id, w in pairs(want) do
local h = tFoundryHorn[id]
Ai_EnableHornResponse(w.s, w.a.on)
if w.a == only then n = n + 1
elseif not h or h.on ~= w.a.on then
foundry_Note('horn: ' .. foundry_Name(w.s) .. (w.a.on and ' answers' or ' ignores') .. ' it too (' .. (w.how or 'here now') .. ')')
end
tFoundryHorn[id] = { a = w.s, on = w.a.on }
end
return n, gone
end
function foundry_HornTick()
if bFoundryOver then bFoundryHornTick = false return end
foundry_HornGive(nil)
Event_RelativeTimer('foundry_HornTick', 'b', 2.0)
end
function foundry_HornEnd()
local n = 0
for id, h in pairs(tFoundryHorn) do
if not h.on and Utility_DoesActorExist(h.a) and Actor_IsAlive(h.a) then Ai_EnableHornResponse(h.a, true) n = n + 1 end
end
tFoundryHorn, tFoundryHornActs = {}, {}
if n > 0 then foundry_Note('horn: ' .. n .. ' answer the horn of the player again (the contract is over)') end
end
-- 0.594: an order's, action's or radio line's "unless": someone taken captive
-- or dead. What was once seen stays so (a captive held, carried, seated or
-- delivered and gone): looked at each second, and when one is asked about.
tFoundryTaken = {}
function foundry_TakenMark(k, a)
if a then tFoundryTaken[k .. ':' .. tostring(a)] = true end
end
function foundry_TakenLook(u)
local key = u.k .. ':' .. u.a
if not tFoundryTaken[key] and Utility_DoesActorExist(u.a) then
if u.k == 'subdued' then
if Actor_IsSubdued(u.a) then tFoundryTaken[key] = true end
elseif not Actor_IsAlive(u.a) then tFoundryTaken[key] = true end
end
return tFoundryTaken[key]
end
function foundry_TakenStart()
if bFoundryTakenTick or tFoundryUnless then return end
tFoundryUnless = {}
for i, t in ipairs({ tFoundryOrders, tFoundryActions, tFoundryRadio }) do
for j, r in ipairs(t) do
if r.ul then for k, u in ipairs(r.ul) do table.insert(tFoundryUnless, u) end end
end
end
if table.getn(tFoundryUnless) > 0 then foundry_TakenTick() end
end
function foundry_TakenTick()
if bFoundryOver then bFoundryTakenTick = false return end
bFoundryTakenTick = true
for i, u in ipairs(tFoundryUnless) do foundry_TakenLook(u) end
Event_RelativeTimer('foundry_TakenTick', 'b', 1.0)
end
-- 0.606: "subdued:<actor>": taken captive, by the same look as "unless"
-- (once seen it stays so, and one taken before its "after" counts at once)
function foundry_SubduedTick()
local any = false
for i, m in ipairs(tFoundryMoments) do
if m.kind == 'subdued' and m.watching and not m.hit then
if foundry_TakenLook({ k = 'subdued', a = m.name }) then foundry_MomentHit(i) else any = true end
end
end
if any and not bFoundryOver then Event_RelativeTimer('foundry_SubduedTick', 'b', 0.5) else bFoundrySubduedTick = false end
end
function foundry_Unless(r, what)
if not r.ul then return false end
for i, u in ipairs(r.ul) do
if foundry_TakenLook(u) then
foundry_Note(what .. ' skipped: ' .. u.a .. ' is ' .. (u.k == 'subdued' and 'a captive' or 'dead') .. ' already')
return true
end
end
return false
end
-- 0.594: "alerted:": one of them at danger (2) over the player, seen or not.
-- The AI's own record says why: an enemy its perception found is the player
-- (or their vehicle), or nobody is its enemy now and it holds a grudge against
-- the player (a comrade's shout names who it's about: 0x6B070 adds 20). At
-- danger over anything else (a strike, someone else's fight) isn't counted,
-- and said, each at most every 10 s, 20 lines.
function foundry_AlertTick()
local any = false
iFoundryAlertTicks = (iFoundryAlertTicks or 0) + 1
for i, m in ipairs(tFoundryMoments) do
if m.kind == 'alerted' and m.watching and not m.hit and not bFoundryOver then
any = true
for j, a in ipairs(m.targets) do
if not m.hit and Utility_DoesActorExist(a) and Actor_IsAlive(a) and not Actor_IsSubdued(a) then
local level, kind, on, grudge, who = Foundry_AiTarget(a)
if level and level >= 2 then
local how = nil
if kind == 7 and on then how = 'his enemy is the player'
elseif kind ~= 7 and grudge > 0 then how = 'told of the player or hit by them, no one else his enemy' end
local s = foundry_Name(a) .. ', alert 2, ' .. foundry_Tenths(foundry_Apart(a, 'player0')) .. ' m from the player, '
local more = ' (acting on type ' .. tostring(kind) .. ', target ' .. tostring(who) .. ', grudge against the player ' .. foundry_Tenths(grudge) .. ')'
if how then
foundry_Note('alerted: ' .. s .. how .. more)
foundry_MomentHit(i, a)
else
m.said = m.said or {}
iFoundryAlertSaid = iFoundryAlertSaid or 0
if iFoundryAlertSaid < 20 and (not m.said[a] or iFoundryAlertTicks - m.said[a] >= 20) then
m.said[a] = iFoundryAlertTicks
iFoundryAlertSaid = iFoundryAlertSaid + 1
foundry_Note('alerted: not counted: ' .. s .. 'not over the player as far as his AI says' .. more)
end
end
end
end
end
end
end
if any and not bFoundryOver then Event_RelativeTimer('foundry_AlertTick', 'b', 0.5) else bFoundryAlertTick = false end
end
-- 0.504: "<moment> after <moment>": its watch starts when the other happens
-- (every moment ends in foundry_Actions, which calls this)
function foundry_Gates(sWhen, sName)
for i, n in ipairs(tFoundryNear) do
if n.gw == sWhen and n.gn == sName and not n.open then
n.open = true
foundry_Note('watch ' .. n.kind .. ':' .. n.key .. ' starts')
if not n.wave or tFoundryWaveUp[n.wave] then foundry_WatchNear(n.wave) end
end
end
local bAny = false
for i, m in ipairs(tFoundryMoments) do
if m.gw == sWhen and m.gn == sName and not m.open then
m.open = true
bAny = true
foundry_Note('watch ' .. m.kind .. ':' .. (m.key or m.name) .. ' starts')
end
end
if bAny then foundry_WatchMoments() end
end
-- 0.504: each objective marker set and taken off, in the log with its kind
-- (primary, secondary), its icon and where it shows (map, PDA, world): the
-- game's Objective_SetTargetActor / SetTargetVector / RemoveTarget / Remove,
-- retail's objective code's calls too. A remove is said only for a marked one.
tFoundryMarkKind = { TARGET_TYPE_OBJECTIVE_PRIMARY = 'primary', TARGET_TYPE_OBJECTIVE_SECONDARY = 'secondary' }
tFoundryMarks = {}
function foundry_On(b)
if b == nil or b == false or b == 0 then return 'off' end
return 'on'
end
function foundry_MarkSaid(sObj, sWhat, sType, sIcon, bMap, bPda, bWorld)
local s = tostring(sObj)
tFoundryMarks[s] = (tFoundryMarks[s] or 0) + 1
foundry_Note('marker: ' .. s .. ' on ' .. tostring(sWhat) .. ' (' .. (tFoundryMarkKind[sType] or tostring(sType)) .. ', '
             .. tostring(sIcon) .. '; map ' .. foundry_On(bMap) .. ', pda ' .. foundry_On(bPda) .. ', world ' .. foundry_On(bWorld) .. ')')
end
if Objective_SetTargetActor and not fFoundrySetTargetActor then
fFoundrySetTargetActor = Objective_SetTargetActor
Objective_SetTargetActor = function(...)
foundry_MarkSaid(arg[1], arg[2], arg[4], arg[5], arg[6], arg[7], arg[8])
return fFoundrySetTargetActor(unpack(arg))
end
end
if Objective_SetTargetVector and not fFoundrySetTargetVector then
fFoundrySetTargetVector = Objective_SetTargetVector
Objective_SetTargetVector = function(...)
foundry_MarkSaid(arg[1], arg[2], arg[4], arg[5], arg[9], arg[10], arg[11])
return fFoundrySetTargetVector(unpack(arg))
end
end
if Objective_RemoveTarget and not fFoundryRemoveTarget then
fFoundryRemoveTarget = Objective_RemoveTarget
Objective_RemoveTarget = function(...)
local s = tostring(arg[1])
if tFoundryMarks[s] then
tFoundryMarks[s] = tFoundryMarks[s] - 1
if tFoundryMarks[s] <= 0 then tFoundryMarks[s] = nil end
foundry_Note('marker off: ' .. s .. ' on ' .. tostring(arg[2]))
end
return fFoundryRemoveTarget(unpack(arg))
end
end
if Objective_Remove and not fFoundryObjRemove then
fFoundryObjRemove = Objective_Remove
Objective_Remove = function(...)
local s = tostring(arg[1])
if tFoundryMarks[s] then
tFoundryMarks[s] = nil
foundry_Note('markers off: ' .. s)
end
return fFoundryObjRemove(unpack(arg))
end
end
-- World moments (0.438): each watched once its actor is there.
function foundry_Moment(sWhen, sName)
foundry_Reveal(sWhen, sName)
foundry_Waves(sWhen, sName)
foundry_FailsFrom(sWhen, sName)
foundry_Radio(sWhen, sName)
foundry_Musics(sWhen, sName)
foundry_Weathers(sWhen, sName)
foundry_Orders(sWhen, sName)
foundry_Actions(sWhen, sName)
end
function foundry_WatchMoments()
foundry_TakenStart()
for i, m in ipairs(tFoundryMoments) do
if not m.watching and (not m.gw or m.open) then
if m.kind == 'filmed' then
m.watching = true
Event_PlayerIsBeingFilmed(m.cb, 'b', true)
elseif m.kind == 'sold' then
m.watching = true
Event_OdfSold(m.cb, 'b', m.name)
elseif m.kind == 'trespass' then
-- 0.503: that faction spots the player trespassing (its restricted ground)
m.watching = true
Event_ActorSpottedTrespassing(m.cb, 'b', 'player0', m.name, TRUE)
elseif m.kind == 'detected' then
m.watching = true
if not bFoundryDetectTick then bFoundryDetectTick = true Event_RelativeTimer('foundry_DetectTick', 'b', 1.0) end
elseif m.kind == 'arrived' then
m.watching = true                -- its path order or drop watches it
elseif m.kind == 'alerted' then
m.watching = true                -- 0.594: looked at twice a second (foundry_AlertTick)
if not Foundry_AiTarget then
foundry_Note('alerted: ' .. m.name .. ' needs Foundry Console 0.594 (Foundry_AiTarget), so it never happens')
elseif not bFoundryAlertTick then bFoundryAlertTick = true Event_RelativeTimer('foundry_AlertTick', 'b', 0.5) end
elseif m.kind == 'subdued' then
m.watching = true                -- 0.606: looked at twice a second (foundry_SubduedTick)
if not bFoundrySubduedTick then bFoundrySubduedTick = true Event_RelativeTimer('foundry_SubduedTick', 'b', 0.5) end
elseif m.kind == 'unboarded' then
m.watching = true                -- 0.593: the board order's own watch fires it (foundry_BoardOrderTick)
elseif m.kind == 'aboard' then
m.watching = true                -- 0.590: looked at twice a second (foundry_AboardTick)
if not bFoundryAboardTick then bFoundryAboardTick = true Event_RelativeTimer('foundry_AboardTick', 'b', 0.5) end
elseif m.kind == 'entered' then
-- 0.440: each of them watched once they're there (a wave's, later)
m.seen = m.seen or {}
local all = true
for j, a in ipairs(m.targets) do
if not m.seen[j] then
if Utility_DoesActorExist(a) then m.seen[j] = true Event_ActorInBoundary(m.cb, 'b', a, m.zone, true)
else all = false end
end
end
m.watching = all
elseif m.kind == 'boarded' then
m.watching = true
Event_AiInNamedVehicle(m.cb, 'b', 'player0', m.name, true)
elseif Utility_DoesActorExist(m.name) then
m.watching = true
if m.kind == 'alarm' then Event_AlarmUsed(m.cb, 'b', m.name, true)
elseif m.kind == 'seen' then Event_ActorInFocus(m.cb, 'b', m.name)
elseif m.kind == 'destroyed' then Event_ActorHitPointsLessThan(m.cb, 'b', m.name, 1)
elseif m.kind == 'killed' then
-- 0.526: as destroyed, but it counts only when the player hit them (below)
m.since = Foundry_PlayerHit and (Foundry_PlayerHit() or 0) or 0
m.faction = Ai_GetFaction(m.name)
Event_ActorHitPointsLessThan(m.cb, 'b', m.name, 1)
elseif m.kind == 'hostile' then Event_ActorIsHostileToward(m.cb, 'b', m.name, 'player0', true) end
end
end
end
end
function foundry_MomentHit(i, a)
local m = tFoundryMoments[i]
if not m or m.hit or bFoundryOver then return end
m.hit = true
if m.kind == 'entered' and a then
-- 0.579: who came in, where, on foot or aboard (The Crossroads' escape)
local who = tostring(foundry_Name(a))
local x, y, z = Actor_GetPosition(a)
local on = (foundry_StopAboard and foundry_StopAboard(a)) or nil
foundry_Note('entered: ' .. who .. ' entered ' .. tostring(m.zone) .. (x and (' at (' .. foundry_Tenths(x) .. ', ' .. foundry_Tenths(z) .. ')') or '')
             .. ', ' .. (on and ('aboard ' .. on) or 'on foot'))
end
if m.kind == 'killed' then
-- 0.526: whoever killed them fires the event; only the player's hits count
local who = m.name .. ' (' .. tostring(m.faction or 'faction unknown') .. ')'
if not Foundry_PlayerHit then
foundry_Note('killed: ' .. who .. ' died; not counted: needs Foundry Console (Foundry_PlayerHit) to tell who killed them')
return
end
if not Foundry_PlayerHit(m.name, m.since) then
foundry_Note('killed: ' .. who .. ' died, not by the player (no hit by the player or their vehicle on them): not counted')
return
end
foundry_Note('killed: ' .. who .. ' by the player (hit by the player or the vehicle they drive)')
end
if m.kind == 'destroyed' then
-- 0.580: what fired it (Crossroads: a bike made invincible was "destroyed"
-- long before anyone fought there): in the world or not, its health, where
local n = m.name
local ex = Utility_DoesActorExist(n)
local hp = ex and Actor_GetHitPoints and Actor_GetHitPoints(n)
local x, y, z = nil, nil, nil
if ex then x, y, z = Actor_GetPosition(n) end
foundry_Note('destroyed: ' .. n .. (ex and (' health ' .. foundry_Tenths(hp) .. (Actor_IsAlive(n) and ', alive' or ', dead')
             .. (x and (' at (' .. foundry_Tenths(x) .. ', ' .. foundry_Tenths(z) .. ')') or '')) or ' NOT in the world (removed or never there)')
             .. ((tFoundryInvincible and tFoundryInvincible[n]) and '; made invincible by the contract' or '')
             .. ', the player ' .. foundry_Tenths(ex and Utility_GetDistanceBetweenActors(n, 'player0')) .. ' m off')
end
foundry_Note('moment: ' .. m.kind .. ' ' .. (m.key or m.name))
foundry_Moment(m.kind, m.key or m.name)
end
function foundry_DetectTick()
bFoundryDetectTick = false
if bFoundryOver then return end
local waiting = false
for i, m in ipairs(tFoundryMoments) do
if m.kind == 'detected' and not m.hit then
waiting = true
if Actor_IsDetectedByFaction('player0', m.name) then foundry_MomentHit(i) end
end
end
if waiting then bFoundryDetectTick = true Event_RelativeTimer('foundry_DetectTick', 'b', 1.0) end
end

-- Actions (0.438): done to the world when their moment comes ("delay" later),
-- as retail's contracts do it.
function foundry_Actions(sWhen, sName)
foundry_Happened(sWhen, sName)
foundry_Gates(sWhen, sName)
for i, a in ipairs(tFoundryActions) do
if not a.given and a.when == sWhen and a.after == sName and foundry_AfterOk(a, 'action ' .. a.act) then foundry_Action(a) end
if a.untilWhen == sWhen and a.untilAfter == sName then a.stopped = true end
end
end
function foundry_ActionZone(playerActor, boundaryName)
for i, a in ipairs(tFoundryActions) do
if not a.given and a.when == 'zone' and a.zone == boundaryName and foundry_AfterOk(a, 'action ' .. a.act) then foundry_Action(a) end
if a.untilWhen == 'zone' and a.untilZone == boundaryName then a.stopped = true end
end
end
function foundry_At(a)
if a.target then
if not Utility_DoesActorExist(a.target) then return nil end
local x, y, z = Actor_GetPosition(a.target)
return x, y, z
end
return a.x, a.y, a.z
end
-- 0.579: a smoke action's next grenade (foundry_Action starts it; spaced by
-- its own timer), each pop logged: spawned or not, and why
function foundry_SmokeStep(a)
if bFoundryOver then return end
a.si = (a.si or 0) + 1
local p = a.pts[a.si]
if not p then return end
local name = a.sname .. '_' .. a.sn .. '_' .. a.si
local where = '(' .. foundry_Tenths(p[1]) .. ', ' .. foundry_Tenths(p[3]) .. ')'
local px, py, pz = Actor_GetPosition('player0')
local off = ''
if px then off = ', ' .. foundry_Tenths(foundry_Root((p[1] - px) * (p[1] - px) + (p[3] - pz) * (p[3] - pz))) .. ' m from the player' end
if not Foundry_SpawnTemplate then
foundry_Note('smoke: NOT popped ' .. a.si .. ' of ' .. table.getn(a.pts) .. ' at ' .. where .. ': no Foundry Console (Foundry_SpawnTemplate)')
elseif Foundry_SpawnTemplate(a.template, name, p[1], p[2] + 0.3, p[3]) then
foundry_Note('smoke: popped ' .. a.si .. ' of ' .. table.getn(a.pts) .. ' at ' .. where .. off .. ' (' .. a.template .. ' as ' .. name
             .. (Utility_DoesActorExist(name) and '' or ', not found by name after') .. ')')
else
foundry_Note('smoke: NOT popped ' .. a.si .. ' of ' .. table.getn(a.pts) .. ' at ' .. where .. ': ' .. a.template
             .. ' not loaded (Foundry_SpawnTemplate refused it)')
end
if a.pts[a.si + 1] then
if a.spacing > 0 then Event_RelativeTimer(a.scb, 'b', a.spacing) else foundry_SmokeStep(a) end
end
end
-- 0.580: a remove action's targets out of the world mid-contract, each logged
-- where and as what (a wreck, or alive); "unseen" ones go by Foundry_RemoveUnseen
-- once the player can't see them; with a "check_zone", that zone is looked at
-- once they've gone (each second, two minutes at most)
function foundry_RemoveNow(a)
a.rt = 0
for j, s in ipairs(a.targets) do
if not Utility_DoesActorExist(s) then
foundry_Note('remove: ' .. s .. ' not in the world (nothing to remove)')
else
local x, y, z = Actor_GetPosition(s)
local how = Actor_IsAlive(s) and 'alive' or 'wreck'
local where = ' at (' .. foundry_Tenths(x) .. ', ' .. foundry_Tenths(z) .. ') (' .. how .. ')'
if how == 'alive' then
if Ai_CommandClearAll then Ai_CommandClearAll(s) end
end
if a.unseen and Foundry_RemoveUnseen and Foundry_RemoveUnseen(s, a.near, a.far, a.most) then
foundry_Note('remove: ' .. s .. ' to go once the player cannot see it' .. where .. ' (within ' .. a.near
             .. ' m, or ' .. a.far .. ' m in sight, it waits' .. (a.most > 0 and ('; ' .. a.most .. ' s at most') or '') .. ')')
else
local n = foundry_RemoveCrew(s)
Objective_Remove(s) Actor_Remove(s)
foundry_Note('remove: ' .. s .. ' removed' .. where .. (n > 0 and (', its crew of ' .. n .. ' with it') or '')
             .. ((a.unseen and not Foundry_RemoveUnseen) and ' (no Foundry Console plugin to wait until unseen: now)' or ''))
end
end
end
if a.czone then foundry_RemoveCheck(a) end
end
function foundry_InPoly(p, x, z)
local inside, j = false, table.getn(p)
for i = 1, table.getn(p) do
local xi, zi, xj, zj = p[i][1], p[i][2], p[j][1], p[j][2]
if ((zi > z) ~= (zj > z)) and (x < (xj - xi) * (z - zi) / (zj - zi) + xi) then inside = not inside end
j = i
end
return inside
end
function foundry_RemoveCheck(a)
if bFoundryOver then return end
local left = 0
for j, s in ipairs(a.targets) do
if Utility_DoesActorExist(s) then left = left + 1 end
end
if left > 0 and a.rt < 120 then
a.rt = a.rt + 1
Event_RelativeTimer(a.ccb, 'b', 1.0)
return
end
local inz = {}
for j, s in ipairs(a.cands) do
if Utility_DoesActorExist(s) then
local x, y, z = Actor_GetPosition(s)
local hit = false
if table.getn(a.cpoly) > 2 then hit = x and foundry_InPoly(a.cpoly, x, z)
else hit = foundry_InZone(s, a.czone) end
if hit then table.insert(inz, s .. ' (' .. (Actor_IsAlive(s) and 'alive' or 'wreck') .. ')') end
end
end
local still = left > 0 and ('; ' .. left .. ' of its targets still not gone after 120 s') or ''
if table.getn(inz) == 0 then
foundry_Note('remove: zone ' .. a.czone .. ' clear (none of ' .. table.getn(a.cands)
             .. ' named objects in it; traffic and unnamed wrecks not looked at)' .. still)
else
foundry_Note('remove: zone ' .. a.czone .. ' NOT clear: ' .. table.concat(inz, ', ') .. still)
end
end
function foundry_Action(a)
if a.delay and not a.due then
if not a.waiting then a.waiting = true Event_RelativeTimer(a.cb, 'b', a.delay) end
return
end
if foundry_Unless(a, 'action ' .. a.act) then a.given = true return end
a.given = true
if bFoundryOver then return end
foundry_Note('action ' .. a.act)
if a.act == 'spawner' then
-- troop buildings: on, off, on alert (danger) or calm (normal), reset; what they send out
for j, b in ipairs(a.targets) do
if a.state == 'on' then Building_SpawnerEnable(b, true)
elseif a.state == 'off' then Building_SpawnerEnable(b, false)
elseif a.state == 'reset' then Building_SpawnerReset(b)
elseif a.state then Building_SpawnerSetAlertState(b, a.state) end
if a.template then Building_SpawnerSetSpawnType(b, 'a', a.template) end
end
elseif a.act == 'alarm' then
for j, b in ipairs(a.targets) do Building_AlarmSetAlarmActive(b) end
elseif a.act == 'smoke' then
a.si, a.sn = 0, (a.sn or 0) + 1
foundry_SmokeStep(a)
elseif a.act == 'remove' then
foundry_RemoveNow(a)
elseif a.act == 'airstrike' or a.act == 'flyby' then
local x, y, z = foundry_At(a)
if not x then return end
if a.act == 'airstrike' then
-- 0.487: nobody's fault: explosions within 150 m for 45 s
foundry_StrikeZone(x, z, 150, 45, false, 'airstrike')
foundry_StrikeNear(x, z, 'airstrike')
Mission_SpawnAirstrike(a.template, x, y, z, a.yaw)
else Mission_SpawnAirplaneFlyby(a.plane, x, y + a.height, z, a.yaw) end
elseif a.act == 'traffic' then
for j, sZone in ipairs(a.zones) do
if a.on ~= nil then Traffic_SetZoneEnabled(sZone, a.on) end
if a.density then Traffic_SetZoneDensity(sZone, a.density) end
for k, t in ipairs(a.spawn) do Traffic_AddZoneSpawner(sZone, t) end
end
for j, sPath in ipairs(a.paths) do Traffic_SetPathEnabled(sPath, a.on ~= false) end
elseif a.act == 'pay' then
Player_AdjustMoney(a.amount)
elseif a.act == 'mail' then
Mail_Post(a.mail)
elseif a.act == 'relation' then
if not a.keep and not a.old then a.old = Faction_GetRelation(a.fa, a.fb) end
Faction_SetRelation(a.fa, a.fb, a.value)
bFoundryRelations = bFoundryRelations or not a.keep
elseif a.act == 'mood' then
Faction_ModifyRelation(a.faction, HERO_FACTION, a.amount)
elseif a.act == 'invincible' then
tFoundryInvincible = tFoundryInvincible or {}
for j, t in ipairs(a.targets) do
tFoundryInvincible[t] = a.on and true or nil
if Utility_DoesActorExist(t) then Actor_SetInvincible(t, a.on)
else foundry_Note('invincible: ' .. t .. ' not in the world yet: NOT made ' .. (a.on and 'invincible' or 'mortal')) end
end
elseif a.act == 'lock' then
-- 0.580: the player kept out of a vehicle (retail's 'prokat': the player's model), or let in
for j, t in ipairs(a.targets) do
if Utility_DoesActorExist(t) then
ActorVehicle_Lock(t, a.on and 'prokat' or 'none')
foundry_Note('lock: ' .. t .. (a.on and ' locked: the player cannot get in' or ' unlocked'))
else foundry_Note('lock: ' .. t .. ' not in the world') end
end
elseif a.act == 'horn' then foundry_HornStart(a)
elseif a.act == 'zones' then
for j, z in ipairs(a.zones) do
Boundary_Enable(z, a.on)
foundry_ZoneNote(z, a.on and 'on' or 'off', a.on and a.restore)
-- 0.503: the player going in and out logged while it's on
if a.on then
if a.restore then tFoundryZonesOn[z] = true end
if not tFoundryZoneAt[z] then tFoundryZoneAt[z] = 'out' Event_ActorInBoundary('foundry_ZoneIn', 'b', 'player0', z, true) end
else
tFoundryZonesOn[z], tFoundryZoneAt[z] = nil, nil
end
end
if a.on and a.faction and not tFoundryTrespass[a.faction] then
tFoundryTrespass[a.faction] = 0
Event_ActorSpottedTrespassing('foundry_ZoneTrespass', 'b', 'player0', a.faction, TRUE)
end
-- 0.509: guarded ground (foundry_GuardTick)
for j, z in ipairs(a.zones) do
if a.on and a.guard then
if not tFoundryGuarded[z] then
tFoundryGuarded[z] = { a = a, phase = 'idle', t = 0, out = 0, attacking = {} }
foundry_Note('trespass: ' .. z .. ' guarded by ' .. foundry_GuardWho(a) .. ', warned when seen inside, '
             .. a.gwarn .. ' s to leave, then attacked while inside; stood down ' .. a.gcalm .. ' s after he leaves')
end
elseif not a.on and tFoundryGuarded[z] then
foundry_GuardStandDown(z, tFoundryGuarded[z], 'the zone switched off')
tFoundryGuarded[z] = nil
end
end
if a.on and a.guard and not bFoundryGuardTick then bFoundryGuardTick = true Event_RelativeTimer('foundry_GuardTick', 'b', 1.0) end
elseif a.act == 'jammer' then
Mission_EnableGlobalGpsJammer(a.on)
if a.on then bFoundryJammer = true end
elseif a.act == 'shop' then
Shop_SetShopLocked(not a.on)
elseif a.act == 'time' then
foundry_AddTime(a.seconds)
elseif a.act == 'complete' then
foundry_Complete(a.obj)
elseif a.act == 'lose' then
foundry_LoseBonus(a.obj)
elseif a.act == 'popup' then
Utility_MessageBox(Utility_GetStringById(a.ttl), Utility_GetStringById(a.txt), true)
elseif a.act == 'damage' then
for j, t in ipairs(a.targets) do
if Utility_DoesActorExist(t) and Actor_IsAlive(t) then
if a.hp then Actor_SetHitPoints(t, a.hp)
else Actor_SetHitPoints(t, Actor_GetHitPoints(t) * (100 - a.lose) / 100) end
end
end
elseif a.act == 'drop' then
-- retail's APCDrop: along its path, a helicopter lands; then its riders get out
if not Utility_DoesActorExist(a.vehicle) or not Actor_IsAlive(a.vehicle) then
foundry_Note('drop: ' .. a.vehicle .. (Utility_DoesActorExist(a.vehicle) and ' is dead' or ' is not in the world') .. ', no drop')
return
end
Ai_CommandClearAll(a.vehicle)
local h = Ai_CommandQueue(a.vehicle, 'PathMove', a.path, a.speed, 'oneway', 'closestnode', 'hiPri')
foundry_DriveStart(a.vehicle, h, 'drop along ' .. a.path, a.anchor)
if a.crews then foundry_CrewHunt(a.vehicle, a.crews[1], nil, 'drop') end
if a.attack then foundry_GunHunt(a.vehicle, 'player0', 'drop', a) end      -- 0.606
-- 0.522: watched for a stall (foundry_DropWatch), and its riders kept awake too
if tFoundryDrives[a.vehicle] then tFoundryDrives[a.vehicle].drop = a end
for j, r in pairs(ActorVehicle_GetRiderList(a.vehicle, true, true, true) or {}) do
if Utility_DoesActorExist(r) then Utility_SetSporeAllowHibernation(r, false) end
end
-- 0.517: its riders count for the squad from now (killed aboard, they count as down)
if a.dsq then
for j, r in pairs(ActorVehicle_GetRiderList(a.vehicle, false, false, true) or {}) do foundry_Join(a.dsq[1], a.dsq[2], r, 'aboard ' .. a.vehicle, true) end
foundry_RosterStart()
end
if Actor_GetType(a.vehicle) == 'TYPE_VEHICLE_HELICOPTER_GENERAL' then
h = Ai_CommandQueue(a.vehicle, 'Land', 'touchdown', 'hiPri')
Ai_CommandQueue(a.vehicle, 'Wait', 3.0, 'hiPri')
end
if h then Event_AiCommandStatus(a.dcb, 'b', a.vehicle, h, 3) end
elseif a.act == 'spawn' then
a.made = 0
foundry_SpawnStep(a)
elseif a.act == 'clear' then
foundry_Clear(a)
elseif a.act == 'pursue' then
foundry_Pursue(a)
elseif a.act == 'drive_test' then
foundry_DriveTest(a)
end
end
-- 0.471: a squad's survivors removed quietly ("clear"): no death events (the
-- watchers skip them), none within "beyond" metres of the player, nor in
-- front of them within "view" metres (Actor_IsFacing); those are tried again
-- every "retry" seconds until gone or the contract is over.
tFoundryCleared = tFoundryCleared or {}
function foundry_Clear(a)
if bFoundryOver then return end
local seen, left, gone = {}, 0, 0
local all = {}
for j, m in ipairs(a.members) do table.insert(all, m) end
for j, s in ipairs(a.squads) do
local t = Squad_GetAllActors and Squad_GetAllActors(s[1], s[2])
if type(t) == 'table' then for i, m in t do table.insert(all, m) end end
end
for j, m in ipairs(all) do
if Utility_DoesActorExist(m) and Actor_IsAlive(m) then
local id = Utility_GetActorAsInt(m)
if not seen[id] then
seen[id] = true
local d = Utility_GetDistanceBetweenActors(m, 'player0') or 0
if d < a.beyond or (a.view > 0 and d < a.view and Actor_IsFacing('player0', m)) then
left = left + 1
else
tFoundryCleared[id] = true
Objective_Remove(m)
Actor_Remove(m)
gone = gone + 1
end
end
end
end
foundry_Note('clear: ' .. gone .. ' removed, ' .. left .. ' in view or near')
if left > 0 and a.retry > 0 then Event_RelativeTimer(a.ccb, 'b', a.retry) end
end
-- A drop's vehicle is down: its riders get out (and attack), and it has arrived.
-- 0.440: a bonus objective lost (a fail condition with "bonus", or a "lose" event);
-- one not shown yet never will be.
function foundry_LoseBonus(sName)
for i, o in ipairs(tFoundryBonus) do
if o.name == sName and not o.done then
o.done, o.lost, o.wasLost = true, true, true
foundry_Note(o.name .. ' lost')
if tFoundryActive[o.name] then
if o.hud then HUD_RemoveTrayDisplay(o.hud) o.hud = nil end
util_ObjMsgPrint{ sMsg = o.text, sType = 'BON_OBJ_FAIL', vIdx = 2, sObjective = o.name }
foundry_Unmark(o)
end
end
end
end
-- 0.527: an objective lost (its target killed, its escort lost, its morale
-- gone): a bonus one loses only the bonus (PA 2's second aid truck and Tunnel
-- Rat's hostage escort cancelled the contract); a main one fails it.
function foundry_ObjLost(o, why, sFail)
if not o.bonus then foundry_Fail(sFail or o.lost) return end
if o.done or bFoundryOver then return end
o.done, o.lost, o.wasLost = true, true, true
foundry_Note(o.name .. ' lost: ' .. why .. ' (bonus, not a fail)')
if o.hud then HUD_RemoveTrayDisplay(o.hud) o.hud = nil end
util_ObjMsgPrint{ sMsg = o.text, sType = 'BON_OBJ_FAIL', vIdx = 2, sObjective = o.name }
foundry_Unmark(o)
end
-- the name of the target of o that is actor number id (else the number)
function foundry_TargetName(o, id)
for j, a in ipairs(o.targets or {}) do if Utility_GetActorAsInt(a) == id then return a end end
if o.vehicle and Utility_GetActorAsInt(o.vehicle) == id then return o.vehicle end
return tostring(id)
end
-- A fail condition happened: the contract fails, or (0.440, "bonus") a bonus is lost.
-- 0.586 (Air Superiority: where the Apache went down): who a fail condition
-- lost, killed or destroyed, and where, said before it fails the contract
function foundry_DiedAt(f, aActor)
if not f or f.off or bFoundryOver then return end
local n = foundry_Name(aActor)
local x, y, z = nil, nil, nil
if Utility_DoesActorExist(aActor) then x, y, z = Actor_GetPosition(aActor) end
local ty = Utility_DoesActorExist(aActor) and Actor_GetType and Actor_GetType(aActor)
local how = 'destroyed'
if ty == 'TYPE_VEHICLE_HUMAN_GENERAL' then how = 'killed' end
local px, py, pz = Actor_GetPosition('player0')
local d = (x and px) and foundry_Root((x - px) * (x - px) + (z - pz) * (z - pz))
foundry_Note('fail condition ' .. f.kind .. ': ' .. tostring(n) .. ' ' .. how
             .. (x and (' at (' .. foundry_Tenths(x) .. ', ' .. foundry_Tenths(z) .. '), ' .. foundry_Tenths(y) .. ' m up') or ' (where not known: gone from the world)')
             .. (d and (', the player ' .. foundry_Tenths(d) .. ' m off') or ''))
end
function foundry_FailCond(f)
if not f or f.off or bFoundryOver then return end
if f.lose then
f.off = true
if f.hud then HUD_RemoveTrayDisplay(f.hud) f.hud = nil end
foundry_LoseBonus(f.lose)
else
foundry_Fail(f.reason)
end
end
-- Casualties (0.440): one of the kinds died; more than "most" fails.
function foundry_CasualtyHit(i, n)
local f = tFoundryFail[i]
if not f or not f.armed or f.off or bFoundryOver then return end
f.got = (f.got or 0) + (n or 1)
foundry_Note('casualties: ' .. f.got .. ' of ' .. f.most .. ' allowed')
util_ObjMsgPrint{ sMsg = Utility_StringFormat(Utility_GetStringById(f.count), f.got, f.most), sType = 'GENERAL' }
if f.got > f.most then
for e, h in ipairs(f.events or {}) do Event_CancelEvent(h) end
foundry_FailCond(f)
end
end
-- Every marker an objective put up, taken down.
function foundry_Unmark(o)
Objective_Remove(o.name)
mission_RemoveObjective(o.name)
foundry_RemoveParts(o)
end
-- An "either" objective's other one, done first (0.440): dropped, unpaid.
function foundry_Drop(o)
o.done, o.dropped = true, true
foundry_Note(o.name .. ' dropped')
if o.hud then HUD_RemoveTrayDisplay(o.hud) o.hud = nil end
if o.barOn then o.barOn = false foundry_TrayOff(o.name) end
foundry_Unmark(o)
end
-- "complete" (0.440): an objective done now; one not started yet is done as it starts.
function foundry_Complete(sName)
for k, tList in ipairs({ tFoundryObjectives, tFoundryBonus }) do
for i, o in ipairs(tList) do
if o.name == sName and not o.done then
if tFoundryActive[o.name] then
if o.hud then HUD_RemoveTrayDisplay(o.hud) o.hud = nil end
foundry_Done(o)
else
o.skip = true
foundry_Note(o.name .. ' will be done as it starts')
end
end
end
end
end
-- "time" (0.440): seconds added to the running clocks.
function foundry_AddTime(s)
for k, o in ipairs({ tFoundryTimer or {}, tFoundryFast or {} }) do
if o.hud then
local d = HUD_GetTrayDisplay(o.hud)
if d and d[1] and d[1].nStart then d[1].nStart = d[1].nStart + s end
if o.seconds then o.seconds = o.seconds + s end
foundry_Note('clock ' .. (o.name or o.kind or '') .. ' ' .. s .. ' s')
end
end
end
-- However the contract ends: relations it set put back, the jammer off.
function foundry_RestoreWorld()
if bFoundryRelations then
for i, a in ipairs(tFoundryActions) do
if a.act == 'relation' and a.old then Faction_SetRelation(a.fa, a.fb, a.old) a.old = nil end
end
bFoundryRelations = false
end
if bFoundryJammer then Mission_EnableGlobalGpsJammer(false) bFoundryJammer = false end
-- 0.503: zones the contract switched on, off again
for z, on in pairs(tFoundryZonesOn) do
Boundary_Enable(z, false)
foundry_ZoneNote(z, 'off (contract over)', false)
end
tFoundryZonesOn, tFoundryZoneAt = {}, {}
end
-- 0.503: a zone switched on or off: its owner and kind (Boundary_GetProperties)
-- and whether the game still counts the player inside it (Boundary_GetEnclosingBoundaries)
tFoundryZonesOn, tFoundryZoneAt, tFoundryTrespass = tFoundryZonesOn or {}, tFoundryZoneAt or {}, tFoundryTrespass or {}
function foundry_ZoneNote(z, what, restore)
local p = Boundary_GetProperties and Boundary_GetProperties(z)
local kind = ''
if type(p) == 'table' then kind = ' (' .. tostring(p.sType) .. ', ' .. tostring(p.sFaction) .. ')' end
local inside = 'no'
local t = Boundary_GetEnclosingBoundaries and Boundary_GetEnclosingBoundaries('player0')
if type(t) == 'table' then
for i, b in pairs(t) do
local bp = Boundary_GetProperties(b)
if b == z or (type(bp) == 'table' and bp.sName == z) then inside = 'yes' end
end
end
foundry_Note('zone ' .. z .. ' ' .. what .. kind .. (restore and ', off again when the contract ends' or '')
             .. '; the game counts the player inside it: ' .. inside)
end
function foundry_ZoneIn(aActor, z)
if tFoundryZoneAt[z] ~= 'out' or bFoundryOver then return end
tFoundryZoneAt[z] = 'in'
foundry_Note('player entered ' .. tostring(z))
Event_ActorInBoundary('foundry_ZoneOut', 'b', 'player0', z, false)
end
function foundry_ZoneOut(aActor, z)
if tFoundryZoneAt[z] ~= 'in' or bFoundryOver then return end
tFoundryZoneAt[z] = 'out'
foundry_Note('player left ' .. tostring(z))
Event_ActorInBoundary('foundry_ZoneIn', 'b', 'player0', z, true)
end
-- 0.511: vehicles following park round the target (The Exchange: the PIJ
-- escort's jeeps and bikes circled the player, then were lost). Each one
-- follows at its own distance across the ring (retail's follow takes one:
-- follow.lua's nDistance); within that of the target with the target under
-- 2 m/s it parks (Ai_CommandClearAll, Ai_Anchor 3 m where it stands) until the
-- target is "resume" m off. Kept awake; a follow that stalls far behind is
-- given again, as is one when the player gets in or out of a vehicle; past
-- "catch" m it's put on the target's own route (where it was 60 to 120 m back,
-- a road it drove) and follows from there. Every change logged with its cause.
-- 0.527: a catch-up is checked 1 s on; one that didn't hold (back where it
-- was) waits 5, 10, 20 s before the next, put nearer (40 to 80, then 25 to
-- 60 m back), and after 4 there are none. A car's Actor_SetPosition moves its
-- actor, not its physics body (vtable +0x98 gives none for it), so a driven
-- one may spring back. Coming in fast it parks sooner, and resumes only once
-- the target is 10 m further than where it parked.
tFoundryFollows = tFoundryFollows or {}
tFoundryCrumbs = tFoundryCrumbs or {}
function foundry_FollowStart(o, v, j)
local ty = Actor_GetType(v)
if not ty or tFoundryNotDriven[ty] or ty == 'TYPE_VEHICLE_HELICOPTER_GENERAL'
   or ty == 'TYPE_VEHICLE_AIRPLANE_GENERAL' then return false end
local n = o.nmembers or 1
local dist = o.ring1
if n > 1 then dist = o.ring1 + (o.ring2 - o.ring1) * (j - 1) / (n - 1) end
Utility_SetSporeAllowHibernation(v, false)
Ai_Unanchor(v)
Ai_CommandDefault(v, 'Follow', o.target, dist, 'medPri')
local x, y, z = Actor_GetPosition(v)
tFoundryFollows[v] = { o = o, t = o.target, dist = dist, state = 'following', lx = x, lz = z, still = 0,
                       pveh = foundry_FollowVehicle(o.target), mark = o.mark }
if not o.trail then
foundry_Note('follow: ' .. v .. ' following ' .. o.target .. ' at ' .. foundry_Tenths(dist) .. ' m (' .. tostring(ty)
             .. '; parks there when ' .. o.target .. ' is under 2 m/s, resumes past ' .. o.resume .. ' m'
             .. (o.catch > 0 and (', brought up from ' .. o.catch .. ' m behind') or '') .. ')')
end
if o.trail then foundry_TrailStart(v, tFoundryFollows[v]) end
if not bFoundryFollowTick then bFoundryFollowTick = true Event_RelativeTimer('foundry_FollowTick', 'b', 1.0) end
if not bFoundryApproachTick then bFoundryApproachTick = true Event_RelativeTimer('foundry_ApproachTick', 'b', 0.25) end
return true
end
-- 'foot', or the player's vehicle as a number (Utility_GetActorsVehicle gives
-- the player himself on foot, as retail's checks read it)
function foundry_FollowVehicle(t)
if t ~= 'player0' or not Utility_GetActorsVehicle then return '' end
local v = Utility_GetActorAsInt(Utility_GetActorsVehicle('player0'))
if not v or v == Utility_GetActorAsInt(Utility_GetActor('player0')) then return 'foot' end
return tostring(v)
end
function foundry_FollowDist(x, z, x2, z2)
if not (x and x2) then return 0 end
return foundry_Root((x - x2) * (x - x2) + (z - z2) * (z - z2))
end
function foundry_FollowGo(v, f, why)
f.ux, f.uz, f.tier, f.bx, f.bz = nil, nil, nil, nil, nil
Ai_Unanchor(v)
Ai_CommandClearAll(v)
Ai_CommandDefault(v, 'Follow', f.t, f.dist, 'medPri')
f.state, f.still = 'following', 0
foundry_Note('follow: ' .. v .. ' ' .. why)
if f.tr then foundry_TrailStart(v, f) end
end
-- the target's route: where it was each 2 s (the last 90), and its speed,
-- kept by its own 1 s timer (0.512: a pursuit's too)
function foundry_CrumbsFor(t)
if not tFoundryCrumbs[t] then tFoundryCrumbs[t] = { pts = {}, age = 1, speed = 0 } end
if not bFoundryCrumbTick then bFoundryCrumbTick = true Event_RelativeTimer('foundry_CrumbTick', 'b', 1.0) end
end
function foundry_CrumbTick()
foundry_FollowCrumbs()
if bFoundryOver then bFoundryCrumbTick = false else Event_RelativeTimer('foundry_CrumbTick', 'b', 1.0) end
end
-- the newest point of t's route from lo to hi m back from where t is
function foundry_CrumbBack(t, lo, hi)
local c = tFoundryCrumbs[t]
if not c or not Utility_DoesActorExist(t) then return nil end
local tx, ty, tz = Actor_GetPosition(t)
for k = table.getn(c.pts), 1, -1 do
local q = c.pts[k]
local qd = foundry_FollowDist(q[1], q[3], tx, tz)
if qd >= lo and qd <= hi then return q, qd end
end
return nil
end
function foundry_FollowCrumbs()
for t, c in pairs(tFoundryCrumbs) do
local x, y, z = Actor_GetPosition(t)
if x then
local last = c.pts[table.getn(c.pts)]
c.speed = last and foundry_FollowDist(x, z, last[1], last[3]) / c.age or 0
c.age = c.age + 1
if not last or c.age >= 2 then
table.insert(c.pts, { x, y, z })
if table.getn(c.pts) > 90 then table.remove(c.pts, 1) end
c.age = 1
end
end
end
end
-- 0.578: the approach (Lifeline's aid truck: the engine's Follow drives at
-- the target flat out, so a following vehicle didn't slow, ran into the
-- player or drove round him before it was parked, a second on). Inside 3x
-- the ring's outer radius, with the target under 4 m/s, the Follow gives way
-- to MoveToActor (retail's speed factor and arrival radius, as its scripts
-- give it: 0.75, 10) to the order's marker, kept behind the target: back
-- along its route (its newest point 8 to 60 m back), or on the side the
-- vehicle comes from if it hasn't moved. The speed factor is what it can
-- still stop from by its ring braking at 3 m/s2 (1, 0.8, 0.6, 0.45, 0.3 of
-- 15 m/s); every 0.25 s it's looked at, and parked (orders cleared, anchored
-- 3 m) at its ring less what it still needs to brake, or at once if it's ever
-- too close. The target moving off again (4 m/s over a second) hands it back
-- to Follow.
function foundry_ApproachStart(v, f, d, tspeed)
f.state, f.slowat, f.mind, f.tier = 'approach', d, d, nil
Ai_CommandDefault(v, 'Wait', 'loPri')       -- no Follow to fall back on when the move ends
local m = f.mark and Utility_DoesActorExist(f.mark)
foundry_Note('follow: ' .. v .. ' slowing at ' .. foundry_Tenths(d) .. ' m from ' .. f.t .. ' (' .. f.t .. ' at '
             .. foundry_Tenths(tspeed) .. ' m/s): MoveToActor ' .. (m and ('its marker, kept behind ' .. f.t) or (f.t .. ' (no marker)'))
             .. ', stopping at ' .. foundry_Tenths(f.dist) .. ' m')
foundry_ApproachDrive(v, f, d)
end
-- where behind the target its marker goes: (ux, uz) a unit step back from it
function foundry_ApproachBehind(v, f)
local tx, ty, tz = Actor_GetPosition(f.t)
local q = foundry_CrumbBack(f.t, 8, 60)
local x, y, z = Actor_GetPosition(v)
local bx, bz = x, z
if q then bx, bz = q[1], q[3] end
local l = foundry_FollowDist(bx, bz, tx, tz)
if l < 0.5 then return tx, ty, tz, 0, 0 end
return tx, ty, tz, (bx - tx) / l, (bz - tz) / l
end
function foundry_ApproachDrive(v, f, d)
local tx, ty, tz, ux, uz = foundry_ApproachBehind(v, f)
f.ux, f.uz = ux, uz
local r1 = f.o.ring1
local bx, bz = tx + ux * r1, tz + uz * r1
-- the speed it can still stop from by its ring, braking gently (3 m/s2):
-- sqrt(2 a L), as a share of 15 m/s, in steps
local L = d - f.dist
if L < 0 then L = 0 end
local want = foundry_Root(6 * L) / 15
local tier = 0.3
if want >= 1 then tier = 1.0 elseif want >= 0.8 then tier = 0.8 elseif want >= 0.6 then tier = 0.6
elseif want >= 0.45 then tier = 0.45 end
local moved = not f.bx or foundry_FollowDist(bx, bz, f.bx, f.bz) > 4
if tier == f.tier and not moved then return end
local m = f.mark and Utility_DoesActorExist(f.mark)
local to, r = f.t, f.dist
if m then
Actor_SetPosition(f.mark, bx, ty, bz)
to, r = f.mark, f.dist - r1 + 3
end
Ai_CommandClearAll(v)
Ai_Command(v, 'MoveToActor', to, tier, r, 'hiPri')
if f.tier and tier ~= f.tier then
foundry_Note('follow: ' .. v .. ' slower, ' .. foundry_Tenths(d) .. ' m from ' .. f.t .. ': speed ' .. tier)
end
f.tier, f.bx, f.bz = tier, bx, bz
end
-- 0.595: parked is stopped (The Exchange, user: the motorcycles drove round
-- and round near him, the technical back and forth). Two causes, read from the
-- game's code: Ai_CommandClearAll empties the queue only, so a Follow default
-- went on under it; and an anchor over 1 m (it was 3) has the AI drive back to
-- it (0x6B150), so a vehicle that rolled on 4 m turned round for it. Now no
-- Follow under it, and an anchor of 0, as retail's roadblocks: that puts its
-- move, tactical, cover and operate behaviours at 0 and never calls it back
-- (0x678E0). Its attack stays, for its guns; not seen to drive (0x758E0).
-- Ai_Unanchor puts them back: every way out of a follow has it.
function foundry_FollowHold(v, f)
Ai_CommandClearAll(v)
Ai_CommandDefault(v, 'Wait', 'loPri')
Ai_Anchor(v, 0)
Ai_Command(v, 'Wait', 'hiPri')
f.px, f.pz, f.pt = nil, nil, 0
end
tFoundryActing = { [0] = 'nothing', [1] = 'nothing', [2] = 'Wait', [4] = 'a move', [5] = 'TacticalMove', [6] = 'a place', [7] = 'an enemy',
                   [8] = 'Operate or someone watched', [9] = 'TakeCover', [11] = 'Patrol', [12] = 'Follow', [16] = 'Exit' }
-- each second while parked: once it stands (or 15 s on), over 2 m from there
-- is said, at most every 10 s, 40 lines a contract, and it's held again
function foundry_ParkWatch(v, f, x, z, d, vs)
f.pt = (f.pt or 0) + 1
if not f.px then
if vs < 0.5 or f.pt >= 15 then f.px, f.pz = x, z end
return
end
local moved = foundry_FollowDist(x, z, f.px, f.pz)
if moved <= 2 or (f.psaid and f.pt < f.psaid) then return end
iFoundryParkSaid = (iFoundryParkSaid or 0) + 1
if iFoundryParkSaid <= 40 then
local act = 'unknown (no Foundry Console 0.594)'
if Foundry_AiTarget then
local level, kind, on, grudge, who = Foundry_AiTarget(v)
if level then act = (tFoundryActing[kind] or 'type') .. ' (' .. tostring(kind) .. '), target ' .. tostring(who) .. ', alert ' .. tostring(level)
else act = 'none (no AI)' end
end
foundry_Note('follow: ' .. v .. ' parked but moved ' .. foundry_Tenths(moved) .. ' m, at ' .. foundry_Tenths(vs) .. ' m/s, '
             .. foundry_Tenths(d) .. ' m from ' .. f.t .. ' (its AI on: ' .. act .. '); held again where it is')
end
foundry_FollowHold(v, f)
f.psaid = 10
end
-- a contract over, or cancelled: whoever is parked may move again
function foundry_FollowsOff()
for v, f in pairs(tFoundryFollows) do
if f.state == 'parked' and Utility_DoesActorExist(v) and Actor_IsAlive(v) then Ai_Unanchor(v) end
end
end
function foundry_ApproachPark(v, f, d, why)
foundry_FollowHold(v, f)
local x, y, z = Actor_GetPosition(v)
local tx, ty, tz = Actor_GetPosition(f.t)
local behind = d
if f.ux and (f.ux ~= 0 or f.uz ~= 0) then behind = (x - tx) * f.ux + (z - tz) * f.uz end
f.state, f.parkd, f.chase = 'parked', d, nil
foundry_Note('follow: ' .. v .. ' slowing at ' .. foundry_Tenths(f.slowat) .. ' m, stopped at ' .. foundry_Tenths(d)
             .. ' m from ' .. f.t .. ', ' .. foundry_Tenths(behind) .. ' m behind (' .. why .. '; nearest '
             .. foundry_Tenths(f.mind) .. ' m)')
end
-- 0.592 "trail" (Lifeline's second aid truck ran into the player, or drove
-- off in odd directions: the engine's Follow aims at him and picks its own
-- road, and the approach above only begins with him under 4 m/s). The
-- vehicle keeps to the route the target itself took: its points, 3 m apart,
-- from the vehicle up to the target, dropped as it passes them, cut where
-- the target comes back over them. It drives (MoveToActor) to the order's
-- marker, at most 20 m or 3 s ahead of it on that route and never nearer
-- the target than the gap, at no more than the speed it can stop from
-- (3 m/s2, half a second to react) before the gap, whatever the target's
-- speed; slower where the route bends. Stopped (orders cleared, anchored)
-- when it's there, when the target comes back toward it, or when it couldn't
-- stop short of 8 m; off again once the route is the gap + 6 m long and the
-- target isn't coming its way.
function foundry_TrailStart(v, f)
local gap = f.o.trail
f.dist = gap
f.tr = { pts = {}, gap = gap, say = 0, drive = 0, full = (f.tr and f.tr.full) or 15 }
f.state = 'trail'
Ai_CommandDefault(v, 'Wait', 'loPri')       -- no Follow under it to aim at the target
local x, y, z = Actor_GetPosition(v)
local tx, ty, tz = Actor_GetPosition(f.t)
-- the coarse route (a point each 2 s) from its point nearest the vehicle on
local c = tFoundryCrumbs[f.t]
local best, bd = nil, 30
if c then
for k = 1, table.getn(c.pts) do
local m = foundry_FollowDist(x, z, c.pts[k][1], c.pts[k][3])
if m <= bd then best, bd = k, m end
end
end
if best then
for k = best, table.getn(c.pts) do foundry_TrailAdd(f.tr, c.pts[k][1], c.pts[k][2], c.pts[k][3]) end
end
foundry_TrailAdd(f.tr, tx, ty, tz)
foundry_Note('follow: ' .. v .. ' keeps to the route ' .. f.t .. ' takes, ' .. foundry_Tenths(gap) .. ' m behind ('
             .. table.getn(f.tr.pts) .. ' points of it, ' .. foundry_Tenths(foundry_FollowDist(x, z, tx, tz)) .. ' m off'
             .. ((f.mark and Utility_DoesActorExist(f.mark)) and '' or '; NO marker: it drives at ' .. f.t) .. ')')
end
function foundry_TrailAdd(r, x, y, z)
local n = table.getn(r.pts)
local l = 0
if n > 0 then l = foundry_FollowDist(x, z, r.pts[n][1], r.pts[n][3]) end
if n > 0 and l < 3 then return end
-- back over his own route (within 12 m of a point over 30 m of it ago): what's between is cut
local along = l
for k = n, 1, -1 do
if along > 30 and foundry_FollowNear(x, z, r.pts[k][1], r.pts[k][3], 12) then
while table.getn(r.pts) > k do table.remove(r.pts) end
n = k
l = foundry_FollowDist(x, z, r.pts[n][1], r.pts[n][3])
break
end
along = along + r.pts[k].l
end
local q = { x, y, z }
q.l = l
table.insert(r.pts, q)
if table.getn(r.pts) > 400 then table.remove(r.pts, 1) end
end
function foundry_FollowNear(x, z, x2, z2, m)
return (x - x2) * (x - x2) + (z - z2) * (z - z2) <= m * m
end
function foundry_TrailHold(v, f, why, d, vs, ts)
local r = f.tr
foundry_FollowHold(v, f)
r.tier, r.off, r.drive = nil, 0, 0
local x, y, z = Actor_GetPosition(v)
r.stop = vs > 2 and { x, z, vs, 0 } or nil
f.state, f.parkd = 'parked', d
foundry_Note('follow: ' .. v .. ' stopping, ' .. foundry_Tenths(d) .. ' m from ' .. f.t .. ' (' .. why .. '; it at '
             .. foundry_Tenths(vs) .. ' m/s, ' .. f.t .. ' at ' .. foundry_Tenths(ts) .. ' m/s)')
end
function foundry_TrailStep(v, f, x, y, z, tx, ty, tz, d, vs)
local r = f.tr
-- the target's velocity over the last half second (looked at each 0.25 s)
local a = f.tsh[table.getn(f.tsh) - 2] or f.tsh[1]
local k = table.getn(f.tsh) - 1
if k > 2 then k = 2 end
local tvx, tvz = 0, 0
if k > 0 then tvx, tvz = (tx - a[1]) / (k * 0.25), (tz - a[2]) / (k * 0.25) end
local ts = foundry_Root(tvx * tvx + tvz * tvz)
if ts > 60 then                              -- put somewhere else (a script's move): its route starts over
r.pts = {}
tvx, tvz, ts = 0, 0, 0
end
foundry_TrailAdd(r, tx, ty, tz)
-- what the vehicle has passed is dropped: before the nearest of its first
-- points, and that one too once it's beyond it
local n = table.getn(r.pts)
local best, bd = 1, nil
local m = n
if m > 12 then m = 12 end
for i = 1, m do
local q = r.pts[i]
local d2 = (q[1] - x) * (q[1] - x) + (q[3] - z) * (q[3] - z)
if not bd or d2 < bd then best, bd = i, d2 end
end
for i = 1, best - 1 do table.remove(r.pts, 1) end
if r.pts[2] then
local p, q = r.pts[1], r.pts[2]
if (x - p[1]) * (q[1] - p[1]) + (z - p[3]) * (q[3] - p[3]) > 0 then table.remove(r.pts, 1) end
end
n = table.getn(r.pts)
-- how long the route from it to the target is
local off = foundry_FollowDist(x, z, r.pts[1][1], r.pts[1][3])
local D = off + foundry_FollowDist(r.pts[n][1], r.pts[n][3], tx, tz)
for i = 2, n do D = D + r.pts[i].l end
-- how fast the target comes toward it (negative: goes away)
local toward = 0
if d > 0.5 then toward = (tvx * (x - tx) + tvz * (z - tz)) / d end
local away = 0
if toward < 0 then away = 0 - toward end
-- close: said once each time, with who is moving
if d < 8 then
if not r.near then
r.near = true
foundry_Note('follow: ' .. v .. ' UNDER 8 m: ' .. foundry_Tenths(d) .. ' m from ' .. f.t .. ', it at ' .. foundry_Tenths(vs)
             .. ' m/s, ' .. f.t .. ' at ' .. foundry_Tenths(ts) .. ' m/s' .. (toward > 1 and ' (coming toward it)' or ''))
end
elseif d > 11 then r.near = nil end
if f.state == 'parked' then
-- how far it really took to stop (Gaza's logs: 2 to 4 m/s2)
if r.stop then
r.stop[4] = r.stop[4] + 1
local sd = foundry_FollowDist(x, z, r.stop[1], r.stop[2])
if vs < 0.5 then
foundry_Note('follow: ' .. v .. ' stood still ' .. foundry_Tenths(sd) .. ' m on from ' .. foundry_Tenths(r.stop[3]) .. ' m/s ('
             .. foundry_Tenths(r.stop[4] * 0.25) .. ' s), ' .. foundry_Tenths(d) .. ' m from ' .. f.t)
r.stop = nil
elseif r.stop[4] >= 40 then
foundry_Note('follow: ' .. v .. ' told to stop 10 s ago, STILL at ' .. foundry_Tenths(vs) .. ' m/s, ' .. foundry_Tenths(sd) .. ' m on')
r.stop = nil
end
end
if D > r.gap + 6 + vs * vs / 4 and d > 12 + vs * vs / 4 and toward < 1 then r.off = (r.off or 0) + 1 else r.off = 0 end
if r.off < 2 then return end
f.state, r.stop = 'trail', nil
Ai_Unanchor(v)
foundry_Note('follow: ' .. v .. ' off again, ' .. foundry_Tenths(D) .. ' m of route to ' .. f.t)
end
-- stop: it couldn't (3 m/s2) short of 8 m with the target braking hard (8); the
-- target coming back; or it's there
local room = vs * vs / 6 - away * away / 16
if room < 0 then room = 0 end
if d < 8 + vs * 0.25 + room then foundry_TrailHold(v, f, 'TOO CLOSE', d, vs, ts) return end
if toward > 2 and d < 60 + vs * 2 then foundry_TrailHold(v, f, f.t .. ' coming back toward it', d, vs, ts) return end
if D <= r.gap + 3 + vs * 0.25 + vs * vs / 6 and ts < 2 then foundry_TrailHold(v, f, 'at its place on the route', d, vs, ts) return end
-- the speed: the target's, more or less as the gap (wider at speed) is too
-- long or short, never more than it can stop from before the gap (the
-- target itself needs some way to stop: 8 m/s2)
local far = 8 + ts * 0.5 + ts * ts * 0.104   -- (what it needs to stop in, less what the target does)
if far < r.gap + ts * 0.8 then far = r.gap + ts * 0.8 end
local want = ts + (D - far) * 0.4
local L = D - r.gap + ts * ts / 16
if L < 0 then L = 0 end
local most = foundry_Root(2.25 + 6 * L) - 1.5
if want > most then want = most end
-- the marker: 20 m or 3 s ahead on the route, short of the gap; a stretch
-- with no points (before it reached the route) is left to the game's roads
local ahead = vs * 3
if ahead < 20 then ahead = 20 end
ahead = ahead + (r.stuck or 0) * 20         -- (it wouldn't drive: somewhere further on)
if ahead > D - r.gap then ahead = D - r.gap end
if ahead < 1 then ahead = 1 end
local px, py, pz = x, y, z
local mx, my, mz = x, y, z
local cov = 0                                -- the route's length up to (px, pz)
for i = 1, n + 1 do
local q = r.pts[i]
local qx, qy, qz, seg = tx, ty, tz, off
if q then
qx, qy, qz = q[1], q[2], q[3]
if i > 1 then seg = q.l end
else seg = foundry_FollowDist(px, pz, tx, tz) end
local upto = ahead
if seg > 25 and D - r.gap > upto then upto = D - r.gap end
if upto <= cov + seg or not q then
local t = 1
if seg > 0.1 then t = (upto - cov) / seg end
if t > 1 then t = 1 end
mx, my, mz = px + (qx - px) * t, py + (qy - py) * t, pz + (qz - pz) * t
break
end
cov = cov + seg
px, py, pz = qx, qy, qz
end
-- a bend in the route's next 12 points: 12 m/s past 30 degrees, 7 past 60
local u, w, e = r.pts[1], r.pts[5], r.pts[9]
if u and w and e then
local ax, az, bx, bz = w[1] - u[1], w[3] - u[3], e[1] - w[1], e[3] - w[3]
local la, lb = foundry_Root(ax * ax + az * az), foundry_Root(bx * bx + bz * bz)
if la > 1 and lb > 1 then
local c = (ax * bx + az * bz) / (la * lb)
if c < 0.5 then if want > 7 then want = 7 end
elseif c < 0.87 then if want > 12 then want = 12 end end
end
end
-- what speed 1 is differs by vehicle (Gaza's trucks did 25 to 28 m/s flat
-- out): 15 m/s until one held for 2 s has shown more
if r.tier and r.drive >= 8 and vs > r.tier * r.full then r.full = vs / r.tier end
if r.full > 30 then r.full = 30 end
local s = want / r.full
local tier = 0.3
for j, q in ipairs({ 0.45, 0.6, 0.8, 1.0, 1.3, 1.6, 2.0 }) do if s >= q then tier = q end end
-- slower at once, faster only after a second
r.drive = r.drive + 1
if r.tier and tier > r.tier and r.drive < 4 then tier = r.tier end
local to = f.mark
if to and Utility_DoesActorExist(to) then Actor_SetPosition(to, mx, my, mz) else to = nil end
-- given again when the speed changes, or the marker is 8 m on (3 m when it's
-- nearly there)
if r.tier ~= tier or not r.mx or not foundry_FollowNear(mx, mz, r.mx, r.mz, (ahead < 20 and 3) or 8) then
if tier ~= r.tier then r.drive = 0 end
Ai_CommandClearAll(v)
Ai_Command(v, 'MoveToActor', to or f.t, tier, to and 2 or r.gap, 'hiPri')
r.tier, r.mx, r.mz = tier, mx, mz
end
-- every 5 s: the gap, the speeds; not moving for 5 s: said, and given again
r.say = r.say + 1
if r.say >= 20 then
r.say = 0
local moved = r.sx and foundry_FollowDist(x, z, r.sx, r.sz) or 99
r.sx, r.sz = x, z
foundry_Note('follow: ' .. v .. ' on the route: ' .. foundry_Tenths(d) .. ' m from ' .. f.t .. ', ' .. foundry_Tenths(D) .. ' m along it, it '
             .. foundry_Tenths(vs) .. ' m/s (asked ' .. foundry_Tenths(tier * r.full) .. '), ' .. f.t .. ' ' .. foundry_Tenths(ts) .. ' m/s'
             .. (off > 15 and (', ' .. foundry_Tenths(off) .. ' m OFF the route') or '')
             .. (moved < 1 and '; NOT moving for 5 s, given again' or ''))
if moved < 1 then r.tier, r.stuck = nil, (r.stuck or 0) + 1 else r.stuck = nil end
if (r.stuck or 0) > 5 then r.stuck = 1 end
end
end
-- every 0.25 s while anything follows: the target's speed from its own
-- samples (the route's is a second or two behind), the approach begun inside
-- 3x the ring's outer radius or the vehicle's braking distance at its speed
-- plus 10 m, whichever is further (a catch-up flat out comes in at 30 m/s),
-- and one that's ever too close stopped at once
function foundry_ApproachTick()
bFoundryApproachTick = false
if bFoundryOver then return end
local any = false
for v, f in pairs(tFoundryFollows) do
any = true
if Utility_DoesActorExist(v) and Actor_IsAlive(v) and Utility_DoesActorExist(f.t) and not f.put then
local tx, ty, tz = Actor_GetPosition(f.t)
local x, y, z = Actor_GetPosition(v)
local d = foundry_FollowDist(x, z, tx, tz)
-- the target's speed over the last second (five samples 0.25 s apart)
if not f.tsh then f.tsh = {} end
table.insert(f.tsh, { tx, tz })
if table.getn(f.tsh) > 5 then table.remove(f.tsh, 1) end
local ts, n = 0, table.getn(f.tsh)
if n > 1 then ts = foundry_FollowDist(tx, tz, f.tsh[1][1], f.tsh[1][2]) / ((n - 1) * 0.25) end
local vs = Actor_GetVelocity and Actor_GetVelocity(v) or 0
if type(vs) ~= 'number' then vs = 0 end
local close = f.o.ring1 * 0.6
if close < 3 then close = 3 end
if f.tr then
foundry_TrailStep(v, f, x, y, z, tx, ty, tz, d, vs)
elseif f.state == 'approach' then
if d < f.mind then f.mind = d end
if ts >= 4 then f.moving = (f.moving or 0) + 1 else f.moving = 0 end
if d < close then
foundry_ApproachPark(v, f, d, 'TOO CLOSE: stopped at once')
elseif d <= f.dist + 2 + vs * vs / 12 then
foundry_ApproachPark(v, f, d, 'at its ring' .. (d > f.dist + 2 and (', braking from ' .. foundry_Tenths(vs) .. ' m/s') or ''))
elseif f.moving >= 2 then
foundry_FollowGo(v, f, 'following again: ' .. f.t .. ' moving off at ' .. foundry_Tenths(ts) .. ' m/s ('
                 .. foundry_Tenths(d) .. ' m off)')
elseif f.bx and f.mark and Utility_DoesActorExist(f.mark) and foundry_FollowDist(x, z, f.bx, f.bz) <= f.dist - f.o.ring1 + 3 then
foundry_ApproachPark(v, f, d, 'at its place behind ' .. f.t)
else
foundry_ApproachDrive(v, f, d)
end
elseif f.state == 'following' then
local brake = f.dist + vs * vs / 6 + 10
local zone = f.o.ring2 * 3
if brake > zone then zone = brake end
if d < close and vs > 1 then
f.slowat, f.mind = d, d
foundry_ApproachPark(v, f, d, 'TOO CLOSE: stopped at once, at ' .. foundry_Tenths(vs) .. ' m/s')
elseif ts < 4 and d > f.dist + 2 and d <= zone then
f.chase = nil
foundry_ApproachStart(v, f, d, ts)
end
end
end
end
if any then bFoundryApproachTick = true Event_RelativeTimer('foundry_ApproachTick', 'b', 0.25) end
end
function foundry_FollowTick()
local any = false
for v, f in pairs(tFoundryFollows) do foundry_CrumbsFor(f.t) end
for v, f in pairs(tFoundryFollows) do
any = true
if bFoundryOver then
if f.state == 'parked' and Utility_DoesActorExist(v) and Actor_IsAlive(v) then Ai_Unanchor(v) end
tFoundryFollows[v] = nil
elseif not Utility_DoesActorExist(v) then
foundry_Note('follow: ' .. v .. ' LOST: gone from the world (despawned or removed)')
tFoundryFollows[v] = nil
elseif not Actor_IsAlive(v) then
foundry_Note('follow: ' .. v .. ' LOST: destroyed')
tFoundryFollows[v] = nil
elseif not Utility_DoesActorExist(f.t) then
if not f.notarget then f.notarget = true foundry_Note('follow: ' .. v .. ': ' .. f.t .. ' is gone, waiting') end
else
f.notarget = nil
local tx, ty, tz = Actor_GetPosition(f.t)
local x, y, z = Actor_GetPosition(v)
local d = foundry_FollowDist(x, z, tx, tz)
local c = tFoundryCrumbs[f.t]
local tspeed = c and c.speed or 0
local pveh = foundry_FollowVehicle(f.t)
-- its own speed (0.527: coming in fast it parks sooner, up to 15 m further
-- out, so it brakes short of the target rather than into it)
local vs = Actor_GetVelocity and Actor_GetVelocity(v) or 0
if type(vs) ~= 'number' then vs = 0 end
local early = vs
if early > 15 then early = 15 end
if f.state == 'parked' then foundry_ParkWatch(v, f, x, z, d, vs) end
if f.wait and f.wait > 0 then f.wait = f.wait - 1 end
if f.put then
-- 0.527: a catch-up checked 1 s on (The Exchange: put on the route, it was
-- back where it stuck within a second, and put there again every second)
local pd = foundry_FollowDist(x, z, f.put[1], f.put[3])
if pd <= 15 then
f.fails = 0
foundry_Note('follow: ' .. v .. ' caught up and held: at (' .. foundry_Tenths(x) .. ', ' .. foundry_Tenths(z) .. '), '
             .. foundry_Tenths(pd) .. ' m from where it was put, ' .. foundry_Tenths(d) .. ' m from ' .. f.t)
else
f.fails = (f.fails or 0) + 1
local wait = 5
for k = 2, f.fails do wait = wait * 2 end
if wait > 60 then wait = 60 end
f.wait = wait
local why = 'next try in ' .. wait .. ' s, nearer ' .. f.t
if f.fails >= 4 then f.nocatch = true why = 'no more catch-ups for it (it has to drive)' end
foundry_Note('follow: ' .. v .. ' caught up but did NOT hold (' .. f.fails .. '): back at (' .. foundry_Tenths(x) .. ', '
             .. foundry_Tenths(z) .. '), ' .. foundry_Tenths(pd) .. ' m from where it was put ('
             .. foundry_Tenths(f.put[1]) .. ', ' .. foundry_Tenths(f.put[3]) .. ') 1 s before, '
             .. foundry_Tenths(Utility_GetDistanceBetweenActors(v, 'player0')) .. ' m from the player'
             .. (Actor_IsDormant and Actor_IsDormant(v) and ', dormant' or '') .. '; ' .. why)
foundry_FollowGo(v, f, 'follow given again where it stands (' .. foundry_Tenths(d) .. ' m from ' .. f.t .. ')')
end
f.put = nil
elseif f.tr and not (f.o.catch > 0 and d > f.o.catch and not f.nocatch and not (f.wait and f.wait > 0)) then
-- 0.592 "trail": foundry_TrailStep has it (every 0.25 s)
elseif f.state == 'parked' and not f.tr then
if d > f.o.resume and d > (f.parkd or 0) + 10 then
foundry_FollowGo(v, f, 'resuming (' .. f.t .. ' ' .. foundry_Tenths(d) .. ' m off)')
end
elseif f.state == 'approach' then
-- 0.578: foundry_ApproachTick has it (every 0.25 s)
elseif tspeed < 2 and d <= f.dist + 8 + early then
foundry_FollowHold(v, f)
f.state, f.parkd, f.chase = 'parked', d, nil
foundry_Note('follow: ' .. v .. ' parked at ' .. foundry_Tenths(d) .. ' m from ' .. f.t .. ' (' .. f.t .. ' at '
             .. foundry_Tenths(tspeed) .. ' m/s' .. (d > f.dist + 8 and (', it at ' .. foundry_Tenths(vs) .. ' m/s: parked early') or '')
             .. ')')
elseif f.o.catch > 0 and d > f.o.catch and not f.nocatch and not (f.wait and f.wait > 0) then
-- brought up on the target's route, 60 to 120 m back (the newest such point);
-- after a try that didn't hold, nearer: 40 to 80, then 25 to 60
local lo, hi = 60, 120
if (f.fails or 0) == 1 then lo, hi = 40, 80 elseif (f.fails or 0) >= 2 then lo, hi = 25, 60 end
local put = foundry_CrumbBack(f.t, lo, hi)
if put then
Ai_CommandClearAll(v)
Actor_SetPosition(v, put[1], put[2] + 0.5, put[3])
if Actor_GetYaw and Actor_SetYaw then
local yaw = Actor_GetYaw(f.t)
if yaw then Actor_SetYaw(v, yaw) end
end
f.put = put
foundry_FollowGo(v, f, 'caught up: ' .. foundry_Tenths(d) .. ' m behind ' .. f.t .. ', put on its route at ('
                 .. foundry_Tenths(put[1]) .. ', ' .. foundry_Tenths(put[3]) .. '), '
                 .. foundry_Tenths(foundry_FollowDist(put[1], put[3], tx, tz)) .. ' m back (checked in 1 s)')
elseif not f.nocrumb then
f.nocrumb = true
foundry_Note('follow: ' .. v .. ' ' .. foundry_Tenths(d) .. ' m behind ' .. f.t
             .. ', no point of its route ' .. lo .. ' to ' .. hi .. ' m back yet (it has to drive there first)')
end
elseif f.chase and (d <= f.dist + 15 or tspeed < 2) then
-- 0.534: near again (or the target slowed): Follow matches its pace
f.chase = nil
foundry_FollowGo(v, f, 'matching pace again: ' .. foundry_Tenths(d) .. ' m from ' .. f.t .. ', ' .. f.t .. ' '
                 .. foundry_Tenths(tspeed) .. ' m/s, it ' .. foundry_Tenths(vs) .. ' m/s')
elseif f.chase then
f.chase = f.chase + 1
if f.chase >= 6 and foundry_FollowDist(x, z, f.lx, f.lz) < 1 then
f.chase, f.nochase = nil, true
foundry_FollowGo(v, f, 'did not drive on MoveToActor; Follow again, no more chasing')
end
elseif f.o.pace ~= 'walk' and not f.nochase and d > f.dist + 40 and tspeed > 2 then
-- 0.534: far behind a moving target: flat out (MoveToActor at 2), Follow again when near
f.chase = 1
Ai_Unanchor(v)
Ai_CommandClearAll(v)
Ai_CommandQueue(v, 'MoveToActor', f.t, 2.0, f.dist, 'hiPri')
foundry_Note('follow: ' .. v .. ' driving flat out (MoveToActor 2), ' .. foundry_Tenths(d) .. ' m behind, ' .. f.t .. ' '
             .. foundry_Tenths(tspeed) .. ' m/s, it ' .. foundry_Tenths(vs) .. ' m/s')
else
f.nocrumb = nil
local moved = foundry_FollowDist(x, z, f.lx, f.lz)
if d > f.dist + 15 and moved < 1 then f.still = f.still + 1 else f.still = 0 end
if f.still >= 5 then
foundry_FollowGo(v, f, 'follow given again: standing ' .. foundry_Tenths(d) .. ' m from ' .. f.t .. ' for 5 s')
elseif pveh ~= f.pveh then
foundry_FollowGo(v, f, 'follow given again: the player ' .. (pveh == 'foot' and 'got out' or 'got in a vehicle'))
end
end
f.pveh = pveh
f.lx, f.lz = x, z
end
end
if any and not bFoundryOver then Event_RelativeTimer('foundry_FollowTick', 'b', 1.0) else bFoundryFollowTick = false end
end
-- 0.534: followers keep pace, fleeing targets stay catchable (Gaza: PIJ
-- soldiers following the player crawled behind; informants fleeing walked).
-- The engine's Follow takes no speed, so one on foot more than 6 m behind is
-- given MoveToActor at 1 (a run), or 2 when over 20 m back or the target is
-- moving fast ("match"; "run" never 2), and Follow again within 3.5 m. One
-- not closing in 4 s is given it again. Aboard a vehicle: left alone.
-- Every change logged with both speeds (m/s, over the last second).
tFoundryPace = tFoundryPace or {}
function foundry_PaceAdd(a, t, mode, label, o, k)
if not mode or mode == 'walk' then return end
tFoundryPace[a] = { t = t, mode = mode, state = 'follow', label = label or 'follow', o = o, k = k, since = 0, told = 0 }
foundry_CrumbsFor(t)
if not bFoundryPaceTick then bFoundryPaceTick = true Event_RelativeTimer('foundry_PaceTick', 'b', 1.0) end
end
function foundry_PaceOff(a)
if tFoundryPace[a] and tFoundryPace[a].kind ~= 'flee' then tFoundryPace[a] = nil end   -- a flee lasts the contract
end
-- 0.534: one escaping (an "escapes" fail's targets) on a path order: its
-- speed matched to the player's (foundry_FleeStep)
function foundry_FleeAdd(a, mode)
if not mode or mode == 'walk' then return end
tFoundryPace[a] = { t = 'player0', mode = mode, kind = 'flee', f = 1, since = 0, told = 0 }
foundry_CrumbsFor('player0')
if not bFoundryPaceTick then bFoundryPaceTick = true Event_RelativeTimer('foundry_PaceTick', 'b', 1.0) end
end
function foundry_OnFoot(a)
if not Utility_GetActorsVehicle then return true end
local v = Utility_GetActorsVehicle(a)
return (not v) or Utility_GetActorAsInt(v) == Utility_GetActorAsInt(a)
end
function foundry_PaceTick()
local any = false
for a, p in pairs(tFoundryPace) do
any = true
if bFoundryOver or not Utility_DoesActorExist(a) or not Actor_IsAlive(a)
   or (p.o and (p.o.done or (p.o.inZone and p.k and p.o.inZone[p.k]))) then
tFoundryPace[a] = nil
elseif foundry_GuardIsHot(a) then p.state = 'follow' p.since = 0      -- 0.605: not now, he's attacking
elseif p.kind == 'flee' then foundry_FleeStep(a, p)
else foundry_PaceStep(a, p) end
end
if any and not bFoundryOver then Event_RelativeTimer('foundry_PaceTick', 'b', 1.0) else bFoundryPaceTick = false end
end
-- where it is, how far it went since the last look (m/s), the target's speed
function foundry_PaceLook(a, p)
local x, y, z = Actor_GetPosition(a)
local tx, ty, tz = Actor_GetPosition(p.t)
if not (x and tx) then return nil end
local own = p.lx and foundry_FollowDist(x, z, p.lx, p.lz) or 0
p.lx, p.lz = x, z
local c = tFoundryCrumbs[p.t]
return foundry_FollowDist(x, z, tx, tz), own, c and c.speed or 0
end
function foundry_PaceStep(a, p)
if not Utility_DoesActorExist(p.t) then return end
local d, own, ts = foundry_PaceLook(a, p)
if not d then return end
if not foundry_OnFoot(a) then
if p.state ~= 'follow' then p.state = 'follow' foundry_Note(p.label .. ': ' .. tostring(a) .. ' aboard a vehicle: pace left to it') end
return
end
local want = 'follow'
if (p.state == 'follow' and d > 6) or (p.state ~= 'follow' and d > 3.5) then want = 'run' end
if want == 'run' and p.mode == 'match' and (d > 20 or ts > 6) then want = 'sprint' end
p.since = p.since + 1
p.told = p.told + 1
local again = want ~= 'follow' and want == p.state and p.since >= 4 and (p.ld and d > p.ld - 2)
if want ~= p.state or again then
p.since, p.ld = 0, d
Ai_CommandClearAll(a)
if want == 'follow' then Ai_CommandDefault(a, 'Follow', p.t, 'medPri')
else Ai_CommandQueue(a, 'MoveToActor', p.t, want == 'sprint' and 2.0 or 1.0, 3, 'hiPri') end
if want ~= p.state or p.told >= 10 then
p.told = 0
local how = ({ follow = 'walking with ' .. p.t .. ' (Follow)', run = 'running (MoveToActor 1)', sprint = 'sprinting (MoveToActor 2)' })[want]
foundry_Note('follow: ' .. tostring(a) .. ' ' .. how .. (again and ' again' or '') .. ', ' .. foundry_Tenths(d) .. ' m behind, '
             .. p.t .. ' ' .. foundry_Tenths(ts) .. ' m/s, it ' .. foundry_Tenths(own) .. ' m/s')
end
p.state = want
elseif want ~= 'follow' and p.told >= 10 then
p.told = 0
foundry_Note('follow: ' .. tostring(a) .. ' still ' .. (want == 'run' and 'running' or 'sprinting') .. ', ' .. foundry_Tenths(d) .. ' m behind, '
             .. p.t .. ' ' .. foundry_Tenths(ts) .. ' m/s, it ' .. foundry_Tenths(own) .. ' m/s')
end
end
-- Its path order given again (from the nearest node) at a speed that keeps
-- it ahead of the player but slower ("catchable": 0.8 to 0.9 of the player's
-- speed, raised when under 0.7 of it; "run": never under its order's or 1
-- on foot). Only while the player is within 150 m and moving over 2 m/s, it
-- has a path order, and at most every 3 s.
tFoundryPathOf = tFoundryPathOf or {}
-- 0.590 (Sanctuary: courier3 never got on his bike, then ran the other way):
-- one told to board a named vehicle is looked at each second, up to 20 s:
-- "board: <a> boarded <v> (<seat>)", or "board: <a> failed to board <v>: "
-- with why as seen (it gone or destroyed, he dead, how far, its driver's
-- seat taken, the command's status)
-- 0.590: "aboard:<actor>:<vehicle>": he is in it (Utility_GetActorsVehicle),
-- looked at twice a second while any such moment waits; "boarded:" is
-- only the player (Event_AiInNamedVehicle on player0)
function foundry_AboardTick()
local any = false
for i, m in ipairs(tFoundryMoments) do
if m.kind == 'aboard' and m.watching and not m.hit then
any = true
local v = Utility_DoesActorExist(m.who) and Utility_GetActorsVehicle and Utility_GetActorsVehicle(m.who)
if v and Utility_DoesActorExist(m.veh) and Utility_GetActorAsInt(v) == Utility_GetActorAsInt(m.veh) then
foundry_Note('aboard: ' .. m.who .. ' is in ' .. m.veh)
foundry_MomentHit(i, m.who)
end
end
end
if any and not bFoundryOver then Event_RelativeTimer('foundry_AboardTick', 'b', 0.5) else bFoundryAboardTick = false end
end
-- 0.591 (Crossroads: the settler tech stood with its driver back in, or
-- in and awake, and never drove on): its PathMove given again from the
-- nearest node ahead, once its driver is back after being gone, or after
-- 6 s NOT moving with one in, up to 3 times; its arrival watched on the new
-- command
function foundry_DriveAgain(v, d, drv, going, why)
local po = tFoundryPathOf[v]
if not po or d.drop then return end
if not drv then d.noDrv = true d.stuck = 0 return end
local back = d.noDrv
d.noDrv = nil
if going then d.stuck = 0 if not back then return end end
if not back then
d.stuck = (d.stuck or 0) + 1
if d.stuck < 2 then return end
end
d.again = (d.again or 0) + 1
if d.again > 3 then
if not d.againSaid then d.againSaid = true foundry_Note('drive: ' .. v .. ' given its path again 3 times; no more') end
return
end
d.stuck = 0
local k, n, past = foundry_FleeNode(v, po)
local node = 'closestnode'
Ai_CommandClearAll(v)
local h = Ai_Command(v, 'PathMove', po.to, po.speed, po.mode, node, po.pri)
d.h = h
if h and tFoundryArriveCb[v] then Event_AiCommandStatus(tFoundryArriveCb[v], 'b', v, h, 3) end
foundry_Note('drive: ' .. v .. (back and ' has a driver again' or (' NOT moving 6 s: ' .. tostring(why))) .. ', path ' .. po.to
             .. ' given again (' .. d.again .. ')' .. (k and (', nearest node ' .. k .. ' of ' .. n .. (past and ' (passed)' or '')) or ''))
end
tFoundryBoardWatch = tFoundryBoardWatch or {}
function foundry_BoardWatch(a, v, seat, h)
tFoundryBoardWatch[a] = { v = v, seat = seat or 'driver', h = h, n = 0, still = 0, tries = 0, wait = 3, cmd = tFoundryCmdOf and tFoundryCmdOf[a] }
tFoundryBoarders = tFoundryBoarders or {}
tFoundryBoarders[v] = tFoundryBoarders[v] or {}
tFoundryBoarders[v][a] = true              -- 0.593: the only ones foundry_CrewCheck may seat in it
foundry_Note('board: ' .. tostring(a) .. ' told to board ' .. tostring(v) .. ' (' .. tostring(seat or 'driver') .. ')'
             .. (h and '' or ': Operate REFUSED') .. (Utility_DoesActorExist(v) and (', ' .. foundry_Tenths(foundry_Apart(a, v) or 0) .. ' m off') or ', it is not in the world'))
if not bFoundryBoardOrderTick then bFoundryBoardOrderTick = true Event_RelativeTimer('foundry_BoardOrderTick', 'b', 1.0) end
end
function foundry_BoardOrderTick()
local any = false
for i, a in ipairs(foundry_Keys(tFoundryBoardWatch)) do
local w = tFoundryBoardWatch[a]
w.n = w.n + 1
local why, left = nil, false
local veh = Utility_GetActorsVehicle and Utility_GetActorsVehicle(a)
if not Utility_DoesActorExist(a) or not Actor_IsAlive(a) then why = 'he is dead or gone'
elseif Actor_IsSubdued(a) then why = 'he is a captive'
elseif veh and Utility_DoesActorExist(w.v) and Utility_GetActorAsInt(veh) == Utility_GetActorAsInt(w.v) then
foundry_Note('board: ' .. tostring(a) .. ' boarded ' .. w.v .. ' (' .. w.seat .. ') after ' .. w.n .. ' s')
tFoundryBoardWatch[a] = nil
elseif not Utility_DoesActorExist(w.v) or not Actor_IsAlive(w.v) then why = w.v .. ' is destroyed or gone'
elseif w.newer or (w.cmd and tFoundryCmdOf[a] ~= w.cmd) then why = 'another order since (' .. tostring(w.newer or tFoundryCmdOf[a]) .. ')'
elseif not w.late and (w.n >= 28 or (w.n >= 20 and w.n - (w.gave or -10) >= 10)) then   -- (0.602: 10 s more once told again: 28 at most)
left = true
local st = w.h and Ai_CommandStatus and Ai_CommandStatus(a, w.h)
local who = nil
local t = ActorVehicle_GetRiderList and ActorVehicle_GetRiderList(w.v, true, false, false)
if type(t) == 'table' then for i, r in pairs(t) do who = r end end
why = foundry_Tenths(foundry_Apart(a, w.v) or 0) .. ' m off after ' .. w.n .. ' s, command status ' .. tostring(st)
      .. (who and (', its driver seat held by ' .. tostring(who)) or ', its driver seat free')
      .. ', his order now ' .. tostring(tFoundryCmdOf and tFoundryCmdOf[a] or '?')
end
if why then
foundry_Note('board: ' .. tostring(a) .. ' failed to board ' .. w.v .. ': ' .. why)
tFoundryBoardWatch[a] = nil
local other = false
-- 0.593: "unboarded:<actor>:<vehicle>": he and it still there, he isn't in it
-- (it destroyed first is "destroyed:", he dead or captive is neither)
if left then
for i, m in ipairs(tFoundryMoments) do
if m.kind == 'unboarded' and m.watching and not m.hit and m.who == tostring(a) and m.veh == w.v then other = true foundry_MomentHit(i, a) end
end
-- 0.602: nothing else waits on it: kept at it, if only every 10 s
if not other and not tFoundryBoardWatch[a] then w.late = true tFoundryBoardWatch[a] = w any = true end
end
elseif tFoundryBoardWatch[a] then any = true foundry_BoardStand(a, w) end
end
if any and not bFoundryOver then Event_RelativeTimer('foundry_BoardOrderTick', 'b', 1.0) else bFoundryBoardOrderTick = false end
end
-- 0.602 (Signal, in game: an airstrike near him, he ducked, then stood there
-- and never ran to his car): someone an escapes fail or a verify names, on a
-- oneway path on foot, or anyone told to board a vehicle, standing (under
-- 0.5 m/s) for 3 s is given the same order again, as often as he stops; each
-- try 2 s further apart, up to 10, from 3 again once he's gone on for 3 s.
-- Not one asleep, subdued, aboard, at the path's end, or given another order.
-- The game takes a vehicle to the path's nearest node, or the next if that one
-- is behind (0x937B0), but someone on foot to the node he was making for, or
-- to the first once anything else has taken him off the path (0x84020, 0.611):
-- Foundry_PathNode has Foundry Console put him back to his own.
tFoundryStand = tFoundryStand or {}
tFoundryWalk = {}          -- (whose node on which path Foundry Console keeps)
function foundry_Keys(t)              -- (a list first: entries come and go while they're looked at)
local l = {}
for k, v in pairs(t) do table.insert(l, k) end
return l
end
function foundry_StandOff(o)
local l = o.members
if not l and o.enc then l = {} for j, a in ipairs((tFoundryRoster[o.enc .. ':' .. o.squad] or { list = {} }).list) do l[j] = foundry_Name(a) end end
for j, a in ipairs(l or {}) do
tFoundryStand[a] = nil
if tFoundryBoardWatch[a] then tFoundryBoardWatch[a].newer = o.act end
end
end
function foundry_StandAdd(a, h, rest)
local ty = Utility_DoesActorExist(a) and Actor_GetType(a)
if ty and not tFoundryNotDriven[ty] then return end          -- (a vehicle: foundry_DriveAgain)
local ours = false
for i, w in ipairs(tFoundryStops or {}) do if w.a == a then ours = true end end
if not ours then return end
tFoundryStand[a] = { h = h, po = tFoundryPathOf[a], cmd = tFoundryCmdOf[a], still = 0, tries = 0, wait = 3 + (rest or 0), least = 3 + (rest or 0) }
if tFoundryPathOf[a] then
local to = tFoundryPathOf[a].to
if Foundry_PathNode and tFoundryWalk[a] ~= to then
tFoundryWalk[a] = to
foundry_Note('flee: ' .. a .. ' on ' .. to .. (Foundry_PathNode(a, to, 1) and ': kept to the node he gets to' or ': his node is NOT watched'))
end
end
if not bFoundryStandTick then bFoundryStandTick = true Event_RelativeTimer('foundry_StandTick', 'b', 1.0) end
end
-- how many looks (1 s) he has stood in a row; nil: not one to look at now
function foundry_Standing(a, w)
local x, y, z = Actor_GetPosition(a)
if not x or Actor_IsDormant(a) or not foundry_OnFoot(a) then w.still = 0 w.lx = nil return nil end
local own = w.lx and foundry_FollowDist(x, z, w.lx, w.lz)
w.lx, w.lz = x, z
if own and own < 0.5 then
w.still = w.still + 1
w.going = 0
else
w.still = 0
w.going = (w.going or 0) + 1
if w.going >= 3 then w.tries = 0 w.wait = w.least or 3 end
end
return w.still
end
function foundry_StandSaid(a, w, st)
local s = 'standing ' .. w.still .. ' s'
return s, ' (command status ' .. tostring(st) .. (Foundry_AiAlert and (', alert ' .. tostring(Foundry_AiAlert(a))) or '') .. ')'
end
function foundry_StandAgain(w)
w.tries = w.tries + 1
w.still = 0
w.wait = w.wait + 2
if w.wait > 10 and w.wait > (w.least or 3) then w.wait = 10 if (w.least or 3) > 10 then w.wait = w.least end end
end
-- 0.608 (PA 3, in game: the ace wedged against a bench, the same path given
-- six times into the same bench): how many tries in a row at one spot (under
-- 0.5 m from the last; under 2 m once he's been sent back, and is stuck there
-- again). The 2nd sends him back to the node before the nearest, or 2 m
-- sideways; from the 4th he's put on the next node ahead once the player
-- doesn't face him or is over 25 m off, at the 6th whatever the player does.
function foundry_Wedged(a, w)
local x, z = w.lx, w.lz
if w.wx and foundry_FollowDist(x, z, w.wx, w.wz) < (w.sent and 2 or 0.5) then w.wn = w.wn + 1
else w.wx, w.wz, w.wn, w.sent = x, z, 1, nil end
return w.wn
end
function foundry_WedgeSaid(a, w)
return 'flee: ' .. a .. ' wedged at (' .. foundry_Tenths(w.lx) .. ', ' .. foundry_Tenths(w.lz) .. '): '
end
-- sent to a spot first (the contract's one marker, so one at a time): false if he can't be
function foundry_SendBack(a, w, bx, by, bz, what)
local u = tFoundryBackFor
if u and u.w.b and (tFoundryStand[u.a] == u.w or tFoundryBoardWatch[u.a] == u.w) then return false end
if not sFoundryBackMark or not Utility_DoesActorExist(sFoundryBackMark) then return false end
Actor_SetPosition(sFoundryBackMark, bx, by, bz)
Ai_CommandClearAll(a)
if not Ai_Command(a, 'MoveToActor', sFoundryBackMark, 1.0, 1, 'hiPri') then return false end
tFoundryBackFor = { a = a, w = w }
w.b = { x = bx, z = bz, t = 0, still = 0 }
w.sent = true
w.h = nil
foundry_Note(foundry_WedgeSaid(a, w) .. 'sent ' .. what)
return true
end
function foundry_SendAside(a, w, tx, tz)
local x, y, z = Actor_GetPosition(a)
local l = foundry_FollowDist(x, z, tx, tz)
if l < 0.1 then return false end
w.side = 0 - (w.side or -1)                 -- (one side, the next time the other)
return foundry_SendBack(a, w, x + (tz - z) / l * 2 * w.side, y, z - (tx - x) / l * 2 * w.side, '2 m sideways')
end
-- on his way back: true until he's there, has stopped, or 8 s have gone
function foundry_GoingBack(a, w)
local b = w.b
local x, y, z = Actor_GetPosition(a)
if not x then w.b = nil return false end
b.t = b.t + 1
if b.lx and foundry_FollowDist(x, z, b.lx, b.lz) < 0.3 then b.still = b.still + 1 else b.still = 0 end
b.lx, b.lz = x, z
if foundry_FollowDist(x, z, b.x, b.z) >= 1.5 and b.still < 2 and b.t < 8 then return true end
w.b = nil
w.still = 0
w.lx, w.lz = x, z
return false
end
-- put on the next node of his path ahead: what's said of it, nil if not now
function foundry_PutAhead(a, w, po, force)
local k, n, past = foundry_FleeNode(a, po)
if not k then return nil end
local pd = foundry_Apart(a, 'player0') or 0
local looking = Actor_IsFacing('player0', a)
if looking and pd <= 25 and not force then return nil end
local i = k
if past or foundry_FollowDist(w.lx, w.lz, po.pts[k * 2 - 1], po.pts[k * 2]) < 1 then i = k + 1 end
if i > n then i = (po.mode == 'oneway') and n or 1 end
local x, z = po.pts[i * 2 - 1], po.pts[i * 2]
local ox, oy, oz = Actor_GetPosition(a)
local y = po.py and po.py[i] or oy
-- (the ground there if it's a little above the node; not a tunnel's roof)
local g = Utility_GetTerrainHeightAtXZ and Utility_GetTerrainHeightAtXZ(x, z)
if g and g > y and g < y + 1 then y = g end
Ai_CommandClearAll(a)
Actor_SetPosition(a, x, y + 0.2, z)
foundry_Note(foundry_WedgeSaid(a, w) .. 'placed on node ' .. i .. ', ' .. foundry_Tenths(foundry_FollowDist(x, z, w.lx, w.lz))
             .. ' m on, player ' .. foundry_Tenths(pd) .. ' m off, ' .. (looking and 'looking' or 'not looking'))
if Foundry_PathNode then Foundry_PathNode(a, po.to, i) end       -- (or he'd walk back to the node he was making for)
w.lx, w.lz, w.wx, w.sent = x, z, nil, nil
return true
end
function foundry_BoardStand(a, w)
if w.b then
if foundry_GoingBack(a, w) then return end
w.gave = w.n
Ai_CommandClearAll(a)
w.h = Ai_CommandQueue(a, 'Operate', w.v, w.seat, 'hiPri')
foundry_Note('board: ' .. tostring(a) .. ' told to board ' .. w.v .. ' again from there')
return
end
local n = foundry_Standing(a, w)
if not n then return end
local off = foundry_Apart(a, w.v) or 0
local wait = w.wait
if off < 6 and wait < 6 then wait = 6 end          -- (beside it: opening the door, or waiting for the seat)
if n < wait then return end
local st = w.h and Ai_CommandStatus and Ai_CommandStatus(a, w.h)
local s, how = foundry_StandSaid(a, w, st)
foundry_StandAgain(w)
w.gave = w.n
local wn = foundry_Wedged(a, w)
if off >= 6 and (wn == 2 or wn == 4 or wn == 6 or wn == 8) then
local vx, vy, vz = Actor_GetPosition(w.v)
if vx and foundry_SendAside(a, w, vx, vz) then return end
end
Ai_CommandClearAll(a)
w.h = Ai_CommandQueue(a, 'Operate', w.v, w.seat, 'hiPri')
foundry_Note('board: ' .. tostring(a) .. ' ' .. s .. ', ' .. foundry_Tenths(off) .. ' m off ' .. w.v .. how
             .. ': told to board again (' .. w.tries .. ')' .. (w.h and '' or ': Operate REFUSED'))
end
function foundry_StandTick()
local any = false
for i, a in ipairs(foundry_Keys(tFoundryStand)) do
local w = tFoundryStand[a]
if bFoundryOver or not Utility_DoesActorExist(a) or not Actor_IsAlive(a) or Actor_IsSubdued(a)
   or w.po ~= tFoundryPathOf[a] or w.cmd ~= tFoundryCmdOf[a]
   or (not foundry_GuardIsHot(a) and not foundry_StandStep(a, w)) then
tFoundryStand[a] = nil
else any = true end
end
if any and not bFoundryOver then Event_RelativeTimer('foundry_StandTick', 'b', 1.0) else bFoundryStandTick = false end
end
function foundry_PathAgain(a, w)
local po, p = w.po, tFoundryPace[a]
if p and p.kind ~= 'flee' then p = nil end
Ai_CommandClearAll(a)
local h = Ai_Command(a, 'PathMove', po.to, po.speed * (p and p.f or 1), po.mode, 'closestnode', po.pri)
if h and tFoundryArriveCb[a] then Event_AiCommandStatus(tFoundryArriveCb[a], 'b', a, h, 3) end
w.h = h
return h
end
function foundry_StandStep(a, w)
local po = w.po
if w.b then
if foundry_GoingBack(a, w) then return true end
local h = foundry_PathAgain(a, w)
foundry_Note('flee: ' .. a .. ' sent on along ' .. po.to .. ' from there' .. (h and '' or ': PathMove REFUSED'))
return true
end
local st = w.h and Ai_CommandStatus and Ai_CommandStatus(a, w.h)
if st == 3 then return false end                    -- (done: its own event gives "arrived:")
local n = foundry_Standing(a, w)
if not n or n == 0 then return true end
local p = tFoundryPace[a]
if p and p.kind ~= 'flee' then p = nil end
local de = po.pend and foundry_FollowDist(w.lx, w.lz, po.pend[1], po.pend[2])
if de and ((de < 3 and n >= 2) or (de < 6 and w.tries >= 2)) then
if not (p and p.arrivedSaid) then
if p then p.arrivedSaid = true end
foundry_Note('flee: ' .. a .. ' standing at the end of ' .. po.to .. ' (' .. foundry_Tenths(de) .. ' m): arrived'
             .. (tFoundryArriveCb[a] and ', its moment given' or ''))
if tFoundryArriveCb[a] then Event_RelativeTimer(tFoundryArriveCb[a], 'b', 0.01) end
end
return false
end
if n < w.wait then return true end
local s, how = foundry_StandSaid(a, w, st)
local k, nn, past = foundry_FleeNode(a, po)
foundry_StandAgain(w)
local wn = foundry_Wedged(a, w)
if wn == 2 and k then
if k > 1 and foundry_SendBack(a, w, po.pts[k * 2 - 3], po.py and po.py[k - 1] or 0, po.pts[k * 2 - 2], 'back to node ' .. (k - 1)) then return true end
local i = (k < nn) and k + 1 or k
if k == 1 and foundry_SendAside(a, w, po.pts[i * 2 - 1], po.pts[i * 2]) then return true end
end
if wn >= 4 then foundry_PutAhead(a, w, po, wn >= 6) end
local h = foundry_PathAgain(a, w)
foundry_Note('flee: ' .. a .. ' ' .. s .. ' on ' .. po.to .. how .. ': path given again (' .. w.tries .. ')'
             .. (k and (', nearest node ' .. k .. ' of ' .. nn .. (past and ', behind him' or ', ahead')) or '')
             .. (de and (', ' .. foundry_Tenths(de) .. ' m from its end') or '') .. (h and '' or ': PathMove REFUSED'))
return true
end
function foundry_PathOf(a, o)
tFoundryPathOf[a] = { to = o.to, speed = tonumber(o.speed) or 1, mode = o.pargs[1] or 'oneway', pri = o.pargs[3], pts = o.pts, py = o.py, pend = o.pend }
end
-- 0.588 (Tunnel Rat: the ace ran out, then back): the node of his path
-- nearest him, how many, and whether he is past it toward the next (a
-- PathMove from the closest node then sends him back to it)
function foundry_FleeNode(a, po)
if not po or not po.pts then return nil end
local x, y, z = Actor_GetPosition(a)
if not x then return nil end
local n = table.getn(po.pts) / 2
local best, bd = nil, nil
for i = 1, n do
local dx, dz = po.pts[i * 2 - 1] - x, po.pts[i * 2] - z
local d2 = dx * dx + dz * dz
if not bd or d2 < bd then best, bd = i, d2 end
end
local past = false
local nxt = best + 1
if nxt > n and po.mode ~= 'oneway' then nxt = 1 end   -- a looping path goes on to its first node
if nxt <= n and nxt ~= best then
local nx, nz = po.pts[nxt * 2 - 1] - po.pts[best * 2 - 1], po.pts[nxt * 2] - po.pts[best * 2]
if (x - po.pts[best * 2 - 1]) * nx + (z - po.pts[best * 2]) * nz > 0 then past = true end
end
return best, n, past
end
-- 0.588: one getting further from the end of his oneway path for 2 s or
-- more is said, once each time (how far, which node is nearest)
function foundry_FleeBack(a, p, po)
if not po then return end
-- 0.593: sent down another path (Signal's runner, his car wrecked): measured
-- afresh, or the last one's end makes the new one look like a retreat
if p.backOn ~= po then p.backOn = po p.best = nil p.back = 0 p.saidBack = false p.arrivedSaid = nil end
local x, y, z = Actor_GetPosition(a)
if not x then return end
-- 0.590 (Sanctuary: a courier ran three circles before making for his bike):
-- over 12 s, 30 m or more run but under 8 m got anywhere is circling, said
-- once each time (where, how far run, the nearest node)
p.trail = p.trail or {}
table.insert(p.trail, { x, z })
if table.getn(p.trail) > 13 then table.remove(p.trail, 1) end
if table.getn(p.trail) >= 13 then
local run = 0
for i = 2, 13 do
local dx, dz = p.trail[i][1] - p.trail[i - 1][1], p.trail[i][2] - p.trail[i - 1][2]
run = run + foundry_Root(dx * dx + dz * dz)
end
local gx, gz = x - p.trail[1][1], z - p.trail[1][2]
local got = foundry_Root(gx * gx + gz * gz)
if run >= 30 and got < 8 then
if not p.saidCircle then
p.saidCircle = true
local k, n, past = foundry_FleeNode(a, po)
foundry_Note('flee: ' .. tostring(a) .. ' circling: ' .. foundry_Tenths(run) .. ' m run in 12 s, '
             .. foundry_Tenths(got) .. ' m got, at (' .. foundry_Tenths(x) .. ', ' .. foundry_Tenths(z) .. ') on ' .. po.to
             .. (k and (', nearest node ' .. k .. ' of ' .. n) or '') .. (Foundry_AiAlert and (', alert ' .. tostring(Foundry_AiAlert(a))) or ''))
end
elseif got >= 15 then p.saidCircle = false end
end
if not po.pend then return end
local de = foundry_Root((x - po.pend[1]) * (x - po.pend[1]) + (z - po.pend[2]) * (z - po.pend[2]))
-- 0.590: within 3 m of his oneway path's end he has arrived (the moment, if
-- one waits on it), whatever became of the command's status
if de < 3 and po.mode == 'oneway' and not p.arrivedSaid then
p.arrivedSaid = true
foundry_Note('flee: ' .. tostring(a) .. ' at the end of ' .. po.to .. ' (' .. foundry_Tenths(de) .. ' m): arrived'
             .. (tFoundryArriveCb[a] and ', its moment given' or ''))
if tFoundryArriveCb[a] then Event_RelativeTimer(tFoundryArriveCb[a], 'b', 0.01) end
end
if not p.best or de < p.best then p.best = de p.back = 0 p.saidBack = false return end
if de > p.best + 2 then p.back = (p.back or 0) + 1 else p.back = 0 end
if p.back >= 2 and not p.saidBack then
p.saidBack = true
local k, n, past = foundry_FleeNode(a, po)
foundry_Note('flee: ' .. tostring(a) .. ' turned back: ' .. foundry_Tenths(de - p.best) .. ' m further from the end of '
             .. po.to .. ' than at his closest (' .. foundry_Tenths(de) .. ' m)'
             .. (k and (', nearest node ' .. k .. ' of ' .. n .. (past and ', behind him' or ', ahead')) or ''))
end
end
function foundry_FleeStep(a, p)
local d, own, ps = foundry_PaceLook(a, p)
local po = tFoundryPathOf[a]
p.since = p.since + 1
p.told = p.told + 1
if tFoundryStand[a] and tFoundryStand[a].b then return end      -- (0.608: sent back, wedged)
foundry_FleeBack(a, p, po)
if not d or not po or d > 150 or ps < 2 or own < 0.5 then return end   -- (one standing: subdued, waiting, arrived)
local foot = foundry_OnFoot(a)
local base = po.speed
local top = 2
if not foot then top = 4 end
if p.mode == 'run' and foot and base < 1 then base = 1 end
local cur = base * p.f
local new = cur
if p.mode == 'catchable' then
if own > ps * 0.92 then new = cur * 0.85
elseif own < ps * 0.7 then new = cur * 1.2 end
if foot and p.f == 1 and base < 1 and new < 1 then new = 1 end   -- faster than a walk to start with
elseif cur < base then new = base end
if new > top then new = top end
if new < 0.3 then new = 0.3 end
local k, n, past = foundry_FleeNode(a, po)
if p.since >= 3 and (new > cur * 1.08 or new < cur * 0.92) and past then
-- 0.588: not now: the nearest node is behind him (closestnode would turn him back)
if not p.heldSaid then
p.heldSaid = true
foundry_Note('flee: ' .. tostring(a) .. ' speed change held: nearest node ' .. k .. ' of ' .. n .. ' is behind him')
end
elseif p.since >= 3 and (new > cur * 1.08 or new < cur * 0.92) then
p.since = 0
p.heldSaid = false
p.f = new / po.speed
Ai_CommandClearAll(a)
local h = Ai_Command(a, 'PathMove', po.to, new, po.mode, 'closestnode', po.pri)
-- 0.590 (Sanctuary: courier3's bike waited on "arrived:", which watched the
-- first PathMove's handle; each re-issue left it on a cleared command, so he
-- never boarded): his arrival watched on the new one, as his drive watch
if h and tFoundryArriveCb[a] then Event_AiCommandStatus(tFoundryArriveCb[a], 'b', a, h, 3) end
if h and tFoundryDrives[a] then tFoundryDrives[a].h = h end
if h and tFoundryStand[a] then tFoundryStand[a].h = h end
p.told = 10
end
if p.told >= 10 then
p.told = 0
foundry_Note('flee: ' .. tostring(a) .. (foot and ' running ' or ' driving ') .. foundry_Tenths(own) .. ' m/s, player '
             .. foundry_Tenths(ps) .. ' m/s, ' .. foundry_Tenths(d) .. ' m ahead (path ' .. po.to .. ' at speed '
             .. foundry_Tenths(po.speed * p.f) .. ', ' .. p.mode .. ')')
end
end
-- 0.513: a drive test ("drive_test"): one crewed vehicle put back where it
-- stood before each form of order, given it, and watched "seconds" s: moved,
-- top speed (Actor_GetVelocity, m/s), the command's status (2 running, 3
-- done, 4 failed), the handle. First what the path is to the game
-- (Utility_GetDistantSpawnPointOnPath: found or not, its heading there).
function foundry_DriveTestForms()
local function drv(v)
local t = ActorVehicle_GetRiderList(v, true, false, false)
if type(t) == 'table' then for i, r in pairs(t) do return r end end
return nil
end
return {
{ 'queued PathMove 1.0 oneway closestnode hiPri (Foundry before 0.513)', function(v, p) return Ai_CommandQueue(v, 'PathMove', p, 1.0, 'oneway', 'closestnode', 'hiPri') end },
{ "PathMove '1.0' medPri (most common in retail, allies2_tank01)", function(v, p) return Ai_Command(v, 'PathMove', p, '1.0', 'medPri') end },
{ 'PathMove 1.0 oneway firstnode medPri', function(v, p) return Ai_Command(v, 'PathMove', p, 1.0, 'oneway', 'firstnode', 'medPri') end },
{ 'PathMove 1.0 oneway closestnode, no priority (retail drive-in, SpawnVeh)', function(v, p) return Ai_Command(v, 'PathMove', p, 1.0, 'oneway', 'closestnode') end },
{ 'PathMove with nothing more (defaults: speed 0.5, one way, first node)', function(v, p) return Ai_Command(v, 'PathMove', p) end },
{ 'PathMove 1.0 oneway closestnode hiPri to the DRIVER', function(v, p) local d = drv(v) return d and Ai_Command(d, 'PathMove', p, 1.0, 'oneway', 'closestnode', 'hiPri') end },
{ 'MoveToActor player0 1.0 within 10 m hiPri (control)', function(v, p) return Ai_Command(v, 'MoveToActor', 'player0', 1.0, 10, 'hiPri') end },
{ 'Follow player0 10 m hiPri (control: Follow drives in Gaza)', function(v, p) return Ai_Command(v, 'Follow', 'player0', 10, 'hiPri') end },
}
end
function foundry_DriveTest(a)
local v, p = a.vehicle, a.path
if not Utility_DoesActorExist(v) then foundry_Note('drive test: ' .. v .. ' is not in the world') return end
a.x0, a.y0, a.z0 = Actor_GetPosition(v)
a.yaw0 = Actor_GetYaw and Actor_GetYaw(v) or 0
a.forms, a.i, a.results = foundry_DriveTestForms(), 0, {}
Utility_SetSporeAllowHibernation(v, false)
local t = ActorVehicle_GetRiderList(v, true, false, false)
local d = nil
if type(t) == 'table' then for i, r in pairs(t) do d = r break end end
foundry_Note('drive test: ' .. v .. ' (' .. tostring(Actor_GetType(v)) .. ') at (' .. foundry_Tenths(a.x0) .. ', '
             .. foundry_Tenths(a.z0) .. ') yaw ' .. foundry_Tenths(a.yaw0) .. ', driver ' .. tostring(d)
             .. ', dormant ' .. tostring(Actor_IsDormant and Actor_IsDormant(v)) .. '; ' .. table.getn(a.forms) .. ' forms, '
             .. a.seconds .. ' s each, on ' .. p)
for k, dist in ipairs({ 0, 50, 200 }) do
local ok, px, py, pz, pyaw = Utility_GetDistantSpawnPointOnPath(p, a.x0, a.y0, a.z0, dist)
foundry_Note('drive test: path ' .. p .. ', a point ' .. dist .. ' m on: ' .. (ok and ('(' .. foundry_Tenths(px) .. ', '
             .. foundry_Tenths(py) .. ', ' .. foundry_Tenths(pz) .. ') heading ' .. foundry_Tenths(pyaw)) or ('NONE (' .. tostring(ok) .. ')')))
end
foundry_DriveTestNext(a)
end
function foundry_DriveTestNext(a)
local v = a.vehicle
a.i = a.i + 1
local f = a.forms[a.i]
if not f or not Utility_DoesActorExist(v) or not Actor_IsAlive(v) then
foundry_Note('drive test: done; ' .. table.getn(a.results) .. ' forms tried')
for k, r in ipairs(a.results) do foundry_Note('drive test result ' .. r) end
return
end
Ai_CommandClearAll(v)
Ai_Unanchor(v)
Actor_SetPosition(v, a.x0, a.y0 + 0.3, a.z0)
if Actor_SetYaw then Actor_SetYaw(v, a.yaw0) end
a.t, a.top, a.far, a.h, a.st = -1, 0, 0, nil, nil
Event_RelativeTimer(a.tcb, 'b', 1.0)
end
function foundry_DriveTestTick(a)
if bFoundryOver then return end
local v, f = a.vehicle, a.forms[a.i]
if not Utility_DoesActorExist(v) or not Actor_IsAlive(v) then foundry_DriveTestNext(a) return end
if a.t < 0 then
-- 0.519: measured from where it stands after the reset (the reset doesn't always put it back; Gaza's
-- forms 2-6 read 1129 m DROVE at 0.1 m/s), and judged by its top speed too
a.sx, a.sy, a.sz = Actor_GetPosition(v)
a.h = f[2](v, a.path)
a.t = 0
foundry_Note('drive test ' .. a.i .. ': ' .. f[1] .. ': handle ' .. tostring(a.h))
Event_RelativeTimer(a.tcb, 'b', 1.0)
return
end
a.t = a.t + 1
local x, y, z = Actor_GetPosition(v)
local m = foundry_Root((x - a.sx) * (x - a.sx) + (z - a.sz) * (z - a.sz))
if m > a.far then a.far = m end
local sp = Actor_GetVelocity and Actor_GetVelocity(v) or 0
if sp and sp > a.top then a.top = sp end
a.st = a.h and Ai_CommandStatus and Ai_CommandStatus(v, a.h)
if a.t == 2 or a.t == a.seconds then
foundry_Note('drive test ' .. a.i .. ' at ' .. a.t .. ' s: ' .. foundry_Tenths(m) .. ' m from the start, '
             .. foundry_Tenths(sp) .. ' m/s, status ' .. tostring(a.st) .. ', yaw ' .. foundry_Tenths(Actor_GetYaw and Actor_GetYaw(v)))
end
if a.t >= a.seconds then
table.insert(a.results, a.i .. ': ' .. ((a.far >= 10 and a.top >= 2) and 'DROVE' or 'did not drive') .. ' ' .. foundry_Tenths(a.far)
             .. ' m (top ' .. foundry_Tenths(a.top) .. ' m/s, status ' .. tostring(a.st) .. ', handle ' .. tostring(a.h) .. '): ' .. f[1])
foundry_DriveTestNext(a)
else
Event_RelativeTimer(a.tcb, 'b', 1.0)
end
end
-- 0.512: a pursuit (the "pursue" action). Made ones: helicopters behind
-- the player (Utility_GetPointBehindPlayer) 250 m on, 50 m over the ground,
-- given Attack at once (retail's nw_china6 Hind); ground ones on the
-- player's route 120 to 250 m back, else 150 m behind him. All kept awake,
-- put on "side" (riders too), Attack hiPri again every "every" s while
-- within "range", for "seconds"; a ground one past "catch" m is put on
-- the route back. Every 3 s a line each: where, how far, its order, engaging.
-- 0.596: chasing vehicles have their driver and gunner (The Exchange, user: "the
-- IDF Humvees that chase you need to have gunners in them"; in the logs the
-- ones placed far off had none, or nobody at all). A vehicle that goes to
-- sleep writes its riders' own numbers over its RiderOccupant_X (0x163F30) and
-- on waking seats whoever they still name (0x1673D0, 0x174400); one who can't
-- be woken leaves the seat empty. So from the contract's start each vehicle a
-- pursue, or a drop that attacks, will use is looked at every second, awake
-- ones only: a seat empty 2 s gets its own man back if he's on foot within
-- 15 m, else a new one from the vehicle's own template, out of the player's
-- sight (150 m off or not faced) unless the chase has been on for 4 s. Made
-- under the ground and seated at once, as retail's Spawn_VehicleWithRiders.
-- ActorVehicle_ReceiveRider (0x117830) knows 'PASSENGER' only (the free seat
-- with the highest riderPriority, never the driver's: the gunner's, 10); any
-- other word is the driver's seat. One killed or taken captive is never
-- replaced.
-- 0.599: one seen aboard in the chase is kept awake too (only those put in
-- were), and one gone from the world without being seen dead or captive is
-- replaced by the same rules (he was taken for lost before), as is one who
-- got out and is over 15 m off for 6 s (nobody sends him back). Only those
-- seated count toward the 6; three in a row who can't be seated end it. A
-- later chase (a drop, then a pursue) has its own 6.
-- 0.600: riders are listed as handles, and Utility_DoesActorExist (0x11B2A0)
-- is true for any handle, its actor gone or not. One gone (Actor_IsAlive
-- false then, 0x11D780) was so taken for killed and never replaced; one
-- asleep (alive by his template's hitPoints) was "put back" every 2 s, which
-- ActorVehicle_ReceiveRider doesn't do with someone asleep (0x113BA0), and no
-- one else was made. Gone is told by Actor_GetPosition (nothing, 0x116310)
-- now; one asleep out of his seat is removed, then another put in.
-- 0.601: one killed or taken captive BEFORE the chase (q.was) is replaced once
-- it starts, by the same rules, a body still in the seat removed first. One
-- lost once the chase is on still isn't.
tFoundryCrews = {}
function foundry_CrewsStart()
for i, a in ipairs(tFoundryActions) do
for j, c in ipairs(a.crews or {}) do foundry_CrewAdd(c.v, c) end
end
end
function foundry_CrewAdd(v, c)
if not tFoundryCrews[v] then
tFoundryCrews[v] = { v = v, want = { d = c.cd, g = c.cg }, who = {}, lost = {}, miss = { d = 0, g = 0 },
                     awake = {}, out = {}, was = {}, cleared = {}, made = 0, n = 0, fails = 0, t = 0 }
end
if not bFoundryCrewTick then bFoundryCrewTick = true Event_RelativeTimer('foundry_CrewTick', 'b', 1.0) end
return tFoundryCrews[v]
end
function foundry_CrewHunt(v, c, side, what)
local q = foundry_CrewAdd(v, c)
if side then q.side = side end
if not q.hunt then
q.t = 0
for i, k in ipairs({ 'd', 'g' }) do          -- (lost in the last second, not looked at yet, is before it too)
local r = q.want[k] and Utility_DoesActorExist(v) and (foundry_CrewSeat(v, k) or (q.who[k] and q.who[k].a))
local s = r and foundry_CrewState(r)
q.was[k] = q.lost[k] or (s == 'dead' and 'killed') or (s == 'captive' and 'taken captive') or nil
q.lost[k] = nil
end
end
q.hunt, q.most, q.fails, q.gave = what, q.made + 6, 0, nil      -- (each chase has its own 6)
if Utility_DoesActorExist(v) and Actor_IsAlive(v) then
for i, k in ipairs({ 'd', 'g' }) do
local r = q.want[k] and foundry_CrewSeat(v, k)
if r then foundry_CrewAwake(q, k, r) end
end
foundry_Note('crew: ' .. v .. ' at the start of the chase (' .. what .. '): ' .. foundry_DriveRiders(v))
end
end
-- 0.599: whoever sits there in the chase isn't put to sleep
function foundry_CrewAwake(q, k, r)
local i = Utility_GetActorAsInt(r)
if not q.hunt or q.awake[k] == i then return end
q.awake[k] = i
Utility_SetSporeAllowHibernation(r, false)
end
function foundry_CrewSeat(v, k)
local t = ActorVehicle_GetRiderList(v, k == 'd', k == 'g', false)
if type(t) == 'table' then for i, r in pairs(t) do return r end end
return nil
end
tFoundrySeatWord = { d = 'driver', g = 'gunner' }
-- 0.600: when, how far from the player, and the vehicle's state, for the log
function foundry_CrewWhen(q)
return (q.hunt and (q.t .. ' s into the chase') or 'before the chase') .. ', ' .. foundry_Tenths(foundry_Apart(q.v, 'player0'))
       .. ' m from the player, vehicle health ' .. foundry_Tenths(Actor_GetHitPoints(q.v))
end
function foundry_CrewLost(q, k, why)
q.lost[k] = why
foundry_Note('crew: ' .. q.v .. ': its ' .. tFoundrySeatWord[k] .. ' ' .. why .. (q.hunt and ', not replaced' or ' before the chase: another when it starts') .. ' ('
             .. foundry_CrewWhen(q) .. ')')
end
-- 0.600: 'gone' | 'dead' | 'captive' | 'asleep' | 'up' (never Utility_DoesActorExist: true for any handle)
function foundry_CrewState(a)
if not Actor_GetPosition(a) then return 'gone' end
if not Actor_IsAlive(a) then return 'dead' end
if Actor_IsSubdued(a) then return 'captive' end
if Actor_IsDormant and Actor_IsDormant(a) then return 'asleep' end
return 'up'
end
function foundry_CrewPut(q, k, r, how)
ActorVehicle_ReceiveRider(q.v, r, k == 'd' and 'DRIVER' or 'PASSENGER')
if q.side then Ai_SetFaction(r, q.side) end
foundry_CrewAwake(q, k, r)
q.miss[k] = 0
local now = foundry_CrewSeat(q.v, k)
foundry_Note('crew: ' .. q.v .. ' had no ' .. tFoundrySeatWord[k] .. ': ' .. how .. ', '
             .. foundry_Tenths(foundry_Apart(q.v, 'player0')) .. ' m from the player'
             .. (q.hunt and (', ' .. q.t .. ' s into the chase') or ', before the chase') .. '; '
             .. (now and 'seated' or ('NOT seated' .. (Ai_IsPassenger(r) and ', in another seat' or ', not aboard')))
             .. ' (' .. foundry_DriveRiders(q.v) .. ')')
end
function foundry_CrewLook(q, k, unseen)
local v, w = q.v, q.who[k]
local r = foundry_CrewSeat(v, k)
local body = r and q.was[k] and not Actor_IsAlive(r) and r
if body then r = nil end
if r then
if not Actor_IsAlive(r) then foundry_CrewLost(q, k, 'killed') return end
q.was[k] = nil
if q.miss[k] > 0 and w then foundry_Note('crew: ' .. v .. ': its ' .. tFoundrySeatWord[k] .. ' is in the seat again (' .. foundry_CrewWhen(q) .. ')') end
q.who[k], q.miss[k], q.out[k] = { a = r, hunt = q.hunt }, 0, nil
foundry_CrewAwake(q, k, r)
return
end
local s = w and foundry_CrewState(w.a)
if q.was[k] and (body or s == 'dead' or s == 'captive') then w, s, q.who[k] = nil, nil, nil end
if s == 'dead' then foundry_CrewLost(q, k, 'killed') return end
if s == 'captive' then foundry_CrewLost(q, k, 'taken captive') return end
if s == 'gone' then
foundry_Note('crew: ' .. v .. ': its ' .. tFoundrySeatWord[k] .. ' (' .. tostring(w.a) .. ') gone, not killed, ' .. foundry_CrewWhen(q) .. ': another is put in')
w, q.who[k] = nil, nil
end
if q.miss[k] == 0 and not (s == 'gone') then
foundry_Note('crew: ' .. v .. ': ' .. (w and ('its ' .. tFoundrySeatWord[k] .. ' (' .. tostring(w.a) .. ') out of the seat, '
             .. (s == 'asleep' and 'asleep' or 'awake') .. ', ' .. foundry_Tenths(foundry_Apart(w.a, v)) .. ' m off')
             or (q.was[k] and ('its ' .. tFoundrySeatWord[k] .. ' was ' .. q.was[k] .. ' before the chase')
             or ('no ' .. tFoundrySeatWord[k] .. ' in the seat, none seen there before'))) .. ' (' .. foundry_CrewWhen(q) .. ')')
end
q.miss[k] = q.miss[k] + 1
if q.miss[k] < 2 then return end
local d = tFoundryDrives[v]
if k == 'd' and d and d.crew then return end      -- someone is on his way to the wheel (foundry_CrewCheck)
if not unseen and not (q.hunt and q.t >= 4) then return end
if body and not q.cleared[k] then          -- (his seat is free from the next look; taken out once)
q.cleared[k] = true
foundry_Note('crew: ' .. v .. ': the body of its ' .. tFoundrySeatWord[k] .. ' taken out of the seat')
Actor_Remove(body)
return
end
if s == 'asleep' then
Actor_Remove(w.a)
foundry_Note('crew: ' .. v .. ': its ' .. tFoundrySeatWord[k] .. ' asleep out of the seat, taken away: another is put in')
w, q.who[k] = nil, nil
end
if w then
local m = foundry_Apart(w.a, v)
q.backs = q.backs or {}
local backs = q.backs[Utility_GetActorAsInt(w.a)] or 0
if m and m <= 15 and q.fails < 3 and not Ai_IsPassenger(w.a) and backs >= 2 then
-- 0.616: out again after being put back twice: he stays on foot and
-- fights there (put back every few seconds, he was seen climbing out
-- over and over); another is put in only once he's 15 m off for 6 s
if backs == 2 then
q.backs[Utility_GetActorAsInt(w.a)] = 3
foundry_Note('crew: ' .. v .. ': its ' .. tFoundrySeatWord[k] .. ' out again after being put back twice: left on foot')
end
elseif m and m <= 15 and q.fails < 3 and not Ai_IsPassenger(w.a) then
q.backs[Utility_GetActorAsInt(w.a)] = backs + 1
Ai_CommandClearAll(w.a)
foundry_CrewPut(q, k, w.a, 'its own, on foot ' .. foundry_Tenths(m) .. ' m off, put back')
if not foundry_CrewSeat(v, k) then q.fails = q.fails + 1 end
return
end
if q.hunt then                  -- (he got out and is further off: time to come back, then another)
q.out[k] = (q.out[k] or 0) + 1
if q.out[k] < 6 then return end
foundry_Note('crew: ' .. v .. ': its ' .. tFoundrySeatWord[k] .. ' got out and is ' .. (m and foundry_Tenths(m) or '?') .. ' m off: another is put in')
end
end
if q.made >= (q.most or 6) or q.fails >= 3 then
if not q.gave then
q.gave = true
foundry_Note('crew: ' .. v .. ': NO ' .. tFoundrySeatWord[k] .. ' after ' .. q.made .. ' put in, ' .. q.fails .. ' not seated: given up')
end
return
end
q.n = q.n + 1
local n = 'foundry_crew_' .. v .. '_' .. k .. q.n
local x, y, z = Actor_GetPosition(v)
Mission_Spawn(q.want[k], n, x, y - 30, z, 0)
if not Utility_DoesActorExist(n) then
foundry_Note('crew: ' .. v .. ' has no ' .. tFoundrySeatWord[k] .. ' and ' .. q.want[k] .. ' could NOT be made')
q.fails = q.fails + 1
q.miss[k] = 0
return
end
table.insert(tFoundryMade, n)
foundry_CrewPut(q, k, n, (q.was[k] and ('its ' .. tFoundrySeatWord[k] .. ' was ' .. q.was[k] .. ' before the chase: ') or '')
                .. 'a new one (' .. q.want[k] .. ')')
if foundry_CrewSeat(v, k) then
q.was[k] = nil
q.who[k], q.out[k] = { a = n, hunt = q.hunt }, nil
q.made, q.fails = q.made + 1, 0
else
q.fails = q.fails + 1
if not Ai_IsPassenger(n) then Actor_Remove(n) end
end
end
function foundry_CrewTick()
bFoundryCrewTick = false
if bFoundryOver then return end
local any = false
local pv = Utility_GetActorsVehicle and Utility_GetActorsVehicle('player0')
pv = pv and Utility_GetActorAsInt(pv)
for v, q in pairs(tFoundryCrews) do
if not Utility_DoesActorExist(v) then
any = true                                -- (0.599: the chase is counted while it's in the world)
elseif not Actor_IsAlive(v) then
tFoundryCrews[v] = nil
elseif pv and Utility_GetActorAsInt(v) == pv then
foundry_Note('crew: ' .. v .. ' taken by the player: no longer looked after')
tFoundryCrews[v] = nil
else
any = true
if q.hunt then q.t = q.t + 1 end
local ty = Actor_GetType(v)
if ty ~= 'TYPE_VEHICLE_HELICOPTER_GENERAL' and ty ~= 'TYPE_VEHICLE_AIRPLANE_GENERAL'
   and (q.hunt or not (Actor_IsDormant and Actor_IsDormant(v))) then
local unseen = (foundry_Apart(v, 'player0') or 0) > 150 or not Actor_IsFacing('player0', v)
if q.want.d and not q.lost.d then foundry_CrewLook(q, 'd', unseen) end
if q.want.g and not q.lost.g then foundry_CrewLook(q, 'g', unseen) end
end
-- 0.600: and every 30 s, with how many were put in
if q.hunt and q.t > 8 and q.t >= (q.say or 30) then
q.say = q.t + 30
foundry_Note('crew: ' .. v .. ' now (' .. q.t .. ' s): ' .. foundry_DriveRiders(v) .. '; put in ' .. q.made
             .. (q.lost.d and ', driver lost' or '') .. (q.lost.g and ', gunner lost' or '') .. ' (' .. foundry_CrewWhen(q) .. ')')
end
if q.hunt and q.t == 8 then foundry_Note('crew: ' .. v .. ' 8 s into the chase: ' .. foundry_DriveRiders(v)) end
end
end
if any then bFoundryCrewTick = true Event_RelativeTimer('foundry_CrewTick', 'b', 1.0) end
end
-- 0.606: the gunner of a chasing vehicle fires (The Exchange, user: "the
-- humvees that chase you have gunners now, but the gunners don't shoot at you
-- and your truck"). Read from the game's code: an Attack given to a vehicle
-- goes to the vehicle's own AI only (0x1180D0), which leaves a gun with a
-- gunner's seat to him (weapon +0x2D8 of 2: 0x163A20, 0x69B90). He decides
-- for himself, and someone driving is judged by the vehicle's faction: a
-- civilian truck is nobody's enemy (0x67D80), and an Attack on one who isn't
-- is dropped at once (0x6C090). A grudge makes him one whatever the vehicle
-- (0x664D0): the vehicle's AI gets it from its Attack, the gunner never did.
-- So each second while the chase is on, every man at a gun is given a grudge
-- against the target and the vehicle they're in (retail's actor_Agro), for 5 s,
-- and an Attack of his own, again after 3 s while he isn't on them.
tFoundryGunners = {}
function foundry_GunHunt(v, target, what, by)
local q = tFoundryGunners[v] or { men = {} }
q.v, q.target, q.what, q.by, q.t, q.say, q.on = v, target, what, by, 0, 10, 0
tFoundryGunners[v] = q
if not bFoundryGunTick then bFoundryGunTick = true Event_RelativeTimer('foundry_GunTick', 'b', 1.0) end
end
-- the chase is over (its gunners are left on their last order)
function foundry_GunEnd(v, by)
if tFoundryGunners[v] and tFoundryGunners[v].by == by then tFoundryGunners[v] = nil end
end
-- the vehicle the target is in, or nil (the game answers someone on foot with themselves)
function foundry_GunRide(target)
local w = Utility_GetActorsVehicle and Utility_GetActorsVehicle(target)
if w and Utility_GetActorAsInt(w) ~= Utility_GetActorAsInt(target) then return w end
return nil
end
function foundry_GunEnemy(a, q, ride)
Ai_AddEnemy(a, q.target, 5)                -- (5 s: it runs out unless renewed)
if ride then Ai_AddEnemy(a, ride, 5) end
end
function foundry_GunOn(r, m, q)
if Foundry_AiTarget and q.target == 'player0' then
local level, kind, on, grudge, who = Foundry_AiTarget(r)
if not level then return false, 'no AI' end
return (on and grudge > 0) and true or false,
       (on and 'on the player or their vehicle' or ('not on the player (' .. tostring(who) .. ')')) .. ', type ' .. tostring(kind) .. ' '
       .. (tFoundryActing[kind] or 'not known') .. ', grudge ' .. foundry_Tenths(grudge)
end
local st = m.cmd and Ai_CommandStatus and Ai_CommandStatus(r, m.cmd)
return (st == 1 or st == 2), 'order status ' .. tostring(st)
end
function foundry_GunStep(q, ride)
local any, on, what = false, false, nil
for i, r in pairs(ActorVehicle_GetRiderList(q.v, false, true, false) or {}) do
if Actor_IsAlive(r) and not Actor_IsSubdued(r) then
any = true
local id = Utility_GetActorAsInt(r)
local m = q.men[id]
if not m then m = { given = 0, last = 0 } q.men[id] = m Utility_SetSporeAllowHibernation(r, false) end
foundry_GunEnemy(r, q, ride)
local mine, how = foundry_GunOn(r, m, q)
if mine then
on = true
if not m.on then
m.on = true
foundry_Note('gunner: ' .. q.v .. ': on ' .. q.target .. ' ' .. q.t .. ' s into the ' .. q.what .. ', '
             .. foundry_Tenths(foundry_Apart(q.v, q.target)) .. ' m off (' .. how .. ')')
end
else
m.on = nil
end
-- 0.616: no Attack of his own (PIJ 2's IDF gunners climbed out every 3 to 5 s,
-- each time one was given: a man told to Attack someone goes after them, out
-- of his seat); the grudge above, renewed each second, is his reason to fire
what = (what and (what .. '; ') or '') .. how .. ', grudge renewed'
end
end
return any, on, what
end
function foundry_GunTick()
bFoundryGunTick = false
if bFoundryOver then return end
local any = false
for v, q in pairs(tFoundryGunners) do
if not Utility_DoesActorExist(v) or not Utility_DoesActorExist(q.target) then
any = true
elseif not Actor_IsAlive(v) then
tFoundryGunners[v] = nil
else
local ride = foundry_GunRide(q.target)
if ride and Utility_GetActorAsInt(ride) == Utility_GetActorAsInt(v) then
tFoundryGunners[v] = nil                 -- (the target has taken it)
else
any = true
q.t = q.t + 1
foundry_GunEnemy(v, q, ride)
local man, on, what = foundry_GunStep(q, ride)
if on then q.on = q.on + 1 end
-- one line each 10 s for the first 60 s (what he hit shows in the target's health)
if q.t >= q.say and q.t <= 60 then
q.say = q.t + 10
local hp = Actor_GetHitPoints(ride or q.target)
foundry_Note('gunner: ' .. v .. ' ' .. q.t .. ' s into the ' .. q.what .. ', ' .. foundry_Tenths(foundry_Apart(v, q.target)) .. ' m from ' .. q.target
             .. ': ' .. (man and what or 'NOBODY at the gun') .. '; on them ' .. q.on .. ' of the last 10 s; '
             .. (ride and 'their vehicle' or q.target) .. ' at ' .. foundry_Tenths(hp) .. ' health'
             .. (q.hp and (' (' .. foundry_Tenths(q.hp) .. ' at the last line)') or ''))
q.hp, q.on = hp, 0
end
end
end
end
if any then bFoundryGunTick = true Event_RelativeTimer('foundry_GunTick', 'b', 1.0) end
end
function foundry_PursueSide(a, n)
if not a.side then return end
Ai_SetFaction(n, a.side)
if ActorVehicle_GetRiderList then
local t = ActorVehicle_GetRiderList(n, true, true, true)
if type(t) == 'table' then for i, r in pairs(t) do Ai_SetFaction(r, a.side) end end
end
end
function foundry_Pursue(a)
a.list, a.air, a.gone, a.far, a.given, a.put, a.t, a.nextorder = {}, {}, {}, {}, {}, {}, 0, 0
for j, n in ipairs(a.targets) do
if Utility_DoesActorExist(n) then table.insert(a.list, n)
else foundry_Note('pursue: ' .. n .. ' is not in the world, left out') end
end
local px, py, pz = Actor_GetPosition('player0')
local yaw = Actor_GetYaw and Actor_GetYaw('player0') or 0
for j, s in ipairs(a.spawns) do
for c = 1, s.count do
local n = a.prefix .. j .. '_' .. c
local x, y, z, how
if s.air then
local d = 250 + 50 * (c - 1)
if d > 400 then d = 400 end
x, y, z = Utility_GetPointBehindPlayer(d, 0)
local g = Utility_GetTerrainHeightAtXZ and Utility_GetTerrainHeightAtXZ(x, z) or py
y = (g or py) + 50
how = 'flying 50 m up, ' .. foundry_Tenths(foundry_FollowDist(x, z, px, pz)) .. ' m behind the player'
else
local q = foundry_CrumbBack('player0', 120 + 15 * (c - 1), 250 + 15 * (c - 1))
if q then
x, y, z = q[1], q[2] + 0.5, q[3]
how = 'on the route of the player, ' .. foundry_Tenths(foundry_FollowDist(x, z, px, pz)) .. ' m back'
else
x, y, z = Utility_GetPointBehindPlayer(150 + 15 * (c - 1), 0)
local g = Utility_GetTerrainHeightAtXZ and Utility_GetTerrainHeightAtXZ(x, z) or py
y = (g or py) + 1
how = foundry_Tenths(foundry_FollowDist(x, z, px, pz)) .. ' m behind the player (no route of his that far back yet)'
end
end
if x then
Mission_Spawn(s.template, n, x, y, z, yaw)
table.insert(tFoundryMade, n)
table.insert(a.list, n)
a.air[n] = s.air
if s.cd or s.cg then foundry_CrewHunt(n, s, a.side, 'pursue') end
foundry_Note('pursue: ' .. n .. ' (' .. s.template .. ') made ' .. how)
end
end
end
for j, n in ipairs(a.list) do
if Utility_DoesActorExist(n) then
Utility_SetSporeAllowHibernation(n, false)
foundry_PursueSide(a, n)
local ty = Actor_GetType(n)
if ty == 'TYPE_VEHICLE_HELICOPTER_GENERAL' or ty == 'TYPE_VEHICLE_AIRPLANE_GENERAL' then a.air[n] = true end
end
end
for j, c in ipairs(a.crews or {}) do foundry_CrewHunt(c.v, c, a.side, 'pursue') end
for j, n in ipairs(a.list) do foundry_GunHunt(n, a.target, 'pursue', a) end
foundry_Note('pursue: ' .. table.getn(a.list) .. ' after ' .. a.target .. (a.side and (' as ' .. a.side) or '') .. ' for '
             .. a.seconds .. ' s (Attack every ' .. a.every .. ' s within ' .. a.range .. ' m'
             .. (a.catch > 0 and (', ground ones brought up from ' .. a.catch .. ' m behind') or '') .. ')')
foundry_PursueTick(a)
end
function foundry_PursueTick(a)
if bFoundryOver then return end
local tx, ty, tz = Actor_GetPosition(a.target)
local order = a.t >= a.nextorder and a.t < a.seconds
if order then a.nextorder = a.t + a.every end
local report = a.t >= (a.nextreport or 0)
if report then a.nextreport = a.t + 3 end
local alive = 0
for j, n in ipairs(a.list) do
if a.gone[n] then
elseif not Utility_DoesActorExist(n) then
a.gone[n] = true
foundry_Note('pursue: ' .. n .. ' LOST: gone from the world (despawned or removed)')
elseif not Actor_IsAlive(n) then
a.gone[n] = true
foundry_Note('pursue: ' .. n .. ' destroyed')
else
alive = alive + 1
if a.t <= 2 then foundry_PursueSide(a, n) end
local x, y, z = Actor_GetPosition(n)
local d = foundry_FollowDist(x, z, tx, tz)
if d > a.range then
if not a.far[n] then a.far[n] = true foundry_Note('pursue: ' .. n .. ' ' .. foundry_Tenths(d) .. ' m from ' .. a.target .. ', beyond ' .. a.range .. ' m: no Attack') end
else
a.far[n] = nil
end
local put = a.put[n]
if put and a.t >= put.at + 1 and not put.looked then
-- 0.616: checked 1 s on, as a follow's (a car's Actor_SetPosition moves the
-- actor, not always its body: it can spring back where it was)
put.looked = true
local pd = foundry_FollowDist(x, z, put.x, put.z)
if pd <= 15 then
put.fails = 0
else
put.fails = put.fails + 1
foundry_Note('pursue: ' .. n .. ' caught up but did NOT hold (' .. put.fails .. '): ' .. foundry_Tenths(pd)
             .. ' m from where it was put' .. (put.fails >= 3 and '; no more catch-ups for it' or ''))
end
end
if a.catch > 0 and not a.air[n] and d > a.catch and a.t < a.seconds and not (put and (a.t < put.at + 8 or put.fails >= 3))
   and (foundry_Apart(n, 'player0') or 0) > 60 and not Actor_IsFacing('player0', n) then
-- 0.616: brought up well inside "catch" (35 to 60% of it back along the
-- target's route), each ground one 20 m further back than the one before it,
-- turned the way the target went, out of the player's sight only, 8 s at
-- least between two. Before, all were put 120 to 250 m back: on one spot,
-- side on, and just inside a 150 m "catch", so put again every few seconds
-- (PIJ 2's IDF Humvees and bikes, "glitching forward", one over another).
local rank = 0
for k, m in ipairs(a.list) do
if m == n then break end
if not a.air[m] and not a.gone[m] then rank = rank + 1 end
end
local lo, hi = a.catch * 0.35 + 20 * rank, a.catch * 0.6 + 20 * rank
local q = foundry_CrumbBack(a.target, lo, hi)
if q then
Ai_CommandClearAll(n)
Actor_SetPosition(n, q[1], q[2] + 0.5, q[3])
if Actor_GetYaw and Actor_SetYaw then
local yaw = Actor_GetYaw(a.target)
if yaw then Actor_SetYaw(n, yaw) end
end
a.put[n] = { x = q[1], z = q[3], at = a.t, fails = put and put.fails or 0 }
a.nextorder = a.t                         -- (its Attack again at once)
foundry_Note('pursue: ' .. n .. ' caught up: ' .. foundry_Tenths(d) .. ' m behind ' .. a.target .. ', put on its route at ('
             .. foundry_Tenths(q[1]) .. ', ' .. foundry_Tenths(q[3]) .. '), ' .. foundry_Tenths(foundry_FollowDist(q[1], q[3], tx, tz))
             .. ' m back (' .. foundry_Tenths(lo) .. ' to ' .. foundry_Tenths(hi) .. ', checked in 1 s)')
x, z = q[1], q[3]
d = foundry_FollowDist(x, z, tx, tz)
end
end
if order and not a.far[n] then
Ai_Command(n, 'Attack', a.target, 'hiPri')
a.given[n] = a.t
end
if report then
local eng = Foundry_IsEngaging and Foundry_IsEngaging(n)
foundry_Note('pursue: ' .. n .. ' at (' .. foundry_Tenths(x) .. ', ' .. foundry_Tenths(z) .. '), ' .. foundry_Tenths(d)
             .. ' m from ' .. a.target .. ', ' .. (a.given[n] and ('Attack ' .. (a.t - a.given[n]) .. ' s ago') or 'no Attack yet')
             .. ', ' .. (eng == nil and 'engaging ?' or (eng and 'engaging' or 'not engaging')))
end
end
end
if alive == 0 and table.getn(a.list) > 0 then foundry_Note('pursue: over, all ' .. table.getn(a.list) .. ' down or gone') return end
if a.t >= a.seconds then for j, n in ipairs(a.list) do foundry_GunEnd(n, a) end end
if a.t == a.seconds then foundry_Note('pursue: ' .. a.seconds .. ' s up, ' .. alive .. ' left on their last orders') end
if a.t >= a.seconds + 30 then return end
a.t = a.t + 1
Event_RelativeTimer(a.pcb, 'b', 1.0)
end
-- 0.509: guarded ground, as retail's sw_sk2, each step logged
tFoundryGuarded = tFoundryGuarded or {}
function foundry_GuardWho(a)
if a.gfaction then return a.faction .. "'s people within " .. a.grange .. ' m of the player' end
local s, n = '', 0
for j, m in ipairs(a.gmembers) do n = n + 1 s = s .. (n > 1 and ', ' or '') .. m end
for j, q in ipairs(a.gsquads) do n = n + 1 s = s .. (n > 1 and ', ' or '') .. q[1] .. ':' .. q[2] end
return s
end
-- who guards it now: the faction's people near the player (alive, not
-- subdued), or the named ones and the squads' members
function foundry_Guards(a)
local out = {}
if a.gfaction then
local x, y, z = Actor_GetPosition('player0')
local t = x and Utility_GetActorsInRange('TYPE_VEHICLE_HUMAN_GENERAL', x, y, z, a.grange)
if type(t) == 'table' then
for i, h in pairs(t) do
if Actor_IsAlive(h) and not Actor_IsSubdued(h) and Ai_GetFaction(h) == a.faction then table.insert(out, h) end
end
end
else
for j, m in ipairs(a.gmembers) do
if Utility_DoesActorExist(m) and Actor_IsAlive(m) and not Actor_IsSubdued(m) then table.insert(out, m) end
end
for j, q in ipairs(a.gsquads) do
local t = Squad_GetAllActors and Squad_GetAllActors(q[1], q[2])
if type(t) == 'table' then
for i, m in pairs(t) do
if Utility_DoesActorExist(m) and Actor_IsAlive(m) and not Actor_IsSubdued(m) then table.insert(out, m) end
end
end
end
end
return out
end
-- 0.524: what Actor_GetPosition gives the watcher, against Foundry_Sees's
-- read (Gaza's The Informants: before the fix it read about (z, 0))
function foundry_SeesCheck(a, wx, wz)
local x, y, z = Actor_GetPosition(a)
if not x or not wx then return '' end
local e = foundry_Root((x - wx) * (x - wx) + (z - wz) * (z - wz))
return '; Actor_GetPosition (' .. foundry_Tenths(x) .. ', ' .. foundry_Tenths(z) .. ')'
       .. ((e > 2) and (', MISMATCH ' .. foundry_Tenths(e) .. ' m') or '')
end
-- one of them sees him (with a clear line), else the faction observes him
function foundry_GuardSees(a, tGuards)
if Foundry_Sees then
for i, g in ipairs(tGuards) do
local d, why, wx, wz, px, pz = Foundry_Sees(g, 'player0', a.gsee, 120, 4, 1, true)
if d then
return g, foundry_Tenths(d) .. ' m, ' .. tostring(why) .. ', he at (' .. foundry_Tenths(wx) .. ', '
             .. foundry_Tenths(wz) .. '), the player at (' .. foundry_Tenths(px) .. ', ' .. foundry_Tenths(pz) .. ')'
             .. foundry_SeesCheck(g, wx, wz)
end
end
return nil
end
if a.faction and Actor_IsObservedByFaction('player0', a.faction) then
return tGuards[1] or a.faction, 'observed by ' .. a.faction .. ' (no Foundry Console: no sight check)'
end
return nil
end
-- 0.605 (sw_china20: guards logged as attacking jogged beside him): the game's
-- orders are a plain queue, first in first out whatever their priority
-- (0x65DB0, 0x64150), so an Attack queued behind a Wait or a looping path never
-- ran. Attack now replaces what he was on, and is given again every 3 s while
-- his AI isn't on the player; he gets his hold or patrol back at the stand-down.
tFoundryGuardHot = tFoundryGuardHot or {}        -- who is hostile now: actor number -> his record
tFoundryOrderOf = tFoundryOrderOf or {}          -- the last order the contract gave each, by name
function foundry_GuardIsHot(a)
local id = foundry_Id(a)
return id and tFoundryGuardHot[id]
end
function foundry_GuardName(h)
if type(h) == 'string' then return h end
local id = foundry_Id(h)
for n, path in pairs(tFoundryGuardPost or {}) do
if id and foundry_Id(n) == id then return n end
end
return foundry_Name(h)
end
function foundry_GuardSay(r, s)
r.said = r.said + 1
if r.said <= 8 then foundry_Note('guard ' .. r.n .. ': ' .. s .. ((r.said == 8) and ' (no more lines for him)' or '')) end
end
-- is he on the player, and what he's on, as his AI says
function foundry_GuardOn(h, r)
if Foundry_AiTarget then
local level, kind, on, grudge, who = Foundry_AiTarget(h)
if not level then return false, 'no AI', 0 end
return (kind == 7 and on) and true or false,
       'type ' .. tostring(kind) .. ', ' .. (tFoundryActing[kind] or 'not known') .. ((kind == 7) and (': ' .. tostring(who)) or ''), grudge
end
local st = r.cmd and Ai_CommandStatus and Ai_CommandStatus(h, r.cmd)
return (st == 1 or st == 2), 'order status ' .. tostring(st), 0
end
-- one guard, each second while it's hostile; true if he's on the player
function foundry_GuardStep(h, r)
r.t = r.t + 1
Ai_AddEnemy(h, 'player0', 5)               -- (5 s: it runs out unless renewed)
local on, what, grudge = foundry_GuardOn(h, r)
if on then
r.newer = nil
if not r.on then
r.on = true
foundry_GuardSay(r, 'attacking the player (' .. foundry_Tenths(foundry_Apart(h, 'player0')) .. ' m, grudge ' .. foundry_Tenths(grudge) .. ')')
end
return true
end
r.on = false
if r.given == 0 or r.newer or r.t - r.last >= 3 then
r.given = r.given + 1
r.last, r.newer = r.t, nil
r.cmd = Ai_Command(h, 'Attack', 'player0', 'hiPri')
if r.given == 1 then foundry_GuardSay(r, 'Attack given (he was on ' .. what .. ')')
else foundry_GuardSay(r, 'not on the player (' .. what .. '): Attack given again (' .. r.given .. ')') end
end
return false
end
-- a contract's order to a man who is hostile: said, and the attack goes on; the
-- order is what he goes back to
function foundry_GuardOrdered(o)
local l = o.members
if not l and o.enc then l = {} for j, a in ipairs((tFoundryRoster[o.enc .. ':' .. o.squad] or { list = {} }).list) do l[j] = foundry_GuardName(a) end end
for j, a in ipairs(l or {}) do
tFoundryOrderOf[a] = o
local r = foundry_GuardIsHot(a)
if r then
r.newer = true
foundry_GuardSay(r, o.act .. ' order while hostile: the attack goes on over it')
end
end
end
-- what he had before: the contract's last order to him, or the path he was placed with
function foundry_GuardBack(h, r)
Ai_CommandClearAll(h)
local o = not bFoundryOver and tFoundryOrderOf[r.n]
if o and (o.act == 'hold' or o.act == 'path' or o.act == 'follow') then
local c = {}
for k, v in pairs(o) do c[k] = v end
c.members, c.squad = { r.n }, r.n
c.enc, c.delay, c.due, c.given, c.waiting, c.pending, c.wave, c.faction = nil, nil, nil, nil, nil, nil, nil, nil
foundry_Order(c)
tFoundryOrderOf[r.n] = o
return o.act .. (o.to and (' ' .. o.to) or '')
elseif o and o.act == 'move' then
Ai_Command(h, 'TacticalMove', o.to, o.mpri or 'medPri')
return 'move ' .. o.to
elseif o and o.act == 'attack' and o.target and o.target ~= 'player0' and not o.foes then
Ai_Command(h, 'Attack', o.target, 'hiPri')
return 'attack ' .. o.target
end
local path = (tFoundryGuardPost or {})[r.n]
if path and not (o and o.act ~= 'attack') then
Ai_CommandQueue(h, 'Patrol', path, '1.0', 'loPri')       -- (as the game starts a placed path: 0x6BA70)
return 'patrol ' .. path
end
return 'his own AI'
end
function foundry_GuardStandDown(z, g, why)
if g.phase ~= 'hostile' then g.phase = 'idle' return end
local n = 0
local was = g.attacking
g.attacking, g.phase, g.t, g.out, g.lastn, g.laston = {}, 'idle', 0, 0, nil, nil
for k, r in pairs(was) do tFoundryGuardHot[k] = nil end
for k, r in pairs(was) do
if Utility_DoesActorExist(r.h) and Actor_IsAlive(r.h) and not Actor_IsSubdued(r.h) then
n = n + 1
local back = foundry_GuardBack(r.h, r)
if n <= 12 then foundry_Note('guard ' .. r.n .. ': back to ' .. back) end
end
end
foundry_Note('trespass: ' .. z .. ': stood down (' .. why .. '), ' .. n .. ' guards back to their own')
end
function foundry_GuardTick()
local any = false
for z, g in pairs(tFoundryGuarded) do
any = true
local a = g.a
if bFoundryOver then
foundry_GuardStandDown(z, g, 'the contract is over')
else
local inside = tFoundryZoneAt[z] == 'in'
if inside then
g.out = 0
if g.phase == 'idle' then
local tGuards = foundry_Guards(a)
local who, why = foundry_GuardSees(a, tGuards)
if who then
g.phase, g.t = 'warned', 0
foundry_Note('trespass: ' .. z .. ': warned by ' .. foundry_GuardName(who) .. ' (' .. why .. '); '
             .. a.gwarn .. ' s to leave, ' .. table.getn(tGuards) .. ' guards')
if a.gvoice and Utility_DoesActorExist(who) then Audio_PlayVoiceover(a.gvoice, who) end
else
g.unseen = (g.unseen or 0) + 1
if g.unseen == 1 or g.unseen >= 10 then
g.unseen = 1
foundry_Note('trespass: ' .. z .. ': inside, not seen yet (' .. table.getn(tGuards) .. ' guards)')
end
end
elseif g.phase == 'warned' then
g.t = g.t + 1
if g.t >= a.gwarn then
g.phase, g.t = 'hostile', 0
foundry_Note('trespass: ' .. z .. ': hostile while inside (still in ' .. a.gwarn .. ' s after the warning)')
end
end
if g.phase == 'hostile' then
g.t = g.t + 1
local tGuards = foundry_Guards(a)
local fresh, on = 0, 0
for i, h in ipairs(tGuards) do
-- 0.526: keyed by the actor's number: a range search gives new handles
-- each time, so the same men were "new" every second (Attack queued again,
-- "116 guards" at the stand-down in Gaza's The Informants)
local k = Utility_GetActorAsInt(h)
local r = g.attacking[k]
if not r then
r = { h = h, n = foundry_GuardName(h), t = 0, last = 0, given = 0, said = 0 }
g.attacking[k] = r
fresh = fresh + 1
end
r.h = h
tFoundryGuardHot[k] = r
if foundry_GuardStep(h, r) then on = on + 1 end
end
for k, r in pairs(g.attacking) do          -- (a dead or subdued one is given nothing more)
if not Utility_DoesActorExist(r.h) or not Actor_IsAlive(r.h) or Actor_IsSubdued(r.h) then tFoundryGuardHot[k] = nil end
end
local n = table.getn(tGuards)
if fresh > 0 or n ~= g.lastn or on ~= g.laston then
g.lines = (g.lines or 0) + 1
if g.lines <= 30 then
foundry_Note('trespass: ' .. z .. ': hostile while inside, ' .. n .. ' guards, ' .. on .. ' on the player ('
             .. fresh .. ' new)')
end
end
g.laston = on
g.lastn = n
end
else
if g.phase == 'warned' then
g.phase = 'idle'
foundry_Note('trespass: ' .. z .. ': left before the warning ran out')
elseif g.phase == 'hostile' then
g.out = g.out + 1
if g.out >= a.gcalm then foundry_GuardStandDown(z, g, 'left, out ' .. g.out .. ' s') end
end
end
end
end
if any and not bFoundryOver then Event_RelativeTimer('foundry_GuardTick', 'b', 1.0) else bFoundryGuardTick = false end
end
-- the zone's owner spotting the player trespassing: logged (again 15 s later
-- at most, ten times); a "trespass:<faction>" moment is its own event
function foundry_ZoneTrespass(aActor, sFaction)
if bFoundryOver then return end
for f, n in pairs(tFoundryTrespass) do
if n >= 0 and (sFaction == nil or sFaction == f) then
tFoundryTrespass[f] = n + 1
foundry_Note('player spotted trespassing by ' .. f .. ' (' .. (n + 1) .. ')')
if n + 1 < 10 then
tFoundryTrespass[f] = -(n + 1)
Event_RelativeTimer('foundry_ZoneTrespassAgain', 'b', 15.0)
end
end
end
end
function foundry_ZoneTrespassAgain()
for f, n in pairs(tFoundryTrespass) do
if n < 0 then
tFoundryTrespass[f] = -n
Event_ActorSpottedTrespassing('foundry_ZoneTrespass', 'b', 'player0', f, TRUE)
end
end
end
function foundry_Dropped(a)
if a.landed then return end
a.landed = true
foundry_Note('drop landed: ' .. a.vehicle)
local tRiders = ActorVehicle_GetRiderList(a.vehicle, false, false, true)
-- 0.498: how many got out, and where
local n = 0
for j, r in pairs(tRiders or {}) do n = n + 1 end
local dx, dy, dz = Actor_GetPosition(a.vehicle)
foundry_Note('drop: ' .. a.vehicle .. ' unloaded ' .. n .. ' at (' .. foundry_Tenths(dx) .. ', ' .. foundry_Tenths(dz) .. ')')
foundry_DriveEnd(a.vehicle, 'landed')
-- 0.516: as retail's APCDrop_DropCallback: the squad, Exit, the TacticalMove
if a.dsq then
foundry_Note('drop: ' .. a.vehicle .. "'s riders join " .. a.dsq[1] .. ':' .. a.dsq[2]
             .. (a.dnode and (', then TacticalMove ' .. a.dnode) or ''))
end
for j, r in pairs(tRiders or {}) do
if a.dsq then foundry_SetSquad(r, a.dsq[1], a.dsq[2], 'out of ' .. a.vehicle) end
Ai_CommandQueue(r, 'Exit', 'hiPri')
if a.dsq and a.dnode then Ai_CommandQueue(r, 'TacticalMove', a.dsq[1], a.dnode) end
if a.attack then Ai_CommandQueue(r, 'Attack', 'player0', 'hiPri') end
end
if a.out then
local h = Ai_CommandQueue(a.vehicle, 'PathMove', a.out, a.ospeed, 'hiPri')
Actor_SetDieUponHibernation(a.vehicle)
foundry_Note('drop: ' .. a.vehicle .. ' leaves on ' .. a.out .. ' (PathMove ' .. a.ospeed .. ' hiPri, as retail), gone when it sleeps')
foundry_DriveStart(a.vehicle, h, 'drop out ' .. a.out, nil)
end
if tFoundryArriveCb[a.vehicle] then
for i, m in ipairs(tFoundryMoments) do
if m.kind == 'arrived' and m.name == a.vehicle then foundry_MomentHit(i) end
end
end
end
-- Spawn (retail's Mission_Spawn loops): "count" each time, every "every"
-- seconds until its "until" moment (or "most" in all), each attacking.
function foundry_SpawnStep(a)
if a.stopped or bFoundryOver then return end
if a.path then return foundry_DriveIn(a) end
local x, y, z = foundry_At(a)
if x then
for n = 1, a.count do
if a.most and a.made >= a.most then a.stopped = true break end
iFoundrySpawned = iFoundrySpawned + 1
a.made = a.made + 1
local sName = a.prefix .. iFoundrySpawned
Mission_Spawn(a.template, sName, x + n * 1.5, y, z, a.yaw)
table.insert(tFoundryMade, sName)
if a.vsq then foundry_SetSquad(sName, a.vsq[1], a.vsq[2], 'spawned') end      -- 0.517
if a.attack then Ai_CommandQueue(sName, 'Attack', 'player0', 'hiPri') end
end
end
if a.every and not a.stopped then Event_RelativeTimer(a.rcb, 'b', a.every) end
end
-- 0.508: a drive-in as retail's sw_sk1 SpawnVeh: the crewed template made on
-- its path "distance" m from the player (Utility_GetDistantSpawnPointOnPath,
-- util_Mission_SpawnAlongPath), then PathMove speed 'oneway' 'closestnode' with
-- no priority, kept awake, watched (foundry_DriveStart). No point found: its
-- "at"/"target" if given, else tried again in 3 s (retail's DelayedAPCSpawn).
function foundry_DriveIn(a)
local px, py, pz = Actor_GetPosition('player0')
local res, x, y, z, yaw = nil, nil, nil, nil, nil
if px then res, x, y, z, yaw = Utility_GetDistantSpawnPointOnPath(a.path, px, py, pz, a.pdist) end
local where = 'on ' .. a.path .. ', ' .. a.pdist .. ' m from the player'
if not res then
x, y, z = foundry_At(a)
yaw = a.yaw
where = 'at its spot (no point on ' .. a.path .. ' ' .. a.pdist .. ' m from the player)'
end
if not x then
a.tries = (a.tries or 0) + 1
foundry_Note('drive-in ' .. a.template .. ': no point on ' .. a.path .. ' ' .. a.pdist .. ' m from the player'
             .. (a.tries < 20 and ', again in 3 s' or ', given up'))
if a.tries < 20 then Event_RelativeTimer(a.rcb, 'b', 3.0) end
return
end
for n = 1, a.count do
if a.most and a.made >= a.most then a.stopped = true break end
iFoundrySpawned = iFoundrySpawned + 1
a.made = a.made + 1
local sName = a.vname or (a.prefix .. iFoundrySpawned)
local v = Mission_Spawn(a.template, sName, x + (n - 1) * 6, y, z, yaw or a.yaw)
if type(v) == 'string' then sName = v end
table.insert(tFoundryMade, sName)
if not Utility_DoesActorExist(sName) then
foundry_Note('drive-in ' .. a.template .. ': NOT made ' .. where)
else
Utility_SetSporeAllowHibernation(sName, false)
local h = Ai_CommandQueue(sName, 'PathMove', a.path, a.pspeed, 'oneway', 'closestnode')
if h and tFoundryArriveCb[sName] then Event_AiCommandStatus(tFoundryArriveCb[sName], 'b', sName, h, 3) end
foundry_Note('drive-in: ' .. sName .. ' (' .. a.template .. ') made ' .. where .. ' at (' .. foundry_Tenths(x) .. ', '
             .. foundry_Tenths(z) .. '), PathMove ' .. a.path .. ' ' .. a.pspeed .. ' oneway closestnode, no priority')
-- 0.516: in a squad, as retail's SpawnVeh (Ai_SetSquad after its PathMove)
if a.vsq then
foundry_Note('drive-in: ' .. sName .. ' joins squad ' .. a.vsq[1] .. ':' .. a.vsq[2])
foundry_SetSquad(sName, a.vsq[1], a.vsq[2], 'drive-in')
end
foundry_DriveStart(sName, h, 'drive-in ' .. a.path, a.anchor)
if a.attack then Ai_CommandQueue(sName, 'Attack', 'player0') end
end
end
if a.every and not a.stopped then Event_RelativeTimer(a.rcb, 'b', a.every) end
end

-- Identify (0.438): the player looked at one of them.
function foundry_LookedAt(aActor)
local o = tFoundryLookAt[Utility_GetActorAsInt(aActor)]
if not o or o.done or bFoundryOver then return end
local k = Utility_GetActorAsInt(aActor)
for j, a in ipairs(o.targets) do
if Utility_DoesActorExist(a) and Utility_GetActorAsInt(a) == k then foundry_Identified(o, j, 'identified') end
end
end
-- 0.461: each second, a target dead, or seen in the world (foundry_RollCall)
-- and gone since, counts as identified; one there now is marked and watched
-- (a later wave's)
function foundry_IdentifyTick()
bFoundryIdentifyTick = nil
if bFoundryOver then return end
local again = false
for i, o in ipairs(tFoundryIdentify) do
if not o.done then
again = true
for j, a in ipairs(o.targets) do
if not o.seen[j] then
if Utility_DoesActorExist(a) then
if not Actor_IsAlive(a) then foundry_Identified(o, j, 'dead')
elseif not tFoundryLookAt[Utility_GetActorAsInt(a)] then
tFoundryLookAt[Utility_GetActorAsInt(a)] = o
local _, _, sObjType, sTargetType = foundry_Kind(o)
foundry_Mark(o.name .. 'i' .. j, a, o.text, sObjType, sTargetType, foundry_Caption(o, o.text))
Event_ActorInFocus('foundry_LookedAt', 'b', a)
end
elseif tFoundryEverSeen[a] then foundry_Identified(o, j, 'gone')
end
end
if o.done then break end
end
end
end
if again and not bFoundryOver then bFoundryIdentifyTick = true Event_RelativeTimer('foundry_IdentifyTick', 'b', 1.0) end
end
function foundry_Identified(o, j, how)
if o.done or bFoundryOver or o.seen[j] then return end
o.seen[j] = true
o.got = o.got + 1
foundry_Note(o.name .. ': ' .. how .. ' ' .. o.got .. ' of ' .. table.getn(o.targets))
mission_RemoveObjective(o.name .. 'i' .. j)
if o.got >= table.getn(o.targets) then foundry_Done(o)
else
local sMsg, iIdx = foundry_Kind(o)
util_ObjMsgPrint{ sMsg = o.text, sType = sMsg .. 'UPD_POS', vIdx = iIdx,
                  tCounter = { vCurr = o.got, vLim = table.getn(o.targets) }, sObjective = o.name }
end
end
-- Sell (0.438): one of its kind sold at a shop.
function foundry_SoldHit(sName)
local o = tFoundryActive[sName]
if not o or o.done or bFoundryOver then return end
o.got = o.got + 1
foundry_Note(o.name .. ': sold ' .. o.got .. ' of ' .. o.need)
if o.got >= o.need then foundry_Done(o) return end
local sMsg, iIdx = foundry_Kind(o)
util_ObjMsgPrint{ sMsg = o.text, sType = sMsg .. 'UPD_POS', vIdx = iIdx,
                  tCounter = { vCurr = o.got, vLim = o.need }, sObjective = o.name }
Event_OdfSold(o.scb, 'b', o.odf)
end
-- Escort "too_far" (0.438): the farthest of them still on the way more than
-- so many metres from the player warns once; "far_fail" seconds of it fail.
function foundry_FarCheck(o)
local fFar = 0
for j, a in ipairs(o.targets) do
if not o.inZone[Utility_GetActorAsInt(a)] and Utility_DoesActorExist(a) and Actor_IsAlive(a) then
local d = Utility_GetDistanceBetweenActors(a, 'player0') or 0
if d > fFar then fFar = d end
end
end
if fFar > o.far then
if not o.farSince then
o.farSince = Mission_GetTime()
foundry_Note(o.name .. ': too far from them (' .. fFar .. ' m)')
util_ObjMsgPrint{ sMsg = Utility_GetStringById(o.fartext), sType = 'GENERAL' }
elseif o.farfail and Mission_GetTime() - o.farSince >= o.farfail then
foundry_ObjLost(o, 'too far from them for ' .. o.farfail .. ' s', o.farlost)
end
elseif o.farSince then
o.farSince = nil
foundry_Note(o.name .. ': back with them')
end
end
-- Escort "catch_up" (0.485): one still on the way, alive and on foot, more
-- than cbeyond metres from the player runs to them (MoveToActor at cspeed),
-- asked again after cevery seconds without getting 2 m closer; back within
-- half of that (4 m at least) they follow again (the Follow default).
function foundry_CatchUp(o)
if not o.cu then o.cu = {} end
local now = Mission_GetTime()
for j, a in ipairs(o.targets) do
local k = Utility_GetActorAsInt(a)
local c = o.cu[k]
if not o.inZone[k] and Utility_DoesActorExist(a) and Actor_IsAlive(a) and not Ai_IsPassenger(a) then
local d = Utility_GetDistanceBetweenActors(a, 'player0')
if d then
local sD = tostring(math and math.floor and math.floor(d) or d)
if c then
local near = o.cbeyond * 0.5
if near < 4 then near = 4 end
if d <= near then
o.cu[k] = nil
if o.ch then o.ch[k] = nil end
Ai_CommandClearAll(a)
Ai_CommandDefault(a, 'Follow', 'player0', 'medPri')
foundry_Note(o.name .. ': ' .. tostring(a) .. ' caught up (' .. sD .. ' m), following')
elseif now - c.t >= o.cevery then
if d > c.d - 2 then
foundry_EscortGo(o, a, k)
c.n = c.n + 1
if c.n <= 20 then foundry_Note(o.name .. ': ' .. tostring(a) .. ' still ' .. sD .. ' m behind, asked again') end
end
c.t, c.d = now, d
end
elseif d > o.cbeyond then
foundry_EscortGo(o, a, k)
o.cu[k] = { t = now, d = d, n = 1 }
foundry_Note(o.name .. ': ' .. tostring(a) .. ' ' .. sD .. ' m behind, catching up')
end
end
elseif c then
o.cu[k] = nil
-- aboard now (in the zone or dead: nothing): following again for when they get out
if o.ch then o.ch[k] = nil end
if not o.inZone[k] and Utility_DoesActorExist(a) and Actor_IsAlive(a) then
Ai_CommandClearAll(a)
Ai_CommandDefault(a, 'Follow', 'player0', 'medPri')
end
end
end
end
-- 0.506: one behind sent toward the player: along the catch-up "path" (from
-- its nearest node, one way) or straight to them (MoveToActor); the
-- command's handle kept for the escort log's status
function foundry_EscortGo(o, a, k)
if not o.ch then o.ch = {} end
Ai_CommandClearAll(a)
if o.cpath then
-- 0.611 (Tunnel Rat: hostages walked back to their cells at every catch-up):
-- for someone on foot the game starts a path afresh at its first node,
-- 'closestnode' or not (0x84020); Foundry_PathNode has them go on from the
-- nearest one ahead
local n, nn, past, nd = nil, nil, nil, nil
if o.cpts then n, nn, past, nd = foundry_FleeNode(a, { pts = o.cpts, mode = 'oneway' }) end
if n and past and n < nn then n = n + 1 end
local set = n and Foundry_PathNode and Foundry_PathNode(a, o.cpath, n)
foundry_Note(o.name .. ': ' .. tostring(a) .. ' sent along ' .. o.cpath .. (n and (' from node ' .. n .. ' of ' .. nn .. ', the next ahead of him') or ' (its nodes not known)')
             .. (set and '' or ': NOT set, the game may start him at node 1'))
o.ch[k] = Ai_CommandQueue(a, 'PathMove', o.cpath, o.cpspeed, 'oneway', 'closestnode', 'hiPri')
else
o.ch[k] = Ai_CommandQueue(a, 'MoveToActor', 'player0', o.cspeed or 1, 3, 'hiPri')
end
end
function foundry_EscortStatus(o, a, k)
local h = o.ch and o.ch[k]
if not h then return 'none (Follow)' end
if not Ai_CommandStatus then return '? (' .. (o.cpath and 'PathMove' or 'MoveToActor') .. ')' end
return tostring(Ai_CommandStatus(a, h)) .. ' (' .. (o.cpath and 'PathMove' or 'MoveToActor') .. ')'
end
-- Escort log (0.506): every 3 s, each one still on the way: following,
-- catching up, aboard or in the zone; metres from the player and from where
-- they started (freed); the status of the move they were given. One whose
-- distance from that start fell by over 4 m in those 3 s while the player
-- got further away went back toward where they were held (one following:
-- catch-up looks after one already sent): sent to the
-- player again (catch-up from then on, 10 m, if the escort has none).
function foundry_EscortLog(o)
local now = Mission_GetTime()
if o.logT and now - o.logT < 3 then return end
o.logT = now
if not o.home then o.home = {} end
if not o.last then o.last = {} end
if not o.hitSince and Foundry_PlayerHit then o.hitSince = Foundry_PlayerHit() or 0 end
for j, a in ipairs(o.targets) do
local k = Utility_GetActorAsInt(a)
if not o.inZone[k] and Utility_DoesActorExist(a) and Actor_IsAlive(a) then
local d = Utility_GetDistanceBetweenActors(a, 'player0')
local hm = nil
if o.home[k] then
local x, y, z = Actor_GetPosition(a)
if x then hm = foundry_Root((x - o.home[k].x) * (x - o.home[k].x) + (z - o.home[k].z) * (z - o.home[k].z)) end
end
local st = 'following'
if Ai_IsPassenger(a) then st = 'aboard'
elseif foundry_InZone(a, o.zone) then st = 'in zone'
elseif o.cu and o.cu[k] then st = 'catching up' end
foundry_Note(o.name .. ': ' .. tostring(a) .. ' ' .. st .. ', ' .. foundry_Tenths(d) .. ' m from the player, '
.. foundry_Tenths(hm) .. ' m from where they were freed, command status ' .. foundry_EscortStatus(o, a, k))
local l = o.last[k]
local hp = Actor_GetHitPoints and Actor_GetHitPoints(a)
if l and l.h and hm and l.d and d and st == 'following' and l.h - hm > 4 and d > l.d then
-- 0.587 (Tunnel Rat: placed civilians run home under fire): what the Lua can
-- see of why: their alert, hits since the last look, the player aboard, the order
local why = 'alert ' .. tostring(Foundry_AiAlert and Foundry_AiAlert(a) or '?')
if l.hp and hp and hp < l.hp then why = why .. ', hit (health ' .. foundry_Tenths(l.hp) .. ' to ' .. foundry_Tenths(hp) .. ')' end
if Foundry_PlayerHit and o.hitSince and Foundry_PlayerHit(a, o.hitSince) then why = why .. ', hit by the player' end
local pv = Utility_GetActorsVehicle and Utility_GetActorsVehicle('player0')
if pv and Utility_DoesActorExist(pv) then why = why .. ', the player aboard ' .. foundry_Name(pv) end
why = why .. ', order status ' .. foundry_EscortStatus(o, a, k)
foundry_Note(o.name .. ': escort ' .. tostring(a) .. ' strayed ' .. foundry_Tenths(l.h - hm) .. ' m toward ('
.. foundry_Tenths(o.home[k].x) .. ', ' .. foundry_Tenths(o.home[k].z) .. '), where they were freed (' .. foundry_Tenths(hm)
.. ' m from it, the player ' .. foundry_Tenths(d) .. ' m), called back: ' .. (o.cpath and ('PathMove ' .. o.cpath) or 'MoveToActor player0')
.. ' (' .. why .. ')')
if not o.cbeyond then o.cbeyond, o.cspeed, o.cevery = 10, 1, 3 end
if not o.cu then o.cu = {} end
foundry_EscortGo(o, a, k)
o.cu[k] = { t = now, d = d, n = 1 }
end
o.last[k] = { h = hm, d = d, hp = hp }
end
end
end
-- 0.536: a meter's line in the HUD tray as a tray display of its own
-- (retail's hud.lua draws every display into the one tray each time any of
-- them updates; a meter printed to the tray straight was overwritten by the
-- clock's next update and back, so the two took turns: Gaza's Lifeline).
-- k: the objective; s: the text (its string missing: "what"); what: for the log.
tFoundryTray = {}
function foundry_TrayOff(k)
if tFoundryTray[k] then HUD_RemoveTrayDisplay(tFoundryTray[k]) tFoundryTray[k] = nil foundry_HudLog(k, nil) end
end
function foundry_TrayText(k, s, what)
local h = tFoundryTray[k]
if type(s) ~= 'string' or s == '' then s = what end
local d = h and HUD_GetTrayDisplay(h)
if d and d[1] then
if d[1].sText ~= s then d[1].sText = s HUD_TrayUpdate() foundry_HudLog(k, what) end
else
tFoundryTray[k] = HUD_AddTrayDisplay{ { DisplayText = true, sText = s, nObjStyle = HUD.STYLE.NORMAL } }
foundry_HudLog(k, what)
end
end
-- "hud: timer 2:40 + meter sw_sk21_truck2 64%": what the tray shows, logged
-- when a meter changes or a clock comes or goes (the clocks: the contract's
-- DisplayClock displays); k nil: only looked at (each meter tick)
tFoundryHudWhat = {}
function foundry_HudLog(k, what)
if k then tFoundryHudWhat[k] = what end
local t, shape, seen = {}, '', {}
local function clock(h)
if not h or seen[h] then return end
seen[h] = true
local d = HUD_GetTrayDisplay(h)
if d and d[1] and d[1].DisplayClock and d[1].nValue then
table.insert(t, 'timer ' .. Utility_SecondsToClock(d[1].nValue))
shape = shape .. h .. ','
end
end
if tFoundryTimer then clock(tFoundryTimer.hud) end
if tFoundryFast then clock(tFoundryFast.hud) end
for n, o in pairs(tFoundryActive) do clock(o.hud) end
for n, w in pairs(tFoundryHudWhat) do table.insert(t, w) shape = shape .. w .. ',' end
if shape ~= sFoundryHudShape then
sFoundryHudShape = shape
foundry_Note('hud: ' .. (table.getn(t) > 0 and table.concat(t, ' + ') or 'nothing'))
end
end
-- Defend "bar" (0.438): their health, as retail's bar.
function foundry_BarTick()
local on = false
for sName, o in pairs(tFoundryActive) do
if o.barOn and not o.done and not bFoundryOver then
on = true
local fHave, fFull = 0, 0
for j, a in ipairs(o.targets) do
fFull = fFull + (o.full[j] or 0)
if Utility_DoesActorExist(a) and Actor_IsAlive(a) then fHave = fHave + Actor_GetHitPoints(a) end
end
local iPct = 0
if fFull > 0 then iPct = fHave * 100 / fFull end
local who = o.targets[1] or o.name
if table.getn(o.targets) > 1 then who = who .. ' and ' .. (table.getn(o.targets) - 1) .. ' more' end
foundry_TrayText(o.name, Utility_StringFormat(Utility_GetStringById(o.bar), iPct), 'meter ' .. who .. ' ' .. foundry_Tenths(iPct) .. '%')
elseif o.barOn then
o.barOn = false
foundry_TrayOff(o.name)
end
end
foundry_HudLog()
if on then Event_RelativeTimer('foundry_BarTick', 'b', 1.0) end
end
"""


CONTRACTS_SCRIPT = "foundry_contracts"
# In the contracts script too (always loaded), so the log reads after the
# mission's own script has gone.
_LOG_READER = """function foundry_Log()
return Utility_ReadStringFromScribbleMemory('foundry_log') or 'no mission log yet'
end
"""
_HOOK_START = "Utility_LoadUtilityScript('foundry_contracts') foundry_ReturnFromContract()"
_HOOK_SPAWN = "foundry_SetupContracts()"


def patch_global(global_text):
    """global with two calls into foundry_contracts in LoadNoMissionState
    (free roam, no contract accepted): first thing, to settle a side contract
    that just ended (before the function reads and erases
    JustCompletedStandardMission), and after the HQ bouncers spawn, to spawn
    the contacts."""
    if _HOOK_START in global_text:
        return global_text
    head = "function LoadNoMissionState()"
    start = global_text.find(head)
    at = global_text.find("SpawnBouncers(TRUE)", start)
    if start < 0 or at < 0:
        raise ValueError("global's LoadNoMissionState has no SpawnBouncers(TRUE) to hook after")
    nl = "\r\n" if "\r\n" in global_text else "\n"
    end = at + len("SpawnBouncers(TRUE)")
    text = global_text[:end] + nl + _HOOK_SPAWN + global_text[end:]
    body = start + len(head)
    return text[:body] + nl + _HOOK_START + text[body:]


LAYERS_SCRIPT = "foundry_layers"
_HOOK_LAYERS = "Utility_LoadUtilityScript('foundry_layers') foundry_LoadMapLayers()"
FREE_ROAM_MAPS = ("sw", "nw")         # SkipTo_Map's values; the opening map has no free roam


def welcome_mail(slug, m):
    """(mail id, sender, subject key, body key, strings, map) of a mod's
    welcome mail (mod.json "welcome_mail": {sender, subject, body, map?}),
    posted once per save the first time free roam starts on its map (sw by
    default). "sender" is a game sender (mail.senders.techgal, ...) or a
    name of your own, which becomes a string. Its strings go in the
    always-loaded missioninfo text, as done mails' do."""
    if not isinstance(m, dict) or not m.get("subject") or not m.get("body"):
        raise ValueError("mod.json: \"welcome_mail\" is {\"sender\", \"subject\", \"body\"}")
    key = "Welcome" + re.sub(r"[^A-Za-z0-9]", "", slug)
    base = f"MissionInfo.FoundryMail.{key}"
    strings = {f"{base}.Subject": str(m["subject"]), f"{base}.Body": str(m["body"])}
    sender = str(m.get("sender") or "mail.senders.techgal")
    if not re.fullmatch(r"(?i)mail\.[A-Za-z0-9_.]+", sender):
        strings[f"{base}.Sender"] = sender            # a name of the mod's own
        sender = f"{base}.Sender"
    where = str(m.get("map") or "sw").lower()
    if where not in FREE_ROAM_MAPS:
        raise ValueError(f"mod.json: \"welcome_mail\" \"map\" is {' or '.join(FREE_ROAM_MAPS)}, not {where!r}")
    return (f"foundry_welcome_{re.sub(r'[^a-z0-9]', '', slug.lower())}", sender, f"{base}.Subject", f"{base}.Body",
            strings, where)


WELCOME_DELAY = 5.0     # after free roam starts: FirstTimeInSW posts its help mails first


def welcome_lua(mails):
    """Lua (in foundry_layers) posting each welcome mail once per save: a
    scribble flag foundry_mail_<id> (saved with the game) marks it posted.
    The flag holds the mail's place in emails.ini (m[6], + 2; a save's
    inbox is positions there): a save that got it at another place (an
    older build's, now another mail) gets it again."""
    out = ["tFoundryWelcome = {"]
    out += ["{ id = %s, map = %s, posted = %d }," % (_lua(m[0]), _lua(m[5]), (m[6] if len(m) > 6 else 0) + 2)
            for m in mails]
    out += ["}",
            "function foundry_Welcome()",
            "local map = Utility_ReadStringFromScribbleMemory('SkipTo_Map')",
            "for i, m in tFoundryWelcome do",
            "if m.map == map then",
            f"Event_RelativeTimer('foundry_WelcomePost', 'b', {WELCOME_DELAY:g})",
            "return",
            "end",
            "end",
            "end",
            "function foundry_WelcomePost()",
            "local map = Utility_ReadStringFromScribbleMemory('SkipTo_Map')",
            "for i, m in tFoundryWelcome do",
            "if m.map == map then",
            "-- every time: Mail_Post does nothing for a mail already in the inbox",
            "-- (0xCE010 asks 0xCC840 first), and a trip to another map can drop it",
            "-- from the inbox until the save is loaded again",
            "Utility_WriteNumberToScribbleMemory('foundry_mail_' .. m.id, m.posted)",
            "Mail_Post(m.id)",
            "end",
            "end",
            "end"]
    return "\n".join(out) + "\n"


HQ_FACTIONS = ("allies", "china", "mafia", "sk")


HQ_FINISHED_LUA = """-- A faction's HQ here has nothing to offer when it has contracts inside it
-- on this map (its interior's) and none can be offered now: each is done
-- (and not repeatable), lost, or not yet allowed (its "requires",
-- "requires_cards" or "requires_intel"). Its flag and its guard's ring and
-- "Enter HQ" go until one can be (looked at whenever free roam starts here
-- and at each of the guards' looks), for good once all are done.
function foundry_HqFinished(f)
if not tFoundryContracts then return false end
local any = false
for i, c in tFoundryContracts do
if c.interior == f and c.map == sFoundryOnMap and not c.px then
any = true
if not ((foundry_IsDone(c) and not c.repeatable) or Utility_ReadNumberFromScribbleMemory('foundry_lost_' .. c.id))
and (not foundry_Unlocked or foundry_Unlocked(c)) then
return false
end
end
end
return any
end
-- 0.610: where a faction's one HQ flag goes: its HQ's point while the room has
-- something to offer, else the giver of its own (an ace's, outside the room) that
-- has, else nowhere. Both maps draw it from a point, so it shows however far the
-- giver is; a giver here marks itself in the world only (foundry_SetupContracts).
function foundry_HqFlagAt(f)
if not foundry_HqFinished(f) then return 'room' end
for i, c in tFoundryContracts do
if c.hqflag == f and c.map == sFoundryOnMap
and not ((foundry_IsDone(c) and not c.repeatable) or Utility_ReadNumberFromScribbleMemory('foundry_lost_' .. c.id))
and (not foundry_Unlocked or foundry_Unlocked(c)) then
return c.id, c
end
end
return 'none'
end
"""


def hq_flags_lua(prefix, hqs, skip=()):
    """Lua for a new map's faction HQ flags (maps/<name>.json "hqs":
    {faction: [x, y, z]}): an objective at each point with the faction's HQ
    target type and blip, as the HQ bouncers are marked on SW and NW (radar,
    PDA map, no marker in the world). {prefix}HqFlags() sets them up, and
    again 2 s later, in case anything starting the map clears them. skip:
    factions left out.
    The call is Objective_SetTargetVector(name, target, text, type, blip,
    x, y, z, gps, pda, world), as its Lua wrapper (0x114880) reads it and
    sw_sk2 calls it; util_objectives' region helper passes x, y, z before
    the blip, which no retail script calls."""
    points = ", ".join(f"{f} = true" for f in HQ_FACTIONS if f in hqs and f not in skip)
    out = HQ_FINISHED_LUA.rstrip("\n").split("\n") + [
        f"tFoundryFlagPoints = {{ {points} }}", "tFoundryHqFlagSaid = {}", f"function {prefix}HqFlags()"]
    for f in HQ_FACTIONS:
        if f not in hqs or f in skip:
            continue
        x, y, z = (float(v) for v in hqs[f])
        name = f"foundry_hq_{f}"
        out += [f"do local at, c = foundry_HqFlagAt({_lua(f)})",
                f"local x, y, z = {x:.2f}, {y:.2f}, {z:.2f}",
                "if c then x, y, z = c.px, c.py, c.pz end",
                f"if tFoundryHqFlagSaid.{f} ~= at then",
                f"if tFoundryHqFlagSaid.{f} then Objective_Remove({_lua(name)}) end   -- moved: set anew there",
                f"tFoundryHqFlagSaid.{f} = at",
                f"if Foundry_Log then Foundry_Log('hq flag: {f}: ' .. (at == 'room' and 'at the HQ (the room has contracts)' "
                "or c and ('at the giver of ' .. at .. ' (the room has none)') or 'none (nothing on offer)')) end",
                "end",
                "if at == 'none' then",
                f"Objective_Remove({_lua(name)})   -- nothing on offer: no flag",
                "else",
                f"Objective_SetShortDescription({_lua(name)}, Utility_GetStringById('standardMission.bouncer.{f}.shortDesc'))",
                f"Objective_SetLongDescription({_lua(name)}, '')",
                f"Objective_SetType({_lua(name)}, 'OBJECTIVE_TYPE_PRIMARY')",
                f"Objective_SetTargetVector({_lua(name)}, {_lua(name)}, "
                f"Utility_GetStringById('standardMission.bouncer.{f}.tgtCaption'), 'TARGET_TYPE_HQ_{f.upper()}', "
                f"'hq{f}', x, y, z, TRUE, TRUE, FALSE)",
                "end end"]
    out += [f"if not {prefix}HqFlagsAgain then",
            f"{prefix}HqFlagsAgain = true",
            f"Event_RelativeTimer('{prefix}HqFlagsLater', 'b', 2.0)",
            "end",
            "end",
            f"function {prefix}HqFlagsLater()",
            f"{prefix}HqFlagsAgain = true   -- once: no further timer",
            f"{prefix}HqFlags()",
            f"{prefix}HqFlagsAgain = nil",
            "end"]
    return "\n".join(out) + "\n"


def hq_flags(where, hqs):
    """maps/<name>.json "hqs" checked: {faction: [x, y, z]}."""
    if not isinstance(hqs, dict):
        raise ValueError(f"{where}: \"hqs\" is {{\"allies\": [x, y, z], ...}}")
    out = {}
    for f, pos in hqs.items():
        if f not in HQ_FACTIONS:
            raise ValueError(f"{where}: \"hqs\": {f!r} isn't one of {', '.join(HQ_FACTIONS)}")
        if not isinstance(pos, (list, tuple)) or len(pos) != 3:
            raise ValueError(f"{where}: \"hqs\" {f}: the HQ is [x, y, z]")
        out[f] = [float(v) for v in pos]
    return out


def _lines(where, lines):
    """Subtitled lines [{speaker?, text, seconds?, sound?, actor?, anim? |
    anims?}] as Lua rows. 0.459: a voiced line without "seconds" holds for
    its cue's length; "actor" (a leader's actor name) is who speaks: the
    camera turns to them and the room's other leaders look at them, then back
    at the player; "anim" (a clip) or "anims" (clips, taken in turn) plays on
    them as they speak."""
    rows = []
    for k, l in enumerate(lines or [], 1):
        if isinstance(l, str):
            l = {"text": l}
        if not isinstance(l, dict) or not l.get("text"):
            raise ValueError(f"{where} line {k}: a line is {{\"speaker\", \"text\", \"seconds\"}}")
        secs = float(l.get("seconds") or max(3.0, len(str(l["text"])) / 15.0))
        text = (f"{l['speaker']}: " if l.get("speaker") else "") + str(l["text"])
        sound = l.get("sound")
        if sound and not re.fullmatch(r"[A-Za-z0-9_]+\.[A-Za-z0-9_]+", str(sound)):
            raise ValueError(f"{where} line {k}: \"sound\" is <bank>.<cue>, like fio.S10START, not {sound!r}")
        extra = f", sound = {_lua(sound)}" if sound else ""
        if sound and l.get("speaker"):
            # 0.541: the speaker kept apart, for the subtitle's name (line_voices)
            extra += f", who = {_lua(l['speaker'])}"
        if l.get("seconds"):
            extra += ", fixed = true"
        actor = l.get("actor")
        if actor is not None:
            if not isinstance(actor, str) or not re.fullmatch(r"[A-Za-z0-9_\-]+", actor):
                raise ValueError(f"{where} line {k}: \"actor\" is the speaking leader's actor name, not {actor!r}")
            extra += f", actor = {_lua(actor)}"
        if l.get("anim") is not None and l.get("anims") is not None:
            raise ValueError(f"{where} line {k}: give \"anim\" (a clip) or \"anims\" (clips), not both")
        anims = [l["anim"]] if l.get("anim") is not None else l.get("anims")
        if anims is not None:
            if not isinstance(anims, list) or not anims or \
                    not all(isinstance(a, str) and re.fullmatch(r"[A-Za-z0-9_]+", a) for a in anims):
                raise ValueError(f"{where} line {k}: \"anim\" is a clip's name, \"anims\" a list of them")
            if actor is None:
                raise ValueError(f"{where} line {k}: \"anim\" plays on the line's \"actor\": name one")
            extra += ", anims = { " + ", ".join(_lua(a) for a in anims) + " }"
        rows.append("{ text = %s, seconds = %g%s }" % (_lua_str(text), secs, extra))
    return "{ " + ", ".join(rows) + " }"


def interior_guard(map_name, faction):
    """The actor name of a new map's HQ guard (the interior's way in)."""
    return f"foundry_hqguard_{map_name.lower()}_{faction}"


def _parking(where, spot):
    """An interior's "parking" {position, heading?}: ([x, y, z], the yaw the
    game reads for a vehicle facing that heading), or None."""
    if spot is None:
        return None
    if not isinstance(spot, dict) or not isinstance(spot.get("position"), (list, tuple)) \
            or len(spot["position"]) != 3 or not all(isinstance(v, (int, float)) for v in spot["position"]):
        raise ValueError(f"{where} is {{\"position\": [x, y, z], \"heading\"?}}")
    return [float(v) for v in spot["position"]], player_yaw(spot.get("heading"))


def _deck_greetings(w, spec):
    """An interior's "deck_greetings": [{"card": "clubs:K", "lines": [line]}]
    as [(PDA key, Lua lines)]: the first whose card is verified and not yet
    remarked on plays instead of the mood greeting, once (0.469)."""
    if not spec:
        return []
    from .deck import RANKS, SUITS
    if not isinstance(spec, list):
        raise ValueError(f"{w}: \"deck_greetings\" is [{{\"card\": \"clubs:K\", \"lines\": [line, ...]}}, ...]")
    out, seen = [], set()
    for n, g in enumerate(spec, 1):
        card = g.get("card") if isinstance(g, dict) else None
        suit, _, rank = str(card or "").partition(":")
        rank = RANKS.get(rank.strip().upper())
        if suit.strip().lower() not in SUITS or rank is None:
            raise ValueError(f"{w}: deck_greetings {n}: \"card\" is <suit>:<rank>, like clubs:K or hearts:7, "
                             f"not {card!r}")
        if not g.get("lines"):
            raise ValueError(f"{w}: deck_greetings {n}: give its \"lines\"")
        key = f"{suit.strip().lower()}{rank}"
        if key in seen:
            raise ValueError(f"{w}: deck_greetings {n}: {card} has a greeting already")
        seen.add(key)
        out.append((key, _lines(f"{w} deck_greetings {card}", g["lines"])))
    return out


def _hq_stages(w, spec):
    """An interior's "stages" (0.623): [{"after": <contract id>, "greetings"?,
    "idle"?, "nags"?}]: lines in place of the interior's own once that
    contract is done. Later ones win; what a stage leaves out stays."""
    if spec is None:
        return []
    if not isinstance(spec, list):
        raise ValueError(f"{w}: \"stages\" is [{{\"after\": <contract id>, \"greetings\"?, \"idle\"?, \"nags\"?}}, ...]")
    out = []
    for n, s in enumerate(spec, 1):
        at = f"{w}: stage {n}"
        if not isinstance(s, dict) or not isinstance(s.get("after"), str) or not re.fullmatch(r"[A-Za-z0-9_]+", s["after"]):
            raise ValueError(f"{at}: \"after\" is a contract's id (sw_allies21)")
        extra = set(s) - {"after", "greetings", "idle", "nags", "note"}
        if extra or not set(s) & {"greetings", "idle", "nags"}:
            raise ValueError(f"{at}: give \"greetings\", \"idle\" or \"nags\""
                             + (f", not {', '.join(sorted(extra))}" if extra else ""))
        moods = s.get("greetings") or {}
        if not isinstance(moods, dict) or set(moods) - {"friendly", "neutral", "unfriendly"}:
            raise ValueError(f"{at}: \"greetings\" is {{\"friendly\": [line], \"neutral\": [...], \"unfriendly\": [...]}}")
        out.append({"after": s["after"].lower(),
                    "greetings": {m: _lines(f"{at} greetings {m}", v) for m, v in sorted(moods.items())},
                    "idle": _lines(f"{at} idle", s["idle"]) if s.get("idle") else None,
                    "nags": _lines(f"{at} nags", s["nags"]) if s.get("nags") is not None else None})
    return out


def interiors(where, map_name, doc):
    """maps/<name>.json "interiors" checked: {faction: {guard: {template?,
    position, heading?, name?, prompt?, side?, marker?}, room: {position,
    heading?}, leaders: [actor], starter?: actor | false, accept_prompt?,
    bribe?: true | false | {cost}, exit: {object?, prompt?, delay?},
    greeting: [line], idle: [line]}}."""
    raw = doc.get("interiors") or {}
    if not isinstance(raw, dict):
        raise ValueError(f"{where}: \"interiors\" is {{faction: {{guard, room, leaders, ...}}}}")
    out = {}
    for f, i in raw.items():
        w = f"{where}: interiors {f}"
        if f not in HQ_FACTIONS:
            raise ValueError(f"{w}: a faction is one of {', '.join(HQ_FACTIONS)}")
        g, room = i.get("guard") or {}, i.get("room") or {}
        for part, d in (("guard", g), ("room", room)):
            p = d.get("position")
            if not isinstance(p, (list, tuple)) or len(p) != 3:
                raise ValueError(f"{w}: \"{part}\" needs a \"position\" [x, y, z]")
        leaders = [str(a) for a in i.get("leaders") or []]
        exit_ = i.get("exit") or {}
        if not isinstance(exit_, dict):
            raise ValueError(f"{w}: \"exit\" is {{\"object\": <name>, \"prompt\": ...}}")
        exit_pos = exit_.get("position")
        if exit_pos is not None and (not isinstance(exit_pos, (list, tuple)) or len(exit_pos) != 3):
            raise ValueError(f"{w}: the exit's \"position\" is [x, y, z]")
        door = str(exit_.get("object") or ("" if exit_pos else (leaders[0] if leaders else "")))
        if not door and not exit_pos:
            raise ValueError(f"{w}: give an \"exit\" {{\"object\": <name>}} or {{\"position\": [x, y, z]}}, "
                             f"or \"leaders\" (the first one shows the way out)")
        marker = str(g.get("marker") or "hq")
        if marker not in ("hq", "none"):
            raise ValueError(f"{w}: the guard's \"marker\" is hq or none, not {marker!r}")
        # the second in command (retail's "starter"): using them accepts the
        # contract; the second leader unless set, none with false
        starter = i.get("starter", leaders[1] if len(leaders) > 1 else None)
        starter = str(starter) if starter else ""
        bribe = i.get("bribe", True)
        if bribe is not True and bribe is not False and not (isinstance(bribe, dict) and set(bribe) <= {"cost"}
                                                             and isinstance(bribe.get("cost", 0), (int, float))):
            raise ValueError(f"{w}: \"bribe\" is true, false or {{\"cost\": <money>}}")
        bribe_cost = int(bribe["cost"]) if isinstance(bribe, dict) and "cost" in bribe else None
        # The camera inside: retail never shows the follow camera during a
        # briefing (the player sits; the camera plays the room's authored
        # shot), and a follow camera in a room on the map is pushed behind
        # its walls in tight spots. A fixed spot in the room: "camera"
        # {"position"}, else 1.2 m behind and 1.8 m above where the player
        # stands, along their heading.
        cam = i.get("camera") or {}
        if not isinstance(cam, dict) or (cam.get("position") is not None and (
                not isinstance(cam["position"], (list, tuple)) or len(cam["position"]) != 3)):
            raise ValueError(f"{w}: \"camera\" is {{\"position\": [x, y, z]}} (a spot inside the room)")
        if cam.get("position"):
            cam_pos = [float(v) for v in cam["position"]]
        else:
            h = math.radians(float(room.get("heading") or 0))
            rp = [float(v) for v in room["position"]]
            cam_pos = [rp[0] - 1.2 * math.sin(h), rp[1] + 1.8, rp[2] - 1.2 * math.cos(h)]
        # Retail's HQ visit (docs/HQS.md): the room's ambience with the music
        # stopped, the HUD hidden (its lines are voiced: keep the HUD for
        # message-box lines), a greeting by the faction's mood on every visit,
        # the boss nagging while the contract waits, and the bouncer's banter
        # and mood animations.
        ambience = i.get("ambience")
        if ambience is not None and not re.fullmatch(r"[A-Za-z0-9_]+\.[A-Za-z0-9_]+", str(ambience)):
            raise ValueError(f"{w}: \"ambience\" is a sound cue <bank>.<cue>, like ambient.hq_un_war")
        # 0.459: the room's light and weather, as retail's briefing sets them
        # (Mission_EnableAtmosphere('<faction>_interior'), Renderer_SetAmbientLight(80, 80, 80))
        atmosphere = i.get("atmosphere")
        if atmosphere is not None and not re.fullmatch(r"[A-Za-z0-9_\-]+", str(atmosphere)):
            raise ValueError(f"{w}: \"atmosphere\" is one of the map's atmosphere presets (allies_interior)")
        # 0.459: people in the room held in a looping clip while the player is
        # inside (seated at a table: retail's couch and chair idles)
        poses = i.get("poses") or {}
        if not isinstance(poses, dict) or not all(
                re.fullmatch(r"[A-Za-z0-9_\-]+", str(a)) and isinstance(c, str) and re.fullmatch(r"[A-Za-z0-9_]+", c)
                for a, c in poses.items()):
            raise ValueError(f"{w}: \"poses\" is {{actor: a looping clip}}, e.g. "
                             f"{{\"aide1\": \"all_rmafia_terrorist_ehuman_mgsoldier_couch_idle\"}}")
        moods = i.get("greetings") or {}
        if not isinstance(moods, dict) or set(moods) - {"friendly", "neutral", "unfriendly"}:
            raise ValueError(f"{w}: \"greetings\" is {{\"friendly\": [line], \"neutral\": [...], \"unfriendly\": [...]}}")
        deck_greetings = _deck_greetings(w, i.get("deck_greetings"))
        banter = i.get("banter")
        if banter is True:
            banter = [f"{BANTER_BANKS[f]}{n}" for n in range(1, 6)] if f in BANTER_BANKS else []
        if banter in (None, False):
            banter = []
        if not isinstance(banter, list) or not all(
                isinstance(b, str) and re.fullmatch(r"[A-Za-z0-9_]+\.[A-Za-z0-9_]+", b) for b in banter):
            raise ValueError(f"{w}: \"banter\" is true (the faction's retail bouncer lines) or [<bank>.<cue>, ...]")
        guard_template = str(g.get("template") or f"template_{f}_bouncer")
        guard_moods = i.get("guard_moods", guard_template.lower().endswith("_bouncer"))
        respawn = f in (doc.get("hq_respawn") or {})
        chair = _interior_chair(w, f, i.get("chair"))
        follow = _interior_follow(w, cam, room)
        exit_delay = exit_.get("delay", 5)
        exit_distance = exit_.get("distance", 3)
        if not isinstance(exit_distance, (int, float)) or exit_distance <= 0:
            raise ValueError(f"{w}: the exit's \"distance\" is metres (how near you use it; 3 unless set)")
        if not isinstance(exit_delay, (int, float)) or exit_delay < 0:
            raise ValueError(f"{w}: the exit's \"delay\" is seconds (5 unless set)")
        out[f] = {"guard": interior_guard(map_name, f),
                  "template": str(g.get("template") or f"template_{f}_bouncer"),
                  "gpos": [float(v) for v in g["position"]], "gheading": float(g.get("heading") or 0),
                  "name": str(g.get("name") or f"{FACTION_NAMES[f]} HQ"),
                  "prompt": str(g.get("prompt") or "Enter HQ"), "side": str(g.get("side") or "civ"),
                  # retail's bouncers can be shot (bouncer.lua makes one invincible only
                  # through its bribe); "invincible": true keeps this guard unhurt
                  "guard_safe": bool(g.get("invincible", False)),
                  # 0.545: "fights": true (any contract) or [contract ids]: while one
                  # runs, the guard keeps its template's hostile range (it fights
                  # attackers in its compound) instead of 0
                  "guard_fights": _guard_fights(w, g.get("fights", False)),
                  # "parking": {position, heading?}: the player's last vehicle is put
                  # there on going in (retail's HQ visit reloads the world instead)
                  "parking": _parking(f"{w}: \"parking\"", i.get("parking")),
                  "marker": marker,
                  "room": [float(v) for v in room["position"]], "rheading": float(room.get("heading") or 0),
                  "camera": cam_pos,
                  "leaders": leaders, "door": door, "door_prompt": str(exit_.get("prompt") or "Leave"),
                  "exit_delay": float(exit_delay), "exit_distance": float(exit_distance),
                  "exit_position": [float(v) for v in exit_pos] if exit_pos else None,
                  "starter": starter, "accept_prompt": str(i.get("accept_prompt") or "Accept contract"),
                  "bribe": bribe is not False, "bribe_cost": bribe_cost,
                  "talk_prompt": str(i.get("talk_prompt") or "Talk"),
                  "greeting": _lines(f"{w} greeting", i.get("greeting")),
                  "greetings": {m: _lines(f"{w} greetings {m}", moods[m]) for m in ("friendly", "neutral", "unfriendly")
                                if moods.get(m)},
                  "deck_greetings": deck_greetings,
                  "nags":_lines(f"{w} nags", i.get("nags")), "stages": _hq_stages(w, i.get("stages")),
                  "ambience": str(ambience) if ambience else None, "hide_hud": i.get("hide_hud", True) is not False,
                  "atmosphere": str(atmosphere) if atmosphere else None,
                  "poses": {str(a): c for a, c in poses.items()},
                  "banter": list(banter), "guard_moods": bool(guard_moods), "respawn": respawn,
                  "chair": chair, "follow": follow,
                  "idle": _lines(f"{w} idle", i.get("idle") or [{"text": "Nothing for you right now. Come back later."}])}
    return out


# Retail's HQ chairs (briefing_interactions.lua, INTERACTIONTYPE_THREESTAGE):
# the player's sit-down, seated loop and stand-up clips and the first and
# last clips' lengths, by faction. They load with the briefing's layers
# (<faction>_briefing's [animation]); a map with a chair loads them itself.
CHAIR_STYLES = {
    "allies": ("allies_interact_sitdown_chair_player", "allies_interact_sitting_chair_player",
               "allies_interact_standup_chair_player", 2.533, 1.833),
    "china": ("china_interact_sitdown_chair_player", "china_interact_sitting_chair_player",
              "china_interact_standup_chair_player", 2.667, 2.0),
    "mafia": ("mafia_sitdownchair_player", "mafia_sittingchair_player", "mafia_getupchair_player", 2.667, 2.333),
    "sk": ("sk_interact_sitdown_chair_player", "sk_interact_sitting_chair_player",
           "sk_interact_getup_chair_player", 3.0, 1.667),
}


# Retail's chairs, placed by the build when an interior names none: its
# briefing attaches the chair and the player to the same hardpoint
# (Briefing_AddActor(chair, hp_player_chair), Actor_AttachToActor(player,
# scene, hp_player_chair)), and the sit clip carries the player into the seat
# (its bone_root ends 0.44-0.46 m behind the standing spot, where china's,
# sk's and the centred mafia chair's seats are). The allies' chair is a rig:
# its seat starts 0.94 m to the side and its own clips swing it under the
# player. Mafia's is attached at its own hp_chair: the seat's centre is put
# 0.56 m behind the spot (0.616: its mesh measured; it was 0.44).
CHAIR_TEMPLATES = {"allies": "template_hq-allies-chair", "china": "template_hq-china-chair",
                   "mafia": "template_hq-mafia-chair", "sk": "template_hq-sk-chair"}
# 0.616 (the big mod's Settlers HQ: "the player's back glitches out the back of
# the chair"): measured from mafiahq_chair's mesh, its seat's centre is 0.10 m
# in front of its origin (seat z -0.22 to 0.42, the back's face at -0.17 to
# -0.22), so the origin goes 0.56 m behind the spot: the seat's centre 0.46 m
# behind, as sk's and china's
CHAIR_BEHIND = {"mafia": 0.56}
# The allies' rig, left at rest (its own clips swing the seat under the
# player in retail's scene; on a map they left it 1 m off in the 0.241
# playtest): the seat's centre at rest, in the rig's frame (x, z), facing the
# rig's +x; and where allies_interact_sitdown_chair_player leaves the hips
# (bone_root), in the player's frame. The chair is turned to face the way the
# player does and moved so its seat is under the hips.
ALLIES_SEAT_REST = (0.94, -0.42)
ALLIES_HIPS = (-0.07, -0.64)
CHAIR_RIG_CLIPS = {}
# The allies' rig with its seat (k_chair) where allies_interact_sitting_chair_chair
# holds it: a placed copy doesn't play the rig's clips (0.241), so the build
# draws the chair as it is while the player sits.
SEATED_ALLIES_CHAIR = "foundry_allieshq_chair_seated"
SEATED_ALLIES_POSE = ((-0.002, -0.703, 0.001, 0.711), (-0.047, 0.72, -0.902))


def _turn(yaw_deg, x, z):
    """A prop's frame turned to yaw (0 faces +z): its (x, z) in the world."""
    a = math.radians(yaw_deg)
    return (x * math.cos(a) + z * math.sin(a), -x * math.sin(a) + z * math.cos(a))


def chair_placement(chair):
    """(template, position, yaw) of the chair the build places for an
    interior's "chair" with no "object": retail's chair of its style at the
    player's spot reading the player's yaw (retail's, measured). The allies'
    rig is drawn seated (SEATED_ALLIES_CHAIR); mafia's, attached at its own
    hardpoint in retail, 0.56 m behind (its mesh measured, 0.616)."""
    x, y, z = chair["position"]
    # The player's frame, in a prop's yaw. Measured (0.242-0.245 hq dumps): a
    # prop placed at yaw Y reads Actor_GetYaw 180 - Y (90 read 90, 0 read
    # 180), and the player turned with Actor_SetYaw(180 - heading) reads
    # 180 - heading. Retail's chair reads the player's yaw: Y = heading.
    # (0.474: before, the player was turned to heading + 180 and the chair to
    # -heading, both facing -heading: right only at 0 and 180.)
    frame = chair["heading"] % 360.0
    if chair["style"] == "allies":
        # measured in retail's allies HQ briefing (0.244's hq dump): the chair
        # and the player at one spot, with the same yaw (the player's
        # Actor_SetYaw: 180 - heading). Drawn by SEATED_ALLIES_CHAIR, the rig
        # with its seat where its sitting clip holds it
        return CHAIR_TEMPLATES["allies"], [x, y, z], frame
    h = math.radians(chair["heading"])
    back = CHAIR_BEHIND.get(chair["style"], 0.0)
    return (CHAIR_TEMPLATES[chair["style"]], [x - back * math.sin(h), y, z - back * math.cos(h)], frame)


def _interior_chair(w, faction, c):
    """An interior's "chair": {"object": <placed chair>, "position": [x, y, z]
    (where the player sits: their feet at the seat's spot), "heading"? (the
    way they face, seated), "style"? (whose HQ animations: allies, china,
    mafia, sk; the interior's faction), "auto"? (seated on coming in, as
    retail; true), "sit_prompt"?, "stand_prompt"?}, or None."""
    if c is None or c is False:
        return None
    if not isinstance(c, dict):
        raise ValueError(f"{w}: \"chair\" is {{\"object\": <name>, \"position\": [x, y, z], \"heading\": <deg>}}")
    # "object": a chair the mod placed itself; none: the build places retail's
    # (chair_placement), named foundry_hqchair_<map>_<faction> by the maps step
    obj = c.get("object") or ""
    p = c.get("position")
    if not isinstance(p, (list, tuple)) or len(p) != 3:
        raise ValueError(f"{w}: the chair needs a \"position\" [x, y, z] (where the player sits)")
    style = str(c.get("style") or faction)
    if style not in CHAIR_STYLES:
        raise ValueError(f"{w}: the chair's \"style\" is one of {', '.join(CHAIR_STYLES)} (whose HQ animations)")
    sit, loop, stand, d1, d3 = CHAIR_STYLES[style]
    return {"object": str(obj), "place": not obj, "position": [float(v) for v in p],
            "heading": float(c.get("heading") or 0),
            "style": style, "auto": bool(c.get("auto", True)), "clips": [sit, loop, stand], "durations": [d1, d3],
            # the allies' rig turns under the player with clips of its own (only on retail's chair)
            "rig": list(CHAIR_RIG_CLIPS.get(style, ())) if not obj else [],
            "sit_prompt": str(c.get("sit_prompt") or "actions.sitdown"),
            "stand_prompt": str(c.get("stand_prompt") or "actions.standup")}


def _interior_follow(w, cam, room):
    """The camera inside, as retail's once the player stands (its follow
    camera, which retail's rooms keep inside their walls): "camera"
    {"mode": "follow" (unless "fixed"), "distance"? (2.5 m), "height"? (1.7 m
    above the player's feet), "bounds"? [[x, z], [x, z]] (the floor's
    corners: the camera stays 0.3 m inside them)}. None for "fixed" (the
    0.231 camera at "position")."""
    mode = str(cam.get("mode") or "follow")
    if mode not in ("follow", "fixed"):
        raise ValueError(f"{w}: the camera's \"mode\" is follow (behind the player, as retail's) or fixed")
    if mode == "fixed":
        return None
    # retail's follow camera stands about 4 m back and 0.8-1.9 m up, looking
    # at the player's head; in a 12 x 10 m room 3 m back and 2.1 m up, looking
    # at the chest (1.3 m), keeps them whole in view under a 3.5 m ceiling
    dist, height = cam.get("distance", 3.0), cam.get("height", 2.1)
    if not isinstance(dist, (int, float)) or not 0.5 <= dist <= 8 or not isinstance(height, (int, float)) \
            or not 0 <= height <= 6:
        raise ValueError(f"{w}: the camera's \"distance\" is 0.5 to 8 m and \"height\" 0 to 6 m")
    b = cam.get("bounds")
    if isinstance(b, (list, tuple)) and any(p is None for p in b):
        b = None                    # one corner set so far (the editor's): not kept in yet
    if b is not None:
        if not (isinstance(b, (list, tuple)) and len(b) == 2 and all(
                isinstance(p, (list, tuple)) and len(p) in (2, 3) for p in b)):
            raise ValueError(f"{w}: the camera's \"bounds\" is the floor's corners [[x, z], [x, z]]")
        # [x, z] or [x, y, z] (the editor's points)
        xs = sorted(float(p[0]) for p in b)
        zs = sorted(float(p[-1]) for p in b)
        b = [xs[0] + 0.3, zs[0] + 0.3, xs[1] - 0.3, zs[1] - 0.3]
        if b[0] > b[2] or b[1] > b[3]:
            raise ValueError(f"{w}: the camera's \"bounds\" is too small a floor (under 0.6 m)")
    h = math.radians(float(room.get("heading") or 0))
    look = cam.get("look", 1.3)
    if not isinstance(look, (int, float)) or not 0 <= look <= 3:
        raise ValueError(f"{w}: the camera's \"look\" is 0 to 3 m (the height on the player it looks at)")
    return {"distance": float(dist), "height": float(height), "look": float(look), "bounds": b,
            "facing": [math.sin(h), math.cos(h)]}


def _follow_row(fw):
    if not fw:
        return "false"
    b = fw["bounds"]
    return ("{ dist = %.2f, up = %.2f, look = %.2f, fx = %.4f, fz = %.4f%s }"
            % (fw["distance"], fw["height"], fw.get("look", 1.3), *fw["facing"],
               ", x0 = %.2f, z0 = %.2f, x1 = %.2f, z1 = %.2f" % tuple(b) if b else ""))


def _chair_row(c):
    if not c:
        return "false"
    h = math.radians(c["heading"])
    return ("{ obj = %s, x = %.2f, y = %.2f, z = %.2f, yaw = %.1f, fx = %.4f, fz = %.4f, sit = %s, loop = %s, "
            "stand = %s, dsit = %.3f, dstand = %.3f, auto = %s, sitprompt = %s, standprompt = %s%s }"
            % (_lua(c["object"]), *c["position"], player_yaw(c["heading"]), math.sin(h), math.cos(h),
               *(_lua(x) for x in c["clips"]), *c["durations"], "TRUE" if c["auto"] else "FALSE",
               _lua_str(c["sit_prompt"]), _lua_str(c["stand_prompt"]),
               (", rig1 = %s, rig2 = %s, rig3 = %s" % tuple(_lua(x) for x in c["rig"])) if c.get("rig") else ""))


def chair_clips(inside):
    """The animations a map's interiors' chairs play (for its load list)."""
    return sorted({clip for i in inside.values() if i.get("chair")
                   for clip in i["chair"]["clips"] + i["chair"].get("rig", [])})


def line_clips(*docs):
    """0.459: the clips staged lines play ("anim"/"anims": anims = { ... } in
    the checked lines' Lua), anywhere in docs (a map's interiors, its
    contracts), for the map's load list as the chairs' are."""
    import json as _json
    out = set()
    for d in docs:
        for m in re.finditer(r"anims = \{ ([^}]*) \}", _json.dumps(d, default=str)):
            out.update(re.findall(r"'([A-Za-z0-9_]+)'", m.group(1)))
    return sorted(out)


def line_voices(*docs):
    """0.541: the voiced staged lines anywhere in docs (a map's interiors,
    its contracts' briefings) as [(cue, text, speaker or None)]: an HQ's
    voiced line shows as the game's subtitle (vo.<cue>, the speaker's name
    from interface.subtitlename.<bank>), not in the message box."""
    out, seen = [], set()

    def unq(t):
        return re.sub(r"\\(.)", r"\1", t)

    def walk(v):
        if isinstance(v, dict):
            for x in v.values():
                walk(x)
        elif isinstance(v, (list, tuple)):
            for x in v:
                walk(x)
        elif isinstance(v, str) and "sound = '" in v:
            for m in re.finditer(r"\{ text = '((?:[^'\\]|\\.)*)', seconds = [^,]*, sound = '([^']*)'"
                                 r"(?:, who = '((?:[^'\\]|\\.)*)')?", v):
                text, cue, who = unq(m.group(1)), m.group(2), m.group(3) and unq(m.group(3))
                if who and text.startswith(who + ": "):
                    text = text[len(who) + 2:]
                if cue.lower() not in seen:
                    seen.add(cue.lower())
                    out.append((cue, text, who))
    for d in docs:
        walk(d)
    return out


# Retail's bouncer banter (bouncer.lua BouncerUsed): <bank>.<cue prefix>, 1-5
BANTER_BANKS = {"allies": "aso.bouaso0", "sk": "sks.bousks0", "china": "cso.boucso0", "mafia": "mso.boumso0"}


def _guard_fights(w, v):
    """0.545: an HQ guard's "fights": false (never: the HQ code holds its fire),
    true (during any contract) or a list of contract ids."""
    if isinstance(v, bool):
        return v
    if isinstance(v, list) and v and all(isinstance(x, str) and re.fullmatch(r"[A-Za-z0-9_]+", x) for x in v):
        return list(v)
    raise ValueError(f"{w}: the guard's \"fights\" is true (during any contract), false, or [contract ids]")


def interiors_lua(prefix, inside, flagged=(), park_models=None):
    """Lua for a new map's HQ interiors, made to play as retail's HQs
    (bouncer.lua, briefing.lua, briefing_utilities.lua):

    - Using the HQ guard fades to black and puts the player in the room
      (where they stood is kept). A guard whose faction is hostile to the
      player offers a bribe instead, as the bouncers do (util_GetBribeCost
      for the chapter, or the interior's "bribe" cost; paid, the faction's
      mood goes to util_GetPostBribeMood and the guard lets you in).
    - Inside, the player has retail's briefing controls: control mode 13
      (move, look and use; no firing or weapon switching; Briefing_Init
      sets the same), and with Foundry Console the weapon put away and
      walking pace (Foundry_HqMode, the rest of Briefing_Init's player
      set-up). Both are put back on leaving or taking the contract.
    - The leaders stand where they are and never fight: each is under
      cinematic control (as retail's briefing boss and starter) and looks
      at the player, set once per actor (one that comes back is a new
      actor), with no hostile range and invincible.
    - The greeting plays on the first visit (per save: scribble
      foundry_hq_greeted_<faction>), then the faction's next contract here ("contact":
      {"interior": faction}, from foundry_contracts' table) has its
      briefing; then the second in command ("starter") gets a gold ring and
      the accept prompt, as retail's starter_trigger; using them starts the
      contract. With no starter, a yes/no box. With no contract, the idle
      lines. Using the first leader (when it isn't the way out) plays the
      briefing again.
    - The way out gets its ring and prompt after the exit's delay (retail:
      5 s); using it fades and puts the player back by the guard.

    {prefix}HqArm() arms the guards and leaders and keeps looking (each
    second for 15 s, then every 5 s, for as long as free roam lasts): a
    guard far from the player may not exist yet, and one that comes back
    (dormant, reloaded) is a new actor to arm again. A guard is armed
    again too when its faction turns hostile or stops being hostile.
    flagged: factions with an HQ point flag ("hqs"): their guard gets a
    ring and name in the world only, not a second HQ blip; others carry
    the HQ flag themselves, as the bouncers do.
    park_models: {model (lower case): template} of the map's own vehicle
    templates, for parking a vehicle a layer placed (no template's block
    for Foundry_ActorTemplate to find): its model names its template."""
    P = prefix
    rows = []
    for f, i in inside.items():
        rows.append(
            "%s = { guard = %s, prompt = %s, name = %s, side = %s, marker = %s, ttype = %s, blip = %s, rx = %.2f, ry = %.2f, rz = %.2f, "
            "rh = %.1f, leaders = { %s }, door = %s, doorprompt = %s, doordist = %.1f, exitdelay = %.1f, talkprompt = %s,\n"
            " starter = %s, acceptprompt = %s, bribe = %s, bribecost = %s,%s cx = %.2f, cy = %.2f, cz = %.2f,\n"
            " amb = %s, atmos = %s, hidehud = %s, banter = { %s }, moods = %s, respawn = %s, gsafe = %s, gfights = %s, park = %s,\n"
            " chair = %s,\n follow = %s,\n poses = { %s },\n"
            " greeting = %s,\n gmood = { %s },\n gdeck = { %s },\n nags = %s,\n idle = %s,\n stages = { %s } },"
            % (f, _lua(i["guard"]), _lua_str(i["prompt"]), _lua_str(i["name"]), _lua(i["side"]),
               ("'ring'" if f in flagged else "'hq'") if i["marker"] == "hq" else "false",
               _lua(f"TARGET_TYPE_HQ_{f.upper()}"), _lua(f"hq{f}"), *i["room"], player_yaw(i["rheading"]),
               ", ".join(_lua(a) for a in i["leaders"]), _lua(i["door"]), _lua_str(i["door_prompt"]),
               i.get("exit_distance", 3.0), i.get("exit_delay", 5.0), _lua_str(i["talk_prompt"]),
               _lua(i["starter"]) if i.get("starter") else "false",
               _lua_str(i.get("accept_prompt") or "Accept contract"),
               "TRUE" if i.get("bribe", True) else "FALSE",
               str(int(i["bribe_cost"])) if i.get("bribe_cost") is not None else "nil",
               (" dx = %.2f, dy = %.2f, dz = %.2f," % tuple(i["exit_position"])) if i.get("exit_position") else "",
               *(i.get("camera") or [i["room"][0], i["room"][1] + 1.8, i["room"][2]]),
               _lua(i["ambience"]) if i.get("ambience") else "nil",
               _lua(i["atmosphere"]) if i.get("atmosphere") else "nil",
               "TRUE" if i.get("hide_hud") else "FALSE",
               ", ".join(_lua(b) for b in i.get("banter") or []),
               "TRUE" if i.get("guard_moods") else "FALSE",
               "TRUE" if i.get("respawn") else "FALSE",
               "TRUE" if i.get("guard_safe") else "FALSE",
               ("{ " + ", ".join(f"[{_lua(c)}] = true" for c in i["guard_fights"]) + " }"
                if isinstance(i.get("guard_fights"), list) else "TRUE" if i.get("guard_fights") else "FALSE"),
               ("{ %.2f, %.2f, %.2f, %.1f }" % (*i["parking"][0], i["parking"][1])) if i.get("parking") else "false",
               _chair_row(i.get("chair")), _follow_row(i.get("follow")),
               ", ".join(f"[{_lua(a)}] = {_lua(c)}" for a, c in sorted((i.get("poses") or {}).items())),
               i["greeting"],
               ", ".join(f"{m} = {lines}" for m, lines in (i.get("greetings") or {}).items()),
               ", ".join(f"{{ card = {_lua(k)}, lines = {lines} }}" for k, lines in i.get("deck_greetings") or []),
               i.get("nags") or "{ }",
               i["idle"],
               ",\n ".join("{ after = %s, gmood = { %s }, idle = %s, nags = %s }" % (
                   _lua(s["after"]), ", ".join(f"{m} = {lines}" for m, lines in s["greetings"].items()),
                   s["idle"] or "nil", s["nags"] or "nil") for s in i.get("stages") or [])))
    return HQ_FINISHED_LUA + f"""-- HQ interiors (Mercenaries Foundry: maps json "interiors"), played as
-- retail's HQs: bouncer, briefing and briefing_utilities
-- util_objectives' helpers call util_misc's util_SetDefault; on SW global
-- has loaded it, on a new map nothing else does
Utility_LoadUtilityScript('util_misc')
Utility_LoadUtilityScript('util_objectives')
{P}Hq = {{
{chr(10).join(rows)}
}}
if not {P}HqArmed then {P}HqArmed = {{}} end
if not {P}HqLeadArmed then {P}HqLeadArmed = {{}} end
if not {P}HqGuardMode then {P}HqGuardMode = {{}} end
if not {P}HqWasQuiet then {P}HqWasQuiet = {{}} end
if not {P}HqUsed then {P}HqUsed = {{}} end
{P}HqParkModels = {{ {", ".join(f"[{_lua(m)}] = {_lua(tm)}" for m, tm in sorted((park_models or {}).items()))} }}
{P}HqWaits = 0
-- The last steps inside, for finding out what happened: {P}HqLog() in
-- Foundry Console's Lua box returns them.
{P}HqSteps = {{}}
function {P}HqTrace(s)
table.insert({P}HqSteps, s)
if table.getn({P}HqSteps) > 10 then table.remove({P}HqSteps, 1) end
Utility_WriteStringToScribbleMemory('{P}hq_log', table.concat({P}HqSteps, ' | '))
end
function {P}HqLog()
return Utility_ReadStringFromScribbleMemory('{P}hq_log') or 'no HQ steps yet'
end
-- Measured numbers for the room, to plugins.log (Foundry Console's
-- Foundry_Log) and returned: the player's and objects' positions and yaws as
-- the game has them, the seat spot and yaw the chair was asked for, where the
-- exit's ring is drawn, the follow camera's target and look-at, the ground's
-- height. On entering, 2 s into the seated loop, after standing, when the way
-- out is armed and every 2 s for the first 10 s; foundry_HqDump() any time.
function {P}HqDump(tag)
local h = {P}HqIn and {P}Hq[{P}HqIn]
local function r(v) if not v then return 'nil' end return Utility_MathFloor(v * 100 + 0.5) / 100 end
local function v3(t) if not t then return 'none' end return '(' .. r(t[1]) .. ', ' .. r(t[2]) .. ', ' .. r(t[3]) .. ')' end
local function at(n)
if not n or n == '' or not Utility_DoesActorExist(n) then return tostring(n) .. '=none' end
local x, y, z = Actor_GetPosition(n)
return n .. '=(' .. r(x) .. ', ' .. r(y) .. ', ' .. r(z) .. ') yaw ' .. r(Actor_GetYaw(n))
end
local s = 'hq dump ' .. (tag or '') .. ' [' .. tostring({P}HqIn) .. '] ' .. at('player0')
if h then
s = s .. ' | room spot (' .. r(h.rx) .. ', ' .. r(h.ry) .. ', ' .. r(h.rz) .. ') setyaw ' .. r(h.rh)
if h.chair then
s = s .. ' | chair ' .. at(h.chair.obj) .. ', seat spot (' .. r(h.chair.x) .. ', ' .. r(h.chair.y) .. ', ' .. r(h.chair.z)
.. ') setyaw ' .. r(h.chair.yaw) .. ', seated ' .. tostring({P}HqSeated)
end
s = s .. ' | exit ' .. at(h.door) .. ', ringed ' .. at({P}HqDoorObj) .. ' at ' .. v3({P}HqRingAt)
s = s .. ' | camera on ' .. tostring({P}HqCamOn) .. ', target ' .. v3({P}HqCamWant) .. ', look ' .. v3({P}HqLookAt)
for i, a in h.leaders do s = s .. ' | ' .. at(a) end
end
local x, y, z = Actor_GetPosition('player0')
if x and Utility_GetTerrainHeightAtXZ then s = s .. ' | ground ' .. r(Utility_GetTerrainHeightAtXZ(x, z)) end
if Foundry_Log then Foundry_Log(s) end
return s
end
function foundry_HqDump() return {P}HqDump('asked') end
function {P}HqDumpSeated() if {P}HqSeated then {P}HqDump('seated +2 s') end end
function {P}HqDumpWalk()
{P}HqDumpN = ({P}HqDumpN or 0) + 1
if not {P}HqIn or {P}HqDumpN > 5 then return end
{P}HqDump(({P}HqDumpTag or 'in the room') .. ' +' .. ({P}HqDumpN * 2) .. ' s')
Event_RelativeTimer('{P}HqDumpWalk', 'b', 2.0)
end
-- bHurt: the guard outside can be shot, as retail's bouncers (unless its
-- "invincible"); the leaders in the room can't (retail's briefing cast).
-- Until 0.264 the guard was invincible too, and bullets went through it.
function {P}HqRules(name, bHurt, fights)
-- 0.545: a guard that "fights" keeps its template's hostile range while a
-- contract it fights in runs (the contract's level load made it new)
local c = fights and Utility_ReadStringFromScribbleMemory('foundry_active_contract')
if c and (fights == TRUE or fights == true or (type(fights) == 'table' and fights[c])) then
if {P}HqFightSaid ~= name .. c then
{P}HqFightSaid = name .. c
if Foundry_Log then Foundry_Log('hq: ' .. name .. ' fights during ' .. c .. ' (hostile range as the template sets it, '
                                .. (bHurt and 'can be hurt' or 'invincible') .. ')') end
end
else
Ai_SetHostileRange(name, 0.0)
end
Actor_SetVerifiable(name, FALSE)
if bHurt then Actor_SetInvincible(name, false) else Actor_SetInvincible(name, true) end
end
-- The player's last vehicle, for its parking spot ("parking") on going in:
-- noted each time they get in (Event_AiInVehicle, armed again either way).
function {P}HqCarIn()
{P}HqCar = Utility_GetActorsVehicle('player0')
Event_AiInVehicle('{P}HqCarOut', 'b', 'player0', FALSE)
end
function {P}HqCarOut()
Event_AiInVehicle('{P}HqCarIn', 'b', 'player0', TRUE)
end
-- Going in: the last vehicle (aircraft too), if where it stands is within
-- 80 m of the guard, to the parking spot (retail's HQ visit reloads the
-- world; this room is on the map). Taking a contract reloads the level and
-- the vehicle with it: its template (Foundry_ActorTemplate) is kept in the
-- save's scribble memory (foundry_hq_park_<faction>) and {P}HqParked spawns
-- it there again on each level load. The memory is kept (0.380: a contract
-- restart, or the free roam after it, spawns it again) until the player
-- drives off in it or it is destroyed. Damage and ammo aren't kept.
function {P}HqPark(h)
local car = {P}HqCar
if not h.park or not car or not Utility_DoesActorExist(car) then return end
local cx, cy, cz = Actor_GetPosition(car)
local gx, gy, gz = Actor_GetPosition(h.guard)
if not cx or not gx then return end
local dx, dz = cx - gx, cz - gz
if dx * dx + dz * dz > 6400 then {P}HqTrace('vehicle too far to park') return end
Actor_SetPosition(car, h.park[1], h.park[2], h.park[3])
Actor_SetYaw(car, h.park[4])
local t, alt = nil, nil
if Foundry_ActorTemplate then t = Foundry_ActorTemplate(car) end
-- a layer's own vehicle: the map's template that draws its model. 0.482:
-- also kept as the fallback for a template a later level load may not have
-- (a vehicle a layer placed under a name of its own, a contract's
-- sw_allies20_technical: a copy of template_gaza_nk_jeepmgun loaded only
-- with that layer)
if Foundry_ActorModel then
local m = Foundry_ActorModel(car)
if m then alt = {P}HqParkModels[m] end
end
if not t then t, alt = alt, nil end
if t and {P}HqIn then
Utility_WriteStringToScribbleMemory('foundry_hq_park_' .. {P}HqIn, t)
Utility_WriteStringToScribbleMemory('foundry_hq_parkalt_' .. {P}HqIn, alt or '')
-- this level's vehicle stands for the memory until the player takes it
{P}HqParkWant[{P}HqIn] = {{ a = car }}
{P}HqParkPollOn()
end
{P}HqTrace('parked the vehicle (' .. (t or 'template not known') .. ')')
end
function {P}HqUnpark(f)
Utility_WriteStringToScribbleMemory('foundry_hq_park_' .. f, '')
Utility_WriteStringToScribbleMemory('foundry_hq_parkalt_' .. f, '')
end
-- Each level load (free roam or a contract): a vehicle kept by {P}HqPark
-- comes back at its HQ's parking spot (0.380) once the player is within
-- 250 m of it, 1 s into the load at the soonest, so it's there as the player
-- walks out (0.452). Spawned that early, a helicopter sat up on its collision
-- boxes for good (0.373; spawned 10 s in, it landed), so 9 s after the spawn
-- {P}HqParkDrop sets one still hanging over the spot down again, the way
-- {P}HqPark moves a vehicle in a settled world. The template's _empty variant is used where the
-- game has one, and it is spawned with no one aboard. {P}HqParkWant[faction] is the
-- template still to spawn, or the vehicle standing for the memory; the
-- memory goes once the player drives off in that vehicle or it is gone.
{P}HqParkWant = {{}}
{P}HqParkFails = {{}}
function {P}HqParkedSoon()
for f, h in {P}Hq do
local t = h.park and Utility_ReadStringFromScribbleMemory('foundry_hq_park_' .. f)
if t and t ~= '' then {P}HqParkWant[f] = t end
end
{P}HqParkPoll = 1
Event_RelativeTimer('{P}HqParked', 'b', 1.0)
end
-- a vehicle spawned early and left hanging over its spot (over 1.5 m above
-- it, not moved, no one in it): set down at the spot again, once
function {P}HqParkDrop()
local v = Utility_GetActorsVehicle('player0')
for f, w in {P}HqParkWant do
if type(w) ~= 'string' and w.drop then
w.drop = nil
local h = {P}Hq[f]
if Utility_DoesActorExist(w.a) and v ~= w.a then
local nx, ny, nz = Actor_GetPosition(w.a)
local dx, dz = 0, 0
if nx then dx, dz = nx - h.park[1], nz - h.park[3] end
if nx and dx * dx + dz * dz < 1 and ny > h.park[2] + 1.5 then
Actor_SetPosition(w.a, h.park[1], h.park[2] + 0.5, h.park[3])
Actor_SetYaw(w.a, h.park[4])
{P}HqTrace('set the parked vehicle down (it hung over its spot)')
end
end
end
end
end
function {P}HqParkPollOn()
if not {P}HqParkPoll then
{P}HqParkPoll = 1
Event_RelativeTimer('{P}HqParked', 'b', 2.0)
end
end
function {P}HqParkSpawn(f, t)
local h = {P}Hq[f]
local name = 'foundry_hq_parked_' .. f
if Utility_DoesActorExist(name) then return name end
if {P}HqParkTry(h, name, t) then return name end
-- 0.482: the map's template for its model when its own isn't loaded
local alt = Utility_ReadStringFromScribbleMemory('foundry_hq_parkalt_' .. f)
if alt and alt ~= '' and alt ~= t and {P}HqParkTry(h, name, alt) then return name end
return nil
end
function {P}HqParkTry(h, name, t)
-- (a template already _empty, or a 0x<hash>, makes a name not loaded,
-- which Foundry_SpawnTemplate turns down)
local e = t .. '_empty'
-- 0.381: and no one aboard either way (an Apache has no _empty template and
-- came back with its pilot); a Foundry Console before 0.381 ignores the 1
if Foundry_SpawnTemplate(e, name, h.park[1], h.park[2] + 0.5, h.park[3], 1) and Utility_DoesActorExist(name) then
{P}HqTrace('restored the parked vehicle (' .. e .. ')')
elseif Foundry_SpawnTemplate(t, name, h.park[1], h.park[2] + 0.5, h.park[3], 1) and Utility_DoesActorExist(name) then
{P}HqTrace('restored the parked vehicle (' .. t .. ')')
else
return nil
end
Actor_SetYaw(name, h.park[4])
return name
end
function {P}HqParked()
{P}HqParkPoll = nil
if not Foundry_SpawnTemplate then return end
local px, py, pz = Actor_GetPosition('player0')
local v = Utility_GetActorsVehicle('player0')
local vx, vy, vz = nil, nil, nil
if v then vx, vy, vz = Actor_GetPosition(v) end
local more = nil
for f, w in {P}HqParkWant do
local h = {P}Hq[f]
if type(w) == 'string' then
local dx, dz = 0, 0
if px then dx, dz = px - h.park[1], pz - h.park[3] end
if px and dx * dx + dz * dz < 62500 then
local name = {P}HqParkSpawn(f, w)
if name then
{P}HqParkWant[f] = {{ a = name, drop = 1 }}
Event_RelativeTimer('{P}HqParkDrop', 'b', 9.0)
else
-- 0.480: a template no level loads (a save from before 0.480 kept a
-- layer's own copy): forgotten after 10 tries (a layer can load late)
{P}HqParkFails[f] = ({P}HqParkFails[f] or 0) + 1
if {P}HqParkFails[f] >= 10 then
{P}HqTrace('the parked vehicle (' .. w .. ') cannot be spawned: forgotten')
{P}HqUnpark(f)
{P}HqParkWant[f] = nil
end
end
end
more = 1
elseif not Utility_DoesActorExist(w.a) then
{P}HqUnpark(f)
{P}HqParkWant[f] = nil
else
local nx, ny, nz = Actor_GetPosition(w.a)
if vx and nx and (vx - nx) * (vx - nx) + (vz - nz) * (vz - nz) < 1 then
local dx, dz = nx - h.park[1], nz - h.park[3]
-- driven 15 m from the spot: taken
if dx * dx + dz * dz > 225 then
{P}HqUnpark(f)
{P}HqParkWant[f] = nil
{P}HqTrace('the parked vehicle was taken')
else
more = 1
end
else
more = 1
end
end
end
if more then {P}HqParkPollOn() end
end
function {P}HqArm()
if not {P}HqCarWatch then
{P}HqCarWatch = 1
Event_AiInVehicle('{P}HqCarIn', 'b', 'player0', TRUE)
end
-- one look-timer at a time: a new start replaces the one waiting
if {P}HqTimer then Event_CancelEvent({P}HqTimer) {P}HqTimer = nil end
{P}HqWaits = 0
{P}HqLook()
end
-- 'bribe' while the faction is hostile to the player (and the interior
-- takes bribes), else 'enter'
function {P}HqGuardWants(f)
local h = {P}Hq[f]
if h.bribe and Faction_GetAttitude(f, 'prokat') == 0 then return 'bribe' end
return 'enter'
end
function {P}HqLook()
-- the next look first, so an error in this one doesn't stop the looking
{P}HqWaits = {P}HqWaits + 1
if {P}HqWaits <= 15 then
{P}HqTimer = Event_RelativeTimer('{P}HqLook', 'b', 1.0)
else
{P}HqTimer = Event_RelativeTimer('{P}HqLook', 'b', 5.0)
end
for f, h in {P}Hq do
local bQuiet = foundry_HqFinished(f)
local sFlag = foundry_HqFlagAt(f)
if {P}HqWasQuiet[f] ~= sFlag then
local bFirst = {P}HqWasQuiet[f] == nil
{P}HqWasQuiet[f] = sFlag
if not bFirst and {P}HqFlags then {P}HqFlags() end   -- a contract allowed (or taken) since free roam started
end
if Utility_DoesActorExist(h.guard) and {P}HqIn ~= f and bQuiet then
-- every contract inside done: no ring, no "Enter HQ" (once per guard)
if {P}HqArmed[h.guard] ~= 'finished' then
{P}HqArmed[h.guard] = 'finished'
{P}HqGuardMode[f] = nil
Objective_Remove(h.guard)
{P}HqUnuse(h.guard)
end
Ai_SetFaction(h.guard, h.side)
{P}HqRules(h.guard, not h.gsafe, h.gfights)
elseif Utility_DoesActorExist(h.guard) then
local iActor = Utility_GetActorAsInt(h.guard)
Ai_SetFaction(h.guard, h.side)   -- again each look: a side set while it slept doesn't hold
{P}HqRules(h.guard, not h.gsafe, h.gfights)
local sWants = {P}HqGuardWants(f)
if {P}HqArmed[h.guard] ~= iActor then
{P}HqArmed[h.guard] = iActor
{P}HqGuardMode[f] = nil
Ai_CommandQueue(h.guard, 'Wait', 'hiPri')
if h.marker == 'hq' then
util_SetupSingleTargetActorObjective(h.guard, h.name, '', 'OBJECTIVE_TYPE_PRIMARY', h.guard, h.name, h.ttype, TRUE, TRUE, TRUE, h.blip)   -- (the game's Lua has no string library)
elseif h.marker == 'ring' then
-- the bouncers' gold ring and caption (the HQ target type), in the world
-- only: the HQ point already has the flag on the radar and PDA map
util_SetupSingleTargetActorObjective(h.guard, h.name, '', 'OBJECTIVE_TYPE_PRIMARY', h.guard, h.name, h.ttype, FALSE, FALSE, TRUE, h.blip)
end
end
if {P}HqGuardMode[f] ~= sWants and {P}HqIn ~= f and {P}HqBribing ~= f then
{P}HqGuardMode[f] = sWants
if sWants == 'bribe' then
{P}HqUse(h.guard, 'action.bribe.text', '{P}HqBribe_' .. f)
else
{P}HqUse(h.guard, h.prompt, '{P}HqEnter_' .. f)
end
end
end
for i, a in h.leaders do
{P}HqLeader(a)
end
if h.moods and {P}HqIn ~= f then {P}HqMood(f, h) end
end
end
-- The guard's mood within 15 m (retail's BouncerMoodReaction): friendly,
-- neutral or unfriendly by the faction's attitude, every 5 s or so; none when
-- hostile.
if not {P}HqMoodWait then {P}HqMoodWait = {{}} end
function {P}HqMood(f, h)
if not Utility_DoesActorExist(h.guard) then return end
{P}HqMoodWait[f] = ({P}HqMoodWait[f] or 0) - 1
if {P}HqMoodWait[f] > 0 then return end
local px, py, pz = Actor_GetPosition('player0')
local gx, gy, gz = Actor_GetPosition(h.guard)
if not px or not gx then return end
local dx, dy, dz = px - gx, py - gy, pz - gz
if dx * dx + dy * dy + dz * dz > 225 then return end
local att = Faction_GetAttitude(f, 'prokat')
local anim = nil
if att == 3 then anim = 'fb_mood_friendly' elseif att == 2 then anim = 'fb_mood_neutral' elseif att == 1 then anim = 'fb_mood_unfriendly' end
if not anim then return end
Actor_PlayHumanAnimationByHandle(Utility_GetActor(h.guard), anim)
-- looked for each second at first, then each 5 s: about every 5 s either way
if {P}HqWaits <= 15 then {P}HqMoodWait[f] = 5 else {P}HqMoodWait[f] = 1 end
end
-- A leader stands and never fights: cinematic control (retail's briefing
-- boss and starter), once per actor; the rules each look.
function {P}HqLeader(a)
if not Utility_DoesActorExist(a) then return end
local iActor = Utility_GetActorAsInt(a)
{P}HqRules(a)
if {P}HqLeadArmed[a] ~= iActor then
{P}HqLeadArmed[a] = iActor
Ai_CommandQueue(a, 'Wait', 'hiPri')
Actor_EnableCinematicControl(a, TRUE)
Actor_LookAtActor(a, 'player0')
end
end
-- Using an actor: one event at a time per actor (the one waiting is cancelled).
function {P}HqUse(name, prompt, cb, dist)
if Utility_DoesActorExist(name) then
if {P}HqUsed[name] then Event_CancelEvent({P}HqUsed[name]) end
if dist then
-- (actor, on, prompt, flag, use distance), as retail's briefing exit and starter
Actor_EnableScriptedUse(name, TRUE, prompt, FALSE, dist)
else
Actor_EnableScriptedUse(name, TRUE, prompt)
end
{P}HqUsed[name] = Event_ActorUsed(cb, 'b', name)
end
end
function {P}HqUnuse(name)
if {P}HqUsed[name] then Event_CancelEvent({P}HqUsed[name]) {P}HqUsed[name] = nil end
if Utility_DoesActorExist(name) then Actor_EnableScriptedUse(name, FALSE, '') end
end
-- The faction's next contract inside: in foundry_contracts' table, on this
-- map, not done (or repeatable), unlocked and not lost.
function {P}HqContract(f)
if not tFoundryContracts then return nil end
for i, c in tFoundryContracts do
local bMine = ({P}HqOnly and c.id == {P}HqOnly) or (not {P}HqOnly and not c.px)
if bMine and c.interior == f and c.map == sFoundryOnMap and not (foundry_IsDone(c) and not c.repeatable)
and foundry_Unlocked(c) and not Utility_ReadNumberFromScribbleMemory('foundry_lost_' .. c.id) then
return c
end
end
return nil
end
-- A hostile faction's guard: a bribe, as retail's bouncers (BouncerBribeRequested).
function {P}HqBribe(f)
local h = {P}Hq[f]
{P}HqBribing = f
{P}HqUnuse(h.guard)
{P}HqGuardMode[f] = nil
{P}HqBribeCost = h.bribecost or util_GetBribeCost(Utility_ReadNumberFromScribbleMemory('chapter')) or 25000
local sDialog = Utility_GetStringById('interface.factionbribeq1.dialog') .. '[n][n]'
.. Utility_GetStringById('interface.factionbribeq2.dialog') .. ': ' .. Utility_FormatCurrency({P}HqBribeCost)
local sYes = '{P}HqBribeShort'
if Player_GetMoney() >= {P}HqBribeCost then sYes = '{P}HqBribeYes' end
Utility_QuestionBox(Utility_GetStringById('interface.factionbribeq.name'), sDialog, true, sYes, '{P}HqBribeDone')
end
function {P}HqBribeYes()
Utility_MessageBox(Utility_GetStringById('interface.factionbribeyea.name'),
Utility_GetStringById('interface.factionbribeyea.dialog'), true, '{P}HqBribePaid')
end
function {P}HqBribePaid()
Faction_SetRelation({P}HqBribing, 'prokat', util_GetPostBribeMood())
Player_AdjustMoney(-{P}HqBribeCost, 'interface.economyevent.bribe')
{P}HqBribeDone()
end
function {P}HqBribeShort()
Utility_MessageBox(Utility_GetStringById('interface.factionbribenay.name'),
Utility_GetStringById('interface.factionbribenay.dialog'), true, '{P}HqBribeDone')
end
-- the guard again: 'enter' if the bribe was paid, else the bribe
function {P}HqBribeDone()
{P}HqBribing = nil
{P}HqArm()
end
-- Retail's briefing controls (Briefing_Init): control mode 13, and with
-- Foundry Console the weapon put away and walking pace; put back by
-- {P}HqRelease. The HUD stays: retail's briefing hides it (its lines are
-- voiced), but here the lines are message boxes and the rings HUD markers.
function {P}HqHold()
if {P}HqHeld then return end
{P}HqHeld = 1
{P}HqControl = Player_DisableControl()
Player_EnableControl(13)
if Foundry_HqMode then Foundry_HqMode(TRUE) end
-- the room's atmosphere, as retail's briefing: the music stopped, the
-- room's ambience cue, the HUD hidden if asked (retail's lines are voiced)
local h = {P}HqIn and {P}Hq[{P}HqIn]
Audio_StopMusic()
if h and h.amb then Briefing_SetAmbientSoundCue(h.amb, 30, 40) {P}HqAmbOn = 1 end
-- 0.552: the world outside quietened, as retail's intro cinematic does while
-- its own ambience plays (Audio_SetCinematicDuckQuiet); and the sounds the
-- scripts play that are still on (Gaza's call to prayer) stopped: the room
-- is on the map, so the city's emitters and sounds carried in
local said = {{}}
if Audio_SetCinematicDuckQuiet then Audio_SetCinematicDuckQuiet(1) {P}HqDucked = 1 end
if tFoundrySounds and Audio_SoundIsPlaying and Audio_StopSound then
for hs, cue in pairs(tFoundrySounds) do
if Audio_SoundIsPlaying(hs) then Audio_StopSound(hs) table.insert(said, cue) end
tFoundrySounds[hs] = nil
end
end
if Foundry_Log then
Foundry_Log('hq mode: outside sound ' .. ({P}HqDucked and 'ducked (Audio_SetCinematicDuckQuiet)' or 'NOT ducked (no Audio_SetCinematicDuckQuiet)')
  .. ', room ambience ' .. tostring(h and h.amb or 'none')
  .. (table.getn(said) > 0 and ('; stopped ' .. table.concat(said, ', ')) or '; no script sound playing'))
end
if h and h.hidehud then {P}HqHud(false, 'on entry (' .. tostring({P}HqIn) .. ')') {P}HqHudOff = 1 end
-- 0.459: the room's atmosphere preset (its AmbientRGB: retail's rooms 80, 80, 80), as retail's briefing
if h and h.atmos then Mission_EnableAtmosphere(h.atmos, TRUE) {P}HqAtmosOn = h.atmos end
-- 0.459: the room's people in their poses (a looping clip each: seated at a table)
if h then for a, c in h.poses do {P}HqPose(a, c) end {P}HqPosed = h.poses end
end
function {P}HqPose(a, c)
if Utility_DoesActorExist(a) then Actor_PlayHumanAnimation(a, c, RS_AFLG_LOOP + RS_AFLG_NOHEAD) end
end
-- The camera inside: a fixed spot in the room (retail's briefing shows the
-- room's own shot, never the follow camera, which a room on the map pushes
-- behind its walls): on the speaker while lines play, else on the player.
function {P}HqCam(sLook)
local h = {P}HqIn and {P}Hq[{P}HqIn]
if not h then return end
if h.follow then {P}HqFollowOn(h) return end
if not {P}HqCamOn then
Camera_DetachFromActor()
Camera_SetMode('RS_SCRIPT_VIEW')
Camera_SetPosition(h.cx, h.cy, h.cz)
{P}HqCamOn = 1
end
if not sLook or not Utility_DoesActorExist(sLook) then sLook = 'player0' end
Camera_SetInterestActor(sLook)
end
-- The follow camera inside (retail's, once the player stands; its rooms keep
-- it inside their walls, ours mightn't): the scripted camera behind the way
-- the player last walked (at first the way they face coming in, or seated),
-- "distance" back and "height" up, kept inside the floor's "bounds", moved
-- each 0.05 s. (No math library in the game's Lua: lengths by Newton's method.)
function {P}HqFollowOn(h)
if {P}HqFollowT then return end
Camera_DetachFromActor()
Camera_SetMode('RS_SCRIPT_VIEW')
{P}HqCamOn = 1
{P}HqFx, {P}HqFz = h.follow.fx, h.follow.fz
if {P}HqSeated and h.chair then {P}HqFx, {P}HqFz = h.chair.fx, h.chair.fz end
{P}HqLastX = nil
{P}HqCamAt, {P}HqLookAt = nil, nil
{P}HqFollow()
end
function {P}HqLen(d2)
local l = d2
if l < 1 then l = 1 end
for i = 1, 8 do l = (l + d2 / l) * 0.5 end
return l
end
function {P}HqFollow()
{P}HqFollowT = nil
local h = {P}HqIn and {P}Hq[{P}HqIn]
if not h or not h.follow or not {P}HqCamOn then return end
local fw = h.follow
local x, y, z = Actor_GetPosition('player0')
if x then
-- A trailing camera (0.248): it keeps its own side of the player and is
-- only pulled in or out to "distance", so turning on the spot doesn't swing
-- it round the room (following his facing or walking direction did: the
-- 0.247 dumps had his yaw swing 180 degrees in 2 s). Seated, and at first,
-- it goes behind the way he faces. Eased a little each tick and set
-- directly: restarted glides (0.245-0.247) stuttered.
local c = {P}HqCamAt
local cy, ly = y + fw.up, y + fw.look
local tx, tz
if not c or {P}HqSeated then
tx, tz = x - {P}HqFx * fw.dist, z - {P}HqFz * fw.dist
else
local dx, dz = c[1] - x, c[3] - z
local l = {P}HqLen(dx * dx + dz * dz)
if l < 0.05 then dx, dz, l = -{P}HqFx, -{P}HqFz, 1 end
tx, tz = x + dx / l * fw.dist, z + dz / l * fw.dist
end
if fw.x0 then
if tx < fw.x0 then tx = fw.x0 elseif tx > fw.x1 then tx = fw.x1 end
if tz < fw.z0 then tz = fw.z0 elseif tz > fw.z1 then tz = fw.z1 end
end
{P}HqCamWant = {{ tx, cy, tz }}
local l = {P}HqLookAt
if not c then
c = {{ tx, cy, tz }}
l = {{ x, ly, z }}
else
c[1] = c[1] + (tx - c[1]) * 0.15   c[2] = c[2] + (cy - c[2]) * 0.15   c[3] = c[3] + (tz - c[3]) * 0.15
l[1] = l[1] + (x - l[1]) * 0.25   l[2] = l[2] + (ly - l[2]) * 0.25   l[3] = l[3] + (z - l[3]) * 0.25
end
{P}HqCamAt, {P}HqLookAt = c, l
Camera_SetPosition(c[1], c[2], c[3])
Camera_SetInterestPosition(l[1], l[2], l[3])
end
{P}HqFollowT = Event_RelativeTimer('{P}HqFollow', 'b', 0.033)
end
function {P}HqCamOff()
if {P}HqFollowT then Event_CancelEvent({P}HqFollowT) {P}HqFollowT = nil end
if not {P}HqCamOn then return end
{P}HqCamOn = nil
Camera_SetMode('RS_ACTOR_VIEW')
end
-- The chair (retail's three-stage chair interaction, TrivialInteraction):
-- the sit-down clip, then the seated loop with use-only control and the
-- chair's "Stand up" prompt, then the stand-up clip and control mode 13
-- again, with "Sit down" on the chair. The player is put on the seat's spot
-- (retail attaches them to the briefing scene's hp_player_chair); the camera
-- stays the room's fixed one.
function {P}HqSit()
local h = {P}HqIn and {P}Hq[{P}HqIn]
if not h or not h.chair or {P}HqSeated then return end
local c = h.chair
-- no chair, no seat: nothing would take the "Stand up" prompt
if not Utility_DoesActorExist(c.obj) then {P}HqTrace('no chair ' .. c.obj) return end
{P}HqUnuse(c.obj)
{P}HqSeated = 1
{P}HqTrace('sit')
Player_DisableControl()
Actor_EnableCinematicControl('player0', TRUE)
Actor_EnableCollision('player0', FALSE)
Actor_SetPosition('player0', c.x, c.y, c.z)
Actor_SetYaw('player0', c.yaw)
{P}HqFx, {P}HqFz = c.fx, c.fz          -- the follow camera behind the seat
Actor_PlayHumanAnimation('player0', c.sit, RS_AFLG_NOHEAD)
if c.rig1 then Actor_PlayAnimation(c.obj, c.rig1) end      -- retail's allies chair turns under the player
{P}HqSitTimer = Event_RelativeTimer('{P}HqSitting', 'b', c.dsit)
end
function {P}HqSitting()
{P}HqSitTimer = nil
local h = {P}HqIn and {P}Hq[{P}HqIn]
if not h or not {P}HqSeated then return end
Player_EnableUseOnlyControl()
Actor_PlayHumanAnimation('player0', h.chair.loop, RS_AFLG_LOOP + RS_AFLG_NOHEAD)
if h.chair.rig2 then Actor_PlayAnimation(h.chair.obj, h.chair.rig2, RS_AFLG_LOOP) end
{P}HqUse(h.chair.obj, h.chair.standprompt, '{P}HqStand')
Event_RelativeTimer('{P}HqDumpSeated', 'b', 2.0)
end
function {P}HqStand()
local h = {P}HqIn and {P}Hq[{P}HqIn]
if not h or not {P}HqSeated then return end
{P}HqUnuse(h.chair.obj)
{P}HqTrace('stand')
Player_DisableControl()
Actor_PlayHumanAnimation('player0', h.chair.stand, RS_AFLG_NOHEAD)
if h.chair.rig3 then Actor_StopAnimation(h.chair.obj) Actor_PlayAnimation(h.chair.obj, h.chair.rig3) end
{P}HqSitTimer = Event_RelativeTimer('{P}HqStood', 'b', h.chair.dstand)
end
function {P}HqStood()
{P}HqSitTimer = nil
local h = {P}HqIn and {P}Hq[{P}HqIn]
{P}HqUnseat()
-- "Sit down" again, within 1 m only: at the default reach it took E from
-- the way out by the door (0.247 playtest: sat down again trying to leave)
if h and h.chair then {P}HqUse(h.chair.obj, h.chair.sitprompt, '{P}HqSit', 1.0) end
{P}HqDump('stood up')
-- and every 2 s for 10 s after: the walking (the camera following)
{P}HqDumpN = 0
{P}HqDumpTag = 'after standing'
Event_RelativeTimer('{P}HqDumpWalk', 'b', 2.0)
end
-- Out of the chair at once (leaving, or taking the contract while seated).
function {P}HqUnseat()
if {P}HqSitTimer then Event_CancelEvent({P}HqSitTimer) {P}HqSitTimer = nil end
if not {P}HqSeated then return end
{P}HqSeated = nil
local h = {P}HqIn and {P}Hq[{P}HqIn]
if h and h.chair and h.chair.rig1 and Utility_DoesActorExist(h.chair.obj) then Actor_StopAnimation(h.chair.obj) end
Actor_StopAnimation('player0')
Actor_EnableCinematicControl('player0', FALSE)
Actor_EnableCollision('player0', TRUE)
Player_EnableControl(13)
end
function {P}HqRelease()
{P}HqUnseat()
{P}HqCamOff()
{P}HqNagStop()
if {P}HqAmbOn then Briefing_SetAmbientSoundCue('', 0, 0) {P}HqAmbOn = nil end
if {P}HqDucked then
Audio_SetCinematicDuckQuiet(0)
{P}HqDucked = nil
if Foundry_Log then Foundry_Log('hq mode: outside sound back') end
end
-- the world's weather back (the preset's own light with it)
if {P}HqAtmosOn then Mission_EnableAtmosphere({P}HqAtmosOn, FALSE) {P}HqAtmosOn = nil end
if {P}HqPosed then for a, c in {P}HqPosed do if Utility_DoesActorExist(a) then Actor_StopAnimation(a) end end {P}HqPosed = nil end
-- the HUD back whatever hid it, as retail's Briefing_Exit does (the 0.241
-- playtest lost it for good after a visit)
{P}HqHud(true, 'out of the HQ')
{P}HqHudOff = nil
{P}HqTalkHud = nil
if not {P}HqHeld then return end
{P}HqHeld = nil
if Foundry_HqMode then Foundry_HqMode(FALSE) end
Player_EnableControl({P}HqControl or 0)
{P}HqControl = nil
end
function {P}HqEnter(f)
local h = {P}Hq[f]
{P}HqTrace('enter ' .. f)
{P}HqIn = f
{P}HqUnuse(h.guard)
{P}HqBack = {{ Actor_GetPosition('player0') }}
-- the guard's banter first, as retail's bouncer (BouncerUsed), then in
local n = table.getn(h.banter)
if n > 0 and Utility_DoesActorExist(h.guard) then
local cue = h.banter[util_GetRandomIntInRange(1, n)]
{P}HqTrace('banter ' .. cue)
Audio_PlayVoiceoverCB(cue, '{P}HqGoIn', h.guard)
else
{P}HqGoIn()
end
end
-- A placed giver's way in (a contract's "contact" with "interior" and
-- "position", as retail's ace bouncer): the room briefs that contract alone.
function {P}HqEnterFor(f, id, giver)
local h = {P}Hq[f]
if not h or {P}HqIn then return end
{P}HqTrace('enter ' .. f .. ' for ' .. id)
{P}HqIn = f
{P}HqOnly = id
{P}HqUnuse(h.guard)
{P}HqGuardMode[f] = nil
if giver and Utility_DoesActorExist(giver) then Actor_EnableScriptedUse(giver, FALSE, '') end
{P}HqBack = {{ Actor_GetPosition('player0') }}
{P}HqGoIn()
end
function {P}HqGoIn()
Cinematic_FadeOut(0.5)
Event_RelativeTimer('{P}HqInside', 'b', 0.6)
end
function {P}HqInside()
local h = {P}Hq[{P}HqIn]
{P}HqTrace('inside')
-- 0.549: the HUD (minimap, gauges) hidden for the whole visit, as retail's
-- briefing rooms (Ui_EnableHud(FALSE) on entry, back in Briefing_Exit);
-- {P}HqRelease brings it back however the player leaves. A room's
-- "hide_hud": false keeps it.
if h.hidehud and not {P}HqHudOff then
{P}HqHud(false, 'on entry (' .. {P}HqIn .. ')')
{P}HqHudOff = 1
end
if h.chair and h.chair.auto then
-- by the chair, to be seated at once (retail's AutoInteractWithChair)
Actor_SetPosition('player0', h.chair.x, h.chair.y, h.chair.z)
Actor_SetYaw('player0', h.chair.yaw)
else
Actor_SetPosition('player0', h.rx, h.ry, h.rz)
Actor_SetYaw('player0', h.rh)
end
for i, a in h.leaders do
{P}HqLeader(a)
if Utility_DoesActorExist(a) then Actor_LookAtActor(a, 'player0') end
end
{P}HqPark(h)
{P}HqHold()
{P}HqCam(h.leaders[1])
Event_RelativeTimer('{P}HqLit', 'b', 0.5)
end
-- 0.553: the HUD off and on. The release game's Ui_EnableHud does nothing
-- (0x115990 only prints the call stack, compiled out), so 0.549-0.552 never
-- hid it. The HUD hides itself for a cinematic: Cinematic_SignalStart posts
-- the event its handler (0x10AA70) takes to put the minimap, gauges and
-- prompts away, Cinematic_SignalEnd brings them back. No other code listens
-- for them. One start per hide, one end per show.
-- 0.561: that didn't keep the HUD away in Gaza's HQs. With Foundry Console,
-- Foundry_HudHide keeps every HUD widget's hidden flag set each frame (their
-- draw skips while it is) and puts them back after; the cinematic signals
-- are the fallback without it.
-- 0.574: the widget flags didn't keep it away either. Foundry_HudHide(1, hq)
-- now has the port skip the HUD canvases' draw itself (as its F10 toggle),
-- the subtitles, messages and use prompts kept; the plugin logs it each second.
function {P}HqHud(on, why)
if on then
if not {P}HqHudGone then return end
local how = {P}HqHudGone
{P}HqHudGone = nil
if how == 'widgets' then
Foundry_HudHide(0)
else
Cinematic_SignalEnd()
end
if Foundry_Log then Foundry_Log('hq mode: HUD back (' .. why .. '; ' .. (how == 'widgets' and 'Foundry_HudHide(0)' or 'Cinematic_SignalEnd') .. ')') end
else
if {P}HqHudGone then return end
local ok, said
if Foundry_HudHide then ok, said = Foundry_HudHide(1, tostring({P}HqIn)) end
if ok then
{P}HqHudGone = 'widgets'
if Foundry_Log then Foundry_Log('hq mode: HUD hidden, its draw skipped ' .. why .. ' (Foundry_HudHide: ' .. tostring(said) .. ')') end
else
{P}HqHudGone = 'cinematic'
Cinematic_SignalStart()
if Foundry_Log then Foundry_Log('hq mode: HUD hidden by Cinematic_SignalStart ' .. why .. (said and (' (Foundry_HudHide: ' .. tostring(said) .. ')') or ' (no Foundry_HudHide)')) end
end
end
end
-- 0.623: "stages": the lines of the last one whose contract is done
function {P}HqStage(h)
for i, s in ipairs(h.stages or {{}}) do
if Utility_ReadNumberFromScribbleMemory('foundry_done_' .. s.after) then
for m, lines in pairs(s.gmood) do h.gmood[m] = lines end
if s.idle then h.idle = s.idle end
if s.nags then h.nags = s.nags end
{P}HqTrace('stage ' .. i .. ' (after ' .. s.after .. ')')
end
end
end
function {P}HqLit()
local h = {P}Hq[{P}HqIn]
{P}HqStage(h)
Cinematic_FadeIn(0.5)
{P}HqDump('entered')
{P}HqDumpN = 0
{P}HqDumpTag = nil
Event_RelativeTimer('{P}HqDumpWalk', 'b', 2.0)
{P}HqDoorTimer = Event_RelativeTimer('{P}HqDoor', 'b', h.exitdelay)
if h.chair then
if h.chair.auto then {P}HqSit() else {P}HqUse(h.chair.obj, h.chair.sitprompt, '{P}HqSit') end
end
-- one greeting per visit, then the briefing (or the idle lines), as
-- retail's: the first visit's greeting (per save), else the one by mood.
-- (Until 0.263 the first visit played both, one set after the other.)
local sKey = 'foundry_hq_greeted_' .. {P}HqIn
if Utility_ReadNumberFromScribbleMemory(sKey) == 1 or table.getn(h.greeting) == 0 then
{P}HqTrace('lit: again, no greeting')
{P}HqMoodGreeting()
else
Utility_WriteNumberToScribbleMemory(sKey, 1)
{P}HqTrace('lit: greeting')
{P}HqSay(h.greeting, {P}HqOffer, 'greeting (first visit)')
end
end
-- Every visit: a greeting by the faction's mood toward the player (retail's
-- ch<n>_<faction>_greetings: friendly, neutral, unfriendly), then the offer.
function {P}HqMoodGreeting()
local f = {P}HqIn
if not f then return end
local h = {P}Hq[f]
-- 0.469: a Deck card verified since ("deck_greetings"): its lines instead,
-- once (the card's state as the PDA shows it on this map: its own deck's)
if h.gdeck then
for i, g in h.gdeck do
local s = Utility_ReadStringFromScribbleMemory(g.card .. 'status')
local said = 'foundry_hq_deck_' .. f .. '_' .. g.card
if (s == 'killed' or s == 'captured') and not Utility_ReadNumberFromScribbleMemory(said) then
Utility_WriteNumberToScribbleMemory(said, 1)
{P}HqTrace('deck greeting ' .. g.card)
{P}HqSay(g.lines, {P}HqOffer, 'deck greeting ' .. g.card)
return
end
end
end
local att = Faction_GetAttitude(f, 'prokat')
local lines = nil
if att == 3 then lines = h.gmood.friendly
elseif att == 2 then lines = h.gmood.neutral
else lines = h.gmood.unfriendly end
if lines and table.getn(lines) > 0 then
{P}HqTrace('mood greeting ' .. att)
{P}HqSay(lines, {P}HqOffer, 'greeting ' .. (att == 3 and 'friendly' or att == 2 and 'neutral' or 'unfriendly'))
else
{P}HqOffer()
end
end
-- The way out: its ring and prompt (retail's EnableExit).
function {P}HqDoor()
{P}HqDoorTimer = nil
local h = {P}HqIn and {P}Hq[{P}HqIn]
if not h then return end
if h.door ~= '' and Utility_DoesActorExist(h.door) then
-- Retail's exit is a cube its briefing spawns (Briefing_AddActor), ringed
-- with Objective_SetTargetActor; the engine draws no world ring at a point
-- (retail never asks it to), and none showed on our placed cube (0.240-
-- 0.244). So the way out spawns a cube from the placed one, as retail
-- spawns its objects (Mission_Spawn), and rings and uses that.
local door = h.door
if h.dx then
local px, py, pz = Actor_GetPosition('player0')
local ry = h.dy
if py and py > ry then ry = py end
local spawned = h.door .. '_out'
if not Utility_DoesActorExist(spawned) then Mission_Spawn(h.door, spawned, h.dx, ry, h.dz, 0) end
if Utility_DoesActorExist(spawned) then door = spawned {P}HqDoorSpawned = spawned end
{P}HqRingAt = {{ h.dx, ry, h.dz }}
end
{P}HqDoorObj = door
{P}HqUse(door, h.doorprompt, '{P}HqLeave', h.doordist)
-- the faction's HQ ring type (the guards' and givers' gold rings draw;
-- retail's briefing-scene TARGET_TYPE_UNDEFINED drew none on a map)
Objective_SetTargetActor('{P}obj_exit', door, '', h.ttype, 'blip', TRUE, TRUE, TRUE, 0.5)
{P}HqTrace('door ' .. door .. ' armed')
{P}HqDump('exit armed')
elseif h.dx then
-- a point ("exit" "position"): its ring, and coming near asks to leave
local px, py, pz = Actor_GetPosition('player0')
local ry = h.dy
if py and py > ry then ry = py + 0.02 end
Objective_SetTargetVector('{P}obj_exit', '{P}obj_exit', h.doorprompt, h.ttype, 'blip', h.dx, ry, h.dz, FALSE, FALSE, TRUE)
{P}HqRingAt = {{ h.dx, ry, h.dz }}
{P}HqDump('exit armed (point)')
{P}HqDoorNear()
{P}HqTrace('door point armed (no ' .. h.door .. '), ring at y ' .. ry)
else
{P}HqTrace('door ' .. h.door .. ' not found (give "exit" a "position")')
end
end
function {P}HqDoorNear()
local h = {P}HqIn and {P}Hq[{P}HqIn]
if not h or not h.dx then return end
{P}HqDoorEv = Event_ActorToVectorProximity('{P}HqAtDoor', 'b', 'player0', h.dx, h.dy, h.dz, h.doordist, TRUE)
end
function {P}HqAtDoor()
{P}HqDoorEv = nil
local h = {P}HqIn and {P}Hq[{P}HqIn]
if not h then return end
Utility_QuestionBox(h.doorprompt, h.doorprompt .. '?', true, '{P}HqLeave', '{P}HqDoorLater')
end
-- not now: asked again after stepping away and back
function {P}HqDoorLater()
local h = {P}HqIn and {P}Hq[{P}HqIn]
if not h then return end
{P}HqDoorEv = Event_ActorToVectorProximity('{P}HqDoorNear', 'b', 'player0', h.dx, h.dy, h.dz, h.doordist + 1, FALSE)
end
-- Using the first leader (when the way out is something else): the briefing again.
function {P}HqTalk()
if {P}HqLines then return end      -- lines are playing: no second set over them
{P}HqOffer()
end
function {P}HqOffer()
local f = {P}HqIn
if not f then return end
local h = {P}Hq[f]
local c = {P}HqContract(f)
if c then
{P}HqTrace('briefing ' .. c.id)
{P}HqOffered = c
-- (no dateline: retail shows it only in its briefing scene, which the
-- world's reload clears; in a room on the map it stayed on screen)
{P}HqSay(c.briefing or {{}}, {P}HqAsk, 'briefing ' .. c.id)
else
{P}HqTrace('no contract: idle lines')
{P}HqSay(h.idle, {P}HqTalkArm, 'idle')
end
end
-- After the briefing: the second in command takes the contract (retail's
-- starter_trigger: a ring and the accept prompt), or a yes/no box.
function {P}HqAsk()
local c = {P}HqOffered
if not c or not {P}HqIn then return end
local h = {P}Hq[{P}HqIn]
{P}HqTalkArm()
{P}HqNagStart()
if h.starter and Utility_DoesActorExist(h.starter) then
if not {P}HqStarterOn then
{P}HqStarterOn = 1
{P}HqUse(h.starter, h.acceptprompt, '{P}HqYes', 1.5)
{P}HqTrace('starter ' .. h.starter .. ' armed')
Objective_SetTargetActor('{P}obj_starter', h.starter, '', h.ttype, 'blip', TRUE, TRUE, TRUE, 0.5)
end
else
Utility_QuestionBox(Utility_GetStringById(c.title), Utility_GetStringById(c.descr), true, '{P}HqYes', '{P}HqTalkArm')
end
end
-- The boss nags while the contract waits (retail: after 4 s, then every 8 s,
-- up to the nag lines there are, 3 in retail).
function {P}HqNagStart()
{P}HqNagStop()
local h = {P}HqIn and {P}Hq[{P}HqIn]
if not h or table.getn(h.nags) == 0 then return end
{P}HqNagN = 0
{P}HqNagTimer = Event_RelativeTimer('{P}HqNag', 'b', 4.0)
end
function {P}HqNag()
{P}HqNagTimer = nil
local h = {P}HqIn and {P}Hq[{P}HqIn]
if not h or not {P}HqOffered then return end
if {P}HqLines then {P}HqNagTimer = Event_RelativeTimer('{P}HqNag', 'b', 2.0) return end   -- something is being said
{P}HqNagN = ({P}HqNagN or 0) + 1
local l = h.nags[{P}HqNagN]
if not l then return end
{P}HqSay({{ l }}, nil, 'nag ' .. {P}HqNagN)
{P}HqNagTimer = Event_RelativeTimer('{P}HqNag', 'b', l.seconds + 8.0)
end
function {P}HqNagStop()
if {P}HqNagTimer then Event_CancelEvent({P}HqNagTimer) {P}HqNagTimer = nil end
end
function {P}HqYes()
{P}HqTrace('accept')
local c = {P}HqOffered
local h = {P}HqIn and {P}Hq[{P}HqIn]
if not c or not h then return end
-- a death in the contract respawns by this HQ (retail's onUseStarter)
if h.respawn then Utility_WriteStringToScribbleMemory('PlayerStartLocationName', 'loc_hq-' .. {P}HqIn .. '-respawn') end
{P}HqTidy(h)
{P}HqIn = nil
{P}HqOnly = nil
{P}HqOffered = nil
{P}HqRelease()
foundry_Start(c)
end
function {P}HqTalkArm()
local h = {P}HqIn and {P}Hq[{P}HqIn]
if h and h.leaders[1] and h.leaders[1] ~= h.door and h.leaders[1] ~= h.starter then {P}HqUse(h.leaders[1], h.talkprompt, '{P}HqTalk') end
end
-- Inside's prompts, rings and lines taken away.
function {P}HqTidy(h)
Ui_MessageBoxClear()
{P}HqLines = nil
{P}HqNagStop()
if {P}HqDoorTimer then Event_CancelEvent({P}HqDoorTimer) {P}HqDoorTimer = nil end
if {P}HqDoorEv then Event_CancelEvent({P}HqDoorEv) {P}HqDoorEv = nil end
Objective_Remove('{P}obj_exit')
Objective_Remove('{P}obj_starter')
{P}HqStarterOn = nil
for i, a in h.leaders do {P}HqUnuse(a) end
if h.starter then {P}HqUnuse(h.starter) end
if h.chair then {P}HqUnuse(h.chair.obj) end
{P}HqUnuse(h.door)
if {P}HqDoorSpawned then
{P}HqUnuse({P}HqDoorSpawned)
if Utility_DoesActorExist({P}HqDoorSpawned) then Actor_Remove({P}HqDoorSpawned) end
{P}HqDoorSpawned = nil
end
{P}HqDoorObj = nil
end
function {P}HqLeave()
{P}HqTrace('leave')
if not {P}HqIn then return end
{P}HqTidy({P}Hq[{P}HqIn])
{P}HqOffered = nil
Cinematic_FadeOut(0.5)
Event_RelativeTimer('{P}HqOutside', 'b', 0.6)
end
function {P}HqOutside()
local f = {P}HqIn
local h = {P}Hq[f]
local b = {P}HqBack
if b and b[1] then Actor_SetPosition('player0', b[1], b[2], b[3]) end
{P}HqRelease()
-- out the way they came: the vehicle is still parked, and remembered
-- until the player drives off in it ({P}HqParked)
{P}HqIn = nil
{P}HqOnly = nil
Cinematic_FadeIn(0.5)
{P}HqArmed[h.guard] = nil
{P}HqArm()
if foundry_SetupContracts then foundry_SetupContracts() end   -- a placed giver's use again
end
-- Lines one after another (a message each, for its seconds; a sound cue too
-- if it has one), then fDone.
function {P}HqSay(lines, fDone, sMoment)
-- 0.546: the moment the lines play for, in each line's log
{P}HqMoment = sMoment or 'lines'
-- one set at a time: the set playing stops (its next line's timer with it)
if {P}HqNextTimer then Event_CancelEvent({P}HqNextTimer) {P}HqNextTimer = nil end
{P}HqLines = lines
{P}HqLine = 0
{P}HqDone = fDone
local h = {P}HqIn and {P}Hq[{P}HqIn]
-- 0.541: the HUD (the minimap, gauges, prompts) hidden while the leaders
-- speak, as retail's briefing; back for the choice after ({P}HqHudBack).
-- A nag over a waiting prompt leaves it.
if fDone and table.getn(lines) > 0 and not {P}HqHudOff then
{P}HqHud(false, 'while the leaders speak')
{P}HqTalkHud = 1
end
if h and table.getn(lines) > 0 then {P}HqCam(h.leaders[1]) end
{P}HqNext()
end
function {P}HqNext()
{P}HqNextTimer = nil
if not {P}HqLines or not {P}HqIn then return end
{P}HqLine = {P}HqLine + 1
local l = {P}HqLines[{P}HqLine]
Ui_MessageBoxClear()
{P}HqLookBack()
if not l then
{P}HqLines = nil
{P}HqCam('player0')
{P}HqHudBack('the choice')
if {P}HqDone then {P}HqDone() end
return
end
-- 0.549: a voiced line plays as retail's briefing rooms play their
-- leaders (Audio_PlayVoiceover): its subtitle is the game's (vo.<cue>, as the
-- player's subtitle setting has it), with no message box and not through
-- the radio (0.541-0.548: Radio_QueueMessage drew the radio's own text at
-- the top of the screen). A line with no recording keeps its text there.
local voiced = l.sound
local len = nil
if voiced then
local _, n = Audio_PlayVoiceoverCB(l.sound, '{P}HqVoiced')
len = n
{P}HqTrace('line ' .. l.sound .. ' voiced, subtitle only')
-- 0.563: whether the game has the subtitle's text (vo.<cue>); the box
-- itself is kept visible by Foundry_HudHide (the cinematic signal hid it)
local sub = Utility_GetStringById('vo.' .. l.sound)
local said = (sub and sub ~= '' and sub ~= 'vo.' .. l.sound) and ('subtitle vo.' .. l.sound .. ' shown') or ('no text for ' .. l.sound)
if {P}HqHudGone == 'cinematic' then said = said .. ' (but the cinematic signal hides the subtitle box: no Foundry_HudHide)' end
if Foundry_Log then Foundry_Log('hq ' .. tostring({P}HqIn) .. ' ' .. {P}HqMoment .. ': ' .. l.sound .. ' voiced, ' .. said .. ' (voiceover, '
                                .. (len and len > 0 and (tostring(len) .. ' s') or 'length unknown') .. ')') end
else
Ui_MessageBoxPrint(l.text)
if Foundry_Log then Foundry_Log('hq ' .. tostring({P}HqIn) .. ' ' .. {P}HqMoment .. ': a line text only, no recording') end
end
-- 0.459: the speaking leader: the camera on them, a clip, the others' eyes
local h = {P}Hq[{P}HqIn]
if l.actor and Utility_DoesActorExist(l.actor) then
{P}HqCam(l.actor)
if l.anims then
{P}HqAnimN = ({P}HqAnimN or 0) + 1
if {P}HqAnimN > table.getn(l.anims) then {P}HqAnimN = 1 end
Actor_PlayHumanAnimation(l.actor, l.anims[{P}HqAnimN], RS_AFLG_NOHEAD or 0)
end
{P}HqLooking = {{}}
if h and l.anims and h.poses[l.actor] then {P}HqRepose = l.actor end
for i, o in ipairs(h and h.leaders or {{}}) do
if o ~= l.actor and Utility_DoesActorExist(o) then
Actor_LookAtActor(o, l.actor)
table.insert({P}HqLooking, o)
end
end
end
local t = l.seconds
-- a voiced line holds for its cue's length (Audio_PlayVoiceoverCB gives it, as retail's banter reads it)
if voiced and not l.fixed and len and len > 0 then t = len + 0.5 end
{P}HqNextTimer = Event_RelativeTimer('{P}HqNext', 'b', t)
end
function {P}HqVoiced() end
function {P}HqHudBack(why)
if not {P}HqTalkHud then return end
{P}HqTalkHud = nil
if {P}HqHudOff then return end       -- the room's "hide_hud": hidden for the whole visit
{P}HqHud(true, why)
end
-- 0.541: the radio started the line: hold for its length (retail's banter_Fired)
function {P}HqFired(sMessage, nTime)
if not {P}HqLines or not {P}HqHeard then return end
local l = {P}HqLines[{P}HqLine]
if not l or l.sound ~= {P}HqHeard then return end
{P}HqHeard = nil
if l.fixed or not nTime or nTime <= 0 then return end
if {P}HqNextTimer then Event_CancelEvent({P}HqNextTimer) end
{P}HqNextTimer = Event_RelativeTimer('{P}HqNext', 'b', nTime + 0.5)
end
-- the leaders who watched the last speaker: back to the player
function {P}HqLookBack()
if {P}HqRepose then
local h = {P}HqIn and {P}Hq[{P}HqIn]
if h and h.poses[{P}HqRepose] then {P}HqPose({P}HqRepose, h.poses[{P}HqRepose]) end
{P}HqRepose = nil
end
if not {P}HqLooking then return end
for i, o in ipairs({P}HqLooking) do
if Utility_DoesActorExist(o) then Actor_LookAtActor(o, 'player0') end
end
{P}HqLooking = nil
end
""" + "".join(f"function {P}HqEnter_{f}() {P}HqEnter({_lua(f)}) end\n"
              f"function {P}HqBribe_{f}() {P}HqBribe({_lua(f)}) end\n" for f in inside)


# Faction relations (Faction_SetRelation(a, b, value), -100..100, as retail's
# gameflow_SetFactionRelations sets them per chapter; util_GetMinimumNonHostileMood
# is -59, and a bribe leaves -40). Words for values.
RELATION_MOODS = {"hostile": -80, "unfriendly": -40, "neutral": 0, "friendly": 60}
RELATION_FACTIONS = ("allies", "china", "mafia", "sk", "nk", "civ")


def map_relations(where, doc):
    """maps json "relations": {<faction>: {<other>: hostile | unfriendly |
    neutral | friendly | -100..100}} checked: [(faction, other, value)]."""
    rel = doc.get("relations")
    if rel is None:
        return []
    if not isinstance(rel, dict):
        raise ValueError(f"{where}: \"relations\" is {{<faction>: {{<other>: <mood>}}}}")
    out = []
    for a, row in rel.items():
        a = str(a).lower()
        if a not in RELATION_FACTIONS:
            raise ValueError(f"{where}: \"relations\": {a!r} isn't one of {', '.join(RELATION_FACTIONS)}")
        if not isinstance(row, dict):
            raise ValueError(f"{where}: \"relations\" {a}: give {{<other faction>: <mood>}}")
        for b, mood in row.items():
            b = str(b).lower()
            if b not in RELATION_FACTIONS or b == a:
                raise ValueError(f"{where}: \"relations\" {a}: {b!r} isn't another of {', '.join(RELATION_FACTIONS)}")
            if isinstance(mood, str) and mood.lower() in RELATION_MOODS:
                v = RELATION_MOODS[mood.lower()]
            elif isinstance(mood, (int, float)) and -100 <= mood <= 100:
                v = int(mood)
            else:
                raise ValueError(f"{where}: \"relations\" {a} to {b}: {', '.join(RELATION_MOODS)} or -100 to 100, "
                                 f"not {mood!r}")
            out.append((a, b, v))
    return out


MOOD_FACTIONS = ("allies", "china", "mafia", "sk")

MOODS_LUA = """-- A new map's own faction moods (maps json "own_moods"): its factions are
-- the game's four mood slots under other names, so while free roam or a
-- contract is on the map the slots hold the map's moods, and the game's are
-- kept aside (foundry_mood_keep_<f>). Which map's moods the slots hold is in
-- foundry_mood_on, saved with them: a save made there and loaded anywhere
-- puts each map's back where it belongs (as the Deck's foundry_deck_on).
-- 0.454: a level load sets the moods to the level's own (0x96030), and
-- Utility_LoadPlayerData (global's free roam, every contract's
-- mission_GenericInit) puts back the game's copy, FactionRelation<f>_1
-- (Utility_SavePlayerData and saves write it): a swap writes that copy too,
-- or the next load put the other map's moods back in the slots.
tFoundryMoodFactions = { 'allies', 'china', 'mafia', 'sk' }
tFoundryMoodIndex = { allies = 6, china = 5, mafia = 4, sk = 3 }
function foundry_MoodsCopy()
for i, f in tFoundryMoodFactions do
Utility_WriteNumberToScribbleMemory('FactionRelation' .. tFoundryMoodIndex[f] .. '_1', Faction_GetRelation(f, 'prokat') / 100)
end
end
function foundry_MoodsNow()
local t = ''
for i, f in tFoundryMoodFactions do t = t .. ' ' .. f .. ' ' .. tostring(Faction_GetRelation(f, 'prokat')) end
return t
end
function foundry_MoodsTrace(s)
if Foundry_Log then Foundry_Log('moods: ' .. s .. ';' .. foundry_MoodsNow()) end
end
function foundry_MoodsEnter(m, tStart)
local on = Utility_ReadStringFromScribbleMemory('foundry_mood_on')
foundry_MoodsTrace('entering ' .. m .. ' (in the slots: ' .. tostring(on or 'the game') .. ')')
if on == m then return end
if on then foundry_MoodsLeave() end
for i, f in tFoundryMoodFactions do
Utility_WriteNumberToScribbleMemory('foundry_mood_keep_' .. f, Faction_GetRelation(f, 'prokat'))
local v = Utility_ReadNumberFromScribbleMemory('foundry_mood_' .. m .. '_' .. f)
if not v and tStart then v = tStart[f] end
if v then Faction_SetRelation(f, 'prokat', v) end
end
Utility_WriteStringToScribbleMemory('foundry_mood_on', m)
foundry_MoodsCopy()
foundry_MoodsTrace(m .. "'s in")
end
function foundry_MoodsLeave()
local m = Utility_ReadStringFromScribbleMemory('foundry_mood_on')
foundry_MoodsTrace('leaving ' .. tostring(m or 'none'))
if not m then return end
for i, f in tFoundryMoodFactions do
Utility_WriteNumberToScribbleMemory('foundry_mood_' .. m .. '_' .. f, Faction_GetRelation(f, 'prokat'))
local k = Utility_ReadNumberFromScribbleMemory('foundry_mood_keep_' .. f)
if k then Faction_SetRelation(f, 'prokat', k) end
Utility_EraseValueFromScribbleMemory('foundry_mood_keep_' .. f)
end
Utility_EraseValueFromScribbleMemory('foundry_mood_on')
foundry_MoodsCopy()
foundry_MoodsTrace("the game's back")
end
"""


def own_moods(where, doc):
    """maps json "own_moods": true (the map's moods start as the game's on the
    first visit) or {<faction>: hostile | unfriendly | neutral | friendly |
    -100..100} (where each starts). None when the map shares the game's."""
    v = doc.get("own_moods")
    if v is None or v is False:
        return None
    if v is True:
        return {}
    if not isinstance(v, dict):
        raise ValueError(f"{where}: \"own_moods\" is true or {{<faction>: <mood>}}")
    out = {}
    for f, mood in v.items():
        f = str(f).lower()
        if f not in MOOD_FACTIONS:
            raise ValueError(f"{where}: \"own_moods\": {f!r} isn't one of {', '.join(MOOD_FACTIONS)}")
        if isinstance(mood, str) and mood.lower() in RELATION_MOODS:
            out[f] = RELATION_MOODS[mood.lower()]
        elif isinstance(mood, (int, float)) and not isinstance(mood, bool) and -100 <= mood <= 100:
            out[f] = int(mood)
        else:
            raise ValueError(f"{where}: \"own_moods\" {f}: {', '.join(RELATION_MOODS)} or -100 to 100, not {mood!r}")
    return out


def relations_lua(prefix, pairs):
    """{prefix}Relations(): a new map's faction relations set (each pair's
    value before them kept once, foundry_rel_keep_<a>_<b>, for the game's maps
    to put back: relations_restore_lines)."""
    out = [f"function {prefix}Relations()"]
    for a, b, v in pairs:
        key = _lua(f"foundry_rel_keep_{a}_{b}")
        out += [f"if not Utility_ReadNumberFromScribbleMemory({key}) then "
                f"Utility_WriteNumberToScribbleMemory({key}, Faction_GetRelation({_lua(a)}, {_lua(b)})) end",
                f"Faction_SetRelation({_lua(a)}, {_lua(b)}, {v})"]
    out.append("end")
    return "\n".join(out) + "\n"


def relations_restore_lines(pairs):
    """Free roam on a game map: relations a new map set put back as they were."""
    out = []
    for a, b in sorted({(a, b) for a, b, _ in pairs}):
        key = _lua(f"foundry_rel_keep_{a}_{b}")
        out += [f"if Utility_ReadNumberFromScribbleMemory({key}) then",
                f"Faction_SetRelation({_lua(a)}, {_lua(b)}, Utility_ReadNumberFromScribbleMemory({key}))",
                f"Utility_EraseValueFromScribbleMemory({key})",
                "end"]
    return out


def layers_script(layers, pilots=(), arrive=False, welcome=(), deck=False, relations=(), moods=False):
    """Lua for foundry_layers: load each mod layer marked "load": "map" when
    free roam starts on its map. A layer is loaded again only if it's gone:
    when one of its named objects no longer exists (a mission reset the
    map), or, for layers without named objects, once per script state.
    pilots: travel pilots on the free-roam maps (travel_lua), armed after
    the layers load; and a player back from another map is put where its
    pilot said (foundry_Arrive). welcome: mods' welcome mails
    (welcome_mail), posted once per save (foundry_Welcome). deck: a mod has
    its own Deck of 52 on a new map: here the game's cards are put back in
    the PDA (foundry_deck's foundry_DeckLeave)."""
    out = ["-- Generated by Mercenaries Foundry: mod layers that load with their map in free roam.",
           "tFoundryLayers = {"]
    for l in layers:
        out.append("{ map = %s, layer = %s, check = %s }," % (
            _lua(l["map"]), _lua(l["layer"]), _lua(l["check"]) if l.get("check") else "nil"))
    out += ["}",
            "if not g_foundry_layers then g_foundry_layers = {} end",
            # A save made during a contract played on a new map: the game
            # resumes the level SkipTo_Map names, the contract's arc map (sw),
            # so the player woke there. Back to the new map, the contract
            # started again from its beginning (as retail restarts a mission
            # a save was made in).
            "function foundry_ResumeNewMap()",
            "local m = Utility_ReadStringFromScribbleMemory('foundry_play_map')",
            "if not m then return false end",
            "local f = Utility_ReadStringFromScribbleMemory('current_faction')",
            "local n = f and Utility_ReadNumberFromScribbleMemory('current_' .. f .. '_mission')",
            "if not n or not Utility_ReadNumberFromScribbleMemory('mission_accepted') then",
            "Utility_EraseValueFromScribbleMemory('foundry_play_map')",
            "Utility_EraseValueFromScribbleMemory('foundry_play_arc')",
            "return false",
            "end",
            "Utility_WriteStringToScribbleMemory('SkipTo_Faction', f)",
            "Utility_WriteNumberToScribbleMemory('SkipTo_MissionNumber', n)",
            "Utility_EraseValueFromScribbleMemory('skipto_via_cheating')",
            "Utility_WriteStringToScribbleMemory('foundry_map_start', 'resumed a saved contract on ' .. m)",
            "foundry_ResumeAfter(m)",
            "return true",
            "end",
            # A save made in free roam on a new map: the game resumes its own
            # map's level (SW), so the player woke there with the new map's
            # state. Back to the new map (foundry_free_map, which its free roam
            # writes and the travel pilots set or clear).
            "function foundry_ResumeFreeMap()",
            "local m = Utility_ReadStringFromScribbleMemory('foundry_free_map')",
            "-- this script runs on the game's maps only (a new map's own script sets",
            "-- sFoundryOnMap first); SkipTo_Map can still name the new map after a",
            "-- load lands here (0.283 compared them, and didn't go back)",
            "if not m or sFoundryOnMap then return false end",
            "local here = Utility_ReadStringFromScribbleMemory('SkipTo_Map') or '?'",
            "Utility_WriteStringToScribbleMemory('foundry_map_start', 'a save from free roam on ' .. m .. ' woke on a game map (SkipTo_Map ' .. here .. '): back to ' .. m)",
            "foundry_ResumeAfter(m)",
            "return true",
            "end",
            # Not at once: SW's level is still loading its files when this
            # runs, and a level load begun then waited for good on its loading
            # picture (a new map's save, 0.296). Black, then the new map 3 s later,
            # as a pilot's trip leaves from a settled world.
            "function foundry_ResumeAfter(m)",
            "sFoundryResumeMap = m",
            "Utility_WriteNumberToScribbleMemory('foundry_resume_black', 1)",
            "Cinematic_FadeOut(0)",
            "Event_RelativeTimer('foundry_ResumeGo', 'b', 3.0)",
            "end",
            "function foundry_ResumeGo()",
            "if not sFoundryResumeMap then return end"]
    if deck:
        out += _DECK_BEFORE_LOAD("sFoundryResumeMap")
    out += ["Utility_ResetToBaseLayerOnly(sFoundryResumeMap)",
            "end",
            # On a game map, a new map's moods, cards and relations go back
            # to the game's first, a save going back to its new map too: they
            # came after the resume's return, so a new map save's wake on SW
            # left them in (0.301); that map's ScriptInit swaps its own in.
            "function foundry_LeaveNewMaps()"]
    if moods:
        out += ["foundry_MoodsLeave()   -- the game's faction moods back (a new map's \"own_moods\")"]
    if deck:
        # first, so nothing failing after it leaves a new map's meter in the
        # game's keys on SW (a save from a new map showed its clubs meter there)
        out += ["Utility_LoadUtilityScript('foundry_deck')", "foundry_DeckLeave()   -- the game's cards back in the PDA"]
    if relations:
        out += ["-- faction relations a new map set (its \"relations\"), as they were"] + relations_restore_lines(relations)
    out += ["end",
            "function foundry_LoadMapLayers()",
            "foundry_LeaveNewMaps()",
            "if foundry_ResumeNewMap() then return end",
            "if foundry_ResumeFreeMap() then return end",
            "local map = Utility_ReadStringFromScribbleMemory('SkipTo_Map')",
            "for i, l in tFoundryLayers do",
            "if l.map == map then",
            "local loaded = g_foundry_layers[l.layer]",
            "if l.check then loaded = Utility_DoesActorExist(l.check) end",
            "if not loaded then",
            "Utility_ReadLevelFile(l.layer)",
            "g_foundry_layers[l.layer] = 1",
            "end",
            "end",
            "end"]
    if arrive or pilots:
        out += ["foundry_Arrive()"]
    if pilots:
        out += ["foundry_TravelArm()"]
    if welcome:
        out += ["foundry_Welcome()"]
    out += ["end"]
    text = "\n".join(out) + "\n"
    if moods:
        text += MOODS_LUA
    if arrive or pilots:
        text += ARRIVE_LUA
    if pilots:
        text += travel_lua("foundry_Travel", list(pilots), deck=deck)
    if welcome:
        text += welcome_lua(list(welcome))
    return text


def tunnels(where, map_name, doc):
    """A new map's tunnels (maps json "tunnels": [{name, ends: [two {position,
    heading?, prompt?, question?, arrive?, blip?, template?}], after?, marker?,
    title?}]): two-way travel on the same map, on foot. Each end is an object
    (retail's invisible usable cube unless "template" names another, a
    smuggler, say) the player uses; a yes fades out, puts them at the other
    end ("arrive", else 2 m out of its mouth along its heading) facing its
    heading, and fades in. Until the contract "after" is done (its id) neither
    end is offered or marked. "marker" (default true): the travel pilots'
    marker (GPS, PDA map and world) at both ends once open; an end's "blip"
    is the icon, GoS or GoN (retail's pilots': south, north; default GoS for
    the first end, GoN for the second). Returns rows for tunnels_lua."""
    out = []
    for k, t in enumerate(doc.get("tunnels") or [], 1):
        w = f"{where}: tunnels {k}"
        name = str(t.get("name") or f"tunnel{k}").lower()
        if not re.fullmatch(r"[a-z0-9_]+", name):
            raise ValueError(f"{w}: \"name\" is letters, digits and _, not {name!r}")
        ends = t.get("ends") or []
        if len(ends) != 2:
            raise ValueError(f"{w}: \"ends\" is two ends, not {len(ends)}")
        title = str(t.get("title") or "Tunnel")
        rows = []
        for e_i, e in enumerate(ends):
            pos = [float(v) for v in e.get("position") or []]
            if len(pos) != 3:
                raise ValueError(f"{w}: end {e_i + 1}: \"position\" is [x, y, z]")
            h = float(e.get("heading") or 0)
            if e.get("arrive"):
                arrive = [float(v) for v in e["arrive"]]
                if len(arrive) != 3:
                    raise ValueError(f"{w}: end {e_i + 1}: \"arrive\" is [x, y, z]")
            else:
                r = math.radians(h)
                arrive = [pos[0] + 2.0 * math.sin(r), pos[1] + 0.3, pos[2] + 2.0 * math.cos(r)]
            blip = str(e.get("blip") or ("GoS" if e_i == 0 else "GoN"))
            if blip not in ("GoS", "GoN"):
                raise ValueError(f"{w}: end {e_i + 1}: \"blip\" is GoS or GoN, not {blip!r}")
            rows.append({"actor": f"foundry_tunnel_{map_name.lower()}_{name}_{e_i + 1}", "position": pos,
                         "heading": h, "arrive": [round(v, 2) for v in arrive],
                         "prompt": str(e.get("prompt") or "Go through the tunnel"),
                         "question": str(e.get("question") or "Go through the tunnel?"),
                         "blip": blip, "template": e.get("template")})
        out.append({"name": name, "title": title, "after": t.get("after"),
                    "marker": t.get("marker", True) is not False, "ends": rows})
    return out


def tunnels_lua(prefix, rows):
    """Lua for a map's tunnels (tunnels()): {prefix}Arm() offers and marks
    the open ends (each load and each return to free roam: a contract done
    since opens its tunnel), retrying while an end's layer hasn't brought it."""
    P = prefix
    lines = [f"{P}List = {{"]
    for t in rows:
        a, b = t["ends"]
        for me, other in ((a, b), (b, a)):
            x, y, z = other["arrive"]
            lines.append("{ actor = %s, prompt = %s, title = %s, question = %s, after = %s, marker = %s, blip = %s, "
                         "tx = %.2f, ty = %.2f, tz = %.2f, th = %.1f }," % (
                             _lua_str(me["actor"]), _lua_str(me["prompt"]), _lua_str(t["title"]),
                             _lua_str(me["question"]), _lua_str(t["after"]) if t["after"] else "nil",
                             "TRUE" if t["marker"] else "FALSE", _lua_str(me["blip"]), x, y, z,
                             player_yaw(other["heading"])))
    lines.append("}")
    n = len(rows) * 2
    body = f"""if not {P}Armed then {P}Armed = {{}} end
{P}Waits = 0
function {P}Open(t)
return not t.after or Utility_ReadNumberFromScribbleMemory('foundry_done_' .. t.after)
end
function {P}Arm()
local waiting = false
for i, t in {P}List do
if {P}Open(t) then
if Utility_DoesActorExist(t.actor) then
local iActor = Utility_GetActorAsInt(t.actor)
if {P}Armed[t.actor] ~= iActor then
{P}Armed[t.actor] = iActor
Actor_EnableScriptedUse(t.actor, TRUE, t.prompt)
Event_ActorUsed('{P}Ask' .. i, 'b', t.actor)
end
if t.marker then
-- the travel pilots' marker (global's ObjectifyTeleportPilot)
Objective_SetShortDescription(t.actor, t.prompt)
Objective_SetType(t.actor, 'OBJECTIVE_TYPE_SECONDARY')
Objective_SetTargetActor(t.actor, t.actor, '', 'TARGET_TYPE_OBJECTIVE_SECONDARY', t.blip, TRUE, TRUE, TRUE, nil, TRUE, TRUE)
end
else
waiting = true   -- its layer hasn't brought it yet
end
end
end
if waiting and {P}Waits < 15 then
{P}Waits = {P}Waits + 1
Event_RelativeTimer('{P}Arm', 'b', 1.0)
else
{P}Waits = 0
end
end
function {P}Again()
{P}Arm()
end
function {P}Ask(i)
local t = {P}List[i]
{P}Armed[t.actor] = nil   -- used: offered again after
-- 0.391: Utility_GetActorsVehicle gives the player's last vehicle after
-- they get out, so in it only if it's within 3 m (as testrange's check)
local v = Utility_GetActorsVehicle('player0')
local inside = nil
if v then
local px, py, pz = Actor_GetPosition('player0')
local vx, vy, vz = Actor_GetPosition(v)
if px and vx and (px - vx) * (px - vx) + (pz - vz) * (pz - vz) < 9 then inside = 1 end
end
if inside then
Ui_PrintHudMessage('On foot only')
Event_RelativeTimer('{P}Again', 'b', 1.0)
return
end
{P}Going = i
Utility_QuestionBox(t.title, t.question, true, '{P}Go', '{P}Again')
end
function {P}Go()
Cinematic_FadeOut(0.5)
Event_RelativeTimer('{P}Through', 'b', 0.6)
end
function {P}Through()
local t = {P}List[{P}Going]
if t then
Actor_SetPosition('player0', t.tx, t.ty, t.tz)
Actor_SetYaw('player0', t.th)
end
Event_RelativeTimer('{P}Out', 'b', 0.5)
end
function {P}Out()
Cinematic_FadeIn(0.5)
{P}Arm()
end
"""
    for i in range(1, n + 1):
        body += f"function {P}Ask{i}()\n{P}Ask({i})\nend\n"
    return "\n".join(lines) + "\n" + body


def travel_lua(prefix, pilots, by_map=True, deck=False):
    """Lua for travel pilots: characters you use to go to another map (as
    retail's quadrant pilot: a question, then Utility_SavePlayerData and
    Utility_ResetToBaseLayerOnly). pilots: [{map, actor, to, prompt, title,
    question, arrive?}]; arrive [x, y, z] is where the player is put on a
    free-roam map (foundry_Arrive, run when free roam starts there).
    by_map: arm only the pilots on the map free roam says it is (SkipTo_Map);
    a new map's own script arms all of its own. {prefix}Arm() arms them,
    retrying while a pilot's layer hasn't brought it yet."""
    P = prefix
    rows = []
    for t in pilots:
        arrive = t.get("arrive")
        rows.append("{ map = %s, actor = %s, to = %s, prompt = %s, title = %s, question = %s%s }," % (
            _lua(t["map"]), _lua(t["actor"]), _lua(t["to"]), _lua(t["prompt"]), _lua(t["title"]),
            _lua(t["question"]),
            ", ax = %.2f, ay = %.2f, az = %.2f, ah = %.1f" % (*(float(v) for v in arrive),
                                                              player_yaw(t.get("arrive_heading")))
            if arrive else ""))
    out = [f"{P}List = {{"] + rows + ["}",
           f"if not {P}Armed then {P}Armed = {{}} end",
           f"{P}Waits = 0",
           f"function {P}Arm()",
           "local map = Utility_ReadStringFromScribbleMemory('SkipTo_Map')" if by_map else "local map = nil",
           "local waiting = false",
           f"for i, t in {P}List do",
           "if not map or t.map == map then",
           "if Utility_DoesActorExist(t.actor) then",
           "local iActor = Utility_GetActorAsInt(t.actor)",
           f"if {P}Armed[t.actor] ~= iActor then",
           f"{P}Armed[t.actor] = iActor",
           "Actor_EnableScriptedUse(t.actor, TRUE, t.prompt)",
           f"Event_ActorUsed('{P}Ask' .. i, 'b', t.actor)",
           "end",
           "else",
           "waiting = true   -- its layer hasn't brought it yet",
           "end",
           "end",
           "end",
           f"if waiting and {P}Waits < 15 then",
           f"{P}Waits = {P}Waits + 1",
           f"Event_RelativeTimer('{P}Arm', 'b', 1.0)",
           "else",
           f"{P}Waits = 0",
           "end",
           "end"]
    for i in range(1, len(pilots) + 1):
        out += [f"function {P}Ask{i}()",
                f"local t = {P}List[{i}]",
                f"{P}Armed[t.actor] = nil   -- used: re-armed if the player says no",
                f"Utility_QuestionBox(t.title, t.question, true, '{P}Go{i}', '{P}Arm')",
                "end",
                f"function {P}Go{i}()",
                f"local t = {P}List[{i}]",
                "-- the new map free roam is on (a save made there comes back to it: foundry_LoadMapLayers)",
                "if t.to == 'sw' or t.to == 'nw' then Utility_EraseValueFromScribbleMemory('foundry_free_map') "
                "else Utility_WriteStringToScribbleMemory('foundry_free_map', t.to) end",
                "Utility_SavePlayerData()",
                "if t.ax then",
                "Utility_WriteNumberToScribbleMemory('foundry_arrive_x', t.ax)",
                "Utility_WriteNumberToScribbleMemory('foundry_arrive_y', t.ay)",
                "Utility_WriteNumberToScribbleMemory('foundry_arrive_z', t.az)",
                "Utility_WriteNumberToScribbleMemory('foundry_arrive_h', t.ah)",
                "end",
                "-- travel is free roam: no contract to start where it lands",
                "Utility_EraseValueFromScribbleMemory('SkipTo_Faction')",
                "Utility_EraseValueFromScribbleMemory('SkipTo_MissionNumber')",
                "if t.to == 'sw' or t.to == 'nw' then Utility_WriteStringToScribbleMemory('SkipTo_Map', t.to) end"]
        if deck:
            out += _DECK_BEFORE_LOAD("t.to")
        out += ["Utility_ResetToBaseLayerOnly(t.to)",
                "end"]
    return "\n".join(out) + "\n"


def _DECK_BEFORE_LOAD(to):
    """Lua: the PDA's cards for the map `to` (a Lua expression) put in before
    its level loads: Level_Load builds the PDA's cards and meters from the
    script values (0xCE460), so a swap made when the new map's script runs
    came too late, and the PDA showed the other map's (0.308: back on SW the
    two of clubs was x'd out and its intel given again)."""
    return ["Utility_LoadUtilityScript('foundry_deck')",
            f"if {to} == 'sw' or {to} == 'nw' then foundry_DeckLeave() else foundry_DeckEnter({to}) end"]


def medevac_lua(map_name, acts):
    """0.481: a new map's medevac point by act (maps json "medevac" as a
    list): each second, while PlayerStartLocationName is the map's medevac
    point (loc_playerstart, which retail's scripts write after a contract, or
    one of its loc_medevac-<n>), it becomes the first whose "after" is done
    and "until" isn't (foundry_done_<id>), else loc_playerstart. A contract's
    HQ respawn point is left alone."""
    P = f"foundry_{map_name}_"
    rows = "".join("{ loc = %s, after = %s, till = %s },\n" % (_lua(n), _lua(a) if a else "nil", _lua(u) if u else "nil")
                   for n, _, a, u in acts)
    return f"""-- {map_name}'s medevac point by act (Mercenaries Foundry)
{P}tMedevac = {{
{rows}}}
function {P}MedevacPick()
for i, m in ipairs({P}tMedevac) do
if (not m.after or Utility_ReadNumberFromScribbleMemory('foundry_done_' .. m.after))
and not (m.till and Utility_ReadNumberFromScribbleMemory('foundry_done_' .. m.till)) then return m.loc end
end
return 'loc_playerstart'
end
function {P}Medevac()
local cur = Utility_ReadStringFromScribbleMemory('PlayerStartLocationName')
local ours = not cur or cur == 'loc_playerstart'
for i, m in ipairs({P}tMedevac) do if cur == m.loc then ours = true end end
local pick = {P}MedevacPick()
if ours and cur ~= pick then
Utility_WriteStringToScribbleMemory('PlayerStartLocationName', pick)
if Foundry_Log then Foundry_Log('map {map_name}: medevac point ' .. pick) end
end
if not {P}bMedevacTimer then
{P}bMedevacTimer = true
Event_RelativeTimer({_lua(P + 'MedevacTick')}, 'b', 1.0)
end
end
function {P}MedevacTick()
{P}bMedevacTimer = false
{P}Medevac()
end
"""


def map_mission_lua(map_name, free_roam=(), back=None):
    """Lua for a mod's new map's master script: free roam there with the mod's
    contracts (foundry_contracts: its placed givers), and a mission played
    there, started as global's InitializeMap and LoadMission start one
    (SkipTo_* from the contract; the arc map stays SkipTo_Map). When the
    mission's script closes (done, or failed and not retried), the game calls
    back foundry_<map>_FreeRoam, as global's LoadNoMissionState. free_roam:
    more calls FreeRoam makes (the HQ flags and interiors). back: (map,
    {faction: (x, y, z, yaw)}, default) for a mission map ("like", 0.395):
    its FreeRoam settles the contract and goes back to that map, where
    foundry_<map>_BackIn puts the player. Returns (start lines for
    ScriptInit, functions)."""
    P = f"foundry_{map_name}_"
    # Free roam here: a contract SkipTo_* left behind (a failed contract's
    # Retry pair, the contract not restarted) is cleared, or the next map
    # loaded (SW, by the pilot back) started that contract there instead of
    # free roam, and the player landed off SW's map at the contract's start
    start = [f"sFoundryOnMap = {_lua(map_name)}",
             # a save sent back here went black on SW (foundry_ResumeAfter);
             # a level load doesn't lift it (0.298: a new map stayed black)
             "if Utility_ReadNumberFromScribbleMemory('foundry_resume_black') then",
             "Utility_EraseValueFromScribbleMemory('foundry_resume_black')",
             f"Event_RelativeTimer({_lua(P + 'ResumeLit')}, 'b', 1.0)",
             "end",
             f"if not {P}Mission() then",
             "Utility_EraseValueFromScribbleMemory('SkipTo_Faction')",
             "Utility_EraseValueFromScribbleMemory('SkipTo_MissionNumber')",
             f"{P}FreeRoam()",
             "end"]
    funcs = f"""-- Missions played on {map_name} (Mercenaries Foundry)
function {P}ResumeLit()
Cinematic_FadeIn(0.5)
end
-- 0.392: what the contract start got to, in scribble memory (foundry_MapStart())
-- and the plugin log
function {P}Said(s)
Utility_WriteStringToScribbleMemory('foundry_map_start', s)
if Foundry_Log then Foundry_Log('map {map_name}: ' .. s) end
end
function {P}Mission()
local pm = Utility_ReadStringFromScribbleMemory('foundry_play_map')
if not pm and Utility_ReadStringFromScribbleMemory('foundry_retry_map') == {_lua(map_name)}
and Utility_ReadStringFromScribbleMemory('SkipTo_Faction') and Utility_ReadNumberFromScribbleMemory('SkipTo_MissionNumber') then
-- a retry: mission.lua's Retry(true) writes SkipTo_* from the contract and
-- loads this level again, but the failed contract's close (FreeRoam, below)
-- had cleared foundry_play_map, and the retry put the player in free roam
pm = {_lua(map_name)}
Utility_WriteStringToScribbleMemory('foundry_play_map', pm)
Utility_WriteStringToScribbleMemory('foundry_play_arc', Utility_ReadStringFromScribbleMemory('foundry_retry_arc'))
{P}Said('retrying the contract on ' .. pm)
end
if pm ~= {_lua(map_name)} then return false end
local f = Utility_ReadStringFromScribbleMemory('SkipTo_Faction')
local n = Utility_ReadNumberFromScribbleMemory('SkipTo_MissionNumber')
if not f or not n then return false end
-- where the start got to, for Foundry Console (foundry_MapStart())
{P}Said('began ' .. f .. ' ' .. n)
Utility_LoadUtilityScript('util_debug')
Utility_LoadUtilityScript('util_misc')
Utility_LoadUtilityScript('gameflow')
gameflow_GenericInit()
-- The arc's map: loading this map sets SkipTo_Map to it (tried in game:
-- a new map), so the contract keeps its arc's in a key of its own, and
-- SkipTo_Map is the arc's again while the mission runs (mission.lua reads
-- it for the mission's id, its layer and its mission.ini data).
local q = Utility_ReadStringFromScribbleMemory('foundry_play_arc')
local tArcs = util_GetMissionArcTable()
if not q or not tArcs[f] or not tArcs[f][q] then
{P}Said('no ' .. f .. ' arc for ' .. (q or 'no map'))
Ui_PrintHudMessage('Mercenaries Foundry: no ' .. f .. ' arc for that contract, so it does not start')
Utility_EraseValueFromScribbleMemory('SkipTo_Faction')
Utility_EraseValueFromScribbleMemory('SkipTo_MissionNumber')
return false
end
Utility_WriteStringToScribbleMemory('SkipTo_Map', q)
Utility_EraseValueFromScribbleMemory('SkipTo_Faction')
Utility_EraseValueFromScribbleMemory('SkipTo_MissionNumber')
if not Utility_ReadNumberFromScribbleMemory('mission_accepted') then
if Utility_ReadStringFromScribbleMemory('skipto_via_cheating') then
Utility_EraseValueFromScribbleMemory('skipto_via_cheating')
n = util_MissionAssetNumToMissionSeqNum(q, f, n)
end
Utility_WriteStringToScribbleMemory('current_faction', f)
Utility_WriteNumberToScribbleMemory('current_' .. f .. '_mission', n)
Utility_WriteNumberToScribbleMemory('mission_accepted', 1)
end
local a = n and util_MissionSeqNumToMissionAssetNum(q, f, n)
if not a then
-- not in the arc util_misc has: nothing to run, so free roam
{P}Said('not in the ' .. f .. ' ' .. q .. ' arc')
Ui_PrintHudMessage('Mercenaries Foundry: that contract is not in the ' .. f .. ' ' .. q .. ' arc')
Utility_EraseValueFromScribbleMemory('mission_accepted')
return false
end
util_DefaultSupport()
-- 0.392: the contracts script into this (the master script's) Lua state
-- now, while the level's scripts are all there: loaded only when the
-- mission closed (FreeRoam), it once defined nothing (a playtest:
-- foundry_ReturnFromContract a nil value after sw_china25, twice)
Utility_LoadUtilityScript('foundry_contracts')
if not foundry_ReturnFromContract then {P}Said('foundry_contracts did not load before the contract') end
Utility_WriteStringToScribbleMemory('full_mission_id', q .. '_' .. f .. n)
{P}Said('running ' .. q .. '_' .. f .. a)
{P}bRoamAgain = nil
local ok = Utility_RunLuaScript({_lua(P + 'FreeRoam')}, q .. '_' .. f .. a)
-- (only noted: what it gives back when it works isn't known yet)
{P}Said('ran ' .. q .. '_' .. f .. a .. ': ' .. tostring(ok))
return true
end
function foundry_MapStart()
return Utility_ReadStringFromScribbleMemory('foundry_map_start') or 'no contract start on a new map yet'
end
-- 0.612: free roam starting is what brings the contracts and HQ flags back. An
-- error on the way (a script out of memory, the contract's own still loaded)
-- left a map with none of them: looked at 3 s later, and started once more.
function {P}FreeRoam()
{P}bRoam = nil
if not {P}bRoamAgain then Event_RelativeTimer('{P}FreeRoamCheck', 'b', 3.0) end
collectgarbage()
{P}FreeRoamNow()
{P}bRoam = true
end
function {P}FreeRoamCheck()
if {P}bRoam or {P}bRoamAgain then return end
{P}bRoamAgain = true
{P}Said('free roam did not finish starting: once more')
{P}FreeRoam()
{P}Said('free roam started at the second try')
{P}bRoamAgain = nil
end
{_back_lua(P, back) if back else ""}function {P}FreeRoamNow()
{f"if {P}Back() then return end" + chr(10) if back else ""}if Utility_ReadStringFromScribbleMemory('foundry_play_arc') then
-- back from a mission played here: this map's free roam again
Utility_WriteStringToScribbleMemory('SkipTo_Map', {_lua(map_name)})
end
Utility_EraseValueFromScribbleMemory('foundry_play_map')
Utility_EraseValueFromScribbleMemory('foundry_play_arc')
-- free roam is here: a save made now comes back here (the game resumes only
-- its own maps' levels; foundry_LoadMapLayers on SW or NW sends it back)
Utility_WriteStringToScribbleMemory('foundry_free_map', {_lua(map_name)})
Utility_LoadUtilityScript('foundry_contracts')
-- 0.392: noted, not an error that stops free roam, if it still isn't there
if foundry_ReturnFromContract then foundry_ReturnFromContract() else {P}Said('free roam: foundry_contracts not loaded, the contract not settled') end
if foundry_SetupContracts then foundry_SetupContracts() end
{"".join(l + chr(10) for l in free_roam)}end
"""
    return start, funcs


def _back_lua(P, back):
    """A mission map's way back (0.395): the contract settled, then the other
    map, at the contract's faction's HQ respawn there (or the default)."""
    to, by, default = back

    def row(v):
        return "{ %.2f, %.2f, %.2f, %.1f }" % v
    table = ", ".join(f"{f} = {row(v)}" for f, v in sorted(by.items()))
    return f"""-- A mission map (maps json "like"): no free roam here. A contract played
-- here closing (done, failed, abandoned) settles, then the player goes back
-- to {to} (its HQ respawn for the contract's faction), as retail's aces put
-- you back on the main map. A retry restarts it here (Mission(), above).
{P}tBack = {{ {table} }}
{P}tBackDefault = {row(default) if default else "nil"}
function {P}Back()
local f = Utility_ReadStringFromScribbleMemory('foundry_active_faction')
Utility_EraseValueFromScribbleMemory('foundry_play_map')
Utility_EraseValueFromScribbleMemory('foundry_play_arc')
Utility_LoadUtilityScript('foundry_contracts')
if foundry_ReturnFromContract then foundry_ReturnFromContract() else {P}Said('back: foundry_contracts not loaded, the contract not settled') end
local at = (f and {P}tBack[f]) or {P}tBackDefault
if at then
Utility_WriteNumberToScribbleMemory('foundry_back_x', at[1])
Utility_WriteNumberToScribbleMemory('foundry_back_y', at[2])
Utility_WriteNumberToScribbleMemory('foundry_back_z', at[3])
Utility_WriteNumberToScribbleMemory('foundry_back_h', at[4])
end
Utility_WriteStringToScribbleMemory('foundry_free_map', {_lua(to)})
{P}Said('contract closed: back to ' .. {_lua(to)} .. ' (' .. tostring(f) .. ')')
Cinematic_FadeOut(0.5)
Event_RelativeTimer({_lua(P + 'BackGo')}, 'b', 0.6)
return true
end
function {P}BackGo()
Utility_ResetToBaseLayerOnly({_lua(to)})
end
"""


def back_in_lua(P):
    """The map a mission map goes back to (0.395): the player where it said,
    after free roam's own placing (made again at 2 s), black until then."""
    return f"""-- Back from a contract on a mission map of this one: where it said.
function {P}BackIn()
local x = Utility_ReadNumberFromScribbleMemory('foundry_back_x')
if not x then return end
{P}tBackAt = {{ x, Utility_ReadNumberFromScribbleMemory('foundry_back_y'),
Utility_ReadNumberFromScribbleMemory('foundry_back_z'), Utility_ReadNumberFromScribbleMemory('foundry_back_h') }}
Utility_EraseValueFromScribbleMemory('foundry_back_x')
Utility_EraseValueFromScribbleMemory('foundry_back_y')
Utility_EraseValueFromScribbleMemory('foundry_back_z')
Utility_EraseValueFromScribbleMemory('foundry_back_h')
Actor_SetPosition('player0', {P}tBackAt[1], {P}tBackAt[2], {P}tBackAt[3])
if {P}tBackAt[4] then Actor_SetYaw('player0', {P}tBackAt[4]) end
Cinematic_FadeOut(0)
Event_RelativeTimer('{P}BackInNow', 'b', 0.5)
Event_RelativeTimer('{P}BackInLast', 'b', 2.0)
end
function {P}BackInNow()
if {P}tBackAt then
Actor_SetPosition('player0', {P}tBackAt[1], {P}tBackAt[2], {P}tBackAt[3])
if {P}tBackAt[4] then Actor_SetYaw('player0', {P}tBackAt[4]) end
end
end
function {P}BackInLast()
{P}BackInNow()
{P}tBackAt = nil
Cinematic_FadeIn(0.5)
end
"""


ARRIVE_LUA = """-- Back from another map: put the player where the pilot that brought them
-- said. Free roam puts the player at the HQ they last worked for
-- (Mission_PlayerRespawn) after this runs, so the move waits a moment, and
-- is made twice in case the first is overridden too.
function foundry_Arrive()
local x = Utility_ReadNumberFromScribbleMemory('foundry_arrive_x')
if x then
tFoundryArrive = { x, Utility_ReadNumberFromScribbleMemory('foundry_arrive_y'),
Utility_ReadNumberFromScribbleMemory('foundry_arrive_z'),
Utility_ReadNumberFromScribbleMemory('foundry_arrive_h') }
Utility_EraseValueFromScribbleMemory('foundry_arrive_x')
Utility_EraseValueFromScribbleMemory('foundry_arrive_y')
Utility_EraseValueFromScribbleMemory('foundry_arrive_z')
Utility_EraseValueFromScribbleMemory('foundry_arrive_h')
Cinematic_FadeOut(0)     -- black until the player is where they belong (not at the HQ first)
Event_RelativeTimer('foundry_ArriveNow', 'b', 0.5)
Event_RelativeTimer('foundry_ArriveLast', 'b', 2.0)
end
end
function foundry_ArriveNow()
if tFoundryArrive then
Actor_SetPosition('player0', tFoundryArrive[1], tFoundryArrive[2], tFoundryArrive[3])
if tFoundryArrive[4] then Actor_SetYaw('player0', tFoundryArrive[4]) end
end
end
function foundry_ArriveLast()
foundry_ArriveNow()
tFoundryArrive = nil
Cinematic_FadeIn(0.5)
end
"""


def patch_global_layers(global_text):
    """global with a call into foundry_layers after the HQ bouncers spawn in
    LoadNoMissionState (free roam starting)."""
    if _HOOK_LAYERS in global_text:
        return global_text
    start = global_text.find("function LoadNoMissionState()")
    at = global_text.find("SpawnBouncers(TRUE)", start)
    if start < 0 or at < 0:
        raise ValueError("global's LoadNoMissionState has no SpawnBouncers(TRUE) to hook after")
    nl = "\r\n" if "\r\n" in global_text else "\n"
    end = at + len("SpawnBouncers(TRUE)")
    return global_text[:end] + nl + _HOOK_LAYERS + global_text[end:]


FACTION_NAMES = {"allies": "Allied", "china": "Chinese", "mafia": "Mafia", "sk": "South Korean"}


GIVER_MARKERS = ("gold", "primary", "secondary", "none")


def marker_type(contact, faction):
    """The target type a contact is marked with. At the HQ: the faction's, as
    the bouncers. A placed giver's "marker": "gold" (the HQ bouncers' ring,
    default), "primary" or "secondary" (objective markers) or "none"."""
    if not contact.get("position"):
        return "TARGET_TYPE_HQ_" + faction.upper()
    m = contact.get("marker") or "gold"
    if m not in GIVER_MARKERS:
        raise ValueError(f"the mission giver's \"marker\" is one of {', '.join(GIVER_MARKERS)}, not {m!r}")
    return {"gold": "TARGET_TYPE_HQ_" + faction.upper(), "primary": "TARGET_TYPE_OBJECTIVE_PRIMARY",
            "secondary": "TARGET_TYPE_OBJECTIVE_SECONDARY", "none": None}[m]


def wave_layer(asset_id, k):
    """The layer a mission's k-th later squad ("waves") goes in."""
    return f"{asset_id}_w{k}"


def wave_encounter(enc, k):
    """The encounter name of that squad in its own layer (a copy of its own)."""
    return f"{enc}_w{k}"


def split_waves(asset_id, mission_doc, layer_doc):
    """(the mission's layer without its later squads, [(layer, doc)]) for the
    mission file's "waves": [{"when": ..., "squad": "encounter:squad"}].
    Each squad moves to a layer of its own, with a copy of its encounter (same
    point sets) named encounter_w<k>; the script loads that layer at "when".
    The squad must be in the mission's own layer."""
    import copy
    waves = mission_doc.get("waves") or []
    if not waves:
        return layer_doc, []
    doc = copy.deepcopy(layer_doc)
    out = []
    for k, w in enumerate(waves, 1):
        if w.get("objects") is not None:
            # placed objects that appear later: moved to the wave's own layer
            want = {str(n).lower() for n in w["objects"] or []}
            objs = doc.get("objects") or []
            moved = [o for o in objs if str(o.get("name") or "").lower() in want]
            missing = want - {str(o.get("name") or "").lower() for o in moved}
            if missing:
                raise ValueError(f"missions/{asset_id}.json: wave {k}: no object named {', '.join(sorted(missing))} in "
                                 f"the mission's own layer (encounters/{asset_id}.json \"objects\")")
            doc["objects"] = [o for o in objs if o not in moved]
            wdoc = {"map": doc.get("map"), "objects": moved}
            for key in ("copy_loads",):
                if key in doc:
                    wdoc[key] = doc[key]
            out.append((wave_layer(asset_id, k), wdoc))
            continue
        enc, _, sq = str(w.get("squad") or "").rpartition(":")
        e = next((e for e in doc.get("encounters", []) if e.get("name", "").lower() == enc.lower()), None)
        s = next((s for s in (e or {}).get("squads", []) if s.get("name", "").lower() == sq.lower()), None)
        if not s:
            raise ValueError(f"missions/{asset_id}.json: wave {k}: no squad {w.get('squad')!r} in the mission's own layer "
                             f"(encounters/{asset_id}.json)")
        e["squads"] = [x for x in e["squads"] if x is not s]
        out.append((wave_layer(asset_id, k), {
            "map": doc.get("map"),
            "encounters": [{"name": wave_encounter(e["name"], k), "points": copy.deepcopy(e.get("points") or {}),
                            "squads": [s]}]}))
    return doc, out


def contact_actor(asset_id):
    """The actor name of a mission's contact (foundry_ContactName in the
    contracts script): a placed giver's object in its layer has this name."""
    return f"foundry_contact_{asset_id}"


def play_map(asset_id, doc):
    """The mod's new map a mission is played on ("map"), or None (its arc's
    map, SW or NW, as usual)."""
    m = str(doc.get("map") or "").strip().lower()
    return m if m and m != parse_id(asset_id)[0] else None


def return_to(spec):
    """A mission's "return_to": an HQ's faction (outside it: the map's
    hq_respawn point, loc_hq-<faction>-respawn) or {"position": [x, y, z],
    "heading": h}. Returns ("hq", faction) or ("spot", x, y, z, heading), or
    None when unset."""
    if not spec:
        return None
    if isinstance(spec, str):
        f = spec.lower()
        if f not in HQ_FACTIONS:
            raise ValueError(f"\"return_to\" is an HQ's faction ({', '.join(HQ_FACTIONS)}) or "
                             f"{{\"position\": [x, y, z], \"heading\": h}}, not {spec!r}")
        return ("hq", f)
    if isinstance(spec, dict) and isinstance(spec.get("position"), list) and len(spec["position"]) == 3:
        try:
            x, y, z = (float(v) for v in spec["position"])
            return ("spot", x, y, z, float(spec.get("heading") or 0))
        except (TypeError, ValueError):
            pass
    raise ValueError("\"return_to\" is an HQ's faction or {\"position\": [x, y, z], \"heading\": h}")


def _ending(spec):
    from . import ending
    return ending.parse(spec)


def _closes_after(spec):
    if not spec:
        return []
    if isinstance(spec, str):
        spec = [spec]
    if not isinstance(spec, list) or not all(isinstance(x, str) and x.strip() for x in spec):
        raise ValueError("\"closes_after\" is a contract id or a list of them (\"sw_allies21\")")
    return [x.strip().lower() for x in spec]


def _required_cards(spec):
    """"requires_cards": {"suit": "clubs", "cards": ["J", "Q", "K"]} as the
    PDA's keys (clubs11, ...)."""
    if not spec:
        return []
    from .deck import RANKS, SUITS
    if not isinstance(spec, dict) or str(spec.get("suit") or "").lower() not in SUITS \
            or not isinstance(spec.get("cards"), list) or not spec["cards"]:
        raise ValueError("\"requires_cards\" is {\"suit\": clubs/diamonds/hearts/spades, \"cards\": [\"J\", ...]}")
    out = []
    for c in spec["cards"]:
        rank = RANKS.get(str(c).upper())
        if rank is None:
            raise ValueError(f"\"requires_cards\": {c!r} isn't a card (2 to 10, J, Q, K or A)")
        out.append(f"{str(spec['suit']).lower()}{rank}")
    return out


# Retail's intel meter (gameflow.lua): a verified card of the suit (killed or
# captured) is worth its rank for 2-10, iFaceIntel (30) for J, Q and K and
# iAceIntel (0) for the ace; the ace's contract unlocks at iTargetIntel (80).
INTEL_MARK = 80


def _required_intel(spec):
    """"requires_intel": "clubs" or {"suit": "clubs", "mark": 80} as
    (suit, mark), or None."""
    if not spec:
        return None
    from .deck import SUITS
    if isinstance(spec, str):
        spec = {"suit": spec}
    suit = str(spec.get("suit") or "").lower() if isinstance(spec, dict) else ""
    mark = spec.get("mark", INTEL_MARK) if isinstance(spec, dict) else None
    if suit not in SUITS or not isinstance(mark, (int, float)) or not 0 < mark <= 144:
        raise ValueError("\"requires_intel\" is a suit (clubs/diamonds/hearts/spades) or {\"suit\", \"mark\": "
                         "1 to 144 (retail's: 80)}")
    return (suit, int(mark))


def contract(asset_id, doc, title_key, description_key):
    """The contact that offers a mod mission at its faction's HQ, and the
    strings it needs ({key: text}; they go in the always-loaded actions and
    standardmissions text, where the HQ bouncers' own strings are)."""
    map_, faction, number = parse_id(asset_id)
    c = doc.get("contact") if isinstance(doc.get("contact"), dict) else {}
    title = doc.get("title", asset_id)
    prompt_key = f"actions.foundry.{asset_id}"
    name_key = f"standardMission.foundry.{asset_id}.tgtCaption"
    desc_key = f"standardMission.foundry.{asset_id}.shortDesc"
    strings = {prompt_key: c.get("prompt", f"Discuss contract: {title}"),
               name_key: c.get("name", f"{FACTION_NAMES[faction]} contact"),
               desc_key: c.get("name", f"{FACTION_NAMES[faction]} contact")}
    interior = str(c.get("interior") or "").lower() or None
    if interior:
        if interior not in HQ_FACTIONS:
            raise ValueError(f"\"contact\" \"interior\" is one of {', '.join(HQ_FACTIONS)}, not {interior!r}")
        if not play_map(asset_id, doc):
            raise ValueError("a contact in an HQ interior is on a mod's new map: give the mission a \"map\"")
        # with "position": a giver placed on the map takes the player into the
        # room, which briefs only this contract (retail's ace bouncer); without,
        # the HQ guard's way in briefs the interior's contracts in turn
    giver_map = str(c.get("map") or "").lower() or None
    if giver_map is not None and not re.fullmatch(r"[a-z0-9_]+", giver_map):
        raise ValueError("\"contact\" \"map\" is the map the giver is on (its HQ interior, or where it's placed)")
    hq_flag = interior if c.get("position") and (c.get("marker") or "gold") == "gold" else None
    return {"id": asset_id,
            # 0.395: "contact" "map": the giver on another map than it's played on
            "map": giver_map or (play_map(asset_id, doc) if c.get("position") or interior else None) or map_,
            "faction": faction, "number": number,
            "repeatable": bool(doc.get("repeatable", False)),
            "template": c.get("template", f"template_{faction}_bouncer"),
            "location": c.get("location", f"loc_hq-{faction}-bouncer"),
            "offset": [float(v) for v in c["offset"]] if "offset" in c else None,
            "yaw": float(c.get("yaw", 0.0)),
            # Placed on the map instead (the editor's mission giver): x, y, z and
            # the way it faces (degrees, as the player start's heading).
            "position": [float(v) for v in c["position"]] if c.get("position") else None,
            "heading": float(c.get("heading", 0.0)),
            "prompt_key": prompt_key, "name_key": name_key, "desc_key": desc_key,
            # A contact at the HQ is marked like the bouncers; a giver placed on
            # the map gets an objective marker of its own (the HQ type moves the
            # faction's HQ icon on the map to it).
            "target_type": marker_type(c, faction),
            # the faction's HQ blip would move the faction's HQ icon on the map;
            # 0.610: but a giver of an HQ's own (gold, "interior") is that HQ's:
            # "blip" drew it as a dot on the minimap and a flag on the PDA map
            "hqflag": hq_flag,
            "blip": "hq" + (hq_flag or faction) if hq_flag or not c.get("position") else "blip",
            # A placed giver's side (Ai_SetFaction): civilian unless set, so a
            # character from another faction doesn't attack the player.
            "side": str(c.get("side") or "civ"),
            # Missions that must be done before this one is offered.
            "requires": [str(r).lower() for r in doc.get("requires") or []],
            # Missions whose completion closes this one ("closes_after": an act's
            # ace ends the act's unfinished contracts): no longer offered, its HQ
            # and giver treat it as gone; one already under way runs to its end.
            "closes_after": _closes_after(doc.get("closes_after")),
            # Where the player goes once it's done ("return_to"): outside an
            # HQ, or a spot; after the success screen, with a fade.
            "return_to": return_to(doc.get("return_to")),
            # 0.624: the game's end instead (ending.py): a flight, a card, the credits
            "ending": _ending(doc.get("ending")),
            # Deck cards that must be verified first ("requires_cards": {suit,
            # cards}): the contract's map's deck (a mod's own), else the game's.
            "requires_cards": _required_cards(doc.get("requires_cards")),
            # Retail's ace unlock ("requires_intel": a suit, or {suit, mark}):
            # offered once the suit's intel meter reaches the mark (80).
            "requires_intel": _required_intel(doc.get("requires_intel")),
            # A placed giver's rules: stays where it's put (Ai_CommandQueue
            # 'Wait'), can't be hurt (Actor_SetInvincible), and whether killing
            # it loses the contract for good.
            "stay": bool(c.get("stay")) and bool(c.get("position")),
            "invincible": bool(c.get("invincible")) and bool(c.get("position")),
            "lose": bool(c.get("lose_if_killed")) and bool(c.get("position")),
            # 0.393: "deck_mail": false sends no Deck card intel mail when it's
            # done (retail's contracts with no card in cards.lua)
            "nomail": doc.get("deck_mail", True) is False,
            # Played on a mod's new map ("map"): the contract takes the player
            # there (and a giver placed for it stands there); the mission stays in
            # its arc map's arc, so the game's mission code runs it as usual.
            "play": play_map(asset_id, doc),
            # Offered inside a new map's HQ (maps json "interiors"), after its
            # briefing lines, instead of by a giver of its own.
            "interior": interior,
            "briefing": _lines(f"missions/{asset_id}.json: contact briefing", c.get("briefing")) if interior else None,
            "title_key": title_key, "description_key": description_key}, strings


def _lua(s):
    return "'" + str(s).replace("\\", "\\\\").replace("'", "\\'") + "'"


def _ending_table(c):
    from . import ending
    return ending.table(c["id"], c["ending"])


def contracts_script(contracts, insertions=(), milestones=None):
    """Lua for foundry_contracts: spawn each contact on its map and start its
    mission (DebugSkipToMission, as the console skip does) when the player
    uses the contact and says yes. insertions: missions the faction's own HQ
    bouncer offers in its contract sequence (hqsequence.plan, with the
    title and description keys)."""
    from . import milestones as _milestones
    milestones_lua = _milestones.script(milestones or {})
    out = ["-- Generated by Mercenaries Foundry: contacts at faction HQs that offer mod contracts.",
           "tFoundryContracts = {"]
    placed = {}
    for c in contracts:
        if c["offset"] is None:
            # Default spots: a row beside the bouncer, 2.5 m apart, so
            # several mods' contacts at one HQ don't stand in each other.
            n = placed.get(c["location"], 0)
            placed[c["location"]] = n + 1
            dx, dy, dz = 3.0 + 2.5 * n, 0.0, 0.0
        else:
            dx, dy, dz = c["offset"]
        out.append("{ id = %s, map = %s, faction = %s, number = %d, repeatable = %s, template = %s, "
                   "location = %s, dx = %g, dy = %g, dz = %g, yaw = %g, prompt = %s, name = %s, desc = %s, "
                   "targettype = %s, blip = %s%s }," % (
                       _lua(c["id"]), _lua(c["map"]), _lua(c["faction"]), c["number"],
                       "TRUE" if c["repeatable"] else "FALSE", _lua(c["template"]),
                       _lua(c["location"]), dx, dy, dz, c["yaw"], _lua(c["prompt_key"]), _lua(c["name_key"]),
                       _lua(c["desc_key"]), _lua(c["target_type"]) if c["target_type"] else "nil", _lua(c["blip"]),
                       (", px = %.2f, py = %.2f, pz = %.2f, heading = %.1f, side = %s" % (
                           *c["position"], c["heading"], _lua(c["side"])) if c["position"] else "")
                       + (", hqflag = %s" % _lua(c["hqflag"]) if c.get("hqflag") else "")
                       + (", requires = { %s }" % ", ".join(_lua(r) for r in c["requires"]) if c["requires"] else "")
        + (", closes = { %s }" % ", ".join(_lua(r) for r in c["closes_after"]) if c.get("closes_after") else "")
        + ((", back = %s" % _lua("loc_hq-%s-respawn" % c["return_to"][1]) if c["return_to"][0] == "hq" else
            ", back = { %.2f, %.2f, %.2f, %.1f }" % (*c["return_to"][1:4], player_yaw(c["return_to"][4])))
           if c.get("return_to") else "")
        + (", ending = %s" % _ending_table(c) if c.get("ending") else "")
        + (", cards = { %s }" % ", ".join(_lua(k) for k in c["requires_cards"]) if c.get("requires_cards") else "")
        + (", intel = { suit = %s, mark = %d }" % (_lua(c["requires_intel"][0]), c["requires_intel"][1])
           if c.get("requires_intel") else "")
                       + "".join(f", {k} = true" for k in ("stay", "invincible", "lose", "nomail") if c.get(k))
                       + (", play = %s, arc = %s" % (_lua(c["play"]), _lua(parse_id(c["id"])[0])) if c.get("play") else "")
                       + (", interior = %s, title = %s, descr = %s,\n  briefing = %s" % (
                           _lua(c["interior"]), _lua(c["title_key"]), _lua(c["description_key"]), c["briefing"])
                          if c.get("interior") else "")))
    out.append("}")
    out += [
        "-- util_objectives' helpers call util_misc's util_SetDefault: on SW global",
        "-- has loaded it, on a new map's free roam nothing else does",
        "Utility_LoadUtilityScript('util_misc')",
        "Utility_LoadUtilityScript('util_objectives')",
        "-- Campaign values a side contract must not change: every faction's arc",
        "-- position and completed-mission counters (mission_MissionComplete2), and",
        "-- the chapter. The contract runs at an appended arc position (> 3), so",
        "-- global's SetupChapter takes it for chapter 2 or 4 and, in chapter 1 or",
        "-- 3, resets the other factions to that chapter's first missions.",
        "function foundry_Kept(f)",
        "local t = { 'chapter', 'SkipTo_Chapter' }",
        "for i, g in { 'allies', 'china', 'mafia', 'sk' } do",
        "table.insert(t, 'current_' .. g .. '_mission') table.insert(t, 'total_missions_completed' .. g)",
        "table.insert(t, 'num_std_missions_cmpl_' .. g)",
        "end",
        "return t",
        "end",
        "tFoundryMarked = tFoundryMarked or {}   -- contact name -> the actor its marker was set up on",
        "tFoundryArmed = tFoundryArmed or {}     -- contact name -> the actor its use event is waiting on",
        "tFoundryGivers = tFoundryGivers or {}   -- a placed giver's actor (as int) -> its contract",
        "tFoundryGone = tFoundryGone or {}       -- placed givers removed until their contract is offered",
        "-- A placed giver's side, and no fighting. A character in a layer sleeps",
        "-- (dormant) until the player comes near, and a side set while it sleeps",
        "-- doesn't hold: set it again each time it wakes (as nw_sk4 does for its",
        "-- mole: Event_ActorIsDormant(..., FALSE)).",
        "-- Its rules: never a card to verify (an Ace template is verifiable),",
        "-- and, as set, it stays put (Wait with no time, as retail holds its",
        "-- helicopters) and can't be hurt.",
        "function foundry_GiverRules(name, c)",
        "Ai_SetFaction(name, c.side)",
        "Ai_SetHostileRange(name, 0.0)",
        "Actor_SetVerifiable(name, FALSE)",
        "if c.stay then Ai_CommandQueue(name, 'Wait', 'hiPri') end",
        "if c.invincible then Actor_SetInvincible(name, true) end",
        "end",
        "function foundry_GiverSide(name, c)",
        "foundry_GiverRules(name, c)",
        "tFoundryGivers[Utility_GetActorAsInt(name)] = c",
        "Event_ActorIsDormant('foundry_GiverAwake', 'b', name, FALSE)",
        "if c.lose then Event_ActorHitPointsLessThan('foundry_GiverKilled', 'b', name, 1) end",
        "end",
        "-- Killed, with \"lose_if_killed\": the contract is gone for good.",
        "function foundry_GiverKilled(aActor)",
        "local c = tFoundryGivers[Utility_GetActorAsInt(aActor)]",
        "if not c or not c.lose then return end",
        "Utility_WriteNumberToScribbleMemory('foundry_lost_' .. c.id, 1)",
        "Objective_Remove(foundry_ContactName(c))",
        "end",
        "function foundry_GiverAwake(aActor)",
        "local c = tFoundryGivers[Utility_GetActorAsInt(aActor)]",
        "if not c then return end",
        "local name = foundry_ContactName(c)",
        "foundry_GiverRules(name, c)",
        "Event_ActorIsDormant('foundry_GiverAsleep', 'b', name, TRUE)",
        "end",
        "function foundry_GiverAsleep(aActor)",
        "local c = tFoundryGivers[Utility_GetActorAsInt(aActor)]",
        "if c then Event_ActorIsDormant('foundry_GiverAwake', 'b', foundry_ContactName(c), FALSE) end",
        "end",
        "iFoundryWaits = iFoundryWaits or 0      -- seconds spent waiting for placed givers",
        "-- Offered only once the missions it requires are done.",
        "function foundry_Unlocked(c)",
        "-- closed by a later contract (\"closes_after\": an act's ace done): gone",
        "if c.closes then",
        "for i, id in c.closes do",
        "if Utility_ReadNumberFromScribbleMemory('foundry_done_' .. id) then return false end",
        "end",
        "end",
        "if c.requires then",
        "for i, id in c.requires do",
        "if not Utility_ReadNumberFromScribbleMemory('foundry_done_' .. id) then return false end",
        "end",
        "end",
        "if c.cards then        -- Deck cards verified first: the map's own deck's while it's shown elsewhere",
        "local on = Utility_ReadStringFromScribbleMemory('foundry_deck_on')",
        "for i, k in c.cards do",
        "local s = Utility_ReadStringFromScribbleMemory(k .. 'status')",
        "if on ~= c.map and c.map ~= 'sw' and c.map ~= 'nw' then",
        "s = Utility_ReadStringFromScribbleMemory('foundry_deck_' .. c.map .. '_' .. k .. 'status')",
        "end",
        "if s ~= 'killed' and s ~= 'captured' then return false end",
        "end",
        "end",
        "if c.intel and foundry_Intel(c.intel.suit, c.map) < c.intel.mark then return false end",
        "return true",
        "end",
        "-- A suit's intel meter as retail's gameflow_GetIntelTotal: 2-10 their rank,",
        "-- J, Q, K 30, the ace 0; the map's own deck's while it's shown elsewhere.",
        "function foundry_Intel(suit, m)",
        "local on = Utility_ReadStringFromScribbleMemory('foundry_deck_on')",
        "local pre = ''",
        "if m and on ~= m and m ~= 'sw' and m ~= 'nw' then pre = 'foundry_deck_' .. m .. '_' end",
        "local total = 0",
        "for rank = 2, 14 do",
        "local s = Utility_ReadStringFromScribbleMemory(pre .. suit .. rank .. 'status')",
        "if s == 'killed' or s == 'captured' then",
        "if rank <= 10 then total = total + rank elseif rank < 14 then total = total + 30 end",
        "end",
        "end",
        "return total",
        "end",
        "-- \"return_to\": faded out, moved, faded in. An HQ: retail's own respawn there",
        "-- (Mission_SetupPlayerRespawn names the location, Mission_PlayerRespawn puts",
        "-- the player at it, on foot, a vehicle left where it was); a spot: the player",
        "-- moved (on foot).",
        "-- bFoundryReturning: set from the contract's end until the player is",
        "-- back, so a map store's unlocks (and their new-item notices) wait for",
        "-- the return (0.336: an ace's notices came before the trip to the HQ)",
        "function foundry_BackOut()",
        "if not tFoundryBack then bFoundryReturning = nil return end",
        "Cinematic_FadeOut(0.5)",
        "Event_RelativeTimer('foundry_BackMove', 'b', 0.6)",
        "end",
        "function foundry_BackMove()",
        "local b = tFoundryBack",
        "tFoundryBack = nil",
        "if type(b) == 'string' then",
        "Mission_SetupPlayerRespawn(b)",
        "Mission_PlayerRespawn()",
        "elseif b then",
        "Actor_SetPosition('player0', b[1], b[2], b[3])",
        "Actor_SetYaw('player0', b[4])",
        "end",
        "Event_RelativeTimer('foundry_BackIn', 'b', 0.5)",
        "end",
        "function foundry_BackIn() Cinematic_FadeIn(0.5) bFoundryReturning = nil end",
        "function foundry_ContactName(c) return 'foundry_contact_' .. c.id end",
        "function foundry_IsDone(c) return Utility_ReadNumberFromScribbleMemory('foundry_done_' .. c.id) end",
        "-- First thing in LoadNoMissionState: a side contract just ended (done,",
        "-- failed or cancelled). Put the campaign back and note a completion.",
        *([milestones_lua] if milestones_lua else []),
        "function foundry_ReturnFromContract()",
        *(["foundry_Milestones()"] if milestones_lua else []),
        "local id = Utility_ReadStringFromScribbleMemory('foundry_active_contract')",
        "if not id then return end",
        "-- Retrying after a failure: Retry() has queued the same mission (SkipTo_*)",
        "-- and mission_GenericInit will read the arc position again, so the",
        "-- contract isn't over yet.",
        "if Utility_ReadNumberFromScribbleMemory('SkipTo_MissionNumber') then return end",
        "local f = Utility_ReadStringFromScribbleMemory('foundry_active_faction')",
        "-- An HQ-sequence insertion (foundry_HqYes) ran at a retail arc position:",
        "-- completing it moved that position on by one (mission_MissionComplete2).",
        "local done = Utility_ReadStringFromScribbleMemory('JustCompletedStandardMission') == id",
        "local pos = Utility_ReadNumberFromScribbleMemory('foundry_ins_pos')",
        "if Utility_ReadStringFromScribbleMemory('foundry_ins_active') == id and pos "
        "and Utility_ReadNumberFromScribbleMemory('current_' .. f .. '_mission') == pos + 1 then done = true end",
        "for i, key in foundry_Kept(f) do",
        "local v = Utility_ReadNumberFromScribbleMemory('foundry_kept_' .. key)",
        "if v then Utility_WriteNumberToScribbleMemory(key, v) else Utility_EraseValueFromScribbleMemory(key) end",
        "Utility_EraseValueFromScribbleMemory('foundry_kept_' .. key)",
        "end",
        "if done then Utility_WriteNumberToScribbleMemory('foundry_done_' .. id, 1) end",
        *(["if done then foundry_Milestones() end"] if milestones_lua else []),
        "-- \"return_to\": where the player goes once it's done (after the success screen)",
        "if done then",
        "for i, c in tFoundryContracts do",
        "if c.id == id and c.ending then tFoundryEnding = c.ending bFoundryReturning = 1 Event_RelativeTimer('foundry_EndingStart', 'b', 5.0)",
        "elseif c.id == id and c.back then tFoundryBack = c.back bFoundryReturning = 1 Event_RelativeTimer('foundry_BackOut', 'b', 5.0) end",
        "end",
        "end",
        "-- 0.393: done on a map with a mod's deck: its next card's intel mail, as",
        "-- retail's mission_MissionComplete3 (unless the mission says \"deck_mail\": false)",
        "if done and sFoundryOnMap then",
        "for i, c in tFoundryContracts do",
        "if c.id == id and not c.nomail and (c.play or c.map) == sFoundryOnMap then",
        "Utility_LoadUtilityScript('foundry_deck')",
        "if foundry_DeckIntel then foundry_DeckIntel(sFoundryOnMap, id) end",
        "end",
        "end",
        "end",
        "-- 0.460: a deck's unlock mail waiting for this contract (its ace's \"requires\"):",
        "-- posted now, as the giver appears (foundry_SetupContracts, after this);",
        "-- else on coming to the map (foundry_DeckEnter)",
        "if done and sFoundryOnMap and foundry_DeckMails then foundry_DeckMails(sFoundryOnMap) end",
        "if Utility_ReadStringFromScribbleMemory('JustCompletedStandardMission') == id then",
        "Utility_EraseValueFromScribbleMemory('JustCompletedStandardMission')",
        "end",
        "Utility_EraseValueFromScribbleMemory('foundry_active_contract')",
        "Utility_EraseValueFromScribbleMemory('foundry_active_faction')",
        "for i, key in { 'foundry_ins_active', 'foundry_ins_faction', 'foundry_ins_pos', 'foundry_ins_num' } do",
        "Utility_EraseValueFromScribbleMemory(key)",
        "end",
        "end",
        "-- A placed giver stands in its own layer (<id>_giver), loaded with the",
        "-- map just before this runs; its actor can appear a moment later, so",
        "-- this looks again each second (up to 15 s) until it's there.",
        "function foundry_SetupContracts()",
        "-- a mod's new map's own script sets sFoundryOnMap (SkipTo_Map stays the",
        "-- free-roam map the player came from)",
        "local map = sFoundryOnMap or Utility_ReadStringFromScribbleMemory('SkipTo_Map')",
        "local bWaiting = false",
        "for i, c in tFoundryContracts do",
        "local name = foundry_ContactName(c)",
        "if c.interior and not c.px then",
        "-- offered inside its HQ (the map's interiors) by the HQ guard's way in, not by a contact",
        "elseif c.map == map and ((foundry_IsDone(c) and not c.repeatable) or not foundry_Unlocked(c)",
        "or Utility_ReadNumberFromScribbleMemory('foundry_lost_' .. c.id)) then",
        "if Utility_DoesActorExist(name) then",
        "Objective_Remove(name) Actor_Remove(name)",
        "-- a placed giver not offered yet: spawned from its template once it is",
        "-- (the ace's giver at the mark), its layer won't bring it back",
        "if c.px then tFoundryGone[name] = true end",
        "end",
        "elseif c.map == map then",
        "if not Utility_DoesActorExist(name) then",
        "if c.px and tFoundryGone[name] then",
        "tFoundryGone[name] = nil",
        "-- turned as its layer places it: Mission_Spawn's degrees face a human the",
        "-- other way from a layer object's yaw (as Actor_SetYaw does the player's);",
        "-- an ace's giver spawned here when its contract unlocked stood backwards",
        "Mission_Spawn(c.template, name, c.px, c.py, c.pz, c.heading + 180)",
        "elseif c.px then",
        "bWaiting = true   -- its layer hasn't brought it yet",
        "else",
        "local x, y, z = Location_GetPosition(c.location)",
        "-- face the way the location faces, as util_Mission_SpawnAtLocation does",
        "Mission_Spawn(c.template, name, x + c.dx, y + c.dy, z + c.dz, -Location_GetYaw(c.location) + c.yaw)",
        "end",
        "end",
        "if Utility_DoesActorExist(name) then",
        "-- marked like the HQ bouncers (ring, name above, HQ blip), once per",
        "-- appearance: a layer's giver is a new actor each time its layer loads",
        "local iActor = Utility_GetActorAsInt(name)",
        "if tFoundryMarked[name] ~= iActor then",
        "tFoundryMarked[name] = iActor",
        "if c.side then foundry_GiverSide(name, c) end   -- a placed giver: not hostile",
        "if c.targettype then",
        "-- an HQ's own giver where the map has that HQ's flag point: the flag is",
        "-- foundry_HqFlagAt's, one a faction, so here only the ring in the world",
        "local bMap = TRUE",
        "if c.hqflag and tFoundryFlagPoints and tFoundryFlagPoints[c.hqflag] then bMap = FALSE end",
        "util_SetupSingleTargetActorObjective(name, Utility_GetStringById(c.desc), '', 'OBJECTIVE_TYPE_PRIMARY', "
        "name, Utility_GetStringById(c.name), c.targettype, bMap, bMap, TRUE, c.blip)",
        "end",
        "end",
        "-- one use event per giver at a time (this runs again while waiting and",
        "-- after the player says no, which re-arms it: foundry_Use_*)",
        "if tFoundryArmed[name] ~= iActor then",
        "tFoundryArmed[name] = iActor",
        "Actor_EnableScriptedUse(name, TRUE, c.prompt)",
        "Event_ActorUsed('foundry_Use_' .. c.id, 'b', name)",
        "end",
        "end",
        "end",
        "end",
        "if bWaiting and iFoundryWaits < 15 then",
        "iFoundryWaits = iFoundryWaits + 1",
        "Event_RelativeTimer('foundry_SetupContracts', 'b', 1.0)",
        "else",
        "iFoundryWaits = 0",
        "end",
        "end"]
    for c in contracts:
        if c.get("interior") and c.get("position"):
            # the giver is the room's door for this contract alone (retail's ace
            # bouncer): the map's interiors script briefs it there
            enter = f"foundry_{c['map']}_HqEnterFor"
            out += [
                f"function foundry_Use_{c['id']}()",
                f"tFoundryArmed[{_lua(contact_actor(c['id']))}] = nil   -- re-armed when the player comes out",
                # 0.397: not while a side contract (retail's challenge) runs
                "if Utility_ReadNumberFromScribbleMemory('challenge_accepted') then "
                "Ui_PrintHudMessage('Finish the side contract first') "
                "Event_RelativeTimer('foundry_SetupContracts', 'b', 3.0) return end",
                f"if {enter} then {enter}({_lua(c['interior'])}, {_lua(c['id'])}, "
                f"{_lua(contact_actor(c['id']))}) end",
                "end"]
        else:
            out += [
                f"function foundry_Use_{c['id']}()",
                f"tFoundryArmed[{_lua(contact_actor(c['id']))}] = nil   -- used: re-armed if the player says no",
                # 0.397: not while a side contract (retail's challenge) runs
                "if Utility_ReadNumberFromScribbleMemory('challenge_accepted') then "
                "Ui_PrintHudMessage('Finish the side contract first') "
                "Event_RelativeTimer('foundry_SetupContracts', 'b', 3.0) return end",
                f"Utility_QuestionBox(Utility_GetStringById({_lua(c['title_key'])}), "
                f"Utility_GetStringById({_lua(c['description_key'])}), true, "
                f"'foundry_Start_{c['id']}', 'foundry_SetupContracts')",
                "end"]
        out += [
            f"function foundry_Start_{c['id']}()",
            f"local f = {_lua(c['faction'])}",
            "for i, key in foundry_Kept(f) do",
            "local v = Utility_ReadNumberFromScribbleMemory(key)",
            "if v then Utility_WriteNumberToScribbleMemory('foundry_kept_' .. key, v) end",
            "end",
            f"Utility_WriteStringToScribbleMemory('foundry_active_contract', {_lua(c['id'])})",
            "Utility_WriteStringToScribbleMemory('foundry_active_faction', f)",
            # 0.454: as retail's Briefing_Exit, the player data saved before the
            # contract's level loads: its mission_GenericInit calls
            # Utility_LoadPlayerData, which put back the moods of the last save
            # (a bribe since then was lost: the IDF hostile again in the contract)
            "Utility_SavePlayerData()"]
        if not c.get("interior"):
            out.append(f"Objective_Remove(foundry_ContactName(tFoundryContracts[{contracts.index(c) + 1}]))")
        if c.get("play"):
            # As retail's HQ starter, then the level is the new map, whose own
            # script starts the mission (map_mission_lua); the arc map stays
            # SkipTo_Map, so the game's mission code finds it in its arc.
            # mission_accepted is set before the map loads, as the starter
            # sets it: the pause menu is built when a level loads, with SAVE
            # GAME only while it is unset (CANCEL CONTRACT while set). A
            # contract not in its arc goes the old way, for the map's script
            # to report.
            arc = _lua(parse_id(c['id'])[0])
            out += [
                "Utility_LoadUtilityScript('util_misc')",
                "Utility_WriteStringToScribbleMemory('SkipTo_Faction', f)",
                f"local n = util_MissionAssetNumToMissionSeqNum({arc}, f, {c['number']})",
                "if n then",
                "Utility_WriteNumberToScribbleMemory('SkipTo_MissionNumber', n)",
                "Utility_EraseValueFromScribbleMemory('skipto_via_cheating')",
                "Utility_WriteStringToScribbleMemory('current_faction', f)",
                "Utility_WriteNumberToScribbleMemory('current_' .. f .. '_mission', n)",
                "Utility_WriteNumberToScribbleMemory('mission_accepted', 1)",
                "else",
                f"Utility_WriteNumberToScribbleMemory('SkipTo_MissionNumber', {c['number']})",
                "Utility_WriteStringToScribbleMemory('skipto_via_cheating', 'true')",
                "Utility_EraseValueFromScribbleMemory('mission_accepted')",
                "end",
                f"Utility_WriteStringToScribbleMemory('SkipTo_Map', {_lua(parse_id(c['id'])[0])})",
                f"Utility_WriteStringToScribbleMemory('foundry_play_map', {_lua(c['play'])})",
                f"Utility_WriteStringToScribbleMemory('foundry_play_arc', {_lua(parse_id(c['id'])[0])})",
                # kept past the contract's close, for a Retry (map_mission_lua)
                f"Utility_WriteStringToScribbleMemory('foundry_retry_map', {_lua(c['play'])})",
                f"Utility_WriteStringToScribbleMemory('foundry_retry_arc', {_lua(parse_id(c['id'])[0])})",
                f"Utility_WriteStringToScribbleMemory('foundry_map_start', {_lua('accepted ' + c['id'] + ', loading ' + c['play'])})",
                # its cards before its level loads (the PDA reads them then)
                f"if foundry_DeckEnter then foundry_DeckEnter({_lua(c['play'])}) end",
                f"Utility_ResetToBaseLayerOnly({_lua(c['play'])})",
                "end"]
        else:
            # on a retail map: the game's cards back first (a mod's deck is
            # shown on its map; free roam on SW/NW puts it back, a contract
            # there starts without free roam)
            out += ["if Utility_ReadStringFromScribbleMemory('foundry_deck_on') then",
                    "Utility_LoadUtilityScript('foundry_deck')",
                    "if foundry_DeckLeave then foundry_DeckLeave() end",
                    "end",
                    f"DebugSkipToMission(f, {c['number']})", "end"]
    # foundry_Start(c): start a contract from its row (an HQ interior's)
    out.append("tFoundryStart = { " + ", ".join(f"[{_lua(c['id'])}] = foundry_Start_{c['id']}" for c in contracts) + " }")
    out.append("function foundry_Start(c) tFoundryStart[c.id]() end")
    if insertions:
        from . import hqsequence
        out.append(hqsequence.lua_block(insertions).rstrip("\n"))
    if any(c.get("ending") for c in contracts):
        from . import ending
        out.append(ending.SCRIPT.strip("\n"))
    out.append(_LOG_READER.rstrip("\n"))
    return "\n".join(out) + "\n"


def section_value(ini_text, section, key):
    lines, secs = _sections(ini_text)
    for name, a, b in secs:
        if name.lower() == section.lower():
            for line in lines[a + 1:b]:
                parts = line.split(None, 1)
                if parts and parts[0].lower() == key.lower():
                    return parts[1].strip() if len(parts) > 1 else ""
    return None


def _sections(text):
    """[(name, start line index, end line index)] of an ini's sections."""
    lines = text.split("\n")
    out = []
    for i, line in enumerate(lines):
        s = line.strip()
        if s.startswith("[") and s.endswith("]"):
            if out:
                out[-1][2] = i
            out.append([s[1:-1], i, len(lines)])
    return lines, out


# The game reads mission.ini's MissionName list into a table of 64 at boot
# (RsMissionDataManager, 0x15F650: 16 rows of 4 entries at 0x3C0900). Past 64
# its loop stops advancing and asks Config_FindKey for the same MissionName
# forever: the game hangs before the main menu (a mod's 12 plus the Editor
# Test's 3 on retail's 52, playtest 0.217). The port fork (Patch-Generated,
# "Mission table room") moves the table to 0x879000 with room for 96: 44 for
# mods. A stock port exe still hangs past 64.
MAX_MISSIONS = 96


def mission_count(text):
    """How many contracts mission.ini lists (its MissionName lines)."""
    return sum(1 for line in text.splitlines() if line.split()[:1] and line.split()[0].lower() == "missionname")


def add_to_mission_ini(text, asset_id, overrides=None):
    """mission.ini text with a section for the mission and its MissionName.
    The section copies the faction's first mission on the map."""
    map_, faction, number = parse_id(asset_id)
    lines, secs = _sections(text)
    pattern = re.compile(r"^%s_%s(\d+)$" % (map_, faction), re.IGNORECASE)
    same = [s for s in secs if pattern.match(s[0])]
    if not same:
        raise ValueError(f"mission.ini has no {map_}_{faction} missions to copy")
    prefix = re.match(r"^(.*?)(\d+)$", same[0][0]).group(1)
    name = f"{prefix}{number}"
    if any(s[0].lower() == name.lower() for s in secs):
        raise ValueError(f"mission.ini already has [{name}]")
    base = same[0]
    body = lines[base[1] + 1:base[2]]
    while body and not body[-1].strip():
        body = body[:-1]
    fields = []
    for line in body:
        parts = line.split(None, 1)
        if parts:
            fields.append([parts[0], parts[1].strip() if len(parts) > 1 else ""])
    overrides = dict(overrides or {})
    overrides.setdefault("Number", number)
    for key, value in overrides.items():
        for f in fields:
            if f[0].lower() == key.lower():
                f[1] = str(value)
                break
        else:
            fields.append([key, str(value)])
    section = [f"[{name}]"] + [f"{k}\t\t\t{v}" for k, v in fields] + ["", ""]
    # the new section goes after the last section of the same faction and map
    insert_at = same[-1][2]
    while insert_at > 0 and not lines[insert_at - 1].strip():
        insert_at -= 1
    lines[insert_at:insert_at] = [""] + section[:-1]
    # MissionName after the last one of this faction and map
    names = [i for i, l in enumerate(lines) if l.strip().lower().startswith("missionname ")
             and pattern.match(l.split(None, 1)[1].strip())]
    lines.insert(names[-1] + 1, f"MissionName {name}")
    return "\n".join(lines), name
