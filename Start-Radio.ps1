# Start-Radio.ps1
# PowerShell Radio Pro — Windows launcher
# Run from PowerShell:  .\Start-Radio.ps1
# With category:        .\Start-Radio.ps1 -Category jazz
# Check deps:           .\Start-Radio.ps1 -Check

param(
    [string]$Category = "",
    [switch]$Check,
    [switch]$Help
)

# The Python app renders its own gradient ASCII logo on startup,
# so the launcher stays quiet to avoid a double banner.
if (-not $Help -and -not $Check) {
    Write-Host "  PowerShell Radio Pro - starting..." -ForegroundColor DarkCyan
}

# ── Help ──────────────────────────────────────────────────────────────────────
if ($Help) {
    Write-Host ""
    Write-Host "Usage:" -ForegroundColor Yellow
    Write-Host "  .\Start-Radio.ps1                   # Top Charts"
    Write-Host "  .\Start-Radio.ps1 -Category jazz    # Start on Jazz"
    Write-Host "  .\Start-Radio.ps1 -Category hindi   # Start on Hindi"
    Write-Host "  .\Start-Radio.ps1 -Check            # Check dependencies"
    Write-Host ""
    Write-Host "Categories: top, hindi, kannada, pop, rock, jazz, classical, news, favorites, recent"
    Write-Host ""
    exit 0
}

# ── Locate Python ─────────────────────────────────────────────────────────────
# Prefer the project's virtualenv when present so the launcher uses the same
# interpreter the developer tests with (and never the Windows Store alias stub).
function Test-Python311 {
    param([string]$VersionText)
    if ($VersionText -match "Python\s+(\d+)\.(\d+)") {
        $major = [int]$Matches[1]
        $minor = [int]$Matches[2]
        return ($major -gt 3) -or ($major -eq 3 -and $minor -ge 11)
    }
    return $false
}

$venvPython = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
$pythonExe = $null
if (Test-Path $venvPython) {
    $ver = & $venvPython --version 2>&1
    if (Test-Python311 "$ver") {
        $pythonExe = $venvPython
        Write-Host "  Python: $ver (venv)" -ForegroundColor Green
    } else {
        Write-Host "  [WARN] venv $ver is older than Python 3.11." -ForegroundColor Yellow
    }
}
if (-not $pythonExe) {
    foreach ($candidate in @("python", "python3", "py")) {
        try {
            $ver = & $candidate --version 2>&1
            if (Test-Python311 "$ver") {
                $pythonExe = $candidate
                Write-Host "  Python: $ver" -ForegroundColor Green
                break
            } elseif ($ver -match "Python") {
                Write-Host "  [WARN] Found $ver but Python 3.11+ is required." -ForegroundColor Yellow
            }
        } catch {}
    }
}

if (-not $pythonExe) {
    Write-Host ""
    Write-Host "  [ERROR] Python 3.11+ not found." -ForegroundColor Red
    Write-Host "  Download from: https://www.python.org/downloads/" -ForegroundColor Yellow
    Write-Host "  Make sure to check 'Add Python to PATH' during install." -ForegroundColor Yellow
    Write-Host ""
    pause
    exit 1
}

# ── Locate VLC ────────────────────────────────────────────────────────────────
$vlcDirs = @()
foreach ($key in @(
    "HKLM:\SOFTWARE\VideoLAN\VLC",
    "HKLM:\SOFTWARE\WOW6432Node\VideoLAN\VLC",
    "HKCU:\SOFTWARE\VideoLAN\VLC"
)) {
    try {
        $installDir = (Get-ItemProperty -Path $key -ErrorAction Stop).InstallDir
        if ($installDir) { $vlcDirs += $installDir }
    } catch {}
}
$vlcCmd = Get-Command vlc.exe -ErrorAction SilentlyContinue
if ($vlcCmd) { $vlcDirs += Split-Path -Parent $vlcCmd.Source }
$vlcDirs += @(
    "C:\Program Files\VideoLAN\VLC",
    "C:\Program Files (x86)\VideoLAN\VLC",
    "$env:LOCALAPPDATA\Programs\VideoLAN\VLC"
)
$vlcExe = $null
foreach ($dir in $vlcDirs) {
    $candidate = Join-Path $dir "vlc.exe"
    if (Test-Path $candidate) { $vlcExe = $candidate; break }
}
if ($vlcExe) {
    Write-Host "  VLC:    $vlcExe" -ForegroundColor Green
} else {
    Write-Host ""
    Write-Host "  [WARN] VLC not found via registry, PATH, or standard folders." -ForegroundColor Yellow
    Write-Host "  Download 64-bit VLC from: https://www.videolan.org/vlc/" -ForegroundColor Yellow
    Write-Host "  Continuing anyway (VLC may still be available to python-vlc)..."
    Write-Host ""
}

# ── Script directory ──────────────────────────────────────────────────────────
$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path

# ── Check mode ────────────────────────────────────────────────────────────────
if ($Check) {
    Write-Host ""
    $oldPyPath = $env:PYTHONPATH
    $srcPath = Join-Path $scriptDir "src"
    $env:PYTHONPATH = if ($oldPyPath) { "$srcPath;$oldPyPath" } else { $srcPath }
    try {
        & $pythonExe -m radio_ps --check
        $checkExit = $LASTEXITCODE
    } finally {
        $env:PYTHONPATH = $oldPyPath
    }
    exit $checkExit
}

# ── Install dependencies if needed ───────────────────────────────────────────
Write-Host ""
Write-Host "  Checking Python packages..." -ForegroundColor Cyan

$probeScript = @'
import importlib
mods = ("vlc", "rich", "requests", "PIL", "prompt_toolkit", "wcwidth", "radio_ps")
missing = []
for m in mods:
    try:
        importlib.import_module(m)
    except Exception:
        missing.append(m)
print(" ".join(missing))
'@
$probeOutput = & $pythonExe -c $probeScript 2>&1
if ($LASTEXITCODE -ne 0) {
    $missing = @("vlc", "rich", "requests", "PIL", "prompt_toolkit", "wcwidth", "radio_ps")
} else {
    $missing = @((($probeOutput | Out-String) -split "\s+") | Where-Object { $_ })
}
$needsInstall = $missing.Count -gt 0
foreach ($pkg in $missing) {
    Write-Host "  [MISSING] $pkg" -ForegroundColor Yellow
}

if ($needsInstall) {
    Write-Host ""
    Write-Host "  Missing packages: $($missing -join ', ')" -ForegroundColor Yellow
    Write-Host "  Python: $pythonExe" -ForegroundColor DarkGray
    $inVenv = $pythonExe -and ($pythonExe -match "\\.venv\\")
    if (-not $inVenv -and -not [Console]::IsInputRedirected) {
        Write-Host ""
        Write-Host "  Nothing is installed until you choose. Options:" -ForegroundColor Cyan
        Write-Host "    [1] Create a local .venv and install there (recommended - keeps your system Python clean)"
        Write-Host "    [2] Install into the current Python ($pythonExe)"
        Write-Host "    [3] Cancel"
        $choice = Read-Host "  Choose 1, 2 or 3 [1]"
        if ([string]::IsNullOrWhiteSpace($choice)) { $choice = "1" }
        switch ($choice.Trim()) {
            "1" {
                $venvDir = Join-Path $scriptDir ".venv"
                $venvPython = Join-Path $venvDir "Scripts\python.exe"
                Write-Host "  Creating .venv ..." -ForegroundColor Cyan
                & $pythonExe -m venv $venvDir
                if ($LASTEXITCODE -ne 0 -or -not (Test-Path $venvPython)) {
                    Write-Host "  [ERROR] Could not create .venv. Try manually:" -ForegroundColor Red
                    Write-Host "    cd $scriptDir; python -m venv .venv; .\.venv\Scripts\python.exe -m pip install -e ." -ForegroundColor Yellow
                    Write-Host ""
                    pause
                    exit 1
                }
                $pythonExe = $venvPython
            }
            "2" {
                # keep the detected interpreter
            }
            default {
                Write-Host "  Cancelled. Nothing was installed." -ForegroundColor Yellow
                Write-Host "  To install manually: cd $scriptDir; $pythonExe -m pip install -e ." -ForegroundColor DarkGray
                exit 0
            }
        }
    } else {
        # Non-interactive (piped input / CI): never silently change an
        # interpreter; keep the .venv path if we already have one, else stop.
        if (-not $inVenv) {
            Write-Host "  [ERROR] Missing packages and no interactive prompt available." -ForegroundColor Red
            Write-Host "  Install manually: cd $scriptDir; $pythonExe -m pip install -e ." -ForegroundColor Yellow
            Write-Host "  Or create a venv:  python -m venv .venv; .\.venv\Scripts\python.exe -m pip install -e ." -ForegroundColor Yellow
            exit 1
        }
    }
    Write-Host "  Installing missing packages into $pythonExe ..." -ForegroundColor Cyan
    Push-Location $scriptDir
    & $pythonExe -m pip install --quiet -e .
    $installExit = $LASTEXITCODE
    Pop-Location
    if ($installExit -ne 0) {
        Write-Host "  [ERROR] pip install failed. Try manually:" -ForegroundColor Red
        Write-Host "    cd radio_app_cli_powershell; $pythonExe -m pip install -e ." -ForegroundColor Yellow
        Write-Host ""
        pause
        exit 1
    }
    Write-Host "  Packages installed." -ForegroundColor Green
} else {
    Write-Host "  All packages present." -ForegroundColor Green
}

# ── Configure Windows Terminal for Unicode ────────────────────────────────────
# Ensure UTF-8 output so Rich renders box-drawing characters correctly
$oldPyIo = $env:PYTHONIOENCODING
$oldOutEnc = [Console]::OutputEncoding
$oldInEnc = [Console]::InputEncoding
$env:PYTHONIOENCODING = "utf-8"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
[Console]::InputEncoding  = [System.Text.Encoding]::UTF8

# ── Launch ────────────────────────────────────────────────────────────────────
Write-Host ""
Write-Host "  Launching radio..." -ForegroundColor Cyan
Write-Host ""

try {
    if ($Category -ne "") {
        & $pythonExe -m radio_ps -c $Category
    } else {
        & $pythonExe -m radio_ps
    }
    $exitCode = $LASTEXITCODE
} finally {
    $env:PYTHONIOENCODING = $oldPyIo
    [Console]::OutputEncoding = $oldOutEnc
    [Console]::InputEncoding = $oldInEnc
}

if ($exitCode -ne 0) {
    Write-Host ""
    Write-Host "  Radio exited with code $exitCode" -ForegroundColor Yellow
    Write-Host "  Run: .\Start-Radio.ps1 -Check  to diagnose issues" -ForegroundColor DarkGray
}

