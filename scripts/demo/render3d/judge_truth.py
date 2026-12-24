#!/usr/bin/env python3
"""영상의 정답 위치를 실제 규칙 판정에 넣어, 줄거리대로 판정이 나오는지 표로 보인다 (모델은 쓰지 않는다).

  python scripts/demo/render3d/judge_truth.py <영상 폴더>                 판정 표
  python scripts/demo/render3d/judge_truth.py <영상 폴더> --write-catalog  시연 서버가 쓰는 구역 목록까지 새로 만든다
"""
# 참고한 원본 (표: docs/code_origins.md)
# - 세 저장소를 합치면서 새로 만들었다.
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "backend"))
from app.services.geometry import compute_homography  # noqa: E402
from app.services.zone_inspector import ZoneSpec, judge  # noqa: E402


def zone_spec(truth: dict) -> ZoneSpec:
    size, rule = truth["zone_size_cm"], truth["rule"]
    w, h = size["width_cm"], size["height_cm"]
    poly = [tuple(p) for p in truth["zone_polygon"]]
    return ZoneSpec(
        rule_type=rule["rule_type"], polygon=poly, target_classes=rule["target_classes_json"],
        homography=compute_homography(poly, w, h)[0],
        safety_margin_cm=rule["safety_margin_cm"], expected_qty=rule.get("expected_qty"), is_priority=rule["rule_type"] == "KEEP_OUT",
    )


def verdicts(truth: dict, step: int = 10) -> list[str]:
    spec, out = zone_spec(truth), []
    for row in truth["objects_every_sec"][::step]:
        found = [{**o, "confidence": 0.99, "mask_polygon": None} for o in row["objects"]]
        r = judge(found, spec)
        out.append(r.verdict + (f":{r.absence_subtype}" if r.absence_subtype else ""))
    return out


CATALOG = ROOT / "backend/app/virtual_videos.json"
TRUTH = ROOT / "backend/tests/virtual_videos_truth.json"
ZONE_NAMES = {
    "exit": "비상구 앞 (비워 둘 곳)", "extinguisher": "소화기 자리 (2개)", "jerrycan": "말통 보관 자리 (3개)",
    "cart": "대차 자리 (지정석)", "boxes": "자재 자리 (지정석)",
}
ITEM_LABELS = {"fire_extinguisher": "소화기", "jerrycan": "말통"}


def catalog_entry(truth: dict) -> dict:
    """시연 서버에 등록할 카메라와 구역 하나."""
    rule, key = dict(truth["rule"]), truth["video"]
    qty, target = rule.pop("expected_qty", None), rule["target_classes_json"][0]
    code = key.split("_")[0]
    entry = {
        "channel": code, "camera_id": f"virtual-video-{code}", "camera": f"3D {code.upper()} · {truth['title']}", "video": f"{key}.mp4", "reference": f"{truth['camera']}_{truth['light']}.jpg",
        "zone": ZONE_NAMES[truth["zone"]], "description": f"{truth['scenario']}. 기대: {truth['expect']}",
        "polygon": [[round(v) for v in p] for p in truth["zone_polygon"]], "zone_size_cm": truth["zone_size_cm"],
        "priority": truth["zone"] in ("exit", "extinguisher"), "rule": {"name": ZONE_NAMES[truth["zone"]], **rule},
    }
    if qty:
        entry["item"] = {"label": ITEM_LABELS[target], "model_class_name": target, "expected_qty": qty, "is_hazardous": target == "jerrycan"}
        entry["rule"]["sustained_alert_sec"] = 20  # 실제 현장은 30분이다. 2분짜리 영상에서 알림까지 보려고 줄였다
    return entry


def main() -> int:
    if "--write-catalog" in sys.argv:
        truths = [json.loads(f.read_text(encoding="utf-8")) for f in sorted(Path(sys.argv[1]).glob("*.json"))]
        entries = [catalog_entry(t) for t in truths]
        every10 = {  # 테스트가 쓰는 10초 간격의 정답 위치
            e["channel"]: [[[o["class_name"], [round(v) for v in o["bbox_xyxy"]]] for o in row["objects"]] for row in t["objects_every_sec"][::10]]
            for e, t in zip(entries, truths, strict=True)
        }
        TRUTH.write_text("{\n" + ",\n".join(f"  {json.dumps(k)}: {json.dumps(v)}" for k, v in every10.items()) + "\n}\n", encoding="utf-8")
        CATALOG.write_text("[\n" + ",\n".join("  " + json.dumps(e, ensure_ascii=False) for e in entries) + "\n]\n", encoding="utf-8")
        print(f"{CATALOG.relative_to(ROOT)}: {len(entries)}개")
    for f in sorted(Path(sys.argv[1]).glob("*.json")):
        truth = json.loads(f.read_text(encoding="utf-8"))
        runs: list[list] = []
        for i, v in enumerate(verdicts(truth)):
            if runs and runs[-1][0] == v:
                runs[-1][2] = i * 10
            else:
                runs.append([v, i * 10, i * 10])
        print(f"{truth['video']:26} {' → '.join(f'{v}({a}~{b}초)' for v, a, b in runs)}   [{truth['expect']}]")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
