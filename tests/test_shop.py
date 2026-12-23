import unittest

from mercfoundry import shop

GAME_INI = ("[ShopItem]\r\nTemplate_object_name\ttemplate_support_p_surgicalstrike\r\nCategory\t\tWeapon\r\n"
            "Texture\t\t\tshop_surgicalstrike\r\nDefaultPrice\t\t50000\r\n\r\n"
            "[ShopItem]\r\nTemplate_object_name\ttemplate_support_deliverStolenCivCar\r\nCategory\t\tVehicle\r\n"
            "Texture\t\t\tshop_civcar\r\nDefaultPrice\t\t5000\r\n")
PROPS = {
    "template_support_p_surgicalstrike": {"ammo": "template_sam_p_surgicalstrike", "hudtexturename": "SupportIconX1Y2"},
    "template_sam_p_surgicalstrike": {"airstrikename": "template_allies_support_tornado", "monetarycost": "50000"},
    "template_support_deliverstolenciv car".replace(" ", ""): {"ammo": "template_sam_deliverStolenCivCar"},
    "template_sam_deliverstolencivcar": {"deliveryhelicoptertemplatename": "template_mafia_cargocopter",
                                         "spawnobjecttemplatename": "template_civ_80civic_empty"},
}


def props_of(t):
    return PROPS.get(t.lower())


def doc(*items):
    return {"shop": {"items": list(items)}}


class ShopTest(unittest.TestCase):
    def items(self, *its):
        return shop.items("maps/newmap.json", "newmap", doc(*its))

    def test_names_and_unlocks(self):
        it = self.items({"id": "hermes", "from": "template_support_p_surgicalstrike", "name": "Hermes",
                         "price": 90000, "unlock": "intel spades 80"})[0]
        self.assertEqual(it["weapon"], "template_support_newmap_hermes")
        self.assertEqual(it["ammo"], "template_sam_newmap_hermes")
        self.assertEqual(it["unlock"], ("intel", "spades", 80))
        self.assertEqual(shop.parse_unlock("w", "after sw_mafia20"), ("after", "sw_mafia20"))
        self.assertEqual(shop.parse_unlock("w", None), ("start",))
        with self.assertRaises(ValueError):
            shop.parse_unlock("w", "when it rains")
        with self.assertRaises(ValueError):
            self.items({"id": "a b", "from": "template_x", "name": "x", "price": 1})
        with self.assertRaises(ValueError):
            self.items({"id": "a", "from": "template_x", "name": "x", "price": "lots"})

    def test_template_entries(self):
        its = self.items({"id": "hermes", "from": "template_support_p_surgicalstrike", "name": "Hermes",
                          "price": 90000, "aircraft": "template_newmap_hermes"},
                         {"id": "taxi", "from": "template_support_deliverStolenCivCar", "name": "Taxi",
                          "price": 15000, "load": "template_newmap_taxi_empty"})
        known = {"template_newmap_hermes", "template_newmap_taxi_empty"}
        out = shop.template_entries(its, shop.catalogue_blocks(GAME_INI), props_of, lambda t: t.lower() in known)
        ammo, weapon = out[0], out[1]
        self.assertEqual(ammo, {"template": "template_sam_p_surgicalstrike", "as": "template_sam_newmap_hermes",
                                "set": {"MonetaryCost": "90000", "AirstrikeName": "template_newmap_hermes"}})
        self.assertEqual(weapon["set"]["Ammo"], "template_sam_newmap_hermes")
        self.assertEqual(weapon["set"]["HudTextureName"], "SupportIconX1Y2")
        self.assertEqual(out[2]["set"]["spawnObjectTemplateName"], "template_newmap_taxi_empty")
        self.assertEqual(its[1]["category"], "Vehicle")
        self.assertEqual(its[1]["picture"], "shop_civcar")
        # an airstrike's aircraft on a delivery, a missing load, a non-shop "from"
        bad = self.items({"id": "x", "from": "template_support_deliverStolenCivCar", "name": "X", "price": 1,
                          "aircraft": "template_newmap_hermes"})
        with self.assertRaises(ValueError):
            shop.template_entries(bad, shop.catalogue_blocks(GAME_INI), props_of, lambda t: True)
        bad = self.items({"id": "x", "from": "template_support_deliverStolenCivCar", "name": "X", "price": 1,
                          "load": "template_nothing"})
        with self.assertRaises(ValueError):
            shop.template_entries(bad, shop.catalogue_blocks(GAME_INI), props_of, lambda t: False)
        bad = self.items({"id": "x", "from": "template_support_p_carpetbomb", "name": "X", "price": 1})
        with self.assertRaises(ValueError):
            shop.template_entries(bad, shop.catalogue_blocks(GAME_INI), props_of, lambda t: True)

    def test_prices_by_contract(self):
        # 0.623: "price_after" on the store and on an item, the last one done of each
        from mercfoundry import luacheck, luarun
        its = shop.items("maps/newmap.json", "newmap", {"shop": {
            "price_after": {"sw_a1": 0.8, "sw_a2": 0.5}, "items": [
                {"id": "one", "from": "template_x", "name": "One", "price": 100},
                {"id": "two", "from": "template_x", "name": "Two", "price": 100, "price_after": {"SW_a1": 1.5}}]}})
        lua = shop.lua("p_", "newmap", its)
        self.assertEqual(luacheck.check(lua), [])
        for done, want in ((set(), {"one": 1, "two": 1}), ({"sw_a1"}, {"one": 0.8, "two": 1.2}),
                           ({"sw_a1", "sw_a2"}, {"one": 0.5, "two": 0.75})):
            it, got = luarun.Interpreter(), {}
            it.globals.update({
                "Utility_ReadNumberFromScribbleMemory": lambda k, *_: (1.0 if k[13:] in done else None,),
                "Event_RelativeTimer": lambda *_: (), "Shop_UnlockItem": lambda *_: (),
                "Utility_WriteNumberToScribbleMemory": lambda *_: (),
                "Foundry_ShopPrice": lambda w, a, f: (got.__setitem__(w[-3:], round(f, 6)), self.assertIn("_sam_", a), ())[2]})
            it.run(lua, "shop")
            it.call("p_Shop")
            self.assertEqual(got, want)
            got.clear()
            it.call("p_ShopUnlocks")                     # and every 5 s
            self.assertEqual(got, want)
        plain = self.items({"id": "one", "from": "template_x", "name": "One", "price": 100})
        self.assertNotIn("ShopPrice", shop.lua("p_", "newmap", plain))
        for bad in ([], {"sw_a1": -1}, {"a b": 1}, {"sw_a1": "0.5"}):
            if bad != []:
                with self.assertRaises(ValueError):
                    self.items({"id": "one", "from": "template_x", "name": "One", "price": 1, "price_after": bad})

    def test_catalogue_strings_lua(self):
        its = self.items({"id": "hermes", "from": "template_support_p_surgicalstrike", "name": "Hermes",
                          "short": "A drone.", "price": 90000, "unlock": "after sw_allies21"})
        shop.template_entries(its, shop.catalogue_blocks(GAME_INI), props_of, lambda t: True)
        text = shop.catalogue_text(GAME_INI, its)
        blocks = shop.catalogue_blocks(text)
        self.assertEqual(len(blocks), 3)
        self.assertEqual(blocks[2]["Template_object_name"], "template_support_newmap_hermes")
        self.assertEqual(blocks[2]["DefaultPrice"], "90000")
        self.assertIn("\r\n", text)
        s = shop.strings(its)
        self.assertEqual(s["support.newmap.hermes"], "Hermes")
        self.assertEqual(s["shop.newmap.hermes.short"], "A drone.")
        self.assertEqual(s["shop.newmap.hermes.long"], "A drone.")
        lua = shop.lua("foundry_newmap_", "newmap", its)
        self.assertIn("Foundry_MapShop('template_support_newmap_hermes')", lua)
        self.assertIn("Utility_ReadNumberFromScribbleMemory('foundry_done_sw_allies21')", lua)
        # unlocked as often as the shop's own list lacks it (a load replaces the list)
        self.assertIn("foundry_newmap_ShopUnlock('template_support_newmap_hermes')", lua)
        self.assertIn("if Foundry_ShopUnlocked then have = Foundry_ShopUnlocked(t) end", lua)
        # what the save unlocked before is restored as Shop() runs, not 2 s in
        # (a trip's store looked empty until the first look)
        body = lua[lua.index("function foundry_newmap_Shop()"):]
        body = body[:body.index("Event_RelativeTimer")]
        self.assertIn("Foundry_ShopRestore('template_support_newmap_hermes')", body)
        self.assertIn("Utility_ReadNumberFromScribbleMemory('foundry_shop_template_support_newmap_hermes')", body)
        from mercfoundry import luacheck
        self.assertEqual(luacheck.check(lua), [])
        with self.assertRaises(ValueError):
            shop.catalogue_text(GAME_INI * 64, its)
        # the game's lock is left alone unless "open": then Foundry Console opens it here only
        self.assertNotIn("Shop_SetShopLocked", lua)
        self.assertNotIn("Foundry_MapShopOpen", lua)
        self.assertIn("Foundry_MapShopOpen()", shop.lua("foundry_newmap_", "newmap", its, True))
        self.assertEqual(shop.is_open("w", {"shop": {"open": True, "items": []}}), (True, "ignore"))
        self.assertFalse(shop.is_open("w", {"shop": {"items": []}}))
        with self.assertRaises(ValueError):
            shop.is_open("w", {"shop": {"open": "yes", "items": []}})
        # 0.421: an unlock rule, locked until it's met, the game's mood check kept
        rule = shop.is_open("w", {"shop": {"open": "after sw_mafia20", "items": []}})
        self.assertEqual(rule, (("after", "sw_mafia20"), "game"))
        self.assertEqual(shop.is_open("w", {"shop": {"open": True, "mood": "game"}}), (True, "game"))
        for bad in ({"open": True, "mood": "friendly"}, {"mood": "game"}):
            with self.assertRaises(ValueError):
                shop.is_open("w", {"shop": bad})
        ruled = shop.lua("foundry_newmap_", "newmap", its, rule)
        self.assertEqual(luacheck.check(ruled), [])
        fn = ruled[ruled.index("function foundry_newmap_ShopOpenRule()"):]
        fn = fn[:fn.index("\nend\n")]
        self.assertIn("Utility_ReadNumberFromScribbleMemory('foundry_done_sw_mafia20')", fn)
        self.assertIn("Foundry_MapShopOpen('game')", fn)
        self.assertIn("Foundry_MapShopLock()", fn)
        for f in ("function foundry_newmap_Shop()", "function foundry_newmap_ShopUnlocks()"):
            body = ruled[ruled.index(f):]
            self.assertIn("foundry_newmap_ShopOpenRule()", body[:body.index("\nend\n")])
        self.assertIn("Foundry_MapShopOpen()", shop.lua("foundry_newmap_", "newmap", its, (True, "ignore")))
        self.assertIn("Foundry_MapShopOpen('game')", shop.lua("foundry_newmap_", "newmap", its, (True, "game")))

    def test_load_list(self):
        text = "[model]\r\nload a\r\n\r\n[texture]\r\nload shop_x\r\n"
        new = shop.add_textures_to_list(text, ["shop_x", "shop_y", "shop_y"])
        self.assertEqual(new.lower().count("load shop_y"), 1)
        self.assertIsNone(shop.add_textures_to_list(new, ["shop_y"]))


if __name__ == "__main__":
    unittest.main()
