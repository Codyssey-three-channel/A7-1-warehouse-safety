# 브랜치 전략 및 README 분리 운영 가이드 (`main` / `release` / `development`)

- **작성일:** `2026-12-20`
- **지금 상태 (2026-12-24):** `main`과 작업 브랜치만 쓴다. `release`와 `development`는 현장에 처음 설치할 때 아래 3절대로 만든다([컨벤션 2절](conventions.md#2-브랜치)). 아래 글의 커밋과 PR 번호는 giyeop 원본 저장소의 것이다
- **목적:** 발표·기준 스냅샷(`main`), 현장 배포(`release`), 일상 통합(`development`)의 역할을 명확히 나누고 각 브랜치의 `README.md`가 해당 독자에게 맞는 정보를 보여주도록 운영합니다.

---

## 1. 핵심 권장안 (히스토리 재작성 대신 **앞으로 분기**)

1. **`main` 이름 유지 권장 (`master`로 개명하지 않음):**
   - GitHub 기본 브랜치와 `.github/workflows/ci.yml` (`on.push.branches: [main, release, development]`)이 이미 `main`으로 구성되어 있습니다.
   - `master`로 바꾸면 PR 링크·북마크·CI 설정이 불필요하게 깨집니다.
2. **기존 머지 커밋을 강제로 재배치(`rebase` / `force-push`)하지 않음:**
   - 이미 PR `#2`~`#22`와 이슈 `#1`~`#23`이 `main`의 실제 커밋 SHA에 연결되어 있습니다.
   - `main@eb560b9`를 깔끔한 출발점으로 삼아 `development`, `release` 브랜치를 **새로 분기(forward branching)**하는 것이 가장 안전합니다.
3. **3브랜치 역할 구분:**

| 브랜치 | 역할 | 주요 독자 | 머지 대상 / 보호 규칙 | 전용 README 원본 |
|---|---|---|---|---|
| **`main`** | 검증 완료된 안정 기준선 · 대외/발표용 | 팀·평가자·외부 열람자 | `release` → `main` PR 머지(직접 push 금지, CI `3/3` 필수) | [`../README.md`](../README.md) |
| **`release`** | 현장 Tier 1 배포 준비 · 버전 안정화 · 핫픽스 | 운영자·현장 담당자·배포 담당 | `development` → `release` PR 머지, 배포 완료 후 `v1.x.y` 태그 + `main` 역머지 | [`./readme_templates/README.release.md`](./readme_templates/README.release.md) |
| **`development`** | 일상 기능 개발 · 리팩터링 · 문서/평가셋 통합 | 개발자 | `feat/*`, `fix/*`, `docs/*` → `development` PR 머지(CI `3/3` 필수) | [`./readme_templates/README.development.md`](./readme_templates/README.development.md) |

> **중요 주의 (`README.md` 머지 충돌 방지):**
> 브랜치마다 서로 다른 `README.md`를 유지하면 `development → release → main` 머지 때마다 `README.md`가 충돌합니다.
> - 해결 방법 1 (**권장**): 머지 시 **`git merge --no-ff`** 후 각 브랜치 전용 `README.md`는 `git checkout --ours README.md`로 유지(또는 `.gitattributes`에 `README.md merge=ours` 설정 후 `git config merge.ours.driver true`).
> - 해결 방법 2: 모든 브랜치가 동일한 `README.md`를 공유하고, 브랜치별 안내는 `docs/readme_templates/`로 분리.

---

## 2. 배포 · 승격 흐름

```
feat/* · fix/* · docs/*
        │  PR (CI 3/3 pass)
        ▼
   development   ──(주기적 릴리즈 컷)──►   release   ──(현장 검증 · v1.x.y 태그)──►   main
        ▲                                     │                                      │
        └──────────(핫픽스 백포트)─────────────┴──────────(태그/CHANGELOG 동기화)─────┘
```

### 커밋 경계 원칙
- 한 커밋 = 하나의 논리 목적 (`feat(backend)`, `feat(frontend)`, `feat(bench)`, `fix(ci)`, `docs,config`)
- PR 1개 = 관련 Issue 1~N개 (`Closes #N`) + GitHub Actions CI `3/3 pass` (`backend-and-migrations`, `frontend`, `secret-scan`)
- 고객 사진·PII·가중치(`.pt`/`.onnx`/`.engine`)·`.env.prod`는 모든 브랜치에 **커밋 절대 금지**

---

## 3. 로컬 터미널에서 실제 브랜치 생성 및 README 적용 절차

*(Arena 세션은 단일 고정 브랜치만 허용하므로, 아래 명령은 본인 로컬 PC 터미널에서 실행하세요.)*

```bash
# 1) 최신 main 동기화
git checkout main
git pull origin main

# 2) development 브랜치 생성 + 전용 README 적용
git checkout -b development
cp docs/readme_templates/README.development.md README.md
git add README.md
git commit -m "docs: set development branch README"
git push -u origin development

# 3) release 브랜치 생성 (main 기준) + 전용 README 적용
git checkout main
git checkout -b release
cp docs/readme_templates/README.release.md README.md
git add README.md
git commit -m "docs: set release branch README"
git push -u origin release
```

### CI 트리거 확장 (`.github/workflows/ci.yml`)
`development` / `release` 푸시에도 자동 CI가 돌도록 `.github/workflows/ci.yml` 상단이 이미 아래처럼 되어 있습니다:

```yaml
on:
  push:
    branches: [main, release, development]
  pull_request:
```

### GitHub 브랜치 보호 (2026-12-24에 켬)

규칙 파일은 [`one-review.json`](../.github/rulesets/one-review.json)이고 `Settings → Rules → Rulesets`에 켜져 있다. `release`와 `development`를 만들면 따로 설정하지 않아도 적용된다.

- 대상: `main`, `release`, `development`
- 필수 체크: `backend-and-migrations`, `frontend`, `secret-scan`
- Force push 금지, Branch deletion 금지
- `main`, `release`: PR 없이 직접 push 금지 (올린 사람이 아닌 한 명의 승인이 필요하다. [컨벤션 4절](conventions.md#4-pr과-검토))

### 기존 커밋 히스토리 분류 요약 (참고용 · 재작성 없이 매핑)

| 구간 | 대표 PR / 커밋 | 성격 |
|---|---|---|
| 초기 인수인계 | `4690162` (`01_*.md` ~ `06_*.md`) | 기획/아카이브 |
| 설계·명세 v1.2~v1.4 | PR `#2`, `#4`, `#6`, `#8` (`#1`, `#3`, `#5`, `#7`) | 문서/설계 |
| 데이터셋 파이프라인 | PR `#10` (`#9`) | 데이터/도구 |
| MVP v1.4 풀스택·하드닝 | PR `#17` (`#11`~`#16`) | 핵심 기능/보안/CI |
| Tier 1 `qwen3:4b`·스키마·골드셋·CI 복구 | PR `#22` (`#18`~`#21`, `#23`, `eb560b9`) | LLM/평가/CI |
