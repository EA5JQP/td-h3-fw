// PC LINK: TIDRADIO's clone protocol on the USB-C port (38400 8N1), so CHIRP's
// TD-H3 driver can read and write channels. Our own code; the protocol's facts come from nicsure's
// protocol.txt notes and CHIRP chirp/drivers/tdh8.py:
//   PVOJH\x5C\x14 -> 06    02 -> 8-byte ident    06 -> 06
//   R AH AL 20 -> W AH AL 20 [32] sum      W AH AL 20 [32] sum -> 06      E -> 06
//   CAL-STOCK -> 06, ours: stock's default TX calibration written (tdh3 calibration reset)
//   CAL-OWN [50] sum -> 06, ours, the TD-H8's instead: a backup's TX calibration written (tdh3 calibration restore)
// Runs as a blocking loop: the UART has a one-byte buffer, so polling it from the
// UI loop would drop bytes. Open until V/M, or 10 minutes with nothing from the computer; the
// backlight goes out after LIGHT's time, as on the home screen. With Bluetooth on, the same
// protocol is served on UART0 at 9600: stock's BT receive path expects this hello.
#include "fw.h"

static const __code uint8_t hello[7] = {0x50, 0x56, 0x4F, 0x4A, 0x48, CLONE_ID, 0x14};
static const __code uint8_t ident[8] = {'P', '3', '1', '1', '8', '3', 0xFF, 0xFF};

#ifndef BOARD_TD_H8                         // the table is the TD-H3's: more power than a TD-H8's own
static const __code uint8_t cal_s[8] = {'A', 'L', '-', 'S', 'T', 'O', 'C', 'K'};   // after its C
#else
static const __code uint8_t cal_s[6] = {'A', 'L', '-', 'O', 'W', 'N'};
#endif

static uint8_t link, bt;                    // port that last spoke; Bluetooth enabled
static __bit cfg_hit;                       // the computer wrote the settings' first block (CFG_ADDR, their magic)
static uint16_t idle;                       // tenths of a second with nothing from the computer

static int16_t get(void)                    // -1 after 100 ms of nothing
{
    uint16_t t0 = now();
    int16_t c;
    for (;;) {
        if ((c = uart_get(PORT_USB)) >= 0) { link = PORT_USB; return c; }
        if (bt && (c = uart_get(PORT_BT)) >= 0) { link = PORT_BT; return c; }
        WDT_KICK();
        if ((uint16_t)(now() - t0) > 20) return -1;
    }
}

static void put(uint8_t c) __reentrant { uart_put(link, c); }

#define blk scr_buf                       // one 32-byte block, in the screen buffer (fw.h)

static void block(uint8_t cmd) __reentrant
{
    int16_t c;
    uint8_t ah, al, i, sum = 0;
    if ((c = get()) < 0) return; ah = c;
    if ((c = get()) < 0) return; al = c;
    if (get() != 0x20 || (al & 31) || ah > 0x1F) return;
    uint16_t a = (uint16_t)ah << 8 | al;

    if (cmd == 'R') {
        if (!ee_read(a, blk, 32)) return;
        put('W'); put(ah); put(al); put(0x20);
        for (i = 0; i < 32; i++) { put(blk[i]); sum += blk[i]; }
        put(sum);
        return;
    }
    for (i = 0; i < 32; i++) {
        if ((c = get()) < 0) return;
        blk[i] = c; sum += c;
    }
    if (get() != sum) return;
    // Halves that hit the factory calibration or stock's magic are skipped
    // (ee_write refuses them); CHIRP still gets its ack.
    ee_write(a, blk, 16);
    ee_write(a + 16, blk + 16, 16);
    if (a == 0x1FC0) cfg_hit = 1;
    put(0x06);
}

#ifdef BOARD_TD_H8
static void cal_own(void)                   // after CAL-OWN's C. By cable only
{
    uint8_t i, sum = 0;
    int16_t c;
    for (i = 0; i < 6; i++) if (get() != cal_s[i]) return;
    for (i = 0; i < 50; i++) {
        if ((c = get()) < 0) return;
        blk[i] = c; sum += c;
    }
    if (get() != sum || link != PORT_USB || !ee_cal_own(blk)) return;
    cfg_hit = 1;                            // E restarts the radio with it
    put(0x06);
}
#endif

void clone_session(uint8_t bt_on) __reentrant
{
    uint8_t h = 0, i;
    int16_t c;
    bt = bt_on;
    maps_ok = 0;                            // the screen buffer holds radio.c's bitmaps too (fw.h)
    cfg_hit = 0;
    idle = 0;
    while ((c = key_scan()) != K_EXIT) {
        lights(c);                          // LIGHT's timeout; a key lights it again
        if ((c = get()) < 0) {
            if (++idle >= 6000) return;     // forgotten in PC LINK: back to listening
            continue;
        }
        idle = 0;
        if (c == hello[h]) {
            if (++h == 7) { put(0x06); h = 0; }
            continue;
        }
        h = c == hello[0];
        if (c == 0x02) for (i = 0; i < 8; i++) put(ident[i]);
        else if (c == 0x06 || c == 'E') {
            put(0x06);
            // Settings written (tdh3 reset, CHIRP): start afresh, as at power-on, so the ones in
            // memory can't be saved back over them. Only E comes after a W (0x06 is the handshake's),
            // so cfg_hit alone picks it. No key held: the loader goes straight on to the app.
            if (cfg_hit) remote_loader();
        }
        else if (c == 'R' || c == 'W') block(c);
#ifndef BOARD_TD_H8
        else if (c == 'C') {                // CAL-STOCK, exactly: the factory calibration's one way in (eeprom.c)
            for (i = 0; i < 8 && get() == cal_s[i]; i++) ;
            if (i == 8 && ee_cal_stock(blk)) { cfg_hit = 1; put(0x06); }   // E restarts the radio with it
        }
#else
        else if (c == 'C') cal_own();
#endif
    }
    while (key_scan() == K_EXIT) WDT_KICK();   // let go of V/M before the UI sees it
}
