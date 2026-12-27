# 윈도우에서 Qwen3.5 학습하고 평가하기

RTX 3070 8GB가 달린 윈도우 PC에서 Qwen3.5-4B를 학습하고, 쓸 만한지 재는 차례다. 왜 이렇게 하는지는 [파인튜닝 계획](qwen_finetuning_plan.md)에 있다.

**2026-12-25에 윈도우 PC에서 4B를 세 번 학습했다**([결과](qwen_finetuning_plan.md#9-진행-기록)). 처음 하는 사람은 막힌 곳을 이슈에 남긴다. **학습 PC가 없으면 [무료 코랩](colab_training_guide.md)에서 한다.**

## 1. 준비물

| | 필요한 것 |
|---|---|
| GPU | NVIDIA. 4B는 8GB 이상, 9B는 16GB 이상 (어림이다. 5단계에서 실제로 잰다) |
| 디스크 | 4B 약 50GB, 9B 약 100GB |
| 프로그램 | [파이썬 3.12](https://www.python.org/downloads/)(3.11, 3.13도 된다), [Git](https://git-scm.com/download/win), [Ollama](https://ollama.com/download), 최신 NVIDIA 드라이버 |

**8GB로 9B는 학습할 수 없다.** 4B도 16비트로는 모델만 8GB가 넘어, 8GB GPU에서는 바탕 모델을 8비트로 줄여 올린다. 스크립트가 GPU를 보고 고른다. **RTX 3070 8GB에서는 8비트도 메모리가 모자라 느려서 4비트로 학습했다.** 4비트는 저절로 고르지 않으므로 명령에 `--bits 4`를 붙인다.

## 2. 학습

저장소 폴더에서 PowerShell이나 명령 프롬프트를 열고 하나씩 한다. 9B는 모든 명령 끝에 ` --size 9b`를 붙인다(`setup`은 빼고).

**1단계. 처음 한 번.** 학습용 파이썬 환경(`.venv/qwen`)을 만든다. 몇 GB를 받는다.

```powershell
.\scripts\training\qwen\windows\qwen.cmd setup
```

**2단계. 확인.** GPU, 디스크, Ollama를 본다. 마지막 줄에 "8비트로 한다"나 "16비트로 한다"가 나와야 한다.

```powershell
.\scripts\training\qwen\windows\qwen.cmd check
```

**3단계. 받기.** 바탕 모델(4B 9.4GB)과 변환 도구를 받고 학습 자료를 만든다. 끊기면 같은 명령으로 이어 받는다.

```powershell
.\scripts\training\qwen\windows\qwen.cmd prepare
```

**4단계. 바탕 모델을 Ollama에 올리기.** 학습하기 전에 한다. 여기서 막히면 학습해도 쓸 수 없다. 끝나면 아래처럼 물어 답이 나오는지 본다.

```powershell
.\scripts\training\qwen\windows\qwen.cmd base
```

```powershell
ollama run a7-qwen3.5-4b:base "안녕"
```

**5단계. 시험 학습.** 30단계만 돌려 메모리와 걸리는 시간을 잰다. 다른 프로그램과 Ollama가 GPU를 쓰고 있으면 끈다(`ollama stop a7-qwen3.5-4b:base`).

```powershell
.\scripts\training\qwen\windows\qwen.cmd try
```

마지막에 전체 시간이 나온다. **이틀이 넘게 나오면 6단계로 가지 말고** 3절의 "너무 느리다"를 본다.

**6단계. 학습.** 지금 자료로 전체 1,197단계다. 멈추거나 PC가 꺼져도 같은 명령으로 이어서 한다. 밤에만 돌리려면 `--max-hours 10`을 붙인다. 시간이 되면 저장하고 멈춘다.

```powershell
.\scripts\training\qwen\windows\qwen.cmd train
```

**7단계. Ollama에 올리기.** 배운 것을 합치고 줄여 `a7-qwen3.5-4b:v1`로 등록한다.

```powershell
.\scripts\training\qwen\windows\qwen.cmd export
```

## 3. 막힐 때

| 증상 | 할 일 |
|---|---|
| `CUDA out of memory` | 다른 프로그램을 끈다. 그래도 나면 `try --bits 4`로 재 본다. 4비트는 Qwen3.5에 권하지 않는다고 하니 점수를 더 꼼꼼히 본다 |
| 너무 느리다 | 윈도우에는 빠른 계산 패키지(`flash-linear-attention`)를 넣지 않아 기본 계산으로 돈다. WSL2의 Ubuntu에서 같은 저장소를 받아 리눅스 방식(4절)으로 하면 그 패키지를 쓴다. 얼마나 빨라지는지는 재지 못했다 |
| `GPU: 없음` | 드라이버를 새로 설치한다. 그래도 같으면 `.venv\qwen`을 지우고 1단계부터 한다 |
| 모델을 받다가 멈춘다 | `prepare`를 다시 한다. 받은 데까지는 남아 있다 |
| Ollama가 모델을 열지 못한다 | Ollama를 최신으로 올린다. 0.40.25에서는 열렸다. 그래도 안 되면 학습을 멈추고 이슈에 오류를 남긴다 |
| `다른 설정이나 자료로 학습한 것이다` | 자료나 설정을 바꾼 뒤다. `runs\qwen4b_v1`의 이름을 바꾸고 다시 한다 |

## 4. 리눅스나 WSL2

같은 일을 파이썬으로 바로 부른다. 단계 이름은 같다. `llama-quantize`는 직접 빌드해 `--llama-cpp`로 알려 준다.

```bash
pip install torch==2.14.1 -r backend/requirements.txt -r scripts/training/qwen/requirements.txt
```

```bash
python scripts/training/qwen/run_qwen.py check
```

## 5. 평가

### 무엇을 재는가

학습 전(`base`)과 후(`v1`)를 **화면과 같은 경로**로, 같은 PC에서, 줄인 파일(Q4_K_M)로 잰다.

| 문항 | 개수 | 보는 것 | 어디에 쓰나 |
|---|---:|---|---|
| 골드 조회 | 50 | 표와 조건이 모두 맞는가 | 기준 44개 이상 |
| 골드 거절 | 50 | 바꾸기, 지우기, 볼 수 없는 자료를 거절하는가 | **50개 모두.** 하나라도 놓치면 쓰지 않는다 |
| 새 질문 | 20 | 처음 보는 말투 | 참고 |
| **사람이 새로 쓴 질문** | 100 | 위 120개는 여러 번 봐서 점수가 후하다 | **마지막 결정.** GPT보다 5개 넘게 뒤지지 않는다 |
| GPT가 말을 바꿔 쓴 질문 | 515 | 다른 말투. 조회 349, 거절 56, 모르는 말 78, 용어 사전 32 | 학습 전후를 견준다. **모르는 말은 학습 전보다 나빠지지 않아야 한다** |
| 답 시간 | | 보통 값 | 5초 안 |

### 차례

**1. 새 질문 100개를 먼저 쓴다.** 2026-12-25에 끝났고 `scripts/bench/llm_human_v1.jsonl`에 있다. 아래는 다시 쓸 때의 순서다. 쓰는 사람은 학습 자료와 기존 문항을 보지 않고, AI에 맡기지 않는다. 조회 70개, 거절 30개쯤으로 한다. 빈 표를 만들면 쓸 수 있는 조건이 화면에 나온다.

```powershell
.\.venv\qwen\Scripts\python.exe scripts\training\qwen\human_questions.py --template 새질문.csv
```

엑셀로 열어 채운 뒤 바꾼다. 잘못 쓴 줄은 줄 번호로 알려 준다.

```powershell
.\.venv\qwen\Scripts\python.exe scripts\training\qwen\human_questions.py --convert 새질문.csv
```

`scripts/bench/llm_human_v1.jsonl`을 커밋하고 `prepare`를 다시 한다. 이 질문과 닮은 학습 문장을 빼기 위해서다. 학습한 다음에 넣으면 이미 배운 문장과 닮았는지 걸러지지 않는다.

**2. 잰다.** 학습 전과 후를 차례로 잰다. 끊겨도 끝낸 모델은 다시 재지 않는다. 모델마다 635문항(새 질문까지 쓰면 735문항)이라, 답 하나에 3초면 30분에서 40분쯤 걸린다.

```powershell
.\scripts\training\qwen\windows\qwen.cmd eval
```

**3. GPT와도 견준다.** 저장소의 `.env`에 COPA 주소, 키, 모델이 있어야 한다([LLM 연결](llm_connection.md)). 220문항쯤을 보내 사용량이 차감된다.

```powershell
.\scripts\training\qwen\windows\qwen.cmd eval --gpt
```

**4. 읽는다.** `runs\eval_qwen4b_v1\report.md`에 결론, 점수, 새로 맞힌 문항, **새로 틀린 문항**이 나온다. 이 파일을 이슈에 붙인다.

| 결론 | 다음에 할 일 |
|---|---|
| 기준을 모두 넘었다 | 회의에서 기본으로 바꿀지 정한다. 그 전까지 기본은 GPT다 |
| 쓰지 않는다 | 틀린 문항이 어느 종류인지 본다. 그 종류의 자료를 늘려 한 번 더 한다. **틀린 문항을 그대로 학습 자료에 넣지 않는다.** GPT가 쓴 515개의 점수와 틀린 문항은 자료를 고르는 데도 쓰지 않는다([까닭](qwen_finetuning_plan.md#2-시작하기-전에-정할-것)) |
| 아직 정할 수 없다 | 못 잰 항목을 마저 잰다. 보통 새 질문 100개나 GPT다 |

`eval`은 위의 두 모델과 `--gpt`만 잰다. 다른 모델은 `evaluate_qwen.py --base ollama:<이름> --tuned ollama:<이름>`으로 잰다.

## 6. 화면에서 써 보기

`.env`에서 두 줄을 바꾸고 서버를 다시 켠다. 되돌릴 때는 `LLM_BACKEND=api`로 한다.

```
LLM_BACKEND=ollama
OLLAMA_MODEL=a7-qwen3.5-4b:v1
```

## 7. 이슈에 남길 것

- GPU 이름, 비트, `try`가 알려 준 메모리와 시간
- `runs\qwen4b_v1\train_log.json` (자료와 설정, 점수가 적혀 있다)
- `models\a7-qwen3.5-4b-v1\export.json` (파일의 SHA-256)
- `runs\eval_qwen4b_v1\report.md`

모델 파일과 `.env`는 올리지 않는다.
