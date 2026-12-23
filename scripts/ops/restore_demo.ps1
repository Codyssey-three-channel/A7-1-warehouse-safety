param([switch]$CheckOnly, [switch]$InstallGpu)
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '../..')).Path
Set-Location $root
$env:PYTHONUTF8 = '1'
function Invoke-Checked([string]$File, [string[]]$Arguments) {
    & $File @Arguments
    if ($LASTEXITCODE -ne 0) { throw "Failed: $File ($LASTEXITCODE)" }
}
$python = Join-Path $root '.venv/Scripts/python.exe'
if (!(Test-Path $python)) {
    if ($CheckOnly) { throw 'Missing .venv' }
    Invoke-Checked python @('-c', 'import sys; assert sys.version_info[:2] in ((3,11),(3,12))')
    Invoke-Checked python @('-m','venv','.venv')
}
Invoke-Checked node @('-e','const [major,minor,patch]=process.versions.node.split(String.fromCharCode(46)).map(Number); if (!((major===22 && (minor>22 || (minor===22 && patch>=2))) || (major===24 && minor>=15) || major>=26)) process.exit(1)')
if (!$CheckOnly) {
    Invoke-Checked $python @('-m','pip','install','-r','backend/requirements.txt')
    Invoke-Checked npm.cmd @('--prefix','frontend','ci','--no-fund','--no-audit')
}
Invoke-Checked $python @('-m','pip','check')
Invoke-Checked $python @('-c','import fastapi, sqlalchemy, uvicorn; from zoneinfo import ZoneInfo; ZoneInfo("Asia/Seoul")')
if (!(Test-Path 'frontend/node_modules/vite/bin/vite.js')) { throw 'Missing frontend dependencies' }
if ($CheckOnly) { Write-Output 'Demo dependencies OK'; return }
if ($InstallGpu) {
    $gpu = Join-Path $root '.venv/gpu/Scripts/python.exe'
    if (!(Test-Path $gpu)) { Invoke-Checked $python @('-m','venv','.venv/gpu') }
    Invoke-Checked $gpu @('-m','pip','install','torch==2.8.0','torchvision==0.23.0','--index-url','https://download.pytorch.org/whl/cu126')
    Invoke-Checked $gpu @('-m','pip','install','ultralytics==8.4.251','onnx==1.24.0','onnxruntime==1.32.0')
    Invoke-Checked $gpu @('-m','pip','check')
    Invoke-Checked $gpu @('-c','import torch; print(torch.cuda.get_device_name(0),torch.ones(1,device="cuda"))')
}
$env:APP_MODE = 'demo'
$env:ENABLE_DEMO_SEED = 'true'
$env:ENABLE_DEMO_ENDPOINTS = 'true'
$env:DATABASE_URL = 'sqlite:///./data/local_preview.db'
$env:LOCAL_STORAGE_DIR = 'data/storage/local_preview'
New-Item -ItemType Directory -Force -Path $env:LOCAL_STORAGE_DIR | Out-Null
$api = Start-Process $python -ArgumentList '-m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000' -WindowStyle Hidden -PassThru
try {
    for ($attempt = 0; $attempt -lt 30; $attempt++) {
        Start-Sleep 1
        if ($api.HasExited) { throw 'API failed to start. Check port 8000.' }
        try {
            Invoke-RestMethod 'http://127.0.0.1:8000/readyz' -TimeoutSec 2 | Out-Null
            break
        } catch { if ($attempt -eq 29) { throw } }
    }
    Invoke-Checked npm.cmd @('--prefix','frontend','run','dev','--','--host','127.0.0.1','--port','5173','--strictPort')
} finally {
    if (!$api.HasExited) { $api.Kill($true) }
}
