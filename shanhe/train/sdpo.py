"""TRL SDPO with per-rollout feedback from the actual geographic tools."""

import argparse
from importlib.metadata import version
import json
from pathlib import Path

from shanhe.trajectories import identity, prompt, read_rows, replay


def task_rows(path):
    chosen = []
    for task in read_rows(path):
        if task.get('split') != 'train' or task.get('image'):
            continue
        messages = [{'role': msg['role'], 'content': '\n'.join(part['text'] for part in msg['content'])}
                    for msg in prompt(task)]
        chosen.append({'prompt': messages, 'task_id': task['id'], 'expected': task['expected']})
    return chosen


def run(args):
    if version('trl') != '1.19.0':
        raise RuntimeError('The online feedback adapter targets TRL 1.19.0')

    import torch
    from datasets import Dataset
    from transformers import TrainerCallback
    from trl.experimental.sdpo import SDPOConfig, SDPOTrainer

    from shanhe.geo import GeoTools
    from shanhe.train.modeling import add_adapter, load_base
    from shanhe.train.train import emit, peak_memory, trainable_weights

    rows = task_rows(args.tasks)
    if not rows:
        raise ValueError('No text-only training tasks with expected tool calls')
    args.output.mkdir(parents=True, exist_ok=True)
    torch.manual_seed(52)
    total = torch.cuda.get_device_properties(0).total_memory / 2**20
    torch.cuda.set_per_process_memory_fraction(min(1.0, args.gpu_budget_mib / total), device=0)
    processor, base, precision = load_base(args.variant, args.model_path)
    student = add_adapter(base, 8, args.adapter)
    original_native_precision = {name: parameter.dtype for name, parameter in student.named_parameters()
                                 if parameter.is_floating_point() and not parameter.requires_grad}
    initial_learned = {name: parameter.detach().cpu().clone() for name, parameter in student.named_parameters()
                       if parameter.requires_grad}
    geo = GeoTools()
    audit = {'receipts': [], 'active_batches': 0}

    class ExecutionSDPOTrainer(SDPOTrainer):
        def sample_rollouts(self, inputs):
            batch = super().sample_rollouts(inputs)
            tokens = self._get_completion_ids_list(batch)
            # The parent copies privileged_context immediately after this hook.
            # Only the teacher sees the execution receipt and diagnostics.
            audit['receipts'] = []
            for index, (record, ids) in enumerate(zip(inputs, tokens, strict=True)):
                completion = processor.tokenizer.decode(ids, skip_special_tokens=True)
                feedback = replay(geo, completion, record['expected'])
                receipt = 'geo-' + identity([record['task_id'], index, ids, feedback])[:12]
                audit['receipts'].append(receipt)
                record['rollout_reward'] = float(feedback['ok'])
                record['privileged_context'] = '{} {}'.format(receipt, json.dumps(feedback, ensure_ascii=False))
                emit(args.output, 'sdpo_rollout', task_id=record['task_id'], receipt=receipt, feedback=feedback)
            return batch

    class TeacherFeedbackAudit(TrainerCallback):
        def on_teacher_context_built(self, **kwargs):
            all_ids = kwargs['teacher_input_ids'].detach().cpu()
            contexts = processor.tokenizer.batch_decode(all_ids, skip_special_tokens=True)
            mask = kwargs['self_distillation_mask'].detach().cpu().reshape(-1).tolist()
            observed = [receipt for receipt, content in zip(audit['receipts'], contexts, strict=True) if receipt in content]
            active = sum(bool(value) for value in mask)
            audit['active_batches'] += int(bool(active and observed))
            emit(args.output, 'sdpo_teacher_context', step=kwargs['state'].global_step, active=active, receipts=observed)
            if not active or len(observed) != len(audit['receipts']):
                raise RuntimeError('Teacher did not receive all live tool feedback with an active distillation mask')

    def verified_reward(completions, rollout_reward, **kwargs):
        if len(completions) != len(rollout_reward):
            raise RuntimeError('Execution rewards and sampled completions are misaligned')
        return rollout_reward

    config = SDPOConfig(
        output_dir=str(args.output), max_steps=args.steps, learning_rate=5e-5,
        per_device_train_batch_size=1, gradient_accumulation_steps=2, generation_batch_size=2,
        num_generations=2, max_prompt_length=384, max_completion_length=96, max_reprompt_len=640,
        include_environment_feedback=True, use_successful_as_teacher=False, dont_reprompt_on_self_success=False,
        teacher_model_kind='live', distillation_mode='sampled_token', distillation_alpha=1.0,
        distillation_weight=1.0, use_vllm=False, bf16=True, gradient_checkpointing=True,
        gradient_checkpointing_kwargs={'use_reentrant': False}, chat_template_kwargs={'enable_thinking': False},
        remove_unused_columns=False, dataloader_pin_memory=False, report_to=[], logging_steps=1,
        save_steps=5, eval_strategy='no', seed=52,
    )
    trainer = ExecutionSDPOTrainer(student, verified_reward, args=config, train_dataset=Dataset.from_list(rows),
                                   processing_class=processor.tokenizer, callbacks=[TeacherFeedbackAudit()])
    # Some PEFT preparation paths upcast every unquantized parameter. Reapply
    # the audited checkpoint dtypes before creating the optimizer or training.
    with torch.no_grad():
        for name, parameter in trainer.model.named_parameters():
            if name in original_native_precision and parameter.dtype != original_native_precision[name]:
                parameter.data = parameter.data.to(dtype=original_native_precision[name])
    trainable_weights(trainer.model)
    emit(args.output, 'sdpo_started', precision=precision, tasks=len(rows), steps=args.steps)
    try:
        result = trainer.train(resume_from_checkpoint=str(args.resume) if args.resume else None)
    except RuntimeError as error:
        emit(args.output, 'sdpo_stopped', error=str(error), peak_mib=peak_memory())
        raise
    delta = max(float((parameter.detach().cpu() - initial_learned[name]).abs().max())
                for name, parameter in trainer.model.named_parameters() if name in initial_learned)
    if not audit['active_batches'] or not delta > 0:
        raise RuntimeError('SDPO did not produce verified feedback-conditioned weight updates')
    trainer.model.save_pretrained(args.output / 'adapter', safe_serialization=True)
    emit(args.output, 'sdpo_completed', feedback_batches=audit['active_batches'], adapter_delta=delta,
         trainer_metrics=result.metrics, peak_mib=peak_memory())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tasks', required=True, type=Path)
    parser.add_argument('--adapter', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--variant', choices=('qwen35', 'qwen3vl'), default='qwen35')
    parser.add_argument('--model-path', type=Path)
    parser.add_argument('--steps', type=int, default=4)
    parser.add_argument('--gpu-budget-mib', type=int, default=7552)
    parser.add_argument('--resume', type=Path)
    args = parser.parse_args()
    if args.steps < 1 or args.gpu_budget_mib < 1:
        parser.error('Steps and memory budget must be positive')
    run(args)


if __name__ == '__main__':
    main()
