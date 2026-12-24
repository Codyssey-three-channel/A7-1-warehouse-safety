# 3D 평가 영상

시나리오마다 2~3편, 모두 16편의 CCTV 영상이다. 한 편은 2분 10초(1920×1080, 초당 8장)다. 가상 창고를 3D로 만들어 그렸고, 사람과 물건은 실물 크기의 공개 3D 자료다.

> **실제 정확도를 재는 자료가 아니다.** 합성 영상은 평가용(`test`)에 넣지 않는다([촬영 안내](q40_test_capture_guide.md)). 규칙, 알림, 화면이 줄거리대로 움직이는지 보고 시연하는 데 쓴다. 정확도는 실제로 찍은 사진으로만 잰다.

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
DEMO_VIRTUAL_VIDEOS=true ZONE_INSPECTOR=reference DETECTOR_BACKEND=yolo26 DETECTOR_WEIGHTS_PATH=models/yolo26s_best_epoch67_run87.pt \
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

`ZONE_INSPECTOR=reference`는 정돈된 처음 화면과 달라진 바닥도 함께 보는 방식이다. 기준 사진은 서버를 켤 때 자동으로 들어간다. 이것을 빼면 비상구 영상에서 상자 1개와 말통을 놓친다(3절).

**무엇을 틀면 좋은가.** 지금 학습 모델로는 비상구(`uc01`, `uc03`)와 볼 수 없음(`uc07-2`) 영상이 줄거리대로 알림까지 간다. 소화기, 말통 수량, 지정석 영상은 모델이 그 물건을 찾지 못해 줄거리대로 되지 않는다.

**확인한 결과.** 2026-12-23에 위 방법으로 6편을 2분 40초 동안 틀었다. 중앙 서버, 가상 NVR, 엣지 에이전트, 학습 모델을 모두 실제로 돌렸다.

| 영상 | 결과 |
|---|---|
| `uc01-1` 상자, `uc01-2` 손수레, `uc03-2` 말통 | 첫 감지 10초 뒤 두 번째 관측에서 **우선 확인** 알림. 물건이 없어지면 사후 처리 대기 |
| `uc01-3` 정상 | 알림 없음 |
| `uc07-1` 불이 꺼짐 | 어두운 동안 점검 불가. 밝을 때는 소화기를 찾지 못해 "소화기 없음" 헛알림 |
| `uc07-2` 가려짐 | 가려진 동안 점검 불가 |

`uc01-2`의 알림 화면:

![비상구 앞 손수레를 우선 확인으로 알린 화면](assets/eval_videos/demo_alert.jpg)

## 3. 학습 모델로 본 결과

YOLO26s 67번째 에폭(신뢰도 0.25)으로 영상마다 10초에 한 장, 13장씩 판정해 정답과 견주었다. 서버와 같은 판정 코드를 쓴다. 2026-12-23에 쟀다.

| 영상 | 탐지 모델만 | 기준 사진 비교까지 |
|---|---|---|
| `uc01-1` 상자 1개 | 3 / 13 | **13 / 13** |
| `uc01-2` 상자 실은 손수레 | 13 / 13 | 13 / 13 |
| `uc01-3` 정상 | 13 / 13 | 13 / 13 |
| `uc03-1`, `uc03-2` 말통 | 0 / 26 | **24 / 26** |
| `uc04` 소화기 2편 | 4 / 26 | 4 / 26 |
| `uc05` 말통 수량 2편 | 0 / 26 | 0 / 26 |
| `uc06-1` 상자 걸침 | 8 / 13 | 8 / 13 |
| `uc06-2` 손수레 걸침 | 3 / 13 | 3 / 13 |
| `5s-1`, `5s-3` 지정석 이탈 | 6 / 26 | 6 / 26 |
| `5s-2` 손수레 돌려놓음 | 12 / 13 | 12 / 13 |
| `uc07-1` 불이 꺼짐 (소화기 구역) | 7 / 13 | 7 / 13 |
| `uc07-2` 가려짐 | 13 / 13 | 13 / 13 |

"3 / 13"이나 "12 / 13"은 대부분 아무 일이 없는 장면이 맞은 것이다. 이탈을 알아냈다는 뜻이 아니다.

| 물건 | 찾은 비율 | |
|---|---|---|
| 사람 | 28 / 29 | |
| 상자 | 147 / 193 | |
| 소화기 | **0 / 85** | 학습 사진에 21개뿐이었다. 있는데도 없다고 보아 헛알림이 난다 |
| 손수레 | **0 / 66** | 배웠지만 이 모양의 평판 대차를 찾지 못했다 |
| 말통 | **0 / 149** | 학습 사진이 없다. 수량 구역은 점검 불가로 처리한다 |

합성 영상이라 실제 현장의 비율과 다를 수 있다. 다만 소화기, 손수레, 말통은 실제 사진을 더 모아 학습해야 한다는 신호로 본다.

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
