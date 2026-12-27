<#
.SYNOPSIS
  Installs SmartDrop AI for the current Windows user. Run it again to update.
.DESCRIPTION
  Everything goes to %LOCALAPPDATA%\SmartDrop, also when this repository is inside WSL:
  Windows cannot build or run it reliably from a \\wsl.localhost path.
.PARAMETER NoSemantic
  Skip Sentence Transformers and its model, a large download. Folders are then matched by words.
.PARAMETER NoExtension
  Skip building the browser extension (needs Node.js 20 or later).
.PARAMETER NoRegister
  Do not connect Chrome and Edge, and do not add a Start menu shortcut.
#>
param([switch]$NoSemantic, [switch]$NoExtension, [switch]$NoRegister)

$ErrorActionPreference = 'Stop'
$repo = Split-Path $PSScriptRoot -Parent
$home_ = if ($env:SMARTDROP_HOME) { $env:SMARTDROP_HOME } else { Join-Path $env:LOCALAPPDATA 'SmartDrop' }
$venv = Join-Path $home_ 'venv'
$python = Join-Path $venv 'Scripts\python.exe'
$build = Join-Path $home_ 'build'

function Invoke-Step([string]$Name, [scriptblock]$Action) {
    Write-Host "==> $Name"
    $global:LASTEXITCODE = 0
    & $Action
    if ($LASTEXITCODE -ne 0) { throw "$Name failed (exit code $LASTEXITCODE)." }
}

function Copy-Source([string]$Name, [string[]]$Skip) {
    $target = Join-Path $build $Name
    # /MIR removes stale files, but never the excluded folders.
    robocopy (Join-Path $repo $Name) $target /MIR /XD $Skip /NFL /NDL /NJH /NJS /NP | Out-Null
    if ($LASTEXITCODE -ge 8) { throw "Copying $Name failed (robocopy exit code $LASTEXITCODE)." }
    $global:LASTEXITCODE = 0
    $target
}

New-Item -ItemType Directory -Force $build | Out-Null

if (-not (Test-Path $python)) {
    Invoke-Step 'Creating the Python environment' {
        $found = $null
        foreach ($version in '3.14', '3.13', '3.12') {
            try { $found = & py "-$version" -c 'import sys; print(sys.executable)' 2>$null } catch { }
            if ($found) { break }
        }
        if (-not $found) { throw 'Python 3.12 or later is required: https://www.python.org/downloads/' }
        & $found -m venv $venv
    }
} elseif (Test-Path (Join-Path $home_ 'service.json')) {
    Invoke-Step 'Stopping the running service' {
        & $python -c 'from smartdrop.client import stop_service; stop_service()'
    }
}

$backend = Copy-Source 'backend' @('build', '.venv', '__pycache__', '.pytest_cache')
Invoke-Step 'Installing the desktop app' {
    $package = if ($NoSemantic) { $backend } else { "$backend[semantic]" }
    & $python -m pip install --quiet --disable-pip-version-check $package
}
# The version number may not have changed, so make sure the current code is what is installed.
Invoke-Step 'Updating SmartDrop itself' {
    & $python -m pip install --quiet --disable-pip-version-check --no-deps --force-reinstall $backend
}
if (-not $NoSemantic) {
    Invoke-Step 'Downloading the language model (first time only)' {
        & $python -c 'from smartdrop.embed import SemanticBackend; SemanticBackend()'
    }
}

$extension = Join-Path $home_ 'extension'
if (-not $NoExtension) {
    if (-not (Get-Command npm -ErrorAction SilentlyContinue)) {
        throw 'Node.js is required to build the extension: https://nodejs.org (or use -NoExtension).'
    }
    $source = Copy-Source 'extension' @('node_modules', '.output', '.wxt')
    Push-Location $source
    try {
        Invoke-Step 'Installing extension dependencies' { npm ci --no-fund --no-audit --loglevel=error }
        Invoke-Step 'Building the extension' { npm run build --silent }
    } finally { Pop-Location }
    robocopy (Join-Path $source '.output\chrome-mv3') $extension /MIR /NFL /NDL /NJH /NJS /NP | Out-Null
    if ($LASTEXITCODE -ge 8) { throw 'Copying the built extension failed.' }
    $global:LASTEXITCODE = 0
}

if (-not $NoRegister) {
    Invoke-Step 'Connecting Chrome and Edge' { & (Join-Path $venv 'Scripts\smartdrop-register.exe') }
    $shell = New-Object -ComObject WScript.Shell
    $programs = [Environment]::GetFolderPath('Programs')
    $shortcut = $shell.CreateShortcut((Join-Path $programs 'SmartDrop AI.lnk'))
    $shortcut.TargetPath = Join-Path $venv 'Scripts\smartdrop.exe'
    $shortcut.WorkingDirectory = $home_
    $shortcut.Save()
}

Write-Host ''
Write-Host "SmartDrop is installed. Start it from the Start menu, or run:"
Write-Host "  $(Join-Path $venv 'Scripts\smartdrop.exe')"
if (-not $NoExtension) {
    Write-Host ''
    Write-Host 'To add the extension, open chrome://extensions or edge://extensions, turn on'
    Write-Host 'Developer mode, choose "Load unpacked" and select this folder:'
    Write-Host "  $extension"
}
