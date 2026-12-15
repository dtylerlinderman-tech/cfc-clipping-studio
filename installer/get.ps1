# One-line install for Windows. Paste into PowerShell:
#
#   irm https://raw.githubusercontent.com/dtylerlinderman-tech/cfc-clipping-studio/main/installer/get.ps1 | iex
#
# Downloads the newest version from GitHub and runs its installer, so there's no ZIP
# to download or unzip. Running it again updates the app (as does the Update button).

# Wrapped in a script block so its settings don't stay in the PowerShell window.
& {
    $ErrorActionPreference = "Stop"
    $ProgressPreference = "SilentlyContinue"
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

    $repo = "dtylerlinderman-tech/cfc-clipping-studio"
    $work = Join-Path $env:TEMP ("clipping-get-" + [guid]::NewGuid().ToString("N").Substring(0, 8))
    New-Item -ItemType Directory -Force -Path $work | Out-Null
    try {
        Write-Host "Downloading CFC Clipping Studio..."
        $zip = Join-Path $work "app.zip"
        Invoke-WebRequest "https://github.com/$repo/archive/refs/heads/main.zip" -OutFile $zip -UseBasicParsing
        Expand-Archive $zip $work -Force
        $src = Get-ChildItem $work -Directory | Where-Object { Test-Path (Join-Path $_.FullName "installer\install.ps1") } | Select-Object -First 1
        if (-not $src) { throw "the download didn't contain the installer." }
        & powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $src.FullName "installer\install.ps1")
    } catch {
        Write-Host "Couldn't install Clipping Studio: $($_.Exception.Message)" -ForegroundColor Red
    } finally {
        Remove-Item $work -Recurse -Force -ErrorAction SilentlyContinue
    }
}
