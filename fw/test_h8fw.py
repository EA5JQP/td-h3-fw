"""Runs the TD-H8 firmware (receive only) in tools/emu_h8.py: make -C fw test-h8fw.

    python3 test_h8fw.py scan menu         # only the tests whose names contain these words
"""
import multiprocessing
import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'tools'))
from emu_h8 import H8, png  # noqa: E402
from test_fw import bcd, press, longpress, symbol  # noqa: E402

FW = os.path.join(HERE, 'build', 'td-h8-rx.bin')
CHANS = {1: (14550000, None, 'CALL2M'), 2: (43350000, 885, 'UHF88'), 12: (44610000, 0o23, 'DCS23')}


class Board(H8):
    """No TX path, PA bias or TX bit, ever; and no EEPROM write outside our own blocks and what a test allows."""
    def pins(self, a):
        super().pins(a)
        if a in (0xB0, 0xA3):
            assert self.icount < 200 or self.sfr[0xB0] & 0x60 == 0x60, 'a TX path is on at PC %04X' % self.pc
        if a == 0xA0:
            assert not self.rf.regs.get(0x30, 0) & 0x40, 'REG_30 has TX on at PC %04X' % self.pc


def eeprom(vfo=True):
    """Channels where stock H8 has them: names 16 bytes apart, the bitmaps at 1A00 and 1A20."""
    ee = bytearray(b'\xff' * 8192)
    ee[0x1FF0] = 0x85
    ee[0x1F50:0x1F80] = bytes([40] * 16 + [120] * 16 + [0x55] * 16)
    ee[0x1A00:0x1A40] = bytes(64)
    for n, (f, tone, name) in CHANS.items():
        t = b'\xff\xff' if tone is None else bytes([0x23, 0x80]) if tone == 0o23 else bcd(tone, 2)
        ee[0x10 * n:0x10 * n + 16] = bcd(f, 4) * 2 + t * 2 + bytes([0, 0, 0x20, 0])
        ee[0x0D40 + 16 * (n - 1):0x0D48 + 16 * (n - 1)] = name.encode().ljust(8, b'\0')
        for base in (0x1A00, 0x1A20):
            ee[base + (n - 1) // 8] |= 1 << (n - 1) % 8
    if vfo:                                 # saved settings, as test_fw.py's: both slots in VFO, 145.500 and 446.000
        ee[0x1FC0:0x1FF0] = (bytes([0xAD, 3, 0x56, 0x41, 0x14, 0x10, 0x14, 3]) + bytes(9) + bytes([3]) + bytes(5)
                             + struct.pack('<HHH', 0, 0, 1019) + struct.pack('<IBB', 14550000, 0, 1)
                             + struct.pack('<IBB', 44600000, 0, 1) + bytes(7))
    return ee


def boot(ee=None, key=None):
    c = Board(open(FW, 'rb').read(), ee or eeprom())
    c.uart_baud = 38400
    c.key = key
    c.key_held_at = symbol(FW, '_key_held')
    scan = symbol(FW, '_key_scan')
    assert c.run(30_000_000, until=lambda: c.pc == scan), 'boot never reached the main loop (pc %04X)' % c.pc
    c.run(4_000_000)
    return c


def awake(c):                               # the receiver on now, or once the battery saver's nap ends
    return c.run(10_000_000, until=lambda: c.rf.rx_on)


def shot(c, name):
    if os.environ.get('SHOTS'):
        with open(os.path.join(os.environ['SHOTS'], name + '.png'), 'wb') as f:
            f.write(png(c.lcd))


def pixels(c):
    """{(column, row): colour} as the panel holds it, from every byte sent to it."""
    mem, m, arg, x, y, hi = {}, 0, [], 0, 0, None
    for dc, v in c.lcd:
        if not dc:
            m, arg, hi = v, [], None
            if v == 0x2C: x, y = x0, y0
        elif m in (0x2A, 0x2B):
            arg.append(v)
            if len(arg) == 4 and m == 0x2A: x0, x1 = arg[1], arg[3]
            elif len(arg) == 4: y0, y1 = arg[1], arg[3]
        elif m == 0x2C:
            if hi is None: hi = v
            else:
                assert x < 160 and y < 128, 'drawn off the panel at %d, %d' % (x, y)
                mem[x, y] = hi << 8 | v
                hi, x = None, x + 1
                if x > x1: x, y = x0, y + 1
    return mem


def test_boot():
    c = boot()
    shot(c, 'home')
    assert c.rf.freq() == 14550000 and awake(c), c.rf.freq()
    p = c.levels()
    assert (p['VRX_P'], p['URX_P'], p['UTX_P'], p['VTX_P']) == (0, 1, 1, 1) and not p['AMP'] and not p['LAMP'], p
    assert c.sfr[0xC0] & 8, 'the backlight is off'
    assert not c.sfr[0x80] & 4 and c.sfr[0x9A] & 4, 'P0.2 (APC) is not held low'
    assert c.ee.writes == [], 'wrote to the EEPROM at boot'
    c.run(20_000_000)
    assert c.sp_max < 0xE0, 'stack to %02X' % c.sp_max


def test_first_boot():                      # no settings of ours yet: stock's channels are found and shown
    c = boot(eeprom(vfo=False))
    shot(c, 'first')
    assert c.rf.freq() == 14550000 and awake(c)
    press(c, 'UP')
    assert c.rf.freq() == 43350000 and c.rf.regs[0x4A] == 8850, (c.rf.freq(), c.rf.regs[0x4A])
    c = boot(bytearray(b'\xff' * 8192))     # nor any channels: a VFO (dual watch looks at B now and then)
    assert c.run(10_000_000, until=lambda: c.rf.freq() == 14550000 and c.rf.rx_on), c.rf.freq()


def test_keys_tune():
    c = boot()
    for k in '433500':
        press(c, k)
    assert c.rf.freq() == 43350000, c.rf.freq()
    p = c.levels()
    assert (p['VRX_P'], p['URX_P']) == (1, 0), p
    press(c, 'UP')
    up = c.rf.freq()
    assert 0 < up - 43350000 <= 2500, up
    press(c, 'DOWN')
    assert c.rf.freq() == 43350000
    press(c, 'AB')
    assert c.rf.freq() == 44600000, c.rf.freq()
    shot(c, 'b_side')


def test_channels():
    c = boot()
    press(c, 'VFO')
    shot(c, 'channel')
    assert c.rf.freq() == 14550000
    press(c, 'UP')
    assert c.rf.freq() == 43350000 and c.rf.regs[0x4A] == 8850, (c.rf.freq(), c.rf.regs[0x4A])
    press(c, 'UP')
    shot(c, 'channel12')
    assert c.rf.freq() == 44610000 and (c.rf.regs[0x4B], c.rf.regs[0x4C]) == (0x76, 0x3813), 'channel 12 (D023N) not next'
    name = symbol(FW, '_ch') + 17
    assert bytes(c.xram[name:name + 5]) == b'DCS23', bytes(c.xram[name:name + 9])
    press(c, 'UP')
    assert c.rf.freq() == 14550000, 'did not wrap to channel 1'


def test_save_channel():
    c = boot()
    before = bytes(c.ee.mem)
    for k in '145600':
        press(c, k)
    longpress(c, 'MENU')                    # suggests the first free one: 3
    press(c, 'MENU')
    c.run(8_000_000)
    m = c.ee.mem
    assert bytes(m[0x30:0x34]) == bcd(14560000, 4), bytes(m[0x30:0x40]).hex()
    assert bytes(m[0x0D60:0x0D67]) == b'145.600' and m[0x1A00] == before[0x1A00] | 4 and m[0x1A20] & 4
    ok = set(range(0x30, 0x40)) | set(range(0x0D60, 0x0D68)) | {0x1A00, 0x1A20} | set(range(0x1FC0, 0x1FF0))
    wrong = [a for a in range(8192) if m[a] != before[a] and a not in ok]
    assert not wrong, 'wrote elsewhere: ' + ' '.join('%04X' % a for a in wrong)


def test_squelch_and_tone():
    c = boot()
    level, heard = -128, None
    c.rf.dbm, c.rf.tone = lambda f: level if f in (14550000, 43350000) else -128, lambda f: heard
    muted = 0
    for _ in range(300):                    # the mute bit is clear for a moment in a retune: the receiver is off then
        c.run(10_000)
        assert not c.levels()['AMP'], 'the amplifier is on while the squelch is closed'
        muted += c.rf.regs[0x30] >> 7 & 1
    assert muted > 200, 'muted only %d looks of 300' % muted
    level = -80
    c.run(3_000_000)
    shot(c, 'open')
    assert c.levels()['AMP'] and not c.rf.regs[0x30] & 0x80 and c.levels()['RXLED'], 'a signal did not open it'
    level = -128
    c.run(3_000_000)
    assert not c.levels()['AMP'], 'did not close'
    press(c, 'VFO'); press(c, 'UP')         # channel 2: 88.5 Hz
    level = -80
    for heard, want in ((None, 0), (1000, 0), (885, 1)):
        c.run(4_000_000)
        assert c.levels()['AMP'] == want, (heard, want)


def test_scan():
    c = boot()
    c.rf.dbm = lambda f: -80 if f == 44610000 else -128
    c.rf.tone = lambda f: 0x8000 | 0o23
    press(c, 'VFO')
    press(c, '*')
    assert c.run(60_000_000, until=lambda: c.levels()['AMP']), 'the scan never stopped'
    c.run(5_000_000)
    assert c.rf.freq() == 44610000, c.rf.freq()


def test_dual_watch():
    c = boot()                              # A 145.500, B 446.000, dual watch on
    c.rf.dbm = lambda f: -80 if f == 44600000 else -128
    assert c.run(30_000_000, until=lambda: c.levels()['AMP']) and c.rf.freq() == 44600000, 'B not heard from A'


def test_menu():
    c = boot()
    at = next(int(x.split()[0], 16) for x in open(FW[:-4] + '/fw.map') if x.split()[1:2] == ['_menu'])   # internal RAM
    menu = lambda: c.iram[at]
    press(c, 'MENU')
    shot(c, 'menu')
    first, seen = menu(), []
    for _ in range(60):
        press(c, 'DOWN', after=900_000)
        if menu() == first: break
        seen.append(menu())
    seen.append(first)
    hidden = {1, 2, 3, 5, 14, 15, 16, 17, 18, 19, 28, 29, 30, 36, 37, 38, 44}   # main.c hidden_items, by the enum
    assert set(seen) == set(range(54)) - hidden, sorted(set(range(54)) - hidden ^ set(seen))
    shot(c, 'menu_end')
    press(c, '2'); press(c, '9')            # FREQ FIND's number: refused
    assert menu() not in hidden
    press(c, 'EXIT')
    assert menu() == 0xFF
    for k in ('7', '8', '#'):
        longpress(c, k)
    assert menu() == 0xFF and awake(c), 'a hidden tool opened from its key'


def test_margins():                         # the screens fill the panel but for 10 blank columns at each side
    c = boot()
    cols = lambda: {x for (x, y), p in pixels(c).items() if p}
    assert min(cols()) >= 10 and 147 <= max(cols()) <= 149, (min(cols()), max(cols()))
    press(c, 'MENU')
    c.run(3_000_000)                        # the scroll bar comes last
    assert 10 <= min(cols()) <= 11 and max(cols()) == 149, (min(cols()), max(cols()))
    assert {x for x, y in pixels(c)} == set(range(160)), 'a margin was never painted'


def test_no_air_band():                     # nothing under 137 MHz is tuned: typed, stepped to, a channel, saved, scoped
    ee = eeprom()
    ee[0x20:0x28] = bcd(12150000, 4) * 2    # channel 2 on 121.500
    c = boot(ee)
    low = []
    f0 = c.rf.freq
    c.rf.dbm = lambda f: low.append(f) if f < 13700000 else -120
    def typed(s):
        for k in s: press(c, k)
        return c.rf.freq()
    assert typed('121500') == 14550000, c.rf.freq()
    assert typed('136990') == 14550000, c.rf.freq()
    assert typed('137000') == 13700000, c.rf.freq()
    press(c, 'DOWN')
    assert c.rf.freq() > 13700000, c.rf.freq()
    assert typed('137000') == 13700000
    longpress(c, '3')                       # the scope: its window starts at 137
    c.run(25_000_000)
    press(c, '2'); c.run(15_000_000)
    press(c, 'EXIT'); c.run(3_000_000)
    assert c.rf.freq() == 13700000, c.rf.freq()
    press(c, 'VFO'); assert c.rf.freq() == 14550000, c.rf.freq()   # channel 1
    press(c, 'UP'); assert c.rf.freq() == 44610000, c.rf.freq()    # over 2, to 12
    press(c, '2'); press(c, 'MENU')
    assert c.rf.freq() == 44610000, c.rf.freq()
    assert not low, sorted(set(low))[:5]
    ee = eeprom()
    ee[0x1FC0 + 29:0x1FC0 + 33] = struct.pack('<I', 12150000)      # saved by an older image
    assert boot(ee).rf.freq() >= 13700000


def test_lock_and_bluetooth():
    c = boot()
    bt = lambda: c.levels()['BT_ON']
    assert not bt()
    press(c, 'BL'); assert bt()
    shot(c, 'bt')
    c.run(12_000_000)
    assert c.ee.writes and all(0x1FC0 <= w < 0x1FF0 for w in c.ee.writes)
    assert boot(bytearray(c.ee.mem)).levels()['BT_ON'], 'Bluetooth was not remembered'
    press(c, 'BL'); assert not bt()
    press(c, '#'); shot(c, 'hash')          # short: only says how
    assert c.rf.freq() == 14550000
    press(c, 'UP'); f = c.rf.freq(); assert f > 14550000
    longpress(c, '*'); press(c, 'UP')       # * doesn't lock
    assert c.rf.freq() != f, 'long * locked'
    f = c.rf.freq()
    longpress(c, '#'); shot(c, 'locked')
    for k in ('UP', 'AB', 'BL'): press(c, k)
    assert c.rf.freq() == f and not bt(), 'not locked'
    longpress(c, '*'); press(c, 'UP'); assert c.rf.freq() == f, 'long * unlocked'
    longpress(c, '#'); press(c, 'UP'); assert c.rf.freq() > f, 'still locked'


def test_remote_keys():                     # tdh3's numbers are the TD-H3's: 12 UP, 17-18 PTT and PTT-B (refused), 19 the flashlight
    ee = eeprom()
    ee[0x1FC4] |= 0x40                      # REMOTE on
    c = boot(ee)
    def send(n):
        c.uart_in += bytes([0x80 | n]); c.run(600_000)
        c.uart_in += b'\x80'; c.run(2_500_000)
    c.uart_baud = 1_000_000
    send(12); assert c.rf.freq() > 14550000, c.rf.freq()
    f = c.rf.freq()
    for n in (17, 18): send(n)
    assert c.rf.freq() == f and not c.levels()['BT_ON'], 'PTT was taken for A/B or BL'
    send(19); assert c.levels()['LAMP'], 'the flashlight did not light'


def test_squelch_setting():
    c = boot()
    press(c, 'MENU'); press(c, '0'); press(c, '1'); press(c, 'MENU')
    a = c.rf.regs[0x49]
    press(c, 'UP'); press(c, 'EXIT'); press(c, 'EXIT')
    assert c.rf.regs[0x49] > a, 'SQUELCH up did not raise the threshold'
    c.run(12_000_000)
    assert c.ee.writes and all(0x1FC0 <= w < 0x1FF0 for w in c.ee.writes), [hex(w) for w in c.ee.writes[:8]]


def test_ptt_and_lamp():
    c = boot()
    press(c, 'PTT')                         # Board asserts nothing transmits
    press(c, 'SIDE1')
    assert awake(c)
    shot(c, 'ptt')
    press(c, 'FLASH', after=3_000_000)
    assert c.levels()['LAMP'], 'the flashlight did not light'
    press(c, 'FLASH', after=3_000_000)
    assert not c.levels()['LAMP']
    c = boot(key='PTT')                     # held from power-on: nothing till it is let go
    assert awake(c)
    c.uart_in += bytes(200)                 # a busy receive line is not PTT
    c.run(2_000_000)


def test_scope():
    c = boot()
    c.rf.dbm = lambda f: -70 if abs(f - 14552500) < 600 else -120
    longpress(c, '3')
    c.run(40_000_000)
    shot(c, 'scope')
    press(c, 'EXIT')
    c.run(3_000_000)
    assert c.rf.freq() == 14550000 and awake(c), c.rf.freq()


def test_pc_link():
    ee = eeprom()
    for sixth, want in ((0x1C, b'\x06'), (0x5C, b'')):   # the TD-H3's hello gets no answer
        c = boot(bytearray(ee))
        press(c, 'MENU'); press(c, '4'); press(c, '8')   # PC LINK
        press(c, 'MENU')
        c.run(3_000_000)
        del c.uart_out[:]
        c.uart_in += b'PVOJH' + bytes([sixth, 0x14])
        c.run(3_000_000)
        assert bytes(c.uart_out) == want, (hex(sixth), bytes(c.uart_out))
    # and a block read, as CHIRP does
    c = boot(bytearray(ee))
    press(c, 'MENU'); press(c, '4'); press(c, '8'); press(c, 'MENU')
    c.run(3_000_000); del c.uart_out[:]
    c.uart_in += b'PVOJH\x1c\x14'; c.run(2_000_000)
    c.uart_in += b'\x02'; c.run(2_000_000)
    c.uart_in += b'\x06'; c.run(1_000_000); del c.uart_out[:]
    c.uart_in += b'R\x0d\x40\x20'; c.run(4_000_000)
    r = bytes(c.uart_out)
    assert r[:4] == b'W\x0d\x40\x20' and r[4:36] == bytes(ee[0x0D40:0x0D60]) and r[36] == sum(r[4:36]) & 255, r.hex()


def one(name):
    try:
        globals()[name]()
        return name, None
    except Exception as e:
        import traceback
        return name, ''.join(traceback.format_exception(e)[-2:])


if __name__ == '__main__':
    names = [n for n in list(globals()) if n.startswith('test_') and (not sys.argv[1:] or any(a in n for a in sys.argv[1:]))]
    failed = 0
    with multiprocessing.Pool(min(5, len(names))) as pool:
        for name, err in pool.imap_unordered(one, names):
            print('FAIL %s\n%s' % (name[5:], err) if err else 'ok ' + name[5:], flush=True)
            failed += bool(err)
    sys.exit(failed)
