// TD-H8 receive test: tunes the AT1846S and reports what it hears over USB-C (38400 8N1). It can't
// transmit: there is no TX code in this image and both TX paths stay off.
//
//   145.5 Enter   tune to 145.500 MHz        w n   wide, narrow
//   f h r         how the next frequencies are set: f all of the channel (as stock does), h receiver
//                 off, frequency, receiver on; r the frequency registers alone
//   5s            squelch level 0-9, 0 = always open
//   88.5t 23d 23i   CTCSS, DCS normal, DCS inverted; 0t none
//   a             sound on, off: the amplifier follows the squelch and the tone
//   m z           mute, sleep: again to end it
//   e             the EEPROM, all 8 KB: 256 lines "e AAAA 32 bytes in hex, their sum" (tools/h8backup.py
//                 saves it). It is only ever read here.
//
// Five lines a second: frequency, width, method, dBm, noise, REG_1C (its flags), squelch level, then O
// for squelch open and T for tone heard. The RX LED follows the chip's squelch.
#include "fw.h"
#include "rf.h"
int16_t uart_getc(void);
void uart_putc(uint8_t c);

__bit maps_ok;                              // eeprom.c clears it for radio.c, which isn't here
static __xdata uint8_t blk[32];

static __xdata uint32_t freq, typed;
static __xdata uint8_t narrow, method, digits, frac, level, sound, mute, sleep;
static __xdata uint16_t tone;

static void put(const __code char *s) { while (*s) uart_putc(*s++); }

static void decn(uint32_t v, uint8_t n) __reentrant          // n digits, zeros in front
{
    char b[9];
    uint8_t i = n;
    while (i) { b[--i] = '0' + (uint8_t)(v % 10); v /= 10; }
    while (i < n) uart_putc(b[i++]);
}

static void hex4(uint16_t v) __reentrant
{
    for (uint8_t i = 4; i; i--, v <<= 4) { uint8_t d = v >> 12; uart_putc(d < 10 ? '0' + d : 'A' - 10 + d); }
}

static void hex2(uint8_t v) __reentrant
{
    for (uint8_t i = 2; i; i--, v <<= 4) { uint8_t d = v >> 4; uart_putc(d < 10 ? '0' + d : 'A' - 10 + d); }
}

static void dump(void)
{
    for (uint16_t a = 0; a < 0x2000; a += 32) {
        uint8_t sum = 0;
        WDT_KICK();
        put("e "); hex4(a); uart_putc(' ');
        if (!ee_read(a, blk, 32)) { put("no answer\r\n"); return; }
        for (uint8_t i = 0; i < 32; i++) { hex2(blk[i]); sum += blk[i]; }
        uart_putc(' '); hex2(sum); put("\r\n");
    }
}

static void tune(uint8_t how) __reentrant
{
    radio_rx_path(freq >= 30000000UL);
    if (mute) rf_mute(mute = 0);
    if (how != 'r') sleep = 0;              // the others turn the receiver back on
    if (how == 'f') rf_tune(freq, narrow, level, tone); else if (how == 'h') rf_hop(freq); else rf_freq(freq);
}

static void clear(void) { typed = 0; digits = 0; frac = 0xFF; }

static void key(uint8_t c) __reentrant
{
    if (c >= '0' && c <= '9') {
        if (frac == 0xFF ? digits < 3 : frac < 5) {
            typed = typed * 10 + (c - '0');
            digits++;
            if (frac != 0xFF) frac++;
        }
    } else if (c == '.') {
        if (frac == 0xFF) frac = 0;
    } else if (c == '\r' || c == '\n') {
        if (!digits) return;
        if (frac == 0xFF) frac = 0;
        while (frac < 5) { typed *= 10; frac++; }
        if (typed >= 13600000UL && typed <= 17400000UL || typed >= 40000000UL && typed <= 52000000UL) {
            freq = typed;
            tune(method);
        } else put("136-174, 400-520 MHz\r\n");
        clear();
    } else if (c == 'w' || c == 'n') { narrow = c == 'n'; tune('f'); }
    else if (c == 'f' || c == 'h' || c == 'r') method = c;
    else if (c == 's') { if (digits) { level = typed; tune('f'); } clear(); }
    else if (c == 't') { if (digits) { tone = frac == 0xFF ? typed * 10 : typed; tune('f'); } clear(); }
    else if (c == 'd' || c == 'i') {        // the code's digits are octal
        uint16_t t = typed;
        if (digits) {
            tone = (c == 'd' ? 0x8000 : 0xC000) | (t / 100 << 6 | t / 10 % 10 << 3 | t % 10) & 0x1FF;
            tune('f');
        }
        clear();
    }
    else if (c == 'a') sound = !sound;
    else if (c == 'e') dump();
    else if (c == 'm') rf_mute(mute = !mute);
    else if (c == 'z') { if ((sleep = !sleep)) rf_sleep(); else rf_wake(); }
}

static void report(void)
{
    int16_t d = rf_dbm();
    uint16_t flags = rf_read(0x1C);
    LED_RX = flags & 1;
    decn(freq / 100000UL, 3); uart_putc('.'); decn(freq % 100000UL, 5);
    uart_putc(' '); uart_putc(narrow ? 'N' : 'W'); uart_putc(' '); uart_putc(method); uart_putc(' ');
    if (d < 0) { uart_putc('-'); d = -d; }
    decn(d, 3);
    put(" dBm noise "); decn(rf_noise(), 3);
    put(" 1C="); hex4(flags);
    put(" s"); decn(level, 1); uart_putc(' ');
    uart_putc(flags & 1 ? 'O' : '-'); uart_putc(tone && rf_tone_heard() ? 'T' : '-');
    put("\r\n");
}

void main(void)
{
    uint16_t t;
    int16_t c;
    sys_init();
    put("\r\nTD-H8 RX test, chip ");
    rf_init();
    hex4(rf_read(0x00));
    put("\r\n");
    freq = 14550000UL; narrow = 0; method = 'f'; level = 5; tone = 0; sound = 0;
    clear();
    tune('f');
    t = now();
    for (;;) {
        WDT_KICK();
        if ((c = uart_getc()) >= 0) key(c);
        AMP_ON = sound && rf_sql_open() && (!tone || rf_tone_heard());
        if ((uint16_t)(now() - t) >= 40) { t = now(); report(); }
    }
}
