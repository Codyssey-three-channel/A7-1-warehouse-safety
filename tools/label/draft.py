"""글로 물건을 찾는 범용 탐지(Grounding DINO, ONNX판)로 상자 정답의 초안을 단다.

저장소 주인이 확정한 사진(status=confirmed)은 건드리지 않는다. 개발 PC의 Windows 애플리케이션 제어
정책이 PyTorch를 막아 ONNX Runtime으로 돌린다. 가중치는 처음 실행할 때 Hugging Face 캐시(저장소 밖)로
받는다(onnx-community/grounding-dino-tiny-ONNX, Apache-2.0). ref: D-08

    uv run --group label python tools/label/draft.py data/scenes/gen-01-ais data/scenes/gen-08-ais
    uv run --group label python tools/label/draft.py <장면...> --redraft
    (양자화판 model_int8은 ONNX Runtime 1.23.2의 CPU가 ConvInteger를 지원하지 않아 돌지 않는다)
    uv run --group label python tools/label/draft.py <장면...> --dry-run --out runs/draft-cmp/fp32.json
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import cv2
import numpy as np
import onnxruntime as ort
from huggingface_hub import hf_hub_download
from PIL import Image
from transformers import AutoProcessor

sys.path.insert(0, str(Path(__file__).resolve().parent))
import boxes as store  # noqa: E402

REPO = "onnx-community/grounding-dino-tiny-ONNX"
SIZE = 800  # 이 ONNX판은 입력이 800×800으로 고정돼 있다
# 종류마다 따로 묻는다. 이 ONNX판은 글 여러 개를 한 번에 주면 확신이 크게 떨어졌다(2026-12-21,
# gen-01 기준 사진에서 'drum' 최고 0.12 → 'barrel' 단독 0.71). 글은 그 시험에서 잘 잡힌 것을 골랐다.
PHRASES = {"box": "cardboard box", "drum": "barrel", "cart": "cart", "pallet": "wooden pallet"}


def read_rgb(path: Path) -> Image.Image:
    data = np.fromfile(str(path), dtype=np.uint8)  # 한글 경로 대비
    bgr = cv2.imdecode(data, cv2.IMREAD_COLOR)
    return Image.fromarray(cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB))


def sigmoid(x: np.ndarray) -> np.ndarray:
    return 1.0 / (1.0 + np.exp(-x))


def letterbox(image: Image.Image, mean, std) -> tuple[np.ndarray, np.ndarray]:
    """비율을 지켜 줄이고 남는 곳은 비워 800×800에 넣는다. pixel_mask로 빈 곳을 알린다.
    이 ONNX판의 전처리 설정은 사진을 정사각형으로 눌러 넣어, 그대로 쓰면 물건 모양이 찌그러진다."""
    rgb = np.asarray(image)
    H, W = rgb.shape[:2]
    r = SIZE / max(H, W)
    h, w = round(H * r), round(W * r)
    x = cv2.resize(rgb, (w, h), interpolation=cv2.INTER_AREA).astype(np.float32) / 255.0
    x = (x - np.array(mean, np.float32)) / np.array(std, np.float32)
    pv = np.zeros((1, 3, SIZE, SIZE), np.float32)
    pv[0, :, :h, :w] = x.transpose(2, 0, 1)
    pm = np.zeros((1, SIZE, SIZE), np.int64)
    pm[0, :h, :w] = 1
    return pv, pm


def detect(sess, tokenizer, image, mean, std, box_thr, nms_iou, cross_iou):
    pv, pm = letterbox(image, mean, std)
    W, H = image.width, image.height
    cands = []  # (종류, xywh, 점수)
    for cls, phrase in PHRASES.items():
        t = tokenizer(phrase + " .", return_tensors="np")
        n = t["input_ids"].shape[1]
        logits, boxes = sess.run(None, {
            "pixel_values": pv, "pixel_mask": pm, "input_ids": t["input_ids"].astype(np.int64),
            "token_type_ids": t["token_type_ids"].astype(np.int64),
            "attention_mask": t["attention_mask"].astype(np.int64),
        })
        # [CLS]와 끝의 ' .', [SEP]를 뺀 글 토큰에서 가장 높은 확신
        score = sigmoid(logits[0][:, 1:n - 2]).max(axis=1)
        idx = np.where(score >= box_thr)[0]
        if not len(idx):
            continue
        cx, cy, bw, bh = boxes[0][idx].T  # 빈 곳을 뺀 사진 기준의 0–1 좌표
        xywh = np.stack([(cx - bw / 2) * W, (cy - bh / 2) * H, bw * W, bh * H], axis=1)
        keep = np.array(cv2.dnn.NMSBoxes(xywh.tolist(), score[idx].tolist(), box_thr, nms_iou)).reshape(-1)
        cands += [(cls, xywh[k], float(score[idx][k])) for k in keep]
    if not cands:
        return []
    # 같은 물건을 여러 종류로 잡았으면 점수가 높은 쪽만 남긴다
    keep = np.array(cv2.dnn.NMSBoxes([c[1].tolist() for c in cands], [c[2] for c in cands],
                                     box_thr, cross_iou)).reshape(-1)
    out = []
    for k in sorted(keep, key=lambda k: -cands[k][2]):
        cls, (x, y, bw, bh), s = cands[k]
        x1, y1 = max(0.0, x), max(0.0, y)
        x2, y2 = min(float(W), x + bw), min(float(H), y + bh)
        out.append({"cls": cls, "xyxy": [round(float(v), 1) for v in (x1, y1, x2, y2)], "score": round(s, 3)})
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("scenes", nargs="+", type=Path)
    ap.add_argument("--weights", default="model", help="model(원본 정밀도) 또는 model_int8(양자화)")
    ap.add_argument("--box-threshold", type=float, default=0.3)
    ap.add_argument("--nms-iou", type=float, default=0.5, help="같은 종류끼리 겹친 상자를 지우는 기준")
    ap.add_argument("--cross-iou", type=float, default=0.7, help="다른 종류끼리 겹친 상자를 지우는 기준")
    ap.add_argument("--threads", type=int, default=4, help="노트북이 무거워지지 않게 스레드를 줄인다")
    ap.add_argument("--redraft", action="store_true", help="초안이 있어도 다시 단다(확정한 사진은 그대로)")
    ap.add_argument("--dry-run", action="store_true", help="boxes.json을 고치지 않는다")
    ap.add_argument("--out", type=Path, help="결과를 이 JSON에도 쓴다(비교용)")
    args = ap.parse_args()

    t0 = time.time()
    processor = AutoProcessor.from_pretrained(REPO)
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = args.threads
    sess = ort.InferenceSession(hf_hub_download(REPO, f"onnx/{args.weights}.onnx"), opts,
                                providers=["CPUExecutionProvider"])
    ip = processor.image_processor
    print(f"모델 준비 {time.time() - t0:.0f}초 ({args.weights})", flush=True)
    tag = f"grounding-dino-tiny-onnx/{args.weights}"

    collected: dict[str, list] = {}
    for scene in args.scenes:
        data = store.load(scene)
        pred = store.load_pred(scene, tag)
        for photo in store.photos_in(scene):
            entry = data["images"].get(photo.name)
            if not args.dry_run and entry and (entry.get("status") == "confirmed" or not args.redraft):
                continue
            t1 = time.time()
            out = detect(sess, processor.tokenizer, read_rgb(photo), ip.image_mean, ip.image_std,
                         args.box_threshold, args.nms_iou, args.cross_iou)
            collected[f"{scene.name}/{photo.name}"] = out
            if not args.dry_run:
                data["images"][photo.name] = {"status": "draft", "drafted_by": tag, "boxes": out}
                store.save(scene, data)
                # 확정하면 초안이 덮이므로 예측을 따로 남겨 채점에서 견준다
                pred["images"][photo.name] = {"boxes": out}
                store.save_pred(scene, pred)
            counts = {c: sum(o["cls"] == c for o in out) for c in store.CLASSES}
            print(f"{scene.name}/{photo.name}: {counts} ({time.time() - t1:.1f}초)", flush=True)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_bytes(json.dumps(collected, ensure_ascii=False, indent=1).encode("utf-8"))


if __name__ == "__main__":
    main()
