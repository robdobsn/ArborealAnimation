<#
.SYNOPSIS
    Run all four parallel post-processing phases in sequence.

.DESCRIPTION
    Executes PostProcPh1 through PostProcPh4 for the given project.
    If only one project exists under projects/, it is selected automatically.
    Display is disabled by default; pass -Display to enable interactive viewers.

.EXAMPLE
    .\run_parallel_postproc.ps1
    .\run_parallel_postproc.ps1 example
    .\run_parallel_postproc.ps1 example -Display
#>

param(
    [Parameter(Position = 0, HelpMessage = "Project name (folder under projects/)")]
    [string]$Project,

    [switch]$Display
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

# Resolve locate/ directory regardless of where the script is invoked from
Push-Location (Split-Path -Parent $MyInvocation.MyCommand.Definition)
try {

    # Auto-detect project when not specified
    if (-not $Project) {
        $projectsDir = Join-Path (Split-Path -Parent $PSScriptRoot) "projects"
        if (-not (Test-Path $projectsDir)) {
            $projectsDir = Join-Path $PSScriptRoot ".." "projects"
        }
        $dirs = @(Get-ChildItem -Path $projectsDir -Directory -ErrorAction SilentlyContinue)
        if ($dirs.Count -eq 1) {
            $Project = $dirs[0].Name
            Write-Host "Auto-detected project: $Project" -ForegroundColor Cyan
        } elseif ($dirs.Count -eq 0) {
            throw "No project folders found under $projectsDir"
        } else {
            throw "Multiple projects found ($($dirs.Name -join ', ')). Please specify one, e.g.: .\run_parallel_postproc.ps1 $($dirs[0].Name)"
        }
    }

    # Clear any activated venv so uv uses the project's own environment
    if ($env:VIRTUAL_ENV) {
        $savedVenv = $env:VIRTUAL_ENV
        Remove-Item Env:VIRTUAL_ENV
    } else {
        $savedVenv = $null
    }

    $displayArgs = @()
    if (-not $Display) { $displayArgs = @("--no-display") }

    Write-Host "==========================================" -ForegroundColor Cyan
    Write-Host "  Parallel Post-Processing: $Project"       -ForegroundColor Cyan
    Write-Host "==========================================" -ForegroundColor Cyan

    Write-Host ""
    Write-Host "--- Phase 1: Brightness timeline & sync detection ---" -ForegroundColor Yellow
    & uv run python -m methods.parallel.PostProcPh1 $Project $displayArgs
    if ($LASTEXITCODE -ne 0) { throw "Phase 1 failed (exit code $LASTEXITCODE)" }

    Write-Host ""
    Write-Host "--- Phase 2: Anchor extraction & binary decoding ---" -ForegroundColor Yellow
    & uv run python -m methods.parallel.PostProcPh2 $Project $displayArgs
    if ($LASTEXITCODE -ne 0) { throw "Phase 2 failed (exit code $LASTEXITCODE)" }

    Write-Host ""
    Write-Host "--- Phase 3: Cross-cycle voting ---" -ForegroundColor Yellow
    & uv run python -m methods.parallel.PostProcPh3 $Project
    if ($LASTEXITCODE -ne 0) { throw "Phase 3 failed (exit code $LASTEXITCODE)" }

    Write-Host ""
    Write-Host "--- Phase 4: Multi-camera triangulation ---" -ForegroundColor Yellow
    & uv run python -m methods.parallel.PostProcPh4 $Project
    if ($LASTEXITCODE -ne 0) { throw "Phase 4 failed (exit code $LASTEXITCODE)" }

    Write-Host ""
    Write-Host "==========================================" -ForegroundColor Green
    Write-Host "  All phases complete."                      -ForegroundColor Green
    Write-Host "==========================================" -ForegroundColor Green

} finally {
    if ($savedVenv) { $env:VIRTUAL_ENV = $savedVenv }
    Pop-Location
}
