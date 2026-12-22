param([int]$Ms = 2000)
# Counts input reports of the X-mode gamepad with a timeout, so a hung controller shows up at once; lists gaps over 1.5 ms.
$d = Get-PnpDevice -PresentOnly | Where-Object { $_.InstanceId -match '^HID\\VID_2DC8&PID_310A&IG_0' } | Select-Object -First 1
if (-not $d) { 'no gamepad collection'; exit 1 }
$path = '\\?\' + ($d.InstanceId -replace '\\', '#') + '#{4d1e55b2-f16f-11cf-88cb-001111000030}'
Add-Type -TypeDefinition @'
using System; using System.Collections.Generic; using System.Diagnostics; using System.Linq; using System.Runtime.InteropServices; using System.Threading; using Microsoft.Win32.SafeHandles;
public static class RepCount {
 [DllImport("kernel32.dll", SetLastError=true, CharSet=CharSet.Unicode)] static extern SafeFileHandle CreateFile(string n, uint a, uint s, IntPtr sa, uint c, uint f, IntPtr t);
 [DllImport("kernel32.dll", SetLastError=true)] static extern bool ReadFile(SafeFileHandle h, byte[] b, int n, out int r, IntPtr ov);
 [DllImport("kernel32.dll", SetLastError=true)] static extern bool CancelIoEx(SafeFileHandle h, IntPtr ov);
 [DllImport("hid.dll")] static extern bool HidD_SetNumInputBuffers(SafeFileHandle h, int n);
 public static string Run(string p, int ms) {
  var h = CreateFile(p, 0x80000000, 3, IntPtr.Zero, 3, 0, IntPtr.Zero); if (h.IsInvalid) return "open error " + Marshal.GetLastWin32Error();
  HidD_SetNumInputBuffers(h, 512); var ts = new List<double>(ms * 2); var sw = Stopwatch.StartNew(); bool end = false;
  var th = new Thread(() => { var b = new byte[64]; int r; while (!end && ReadFile(h, b, 64, out r, IntPtr.Zero)) ts.Add(sw.Elapsed.TotalMilliseconds); }); th.Priority = ThreadPriority.Highest; th.Start();
  Thread.Sleep(ms); end = true; Thread.Sleep(30); CancelIoEx(h, IntPtr.Zero); th.Join(500);
  if (ts.Count < 60) return ts.Count + " reports in " + ms + " ms: the controller is not sending";
  var g = ts.Skip(50).Zip(ts.Skip(51), (a, b) => b - a).ToList(); var miss = g.Where(x => x > 1.5).ToList();
  return String.Format("{0:F1} reports/s, missed polls {1} of {2}, longest gap {3:F2} ms", (ts.Count - 51) * 1000.0 / (ts[ts.Count - 1] - ts[50]), miss.Count, g.Count, g.Max());
 } }
'@
[RepCount]::Run($path, $Ms)
