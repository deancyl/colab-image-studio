# Iteration Log — Colab Image Studio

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
