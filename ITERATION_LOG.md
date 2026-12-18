# Iteration Log — Colab Image Studio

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
