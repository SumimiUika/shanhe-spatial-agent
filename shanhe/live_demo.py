"""Run demonstration questions through the live FastAPI workbench."""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path
from urllib.request import Request, urlopen


CASES = {
    'huangshan': {'prompt': '分别检索《游黄山日记》和《后游黄山日记》，比较徐霞客1616年与1618年的观察，按实际原句引用。'},
    'guilin': {'prompt': '研究徐霞客在桂林七星岩与栖霞洞的记录。联查史料、真实 DEM 和 Sentinel-2，请用 Code Agent 生成并执行可重放脚本，裁剪并计算框选区坡度与有效覆盖，再观察影像和核验结论。',
               'bbox': [110.19, 25.20, 110.35, 25.34]},
    'dali': {
        'prompt': (
            '大理古城东街的两条《滇游日记》候选点，如何与苍山至洱海的现代地形同图对读？'
            '请按以下顺序安排六位专业智能体。史料 historian 用 RAG 查上下文，再用 lookup_sentence 查东街原句 dian-9:s-193 和 dian-10:s-218。'
            '数据 data 用 asset_info 核对 dali-dem 与 dali-hillshade 的来源。'
            '空间 spatial 用 spatial_query 按框筛选点并保留经纬度和原句。'
            '影像 vision 观察大理晕渲，用 crop_image 截取山地到平缓地带，图像比例框 [0.12,0.25,0.85,0.78]。'
            '代码 code 编译并执行裁剪与平均坡度统计，列出有效像元和投影。'
            '制图 cartographer 调用 spatial_query 整理原句候选点和研究区入图，设计图例区分历史候选点与现代地形。'
            '综合与核验分别检查原句出处、数据年代与结果单位。'
        ),
        'bbox': [100.08, 25.65, 100.25, 25.78],
    },
}


def request(base, route, payload=None):
    headers = {'Content-Type': 'application/json; charset=utf-8'}
    data = json.dumps(payload, ensure_ascii=False).encode() if payload is not None else None
    with urlopen(Request(base + route, data=data, headers=headers), timeout=20) as response:
        return json.load(response)


def run(base, runtime, names, export=None):
    runtime.mkdir(parents=True, exist_ok=True)
    cases = []
    for name in names:
        payload = CASES[name]
        cases.append({'case': name, 'response': request(base, '/api/runs', payload)})
    (runtime / 'live-case-runs.json').write_text(json.dumps(cases, ensure_ascii=False, indent=2), encoding='utf-8')
    pending = {row['response']['id']: row['case'] for row in cases}
    last_status = {}
    started = time.monotonic()
    while pending:
        for run_id, name in list(pending.items()):
            result = request(base, f'/api/runs/{run_id}')
            status = result['status']
            if last_status.get(run_id) != status:
                print(name, run_id, status, flush=True)
                last_status[run_id] = status
            if status not in ('queued', 'running'):
                if export and status in ('completed', 'partial'):
                    replay = request(base, f'/api/runs/{run_id}/replay')
                    replay['request'] = CASES[name]
                    export.mkdir(parents=True, exist_ok=True)
                    (export / f'{name}-execution.json').write_text(
                        json.dumps(replay, ensure_ascii=False, indent=2), encoding='utf-8',
                    )
                del pending[run_id]
        if pending and time.monotonic() - started > 900:
            raise TimeoutError(f'Live demo still active after the wait: {pending}')
        if pending:
            time.sleep(4)
    return cases


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--url', default='http://127.0.0.1:8765')
    parser.add_argument('--runtime', type=Path, default=Path(__file__).resolve().parent / 'runtime')
    parser.add_argument('--case', action='append', choices=CASES)
    parser.add_argument('--export', type=Path, help='write the full replay and original question per completed case')
    args = parser.parse_args()
    run(args.url, args.runtime, args.case or CASES, args.export)
