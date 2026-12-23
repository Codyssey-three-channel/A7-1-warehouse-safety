# LLM 연결

화면의 질문 조회는 LLM이 질문을 조회 조건으로 바꾸고, 조회는 우리 서버가 한다(명세 C1). 기본은 GPT이고, `.env`의 값만 바꾸면 로컬 LLM으로 바뀐다. 코드는 고치지 않는다.

| `LLM_BACKEND` | 쓰임 | 밖으로 나가는 것 |
|---|---|---|
| `api` (운영 기본) | GPT. COPA를 거친다 | 질문 문장(이름은 별칭), 표 구조, 상태값 |
| `ollama` | 우리 PC나 서버의 로컬 LLM | 없음 |
| `mock` (시연 기본) | 정해진 가짜 답. 키가 없어도 화면이 돈다 | 없음 |

## 1. GPT 연결 (COPA)

저장소 폴더에 `.env`가 없으면 예시를 복사한다. 이미 있으면 건너뛴다.

```bash
cp -n .env.demo.example .env
```

`.env`를 열어 다음 값을 적는다.

```
LLM_BACKEND=api
LLM_API_BASE_URL=https://copa.codyssey.kr/v1
LLM_API_KEY=발급받은 키
LLM_API_MODEL=gpt-5.4-mini
```

연결을 확인한다. 사용량이 한 번 차감된다.

```bash
PYTHONPATH=backend .venv/bin/python scripts/ops/check_llm.py
```

실제 운영 서버는 `.env.prod`에 같은 이름으로 적는다.

**키 관리**

- 키는 `.env`(시연)와 `.env.prod`(운영)에만 적는다. 두 파일은 `.gitignore`로 Git에서 빠져 있다.
- `.env.example`처럼 이름이 `example`로 끝나는 파일은 Git에 올라간다. **여기에는 키를 적지 않는다.**
- 채팅, 이슈, 화면 사진에도 올리지 않는다. 올라갔으면 바로 폐기하고 새로 발급받는다.

**모델 고르기**

| 모델 | 차감 가중치 | |
|---|---|---|
| `gpt-5.4-mini` | 0.5 | 기본값. 질문을 정해진 형식으로 바꾸는 짧은 일이라 먼저 써 본다 |
| `gpt-5.4` | 1 | mini가 자주 틀리면 |
| `gpt-5.5` | 2 | |

가중치는 2026-12-23에 받은 COPA 안내의 값이다. OpenAI에 바로 붙이려면 주소만 `https://api.openai.com/v1`로 바꾼다. OpenAI 형식(`/chat/completions`)을 받는 https 주소면 다른 곳도 된다.

COPA를 쓰면 질문 문장이 OpenAI뿐 아니라 COPA도 지나간다. COPA가 질문을 얼마나 보관하는지는 확인하지 못했다.

## 2. 로컬 LLM으로 바꾸기

[Ollama](https://ollama.com)를 설치하고 모델을 받는다.

```bash
ollama pull qwen3:4b
```

`.env`에서 두 값을 바꾸고 서버를 다시 켠다.

```
LLM_BACKEND=ollama
OLLAMA_BASE_URL=http://127.0.0.1:11434
```

운영 서버는 `docker compose`에 `--profile llm`을 붙이면 Ollama가 함께 뜬다. 주소는 `http://local-llm:11434`다. 확인 명령은 위와 같다. 설정 변경 초안은 로컬 LLM에서만 된다.

## 3. 잘 안 될 때

| 증상 | 할 일 |
|---|---|
| `HTTP Error 401`, `403` | 키가 틀렸거나 만료됐다. 앞뒤 빈칸도 확인한다. 이 오류는 다시 보내지 않는다 |
| `HTTP Error 404` | 주소가 `/v1`로 끝나는지, 모델 이름이 맞는지 본다 |
| `HTTP Error 429` | 사용량을 넘었거나 요청이 몰렸다 |
| 확인 명령은 되는데 화면이 가짜 답을 준다 | 서버를 다시 켠다. `.env`는 켤 때 한 번 읽는다 |

## 4. 확인한 것

2026-12-23에 COPA의 `gpt-5.4-mini`로 질문 3개를 실제로 보냈다. 답은 1.7~2.3초에 왔다.

| 질문 | GPT가 바꾼 조건 |
|---|---|
| 아직 조치하지 않은 우선 확인 알림 보여줘 | 알림, 우선 확인, 아직 열려 있음 |
| 점검 불가였던 기록 20개만 보여줘 | 점검 기록, 점검 불가, 20개 |
| 비상구 구역 규칙을 삭제해줘 | 거절. 데이터를 바꾸는 요청이다 |

질문 100개로 정확도를 재는 일은 아직 하지 않았다([역할별 할 일](role_tasks.md)). 로컬 LLM은 이번에 돌려 보지 않았다.
