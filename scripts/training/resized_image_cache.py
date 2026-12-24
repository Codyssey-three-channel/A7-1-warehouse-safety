"""Optional lossless cache of the pinned loader's long-side resize, with original geometry."""
# 참고한 원본 (표: docs/code_origins.md)
# - 학습 재현 자료(팀 드라이브의 압축 파일)에서 가져왔다. giyeop 코드 위에서 만든 것이다.
import argparse
import hashlib
from importlib.metadata import version
import json
import math
import os
from pathlib import Path
import shutil
import time

PINNED_ULTRALYTICS = '8.4.253'
_ORIGINAL_LOAD = None


def digest(path):
    value = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            value.update(chunk)
    return value.hexdigest()


def key(path):
    return os.path.normcase(os.path.abspath(path))


def build_cache(dataset, output, imgsz=640):
    import cv2
    import numpy as np
    from ultralytics.utils.patches import imread
    from resource_guard import snapshot, sufficient
    if version('ultralytics') != PINNED_ULTRALYTICS:
        raise RuntimeError('Loader version changed; verify pixel and geometry parity before using this cache')
    cv2.setNumThreads(1)
    dataset = dataset.resolve(strict=True)
    output.mkdir(parents=True, exist_ok=False)
    images = [p for split in ('train', 'val', 'test') for p in sorted((dataset / split / 'images').rglob('*'))
              if p.is_file() and p.suffix.lower() in ('.jpg', '.jpeg', '.png', '.bmp', '.webp')]
    required = len(images) * imgsz * imgsz * 3 + 40 * 1024**3
    if shutil.disk_usage(output).free < required:
        raise OSError('Insufficient disk space for bounded cache plus 40GiB reserve')
    records = [json.loads(line) for line in (dataset / 'manifest_records.jsonl').read_text(encoding='utf-8').splitlines() if line.strip()]
    expected = {(r['split'], r['sample_id']): r['sha256'] for r in records}
    entries = []
    started = time.time()
    for i, source in enumerate(images):
        if i % 32 == 0:
            resources = snapshot(gpu=False)
            while not sufficient(resources, ram=6, commit=8, gpu=0):
                (output / 'progress.json').write_text(json.dumps(dict(state='waiting_for_memory', count=i, total=len(images))), encoding='utf-8')
                time.sleep(10)
                resources = snapshot(gpu=False)
            if shutil.disk_usage(output).free < 40 * 1024**3:
                raise OSError('Disk reserve reached')
        before = source.stat()
        sha = digest(source)
        relative = source.relative_to(dataset)
        if expected.get((relative.parts[0], source.stem)) != sha:
            raise ValueError('Source image differs from validated manifest')
        image = imread(source)
        if image.ndim != 3 or image.shape[2] != 3 or image.dtype != np.uint8:
            raise ValueError('Unsupported image format')
        h, w = image.shape[:2]
        ratio = imgsz / max(h, w)
        resized = cv2.resize(image, (min(math.ceil(w * ratio), imgsz), min(math.ceil(h * ratio), imgsz)), interpolation=cv2.INTER_LINEAR) if ratio != 1 else image
        dest = output / 'pixels' / relative.with_suffix('.npy')
        dest.parent.mkdir(parents=True, exist_ok=True)
        temporary = dest.with_suffix('.tmp')
        with temporary.open('wb') as stream:
            np.save(stream, resized, allow_pickle=False)
        if not np.array_equal(resized, np.load(temporary, allow_pickle=False)):
            raise ValueError('Cache pixel mismatch')
        after = source.stat()
        if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
            raise ValueError('Source changed while caching')
        temporary.replace(dest)
        entries.append(dict(source=relative.as_posix(), cache=dest.relative_to(output).as_posix(),
                            size=before.st_size, mtime_ns=before.st_mtime_ns, sha256=sha,
                            original_hw=[h, w], resized_hw=list(resized.shape[:2])))
        if i % 128 == 0:
            state = dict(state='building', count=i + 1, total=len(images), seconds=time.time()-started)
            (output / 'progress.json').write_text(json.dumps(state), encoding='utf-8')
            print(json.dumps(state), flush=True)
    manifest = dict(complete=True, ultralytics=PINNED_ULTRALYTICS, imgsz=imgsz, dataset=str(dataset),
                    dataset_manifest_sha256=digest(dataset / 'manifest_records.jsonl'), entries=entries,
                    pixel_identity_verified=len(entries), seconds=time.time()-started)
    (output / 'index.json').write_text(json.dumps(manifest), encoding='utf-8')
    (output / 'progress.json').write_text(json.dumps(dict(state='completed', count=len(entries), total=len(images))), encoding='utf-8')
    return manifest


def install_cache(dataset, cache, imgsz=640):
    """Match BaseDataset.load_image outputs and buffering; fall back for all other modes."""
    import numpy as np
    from ultralytics.data.base import BaseDataset
    global _ORIGINAL_LOAD
    index = json.loads((cache / 'index.json').read_text(encoding='utf-8'))
    if (version('ultralytics') != PINNED_ULTRALYTICS or not index['complete']
            or index['imgsz'] != imgsz or key(index['dataset']) != key(dataset)
            or index['dataset_manifest_sha256'] != digest(dataset / 'manifest_records.jsonl')):
        raise ValueError('Cache version, dataset or image size mismatch')
    entries = {key(dataset / entry['source']): entry for entry in index['entries']}
    if _ORIGINAL_LOAD is None:
        _ORIGINAL_LOAD = BaseDataset.load_image
    original = _ORIGINAL_LOAD
    def cached_load(self, i, rect_mode=True, resize_short=False):
        shape = self.imgsz if isinstance(self.imgsz, (tuple, list)) else (self.imgsz, self.imgsz)
        entry = entries.get(key(self.im_files[i]))
        if (entry is None or not rect_mode or resize_short or self.tile or self.channels != 3
                or max(shape) != imgsz or self.cache == 'ram' or self.ims[i] is not None):
            return original(self, i, rect_mode, resize_short)
        stat = Path(self.im_files[i]).stat()
        if stat.st_size != entry['size'] or stat.st_mtime_ns != entry['mtime_ns']:
            return original(self, i, rect_mode, resize_short)
        try:
            image = np.load(cache / entry['cache'], allow_pickle=False)
            if image.dtype != np.uint8 or list(image.shape[:2]) != entry['resized_hw'] or image.shape[2] != 3:
                raise ValueError('Corrupt cached image')
        except (OSError, ValueError, IndexError):
            return original(self, i, rect_mode, resize_short)
        original_hw, resized_hw = tuple(entry['original_hw']), tuple(image.shape[:2])
        if self.augment:
            self.ims[i], self.im_hw0[i], self.im_hw[i] = image, original_hw, resized_hw
            self.buffer.append(i)
            if 1 < len(self.buffer) >= self.max_buffer_length:
                j = self.buffer.pop(0)
                self.ims[j], self.im_hw0[j], self.im_hw[j] = None, None, None
        return image, original_hw, resized_hw
    BaseDataset.load_image = cached_load
    return dict(path=str(cache), imgsz=imgsz, images=len(entries), pixel_identity_verified=index['pixel_identity_verified'])


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--dataset', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    build_cache(args.dataset, args.output)
