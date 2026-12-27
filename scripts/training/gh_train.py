#!/usr/bin/env python3
"""GitHub CLI로 모델과 저장본을 받아 이어서 학습하고, 도는 동안 비공개 저장소에 올린다 (docs/colab_training_guide.md 4절).

  python scripts/training/gh_train.py qwen
  python scripts/training/gh_train.py rfdetr --disk <SSD>

멈추거나 컴퓨터를 옮기면 같은 명령을 다시 실행한다. 올려 둔 저장본에서 이어서 한다.
**한 번에 한 컴퓨터에서만 돌린다.** 둘이 함께 돌리면 저장본이 서로 섞인다.

qwen    v6 자료로 Qwen3.5-4B를 학습한다. 바탕 모델은 Hugging Face에서 받고 자료는 이 저장소의 프로그램이 만든다
rfdetr  창고 사진으로 배운 RF-DETR에 말통, 소화기, 나무상자, 손수레를 더 가르친다. 먼저 get_all_photos.py로 사진을 받는다

NVIDIA GPU가 있어야 한다. 모델과 저장본만 올린다. 사진과 라벨은 올리지 않는다.
"""
# 참고한 원본 (표: docs/code_origins.md)
# - 새로 만들었다. 학습은 train_rfdetr.py와 run_qwen.py, 채점은 score_detectors.py가 한다.
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(HERE), str(HERE / "colab")]
import gh_keeper  # noqa: E402

RUNS = ROOT / "runs"
# 창고 사진으로 배운 6번째 에폭. 검증 점수가 가장 높았다
START = {"tag": "checkpoints-2026-12-25", "name": "1226-0239_rfdetr-checkpoint_best_ema.pth", "sha256": "5fee01bcb309355dd0107501d1d7e2f2e0eee257ee703b09c1a2e65660926eda"}
SOURCE = "AI 허브(aihub.or.kr)의 '물류창고 내 작업 안전 데이터'로 학습한 모델이다. 한국지능정보사회진흥원의 사업 결과다."
NOTES = "학습 도중에 저절로 올라오는 사본이다. 새 사본이 올라오면 옛것은 지워진다. 최종 모델이 아니다."


def run(*command: object) -> None:
    code = subprocess.run([sys.executable, *map(str, command)], cwd=ROOT).returncode
    if code:
        raise SystemExit(f"멈췄다 (코드 {code}). 위의 오류를 본 뒤 같은 명령을 다시 실행한다")


def qwen(minutes: float) -> int:
    import colab_qwen

    work = RUNS / "qwen_v6_work"
    keeper = gh_keeper.GhKeeper("training-qwen4b-v6", "Qwen3.5-4B v6 학습 저장본", NOTES, RUNS, "qwen4b_v1/resume.pt",
                                ["qwen4b_v1/resume.pt", "qwen4b_v1/train_log.json", "qwen4b_v1/best/*", "qwen_v6_work/setting.json"], minutes)
    if colab_qwen.run_qwen("prepare"):
        return 1
    colab_qwen.check_data()
    where = keeper.restore()
    print(f"이어서 한다: {where}" if where else "올려 둔 저장본이 없다. 처음 모델에서 시작한다", flush=True)
    if code := colab_qwen.trial(work):  # 이미 골랐으면 바로 지나간다
        return code
    setting = json.loads((work / "setting.json").read_text(encoding="utf-8"))
    if not setting["fast"]:
        colab_qwen.drop_fast()
    code = keeper.run([sys.executable, str(colab_qwen.RUN), "train", "--bits", str(setting["bits"])], ROOT)
    if code == 0:
        print(f"끝났다. 릴리스 {keeper.tag}에 있다. 채점과 Ollama용 변환이 남았다")
    return code


def lines(path: Path) -> list[str]:
    return [x for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def write_yaml(path: Path, train: Path, val: Path, names: list[str]) -> None:
    import yaml

    path.write_text(yaml.safe_dump({"path": path.parent.as_posix(), "train": train.as_posix(), "val": val.as_posix(), "names": names}, sort_keys=False, allow_unicode=True), encoding="utf-8")


def rfdetr_data(disk: Path, base: Path) -> dict[str, Path]:
    """학습 자료와 채점 자료의 dataset.yaml을 만든다.

    창고 검증에는 말통과 나무상자가 없다. 그것만으로 에폭을 고르면 새 물건을 배우기 전의 모델이 뽑힌다. 그래서 공개 검증 51장을 함께 쓴다.
    """
    from to_coco import class_names

    photos = disk / "all_photos"
    if not (photos / "dataset.yaml").exists():
        raise SystemExit(f"{photos}가 없다. 먼저 사진을 받는다: python scripts/dataset/get_all_photos.py --disk {disk}")
    missing = next((x for n in ("train.txt", "val.txt", "open_val.txt") for x in lines(photos / n)[:1] if not Path(x).is_file()), None)
    if missing:
        raise SystemExit(f"사진의 경로가 다르다: {missing}\n이 컴퓨터에서 get_all_photos.py --disk {disk} --quick 을 한 번 실행한다")
    lists = base / "lists"
    lists.mkdir(parents=True, exist_ok=True)
    names = class_names(photos / "dataset.yaml")
    sets = {"val": lines(photos / "val.txt") + lines(photos / "open_val.txt"), "open_val": lines(photos / "open_val.txt")}
    for key, name in (("judge", "synthetic-judge-eval-2026-12-25"), ("crate", "synthetic-crate-eval-2026-12-25"), ("cart", "synthetic-cart-eval-2026-12-26")):
        sets[key] = [p.as_posix() for p in sorted((disk / "team_photos" / name / "synthetic_eval/images").glob("[!.]*.jpg"))]
    out = {}
    for key, images in sets.items():
        if not images:
            raise SystemExit(f"{key} 사진이 없다. get_all_photos.py를 다시 실행한다")
        (lists / f"{key}.txt").write_text("".join(f"{x}\n" for x in images), encoding="utf-8")
        out[key] = lists / f"{key}.yaml"
        write_yaml(out[key], photos / "train.txt", lists / f"{key}.txt", names)
    return out


def rfdetr(disk: Path, minutes: float, epochs: int, batch: int, workers: int, device: str) -> int:
    sys.path.insert(0, str(ROOT / "scripts/dataset"))
    base = RUNS / "rfdetr_all"
    model, coco, start = base / "model", base / "coco", base / START["name"]
    keeper = gh_keeper.GhKeeper("training-rfdetr-all-photos", "RF-DETR 새 물건 추가 학습 저장본", f"{NOTES}\n\n{SOURCE}", base, "model/last.ckpt",
                                ["model/last.ckpt", "model/checkpoint_best_*.pth", "model/metrics.csv", "model/train_manifest.json", "scores/*/scores.*"], minutes)
    data = rfdetr_data(disk, base)
    if not start.exists() or gh_keeper.sha256(start) != START["sha256"]:
        print("시작 모델을 받는다 (128MB)", flush=True)
        asset = next((a for a in (gh_keeper.release(START["tag"]) or {"assets": []})["assets"] if a["name"] == START["name"]), None)
        if asset is None:
            raise SystemExit(f"릴리스 {START['tag']}에 {START['name']}이 없다")
        gh_keeper.download(asset, start, START["sha256"])
    if not (coco / "summary.json").exists():
        shutil.rmtree(coco, ignore_errors=True)  # 바꾸다 멈춘 것
        print("사진 목록을 RF-DETR용으로 바꾼다. 몇 분 걸린다", flush=True)
        run("scripts/dataset/to_coco.py", "--data", data["val"], "--output", coco)
    where = keeper.restore()
    print(f"이어서 한다: {where}" if where else "올려 둔 저장본이 없다. 창고 사진으로 배운 6번째 에폭에서 시작한다", flush=True)
    if not (model / "train_manifest.json").exists():
        if not where and model.exists():
                shutil.rmtree(model)  # 첫 에폭이 끝나기 전에 멈춘 것
        code = keeper.run([sys.executable, str(HERE / "train_rfdetr.py"), "--data", str(coco), "--output", str(model), "--start", str(start), "--lr", "0.00005",
                           "--epochs", str(epochs), "--patience", "4", "--batch", str(batch), "--workers", str(workers), "--device", device, *(["--resume"] if where else [])], ROOT)
        if code:
            print("학습이 멈췄다. 같은 명령을 다시 실행하면 이어서 한다", file=sys.stderr)
            return code
    unseen = base / "unseen"
    if not (unseen / "summary.json").exists():
        shutil.rmtree(unseen, ignore_errors=True)
        run("scripts/dataset/clip_split.py", "--dataset", disk / "filtered_dataset", "--output", unseen)
    print("전과 후를 같은 사진으로 잰다", flush=True)
    for name, config in {"warehouse": unseen / "dataset.yaml", "open_val": data["open_val"], "judge": data["judge"], "crate": data["crate"], "cart": data["cart"]}.items():
        out = base / "scores" / name
        if not (out / "scores.md").exists():
            shutil.rmtree(out, ignore_errors=True)  # 재다 멈춘 것
            run("scripts/training/score_detectors.py", "--data", config, "--output", out, "--device", device,
                "--model", f"before={start}@0.50", "--model", f"after={model / 'checkpoint_best_total.pth'}@0.50")
    if not keeper.try_save():
        return 5
    print(f"끝났다. 릴리스 {keeper.tag}에 있다. 점수: {base / 'scores'}\nwarehouse의 사람과 상자 놓침이 before보다 늘었으면 바꾸지 않는다")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("what", choices=("qwen", "rfdetr"))
    ap.add_argument("--minutes", type=float, default=40, help="몇 분마다 올릴지")
    ap.add_argument("--disk", type=Path, help="rfdetr: get_all_photos.py로 사진을 받은 디스크")
    ap.add_argument("--epochs", type=int, default=12, help="rfdetr: 가장 많이 돌 에폭. 4번 동안 나아지지 않으면 먼저 멈춘다")
    ap.add_argument("--batch", type=int, default=4, help="rfdetr: GPU 메모리가 모자라면 2")
    ap.add_argument("--workers", type=int, default=2, help="rfdetr: 사진을 읽는 일꾼 수")
    ap.add_argument("--device", default="cuda")
    a = ap.parse_args(argv)
    if a.minutes < 5:
        ap.error("--minutes는 5 이상으로 한다")
    if a.what == "rfdetr" and (not a.disk or not a.disk.is_dir()):
        ap.error("--disk에 사진을 받은 디스크를 적는다")
    if a.device == "cuda":
        import torch

        if not torch.cuda.is_available():
            raise SystemExit("NVIDIA GPU를 쓸 수 없다. CUDA용 PyTorch와 드라이버를 본다")
    gh_keeper.check_gh()
    if a.what == "qwen":
        return qwen(a.minutes)
    return rfdetr(a.disk.resolve(), a.minutes, a.epochs, a.batch, a.workers, a.device)


if __name__ == "__main__":
    sys.exit(main())
