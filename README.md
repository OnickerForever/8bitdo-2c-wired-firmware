# Custom firmware for the 8BitDo Ultimate 2C Wired

Turns the stock firmware v1.06 of the controller into a modified one:

| | |
|---|---|
| **A report every millisecond** | 999.9 reports a second. Each one is put together shortly before the PC asks for it, so the stick data is fresh. |
| **"Bad Apple!!" on the rumble motors** | Hold `-` and `+` together for one second to start or stop it. The whole song, 3:35: vocals, lead, bass, guitar, arpeggio and drums. |
| **Game rumble** | Works as usual. |

> [!WARNING]
> Unofficial and at your own risk. Made and tested with one controller, stock firmware v1.06, XInput mode and Windows 11. D-input mode was not tested with this build. The bootloader is never touched, so a failed flash can be repeated.

This repository contains no 8BitDo code. You get the stock file from 8BitDo, and the build changes your copy.

## Quick start

You need Windows, Python 3.10 or newer and the .NET 10 SDK. Every step is explained in [docs/install.md](docs/install.md).

```powershell
# 1. put the stock firmware into firmware\2c_wired_v106.dat, then build
python build.py
dotnet build flasher -c Release -o flasher\bin

# 2. plug the controller in with LB+RB held, save its flash, write the new firmware
mkdir backup -Force
flasher\bin\flasher.exe bootrange backup\flash.bin 0 80000
flasher\bin\flasher.exe bootfix firmware\2c_wired_v106_custom.dat backup\flash.bin

# 3. plug it in again with X held
```

## Results

| | |
|---|---|
| Missed polls during the whole song | 0 of 197,595 |
| Missed polls without the song | 0 of 11,909 |
| Time the player takes from the processor | about 2 % |
| Notes | 5,747, none more than 1.71 ms late |

Where these numbers come from, and what was not tested: [docs/measurements.md](docs/measurements.md).

## Documentation

| page | content |
|---|---|
| [Install](docs/install.md) | build, save the flash, write it, go back to stock, problems |
| [How it works](docs/how-it-works.md) | the report timing, the synthesizer, the arrangement |
| [Measurements](docs/measurements.md) | what was measured, what was calculated, what is open |
| [Protocol](docs/protocol.md) | update protocol, bootloader, firmware file, flash map, registers |
| [Development](docs/development.md) | checks, memory, how to change the firmware or play another song |

## Folders

| folder | content |
|---|---|
| `build.py` | the whole build: stock file in, tested image out |
| `source/` | what goes into the firmware: `base.py` (a report every millisecond), `player.py` (synthesizer and player) |
| `music/` | the song and the script that arranges it from a MIDI file |
| `flasher/` | reads, compares and writes the flash (C#) |
| `checks/` | tests for the player, the flasher and the sound |
| `usb/` | PowerShell scripts: count reports, send rumble, start the song from the PC |
| `tc32/` | assembler, disassembler and emulator for the TC32 processor (Python) |
| `loopemu/` | fast emulator of the main loop with everything around it (C#) |
| `firmware/` | your stock file and the built images, not part of the repository |

## Credits

"Bad Apple!!" is by ZUN (Team Shanghai Alice), from the Touhou Project. The vocal version is by Alstroemeria Records, arranged by Masayoshi Minoshima and sung by nomico. The notes in `music/song.json` were arranged for two motors from a MIDI transcription whose track names credit PGFLIMSX. That file is not included.

This project has nothing to do with 8BitDo or Telink. The names are trademarks of their owners.
