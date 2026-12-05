# 本地工作台

在工作区根目录创建 Python 3.11 或更新版本的隔离环境，安装 `shanhe/app/requirements.txt`，然后运行 `python -m shanhe.app.server`。默认地址为 [本地工作台](http://127.0.0.1:8765/)。地图、日期播放、游记对读和原文检索从本地数据加载。

工作台默认连接 `http://127.0.0.1:11435` 的 Ollama。若环境使用其他模型或端口，可设置 `SHANHE_OLLAMA_URL`、`SHANHE_LARGE_MODEL`。设置 `SHANHE_SMALL_MODEL` 可启用简单任务的 4B 路由，复杂任务由协调 Agent 升至 9B。Ollama 需要已加载界面所选模型的权重。训练占用 GPU 时仍可离线浏览。

要将实际训练的 adapter 接入 4B 路由，同时设置 `SHANHE_SMALL_PYTHON`（CUDA 训练环境的 Python）和 `SHANHE_SMALL_ADAPTER`（检查点目录），可选 `SHANHE_SMALL_VARIANT=qwen35`、`SHANHE_SMALL_BASE`。应用通过单独进程按需加载权重，切换到 9B 前释放 4B 进程。以 `SHANHE_SMALL_MODEL` 配置的 Ollama 模型优先。

配置 `SHANHE_RETRIEVAL_PYTHON` 为安装了 PyTorch、Transformers 和 Sentence Transformers 的独立 Python，Agent 会通过 CPU 子进程调用稠密与图文检索。权重默认放在 `shanhe/runtime/retrieval-models`，可用 `SHANHE_RETRIEVAL_MODELS` 覆盖。若用独立依赖目录，设 `SHANHE_RETRIEVAL_LIB`；默认寻找权重目录同层的 `retrieval-lib`。环境未配置时，响应标明正在使用的词法、图谱与时空能力。

每次分析在 `shanhe/runtime/events.sqlite` 记录角色分工、工具参数、响应、交接与验证。在协作记录面板展开查看，或访问 `/api/runs/{run_id}/replay` 导出。地图保留原始作品入口，升级版只读取原作底图和派生数据。
