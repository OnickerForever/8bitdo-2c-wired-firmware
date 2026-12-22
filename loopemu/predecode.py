"""Translates a firmware image into a table for the fast emulator (Program.cs): op a b c imm per halfword.
usage: predecode.py <image.dat> <out.bin>"""
import sys, os, struct
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'tc32'))
from tc32dis import decode
R = {'r%d' % i: i for i in range(8)}; R.update(r8=8, r9=9, sl=10, fp=11, ip=12, sp=13, lr=14, pc=15)
CC = ['eq', 'ne', 'cs', 'cc', 'mi', 'pl', 'vs', 'vc', 'hi', 'ls', 'ge', 'lt', 'gt', 'le']
ALU = ['tands', 'tors', 'txors', 'tbclrs', 'tmuls', 'tnand', 'taddcs', 'tsubcs', 'tnegs', 'tmovns', 'tcmpn', 'trotrs']
def tr(img, a):
    try: n, t, info = decode(img, a)
    except Exception: return (0, 0, 0, 0, 0)
    t = t.split(';')[0].strip(); op, _, rest = t.partition(' '); x = []; d = 0; cur = ''
    for ch in rest:
        d += ch in '[{'; d -= ch in ']}'
        if ch == ',' and d == 0: x.append(cur.strip()); cur = ''
        else: cur += ch
    if cur.strip(): x.append(cur.strip())
    g = info.get('target'); imm = lambda s: int(s[1:], 0); reg = lambda s: R[s]
    if op == 'tjl': return (1, 0, 0, 0, g - a)
    if op == 'tj': return (2, 0, 0, 0, g - a)
    if op == 'tjex': return (3, reg(x[0]), 0, 0, 0)
    if op[:2] == 'tj' and op[2:] in CC: return (4, CC.index(op[2:]), 0, 0, g - a)
    if op in ('tpush', 'tpop', 'treti'):
        m = 0
        for r in x[0][1:-1].split(','): m |= 1 << R[r.strip()] if r.strip() else 0
        return ({'tpush': 5, 'tpop': 6, 'treti': 7}[op], m, 0, 0, 0)
    if op.startswith('tloadr') or op.startswith('tstorer'):
        size = 1 if op[-1] == 'b' else 2 if op[-1] == 'h' else 4
        if op.startswith('tloadrs'): return (0, 0, 0, 0, 0)
        p = [q.strip() for q in x[1][1:-1].split(',')]; ld = op[1] == 'l'; b = reg(p[0]); o = p[1] if len(p) > 1 else '#0'
        if o[0] == '#': return (8 if ld else 9, reg(x[0]), b, size, imm(o))
        return (10 if ld else 11, reg(x[0]), b, size, reg(o))
    if op == 'tloadm' or op == 'tstorem':
        m = 0
        for r in x[1][1:-1].split(','): m |= 1 << R[r.strip()] if r.strip() else 0
        return (12 if op == 'tloadm' else 13, reg(x[0].rstrip('!')), m, 0, 0)
    if op == 'tmovs': return (14, reg(x[0]), 0, 0, imm(x[1])) if x[1][0] == '#' else (0, 0, 0, 0, 0)
    if op == 'tmov': return (15, reg(x[0]), reg(x[1]), 0, 0)
    if op in ('tadds', 'tsubs'):
        k = 16 if op == 'tadds' else 18
        if len(x) == 2: x = [x[0], x[0], x[1]]
        return (k, reg(x[0]), reg(x[1]), 0, imm(x[2])) if x[2][0] == '#' else (k + 1, reg(x[0]), reg(x[1]), reg(x[2]), 0)
    if op == 'tadd':
        if len(x) == 2 and x[1][0] == '#': return (20, reg(x[0]), reg(x[0]), 0, imm(x[1]))
        if len(x) == 3: return (20, reg(x[0]), reg(x[1]), 0, imm(x[2]))
        return (21, reg(x[0]), reg(x[1]), 0, 0)
    if op == 'tsub': return (20, 13, 13, 0, -imm(x[1]))
    if op == 'tcmp': return (22, reg(x[0]), 0, 0, imm(x[1])) if x[1][0] == '#' else (23, reg(x[0]), reg(x[1]), 0, 0)
    if op in ('tshftls', 'tshftrs', 'tasrs'):
        k = {'tshftls': 24, 'tshftrs': 26, 'tasrs': 28}[op]
        return (k, reg(x[0]), reg(x[1]), 0, imm(x[2])) if len(x) == 3 else (k + 1, reg(x[0]), reg(x[1]), 0, 0)
    if op in ALU: return (40 + ALU.index(op), reg(x[0]), reg(x[1]), 0, 0)
    if op in ('tmcsr', 'tmrcs', 'tmssr', 'tmrss'): return ({'tmcsr': 30, 'tmrcs': 31, 'tmssr': 32, 'tmrss': 33}[op], reg(x[0]), 0, 0, 0)
    if op == 'tnop': return (34, 0, 0, 0, 0)
    return (0, 0, 0, 0, 0)
img = open(sys.argv[1], 'rb').read()[0x1c:] + b'\0' * 8; out = bytearray()
for a in range(0, len(img) - 12, 2): out += struct.pack('<5i', *tr(img, a))
open(sys.argv[2], 'wb').write(out); print(len(out) // 20, 'entries')
