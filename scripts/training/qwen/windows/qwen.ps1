<#
Qwen3.5 파인튜닝을 윈도우에서 돌린다. 설명: docs/qwen_windows_guide.md

  .\scripts\training\qwen\windows\qwen.ps1 setup      처음 한 번. 학습용 파이썬 환경을 만든다
  .\scripts\training\qwen\windows\qwen.ps1 check      GPU와 준비 상태를 본다
  이어서 prepare, base, try, train, export, eval 차례로 한다. 9B는 뒤에 --size 9b를 붙인다
#>
$ErrorActionPreference = 'Stop'
$env:PYTHONUTF8 = '1'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$root = (Resolve-Path (Join-Path $PSScriptRoot '../../../..')).Path
$venv = Join-Path $root '.venv/qwen'
$python = if ($env:OS -eq 'Windows_NT') { Join-Path $venv 'Scripts/python.exe' } else { Join-Path $venv 'bin/python' }
$step = if ($args.Count) { [string]$args[0] } else { 'check' }
$rest = @($args | Select-Object -Skip 1)

function Invoke-Checked([string]$File, [string[]]$Arguments) {
    & $File @Arguments
    if ($LASTEXITCODE -ne 0) { throw "실패: $File (코드 $LASTEXITCODE)" }
}

Push-Location $root
try {
    if ($step -eq 'setup') {
        if (!(Test-Path $python)) {
            # 3.11~3.13 가운데 있는 것을 쓴다
            $base = $null
            foreach ($try in @(@('py', '-3.12'), @('py', '-3.11'), @('py', '-3.13'), @('python'), @('python3'))) {
                if (!(Get-Command $try[0] -ErrorAction SilentlyContinue)) { continue }
                $flags = @($try | Select-Object -Skip 1)
                try { & $try[0] @flags -c 'import sys; sys.exit(sys.version_info[:2] not in ((3,11),(3,12),(3,13)))' 2>$null } catch { continue }
                if ($LASTEXITCODE -eq 0) { $base = $try; break }
            }
            if (!$base) { throw '파이썬 3.11~3.13이 없습니다. https://www.python.org/downloads/ 에서 3.12를 설치하고 새 창에서 다시 합니다.' }
            Invoke-Checked $base[0] (@($base | Select-Object -Skip 1) + @('-m', 'venv', $venv))
        }
        $index = if ($env:QWEN_TORCH_INDEX) { $env:QWEN_TORCH_INDEX } else { 'https://download.pytorch.org/whl/cu126' }
        Invoke-Checked $python @('-m', 'pip', 'install', '--upgrade', 'pip')
        Invoke-Checked $python @('-m', 'pip', 'install', 'torch==2.14.1', '--index-url', $index)
        Invoke-Checked $python @('-m', 'pip', 'install', '-r', 'backend/requirements.txt', '-r', 'scripts/training/qwen/requirements.txt')
        $step = 'check'
    }
    if (!(Test-Path $python)) { throw '학습 환경이 없습니다. qwen.ps1 setup 을 먼저 합니다.' }
    Invoke-Checked $python (@('scripts/training/qwen/run_qwen.py', $step) + $rest)
} catch {
    Write-Host $_.Exception.Message -ForegroundColor Red
    exit 1
} finally {
    Pop-Location
}
