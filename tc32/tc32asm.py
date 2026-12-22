"""Tiny TC32 encoder for the few instructions needed by patches."""
import struct


def tjl(at, target):
    off = target - (at + 4)
    assert off % 2 == 0 and -(1 << 22) <= off < (1 << 22), hex(off)
    hi = (off >> 12) & 0x7FF
    lo = (off >> 1) & 0x7FF
    return struct.pack('<HH', 0x9000 | hi, 0x9800 | lo)


def tpush_lr():  # tpush {lr}
    return struct.pack('<H', 0x6500)


def tpop_pc():  # tpop {pc}
    return struct.pack('<H', 0x6D00)


if __name__ == '__main__':
    # self-check against known encodings from the firmware
    assert tjl(0x8d7c, 0xa448) == bytes.fromhex('0190649b'), tjl(0x8d7c, 0xa448).hex()
    assert tjl(0x4504, 0x93b4) == bytes.fromhex('0490569f'), tjl(0x4504, 0x93b4).hex()
    assert tjl(0x4500, 0x51f4) == bytes.fromhex('0090789e')
    print('ok')
