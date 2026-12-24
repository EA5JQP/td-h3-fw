"""The TD-H8 Gen 3 board for the emulator: emu51's MCU with a BK4829 and the Gen 3's pins, all read from
stock firmware H8_4829_260130. The BK4829 is emu51's BK4819 with its own chip ID.

Pins: RF bus select P2.6, clock P2.7, data P2.5; FM chip SCL P2.3, SDA P2.2; EEPROM SCL P4.4, SDA P4.5; font
ROM select P0.0, clock P0.6, data to it P3.7, data from it P0.1; LCD D/C P0.7, reset P0.3; the keypad is the TD-H8's.
"""
from emu51 import MCU, BK4819, I2CSniffer, PORTS
from emu_h8 import KEYS, Panel, png


class FontROM:
    """GT21L16S2W's bus: 0x0B, a 3-byte address, a dummy byte, then data. reads: every address asked for."""
    def __init__(self):
        self.data, self.reads, self.cmds = None, [], []
        self.idle()

    def idle(self):
        self.v = self.n = 0
        self.at, self.out, self.head = None, 1, []

    def rise(self, si):
        if self.at is not None:
            b = self.data[self.at] if self.data and self.at < len(self.data) else 0
            self.out = b >> (7 - self.n) & 1
            self.n += 1
            if self.n == 8: self.n, self.at = 0, self.at + 1
            return
        self.v, self.n = self.v << 1 | si, self.n + 1
        if self.n == 8:
            self.head.append(self.v); self.v = self.n = 0
            if len(self.head) == 5:
                self.at = self.head[1] << 16 | self.head[2] << 8 | self.head[3]
                self.cmds.append(self.head[0]); self.reads.append(self.at)


class H8G3(MCU):
    DC = 7
    HOOKED = bytearray(MCU.HOOKED)
    for _a in (0x80, 0x9A, 0xA0, 0xA2, 0xC0, 0xA4):
        HOOKED[_a] = 1

    def __init__(self, code=b'', eeprom=None):
        super().__init__(code, eeprom)
        self.bk, self.fm, self.font = BK4819(), I2CSniffer(), FontROM()
        self.bk.regs[0] = 0x4829
        self.bk_sda, self._sck, self._fck = 1, 0, 0

    def ext_inputs(self, port):
        v = 0xFF
        if port == 0x80:
            if not self.font.out: v &= ~0x02
        elif port == 0xA0:
            if not self.bk_sda: v &= ~0x20
            if not self.fm_drive(): v &= ~0x04
        elif port == 0xC0:
            if not self.ee.drive: v &= ~0x20
        elif self.key and port in (0x90, 0xB0):
            for k in (self.key,) if isinstance(self.key, str) else self.key:
                if k == 'PTT':
                    if port == 0x90: v &= ~0x02
                elif port == 0xB0:
                    for row, col in KEYS[k]:
                        if self.sfr[PORTS[0x90]] >> (7 - row) & 1 and not self.sfr[0x90] >> (7 - row) & 1:
                            v &= ~(1 << (4 - col))
        return v

    def fm_drive(self):
        return getattr(self.fm, 'drive', 1)

    def pins(self, a):
        if a in (0x80, 0x9A):
            p = self.sfr[0x80]
            ck = p >> 6 & 1
            if p & 1: self.font.idle()
            elif ck and not self._fck: self.font.rise(self.sfr[0xB0] >> 7 & 1)
            self._fck = ck
        elif a in (0xA0, 0xA2):
            p, t = self.sfr[0xA0], self.sfr[0xA2]
            self.fm.lines(p >> 3 & 1, p >> 2 & 1 if t & 4 else 1)
            sck = p >> 7 & 1
            if p & 0x40:
                self.bk.deselect()
                self.bk_sda = 1
            elif sck and not self._sck:
                b = self.bk.edge(0, True, p >> 5 & 1 if t & 0x20 else 1)
                if b is not None: self.bk_sda = b
            self._sck = sck
        elif a in (0xC0, 0xA4):
            p = self.sfr[0xC0]
            self.ee.lines(p >> 4 & 1, (p >> 5 & 1 if self.sfr[0xA4] & 0x20 else 1) & self.ee.drive)

    def levels(self):
        """The output pins as levels: a path is on at 0."""
        s, x = self.sfr, self.xram
        r = {n: s[a] >> b & 1 for n, (a, b) in {
            'P1.0': (0x90, 0), 'P1.2': (0x90, 2), 'P3.5': (0xB0, 5), 'P3.6': (0xB0, 6), 'P4.1': (0xC0, 1), 'P4.2': (0xC0, 2),
            'P4.7': (0xC0, 7), 'P5.2': (0xD8, 2), 'P5.3': (0xD8, 3)}.items()}
        r['PWM1 P0.2'] = x[0xF142] if x[0xF002] == 5 else 0
        r['PWM3 P4.3'] = x[0xF146] if x[0xF043] == 5 else 0
        return r
