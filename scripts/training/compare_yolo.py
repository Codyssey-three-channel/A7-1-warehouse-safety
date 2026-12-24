"""Validated public-data training comparison; never promotes a model."""
# 참고한 원본 (표: docs/code_origins.md)
# - 학습 재현 자료(팀 드라이브의 압축 파일)에서 가져왔다. giyeop 코드 위에서 만든 것이다.
from __future__ import annotations

import argparse
import json
import os
import gc
import time
import platform
import subprocess
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'scripts' / 'dataset'))
sys.path.insert(0, str(ROOT / 'scripts' / 'training'))
from validate_splits import run_validation
from train_yolo import build_train_plan, sha256_file


def build_resume_kwargs(data, saved_dir, workers=0, batch=2):
    """Keep checkpoint optimizer state while explicitly relocating data and output."""
    return dict(resume=True, data=str(data), save_dir=str(saved_dir), workers=workers,
                batch=batch, cache=False, device=0)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--data', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--models', nargs='+', choices=['yolov8n.pt', 'yolo26s.pt'], default=['yolov8n.pt', 'yolo26s.pt'])
    parser.add_argument('--epochs', type=int, default=100)
    parser.add_argument('--preliminary', action='store_true')
    parser.add_argument('--filter-near-duplicates', action='store_true')
    parser.add_argument('--workers', type=int, default=0, help='Windows recovery default: load images in the main process')
    parser.add_argument('--batch', type=int, default=2)
    parser.add_argument('--resized-cache', type=Path, default=None)
    parser.add_argument('--continue-run', action='store_true', help='Resume checkpoints and retain already evaluated models in an existing output')
    args = parser.parse_args()
    data = args.data.resolve(strict=True)
    out = args.output.resolve()
    if args.continue_run and not out.is_dir():
        raise RuntimeError('Continue requires an existing output directory')
    out.mkdir(parents=True, exist_ok=args.continue_run)
    def progress(state, **values):
        pending = out / 'progress.tmp'
        pending.write_text(json.dumps(dict(state=state, **values), indent=2), encoding='utf-8')
        pending.replace(out / 'progress.json')
    progress('validating')
    report = run_validation(data.parent, num_classes=6, workers=4)
    if not report['passed'] and args.filter_near_duplicates:
        from filter_train_near_duplicates import derive_filtered_dataset
        (out / 'validation_before_filter.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
        initial = yaml.safe_load(data.read_text(encoding='utf-8'))['names']
        names = [initial[k] for k in sorted(initial)] if isinstance(initial, dict) else initial
        data = derive_filtered_dataset(data.parent, out / 'filtered_dataset', report, names)
        report = run_validation(data.parent, num_classes=6, workers=4)
    (out / 'validation.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    if not report['passed'] or not all(report['split_counts'].get(s, 0) for s in ('train', 'val')):
        progress('blocked_validation')
        raise RuntimeError('Dataset validation failed or empty train/val')
    os.environ['OMP_NUM_THREADS'] = '2'
    os.environ['MKL_NUM_THREADS'] = '2'
    import torch
    import cv2
    torch.set_num_threads(2)
    cv2.setNumThreads(1)
    import ultralytics
    from ultralytics import YOLO
    if not torch.cuda.is_available():
        raise RuntimeError('CUDA unavailable')
    input_cache = None
    if args.resized_cache:
        from resized_image_cache import install_cache
        input_cache = install_cache(data.parent, args.resized_cache.resolve(), 640)
    cfg = yaml.safe_load(data.read_text(encoding='utf-8'))
    names = cfg['names']
    names = [names[k] for k in sorted(names)] if isinstance(names, dict) else names
    counts = {}
    for split in ('train', 'val'):
        values = [0] * len(names)
        for label in (data.parent / split / 'labels').rglob('*.txt'):
            for row in label.read_text(encoding='utf-8').splitlines():
                if row.strip():
                    values[int(row.split()[0])] += 1
        counts[split] = dict(zip(names, values))
    manifest = data.parent / 'manifest_records.jsonl'
    metadata = dict(python=platform.python_version(), torch=torch.__version__,
                    ultralytics=ultralytics.__version__, gpu=torch.cuda.get_device_name(0),
                    data=str(data), dataset_manifest_sha256=sha256_file(manifest),
                    counts=counts, evaluation_split='val', q40_evaluated=False,
                    auto_deploy_allowed=False, preliminary=args.preliminary,
                    workers=args.workers, opencv_threads=1, torch_threads=2, epochs=args.epochs, batch=args.batch,
                    lossless_input_cache=input_cache)
    existing_metadata = out / 'environment.json'
    if args.continue_run and existing_metadata.exists():
        old = json.loads(existing_metadata.read_text(encoding='utf-8'))
        if old['dataset_manifest_sha256'] != metadata['dataset_manifest_sha256']:
            raise RuntimeError('Dataset changed; use a fresh comparison output')
    (out / 'environment.json').write_text(json.dumps(metadata, indent=2), encoding='utf-8')
    with (out / 'requirements.txt').open('w', encoding='utf-8') as requirements:
        subprocess.run([sys.executable, '-m', 'pip', 'freeze'], stdout=requirements, check=True)
    results_file = out / 'comparison.json'
    results = json.loads(results_file.read_text(encoding='utf-8')) if args.continue_run and results_file.exists() else []
    if any(row['plan']['workers'] != args.workers or row['plan']['epochs'] != args.epochs or row['plan']['batch'] != args.batch for row in results):
        raise RuntimeError('Completed model settings differ; use a fresh comparison output')
    for checkpoint in args.models:
        if any(row['model'] == checkpoint for row in results):
            continue
        plan = build_train_plan(ROOT / 'configs/train/baseline_6class.yaml', data, out)
        plan.pop('model')
        plan.update(batch=args.batch, workers=args.workers, device=0, name=Path(checkpoint).stem, exist_ok=args.continue_run,
                    deterministic=True, amp=True, epochs=args.epochs, cache=False)
        saved_dir = out / Path(checkpoint).stem
        last = saved_dir / 'weights' / 'last.pt'
        best = saved_dir / 'weights' / 'best.pt'
        model = YOLO(last if args.continue_run and last.exists() else checkpoint)
        def epoch_progress(trainer):
            import psutil
            progress('training', model=checkpoint, epoch=int(trainer.epoch) + 1,
                     epochs=int(trainer.epochs), workers=args.workers,
                     available_ram_gb=round(psutil.virtual_memory().available / 1024**3, 2))
        model.add_callback('on_fit_epoch_end', epoch_progress)
        def guard_memory(context):
            from resource_guard import snapshot, sufficient
            current = snapshot(gpu=False)
            if not sufficient(current, ram=4, commit=6, gpu=0):
                gc.collect()
                torch.cuda.empty_cache()
                while not sufficient(current, ram=4, commit=6, gpu=0):
                    progress('paused_memory_pressure', model=checkpoint, resources=current)
                    time.sleep(10)
                    current = snapshot(gpu=False)
            batch_index = getattr(context, '_resource_batch_index', -1) + 1
            context._resource_batch_index = batch_index
            if batch_index % 100 == 0:
                import psutil
                progress('training_or_validation', model=checkpoint, batch_index=batch_index,
                         process_rss_gb=psutil.Process().memory_info().rss / 1024**3, resources=current)
        model.add_callback('on_train_batch_start', guard_memory)
        model.add_callback('on_train_start', guard_memory)
        model.add_callback('on_val_start', guard_memory)
        model.add_callback('on_val_batch_start', guard_memory)
        initial_weights = Path(checkpoint)
        if args.continue_run and last.exists() and model.ckpt.get('epoch', -1) < 0 and best.exists():
            progress('evaluating_completed_checkpoint', model=checkpoint)
        else:
            progress('training', model=checkpoint, resumed=bool(args.continue_run and last.exists()), workers=args.workers)
            try:
                if args.continue_run and last.exists():
                    model.train(**build_resume_kwargs(data, saved_dir, args.workers, args.batch))
                else:
                    model.train(**plan)
            except Exception as exc:
                progress('failed', model=checkpoint, error=str(exc)[-800:])
                raise
            best = Path(model.trainer.save_dir) / 'weights' / 'best.pt'
        progress('evaluating', model=checkpoint, weights=str(best))
        evaluated = YOLO(best)
        evaluated.add_callback('on_val_batch_start', guard_memory)
        evaluated.add_callback('on_val_start', guard_memory)
        metrics = evaluated.val(data=str(data), split='val', imgsz=640, batch=args.batch, device=0,
                                workers=args.workers, project=str(out), name=Path(checkpoint).stem + '_val')
        per_class = {}
        for i, class_id in enumerate(metrics.box.ap_class_index):
            class_id = int(class_id)
            name = names[class_id]
            per_class[name] = dict(precision=float(metrics.box.p[i]), recall=float(metrics.box.r[i]),
                                   map50=float(metrics.box.ap50[i]), map50_95=float(metrics.box.ap[i]))
        row = dict(model=checkpoint, best=str(best), weights_sha256=sha256_file(best),
                   map50=float(metrics.box.map50), map50_95=float(metrics.box.map),
                   per_class={name: per_class.get(name) for name in names}, speed=metrics.speed,
                   plan=plan, evaluation_split='val', q40_evaluated=False)
        row['lossless_input_cache'] = input_cache
        if initial_weights.exists():
            row['initial_weights_sha256'] = sha256_file(initial_weights)
        results.append(row)
        (out / 'comparison.json').write_text(json.dumps(results, indent=2), encoding='utf-8')
        del model, evaluated
        gc.collect()
        torch.cuda.empty_cache()
    lines = ['# 예비 학습 결과' if args.preliminary else '# 모델 개발 비교 결과', '',
             '공개 val 기준 단일 seed 비교. 독립 Q40 현장 평가와 배포 승인은 미실행.', '',
             '| 모델 | mAP50 | mAP50-95 | 추론 ms/image |',
             '|---|---:|---:|---:|']
    for row in results:
        lines.append(f"| {row['model']} | {row['map50']:.4f} | {row['map50_95']:.4f} | {row['speed'].get('inference', 0):.2f} |")
    lines += ['', '| 클래스 | ' + ' | '.join(r['model'] + ' Recall' for r in results) + ' |', '|---|' + '---:|' * len(results)]
    for name in names:
        recalls = [f"{r['per_class'][name]['recall']:.4f}" if r['per_class'][name] else '평가 불가 (양성 없음)' for r in results]
        lines.append(f'| {name} | ' + ' | '.join(recalls) + ' |')
    lines += ['', '두 모델은 크기와 연산량이 다르며 검증셋을 early stopping에도 사용했다.',
              '목재 상자·말통 등 양성이 없는 클래스의 성능은 결론 내릴 수 없다.',
              '상세 설정·가중치 해시·데이터 출처는 environment.json과 comparison.json 참조.']
    (out / 'comparison.md').write_text('\n'.join(lines) + '\n', encoding='utf-8')
    print(json.dumps(results, indent=2), flush=True)
    progress('completed', models=[row['model'] for row in results])


if __name__ == '__main__':
    main()
