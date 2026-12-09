[CmdletBinding()]
param(
    [switch]$WebOnly,
    [switch]$Update,
    [switch]$Verify,
    [switch]$SkipComfy,
    [switch]$SkipLlama,
    [switch]$SkipApp,
    [string]$LlamaTag = 'b12359',
    [string]$LlamaCuda = '13.5',
    [string]$TorchIndex = 'cu130'
)

$ErrorActionPreference = 'Stop'
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    throw 'uv was not found. Install uv and rerun setup-backends.ps1.'
}
# Pin 3.12 so hosts with an older system Python (for example Ubuntu 22's 3.10) do not run setup on it.
& uv @('python', 'install', '3.12')
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
$options = @('run', '--no-project', '--python', '3.12', '--offline', 'python', (Join-Path $PSScriptRoot 'setup_backends.py'),
          '--llama-tag', $LlamaTag, '--llama-cuda', $LlamaCuda, '--torch-index', $TorchIndex)
if ($WebOnly) { $options += '--web-only' }
if ($Update) { $options += '--update' }
if ($Verify) { $options += '--verify' }
if ($SkipComfy) { $options += '--skip-comfy' }
if ($SkipLlama) { $options += '--skip-llama' }
if ($SkipApp -or -not $WebOnly) { $options += '--skip-app' }
& uv @options
exit $LASTEXITCODE
