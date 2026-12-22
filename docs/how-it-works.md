# How it works

- [A report every millisecond](#a-report-every-millisecond)
- [Music from rumble motors](#music-from-rumble-motors)
- [The arrangement](#the-arrangement)
- [Both at the same time](#both-at-the-same-time)

## A report every millisecond

Source: [`source/base.py`](../source/base.py), every change with its address.

| change | effect |
|---|---|
| `bInterval` of the D-input endpoint from 4 to 1 | the PC asks every millisecond instead of every 4 |
| the counter "100 more reports after a change" never runs down | reports do not stop when nothing moves |
| the remembered stick centre is really stored | saves 0.36 ms of floating point in every pass; the main loop falls from 1.97 to 1.28 ms |
| late filling | a finished report waits about 0.2 ms for the PC, not up to a millisecond |

**Late filling.** The stock firmware puts the next report into the USB endpoint as soon as the last one was read. Then it waits there while the sticks move on. The new code learns when the PC asks and fills the endpoint 360 us before. The main loop has tasks that take up to 0.3 ms, so this code runs in front of every task and also inside the waits of the ADC.

## Music from rumble motors

Source: [`source/player.py`](../source/player.py).

A motor sings while its average drive stays below the level at which the rotor starts to turn: about 29 % on the left motor and 8 % on the right one. Above that the rotor drowns the tone.

A tone is a train of pulses at full supply, one per period of the note. The width of the pulses sets the volume.

| decision | reason |
|---|---|
| One period of the PWM timer runs from one pulse to the next | every edge is exact. An earlier version computed the sound on a 20 kHz grid, and the grid was audible |
| The left motor plays one line and nothing else | a second voice there makes distortion audible for 60 to 80 % of the time |
| Every pulse of the left motor has a small twin half a period later | the same drive is 9 to 13 % louder, because the twin fills gaps in the spectrum |
| Voices of the right motor start 90 to 480 us apart | otherwise the pulses of voices in octaves meet in every period and push each other away |
| The bass drum is one pulse of 3.4 ms, and the other voices step back for 100 ms after it | the rotor comes to rest before the next beat |
| Noise is a voice with random distances between its pulses | claps, hats and cymbals without a second mechanism |

At the end of every timer period an interrupt works out the period after the next one: it adds up the pulses that are due, looks for the next one and carries over what did not fit. That is one interrupt per pulse, about 3,500 a second.

## The arrangement

Source: [`music/arrange.py`](../music/arrange.py). Result: [`music/song.json`](../music/song.json).

| time | left motor | right motor |
|---|---|---|
| 0:00 | percussion | bass drum, claps, hats, congas |
| 0:14 | riff | bass, riff two octaves higher, drums |
| 0:28 | lead synth | lead synth an octave higher, bass, drums |
| 0:42 | vocals | lead synth, bass, guitar, arpeggio, drums |
| 1:23 | vocals | lead synth, bass, guitar, single hits |
| 1:51 | lead synth | lead synth an octave higher, bass, guitar, drums |
| 2:05 | vocals | lead synth, bass, guitar, arpeggio, drums |
| 3:01 | vocals | lead synth, guitar, arpeggio |
| 3:29 | guitar | guitar |

- Vocals (left) and lead synth (right) stand at the pitch of the source, the bass is an octave higher.
- The MIDI file has the vocals cut into sixteenths. A second MIDI file of the song shows the same line in long notes. Two equal strokes are therefore joined to one sung note.
- Every phrase of the vocals ends 80 ms early. That sounds like a breath, and a rotor that something has pushed comes to rest.
- Next to the vocals congas and hats cannot be heard, so they play only without them.

## Both at the same time

The player runs in the main loop and starts notes at most 1.71 ms late. A report still has to be ready every millisecond, so the filling code is called between the voices, inside the button scan and in front of every long task. While the song plays, the report is filled 200 us earlier before the sticks are processed. The interrupts take about 2 % of the processor.

The rumble of a game goes to the motors only while no song plays. The PC can start and stop the song with two special rumble values followed by one command. After one packet this mode is closed again, so a game can never start the song.
