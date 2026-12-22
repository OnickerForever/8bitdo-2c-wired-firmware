"""Runs the player firmware in the TC32 emulator and compares it with an independent integer model of what it must do.
usage: checkplayer.py <image.dat> <music.json> unit | song <from_s> <to_s>"""
import sys, os, json, struct, random
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'tc32')); sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from emu import Machine
import mkplayer as P
M32 = 0xffffffff; s32 = lambda x: (x & M32) - (1 << 32) if x & 0x80000000 else x & M32
b = open(sys.argv[1], 'rb').read(); img = b[P.HDR:]; FILL = P.call_target(img, 0x4504); mu = json.load(open(sys.argv[2])); T = P.tables(mu); TICK = int(round(mu['tick_ms'] * 16000)); INS = mu['instruments']
class Rig:
    """the chip around the code: timer, PWM and interrupt registers, hardware division, stock rumble task"""
    def __init__(s):
        m = s.m = Machine(img); s.t = 0x10000000; s.io = {0x800780: 0x30, 0x800782: 23, 0x8007b0: 0, 0x8007b1: 0, 0x800640: 0x10, 0x800641: 0x02, 0x800643: 1, 0x800648: 0, 0x800649: 0, 0x80064a: 0, 0x80064b: 0}
        for a in (0x8007a4, 0x8007a8): s.set32(a, 0x27100000)
        def rd(a, k):
            if a == 0x800740: return s.t & M32
            return int.from_bytes(bytes(s.io.get(a + i, 0) for i in range(k)), 'little')
        def wr(a, k, v):
            if a == 0x8007b1: s.io[a] &= ~v; return      # write 1 to clear
            for i in range(k): s.io[a + i] = v >> 8 * i & 255
        m.io_r, m.io_w = rd, wr; s.rumble = 0; s.fills = 0
        s.hooks = {0x9ADC + P.HI: lambda mm: setattr(s, 'rumble', s.rumble + 1), FILL + P.HI: lambda mm: setattr(s, 'fills', s.fills + 1)}      # the filler keeps all registers (base image)
        s.tick_at = P.call_target(img, 0x24B6) + P.HI
        for a in range(0x842FB0, 0x843CFC, 4): m.st(a, 4, 0)      # the boot code clears .bss
        for a in range(0x843CFC, 0x844000, 4): m.st(a, 4, random.getrandbits(32))
    def set32(s, a, v):
        for i in range(4): s.io[a + i] = v >> 8 * i & 255
    def get32(s, a): return int.from_bytes(bytes(s.io[a + i] for i in range(4)), 'little')
    def tick(s):
        c = s.m.cycles; s.m.r[13] = 0x843F80; keep = [random.getrandbits(32) for _ in range(4)]; s.m.r[4:8] = keep
        s.m.call(s.tick_at, (), s.hooks); assert s.m.r[4:8] == keep and s.m.r[13] == 0x843F80, 'registers not kept'; return s.m.cycles - c
    def irq(s, bits):
        s.io[0x8007b1] = bits; s.m.r[13] = 0x843130; c = s.m.cycles; s.m.call(0x10); assert s.m.r[13] == 0x843130 and s.io[0x8007b1] == 0 and s.get32(0x800648) == 0x4000; return s.m.cycles - c
    def buttons(s, v): s.m.st(0x843438, 4, v)
class Motor:
    """one motor as the handler must drive it"""
    def __init__(s, slots, head): s.slots, s.head = slots, head; s.v = {k: [0, 1 << 30, 0, 0] for k in slots}; s.T = s.rest = s.push = 0      # voice: next pulse, period, width, noise mask
    def period(s):
        on = s.rest + s.push; s.push = 0; dt = P.MAXF << 12
        for v in s.v.values():
            d = s32(v[0] - s.T)
            if d < P.GUARD << 12:
                if v[3] >> 31: second = v[0] & 1; on += v[3] & 0x7fffffff if second else v[2]; d = max(d, 0) + v[1] - (v[1] >> 1) & ~1 | 1 - second      # pair of pulses, half a period apart
                else: on += v[2]; d = max(d, 0) + v[1] + ((s.T * 0x19660d & M32) >> 8 & v[3])
                v[0] = s.T + d & M32
            dt = min(dt, d)
        n = dt >> 12; n = P.PIECE if n == P.MAXF else n; c = min(on, n); s.rest = on - c; s.T = s.T + (n << 12) & M32; return n << 16 | c
    def load(s, m):
        for k, v in s.v.items():
            for i in range(4): m.st(P.VS + 16 * k + 4 * i, 4, v[i])
        for i, x in enumerate((s.T, s.rest, s.push)): m.st(P.VS + 16 * s.head + 4 * i, 4, x)
    def same(s, m, what=''):
        for k, v in s.v.items(): got = [m.ld(P.VS + 16 * k + 4 * i, 4) for i in range(4)]; assert got == v, (what, 'voice', k, got, v)
        got = [m.ld(P.VS + 16 * s.head + 4 * i, 4) for i in range(3)]; assert got == [s.T, s.rest, s.push], (what, 'motor', got, [s.T, s.rest, s.push])
def motors(): return Motor((0,), 1), Motor((2, 3, 4, 5, 6, 7), 8)
REG = (0x8007a8, 0x8007a4)
def unit():
    r = Rig(); m = r.m; rnd = random.Random(5); worst = [0, 0, 0]; tot = [0, 0, 0]; num = [0, 0, 0]
    for case in range(150):
        mo = motors()
        for s in mo:
            s.T = rnd.getrandbits(20) << 12; s.rest = rnd.choice((0, 0, 5, 900, 60000)); s.push = rnd.choice((0, 0, 0, 28800))
            for k in s.v:
                per = int(P.CLK / rnd.choice((62, 156, 440, 1245, 1760)) * rnd.uniform(.9, 1.1) * 4096); w = int((per >> 12) * rnd.choice((.012, .03, .25))); nx = s.T + rnd.choice((rnd.randrange(per), rnd.randrange(per), -5000, 0, 100, 95 << 12, 97 << 12)) & M32
                s.v[k] = rnd.choice(([nx, per, w, 0], [nx, per, w, 0], [nx, per, w, 0], [nx, 1 << 30, 0, 0], [nx, 576 << 12, 130, 127 << 16], [nx, per, w - w // 4, 1 << 31 | w // 4]))
            s.load(m)
        for _ in range(25):
            regs = [rnd.getrandbits(32) for _ in range(13)]; m.r[:13] = regs; bits = rnd.choice((0x80, 0x40, 0xC0)); before = [r.get32(a) for a in REG]; c = r.irq(bits); assert m.r[:13] == regs, 'registers'
            want = [s.period() if bits & q else x for s, q, x in zip(mo, (0x80, 0x40), before)]; got = [r.get32(a) for a in REG]; assert got == want, (case, [hex(x) for x in got], [hex(x) for x in want])
            for s in mo: s.same(m)
            i = {0x80: 0, 0x40: 1, 0xC0: 2}[bits]; worst[i] = max(worst[i], c); tot[i] += c; num[i] += 1
    print('interrupt: %d random periods equal to the model, registers kept; cycles on average/at most: left %d/%d, right %d/%d, both %d/%d; a pulse start is never closer than %d' % (sum(num), tot[0] / num[0], worst[0], tot[1] / num[1], worst[1], tot[2] / num[2], worst[2], P.GUARD * 48000000 // P.CLK))
    seen = []
    def stock(mm): seen.append(1); mm.r[8:13] = [1, 2, 3, 4, 5]; mm.r[0] = 9
    for st in (0, 0x3f):
        seen.clear(); regs = [rnd.getrandbits(32) for _ in range(13)]; m.r[:13] = regs; m.r[13] = 0x843130; r.io[0x8007b1] = st; m.call(0x10, (), {0x220: stock}); assert seen and m.r[:13] == regs
    print('other interrupts reach the stock handler, registers kept')
    def work(irq, seed):                                  # interrupts at random instructions must not disturb the main loop
        r = Rig(); m = r.m; rr = random.Random(seed); r.buttons(0); r.tick(); r.buttons(9)
        while not m.ld(P.SEQ, 4): r.tick(); r.t += 16000
        r.buttons(0); count = [0]; plain = m.step
        def step():
            if irq and rr.random() < .01 and m.r[15] < 0x7ffffff0:
                sv = (m.r[13], m.r[14], m.n, m.z, m.c, m.v, m.r[15]); m.r[13] = 0x843130; m.r[14] = sv[6]; m.r[15] = 0x10; r.io[0x8007b1] = rr.choice((0x40, 0x80, 0xC0)); count[0] += 1
                while m.r[15] != sv[6] or m.r[13] != 0x843130: plain()
                m.r[13], m.r[14], m.n, m.z, m.c, m.v = sv[:6]; w = r.get32(0x8007a4), r.get32(0x8007a8); assert all(x & 0xffff <= x >> 16 <= P.MAXF and x >> 16 >= P.GUARD for x in w), [hex(x) for x in w]
            plain()
        m.step = step
        for _ in range(500): r.tick(); r.t += 21000
        ram = bytes(m.ram[P.TS - 0x840000:P.RAM_END - 0x840000]); o = P.SEQ + 16 - P.TS; return ram[:o] + ram[o + 4:], [m.ld(P.VS + 16 * v + i, 4) for v in P.SLOTS for i in (4, 8, 12)], count[0]
    a, b2 = work(False, 1), work(True, 1); assert a[:2] == b2[:2], 'interrupts disturb the main loop'; print('%d interrupts at random instructions: nothing disturbed, every period valid' % b2[2])
    r = Rig(); m = r.m; ptr = lambda: m.ld(P.SEQ, 4); ms = lambda k: setattr(r, 't', r.t + k * 16000)
    stockregs = dict(r.io); r.tick(); assert r.rumble == 1 and ptr() == 0
    for mask, sec, on in ((1, 1500, 0), (8, 1500, 0), (9, 900, 0), (9, 1100, 1)):
        r.buttons(0); r.tick(); r.buttons(mask | 0x200)
        for _ in range(sec // 2): r.tick(); ms(2)
        assert bool(ptr()) == bool(on), (mask, sec, ptr())
    assert r.get32(0x8007a4) == r.get32(0x8007a8) == 480 << 16 and r.io[0x800782] == 9 and r.io[0x8007b0] == 0xC0 and r.io[0x800641] == 0x42 and r.io[0x800640] == 0x10 and r.io[0x800780] == 0x30
    for _ in range(1500): r.tick(); ms(2)
    assert ptr(), 'holding the buttons longer must not toggle again'
    n = r.rumble; r.buttons(0); r.tick(); r.buttons(9)
    for _ in range(600): r.tick(); ms(2)
    assert ptr() == 0 and r.rumble > n; bad = {hex(a): (v, r.io[a]) for a, v in stockregs.items() if r.io[a] != v and a < 0x800648 or r.io[a] != v and a > 0x80064b}; assert not bad, bad
    print('buttons: one second of - and + starts, again stops; every register is back to its stock value after the stop')
    got = []
    def packet(l, v):
        for i, x in enumerate((0, 8, 0, l, v, 0, 0, 0)): m.st(0x843E80 + i, 1, x)
        m.r[13] = 0x843F80; m.call(0x8AF4 + P.HI, (0x843E80, 8), {0x9AA4 + P.HI: lambda mm: got.append(tuple(mm.r[:3]))})
    m.st(0x842E38, 1, 0)
    for _ in range(300): q = (rnd.randrange(256), rnd.randrange(256)); got.clear(); packet(*q); assert got == [(q[0], q[1], 0)], (q, got)
    for q in ((0xA5, 0x5A), (0, 0), (0x5A, 0xA5), (0xFF, 2)): got.clear(); packet(*q); assert got == [(*q, 0)]
    def opened(l, v): packet(0xA5, 0x5A); packet(0x5A, 0xA5); assert m.ld(P.SEQ + 21, 1) == 2; got.clear(); packet(l, v); assert m.ld(P.SEQ + 21, 1) == 0, 'the service mode must close after one packet'
    def passes(*q): got.clear(); packet(*q); assert got == [(*q, 0)], (q, got)
    assert ptr() == 0; opened(0xFF, 2); assert not got and ptr(); first = ptr(); r.tick(); now = ptr(); assert now != first
    for q in ((0xFF, 224), (0xFF, 2), (0xFF, 0), (50, 60)): passes(*q); assert ptr() == now, 'the rumble of a game must not start, restart or stop the tune'
    opened(0xFF, 2); assert not got and ptr() == first, 'a second start begins again'
    opened(0xFF, 0); assert not got and ptr() == 0; passes(50, 60); opened(10, 20); assert got == [(10, 20, 0)] and ptr() == 0; passes(0xFF, 2); assert ptr() == 0
    print('rumble: 300 random packets pass unchanged; the service mode takes one command, starts or stops the song, closes itself, and the next rumble reaches the motors')
    for at in P.TASKS:                                    # the new steps in front of the 100 ms tasks: report filler, then the task, arguments and result kept
        seq = []; st = P.call_target(img, at); task = P.call_target(img, st + 6); S = P.call_target(img, st + 2); m.r[13] = 0x843F80
        def filler(mm): seq.append('S')
        def job(mm): seq.append(mm.r[0]); mm.r[0] = 4321
        assert m.call(st + P.HI, (1234,), {S + P.HI: filler, task + P.HI: job}) == 4321 and seq == ['S', 1234] and m.r[13] == 0x843F80
    print('100 ms tasks: all %d are called with a report filler in front' % len(P.TASKS))
    for at in P.SCAN_NAPS:                                # pauses of the button scan: filler, then the same sleep_us(20)
        seq = []; st = P.call_target(img, at); m.r[13] = 0x843F80; m.call(st + P.HI, (20,), {FILL + P.HI: lambda mm: seq.append('S'), 0xFD4: lambda mm: seq.append(mm.r[0])}); assert seq == ['S', 20] and m.r[13] == 0x843F80, seq
    for at, fn, want in ((0x72C2, 0x67EC, ['job', 'S']), (0x72AE, 0x6CE8, ['S', 'job']), (0x72B8, 0x6D0C, ['S', 'job', 'S'])):
        seq = []; m.r[13] = 0x843F80; args = []
        def job(mm): seq.append('job'); args.append(tuple(mm.r[:3]))
        m.call(P.call_target(img, at) + P.HI, (11, 22, 33), {FILL + P.HI: lambda mm: seq.append('S'), fn + P.HI: job}); assert seq == want and args == [(11, 22, 33)] and m.r[13] == 0x843F80, (hex(at), seq, args)
    for playing, thr in ((0, 0x2800), (0x19000, P.EARLY51)):              # sticks: early filling only while the tune plays
        got = []; m.st(P.SEQ, 4, playing); m.r[13] = 0x843F80; keep = [rnd.getrandbits(32) for _ in range(8)]
        def sc(mm):                                          # the body of S: report the threshold, then return like S does
            got.append(mm.r[7]); sp = mm.r[13]
            for i in range(8): mm.r[i] = mm.ld(sp + 4 * i, 4)
            mm.r[14] = mm.ld(sp + 32, 4); mm.r[13] = sp + 36
        m.call(P.call_target(img, 0x4500) + P.HI, keep, {P.SC + P.HI: sc, 0x51F4 + P.HI: lambda mm: got.append(list(mm.r[:8]))}); assert got == [thr, keep], (got, thr, keep)
    m.st(P.SEQ, 4, 0)
    print('button scan: the filler runs in all %d pauses, the pauses stay 20 us long' % len(P.SCAN_NAPS))
def song(t0, t1):
    r = Rig(); m = r.m; r.buttons(0); r.tick(); r.buttons(9)
    while not m.ld(P.SEQ, 4): r.tick(); r.t += 16000
    r.buttons(0); base = r.t - 16000; rnd = random.Random(int(t0 * 10)); sg = T['song']; recs = []; t = 0
    for i in range(0, len(sg), 4):
        recs.append((t, *sg[i + 1:i + 4])); t += sg[i]
        if recs[-1][1] == 255 and recs[-1][2] == 1: break
    want = [(e[0], e[1] | e[2] << 3, e[3], e[4]) for e in sorted(mu['events'], key=lambda e: e[0])]; assert [q for q in recs if q[1] != 255] == want, 'song table differs from the arrangement'
    i = next(k for k, q in enumerate(recs) if q[0] * TICK >= t0 * 16e6); first = P.HI + img.find(sg[:64], 0x12400); mo = L, R = motors()
    for s in mo: s.load(m)
    for a in range(P.TS, P.SEQ, 4): m.st(a, 4, 0)
    m.st(P.SEQ, 4, first + 4 * i); r.t = base + recs[i][0] * TICK; m.st(P.SEQ + 4, 4, r.t & M32); drum = r.t - (1 << 30); m.st(P.SEQ + 12, 4, drum & M32); drum -= base
    V = {k: dict(on=0, len=0, per=0, z=None) for k in P.SLOTS}; flag = m.ld(P.SEQ + 22, 1); tw = m.ld(P.SEQ + 28, 4) - (base & M32); wave = [0., 0.]; ends = [r.t * 3, r.t * 3]; refreshed = late = worst = wi = tot = n = notes = periods = 0; on = [0, 0]; span = [0, 0]; hot = [0., 0.]; slow = [0., 0.]
    voice = lambda k: (R if k else L).v[k]
    while recs[i][0] * TICK < t1 * 16e6 - 2e5 and not (recs[i][1] == 255 and recs[i][2] == 1 and r.t - base >= recs[i][0] * TICK):
        now = r.t - base; c = r.tick(); worst = max(worst, c); tot += c; n += 1; org = R.T + P.AHEAD
        while now - recs[i][0] * TICK >= 0:
            if recs[i][1] == 255 and recs[i][2] == 1: break
            q = recs[i]; i += 1; late = max(late, now - q[0] * TICK); flag = 1
            if q[1] == 255: continue
            k, z = q[1] & 7, INS[q[1] >> 3]
            if k == 1: R.push = q[2] * q[3] * 4; drum = now; continue
            per = mu['periods'][q[2]]; V[k].update(on=q[0] * TICK, len=q[3] * TICK, per=per, z=z); v = voice(k); notes += 1
            if z['glide'] == 1 and v[2]: continue
            v[1] = per - (per >> 2) if z['glide'] == 2 else per; v[0] = (org + (z['offset'] << 16) if k else L.T) & M32
        if flag or (now - tw & M32) >= 32000:
            flag = 0; tw = now; refreshed += 1; duck = min(128, 32 + ((now - drum & M32) >> 14))
            for k, x in V.items():
                v = voice(k); age = now - x['on']
                if not x['len'] or age >= x['len']: x['len'] = 0; v[1:] = [1 << 30, 0, 0]; continue
                z = x['z']; want_ = x['per']
                if z['vibrato'] and age >= P.VIB: u = (age + (age >> 1)) >> 14 & 255; u = 255 - u if u >= 128 else u; want_ += (u - 64) * (want_ >> 13)
                d = want_ - v[1]; v[1] += (d >> 2) or d
                j = age >> 17; e = z['env']; a = e[32] if j >= 32 else (e[j] * 32 + (e[j + 1] - e[j]) * (age >> 12 & 31)) >> 5; dr = a * z['level'] >> 8
                if k not in (0, 7): dr = dr * duck >> 7
                w = dr * (v[1] >> 12) >> 16; v[2:] = [w - (w >> 2), 1 << 31 | w >> 2] if z['noise'] == 255 else [w, z['noise'] << 16]; assert dr * (v[1] >> 12) < 1 << 32 and a * z['level'] < 1 << 32
        for s in mo: s.same(m, 'after tick at %.3f s' % (now / 16e6))
        r.t += int(16 * rnd.choice((1310, 1360, 1390, 1430, 1480, 1720)))
        while min(ends) < r.t * 3:                         # PWM periods that end before the next pass; time in cycles of 48 MHz
            k = ends.index(min(ends)); got = r.irq((0x80, 0x40)[k]); wi = max(wi, got); w = r.get32(REG[k]); x = mo[k].period(); assert w == x, ('period', k, hex(w), hex(x)); periods += 1
            ends[k] += (w >> 16) * 10; on[k] += w & 0xffff; span[k] += w >> 16; y = (w & 0xffff) / (w >> 16); g = 1 - 2.718281828 ** (-(w >> 16) / P.CLK / .1); slow[k] += (y - slow[k]) * g; hot[k] = max(hot[k], slow[k])
    if recs[i][1] == 255 and recs[i][2] == 1:              # the end record switches everything off by itself
        n0 = r.rumble; r.tick(); r.tick(); assert m.ld(P.SEQ, 4) == 0 and r.get32(0x8007a4) == r.get32(0x8007a8) == 0x27100000 and r.io[0x800782] == 23 and r.io[0x800641] == 2 and r.io[0x8007b0] == 0 and r.rumble > n0; print('the end of the song stops the player and gives the motors back to the rumble task')
    print('song %.0f-%.0f s: %d passes, %d notes, %d refreshes and %d PWM periods identical to the model; events at most %.2f ms late; mean drive %.1f %% left, %.1f %% right, at most over 0.1 s %.1f %% and %.1f %%; tick %.0f cycles on average, %d at most, interrupt %d at most, %.1f %% of the time' % (t0, t1, n, notes, refreshed, periods, late / 16000, 100 * on[0] / span[0], 100 * on[1] / span[1], 100 * hot[0], 100 * hot[1], tot / n, worst, wi, 100 * periods * 230 / (span[0] * 10)))
if __name__ == '__main__':
    if sys.argv[3] == 'unit': unit()
    else: song(float(sys.argv[4]), float(sys.argv[5]))
