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
# name -> frequency, narrow, squelch level, tone as stock stores it, the same typed at the test program
CHANNELS = {
    'VHF wide': (14550000, 0, 5, 'FFFF', '0t'), 'VHF narrow': (14550000, 1, 0, 'FFFF', '0t'),
    'UHF wide': (43350000, 0, 0, '8508', '88.5t'), 'UHF narrow': (43350000, 1, 9, 'FFFF', '0t'),
    'VHF D023N': (14550000, 0, 3, '2380', '23d'), 'UHF narrow D754I': (43350000, 1, 1, '54C7', '754i'),
    'VHF narrow D023N': (14550000, 1, 7, '2380', '23d'), 'UHF wide 254.1': (43350000, 0, 6, '4125', '254.1t'),
}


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
    c.run(1_500_000 + 700_000 * len(re.findall('[wnstdi]', text)))
    lines = [x for x in c.uart_out.decode().split('\r\n') if x]
    return c.rf.writes[n:], lines


def last(lines):
    m = [re.fullmatch(r'(\d{3}\.\d{5}) ([WN]) ([fhr]) (-?\d+) dBm noise (\d+) 1C=([0-9A-F]{4}) s(\d) ([O-])([T-])', x) for x in lines]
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


def test_squelch_and_tones():
    c = boot()
    heard = None
    level = -80
    c.rf.dbm, c.rf.tone = lambda f: level, lambda f: heard
    amp = lambda: c.levels()['AMP']
    got = last(say(c, 'a')[1])
    assert got[6:] == ('5', 'O', '-') and amp(), got
    for level, want in ((-128, 0), (-80, 1)):
        c.run(1_500_000)
        assert amp() == want, 'the amplifier does not follow the squelch'
    # each level's own threshold (VHF wide), from REG_49: opens at it, not 1 dB under
    for lv, dbm in ((1, -115), (5, -111), (9, -104)):
        level = -128
        say(c, '%ds' % lv)
        for level, want in ((dbm - 1, '-'), (dbm, 'O')):
            got = last(say(c, '')[1])
            assert got[6:8] == (str(lv), want), (level, got)
    level = -80
    for typed, right, wrong in (('88.5t', 885, 915), ('23d', 0x8000 | 0o23, 0xC000 | 0o23),
                                ('754i', 0xC000 | 0o754, 0x8000 | 0o754), ('100.0t', 1000, 0x8000 | 0o23)):
        say(c, typed)
        for heard, want in ((None, 0), (wrong, 0), (right, 1)):
            got = last(say(c, '')[1])
            assert got[7:] == ('O', 'T' if want else '-') and amp() == want, (typed, heard, got)
    say(c, '0t')
    assert amp()
    assert say(c, 'm')[0] == [(0x30, 0x70AE)] and say(c, 'm')[0] == [(0x30, 0x702E)]
    assert say(c, 'z')[0] == [(0x30, 0x7086)] and not c.rf.rx_on and not amp()
    assert say(c, 'z')[0] == [(0x30, 0x70A6), (0x30, 0x702E)] and c.rf.rx_on
    say(c, '0s')
    assert c.rf.regs[0x30] == 0x7026, 'level 0 leaves the squelch on'


def test_eeprom_dump():
    import random
    from h8backup import parse
    ee = bytearray(random.Random(1).randbytes(8192))
    c = Board(open(FW, 'rb').read(), ee)
    c.uart_baud = 38400
    assert c.run(8_000_000, until=lambda: b'1C=' in c.uart_out)
    del c.uart_out[:]
    c.uart_in += b'e'
    for _ in range(60):                     # not until=: searching 20 KB at every instruction takes minutes
        c.run(1_000_000)
        if b'e 1FE0' in c.uart_out[-400:]: break
    c.run(1_000_000)
    assert parse(c.uart_out.decode()) == bytes(ee) and c.ee.writes == []
    bad = c.uart_out.decode().replace('e 0100 ', 'e 0100 F', 1)
    try:
        parse(bad)
    except ValueError:
        return
    assert 0, 'a damaged line was accepted'


def test_ctcss_steps():
    """REG_5B at both ends of each range of standard tones, as stock was seen to write it for all 38."""
    c = boot()
    for n, ends in ((10, (670,)), (9, (719, 770)), (8, (797, 854)), (7, (885, 915)), (6, (948, 1000)), (5, (1035, 1072)),
                    (4, (1109, 1188)), (3, (1230, 1365)), (2, (1413, 1862)), (1, (1928, 2503))):
        for t in ends:
            w = dict(say(c, '%.1ft' % (t / 10))[0])
            assert (w[0x4A], w[0x5B]) == (t * 10, (n + 1) << 8 | n), (t, '%04X' % w[0x5B])


def stock_channel(item):
    """What stock writes to open this channel, from a VFO record in the EEPROM."""
    ee, f, narrow, level, tone, _ = item
    ee = bytearray(ee)
    bcd = bytes(int(('%08d' % f)[i:i + 2], 16) for i in (6, 4, 2, 0))
    for a in (0x1B50, 0x1B60):
        ee[a:a + 16] = bcd * 2 + bytes.fromhex(tone) * 2 + bytes([0, 0, 0x28 if narrow else 0x20, 0])
    ee[0x0CA9] = level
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
    bad = []
    for name, (f, narrow, level, _, typed) in CHANNELS.items():
        say(c, ('n' if narrow else 'w') + '%ds' % level + typed)
        ours = say(c, 'f%.5f\r' % (f / 1e5))[0]
        if ours != stock[name][1]:
            bad.append('%s:\n ours  %s\n stock %s' % (name, *(
                ' '.join('%02X=%04X' % x for x in w) for w in (ours, stock[name][1]))))
    assert not bad, '\n'.join(bad)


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
