"""JSON-lines interface for the trained NF4 adapter, hosted in its CUDA environment."""

import argparse
from contextlib import redirect_stdout
import json
import os
from pathlib import Path
import sys


def emit(record):
    sys.stdout.buffer.write(json.dumps(record, ensure_ascii=False).encode("utf-8") + b"\n")
    sys.stdout.buffer.flush()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--adapter", required=True, type=Path)
    parser.add_argument("--variant", choices=("qwen35", "qwen3vl"), default="qwen35")
    parser.add_argument("--model-path", type=Path)
    args = parser.parse_args()

    with redirect_stdout(sys.stderr):
        import torch
        from shanhe.train.modeling import add_adapter, encode, load_base

        total_mib = torch.cuda.get_device_properties(0).total_memory / 2**20
        cap_b = float(os.getenv("SHANHE_SMALL_GPU_MIB", "7552"))
        torch.cuda.set_per_process_memory_fraction(min(1.0, cap_b / total_mib), device=0)
        processor, base, precision = load_base(args.variant, args.model_path)
        model = add_adapter(base, None, args.adapter, trainable=False)
    emit({"ready": True, "precision": precision, "checkpoint": args.adapter.name})

    for line in sys.stdin.buffer:
        try:
            request = json.loads(line)
            messages = [
                {"role": "system", "content": request["instruction"]},
                {"role": "user", "content": request["context"] + "\nJSON schema:\n" +
                 json.dumps(request["schema"], ensure_ascii=False, separators=(",", ":"))},
            ]
            with redirect_stdout(sys.stderr), torch.inference_mode():
                inputs = encode(processor, messages, max_tokens=4096)
                budget = min(max(int(request["max_tokens"]), 1), 1160)
                result = model.generate(**inputs, max_new_tokens=budget, do_sample=False, use_cache=True)
                decoded = processor.tokenizer.decode(result[0, inputs["input_ids"].shape[-1]:], skip_special_tokens=True)
            emit({"content": decoded})
        except Exception as error:
            emit({"error": str(error) or repr(error)})


if __name__ == "__main__":
    main()
