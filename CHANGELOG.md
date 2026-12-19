# 更新日志 (Changelog)

本日志采用 **「大白话说明 + 技术细节」** 双轨记录，方便普通用户快速了解体验变化，也方便开发者查阅底层实现。

---

## v1.1.4 (2026-12-20)

### 1. 新增原生中文 4K 长句全能模型 `MOSS-Image`（双方案免编译直跑）
- **大白话**：
  - 以前想用纯中文大白话长句子直接生图/改图，SDXL 模型完全看不懂中文；现在正式接入开源新王牌 **MOSS-Image SFT（5B DiT + Qwen3.5-9B 文本编码器，Apache 2.0，原生高自由度无审查）**，直接复用已发布好的原生 CUDA 13.0 预编译包，**0 编译 10 秒拉起引擎**，并提供 2 张独立卡片按需选：
    1. **中文长句全能 / 高自由度无审查（`moss-image-sft`，8.24 GiB）**：核心四件套（`MOSS-Image-SFT-Q4_K` + `Qwen3.5-9B-IQ4_XS` + `FLUX.2 VAE` + `tokenizer.json`），为免费 Colab T4 12.67 GiB 内存留足安全余量，中英文 4K 超长句直懂。
    2. **MOSS 全能文生图 + 中文一句话改图（`moss-image-edit`，9.56 GiB）**：额外自动挂载 Qwen3.5 视觉投影与 `MOSS-Image-Edit-HQ` LoRA，同一套模型同时搞定中文文生图和发图一句话指令改图。
- **技术细节**：
  - `src/core/engine_sdcpp.py`：`build_sdcpp_cli_args()` 与远端部署脚本新增 `--tokenizer`、`--llm_vision` 槽位；`download_asset()` 新增 `min_bytes` 与 `keep_basename` 参数以兼容小体积 `.json` 词表及 `loras/` 原名落盘；热机幂等附着检查同步校验 `(model_path, tokenizer_path, llm_vision_path, port)`；`edit` 模式自动注入 `<lora:armV5-moss-edit-lora:1.0>`。
  - `src/core/model_catalog.py`：全量场景补充 `prompt_lang`（`bilingual_llm` / `english_clip`）能力元数据。

### 2. 写实 & 二次元专职无审查 SDXL 全面升级 + Diffusers 提质提速 3 倍 + 突破 77-Token 截断
- **大白话**：
  - **换掉毛坯底模，上真成品**：新增 **「真人写实 Cosplay / 成人写真（免编译）— CyberRealistic XL Play v10.0」**；将「二次元 / 成人向自由创作」从早期粗糙基座升级为社区 T0 成品 **`WAI-NSFW-Illustrious-SDXL v16.0`**（公开免登录直拉，6.46 GiB FP16）。
  - **画质脱胎换骨 + 提速 2~3 倍**：修复了之前 Diffusers 忽略前端采样器和 `clip_skip`、且在 T4 上无谓开启 CPU 卸载导致 54 秒出图的问题，现在 T4 跑 SDXL 直接常驻显存，单张降到约 **20~30 秒**，线条、肤质和光影明显提升。
  - **彻底告别长提示词“后半截被吃掉”**：以前 SDXL 超过 77 token 的描述（例如写在末尾的宫殿背景、回眸构图、表情词）会被静默截断，现在支持任意长度长提示词和 `(关键词:1.3)` / `[降权]` 加权语法。
  - **告别误导性中文提示**：输入框标题随模型自动切换，切到纯英文 SDXL 模型时明确提示“仅识别英文 / Danbooru 标签”，误输汉字时弹出温和提醒；切到 GGUF 场景时自动从 Diffusers 切回「极速预编译」。
- **技术细节**：
  - `src/core/engine_comfy_diffusers.py`：新增 `_apply_scheduler()` 真调度器切换（`Euler a`、`DPM++ 2M Karras`、`DPM++ 2S a Karras`、`Euler`、`Heun`、`DDIM`、`LCM`）、`clip_skip` 透传、T4 显存充足时默认 `pipe.to("cuda")` + `enable_vae_slicing()` + `enable_vae_tiling()`；零新增 pip 依赖实现纯 PyTorch `_parse_prompt_weights()` 与 `_encode_sdxl_long_prompt()`（75-token 双编码器分块拼接 + 块均值归一化权重缩放，全覆盖 `txt2img` / `img2img` / `inpaint`）。
  - `src/static/index.html` & `src/static/app.js`：动态 `#promptLangLabel`、占位符切换、汉字检测 Toast 预警与 GGUF 场景自动对齐 `release_first`。

### 3. 彻底打通 Colab CUDA 13.0 预编译秒启 + 根治“重启后假装还在编译”等 5 项深层缺陷
- **大白话**：
  - **为什么之前预编译包老是回退编译**：Colab T4 容器已升级到 **Ubuntu 24.04 + CUDA 13.0**，而最初的预编译包是 CUDA 12.2 编的。现已将 GitHub Actions 升级为原生 **Ubuntu 24.04 + CUDA 13.0** 并重新发布 `sd-cpp-sm75.tar.gz`，以后「方案 1 极速预编译」真正 10 秒直拉免编译。
  - **为什么重启后界面日志还冻死在旧编译画面**：重启桌面端时会置顶旧 Edge 窗口，旧页面记着上一任后台的大日志编号，新后台重启归零后前端一直拉不到新日志。现在前后端自动核对进程 PID 和版本号，重启后**自动清空旧日志重拉、代码更新自动刷新页面**。
  - **账号池与多引擎稳定性加固**：自动清理远端已失效的本地僵尸会话（不再反复报 `Session already exists`）；跨引擎切换时自动清理另外两套推理进程防爆显存；首次编译（若手动选源码编译）精简无关量化模板与 `sd-cli`、超时上限放宽至 45 分钟并支持增量续编。
- **技术细节**：
  - `.github/workflows/build-prebuilt-sdcpp.yml`：升级至 `ubuntu-24.04` + `nvidia/cuda:13.0.0-devel-ubuntu24.04`，裁剪 `-DGGML_CUDA_FA_ALL_QUANTS=OFF`、`-DGGML_BUILD_TESTS=OFF`、`-DGGML_BUILD_EXAMPLES=OFF`，仅构建 `sd-server` 并发布至 `prebuilt-sdcpp` Release。
  - `src/core/engine_sdcpp.py`：`_cuda_env()` 按系统 CUDA 路径优先 + Python `nvidia/*/lib` 兜底构造 `LD_LIBRARY_PATH`，并在正式 `subprocess.Popen(..., env=_cuda_env())` 补传环境变量；预编译烟测失败明文输出原因不再吞错；三大引擎启动前统一 `pkill` 互斥清理并在 `finally` 删除 `.drive_auth.json`。
  - `src/routers/studio_router.py` & `src/core/runtime_manager.py` & `src/main.py`：`/api/runtime/status` 返回 `server_pid` / `build_id` / `build_stale`；`/api/runtime/deploy` 先校验后落盘，空串不覆写 `prebuilt_release_url_template`；本地静态资源响应强制 `Cache-Control: no-store, must-revalidate`；取消部署不再误入 `queued` 态；`sd-cpp` 默认等待上限 45 分钟。
  - `src/core/bridge_worker_cli.py`：`adopt_runtime` 新增 `_prune_stale_local_sessions()` 原地清理僵尸会话。
  - **验证**：新增 4 组专项回归测试，全量 **40/40** 单元测试通过（`1.16s`）。

---

## v1.1.1 (2026-12-18)

### 1. 修复 9 项核心体验断点与安全隐患（全量 `/ponytail-audit` 审计收口）
- **画廊目录直达原图**：修复画廊页「📂 打开本地文件夹」与托盘「打开画廊输出目录」误指空目录 `data/gallery/` 的问题，统一指向真实落盘目录 `data/outputs/`。
- **Google Drive 大权重上传彻底防 OOM**：`DriveRestClient.upload_file` 由整文件 `fh.read()` 改为 **8 MiB 分块断点续传 PUT**（标准 `Content-Range` + `HTTP 308` 处理），Colab Free 12.7 GiB 内存下上传 3~4 GB 模型权重不再爆内存。
- **`sd-cpp` 图生图 / 局部重绘 / 指令改图协议对齐**：按 `leejet/stable-diffusion.cpp` 实证规范，`img2img` / `inpaint` / `edit` 统一以纯标准库 `multipart/form-data` 提交至 `POST /v1/images/edits`（携带 `image[]`、`mask` 与 `<sd_cpp_extra_args>` 扩展参数），`txt2img` 继续走 `/v1/images/generations`。
- **PyTorch Diffusers 免编译防呆与图生图/重绘补全**：`build_deploy_plan` 前置拦截不兼容的 GGUF 场景（前端同步弹出温和提示），避免白白抢卡后报错；同时远端 Diffusers 服务补齐 `AutoPipelineForImage2Image` 与 `AutoPipelineForInpainting`（`from_pipe` 零显存拷贝复用权重）。
- **API 密钥脱敏与防误清空**：`/api/bootstrap` 与 `/api/config` 返回脱敏后的 `has_civitai_api_key` / `has_hf_token` 标志，不再向浏览器暴露明文密钥；空输入框保存时保留已存密钥不再覆盖清空。
- **同模型热机幂等附着修复**：修正 `engine_sdcpp.py` 在首次 `write_status()` 前先读取旧 `deploy_status.json`，恢复同模型免杀进程防 OOM 附着。
- **连画逐张实时上屏**：多张连画（`batch > 1`）在前端按张顺序请求，画完第 1 张立刻展示并入库，中途偶发失败不再丢失前序已画图片。
- **托盘退场清理与自定义权重对齐**：修复托盘「仅退出本地（保留 Free）」残留 `app.pid`/`active_port.txt` 的问题；移除无头 REST 模式下无效的 `/content/drive/...` 权重源校验。

### 2. 健壮性加固、三引擎统一遥测与代码精简
- **远端崩溃/OOM 即刻感知**：远端部署器记录 `deploy_worker.pid`，轮询同步校验 `/proc/{pid}` 存活，进程异常退出时立即返回 `deploy_worker.log` 尾部报错，告别 20 分钟盲等。
- **抢卡取消防孤儿节点**：部署在拿到 GPU 瞬间被用户取消时，立即原子 `stop_runtime` 归还刚抢到的节点。
- **三引擎统一硬件遥测**：在 `src/core/engine_base.py` 抽取 `build_common_health_probe_code()`，`sd-cpp`、`ComfyUI`、`Diffusers` 三引擎共享 GPU 利用率/显存/内存/磁盘遥测。
- **细节体验与精简**：Pro / Free 空闲自动释放时间双向同步保存；画廊删除按钮增加二次确认弹窗；前端日志限制最近 500 条防长时间挂机内存膨胀；清理 `probe_account_eligibility`、`exec_file`、`drive_cache_dir`、`waifu2x_available` 等死代码，并让 `build_deploy_script` 真实复用 `build_sdcpp_cli_args()`。
- **验证**：新增 4 组专项回归测试，全量 **36/36** 单元测试通过（`1.66s`）。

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
