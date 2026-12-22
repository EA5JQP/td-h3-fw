// fw.h's bk_* calls on the TD-H8's AT1846S, so main.c, radio.c and scan.c are the TD-H3's own. The BK4819
// takes a channel in pieces; here bk_freq, bk_mode, bk_tone and bk_squelch keep theirs and bk_rx_on
// writes them all.
// Not here yet, answered with "nothing": DTMF, VOX, tone scan and the mic level. Never: AM, SSB,
// the 1050 Hz weather alert, the 55 Hz tail, the frequency counter, the attenuator and the compander.
#include "fw.h"
#include "rf.h"

uint8_t mic_gain, bk_att, bk_opt;           // the settings main.c keeps in the chip driver
uint16_t bk_vox;

static __xdata uint32_t freq;
static __xdata uint16_t tone;
static uint8_t nar, level;

void bk_init(void) { rf_init(); }
void bk_freq(uint32_t f) __reentrant { freq = f; }
void bk_mode(uint8_t mode, uint8_t narrow) __reentrant { (void)mode; nar = narrow; }
void bk_tone(uint16_t t) __reentrant { tone = t == TONE_1050 ? 0 : t; }
// Level 0 is main.c's to hold open: the chip's squelch then still tells a carrier, at level 1.
void bk_squelch(uint8_t l, uint8_t vhf, uint8_t narrow) __reentrant { (void)vhf; nar = narrow; level = l ? l : 1; }
void bk_rx_on(void) { rf_tune(freq, nar, level, tone); }
#ifndef NO_TX
void bk_tx_on(void) { rf_tx(freq, tone); }
#endif
void bk_af(uint8_t on) __reentrant { rf_mute(!on); }
void bk_sleep(void) { rf_sleep(); }

uint8_t bk_sql_open(void) { return rf_sql_open(); }
uint8_t bk_sql_near(void) { return rf_sql_near(); }
uint8_t bk_tone_heard(uint16_t t) __reentrant { return t && t == tone && rf_tone_heard(); }
int16_t bk_dbm(void) { return rf_dbm(); }
// ponytail: 10 ms for the level to settle, not measured; n, the BK4819's reads to wait, means nothing here
int16_t bk_dbm_at(uint32_t f, uint8_t n) __reentrant { (void)n; rf_hop(f); delay_ms(10); return rf_dbm(); }

const __code char dtmf_chars[] = "0123456789ABCD*#";
uint16_t bk_irq(void) { return 0; }
char bk_dtmf(void) { return 0; }
void bk_dtmf_on(uint8_t tail) __reentrant { (void)tail; }
void bk_dtmf_tx(uint8_t d) __reentrant { (void)d; }
uint16_t bk_mic(void) { return 0; }
uint8_t bk_am_gain(int16_t dbm) __reentrant { (void)dbm; return 0; }
uint16_t bk_ctcss_measured(void) { return 0; }
uint32_t bk_dcs_measured(void) { return 0; }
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
