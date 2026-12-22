// 8BitDo Ultimate 2C (Telink) update tool, protocol reconstructed from 8BitDoAdvance.dll (Ultimate Software V2).
// usage, controller running normally (images up to 80 KB):
//   flasher scan <file.dat>              read-only: compare device block CRCs with file
//   flasher flash <file.dat> [--dry-run] V2 sequence: C1 init, per-4K C3/04/03, verify C3, C4 save, 07 reset
// usage, controller in its bootloader (LB+RB held while plugging in):
//   flasher bootrange <out.bin> <address hex> <length hex>          read-only: save a part of the flash, 0 80000 is all of it
//   flasher bootfix <target.dat> <backup.bin> [--current=<.dat>]    write an image; checks everything, --test-only stops before the first erase
// The other commands are for exploring. --wait waits until the controller is plugged in.
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Runtime.InteropServices;
using System.Threading;
using Microsoft.Win32.SafeHandles;

static class Hid
{
    [DllImport("kernel32.dll", SetLastError = true, CharSet = CharSet.Unicode)]
    public static extern SafeFileHandle CreateFile(string n, uint a, uint s, IntPtr sa, uint c, uint f, IntPtr t);
    [DllImport("hid.dll")] public static extern void HidD_GetHidGuid(out Guid g);
    [DllImport("hid.dll")] public static extern bool HidD_GetAttributes(SafeFileHandle h, ref HIDD_ATTRIBUTES a);
    [DllImport("hid.dll")] public static extern bool HidD_GetPreparsedData(SafeFileHandle h, out IntPtr p);
    [DllImport("hid.dll")] public static extern bool HidD_FreePreparsedData(IntPtr p);
    [DllImport("hid.dll")] public static extern int HidP_GetCaps(IntPtr p, out HIDP_CAPS caps);
    [DllImport("hid.dll")] public static extern bool HidD_SetNumInputBuffers(SafeFileHandle h, int n);
    [DllImport("setupapi.dll", SetLastError = true)] public static extern IntPtr SetupDiGetClassDevs(ref Guid g, IntPtr e, IntPtr w, int f);
    [DllImport("setupapi.dll", SetLastError = true)] public static extern bool SetupDiEnumDeviceInterfaces(IntPtr s, IntPtr d, ref Guid g, int i, ref SP_DEVICE_INTERFACE_DATA did);
    [DllImport("setupapi.dll", SetLastError = true, CharSet = CharSet.Unicode)] public static extern bool SetupDiGetDeviceInterfaceDetail(IntPtr s, ref SP_DEVICE_INTERFACE_DATA did, IntPtr detail, int size, out int req, IntPtr dev);
    [DllImport("setupapi.dll")] public static extern bool SetupDiDestroyDeviceInfoList(IntPtr s);
    [StructLayout(LayoutKind.Sequential)] public struct HIDD_ATTRIBUTES { public int Size; public ushort VendorID, ProductID, VersionNumber; }
    [StructLayout(LayoutKind.Sequential)] public struct HIDP_CAPS { public ushort Usage, UsagePage, InputReportByteLength, OutputReportByteLength, FeatureReportByteLength; [MarshalAs(UnmanagedType.ByValArray, SizeConst = 17)] public ushort[] Reserved; public ushort a, b, c, d, e, f, g, h, i, j; }
    [StructLayout(LayoutKind.Sequential)] public struct SP_DEVICE_INTERFACE_DATA { public int cbSize; public Guid g; public int flags; public IntPtr r; }

    public static IEnumerable<string> Paths()
    {
        HidD_GetHidGuid(out var g);
        var set = SetupDiGetClassDevs(ref g, IntPtr.Zero, IntPtr.Zero, 0x12);
        try
        {
            for (int i = 0; ; i++)
            {
                var did = new SP_DEVICE_INTERFACE_DATA { cbSize = Marshal.SizeOf<SP_DEVICE_INTERFACE_DATA>() };
                if (!SetupDiEnumDeviceInterfaces(set, IntPtr.Zero, ref g, i, ref did)) yield break;
                SetupDiGetDeviceInterfaceDetail(set, ref did, IntPtr.Zero, 0, out int req, IntPtr.Zero);
                var buf = Marshal.AllocHGlobal(req);
                try
                {
                    Marshal.WriteInt32(buf, IntPtr.Size == 8 ? 8 : 6);
                    if (SetupDiGetDeviceInterfaceDetail(set, ref did, buf, req, out _, IntPtr.Zero))
                        yield return Marshal.PtrToStringUni(buf + 4)!;
                }
                finally { Marshal.FreeHGlobal(buf); }
            }
        }
        finally { SetupDiDestroyDeviceInfoList(set); }
    }
}

class Dev : IDisposable
{
    readonly FileStream wr, rd;
    readonly int outLen, inLen;
    public readonly ushort Pid;
    public static bool Verbose, Quiet = true, BootShift; public static byte BootMarker;

    // host-side check: does Windows accept an OUT report whose first byte is 0x81 on this no-report-ID collection?
    // payload is a harmless zero packet; if Windows rejects, nothing reaches the device.
    public string TryRid81()
    {
        var o = new byte[outLen]; o[0] = 0x81;
        try { return wr.WriteAsync(o, 0, o.Length).Wait(1500) ? "accepted" : "timeout"; }
        catch (AggregateException e) { return "rejected: " + e.InnerException!.Message; }
    }

    // V2 _readBootCRC3: cmd C3, a=b=12, c=0, data = {abs addr, len, len}
    public ushort BootCrc(uint addr, uint len, int timeoutMs, int attempts)
    {
        var d = new byte[12]; BitConverter.GetBytes(addr).CopyTo(d, 0); BitConverter.GetBytes(len).CopyTo(d, 4); BitConverter.GetBytes(len).CopyTo(d, 8);
        var r = Cmd(0xC3, 12, 12, 0, d, timeoutMs, attempts);
        return (ushort)(r[0] | r[1] << 8);
    }
    readonly Thread reader;
    readonly Queue<byte[]> q = new();
    volatile bool stop;

    Dev(string path, ushort pid, int outLen, int inLen)
    {
        Pid = pid; this.outLen = outLen; this.inLen = inLen;
        var hw = Hid.CreateFile(path, 0xC0000000, 3, IntPtr.Zero, 3, 0x40000000, IntPtr.Zero);
        var hr = Hid.CreateFile(path, 0xC0000000, 3, IntPtr.Zero, 3, 0x40000000, IntPtr.Zero);
        if (hw.IsInvalid || hr.IsInvalid) throw new Exception("open failed " + Marshal.GetLastWin32Error());
        Hid.HidD_SetNumInputBuffers(hr, 256);
        wr = new FileStream(hw, FileAccess.ReadWrite, 1, true);
        rd = new FileStream(hr, FileAccess.ReadWrite, 1, true);
        reader = new Thread(ReadLoop) { IsBackground = true };
        reader.Start();
    }

    // legacy bootloader on a flash image in memory: a write can only clear bits, an erase sets whole 4 KB sectors
    readonly byte[]? sim; readonly string simOut = "";
    Dev(string flashFile)
    {
        sim = File.ReadAllBytes(flashFile); simOut = flashFile + ".after"; Pid = 0x3208; outLen = inLen = 65;
        wr = rd = null!; reader = null!;
    }
    public static Dev Simulate(string flashFile) => new(flashFile);
    byte[] SimCmd(byte[] flash, ushort cmd, uint a, uint b, uint c, byte[]? data)
    {
        int n = (int)(a & 0xFFFF);
        switch (cmd)
        {
            case 0x08: return new byte[] { 0x1B, 0x30 };
            case 0x05: return flash.AsSpan((int)c, n).ToArray();
            case 0x03: for (int i = 0; i < n; i++) flash[c + i] &= data![i]; return Array.Empty<byte>();
            case 0x04:
                if (((b | c) & 0xFFF) != 0) throw new Exception($"erase of 0x{b:X} at 0x{c:X} is not a whole sector");
                flash.AsSpan((int)c, (int)b).Fill(0xFF); return Array.Empty<byte>();
            default: throw new Exception($"cmd {cmd:X2} is not simulated");
        }
    }

    void ReadLoop()
    {
        var b = new byte[inLen];
        while (!stop)
        {
            int n;
            try { n = rd.ReadAsync(b, 0, b.Length).GetAwaiter().GetResult(); } catch { return; }
            if (n <= 0) continue;
            if (b[0] == 0x01) continue; // gamepad input report
            lock (q) { q.Enqueue(b.Take(n).ToArray()); Monitor.PulseAll(q); }
        }
    }

    public static Dev Open(int waitMs)
    {
        var end = Environment.TickCount64 + waitMs;
        bool said = false;
        if (waitMs > 0)
        {
            // first wait for the (possibly stale) device to disappear, so we catch a fresh plug-in
            bool told = false;
            while (Hid.Paths().Any(p => p.Contains("vid_2dc8", StringComparison.OrdinalIgnoreCase)))
            {
                if (!told) { Console.WriteLine("unplug the controller..."); told = true; }
                if (Environment.TickCount64 > end) throw new Exception("device never unplugged");
                Thread.Sleep(30);
            }
        }
        while (true)
        {
            try { return Open(); }
            catch (Exception) when (Environment.TickCount64 < end)
            {
                if (!said) { Console.WriteLine("waiting for device (plug in now)..."); said = true; }
                Thread.Sleep(30);
            }
        }
    }

    public static Dev Open()
    {
        foreach (var p in Hid.Paths())
        {
            if (!p.Contains("vid_2dc8", StringComparison.OrdinalIgnoreCase)) continue;
            using var h = Hid.CreateFile(p, 0, 3, IntPtr.Zero, 3, 0, IntPtr.Zero);
            if (h.IsInvalid) continue;
            var at = new Hid.HIDD_ATTRIBUTES { Size = Marshal.SizeOf<Hid.HIDD_ATTRIBUTES>() };
            Hid.HidD_GetAttributes(h, ref at);
            if (!Hid.HidD_GetPreparsedData(h, out var pp)) continue;
            Hid.HidP_GetCaps(pp, out var caps); Hid.HidD_FreePreparsedData(pp);
            if (!Quiet) Console.WriteLine($"hid {at.VendorID:X4}:{at.ProductID:X4} page={caps.UsagePage:X4} usage={caps.Usage:X4} in={caps.InputReportByteLength} out={caps.OutputReportByteLength}");
            if (caps.OutputReportByteLength != 64 && caps.OutputReportByteLength != 65) continue;
            if (at.ProductID != 0x301D && at.ProductID != 0x310A && at.ProductID != 0x301B && at.ProductID != 0x3208) continue;
            h.Dispose();
            var d = new Dev(p, at.ProductID, caps.OutputReportByteLength, caps.InputReportByteLength);
            Console.WriteLine($"using {p}");
            return d;
        }
        throw new Exception("8BitDo 2C update interface not found");
    }

    public static ushort Crc16(ReadOnlySpan<byte> d)
    {
        ushort c = 0xFFFF;
        foreach (var x0 in d) { int x = x0; for (int k = 0; k < 8; k++) { c = (ushort)((c >> 1) ^ (((c ^ x) & 1) != 0 ? 0xA001 : 0)); x >>= 1; } }
        return c;
    }

    void Write(byte[] payload63)
    {
        // app: report 0x81 (64 bytes); bootloader 0x3208: report 0x00 (65 bytes)
        var o = new byte[outLen]; o[0] = (byte)(outLen == 65 ? 0x00 : 0x81);
        int at = BootShift ? 2 : 1; // bootloader 0x3208: payload "[marker] 05 cmd ..." (mirrors its replies "00 05 ...")
        if (BootShift) o[1] = BootMarker;
        Array.Copy(payload63, 0, o, at, Math.Min(payload63.Length, outLen - at));
        if (!wr.WriteAsync(o, 0, o.Length).Wait(1500)) throw new Exception("HID write timeout (device not accepting OUT reports)");
    }

    byte[]? Wait(Func<byte[], bool> match, int ms)
    {
        var end = Environment.TickCount64 + ms;
        lock (q)
        {
            while (true)
            {
                while (q.Count > 0) { var r = q.Dequeue(); if (match(r)) return r; else Console.WriteLine("  (skip " + BitConverter.ToString(r, 0, Math.Min(20, r.Length)) + ")"); }
                var left = end - Environment.TickCount64; if (left <= 0) return null;
                Monitor.Wait(q, (int)left);
            }
        }
    }

    public void Raw(byte[]? payload, int ms)
    {
        if (payload != null)
        {
            lock (q) q.Clear();
            try { Write(payload); Console.WriteLine("tx " + BitConverter.ToString(payload)); }
            catch (Exception e) { Console.WriteLine("tx FAIL " + e.Message); return; }
        }
        var end = Environment.TickCount64 + ms;
        lock (q)
            while (true)
            {
                while (q.Count > 0) { var r = q.Dequeue(); int last = r.Length - 1; while (last > 12 && r[last] == 0) last--; Console.WriteLine("  rx " + BitConverter.ToString(r, 0, last + 1)); }
                var left = end - Environment.TickCount64; if (left <= 0) return;
                Monitor.Wait(q, (int)left);
            }
    }

    public uint Version(out ushort pid)
    {
        lock (q) q.Clear();
        Write(new byte[] { 0x05, 0x00, 0x21, 0x01 });
        var r = Wait(x => x.Length > 8 && x[1] == 0x22, 1500) ?? throw new Exception("no version reply");
        pid = (ushort)(r[6] | r[7] << 8);
        return BitConverter.ToUInt32(r, 2);
    }

    // packet: 05 | cmd16 | 0000 | a32 (len | crc16<<16) | b32 | c32 | data
    public byte[] Cmd(ushort cmd, uint a, uint b, uint c, byte[]? data, int timeoutMs = 3000, int attempts = 3)
    {
        if (sim != null) return SimCmd(sim, cmd, a, b, c, data);
        for (int attempt = 0; attempt < attempts; attempt++)
        {
            var p = new byte[outLen - 1]; // 63 (app, report 0x81) or 64 (bootloader, no report id)
            if (data != null && 17 + (int)(a & 0xFFFF) > p.Length) throw new Exception($"data too long for packet: {a & 0xFFFF}");
            p[0] = 0x05;
            BitConverter.GetBytes(cmd).CopyTo(p, 1);
            uint aa = a;
            if (data != null && data.Length > 0) { aa = (a & 0xFFFF) | ((uint)Crc16(data.AsSpan(0, (int)(a & 0xFFFF))) << 16); Array.Copy(data, 0, p, 17, (int)(a & 0xFFFF)); }
            BitConverter.GetBytes(aa).CopyTo(p, 5);
            BitConverter.GetBytes(b).CopyTo(p, 9);
            BitConverter.GetBytes(c).CopyTo(p, 13);
            lock (q) q.Clear();
            Write(p);
            // reply header "05 status16 cmd16 a32 b32 c32 data" starts at byte 1 (app) or byte 2 (some bootloaders)
            int H(byte[] x) =>
                x.Length > 18 && (x[1] & 5) == 5 && (x[4] | x[5] << 8) == cmd ? 1 :
                x.Length > 19 && x[2] == 5 && (x[5] | x[6] << 8) == cmd ? 2 : -1;
            var r = Wait(x => H(x) > 0, timeoutMs);
            if (r == null) { if (attempts > 1) { Console.WriteLine($"  cmd {cmd:X2} timeout (attempt {attempt + 1})"); Thread.Sleep(100); } continue; }
            int h = H(r);
            if (Verbose) Console.WriteLine("  rx " + BitConverter.ToString(r, 0, Math.Min(24, r.Length)));
            int status = r[h + 1] | r[h + 2] << 8;
            if (status != 0) throw new Exception($"cmd {cmd:X2} status {status}: {BitConverter.ToString(r, 0, 20)}");
            int n = (r[h + 5] | r[h + 6] << 8);
            return r.Skip(h + 17).Take(n).ToArray();
        }
        throw new Exception($"cmd {cmd:X2}: no reply");
    }

    public ushort DevCrc(uint off, uint len, int timeoutMs = 3000, int attempts = 3)
    {
        var d = new byte[12]; BitConverter.GetBytes(off).CopyTo(d, 0); BitConverter.GetBytes(len).CopyTo(d, 4);
        var r = Cmd(0xC3, 12, 0, 0, d, timeoutMs, attempts);
        return (ushort)(r[0] | r[1] << 8);
    }

    public void Dispose() { stop = true; if (sim != null) { File.WriteAllBytes(simOut, sim); return; } try { rd.Dispose(); } catch { } try { wr.Dispose(); } catch { } }
}

static class Program
{
    static int Main(string[] args)
    {
        var mode = args[0];
        if (mode == "bootfix")
        {
            // Restore app sectors through the legacy bootloader. Every step is verified by read-back; any mismatch stops.
            //   cmd 0x05 read   a=b=len c=addr
            //   cmd 0x03 write  a=len|crc16<<16 b=len c=addr data<=47
            //   cmd 0x04 erase  a=0 b=size c=addr
            // usage: flasher bootfix <target.dat> <backup dump.bin> [--current=<image.dat>] [--wait | --sim=<flash.bin>]
            // --sim: no controller, the procedure runs on this flash image and leaves the result in <flash.bin>.after
            var simArg = args.FirstOrDefault(x => x.StartsWith("--sim="));
            using var bd = simArg != null ? Dev.Simulate(simArg.Substring(6)) : Dev.Open(args.Contains("--wait") ? 180000 : 0);
            var tf = File.ReadAllBytes(args[1]); var tp = tf.AsSpan(0x1C).ToArray();
            uint baddr = BitConverter.ToUInt32(tf, 4), blen = BitConverter.ToUInt32(tf, 8);
            var dump = File.ReadAllBytes(args.Skip(2).First(x => !x.StartsWith("--")));
            // --current=<image.dat>: flash app area is expected to hold this image instead of the dump contents
            var curArg = args.FirstOrDefault(x => x.StartsWith("--current="));
            var cf = curArg == null ? null : File.ReadAllBytes(curArg.Substring(10));
            // the area covers the longer of the two images: what a longer current image has behind the target gets erased,
            // so the flash behind an image is always blank, which the write test and the next bootfix rely on
            uint span = cf == null ? blen : Math.Max(blen, BitConverter.ToUInt32(cf, 8));
            uint end = baddr + ((span + 0xFFF) & ~0xFFFu);
            if (dump.Length < end) throw new Exception("dump too short");
            if (cf != null)
            {
                // bootfix writes 0xFF past the image up to the sector end, so a shorter current image means FF there
                var cp = cf.AsSpan(0x1C).ToArray();
                for (int i = 0; i < span; i++) dump[baddr + i] = i < cp.Length ? cp[i] : (byte)0xFF;
                Console.WriteLine("expected current flash: " + curArg!.Substring(10));
            }
            var target = (byte[])dump.Clone();
            for (int i = 0; i < blen; i++) target[baddr + i] = tp[i];
            for (uint i = baddr + blen; i < end; i++) target[i] = 0xFF;
            var sectors = new List<uint>();
            for (uint s = baddr; s < end; s += 0x1000)
                if (!target.AsSpan((int)s, 0x1000).SequenceEqual(dump.AsSpan((int)s, 0x1000))) sectors.Add(s);
            Console.WriteLine("sectors to rewrite: " + string.Join(", ", sectors.Select(s => $"0x{s:X5}")));
            var sw = System.Diagnostics.Stopwatch.StartNew();
            byte[] Read(uint a0, uint len)
            {
                var r = new byte[len];
                for (uint o = 0; o < len; o += 46) { uint n = Math.Min(46, len - o); var x = bd.Cmd(0x05, n, n, a0 + o, null, 1000, 3); if (x.Length != n) throw new Exception("short read"); Array.Copy(x, 0, r, o, n); }
                return r;
            }
            void Write(uint a0, byte[] src, uint off, uint len)
            {
                for (uint o = 0; o < len; o += 47)
                {
                    uint n = Math.Min(47, len - o);
                    var chunk = src.AsSpan((int)(off + o), (int)n).ToArray();
                    if (chunk.All(b => b == 0xFF)) continue; // erased flash already holds FF
                    bd.Cmd(0x03, n, n, a0 + o, chunk, 2000, 3);
                }
            }
            bool ok = false;
            while (sw.ElapsedMilliseconds < 3500 && !ok)
            {
                try { var r = bd.Cmd(0x08, 4, 4, 0, null, 200, 1); Console.WriteLine($"{sw.ElapsedMilliseconds,6} ms PID {BitConverter.ToString(r)}"); ok = true; }
                catch (Exception e) { Console.WriteLine($"{sw.ElapsedMilliseconds,6} ms PID {e.Message}"); if (e.Message.Contains("write timeout")) break; }
            }
            if (!ok) return 4;
            // the live flash must still equal the backup in every sector we touch
            uint last = sectors.Max(), probe = last + 0xF00;
            var pat = Enumerable.Range(0, 16).Select(i => (byte)(0xA0 + i)).ToArray();
            bool probeDone = false;
            foreach (var s in sectors)
            {
                var cur = Read(s, 0x1000); var exp = dump.AsSpan((int)s, 0x1000).ToArray();
                if (s == last && cur.Skip(0xF00).Take(16).SequenceEqual(pat)) { probeDone = true; Array.Copy(pat, 0, exp, 0xF00, 16); }
                if (cur.All(x => x == 0xFF)) { Console.WriteLine($"flash at 0x{s:X5} is already erased (resume)"); continue; }
                if (cur.SequenceEqual(target.AsSpan((int)s, 0x1000).ToArray())) { Console.WriteLine($"flash at 0x{s:X5} already holds target"); continue; }
                if (!cur.SequenceEqual(exp)) { Console.WriteLine($"flash at 0x{s:X5} differs from backup - stop"); return 5; }
            }
            Console.WriteLine($"{sw.ElapsedMilliseconds,6} ms flash matches backup");
            // stage 1: write test on blank flash inside the last sector (it gets erased and rewritten anyway)
            if (!dump.AsSpan((int)probe, 16).ToArray().All(b => b == 0xFF)) { Console.WriteLine("probe area not blank - stop"); return 6; }
            if (!probeDone)
                try { bd.Cmd(0x03, 16, 16, probe, pat, 2000, 2); } catch (Exception e) { Console.WriteLine($"write test: {e.Message} - stop (nothing erased)"); return 7; }
            var pr = Read(probe, 16);
            Console.WriteLine($"{sw.ElapsedMilliseconds,6} ms write test @0x{probe:X5}: {BitConverter.ToString(pr)}");
            if (!pr.SequenceEqual(pat)) { Console.WriteLine("write test mismatch - stop (nothing erased)"); return 8; }
            if (args.Contains("--test-only")) return 0;
            // stage 2: per sector erase -> verify blank + neighbours untouched -> write -> verify
            foreach (var s in sectors)
            {
                var pre = Read(s, 0x1000);
                if (pre.SequenceEqual(target.AsSpan((int)s, 0x1000).ToArray())) { Console.WriteLine($"{sw.ElapsedMilliseconds,6} ms 0x{s:X5} already correct"); continue; }
                if (!pre.All(x => x == 0xFF)) bd.Cmd(0x04, 0, 0x1000, s, null, 3000, 2);
                var around = Read(s - 0x100, 0x1200);
                bool blank = around.Skip(0x100).Take(0x1000).All(b => b == 0xFF);
                // sectors go in ascending order: the one before already holds the target, or never changes and then target = dump
                bool before = around.Take(0x100).SequenceEqual(target.Skip((int)s - 0x100).Take(0x100));
                bool after = s + 0x1000 >= end || around.Skip(0x1100).Take(0x100).SequenceEqual(target.Skip((int)s + 0x1000).Take(0x100)) || around.Skip(0x1100).Take(0x100).SequenceEqual(dump.Skip((int)s + 0x1000).Take(0x100));
                Console.WriteLine($"{sw.ElapsedMilliseconds,6} ms erase 0x{s:X5}: blank={blank} prev-untouched={before} next-untouched={after}");
                if (!blank || !before || !after) { Console.WriteLine("erase did not behave as 4 KB sector erase - stop"); return 9; }
                Write(s, target, s, 0x1000);
                var back = Read(s, 0x1000);
                int bad = 0; for (int i = 0; i < 0x1000; i++) if (back[i] != target[s + i]) bad++;
                Console.WriteLine($"{sw.ElapsedMilliseconds,6} ms write 0x{s:X5}: {bad} bytes differ");
                if (bad != 0) { Console.WriteLine("verify failed - stop"); return 10; }
            }
            var all = Read(baddr, end - baddr);
            int tot = 0; for (int i = 0; i < all.Length; i++) if (all[i] != target[baddr + i]) tot++;
            Console.WriteLine($"{sw.ElapsedMilliseconds,6} ms final verify app area 0x{baddr:X}-0x{end:X}: {tot} bytes differ");
            return tot == 0 ? 0 : 11;
        }
        if (mode == "bootrange" || mode == "bootsector")
        {
            // bootrange  <out.bin> <addr hex> <len hex> [--wait]          read-only: save flash range to a file
            // bootsector <addr hex> <new 4K.bin> <expected 4K.bin> [--wait]
            //   rewrite one 4 KB sector: live content must equal <expected>; erase; check blank and that the
            //   neighbouring 256 bytes are untouched; write; read back. Any mismatch stops.
            using var bd = Dev.Open(args.Contains("--wait") ? 180000 : 0);
            var sw = System.Diagnostics.Stopwatch.StartNew();
            bool ok = false;
            while (sw.ElapsedMilliseconds < 3500 && !ok)
            {
                try { var r = bd.Cmd(0x08, 4, 4, 0, null, 200, 1); Console.WriteLine($"{sw.ElapsedMilliseconds,6} ms PID {BitConverter.ToString(r)}"); ok = true; }
                catch (Exception e) { Console.WriteLine($"{sw.ElapsedMilliseconds,6} ms PID {e.Message}"); if (e.Message.Contains("write timeout")) break; }
            }
            if (!ok) return 4;
            byte[] Read(uint a0, uint len)
            {
                var r = new byte[len];
                for (uint o = 0; o < len; o += 46) { uint n = Math.Min(46, len - o); var x = bd.Cmd(0x05, n, n, a0 + o, null, 1000, 3); if (x.Length != n) throw new Exception("short read"); Array.Copy(x, 0, r, o, n); }
                return r;
            }
            var pos = args.Skip(1).Where(x => !x.StartsWith("--")).ToArray();
            if (mode == "bootrange")
            {
                uint a0 = Convert.ToUInt32(pos[1], 16), len = Convert.ToUInt32(pos[2], 16);
                var rd0 = Read(a0, len);
                File.WriteAllBytes(pos[0], rd0);
                Console.WriteLine($"{sw.ElapsedMilliseconds,6} ms read 0x{a0:X}+0x{len:X} -> {pos[0]}");
                return 0;
            }
            uint s = Convert.ToUInt32(pos[0], 16);
            var nw = File.ReadAllBytes(pos[1]); var ex = File.ReadAllBytes(pos[2]);
            if ((s & 0xFFF) != 0 || nw.Length != 0x1000 || ex.Length != 0x1000) throw new Exception("need 4 KB aligned sector and two 4 KB files");
            var around0 = Read(s - 0x100, 0x1200);
            if (around0.Skip(0x100).Take(0x1000).SequenceEqual(nw)) { Console.WriteLine("sector already holds the new content"); return 0; }
            if (!around0.Skip(0x100).Take(0x1000).SequenceEqual(ex)) { Console.WriteLine("live sector differs from expected - stop (nothing erased)"); return 5; }
            Console.WriteLine($"{sw.ElapsedMilliseconds,6} ms sector 0x{s:X5} matches expected");
            bd.Cmd(0x04, 0, 0x1000, s, null, 3000, 2);
            var around = Read(s - 0x100, 0x1200);
            bool blank = around.Skip(0x100).Take(0x1000).All(b => b == 0xFF);
            bool before = around.Take(0x100).SequenceEqual(around0.Take(0x100));
            bool after = around.Skip(0x1100).SequenceEqual(around0.Skip(0x1100));
            Console.WriteLine($"{sw.ElapsedMilliseconds,6} ms erase 0x{s:X5}: blank={blank} prev-untouched={before} next-untouched={after}");
            if (!blank || !before || !after) { Console.WriteLine("erase did not behave as 4 KB sector erase - stop"); return 9; }
            for (uint o = 0; o < 0x1000; o += 47)
            {
                uint n = Math.Min(47, 0x1000 - o);
                var chunk = nw.AsSpan((int)o, (int)n).ToArray();
                if (chunk.All(b => b == 0xFF)) continue;
                bd.Cmd(0x03, n, n, s + o, chunk, 2000, 3);
            }
            var back = Read(s, 0x1000);
            int bad = 0; for (int i = 0; i < 0x1000; i++) if (back[i] != nw[i]) bad++;
            Console.WriteLine($"{sw.ElapsedMilliseconds,6} ms write 0x{s:X5}: {bad} bytes differ");
            return bad == 0 ? 0 : 10;
        }
        if (mode == "bootdump")
        {
            // read-only except C1 (init, returns 16-byte info). Legacy bootloader protocol.
            //   1) full flash dump 0..end via cmd 0x05 (46 bytes per packet)
            //   2) C1  a=0 b=0 c=app start             -> 16 bytes info
            //   3) C3  a=12|crc<<16 b=len c=addr data={addr,len,len} -> CRC16 (legacy readBootCRC1)
            using var bd = Dev.Open(args.Contains("--wait") ? 180000 : 0);
            var bfile = File.ReadAllBytes(args[1]); var pl = bfile.AsSpan(0x1C).ToArray();
            uint baddr = BitConverter.ToUInt32(bfile, 4), blen = BitConverter.ToUInt32(bfile, 8);
            var sw = System.Diagnostics.Stopwatch.StartNew();
            bool ok = false;
            while (sw.ElapsedMilliseconds < 3500 && !ok)
            {
                try { var r = bd.Cmd(0x08, 4, 4, 0, null, 200, 1); Console.WriteLine($"{sw.ElapsedMilliseconds,6} ms PID {BitConverter.ToString(r)}"); ok = true; }
                catch (Exception e) { Console.WriteLine($"{sw.ElapsedMilliseconds,6} ms PID {e.Message}"); if (e.Message.Contains("write timeout")) break; }
            }
            if (!ok) return 4;
            uint end = baddr + ((blen + 0xFFF) & ~0xFFFu);
            var dump = new byte[end];
            for (uint a0 = 0; a0 < end; a0 += 46)
            {
                uint n = Math.Min(46, end - a0);
                var r = bd.Cmd(0x05, n, n, a0, null, 1000, 3);
                if (r.Length != n) throw new Exception($"short read at 0x{a0:X}: {r.Length}");
                Array.Copy(r, 0, dump, a0, n);
            }
            Directory.CreateDirectory(Path.Combine(Path.GetDirectoryName(Path.GetFullPath(args[1]))!, "..", "backup"));
            var dp = Path.GetFullPath(Path.Combine(Path.GetDirectoryName(Path.GetFullPath(args[1]))!, "..", "backup", $"flash_0000-{end:X5}_{DateTime.Now:yyyyMMdd_HHmmss}.bin"));
            File.WriteAllBytes(dp, dump);
            int ndiff = 0; for (int i = 0; i < blen; i++) if (dump[baddr + i] != pl[i]) ndiff++;
            Console.WriteLine($"{sw.ElapsedMilliseconds,6} ms dump 0x{end:X} bytes -> {dp}; app area vs file: {ndiff} bytes differ");
            Dev.Verbose = true;
            try { var r = bd.Cmd(0xC1, 0, 0, baddr, null, 1500, 2); Console.WriteLine($"{sw.ElapsedMilliseconds,6} ms C1 info {BitConverter.ToString(r)}"); }
            catch (Exception e) { Console.WriteLine($"{sw.ElapsedMilliseconds,6} ms C1 {e.Message}"); }
            foreach (uint a0 in new uint[] { baddr, baddr + 0x9000 })
                try
                {
                    var cd = new byte[12]; BitConverter.GetBytes(a0).CopyTo(cd, 0); BitConverter.GetBytes(0x1000u).CopyTo(cd, 4); BitConverter.GetBytes(0x1000u).CopyTo(cd, 8);
                    var r = bd.Cmd(0xC3, 12, 0x1000, a0, cd, 1500, 2);
                    Console.WriteLine($"{sw.ElapsedMilliseconds,6} ms C3 @0x{a0:X5}: dev {r[0] | r[1] << 8:X4} dump {Dev.Crc16(dump.AsSpan((int)a0, 0x1000)):X4}");
                }
                catch (Exception e) { Console.WriteLine($"{sw.ElapsedMilliseconds,6} ms C3 @0x{a0:X5}: {e.Message}"); }
            bd.Raw(null, 300);
            return 0;
        }
        if (mode == "bootread")
        {
            // read-only, legacy bootloader protocol (V2 Pro2_ReadPID / BootReadFlash):
            //   cmd 0x08 a=b=4           -> PID
            //   cmd 0x05 a=b=len c=addr  -> flash bytes (len <= 46)
            using var bd = Dev.Open(args.Contains("--wait") ? 180000 : 0);
            Dev.Verbose = true;
            var bfile = File.ReadAllBytes(args[1]); var pl = bfile.AsSpan(0x1C).ToArray();
            uint baddr = BitConverter.ToUInt32(bfile, 4);
            var sw = System.Diagnostics.Stopwatch.StartNew();
            bool ok = false;
            while (sw.ElapsedMilliseconds < 3500 && !ok)
            {
                try { var r = bd.Cmd(0x08, 4, 4, 0, null, 200, 1); Console.WriteLine($"{sw.ElapsedMilliseconds,6} ms PID: {BitConverter.ToString(r)}"); ok = true; }
                catch (Exception e) { Console.WriteLine($"{sw.ElapsedMilliseconds,6} ms PID {e.Message}"); if (e.Message.Contains("write timeout")) break; }
            }
            if (ok)
                foreach (uint a0 in new uint[] { baddr, baddr + 0x11000, 0 })
                    try
                    {
                        var r = bd.Cmd(0x05, 32, 32, a0, null, 800, 2);
                        uint fo = a0 - baddr;
                        string fileHex = a0 >= baddr && fo + 32 <= pl.Length ? BitConverter.ToString(pl, (int)fo, 32) : "-";
                        Console.WriteLine($"{sw.ElapsedMilliseconds,6} ms read 0x{a0:X5}: {BitConverter.ToString(r)}\n          file:          {fileHex}");
                    }
                    catch (Exception e) { Console.WriteLine($"{sw.ElapsedMilliseconds,6} ms read 0x{a0:X5}: {e.Message}"); }
            bd.Raw(null, 300);
            return 0;
        }
        if (mode == "bootinit")
        {
            // V2 boot order: C1 (init, no flash change) until answered, then C3 with absolute address (read-only)
            Dev.BootShift = args.Contains("--shift") || args.Contains("--marker81"); if (args.Contains("--marker81")) Dev.BootMarker = 0x81;
            using var bd = Dev.Open(args.Contains("--wait") ? 180000 : 0);
            Dev.Verbose = true;
            var bfile = File.ReadAllBytes(args[1]); var pl = bfile.AsSpan(0x1C).ToArray();
            uint baddr = BitConverter.ToUInt32(bfile, 4);
            var sw = System.Diagnostics.Stopwatch.StartNew();
            if (args.Contains("--rid81test")) Console.WriteLine($"{sw.ElapsedMilliseconds,6} ms rid 0x81 write test: {bd.TryRid81()}");
            bd.Raw(null, 200);
            bool init = false;
            while (sw.ElapsedMilliseconds < 3500 && !init)
            {
                try { bd.Cmd(0xC1, 0, 0, 0, null, 200, 1); Console.WriteLine($"{sw.ElapsedMilliseconds,6} ms C1 ok"); init = true; }
                catch (Exception e) { Console.WriteLine($"{sw.ElapsedMilliseconds,6} ms C1 {e.Message}"); if (e.Message.Contains("write timeout")) break; }
            }
            if (init)
                foreach (uint a0 in new uint[] { baddr, 0 })
                    try { Console.WriteLine($"{sw.ElapsedMilliseconds,6} ms C3 @0x{a0:X}: dev {bd.BootCrc(a0, 0x1000, 800, 2):X4} file {Dev.Crc16(pl.AsSpan(0, 0x1000)):X4}"); }
                    catch (Exception e) { Console.WriteLine($"{sw.ElapsedMilliseconds,6} ms C3 @0x{a0:X}: {e.Message}"); }
            bd.Raw(null, 500);
            return 0;
        }
        if (mode == "bootcrc")
        {
            // read-only: shifted packet format, C3 with absolute address 0x6000 every 200 ms, all replies logged
            Dev.BootShift = true;
            using var bd = Dev.Open(args.Contains("--wait") ? 180000 : 0);
            Dev.Verbose = true;
            var bfile = File.ReadAllBytes(args[1]); var pl = bfile.AsSpan(0x1C).ToArray();
            uint baddr = BitConverter.ToUInt32(bfile, 4);
            var sw = System.Diagnostics.Stopwatch.StartNew();
            Console.WriteLine($"{sw.ElapsedMilliseconds,6} ms listen"); bd.Raw(null, 300);
            while (sw.ElapsedMilliseconds < 3500)
            {
                try { Console.WriteLine($"{sw.ElapsedMilliseconds,6} ms C3 @0x{baddr:X}: dev {bd.BootCrc(baddr, 0x1000, 200, 1):X4} file {Dev.Crc16(pl.AsSpan(0, 0x1000)):X4}"); break; }
                catch (Exception e) { Console.WriteLine($"{sw.ElapsedMilliseconds,6} ms {e.Message}"); if (e.Message.Contains("write timeout")) break; }
            }
            bd.Raw(null, 500);
            return 0;
        }
        if (mode == "bootscan")
        {
            // read-only: hammer C3 (block CRC) right after plug-in until the bootloader answers, then compare all blocks
            using var bd = Dev.Open(args.Contains("--wait") ? 180000 : 0);
            Dev.Verbose = true;
            var sw = System.Diagnostics.Stopwatch.StartNew();
            var bfile = File.ReadAllBytes(args[1]); var pl = bfile.AsSpan(0x1C).ToArray();
            uint dl = BitConverter.ToUInt32(bfile, 8);
            bool alive = false;
            while (sw.ElapsedMilliseconds < 4000 && !alive)
            {
                try { var c = bd.DevCrc(0, 0x1000, 150, 1); Console.WriteLine($"{sw.ElapsedMilliseconds,6} ms C3 block0 dev {c:X4} file {Dev.Crc16(pl.AsSpan(0, 0x1000)):X4}"); alive = true; }
                catch (Exception e) { Console.WriteLine($"{sw.ElapsedMilliseconds,6} ms {e.Message}"); }
            }
            if (!alive) return 4;
            Dev.Verbose = false;
            for (uint o = 0; o < dl; o += 0x1000)
            {
                uint l = Math.Min(0x1000, dl - o);
                try { Console.WriteLine($"{sw.ElapsedMilliseconds,6} ms block 0x{o:X5}: dev {bd.DevCrc(o, l, 1000, 2):X4} file {Dev.Crc16(pl.AsSpan((int)o, (int)l)):X4}"); }
                catch (Exception e) { Console.WriteLine($"{sw.ElapsedMilliseconds,6} ms block 0x{o:X5}: {e.Message}"); break; }
            }
            return 0;
        }
        if (mode == "hello")
        {
            // bootloader handshake exactly like the old 8BitDo updater: GET_ID (05 00 1A 01 00), resend every 300 ms
            using var hd = Dev.Open(args.Contains("--wait") ? 180000 : 0);
            var sw = System.Diagnostics.Stopwatch.StartNew();
            Console.WriteLine($"{sw.ElapsedMilliseconds,6} ms listen");
            hd.Raw(null, 500);
            for (int i = 0; i < 12; i++)
            {
                Console.Write($"{sw.ElapsedMilliseconds,6} ms ");
                hd.Raw(new byte[] { 0x05, 0x00, 0x1A, 0x01, 0x00 }, 300);
            }
            return 0;
        }
        if (mode == "raw")
        {
            // flasher raw <packet hex, '_' between bytes> [...] [--wait]; each packet sent, replies printed for 600 ms
            using var rd = Dev.Open(args.Contains("--wait") ? 180000 : 0);
            foreach (var a in args.Skip(1).Where(x => !x.StartsWith("--")))
                rd.Raw(a.Split('_').Select(x => Convert.ToByte(x, 16)).ToArray(), 600);
            return 0;
        }
        if (mode == "probe")
        {
            // read-only: CRC of first 4 KB at payload offset 0 and at absolute 0x6000
            using var pd = Dev.Open(args.Contains("--wait") ? 180000 : 0);
            Dev.Verbose = true;
            foreach (uint off in new uint[] { 0, 0x6000 })
                try { Console.WriteLine($"C3 off 0x{off:X}: {pd.DevCrc(off, 0x1000):X4}"); } catch (Exception e) { Console.WriteLine($"C3 off 0x{off:X}: {e.Message}"); }
            return 0;
        }
        var file = File.ReadAllBytes(args[1]);
        bool dry = args.Contains("--dry-run");
        uint ver = BitConverter.ToUInt32(file, 0), daddr = BitConverter.ToUInt32(file, 4), dlen = BitConverter.ToUInt32(file, 8), fpid = BitConverter.ToUInt32(file, 12);
        var pay = file.AsSpan(0x1C).ToArray();
        Console.WriteLine($"file: ver={ver} addr=0x{daddr:X} len=0x{dlen:X} pid=0x{fpid:X4} payload=0x{pay.Length:X}");
        if (pay.Length < dlen) throw new Exception("file shorter than dest_len");
        using var d = Dev.Open(args.Contains("--wait") ? 180000 : 0);
        Dev.Verbose = args.Contains("-v");
        if (d.Pid == 0x3208) Console.WriteLine("device: bootloader 0x3208");
        else { var dv = d.Version(out ushort dpid); Console.WriteLine($"device: usbpid=0x{d.Pid:X4} fw={dv} reportedpid=0x{dpid:X4}"); }
        var blocks = new List<(uint off, uint len)>();
        for (uint o = 0; o < dlen; o += 0x1000) blocks.Add((o, Math.Min(0x1000, dlen - o)));
        var diff = new List<(uint off, uint len)>();
        foreach (var (o, l) in blocks)
        {
            ushort dc = d.DevCrc(o, l), fc = Dev.Crc16(pay.AsSpan((int)o, (int)l));
            Console.WriteLine($"  block 0x{o:X5} len 0x{l:X4}: dev {dc:X4} file {fc:X4} {(dc == fc ? "same" : "DIFF")}");
            if (dc != fc) diff.Add((o, l));
        }
        Console.WriteLine($"blocks differing: {diff.Count}/{blocks.Count}");
        if (mode == "scan" || dry) return 0;
        if (mode != "flash") return 2;
        // the running firmware collects an update in 0x3F000-0x53000 first; a longer image would run into the data behind it
        if (dlen > 0x14000) { Console.WriteLine($"image of 0x{dlen:X} bytes does not fit into the update area (0x14000) - use bootfix in the bootloader"); return 12; }

        Console.WriteLine("init (C1)");
        d.Cmd(0xC1, 0, 0, 0, null);
        foreach (var (o, l) in diff)
        {
            Console.WriteLine($"erase 0x{o:X5}");
            d.Cmd(0x04, 0, 0, o, null, 5000);
            for (uint i = 0; i < l; i += 46)
            {
                uint n = Math.Min(46, l - i);
                d.Cmd(0x03, n, n, o + i, pay.AsSpan((int)(o + i), (int)n).ToArray());
            }
            ushort dc = d.DevCrc(o, l), fc = Dev.Crc16(pay.AsSpan((int)o, (int)l));
            Console.WriteLine($"  wrote 0x{o:X5}: dev {dc:X4} file {fc:X4}");
        }
        Console.WriteLine("verify all blocks");
        foreach (var (o, l) in blocks)
        {
            ushort dc = d.DevCrc(o, l), fc = Dev.Crc16(pay.AsSpan((int)o, (int)l));
            if (dc != fc) { Console.WriteLine($"VERIFY FAIL at 0x{o:X5}: dev {dc:X4} file {fc:X4} -- not sending save/reset"); return 3; }
        }
        Console.WriteLine("verify OK; save (C4)");
        var sd = new byte[8]; BitConverter.GetBytes(dlen).CopyTo(sd, 0); BitConverter.GetBytes(ver).CopyTo(sd, 4);
        d.Cmd(0xC4, 8, 8, 0, sd);
        Console.WriteLine("reset (07)");
        try { d.Cmd(0x07, 8, 8, 0, null, 1500); } catch (Exception e) { Console.WriteLine("  reset reply: " + e.Message); }
        Console.WriteLine("done");
        return 0;
    }
}

