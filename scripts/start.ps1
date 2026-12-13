<#
.SYNOPSIS
Open Imagine Studio's service control panel, or manage services from the terminal.
.DESCRIPTION
Choose Everything, Rendering only or Web only in the browser. The panel remembers
network access and offers Start, Stop, Restart and logs. Closing it leaves services running.
Setup is separate: run setup-backends.ps1 once before starting services.
Use -Stop or -Restart for direct terminal actions; -Mode scopes the group.
#>
param(
    [ValidateSet('all', 'render', 'web')][string]$Mode,
    [string]$RenderHost,
    [string]$Model,
    [switch]$ListenAll,
    [switch]$NoBrowser,
    [switch]$Daemon,
    [switch]$RenderingOnly,
    [switch]$Start,
    [switch]$Stop,
    [switch]$Restart,
    [switch]$Cancel,
    [ValidateSet('llama', 'comfy', 'info', 'backend', 'frontend', 'selected')][string]$Target
)
$ErrorActionPreference = 'Stop'
try {
    if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
        throw 'uv was not found. Install uv, then run this launcher again.'
    }
    # Pin 3.12 so hosts with an older system Python (for example Ubuntu 22's 3.10) do not run the launcher on it.
    & uv @('python', 'install', '3.12')
    if ($LASTEXITCODE -ne 0) { throw "uv python install 3.12 failed with code $LASTEXITCODE." }
    $launcher = Join-Path $PSScriptRoot 'launcher.py'
    $options = @('run', '--no-project', '--python', '3.12', '--offline', 'python', $launcher)
    $directAction = $Start -or $Stop -or $Restart -or $Cancel
    if (-not $directAction) {
        $check = @('run', '--no-project', '--python', '3.12', '--offline', 'python', (Join-Path $PSScriptRoot 'setup_check.py'))
        if ($RenderingOnly) { $check += '--rendering-only' }
        elseif ($Mode) { $check += @('--mode', $Mode) }
        $state = @(& uv @check)
        if ($LASTEXITCODE -eq 0 -and $state.Count -gt 1) {
            $setupMode, $missing = $state
            $message = "Setup is incomplete for $setupMode mode: $($missing -join ', '). Start setup now?"
            $answer = if ($NoBrowser) {
                (Read-Host "$message [y/N]") -match '^(y|yes)$'
            } else {
                $shell = New-Object -ComObject WScript.Shell
                $shell.Popup($message, 0, 'Imagine Studio Setup', 0x24) -eq 6
            }
            if ($answer) {
                $setup = Join-Path $PSScriptRoot 'setup-backends.ps1'
                $setupArguments = "-NoProfile -ExecutionPolicy Bypass -File `"$setup`""
                if ($setupMode -eq 'web') { $setupArguments += ' -WebOnly' }
                Start-Process powershell.exe -ArgumentList $setupArguments
                exit 0
            }
        }
    }
    if ($RenderingOnly) { $options += '--rendering-only' }
    if ($Mode) { $options += @('--mode', $Mode) }
    if ($RenderHost) { $options += @('--render-host', $RenderHost) }
    if ($Model) { $options += @('--model', $Model) }
    if ($ListenAll) { $options += '--listen-all' }
    if ($NoBrowser) { $options += '--no-browser' }
    if ($Daemon) { $options += '--daemon' }
    if ($Start) { $options += '--start' }
    if ($Stop) { $options += '--stop' }
    if ($Restart) { $options += '--restart' }
    if ($Cancel) { $options += '--cancel' }
    if ($Target) { $options += @('--target', $Target) }
    & uv @options
    if ($LASTEXITCODE -ne 0) { throw "Launcher exited with code $LASTEXITCODE. See engines\launcher\controller.log for details." }
} catch {
    if (-not ($NoBrowser -or $Stop -or $Restart -or $Cancel)) {
        $shell = New-Object -ComObject WScript.Shell
        $null = $shell.Popup($_.Exception.Message, 0, 'Imagine Studio Launcher', 16)
    }
    Write-Error $_
    exit 1
}
