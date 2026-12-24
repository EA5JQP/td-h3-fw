#!/usr/bin/env python3
"""Checks the TD-H8 Gen 3 board (emu_h8g3.py) against stock firmware: every pin docs/TD-H8-GEN3.md calls seen.

Needs TIDRADIO's H8_4829_260130.BIN in stock/ (theirs, so not in git); without it all is skipped.
    python3 tools/test_emu_h8g3.py [name...]
"""
import os
import sys

from emu_h8g3 import H8G3, KEYS, Panel

STOCK = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'stock', 'H8_4829_260130.BIN')
A, B = 13605010, 40005020                   # where a blank EEPROM leaves the slots, as the BK4829 is told
SIDE = {'SIDE_P34': (4, 0x16), 'SIDE_P33': (3, 0x11), 'SIDE_P32': (2, 0x12)}   # straight to ground: column, stock's code
CODES = {'MENU': 0x0B, 'UP': 0x0C, 'DOWN': 0x0D, 'EXIT': 0x0E, '*': 0x0F, '0': 1, '#': 0x10, '1': 2, '2': 3, '3': 4,
         '4': 5, '5': 6, '6': 7, '7': 8, '8': 9, '9': 0x0A, 'VFO': 0x17, 'BL': 0x18, 'AB': 0x19}


class Board(H8G3):
    def ext_inputs(self, port):
        if port == 0xB0 and self.key in SIDE: return 0xFF & ~(1 << SIDE[self.key][0])
        return super().ext_inputs(port)


def boot():
    c = Board(open(STOCK, 'rb').read())
    c.run(75_000_000)
    return c


def tap(c, k):
    c.key = k; c.run(4_000_000); c.key = None; c.run(6_000_000)


def test_boot():
    c = boot()
    assert c.bk.writes[:2] == [(0, 0x8000), (0, 0)] and (0x37, 0x9D1F) in c.bk.writes, 'no BK4829 set-up'
    assert c.font.cmds and set(c.font.cmds) == {0x0B} and all(0x3B7C0 <= a < 0x3BDC0 for a in c.font.reads), 'font ROM'
    assert c.fm.txns[0][0] == 0x20, 'FM chip: %r' % c.fm.txns[:1]
    assert c.ee.mem[0x1FF0] == 0x85, 'no EEPROM defaults'
    fb = Panel().feed(c.lcd)
    assert sum(v != fb[0][0] for row in fb for v in row) > 1000, 'the screen is nearly blank'


def test_rx():
    c = boot()
    for f, on, off in ((A, 'P4.2', 'P4.1'), (B, 'P4.1', 'P4.2')):
        on_air = lambda x: x == f and c.bk.regs.get(0x30) == 0xBFF1     # heard only with the receiver on, not asleep
        c.bk.dbm, c.bk.busy = lambda x: -60 if on_air(x) else -128, on_air
        assert c.run(30_000_000, until=lambda: c.levels()['P5.3'] and c.levels()['P1.2']), 'deaf on %d' % f
        c.run(2_000_000)
        l = c.levels()
        assert (l[on], l[off], l['P3.5'], l['P3.6']) == (0, 1, 1, 1), l
        c.bk.busy = None; c.run(20_000_000)


def test_tx():
    for keys, path, other in (((), 'P3.6', 'P3.5'), (('EXIT', 'AB'), 'P3.5', 'P3.6')):   # the first key wakes the light
        c = boot()
        for k in keys: tap(c, k)
        c.key = 'PTT'
        assert c.run(15_000_000, until=lambda: not c.levels()[path] and c.levels()['PWM1 P0.2']), 'no transmit'
        c.run(1_000_000)
        l = c.levels()
        assert (l[other], l['P4.1'], l['P4.2'], l['P1.0'], c.bk.regs[0x30]) == (1, 1, 1, 1, 0xC1FE), l


def test_keys():
    c = boot(); tap(c, 'EXIT')
    for k, code in list(CODES.items()) + [(k, v[1]) for k, v in SIDE.items()]:
        c.key = k
        assert c.run(12_000_000, until=lambda: c.xram[0x47C] == code), '%s reads %02X' % (k, c.xram[0x47C])
        c.key = None
        assert c.run(12_000_000, until=lambda: not c.xram[0x47C]), k + ' does not let go'


if __name__ == '__main__':
    if not os.path.exists(STOCK):
        sys.exit(print('skipped: no ' + os.path.basename(STOCK)))
    failed = 0
    for name, fn in list(globals().items()):
        if name.startswith('test_') and (not sys.argv[1:] or any(a in name for a in sys.argv[1:])):
            try:
                fn(); print('ok', name[5:], flush=True)
            except AssertionError as e:
                failed += 1; print('FAIL', name[5:], e, flush=True)
    sys.exit(failed)
