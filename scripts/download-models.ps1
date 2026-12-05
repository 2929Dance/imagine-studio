[CmdletBinding()]
param([ValidateSet('sfw', 'nsfw')][string]$Profile)

$Root = Split-Path $PSScriptRoot -Parent
$Backend = Join-Path $Root 'backend'
$Tool = Join-Path $Backend 'tools\download_models.py'
$arguments = @('run', '--project', $Backend, 'python', $Tool)
if ($Profile) { $arguments += $Profile }

& uv @arguments
exit $LASTEXITCODE
