"""Wait for the current Windows download and display a persistent notification."""
# 참고한 원본 (표: docs/code_origins.md)
# - giyeop scripts/dataset/watch_aihub.py (커밋 12d669b): 이 파일의 바탕. 바뀐 줄은 A7-1-integrated의 git blame으로 본다.
import ctypes
import sys
import winsound
import zipfile
from datetime import datetime
from pathlib import Path
from ctypes import wintypes as w

ROOT = Path(__file__).resolve().parents[2] / "data/raw/aihub510_index"
EXPECTED = {"VS_11": 2702, "VS_02": 2138, "TS_11": 20164, "TS_02": 14079}


def log(message):
    with (ROOT / "watch.log").open("a", encoding="utf-8") as f:
        print(datetime.now().isoformat(timespec="seconds"), message, file=f)


def complete(report):
    for name, count in EXPECTED.items():
        with zipfile.ZipFile(report / (name + ".zip")) as archive:
            names = set(archive.namelist())
            if len(names) != count or len(archive.infolist()) != count:
                return False
    return True


def watch(pid):
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.restype = w.HANDLE
    kernel.WaitForSingleObject.argtypes = [w.HANDLE, w.DWORD]
    kernel.CloseHandle.argtypes = [w.HANDLE]
    handle = kernel.OpenProcess(0x100000, False, pid)
    if handle:
        log(f"Watching PID {pid}")
        try:
            if kernel.WaitForSingleObject(handle, 0xffffffff) != 0:
                raise ctypes.WinError(ctypes.get_last_error())
        finally:
            kernel.CloseHandle(handle)
    elif ctypes.get_last_error() != 87:
        raise ctypes.WinError(ctypes.get_last_error())


if __name__ == "__main__":
    report = Path(sys.argv[1])
    try:
        if len(sys.argv) < 3:
            raise ValueError("expected download PID(s)")
        for pid in sys.argv[2:]:
            watch(int(pid))
        log("Checking results")
        ok = complete(report)
    except Exception as exc:
        log(type(exc).__name__)
        ok = False
    title = "AI-Hub 다운로드 완료" if ok else "AI-Hub 다운로드 확인 필요"
    message = ("선별 이미지 39,083건을 ZIP 4개에 저장했습니다.\n" + str(report)
               if ok else "다운로드한 ZIP 수량이나 실행 로그를 확인하세요.\n" + str(ROOT))
    log(title)
    icon = 0x40 if ok else 0x30
    winsound.MessageBeep(icon)
    ctypes.windll.user32.MessageBoxW(None, message, title, icon | 0x40000 | 0x10000)
