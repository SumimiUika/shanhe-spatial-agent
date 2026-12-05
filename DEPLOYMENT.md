# 山河有迹部署与接手指南

所有命令从仓库根目录执行。应用、模型推理和训练使用独立环境，按需要安装。工作台默认监听本机的 `127.0.0.1:8765`，训练状态页使用 `8766`。下面的模型接入示例使用 Ollama 常见的默认端口 `11434`。

## 运行与核对

1. 新克隆后按 [无模型演示](README.md#无模型演示) 在自己电脑启动。浏览器访问 `/api/health` 应看到 `data: true` 和 `demo_only: true`。从「游记对读」检索「天都峰」，点原文出处并定位地图。
2. 从「实测回放」打开「黄山重游」，依次看分派、RAG、工具和核验。桂林和大理的影像和高程随仓库提供，`/api/artifacts/guilin-hillshade` 应返回影像。在大理回放中可点九种智能体，检查调用与交接的记录。
3. 启用 Ollama 后，健康接口的 `model_available` 应为 `true`。发起实测问题可使用 `python -m shanhe.live_demo --case huangshan`。工作台改过端口时，加 `--url http://127.0.0.1:8767` 并替换为实际端口。页面展示实时交接，命令打印运行 ID，访问 `/api/runs/<运行ID>/replay` 可取得可重放记录。

Windows 的应用解释器可通过 `-Python` 指定。Linux 和 macOS 用虚拟环境启动 FastAPI，必要时设置 `SHANHE_PORT`。浏览器交互和回放所需的历史资料从 `xuxiake-data/` 加载。工作台把新生成的记录、缓存、索引和影像工件写入 `shanhe/runtime/`。

## 工作流与案例

| 智能体 | 调用与产出 | 交给谁 |
| --- | --- | --- |
| 协调 `coordinate` | 从用户问题提取目标、查询词、空间范围和依赖，生成任务队列。 | 把子任务交给派发节点，派发节点按顺序激活需要的智能体。 |
| 史料 `historian` | 查 RAG，再用 `search_diary`、`lookup_passage` 和 `lookup_sentence` 确认原句、时间和今地候选。 | 原句 ID 与出处供数据、空间、制图和核验使用。 |
| 数据 `data` | 通过 `list_assets`、`asset_info` 及公开数据目录确认资产 ID、分辨率、时间和覆盖。 | 将 DEM、影像或晕渲资产交给空间、影像、代码和制图。 |
| 空间 `spatial` | 执行 `spatial_query`、缓冲、裁切与栅格统计，返回地理候选、范围和坐标口径。 | 查询点位、坐标系和统计结果交给代码、制图及核验。 |
| 影像 `vision` | 读取实际影像，按需要调用 `crop_image`，回传局部工件与观察。 | 影像资产 ID 和对应解释交给制图、综合和核验。 |
| 代码 `code` | 组织调用 `execute_geo_program`，返回可重放程序、工具回执和统计值。 | 计算依据和可复算数值交给综合、制图和核验。 |
| 制图 `cartographer` | 根据前序点位、资产和范围，用 `asset_info`、`spatial_query` 核对要展示的地图要素及出处。 | 图层组织、地图要素和出处交给综合。 |
| 综合 `synthesis` | 从共享状态选取可引用的证据，写出结论和证据 ID。 | 带引用的报告交给核验。 |
| 核验 `verifier` | 逐项检查结论能否落到原句、图像或算式，检查范围、单位和投影。 | 缺证据时把具体问题和证据 ID 退回相应智能体，复查通过后结束。 |

1. **协调与路由。** FastAPI 接收自然语言问题、可选 WGS84 范围、年份与图像。LangGraph 协调节点抽取短主题和研究目标，将子任务按依赖排入共享状态。配置了训练适配器时，4B 处理简单史料请求，框选、图像、空间计算和代码任务进入 9B。结构化输出失败时也可切到 9B，切换原因写入运行记录。
2. **史料与检索。** 史料智能体用短主题查 BM25、图谱和时空索引。配置了神经检索时可按任务加入 BGE-M3、BGE 重排及图文通道。候选段落、关联地点、图像工件和关联关系返回共享状态。史料智能体用 `lookup_passage` 或逐句工具核对上下文。每条证据用 ID 标识，后续智能体交接时引用同一 ID。
3. **数据、计算与制图。** LangGraph 按队列调用数据、空间、影像、代码与制图节点。工作流通过 MCP 发现工具，按智能体提供适用的输入结构和技能。数据智能体确认 DEM、卫星影像和范围，空间智能体检查坐标系和统计口径，影像智能体从整图进入裁片，代码智能体组织可重放的 GIS 操作。制图智能体把地点、研究区和可回查的结果放回地图。
4. **综合与核验。** 专业智能体退出后调度器继续派发，待队列清空进入带引证的报告草稿。核验智能体检查每条主张的史料、范围、单位和工具结果，把意见和缺少的证据 ID 交回责任智能体，最多两轮返工。SQLite 保存工作流检查点、执行事件和经过核验的经验。浏览器通过 SSE 接收分派、检索、工具和核验事件，回放从同一套事件中读取。

### 黄山重游

> 分别检索《游黄山日记》和《后游黄山日记》，比较徐霞客1616年与1618年的观察，按实际原句引用。

回放中协调智能体使用主题「徐霞客黄山日记」，调用的是首批 NF4 4B 检查点。史料智能体检索两篇游记和关联关系，再通过 `lookup_passage` 查 `huangshan:d-12`。报告并列两次天都峰记述，分别链接 `huangshan:s-54` 和 `huangshan-2:s-43`。核验节点检查出处、篇章和年份，退回史料智能体补齐上下文。

### 桂林岩溶

> 研究徐霞客在桂林七星岩与栖霞洞的记录。联查史料、真实 DEM 和 Sentinel-2，请用代码智能体生成并执行可重放脚本，裁剪并计算框选区坡度与有效覆盖，再观察影像和核验结论。

WGS84 边界为 `[110.19, 25.20, 110.35, 25.34]`，依次是西、南、东、北。协调智能体将现代影像和复算需求交给本地 9B，检索主题为「桂林七星岩与栖霞洞」。史料智能体从 `yuexi-1:d-31` 回查七星岩与栖霞洞原句，交接证据 ID，数据智能体通过 `asset_info` 确认 `guilin-dem` 和 `guilin-sentinel`，影像智能体打开高程晕渲和卫星图比对。

回放保留第一次无效计算草稿和核验回退。随后另一次真实工具补测用 `execute_geo_program` 执行 DEM 裁切、坡度统计与 Sentinel-2 栅格统计。坡度统计在 UTM 49N 米制投影中排除 NoData 和边缘值，得到平均 **8.4949°**、**291,628** 个有效像元。历史洞穴记载与现代框选区各有自己的数据口径。

### 大理古城东街与苍山洱海

> 大理古城东街的两条《滇游日记》候选点，如何与苍山至洱海的现代地形同图对读？

研究区为 WGS84 `[100.08, 25.65, 100.25, 25.78]`。回放记录了本地 Qwen3.5-9B 的一次完整运行。协调智能体把问题按史料、数据、空间、影像、代码和制图依次派发，后续各步读取同一个范围与前序证据。

| 智能体 | 本次实际操作 | 证据怎样往下走 |
| --- | --- | --- |
| 协调 | 将问题拆成六项并按依赖派发，保留框选边界。 | 所有专业智能体用同一个研究区。 |
| 史料 | 用 RAG 查两次东街记述，回查 `dian-9:s-193` 与 `dian-10:s-218`。 | 两条 1639 年原句各有出处，并关联同一处今地候选。 |
| 数据 | 通过 `asset_info` 核对 `dali-dem` 与 `dali-hillshade`。 | DEM 给代码智能体，晕渲给影像智能体，来源记录进入报告。 |
| 空间 | 用 `spatial_query` 过滤研究区，返回两条东街候选及空间位置。 | 证据 ID 与地理要素供制图、综合和核验复查。 |
| 影像 | 先读真实晕渲，再执行 `crop_image` 和裁片复读，描述山体、平缓地带与湖区。 | 原图与裁片都有资产 ID，可以在界面打开比对。 |
| 代码 | 编译并调用 `execute_geo_program`，记录首次工具反馈并重试。 | 保存研究范围、裁切工件、计算程序和坡度数值。 |
| 制图 | 再用 `spatial_query` 核对候选点，把史料点、研究框和晕渲组到同一视图。 | 地图要素与各条原句保持回链。 |
| 综合 | 将空间候选、坡度统计和视觉观察整理成三项带引证的结论。 | 核验可按引证回查工具和原文。 |
| 核验 | 检查两条原句、研究区、投影和单位，保存结论与证据关系。 | 回放停在核验即可复查依据。 |

框选区现代 DEM 的平均坡度为 **11.0254°**，有效像元 **291,538** 个，覆盖 **97.58%**，计算使用 EPSG:32647。可在报告中回查数值和原句，在地图上比较原始晕渲与实际裁片。[大理实测运行记录](shanhe/runtime/release/demo/dali-execution.json) · [大理实测截图](shanhe/presentation/screenshots/dali.png)

预置问题在 [live_demo.py](shanhe/live_demo.py)，三条展示轨迹在 [demo-replays.json](shanhe/web/demo-replays.json)。运行 `python -m shanhe.live_demo --case huangshan --case guilin --case dali` 可在自己的本地模型配置下重新运行。

## 本地模型与检索

### Ollama 与设备

先按 [README](README.md#无模型演示) 在自己的电脑上安装应用依赖。有 Ollama 在运行时，直接用 `ollama list` 查看已安装的模型标签。还没启动时，先打开 Ollama 桌面应用，或在终端运行 `ollama serve` 并保持运行。使用自定义端口时，在运行 `ollama list` 或 `ollama pull` 的终端设置 `OLLAMA_HOST`，并把同一个端口传给工作台。`http://127.0.0.1:11434/api/tags` 可以查看默认服务返回的模型列表。[Ollama 服务端口与平台配置](https://docs.ollama.com/faq) · [模型列表接口](https://docs.ollama.com/api/tags)

可选用自己已安装的模型。要复用项目实测的量化模型，在 Ollama 启动后执行 `ollama pull qwen3.5:9b-q4_K_M`。以下命令里的标签替换成 `ollama list` 中的准确名称。自备模型要支持 JSON Schema 结构化输出，跑图像案例还需要图像输入能力。运行速度和可用上下文取决于设备与模型。[实测模型](https://ollama.com/library/qwen3.5:9b-q4_K_M) · [结构化输出接口](https://docs.ollama.com/capabilities/structured-outputs)

**Windows** 在另一个终端从仓库根目录执行。第一条检查 Python 环境、Ollama 地址和模型标签，第二条启动工作台。

```powershell
$model = 'qwen3.5:9b-q4_K_M'
$ollama = 'http://127.0.0.1:11434'
powershell -NoProfile -ExecutionPolicy Bypass -File .\Start.ps1 -Model $model -OllamaUrl $ollama -Check
powershell -NoProfile -ExecutionPolicy Bypass -File .\Start.ps1 -Model $model -OllamaUrl $ollama
```

**macOS / Linux** 用 README 创建好的 `.venv`，从仓库根目录执行。

```bash
SHANHE_DEMO_ONLY=0 SHANHE_OLLAMA_URL=http://127.0.0.1:11434 \
  SHANHE_LARGE_MODEL=qwen3.5:9b-q4_K_M \
  ./.venv/bin/python -m shanhe.app.server
```

如果之前开着无模型演示，先停掉它，再用上面的命令启动。打开 [工作台健康接口](http://127.0.0.1:8765/api/health)，确认 `model_available: true`，回到页面发一个新的短问题检查推理。用单个 Ollama 模型就可以发起新分析，基础检索仍可用。需要轻量模型分流时，可在 Windows 加 `-SmallModel`，macOS 或 Linux 设 `SHANHE_SMALL_MODEL`，值也取自 `ollama list`。支持 CUDA 和 BF16 的设备还可接入自己训练的 4B 适配器。

### 检索与遥感数据

- 基础游记检索使用 BM25、图谱及空间和时间过滤。要加稠密检索、重排和图文检索，另建 Python 环境，安装 PyTorch、TorchVision、Transformers、Sentence Transformers 和 Pillow。用这个环境的 Python 执行 `python -m shanhe.neural_retrieval --download shanhe/runtime/retrieval-models`，取得固定版本的 BGE-M3、BGE 重排器和两种 Qwen 图文检索模型。项目实测 Sentence Transformers 5.7.0 与 Transformers 5.20.2。已有这几种模型时，可按 [代码里的目录名](shanhe/neural_retrieval.py) 放到自己的模型目录。Windows 在 Ollama 启动命令的工作台一侧加 `-RetrievalPython <环境里的 python.exe> -RetrievalModels <模型目录>`，macOS 或 Linux 在应用启动命令前设 `SHANHE_RETRIEVAL_PYTHON` 和 `SHANHE_RETRIEVAL_MODELS`。发起新问题，检查运行事件中记录的检索模式和证据。
- 案例栅格位于 `shanhe/runtime/geo`。重建候选地图用 `python -m shanhe.geo.prepare`。从公开目录重采桂林影像和桂林、大理高程用 `python -m shanhe.geo.prepare --download --training-dem`。复算优先使用仓库附带的资产，原始产品、投影、范围和参数见 [GIS 工具说明](shanhe/geo/README.md)。

## 训练与留出评测

### 环境与基座

项目用 RTX 4070 Laptop 8 GB 的 CUDA 设备完成 Qwen3.5-4B 的 NF4 微调。应用实测解释器为 Python 3.13，训练实测解释器为 Windows x64 Python 3.10。训练要求 CUDA 和 BF16，加载器会检查本机能力。Mac、无 NVIDIA 的电脑及不支持 BF16 的 CUDA 设备可以运行工作台、浏览发布的训练和评测结果，也可通过 Ollama 选择与机器匹配的推理模型。

下例是实测的训练组合。PyTorch 的 CUDA wheel 和显卡驱动要配套，其他设备按各平台适用的安装渠道选择支持的组合，再运行 smoke 检查。可用已有的同型号基座，或下载模型卡对应的完整 Transformers 权重。[Qwen3.5-4B 模型卡](https://huggingface.co/Qwen/Qwen3.5-4B)

```powershell
py -3.10 -m venv .venv-cuda
$cuda = '.\.venv-cuda\Scripts\python.exe'
& $cuda -m pip install --index-url https://download.pytorch.org/whl/cu128 'torch==2.8.0+cu128' 'torchvision==0.23.0+cu128'
& $cuda -m pip install -r shanhe/train/requirements-cuda.txt
$base = 'models-ready/training/Qwen3.5-4B'
& '.\.venv-cuda\Scripts\hf.exe' download Qwen/Qwen3.5-4B --local-dir $base
& $cuda -m shanhe.train.train smoke --variant qwen35 --model-path $base --output shanhe/runtime/local-smoke
```

`qwen35` 是本项目专项训练的主路径，用 Transformers 格式的 Qwen3.5-4B 基座，语言线性层按 NF4 双量化加载。视觉塔保持 BF16。上游各版本的模型目录和 LoRA 参数要成对使用。归档中 Qwen3-VL-4B-Instruct 的原始权重用于早期 INT8 对照，该模型的双量化 NF4 版本可用 `qwen3vl` 和对应基座目录。Ollama 的 Q4_K_M 文件用于推理。专项 LoRA 的加载从同型号的 Transformers 基座开始。

Windows 下接入已训练的 4B 路由，先按前节启动 Ollama，再将 `-Adapter` 指向自己持有的适配器目录。下面用下一节的训练产物演示。应用健康接口应显示 `adapter_ready: true`。

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\Start.ps1 -Model 'qwen3.5:9b-q4_K_M' -OllamaUrl 'http://127.0.0.1:11434' -TrainingPython .\.venv-cuda\Scripts\python.exe -Base models-ready/training/Qwen3.5-4B -Variant qwen35 -Adapter shanhe/runtime/local-batch01/checkpoint-000015
```

### 重跑与续训

源码中的 `batch01`、`batch02` 与 `batch02-raster` 包含训练、开发、留出 JSONL 和关联图像。60 条首批和 40 条续训的已验证样本在各自的 `verified-frozen.jsonl`。每条样本有输入、工具决策与证据。保持这些目录位置即可用本地基座训练。以下目录用于核对项目本地归档的实验，使用发布版可按表后的命令生成自己的检查点。

| 已完成的训练 | 本地归档路径 | 匹配基座 |
| --- | --- | --- |
| 首批 QLoRA，15 步 | `shanhe/runtime/first-qlo-ra/checkpoint-000015` | `models-ready/training/Qwen3.5-4B`，`qwen35` 加载方式 |
| 第二批 QLoRA，接续 40 条轨迹、10 步 | `shanhe/runtime/second-qlo-ra/checkpoint-000010` | 同上 |
| DPO，12 组偏好对 | `shanhe/runtime/refinement-first/dpo/checkpoint-000012` | 同上 |
| SDPO，4 步在线自蒸馏 | `shanhe/runtime/sdpo-verified/adapter` | 同上 |
| 双图 INT8 LoRA | `models-ready/training/qwen35_4b_int8-disaster-smoke-adapter` 和 `qwen4b_int8_bounded-disaster-smoke-adapter` | 分别使用 Qwen3.5-4B、Qwen3-VL-4B-Instruct，沿用归档的 INT8 试训配置 |

权重文件名为 `adapter_model.safetensors`。同目录的适配器配置给出训练模块与参数。两批 QLoRA 的检查点还保留优化器、随机数状态和数据读取位置。GEPA 保存入选提示词和工具评估记录。

从本地 Qwen3.5-4B 基座启动自己的首批训练，用仓库里的前 60 条已验证轨迹。

```powershell
& $cuda -m shanhe.train.train train --variant qwen35 --model-path $base --data shanhe/runtime/batch01/verified-frozen.jsonl --minimum-rows 60 --output shanhe/runtime/local-batch01
```

训练完成后，本地新检查点也可通过 `Start.ps1 -Adapter <检查点目录> -Base <匹配基座目录> -TrainingPython <CUDA Python>` 接入工作台。

重新评估首批适配器，执行以下命令。下例假设工作台环境在 `.venv`，使用其他应用环境时替换解释器路径。迁移到 POSIX 系统时，两个虚拟环境的解释器在各自的 `bin/python`。

```powershell
& $cuda -m shanhe.train.benchmark --variant qwen35 --model-path $base --tasks shanhe/runtime/batch01/tasks-test.jsonl --adapter shanhe/runtime/local-batch01/checkpoint-000015 --output shanhe/runtime/local-holdout --replay-python .\.venv\Scripts\python.exe
```

从自己生成的首批检查点继续训练第二批 40 条轨迹，输出到独立目录，便于比较两轮结果。

```powershell
& $cuda -m shanhe.train.train train --variant qwen35 --model-path $base --data shanhe/runtime/batch02/verified-frozen.jsonl --adapter shanhe/runtime/local-batch01/checkpoint-000015 --minimum-rows 40 --output shanhe/runtime/local-continuation
```

自行收集新轨迹时，先按地点和题型冻结数据划分，再用同一套真实工具核验参数和结果。训练输出的 `config.json` 记下输入校验值与配置，`metrics.jsonl` 保存每步记录，`latest.json` 指向最近一个完整检查点。原运行中断时，用原命令、原数据和原输出目录加 `--resume`，同时恢复训练进度和优化器。用新的数据或超参数继续训练时，以现有适配器作为 `--adapter` 的起点，输出到新目录。

发起新的 GEPA、DPO 或 SDPO 实验时，使用 [训练入口和参数](shanhe/train/README.md)。GEPA 需要本地 Ollama 与工具评估环境。DPO 输入已验证的成功/失败轨迹对。SDPO 使用独立 TRL 环境和可执行的任务反馈。发布中保留各实验的参数和原始评测记录。运行 `python -m shanhe.training_status` 可查看进度。

## 新增案例、工具或智能体

在自己的可写副本里修改。Git 用户可开一个分支，使用 ZIP 的组员直接编辑解压后的文件。先在该目录启动一次无模型演示，找到准备修改的页面或案例，再根据下面的入口改动。

| 改动 | 入口 | 验证 |
| --- | --- | --- |
| 界面、地图、播放 | `shanhe/web/index.html`、`shanhe/web/style.css`、`shanhe/web/workbench.js` | 播放总览及逐日路线，检查地点定位和窄屏布局 |
| 游记、地点与引用 | `xuxiake-data/README.md`、`xuxiake-data/` | 按数据说明更新资料，使用同一组篇章、原句和地点 ID 串起地图、查询和证据 |
| 实测案例 | `shanhe/live_demo.py`、`shanhe/build_presentation_replay.py`、`shanhe/web/demo-replays.json` | 跑一次实际任务，保留结果和运行记录，再做成可暂停的回放 |
| GIS 工具或数据 | `shanhe/geo/tools.py`、`shanhe/geo/prepare.py`、`shanhe/app/tools.py` | 检查资产 ID、来源、边界、坐标系、单位、NoData 及重复执行结果 |
| Agent 或能力路由 | `shanhe/app/flow.py`、`shanhe/skills.py`、`shanhe/skills/` | 检查输入输出、共享状态、证据交接和核验返工 |
| 检索 | `shanhe/retrieval.py`、`shanhe/neural_retrieval.py`、`shanhe/retrieval_eval.py` | 用原句与地名检验命中，检查图像返回和来源回链 |
| 训练样本和评分 | `shanhe/trajectories.py`、`shanhe/train/replay_worker.py`、`shanhe/train/benchmark.py` | 固定留出集，执行模型给出的工具决策，记录通过率、耗时和显存 |

**新增一个地方案例。** 写清研究问题，补齐篇章和原句 ID、年日、地点候选及 WGS84 范围。按资产目录登记数据、时间和来源。接入模型后，在工作台提问并保存这次运行 ID，从 `/api/runs/<运行ID>/replay` 取回完整记录。参考 `demo-replays.json` 现有案例的 `region`、`steps` 和 `report` 结构整理回放，给新案例取独立 ID，并在 `shanhe/web/index.html` 加一个 `data-replay` 取同一 ID 的按钮。重新打开无模型演示，确认按钮可以播放，结论能点回原句或影像工件。

**改完后重新启动自己改过的版本。** 停止旧服务，从修改后的仓库根目录按 [无模型演示](README.md#无模型演示) 重启，再打开终端显示的本机地址。先播全卷、查「天都峰」、打开一例回放，再操作刚改动的功能。修改了智能体、模型或神经检索时，再按[本地模型与检索](#本地模型与检索)启动，提交一个新问题，检查证据、工具和报告能否衔接。交给组员时附上改动位置、运行命令和新增资料的来源；新案例连同回放 JSON、相关图层和工件一起交接。

数据目录的 [来源与维护说明](xuxiake-data/README.md) 记录原课堂项目与外部语料出处。需要引用数据、界面或实验结果时可沿记录核对具体版本和原始来源。
