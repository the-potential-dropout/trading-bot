# Installs Trading Bot for the current user: copies the program to a folder and adds Start menu and desktop shortcuts.
# Run again to update; your config.json in the target folder is kept. To uninstall, delete the folder and the two shortcuts.
param([string]$Target = (Join-Path $env:USERPROFILE 'Trading Bot'))
$ErrorActionPreference = 'Stop'

$python = (& python -c "import sys, os; print(os.path.join(sys.base_prefix, 'pythonw.exe'))").Trim()
if (-not (Test-Path $python)) { throw 'Python 3.10 or newer is needed: https://www.python.org/downloads/' }

New-Item -ItemType Directory -Force $Target | Out-Null
Copy-Item (Join-Path $PSScriptRoot '*') $Target -Force -Include '*.py', 'icon.ico', 'README.md', 'LICENSE'
if (-not (Test-Path (Join-Path $Target 'config.json'))) { Copy-Item (Join-Path $PSScriptRoot 'config.json') $Target }

# The shortcut must carry the same app ID as the window, or a pinned icon would open plain Python.
Add-Type @'
using System; using System.Runtime.InteropServices;
public static class AppShortcut {
    [StructLayout(LayoutKind.Sequential, Pack = 4)] struct Key { public Guid g; public uint id; }
    [StructLayout(LayoutKind.Sequential)] struct Var { public ushort vt; public ushort a, b, c; public IntPtr p; public IntPtr q; }
    [ComImport, Guid("886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface IStore { void GetCount(out uint n); void GetAt(uint i, out Key k); void GetValue(ref Key k, out Var v); void SetValue(ref Key k, ref Var v); void Commit(); }
    [DllImport("shell32.dll", CharSet = CharSet.Unicode, PreserveSig = false)]
    static extern void SHGetPropertyStoreFromParsingName(string path, IntPtr ctx, int flags, ref Guid iid, out IStore store);
    public static void SetId(string path, string id) {
        Guid iid = typeof(IStore).GUID; IStore s;
        SHGetPropertyStoreFromParsingName(path, IntPtr.Zero, 2, ref iid, out s);
        Key k = new Key { g = new Guid("9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3"), id = 5 };
        Var v = new Var { vt = 31, p = Marshal.StringToCoTaskMemUni(id) };
        s.SetValue(ref k, ref v); s.Commit(); Marshal.FreeCoTaskMem(v.p); Marshal.ReleaseComObject(s);
    }
}
'@
$path = Join-Path ([Environment]::GetFolderPath('Programs')) 'Trading Bot.lnk'
$s = (New-Object -ComObject WScript.Shell).CreateShortcut($path)
$s.TargetPath = $python
$s.Arguments = '"' + (Join-Path $Target 'overlay.py') + '"'
$s.WorkingDirectory = $Target
$s.IconLocation = (Join-Path $Target 'icon.ico') + ',0'
$s.Description = 'Trading Bot: moomoo overlay (paper trading and advice only)'
$s.Save()
[AppShortcut]::SetId($path, 'the-potential-dropout.trading-bot')
# Copied, not created there: WScript.Shell cannot save into folders with non-Latin names such as a Chinese desktop.
$desktop = [Environment]::GetFolderPath('Desktop')
Copy-Item -LiteralPath $path -Destination $desktop -Force
"Shortcuts: $path and $desktop"
"Installed in $Target"
