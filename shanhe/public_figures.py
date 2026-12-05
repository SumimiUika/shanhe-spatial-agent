"""Draw presentation figures with plain-language labels and measured project outputs."""

from __future__ import annotations

import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps


RUNTIME = Path(__file__).resolve().parent / 'runtime'
INK, GREEN, GOLD, PAPER, MUTE = '#143b34', '#1c6c5e', '#d3a351', '#f7f5eb', '#45635b'
DARK, PALE, RULE = '#0e2b29', '#e5ede3', '#afc1b6'
SIZE = (1700, 950)


def font(size, heavy=False):
    choices = [Path('C:/Windows/Fonts/msyhbd.ttc' if heavy else 'C:/Windows/Fonts/msyh.ttc'),
               Path('/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc' if heavy else '/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc')]
    return ImageFont.truetype(str(next(path for path in choices if path.is_file())), size)


def base(title, description):
    out = Image.new('RGB', SIZE, PAPER)
    draw = ImageDraw.Draw(out)
    draw.rectangle((0, 0, SIZE[0], 14), fill=GREEN)
    draw.text((78, 62), title, font=font(53, True), fill=INK)
    draw.text((80, 137), description, font=font(29), fill=MUTE)
    return out, draw


def box(draw, rect, title, lines, *, dark=False):
    x, y, w, h = rect
    draw.rounded_rectangle((x, y, x + w, y + h), radius=19, fill=DARK if dark else '#fffcf5', outline=GREEN if dark else RULE, width=2)
    draw.text((x + 23, y + 17), title, font=font(32, True), fill='#f7f5eb' if dark else INK)
    for index, line in enumerate(lines):
        draw.text((x + 24, y + 69 + 33 * index), line, font=font(23), fill='#dbe9dc' if dark else MUTE)


def arrow(draw, points, color=GREEN):
    draw.line(points, fill=color, width=4, joint='curve')
    (x0, y0), (x, y) = points[-2:]
    dx, dy = x - x0, y - y0
    length = (dx * dx + dy * dy) ** .5
    ux, uy = dx / length, dy / length
    draw.polygon([(x, y), (x - 16 * ux + 8 * uy, y - 16 * uy - 8 * ux),
                  (x - 16 * ux - 8 * uy, y - 16 * uy + 8 * ux)], fill=color)


def team(output):
    out, draw = base('多智能体怎样交接证据', 'LangGraph 按依赖派单，SQLite 保存共享状态、检查点和可回放事件。')
    graph = (
        ('用户与工作台', '问题、地图框或图片'),
        ('协调智能体', '任务目标、短检索词'),
        ('派发与交接', '按队列调用责任智能体'),
        ('汇总与核验', '检查引用、单位与范围'),
    )
    for index, (name, detail) in enumerate(graph):
        x = 80 + 390 * index
        box(draw, (x, 250, 360, 115), name, [detail], dark=index == 2)
        if index < len(graph) - 1:
            arrow(draw, [(x + 360, 307), (x + 390, 307)])
    repair = '#a24936'
    arrow(draw, [(1430, 250), (1430, 210), (1037, 210), (1037, 250)], repair)
    draw.text((1120, 179), '证据缺口、责任智能体与返工意见', font=font(22), fill=repair)
    arrow(draw, [(1008, 365), (1008, 464)])
    arrow(draw, [(1060, 464), (1060, 365)])
    draw.text((675, 403), '逐项调度', font=font(25), fill=GREEN)
    draw.text((1115, 403), '结果入库，继续派单', font=font(25), fill=GREEN)

    draw.rounded_rectangle((80, 464, 1610, 653), radius=18, fill='#fffcf5', outline=RULE, width=2)
    draw.text((103, 481), '专业智能体', font=font(30, True), fill=INK)
    draw.text((280, 487), '按任务加载 Skills，由 MCP 发现并调用注册工具', font=font(23), fill=MUTE)
    roles = (
        ('史料 / RAG', '原句、年代与关系'), ('数据', '高程与影像资产'),
        ('空间', '范围、投影和统计'), ('影像', '全图与局部裁片'),
        ('代码', '可重放 GIS 程序'), ('制图', '图层、点位和出处'),
    )
    for index, (name, detail) in enumerate(roles):
        x = 102 + index * 249
        if index:
            draw.line((x - 14, 550, x - 14, 622), fill=RULE, width=2)
        draw.text((x, 543), name, font=font(29, True), fill=INK)
        draw.text((x, 596), detail, font=font(23), fill=MUTE)
    arrow(draw, [(843, 653), (843, 707)])
    box(draw, (80, 707, 1530, 125), '共享地理状态', ['研究区与年份、原句 ID、地点候选、影像工件、工具输入与输出、带引用的报告草稿'], dark=True)
    draw.text((80, 872), '黄山由史料智能体对读两次游记。桂林再委派数据、空间、代码与影像，并保留计算回执。', font=font(27), fill=INK)
    out.save(output)


def rag(output):
    out, draw = base('史料智能体怎样检索并交接', '从“桂林七星岩与栖霞洞”出发，把史料、范围和影像整理成下一智能体可使用的证据。')
    draw.rounded_rectangle((80, 216, 1610, 327), radius=19, fill=DARK)
    draw.text((105, 235), '协调智能体改写查询', font=font(34, True), fill=PAPER)
    draw.text((107, 287), '短地名与主题，配合研究区边界、年份和可选图像，按任务启用检索通道', font=font(23), fill='#dbe9dc')
    paths = (
        ('混合文本', 'FTS5 / BM25 + BGE-M3', '融合候选，再用 BGE 重排'),
        ('轻量图谱', '篇章、原句、地点、岩洞', '沿来源关系补相关记录'),
        ('时空范围', 'SQLite R-tree 与年份', '按边界和时间筛选候选'),
        ('图文检索', 'Qwen3-VL 图文嵌入', '图文匹配后多模态重排'),
    )
    for i, (title, source, detail) in enumerate(paths):
        x = 80 + 390 * i
        box(draw, (x, 384, 360, 144), title, [source, detail])
        arrow(draw, [(x + 180, 327), (x + 180, 384)])
        arrow(draw, [(x + 180, 528), (x + 180, 598)])
    box(draw, (80, 598, 1530, 125), '返回可交接的证据', ['原句与出处、地点候选与关系、图像工件和检索模式，随 ID 写入共享状态'], dark=True)
    arrow(draw, [(845, 723), (845, 766)])
    box(draw, (80, 766, 1530, 124), '继续分析与复核', ['数据智能体用范围找 DEM 和 Sentinel-2，空间与代码智能体复算，核验智能体回查相关 ID'])
    out.save(output)


def guilin(output):
    recorded = json.loads((RUNTIME / 'release' / 'demo' / 'guilin-code-replay.json').read_bytes())
    slope = next(call['result'] for call in recorded['execution']['calls'] if call['tool'] == 'slope_stats')
    out, draw = base('桂林案例怎么从游记走到地图', '研究范围取七星岩一带。把古代文字与现代图像放在同一地区对照。')
    separate = [('查原文', '找到七星岩与栖霞洞记载'), ('找数据', '读取现代高程与卫星影像'),
                ('算地形', '裁取范围并计算坡度'), ('检查证据', '核对单位与像元覆盖')]
    for index, (title, detail) in enumerate(separate):
        x = 80 + 390 * index
        box(draw, (x, 209, 360, 115), title, [detail], dark=index == 2)
        if index < len(separate) - 1:
            arrow(draw, [(x + 360, 267), (x + 390, 267)])
    for index, (filename, title, note) in enumerate((
        ('guilin-sentinel-preview.png', '现代卫星影像', 'Sentinel-2，2025 年 12 月 27 日，可观察城区、山地和水面'),
        ('guilin-hillshade.png', '现代高程派生的晕渲图', f'框选区平均坡度 {slope["mean"]:.4f}°，有效像元覆盖 {100 * slope["valid_fraction"]:.3f}%'),
    )):
        x = 80 + 780 * index
        with Image.open(RUNTIME / 'geo' / filename) as source:
            thumb = ImageOps.contain(source.convert('RGB'), (746, 379))
        draw.rounded_rectangle((x, 369, x + 750, 764), radius=15, fill='#dce7dc')
        out.paste(thumb, (x + (750 - thumb.width) // 2, 375 + (379 - thumb.height) // 2))
        draw.text((x, 782), title, font=font(32, True), fill=INK)
        draw.text((x, 832), note, font=font(24), fill=MUTE)
    draw.text((80, 890), '洞穴的精确位置需要独立史料或调查资料。图中的现代地貌只说明现代地表。', font=font(22), fill=MUTE)
    out.save(output)


def training(output):
    report = json.loads((RUNTIME / 'holdout-batch01' / 'holdout-report.json').read_bytes())
    safe = report['base']['tool_success'], report['adapter']['tool_success']
    out, draw = base('模型怎么学会调用地理工具', '把实际执行过、结果能复查的操作记录下来，作为训练示例。')
    process = [('模型尝试', '查原文、选区域或读图'), ('实际运行', '读取工具返回的结果和错误'),
               ('核验与修正', '只有复查通过的记录入库'), ('有限更新', '在本机分两批学习 100 条')]
    for index, (title, detail) in enumerate(process):
        x = 80 + 390 * index
        box(draw, (x, 209, 360, 115), title, [detail], dark=index == 3)
        if index < len(process) - 1:
            arrow(draw, [(x + 360, 267), (x + 390, 267)])
    draw.text((81, 401), '首批训练前后，通过工具核验的题数', font=font(34, True), fill=INK)
    for index, (name, count) in enumerate(zip(('训练前', '首批训练后'), safe)):
        y = 500 + 112 * index
        draw.text((82, y + 8), name, font=font(31), fill=INK)
        draw.rounded_rectangle((323, y, 1475, y + 64), radius=15, fill=PALE)
        draw.rounded_rectangle((323, y, 323 + 1152 * count / 60, y + 64), radius=15, fill='#62988a' if index == 0 else GREEN)
        draw.text((1505, y + 7), f'{count} / 60', font=font(31, True), fill=INK)
    draw.text((81, 765), '保留视觉部分原有精度，压缩部分语言计算权重，只更新少量新增参数。', font=font(27), fill=MUTE)
    draw.text((81, 822), '60 道题事先留作测试，图中只比较首批训练前后的成绩。', font=font(26), fill=MUTE)
    out.save(output)


if __name__ == '__main__':
    figures = RUNTIME / 'presentation' / 'figures'
    figures.mkdir(parents=True, exist_ok=True)
    for draw, filename in [(team, '01-团队怎么协作.png'), (guilin, '02-桂林工作流.png'),
                           (training, '03-训练怎么做.png'), (rag, '04-RAG怎么交接.png')]:
        path = figures / filename
        draw(path)
        print(path)
