"""Arranges the full MIDI for the two motors (source/player.py plays the result).
usage: python music/arrange.py <file.mid> <song.json>
The left motor sings one line and nothing else, with all the drive it takes: 0 % of audible distortion in the masking model, any second
voice on it brings 60-80 %. Everything else is on the right motor: lead synth, bass, guitar, arpeggio, congas, noise drums, bass drum. All
parts stand where the source has them: vocals and lead at their pitch, bass an octave up (47-415 Hz are below what the motors radiate).
Left: riff in section 1, lead synth an octave down in sections 2 and 8, otherwise the vocals, guitar in section 15.
The vocals of the source are cut into strokes of one sixteenth. A second MIDI file of the song has the same line in sung notes of two
and four sixteenths, so two equal strokes that start on an eighth are joined to one note here.
Slots: 0 left; 1 bass drum; 2 lead, 3 bass, 4 guitar, 5 arpeggio, 6 congas, 7 noise."""
import sys, json, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from midi import load
TICK_MS = 60000 / 138 / 96; SIX = 24; SEC = 128 * SIX              # MIDI tick, sixteenth and section of 8 bars in ticks
CLK = 4.8e6; LEFT = .266                                           # mean drive of the left motor at the loudest point; its rotor starts to turn at .29
fr = lambda n: 440 * 2 ** ((n - 69) / 12)
def env(*pts):                                                     # (ms, 0..1) points -> 33 values 8.192 ms apart
    out = []
    for k in range(33):
        t = k * 8.192; a = [p for p in pts if p[0] <= t][-1]; b = [p for p in pts if p[0] > t]
        out.append(int(round(255 * (a[1] if not b else a[1] + (b[0][1] - a[1]) * (t - a[0]) / (b[0][0] - a[0])))))
    return out
PAIR = -1                                                          # tone of two pulses a period: louder at the same drive
NOISE_US = 120                                                     # noise: distance of the pulses 120 us + 0..spread
# name: mean drive, offset of the voice (us), glide (0 none, 1 from the connected note before, 2 drop from a fourth above), vibrato, noise spread (0, 107, 213, 427 us) or PAIR, envelope
INSTR = {
    'vox':     (LEFT, 0, 1, 1, PAIR, env((0, .6), (8, 1), (50, 1), (140, .93), (262, .9))),
    'synth':   (LEFT, 0, 0, 0, PAIR, env((0, 1), (50, .97), (160, .82), (262, .72))),
    'conga_l': (.200, 0, 2, 0, 0, env((0, 1), (25, .8), (70, .4), (130, .1), (170, 0))),
    'hat_l':   (.100, 0, 0, 0, 213, env((0, 1), (8, .4), (20, 0))),
    'snare_l': (.250, 0, 0, 0, 427, env((0, 1), (18, .8), (50, .35), (100, .1), (140, 0))),
    'crash_l': (.200, 0, 0, 0, 213, env((0, 1), (60, .7), (160, .35), (262, .1))),
    'lead':    (.032, 0, 0, 0, 0, env((0, 1), (40, .9), (110, .65), (262, .5))),
    'bass':    (.016, 170, 0, 0, 0, env((0, 1), (40, .9), (120, .65), (262, .5))),
    'guitar':  (.014, 340, 0, 0, 0, env((0, 1), (50, .8), (160, .55), (262, .4))),
    'arp':     (.045, 480, 0, 0, 0, env((0, 1), (262, 1))),
    'conga':   (.024, 90, 2, 0, 0, env((0, 1), (20, .7), (60, .25), (100, 0))),
    'clap':    (.170, 250, 0, 0, 427, env((0, 1), (12, .5), (26, .1), (34, 0))),
    'hat':     (.120, 250, 0, 0, 213, env((0, 1), (5, .5), (12, 0))),
    'crash':   (.060, 250, 0, 0, 213, env((0, 1), (30, .6), (100, .2), (180, 0))),
}
KICK = 17                                                          # length of the bass drum pulse in 0.2 ms: as audible as 10 ms, but the rotor comes to rest before the next beat
def tracks(m):
    q = lambda ms: int(round(ms / TICK_MS)); tr = {}
    for t in m['tracks']:
        if t['notes']: tr[t['name'].split(',')[0].split(':')[0]] = sorted((q(a), max(1, q(a + d) - q(a)), p, v) for a, d, p, v, _ in t['notes'])
    return tr
def line(notes, pick=max):
    """one line of a track: at every onset the note chosen by pick; [tick, length, pitch], no note longer than the way to the next"""
    on = {}
    for t, d, p, v in notes: on.setdefault(t, []).append((p, d))
    out = []
    for t in sorted(on): p = pick([x[0] for x in on[t]]); out.append([t, max(d for x, d in on[t] if x == p), p])
    for x, y in zip(out, out[1:]): x[1] = min(x[1], y[0] - x[0])
    return out
def sung(s):
    out = []; k = 0
    while k < len(s):
        t, d, p = s[k]
        if k + 1 < len(s) and s[k + 1][2] == p and t % (2 * SIX) == 0 and s[k + 1][0] - t in (SIX, 3 * SIX): out.append([t, s[k + 1][0] - t + SIX, p]); k += 2
        else: out.append([t, d, p]); k += 1
    return out
def breath(s):
    """the last note of every phrase of two bars ends 80 ms early: a singer breathes there, and a rotor that something has pushed comes to rest"""
    PH = 32 * SIX; return [[t, d - 18 if t + d >= (t // PH + 1) * PH and d >= 2 * SIX else d, p] for t, d, p in s]
middle = lambda c: sorted(c)[len(c) // 2]
def arrange(m):
    """[(tick, slot, instrument, pitch, length in ticks)]; bass drum: (tick, 1, None, level 0..240, length in 0.2 ms)"""
    tr = tracks(m); ev = []; sec = lambda *k: (lambda t: t // SEC in k); riff, lead, bass = line(tr['Synth2']), line(tr['Synth1']), line(tr['Bass'])
    def add(slot, ins, ln, shift=0, keep=lambda t: True):
        ln = [x for x in ln if keep(x[0])]
        for k, (t, d, p) in enumerate(ln):
            if k + 1 < len(ln) and ln[k + 1][0] <= t + d and (ln[k + 1][2] == p or not INSTR[ins][2]): d = max(3, ln[k + 1][0] - t - 3)      # repeated notes stay apart, a gliding line is connected
            ev.append((t, slot, ins, p + shift, d))
    add(0, 'synth', riff, 12, sec(1)); add(0, 'synth', lead, -12, sec(2, 8)); add(0, 'vox', breath(sung(line(tr['Vocals'])))); add(0, 'synth', line(tr['Guitar'], middle), 12, sec(15))
    add(2, 'lead', lead); add(2, 'lead', riff, 24, sec(1))
    add(3, 'bass', riff, 0, sec(1)); add(3, 'bass', riff, 12, lambda t: t // SEC not in (1, 6, 7)); add(3, 'bass', bass, 12, sec(6, 7))
    add(4, 'guitar', line(tr['Guitar'], middle), 0, lambda t: t // SEC != 15); add(4, 'guitar', line(tr['Guitar'], min), 12, sec(15))
    add(5, 'arp', [[t, 4, p] for t, d, p in line(tr['Arp'])])
    hit = {}
    for t, d, p, v in tr['Drums']: hit.setdefault(t, set()).add(p)
    for nm in ('Perc1', 'Perc2'):
        for t, d, p, v in tr[nm]: hit.setdefault(t, set()).add(1000)
    CONGA = {60: 69, 61: 66, 63: 63, 64: 58}; sings = {t // SEC for t, d, p in line(tr['Vocals'])}      # next to the vocals congas and hats cannot be heard, they would only drive the rotor
    for t, ps in sorted(hit.items()):
        c = next((x for x in CONGA if x in ps), None); clap = bool(ps & {39, 1000}); hat = bool(ps & {42, 46, 69}) and t // SEC not in sings
        if t // SEC in sings and t // SEC not in (7, 13): c = None
        if ps & {35, 36}: ev.append((t, 1, None, 240, KICK))
        n = 'crash' if 49 in ps and t % (SEC // 2) == 0 else 'clap' if clap else 'hat' if hat else None
        if n: ev.append((t, 7, n, None, {'crash': 40, 'clap': 9, 'hat': 4}[n]))
        if c and not clap: ev.append((t, 6, 'conga', CONGA[c], 20))
        if t < SEC:                                                # the drums alone: the left motor plays them too
            x = ('crash_l', None, 60) if 49 in ps else ('snare_l', None, 30) if clap else ('conga_l', CONGA[c], 36) if c else ('hat_l', None, 5) if hat else None
            if x: ev.append((t, 0, *x))
    return sorted(ev, key=lambda e: (e[0], {1: -1}.get(e[1], e[1])))
def export(ev):
    names = list(INSTR); keys = sorted({e[3] for e in ev if e[1] != 1 and e[3] is not None}); per = [int(round(CLK / fr(n) * 4096)) for n in keys] + [int(round(NOISE_US * CLK / 1e6 * 4096))]; out = []
    for t, s, i, p, d in ev:
        if s == 1: out.append([t, 1, 0, p, d])
        else: out.append([t, s, names.index(i), len(keys) if p is None else keys.index(p), d]); assert 1 <= d <= 255, (t, i, d)
    ins = []
    for n, (drive, off, gl, vib, spread, e) in INSTR.items():
        k = 255 if spread == PAIR else round(spread * CLK / 1e6 / 16) - 1 if spread else 0; assert k in (0, 31, 63, 127, 255); mean = (NOISE_US + spread / 2) / NOISE_US if spread > 0 else 1
        ins.append(dict(name=n, level=round(65536 * drive * mean), glide=gl, offset=round(off * CLK / 1e6 / 16), vibrato=vib, noise=k, env=e))
    return dict(engine='edge', tick_ms=TICK_MS, pitches=keys + ['noise'], periods=per, instruments=ins, events=out)
if __name__ == '__main__':
    mu = export(arrange(load(sys.argv[1]))); json.dump(mu, open(sys.argv[2], 'w')); ev = mu['events']
    print('%d records: %s; pitches %d-%d; %.1f s' % (len(ev), ' '.join('%s %d' % (n, sum(e[1] == v for e in ev)) for v, n in enumerate(('tune', 'bass drum', 'lead', 'bass', 'guitar', 'arp', 'congas', 'noise'))), mu['pitches'][0], mu['pitches'][-2], max(e[0] + (0 if e[1] == 1 else e[4]) for e in ev) * TICK_MS / 1000))
