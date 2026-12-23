// rf_at1846s.c: the TD-H8's RF chip. The shared code calls it as fw.h's bk_*, through bk_at1846s.c.
// Chip registers only: RF path switches and the amplifier are the board's.
#ifndef RF_H
#define RF_H

#include <stdint.h>

void rf_write(uint8_t reg, uint16_t v) __reentrant;
uint16_t rf_read(uint8_t reg) __reentrant;
void rf_init(void);                         // blocks about 0.5 s; leaves the receiver off
// All of a channel, then RX on. f in 10 Hz; level 0-9, 0 = always open; tone as fw.h has it: 0 none, CTCSS
// in 0.1 Hz, DCS = 0x8000 | [0x4000 inverted] | 9-bit code.
void rf_tune(uint32_t f, uint8_t narrow, uint8_t level, uint16_t tone) __reentrant;
void rf_hop(uint32_t f) __reentrant;        // another frequency, same bandwidth: RX off, retune, RX on
void rf_freq(uint32_t f) __reentrant;       // the frequency registers alone
void rf_mute(uint8_t on) __reentrant;       // kept through a tune or a hop
void rf_sleep(void);                        // the receiver off; the channel is kept
void rf_wake(void);
void rf_tone(uint16_t t) __reentrant;       // the tone to match alone, as rf_tune sets it
uint8_t rf_sql_open(void);                  // a signal over the squelch, whatever its tone
uint8_t rf_sql_near(void);                  // the level alone is at the squelch's opening point
void rf_tail(uint8_t alone) __reentrant;    // look for a 55 Hz tail too, until the next rf_tone or rf_tune
uint8_t rf_tail_heard(void);
uint8_t rf_tone_heard(void);                // the tuned tone is there (no tone tuned: no meaning)
// Transmit on f with tone (as rf_tune's), the width rf_tune last set. Returns once the carrier is steady and the
// voice let through; the board's TX path and PA bias come after it. rf_tx_end: the tail that closes other radios'
// squelch (0.25 s, still transmitting; 0 none, 1 55 Hz, 2 the CTCSS tone reversed); rf_tune then ends it. Neither exists in a NO_TX build.
void rf_tx(uint32_t f, uint16_t tone) __reentrant;
void rf_tx_end(uint8_t tail) __reentrant;
// Transmitting: one or two tones (Hz x 10) in the microphone's place, both 0 for silence; and the microphone back.
void rf_tones(uint16_t a, uint16_t b) __reentrant;
void rf_voice(void);
extern uint8_t rf_mic;                      // the microphone's gain, 0-31: set before rf_tx
extern uint16_t rf_vox;                     // VOX levels for REG_64, 0 = off (rf_init's): set before rf_tune
uint8_t rf_voice_on(void);                  // VOX hears a voice
uint16_t rf_mic_level(void);
uint8_t rf_dtmf(void);                      // bit 4 while a digit is heard, bits 3:0 which
uint32_t bk_golay(uint16_t code) __reentrant;
int16_t rf_dbm(void);
uint8_t rf_noise(void);                     // 0-255, lower is cleaner

#endif
