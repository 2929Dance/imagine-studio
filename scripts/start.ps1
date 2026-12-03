<#
.SYNOPSIS
Open Imagine Studio's local service control panel.
.DESCRIPTION
Choose Everything, Rendering only or Web only in the browser. The panel remembers
network access and offers Start, Stop, Restart and logs. Closing it leaves services running.
Setup is separate: run setup-backends.ps1 once before starting services.
#>
param(
    [ValidateSet('all', 'render', 'web')][string]$Mode,
    [string]$RenderHost,
    [string]$Model,
    [switch]$ListenAll,
    [switch]$NoBrowser,
    [switch]$RenderingOnly,
    [switch]$Stop,
    [switch]$Restart
)
$ErrorActionPreference = 'Stop'
try {
    if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
        throw 'uv was not found. Install uv and run setup-backends.ps1 first.'
    }
    $launcher = Join-Path $PSScriptRoot 'launcher.py'
    if ($RenderingOnly) {
        if (-not $Mode) { $Mode = 'render' }
        if (-not $RenderHost) { $RenderHost = '0.0.0.0' }
    }
    $options = @('run', '--no-project', '--offline', 'python', $launcher)
    if ($Mode) { $options += @('--mode', $Mode) }
    if ($RenderHost) { $options += @('--render-host', $RenderHost) }
    if ($Model) { $options += @('--model', $Model) }
    if ($ListenAll) { $options += '--listen-all' }
    if ($NoBrowser) { $options += '--no-browser' }
    if ($Stop) { $options += @('--action', 'stop') }
    if ($Restart) { $options += @('--action', 'restart') }
    & uv @options
    if ($LASTEXITCODE -ne 0) { throw "Launcher exited with code $LASTEXITCODE. See engines\launcher\controller.log for details." }
} catch {
    if (-not $NoBrowser) {
        $shell = New-Object -ComObject WScript.Shell
        $null = $shell.Popup($_.Exception.Message, 0, 'Imagine Studio Launcher', 16)
    }
    Write-Error $_
    exit 1
}
