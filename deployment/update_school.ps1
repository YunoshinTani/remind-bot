param(
    [switch]$PrepareOnly,
    [string]$ConnectionFile = '',
    [ValidateSet('deploy', 'pull', 'check', 'push')]
    [string]$Action = 'deploy'
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

if ($PrepareOnly -and $Action -ne 'deploy') { throw 'Do not combine -PrepareOnly with settings tasks.' }
$operation = if ($PrepareOnly) { 'prepare' } else { $Action }
if (-not $ConnectionFile) { $ConnectionFile = Join-Path $PSScriptRoot 'connection.local.json' }
$projectRoot = Split-Path -Parent $PSScriptRoot
$pythonPath = Join-Path $projectRoot '.venv\Scripts\python.exe'
& $pythonPath -X utf8 (Join-Path $PSScriptRoot 'school.py') $operation --connection $ConnectionFile
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
