import tempfile
import unittest
from pathlib import Path

from mercfoundry import deck, luacheck, missions, modbuild


DOC = {"suit": "clubs", "faction": "nk", "note": "ignored",
       "cards": [{"card": "2", "name": "Viktor Kassel", "alias": "The Mole", "role": "Tunnel foreman",
                  "description": "Runs a digging crew.", "bounty": 40000, "actor": "newmap_card_clubs02",
                  "layer": "newmap_card_clubs02"},
                 {"card": "3", "name": "Marko Sharov", "bio": "Launch crew chief.", "actor": "newmap_card_clubs03"},
                 {"card": "Q", "name": "Ziad Abu Hamid", "description": "Commands Zeitoun.", "bounty": 300000}]}


class DeckTests(unittest.TestCase):
    def test_parse(self):
        d = deck.parse("deck/clubs.json", DOC, {"newmap"})
        self.assertEqual((d["map"], d["suit"]), ("newmap", "clubs"))       # the mod's one new map
        two, three, queen = d["cards"]
        self.assertEqual((two["rank"], two["bounty"], two["layer"]), (2, 40000, "newmap_card_clubs02"))
        self.assertEqual(two["bio"], "Known as The Mole. Tunnel foreman. Runs a digging crew.")
        self.assertEqual(three["bio"], "Launch crew chief.")
        self.assertEqual(three["bounty"], deck.DEFAULT_BOUNTY)
        self.assertEqual(queen["rank"], 12)
        for bad in ({"suit": "cups", "cards": []},
                    {"suit": "clubs", "cards": [{"card": "1", "name": "x"}]},
                    {"suit": "clubs", "cards": [{"card": "2"}]},
                    {"suit": "clubs", "cards": [{"card": "2", "name": "a"}, {"card": "2", "name": "b"}]},
                    {"suit": "clubs", "cards": [{"card": "2", "name": "a", "layer": "l"}]},
                    {"suit": "clubs", "map": "isle", "cards": [{"card": "2", "name": "a"}]}):
            with self.assertRaises(ValueError):
                deck.parse("deck/x.json", bad, {"newmap"})
        with self.assertRaises(ValueError):                              # two new maps: say which
            deck.parse("deck/x.json", {"suit": "clubs", "cards": [{"card": "2", "name": "a"}]}, {"newmap", "isle"})

    def test_unlock_mail_as_retails_ace_mail(self):
        mail = {"sender": "mail.senders.techgal", "subject": "The Shadow", "body": "His file is open.",
                "vo": "fio.xfio085"}
        d = deck.parse("deck/clubs.json", dict(DOC, unlock_mail=mail), {"newmap"})
        self.assertEqual(d["unlock_mail"]["mark"], 80)                    # retail's iTargetIntel
        m = deck.unlock_mail(d)
        self.assertEqual(m[:4], ("foundry_deck_newmap_clubs_unlock", "mail.senders.techgal",
                                 "MissionInfo.FoundryMail.DeckNewmapClubs.Subject", "MissionInfo.FoundryMail.DeckNewmapClubs.Body"))
        self.assertEqual(m[4]["MissionInfo.FoundryMail.DeckNewmapClubs.Body"], "His file is open.")
        own = deck.unlock_mail(deck.parse("deck/clubs.json", dict(DOC, unlock_mail=dict(mail, sender="Field Office")), {"newmap"}))
        self.assertEqual(own[1], "MissionInfo.FoundryMail.DeckNewmapClubs.Sender")    # a name of the mod's own
        self.assertIsNone(deck.unlock_mail(deck.parse("deck/clubs.json", DOC, {"newmap"})))
        lua = deck.script([d], {("newmap", "clubs"): ("foundry_deck_newmap_clubs_unlock", 5)})
        self.assertEqual(luacheck.check(lua), [])
        self.assertIn("unlock = { clubs = { id = 'foundry_deck_newmap_clubs_unlock', posted = 7, mark = 80, vo = 'fio.xfio085', till = false } }", lua)
        # posted from the meter (a number card or a face card's contract) and on coming to the map
        meter = lua[lua.index("function foundry_DeckMeter(suit)"):]
        self.assertIn("foundry_DeckUnlock(m, suit, intel, TRUE)", meter[:meter.index("\nfunction foundry_DeckUnlock(")])
        self.assertIn("if on == m then foundry_DeckMails(m) foundry_DeckChapter(m) return end", lua)
        unlock = lua[lua.index("function foundry_DeckUnlock("):]
        self.assertIn("if not u or intel < u.mark then return end", unlock)
        self.assertIn("Mail_Post(u.id)", unlock)
        for bad in ({"subject": "a"}, {"subject": "a", "body": "b", "mark": 0}, {"subject": "a", "body": "b", "vo": "x"},
                    {"subject": "a", "body": "b", "when": 1}):
            with self.assertRaises(ValueError):
                deck.parse("deck/clubs.json", dict(DOC, unlock_mail=bad), {"newmap"})

    def test_intel_mails_as_retails_card_info(self):
        # 0.393: retail's mission_MissionComplete3 posts the contract's card's
        # mail_cardinfo_<suit><rank> (cards.lua) and writes '<suit><rank>info'
        # 'newinfo'; a mod's deck sends its next card's after each contract
        doc = {"suit": "clubs", "cards": [
            dict(DOC["cards"][0], where="in the tunnels under the old docks"),
            dict(DOC["cards"][1], intel={"subject": "Sharov", "body": "He's at the launch site.", "after": "sw_china21"}),
            {"card": "4", "name": "No Mail", "actor": "newmap_card_clubs04", "intel": False},
            {"card": "5", "name": "Off Map"},                               # no actor: not at large on the map
            DOC["cards"][2]]}
        d = deck.parse("deck/clubs.json", doc, {"newmap"})
        mails = deck.intel_mails(d)
        self.assertEqual([m[0] for m in mails], [2, 3])
        two, three = mails
        self.assertEqual(two[1:5], ("foundry_deck_newmap_clubs2_intel", "mail.senders.techgal",
                                    "MissionInfo.FoundryMail.DeckNewmapClubs2.Subject",
                                    "MissionInfo.FoundryMail.DeckNewmapClubs2.Body"))
        body = two[5]["MissionInfo.FoundryMail.DeckNewmapClubs2.Body"]
        # (his bio, made from alias, role and description, isn't repeated)
        self.assertTrue(body.startswith("We have a lead on Viktor Kassel, the Two of Clubs. Known as The Mole. "
                                        "Tunnel foreman. Runs a digging crew."), body)
        self.assertIn("Our sources put him in the tunnels under the old docks.", body)
        # a bare place, as a mod's "where": "in" it
        bare = deck.intel_mails(deck.parse("deck/clubs.json", {"suit": "clubs", "cards": [
            {"card": "2", "name": "A", "actor": "a", "where": "eastgate"}]}, {"newmap"}))[0][5]
        self.assertIn("Our sources put him in Eastgate.", bare["MissionInfo.FoundryMail.DeckNewmapClubs2.Body"])
        self.assertEqual(two[5]["MissionInfo.FoundryMail.DeckNewmapClubs2.Subject"], "Intel: Viktor Kassel, the Two of Clubs")
        self.assertEqual((three[5]["MissionInfo.FoundryMail.DeckNewmapClubs3.Body"], three[6]),
                         ("He's at the launch site.", "sw_china21"))
        for bad in ({"subject": "a"}, {"subject": "a", "body": "b", "after": "no spaces"}, {"body": "b", "when": 1}):
            with self.assertRaises(ValueError):
                deck.parse("deck/clubs.json", {"suit": "clubs", "cards": [dict(DOC["cards"][0], intel=bad)]}, {"newmap"})
        with self.assertRaises(ValueError):                              # face cards come through contracts
            deck.parse("deck/clubs.json", {"suit": "clubs", "cards": [dict(DOC["cards"][2], intel={"after": "x"})]}, {"newmap"})
        lua = deck.script([d], intel={("newmap", "clubs", 2): ("foundry_deck_newmap_clubs2_intel", 9, ""),
                                      ("newmap", "clubs", 3): ("foundry_deck_newmap_clubs3_intel", 10, "sw_china21")})
        self.assertEqual(luacheck.check(lua), [])
        self.assertIn("mail = 'foundry_deck_newmap_clubs2_intel', posted = 11, mailafter = false", lua)
        self.assertIn("mail = 'foundry_deck_newmap_clubs3_intel', posted = 12, mailafter = 'sw_china21'", lua)
        f = lua[lua.index("function foundry_DeckIntel(m, sContract)"):]
        f = f[:f.index("\nfunction ")]
        self.assertIn("Utility_WriteStringToScribbleMemory(pick.suit .. pick.rank .. 'info', 'newinfo')", f)
        self.assertIn("Utility_WriteStringToScribbleMemory('foundry_deck_' .. m .. '_' .. pick.suit .. pick.rank .. 'info', 'newinfo')", f)
        self.assertIn("Mail_Post(pick.mail)", f)
        self.assertIn("Ui_MessageBoxPrint('[interface.intelemailreceived.msg]')", f)
        self.assertLess(f.index("c.mailafter == sContract"), f.index("not c.mailafter and ok(c)"))   # pinned first
        # with intel, found within 300 m (retail's INTEL_CARD_IDENT_DIST); verified, its mail goes
        self.assertIn("'player0', c.actor, 300, TRUE)", lua)
        self.assertIn("if c.mail then Mail_Delete(c.mail) end", lua)
        # the contract's close sends it, on the map it was played on, unless "deck_mail": false
        c, _ = missions.contract("sw_china21", {"map": "newmap", "deck_mail": False}, "t", "d")
        self.assertTrue(c["nomail"])
        cs = missions.contracts_script([c])
        self.assertEqual(luacheck.check(cs), [])
        self.assertIn("nomail = true", cs)
        self.assertIn("if foundry_DeckIntel then foundry_DeckIntel(sFoundryOnMap, id) end", cs)
        self.assertFalse(missions.contract("sw_china22", {"map": "newmap"}, "t", "d")[0]["nomail"])
        ini = missions.add_mail("", "m", "s", "a", "b", deck.INTEL_FOLDER)
        self.assertIn("FolderPath\t\tmail.subject.deck", ini)

    def test_suit_after_a_contract(self):
        # "after": the suit's number cards appear once that contract is done
        d = deck.parse("deck/clubs.json", dict(DOC, after="sw_allies22"), {"newmap"})
        self.assertEqual(d["after"], "sw_allies22")
        lua = deck.script([d])
        self.assertIn("bounty = 40000, after = 'sw_allies22', till = false }", lua)
        self.assertIn("and (not c.after or Utility_ReadNumberFromScribbleMemory('foundry_done_' .. c.after))", lua)
        self.assertEqual(luacheck.check(lua), [])
        with self.assertRaises(ValueError):
            deck.parse("deck/clubs.json", dict(DOC, after=["sw_allies22"]), {"newmap"})

    def test_suit_until_a_contract(self):
        # "until": the act is over once that contract is done; its cards at large leave
        d = deck.parse("deck/clubs.json", dict(DOC, until="sw_allies21"), {"newmap"})
        self.assertEqual(d["until"], "sw_allies21")
        lua = deck.script([d])
        self.assertEqual(luacheck.check(lua), [])
        self.assertIn("till = 'sw_allies21' }", lua)
        self.assertIn("and not foundry_DeckOver(c)", lua)
        look = lua[lua.index("function foundry_DeckLook()"):]
        self.assertLess(look.index("if foundry_DeckOver(c) and Utility_DoesActorExist(c.actor) then"),
                        look.index("Actor_Remove(c.actor)"))
        with self.assertRaises(ValueError):
            deck.parse("deck/clubs.json", dict(DOC, until=3), {"newmap"})

    def test_face_found_by_name(self):
        with tempfile.TemporaryDirectory() as t:
            mod = Path(t)
            (mod / "deck").mkdir()
            (mod / "deck" / "clubs2.png").write_bytes(b"x")
            d = deck.parse("deck/clubs.json", DOC, {"newmap"}, mod)
            self.assertEqual(d["cards"][0]["face"], "deck/clubs2.png")
            self.assertEqual(d["cards"][1]["face"], "")
        self.assertEqual(deck.face_texture("Newmap", "clubs", 2), "newmap_clubs2_face")

    def test_strings_and_script(self):
        d = deck.parse("deck/clubs.json", DOC, {"newmap"})
        s = deck.strings(d)
        self.assertEqual(s["cards.clubs.2.charName"], "Viktor Kassel")
        self.assertEqual(s["cards.clubs.12.Name"], "Queen of Clubs")
        lua = deck.script([d])
        self.assertEqual(luacheck.check(lua), [])
        # number cards placed only; the face card comes through a contract
        self.assertIn("{ suit = 'clubs', rank = 2, actor = 'newmap_card_clubs02', layer = 'newmap_card_clubs02', bounty = 40000, after = false, till = false }", lua)
        self.assertIn("{ suit = 'clubs', rank = 3, actor = 'newmap_card_clubs03', layer = false, bounty = 12500, after = false, till = false }", lua)
        self.assertNotIn("rank = 12", lua)
        # retail's verify flow and the PDA's keys
        self.assertIn("mission_ObjectiveVerify{", lua)
        self.assertIn("Desktop_BeginVerify('foundry_DeckPay', p.suit, p.rank, p.state, FALSE)", lua)
        self.assertIn("suit .. rank .. 'status'", lua)
        self.assertIn("'iCurrentIntel' .. suit", lua)
        # the meter as retail's: 2-10 their rank, J/Q/K 30; shown and the map's own
        meter = lua[lua.index("function foundry_DeckMeter(suit)"):]
        self.assertIn("if rank <= 10 then intel = intel + rank else intel = intel + 30 end", meter)
        self.assertIn("'foundry_deck_' .. m .. '_iCurrentIntel' .. suit, intel", meter)
        self.assertIn("foundry_DeckMeter(c.suit)", lua[lua.index("function foundry_DeckVerified"):])
        self.assertIn("pay = c.bounty * 2", lua)        # alive pays double

    def test_others_stand_in(self):
        doc = dict(DOC, others={"name": "Unknown", "bio": "Not on this front.", "face": "deck/other.png"})
        d = deck.parse("deck/clubs.json", doc, {"newmap"})
        s = deck.others_strings(d["others"], {"clubs"})
        self.assertEqual(s["cards.spades.14.charName"], "Unknown")
        self.assertNotIn("cards.spades.2.bio", deck.others_strings(d["others"], {"clubs", "spades"}))   # a deck of its own
        self.assertEqual(s["cards.diamonds.2.bio"], "Not on this front.")
        self.assertNotIn("cards.clubs.4.charName", s)         # the deck's own suit isn't a stand-in
        self.assertEqual(deck.other_face_texture("Newmap"), "newmap_deck_other_face")
        with self.assertRaises(ValueError):
            deck.parse("deck/clubs.json", dict(DOC, others={"colour": "red"}), {"newmap"})

    def test_medevac_and_hq_respawn_checked(self):
        for medevac, hq in (({"position": [1, 2]}, None), (None, {"cups": {"position": [1, 2, 3]}}),
                            (None, {"allies": {"heading": 3}}), (None, ["allies"])):
            with self.assertRaises(ValueError):
                modbuild._move_player_start(b"", medevac, "maps/newmap.json", hq)

    def test_two_suits_on_one_map(self):
        clubs = deck.parse("deck/clubs.json", DOC, {"newmap"})
        spades = deck.parse("deck/spades.json", dict(DOC, suit="spades"), {"newmap"})
        lua = deck.script([clubs, spades])
        self.assertEqual(luacheck.check(lua), [])
        self.assertIn("newmap = { suits = { 'clubs', 'spades' }", lua)
        self.assertIn("{ suit = 'spades', rank = 2, actor = 'newmap_card_clubs02'", lua)
        self.assertIn("Utility_WriteNumberToScribbleMemory('foundry_deck_on_' .. suit, 1)", lua)
        self.assertIn("ipairs({ 'clubs', 'diamonds', 'hearts', 'spades' })", lua)

    def test_chapter_follows_the_act(self):
        # the PDA opens on 'chapter''s page and draws its bar there only: on
        # the map it's the act in play (clubs, then spades once the Ace of
        # Clubs is done), and the game's chapter is back on leaving
        from mercfoundry import luarun
        clubs = deck.parse("deck/clubs.json", dict(DOC, until="sw_allies21"), {"newmap"})
        spades = deck.parse("deck/spades.json", dict(DOC, suit="spades", after="sw_allies21"), {"newmap"})
        lua = deck.script([spades, clubs])
        self.assertEqual(luacheck.check(lua), [])
        self.assertIn("acts = { { suit = 'clubs', after = false, till = 'sw_allies21' }, "
                      "{ suit = 'spades', after = 'sw_allies21', till = false } }", lua)
        mem = {"chapter": 2}
        it = luarun.Interpreter()
        g = it.globals
        g["Utility_ReadNumberFromScribbleMemory"] = lambda k, *_: [mem.get(k) if not isinstance(mem.get(k), str) else None]
        g["Utility_ReadStringFromScribbleMemory"] = lambda k, *_: [mem.get(k) if isinstance(mem.get(k), str) else None]
        g["Utility_WriteNumberToScribbleMemory"] = lambda k, v, *_: mem.__setitem__(k, v) or []
        g["Utility_WriteStringToScribbleMemory"] = lambda k, v, *_: mem.__setitem__(k, v) or []
        g["Utility_EraseValueFromScribbleMemory"] = lambda k, *_: (mem.pop(k, None), [])[1]
        it.run(lua, "deck")
        it.call("foundry_DeckEnter", "newmap")
        self.assertEqual(mem["chapter"], 1)                     # clubs' act: clubs' page and bar
        mem["foundry_done_sw_allies21"] = 1
        it.call("foundry_DeckEnter", "newmap")                    # back to free roam after the Ace of Clubs
        self.assertEqual(mem["chapter"], 4)                     # spades' act
        it.call("foundry_DeckLeave")
        self.assertEqual(mem["chapter"], 2)                     # the game's own back
        self.assertNotIn("foundry_deck_keep_chapter_set", mem)

    def test_unlock_mail_waits_for_its_ace(self):
        # 0.460: the meter at the mark, but the ace's contract also "requires"
        # others: no mail (and no Fiona) until it's offered, then both at once
        from mercfoundry import luarun
        mail = {"subject": "The Shadow", "body": "His file is open.", "vo": "fio.xfio085"}
        d = deck.parse("deck/clubs.json", dict(DOC, unlock_mail=mail), {"newmap"})
        lua = deck.script([d], {("newmap", "clubs"): ("foundry_deck_newmap_clubs_unlock", 5)})
        mem, posted, timers = {}, [], []
        it = luarun.Interpreter()
        g = it.globals
        g["Utility_ReadNumberFromScribbleMemory"] = lambda k, *_: [mem.get(k) if not isinstance(mem.get(k), str) else None]
        g["Utility_ReadStringFromScribbleMemory"] = lambda k, *_: [mem.get(k) if isinstance(mem.get(k), str) else None]
        g["Utility_WriteNumberToScribbleMemory"] = lambda k, v, *_: mem.__setitem__(k, v) or []
        g["Mail_Post"] = lambda m, *_: posted.append(m) or []
        g["Event_RelativeTimer"] = lambda f, b, t, *_: timers.append((f, t)) or [1]
        it.run(lua, "deck")
        it.run("tFoundryContracts = { { id = 'sw_allies21', map = 'newmap', intel = { suit = 'clubs', mark = 80 },"
               " requires = { 'sw_allies24' } }, { id = 'other', map = 'newmap' } }\n"
               "function foundry_Unlocked(c)\n"
               "for i, id in c.requires do\n"
               "if not Utility_ReadNumberFromScribbleMemory('foundry_done_' .. id) then return false end\n"
               "end\n"
               "return true\n"
               "end\n", "contracts")
        it.call("foundry_DeckUnlock", "newmap", "clubs", 84, True)
        self.assertEqual(posted, [])                                  # its giver isn't there yet
        self.assertEqual(timers, [])
        mem["foundry_done_sw_allies24"] = 1                           # the required contract done
        it.call("foundry_DeckUnlock", "newmap", "clubs", 84, False)   # (foundry_DeckMails, back on the map)
        self.assertEqual(posted, ["foundry_deck_newmap_clubs_unlock"])
        self.assertEqual(timers, [("foundry_DeckUnlockVo", 8)])       # Fiona once the level is in
        it.call("foundry_DeckUnlock", "newmap", "clubs", 84, True)
        self.assertEqual(len(timers), 1)                              # the first time only
        # and foundry_ReturnFromContract looks again when a contract ends
        self.assertIn("if done and sFoundryOnMap and foundry_DeckMails then foundry_DeckMails(sFoundryOnMap) end",
                      missions.contracts_script([]))

    def test_unlock_mail_not_resent_after_until(self):
        # 0.474: once the suit's "until" contract is done (it may delete the
        # mail, as Tunnel Rat does the clubs'), coming to the map doesn't post it again
        from mercfoundry import luarun
        mail = {"subject": "The Shadow", "body": "His file is open."}
        d = deck.parse("deck/clubs.json", dict(DOC, unlock_mail=mail, until="sw_allies21"), {"newmap"})
        lua = deck.script([d], {("newmap", "clubs"): ("foundry_deck_newmap_clubs_unlock", 5)})
        self.assertIn("till = 'sw_allies21' } }", lua)
        self.assertEqual(luacheck.check(lua), [])
        mem, posted = {"iCurrentIntelclubs": 90}, []
        it = luarun.Interpreter()
        g = it.globals
        g["Utility_ReadNumberFromScribbleMemory"] = lambda k, *_: [mem.get(k) if not isinstance(mem.get(k), str) else None]
        g["Utility_ReadStringFromScribbleMemory"] = lambda k, *_: [mem.get(k) if isinstance(mem.get(k), str) else None]
        g["Utility_WriteNumberToScribbleMemory"] = lambda k, v, *_: mem.__setitem__(k, v) or []
        g["Mail_Post"] = lambda m, *_: posted.append(m) or []
        g["Event_RelativeTimer"] = lambda f, b, t, *_: [1]
        it.run(lua, "deck")
        it.call("foundry_DeckMails", "newmap")
        self.assertEqual(posted, ["foundry_deck_newmap_clubs_unlock"])
        mem["foundry_done_sw_allies21"] = 1
        posted.clear()
        it.call("foundry_DeckMails", "newmap")
        self.assertEqual(posted, [])

    def test_dormant_card_watched_wakes_and_registers(self):
        # 0.532: Utility_DoesActorExist is false for a dormant actor; a card far from the
        # player is still watched (its id), wakes, gets its verify objective, and a verify registers
        from mercfoundry import luarun
        d = deck.parse("deck/clubs.json", DOC, {"newmap"})
        lua = deck.script([d])
        self.assertEqual(luacheck.check(lua), [])
        mem, log, events, objs, read, verify = {}, [], [], [], [], []
        live = set()
        it = luarun.Interpreter()
        g = it.globals
        g["Foundry_Log"] = lambda m, *_: log.append(m) or []
        g["Utility_ReadNumberFromScribbleMemory"] = lambda k, *_: [mem.get(k) if not isinstance(mem.get(k), str) else None]
        g["Utility_ReadStringFromScribbleMemory"] = lambda k, *_: [mem.get(k) if isinstance(mem.get(k), str) else None]
        g["Utility_WriteNumberToScribbleMemory"] = lambda k, v, *_: mem.__setitem__(k, v) or []
        g["Utility_WriteStringToScribbleMemory"] = lambda k, v, *_: mem.__setitem__(k, v) or []
        g["Utility_LoadUtilityScript"] = lambda *_: []
        g["Utility_ReadLevelFile"] = lambda l, *_: read.append(l) or []
        g["Utility_DoesActorExist"] = lambda a, *_: [a in live]
        # known once its layer is read (clubs3 has no layer: placed in the map's own)
        g["Utility_GetActorAsInt"] = lambda a, *_: [{"newmap_card_clubs02": 2 if read else None,
                                                     "newmap_card_clubs03": 3}.get(a)]
        g["Utility_GetDistanceBetweenActors"] = lambda a, b, *_: [212.4]
        g["Utility_GetStringById"] = lambda k, *_: [k]
        g["Event_ActorIsDormant"] = lambda f, b, a, dorm, *_: events.append((f, a, dorm)) or [len(events)]
        g["Event_RelativeTimer"] = lambda *_: [99]
        g["Event_CancelEvent"] = lambda *_: []
        g["Event_ActorInFocus"] = lambda *_: [7]
        g["Event_ActorToActorProximity"] = lambda *_: [8]
        g["mission_ObjectiveVerify"] = lambda t, *_: objs.append(t) or []
        g["mission_RemoveObjective"] = lambda *_: []
        g["Mail_Delete"] = lambda *_: []
        g["Desktop_BeginVerify"] = lambda *a: verify.append(a[1:4]) or []
        paid = []
        g["Player_AdjustMoney"] = lambda n, *_: paid.append(n) or []
        it.run(lua, "deck")
        it.call("foundry_DeckArm", "newmap", "free roam")
        self.assertEqual(read, ["newmap_card_clubs02"])
        self.assertIn("deck: clubs2 (newmap_card_clubs02): layer newmap_card_clubs02 read: its actor is in the world", log)
        # both dormant (not live), both watched
        self.assertEqual([e[1] for e in events], ["newmap_card_clubs02", "newmap_card_clubs03"])
        self.assertIn("deck: clubs2 watched: dormant, distance unknown (dormant); marked when it wakes", log)
        live.add("newmap_card_clubs02")
        live.add("player0")
        it.call("foundry_DeckWake", "newmap_card_clubs02", False)
        self.assertIn("deck: clubs2 woke, 212 m from the player", log)
        self.assertEqual(len(objs), 1)
        self.assertTrue(any(m.startswith("deck: clubs2 marker on: awake") and m.endswith("212 m from the player") for m in log))
        it.call("foundry_DeckVerified", "newmap_card_clubs02", False)
        self.assertEqual(mem["clubs2status"], "captured")
        self.assertEqual(verify, [("clubs", 2, "captured")])
        # 0.603: paid once: by its callback, or by the timer if that never comes
        it.call("foundry_DeckPayTick")
        self.assertEqual(paid, [])
        for _ in range(8):
            it.call("foundry_DeckPayTick")
        it.call("foundry_DeckPay")
        self.assertEqual(paid, [80000])
        self.assertIn("deck: clubs2 captured, intel clubs 2, PDA updated (clubs2status captured), bounty 80000", log)
        # armed again (a contract closed): watched afresh
        n = len(events)
        it.call("foundry_DeckArm", "newmap", "free roam")
        self.assertEqual([e[1] for e in events[n:]], ["newmap_card_clubs03"])   # the verified one isn't
        # 0.615: a contract's end reads the script again in the same state and arms again:
        # the watch before it is cancelled, and a card is shown, screened and paid once
        cancelled = []
        g["Event_CancelEvent"] = lambda h, *_: cancelled.append(h) or []
        for _ in range(3):
            n = len(events)
            it.run(lua, "deck")
            it.call("foundry_DeckArm", "newmap", "free roam")
            self.assertEqual([e[1] for e in events[n:]], ["newmap_card_clubs03"])
            self.assertIn(n, cancelled)                    # the last watch's handle
        live.add("newmap_card_clubs03")
        for _ in range(4):                                 # every watch left over would call this
            it.call("foundry_DeckWake", "newmap_card_clubs03", False)
        self.assertEqual(len(objs), 2)
        paid.clear()
        for _ in range(4):
            it.call("foundry_DeckVerified", "newmap_card_clubs03", False)
            for _ in range(9):
                it.call("foundry_DeckPayTick")
            it.call("foundry_DeckPay")
        self.assertEqual((len(verify), len(paid)), (2, 1))

    def test_map_and_free_roam_hooks(self):
        text = modbuild.map_script("newmap", {}, [], deck=True)
        self.assertIn("Utility_LoadUtilityScript('foundry_deck')\nfoundry_DeckEnter('newmap')\nfoundry_DeckArm('newmap')",
                      text)
        with_contacts = modbuild.map_script("newmap", {}, [], contacts=True, deck=True)
        free = with_contacts[with_contacts.index("function foundry_newmap_FreeRoamNow()"):]
        self.assertIn("foundry_DeckEnter('newmap')", free.split("\nfunction ")[0])
        # 0.528: a contract's load arms the number cards too, after the mission start
        start = with_contacts[:with_contacts.index("function ")]
        self.assertIn("if not bFoundryDeckArmed then\nUtility_LoadUtilityScript('foundry_deck')\nfoundry_DeckEnter('newmap')\n"
                      "foundry_DeckArm('newmap', 'during contract ' .. tostring(Utility_ReadStringFromScribbleMemory('full_mission_id')))",
                      with_contacts)
        self.assertEqual(luacheck.check(with_contacts), [])
        layers = missions.layers_script([], deck=True)
        self.assertIn("foundry_DeckLeave()", layers)
        self.assertEqual(luacheck.check(layers), [])


if __name__ == "__main__":
    unittest.main()
