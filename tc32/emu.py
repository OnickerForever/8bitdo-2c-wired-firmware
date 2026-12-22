"""TC32 (Telink) emulator for checking firmware patches without the controller.
Executes the instruction words through tc32dis.decode, so it runs exactly what the disassembler shows. Memory: the image is
visible at its flash address (image + 0x6000), the first 0x2500 bytes also at 0 (RAM code), RAM 0x840000-0x844000; every
other address goes to the io hooks. usage as module: m = Machine(image); m.call(runtime_address, regs) -> r0"""
import struct, sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from tc32dis import decode
R = {'r%d' % i: i for i in range(8)}; R.update(r8=8, r9=9, sl=10, fp=11, ip=12, sp=13, lr=14, pc=15)
M = 0xffffffff
class Machine:
    def __init__(s, img, flash=b''):
        s.img = bytes(img); s.flash = bytearray(b'\xff' * 0x80000); s.flash[0:len(flash)] = flash; s.flash[0x6000:0x6000 + len(img)] = img
        s.ram = bytearray(0x4000); s.ram[:0x2500] = img[:0x2500]; s.r = [0] * 16; s.n = s.z = s.c = s.v = 0
        s.r[13] = 0x844000; s.io_r = lambda a, k: 0; s.io_w = lambda a, k, v: None; s.count = 0; s.cache = {}; s.cycles = 0
    def view(s, a): return (s.img, a) if a < 0x2500 else (s.img, a - 0x6000)      # code view for the decoder
    def ld(s, a, k):
        a &= M
        if a % k: raise Exception('unaligned load %x at %x' % (a, s.r[15]))
        if 0x840000 <= a < 0x844000: b = s.ram[a - 0x840000:a - 0x840000 + k]
        elif a < 0x2500: b = s.ram[a:a + k]
        elif a < 0x80000: b = s.flash[a:a + k]
        else: return s.io_r(a, k)
        return int.from_bytes(b, 'little')
    def st(s, a, k, v):
        a &= M
        if a % k: raise Exception('unaligned store %x at %x' % (a, s.r[15]))
        if 0x840000 <= a < 0x844000: s.ram[a - 0x840000:a - 0x840000 + k] = (v & (1 << 8 * k) - 1).to_bytes(k, 'little')
        elif a < 0x80000: raise Exception('store to flash %x at %x' % (a, s.r[15]))
        else: s.io_w(a, k, v & (1 << 8 * k) - 1)
    def nz(s, v): s.n = v >> 31 & 1; s.z = int(v & M == 0); return v & M
    def add(s, a, b, c=0): t = a + b + c; s.c = t >> 32 & 1; s.v = (~(a ^ b) & (a ^ t)) >> 31 & 1; return s.nz(t)
    def sub(s, a, b): return s.add(a, ~b & M, 1)
    def parse(s, pc):
        img, off = s.view(pc); n, t, info = decode(img, off); t = t.split(';')[0].strip(); op, _, rest = t.partition(' ')
        args = []; depth = 0; cur = ''
        for ch in rest:
            if ch in '[{': depth += 1
            if ch in ']}': depth -= 1
            if ch == ',' and depth == 0: args.append(cur.strip()); cur = ''
            else: cur += ch
        if cur.strip(): args.append(cur.strip())
        tgt = info.get('target'); 
        if tgt is not None: tgt = pc + (tgt - off)
        return n, op, args, tgt, info.get('lit')
    def step(s):
        pc = s.r[15]
        if pc not in s.cache: s.cache[pc] = s.parse(pc)
        n, op, a, tgt, lit = s.cache[pc]; r = s.r; nx = pc + n; s.count += 1; cyc = 1
        val = lambda x: int(x[1:], 0) if x[0] == '#' else r[R[x]]
        if op == 'tjl': r[14] = nx | 1; nx = tgt; cyc = 4
        elif op == 'tj': nx = tgt; cyc = 3
        elif op == 'tjex': nx = r[R[a[0]]] & ~1; cyc = 3
        elif op[:2] == 'tj' and op != 'tj':
            q = op[2:]; t = {'eq': s.z, 'ne': not s.z, 'cs': s.c, 'cc': not s.c, 'mi': s.n, 'pl': not s.n, 'vs': s.v, 'vc': not s.v, 'hi': s.c and not s.z, 'ls': not s.c or s.z,
                 'ge': s.n == s.v, 'lt': s.n != s.v, 'gt': not s.z and s.n == s.v, 'le': s.z or s.n != s.v}[q]
            if t: nx = tgt; cyc = 3
        elif op == 'treti': nx = s.ld(r[13], 4) & ~1; r[13] += 4; cyc = 5   # leaves the interrupt: pops the return address
        elif op == 'tpush' or op == 'tpop':
            L = [R[x.strip()] for x in a[0][1:-1].split(',')]; cyc = 1 + len(L)
            if op == 'tpush':
                r[13] -= 4 * len(L)
                for i, x in enumerate(L): s.st(r[13] + 4 * i, 4, r[x])
            else:
                for i, x in enumerate(L):
                    v = s.ld(r[13] + 4 * i, 4)
                    if x == 15: nx = v & ~1; cyc += 2
                    else: r[x] = v
                r[13] += 4 * len(L)
        elif op.startswith('tloadr') or op.startswith('tstorer'):
            k = {'tloadr': 4, 'tloadrb': 1, 'tloadrh': 2, 'tstorer': 4, 'tstorerb': 1, 'tstorerh': 2}[op]; p = [x.strip() for x in a[1][1:-1].split(',')]; cyc = 2
            if p[0] == 'pc': ad = (pc + 4 & ~3) + int(p[1][1:], 0)
            else: ad = r[R[p[0]]] + (val(p[1]) if len(p) > 1 else 0)
            if op[1] == 'l': r[R[a[0]]] = s.ld(ad, k)
            else: s.st(ad, k, r[R[a[0]]])
        elif op == 'tmovs': r[R[a[0]]] = s.nz(val(a[1]))
        elif op == 'tmov': r[R[a[0]]] = r[R[a[1]]]
        elif op == 'tadds':
            if len(a) == 3: r[R[a[0]]] = s.add(r[R[a[1]]], val(a[2]))
            else: r[R[a[0]]] = s.add(r[R[a[0]]], val(a[1]))
        elif op == 'tsubs':
            if len(a) == 3: r[R[a[0]]] = s.sub(r[R[a[1]]], val(a[2]))
            else: r[R[a[0]]] = s.sub(r[R[a[0]]], val(a[1]))
        elif op == 'tadd':
            if a[0] == 'sp' and a[1][0] == '#': r[13] += val(a[1])
            elif len(a) == 3: r[R[a[0]]] = (r[R[a[1]]] if a[1] != 'pc' else pc + 4 & ~3) + val(a[2]) & M
            else: r[R[a[0]]] = r[R[a[0]]] + val(a[1]) & M
        elif op == 'tsub': r[13] -= val(a[1])
        elif op == 'tcmp': s.sub(r[R[a[0]]], val(a[1]))
        elif op in ('tshftls', 'tshftrs', 'tasrs'):
            src = r[R[a[1]]] if len(a) == 3 else r[R[a[0]]]; q = val(a[-1]) & 255
            if q:
                if op == 'tshftls': s.c = src >> 32 - q & 1 if q <= 32 else 0; v = src << q if q < 32 else 0
                elif op == 'tshftrs': s.c = src >> q - 1 & 1 if q <= 32 else 0; v = src >> q if q < 32 else 0
                else: x = src - (1 << 32) if src >> 31 else src; q = min(q, 31); s.c = x >> q - 1 & 1; v = x >> q
            else: v = src
            r[R[a[0]]] = s.nz(v)
        elif op in ('tands', 'tors', 'txors', 'tbclrs', 'tmuls', 'tnand'):
            d, q = r[R[a[0]]], r[R[a[1]]]
            v = {'tands': d & q, 'tors': d | q, 'txors': d ^ q, 'tbclrs': d & ~q, 'tmuls': d * q, 'tnand': d & q}[op] & M; s.nz(v)
            if op != 'tnand': r[R[a[0]]] = v                 # tnand is the Thumb TST: flags only
        elif op == 'tnegs': r[R[a[0]]] = s.sub(0, r[R[a[1]]])
        elif op == 'tmovns': r[R[a[0]]] = s.nz(~r[R[a[1]]] & M)
        elif op in ('tmrcs', 'tmrss'): r[R[a[0]]] = 0x13
        elif op in ('tnop', 'tmcsr', 'tmssr'): pass
        else: raise Exception('not emulated: %s %s at %x' % (op, a, pc))
        s.cycles += cyc; r[15] = nx
    def call(s, addr, regs=(), hooks={}, limit=200000):
        """runs a function until it returns; hooks: {runtime address: python function called instead of the code there}"""
        for i, v in enumerate(regs): s.r[i] = v & M
        END = 0x7ffffff0; s.r[14] = END | 1; s.r[15] = addr; c = s.count
        while s.r[15] != END:
            if s.r[15] in hooks: hooks[s.r[15]](s); s.r[15] = s.r[14] & ~1; continue
            s.step()
            if s.count - c > limit: raise Exception('runaway at %x' % s.r[15])
        return s.r[0]
