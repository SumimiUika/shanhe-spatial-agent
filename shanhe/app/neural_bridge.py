"""Run CPU retrieval in the project's separate model environment."""

from contextlib import redirect_stdout
import json
import os
from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[2]
METHODS = {"text_candidates", "rerank_text", "visual"}


class NeuralProcess:
    def __init__(self, python, model_dir, cache_dir):
        self.python = Path(python).resolve()
        self.model_dir = Path(model_dir).resolve()
        self.cache_dir = Path(cache_dir).resolve()

    def _call(self, method, *args, **kwargs):
        env = dict(os.environ)
        env.update({"CUDA_VISIBLE_DEVICES": "", "HF_HUB_OFFLINE": "1", "TOKENIZERS_PARALLELISM": "false"})
        env.setdefault("OMP_NUM_THREADS", "5")
        env.setdefault("MKL_NUM_THREADS", "5")
        local_lib = Path(os.environ.get("SHANHE_RETRIEVAL_LIB", self.model_dir.parent / "retrieval-lib"))
        if local_lib.is_dir():
            env["PYTHONPATH"] = os.pathsep.join(
                filter(None, [str(local_lib.resolve()), env.get("PYTHONPATH")])
            )
        process = subprocess.run(
            [str(self.python), "-m", "shanhe.app.neural_bridge", str(self.model_dir), str(self.cache_dir)],
            cwd=ROOT, env=env, encoding="utf-8",
            input=json.dumps({"method": method, "args": args, "kwargs": kwargs}, ensure_ascii=False, default=os.fspath),
            capture_output=True, timeout=1200,
        )
        if process.returncode:
            raise RuntimeError(process.stderr.strip()[-1700:] or "Neural retrieval worker failed.")
        return json.loads(process.stdout)

    def text_candidates(self, query, docs):
        return self._call("text_candidates", query, docs)

    def rerank_text(self, text, documents):
        return self._call("rerank_text", text, documents)

    def visual(self, text, image, assets, limit=8, text_documents=()):
        return self._call("visual", text, image, assets, limit=limit, text_documents=text_documents)


def worker(model_dir, cache_dir):
    from shanhe.neural_retrieval import NeuralRetrieval

    request = json.loads(sys.stdin.buffer.read())
    method = request["method"]
    if method not in METHODS:
        raise ValueError(f"Unsupported retrieval operation {method}")
    with redirect_stdout(sys.stderr):
        model = NeuralRetrieval(model_dir, cache_dir, device="cpu")
        result = getattr(model, method)(*request["args"], **request["kwargs"])
    sys.stdout.buffer.write(json.dumps(result, ensure_ascii=False).encode("utf-8"))


if __name__ == "__main__":
    worker(*sys.argv[1:])
