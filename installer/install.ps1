# CFC Clipping Studio installer for Windows.
#
# Started by "Install on Windows.bat". Installs (or updates) the app for the current
# user only: no administrator rights needed, nothing is added to the system.
#
#   App:      %LOCALAPPDATA%\ClippingStudio   (code, its own Python, ffmpeg)
#             Folder names are kept short: Windows limits file paths to 260 characters
#             and some package files have very long names.
#   Library:  %USERPROFILE%\Clipping Studio                  (videos, clips, packs)
#
# Running it again updates the app and keeps the library and settings.

param(
    [string]$InstallDir = $(if ($env:CLIPPING_INSTALL_DIR) { $env:CLIPPING_INSTALL_DIR } else { Join-Path $env:LOCALAPPDATA "ClippingStudio" }),
    [string]$LibraryDir = $(if ($env:CLIPPING_LIBRARY_DIR) { $env:CLIPPING_LIBRARY_DIR } else { Join-Path $HOME "Clipping Studio" }),
    [switch]$NoShortcuts,  # for testing: don't touch the Desktop or Start menu
    [switch]$NoModels,     # for testing: don't download the speech and cut-out models now
    [switch]$NoStart,      # don't open the app at the end
    [int]$WaitPid = 0,     # the app's Update button: wait for that process to close first
    [switch]$Update,       # started by the Update button: reopen the app without a new browser tab
    [int]$Port = 8765      # with -Update: the port the app was on
)

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"   # downloads are far faster without PowerShell's progress bar
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

$Src = Split-Path $PSScriptRoot -Parent
$App = Join-Path $InstallDir "app"
$Tools = Join-Path $InstallDir "tools"
$Steps = 7
$script:Step = 0

function Say-Step([string]$text) {
    $script:Step++
    Write-Host ""
    Write-Host "[$script:Step/$Steps] $text" -ForegroundColor Cyan
}

function Stop-Install([string]$text) {
    Write-Host ""
    Write-Host "The install stopped: $text" -ForegroundColor Red
    Write-Host "Nothing you made is affected. Fix the problem above and run the installer again."
    if ($Update) {
        # This window opened by itself, so keep it open until the message has been read.
        $launcher = Join-Path $InstallDir "Clipping Studio.cmd"
        Read-Host "Press Enter to close this window and reopen Clipping Studio" | Out-Null
        if (Test-Path $launcher) { Start-Process -FilePath $launcher -ArgumentList "--no-browser", "--port", $Port }
    }
    exit 1
}
# Any other error still ends with the message above, rather than a window that just closes.
trap { Stop-Install "$($_.Exception.Message)" }

function Get-File([string]$url, [string]$out, [string]$what) {
    for ($try = 1; $try -le 3; $try++) {
        try {
            Invoke-WebRequest -Uri $url -OutFile $out -UseBasicParsing
            return
        } catch {
            if ($try -eq 3) { Stop-Install "couldn't download $what. Check the internet connection. ($($_.Exception.Message))" }
            Start-Sleep -Seconds 3
        }
    }
}

function Invoke-Checked([string]$what, [scriptblock]$cmd) {
    & $cmd
    if ($LASTEXITCODE -ne 0) { Stop-Install "$what failed (exit code $LASTEXITCODE)." }
}

if ($WaitPid) {
    Write-Host "Waiting for Clipping Studio to close..."
    try { Wait-Process -Id $WaitPid -Timeout 60 -ErrorAction Stop } catch { }
}

Write-Host "CFC Clipping Studio installer" -ForegroundColor White
Write-Host "Installing to: $InstallDir"
Write-Host "Your library:  $LibraryDir"

if (-not (Test-Path (Join-Path $Src "studio\web.py"))) {
    Stop-Install "the installer can't find the app's files next to it. Unzip the whole download first (right-click it, Extract All), then run 'Install on Windows' from the unzipped folder."
}
if (-not [Environment]::Is64BitOperatingSystem) { Stop-Install "Clipping Studio needs 64-bit Windows." }

New-Item -ItemType Directory -Force -Path $App, $Tools, $LibraryDir | Out-Null

# --- 1. the app's own files --------------------------------------------------------
Say-Step "Copying the app"
foreach ($dir in "studio", "web", "brand") {
    robocopy (Join-Path $Src $dir) (Join-Path $App $dir) /MIR /XD __pycache__ /NFL /NDL /NJH /NJS /NP | Out-Null
    if ($LASTEXITCODE -ge 8) { Stop-Install "couldn't copy the '$dir' folder (robocopy code $LASTEXITCODE)." }
}
foreach ($f in "app.py", "clip.py", "requirements.txt", "VERSION", "README.md", ".env.example") {
    $p = Join-Path $Src $f
    if (Test-Path $p) { Copy-Item $p $App -Force }
}
$Version = (Get-Content (Join-Path $App "VERSION") -Raw).Trim()
Write-Host "Version $Version"

# --- 2. uv, which installs Python and the packages --------------------------------
Say-Step "Getting the Python installer (uv)"
$Uv = Join-Path $Tools "uv.exe"
if (-not (Test-Path $Uv)) {
    $zip = Join-Path $env:TEMP "clipping-uv.zip"
    $tmp = Join-Path $env:TEMP "clipping-uv"
    Get-File "https://github.com/astral-sh/uv/releases/latest/download/uv-x86_64-pc-windows-msvc.zip" $zip "uv"
    if (Test-Path $tmp) { Remove-Item $tmp -Recurse -Force }
    Expand-Archive $zip $tmp -Force
    Copy-Item (Get-ChildItem $tmp -Recurse -Filter uv.exe | Select-Object -First 1).FullName $Uv
    Remove-Item $zip, $tmp -Recurse -Force
} else { Write-Host "Already there." }

# --- 3. Python and the packages ---------------------------------------------------
Say-Step "Installing Python and the packages (the first time takes a few minutes)"
# The app gets its own private copy of Python in tools\python, and the packages go
# straight into it. (No virtual environment: some security software, such as
# Microsoft Defender for Endpoint, blocks the small python.exe launcher a virtual
# environment uses.)
$env:UV_PYTHON_INSTALL_DIR = Join-Path $Tools "py"
$env:UV_PYTHON_PREFERENCE = "only-managed"   # never pick up some other Python on this computer
Invoke-Checked "Setting up Python" { & $Uv python install 3.12 --quiet }
$found = @(& $Uv python find 3.12)
$Py = if ($found.Count) { "$($found[0])".Trim() } else { "" }
if (-not $Py -or -not (Test-Path $Py)) { Stop-Install "couldn't find the Python it just installed." }
# yt-dlp is always brought up to date: YouTube changes often and an old copy stops downloading.
Invoke-Checked "Installing the packages" { & $Uv pip install --python $Py --break-system-packages -r (Join-Path $App "requirements.txt") --upgrade-package yt-dlp --quiet }

# --- 4. ffmpeg ----------------------------------------------------------------------
Say-Step "Getting ffmpeg (video tools)"
$Ff = Join-Path $Tools "ffmpeg"

# True when this ffmpeg runs and can draw captions (the 'ass' filter).
function Test-Ffmpeg([string]$exe) {
    try {
        $out = & $exe -hide_banner -filters 2>$null
        return [bool]($out -match "\bass\b")
    } catch { return $false }
}

$system = Get-Command ffmpeg.exe -ErrorAction SilentlyContinue
$systemProbe = Get-Command ffprobe.exe -ErrorAction SilentlyContinue
if (Test-Path (Join-Path $Ff "ffprobe.exe")) {
    Write-Host "Already there."
} elseif ($system -and $systemProbe -and (Test-Ffmpeg $system.Source)) {
    # One is already installed (for example with winget): use it rather than download another.
    Write-Host "Using the ffmpeg already on this computer: $($system.Source)"
} else {
    New-Item -ItemType Directory -Force -Path $Ff | Out-Null
    $zip = Join-Path $env:TEMP "clipping-ffmpeg.zip"
    $tmp = Join-Path $env:TEMP "clipping-ffmpeg"
    Write-Host "Downloading about 200 MB..."
    Get-File "https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-gpl.zip" $zip "ffmpeg"
    if (Test-Path $tmp) { Remove-Item $tmp -Recurse -Force }
    Expand-Archive $zip $tmp -Force
    foreach ($exe in "ffmpeg.exe", "ffprobe.exe") {
        Copy-Item (Get-ChildItem $tmp -Recurse -Filter $exe | Select-Object -First 1).FullName $Ff -Force
    }
    Remove-Item $zip, $tmp -Recurse -Force
}
if (Test-Path (Join-Path $Ff "ffmpeg.exe")) {
    if (-not (Test-Ffmpeg (Join-Path $Ff "ffmpeg.exe"))) {
        Remove-Item $Ff -Recurse -Force -ErrorAction SilentlyContinue
        Stop-Install ("ffmpeg didn't run. Security software on this computer may be blocking it. " +
            "Install ffmpeg another way (in a terminal: winget install Gyan.FFmpeg) or ask whoever manages this computer, then run the installer again.")
    }
}

# --- 5. fonts, models, icon -----------------------------------------------------------
Say-Step "Getting the CFC fonts and the speech model (about 600 MB the first time)"
$assetArgs = @((Join-Path $PSScriptRoot "setup_assets.py"), "--app", $App, "--icons", $InstallDir)
if ($NoModels) { $assetArgs += "--no-models" }
Invoke-Checked "Getting the fonts and models" { & $Py @assetArgs }
# The quote and carousel images are drawn in a browser. Edge or Chrome is used when
# installed (Playwright looks in these places); otherwise Playwright's own Chromium (about 150 MB).
$browsers = foreach ($base in $env:LOCALAPPDATA, $env:ProgramFiles, ${env:ProgramFiles(x86)}) {
    if ($base) { Join-Path $base "Microsoft\Edge\Application\msedge.exe"; Join-Path $base "Google\Chrome\Application\chrome.exe" }
}
if (-not ($browsers | Where-Object { Test-Path $_ })) {
    Write-Host "  Browser for the image designs..."
    Invoke-Checked "Getting the browser for images" { & $Py -m playwright install chromium }
}

# --- 6. settings ------------------------------------------------------------------------
Say-Step "Saving settings"
$EnvFile = Join-Path $App ".env"
if (-not (Test-Path $EnvFile)) {
    @(
        "# Clipping Studio settings for this computer. Running the installer again keeps this file.",
        "CLIPPING_MEDIA_DIR=$LibraryDir",
        "# AI_MODE=auto",
        "# ANTHROPIC_API_KEY="
    ) | Set-Content -Path $EnvFile -Encoding UTF8
    Write-Host "Library folder: $LibraryDir"
} else { Write-Host "Kept your existing settings." }

# Check the app loads and finds ffmpeg, the way it does when it starts.
Push-Location $App
& $Py -c "import studio.web"
$loadOk = $LASTEXITCODE -eq 0
& $Py -c "from studio.util import StudioError, require_ffmpeg`ntry: require_ffmpeg()`nexcept StudioError as e: print(e); raise SystemExit(1)"
$ffOk = $LASTEXITCODE -eq 0
Pop-Location
if (-not $loadOk) {
    Stop-Install ("some of the app's files couldn't be loaded (see the error above). If it names a file that " +
        "isn't found, the folder path may be too long for Windows: the app is in $InstallDir.")
}
if (-not $ffOk) { Stop-Install "the app can't find ffmpeg (see above)." }

# --- 7. launcher and shortcuts -------------------------------------------------------------
Say-Step "Adding the Clipping Studio shortcut"
$Launcher = Join-Path $InstallDir "Clipping Studio.cmd"
# Point at Python relative to the launcher (%~dp0): the launcher is saved as plain ASCII,
# so a full path with an accented user name (C:\Users\José\...) would come out garbled.
$PyRel = $Py
if ($Py.StartsWith($InstallDir.TrimEnd("\") + "\", [StringComparison]::OrdinalIgnoreCase)) {
    $PyRel = "%~dp0" + $Py.Substring($InstallDir.TrimEnd("\").Length + 1)
}
@(
    "@echo off",
    "title CFC Clipping Studio",
    "echo Starting Clipping Studio. Leave this window open while you work; close it to stop the app.",
    "set `"PATH=%~dp0tools\ffmpeg;%PATH%`"",
    "cd /d `"%~dp0app`"",
    "`"$PyRel`" app.py %*",
    "if errorlevel 1 pause"
) | Set-Content -Path $Launcher -Encoding ASCII

if (-not $NoShortcuts) {
    $shell = New-Object -ComObject WScript.Shell
    $places = @([Environment]::GetFolderPath("Desktop"), (Join-Path ([Environment]::GetFolderPath("Programs")) ""))
    foreach ($place in $places) {
        $lnk = $shell.CreateShortcut((Join-Path $place "Clipping Studio.lnk"))
        $lnk.TargetPath = $Launcher
        $lnk.WorkingDirectory = $InstallDir
        $lnk.IconLocation = (Join-Path $InstallDir "icon.ico")
        $lnk.Description = "CFC Clipping Studio"
        $lnk.Save()
    }
    Write-Host "Added 'Clipping Studio' to the Desktop and the Start menu."
}

Write-Host ""
Write-Host "Clipping Studio $Version is installed." -ForegroundColor Green
Write-Host "Open it any time from the 'Clipping Studio' shortcut on your Desktop or in the Start menu."
if ($Update) {
    # The page that started the update reloads itself, so don't open another tab.
    Write-Host "Opening it again; the page in your browser comes back by itself."
    Start-Process -FilePath $Launcher -ArgumentList "--no-browser", "--port", $Port
    Start-Sleep -Seconds 3
} elseif (-not $NoStart) {
    Write-Host "Opening it now..."
    Start-Process -FilePath $Launcher
}
