# Starts llama-server, ComfyUI, the backend API and the Vite frontend (http://127.0.0.1:5173); skips any that already answer on their port.
# Usage: scripts\start.ps1 [-Mode all|render|web] [-RenderHost <address>] [-Model <gguf filename in backend\models>] [-ListenAll] [-Daemon] [-Stop]
#   default: stays in the terminal streaming logs; Ctrl+C stops what it started.  -Daemon: start detached and return.
#   -ListenAll: expose the UI only. -RenderHost: bind ComfyUI and llama.cpp (default 127.0.0.1; trusted networks only).
param(
    [ValidateSet('all', 'render', 'web')]
    [string]$Mode = 'all',
    [string]$RenderHost = '127.0.0.1',
    [string]$Model = 'gemma-4-31B-it-UD-IQ2_M.gguf',
    [switch]$ListenAll,
    [switch]$Daemon,
    [switch]$Stop
)
$ErrorActionPreference = 'Stop'
if ($Mode -eq 'web') { $env:IMAGINE_WEB_ONLY = 'true' }
$uiHost = '127.0.0.1'
$root = Split-Path -Parent $PSScriptRoot
if ($ListenAll -or (Test-Path (Join-Path $root '.listen'))) { $env:IMAGINE_LISTEN_ALL = '1'; $uiHost = '0.0.0.0' }
$logs = Join-Path $root 'engines\logs'
New-Item -ItemType Directory -Force $logs | Out-Null

$services = @(
    @{ Name = 'llama'; Port = 8080; Dir = $root
       Exe = Join-Path $root 'engines\llama.cpp\llama-server.exe'
       Args = @('-m', (Join-Path $root "backend\models\$Model"), '-ngl', '999', '-fa', 'on', '-c', '3072', '-np', '1',
                '-b', '2048', '-ub', '512', '-ctk', 'q8_0', '-ctv', 'q8_0', '-t', '8', '-tb', '16', '--jinja',
                '--reasoning', 'off', '--temp', '1.0', '--top-k', '64', '--top-p', '0.95', '--min-p', '0',
                '--repeat-penalty', '1.0', '-n', '2800', '--no-context-shift', '--host', $RenderHost, '--port', '8080') },
    @{ Name = 'comfy'; Port = 8188; Dir = Join-Path $root 'engines\ComfyUI'
       Exe = Join-Path $root 'engines\ComfyUI\.venv\Scripts\python.exe'
       Args = @('-X', 'utf8', 'main.py', '--port', '8188', '--listen', $RenderHost, '--disable-auto-launch', '--preview-method', 'auto') },
    @{ Name = 'backend'; Port = 8000; Dir = Join-Path $root 'backend'
       Exe = 'uv'
       Args = @('run', '--link-mode=copy', 'uvicorn', 'app.main:app', '--port', '8000') },
    @{ Name = 'frontend'; Port = 5173; Dir = Join-Path $root 'frontend'
       Exe = if (Get-Command node -ErrorAction SilentlyContinue) { 'node' } else { 'C:\Program Files\nodejs\node.exe' }
       Args = @('node_modules\vite\bin\vite.js', '--host', $uiHost, '--port', '5173', '--strictPort') }
)
if ($Mode -eq 'render') { $services = @($services | Where-Object { $_.Name -in @('llama', 'comfy') }) }
if ($Mode -eq 'web') { $services = @($services | Where-Object { $_.Name -in @('backend', 'frontend') }) }

function Get-Listener($port) {
    Get-NetTCPConnection -State Listen -LocalPort $port -ErrorAction SilentlyContinue | Select-Object -First 1
}

$started = @()
foreach ($s in $services) {
    $l = Get-Listener $s.Port
    if ($Stop) {
        if ($l) { Stop-Process -Id $l.OwningProcess -Force; Write-Host "$($s.Name): stopped" }
        continue
    }
    if ($l) { Write-Host "$($s.Name): already running on :$($s.Port)"; continue }
    $s.Out = Join-Path $logs "$($s.Name).out.log"
    $s.Err = Join-Path $logs "$($s.Name).err.log"
    $s.Proc = Start-Process -FilePath $s.Exe -ArgumentList $s.Args -WorkingDirectory $s.Dir -WindowStyle Hidden -PassThru `
        -RedirectStandardOutput $s.Out -RedirectStandardError $s.Err
    $s.Pos = @{ ($s.Out) = 0L; ($s.Err) = 0L }
    $started += $s
    Write-Host "$($s.Name): starting on :$($s.Port) (logs in engines\logs)"
}

if ($Stop -or $Daemon -or -not $started) { return }

# Foreground: stream the logs until Ctrl+C (or every service has exited), then stop what this run started.
function Read-NewLines($s, $path) {
    try {
        $fs = [IO.File]::Open($path, 'Open', 'Read', 'ReadWrite')
        try {
            $null = $fs.Seek($s.Pos[$path], 'Begin')
            $text = (New-Object IO.StreamReader($fs)).ReadToEnd()
            $s.Pos[$path] = $fs.Position
        } finally { $fs.Dispose() }
        foreach ($line in ($text -split "`r?`n")) { if ($line) { Write-Host "[$($s.Name)] $line" } }
    } catch { }
}

Write-Host "`nRunning in the foreground: Ctrl+C stops the services started by this run (use -Daemon to detach)."
try {
    while ($started | Where-Object { -not $_.Proc.HasExited }) {
        foreach ($s in $started) { Read-NewLines $s $s.Out; Read-NewLines $s $s.Err }
        Start-Sleep -Milliseconds 500
    }
} finally {
    foreach ($s in $started) {
        if (-not $s.Proc.HasExited) { & taskkill.exe /PID $s.Proc.Id /T /F *> $null; Write-Host "$($s.Name): stopped" }
    }
}
