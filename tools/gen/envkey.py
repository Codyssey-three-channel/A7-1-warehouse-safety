"""API 키를 환경 변수에서 읽는다. 키 값은 화면이나 기록에 찍지 않는다.

Windows에서 사용자 환경 변수를 막 저장했으면, 이미 떠 있던 프로그램(편집기, 에이전트 앱)은 그 값을
보지 못한다. 그래서 프로세스 환경에 없으면 레지스트리의 사용자 환경 변수(HKCU\\Environment)에서
직접 읽는다. 키를 넣는 법(입력이 화면과 명령 기록에 남지 않는다):

    $k = Read-Host "교육 과정 API 키" -AsSecureString; [Environment]::SetEnvironmentVariable("EDU_API_KEY", [Net.NetworkCredential]::new("", $k).Password, "User"); Remove-Variable k
"""

from __future__ import annotations

import os
import sys


def read_key(name: str) -> str:
    value = os.environ.get(name)
    if not value and sys.platform == "win32":
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as key:
                value, _ = winreg.QueryValueEx(key, name)
        except FileNotFoundError:
            value = None
    if not value:
        raise SystemExit(f"환경 변수 {name}이 없다. 이 파일 맨 위의 방법으로 넣는다.")
    return value


def describe(name: str) -> str:
    """키가 있는지만 알린다. 값은 한 글자도 보이지 않는다."""
    try:
        v = read_key(name)
    except SystemExit:
        return f"{name}: 없음"
    return f"{name}: 있음 (길이 {len(v)})"


if __name__ == "__main__":
    for n in sys.argv[1:] or ["EDU_API_KEY"]:
        print(describe(n))
