"""객체 저장소(증거 사진, 보고서 PDF, 기준 사진)를 tar로 내보내고 다시 넣는다.

api 컨테이너 안에서 scripts/ops/backup_restore.sh가 부른다.
  python -m app.storage_backup export > objects.tar
  python -m app.storage_backup import < objects.tar
"""
# 참고한 원본 (표: docs/code_origins.md)
# - 세 저장소를 합치면서 새로 만들었다.

from __future__ import annotations

import io
import sys
import tarfile
from typing import BinaryIO

from app.services.adapters import get_storage_adapter

BUCKETS = ("evidence", "assets-persistent")


def export_objects(out: BinaryIO) -> int:
    store, count = get_storage_adapter(), 0
    with tarfile.open(fileobj=out, mode="w|") as tar:
        for bucket in BUCKETS:
            for key in store.list_keys(bucket=bucket):
                data = store.read_bytes(key, bucket=bucket)
                if data is None:
                    raise RuntimeError(f"읽지 못했습니다: {bucket}/{key}")
                info = tarfile.TarInfo(f"{bucket}/{key}")
                info.size = len(data)
                tar.addfile(info, io.BytesIO(data))
                count += 1
    return count


def import_objects(source: BinaryIO) -> int:
    store, count = get_storage_adapter(), 0
    with tarfile.open(fileobj=source, mode="r|") as tar:
        for member in tar:
            bucket, _, key = member.name.partition("/")
            if bucket not in BUCKETS or not member.isfile():
                raise RuntimeError(f"백업에 있을 수 없는 항목입니다: {member.name}")
            store.save_bytes(key, tar.extractfile(member).read(), bucket=bucket)
            count += 1
    return count


if __name__ == "__main__":
    if sys.argv[1:] == ["export"]:
        done = export_objects(sys.stdout.buffer)
    elif sys.argv[1:] == ["import"]:
        done = import_objects(sys.stdin.buffer)
    else:
        sys.exit(__doc__)
    print(f"{done}개", file=sys.stderr)
