# 3D 평가 영상

시나리오마다 2~3편, 모두 16편의 CCTV 영상이다. 한 편은 2분 10초(1920×1080, 초당 8장)다. 가상 창고를 3D로 만들어 그렸고, 사람과 물건은 실물 크기의 공개 3D 자료다.

> **실제 정확도를 재는 자료가 아니다.** 합성 영상은 평가용(`test`)에 넣지 않는다([촬영 안내](q40_test_capture_guide.md)). 규칙, 알림, 화면이 줄거리대로 움직이는지 보고 시연하는 데 쓴다. 정확도는 실제로 찍은 사진으로만 잰다.

## 1. 영상 목록

| 파일 | 시나리오 | 줄거리 | 규칙대로면 |
|---|---|---|---|
| `uc01-1_exit_box` | UC-01 비상구 막힘 | 비상구 앞에 상자를 놓고 간다 | 우선 확인 |
| `uc01-2_exit_cart` | | 상자를 실은 손수레를 비상구 앞에 세운다 | 우선 확인 |
| `uc01-3_exit_normal` | | 정상. 금지 구역 밖에 놓고, 사람만 지나간다 | 알림 없음 |
| `uc03-1_hazmat_left` | UC-03 금지 구역의 위험물 | 비상구 앞에 말통을 놓고 간다 | 우선 확인 |
| `uc03-2_hazmat_cleared` | | 말통을 놓았다가 다른 사람이 치운다 | 우선 확인 → 사후 처리 대기 |
| `uc04-1_ext_both_gone` | UC-04 소화기 부재 | 소화기 2개를 차례로 가져간다 | 주의 → 우선 확인 |
| `uc04-2_ext_returned` | | 1개를 가져갔다가 돌려놓는다 (밤) | 주의 → 정상 |
| `uc05-1_cans_empty` | UC-05 말통 수량 | 3개가 0개까지 줄어든다 | 확인 필요 → 우선 확인 |
| `uc05-2_cans_refilled` | | 1개를 가져갔다가 채워 놓는다 | 확인 필요 → 정상 |
| `uc06-1_box_straddle` | UC-06 경계 걸침 | 상자를 선에 걸쳐 놓았다가 안으로 옮긴다 | 주의 → 정상 |
| `uc06-2_cart_straddle` | | 손수레를 선에 걸쳐 세운다 | 주의 |
| `5s-1_cart_left_out` | 3정5S 지정석 이탈 | 손수레를 꺼내 통로에 세워 둔다 | 확인 필요 |
| `5s-2_cart_returned` | | 손수레를 가져갔다가 돌려놓는다 | 알림 없음 (잠깐 비움) |
| `5s-3_box_moved_out` | | 상자를 지정석 밖 통로로 옮긴다 | 확인 필요 |
| `uc07-1_blackout` | UC-07 볼 수 없음 | 불이 꺼졌다가 다시 켜진다 | 어두운 동안 점검 불가 |
| `uc07-2_lens_covered` | | 카메라 앞이 가려진다 | 가려진 동안 점검 불가 |

뺀 시나리오: UC-02 사람 진입은 하지 않기로 했다(B1). UC-08 카메라 장애는 영상을 끄면 되고, UC-09~11은 화면에서 누르는 기능이라 영상이 필요 없다.

영상마다 같은 이름의 `.json`이 있다. 사건 시각, 구역 좌표, 규칙, 1초마다의 물건 위치(정답)가 들어 있다.

## 2. 가상 CCTV로 틀기

준비물은 [가상 CCTV 시연](virtual_cctv.md#2-준비물)과 같고, 사진 대신 영상을 쓴다. 영상은 크기 때문에 Git에 올리지 않는다. `data/raw/eval_videos/`에 둔다.

**1번: 중앙 서버**

```bash
DEMO_VIRTUAL_VIDEOS=true DETECTOR_BACKEND=yolo26 DETECTOR_WEIGHTS_PATH=models/yolo26s_best_epoch67_run87.pt \
FACE_BLUR_ENABLED=true DATABASE_URL=sqlite:///./data/virtual_videos.db LOCAL_STORAGE_DIR=data/storage/virtual_videos \
PYTHONPATH=backend .venv/bin/uvicorn app.main:app --port 8000
```

**2번: 화면**

```bash
cd frontend && npm run dev
```

**3번: 가상 NVR.** `--only`에 볼 시나리오를 적는다. 빼면 16편을 한꺼번에 틀어 PC가 느려질 수 있다.

```bash
.venv/bin/python scripts/demo/virtual_nvr.py --videos data/raw/eval_videos --only 5s-3,uc06-1,uc07-1
```

http://localhost:5173 에서 **박안전**으로 로그인하고 **가상 CCTV (3D 평가 영상)** 묶음을 연다. 원본 영상은 http://127.0.0.1:8888/5s-3 처럼 채널 이름으로 본다. 영상은 끝나면 처음부터 되풀이한다.

2분 안에 알림까지 보려고 실제 현장보다 짧은 간격을 쓴다: 10초마다 점검, 이탈 20초, 수량 부족 20초(현장은 30분).

## 3. 학습 모델로 본 결과

아직 재지 않았다. 영상을 다 그린 뒤 `scripts/demo/render3d/score_model.py`로 잰다.

## 4. 다시 만들기

GPU 없이 CPU로 그린다. CPU 4개로 전체에 몇 시간이 걸린다. 멈춰 있는 화면은 한 번만 그리고, 사람이 움직이는 동안은 그 부분만 다시 그려 합친다. 중간에 끊겨도 이어서 그린다.

```bash
python3.13 -m venv .venv-render && .venv-render/bin/pip install bpy==5.3.1 opencv-python-headless
```

```bash
python scripts/demo/render3d/fetch_assets.py data/raw/render_assets
```

```bash
.venv-render/bin/python scripts/demo/render3d/render.py --assets data/raw/render_assets --out data/raw/eval_videos --scene all
```

한글 표지에 쓰는 글꼴은 `--font`로 정한다(기본값은 리눅스의 나눔고딕). `--check`는 그리지 않고 줄거리만, `--draft --stills 30,60`은 그 시각의 화면만 빠르게 확인한다.

줄거리(`scenes.py`)나 카메라, 구역(`stage.py`)을 바꿨으면 판정이 의도대로인지 보고 서버의 구역 목록도 새로 만든다.

```bash
PYTHONPATH=backend .venv/bin/python scripts/demo/render3d/judge_truth.py data/raw/eval_videos --write-catalog
```

## 5. 자료의 출처

| 자료 | 쓰임 | 라이선스 |
|---|---|---|
| [Poly Haven](https://polyhaven.com) | 소화기, 말통, 상자, 선반, 셔터, 사다리, 벽·바닥 질감 | CC0 |
| [Microsoft Rocketbox](https://github.com/microsoft/Microsoft-Rocketbox) | 작업자 3명과 걷기·앉기 동작 | MIT |

평판 대차, 비상구, 표지, 바닥 선은 `stage.py`에서 직접 만들었다. 실제 사람이나 실제 현장은 나오지 않는다.
