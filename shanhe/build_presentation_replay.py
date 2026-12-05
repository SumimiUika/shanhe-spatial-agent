"""Build short, labelled replays from measured workbench events and source data."""

from __future__ import annotations

import json
from pathlib import Path

from .retrieval import Retriever


ROOT = Path(__file__).resolve().parent
DEMO = ROOT / 'runtime' / 'release' / 'demo'


def read(name):
    return json.loads((DEMO / (name + '.json')).read_bytes())


def event(trace, kind, agent=None, tool=None, sender=None):
    return next(item for item in trace['events'] if item['event'] == kind
                and (agent is None or item['data'].get('agent') == agent)
                and (tool is None or item['data'].get('tool') == tool)
                and (sender is None or item['data'].get('sender') == sender))


def step(trace_event, agent, title, detail, **extras):
    raw = trace_event['data']
    fields = ('focus', 'query', 'tasks', 'model', 'tool', 'args', 'evidence_id', 'evidence_ids',
              'input_ids', 'mode', 'assets', 'sender', 'receiver', 'role', 'goal', 'round',
              'comments', 'error', 'note', 'caveat', 'claims', 'operations', 'program')
    metadata = {key: raw[key] for key in fields if key in raw}
    if 'edges' in raw:
        metadata.update(edge_count=len(raw['edges']), edges=raw['edges'][:6])
    return {'agent': agent, 'title': title, 'detail': detail, 'type': trace_event['event'],
            'data': {'agent': agent, 'summary': detail, **metadata, **extras}}


def sentence(index, identifier):
    row = index.sentences[identifier]
    return {'id': identifier, 'kind': 'historical_text', 'chapter': row['chapter'], 'text': row['original'],
            'source': row['sourceSentenceUrl'], 'year': row.get('year'), 'locations': []}


def result(title, claims, evidence, original, gaps):
    return {'report': {'title': title, 'claims': claims, 'gaps': gaps}, 'evidence': evidence,
            'locations': original['result'].get('locations') or {'type': 'FeatureCollection', 'features': []}}


def dali_case(trace):
    run = trace['run']
    if run['status'] != 'completed':
        raise ValueError('大理协作回放需要已完成的实测任务')
    events = [{**item, 'event': item['type']} for item in trace['events']]
    registry = {'events': events}
    output = run['result']
    for item in output['evidence'].values():
        if item.get('tool') == 'lookup_sentence':
            original = item['data']
            item.update(sentence_ids=[original['id']], source=original['source'], chapter=original['chapter'])
    members = ('historian', 'data', 'spatial', 'vision', 'code', 'cartographer')
    if missing := set(members) - {item['data'].get('agent') for item in events if item['event'] == 'worker_result'}:
        raise ValueError(f'大理任务缺少智能体记录: {sorted(missing)}')

    def last(kind, agent=None):
        return event({'events': reversed(events)}, kind, agent)

    def measured(item):
        return next(call['result'] for call in item['data']['data']['calls'] if call['tool'] == 'slope_stats')

    requests = trace['request']
    steps = [step(event(registry, 'plan'), 'coordinate', '分派六位专业智能体',
                  '协调智能体把原文、数据、空间筛选、影像、复算与制图安排为有先后依赖的任务。')]
    caption = {
        'historian': ('查大理游记的原句', '把游记出处连到候选点，供空间、制图和核验引用。'),
        'data': ('核对高程与晕渲资料', '确认现代 DEM 的出处、研究区内的覆盖范围与图件。'),
        'spatial': ('筛选东街候选点', '空间智能体按研究区查询游记候选点，输出点位、坐标和日期。'),
        'vision': ('观察苍山至洱海地表', '影像智能体从高程和晕渲观察山地与平缓地带。'),
        'code': ('裁切高程并复算坡度', '代码智能体连接实际栅格工具，返回投影、有效像元与统计。'),
        'cartographer': ('整理原句候选点和现代地形', '制图智能体复用空间证据，核对图层与来源。'),
    }
    tool_priority = {'historian': ('lookup_sentence', 'lookup_passage'), 'data': ('asset_info',),
                     'spatial': ('spatial_query',), 'vision': ('crop_image', 'asset_info'),
                     'code': ('execute_geo_program',), 'cartographer': ('spatial_query', 'asset_info')}
    for agent in members:
        title, detail = caption[agent]
        chosen = next((item for tool in tool_priority[agent] for item in events
                       if item['event'] == 'tool_result' and item['data'].get('agent') == agent
                       and item['data'].get('tool') == tool), None)
        worker = next(item for item in events if item['event'] == 'worker_result'
                      and item['data'].get('agent') == agent and (not chosen or item['id'] > chosen['id']))
        if agent == 'historian':
            steps.append(step(event(registry, 'retrieval', agent), agent, '检索两次东街记述',
                              '检索智能体用短主题定位游记段落、原句与关联地点。'))
        elif agent == 'vision':
            visual = event(registry, 'visual_inputs', agent)
            steps.append(step(visual, agent, '读大理高程与晕渲', '影像智能体查看真实图件并选取局部观察范围。',
                              asset_id=next((asset for asset in visual['data']['assets'] if 'hillshade' in asset),
                                            visual['data']['assets'][0])))
        if not chosen:
            steps.append(step(worker, agent, title, detail))
            continue
        raw = chosen['data']
        recorded = raw['data']
        tool_input = next(item['data']['args'] for item in reversed(events)
                          if item['id'] < chosen['id'] and item['event'] == 'tool_call'
                          and item['data'].get('agent') == agent and item['data'].get('tool') == raw['tool'])
        extra = {'args': tool_input, 'input_ids': worker['data']['input_ids'],
                 'evidence_ids': worker['data']['evidence_ids'], 'data': recorded}
        if agent == 'code':
            compiled = event(registry, 'program_compiled', agent)
            steps.append(step(compiled, agent, '编译可重放的计算', '按研究区和已登记的 DEM 组织裁切与坡度计算。'))
            retries = [item for item in events if item['event'] in {'tool_failed', 'repair'}
                       and (item['data'].get('agent') == agent or item['data'].get('role') == agent)
                       and compiled['id'] < item['id'] < chosen['id']]
            for retry in retries:
                if retry['event'] == 'tool_failed':
                    steps.append(step(retry, agent, '保存计算反馈', '记录工具返回的错误和执行参数。'))
                elif retry['event'] == 'repair':
                    steps.append(step(retry, agent, '根据反馈重试', '代码智能体依据工具反馈重新提交计算。'))
            extra['measurement'] = measured(chosen)
        elif agent in {'data', 'vision'}:
            extra['asset_id'] = recorded.get('preview_id') or recorded.get('id')
        steps.append(step(chosen, agent, title, detail, **extra))
        if agent == 'vision':
            observation = next((item for item in events if item['event'] == 'crop_observed'), None)
            if observation:
                steps.append(step(observation, agent, '比对裁图', observation['data']['note']))
    steps.extend([
        step(last('draft', 'synthesis'), 'synthesis', '综合史料和地形结果', '综合智能体把结论和已有证据 ID 写入报告。'),
        step(last('verification', 'verifier'), 'verifier', '核验出处、范围和单位', '核验智能体逐条复查引用与计算条件。'),
        step(last('finish'), 'verifier', '完成大理实测协作', '展开各智能体可查看实际输入、工具返回和证据出处。'),
    ])
    # The published report uses results that can be checked directly against the sources.
    source_refs = {
        'dian-9:s-193': next(key for key, item in output['evidence'].items() if item.get('sentence_ids') == ['dian-9:s-193']),
        'dian-10:s-218': next(key for key, item in output['evidence'].items() if item.get('sentence_ids') == ['dian-10:s-218']),
    }
    point_event = event(registry, 'tool_result', 'spatial', 'spatial_query')
    point_hits = point_event['data']['data']['hits']
    if not {feature['source'].rsplit('#', 1)[-1] for feature in point_hits} >= {'s-193', 's-218'}:
        raise ValueError('空间查询未返回两条东街候选记录')
    code_event = event(registry, 'tool_result', 'code', 'execute_geo_program')
    stats = measured(code_event)
    claims = [
        {'text': '空间查询返回两条 1639 年的东街候选记录。资料把两条记载放在同一候选坐标，地图可对照各自的篇章和日期。',
         'sources': [point_event['data']['evidence_id'], *source_refs.values()]},
        {'text': f'框选区现代 DEM 的平均坡度为 {stats["mean"]:.4f}°，有效像元 {stats["valid_pixels"]:,} 个，占 {stats["valid_fraction"]:.2%}。坡度计算使用 {stats["analysis_crs"]}。',
         'sources': [code_event['data']['evidence_id']]},
    ]
    image = event(registry, 'crop_observed', 'vision')
    claims.append({'text': image['data']['note'], 'sources': image['data']['evidence_ids']})
    output['report'] = {'title': '大理古城东街与苍山洱海', 'claims': claims,
                        'gaps': ['游记原句和现代地形可以同图参照。候选点坐标来自地名考证材料，坡度描述的是现代研究区整体。']}
    return {'title': '大理古城东街与苍山洱海', 'description': requests['prompt'].split('？', 1)[0] + '？',
            'region': requests['bbox'], 'steps': steps, 'report': output}


def build():
    historic = read('huangshan-execution')
    guilin = read('guilin-execution')
    geo = read('guilin-code-live')
    index = Retriever(ROOT.parent / 'xuxiake-data')
    dates = [index.sentences[identifier] for identifier in ('huangshan:s-54', 'huangshan-2:s-43')]
    h_evidence = {row['id']: sentence(index, row['id']) for row in dates}
    h_claims = [{'text': f'{row["year"]} 年，{row["chapter"]}记载“{row["original"]}”', 'sources': [row['id']]} for row in dates]
    h_steps = [
        step(event(historic, 'plan'), 'coordinate', '把问题拆成两次考察', '分别查清第一次与第二次的原文出处。'),
        step(event(historic, 'delegate', 'historian'), 'historian', '查阅两篇游记', '从原文里找同一座山、同一个地名或同一段登山经过。'),
        step(event(historic, 'retrieval', 'historian'), 'historian', '检索两篇黄山游记', '展开段落候选，查看篇章、原句和出处关系。'),
        step(event(historic, 'tool_result', 'historian', 'lookup_passage'), 'historian', '对照天都峰', '用 1616 年和 1618 年的文字并排比对。',
             args=event(historic, 'tool_call', 'historian', 'lookup_passage')['data']['args'], evidence_ids=list(h_evidence)),
        step(event(historic, 'verification', 'verifier'), 'verifier', '核对篇章与年份', '检查每条引文都能回到相应篇章。'),
        step(event(historic, 'repair', sender='verifier'), 'verifier', '补齐原文上下文', '核验意见交回史料智能体，逐项检查原段落和引文。'),
        step(event(historic, 'finish'), 'synthesis', '留下可回查的对读', '点击引文就能打开两篇游记的原句。'),
    ]
    g_evidence = {identifier: sentence(index, identifier) for identifier in ('yuexi-1:s-392', 'yuexi-1:s-394', 'yuexi-1:s-470')}
    checked_id = geo['claims'][0]['sources'][0]
    g_evidence[checked_id] = {'id': checked_id, 'kind': 'analysis', 'text': '核验后的框选区域坡度统计',
                              'source': 'https://registry.opendata.aws/copernicus-dem/', 'asset_id': 'guilin-hillshade'}
    g_evidence['guilin-sentinel-preview'] = {'id': 'guilin-sentinel-preview', 'kind': 'image', 'text': '桂林研究区的现代 Sentinel-2 影像',
                                            'asset_id': 'guilin-sentinel-preview'}
    g_claims = [
        {'text': '《粤西游日记》记载了到访七星岩的经过，并写下对栖霞洞口的判断。', 'sources': ['yuexi-1:s-392', 'yuexi-1:s-470']},
        {'text': '以现代高程数据计算，示例框选区的平均坡度为 8.4949°，参与统计的像元覆盖 98.216%。', 'sources': [checked_id]},
        {'text': '现代卫星影像可用于观察山地与城区。游记还记述了洞口朝向、地形和行进方向。', 'sources': ['guilin-sentinel-preview', 'yuexi-1:s-394', 'yuexi-1:s-470']},
    ]
    geo_run = event(geo, 'tool_result', 'code', 'execute_geo_program')
    geo_result = geo_run['data']['data']
    g_steps = [
        step(event(guilin, 'plan'), 'coordinate', '确定桂林研究范围', '从《粤西游日记》原句出发，分别查史料、找影像、算地形。'),
        step(event(guilin, 'retrieval', 'historian'), 'historian', '检索桂林的游记证据', '从短主题查询进入段落候选，展开关联原句和出处。'),
        step(event(guilin, 'tool_result', 'historian', 'lookup_passage'), 'historian', '找到七星岩与栖霞洞原句', '保留原文出处与能支持的地理范围。',
             args=event(guilin, 'tool_call', 'historian', 'lookup_passage')['data']['args'], evidence_ids=['yuexi-1:s-392', 'yuexi-1:s-470']),
        step(event(guilin, 'worker_result', 'historian'), 'historian', '交接史料证据', '保留检索输入及工具返回的证据 ID，供之后的空间分析和核验引用。'),
        step(event(guilin, 'tool_result', 'data', 'asset_info'), 'data', '调取实测高程与卫星影像', '核对数据的来源、日期和覆盖范围。', asset_id='guilin-dem-preview'),
        step(event(guilin, 'visual_inputs', 'vision'), 'vision', '观察桂林的现代地表', '在卫星影像上辨认山地与城区，再和高程图对照。', asset_id='guilin-sentinel-preview'),
        step(event(guilin, 'tool_failed', 'code'), 'code', '退回不能执行的计算草稿', '地理工具返回错误，代码智能体依据反馈调整计算步骤。'),
        step(event(guilin, 'repair', sender='verifier'), 'verifier', '核验并退回史料论证', '把结论、核验意见和证据转交史料智能体，继续核查洞口相关措辞。'),
        step(geo_run, 'code', '补测 · 用真实栅格执行计算', '独立补测算得平均坡度 8.4949°，有效像元覆盖 98.216%。', evidence_ids=[checked_id], asset_id='guilin-hillshade',
             args={'program': geo_result['program']}, measurement=geo_result['result']['slope_stats:guilin-dem']),
    ]
    replays = {
        'huangshan': {'title': '黄山两次考察', 'description': '从地图回到 1616 年与 1618 年的游记原句。',
                      'region': [117.96, 29.97, 118.40, 30.34], 'steps': h_steps,
                      'report': result('黄山两次考察', h_claims, h_evidence, historic, ['同一个今地点可关联两次记载。地图表示游记提及与推定位置。'])},
        'guilin': {'title': '桂林岩溶地貌调查', 'description': '历史原文、现代图像与真实地形统计。',
                   'region': [110.19, 25.20, 110.35, 25.34], 'steps': g_steps,
                   'report': result('桂林七星岩一带', g_claims, g_evidence, guilin, ['回放结合原案例的分工记录和计算步骤的独立补测。', '地形统计说的是现代研究区，洞口位置仍待考证。'])},
    }
    if (DEMO / 'dali-execution.json').is_file():
        replays['dali'] = dali_case(read('dali-execution'))
    return replays


if __name__ == '__main__':
    path = ROOT / 'web' / 'demo-replays.json'
    path.write_text(json.dumps(build(), ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
    print(path)
