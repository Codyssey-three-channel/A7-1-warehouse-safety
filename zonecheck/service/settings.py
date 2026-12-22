"""서비스의 설정을 한곳에 모은다. 값마다 근거가 된 결정 번호를 적는다.

사건 규칙의 값은 `zonecheck/core/config.py`, 판정 부품의 값은 `zonecheck/judge/params.py`에 있다.
여기에는 서버, 점검 루프, 증거 사진, 재생처럼 서비스에만 있는 값을 둔다.
모든 값은 환경 변수 `ZONECHECK_<이름>`으로 덮어쓸 수 있다(`ServiceSettings.from_env`).
"""
from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass, fields, replace
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]

# 증거 사진으로 남기는 범위. ref: D-12의 결정 8번
SCOPE_FULL = "full"  # 화면 전체
SCOPE_CROP = "crop"  # 구역 조각
SCOPE_BOTH = "both"  # 둘 다
EVIDENCE_SCOPES = (SCOPE_FULL, SCOPE_CROP, SCOPE_BOTH)

JUDGES = ("bottom-edge", "screen")

ENV_PREFIX = "ZONECHECK_"


@dataclass(frozen=True)
class ServiceSettings:
    # ---- 자료 폴더 ----
    # 데이터베이스 파일, 기준 사진, 증거 사진, 최근 사진이 이 아래에 놓인다. 저장소의 runs/는 git에 올리지 않는다.
    # ref: D-12의 결정 2번(SQLite 파일 하나, 사진은 파일)
    data_dir: Path = REPO_ROOT / "runs"
    # 비워 두면 자료 폴더의 SQLite 파일을 쓴다. PostgreSQL로 넓힐 때 접속 주소를 넣는다. ref: D-12의 결정 4번
    db_url: str = ""
    # 사업장 한 곳, 카메라 한 대로 시작한다. ref: T-3 (id와 이름은 AI 초기값)
    camera_id: str = "cam-1"
    camera_name: str = "카메라 1"

    # ---- 서버 ----
    # 처음에는 그 PC에서만 접속된다. 다른 기기에서 보는 것은 D-13에서 정한다. ref: D-12의 결정 1번
    host: str = "127.0.0.1"
    port: int = 8000  # AI 초기값
    # 서버에 올린 시연판에서 구역·기준 사진 등록과 삭제, 재생 조작을 막는다. ref: D-12의 결정 1번
    lock_registration: bool = False
    # 요청 본문으로 받는 기준 사진의 최대 크기(바이트). AI 초기값
    max_upload_bytes: int = 20 * 1024 * 1024

    # ---- 점검 루프 ----
    # 한 바퀴를 돌고 쉬는 시간(초). 폴더 지켜보기는 두 바퀴에 걸쳐 새 파일을 내주므로 점검 주기보다 충분히 짧게 둔다.
    # ref: D-12의 결정 7번 (AI 초기값)
    loop_sleep_s: float = 1.0
    # 구역마다 점검 주기가 지난 사진에서만 그 구역을 본다. 끄면 들어온 사진마다 모든 구역을 본다. ref: D-07
    respect_zone_interval: bool = True
    # 주기의 이 비율만큼 일찍 들어온 사진도 받는다(촬영 간격의 흔들림). AI 초기값
    interval_slack: float = 0.1
    # 판정 자리의 부품. bottom-edge(바닥 기준)가 기본이고 screen(화면 기준)은 견줄 때 쓴다. ref: D-08의 결정 6번, D-09
    judge: str = "bottom-edge"
    # 미리 계산해 저장한 탐지 결과 파일. 넣으면 지정석의 종류와 개수(질문 4·5)도 본다. 학습한 모델이 나올 때까지 쓴다. ref: D-08의 결정 4번
    detections_file: Path | None = None
    # 화면에 보여 주려고 기억해 두는 최근 문제의 수. AI 초기값
    problems_kept: int = 50

    # ---- 재등록 제안 ----
    # 본 구역이 모두 기준과 달라진 사진이 이만큼 이어지면 기준 사진을 다시 잡자고 제안한다. ref: D-08의 결정 5번 (AI 초기값)
    rebaseline_after_frames: int = 3
    # '배치가 바뀜'으로 보는 화면 전체의 달라진 비율(거름망의 frame_changed). ref: D-08의 결정 5번 (AI 초기값)
    rebaseline_frame_changed: float = 0.25

    # ---- 증거 사진 ----
    # 남기는 범위의 초기값은 화면 전체와 구역 조각 둘 다이다. ref: D-12의 결정 8번
    evidence_scope: str = SCOPE_BOTH
    # 보관 기간(일). 0 이하면 지우지 않는다. ref: D-12의 결정 8번(초기값 30일)
    evidence_retention_days: float = 30.0
    # 보관 기간이 지난 사진을 찾아 지우는 간격(서비스 시계의 초). ref: D-12의 결정 8번 (AI 초기값)
    purge_every_s: float = 3600.0
    # 구역 조각은 다각형을 감싼 상자에 이 비율만큼 여유를 둔다. AI 초기값
    evidence_crop_margin: float = 0.25
    # 작은 구역도 둘레가 보이게 하는 최소 여유(화소). AI 초기값
    evidence_crop_min_margin_px: int = 16
    evidence_jpeg_quality: int = 90  # AI 초기값

    # ---- 재생(시연) ----
    # 배속의 초기값. 60이면 1초에 1분이 흐른다. ref: D-12의 결정 6번 (AI 초기값)
    replay_speed: float = 60.0
    # 묶음을 다 흘리면 가상 시계를 세운다. 세우지 않으면 '사진 없음'과 다시 알림이 줄줄이 생긴다. AI 초기값
    replay_freeze_at_end: bool = True
    # 기준 사진이나 구역이 없으면 첫 사진만 내주고 재생을 세워 둔다. 등록을 마치면 이어 간다. AI 초기값
    replay_wait_for_setup: bool = True
    # 화면에서 고를 수 있는 사진 묶음들이 놓인 폴더. None이면 목록 없이 경로를 직접 받는다. AI 초기값
    bundles_dir: Path | None = REPO_ROOT / "runs" / "bundles"
    # 사진이 들어오는 간격을 어림할 때 보는 최근 사진의 수. AI 초기값
    cadence_window: int = 12
    # 화면에 보여 주려고 줄인 사진의 JPEG 품질. 원본과 증거 사진 파일은 그대로다. AI 초기값
    display_jpeg_quality: int = 85

    def __post_init__(self) -> None:
        if self.evidence_scope not in EVIDENCE_SCOPES:
            raise ValueError(f"증거 사진의 범위는 {EVIDENCE_SCOPES} 중 하나여야 합니다: {self.evidence_scope!r}")
        if self.judge not in JUDGES:
            raise ValueError(f"판정 자리의 부품은 {JUDGES} 중 하나여야 합니다: {self.judge!r}")
        if not self.replay_speed > 0:
            raise ValueError("재생 배속은 0보다 커야 합니다.")
        if not self.loop_sleep_s >= 0:
            raise ValueError("루프가 쉬는 간격은 0 이상이어야 합니다.")
        object.__setattr__(self, "data_dir", Path(self.data_dir))
        if self.bundles_dir is not None:
            object.__setattr__(self, "bundles_dir", Path(self.bundles_dir))

    # ---- 자료 폴더 안의 자리 ----

    @property
    def database_url(self) -> str:
        if self.db_url:
            return self.db_url
        return f"sqlite:///{(self.data_dir / 'zonecheck.db').resolve().as_posix()}"

    @property
    def baselines_dir(self) -> Path:
        return self.data_dir / "baselines"

    @property
    def evidence_dir(self) -> Path:
        return self.data_dir / "evidence"

    @property
    def latest_path(self) -> Path:
        """가장 최근에 처리한 사진."""
        return self.data_dir / "latest.jpg"

    # ---- 환경 변수 ----

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None, **overrides: Any) -> ServiceSettings:
        """환경 변수 `ZONECHECK_<필드 이름 대문자>`로 초기값을 덮어쓴다. overrides가 가장 우선이다.

        예: ZONECHECK_DATA_DIR, ZONECHECK_PORT, ZONECHECK_LOCK_REGISTRATION=1, ZONECHECK_EVIDENCE_SCOPE=crop
        """
        env = os.environ if env is None else env
        values: dict[str, Any] = {}
        for f in fields(cls):
            raw = env.get(ENV_PREFIX + f.name.upper())
            if raw is None or raw.strip() == "":
                continue
            values[f.name] = _parse(f.name, getattr(cls, f.name, None), raw.strip())
        values.update({k: v for k, v in overrides.items() if v is not None})
        return cls(**values)

    def with_(self, **changes: Any) -> ServiceSettings:
        return replace(self, **changes)


_TRUE = {"1", "true", "yes", "on", "y"}
_FALSE = {"0", "false", "no", "off", "n"}


def _parse(name: str, default: Any, raw: str) -> Any:
    """환경 변수의 글자를 초기값과 같은 종류로 바꾼다."""
    try:
        if isinstance(default, bool):
            low = raw.lower()
            if low in _TRUE:
                return True
            if low in _FALSE:
                return False
            raise ValueError("참·거짓 값이 아니다")
        if isinstance(default, int):
            return int(raw)
        if isinstance(default, float):
            return float(raw)
        if isinstance(default, Path) or name.endswith(("_dir", "_file")):
            return Path(raw)
        return raw
    except ValueError as error:
        raise ValueError(f"환경 변수 {ENV_PREFIX}{name.upper()}의 값을 읽지 못했습니다: {raw!r}") from error
