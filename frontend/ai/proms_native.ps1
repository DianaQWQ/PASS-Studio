param([string]$Request, [string]$Bootstrap, [string]$Runner)
$cfg = Get-Content -LiteralPath $Request -Raw | ConvertFrom-Json
$engine = $cfg.internal
$env:PASS_AI_PROMS_INTERNAL = $engine
$env:PASS_AI_PROMS_EXE = $cfg.executable
$env:PASS_AI_PROMS_REQUEST = $Request
$env:PROMS_PASS_RSCRIPT = $cfg.rscript
$env:PYTHONPATH = "$engine\base_library.zip;$engine"
$env:PYTHONHOME = $engine
$env:PYTHONUTF8 = "1"
$env:PATH = "$engine;$env:PATH"
$env:MPLCONFIGDIR = Join-Path $cfg.output "mpl"
$env:LOCALAPPDATA = Join-Path $cfg.output "private"
$env:TEMP = Join-Path $cfg.output "tmp"
$env:TMP = $env:TEMP
New-Item -ItemType Directory -Force -Path $env:TEMP,$env:LOCALAPPDATA | Out-Null
$dll = (Join-Path $engine "python313.dll").Replace('"','""')
Add-Type -TypeDefinition @"
using System.Runtime.InteropServices;
public class PassAIRuntime{
[DllImport(@"$dll",CallingConvention=CallingConvention.Cdecl)]
public static extern void Py_SetPath([MarshalAs(UnmanagedType.LPWStr)] string path);
[DllImport(@"$dll",CallingConvention=CallingConvention.Cdecl)]
public static extern int Py_Main(int argc,[MarshalAs(UnmanagedType.LPArray, ArraySubType=UnmanagedType.LPWStr)] string[] argv);
}
"@
[Environment]::CurrentDirectory = (Split-Path -Parent $Request)
[PassAIRuntime]::Py_SetPath($env:PYTHONPATH)
exit [PassAIRuntime]::Py_Main(8,@("python","-S","-u",$Bootstrap,$Runner,$Request,$engine,$cfg.executable))
