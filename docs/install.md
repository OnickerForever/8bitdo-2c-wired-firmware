# Install

1. [What you need](#1-what-you-need)
2. [Get the stock firmware](#2-get-the-stock-firmware)
3. [Build](#3-build)
4. [Save the flash of your controller](#4-save-the-flash-of-your-controller)
5. [Write the new firmware](#5-write-the-new-firmware)
6. [Use it](#6-use-it)
7. [Back to stock](#7-back-to-stock)
8. [Problems](#8-problems)

All commands are for PowerShell in the folder of this repository.

## 1. What you need

- An 8BitDo Ultimate 2C **Wired**. Other models have other firmware.
- A good USB cable, see [Problems](#8-problems).
- Windows, Python 3.10 or newer, and the .NET 10 SDK.

## 2. Get the stock firmware

This asks the server of the 8BitDo updater for v1.06 and saves it:

```powershell
$f = (Invoke-RestMethod -Method Post http://dl.8bitdo.com:8080/firmware/select -Headers @{type='77'; beta='0'}).list | Where-Object { [math]::Round($_.version, 2) -eq 1.06 }
Invoke-WebRequest "http://dl.8bitdo.com:8080$($f.filePathName)" -OutFile firmware\2c_wired_v106.dat
```

## 3. Build

```powershell
python build.py
dotnet build flasher -c Release -o flasher\bin
```

`build.py` checks the stock file, writes `firmware\2c_wired_v106_custom.dat` and compares its SHA-256 with the image that was tested. All three lines must end with `as tested`.

## 4. Save the flash of your controller

1. Unplug the controller.
2. Hold `LB`+`RB` and plug it in. It starts in its bootloader (`2DC8:3208`).
3. Save the whole flash. This takes about a minute and a half:

   ```powershell
   mkdir backup -Force
   flasher\bin\flasher.exe bootrange backup\flash.bin 0 80000
   ```

Keep this file. It also holds the stick calibration of your controller, and you need it for every later flash.

## 5. Write the new firmware

The controller stays in the bootloader.

```powershell
flasher\bin\flasher.exe bootfix firmware\2c_wired_v106_custom.dat backup\flash.bin
```

The flasher first checks that the flash equals the backup. Then it rewrites the 4 KB sectors that differ and reads every one of them back. It takes about a minute. The last line must say `0 bytes differ`.

## 6. Use it

| hold while plugging in | mode |
|---|---|
| `X` | XInput, the tested mode |
| `B` | D-input, not tested with this build |
| `LB`+`RB` | bootloader |

Hold `-` and `+` together for one second to start the song, and again to stop it. Without that it ends after 3:35. While it plays, the motors do not take the rumble of a game.

From the PC, in XInput mode: `usb\song.ps1 -Cmd song` and `usb\song.ps1 -Cmd stop`.

## 7. Back to stock

Start the bootloader again, then:

```powershell
flasher\bin\flasher.exe bootfix firmware\2c_wired_v106.dat backup\flash.bin --current=firmware\2c_wired_v106_custom.dat
```

`--current` names the image that is in the controller now. After that the 8BitDo software works again.

## 8. Problems

| what you see | reason | what to do |
|---|---|---|
| the controller disconnects when it rumbles | the cable: the supply sags when the motors take current, and the chip restarts | use another cable |
| `8BitDo 2C update interface not found` | the controller is not in the bootloader | unplug it, hold `LB`+`RB`, plug it in |
| `flash at 0x... differs from backup - stop` | the flash holds another image than the flasher expects; nothing was erased | name the image that is in the controller with `--current=`, or save the flash again |
| the 8BitDo software does not update the controller | the new firmware sends reports without a pause, and the answers of the update get lost | use the bootloader and `bootfix` |
| the flash was interrupted | the bootloader is still intact | plug in with `LB`+`RB` held and run the same command again. If it stops with `differs from backup`, one sector is half written, see below |
| `NOT the tested one` after the build | the source was changed, or the stock file is another one | check the line of the stock file first |

**A half written sector.** Save the flash as it is now to a second file and use that file once instead of the first backup:

```powershell
flasher\bin\flasher.exe bootrange backup\now.bin 0 80000
flasher\bin\flasher.exe bootfix firmware\2c_wired_v106_custom.dat backup\now.bin
```

Keep `backup\flash.bin`. It is the copy with your stock firmware.
