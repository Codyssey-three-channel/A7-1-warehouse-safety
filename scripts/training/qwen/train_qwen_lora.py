#!/usr/bin/env python3
"""Qwen3.5 4B, 9B를 질문 조회 자료로 LoRA 학습한다 (docs/qwen_finetuning_plan.md 4절).

윈도우에서는 scripts/training/qwen/windows/qwen.ps1이 이 파일을 대신 부른다. 메모리가 모자라면 --bits 8로 바탕 모델을 8비트로 올린다.

  시험:   python train_qwen_lora.py --model Qwen/Qwen3.5-4B --data data/processed/llm_qwen_v6 --out runs/qwen4b_try --max-steps 100
  학습:   python train_qwen_lora.py --model Qwen/Qwen3.5-4B --data data/processed/llm_qwen_v6 --out runs/qwen4b_v1
  이어서: 같은 명령을 다시 실행한다. --out의 resume.pt부터 한다

한 번 반복할 때마다 확인용 자료로 채점하고, 가장 좋은 것을 <out>/best에 둔다. 평가 문항(llm_gold_v1 등)은 읽지 않는다.
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import os
import math
import random
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

# Qwen3.5는 층마다 어텐션(self_attn)과 선형 어텐션(linear_attn)이 섞여 있다. 두 가지와 MLP를 모두 배운다
TARGETS = ["q_proj", "k_proj", "v_proj", "o_proj", "in_proj_qkv", "in_proj_z", "out_proj", "gate_proj", "up_proj", "down_proj"]
DECISION_END = ', "summary_ko"'  # 여기까지가 조회 결과를 정한다. 요약 문장은 달라도 조회는 같다
UNKNOWN_START = '"unknown_terms"'


def load_rows(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def chat_prefix(tokenizer: Any, prompt: str) -> str:
    """Ollama가 think=false로 보내는 것과 같은 글. export_qwen_gguf.py의 TEMPLATE과 같아야 한다."""
    return tokenizer.apply_chat_template([{"role": "user", "content": prompt}], tokenize=False, add_generation_prompt=True, enable_thinking=False)


def encode(tokenizer: Any, row: dict[str, Any], max_len: int) -> dict[str, Any]:
    prefix = tokenizer(chat_prefix(tokenizer, row["prompt"]), add_special_tokens=False)["input_ids"]
    answer = tokenizer(row["answer"] + "<|im_end|>", add_special_tokens=False, return_offsets_mapping=True)
    if len(prefix) + len(answer["input_ids"]) > max_len:  # 지시문이 잘리면 화면과 다른 것을 배운다
        raise SystemExit(f"{row['id']}: {len(prefix) + len(answer['input_ids'])}토큰이라 --max-len {max_len}을 넘는다")
    end, start = row["answer"].index(DECISION_END), row["answer"].index(UNKNOWN_START)
    decisive = [a < end or b > start for a, b in answer["offset_mapping"]]
    return {"kind": row["kind"], "ids": prefix + answer["input_ids"], "answer_len": len(answer["input_ids"]), "decisive": decisive}


def answer_logits(model: Any, item: dict[str, Any], device: Any) -> tuple[Any, Any]:
    """답 부분의 (예측, 정답)만 계산한다. 지시문까지 하면 낱말 24만 개 x 1,600자리가 메모리를 다 쓴다."""
    import torch

    ids = torch.tensor([item["ids"]], device=device)
    logits = model(input_ids=ids, use_cache=False, logits_to_keep=item["answer_len"] + 1).logits[0, :-1]
    return logits.float(), ids[0, -item["answer_len"] :].to(logits.device)


def share() -> tuple[int, int]:
    """(몇 번째 GPU인지, 모두 몇 개인지). --gpus로 나눠 돌릴 때 launch가 적어 준다."""
    return int(os.environ.get("RANK", 0)), int(os.environ.get("WORLD_SIZE", 1))


def launch(gpus: int, argv: list[str]) -> int:
    """GPU마다 이 파일을 하나씩 띄운다. 하나가 멈추면 나머지도 멈춘다.

    torch.distributed.run은 쓰지 않는다. 우리 --start를 자기 옵션의 줄임말로 읽고 멈춘다 (파이썬 3.12).
    """
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    env = {"OMP_NUM_THREADS": "1"} | os.environ | {"WORLD_SIZE": str(gpus), "MASTER_ADDR": "127.0.0.1", "MASTER_PORT": str(port)}
    children = [subprocess.Popen([sys.executable, "-u", __file__, *argv], env=env | {"RANK": str(i)}) for i in range(gpus)]
    try:
        while any(c.poll() is None for c in children) and not any(c.poll() for c in children):
            time.sleep(1)
        return next((c.returncode for c in children if c.returncode), 0)
    finally:
        for c in children:
            if c.poll() is None:
                c.terminate()
        for c in children:
            try:
                c.wait(20)
            except subprocess.TimeoutExpired:
                c.kill()


def gather(value: Any) -> list[Any]:
    """GPU마다 구한 값을 모은다. 모든 GPU가 같은 순서로 불러야 한다."""
    import torch

    world = share()[1]
    if world == 1:
        return [value]
    found: list[Any] = [None] * world
    torch.distributed.all_gather_object(found, value)
    return found


def add_grads(params: list[Any]) -> None:
    """GPU마다 나눠 구한 기울기를 더한다. 한 GPU에서 모두 구한 것과 같은 값이 된다."""
    import torch

    if share()[1] == 1:
        return
    for p in params:  # 맡은 질문이 없던 GPU는 0을 더한다
        if p.grad is None:
            p.grad = torch.zeros_like(p)
    flat = torch.cat([p.grad.reshape(-1) for p in params])
    torch.distributed.all_reduce(flat)
    at = 0
    for p in params:
        p.grad.copy_(flat[at : at + p.numel()].view_as(p))
        at += p.numel()


def evaluate(model: Any, items: list[dict[str, Any]], device: Any) -> dict[str, Any]:
    """조회를 정하는 글자를 모두 맞힌 비율.

    정답을 앞에서부터 넣어 주고 다음 글자를 맞히는지 본다. 표, 조건, 개수를 모두 맞혔으면 혼자 답을 써도 같은 답이 나온다.
    모르는 말은 요약 뒤에 오므로 요약을 다르게 쓰면 달라질 수 있다. 마지막 점수는 eval_llm_json.py로 잰다.
    """
    import torch

    model.eval()
    ok: dict[str, list[int]] = {}
    loss = 0.0
    with torch.no_grad():
        rank, world = share()
        for item in items[rank::world]:
            logits, gold = answer_logits(model, item, device)
            loss += torch.nn.functional.cross_entropy(logits, gold).item()
            hit = (logits.argmax(-1) == gold).tolist()
            ok.setdefault(item["kind"], []).append(all(h for h, d in zip(hit, item["decisive"]) if d))
    model.train()
    found = gather((ok, loss))
    ok = {k: [x for part, _ in found for x in part.get(k, [])] for k in sorted({k for part, _ in found for k in part})}
    loss = sum(x for _, x in found)
    total = [x for v in ok.values() for x in v]
    return {"exact": round(sum(total) / len(total), 4), "loss": round(loss / len(items), 4), "kinds": {k: f"{sum(v)}/{len(v)}" for k, v in ok.items()}}


def lr_at(step: int, total: int, base: float) -> float:
    warm = max(1, total // 20)
    return base * (step + 1) / warm if step < warm else base * 0.5 * (1 + math.cos(math.pi * (step - warm) / max(1, total - warm)))


def load_start(names: list[str], params: list[Any], path: Path) -> None:
    """이미 학습한 LoRA를 넣는다. 자리가 하나라도 안 맞으면 멈춘다. 조용히 넘어가면 일부만 배운 채로 시작한다."""
    import torch
    from safetensors.torch import load_file

    old = load_file(path)
    ours = {n.replace(".default.", "."): p for n, p in zip(names, params)}
    wrong = sorted(ours.keys() ^ old.keys()) or [n for n, p in ours.items() if p.shape != old[n].shape]
    if wrong:
        raise SystemExit(f"{path}은 이 모델의 LoRA가 아니다. 안 맞는 자리 {len(wrong)}개: {wrong[0]}")
    with torch.no_grad():
        for n, p in ours.items():
            p.copy_(old[n])


def same_setup(before: dict[str, Any], now: dict[str, Any]) -> bool:
    """이어서 해도 되는 설정인지 본다. 바탕 모델의 폴더 위치와 GPU가 정하는 소수 형식은 컴퓨터를 옮기면 달라지므로 보지 않는다."""

    def key(setup: dict[str, Any]) -> dict[str, Any]:
        return {k: v for k, v in setup.items() if k != "dtype"} | {"model": setup["model"].replace("\\", "/").rstrip("/").split("/")[-1]}

    return key(before) == key(now)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--model", required=True, help="Qwen/Qwen3.5-4B, Qwen/Qwen3.5-9B 또는 받은 폴더")
    ap.add_argument("--revision", default=None, help="Hugging Face 커밋. 다시 만들 수 있게 적어 둔다")
    ap.add_argument("--data", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--epochs", type=int, default=3)
    ap.add_argument("--start", type=Path, help="이미 학습한 LoRA(adapter_model.safetensors)에서 시작한다. 적지 않으면 바탕 모델에서 시작한다")
    ap.add_argument("--max-steps", type=int, default=0, help="이만큼만 돌린다 (0이면 끝까지)")
    ap.add_argument("--max-hours", type=float, default=0, help="이 시간이 지나면 resume.pt를 남기고 멈춘다")
    ap.add_argument("--accum", type=int, default=8, help="질문 몇 개마다 한 번 고칠지")
    ap.add_argument("--lr", type=float, default=2e-4)
    ap.add_argument("--rank", type=int, default=16)
    ap.add_argument("--bits", type=int, choices=(16, 8, 4), default=16, help="바탕 모델을 올리는 크기. 배우는 LoRA는 늘 32비트다. 4는 Qwen3.5에 권하지 않는다고 한다")
    ap.add_argument("--max-len", type=int, default=2048)
    ap.add_argument("--val-limit", type=int, default=0, help="확인용 자료를 이만큼만 쓴다 (0이면 전부)")
    ap.add_argument("--score-every", type=int, default=0, help="에폭 끝 말고도 이 단계마다 확인용으로 채점한다. 에폭마다 처음부터 센다 (0이면 에폭 끝에만)")
    ap.add_argument("--save-every", type=int, default=50, help="이어서 할 저장본을 몇 단계마다 남길지")
    ap.add_argument("--seed", type=int, default=20261224)
    ap.add_argument("--no-checkpointing", action="store_true", help="메모리가 넉넉하면 빨라진다")
    ap.add_argument("--gpus", type=int, default=1, help="질문을 GPU 몇 개에 나눠 계산할지. 모델은 GPU마다 하나씩 올린다")
    a = ap.parse_args(argv)
    rank, world = share()
    if a.gpus > 1 and world == 1:  # 자신을 GPU 수만큼 띄운다
        return launch(a.gpus, sys.argv[1:] if argv is None else argv)

    # transformers가 GPU를 보면 계산 부품을 허깅페이스에서 따로 받으려 한다. 아래처럼 인터넷을 끄면 거기서 멈춘다.
    # 끄더라도 설치해 둔 flash-linear-attention은 그대로 쓴다
    os.environ.setdefault("USE_HUB_KERNELS", "NO")
    if Path(a.model).is_dir():
        # 바탕 모델을 이미 받았으면 인터넷이 필요 없다. bitsandbytes가 일부 CPU(AVX512-BF16)에서
        # 불러오는 순간 계산 부품을 따로 받으려 하는데, 막힌 망에서는 거기서 멈춘다. 그것도 막는다
        os.environ.setdefault("HF_HUB_OFFLINE", "1")
    import peft
    import torch
    import transformers
    from transformers import AutoModelForCausalLM, AutoTokenizer

    began = time.time()
    torch.manual_seed(a.seed)
    cuda = torch.cuda.is_available()
    if world > 1:
        if cuda:
            torch.cuda.set_device(rank)
        # 첫 단계에서 계산 부품을 만드는 시간이 GPU마다 달라 넉넉히 기다린다
        torch.distributed.init_process_group("nccl" if cuda else "gloo", timeout=datetime.timedelta(minutes=30))
    # T4처럼 bf16을 흉내만 내는 GPU에서는 fp16으로 한다
    bf16 = not cuda or torch.cuda.is_bf16_supported(including_emulation=False)
    dtype = torch.bfloat16 if bf16 else torch.float16
    tokenizer = AutoTokenizer.from_pretrained(a.model, revision=a.revision)
    train = [encode(tokenizer, r, a.max_len) for r in load_rows(a.data / "train.jsonl")]
    val = [encode(tokenizer, r, a.max_len) for r in load_rows(a.data / "val.jsonl")]
    if a.val_limit:
        val = random.Random(a.seed).sample(val, min(a.val_limit, len(val)))

    more: dict[str, Any] = {"device_map": ({"": rank} if world > 1 else "auto") if cuda else None}
    if a.bits != 16:
        # 양자화한 층을 CPU로 넘기면 학습이 안 된다. 한 GPU에 다 올리고, 안 들어가면 바로 멈추게 한다
        more = {"device_map": {"": rank} if cuda else None, "quantization_config": transformers.BitsAndBytesConfig(load_in_8bit=a.bits == 8, load_in_4bit=a.bits == 4, bnb_4bit_quant_type="nf4", bnb_4bit_compute_dtype=dtype)}
    model = AutoModelForCausalLM.from_pretrained(a.model, revision=a.revision, dtype=dtype, **more)
    if cuda and {"cpu", "disk"} & {str(d) for d in getattr(model, "hf_device_map", {}).values()}:
        raise SystemExit("GPU 메모리가 모자라 모델의 일부가 CPU로 갔다. --bits 8을 붙이거나 더 작은 모델을 쓴다")
    device = model.get_input_embeddings().weight.device
    model = peft.get_peft_model(model, peft.LoraConfig(r=a.rank, lora_alpha=a.rank, lora_dropout=0.0, target_modules=TARGETS, task_type="CAUSAL_LM"))
    if not a.no_checkpointing:
        model.gradient_checkpointing_enable(gradient_checkpointing_kwargs={"use_reentrant": False})
        model.enable_input_require_grads()
    model.train()
    params = [p for p in model.parameters() if p.requires_grad]
    optimizer = torch.optim.AdamW(params, lr=a.lr, weight_decay=0.01)
    scaler = torch.amp.GradScaler("cuda", enabled=cuda and not bf16)

    per_epoch = math.ceil(len(train) / a.accum)
    total = min(a.max_steps or per_epoch * a.epochs, per_epoch * a.epochs)
    data_sha = {n: hashlib.sha256((a.data / f"{n}.jsonl").read_bytes()).hexdigest() for n in ("train", "val")}
    setup = {"model": a.model, "revision": a.revision, "data_sha256": data_sha, "rank": a.rank, "lr": a.lr, "accum": a.accum, "total_steps": total, "seed": a.seed, "dtype": str(dtype), "bits": a.bits}
    if a.start:
        setup["start_sha256"] = hashlib.sha256(a.start.read_bytes()).hexdigest()
    log: dict[str, Any] = {**setup, "versions": {"torch": torch.__version__, "transformers": transformers.__version__, "peft": peft.__version__},
                           "device": [torch.cuda.get_device_name(i) for i in range(torch.cuda.device_count())] if cuda else "cpu", "gpus": world, "evals": [], "losses": []}
    a.out.mkdir(parents=True, exist_ok=True)
    resume, step, best = a.out / "resume.pt", 0, -1.0
    names = [n for n, p in model.named_parameters() if p.requires_grad]
    if a.start and not resume.exists():
        load_start(names, params, a.start)
        print(f"{a.start}에서 시작한다", flush=True)
    if resume.exists():
        state = torch.load(resume, map_location="cpu", weights_only=True)
        if not same_setup(json.loads(state["setup"]), setup):
            raise SystemExit(f"{resume}은 다른 설정이나 자료로 학습한 것이다. --out을 새 폴더로 바꾼다")
        with torch.no_grad():
            for name, p in zip(names, params):
                p.copy_(state["lora"][name])
        optimizer.load_state_dict(state["optimizer"])
        if state["scaler"] and scaler.is_enabled():  # bf16으로 하던 것을 fp16 GPU로 옮기면 비어 있다
            scaler.load_state_dict(state["scaler"])
        step, best, log["evals"], log["losses"] = state["step"], state["best"], state["evals"], state["losses"]
        print(f"{step}단계부터 이어서 한다", flush=True)

    def save_state() -> None:
        if rank:
            return
        lora = {n: p.detach().cpu() for n, p in zip(names, params)}
        tmp = resume.with_suffix(".tmp")
        torch.save({"setup": json.dumps(setup, sort_keys=True), "lora": lora, "optimizer": optimizer.state_dict(), "scaler": scaler.state_dict(), "step": step, "best": best, "evals": log["evals"], "losses": log["losses"]}, tmp)
        tmp.replace(resume)

    def write_log() -> None:
        if cuda:
            used = [torch.cuda.max_memory_allocated(i) for i in range(torch.cuda.device_count())]
            log["peak_gb"] = [round(max(x) / 2**30, 2) for x in zip(*gather(used))]
        if rank:
            return
        (a.out / "train_log.json").write_text(json.dumps(log, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    def score() -> None:
        nonlocal best
        result = {"step": step, **evaluate(model, val, device)}
        log["evals"].append(result)
        if rank:
            return
        print(json.dumps(result, ensure_ascii=False), flush=True)
        if result["exact"] > best:
            best = result["exact"]
            if step:
                model.save_pretrained(a.out / "best")
        if step:  # 채점한 때의 모델은 가장 좋은 것이 아니어도 남긴다. score.json을 마지막에 적어 다 적혔다는 표시로 쓴다
            kept = a.out / f"steps/{step:05}"
            model.save_pretrained(kept)
            (kept / "score.json").write_text(json.dumps({**result, "total_steps": total, "epoch": round(step / per_epoch, 2)}, ensure_ascii=False) + "\n", encoding="utf-8")

    if step == 0:
        score()  # 학습 전
        best = -1.0
    train_began, first = time.time(), step
    while step < total:
        epoch, pos = divmod(step, per_epoch)
        order = random.Random(a.seed + epoch).sample(range(len(train)), len(train))
        batch = order[pos * a.accum : (pos + 1) * a.accum]
        for group in optimizer.param_groups:
            group["lr"] = lr_at(step, total, a.lr)
        loss_sum = 0.0
        # 긴 질문이 한 GPU에 몰리지 않게 길이 순서로 번갈아 맡는다. 기울기는 더하므로 순서가 바뀌어도 같다
        for i in batch if world == 1 else sorted(batch, key=lambda x: (len(train[x]["ids"]), x))[rank::world]:
            logits, gold = answer_logits(model, train[i], device)
            loss = torch.nn.functional.cross_entropy(logits, gold)
            scaler.scale(loss / len(batch)).backward()
            loss_sum += loss.item()
        add_grads(params)
        loss_sum = sum(gather(loss_sum))
        scaler.unscale_(optimizer)
        torch.nn.utils.clip_grad_norm_(params, 1.0)
        scaler.step(optimizer)
        scaler.update()
        optimizer.zero_grad(set_to_none=True)
        step += 1
        log["losses"].append(round(loss_sum / len(batch), 4))
        log["sec_per_step"] = round((time.time() - train_began) / (step - first), 2)
        if rank == 0 and (step % 10 == 0 or step == total or step == first + 1):
            print(f"{step}/{total} loss {log['losses'][-1]} {log['sec_per_step']}초/단계", flush=True)
        done = step % per_epoch == 0 or step == total or bool(a.score_every and step % per_epoch % a.score_every == 0)
        if done:
            score()
        out_of_time = bool(a.max_hours) and any(gather(time.time() - began > a.max_hours * 3600))
        if done or out_of_time or step % a.save_every == 0:
            save_state()
            write_log()
        if out_of_time and step < total:
            print("시간이 다 되어 멈춘다. 같은 명령으로 이어서 한다", flush=True)
            return 3
    write_log()
    if rank:
        return 0
    print(f"가장 좋은 것: {a.out / 'best'} (확인용 {best:.1%})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
