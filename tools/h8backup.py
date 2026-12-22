#!/usr/bin/env python3
"""Save a TD-H8's whole EEPROM (8 KB: channels, settings, the factory calibration) to a file.

    python3 tools/h8backup.py /dev/ttyUSB0 h8-backup.bin

The radio must be running the receive test (make -C fw h8). It only reads. The EEPROM is read twice and
saved only if both reads agree; a file that exists is never overwritten. Linux and macOS.
"""
import os
import re
import select
import sys
import time


def parse(text):
    """The 8192 bytes from the test's 'e' lines; ValueError if any is missing or damaged."""
    mem = {}
    for line in text.splitlines():
        if m := re.fullmatch(r'e ([0-9A-F]{4}) ([0-9A-F]{64}) ([0-9A-F]{2})', line.strip()):
            data = bytes.fromhex(m[2])
            if sum(data) & 255 != int(m[3], 16):
                raise ValueError('block %s: checksum' % m[1])
            mem[int(m[1], 16)] = data
    missing = [a for a in range(0, 0x2000, 32) if a not in mem]
    if missing:
        raise ValueError('%d blocks missing, the first at %04X' % (len(missing), missing[0]))
    return b''.join(mem[a] for a in range(0, 0x2000, 32))


def read(fd):
    while select.select([fd], [], [], 0.3)[0] and os.read(fd, 4096):   # what was already on its way
        if time.monotonic() - read.t0 > 2:
            break
    os.write(fd, b'e')
    out, end = b'', time.monotonic() + 30
    while time.monotonic() < end and not re.search(rb'e 1FE0 [0-9A-F]{64} [0-9A-F]{2}\r', out):
        if select.select([fd], [], [], 1)[0]:
            out += os.read(fd, 4096)
    return parse(out.decode('ascii', 'replace'))


def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    import termios
    import tty
    port, path = sys.argv[1:]
    if os.path.exists(path):
        sys.exit('%s exists: not overwriting it' % path)
    fd = os.open(port, os.O_RDWR | os.O_NOCTTY)
    tty.setraw(fd)
    a = termios.tcgetattr(fd)
    a[2] = a[2] & ~(termios.PARENB | termios.CSTOPB | getattr(termios, 'CRTSCTS', 0)) | termios.CLOCAL | termios.CREAD
    a[4] = a[5] = termios.B38400
    termios.tcsetattr(fd, termios.TCSANOW, a)
    try:
        read.t0 = time.monotonic()
        one = read(fd)
        read.t0 = time.monotonic()
        two = read(fd)
    except ValueError as e:
        sys.exit('not saved: %s' % e)
    if one != two:
        sys.exit('not saved: two reads differ')
    with open(path, 'xb') as f:
        f.write(one)
    print('%s: 8192 bytes%s' % (path, '' if one[0x1FF0] == 0x85 else ' (no 0x85 at 1FF0: is the factory calibration there?)'))


if __name__ == '__main__':
    main()
