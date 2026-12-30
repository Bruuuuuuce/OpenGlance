# Build OpenGlance native WinRT IR camera bridge (native\IrCapture.exe)
# Uses the built-in Windows .NET Framework 4.x C# compiler (no Visual Studio required).
$ErrorActionPreference = 'Stop'

$repoRoot = Split-Path -Parent $PSScriptRoot
$src = Join-Path $repoRoot 'native\IrCapture.cs'
$out = Join-Path $repoRoot 'native\IrCapture.exe'

$fxCandidates = @(
    "$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319",
    "$env:WINDIR\Microsoft.NET\Framework\v4.0.30319"
)
$fx = $fxCandidates | Where-Object { Test-Path (Join-Path $_ 'csc.exe') } | Select-Object -First 1
if (-not $fx) {
    throw "Could not find .NET Framework 4.x csc.exe under $env:WINDIR\Microsoft.NET"
}
$csc = Join-Path $fx 'csc.exe'

$wm = "$env:WINDIR\System32\WinMetadata"
if (-not (Test-Path (Join-Path $wm 'Windows.Media.winmd'))) {
    throw "Windows WinMetadata not found at $wm (Windows 10/11 required)."
}

Write-Host "[OpenGlance] Building native\IrCapture.exe via $csc ..."
& $csc /nologo /optimize+ /target:exe /out:$out `
    "/r:$fx\System.Runtime.dll" `
    "/r:$fx\System.Runtime.WindowsRuntime.dll" `
    "/r:$fx\System.Runtime.InteropServices.WindowsRuntime.dll" `
    "/r:$wm\Windows.Foundation.winmd" `
    "/r:$wm\Windows.Media.winmd" `
    "/r:$wm\Windows.Graphics.winmd" `
    "/r:$wm\Windows.Storage.winmd" `
    "/r:$wm\Windows.Devices.winmd" `
    $src

if ($LASTEXITCODE -ne 0) {
    throw "csc.exe failed with exit code $LASTEXITCODE"
}

$info = Get-Item $out
Write-Host ("[OpenGlance] Build succeeded: {0} ({1:N0} bytes)" -f $info.FullName, $info.Length)
