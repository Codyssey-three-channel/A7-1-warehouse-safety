"""애플리케이션 환경설정 (Demo vs Production 완전 분리, 비밀정보는 환경변수로만 주입)."""
# 참고한 원본 (표: docs/code_origins.md)
# - giyeop backend/app/core/config.py (커밋 12d669b): 이 파일의 바탕. 바뀐 줄은 A7-1-integrated의 git blame으로 본다.

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import ValidationInfo, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_WEAK_SECRET_PREFIXES = ("dev-local-only-", "dev-edge-token-", "CHANGE_ME", "REPLACE_")


# 모델별 신뢰도 시작값 (통합 명세 A10). rfdetr은 명세에 값이 없어 패키지 기본값을 쓴다. 자체 사진으로 다시 잰다
DEFAULT_CONFIDENCE = {"yolo26": 0.25, "yolov8": 0.40, "onnx": 0.40, "rfdetr": 0.50}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # 명시적 실행 모드: demo(시연/모의 시뮬레이션) | production(실제 운영 서비스)
    app_mode: Literal["demo", "production"] = "demo"
    app_env: str = "dev"
    app_secret_key: str = "dev-local-only-secret-change-in-production-32bytes"
    jwt_algorithm: str = "HS256"
    jwt_access_expire_minutes: int = 30
    jwt_refresh_expire_days: int = 7
    login_max_failures: int = 5
    login_lockout_minutes: int = 15
    timezone: str = "Asia/Seoul"

    database_url: str = "sqlite:///./data/demo.db"
    llm_ro_database_url: str = ""
    allow_sqlite_in_prod: bool = False

    storage_backend: str = "local"  # local | minio
    local_storage_dir: str = "./data/storage"
    minio_endpoint: str = ""
    minio_access_key: str = ""
    minio_secret_key: str = ""
    minio_bucket: str = ""  # 선택적 레거시 단일 버킷 오버라이드
    minio_bucket_evidence: str = "evidence"
    minio_bucket_persistent: str = "assets-persistent"
    minio_secure: bool = False

    detector_backend: str = "mock"  # mock | yolov8 | yolo26 | rfdetr | onnx
    detector_weights_path: str = ""
    detector_conf_threshold: float | None = None  # 비우면 모델별 기본값 (DEFAULT_CONFIDENCE)
    zone_inspector: Literal["detector", "reference"] = "detector"  # reference: 빈 바닥 기준 사진 비교를 더한다 (A10)
    ambiguous_low: float = 0.20
    ambiguous_high: float = 0.60
    min_box_area_px: float = 400.0
    allow_mock_fallback: bool = True

    # 변화 감지 게이트: 마지막 탐지 프레임과 같으면 추론 생략 (docs/change_gate_and_zone_accuracy.md)
    # off | shadow(비교만 하고 탐지도 수행해 일치 여부를 기록) | on
    change_gate_mode: Literal["off", "shadow", "on"] = "on"
    change_gate_max_reuse_sec: int = 1800  # 변화가 없어도 이 시간이 지나면 다시 탐지
    change_gate_important_max_reuse_sec: int = 0  # 중요 구역을 보는 카메라. 0이면 사진마다 탐지한다
    change_gate_ignore_rects: str = ""  # 화면 시각 자막 등. "x1,y1,x2,y2;..." (0~1 비율)

    # 중요 구역에서 알리기까지의 연속 관측 횟수. 2보다 작게 넣어도 2로 본다 (통합 명세 A4)
    priority_confirm_count: int = 2

    camera_moved_alert_sec: int = 600  # 카메라가 움직인 상태가 이만큼 이어지면 관리자에게 알린다. 0이면 보지 않는다 (A15)
    obscured_alert_sec: int = 600  # 가려짐·어두움이 이만큼 이어지면 중요 구역을 알린다 (B4)
    priority_in_use_max_min: int = 30  # 중요 구역의 "사용 중" 최대 시간 (A5)
    repair_max_days: int = 7  # "고장 수리 중"을 한 번에 넣을 수 있는 기간 (A5)
    ack_no_action_min: int = 60  # "우선 확인"을 확인만 하고 이만큼 조치 기록이 없으면 다시 알린다 (B9)
    superior_repeat_min: int = 30  # 상급자에게 다시 알리는 간격 (B9)
    daily_digest_hour: int = 8  # 처리되지 않은 알림 목록을 현장 관리자에게 보내는 시각(한국 시간). -1이면 보내지 않는다 (A8)
    recurrence_days: int = 30  # 종결한 뒤 이 날수 안에 같은 문제가 다시 생기면 재발로 본다 (이슈 50)
    remind_max_count: int = 3  # "우선 확인"이 아닌 알림을 다시 알리는 횟수. 그 뒤에는 세기만 한다 (B9)

    segmenter_backend: str = "mock"  # mock | mobilesam
    segmenter_weights_path: str = ""
    face_model_path: str = ""  # 얼굴 찾기 모델(YuNet). 비우면 실제 탐지기로는 보고서에 사진을 넣을 수 없다 (B2)

    llm_backend: str = "mock"  # mock | ollama | api
    # 외부 API (C1, 5.6절). OpenAI 호환 chat/completions 형식. 질문 문장, 표 구조, 상태값만 보낸다
    llm_api_base_url: str = ""  # 예: https://<제공자>/v1
    llm_api_key: str = ""
    llm_api_model: str = ""
    llm_api_headers: str = ""  # 제공자가 따로 요구하는 헤더. JSON
    ollama_base_url: str = "http://127.0.0.1:11434"
    ollama_model: str = "qwen3:4b"
    ollama_keep_alive: str = "2m"
    ollama_num_ctx: int = 4096
    ollama_think: bool = False
    ollama_timeout_sec: int = 120  # GPU 없이 돌리면 첫 답이 오래 걸린다
    ollama_temperature: float = 0.0
    llm_max_retries: int = 2
    # 용어 사전 임베딩 (통합 명세 5.9)
    embedding_backend: str = "ngram"  # ngram | ollama | api | local
    embedding_model: str = "bge-m3"
    embedding_api_base_url: str = ""  # 비우면 LLM_API_BASE_URL
    embedding_api_key: str = ""  # 비우면 LLM_API_KEY
    glossary_top_k: int = 10

    slack_webhook_url: str = ""
    smtp_host: str = ""
    smtp_port: int = 465
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = ""
    smtp_security: Literal["auto", "ssl", "starttls", "none"] = "auto"  # auto: 465는 처음부터, 나머지는 STARTTLS. none: 암호화하지 않는 사내 서버(로그인 없이만)
    smtp_ca_file: str = ""  # 메일 서버가 회사 자체 인증서를 쓰면 그 회사의 CA 파일(pem)
    smtp_test_to: str = ""  # 시험할 때만. 넣으면 모든 알림 메일이 담당자 대신 이 주소로 간다. 운영(production)에서는 쓰지 않는다

    edge_api_token: str = "dev-edge-token-change-in-production"
    bootstrap_admin_token: str = ""
    clock_skew_warn_sec: int = 30

    max_image_upload_mb: int = 20
    max_video_upload_mb: int = 200
    max_video_minutes: int = 10  # 올린 영상의 길이와 (F-17)
    max_video_frames: int = 120  # 영상 하나에서 점검하는 사진 수. 넘으면 간격을 늘리게 한다
    max_json_upload_mb: int = 2

    # 사진 보관 (통합 명세 B3, 5.5·5.8절)
    evidence_retention_days: int = 30  # 처음 감지·알림·정상 복귀 사진
    pinned_evidence_retention_days: int = 365  # 공식 보고서에 인용한 사진, 미결 건의 가린 사진
    record_retention_days: int = 3 * 365  # 끝난 알림과 점검 기록(글자, 숫자). 3년보다 짧게 할 수 없다
    hazmat_record_retention_days: int = 5 * 365  # 유해화학물질 구역의 기록. 5년보다 짧게 할 수 없다
    report_pdf_retention_days: int = 3 * 365  # 공식 보고서 PDF. 승인한 날부터
    first_detection_retention_hours: int = 24  # 알림으로 이어지면 evidence_retention_days로 늘린다
    routine_photo_retention_min: int = 60  # 그 밖의 사진. 화면 표시와 변화 비교에만 쓴다
    face_blur_enabled: bool = False
    pdf_font_path: str = ""

    enable_demo_seed: bool = True
    enable_demo_endpoints: bool = True
    demo_video_dir: str = ""  # 기본 시연 카메라가 트는 3D 영상 폴더. 비우면 저장소의 docs/assets/eval_videos
    demo_virtual_cctv: bool = False  # 평가 사진을 트는 가상 CCTV 3대를 시연에 더한다 (docs/virtual_cctv.md)
    demo_virtual_videos: bool = False  # 3D 평가 영상 16편을 트는 가상 CCTV를 시연에 더한다 (docs/eval_videos_3d.md)
    demo_live_cameras: bool = False  # 핸드폰, 컴퓨터 캠, IP CCTV 자리를 시연에 더한다 (docs/live_cameras.md)
    cors_allow_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    @field_validator("record_retention_days", "hazmat_record_retention_days")
    @classmethod
    def _keep_records_long_enough(cls, value: int, info: ValidationInfo) -> int:
        floor = 3 * 365 if info.field_name == "record_retention_days" else 5 * 365
        if value < floor:
            raise ValueError(f"{info.field_name.upper()}은(는) {floor}일보다 짧게 할 수 없습니다.")
        return value

    @field_validator("detector_conf_threshold", mode="before")
    @classmethod
    def _blank_confidence(cls, value: object) -> object:
        return None if value == "" else value

    @field_validator("change_gate_ignore_rects")
    @classmethod
    def _check_ignore_rects(cls, value: str) -> str:
        from app.services.change_gate import parse_ignore_rects

        parse_ignore_rects(value)
        return value

    @property
    def detector_confidence(self) -> float:
        if self.detector_conf_threshold is not None:
            return self.detector_conf_threshold
        return DEFAULT_CONFIDENCE.get(self.detector_backend.lower(), 0.40)

    @property
    def is_production(self) -> bool:
        return self.app_mode == "production" or self.app_env.lower() in ("prod", "production")

    @property
    def is_demo_mode(self) -> bool:
        return not self.is_production and self.app_mode == "demo"

    @property
    def is_mock_ai(self) -> bool:
        return (
            self.detector_backend == "mock"
            or self.segmenter_backend == "mock"
            or self.llm_backend == "mock"
        )

    @property
    def storage_root(self) -> Path:
        return Path(self.local_storage_dir).resolve()

    @property
    def cors_origins_list(self) -> list[str]:
        return [o.strip() for o in self.cors_allow_origins.split(",") if o.strip()]

    def validate_runtime_safety(self) -> None:
        """운영(production) 모드에서 데모 설정/약한 비밀키/미허용 SQLite 기동을 fail-fast 차단."""
        if not self.is_production:
            return
        errors: list[str] = []
        if self.enable_demo_seed:
            errors.append("production 모드에서는 ENABLE_DEMO_SEED=false 여야 합니다.")
        if self.enable_demo_endpoints:
            errors.append("production 모드에서는 ENABLE_DEMO_ENDPOINTS=false 여야 합니다.")
        if len(self.app_secret_key) < 32 or any(self.app_secret_key.startswith(p) for p in _WEAK_SECRET_PREFIXES):
            errors.append("production 모드에서는 32자 이상의 무작위 APP_SECRET_KEY 가 필수입니다.")
        if len(self.edge_api_token) < 16 or any(self.edge_api_token.startswith(p) for p in _WEAK_SECRET_PREFIXES):
            errors.append("production 모드에서는 16자 이상의 무작위 EDGE_API_TOKEN 이 필수입니다.")
        if self.database_url.startswith("sqlite:") and not self.allow_sqlite_in_prod:
            errors.append("production 모드에서는 PostgreSQL DATABASE_URL 을 사용해야 합니다 (테스트 예외: ALLOW_SQLITE_IN_PROD=true).")
        if "*" in self.cors_origins_list:
            errors.append("production 모드에서는 CORS_ALLOW_ORIGINS 에 와일드카드('*')를 사용할 수 없습니다.")
        if errors:
            raise ValueError("운영 환경 보안 검증 실패:\n- " + "\n- ".join(errors))


@lru_cache
def get_settings() -> Settings:
    return Settings()
