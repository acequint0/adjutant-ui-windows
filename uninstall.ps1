# Remove Adjutant UI launchers, PATH entry, and shortcuts. Does not uninstall Grok.
[CmdletBinding()]
param(
    [string]$Prefix = ""
)

$ErrorActionPreference = "Continue"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
if (-not $Prefix) { $Prefix = $Root }

$adjutant = Join-Path $Prefix "adjutant.cmd"
if (Test-Path $adjutant) {
    & $adjutant --stop 2>$null | Out-Null
}

$wsStart = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs\Adjutant.lnk"
$desk = Join-Path ([Environment]::GetFolderPath("Desktop")) "Adjutant.lnk"
foreach ($lnk in @($wsStart, $desk)) {
    if (Test-Path $lnk) {
        Remove-Item -Force $lnk
        Write-Host "Removed $lnk"
    }
}

$userPath = [Environment]::GetEnvironmentVariable("Path", "User")
if ($userPath) {
    $parts = $userPath -split ";" | Where-Object { $_ -and ($_.TrimEnd("\") -ne $Prefix.TrimEnd("\")) }
    $newPath = $parts -join ";"
    if ($newPath -ne $userPath) {
        [Environment]::SetEnvironmentVariable("Path", $newPath, "User")
        Write-Host "Removed $Prefix from the user PATH."
    }
}

Write-Host "Adjutant UI uninstalled from PATH and shortcuts."
Write-Host "Files left in $Prefix (delete the folder yourself if you want them gone)."
Write-Host "Grok Build is unchanged. Launch it with: grok   or   agent"
