import argparse
import hashlib
import json
from pathlib import Path
import re
import time

from peft import LoraConfig, PeftModel, get_peft_model
from PIL import Image
import torch
from torch.nn import functional as F
from transformers import AutoConfig, AutoModelForImageTextToText, AutoProcessor, BitsAndBytesConfig


ROOT = Path(__file__).resolve().parent
ASSETS = ROOT.parent
BASES = {
    'lfm3': ('LFM3-VL-2B', 'LiquidAI/LFM3-VL-2B'),
    'qwen4b': ('Qwen3-VL-4B-Instruct-bnb-4bit', 'unsloth/Qwen3-VL-4B-Instruct-bnb-4bit'),
    'qwen4b_int8': ('Qwen3-VL-4B-Instruct', 'Qwen/Qwen3-VL-4B-Instruct'),
    'qwen35_4b_int8': ('Qwen3.5-4B', 'Qwen/Qwen3.5-4B'),
}
DATA = [
    (['flood-overview', 'bridge-span'], '结合全图和桥梁局部，分别说明可见线索和无法确认的成因。',
     '可见：桥梁和道路靠近浑浊水体。无法确认：桥孔是否被漂浮物堵塞，也无法确认上游水位是否因此抬升。'),
    (['flood-overview', 'road-edge'], '根据全图和路缘裁块，能否确定道路失去通行功能？请说明证据。',
     '可见：水体靠近路缘，道路仍有可辨认的路段。推断：道路可能受洪水影响。仅凭这两幅图无法确定是否中断通行。'),
    (['woodland', 'bridge-span'], '这两个地物之间可能形成什么级联影响？区分可见与推断。',
     '可见：林地邻近水体，另一处裁块显示桥梁。推断：若漂浮物被水带到桥孔并阻塞过水断面，可能形成回水。堵塞尚未确认。'),
]


def verify_source(base):
    listing = json.loads((ASSETS / 'lfm3-files.json').read_bytes())
    for record in listing:
        if not record['path'].endswith('.py') or '/' in record['path']:
            continue
        content = (base / record['path']).read_bytes()
        oid = hashlib.sha1(f'blob {len(content)}\0'.encode() + content).hexdigest()
        if oid != record['oid']:
            raise ValueError(f'Git object hash mismatched for {record["path"]}')


def conversation(names, question, answer=None, *, stress=False):
    images = []
    for name in names:
        with Image.open(ASSETS / f'{name}.png') as image:
            rgb = image.convert('RGB')
            if stress:
                longest = 768 if name == 'flood-overview' else 512
                scale = longest / max(rgb.size)
                rgb = rgb.resize(tuple(round(length * scale) for length in rgb.size), Image.Resampling.BICUBIC)
            images.append({'type': 'image', 'image': rgb})
    messages = [{'role': 'user', 'content': [*images, {'type': 'text', 'text': question}]}]
    if answer is not None:
        messages.append({'role': 'assistant', 'content': [{'type': 'text', 'text': answer}]})
    return messages


def encode(processor, messages, *, lfm3, training=False, device='cuda:0'):
    template = {'tokenize': True, 'return_dict': True, 'return_tensors': 'pt', 'enable_thinking': False}
    inputs = processor.apply_chat_template(messages, add_generation_prompt=not training,
                                           return_assistant_tokens_mask=training and lfm3, **template)
    if training:
        if 'assistant_masks' in inputs:
            mask = torch.as_tensor(inputs.pop('assistant_masks')).bool().reshape_as(inputs['input_ids'])
        else:
            prefix = processor.apply_chat_template(messages[:-1], add_generation_prompt=True, **template)['input_ids']
            ids = inputs['input_ids']
            if not torch.equal(prefix, ids[:, :prefix.shape[1]]):
                raise ValueError('Prompt tokens do not match training sequence prefix')
            mask = torch.arange(ids.shape[1]).unsqueeze(0) >= prefix.shape[1]
        if not mask.any():
            raise ValueError('No assistant tokens are labeled')
        inputs['labels'] = inputs['input_ids'].masked_fill(~mask, -100)
    return inputs.to(device, dtype=torch.bfloat16)


def batch(processor, names, question, answer=None, *, lfm3, stress=False):
    return encode(processor, conversation(names, question, answer, stress=stress),
                  lfm3=lfm3, training=answer is not None)


def load_base(variant):
    if not torch.cuda.is_available() or not torch.cuda.is_bf16_supported():
        raise RuntimeError('CUDA BF16 device is required for this run')
    directory, _ = BASES[variant]
    base_path = ROOT / directory
    lfm3 = variant == 'lfm3'
    if lfm3:
        verify_source(base_path)
    processor = AutoProcessor.from_pretrained(base_path, trust_remote_code=lfm3, local_files_only=True)
    config = AutoConfig.from_pretrained(base_path, trust_remote_code=lfm3, local_files_only=True)
    quantization = {}
    if variant == 'qwen4b':
        # The checkpoint stores its vision tower in BF16. Transformers 5 matches skip paths from the root.
        config.quantization_config['llm_int8_skip_modules'].append('model.visual')
    elif variant in {'qwen4b_int8', 'qwen35_4b_int8'}:
        quantization['quantization_config'] = BitsAndBytesConfig(
            load_in_8bit=True, llm_int8_skip_modules=['model.visual', 'lm_head'],
            llm_int8_threshold=6.0,
        )
    base = AutoModelForImageTextToText.from_pretrained(
        base_path, config=config, trust_remote_code=lfm3, local_files_only=True, dtype=torch.bfloat16,
        device_map={'': 'cuda:0'}, attn_implementation='sdpa', **quantization,
    )
    quantized_flags = {'qwen4b': 'is_loaded_in_4bit', 'qwen4b_int8': 'is_loaded_in_8bit',
                       'qwen35_4b_int8': 'is_loaded_in_8bit'}
    if variant in quantized_flags and not getattr(base, quantized_flags[variant], False):
        raise RuntimeError(f'Unexpected weight precision for {variant}')
    if not lfm3:
        vision_modules = list(base.model.visual.modules())
        if any(type(module).__name__ in {'Linear4bit', 'Linear8bitLt'} for module in vision_modules):
            raise RuntimeError('Visual weights must stay at original precision')
    return processor, base


def training_loss(model, data, target_only):
    if not target_only:
        return model(**data, use_cache=False).loss
    model_inputs = dict(data)
    labels = model_inputs.pop('labels')
    first_label = int(labels.ne(-100).nonzero()[0, -1])
    suffix = labels.shape[-1] - first_label
    result = model(**model_inputs, logits_to_keep=suffix + 1, use_cache=False)
    logits = result.logits[:, :-1, :].float().flatten(0, 1)
    return F.cross_entropy(logits, labels[:, -suffix:].flatten(), ignore_index=-100)


def run(steps, variant, gpu_budget_mib=0, target_only=False, run_name=None):
    start = time.perf_counter()
    torch.manual_seed(52)
    _, model_id = BASES[variant]
    run_name = run_name or variant
    adapter = ROOT / f'{run_name}-disaster-smoke-adapter'
    lfm3 = variant == 'lfm3'
    if gpu_budget_mib:
        total = torch.cuda.get_device_properties(0).total_memory
        torch.cuda.set_per_process_memory_fraction(gpu_budget_mib * 2**20 / total, device=0)
    torch.cuda.reset_peak_memory_stats()
    processor, base = load_base(variant)
    load_peak = round(torch.cuda.max_memory_reserved() / 2**20)
    torch.cuda.empty_cache()
    torch.cuda.reset_peak_memory_stats()
    base.config.use_cache = False
    base.gradient_checkpointing_enable(gradient_checkpointing_kwargs={'use_reentrant': False})
    projections = {'q_proj', 'v_proj'}
    if variant == 'qwen35_4b_int8':
        projections.add('in_proj_qkv')
    targets = [name for name, module in base.named_modules()
               if '.language_model.' in name and isinstance(module, torch.nn.Linear)
               and name.rsplit('.', 1)[-1] in projections]
    if not targets:
        raise ValueError('No language attention projections matched for LoRA')
    model = get_peft_model(base, LoraConfig(r=8, lora_alpha=16, target_modules=targets, bias='none'))
    trainable = {name: parameter for name, parameter in model.named_parameters() if parameter.requires_grad}
    if not trainable or any('lora_' not in name for name in trainable):
        raise ValueError('Expected only LoRA parameters to be trainable')
    parameter = next(value for name, value in trainable.items() if 'lora_B' in name)
    initial = parameter.detach().float().cpu().clone()
    optimizer = torch.optim.AdamW(trainable.values(), lr=2e-4)
    model.train()
    records = []
    trainable_count = sum(value.numel() for value in trainable.values())
    for step in range(steps):
        started = time.perf_counter()
        stress = step >= (steps + 1) // 2
        data = batch(processor, *DATA[step % len(DATA)], lfm3=lfm3, stress=stress)
        optimizer.zero_grad(set_to_none=True)
        loss = training_loss(model, data, target_only)
        if not torch.isfinite(loss):
            raise RuntimeError(f'Nonfinite loss at step {step + 1}')
        loss.backward()
        optimizer.step()
        records.append({'step': step + 1, 'loss': round(loss.item(), 5),
                        'tokens': data['input_ids'].numel(), 'resized_for_stress': stress,
                        'seconds': round(time.perf_counter() - started, 2)})
        print(records[-1], flush=True)
    change = (parameter.detach().float().cpu() - initial).abs().max().item()
    if change <= 0:
        raise RuntimeError('The adapter weights did not update')
    model.save_pretrained(adapter)
    training_allocated = round(torch.cuda.max_memory_allocated() / 2**20)
    training_reserved = round(torch.cuda.max_memory_reserved() / 2**20)
    del optimizer, data, loss, trainable, parameter
    unloaded = model.unload()
    del model
    torch.cuda.empty_cache()
    torch.cuda.reset_peak_memory_stats()
    unloaded.gradient_checkpointing_disable()
    reloaded = PeftModel.from_pretrained(unloaded, adapter).eval()
    probe = batch(processor, ['flood-overview', 'road-edge'],
                  '只用两句话，说明路缘附近哪些事实能从图像确认，哪些仍然不确定。', lfm3=lfm3)
    with torch.inference_mode():
        output = reloaded.generate(**probe, max_new_tokens=96, do_sample=False, use_cache=True)
    generated = processor.tokenizer.decode(output[0, probe['input_ids'].shape[1]:], skip_special_tokens=True)
    if not generated.strip():
        raise RuntimeError('Reloaded adapter produced an empty response')
    precisions = {'lfm3': 'BF16 base, FP32 LoRA weights',
                  'qwen4b': 'NF4 language weights, BF16 vision, FP32 LoRA weights',
                  'qwen4b_int8': 'LLM.int8 language weights, BF16 vision, FP32 LoRA weights',
                  'qwen35_4b_int8': 'LLM.int8 language weights, BF16 vision, FP32 LoRA weights'}
    reload_allocated = round(torch.cuda.max_memory_allocated() / 2**20)
    reload_reserved = round(torch.cuda.max_memory_reserved() / 2**20)
    result = {'model': model_id, 'precision': precisions[variant], 'gpu_budget_mib': gpu_budget_mib,
              'target_only_logits': target_only, 'load_peak_reserved_mib': load_peak,
              'training_peak_reserved_mib': training_reserved, 'reload_peak_reserved_mib': reload_reserved,
              'smoke_samples': len(DATA), 'steps': records, 'lora_weight_max_change': change,
              'trainable_parameters': trainable_count,
              'target_modules': len(targets), 'peak_allocated_mib': max(training_allocated, reload_allocated),
              'peak_reserved_mib': max(load_peak, training_reserved, reload_reserved),
              'seconds': round(time.perf_counter() - start, 1), 'reload_probe': generated}
    (ROOT / f'{run_name}-lora-run.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(result, ensure_ascii=False, indent=2), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--steps', type=int, default=6)
    parser.add_argument('--variant', choices=BASES, default='lfm3')
    parser.add_argument('--gpu-budget-mib', type=int, default=0)
    parser.add_argument('--target-only-logits', action='store_true')
    parser.add_argument('--run-name')
    args = parser.parse_args()
    if args.run_name and not re.fullmatch(r'[a-z0-9][a-z0-9_-]{0,63}', args.run_name):
        parser.error('--run-name must contain 1–64 lowercase letters, digits, underscores, or hyphens')
    run(args.steps, args.variant, args.gpu_budget_mib, args.target_only_logits, args.run_name)
