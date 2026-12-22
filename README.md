# Colab Image Studio

[![Version](https://img.shields.io/badge/version-v1.2.9-blue.svg)](https://github.com/deancyl/colab-image-studio/releases)
[![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB.svg)](https://www.python.org/)
[![Platform](https://img.shields.io/badge/Platform-Windows%2010%2F11-0078D6.svg)](#快速开始)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](./LICENSE)

**Colab Image Studio** 是一款基于 Google Colab 云端 GPU 的**双引擎 AI 生图桌面工作台**。它面向 Windows 本地桌面体验设计，提供类似 Stable Diffusion WebUI / Forge 的零门槛交互界面、无黑框独立窗口与系统托盘常驻、多 Google 账号“仅抢单卡”算力调度、Google Drive 无头缓存加速，以及本地 OpenAI 兼容生图 API。

---

## 核心特性

### 1. 三引擎与 3 种云端环境预热方式（零公网隧道风控）
在「云端算力与模型」页内置 3 套带大白话利弊说明的预热选项，按需一键切换：
- **⚡ 极速预编译（推荐 · 方案 1）**：优先 3 秒读 Google Drive 缓存 → 没缓存则直拉 GitHub Release（`prebuilt-sdcpp` 原生 **Ubuntu 24.04 + CUDA 13.0**）预编译包并自动 `--help` 烟测 → 仍无匹配时无缝回退源码编译并回传 Drive 缓存。保留 GGUF 低显存优势且真正 0 编译秒启。
- **🔧 最新源码现场编译（含 Drive 缓存）**：拉取 `stable-diffusion.cpp` 最新 `master` 按显卡架构（T4 `sm_75` / L4 `sm_89` / A100 `sm_80`）流式编译（已裁剪无关量化模板与测试，每 2 秒实时汇报进度，支持增量续编），编完自动回传 Drive 供下次 3~5 秒秒启。
- **🚀 PyTorch Diffusers 免编译（方案 2）**：直接复用 Colab 自带 PyTorch + CUDA，20~40 秒装完轻量依赖即在容器 `127.0.0.1:8090` 启动零隧道推理服务；T4 显存充足时默认全 GPU 常驻提速 2~3 倍，内置真实采样器切换（`Euler a` / `DPM++ 2M Karras` 等）、`clip_skip` 以及**突破 77-token 截断的分块长提示词与 `(词:1.3)` 加权解析**。
- **进阶引擎 `ComfyUI Headless API`**：仅监听 Colab 容器内部 `127.0.0.1:8188`，零公网隧道风控，支持导入标准 `workflow_api.json` 执行复杂工作流。

### 2. 全场景模型生态（7 主力推荐 + 5 折叠旧版兼容 · Free T4 精确核算）
严格采用二进制显存换算（`15360 MiB = 15.00 GiB`，扣除 `0.75 GiB` CUDA/驱动隐形占用后净预算 `14.25 GiB`）。界面默认展示 **7 张主力推荐卡片**，并将 5 套旧版/重叠预设收进可折叠的 **「更多 / 旧版兼容模型」** 抽屉，同时支持自由自定义权重源（HuggingFace / Civitai）及精选免 Key LoRA 一键挂载：

| 分组 | 预设场景 | 推荐模型 | 实测 / 预计性能 | 推荐步数 |
| :--- | :--- | :--- | :--- | :--- |
| **主力** | **Qwen-Image-2.1 Turbo ★** | `Qwen-Image-2.1-Turbo (AD-Q4_K)` + 无审查 `Qwen3-VL-8B` + `mmproj`（免 Key） | **实测 8.50/10（文生图）· 9.2/10（改图 ~59–71s）· 局部改表情最无痕（`~56s`）** | 8 步 |
| **主力** | **RouWei 0.8 Epsilon** | `Minthy/RouWei-0.8`（`rouwei_080_epsilon_fp16.safetensors`，免 Key） | **实测锐度第一（`50.75`）· `~63s`（`i2i s=0.80`）/ `~96s`（`t2i`）**；`dpm++2m + karras / CFG 5.5` | 32 步 |
| **主力** | **MOSS-Image Turbo** | `moss_image_sft_turbo-Q4_K_M` + `Qwen3.5-9B`（免 Key 直连） | **实测 9.00/10（~40–69s）· 9.0/10（HSV 预着色重绘）**；`sgm_uniform / fs=3.5` | 10 步 |
| **主力** | **NoctQ V4 (Qwen 2.1)** | `NoctQ_V4_int8_convrot` + `qwen3vl_8b_int8_convrot`（仅非商用） | **实测 2.5D 质感巅峰（~180s 文生图/改图，需 CPU 卸载）**；高保真写实成人与日英 UI 改图 | 25 步 |
| **主力** | **PornMaster Moss V3** | `PornMaster_Moss_MIX_Turbo_V3_int8_convrot` + `Qwen3.5-9B`（需免费 Civitai Key） | 预计 ~25–35s/张（768×1024 · 8 步 CFG 1.0）；专修 NSFW 解剖（缺 Key 暂未实测） | 8 步 |
| **主力** | **CyberRealistic XL** | `CyberRealistic XL Play v10.0 (FP16)`（免编译） | **实测 8.67/10（~33s）· 9.0/10（HSV 预着色重绘 ~19.7s）**；偏欧美真人摄影风格 | 32 步 |
| **主力** | **Illustrious XL v16** | `WAI-NSFW-Illustrious-SDXL v16.0 (FP16)`（免编译） | **实测 8.67/10（~45–71s）· 纯 2D 显式动作首选（`s=0.80 dpm++2m/karras`）** | 28 步 |
| 折叠兼容 | **MOSS-Image SFT (慢档)** | `MOSS-Image SFT 5B` + `Qwen3.5-9B (IQ4_XS)`（免 Key） | **实测 `t2i` 细腻但慢（`~167s`）· Spectrum 加速 `~83s`** | 20 步 |
| 折叠兼容 | **MOSS-Image Edit (旧版改图)** | `MOSS-Image SFT` + `Qwen3.5 视觉投影`（已默认关 EasyCache） | 实测 `282s` 且易退化为噪点素描；改图请改用 `Qwen-Image-2.1 Turbo` | 20 步 |
| 折叠兼容 | **Z-Image-Turbo 6B** | `Z-Image-Turbo 6B (GGUF Q4_K_M)` | ⚠️ 依赖 HF Gated `FLUX.1-schnell/ae.safetensors`（无 `HF_TOKEN` 部署失败） | 8 步 |
| 折叠兼容 | **FLUX.2 Klein 4B** | `FLUX.2 Klein 4B (GGUF Q4_K_M)` | ⚠️ 依赖 HF Gated `FLUX.1-schnell/ae.safetensors`（无 `HF_TOKEN` 部署失败） | 12 步 |
| 折叠兼容 | **Qwen-Image-Edit (旧版)** | `Qwen-Image-Edit (GGUF Q4_K_M)` | 预计 ~25–45s/张（1024² · 需 CPU 卸载） | 16 步 |

### 3. 多账号“仅抢单卡”算力调度与 `gpudock` 风格管家
- **严格单活跃 GPU 节点**：多账号池仅用于抢占 **1 张**在线 GPU 卡——支持顺序容灾或 2×2 交错 `1.5s` 并发竞速；一旦抢到首张卡立即唤醒释放信号，对冗余抢到的实例原子调用 `stop_runtime` 归还额度。
- **Free / Pro 严格物理隔离**：Free 池绝不越权消耗 Pro 账号额度，Pro 会话内置 `pending` 防漏停预登记机制，避免误烧 CCU。
- **零摩擦防风控与断点自愈**：
  - 优先领养复用已有在线会话，遇 `HTTP 412` 时在前端显性弹窗引导用户选择“接管/释放”，绝不盲杀他人任务；
  - 0-CCU / 无卡时支持 60s 抖动自动排队重试，并提供「立即重试」按钮；
  - 常驻 NDJSON Bridge Worker 池（`max_workers=4`）遇到 `SSLEOFError` / `WinError 10054` / `ProxyError` 自动回收重建连接；
  - `google-colab-cli >= 0.8.1` 版本门禁自动检测；
  - 后台异步部署状态（`deploy_status.json`）4 秒级实时进度条反馈，配合空闲超时自动释放与显存/内存/磁盘遥测面板。

### 4. Google Drive 无头缓存与权限自检
- 摒弃在无头 Colab 内核中极易卡死的 `google.colab.drive.mount`，改用 **Drive REST API v3 + 短期 OAuth Token + `X-Goog-User-Project`** 方案；短期凭据用毕在 `finally` 中立即销毁。
- 支持配置**共享网盘主账号**：多小号轮流抢卡时统一读写同一 Google Drive 缓存目录，避免重复下载 10GB 级模型权重与重编二进制。
- 内置一键「检测状态 / 尝试自动启用」权限自检卡片，前置引导缺失的 GCP/Drive API 授权。

### 5. 零门槛 WebUI + 双轨无审查提示词优化器 + Windows 桌面原生体验
- **Stable Diffusion WebUI 风格界面**：顶部标签页涵盖「文生图 / 图生图 / 局部重绘 / 指令改图 / 历史画廊 / 云端算力与模型」；内置改图能力硬门禁（`#editCompatBanner` + 一键切换 `Qwen-Image-2.1 Turbo`）、**提示词输入后主动防护条（`#promptGuardBar`）与高危拦截弹窗（`#promptGuardModal`）**（自动识别正向框内联 `NEGATIVE PROMPT:`、画幅不符、否定式畸变散词、SDXL 中文、`EasyCache` 高遮挡姿势与首行 `PROMPT:` 前缀，支持一键修复与撤销）、MOSS 负向词防崩保护，以及 **「🪄 一键优化提示词 / ↩ 还原原句」**（默认零配置离线结构化扩写，并内置 **OpenRouter / Venice.ai** 云端优先无审查 LLM 预设与 **Ollama / LM Studio / llama-server** 本地离线回退）、纯前端更新免关 GPU 提示、画质档位预设、实时出图预览与灯箱大图、不打断文本选区的增量日志流。
- **无黑框独立窗口与系统托盘**：通过纯 ASCII `run-gui.vbs` 脱钩拉起，独立 Edge `--app` 窗口配专属 `--user-data-dir` 防止与主浏览器冲突；内置 Win32 `Local\` 单实例互斥锁与右下角 `pystray` 托盘，支持**双轨退出模式**（“仅退出本地保留 Free / 强停 Pro” 或 “彻底退出并释放全部云端 GPU”）。

### 6. 本地 OpenAI 兼容生图 API
本地服务默认监听 `http://127.0.0.1:18792`（端口冲突自动递增），可直接接入各类支持 OpenAI Images 协议的客户端与 Agent：
- `GET  /v1/models`
- `POST /v1/images/generations`
- `POST /v1/images/edits`

---

## 环境要求

- **操作系统**：Windows 10 / 11（64 位）
- **Python**：3.10 及以上（`run.ps1` 会自动在项目目录创建独立 `.venv`）
- **浏览器**：Microsoft Edge（系统自带）或 Google Chrome（用于 `--app` 独立桌面窗口；不可用时自动回退默认浏览器）
- **Colab Bridge 后端**：需本机已配置 [`colab-bridge`](https://github.com/deancyl/antigravity-colab-bridge) 或通过应用内「云端算力与模型 → 新增账号」完成 Google OAuth 登录（需 `google-colab-cli >= 0.8.1`）

---

## 快速开始

### 方式一：下载 Release 便携包（推荐）
1. 前往 [Releases](https://github.com/deancyl/colab-image-studio/releases) 下载最新 `colab-image-studio-win-v1.1.5.zip` 并解压到任意目录。
2. 首次运行右键「使用 PowerShell 运行」`run.ps1`（或在终端执行 `.\run.ps1`），脚本会自动创建独立 `.venv` 并安装依赖。
3. 可选执行 `.\create-shortcut.ps1` 在桌面生成 **Colab Image Studio** 快捷方式（自动带应用图标）。
4. 日常使用直接双击桌面快捷方式或 `run-gui.vbs` 即可无黑框启动。

### 方式二：源码克隆运行
```powershell
git clone https://github.com/deancyl/colab-image-studio.git
cd colab-image-studio

# 1. 首次初始化虚拟环境并启动
.\run.ps1

# 2. 创建桌面快捷方式（可选）
.\create-shortcut.ps1

# 3. 日常无黑框独立窗口启动
wscript.exe .\run-gui.vbs

# 4. 优雅停止本地服务并释放云端算力
.\stop.ps1
```

---

## 目录结构

```text
colab-image-studio/
├── assets/                     # 应用图标 (colab-image-studio.ico)
├── config/
│   └── config.example.json     # 配置模板（运行后自动生成本地 config/config.json）
├── scripts/
│   └── make_icon.py            # 图标生成脚本
├── src/
│   ├── main.py                 # FastAPI 主入口与桌面壳编排
│   ├── core/
│   │   ├── bridge_adapter.py   # 常驻 NDJSON Worker 池与传输层自愈
│   │   ├── bridge_worker_cli.py# Colab Bridge RPC 进程工作器
│   │   ├── desktop_shell.py    # Win32 单实例互斥、Edge --app、pystray 托盘
│   │   ├── engine_base.py      # 引擎统一抽象基类
│   │   ├── engine_sdcpp.py     # stable-diffusion.cpp + 无头 Drive REST 缓存
│   │   ├── engine_comfy_diffusers.py # ComfyUI Headless API 适配器
│   │   ├── gallery_store.py    # 原子 PNG + tEXt 元数据画廊存储
│   │   ├── model_catalog.py    # 显存二进制核算与模型预设目录
│   │   ├── runtime_manager.py  # 多账号仅抢单卡调度、竞速与异步部署
│   │   └── storage_utils.py    # 原子落盘、.corrupted 备份、Windows 路径守卫
│   ├── routers/
│   │   ├── studio_router.py    # 工作台核心 REST API
│   │   └── openai_images_router.py # OpenAI 兼容 /v1/images/* API
│   └── static/                 # 前端页面 (index.html / styles.css / app.js / canvas_mask.js)
├── tests/                      # 32 项单元与集成回归测试
├── CHANGELOG.md                # 完整更新日志（大白话 + 技术细节）
├── create-shortcut.ps1         # 一键创建桌面快捷方式
├── requirements.txt            # Python 依赖清单
├── run-gui.vbs                 # 纯 ASCII 无黑框脱钩启动器
├── run.ps1                     # 环境自检、初始化与启动脚本
├── stop.ps1                    # 优雅停止脚本
├── ITERATION_LOG.md            # 版本迭代记录
└── LICENSE                     # MIT License
```

---

## 运行测试

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

---

## 许可协议

本项目采用 [MIT License](./LICENSE) 开源。
