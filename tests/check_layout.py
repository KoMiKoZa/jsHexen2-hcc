"""Check saved frames and three-word VM copies in HCC's version 6 output."""
from pathlib import Path
import struct
import sys

# PR_COMP.H
DONE, STORE_V, RETURN, CALL1, CALL8 = 0, 32, 43, 52, 59


def check_layout(data):
    h = struct.unpack_from('<15i', data)
    if h[0] != 6:
        raise ValueError('Expected version 6 progs')
    words = h[13]
    bodies = copies = 0
    for i in range(1, h[9]):
        f = struct.unpack_from('<7i8B', data, h[8] + 36*i)
        start, base, size = f[:3]
        if start < 0:
            continue
        if not 0 < start < h[3]:
            raise AssertionError(f'function {i} starts at {start}, statements {h[3]}')
        bodies += 1
        widths = f[7:7+max(0, f[6])]
        if (f[6] < -1 or f[6] > 8 or any(w not in (1, 3) for w in widths)
                or base < 0 or sum(widths) > size or base + size > words):
            offset = h[10] + f[4]
            name = data[offset:data.index(b'\0', offset)].decode('latin1')
            raise AssertionError(f'{name}: arguments {widths}, frame {base}+{size}, globals {words}')

    for i in range(h[3]):
        op, a, b, c = struct.unpack_from('<4H', data, h[2] + 8*i)
        if op in (DONE, RETURN):
            offsets = (a,)
        elif op == STORE_V:
            offsets = (a, b)
        elif CALL1 <= op <= CALL8:
            offsets = (b,) if op == CALL1 else (b, c)
        else:
            continue
        for offset in offsets:
            copies += 1
            if offset + 3 > words:
                raise AssertionError(f'statement {i}: three words at {offset}, globals {words}')
    return bodies, copies


if __name__ == '__main__':
    if len(sys.argv) < 2:
        sys.exit('Usage: python tests/check_layout.py progs.dat [...]')
    for path in sys.argv[1:]:
        bodies, copies = check_layout(Path(path).read_bytes())
        print(f'{path} passed ({bodies} functions, {copies} three-word operands)')
