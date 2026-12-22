# Custom firmware for the 8BitDo Ultimate 2C Wired

A build script that turns the stock firmware v1.06 of the 8BitDo Ultimate 2C Wired (USB `2DC8:301D` / `2DC8:310A`, Telink B80) into a modified one:

- **A report every millisecond, with fresh data.** 999.9 reports a second. The report is put together shortly before the PC asks for it, not right after the last one was read.
- **"Bad Apple!!" on the two rumble motors.** Hold `-` and `+` together for one second to start or stop it. The whole song, 3:35: vocals, lead, bass, guitar, arpeggio and drums.
- The rumble of games works as usual.

> [!WARNING]
> This is unofficial and at your own risk. It was made and tested with one controller, stock firmware v1.06, XInput mode (`X` held while plugging in) and Windows 11. D-input mode was not tested with this build. The bootloader is never touched, so a failed flash can be repeated: hold `LB`+`RB` while plugging in.

This repository contains no 8BitDo code. The build needs the stock file, which you get from 8BitDo.

## Build

You need Python 3.10 or newer.

1. Get the stock firmware v1.06 from the server of the 8BitDo updater and save it as `firmware\2c_wired_v106.dat`:

   ```powershell
   $f = (Invoke-RestMethod -Method Post http://dl.8bitdo.com:8080/firmware/select -Headers @{type='77'; beta='0'}).list | Where-Object { [math]::Round($_.version, 2) -eq 1.06 }
   mkdir firmware -Force; Invoke-WebRequest "http://dl.8bitdo.com:8080$($f.filePathName)" -OutFile firmware\2c_wired_v106.dat
   ```

2. Build:

   ```powershell
   python tools\build.py
   ```

   The script checks the stock file, writes `firmware\2c_wired_v106_music_clean.dat` and compares its SHA-256 with the image that was tested on the controller.

## Flash

You need Windows and the .NET 10 SDK. The 8BitDo software cannot install this image, and the image is too big for its way of updating. Use the flasher from this repository and the bootloader of the controller.

1. Build the flasher:

   ```powershell
   dotnet build flasher\src -c Release -o flasher\bin
   ```

2. Unplug the controller, hold `LB`+`RB` and plug it in. It starts in the bootloader (`2DC8:3208`).
3. Save the whole flash. This takes about a minute and a half. Keep the file: it also holds the stick calibration of your controller.

   ```powershell
   mkdir backup -Force; flasher\bin\flasher.exe bootrange backup\flash.bin 0 80000
   ```

4. Flash:

   ```powershell
   flasher\bin\flasher.exe bootfix firmware\2c_wired_v106_music_clean.dat backup\flash.bin
   ```

   `bootfix` first checks that the flash equals the backup. Then it rewrites only the 4 KB sectors that differ and reads every one of them back. It stops at the first difference. The last line must say `0 bytes differ`.
5. Unplug the controller and plug it in with `X` held.

**Back to stock:** start the bootloader again and run

```powershell
flasher\bin\flasher.exe bootfix firmware\2c_wired_v106.dat backup\flash.bin --current=firmware\2c_wired_v106_music_clean.dat
```

`--current` names the image that is in the controller now.

## Use a good USB cable

The motors take a lot of current. With one old cable the supply sagged and the chip restarted as soon as a motor got strong drive, which looked like "the controller disconnects when it rumbles". With a good cable it never happened, even at full power on both motors.

## Measured on the controller

Over USB in XInput mode:

| | reports | missed polls |
|---|---|---|
| the whole song (*) | 999.9 a second | 0 of 197,595 |
| no song | 999.9 a second | 0 of 11,909 |
| random rumble, 119 commands in 6 s | 1000.0 a second | 0 of 6,001 |

(*) Measured with the build before the last change, which only touches starting and stopping the song from the PC. With this build ten seconds of the song were checked again: 0 of 9,957.

## How the sound works

A motor sings while its average drive stays below the level at which the rotor starts to turn: about 29 % on the left motor and 8 % on the right one. Above that the rotor drowns the tone.

- **Every pulse edge is exact.** One PWM period of the hardware runs from one pulse to the next. A first version computed the sound on a 20 kHz grid, and the grid was audible.
- **The left motor sings the vocals and nothing else,** with all the drive it takes. A second voice there makes distortion audible for 60 to 80 % of the time. Everything else is on the right motor.
- **Every pulse of the left motor has a small twin half a period later.** The same drive is then 9 to 13 % louder.
- **Voices on the right motor start 90 to 480 us apart.** Otherwise the pulses of voices in octaves meet in every period.
- **The bass drum is one pulse of 3.4 ms,** and the other voices step back for 100 ms after it, so the rotor comes to rest before the next beat.

`tools/quality.py` rates the sound without a microphone. It runs the firmware in an emulator, takes the signal that the motors get and applies a masking model of the ear and a simple model of the rotor. These numbers are calculated, for the parts of the song after the drum intro and before the last chords:

| | first version, seven voices | second, louder | this one |
|---|---|---|---|
| distortion can be heard, share of the time | 97 % | 96 % | 7 % |
| loudness of the tune | 7.5 | 7.1 | 9.2 |
| speed of the right rotor, share of full speed | 21 % | 31 % | 1.4 % |

## Files

| | |
|---|---|
| `tools/build.py` | the whole build, from the stock file to the tested image |
| `tools/mkbase.py` | a report every millisecond: every changed place with its reason, and the code that fills the report late |
| `tools/mkplayer.py` | the synthesizer in TC32 assembly and the player in the main loop |
| `song/music.json`, `tools/mkmusic.py` | the arrangement and the script that makes it from a MIDI file |
| `flasher/` | reads, compares and writes the flash through the bootloader |
| `tc32/` | assembler, disassembler and emulator for the TC32 core in Python |
| `loopemu/` | fast emulator of the real main loop with timer, flash cache, ADC, USB endpoint and both motor timers |
| `tools/repcount.ps1`, `tools/rumblestress.ps1`, `tools/synthctl.ps1` | count reports and missed polls, send rumble like a game, start and stop the song from the PC |
| [docs/PROTOCOL.md](docs/PROTOCOL.md) | update protocol, bootloader commands, memory map |

## Checks

```powershell
python tools\checkplayer.py firmware\2c_wired_v106_music_clean.dat song\music.json unit
python tools\checkplayer.py firmware\2c_wired_v106_music_clean.dat song\music.json song 40 46
python tools\checkflasher.py
dotnet build loopemu -c Release -o loopemu\bin
python tools\quality.py song\music.json
```

- `checkplayer.py` runs the firmware code in the emulator against a separately written model. The whole song is identical: 757,744 motor periods and 5,747 notes, none more than 1.71 ms late.
- `checkflasher.py` runs the real flasher on a flash image in memory, also with a wrong byte in it.
- `quality.py` needs numpy, the built `loopemu` and your own backup `backup\flash.bin`.

## Credits

"Bad Apple!!" is by ZUN (Team Shanghai Alice), from the Touhou Project. The vocal version is by Alstroemeria Records, arranged by Masayoshi Minoshima and sung by nomico. The notes in `song/music.json` were arranged for two motors from a MIDI transcription whose track names credit PGFLIMSX. That file is not included.

This project has nothing to do with 8BitDo or Telink. The names are trademarks of their owners.
