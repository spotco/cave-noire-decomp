param(
    [Parameter(Position = 0)]
    [string]$Source = "src\preview.asm",
    [string]$OutName = "CAVEN84",
    [string]$Ti84AsmDir = "",
    [switch]$Enhanced,
    [switch]$Emulate,
    [switch]$Send,
    [switch]$Run,
    [switch]$Archive
)

$ErrorActionPreference = "Stop"
$Ti84Root = $PSScriptRoot

# Resolve local spotco/ti84asm path: param > $env:TI84ASM_DIR > config.local.json > default
if (-not $Ti84AsmDir) { $Ti84AsmDir = $env:TI84ASM_DIR }
$ConfigLocal = Join-Path $Ti84Root "config.local.json"
if (-not $Ti84AsmDir -and (Test-Path $ConfigLocal)) {
    $cfg = Get-Content $ConfigLocal -Raw | ConvertFrom-Json
    if ($cfg.ti84asm_dir) { $Ti84AsmDir = $cfg.ti84asm_dir }
}
if (-not $Ti84AsmDir) { $Ti84AsmDir = "E:\dev\ti84asm" }
$Ti84AsmDir = (Resolve-Path $Ti84AsmDir).Path

$Spasm = Join-Path $Ti84AsmDir "tools\spasm.exe"
$TiInc = Join-Path $Ti84AsmDir "include"
$GenInc = Join-Path $Ti84Root "gen"
$Py = Join-Path $Ti84AsmDir ".venv\Scripts\python.exe"
$Usb = Join-Path $Ti84AsmDir "tools\ti84usb.py"

if (-not (Test-Path $Spasm)) {
    throw "spasm.exe not found at '$Spasm'. Follow spotco/ti84asm README to download SPASM-ng locally."
}

$SrcPath = if ([System.IO.Path]::IsPathRooted($Source)) { $Source } else { Join-Path $Ti84Root $Source }
if ($OutName.Length -gt 8) {
    throw "TI-84 program names must be <= 8 characters (got '$OutName')"
}

$BuildDir = Join-Path $Ti84Root "build"
New-Item -ItemType Directory -Force -Path $BuildDir | Out-Null
$OutPath = Join-Path $BuildDir "$OutName.8xp"

$spasmArgs = @("-I", $TiInc, "-I", $GenInc)
if ($Enhanced) { $spasmArgs += "-DCAVE_NOIRE_ENHANCED" }
$spasmArgs += @($SrcPath, $OutPath)

Write-Host "Assembling $SrcPath -> $OutPath (using $Spasm) ..."
& $Spasm @spasmArgs
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

if (Test-Path $Py) {
    & $Py $Usb inspect $OutPath
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}

if ($Send -or $Run) {
    $sendArgs = @($Usb, "send", $OutPath)
    if ($Archive) { $sendArgs += "--archive" } else { $sendArgs += "--ram" }
    & $Py @sendArgs
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}

if ($Run) {
    & $Py $Usb run $OutName --asm
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}
