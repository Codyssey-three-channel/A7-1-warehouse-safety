"""Derive a train-filtered dataset without changing originals or val/test."""
# 참고한 원본 (표: docs/code_origins.md)
# - 학습 재현 자료(팀 드라이브의 압축 파일)에서 가져왔다. giyeop 코드 위에서 만든 것이다.
import json
import os
from pathlib import Path
import shutil

from remap_and_merge import write_dataset_yaml


def derive_filtered_dataset(source: Path, target: Path, report: dict, names: list[str]) -> Path:
    source = source.resolve(strict=True)
    if Path(report['dataset_dir']).resolve() != source:
        raise ValueError('Report belongs to a different dataset')
    excluded = set()
    for violation in report['violations']:
        if violation['check'] != 'chk_no_near_duplicate_across_splits':
            raise ValueError('Cannot automatically filter other validation failures')
        pair = violation['detail'].split(': ', 1)[1].split(' <-> ')
        if len(pair) != 2 or sum(p.startswith('train/images/') for p in pair) != 1:
            raise ValueError('Only train-versus-validation/test pairs can be filtered')
        candidate = next(p for p in pair if p.startswith('train/images/'))
        resolved = (source / candidate).resolve(strict=True)
        if not resolved.is_relative_to(source / 'train' / 'images'):
            raise ValueError('Unsafe image path')
        excluded.add(candidate)
    if not excluded:
        raise ValueError('No training candidates to exclude')
    records = [json.loads(line) for line in (source / 'manifest_records.jsonl').read_text(encoding='utf-8').splitlines() if line.strip()]
    target.mkdir(parents=True, exist_ok=False)
    removed_ids = {Path(p).stem for p in excluded}
    for split in ('train', 'val', 'test'):
        for kind in ('images', 'labels'):
            folder = source / split / kind
            if not folder.exists():
                continue
            for path in sorted(folder.rglob('*')):
                if not path.is_file():
                    continue
                if split == 'train' and path.stem in removed_ids:
                    continue
                dest = target / path.relative_to(source)
                dest.parent.mkdir(parents=True, exist_ok=True)
                if kind == 'images':
                    try:
                        os.link(path, dest)
                        continue
                    except OSError:
                        pass
                shutil.copy2(path, dest)
    kept = [r for r in records if not (r['split'] == 'train' and r['sample_id'] in removed_ids)]
    (target / 'manifest_records.jsonl').write_text(''.join(json.dumps(r) + '\n' for r in kept), encoding='utf-8')
    (target / 'filter_audit.json').write_text(json.dumps(dict(
        source=str(source), policy='exclude all flagged train candidates; preserve val/test',
        original_record_count=len(records), retained_record_count=len(kept),
        excluded_train_images=sorted(excluded), excluded_train_count=len(excluded),
        note='dHash similarity candidates, not verified exact duplicates; original files preserved'), indent=2), encoding='utf-8')
    return write_dataset_yaml(target, names)
