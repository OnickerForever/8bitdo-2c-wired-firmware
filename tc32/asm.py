"""Search-based TC32 assembler: every 16-bit instruction is found by brute force through tc32dis.decode,
so each emitted encoding disassembles back to exactly the requested text.

Source syntax (one item per line, ';' starts a comment):
  label:
  tjl <label|0xaddr>                  32-bit call (tc32asm.tjl)
  tloadr rX, =<0xvalue|label>         literal-pool load; pool is placed after the code (4-byte aligned)
  .word <0xvalue>
  .align 4
  any other text exactly as tc32dis prints it, with <label> allowed where an address is printed
Usage as module: assemble(src, base, img) -> bytes."""
import sys, os, re, struct
sys.path.insert(0, os.path.dirname(__file__))
from tc32dis import decode
from tc32asm import tjl as enc_tjl

_cands = None


def _table():
    global _cands
    if _cands is None:
        found = {}                                 # published only when complete: other threads may be waiting for it
        buf = bytearray(0x40000)
        for w in range(0x10000):
            struct.pack_into('<H', buf, 0x100, w)
            try:
                n, t, info = decode(bytes(buf), 0x100)
            except Exception:
                continue
            if n != 2:
                continue
            found.setdefault(t.split()[0], []).append(w)
        _cands = found
    return _cands


def _norm(t):
    t = t.split(';')[0].strip()
    t = re.sub(r'\s+', ' ', t)
    return t.replace(', ', ',').lower()


def _find(text, at, img, lit_addr=None):
    mn = text.split()[0]
    for w in _table().get(mn, []):
        buf = bytearray(img)
        struct.pack_into('<H', buf, at, w)
        n, t, info = decode(bytes(buf), at)
        if lit_addr is not None:
            if t.startswith(text.split(',')[0] + ', [pc') and ('@%x' % lit_addr) in t:
                return w
        elif _norm(t) == _norm(text):              # several words may print the same text: enccheck.py compares with stock code
            return w
    raise ValueError('cannot encode %r at 0x%x' % (text, at))


def assemble(src, base, img):
    lines = [l.split(';')[0].strip() for l in src.split('\n')]
    lines = [l for l in lines if l]
    # pass 1: sizes and labels
    labels, pc, lits = {}, base, []
    items = []
    for l in lines:
        if l.endswith(':'):
            labels[l[:-1]] = pc; continue
        if l.startswith('.align'):
            a = int(l.split()[1]); pad = (-pc) % a; items.append(('pad', pad, pc)); pc += pad; continue
        if l.startswith('.word'):
            items.append(('word', l.split()[1], pc)); pc += 4; continue
        if l.startswith('tjl '):
            items.append(('tjl', l.split()[1], pc)); pc += 4; continue
        m = re.match(r'tloadr (r\d), =(\S+)$', l)
        if m:
            if m.group(2) not in lits: lits.append(m.group(2))
            items.append(('lit', (m.group(1), m.group(2)), pc)); pc += 2; continue
        items.append(('ins', l, pc)); pc += 2
    pool = pc + ((-pc) % 4)
    for i, v in enumerate(lits): labels.setdefault('__lit_' + v, pool + 4 * i)
    end = pool + 4 * len(lits)
    def val(s):  # label, hex, or label+hex (e.g. data label + 0x6000 for its high-view runtime address)
        if '+' in s and not s.startswith('0x'):
            l, o = s.split('+', 1); return labels[l] + int(o, 16)
        return labels[s] if s in labels else int(s, 16)
    out = bytearray(img[:max(len(img), end + 0x10)])
    for v in lits:
        struct.pack_into('<I', out, labels['__lit_' + v], val(v))
    for kind, arg, at in items:
        if kind == 'pad':
            out[at:at + arg] = b'\xc0\x46' * (arg // 2)
        elif kind == 'word':
            struct.pack_into('<I', out, at, val(arg))
        elif kind == 'tjl':
            out[at:at + 4] = enc_tjl(at, val(arg))
        elif kind == 'lit':
            reg, v = arg
            w = _find('tloadr %s, [pc' % reg, at, out, lit_addr=labels['__lit_' + v])
            struct.pack_into('<H', out, at, w)
        else:
            text = re.sub(r'\b([A-Za-z_]\w*)\b', lambda m: ('0x%x' % labels[m.group(1)]) if m.group(1) in labels else m.group(1), arg)
            w = _find(text, at, out)
            struct.pack_into('<H', out, at, w)
    if (end - base) % 2: end += 1
    return bytes(out[base:end]), labels
