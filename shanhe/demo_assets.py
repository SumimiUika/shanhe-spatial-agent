"""Render the architecture graphic and export live-case evidence for recording."""

from __future__ import annotations

import argparse
import json
import sqlite3
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


RUNTIME = Path(__file__).resolve().parent / 'runtime'


def font(size):
    for path in (Path('C:/Windows/Fonts/msyh.ttc'), Path('/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc')):
        if path.is_file():
            return ImageFont.truetype(str(path), size)
    raise FileNotFoundError('Install a CJK font to render the Chinese figure')


def architecture(path):
    canvas = Image.new('RGB', (1680, 920), '#f3f1e6')
    draw = ImageDraw.Draw(canvas)
    draw.text((70, 48), '山河有迹', font=font(54), fill='#213b31')
    draw.text((73, 118), '历史地理多 Agent 协作与证据流', font=font(27), fill='#526a5a')

    def box(x, y, width, height, title, subtitle, dark=False):
        draw.rounded_rectangle((x, y, x + width, y + height), 16, fill='#25483a' if dark else '#fdfaf2', outline='#afbdad', width=2)
        draw.text((x + 20, y + 17), title, font=font(27), fill='#f6f5e9' if dark else '#243e32')
        draw.text((x + 20, y + 59), subtitle, font=font(18), fill='#e2ebdc' if dark else '#526b5b')

    def arrow(points, color='#718975'):
        draw.line(points, fill=color, width=3)
        (x0, y0), (x, y) = points[-2:]
        dx, dy = x - x0, y - y0
        length = (dx * dx + dy * dy) ** .5
        ux, uy = dx / length, dy / length
        draw.polygon([(x, y), (x - 12 * ux + 5 * uy, y - 12 * uy - 5 * ux),
                      (x - 12 * ux - 5 * uy, y - 12 * uy + 5 * ux)], fill=color)

    box(70, 195, 285, 98, '地图 · 原文 · 上传图', '用户问题、历史日期、研究区')
    box(470, 195, 705, 98, '协调 Agent / LangGraph', '按需派发子任务 · 4B/9B 路由 · 技能加载', dark=True)
    box(1290, 195, 320, 98, '核验 Agent', '对照原句、CRS、单位与图层来源')
    arrow([(355, 244), (470, 244)])
    arrow([(1175, 244), (1290, 244)])
    roles = [('史料 Agent', '四路 RAG · 原句引用'), ('数据 Agent', '网页、PDF、STAC 与来源'), ('GIS / Code Agent', '可重放投影、裁剪、统计'),
             ('影像 Agent', '全图观察、局部裁图'), ('制图与综合 Agent', '图层、对读与证据跳转')]
    for index, (title, detail) in enumerate(roles):
        x = 70 + 312 * index
        box(x, 407, 292, 99, title, detail)
        arrow([(x + 146, 352), (x + 146, 407)])
        arrow([(x + 146, 506), (x + 146, 566)])
    draw.line((216, 352, 1464, 352), fill='#718975', width=3)
    arrow([(824, 293), (824, 352)])
    arrow([(1450, 293), (1450, 326), (1070, 326), (1070, 352)], '#a46948')
    draw.text((1330, 304), '定向返工', font=font(18), fill='#7d543e')
    box(70, 566, 1540, 107, '共享地理状态与 MCP 执行记录', '原句和关联 ID   /   研究区与 CRS   /   图层、原始来源与工件哈希   /   工具输出和核验反馈', dark=True)
    arrow([(452, 673), (452, 741)])
    arrow([(1226, 673), (1226, 741)])
    box(70, 741, 755, 104, '离线优化', '真实执行与反馈 → 轨迹核验 → 4-bit QLoRA → 偏好与自蒸馏实验')
    box(854, 741, 756, 104, '地理证据展示', '原版离线回顾 · 黄山重游对读 · 桂林 DEM 与 Sentinel-2 图层')
    canvas.save(path)


def export_cases(runtime, output):
    manifest = runtime / 'live-case-runs.json'
    if not manifest.exists():
        return
    cases = json.loads(manifest.read_bytes())
    with sqlite3.connect(runtime / 'events.sqlite') as db:
        for case in cases:
            run_id = case['response']['id']
            status, result = db.execute('SELECT status,result FROM runs WHERE id=?', (run_id,)).fetchone()
            events = [{'event': name, 'data': json.loads(payload), 'time': when} for name, payload, when in
                      db.execute('SELECT name,payload,created FROM events WHERE run=? ORDER BY seq', (run_id,))]
            record = {'id': run_id, 'case': case['case'], 'status': status, 'result': json.loads(result) if result else None, 'events': events}
            (output / f'{case["case"]}-execution.json').write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding='utf-8')


def export_revisit(output):
    from .retrieval import records, source_text
    from .trajectories import DATA, read_rows

    visits = [row for row in records(DATA / 'museum-extras' / '名山重游对照.json') if row['topicId'] == 'huangshan']
    corpus = read_rows(DATA / 'museum-text' / '逐句文白语料.jsonl')
    extracted = {row['chapterId']: [item for item in corpus if item['chapterId'] == row['chapterId'] and source_text(item['original'])] for row in visits}
    common = next((name for name in ('天都峰', '天都', '莲花峰', '莲花', '温泉') if all(any(name in item['original'] for item in entries) for entries in extracted.values())), None)
    lines = ['# 黄山两次考察对读', '', '| 篇章 | 起讫 | 日记日 | 里程 |', '| --- | --- | --- | --- |']
    for visit in visits:
        lines.append(f'| [{visit["chapter"]}]({visit["sourceUrl"]}) | {visit["起"]} 至 {visit["讫"]} | {visit["日记日"]} | {visit["行程里"]} |')
    if common:
        lines.extend(['', f'## 两次记录中的{common}', ''])
        for visit in visits:
            sentence = next(item for item in extracted[visit['chapterId']] if common in item['original'])
            lines.append(f'- {sentence["year"]} 年《{visit["chapter"]}》　{sentence["original"]} [原句]({sentence["sourceSentenceUrl"]})')
    (output / '黄山对读.md').write_text('\n'.join(lines) + '\n', encoding='utf-8')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--runtime', type=Path, default=RUNTIME)
    args = parser.parse_args()
    target = args.runtime / 'release' / 'demo'
    target.mkdir(parents=True, exist_ok=True)
    architecture(target / 'architecture.png')
    export_cases(args.runtime, target)
    export_revisit(target)
    print(target)
