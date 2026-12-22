param([ValidateSet('song', 'stop')][string]$Cmd = 'song')
# Service mode of the music firmware (tools/mkplayer.py): starts or stops the tune from the PC through rumble packets.
Add-Type -TypeDefinition @'
using System.Runtime.InteropServices; using System.Threading;
public static class SynthCtl {
 [StructLayout(LayoutKind.Sequential)] public struct ST { public uint pkt; public ushort btn; public byte lt, rt; public short lx, ly, rx, ry; }
 [StructLayout(LayoutKind.Sequential)] public struct VIB { public ushort l, r; }
 [DllImport("xinput1_4.dll")] static extern int XInputGetState(int i, out ST s);
 [DllImport("xinput1_4.dll")] static extern int XInputSetState(int i, ref VIB v);
 public static int Send(params int[] b) { int n = 0; for (int p = 0; p < 4; p++) { ST s; if (XInputGetState(p, out s) != 0) continue; n++;
   for (int k = 0; k < b.Length; k += 2) { var v = new VIB(); v.l = (ushort)(b[k] << 8); v.r = (ushort)(b[k + 1] << 8); XInputSetState(p, ref v); Thread.Sleep(25); } } return n; }
}
'@
$n = switch ($Cmd) { 'song' { [SynthCtl]::Send(0xA5, 0x5A, 0x5A, 0xA5, 0xFF, 2) } 'stop' { [SynthCtl]::Send(0xA5, 0x5A, 0x5A, 0xA5, 0xFF, 0) } }
"$Cmd sent to $n pad(s)"
