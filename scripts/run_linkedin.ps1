param(
    [Parameter(Mandatory = $true)]
    [ValidateSet("auth", "token-status", "draft", "backlog", "publish", "history")]
    [string]$Command,

    [string]$ProjectId = "",
    [string]$RepoPath = "",
    [string]$DraftPath = "",
    [string]$ImagePath = "",
    [switch]$UseLlm,
    [switch]$Live,
    [switch]$YesPublish,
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
    $argsList = @("-m", "modules.linkedin_publisher.cli", $Command)
    if ($Command -eq "draft") {
        if ($ProjectId) { $argsList += @("--project-id", $ProjectId) }
        if ($RepoPath) { $argsList += @("--repo", $RepoPath) }
        if ($ImagePath) { $argsList += @("--image", $ImagePath) }
        if ($UseLlm) { $argsList += "--use-llm" }
    } elseif ($Command -eq "backlog") {
        if ($UseLlm) { $argsList += "--use-llm" }
    } elseif ($Command -eq "publish") {
        if ($DraftPath) { $argsList += @("--draft", $DraftPath) }
        if ($Live) { $argsList += "--live" }
        if ($YesPublish) { $argsList += "--yes-publish" }
        if ($Force) { $argsList += "--force" }
    }

    & $PythonExe @argsList
    exit $LASTEXITCODE
}
finally {
    Pop-Location
}
