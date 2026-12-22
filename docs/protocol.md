# Protocol

Found by observing the controller and the 8BitDo update software. 8BitDo Ultimate 2C Wired, firmware v1.06.

- [USB identities](#usb-identities)
- [Firmware file](#firmware-file)
- [Update protocol of the running firmware](#update-protocol-of-the-running-firmware)
- [Bootloader](#bootloader)
- [Flash](#flash)
- [Registers used by the synthesizer](#registers-used-by-the-synthesizer)

## USB identities

| PID | mode | how |
|---|---|---|
| `301D` | D-input | hold `B` while plugging in |
| `310A` | XInput | hold `X` while plugging in |
| `3208` | bootloader | hold `LB`+`RB` while plugging in |

In D-input mode the stock interrupt endpoint 0x84 has `bInterval` 4 (250 reports a second). In XInput mode it is 1 in the stock firmware already.

## Firmware file

28 byte header, then the image: `version u32, address u32 (0x6000), length u32, 0x301B, 0xBBD2A461, 0, 0`. The image has its size at 0x18. Its last four bytes are a CRC32 over the rest, without the usual final inversion.

## Update protocol of the running firmware

HID output report 0x81, replies in input report 0x02.

Packet: `05 | cmd u16 | 0000 | a u32 | b u32 | c u32 | data`. The low 16 bits of `a` are the data length, the high 16 bits the CRC16/MODBUS of the data.

Reply: `02 05 | status u16 (0 = ok) | cmd u16 | a | b | c | data`. The data starts at byte 18 of the report, counting the report ID.

| cmd | meaning | args |
|---|---|---|
| raw `05 00 21 01` | version | reply `22 <version u32> <pid u16>` |
| `C1` | start an update | none |
| `C3` | CRC16 of a block | data `offset u32, length u32, 0 u32` |
| `04` | erase 4 KB | `c` = offset |
| `03` | write | `a` = `b` = length (at most 46), `c` = offset, data |
| `C4` | finish | data `length u32, version u32` |
| `07` | reset | `a` = `b` = 8 |

Offsets count from the start of the image. The update goes to a second area of the flash first (0x3F000 to 0x53000, 80 KB), so an image that is longer than that must not be sent this way. The modified firmware sends reports without a pause, and the replies to these commands get lost. It can only be replaced through the bootloader.

## Bootloader

Report ID 0, packets of 64 bytes.

Packet: `05 | cmd u16 | 0000 | a u32 | b u32 | c u32 | data`. The reply starts with `00 05 status u16 cmd u16`, its data begins at payload byte 18.

| cmd | meaning | args |
|---|---|---|
| `08` | read PID | `a` = `b` = 4 |
| `05` | read flash | `a` = `b` = length (at most 46), `c` = address |
| `04` | erase a 4 KB sector | `a` = 0, `b` = 0x1000, `c` = address |
| `03` | write | `a` = length and CRC16 << 16, `b` = length (at most 47), `c` = address, data |

`C1` and `C3` are not supported: the bootloader goes silent and stops taking reports. Plug the controller in again before the next try.

## Flash

| address | content |
|---|---|
| 0x00000 | bootloader, never touched here |
| 0x06000 | firmware; the stock image ends at 0x18400, this one at 0x1EB00 |
| 0x3F000 to 0x53000 | second area of the update protocol |
| 0x74000 | stick calibration: `min u16[4], max u16[4]`, flag, trigger calibration, flag, CRC16 |
| 0x75000 | stick centres `u16[4]`, CRC16 |

Code below 0x2500 of the image is copied to RAM at boot and runs at its own address. Everything else runs from flash at image + 0x6000 through a cache of 2 KB.

## Registers used by the synthesizer

Telink B80.

| address | meaning |
|---|---|
| 0x800740 | timer, 16 ticks a microsecond |
| 0x800780, 0x800782 | PWM enable, clock divider |
| 0x8007A4, 0x8007A8 | PWM4 (right motor), PWM5 (left motor): period << 16, pulse length; new values count from the next period on |
| 0x8007B0, 0x8007B1 | mask and status of the PWM frame interrupts: bit 6 PWM4, bit 7 PWM5 |
| 0x800640, 0x800648 | interrupt mask and source: bit 14 is the PWM |
