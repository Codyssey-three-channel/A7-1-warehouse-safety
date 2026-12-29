#!/usr/bin/env python3
"""GitHub CLI로 모델과 저장본을 받아 이어서 학습하고, 도는 동안 비공개 저장소에 올린다 (docs/colab_training_guide.md 4절).

  python scripts/training/gh_train.py qwen
  python scripts/training/gh_train.py rfdetr --disk <SSD>
  python scripts/training/gh_train.py yolo

멈추거나 컴퓨터를 옮기면 같은 명령을 다시 실행한다. 올려 둔 저장본에서 이어서 한다.
**한 번에 한 컴퓨터에서만 돌린다.** 둘이 함께 돌리면 저장본이 서로 섞인다.

qwen    v7 자료로 Qwen3.5-4B를 학습한다. 전에 학습한 v3에서 시작한다(--start base면 처음 모델). 바탕 모델은 Hugging Face에서 받고 자료는 이 저장소의 프로그램이 만든다
        --version v8은 뜻 하나를 용어 2가지와 말투 2가지로 묻는 자료다. 저장 위치는 runs/qwen4b_v7(v8), 릴리스 training-qwen4b-v7(v8). v6(--version v6)은 끝났고 qwen_v6_github.ipynb(정해 둔 커밋)로만 한다
rfdetr  창고 사진으로 배운 RF-DETR에 말통, 소화기, 나무상자, 손수레를 더 가르친다. 먼저 get_all_photos.py로 사진을 받는다
yolo    지금 쓰는 YOLO26s에 말통, 소화기, 나무상자, 손수레를 더 가르친다. 공개 사진과 합성 사진만 써서 코랩에서도 된다. 사진은 A7-1-models에서 받는다

NVIDIA GPU가 있어야 한다. 모델과 저장본만 올린다. 사진과 라벨은 올리지 않는다.
"""
# 참고한 원본 (표: docs/code_origins.md)
# - 새로 만들었다. 학습은 train_rfdetr.py와 run_qwen.py, 채점은 score_detectors.py가 한다.
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(HERE), str(HERE / "colab")]
import gh_keeper  # noqa: E402

RUNS = ROOT / "runs"
# 창고 사진으로 배운 6번째 에폭. 검증 점수가 가장 높았다
START = {"tag": "checkpoints-2026-12-25", "name": "1226-0239_rfdetr-checkpoint_best_ema.pth", "sha256": "5fee01bcb309355dd0107501d1d7e2f2e0eee257ee703b09c1a2e65660926eda"}
# 시작점 -> (학습 폴더, 릴리스 태그, 에폭). v6의 저장본(training-qwen4b-v6*)과 섞이지 않게 이름을 나눈다
QWEN_V7 = {"v3": ("qwen4b_v7", "training-qwen4b-v7", 2), "base": ("qwen4b_v7_base", "training-qwen4b-v7-base", 3)}
QWEN_V8 = {"v3": ("qwen4b_v8", "training-qwen4b-v8", 2), "base": ("qwen4b_v8_base", "training-qwen4b-v8-base", 3)}
# giyeop 작성자가 v6 자료를 v3에서 이어 가르치기로 했다 (2026-12-27, 이슈 65). 이어 가르칠 때는 전처럼 학습률을 반으로 낮춘다
QWEN_V3 = {"tag": "qwen3.5-4b-v3-2026-12-26", "name": "adapter_model.safetensors", "sha256": "c5711a6eb8e60b2d3485c10d3bf159a264bb028d15472741a75e53c76ec19372"}
SOURCE = "AI 허브(aihub.or.kr)의 '물류창고 내 작업 안전 데이터'로 학습한 모델이다. 한국지능정보사회진흥원의 사업 결과다."
NOTES = "학습 도중에 저절로 올라오는 사본이다. 새 사본이 올라오면 옛것은 지워진다. 최종 모델이 아니다."


def run(*command: object) -> None:
    code = subprocess.run([sys.executable, *map(str, command)], cwd=ROOT).returncode
    if code:
        raise SystemExit(f"멈췄다 (코드 {code}). 위의 오류를 본 뒤 같은 명령을 다시 실행한다")


def fetch(what: dict[str, str], target: Path) -> Path:
    """릴리스의 파일 하나를 받는다. 이미 있고 내용이 맞으면 다시 받지 않는다."""
    if not target.exists() or gh_keeper.sha256(target) != what["sha256"]:
        print(f"시작 모델을 받는다: {what['tag']}/{what['name']}", flush=True)
        asset = next((a for a in (gh_keeper.release(what["tag"]) or {"assets": []})["assets"] if a["name"] == what["name"]), None)
        if asset is None:
            raise SystemExit(f"릴리스 {what['tag']}에 {what['name']}이 없다")
        gh_keeper.download(asset, target, what["sha256"])
    return target


def qwen(minutes: float, start: str, gpus: int = 1, version: str = "v7") -> int:
    if version == "v6":
        raise SystemExit("v6 학습은 끝났고 지금 코드는 v7 자료를 만든다. v6을 다시 해야 하면 qwen_v6_github.ipynb(정해 둔 커밋)를 쓴다")
    os.environ["A7_QWEN_VERSION"] = version  # run_qwen.py가 이 판의 자료를 만들고 배운다
    import colab_qwen

    colab_qwen.DATA = ROOT / f"data/processed/llm_qwen_{version}"
    work = RUNS / f"qwen_{version}_work"
    out, tag, epochs = (QWEN_V8 if version == "v8" else QWEN_V7)[start]
    keeper = gh_keeper.GhKeeper(tag, f"Qwen3.5-4B {version} 학습 저장본 ({'v3' if start == 'v3' else '처음 모델'}에서 시작)", NOTES, RUNS, f"{out}/resume.pt",
                                [f"{out}/resume.pt", f"{out}/train_log.json", f"{out}/best/*", f"{work.name}/setting.json"], minutes, f"{out}/steps")
    if colab_qwen.run_qwen("prepare"):
        return 1
    colab_qwen.check_data()
    extra = ["--start", str(fetch(QWEN_V3, work / "v3/adapter_model.safetensors")), "--lr", "0.0001"] if start == "v3" else []
    where = keeper.restore()
    print(f"이어서 한다: {where}" if where else f"이 학습의 저장본이 아직 없다. {'v3' if start == 'v3' else '처음 모델'}에서 시작한다", flush=True)
    if code := colab_qwen.trial(work, epochs):  # 이미 골랐으면 바로 지나간다
        return code
    setting = json.loads((work / "setting.json").read_text(encoding="utf-8"))
    if not setting["fast"]:
        colab_qwen.drop_fast()
    code = keeper.run([sys.executable, str(colab_qwen.RUN), "train", "--bits", str(setting["bits"]), "--out", str(RUNS / out), "--epochs", str(epochs), "--score-every", "200", "--save-every", "20", "--gpus", str(gpus), *extra], ROOT)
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
    fetch(START, start)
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


SORDI = {"tag": "synthetic-sordi-extinguisher-cart-2026-12-25", "name": "synthetic-sordi-extinguisher-cart-2026-12-25.zip"}


def yolo_pack(base: Path) -> Path:
    """비공개 저장소에서 학습 사진만 받아 zip 하나로 묶는다. 드라이브에 손으로 올리지 않아도 된다."""
    import pack_new_items as pack

    done = base / "new_items.zip"
    if done.exists():
        return done
    source = base / "source"
    shutil.rmtree(source, ignore_errors=True)  # 받다 멈춘 것
    source.mkdir(parents=True)
    models, folders = source / "models", [*pack.OPEN, *pack.MADE, *pack.EVALS.values(), pack.WEIGHTS.split("/")[0]]
    print("사진을 받는다. 몇 분 걸린다", flush=True)
    login = ["-c", "credential.helper=", "-c", "credential.helper=!gh auth git-credential"]
    subprocess.run(["git", *login, "clone", "-q", "--depth", "1", "--filter=blob:none", "--sparse", f"https://github.com/{gh_keeper.REPO}", str(models)], check=True)
    subprocess.run(["git", "-C", str(models), *login, "sparse-checkout", "set", *folders], check=True)
    asset = next((a for a in (gh_keeper.release(SORDI["tag"]) or {"assets": []})["assets"] if a["name"] == SORDI["name"]), None)
    if asset is None:
        raise SystemExit(f"릴리스 {SORDI['tag']}에 {SORDI['name']}이 없다")
    gh_keeper.download(asset, source / SORDI["name"], (asset.get("digest") or "").removeprefix("sha256:") or None)
    with zipfile.ZipFile(source / SORDI["name"]) as z:
        z.extractall(source / "sordi")
    part = base / "new_items.part"
    part.unlink(missing_ok=True)
    pack.main(["--models", str(models), "--sordi", str(next((source / "sordi").rglob("photos.jsonl")).parent), "--output", str(part)])
    part.replace(done)
    shutil.rmtree(source)
    return done


def yolo(minutes: float, batch: int, device: str) -> int:
    base = RUNS / "yolo_new_items"
    keeper = gh_keeper.GhKeeper("training-yolo26s-new-items", "YOLO26s 새 물건 추가 학습 저장본", f"{NOTES}\n\n{SOURCE}", base, "out/saved/last.pt",
                                ["out/saved/*", "out/yolo26s_new_items_best.pt", "out/scores*"], minutes)
    base.mkdir(parents=True, exist_ok=True)
    pack = yolo_pack(base)
    where = keeper.restore()
    print(f"이어서 한다: {where}" if where else "올려 둔 저장본이 없다. 지금 쓰는 YOLO26s에서 시작한다", flush=True)
    code = keeper.run([sys.executable, str(HERE / "colab/colab_yolo.py"), "--pack", str(pack), "--work", str(base / "work"), "--drive", str(base / "out"), "--batch", str(batch), "--device", device], ROOT)
    if code == 0:
        print(f"끝났다. 릴리스 {keeper.tag}에 모델과 점수가 있다")
    return code


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("what", choices=("qwen", "rfdetr", "yolo"))
    ap.add_argument("--minutes", type=float, default=40, help="몇 분마다 올릴지")
    ap.add_argument("--version", choices=("v6", "v7", "v8"), default="v7", help="qwen: 학습 자료의 판. v8은 뜻 x 용어 x 말투. v6은 끝나서 안내만 한다")
    ap.add_argument("--start", choices=("v3", "base"), default="v3", help="qwen: 어디서 시작할지. base는 처음 모델")
    ap.add_argument("--gpus", type=int, default=1, help="qwen: 질문을 GPU 몇 개에 나눠 계산할지")
    ap.add_argument("--disk", type=Path, help="rfdetr: get_all_photos.py로 사진을 받은 디스크")
    ap.add_argument("--epochs", type=int, default=12, help="rfdetr: 가장 많이 돌 에폭. 4번 동안 나아지지 않으면 먼저 멈춘다")
    ap.add_argument("--batch", type=int, help="한 번에 볼 사진 수. rfdetr 4(메모리가 모자라면 2), yolo 16")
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
        return qwen(a.minutes, a.start, a.gpus, a.version)
    if a.what == "yolo":
        return yolo(a.minutes, a.batch or 16, a.device)
    return rfdetr(a.disk.resolve(), a.minutes, a.epochs, a.batch or 4, a.workers, a.device)


if __name__ == "__main__":
    sys.exit(main())
