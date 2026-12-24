# 가상 NVR·CCTV로 하는 시연

학습한 모델(YOLO26s, 에폭 67)이 **평가 데이터의 사진**을 실제 현장과 같은 길로 받아 판정하는 시연이다.

```
평가 사진 → 가상 NVR(mediamtx, RTSP 채널 3개) → 엣지 에이전트 3개(10초마다 촬영) → 중앙 서버(학습한 모델) → 화면
```

진짜 NVR과 카메라로 바꿀 때는 엣지 에이전트의 RTSP 주소와 카메라 ID만 바꾸면 된다. 그 뒤는 같은 코드다.

## 1. 무엇이 보이나

학습에 쓰지 않은 촬영분(AI-Hub 검증 데이터) 3개를 쓴다. 사진 한 장을 5초씩 보여 주고 끝나면 처음부터 되풀이한다.

| 채널 | 촬영분 | 장면 | 기대하는 결과 |
|---|---|---|---|
| ch1 통로 | `L-211105_B03_C_UA-04_001` (112번 사진부터) | 상자를 실은 손수레가 들어와 멈춘다 | 두 번 연달아 보이면 **우선 확인** 알림 |
| ch2 손수레 자리 | `L-211211_G18_C_UA-04_008` | 손수레가 정해진 자리를 떠난다 | 세 번 연달아 벗어나면 **확인 필요** 알림 |
| ch3 상자 보관대 | `L-211028_G11_L_UC-20_004` | 상자 5개가 그대로 있다 | 정상 |

기대 결과는 **정답 라벨**을 넣었을 때의 결과다. 모델이 물건을 놓치거나 잘못 찾으면 화면도 그만큼 달라진다. 그것이 이 시연에서 볼 점이다.

- 구역은 시연용으로 정한 가상의 구역이다. 라벨에 적힌 위치를 보고 잡았고, 실제 사진 위에서 맞는지는 아직 눈으로 확인하지 않았다.
- 바닥을 잰 적이 없어 화면에 "바닥 거리 보정 안 됨"이 뜬다. 정상이다.
- 이미 연 알림이 있으면 같은 알림을 새로 만들지 않고 반복 횟수만 늘린다.

## 2. 준비물

| 준비물 | 넣는 곳 |
|---|---|
| 모델 `yolo26s_best_epoch67_run87.pt` (비공개 저장소 [`A7-1-models`](https://github.com/Codyssey-three-channel/A7-1-models)) | 저장소의 `models/` |
| 위 촬영분 3개의 사진 186장 | `data/raw/virtual_cctv/` (3절) |
| mediamtx, ffmpeg | 맥은 아래 명령. 윈도우는 `winget install Gyan.FFmpeg`와 [mediamtx 내려받기](https://github.com/bluenviron/mediamtx/releases) 뒤 PATH에 추가 |

모델과 사진은 Git에 올리지 않는다. 두 폴더 모두 Git에서 제외돼 있다. 인텔 맥은 PyTorch 2.8을 지원하지 않으므로 애플 실리콘 맥, 윈도우, 리눅스에서 돌린다.

```bash
brew install mediamtx ffmpeg
```

저장소 폴더에서, 이미 만든 가상환경에 모델 실행 도구를 더한다.

```bash
.venv/bin/python -m pip install -r backend/requirements-detector.txt
```

## 3. 사진 옮기기

사진은 학습한 PC의 데이터셋 폴더(`val/images`)에 있다. 그 PC에서 필요한 사진만 모은다.

```bash
python scripts/demo/virtual_nvr.py --photos D:/A7-1-data/runs/comparison_20261222_190140/filtered_dataset --collect virtual_cctv
```

만들어진 `virtual_cctv` 폴더를 시연할 PC의 `data/raw/` 아래로 옮긴다. AI-Hub 사진이므로 공개된 곳에 올리지 않는다. 학습한 PC에서 바로 시연하면 옮길 필요 없이 `--photos`에 데이터셋 폴더를 적는다.

## 4. 실행

터미널 3개를 쓴다. 모두 저장소 폴더에서 시작한다.

**1번: 중앙 서버**

```bash
DEMO_VIRTUAL_CCTV=true DETECTOR_BACKEND=yolo26 DETECTOR_WEIGHTS_PATH=models/yolo26s_best_epoch67_run87.pt \
FACE_BLUR_ENABLED=true DATABASE_URL=sqlite:///./data/virtual_cctv.db LOCAL_STORAGE_DIR=data/storage/virtual_cctv \
PYTHONPATH=backend .venv/bin/uvicorn app.main:app --port 8000
```

보고서에 사진을 넣는 것까지 보이려면 [얼굴 찾기 모델](face_blur_check.md#3-넣는-법)은 저장소에 들어 있으니 명령 맨 앞에 `FACE_MODEL_PATH=models/face_detection_yunet_2023mar.onnx`를 더한다.

**2번: 화면**

```bash
cd frontend && npm run dev
```

**3번: 가상 NVR과 엣지 에이전트**

```bash
.venv/bin/python scripts/demo/virtual_nvr.py --photos data/raw/virtual_cctv
```

1. http://localhost:5173 에서 **박안전**으로 로그인한다.
2. 대시보드 아래쪽 **가상 CCTV (평가 데이터)** 묶음에서 구역을 누른다. 판정 표시가 그려진 사진이 10초마다 바뀐다.
3. CCTV 원본 영상은 http://127.0.0.1:8888/ch1 (ch2, ch3)에서 본다. 이 PC 안에서만 열린다.
4. 끝낼 때는 각 터미널에서 `Ctrl+C`를 누른다.

처음부터 다시 하려면 서버를 끄고 `data/virtual_cctv.db`와 `data/storage/virtual_cctv`를 지운다.

**오래 켜 둘 때:** 사진이 1분에 많으면 100MB쯤 쌓인다(어림값). 30분 넘게 켜 두려면 1번 명령 앞에 `ROUTINE_PHOTO_RETENTION_MIN=10`을 더하고, 네 번째 터미널에서 정리 작업을 돌린다.

```bash
DATABASE_URL=sqlite:///./data/virtual_cctv.db LOCAL_STORAGE_DIR=data/storage/virtual_cctv PYTHONPATH=backend .venv/bin/python -m app.workers.worker_entry --queue default
```

## 5. 잘 안 될 때

| 증상 | 할 일 |
|---|---|
| 서버가 "학습한 모델이 필요합니다"라며 꺼진다 | 모델 파일 위치와 `requirements-detector.txt` 설치를 확인한다. 모의 탐지기로 조용히 넘어가지 않게 막아 둔 것이다 |
| `사진 0장` | 화면에 나온 이름으로 시작하는 사진이 `--photos` 폴더에 있는지 본다 |
| `대기`가 계속 늘어난다 | 1번 창에 401이 보이면 두 창의 `EDGE_API_TOKEN`이 다르고, 404가 보이면 `DEMO_VIRTUAL_CCTV=true`가 빠졌다 |
| 포트를 이미 쓰고 있다고 나온다 | 먼저 켠 가상 NVR을 끈다. 다른 프로그램이면 `--rtsp-port`, `--hls-port`를 바꾼다 |

## 6. 확인한 것과 못 한 것

- 세 촬영분의 **정답 라벨 전체**를 판정 코드에 넣어 1절의 결과가 나오는 것을 확인했다. 대표 장면은 `backend/tests/test_virtual_cctv.py`로 계속 검사한다.
- 리눅스에서 시험용 합성 사진으로 가상 NVR → 엣지 → 실제 모델 → 화면까지 이어지는 것을 확인했다.
- **실제 평가 사진으로는 아직 돌려 보지 못했다.** 개발 환경에 사진이 없다. 맥과 윈도우에서도 돌려 보지 않았다.
