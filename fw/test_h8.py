"""Runs the TD-H8 receive test program (h8_rxtest.c) in the emulator: make -C fw test-h8rx.

It never transmits, tunes as asked over the UART and reports the level. With stock H8 firmware in
stock/, the register writes for a channel are compared with the ones stock makes for the same channel.
"""
import multiprocessing
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'tools'))
from emu_h8 import H8  # noqa: E402
from test_emu_h8 import STOCK  # noqa: E402

FW = os.path.join(HERE, 'build', 'td-h8-rxtest.bin')
CHANNELS = {'VHF wide': (14550000, 0), 'VHF narrow': (14550000, 1), 'UHF wide': (43350000, 0), 'UHF narrow': (43350000, 1)}


class Board(H8):
    """Watches every pin write: no TX path, PA bias, or TX bit, ever."""
    def pins(self, a):
        super().pins(a)
        if a in (0xB0, 0xA3) and self.icount > 200:
            assert self.sfr[0xB0] & 0x60 == 0x60, 'a TX path is on at PC %04X' % self.pc
        if a in (0xA0,):
            assert not self.rf.regs.get(0x30, 0) & 0x40, 'REG_30 has TX on at PC %04X' % self.pc


def boot():
    c = Board(open(FW, 'rb').read())
    c.uart_baud = 38400
    assert c.run(8_000_000, until=lambda: b'1C=' in c.uart_out and c.uart_out.endswith(b'\r\n')), bytes(c.uart_out)
    return c


def say(c, text):
    del c.uart_out[:]
    n = len(c.rf.writes)
    c.uart_in += text.encode()
    c.run(1_500_000)
    lines = [x for x in c.uart_out.decode().split('\r\n') if x]
    return c.rf.writes[n:], lines


def last(lines):
    m = [re.fullmatch(r'(\d{3}\.\d{5}) ([WN]) ([fhr]) (-?\d+) dBm noise (\d+) 1C=([0-9A-F]{4})', x) for x in lines]
    m = [x for x in m if x]
    assert m, lines
    return m[-1].groups()


def test_boot():
    c = boot()
    out = c.uart_out.decode()
    assert 'chip 1846' in out, out
    assert c.rf.freq() == 14550000 and c.rf.rx_on and c.wdt_kicks > 100
    p = c.levels()
    assert (p['VRX_P'], p['URX_P'], p['UTX_P'], p['VTX_P']) == (0, 1, 1, 1) and not p['AMP'] and not p['APC'], p
    assert not c.sfr[0x80] & 4 and c.sfr[0x9A] & 4, 'P0.2 (APC) is not held low'
    assert c.ee.writes == [] and c.sp_max < 0xC0, hex(c.sp_max)


def test_tuning_and_level():
    c = boot()
    c.rf.dbm = lambda f: {14550000: -80, 43350000: -60, 44600625: -100}.get(f, -128)
    assert last(say(c, '')[1])[3] == '-080'
    for text, f, dbm, vhf in (('433.5\r', '433.50000', '-060', 0), ('446.00625\r', '446.00625', '-100', 0),
                              ('145.5125\r', '145.51250', '-128', 1), ('145.5\r', '145.50000', '-080', 1)):
        for how in 'fhr':
            got = last(say(c, how + text)[1])
            assert got[0] == f and got[2] == how and got[3] == dbm, (text, how, got)
            assert c.rf.freq() == int(f.replace('.', ''))
            p = c.levels()
            assert (p['VRX_P'], p['URX_P']) == ((0, 1) if vhf else (1, 0)), p
            assert p['RXLED'] == (dbm != '-128'), (text, 'RX LED')
    w, lines = say(c, '300\r')
    assert w == [] and any('136-174' in x for x in lines), 'tuned outside the bands'
    say(c, 'a')
    assert c.levels()['AMP']
    say(c, 'a')
    assert not c.levels()['AMP']


def test_methods():
    c = boot()
    assert [r for r, _ in say(c, 'r145.6\r')[0]] == [0x29, 0x2A]
    assert say(c, 'h145.6\r')[0] == [(0x30, 0x700E), (0x29, 0x23), (0x2A, 0x8C00), (0x30, 0x7006), (0x30, 0x702E)]
    say(c, 'n')
    assert say(c, 'h145.6\r')[0][-1] == (0x30, 0x402E), 'narrow lost in a hop'


def stock_boot(ee=None):
    """Stock up to its first channel: 7A=A018 follows the last write of opening one."""
    c = H8(open(STOCK, 'rb').read(), ee)
    assert c.run(70_000_000, until=lambda: c.sfr[0xA0] & 0x10 and c.rf.writes[-1:] == [(0x7A, 0xA018)]), \
        'stock did not open a channel'
    return c


def stock_channel(item):
    """What stock writes to open this channel, from a VFO record in the EEPROM."""
    ee, f, narrow = item
    ee = bytearray(ee)
    bcd = bytes(int(('%08d' % f)[i:i + 2], 16) for i in (6, 4, 2, 0))
    for a in (0x1B50, 0x1B60):
        ee[a:a + 16] = bcd * 2 + b'\xff' * 4 + bytes([0, 0, 0x28 if narrow else 0x20, 0])
    w = stock_boot(ee).rf.writes
    i = max(n for n, x in enumerate(w) if x[0] == 0x15)
    return w, w[i - 2:-1]


def test_same_as_stock():
    if not os.path.exists(STOCK):
        return 'skipped: no ' + os.path.basename(STOCK)
    ee = bytes(stock_boot().ee.mem)         # a blank EEPROM: its factory reset writes the settings
    with multiprocessing.Pool(4) as pool:
        stock = dict(zip(CHANNELS, pool.map(stock_channel, [(ee, *v) for v in CHANNELS.values()])))
    c = boot()
    full = stock['VHF wide'][0]
    n = full.index((0x30, 0x0000))
    init = c.rf.writes[:c.rf.writes.index((0x1F, 0x5AA9)) + 1]
    assert init == full[n:n + len(init)], 'the chip set-up differs from stock'
    for name, (f, narrow) in CHANNELS.items():
        say(c, 'n' if narrow else 'w')
        ours = say(c, 'f%.5f\r' % (f / 1e5))[0]
        assert ours == stock[name][1], '%s:\n ours  %s\n stock %s' % (name, *(
            ' '.join('%02X=%04X' % x for x in w) for w in (ours, stock[name][1])))


if __name__ == '__main__':
    failed = 0
    for name, fn in list(globals().items()):
        if name.startswith('test_') and (not sys.argv[1:] or any(a in name for a in sys.argv[1:])):
            try:
                note = fn()
                print('ok', name[5:], '(%s)' % note if note else '', flush=True)
            except AssertionError as e:
                failed += 1
                print('FAIL', name[5:], e, flush=True)
    sys.exit(failed)
