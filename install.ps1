# Install Adjutant UI 0.2.8 for Windows (user-local, no admin required).
# This script only installs 0.2.8-windows.
# Usage:
#   powershell -ExecutionPolicy Bypass -File .\install.ps1
#   .\install.ps1 -Prefix "$env:LOCALAPPDATA\adjutant-ui"
#   .\install.ps1 -Freebuff
#   .\install.ps1 -NoFreebuff
[CmdletBinding()]
param(
    [string]$Prefix = "",
    [switch]$NoPath,
    [switch]$NoShortcut,
    [switch]$Freebuff,
    [switch]$NoFreebuff
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$Version = (Get-Content (Join-Path $Root "VERSION") -ErrorAction SilentlyContinue | Select-Object -First 1)
if ($Version) { $Version = $Version.Trim() }
$Expected = "0.2.8-windows"
if ($Version -ne $Expected) {
    Write-Error "This installer only installs Adjutant UI $Expected (VERSION is '$Version')."
}

if (-not $Prefix) {
    $Prefix = $Root
}

$py = Get-Command python -ErrorAction SilentlyContinue
if (-not $py) {
    Write-Error "python is required. Install Python 3 and re-run."
}

if ((Resolve-Path $Root).Path -ne (New-Item -ItemType Directory -Force -Path $Prefix | ForEach-Object { $_.FullName })) {
    Write-Host "Copying Adjutant UI to $Prefix"
    New-Item -ItemType Directory -Force -Path $Prefix | Out-Null
    foreach ($name in @("server.py", "conpty.py", "VERSION", "adjutant.cmd", "adjutant-ui.cmd", "README.md", "uninstall.ps1")) {
        $src = Join-Path $Root $name
        if (Test-Path $src) { Copy-Item -Force $src (Join-Path $Prefix $name) }
    }
    if (Test-Path (Join-Path $Root "www")) {
        Copy-Item -Recurse -Force (Join-Path $Root "www") (Join-Path $Prefix "www")
    }
} else {
    $Prefix = $Root
    Write-Host "Installing in place: $Prefix"
}

$agent = $null
if ($env:ADJUTANT_AGENT -and (Test-Path $env:ADJUTANT_AGENT)) {
    $agent = $env:ADJUTANT_AGENT
} elseif (Test-Path (Join-Path $env:USERPROFILE ".grok\bin\agent.exe")) {
    $agent = Join-Path $env:USERPROFILE ".grok\bin\agent.exe"
} elseif (Get-Command agent -ErrorAction SilentlyContinue) {
    $agent = (Get-Command agent).Source
} elseif (Get-Command grok -ErrorAction SilentlyContinue) {
    $agent = (Get-Command grok).Source
}

if (-not $agent) {
    Write-Host "Note: Grok Build is not installed for this user yet."
    Write-Host "Adjutant UI will still install. The agent console needs %USERPROFILE%\.grok\bin\agent.exe;"
    Write-Host "adjutant --shell works without it."
    Write-Host ""
}

if (-not $NoPath) {
    $userPath = [Environment]::GetEnvironmentVariable("Path", "User")
    if (-not $userPath) { $userPath = "" }
    $parts = $userPath -split ";" | Where-Object { $_ -and $_.Trim() }
    if ($parts -notcontains $Prefix) {
        $newPath = if ($userPath) { "$Prefix;$userPath" } else { $Prefix }
        [Environment]::SetEnvironmentVariable("Path", $newPath, "User")
        $env:Path = "$Prefix;$env:Path"
        Write-Host "Prepended $Prefix to the user PATH."
        Write-Host "Open a new terminal for 'adjutant' to resolve from PATH."
    }
}

if (-not $NoShortcut) {
    $ws = New-Object -ComObject WScript.Shell
    $startDir = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs"
    New-Item -ItemType Directory -Force -Path $startDir | Out-Null
    $lnkPath = Join-Path $startDir "Adjutant.lnk"
    $sc = $ws.CreateShortcut($lnkPath)
    $sc.TargetPath = Join-Path $Prefix "adjutant-ui.cmd"
    $sc.WorkingDirectory = $env:USERPROFILE
    $sc.WindowStyle = 7
    $sc.Description = "Adjutant command console for Grok Build"
    $sc.Hotkey = "Ctrl+Alt+A"
    $sc.Save()
    Write-Host "Start Menu shortcut: $lnkPath  (Ctrl+Alt+A)"

    $desk = [Environment]::GetFolderPath("Desktop")
    if ($desk) {
        $deskLnk = Join-Path $desk "Adjutant.lnk"
        $sc2 = $ws.CreateShortcut($deskLnk)
        $sc2.TargetPath = Join-Path $Prefix "adjutant-ui.cmd"
        $sc2.WorkingDirectory = $env:USERPROFILE
        $sc2.WindowStyle = 7
        $sc2.Description = "Adjutant command console for Grok Build"
        $sc2.Save()
        Write-Host "Desktop shortcut: $deskLnk"
    }
}

if ($Freebuff -and $NoFreebuff) {
    Write-Error "Pass only one of -Freebuff or -NoFreebuff."
}

$installFreebuff = [bool]$Freebuff
if (-not $Freebuff -and -not $NoFreebuff) {
    $interactive = $false
    try { $interactive = -not [Console]::IsInputRedirected } catch { $interactive = $false }
    if ($interactive) {
        $answer = Read-Host "Also install the freebuff agent? [y/N]"
        if ($answer -match '^(y|yes)$') { $installFreebuff = $true }
    }
}

$freebuffStatus = "not installed"
if ($installFreebuff) {
    if (Get-Command freebuff -ErrorAction SilentlyContinue) {
        $freebuffStatus = "already installed"
        Write-Host "freebuff agent is already installed."
    } else {
        $npmCmd = Get-Command npm.cmd -ErrorAction SilentlyContinue
        if (-not $npmCmd) { $npmCmd = Get-Command npm -ErrorAction SilentlyContinue }
        if (-not $npmCmd) {
            Write-Error "Node.js npm is required to install the freebuff agent. Adjutant UI is installed. Re-run with -Freebuff after Node.js is on PATH."
        }
        Write-Host "Installing freebuff agent (npm install -g freebuff)"
        & $npmCmd.Source install -g --no-fund --no-audit freebuff
        if ($LASTEXITCODE -ne 0) {
            Write-Error "npm install -g freebuff failed ($LASTEXITCODE). Adjutant UI is installed."
        }
        $freebuffStatus = "installed"
    }
}

Write-Host ""
Write-Host "Adjutant UI $Version installed."
Write-Host "  command : $(Join-Path $Prefix 'adjutant.cmd')"
Write-Host "  files   : $Prefix"
Write-Host "  grok    : $(if ($agent) { $agent } else { 'not found (install Grok Build for the agent console)' })"
Write-Host "  freebuff: $freebuffStatus"
Write-Host ""
Write-Host "Launch:    adjutant"
Write-Host "Elevated:  adjutant --elevated"
Write-Host "Imagine:   adjutant --imagine"
Write-Host "Shell:     adjutant --shell"
Write-Host "Classic:   adjutant --tui"
Write-Host "Stop:      adjutant --stop"
Write-Host ""
Write-Host "Hotkey:  Ctrl+Alt+A  (Win+T is the Windows taskbar; Super+T from the Kali build does not apply)"
