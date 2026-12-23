/* A map's day and night, its decline and its crowds (0.621). Included by
 * foundry_console.c; tests/test_sky_cycle_native.py compiles the first part
 * alone.
 *
 * The game keeps its atmosphere presets at 0x3FF738 (up to 0x50 of 0xA8
 * bytes, +0 the name's hash), the current one's index at 0x3FF6D4 and a count
 * of who wants each at 0x3FF6E0. Each frame 0x16E5B0 draws the current one,
 * or, while a fade runs (0x3FF6D0 seconds left of 0x3FF6CC), the mix of it
 * with the one before (0x402BB8), sky textures included. So the cycle writes
 * its own two presets into those two places, just before, and leaves the rest
 * to the game. While something else has its own preset on (an HQ's room, a
 * weather zone), the cycle keeps out of its way and its clock stands still. */
#ifndef FOUNDRY_SKY_CYCLE_H
#define FOUNDRY_SKY_CYCLE_H

#define SKY_PRESET_BYTES 0xA8u
#define SKY_HOURS_MAX 16

typedef struct SkyHour {
    double at, fade;          /* the change to it starts at this hour and takes this many */
    uint32_t name;            /* its preset's name hash */
    double night;             /* 0 day to 1 night */
    double people, vehicles;  /* the crowds' scale */
    int has_fog, has_sun;
    double fog[5];            /* r g b, clear to, full at */
    double sun[2];            /* compass bearing, height above the horizon (degrees) */
} SkyHour;

typedef struct SkyDecline {
    double light_day, light_night, grey, people, vehicles;
    int has_fog;
    double fog[5];
} SkyDecline;

static double sky_mix(double a, double b, double t) { return a + (b - a) * t; }

static double sky_wrap(double hour)
{
    while (hour >= 24.0) hour -= 24.0;
    while (hour < 0.0) hour += 24.0;
    return hour;
}

/* The hour's two entries (hours sorted by time) and how far the change from
 * a to b has gone, 0 to 1. */
static double sky_between(const SkyHour *h, int n, double hour, int *a, int *b)
{
    int i = n - 1;            /* before the first hour: still the last one's */
    for (int k = 0; k < n; k++)
        if (h[k].at <= hour) i = k;
    double since = sky_wrap(hour - h[i].at), t = h[i].fade > 0.0 ? since / h[i].fade : 1.0;
    *b = i;
    *a = (i + n - 1) % n;
    if (t >= 1.0 || *a == i) { *a = i; return 1.0; }
    return t;
}

static uint32_t sky_colour(uint32_t a, uint32_t b, double t)
{
    uint32_t out = 0;
    for (int s = 0; s < 32; s += 8)
        out |= (uint32_t)(sky_mix((a >> s) & 0xFFu, (b >> s) & 0xFFu, t) + 0.5) << s;
    return out;
}

/* Its three colours nearer their own grey, then darker; the top byte stays. */
static uint32_t sky_decline_colour(uint32_t c, double light, double grey)
{
    const double mean = ((c & 0xFFu) + ((c >> 8) & 0xFFu) + ((c >> 16) & 0xFFu)) / 3.0;
    uint32_t out = c & 0xFF000000u;
    for (int s = 0; s < 24; s += 8) {
        double v = sky_mix((c >> s) & 0xFFu, mean, grey) * light;
        out |= (uint32_t)((v < 0 ? 0 : v > 255 ? 255 : v) + 0.5) << s;
    }
    return out;
}

/* a preset's colours the light falls on: sky, horizon, zenith, sun, sunlight, ambient */
static const unsigned sky_lit[] = {0x0C, 0x10, 0x14, 0x18, 0x1C, 0x20};

static void sky_decline_preset(uint8_t *p, double light, double grey)
{
    for (unsigned i = 0; i < sizeof(sky_lit) / sizeof(sky_lit[0]); i++) {
        uint32_t c;
        memcpy(&c, p + sky_lit[i], 4);
        c = sky_decline_colour(c, light, grey);
        memcpy(p + sky_lit[i], &c, 4);
    }
}

/* The mix of two presets as the game's own 0x16E130 makes it: colours and
 * numbers by t, textures (and the flag at +0xA4) the nearer one's. */
static void sky_mix_preset(uint8_t *out, const uint8_t *a, const uint8_t *b, double t)
{
    static const uint8_t number[] = {0x44, 0x48, 0x4C, 0x50, 0x54, 0x58, 0x5C, 0x60, 0x64, 0x68, 0x6C, 0x70, 0x74,
                                     0x78, 0x7C, 0x80, 0x88, 0x94};
    static const uint8_t colour[] = {0x04, 0x08, 0x0C, 0x10, 0x14, 0x18, 0x1C, 0x20, 0x24, 0x2C, 0x30, 0x34, 0x38,
                                     0x3C, 0x8C, 0x98, 0x9C, 0xA0};
    uint8_t mixed[SKY_PRESET_BYTES];
    memcpy(mixed, t < 0.5 ? a : b, SKY_PRESET_BYTES);
    for (unsigned i = 0; i < sizeof(number); i++) {
        float x, y;
        memcpy(&x, a + number[i], 4);
        memcpy(&y, b + number[i], 4);
        x = (float)sky_mix(x, y, t);
        memcpy(mixed + number[i], &x, 4);
    }
    for (unsigned i = 0; i < sizeof(colour); i++) {
        uint32_t x, y;
        memcpy(&x, a + colour[i], 4);
        memcpy(&y, b + colour[i], 4);
        x = sky_colour(x, y, t);
        memcpy(mixed + colour[i], &x, 4);
    }
    memcpy(out, mixed, SKY_PRESET_BYTES);
}

/* The sun's bearing the short way round, and its height. */
static void sky_sun(const double *a, const double *b, double t, double *bearing, double *height)
{
    double turn = b[0] - a[0];
    while (turn > 180.0) turn -= 360.0;
    while (turn < -180.0) turn += 360.0;
    *bearing = a[0] + turn * t;
    *height = sky_mix(a[1], b[1], t);
}

/* A colour's light on flat ground, as the game's shaders have it: ambient plus
 * the sun's times ((up . sun + 1) / 2) to the fourth. channel 0 is red. */
static double sky_ground(uint32_t sun, uint32_t ambient, double height_sine, int channel)
{
    double f = 0.5 * height_sine + 0.5;
    const int shift = 16 - 8 * channel;
    f *= f;
    f *= f;
    return (ambient >> shift & 0xFFu) + (sun >> shift & 0xFFu) * f;
}

#define SKY_GLOWS_MAX 64
typedef struct SkyGlow { uint32_t name; float strength; } SkyGlow;

/* The text's "g <texture> <strength>" parts: textures that keep their light by night. */
static int sky_parse_glows(const char *text, uint32_t (*hash)(const char *), SkyGlow *g)
{
    int n = 0;
    while (text && *text) {
        char name[64];
        if (*text == 'g' && n < SKY_GLOWS_MAX && sscanf(text, "g %63s %f", name, &g[n].strength) == 2)
            g[n++].name = hash(name);
        text = strchr(text, ';');
        if (text) text++;
    }
    return n;
}

/* "m 48;s 9;h 5 1 dawn 0.4 1 1 1 176 198 222 600 1400 1 90 10;d ...": the
 * build's text for a cycle (mercfoundry/sky.py cycle_text). The hours found, 0
 * for a text that isn't one. */
static int sky_parse(const char *text, uint32_t (*hash)(const char *), double *minutes, double *start,
                     SkyHour *h, SkyDecline *d)
{
    int n = 0;
    memset(d, 0, sizeof(*d));
    d->light_day = d->light_night = d->people = d->vehicles = 1.0;
    *minutes = 48.0;
    *start = 9.0;
    while (text && *text) {
        char name[64];
        SkyHour e;
        memset(&e, 0, sizeof(e));
        if (*text == 'm') { if (sscanf(text, "m %lf", minutes) != 1 || !(*minutes > 0.0)) return 0; }
        else if (*text == 's') { if (sscanf(text, "s %lf", start) != 1) return 0; }
        else if (*text == 'h') {
            if (n == SKY_HOURS_MAX ||
                sscanf(text, "h %lf %lf %63s %lf %lf %lf %d %lf %lf %lf %lf %lf %d %lf %lf", &e.at, &e.fade, name,
                       &e.night, &e.people, &e.vehicles, &e.has_fog, &e.fog[0], &e.fog[1], &e.fog[2], &e.fog[3],
                       &e.fog[4], &e.has_sun, &e.sun[0], &e.sun[1]) != 15) return 0;
            e.name = hash(name);
            h[n++] = e;
        } else if (*text == 'd') {
            if (sscanf(text, "d %lf %lf %lf %lf %lf %d %lf %lf %lf %lf %lf", &d->light_day, &d->light_night, &d->grey,
                       &d->people, &d->vehicles, &d->has_fog, &d->fog[0], &d->fog[1], &d->fog[2], &d->fog[3],
                       &d->fog[4]) != 11) return 0;
        }
        text = strchr(text, ';');
        if (text) text++;
    }
    return n;
}
#endif

#ifndef FOUNDRY_SKY_CYCLE_ALONE
#define SKY_PRESETS 0x3FF738u
#define SKY_COUNT 0x3FF6D8u
#define SKY_CURRENT 0x3FF6D4u
#define SKY_WANTED 0x3FF6E0u
#define SKY_FADE_TOTAL 0x3FF6CCu
#define SKY_FADE_LEFT 0x3FF6D0u
#define SKY_BEFORE 0x402BB8u
#define SKY_SUN 0x841FCCu
#define SKY_SCRIPT_VALUES 0x414150u
#define CROWD_SCALE 0x87C700u       /* 'CRWD', people, vehicles (the port's recomp_crowd_spacing) */

#define SKY_LIGHT_SUN 0x30F2D0u      /* the sun's and the ambient colour now, halved */
#define SKY_LIGHT_AMBIENT 0x30F2CCu
#define GROUND_LIGHT 0x87C710u      /* 'GRND', r g b; glow r g b, count (the port's ground_light.h) */
#define GROUND_GLOW 0x87C720u
#define GROUND_GLOWS 0x87CA80u      /* count times (texture's name hash, strength) */

static SkyGlow sky_glows[SKY_GLOWS_MAX];
static int sky_glow_count;
static double sky_daylight[3];      /* the ground's light under the map's first preset: what was baked for */
static SkyHour sky_hours[SKY_HOURS_MAX];
static SkyDecline sky_low;
static int sky_count, sky_held, sky_cinematic, sky_slot = -1, sky_was_current = -1, sky_ours, sky_day;
static double sky_minutes = 48.0, sky_hour, sky_said, sky_save_in, sky_cinematic_for;
static double sky_decline_now, sky_decline_to, sky_decline_rate, sky_night;
static double crowd_people = 1.0, crowd_vehicles = 1.0;
static uint8_t (*sky_presets)[SKY_PRESET_BYTES];   /* as the level loaded them */
static unsigned sky_preset_count;

static float sky_f(uint32_t a) { float v = 0; host->read_guest(host->context, a, &v, 4); return v; }
static void sky_wf(uint32_t a, double v) { float f = (float)v; host->write_guest(host->context, a, &f, 4); }

static int sky_value(const char *name, double *out)
{
    MercGuestCall c;
    uint32_t scratch = 0, size = 0, a[2];
    float v = 0;
    if (!host->guest_scratch(host->context, &scratch, &size) || size < 8) return 0;
    a[0] = hash_name(name);
    a[1] = scratch;
    if (!guest(0x00122000u, SKY_SCRIPT_VALUES, 2, a, &c) || !(c.eax & 0xFFu)) return 0;
    host->read_guest(host->context, scratch, &v, 4);
    *out = v;
    return v == v;
}
static void sky_set_value(const char *name, double value)
{
    MercGuestCall c;
    uint32_t a[2];
    float v = (float)value;
    a[0] = hash_name(name);
    memcpy(&a[1], &v, 4);
    guest(0x00121DA0u, SKY_SCRIPT_VALUES, 2, a, &c);
}

/* Into the game's script values, so a save has them. */
static void sky_save(void)
{
    if (sky_count) {
        sky_set_value("foundry_hour", sky_day * 24.0 + sky_hour);
        sky_set_value("foundry_decline", sky_decline_to);
        sky_set_value("foundry_hour_held", sky_held);
    }
    sky_save_in = 5.0;
}

static void crowd_write(double people, double vehicles)
{
    uint32_t tag = 0x43525744u;
    if (people == 1.0 && vehicles == 1.0) tag = 0;
    sky_wf(CROWD_SCALE + 4, people);
    sky_wf(CROWD_SCALE + 8, vehicles);
    host->write_guest(host->context, CROWD_SCALE, &tag, 4);
}

/* The ground's baked light, and a glowing texture's, by the light there is. */
static void ground_write(int on)
{
    uint32_t sun = 0, ambient = 0, tag = 0, count = 0;
    if (on) {
        const double up = -sky_f(SKY_SUN + 4);
        host->read_guest(host->context, SKY_LIGHT_SUN, &sun, 4);
        host->read_guest(host->context, SKY_LIGHT_AMBIENT, &ambient, 4);
        for (int i = 0; i < 3; i++) {
            double now = 2.0 * sky_ground(sun, ambient, up, i) / sky_daylight[i];
            now = now < 0.08 ? 0.08 : now > 1.5 ? 1.5 : now;
            sky_wf(GROUND_LIGHT + 4 + 4 * (uint32_t)i, now);
            sky_wf(GROUND_GLOW + 4 * (uint32_t)i, now < 1.0 ? 1.0 / now : 1.0);
        }
        tag = 0x47524E44u;
        count = (uint32_t)sky_glow_count;
    }
    host->write_guest(host->context, GROUND_GLOW + 12, &count, 4);
    host->write_guest(host->context, GROUND_LIGHT, &tag, 4);
}

static void sky_slot_back(void)
{
    if (sky_slot >= 0 && (unsigned)sky_slot < sky_preset_count)
        host->write_guest(host->context, SKY_PRESETS + SKY_PRESET_BYTES * (uint32_t)sky_slot, sky_presets[sky_slot],
                          SKY_PRESET_BYTES);
    sky_slot = -1;
}

/* As a level loads: everything the game's again. */
static void sky_forget(void)
{
    if (sky_count) host->log(host->context, "day and night: off, another level loads");
    free(sky_presets);
    sky_presets = NULL;
    sky_preset_count = 0;
    sky_count = sky_held = sky_cinematic = sky_ours = sky_day = 0;
    sky_slot = sky_was_current = -1;
    sky_decline_now = sky_decline_to = sky_decline_rate = sky_night = 0.0;
    crowd_people = crowd_vehicles = 1.0;
    crowd_write(1.0, 1.0);
    sky_glow_count = 0;
    ground_write(0);
}

static int sky_find(uint32_t name)
{
    for (unsigned i = 0; i < sky_preset_count; i++)
        if (!memcmp(sky_presets[i], &name, 4)) return (int)i;
    return -1;
}

static void crowd_apply(int a, int b, double t)
{
    double people = crowd_people, vehicles = crowd_vehicles;
    if (sky_count) {
        people *= sky_mix(sky_hours[a].people, sky_hours[b].people, t) * sky_mix(1.0, sky_low.people, sky_decline_now);
        vehicles *= sky_mix(sky_hours[a].vehicles, sky_hours[b].vehicles, t) *
                    sky_mix(1.0, sky_low.vehicles, sky_decline_now);
    }
    crowd_write(people, vehicles);
}

/* Just before the game draws its sky (0x16E5B0, its argument the frame's seconds). */
static void MERC_PLUGIN_CALL sky_before(void *ud, MercHookContext *c)
{
    (void)ud;
    float dt = 0;
    int32_t current = 0;
    uint32_t name = 0;
    uint8_t wanted = 0;
    if (!sky_count || !sky_presets) return;
    host->read_guest(host->context, c->esp + 4, &dt, 4);
    host->read_guest(host->context, SKY_CURRENT, &current, 4);
    if (!(dt >= 0.f) || dt > 1.f || current < 0 || (unsigned)current >= sky_preset_count) return;
    memcpy(&name, sky_presets[current], 4);
    host->read_guest(host->context, SKY_WANTED + (uint32_t)current, &wanted, 1);
    int mine = current == 0 && wanted == 1;        /* nothing asks for a preset: the first is drawn */
    for (int i = 0; i < sky_count; i++) mine |= sky_hours[i].name == name;
    const int playing = host->in_gameplay(host->context);
    if (sky_cinematic && (sky_cinematic_for += dt) > 300.0) {
        sky_cinematic = 0;
        host->log(host->context, "day and night: a cinematic never ended (300 s); the clock goes on");
    }
    if (playing && mine && !sky_held && !sky_cinematic) {
        sky_hour += dt * 24.0 / (60.0 * sky_minutes);
        while (sky_hour >= 24.0) { sky_hour -= 24.0; sky_day++; }
    }
    if (playing && sky_decline_now != sky_decline_to) {
        const double step = sky_decline_rate * dt, left = sky_decline_to - sky_decline_now;
        sky_decline_now = step <= 0.0 || (left < 0 ? -left : left) <= step ? sky_decline_to
                                                                         : sky_decline_now + (left < 0 ? -step : step);
    }
    if (playing && (sky_save_in -= dt) <= 0.0) sky_save();
    int a, b;
    const double t = sky_between(sky_hours, sky_count, sky_hour, &a, &b);
    const SkyHour *ha = &sky_hours[a], *hb = &sky_hours[b];
    sky_night = sky_mix(ha->night, hb->night, t);
    crowd_apply(a, b, t);
    if ((int)sky_hour != (int)sky_said) {
        char line[200];
        sky_said = sky_hour;
        snprintf(line, sizeof(line), "day and night: day %d, %02d:00, decline %.2f, crowds x%.2f people x%.2f vehicles, ground %.2f %.2f %.2f",
                 sky_day + 1, (int)sky_hour, sky_decline_now, sky_f(CROWD_SCALE + 4), sky_f(CROWD_SCALE + 8),
                 sky_f(GROUND_LIGHT + 4), sky_f(GROUND_LIGHT + 8), sky_f(GROUND_LIGHT + 12));
        host->log(host->context, line);
    }
    ground_write(1);                               /* by last frame's light */
    if (!mine) {                                   /* a room's or a zone's own */
        sky_slot_back();
        sky_ours = 0;
        sky_was_current = current;
        return;
    }
    if (current != sky_was_current) {
        sky_slot_back();
        sky_ours = 0;                              /* the game fades from what was there */
        sky_was_current = current;
    }
    const double light = sky_mix(1.0, sky_mix(sky_low.light_day, sky_low.light_night, sky_night), sky_decline_now);
    const double grey = sky_low.grey * sky_decline_now;
    uint8_t from[SKY_PRESET_BYTES], to[SKY_PRESET_BYTES];
    const int ia = sky_find(ha->name), ib = sky_find(hb->name);
    if (ia >= 0 && ib >= 0) {
        memcpy(from, sky_presets[ia], sizeof(from));
        memcpy(to, sky_presets[ib], sizeof(to));
        sky_decline_preset(from, light, grey);
        sky_decline_preset(to, light, grey);
        memcpy(from, &name, 4);
        memcpy(to, &name, 4);
        if (!sky_ours && !(sky_f(SKY_FADE_LEFT) > dt)) sky_ours = 1;    /* its fade is over, or there was none */
        if (sky_ours) {
            /* the game's own fade, standing where the hour is */
            host->write_guest(host->context, SKY_BEFORE, from, sizeof(from));
            sky_wf(SKY_FADE_TOTAL, t < 1.0 ? 1000.0 : 0.0);
            sky_wf(SKY_FADE_LEFT, t < 1.0 ? 1000.0 * (1.0 - t) + dt : 0.0);
        } else {
            sky_mix_preset(to, from, to, t);
        }
        host->write_guest(host->context, SKY_PRESETS + SKY_PRESET_BYTES * (uint32_t)current, to, sizeof(to));
        sky_slot = current;
    }
    {
        double fog[5];
        uint32_t colour = 0;
        for (int i = 0; i < 5; i++) {
            /* an hour without its own has the map's, darker by night */
            const double fa = ha->has_fog ? ha->fog[i] : fog_map[i] * (i < 3 ? 1.0 - 0.85 * ha->night : 1.0);
            const double fb = hb->has_fog ? hb->fog[i] : fog_map[i] * (i < 3 ? 1.0 - 0.85 * hb->night : 1.0);
            fog[i] = sky_mix(fa, fb, t);
            if (sky_low.has_fog && i > 2) fog[i] = sky_mix(fog[i], sky_low.fog[i], sky_decline_now);
        }
        colour = (uint32_t)(fog[0] + 0.5) << 16 | (uint32_t)(fog[1] + 0.5) << 8 | (uint32_t)(fog[2] + 0.5);
        if (sky_low.has_fog) {        /* the decline's haze, as dark as the hour */
            uint32_t haze = (uint32_t)(sky_low.fog[0] + 0.5) << 16 | (uint32_t)(sky_low.fog[1] + 0.5) << 8 |
                            (uint32_t)(sky_low.fog[2] + 0.5);
            colour = sky_colour(colour, haze, sky_decline_now * (1.0 - sky_night));
        }
        colour = sky_decline_colour(colour, light, grey) | (fog_was_colour & 0xFF000000u);
        host->write_guest(host->context, FOG_COLOUR, &colour, 4);
        sky_wf(FOG_START, fog[3]);
        sky_wf(FOG_END, fog[4] > fog[3] + 1.0 ? fog[4] : fog[3] + 1.0);
    }
    if (ha->has_sun && hb->has_sun) {
        double bearing, height;
        const double rad = 3.14159265358979 / 180.0;
        sky_sun(ha->sun, hb->sun, t, &bearing, &height);
        const double p = (90.0 + height) * rad, y = (bearing - 90.0) * rad;
        sky_wf(SKY_SUN, -sin(p) * cos(y));
        sky_wf(SKY_SUN + 4, cos(p));
        sky_wf(SKY_SUN + 8, -sin(p) * sin(y));
    }
}

static void MERC_PLUGIN_CALL cinematic_start(void *ud, MercHookContext *c)
{
    (void)ud; (void)c;
    sky_cinematic = 1;
    sky_cinematic_for = 0.0;
}
static void MERC_PLUGIN_CALL cinematic_end(void *ud, MercHookContext *c)
{
    (void)ud; (void)c;
    sky_cinematic = 0;
}

static int sky_args(uint32_t L) { uint32_t a[1] = {L}; return (int)lua_call(MF_FN_lua_gettop, 1, a); }
static double sky_number(uint32_t L, int i)
{
    MercGuestCall c;
    uint32_t a[2] = {L, (uint32_t)i};
    double v = guest(MF_FN_Lua_ArgNumber, 0, 2, a, &c) ? c.st0 : 0.0;
    return v == v ? v : 0.0;
}
static int sky_return(uint32_t L, int ok)
{
    uint32_t a[2] = {L, (uint32_t)(ok != 0)};
    lua_call(MF_FN_Lua_PushBool, 2, a);
    return 1;
}

/* Foundry_SkyCycle(text): the build's call, from the map's own script. */
static int MERC_PLUGIN_CALL cmd_sky_cycle(void *ud, uint32_t L)
{
    (void)ud;
    static char text[8192];
    char line[240];
    MercGuestCall c;
    uint32_t a[2] = {L, 1}, count = 0;
    double start = 9.0, kept;
    text[0] = 0;
    if (guest(MF_FN_Lua_ArgString, 0, 2, a, &c) && c.eax)
        for (unsigned i = 0; i < sizeof(text) - 1; i++) {
            text[i + 1] = 0;
            if (!host->read_guest(host->context, c.eax + i, &text[i], 1) || !text[i]) break;
        }
    sky_slot_back();
    sky_count = sky_parse(text, hash_name, &sky_minutes, &start, sky_hours, &sky_low);
    host->read_guest(host->context, SKY_COUNT, &count, 4);
    if (count > 0x50u) count = 0;
    free(sky_presets);
    sky_presets = count ? malloc(count * SKY_PRESET_BYTES) : NULL;
    sky_preset_count = sky_presets ? count : 0;
    if (sky_presets) host->read_guest(host->context, SKY_PRESETS, sky_presets, count * SKY_PRESET_BYTES);
    for (int i = 0; i < sky_count; i++)
        if (sky_find(sky_hours[i].name) < 0) {
            snprintf(line, sizeof(line), "day and night: off: the level has no preset for %.1f o'clock (%u presets)",
                     sky_hours[i].at, count);
            host->log(host->context, line);
            sky_count = 0;
        }
    if (!sky_count) { ground_write(0); return sky_return(L, 0); }
    {
        uint32_t sun, ambient;
        memcpy(&sun, sky_presets[0] + 0x1C, 4);
        memcpy(&ambient, sky_presets[0] + 0x20, 4);
        for (int i = 0; i < 3; i++) {
            sky_daylight[i] = sky_ground(sun, ambient, -sky_f(SKY_SUN + 4), i);
            if (sky_daylight[i] < 8.0) sky_daylight[i] = 8.0;
        }
    }
    sky_glow_count = sky_parse_glows(text, hash_name, sky_glows);
    host->write_guest(host->context, GROUND_GLOWS, sky_glows, sizeof(sky_glows));
    fog_keep();
    sky_ours = sky_cinematic = 0;
    sky_was_current = -1;
    sky_day = 0;
    sky_hour = start;
    sky_held = 0;
    sky_said = -1.0;
    sky_save_in = 5.0;
    if (sky_value("foundry_hour", &kept) && kept >= 0.0 && kept < 1.0e6) {
        sky_day = (int)(kept / 24.0);
        sky_hour = sky_wrap(kept - sky_day * 24.0);
    }
    if (sky_value("foundry_decline", &kept)) sky_decline_now = sky_decline_to = kept < 0 ? 0 : kept > 1 ? 1 : kept;
    if (sky_value("foundry_hour_held", &kept)) sky_held = kept != 0.0;
    if (sky_value("foundry_crowd_people", &kept)) crowd_people = kept < 0 ? 0 : kept > 2 ? 2 : kept;
    if (sky_value("foundry_crowd_vehicles", &kept)) crowd_vehicles = kept < 0 ? 0 : kept > 2 ? 2 : kept;
    snprintf(line, sizeof(line), "day and night: on: %d hours set, a day is %.0f minutes, now day %d %05.2f, decline %.2f",
             sky_count, sky_minutes, sky_day + 1, sky_hour, sky_decline_now);
    host->log(host->context, line);
    return sky_return(L, 1);
}

/* Foundry_Hour(): the hour (0 to under 24) and the day (from 1); nothing on a map without a cycle. */
static int MERC_PLUGIN_CALL cmd_hour(void *ud, uint32_t L)
{
    (void)ud;
    if (!sky_count) return 0;
    push_number(L, sky_hour);
    push_number(L, sky_day + 1);
    return 2;
}

/* Foundry_SetHour(hour): forward to that hour, tomorrow's if it has passed. */
static int MERC_PLUGIN_CALL cmd_set_hour(void *ud, uint32_t L)
{
    (void)ud;
    if (!sky_count || sky_args(L) < 1) return sky_return(L, 0);
    double h = sky_number(L, 1);
    if (h < 0.0 || h >= 24.0) return sky_return(L, 0);
    if (h < sky_hour) sky_day++;
    sky_hour = h;
    sky_save();
    return sky_return(L, 1);
}

static int sky_flag(uint32_t L, int none)
{
    uint32_t a[2] = {L, 1};
    return sky_args(L) < 1 ? none : lua_call(MF_FN_lua_toboolean, 2, a) != 0;
}

/* Foundry_HoldHour(true) stops the clock until Foundry_HoldHour(false). */
static int MERC_PLUGIN_CALL cmd_hold_hour(void *ud, uint32_t L)
{
    (void)ud;
    if (!sky_count) return sky_return(L, 0);
    sky_held = sky_flag(L, 1);
    sky_save();
    return sky_return(L, 1);
}

/* Foundry_SetDecline(value, seconds): 0 to 1, over that many seconds. */
static int MERC_PLUGIN_CALL cmd_set_decline(void *ud, uint32_t L)
{
    (void)ud;
    const int n = sky_args(L);
    if (!sky_count || n < 1) return sky_return(L, 0);
    double v = sky_number(L, 1), s = n > 1 ? sky_number(L, 2) : 0.0;
    sky_decline_to = v < 0 ? 0 : v > 1 ? 1 : v;
    v = sky_decline_to - sky_decline_now;
    sky_decline_rate = s > 0.0 ? (v < 0 ? -v : v) / s : 0.0;
    if (!(s > 0.0)) sky_decline_now = sky_decline_to;
    sky_save();
    return sky_return(L, 1);
}

/* Foundry_Decline(): the decline now, and what it's going to. */
static int MERC_PLUGIN_CALL cmd_decline(void *ud, uint32_t L)
{
    (void)ud;
    if (!sky_count) return 0;
    push_number(L, sky_decline_now);
    push_number(L, sky_decline_to);
    return 2;
}

/* Foundry_CrowdScale(people, vehicles): how many the map's traffic zones
 * keep about, times the hour's and the decline's; 1 as the zones have it, 0
 * none, 2 at most. Any map; until the next level loads, and kept in the save
 * (read back by the call without arguments, which a cycle's map makes for
 * itself). Returns the two. */
static int MERC_PLUGIN_CALL cmd_crowd_scale(void *ud, uint32_t L)
{
    (void)ud;
    const int n = sky_args(L);
    double v;
    if (n >= 1) {
        double p = sky_number(L, 1), q = n > 1 ? sky_number(L, 2) : p;
        crowd_people = p < 0 ? 0 : p > 2 ? 2 : p;
        crowd_vehicles = q < 0 ? 0 : q > 2 ? 2 : q;
        sky_set_value("foundry_crowd_people", crowd_people);
        sky_set_value("foundry_crowd_vehicles", crowd_vehicles);
    } else {
        if (sky_value("foundry_crowd_people", &v)) crowd_people = v < 0 ? 0 : v > 2 ? 2 : v;
        if (sky_value("foundry_crowd_vehicles", &v)) crowd_vehicles = v < 0 ? 0 : v > 2 ? 2 : v;
    }
    if (!sky_count) crowd_apply(0, 0, 0.0);
    push_number(L, crowd_people);
    push_number(L, crowd_vehicles);
    return 2;
}
#endif
