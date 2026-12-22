// fw.h's bk_* calls on the TD-H8's AT1846S, so main.c, radio.c and scan.c are the TD-H3's own. The BK4819
// takes a channel in pieces; here bk_freq, bk_mode, bk_tone and bk_squelch keep theirs and bk_rx_on
// writes them all.
// Never here, answered with "nothing": AM, SSB,
// the 1050 Hz weather alert, the 55 Hz tail, the frequency counter, the attenuator and the compander.
#include "fw.h"
#include "rf.h"

uint8_t mic_gain, bk_att, bk_opt;           // the settings main.c keeps in the chip driver
uint16_t bk_vox;

static __xdata uint32_t freq;
static __xdata uint16_t tone;
static uint8_t nar, level;

static uint8_t digit, voiced;               // bk_irq: the digit and the voice it last saw

static __bit tried;                         // the tone set is a guess (main.c tone_seek), not the channel's

void bk_init(void) { digit = voiced = 0; tried = 0; rf_init(); }
void bk_freq(uint32_t f) __reentrant { freq = f; }
void bk_mode(uint8_t mode, uint8_t narrow) __reentrant { (void)mode; nar = narrow; }
void bk_tone(uint16_t t) __reentrant { tone = t == TONE_1050 ? 0 : t; }
// Level 0 is main.c's to hold open: the chip's squelch then still tells a carrier, at level 1.
void bk_squelch(uint8_t l, uint8_t vhf, uint8_t narrow) __reentrant { (void)vhf; nar = narrow; level = l ? l : 1; }
void bk_tone_try(uint16_t t) __reentrant { rf_tone(t); tried = 1; }
uint8_t bk_tone_match(void) { return rf_tone_heard(); }
void bk_rx_on(void) { tried = 0; rf_vox = bk_vox; rf_tune(freq, nar, level, tone); }
#ifndef NO_TX
// MIC GAIN 0-9 as REG_41's gain: stock's own menu writes 0-31 there, 15 (the default 5 here) unless set
static const __code uint8_t mic_tab[10] = {3, 5, 7, 9, 12, 15, 18, 22, 26, 31};
void bk_tx_on(void) { if (tried) { rf_tone(tone); tried = 0; } rf_mic = mic_tab[mic_gain]; rf_tx(freq, tone); }
#endif
void bk_af(uint8_t on) __reentrant { rf_mute(!on); }
void bk_sleep(void) { rf_sleep(); }

uint8_t bk_sql_open(void) { return rf_sql_open(); }
uint8_t bk_sql_near(void) { return rf_sql_near(); }
uint8_t bk_tone_heard(uint16_t t) __reentrant { return t && t == tone && rf_tone_heard(); }
int16_t bk_dbm(void) { return rf_dbm(); }
// ponytail: 10 ms for the level to settle, not measured; n, the BK4819's reads to wait, means nothing here
int16_t bk_dbm_at(uint32_t f, uint8_t n) __reentrant { (void)n; rf_hop(f); delay_ms(10); return rf_dbm(); }

const __code char dtmf_chars[] = "0123456789ABCD*#T";    // T: the 1750 Hz tone
// The chip has flags where the BK4819 has interrupts: a digit counts once, as it starts, and so does the voice's end.
uint16_t bk_irq(void)
{
    uint16_t r = 0;
    uint8_t d = rf_dtmf() & 0x1F;
    if (d & 0x10) { if (d != digit) r = BK_IRQ_DTMF; digit = d; } else digit = 0;
    if (!bk_vox) voiced = 0;
    else if (rf_voice_on()) { voiced = 1; r |= BK_IRQ_VOXF; }
    else if (voiced) { voiced = 0; r |= BK_IRQ_VOXL; }
    return r;
}
char bk_dtmf(void) { return dtmf_chars[digit & 15]; }
void bk_dtmf_on(uint8_t tail) __reentrant { (void)tail; }   // always on
#ifdef NO_TX
void bk_dtmf_tx(uint8_t d) __reentrant { (void)d; }
#else
static const __code uint16_t dtmf_w[8] = {6970, 7700, 8520, 9410, 12090, 13360, 14770, 16330};
static const __code uint8_t dtmf_rc[16] = {0x35, 0x04, 0x05, 0x06, 0x14, 0x15, 0x16, 0x24, 0x25, 0x26,
    0x07, 0x17, 0x27, 0x37, 0x34, 0x36};    // row << 4 | 4 + column
static __bit toned;                         // a tone has the microphone's place
void bk_dtmf_tx(uint8_t d) __reentrant      // a digit, a DT_* tone, or the microphone back
{
    if (d < 16) { d = dtmf_rc[d]; rf_tones(dtmf_w[d >> 4], dtmf_w[d & 7]); toned = 1; }
    else if (d <= DT_NONE) { rf_tones(d == DT_1750 ? 17500 : d == DT_800 ? 8000 : 0, 0); toned = 1; }
    else if (toned) { rf_voice(); toned = 0; }
}
#endif
// The mic level. REG_1A's high byte is a log scale: 105-111 in a quiet room, 144-150 on a loud voice, at MIC GAIN 5
// on one radio (its low byte is about 16 higher). main.c's bar is 8 columns a bit: a bit for every 3 over 111.
uint16_t bk_mic(void)
{
    uint8_t v = rf_mic_level() >> 8;
    uint16_t m = 0;
    for (; v > 111 && m != 0xFFFF; v -= 3) m = m << 1 | 1;
    return m;
}
uint8_t bk_am_gain(int16_t dbm) __reentrant { (void)dbm; return 0; }
void bk_fscan(uint8_t on) __reentrant { (void)on; }
uint32_t bk_fscan_result(void) { return 0; }

// ponytail: single beeps on the MCU's own tone pin for the BK4819's composed sounds
uint8_t bk_chime(const __code note_t *s)
{
    if (s == snd_click) BEEP(1500, 15);
    else if (s == snd_no) BEEP(400, 150);
    else if (s == snd_ok) BEEP(1800, 80);
    else { BEEP(1200, 200); if (s == snd_hello) delay_ms(600); }   // main.c's boot waits for this one
    return 1;
}
void chime_no(void) { bk_chime(snd_no); }
void chime_ok(void) { bk_chime(snd_ok); }
