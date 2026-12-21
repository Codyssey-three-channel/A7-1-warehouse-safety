"""장면 폴더의 상자 정답 파일(boxes.json)을 읽고 쓴다.

탐지 모델의 추가 학습(D-08 결정 4번)에 쓰는 정답이다. 구역마다 사실을 적는 scene.json과 달리,
사진 한 장에 보이는 물건마다 상자 하나를 적는다. 좌표는 원본 사진의 화소, [x1, y1, x2, y2]다.

    {
      "format": "zonecheck-boxes/1",
      "classes": ["box", "drum", "cart", "pallet"],
      "images": {
        "after-01.jpg": {
          "status": "draft",               draft(초안) 또는 confirmed(주인이 확정)
          "drafted_by": "grounding-dino-tiny",
          "boxes": [{"cls": "box", "xyxy": [10, 20, 110, 140], "score": 0.41}]
        }
      }
    }

정답을 다는 규칙(AI 제안, 저장소 주인이 확인하지 않음)
- box는 골판지 상자다. 뚜껑 있는 플라스틱 통·바구니, 쓰레기통은 달지 않는다.
- drum은 200리터급 드럼통(플라스틱, 철제)이다. 쓰레기통, 양동이, 케그는 달지 않는다.
- cart는 손잡이 있는 평대차다. 팔레트 잭, 두 바퀴 손수레는 달지 않는다.
- pallet은 나무·플라스틱 팔레트다. 짐이 실려 있어도 팔레트 상자 하나, 짐의 상자마다 box 하나를 단다.
- 일부가 가려져도 보이는 부분이 대략 3분의 1 이상이면 보이는 부분을 감싸게 단다. 그보다 적게 보이면 달지 않는다.
- 뒤쪽 선반 위의 작은 상자도 보이면 단다.
"""

from __future__ import annotations

import json
from pathlib import Path

FORMAT = "zonecheck-boxes/1"
CLASSES = ["box", "drum", "cart", "pallet"]
FILE_NAME = "boxes.json"
PHOTO_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp"}


def photos_in(scene: Path) -> list[Path]:
    """장면 폴더의 사진. 물체 층(*.objects.png)은 사진이 아니라 뺀다."""
    return sorted(
        p for p in scene.iterdir()
        if p.suffix.lower() in PHOTO_SUFFIXES and ".objects." not in p.name
    )


def load(scene: Path) -> dict:
    path = scene / FILE_NAME
    if path.exists():
        data = json.loads(path.read_text(encoding="utf-8"))
        if data.get("format") != FORMAT:
            raise ValueError(f"{path}: 형식이 {FORMAT}이 아니다")
        return data
    return {"format": FORMAT, "classes": CLASSES, "images": {}}


def save(scene: Path, data: dict, name: str = FILE_NAME) -> None:
    text = json.dumps(data, ensure_ascii=False, indent=1) + "\n"
    tmp = scene / (name + ".tmp")
    tmp.write_bytes(text.encode("utf-8"))  # 줄끝을 LF로 둔다
    tmp.replace(scene / name)


# 모델의 예측은 정답과 따로 둔다. 주인이 초안을 고쳐 확정하면 boxes.json의 초안이 사라지므로, 같은 사진을
# 같은 채점으로 견주려면 예측을 남겨 둬야 한다. 형식은 boxes.json과 같고 status 대신 model을 적는다. ref: D-08
PRED_PREFIX = "pred."


def pred_name(model: str) -> str:
    """예측 파일 이름. 모델 이름의 '/'는 파일 이름에 쓸 수 없어 '_'로 바꾼다."""
    return PRED_PREFIX + model.replace("/", "_") + ".json"


def load_pred(scene: Path, model: str) -> dict:
    path = scene / pred_name(model)
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return {"format": FORMAT, "classes": CLASSES, "model": model, "images": {}}


def save_pred(scene: Path, data: dict) -> None:
    save(scene, data, pred_name(data["model"]))
