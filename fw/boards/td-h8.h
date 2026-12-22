// TD-H8 pins: the TD-H3's MCU (hw.h has its registers) on another board, with an AT1846S.
// From the H8's pin list and what stock firmware NICMODH8 V3.2 (230923) does in tools/emu_h8.py.
#ifndef TD_H8_H
#define TD_H8_H

#define P43CFG XREG(0xF043)

__sbit __at(0x83) LCD_RST;   // P0.3
__sbit __at(0x86) LCD_CS;    // P0.6
__sbit __at(0x87) LCD_CD;    // P0.7  0 = command
__sbit __at(0x90) LED_TX;    // P1.0
__sbit __at(0x91) PTT_N;     // P1.1  shared with UART1 RX
__sbit __at(0x92) LED_RX;    // P1.2
__sbit __at(0xA4) RF_LE;     // P2.4  AT1846S 3-wire bus, 0 = selected
__sbit __at(0xA5) RF_SDA;    // P2.5
__sbit __at(0xA6) RF_SCK;    // P2.6
__sbit __at(0xA7) RF_GPIO0;  // P2.7  the AT1846S's tone match
// RF path enables, each 0 = on: stock has exactly one low, by band and by RX or TX
__sbit __at(0xB5) TXU_N;     // P3.5
__sbit __at(0xB6) TXV_N;     // P3.6
__sbit __at(0xC1) URX_N;     // P4.1
__sbit __at(0xC2) VRX_N;     // P4.2
__sbit __at(0xC3) LCD_BL;    // P4.3
__sbit __at(0xC4) EE_SCL;    // P4.4
__sbit __at(0xC5) EE_SDA;    // P4.5
__sbit __at(0xC6) BEEP;      // P4.6
__sbit __at(0xC7) BT_ON;     // P4.7
__sbit __at(0xD9) LAMP;      // P5.1
__sbit __at(0xDB) AMP_ON;    // P5.3

// boards/td-h8.c: these keep the names and meanings fw.h gives them on the TD-H3
void t0_isr(void) __interrupt(1);           // SDCC emits the vectors only if main's file sees these
void uart1_isr(void) __interrupt(6);
void sys_init(void);
uint16_t now(void);                         // 5 ms ticks
void delay_ms(uint16_t ms) __reentrant;
int16_t uart_getc(void);                    // USB-C, 38400: -1 if nothing
void uart_putc(uint8_t c);
void radio_rx_path(uint8_t uhf) __reentrant;

#endif
