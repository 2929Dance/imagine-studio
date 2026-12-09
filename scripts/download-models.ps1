[CmdletBinding()]
param([ValidateSet('sfw', 'nsfw')][string]$Profile)

$Root = Split-Path $PSScriptRoot -Parent
$Backend = Join-Path $Root 'backend'
$Tool = Join-Path $Backend 'tools\download_models.py'
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    throw 'uv was not found. Install uv and rerun download-models.ps1.'
}
& uv @('python', 'install', '3.12')
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
$arguments = @('run', '--project', $Backend, '--python', '3.12', 'python', $Tool)
if ($Profile) { $arguments += $Profile }

& uv @arguments
exit $LASTEXITCODE
