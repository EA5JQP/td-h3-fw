"""What SDCC .rel files still need to link, and their code size: tools/undef51.py a.rel b.rel ..."""
import re
import sys

need, have, size = {}, set(), 0
for path in sys.argv[1:]:
    for line in open(path):
        if m := re.match(r'S (_\w+) (Def|Ref)', line):
            if m[2] == 'Def':
                have.add(m[1])
            else:
                need.setdefault(m[1], []).append(path.rsplit('/', 1)[-1][:-4])
        elif m := re.match(r'A (?:CSEG|CONST|HOME|GSINIT|GSFINAL|CABS)\s+size ([0-9A-F]+)', line):
            size += int(m[1], 16)
libc = re.compile(r'__(mul|div|mod|gptr|sdcc|mcs51)')
print('%d bytes of code; missing:' % size)
for name in sorted(need):
    if name not in have and not libc.match(name):
        print('  %-20s %s' % (name[1:], ' '.join(need[name])))
