"""Generate supervised tool trajectories from local model calls and replay."""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import random
import re
import urllib.request

from shanhe.training_paths import training_image
from collections import defaultdict
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / 'xuxiake-data'
CHOICES = ('A', 'B', 'C')
SCHEMA = {'type': 'object', 'properties': {'tool': {'type': 'string'}, 'arguments': {'type': 'object'}},
          'required': ['tool', 'arguments'], 'additionalProperties': False}


def read_rows(path):
    if path.exists():
        with path.open(encoding='utf-8-sig') as stream:
            return [json.loads(line) for line in stream if line.strip()]
    return []


def append(path, row):
    with path.open('a', encoding='utf-8') as stream:
        stream.write(json.dumps(row, ensure_ascii=False, separators=(',', ':')) + '\n')
        stream.flush()


def identity(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def image_map(points, highlighted, target):
    from PIL import Image, ImageDraw, ImageFont

    image = Image.new('RGB', (540, 384), '#f5f0e3')
    draw = ImageDraw.Draw(image)
    draw.rectangle((30, 25, 510, 355), fill='#e9ede2', outline='#6d8071', width=2)
    coordinates = [point['geometry']['coordinates'] for point in points]
    x_values, y_values = zip(*coordinates)
    x0, y0 = min(x_values), min(y_values)
    width = max(max(x_values) - x0, .02)
    height = max(max(y_values) - y0, .02)
    for offset in range(90, 470, 70):
        draw.line((offset, 25, offset, 355), fill='#cdd8cc')
    for offset in range(70, 350, 55):
        draw.line((30, offset, 510, offset), fill='#cdd8cc')
    font = ImageFont.truetype('arial.ttf', 21) if (Path('C:/Windows/Fonts/arial.ttf')).exists() else ImageFont.load_default()
    for index, (longitude, latitude) in enumerate(coordinates):
        x = 78 + 380 * (longitude - x0) / width
        y = 315 - 260 * (latitude - y0) / height
        if index == highlighted:
            draw.ellipse((x - 23, y - 23, x + 23, y + 23), outline='#b44422', width=4)
        draw.ellipse((x - 7, y - 7, x + 7, y + 7), fill='#254c40')
        draw.text((x + 9, y - 19), CHOICES[index], fill='#152f25', font=font)
    image.save(target)


def prepare(directory):
    directory.mkdir(parents=True, exist_ok=True)
    maps = directory / 'maps'
    maps.mkdir(exist_ok=True)
    sentences = {row['id']: row for row in read_rows(DATA / 'museum-text' / '逐句文白语料.jsonl')}
    candidates = json.loads((DATA / 'museum-xuxiake-candidates.geojson').read_bytes())['features']
    links = json.loads((DATA / 'museum-extras' / '地图点位与语料关联.json').read_bytes())['records']
    links = {row['pointId']: row for row in links}
    groups = defaultdict(list)
    for point in candidates:
        if links.get(point['id'], {}).get('literalNameInSentence'):
            groups[point['properties']['chapterId']].append(point)
    split_for = {chapter: split for split, chapters in {
        'development': {'huangshan', 'huangshan-2', 'min', 'min-2', 'chu'},
        'test': {'yuexi-1', 'yuexi-2', 'yuexi-3', 'yuexi-4', 'zhe', 'tiantai', 'tiantai-2', 'yandang', 'yandang-2'},
    }.items() for chapter in chapters}
    tasks = []
    rng = random.Random(52)
    for chapter, items in sorted(groups.items()):
        unique = {}
        for point in items:
            unique.setdefault(tuple(point['geometry']['coordinates']), point)
        unique = list(unique.values())
        if len(unique) < 3:
            continue
        rng.shuffle(unique)
        for index in range(min(12, len(unique))):
            selected = [unique[(index + offset) % len(unique)] for offset in range(3)]
            rng.shuffle(selected)
            focus = selected.index(unique[index])
            point = selected[focus]
            sentence = sentences[links[point['id']]['sentenceId']]
            chapter_name = sentence['chapter']
            place = point['properties']['placeName']
            split = split_for.get(chapter, 'train')
            family = ('text', 'spatial', 'vision')[index % 3]
            task_id = f'{chapter}-{family}-{index:02}'
            task = {'id': task_id, 'task_group': chapter, 'split': split, 'family': family,
                    'parent_asset': f'points:{chapter}', 'source': sentence['sourceSentenceUrl']}
            if family == 'text':
                table = '\n'.join(f'{links[item["id"]]["sentenceId"]} {item["properties"]["placeName"]}' for item in selected)
                task.update(prompt=f'在《{chapter_name}》回查“{place}”的原句。候选索引如下：\n{table}\n使用 lookup_sentence，参数 sentence_id。',
                            expected={'tool': 'lookup_sentence', 'arguments': {'sentence_id': sentence['id']}})
            elif family == 'spatial' and index % 2:
                x, y = point['geometry']['coordinates']
                bbox = [round(x - .04, 4), round(y - .04, 4), round(x + .04, 4), round(y + .04, 4)]
                task.update(prompt=f'提取《{chapter_name}》篇章 ID {chapter} 在 WGS84 范围 {bbox} 内的候选点。调用 spatial_query，传 bbox、chapter_id。',
                            expected={'tool': 'spatial_query', 'arguments': {'bbox': bbox, 'chapter_id': chapter}})
            else:
                if family == 'vision':
                    path = maps / f'{task_id}.png'
                    image_map(selected, focus, path)
                    task['image'] = str(path.resolve())
                    table = '\n'.join(f'{key} {candidate["id"]}' for key, candidate in zip(CHOICES, selected))
                    subject = '地图上赭色圆圈内的候选点（使用字母与下列地理索引对应）'
                else:
                    table = '\n'.join(f'{candidate["properties"]["placeName"]} {candidate["id"]}' for candidate in selected)
                    subject = f'《{chapter_name}》的“{place}”候选点'
                distance_km = 2 + index % 5
                task.update(prompt=f'查询{subject}周围 {distance_km} 公里内同篇的候选点。\n{table}\n篇章 ID {chapter}。使用 buffer_points，参数 center_id、radius_m 和 chapter_id。',
                            expected={'tool': 'buffer_points', 'arguments': {'center_id': point['id'], 'radius_m': distance_km * 1000, 'chapter_id': chapter}})
            tasks.append(task)
    for split in ('train', 'development', 'test'):
        families = [[task for task in tasks if task['split'] == split and task['family'] == family] for family in ('text', 'spatial', 'vision')]
        for family in families:
            rng.shuffle(family)
        balanced = [task for index in range(max(map(len, families), default=0)) for family in families if index < len(family) for task in [family[index]]]
        with (directory / f'tasks-{split}.jsonl').open('w', encoding='utf-8') as stream:
            for task in balanced:
                stream.write(json.dumps(task, ensure_ascii=False) + '\n')
        print(split, {family[0]['family']: len(family) for family in families if family}, flush=True)


def prompt(task, feedback=None):
    instruction = '你是历史地理工具 Agent。根据已有资料只输出一个 JSON 对象，字段为 tool 和 arguments。按要求调用工具，距离用米。'
    content = [{ 'type': 'image', 'image': task['image'] }] if task.get('image') else []
    description = f'{instruction}\n{task["prompt"]}'
    if feedback is not None:
        description += '\n前一轮执行与核验反馈：\n' + json.dumps(feedback, ensure_ascii=False) + '\n请给出能够通过核验的工具调用。'
    return [{'role': 'user', 'content': [*content, {'type': 'text', 'text': description}]}]


def parse(raw):
    candidate = re.search(r'\{.*\}', raw, re.S)
    call = json.loads(candidate[0] if candidate else raw)
    if not isinstance(call, dict) or set(call) != {'tool', 'arguments'} or not isinstance(call['arguments'], dict):
        raise ValueError('Tool call requires exactly tool and arguments')
    return call


def candidate_identifiers(task, argument):
    if argument == 'sentence_id':
        return re.findall(r'(?m)^([a-z][\w-]*:s-\d+) ', task['prompt'])
    if argument == 'center_id':
        return re.findall(r'(?m)^\S+ ([a-z][\w-]*:\d+:[^\n]+)$', task['prompt'])
    return []


def tool_schema(task):
    tool = task['expected']['tool']
    arguments = task['expected']['arguments']
    properties = {}
    for name, value in arguments.items():
        if name == 'bbox':
            properties[name] = {'type': 'array', 'items': {'type': 'number'}, 'minItems': 4, 'maxItems': 4}
        else:
            identifiers = candidate_identifiers(task, name)
            properties[name] = {'type': 'string', 'enum': identifiers} if identifiers else {'type': 'number' if isinstance(value, (int, float)) else 'string'}
    return {'type': 'object', 'properties': {'tool': {'type': 'string', 'enum': [tool]}, 'arguments': {
        'type': 'object', 'properties': properties, 'required': list(properties), 'additionalProperties': False,
    }}, 'required': ['tool', 'arguments'], 'additionalProperties': False}


def replay(geo, raw, expected, task=None):
    try:
        call = parse(raw)
        if task is not None:
            for key in ('sentence_id', 'center_id'):
                value = call['arguments'].get(key)
                if not isinstance(value, str):
                    continue
                options = candidate_identifiers(task, key)
                values = [option for option in options if value.strip().endswith(' ' + option)
                          or (option.startswith(value + ':') and len(value.split(':')) >= 2)]
                if value not in options and len(values) == 1:
                    call['arguments'][key] = values[0]
        result = geo.call(call['tool'], call['arguments'])
        if isinstance(result, dict) and (result.get('error') or result.get('ok') is False):
            return {'ok': False, 'call': call, 'error': result.get('error') or result}
        actual_arguments = dict(call['arguments'])
        if expected['tool'] in {'spatial_query', 'buffer_points'} and actual_arguments.get('limit') == 50 and 'limit' not in expected['arguments']:
            actual_arguments.pop('limit')
        verified = call['tool'] == expected['tool'] and actual_arguments == expected['arguments']
        return {'ok': verified, 'call': call, 'result_sha256': identity(result),
                'diagnostic': 'matched' if verified else f'工具调用范围或参数与任务约束不一致。执行结果概要：{str(result)[:340]}' }
    except (TypeError, PermissionError, ValueError, KeyError, IndexError, RuntimeError) as error:
        return {'ok': False, 'error': f'{type(error).__name__}: {str(error)[:360]}'}


def ollama(messages, model, host, schema=SCHEMA, *, image_directory=None):
    wire = []
    for message in messages:
        contents = message['content']
        text = '\n'.join(part['text'] for part in contents if part['type'] == 'text')
        images = [base64.b64encode(training_image(part['image'], image_directory or Path.cwd()).read_bytes()).decode()
                  for part in contents if part['type'] == 'image']
        wire.append({'role': message['role'], 'content': text, **({'images': images} if images else {})})
    data = {'model': model, 'messages': wire, 'stream': False, 'format': schema, 'think': False,
            'options': {'num_predict': 152, 'num_ctx': 4096, 'temperature': 0}, 'keep_alive': '3m'}
    request = urllib.request.Request(f'{host.rstrip("/")}/api/chat', json.dumps(data).encode(), {'Content-Type': 'application/json'})
    with urllib.request.urlopen(request, timeout=150) as response:
        return json.load(response)['message']['content']


def run_student(args):
    import torch

    from shanhe.train.modeling import add_adapter, encode, load_base

    output = args.directory / 'student.jsonl'
    done = {row['id'] for row in read_rows(output)}
    processor, model, _ = load_base(args.variant)
    if args.student_adapter:
        model = add_adapter(model, 8, args.student_adapter, trainable=False)
    model.eval()
    tasks = read_rows(args.directory / 'tasks-train.jsonl')[:args.limit]
    for index, task in enumerate(tasks, 1):
        if task['id'] in done:
            continue
        messages = prompt(task)
        tokenized = encode(processor, messages, data_root=args.directory, training=False)
        with torch.inference_mode():
            answer_ids = model.generate(**tokenized, do_sample=False, max_new_tokens=140, use_cache=True)
        raw = processor.tokenizer.decode(answer_ids[0, tokenized['input_ids'].shape[1]:], skip_special_tokens=True)
        append(output, {'id': task['id'], 'variant': args.variant, 'raw': raw,
                        **({'adapter': args.student_adapter.name} if args.student_adapter else {})})
        print('student', index, task['id'], flush=True)


def run_teacher(args):
    from shanhe.geo import GeoTools

    geo = GeoTools()
    students = {row['id']: row for row in read_rows(args.directory / 'student.jsonl')}
    target = args.directory / 'verified.jsonl'
    previous = read_rows(target)
    done = {row['id'] for row in previous}
    previously_rejected = {row['id']: row for row in read_rows(args.directory / 'rejected.jsonl')}
    count = len(done)
    for task in read_rows(args.directory / 'tasks-train.jsonl')[:args.limit]:
        if task['id'] not in students or task['id'] in done:
            continue
        student = dict(students[task['id']])
        feedback = replay(geo, student['raw'], task['expected'], task)
        student['feedback'] = feedback
        teacher = None
        if feedback['ok']:
            verified = feedback
            raw = student['raw']
        else:
            teacher = args.model
            old = previously_rejected.get(task['id'], {})
            raw = old.get('teacher_output', '')
            verified = replay(geo, raw, task['expected'], task) if raw else {'ok': False}
            if not verified['ok']:
                raw = ollama(prompt(task, {**feedback, 'student_output': student['raw'][:600]}),
                             args.model, args.host, tool_schema(task), image_directory=args.directory)
                verified = replay(geo, raw, task['expected'], task)
        if not verified['ok']:
            append(args.directory / 'rejected.jsonl', {'id': task['id'], 'student': student, 'teacher_output': raw, 'verification': verified})
            print('reject', task['id'], verified, flush=True)
            continue
        answer = json.dumps(verified['call'], ensure_ascii=False, separators=(',', ':'))
        append(target, {**{key: task[key] for key in ('id', 'task_group', 'split', 'family')}, 'messages': [*prompt(task), {'role': 'assistant', 'content': [{'type': 'text', 'text': answer}]}],
                        'provenance': {'source': task['source'], 'parent_asset': task['parent_asset'], 'student': student, 'teacher': teacher, 'replay': verified}})
        count += 1
        print('verified', count, task['id'], flush=True)
        if count >= args.target:
            break


def export_evaluation(directory):
    from shanhe.geo import GeoTools

    geo = GeoTools()
    for source, split, limit in [('development', 'dev', 30), ('test', 'test', 60)]:
        rows = read_rows(directory / f'tasks-{source}.jsonl')[:limit]
        path = directory / f'eval-{split}.jsonl'
        with path.open('w', encoding='utf-8') as stream:
            for task in rows:
                raw = json.dumps(task['expected'], ensure_ascii=False, separators=(',', ':'))
                checked = replay(geo, raw, task['expected'])
                if not checked['ok']:
                    raise RuntimeError(f'Invalid reference {task["id"]}: {checked}')
                record = {'id': task['id'], 'task_group': task['task_group'], 'split': split,
                          'messages': [*prompt(task), {'role': 'assistant', 'content': [{'type': 'text', 'text': raw}]}],
                          'provenance': {'source': task['source'], 'parent_asset': task['parent_asset'], 'replay': checked}}
                stream.write(json.dumps(record, ensure_ascii=False) + '\n')
        print('evaluation', split, len(rows), flush=True)


def prepare_raster(directory):
    from PIL import Image, ImageDraw

    from shanhe.geo import GeoTools

    geo = GeoTools()
    directory.mkdir(parents=True, exist_ok=True)
    overlays = directory / 'raster-observations'
    overlays.mkdir(exist_ok=True)
    for region, split, count in [('dali', 'train', 24), ('guilin', 'test', 12)]:
        raster_id = f'{region}-dem'
        preview_id = f'{region}-dem-preview'
        asset = geo.asset_info(raster_id)
        bbox = asset.get('bbox') or asset.get('bounds')
        if not bbox:
            raise ValueError(f'Registered DEM {raster_id} has no WGS84 extent')
        with Image.open(geo.artifact_path(preview_id)) as source:
            base = source.convert('RGB')
            base.thumbnail((512, 512))
        x_min, y_min, x_max, y_max = bbox
        width, height = base.size
        output = directory / f'tasks-{split}.jsonl'
        with output.open('w', encoding='utf-8') as stream:
            for index in range(count):
                fractions = [(0.08 + (index % 6) * .11), (.10 + (index // 6) * .14)]
                left, top = fractions
                right, bottom = left + .17, top + .18
                region_box = [round(value, 5) for value in (x_min + (x_max - x_min) * left, y_max - (y_max - y_min) * bottom,
                                                             x_min + (x_max - x_min) * right, y_max - (y_max - y_min) * top)]
                task_id = f'{region}-raster-{index:02}'
                path = overlays / f'{task_id}.png'
                canvas = base.copy()
                ImageDraw.Draw(canvas).rectangle((left * width, top * height, right * width, bottom * height), outline='#e52519', width=3)
                canvas.save(path)
                slope = index % 2 == 0
                tool = 'slope_stats' if slope else 'raster_stats'
                measure = '坡度并排除 NoData' if slope else '高程并排除 NoData'
                requests = {'asset_id': raster_id, 'bbox': region_box}
                task = {'id': task_id, 'task_group': f'region:{region}', 'split': split, 'family': 'raster_vision',
                        'image': str(path.resolve()), 'parent_asset': raster_id, 'source': asset.get('source', str(asset.get('tile_id', raster_id))),
                        'prompt': f'对所附现代地表图的红框计算{measure}。地图登记的数据资产 ID 为 {raster_id}，红框对应 WGS84 bbox {region_box}。调用 {tool}，传 asset_id 和 bbox。',
                        'expected': {'tool': tool, 'arguments': requests}}
                stream.write(json.dumps(task, ensure_ascii=False) + '\n')
        print('raster tasks', split, count, flush=True)


def prepare_extended(directory, first, raster):
    directory.mkdir(parents=True, exist_ok=True)
    frozen_ids = {row['id'] for row in read_rows(first / 'verified-frozen.jsonl')}
    if len(frozen_ids) < 60:
        raise ValueError('The first batch must be frozen before an extended batch is prepared')
    ordinary = [row for row in read_rows(first / 'tasks-train.jsonl') if row['id'] not in frozen_ids]
    rasters = read_rows(raster / 'tasks-train.jsonl')
    groups = [[row for row in ordinary if row['family'] == kind] for kind in ('text', 'spatial', 'vision')]
    groups.append(rasters)
    ordered = [group[index] for index in range(max(map(len, groups))) for group in groups if index < len(group)]
    for filename, rows in [('tasks-train', ordered), *[(f'tasks-{name}', read_rows(first / f'tasks-{name}.jsonl')) for name in ('development', 'test')]]:
        with (directory / (filename + '.jsonl')).open('w', encoding='utf-8') as stream:
            for row in rows:
                stream.write(json.dumps(row, ensure_ascii=False) + '\n')
    print('extended train', len(ordered), 'with Dali raster tasks', len(rasters), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('stage', choices=('prepare', 'prepare-raster', 'prepare-extended', 'student', 'teacher', 'evalset'))
    parser.add_argument('--directory', type=Path, default=ROOT / 'shanhe' / 'runtime' / 'batch01')
    parser.add_argument('--limit', type=int, default=84)
    parser.add_argument('--target', type=int, default=60)
    parser.add_argument('--variant', choices=('qwen35', 'qwen3vl'), default='qwen35')
    parser.add_argument('--student-adapter', type=Path)
    parser.add_argument('--first-batch', type=Path, default=ROOT / 'shanhe' / 'runtime' / 'batch01')
    parser.add_argument('--raster-batch', type=Path, default=ROOT / 'shanhe' / 'runtime' / 'batch02-raster')
    parser.add_argument('--model', default='qwen3.5:9b-q4_K_M')
    parser.add_argument('--host', default='http://127.0.0.1:11435')
    args = parser.parse_args()
    if args.stage == 'prepare':
        prepare(args.directory)
    elif args.stage == 'prepare-raster':
        prepare_raster(args.directory)
    elif args.stage == 'prepare-extended':
        prepare_extended(args.directory, args.first_batch, args.raster_batch)
    elif args.stage == 'student':
        run_student(args)
    elif args.stage == 'evalset':
        export_evaluation(args.directory)
    else:
        run_teacher(args)


if __name__ == '__main__':
    main()
