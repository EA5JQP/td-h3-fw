// AT1846S transceiver on a bit-banged 3-wire bus (LE P2.4, SDA P2.5, SCK P2.6).
// Register values and their order: stock firmware NICMODH8 V3.2 (230923), logged as it ran in
// tools/emu_h8.py for each band and bandwidth. Register meanings: the AT1846S programming guide.
#include "hw.h"
#include "rf.h"

static void out8(uint8_t b) __reentrant
{
    for (uint8_t i = 8; i; i--, b <<= 1) {
        RF_SCK = 0;
        RF_SDA = b >> 7;
        RF_SCK = 1;
    }
    RF_SCK = 0;
}

void rf_write(uint8_t reg, uint16_t v) __reentrant
{
    RF_LE = 0;
    out8(reg); out8(v >> 8); out8(v);
    RF_LE = 1;
}

uint16_t rf_read(uint8_t reg) __reentrant
{
    uint16_t v = 0;
    RF_LE = 0;
    out8(reg | 0x80);
    P2TRIS &= ~0x20;                        // SDA in
    for (uint8_t i = 16; i; i--) {
        RF_SCK = 1;
        v = v << 1 | RF_SDA;
        RF_SCK = 0;
    }
    RF_LE = 1;
    P2TRIS |= 0x20;
    return v;
}

// Tables: reg, hi, lo
static const __code uint8_t init_tab[] = {
    0x04,0x0F,0xD0, 0x31,0x00,0x31, 0x33,0x44,0xA5, 0x34,0x2B,0x89, 0x41,0x4A,0x84,
    0x42,0x10,0xFF, 0x43,0x01,0x01, 0x44,0x0D,0xFF, 0x47,0x7F,0x2F, 0x4F,0x2C,0x62,
    0x53,0x00,0x94, 0x54,0x2A,0x18, 0x55,0x00,0x81, 0x56,0x0B,0x22, 0x57,0x1C,0x00,
    0x5A,0x2E,0xDB, 0x60,0x10,0x1E, 0x63,0x16,0xAD, 0x67,0x06,0x28, 0x68,0x05,0xE5,
    0x69,0x05,0x55, 0x6A,0x04,0xB8, 0x6B,0x02,0xFE, 0x6C,0x01,0xDD, 0x6D,0x00,0xE1,
    0x6E,0x0F,0x81, 0x6F,0x01,0x7A, 0x70,0x00,0x4C, 0x71,0x0F,0x1C, 0x72,0x0D,0x91,
    0x73,0x0A,0x3E, 0x74,0x09,0x0E, 0x75,0x08,0x33, 0x76,0x08,0x06, 0x77,0x22,0x64,
    0x78,0xD9,0x84, 0x79,0x1E,0x3C,
};
// By bandwidth, on both bands. REG_7F = 1 turns to the page of the AGC table (06-12 there), 0 back.
static const __code uint8_t wide_tab[] = {
    0x15,0x1F,0x00, 0x32,0x75,0x64, 0x3A,0x44,0xC3, 0x3C,0x1A,0x32, 0x3F,0x29,0xD2,
    0x48,0x1F,0xBD, 0x59,0x0A,0x50, 0x62,0x37,0x67, 0x65,0x24,0x8A, 0x66,0xFF,0x2E,
    0x7F,0x00,0x01, 0x06,0x00,0x24, 0x07,0x02,0x14, 0x08,0x02,0x24, 0x09,0x03,0x14,
    0x0A,0x03,0x24, 0x0B,0x03,0x44, 0x0C,0x03,0x84, 0x0D,0x13,0x84, 0x0E,0x1B,0x84,
    0x0F,0x3F,0x84, 0x12,0xE0,0xEB, 0x7F,0x00,0x00,
};
static const __code uint8_t narrow_tab[] = {
    0x15,0x11,0x00, 0x32,0x44,0x95, 0x3A,0x40,0xC3, 0x3C,0x17,0x2C, 0x3F,0x28,0xD0,
    0x48,0x20,0xBE, 0x59,0x0A,0x50, 0x62,0x14,0x25, 0x65,0x24,0x94, 0x66,0xEB,0x2E,
    0x7F,0x00,0x01, 0x06,0x00,0x14, 0x07,0x02,0x0C, 0x08,0x02,0x14, 0x09,0x03,0x0C,
    0x0A,0x03,0x14, 0x0B,0x03,0x24, 0x0C,0x03,0x44, 0x0D,0x13,0x44, 0x0E,0x1B,0x44,
    0x0F,0x3F,0x44, 0x12,0xE0,0xEB, 0x7F,0x00,0x00,
};
static const __code uint8_t rx_tab[] = {    // last, after the tones
    0x58,0x84,0x05, 0x41,0x47,0x1A, 0x44,0x08,0xFD, 0x0A,0x7B,0xA0,
};
// Squelch levels 0-9. REG_49: opens at bits 13:7, closes under 6:0, both 137 + dBm. REG_48 goes by the width.
static const __code uint16_t sql48[2][10] = {
    {0x21C2,0x1FBE,0x1FBE,0x1F3D,0x1F3D,0x1E3B,0x1DBA,0x1DBA,0x1D39,0x1D39},   // wide
    {0x21C2,0x1EB8,0x1E37,0x1F37,0x1E37,0x1DB6,0x1BB6,0x1DB6,0x1DB6,0x1DB6},   // narrow
};
static const __code uint16_t sql49[4][10] = {
    {0x0201,0x080D,0x088E,0x090F,0x0990,0x0A11,0x0B13,0x0C15,0x0D17,0x0E19},   // UHF wide
    {0x0101,0x080F,0x0890,0x0911,0x0992,0x0A13,0x0B15,0x0C17,0x0D19,0x0E1B},   // UHF narrow
    {0x0203,0x0B15,0x0B96,0x0C17,0x0C98,0x0D19,0x0D9A,0x0E9C,0x0F9E,0x10A0},   // VHF wide
    {0x0101,0x0B15,0x0B96,0x0C17,0x0C98,0x0D9A,0x0E9C,0x0F9E,0x10A0,0x11A2},   // VHF narrow
};

static void table(const __code uint8_t *t, uint8_t n) __reentrant   // n: bytes
{
    for (; n; n -= 3, t += 3) rf_write(t[0], (uint16_t)t[1] << 8 | t[2]);
}

// REG_30: bits 13:12 the channel width (11 = 25 kHz, 00 = 12.5), 7 mute, 6 TX, 5 RX, 4 VOX, 3 squelch, 2 chip on,
// 1 calibrate. Every write but rf_tx's and rf_tx_end's goes through here with one of these, so nothing else can set TX.
enum { ON = 0x06, IDLE = 0x0E, RX = 0x2E, SQ = 0x08, MUTE = 0x80 };
static uint8_t width;                       // REG_30's high byte: 0x70 wide, 0x40 narrow
static uint8_t sq;                          // SQ, or 0 at level 0: the squelch stays open
static uint8_t dcs;                         // REG_4E is set for DCS
static uint8_t muted;                       // MUTE, or 0
static uint8_t opens;                       // the squelch's opening level, 137 + dBm
static uint16_t src;                        // REG_3A while receiving, and with the microphone on the air
uint16_t rf_vox;                            // REG_64, the VOX levels (open at 13:7, closed under 6:0); 0 = off
static void power(uint8_t lo) __reentrant { rf_write(0x30, (uint16_t)width << 8 | lo | (rf_vox ? 0x10 : 0)); }
static void rx_on(void) { power(RX & ~SQ | sq | muted); }

void rf_init(void)
{
    rf_write(0x30, 0x0000); delay_ms(100);
    rf_write(0x30, 0x4004);                 // on, nothing running
    table(init_tab, sizeof init_tab);
    rf_write(0x30, 0x40A4);                 // muted receive while it calibrates
    rf_write(0x0F, 0x8A24);
    delay_ms(20);
    rf_write(0x30, 0x40A6); delay_ms(100);
    rf_write(0x30, 0x4006); delay_ms(100);
    rf_write(0x1F, 0x5AA9);                 // GPIO0 puts out the tone match
    rf_write(0x57, 0x1C00); rf_write(0x79, 0x1E3C);     // no tone generator
    rf_write(0x7A, 0xA018);                 // the DTMF decoder on
    width = 0x70; sq = SQ; dcs = 0; muted = 0; rf_vox = 0;
}

void rf_freq(uint32_t f) __reentrant        // REG_29:2A count 62.5 Hz
{
    f = f * 4 / 25;                         // under 2^32 to 1 GHz
    rf_write(0x29, f >> 16);
    rf_write(0x2A, f);
}

// The DCS word, as fw.h's bk_golay has it: 0x800 | code, then 11 bits of Golay parity (TIA-603; generator 0xC75).
uint32_t bk_golay(uint16_t code) __reentrant
{
    uint16_t data = code | 0x800, d = data, r = 0;
    for (uint8_t i = 12; i; i--, d <<= 1) {
        r <<= 1;
        if ((d ^ r) & 0x800) r ^= 0x475;
        r &= 0x7FF;
    }
    return data | (uint32_t)r << 12;
}

// REG_5B, the CTCSS match (high byte) and unmatch (low) thresholds, go by the tone: 0B0A under 71.9 Hz, then one less in both bytes from each of these up.
// Taken from stock for the 38 standard tones; between two of them its own step may fall elsewhere.
static const __code uint16_t tone_steps[] = {719, 797, 885, 948, 1035, 1109, 1230, 1413, 1928};

// REG_4A, 4D: CTCSS 1 and 2 in Hz x 100, 55.0 when not wanted; for DCS its bit rate, 134.4. REG_3A's low
// bits turn the detectors on.
void rf_tone(uint16_t t) __reentrant
{
    if (t & 0x8000) {
        uint32_t w = bk_golay(t & 0x1FF);
        if (t & 0x4000) w ^= 0xFFFFFF;      // inverted: stock turns the unused 24th bit too
        rf_write(0x4A, 0x3480); rf_write(0x4D, 0x3480);
        rf_write(0x4B, w >> 16); rf_write(0x4C, w);
        rf_write(0x3A, src = width == 0x70 ? 0x44CA : 0x40CA);
        rf_write(0x4E, 0x2402);
        rf_write(0x5B, 0x0507);
        dcs = 1;
        return;
    }
    rf_write(0x4A, t ? t * 10 : 0x157C); rf_write(0x4D, 0x157C);
    if (dcs) { rf_write(0x4E, 0x2602); dcs = 0; }   // back to CTCSS: what stock leaves there after it transmits
    rf_write(0x3A, src = 0x40C3);
    if (t) {
        uint8_t n = 10;
        for (uint8_t i = 0; i < sizeof tone_steps / 2; i++) if (t >= tone_steps[i]) n--;
        rf_write(0x5B, (uint16_t)(n + 1) << 8 | n);
    }
}

// The second CTCSS detector on, for the 55 Hz tail; after rf_tone, which turns it off. alone: no tone is
// wanted, so the thresholds are 55 Hz's (the RDA1846S register table); else the tone's, narrower for 55 Hz.
void rf_tail(uint8_t alone) __reentrant
{
    rf_write(0x4D, 0x157C);
    if (alone) rf_write(0x5B, 0x1213);
    rf_write(0x3A, src |= 8);
}

void rf_tune(uint32_t f, uint8_t narrow, uint8_t level, uint16_t tone) __reentrant
{
    uint8_t vhf = f < 30000000UL;
    uint16_t q;
    narrow = narrow != 0;
    if (level > 9) level = 9;
    width = narrow ? 0x40 : 0x70;
    power(RX); power(IDLE);
    sq = level ? SQ : 0;
    if (narrow) table(narrow_tab, sizeof narrow_tab); else table(wide_tab, sizeof wide_tab);
    rf_write(0x0A, 0x7C80);
    rf_write(0x05, 0x8763);
    rf_freq(f);
    rf_write(0x48, sql48[narrow][level]);
    q = sql49[(uint8_t)(vhf << 1 | narrow)][level];
    opens = q >> 7;
    rf_write(0x49, q);
    rf_write(0x63, 0x16AD);
    rf_write(0x60, 0x1EBD);
    if (rf_vox) { rf_write(0x64, rf_vox); rf_write(0x03, 0x2B51); rf_write(0x24, 0x0001); }
    rf_tone(tone);
    table(rx_tab, sizeof rx_tab);
    power(ON); rx_on();
}

#ifndef NO_TX
// Stock's order and values. REG_4E: which tone goes out; REG_59: the voice's deviation (bits 15:6) and the tone's.
uint8_t rf_mic;                             // REG_41's low byte, the microphone's gain: stock's MIC GAIN, 15 unless set
static const __code uint8_t tx_tab[] = {0x44,0x0E,0xDD, 0x58,0x84,0x0D};
static const __code uint8_t tx_tab2[] = {0x59,0x07,0x4E, 0x54,0x2A,0x18, 0x63,0x3F,0xFF, 0x40,0x00,0x31};
void rf_tx(uint32_t f, uint16_t tone) __reentrant
{
    uint8_t d = tone >> 15, wide = width == 0x70;
    power(IDLE);
    rf_write(0x05, 0x8763);
    rf_freq(f);
    rf_write(0x4E, d ? 0x2402 : tone ? 0x2702 : 0x2102);
    rf_write(0x4D, d ? 0x3480 : 0x157C);
    if (d) {
        uint32_t w = bk_golay(tone & 0x1FF);
        if (tone & 0x4000) w ^= 0xFFFFFF;
        rf_write(0x4A, 0x3480);
        rf_write(0x4B, w >> 16); rf_write(0x4C, w);
    } else if (tone) rf_write(0x4A, tone * 10);
    rf_write(0x41, 0x4700 | rf_mic);
    table(tx_tab, sizeof tx_tab);
    power(0x46);                            // TX on
    table(tx_tab2, sizeof tx_tab2);
    delay_ms(100);
    rf_write(0x59, wide ? d ? 0x0BC8 : 0x0B4D : d ? 0x0A89 : 0x0A8E);
}

// The tone generators to the air in the microphone's place: a and b in Hz x 10, b 0 for one tone, both 0 for
// silence. REG_3A bits 14:12 pick what goes out: 4 the microphone, 1 and 2 the tones, 3 both. Stock's DTMF writes.
static const __code uint8_t tone_tab[] = {0x57,0x1C,0x01, 0x44,0x00,0x55, 0x7A,0x20,0x4B, 0x3A,0x00,0xC1};
static const __code uint8_t tone_tab2[] = {0x79,0xD9,0x32, 0x7A,0xE0,0x4B, 0x7B,0x00,0x3F};
void rf_tones(uint16_t a, uint16_t b) __reentrant
{
    table(tone_tab, sizeof tone_tab);
    if (!a) return;
    rf_write(0x35, a); rf_write(0x36, b ? b : a);
    rf_write(0x41, 0x070C); rf_write(0x58, 0x8085);
    rf_write(0x3A, b ? 0x30C1 : 0x10C1);
    table(tone_tab2, sizeof tone_tab2);
}

// Back to the microphone, every register as rf_tx had it: stock leaves other gains (0A, 44) and filters (58) behind.
static const __code uint8_t voice_tab[] = {0x44,0x00,0x55, 0x7A,0x20,0x4B, 0x3A,0x00,0xC1, 0x79,0x1E,0x3C, 0x57,0x1C,0x00};
void rf_voice(void)
{
    table(voice_tab, sizeof voice_tab);
    rf_write(0x3A, src);
    rf_write(0x41, 0x4700 | rf_mic);
    table(tx_tab, sizeof tx_tab);
}

// REG_30 bit 11 turns the tone sent into REG_4D's, 55 Hz (for DCS its 134.4 Hz turn-off), or with a phase in
// REG_4E bits 15:14 (10 = 180 degrees) turns the CTCSS tone's phase instead (the RDA1846S register table).
void rf_tx_end(uint8_t tail) __reentrant
{
    rf_write(0x3A, 0x00C1);                 // the microphone off
    rf_write(0x4E, tail == 2 ? 0xA602 : 0x2602); dcs = 0;
    if (tail) { rf_write(0x30, 0x7846); delay_ms(250); }
    if (tail == 2) rf_write(0x4E, 0x2602);
    rf_write(0x0A, 0x7A00);
    rf_write(0x7A, 0xA018);                 // the DTMF decoder back on
}
#endif

void rf_hop(uint32_t f) __reentrant
{
    power(IDLE);
    rf_freq(f);
    power(ON); rx_on();
}

void rf_mute(uint8_t on) __reentrant { muted = on ? MUTE : 0; rx_on(); }
void rf_sleep(void) { power(ON | MUTE); }
void rf_wake(void) { power(RX & ~SQ | MUTE); rx_on(); }     // as stock's battery saver does

uint8_t rf_dtmf(void) { return rf_read(0x7E); }             // bit 4 while a digit is heard, 3:0 the digit (14 *, 15 #)
uint8_t rf_voice_on(void) { return rf_read(0x1C) & 2; }     // VOX: the microphone hears a voice
uint16_t rf_mic_level(void) { return rf_read(0x1A); }       // the voice level, in both bytes (bk_mic)
uint8_t rf_sql_open(void) { return rf_read(0x1C) & 1; }
uint8_t rf_sql_near(void) { return (uint8_t)(rf_read(0x1B) >> 8) >= opens; }
uint8_t rf_tail_heard(void) { return rf_read(0x1C) >> 8 & 1; }
uint8_t rf_tone_heard(void) { return RF_GPIO0; }            // REG_1F: GPIO0 = the tone match, both kinds
int16_t rf_dbm(void) { return (int16_t)(rf_read(0x1B) >> 8) - 137; }
uint8_t rf_noise(void) { return rf_read(0x1B); }
