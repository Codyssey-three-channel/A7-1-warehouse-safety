"""Read local resource pressure without changing or terminating other apps."""
# 참고한 원본 (표: docs/code_origins.md)
# - 학습 재현 자료(팀 드라이브의 압축 파일)에서 가져왔다. giyeop 코드 위에서 만든 것이다.
import ctypes
import os
import subprocess
import psutil


def snapshot(gpu=True):
    result = {'available_ram_gb': psutil.virtual_memory().available / 1024**3}
    if os.name == 'nt':
        class MemoryStatus(ctypes.Structure):
            _fields_ = [('length', ctypes.c_ulong), ('load', ctypes.c_ulong)] + [
                (name, ctypes.c_ulonglong) for name in ('total_phys', 'avail_phys', 'total_commit',
                    'avail_commit', 'total_virtual', 'avail_virtual', 'avail_extended')]
        info = MemoryStatus()
        info.length = ctypes.sizeof(info)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(info)):
            result['available_commit_gb'] = info.avail_commit / 1024**3
    if gpu:
        try:
            response = subprocess.run(['nvidia-smi', '--query-gpu=memory.free', '--format=csv,noheader,nounits', '-i', '0'],
                                      capture_output=True, text=True, timeout=5, check=True,
                                      creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
            result['free_gpu_gb'] = float(response.stdout.strip().splitlines()[0]) / 1024
        except (OSError, ValueError, subprocess.SubprocessError):
            result['free_gpu_gb'] = None
    return result


def sufficient(values, ram=12, commit=12, gpu=4):
    return (values['available_ram_gb'] >= ram
            and values.get('available_commit_gb', float('inf')) >= commit
            and (gpu == 0 or (values.get('free_gpu_gb') is not None and values['free_gpu_gb'] >= gpu)))
