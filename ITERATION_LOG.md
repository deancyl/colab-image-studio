# Iteration Log — Colab Image Studio

## v1.3.4 (2026-12-29)

- **内置 Google AI Studio（Gemini）多 Key 轮询网关 + 原生 `BLOCK_NONE` 协议适配 + 提示词注入工作台**：
  - **内置网关模块**（`src/core/gemini_gateway.py` [NEW]）：默认官方 `https://generativelanguage.googleapis.com` 与默认模型 `gemini-3.5-flash-lite`（零私有地址/密钥硬编码），支持自建反代地址与伪 Key 接入；多 Key 原子持久化（`data/gemini_gateway_keys.json`）+ 全量脱敏 + 按 `(key_id, model)` 分档 `429` 冷却（`limit_zero`/`daily`/`minute`）+ `503` 短退避 + 严禁静默降级模型；内置 `GeminiPromptInjector`（`data/gemini_model_prompts.json`，支持 `*` 与按模型 `prepend`/`append`/`replace` 及 `NSFW_INJECTION_TEMPLATE`）；局域网直连、外网复用 `proxy_url`。
  - **原生协议与路由**（`prompt_optimizer.py` / `main.py` / `runtime_manager.py` / `studio_router.py`）：新增 Gemini 原生 `generateContent` 适配（`x-goog-api-key`、`BLOCK_NONE` 5 类阈值、`400` 去 `responseMimeType`/`CIVIC_INTEGRITY` 重试、`thought: true` 过滤、安全拦截降级离线扩写）；修复 `/v1beta/openai` 路径拼接；`GET /v1beta/models` 零配额模型拉取；新增 `/api/gemini-gateway/*` 7 路由；`llm_source` 新增 `gemini_gateway`；`fallback_key_fn` 限制仅 Gemini 协议或 `AIza`/`pk_` 前缀生效。
  - **WebUI 与版本同步**（`index.html` / `app.js` / `README.md` / `CHANGELOG.md`）：新增内置网关控制区（上游地址/默认模型/恢复官方/多 Key 池/提示词注入规则编辑器+NSFW 模板按钮）及外部 LLM 原生 Gemini 预设与协议下拉框；`APP_VERSION = "1.3.4"` / `?v=1.3.4`。
- **验证**：`node --check src/static/app.js` PASS；`py_compile` 全绿；新增 `tests/test_gemini_ai_studio_prompt.py`（6）与 `tests/test_gemini_gateway.py`（4）全绿；全量单测 **`179/179 PASS`**（`6.588s`）。

## v1.3.3 (2026-12-27)

- **全 Phase 落地：P0 生图止血 + 协议校准 + WebUI 全量易用性优化 + Phase 3 SOTA 实测接入**：
  - **后端引擎与 Flow 修复**（`engine_sdcpp.py` / `engine_base.py` / `engine_comfy_diffusers.py` / `prompt_optimizer.py` / `openai_images_router.py`）：`Qwen-Image-2.1` `edit` 自动补齐 `图1` 锚点并做显式非负 `seed` 偏移（`+7919`）；`_probe_sdcpp_capabilities()` 安全探测透传 `--attn-type` 与 `--cache-mode taylorseer`（`steps >= 16`）；`sanitize_lora_filename()` 放行 `.gguf`；Diffusers 补齐 `scheduler="beta"`；Flow 离线编译器移除裸词 `写着` 修复招牌误判海报、新增 `_NEUTRAL_EN_TONE_MAP` 修复英文 SDXL 非人像肤质词、精简 MOSS 提示词 `-56%`；OpenAI 路由补齐 `scheduler`/`clip_skip` 透传与 `sampler=None` 默认。
  - **模型目录、LoRA 与 Bleed**（`model_catalog.py` / `image_edit_utils.py` / `studio_router.py` / `llm_sidecar_manager.py`）：校准实测显存（9.5/8.1/6.6 GiB）、MOSS `8/10/12` 步档位、消歧「不支持指令改图（支持图生图/重绘）」徽章；接入免 Key `MOSS-Image-NSFW-Uncensored-LoRA`（GGUF, Apache-2.0, 70.9 MiB）；新增 `bleed_px`/`mask_bleed_px`（默认 8px，0–32）；接入实验模型 **`FLUX.3 Image Klein (5.6B)`**（5.91 GiB, `offload_to_cpu=True`）与快启副卡 **`Huihui-Qwen3.5-9B-abliterated (Q4_K_M, 5.24 GiB)`**。
  - **WebUI 与版本同步**（`index.html` / `styles.css` / `app.js` / `main.py` / `README.md`）：Toast 右下角+首屏静默、Free/Pro 隔离文案一致、1280 顶栏单行 `42px`、`.btn` 防竖排、局部重绘 `#pretintDetails` 折叠+Bleed 控件、画廊标签保存不掉行、3 步引导、Keep Clause 胶囊、画廊「重绘」直达、副卡不可用禁用 4 下拉框、内联 SVG favicon；`APP_VERSION = "1.3.3"` / `?v=1.3.3`。
- **验证**：`node --check` & `py_compile` PASS；全量单测 **`169/169 PASS`**（新增 `test_v133_engine_and_prompt.py` / `test_v133_catalog_and_bleed.py` / `test_v133_webui_ux.py`）；`18799` 隔离 Edge E2E 双分辨率全 6 页签零报错/零 404；4 路 Free Colab T4 云端闭环盲审：`Qwen2.1 edit` 换海边日落 **`1.5 → 9.5/10`**、`Z-Image` 街拍「霓虹咖啡」 **`5.8 → 9.2/10`**、`MOSS` 10 步同 seed **`3.5 → 8.2/10`**、`FLUX.3 Image Klein` **`9.0/10`**（`5.66 GiB` / `74.21s`）；收尾运行时与 `18799` 全部归零。

## v1.3.2 (2026-12-24)

- **Flow 离线止血 + Free/Pro 分组常显修复 + 内置双卡无审查 LLM 导演（`Qwen4-35B-A3B Unbound v1.2`）**：
  - **桥接隔离与扩容**（`bridge_worker_cli.py` / `bridge_adapter.py` / `main.py`）：`adopt_runtime()` 增加 `require_session_name` / `exclude_session_names`；`is_transport_error()` 补齐 `socket is already closed` 等断线重试；`max_workers` 4→6。
  - **内置 LLM 副卡管理器**（`llm_sidecar_manager.py`）：动态复用同级 `colab-qwen4-gui` 的 `build_remote_worker_script()`（便携包优雅降级）；补齐精确 `download_patterns`（修复 `IQ2_M-Paired/` 误匹配，`47.84 → 23.77 GB`）；修复多行 `status.json` 解析静默吞错并放宽冷启通信重试；独立 `image-studio-llm` / `pending_pro_llm_sessions.json` / 忙态保护 / 主副卡账号互斥 / `shutdown()` 先于 `adapter.close()` 级联释放；关思考直连容器内 `8081` + 400 去字段重试。
  - **离线止血与三源编译器**（`prompt_optimizer.py` / `runtime_manager.py` / `studio_router.py` / `gallery_store.py`）：修复 `_STRIKE_ACTION_RE` 误伤 `抽插/抽搐/抽泣`，拦截 `_EXPLICIT_NON_COMBAT_NSFW_RE` 打架模板与站桩锁，清理 CFG 1.0 正向否定废话，替换裸 `女奥特曼` 防双头；接入 `allow_llm`/`llm_source`/`sidecar_call_fn` 与 `flow_engine` 落盘；新增 `/api/llm-sidecar/*` 4 路由及 `probe_local` 并发探测 `18795`/`11434`/`1234`/`8080` + 同号冲突检测。
  - **WebUI & 版本同步**（`index.html` / `app.js` / `styles.css` / `main.py` / `README.md`）：顶栏 `#topModeBadge` 与 `#llmSidecarPill`、账号池 Free/Pro 分组常显与独立勾选 `selected_accounts_free`/`selected_accounts_pro`、诚实 `#flowModeBadge` 与 `#btnFlowGotoLlm` / `#btnFlowLlmPreview`、默认展开 `#promptLlmDrawer`；`APP_VERSION = "1.3.2"` / `?v=1.3.2`。
- **验证**：`py_compile` & `node --check` PASS；全量单测 **`143/143 PASS`**（`6.886s`，含新增 `test_flow_offline_and_llm_sidecar.py`）；1280×800 WebUI E2E **6/6 PASS**（0 错误）；双 Free T4 真机闭环（Free 副卡账号 `Qwen4 Unbound IQ2_M` 实测 **`22.9–25.6 tok/s`**、5/5 零拒答、`13737/15360 MiB`、`2.6/12.7 GB` RAM）：`p1` **`2.0 → 2.5 → 5.0/10`**（首次画出现实炮机互动）、`p2` **`1.5 → 6.5/10`**（消除双头+真翻白眼+吐血）、`p5` 橘猫 **`8.5/10`**（零人像串染）；Pro `L4`/`A100` 当时返回 `503` 无库存（0 CCU 消耗）；收尾 `FINAL ACTIVE RUNTIMES: count: 0`。

## v1.3.1 (2026-12-23)

- **Flow 级全模型智能生图重构（对标 Google Flow / Nano Banana Pro）**：
  - **离线 Flow 编译器与防护**（`src/core/prompt_optimizer.py` / `prompt_guard.py`）：新增 `compile_flow_prompt()`、`should_auto_expand_prompt()`、`detect_prompt_intent()` 与 11 模型 `_MODEL_PROFILES`；隔离非人主体中性光影尾句；`poster` 移除正向否定词与「高端院线」改纯正面主视觉；强化怪兽非人形生物巨兽防头盔串染与女战士对称解剖；修复 `_extract_bilingual_tags` `NameError`；新增 `bare_ip_prior_risk` / `short_bare_prompt_risk`（仅 `txt2img`）。
  - **服务端接入、预设校准与双轨落盘**（`model_catalog.py` / `runtime_manager.py` / `engine_comfy_diffusers.py` / `studio_router.py` / `gallery_store.py`）：新增 `POST /api/prompt/flow-preview` 与 `flow_auto_enhance`（默认 `true`）；`/api/prompt/inspect` 与 `/api/generate` 补传 `steps=`；双轨持久化 `raw_prompt`/`prompt`/`flow_enhanced`/`flow_notes`/`scheduler`/`clip_skip`；修复 `flow_notes` 字符串逐字拆分 Bug 与 Qwen2.1 固定 8 步 `sigmas` 误报；`z-image-turbo`/`flux2-klein-photo` 补 `simple` + `flow_shift=3.0`（FLUX.2 默认 `8` 步），`cyberrealistic-xl-nsfw` 调为 `dpm++2m`/`karras`/`CFG 5.0`/`clip_skip=2`；校准全 13 场景实测冷热 `t4_eta_text`。
  - **WebUI 透明化升级与版本同步**（`index.html` / `app.js` / `styles.css` / `main.py`）：新增 Flow 开关、实时预览抽屉、锁定到输入框、11 模型灵感短句胶囊、画廊双轨徽章与原句/扩写词回填；修复关闭 Flow 时 `flowPreviewMeta` 重复拼接；`APP_VERSION = "1.3.1"` / `?v=1.3.1`。
- **验证**：`node --check src/static/app.js` EXIT=0；全量单测 **`136/136 PASS`**（含新增 `test_flow_prompt_compiler.py` / `test_v131_flow_runtime.py` / `test_flow_presets_matrix.py`）；1280×800 Chromium E2E PASS（零 JS/Console/HTTP 错误）；Free T4 两轮 blind audit：`MOSS-Image Turbo` 奥特曼 **`3.0 → 7.5 → 9.3/10`**、`Z-Image-Turbo` 霜华纪元海报 **`7.8 → 5.5 → 9.2/10`**、`Qwen-Image-2.1 Turbo` 赛博黑猫 **`8.2 → 9.1/10`**；临时节点零残留。

## v1.3.0 (2026-12-23)

- **通用意图路由 + Pre-tint v3 (`9.3/10 PASS`) + 全 13 模型闭环审计 + 全预设防出坏图加固**：
  - **引擎与 `clip_skip` 闭环**（`engine_base.py` / `engine_sdcpp.py` / `runtime_manager.py` / `studio_router.py`）：统一 4 模式至 `/sdcpp/v1/img_gen`，强制 `img2img`/`inpaint` 下 `ref_images=[]`，LoRA 优先 `/sdcpp/v1/models/refresh` 热刷新，补齐 `clip_skip` 三层兜底与 ASCII 文件名清洗，修正固定 `sigmas` 补步与 `actual_steps` 误警。
  - **模型矩阵与 Gated VAE 修复**（`model_catalog.py`）：修复 `z-image-turbo`（`z_image_turbo-Q4_K.gguf` + `ae.safetensors`）与 `flux2-klein-photo`（`flux2-vae.safetensors` + `edit=True`）；新增 `semireal-illustrious-25d`（`MommyMia 2.5D`）；退役隐藏 `moss-image-edit` / `qwen-image-edit`（历史画廊兼容）；补齐全 13 模型 `recommended_min_steps` / `recommended_max_steps`，`rouwei-08-epsilon` `CFG 5.5 → 4.5`；`CURATED_LORAS` 补 `families`。
  - **Pre-tint v3 算法升级**（`image_edit_utils.py`）：`MinFilter(5)` 腐蚀断桥 + `MaxFilter(7)` 角点屏障无界测地重建 + 暖肤色保护暗褶闭合与底边封口 + 4 边 BFS 填洞 + `<=6px` 邻接高光吸收 + 外环防晕门控 + `core_mask` 深色褶皱 `>=75%` 着色 + `burgundy` 暗部基底抬升；默认 `dilate_px=2, feather_px=2`；`moss-image-sft-turbo` 结构重绘上限收紧至 `0.55`。
  - **全预设防坏图与 UX 收口**（`prompt_guard.py` / `prompt_optimizer.py` / `canvas_mask.js` / `app.js` / `index.html` / `styles.css`）：新增 4 意图栏与 `GET /api/edit/intent-route`、椭圆/矩形/反选蒙版、LoRA 主区按家族过滤与按钮禁用态、`strengthSlider` `step=0.01`、Toast 顶右移位、抽屉 `0px` 齐平、移除 `LCM`、新增 5 条参数守卫（滑块零延迟 `renderPromptGuard()` + 一键 `恢复安全预设`）、快捷标签不兼容拦截、Pre-tint 自动设 `dilate=0/blur=2`。
  - **评测与版本**：`eval_bench.py` 新增 `--mask` 门禁并修复暗光脸部亮度误报；`APP_VERSION = "1.3.0"` / `?v=1.3.0`。
- **验证**：全量单测 **`118/118 PASS`**（`6.60s`）；Free T4 全 13 模型审计（`FLUX.2` 街拍 `9.7`、`Qwen 2.1` 花房 `9.5`、`NoctQ V4` `9.4`、`MOSS Turbo` SFW `9.3`、`MOSS SFT` `9.2`、`CyberRealistic` 人像 `9.1`、`MommyMia` 微笑 `8.5` / NSFW `i2i` `8.1`、`Z-Image` 中文海报 `8.3`）；Pre-tint v3 实测 **`4.4 → 7.8 → 8.9 → 9.3/10.0 PASS`**（`outside_mask_mad=0.0333`、窗台 `MAD=0.0031`、人脸/窗景/右墙 `MAD=0.0000`）；浏览器 E2E `5/5 PASS`（`0px` 齐平、`0` JS 报错、`39/39` HTTP 200）；`ACTIVE_FREE_RUNTIMES: {}`。

## v1.2.9 (2026-12-23)

- **剪贴板 `Ctrl+V` 贴图改图 + 真 `img2img` 解锁 + 全路径结构化 LoRA + `RouWei 0.8 Epsilon` + 12 模型全量闭环审计**：
  - `src/static/app.js` / `index.html`：新增全局 `paste` 监听（纯文本不拦截、非改图页自动切 `edit`、改图页原地载入），更新占位提示；新增 `#curatedLoraSelect` 与 `#btnAddCuratedLora` 一键填入；接入 `expand_ahegao_safe` 安全展开按钮。
  - `src/core/engine_base.py` / `engine_sdcpp.py`：新增 `sanitize_lora_filename()`；统一无 mask `img2img`（非 `qwen-image-2.1`）与带 LoRA 的 `txt2img` 走异步 `POST /sdcpp/v1/img_gen` + 嵌套 `sample_params` + 结构化 `lora`；修复 `IMAGE_GEN_RESULT:`/`remote_path`/纯字符串 `AttributeError`，对齐 `EasyCache`/`Spectrum` 正则并显式输出 `SD_SERVER_LOG_TAIL`。
  - `src/core/runtime_manager.py` / `studio_router.py`：新增 `build_lora_ensure_script(port=...)`（HF 白名单、防穿越、流式下载、`/proc` 枚举保留环境变量安全重启 `sd-server`、失败必返 `ok: false`）；暴露 `GET /api/loras/curated` 与 `bootstrap.curated_loras`。
  - `src/core/model_catalog.py` / `prompt_guard.py` / `prompt_optimizer.py`：新增 `rouwei-08-epsilon`（修复 `dpmpp2m -> dpm++2m` 静默降级、移除弃用 `lowres`）与 `CURATED_LORAS`（补正向 `uncensored` 与去码/去污染负向词）；新增 `ahegao_black_char_risk` 与 `code_rank` 排序；同步 `APP_VERSION = "1.2.9"` / `?v=1.2.9`。
  - `scripts/eval_bench.py`：新增纯 Pillow 量化评测 CLI（两两 `MAD`、锐度/下半锐度、肤色亮度偏移、裁切率与 `--assert-min-mad` 硬门禁）。
- **验证**：全量单测 **`100/100 PASS`**；`node --check` PASS；Free T4 5 项闭环探针全绿（`restarted: true`、`s=0.45/0.68/0.75 → 13/20/22` 步、`MAD(s45,s75)=29.46`、`MAD(s75,s68_lora)=17.13`）；完成全部 12 模型预设（9 个成功、2 个 Gated VAE 部署失败、1 个缺 Civitai Key 阻塞）23 张高清原图预审与量化评测。

## v1.2.6 (2026-12-22)

- **局部重绘（Inpaint）P0 + P1 全链路升级与真机闭环验收**：
  - `src/core/image_edit_utils.py`：新增 `soften_mask_image`、`prepare_inpaint_crop`、`stitch_inpaint_crop`、`align_inpaint_inputs`，补齐各模型 `recommended_inpaint_strength` 与 `inpaint_hint`。
  - `src/core/engine_base.py` / `src/routers/studio_router.py` / `src/core/runtime_manager.py`：透传 `mask_dilate_px` / `mask_blur_px` / `inpaint_only_masked` / `inpaint_padding_px`，默认走 Crop & Stitch + 羽化回贴并修正输出真实宽高。
  - `src/static/canvas_mask.js` / `index.html` / `styles.css` / `app.js`：连续笔触插值、20 步 Undo/Redo（`Ctrl+Z` / `Ctrl+Shift+Z`）、实时笔刷圆环、放大涂抹弹窗、空蒙版拦截、`inpaint` 画幅同步与 `sendImageToTab` 顺序修复、分模型推荐幅度提示条。
  - 版本同步：`APP_VERSION = "1.2.6"`、静态资源 `?v=1.2.6`。
- **验证**：全量单测 **`88/88 PASS`**；`py_compile` & `node --check` 全绿；Free T4 热机同图闭环实测 **`1.5/10 → 8.5/10`**、耗时 **`54.9s → 9.0s`**、蒙版外 **`MAD = 0.0`**。

## v1.2.5 (2026-12-21)

- **全部 11 张模型场景卡片文案与实测能力对齐**：
  - `src/core/model_catalog.py`：依据 5 轮防崩图盲测与改图闭环报告，校准全部 11 个预设的 `subtitle`、`badges`、`t4_eta_text`（补齐 `MOSS-Image Turbo` 的 `无审查 NSFW`/`10步最优`/`9.0/10`，修正 `Illustrious XL` 与 `CyberRealistic XL` 实测耗时及换色评分，标注 `MOSS-Image SFT` 的 `Spectrum加速` 与非蒸馏负向词能力，显式区分 `实测` 与 `未实测` 预计值）。
  - 版本号同步：`src/main.py` `APP_VERSION = "1.2.5"`、`src/static/index.html` `?v=1.2.5`、更新 `tests/test_image_edit_closure.py` 与 `tests/test_v124_ux_clarity.py`。
- **验证**：`py -3 -W error -m py_compile` 0 警告；`py -3 -m unittest discover -s tests` `82/82 PASS`。

## v1.2.4 (2026-12-21)

- **前端感知度与小白可用性打磨（含修复 2 个「一键换色」致命 Bug）**：
  - `src/static/canvas_mask.js`：新增 `setBaseDataUrl()`（仅刷底图不冲选区）与 `loadMaskDataUrl()`（在 `maskCanvas` 渲染选区预览）。
  - `src/static/app.js`：修复 `btnAutoPretint` 调用不存在的 `apiJson()`（→ `api()`）与 `loadBaseImage()`（→ `setBaseDataUrl()` + `loadMaskDataUrl()`）；新增 `state.origInitImageB64` / `state.origInitImageDataUrl` 原图快照、`setPretintUiState()` 与 `#btnRestoreOrigImg` 一键还原；`updateEditCompatibilityBanner()` 移除 `capabilities.edit=false` 并指路「局部重绘」一键换色；`switchTab()` 动态设置 `#dropPlaceholder` 分流文案；`updateParamSummary()` 透出 ` · 已开Spectrum提速`。
  - `src/static/index.html`：重命名「🎨 一键衣服/物品换色（自动抠图）」，新增 `#btnRestoreOrigImg` 与持久提示条 `#pretintStatusBar`，采样器/调度器补充中文效果与避坑提示，重绘幅度标注推荐 `0.45~0.55`，静态资源升至 `?v=1.2.4`；`src/main.py` `APP_VERSION = "1.2.4"`。
- **验证**：新增 `tests/test_v124_ux_clarity.py`，更新 `tests/test_image_edit_closure.py`；全量单测 **`82/82 PASS`**、`py_compile -W error` 0 警告、`node --check` PASS；浏览器真机冒烟 `http://127.0.0.1:18792` 全绿（`green → burgundy` 与切 `blue` 均返回 `200 OK` 并精确命中 `33371` 像素，一键还原正常，0 JS 报错、0 HTTP ≥400 请求）。

## v1.2.3 (2026-12-21)

- **全模型通用改图闭环（「智能色域蒙版 & 预着色」+ 5 主力模型实机验证）**：
  - 新增纯 Pillow 零依赖 `src/core/image_edit_utils.py`（`generate_color_mask_and_pretint`、`recommend_edit_settings`）与 `POST /api/edit/pretint`。
  - `src/static/index.html` & `app.js` 在 `inpaint` 页新增 `#pretintBar`（原色/目标色/区域/一键生成精确蒙版+预着色并填入推荐 `strength`），资源版本升至 `?v=1.2.3`，`APP_VERSION = "1.2.3"`。
  - `prompt_optimizer.py` 新增换背景边缘轮廓光规则；`model_catalog.py` 标注 `moss-image-edit` T4 CPU 卸载慢速警示。
  - 实机 QA：`qwen-image-21-turbo` `9.2/10`、`moss-image-sft-turbo` `9.0/10`、`cyberrealistic-xl` `9.0/10`、`illustrious-xl` `7.0/10`、`moss-image-sft (Spectrum)` `7.0/10`（全 0 Pro CCU）。
- **五大主力模型防崩图实证固化（原 `v1.2.2`）**：
  - `model_catalog.py` 更新 5 主力模型 R5 最优默认值（`moss-image-sft` 改用 `spectrum warmup=4,stop=0.9` 提速 31%–44% 零降质；`qwen-image-21-turbo` 接入 `--sigmas qwen-image-2.1-turbo`；`moss-image-sft-turbo` 升至 `10步 / sgm_uniform / fs=3.5 / 768×1280`；`illustrious-xl` 升至 `28步 / euler_a / beta / CFG 4.5 / 832×1216`；`cyberrealistic-xl` 升至 `32步 / euler_a / CFG 4.5 / 832×1216`）。
  - `engine_base.py` / `engine_sdcpp.py` / `runtime_manager.py` / `studio_router.py` 补齐 `--sigmas`、请求级 `scheduler`/`clip_skip`、`res_2s`/`dpm++2m_sde_bt` 及 `Spectrum` 日志遥测。
  - `prompt_guard.py` & `app.js` 新增 `nan_white_image_combo`、`nsfw_armor_priming`、`crossed_hands_risk`、`contradictory_thumb_anchor` 4 条规则；`prompt_optimizer.py` 落地裸肤前置与双手分离锚点。
- **验证**：`tests/test_v122_remediation.py` + `tests/test_image_edit_closure.py`；全量单测 **`78/78 PASS`**、`py_compile -W error` 0 警告、`node --check` PASS、桌面端真实浏览器 UI 烟测全绿（`build_stale: false`，0 JS 报错）。

## v1.2.1 (2026-12-21)

- **提示词输入后主动防护体系（5 层防护，零静默篡改）**：
  - 新增零外部依赖纯函数模块 `src/core/prompt_guard.py`：统一检测 `inline_negative_block` (`high`)、`negative_prompt_risk` (`high`/`warn`)、`sdxl_cjk_prompt` (`warn`)、`inline_negated_anatomy` (`warn`)、`aspect_ratio_mismatch` (`info`)、`easycache_complex_pose` (`info`)、`leading_prompt_label` (`info`)；新增 `code_rank` 细分优先级（`aspect_ratio_mismatch` 优先于 `leading_prompt_label`），零误伤边界保护 `negative space` / `negative film` / `clock showing 9:16` / `no makeup` / `sign reads: PROMPT:`。
  - `src/core/prompt_optimizer.py`：入口复用 `strip_inline_sections()` 自动剥离内联 `NEGATIVE PROMPT:` 与首行 `PROMPT:` 并写入 `warnings`/`notes`。
  - `src/routers/studio_router.py` & `src/routers/openai_images_router.py`：收口负向风险检查至 `analyze_prompt_risks()`；新增只读 `POST /api/prompt/inspect`；`/api/generate` 记 `warn` 日志并返回 `warnings[]`（不篡改入参 `prompt`）；OpenAI 兼容路由同步记录 `warn` 日志。
  - `src/static/index.html`、`styles.css`、`app.js`：新增 `#promptGuardBar`（纯 DOM 防 XSS、粘贴即时检查 + `120ms` 防抖、一键修复 + `↩ 撤销修复` + 指纹忽略）、仅拦截 `high` 级风险的 `#promptGuardModal`（默认焦点「一键修复并继续生成」）、同步 `btnUndoOptimize`/`btnFillNegPreset` 刷新，静态资源升至 `?v=1.2.1`；`src/main.py` 升至 **`1.2.1`**。
- **验证**：新增 `tests/test_v121_prompt_active_guard.py`（覆盖真实事故样本、5 组零误伤、优化器清洗、API 契约与 Node.js VM 前端测试）；全量单测 **`70/70 PASS`**、`py_compile -W error` 0 警告、`node --check` PASS。

## v1.2.0 (2026-12-20)

- **P0 能力契约单一真相源与改图全链路闭环**：
  - `model_catalog.py` 新增 `DEFAULT_SCENARIO_ID = "qwen-image-21-turbo-uncensored"` / `get_default_scenario_id()`（保持 `SCENARIO_PRESETS[0]` 为 `moss-image-sft-turbo`）。
  - 前后端（`app.js`、`studio_router.py`、`openai_images_router.py`）统一校验 `capabilities[mode]` 与 `init_image_b64`；新增 `#editCompatBanner`（随 `renderTelemetry()` 实时刷新）与一键切换 `Qwen-Image-2.1 Turbo`；底图自动对齐 `32px`。
  - `prompt_optimizer.py` 区分改图「局部微调 / 大幅动作表情重绘」，补 `english_clip` + `edit` 规则与空 prompt 校验，`User-Agent` 对齐 `APP_VERSION`。
- **MOSS 负向提示词防崩治理与同类 UX 修复**：
  - 基于 `moss-image-sft` 同参数 A/B 实证（留空干净 vs 10 词中文负向噪点崩坏），3 端统一区分 `cjk_long` / `en_long`、`runtime_manager.py` 透出 `cache_mode`；`DEFAULT_MOSS_NEG_PRESET` 精简为 `blurry, lowres, watermark, deformed`；修复 `btnUndoOptimize` 漏刷新、画廊复用跨模型元信息未同步/未知采样器清空、进入 `edit` Tab 清理残留预设负向词。
- **P1 更新横幅治理、安全修复与状态机稳固**：
  - `desktop_shell.py` 拆分 `backend_build_id` / `frontend_build_id`（相对路径哈希 + 剪枝 + 1s TTL）；纯前端更新只提示刷新不劝杀 GPU；对齐真实托盘菜单文案并修双弹 Toast 与 `finally` 竞态；`/api/system/shutdown` 支持 `release_free`。
  - 修复存储型 DOM XSS（`refreshGalleryStats()`）、`poster_overlay.js` 5 个缺失类名与对话框宽度、`parentItemId` 谱系污染、`state.lastStatus` 死代码、`already exists` 空转 20 轮、412 二次领养异常、`SessionNotFoundError` 轮询 fail-fast 与 `ReadTimeout` 盲重试。
- **P2 云端优先无审查 LLM 预设与代码卫生**：
  - `#promptLlmDrawer` 新增 **OpenRouter** / **Venice.ai** 云端预设（保留 Ollama/LM Studio/llama-server 离线回退）；补 3 个密钥清除按钮；排队间隔文案对齐 `25s`；`engine_sdcpp.py` 清零 `\|` / `\d` 转义警告与 LoRA 前置空格。
- **验证**：`node --check` + `python -W error -m py_compile` + 全量单测 **`64/64 PASS`**（新增后端行为测试 + Node.js VM 前端行为测试）。

## v1.1.9 (2026-12-20)

- **模型场景卡片精简重构（6 主力 + 5 折叠旧版兼容）**：
  - `src/core/model_catalog.py` 新增 `"tier": "primary" | "legacy"`，仅 `qwen-image-21-turbo-uncensored` 保留唯一 `recommended: True`；精简标题/副标题/标签文案；保留全部 11 个预设 ID 及 `ids[0] == "moss-image-sft-turbo"`。
  - `src/static/index.html`、`src/static/app.js`、`src/static/styles.css` 新增 `#moreScenariosDrawer` 折叠区（选中旧版自动展开）、`<optgroup>` 下拉分组、`PRIMARY_SCENARIO_ORDER` 置顶 `Qwen-Image-2.1 Turbo`、`3×2` 响应式网格，并在 `t4_eta_text` 已含实测 `GiB` 时省略重复的 `· 预计 X GiB`。
- **修复弹窗被基础 `.modal` 压扁为 420px**：
  - `src/static/styles.css` 提升 `.modal.gallery-detail-dialog`（`min(1080px, 94vw)` 左图右栏）与 `.before-after-dialog`（`min(820px, 92vw)`）优先级。
- **启动画布隐私优先**：
  - `src/static/app.js` 移除启动时自动调用 `showStageItem(state.gallery[0])`，主画布默认保持空白。
- **版本与验证**：版本升至 **`1.1.9`**；`node --check` + 全量单测 **`51/51 PASS`**。

## v1.1.8 (2026-12-20)

- **接入 `Qwen-Image-2.1` 双预设并完成真机 T4 评测（零重编兼容现有预编译 `sd-server`）**：
  - `qwen-image-21-turbo-uncensored`（`AtomicChat` Turbo DiT `AD-Q4_K` + 去拒绝 `Qwen3-VL-8B` + `mmproj` + 专用 VAE，常驻 `9.66 GiB`，冷启 `112.0s`）：`Q1` 人像 `8.5/10`、`Q2` `未来已来` 海报 `9.5/10`（`31.9s`，纠正 MOSS 错字 `未来己来`！）、`Q3` 赛博双人改图 `8.2/10`（`48.6s`，彻底消除晶格噪点）。
  - `noctq-v4-qwen-image-21`（`NoctQ_V4_int8_convrot` + `qwen3vl_8b_int8_convrot` + 专用 VAE，T4 `--offload-to-cpu`，冷启 `140.0s`）：`N1` 人像 `8.5/10`（`173.6s`）、`N2` 赛博双人改图 `8.5/10`（`184.5s`，高密度日英 UI 清晰保住）。
  - `engine_sdcpp.py` 改图 `32px` 对齐并修复 `actual_steps` 正则（严格限定 `s/it | it/s`）。
- **画廊管理全面升级**：
  - `gallery_store.py` & `studio_router.py` 新增 `favorite`/`tags`、搜索/筛选/排序、批量删除、打包 ZIP（含 `metadata.json`）、统计与孤儿文件清理；前端落地工具栏、批量操作条与 `#galleryDetailDialog`。
- **修复负向词预设跨模型误填**：
  - Turbo（`CFG 1.0`）提示忽略保持清空；中文长句模型填中文通用防崩词；仅 SDXL 填英文标签。
- **测试**：全量单测增至 **51/51 PASS**。

## v1.1.7 (2026-12-20)

- **合并发布 v1.1.6 P0/P1 性能优化与 46 图真机 T4 实测修复**：
  - 新增 `src/core/remote_drive_helper.py`（10 GiB 上限、512 MiB 配额守卫、异步后台 `drive_uploader.py`）；默认推荐免 Key `moss-image-sft-turbo`；引入 `offload_policy` (`auto`/`gpu`/`cpu_offload`)。
  - 修复 `sd-server` `<sd_cpp_extra_args>.sample_params.sample_steps` 字段名（真 8 步从 `56.0s` 降至 `21.0–23.0s`，海报 `秋日特调` 4.0→9.5）；补 `HB_WAIT` 心跳与 `actual_steps`/`easycache_skipped` 日志遥测及失配告警。
  - `engine_sdcpp.py` 公开 HF 大权重优先 `hf_transfer` 多线程并发拉取（6 资产冷启 `222–240s → 128s`），失败回退 Drive REST；`moss-image-edit` 默认关 `easycache`；`diffusers` VAE tiling 阈值下调至 `>=1024px` + `256×256` 预热。
  - `runtime_manager.py` 修复 `WinError 145`（`ignore_cleanup_errors=True`）、`SessionNotFoundError` 自动重置防假绿灯、`shutdown()` 参数兼容 + `list_runtimes()` 归零二次兜底、以及 `composite_masked_inpaint_png()` 蒙版外原图像素级无损回贴（MAD=0.00）。
  - `prompt_optimizer.py` 落地 5 条实证规则（`safety_mode`、去磨皮、防乱码/形近字预警/无字底图、精密结构与多人动态拆解、SDXL 道具加权与色彩解耦）。
  - 前端新增 `src/static/poster_overlay.js`（离线 Canvas/SVG 叠字海报）、`#beforeAfterDialog` 对比滑块、`#buildStaleBanner` 陈旧构建横幅、画廊 WebP 缩略预览 + 谱系 + `隐藏 NSFW` 开关、Turbo `lock_steps_hint` 提示、释放前 `drive_sync` 提醒。
  - **测试**：全量单测增至 **48/48 PASS**。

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
