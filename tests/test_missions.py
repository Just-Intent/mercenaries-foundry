import unittest

from mercfoundry import encounters, missions

UTIL = """function util_Other()
return { allies = { sw = { 9, 9 } } }
end
function util_GetMissionArcTable()
return
{
allies =
{
sw = { 1, 3, 4, 5, 6, 8 },
nw = { 1, 3, 4, 2, 8 }
},
china =
{
sw = { 1, 2, 3, 4, 5, 6 },
nw = { 1, 2, 3, 4, 5, 6 }
}
}
end
"""

INI = """[MissionNamesList]

MissionName SW_China1
MissionName SW_Allies1
MissionName SW_Allies2

[SW_Allies1]
MissionTitleDbKey\t\t\tMissionInfo.MissionTitle.SWAllies1
ContractFee\t\t\t\t20000
Map\t\t\t\t\tSW
Number\t\t\t\t\t1


[SW_Allies2]
ContractFee\t\t\t\t40000
Number\t\t\t\t\t2


[SW_China1]
ContractFee\t\t\t\t10000
"""


class MissionTests(unittest.TestCase):
    def test_parse_id(self):
        self.assertEqual(missions.parse_id("SW_Allies9"), ("sw", "allies", 9))
        with self.assertRaises(ValueError):
            missions.parse_id("se_allies9")

    def test_arc(self):
        self.assertEqual(missions.arc(UTIL, "allies", "nw"), [1, 3, 4, 2, 8])
        # always at the end: retail positions never shift
        new = missions.add_to_arc(UTIL, "allies", "sw", 9)
        self.assertEqual(missions.arc(new, "allies", "sw"), [1, 3, 4, 5, 6, 8, 9])
        self.assertEqual(missions.arc(new, "allies", "nw"), [1, 3, 4, 2, 8])
        self.assertEqual(missions.arc(new, "china", "sw"), [1, 2, 3, 4, 5, 6])
        self.assertIn("sw = { 9, 9 }", new)                    # other functions untouched
        self.assertEqual(missions.add_to_arc(new, "allies", "sw", 9), new)
        self.assertEqual(missions.arc(missions.add_to_arc(UTIL, "china", "nw", 7), "china", "nw"), [1, 2, 3, 4, 5, 6, 7])

    def test_mission_ini(self):
        text, name = missions.add_to_mission_ini(INI, "sw_allies9", {"ContractFee": 50000, "BonusFee": 5})
        self.assertEqual(name, "SW_Allies9")
        lines = text.split("\n")
        self.assertEqual(lines[lines.index("MissionName SW_Allies2") + 1], "MissionName SW_Allies9")
        sec = text[text.index("[SW_Allies9]"):text.index("[SW_China1]")]
        self.assertIn("MissionTitleDbKey\t\t\tMissionInfo.MissionTitle.SWAllies1", sec)  # copied from mission 1
        self.assertIn("ContractFee\t\t\t50000", sec)
        self.assertIn("Number\t\t\t9", sec)
        self.assertIn("BonusFee\t\t\t5", sec)
        self.assertLess(text.index("[SW_Allies2]"), text.index("[SW_Allies9]"))
        with self.assertRaises(ValueError):
            missions.add_to_mission_ini(text, "sw_allies9")
        # the game's mission table holds 64 (it hangs at boot past that)
        self.assertEqual(missions.mission_count(text), missions.mission_count(INI) + 1)
        self.assertEqual(missions.mission_count("MissionName\tA\n  missionname B\n; MissionName C\nMissionNames D"), 2)
        self.assertEqual(missions.MAX_MISSIONS, 96)   # the port fork's table (0.263); retail's held 64

    def test_text_plan(self):
        doc = {"title": "Field Test", "description": "Clear a squad.",
               "mail": {"subject": "Contract", "body": "Go."}, "strings": {"sw.allies9.obj.x": "Kill them"}}
        strings, ini, mail = missions.text_plan("sw_allies9", doc, "SW_Allies9")
        self.assertEqual(ini, {"MissionTitleDbKey": "MissionInfo.MissionTitle.SWAllies9",
                               "ShortDescriptionDbKey": "MissionInfo.Description.SWAllies9"})
        self.assertEqual(strings["MissionInfo.MissionTitle.SWAllies9"], "Field Test")
        self.assertEqual(strings["mail.sw_allies9_initial.body"], "Go.")
        self.assertEqual(strings["sw.allies9.obj.x"], "Kill them")
        self.assertEqual(mail, ("sw_allies9_initial", "mail.senders.techgal",
                                "mail.sw_allies9_initial.subject", "mail.sw_allies9_initial.body"))
        self.assertEqual(missions.text_plan("sw_allies9", {}, "SW_Allies9"), ({}, {}, None))

    def test_objectives_script(self):
        doc = {"objectives": [{"type": "goto", "text": "Reach the bridge", "zone": "bridge_zone"},
                              {"type": "destroy", "text": "Kill the squad", "squad": "Squad1"}]}
        strings, _, _ = missions.text_plan("sw_allies11", doc, "SW_Allies11")
        self.assertEqual(strings["sw.allies11.obj.foundry1"], "Reach the bridge")
        self.assertEqual(missions.text_plan("sw_allies11", doc, "SW_Allies11")[1]["BonusFee"], 0)   # no copied bonus
        lua = missions.objectives_script("sw_allies11", doc, lambda squad: ["Nk1", "Nk2"])
        self.assertIn("{ kind = 'goto', name = 'foundry1', key = 'sw.allies11.obj.foundry1', zone = 'bridge_zone' }", lua)
        marked = missions.objectives_script("sw_allies11", doc, lambda squad: ["Nk1"], (), lambda z: [1, 2.5, -3])
        self.assertIn("zone = 'bridge_zone', x = 1.00, y = 2.50, z = -3.00 }", marked)
        self.assertIn("Objective_SetTargetVector(o.name, o.zone, o.text, sTargetType, 'location',", marked)
        self.assertIn("return 'PRI_OBJ_', 1, 'OBJECTIVE_TYPE_PRIMARY', 'TARGET_TYPE_OBJECTIVE_PRIMARY'", marked)
        unmarked = dict(doc, objectives=[dict(doc["objectives"][0], marker=False)])
        self.assertNotIn("x = 1.00", missions.objectives_script("sw_allies11", unmarked, lambda squad: [], (), lambda z: [1, 2.5, -3]))
        self.assertIn("targets = { 'Nk1', 'Nk2' }", lua)
        self.assertIn("Event_ActorInBoundary('foundry_Arrived', 'b', 'player0', o.zone, true)", lua)
        self.assertIn("mission_MissionComplete()", lua)
        self.assertNotIn("#", lua.split("\n", 1)[1])          # Lua 5.0: table.getn, no # operator
        started = missions.objectives_script("sw_allies11", {**doc, "start": {"position": [10, 20.5, -30], "heading": 90}},
                                             lambda squad: ["Nk1"])
        self.assertIn("Actor_SetPosition('player0', 10.00, 20.50, -30.00)", started)
        self.assertIn("Actor_SetYaw('player0', 90.0)   -- heading 90", started)   # the player's yaw: 180 - heading (missions.player_yaw)
        for bad in ([], [{"type": "fly"}], [{"type": "goto"}], [{"type": "destroy"}],
                    [{"type": "goto", "zone": "z", "bonus": 5000}]):        # only a bonus objective: nothing to complete
            with self.assertRaises(ValueError):
                missions.objectives_script("sw_allies11", {"objectives": bad}, lambda squad: [])

    def test_bonus_objectives(self):
        # A bonus objective runs from the start beside the main ones and pays its
        # reward on completion with the flat bonus; open ones fail at the end.
        doc = {"ini": {"BonusFee": 10000},
               "objectives": [{"type": "goto", "text": "Reach the bridge", "zone": "bridge_zone"},
                              {"type": "destroy", "text": "Kill the officers", "squad": "Officers", "bonus": 25000},
                              {"type": "goto", "text": "Scout the hill", "zone": "hill", "bonus": "5000"}]}
        self.assertEqual(missions.bonus_fee(doc), 40000)
        self.assertEqual(missions.text_plan("sw_allies11", doc, "SW_Allies11")[1]["BonusFee"], 40000)
        lua = missions.objectives_script("sw_allies11", doc, lambda squad: ["Off1"])
        main = lua[lua.index("tFoundryObjectives = {"):lua.index("tFoundryBonus = {")]
        bonus = lua[lua.index("tFoundryBonus = {"):lua.index("tFoundryActive")]
        self.assertIn("name = 'foundry1'", main)
        self.assertNotIn("foundry2", main)
        self.assertIn("{ kind = 'destroy', name = 'foundry2', key = 'sw.allies11.obj.foundry2', bonus = 25000, "
                      "targets = { 'Off1' } }", bonus)
        self.assertIn("name = 'foundry3', key = 'sw.allies11.obj.foundry3', bonus = 5000, zone = 'hill'", bonus)
        self.assertIn("iFoundryFlatBonus = 10000", lua)
        # 0.533: held for the first main objective's popup
        self.assertIn("if not o.reveal then\nif not tFoundryHeld then tFoundryHeld = {} end\ntable.insert(tFoundryHeld, o)", lua)
        self.assertIn("if tFoundryHeld and not o.bonus then foundry_HeldBonus(", lua)
        self.assertIn("'BON_OBJ_', 2, 'OBJECTIVE_TYPE_SECONDARY', 'TARGET_TYPE_OBJECTIVE_SECONDARY'", lua)
        self.assertIn("sType = 'BON_OBJ_FAIL'", lua)
        self.assertIn("Utility_WriteMissionData( { fBonusFee = iFoundryFlatBonus + iFoundryEarned } )", lua)
        self.assertIn("if tFoundryActive[o.name] and not o.done then", lua)   # never shown: not failed
        self.assertNotIn("#", lua.split("\n", 1)[1])

    def test_escort_and_fail(self):
        doc = {"objectives": [{"type": "escort", "text": "Bring the pilots home", "squad": "Pilots", "zone": "lz"},
                              {"type": "goto", "text": "Leave", "zone": "out"}],
               "fail": [{"type": "dies", "squad": "Medic", "text": "The medic died."},
                        {"type": "timer", "seconds": 300, "until": "done:1"},
                        {"type": "leave", "zone": "valley"}]}
        members = {"Pilots": ["P1", "P2"], "Medic": ["Doc"]}
        lua = missions.objectives_script("sw_allies11", doc, lambda squad: members[squad], (), lambda z: [1, 2, 3])
        self.assertIn("{ kind = 'escort', name = 'foundry1', key = 'sw.allies11.obj.foundry1', targets = { 'P1', 'P2' }, "
                      "zone = 'lz', x = 1.00, y = 2.00, z = 3.00, lost = 'sw.allies11.obj.foundry1.lost', pace = 'match' }", lua)
        self.assertIn("Ai_CommandDefault(a, 'Follow', 'player0', 'medPri')", lua)
        self.assertIn("{ kind = 'dies', reason = 'sw.allies11.fail.foundry1', cb = 'foundry_Failed1', targets = { 'Doc' } }", lua)
        self.assertIn("{ kind = 'timer', reason = 'sw.allies11.fail.foundry2', cb = 'foundry_Failed2', seconds = 300, leg = 'start->done:1', untilObj = 'foundry1' }", lua)
        self.assertIn("{ kind = 'leave', reason = 'sw.allies11.fail.foundry3', cb = 'foundry_Failed3', zone = 'valley' }", lua)
        self.assertIn("Utility_LoadUtilityScript('hud')", lua)
        self.assertIn("HUD_AddTrayDisplay{ { DisplayClock = true", lua)
        self.assertIn("function foundry_TimeUp(hDisplay, eState)\nif eState ~= HUD.STATE.LIMIT then return end", lua)
        self.assertIn("Event_ActorInBoundary('foundry_Left', 'b', 'player0', f.zone, false)", lua)
        self.assertIn("sReasonForFailure = sReason\nmission_MissionFailure()", lua)
        self.assertIn("foundry_EndFail(o.name)", lua)
        self.assertNotIn("#", lua.split("\n", 1)[1])
        strings, _, _ = missions.text_plan("sw_allies11", doc, "SW_Allies11")
        self.assertEqual(strings["sw.allies11.fail.foundry1"], "The medic died.")
        self.assertEqual(strings["sw.allies11.fail.foundry2"], "You ran out of time.")
        self.assertEqual(strings["sw.allies11.obj.foundry1.lost"], "Everyone you were escorting was killed.")
        for bad in ([{"type": "boom"}], [{"type": "timer"}], [{"type": "leave"}], [{"type": "dies"}],
                    [{"type": "timer", "seconds": 5, "until": "done:7"}]):
            with self.assertRaises(ValueError):
                missions.objectives_script("sw_allies11", dict(doc, fail=bad), lambda squad: members[squad])
        with self.assertRaises(ValueError):          # an escort needs somewhere to go
            missions.objectives_script("sw_allies11", {"objectives": [{"type": "escort", "squad": "Pilots"}]},
                                       lambda squad: members[squad])

    def test_radio_lines(self):
        doc = {"objectives": [{"type": "goto", "text": "A", "zone": "a"}, {"type": "goto", "text": "B", "zone": "b"}],
               "radio": [{"when": "start", "sound": "fio.S10START", "text": "Foundry here."},
                         {"when": "done:2", "sound": "fio.S10DONE"},
                         {"when": "zone:hill", "text": "Watch the ridge."}]}
        lua = missions.objectives_script("sw_allies11", doc, lambda squad: [])
        self.assertIn("{ when = 'start', sound = 'fio.S10START' }", lua)
        self.assertIn("{ when = 'done', after = 'foundry2', sound = 'fio.S10DONE' }", lua)
        self.assertIn("{ when = 'zone', zone = 'hill', text = 'sw.allies11.radio.foundry3', cue = 'fsnobody.sw_allies11_r3', secs = 2.5 }", lua)
        self.assertIn("Utility_LoadUtilityScript('util_banter')", lua)
        self.assertIn("banter_Add{ r.sound, prePad = 3.5, callback = foundry_RadioDone }", lua)
        self.assertIn("foundry_Radio('start')", lua)
        self.assertIn("foundry_Radio('done', o.name)", lua)
        # the contract completes after the last voiced line
        self.assertNotIn("bFoundryFinishing = true return", lua)   # 0.492: completes at once
        self.assertIn("they play over the completion", lua)
        self.assertNotIn("#", lua.split("\n", 1)[1])
        strings, _, _ = missions.text_plan("sw_allies11", doc, "SW_Allies11")
        self.assertEqual(strings["vo.fio.S10START"], "Foundry here.")
        self.assertEqual(strings["sw.allies11.radio.foundry3"], "Watch the ridge.")
        self.assertNotIn("vo.fio.S10DONE", strings)          # a retail line keeps its own subtitle
        for bad in ({"when": "done:5", "text": "x"}, {"when": "start"}, {"when": "start", "sound": "no-bank"}):
            with self.assertRaises(ValueError):
                missions.objectives_script("sw_allies11", dict(doc, radio=[bad]), lambda squad: [])

    def test_radio_line_said_by_someone_there(self):
        """0.616: "from": a fighter says it, heard where they stand; the radio if they're gone."""
        doc = {"objectives": [{"type": "goto", "text": "A", "zone": "a"}],
               "radio": [{"when": "start", "sound": "kan.gzh1", "text": "Move!", "from": "sw_china20_cell1"}]}
        lua = missions.objectives_script("sw_china20", doc, lambda squad: [])
        self.assertIn("sound = 'kan.gzh1', from = 'sw_china20_cell1' }", lua)
        self.assertIn("Audio_PlayVoiceoverCB(r.sound, 'foundry_RadioDone', r.from)", lua)
        for bad in ({"when": "start", "text": "x", "from": "a"}, {"when": "start", "sound": "kan.x", "from": 3}):
            with self.assertRaises(ValueError):
                missions.objectives_script("sw_china20", dict(doc, radio=[bad]), lambda squad: [])

    def test_radio_speakers_and_staged_lines(self):
        doc = {"objectives": [{"type": "goto", "text": "A", "zone": "a"}],
               "radio": [{"when": "start", "sound": "par.KEDAR01", "speaker": "Gen. Kedar", "text": "Move out."},
                         {"when": "done:1", "speaker": "Gen. Kedar", "text": "Good work."}]}
        strings, _, _ = missions.text_plan("sw_allies11", doc, "SW_Allies11")
        self.assertEqual(strings["interface.subtitlename.par"], "Gen. Kedar :")      # the HUD's name for the bank
        self.assertEqual(strings["vo.par.KEDAR01"], "Move out.")
        self.assertEqual(strings["sw.allies11.radio.foundry2"], "[yellow]Gen. Kedar:[n] Good work.")
        # 0.610: and as a voiced line's subtitle, the name by a bank of the speaker's own
        cue = missions.silent_cue("sw_allies11", 2, "Gen. Kedar")
        bank = cue.split(".")[0]
        self.assertLess(len(bank), 16)                       # (the HUD's buffer for it)
        self.assertEqual(strings[f"vo.{cue}"], "Good work.")
        self.assertEqual(strings[f"interface.subtitlename.{bank}"], "Gen. Kedar :")
        self.assertEqual(missions.silent_cue("sw_sk3", 1, "Gen. Kedar").split(".")[0], bank)
        clash = dict(doc, radio=doc["radio"] + [{"when": "start", "sound": "par.X2", "speaker": "Abu Salem", "text": "x"}])
        with self.assertRaises(ValueError):
            missions.text_plan("sw_allies11", clash, "SW_Allies11")
        rows = missions._lines("t", [{"text": "Sit.", "sound": "par.K2", "actor": "idf_kedar", "anims": ["a_one", "a_two"]},
                                     {"text": "Go.", "seconds": 4, "actor": "idf_kedar", "anim": "a_one"}])
        self.assertIn("actor = 'idf_kedar', anims = { 'a_one', 'a_two' }", rows)
        self.assertIn("seconds = 4, fixed = true, actor = 'idf_kedar', anims = { 'a_one' }", rows)
        self.assertEqual(missions.line_clips({"idf": {"greeting": rows}}), ["a_one", "a_two"])   # for the load list
        for bad in ({"text": "x", "anim": "a"}, {"text": "x", "actor": "a b"}, {"text": "x", "actor": "a", "anim": "b", "anims": ["c"]}):
            with self.assertRaises(ValueError):
                missions._lines("t", [bad])

    def test_on_foot(self):
        # 0.428: defend's clock only while they're all on foot; escort riders don't count
        doc = {"objectives": [{"type": "defend", "text": "Film", "targets": ["rep"], "seconds": 45, "on_foot": True,
                               "foot_text": "Get the crew out of the car"},
                              {"type": "escort", "text": "Walk", "targets": ["rep"], "zone": "st", "on_foot": True}]}
        lua = missions.objectives_script("sw_sk20", doc, lambda squad: [], (), lambda z: [1, 2, 3])
        self.assertIn("keep = 1, lost = 'sw.sk20.obj.foundry1.lost', foot = true, foottext = 'sw.sk20.obj.foundry1.foot' }", lua)
        self.assertIn("lost = 'sw.sk20.obj.foundry2.lost', pace = 'match', foot = true }", lua)
        self.assertIn("function foundry_FootTick()", lua)
        self.assertIn("if o.foot and Ai_IsPassenger(aActor) then return end", lua)
        strings, _, _ = missions.text_plan("sw_sk20", doc, "SW_SK20")
        self.assertEqual(strings["sw.sk20.obj.foundry1.foot"], "Get the crew out of the car")
        self.assertNotIn("sw.sk20.obj.foundry2.foot", strings)
        for bad in ({"type": "goto", "text": "x", "zone": "st", "on_foot": True},
                    dict(doc["objectives"][0], on_foot="yes")):
            with self.assertRaises(ValueError):
                missions.objectives_script("sw_sk20", {"objectives": [bad]}, lambda squad: [], (), lambda z: [1, 2, 3])

    def test_deliver_and_destroy_objects(self):
        doc = {"objectives": [{"type": "destroy", "text": "Blow up the depot", "targets": ["fuel_depot", "radar_copy1"]},
                              {"type": "deliver", "text": "Bring the truck", "vehicle": "foundry_truck", "zone": "dropoff"}]}
        lua = missions.objectives_script("sw_allies11", doc, lambda squad: [], (), lambda z: [1, 2, 3])
        self.assertIn("targets = { 'fuel_depot', 'radar_copy1' } }", lua)          # no squad needed
        self.assertIn("{ kind = 'deliver', name = 'foundry2', key = 'sw.allies11.obj.foundry2', vehicle = 'foundry_truck', "
                      "zone = 'dropoff', x = 1.00, y = 2.00, z = 3.00, lost = 'sw.allies11.obj.foundry2.lost' }", lua)
        # 0.427: no objective text over what it marks unless "label": true
        self.assertIn("Objective_SetTargetActor(o.name, o.vehicle, foundry_Caption(o, o.text), sTargetType, 'blip', "
                      "true, true, true)", lua)
        self.assertIn("Objective_SetTargetActor(sName, aActor, sCap or '', sTargetType, 'blip', true, true, true)", lua)
        self.assertIn("function foundry_Caption(o, s)\nif o.label then return s end\nreturn ''\nend", lua)
        self.assertNotIn("label = true", lua)
        labelled = dict(doc, objectives=[doc["objectives"][0], dict(doc["objectives"][1], label=True)])
        self.assertIn("lost = 'sw.allies11.obj.foundry2.lost', label = true }",
                      missions.objectives_script("sw_allies11", labelled, lambda squad: [], (), lambda z: [1, 2, 3]))
        with self.assertRaises(ValueError):
            missions.objectives_script("sw_allies11", dict(doc, objectives=[dict(doc["objectives"][1], label="yes")]),
                                       lambda squad: [], (), lambda z: [1, 2, 3])
        self.assertIn("Event_ActorInBoundary('foundry_Delivered', 'b', o.vehicle, o.zone, true)", lua)
        self.assertIn("if not w.done then foundry_ObjLost(w, foundry_TargetName(w, id) .. ' destroyed') return end", lua)
        self.assertNotIn("#", lua.split("\n", 1)[1])
        strings, _, _ = missions.text_plan("sw_allies11", doc, "SW_Allies11")
        self.assertEqual(strings["sw.allies11.obj.foundry2.lost"], "The vehicle was destroyed.")
        for bad in ({"type": "deliver", "zone": "z"}, {"type": "deliver", "vehicle": "v"}):
            with self.assertRaises(ValueError):
                missions.objectives_script("sw_allies11", {"objectives": [bad]}, lambda squad: [])

    def test_subdue_and_hold(self):
        doc = {"objectives": [{"type": "subdue", "text": "Take the general alive", "targets": ["nk_general"]},
                              {"type": "hold", "text": "Hold the bridge", "zone": "bridge", "seconds": 90},
                              {"type": "subdue", "text": "And his aide", "targets": ["aide"], "bonus": 5000}]}
        lua = missions.objectives_script("sw_allies11", doc, lambda squad: [], (), lambda z: [1, 2, 3])
        self.assertIn("targets = { 'nk_general' }, lost = 'sw.allies11.obj.foundry1.lost' }", lua)
        self.assertIn("mission_ObjectiveSubdue{ callbackFunc = fDown, killCallbackFunc = foundry_TargetKilled,", lua)
        self.assertIn("{ kind = 'hold', name = 'foundry2', key = 'sw.allies11.obj.foundry2', zone = 'bridge', "
                      "x = 1.00, y = 2.00, z = 3.00, seconds = 90 }", lua)
        self.assertIn("Event_ActorInBoundary('foundry_HoldOut', 'b', 'player0', o.zone, false)", lua)
        self.assertIn("fCallback = foundry_HoldDone", lua)
        # the HUD clock calls back at half time, a quarter and the end: only the end counts
        self.assertIn("function foundry_HoldDone(hDisplay, eState)\nif eState ~= HUD.STATE.LIMIT then return end", lua)
        # a killed bonus target loses the bonus; a main one fails the mission
        self.assertIn("foundry_ObjLost(o, tostring(sActor) .. ' killed, not subdued')", lua)
        self.assertIn("if not o.bonus then foundry_Fail(sFail or o.lost) return end", lua)
        self.assertIn("util_ObjMsgPrint{ sMsg = o.text, sType = 'BON_OBJ_FAIL'", lua)
        self.assertNotIn("#", lua.split("\n", 1)[1])
        strings, _, _ = missions.text_plan("sw_allies11", doc, "SW_Allies11")
        self.assertEqual(strings["sw.allies11.obj.foundry1.lost"], "The target was killed.")
        for bad in ({"type": "hold", "zone": "z"}, {"type": "hold", "seconds": 5}, {"type": "subdue"}):
            with self.assertRaises(ValueError):
                missions.objectives_script("sw_allies11", {"objectives": [bad]}, lambda squad: [])

    def test_defend_collect_and_escapes(self):
        from mercfoundry import luacheck
        doc = {"objectives": [{"type": "defend", "text": "Keep them alive", "squad": "Doctors", "seconds": 120, "need": 1},
                              {"type": "collect", "text": "Grab the cases", "targets": ["case1", "case2", "case3"], "need": 2},
                              {"type": "destroy", "text": "Stop him", "targets": ["runner"]}],
               "fail": [{"type": "escapes", "targets": ["runner"], "zone": "border"}]}
        lua = missions.objectives_script("sw_allies11", doc, lambda squad: ["Doc1", "Doc2"], (), lambda z: [1, 2, 3])
        self.assertEqual(luacheck.check(lua), [])
        self.assertIn("{ kind = 'defend', name = 'foundry1', key = 'sw.allies11.obj.foundry1', targets = { 'Doc1', 'Doc2' }, "
                      "seconds = 120, keep = 1, lost = 'sw.allies11.obj.foundry1.lost' }", lua)
        self.assertIn("targets = { 'case1', 'case2', 'case3' }, need = 2 }", lua)
        self.assertIn("targets = { 'runner' }, zone = 'border'", lua)
        self.assertIn("for j, a in ipairs(f.targets) do Event_ActorInBoundary(f.ecb, 'b', a, f.zone, true) end", lua)
        self.assertIn("elseif w.kind == 'defend' then foundry_DefendLost(w)", lua)
        self.assertIn("function foundry_DefendDone(hDisplay, eState)\nif eState ~= HUD.STATE.LIMIT or bFoundryOver then return end", lua)
        # several at once: each clock finds its own objective
        self.assertIn("if o.kind == 'defend' and not o.done and o.hud == hDisplay then", lua)
        self.assertNotIn("tFoundryDefending", lua)
        self.assertIn("not Utility_DoesActorExist(a)", lua)
        self.assertNotIn("#", lua.split("\n", 1)[1])
        strings, _, _ = missions.text_plan("sw_allies11", doc, "SW_Allies11")
        self.assertEqual(strings["sw.allies11.obj.foundry1.lost"], "What you had to defend was destroyed.")
        for bad in ([{"type": "defend", "targets": ["a"]}],                     # no clock
                    [{"type": "defend", "seconds": 9}],                        # nothing to defend
                    [{"type": "collect"}],
                    [{"type": "collect", "targets": ["a"], "need": 2}]):
            with self.assertRaises(ValueError):
                missions.objectives_script("sw_allies11", {"objectives": bad}, lambda squad: [])
        for bad in ({"type": "escapes", "zone": "z"}, {"type": "escapes", "targets": ["a"]}):
            with self.assertRaises(ValueError):
                missions.objectives_script("sw_allies11", {"objectives": [{"type": "goto", "zone": "z"}], "fail": [bad]},
                                           lambda squad: [], (), lambda z: [1, 2, 3])

    def test_kill_and_near(self):
        from mercfoundry import luacheck
        members = {"camp:Runner": ["Run1"], "camp:Guards": ["G1", "G2"]}
        doc = {"objectives": [{"type": "kill", "text": "Kill 10 soldiers", "kinds": ["NK_Hum_Soldier", "nk_hum_heavy"],
                               "need": 10},
                              {"type": "destroy", "text": "Catch him", "squad": "camp:Runner"}],
               "orders": [{"when": "near:25:camp:Runner", "squad": "camp:Runner", "do": "path", "to": "escape"}],
               "radio": [{"when": "near:25:camp:Runner", "text": "He's running!"}],
               "fail": [{"type": "escapes", "squad": "camp:Runner", "zone": "out", "from": "near:25:camp:Runner"}]}
        lua = missions.objectives_script("sw_allies11", doc, lambda squad: members[squad], (), lambda z: [1, 2, 3])
        self.assertEqual(luacheck.check(lua), [])
        self.assertIn("kinds = { 'nk_hum_soldier', 'nk_hum_heavy' }, need = 10 }", lua)
        self.assertIn("Event_OdfHitPointsLessThan('foundry_KindDown', 'b', k, 1, true)", lua)
        # one watch for the moment, shared by the order, the radio line and the fail condition
        self.assertIn("{ kind = 'near', key = '25:camp:Runner', metres = 25, cb = 'foundry_Near1', "
                      "members = foundry_Sub({  }, { { 'camp', 'Runner', { 'Run1' } } }), rk = 'camp:Runner' }", lua)
        self.assertEqual(lua.count("foundry_Near2"), 0)
        self.assertIn("function foundry_Near1() foundry_NearHit(1) end", lua)
        self.assertIn("Event_ActorToActorProximity(n.cb, 'b', a, 'player0', n.metres, true)", lua)
        self.assertIn("when = 'near', after = '25:camp:Runner', act = 'path'", lua)
        self.assertIn("from = 'near', after = '25:camp:Runner'", lua)
        self.assertNotIn("#", lua.split("\n", 1)[1])
        for bad in ({"type": "kill", "kinds": ["x"]}, {"type": "kill", "need": 3}):
            with self.assertRaises(ValueError):
                missions.objectives_script("sw_allies11", {"objectives": [bad]}, lambda squad: [])
        for bad in ("near:camp:Runner", "near:0:camp:Runner", "near:5:Runner"):
            with self.assertRaises(ValueError):
                missions.objectives_script("sw_allies11", {"objectives": [{"type": "goto", "zone": "z"}],
                                                           "radio": [{"when": bad, "text": "x"}]},
                                           lambda squad: members.get(squad, []))

    def test_check_mission(self):
        # The editor's Check: the build's checks on a saved mission.
        import json, tempfile
        from pathlib import Path
        from mercfoundry.modbuild import check_mission
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "missions").mkdir()
            (root / "encounters").mkdir()
            (root / "encounters" / "sw_allies11.json").write_text(json.dumps({
                "map": "SW", "boundaries": {"bridge": {"points": [[0, 0, 0], [10, 0, 0], [10, 0, 10]]}},
                "encounters": [{"name": "camp", "points": {"A": [[0, 0, 0]]},
                                "squads": [{"name": "Guards", "points": ["A"], "members": [{"name": "G1"}]}]}]}))
            mission = root / "missions" / "sw_allies11.json"
            mission.write_text(json.dumps({"objectives": [{"type": "goto", "text": "Go", "zone": "bridge"},
                                                          {"type": "destroy", "text": "Kill", "squad": "camp:Guards"}]}))
            self.assertEqual(check_mission(root, "sw_allies11")["problems"], [])
            mission.write_text(json.dumps({"objectives": [{"type": "goto", "text": "Go", "zone": "nowhere"},
                                                          {"type": "destroy", "text": "Kill"}]}))
            self.assertEqual(check_mission(root, "sw_allies11")["problems"], ["not finished: objective 2"])
            mission.write_text(json.dumps({"objectives": [{"type": "goto", "text": "Go", "zone": "nowhere"}]}))
            problems = check_mission(root, "sw_allies11")["problems"]
            self.assertTrue(any("zone 'nowhere'" in p for p in problems), problems)
            self.assertIn("save it first", check_mission(root, "sw_allies12")["problems"][0])

    def test_use_object(self):
        doc = {"objectives": [{"type": "use", "text": "Plant the charge", "prompt": "Plant charge", "targets": ["fuel_tank"]}]}
        lua = missions.objectives_script("sw_allies11", doc, lambda squad: [])
        self.assertIn("targets = { 'fuel_tank' }, lost = 'sw.allies11.obj.foundry1.lost', act = 'sw.allies11.act.foundry1', tough = true }", lua)
        self.assertIn("if o.tough then for j, a in ipairs(o.targets) do if Utility_DoesActorExist(a) then Actor_SetInvincible(a, true)", lua)
        doc2 = {"objectives": [dict(doc["objectives"][0], breakable=True)]}
        self.assertNotIn("tough = true", missions.objectives_script("sw_allies11", doc2, lambda squad: []))
        self.assertIn("mission_ObjectiveAction{ callbackFunc = foundry_TargetDown, killCallbackFunc = foundry_TargetKilled,", lua)
        self.assertIn("actionCaption = o.act,", lua)
        strings, _, _ = missions.text_plan("sw_allies11", doc, "SW_Allies11")
        self.assertEqual(strings["sw.allies11.act.foundry1"], "Plant charge")
        self.assertEqual(strings["sw.allies11.obj.foundry1.lost"], "What you had to use was destroyed.")
        with self.assertRaises(ValueError):
            missions.objectives_script("sw_allies11", {"objectives": [{"type": "use", "prompt": "x"}]}, lambda squad: [])

    def test_verify_a_deck_card(self):
        doc = {"objectives": [{"type": "verify", "text": "Verify the Jack", "targets": ["newmap_jack"], "blip": "clubs",
                               "card": "J", "suit": "clubs", "bounty": 200000}]}
        lua = missions.objectives_script("sw_mafia21", doc, lambda squad: [])
        self.assertIn("suit = 'clubs', rank = 11, cardpay = 200000", lua)
        self.assertIn("if o.rank then foundry_CardVerified(o, bKilled) end", lua)
        self.assertIn("Desktop_BeginVerify('foundry_CardPay', c.suit, c.rank, c.state, FALSE)", lua)
        self.assertIn("Utility_WriteStringToScribbleMemory('foundry_deck_' .. m .. '_' .. key, state)", lua)
        # the suit's intel meter fills from face cards too, as retail's
        self.assertIn("if foundry_DeckMeter then foundry_DeckMeter(o.suit) end", lua)
        from mercfoundry import luacheck
        self.assertEqual(luacheck.check(lua), [])
        for bad in ({"card": "Z", "suit": "clubs"}, {"card": "J"}, {"card": "J", "suit": "clubs", "bounty": "lots"}):
            with self.assertRaises(ValueError):
                missions.objectives_script("sw_mafia21", {"objectives": [dict(doc["objectives"][0], **bad)
                                                                       if "suit" in bad else
                                                                       {k: v for k, v in dict(doc["objectives"][0], **bad).items() if k != "suit"}]},
                                           lambda squad: [])

    def test_contract_requires_cards(self):
        doc = {"title": "The Shadow", "map": "newmap", "contact": {"interior": "allies"},
               "requires_cards": {"suit": "clubs", "cards": ["J", "Q", "K"]}}
        c, _ = missions.contract("sw_allies22", doc, "t", "d")
        self.assertEqual(c["requires_cards"], ["clubs11", "clubs12", "clubs13"])
        lua = missions.contracts_script([c])
        self.assertIn("cards = { 'clubs11', 'clubs12', 'clubs13' }", lua)
        self.assertIn("s = Utility_ReadStringFromScribbleMemory('foundry_deck_' .. c.map .. '_' .. k .. 'status')", lua)
        from mercfoundry import luacheck
        self.assertEqual(luacheck.check(lua), [])
        with self.assertRaises(ValueError):
            missions.contract("sw_allies22", dict(doc, requires_cards={"suit": "clubs", "cards": ["X"]}), "t", "d")

    def test_return_to(self):
        from mercfoundry import luacheck
        doc = {"title": "The Shadow", "map": "newmap", "contact": {"interior": "allies", "briefing": ["Go."]},
               "return_to": "allies"}
        c, _ = missions.contract("sw_allies21", doc, "t", "d")
        spot, _ = missions.contract("sw_allies23", dict(doc, return_to={"position": [1, 2, 3], "heading": 90}), "t", "d")
        lua = missions.contracts_script([c, spot])
        self.assertEqual(luacheck.check(lua), [])
        self.assertIn("back = 'loc_hq-allies-respawn'", lua)
        self.assertIn("back = { 1.00, 2.00, 3.00, 90.0 }", lua)      # the player's yaw for heading 90
        ret = lua[lua.index("function foundry_ReturnFromContract()"):]
        self.assertIn("Event_RelativeTimer('foundry_BackOut', 'b', 5.0)", ret)
        self.assertIn("Mission_SetupPlayerRespawn(b)", lua)
        # the return under way is marked until the player is back (a map
        # store's unlocks wait for it: an ace's notices came before the trip)
        self.assertIn("bFoundryReturning = 1 Event_RelativeTimer('foundry_BackOut'", ret)
        self.assertIn("function foundry_BackIn() Cinematic_FadeIn(0.5) bFoundryReturning = nil end", lua)
        from mercfoundry import shop, luarun
        its = [{"weapon": "template_support_newmap_hermes", "unlock": ("after", "sw_allies21")}]
        unlocked = []
        it = luarun.Interpreter()
        it.globals["Utility_ReadNumberFromScribbleMemory"] = lambda k, *_: [1 if k.startswith("foundry_done_") else None]
        it.globals["Utility_WriteNumberToScribbleMemory"] = lambda *a: None
        it.globals["Event_RelativeTimer"] = lambda *a: None
        it.globals["Shop_UnlockItem"] = lambda t, *_: unlocked.append(t)
        it.run(shop.lua("foundry_newmap_", "newmap", its), "shop")
        it.globals["bFoundryReturning"] = 1
        it.call("foundry_newmap_ShopUnlocks")
        self.assertEqual(unlocked, [])                                   # held while the return is under way
        it.globals["bFoundryReturning"] = None
        it.call("foundry_newmap_ShopUnlocks")
        self.assertEqual(unlocked, ["template_support_newmap_hermes"])     # then unlocked
        for bad in ("nk", {"position": [1, 2]}, 5):
            with self.assertRaises(ValueError):
                missions.contract("sw_allies21", dict(doc, return_to=bad), "t", "d")
        self.assertIsNone(missions.contract("sw_allies21", dict(doc, return_to=None), "t", "d")[0]["return_to"])

    def test_closes_after(self):
        from mercfoundry import luacheck
        doc = {"title": "Clubs one", "map": "newmap", "contact": {"interior": "allies", "briefing": ["Go."]},
               "closes_after": "sw_allies21"}
        c, _ = missions.contract("sw_allies20", doc, "t", "d")
        self.assertEqual(c["closes_after"], ["sw_allies21"])
        lua = missions.contracts_script([c])
        self.assertEqual(luacheck.check(lua), [])
        self.assertIn("closes = { 'sw_allies21' }", lua)
        unlocked = lua[lua.index("function foundry_Unlocked(c)"):]
        self.assertLess(unlocked.index("if c.closes then"), unlocked.index("if c.requires then"))
        with self.assertRaises(ValueError):
            missions.contract("sw_allies20", dict(doc, closes_after=[3]), "t", "d")

    def test_placed_giver_into_the_hq_room(self):
        from mercfoundry import luacheck
        doc = {"title": "The Shadow", "map": "newmap", "contact": {
            "interior": "allies", "position": [10, 2, 30], "marker": "none", "name": "Ace Contract",
            "briefing": ["Find him."]}}
        c, _ = missions.contract("sw_allies21", doc, "t", "d")
        self.assertEqual((c["interior"], c["map"], c["target_type"]), ("allies", "newmap", None))
        lua = missions.contracts_script([c])
        self.assertEqual(luacheck.check(lua), [])
        use = lua[lua.index("function foundry_Use_sw_allies21()"):]
        use = use[:use.index("\nend")]
        self.assertIn("foundry_newmap_HqEnterFor('allies', 'sw_allies21', 'foundry_contact_sw_allies21')", use)
        self.assertNotIn("QuestionBox", use)
        self.assertIn("if c.interior and not c.px then", lua)
        room = missions.interiors_lua("foundry_newmap_", {})
        self.assertIn("function foundry_newmap_HqEnterFor(f, id, giver)", room)
        self.assertIn("local bMine = (foundry_newmap_HqOnly and c.id == foundry_newmap_HqOnly) or "
                      "(not foundry_newmap_HqOnly and not c.px)", room)

    def test_card_man_appears_with_his_objective(self):
        from mercfoundry import luacheck
        doc = {"objectives": [{"type": "goto", "text": "Go", "zone": "z1"},
                              {"type": "verify", "text": "Verify the Jack", "targets": ["newmap_card_clubs11"],
                               "card": "J", "suit": "clubs"}],
               "waves": [{"when": "starts:2", "objects": ["newmap_card_clubs11"]},
                         {"when": "starts:2", "squad": "enc:Runner"}],
               "fail": [{"type": "escapes", "squad": "enc:Runner", "zone": "away"}]}
        lua = missions.objectives_script("sw_mafia21", doc, lambda squad: ["runner1"])
        self.assertEqual(luacheck.check(lua), [])
        self.assertIn("tFoundryWaveOf = { ['newmap_card_clubs11'] = 'sw_mafia21_w1', ['runner1'] = 'sw_mafia21_w2' }", lua)
        # the verify objective and the escape fail wait for their wave, then arm
        start = lua[lua.index("function foundry_Start(o)"):]
        self.assertLess(start.index("local sWave = o.targets and foundry_WaitsFor(o.targets)"),
                        start.index("foundry_Waves('starts', o.name)"))
        self.assertIn("if sWave then f.waitFor = sWave", lua)
        up = lua[lua.index("function foundry_WavesUp()"):]
        self.assertIn("foundry_Arm(o)", up[:up.index("\nfunction ")])
        self.assertIn("f.waitFor = nil foundry_ArmFail(f)", up[:up.index("\nfunction ")])
        # the object moves out of the mission's layer into the wave's
        layer = {"map": "newmap", "objects": [{"name": "newmap_card_clubs11", "from": "deck_clubs03"},
                                            {"name": "crate", "from": "x"}],
                 "encounters": [{"name": "enc", "squads": [{"name": "Runner", "members": []}]}]}
        rest, waves = missions.split_waves("sw_mafia21", doc, layer)
        self.assertEqual([o["name"] for o in rest["objects"]], ["crate"])
        self.assertEqual(waves[0], ("sw_mafia21_w1", {"map": "newmap", "objects": [layer["objects"][0]]}))
        with self.assertRaises(ValueError):
            missions.split_waves("sw_mafia21", {"waves": [{"when": "start", "objects": ["nobody"]}]}, layer)

    def test_contract_requires_intel_as_retail_aces(self):
        from mercfoundry import luacheck
        doc = {"title": "The Shadow", "map": "newmap", "contact": {"interior": "allies"}, "requires_intel": "clubs"}
        c, _ = missions.contract("sw_allies22", doc, "t", "d")
        self.assertEqual(c["requires_intel"], ("clubs", 80))              # retail's iTargetIntel
        lua = missions.contracts_script([c])
        self.assertEqual(luacheck.check(lua), [])
        self.assertIn("intel = { suit = 'clubs', mark = 80 }", lua)
        self.assertIn("if c.intel and foundry_Intel(c.intel.suit, c.map) < c.intel.mark then return false end", lua)
        # counted as retail's gameflow_GetIntelTotal, from the map's own deck when it isn't shown
        meter = lua[lua.index("function foundry_Intel(suit, m)"):]
        self.assertIn("if rank <= 10 then total = total + rank elseif rank < 14 then total = total + 30 end", meter)
        self.assertIn("pre = 'foundry_deck_' .. m .. '_'", meter)
        c, _ = missions.contract("sw_allies24", dict(doc, requires_intel={"suit": "spades", "mark": 60}), "t", "d")
        self.assertEqual(c["requires_intel"], ("spades", 60))
        # a contract on a retail map puts the game's cards back first (no free roam on the way)
        sw, _ = missions.contract("sw_allies22", {"title": "t", "contact": {"position": [1, 2, 3]}}, "t", "d")
        start = missions.contracts_script([sw])
        start = start[start.index("function foundry_Start_sw_allies22()"):]
        self.assertLess(start.index("foundry_DeckLeave()"), start.index("DebugSkipToMission(f, 22)"))
        for bad in ("cups", {"suit": "clubs", "mark": 0}, {"mark": 80}):
            with self.assertRaises(ValueError):
                missions.contract("sw_allies22", dict(doc, requires_intel=bad), "t", "d")

    def test_verify_target(self):
        doc = {"ini": {"BonusFee": 1000},
               "objectives": [{"type": "verify", "text": "Verify the general", "squad": "Brass", "targets": ["nk_general"],
                               "blip": "spades", "alive": 20000}]}
        lua = missions.objectives_script("sw_allies11", doc, lambda squad: ["aide"])
        self.assertIn("targets = { 'nk_general', 'aide' }, blip = 'spades', alive = 20000 }", lua)
        self.assertIn("mission_ObjectiveVerify{ callbackFunc = foundry_Verified, objectiveName = o.name .. 'v' .. j,", lua)
        self.assertIn("Utility_LoadUtilityScript('mission_objectiveverify')", lua)
        self.assertIn("bFoundryPays = true", lua)
        self.assertIn("iFoundryFlatBonus = 1000", lua)
        self.assertEqual(missions.bonus_fee(doc), 21000)          # the most it can pay
        plain = {"objectives": [{"type": "verify", "text": "V", "targets": ["x"]}]}
        lua = missions.objectives_script("sw_allies11", plain, lambda squad: [])
        self.assertIn("blip = 'human' }", lua)
        self.assertIn("bFoundryPays = false", lua)
        for bad in ({"type": "verify", "text": "V"}, {"type": "verify", "targets": ["x"], "blip": "moon"}):
            with self.assertRaises(ValueError):
                missions.objectives_script("sw_allies11", {"objectives": [bad]}, lambda squad: [])

    def test_support(self):
        doc = {"objectives": [{"type": "goto", "text": "A", "zone": "a"}],
               "support": [{"item": "template_support_gunship", "count": 1}, {"item": "template_support_crate_SK"}]}
        lua = missions.objectives_script("sw_allies11", doc, lambda squad: [])
        self.assertIn("tSupport = {              -- support items for the mission", lua)
        self.assertIn("  { 'template_support_gunship', 1 },\n  'template_support_crate_SK'\n}", lua)
        lua = missions.objectives_script("sw_allies11", {"objectives": doc["objectives"]}, lambda squad: [])
        self.assertIn("tSupport = {              -- support items for the mission (retail's: mission.lua adds them, and resets after)\n\n}", lua)
        with self.assertRaises(ValueError):
            missions.objectives_script("sw_allies11", {**doc, "support": [{"item": "gunship"}]}, lambda squad: [])

    def test_mood(self):
        doc = {"objectives": [{"type": "goto", "text": "A", "zone": "a"}], "mood": {"allies": 30, "sk": -10, "mafia": 0}}
        lua = missions.objectives_script("sw_allies11", doc, lambda squad: [])
        self.assertIn("iMissionMoodReward = 30   -- the contract's faction", lua)
        self.assertIn("tFoundryMood = { sk = -10 }", lua)
        self.assertIn("for sFaction, n in pairs(tFoundryMood) do Faction_ModifyRelation(sFaction, HERO_FACTION, n) end\n"
                      "mission_MissionComplete()", lua)
        lua = missions.objectives_script("sw_allies11", {"objectives": doc["objectives"]}, lambda squad: [])
        self.assertNotIn("iMissionMoodReward", lua)
        self.assertIn("tFoundryMood = {  }", lua)
        for bad in ({"nk": 10}, {"sk": 200}, {"sk": "lots"}):
            with self.assertRaises(ValueError):
                missions.objectives_script("sw_allies11", {**doc, "mood": bad}, lambda squad: [])

    def test_alarm_spotted_hostile_extract(self):
        doc = {"objectives": [{"type": "subdue", "text": "Take him", "targets": ["general"], "extract": True}],
               "fail": [{"type": "alarm", "targets": ["alarm1", "alarm2"]},
                        {"type": "spotted", "faction": "sk", "until": "done:1"},
                        {"type": "hostile", "squad": "Guards", "text": "The guards saw through you."}]}
        lua = missions.objectives_script("sw_allies11", doc, lambda squad: ["g1"])
        self.assertIn("lost = 'sw.allies11.obj.foundry1.lost', extract = true }", lua)
        self.assertIn("elseif o.kind == 'subdue' and o.extract then\n-- capture alive and fly them out", lua)
        self.assertIn("mission_ObjectiveExtract{ callbackFunc = foundry_TargetDown,", lua)
        self.assertIn("{ kind = 'alarm', reason = 'sw.allies11.fail.foundry1', cb = 'foundry_Failed1', targets = { 'alarm1', 'alarm2' } }", lua)
        self.assertIn("cb = 'foundry_Failed2', faction = 'sk', untilObj = 'foundry1' }", lua)
        self.assertIn("cb = 'foundry_Failed3', targets = { 'g1' } }", lua)
        self.assertIn("function foundry_Failed3() foundry_FailIf(3) end\n", lua)
        self.assertIn("Event_AlarmUsed(f.cb, 'b', a, true)", lua)
        self.assertIn("Event_ActorSpottedTrespassing(f.cb, 'b', 'player0', f.faction, true)", lua)
        self.assertIn("Event_ActorIsHostileToward(f.cb, 'b', a, 'player0', true)", lua)
        strings, _, _ = missions.text_plan("sw_allies11", doc, "SW_Allies11")
        self.assertEqual(strings["sw.allies11.fail.foundry1"], "The alarm was raised.")
        self.assertEqual(strings["sw.allies11.fail.foundry3"], "The guards saw through you.")
        att = missions.objectives_script("sw_allies11", {"objectives": doc["objectives"],
                                         "fail": [{"type": "attacked", "squad": "Guards"}]}, lambda squad: ["g1"])
        self.assertIn("{ kind = 'attacked', reason = 'sw.allies11.fail.foundry1', cb = 'foundry_Failed1', targets = { 'g1' } }", att)
        self.assertIn("f.since = Foundry_PlayerHit() or 0", att)
        for bad in ({"type": "alarm"}, {"type": "spotted", "faction": "nk"}, {"type": "hostile"}, {"type": "attacked"}):
            with self.assertRaises(ValueError):
                missions.objectives_script("sw_allies11", {"objectives": doc["objectives"], "fail": [bad]}, lambda squad: [])

    def test_subdue_deliver(self):
        doc = {"objectives": [{"type": "subdue", "text": "Take him", "targets": ["officer"], "extract": True,
                               "deliver": "home", "bonus": 30000},
                              {"type": "subdue", "text": "Bring her", "targets": ["clerk"], "deliver": "home"}]}
        lua = missions.objectives_script("sw_sk20", doc, lambda squad: [])
        self.assertIn("extract = true, dzone = 'home', bring = 'sw.sk20.obj.foundry1.bring' }", lua)
        self.assertIn("if o.dzone then fDown = foundry_CaptiveTaken end", lua)
        # 0.404: once he's down, the captive marked again, the zone pointed at
        # (its centre: dx, dy, dz when known) and a line saying where to go
        lua2 = missions.objectives_script("sw_sk20", doc, lambda squad: [], zone_centre=lambda z: (1.0, 2.0, 3.0))
        self.assertIn("dzone = 'home', dx = 1.00, dy = 2.00, dz = 3.00, bring = 'sw.sk20.obj.foundry2.bring' }", lua2)
        self.assertIn("Objective_SetTargetActor(o.name, sActor, foundry_Caption(o, sBring), sTargetType, 'blip', true, true, true)", lua)
        self.assertIn("Objective_SetTargetVector(o.name, o.dzone, sBring, sTargetType, 'location', o.dx, o.dy, o.dz, true, true, false)", lua)
        self.assertIn("util_ObjMsgPrint{ sMsg = sBring, sType = sMsg .. 'UPD_POS', vIdx = iIdx, sObjective = o.name }", lua)
        strings, _, _ = missions.text_plan("sw_sk20", dict(doc, objectives=[doc["objectives"][0], dict(doc["objectives"][1], deliver_text="Bring her to the PA HQ.")]), "SW_SK20")
        self.assertEqual(strings["sw.sk20.obj.foundry1.bring"], missions.BRING_TEXT)
        self.assertEqual(strings["sw.sk20.obj.foundry2.bring"], "Bring her to the PA HQ.")
        self.assertIn("and (Actor_IsSubdued(a) or Ai_IsPassenger(a)) and foundry_InZone(a, o.dzone) then", lua)
        self.assertIn("if o.got[sActor] then return end", lua)
        self.assertIn("if bFoundryOver then return end\nfoundry_DeliverSweep()", lua)
        with self.assertRaises(ValueError):
            missions.objectives_script("sw_sk20", {"objectives": [
                {"type": "subdue", "text": "x", "targets": ["a"], "deliver": ["home"]}]}, lambda squad: [])

    def test_fail_from(self):
        doc = {"objectives": [{"type": "goto", "text": "A", "zone": "a"}, {"type": "goto", "text": "B", "zone": "b"}],
               "fail": [{"type": "timer", "seconds": 120, "from": "starts:2"},
                        {"type": "leave", "zone": "base", "from": "zone:base"},
                        {"type": "spotted", "faction": "sk", "from": "start"}]}
        lua = missions.objectives_script("sw_allies11", doc, lambda squad: [])
        self.assertIn("seconds = 120, leg = 'starts:2->end', from = 'starts', after = 'foundry2' }", lua)
        self.assertIn("zone = 'base', from = 'zone', fzone = 'base' }", lua)
        self.assertIn("cb = 'foundry_Failed3', faction = 'sk' }", lua)          # "start" is the default
        self.assertIn("if not f.from then foundry_ArmFail(f)", lua)
        self.assertIn("foundry_Waves('starts', o.name)\nfoundry_FailsFrom('starts', o.name)", lua)
        self.assertIn("foundry_Waves('done', o.name)\nfoundry_FailsFrom('done', o.name)", lua)
        self.assertIn("if f.armed or f.off or bFoundryOver then return end", lua)
        with self.assertRaises(ValueError):
            missions.objectives_script("sw_allies11", {**doc, "fail": [{"type": "timer", "seconds": 5, "from": "starts:9"}]},
                                       lambda squad: [])

    def test_together(self):
        doc = {"objectives": [{"type": "goto", "text": "A", "zone": "a", "together": True},     # the first: nothing before
                              {"type": "goto", "text": "B", "zone": "b", "together": True},
                              {"type": "goto", "text": "Bonus", "zone": "c", "bonus": 1000, "together": True},
                              {"type": "goto", "text": "D", "zone": "d"}]}
        lua = missions.objectives_script("sw_allies11", doc, lambda squad: [])
        self.assertIn("zone = 'a' }", lua)
        self.assertIn("zone = 'b', together = true }", lua)
        self.assertIn("zone = 'c' }", lua)                                  # a bonus objective isn't in a group
        self.assertIn("while tFoundryObjectives[iFoundryStep + 1] and tFoundryObjectives[iFoundryStep + 1].together do", lua)
        self.assertIn("iFoundryGroupLeft = iFoundryGroupLeft - 1\nif iFoundryGroupLeft <= 0 then foundry_NextObjective() end", lua)

    def test_mission_log(self):
        doc = {"objectives": [{"type": "goto", "text": "A", "zone": "a"}]}
        lua = missions.objectives_script("sw_allies11", doc, lambda squad: [])
        self.assertIn("bFoundryDebug = false", lua)
        self.assertIn("Utility_WriteStringToScribbleMemory('foundry_log', 'sw_allies11: ' .. table.concat(tFoundryLog, ' | '))", lua)
        self.assertIn("if table.getn(tFoundryLog) > 8 then table.remove(tFoundryLog, 1) end", lua)
        # 0.392: each step also in the plugin log (the playtest's plugins.log)
        self.assertIn("if Foundry_Log then Foundry_Log('mission sw_allies11 ' .. line) end", lua)
        # only Lua the game's scripts use: string.len stopped sw_china9's start (its Lua has no string library)
        self.assertNotIn("string.", lua.replace("tostring", ""))
        self.assertIn("if bFoundryDebug then util_ObjMsgPrint{ sMsg = '[sw_allies11] ' .. line, sType = 'GENERAL' } end", lua)
        for step in ("foundry_Note('started')", "foundry_Note('FAILED: ' .. tostring(sReason))",
                     "foundry_Note(o.name .. ' done')", "foundry_Note('fail condition on: ' .. f.kind)"):
            self.assertIn(step, lua)
        self.assertIn("bFoundryDebug = true", missions.objectives_script("sw_allies11", {**doc, "debug": True}, lambda squad: []))
        self.assertIn("function foundry_Log()", missions.contracts_script([]))   # readable after the mission's script has gone

    def test_need(self):
        doc = {"objectives": [{"type": "destroy", "text": "Kill ten", "squad": "camp:Guards", "need": 2},
                              {"type": "escort", "text": "Bring them", "squad": "camp:Guards", "zone": "lz", "need": "2"},
                              {"type": "destroy", "text": "All", "squad": "camp:Guards", "need": 3}]}
        lua = missions.objectives_script("sw_allies11", doc, lambda squad: ["g1", "g2", "g3"])
        self.assertIn("targets = foundry_Sub({  }, { { 'camp', 'Guards', { 'g1', 'g2', 'g3' } } }), need = 2 }", lua)
        self.assertIn("targets = { 'g1', 'g2', 'g3' }, need = 2, zone = 'lz'", lua)
        self.assertIn("key = 'sw.allies11.obj.foundry3', targets = foundry_Sub({  }, { { 'camp', 'Guards', { 'g1', 'g2', 'g3' } } }) }", lua)    # 3 of 3: all
        self.assertIn("local iAll = foundry_Need(o)", lua)
        self.assertIn("if table.getn(o.targets) - o.dead < (o.need or 1) then\nfoundry_ObjLost(o, ", lua)
        for bad in (4, "x", -1):
            with self.assertRaises(ValueError):
                missions.objectives_script("sw_allies11", {"objectives": [{"type": "destroy", "text": "K", "squad": "s", "need": bad}]},
                                           lambda squad: ["g1", "g2", "g3"])

    def test_finish_fast(self):
        doc = {"objectives": [{"type": "goto", "text": "A", "zone": "a"},
                              {"type": "fast", "text": "Quick", "seconds": 300, "bonus": 20000}]}
        lua = missions.objectives_script("sw_allies11", doc, lambda squad: [])
        self.assertIn("{ kind = 'fast', name = 'foundry2', key = 'sw.allies11.obj.foundry2', bonus = 20000, seconds = 300 }", lua)
        self.assertIn("fCallback = foundry_TooSlow", lua)
        self.assertIn("function foundry_TooSlow(hDisplay, eState)\nif eState ~= HUD.STATE.LIMIT then return end", lua)
        finish = lua[lua.index("function foundry_Finish()"):]
        self.assertLess(finish.index("foundry_Done(o)"), finish.index("bFoundryOver = true"))   # paid before the payout
        # however it ends (cancelled too), mission.lua's cleanup takes every
        # marker and use prompt away (they outlive the script; a contract on a
        # new map doesn't reload the level after)
        cleanup = lua[lua.index("function pre_MissionCleanup()"):]
        for s in ("Objective_Remove(o.name)", "Objective_Remove(o.name .. 'd' .. j)",
                  "Actor_EnableScriptedUse(a, FALSE)", "{ tFoundryObjectives, tFoundryBonus }"):
            self.assertIn(s, cleanup)
        self.assertEqual(missions.bonus_fee(doc), 20000)
        for bad in ([{"type": "fast", "seconds": 60}],                                          # not a bonus
                    [{"type": "fast", "bonus": 5}],                                            # no time
                    [{"type": "fast", "seconds": 5, "bonus": 5}, {"type": "fast", "seconds": 9, "bonus": 5}]):
            with self.assertRaises(ValueError):
                missions.objectives_script("sw_allies11", {"objectives": doc["objectives"][:1] + bad}, lambda squad: [])

    def test_on_completion(self):
        doc = {"title": "Job", "objectives": [{"type": "goto", "text": "A", "zone": "a"}],
               "radio": [{"when": "end", "sound": "fio.S10DONE"}],
               "unlocks": ["template_support_deliverH2"], "done_mail": {"subject": "Thanks", "body": "Good work."}}
        lua = missions.objectives_script("sw_allies11", doc, lambda squad: [])
        self.assertIn("{ when = 'end', sound = 'fio.S10DONE' }", lua)
        self.assertIn("foundry_Radio('end') foundry_Musics('end') foundry_Weathers('end')", lua)
        self.assertIn("if not tFoundryCards[1] then foundry_EndSaid() end", lua)        # 0.611: not over a verify screen
        self.assertIn("tFoundryUnlocks = { 'template_support_deliverH2' }", lua)
        self.assertIn("sFoundryDoneMail = 'sw_allies11_done'", lua)
        self.assertIn("for i, s in ipairs(tFoundryUnlocks) do Shop_UnlockItem(s) end", lua)
        self.assertIn("if sFoundryDoneMail then Mail_Post(sFoundryDoneMail) end", lua)
        strings, _, _ = missions.text_plan("sw_allies11", doc, "SW_Allies11")
        self.assertEqual(strings["MissionInfo.FoundryMail.SWAllies11.Subject"], "Thanks")    # always loaded
        # 0.422: radio lines with text didn't take the mail's key (a mod's sw_allies20 mail came blank)
        talk = {**doc, "radio": [{"when": "start", "text": "Go."}, {"when": "end", "sound": "fio.S10DONE", "text": "Done."}]}
        strings, _, _ = missions.text_plan("sw_allies11", talk, "SW_Allies11")
        self.assertEqual(strings["MissionInfo.FoundryMail.SWAllies11.Subject"], "Thanks")
        self.assertEqual(strings["MissionInfo.FoundryMail.SWAllies11.Body"], "Good work.")
        self.assertEqual(strings["vo.fio.S10DONE"], "Done.")
        self.assertEqual(missions.done_mail("sw_allies11", doc, "SWAllies11"),
                         ("sw_allies11_done", "mail.senders.techgal", "MissionInfo.FoundryMail.SWAllies11.Subject",
                          "MissionInfo.FoundryMail.SWAllies11.Body"))
        # 0.423: mails taken back and actors removed on completion
        tidy = missions.objectives_script("sw_allies11", {**doc, "delete_mails": ["sw_allies10_done"],
                                                         "remove": ["sw_allies11_officer"]}, lambda squad: [])
        self.assertIn("tFoundryDeleteMails = { 'sw_allies10_done' }", tidy)
        self.assertIn("tFoundryRemove = { { 'sw_allies11_officer', true, 25, 80, 0 } }", tidy)
        done = tidy[tidy.index("function post_MissionComplete()"):]
        done = done[:done.index("\nend\n\n")]
        self.assertIn("for i, s in ipairs(tFoundryDeleteMails) do Mail_Delete(s) end", done)
        self.assertIn("if r[2] and Foundry_RemoveUnseen and Foundry_RemoveUnseen(s, r[3], r[4], r[5]) then", done)
        self.assertIn("Objective_Remove(s) Actor_Remove(s)", done)
        now = missions.objectives_script("sw_allies11", {**doc, "remove": [{"targets": ["a", "b"], "when": "now", "far": 120}]},
                                         lambda squad: [])
        self.assertIn("tFoundryRemove = { { 'a', false, 25, 120, 0 }, { 'b', false, 25, 120, 0 } }", now)
        from mercfoundry import luacheck
        self.assertEqual(luacheck.check(tidy), [])
        for bad in ({"remove": "officer"}, {"delete_mails": ["a b"]}, {"remove": [{"targets": ["a"], "when": "later"}]},
                    {"remove": [{"targets": ["a"], "near": 90, "far": 80}]}):
            with self.assertRaises(ValueError):
                missions.objectives_script("sw_allies11", {**doc, **bad}, lambda squad: [])
        plain = missions.objectives_script("sw_allies11", {"objectives": doc["objectives"]}, lambda squad: [])
        self.assertIn("tFoundryUnlocks = {  }", plain)
        self.assertIn("tFoundryDeleteMails = {  }", plain)
        self.assertIn("sFoundryDoneMail = nil", plain)
        with self.assertRaises(ValueError):
            missions.objectives_script("sw_allies11", {**doc, "unlocks": ["gunship"]}, lambda squad: [])

    def test_test_from(self):
        # testing: start at a later main objective (here objective 4, the third main one)
        doc = {"objectives": [{"type": "goto", "text": "A", "zone": "a"},
                              {"type": "goto", "text": "Bonus", "zone": "b", "bonus": 100},
                              {"type": "goto", "text": "C", "zone": "c"},
                              {"type": "goto", "text": "D", "zone": "d"}], "test_from": 4}
        lua = missions.objectives_script("sw_allies11", doc, lambda squad: [])
        self.assertIn("iFoundryTestFrom = 3      -- testing", lua)
        self.assertIn("if iFoundryTestFrom then           -- testing: the main objectives before it are skipped\n"
                      "iFoundryStep = iFoundryTestFrom - 1", lua)
        self.assertIn("iFoundryTestFrom = nil", missions.objectives_script("sw_allies11", {**doc, "test_from": 0}, lambda squad: []))
        for bad in (2, 9, "x"):                       # a bonus objective, none, not a number
            with self.assertRaises(ValueError):
                missions.objectives_script("sw_allies11", {**doc, "test_from": bad}, lambda squad: [])

    def test_keep_if_hostile(self):
        doc = {"objectives": [{"type": "goto", "text": "A", "zone": "a"}]}
        self.assertIn("bFoundryKeepHostile = false", missions.objectives_script("sw_allies11", doc, lambda squad: []))
        lua = missions.objectives_script("sw_allies11", {**doc, "keep_if_hostile": True}, lambda squad: [])
        self.assertIn("bFoundryKeepHostile = true", lua)
        # mission.lua calls custom_FactionAttitudeChange instead of cancelling, when it's defined
        self.assertIn("if bFoundryKeepHostile then\nfunction custom_FactionAttitudeChange()", lua)

    def test_squad_wiped_out(self):
        layer = {"map": "SW", "encounters": [{"name": "camp", "points": {"A": [[0, 0, 0]]},
                                               "squads": [{"name": "Guards", "points": ["A"], "members": [{"name": "G1"}]},
                                                          {"name": "Ambush", "points": ["A"], "members": [{"name": "X1"}]}]}]}
        members = {"camp:Guards": ["g1", "g2"], "camp:Ambush": ["x1"]}
        doc = {"objectives": [{"type": "goto", "text": "A", "zone": "a"},
                              {"type": "goto", "text": "Bonus", "zone": "b", "bonus": 100, "reveal": "dead:camp:Guards"}],
               "waves": [{"when": "dead:camp:Guards", "squad": "camp:Ambush"}],
               "radio": [{"when": "dead:camp:Ambush", "text": "Clear."}],
               "orders": [{"when": "dead:camp:Guards", "squad": "camp:Ambush", "do": "attack"}],
               "fail": [{"type": "timer", "seconds": 60, "from": "dead:camp:Guards"}]}
        lua = missions.objectives_script("sw_allies11", doc, lambda squad: members[squad])
        self.assertIn("reveal = 'dead', after = 'camp:Guards'", lua)
        self.assertIn("{ when = 'dead', after = 'camp:Guards', layer = 'sw_allies11_w1' }", lua)
        self.assertIn("from = 'dead', after = 'camp:Guards'", lua)
        self.assertIn("{ squad = 'camp:Guards', members = foundry_Sub({  }, { { 'camp', 'Guards', { 'g1', 'g2' } } }), rk = 'camp:Guards' }", lua)
        self.assertIn("{ squad = 'camp:Ambush', members = foundry_Sub({  }, { { 'camp', 'Ambush', { 'x1' } } }), rk = 'camp:Ambush', wave = 'sw_allies11_w1' }", lua)   # watched once it's there
        self.assertIn("foundry_WatchSquads(w.layer)", lua)
        self.assertIn("foundry_Note('started')\nfoundry_WatchSquads(nil)", lua)
        rest, _ = missions.split_waves("sw_allies11", doc, layer)
        self.assertEqual(missions.when_of("dead:camp:Guards", 2, "x"), ("dead", "camp:Guards"))
        with self.assertRaises(ValueError):
            missions.when_of("dead:", 2, "x")

    def test_delays(self):
        doc = {"objectives": [{"type": "goto", "text": "A", "zone": "a"}],
               "radio": [{"when": "done:1", "text": "Later", "delay": 10}, {"when": "end", "text": "Bye", "delay": 5}],
               "waves": [{"when": "starts:1", "squad": "camp:Ambush", "delay": "30"}],
               "orders": [{"when": "starts:1", "squad": "camp:Ambush", "do": "attack", "delay": 32}]}
        lua = missions.objectives_script("sw_allies11", doc, lambda squad: ["x1"])
        self.assertRegex(lua, r"text = 'sw.allies11.radio.foundry1', cue = '[\w.]+', secs = [\d.]+, delay = 10, cb = 'foundry_LaterR1' }")
        self.assertRegex(lua, r"{ when = 'end', text = 'sw.allies11.radio.foundry2', cue = '[\w.]+', secs = [\d.]+ }")              # no delay at the end
        self.assertIn("layer = 'sw_allies11_w1', delay = 30, cb = 'foundry_LaterW1' }", lua)
        self.assertIn("delay = 32, cb = 'foundry_LaterO1' }", lua)
        self.assertIn("function foundry_LaterR1() local x = tFoundryRadio[1] x.due = true foundry_Say(x) end", lua)
        self.assertIn("function foundry_LaterW1() local x = tFoundryWaves[1] x.due = true foundry_Wave(x) end", lua)
        self.assertIn("if not r.waiting then r.waiting = true Event_RelativeTimer(r.cb, 'b', r.delay) end", lua)
        with self.assertRaises(ValueError):
            missions.objectives_script("sw_allies11", {**doc, "radio": [{"text": "x", "delay": "soon"}]}, lambda squad: ["x1"])

    def test_music(self):
        doc = {"objectives": [{"type": "goto", "text": "A", "zone": "a"}],
               "music": [{"when": "starts:1", "play": "music.Card_Ace"}, {"when": "zone:z", "play": "normal", "delay": 5},
                         {"when": "end", "play": "music.Faction_Suc"}]}
        lua = missions.objectives_script("sw_allies11", doc, lambda squad: [])
        self.assertIn("{ when = 'starts', after = 'foundry1', play = 'music.Card_Ace' }", lua)
        self.assertIn("{ when = 'zone', zone = 'z', play = 'normal', delay = 5, cb = 'foundry_LaterM2' }", lua)
        self.assertIn("foundry_Radio('starts', o.name)\nfoundry_Musics('starts', o.name)", lua)
        self.assertIn("foundry_Radio('end') foundry_Musics('end')", lua)
        self.assertIn("if bFoundryMusic then foundry_NormalMusic() end\nfoundry_NormalWeather()\n"
                      "sReasonForFailure = sReason", lua)   # failing puts the music and weather back

    def test_weather(self):
        doc = {"objectives": [{"type": "goto", "text": "A", "zone": "a"}],
               "weather": [{"when": "starts:1", "preset": "summer1"}, {"when": "done:1", "preset": "normal", "delay": 4}]}
        lua = missions.objectives_script("sw_allies11", doc, lambda squad: [])
        self.assertIn("{ when = 'starts', after = 'foundry1', preset = 'summer1' }", lua)
        self.assertIn("preset = 'normal', delay = 4, cb = 'foundry_LaterS2' }", lua)
        self.assertIn("Mission_EnableAtmosphere(w.preset, true)", lua)
        self.assertIn("if sFoundryWeather then Mission_EnableAtmosphere(sFoundryWeather, false) end", lua)
        self.assertIn("foundry_Musics('starts', o.name)\nfoundry_Weathers('starts', o.name)", lua)
        with self.assertRaises(ValueError):
            missions.objectives_script("sw_allies11", {**doc, "weather": [{"preset": "two words"}]}, lambda squad: [])
        for bad in ("Card_Ace", "", "music.x y"):
            with self.assertRaises(ValueError):
                missions.objectives_script("sw_allies11", {**doc, "music": [{"play": bad}]}, lambda squad: [])

    def test_placed_giver_rules(self):
        placed, _ = missions.contract("sw_allies9", {"title": "T", "contact": {
            "template": "template_ace_clubs", "position": [1, 2, 3], "stay": True, "invincible": True,
            "lose_if_killed": True}}, "a", "b")
        lua = missions.contracts_script([placed])
        self.assertIn(", stay = true, invincible = true, lose = true }", lua)
        self.assertIn("Actor_SetVerifiable(name, FALSE)", lua)            # an Ace template: never verified
        self.assertIn("if c.stay then Ai_CommandQueue(name, 'Wait', 'hiPri') end", lua)
        self.assertIn("if c.lose then Event_ActorHitPointsLessThan('foundry_GiverKilled', 'b', name, 1) end", lua)
        self.assertIn("or Utility_ReadNumberFromScribbleMemory('foundry_lost_' .. c.id)) then", lua)
        # only for one placed on the map
        hq, _ = missions.contract("sw_allies9", {"title": "T", "contact": {"stay": True}}, "a", "b")
        self.assertNotIn("stay = true", missions.contracts_script([hq]).split("tFoundryContracts")[1].split("}")[0])

    def test_waves(self):
        layer = {"map": "SW", "encounters": [{"name": "camp", "points": {"A": [[0, 0, 0]], "B": [[5, 0, 5]]},
                                               "squads": [{"name": "Guards", "points": ["A"], "members": [{"name": "G1"}]},
                                                          {"name": "Ambush", "points": ["B"], "members": [{"name": "X1"}]}]}]}
        mission = {"waves": [{"when": "zone:bridge", "squad": "camp:Ambush"}]}
        rest, waves = missions.split_waves("sw_allies11", mission, layer)
        self.assertEqual([s["name"] for s in rest["encounters"][0]["squads"]], ["Guards"])     # moved out
        self.assertEqual(len(layer["encounters"][0]["squads"]), 2)                             # the input untouched
        self.assertEqual(waves[0][0], "sw_allies11_w1")
        enc = waves[0][1]["encounters"][0]
        self.assertEqual((enc["name"], sorted(enc["points"]), enc["squads"][0]["name"]), ("camp_w1", ["A", "B"], "Ambush"))
        with self.assertRaises(ValueError):
            missions.split_waves("sw_allies11", {"waves": [{"squad": "camp:Nobody"}]}, layer)
        doc = {"objectives": [{"type": "goto", "text": "A", "zone": "a"}], **mission,
               "orders": [{"when": "zone:bridge", "squad": "camp:Ambush", "do": "attack"}]}
        lua = missions.objectives_script("sw_allies11", doc, lambda squad: ["X1"])
        self.assertIn("{ when = 'zone', zone = 'bridge', layer = 'sw_allies11_w1' }", lua)
        # its order uses the wave's own encounter, and waits until the squad is there
        self.assertIn("act = 'attack', enc = 'camp_w1', squad = 'Ambush', wave = 'sw_allies11_w1' }", lua)
        self.assertIn("if o.wave and not tFoundryWaveUp[o.wave] then o.pending = true return end", lua)
        self.assertIn("Utility_ReadLevelFile(w.layer)", lua)
        self.assertIn("foundry_Waves('start')\nfoundry_Radio('start')", lua)
        self.assertNotIn("#", lua.split("\n", 1)[1])

    def test_convoys_wingmen_boarding_and_strikes(self):
        # 0.394: orders to named actors (placed crewed vehicles), follow, board,
        # exit, a one-way path, a party that changes sides, and strikes
        from mercfoundry import luacheck
        doc = {"objectives": [{"type": "goto", "text": "A", "zone": "a"},
                              {"type": "board", "text": "Get them in", "squad": "camp:Captives"}],
               "orders": [{"when": "start", "targets": ["idf_apache1", "idf_apache2"], "do": "follow"},
                          {"when": "start", "targets": ["pij_truck1"], "do": "follow", "target": "pij_transport"},
                          {"when": "starts:2", "squad": "camp:Captives", "do": "board", "vehicle": "pij_transport"},
                          {"when": "start", "targets": ["idf_officer"], "do": "board", "vehicle": "pij_transport", "seat": "passenger"},
                          {"when": "done:1", "targets": ["idf_officer"], "do": "exit"},
                          {"when": "done:1", "targets": ["idf_namer"], "do": "path", "to": "corridor", "oneway": True, "speed": 0.6},
                          {"when": "done:2", "squad": "camp:Meet", "do": "attack", "faction": "nk"},
                          {"when": "done:2", "targets": ["idf_humvee1"], "do": "attack", "faction": "nk"},
                          {"when": "done:2", "targets": ["barracks1", "jammer"], "do": "strike", "delay": 4, "spacing": 1.5}]}
        members = {"camp:Captives": ["C1", "C2"], "camp:Meet": ["M1"]}
        lua = missions.objectives_script("sw_china30", doc, lambda squad: members[squad])
        self.assertEqual(luacheck.check(lua), [])
        self.assertRegex(lua, r"act = 'follow', enc = false, squad = 'idf_apache1, idf_apache2', target = 'player0', "
                              r"park = true, ring1 = 10, ring2 = 20, resume = 30, catch = 150, nmembers = 2, "
                              r"mark = 'foundry_follow_sw_china30_\d+', pace = 'match', "
                              r"members = \{ 'idf_apache1', 'idf_apache2' \}")     # 0.578: the approach's marker
        self.assertIn("target = 'pij_transport'", lua)
        self.assertIn("act = 'board', enc = 'camp', squad = 'Captives', vehicle = 'pij_transport', seat = 'passenger', "
                      "members = foundry_Sub({  }, { { 'camp', 'Captives', { 'C1', 'C2' } } })", lua)
        self.assertIn("to = 'corridor', speed = '0.6', oneway = true", lua)
        self.assertEqual(missions._anchor_field({"anchor": True}, "x"), ", anchor = 45")
        self.assertEqual(missions._anchor_field({"anchor": 30}, "x"), ", anchor = 30")
        self.assertEqual(missions._anchor_field({}, "x"), "")
        with self.assertRaises(ValueError):
            missions._anchor_field({"anchor": -1}, "x")
        self.assertIn("act = 'attack', enc = 'camp', squad = 'Meet', faction = 'nk', members = foundry_Sub({  }, { { 'camp', 'Meet', { 'M1' } } })", lua)
        self.assertIn("act = 'strike', enc = false, squad = 'barracks1, jammer', spacing = 1.5, scb = 'foundry_Strike9', "
                      "members = { 'barracks1', 'jammer' }, delay = 4", lua)
        self.assertIn("function foundry_Strike9() foundry_StrikeStep(tFoundryOrders[9]) end", lua)
        # retail's calls
        for call in ("Ai_SetFaction(a, o.faction)", "Ai_CommandClearAll(a)",
                     "Ai_CommandQueue(a, 'Operate', o.vehicle, o.seat, 'hiPri')", "Ai_Command(a, 'Exit', 'hiPri')", "Ai_CommandDefault(a, 'Follow', o.target, 'medPri')",
                     "h = Ai_CommandQueue(a, 'PathMove', o.to, o.speed, unpack(o.pargs))",
                     # 0.498: vehicles kept awake while they drive, and watched
                     "foundry_DriveStart(a, h, 'path ' .. o.to, o.anchor)", "Utility_SetSporeAllowHibernation(v, false)",
                     "Utility_SetSporeAllowHibernation(v, true)", "if d.anchor then Ai_Anchor(v, d.anchor) end",
                     "Ai_CommandQueue(a, 'Attack', sTarget, 'hiPri')", "Actor_KillWithMortar(a)",
                     "if Ai_IsPassenger(a) then n = n + 1 end"):
            self.assertIn(call, lua)
        # 0.425: boarding is everyone aboard at once (looked at twice a second), so
        # one getting out again comes off the count; escorts clear earlier orders
        # first and are also looked for in their zone each second
        board = lua[lua.index("function foundry_BoardTick()"):]
        self.assertIn("if n >= all and all > 0 then\nfoundry_Done(o)", board)
        self.assertIn("(bUp and 'UPD_POS' or 'UPD_NEG')", board)
        self.assertNotIn("foundry_Boarded", lua)
        arm = lua[lua.index("elseif o.kind == 'escort' then\no.arrived"):]
        self.assertLess(arm.index("Ai_CommandClearAll(a)"), arm.index("Ai_CommandDefault(a, 'Follow', 'player0', 'medPri')"))
        self.assertIn("foundry_InZone(a, o.zone) then foundry_EscortIn(a, o.zone, o) end", lua)
        self.assertIn("if o.need and o.need < iWant then iWant = o.need end", lua)
        # the side change comes before the command
        order = lua[lua.index("function foundry_Order(o)"):]
        self.assertLess(order.index("Ai_SetFaction(a, o.faction)"), order.index("Squad_Command(o.enc, o.squad, 'Attack'"))
        self.assertIn("{ kind = 'board', name = 'foundry2', key = 'sw.china30.obj.foundry2', targets = { 'C1', 'C2' }, "
                      "lost = 'sw.china30.obj.foundry2.lost' }", lua)
        for bad in ({"targets": ["a"], "squad": "camp:Meet", "do": "attack"},
                    {"targets": ["a"], "do": "move", "to": "B"},
                    {"targets": ["a"], "do": "board"},
                    {"targets": ["a"], "do": "board", "vehicle": "v", "seat": "roof"},
                    {"targets": ["a"], "do": "path", "to": "p", "speed": 9},
                    {"targets": ["a"], "do": "attack", "faction": "the rebels"},
                    {"targets": [], "do": "attack"}):
            with self.assertRaises(ValueError, msg=bad):
                missions.objectives_script("sw_china30", {"objectives": doc["objectives"][:1], "orders": [bad]},
                                           lambda squad: members[squad])

    def test_squad_orders(self):
        doc = {"objectives": [{"type": "goto", "text": "A", "zone": "a"}],
               "orders": [{"when": "start", "squad": "camp:Guards", "do": "hold"},
                          {"when": "done:1", "squad": "camp:Guards", "do": "attack"},
                          {"when": "zone:ridge", "squad": "camp:Patrol", "do": "path", "to": "foundry_path1"},
                          {"when": "start", "squad": "camp:Guards", "do": "move", "to": "B"},
                          {"when": "start", "squad": "camp:Guards", "do": "close"}]}
        members = {"camp:Guards": ["G1", "G2"], "camp:Patrol": ["P1"]}
        lua = missions.objectives_script("sw_allies11", doc, lambda squad: members[squad])
        self.assertIn("{ when = 'start', act = 'hold', enc = 'camp', squad = 'Guards' }", lua)
        self.assertIn("{ when = 'done', after = 'foundry1', act = 'attack', enc = 'camp', squad = 'Guards' }", lua)
        self.assertIn("{ when = 'zone', zone = 'ridge', act = 'path', enc = 'camp', squad = 'Patrol', to = 'foundry_path1', "
                      "speed = '1.0', pargs = { 'loop', 'closestnode', 'hiPri' }, members = foundry_Sub({  }, { { 'camp', 'Patrol', { 'P1' } } }) }", lua)
        # retail's own verbs
        self.assertIn("Squad_Command(o.enc, o.squad, 'Attack', sTarget, 'hiPri')", lua)
        self.assertIn("Squad_Command(o.enc, o.squad, 'Wait', 'hiPri')", lua)
        self.assertIn("Squad_Command(o.enc, o.squad, 'TacticalMove', o.to, o.mpri or 'hiPri')", lua)
        self.assertIn("Squad_Command(o.enc, o.squad, 'MoveToActor', 'player0', 1.0, 1, 'hiPri')", lua)
        self.assertIn("h = Ai_CommandQueue(a, 'PathMove', o.to, o.speed, unpack(o.pargs))", lua)
        self.assertIn("foundry_Orders('start')", lua)
        self.assertIn("foundry_Orders('done', o.name)", lua)
        self.assertNotIn("#", lua.split("\n", 1)[1])
        # 0.430: attack someone else, or a squad's members in turn
        lua = missions.objectives_script("sw_allies11", dict(doc, orders=[
            {"when": "start", "targets": ["tank1"], "do": "attack", "target_squad": "camp:Patrol"},
            {"when": "start", "squad": "camp:Guards", "do": "attack", "target": "boss"}]), lambda squad: members[squad])
        self.assertIn("act = 'attack', enc = false, squad = 'tank1', foesquad = 'camp:Patrol', "
                      "fkeys = { ['camp:Patrol'] = true }, "
                      "foes = foundry_Sub({  }, { { 'camp', 'Patrol', { 'P1' } } }), "
                      "members = { 'tank1' } }", lua)
        # 0.545: a list of foe squads (one pick order over every wave), and "seen_only"
        members["camp:Patrol2"] = ["P2"]
        lua2 = missions.objectives_script("sw_allies11", dict(doc, orders=[
            {"when": "start", "targets": ["tank1"], "do": "attack", "target_squad": ["camp:Patrol", "camp:Patrol2"],
             "pick": "seen_only"}]), lambda squad: members[squad])
        self.assertIn("foesquad = 'camp:Patrol, camp:Patrol2', fkeys = { ['camp:Patrol'] = true, ['camp:Patrol2'] = true }, "
                      "foes = foundry_Sub({  }, { { 'camp', 'Patrol', { 'P1' } }, { 'camp', 'Patrol2', { 'P2' } } })", lua2)
        self.assertIn("pick = true, prange = 150, ponly = true", lua2)
        self.assertIn("sees no foe within", lua2)
        self.assertIn("act = 'attack', enc = 'camp', squad = 'Guards', target = 'boss' }", lua)
        self.assertIn("foundry_AttackAt(o, o.target or 'player0')", lua)
        for bad in ({"squad": "camp:Guards", "do": "dance"}, {"squad": "Guards", "do": "hold"},
                    {"squad": "camp:Guards", "do": "move"}, {"squad": "camp:Guards", "do": "path"},
                    {"squad": "camp:Guards", "do": "attack", "target": "a", "target_squad": "camp:Patrol"},
                    {"squad": "camp:Guards", "do": "attack", "target_squad": "Patrol"},
                    {"squad": "camp:Guards", "do": "attack", "target_squad": []},
                    {"squad": "camp:Guards", "do": "attack", "target_squad": ["camp:Patrol", 3]},
                    {"squad": "camp:Guards", "do": "attack", "target_squad": "camp:Patrol", "pick": "nearest"},
                    {"squad": "camp:Guards", "do": "hold", "target_squad": "camp:Patrol"},
                    {"squad": "camp:Guards", "do": "hold", "target": "a"}):
            with self.assertRaises(ValueError):
                missions.objectives_script("sw_allies11", dict(doc, orders=[bad]), lambda squad: members.get(squad, ["X"]))

    def test_bonus_reveal(self):
        objs = [{"type": "goto", "text": "A", "zone": "a"},
                {"type": "goto", "text": "B", "zone": "b"},
                {"type": "goto", "text": "C", "zone": "c", "bonus": 1000, "reveal": "starts:2"},
                {"type": "goto", "text": "D", "zone": "d", "bonus": 1000, "reveal": "done:1"},
                {"type": "goto", "text": "E", "zone": "e", "bonus": 1000, "reveal": "zone:hill"},
                {"type": "goto", "text": "F", "zone": "f", "bonus": 1000}]
        lua = missions.objectives_script("sw_allies11", {"objectives": objs}, lambda squad: [])
        self.assertIn("name = 'foundry3', key = 'sw.allies11.obj.foundry3', bonus = 1000, reveal = 'starts', after = 'foundry2'", lua)
        self.assertIn("bonus = 1000, reveal = 'done', after = 'foundry1'", lua)
        self.assertIn("bonus = 1000, reveal = 'zone', rzone = 'hill'", lua)
        self.assertIn("name = 'foundry6', key = 'sw.allies11.obj.foundry6', bonus = 1000, zone = 'f'", lua)   # at the start
        self.assertIn("Event_ActorInBoundary('foundry_RevealZone', 'b', 'player0', o.rzone, true)", lua)
        self.assertIn("foundry_Reveal('starts', o.name)", lua)
        self.assertIn("foundry_Reveal('done', o.name)", lua)
        for bad in ("starts:3", "done:9", "starts:x", "zone:", "later"):
            with self.assertRaises(ValueError):
                missions.objectives_script("sw_allies11", {"objectives": objs[:2] + [dict(objs[2], reveal=bad)]},
                                           lambda squad: [])

    def test_add_mail(self):
        ini = "[Mail]\r\nId\t\tsw_allies3_initial\r\nSender\t\tx\r\n"
        out = missions.add_mail(ini, "sw_allies9_initial", "mail.senders.techgal", "s", "b")
        self.assertTrue(out.endswith("[Mail]\r\nId\t\tsw_allies9_initial\r\nSender\t\tmail.senders.techgal\r\n"
                                     "Subject\t\ts\r\nBody\t\tb\r\nFolderPath\r\nAttachment1\r\nAttachment2\r\n"
                                     "Attachment3\r\n"))
        with self.assertRaises(ValueError):
            missions.add_mail(out, "SW_ALLIES9_INITIAL", "a", "b", "c")

    def test_new_text_record(self):
        from mercfoundry import registry
        reg = registry.Registry(registry.new_record())
        reg.apply({"sw.allies9.obj.x": "Kill them", "mail.sw_allies9_initial.body": "Go."})
        self.assertEqual(registry.Registry(reg.to_bytes()).strings(),
                         {"sw.allies9.obj.x": "Kill them", "mail.sw_allies9_initial.body": "Go."})

    def test_patch_global(self):
        src = ("function LoadNoMissionState()\nlocal a = 1\nSpawnBouncers(TRUE)\nEnableBouncers(TRUE)\nend\n"
               "function Other()\nSpawnBouncers(TRUE)\nend\n")
        out = missions.patch_global(src)
        self.assertTrue(out.startswith("function LoadNoMissionState()\n"
                                       "Utility_LoadUtilityScript('foundry_contracts') foundry_ReturnFromContract()\n"
                                       "local a = 1\n"))
        self.assertIn("SpawnBouncers(TRUE)\nfoundry_SetupContracts()\nEnableBouncers(TRUE)", out)
        self.assertEqual(out.count("foundry_SetupContracts"), 1)          # only in LoadNoMissionState
        self.assertEqual(missions.patch_global(out), out)                 # once
        with self.assertRaises(ValueError):
            missions.patch_global("function Other() end\n")

    def test_map_layers(self):
        src = "function LoadNoMissionState()\nSpawnBouncers(TRUE)\nend\n"
        out = missions.patch_global_layers(src)
        self.assertIn("SpawnBouncers(TRUE)\nUtility_LoadUtilityScript('foundry_layers') foundry_LoadMapLayers()\nend", out)
        self.assertEqual(missions.patch_global_layers(out), out)
        both = missions.patch_global(out)          # with the contacts hook too
        self.assertEqual(both.count("foundry_LoadMapLayers"), 1)
        self.assertEqual(both.count("foundry_SetupContracts"), 1)
        lua = missions.layers_script([{"map": "sw", "layer": "my_sw", "check": "my_tank_1"},
                                      {"map": "nw", "layer": "paths_nw", "check": None}])
        self.assertIn("{ map = 'sw', layer = 'my_sw', check = 'my_tank_1' },", lua)
        self.assertIn("{ map = 'nw', layer = 'paths_nw', check = nil },", lua)
        self.assertIn("Utility_ReadLevelFile(l.layer)", lua)

    def test_one_hq_flag_for_a_room_or_its_giver(self):
        """0.610: an HQ whose room is done, with its ace's giver still on offer: the
        flag moves to the giver (it was a gold dot on the minimap), one at a time,
        and goes once nothing is on offer."""
        from mercfoundry.luarun import Interpreter
        room, _ = missions.contract("sw_allies20", {"map": "isle", "contact": {"interior": "allies"}}, "t", "d")
        ace, _ = missions.contract("sw_allies21", {"map": "isle", "contact": {
            "interior": "allies", "position": [10, 2, 30], "marker": "gold"}, "requires": ["sw_allies20"]}, "t", "d")
        plain, _ = missions.contract("sw_allies22", {"map": "isle", "contact": {"position": [1, 2, 3]}}, "t", "d")
        self.assertEqual((ace["blip"], ace["hqflag"], plain["blip"], plain["hqflag"]), ("hqallies", "allies", "blip", None))
        lua = Interpreter()
        G, flags, marks, log, memory = lua.globals, {}, {}, [], {}
        G["TRUE"], G["FALSE"] = True, False                 # (the game's own globals)
        G["Utility_ReadNumberFromScribbleMemory"] = lambda k=None, *_: (memory.get(k),)
        G["Utility_GetStringById"] = lambda k=None, *_: (k,)
        G["Utility_DoesActorExist"] = lambda a=None, *_: (True,)
        G["Utility_GetActorAsInt"] = lambda a=None, *_: (a,)
        G["Foundry_Log"] = lambda t=None, *_: log.append(t)
        G["Objective_Remove"] = lambda n=None, *_: flags.pop(n, None) and None
        G["Objective_SetTargetVector"] = lambda n, t, text, ty, blip, x, y, z, *on: flags.__setitem__(n, (blip, x, y, z, *on))
        G["util_SetupSingleTargetActorObjective"] = lambda n, *a: marks.__setitem__(n, a[-4:])
        lua.run(missions.contracts_script([room, ace, plain]))
        lua.run(missions.hq_flags_lua("foundry_isle_", {"allies": [100, 5, 100]}))
        lua.run("sFoundryOnMap = 'isle'")
        at = lambda: {k: v[:4] for k, v in flags.items()}
        lua.call("foundry_isle_HqFlags")
        self.assertEqual(at(), {"foundry_hq_allies": ("hqallies", 100.0, 5.0, 100.0)})
        memory["foundry_done_sw_allies20"] = 1.0
        lua.call("foundry_isle_HqFlags")
        lua.call("foundry_isle_HqFlags")
        self.assertEqual(at(), {"foundry_hq_allies": ("hqallies", 10.0, 2.0, 30.0)})
        lua.call("foundry_SetupContracts")
        self.assertEqual(marks[missions.contact_actor("sw_allies21")], (False, False, True, "hqallies"))   # the ring only
        self.assertEqual(marks[missions.contact_actor("sw_allies22")], (True, True, True, "blip"))
        memory["foundry_done_sw_allies21"] = 1.0
        lua.call("foundry_isle_HqFlags")
        self.assertEqual(at(), {})
        self.assertEqual(log, ["hq flag: allies: at the HQ (the room has contracts)",
                               "hq flag: allies: at the giver of sw_allies21 (the room has none)",
                               "hq flag: allies: none (nothing on offer)"])

    def test_contracts_script(self):
        contact, strings = missions.contract("sw_allies9", {"title": "Field Test", "contact": {"name": "Major X"}},
                                             "MissionInfo.MissionTitle.SWAllies9", "MissionInfo.Description.SWAllies9")
        self.assertEqual(contact["template"], "template_allies_bouncer")
        self.assertEqual(contact["location"], "loc_hq-allies-bouncer")
        self.assertEqual((contact["target_type"], contact["blip"]), ("TARGET_TYPE_HQ_ALLIES", "hqallies"))
        self.assertEqual(strings["actions.foundry.sw_allies9"], "Discuss contract: Field Test")
        self.assertEqual(strings["standardMission.foundry.sw_allies9.tgtCaption"], "Major X")
        lua = missions.contracts_script([contact])
        self.assertIn("function foundry_SetupContracts()", lua)
        self.assertIn("function foundry_Use_sw_allies9()", lua)
        self.assertIn("'foundry_Start_sw_allies9', 'foundry_SetupContracts')", lua)
        self.assertIn("local f = 'allies'", lua)
        self.assertIn("DebugSkipToMission(f, 9)", lua)
        self.assertIn("util_SetupSingleTargetActorObjective(", lua)
        self.assertIn("-Location_GetYaw(c.location) + c.yaw", lua)
        # the campaign position and counters are kept and put back
        # ...for every faction, and the chapter: the contract's appended arc
        # position makes SetupChapter switch chapter and reset other factions
        self.assertIn("local t = { 'chapter', 'SkipTo_Chapter' }", lua)
        self.assertIn("for i, g in { 'allies', 'china', 'mafia', 'sk' } do", lua)
        self.assertIn("table.insert(t, 'current_' .. g .. '_mission') table.insert(t, 'total_missions_completed' .. g)", lua)
        self.assertIn("Utility_WriteStringToScribbleMemory('foundry_active_contract', 'sw_allies9')", lua)
        self.assertIn("Utility_WriteNumberToScribbleMemory('foundry_done_' .. id, 1)", lua)
        # not while a retry is queued: the retried mission reads the arc position
        # again (mission_GenericInit), and an erased one stopped its script
        ret = lua[lua.index("function foundry_ReturnFromContract()"):]
        self.assertLess(ret.index("if Utility_ReadNumberFromScribbleMemory('SkipTo_MissionNumber') then return end"),
                        ret.index("for i, key in foundry_Kept(f) do"))
        self.assertIn("repeatable = FALSE", lua)
        # a giver placed in the editor: there, facing its heading
        placed, _ = missions.contract("sw_allies9", {"title": "Field Test", "contact": {
            "template": "template_civ_civilian01", "name": "Mr Lee", "position": [10, 2.5, -30], "heading": 90}},
            "MissionInfo.MissionTitle.SWAllies9", "MissionInfo.Description.SWAllies9")
        placed_lua = missions.contracts_script([placed])
        self.assertIn("px = 10.00, py = 2.50, pz = -30.00, heading = 90.0, side = 'civ' }", placed_lua)
        # its own marker (the HQ type moved the faction's HQ icon to it), and not hostile
        # gold like the HQ givers, but a plain blip (the faction's HQ blip moved its HQ icon)
        self.assertIn("targettype = 'TARGET_TYPE_HQ_ALLIES', blip = 'blip'", placed_lua)
        self.assertEqual(missions.marker_type({"position": [0, 0, 0], "marker": "secondary"}, "china"),
                         "TARGET_TYPE_OBJECTIVE_SECONDARY")
        self.assertIsNone(missions.marker_type({"position": [0, 0, 0], "marker": "none"}, "china"))
        with self.assertRaises(ValueError):
            missions.marker_type({"position": [0, 0, 0], "marker": "pink"}, "china")
        # its side, set again each time it wakes (a side set while dormant doesn't hold)
        self.assertIn("if c.side then foundry_GiverSide(name, c) end", placed_lua)
        self.assertIn("Event_ActorIsDormant('foundry_GiverAwake', 'b', name, FALSE)", placed_lua)
        self.assertIn("Ai_SetHostileRange(name, 0.0)", placed_lua)
        self.assertIn("targettype = 'TARGET_TYPE_HQ_ALLIES', blip = 'hqallies' }", lua)     # the HQ contact as before
        # offered only after the missions it requires
        chained, _ = missions.contract("sw_allies10", {"title": "Two", "requires": ["sw_allies9"]},
                                       "MissionInfo.MissionTitle.SWAllies10", "MissionInfo.Description.SWAllies10")
        chained_lua = missions.contracts_script([chained])
        self.assertIn("requires = { 'sw_allies9' } },", chained_lua)
        self.assertIn("or not foundry_Unlocked(c)\nor Utility_ReadNumberFromScribbleMemory('foundry_lost_' .. c.id)) then", chained_lua)
        self.assertIn("template = 'template_civ_civilian01'", placed_lua)
        # a placed giver comes from its own layer: waited for (its actor can
        # appear a moment after the layer loads); spawned by the script only
        # when it was removed because its contract wasn't offered yet (0.263)
        self.assertIn("if c.px and tFoundryGone[name] then\ntFoundryGone[name] = nil\n", placed_lua)
        self.assertIn("Mission_Spawn(c.template, name, c.px, c.py, c.pz, c.heading + 180)", placed_lua)
        self.assertIn("if c.px then tFoundryGone[name] = true end", placed_lua)
        self.assertIn("bWaiting = true", placed_lua)
        self.assertIn("Event_RelativeTimer('foundry_SetupContracts', 'b', 1.0)", placed_lua)
        # its use event once at a time (re-armed when used)
        self.assertIn("if tFoundryArmed[name] ~= iActor then", placed_lua)
        self.assertIn("tFoundryArmed['foundry_contact_sw_allies9'] = nil", placed_lua)
        self.assertNotIn("px = ", lua)
        # a giver in its own layer exists already: it still gets its ring and
        # prompt, once each time its layer brings a new actor
        self.assertEqual(missions.contact_actor("sw_allies9"), "foundry_contact_sw_allies9")
        self.assertIn("if tFoundryMarked[name] ~= iActor then", placed_lua)
        self.assertLess(placed_lua.index("if Utility_DoesActorExist(name) then\n-- marked"),
                        placed_lua.index("util_SetupSingleTargetActorObjective("))
        self.assertIn("repeatable = TRUE", missions.contracts_script(
            [missions.contract("sw_allies9", {"repeatable": True}, "a", "b")[0]]))
        _, strings = missions.contract("nw_sk7", {}, "a", "b")
        self.assertEqual(strings["standardMission.foundry.nw_sk7.tgtCaption"], "South Korean contact")

    def test_contacts_at_one_hq_stand_apart(self):
        a = missions.contract("sw_allies9", {}, "a", "b")[0]
        b = missions.contract("sw_allies10", {}, "a", "b")[0]
        c = missions.contract("sw_allies11", {"contact": {"offset": [0, 0, 4]}}, "a", "b")[0]
        lua = missions.contracts_script([a, b, c])
        self.assertIn("id = 'sw_allies9', map = 'sw', faction = 'allies', number = 9, repeatable = FALSE, "
                      "template = 'template_allies_bouncer', location = 'loc_hq-allies-bouncer', dx = 3,", lua)
        self.assertIn("number = 10, repeatable = FALSE, template = 'template_allies_bouncer', "
                      "location = 'loc_hq-allies-bouncer', dx = 5.5,", lua)
        self.assertIn("dx = 0, dy = 0, dz = 4,", lua)

    def test_add_to_list(self):
        lst = "\n[model]\n\nload a\n\n[script]\n\nload global\nload util_misc\n\n[texture]\n\nload t\n"
        out = missions.add_to_list(lst, "script", "sw_allies9")
        self.assertEqual(encounters.parse_list(out)["script"], ["global", "util_misc", "sw_allies9"])
        self.assertEqual(missions.add_to_list(out, "script", "SW_ALLIES9"), out)
        self.assertEqual(encounters.parse_list(missions.add_to_list("\n[model]\n\nload a\n", "script", "x"))["script"], ["x"])


if __name__ == "__main__":
    unittest.main()


class RetailMechanicsScriptTests(unittest.TestCase):
    """0.438: world moments, actions, identify / sell, too far, the bar, pay by time."""
    BASE = [{"type": "goto", "text": "Go", "zone": "lz"}]

    def script(self, **doc):
        doc.setdefault("objectives", self.BASE)
        return missions.objectives_script("sw_sk30", doc, lambda n: ["m1", "m2"], [], lambda z: [1.0, 2.0, 3.0])

    def test_moments_and_actions_written(self):
        from mercfoundry import luacheck
        src = self.script(radio=[{"when": "detected:NK", "text": "x"}, {"when": "filmed", "text": "y"}],
                          actions=[{"when": "alarm:a1", "do": "spawner", "targets": ["b1"], "state": "danger"},
                                   {"when": "start", "do": "spawn", "template": "template_x", "at": [1, 2, 3],
                                    "every": 20, "until": "seen:boss"}])
        self.assertEqual(luacheck.check(src), [])
        self.assertIn("{ kind = 'detected', name = 'nk', cb = 'foundry_Moment1' }", src)
        self.assertIn("{ kind = 'filmed', name = '', cb = 'foundry_Moment2' }", src)
        self.assertIn("when = 'alarm', after = 'a1', act = 'spawner', targets = { 'b1' }, state = 'danger'", src)
        self.assertIn("every = 20, rcb = 'foundry_Respawn2', untilWhen = 'seen', untilAfter = 'boss'", src)
        self.assertIn("function foundry_Respawn2() foundry_SpawnStep(tFoundryActions[2]) end", src)

    def test_more_mechanics_written(self):
        """0.440: either/or, bonus-only fail conditions, casualties, world changes, new moments."""
        from mercfoundry import luacheck
        objs = [{"type": "goto", "text": "a", "zone": "lz"},
                {"type": "goto", "text": "b", "zone": "lz2", "either": True},
                {"type": "goto", "text": "c", "zone": "lz3", "bonus": 100}]
        src = self.script(objectives=objs,
                          fail=[{"type": "casualties", "kinds": "civ_hum_man", "most": 3, "label": "Civilians"},
                                {"type": "dies", "targets": ["v"], "bonus": 3}],
                          actions=[{"when": "start", "do": "relation", "factions": ["china", "nk"], "value": -100},
                                   {"when": "start", "do": "mood", "faction": "sk", "amount": -10},
                                   {"when": "start", "do": "invincible", "squad": "e:s", "on": False},
                                   {"when": "start", "do": "zones", "zones": ["lz3"]},
                                   {"when": "start", "do": "jammer", "on": True},
                                   {"when": "start", "do": "shop", "open": False},
                                   {"when": "start", "do": "time", "seconds": -20},
                                   {"when": "destroyed:bridge1", "do": "complete", "objective": 2},
                                   {"when": "hostile:v", "do": "lose", "objective": 3}],
                          radio=[{"when": "boarded:heli1", "text": "x"}, {"when": "entered:lz:e:s", "text": "y"}])
        self.assertEqual(luacheck.check(src), [])
        self.assertIn("together = true, either = true", src)
        self.assertIn("kinds = { 'civ_hum_man' }, most = 3, ccb = 'foundry_Casualty1', count = 'sw.sk30.fail.foundry1.count'", src)
        self.assertIn("function foundry_Casualty1(s, h, b, a, n) foundry_CasualtyHit(1, n) end", src)
        self.assertIn("cb = 'foundry_Failed2', targets = { 'v' }, lose = 'foundry3'", src)
        self.assertIn("act = 'relation', fa = 'china', fb = 'nk', value = -100", src)
        self.assertIn("act = 'invincible', targets = { 'm1', 'm2' }, on = false", src)
        self.assertIn("act = 'shop', on = false", src)
        self.assertIn("when = 'destroyed', after = 'bridge1', act = 'complete', obj = 'foundry2'", src)
        self.assertIn("kind = 'entered', name = 'lz:e:s', cb = 'foundry_Moment2', zone = 'lz', targets = { 'm1', 'm2' }", src)
        strings = missions.text_plan("sw_sk30", {"objectives": objs, "fail": [
            {"type": "casualties", "kinds": ["x"], "most": 1, "label": "Civilians"}]}, "SW_SK30")[0]
        self.assertEqual(strings["sw.sk30.fail.foundry1.count"], "Civilians: %d of %d allowed")
        for bad in ({"fail": [{"type": "casualties", "kinds": ["x"]}]},
                    {"fail": [{"type": "dies", "targets": ["v"], "bonus": 1}]},
                    {"actions": [{"when": "start", "do": "relation", "factions": ["china", "china"], "value": 0}]},
                    {"actions": [{"when": "start", "do": "lose", "objective": 1}]},
                    {"actions": [{"when": "start", "do": "complete", "objective": 9}]},
                    {"actions": [{"when": "start", "do": "time"}]},
                    {"radio": [{"when": "entered:lz", "text": "x"}]},
                    {"objectives": [{"type": "goto", "text": "a", "zone": "lz", "either": True}]}):
            with self.assertRaises(ValueError, msg=bad):
                self.script(**dict({"objectives": objs}, **bad))

    def test_mails_and_popups(self):
        """0.439: a mail posted in mid-contract (its own, or an existing one) and a tutorial popup."""
        acts = [{"when": "start", "do": "mail", "subject": "S", "body": "B", "sender": "mail.senders.ivan"},
                {"when": "done:1", "do": "mail", "id": "help_support"},
                {"when": "start", "do": "popup", "title": "T", "text": "X"}]
        src = self.script(actions=acts)
        self.assertIn("act = 'mail', mail = 'sw_sk30_m1'", src)
        self.assertIn("act = 'mail', mail = 'help_support'", src)
        self.assertIn("act = 'popup', ttl = 'sw.sk30.popup.foundry3.title', txt = 'sw.sk30.popup.foundry3'", src)
        self.assertIn("Utility_MessageBox(Utility_GetStringById(a.ttl), Utility_GetStringById(a.txt), true)", src)
        doc = {"objectives": self.BASE, "actions": acts}
        self.assertEqual(missions.action_mails("sw_sk30", doc, "SWSK30"),
                         [("sw_sk30_m1", "mail.senders.ivan", "MissionInfo.FoundryMail.SWSK30M1.Subject",
                           "MissionInfo.FoundryMail.SWSK30M1.Body", "S", "B")])
        strings = missions.text_plan("sw_sk30", doc, "SW_SK30")[0]
        self.assertEqual(strings["MissionInfo.FoundryMail.SWSK30M1.Body"], "B")
        self.assertEqual(strings["sw.sk30.popup.foundry3.title"], "T")
        self.assertEqual(strings["sw.sk30.popup.foundry3"], "X")
        for bad in ({"do": "mail"}, {"do": "mail", "id": "a b"}, {"do": "popup", "title": "T"}):
            with self.assertRaises(ValueError):
                self.script(actions=[dict(bad, when="start")])

    def test_objective_options(self):
        objs = [{"type": "escort", "text": "e", "squad": "e:s", "zone": "lz", "too_far": 40, "far_fail": 15},
                {"type": "defend", "text": "d", "targets": ["v"], "seconds": 60, "bar": True},
                {"type": "fast", "text": "f", "bonus": 5, "seconds": 90, "scaled": True},
                {"type": "identify", "text": "i", "targets": ["v"]},
                {"type": "sell", "text": "s", "kind": "nk_veh_frog7"}]
        src = self.script(objectives=objs)
        self.assertIn("far = 40, fartext = 'sw.sk30.obj.foundry1.far', farfail = 15", src)
        self.assertIn("bar = 'sw.sk30.obj.foundry2.bar'", src)
        self.assertIn("seconds = 90, scaled = true", src)
        self.assertIn("odf = 'nk_veh_frog7', need = 1, scb = 'foundry_Sold5'", src)
        strings = missions.text_plan("sw_sk30", {"objectives": objs}, "SW_SK30")[0]
        self.assertEqual(strings["sw.sk30.obj.foundry1.far"], missions.FAR_TEXT)
        self.assertEqual(strings["sw.sk30.obj.foundry2.bar"], "[yellow]Health:[n][bar%02d]")

    def test_mission_strikes_are_nobodys(self):
        """0.487: a strike order and an airstrike action open an ownerless zone first, and warn near defend targets."""
        from mercfoundry import luacheck
        src = self.script(orders=[{"when": "start", "do": "strike", "targets": ["t1"]}],
                          actions=[{"when": "start", "do": "airstrike", "at": [1, 2, 3],
                                    "template": "template_sam_artillery"}])
        self.assertEqual(luacheck.check(src), [])
        self.assertIn("foundry_StrikeZone(x, z, 60, 45, true, 'strike on ' .. tostring(a))", src)
        self.assertLess(src.index("foundry_StrikeZone(x, z, 60, 45, true"), src.index("Actor_KillWithMortar(a)"))
        self.assertLess(src.index("foundry_StrikeZone(x, z, 150, 45, false, 'airstrike')"),
                        src.index("Mission_SpawnAirstrike(a.template"))
        self.assertIn("Foundry_OwnerlessZone(x, z, r, s, all)", src)
        self.assertIn("function foundry_StrikeNear(x, z, what)", src)

    def test_escort_catch_up(self):
        """0.485: "catch_up" on an escort: its row, the tick's call, and bad values refused."""
        from mercfoundry import luacheck
        src = self.script(objectives=[{"type": "escort", "text": "e", "targets": ["v"], "zone": "lz",
                                       "catch_up": {"beyond": 12, "speed": 0.8}}])
        self.assertIn("cbeyond = 12, cspeed = 0.8, cevery = 3", src)
        self.assertIn("if o.cbeyond then foundry_CatchUp(o) end", src)
        self.assertEqual(luacheck.check(src), [])
        self.assertIn("cbeyond = 10, cspeed = 1, cevery = 3", self.script(objectives=[
            {"type": "escort", "text": "e", "targets": ["v"], "zone": "lz", "catch_up": True}]))
        for bad in ({"beyond": 0}, {"speed": 2}, {"far": 3}, "yes"):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "catch_up"):
                self.script(objectives=[{"type": "escort", "text": "e", "targets": ["v"], "zone": "lz",
                                         "catch_up": bad}])

    def test_clear_squad(self):
        """0.471: a squad's survivors removed quietly, none near or in front of the player."""
        from mercfoundry import luacheck
        src = self.script(actions=[{"when": "zone:lz", "do": "clear", "squad": "e:s", "beyond": 50},
                                   {"when": "start", "do": "clear", "squads": ["e:s"], "unseen": False, "retry": 0}])
        self.assertEqual(luacheck.check(src), [])
        self.assertIn("act = 'clear', members = { 'm1', 'm2' }, squads = { { 'e', 's' } }, beyond = 50, view = 120, "
                      "retry = 5, ccb = 'foundry_Clear1'", src)
        self.assertIn("beyond = 40, view = 0, retry = 0, ccb = 'foundry_Clear2'", src)
        self.assertIn("function foundry_Clear1() foundry_Clear(tFoundryActions[1]) end", src)
        self.assertIn("Actor_IsFacing('player0', m)", src)
        self.assertIn("function foundry_SquadMemberDown(aActor)\nlocal id = foundry_Id(aActor)", src)
        self.assertIn("if tFoundryCleared and tFoundryCleared[id] then return end", src)
        # "max_alive": the contract counts its own living people and notes each peak over it
        def members(name):
            return ["m1", "m2"]
        members.own = ["a1", "a2", "a3"]
        doc = {"objectives": self.BASE + [{"type": "destroy", "text": "k", "squad": "e:s"}], "max_alive": 2,
               "actions": [{"when": "start", "do": "clear", "squad": "e:s"},
                           {"when": "start", "do": "spawn", "template": "template_x", "at": [0, 0, 0], "count": 2}]}
        src = missions.objectives_script("sw_sk30", doc, members)
        self.assertEqual(luacheck.check(src), [])
        self.assertIn("tFoundryOwn = { 'a1', 'a2', 'a3' }", src)
        self.assertIn("iFoundryMaxAlive, iFoundryPeak = 2, 0", src)
        self.assertIn("foundry_SetupFail()\nfoundry_CountAlive()", src)
        warns = missions.people_warnings(doc, members)
        self.assertTrue(any("up to 5 people of its own (3 in its squads, 2 spawned), over \"max_alive\" 2" in w
                            for w in warns), warns)
        self.assertTrue(any("objective 2 needs squad e:s, which a \"clear\" removes" in w for w in warns), warns)
        self.assertIn("function foundry_CountAlive() end", self.script(actions=[]))
        # 0.472: against the port's raised limits (4096 awake; past ~100, the AI time)
        self.assertTrue(any("keeps 4096 AIs awake" in w for w in missions.people_warnings(dict(doc, max_alive=5000), members)))
        self.assertTrue(any("think less often" in w for w in missions.people_warnings(dict(doc, max_alive=150), members)))
        self.assertFalse(any("AIs awake" in w or "less often" in w for w in missions.people_warnings(doc, members)))
        with self.assertRaises(ValueError):
            missions.objectives_script("sw_sk30", dict(doc, max_alive=0), members)
        for bad in ({"do": "clear"}, {"do": "clear", "squad": "s"}, {"do": "clear", "squad": "e:s", "beyond": -1}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.script(actions=[dict(bad, when="start")])

    def test_defend_post(self):
        # 0.475: a defend "post" (Gaza's Eyewitness): run there, film "watch", back to the vehicle
        doc = {"objectives": [{"type": "deliver", "text": "Drive", "vehicle": "car", "zone": "z1"},
                              {"type": "defend", "text": "Film", "targets": ["rep"], "seconds": 45, "on_foot": True,
                               "post": [10, 0, 20], "watch": [20, 0, 20]}]}
        from mercfoundry import luacheck
        src = missions.objectives_script("sw_sk30", doc, lambda n: [], [], lambda z: None)
        self.assertEqual(luacheck.check(src), [])
        self.assertIn("post = { 10.00, 0.00, 20.00 }, pmark = 'foundry_post_sw_sk30_2', pspeed = 1, "
                      "wmark = 'foundry_watch_sw_sk30_2', wyaw = 90.0, "
                      "wx = 20.00, wz = 20.00, anchor = 1, astr = 1, veh = 'car', backin = true", src)
        # 0.497: left to their own AI by default; "film_free": false holds them (Wait, clip, yaw)
        self.assertIn("if o.hold then Ai_CommandQueue(a, 'Wait', 'hiPri') end", src)
        held = dict(doc["objectives"][1], film_free=False)
        hsrc = missions.objectives_script("sw_sk30", dict(doc, objectives=[doc["objectives"][0], held]),
                                          lambda n: [], [], lambda z: None)
        self.assertIn("wz = 20.00, hold = true, clip = 'ub_upright_aim_stand', byhandle = true, "
                      "holdclip = 'all_american_ub_law_upright_aim_idle', veh = 'car'", hsrc)
        # 0.554: the raise held by the looped clip, not replayed; the follow default dropped
        self.assertIn("if o.holdclip and o.byhandle and not o.filmHold[a] then", hsrc)
        self.assertIn("Ai_CommandDefault(a, 'Wait', 'loPri')", hsrc)
        self.assertIn("' films (' .. o.name .. '): follow default dropped (Wait), horn off'", hsrc)
        self.assertIn("ok, why = Foundry_PlayHeld(a, o.clip, 45)", hsrc)
        self.assertIn("Ai_EnableHornResponse(a, false)", hsrc)
        self.assertIn("not set again (the game does not keep or report it)", hsrc)
        with self.assertRaises(ValueError):
            missions.objectives_script("sw_sk30", dict(doc, objectives=[dict(held, film_free="yes")]),
                                       lambda n: [], [], lambda z: None)
        # 0.479: the post is a copy of retail's journalist's filming spot, run to with MoveToActor
        self.assertEqual(missions.post_markers("sw_sk30", doc),
                         [{"from": "allies5_dropoff1_film", "name": "foundry_post_sw_sk30_2",
                           "position": [10.0, 0.0, 20.0], "yaw": 90.0},   # 0.486: facing "watch"
                          {"from": "allies5_dropoff1_film", "name": "foundry_watch_sw_sk30_2",
                           "position": [20.0, 0.0, 20.0], "yaw": 0.0}])  # 0.496: what the camera is turned to
        self.assertIn("local on, kind, h, want, what = Foundry_AiLookAt(a, t)", src)
        self.assertIn("foundry_PostLook(a, o, j)", src)
        self.assertIn("Ai_CommandQueue(a, 'MoveToActor', o.pmark, o.pspeed, 3, 'hiPri')", src)
        # facing +z is yaw 180 (180 - heading); a zone's centre; an actor at run time; no clip; own path
        o = dict(doc["objectives"][1], watch=[10, 0, 50], film_clip=False, back_in=False, post_path="p_mine")
        src = missions.objectives_script("sw_sk30", dict(doc, objectives=[doc["objectives"][0], o]), lambda n: [], [],
                                         lambda z: None)
        self.assertIn("ppath = 'p_mine', pspeed = 1, wmark = 'foundry_watch_sw_sk30_2', wyaw = 180.0, wx = 10.00, "
                      "wz = 50.00, anchor = 1, astr = 1, veh = 'car' }", src)
        self.assertEqual(missions.post_markers("sw_sk30", dict(doc, objectives=[o])),
                         [{"from": "allies5_dropoff1_film", "name": "foundry_watch_sw_sk30_1",
                           "position": [10.0, 0.0, 50.0], "yaw": 0.0}])
        o = dict(doc["objectives"][1], watch="lz", vehicle="van")
        src = missions.objectives_script("sw_sk30", dict(doc, objectives=[o]), lambda n: [], [], lambda z: [10.0, 0, 0])
        self.assertIn("wyaw = 0.0", src)                     # towards -z: heading 180
        self.assertIn("veh = 'van', backin = true", src)
        src = missions.objectives_script("sw_sk30", dict(doc, objectives=[dict(o, watch="guy1")]), lambda n: [], [],
                                         lambda z: None)
        self.assertIn("wactor = 'guy1'", src)
        for bad in ({"on_foot": False}, {"post": [1, 2]}, {"post_speed": 9}, {"watch": 5}, {"film_clip": 3},
                    {"back_in": "yes"}, {"type": "escort", "zone": "z"}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                missions.objectives_script("sw_sk30", dict(doc, objectives=[dict(doc["objectives"][1], **bad)]),
                                           lambda n: [], [], lambda z: None)
        with self.assertRaisesRegex(ValueError, "back_in"):     # no vehicle to go back to
            missions.objectives_script("sw_sk30", {"objectives": [dict(doc["objectives"][1], back_in=True)]},
                                       lambda n: [], [], lambda z: None)

    def test_bad_actions_and_moments(self):
        for bad in ({"do": "nuke"}, {"do": "spawner", "targets": ["b"]}, {"do": "spawner", "targets": ["b"], "state": "x"},
                    {"do": "airstrike"}, {"do": "traffic", "zones": ["z"]}, {"do": "pay"},
                    {"do": "damage", "targets": ["t"]}, {"do": "drop", "vehicle": "h"},
                    {"do": "spawn", "template": "template_x", "at": [0, 0, 0], "every": 10},
                    {"do": "pay", "amount": 5, "when": "seen:"}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.script(actions=[bad])
        with self.assertRaises(ValueError):
            self.script(objectives=self.BASE + [{"type": "sell", "text": "s"}])


class TravelTests(unittest.TestCase):
    def test_travel_lua_parses_and_arms_each_pilot(self):
        from mercfoundry import luacheck
        pilot = {"map": "sw", "actor": "foundry_travel_isle_1", "to": "isle", "prompt": "Travel to Isle",
                 "title": "Isle", "question": "Travel to Isle?"}
        lua = missions.layers_script([{"map": "sw", "layer": "foundry_travel_isle_1", "check": "foundry_travel_isle_1"}],
                                     [pilot], True)
        self.assertEqual(luacheck.check(lua), [])
        self.assertIn("foundry_Arrive()\nfoundry_TravelArm()\nend", lua)
        self.assertIn("Utility_QuestionBox(t.title, t.question, true, 'foundry_TravelGo1', 'foundry_TravelArm')", lua)
        back = dict(pilot, map="isle", actor="foundry_return_isle", to="sw", arrive=[1, 2, 3])
        lua = missions.travel_lua("foundry_isle_Travel", [back], by_map=False)
        self.assertEqual(luacheck.check(lua), [])
        self.assertIn("ax = 1.00, ay = 2.00, az = 3.00, ah = 180.0", lua)
        self.assertIn("Utility_ResetToBaseLayerOnly(t.to)", lua)

    def test_tunnel_both_ways_after_a_contract(self):
        from mercfoundry import luacheck
        doc = {"tunnels": [{"name": "newmap_tunnel", "after": "sw_allies21", "ends": [
            {"position": [0, 10, 100], "heading": 0, "question": "To the coast?"},
            {"position": [5, 12, -900], "heading": 90, "arrive": [6, 12, -900], "question": "To the north?"}]}]}
        rows = missions.tunnels("maps/isle.json", "isle", doc)
        a, b = rows[0]["ends"]
        self.assertEqual(a["actor"], "foundry_tunnel_isle_newmap_tunnel_1")
        self.assertEqual(a["arrive"], [0.0, 10.3, 102.0])            # 2 m out of its mouth along +z
        self.assertEqual((a["blip"], b["blip"]), ("GoS", "GoN"))
        lua = missions.tunnels_lua("foundry_isle_Tunnel", rows)
        self.assertEqual(luacheck.check(lua), [])
        # end 1 takes the player to end 2's place, facing its heading (player yaw = 180 - heading)
        self.assertIn("question = 'To the coast?', after = 'sw_allies21', marker = TRUE, blip = 'GoS', "
                      "tx = 6.00, ty = 12.00, tz = -900.00, th = 90.0", lua)
        self.assertIn("tx = 0.00, ty = 10.30, tz = 102.00, th = 180.0", lua)
        self.assertIn("Utility_ReadNumberFromScribbleMemory('foundry_done_' .. t.after)", lua)
        self.assertIn("function foundry_isle_TunnelAsk2()", lua)
        self.assertIn("'TARGET_TYPE_OBJECTIVE_SECONDARY', t.blip", lua)
        # 0.391: the last vehicle stays the player's after they get out, so
        # "On foot only" needs it within 3 m, not just there
        ask = lua[lua.index("function foundry_isle_TunnelAsk(i)"):]
        ask = ask[:ask.index("\nfunction ", 1)]
        self.assertNotIn("if Utility_GetActorsVehicle('player0') then", ask)
        self.assertIn("(px - vx) * (px - vx) + (pz - vz) * (pz - vz) < 9 then inside = 1 end", ask)
        self.assertLess(ask.index("< 9 then inside"), ask.index("if inside then\nUi_PrintHudMessage('On foot only')"))
        with self.assertRaises(ValueError):
            missions.tunnels("maps/isle.json", "isle", {"tunnels": [{"ends": [{"position": [0, 0, 0]}]}]})


class NewMapMissionTests(unittest.TestCase):
    def test_contract_takes_the_player_to_the_new_map(self):
        from mercfoundry import luacheck
        doc = {"title": "Isle job", "map": "isle", "contact": {"position": [1, 2, 3], "heading": 90}}
        self.assertEqual(missions.play_map("sw_china12", doc), "isle")
        self.assertIsNone(missions.play_map("sw_china12", {"map": "sw"}))
        c, _ = missions.contract("sw_china12", doc, "t", "d")
        self.assertEqual((c["map"], c["play"]), ("isle", "isle"))       # the giver stands there
        lua = missions.contracts_script([c])
        self.assertEqual(luacheck.check(lua), [])
        start = lua[lua.index("function foundry_Start_sw_china12()"):]
        self.assertIn("Utility_WriteStringToScribbleMemory('foundry_play_map', 'isle')\n"
                      "Utility_WriteStringToScribbleMemory('foundry_play_arc', 'sw')\n"
                      "Utility_WriteStringToScribbleMemory('foundry_retry_map', 'isle')\n"
                      "Utility_WriteStringToScribbleMemory('foundry_retry_arc', 'sw')\n"
                      "Utility_WriteStringToScribbleMemory('foundry_map_start', 'accepted sw_china12, loading isle')\n"
                      "if foundry_DeckEnter then foundry_DeckEnter('isle') end\n"   # its cards before it loads
                      "Utility_ResetToBaseLayerOnly('isle')", start)
        self.assertNotIn("DebugSkipToMission", start[:start.index("\ntFoundryStart")])
        # accepted before the map loads, as retail's starter: the pause menu
        # built with the level then offers no SAVE GAME during the contract
        self.assertIn("local n = util_MissionAssetNumToMissionSeqNum('sw', f, 12)\n"
                      "if n then\n"
                      "Utility_WriteNumberToScribbleMemory('SkipTo_MissionNumber', n)\n"
                      "Utility_EraseValueFromScribbleMemory('skipto_via_cheating')\n"
                      "Utility_WriteStringToScribbleMemory('current_faction', f)\n"
                      "Utility_WriteNumberToScribbleMemory('current_' .. f .. '_mission', n)\n"
                      "Utility_WriteNumberToScribbleMemory('mission_accepted', 1)\n"
                      "else", start)
        self.assertLess(start.index("'mission_accepted', 1"), start.index("Utility_ResetToBaseLayerOnly('isle')"))
        self.assertIn("local map = sFoundryOnMap or Utility_ReadStringFromScribbleMemory('SkipTo_Map')", lua)
        # an HQ contact for it stays at the HQ, and still takes the player to the island
        c2, _ = missions.contract("sw_china12", {"map": "isle"}, "t", "d")
        self.assertEqual((c2["map"], c2["play"]), ("sw", "isle"))

    def test_the_new_maps_script_runs_it(self):
        from mercfoundry import luacheck
        start, funcs = missions.map_mission_lua("isle")
        # free roam clears a contract's SkipTo_* left behind (a Retry's, the
        # contract not restarted), which started it on SW after the pilot back
        self.assertEqual(start, ["sFoundryOnMap = 'isle'",
                                 "if Utility_ReadNumberFromScribbleMemory('foundry_resume_black') then",
                                 "Utility_EraseValueFromScribbleMemory('foundry_resume_black')",
                                 "Event_RelativeTimer('foundry_isle_ResumeLit', 'b', 1.0)",
                                 "end",
                                 "if not foundry_isle_Mission() then",
                                 "Utility_EraseValueFromScribbleMemory('SkipTo_Faction')",
                                 "Utility_EraseValueFromScribbleMemory('SkipTo_MissionNumber')",
                                 "foundry_isle_FreeRoam()", "end"])
        # a Retry (SkipTo_* from the contract, the level again) restarts it here
        self.assertIn("if not pm and Utility_ReadStringFromScribbleMemory('foundry_retry_map') == 'isle'", funcs)
        self.assertIn("Utility_WriteStringToScribbleMemory('foundry_play_arc', "
                      "Utility_ReadStringFromScribbleMemory('foundry_retry_arc'))", funcs)
        self.assertEqual(luacheck.check(funcs), [])
        self.assertIn("local a = n and util_MissionSeqNumToMissionAssetNum(q, f, n)", funcs)
        self.assertIn("local ok = Utility_RunLuaScript('foundry_isle_FreeRoam', q .. '_' .. f .. a)", funcs)
        # not in the arc: free roam instead, said on screen and noted for foundry_MapStart()
        self.assertIn("'not in the ' .. f .. ' ' .. q .. ' arc'", funcs)
        self.assertIn("function foundry_MapStart()", funcs)
        # loading the map sets SkipTo_Map to it (tried in game): the arc's map
        # is the contract's own key, put back in SkipTo_Map for the mission
        self.assertIn("local q = Utility_ReadStringFromScribbleMemory('foundry_play_arc')", funcs)
        self.assertNotIn("local q = Utility_ReadStringFromScribbleMemory('SkipTo_Map')", funcs)
        self.assertLess(funcs.index("Utility_WriteStringToScribbleMemory('SkipTo_Map', q)"),
                        funcs.index("Utility_RunLuaScript("))
        self.assertLess(funcs.index("if not q or not tArcs[f] or not tArcs[f][q] then"),
                        funcs.index("util_MissionAssetNumToMissionSeqNum("))
        free = funcs[funcs.index("function foundry_isle_FreeRoam()"):]
        # 0.392: foundry_contracts is in the master script's state before the
        # mission runs (loaded only at its close, it once defined nothing),
        # and a missing one is noted, not an error that stops free roam
        mission = funcs[funcs.index("function foundry_isle_Mission()"):funcs.index("function foundry_isle_FreeRoam()")]
        self.assertLess(mission.index("Utility_LoadUtilityScript('foundry_contracts')"), mission.index("Utility_RunLuaScript("))
        self.assertIn("if foundry_ReturnFromContract then foundry_ReturnFromContract() else foundry_isle_Said(", free)
        self.assertIn("if foundry_SetupContracts then foundry_SetupContracts() end", free)
        self.assertNotIn("\nfoundry_ReturnFromContract()\n", free)
        # the start notes go to scribble memory and the plugin log
        self.assertIn("if Foundry_Log then Foundry_Log('map isle: ' .. s) end", funcs)
        self.assertIn("foundry_isle_Said('running ' .. q .. '_' .. f .. a)", funcs)
        self.assertIn("Utility_WriteStringToScribbleMemory('SkipTo_Map', 'isle')", free)
        self.assertIn("Utility_EraseValueFromScribbleMemory('foundry_play_arc')", free)

    def test_free_roam_starts_again_after_an_error(self):
        """0.612: out of memory on the way left the map with no contracts."""
        from mercfoundry.luarun import Interpreter
        _, funcs = missions.map_mission_lua("isle", free_roam=["flags()"])
        for fails, ran in ((0, 1), (1, 2), (9, 2)):
            lua = Interpreter()
            G, log, timers, loads = lua.globals, [], [], []
            for n in ("Utility_ReadStringFromScribbleMemory", "Utility_WriteStringToScribbleMemory",
                      "Utility_EraseValueFromScribbleMemory", "collectgarbage"):
                G[n] = lambda *a: None
            G["Foundry_Log"] = lambda t=None, *_: log.append(t)
            G["Event_RelativeTimer"] = lambda f=None, *_: timers.append(f)
            G["Utility_LoadUtilityScript"] = lambda n=None, *_: loads.append(n)
            flags = []

            def flag(*_):
                if len(loads) <= fails:
                    raise RuntimeError("not enough memory")
                flags.append(1)
            G["flags"] = flag
            lua.run(funcs)
            todo = ["foundry_isle_FreeRoam"]
            while todo:
                try:
                    lua.call(todo.pop(0))
                except RuntimeError:
                    pass
                todo, timers[:] = todo + timers, []
            self.assertEqual((len(loads), len(flags)), (ran, 0 if fails == 9 else 1))
            self.assertEqual(any("second try" in t for t in log), fails == 1)


class HqVoicedLinesTest(unittest.TestCase):
    def test_voiced_lines_found_for_subtitles(self):
        """0.541: an HQ's voiced lines show as the game's subtitles, so the build finds them (cue, text, speaker)."""
        from mercfoundry import missions
        rows = missions._lines("x", [{"speaker": "Abu Khalil", "text": "It's done, go.", "sound": "par.gz1"},
                                     {"text": "plain"}, {"text": "No name", "sound": "kan.gz2"}])
        got = missions.line_voices({"greeting": rows}, [{"briefing": rows}])
        self.assertEqual(got, [("par.gz1", "It's done, go.", "Abu Khalil"), ("kan.gz2", "No name", None)])
        lua = missions.interiors_lua("gaza_", {})
        # 0.549: voiced lines as retail's briefing rooms play theirs, not the radio
        self.assertIn("local _, n = Audio_PlayVoiceoverCB(l.sound, 'gaza_HqVoiced')", lua)
        self.assertNotIn("Radio_QueueMessage(l.sound", lua)
        # 0.553: hidden by the cinematic signal (the game's Ui_EnableHud does nothing)
        self.assertIn("gaza_HqHud(false, 'on entry (' .. gaza_HqIn .. ')')", lua)
        self.assertIn("Cinematic_SignalStart()", lua)
        self.assertIn("Cinematic_SignalEnd()", lua)
        self.assertNotIn("Ui_EnableHud(", lua.split("Ui_EnableHud does nothing")[1])
        # 0.561: Foundry_HudHide first (widget hidden flags), the cinematic signal without it
        import re as _re
        from mercfoundry import luarun
        body = _re.search(r"function gaza_HqHud\(on, why\).*?\nend\nend\nend\n", lua, _re.S).group(0)
        for plugin in (True, False):
            log, calls = [], []
            it = luarun.Interpreter()
            g = it.globals
            g["Foundry_Log"] = lambda m, *_: log.append(m) or []
            g["Cinematic_SignalStart"] = lambda *a: calls.append("start") or []
            g["Cinematic_SignalEnd"] = lambda *a: calls.append("end") or []
            if plugin:
                g["Foundry_HudHide"] = lambda on=1, hq=None, *_: (calls.append(f"hide {on:g}" + (f" {hq}" if hq else ""))
                                                                  or [True, "hidden" if on else "back"])
            g["gaza_HqIn"] = "allies"      # 0.574: the HQ's name goes to the plugin's log
            it.run(body + "gaza_HqHud(false, 'on entry (allies)')\ngaza_HqHud(true, 'out of the HQ')\n", "hud")
            if plugin:
                self.assertEqual(calls, ["hide 1 allies", "hide 0"])
                self.assertEqual(log, ["hq mode: HUD hidden, its draw skipped on entry (allies) (Foundry_HudHide: hidden)",
                                       "hq mode: HUD back (out of the HQ; Foundry_HudHide(0))"])
            else:
                self.assertEqual(calls, ["start", "end"])
                self.assertEqual(log, ["hq mode: HUD hidden by Cinematic_SignalStart on entry (allies) (no Foundry_HudHide)",
                                       "hq mode: HUD back (out of the HQ; Cinematic_SignalEnd)"])
        # 0.552: the outside ducked
        self.assertIn("if Audio_SetCinematicDuckQuiet then Audio_SetCinematicDuckQuiet(1) gaza_HqDucked = 1 end", lua)
        self.assertIn("Audio_SetCinematicDuckQuiet(0)", lua)
        # 0.546: each line's log names the moment it plays for
        self.assertIn("Foundry_Log('hq ' .. tostring(gaza_HqIn) .. ' ' .. gaza_HqMoment .. ': ' .. l.sound .. ' voiced, ' .. said .. ' (voiceover, '", lua)
        # 0.563: whether the subtitle's text is there, by its id
        self.assertIn("local sub = Utility_GetStringById('vo.' .. l.sound)", lua)
        self.assertIn("('subtitle vo.' .. l.sound .. ' shown') or ('no text for ' .. l.sound)", lua)
        for moment in ("'briefing ' .. c.id", "'idle'", "'nag ' .. gaza_HqNagN", "'deck greeting ' .. g.card",
                       "'greeting (first visit)'", "(att == 3 and 'friendly' or att == 2 and 'neutral' or 'unfriendly')"):
            self.assertIn(moment, lua)
        self.assertIn("Ui_MessageBoxPrint(l.text)", lua)          # a line with no recording keeps its text


class CleanupTests(unittest.TestCase):
    """0.548: a contract that fails or is cancelled removes its layer's actors
    and its spawns (sw_china22's card stood in the church after a cancel)."""

    def test_its_layer_and_spawns_go_but_the_players_vehicle(self):
        from mercfoundry import luacheck, luarun

        def members(name):
            return ["sw_allies21_g1"]
        members.layer_all = ["sw_allies21_g1", "gaza_card_clubs13", "sw_allies21_car", "sw_allies21_hostage"]
        doc = {"objectives": [{"type": "destroy", "squad": "enc:Guards"}]}
        lua = missions.objectives_script("sw_allies21", doc, members)
        self.assertEqual(luacheck.check(lua), [])
        self.assertIn("tFoundryOwnActors = { 'sw_allies21_g1', 'gaza_card_clubs13', 'sw_allies21_car', "
                      "'sw_allies21_hostage' }", lua)
        self.assertIn("if not bFoundryCompleted then foundry_Cleanup() end", lua)
        fn = lua[lua.index("function foundry_Cleanup()"):]
        fn = fn[:fn.index("\nfunction foundry_Tenths")]
        it = luarun.Interpreter()
        ids = {"player0": 1, "sw_allies21_car": 2, "gaza_card_clubs13": 3, "sw_allies21_hostage": 4, "sw_allies21_g1": 5,
               "sw_allies21_spawn7": 6}
        vehicle = {"player0": "sw_allies21_car", "sw_allies21_hostage": "sw_allies21_car"}
        removed, unseen, notes = [], [], []
        it.globals.update({
            "Utility_GetActorAsInt": lambda a, *_: (ids.get(a, 0),),
            "Utility_GetActor": lambda n, *_: (n,),
            "Utility_GetActorsVehicle": lambda n, *_: (vehicle.get(n, n),),
            "Utility_DoesActorExist": lambda n, *_: (n != "sw_allies21_g1",),     # he died and is gone
            "Objective_Remove": lambda *a: (),
            "Actor_Remove": lambda n, *_: removed.append(n) or (),
            "Foundry_RemoveUnseen": lambda n, *a: unseen.append((n,) + tuple(a)) or (True,),
            "foundry_Note": lambda s, *_: notes.append(s) or ()})
        it.run("tFoundryOwnActors = { 'sw_allies21_g1', 'gaza_card_clubs13', 'sw_allies21_car', 'sw_allies21_hostage' }\n"
               "tFoundryMade = { 'sw_allies21_spawn7' }\n" + fn, "cleanup")
        it.call("foundry_Cleanup")
        self.assertEqual(removed, ["gaza_card_clubs13", "sw_allies21_spawn7"])
        self.assertEqual(unseen, [("sw_allies21_hostage", 0.0, 0.0, 1.0)])
        self.assertEqual(notes, ["cleanup: sw_allies21 cancelled, removed 2 (gaza_card_clubs13, sw_allies21_spawn7); "
                                 "riding with the player, out and removed in a second: sw_allies21_hostage; "
                                 "left: sw_allies21_car (the player is in it)"])
        it.call("foundry_Cleanup")                                  # once
        self.assertEqual(len(notes), 1)
