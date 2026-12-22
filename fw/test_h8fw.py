"""Runs the TD-H8 firmware in tools/emu_h8.py: make -C fw test-h8fw. The transmit tests, tx_*, run build/td-h8.bin,
the rest the receive-only image.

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
FW_TX = os.path.join(HERE, 'build', 'td-h8.bin')
CHANS = {1: (14550000, None, 'CALL2M'), 2: (43350000, 885, 'UHF88'), 12: (44610000, 0o23, 'DCS23')}


class Board(H8):
    """No TX path, PA bias or TX bit, ever; and no EEPROM write outside our own blocks and what a test allows."""
    def pins(self, a):
        super().pins(a)
        if a in (0xB0, 0xA3):
            assert self.icount < 200 or self.sfr[0xB0] & 0x60 == 0x60, 'a TX path is on at PC %04X' % self.pc
        if a == 0xA0:
            assert not self.rf.regs.get(0x30, 0) & 0x40, 'REG_30 has TX on at PC %04X' % self.pc


class TxBoard(H8):
    """What must hold at every instant, transmitting or not: one RF path at most, a TX path only with the chip's
    transmitter on, in the right band and inside the ham bands, the PA biased only through it, the speaker off
    but for a beep."""
    peak, amp = 0, None                     # amp: since when, for TX TIMEOUT's 0.12 s beep
    def pins(self, a):
        super().pins(a)
        if self.icount < 200: return
        p, on = self.levels(), [n for n in ('UTX_P', 'VTX_P', 'URX_P', 'VRX_P') if not self.levels()[n]]
        assert len(on) < 2, 'paths %s together at PC %04X' % (on, self.pc)
        tx = on and 'TX' in on[0]
        if tx:
            f = self.rf.freq()
            assert self.rf.tx_on, 'a TX path without the transmitter at PC %04X' % self.pc
            assert 14400000 <= f <= 14600000 and on == ['VTX_P'] or 43000000 <= f <= 44000000 and on == ['UTX_P'], (on, f)
            if not p['AMP']: self.amp = None
            elif self.amp is None: self.amp = self.icount
            assert self.amp is None or self.icount - self.amp < 200_000, 'the speaker is on while transmitting'
        self.duty()
    def duty(self):
        d = self.xram[0xF142]
        self.peak = max(self.peak, d)
        p = self.levels()
        assert not d or not (p['UTX_P'] and p['VTX_P']), 'the PA is biased (%d) with no TX path at PC %04X' % (d, self.pc)
        return d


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


def boot(ee=None, key=None, fw=FW):
    c = (Board if fw == FW else TxBoard)(open(fw, 'rb').read(), ee or eeprom())
    c.uart_baud = 38400
    c.key = key
    c.key_held_at = symbol(fw, '_key_held')
    scan = symbol(fw, '_key_scan')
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
    hidden = {1, 2, 3, 5, 12, 14, 15, 16, 17, 18, 19, 28, 29, 30, 36, 37, 38, 44}   # main.c hidden_items, by the enum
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


CAL = bytes(range(20, 68))                  # each byte of the power table its own number


def tx_boot(chan=None, cal=CAL, **k):       # chan: (RX, TX, RX tone, TX tone, byte 14), slot A on it
    ee = eeprom()
    ee[0x1F50:0x1F80] = cal
    if chan:
        rx, tx, rt, tt, fl = chan
        ee[0x10:0x20] = bcd(rx, 4) + bcd(tx, 4) + rt + tt + bytes([0, 0, fl, 0])
        ee[0x1FC0 + 33:0x1FC0 + 35] = bytes([1, 1])      # memory channel 1
    return boot(ee, fw=FW_TX, **k)


def key_up(c, n=2_500_000):
    c.rf.writes.clear()
    c.key = 'PTT'
    c.run(n)
    on = list(c.rf.writes)
    return on


def regs(s): return [(int(x[:2], 16), int(x[3:], 16)) for x in s.split()]


NONE = b'\xff\xff'
# What stock H8 writes from the 05=8763 on, logged in the emulator: 145.500 or 433.500, width, TX tone
STOCK = {
    (14550000, 0x00, NONE): '29=0023 2A=85C0 4E=2102 4D=157C 41=470F 44=0EDD 58=840D 30=7046 59=074E 54=2A18 63=3FFF 40=0031 59=0B4D',
    (43350000, 0x00, NONE): '29=0069 2A=D5C0 4E=2102 4D=157C 41=470F 44=0EDD 58=840D 30=7046 59=074E 54=2A18 63=3FFF 40=0031 59=0B4D',
    (14550000, 0x08, NONE): '29=0023 2A=85C0 4E=2102 4D=157C 41=470F 44=0EDD 58=840D 30=4046 59=074E 54=2A18 63=3FFF 40=0031 59=0A8E',
    (14550000, 0x00, b'\x85\x08'): '29=0023 2A=85C0 4E=2702 4D=157C 4A=2292 41=470F 44=0EDD 58=840D 30=7046 59=074E 54=2A18 63=3FFF 40=0031 59=0B4D',
    (14550000, 0x00, b'\x23\x80'): '29=0023 2A=85C0 4E=2402 4D=157C 4A=3480 4B=0076 4C=3813 4D=3480 41=470F 44=0EDD 58=840D 30=7046 59=074E 54=2A18 63=3FFF 40=0031 59=0BC8',
    (14550000, 0x00, b'\x23\xc0'): '29=0023 2A=85C0 4E=2402 4D=157C 4A=3480 4B=0089 4C=C7EC 4D=3480 41=470F 44=0EDD 58=840D 30=7046 59=074E 54=2A18 63=3FFF 40=0031 59=0BC8',
    (43350000, 0x08, b'\x23\x80'): '29=0069 2A=D5C0 4E=2402 4D=157C 4A=3480 4B=0076 4C=3813 4D=3480 41=470F 44=0EDD 58=840D 30=4046 59=074E 54=2A18 63=3FFF 40=0031 59=0A89',
}


def check_stock(items):
    for (f, fl, tone), want in items:
        c = tx_boot((f, f, NONE, tone, fl))
        on = key_up(c)
        p = c.levels()
        assert c.rf.tx_on and p['TXLED'] and p['VTX_P'] == (f > 30000000) and p['UTX_P'] == (f < 30000000), (f, p)
        on = on[max(i for i, x in enumerate(on) if x[0] == 0x29):]
        want = regs(want)
        assert on[-1] == want[-1], ('the voice deviation last', on)
        i = [x[0] for x in on].index(0x30)
        # Before the transmitter goes on the order doesn't matter, only what each register ends as
        assert dict(on[:i]) == dict(want[:[x[0] for x in want].index(0x30)]), (f, fl, tone.hex(), ['%02X=%04X' % x for x in on])
        assert on[i:] == want[[x[0] for x in want].index(0x30):], ['%02X=%04X' % x for x in on]
        assert c.duty() == CAL[1 if f < 30000000 else 8], c.duty()       # LOW, this frequency's byte
        c.rf.writes.clear(); c.key = None; c.run(4_000_000)
        off = list(c.rf.writes)
        assert off[:4] == regs('3A=00C1 4E=2602 30=7846 0A=7A00'), ['%02X=%04X' % x for x in off[:6]]
        p = c.levels()
        assert not c.rf.tx_on and awake(c) and not p['TXLED'] and p['UTX_P'] and p['VTX_P'] and not c.duty(), p
        assert c.rf.regs[0x3A] in (0x40C3, 0x44CA, 0x40CA) and c.rf.regs[0x0A] == 0x7BA0 and c.rf.regs[0x58] == 0x8405, 'not back to receive'


def test_tx_as_stock_1(): check_stock(list(STOCK.items())[:3])
def test_tx_as_stock_2(): check_stock(list(STOCK.items())[3:5])
def test_tx_as_stock_3(): check_stock(list(STOCK.items())[5:])


def test_tx_power():                        # LOW and HIGH are the factory bytes, MID between, never the third row
    for fl, want in ((0x00, 21), (0x10, 37), (0x20, 27), (0x30, 0)):
        c = tx_boot((14550000, 14550000, NONE, NONE, fl))
        key_up(c)
        assert c.rf.tx_on and c.duty() == want, (hex(fl), c.duty())


def test_tx_refused():                      # outside 144-146 and 430-440, no calibration, a flat battery: never keys
    for f in (14399000, 14600500, 14652000, 15550000, 42999000, 44000500, 44600000, 46256250):
        c = tx_boot((14550000, f, NONE, NONE, 0))
        key_up(c)
        assert not c.rf.tx_on and not c.peak, f
    c = tx_boot((14400000, 14400000, NONE, NONE, 0)); key_up(c); assert c.rf.tx_on     # the edges are in


def test_tx_refused_radio():
    for cal in (b'\xff' * 48, b'\0' * 48):
        c = tx_boot(cal=cal); key_up(c); assert not c.rf.tx_on and not c.peak
    ee = eeprom(); ee[0x1FF0] = 0xFF
    c = boot(ee, fw=FW_TX); key_up(c); assert not c.rf.tx_on
    c = tx_boot(); c.adc = 1900; c.run(12_000_000); key_up(c); assert not c.rf.tx_on, 'keyed on a flat battery'
    shot(c, 'tx_batt')
    ee = eeprom(); ee[0x1F50:0x1F80] = CAL
    c = boot(ee, key='PTT', fw=FW_TX); c.run(6_000_000)          # held from power-on
    assert not c.rf.tx_on
    c.key = None; c.run(1_500_000)
    c.uart_in += bytes(400); c.run(3_000_000)                    # the computer's bytes on the same pin
    assert not c.rf.tx_on
    key_up(c); assert c.rf.tx_on


def test_tx_shift():                        # AUTO: 0.6 MHz down on a 2 m repeater, 7.6 on 70 cm, simplex elsewhere
    ee = eeprom(); ee[0x1F50:0x1F80] = CAL
    ee[0x1FC3] |= 0x0C                      # SHIFT AUTO, the default
    c = boot(ee, fw=FW_TX)
    for typed, want in (('145700', 14510000), ('145500', 14550000), ('438800', 43120000), ('433500', 43350000)):
        for k in typed: press(c, k)
        c.run(1_500_000)
        key_up(c)
        assert c.rf.tx_on and c.rf.freq() == want, (typed, c.rf.freq())
        if typed == '145700': shot(c, 'tx')
        c.key = None; c.run(4_000_000)
        assert not c.rf.tx_on and c.run(10_000_000, until=lambda: c.rf.freq() == int(typed) * 100), c.rf.freq()   # dual watch looks at B too


def test_tx_side_and_timeout():             # side key 1 answers on B; TX TIMEOUT unkeys it with the key still down
    ee = eeprom(); ee[0x1F50:0x1F80] = CAL
    ee[0x1FC0 + 7] = 1                      # 30 s
    ee[0x1FC0 + 35:0x1FC0 + 39] = struct.pack('<I', 43350000)
    c = boot(ee, fw=FW_TX)
    c.key = 'SIDE1'; c.run(3_000_000)
    assert c.rf.tx_on and c.rf.freq() == 43350000, c.rf.freq()
    c.run(20_000_000); assert c.rf.tx_on
    c.run(10_000_000); assert not c.rf.tx_on and not c.duty(), 'the timeout did not unkey it'
    c.run(6_000_000); assert not c.rf.tx_on, 'keyed again with PTT still down'
    assert c.sp_max < 0xE0, 'stack to %02X' % c.sp_max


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
