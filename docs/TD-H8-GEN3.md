# TD-H8 Gen 3 hardware

The TD-H8's case with a BK4829 in place of the AT1846S. **Nothing here has been checked on a radio or its board yet**: it
is all read from TIDRADIO's firmware `H8_4829_260130.BIN` (62,257 bytes, SHA-256 `a23c02d6...fa04f`; plain 8051 code, not in
git), so parts are named by how the firmware talks to them. "Seen" means that firmware did it in `tools/emu_h8g3.py`, "code" that it was
only read in the disassembly; addresses are code addresses in that image. `tools/test_emu_h8g3.py` repeats the pin checks.

In short: the MCU's registers, screen, keypad, EEPROM, PA bias and band switches are where the TD-H8 has them
(`fw/boards/td-h8.h`). The RF chip, FM chip and font ROM are of the TD-H3's kind, on other pins.

## Pins

| Pin | Dir | Use | TD-H8 | Evidence |
|---|---|---|---|---|
| P0.0 | out | font ROM select, 0 = selected | | seen (0xDA6F) |
| P0.1 | in | font ROM data out | | seen |
| P0.2 | PWM1 | PA bias, period 200 | same | seen |
| P0.3 | out | LCD reset | same | code (0x780E) |
| P0.4, P0.5 | SPI | LCD clock, data | same | seen |
| P0.6 | out | font ROM clock | LCD select | seen |
| P0.7 | out | LCD D/C, 0 = command | same | seen |
| P1.0 | out | TX LED, 1 = lit | same | seen |
| P1.1 | in | PTT, 0 = pressed; UART1 RX (cable) | same | seen |
| P1.2 | out | RX LED, 1 = lit | same | seen |
| P1.3 | out | UART1 TX (cable) | same | code |
| P1.4-P1.7 | out | keypad rows | same | seen |
| P2.0, P2.1 | | UART0 RX, TX (Bluetooth) | same | code |
| P2.2 | both | FM chip SDA | same | seen |
| P2.3 | out | FM chip SCL | same | seen |
| P2.4 | in | not used by stock: perhaps the BK4829's interrupt line | AT1846S select | open |
| P2.5 | both | BK4829 data | AT1846S data | seen |
| P2.6 | out | BK4829 select, 0 = selected | AT1846S clock | seen |
| P2.7 | out | BK4829 clock | AT1846S GPIO0 | seen |
| P3.0-P3.4 | in | keypad columns | same | seen |
| P3.5 | out | UHF TX path, 0 = on | same | seen |
| P3.6 | out | VHF TX path, 0 = on | same | seen |
| P3.7 | out | font ROM data in | Bluetooth state | seen |
| P4.0 | ADC | battery, channel 12 | same | code; divider not known |
| P4.1 | out | UHF RX path, 0 = on | same | seen |
| P4.2 | out | VHF RX path, 0 = on | same | seen |
| P4.3 | PWM3 | screen light, 0-200 | switched | seen |
| P4.4, P4.5 | | EEPROM SCL, SDA | same | seen |
| P4.6 | out | beep | same | code |
| P4.7 | out | Bluetooth: a 300 ms pulse at 1 turns it on or off | a level, 1 = on | seen |
| P5.1 | in | Bluetooth state, polled at 0xE9D0. The alarm flips it too, though it is an input: it was the lamp | lamp | code |
| P5.2 | out | flashlight, 1 = lit: on, blinking, off in turn (0xE69A) | | code |
| P5.3 | out | speaker amplifier, 1 = on | same | seen |
| P5.4, P5.5 | out | voice chip data, clock | same | code |
| P5.0, P5.6, P5.7 | | no use found | | |

Stock sets the direction registers P0-P5 to FD FD EE E0 FE FD (1 = output). RX and TX paths split at 300 MHz. All four
path pins are high while the battery saver sleeps. The font ROM has taken P0.6, the TD-H8's LCD select, so the panel must have its select tied low.

## Keys

The matrix is the TD-H8's. Three keys pull a column to ground with every row high, as there; stock's codes and what they
do on a blank EEPROM: P3.4 (0x16) the **alarm, which transmits**, P3.3 (0x11) monitor, P3.2 (0x12) weather. Which button
is which on the case is not known. Emulate a radio's P3.4 key, don't try it on the air.

## Chips

- **BK4829**: the BK4819's 3-wire bus and registers, but not its settings. Of the registers both start-up tables write, only 1E, 34, 35, 4E
  and 77 have the same value in the TD-H3's `bk4819.c` and this stock: gains (10-14), 1F, 28-2A, 33, 3E, 49, 4D, 53, 7B, 7D all
  differ. Stock's tables start at 0x6EB8. Its receive set-up ends with 30=BFF1, its key-up with 30=C1FE and 50=3B20, as the BK4819's do.
  It sets REG_33 to 0040, where the TD-H3's stock has BD00. Don't transmit with the TD-H3's values.
- **FM chip**: answers at I2C address 0x20 with the control word in REG_02, as the TD-H3's RDA5807M does; not a BK1080.
- **Font ROM**: fast read 0x0B, and its 8x16 letters at `0x3B7C0`, as the TD-H3's GT21L16S2W.
- **Screen**: 160 x 128, ST7735S commands, MADCTL 60, no column offset: the TD-H8's.
- **EEPROM**: 8 KB, factory marker 0x85 at 0x1FF0, power table from 0x1F50, as on the TD-H8. The rest is not compared yet.
- **Clone ID**: CHIRP uses `PVOJH` 3C 14 (TD-H8 1C, TD-H3 5C). Neither this stock nor the TD-H8's answers a hello in the emulator.

## To check on a radio, in this order

1. Read the whole EEPROM and keep it: the power table is the radio's own.
2. Look at the board: the MCU's and RF chip's markings, and where P2.4 goes.
3. A receive-only test build: BK4829 chip ID (REG_00), screen, keys, battery against a multimeter, lamp on P5.2.
4. Transmit last, into a dummy load, with the stock's BK4829 values.

Flashing is stock's updater over a Kenwood cable; TIDRADIO's note says to hold the third side button while switching on.
