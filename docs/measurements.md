# Measurements

- [Measured on the controller](#measured-on-the-controller)
- [Checked in emulators](#checked-in-emulators)
- [Calculated](#calculated)
- [Not tested](#not-tested)

One controller, stock firmware v1.06 before, XInput mode, Windows 11, December 2026.

## Measured on the controller

Reports over USB, counted with `usb\count_reports.ps1`:

| | reports a second | missed polls |
|---|---|---|
| the whole song (*) | 999.9 | 0 of 197,595 |
| ten seconds of the song | 999.9 | 0 of 9,957 |
| no song | 999.9 | 0 of 11,909 |
| random rumble, 119 commands in 6 s | 1000.0 | 0 of 6,001 |

(*) Measured with the build before the last change. That change only touches starting and stopping the song from the PC.

Motors, found with a microphone and a drive that rises slowly:

| | left motor | right motor |
|---|---|---|
| average drive at which the rotor starts to turn | 29 to 30 % | 8 to 9 % |

Cable: with one old cable the chip restarted 19 times in a single motor test. With a good cable it did not restart once, even at full power on both motors.

## Checked in emulators

| check | result |
|---|---|
| player against a separately written model, the whole song | 757,744 motor periods and 5,747 notes identical |
| lateness of the notes | at most 1.71 ms |
| real main loop, 16 parts of the song, 8 s each | 0 missed polls of 128,000 |
| time the interrupts take | about 2 % |
| flasher on a flash image in memory, all directions, foreign bytes, interrupted write | right in every case |

## Calculated

`checks/rate_sound.py` rates the sound without a microphone. It runs the firmware in the emulator and takes the signal that the motors get. A masking model of the ear says how often the distortion can be heard and how loud the parts are. A simple model of the rotor says how fast the right one turns after the drums.

| | first version, seven voices | second, louder | this one |
|---|---|---|---|
| distortion can be heard, share of the time | 97 % | 96 % | 7 % |
| loudness of the tune | 7.5 | 7.1 | 9.2 |
| speed of the right rotor, share of full speed | 21 % | 31 % | 1.4 % |

The first two rows compare the parts of the song between the drum intro and the last chords. The loudness is a relative number. The friction of the rotor is an assumption, chosen on the unfavourable side.

## Not tested

- D-input mode with this build.
- Other controllers of the same model, other firmware versions, other operating systems.
- The sound of this version with a microphone.
