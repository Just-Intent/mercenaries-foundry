"""Lua 5.0's compile-time limits (0.548)."""
import unittest

from mercfoundry import lua50limits as L


class LimitTests(unittest.TestCase):
    def test_within_the_limits(self):
        self.assertEqual(L.check("local " + ", ".join(f"a{i}" for i in range(200))), [])
        self.assertEqual(L.check("x = " + " .. ".join(["'a'"] * 150)), [])
        self.assertEqual(L.check("".join(f"local u{i} = {i}\n" for i in range(32))
                                 + "function f() return " + " + ".join(f"u{i}" for i in range(32)) + " end"), [])

    def test_locals(self):
        p = L.check("local " + ", ".join(f"a{i}" for i in range(201)))
        self.assertIn("201 local variables at once: Lua 5.0 allows 200", p[0])
        # a block's locals end with it
        self.assertEqual(L.check("".join("do local " + ", ".join(f"a{i}" for i in range(150)) + " end\n"
                                         for _ in range(3))), [])

    def test_upvalues_pass_through_functions_between(self):
        src = ("".join(f"local u{i} = {i}\n" for i in range(33))
               + "function f() return function() return " + " + ".join(f"u{i}" for i in range(33)) + " end end")
        p = L.check(src)
        self.assertEqual(len(p), 2)          # f carries them for the function inside it
        self.assertTrue(all("33 outer locals: Lua 5.0 allows 32" in x for x in p))

    def test_a_long_concatenation(self):
        p = L.check("x = " + " .. ".join(["'a'"] * 260))
        self.assertIn("nested 201 deep", p[0])
        self.assertIn("260 registers", p[1])

    def test_many_arguments(self):
        self.assertIn("needs about 261 registers", L.check("f(" + ", ".join(["1"] * 260) + ")")[0])

    def test_big_tables_flush(self):
        # positional fields are stored every 32, so a long list is fine
        self.assertEqual(L.check("t = { " + ", ".join(["1"] * 5000) + " }"), [])

    def test_not_parsing_is_luachecks_job(self):
        self.assertEqual(L.check("if then"), [])


if __name__ == "__main__":
    unittest.main()
