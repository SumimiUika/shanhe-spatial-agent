"""Train, resume, and evaluate selective NF4 Geo Agent adapters."""

import argparse
from collections import Counter
import hashlib
import json
import math
import os
from pathlib import Path
import random
import time
import uuid

import torch

from shanhe.train.modeling import BASES, ROOT, add_adapter, assistant_loss, encode, load_base
from shanhe.training_paths import model_location, same_model_location


def atomic_json(path, value):
    temp = path.with_name(f'{path.name}.{uuid.uuid4().hex}.tmp')
    with temp.open('w', encoding='utf-8') as handle:
        json.dump(value, handle, indent=2, ensure_ascii=False)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temp, path)


def emit(output, event, **fields):
    row = {'event': event, 'timestamp': time.time(), **fields}
    encoded = json.dumps(row, ensure_ascii=False)
    with (output / 'metrics.jsonl').open('a', encoding='utf-8') as handle:
        handle.write(encoded + '\n')
    print(encoded, flush=True)


def peak_memory():
    return {'allocated': round(torch.cuda.max_memory_allocated() / 2**20),
            'reserved': round(torch.cuda.max_memory_reserved() / 2**20)}


def trainable_weights(model):
    weights = [parameter for name, parameter in model.named_parameters() if parameter.requires_grad]
    if not weights or any(parameter.requires_grad and 'lora_' not in name
                          for name, parameter in model.named_parameters()):
        raise RuntimeError('Expected to update only LoRA parameters')
    return weights


def optimizer_step(optimizer, weights):
    gradient = torch.nn.utils.clip_grad_norm_(weights, 1.0, error_if_nonfinite=True)
    if not float(gradient) > 0:
        raise RuntimeError('No adapter gradient reached the optimizer')
    optimizer.step()
    optimizer.zero_grad(set_to_none=True)
    return float(gradient)


def checkpoint(output, model, optimizer, step, epoch, cursor):
    dest = output / f'checkpoint-{step:06d}'
    temp = output / f'.checkpoint-{step:06d}-{uuid.uuid4().hex}'
    model.save_pretrained(temp, safe_serialization=True)
    torch.save({'step': step, 'epoch': epoch, 'cursor': cursor, 'optimizer': optimizer.state_dict(),
                'cpu_rng': torch.random.get_rng_state(), 'cuda_rng': torch.cuda.get_rng_state()}, temp / 'trainer.pt')
    os.replace(temp, dest)
    atomic_json(output / 'latest.json', {'checkpoint': dest.name, 'step': step})
    return dest


def latest_checkpoint(output):
    paths = sorted(output.glob('checkpoint-[0-9]*'), reverse=True)
    for path in paths:
        if (path / 'trainer.pt').is_file() and (path / 'adapter_model.safetensors').is_file():
            return path
    return None


def read_rows(path, split):
    rows = [json.loads(line) for line in path.read_text(encoding='utf-8-sig').splitlines() if line.strip()]
    selected = [row for row in rows if row.get('split') == split]
    ids = [row['id'] for row in selected]
    if len(set(ids)) != len(ids):
        raise ValueError(f'Duplicate trajectory IDs in the {split} set')
    return selected


def configure(output, spec, *, resume):
    path = output / 'config.json'
    if path.exists():
        if not resume:
            raise FileExistsError(f'{output} already contains a run. Use --resume or choose a new output directory.')
        saved = json.loads(path.read_bytes())
        if same_model_location(spec['variant'], saved.get('model_path', ''), spec['model_path']):
            saved['model_path'] = spec['model_path']
        if saved != spec:
            raise ValueError('Resume requires the same dataset checksum, model and optimizer configuration')
    else:
        atomic_json(path, spec)


def sample_batch(processor, row, args, *, training=True):
    try:
        return encode(processor, row['messages'], args.data.parent, training=training,
                      image_edge=args.image_edge, max_tokens=args.max_tokens)
    except (OSError, ValueError, RuntimeError) as error:
        raise RuntimeError(f"Cannot encode trajectory {row['id']}: {error}") from error


def train(args, processor, base):
    rows = read_rows(args.data, 'train')
    if len(rows) < args.minimum_rows:
        raise ValueError(f'Expected {args.minimum_rows} verified training rows, found {len(rows)}')
    image_rows = sum(any(isinstance(message['content'], list) and any(part['type'] == 'image' for part in message['content'])
                         for message in row['messages']) for row in rows)
    if not image_rows:
        raise ValueError('The released training batch must contain visual observations')
    settings = {name: getattr(args, name) for name in ('variant', 'rank', 'learning_rate', 'seed',
                'image_edge', 'max_tokens', 'accumulate', 'epochs', 'gpu_budget_mib')}
    settings.update(data_sha256=hashlib.sha256(args.data.read_bytes()).hexdigest(),
                    model_path=model_location(args.variant, args.model_path or BASES[args.variant]),
                    rows=len(rows), image_rows=image_rows)
    if args.adapter:
        settings['initial_adapter_sha256'] = hashlib.sha256((args.adapter / 'adapter_model.safetensors').read_bytes()).hexdigest()
    configure(args.output, settings, resume=args.resume)
    previous = latest_checkpoint(args.output) if args.resume else None
    model = add_adapter(base, args.rank, previous or args.adapter)
    weights = trainable_weights(model)
    optim = torch.optim.AdamW(weights, lr=args.learning_rate)
    step = epoch = cursor = 0
    if previous:
        saved = torch.load(previous / 'trainer.pt', map_location='cpu', weights_only=True)
        step, epoch, cursor = (saved[name] for name in ('step', 'epoch', 'cursor'))
        optim.load_state_dict(saved['optimizer'])
        torch.random.set_rng_state(saved['cpu_rng'])
        torch.cuda.set_rng_state(saved['cuda_rng'])
        emit(args.output, 'resumed', checkpoint=str(previous), step=step, epoch=epoch, cursor=cursor)
    if args.max_updates and step >= args.max_updates:
        return
    last_saved = step
    for current_epoch in range(epoch, args.epochs):
        order = list(range(len(rows)))
        random.Random(args.seed + current_epoch).shuffle(order)
        offset = cursor if current_epoch == epoch else 0
        while offset < len(order):
            chunk = order[offset:offset + args.accumulate]
            loss_total = 0.0
            ids = []
            started = time.monotonic()
            for index in chunk:
                row = rows[index]
                encoded = sample_batch(processor, row, args)
                loss = assistant_loss(model, encoded)
                score = float(loss.detach())
                if not math.isfinite(score):
                    raise RuntimeError(f"Non-finite loss for trajectory {row['id']}")
                (loss / len(chunk)).backward()
                loss_total += score
                ids.append(row['id'])
                del encoded, loss
            gradient = optimizer_step(optim, weights)
            offset += len(chunk)
            step += 1
            ended_epoch = offset == len(order)
            ended_run = (ended_epoch and current_epoch + 1 == args.epochs) or (args.max_updates and step >= args.max_updates)
            emit(args.output, 'update', step=step, epoch=current_epoch, rows=ids,
                 loss=loss_total / len(chunk), gradient_norm=gradient,
                 seconds=round(time.monotonic() - started, 2), peak_mib=peak_memory())
            if step % args.checkpoint_every == 0 or ended_run:
                saved = checkpoint(args.output, model, optim, step,
                                   current_epoch + int(ended_epoch), 0 if ended_epoch else offset)
                last_saved = step
                emit(args.output, 'checkpoint', path=str(saved), step=step)
            if ended_run:
                emit(args.output, 'completed', steps=step, last_checkpoint=last_saved, peak_mib=peak_memory())
                return


def smoke(args, processor, base):
    originals = ROOT / 'xuxiake-data/museum-extras/book-images'
    images = sorted(originals.glob('*.jpg'))[:2]
    if len(images) != 2:
        raise RuntimeError('Two actual local archival images are required for the smoke probe')
    messages = [{'role': 'user', 'content': [*[{'type': 'image', 'image': str(path)} for path in images],
                  {'type': 'text', 'text': '检查给定的两张本地书影，输出检查对象，不判断出版年份。'}]},
                {'role': 'assistant', 'content': '{"evidence":"两张书影","publication_year":null}'}]
    model = add_adapter(base, args.rank)
    weights = trainable_weights(model)
    updated = next(parameter for name, parameter in model.named_parameters() if 'lora_B' in name)
    initial = updated.detach().cpu().clone()
    optim = torch.optim.AdamW(weights, lr=args.learning_rate)
    encoded = encode(processor, messages, training=True, image_edge=args.image_edge, max_tokens=args.max_tokens)
    loss = assistant_loss(model, encoded)
    value = float(loss.detach())
    if not math.isfinite(value):
        raise RuntimeError('Non-finite smoke loss')
    rows = int(encoded['input_ids'].shape[-1])
    loss.backward()
    gradient = optimizer_step(optim, weights)
    change = float((updated.detach().cpu() - initial).abs().max())
    if change <= 0:
        raise RuntimeError('The smoke update did not change adapter weights')
    dest = checkpoint(args.output, model, optim, 1, 0, 1)
    precision = peak_memory()
    del encoded, loss, weights, optim, updated
    base = model.unload()
    del model
    torch.cuda.empty_cache()
    restored = add_adapter(base, args.rank, dest, trainable=False)
    probe = encode(processor, messages[:-1], image_edge=args.image_edge, max_tokens=args.max_tokens)
    with torch.inference_mode():
        result = restored.generate(**probe, max_new_tokens=32, do_sample=False, use_cache=True)
    decoded = processor.tokenizer.decode(result[0, probe['input_ids'].shape[-1]:], skip_special_tokens=True)
    if not decoded.strip():
        raise RuntimeError('Reloaded adapter produced an empty response')
    emit(args.output, 'smoke_passed', loss=value, adapter_max_change=change, gradient_norm=gradient,
         input_tokens=rows, training_peak_mib=precision, peak_mib=peak_memory(), checkpoint=str(dest),
         model_reload_output=decoded, image_names=[path.name for path in images])


def evaluate(args, processor, base):
    rows = read_rows(args.data, args.split)
    if not rows:
        raise ValueError(f'No rows in {args.split} split')
    model = add_adapter(base, args.rank, args.adapter, trainable=False) if args.adapter else base.eval()
    hits = Counter()
    losses = []
    for row in rows:
        target = row['messages'][-1]['content']
        if not isinstance(target, str):
            target = ''.join(part['text'] for part in target if part['type'] == 'text')
        encoded = sample_batch(processor, row, args)
        with torch.inference_mode():
            losses.append(float(assistant_loss(model, encoded)))
        prompt = encode(processor, row['messages'][:-1], args.data.parent,
                        image_edge=args.image_edge, max_tokens=args.max_tokens)
        with torch.inference_mode():
            result = model.generate(**prompt, max_new_tokens=args.answer_tokens, do_sample=False)
        prediction = processor.tokenizer.decode(result[0, prompt['input_ids'].shape[-1]:], skip_special_tokens=True)
        try:
            expected, actual = json.loads(target), json.loads(prediction)
            hits['valid_json'] += 1
            hits['exact_action'] += int(expected == actual)
        except (json.JSONDecodeError, TypeError):
            pass
        emit(args.output, 'evaluation_sample', id=row['id'], target=target, prediction=prediction, loss=losses[-1])
    report = {'samples': len(rows), 'split': args.split, 'mean_assistant_loss': sum(losses)/len(rows),
              'valid_json': hits['valid_json'], 'exact_action': hits['exact_action'], 'peak_mib': peak_memory()}
    atomic_json(args.output / 'evaluation.json', report)
    emit(args.output, 'evaluation_completed', **report)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=('smoke', 'train', 'eval'))
    parser.add_argument('--variant', choices=BASES, default='qwen35')
    parser.add_argument('--model-path', type=Path)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--data', type=Path)
    parser.add_argument('--adapter', type=Path)
    parser.add_argument('--rank', type=int, default=8)
    parser.add_argument('--learning-rate', type=float, default=2e-4)
    parser.add_argument('--seed', type=int, default=52)
    parser.add_argument('--image-edge', type=int, default=512)
    parser.add_argument('--max-tokens', type=int, default=1600)
    parser.add_argument('--gpu-budget-mib', type=int, default=7552)
    parser.add_argument('--accumulate', type=int, default=4)
    parser.add_argument('--epochs', type=int, default=1)
    parser.add_argument('--max-updates', type=int, default=0)
    parser.add_argument('--checkpoint-every', type=int, default=5)
    parser.add_argument('--minimum-rows', type=int, default=60)
    parser.add_argument('--resume', action='store_true')
    parser.add_argument('--split', choices=('train', 'dev', 'test'), default='test')
    parser.add_argument('--answer-tokens', type=int, default=128)
    args = parser.parse_args()
    if args.mode != 'smoke' and args.data is None:
        parser.error('--data is required for training and evaluation')
    if min(args.rank, args.checkpoint_every, args.accumulate, args.epochs, args.image_edge, args.max_tokens) < 1:
        parser.error('rank, checkpoint interval, accumulation, epochs and input limits must be positive')
    args.output.mkdir(parents=True, exist_ok=True)
    torch.manual_seed(args.seed)
    total = torch.cuda.get_device_properties(0).total_memory / 2**20
    torch.cuda.set_per_process_memory_fraction(min(1.0, args.gpu_budget_mib / total), device=0)
    torch.cuda.reset_peak_memory_stats()
    processor, base, precision = load_base(args.variant, args.model_path)
    emit(args.output, 'model_loaded', pid=os.getpid(), mode=args.mode, precision=precision, peak_mib=peak_memory())
    {'train': train, 'smoke': smoke, 'eval': evaluate}[args.mode](args, processor, base)


if __name__ == '__main__':
    main()
