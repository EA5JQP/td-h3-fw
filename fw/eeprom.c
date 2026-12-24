// AT24C64 on bit-banged I2C: SCL = P1.6, SDA = P5.0. Like stock, SDA is driven
// push-pull and switched to input only to read ACK/data (P5TRIS bit 0).
#include "fw.h"

#define SDA_IN()  EE_SDA_IN()
#define SDA_OUT() EE_SDA_OUT()

static void start(void)
{
    SDA_OUT(); EE_SDA = 1; EE_SCL = 1; udelay();
    EE_SDA = 0; udelay(); EE_SCL = 0;
}

static void stop(void)
{
    SDA_OUT(); EE_SDA = 0; EE_SCL = 1; udelay();
    EE_SDA = 1; udelay();
}

static uint8_t tx(uint8_t b) __reentrant                // 1 = ACK
{
    uint8_t ack;
    for (uint8_t i = 0; i < 8; i++, b <<= 1) {
        EE_SDA = b & 0x80; udelay();
        EE_SCL = 1; udelay(); EE_SCL = 0;
    }
    SDA_IN(); udelay();
    EE_SCL = 1; udelay();
    ack = !EE_SDA;
    EE_SCL = 0; SDA_OUT();
    return ack;
}

static uint8_t rx(uint8_t ack) __reentrant
{
    uint8_t b = 0;
    SDA_IN();
    for (uint8_t i = 0; i < 8; i++) {
        EE_SCL = 1; udelay();
        b = b << 1 | EE_SDA;
        EE_SCL = 0; udelay();
    }
    SDA_OUT(); EE_SDA = !ack; udelay();
    EE_SCL = 1; udelay(); EE_SCL = 0;
    return b;
}

static uint8_t addr(uint16_t a) __reentrant
{
    start();
    return tx(0xA0) && tx(a >> 8) && tx(a);
}

// Interrupts stay on through a read: no ISR touches SCL, SDA or P5TRIS, so one landing mid-transfer
// only makes that moment longer. Mostly that is a stretched clock phase, which the chip waits out.
// In a turnaround (tx()'s last bit into the ACK, its SDA_OUT() into a read's first bit) this end
// still drives SDA for a few instructions as the chip starts to, push-pull as stock: an interrupt
// there makes that overlap last its own run time too. SCL is low, so no bit is misread.
// Off, a 17-byte read (about 1 ms) held uart1_isr back while UART1 keeps a single byte: the
// computer's bytes landing meanwhile were lost.
static uint8_t read_once(uint16_t a, __xdata uint8_t *buf, uint8_t n) __reentrant
{
    uint8_t ok = addr(a);
    if (ok) {
        start();
        ok = tx(0xA1);
        while (ok && n--) *buf++ = rx(n != 0);
    }
    stop();
    return ok;
}

// A chip left mid-transfer (reset at the wrong moment) holds SDA low: clock it out with SDA
// released, then STOP. The standard I2C bus recovery.
static void unstick(void)
{
    SDA_IN();
    for (uint8_t i = 0; i < 9; i++) { EE_SCL = 0; udelay(); EE_SCL = 1; udelay(); }
    stop();
}

uint8_t ee_read(uint16_t a, __xdata uint8_t *buf, uint8_t n)
{
    for (uint8_t try = 0; try < 3; try++) {
        if (read_once(a, buf, n)) return 1;
        unstick();
        delay_ms(5);
    }
    return 0;
}


static __bit cal_open;                      // set only inside ee_cal_stock, on the TD-H8 ee_cal_own

uint8_t ee_write(uint16_t a, const __xdata uint8_t *buf, uint8_t n)
{
    if (a < EE_SCAN + 25 && a + n > EE_USED) maps_ok = 0;   // radio.c's copy of the channel bitmaps is stale
    while (n) {
        uint8_t k = 32 - (a & 31), ok, t;    // stay inside one 32-byte page
        if (k > n) k = n;
        // The factory TX-power calibration (0x1F50-0x1F7F) and stock's init magic (0x1FF0-0x1FFF)
        // are never written from any path but ee_cal_stock: a page touching either is refused.
        if (!cal_open && (a < 0x1F80 && a + k > 0x1F50 || a + k > 0x1FF0)) return 0;
        EA = 0;
        ok = addr(a);
        for (t = k; ok && t; t--) ok = tx(*buf++);
        stop();
        EA = 1;
        if (!ok) return 0;
        for (t = 20; t; t--) {              // write cycle <= 5 ms: poll for ACK
            EA = 0; start(); ok = tx(0xA0); stop(); EA = 1;
            if (ok) break;
            delay_ms(1);
        }
        a += k; n -= k;
    }
    return 1;
}

#ifndef BOARD_TD_H8                         // the TD-H3's table, with more power than a TD-H8's own: never there
// The one way into the calibration, for `tdh3 calibration reset`: the power table and marker stock writes to
// a blank memory (its 0xC7AA), run in the emulator and read back. It takes no address and no values,
// so nothing a computer sends can put anything else there. The marker goes last: cut off part-way on
// a radio without one, PTT still refuses. b: 50 bytes of scratch.
uint8_t ee_cal_stock(__xdata uint8_t *b) __reentrant
{
    static const __code uint8_t cal[50] = {
        0x2D, 0x32, 0x32, 0x32, 0x2D, 0x28, 0x28, 0x28, 0x28, 0x28, 0x28, 0x28, 0x28, 0x39, 0x7E, 0x7F,   // 0x1F50: LOW
        0x78, 0x82, 0x82, 0x82, 0x82, 0x78, 0x82, 0x82, 0x82, 0x82, 0x82, 0x82, 0x82, 0x82, 0x00, 0x00,   // 0x1F60: HIGH
        0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0x00, 0x00,   // 0x1F70
        0x85, 0x58};                                                                                      // 0x1FF0
    uint8_t ok;
    for (ok = 0; ok < 50; ok++) b[ok] = cal[ok];
    cal_open = 1;
    ok = ee_write(0x1F50, b, 48) && ee_write(0x1FF0, b + 48, 2);
    cal_open = 0;
    return ok;
}
#else
// The TD-H8's one way in, for `tdh3 calibration restore`: b is a whole table from a backup, 0x1F50's 48 bytes and
// 0x1FF0's 2. Nothing is written unless all of it would do for transmitting: the marker, and in each segment
// a LOW and a HIGH that tx_duty takes, LOW the smaller. The marker goes last, as above.
uint8_t ee_cal_own(const __xdata uint8_t *b) __reentrant
{
    uint8_t ok;
    if (b[48] != 0x85) return 0;
    for (ok = 0; ok < 14; ok++) if (b[ok] < 10 || b[ok + 16] > 199 || b[ok] >= b[ok + 16]) return 0;
    cal_open = 1;
    ok = ee_write(0x1F50, b, 48) && ee_write(0x1FF0, b + 48, 2);
    cal_open = 0;
    return ok;
}
#endif
