// TD-H8 pins: the TD-H3's MCU (hw.h has its registers) on another board, with an AT1846S.
// From the H8's pin list and what stock firmware NICMODH8 V3.2 (230923) does in tools/emu_h8.py.
#ifndef TD_H8_H
#define TD_H8_H

#define P02CFG XREG(0xF002)
#define P43CFG XREG(0xF043)
#define P51CFG XREG(0xF051)
#define PWM3DIV XREG(0xF12D)
#define PWMP3L XREG(0xF136)
#define PWMP3H XREG(0xF137)
#define PWMD3L XREG(0xF146)
#define PWMD3H XREG(0xF147)

__sbit __at(0x83) LCD_RST;   // P0.3
__sbit __at(0x86) LCD_CS;    // P0.6
__sbit __at(0x87) LCD_CD;    // P0.7  0 = command
__sbit __at(0x90) LED_TX;    // P1.0
__sbit __at(0x91) PTT_N;     // P1.1  shared with UART1 RX
__sbit __at(0x92) LED_RX;    // P1.2
__sbit __at(0xA2) FM_SDA;    // P2.2  BK1080
__sbit __at(0xA3) FM_SCL;    // P2.3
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

// What the shared code needs to know of a board, as hw.h has it for the TD-H3
#define RF_AT1846S                          // bk_at1846s.c on rf_at1846s.c
#define RX_MIN 13700000UL                   // the AT1846S has no AM, so the air band and what is under it are left out
#define RX_MIN_S "137"
#define MODE_MAX MOD_FM                     // the chip has no AM or SSB
#define TAIL_TONE 0                         // the 55 Hz tail has its own detector: no tone needed
#define MARGIN 10                           // columns left blank at each side: the case hides the panel's edges from an angle
#define W 140                               // the screens' width, a plain number: SDCC takes a sum over 127 for an overflow
#if W + 2 * MARGIN != 160
#error "the margins and W make up the panel's 160 columns"
#endif
#define BATT_AIN 12                         // P4.0
#define ADC_REF 0xE0                        // 3.0 V: P4.0 has 2.06 V at 7.9 V, over the TD-H3's 2.0 V, which read 4095 for good
#define BATT_UV_PER_COUNT 2822UL            // 2812 read where the supply as reference gave 2546, and that one had 7970 mV at 2559
#define BOARD_NAME "TD-H8"
#define VFO_A 14550000UL                    // the 2 m calling frequency outside the Americas
#define VFO_B 43350000UL                    // and 70 cm's
#define OFF_UHF 152                         // OFFSET's standard on 70 cm, 50 kHz steps: 7.6 MHz
#define MENU_HIDES                          // main.c menu_hidden: items this board hasn't got
#define HIDDEN(i) menu_hidden(i)
#define HID_UNDER(i) hid_under(i)
#define NHIDDEN hid_under(M_N)
void ports_init(void);                      // td-h8-io.c
#define PANEL_RGB                           // the TD-H3's is BGR
#define EE_SDA_IN()  (P4TRIS &= ~0x20)
#define EE_SDA_OUT() (P4TRIS |= 0x20)
#define LEDS(g, r) do { LED_RX = (g) != 0; LED_TX = (r) != 0; } while (0)   // one of each, whatever the slot
// Stock H8's EEPROM map, from its own reads in the emulator and CHIRP's tdh8.py (less its 8-byte
// ident). Channel records, FM presets and the power table are where the TD-H3 has them.
#define EE_NAMES   0x0D40
#define EE_NAME_SZ 16
#define EE_USED    0x1A00
#define EE_SCAN    0x1A20
#define EE_DTMF    0x1E30
#define EE_FMUSED  0x1B70
#define CLONE_ID   0x1C                     // not the TD-H3's: its tools, which know another map, get no answer

#ifndef FW_H                                // fw.h has these for the full firmware
// boards/td-h8.c: these keep the names and meanings fw.h gives them on the TD-H3
void t0_isr(void) __interrupt(1);           // SDCC emits the vectors only if main's file sees these
void t1_isr(void) __interrupt(3);
void uart1_isr(void) __interrupt(6);
void sys_init(void);
uint16_t now(void);                         // 5 ms ticks
void delay_ms(uint16_t ms) __reentrant;
void udelay(void);
int16_t uart_getc(void);                    // USB-C, 38400: -1 if nothing
void uart_putc(uint8_t c);
void radio_rx_path(uint8_t uhf) __reentrant;

#endif

#endif
