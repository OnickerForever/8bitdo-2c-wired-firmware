"""Compares the encodings chosen by asm.py with the ones the stock compiler uses.
usage: enccheck.py <stock image.dat> <patched image.dat> <start-end hex> [...]
asm.py finds an instruction word by brute force through the disassembler; if two words print the same text it may pick one the
real CPU does not treat that way. Every instruction form in the patch must also occur in the stock code with the same fixed bits."""
import sys, re, os, struct
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from tc32dis import decode, load
ALL = {}
def _all():
    buf = bytearray(0x400)
    for w in range(0x10000):
        struct.pack_into('<H', buf, 0x100, w)
        try: n, t, i = decode(bytes(buf), 0x100)
        except Exception: continue
        if n == 2: ALL.setdefault(t.split(';')[0].strip(), []).append(w)
def check(stock, new, ranges):
    """{text: (used word, all words, words that the stock code uses)} for ambiguous instructions of the patch, and the list of
    those whose word the stock compiler never uses although it uses another one, or uses none at all"""
    if not ALL: _all()
    S = {struct.unpack_from('<H', stock, a)[0] for a in range(0, struct.unpack_from('<I', stock, 0x18)[0] - 2, 2)}; amb = {}
    for lo, hi in ranges:
        a = lo
        while a < hi:
            n, t, i = decode(new, a); w = struct.unpack_from('<H', new, a)[0]; t = t.split(';')[0].strip()
            if n == 2 and not t.startswith('.hword') and 'pc, ' not in t and i.get('target') is None and len(ALL.get(t, [])) > 1: amb[t] = (w, ALL[t], [x for x in ALL[t] if x in S])
            a += n
    return amb, [t for t, (w, c, st) in amb.items() if w not in st]
if __name__ == '__main__':
    amb, bad = check(load(sys.argv[1]), load(sys.argv[2]), [[int(x, 16) for x in r.split('-')] for r in sys.argv[3:]])
    print('instructions of the patch with more than one encoding:' + ('' if amb else ' none'))
    for t, (w, c, st) in sorted(amb.items()): print('  %-24s used %04x; stock code uses %s%s' % (t, w, ' '.join('%04x' % x for x in st) or 'none', '   <-- WRONG' if t in bad else ''))
    sys.exit(1 if bad else 0)
