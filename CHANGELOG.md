# 更新日志 (Changelog)

本日志采用 **「大白话说明 + 技术细节」** 双轨记录，方便普通用户快速了解体验变化，也方便开发者查阅底层实现。

---

## v1.1.0 (2026-12-18)

### 1. 新增 3 种云端环境预热方式（大白话利弊对比，按需 3 选 1）
- **大白话**：以前每次全新环境只能现场编译 C++，首次要干等 8~12 分钟。现在在「云端算力与模型」页直接提供 **3 张白话对比卡片**，一眼看懂优缺点，想快还是想省显存自由选：
  1. **⚡ 极速预编译（推荐 · 方案 1）**：先花 3 秒读你自己的 Google Drive 缓存 → 没缓存则直拉 GitHub Release 预编译包并自动验证能不能跑 → 实在没有匹配包再无缝回退源码编译。兼顾秒启与 T4 低显存。
  2. **🔧 最新源码现场编译（含 Drive 缓存）**：拉取 `stable-diffusion.cpp` 最新代码现场编译，附带「强制忽略旧缓存重编」勾选框，方便第一时间追新上游模型，编完自动存回共享网盘供下次秒启。
  3. **🚀 PyTorch Diffusers 免编译（方案 2）**：直接用 Colab 自带的 PyTorch + CUDA，20~40 秒装完轻量依赖即可开画，**0 编译等待**，特别适合二次元 SDXL（Illustrious / NoobAI / Pony）。
- **技术细节**：
  - 配置层新增 `warmup_mode`（`release_first | source_compile | diffusers_zero_build`）、`force_rebuild_engine`、`prebuilt_release_url_template`、`diffusers_port`（`8090`），前后端三态原子落盘（`src/main.py`、`src/routers/studio_router.py`、`src/core/runtime_manager.py`）。
  - `src/core/engine_sdcpp.py` 增加 `verify_sdcpp_binaries()`（执行 `sd-server --help` 10s 烟测，防止 Colab CUDA 升级导致旧缓存二进制失效）及 **本地 → Drive → GitHub Release → 源码编译** 四级回退。
  - `src/core/engine_comfy_diffusers.py` 新增 `DiffusersZeroBuildEngine`（`engine_id = "diffusers"`），在容器 `127.0.0.1:8090` 启动零隧道 FastAPI 推理服务，自动启用 `enable_vae_slicing()` 与 `enable_model_cpu_offload()` 防 T4 OOM，并统一兼容单文件 `.safetensors`（`StableDiffusionXLPipeline.from_single_file`）与 HF Repo（`AutoPipelineForText2Image`）。

### 2. 部署页面也能直接看实时日志，编译不再像“卡死”
- **大白话**：
  - 以前在「云端算力与模型」页点部署后，看不到详细日志，而且编译 CUDA 时进度条长时间停在 `18%`，看起来就像卡死了。
  - 现在切到「云端算力与模型」页时，**实时日志抽屉会自动跟到顶部硬件卡片正下方**；同时编译过程每 2 秒实时汇报当前编译百分比和正在编译的文件名（如 `[64%] mmvq.cu`），并如实标注首次编译预计耗时（约 8~12 分钟），告别盲等。
- **技术细节**：
  - `src/static/index.html` 与 `src/static/app.js` 采用单一 `#logDrawer` 跨页 DOM 动态挂载（`#createLogHost` ↔ `#computeLogHost`），零重复 ID、完整保留增量追加与防打断文本选区特性。
  - `src/core/engine_sdcpp.py` 将 `cmake --build` 从阻塞式 `run_cmd` 改为 `subprocess.Popen(..., stdout=PIPE, stderr=STDOUT)` 流式逐行解析 `\[\s*(\d{1,3})%\]\s*(.*)`，节流 2s 原子更新 `deploy_status.json`（进度平滑映射至 `19% ~ 30%`）。

### 3. 修复 Google Drive 缓存权限自检报错与令牌安全隔离
- **大白话**：修复了点击「检测状态 / 尝试自动启用」以及部署注入 Drive 缓存时提示 `'AuthManager' object has no attribute 'get_valid_access_token'` 的问题。现在共享网盘主账号可正常通过自检并注入无头缓存令牌，编好的二进制与权重可自动回传网盘供多小号秒启复用。
- **技术细节**：
  - `src/core/bridge_worker_cli.py` 改用上游真实接口 `svc.auth_manager.get_credentials(account)` 提取 `creds.token`（保留 `get_valid_access_token` 兼容回退），并在成功载荷中补齐部署器所需的 `quota_project_id` 与 `access_token`。
  - `src/routers/studio_router.py` 在 `/api/drive/status` 返回浏览器前显式 `pop("access_token", None)`，防止短期 OAuth 令牌暴露至前端。

### 4. 质量保障
- 单元测试由 30 项扩充至 **32 项全部通过**（覆盖 3 种预热模式路由、`/api/drive/status` 令牌剥离、以及 `StableDiffusionCppEngine` / `DiffusersZeroBuildEngine` 远端生成脚本的 `ast.parse` 语法校验）。

---

## v1.0.0 (2026-12-18)

### 首个正式开源版本
- **大白话**：面向 Windows 的 Google Colab AI 生图桌面端，零门槛 Stable Diffusion WebUI 风格，无黑框独立窗口 + 右下角系统托盘，支持多谷歌小号抢免费 T4 显卡、Google Drive 共享缓存和本地 OpenAI 兼容 API。
- **技术细节**：
  - 双引擎架构：`stable-diffusion.cpp`（`sd-server` 常驻 + `sd-cli` 兜底）+ `ComfyUI Headless API`（仅监听 `127.0.0.1:8188`，零公网隧道）。
  - 多账号仅抢单卡调度：顺序容灾 / 2×2 交错 `1.5s` 并发竞速（多余实例原子 `stop_runtime` 归还）、Free/Pro 严格隔离、Pro `pending` 防漏停、0-CCU 60s 抖动排队、`HTTP 412` 交互式接管、常驻 NDJSON Bridge Worker 池传输自愈、`google-colab-cli >= 0.8.1` 门禁。
  - 桌面端集成：纯 ASCII `run-gui.vbs` 脱钩启动、独立 Edge `--app` Profile、Win32 `Local\` 单实例互斥锁、`pystray` 托盘双轨退出、修复 `pythonw.exe` 无 stdio 日志崩溃与退出-重开竞态。
