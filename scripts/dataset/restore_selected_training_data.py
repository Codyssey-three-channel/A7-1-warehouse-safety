"""Restore the frozen filtered selection from existing converted images and packaged labels."""
# 참고한 원본 (표: docs/code_origins.md)
# - 학습 재현 자료(팀 드라이브의 압축 파일)에서 가져왔다. giyeop 코드 위에서 만든 것이다.
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil


def digest(path):
    h=hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda:stream.read(1024*1024),b''):
            h.update(block)
    return h.hexdigest()


def restore(source,selection,output):
    source=source.resolve(strict=True)
    selection=selection.resolve(strict=True)
    output=output.resolve()
    if output.is_relative_to(source) or source.is_relative_to(output):
        raise ValueError('Use a new output directory outside the original source tree')
    integrity=json.loads((selection/'integrity.json').read_text())
    manifest=selection/'manifest_records.jsonl'
    if digest(manifest)!=integrity['manifest_sha256']:
        raise ValueError('Selection manifest hash mismatch')
    records=[json.loads(line) for line in manifest.read_text().splitlines() if line.strip()]
    hashes={(r['split'],r['sample_id']):r for r in integrity['records']}
    if len(records)!=len(hashes):
        raise ValueError('Manifest and integrity records differ')
    output.mkdir(parents=True,exist_ok=False)
    status=output/'RESTORE_STATUS.json'
    count=0
    try:
        for split in ('train','val','test'):
            for kind in ('images','labels'):
                (output/split/kind).mkdir(parents=True,exist_ok=False)
        for row in records:
            sid,split=row['sample_id'],row['split']
            if split not in ('train','val','test') or Path(sid).name!=sid or sid in ('','.', '..'):
                raise ValueError('Unsafe record path')
            extension=Path(row['source_path']).suffix.lower()
            if extension not in ('.jpg','.jpeg','.png','.bmp','.webp'):
                raise ValueError('Unsupported image extension')
            image=source/split/'images'/(sid+extension)
            label=selection/split/'labels'/(sid+'.txt')
            if digest(image)!=row['sha256'] or row['sha256']!=hashes[(split,sid)]['image_sha256']:
                raise ValueError(f'Source image changed: {sid}')
            if digest(label)!=hashes[(split,sid)]['label_sha256']:
                raise ValueError(f'Packaged label changed: {sid}')
            destination=output/split/'images'/image.name
            try:
                os.link(image,destination)
            except OSError:
                if shutil.disk_usage(output).free<8*1024**3:
                    raise OSError('Insufficient disk reserve for image copies')
                shutil.copy2(image,destination)
            shutil.copy2(label,output/split/'labels'/label.name)
            count+=1
            if count%1000==0:
                status.write_text(json.dumps(dict(state='restoring',count=count,total=len(records))),encoding='utf-8')
        shutil.copy2(manifest,output/'manifest_records.jsonl')
        shutil.copy2(selection/'filter_audit.json',output/'filter_audit.json')
        names=['person','cardboard_box','wood_crate','fire_extinguisher','jerrycan','hand_cart']
        lines=[f'path: {output.as_posix()}','train: train/images','val: val/images','test: test/images','nc: 6','names:']
        lines += [f'  {i}: {name}' for i,name in enumerate(names)]
        (output/'dataset.yaml').write_text('\n'.join(lines)+'\n',encoding='utf-8')
        assert digest(output/'manifest_records.jsonl')==integrity['manifest_sha256']
        status.write_text(json.dumps(dict(state='completed',count=count,manifest_sha256=integrity['manifest_sha256']),indent=2),encoding='utf-8')
        return output/'dataset.yaml'
    except Exception as exc:
        status.write_text(json.dumps(dict(state='failed',count=count,error=str(exc)),indent=2),encoding='utf-8')
        raise


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--source',type=Path,required=True)
    p.add_argument('--selection',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True)
    a=p.parse_args()
    print(restore(a.source,a.selection,a.output))
