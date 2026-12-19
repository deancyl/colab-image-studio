# Iteration Log — Colab Image Studio

## v1.1.5 (2026-12-20)

- **接入 8 步极速无审查中文模型 `PornMaster Moss MIX Turbo V3`**：
  - 新增 `pornmaster-moss-turbo-v3` 场景（`8 步 / CFG 1.0 / Shift 5 / euler + simple`、`768×1024`，复用 Qwen3.5-9B / FLUX.2 VAE / tokenizer.json 与 CUDA 13.0 `sd-server`），增加 Civitai API Key 前置门禁与一键引导横幅，下载端显式命名并拦截 `text/html` 登录页。
- **上线双轨无审查提示词优化器**：
  - 新增 `src/core/prompt_optimizer.py` 与 `POST /api/prompt/optimize`、`POST /api/prompt/llm-test`：轨道 A 零配置离线扩写（单幅防分镜 + 保留美少女面容 + 手脚姿势补全，支持 MOSS 中文长句与 SDXL 加权英文标签）；轨道 B 可选接入本地 Ollama / LM Studio / llama-server 或任意 OpenAI 兼容无审查 LLM，异常/拒答自动降级轨道 A，Key 脱敏存储。
- **MOSS 调优与轮询容错加固**：
  - `engine_sdcpp.py` 将弃用 `--diffusion-fa` 升级为 `--attn-type off,diffusion=flash`，补全 `--scheduler` / `--flow-shift` / `--cache-mode easycache` / `--cache-option` 透传，并将 `cli_sig` 纳入热机幂等附着；按实机日志校准 MOSS SFT 耗时预估。
  - 修复 `runtime_manager.py` 轮询阶段 `BridgeAdapterError` 命中 `except RuntimeError: raise` 导致单次 30s 内核超时误判部署失败的缺陷（改用 `_RemoteDeployFailedError`，超时放宽至 45s、最多 5 次瞬态重试）。
  - 前端切换至无负向词模型时自动清空残留 SDXL 预设负向词。
- **测试**：全量单测增至 **43/43** 通过。

## v1.1.4 (2026-12-20)

- **接入 `MOSS-Image` 双方案预设（原生中文 4K 长句 + 高自由度无审查）**：
  - 新增 `moss-image-sft`（8.24 GiB 核心四件套，`MOSS-Image-SFT-Q4_K` + `Qwen3.5-9B-IQ4_XS` + `FLUX.2 VAE` + `tokenizer.json`）与 `moss-image-edit`（9.56 GiB，含 `mmproj-BF16.gguf` 与 `armV5-moss-edit-lora.safetensors`）。
  - `engine_sdcpp.py` 补齐 `--tokenizer`、`--llm_vision`、小体积 `.json`（`min_bytes=1024`）下载校验、`loras/` 原名落盘及 `edit` 模式自动注入 Edit LoRA；热机幂等附着同步校验词表与视觉槽位。
- **Diffusers 提质提速 + 突破 77-token 截断 + 专职 NSFW 成品模型**：
  - 新增 `cyberrealistic-xl-nsfw`（`CyberRealisticXLPlay_V10.0_FP16`），升级 `illustrious-xl-uncensored` 至 `waiIllustriousSDXL_v160`。
  - `engine_comfy_diffusers.py` 补齐真实采样器切换、`clip_skip`、T4 全 GPU 常驻提速（54s -> ~23-30s），并实现纯 PyTorch 75-token 双编码器分块长提示词与 `(词:1.3)` / `[词]` 权重语法解析。
  - 前端新增动态 `#promptLangLabel` 语言能力提示、SDXL 中文误输温和预警与 GGUF 场景自动切回 `release_first`。
- **CUDA 13.0 预编译 CI + 5 项深层稳定性根因修复**：
  - GitHub Actions 升级为 `ubuntu-24.04` + `nvidia/cuda:13.0.0-devel-ubuntu24.04` 并成功发布原生 CUDA 13.0 `sd-cpp-sm75.tar.gz`。
  - `/api/runtime/status` 暴露 `server_pid` / `build_id` / `build_stale`，前端重启自动清日志重拉与版本变更自动刷新；静态资源强制 `Cache-Control: no-store`。
  - 修复 `_cuda_env()` 库路径顺序与 `Popen(env=...)` 漏传、`/api/runtime/deploy` 先校验后落盘与空串不覆写默认模板、`adopt_runtime` 原地清理僵尸本地会话、取消部署防误入排队、三引擎启动前跨引擎互斥清理进程与 `.drive_auth.json` 兜底删除。
- **测试**：全量单测增至 **40/40** 通过。

## v1.1.1 (2026-12-18)

- **全量 `/ponytail-audit` 审计修复（17 项全部闭环）**：
  - 修复画廊/托盘打开目录指向空 `data/gallery`（统一至 `data/outputs`）与托盘「仅退出本地」残留 `app.pid`/`active_port.txt`；
  - Drive 上传升级为 8 MiB `Content-Range` 分块续传防 Colab OOM；修复 `sd-cpp` 同模型热机附着读旧状态顺序；`sd-cpp` 图生图/局部重绘/改图对齐 `multipart/form-data` + `<sd_cpp_extra_args>`；
  - `DiffusersZeroBuildEngine` 前置拦截不兼容 GGUF 场景并补齐 `img2img`/`inpaint`（`from_pipe` 零拷贝复用权重）；三引擎共享 `build_common_health_probe_code()` 硬件遥测；
  - `/api/bootstrap` 与 `/api/config` 脱敏 `civitai_api_key`/`hf_token` 且空提交不覆盖旧密钥；连画改为前端逐张出图；Pro/Free 空闲释放配置双向同步；画廊删除加二次确认；前端日志限 500 条；
  - 远端 `deploy_worker.pid` 存活探测（崩溃/OOM 立刻报错）；抢卡取消即时归还刚抢到的节点；清理零调用死代码与废弃配置项。
- **测试**：全量单测增至 **36/36** 通过。

## v1.1.0 (2026-12-18)

- **3 种云端环境预热选项（大白话利弊对比）**：支持「⚡ 极速预编译（Drive → GitHub Release 烟测 → 源码编译回退）」「🔧 最新源码现场编译（含强制忽略缓存重编）」「🚀 PyTorch Diffusers 免编译（`DiffusersZeroBuildEngine`，复用 Colab PyTorch+CUDA，0 编译秒启，适合 SDXL）」。
- **流式编译进度与算力页随行日志**：`cmake --build` 改为流式逐行解析 `[xx%]` 每 2 秒更新 `deploy_status.json`；单一 `#logDrawer` 切页时自动随行挂载至「云端算力与模型」页顶部遥测卡片正下方。
- **修复 Google Drive 无头缓存自检与令牌隔离**：修正 `bridge_worker_cli.py` 调用 `svc.auth_manager.get_credentials()` 并补齐 `quota_project_id`/`access_token` 返回；`/api/drive/status` 返回浏览器前剥离 `access_token`。
- **测试**：全量单测增至 32/32 通过（含远端脚本 `ast.parse` 语法回归校验）。

## v1.0.0 (2026-12-18)

首个正式开源版本，整合 Google Colab 生态桌面工具链多项工程与 UX 最佳实践：

- **双引擎无隧道架构**：落地 `stable-diffusion.cpp`（`sd-server` 常驻 + `sd-cli` 兜底，支持按 SM 架构编译与 Google Drive 无头 REST 缓存）及 `ComfyUI Headless API`（仅监听 `127.0.0.1:8188`）。
- **多账号“仅抢单卡”调度器**：
  - 支持顺序容灾与 2×2 交错 `1.5s` 并发竞速，多余抢到的实例立即原子 `stop_runtime` 释放；
  - 严格 Free / Pro 隔离、Pro `pending` 防漏停预登记、0-CCU 60s 抖动排队自动重试与「立即重试」；
  - `HTTP 412` 交互式接管提示，拒绝盲杀已有会话；
  - 常驻 NDJSON Bridge Worker 池（`max_workers=4`）+ 传输层异常（`SSLEOFError` / `WinError 10054` / `ProxyError`）自动回收重建 + `google-colab-cli >= 0.8.1` 版本门禁。
- **无头 Google Drive 缓存与权限自检**：采用短期 OAuth Token + Drive REST API v3 + `X-Goog-User-Project`，支持共享网盘缓存主账号配置，用毕立即清理临时凭据。
- **SD WebUI 风格桌面端与系统托盘**：
  - 覆盖文生图 / 图生图 / 局部重绘 / 指令改图 / 历史画廊 / 云端算力与模型管理；
  - 纯 ASCII `run-gui.vbs` 脱钩启动、独立 Edge `--app` Profile、Win32 `Local\` 单实例互斥锁、`pystray` 托盘双轨退出（保 Free 停 Pro / 全量释放）；
  - 修复 `pythonw.exe` 无 stdio 导致的 uvicorn 日志崩溃与退出-重开竞态。
- **本地 OpenAI 兼容生图 API**：提供 `/v1/models`、`/v1/images/generations`、`/v1/images/edits`。
- **自动化测试**：30 项核心单测与跨模块回归测试全部通过。
