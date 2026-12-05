# 山河有迹

《山河有迹》是地理课程里的历史地理工作台。我们以《徐霞客游记》为主线，把动态行旅地图、逐句查询、历史地名和现代遥感接到同一个系统。研究者可以播放行程、查证史料，也可以提出问题，让本地视觉语言模型调度史料、GIS、影像与核验等智能体。

工作台以证据 ID 交接原句、数据资产和计算结果。黄山案例对读两次考察的文字，桂林案例从岩洞原句走到遥感与坡度计算，大理案例展示九种智能体怎样协作。界面可暂停回放，逐步查看检索、调用参数、证据交接和核验意见。

![山河有迹工作台实测截图](shanhe/presentation/screenshots/overview.png)

[演示视频](shanhe/presentation/山河有迹-动态演示.mp4) · [实测截图](shanhe/presentation/screenshots/) · [项目说明 Word](shanhe/presentation/山河有迹-项目说明与接手指南.docx) · [项目说明 PDF](shanhe/presentation/山河有迹-项目说明与接手指南.pdf)

[汇报讲稿 Word](shanhe/presentation/山河有迹-演示讲稿.docx) · [汇报讲稿 PDF](shanhe/presentation/山河有迹-演示讲稿.pdf) · [PPT 制作指南](shanhe/presentation/山河有迹-PPT制作指南.md)

## 快速启动

### 给你电脑上的 AI

把本页链接发给能操作你电脑终端的 AI，再附上一句：**请按这个仓库的 README，在我的电脑上启动无模型演示，保持服务运行，并在本机浏览器打开工作台。** AI 可以沿用你已登录且有私库权限的 GitHub 账号，也可以在你解压的[演示源码 ZIP](../../archive/refs/heads/main.zip)目录里直接运行。网页聊天 AI 若无法访问私库或操作你的终端，用下面的命令在自己电脑上启动即可。

### 无模型演示

用源码 ZIP 或 `gh repo clone SumimiUika/shanhe-spatial-agent` 获取项目，进入包含 `Start.ps1` 的目录。初次启动需要 Python 3.11 或更新版本，应用依赖由 Windows 启动器自动安装。用 **Windows** 自带的 PowerShell 执行：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\Start.ps1 -Demo
```

**macOS / Linux**

```bash
python3 -m venv .venv
./.venv/bin/python -m pip install -r shanhe/app/requirements.txt
SHANHE_DEMO_ONLY=1 ./.venv/bin/python -m shanhe.app.server
```

服务启动后，在**启动它的那台电脑**打开 [http://127.0.0.1:8765/](http://127.0.0.1:8765/)。端口占用时，Windows 可加 `-Port 8766`，macOS 或 Linux 可在启动命令前加 `SHANHE_PORT=8766`，再打开实际端口。

演示模式未接入模型，无需安装 Ollama、下载权重或使用显卡。可以播放「全卷总览」和逐日路线，搜索「天都峰」、点地名和原句，或打开黄山、桂林、大理的「实测回放」。回放使用之前实际运行保存的记录，可以暂停看分派、检索、工具调用、影像与核验结果，方便截图。对于新的问题，接入自己的模型后再启动即时分析。[模型接入方式](DEPLOYMENT.md#本地模型与检索) · [可直接下载的演示和截图](#山河有迹)

## 三个实测案例

| 案例 | 提问 | 回放里可以核对的结果 |
| --- | --- | --- |
| 黄山重游 | 分别检索《游黄山日记》和《后游黄山日记》，比较徐霞客 1616 年与 1618 年的观察，按实际原句引用。 | 两次天都峰记述分别回链到原句。可以查看史料检索、年份和篇章核对，以及退回补查上下文的记录。 |
| 桂林岩溶 | 研究徐霞客在桂林七星岩与栖霞洞的记录。联查史料、DEM 和 Sentinel-2，用代码智能体生成并执行可重放脚本，计算框选区的坡度和有效覆盖，再观察影像、核验结论。 | 原句、研究区和现代栅格各有出处。真实工具补测得到平均坡度 **8.4949°**、有效像元 **291,628**、有效覆盖 **98.22%**。 |
| 大理廊道 | 大理古城东街的两条《滇游日记》候选点，如何与苍山至洱海的现代地形同图对读？ | 可从来源原句进入空间检索，对照高程、晕渲和局部裁片，复算廊道坡度，从制图和报告回查证据。 |

进入「实测回放」选案例，暂停后按「分派」「RAG 检索」「工具执行」「核验」查看实际事件。协调智能体先拆题，专业智能体按依赖调用 MCP 工具，将原句、数据和计算结果写回共享状态。综合智能体据此起草报告，核验智能体检查出处与参数，必要时退回原智能体补查。三次实测的提问、调用参数与证据交接见 [工作流与案例](DEPLOYMENT.md#工作流与案例)。

## 数据、模型与训练材料

仓库包含课堂项目原始资料、游记原文与译文、派生 GeoJSON、播放索引和案例栅格。[徐霞客资料与来源索引](xuxiake-data/README.md)

项目内同时保留两批已验证的训练轨迹、开发和留出划分、图像素材与评测报告，可在 `shanhe/runtime/batch01/`、`batch02/`、`batch02-raster/` 和 `holdout-batch01/` 查看。

模型基座、LoRA 适配器和优化器检查点保存在项目本地。本次交付提供训练程序、样本和配置，组员可以接入自己的 Ollama 模型，或者用匹配的 Transformers 基座重新训练，再将生成的适配器接入工作台。[模型接入](DEPLOYMENT.md#本地模型与检索) · [训练与留出评测](DEPLOYMENT.md#训练与留出评测) · [发布页](../../releases)

## 根据设备选择入口

| 目标 | 需要的环境 | 入口 |
| --- | --- | --- |
| 播放、查原句、看实测协作 | 普通电脑与应用 Python | `Start.ps1 -Demo` 或 `SHANHE_DEMO_ONLY=1 python -m shanhe.app.server` |
| 发起本地模型分析 | 当前系统支持的 Ollama 与可加载的视觉模型 | [Ollama 启动、模型标签和端口](DEPLOYMENT.md#本地模型与检索) |
| 启用训练过的 4B、继续训练或跑留出评测 | 支持 BF16 的 NVIDIA CUDA 设备、匹配驱动及独立训练环境 | [CUDA 环境、基座和检查点](DEPLOYMENT.md#训练与留出评测) |

历史游记的语义召回和核验靠不同组件完成。LangGraph 编排共享状态与返工，MCP 暴露资料及地理工具，检索连接原文、时空索引、图谱和图文资产。PyProj 与 Rasterio 执行投影、裁切和统计，模型输出保留可回链的依据。

## 接手续写

- 改界面和回放，从 [shanhe/web](shanhe/web/) 进入。修改现场任务编排、模型和接口，从 [shanhe/app](shanhe/app/) 进入。
- 添加可复算的 GIS 工具，从 [shanhe/geo](shanhe/geo/) 开始，再把工具契约登记到 MCP 和对应智能体。[实现与验证步骤](DEPLOYMENT.md#新增案例工具或智能体)
- 复现训练时，用已验证轨迹、匹配基座和相同留出集比较。项目记录了两批共 100 条轨迹的 NF4 QLoRA 及 GEPA、DPO、SDPO 实验。首批适配器在 60 道留出工具题上由 32 道通过提升到 59 道。[训练与留出评测](DEPLOYMENT.md#训练与留出评测)

用自己的开发工具接手时，从本页确认运行模式，再按 [部署与接手指南](DEPLOYMENT.md) 查找对应模块、数据契约与验证方法。
