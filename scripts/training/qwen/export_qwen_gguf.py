#!/usr/bin/env python3
"""배운 것(LoRA)을 바탕 모델에 합치고, GGUF Q4_K_M으로 줄이고, Ollama에 등록할 Modelfile을 만든다 (계획 5절).

  python export_qwen_gguf.py --base models/Qwen3.5-4B --adapter runs/qwen4b_v1/best --llama-cpp <llama.cpp 폴더> --out models/a7-qwen3.5-4b-v1
  cd models/a7-qwen3.5-4b-v1 && ollama create a7-qwen3.5-4b:v1 -f Modelfile

--adapter를 빼면 바탕 모델을 그대로 바꾼다. 학습하기 전에 이 길이 열리는지 볼 때 쓴다.
가중치 파일을 하나씩 읽어 합치므로 9B도 메모리 16GB로 된다. --llama-cpp에는 llama-quantize가 있어야 한다(빌드하거나, 윈도우 배포본을 bin/에 푼다).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

# train_qwen_lora.chat_prefix()와 같은 글. think=false일 때 빈 생각 자리를 붙인다
MODELFILE = '''FROM ./{gguf}
TEMPLATE """<|im_start|>user
{{{{ .Prompt }}}}<|im_end|>
<|im_start|>assistant
<think>

</think>

"""
PARAMETER stop "<|im_end|>"
PARAMETER temperature 0
PARAMETER num_ctx 4096
'''


def base_name(lora_name: str) -> str:
    """LoRA의 이름을 바탕 모델 파일의 이름으로 바꾼다. 파일에는 글을 다루는 부분이 language_model 아래에 있다."""
    name = lora_name.removeprefix("base_model.model.")
    return name.replace("model.layers.", "model.language_model.layers.", 1) + ".weight"


def read_adapter(folder: Path) -> tuple[dict, float]:
    from safetensors.torch import load_file

    cfg = json.loads((folder / "adapter_config.json").read_text())
    if cfg.get("use_rslora") or cfg.get("use_dora") or cfg.get("bias", "none") != "none":
        raise SystemExit("보통의 LoRA만 합칠 수 있다")
    parts: dict[str, dict] = {}
    for key, tensor in load_file(folder / "adapter_model.safetensors").items():
        name, side = key.removesuffix(".weight").rsplit(".", 1)
        parts.setdefault(base_name(name), {})[side] = tensor
    return parts, cfg["lora_alpha"] / cfg["r"]


def merge(base: Path, adapter: Path, out: Path) -> int:
    """합친 층의 수. 못 찾은 층이 있으면 멈춘다. 조용히 넘어가면 배운 것이 일부만 들어간다."""
    import torch
    from safetensors import safe_open
    from safetensors.torch import save_file

    parts, scale = read_adapter(adapter)
    out.mkdir(parents=True, exist_ok=True)
    left = set(parts)
    for shard in sorted(base.glob("*.safetensors")):
        tensors = {}
        with safe_open(shard, framework="pt") as f:
            for name in f.keys():
                w = f.get_tensor(name)
                if name in parts:
                    delta = parts[name]["lora_B"].float() @ parts[name]["lora_A"].float() * scale
                    w = (w.float() + delta).to(w.dtype)
                    left.discard(name)
                tensors[name] = w
            meta = f.metadata()
        save_file(tensors, out / shard.name, metadata=meta)
        del tensors
    if left:
        raise SystemExit(f"바탕 모델에 없는 층 {len(left)}개: {sorted(left)[:3]}")
    for f in base.iterdir():
        if f.is_file() and f.suffix != ".safetensors":
            shutil.copy2(f, out / f.name)
    return len(parts)


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while block := f.read(1 << 22):
            h.update(block)
    return h.hexdigest()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", type=Path, required=True, help="Hugging Face에서 받은 바탕 모델 폴더")
    ap.add_argument("--adapter", type=Path, default=None)
    ap.add_argument("--llama-cpp", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--quant", default="Q4_K_M")
    ap.add_argument("--keep", action="store_true", help="합친 원본과 줄이기 전 GGUF를 지우지 않는다")
    a = ap.parse_args(argv)
    quantize = next((p for p in (a.llama_cpp / "build/bin/llama-quantize", a.llama_cpp / "build/bin/Release/llama-quantize.exe", a.llama_cpp / "llama-quantize", a.llama_cpp / "bin/llama-quantize.exe") if p.exists()), None)
    if quantize is None:
        raise SystemExit("llama-quantize가 없다. llama.cpp를 먼저 빌드한다")
    a.out.mkdir(parents=True, exist_ok=True)
    source, merged = a.base, a.out / "merged"
    if a.adapter:
        print(f"{merge(a.base, a.adapter, merged)}개 층을 합쳤다", flush=True)
        source = merged
    big, small = a.out / "model-bf16.gguf", a.out / f"model-{a.quant}.gguf"
    subprocess.run([sys.executable, str(a.llama_cpp / "convert_hf_to_gguf.py"), str(source), "--outtype", "bf16", "--outfile", str(big)], check=True)
    subprocess.run([str(quantize), str(big), str(small), a.quant], check=True)
    (a.out / "Modelfile").write_text(MODELFILE.format(gguf=small.name), encoding="utf-8")
    info = {"base": str(a.base), "adapter_sha256": sha256(a.adapter / "adapter_model.safetensors") if a.adapter else None, "gguf": small.name, "gguf_sha256": sha256(small), "size_gb": round(small.stat().st_size / 1e9, 2)}
    (a.out / "export.json").write_text(json.dumps(info, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if not a.keep:  # 둘 다 이 명령이 방금 만든 것이다
        big.unlink()
        if a.adapter:
            shutil.rmtree(merged)
    print(json.dumps(info, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
