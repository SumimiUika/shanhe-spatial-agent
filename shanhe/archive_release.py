"""Package a completed adapter, its provenance and shareable demonstration files."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

if __package__:
    from .training_paths import training_image
else:
    from training_paths import training_image


ROOT = Path(__file__).resolve().parent


def portable(value):
    if isinstance(value, dict):
        return {key: portable(item) for key, item in value.items()}
    if isinstance(value, list):
        return [portable(item) for item in value]
    if isinstance(value, str):
        return value.replace(str(ROOT.parent) + '\\', '').replace(str(ROOT.parent) + '/', '')
    return value


def store_bytes(archive, manifest, name, content):
    archive.writestr(name, content)
    manifest['assets'][name] = hashlib.sha256(content).hexdigest()


def pack_dataset(archive, manifest, dataset, name):
    if not dataset.is_file():
        return
    images = set()
    output = []
    for row in dataset.read_text(encoding='utf-8-sig').splitlines():
        record = json.loads(row)
        for message in record['messages']:
            if not isinstance(message['content'], list):
                continue
            for part in message['content']:
                if part['type'] != 'image':
                    continue
                path = training_image(part['image'], dataset.parent)
                contents = path.read_bytes()
                key = 'images/' + hashlib.sha256(contents).hexdigest()[:16] + path.suffix.lower()
                if key not in images:
                    store_bytes(archive, manifest, f'training/{name}/{key}', contents)
                images.add(key)
                part['image'] = key
        output.append(json.dumps(portable(record), ensure_ascii=False, separators=(',', ':')))
    store_bytes(archive, manifest, f'training/{name}/verified.jsonl', ('\n'.join(output) + '\n').encode())


def package(run, output, with_source=False):
    events = [json.loads(line) for line in (run / 'metrics.jsonl').read_text(encoding='utf-8').splitlines()]
    completed = next((event for event in reversed(events) if event['event'] == 'completed'), None)
    if completed is None:
        raise RuntimeError('A completed adapter is required for release packaging')
    selected = run / f'checkpoint-{completed["last_checkpoint"]:06d}'
    candidates = {f'adapter/{filename}': selected / filename for filename in ('adapter_config.json', 'adapter_model.safetensors')}
    candidates.update({'training/config.json': run / 'config.json', 'training/metrics.jsonl': run / 'metrics.jsonl'})
    source_dir = ROOT / 'runtime' / 'geo'
    for filename in ('assets.json', 'guilin-dem.tif', 'guilin-dem-preview.png', 'guilin-hillshade.png', 'guilin-sentinel.tif', 'guilin-sentinel-item.json', 'guilin-sentinel-preview.png', 'huangshan-map.png'):
        source = source_dir / filename
        if source.is_file():
            candidates[f'demo/{filename}'] = source
    config = json.loads(candidates['training/config.json'].read_bytes())
    model = next(event['precision'] for event in events if event['event'] == 'model_loaded')
    manifest = {'checkpoint_step': completed['last_checkpoint'], 'variant': config['variant'],
                'model_id': 'Qwen/Qwen3.5-4B' if config['variant'] == 'qwen35' else 'unsloth/Qwen3-VL-4B-Instruct-bnb-4bit',
                'dataset_sha256': config['data_sha256'], 'precision': {key: value for key, value in model.items() if key != 'base'},
                'assets': {name: hashlib.sha256(file.read_bytes()).hexdigest() for name, file in candidates.items()}}
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(f'.{output.name}.{os.getpid()}.tmp')
    with ZipFile(temporary, 'w', ZIP_DEFLATED, compresslevel=5) as archive:
        for name, file in candidates.items():
            if name == 'training/config.json':
                continue
            if name == 'adapter/adapter_config.json':
                adapter = json.loads(file.read_bytes())
                adapter['base_model_name_or_path'] = manifest['model_id']
                content = json.dumps(adapter, ensure_ascii=False, indent=2).encode()
                archive.writestr(name, content)
                manifest['assets'][name] = hashlib.sha256(content).hexdigest()
            elif name == 'training/metrics.jsonl':
                clean = []
                for event in events:
                    row = dict(event)
                    if 'path' in row:
                        row['path'] = Path(row['path']).name
                    if 'precision' in row:
                        row['precision'] = {key: value for key, value in row['precision'].items() if key != 'base'}
                    clean.append(json.dumps(row, ensure_ascii=False))
                content = ('\n'.join(clean) + '\n').encode()
                archive.writestr(name, content)
                manifest['assets'][name] = hashlib.sha256(content).hexdigest()
            else:
                archive.write(file, name)
        encoded = json.dumps({key: value for key, value in config.items() if key != 'model_path'}, ensure_ascii=False, indent=2).encode()
        archive.writestr('training/config.json', encoded)
        manifest['assets']['training/config.json'] = hashlib.sha256(encoded).hexdigest()
        if with_source:
            for parent, folders, filenames in os.walk(ROOT):
                folders[:] = [name for name in folders if name not in ('runtime', '__pycache__', 'runs')]
                for name in filenames:
                    path = Path(parent, name)
                    if path.suffix in {'.md', '.py', '.js', '.css', '.html', '.ps1', '.txt', '.json'}:
                        relative = path.relative_to(ROOT)
                        archive.write(path, f'source/shanhe/{relative.as_posix()}')
            for name in ('README.md', 'xuxiake-data.zip'):
                path = ROOT.parent / name
                if path.is_file():
                    archive.write(path, f'source/{name}')
            runtime = ROOT / 'runtime'
            for name in ('batch01', 'batch02'):
                pack_dataset(archive, manifest, runtime / name / 'verified-frozen.jsonl', name)
            for key, report in {
                'holdout': runtime / 'holdout-batch01' / 'holdout-report.json',
                'retrieval': runtime / 'holdout-batch01' / 'retrieval-report.json',
                'visual-retrieval': runtime / 'visual-retrieval-smoke.json',
                'gepa': runtime / 'refinement-retry' / 'gepa-spatial' / 'report.json',
            }.items():
                if report.is_file():
                    result = json.dumps(portable(json.loads(report.read_bytes())), ensure_ascii=False, indent=2).encode()
                    store_bytes(archive, manifest, f'evaluation/{key}.json', result)
            for name, location in [('dpo', 'refinement-first/dpo/checkpoint-000012'), ('sdpo', 'sdpo-verified/adapter'),
                                   ('continuation', 'second-qlo-ra/checkpoint-000010')]:
                alternate = runtime / location
                weights = alternate / 'adapter_model.safetensors'
                variant = alternate / 'adapter_config.json'
                if weights.is_file() and variant.is_file():
                    cfg = portable(json.loads(variant.read_bytes()))
                    cfg['base_model_name_or_path'] = manifest['model_id']
                    store_bytes(archive, manifest, f'adapters/{name}/adapter_model.safetensors', weights.read_bytes())
                    store_bytes(archive, manifest, f'adapters/{name}/adapter_config.json', json.dumps(cfg, ensure_ascii=False, indent=2).encode())
            for demo in sorted((runtime / 'release' / 'demo').glob('*')):
                if demo.suffix in ('.png', '.md'):
                    store_bytes(archive, manifest, f'demo/{demo.name}', demo.read_bytes())
                if demo.name.endswith(('-execution.json', '-replay.json', '-code-live.json')):
                    data = portable(json.loads(demo.read_bytes()))
                    store_bytes(archive, manifest, f'demo/{demo.name}', json.dumps(data, ensure_ascii=False, indent=2).encode())
        archive.writestr('manifest.json', json.dumps(manifest, ensure_ascii=False, indent=2))
    temporary.replace(output)
    return output


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--run', type=Path, default=ROOT / 'runtime' / 'first-qlo-ra')
    cli.add_argument('--output', type=Path, default=ROOT / 'runtime' / 'release' / 'shanhe-batch01.zip')
    cli.add_argument('--with-source', action='store_true')
    parsed = cli.parse_args()
    print(package(parsed.run, parsed.output, parsed.with_source))
