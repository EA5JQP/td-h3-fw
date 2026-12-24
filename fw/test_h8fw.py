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
from test_fw import bcd, press, longpress, static_at, symbol  # noqa: E402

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
            assert self.rf.tx_on or not p['APC'], 'the PA is biased without the transmitter at PC %04X' % self.pc
            assert 14400000 <= f <= 14600000 and on == ['VTX_P'] or 43000000 <= f <= 44000000 and on == ['UTX_P'], (on, f)
            if not p['AMP']: self.amp = None
            elif self.amp is None: self.amp = self.icount
            assert self.amp is None or self.icount - self.amp < 200_000, 'the speaker is on while transmitting'
        self.duty()
    def duty(self):
        p = self.levels()
        d = p['APC']
        self.peak = max(self.peak, d)
        assert not (self.xram[0xF002] == 5 and self.xram[0xF051] == 5), "the PA's bias and the lamp have PWM1 together"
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


def tuned(c, other=44600000):               # what the radio is on: dual watch's glance at the other slot (B's 446.000) is waited out
    for _ in range(100):                    # steady: the two halves of a frequency are written one after the other
        f = c.rf.freq(); c.run(20_000)
        if f == c.rf.freq() != other: break
    return c.rf.freq()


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
    assert tuned(c) == 14550000 and awake(c), tuned(c)
    p = c.levels()
    assert (p['VRX_P'], p['URX_P'], p['UTX_P'], p['VTX_P']) == (0, 1, 1, 1) and not p['AMP'] and not p['LAMP'], p
    assert c.xram[0xF146] == 200 and c.xram[0xF043] == 5, 'the backlight is off'
    assert not c.sfr[0x80] & 4 and c.sfr[0x9A] & 4, 'P0.2 (APC) is not held low'
    assert c.ee.writes == [], 'wrote to the EEPROM at boot'
    assert c.xram[0xF692] == 0xE0, 'the battery is over any other reference'
    c.run(20_000_000)
    assert c.sp_max < 0xE0, 'stack to %02X' % c.sp_max


def test_first_boot():                      # no settings of ours yet: stock's channels are found and shown
    c = boot(eeprom(vfo=False))
    shot(c, 'first')
    assert tuned(c) == 14550000 and awake(c)
    press(c, 'UP')
    assert tuned(c) == 43350000 and c.rf.regs[0x4A] == 8850, (tuned(c), c.rf.regs[0x4A])
    c = boot(bytearray(b'\xff' * 8192))     # nor any channels: a VFO (dual watch looks at B now and then)
    assert c.run(10_000_000, until=lambda: c.rf.freq() == 14550000 and c.rf.rx_on), c.rf.freq()


def test_keys_tune():
    c = boot()
    for k in '433500':
        press(c, k)
    assert tuned(c) == 43350000, tuned(c)
    p = c.levels()
    assert (p['VRX_P'], p['URX_P']) == (1, 0), p
    press(c, 'UP')
    up = tuned(c)
    assert 0 < up - 43350000 <= 2500, up
    press(c, 'DOWN')
    assert tuned(c) == 43350000
    press(c, 'AB')
    assert tuned(c, 43350000) == 44600000, c.rf.freq()
    shot(c, 'b_side')


def test_channels():
    c = boot()
    press(c, 'VFO')
    shot(c, 'channel')
    assert tuned(c) == 14550000
    press(c, 'UP')
    assert tuned(c) == 43350000 and c.rf.regs[0x4A] == 8850, (tuned(c), c.rf.regs[0x4A])
    press(c, 'UP')
    shot(c, 'channel12')
    assert tuned(c) == 44610000 and (c.rf.regs[0x4B], c.rf.regs[0x4C]) == (0x76, 0x3813), 'channel 12 (D023N) not next'
    name = symbol(FW, '_ch') + 17
    assert bytes(c.xram[name:name + 5]) == b'DCS23', bytes(c.xram[name:name + 9])
    press(c, 'UP')
    assert tuned(c) == 14550000, 'did not wrap to channel 1'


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
    assert tuned(c) == 44610000, tuned(c)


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
    hidden = {1, 2, 3, 5, 12, 28, 30, 38, 44}   # main.c hidden_items, by the enum
    assert set(seen) == set(range(54)) - hidden, sorted(set(range(54)) - hidden ^ set(seen))
    shot(c, 'menu_end')
    press(c, '2'); press(c, '9')            # FREQ FIND's number: refused
    assert menu() not in hidden
    press(c, 'EXIT')
    assert menu() == 0xFF
    for k in ('7', '#'):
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
        return tuned(c)
    assert typed('121500') == 14550000, tuned(c)
    assert typed('136990') == 14550000, tuned(c)
    assert typed('137000') == 13700000, tuned(c)
    press(c, 'DOWN')
    assert tuned(c) > 13700000, tuned(c)
    assert typed('137000') == 13700000
    longpress(c, '3')                       # the scope: its window starts at 137
    c.run(25_000_000)
    press(c, '2'); c.run(15_000_000)
    press(c, 'EXIT'); c.run(3_000_000)
    assert c.run(10_000_000, until=lambda: c.rf.freq() == 13700000), c.rf.freq()     # dual watch looks at B too
    press(c, 'VFO'); assert tuned(c) == 14550000, tuned(c)   # channel 1
    press(c, 'UP'); assert tuned(c) == 44610000, tuned(c)    # over 2, to 12
    press(c, '2'); press(c, 'MENU')
    assert tuned(c) == 44610000, tuned(c)
    assert not low, sorted(set(low))[:5]
    ee = eeprom()
    ee[0x1FC0 + 29:0x1FC0 + 33] = struct.pack('<I', 12150000)      # saved by an older image
    assert tuned(boot(ee)) >= 13700000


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
    assert tuned(c) == 14550000
    press(c, 'UP'); f = tuned(c); assert f > 14550000
    longpress(c, '*'); press(c, 'UP')       # * doesn't lock
    assert tuned(c) != f, 'long * locked'
    f = tuned(c)
    longpress(c, '#'); shot(c, 'locked')
    for k in ('UP', 'AB', 'BL'): press(c, k)
    assert tuned(c) == f and not bt(), 'not locked'
    longpress(c, '*'); press(c, 'UP'); assert tuned(c) == f, 'long * unlocked'
    longpress(c, '#'); press(c, 'UP'); assert tuned(c) > f, 'still locked'


def test_remote_keys():                     # tdh3's numbers are the TD-H3's: 12 UP, 17-18 PTT and PTT-B (refused), 19 the flashlight
    ee = eeprom()
    ee[0x1FC4] |= 0x40                      # REMOTE on
    c = boot(ee)
    def send(n):
        c.uart_in += bytes([0x80 | n]); c.run(600_000)
        c.uart_in += b'\x80'; c.run(2_500_000)
    c.uart_baud = 115_200
    send(12); assert tuned(c) > 14550000, tuned(c)
    f = tuned(c)
    for n in (17, 18): send(n)
    assert tuned(c) == f and not c.levels()['BT_ON'], 'PTT was taken for A/B or BL'
    send(19); assert c.levels()['LAMP'], 'the flashlight did not light'
    # 20 and 21 are this radio's own A/B and BL
    send(21); assert c.levels()['BT_ON'], 'BL did not turn Bluetooth on'
    send(20); send(12); assert tuned(c) > 44600000, tuned(c)
    # a sync is followed by the screen's width, on any screen; the status line ends in the radio's name
    for key in (None, 11):
        if key: send(key)
        del c.uart_out[:]; c.uart_in += b'S'; c.run(1_500_000)
        i = c.uart_out.index(b'S\xa5\x5a')
        assert c.uart_out[i + 3:i + 10] == b'f\0\0\x8c\0\0\0', bytes(c.uart_out[i:i + 12])
    send(14); del c.uart_out[:]; c.uart_in += b'Q'; c.run(1_500_000)
    assert b' TD-H8\n' in c.uart_out, bytes(c.uart_out)


def test_tx_flash_restart():                # 'B' arms; the flashlight key, this loader's, then restarts into it; PTT does not key up
    ee = eeprom()
    ee[0x1FC4] |= 0x40
    c = tx_boot_ee(ee)
    c.uart_baud = 115_200
    c.uart_in += b'B'; c.run(3_000_000)
    assert bytes(c.uart_out[-3:]) == b'S\xa5\x5a' and c.uart_reload() == 26 and not c.resets, (bytes(c.uart_out[-3:]), c.uart_reload())
    c.key = 'PTT'; c.run(1_000_000)
    assert not c.rf.tx_on and not c.resets, 'PTT did something while armed'
    c.key = None; c.run(200_000)
    c.key = 'FLASH'; c.run(600_000)
    assert c.resets == [0x55] and not c.levels()['LAMP'], c.resets


def test_squelch_setting():
    c = boot()
    press(c, 'MENU'); press(c, '0'); press(c, '1'); press(c, 'MENU')
    a = c.rf.regs[0x49]
    press(c, 'UP'); press(c, 'EXIT'); press(c, 'EXIT')
    assert c.rf.regs[0x49] > a, 'SQUELCH up did not raise the threshold'
    c.run(12_000_000)
    assert c.ee.writes and all(0x1FC0 <= w < 0x1FF0 for w in c.ee.writes), [hex(w) for w in c.ee.writes[:8]]


def test_brightness_dim():                  # PWM3 on P4.3: BRIGHTNESS as picked, DIM after LIGHT, dark, a key; PWM1 (the PA) not touched
    c = boot(fw=FW_TX)
    duty = lambda: c.xram[0xF146]
    def item(n, *k):
        for x in ('MENU', *n, 'MENU', *k, 'MENU', 'VFO'): press(c, x)
        c.run(400_000)
    press(c, 'MENU'); press(c, '3'); press(c, '8'); press(c, 'MENU')
    seen = []
    for _ in range(9): press(c, 'DOWN'); c.run(600_000); seen.append(duty())
    assert seen == [80, 71, 63, 56, 50, 45, 40, 36, 32], seen
    shot(c, 'bright')
    for _ in range(3): press(c, 'UP')
    press(c, 'MENU'); press(c, 'VFO'); c.run(3_000_000)
    assert duty() == 45 and c.ee.mem[0x1FCC] >> 4 == 4, duty()
    c.key = 'PTT'; c.run(3_000_000)
    assert c.rf.tx_on and duty() == 45 and c.levels()['APC'], (duty(), c.levels())
    c.key = None; c.run(2_000_000)
    assert not c.levels()['APC'] and duty() == 45
    item('36', 'DOWN')                      # LIGHT 10 s; DIM is 10 s
    assert duty() == 45
    c.run(11 * 800_000); assert duty() == 32, ('not dim', duty())
    c.run(10 * 800_000); assert duty() == 0, ('not dark', duty())
    press(c, 'UP'); c.run(400_000); assert duty() == 45, ('a key did not light it', duty())


def test_lamp_levels():                     # held from off moonlight, then low, medium, high; the PA has PWM1 while it transmits
    c = boot(fw=FW_TX)
    lamp = lambda: c.levels()['LAMP']
    c.key = 'FLASH'; c.run(800_000); assert lamp() == 1, lamp()
    c.key = None; c.run(400_000); assert lamp() == 1, lamp()
    for want, sending in ((1, 0), (15, 0), (60, 1), (1, 1)):
        for _ in range(8):                  # hold it till the level is there
            if lamp() == want: break
            c.key = 'FLASH'; c.run(520_000); c.key = None; c.run(400_000)
        assert lamp() == want, (want, lamp())
        c.run(2_000_000)
        assert lamp() == want and not c.levels()['APC'], c.levels()
        c.key = 'PTT'; c.run(1_600_000)
        assert c.rf.tx_on and c.xram[0xF051] == 0 and lamp() == sending, (want, c.levels())
        assert c.levels()['APC'] == c.xram[0xF142] and c.xram[0xF142] in (40, 69, 120), c.levels()
        c.key = None; c.run(1_600_000)
        assert not c.rf.tx_on and lamp() == want and not c.levels()['APC'], (want, c.levels())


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
    assert tuned(c) == 14550000 and awake(c), tuned(c)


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


def test_no_cal_stock():                    # the TD-H3's power table never goes onto a TD-H8
    ee = eeprom(); ee[0x1FF0] = 0xFF
    c = boot(ee, fw=FW_TX)
    press(c, 'MENU'); press(c, '4'); press(c, '8'); press(c, 'MENU')
    c.run(3_000_000); del c.uart_out[:]
    for m in (b'PVOJH\x1c\x14', b'\x02', b'\x06'): c.uart_in += m; c.run(2_000_000)
    assert bytes(c.uart_out).endswith(b'\x06')
    was = bytes(c.ee.mem); del c.uart_out[:]
    c.uart_in += b'CAL-STOCK'; c.run(4_000_000)
    assert bytes(c.ee.mem) == was and not c.uart_out, bytes(c.uart_out)


def test_cal_own():                         # tdh3 calibration restore: a whole good table goes in, nothing else does
    good = bytes([30] * 14 + [0, 0] + [115] * 14 + [0, 0] + [0xFF] * 16 + [0x85, 0x58])
    ee = eeprom(); ee[0x1FF0] = 0xFF
    c = boot(ee, fw=FW_TX)
    press(c, 'MENU'); press(c, '4'); press(c, '8'); press(c, 'MENU')
    c.run(3_000_000)
    for m in (b'PVOJH\x1c\x14', b'\x02', b'\x06'): c.uart_in += m; c.run(2_000_000)
    def send(t, dsum=0, cut=None):
        del c.uart_out[:]
        c.uart_in += (b'CAL-OWN' + t + bytes([sum(t) + dsum & 255]))[:cut]
        c.run(6_000_000)
        return bytes(c.uart_out)
    def but(a, v): t = bytearray(good); t[a] = v; return bytes(t)
    was = bytes(c.ee.mem)
    for name, a in {'a bad sum': (good, 1), 'cut short': (good, 0, 40), 'no marker': (but(48, 0xFF),), 'LOW blank': (but(13, 0xFF),),
                    'LOW too low': (but(0, 9),), 'HIGH too high': (but(29, 200),), 'LOW as high as HIGH': (but(8, 115),)}.items():
        assert send(*a) == b'' and bytes(c.ee.mem) == was, name
    assert send(good) == b'\x06'
    want = bytearray(was); want[0x1F50:0x1F80] = good[:48]; want[0x1FF0:0x1FF2] = good[48:]
    assert bytes(c.ee.mem) == bytes(want), 'not exactly the table and its marker'
    del c.uart_out[:]                       # and an ordinary write there is refused as ever
    b = bytes([99] * 32); c.uart_in += b'W\x1f\x60\x20' + b + bytes([sum(b) & 255]); c.run(6_000_000)
    assert bytes(c.ee.mem) == bytes(want), 'W wrote the calibration'


CAL = bytes(range(20, 68))                  # each byte of the power table its own number


def tx_boot_ee(ee): return boot(ee, fw=FW_TX)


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
        assert c.rf.regs[0x3A] in (0x40CB, 0x40C3, 0x44CA, 0x40CA) and c.rf.regs[0x0A] == 0x7BA0 and c.rf.regs[0x58] == 0x8405, 'not back to receive'


def test_tx_as_stock_1(): check_stock(list(STOCK.items())[:3])
def test_tx_as_stock_2(): check_stock(list(STOCK.items())[3:5])
def test_tx_as_stock_3(): check_stock(list(STOCK.items())[5:])


def test_tx_power():                        # LOW and HIGH are the factory bytes, MID between, never the third row
    for fl, want in ((0x00, 21), (0x10, 37), (0x20, 27), (0x30, 0)):
        c = tx_boot((14550000, 14550000, NONE, NONE, fl))
        key_up(c)
        assert c.rf.tx_on and c.duty() == want, (hex(fl), c.duty())


def test_tx_order():                        # the TX path, then the carrier 80 ms on, then the PA's bias: no burst at the key-up
    for f, path in ((14550000, 'VTX_P'), (43350000, 'UTX_P')):
        for fl in (0x00, 0x30):             # LOW, and ULP: no bias at all
            c = tx_boot((f, f, NONE, NONE, fl))
            c.key = 'PTT'
            at = []
            for up in (lambda: not c.levels()[path], lambda: c.rf.tx_on, lambda: c.levels()['APC']):
                assert c.run(1_500_000, until=up) or fl and len(at) == 2, (f, hex(fl), at)
                at.append(c.icount)
                if len(at) == 1: assert not c.rf.tx_on and not c.levels()['APC'], 'the carrier or the bias came first'
                if len(at) == 2: assert not c.levels()['APC'], 'biased before the carrier'
            assert at[1] - at[0] > 40_000, ('the carrier too soon after the path', at)
            c.key = None                    # and let go, the path is never left on without the carrier
            assert c.run(4_000_000, until=lambda: c.levels()[path]) and awake(c) and not c.duty()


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
    c = boot(ee, fw=FW_TX); c.run(4_000_000); home = pixels(c)
    key_up(c); assert not c.rf.tx_on
    shot(c, 'tx_blocked')
    c.key = None; c.run(1_500_000); assert pixels(c) != home
    press(c, 'EXIT'); c.run(4_000_000); assert pixels(c) == home, 'TX BLOCKED left something on the screen'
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


STATIONS = {903: 30, 963: 48, 964: 41, 1000: 25, 1041: 38}      # 96.4: 96.3 heard beside itself
BK_INIT = [0x0008, 0x1080, 0x0201, 0, 0x40C0, 0x0A5F, 0x002E, 0x02FF, 0x5B11, 0, 0x411E, 0, 0xCE00, 0, 0, 0x1000, 0x3197, 0x8000,
           0x13FF, 0x9852, 0, 0, 8, 0, 0x51E1, 0x28DC, 0x2645, 0x00E4, 0x1CD8, 0x3A50, 0xEAE0, 0x3000, 0x0200, 0]


def fm_boot():
    c = boot()
    assert not c.fm.power and c.fm.playing is None
    c.fm.rssi = lambda f: STATIONS.get(f, 6 + f % 3)
    longpress(c, '8')
    assert c.run(30_000_000, until=lambda: c.fm.playing == 1019 and c.levels()['AMP'] and len(c.fm.writes) > 60), c.fm.playing
    return c


def test_fm_radio():                        # as stock switches the BK1080 on; seek, a typed station, a preset, and off
    c = fm_boot()
    assert c.fm.writes[:34] == list(enumerate(BK_INIT)), c.fm.writes[:34]
    assert c.fm.writes[34:36] == [(2, 0x0201), (3, 1019 - 760)] and c.fm.writes[37] == (3, 0x8000 | 1019 - 760), c.fm.writes[34:38]
    c.run(4_000_000); shot(c, 'fm')
    for k, f in (('UP', 1041), ('UP', 903), ('UP', 963), ('DOWN', 903), ('DOWN', 1041), ('*', 1042), ('#', 1041)):
        press(c, k)
        assert c.run(40_000_000, until=lambda: c.fm.playing == f and c.levels()['AMP']), (k, f, c.fm.playing)
        c.run(3_000_000); assert c.fm.playing == f and c.levels()['AMP'], (k, f, c.fm.playing)
    press(c, 'MENU')
    for k in '1000': press(c, k)
    c.run(1_000_000); assert c.fm.playing == 1000, c.fm.playing
    longpress(c, '3'); c.run(1_000_000)
    assert c.ee.mem[0xCD8:0xCDC] == b'\0\x10\0\0' and c.ee.mem[0x1B70] & 4, c.ee.mem[0xCD0:0xCE0].hex()
    press(c, 'UP'); c.run(12_000_000); press(c, '3'); c.run(2_000_000)
    assert c.fm.playing == 1000, c.fm.playing
    assert not c.rf.rx_on or c.rf.regs[0x30] & 0x80, 'the radio is heard under the station'
    press(c, 'EXIT'); c.run(1_000_000)
    assert not c.fm.power and not c.levels()['AMP'] and awake(c)


def test_fm_auto_presets():                 # hold 0, 0: each station once, in order
    c = fm_boot()
    longpress(c, '0'); press(c, '0')
    def get(n):
        s = c.ee.mem[0xCD0 + 4 * n:0xCD4 + 4 * n][::-1].hex()
        return int(s) if s.isdigit() else 0      # FF: empty, or not all written yet
    assert c.run(150_000_000, until=lambda: get(3) == 1041), [get(n) for n in range(6)]
    c.run(20_000_000)
    assert [get(n) for n in range(6)] == [903, 963, 1000, 1041, 0, 0], [get(n) for n in range(6)]
    assert c.fm.playing == 903 and c.levels()['AMP']
    shot(c, 'fm_auto')
    assert c.sp_max < 0xE0, 'stack to %02X' % c.sp_max


def hear(c, tone, limit, fw=FW):                   # a station with this tone from now on: main.c's heard, and how long it took
    at = symbol(fw, '_heard')
    c.rf.dbm, c.rf.tone, t = lambda f: -70 if f == 14550000 else -128, lambda f: tone, c.icount
    got = lambda: c.xram[at] | c.xram[at + 1] << 8
    c.run(limit, until=lambda: got())
    c.run(1000)                             # both bytes
    return got(), (c.icount - t) / 800_000


def test_tone_seek_ctcss():                 # the tone a station sends is found; holding 6 copies it to RX and TX
    c = boot(fw=FW_TX)
    got, s = hear(c, 1000, 20_000_000, FW_TX)
    c.run(2_000_000); shot(c, 'heard')
    assert got == 1000 and s < 8, (got, s)
    longpress(c, '6'); c.run(2_000_000)
    assert c.rf.regs[0x3A] == 0x40C3 and c.rf.regs[0x4A] == 10000 and c.levels()['AMP'], 'not copied to RX'
    c.rf.tone = lambda f: 0
    c.rf.dbm = lambda f: -128; c.run(1_600_000); c.rf.dbm = lambda f: -70 if f == 14550000 else -128
    c.run(3_000_000); assert not c.levels()['AMP'], 'opened without the tone'
    c.rf.dbm = lambda f: -128; c.run(800_000)
    c.key = 'PTT'; c.run(2_000_000)
    assert c.rf.tx_on and c.rf.regs[0x4E] == 0x2702 and c.rf.regs[0x4A] == 10000, 'not copied to TX'


def test_tone_seek_overs():                 # the first tone, the last, and one found over two transmissions; none on a closed squelch
    assert hear(boot(), 670, 4_000_000)[0] == 670
    c = boot()
    assert hear(c, 2541, 4_000_000)[0] == 0
    c.rf.dbm = lambda f: -128
    c.run(4_000_000); w = len(c.rf.writes); c.run(4_000_000)
    assert not [r for r, v in c.rf.writes[w:] if r == 0x4A and v not in (0x157C,)], 'it seeks with the squelch closed'
    got, s = hear(c, 2541, 14_000_000)
    assert got == 2541, (got, s)            # too short a time for all 50 from the start


def test_tone_seek_doubt():                # a DCS code that passes for 123.0 is found as the code; a real 123.0 after the codes
    c = boot()
    at = symbol(FW, '_heard'); got = lambda: c.xram[at] | c.xram[at + 1] << 8
    c.rf.dbm = lambda f: -70 if f == 14550000 else -128
    c.rf.tone = lambda f: 1230 if c.rf.regs.get(0x4A) == 12300 else 0x8000 | 0o754
    c.run(20_000_000, until=got); c.run(1000)
    assert got() == 0x8000 | 0o754, got()
    got, s = hear(boot(), 1230, 20_000_000)
    assert got == 1230 and 8 < s < 16, (got, s)


def test_tone_seek_dcs():                   # after the CTCSS tones; inverted, by the normal code with the same word
    got, s = hear(boot(), 0x8000 | 0o25, 30_000_000)
    assert got == 0x8000 | 0o25 and s < 25, (got, s)


def listen(c, n, fw=FW):                    # [(Hz, volume 0-127 or 0 = silent)] every 5 ms of the next n instructions
    at = [static_at(fw, k, 'sys') for k in ('high_th', 'high_tl', 'beep_th', 'beep_tl')]
    out = []
    for _ in range(n // 4000):
        c.run(4000)
        h, l = (65536 - (c.xram[a] << 8 | c.xram[b]) for a, b in (at[:2], at[2:]))
        on = c.sfr[0x88] & 0x40
        assert not on or c.levels()['AMP'], 'a sound with the amplifier off'
        out.append((round(4e6 / (h + l)), round(256 * h / (h + l))) if on else (0, 0))
    return out


def notes(heard):                           # the pitches in order, each with its loudest and its last level
    out = []
    for f, v in heard:
        if not f: continue
        if not out or abs(out[-1][0] - f) > 12: out.append([f, v, v])
        else: out[-1][1:] = max(out[-1][1], v), v
    return out


def check_heard(tone, talks):               # a station's 55 Hz tail shuts the speaker till its carrier goes, at any moment
    for talk in talks:
        c = boot()
        amp = lambda: c.levels()['AMP'] and not c.rf.regs[0x30] & 0x80     # the chip mutes at once, the amplifier goes after the redraw
        c.rf.dbm, c.rf.tone = lambda f: -70 if f == 14550000 else -128, lambda f: tone
        c.run(talk); assert amp(), 'the station is not heard'
        if tone: assert c.xram[symbol(FW, '_heard')] == tone & 255
        c.rf.tone = lambda f: 550
        t = c.icount; assert c.run(80_000, until=lambda: not amp()), ('the tail did not shut it', tone, talk)
        while c.icount - t < 200_000: c.run(4000); assert not amp(), 'opened again in the tail'
        c.rf.tone, c.rf.dbm = lambda f: 0, lambda f: -128
        c.run(1_600_000); assert not amp()
        c.rf.dbm = lambda f: -70 if f == 14550000 else -128
        assert c.run(8_000_000, until=amp), 'the next over is not heard'


def test_tail_heard(): check_heard(0, (1_200_000, 1_310_000, 1_420_000, 1_600_000))     # CTCSS tried
def test_tail_heard_dcs(): check_heard(0, (14_400_000,))                               # DCS tried
def test_tail_heard_found(): check_heard(670, (1_600_000, 1_700_000))                  # the tone found
def test_tail_not_67():
    c = boot()                              # another low tone is no tail
    c.rf.dbm, c.rf.tone = lambda f: -70 if f == 14550000 else -128, lambda f: 670
    c.run(1_600_000)
    for _ in range(400): c.run(4000); assert c.levels()['AMP'], '67.0 Hz taken for a tail'


def test_sounds():                          # tones.c's tunes on the MCU's tone pin: the notes, fading; then silence
    c = boot()
    longpress(c, '#')                       # locked
    c.key = '#'
    ok = listen(c, 3_000_000); c.key = None # unlocked: G5, C6
    n = notes(ok)
    assert [abs(a[0] - b) < 8 for a, b in zip(n, (784, 1047))] == [True, True] and len(n) == 2, n
    assert all(80 <= a[1] <= 101 for a in n) and n[0][2] < 40 and n[1][2] < 5, n     # the second takes over as the first fades
    assert ok[-1] == (0, 0) and not c.levels()['BEEP'] and not c.levels()['AMP'], ok[-5:]
    b = Board(open(FW, 'rb').read(), eeprom())
    hello = notes(listen(b, 12_000_000))
    f = [x[0] for x in hello]
    assert abs(f[0] - 2350) < 12 and min(f) < 450 and any(abs(x - 1568) < 12 for x in f) and abs(f[-1] - 2093) < 12, f
    assert not b.levels()['BEEP']


def test_dtmf_heard():                      # each digit once, only while a station is heard
    c = boot()
    at = symbol(FW, '_dtmf')
    text = lambda: bytes(c.xram[at:at + 8]).split(b'\0')[0]
    c.rf.dbm = lambda f: -70 if f == 14550000 else -128
    c.run(6_000_000)
    for d in (1, 2, 2, 14, 0, 15):
        c.rf.dtmf = d; c.run(700_000); c.rf.dtmf = None; c.run(500_000)
    assert text() == b'122*0#', text()
    c.run(1_000_000); shot(c, 'dtmf')


def test_tx_after_seek():                   # TX in the middle of a seek sends what the channel says, not the guess
    want = None
    for seek in (0, 1):
        c = boot(fw=FW_TX)
        if seek:
            hear(c, 0x8000 | 0o754, 16_000_000)     # into the DCS codes
            assert c.rf.regs[0x4E] == 0x2402, 'not at the DCS codes yet: %04X' % c.rf.regs[0x4E]
            c.rf.dbm = lambda f: -128; c.run(300_000)
        c.key = 'PTT'; c.run(3_000_000)
        assert c.rf.tx_on
        r = {k: c.rf.regs.get(k) for k in (0x3A, 0x41, 0x44, 0x4A, 0x4B, 0x4D, 0x4E, 0x58, 0x59)}
        if want: assert {k: v for k, v in r.items() if k != 0x4B} == {k: v for k, v in want.items() if k != 0x4B}, (r, want)
        want = r


def check_tail(*cases):                     # TAIL TONE: ON 55 Hz, OFF none, REVERSE the channel's tone turned, 55 Hz without one
    for opt, tone, want in cases:
        c = boot(fw=FW_TX)
        cfg = static_at(FW_TX, 'cfg'); c.xram[cfg + 9] = c.xram[cfg + 9] & ~12 | opt
        c.xram[symbol(FW_TX, '_bk_opt')] = c.xram[cfg + 9]
        c.rf.dbm, c.rf.tone = lambda f: -70 if f == 14550000 else -128, lambda f: tone
        at = symbol(FW_TX, '_heard')
        if tone:
            assert c.run(30_000_000, until=lambda: c.xram[at] | c.xram[at + 1]); c.run(2_000_000)
            longpress(c, '6'); c.run(2_000_000)
        c.rf.dbm = lambda f: -128; c.run(800_000)
        c.key = 'PTT'; c.run(2_000_000); assert c.rf.tx_on
        assert c.rf.regs[0x4E] == (0x2402 if tone & 0x8000 else 0x2702 if tone else 0x2102), 'not the tone asked for'
        w = len(c.rf.writes); c.key = None
        t = c.icount; c.run(2_000_000, until=lambda: not c.rf.tx_on); ms = (c.icount - t) / 800
        got, at = c.rf.writes[w:], [i for i, x in enumerate(c.rf.writes[w:]) if x == (0x30, 0x7846)]
        if want is None: assert not at and ms < 150, (opt, tone, at, ms)
        else:
            assert len(at) == 1 and ms > 230, (opt, tone, at, ms)
            assert [v for r, v in got[:at[0]] if r == 0x4E][-1] == want, (opt, tone, got[:8])
        c.run(400_000); assert c.rf.regs[0x4E] >> 14 == 0 and c.rf.rx_on


def test_tx_tail_on(): check_tail((0, 0, 0x2602), (0, 670, 0x2602))
def test_tx_tail_off(): check_tail((4, 670, None), (4, 0, None))
def test_tx_tail_reverse(): check_tail((8, 670, 0xA602), (8, 0, 0x2602))
def test_tx_tail_reverse_dcs(): check_tail((8, 0x8000 | 0o23, 0x2602))


def test_tx_mic():                          # MIC GAIN 0, 5 (stock's 15) and 9; the level bar
    for v, want in ((0, 3), (5, 15), (9, 31)):
        ee = eeprom(); ee[0x1F50:0x1F80] = CAL; ee[0x1FC2] = ee[0x1FC2] & 15 | v << 4
        c = boot(ee, fw=FW_TX); key_up(c)
        assert c.rf.regs[0x41] == 0x4700 | want, (v, hex(c.rf.regs[0x41]))
    red = []
    for c.rf.mic in (0x6978, 0x6F7E, 0x80A0, 0x90A0, 0x96A6, 0xFFFF):   # quiet twice, a voice, loud twice (read on a radio), the top
        c.run(2_000_000)
        p = pixels(c); row = [p[x, 66] for x in range(10, 150)]
        red.append(sum(q == row[0] for q in row) if row[0] >> 11 > 15 and row[0] >> 5 & 63 < 32 else 0)
        if c.rf.mic == 0x90A0: shot(c, 'tx_mic')
    assert red[:2] == [0, 0] and 20 < red[2] < red[3] < red[4] < red[5], red


def vox_boot(v=5):
    ee = eeprom(); ee[0x1F50:0x1F80] = CAL; ee[0x1FD0] = v
    c = boot(ee, fw=FW_TX); c.run(4_000_000)
    return c


def test_tx_vox():                          # keys on a voice, unkeys VOX DELAY (1 s) after it, never over a station
    c = vox_boot()
    assert c.rf.regs[0x64] == 0x25CD and c.rf.regs[0x03] == 0x2B51 and c.rf.regs[0x24] == 1 and c.rf.regs[0x30] & 0x10
    c.run(8_000_000); assert not c.rf.tx_on, 'keyed by silence'
    c.rf.voice = True
    assert c.run(3_000_000, until=lambda: c.rf.tx_on), 'a voice did not key it'
    c.run(4_000_000); assert c.rf.tx_on and c.rf.freq() == 14550000 and c.duty()
    c.rf.voice = False; t = c.icount
    assert c.run(6_000_000, until=lambda: not c.rf.tx_on) and c.icount - t > 700_000, c.icount - t
    c.rf.dbm = lambda f: -70; c.run(6_000_000)
    c.rf.voice = True; c.run(4_000_000)
    assert not c.rf.tx_on, 'VOX talked over a station'
    c = vox_boot(0); c.rf.voice = True; c.run(6_000_000)
    assert not c.rf.tx_on and not c.rf.regs[0x30] & 0x10


DTMF_ON = '57=1C01 44=0055 7A=204B 3A=00C1 35=%04X 36=%04X 41=070C 58=8085 3A=30C1 79=D932 7A=E04B 7B=003F'   # stock's


def test_tx_dtmf():                         # stock's writes for a digit; after it the voice as it was; 1750 Hz on side key 2
    c = tx_boot(); key_up(c)
    voice = {r: c.rf.regs[r] for r in (0x0A, 0x3A, 0x41, 0x44, 0x57, 0x58, 0x59, 0x79)}
    for k, a, b in (('1', 697, 1209), ('5', 770, 1336), ('#', 941, 1477), ('0', 941, 1336)):
        c.rf.writes.clear(); c.key = ('PTT', k); c.run(600_000)
        assert c.rf.tx_on and c.rf.writes == regs(DTMF_ON % (a * 10, b * 10)), (k, ['%02X=%04X' % x for x in c.rf.writes])
        c.key = 'PTT'; c.run(600_000)
        assert c.rf.tx_on and {r: c.rf.regs[r] for r in voice} == voice, (k, {hex(r): hex(c.rf.regs[r]) for r in voice})
    shot(c, 'tx_dtmf')
    c.key = ('PTT', 'SIDE2'); c.run(1_500_000)
    assert c.rf.regs[0x35] == 17500 and c.rf.regs[0x3A] == 0x10C1 and c.rf.regs[0x57] == 0x1C01
    shot(c, 'tx_1750')
    c.key = None; c.run(4_000_000)
    assert not c.rf.tx_on and c.rf.regs[0x7A] == 0xA018 and c.rf.regs[0x57] == 0x1C00 and c.rf.regs[0x79] == 0x1E3C and awake(c)


def test_tx_call_id():                      # letting go sends the ID in Morse at 800 Hz, still keyed, then the receiver
    ee = eeprom(); ee[0x1F50:0x1F80] = CAL; ee[0x1E00:0x1E08] = b'TA\0\0\0\0\0\0'
    c = boot(ee, fw=FW_TX); key_up(c)
    c.key = None
    src, marks, last = False, [], c.icount
    while c.rf.tx_on and len(marks) < 40:
        s = c.rf.regs[0x3A] == 0x10C1 and c.rf.regs[0x35]
        if s != src: marks.append((src, round((c.icount - last) / 48_000))); src, last = s, c.icount
        c.run(4_000)
    shot(c, 'tx_id')
    on = [t for s, t in marks if s]
    assert {s for s, t in marks if s} == {8000} and len(on) == 3 and min(on[0], on[2]) >= 2 * on[1] > 0, marks     # T A: - .-
    c.run(3_000_000); assert not c.rf.tx_on and awake(c)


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
