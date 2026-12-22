"""Builds the firmware that plays a tune on the two rumble motors: edge-exact synthesizer + song on top of the base image (source/base.py).
usage: python source/player.py <song.json> <out.dat> [--list]
  "-" (Back) + "+" (Start) held for one second starts and stops the tune; the usual game rumble works whenever it does not play.
  Service mode for the PC: the rumble pairs (A5,5A) then (5A,A5) open it for one command, the next rumble packet (L,R) = (FFh, 0) stop or
  (FFh, 2) play. Any packet closes it again, so the rumble of a game always reaches the motors and can never start the tune.

How it works
  A voice is a train of pulses at full supply, one per period of the note; the width of a pulse sets the volume. The PWM hardware makes
  every edge: one PWM period (max, compare) runs from one pulse start to the next, in counts of 4.8 MHz, so the tone has no sampling
  grid and no beating against one. PWM5 is the left motor, PWM4 the right one. The chip takes a new max/compare pair over at the end of
  the running period (Telink platform handbook, pwm_set_tmax), and that moment raises an interrupt (reg 0x8007B0 bits 7 and 6, irq mask
  bit 14). The handler then works out the period after the one that has just begun: it adds up the widths of all voices that are due,
  looks for the next one that will be, and carries over what did not fit, so overlapping pulses follow one another and nothing is lost.
  That is one interrupt per pulse, 1500 to 5000 a second, instead of 20,000 for a sampling synthesizer. Noise is a voice with a random
  distance between its pulses; a drum is one long pulse of the right motor. The voice of the left motor gives a quarter of its width to a
  second pulse half a period later: the same drive is then 9 to 13 % louder (ear model, six assumptions about the housing), because that fills
  the gaps in the spectrum of a single pulse. The handler runs from RAM (the image below 0x2500 is copied
  there at boot), in the place of two stock functions that nothing calls or points to: sleep 0x1204 and the 32 kHz timer 0x1310. Other interrupts still go to the
  stock handler.
  tick() replaces the call of the rumble task 0x9ADC in the main loop. Every pass (about 1.5 ms) it starts all notes that are due; with a
  new note, and otherwise every second pass, it refreshes period and width of all voices: envelope (33 points, 8.2 ms apart,
  interpolated), glide, vibrato, and the ducking of the right motor after a drum (from a quarter back to full in 98 ms).
  Voices of the right motor that start in the same pass count from one origin, each with its own offset. Without the offsets the pulses
  of voices in octaves would meet in every period and push each other away.
  A motor sings only while its average drive stays below the level at which the rotor starts to turn; the arrangement keeps to that.
  Polls: a report must be in the endpoint when the host asks, once a millisecond, and the filler S of the base image puts it there about
  250 us before. Code that keeps S away longer than that loses polls. Therefore S is called between the voices, in the pauses and after
  the end of the button scan, inside the 40 ms task and before every task of the 100 ms block; and in front of the two long pieces that
  cannot be split, the report is filled early: S727 (base image) before the scan, S51 before the sticks. S51 does so only while the tune
  plays, because early filling makes the stick data a little older. Checked by running the whole main loop in loopemu/.
RAM: 0x842FB0..0x8430E0, the lower part of the interrupt stack area (384 bytes, this handler needs 40).
  VS: nine slots of 16 bytes. 0 the left voice, 1 state of the left motor, 2..7 the right voices, 8 state of the right motor.
      voice: +0 time of the next pulse  +4 period  +8 width in counts  +12 0 plain, noise mask, or
             1 << 31 | width of the second pulse; times in 1/4096 count, wrapping; lowest bit of the pulse time: the second pulse is due
      motor: +0 start of the period to be worked out  +4 rest of the pulses before  +8 long pulse from tick()
  TS: 16 bytes a voice: +0 start time  +4 length (0 = silent)  +8 period of the note  +12 instrument
  SEQ: +0 next record (0 = stopped)  +4 its time  +8 press time  +12 time of the last drum  +16 origin of this pass  +20 button state
       +21 service lock  +22 refresh in this pass  +24 ducking factor, 128 = none  +28 time of the last refresh"""
import sys, os, struct, json, zlib
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'tc32'))
from asm import assemble
from tc32asm import tjl
from tc32dis import decode
from enccheck import check as enccheck

HDR = 0x1C; HI = 0x6000; CLK = 4800000; FRAC = 12
VS = 0x842FB0; HL = VS + 16; HR = VS + 16 * 8; TS = VS + 16 * 9; SEQ = TS + 16 * 8; RAM_END = SEQ + 32
SLOTS = (0, 2, 3, 4, 5, 6, 7); DRUM = 1
TICKS_US = 16; UNIT = 1                                # note lengths are stored in MIDI ticks
GUARD = 96                                             # 20 us: a pulse this close to the start of a period starts with it
MAXF = 4096                                            # 853 us: longest PWM period, so a new note never waits longer than two of them
PIECE = MAXF - 256                                     # a longer way to the next pulse is cut into such pieces: the rest is then never shorter
                                                       # than GUARD, which would let every other pulse of a lone voice start early
AHEAD = 5760 << FRAC                                   # 1.2 ms: the origin lies behind every period that is already worked out
u32 = lambda d, a: struct.unpack_from('<I', d, a)[0]
raw = lambda d: (~zlib.crc32(d)) & 0xffffffff

ISR = f'''
isr:
  tloadr r6, =0x8007a0
  tloadrb r0, [r6, #17]
  tshftrs r0, r0, #6
  tjne mine
  tmovs r0, #1
  tjex lr
mine:
  tloadr r7, ={VS:#x}
  tadds r5, r7, #0
  tadds r5, #16
  tmovs r1, #128
  tcmp r0, #2
  tjcs which
  tadds r7, #32
  tadds r5, #112
  tmovs r1, #64
which:
  tstorerb r1, [r6, #17]
  tshftrs r1, r1, #4
  tadds r6, r6, r1
  tmovs r0, #64
  tshftls r0, r0, #8
  tloadr r2, =0x800648
  tstorer r0, [r2, #0]
  tloadr r4, [r5, #0]
  tloadr r3, [r5, #4]
  tloadr r0, [r5, #8]
drums:
  tadds r3, r3, r0
  tmovs r0, #0
  tstorer r0, [r5, #8]
  tmovs r2, #1
  tshftls r2, r2, #24
voice:
  tloadr r0, [r7, #0]
  tsubs r0, r0, r4
  tasrs r1, r0, #{FRAC}
  tcmp r1, #{GUARD}
  tjge later
  tcmp r0, #0
  tjpl due
  tmovs r0, #0
due:
  tloadr r1, [r7, #8]
  tadds r3, r3, r1
  tloadr r1, [r7, #4]
  tadds r0, r0, r1
  tloadr r1, [r7, #12]
  tcmp r1, #0
  tjeq tone
  tjmi 0x1310
  tpush {{r2}}
  tloadr r2, =0x19660d
  tmuls r2, r4
  tshftrs r2, r2, #8
  tands r2, r1
  tadds r0, r0, r2
  tpop {{r2}}
tone:
  tadds r1, r0, r4
  tstorer r1, [r7, #0]
later:
  tcmp r0, r2
  tjcs longer
  tadds r2, r0, #0
longer:
  tadds r7, #16
  tcmp r7, r5
  tjne voice
  tshftrs r2, r2, #{FRAC}
  tshftrs r0, r2, #12
  tshftls r0, r0, #8
  tsubs r2, r2, r0
  tadds r0, r3, #0
  tcmp r0, r2
  tjls fits
  tadds r0, r2, #0
fits:
  tsubs r3, r3, r0
  tstorer r3, [r5, #4]
  tshftls r1, r2, #{FRAC}
  tadds r4, r4, r1
  tstorer r4, [r5, #0]
  tshftls r2, r2, #16
  tadds r2, r2, r0
  tstorer r2, [r6, #0]
  tloadr r6, =0x8007a0
  tloadrb r0, [r6, #17]
  tshftrs r0, r0, #6
  tjne mine
  tjex lr
'''

TWIN = '''
  tpush {{r2}}
  tloadr r2, [r7, #0]
  tshftls r2, r2, #31
  tjeq big
  tshftls r1, r1, #1
  tshftrs r1, r1, #1
  tadds r3, r3, r1
  tloadr r1, [r7, #8]
  tsubs r3, r3, r1
big:
  tloadr r1, [r7, #4]
  tshftrs r1, r1, #1
  tsubs r0, r0, r1
  tshftrs r0, r0, #1
  tshftls r0, r0, #1
  tshftrs r2, r2, #31
  tmovs r1, #1
  tsubs r1, r1, r2
  tadds r0, r0, r1
  tpop {{r2}}
  tj {tone:#x}
'''

WRAP = '''
  tpush {lr}
  tpush {r0, r1, r2, r3, r4, r5, r6, r7}
  tjl 0x1204
  tcmp r0, #0
  tjeq fin
  tmrss r0
  tmov r1, r8
  tmov r2, r9
  tmov r3, sl
  tmov r4, fp
  tmov r5, ip
  tpush {r0, r1, r2, r3, r4, r5}
  tjl 0x220
  tpop {r0, r1, r2, r3, r4, r5}
  tmov r8, r1
  tmov r9, r2
  tmov sl, r3
  tmov fp, r4
  tmov ip, r5
  tmssr r0
fin:
  tpop {r0, r1, r2, r3, r4, r5, r6, r7}
  treti {pc}
'''
ENV = 6; REC = 40                                      # instrument: +0 mean drive * 65536, +2 glide, +3 offset, +4 vibrato, +5 noise or 255 pair of pulses, +6 33 envelope points
SLEEP = 0xFD4 - HI                                     # sleep_us in RAM code, seen from flash code
SC = 0x122DC                                            # S after it has loaded its threshold into r7 (base image)
EARLY51 = 0x2800 - 200 * 16                             # 440 us after a poll: 200 us earlier than S
SCAN_NAPS = (0x6800, 0x6844, 0x688C, 0x68D2, 0x6912)    # its calls in the button scan 0x67EC, 20 us each
TASKS = (0x4514, 0x451C, 0x4520, 0x4524, 0x4528, 0x452C, 0x4530)   # calls of the 100 ms block in the main loop
VIB = 3495254                                           # 218 ms: from here on vibrato, 5.7 Hz, starting in the middle of its swing

def player(mu, A, S, tasks):
    """flash code; A = flash addresses of the tables, S = report filler of the base image"""
    tick = int(round(mu['tick_ms'] * 1000 * TICKS_US))
    return f'''
tick:
  tpush {{r4, r5, r6, r7, lr}}
  tjl {S:#x}
  tloadr r7, ={SEQ:#x}
  tloadr r3, =0x800740
  tloadr r6, [r3, #0]
  tloadr r0, =0x843438
  tloadr r0, [r0, #0]
  tmovs r1, #9
  tands r0, r1
  tcmp r0, #9
  tjeq held
  tmovs r0, #0
  tstorerb r0, [r7, #20]
  tj run
held:
  tloadrb r0, [r7, #20]
  tcmp r0, #1
  tjeq timing
  tjhi run
  tmovs r0, #1
  tstorerb r0, [r7, #20]
  tstorer r6, [r7, #8]
  tj run
timing:
  tloadr r0, [r7, #8]
  tsubs r0, r6, r0
  tloadr r1, =0xf42400
  tcmp r0, r1
  tjcc run
  tmovs r0, #2
  tstorerb r0, [r7, #20]
  tloadr r0, [r7, #0]
  tcmp r0, #0
  tjne halt
  tjl start
  tj run
halt:
  tjl stop
run:
  tloadr r4, [r7, #0]
  tcmp r4, #0
  tjne playing
  tjl 0x9adc
  tpop {{r4, r5, r6, r7, pc}}
playing:
  tloadr r0, ={HR:#x}
  tloadr r0, [r0, #0]
  tloadr r1, ={AHEAD:#x}
  tadds r0, r0, r1
  tstorer r0, [r7, #16]
events:
  tloadr r0, [r7, #4]
  tsubs r0, r6, r0
  tjmi mix
  tloadrb r1, [r4, #1]
  tcmp r1, #255
  tjeq special
  tmovs r5, #7
  tands r5, r1
  tcmp r5, #{DRUM}
  tjeq drum
  tshftrs r1, r1, #3
  tshftls r2, r5, #4
  tloadr r3, ={TS:#x}
  tadds r3, r3, r2
  tstorerb r1, [r3, #12]
  tloadr r0, [r7, #4]
  tstorer r0, [r3, #0]
  tloadrb r0, [r4, #3]
  tloadr r5, ={tick * UNIT:#x}
  tmuls r0, r5
  tstorer r0, [r3, #4]
  tmovs r0, #{REC}
  tmuls r1, r0
  tloadr r5, ={A['ins']:#x}
  tadds r5, r5, r1
  tloadrb r0, [r4, #2]
  tshftls r0, r0, #2
  tloadr r1, ={A['note']:#x}
  tloadr r0, [r1, r0]
  tstorer r0, [r3, #8]
  tloadr r3, ={VS:#x}
  tadds r3, r3, r2
  tloadrb r1, [r5, #2]
  tcmp r1, #1
  tjcc exact
  tjeq slide
  tshftrs r1, r0, #2
  tsubs r0, r0, r1
  tj exact
slide:
  tloadr r1, [r3, #8]
  tcmp r1, #0
  tjne advance
exact:
  tstorer r0, [r3, #4]
  tcmp r2, #0
  tjeq leftone
  tloadrb r0, [r5, #3]
  tshftls r0, r0, #16
  tloadr r1, [r7, #16]
  tadds r0, r0, r1
  tj begin
leftone:
  tloadr r0, [r3, #16]
begin:
  tstorer r0, [r3, #0]
  tj advance
drum:
  tloadr r3, ={HR:#x}
  tloadrb r0, [r4, #2]
  tloadrb r1, [r4, #3]
  tmuls r0, r1
  tshftls r0, r0, #2
  tstorer r0, [r3, #8]
  tstorer r6, [r7, #12]
  tj advance
special:
  tloadrb r0, [r4, #2]
  tcmp r0, #0
  tjeq advance
  tjl stop
  tpop {{r4, r5, r6, r7, pc}}
advance:
  tmovs r0, #1
  tstorerb r0, [r7, #22]
  tloadrb r0, [r4, #0]
  tloadr r1, ={tick:#x}
  tmuls r0, r1
  tloadr r1, [r7, #4]
  tadds r0, r0, r1
  tstorer r0, [r7, #4]
  tadds r4, #4
  tstorer r4, [r7, #0]
  tj events
mix:
  tloadrb r0, [r7, #22]
  tcmp r0, #0
  tjne refresh
  tloadr r0, [r7, #28]
  tsubs r0, r6, r0
  tloadr r1, ={2000 * TICKS_US:#x}
  tcmp r0, r1
  tjcs refresh
  tpop {{r4, r5, r6, r7, pc}}
refresh:
  tmovs r0, #0
  tstorerb r0, [r7, #22]
  tstorer r6, [r7, #28]
  tloadr r0, [r7, #12]
  tsubs r0, r6, r0
  tshftrs r0, r0, #14
  tadds r0, #32
  tcmp r0, #128
  tjls ducked
  tmovs r0, #128
ducked:
  tstorer r0, [r7, #24]
  tmovs r5, #0
wave:
  tjl {S:#x}
  tadds r0, r5, #0
  tjl shape
  tadds r5, #1
  tcmp r5, #{DRUM}
  tjne more
  tmovs r5, #2
more:
  tcmp r5, #8
  tjcc wave
  tpop {{r4, r5, r6, r7, pc}}
shape:
  tpush {{r4, r5, r6, r7, lr}}
  tshftls r1, r0, #4
  tloadr r4, ={TS:#x}
  tadds r4, r4, r1
  tloadr r5, ={VS:#x}
  tadds r5, r5, r1
  tadds r3, r0, #0
  tloadr r0, [r4, #4]
  tloadr r1, [r4, #0]
  tsubs r6, r6, r1
  tcmp r6, r0
  tjcc alive
  tmovs r0, #0
  tstorer r0, [r4, #4]
  tstorer r0, [r5, #8]
  tstorer r0, [r5, #12]
  tmovs r0, #1
  tshftls r0, r0, #30
  tstorer r0, [r5, #4]
  tpop {{r4, r5, r6, r7, pc}}
alive:
  tloadrb r0, [r4, #12]
  tmovs r1, #{REC}
  tmuls r0, r1
  tloadr r1, ={A['ins']:#x}
  tadds r1, r1, r0
  tloadr r2, [r4, #8]
  tloadrb r0, [r1, #4]
  tcmp r0, #0
  tjeq steady
  tloadr r0, ={VIB:#x}
  tcmp r6, r0
  tjcc steady
  tshftrs r0, r6, #1
  tadds r0, r0, r6
  tshftls r0, r0, #10
  tshftrs r0, r0, #24
  tcmp r0, #128
  tjcc rising
  tmovs r7, #255
  tsubs r0, r7, r0
rising:
  tsubs r0, #64
  tshftrs r7, r2, #13
  tmuls r0, r7
  tadds r2, r2, r0
steady:
  tloadr r0, [r5, #4]
  tsubs r2, r2, r0
  tjeq tuned
  tasrs r7, r2, #2
  tjne glide
  tadds r7, r2, #0
glide:
  tadds r0, r0, r7
  tstorer r0, [r5, #4]
tuned:
  tshftrs r2, r6, #17
  tcmp r2, #32
  tjcc moving
  tmovs r2, #{ENV + 32}
  tloadrb r0, [r1, r2]
  tj sized
moving:
  tadds r2, r1, r2
  tloadrb r0, [r2, #{ENV}]
  tloadrb r2, [r2, #{ENV + 1}]
  tsubs r2, r2, r0
  tshftls r7, r6, #15
  tshftrs r7, r7, #27
  tmuls r2, r7
  tshftls r0, r0, #5
  tadds r0, r0, r2
  tshftrs r0, r0, #5
sized:
  tloadrh r2, [r1, #0]
  tmuls r0, r2
  tshftrs r0, r0, #8
  tcmp r3, #0
  tjeq full
  tcmp r3, #7
  tjeq full
  tloadr r7, ={SEQ:#x}
  tloadr r2, [r7, #24]
  tmuls r0, r2
  tshftrs r0, r0, #7
full:
  tloadr r2, [r5, #4]
  tshftrs r2, r2, #{FRAC}
  tmuls r0, r2
  tshftrs r0, r0, #16
  tloadrb r2, [r1, #5]
  tcmp r2, #128
  tjcs pair
  tstorer r0, [r5, #8]
  tshftls r2, r2, #16
  tstorer r2, [r5, #12]
  tpop {{r4, r5, r6, r7, pc}}
pair:
  tshftrs r2, r0, #2
  tsubs r0, r0, r2
  tmovs r1, #1
  tshftls r1, r1, #31
  tors r2, r1
  tstorer r2, [r5, #12]
  tstorer r0, [r5, #8]
  tpop {{r4, r5, r6, r7, pc}}
start:
  tpush {{r4, r5, lr}}
  tjl stop
  tmovs r0, #0
  tloadr r1, ={VS:#x}
  tloadr r2, ={SEQ:#x}
wipe:
  tstorer r0, [r1, #0]
  tadds r1, #4
  tcmp r1, r2
  tjcc wipe
  tmovs r0, #1
  tshftls r0, r0, #30
  tloadr r1, ={VS:#x}
  tstorer r0, [r1, #4]
  tadds r1, #32
  tmovs r2, #6
quiet:
  tstorer r0, [r1, #4]
  tadds r1, #16
  tsubs r2, #1
  tjne quiet
  tsubs r0, r6, r0
  tstorer r0, [r7, #12]
  tloadr r0, ={A['song']:#x}
  tstorer r0, [r7, #0]
  tstorer r6, [r7, #4]
  tloadr r4, =0x800780
  tmovs r5, #48
  tloadrb r0, [r4, #0]
  tbclrs r0, r5
  tstorerb r0, [r4, #0]
  tmovs r0, #{48000000 // CLK - 1}
  tstorerb r0, [r4, #2]
  tloadr r0, ={480 << 16:#x}
  tloadr r3, =0x8007a4
  tstorer r0, [r3, #0]
  tstorer r0, [r3, #4]
  tmovs r1, #192
  tstorerb r1, [r3, #13]
  tloadrb r0, [r3, #12]
  tors r0, r1
  tstorerb r0, [r3, #12]
  tloadr r3, =0x800640
  tmovs r1, #64
  tloadrb r0, [r3, #1]
  tors r0, r1
  tstorerb r0, [r3, #1]
  tloadrb r0, [r4, #0]
  tors r0, r5
  tstorerb r0, [r4, #0]
  tpop {{r4, r5, pc}}
stop:
  tpush {{r4, r5, lr}}
  tmovs r0, #0
  tstorer r0, [r7, #0]
  tloadr r3, =0x800640
  tmovs r1, #64
  tloadrb r0, [r3, #1]
  tbclrs r0, r1
  tstorerb r0, [r3, #1]
  tloadr r4, =0x800780
  tmovs r5, #48
  tloadrb r0, [r4, #0]
  tbclrs r0, r5
  tstorerb r0, [r4, #0]
  tloadr r3, =0x8007a4
  tmovs r1, #192
  tloadrb r0, [r3, #12]
  tbclrs r0, r1
  tstorerb r0, [r3, #12]
  tstorerb r1, [r3, #13]
  tmovs r0, #23
  tstorerb r0, [r4, #2]
  tloadr r0, =0x27100000
  tstorer r0, [r3, #0]
  tstorer r0, [r3, #4]
  tloadrb r0, [r4, #0]
  tors r0, r5
  tstorerb r0, [r4, #0]
  tpop {{r4, r5, pc}}
''', f'''
outpkt:
  tpush {{r4, r5, r6, r7, lr}}
  tloadr r7, ={SEQ:#x}
  tloadrb r1, [r0, #3]
  tloadrb r2, [r0, #4]
  tloadrb r3, [r7, #21]
  tcmp r3, #2
  tjne closed
  tcmp r1, #255
  tjeq service
closed:
  tmovs r4, #0
  tcmp r3, #1
  tjeq second
  tcmp r1, #165
  tjne rumble
  tcmp r2, #90
  tjne rumble
  tmovs r4, #1
  tj rumble
second:
  tcmp r1, #90
  tjne rumble
  tcmp r2, #165
  tjne rumble
  tmovs r4, #2
rumble:
  tstorerb r4, [r7, #21]
  tadds r0, r1, #0
  tadds r1, r2, #0
  tcmp r4, #2
  tjne normal
  tmovs r0, #0
  tmovs r1, #0
normal:
  tmovs r2, #0
  tjl 0x9aa4
  tpop {{r4, r5, r6, r7, pc}}
service:
  tmovs r0, #0
  tstorerb r0, [r7, #21]
  tloadr r3, =0x800740
  tloadr r6, [r3, #0]
  tcmp r2, #0
  tjeq end
  tjl @start@
  tpop {{r4, r5, r6, r7, pc}}
end:
  tjl @stop@
  tpop {{r4, r5, r6, r7, pc}}
S51:
  tpush {{r0, r1, r2, r3, r4, r5, r6, r7, lr}}
  tloadr r7, ={SEQ:#x}
  tloadr r7, [r7, #0]
  tcmp r7, #0
  tloadr r7, =0x2800
  tjeq usual
  tloadr r7, ={EARLY51:#x}
usual:
  tj {SC:#x}
pre_51f4:
  tpush {{lr}}
  tjl S51
  tjl 0x51f4
  tpop {{pc}}
scan:
  tpush {{lr}}
  tjl 0x67ec
  tjl {S:#x}
  tpop {{pc}}
pre_6ce8:
  tpush {{lr}}
  tjl {S:#x}
  tjl 0x6ce8
  tpop {{pc}}
pre_6d0c:
  tpush {{lr}}
  tjl {S:#x}
  tjl 0x6d0c
  tjl {S:#x}
  tpop {{pc}}
nap:
  tpush {{lr}}
  tjl {S:#x}
  tjl {SLEEP:#x}
  tpop {{pc}}
''' + ''.join(f'''
pre_{t:x}:
  tpush {{lr}}
  tjl {S:#x}
  tjl {t:#x}
  tpop {{pc}}
''' for t in tasks)

def tables(mu):
    ins = b''
    for i in mu['instruments']: ins += struct.pack('<HBBBB', i['level'], i['glide'], i['offset'], i['vibrato'], i['noise']) + bytes(i['env']) + bytes(REC - ENV - 33)
    note = b''.join(struct.pack('<I', p) for p in mu['periods'])
    ev = sorted(mu['events'], key=lambda e: e[0]); song = b''
    if ev[0][0] > 0: raise Exception('the song must start with an event at 0')
    for k, (t, v, i, p, d) in enumerate(ev):
        assert v == DRUM or v in SLOTS and v | i << 3 != 255
        n = (ev[k + 1][0] if k + 1 < len(ev) else t + 96) - t; first = min(n, 255); song += bytes([first, v | i << 3, p, d]); n -= first
        while n: first = min(n, 255); song += bytes([first, 255, 0, 0]); n -= first
    return dict(ins=ins, note=note, song=song + bytes([0, 255, 1, 0]))

def call_target(img, a):
    hi, lo = struct.unpack_from('<HH', img, a); d = ((hi & 0x7ff) << 11 | lo & 0x7ff) << 1; return a + 4 + (d - (1 << 23) if d >> 22 else d)

def flash_code(mu, A, S, tasks, base, img):
    """two pieces with a literal pool each, the reach of a literal load is 1 KB"""
    one, two = player(mu, A, S, tasks); c1, L1 = assemble(one, base, img); b2 = base + len(c1) + (-len(c1) % 4)
    c2, L2 = assemble(two.replace('@start@', '%#x' % L1['start']).replace('@stop@', '%#x' % L1['stop']), b2, img)
    return c1 + bytes(b2 - base - len(c1)) + c2, {**{k: v for k, v in L1.items() if k[0] != '_'}, **{k: v for k, v in L2.items() if k[0] != '_'}}, [(base, base + len(c1)), (b2, b2 + len(c2))]

def build(mu, out, verbose=False):
    fw = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'firmware')
    b = open(os.path.join(fw, '2c_wired_v106_base.dat'), 'rb').read(); stock_img = open(os.path.join(fw, '2c_wired_v106.dat'), 'rb').read()[HDR:]
    img = bytearray(b[HDR:]); size = u32(img, 0x18); assert raw(bytes(img[:size])) == 0
    img = img[:size] + bytearray(0x9000)
    S = call_target(img, 0x4504); tasks = [call_target(img, a) for a in TASKS]; assert 0x122B4 <= S < size and all(0x6000 < t < 0x9000 for t in tasks), [hex(t) for t in tasks]
    T = tables(mu); base = size; names = ['ins', 'note', 'song']; A = {k: 0x18000 + 4 * i for i, k in enumerate(names)}
    code, L, parts = flash_code(mu, A, S, tasks, base, bytes(img))     # sizes do not depend on the addresses
    a = base + len(code); a += -a % 4
    for k in names: A[k] = a + HI; a += len(T[k]); a += -a % 4
    n = len(code); code, L, parts = flash_code(mu, A, S, tasks, base, bytes(img)); assert len(code) == n
    img[base:base + n] = code
    for k in names: img[A[k] - HI:A[k] - HI + len(T[k])] = T[k]
    new_size = a + 4
    # RAM code: the interrupt handler and its wrapper
    isr, LI = assemble(ISR, 0x1204, bytes(img)); assert len(isr) <= 0x12B8 - 0x1204, 'handler too long: %d' % len(isr)
    assert img[0x1204:0x1208].hex() == '70658160' and img[0x12B4:0x12B6].hex() == '706d'
    img[0x1204:0x1204 + len(isr)] = isr
    twin, _ = assemble(TWIN.format(tone=LI['tone']), 0x1310, bytes(img)); assert len(twin) <= 0x136C - 0x1310 and img[0x1310:0x1314].hex() == '1065130b' and img[0x135C:0x135E].hex() == '106d'      # stock function that sets the 32 kHz timer, nothing calls or points to it
    img[0x1310:0x1310 + len(twin)] = twin
    assert img[0x1F0:0x206].hex() == '0065ff64d86b41064a0653065c0665063f6400900d98'     # push lr, r0-r7, SPSR, r8-r12; call 0x220
    wr, _ = assemble(WRAP, 0x1F0, bytes(img)); assert len(wr) == 0x30, len(wr); img[0x1F0:0x220] = wr
    # main loop: tick instead of the rumble task (which tick calls when nothing plays), report filler before every 100 ms task
    assert img[0x24B6:0x24BA] == tjl(0x24B6, 0x9ADC); img[0x24B6:0x24BA] = tjl(0x24B6, L['tick'])
    for at, t in zip(TASKS, tasks): assert img[at:at + 4] == tjl(at, t); img[at:at + 4] = tjl(at, L['pre_%x' % t])
    # button scan and the 40 ms task behind it (both in 0x727C), stick processing
    for at in SCAN_NAPS: assert call_target(img, at) == SLEEP, hex(at); img[at:at + 4] = tjl(at, L['nap'])
    for at, old, new in ((0x72C2, 0x67EC, 'scan'), (0x72AE, 0x6CE8, 'pre_6ce8'), (0x72B8, 0x6D0C, 'pre_6d0c')): assert call_target(img, at) == old, hex(at); img[at:at + 4] = tjl(at, L[new])
    assert img[S:SC].hex() == 'ff65' + img[S + 2:S + 4].hex() + img[S + 4:SC].hex() and img[SC:SC + 2] == img[0x122DC:0x122DE] and u32(img, (S + 2 + 4 & ~3) + img[S + 2] * 4) == 0x2800      # S: push r0-r7, lr; r7 = 640 us; branch to SC
    p5 = call_target(img, 0x4500); assert call_target(img, p5 + 6) == 0x51F4; img[0x4500:0x4504] = tjl(0x4500, L['pre_51f4'])
    # rumble packets: outpkt passes them on to 0x9AA4 exactly like the stock code, unless the service mode is unlocked
    assert img[0x8B24:0x8B32].hex() == '00a300a118ec00a20090ba9fed87'
    img[0x8B24:0x8B28] = tjl(0x8B24, L['outpkt']); j, _ = assemble('  tj 0x8b0e\n', 0x8B28, bytes(img)); img[0x8B28:0x8B2A] = j[:2]
    ranges = [(0x1F0, 0x220), (0x1204, 0x1204 + len(isr)), (0x1310, 0x1310 + len(twin))] + parts; amb, bad = enccheck(stock_img, bytes(img), ranges)
    assert not bad, 'encodings the stock compiler never uses: %s' % {t: '%04x' % amb[t][0] for t in bad}
    struct.pack_into('<I', img, 0x18, new_size); struct.pack_into('<I', img, new_size - 4, raw(bytes(img[:new_size - 4])))
    assert raw(bytes(img[:new_size])) == 0
    dl = (new_size + 0xFF) & ~0xFF; assert HI + dl <= 0x3F000, 'runs into the update buffer'; assert RAM_END <= 0x843130 - 0x40
    h = bytearray(b[:HDR]); struct.pack_into('<I', h, 8, dl); open(out, 'wb').write(bytes(h) + bytes(img[:dl]))
    print('handler %d bytes; code 0x%x-0x%x (%d); tables %s; RAM to 0x%x; image 0x%x, flash up to 0x%x -> %s' % (len(isr), base, base + n, n, ' '.join('%s %d' % (k, len(T[k])) for k in names), RAM_END, new_size, HI + dl, out))
    if verbose:
        for lo, hi in ranges:
            q = lo
            while q < hi: k, t, _ = decode(bytes(img), q); print('%05x: %s' % (q, t)); q += k
    return bytes(img[:dl]), L, A
if __name__ == '__main__':
    build(json.load(open(sys.argv[1])), sys.argv[2], '--list' in sys.argv)
