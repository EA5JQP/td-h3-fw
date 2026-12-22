// The RF chip, whichever a board has. So far only rf_at1846s.c (TD-H8) is behind this; the TD-H3's
// bk4819.c keeps its bk_* names. Chip registers only: RF path switches and the amplifier are the board's.
#ifndef RF_H
#define RF_H

#include <stdint.h>

void rf_write(uint8_t reg, uint16_t v) __reentrant;
uint16_t rf_read(uint8_t reg) __reentrant;
void rf_init(void);                         // blocks about 0.5 s; leaves the receiver off
void rf_tune(uint32_t f, uint8_t narrow) __reentrant;   // all of a channel, then RX on; f in 10 Hz
void rf_hop(uint32_t f) __reentrant;        // another frequency, same bandwidth: RX off, retune, RX on
void rf_freq(uint32_t f) __reentrant;       // the frequency registers alone
int16_t rf_dbm(void);
uint8_t rf_noise(void);                     // 0-255, lower is cleaner

#endif
