"""Minimal Standard MIDI File reader and track overview.
usage: python music/midi.py <file.mid>
As a module: load(path) -> dict(ppq, tempos, tracks); every track has name, programs, notes [(t_ms, dur_ms, pitch, vel, ch)]"""
import sys, struct

def _vlq(d, i):
    v = 0
    while True:
        b = d[i]; i += 1; v = v << 7 | b & 0x7F
        if b < 0x80: return v, i

def load(path):
    d = open(path, 'rb').read()
    assert d[:4] == b'MThd'
    hl, fmt, nt, ppq = struct.unpack('>IHHH', d[4:14]); i = 8 + hl
    assert not ppq & 0x8000, 'SMPTE time base'
    raw, tempos = [], [(0, 500000)]
    while i < len(d):
        tag, ln = d[i:i + 4], struct.unpack('>I', d[i + 4:i + 8])[0]; j, end = i + 8, i + 8 + ln; i = end
        if tag != b'MTrk': continue
        t, run, name, prog, on, notes = 0, 0, '', {}, {}, []
        while j < end:
            dt, j = _vlq(d, j); t += dt; b = d[j]
            if b == 0xFF:
                ty = d[j + 1]; n, j = _vlq(d, j + 2); p = d[j:j + n]; j += n
                if ty == 3 and not name: name = p.decode('utf-8', 'replace').strip()
                if ty == 0x51: tempos.append((t, int.from_bytes(p, 'big')))
                if ty == 0x2F: break
                continue
            if b in (0xF0, 0xF7): n, j = _vlq(d, j + 1); j += n; continue
            if b & 0x80: run = b; j += 1
            k, ch = run & 0xF0, run & 0x0F
            if k in (0xC0, 0xD0):
                if k == 0xC0: prog[ch] = d[j]
                j += 1; continue
            x, y = d[j], d[j + 1]; j += 2
            if k == 0x90 and y: on.setdefault((ch, x), []).append((t, y))
            elif k in (0x80, 0x90) and on.get((ch, x)): s, v = on[(ch, x)].pop(0); notes.append((s, t, x, v, ch))
        raw.append((name, prog, sorted(notes)))
    tempos = sorted({t: u for t, u in tempos}.items())
    seg, ms = [], 0.0                       # (tick, ms at tick, us per quarter)
    for k, (t, u) in enumerate(tempos):
        if k: ms += (t - tempos[k - 1][0]) * tempos[k - 1][1] / ppq / 1000
        seg.append((t, ms, u))
    def at(t):
        s = [x for x in seg if x[0] <= t][-1]
        return s[1] + (t - s[0]) * s[2] / ppq / 1000
    tracks = [dict(name=n, programs=p, notes=[(at(s), at(e) - at(s), x, v, c) for s, e, x, v, c in no]) for n, p, no in raw]
    return dict(ppq=ppq, format=fmt, tempos=[(t, 6e7 / u) for t, u in tempos], tracks=tracks)

def overlap(notes):
    n = 0
    for a, b in zip(notes, notes[1:]):
        if b[0] < a[0] + a[1] - 1: n += 1
    return n

if __name__ == '__main__':
    m = load(sys.argv[1])
    print('ppq %d, tempo %s' % (m['ppq'], ', '.join('%.1f bpm @%d' % (b, t) for t, b in m['tempos'][:6])))
    for k, t in enumerate(m['tracks']):
        no = t['notes']
        if not no: print('%2d %-24s no notes' % (k, t['name'][:24])); continue
        p = [x[2] for x in no]
        print('%2d %-24s ch %s prog %s notes %4d pitch %d-%d time %.1f-%.1f s overlaps %d shortest %.0f ms' % (k, t['name'][:24],
              sorted({x[4] for x in no}), t['programs'], len(no), min(p), max(p), no[0][0] / 1000, max(x[0] + x[1] for x in no) / 1000, overlap(no), min(x[1] for x in no)))
