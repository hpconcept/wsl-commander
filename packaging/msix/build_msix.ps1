# Build the MSIX package from the PyInstaller output in dist\WSLCommander.
# Usage: .\packaging\msix\build_msix.ps1 -Version 1.3.3
# The package is unsigned: Partner Center signs it. Use -Layout to keep the
# folder for local testing with Add-AppxPackage -Register.
param(
    [Parameter(Mandatory)][ValidatePattern('^\d+\.\d+\.\d+$')][string]$Version,
    [string]$Dist = 'dist\WSLCommander',
    [string]$Layout = 'build\msix',
    [string]$Output = 'dist'
)
$ErrorActionPreference = 'Stop'
$root = Resolve-Path (Join-Path $PSScriptRoot '..\..')
Set-Location $root

$exe = Join-Path $Dist 'WSLCommander.exe'
if (-not (Test-Path $exe)) { throw "Build the app first: $exe not found." }

# The package architecture must match the executable's PE machine type.
$bytes = [IO.File]::ReadAllBytes((Resolve-Path $exe))
$machine = [BitConverter]::ToUInt16($bytes, [BitConverter]::ToInt32($bytes, 0x3C) + 4)
$arch = switch ($machine) { 0x8664 { 'x64' } 0xAA64 { 'arm64' } default { throw "Unsupported machine $machine" } }

$kits = "${env:ProgramFiles(x86)}\Windows Kits\10\bin"
$tools = Get-ChildItem "$kits\10.*\x64" -Directory | Sort-Object FullName | Select-Object -Last 1
if (-not $tools) { throw 'Windows SDK not found.' }

if (Test-Path $Layout) { Remove-Item -LiteralPath $Layout -Recurse -Force }
New-Item -ItemType Directory -Force $Layout, $Output | Out-Null
Copy-Item "$Dist\*" $Layout -Recurse
Copy-Item 'LICENSE', 'THIRD_PARTY_NOTICES.md' $Layout

python packaging\msix\make_assets.py "$Layout\Assets"
if ($LASTEXITCODE) { throw 'Could not create the tile images.' }

$manifest = (Get-Content packaging\msix\AppxManifest.xml -Raw -Encoding UTF8).
    Replace('{VERSION}', "$Version.0").Replace('{ARCH}', $arch)
[IO.File]::WriteAllText((Join-Path (Resolve-Path $Layout) 'AppxManifest.xml'), $manifest)

# resources.pri lets Windows pick the scaled and unplated images.
$config = Join-Path $root 'build\priconfig.xml'
& "$($tools.FullName)\makepri.exe" createconfig /cf $config /dq en-US /o | Out-Null
if ($LASTEXITCODE) { throw 'makepri createconfig failed.' }
& "$($tools.FullName)\makepri.exe" new /pr $Layout /cf $config /mn "$Layout\AppxManifest.xml" /of "$Layout\resources.pri" /o | Out-Null
if ($LASTEXITCODE) { throw 'makepri failed.' }

$package = Join-Path $Output "WSLCommander-v$Version-$arch.msix"
& "$($tools.FullName)\makeappx.exe" pack /d $Layout /p $package /o | Out-Null
if ($LASTEXITCODE) { throw 'makeappx failed.' }
Write-Output "Created $package"
