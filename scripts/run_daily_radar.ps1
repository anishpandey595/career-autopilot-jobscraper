param(
    [int]$Top = 10,
    [int]$MaxTailor = 5,
    [string]$Sources = "feeds,ats",
    [switch]$OfflineSample,
    [switch]$NoPdf
)

[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$RepoRoot = Split-Path -Parent $PSScriptRoot
$PythonExe = Join-Path $RepoRoot ".venv\Scripts\python.exe"

if (-not (Test-Path $PythonExe)) {
    Write-Error "Virtual environment not found at $PythonExe"
    exit 1
}

Push-Location $RepoRoot
try {
    $argsList = @(
        "-m", "modules.job_radar.cli",
        "--top", "$Top",
        "--max-tailor", "$MaxTailor",
        "--sources", $Sources
    )
    if ($OfflineSample) { $argsList += "--offline-sample" }
    if ($NoPdf) { $argsList += "--no-pdf" }

    & $PythonExe @argsList
    exit $LASTEXITCODE
}
finally {
    Pop-Location
}
