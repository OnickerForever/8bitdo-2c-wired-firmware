"""Quality of the tune by numbers, without listening: the real firmware runs in loopemu (main loop, interrupts, both motor timers), and the
signal it gives the motors is compared with the pulses that the voices asked for.
usage: python -I tools/quality.py <music.json> [housing: 1 small (default), 0 flat] [fetch cost, 210] [IRQ_EXTRA, 130]
       230 200 is a chip slower than the real one; it shows a weak spot in the polls before the controller does
Ear model: power in quarter Bark bands, spreading 27 dB/Bark down and 12 dB/Bark up, a sound is heard when it is less than 10 dB below the
spread rest and above the threshold in quiet; the loudest voice counts as 60 dB. Prints for every section: loudness, how often the
distortion (signal minus sum of the wanted pulses) can be heard, and how far above the masked threshold every part is.
Needs loopemu/bin (dotnet build loopemu -c Release -o loopemu/bin) and a backup of the flash as backup/flash.bin (settings and calibration)."""
import json, os, struct, subprocess, sys, tempfile
import numpy as np
from concurrent.futures import ThreadPoolExecutor
HERE = os.path.dirname(os.path.abspath(__file__)).replace('\\', '/'); R = os.path.dirname(HERE) + '/'; sys.path.insert(0, HERE); sys.path.insert(0, R + 'tc32')
import mkplayer as P
from asm import assemble
FS, OV, N, HOP, CPU, SEC = 40000, 8, 4096, 1024, 48e6, 3072
kind = int(sys.argv[2]) if len(sys.argv) > 2 else 1; FETCH, IRQ = (sys.argv[3:5] + ['210', '130'][len(sys.argv[3:5]):])
fr = np.fft.rfftfreq(N, 1 / FS); bark = lambda f: 13 * np.arctan(.00076 * f) + 3.5 * np.arctan((f / 7500) ** 2); zb = bark(np.maximum(fr, 1)); Z = np.arange(.5, 21, .25)
f_ = np.maximum(fr, 1.); H = np.ones_like(f_) if not kind else (f_ / 400) ** 2 / np.sqrt((1 - (f_ / 400) ** 2) ** 2 + (1.4 * f_ / 400) ** 2) / np.sqrt(1 + (f_ / 1500) ** 2)      # radiation of a small body times coil low-pass
W = np.array([np.abs(zb - z) <= .125 for z in Z], float); SPR = np.array([10 ** (np.where(z < Z, 27 * (z - Z), -12 * (z - Z)) / 10) for z in Z])
FZ = np.interp(Z, zb, fr); E0 = 10 ** ((3.64 * (FZ / 1000) ** -.8 - 6.5 * np.exp(-.6 * (FZ / 1000 - 3.3) ** 2) + 1e-3 * (FZ / 1000) ** 4) / 10)
win = np.hanning(N); K = H ** 2 * 2 / (win ** 2).sum() / N * 1e6 / .195
def spec(x): x = x - x.mean(); return np.array([W @ (np.abs(np.fft.rfft(x[k:k + N] * win)) ** 2 * K) for k in range(0, len(x) - N, HOP)])
def loud(P_): E = P_ @ SPR.T; return (((E / E0 + .5) ** .23 - .5 ** .23).clip(0)).sum(1) * .02 / .5 ** .23
def margin(S, M): return 10 * np.log10((np.maximum(S, 1e-12) / (M @ SPR.T * .1 + E0)).max(1))
def signal(t, w, T):                                               # sum of pulses (start, width in s), overlaps add up; exact area, then band-limited to 20 kHz
    n = int(T * FS) * OV; x = np.zeros(n + 2); g = 1 / FS / OV
    for e, s in ((t / g, 1.), ((t + w) / g, -1.)): e = np.clip(e, 0, n); k = np.minimum(e.astype(int), n); q = e - k; np.add.at(x, k, s * (1 - q)); np.add.at(x, k + 1, s * q)
    X = np.fft.rfft(np.cumsum(x)[:n]); return np.fft.irfft(X[:n // OV // 2 + 1], n // OV) / OV
DUMP = next((f for f in (R + 'backup/flash.bin', R + 'backup/flash_00000-80000.bin') if os.path.exists(f)), None)
def sticks():
    """readings of sticks and triggers at rest for the emulated ADC: twice the centres stored in the backup"""
    c = [x if x < 4096 else 2048 for x in struct.unpack_from('<4H', open(DUMP, 'rb').read(), 0x75000)]; return '%d,%d,7600,7600,%d,%d' % tuple(2 * x for x in c)
PARTS = ('tune', 'bass drum', 'lead', 'bass', 'guitar', 'arp', 'congas', 'noise')
def rotor(u, rest=.085, friction=.055, tm=65.):
    """speed of the right rotor, 1 = full, for the drive in every ms: torque = drive * (1 - speed) - friction. Measured: a steady drive turns it from 8-9 % on;
    friction in motion and the time constant are taken on the unfavourable side"""
    w = avg = 0.; out = np.zeros(len(u))
    for k, x in enumerate(u):
        avg += (x - avg) * .2; w = 0. if w <= 0 and avg < rest and x < .5 else max(0., w + (x * (1 - w) - friction) / tm); out[k] = w
    return out
def section(a):
    mu, k, tmp, sec, dat, A, L = a; ev = [[e[0] - k * SEC] + e[1:] for e in mu['events'] if k * SEC <= e[0] < (k + 1) * SEC]
    if not ev: return None
    if ev[0][0]: ev.insert(0, [0, 1, 0, 0, 1])
    f = '%s/s%02d' % (tmp, k); d = bytearray(dat); song = P.tables(dict(mu, events=ev))['song']; at = P.HDR + A['song'] - P.HI; d[at:at + len(song)] = song; open(f + '.dat', 'wb').write(d)      # the same code and tables, only the song is cut
    env = dict(os.environ, ADC=sticks(), NOISE='6', DRIFT_PPM=str(20 + 7 * k), IRQ_EXTRA=IRQ, EDGES=f + '.edg', WANTS='%x,%x' % (L['due'], L['drums']))
    o = subprocess.run(['dotnet', R + 'loopemu/bin/loopemu.dll', f + '.dat', tmp + '/full.tab', DUMP, '122b4', '1239c', str(sec), '1', FETCH, '150', '4', str(k + 1)], capture_output=True, text=True, env=env).stdout
    miss = int(o.split(' polls, ')[1].split()[0]); late = int(o.split('periods a second, ')[1].split()[0]); d = np.fromfile(f + '.edg', dtype=[('t', '<i8'), ('w', '<u4'), ('c', '<u4')]); t0 = d['t'][d['c'] < 2].min(); T = sec - .05
    t = (d['t'] - t0) / CPU; real = d['c'] < 2; y = [signal(t[d['c'] == c], (d['w'][d['c'] == c] & 0xffff) * 10 / CPU, T) for c in (1, 0)]; S = [signal(t[d['c'] == 2 + s], d['w'][d['c'] == 2 + s] / CPU, T) for s in (0, 1, 2, 3, 4, 5, 6, 7)]
    ref = sum(S); Pe = spec(y[0] + y[1] - ref); Pr = spec(ref); Ps = [spec(s) for s in S]; al = sum(Ps); nmr = margin(Pe, Pr); r = {}
    for n, s in zip(PARTS, Ps):
        act = s.sum(1) > 1e-3 * max(s.sum(1).max(), 1e-9)
        if act.sum() > 3 and s.max() > 1: r[n] = float(np.median(margin(s[act], (al - s + Pe)[act])))
    m = len(y[1]) // (FS // 1000); turns = rotor(y[1][:m * (FS // 1000)].reshape(m, -1).mean(1)); slow = np.convolve(y[1], np.ones(FS // 4) / (FS // 4), 'valid'); return dict(k=k, miss=miss, late=late, loud=loud(spec(y[0] + y[1])).mean(), tune=loud(Ps[0]).mean(), dist=100 * (nmr > 0).mean(), nmr=float(np.median(nmr)), left=100 * y[0].mean(), right=100 * y[1].mean(), top=100 * slow.max(), spin=100 * turns.mean(), rate=real.sum() / sec, parts=r)
def rate(mu, secs=range(16), sec=8, show=True):
    with tempfile.TemporaryDirectory() as tmp, ThreadPoolExecutor(8) as ex:
        img, _, A = P.build(mu, tmp + '/full.dat'); _, L = assemble(P.ISR, 0x1204, img); subprocess.run([sys.executable, '-I', R + 'loopemu/predecode.py', tmp + '/full.dat', tmp + '/full.tab'], check=True, capture_output=True)
        dat = open(tmp + '/full.dat', 'rb').read(); out = [x for x in ex.map(section, [(mu, k, tmp, sec, dat, A, L) for k in secs]) if x]
    for x in out if show else ():
        print('%2d: loudness %5.2f, tune %5.2f; distortion heard %2.0f %% (%+3.0f dB); drive left %4.1f, right %4.1f, at most %4.1f %%, rotor speed %4.1f %%; %4d periods/s, late %d, polls missed %d; %s' % (x['k'], x['loud'], x['tune'], x['dist'], x['nmr'], x['left'], x['right'], x['top'], x['spin'], x['rate'], x['late'], x['miss'], ', '.join('%s %+.0f' % q for q in x['parts'].items())))
    print('all: loudness %.2f, tune %.2f, distortion heard %.0f %%, drive of the right motor %.1f %%, its rotor at %.1f %% of full speed, polls missed %d' % (*(np.mean([x[q] for x in out]) for q in ('loud', 'tune', 'dist', 'right', 'spin')), sum(x['miss'] for x in out))); return out
if __name__ == '__main__':
    if not DUMP: sys.exit('Save the flash of your controller as backup/flash.bin first, see README.md.')
    rate(json.load(open(sys.argv[1])))
