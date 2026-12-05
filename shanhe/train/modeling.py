from collections import Counter
import json
from pathlib import Path
import re
import struct

from PIL import Image, ImageOps
from safetensors import safe_open
import torch
from peft import LoraConfig, PeftModel, get_peft_model
from transformers import AutoConfig, AutoModelForImageTextToText, AutoProcessor, BitsAndBytesConfig

from shanhe.training_paths import MODEL_LAYOUTS, PROJECT_ROOT as ROOT, training_image

BASES = {
    variant: next((ROOT / layout for layout in layouts if (ROOT / layout).is_dir()), ROOT / layouts[0])
    for variant, layouts in MODEL_LAYOUTS.items()
}
PROTECTED = {
    'visual', 'vision_tower', 'multi_modal_projector', 'projector', 'merger',
    'modality_projection', 'embed_tokens', 'embedding', 'lm_head', 'router',
}


def checkpoint_headers(path):
    for shard in sorted(path.glob('*.safetensors')):
        with shard.open('rb') as handle:
            length = struct.unpack('<Q', handle.read(8))[0]
            header = json.loads(handle.read(length))
        yield shard, {name: item['dtype'] for name, item in header.items() if name != '__metadata__'}


def protected_parameter(name):
    return bool(PROTECTED.intersection(name.split('.'))) or any('norm' in part for part in name.split('.'))


def preserve_and_check_native_precision(model, headers):
    params = dict(model.named_parameters(remove_duplicate=False))
    omitted_by_model_class = tuple(getattr(model, '_keys_to_ignore_on_load_unexpected', None) or ())
    audited = Counter()
    seen_visual = False
    native_float32 = []
    for shard, source in headers:
        restore = []
        for name, precision in source.items():
            if precision not in {'F32', 'BF16', 'F16'} or not (precision == 'F32' or protected_parameter(name)):
                continue
            param = params.get(name)
            if param is None:
                if 'visual' not in name.split('.') and any(re.match(pattern, name) for pattern in omitted_by_model_class):
                    audited['upstream_omitted_auxiliary'] += 1
                    continue
                raise RuntimeError(f'Native-precision weight {name} was not loaded')
            expected = {'F32': torch.float32, 'BF16': torch.bfloat16, 'F16': torch.float16}[precision]
            if precision == 'F32' and param.dtype != expected:
                restore.append(name)
            elif param.dtype != expected:
                raise RuntimeError(f'Native-precision weight {name} is {param.dtype}, expected {expected}')
            if 'visual' in name.split('.'):
                seen_visual = True
                audited[f'vision_{precision}'] += 1
            else:
                audited[f'protected_{precision}'] += 1
        if restore:
            with safe_open(shard, framework='pt', device='cpu') as tensors, torch.no_grad():
                for name in restore:
                    param = params[name]
                    param.data = tensors.get_tensor(name).to(param.device)
            native_float32.extend(restore)
    if not seen_visual:
        raise RuntimeError('Expected native vision parameters in the checkpoint')
    audited['restored_native_f32'] = len(native_float32)
    if model.config.get_text_config().tie_word_embeddings:
        if model.get_input_embeddings().weight is not model.get_output_embeddings().weight:
            raise RuntimeError('Input embedding and output head lost their checkpoint weight sharing')
    return dict(audited)


def load_base(variant, model_path=None):
    if not torch.cuda.is_available() or not torch.cuda.is_bf16_supported():
        raise RuntimeError('A CUDA device with BF16 support is required')
    path = Path(model_path).resolve() if model_path else BASES[variant]
    headers = list(checkpoint_headers(path))
    if not headers:
        raise FileNotFoundError(f'No local model shards in {path}')
    processor = AutoProcessor.from_pretrained(path, local_files_only=True)
    config = AutoConfig.from_pretrained(path, local_files_only=True)
    # These strings are regex prefixes in Transformers 5, so protect the whole tower.
    skips = sorted(PROTECTED | {'model.visual', 'model.language_model.embed_tokens'})
    kwargs = {}
    native_quant = getattr(config, 'quantization_config', None)
    if native_quant:
        if not (native_quant.get('load_in_4bit') and native_quant.get('bnb_4bit_quant_type') == 'nf4'
                and native_quant.get('bnb_4bit_use_double_quant')):
            raise ValueError('The pre-quantized checkpoint must use double-quantized NF4')
        native_quant['llm_int8_skip_modules'] = sorted(set(native_quant.get('llm_int8_skip_modules') or []) | set(skips))
    else:
        kwargs['quantization_config'] = BitsAndBytesConfig(
            load_in_4bit=True, bnb_4bit_quant_type='nf4', bnb_4bit_use_double_quant=True,
            bnb_4bit_compute_dtype=torch.bfloat16, llm_int8_skip_modules=skips,
        )
    model = AutoModelForImageTextToText.from_pretrained(
        path, config=config, local_files_only=True, dtype=torch.bfloat16, device_map={'': 'cuda:0'},
        attn_implementation='sdpa', **kwargs,
    )
    quantized = [(name, module) for name, module in model.named_modules()
                 if type(module).__name__ == 'Linear4bit']
    if not (getattr(model, 'is_loaded_in_4bit', False) and quantized):
        raise RuntimeError('The model did not load NF4 language linear modules')
    for name, module in quantized:
        if not name.startswith('model.language_model.') or protected_parameter(name):
            raise RuntimeError(f'Unexpected quantization of {name}')
        if module.weight.quant_type != 'nf4' or module.compute_dtype != torch.bfloat16:
            raise RuntimeError(f'Unexpected quantization settings for {name}')
    precision = preserve_and_check_native_precision(model, headers)
    precision.update(quantized_language_linear=len(quantized), base=str(path), variant=variant)
    model.requires_grad_(False)
    return processor, model, precision


def add_adapter(base, rank, checkpoint=None, *, trainable=True):
    if trainable:
        base.config.use_cache = False
        base.gradient_checkpointing_enable(gradient_checkpointing_kwargs={'use_reentrant': False})
    if checkpoint is not None:
        model = PeftModel.from_pretrained(base, checkpoint, is_trainable=trainable)
        return model.train() if trainable else model.eval()
    projections = {'q_proj', 'v_proj', 'in_proj_qkv'}
    targets = [name for name, module in base.named_modules()
               if name.startswith('model.language_model.') and isinstance(module, torch.nn.Linear)
               and name.rsplit('.', 1)[-1] in projections]
    if not targets:
        raise RuntimeError('No eligible language attention projections for LoRA')
    return get_peft_model(base, LoraConfig(r=rank, lora_alpha=2 * rank, target_modules=targets, bias='none')).train()


def encode(processor, messages, data_root=None, *, training=False, image_edge=512, max_tokens=1600):
    data_root = Path(data_root) if data_root else Path.cwd()
    inputs = []
    for message in messages:
        content = []
        parts = message['content']
        if isinstance(parts, str):
            parts = [{'type': 'text', 'text': parts}]
        for part in parts:
            if part['type'] == 'text':
                content.append(part)
            elif part['type'] == 'image':
                path = training_image(part['image'], data_root)
                with Image.open(path) as source:
                    rgb = ImageOps.exif_transpose(source).convert('RGB')
                    rgb.thumbnail((image_edge, image_edge), Image.Resampling.LANCZOS)
                content.append({'type': 'image', 'image': rgb})
            else:
                raise ValueError(f"Unsupported modality {part['type']!r}")
        inputs.append({'role': message['role'], 'content': content})
    if training and inputs[-1]['role'] != 'assistant':
        raise ValueError('Each training row must end with the assistant decision to supervise')
    template = dict(tokenize=True, return_dict=True, return_tensors='pt', enable_thinking=False)
    encoded = processor.apply_chat_template(inputs, add_generation_prompt=not training, **template)
    if any(part['type'] == 'image' for item in inputs for part in item['content']) and 'pixel_values' not in encoded:
        raise RuntimeError('Visual input did not produce pixel tensors')
    ids = encoded['input_ids']
    if ids.shape[-1] > max_tokens:
        raise ValueError(f'Context has {ids.shape[-1]} tokens, limit is {max_tokens}')
    if training:
        prefix = processor.apply_chat_template(inputs[:-1], add_generation_prompt=True, **template)['input_ids']
        start = prefix.shape[-1]
        if start >= ids.shape[-1] or not torch.equal(ids[:, :start], prefix):
            raise RuntimeError('Cannot identify an exact assistant-only target suffix')
        labels = ids.clone()
        labels[:, :start] = -100
        encoded['labels'] = labels
    return encoded.to('cuda:0', dtype=torch.bfloat16)


def assistant_loss(model, encoded):
    inputs = dict(encoded)
    labels = inputs.pop('labels')
    target_length = int(labels.ne(-100).sum())
    logits = model(**inputs, logits_to_keep=target_length + 1, use_cache=False).logits[:, :-1, :]
    return torch.nn.functional.cross_entropy(logits.float().flatten(0, 1), labels[:, -target_length:].flatten())
