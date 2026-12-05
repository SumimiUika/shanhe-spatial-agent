"""Offline direct preference optimization from replayed geographic decisions."""

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path

import torch
from torch.nn import functional as F

from shanhe.train.modeling import BASES, add_adapter, encode, load_base
from shanhe.train.train import atomic_json, checkpoint, emit, optimizer_step, peak_memory, read_rows, trainable_weights


def preference_pairs(data, include_vision=False):
    rows = read_rows(data, 'train')
    pairs = []
    for row in rows:
        context = row['messages'][:-1]
        images = any(isinstance(message['content'], list)
                     and any(part['type'] == 'image' for part in message['content']) for message in context)
        if images and not include_vision:
            continue
        provenance = row.get('provenance', {})
        student = provenance.get('student', {})
        rejected = student.get('raw', '').strip()
        if not (provenance.get('replay', {}).get('ok') and student.get('feedback', {}).get('ok') is False and rejected):
            continue
        pairs.append((row['id'], row['messages'], [*context, {'role': 'assistant', 'content': rejected}],
                      'vision' if images else 'text'))
    return pairs


def sequence_logp(model, processor, messages, args):
    inputs = dict(encode(processor, messages, args.data.parent, training=True, max_tokens=args.max_tokens))
    labels = inputs.pop('labels')
    targets = labels[labels.ne(-100)]
    logits = model(**inputs, logits_to_keep=targets.numel() + 1, use_cache=False).logits[0, :-1].float()
    return -F.cross_entropy(logits, targets, reduction='sum')


def reference_scores(model, processor, pairs, args):
    path = args.output / 'reference.json'
    fingerprint = {
        'dataset': hashlib.sha256(args.data.read_bytes()).hexdigest(),
        'adapter': hashlib.sha256((args.adapter / 'adapter_model.safetensors').read_bytes()).hexdigest(),
        'variant': args.variant, 'max_tokens': args.max_tokens, 'ids': [key for key, _, _, _ in pairs],
    }
    if path.exists():
        previous = json.loads(path.read_bytes())
        if previous['fingerprint'] != fingerprint:
            raise RuntimeError('Cached DPO reference scores belong to a different input or adapter')
        return previous['scores']
    model.eval()
    with torch.no_grad():
        scores = {key: [float(sequence_logp(model, processor, messages, args)) for messages in (chosen, rejected)]
                  for key, chosen, rejected, _ in pairs}
    atomic_json(path, {'fingerprint': fingerprint, 'scores': scores})
    return scores


def run(args):
    pairs = preference_pairs(args.data, args.include_vision)[:args.max_pairs]
    if len(pairs) < 2:
        raise ValueError('Need at least two decisions with a replayed correction and a genuine failed student rollout')
    args.output.mkdir(parents=True, exist_ok=True)
    if (args.output / 'latest.json').exists():
        raise FileExistsError('Choose a new DPO run directory')
    torch.manual_seed(52)
    total = torch.cuda.get_device_properties(0).total_memory / 2**20
    torch.cuda.set_per_process_memory_fraction(min(1.0, args.gpu_budget_mib / total), device=0)
    processor, base, precision = load_base(args.variant, args.model_path)
    model = add_adapter(base, 8, args.adapter)
    weights = trainable_weights(model)
    # Checkpointing activation requires train mode. Zero dropout ensures the two
    # sequential policy passes below evaluate the same deterministic objective.
    for layer in model.modules():
        if isinstance(layer, torch.nn.Dropout):
            layer.p = 0.0
    ref = reference_scores(model, processor, pairs, args)
    model.train()
    optimizer = torch.optim.AdamW(weights, lr=args.learning_rate)
    emit(args.output, 'dpo_started', pairs=len(pairs), by_modality=dict(Counter(pair[3] for pair in pairs)), precision=precision)
    for step, (key, chosen, rejected, modality) in enumerate(pairs, 1):
        with torch.no_grad():
            chosen_score = sequence_logp(model, processor, chosen, args)
            rejected_score = sequence_logp(model, processor, rejected, args)
            logit = args.beta * (chosen_score - rejected_score - (ref[key][0] - ref[key][1]))
            loss = -F.logsigmoid(logit)
            coeff = -args.beta * torch.sigmoid(-logit)
        if not bool(torch.isfinite(loss)):
            raise RuntimeError(f'Non-finite DPO loss for {key}')
        # Backpropagate the exact DPO derivative, releasing each sequence graph
        # before creating the next one on an 8 GiB GPU.
        (coeff * sequence_logp(model, processor, chosen, args)).backward()
        (-coeff * sequence_logp(model, processor, rejected, args)).backward()
        gradient = optimizer_step(optimizer, weights)
        emit(args.output, 'dpo_update', step=step, id=key, modality=modality, loss=float(loss), gradient_norm=gradient,
             peak_mib=peak_memory())
        if step % 8 == 0 or step == len(pairs):
            checkpoint(args.output, model, optimizer, step, int(step == len(pairs)), step)
    emit(args.output, 'dpo_completed', steps=len(pairs), peak_mib=peak_memory())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data', required=True, type=Path)
    parser.add_argument('--adapter', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--variant', choices=BASES, default='qwen35')
    parser.add_argument('--model-path', type=Path)
    parser.add_argument('--max-pairs', type=int, default=60)
    parser.add_argument('--include-vision', action='store_true', help='Also use verified pairs with original image inputs')
    parser.add_argument('--learning-rate', type=float, default=5e-5)
    parser.add_argument('--beta', type=float, default=0.1)
    parser.add_argument('--max-tokens', type=int, default=1200)
    parser.add_argument('--gpu-budget-mib', type=int, default=7552)
    args = parser.parse_args()
    if args.beta <= 0 or args.max_pairs < 2:
        parser.error('Beta must be positive and at least two pairs are required')
    run(args)


if __name__ == '__main__':
    main()
