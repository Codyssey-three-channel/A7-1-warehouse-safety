"""Run/restart a comparison from existing converted data, without downloading."""
# 참고한 원본 (표: docs/code_origins.md)
# - 학습 재현 자료(팀 드라이브의 압축 파일)에서 가져왔다. giyeop 코드 위에서 만든 것이다.
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time

from filelock import FileLock

ROOT = Path(__file__).resolve().parents[2]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--data', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--continue-run', action='store_true')
    parser.add_argument('--resized-cache', type=Path, default=None)
    parser.add_argument('--min-gpu-free-gb', type=float, default=3.5)
    args = parser.parse_args()
    data = args.data.resolve(strict=True)
    output = args.output.resolve()
    runs = output.parent
    status_path = runs / 'pipeline_status.json'
    def status(state, **extra):
        temporary = status_path.with_suffix('.tmp')
        temporary.write_text(json.dumps(dict(state=state, updated_at=time.time(),
                             data=str(data), output=str(output), **extra), indent=2), encoding='utf-8')
        temporary.replace(status_path)
    os.chdir(ROOT)
    os.environ.update(PYTHONUTF8='1', OMP_NUM_THREADS='2', MKL_NUM_THREADS='2',
                      YOLO_CONFIG_DIR=str(runs / 'ultralytics_settings'), YOLO_AUTOINSTALL='false')
    with FileLock(str(runs / 'training.lock'), timeout=0):
        sys.path.insert(0, str(ROOT / 'scripts/training'))
        from resource_guard import snapshot, sufficient
        resources = snapshot()
        while not sufficient(resources, gpu=args.min_gpu_free_gb):
            status('waiting_for_resources', resources=resources,
                   required={'available_ram_gb': 12, 'available_commit_gb': 12, 'free_gpu_gb': args.min_gpu_free_gb})
            time.sleep(15)
            resources = snapshot()
        status('validating_and_training')
        command = [sys.executable, '-u', '-X', 'utf8', str(ROOT / 'scripts/training/compare_yolo.py'),
                   '--data', str(data), '--output', str(output), '--workers', '0', '--batch', '2', '--filter-near-duplicates']
        if args.continue_run:
            command.append('--continue-run')
        if args.resized_cache:
            command += ['--resized-cache', str(args.resized_cache.resolve())]
        with output.with_suffix('.stdout.log').open('a', encoding='utf-8') as stdout, output.with_suffix('.stderr.log').open('a', encoding='utf-8') as stderr:
            result = subprocess.run(command, stdout=stdout, stderr=stderr)
        status('completed' if result.returncode == 0 else 'failed', returncode=result.returncode)
        return result.returncode


if __name__ == '__main__':
    raise SystemExit(main())
