"""Builds the base image from the stock firmware v1.06: a report every millisecond, handed over shortly before the host asks for it.
usage: python source/base.py <stock .dat> <out.dat>

The stock firmware is not part of this repository, see docs/install.md for where to get it.

What is changed
  PATCHES   small changes of stock code, each with the bytes it expects and the reason.
  LATE      new code behind the stock image. Stock puts the next report into the USB endpoint as soon as the last one was taken, so the
            host reads stick data that is up to a millisecond old. S() instead learns when the host polls (once a millisecond) and sends
            360 us before the next poll. It is called in front of every task of the main loop, at the former send sites and inside the
            40 us waits of the ADC, so that it gets control often enough. A poll that is seen late counts only after four in a row, an
            early one at once, and one inside the window pulls the estimate by 1/64 of the difference. In front of 0x727C, which holds
            the 5 ms button scan and a 40 ms task, S727 sends 450 us earlier.
Addresses are offsets in the image (.dat without its 28 byte header). Code below 0x2500 runs from RAM at the same address, everything
else from flash at image + 0x6000. RAM used: 0x843D20 +0 estimated poll time, +4 time of the last fill, +8 filled, +28 late polls."""
import os, struct, sys, zlib
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'tc32'))
from asm import assemble
from tc32asm import tjl

HDR = 0x1C
raw = lambda d: (~zlib.crc32(d)) & 0xffffffff                          # Telink image CRC32: no final xor, over the image without its last 4 bytes
PATCHES = [
    (0x00760, '0a130ce9a620', '0ce96320a620', 'stick gain: the remembered centre was never stored, so 0.36 ms of soft float ran on every pass'),
    (0x024B4, '00' * 24, '00650790119b06907b9f006d00650790779b0690759f006d', 'two trampolines: rumble task + send, ADC channel select + send'),
    (0x044E4, '0590fa9a', 'fd97e69f', 'main loop: the rumble task through the first trampoline'),
    (0x051EC, '0490e29c', 'fd976899', 'ADC loop: the channel select through the second one'),
    (0x08B24, 'c3480149', '00a300a1', 'rumble packets store 0; player.py replaces this place and gives the rumble back'),
    (0x0941C, '01', '00', 'the counter "100 more reports after a change" no longer runs down: reports never stop'),
    (0x11A25, '04', '01', 'D-input endpoint 0x84: bInterval 4 ms to 1 ms'),
    (0x11C5C, '04', '01', 'the same in the second configuration'),
]
LEAD, LONG = 360, 450                                                  # us before the poll; us earlier still in front of a long task
THR = 16000 - LEAD * 16                                                # timer ticks (16 per us) after the last poll
LATE = f'''
S:
  tpush {{r0, r1, r2, r3, r4, r5, r6, r7, lr}}
  tloadr r7, ={THR:#x}
  tj Sc
S727:
  tpush {{r0, r1, r2, r3, r4, r5, r6, r7, lr}}
  tloadr r7, ={THR:#x}
  tloadr r3, =0x800740
  tloadr r0, [r3, #0]
  tloadr r1, =0x843458
  tloadr r1, [r1, #0]
  tsubs r1, r0, r1
  tloadr r2, =0x13880
  tcmp r1, r2
  tjhi long
  tloadr r1, =0x843440
  tloadr r1, [r1, #0]
  tsubs r1, r0, r1
  tloadr r2, =0x9c400
  tcmp r1, r2
  tjls Sc
long:
  tloadr r7, ={THR - LONG * 16:#x}
Sc:
  tloadr r6, =0x843d20
  tloadr r5, =0x800124
  tloadr r3, =0x800740
  tloadr r4, [r3, #0]
  tloadr r0, [r6, #8]
  tcmp r0, #0
  tjeq idle
  tloadrb r0, [r5, #0]
  tshftls r0, r0, #31
  tjmi out
  tmovs r0, #0
  tstorer r0, [r6, #8]
  tloadr r1, [r6, #0]
  tloadr r2, =0x3e80
  tadds r1, r1, r2
  tsubs r2, r4, r1
  tloadr r3, =0x7fffffff
  tcmp r2, r3
  tjhi early
  tloadr r3, =0x1900
  tcmp r2, r3
  tjcc inwin
  tloadr r3, [r6, #28]
  tadds r3, #1
  tstorer r3, [r6, #28]
  tcmp r3, #4
  tjcc keep
early:
  tadds r1, r4, #0
  tj clr
inwin:
  tshftrs r2, r2, #6
  tadds r1, r1, r2
clr:
  tmovs r3, #0
  tstorer r3, [r6, #28]
keep:
  tstorer r1, [r6, #0]
idle:
  tloadrb r0, [r5, #0]
  tshftls r0, r0, #31
  tjmi out
  tloadr r1, [r6, #0]
  tsubs r2, r4, r1
  tcmp r2, r7
  tjcc out
  tjl 0x93b4
  tloadrb r0, [r5, #0]
  tshftls r0, r0, #31
  tjpl out
  tstorer r4, [r6, #4]
  tmovs r0, #1
  tstorer r0, [r6, #8]
out:
  tpop {{r0, r1, r2, r3, r4, r5, r6, r7, pc}}
pre_727c:
  tpush {{lr}}
  tjl S727
  tjl 0x727c
  tpop {{pc}}
pre_51f4:
  tpush {{lr}}
  tjl S
  tjl 0x51f4
  tpop {{pc}}
wait1:
  tpush {{lr}}
w1:
  tjl S
  tloadr r3, [r4, #0]
  tsubs r3, r3, r2
  tcmp r3, r1
  tjls w1
  tpop {{pc}}
'''
FIRST = ''.join(f'''
pre_{x:x}:
  tpush {{{{lr}}}}
  tjl {{S:#x}}
  tjl {x:#x}
  tpop {{{{pc}}}}
''' for x in (0x7518, 0x58b0, 0x90e0, 0x8ae8))                         # S in front of four short tasks; goes into free RAM code

def build(stock, out):
    b = bytearray(open(stock, 'rb').read()); img = bytearray(b[HDR:]); size = struct.unpack_from('<I', img, 0x18)[0]
    assert raw(bytes(img[:size])) == 0, 'the input is damaged: wrong CRC'
    for at, old, new, why in PATCHES:
        old, new = bytes.fromhex(old), bytes.fromhex(new); assert img[at:at + len(old)] == old, 'this is not the stock firmware v1.06: 0x%x holds %s (%s)' % (at, img[at:at + len(old)].hex(), why)
        img[at:at + len(new)] = new
    struct.pack_into('<I', img, size - 4, raw(bytes(img[:size - 4])))      # the patched stock image is valid by itself; the new code follows it
    code, L = assemble(LATE, size, bytes(img)); end = size + len(code); new_size = end + (-end) % 4 + 4; assert new_size <= struct.unpack_from('<I', b, 8)[0]; img[size:size + len(code)] = code
    first, F = assemble(FIRST.format(S=L['S']), 0x24CC, bytes(img)); assert not any(img[0x24CC:0x2500]) and len(first) <= 0x2500 - 0x24CC; img[0x24CC:0x24CC + len(first)] = first; L.update(F)
    for at in (0x4504, 0x24BA, 0x24C6): assert img[at:at + 4] == tjl(at, 0x93B4), hex(at); img[at:at + 4] = tjl(at, L['S'])          # former send sites
    for at, x in ((0x44D8, 0x7518), (0x44DC, 0x58B0), (0x44E0, 0x727C), (0x44E8, 0x90E0), (0x44EC, 0x8AE8), (0x4500, 0x51F4)): assert img[at:at + 4] == tjl(at, x), hex(at); img[at:at + 4] = tjl(at, L['pre_%x' % x])
    assert img[0x9D42:0x9D4A] == bytes.fromhex('23589bea8b02fbc9'); img[0x9D42:0x9D4A] = tjl(0x9D42, L['wait1']) + bytes.fromhex('c046c046')      # the ADC wait calls S while it waits
    struct.pack_into('<I', img, 0x18, new_size); struct.pack_into('<I', img, new_size - 4, raw(bytes(img[:new_size - 4]))); assert raw(bytes(img[:new_size])) == 0
    b[HDR:] = img; open(out, 'wb').write(b); print('base image: %d changes, new code 0x%x-0x%x -> %s' % (len(PATCHES), size, size + len(code), out))
if __name__ == '__main__':
    build(sys.argv[1], sys.argv[2])
