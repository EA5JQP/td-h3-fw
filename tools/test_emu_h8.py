"""Checks the TD-H8 emulator (emu_h8.py): make -C fw test-h8, or python3 tools/test_emu_h8.py.

The bus tests move the pins from here, as a driver would, so they need no firmware. With TIDRADIO's
H8 firmware in stock/ (theirs, so not in git) the last test boots it and checks what it does.
"""
import os
import sys

from emu_h8 import H8, KEYS, Panel, dcs_word

STOCK = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'stock', 'NICMODH8_V3.2_230923.BIN')
P1, P2, P3, P4 = 0x90, 0xA0, 0xB0, 0xC0


def board(ee=None):
    c = H8(eeprom=ee)
    for tris, v in ((0x9A, 0xFC), (0xA1, 0xFD), (0xA2, 0x7E), (0xA3, 0xE0), (0xA4, 0xFE), (0xA5, 0x3A)):
        c.wr(tris, v)
    c.wr(P2, 0x10)
    return c


def bit(c, port, n, v):
    c.wbit(port + n, v)


def rf_out(c, b):
    for i in range(7, -1, -1):
        bit(c, P2, 6, 0); bit(c, P2, 5, b >> i & 1); bit(c, P2, 6, 1)
    bit(c, P2, 6, 0)


def rf_write(c, reg, v):
    bit(c, P2, 4, 0)
    for b in (reg, v >> 8, v & 0xFF): rf_out(c, b)
    bit(c, P2, 4, 1)


def rf_read(c, reg):
    bit(c, P2, 4, 0)
    rf_out(c, reg | 0x80)
    c.wr(0xA2, 0x5E)                        # SDA is the chip's now
    v = 0
    for _ in range(16):
        bit(c, P2, 6, 1); v = v << 1 | c.rbit(P2 + 5); bit(c, P2, 6, 0)
    c.wr(0xA2, 0x7E)
    bit(c, P2, 4, 1)
    return v


def tune(c, hz, r30=0x703E):
    v = hz * 2 // 125
    rf_write(c, 0x29, v >> 16); rf_write(c, 0x2A, v & 0xFFFF); rf_write(c, 0x30, r30)


def test_rf_bus():
    c = board()
    assert rf_read(c, 0) == 0x1846
    for v in (0x0000, 0xFFFF, 0xA55A, 0x8001):
        rf_write(c, 0x44, v)
        assert rf_read(c, 0x44) == v
    rf_write(c, 0x0A, 0x7BA0); rf_write(c, 0x7F, 1); rf_write(c, 0x0A, 0x0324); rf_write(c, 0x7F, 0)
    assert rf_read(c, 0x0A) == 0x7BA0 and c.rf.regs[0x10A] == 0x0324, 'the AGC page overwrote REG_0A'
    for hz in (145_500_000, 433_500_000, 446_006_250):
        tune(c, hz)
        assert c.rf.freq() == hz // 10, (hz, c.rf.freq())


def test_rx_tx():
    c = board()
    for v, rx, tx in ((0x0000, 0, 0), (0x4004, 0, 0), (0x703E, 1, 0), (0x403E, 1, 0), (0x7846, 0, 1)):
        rf_write(c, 0x30, v)
        assert (c.rf.rx_on, c.rf.tx_on) == (bool(rx), bool(tx)), hex(v)


def test_squelch():
    c = board()
    level = -128
    c.rf.dbm = lambda f: level if f == 14550000 else -128
    rf_write(c, 0x49, (137 - 110) << 7 | 137 - 113)      # opens at -110 dBm, closes under -113
    tune(c, 145_500_000)
    seen = []
    for level in (-128, -112, -110, -112, -113, -114, -112, -80):
        seen.append(rf_read(c, 0x1C) & 1)
    assert seen == [0, 0, 1, 1, 1, 0, 0, 1], seen
    assert rf_read(c, 0x1B) >> 8 == 57 and rf_read(c, 0x1B) & 0xFF < 20      # -80 dBm, little noise
    tune(c, 145_512_500)
    assert not rf_read(c, 0x1C) & 1 and rf_read(c, 0x1B) >> 8 == 9, 'heard on the next channel'
    tune(c, 145_500_000, 0x7846)
    assert not rf_read(c, 0x1C) & 1, 'receives while transmitting'


def test_tones():
    c = board()
    heard = None
    c.rf.dbm, c.rf.tone = lambda f: -80, lambda f: heard
    tune(c, 145_500_000)
    rf_write(c, 0x1F, 0x5AA9)
    rf_write(c, 0x3A, 0x40C3)
    decode = lambda: c.rbit(P2 + 7)
    rf_write(c, 0x4E, 0x2702); rf_write(c, 0x4A, 8850)    # CTCSS 88.5
    for heard, want in ((None, 0), (885, 1), (854, 0), (915, 0), (0x8013, 0)):
        assert decode() == want and rf_read(c, 0x1C) >> 9 & 1 == want, heard
    assert dcs_word(0o23) == 0x763813
    rf_write(c, 0x4E, 0x2402); rf_write(c, 0x4B, 0x76); rf_write(c, 0x4C, 0x3813)    # D023N
    for heard, want in ((None, 0), (0x8000 | 0o23, 1), (0xC000 | 0o23, 0), (0x8000 | 0o25, 0), (885, 0)):
        assert decode() == want, heard
    rf_write(c, 0x3A, 0x40C0)
    heard = 0x8000 | 0o23
    assert not decode(), 'matched with the detector off'


def test_keys():
    c = board()
    def scan():                             # the (row, column) contacts seen, one row low at a time
        out = set()
        for r in range(4):
            c.wr(P1, 0xFA & ~(0x80 >> r))
            v = c.rd(P3)
            out |= {(r, k) for k in range(5) if not v >> (4 - k) & 1}
        c.wr(P1, 0xFA)
        assert c.rd(P3) & 0x1F == 0x1F, 'a column is low with no row driven'
        return out
    assert scan() == set()
    seen = {}
    for k, want in KEYS.items():
        c.key = k
        got = scan()
        assert got == set(want), (k, got)
        assert (c.rd(P1) & 2 == 0) == (k == 'PTT'), k
        seen[k] = frozenset(got)
    assert len(set(seen.values())) == len(KEYS), 'two keys look the same'
    c.key = ('PTT', '5')
    assert scan() == {(1, 2)} and not c.rd(P1) & 2


def test_eeprom():
    ee = bytearray(b'\xff' * 8192)
    ee[0x1FF0] = 0x85
    c = board(ee)
    scl, sda = lambda v: bit(c, P4, 4, v), lambda v: bit(c, P4, 5, v)
    def start(): sda(1); scl(1); sda(0); scl(0)
    def stop(): sda(0); scl(1); sda(1)
    def send(b):
        for i in range(7, -1, -1): sda(b >> i & 1); scl(1); scl(0)
        c.wr(0xA4, 0xDE); scl(1); ack = not c.rbit(P4 + 5); scl(0); c.wr(0xA4, 0xFE)
        assert ack, 'no ACK'
    def recv(last):
        c.wr(0xA4, 0xDE)
        v = 0
        for _ in range(8): scl(1); v = v << 1 | c.rbit(P4 + 5); scl(0)
        c.wr(0xA4, 0xFE); sda(last); scl(1); scl(0)
        return v
    def read(a, n):
        start(); send(0xA0); send(a >> 8); send(a & 255); start(); send(0xA1)
        v = bytes(recv(i == n - 1) for i in range(n))
        stop()
        return v
    assert read(0x1FF0, 2) == b'\x85\xff' and c.ee.writes == []
    start(); send(0xA0); send(0x01); send(0x40)
    for b in b'TD-H8': send(b)
    stop()
    assert read(0x0140, 5) == b'TD-H8' and c.ee.writes == list(range(0x140, 0x145))


def test_stock():
    """TIDRADIO's firmware boots: its own idea of the pins, the RF set-up and the EEPROM map."""
    if not os.path.exists(STOCK):
        return 'skipped: no ' + os.path.basename(STOCK)
    c = H8(open(STOCK, 'rb').read())        # a blank EEPROM: it writes its factory defaults
    c.run(60_000_000)
    w = c.rf.writes
    assert (0x30, 0x4004) in w and (0x1F, 0x5AA9) in w and c.wdt_kicks > 100
    assert (0x10A, 0x0324) in w or (0x10A, 0x0344) in w, 'no AGC table on page 1'
    assert 13_600_000 <= c.rf.freq() <= 52_000_000, c.rf.freq()
    assert c.ee.mem[0x1FF0] == 0x85, 'no "initialized" magic'
    assert all(b != 0xFF for b in c.ee.mem[0x1F50:0x1F6F]), 'no power calibration defaults'
    fb = Panel().feed(c.lcd)
    lit = sum(v != fb[0][0] for row in fb for v in row)
    assert lit > 1000, 'the screen is nearly blank: %d pixels' % lit
    # A signal opens its amplifier and lights the RX LED; PTT keys the VHF path (it boots on 136.050)
    f = c.rf.freq()
    c.rf.dbm = lambda x: -70 if x == f else -128
    assert c.run(10_000_000, until=lambda: c.sfr[0xD8] >> 3 & 1 and c.sfr[0x90] >> 2 & 1), 'deaf to a signal'
    c.run(2_000_000)
    bar = [v for v in Panel().feed(c.lcd)[20] if v]      # the S-meter: green first, red at the strong end
    assert bar[0] >> 5 & 63 > 40 and bar[0] >> 11 < 8 and bar[-1] >> 11 > 20 and bar[-1] & 31 < 8, \
        'S-meter colours %04X to %04X' % (bar[0], bar[-1])
    c.rf.dbm = None
    c.key = 'PTT'
    assert c.run(15_000_000, until=lambda: c.rf.tx_on and not c.levels()['VTX_P']), 'PTT does not transmit'
    c.key = None
    assert c.run(15_000_000, until=lambda: c.rf.rx_on and c.levels()['VTX_P']), 'still transmitting after PTT'


if __name__ == '__main__':
    failed = 0
    for name, fn in list(globals().items()):
        if name.startswith('test_') and (not sys.argv[1:] or any(a in name for a in sys.argv[1:])):
            try:
                note = fn()
                print('ok', name[5:], '(%s)' % note if note else '')
            except AssertionError as e:
                failed += 1
                print('FAIL', name[5:], e)
    sys.exit(failed)
