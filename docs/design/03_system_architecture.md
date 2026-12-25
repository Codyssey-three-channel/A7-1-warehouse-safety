# 03. 전체 시스템 아키텍처 (System Architecture)

- **문서 버전:** v1.4 (`Q1`~`Q42` 반영)
- **상위 문서:** [`./README.md`](./README.md) · [`../mvp_spec_v1.md`](../mvp_spec_v1.md)

---

## 1. 아키텍처 결정 원칙

1. **Edge ↔ 중앙 분리 (`[확정]` Q13):** 현장 수집·1차 추론과 중앙 업무·저장·결재·LLM 계층을 분리하고, 네트워크 단절 시 `edge_outbox` 로컬 버퍼로 유실 없이 재전송(`store-and-forward`)한다.
2. **단일 기준 인프라 (`[확정]` Q14):** **PostgreSQL + MinIO(S3 호환) + Redis/Celery + SSE/WebSocket**.
3. **모델·채널·NVR 플러거블 (`[확정]` Q1, Q6, Q8):** `DetectorAdapter`, `SegmenterAdapter`, `NVRAdapter`, `NotifierAdapter`, `LLMAdapter`로 외부/AI 의존성을 교체 가능하게 격리한다.
4. **폐쇄형 내부 LLM (`[확정]` Q19):** Gemma 소형 등 로컬 추론으로 외부 데이터 전송 `0`건을 강제한다.
5. **보안·무결성 내장 (`[확정]` Q22, Q27, Q28):** `site_id` 격리, `4-eyes` 공통 결재, append-only 감사 로그, SHA-256 불변 스냅샷.

---

> **그림은 지금 코드의 구조다 (2026-12-25에 고침).** 글과 표(1절, 4~7절)는 2026-12-20의 설계 기록이라 그림과 다른 곳이 있다. 다르면 그림과 [통합 명세](../team_spec_2026-12-22.md)를 따른다.
>
> | 설계 | 지금 |
> |---|---|
> | 외부 LLM 차단, 로컬 Gemma | **GPT(API)가 기본**이고 로컬 Ollama(기본값 `qwen3:4b`)는 선택이다. LLM에는 질문과 용어, 조회 형식만 보내고 사진과 조회 결과는 보내지 않는다 ([LLM 연결](../llm_connection.md)) |
> | Edge에서 물건 찾기 (YOLOv8n) | Edge는 사진을 찍어 보내기만 하고, 중앙의 `api`가 YOLO26s로 찾고 판정한다 |
> | Celery와 Beat | 워커 2개가 1분마다 할 일을 찾아 처리한다 |
> | Redis로 화면 알림 전달 | `api` 안에서 바로 전달한다. Redis는 켜지지만 아직 쓰지 않는다 |
> | MinIO | SeaweedFS (같은 S3 방식) |
> | 사진 90일 보관 | 평소 사진 60분, 첫 감지 24시간, 알림 증거 30일 |

---

## 2. C4 Level 1 — 시스템 컨텍스트

```mermaid
flowchart LR
    U1["현장 관리자 / 안전 담당자 / 구역 담당자"] -->|"브라우저"| SYS["현장 안전선 CV 점검 시스템"]
    CAM["IP CCTV / NVR / 핸드폰 / 가상 카메라"] -->|"RTSP (읽기 전용)"| SYS
    SYS -->|"알림"| CH["Slack / 메일"]
    SYS -->|"질문과 용어만 (사진·조회 결과는 보내지 않음)"| EXT["GPT API (기본)"]
```

---

## 3. C4 Level 2 — 컨테이너 아키텍처

점선은 골라서 켜는 것이다.

```mermaid
flowchart TB
    CAM["IP CCTV / NVR / 핸드폰 / 가상 카메라"]
    USER["사용자 브라우저"]

    subgraph EDGE["현장 Edge 노드 (edge 프로필)"]
        COL["edge-agent<br/>30초마다 사진 찍기"]
        OUT[("edge_outbox (SQLite)<br/>끊기면 쌓아 두었다가 다시 보냄")]
        COL --> OUT
    end

    subgraph CENTRAL["중앙 서버 (central 프로필)"]
        PRX["proxy (Nginx)"]
        FE["web (React)<br/>대시보드 · 알림 · 등록 · 결재함"]
        API["api (FastAPI)<br/>물건 찾기(YOLO26s) · 구역 판정 · 알림 · 결재 · 질문 조회"]
        WD["worker-default (1분마다)<br/>재알림 · 상급자 알림 · 결재 독촉 · 기한 지난 자료 삭제"]
        WC["worker-cv (1분마다)<br/>애매한 사진 다시 보기"]
        PG[("PostgreSQL 16<br/>업무 DB · 질문 조회는 읽기 전용 계정")]
        MO[("SeaweedFS (S3 방식)<br/>사진 · 보고서 PDF")]
    end

    LLM["local-llm (Ollama)<br/>선택 (llm 프로필)"]
    GPT["GPT API<br/>기본"]
    CH["Slack / 메일"]

    CAM -->|"RTSP"| COL
    USER --> PRX
    OUT -->|"사진 (토큰 인증)"| PRX
    PRX --> FE
    PRX -->|"/api"| API
    API --> PG
    API --> MO
    WD --> PG
    WD --> MO
    WC --> PG
    WC --> MO
    API -->|"질문과 용어"| GPT
    API -.->|"LLM_BACKEND를 바꿀 때"| LLM
    API -->|"새 알림"| CH
    WD -->|"재알림"| CH
```

---

## 4. Edge ↔ 중앙 책임 경계

| 책임 영역 | Edge 노드 | 중앙 서버 |
|---|---|---|
| 프레임 수집 (`UPLOAD`/`VIDEO`/`MOCK_RTSP`/NVR) | 담당 (수집·타임스탬프·해시 부여) | 업로드 파일 중계 수신 시 Edge/워커 위임 가능 |
| 1차 저해상도 전처리(`640px`, CLAHE, 옵션 블러 OFF) | 담당 | — |
| 1차 객체 탐지 (`DetectorAdapter`, 1회 팬아웃) | 담당 | — |
| 3상태 분류 & 로컬 버퍼링 (`edge_outbox`) | 담당 (단절 시 영속 적재·재전송) | `idempotency_key` 중복 제거 수신 |
| 비동기 2단계 원본 재확인 (`1080p+`) | **`AMBIGUOUS` 시 `POST /edge/ingest`에 원본 선업로드 (`Q29`, 인바운드 `0`)** | Celery 워커가 MinIO에 적재된 원본을 읽어 재추론·저장 |
| 바닥 4점 Homography·마진·`'걸침'`·수량 판정 | — (Edge 경량화, 규칙 동기화 비용 절감) | 중앙 워커/백엔드 단일 진실 공급원(SSOT) |
| 이벤트 상태 머신·중복 병합·쿨다운·운영 시간표 | — | 담당 |
| 알림 발송(SSE·외부 채널)·재알림·승격 | — | 담당 (`Slack` + `SMTP`, `Q39`) |
| 클릭 세그멘테이션(**`MobileSAM`**, P1) | — | 중앙 GPU/CPU Celery 워커 담당 |
| 공통 전자결재(`F-15`)·보고서·RBAC·감사 로그 | — | 담당 |
| 로컬 소형 LLM(**`Ollama`+`Gemma`**, `Q39`) | — | 중앙 폐쇄망 내부 서비스 담당 |

---

## 5. 서비스 목록 및 배포 프로필

> 포트 번호는 **`[설계 예시]`**이며 환경변수로 변경 가능.

| 서비스명 | 역할 | 프로필 | 내부 포트 `[설계 예시]` | 영속 볼륨 |
|---|---|---|---|---|
| `proxy` | TLS 종단, 정적 UI, `/api`·SSE 프록시 | `central` | `80/443` | 인증서 |
| `web` | React 19 + Vite + TS + Tailwind (`Q38`) | `central` | `5173`/`8080` | — |
| `api` | FastAPI(Py3.12) REST/SSE, 스트리밍 프록시, 결재 | `central` | `8000` | — |
| `worker-default` | 기하 판정, 알림(`Slack`/`SMTP`), 승격, 90일 정리 | `central` | — | — |
| `worker-cv` | 비동기 고해상도 재확인, **`MobileSAM`**(P1, `Q39`) | `central` | — | 모델 캐시 |
| `beat` | 주기 스케줄러 (`30s`/`5m`/`30m`/`2h`/일일 보존) | `central` | — | — |
| `postgres` | PostgreSQL 16 (`app_rw` / `llm_ro` 계정 분리) | `central` | `5432` | `pgdata` |
| `redis` | Celery 브로커/결과 + SSE Pub/Sub 채널 | `central` | `6379` | `redisdata` |
| `minio` | S3 호환 객체 스토리지 (`90d` TTL, `is_pinned` 제외) | `central` | `9000`/`9001` | `miniodata` |
| `local-llm` | **`Ollama` + `Gemma` 소형** (`P1`, `Q39`) | `llm` | `11434` | `llm_models` |
| `edge-agent` | 수집 + `YOLOv8n` 1차 탐지 + `edge_outbox`(2GB) | `edge` | — (아웃바운드) | `edge_buffer` |
| `mock-rtsp` | `mediamtx`/FFmpeg 모의 RTSP 테스트 스트림 (`P0`) | `dev` | `8554` | 샘플 영상 |

- **로컬 1대 시연 / 현장 전용 서버 배치 (`Q41`):** `docker compose --profile central --profile edge --profile dev up` (GPU 확보 시 `--profile llm` 추가, 저사양/미확보 시 `MockLLMAdapter`).

---

## 7. 현장 전용 서버 배치 & 하드웨어·메모리 예산 (`Q41`)

### 7.1 표준 물리 배치 원칙
- **권장 운영 구성:** **현장 전용 온프레미스 서버(서버실/랙)**에 `central` + `local-llm`을 통합 배치하고, **현장 담당자 사무용 PC는 브라우저 클라이언트 전용**으로 운영한다.
  - 소규모 1차(카메라 1~4대): 현장 전용 서버 1대에 `central` + `edge` 프로필 동시 구동 가능.
  - 다중 카메라/원거리 구역 확장 시: 카메라 인접 미니PC(`edge` 프로필)만 현장 단위로 분리한다.
- **상시 영상 녹화 책임 분리:** 연속 동영상 녹화·보관은 기존 **NVR**의 책임으로 두고, 본 서버의 MinIO 디스크는 **90일 스냅샷(`640px` + `AMBIGUOUS` 원본)** 전용으로 산정한다.

### 7.2 컴포넌트별 메모리·연산 예산 (추정치 — `[검증 필요]` 실측 벤치마크 필수)

| 구성 요소 | 상시 / 온디맨드 | RAM (시스템) | VRAM (GPU) | 비고 |
|---|---|---:|---:|---|
| OS + Docker/WSL2 + 런타임 | 상시 | `3.0 ~ 4.5 GB` | ~`0.5 GB` | 브라우저를 서버 PC에서 열 경우 VRAM 추가 점유 주의 |
| PostgreSQL 16 + Redis + MinIO | 상시 | `0.8 ~ 1.5 GB` | — | 사업장 1곳 기준 (`shared_buffers` 제한 시 최소화) |
| FastAPI + Celery(`default`/`beat`) + Proxy | 상시 | `0.5 ~ 1.0 GB` | — | 정적 React 빌드는 수 MB 수준 |
| **`YOLOv8n` (`640px`, ONNX 우선 검토)** | 상시(주기 추론) | `0.2 ~ 0.6 GB` | `0.2 ~ 0.5 GB` | `3.2M` params; CPU ONNX 공식 벤치마크 `~80.4ms`/장 |
| **`MobileSAM` (클릭 등록 시)** | **온디맨드** | `0.1 ~ 1.0 GB` | `0.5 ~ 1.0 GB` | 인코더 피크 `~45~949MB` (ONNX Runtime 기준) |
| **`Ollama` + `gemma3:1b` (`Q4_K_M`)** | **온디맨드** | `1.5 ~ 2.0 GB` | `~2.0 GB` | 가중치 `~0.6~0.7GB` + KV/런타임 여유 `~1GB` |
| **`Ollama` + `gemma3:4b` (`Q4_K_M`)** | **온디맨드** | `3.5 ~ 5.0 GB` | `3.5 ~ 4.0 GB` | 다운로드 `~3.3GB`, `8K` 컨텍스트 실사용 `~3.6GB` |
| **합계 (`gemma3:1b` 온디맨드 기준)** | — | **`~6.1 ~ 10.6 GB`** | **`~3.2 ~ 4.0 GB`** | |
| **합계 (`gemma3:4b` 동시 기준)** | — | **`~8.1 ~ 13.6 GB`** | **`~4.7 ~ 6.0 GB`** | |

### 7.3 사양별 3티어 운용 프로필

| 티어 / 사양 | 용도 | 모델 · 런타임 프로필 |
|---|---|---|
| **Tier 1 — 권장 현장 전용 서버** (`32GB RAM`, RTX `3060 12GB` / `4060 8GB+`, NVMe SSD) | **표준 운영(온프레미스)** | 전 서비스 + `YOLOv8n` + `MobileSAM` + **`gemma3:4b` Q4_K_M** (`num_ctx=4096`) 안정 구동 |
| **Tier 2 — 소형 CPU 서버 / 개발 PC** (`16GB RAM`, GPU 없음) | **개발·시연·초소형** | `YOLOv8n` **ONNX Runtime** 우선 + `MobileSAM` 온디맨드 언로드 + **`worker-cv concurrency=1`** + LLM 기본 `Mock` 또는 **`gemma3:1b` Q4_K_M** (`num_ctx=2048~4096`, `OLLAMA_KEEP_ALIVE=2m`) |
| **Tier 3 — 일반/구형 사무 PC** (`8GB RAM`, GPU 없음) | **담당자 클라이언트 전용** | **브라우저 접속만 수행** (DB/CV/LLM 미구동) |

### 7.4 메모리 보호 운영 규칙 (`[임시 프리셋]`)
1. **`worker-cv` 동시성 `1` 고정:** 무거운 재확인·세그멘테이션이 겹쳐 OOM을 유발하는 것을 차단.
2. **`MobileSAM` 온디맨드 로드 / 유휴 `60s` 언로드:** 물체 등록 클릭 시에만 적재하고 미사용 시 해제.
3. **`Ollama` 메모리 상한 제어:** `OLLAMA_KEEP_ALIVE=2m`, `num_ctx=4096` 기본 제한(저사양은 `2048`).
4. **배포 경량화 우선 검토:** `YOLOv8n`은 학습만 PyTorch, **운영 추론은 `ONNX Runtime` 우선** 검토(`Torch` 컨테이너 용량·RAM 절감).
5. **디스크 예산:** 카메라 4대 기준 90일 스냅샷(`640px` `~100KB` + `AMBIGUOUS` 원본 일부)은 대략 **수~수십 GB** 수준(여유 확보를 위해 NVMe `256GB+` 권장 `[임시 프리셋]`).

---

## 6. 장애 격리 · 관측성 · 백업 전략

- **장애 격리:**
  - `worker-cv`(무거운 재확인/세그멘테이션)와 `worker-default`(빠른 알림/결재) 큐를 분리해 CV 적체가 알림·결재 지연을 유발하지 않게 한다.
  - 외부 알림 웹훅 실패는 재시도·실패 로그만 남기고 SSE 푸시·DB 트랜잭션을 롤백하지 않는다.
  - `local-llm` 장애는 조회/초안 API에만 `503`을 반환하고 점검·알림·결재 기능은 정상 유지한다.
  - Edge ↔ 중앙 단절 시 Edge는 `edge_outbox`에 계속 쌓고 중앙은 `device_health` 타임아웃으로 `INSPECTION_UNAVAILABLE`을 표시한다.
- **관측성 (Observability):**
  - 모든 서비스 구조화 JSON 로그: `timestamp`, `level`, `service`, `request_id`, `site_id`, `camera_id`, `event_id` (자격증명·비밀키 마스킹 필터 적용).
  - `/healthz`(liveness), `/readyz`(DB/Redis/MinIO 점검) 엔드포인트.
  - 핵심 운영 지표: 카메라당 프레임 지연, `edge_outbox` 적체 수, Celery 큐 길이/타임아웃률, 재확인 비율·성공률, `AMBIGUOUS` 비율, SSE 접속 수, LLM 스키마 검증 실패율.
- **비밀관리 & 백업 (`[검증 필요]` 세부 정책):**
  - 모든 비밀값은 `.env`(Git 제외) 또는 시크릿 매니저로 주입하고, DB에는 `stream_ref_env_key`처럼 참조 키 이름만 저장.
  - PostgreSQL 일일 `pg_dump` + MinIO 버킷 메타/설정 백업. `audit_logs` 및 `approval_snapshots`는 별도 변조 방지 백업 대상으로 취급.
