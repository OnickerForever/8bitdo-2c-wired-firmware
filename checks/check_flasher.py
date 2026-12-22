"""Checks `flasher bootfix` without the controller: runs the real program on a model of the flash (--sim) and compares the result with an
expectation that is computed here, not by the flasher. Needs flasher/bin (dotnet build flasher -c Release -o flasher/bin) and the images
that build.py makes.
usage: python checks/check_flasher.py"""
import itertools, os, random, subprocess, sys, tempfile
R = os.path.dirname(os.path.dirname(os.path.abspath(__file__))).replace('\\', '/') + '/'; SIZE = 0x80000
IMG = {n: open(R + 'firmware/' + n + '.dat', 'rb').read() for n in ('2c_wired_v106', '2c_wired_v106_base', '2c_wired_v106_custom')}; STOCK, BASE, CUSTOM = IMG
rnd = random.Random(1); noise = bytes(rnd.getrandbits(8) for _ in range(SIZE)); base = bytearray(b'\xff' * SIZE)
for a, b in ((0, 0x6000), (0x3F000, 0x53000), (0x58000, 0x59000), (0x73000, 0x78000), (0x79000, 0x7A000)): base[a:b] = noise[a:b]      # everything that is not firmware has to survive
def payload(name):
    d = IMG[name]; assert int.from_bytes(d[4:8], 'little') == 0x6000 and len(d) == int.from_bytes(d[8:12], 'little') + 0x1C, name
    return d[0x1C:]
def top(*names): return 0x6000 + (max(len(payload(n)) for n in names) + 0xFFF & ~0xFFF)
def flash(name, end):                                              # flash that holds the image and is blank behind it
    p = payload(name); f = bytearray(base); f[0x6000:end] = p + b'\xff' * (end - 0x6000 - len(p)); return bytes(f)
def bootfix(d, tgt, before, dump, cur=None):
    fn, dn = d + '/flash.bin', d + '/dump.bin'; open(fn, 'wb').write(before); open(dn, 'wb').write(dump)
    r = subprocess.run([R + 'flasher/bin/flasher.exe', 'bootfix', R + 'firmware/' + tgt + '.dat', dn, '--sim=' + fn] + (['--current=' + R + 'firmware/' + cur + '.dat'] if cur else []), capture_output=True, text=True, timeout=50)
    return r.returncode, r.stdout.strip().splitlines()[-1].strip(), open(fn + '.after', 'rb').read()
bad = 0
with tempfile.TemporaryDirectory() as d:
    fresh = flash(STOCK, top(STOCK))                               # a controller with stock firmware; its dump is the backup for everything that follows
    for cur, tgt in [(None, CUSTOM)] + list(itertools.permutations(IMG, 2)):
        now = cur or STOCK; before = flash(now, top(now)); code, last, after = bootfix(d, tgt, before, fresh, cur); wrong = sum(a != b for a, b in zip(after, flash(tgt, top(now, tgt)))); bad += code != 0 or wrong != 0
        print('%-26s to %-26s exit %d, %d wrong bytes in the whole flash' % ((cur or 'stock, only the backup'), tgt, code, wrong))
    for at in (0x6100, 0x18123, 0x1E010):                          # one foreign byte in a sector that would be rewritten: nothing may be touched
        before = bytearray(flash(CUSTOM, top(CUSTOM))); before[at] ^= 4; code, last, after = bootfix(d, STOCK, bytes(before), fresh, CUSTOM); bad += code != 5 or after != bytes(before)
        print('foreign byte at 0x%X: exit %d, flash %s (%s)' % (at, code, 'untouched' if after == bytes(before) else 'CHANGED', last))
    half = bytearray(flash(STOCK, top(STOCK, CUSTOM))); want = flash(CUSTOM, top(CUSTOM)); half[0x6000:0xA000] = want[0x6000:0xA000]; half[0xA000:0xA800] = want[0xA000:0xA800]; half[0xA800:0xB000] = b'\xff' * 0x800      # power lost while 0xA000 was written
    code, last, after = bootfix(d, CUSTOM, bytes(half), fresh); print('interrupted, first backup: exit %d, flash %s' % (code, 'untouched' if after == bytes(half) else 'CHANGED')); bad += code != 5 or after != bytes(half)
    code, last, after = bootfix(d, CUSTOM, bytes(half), bytes(half)); wrong = sum(a != b for a, b in zip(after, want)); print('interrupted, flash saved again: exit %d, %d wrong bytes' % (code, wrong)); bad += code != 0 or wrong != 0
print('all right' if not bad else '%d FAILED' % bad); sys.exit(bad != 0)
