<#
.SYNOPSIS
    Example external capture hook template for OpenGlance.
.DESCRIPTION
    OpenGlance invokes external capture scripts headlessly with the arguments below and parses
    any output line ending with "-> <path-to-file.jpg>" as a saved snapshot to attach to alerts.

    Replace the capture command inside Invoke-RemoteCapture with your preferred mechanism
    (e.g., Termux:API `termux-camera-photo`, an Android Camera2 headless utility, or an IP webcam
    HTTP snapshot via `curl.exe`).

    No external hardware is required to use OpenGlance: local monitoring camera snapshots and
    on-demand local RGB/USB high-res capture work completely out of the box.
#>
param(
    [ValidateSet("front", "back", "both")]
    [string]$Camera = "front",
    [Parameter(Mandatory = $true)]
    [string]$PadIp,
    [int]$WarmupMs = 1000,
    [string]$OutDir = ".",
    [switch]$NoOpen
)

$ErrorActionPreference = "Stop"
New-Item -ItemType Directory -Path $OutDir -Force | Out-Null

$adb = Get-Command adb -ErrorAction SilentlyContinue
if (-not $adb) {
    Write-Error "adb.exe not found in PATH. Install Android Platform-Tools or replace this script with your own capture command."
    exit 1
}

$target = if ($PadIp -match ":\d+$") { $PadIp } else { "${PadIp}:5555" }
& $adb.Source connect $target | Out-Null

$ts = Get-Date -Format "yyyyMMdd_HHmmss"
$cams = if ($Camera -eq "both") { @("front", "back") } else { @($Camera) }

foreach ($cam in $cams) {
    $camId = if ($cam -eq "front") { "1" } else { "0" }
    $remotePath = "/sdcard/Download/openglance_${ts}_${cam}.jpg"
    $localPath = Join-Path $OutDir "external_${ts}_${cam}.jpg"

    # Example using Termux:API on the Android device (requires Termux + Termux:API installed):
    # Replace this line if you use a custom Android Camera2 binary or IP webcam endpoint.
    & $adb.Source -s $target shell "termux-camera-photo -c $camId $remotePath"
    if ($LASTEXITCODE -ne 0) {
        Write-Error "Remote capture failed on $target (camera=$cam). Customize scripts/adb_photo_example.ps1 for your device."
        exit 2
    }

    & $adb.Source -s $target pull $remotePath $localPath | Out-Null
    & $adb.Source -s $target shell "rm -f $remotePath" | Out-Null

    if (Test-Path -LiteralPath $localPath) {
        # OpenGlance parses stdout lines matching "-> <path.jpg>"
        Write-Output "SAVED ($cam) -> $localPath"
    }
}

exit 0
