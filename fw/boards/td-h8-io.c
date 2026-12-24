// TD-H8: what sys.c, keys.c and fm.c do with the TD-H3's own pins.
#include "fw.h"

static __xdata uint8_t lamp, keyed;        // the flashlight's duty; the PA's, 0: no bias

void ports_init(void)
{
    // Latches first, so no pin glitches as it becomes an output: RF paths off (active low), amplifier,
    // beeper, lamp, Bluetooth and backlight off, P0.2 (APC, the PA's bias) low, the panel selected.
    P0 = 0x08; P1 = 0xFA; P2 = 0x10; P3 = 0x7F; P4 = 0x36; P5 = 0x00;
    P0TRIS = 0xFC; P1TRIS = 0x0D; P2TRIS = 0x7E; P3TRIS = 0x60; P4TRIS = 0xFE; P5TRIS = 0x3A;
    P40CFG = 1;                             // battery sense is analog
    // PWM3 -> P4.3, the backlight: the TD-H3's rate and period 200. Code 5 there is PG3 in the CMS80F261x
    // datasheet (3.4). Stock only switches the pin.
    PWMCON = 0; PWMOE |= 8; PWM23PSC = 1; PWMLOADEN |= 8; PWMPINV &= ~8;
    PWM3DIV = 0; PWMCNTM |= 8; PWMP3H = 0; PWMP3L = 200; PWMD3H = 0; PWMD3L = 0; PWMCNTE |= 8;
    P43CFG = 5;
    // PWM1: the PA's bias on P0.2 while it transmits, as stock sets it, else the flashlight on P5.1. Period 200, 0 now.
    PWMOE |= 2; PWM01PSC = 5; PWMLOADEN |= 2; PWMPINV &= ~2;
    PWM1DIV = 0; PWMCNTM |= 2; PWMP1H = 0; PWMP1L = 200; PWMD1H = 0; PWMD1L = 0; PWMCNTE |= 2;
    lamp = keyed = 0;
}

void backlight(uint8_t duty) __reentrant { PWMCNTE &= ~8; PWMD3L = duty; PWMCNTE |= 8; }
static void pwm1(uint8_t duty) __reentrant { PWMCNTE &= ~2; PWMD1L = duty; PWMCNTE |= 2; }
// P5.1 has no other PWM output (datasheet 3.4), so the lamp dims only while the PA doesn't need PWM1. Meanwhile
// medium and high are full, low and moonlight dark.
static void lamp_out(void)
{
    if (keyed || !lamp || lamp == 200) { P51CFG = 0; LAMP = lamp > (keyed ? 50 : 0); }
    else { pwm1(lamp); P51CFG = 5; }
}
void torch_pwm(uint8_t duty) __reentrant { lamp = duty; lamp_out(); }
void key_light(uint8_t duty) __reentrant { (void)duty; }
#ifdef NO_TX
void apc(uint8_t duty) __reentrant { (void)duty; }                  // P0.2 stays low
#else
// P0.2 is a plain output at 0 but while the PA has its bias: the lamp's duty never gets there.
void apc(uint8_t duty) __reentrant
{
    if (!duty && !keyed) return;            // the battery saver's: the lamp goes on undisturbed
    P02CFG = 0;
    keyed = duty;
    pwm1(0); lamp_out();
    if (!duty) return;
    pwm1(duty);
    delay_ms(1);                            // many periods: the new duty is out before the pin has it
    P02CFG = 5;
}
#endif
void voice(uint8_t n) __reentrant { (void)n; }                      // ponytail: not looked at yet

// Keypad: rows P1.7-P1.4, columns P3.4-P3.0 pulled up on the board. Stock drives all four rows; here
// only the one scanned is an output, at 0, so two keys in a column never short a high row to a low one.
//        P3.4   P3.3  P3.2  P3.1  P3.0
// P1.7   MENU    1     4     7     VFO
// P1.6   UP      2     5     8     BL
// P1.5   DOWN    3     6     9     A/B
// P1.4   EXIT    *     0     #
// The flashlight and side keys close P1.7 and P1.6 onto one column at once: P3.4, P3.3 and P3.2.
// PTT is P1.1, which is also USB-C's receive line.
static const __code uint8_t map[4][5] = {
    {K_MENU, K_1, K_4, K_7, K_EXIT}, {K_UP, K_2, K_5, K_8, K_BL},   // V/M on both VFO and EXIT
    {K_DOWN, K_3, K_6, K_9, K_AB}, {K_EXIT, K_STAR, K_0, K_HASH, K_NONE},
};
uint8_t ptt_ok, ptt_key;                    // as keys.c has them

static uint8_t ptt_down(void)               // low all of 0.4 ms and more: a byte from the computer isn't
{
    for (uint8_t i = 120; i; i--) { if (PTT_N) return 0; udelay(); }
    return 1;
}

uint8_t key_scan(void)
{
    static __data uint8_t speed;
    uint8_t c, r, m, both = 0xFF, k = K_NONE;
    c = remote ? (loader_armed ? USB_LOADER : USB_REMOTE) : USB_CLONE;   // to rkey: as in keys.c
    if (c != speed) {
        uart_usb_fast(speed = c);
        if (!remote) mirror = loader_armed = 0;
    }
    if (remote) { remote_tick(); remote_poll(); if (rkey) return rkey; }
    P1 &= 0x0F;
    for (r = 0, m = 0x80; r < 4; r++, m >>= 1) {
        P1TRIS = P1TRIS & 0x0F | m;
        udelay(); udelay();
        c = ~P3 & 0x1F;
        if (r < 2) both &= c;
        for (uint8_t i = 0; c; i++, c = c << 1 & 0x1F) if (c & 0x10) k = map[r][i];
    }
    P1TRIS &= 0x0F;
    if (both & 0x1C) k = both & 0x10 ? K_SIDE2 : both & 8 ? K_SIDE1 : K_NONE;   // K_SIDE2: the flashlight. ponytail: side key 2 alone has no job yet
    c = ptt_down();
    if (!c && k != K_SIDE1) ptt_ok = 1;
    else if (!ptt_ok) return K_NONE;        // still held from power-on
    if (loader_armed) {                     // this radio's loader looks at the flashlight key, not PTT
        if (k == K_SIDE2) remote_loader();
        k = c = 0;                          // and no PTT may key up meanwhile
    }
    ptt_key = !c ? K_NONE : both & 4 ? K_SK2 : k;              // with PTT only: side key 1 (slot B) hides the keys on its two rows
    return c ? K_PTT : k;
}
