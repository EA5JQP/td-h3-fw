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
// for squelch open and T for tone heard. The screen shows the same; the flashlight blinks at the start.
// The RX LED follows the chip's squelch.
#include "fw.h"
#include "rf.h"
int16_t uart_getc(void);
void uart_putc(uint8_t c);

__bit maps_ok;                              // eeprom.c clears it for radio.c, which isn't here
static __xdata uint8_t blk[32];

static __xdata uint32_t freq, typed;
static __xdata uint8_t narrow, method, digits, frac, level, sound, mute, sleep;
static __xdata uint16_t tone;

// lcd.c is the whole firmware's; what it wants from the files that aren't here:
uint8_t mirror;
__xdata uint16_t pal[8];
void remote_fill(uint8_t x, uint8_t y, uint8_t w, uint8_t h, uint16_t c) __reentrant { (void)x; (void)y; (void)w; (void)h; (void)c; }
void remote_text(uint8_t x, uint8_t y, const char *s, uint8_t scale, uint16_t fg, uint16_t bg) __reentrant { (void)x; (void)y; (void)s; (void)scale; (void)fg; (void)bg; }
void keys_text(uint8_t x, uint8_t y, const __code char *s) { (void)x; (void)y; (void)s; }

static __bit on_lcd;                        // emit() fills line for show() instead of sending
static __xdata char line[22];
static __xdata uint8_t len, heard, last;    // bytes from the computer so far, and the last one

static void emit(uint8_t c)
{
    if (!on_lcd) uart_putc(c);
    else if (len < sizeof line - 1) line[len++] = c;
}

static void show(uint8_t y, uint8_t scale, uint8_t colour) __reentrant
{
    line[len] = 0;
    len = 0;
    lcd_text(1, y, line, scale, colour);
}

static void put(const __code char *s) { while (*s) emit(*s++); }

static void decn(uint32_t v, uint8_t n) __reentrant          // n digits, zeros in front
{
    char b[9];
    uint8_t i = n;
    while (i) { b[--i] = '0' + (uint8_t)(v % 10); v /= 10; }
    while (i < n) emit(b[i++]);
}

static void hex4(uint16_t v) __reentrant
{
    for (uint8_t i = 4; i; i--, v <<= 4) { uint8_t d = v >> 12; emit(d < 10 ? '0' + d : 'A' - 10 + d); }
}

static void hex2(uint8_t v) __reentrant
{
    for (uint8_t i = 2; i; i--, v <<= 4) { uint8_t d = v >> 4; emit(d < 10 ? '0' + d : 'A' - 10 + d); }
}

static void dump(void)
{
    for (uint16_t a = 0; a < 0x2000; a += 32) {
        uint8_t sum = 0;
        WDT_KICK();
        put("e "); hex4(a); emit(' ');
        if (!ee_read(a, blk, 32)) { put("no answer\r\n"); return; }
        for (uint8_t i = 0; i < 32; i++) { hex2(blk[i]); sum += blk[i]; }
        emit(' '); hex2(sum); put("\r\n");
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
    decn(freq / 100000UL, 3); emit('.'); decn(freq % 100000UL, 5);
    emit(' '); emit(narrow ? 'N' : 'W'); emit(' '); emit(method); emit(' ');
    if (d < 0) { emit('-'); d = -d; }
    decn(d, 3);
    put(" dBm noise "); decn(rf_noise(), 3);
    put(" 1C="); hex4(flags);
    put(" s"); decn(level, 1); emit(' ');
    emit(flags & 1 ? 'O' : '-'); emit(tone && rf_tone_heard() ? 'T' : '-');
    put("\r\n");
}

// The same readings on the screen, and a clock: if it counts, the program runs.
static void screen(void)
{
    int16_t d = rf_dbm();
    uint16_t flags = rf_read(0x1C);
    on_lcd = 1;
    decn(freq / 100000UL, 3); emit('.'); decn(freq % 100000UL, 5); show(30, 2, P_FG);
    if (d < 0) { emit('-'); d = -d; }
    decn(d, 3); put(" dBm "); emit(flags & 1 ? 'O' : '-'); show(52, 2, P_OK);
    put("CHIP "); hex4(rf_read(0x00)); put("  FLAGS "); hex4(flags); show(78, 1, P_FG);
    put("METHOD "); emit(method); put("  "); emit(narrow ? 'N' : 'W'); put("  SQL "); decn(level, 1); show(90, 1, P_FG);
    put("USB IN "); decn(heard, 3); put("  LAST "); hex4(last); show(102, 1, P_FG);
    put("RUNNING "); decn(now() / 200, 3); put(" s"); show(114, 1, P_ACC);
    on_lcd = 0;
}

void main(void)
{
    uint16_t t;
    uint8_t n = 0;
    int16_t c;
    sys_init();
    on_lcd = 0; len = heard = last = mirror = text_pad = 0;
    LAMP = 1; delay_ms(300); LAMP = 0;      // the first sign of life: the flashlight blinks
    backlight(200);
    pal[P_BG] = 0x0010; pal[P_FG] = 0xFFFF; pal[P_OK] = 0x07E0; pal[P_ACC] = 0xFD20;
    LCD_CS = 0;
    lcd_init();
    lcd_text(1, 4, "TD-H8 RX TEST", 1, P_ACC);
    put("\r\nTD-H8 RX test, chip ");
    rf_init();
    hex4(rf_read(0x00));
    put("\r\n");
    freq = 14550000UL; narrow = 0; method = 'f'; level = 5; tone = 0; sound = mute = sleep = 0;   // XDATA isn't cleared at power-on
    clear();
    tune('f');
    t = now();
    for (;;) {
        WDT_KICK();
        if ((c = uart_getc()) >= 0) { heard++; last = c; key(c); }
        AMP_ON = sound && rf_sql_open() && (!tone || rf_tone_heard());
        if ((uint16_t)(now() - t) >= 40) { t = now(); report(); if (!n--) { n = 4; screen(); } }   // the screen once a second: it takes a while
    }
}
