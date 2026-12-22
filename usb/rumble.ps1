param([int]$Seconds = 10, [int]$EveryMs = 16)
# Sends XInputSetState every $EveryMs (random values, like a game) while timestamping every HID report; prints misses.
$d = Get-PnpDevice -PresentOnly | Where-Object { $_.InstanceId -match '^HID\\VID_2DC8&PID_310A&IG_0' } | Select-Object -First 1
if (-not $d) { 'no XInput collection'; exit 1 }
$path = '\\?\' + ($d.InstanceId -replace '\\', '#') + '#{4d1e55b2-f16f-11cf-88cb-001111000030}'
Add-Type -TypeDefinition @'
using System; using System.Text; using System.Linq; using System.Diagnostics; using System.Threading; using System.Collections.Generic; using System.Runtime.InteropServices; using Microsoft.Win32.SafeHandles;
public static class RStress {
 [DllImport("kernel32.dll", SetLastError=true, CharSet=CharSet.Unicode)] static extern SafeFileHandle CreateFile(string n, uint a, uint s, IntPtr sa, uint c, uint f, IntPtr t);
 [DllImport("hid.dll")] static extern bool HidD_SetNumInputBuffers(SafeFileHandle h, int n);
 [DllImport("kernel32.dll", SetLastError=true)] static extern bool ReadFile(SafeFileHandle h, byte[] b, int n, out int r, IntPtr ov);
 [StructLayout(LayoutKind.Sequential)] public struct ST { public uint pkt; public ushort btn; public byte lt, rt; public short lx, ly, rx, ry; }
 [StructLayout(LayoutKind.Sequential)] public struct VIB { public ushort l, r; }
 [DllImport("xinput1_4.dll")] static extern int XInputGetState(int i, out ST s);
 [DllImport("xinput1_4.dll")] static extern int XInputSetState(int i, ref VIB v);
 [DllImport("winmm.dll")] static extern int timeBeginPeriod(int p);
 public static string Run(string path, int seconds, int every) {
  timeBeginPeriod(1);
  ST s; int pad = -1; for (int k = 0; k < 4; k++) if (XInputGetState(k, out s) == 0) { pad = k; break; }
  var h = CreateFile(path, 0x80000000, 3, IntPtr.Zero, 3, 0, IntPtr.Zero);
  if (h.IsInvalid) return "open " + Marshal.GetLastWin32Error();
  HidD_SetNumInputBuffers(h, 512);
  var ts = new List<double>(); var sets = new List<double>(); var sw = Stopwatch.StartNew(); var b = new byte[64];
  var th = new Thread(() => { int r; while (sw.ElapsedMilliseconds < seconds * 1000) { if (!ReadFile(h, b, b.Length, out r, IntPtr.Zero)) break; ts.Add(sw.Elapsed.TotalMilliseconds); } });
  th.Priority = ThreadPriority.Highest; th.Start();
  var rnd = new Random(1);
  while (sw.ElapsedMilliseconds < seconds * 1000) { var v = new VIB(); v.l = (ushort)rnd.Next(65536); v.r = (ushort)rnd.Next(65536); XInputSetState(pad, ref v); sets.Add(sw.Elapsed.TotalMilliseconds); Thread.Sleep(every); }
  th.Join(); var z = new VIB(); XInputSetState(pad, ref z);
  int miss = 0; double mg = 0; for (int i = 51; i < ts.Count; i++) { double g = ts[i] - ts[i - 1]; if (g > 1.5) miss++; mg = Math.Max(mg, g); }
  return String.Format("SetState x{0} (every {1} ms); reports {2} in {3:F0} ms ({4:F1}/s); misses {5}; max gap {6:F2} ms",
    sets.Count, every, ts.Count, ts.Last() - ts.First(), (ts.Count - 1) * 1000.0 / (ts.Last() - ts.First()), miss, mg);
 } }
'@
[RStress]::Run($path, $Seconds, $EveryMs)
