// The player of tones.c's sounds, for bk4819.c and bk_at1846s.c: each includes it once, after defining
//   CHIME_PITCH(v, hz)   voice v (0, 1) to hz
//   CHIME_LEVELS(a, b)   the two voices' levels, 0-127, 0 = off
//   CHIME_ON_AIR         transmitting: no sound then
//   bk_spk(on)           the speaker for tones, and back
typedef struct { uint16_t v, t; int16_t s; uint8_t n; } ramp_t;   // a level << 8 or a pitch << 3, moving to t
typedef struct { ramp_t r[4]; uint16_t hz[2]; } voice_t;   // r: voice 1 level, pitch, voice 2 level, pitch
static __xdata voice_t vc;                  // plain XDATA indexes far cheaper than the stack
static int16_t sdiv(int16_t d, uint8_t n) __reentrant  // d / n as C rounds it (toward 0), without the signed divide routine
{
    uint16_t q;
    if (d >= 0) return (uint16_t)d / n;
    q = (uint16_t)-d / n;
    return -q;
}
void chime_no(void) { bk_chime(snd_no); }   // the two sounds most keys play: a call is 3 bytes smaller
void chime_ok(void) { bk_chime(snd_ok); }

static void pitch(uint8_t v) __reentrant    // voice v's tone generator to its pitch ramp, if that moved
{
    uint16_t h = vc.r[(uint8_t)(v * 2 + 1)].v >> 3;
    if (h != vc.hz[v]) { vc.hz[v] = h; CHIME_PITCH(v, h); }
}

static void ramp(__xdata ramp_t *p, uint16_t to, uint8_t n) __reentrant   // p to `to` in n ticks, 0 = at once
{
    p->t = to; p->n = n;
    if (n) p->s = sdiv(to - p->v, n); else p->v = to;
}

static void tick(void)                      // each ramp one 5 ms step on
{
    for (__xdata ramp_t *p = vc.r; p != vc.r + 4; p++)
        if (p->n) p->v = --p->n ? p->v + p->s : p->t;
}

uint8_t bk_chime(const __code note_t *s)
{
    uint16_t t, e;
    uint8_t wait = s->wait, v, op;
    __bit amp = AMP_ON;                     // on already if the squelch is open
    if (CHIME_ON_AIR) return 0;
    bk_spk(1);
    xset(&vc, 0, sizeof vc);
    t = now();
    for (;;) {
        for (; !wait && s->op != N_END; wait = (++s)->wait) {
            if ((s->op & 0x7F) == N_NOP) continue;
            ramp(vc.r + (uint8_t)((s->op >> 6 & 2) | (s->op & N_HZ)), s->op & N_HZ ? s->to << 3 : s->to << 8, s->n);
        }
        if (!wait) break;                   // N_END's ticks have run
        pitch(0); pitch(1);
        v = vc.r[0].v >> 8; op = vc.r[2].v >> 8;   // the levels
        CHIME_LEVELS(v, op);
        while (!(e = now() - t)) WDT_KICK();
        for (t += e; e && wait; e--, wait--) tick();   // every tick that passed, however slow the loop ran
        leds();                             // the loop is blocked: keep an alert's amber blink on time
        if (!wait && s->op == N_END) break;
    }
    bk_spk(0);
    AMP_ON = amp;
    return 1;
}
