<#
.SYNOPSIS
  Idempotent setup of the ComfyUI and llama.cpp backends under <repo>\engines.

.DESCRIPTION
  Safe to re-run: existing clones, venvs and installs are reused and only missing or
  outdated pieces are (re)done. By default an existing ComfyUI checkout is NOT moved;
  pass -Update to move it to the latest release and pull custom nodes. llama.cpp is
  installed from the prebuilt Windows release zips and is controlled by -LlamaTag.

.PARAMETER Update        Move ComfyUI to the latest release tag and pull custom nodes.
.PARAMETER LlamaTag      llama.cpp release tag (default b12359), or 'latest'.
.PARAMETER LlamaCuda     CUDA flavour of the llama.cpp release (default 13.5).
.PARAMETER Verify        Start ComfyUI briefly and check that every class_type used by
                         backend\comfy_workflows\*_api.json is registered.
.PARAMETER SkipComfy / SkipLlama   Set up only one backend.
.PARAMETER WebOnly       Install only the web/API dependencies and demo gallery; skip rendering services.
.PARAMETER TorchIndex    PyTorch wheel index suffix (default cu130).
#>
[CmdletBinding()]
param(
    [switch]$WebOnly,
    [switch]$Update,
    [switch]$Verify,
    [switch]$SkipComfy,
    [switch]$SkipLlama,
    [string]$LlamaTag = 'b12359',
    [string]$LlamaCuda = '13.5',
    [string]$TorchIndex = 'cu130'
)

$ErrorActionPreference = 'Stop'
if ($WebOnly) { $SkipComfy = $true; $SkipLlama = $true }
$env:UV_LINK_MODE = 'copy'   # repo and uv cache may be on different drives

$Root = Split-Path $PSScriptRoot -Parent
$Engines = Join-Path $Root 'engines'
$ComfyDir = Join-Path $Engines 'ComfyUI'
$LlamaDir = Join-Path $Engines 'llama.cpp'
$ModelsDir = Join-Path $Root 'backend\models'
$WorkflowDir = Join-Path $Root 'backend\comfy_workflows'
$PythonVersion = '3.12'
$ComfyPython = Join-Path $ComfyDir '.venv\Scripts\python.exe'

$CustomNodes = [ordered]@{
    'ComfyUI-KJNodes'          = 'https://github.com/kijai/ComfyUI-KJNodes'
    'ComfyUI-MiniMaxH3Mod'     = 'https://github.com/Luisacaotica/ComfyUI-MiniMaxH3Mod'   # required by the PlagueKind refmod loader
    'ComfyUI-H3RefModPicker'   = 'https://github.com/FranckyB/ComfyUI-H3RefModPicker'
    'ComfyUI-PlagueKind-Nodes' = 'https://github.com/PlagueKind/ComfyUI-PlagueKind-Nodes'
    'minimax-h3-hybrid-cond'   = 'https://github.com/kitsune123150/minimax-h3-hybrid-cond'
    'ComfyUI-Fizgig-H3-Still'  = 'https://github.com/shootthesound/ComfyUI-Fizgig-H3-Still'   # single-frame H3 images ("H3 Still" character model)
}

function Step($msg) { Write-Host "`n==> $msg" -ForegroundColor Cyan }
function Info($msg) { Write-Host "    $msg" }
function Warn($msg) { Write-Host "    WARNING: $msg" -ForegroundColor Yellow }

function Exec {
    # Run a native command and fail on a non-zero exit code.
    param([string]$Exe, [string[]]$Arguments, [string]$WorkDir)
    if ($WorkDir) { Push-Location $WorkDir }
    try {
        & $Exe @Arguments
        if ($LASTEXITCODE -ne 0) { throw "'$Exe $($Arguments -join ' ')' failed with exit code $LASTEXITCODE" }
    } finally { if ($WorkDir) { Pop-Location } }
}

function Git-Out {
    param([string]$Dir, [string[]]$Arguments)
    $out = & git -C $Dir @Arguments
    if ($LASTEXITCODE -ne 0) { throw "git $($Arguments -join ' ') failed in $Dir" }
    return $out
}

function Get-LatestTag($repo) {
    try {
        return (Invoke-RestMethod "https://api.github.com/repos/$repo/releases/latest" -Headers @{ 'User-Agent' = 'imagine-studio-setup' }).tag_name
    } catch {
        Warn "could not resolve latest release of $repo ($($_.Exception.Message)); using the default branch"
        return $null
    }
}

function Ensure-GeneratedFilesExcluded {
    param([string]$Dir)
    $exclude = Join-Path $Dir '.git\info\exclude'
    $patterns = @(
        '__pycache__/'
        '*.py[cod]'
        '.pytest_cache/'
        '.mypy_cache/'
        '.ruff_cache/'
        '.tox/'
        '.nox/'
        '.coverage'
        'htmlcov/'
        '.cache/'
        'node_modules/'
        '.venv/'
        'venv/'
    )
    $existing = if (Test-Path $exclude) { @(Get-Content $exclude) } else { @() }
    $missing = @($patterns | Where-Object { $_ -notin $existing })
    if ($missing.Count) {
        $null = New-Item -ItemType Directory -Path (Split-Path $exclude -Parent) -Force
        Add-Content -Path $exclude -Value $missing
    }
}

function Ensure-Repo {
    # Clone if missing. With -Release, check out the latest release tag on first clone or
    # when -Update is set. Otherwise track the default branch, fast-forwarding on -Update.
    param([string]$Url, [string]$Dir, [string]$Repo, [switch]$Release)
    $fresh = -not (Test-Path (Join-Path $Dir '.git'))
    if ($fresh) {
        Info "cloning $Url"
        Exec git @('clone', $Url, $Dir)
    } elseif ($Update) {
        Exec git @('fetch', '--tags', '--force', '--prune') -WorkDir $Dir
    }
    Ensure-GeneratedFilesExcluded $Dir
    if (-not ($fresh -or $Update)) { return }

    if ($Release) {
        $tag = Get-LatestTag $Repo
        if ($tag) {
            if (Git-Out $Dir @('status', '--porcelain')) { Warn "$Dir has local changes; leaving it at the current checkout"; return }
            Exec git @('checkout', '--quiet', $tag) -WorkDir $Dir
            Info "$(Split-Path $Dir -Leaf) at $tag"
        }
    } elseif (-not $fresh) {
        if (Git-Out $Dir @('status', '--porcelain')) { Warn "$Dir has local changes; skipping pull"; return }
        & git -C $Dir pull --ff-only --quiet
        if ($LASTEXITCODE -ne 0) { Warn "could not fast-forward $Dir" }
    }
}

# ---------------------------------------------------------------- prerequisites
Step 'Checking prerequisites'
if (-not $SkipComfy -or -not $SkipLlama) {
    $gpu = $null
    if (Get-Command nvidia-smi -ErrorAction SilentlyContinue) {
        $prev = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
        try {
            $detected = & nvidia-smi --query-gpu=name --format=csv,noheader 2>$null
            if ($LASTEXITCODE -eq 0) { $gpu = ($detected -join ', ').Trim() }
        } finally { $ErrorActionPreference = $prev }
    }
    if (-not $gpu) {
        throw 'Local rendering setup needs an NVIDIA GPU with a working driver (nvidia-smi could not detect one). For a web-only computer using a separate rendering server, re-run with -WebOnly. No CUDA packages were installed.'
    }
    Info "NVIDIA GPU: $gpu"
}
$tools = if ($WebOnly) { @('uv', 'node', 'npm') } else { @('git', 'uv') }
foreach ($tool in $tools) {
    if (-not (Get-Command $tool -ErrorAction SilentlyContinue)) { throw "'$tool' not found on PATH" }
}
New-Item -ItemType Directory -Force $Engines | Out-Null
Info 'ok'

# ---------------------------------------------------------------- demo gallery
Step 'Demo gallery'
Exec uv @('run', '--no-project', '--offline', 'python', (Join-Path $Root 'scripts\install_demo.py'))

if ($WebOnly) {
    Step 'Backend and frontend dependencies'
    Exec uv @('sync') -WorkDir (Join-Path $Root 'backend')
    Exec npm @('install', '--no-save') -WorkDir (Join-Path $Root 'frontend')
}

# ---------------------------------------------------------------- ComfyUI
if (-not $SkipComfy) {
    Step 'ComfyUI'
    Ensure-Repo -Url 'https://github.com/comfyanonymous/ComfyUI' -Dir $ComfyDir -Repo 'comfyanonymous/ComfyUI' -Release

    if (-not (Test-Path $ComfyPython)) {
        Info "creating venv (Python $PythonVersion)"
        Exec uv @('venv', (Join-Path $ComfyDir '.venv'), '--python', $PythonVersion)
    }

    $prev = $ErrorActionPreference; $ErrorActionPreference = 'Continue'   # a failed import writes to stderr
    & $ComfyPython -c "import torch, sys; sys.exit(0 if torch.cuda.is_available() else 1)" 2>$null
    $hasTorch = ($LASTEXITCODE -eq 0)
    $ErrorActionPreference = $prev
    if (-not $hasTorch) {
        Info "installing PyTorch ($TorchIndex)"
        Exec uv @('pip', 'install', '--python', $ComfyPython, 'torch', 'torchvision', 'torchaudio', '--index-url', "https://download.pytorch.org/whl/$TorchIndex")
    } else { Info 'PyTorch with CUDA already installed' }

    Info 'installing ComfyUI requirements'
    Exec uv @('pip', 'install', '--python', $ComfyPython, '-r', (Join-Path $ComfyDir 'requirements.txt'))

    Step 'Custom nodes'
    $nodesDir = Join-Path $ComfyDir 'custom_nodes'
    foreach ($name in $CustomNodes.Keys) {
        Info $name
        $dir = Join-Path $nodesDir $name
        Ensure-Repo -Url $CustomNodes[$name] -Dir $dir
        $req = Join-Path $dir 'requirements.txt'
        if (Test-Path $req) { Exec uv @('pip', 'install', '--python', $ComfyPython, '-r', $req) }
    }
    Step 'Model paths'
    $base = ($ModelsDir -replace '\\', '/')
    $nodesSrc = (Join-Path $Root 'comfy_nodes') -replace '\\', '/'   # this repo's own nodes
    $yaml = @"
# Generated by scripts/setup-backends.ps1 - do not edit.
imagine_studio:
    base_path: $base
    diffusion_models: diffusion_models/
    unet: diffusion_models/
    loras: loras/
    text_encoders: text_encoders/
    clip: text_encoders/
    vae: vae/
    vae_approx: vae_approx/
    frame_interpolation: frame_interpolation/
    refmods: refmods/
imagine_studio_nodes:
    custom_nodes: $nodesSrc
"@
    # ComfyUI loads this file from its root automatically, so no launch flag is needed.
    $yamlPath = Join-Path $ComfyDir 'extra_model_paths.yaml'
    $current = if (Test-Path $yamlPath) { (Get-Content $yamlPath -Raw).Trim() } else { '' }
    if ($current -ne $yaml.Trim()) {
        Set-Content -Path $yamlPath -Value $yaml -Encoding utf8
        Info "wrote $yamlPath"
    } else { Info 'extra_model_paths.yaml up to date' }
}

# ---------------------------------------------------------------- llama.cpp
if (-not $SkipLlama) {
    Step 'llama.cpp'
    $tag = $LlamaTag
    if ($tag -eq 'latest') { $tag = Get-LatestTag 'ggml-org/llama.cpp'; if (-not $tag) { throw 'could not resolve the latest llama.cpp release' } }

    $server = Join-Path $LlamaDir 'llama-server.exe'
    $stamp = Join-Path $LlamaDir '.installed'
    $want = "$tag cuda-$LlamaCuda"
    $have = if (Test-Path $stamp) { (Get-Content $stamp -Raw).Trim() } else { '' }

    if ((Test-Path $server) -and $have -eq $want) {
        Info "llama-server $want already installed"
    } else {
        Info "installing llama.cpp $want"
        $dl = Join-Path $env:TEMP "imagine-llama-$tag"
        New-Item -ItemType Directory -Force $dl | Out-Null
        $base = "https://github.com/ggml-org/llama.cpp/releases/download/$tag"
        $zips = @("llama-$tag-bin-win-cuda-$LlamaCuda-x64.zip", "cudart-llama-bin-win-cuda-$LlamaCuda-x64.zip")
        $stage = Join-Path $dl 'extract'
        if (Test-Path $stage) { Remove-Item $stage -Recurse -Force }
        foreach ($z in $zips) {
            $zp = Join-Path $dl $z
            if (-not (Test-Path $zp)) {
                Info "downloading $z"
                Invoke-WebRequest "$base/$z" -OutFile "$zp.part" -UseBasicParsing
                Move-Item "$zp.part" $zp
            }
            Expand-Archive -Path $zp -DestinationPath $stage -Force
        }
        # Swap into place only after everything downloaded and extracted.
        if (Test-Path $LlamaDir) { Remove-Item $LlamaDir -Recurse -Force }
        $inner = Get-ChildItem $stage -Filter 'llama-server.exe' -Recurse | Select-Object -First 1
        if (-not $inner) { throw 'llama-server.exe not found in the release archive' }
        Move-Item $inner.Directory.FullName $LlamaDir
        Set-Content -Path $stamp -Value $want -Encoding ascii
        Remove-Item $dl -Recurse -Force
    }
}

# ---------------------------------------------------------------- verification
if ($Verify -and -not $SkipComfy) {
    Step 'Verifying workflow nodes against ComfyUI'
    $port = 8199
    $proc = Start-Process -FilePath $ComfyPython -WorkingDirectory $ComfyDir -PassThru -WindowStyle Hidden -ArgumentList @(
        'main.py', '--port', $port, '--listen', '127.0.0.1', '--disable-auto-launch')
    try {
        $info = $null
        for ($i = 0; $i -lt 90 -and -not $info; $i++) {
            Start-Sleep -Seconds 2
            if ($proc.HasExited) { throw 'ComfyUI exited during startup; run it manually to see the error' }
            try { $info = Invoke-RestMethod "http://127.0.0.1:$port/object_info" -TimeoutSec 5 } catch { }
        }
        if (-not $info) { throw 'ComfyUI did not become ready within 3 minutes' }
        $available = @($info.PSObject.Properties.Name)
        $missing = @()
        foreach ($f in @('moss_image_api.json', 'h3_refmod_api.json') | ForEach-Object { Get-Item (Join-Path $WorkflowDir $_) }) {
            $wf = Get-Content $f.FullName -Raw | ConvertFrom-Json
            $missing += $wf.PSObject.Properties.Value.class_type | Sort-Object -Unique |
                Where-Object { $_ -notin $available } | ForEach-Object { "$($f.Name): $_" }
        }
        if ($missing) { Write-Host ($missing -join "`n"); throw 'workflow nodes are missing (see above)' }
        Info "all workflow nodes are registered ($($available.Count) node types)"
    } finally {
        if (-not $proc.HasExited) { Stop-Process -Id $proc.Id -Force }
    }
}

Step 'Done'
