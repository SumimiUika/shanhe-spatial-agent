"""Local MCP service. Tool execution may outlive a single model call."""

import ast
import json
import os
from functools import lru_cache
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from mcp.server.fastmcp import FastMCP

from shanhe.geo import GeoTools
from shanhe.source_reader import read_source as read_public_source
from shanhe.retrieval import source_text
from .assets import crop_upload


server = FastMCP("山河有迹地理工具")


@lru_cache
def geo():
    return GeoTools(
        data_root=os.environ.get("SHANHE_DATA_ROOT"),
        asset_dir=os.environ.get("SHANHE_ASSET_DIR"),
    )


@server.tool()
def lookup_sentence(sentence_id: str) -> dict:
    """Get an original diary sentence and its translation state by source ID."""
    return geo().call("lookup_sentence", {"sentence_id": sentence_id})


@server.tool()
def lookup_passage(paragraph_id: str) -> dict:
    """Get a complete historical paragraph (:d- ID), with original source sentence IDs and years."""
    tools = geo()
    rows = [row for row in tools.sentences.values() if row.get('paragraphId') == paragraph_id and source_text(row['original'])]
    if not rows:
        raise ValueError(f'Unknown paragraph: {paragraph_id}')
    return {'id': paragraph_id, 'chapter': rows[0]['chapter'], 'chapter_id': rows[0]['chapterId'],
            'years': sorted({row['year'] for row in rows if row.get('year')}),
            'hits': [tools.lookup_sentence(row['id']) for row in rows]}


@server.tool()
def search_diary(query: str, chapter_id: str | None = None, limit: int = 8) -> dict:
    """Find original records in the corpus. Return the source's evidence IDs."""
    return geo().call("search_diary", {"query": query, "chapter_id": chapter_id, "limit": limit})


@server.tool()
def spatial_query(bbox: list[float], chapter_id: str | None = None, year: int | None = None, limit: int = 50) -> dict:
    """Find mapped candidates in WGS84 [west, south, east, north]."""
    return geo().call("spatial_query", {"bbox": bbox, "chapter_id": chapter_id, "year": year, "limit": limit})


@server.tool()
def buffer_points(center_id: str, radius_m: float, chapter_id: str | None = None, limit: int = 50) -> dict:
    """Project to metres and find mapped points within a radius of a known point."""
    return geo().call("buffer_points", {"center_id": center_id, "radius_m": radius_m, "chapter_id": chapter_id, "limit": limit})


@server.tool()
def asset_info(asset_id: str) -> dict:
    """Read provenance, coverage and processing details of a local project dataset."""
    return geo().call("asset_info", {"asset_id": asset_id})


@server.tool()
def list_assets(bbox: list[float] | None = None) -> dict:
    """List prepared data and images, optionally intersecting the WGS84 study area."""
    records = []
    for identifier, asset in geo().assets.items():
        bounds = asset.get("bbox")
        if identifier.startswith("crop-"):
            continue
        if bbox is not None and bounds is not None and (
            bounds[0] > bbox[2] or bounds[2] < bbox[0] or bounds[1] > bbox[3] or bounds[3] < bbox[1]
        ):
            continue
        records.append({
            "id": identifier, "kind": asset.get("kind"), "title": asset.get("title"),
            "bbox": bounds, "preview_id": asset.get("preview_id"), "source": asset.get("source"),
        })
    return {"records": records}


@server.tool()
def timeline_days(chapter_id: str, year: int | None = None, limit: int = 50) -> dict:
    """Read source calendar entries for a diary chapter."""
    return geo().call("timeline_days", {"chapter_id": chapter_id, "year": year, "limit": limit})


@server.tool()
def raster_stats(asset_id: str, bbox: list[float] | None = None, band: int = 1) -> dict:
    """Compute statistics of finite, unmasked raster values in the WGS84 region."""
    return geo().call("raster_stats", {"asset_id": asset_id, "bbox": bbox, "band": band})


@server.tool()
def slope_stats(asset_id: str, bbox: list[float] | None = None) -> dict:
    """Measure slope in degrees in a projected metric grid, excluding NoData pixels."""
    return geo().call("slope_stats", {"asset_id": asset_id, "bbox": bbox})


@server.tool()
def clip_raster(asset_id: str, bbox: list[float]) -> dict:
    """Write a provenance-tracked GeoTIFF clipped to a WGS84 study area."""
    return geo().call("clip_raster", {"asset_id": asset_id, "bbox": bbox})


@server.tool()
def crop_image(asset_id: str, bbox: list[float]) -> dict:
    """Create a cropped image from an existing image asset using normalized pixel bounds."""
    if asset_id == "uploaded-image" and (image := os.environ.get("SHANHE_TASK_UPLOAD")):
        return crop_upload(image, bbox)
    return geo().call("crop_image", {"asset_id": asset_id, "bbox": bbox})


def get_json(url, method="GET", body=None):
    headers = {"User-Agent": "ShanheWorkbench/1.0", "Accept": "application/json"}
    if body is not None:
        headers["Content-Type"] = "application/json"
    with urlopen(Request(url, data=body, headers=headers, method=method), timeout=12) as response:
        return json.loads(response.read(1_500_000))


@server.tool()
def search_sources(query: str, limit: int = 5) -> dict:
    """Search real Crossref records. Results contain bibliographic metadata only."""
    url = "https://api.crossref.org/works?" + urlencode(
        {"query.bibliographic": query[:250], "rows": max(1, min(limit, 8))}
    )
    works = get_json(url)["message"]["items"]
    return {
        "kind": "bibliography",
        "records": [
            {"id": work.get("DOI"), "title": (work.get("title") or [""])[0], "source": work.get("URL")}
            for work in works
        ],
    }


@server.tool()
def read_source(url: str, max_pages: int = 8) -> dict:
    """Read public HTTPS HTML, text, metadata or text-bearing PDF, returning citation metadata."""
    return read_public_source(url, max_pages)


@server.tool()
def search_sentinel(bbox: list[float], date_range: str = "2024-01-01/2025-12-31") -> dict:
    """Search real Sentinel-2 L2A observations with coverage and scene metadata."""
    if len(bbox) != 4 or not (-180 <= bbox[0] < bbox[2] <= 180 and -90 <= bbox[1] < bbox[3] <= 90):
        raise ValueError("Expected WGS84 [west, south, east, north].")
    endpoint = 'https://earth-search.aws.element84.com/v1'
    try:
        data = get_json(endpoint + '/search', method='POST', body=json.dumps({
            'collections': ['sentinel-2-l2a'], 'bbox': bbox, 'datetime': date_range,
            'limit': 5, 'query': {'eo:cloud_cover': {'lt': 20}},
        }).encode())
    except (OSError, TimeoutError) as error:
        cached = [asset for asset in list_assets(bbox)['records'] if asset.get('kind') == 'optical_raster']
        return {'kind': 'modern_observation_catalog', 'mode': 'local_cache', 'network_error': str(error), 'records': cached}
    return {
        "kind": "modern_observation_catalog", "mode": "live_stac",
        "records": [
            {
                "id": item["id"],
                "bbox": item.get("bbox"),
                "datetime": item.get("properties", {}).get("datetime"),
                "cloud_cover": item.get("properties", {}).get("eo:cloud_cover"),
                "source": f"{endpoint}/collections/sentinel-2-l2a/items/{item['id']}",
            }
            for item in data.get("features", [])
        ],
    }


PROGRAM_CALLS = {
    "spatial_query": spatial_query,
    "buffer_points": buffer_points,
    "clip_raster": clip_raster,
    "raster_stats": raster_stats,
    "slope_stats": slope_stats,
}


def run_program(program):
    """Interpret a small, auditable Python subset without eval or imports."""
    if len(program) > 3500:
        raise ValueError("Program exceeds the 3,500-character limit.")
    tree = ast.parse(program, mode="exec")
    if len(tree.body) > 8:
        raise ValueError("Use no more than eight statements.")
    names = {}
    calls = []

    def expression(node):
        if isinstance(node, ast.Name) and node.id in names:
            return names[node.id]
        if isinstance(node, ast.Constant) and isinstance(node.value, (str, int, float, bool, type(None))):
            return node.value
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub) and isinstance(node.operand, ast.Constant):
            return -node.operand.value
        if isinstance(node, (ast.List, ast.Tuple)):
            return [expression(item) for item in node.elts]
        if isinstance(node, ast.Dict):
            return {expression(key): expression(value) for key, value in zip(node.keys, node.values)}
        if isinstance(node, ast.Subscript):
            return expression(node.value)[expression(node.slice)]
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in PROGRAM_CALLS:
            if len(calls) >= 4 or any(keyword.arg is None for keyword in node.keywords):
                raise ValueError("Use at most four GIS calls with explicit arguments.")
            name = node.func.id
            args = [expression(arg) for arg in node.args]
            kwargs = {kw.arg: expression(kw.value) for kw in node.keywords}
            value = PROGRAM_CALLS[name](*args, **kwargs)
            calls.append({"tool": name, "args": args, "kwargs": kwargs, "result": value})
            return value
        raise ValueError(f"Unsupported expression: {type(node).__name__}")

    for statement in tree.body:
        if not isinstance(statement, ast.Assign) or len(statement.targets) != 1 or not isinstance(statement.targets[0], ast.Name):
            raise ValueError("Each statement must assign to a variable.")
        names[statement.targets[0].id] = expression(statement.value)
    if "result" not in names or not calls:
        raise ValueError("Assign the result of a GIS operation to result.")
    return {"kind": "geospatial_calculation", "program": program, "calls": calls, "result": names["result"]}


@server.tool()
def execute_geo_program(program: str) -> dict:
    """Run restricted Python assignments ending in result.
    Whitelist: spatial_query, buffer_points, clip_raster, raster_stats, slope_stats.
    Up to eight assignment statements and four tool calls; no imports, loops, or print.
    Example: area = [110.19,25.20,110.35,25.34]\nresult = slope_stats('guilin-dem', area)
    """
    return run_program(program)


if __name__ == "__main__":
    server.run(transport="stdio")
