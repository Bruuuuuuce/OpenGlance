<#
.SYNOPSIS
    Builds a standalone, zero-Python portable Windows release package for OpenGlance.
.DESCRIPTION
    1. Compiles native/IrCapture.exe using the built-in .NET Framework 4.x compiler.
    2. Verifies / downloads the 4 SHA-256 checked ONNX models.
    3. Freezes OpenGlance.exe via PyInstaller (--onedir).
    4. Stages native/IrCapture.exe, ONNX models, icons, templates, and documentation.
    5. Runs OpenGlance.exe --self-check to verify the frozen package end-to-end.
    6. Packages OpenGlance-<Version>-win64.zip and SHA256SUMS.txt.
#>
param(
    [string]$Version = "v1.0.0",
    [string]$OutDir = "",
    [switch]$SkipZip
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
if (-not $OutDir) { $OutDir = $root }

Push-Location $root
try {
    Write-Host "[OpenGlance] Step 1/5: Building native/IrCapture.exe ..."
    & powershell -NoLogo -NoProfile -ExecutionPolicy Bypass -File (Join-Path $root "scripts\build_native.ps1")
    if ($LASTEXITCODE -ne 0) { throw "Native build failed (exit $LASTEXITCODE)" }

    Write-Host "[OpenGlance] Step 2/5: Verifying ONNX models & OFL UI fonts ..."
    python scripts\download_models.py
    if ($LASTEXITCODE -ne 0) { throw "Model verification/download failed (exit $LASTEXITCODE)" }
    python scripts\download_fonts.py
    if ($LASTEXITCODE -ne 0) { throw "Font verification/download failed (exit $LASTEXITCODE)" }

    Write-Host "[OpenGlance] Step 3/5: Freezing OpenGlance.exe with PyInstaller ..."
    python -m PyInstaller --noconfirm --clean packaging\OpenGlance.spec
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller build failed (exit $LASTEXITCODE)" }

    $bundle = Join-Path $root "dist\OpenGlance"
    if (-not (Test-Path (Join-Path $bundle "OpenGlance.exe"))) {
        throw "Frozen OpenGlance.exe not found at $bundle"
    }

    Write-Host "[OpenGlance] Step 4/5: Staging portable runtime assets, fonts & models ..."
    foreach ($sub in @("native", "models", "assets", "assets\fonts", "locales", "data", "captures", "scripts")) {
        New-Item -ItemType Directory -Path (Join-Path $bundle $sub) -Force | Out-Null
    }
    Copy-Item -Path (Join-Path $root "native\IrCapture.exe"), (Join-Path $root "native\IrCapture.cs") -Destination (Join-Path $bundle "native") -Force
    Copy-Item -Path (Join-Path $root "models\*.onnx") -Destination (Join-Path $bundle "models") -Force
    Copy-Item -Path (Join-Path $root "assets\app_icon.ico") -Destination (Join-Path $bundle "assets") -Force
    if (Test-Path (Join-Path $root "assets\fonts")) {
        $fontFiles = Get-ChildItem -Path (Join-Path $root "assets\fonts") -Include "*.ttf","*.otf","OFL-*.txt" -File -ErrorAction SilentlyContinue
        foreach ($ff in $fontFiles) {
            Copy-Item -Path $ff.FullName -Destination (Join-Path $bundle "assets\fonts") -Force
        }
    }
    if (Test-Path (Join-Path $root "locales")) {
        Copy-Item -Path (Join-Path $root "locales\*.json") -Destination (Join-Path $bundle "locales") -Force
    }
    Copy-Item -Path (Join-Path $root "data\config.example.json") -Destination (Join-Path $bundle "data") -Force
    Copy-Item -Path (Join-Path $root "scripts\adb_photo_example.ps1") -Destination (Join-Path $bundle "scripts") -Force
    foreach ($doc in @("LICENSE", "THIRD_PARTY_NOTICES.md", "README.md", "README.zh-CN.md", "CHANGELOG.md")) {
        $srcDoc = Join-Path $root $doc
        if (Test-Path $srcDoc) { Copy-Item -Path $srcDoc -Destination $bundle -Force }
    }

    Write-Host "[OpenGlance] Step 5/5: Running frozen OpenGlance.exe --self-check ..."
    $env:QT_QPA_PLATFORM = "offscreen"
    $stdoutLog = Join-Path $env:TEMP "openglance_selfcheck_out.txt"
    $stderrLog = Join-Path $env:TEMP "openglance_selfcheck_err.txt"
    Remove-Item -LiteralPath $stdoutLog, $stderrLog -Force -ErrorAction SilentlyContinue
    $p = Start-Process -FilePath (Join-Path $bundle "OpenGlance.exe") `
        -ArgumentList "--self-check" `
        -WorkingDirectory $bundle `
        -RedirectStandardOutput $stdoutLog `
        -RedirectStandardError $stderrLog `
        -PassThru -NoNewWindow
    if (-not $p.WaitForExit(60000)) {
        try { $p.Kill() } catch {}
        if (Test-Path $stdoutLog) { Get-Content $stdoutLog | Write-Host }
        if (Test-Path $stderrLog) { Get-Content $stderrLog | Write-Host }
        throw "Frozen OpenGlance.exe --self-check timed out (>60s)"
    }
    if (Test-Path $stdoutLog) { Get-Content $stdoutLog | Write-Host }
    if (Test-Path $stderrLog) { Get-Content $stderrLog | Write-Host }
    if ($p.ExitCode -ne 0) {
        throw "Frozen OpenGlance.exe --self-check failed (exit $($p.ExitCode))"
    }
    Write-Host "[OpenGlance] Frozen self-check PASSED!"

    if (-not $SkipZip) {
        New-Item -ItemType Directory -Path $OutDir -Force | Out-Null
        $zipName = "OpenGlance-$Version-win64.zip"
        $zipPath = Join-Path $OutDir $zipName
        if (Test-Path $zipPath) { Remove-Item -LiteralPath $zipPath -Force }
        Write-Host "[OpenGlance] Compressing $zipPath ..."
        $sevenZ = Get-Command 7z.exe -ErrorAction SilentlyContinue
        if ($sevenZ) {
            Push-Location (Split-Path -Parent $bundle)
            try {
                & $sevenZ.Source a -tzip -mx=5 -mmt=on $zipPath (Split-Path -Leaf $bundle) | Out-Null
                if ($LASTEXITCODE -ne 0) { throw "7z compression failed (exit $LASTEXITCODE)" }
            }
            finally { Pop-Location }
        } else {
            Compress-Archive -Path $bundle -DestinationPath $zipPath -CompressionLevel Optimal -Force
        }

        $zipHash = (Get-FileHash -Algorithm SHA256 -LiteralPath $zipPath).Hash.ToLowerInvariant()
        $exeHash = (Get-FileHash -Algorithm SHA256 -LiteralPath (Join-Path $bundle "OpenGlance.exe")).Hash.ToLowerInvariant()
        $irHash  = (Get-FileHash -Algorithm SHA256 -LiteralPath (Join-Path $bundle "native\IrCapture.exe")).Hash.ToLowerInvariant()

        $sumsPath = Join-Path $OutDir "SHA256SUMS.txt"
        @(
            "$zipHash  $zipName"
            "$exeHash  OpenGlance/OpenGlance.exe"
            "$irHash  OpenGlance/native/IrCapture.exe"
        ) | Set-Content -LiteralPath $sumsPath -Encoding ascii

        $sizeMb = [Math]::Round((Get-Item -LiteralPath $zipPath).Length / 1MB, 1)
        Write-Host "[OpenGlance] Portable release ready: $zipPath ($sizeMb MB)"
        Write-Host "[OpenGlance] SHA-256 checksums written to: $sumsPath"
    }
}
finally {
    Pop-Location
}
