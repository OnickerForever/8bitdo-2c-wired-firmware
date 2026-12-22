# Development

- [Checks](#checks)
- [Change the firmware](#change-the-firmware)
- [Memory](#memory)
- [Play another song](#play-another-song)
- [Traps](#traps)

## Checks

| command | what it shows | needs | time |
|---|---|---|---|
| `python build.py` | the build gives exactly the tested image | stock file | 10 s |
| `python checks\check_player.py firmware\2c_wired_v106_custom.dat music\song.json unit` | interrupt, buttons, rumble and service mode behave like the model | built image | 10 s |
| `python checks\check_player.py firmware\2c_wired_v106_custom.dat music\song.json song 40 46` | seconds 40 to 46 of the song are identical to the model | built image | 10 s |
| `python checks\check_flasher.py` | the flasher writes the right bytes and stops at foreign ones | built images, `flasher\bin` | 2 s |
| `python checks\rate_sound.py music\song.json` | missed polls, distortion, loudness and drive for every part of the song | numpy, `loopemu\bin`, `backup\flash.bin` | 30 s |

Build the emulator of the main loop with `dotnet build loopemu -c Release -o loopemu\bin`.

`python checks\rate_sound.py music\song.json 1 230 200` runs the same on a chip that is slower than the real one. A weak spot in the polls shows up there first.

## Change the firmware

1. Change `source/base.py` or `source/player.py`. Both explain themselves at the top.
2. Run `python build.py`. After a change it says `NOT the tested one`, that is expected.
3. Run all checks. The assembler refuses instructions that the stock compiler never uses (`tc32/enccheck.py`).
4. Write the image with `flasher bootfix` and count the reports with `usb\count_reports.ps1`.

After a change of the flasher run `checks\check_flasher.py` before it touches a controller.

## Memory

| place | used for | free |
|---|---|---|
| RAM 0x842FB0 to 0x8430E0 | player: voices, notes, position in the song | up to 0x8430F0 |
| RAM 0x843D20 to 0x843D40 | late filling | 0x843D40 to 0x843DE0 |
| RAM code 0x1204 to 0x12B8 | interrupt of the player, in place of an unused stock function | nothing |
| RAM code 0x1310 to 0x136C | second pulse of the left motor, the same | about 50 bytes |
| flash 0x1839C to 0x1EB00 | player code, instruments, song | up to 0x3F000 |

## Play another song

`build.py` puts `music/song.json` into the firmware. The file holds:

| field | meaning |
|---|---|
| `tick_ms` | length of one tick in milliseconds |
| `periods` | one entry per pitch: period in counts of 4.8 MHz, times 4096 |
| `pitches` | the MIDI number of each entry, only for reading |
| `instruments` | `level` mean drive times 65536, `env` 33 points of the volume 8.2 ms apart (0 to 255), `glide` 0 none, 1 from the note before, 2 down from a fourth above, `vibrato` 0 or 1, `offset` start delay in steps of 3.3 us, `noise` 0 tone, 31, 63 or 127 noise, 255 tone with the twin pulse |
| `events` | `[tick, slot, instrument, pitch, length in ticks]`, sorted by time, the first at tick 0 |

| slot | voice |
|---|---|
| 0 | left motor |
| 1 | bass drum: `[tick, 1, 0, strength 0 to 240, length in 0.2 ms]` |
| 2 to 6 | right motor, tones |
| 7 | right motor, noise |

Keep the mean drive below 27 % on the left motor and about 6 % on the right one, otherwise the rotors start to turn. `checks/rate_sound.py` shows both. `music/arrange.py` is written for the MIDI file of this song, but its functions are a good start for another one.

## Traps

- `treti {pc}`, the return from an interrupt, is `6900`. `6800` looks the same in some disassemblers and hangs the controller at the first interrupt.
- Code from flash comes through a cache of 2 KB. A missing line costs about 210 cycles, far more than the instructions in it.
- An instruction can reach constants at most 1 KB behind itself. `source/player.py` is therefore assembled in two pieces.
- Addresses of tables in flash are image offset + 0x6000.
- Two changes make the firmware hang at boot: removing the check at 0x946C and removing the call of 0x51F4. The bootloader brings the controller back.
