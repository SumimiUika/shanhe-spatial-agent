"""Optimize local Geo Agent decision prompts against executed tool feedback."""

import argparse
import json
import os
from pathlib import Path
from urllib.parse import urlparse

from shanhe.trajectories import append, read_rows, replay
from shanhe.training_paths import training_image


def examples(dspy, path, family, expected_split, limit):
    inputs = ('request', 'image') if family == 'vision' else ('request',)
    accepted = []
    for task in read_rows(path):
        if task.get('split') != expected_split or task.get('family') != family:
            continue
        example = {'request': task['prompt'], 'expected': task['expected'], 'task_id': task['id'],
                   'group': task['task_group'], 'parent_asset': task.get('parent_asset')}
        if family == 'vision':
            image = training_image(task['image'], path.parent)
            example['image'] = dspy.Image.from_file(str(image))
        accepted.append(dspy.Example(**example).with_inputs(*inputs))
        if len(accepted) >= limit:
            break
    if not accepted:
        raise ValueError(f'No {expected_split} {family} tasks in {path}')
    return accepted


def unique_groups(*collections):
    groups = set()
    assets = set()
    for examples in collections:
        current = {example.group for example in examples}
        new_assets = {example.parent_asset for example in examples if example.parent_asset}
        if groups.intersection(current) or assets.intersection(new_assets):
            raise ValueError('GEPA splits overlap by task group or source asset')
        groups.update(current)
        assets.update(new_assets)


def run(args):
    args.output.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault('DSPY_CACHEDIR', str(args.output / 'dspy-cache'))
    os.environ.setdefault('LITELLM_LOCAL_MODEL_COST_MAP', 'True')
    import dspy

    from shanhe.geo import GeoTools

    if urlparse(args.host).hostname not in {'127.0.0.1', 'localhost', '::1'}:
        raise ValueError('GEPA model access is restricted to the local inference service')
    geo = GeoTools()
    lm = dspy.LM(f'openai/{args.model}', api_base=args.host.rstrip('/') + '/v1', api_key='local-ollama',
                 temperature=0.0, max_tokens=500, reasoning_effort='none', cache=True)
    reflector = dspy.LM(f'openai/{args.model}', api_base=args.host.rstrip('/') + '/v1', api_key='local-ollama',
                        temperature=0.7, max_tokens=1200, reasoning_effort='none', cache=True)
    dspy.configure(lm=lm)

    class TextAction(dspy.Signature):
        """Choose the correct geographic tool and arguments given the available evidence. Use meters for distance."""
        request: str = dspy.InputField()
        action: str = dspy.OutputField(desc='One JSON object with fields tool and arguments')

    class VisualAction(dspy.Signature):
        """Read the image and the supplied legend, then select the appropriate real geographic tool and arguments."""
        request: str = dspy.InputField()
        image: dspy.Image = dspy.InputField()
        action: str = dspy.OutputField(desc='One JSON object with fields tool and arguments')

    class ToolDecision(dspy.Module):
        def __init__(self):
            self.decision = dspy.Predict(VisualAction if args.family == 'vision' else TextAction)

        def forward(self, request, image=None):
            if image is not None:
                return self.decision(request=request, image=image)
            return self.decision(request=request)

    cache = {}

    def metric(gold, prediction, trace=None, pred_name=None, pred_trace=None):
        key = (gold.task_id, prediction.action)
        if key not in cache:
            cache[key] = replay(geo, prediction.action, gold.expected)
        result = cache[key]
        feedback = json.dumps(result, ensure_ascii=False)
        append(args.output / 'rollout-metrics.jsonl', {'task_id': gold.task_id, 'role': pred_name, 'feedback': result})
        return dspy.Prediction(score=float(result['ok']), feedback=feedback)

    train = examples(dspy, args.train, args.family, 'train', args.train_limit)
    development = examples(dspy, args.development, args.family, 'development', args.eval_limit)
    test = examples(dspy, args.test, args.family, 'test', args.eval_limit) if args.test else []
    unique_groups(train, development, test)
    baseline = ToolDecision()
    optimizer = dspy.GEPA(metric=metric, max_metric_calls=args.budget, reflection_lm=reflector,
                          num_threads=1, track_stats=True, seed=52)
    optimized = optimizer.compile(baseline, trainset=train, valset=development)
    optimized.save(str(args.output / 'optimized.json'))
    scores = {'family': args.family, 'metric_budget': args.budget,
              'execution_evaluations': len(cache), 'baseline_instruction': baseline.decision.signature.instructions,
              'selected_instruction': optimized.decision.signature.instructions}
    if test:
        for name, program in (('baseline', baseline), ('optimized', optimized)):
            scores[name] = sum(metric(task, program(**task.inputs())).score for task in test) / len(test)
        scores['test_examples'] = len(test)
    (args.output / 'report.json').write_text(json.dumps(scores, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(scores, ensure_ascii=False, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--train', required=True, type=Path)
    parser.add_argument('--development', required=True, type=Path)
    parser.add_argument('--test', type=Path)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--family', choices=('text', 'spatial', 'vision'), required=True)
    parser.add_argument('--host', default='http://127.0.0.1:11435')
    parser.add_argument('--model', default='qwen3.5:9b-q4_K_M')
    parser.add_argument('--budget', type=int, default=80)
    parser.add_argument('--train-limit', type=int, default=20)
    parser.add_argument('--eval-limit', type=int, default=12)
    args = parser.parse_args()
    if min(args.budget, args.train_limit, args.eval_limit) < 1:
        parser.error('Evaluation budget and split sizes must be positive')
    run(args)


if __name__ == '__main__':
    main()
