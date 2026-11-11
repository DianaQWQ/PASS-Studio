# Build in a new explicit root. Run after preparing the locked runtimes and frontend there.
param([Parameter(Mandatory=$true)][string]$BuildRoot,[string]$OutputRoot)
$ErrorActionPreference = 'Stop'
$portableBuildRoot = [System.IO.Path]::GetFullPath($BuildRoot)
$portableBuildPython = Join-Path $portableBuildRoot 'build-env\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $portableBuildPython)) { throw 'Prepare the isolated build-env and runtimes first; see docs/DEVELOPMENT.md.' }
if ($OutputRoot) {
    & $portableBuildPython (Join-Path $PSScriptRoot 'build_portable.py') --root $portableBuildRoot --output-root $OutputRoot
} else {
    & $portableBuildPython (Join-Path $PSScriptRoot 'build_portable.py') --root $portableBuildRoot
}
if ($LASTEXITCODE -ne 0) { throw "Portable build failed: $LASTEXITCODE" }
