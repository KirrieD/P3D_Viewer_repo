param([string]$Python = 'python', [switch]$Clean)

$ErrorActionPreference = 'Stop'
Push-Location -LiteralPath $PSScriptRoot
try {
    $output = Join-Path $PSScriptRoot '_build/viewer-dist'
    $helperDist = Join-Path $PSScriptRoot '_build/reader-dist'
    $readerSource = Join-Path $PSScriptRoot 'third_party/dzob_odol_reader'
    $buildFlags = @('--noconfirm')
    if ($Clean) { $buildFlags += '--clean' }
    & $Python -B -m PyInstaller @buildFlags --onedir --console --name odol56_reader `
        --distpath $helperDist --workpath '_build/reader-work' --specpath '_build' `
        (Join-Path $readerSource 'reader.py')
    if ($LASTEXITCODE -ne 0) { throw "ODOL reader build failed: $LASTEXITCODE" }

    & $Python -B -m PyInstaller @buildFlags --distpath $output --workpath '_build/viewer-work' `
        'P3D_Viewer_repo.spec'
    if ($LASTEXITCODE -ne 0) { throw "Viewer build failed: $LASTEXITCODE" }

    $viewer = Join-Path $output 'P3D_Viewer_repo'
    $tools = New-Item -ItemType Directory -Path (Join-Path $viewer 'tools') -Force
    Copy-Item -LiteralPath (Join-Path $helperDist 'odol56_reader') -Destination $tools.FullName -Recurse
    Copy-Item -LiteralPath $readerSource -Destination (Join-Path $tools.FullName 'odol56_reader/source') -Recurse
    Copy-Item -LiteralPath 'DePbo64.dll' -Destination $viewer
    Write-Output (Join-Path $viewer 'P3D_Viewer_repo.exe')
} finally {
    Pop-Location
}
