// Runs the real main loop of the controller firmware with a model of the chip around it: timer, flash cache, ADC, endpoint 4,
// flash over SPI, divider, PWM interrupt. The host asks for a report every millisecond; every time the endpoint is empty the
// program notes which code kept the report filler away. No controller needed.
// EDGES=<file> saves every PWM period of the motors (int64 start in cycles, uint32 max << 16 | compare, uint32 0 right / 1 left).
// WANTS=<due hex>,<drums hex> (labels of the handler) adds the pulses the voices asked for: uint32 width in cycles, uint32 2 + slot, 3 = drum.
// usage: loopemu <image.dat> <table.bin> <flash dump> <filler hex> <tick hex> <seconds> <song 0/1> <miss cost, cycles> <analog register access, cycles> <ways> [seed]
using System; using System.Collections.Generic; using System.IO; using System.Linq;
static class P {
  static byte[] ram = new byte[0x4000], flash = new byte[0x80000], io = new byte[0x1000]; static int[] T; static uint[] r = new uint[16]; static int n, z, c, v, img;
  static uint bankSp = 0x843130, bankLr, spsr, cpsr = 0x13; static bool inIrq; static long cyc; static ulong lastMul; static int missCost, ways, sets, analogCost, irqExtra; static long analogReady; static uint[] tag; static int[] age; static int clock; static long lineMiss;
  static bool ep4; static long nextPoll; static double pollBase, pollCycles = 48000, jitter; static Random rng; static int polls, misses; static List<double> missAt = new(); static uint div0, div1; static int divMode; static long adcAt = long.MaxValue; static uint adcBuf;
  static int spiStage; static uint spiAddr; static byte spiLatch, spiCmd; static Dictionary<long, (int n, double sum, double max)> gaps = new(); static long sEnd; static uint sFrom; static int gainShown, channel; static List<double> waits = new(); static double noise; static uint keys; static List<double> errs = new(); static List<long> errT = new(); static double[] adcBase = new double[16]; static long recomputed; static bool measuring, normal; static long loopStart0; static uint trace; static List<(long t, uint f, uint from)> path = new(); static int shown;
  static uint filler, tick; static List<(long t, uint lr)> calls = new(); static long lastFill;
  static Dictionary<string, (int n, double sum, double max)> why = new(); static Dictionary<uint, (long start, uint ret, uint sp)> open = new(); static Dictionary<uint, List<double>> dur = new(); static HashSet<uint> watch = new();
  static double us(long x) => x / 48.0;
  // PWM4 (index 0, right motor) and PWM5 (1, left): max/compare written now count from the next period on, the end of a period sets the frame status
  static readonly long[] pwmEnd = new long[2]; static readonly bool[] pwmRun = new bool[2], fresh = new bool[2]; static long stale, periods; static double spare = 1e9; static bool src14, srcEdge; static List<(long t, uint w, byte ch)> edges; static uint wantDue, wantDrum;
  // the pulses that the voices ask for, before the handler fits them into periods: start and width in cycles, voice slot + 2; long pulses of the drums as slot 1
  static void Want(uint pc) { int ch = r[6] == 0x8007a4 ? 0 : 1; if (pc == wantDue) edges.Add((pwmEnd[ch] + (long)((int)r[0] / 4096.0 * (io[0x782] + 1)), (Ld(r[7] + 12, 4) >> 31 != 0 && (Ld(r[7], 4) & 1) != 0 ? Ld(r[7] + 12, 4) & 0x7fffffff : Ld(r[7] + 8, 4)) * (io[0x782] + 1u), (byte)(2 + (r[7] - 0x842fb0) / 16))); else if (r[0] != 0) edges.Add((pwmEnd[ch], r[0] * (io[0x782] + 1u), 3)); }
  static void Latch(int ch, long at) { uint w = BitConverter.ToUInt32(io, 0x7a4 + 4 * ch); long max = w >> 16; if (max == 0) max = 65536; pwmEnd[ch] = at + max * (io[0x782] + 1); if (measuring) { periods++; if (!fresh[ch]) stale++; edges?.Add((at, w, (byte)ch)); } fresh[ch] = false; }
  static void Pwm() { for (int ch = 0; ch < 2; ch++) { if ((io[0x780] & 0x10 << ch) == 0) { pwmRun[ch] = false; continue; } if (!pwmRun[ch]) { pwmRun[ch] = true; Latch(ch, cyc); }
      while (cyc >= pwmEnd[ch]) { io[0x7b1] |= (byte)(0x40 << ch); if ((io[0x7b0] & 0x40 << ch) != 0) src14 = true; Latch(ch, pwmEnd[ch]); } } }
  static void Host() { // the host takes the report or finds nothing
    polls++; if (ep4) { ep4 = false; if (measuring) waits.Add(us(cyc - lastFill)); } else if (measuring) { misses++; missAt.Add((cyc - loopStart0) / 48000.0);
      // longest time without the filler in the last millisecond
      long best = 0; uint a = 0, b = 0; long from = cyc - 48000; for (int i = calls.Count - 1; i > 0 && calls[i].t > from; i--) { long g = calls[i].t - Math.Max(calls[i - 1].t, from); if (g > best) { best = g; a = calls[i - 1].lr; b = calls[i].lr; } }
      if (calls.Count > 0 && cyc - calls[^1].t > best) { best = cyc - calls[^1].t; a = calls[^1].lr; b = 0; }
      string k = string.Format("{0:x} -> {1:x}", a - 0x6000, b == 0 ? 0 : b - 0x6000); why.TryGetValue(k, out var w); why[k] = (w.n + 1, w.sum + us(best), Math.Max(w.max, us(best))); }
    pollBase += pollCycles; nextPoll = (long)pollBase + (long)((rng.NextDouble() * 2 - 1) * jitter); }
  static void Line(uint a) { uint l = a >> 5; int s = (int)(l % (uint)sets) * ways; for (int i = 0; i < ways; i++) if (tag[s + i] == l) { age[s + i] = ++clock; return; } int o = 0; for (int i = 1; i < ways; i++) if (age[s + i] < age[s + o]) o = i; tag[s + o] = l; age[s + o] = ++clock; cyc += missCost; lineMiss++; }
  static uint IoR(uint a, int k) {
    if (a == 0x800740) return (uint)(0x20000000 + cyc / 3); if (a == 0x800124) return ep4 ? 1u : 0u; if (a == 0x8000ba) return cyc < analogReady ? 1u : 0u; if (a == 0x800660 || a == 0x80000d) return 0;
    if (a == 0x80000c) { byte q = spiLatch; if (spiStage >= 5) spiLatch = flash[spiAddr++ & 0x7ffff]; return q; }
    if (a == 0x800664) return div1 == 0 ? 0 : (divMode & 1) == 1 ? div0 / div1 : (uint)((int)div0 / (int)div1); if (a == 0x800668) return div1 == 0 ? 0 : (divMode & 1) == 1 ? div0 % div1 : (uint)((int)div0 % (int)div1);
    if (a == 0x8006fc) return (uint)(lastMul >> 32); if (a >= 0x800500 && a < 0x800528 && (a & 7) == 0) return 0xff;
    uint x = 0; for (int i = 0; i < k; i++) x |= (uint)io[(a + i) & 0xfff] << 8 * i; return x; }
  static void IoW(uint a, int k, uint x) {
    if (a == 0x800124) { if ((x & 1) == 1) { ep4 = true; lastFill = cyc; if (measuring) { uint est = BitConverter.ToUInt32(ram, 0x3d20); double pred = (int)(est + 16000 - (uint)(0x20000000 + cyc / 3)) * 3.0 + cyc; double e = us((long)pred - nextPoll); if (Math.Abs(e) < 900) { errs.Add(e); errT.Add(cyc); } } } return; } if (a == 0x8007b1) { io[0x7b1] &= (byte)~x; return; } if (a == 0x800648) { if ((x & 0x4000) != 0) src14 = false; return; }
    if (a == 0x8007a4 || a == 0x8007a8) { int ch = a == 0x8007a4 ? 0 : 1; if (measuring && inIrq) spare = Math.Min(spare, us(pwmEnd[ch] - cyc)); fresh[ch] = true; }
    if (a == 0x8000ba && x != 0) { analogReady = cyc + analogCost; return; }
    if (a == 0x800664) { div0 = x; return; } if (a == 0x800668) { div1 = x; return; } if (a == 0x800660) { divMode = (int)x; return; }
    if (a == 0x80000d) { if ((x & 1) == 1) spiStage = 0; return; }
    if (a == 0x80000c) { if (spiStage == 0) { spiCmd = (byte)x; spiAddr = 0; spiStage = 1; spiLatch = 0; } else if (spiStage < 4) { spiAddr = spiAddr << 8 | (x & 255); spiStage++; } else { if (spiCmd == 3 || spiCmd == 11) { spiLatch = flash[spiAddr++ & 0x7ffff]; spiStage = 5; } } return; }
    if (a == 0x800b08) adcBuf = 0x840000 | x & 0x3fff; if (a == 0x800b10 && (x & 4) != 0) adcAt = cyc + 30 * 48;
    for (int i = 0; i < k; i++) io[(a + i) & 0xfff] = (byte)(x >> 8 * i); }
  static uint Ld(uint a, int k) { if (a % k != 0) throw new Exception($"unaligned load {a:x} at {r[15]:x}");
    if (a >= 0x840000 && a < 0x844000) { a -= 0x840000; return k == 4 ? BitConverter.ToUInt32(ram, (int)a) : k == 2 ? BitConverter.ToUInt16(ram, (int)a) : ram[a]; }
    if (a < 0x2500) return k == 4 ? BitConverter.ToUInt32(ram, (int)a) : k == 2 ? BitConverter.ToUInt16(ram, (int)a) : ram[a];
    if (a < 0x80000) { Line(a); return k == 4 ? BitConverter.ToUInt32(flash, (int)a) : k == 2 ? BitConverter.ToUInt16(flash, (int)a) : flash[a]; } return IoR(a, k); }
  static void St(uint a, int k, uint x) { if (a % k != 0) throw new Exception($"unaligned store {a:x} at {r[15]:x}"); if (a >= 0x840000 && a < 0x844000) { a -= 0x840000; for (int i = 0; i < k; i++) ram[a + i] = (byte)(x >> 8 * i); } else if (a < 0x80000) throw new Exception($"store to flash {a:x} at {r[15]:x}"); else IoW(a, k, x); }
  static uint NZ(uint x) { n = (int)(x >> 31); z = x == 0 ? 1 : 0; return x; }
  static uint Add(uint a, uint b, uint ci) { ulong t = (ulong)a + b + ci; uint x = (uint)t; c = (int)(t >> 32 & 1); v = (int)((~(a ^ b) & (a ^ x)) >> 31); return NZ(x); }
  static void Step(ref uint pc) {
    if (pc >= 0x2500) Line(pc); int off = (int)(pc < 0x2500 ? pc : pc - 0x6000); int q = off / 2 * 5; int op = T[q], a = T[q + 1], b = T[q + 2], d = T[q + 3], im = T[q + 4]; uint nx = pc + 2; int cy = 1; r[15] = pc;
    switch (op) {
      case 1: r[14] = pc + 4 | 1; nx = (uint)(pc + im); cy = 4; if (trace != 0 && !inIrq) path.Add((cyc, nx, pc)); if (watch.Contains(nx)) open[nx] = (cyc, pc + 4, r[13]); if (nx == filler) { calls.Add((cyc, pc + 4)); if (measuring && sEnd > 0) { double g = us(cyc - sEnd); long key = (long)sFrom << 32 | (pc + 4); gaps.TryGetValue(key, out var w0); gaps[key] = (w0.n + 1, w0.sum + g, Math.Max(w0.max, g)); } sFrom = pc + 4; } break;
      case 2: nx = (uint)(pc + im); cy = 3; break;
      case 3: nx = r[a] & ~1u; cy = 3; Ret(nx); break;
      case 4: { bool t = a switch { 0 => z == 1, 1 => z == 0, 2 => c == 1, 3 => c == 0, 4 => n == 1, 5 => n == 0, 6 => v == 1, 7 => v == 0, 8 => c == 1 && z == 0, 9 => c == 0 || z == 1, 10 => n == v, 11 => n != v, 12 => z == 0 && n == v, _ => z == 1 || n != v }; if (t) { nx = (uint)(pc + im); cy = 3; } break; }
      case 5: { int m = a, cnt = System.Numerics.BitOperations.PopCount((uint)m); r[13] -= (uint)(4 * cnt); uint s = r[13]; for (int i = 0; i < 15; i++) if ((m >> i & 1) != 0) { St(s, 4, r[i]); s += 4; } cy = 1 + cnt; break; }
      case 6: { int m = a; uint s = r[13]; int cnt = 0; for (int i = 0; i < 16; i++) if ((m >> i & 1) != 0) { uint x = Ld(s, 4); s += 4; cnt++; if (i == 15) { nx = x & ~1u; cnt += 2; } else r[i] = x; } r[13] = s; cy = 1 + cnt; if ((m >> 15 & 1) != 0) Ret(nx); break; }
      case 7: { uint x = Ld(r[13], 4); r[13] += 4; nx = x & ~1u; cpsr = spsr & 0xff; n = (int)(spsr >> 31); z = (int)(spsr >> 30 & 1); c = (int)(spsr >> 29 & 1); v = (int)(spsr >> 28 & 1); (r[13], bankSp) = (bankSp, r[13]); (r[14], bankLr) = (bankLr, r[14]); inIrq = false; cy = 6; break; }
      case 8: r[a] = Ld(b == 15 ? (pc + 4 & ~3u) + (uint)im : r[b] + (uint)im, d); cy = 2; break;
      case 9: St(r[b] + (uint)im, d, r[a]); cy = 2; break;
      case 10: r[a] = Ld(r[b] + r[im], d); cy = 2; break;
      case 11: St(r[b] + r[im], d, r[a]); cy = 2; break;
      case 12: { uint s = r[a]; for (int i = 0; i < 8; i++) if ((b >> i & 1) != 0) { r[i] = Ld(s, 4); s += 4; cy++; } r[a] = s; break; }
      case 13: { uint s = r[a]; for (int i = 0; i < 8; i++) if ((b >> i & 1) != 0) { St(s, 4, r[i]); s += 4; cy++; } r[a] = s; break; }
      case 14: r[a] = NZ((uint)im); break;
      case 15: if (a == 15) nx = r[b] & ~1u; else r[a] = r[b]; break;
      case 16: r[a] = Add(r[b], (uint)im, 0); break; case 17: r[a] = Add(r[b], r[d], 0); break; case 18: r[a] = Add(r[b], ~(uint)im, 1); break; case 19: r[a] = Add(r[b], ~r[d], 1); break;
      case 20: r[a] = (b == 15 ? pc + 4 & ~3u : r[b]) + (uint)im; break;
      case 21: if (a == 15) { nx = pc + 4 + r[b] & ~1u; cy = 3; } else r[a] += r[b]; break;
      case 22: Add(r[a], ~(uint)im, 1); break; case 23: Add(r[a], ~r[b], 1); break;
      case 24: case 25: case 26: case 27: case 28: case 29: { uint x = (op & 1) == 0 ? r[b] : r[a]; int s = (op & 1) == 0 ? im : (int)(r[b] & 255); int k = op & ~1; if (s != 0) { if (k == 24) { c = s <= 32 ? (int)(x >> 32 - s & 1) : 0; if (s == 32) c = (int)(x & 1); x = s < 32 ? x << s : 0; } else if (k == 26) { c = s <= 32 ? (int)(x >> s - 1 & 1) : 0; x = s < 32 ? x >> s : 0; } else { int y = (int)x; s = Math.Min(s, 31); c = y >> s - 1 & 1; x = (uint)(y >> s); } } r[a] = NZ(x); break; }
      case 30: cpsr = r[a] & 0xff; n = (int)(r[a] >> 31); z = (int)(r[a] >> 30 & 1); c = (int)(r[a] >> 29 & 1); v = (int)(r[a] >> 28 & 1); break; case 31: r[a] = cpsr | (uint)n << 31 | (uint)z << 30 | (uint)c << 29 | (uint)v << 28; break; case 32: spsr = r[a]; break; case 33: r[a] = spsr; break; case 34: break;
      case 40: r[a] = NZ(r[a] & r[b]); break; case 41: r[a] = NZ(r[a] | r[b]); break; case 42: r[a] = NZ(r[a] ^ r[b]); break; case 43: r[a] = NZ(r[a] & ~r[b]); break;
      case 44: lastMul = (ulong)r[a] * r[b]; r[a] = NZ((uint)lastMul); break; case 45: NZ(r[a] & r[b]); break; case 46: r[a] = Add(r[a], r[b], (uint)c); break; case 47: r[a] = Add(r[a], ~r[b], (uint)c); break;
      case 48: r[a] = Add(0, ~r[b], 1); break; case 49: r[a] = NZ(~r[b]); break; case 50: Add(r[a], r[b], 0); break; case 51: { int s = (int)(r[b] & 31); r[a] = NZ(s == 0 ? r[a] : r[a] >> s | r[a] << 32 - s); break; }
      default: throw new Exception($"unknown instruction at {pc:x}"); }
    cyc += cy; pc = nx; }
  static void Traced(long start) { double u = us(cyc - start); if (measuring && (u > 250 && shown < 4 || u < 200 && !normal)) {
      var g = path.Where(x => x.t >= start).GroupBy(x => x.f).Select(x => string.Format("{0:x}*{1}", x.Key < 0x2500 ? x.Key : x.Key - 0x6000, x.Count()));
      if (u > 250) shown++; else normal = true; Console.WriteLine("   {0:x} {1} {2:F0} us at {3:F1} ms: {4}", trace - 0x6000, u > 250 ? "took" : "normally takes", u, (start - loopStart0) / 48000.0, string.Join(" ", g)); } path.Clear(); }
  static void Ret(uint nx) { if (nx == sFrom && !inIrq) sEnd = cyc; foreach (var kv in open) if (kv.Value.ret == nx && r[13] >= kv.Value.sp) { if (trace == kv.Key && !inIrq) Traced(kv.Value.start); if (measuring) { if (!dur.TryGetValue(kv.Key, out var l)) dur[kv.Key] = l = new(); l.Add(us(cyc - kv.Value.start)); } open.Remove(kv.Key); break; } }
  static void Main(string[] A) {
    var dat = File.ReadAllBytes(A[0]); var im = dat.AsSpan(0x1c).ToArray(); var tb = File.ReadAllBytes(A[1]); T = new int[tb.Length / 4]; Buffer.BlockCopy(tb, 0, T, 0, tb.Length); var fd = File.ReadAllBytes(A[2]); Array.Copy(fd, flash, Math.Min(fd.Length, flash.Length)); Array.Copy(im, 0, flash, 0x6000, im.Length);
    filler = Convert.ToUInt32(A[3], 16) + 0x6000; tick = Convert.ToUInt32(A[4], 16) + 0x6000; double sec = double.Parse(A[5]); bool song = A[6] == "1"; missCost = int.Parse(A[7]); analogCost = int.Parse(A[8]); ways = int.Parse(A[9]); int seed = A.Length > 10 ? int.Parse(A[10]) : 0;
    sets = 64 / ways; tag = Enumerable.Repeat(uint.MaxValue, 64).ToArray(); age = new int[64]; Array.Copy(im, 0, ram, 0, 0x2500); Array.Copy(im, 0x120c0, ram, 0x2e00, 0x1ac);
    foreach (uint f in new uint[] { 0x53d0, 0x67ec, 0x51f4, 0x93b4, 0x71d8, 0x9adc, 0x6ce8, 0x6d0c, 0x727c, 0x7518, 0x58b0, 0x90e0, 0x8ae8, 0x8a88, 0x6e94, 0x70f8, 0x7154, 0x6fec, 0x706c }) watch.Add(f + 0x6000); watch.Add(tick); watch.Add(filler);
    uint pc = 0xA41C; r[13] = 0x844000; r[14] = 0x7ffffff1; rng = new Random(seed + 1); double E(string k, double d) { var x = Environment.GetEnvironmentVariable(k); return x == null ? d : double.Parse(x, System.Globalization.CultureInfo.InvariantCulture); } jitter = E("JITTER_US", 7) * 48; noise = E("NOISE", 0); irqExtra = (int)E("IRQ_EXTRA", 0); keys = Convert.ToUInt32(Environment.GetEnvironmentVariable("KEYS") ?? "0", 16); { var bs = Environment.GetEnvironmentVariable("ADC"); for (int i = 0; i < 16; i++) adcBase[i] = 0x900; if (bs != null) { var q = bs.Split(',').Select(x => double.Parse(x, System.Globalization.CultureInfo.InvariantCulture)).ToArray(); for (int i = 0; i < q.Length; i++) adcBase[i + 1] = q[i]; } } pollCycles = 48000 * (1 + E("DRIFT_PPM", 20) * 1e-6); nextPoll = 48000; long steps = 0; srcEdge = E("SRC_EDGE", 0) != 0; if (Environment.GetEnvironmentVariable("EDGES") != null) edges = new(); { var q = (Environment.GetEnvironmentVariable("WANTS") ?? "0,0").Split(','); wantDue = Convert.ToUInt32(q[0], 16); wantDrum = Convert.ToUInt32(q[1], 16); } bool loop = false; long loopStart = 0; var skip = new HashSet<uint> { 0x136c, 0x136c + 0x6000, 0x9e00 + 0x6000 };
    long end = long.MaxValue, press = long.MaxValue, warm = 0;
    while (cyc < end) {
      if (skip.Contains(pc) || loop && pc == 0xD06C) { pc = r[14] & ~1u; continue; }   // 706c reboots when the mode switch, which is not modelled, seems to move
      if (!loop && pc == 0xA4E8) { loop = true; loopStart = cyc; loopStart0 = cyc; { var tv = Environment.GetEnvironmentVariable("TRACE"); if (tv != null) trace = Convert.ToUInt32(tv, 16) + 0x6000; } warm = cyc + 48000L * (song ? 1700 : 300); end = warm + (long)(sec * 48e6); press = song ? cyc + 48000L * 200 : long.MaxValue; ram[0x34f8] = 1; ram[0x34e4] = 2; ram[0x2e38] = 0; pollBase = cyc + 48000 + seed * 4801; nextPoll = (long)pollBase; Console.WriteLine("main loop reached after {0:F1} ms of start-up, stack {1:x}", cyc / 48000.0, r[13]); }
      if (loop) {
        if (cyc >= nextPoll) Host(); if (!measuring && cyc > warm) { measuring = true; polls = 0; misses = 0; lineMiss = 0; }
        if (pc == tick && cyc > press && cyc < press + 48000L * 1200) ram[0x3438] |= 9;
        if (calls.Count > 60000) calls.RemoveRange(0, 50000); }
      if (cyc >= adcAt) { adcAt = long.MaxValue; for (uint i = 0; i < 16; i += 4) { double g = 0; for (int j = 0; j < 6; j++) g += rng.NextDouble() - .5; int x = (int)Math.Round(adcBase[channel] + g * 1.41 * noise); St(adcBuf + i, 4, (uint)Math.Clamp(x, 0, 8191)); } }
      if (inIrq && measuring && edges != null && (pc == wantDue || pc == wantDrum)) Want(pc);
      Pwm(); bool irq = srcEdge ? src14 : (io[0x7b0] & io[0x7b1] & 0xc0) != 0;
      if (!inIrq && irq && (io[0x641] & 0x40) != 0 && (io[0x643] & 1) != 0 && (cpsr & 0x80) == 0) { spsr = cpsr | (uint)n << 31 | (uint)z << 30 | (uint)c << 29 | (uint)v << 28; cpsr |= 0x80; (r[13], bankSp) = (bankSp, r[13]); (r[14], bankLr) = (bankLr, r[14]); r[14] = pc; pc = 0x10; inIrq = true; cyc += 8 + irqExtra; }
      if (pc == 0x1154 && loop) { Console.WriteLine("REBOOT asked at {0:F0} ms after the loop start: buttons {1:x}, mode copy {2:x}, buttons before mapping {3:x}, stack:{4}", (cyc - loopStart) / 48000.0, Ld(0x843438, 4), ram[0x2e1c], Ld(0x843454, 4), string.Concat(Enumerable.Range(0, 12).Select(i => Ld((uint)(r[13] + 4 * i), 4)).Where(x => (x & 1) == 1 && x > 0x8500 && x < 0x20000).Select(x => string.Format(" {0:x}", (x & ~1u) - 0x6000)))); return; }
      if (pc == 0x6938 + 0x6000 && keys != 0) r[4] |= keys;   // result of the button scan: the mode switch and held buttons
      if (pc == 0x51E4 + 0x6000) channel = (int)(r[0] & 15); if ((pc == 0x718 || pc == 0x75c) && measuring) recomputed++;
      if ((pc == 0x718 || pc == 0x75c) && measuring && Environment.GetEnvironmentVariable("GAIN") != null && gainShown++ < 16) { uint e = 0x843828 + 14 * r[5]; Console.WriteLine("   {0:F1} ms: gain of axis {1} recomputed, side {2}: low {3:x} centre {4:x} high {5:x}; remembered low {6:x} centre {7:x} high {8:x}", (cyc - loopStart) / 48000.0, r[5], pc == 0x718 ? "below" : "above", r[2], r[3], r[6], Ld(e, 2), Ld(e + 2, 2), Ld(e + 4, 2)); }
      Step(ref pc); steps++; if (!loop && steps > 60000000) { Console.Write("start-up does not finish, at {0:x}; return addresses on the stack:", pc - 0x6000); for (uint q = r[13]; q < 0x844000; q += 4) { uint x = Ld(q, 4); if ((x & 1) == 1 && x > 0x8500 && x < 0x18000) Console.Write(" {0:x}", (x & ~1u) - 0x6000); } Console.WriteLine(); return; } }
    if (Environment.GetEnvironmentVariable("STUCK") != null) { var h = new SortedDictionary<uint, int>(); for (int i = 0; i < 3000; i++) { h.TryGetValue(pc, out var k0); h[pc] = k0 + 1; Step(ref pc); } Console.WriteLine("running at: " + string.Join(" ", h.Select(x => string.Format("{0:x}*{1}", x.Key < 0x2500 ? x.Key : x.Key - 0x6000, x.Value)).Take(40)) + "; r " + string.Join(" ", r.Select(x => x.ToString("x")))); }
    Console.WriteLine("{0:F1} s: {1} polls, {2} missed = {3:F1} a second; {4:F0} cache misses per ms, {5:F1} gain recomputations a second", sec, polls, misses, misses / sec, lineMiss / (sec * 1000), recomputed / sec); if (missAt.Count > 0) Console.WriteLine("   missed at, ms after the start of the main loop: " + string.Join(" ", missAt.Take(40).Select(x => x.ToString("F0")))); if (Environment.GetEnvironmentVariable("AXES") != null) Console.WriteLine("   raw " + string.Join(" ", Enumerable.Range(0, 6).Select(i => Ld((uint)(0x84386c + 2 * i), 2))) + "; centres " + string.Join(" ", Enumerable.Range(0, 6).Select(i => Ld((uint)(0x843860 + 2 * i), 2))));
    if (song) Console.WriteLine("   motors: {0:F0} periods a second, {1} of them without new values; new values at least {2:F1} us before they count", periods / sec, stale, spare);
    if (edges != null) using (var w = new BinaryWriter(File.Create(Environment.GetEnvironmentVariable("EDGES")))) foreach (var e in edges) { w.Write(e.t - loopStart0); w.Write(e.w); w.Write((uint)e.ch); }
    foreach (var kv in why.OrderByDescending(x => x.Value.n).Take(6)) Console.WriteLine("   filler away between calls at {0}: {1} times, {2:F0} us on average, {3:F0} at most", kv.Key, kv.Value.n, kv.Value.sum / kv.Value.n, kv.Value.max);
    if (errs.Count > 100) { var so = errs.OrderBy(x => x).ToList(); Console.WriteLine("   prediction later than the real poll by, us: median {0:F0}, 90 % {1:F0}, 99 % {2:F0}, worst {3:F0}; median in every half second: {4}", so[so.Count / 2], so[(int)(so.Count * .9)], so[(int)(so.Count * .99)], so[^1],
      string.Join(" ", errs.Select((e, i) => (e, k: (errT[i] - errT[0]) / 24000000)).GroupBy(x => x.k).Select(g => { var q = g.Select(x => x.e).OrderBy(x => x).ToList(); return q[q.Count / 2].ToString("F0"); }))); }
    waits.Sort(); if (waits.Count > 100) Console.WriteLine("   a report waits for the poll, us: median {0:F0}, 90 % {1:F0}, longest {2:F0}", waits[waits.Count / 2], waits[(int)(waits.Count * .9)], waits[^1]);
    foreach (var kv in gaps.OrderByDescending(x => x.Value.max).Take(12)) Console.WriteLine("   gap {0:x} -> {1:x}: up to {2:F0} us, {3:F0} on average, {4:F1} a second", (kv.Key >> 32) - 0x6000, (kv.Key & 0xffffffff) - 0x6000, kv.Value.max, kv.Value.sum / kv.Value.n, kv.Value.n / sec);
    Console.WriteLine("   durations, us (median / longest): " + string.Join("  ", dur.OrderBy(x => x.Key).Select(kv => { kv.Value.Sort(); return string.Format("{0} {1:F0}/{2:F0}", kv.Key == tick ? "tick" : kv.Key == filler ? "S" : (kv.Key - 0x6000).ToString("x"), kv.Value[kv.Value.Count / 2], kv.Value[^1]); }))); } }
