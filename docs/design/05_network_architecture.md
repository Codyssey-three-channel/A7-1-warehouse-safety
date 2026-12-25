# 05. 네트워크 아키텍처 (Network Architecture)

- **문서 버전:** v1.4 (`Q1`~`Q42` 반영)
- **상위 문서:** [`./README.md`](./README.md) · [`./03_system_architecture.md`](./03_system_architecture.md)

---

## 1. 망 분리 존(Zone) 구조

```text
[Zone A: 현장 OT / CCTV 폐쇄망]
  IP CCTV / NVR  (인터넷 차단, 읽기 전용 계정)
        │  RTSP (554/TCP) · NVR HTTP/API (P2)
        ▼
[Zone B: 현장 Edge 영역]
  edge-agent (외부 인바운드 차단 · 중앙행 아웃바운드만 허용)
  edge_outbox 로컬 버퍼 (단절 시 자율 운영)
        │  HTTPS / TLS 1.3 (443/TCP) · mTLS 또는 Edge API Key
        ▼
[Zone C: DMZ / Reverse Proxy — 현장 전용 온프레미스 서버 (Q41)]
  Nginx / Caddy (TLS 종단, Rate Limit, SSE 무버퍼링 프록시)
  * 현장 담당자 사무용 PC는 브라우저 클라이언트(HTTPS/443)로만 접속
        │  내부망 HTTP (8000/TCP)
        ▼
[Zone D: 중앙 애플리케이션망]
  web / api / worker-default / worker-cv / beat
        │
        ├──────────────────────────────┬─────────────────────────┐
        ▼                              ▼                         ▼
[Zone E: 데이터 폐쇄망]         [Zone F: 내부 AI 망]      [허용 Egress (선택)]
  PostgreSQL (5432)              local-llm (11434)         Slack / SMTP
  Redis (6379)                   * 외부 Egress 전면 DENY   (P1 · 알림 전용 화이트리스트)
  SeaweedFS (8333)
  * 외부 인바운드·인터넷 전면 DENY
```

---

## 2. 방화벽 · 포트 매트릭스 (`[설계 예시]`)

| 출발지 | 목적지 | 프로토콜 / 포트 | 방향 | 인증/암호화 | 비고 |
|---|---|---|---|---|---|
| 사용자 브라우저 | `proxy` | `HTTPS / 443` | Inbound | TLS 1.2/1.3 + JWT/Cookie | 유일한 사용자 접점 |
| `edge-agent` | `proxy` | `HTTPS / 443` | Outbound | TLS + mTLS(운영) 또는 Rotating Edge Token | `/api/v1/edge/ingest` 전용 (`AMBIGUOUS` 시 원본 동봉, `Q29`) |
| `edge-agent` | IP CCTV / NVR | `RTSP / 554`, NVR API | Outbound | 읽기 전용 계정 (내부 VLAN) | 인터넷 미노출 |
| `worker-cv` | `object-storage` | `HTTP(S) / 8333` | 내부 | Access/Secret Key | 선업로드된 원본 재확인 조회 (`Q29`) |
| `proxy` | `web` / `api` | `HTTP / 8080, 8000` | 내부 | Docker internal network | 외부 직접 노출 금지 |
| `api` / `worker-*` | `postgres` | `TCP / 5432` | 내부 | 역할별 계정(`app_rw` / `llm_ro`) | LLM 조회는 `llm_ro`만 |
| `api` / `worker-*` / `beat` | `redis` | `TCP / 6379` | 내부 | 비밀번호(`requirepass`) | 내부망 전용 |
| `api` / `worker-*` | `object-storage` | `HTTP(S) / 8333` | 내부 | Access/Secret Key (IAM 정책) | **외부 노출 금지 · FastAPI 스트리밍 프록시(`Q30`)** |
| `api` | `local-llm` | `HTTP / 11434` | 내부 | 내부망 격리 + 토큰(옵션) | 외부 Egress `DENY` |
| `worker-default` | **`Slack` / `SMTP` (P1, `Q39`)** | `HTTPS / 443`, `SMTPS / 465` | Outbound | 환경변수 토큰/TLS | 화이트리스트 도메인만 |
| 전체 노드 | NTP 서버 (사내/지정) | `UDP / 123` | Outbound | 사내 Stratum 권장 | `captured_at` 정합성 필수 |

---

## 3. 프록시 · SSE · CORS · 보안 헤더 규칙

- **상대 URL 호출 원칙:** 브라우저는 항상 동일 출처(`/api/v1/...`)로 요청해 CORS·혼합 콘텐츠(`mixed content`)를 최소화한다. 개발/프리뷰 프록시 환경에서도 호스트 헤더·Origin 허용 목록을 환경변수로 관리한다.
- **SSE(`/api/v1/events/stream`) 전용 프록시 설정:**
  - `proxy_buffering off;` / `proxy_cache off;` / `X-Accel-Buffering: no`
  - `proxy_read_timeout 3600s;` + 서버 **heartbeat(예: 15~25초 간격 `: keepalive`)** 전송으로 LB/프록시 유휴 절단 방지
  - HTTP/1.1 이상 유지(`Connection ''`), 압축(`gzip`) 비활성화(버퍼링 방지)
- **업로드 용량 제한 (`Q36`):**
  - 일반 JSON API: **`2MB`**
  - 단일 이미지 업로드: **`20MB`**
  - 동영상·다각도 촬영 업로드(`/inspections/video`, `/custom-datasets/*`): **`200MB`**
- **기본 보안 헤더:** `Strict-Transport-Security`(TLS 443 적용 시), `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`(또는 프리뷰 필요 시 정책 조정), `Content-Security-Policy`, `Referrer-Policy: same-origin`, `Permissions-Policy`.
- **운영 Nginx 실제 적용 사항 (`infra/nginx/nginx.conf`):**
  - `server_tokens off;`, `X-Request-ID` 생성/전파, `/healthz` · `/readyz` 프록시(개발 환경 `vite.config.ts`도 동일하게 `/api`·`/healthz`·`/readyz` 프록시)
  - `/api/v1/auth/login` 속도 제한(`limit_req_zone login_rl:10m rate=10r/m`, `burst=5 nodelay`, 초과 시 `429`) — DB 5회 실패 잠금과 이중 방어
  - SSE `/api/v1/events/stream` 무버퍼링(`proxy_buffering off`, `X-Accel-Buffering: no`, `proxy_read_timeout 3600s`)
  - 영상 점검 `/api/v1/inspections/video`는 `proxy_read_timeout 900s`, 요청 버퍼링 끔. 본문 상한은 `client_max_body_size 210M`
- **Docker 운영 분리 (`docker-compose.yml` + `docker-compose.prod.yml`):** `chrislusf/seaweedfs:4.59`, `ollama:0.40.24`, `mediamtx:1.22.1` 고정 태그 사용, `migrator` 원샷(`alembic upgrade head`)과 `db-hardening`(계정별 권한) 완료 후 `api`/`worker-*` 기동.

---

## 4. 외부 통신 통제 (Zero-Egress for AI)

- **내부 소형 LLM(`Q19`):** `local-llm` 컨테이너가 속한 Docker 네트워크는 **`internal: true`**로 설정해 인터넷 라우팅을 원천 차단한다(모델 가중치는 사전 반입/볼륨 마운트).
- **데이터 반출 차단:** 외부 SaaS LLM 엔드포인트(예: 외부 AI API)로의 네트워크 호출 코드/키를 기본 구성에 포함하지 않는다.
- **허용 Egress(P1 선택):** 알림 웹훅/SMTP만 `worker-default`에서 프록시/화이트리스트를 통해 제한 허용한다.

---

## 5. 네트워크 단절 · 재연결 · NTP 동기화

1. **Edge ↔ 중앙 단절:**
   - Edge는 `edge_outbox`에 계속 저장하고 주기 헬스 ping이 실패하면 백오프 재시도한다.
   - 중앙은 `camera.heartbeat_timeout_sec`(임시: 점검 주기 × 3 `[임시 프리셋]`) 초과 시 `device_health=OFFLINE` 및 `INSPECTION_UNAVAILABLE`을 기록한다.
   - 복구 시 Edge가 `idempotency_key`와 함께 오래된 `captured_at` 순으로 재전송한다(우선 확인 후보 우선 큐 선택 가능).
2. **NTP 시각 동기화 (`Q22`):**
   - `captured_at`(UTC)과 `received_at`(UTC)의 차이(`drift = |received_at - captured_at|`)가 허용 임계(예: `30초` 단절 없음 기준 `[임시 프리셋]`)를 넘으면 운영 로그·헬스 경고(`CLOCK_SKEW_WARNING`)를 남긴다.
   - P2 실제 NVR 원본 프레임 조회 PoC에서는 NVR ↔ Edge ↔ 중앙 3자 NTP 동기화가 선행 검증 조건이다.
3. **모의 RTSP / 개발 환경 네트워크:**
   - `mock-rtsp`(`mediamtx`/FFmpeg)는 `dev` 프로필 내부망에서만 바인딩한다.
   - Arena/원격 개발 프리뷰 환경에서는 `proxy`/`web`을 `0.0.0.0`에 바인딩하되, `postgres`/`redis`/`minio`/`local-llm`은 외부 포트 미노출(`expose`만 사용)한다.
