# 3D 평가 영상

시나리오마다 2~3편, 모두 16편의 CCTV 영상이다. 한 편은 2분 10초(1920×1080, 초당 8장)다. 가상 창고를 3D로 만들어 그렸고, 사람과 물건은 실물 크기의 공개 3D 자료다.

> **실제 정확도를 재는 자료가 아니다.** 합성 영상은 평가용(`test`)에 넣지 않는다([촬영 안내](q40_test_capture_guide.md)). 규칙, 알림, 화면이 줄거리대로 움직이는지 보고 시연하는 데 쓴다. 모델 비교에는 이 영상이 아니라 [합성 평가 사진](synthetic_data_guide.md#구역-판정을-재는-사진)을 쓴다.

**기본 시연도 이 영상을 쓴다.** 대시보드의 카메라 3대가 영상을 틀고, 시나리오 버튼이 사건 장면을 판정한다([시연 순서](demo_runbook.md#3-시연-순서-uc-01--uc-11-라이브-워크스루)). 장면을 바꾸려면 `scripts/demo/build_demo_scenes.py`의 초를 고치고 다시 돌린다.

## 1. 영상 목록

| 파일 | 시나리오 | 줄거리 | 규칙대로면 |
|---|---|---|---|
| [`uc01-1_exit_box`](assets/eval_videos/uc01-1_exit_box.mp4) | UC-01 비상구 막힘 | 비상구 앞에 상자를 놓고 간다 | 우선 확인 |
| [`uc01-2_exit_cart`](assets/eval_videos/uc01-2_exit_cart.mp4) | | 상자를 실은 손수레를 비상구 앞에 세운다 | 우선 확인 |
| [`uc01-3_exit_normal`](assets/eval_videos/uc01-3_exit_normal.mp4) | | 정상. 금지 구역 밖에 놓고, 사람만 지나간다 | 알림 없음 |
| [`uc03-1_hazmat_left`](assets/eval_videos/uc03-1_hazmat_left.mp4) | UC-03 금지 구역의 위험물 | 비상구 앞에 말통을 놓고 간다 | 우선 확인 |
| [`uc03-2_hazmat_cleared`](assets/eval_videos/uc03-2_hazmat_cleared.mp4) | | 말통을 놓았다가 다른 사람이 치운다 | 우선 확인 → 사후 처리 대기 |
| [`uc04-1_ext_both_gone`](assets/eval_videos/uc04-1_ext_both_gone.mp4) | UC-04 소화기 부재 | 소화기 2개를 차례로 가져간다 | 주의 → 우선 확인 |
| [`uc04-2_ext_returned`](assets/eval_videos/uc04-2_ext_returned.mp4) | | 1개를 가져갔다가 돌려놓는다 (밤) | 주의 → 정상 |
| [`uc05-1_cans_empty`](assets/eval_videos/uc05-1_cans_empty.mp4) | UC-05 말통 수량 | 3개가 0개까지 줄어든다 | 확인 필요 → 우선 확인 |
| [`uc05-2_cans_refilled`](assets/eval_videos/uc05-2_cans_refilled.mp4) | | 1개를 가져갔다가 채워 놓는다 | 확인 필요 → 정상 |
| [`uc06-1_box_straddle`](assets/eval_videos/uc06-1_box_straddle.mp4) | UC-06 경계 걸침 | 상자를 선에 걸쳐 놓았다가 안으로 옮긴다 | 주의 → 정상 |
| [`uc06-2_cart_straddle`](assets/eval_videos/uc06-2_cart_straddle.mp4) | | 손수레를 선에 걸쳐 세운다 | 주의 |
| [`5s-1_cart_left_out`](assets/eval_videos/5s-1_cart_left_out.mp4) | 3정5S 지정석 이탈 | 손수레를 꺼내 통로에 세워 둔다 | 확인 필요 |
| [`5s-2_cart_returned`](assets/eval_videos/5s-2_cart_returned.mp4) | | 손수레를 가져갔다가 돌려놓는다 | 알림 없음 (잠깐 비움) |
| [`5s-3_box_moved_out`](assets/eval_videos/5s-3_box_moved_out.mp4) | | 상자를 지정석 밖 통로로 옮긴다 | 확인 필요 |
| [`uc07-1_blackout`](assets/eval_videos/uc07-1_blackout.mp4) | UC-07 볼 수 없음 | 불이 꺼졌다가 다시 켜진다 | 어두운 동안 점검 불가 |
| [`uc07-2_lens_covered`](assets/eval_videos/uc07-2_lens_covered.mp4) | | 카메라 앞이 가려진다 | 가려진 동안 점검 불가 |

사진을 누르면 영상이 열린다.

| | | |
|---|---|---|
| [![비상구 앞에 상자를 놓음](assets/eval_videos/uc01-1_exit_box.jpg)](assets/eval_videos/uc01-1_exit_box.mp4)<br>비상구 앞에 상자를 놓음 | [![비상구 앞에 손수레를 세움](assets/eval_videos/uc01-2_exit_cart.jpg)](assets/eval_videos/uc01-2_exit_cart.mp4)<br>비상구 앞에 손수레를 세움 | [![정상](assets/eval_videos/uc01-3_exit_normal.jpg)](assets/eval_videos/uc01-3_exit_normal.mp4)<br>정상 |
| [![비상구 앞에 말통](assets/eval_videos/uc03-1_hazmat_left.jpg)](assets/eval_videos/uc03-1_hazmat_left.mp4)<br>비상구 앞에 말통 | [![말통을 놓았다가 치움](assets/eval_videos/uc03-2_hazmat_cleared.jpg)](assets/eval_videos/uc03-2_hazmat_cleared.mp4)<br>말통을 놓았다가 치움 | [![소화기가 하나씩 사라짐](assets/eval_videos/uc04-1_ext_both_gone.jpg)](assets/eval_videos/uc04-1_ext_both_gone.mp4)<br>소화기가 하나씩 사라짐 |
| [![소화기를 돌려놓음 (밤)](assets/eval_videos/uc04-2_ext_returned.jpg)](assets/eval_videos/uc04-2_ext_returned.mp4)<br>소화기를 돌려놓음 (밤) | [![말통이 줄어듦](assets/eval_videos/uc05-1_cans_empty.jpg)](assets/eval_videos/uc05-1_cans_empty.mp4)<br>말통이 줄어듦 | [![말통을 다시 채움](assets/eval_videos/uc05-2_cans_refilled.jpg)](assets/eval_videos/uc05-2_cans_refilled.mp4)<br>말통을 다시 채움 |
| [![상자가 선에 걸침](assets/eval_videos/uc06-1_box_straddle.jpg)](assets/eval_videos/uc06-1_box_straddle.mp4)<br>상자가 선에 걸침 | [![손수레가 선에 걸침](assets/eval_videos/uc06-2_cart_straddle.jpg)](assets/eval_videos/uc06-2_cart_straddle.mp4)<br>손수레가 선에 걸침 | [![손수레를 통로에 둠](assets/eval_videos/5s-1_cart_left_out.jpg)](assets/eval_videos/5s-1_cart_left_out.mp4)<br>손수레를 통로에 둠 |
| [![손수레를 돌려놓음](assets/eval_videos/5s-2_cart_returned.jpg)](assets/eval_videos/5s-2_cart_returned.mp4)<br>손수레를 돌려놓음 | [![상자를 통로로 옮김](assets/eval_videos/5s-3_box_moved_out.jpg)](assets/eval_videos/5s-3_box_moved_out.mp4)<br>상자를 통로로 옮김 | [![불이 꺼짐](assets/eval_videos/uc07-1_blackout.jpg)](assets/eval_videos/uc07-1_blackout.mp4)<br>불이 꺼짐 |
| [![카메라가 가려짐](assets/eval_videos/uc07-2_lens_covered.jpg)](assets/eval_videos/uc07-2_lens_covered.mp4)<br>카메라가 가려짐 |   |   |

뺀 시나리오: UC-02 사람 진입은 하지 않기로 했다(B1). UC-08 카메라 장애는 영상을 끄면 되고, UC-09~11은 화면에서 누르는 기능이라 영상이 필요 없다.

영상마다 같은 이름의 `.json`이 있다. 사건 시각, 구역 좌표, 규칙, 1초마다의 물건 위치(정답)가 들어 있다.

## 2. 가상 CCTV로 틀기

준비물은 [가상 CCTV 시연](virtual_cctv.md#2-준비물)에서 평가 사진만 빼면 된다. 영상은 저장소의 `docs/assets/eval_videos/`에 있어 따로 받지 않는다(16편, 약 80MB).

**1번: 중앙 서버**

```bash
DEMO_VIRTUAL_VIDEOS=true ZONE_INSPECTOR=reference DETECTOR_BACKEND=rfdetr DETECTOR_WEIGHTS_PATH=models/rfdetr_small_best_2026-12-29.pth \
FACE_BLUR_ENABLED=true DATABASE_URL=sqlite:///./data/virtual_videos.db LOCAL_STORAGE_DIR=data/storage/virtual_videos \
PYTHONPATH=backend .venv/bin/uvicorn app.main:app --port 8000
```

보고서에 사진을 넣는 것까지 보이려면 [얼굴 찾기 모델](face_blur_check.md#3-넣는-법)은 저장소에 들어 있으니 명령 맨 앞에 `FACE_MODEL_PATH=models/face_detection_yunet_2023mar.onnx`를 더한다.

질문 조회까지 시연하려면 먼저 `.env`에 LLM 주소와 키를 적는다([LLM 연결](llm_connection.md)). 위 명령은 저장소 폴더의 `.env`를 함께 읽는다.

**2번: 화면**

```bash
cd frontend && npm run dev
```

**3번: 가상 NVR.** `--only`에 볼 시나리오를 적는다. 빼면 16편을 한꺼번에 틀어 PC가 느려질 수 있다.

```bash
.venv/bin/python scripts/demo/virtual_nvr.py --videos docs/assets/eval_videos --only uc01-1,uc01-2,uc03-2,uc07-2
```

http://localhost:5173 에서 **박안전**으로 로그인하고 **가상 CCTV (3D 평가 영상)** 묶음을 연다. 원본 영상은 http://127.0.0.1:8888/uc01-1 처럼 채널 이름으로 본다. 영상은 끝나면 처음부터 되풀이한다.

2분 안에 알림까지 보려고 실제 현장보다 짧은 간격을 쓴다: 10초마다 점검, 이탈 20초, 수량 부족 20초(현장은 30분).

`ZONE_INSPECTOR=reference`는 정돈된 처음 화면과 달라진 바닥도 함께 보는 방식이다. 기준 사진은 서버를 켤 때 자동으로 들어간다. RF-DETR로는 이것을 빼도 결과가 같았다(3절). 모델이 배우지 않은 물건이 놓였을 때를 위해 켜 둔다.

**무엇을 틀면 좋은가.** RF-DETR로는 비상구(`uc01`, `uc03`), 소화기(`uc04`), 말통 수량(`uc05`), 손수레(`5s-1`, `uc06-2`), 볼 수 없음(`uc07-2`) 영상이 줄거리대로 알림까지 간다. **자재 자리(`5s-3`, `uc06-1`)와 `5s-2`는 틀지 않는다.** 선반의 상자나 선반 때문에 헛알림이 난다(6절).

**확인한 결과.** 2026-12-23에 YOLO26s로, 위 방법으로 6편을 2분 40초 동안 틀었다. 중앙 서버, 가상 NVR, 엣지 에이전트, 학습 모델을 모두 실제로 돌렸다.

| 영상 | 결과 |
|---|---|
| `uc01-1` 상자, `uc01-2` 손수레, `uc03-2` 말통 | 첫 감지 10초 뒤 두 번째 관측에서 **우선 확인** 알림. 물건이 없어지면 사후 처리 대기 |
| `uc01-3` 정상 | 알림 없음 |
| `uc07-1` 불이 꺼짐 | 어두운 동안 점검 불가. 밝을 때는 소화기를 찾지 못해 "소화기 없음" 헛알림 |
| `uc07-2` 가려짐 | 가려진 동안 점검 불가 |

`uc01-2`의 알림 화면:

![비상구 앞 손수레를 우선 확인으로 알린 화면](assets/eval_videos/demo_alert.jpg)

## 3. 학습 모델로 본 결과

영상마다 10초에 한 장, 13장씩 판정해 정답과 견주었다. 서버와 같은 판정 코드를 쓴다. 2026-12-30에 두 모델을 같은 코드로 쟀다. 표는 정답과 판정이 같은 장수다.

| 영상 | RF-DETR (지금 쓰는 모델) | YOLO26s (전에 쓰던 모델) | YOLO26s + 기준 사진 비교 |
|---|---|---|---|
| `uc01-1` 상자 1개 | 12 / 13 | 3 / 13 | 13 / 13 |
| `uc01-2` 상자 실은 손수레 | 13 / 13 | 13 / 13 | 13 / 13 |
| `uc01-3` 정상 | 13 / 13 | 13 / 13 | 13 / 13 |
| `uc03-1`, `uc03-2` 말통 | 24 / 26 | 0 / 26 | 24 / 26 |
| `uc04` 소화기 2편 | 23 / 26 | 4 / 26 | 4 / 26 |
| `uc05` 말통 수량 2편 | 23 / 26 | 0 / 26 | 0 / 26 |
| `uc06-1` 상자 걸침 | **0 / 13** | 8 / 13 | 8 / 13 |
| `uc06-2` 손수레 걸침 | 7 / 13 | 3 / 13 | 3 / 13 |
| `5s-1`, `5s-3` 지정석 이탈 | 23 / 26 | 6 / 26 | 6 / 26 |
| `5s-2` 손수레 돌려놓음 | **3 / 13** | 12 / 13 | 12 / 13 |
| `uc07-1` 불이 꺼짐 (소화기 구역) | 13 / 13 | 7 / 13 | 7 / 13 |
| `uc07-2` 가려짐 | 13 / 13 | 13 / 13 | 13 / 13 |

RF-DETR은 기준 사진 비교를 더해도 결과가 같다. `uc06-1`과 `5s-2`에서 RF-DETR이 낮은 까닭은 [6절](#6-하루치-기록으로-헛알림과-늦은-알림-세기)에 있다. YOLO26s의 "3 / 13"이나 "12 / 13"은 대부분 아무 일이 없는 장면이 맞은 것이다. 이탈을 알아냈다는 뜻이 아니다.

| 물건 | RF-DETR이 찾은 비율 | YOLO26s가 찾은 비율 |
|---|---|---|
| 사람 | 28 / 29 | 28 / 29 |
| 상자 | 179 / 193 | 147 / 193 |
| 소화기 | 80 / 85 | 0 / 85 |
| 손수레 | 54 / 66 | 0 / 66 |
| 말통 | 143 / 149 | 0 / 149 |

> **RF-DETR의 점수는 후하다.** 소화기, 말통, 상자는 RF-DETR이 배운 합성 사진과 같은 3D 물건이다. 이 표로 두 모델의 우열이나 현장의 정확도를 말하지 않는다. 실제 사진의 비교는 [RF-DETR 비교](rfdetr_comparison.md)와 [이슈 44](https://github.com/Codyssey-three-channel/A7-1-warehouse-safety/issues/44)에 있다.

**이 영상으로 찾아 고친 것.** 카메라가 가까운 물건에 가려져도 은은한 명암과 화면 속 시각 때문에 "볼 수 있는 화면"으로 보고 정상이라고 판정했다. 세부 무늬가 거의 없으면 점검 불가로 보게 고쳤다. 실제 사진 231장 중 잘못 걸린 것은 없다.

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

기준 사진(`backend/app/virtual_refs/`)도 새 영상의 첫 화면으로 바꾼다. 확인이 끝나면 `docs/assets/eval_videos/`에 옮긴다.

## 5. 자료의 출처

| 자료 | 쓰임 | 라이선스 |
|---|---|---|
| [Poly Haven](https://polyhaven.com) | 소화기, 말통, 상자, 선반, 셔터, 사다리, 벽·바닥 질감 | CC0 |
| [Microsoft Rocketbox](https://github.com/microsoft/Microsoft-Rocketbox) | 작업자 3명과 걷기·앉기 동작 | MIT |

평판 대차, 비상구, 표지, 바닥 선은 `stage.py`에서 직접 만들었다. 실제 사람이나 실제 현장은 나오지 않는다.

## 6. 하루치 기록으로 헛알림과 늦은 알림 세기

실제 카메라의 기록이 쌓이기 전까지, 이 영상 16편을 하루치 기록으로 삼아 센다([이슈 39](https://github.com/Codyssey-three-channel/A7-1-warehouse-safety/issues/39)). 하루는 00:00부터 23:59까지(한국 시각)다. 2026-12-25에 처음 쟀고, 모델을 바꾸며 2026-12-30에 다시 쟀다.

> **현장의 알림 수가 아니다.** 만든 영상이고, 사건 앞뒤로 똑같은 화면이 이어진다. 세는 방법과 규칙을 확인하는 표이며, 이 표로 알림 기준의 값을 확정하지 않는다.

**하루를 만든 방법**

- 카메라 16대가 30초마다 한 장씩, 하루 2,880장씩 찍는다.
- 사건은 카메라마다 하루 한 번이다. 08:00부터 40분 간격으로 시작하고, 끝난 뒤 마지막 화면이 40분 이어진다.
- 규칙은 현장과 같은 값이다: 중요 구역은 2번 이어서 보이면 알림, 일반 구역은 1분 이어지면(3번) 알림, 중요하지 않은 구역의 물건이 모자라면 30분 뒤 알림. 소화기 자리는 중요 구역이라 모자라도 1분에 알린다. 2절의 시연용 짧은 간격을 쓰지 않는다.
- 판정과 재알림은 서버의 코드다. 아무도 "확인"을 누르지 않는 것으로 했다.
- 물건의 정답 위치를 넣어 돌린 하루에서 나온 알림 14건을 "나와야 할 알림"으로 삼았다. 

**결과** (2026-12-30, 두 모델을 같은 서버 코드로 쟀다)

| | 나와야 할 알림 | 맞음 | 놓침 | 헛알림 | 재알림·상급자 알림 |
|---|---|---|---|---|---|
| **RF-DETR** (신뢰도 0.50, 지금 쓰는 모델) | 14 | **12** | **2** | **3** | 52 |
| YOLO26s (신뢰도 0.25, 전에 쓰던 모델) | 14 | 2 | 12 | 6 | 1,024 |
| YOLO26s, 기준 사진 비교까지 | 14 | 5 | 9 | 6 | 1,042 |
| 정답 위치 (규칙만) | 14 | 13 | 1 | 1 | 44 |

RF-DETR은 기준 사진 비교를 더해도 결과가 같다. 정답 위치의 1건은 `uc06-2`다. 이 영상은 손수레가 없는 채로 시작해서, 2026-12-25 뒤에 생긴 "30분 넘게 없으면 알림" 규칙이 먼저 알린다. 그래서 그 뒤의 걸침을 새로 알리지 않는다.

RF-DETR이 틀린 것과 늦은 것은 이렇다.

| 영상 | 나와야 할 알림 | RF-DETR | 까닭 |
|---|---|---|---|
| `5s-3` 상자 이탈 | 09:21:30 | 놓침, 헛알림 1 (00:01:00) | **선반 위의 상자를 "자리를 벗어난 상자"로 셌다.** 상자를 찾은 것은 맞다 |
| `uc06-1` 상자 걸침 | 16:01:30 | 놓침, 헛알림 1 (00:01:00) | 위와 같다 |
| `5s-2` 손수레 돌려놓음 | 없음 | 헛알림 1 (08:41:30) | 왼쪽 철제 선반을 손수레로 봤다(신뢰도 0.51~0.67) |
| `uc01-1` 상자, `uc03-1` 말통, `uc06-2` 손수레 걸침 | 10:01:00, 12:01:00, 16:41:30 | 맞음, 30초 늦음 | |

나머지는 모두 제때 맞혔다. 소화기 3건과 말통 수량 2건도 맞혔다. YOLO26s는 이 5건을 모두 놓쳤다.

**읽는 법**

- **선반의 상자는 모델이 아니라 구역 설정의 문제다.** 지정석은 화면 안의 같은 물건이 모두 그 자리에 있어야 한다고 본다. 같은 물건을 두는 선반이 화면에 보이면 그 선반도 구역으로 그려야 한다.
- **RF-DETR의 12건은 후한 점수다.** 이 영상의 소화기, 말통, 상자는 RF-DETR이 배운 합성 사진과 **같은 3D 물건**이다(`plan.py`의 `korean_fire_extinguisher_01`, `plastic_jerrycan`, `cardboard_box_01`). YOLO26s는 그 사진으로 배우지 않았다. 그래서 이 표로 두 모델의 우열이나 현장의 정확도를 말할 수 없다. 시연 영상이 줄거리대로 돌아가는지 보는 표다.
- **헛알림 1건이 하루에 재알림 수백 번이 될 수 있다.** "우선 확인"은 확인할 때까지 5분마다 다시 알리고 상급자에게도 알리기 때문이다. YOLO26s는 소화기를 찾지 못해 "소화기 없음" 3건이 하루 종일 켜져 있었고, 그것만으로 1,005번이었다.
- 규칙 때문에 걸리는 시간은 따로 있다. 이탈·걸침과 소화기 부족은 문제가 생긴 뒤 34~71초, 말통 부족은 약 30분, 가려진 화면은 약 10분 뒤에 알린다.

**다시 재기.** CPU 4개로 RF-DETR은 25분쯤 걸린다. 처음 한 번만 모델로 사진을 본다. 본 것은 `seen.json`에 남아 다음부터 다시 쓴다. 모델을 바꿨으면 그 파일을 지운다.

```bash
DETECTOR_WEIGHTS_PATH=models/rfdetr_small_best_2026-12-29.pth .venv/bin/python scripts/demo/demo_day.py docs/assets/eval_videos --out data/demo_day
```

`data/demo_day/`에 영상별 결과(`day.json`)와 알림 목록(`alerts.csv`)이 생긴다. 실제 카메라를 연결하면 그다음 날 00:00부터 첫 하루치가 쌓이고, 그때 이 표를 실제 기록으로 다시 만든다.

## 7. 하루 시나리오 영상 (이슈 39)

> **아직 한 번도 그리거나 실행해 보지 않았다(2026-12-29).** 영상과 정답 JSON은 저장소에 없다. 아래 명령은 처음 돌릴 때 확인이 필요하다.

구역마다 08:00~20:00 하루를 한 편으로 만든다. 카메라 구도, 인물, 동선은 16편과 같다. 줄거리는 `day_scenes.py`, 시간표와 기대 알림은 `day_plan.py`에 있다.

| 영상 | 카메라 | 사건 (정상 통행, 가려짐 15분, 정전 3분은 모두에 있다) |
|---|---|---|
| `day-exit` | 비상구 | 잠깐 놓음, 상자를 두고 감, 치움 |
| `day-extinguisher` | 소화기·말통 | 잠깐 듦, 1개 → 0개, 채움 |
| `day-jerrycan` | 소화기·말통 | 잠깐 듦, 2개 → 0개, 보충 |
| `day-cart` | 지정석 | 잠깐 뺌, 통로에 둠, 돌려놓음 |
| `day-boxes` | 지정석 | 잠깐 뺌, 통로에 둠, 돌려놓음 |

수량 감소·보충은 수량을 세는 두 구역에만 있다.

**시간 압축.** 움직임이 있는 구간은 1배속, 화면이 그대로인 구간은 6~8초로 줄인다. 화면 시각은 시나리오 시각이고 줄인 구간에는 `>> x600`처럼 배속이 붙는다. JSON의 `timeline`이 영상 초와 시각의 대응이다. `events`에는 `clock`, `expect_alert`, `alert_at`이, `expected_alerts`에는 알림 시각(`clock`, `at_sec`)과 등급이 있다.

4절의 준비를 마친 뒤:

```bash
.venv-render/bin/python scripts/demo/render3d/render.py --assets data/raw/render_assets --out data/raw/day_videos --scene day --check    # 그리지 않고 길이와 기대 알림
.venv-render/bin/python scripts/demo/render3d/render.py --assets data/raw/render_assets --out data/raw/day_videos --scene day-exit --draft --stills 5,30   # 화면 확인
.venv-render/bin/python scripts/demo/render3d/render.py --assets data/raw/render_assets --out data/raw/day_videos --scene day             # 전부
.venv/bin/python -m pytest scripts/demo/render3d/test_day_plan.py
```

**한계**

- 서버에 넣을 때는 영상을 그대로 틀면 안 된다. 줄인 구간에서는 30초 간격이 맞지 않는다. 시각 08:00부터 30초마다 `timeline`으로 영상 초를 구해 그 화면과 시각(`captured_at`)을 보낸다. 이렇게 넣는 도구는 아직 없다. `demo_day.py`, `virtual_nvr.py`, `score_model.py`는 이 영상에 맞지 않는다.
- 기대 알림은 구역 하나를 30초마다 점검하고 아무도 확인하지 않는다고 본 값이다. 사건 시각은 줄거리의 시각이라 `alert_tolerance_sec`(30초)만큼 어긋날 수 있다. 재알림은 적지 않는다. 같은 카메라의 다른 구역이 내는 알림도 적지 않는다(예: `day-jerrycan`이 가려지면 소화기 구역은 알림이 난다).
- 조명은 모두 저녁(`evening`)이다. 낮 조명의 높은 창은 정전에도 밝다.
- 결과는 16편과 다른 폴더에 둔다. 섞으면 `judge_truth.py --write-catalog`가 하루 영상까지 시연 구역으로 등록한다.
- 가려짐은 렌즈 전체가 막힌 경우만 있다. 합성 영상이라 실제 정확도를 재는 자료가 아니다.
