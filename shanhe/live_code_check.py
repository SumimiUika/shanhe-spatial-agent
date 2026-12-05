"""Validate the live Code Agent's previously failing Guilin node."""

import asyncio
import json
from pathlib import Path
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from .app.flow import Flow
from .geo import GeoTools
from .live_demo import CASES
from .replay_geo_case import replay
from .retrieval import Retriever


async def validate(runtime):
    recorded = json.loads(replay(runtime).read_bytes())
    geo = GeoTools()
    events = []
    flow = Flow(Retriever(geo.data_root), geo, runtime, lambda name, data: events.append({'event': name, 'data': data}), lambda: False)
    delegation = recorded['delegation']
    task = {'role': delegation['agent'], 'goal': delegation['goal'], 'input_ids': delegation['input_ids']}
    state = {'prompt': CASES['guilin']['prompt'], 'bbox': recorded['bbox'], 'focus': '桂林七星岩', 'current_task': task,
             'evidence': {}, 'locations': [], 'gaps': [], 'history': [], 'pending': [], 'progress': 0, 'vision_crops': 0}
    params = StdioServerParameters(command=sys.executable, args=['-m', 'shanhe.app.tools'], env={'PYTHONUTF8': '1'})
    try:
        async with stdio_client(params) as (reader, writer), ClientSession(reader, writer) as session:
            flow.mcp = session
            await session.initialize()
            listing = await session.list_tools()
            flow.listed = {tool.name: {'description': tool.description, 'schema': tool.inputSchema} for tool in listing.tools}
            result = await flow.worker(state)
    finally:
        await flow.model.close()
    claims = flow.verified_facts({**state, **result})
    if not claims:
        raise RuntimeError('Live Code Agent returned no verified GIS measurements')
    path = runtime / 'release' / 'demo' / 'guilin-code-live.json'
    path.write_text(json.dumps({'source_run': recorded['source_run'], 'claims': claims, 'events': events,
                                'evidence': result['evidence']}, ensure_ascii=False, indent=2), encoding='utf-8')
    print(path)
    print(json.dumps(claims, ensure_ascii=False))


if __name__ == '__main__':
    asyncio.run(validate(Path(__file__).resolve().parent / 'runtime'))
