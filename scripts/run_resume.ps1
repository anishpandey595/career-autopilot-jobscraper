param(
    [Parameter(Mandatory = $true)]
    [ValidateSet("universal", "tailor")]
    [string]$Mode,

    [string]$JdPath = "",
    [string]$OutDir = "outputs\resumes",
    [string]$Name = "",
    [switch]$UseLlm,
    [switch]$Force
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
    $argsList = @("-m", "modules.resume_engine.cli", "--mode", $Mode, "--out-dir", $OutDir)
    if ($JdPath) { $argsList += @("--jd", $JdPath) }
    if ($Name) { $argsList += @("--name", $Name) }
    if ($UseLlm) { $argsList += "--use-llm" }
    if ($Force) { $argsList += "--force" }

    & $PythonExe @argsList
    exit $LASTEXITCODE
}
finally {
    Pop-Location
}
