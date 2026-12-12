param(
    [Parameter(Mandatory = $true)]
    [ValidateSet("status", "morning", "sync-gmail", "canva-prep")]
    [string]$Command,

    [int]$Top = 10,
    [int]$MaxTailor = 3,
    [string]$Sources = "feeds,ats",
    [string]$AlertsFile = "",
    [string]$StatusesFile = "",
    [string]$JdPath = "",
    [string]$JobId = "",
    [switch]$Universal,
    [switch]$OfflineSample,
    [switch]$NoPdf
)

[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$RepoRoot = $PSScriptRoot | Split-Path -Parent
$PythonExe = Join-Path $RepoRoot ".venv\Scripts\python.exe"

if (-not (Test-Path $PythonExe)) {
    Write-Error "Virtual environment not found at $PythonExe"
    exit 1
}

Push-Location $RepoRoot
try {
    $argsList = @("career_cli.py", $Command)
    if ($Command -eq "morning") {
        $argsList += @("--top", "$Top", "--max-tailor", "$MaxTailor", "--sources", $Sources)
        if ($AlertsFile) { $argsList += @("--alerts-file", $AlertsFile) }
        if ($StatusesFile) { $argsList += @("--statuses-file", $StatusesFile) }
        if ($OfflineSample) { $argsList += "--offline-sample" }
        if ($NoPdf) { $argsList += "--no-pdf" }
    } elseif ($Command -eq "sync-gmail") {
        if ($StatusesFile) { $argsList += @("--statuses", $StatusesFile) }
        if ($AlertsFile) { $argsList += @("--alerts", $AlertsFile) }
    } elseif ($Command -eq "canva-prep") {
        if ($Universal) { $argsList += "--universal" }
        elseif ($JdPath) { $argsList += @("--jd", $JdPath) }
        elseif ($JobId) { $argsList += @("--job-id", $JobId) }
    }

    & $PythonExe @argsList
    exit $LASTEXITCODE
}
finally {
    Pop-Location
}
