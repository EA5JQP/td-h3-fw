// TD-H8 board: ports, 5 ms tick, watchdog, USB-C UART, receive path. The MCU set-up is the TD-H3's
// (sys.c); both stock firmwares do the same. Nothing here can turn a transmit path on.
#include "hw.h"

static volatile uint16_t ticks;

void t0_isr(void) __interrupt(1)            // Fsys/12 = 4 MHz: 20000 counts = 5 ms
{
    TH0 = 0xB1; TL0 = 0xE0;
    ticks++;
}

void t1_isr(void) __interrupt(3) { }         // fw.h names it; T1 never runs here

uint16_t now(void)
{
    uint16_t t;
    __bit ea = EA;
    EA = 0; t = ticks; EA = ea;
    return t;
}

void delay_ms(uint16_t ms) __reentrant
{
    uint16_t start = now(), n = (ms + 4) / 5;
    while ((uint16_t)(now() - start) < n) WDT_KICK();
}

// UART1 on its interrupt, as in sys.c: polled, a typed line lost bytes behind one 32-bit division.
static __xdata uint8_t rx[16];
static volatile uint8_t rx_in, rx_out;      // free-running
static volatile __bit tx_done;

void uart1_isr(void) __interrupt(6)
{
    if (SCON1 & 0x01) {
        uint8_t c = SBUF1;                  // before clearing RI: the next byte may land in between
        SCON1 &= ~0x01;
        if ((uint8_t)(rx_in - rx_out) < sizeof rx) rx[rx_in++ & 15] = c;   // full: dropped
    }
    if (SCON1 & 0x02) { SCON1 &= ~0x02; tx_done = 1; }
}

void udelay(void)
{
    volatile uint8_t i = 6;
    while (--i) ;
}

int16_t uart_getc(void)
{
    return rx_in == rx_out ? -1 : rx[rx_out++ & 15];
}

void uart_putc(uint8_t c)
{
    uint16_t t = 60000;                     // well over a byte at 38400
    tx_done = 0;
    SBUF1 = c;
    while (!tx_done && --t) ;
}

static void paths_off(void) { VRX_N = 1; URX_N = 1; TXV_N = 1; TXU_N = 1; }

void radio_rx_path(uint8_t uhf) __reentrant { paths_off(); if (uhf) URX_N = 0; else VRX_N = 0; }

void sys_init(void)
{
    EA = 0;
    // Latches first, so no pin glitches as it becomes an output: RF paths off, amplifier, beeper, lamp and
    // Bluetooth off, P0.2 (APC, the PA's bias) low.
    P0 = 0x40; P1 = 0xFA; P2 = 0x10; P3 = 0x7F; P4 = 0x36; P5 = 0x00;
    paths_off();
    P0TRIS = 0xFC; P1TRIS = 0xFD; P2TRIS = 0x7E; P3TRIS = 0x60; P4TRIS = 0xFE; P5TRIS = 0x3A;

    CKCON = (CKCON & 0x1F) | 0xE0;          // longest watchdog period
    TA = 0xAA; TA = 0x55; WDCON |= 0x02;
    WDT_KICK();

    CKCON &= ~0x18;                         // T0 at Fsys/12
    TMOD = 0x11;
    TH0 = 0xB1; TL0 = 0xE0;
    TCON |= 0x10;
    IE = 0x42;                              // ET0, ES1

    SCON1 = (SCON1 & 0x3F) | 0x40;
    FUNCCR = (FUNCCR & 0x8F) | 0x30;
    SCON1 |= 0x10;
    BRTCON &= 0xF8;
    PCON |= 0x40;
    BRTDL = 0xB2; BRTDH = 0xFF;             // 38400 at 48 MHz
    BRTCON |= 0x80;
    PS_RXD1 = 0x11;
    P11CFG = 2; P13CFG = 2;
    rx_in = rx_out = 0; ticks = 0;
    EA = 1;
}
