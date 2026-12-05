"""Run locally with python -m shanhe.app.server."""

from __future__ import annotations

import asyncio
import base64
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from io import BytesIO
import json
import os
from pathlib import Path
import sqlite3
from time import time
from uuid import uuid4

from fastapi import FastAPI, Header, HTTPException, Query
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .assets import upload_artifact_path


ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "shanhe" / "web"
DATA = Path(os.getenv("SHANHE_DATA_ROOT", ROOT / "xuxiake-data")).resolve()
RUNTIME = Path(os.getenv("SHANHE_RUNTIME", ROOT / "shanhe" / "runtime")).resolve()
DEMO_ONLY = os.getenv("SHANHE_DEMO_ONLY") == "1"
os.environ.setdefault("SHANHE_DATA_ROOT", str(DATA))
os.environ.setdefault("SHANHE_ASSET_DIR", str(RUNTIME / "geo"))
POOL = ThreadPoolExecutor(max_workers=1, thread_name_prefix="geo-agent")
app = FastAPI(title="山河有迹 / 本地工作台")
app.mount("/web", StaticFiles(directory=WEB, check_dir=False), name="web")


def read_json(path):
    return json.loads(path.read_bytes())


@lru_cache
def data_file(name):
    return read_json(DATA / name)


@lru_cache
def get_retriever(semantic=False):
    from shanhe.retrieval import Retriever

    neural = None
    if semantic and not DEMO_ONLY and (python := os.environ.get("SHANHE_RETRIEVAL_PYTHON")):
        from .neural_bridge import NeuralProcess

        models = os.environ.get("SHANHE_RETRIEVAL_MODELS", str(RUNTIME / "retrieval-models"))
        neural = NeuralProcess(python, models, RUNTIME / "retrieval-cache")
    index = RUNTIME / "retrieval"
    if semantic:
        prepare_visual_assets(index)
    return Retriever(DATA, index, neural=neural)


def prepare_visual_assets(index):
    geo = get_geo()
    manifest = []
    for asset_id, item in geo.assets.items():
        if item.get("kind") not in {"candidate_map", "satellite_preview", "dem_preview", "hillshade", "preview", "sentinel_rgb"}:
            # Preview type labels can vary by source and tool version.
            if not (asset_id.endswith("-preview") or asset_id.endswith("-hillshade")):
                continue
        try:
            path = geo.artifact_path(asset_id)
        except (ValueError, OSError):
            continue
        if path.suffix.lower() not in {".png", ".jpg", ".jpeg", ".webp"}:
            continue
        manifest.append({
            "id": asset_id, "title": item.get("title") or asset_id, "path": str(path),
            "kind": item.get("kind"), "bbox": item.get("bbox"), "source": item.get("source"),
        })
    index.mkdir(parents=True, exist_ok=True)
    target = index / "visual-assets.json"
    pending = target.with_suffix(".stage")
    pending.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
    pending.replace(target)


def get_geo():
    from shanhe.geo import GeoTools

    return GeoTools(data_root=str(DATA), asset_dir=os.environ["SHANHE_ASSET_DIR"])


class RunRequest(BaseModel):
    prompt: str = Field(min_length=2, max_length=1400)
    bbox: list[float] | None = None
    years: list[int] | None = None
    image_base64: str | None = Field(default=None, max_length=8_500_000)
    fixed_9b: bool = False


class RunStore:
    def __init__(self, target):
        target.parent.mkdir(parents=True, exist_ok=True)
        self.target = target
        with self.connect() as connection:
            connection.execute("pragma journal_mode=wal")
            connection.execute(
                "create table if not exists runs (id text primary key, status text, started real, result text, cancelled int default 0)"
            )
            connection.execute(
                "create table if not exists events (seq integer primary key, run text, name text, payload text, created real)"
            )
            connection.execute("create index if not exists event_run on events (run, seq)")

    def connect(self):
        return sqlite3.connect(self.target, timeout=15)

    def create(self, run):
        with self.connect() as connection:
            connection.execute("insert into runs(id, status, started) values (?, ?, ?)", (run, "queued", time()))

    def get(self, run):
        with self.connect() as connection:
            row = connection.execute("select status, started, result, cancelled from runs where id=?", (run,)).fetchone()
        if not row:
            raise HTTPException(404, "任务不存在。")
        return {"id": run, "status": row[0], "started": row[1], "result": json.loads(row[2]) if row[2] else None, "cancelled": bool(row[3])}

    def set(self, run, status, result=None):
        with self.connect() as connection:
            connection.execute(
                "update runs set status=?, result=? where id=?", (status, json.dumps(result, ensure_ascii=False), run)
            )

    def cancel(self, run):
        with self.connect() as connection:
            connection.execute("update runs set cancelled=1 where id=?", (run,))

    def event(self, run, name, data):
        with self.connect() as connection:
            connection.execute(
                "insert into events(run, name, payload, created) values (?, ?, ?, ?)",
                (run, name, json.dumps(data, ensure_ascii=False), time()),
            )

    def events(self, run, after=0):
        with self.connect() as connection:
            rows = connection.execute("select seq, name, payload, created from events where run=? and seq>? order by seq", (run, after))
            return [{"id": seq, "type": name, "data": json.loads(data), "time": timestamp} for seq, name, data, timestamp in rows]


@lru_cache
def store():
    return RunStore(RUNTIME / "events.sqlite")


def save_image(encoded, run):
    if not encoded:
        return None
    from PIL import Image
    try:
        data = base64.b64decode(encoded, validate=True)
        with Image.open(BytesIO(data)) as image:
            if image.width * image.height > 30_000_000:
                raise ValueError("图片超过像素限制。")
            image.thumbnail((1600, 1600))
            target = RUNTIME / "uploads" / (run + ".png")
            target.parent.mkdir(parents=True, exist_ok=True)
            image.convert("RGB").save(target)
            return str(target)
    except (ValueError, OSError) as error:
        raise HTTPException(422, "图片无法读取。") from error


def error_details(error):
    nested = getattr(error, "exceptions", ())
    if nested:
        return " · ".join(dict.fromkeys(error_details(item) for item in nested))[:1800]
    from .flow import concise_error

    return concise_error(error)


def run_job(run, query):
    records = store()

    def emit(name, data):
        records.event(run, name, data)

    records.set(run, "running")
    try:
        from .flow import Flow

        flow = Flow(get_retriever(True), get_geo(), RUNTIME, emit, lambda: records.get(run)["cancelled"])
        state = asyncio.run(flow.run(run, query))
        verified = flow.verified_facts(state)
        if verified:
            state['draft']['claims'] = [*verified, *state['draft']['claims']][:8]
            emit('verified_facts', {'claims': verified})
        result = {
            "report": state["draft"], "evidence": state["evidence"],
            "locations": {"type": "FeatureCollection", "features": state["locations"]},
            "history": state["history"], "model": state["active_model"],
        }
        status = "partial" if state.get("partial") or not state['draft']['claims'] else "completed"
        records.set(run, status, result)
        emit("finish", {"status": status, "claims": len(result["report"]["claims"])})
    except asyncio.CancelledError:
        records.set(run, "cancelled")
        emit("finish", {"status": "cancelled"})
    except Exception as error:
        detail = error_details(error)
        if "127.0.0.1" in detail or "connect" in detail.lower():
            detail = f"本地模型或工具连接失败。{detail}"
        records.set(run, "failed", {"detail": detail})
        emit("finish", {"status": "failed", "detail": detail})


@app.get("/")
def page():
    return FileResponse(WEB / "index.html")


@app.get("/atlas")
def original():
    return FileResponse(DATA / "classmate-materials" / "期末汇报" / "index.html")


@app.get("/atlas/basemap.js", include_in_schema=False)
def original_basemap():
    return FileResponse(DATA / "classmate-materials" / "期末汇报" / "src" / "basemap.js", media_type="text/javascript")


@app.get("/atlas/journey.js", include_in_schema=False)
def original_journey():
    return FileResponse(DATA / "classmate-materials" / "期末汇报" / "src" / "journey.js", media_type="text/javascript")


@app.get("/api/map")
def map_data():
    return {
        "curated": data_file("classmate-selected-places.geojson"),
        "candidates": data_file("museum-xuxiake-candidates.geojson"),
        "playback": data_file("playback-index.json"),
    }


@app.get("/api/chapters")
def chapters():
    return data_file("museum-text/篇章索引.json")["chapters"]


@app.get("/api/chapters/{chapter_id}")
def chapter(chapter_id: str):
    rows = [row for row in get_retriever().sentences.values() if row["chapterId"] == chapter_id]
    if not rows:
        raise HTTPException(404, "篇章不存在。")
    return rows


@app.get("/api/sentences/{sentence_id}")
def sentence(sentence_id: str):
    if sentence_id not in get_retriever().sentences:
        raise HTTPException(404, "原句不存在。")
    return get_retriever().sentences[sentence_id]


@app.get("/api/search")
def search(q: str = Query(min_length=1, max_length=200)):
    return get_retriever().search(q, limit=8)


@app.get("/api/health")
def health():
    if DEMO_ONLY:
        return {"data": DATA.is_dir(), "demo_only": True, "ollama": False,
                "model_available": False, "adapter_ready": False}
    from urllib.request import ProxyHandler, build_opener
    endpoint = os.getenv("SHANHE_OLLAMA_URL", "http://127.0.0.1:11435")
    adapter = os.environ.get("SHANHE_SMALL_ADAPTER")
    adapter_ready = bool(adapter and Path(adapter, "adapter_model.safetensors").is_file())
    try:
        with build_opener(ProxyHandler({})).open(endpoint + "/api/tags", timeout=2) as response:
            models = json.load(response).get("models", [])
        model = os.getenv("SHANHE_LARGE_MODEL", "qwen3.5:9b-q4_K_M")
        return {"data": DATA.is_dir(), "ollama": True, "model_available": any(row.get("name") == model for row in models), "model": model, "adapter_ready": adapter_ready}
    except OSError:
        return {"data": DATA.is_dir(), "ollama": False, "model_available": False, "adapter_ready": adapter_ready}


@app.get("/api/artifacts/{asset_id}")
def artifact(asset_id: str):
    try:
        path = upload_artifact_path(asset_id, RUNTIME / "uploads")
        if path is None and asset_id.startswith("book:"):
            path = next((item["path"] for item in get_retriever(True).visual_assets() if item["id"] == asset_id), None)
        if path is None:
            path = get_geo().artifact_path(asset_id)
        if not path or Path(path).suffix.lower() not in {".png", ".jpg", ".jpeg", ".webp"}:
            raise ValueError()
        return FileResponse(path)
    except (LookupError, OSError, ValueError) as error:
        raise HTTPException(404, "影像工件不存在。") from error


@app.post("/api/runs", status_code=202)
def run(request: RunRequest):
    if DEMO_ONLY:
        raise HTTPException(503, "演示模式未接入模型。可打开实测回放查看已保存的运行过程。")
    bbox = request.bbox
    if bbox is not None and (len(bbox) != 4 or not (-180 <= bbox[0] < bbox[2] <= 180 and -90 <= bbox[1] < bbox[3] <= 90)):
        raise HTTPException(422, "范围需要四个有效的 WGS84 经纬度值。")
    if request.years is not None and (len(request.years) != 2 or request.years[0] > request.years[1]):
        raise HTTPException(422, "年份需要按起止顺序填写。")
    identifier = uuid4().hex
    image = save_image(request.image_base64, identifier)
    store().create(identifier)
    query = request.model_dump(exclude={"image_base64"})
    query["input_image"] = image
    POOL.submit(run_job, identifier, query)
    return {"id": identifier, "status": "queued"}


@app.get("/api/runs/{run_id}")
def get_run(run_id: str):
    return store().get(run_id)


@app.get("/api/runs/{run_id}/replay")
def replay(run_id: str):
    return {"run": store().get(run_id), "events": store().events(run_id)}


@app.post("/api/runs/{run_id}/cancel")
def cancel(run_id: str):
    store().get(run_id)
    store().cancel(run_id)
    return {"cancelled": True}


@app.get("/api/runs/{run_id}/events")
def stream(run_id: str, after: int = 0, last_event_id: int = Header(default=0)):
    store().get(run_id)

    async def event_stream():
        cursor = max(after, last_event_id)
        while True:
            rows = await asyncio.to_thread(store().events, run_id, cursor)
            for event in rows:
                cursor = event["id"]
                yield f"id: {cursor}\ndata: {json.dumps(event, ensure_ascii=False)}\n\n"
                if event["type"] == "finish":
                    return
            status = (await asyncio.to_thread(store().get, run_id))["status"]
            if not rows and status in ("completed", "partial", "failed", "cancelled"):
                yield f"data: {json.dumps({'type': 'finish', 'data': {'status': status}})}\n\n"
                return
            await asyncio.sleep(0.45)

    return StreamingResponse(event_stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("shanhe.app.server:app", host="127.0.0.1", port=int(os.getenv("SHANHE_PORT", "8765")))
