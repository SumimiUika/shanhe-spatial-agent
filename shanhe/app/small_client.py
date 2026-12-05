"""Start and release the NF4 adapter worker without importing PyTorch in FastAPI."""

import asyncio
import json
import os
from pathlib import Path
import subprocess


class AdapterWorker:
    def __init__(self, runtime, python, adapter):
        self.runtime = Path(runtime)
        self.python = Path(python).resolve()
        self.adapter = Path(adapter).resolve()
        self.variant = os.getenv("SHANHE_SMALL_VARIANT", "qwen35")
        self.label = "local-nf4-4b/" + self.adapter.name
        self.process = None

    @classmethod
    def configured(cls, runtime):
        python = os.environ.get("SHANHE_SMALL_PYTHON")
        adapter = os.environ.get("SHANHE_SMALL_ADAPTER")
        if python and adapter:
            return cls(runtime, python, adapter)
        return None

    async def _response(self, timeout):
        raw = await asyncio.wait_for(self.process.stdout.readline(), timeout=timeout)
        if not raw:
            raise RuntimeError("4B adapter worker disconnected. Check workbench-4b.stderr.log.")
        data = json.loads(raw)
        if data.get("error"):
            raise RuntimeError(data["error"])
        return data

    async def start(self):
        if self.process and self.process.returncode is None:
            return
        self.runtime.mkdir(parents=True, exist_ok=True)
        args = [
            str(self.python), "-B", "-m", "shanhe.app.small_worker",
            "--adapter", str(self.adapter), "--variant", self.variant,
        ]
        path = os.getenv("SHANHE_SMALL_BASE")
        if path:
            args.extend(["--model-path", path])
        with (self.runtime / "workbench-4b.stderr.log").open("ab") as log:
            self.process = await asyncio.create_subprocess_exec(
                *args, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=log,
                env={**os.environ, "PYTHONUTF8": "1", "HF_HUB_OFFLINE": "1"},
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        if not (await self._response(timeout=120)).get("ready"):
            raise RuntimeError("4B adapter worker didn't confirm checkpoint load.")

    async def generate(self, instruction, schema, context, *, max_tokens):
        await self.start()
        data = {"instruction": instruction, "schema": schema.model_json_schema(), "context": context, "max_tokens": max_tokens}
        self.process.stdin.write(json.dumps(data, ensure_ascii=False).encode("utf-8") + b"\n")
        await self.process.stdin.drain()
        text = (await self._response(timeout=90))["content"].strip()
        if text.startswith("```") and text.endswith("```"):
            text = text.split("\n", 1)[-1][:-3]
        return schema.model_validate_json(text)

    async def close(self):
        process, self.process = self.process, None
        if process is None or process.returncode is not None:
            return
        process.stdin.close()
        try:
            await asyncio.wait_for(process.wait(), timeout=8)
        except TimeoutError:
            process.terminate()
            await process.wait()
