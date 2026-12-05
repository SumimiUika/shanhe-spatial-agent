# 地理工具轨迹训练

训练模块默认从本地 Qwen3.5‑4B 权重按 NF4 双量化加载。视觉塔、嵌入、归一化和输出权重按原始精度加载。`qwen3vl` 对应 Qwen3‑VL‑4B 的 NF4 路径。实测 CUDA、Python 与依赖版本见 [部署指南](../../DEPLOYMENT.md#训练与留出评测)。

输入为 UTF‑8 JSONL。每行包含 `id`、`split` 和 `messages`，只监督最后一条 assistant 决策。图片可使用绝对路径或相对于 JSONL 的路径。训练和评测使用各自的 split。

```powershell
$python = '.\.venv-cuda\Scripts\python.exe'
$base = 'models-ready/training/Qwen3.5-4B'
& $python -B -m shanhe.train.train smoke --variant qwen35 --model-path $base --output shanhe/runtime/train-smoke/qwen35
& $python -B -m shanhe.train.train train --variant qwen35 --model-path $base --data shanhe/runtime/batch01/verified-frozen.jsonl --output shanhe/runtime/local-batch01
```

在相同数据与运行配置下加 `--resume` 继续训练。运行目录中的 `config.json` 包括样本文件校验值，`metrics.jsonl` 记录训练步、输入轨迹 ID、显存和耗时，`latest.json` 指向最近完整的检查点。检查点保存 LoRA 适配器、优化器状态、随机状态及数据位置。

用隔离的测试任务文件在同一个 NF4 基座上比较微调前后表现。评测执行模型给出的工具决策并重放验证，同时保存每题的输出和出处。CUDA 环境缺少 GIS 库时，用 `--replay-python` 指定已有 PyProj 和 Rasterio 的 CPU 环境。

```powershell
& $python -B -m shanhe.train.benchmark --variant qwen35 --model-path $base --tasks shanhe/runtime/batch01/tasks-test.jsonl --adapter shanhe/runtime/local-batch01/checkpoint-000015 --output shanhe/runtime/holdout --replay-python .\.venv\Scripts\python.exe
```

## 独立优化实验

`dpo` 从已验证的文本轨迹提取真实失败与修正成功的偏好对，以同一 SFT adapter 作为参考预计算概率。`sdpo` 用同一个 SFT 检查点开始在线训练，逐次执行 rollout 并将反馈注入自教师。先跑四步并核对 `sdpo_teacher_context`，再扩大训练预算。

```powershell
.\shanhe\train\Setup-Refinement.ps1
$refine = 'shanhe/runtime/refinement-venv/Scripts/python.exe'
$adapter = 'shanhe/runtime/local-batch01/checkpoint-000015'
$tasks = 'shanhe/runtime/batch01'
& $python -B -m shanhe.train.dpo --data "$tasks/verified-frozen.jsonl" --adapter $adapter --output shanhe/runtime/dpo
& $refine -B -m shanhe.train.sdpo --tasks "$tasks/tasks-train.jsonl" --adapter $adapter --output shanhe/runtime/sdpo --steps 4
```

使用 `-GepaOnly` 可以单独安装 DSPy 与 CPU 工具依赖。GEPA 调用本机 Ollama，以实际执行来评分，对文本、空间、视觉任务分别优化。下面是空间分支用法。

```powershell
& $refine -B -m shanhe.train.gepa --train "$tasks/tasks-train.jsonl" --development "$tasks/tasks-development.jsonl" --test "$tasks/tasks-test.jsonl" --family spatial --output shanhe/runtime/gepa-spatial
```
