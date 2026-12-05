"""Matched NF4 base and adapter evaluation on untouched geographic task fixtures."""

import argparse
from collections import Counter
from contextlib import contextmanager
import json
from pathlib import Path
import subprocess
import time

import torch

from shanhe.geo import GeoTools
from shanhe.train.modeling import BASES, add_adapter, encode, load_base
from shanhe.train.train import atomic_json, emit, peak_memory
from shanhe.trajectories import prompt, read_rows, replay


@contextmanager
def replay_backend(executable):
    if executable is None:
        geo = GeoTools()
        yield lambda prediction, expected: replay(geo, prediction, expected)
        return
    with subprocess.Popen([str(executable.resolve()), '-u', '-B', '-m', 'shanhe.train.replay_worker'],
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding='utf-8') as worker:
        def execute(prediction, expected):
            worker.stdin.write(json.dumps({'prediction': prediction, 'expected': expected}, ensure_ascii=False) + '\n')
            worker.stdin.flush()
            line = worker.stdout.readline()
            if not line:
                raise RuntimeError('The CPU geographic replay worker stopped unexpectedly')
            return json.loads(line)

        try:
            yield execute
        finally:
            worker.stdin.close()


def evaluate(args, stage, model, processor, tasks, execute):
    counts = Counter()
    family_counts = {}
    torch.cuda.reset_peak_memory_stats()
    started = time.monotonic()
    model.eval()
    for task in tasks:
        inputs = encode(processor, prompt(task), args.tasks.parent, image_edge=args.image_edge,
                        max_tokens=args.max_tokens)
        input_length = inputs['input_ids'].shape[-1]
        with torch.inference_mode():
            result = model.generate(**inputs, max_new_tokens=args.answer_tokens, do_sample=False, use_cache=True)
        tokens = result[0, input_length:]
        prediction = processor.tokenizer.decode(tokens, skip_special_tokens=True)
        verification = execute(prediction, task['expected'])
        passed = int(bool(verification['ok']))
        counts['tool_success'] += passed
        counts['valid_call'] += int('call' in verification)
        counts['generated_tokens'] += len(tokens)
        family = family_counts.setdefault(task['family'], {'tasks': 0, 'passed': 0})
        family['tasks'] += 1
        family['passed'] += passed
        emit(args.output, 'holdout_decision', variant=stage, id=task['id'], family=task['family'],
             target=task['expected'], prediction=prediction, verification=verification)
    return {'tasks': len(tasks), 'tool_success': counts['tool_success'], 'valid_call': counts['valid_call'],
            'generated_tokens': counts['generated_tokens'], 'by_family': family_counts,
            'model_seconds': round(time.monotonic() - started, 2), 'peak_mib': peak_memory()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tasks', required=True, type=Path)
    parser.add_argument('--adapter', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--variant', choices=BASES, default='qwen35')
    parser.add_argument('--model-path', type=Path)
    parser.add_argument('--replay-python', type=Path, help='Python in a separate CPU GIS environment')
    parser.add_argument('--split', choices=('development', 'test'), default='test')
    parser.add_argument('--limit', type=int, default=60)
    parser.add_argument('--answer-tokens', type=int, default=120)
    parser.add_argument('--image-edge', type=int, default=512)
    parser.add_argument('--max-tokens', type=int, default=1600)
    parser.add_argument('--gpu-budget-mib', type=int, default=7552)
    args = parser.parse_args()
    tasks = [task for task in read_rows(args.tasks) if task.get('split') == args.split][:args.limit]
    if not tasks:
        parser.error('No tasks in the requested held-out split')
    args.output.mkdir(parents=True, exist_ok=True)
    total = torch.cuda.get_device_properties(0).total_memory / 2**20
    torch.cuda.set_per_process_memory_fraction(min(1.0, args.gpu_budget_mib / total), device=0)
    processor, base, precision = load_base(args.variant, args.model_path)
    with replay_backend(args.replay_python) as execute:
        baseline = evaluate(args, 'base', base, processor, tasks, execute)
        updated = evaluate(args, 'adapter', add_adapter(base, 8, args.adapter, trainable=False), processor, tasks, execute)
    report = {'split': args.split, 'precision': precision, 'base': baseline, 'adapter': updated}
    atomic_json(args.output / 'holdout-report.json', report)
    emit(args.output, 'holdout_completed', **report)


if __name__ == '__main__':
    main()
