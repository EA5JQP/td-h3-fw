"""The TD-H8 board for the emulator: emu51's MCU (both radios have the TA3782F) with the H8's pins.

    from emu_h8 import H8, png
    cpu = H8(open('h8.bin', 'rb').read())
    cpu.rf.dbm = lambda f: -80 if f == 14550000 else -128     # a signal on 145.500 (f in 10 Hz)
    cpu.key = 'MENU'                                          # or a tuple held together
    cpu.run(20_000_000)
    open('shot.png', 'wb').write(png(cpu.lcd))

Models: AT1846S 3-wire bus, 160x128 LCD, AT24C64, keypad and PTT, battery ADC, both UARTs, and the
levels of the RF switches, amplifier, LEDs and lamp (levels()), and the BK1080 (FM broadcast: cpu.fm).

Pins, from the H8's pin list: LCD D/C P0.7 (A0), CS P0.6; AT1846S LE P2.4, SDA P2.5, SCK P2.6, its GPIO0
(tone match) P2.7; EEPROM SCL P4.4, SDA P4.5; keypad rows P1.7-P1.4 (outputs), columns P3.4-P3.0; PTT P1.1.
"""
import lcdshot
from emu51 import MCU, PORTS

# key -> its (row, column) contacts: rows 0-3 are P1.7-P1.4, columns 0-4 are P3.4-P3.0. The flashlight
# and side keys close two rows onto one column. PTT is its own pin.
KEYS = {
    'MENU': [(0, 0)], 'UP': [(1, 0)], 'DOWN': [(2, 0)], 'EXIT': [(3, 0)],
    '1': [(0, 1)], '2': [(1, 1)], '3': [(2, 1)], '*': [(3, 1)],
    '4': [(0, 2)], '5': [(1, 2)], '6': [(2, 2)], '0': [(3, 2)],
    '7': [(0, 3)], '8': [(1, 3)], '9': [(2, 3)], '#': [(3, 3)],
    'VFO': [(0, 4)], 'BL': [(1, 4)], 'AB': [(2, 4)],
    'FLASH': [(0, 0), (1, 0)], 'SIDE1': [(0, 1), (1, 1)], 'SIDE2': [(0, 2), (1, 2)], 'PTT': [],
}


class AT1846S:
    """The RF chip: registers over its 3-wire bus, and a receiver fed by the optional callbacks.

    The register meanings are from the AT1846S programming guide and tests on a TD-H8. Assumed, not
    measured: the noise levels, that the squelch flag follows REG_49 alone (not REG_64), the DCS match
    in REG_1C (only GPIO0 shows it here), and that everything settles at once."""
    def __init__(self):
        self.writes, self.reads = [], []    # (reg, value), reg: page 1's registers read as 0x100 | reg
        self.regs = {0x00: 0x1846}
        self.bits, self.n, self.out = 0, 0, None
        self.dbm = None             # optional fn(freq_10hz) -> dBm
        self.noise = None           # optional fn(freq_10hz) -> REG_1B's low byte; else by the signal
        self.tone = None            # optional fn(freq_10hz) -> received tone: CTCSS in 0.1 Hz, or
                                    # DCS as 0x8000 | [0x4000 inverted] | its 9-bit code
        self.open = False
        self.voice = False          # VOX hears a voice (REG_1C bit 1, the only bit that keys stock's VOX)
        self.mic = 0                # REG_1A, the voice level
        self.dtmf = None            # the digit heard, 0-15 (14 *, 15 #)

    def freq(self):                 # 10 Hz units: REG_29:2A counts 62.5 Hz
        return (self.regs.get(0x29, 0) << 16 | self.regs.get(0x2A, 0)) * 25 // 4

    @property
    def rx_on(self):
        return self.regs.get(0x30, 0) & 0x60 == 0x20

    @property
    def tx_on(self):
        return bool(self.regs.get(0x30, 0) & 0x40)

    def level(self):                # dBm at the antenna
        return self.dbm(self.freq()) if self.rx_on and self.dbm else -128

    def rssi(self):                 # REG_1B's high byte: 137 + dBm
        return max(0, min(255, self.level() + 137))

    def squelch(self):              # open at REG_49 bits 13:7, closed under bits 6:0
        t, r = self.regs.get(0x49, 0), self.rssi()
        self.open = self.rx_on and (r >= (t & 0x7F) if self.open else r >= (t >> 7 & 0x7F))
        return self.open

    def tone_match(self):           # the programmed tone is the one received
        r, t = self.regs, self.tone and self.rx_on and self.tone(self.freq())
        if not t:
            return False
        sel, det = r.get(0x4E, 0) >> 9 & 3, r.get(0x3A, 0)
        if t & 0x8000:
            word = (r.get(0x4B, 0) & 0x7F) << 16 | r.get(0x4C, 0)
            if r.get(0x4E, 0) & 0x100: word ^= 0x7FFFFF        # the chip's own invert bit
            return sel == 2 and bool(det & 2) and word == dcs_word(t)
        return sel != 2 and bool(det & 1) and abs(r.get(0x4A, 0) - t * 10) <= 50   # REG_4A: Hz x 100

    def gpio0(self):                # DECODE: the tone match, while REG_1F has GPIO0 as the CSS output
        return self.tone_match() if self.regs.get(0x1F, 0) & 3 == 1 else True

    def read(self, reg):
        if reg == 0x1B:
            n = self.noise(self.freq()) if self.noise else 10 if self.rssi() > 20 else 60
            return self.rssi() << 8 | n
        if reg == 0x1A:
            return self.mic
        if reg == 0x7E:             # the DTMF decoder, on with REG_7A bit 15: 4 a digit, 3:0 which
            return 0x10 | self.dtmf if self.dtmf is not None and self.regs.get(0x7A, 0) & 0x8000 else 0
        if reg == 0x1C:             # flags: 0 signal, 1 voice (VOX on), 9 CTCSS 1 match
            ctcss = self.regs.get(0x4E, 0) >> 9 & 3 != 2 and self.tone_match()
            t = self.tone and self.rx_on and self.tone(self.freq())     # 8 CTCSS 2, the tail: REG_4D, on by REG_3A bit 3
            tail = t and not t & 0x8000 and self.regs.get(0x3A, 0) & 8 and abs(self.regs.get(0x4D, 0) - t * 10) <= 50
            return (0x0200 if ctcss else 0) | (0x0100 if tail else 0) | self.squelch() | (2 if self.voice and self.regs.get(0x30, 0) & 0x10 else 0)
        return self.regs.get(self.page(reg), 0)

    def page(self, reg):            # REG_7F = 1 turns to the AGC table's page
        return reg | 0x100 if self.regs.get(0x7F, 0) & 1 and reg != 0x7F else reg

    def edge(self, sda):
        """SCK rose with LE low. Returns the bit the chip drives, or None while it listens."""
        if self.out is not None:
            b, self.out = self.out >> 15 & 1, self.out << 1 & 0xFFFF
            return b
        self.bits = self.bits << 1 | sda
        self.n += 1
        if self.n == 8 and self.bits & 0x80:
            reg = self.bits & 0x7F
            self.reads.append(self.page(reg))
            self.out = self.read(reg)
        elif self.n == 24:
            reg, v = self.page(self.bits >> 16 & 0x7F), self.bits & 0xFFFF
            self.writes.append((reg, v))
            self.regs[reg] = v
        return None

    def deselect(self):
        self.bits, self.n, self.out = 0, 0, None


class BK1080:
    """The FM broadcast chip on its 2-wire bus: address 0x80, register << 1 | read, then 16-bit registers in
    turn. Its supply is a pin of the AT1846S (REG_1F bits 11:10 = 3). rssi: fn(100 kHz) -> dB."""
    def __init__(self, rf):
        self.rf, self.regs, self.writes, self.rssi = rf, {}, [], lambda f: 5
        self.scl = self.sda = self.out = 1
        self.buf = None

    @property
    def power(self):
        return self.rf.regs.get(0x1F, 0) >> 10 & 3 == 3

    @property
    def playing(self):                      # 100 kHz, or None: off, disabled or never tuned
        r3 = self.regs.get(3, 0)
        return (r3 & 0x3FF) + 760 if self.power and self.regs.get(2, 0) & 0x41 == 1 and r3 & 0x8000 else None

    def read(self, reg):
        return max(0, min(127, self.rssi(self.playing))) if reg == 0x0A and self.playing else self.regs.get(reg, 0)

    def lines(self, scl, sda):
        if not self.power:
            self.regs, self.out = {}, 1
        if scl and self.scl and sda != self.sda:
            self.buf, self.n, self.v = (None if sda else []), 0, 0
            self.out = 1
        elif self.buf is not None and scl and not self.scl:
            self.n += 1
            if self.n <= 8: self.v = self.v << 1 | sda
            else: self.nack = sda
        elif self.buf is not None and not scl and self.scl and self.n:
            rd = len(self.buf) >= 2 and self.buf[1] & 1
            if self.n == 9:
                self.buf.append(self.v); self.n = self.v = 0
                b = self.buf
                if len(b) >= 4 and not len(b) % 2 and not b[1] & 1 and b[0] == 0x80 and self.power:
                    r = (b[1] >> 1) + len(b) // 2 - 2
                    self.regs[r] = b[-2] << 8 | b[-1]
                    self.writes.append((r, self.regs[r]))
                rd = len(b) >= 2 and b[1] & 1
                if rd and self.nack and len(b) > 2: rd = 0
                if rd:
                    i = len(b) - 2
                    self.byte = self.read((b[1] >> 1) + i // 2) >> (0 if i % 2 else 8) & 0xFF
            self.out = self.byte >> (7 - self.n) & 1 if rd and self.n < 8 and self.power else 0 if self.n == 8 and not rd else 1
        self.scl, self.sda = scl, sda


def dcs_word(t):
    """The 23-bit word REG_4B:4C take for a DCS code: 0x800 | code, Golay (0xC75) parity in bits 22:12.
    The programming guide's example: D023 is 0x76, 0x3813."""
    data = d = 0x800 | t & 0x1FF
    r = 0
    for _ in range(12):
        r <<= 1
        if (d ^ r) & 0x800: r ^= 0x475
        r, d = r & 0x7FF, d << 1
    return (data | r << 12) ^ (0x7FFFFF if t & 0x4000 else 0)


class H8(MCU):
    """The TD-H8 board."""
    DC = 7
    HOOKED = bytearray(MCU.HOOKED)
    for _a in (0xA0, 0xA2, 0xC0, 0xA4):
        HOOKED[_a] = 1

    def __init__(self, code=b'', eeprom=None):
        super().__init__(code, eeprom)
        self.rf = AT1846S()
        self.fm = BK1080(self.rf)
        self.rf_sda = 1
        self._sck = 0

    def ext_inputs(self, port):
        v = 0xFF
        if port == 0xA0:
            if not self.rf_sda: v &= ~0x20
            if not self.fm.out: v &= ~0x04
            if not self.rf.gpio0(): v &= ~0x80
        elif port == 0xC0:
            if not self.ee.drive: v &= ~0x20
        elif self.key and port in (0x90, 0xB0):
            for k in (self.key,) if isinstance(self.key, str) else self.key:
                if k == 'PTT':
                    if port == 0x90: v &= ~0x02
                elif port == 0xB0:
                    for row, col in KEYS[k]:       # a row pulls its column down only as an output at 0
                        if self.sfr[PORTS[0x90]] >> (7 - row) & 1 and not self.sfr[0x90] >> (7 - row) & 1:
                            v &= ~(1 << (4 - col))
        return v

    def pins(self, a):
        if a == 0xA0 or a == 0xA2:
            p, sck = self.sfr[0xA0], self.sfr[0xA0] >> 6 & 1
            self.fm.lines(p >> 3 & 1, p >> 2 & 1 if self.sfr[0xA2] & 4 else self.fm.out)
            if p & 0x10:
                self.rf.deselect()
                self.rf_sda = 1
            elif sck and not self._sck:
                b = self.rf.edge(p >> 5 & 1 if self.sfr[0xA2] & 0x20 else 1)
                if b is not None:
                    self.rf_sda = b
            self._sck = sck
        elif a == 0xC0 or a == 0xA4:
            p = self.sfr[0xC0]
            self.ee.lines(p >> 4 & 1, (p >> 5 & 1 if self.sfr[0xA4] & 0x20 else 1) & self.ee.drive)

    def levels(self):
        """Output latches by net name, as levels: what each switch level selects is the driver's to know."""
        p = {n: self.sfr[a] >> b & 1 for n, (a, b) in {
            'TXLED': (0x90, 0), 'RXLED': (0x90, 2), 'UTX_P': (0xB0, 5), 'VTX_P': (0xB0, 6), 'URX_P': (0xC0, 1),
            'VRX_P': (0xC0, 2), 'BEEP': (0xC0, 6), 'BT_ON': (0xC0, 7), 'LAMP': (0xD8, 1), 'AMP': (0xD8, 3)}.items()}
        # PWM1's duty, on whichever pin has it: the PA's bias on P0.2, or the flashlight, which is then 0-200
        p['APC'] = self.xram[0xF142] if self.xram[0xF002] == 5 else 0
        if self.xram[0xF051] == 5: p['LAMP'] = self.xram[0xF142]
        return p


class Panel(lcdshot.Panel):
    W, H, X_OFS = 160, 128, 0


def png(lcd, scale=3):
    """The screen as a PNG. This panel is RGB (stock's S-meter runs green to yellow to red on the
    radio); lcdshot draws the TD-H3's BGR, so red and blue change places on the way."""
    fb = [[v >> 11 | v & 0x07E0 | (v & 31) << 11 for v in row] for row in Panel().feed(lcd)]
    return lcdshot.png(lcd, scale, fb)
