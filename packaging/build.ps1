# Build a portable one-folder Windows package without replacing an older build.
$ErrorActionPreference = 'Stop'
$project = [System.IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
$python = Join-Path $project '.venv\Scripts\python.exe'
$spec = Join-Path $PSScriptRoot 'ProMS-PASS.spec'
$package = Join-Path $project 'dist\ProMS PASS'
if (-not (Test-Path -LiteralPath $python)) {
    throw "Build Python not found at $python. Create .venv and install requirements-build.txt."
}
if (Test-Path -LiteralPath $package) {
    throw "Existing package found at $package. Preserve or rename it before rebuilding."
}
$candidates = @()
if ($env:PROMS_PASS_R_HOME) { $candidates += $env:PROMS_PASS_R_HOME }
foreach ($base in @((Join-Path $env:LOCALAPPDATA 'Programs\R'), (Join-Path $env:ProgramFiles 'R'))) {
    if (Test-Path -LiteralPath $base) {
        $candidates += @(Get-ChildItem -LiteralPath $base -Directory -Filter 'R-*' |
            Sort-Object Name -Descending | ForEach-Object FullName)
    }
}
$rHome = $null
foreach ($candidate in $candidates) {
    if (Test-Path -LiteralPath (Join-Path $candidate 'bin\x64\Rscript.exe')) {
        $rHome = [System.IO.Path]::GetFullPath($candidate)
        break
    }
}
if (-not $rHome) { throw 'No installed 64-bit R runtime was found.' }
$env:PROMS_PASS_R_HOME = $rHome
Push-Location $project
try {
    & $python -m PyInstaller $spec --distpath (Join-Path $project 'dist') --workpath (Join-Path $project 'build')
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed with exit code $LASTEXITCODE" }
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'README-运行说明.txt') -Destination $package
    $examples = Join-Path $package 'examples'
    $docs = Join-Path $package 'docs'
    New-Item -ItemType Directory -Path $examples, $docs | Out-Null
    Copy-Item -LiteralPath (Join-Path $project 'config\batch-template.csv') -Destination $examples
    Copy-Item -LiteralPath (Join-Path $project 'config\enzyme-coverage-reference.csv') -Destination $examples
    Copy-Item -LiteralPath (Join-Path $project 'docs\graph-modules.md') -Destination $docs
    Copy-Item -LiteralPath (Join-Path $project 'docs\module-help.md') -Destination $docs
    Copy-Item -LiteralPath (Join-Path $project 'docs\workspace-core.md') -Destination $docs
    Copy-Item -LiteralPath (Join-Path $project 'docs\preset-batch.md') -Destination $docs
    Copy-Item -LiteralPath (Join-Path $project 'docs\gene-annotation.md') -Destination $docs
    Copy-Item -LiteralPath (Join-Path $project 'docs\data-workbench.md') -Destination $docs
    Copy-Item -LiteralPath (Join-Path $project 'docs\results-library.md') -Destination $docs
    Copy-Item -LiteralPath (Join-Path $project 'docs\go-kegg-integration.md') -Destination $docs
} finally {
    Pop-Location
}
Write-Output "Package ready: $package"
