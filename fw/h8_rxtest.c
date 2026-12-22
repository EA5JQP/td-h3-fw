// TD-H8 receive test: tunes the AT1846S and reports what it hears over USB-C (38400 8N1). It can't
// transmit: there is no TX code in this image and both TX paths stay off.
//
//   145.5 Enter   tune to 145.500 MHz        w n   wide, narrow
//   f h r         how the next frequencies are set: f all of the channel (as stock does), h receiver
//                 off, frequency, receiver on; r the frequency registers alone
//   a             speaker amplifier on, off
//
// Five lines a second: frequency, width, method, dBm, noise, REG_1C (its flags). The RX LED follows
// REG_1C bit 0, the chip's squelch.
#include "hw.h"
#include "rf.h"

static __xdata uint32_t freq, typed;
static __xdata uint8_t narrow, method, digits, frac;

static void put(const __code char *s) { while (*s) uart_putc(*s++); }

static void dec(uint32_t v, uint8_t n) __reentrant          // n digits, zeros in front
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

static void tune(uint8_t how) __reentrant
{
    radio_rx_path(freq >= 30000000UL);
    if (how == 'f') rf_tune(freq, narrow); else if (how == 'h') rf_hop(freq); else rf_freq(freq);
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
    else if (c == 'a') AMP_ON = !AMP_ON;
}

static void report(void)
{
    int16_t d = rf_dbm();
    uint16_t flags = rf_read(0x1C);
    LED_RX = flags & 1;
    dec(freq / 100000UL, 3); uart_putc('.'); dec(freq % 100000UL, 5);
    uart_putc(' '); uart_putc(narrow ? 'N' : 'W'); uart_putc(' '); uart_putc(method); uart_putc(' ');
    if (d < 0) { uart_putc('-'); d = -d; }
    dec(d, 3);
    put(" dBm noise "); dec(rf_noise(), 3);
    put(" 1C="); hex4(flags);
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
    freq = 14550000UL; narrow = 0; method = 'f';
    clear();
    tune('f');
    t = now();
    for (;;) {
        WDT_KICK();
        if ((c = uart_getc()) >= 0) key(c);
        if ((uint16_t)(now() - t) >= 40) { t = now(); report(); }
    }
}
