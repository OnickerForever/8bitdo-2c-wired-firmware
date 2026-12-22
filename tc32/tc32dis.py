"""Minimal Telink TC32 disassembler built from Telink_TC32.slaspec (Ghidra_TELink_TC32).
usage: tc32dis.py <file.dat|file.bin> <start hex> <end hex> [--raw]
Addresses are image offsets (image linked at 0). For .dat files the 28-byte 8BitDo header is skipped."""
import sys, struct

R = ['r0', 'r1', 'r2', 'r3', 'r4', 'r5', 'r6', 'r7', 'r8', 'r9', 'sl', 'fp', 'ip', 'sp', 'lr', 'pc']
CC = ['eq', 'ne', 'cs', 'cc', 'mi', 'pl', 'vs', 'vc', 'hi', 'ls', 'ge', 'lt', 'gt', 'le', 'al', '??']
ALU = {0x05: 'taddcs', 0x00: 'tands', 0x04: 'tasrs', 0x0e: 'tbclrs', 0x0a: 'tcmp', 0x0b: 'tcmpn', 0x0f: 'tmovns',
       0x0d: 'tmuls', 0x08: 'tnand', 0x09: 'tnegs', 0x0c: 'tors', 0x07: 'trotrs', 0x02: 'tshftls', 0x03: 'tshftrs',
       0x06: 'tsubcs', 0x01: 'txors'}


def sx(v, bits):
    return v - (1 << bits) if v & (1 << (bits - 1)) else v


def rlist(m, extra=None):
    regs = [R[i] for i in range(8) if m >> i & 1]
    if extra:
        regs.append(extra)
    return '{' + ', '.join(regs) + '}'


def decode(img, a):
    """returns (size, text, info) ; info: dict(target=..., lit=...)"""
    w = struct.unpack_from('<H', img, a)[0]
    r0, r3, r6, r8 = w & 7, (w >> 3) & 7, (w >> 6) & 7, (w >> 8) & 7
    i8, i5, i3 = w & 0xff, (w >> 6) & 0x1f, (w >> 6) & 7
    info = {}
    if w == 0x46c0:
        return 2, 'tnop', info
    o13 = w >> 3
    if o13 in (0xd78, 0xd79, 0xd7a, 0xd7b):
        return 2, {0xd78: 'tmcsr', 0xd79: 'tmrcs', 0xd7a: 'tmssr', 0xd7b: 'tmrss'}[o13] + ' ' + R[r0], info
    o10 = w >> 6
    if o10 < 0x10:
        return 2, '%s %s, %s' % (ALU[o10], R[r0], R[r3]), info
    o9 = w >> 7
    if o9 == 0xc0:
        return 2, 'tadd sp, #%d' % ((w & 0x7f) * 4), info
    if o9 == 0xc1:
        return 2, 'tsub sp, #%d' % ((w & 0x7f) * 4), info
    if o9 == 0x0e:
        rs = R[((w >> 6) & 1) * 8 + r3]
        if rs == 'lr':
            info['ret'] = True
        return 2, 'tjex ' + rs, info
    o8 = w >> 8
    hd = R[((w >> 7) & 1) * 8 + r0]
    hs = R[((w >> 6) & 1) * 8 + r3]
    if o8 == 0x04:
        return 2, 'tadd %s, %s' % (hd, hs), info
    if o8 == 0x05:
        return 2, 'tcmp %s, %s' % (hd, hs), info
    if o8 == 0x06:
        if hd == 'pc':
            info['ret'] = hs == 'lr'
        return 2, 'tmov %s, %s' % (hd, hs), info
    if o8 == 0xcf:
        return 2, 'tserv %d' % i8, info
    o7 = w >> 9
    if o7 == 0x76:
        return 2, 'tadds %s, %s, #%d' % (R[r0], R[r3], i3), info
    if o7 == 0x74:
        return 2, 'tadds %s, %s, %s' % (R[r0], R[r3], R[r6]), info
    if o7 == 0x77:
        return 2, 'tsubs %s, %s, #%d' % (R[r0], R[r3], i3), info
    if o7 == 0x75:
        return 2, 'tsubs %s, %s, %s' % (R[r0], R[r3], R[r6]), info
    if o7 == 0x0d:
        return 2, 'tloadrh %s, [%s, %s]' % (R[r0], R[r3], R[r6]), info
    if o7 == 0x09:
        return 2, 'tstorerh %s, [%s, %s]' % (R[r0], R[r3], R[r6]), info
    if o7 == 0x36:
        if w >> 8 & 1:
            info['ret'] = True
            return 2, 'tpop ' + rlist(w & 0xff, 'pc'), info
        return 2, 'tpop ' + rlist(w & 0xff), info
    if o7 == 0x32:
        return 2, 'tpush ' + rlist(w & 0xff, 'lr' if w >> 8 & 1 else None), info
    if o7 == 0x34:
        if not w >> 8 & 1:                             # bit 8 is the pc bit, as in tpop; 0x6800 does not return and hung the chip
            return 2, '.hword 0x%04x' % w, info
        info['ret'] = True
        return 2, 'treti ' + rlist(w & 0xff, 'pc'), info
    o4 = w >> 12
    if o4 == 0x0c:
        cond = (w >> 8) & 0xf
        t = a + 4 + 2 * sx(w & 0xff, 8)
        info['target'] = t
        info['cond'] = True
        return 2, 'tj%s 0x%x' % (CC[cond], t), info
    if o4 == 0x1 and ((w >> 9) & 3) == 3:
        return 2, 'tloadrs%s %s, [%s, %s]' % ('h' if w >> 11 & 1 else 'b', R[r0], R[r3], R[r6]), info
    o5 = w >> 11
    if o5 == 0x16:
        return 2, 'tadds %s, #%d' % (R[r8], i8), info
    if o5 == 0x0e:
        return 2, 'tadd %s, pc, #%d' % (R[r8], i8 * 4), info
    if o5 == 0x0f:
        return 2, 'tadd %s, sp, #%d' % (R[r8], i8 * 4), info
    if o5 == 0x1c:
        return 2, 'tasrs %s, %s, #%d' % (R[r0], R[r3], i5 or 32), info
    if o5 == 0x15:
        return 2, 'tcmp %s, #%d' % (R[r8], i8), info
    if o5 == 0x10:
        t = a + 4 + 2 * sx(w & 0x7ff, 11)
        info['target'] = t
        info['jump'] = True
        return 2, 'tj 0x%x' % t, info
    if o5 == 0x12:
        w2 = struct.unpack_from('<H', img, a + 2)[0]
        t = a + 4 + (sx(w & 0x7ff, 11) << 12) + 2 * (w2 & 0x7ff)
        info['target'] = t
        info['call'] = True
        return 4, 'tjl 0x%x' % t, info
    if o5 == 0x1b:
        return 2, 'tloadm %s!, %s' % (R[r8], rlist(w & 0xff)), info
    if o5 == 0x03 and not (w >> 9 & 1):
        return 2, 'tloadr%s %s, [%s, %s]' % ('b' if w >> 10 & 1 else '', R[r0], R[r3], R[r6]), info
    if o5 == 0x0b:
        return 2, 'tloadr %s, [%s, #%d]' % (R[r0], R[r3], i5 * 4), info
    if o5 == 0x01:
        la = ((a + 4) & ~3) + i8 * 4
        lit = struct.unpack_from('<I', img, la)[0] if la + 4 <= len(img) else None
        info['lit'] = lit
        info['litaddr'] = la
        return 2, 'tloadr %s, [pc, #%d]  ; =0x%08X @%x' % (R[r8], i8 * 4, lit if lit is not None else 0, la), info
    if o5 == 0x07:
        return 2, 'tloadr %s, [sp, #%d]' % (R[r8], i8 * 4), info
    if o5 == 0x09:
        return 2, 'tloadrb %s, [%s, #%d]' % (R[r0], R[r3], i5), info
    if o5 == 0x05:
        return 2, 'tloadrh %s, [%s, #%d]' % (R[r0], R[r3], i5 * 2), info
    if o5 == 0x14:
        return 2, 'tmovs %s, #%d' % (R[r8], i8), info
    if o5 == 0x1e:
        return 2, 'tshftls %s, %s, #%d' % (R[r0], R[r3], i5), info
    if o5 == 0x1f:
        return 2, 'tshftrs %s, %s, #%d' % (R[r0], R[r3], i5 or 32), info
    if o5 == 0x1a:
        return 2, 'tstorem %s!, %s' % (R[r8], rlist(w & 0xff)), info
    if o5 == 0x02 and not (w >> 9 & 1):
        return 2, 'tstorer%s %s, [%s, %s]' % ('b' if w >> 10 & 1 else '', R[r0], R[r3], R[r6]), info
    if o5 == 0x0a:
        return 2, 'tstorer %s, [%s, #%d]' % (R[r0], R[r3], i5 * 4), info
    if o5 == 0x06:
        return 2, 'tstorer %s, [sp, #%d]' % (R[r8], i8 * 4), info
    if o5 == 0x08:
        return 2, 'tstorerb %s, [%s, #%d]' % (R[r0], R[r3], i5), info
    if o5 == 0x04:
        return 2, 'tstorerh %s, [%s, #%d]' % (R[r0], R[r3], i5 * 2), info
    if o5 == 0x17:
        return 2, 'tsubs %s, #%d' % (R[r8], i8), info
    return 2, '.hword 0x%04x' % w, info


def load(path):
    b = open(path, 'rb').read()
    return b[0x1C:] if path.lower().endswith('.dat') else b


if __name__ == '__main__':
    img = load(sys.argv[1])
    s, e = int(sys.argv[2], 16), int(sys.argv[3], 16)
    a = s
    while a < e:
        n, t, info = decode(img, a)
        raw = img[a:a + n].hex()
        print('%05x: %-8s %s' % (a, raw, t))
        a += n
