"""A map's day and night, its decline and its crowds (0.621): sky.cycle and the
text it makes, and Foundry Console's side (sky_cycle.h) compiled against plain
memory, with the game's own fade (0x16E5B0, 0x16FB00) played beside it."""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from mercfoundry import sky

ROOT = Path(__file__).resolve().parents[1]
HEADER = ROOT / "plugins/foundry-console/sky_cycle.h"

DOC = {"cycle": {"day_minutes": 24, "start": 9,
                 "hours": {"5": {"preset": "dawn", "fade": 1, "night": 0.4, "sun": {"bearing": 100, "height": 10}},
                           "8": {"preset": "day", "fade": 1, "sun": {"bearing": 170, "height": 50}},
                           "17": {"preset": "dusk", "fade": 2, "night": 0.4, "people": 0.5,
                                  "sun": {"bearing": 260, "height": 10},
                                  "fog": {"colour": [200, 100, 50], "start": 300, "end": 900}},
                           "19.5": {"preset": "night", "fade": 1, "night": 1, "people": 0.2, "vehicles": 0,
                                    "sun": {"bearing": 180, "height": 40}}}},
       "decline": {"light_day": 0.5, "light_night": 0.5, "grey": 1, "people": 0.5},
       "glow": {"lamp_on": 1, "tv": 0.5}}

PRELUDE = r'''
#define _CRT_SECURE_NO_WARNINGS
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define MERC_PLUGIN_CALL
#define CHECK(x) do { if (!(x)) { printf("line %d: %s\n", __LINE__, #x); return 1; } } while (0)
static unsigned char memory[0x1000000];
typedef struct { uint32_t esp; } MercHookContext;
typedef struct { uint32_t eax; double st0; } MercGuestCall;
static int playing = 1;
static char said[256];
static int rd(void *c, uint32_t a, void *p, size_t n) { (void)c; memcpy(p, memory + a, n); return 1; }
static int wr(void *c, uint32_t a, const void *p, size_t n) { (void)c; memcpy(memory + a, p, n); return 1; }
static void lg(void *c, const char *s) { (void)c; snprintf(said, sizeof(said), "%s", s); }
static int scratch_(void *c, uint32_t *a, uint32_t *n) { (void)c; *a = 0x900000u; *n = 256; return 1; }
static int in_(void *c) { (void)c; return playing; }
static struct { void *context; int (*read_guest)(void *, uint32_t, void *, size_t);
    int (*write_guest)(void *, uint32_t, const void *, size_t); void (*log)(void *, const char *);
    int (*guest_scratch)(void *, uint32_t *, uint32_t *); int (*in_gameplay)(void *); }
    host_ = {0, rd, wr, lg, scratch_, in_}, *host = &host_;
#define FOG_START 0x0030F278u
#define FOG_END 0x0030F27Cu
#define FOG_COLOUR 0x0030F280u
static uint32_t fog_was_colour;
static double fog_map[5] = {100, 100, 100, 600, 1400};
static void fog_keep(void) {}
static uint32_t hash_name(const char *s) { uint32_t h = 0x811C9DC5u; while (*s) h = (h ^ (unsigned char)*s++) * 0x1000193u; return h; }
/* the script's values, and a command's arguments and results */
static struct { uint32_t key; float v; } values[16];
static double args_[4], pushed[4];
static int nargs, npushed;
static const char *text_arg;
#define MF_FN_Lua_ArgString 1u
#define MF_FN_Lua_ArgNumber 2u
#define MF_FN_lua_gettop 3u
#define MF_FN_lua_toboolean 4u
#define MF_FN_Lua_PushBool 5u
static int guest(uint32_t fn, uint32_t self, unsigned n, const uint32_t *a, MercGuestCall *c)
{
    (void)self; (void)n;
    memset(c, 0, sizeof(*c));
    if (fn == MF_FN_Lua_ArgString) { strcpy((char *)memory + 0xA00000, text_arg); c->eax = 0xA00000; }
    if (fn == MF_FN_Lua_ArgNumber) c->st0 = args_[a[1] - 1];
    if (fn == 0x122000u) for (int i = 0; i < 16; i++) if (values[i].key == a[0]) { memcpy(memory + a[1], &values[i].v, 4); c->eax = 1; }
    if (fn == 0x121DA0u) for (int i = 0; i < 16; i++) if (!values[i].key || values[i].key == a[0]) {
        values[i].key = a[0]; memcpy(&values[i].v, &a[1], 4); break; }
    return 1;
}
static uint32_t lua_call(uint32_t fn, unsigned n, const uint32_t *a)
{
    (void)n;
    if (fn == MF_FN_lua_gettop) return (uint32_t)nargs;
    if (fn == MF_FN_lua_toboolean) return args_[0] != 0;
    if (fn == MF_FN_Lua_PushBool) pushed[npushed++] = a[1];
    return 0;
}
static void push_number(uint32_t L, double v) { (void)L; pushed[npushed++] = v; }
'''

HARNESS = r'''
#define NEAR(a, b) (fabs((double)(a) - (double)(b)) < 0.02)
static uint32_t U(uint32_t a) { uint32_t v; memcpy(&v, memory + a, 4); return v; }
static float FL(uint32_t a) { float v; memcpy(&v, memory + a, 4); return v; }
static uint8_t drawn[SKY_PRESET_BYTES];
/* the game's 0x16E5B0, as far as its presets go */
static void frame(float dt)
{
    MercHookContext c = {0x800000u};
    memcpy(memory + 0x800004u, &dt, 4);
    sky_before(NULL, &c);
    float left = FL(SKY_FADE_LEFT) - dt, total = FL(SKY_FADE_TOTAL);
    if (left < 0) left = 0;
    memcpy(memory + SKY_FADE_LEFT, &left, 4);
    const uint8_t *cur = memory + SKY_PRESETS + SKY_PRESET_BYTES * U(SKY_CURRENT);
    float r = total > 0 ? left / total : 0;
    if (r > 0) sky_mix_preset(drawn, cur, memory + SKY_BEFORE, r);
    else memcpy(drawn, cur, SKY_PRESET_BYTES);
    uint32_t sun, ambient;
    memcpy(&sun, drawn + 0x1C, 4); memcpy(&ambient, drawn + 0x20, 4);
    sun = sun >> 1 & 0x7F7F7F; ambient = (ambient >> 1 & 0x7F7F7F) | 0x80000000u;
    memcpy(memory + SKY_LIGHT_SUN, &sun, 4); memcpy(memory + SKY_LIGHT_AMBIENT, &ambient, 4);
}
/* the game's 0x16FB00: a preset wanted or not */
static void want(uint32_t i, int on)
{
    memory[SKY_WANTED + i] = (uint8_t)(memory[SKY_WANTED + i] + on);
    uint32_t cur = U(SKY_CURRENT), next = 0;
    for (uint32_t k = 0; k < U(SKY_COUNT); k++) if (memory[SKY_WANTED + k]) next = k;
    if (next == cur) return;
    float total = FL(SKY_FADE_TOTAL), r = total > 0 ? FL(SKY_FADE_LEFT) / total : 0;
    uint8_t m[SKY_PRESET_BYTES];
    sky_mix_preset(m, memory + SKY_PRESETS + SKY_PRESET_BYTES * cur, memory + SKY_BEFORE, r);
    memcpy(memory + SKY_BEFORE, m, sizeof(m));
    memcpy(memory + SKY_CURRENT, &next, 4);
    memcpy(memory + SKY_FADE_TOTAL, memory + SKY_PRESETS + SKY_PRESET_BYTES * next + 0x40, 4);
    memcpy(memory + SKY_FADE_LEFT, memory + SKY_FADE_TOTAL, 4);
}
static void preset(uint32_t i, const char *name, uint32_t grey, uint32_t texture)
{
    uint8_t *p = memory + SKY_PRESETS + SKY_PRESET_BYTES * i;
    uint32_t h = hash_name(name), c = grey * 0x010101u;
    float fade = 2.0f;
    memset(p, 0, SKY_PRESET_BYTES);
    memcpy(p, &h, 4); memcpy(p + 0x1C, &c, 4); memcpy(p + 0x20, &c, 4); memcpy(p + 0x28, &texture, 4); memcpy(p + 0x40, &fade, 4);
}
static unsigned lit(void) { return drawn[0x20]; }
static uint32_t shown(void) { uint32_t v; memcpy(&v, drawn + 0x28, 4); return v; }
static void call(int (*f)(void *, uint32_t), int n, double a, double b) { nargs = n; args_[0] = a; args_[1] = b; npushed = 0; f(NULL, 0); }
static void run(double hours) { for (int i = 0; i < (int)(hours * 600 + 0.5); i++) frame(0.1f); }   /* 24 minutes a day: an hour a minute */
int main(void)
{
    uint8_t loaded[5 * SKY_PRESET_BYTES];
    uint32_t n = 5;
    memcpy(memory + SKY_COUNT, &n, 4);
    preset(0, "day", 200, 1); preset(1, "dawn", 100, 2); preset(2, "dusk", 80, 3); preset(3, "night", 20, 4); preset(4, "room", 50, 5);
    memcpy(loaded, memory + SKY_PRESETS, sizeof(loaded));
    memory[SKY_WANTED] = 1;
    { float down = -0.766f; memcpy(memory + SKY_SUN + 4, &down, 4); }   /* the map's sun, 50 degrees up */
    frame(0.1f); CHECK(lit() == 200);                         /* no cycle: the game's */
    call(cmd_hour, 0, 0, 0); CHECK(npushed == 0);
    text_arg = TEXT;
    call(cmd_sky_cycle, 1, 0, 0); CHECK(pushed[0] == 1 && sky_count == 4);
    frame(0.0f); CHECK(lit() == 200 && shown() == 1);
    CHECK(U(FOG_COLOUR) == 0x646464 && NEAR(FL(FOG_START), 600));
    frame(0.0f); CHECK(U(GROUND_LIGHT) == 0x47524E44u && NEAR(FL(GROUND_LIGHT + 4), 1.0));     /* as baked by day */
    CHECK(U(GROUND_GLOW + 12) == 2 && U(GROUND_GLOWS + 8) == hash_name("tv") && FL(GROUND_GLOWS + 12) == 0.5f);
    run(8); CHECK(NEAR(sky_hour, 17.0));
    run(1); CHECK(lit() >= 139 && lit() <= 141);              /* half way to dusk */
    CHECK(NEAR(FL(CROWD_SCALE + 4), 0.75) && U(CROWD_SCALE) == 0x43525744u);
    CHECK(NEAR(FL(FOG_START), 450));
    run(1.4); CHECK(lit() == 80 && shown() == 3 && NEAR(FL(FOG_END), 900));
    run(1.6); CHECK(FL(GROUND_LIGHT + 4) >= 0.08f && FL(GROUND_LIGHT + 4) < 0.12f && FL(GROUND_GLOW) > 8.0f);
    CHECK(lit() == 20 && shown() == 4 && NEAR(sky_night, 1) && FL(CROWD_SCALE + 8) == 0);
    /* into an HQ: its own light, and the clock stands */
    double was = sky_hour;
    want(4, 1); run(0.05); CHECK(lit() == 50 && NEAR(sky_hour, was));
    CHECK(!memcmp(loaded, memory + SKY_PRESETS, sizeof(loaded)));   /* every preset as it was */
    want(4, -1); frame(0.1f); CHECK(lit() > 40 && lit() < 50);      /* the game's fade back */
    run(0.1); CHECK(lit() == 20 && sky_hour > was);
    /* the hour set, held, and a cutscene */
    call(cmd_set_hour, 1, 12, 0); frame(0.1f); CHECK(lit() == 200 && sky_day == 1);
    call(cmd_hold_hour, 1, 1, 0); run(1); CHECK(NEAR(sky_hour, 12));
    call(cmd_hold_hour, 1, 0, 0); cinematic_start(NULL, NULL); run(1); CHECK(NEAR(sky_hour, 12));
    cinematic_end(NULL, NULL); playing = 0; run(1); CHECK(NEAR(sky_hour, 12)); playing = 1;
    /* the sun over the roofs, travelling down */
    CHECK(FL(SKY_SUN + 4) < 0 && NEAR(sqrt(FL(SKY_SUN) * FL(SKY_SUN) + FL(SKY_SUN + 4) * FL(SKY_SUN + 4) + FL(SKY_SUN + 8) * FL(SKY_SUN + 8)), 1));
    /* the decline over ten seconds */
    call(cmd_set_decline, 2, 1, 10); run(5.0 / 60); CHECK(sky_decline_now > 0.45 && sky_decline_now < 0.55);
    run(0.2); CHECK(sky_decline_now == 1 && lit() == 100 && NEAR(FL(CROWD_SCALE + 4), 0.5));
    call(cmd_crowd_scale, 2, 0.5, 1); frame(0.1f); CHECK(NEAR(FL(CROWD_SCALE + 4), 0.25));
    /* saved, and there again as the map loads */
    sky_save(); was = sky_hour;
    sky_forget(); CHECK(U(CROWD_SCALE) == 0 && U(GROUND_LIGHT) == 0 && !sky_count);
    memcpy(memory + SKY_PRESETS, loaded, sizeof(loaded));
    call(cmd_sky_cycle, 1, 0, 0);
    CHECK(NEAR(sky_hour, was) && sky_day == 1 && sky_decline_now == 1 && crowd_people == 0.5);
    /* round midnight */
    call(cmd_set_hour, 1, 23.9, 0); run(0.3); CHECK(sky_hour < 0.3 && sky_day == 2 && lit() == 10);
    run(5.3); CHECK(sky_hour > 5.4 && lit() > 20 && lit() < 50);
    text_arg = "h 5 oops"; call(cmd_sky_cycle, 1, 0, 0); CHECK(pushed[0] == 0 && !sky_count);
    printf("PASS\n");
    return 0;
}
'''


class SkyCycleTest(unittest.TestCase):
    def test_checked(self):
        c = sky.cycle(DOC)
        self.assertEqual([h["at"] for h in c["hours"]], [5, 8, 17, 19.5])
        self.assertIn("h 17 2 dusk 0.4 0.5 1 1 200 100 50 300 900 1 260 10", sky.cycle_text(c))
        self.assertTrue(sky.cycle_text(c).endswith(";g lamp_on 1;g tv 0.5"))
        self.assertEqual(sky.cycle(dict(DOC, glow=["a", "b"]))["glow"], {"a": 1, "b": 1})
        self.assertIsNone(sky.cycle({"base": {}}))
        good = {"5": "a", "19": "b"}
        for doc, what in (({"decline": {}}, "goes with"), ({"cycle": {"hours": {"5": "a"}}}, "2 to 16"),
                          ({"cycle": {"hours": {"25": "a", "5": "b"}}}, "under 24"),
                          ({"cycle": {"hours": {"5": {"preset": "a", "fade": 20}, "19": "b"}}}, "takes 20 hours"),
                          ({"cycle": {"hours": {"5": {"preset": "a", "nihgt": 1}, "19": "b"}}}, "preset's name"),
                          ({"cycle": {"hours": {"5": {"preset": "a", "sun": {"bearing": 1, "height": 5}}, "19": "b"}}},
                           "every hour"),
                          ({"cycle": {"hours": good, "day_minutes": 0}}, "day_minutes"), ({"glow": ["a"]}, "goes with"),
                          ({"cycle": {"hours": good}, "glow": ["a b"]}, "glow"), ({"cycle": {"hours": good}, "glow": {"a": 3}}, "strength"),
                          ({"cycle": {"hours": good}, "decline": {"light": 1}}, "decline"),
                          ({"cycle": {"hours": good}, "decline": {"grey": 2}}, "grey")):
            with self.subTest(what=what), self.assertRaisesRegex(ValueError, what):
                sky.cycle(doc)

    def test_native(self):
        cc = shutil.which("gcc") or shutil.which("clang")
        tools = sorted(Path("C:/Program Files (x86)/Microsoft Visual Studio/2022/BuildTools/VC/Tools/MSVC").glob("*"))
        kits = sorted(Path("C:/Program Files (x86)/Windows Kits/10/Include").glob("10.*"))
        if not cc and not (tools and kits):
            self.skipTest("no C compiler")
        with tempfile.TemporaryDirectory() as d:
            text = f'#define TEXT "{sky.cycle_text(sky.cycle(DOC))}"\n'
            (Path(d) / "sky.c").write_text(PRELUDE + HEADER.read_text(encoding="utf-8") + text + HARNESS, encoding="utf-8")
            exe = Path(d) / "sky.exe"
            if cc:
                subprocess.run([cc, "-O1", str(Path(d) / "sky.c"), "-o", str(exe), "-lm"], check=True)
            else:
                vc, inc = tools[-1], kits[-1]
                lib = inc.parents[1] / "Lib" / inc.name
                env = dict(os.environ, INCLUDE=f"{vc / 'include'};{inc / 'ucrt'}",
                           LIB=f"{vc / 'lib/x64'};{lib / 'ucrt/x64'};{lib / 'um/x64'}")
                built = subprocess.run([str(vc / "bin/Hostx64/x64/cl.exe"), "/nologo", "/O1", "/W3", "sky.c", "/Fe:sky.exe"],
                                       cwd=d, env=env, capture_output=True, text=True)
                self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
            try:
                out = subprocess.run([str(exe)], cwd=d, capture_output=True, text=True)
            except OSError as e:
                self.skipTest(f"this PC does not run new programs ({e})")
            self.assertEqual((out.returncode, out.stdout.strip()), (0, "PASS"), out.stderr)


if __name__ == "__main__":
    unittest.main()
