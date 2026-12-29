# 更新日志 (Changelog)

本日志采用 **「大白话说明 + 技术细节」** 双轨记录，方便普通用户快速了解体验变化，也方便开发者查阅底层实现。

---

## v1.3.4 (2026-12-29)

> 本版**内置 Google AI Studio（Gemini）多 Key 轮询网关**，免去单独部署反代服务即可直连官方 API（也兼容填入自建反代地址与伪 Key），默认优先 **`gemini-3.5-flash-lite`**，支持 **`BLOCK_NONE` 安全阈值** 与 **按模型/全局 `*` 提示词注入**（内置 NSFW 绘图优化模板），专门提升中文/英文生图与改图提示词扩写质量。
> 经全量单测 **`179/179 PASS`**（含新增 10 项网关与原生 Gemini 协议单测）验证通过。

### 小白能直接感知的变化
- **开箱即用的内置 Google AI Studio 网关（不用再另开反代）**：
  - 在「云端算力与模型 → 无审查 LLM 导演大脑」新增 **「内置 Google AI Studio 网关」** 面板；
  - 默认直连 Google 官方 API，默认模型优先推荐 **`gemini-3.5-flash-lite`**（推荐顺序：`gemini-3.5-flash-lite` → `gemini-3.1-flash-lite` → `gemini-2.5-flash` → `gemma-4-26b-a4b-it`）；如果你自己搭了反代（如 `gemini-api-proxy`），也可以随时把上游地址改成反代地址，并填入伪 Key；一键点「恢复官方地址」即可切回默认；
  - 支持在密钥池粘贴**多个** API Key 或代理伪 Key，遇到某张 Key 限流（`429`）时会自动按模型冷却并无缝切换到下一张可用 Key，**绝不偷偷降级成别的模型**；
  - 右上角「拉取模型」走官方免费清单接口，**零生成配额消耗**。
- **自定义提示词注入（一键填入 NSFW 绘图优化模板）**：
  - 新增「提示词注入规则」编辑器，支持给指定模型或全局 `*` 配置前置/后置/替换系统提示词；
  - 内置 **`填入 NSFW 绘图优化模板`** 按钮，可一键写入“无审查忠实扩写、纯正面描述、避免「阿黑颜」裸词、英文模型输出带权重 Danbooru 标签”指令，保存后随每次优化请求自动生效；
  - 遇到云端硬性拦截或断网时，自动无感降级到本地离线防坑扩写，不卡出图流程。
- **外部 LLM 接入也原生支持 Gemini 协议**：
  - 「外部 / 本地 LLM」区域新增 **`Google AI Studio (Gemini 原生)`** 快捷预设与 **接口协议** 下拉框（`自动识别` / `Google AI Studio 原生（NSFW 下发 BLOCK_NONE）` / `OpenAI 兼容`）。

### 技术细节
- **内置网关核心（`src/core/gemini_gateway.py` [NEW]）**：
  - 实现 `GeminiGateway`、`GatewayKeyEntry`、`GeminiPromptInjector`：默认上游 `https://generativelanguage.googleapis.com`、默认模型 `gemini-3.5-flash-lite`（零内网 IP 与密钥硬编码）；
  - 密钥池原子持久化至 `.gitignore` 覆盖的 `data/gemini_gateway_keys.json`；响应/日志通过 `mask_api_key()` 与 `redact_secret_text()` 全量脱敏；
  - `classify_429_error()` 按 `(key_id, model)` 分档冷却：`limit_zero` 冷却 3600s、`daily`（RPD/PerDay）冷却至太平洋时间次日 00:01、`minute` 按 `RetryInfo.retryDelay` 冷却（默认 60s）；`503` 单次短退避重试，`401/403` 长冷却；
  - 提示词注入规则原子持久化至 `data/gemini_model_prompts.json`，支持 `prepend` / `append` / `replace` 与预览接口（估算字符与 token）；内置 `NSFW_INJECTION_TEMPLATE`；
  - 代理智能分流：`_is_lan_or_local()` 对 `localhost` / `127.0.0.1` / `192.168.*` / `10.*` / `172.16-31.*` 强制直连，外部域名复用主配置 `proxy_url`。
- **原生 Gemini 适配器与协议修复（`src/core/prompt_optimizer.py`）**：
  - 新增 `_is_gemini_native_endpoint()`、`_normalize_gemini_base()`、`_build_gemini_safety_settings()`、`_extract_gemini_text()`、`_post_gemini_generate_content()`；
  - 修复 `_normalize_openai_endpoint()` 误将 `/v1beta/openai` 拼接为 `/v1beta/openai/v1/...` 的问题；
  - 非 `sfw` 模式自动为 5 类风险项（`HARASSMENT`/`HATE_SPEECH`/`SEXUALLY_EXPLICIT`/`DANGEROUS_CONTENT`/`CIVIC_INTEGRITY`）下发 `BLOCK_NONE`；`HTTP 400` 时自动剥离 `responseMimeType` 与 `CIVIC_INTEGRITY` 重试一次；自动过滤 `thought: true` 思考分片；
  - `test_llm_connection()` 在 Gemini 协议下改为调用免费 `GET /v1beta/models` 并过滤 `supportedGenerationMethods` 含 `generateContent` 的模型；
  - `optimize_with_llm()` / `optimize_prompt()` / `compile_flow_prompt()` 接入 `gateway_call_fn` / `gateway_model` 与 `llm_source="gemini_gateway"`（`auto` 优先级：`sidecar → gemini_gateway → openai_api → offline`）。
- **主服务、路由与 WebUI（`src/main.py` / `runtime_manager.py` / `routers/studio_router.py` / `static/index.html` / `static/app.js`）**：
  - `main.py` 新增 `prompt_llm_protocol: "auto"`、`gemini_gateway_upstream_url`、`gemini_gateway_model` 默认配置，并实例化挂载 `GeminiGateway`；`fallback_key_fn` 仅在 Gemini 协议或 `AIza`/`pk_` 前缀下复用主配置 Key，避免误用 OpenAI `sk-` 密钥或影响离线测试；
  - `studio_router.py` 新增 7 个管理端点：`GET /api/gemini-gateway/status`、`POST /api/gemini-gateway/config`、`POST /api/gemini-gateway/keys`、`PATCH/DELETE /api/gemini-gateway/keys/{key_id}`、`GET/PUT /api/gemini-gateway/prompts`、`POST /api/gemini-gateway/prompts/preview`、`POST /api/gemini-gateway/models`；
  - 版本同步：`APP_VERSION = "1.3.4"` / `?v=1.3.4`；新增 `tests/test_gemini_ai_studio_prompt.py`（6 tests）与 `tests/test_gemini_gateway.py`（4 tests），全量回归 **`179/179 PASS`**。

---

## v1.3.3 (2026-12-27)

> 本版一次性完成 **Phase 1 P0 止血 + Phase 2 协议/体验全量优化 + Phase 3 引擎能力探测与 SOTA 接入**，全面修复了实测抓出的三大生图翻车问题（`Qwen-Image-2.1` 换背景 0% 替换、街拍招牌被误判电影海报、`MOSS Turbo` 10 步双头崩坏）与 10 项 WebUI 易用性痛点，并实测上线 **`FLUX.3 Image Klein (5.6B)`** 与 **`Huihui-Qwen3.5-9B-abliterated`** 快启副卡。
> 经全量单测 **`169/169 PASS`**、`1280×800` & `1440×900` 真实 Edge E2E（Console / PageError / Network 4xx-5xx 全 `0`）与 4 路免费 Colab T4 真机云端闭环盲审验证（临时节点零残留）。

### 小白能直接感知的变化
- **三大生图“翻车”彻底根治（云端真机前后盲审实证）**：
  - **`Qwen-Image-2.1 Turbo` 指令换背景**：修复前要求“换海边日落背景”实际 **0% 替换** 且整图过饱和锐化（**`1.5/10`**）；修复后同图同种子 **`9.5/10`（+7.5）**，背景 100% 换成真实海边日落与晚霞反光，人物五官/姿势/咖啡杯高度保持；
  - **`Z-Image-Turbo` 街拍招牌**：修复前带引号的店招 `「霓虹咖啡」` 被误判成电影海报，天空被强行 P 上 4 个金色大字（**`5.8/10`**）；修复后 **`9.2/10`（+3.4）**，外滩雨夜街景自然，「霓虹咖啡」四字零错字；
  - **`MOSS-Image Turbo` 10 步出图**：修复前超长离线词在 10 步诱发连体双头崩坏（**`3.5/10`**）；瘦身 `-56%` 后同种子 **`8.2/10`（+4.7）**，单头表情与战衣五指清晰分离。
- **WebUI 顺手度大幅提升（零遮挡、零折行、首屏更好懂）**：
  - 提示弹窗（Toast）移至右下角且首屏加载不再弹阻塞提示，再也不会挡住「开始生成图像」和「启动/重新装载模型」；
  - `1280×800` 顶栏导航压回单行（`42px`），按钮不再竖排折行（「清除」），画廊详情弹窗自定义标签「保存」不再掉行；
  - 局部重绘工具栏更紧凑、预染色条默认折叠，打开页签就能在首屏看到画布，并新增默认开启的 **边缘自动外扩（Bleed `8px`）** 降低接缝；
  - 文生图空态舞台新增 **「3 步极速出图指南」**，理清「一键优化」与「Flow 智能扩写」区别；改图/图生图新增对标 Google Flow 的 **Keep Clause 快捷胶囊**（保持面部/姿态/光影背景一键防漂移）；画廊卡片补齐「重绘」直达按钮；
  - 同步 Free/Pro 双组隔离说明文案与模型卡片徽章（「不支持指令改图（支持图生图/重绘）」），并按实测校准显存标称值（Qwen2.1 `9.5 GiB` / MOSS `8.1 GiB` / Z-Image `6.6 GiB`）；消除 `/favicon.ico` 404。
- **新模型与免 Key 生态扩展**：
  - 新增实验槽位 **`FLUX.3 Image Klein (5.6B)`**（总权重 `5.91 GiB`）：免费 T4 真机首测仅占 **`5.66 GiB`** 显存、1024² 16 步 **`74.21s`**，盲审 **`9.0/10`**；
  - 为 `MOSS-Image Turbo` 接入免 Civitai Key 的 **`MOSS-Image-NSFW-Uncensored-LoRA`** 精选预设（支持 `.gguf` LoRA 直连），并将步数档位拉开为 `8 / 10 / 12`；
  - LLM 副卡新增快启选项 **`Huihui-Qwen3.5-9B-abliterated (Q4_K_M, 5.24 GiB)`**（保留 `Qwen4-35B-A3B Unbound` 为默认主力）。

### 技术细节
- **引擎修复与安全探测（`src/core/engine_sdcpp.py` / `engine_base.py` / `engine_comfy_diffusers.py`）**：
  - `Qwen-Image-2.1` `edit` 模式自动补齐 `基于图1进行编辑：` / `Edit based on image 1: ` 参考图锚点，并对显式非负 `seed` 做确定性去相关偏移 `(seed + 7919) % 2147483647`（`seed=-1` 保持随机），根除 8 步蒸馏 Flow Matching 潜空间自强化过饱和；
  - 部署前通过 `_probe_sdcpp_capabilities()` 探测 `sd-server --help`，仅在二进制明确支持时才透传 `--attn-type` 与非蒸馏长步数（`steps >= 16`）`--cache-mode taylorseer`，旧二进制自动安全剥离防崩溃；
  - `sanitize_lora_filename()` 放行 `.gguf` 后缀（保留路径穿越拦截与无后缀默认补 `.safetensors`）；
  - Diffusers `_apply_scheduler()` 补齐 `scheduler == "beta"`（`use_beta_sigmas=True` + 旧版 `TypeError` 降级兼容）。
- **Flow 离线编译器与 API 协议（`src/core/prompt_optimizer.py` / `routers/openai_images_router.py` / `routers/studio_router.py` / `core/image_edit_utils.py`）**：
  - 移除 `_POSTER_RE` 误匹配的裸词 `写着`，新增 `_SIGNBOARD_SCENE_RE` / `_is_poster_intent()` 区分招牌文字与海报主标题；
  - 新增 `_NEUTRAL_EN_TONE_MAP` 与 `_resolve_en_prefix()`，消除英文 SDXL 在 `animal` / `object_scene` / `poster` 非人像意图下误注肤质词；
  - 精简 `moss-image-sft-turbo` 离线编译冗余堆砌句式（测试句 `483 → 214` 字，`-56%`）；
  - `openai_images_router.py` 补齐 `generations` / `edits` 的 `scheduler`、`clip_skip` 透传，`sampler` 默认改为 `None` 修复显式 `"euler"` 被静默覆写；
  - `image_edit_utils.py` 新增 `bleed_px`（`0–32`，羽化前 `MaxFilter` 膨胀前景白区）与 `apply_mask_bleed_b64()`，`studio_router.py` 接入可选 `mask_bleed_px`（默认 `8`）。
- **模型目录与 LLM 副卡（`src/core/model_catalog.py` / `llm_sidecar_manager.py`）**：
  - 校准实测显存与 MOSS `8/10/12` 步档位，消歧 `mommy-mia` / `illustrious` / `moss` 能力徽章；
  - `CURATED_LORAS` 新增 HF 实测核验的 `axiomofmind/Moss-image-nsfw-uncensored-lora-GGUF`（Apache-2.0，70.9 MiB，trigger `moss_xvstyle`）；
  - 接入 `flux3-image-klein`（`tier="legacy"`、`offload_to_cpu=True`、`leejet/flux-3-image-klein-GGUF` `flux3-image-klein-Q4_K.gguf` + `unsloth/Qwen3-VL-4B-Instruct-GGUF` `Q4_K_M` + `flux2-vae.safetensors`，共 `5.91 GiB`）；`primary` 槽位仍保持 6 卡；
  - `SIDECAR_MODELS` 新增 `qwen35_9b_abliterated`（`mradermacher/Huihui-Qwen3.5-9B-abliterated-GGUF`，`Q4_K_M` `5.24 GiB`）。
- **WebUI 与测试（`src/static/index.html` / `styles.css` / `app.js` / `tests/`）**：
  - Toast 定位改右下角并首屏静默；`@media (max-width: 1360px)` 顶栏单行不折行；`.btn` 增加 `white-space: nowrap; flex-shrink: 0;`；`#pretintDetails` 默认折叠并集成 `#chkInpaintBleed` / `#inpaintBleedPx`；新增 `#quickStartSteps`、Keep Clause 胶囊、画廊「重绘」直达、LLM 副卡不可用同步禁用 4 下拉框、内联 SVG favicon；
  - 新增 `tests/test_v133_engine_and_prompt.py`、`tests/test_v133_catalog_and_bleed.py`、`tests/test_v133_webui_ux.py`，同步 `test_v130_intent_and_ui.py` 预设总数 `13 → 14` 与 `APP_VERSION = "1.3.3"` / `?v=1.3.3`；全量单测 **`169/169 PASS`**。

---

## v1.3.2 (2026-12-24)

> 本版彻底解决「离线正则误伤成人/非打斗动词（如把 `抽插` 改写成挥拳打架）」「WebUI 找不到/勾不到 Pro 账号」「没有真正语义理解大脑」三大核心痛点：上线 **Free/Pro 账号池分组常显与独立勾选**、**离线防坑层彻底瘦身（去误伤 + 去站桩锁 + 去 CFG 1.0 否定词垃圾）**，并打通 **单窗口内置第 2 张 Colab 副卡（`Qwen4-35B-A3B Unbound v1.2`）+ 本机 `18795` 网关 + 外部无审查 API** 三源统一 LLM 导演。
> 经全量单测 **`143/143 PASS`**、1280×800 真实无头浏览器 E2E（6/6 PASS、0 错误）与双免费 Colab T4 真机闭环盲审验证（临时节点零残留）。

### 小白能直接感知的变化
- **终于能一眼看到并一键切换到 Pro 账号了**：
  - 顶栏新增 **`Free T4` / `💎 Pro L4`** 模式徽章与 **`LLM 副卡`** 状态胶囊；
  - 账号池不再在 Free 模式下把 Pro 账号藏起来，改为同时展示 **`🟢 Free 免费账号池`** 与 **`💎 Pro 付费账号池（含 CCU 余额）`** 两组；点击「切换为 Pro 模式使用」自动勾上首个 Pro 账号，**且 Free 与 Pro 的勾选独立保存、互不覆盖**。
- **不再把你想画的词“瞎改”成打架挥拳或站桩立绘**：
  - 彻底修复了离线正则把 `炮机抽插` 误认成“抽耳光/拳击”的离谱 Bug，也不再对成人互动或跪/躺/坐姿势硬塞“双腿落地、双臂分开、胸部对称自然”等站桩锁；
  - `MOSS Turbo` / `Z-Image` 等 CFG 1.0 模型的正向词彻底清空了 `非漫画分镜 / 无多格分割 / 绝非空气挥拳 / 避免出现无意义铭牌` 等否定废话；
  - 创作页徽章现在**完全诚实**：未接 LLM 时明确显示琥珀色 **`离线防坑 · 未接 LLM`** 并附「启用 LLM 导演」直达按钮，绝不冒充已理解语义。
- **单窗口直接拉起第 2 个账号当「无审查 LLM 导演」**：
  - 只要你有 2 个及以上 Free 或 Pro 账号，就能在「云端算力与模型」页一键启停 **内置 LLM 副卡**（默认推荐 **`Qwen4-35B-A3B Unbound v1.2`**，免费 T4 实测显存 `13737 / 15360 MiB`、内存 `2.6 / 12.7 GB`、**`22.9–25.6 tok/s`**、热态单条扩写 **`10.7–15.9s`**，5/5 零拒答），也可一键探测复用本机 `Colab Qwen4 Studio (18795)` / `Ollama` / `LM Studio` 或填写 OpenRouter / Venice.ai Key；
  - 双卡严格物理隔离（主卡与副卡绝不同号撞车、不互抢会话），退出软件时即使选「保留 Free 热机」也会强制停掉 Pro 副卡防暗烧。
- **双免费 T4 真机盲审实测飞跃**：
  - `废土机械少女……炮机抽插到翻白眼`（`MOSS-Image Turbo`）：旧版 **`2.0/10`**（挥拳打架、零器械）→ 离线修复 **`2.5/10`**（消除挥拳，但仍穿裤站立、零器械）→ **LLM 副卡 `5.0/10`**（首次真正画出带轮金属炮机 + 活塞抵住裆部 + 吐舌汗滴；注：复杂全身+器械下仍有单腿靴子+裸脚畸变与左眼未真翻白眼，待切 `PornMaster`/`NoctQ V4` 进一步提升）；
  - `女奥特曼被怪兽揍到翻白眼`：离线 v2 **`1.5/10`**（双头畸变）→ **LLM 副卡 `6.5/10`**（彻底消除双头 + 真翻白眼 + 嘴角吐血 + 废墟击飞；仅怪兽爪悬空略远）；
  - `雨夜便利店门口打伞的橘猫`：**LLM 副卡 `8.5/10`**（零人像/皮肤词串染；仅招牌小字偶发乱码）。

### 技术细节
- **桥接隔离、防误领养与并发池扩容（`src/core/bridge_worker_cli.py` / `bridge_adapter.py` / `main.py`）**：
  - `adopt_runtime()` 新增 `require_session_name` 与 `exclude_session_names`，杜绝双卡并跑时跨角色劫持 `image-studio` 容器；
  - `is_transport_error()` 补齐 `socket is already closed`、`connection is already closed`、`websocketconnectionclosedexception`、`broken pipe` 自动回收重建重试；
  - `ColabBridgeAdapter` `max_workers` 由 `4 → 6`。
- **内置 LLM 副卡管理器（`src/core/llm_sidecar_manager.py` [NEW]）**：
  - 通过 `importlib.util` 动态探测加载同级 `colab-qwen4-gui/src/core/remote_qwen4_worker.py` 的 `build_remote_worker_script()`（零硬依赖，独立便携包优雅返回 `builder_available=False`）；
  - 为 `qwen4_unbound` 与 `muse_glimmer_uncensored` Free/Pro 档位补齐精确 `download_patterns`（修复 `IQ2_M-Paired/` 误匹配导致下载体积从 `47.84 GB` 减半至 `23.77 GB`）；
  - 修复多行缩进 `status.json` 单行读取被吞错问题（远端压缩单行 JSON 输出并实时透传 MB/s 进度）；冷启首次 `exec_code` 放宽至 `60s` + 3 次瞬断重试；
  - 独立 `session_name = "image-studio-llm"`、独立 `data/pending_pro_llm_sessions.json`、忙态防误停（`inflight > 0` 不触发空闲停机），并在 `RuntimeManager.shutdown()` 中**先于 `adapter.close()` 级联释放**；
  - 直连容器内 `http://127.0.0.1:8081/v1/chat/completions`（免 Cloudflare 429），显式传 `chat_template_kwargs: {"enable_thinking": false}` + `response_format: {"type": "json_object"}`（遇 HTTP 400 自动去字段重试）。
- **离线防坑瘦身与三源统一编译器（`src/core/prompt_optimizer.py` / `runtime_manager.py` / `studio_router.py` / `gallery_store.py`）**：
  - `_STRIKE_ACTION_RE` 收紧为 `抽打|抽耳光|抽飞|鞭抽|扇耳光`（验证 `抽插/抽搐/抽动/抽泣/抽身` 零误伤），新增 `_EXPLICIT_NON_COMBAT_NSFW_RE` 阻止性行为误入打斗模板，新增 `_NON_STANDING_POSE_RE` 跳过站桩锁；
  - 清理 `bilingual_llm`（CFG 1.0）正向否定句噪声；角色锁替换裸 `女奥特曼 → 银红战衣女战士` 并强锚定 `全身仅一个人类女性头部`；
  - `compile_flow_prompt()` 新增 `allow_llm` / `llm_source` / `sidecar_call_fn` / `sidecar_model`，统一输出 `engine`（`flow_llm_sidecar` / `flow_llm` / `flow_offline` / `flow_offline_fallback` / `passthrough`）、`llm_used`、`llm_tps`、`llm_elapsed_ms`、`fallback_reason`；
  - 新增 `GET /api/llm-sidecar/status`、`POST /api/llm-sidecar/deploy`、`/stop`、`/test`；`/api/prompt/flow-preview` 默认 `allow_llm=False`（防打字高频请求）；`/api/prompt/llm-test` 支持 `probe_local: true` 并发探测 `18795`/`11434`/`1234`/`8080` 并告警同号冲突；`gallery.json` 持久化 `flow_engine`。
- **WebUI 与测试（`src/static/index.html` / `app.js` / `styles.css` / `tests/`）**：
  - 新增 `#topModeBadge`、`#llmSidecarPill`、Free/Pro 分组常显与独立配置项 `selected_accounts_free` / `selected_accounts_pro`、`#btnFlowGotoLlm`、`#btnFlowLlmPreview`、默认展开的 `#promptLlmDrawer` 与画廊 `flow_engine` 徽章区分；
  - 新增 `tests/test_flow_offline_and_llm_sidecar.py`，同步更新旧否定句/双头前置断言；`APP_VERSION = "1.3.2"`、`?v=1.3.2`；全量单测 **`143/143 PASS`**。
- **已知环境说明**：本次测试期间 Colab 官方 Pro `L4` 与 `A100` 均返回 `503 Service Unavailable`（暂时无库存，零 CCU 消耗），待恢复库存后再补测 `IQ4_XS` 实际速率；`openai_images_router.py` 仍保持既有未改范围。

---

## v1.3.1 (2026-12-23)

> 本版带来 **Google Flow / Nano Banana Pro 级智能生图体验**：上线默认开启、透明可预览/可关闭/可回填的 **「✨ Flow 智能扩写」** 离线编译器，彻底解决“短句直出撞上 Turbo CFG 1.0 漫画/铁头套/乱码先验”的顽疾；同步校准全部 13 个模型预设与真实冷热耗时，修复 `NameError`、`flow_notes` 逐字拆分、`poster` 反向乱码等 7 处实锤缺陷。
> 经全量单测 **`136/136 PASS`**、1280×800 真实无头 Chromium E2E 与免费 Colab T4 两轮真机盲审验证（零 Pro CCU 消耗、临时节点零残留）。

### 小白能直接感知的变化
- **随口写一句短句也能直出大片，不再需要懂 Prompt 工程**：
  - 默认开启 **「✨ Flow 智能扩写」** 开关（可随时一键关闭直出原句）：系统会在不审查、不淡化你原意的前提下，自动补全画风、单幅构图、光影、物理接触与五官微细节，并主动规避黄红漫画放射线、乱码字母和奥特曼灰皮金属头套等不良先验；
  - **真机实测飞跃**：`MOSS-Image Turbo` 同题「女奥特曼被怪兽揍到翻白眼」从 **`3.0/10` → `9.3/10 (+6.3)`**（灰头套、放射线、`MCF` 乱码、飘头与三胸畸变全灭）；`Z-Image-Turbo 6B`「霜华纪元电影海报」从 **`7.8/10` → `5.5/10`（抓获负优化并热修）→ `9.2/10 (+1.4)`**（唯一金属烫金主标题锐利端正，零乱码副标题）；`Qwen-Image-2.1 Turbo`「赛博朋克黑猫在东京雨夜」从 **`8.2/10` → `9.1/10 (+0.9)`**（零人体词污染）。
- **全程透明，不搞黑盒改写**：
  - 输入框下方可随时展开「**查看实际送模提示词**」预览抽屉，也能一键「**锁定扩写词到输入框**」继续微调；
  - 关闭 Flow 开关时，若你输入超短裸词或强先验 IP 词（如奥特曼/机甲），主动弹出提醒条并提供一键「开启 Flow 扩写并生成 / 一键扩写」（`edit`/`inpaint`/`img2img` 模式下零误报）；
  - 画廊卡片与详情页新增 **`Flow 扩写`** 徽章，默认显示你输入的原句，可展开复制实际送模提示词并一键「回填原句微调 / 回填扩写词精修」。
- **11 个可用模型开箱即好选、耗时更诚实**：
  - 每个模型卡片动态匹配 3~4 个「**灵感短句胶囊**」，点一下即可体验该模型最强赛道，并清晰标注能力边界（如「不支持改图」「仅英文(Flow可译)」）；
  - 模型卡片耗时改为真实冷热数据（如 `MOSS-Image Turbo` 实测冷启 `~68s` / 热机 `~40s` / 局部重绘 `~54s`，不再虚标 `27–40s`）；`Z-Image-Turbo` 与 `FLUX.2 Klein` 补齐官方 `simple + flow_shift=3.0`（FLUX.2 调优默认 `8` 步），`CyberRealistic XL` 默认升级为 `dpm++2m / karras / CFG 5.0 / clip_skip=2`。

### 技术细节
- **Flow 级离线提示词编译器与主动防护（`src/core/prompt_optimizer.py` / `src/core/prompt_guard.py`）**：
  - 新增 `compile_flow_prompt()`、`should_auto_expand_prompt()`、`detect_prompt_intent()` 与全 11 个非退役模型 `_MODEL_PROFILES`；区分 `logo`/`poster`/`animal`/`object_scene`/`comic`/`nsfw`/`human_action`/`human`/`general`/`edit` 意图；
  - 非人主体（`animal`/`object_scene`/`logo` 及无人 `poster`）切换至 `_NEUTRAL_ZH_LIGHT` / `_NEUTRAL_ZH_TONE_MAP`，彻底杜绝 `肤质/汗渍/身体曲线` 渗漏；
  - `poster` 分支剔除正向否定词（「严禁/乱码/副标题/小字」）与易印字词（「高端院线」），改为纯正面史诗主视觉构图 + 唯一金属烫金主标题；
  - 英雄/怪兽对抗强化非人形生物巨兽（兽角、獠牙巨口、琥珀兽瞳、爬虫鳞甲）防金属头盔先验串染，女战士补 `胸部对称自然`，受击/表情拆解为可渲染五官与物理接触点；
  - 修复致命 Bug：`_extract_bilingual_tags`（未定义 `NameError`）→ `_strip_existing_cn_to_en`；扩充 `_CN_EN_DICT`；复用 `apply_safe_ahegao_expansion()` 且自检零误报；
  - `prompt_guard.py` 新增 `inspect_prompt_sparsity()`、`bare_ip_prior_risk`（`warn`）与 `short_bare_prompt_risk`（`info`），均仅在 `mode == "txt2img"` 触发，不阻塞生成。
- **服务端接入、参数校准与双轨持久化（`src/core/model_catalog.py` / `runtime_manager.py` / `engine_comfy_diffusers.py` / `studio_router.py` / `gallery_store.py`）**：
  - 新增 `POST /api/prompt/flow-preview`；`GET /api/bootstrap`、`POST /api/config`、`POST /api/generate` 接入 `flow_auto_enhance`（默认 `true`，原子持久化）；`/api/prompt/inspect` 与 `/api/generate` 补齐 `steps=` 透传（激活 `turbo_steps_out_of_range`）；
  - 双轨落盘 `raw_prompt`、`prompt`、`flow_enhanced`、`flow_notes`、`scheduler`、`clip_skip` 至 `gallery.json`、PNG `tEXt` metadata、画廊搜索与 ZIP `metadata.json`；
  - 修复 `runtime_manager.py` 将字符串 `notes` 逐字拆分成单字数组的契约 Bug（兼容 `str`/`list`/`tuple`）；修复 `Qwen-Image-2.1 Turbo` 固定 8 步 `sigmas` 在 `txt2img`/`img2img` 下误报 `actual_steps`；
  - `engine_comfy_diffusers.py` 补齐 `GenPayload.scheduler` 与 `req.clip_skip` 优先级透传；
  - `model_catalog.py` 为 `z-image-turbo` / `flux2-klein-photo` 补齐 `default_scheduler="simple"` + `default_flow_shift=3.0`（FLUX.2 `default_steps=8`, 区间 `4–12`），`cyberrealistic-xl-nsfw` 校准为 `dpm++2m`/`karras`/`CFG 5.0`/`clip_skip=2`，全部 13 场景校准实测冷热 `t4_eta_text` 与 `lock_steps_hint`。
- **WebUI 交互升级与版本同步（`src/static/index.html` / `app.js` / `styles.css` / `src/main.py`）**：
  - 新增 `#flowQuickStarters`、`#flowEnhanceBar`、`#flowAutoEnhanceCheck`、`#flowPreviewDrawer`、`#btnFlowLockToInput` 与画廊双轨面板（`#gdFlowBadge`/`#gdToggleActualPromptBtn`/`#gdFillRawBtn`/`#gdFillActualBtn`）；
  - 客户端镜像 `bare_ip_prior_risk`/`short_bare_prompt_risk` 与一键动作，修复关闭 Flow 时 `flowPreviewMeta` 重复拼接；完整保留全部 v1.3.0 防护（无 `LCM`、步数钳制、`MOSS 0.55`、`MAGIC_TAG_GROUPS` 拦截、Pre-tint `0/2 ↔ 4/10`）；
  - `APP_VERSION = "1.3.1"`，静态资源版本升至 `?v=1.3.1`。
- **自动化测试矩阵（`tests/`）**：
  - 新增 `tests/test_flow_prompt_compiler.py`、`tests/test_v131_flow_runtime.py`、`tests/test_flow_presets_matrix.py`；修正 `tests/test_v120_behavioral_guards.py` 旧占位步数 `8→20` 与 `tests/test_v124_ux_clarity.py` 版本断言；全量单测 **`136/136 PASS`**。
- **已知非阻塞后续项**：`src/routers/openai_images_router.py` 暂未同步补传 `steps`/`scheduler`/`clip_skip`，留待下个小迭代补齐。

---

## v1.3.0 (2026-12-23)

> 本版完成了 **`v1.3.0` 全链路大收口**：**4 大通用意图一键路由（SFW/NSFW 通用）**、**全新主力 `MommyMia 2.5D` 模型**、**`Z-Image-Turbo` / `FLUX.2 Klein` 免 Key 复活（修复 Gated VAE）**、**Pre-tint v3 一键换色从 `4.4 FAIL` 跃升至 `9.3/10.0 PASS`**、**全部 13 个模型 WebUI 预设防出坏图硬加固**、**画布椭圆/矩形框选与反选**，以及 **LoRA 热刷新免重启**。
> 经免费 Colab T4 全部 13 模型闭环审计 + 严格 10 分制视觉盲审 + 真实浏览器 E2E 核验，零 Pro CCU 消耗，全量单测 **`118/118 PASS`**。

### 小白能直接感知的变化
- **不用再背「改图该选哪个模式」了**：底图区新增 **4 个通用意图按钮**（`原位换装/换背景` / `换姿势/改动作` / `局部改表情/修细节` / `一键换色`），点一下自动切好最合适的模式、推荐幅度与提醒；遇到不擅长的模型（如用 `MOSS Turbo` 大改姿势或局部改脸）会主动拦截并给一键切模型按钮。
- **一键换色彻底告别“墙面染粉、窗台染红、裙褶死黑”**：Pre-tint 升级到 v3，自动切断裙摆与窗台粘连、填充暗褶孔洞、保护裸露肤色并吸收高光边缘。在 `CyberRealistic XL` 实测中，严格盲审从 **`4.4/10 FAIL` → `7.8/10 WARN` → `9.3/10 PASS`**，背景墙/窗台/人脸 **零改动（`MAD = 0.0000`）**。
- **主界面更清爽，6 主力卡片分工零重叠**：新增 2.5D 改图多面手 **`MommyMia 2.5D`**；把过慢/已淘汰的 `MOSS-Image Edit` 与 `Qwen-Image-Edit` 从 UI 隐藏（历史画廊旧图仍正常可看）；**`Z-Image-Turbo 6B`**（中英海报标杆，中文「霜华纪元」100% 精准）与 **`FLUX.2 Klein 4B`**（写实自然光街拍冠军 `9.7/10`）修复 VAE 后彻底免 Key 可跑！
- **所有预设按钮再也点不出坏图**：
  - 「极速草图 / 高清精绘」按每个模型的安全步数区间自动钳制（`Qwen-Image-2.1 Turbo` 锁定 `8` 步并提示，`Illustrious XL` 不会再跌破 `22` 步）；
  - 移除没有匹配权重的陷阱采样器 **`LCM`**；
  - 实时拦截 `Turbo CFG > 1.5` 过烤、`SDXL CFG < 2.5` 发灰、步数越界、超高分辨率（`>1.47MP`）与 `sdxl+sd-cpp` `DPM++2M+Karras+clip_skip=1` 白图组合，滑块拖动**零延迟**弹窗并提供一键「恢复安全预设」；
  - 快捷标签自动屏蔽不兼容分类（写实模型拦 `二次元动漫`、非 NSFW 模型拦 `成人自由标签`）；
  - `RouWei 0.8` 默认 `CFG` 由 `5.5` 下调至 **`4.5`** 减少过锐噪点；`MOSS Turbo` 局部重绘幅度封顶 **`0.55`**。
- **局部重绘画布更顺手**：新增 **椭圆框选**（紧贴脸部不扫衣领）、**矩形框选** 与 **反选**（均接入撤销/重做）；重绘幅度滑块精度提至 `0.01`；精选 LoRA 上移至主参数区按模型族自动过滤（无匹配时自动禁用按钮）；Toast 挪至右上角不再遮挡日志按钮；顶部下拉单行不撑高；高级参数与折叠卡片对齐精修。

### 技术细节
- **引擎层与 `clip_skip` 三层兜底（`src/core/engine_base.py` / `engine_sdcpp.py` / `runtime_manager.py` / `studio_router.py`）**：
  - `sd-cpp` 全 4 模式（`txt2img` / `img2img` / `inpaint` / `edit`）统一走 `POST /sdcpp/v1/img_gen`，强制 `img2img`/`inpaint` 下 `"ref_images": []`，`edit_lora_name` 走结构化 `lora`，支持 `pose_ref_image_b64`；
  - 修复 WebUI `handleGenerate()` → `api_generate()` → `engine_sdcpp` 全链路 `clip_skip` 静默丢失，彻底消除 `MommyMia`/`RouWei`/`Illustrious` 白图 NaN 风险；
  - `build_lora_ensure_script()` 优先调用 `POST /sdcpp/v1/models/refresh` 热刷新索引（免重启），失败再回退 `/proc` 重启；修复固定 `default_sigmas` 模型被误补步数及 `img2img`/`inpaint` 误报 `actual_steps` 警告；`download_asset()` 增加 ASCII 安全文件名清洗。
- **Pre-tint v3 分割与抗晕边管线（`src/core/image_edit_utils.py`）**：
  - `_filter_foreground_components()` 新增 `MinFilter(5)` 腐蚀断桥 + 角点屏障（`MaxFilter(7)`）无界测地重建 + 暖肤色保护（非红/粉/黄源色时跳过 `r >= g - 4` 且 `r - b >= 22`）的底边封口与 `MaxFilter(9).MinFilter(9)` 暗褶闭合 + 4 边 BFS 洪泛填洞；
  - 新增 `<= 6px` 邻接背光丝绸高光吸收（`lum>=130, delta>=22, sat>=0.14`；绿色模式下限定 `b>=r+8, h∈[115°,188°]`）；
  - 默认收紧至 `dilate_px=2, feather_px=2`；`core_mask` 外加中性墙面/非源色肤色防晕门控，`core_mask` 内有色暗褶保底 `>=75%` 着色并抬升 `burgundy` 暗部基底 `(1.72, 0.26, 0.44, 24.0, 6.0, 11.0)`；
  - 新增 `EDIT_INTENTS`、`recommend_intent_route()`、双档 `recommended_inpaint_strength_color` / `recommended_inpaint_strength_structure`，并将 `moss-image-sft-turbo` 结构重绘上限收紧至 `0.55`。
- **模型目录与 Gated VAE 修复（`src/core/model_catalog.py`）**：
  - `z-image-turbo` 修复为 `z_image_turbo-Q4_K.gguf` + `Comfy-Org/z_image_turbo` / `split_files/vae/ae.safetensors`；`flux2-klein-photo` 改用 `Comfy-Org/MOSS-Image` / `vae/flux2-vae.safetensors` 并启用 `capabilities["edit"] = True`；
  - 新增 `semireal-illustrious-25d`（`75dhsx7/mommymia` / `semiRealIllustrious_v20.safetensors`, `dpm++2m`/`karras`/`clip_skip=2`）；`tier` 增加 `"retired"`（`list_scenarios(include_retired=False)` 隐藏，`get_scenario()` 兼容历史画廊）；
  - 全部 13 模型补齐 `recommended_min_steps` / `recommended_max_steps`（`qwen-image-21-turbo-uncensored` 锁定 `8–8`），`rouwei-08-epsilon` 默认 `CFG` 由 `5.5` → `4.5`；`CURATED_LORAS` 增加 `families` 过滤字段。
- **全栈提示词与参数安全防护（`src/core/prompt_guard.py` / `prompt_optimizer.py` / `src/static/app.js` / `index.html` / `styles.css`）**：
  - `prompt_guard.py` 新增 `apply_safe_ahegao_expansion()` 与可选 `steps` 参数，落地 `incompatible_lcm_sampler`、`turbo_cfg_overcook`、`sdxl_low_cfg`、`turbo_steps_out_of_range`、`extreme_resolution_risk`，扩展 `nan_white_image_combo` 至全部 `sdxl + sd-cpp`；
  - `prompt_optimizer.py` 与 `main.py` 同步 `APP_VERSION = "1.3.0"`，新增 `edit_intent` 双轨优化；
  - `canvas_mask.js` 新增 `setTool("brush"|"ellipse"|"rect")` 与 `invertMask()`；`app.js` 同步移除 `LCM`、镜像 5 条参数守卫与即时 `renderPromptGuard()`、支持 `fix_param_preset` / `expand_ahegao_safe` / `fix_illustrious_nan_combo`、`getMagicTagIncompatReason()` 拦截、Pre-tint 自动设 `dilate=0px / blur=2px`（清空/还原复原 `4px / 10px`）、`#gdQuickTagsRow` 快捷标签、Toast 顶右移位与 `.more-scenarios-drawer` 0px 齐平。
- **评测与自动化测试（`scripts/eval_bench.py` / `tests/`）**：
  - `eval_bench.py` 新增 `--mask` 门禁（`inside_mask_mad` / `outside_mask_mad`），改进 `_face_box_luma()` 为中心脸部 p75+ 亮像素均值消除暗光误报；
  - 新增 `tests/test_v130_p0_closure.py` 与 `tests/test_v130_intent_and_ui.py`（覆盖 Pre-tint v3 断桥/填洞/抗晕边、13 模型预设不变量、后端参数守卫、Node.js 前端 `applyQualityPreset` 全 13×3 验证、Canvas 形状/反选、`clip_skip` 继承）。

---

## v1.2.9 (2026-12-23)

> 本版一次性打通了 **`Ctrl+V` 直接粘贴图片改图、真正的潜空间 `img2img`（解锁 `strength` 滑块）、全路径结构化 LoRA + 自动下载重启索引、「阿黑颜」防涂黑语义展开、全新 `RouWei 0.8 Epsilon` 主力预设，以及纯 Pillow 客观量化评测脚本 `scripts/eval_bench.py`**。
> 并在 4 台免费 Colab T4 上完成了 **全部 12 个模型预设 × 全模式（`txt2img` / `img2img` / `inpaint` / `edit` / 结构化 `LoRA`）共 23 张高清原图的闭环实测**（零 Pro CCU 消耗，全量单测 **`100/100 PASS`**）。

### 小白能直接感知的变化
- **截图/复制图片后直接 `Ctrl+V` 粘贴就能改图**：无需先保存到桌面再拖进来；在「文生图 / 画廊 / 算力」页粘贴会自动跳到「指令改图」，已经在改图页则原地加载底图（纯文本粘贴完全不受影响）。
- **重绘幅度滑块（`strength`）真正管用了**：以前 `img2img` 被底层接口强行塞成参考图，拉高幅度也没啥变化；现在接入了 `sd-server` 原生异步接口，实测 `s=0.45 / 0.68 / 0.75` 精确对应 `13 / 20 / 22` 步（`MAD(s45, s75) = 29.46`），`s=0.80` 终于能打破原图站姿。
- **彻底解决「阿黑颜」把白皮女神涂黑毁容的问题**：实测 `Qwen-Image-2.1` / `NoctQ V4` / `MOSS` 会把「阿黑颜」里的「黑」字误解成全身涂黑。现在输入框会主动弹出高危提示，**一键展开为具体五官描写**（翻白眼、张嘴吐舌、双颊潮红、细密汗珠、迷离失神），冷白皮原图直接逆转为 2.5D CG 大片质感！
- **新增主力模型 `RouWei 0.8 Epsilon` + 精选免 Key NSFW/姿势 LoRA 一键菜单**：
  - `RouWei 0.8 Epsilon`（`832×1472`, `dpm++2m + karras`, `32 步`, `CFG 5.5`）在全部实测中拿下 **最高锐度（`50.75`）**，皮肤渐变细腻、零水印、零打码；
  - LoRA 区新增 3 款已核验免 Key HuggingFace LoRA（一键填入权重、正向 `uncensored` 触发词与去码/去十字发饰负向词），生图时后台会自动下载并重启 `sd-server` 索引生效。
- **模型实测避坑提醒更诚实**：全部 12 个模型真机跑完后，实锤 `z-image-turbo` 与 `flux2-klein-photo` 在无 `HF_TOKEN` 下因依赖 Gated VAE 会部署失败，`moss-image-edit` 慢且退化，`cyberrealistic-xl` 不适合二次元/动作改图。

### 技术细节
- **统一原生异步 `/sdcpp/v1/img_gen` 与结构化 LoRA（`src/core/engine_sdcpp.py` / `src/core/engine_base.py`）**：
  - 新增共享 `sanitize_lora_filename()`，确保下载落盘文件名与请求 `lora[].path` 完全一致；
  - 无 mask `img2img`（非 `qwen-image-2.1`）以及带 LoRA 的 `txt2img` 统一改走 `POST /sdcpp/v1/img_gen` + `poll_url` 轮询，按上游 `api.md` 传递嵌套 `sample_params: { sample_steps, sample_method, guidance: { txt_cfg }, scheduler }` 与结构化 `"lora": [{"path": ..., "multiplier": ...}]`，不再依赖被 Server API 忽略的 `<lora:...>` 内联文本；
  - 修复 `IMAGE_GEN_RESULT:` 输出标记缺失、`remote_path` 字段名不一致、纯 base64 字符串触发 `item.get()` `AttributeError` 三个阻断 Bug；对齐 `EasyCache skipped` / `Spectrum` 日志正则，并在异常/超时时显式打印 `sd_server.log` 最近 40 行。
- **LoRA 安全自动下载与 `/proc` 重启索引（`src/core/runtime_manager.py` / `src/routers/studio_router.py`）**：
  - 新增 `build_lora_ensure_script(loras, port=...)`：严格限定 `https://huggingface.co/` 白名单与路径防穿越校验、流式分块写 `.tmp` 后原子 `replace`；
  - 放弃脆弱的 `ps aux` 字符串切分，改为枚举 `/proc/*/cmdline` 与 `/proc/*/environ`（完整保留参数与 CUDA `LD_LIBRARY_PATH`）重启 `sd-server` 并按传入端口探活 `/v1/models`；失败时显式返回 `ok: false` + `log_tail`；
  - 新增 `GET /api/loras/curated` 并在 `GET /api/bootstrap` 返回 `curated_loras`。
- **模型目录与提示词守卫（`src/core/model_catalog.py` / `src/core/prompt_guard.py` / `src/core/prompt_optimizer.py`）**：
  - 新增 `rouwei-08-epsilon`（修复此前 `default_sampler: "dpmpp2m"` 非法值静默降级为 `"euler"` 的 Bug，改为 `"dpm++2m"`，并按官方说明移除弃用词 `"lowres"`）；
  - 新增 `CURATED_LORAS`（`tentacle_pit_restrained_v2_Illustrious` 等 3 项，均含正向 `uncensored` 与细化去码/去污染负向词）；
  - `prompt_guard.py` 新增 `ahegao_black_char_risk`（含 `code_rank` 排序与 `expand_ahegao_safe` 前端一键展开），`prompt_optimizer.py` 同步 fallback 版本至 `1.2.9`。
- **前端粘贴改图与 LoRA 快捷 UI（`src/static/app.js` / `src/static/index.html`）**：
  - `document.addEventListener("paste", ...)` 智能识别剪贴板 `image/*` 文件（纯文本粘贴不受影响，非改图页自动切换至「指令改图」，改图页原地载入）；
  - LoRA 区新增 `#curatedLoraSelect` 与 `#btnAddCuratedLora` 一键填入；静态资源版本与 `APP_VERSION` 同步升至 **`1.2.9`**。
- **纯 Pillow 量化评测工具与闭环验证（`scripts/eval_bench.py` / `tests/`）**：
  - 新增零 numpy 依赖的 `scripts/eval_bench.py`（输出两两 `MAD` 矩阵、`sharpness`、`bottom_center_sharpness`、`skin_luma_delta_pct`、高光/暗部裁切率与 `--assert-min-mad` 硬门禁退出码）；
  - 新增 `tests/test_v128_img_gen_and_lora.py`、`tests/test_v129_contract_and_eval.py` 与 `test_clipboard_paste_image_handler_via_node`；全量回归 **`100/100 PASS`**；
  - Free T4 活体闭环探针实测：`restarted: true`、`MAD(s45, s75) = 29.46`、`MAD(s75, s68_lora) = 17.13`；全 12 模型 23 张图完成预审归档（`hard_fails = []`；实锤 `z-image-turbo` / `flux2-klein-photo` 依赖 gated `black-forest-labs/FLUX.1-schnell/ae.safetensors`）。

---

## v1.2.6 (2026-12-22)

> 本版彻底修复局部重绘（Inpaint）的**硬接缝、坐标错位、双层残影与“重复五官”**问题，并把重绘画布升级为好用顺手的精准涂抹体验。Free T4 真机闭环盲测从 **1.5/10 跃升至 8.5/10**，单张耗时从 **54.9s 降到 9.0s（快 ~6 倍）**，蒙版外像素 **100% 零改动（`MAD = 0.0`）**。

### 小白能直接感知的变化
- **再也不出现硬切边和“第二张嘴”了**：默认开启「仅重绘蒙版区域（防错位·推荐）」，只把你涂白的那一小块连同周围背景裁下来精修，再用柔和边缘无缝贴回原图。
- **涂抹快了 6 倍、还能自由调整融合度**：局部裁切比全图重跑面积小得多；下方新增 **羽化（默认 10px）** 与 **扩张（默认 4px）** 滑块，想更柔和或避免残留原轮廓边，一拉就行。
- **画布终于好用了**：快速拖动涂抹不再断成一串圆点；新增 **撤销 / 重做**（支持 `Ctrl+Z` / `Ctrl+Shift+Z`）、**实时笔刷圆环光标**、**大屏「放大涂抹」弹窗**，画布默认高度放宽至 `440px`。
- **防呆更贴心**：忘记涂抹直接点生成会被友好拦截；切入局部重绘时自动同步底图画幅；顶部提示条按当前模型给出推荐重绘幅度（如 `MOSS Turbo` 推荐 `0.50`）和一键跳转「指令改图」入口。

### 技术细节
- **后端纯 Pillow Crop & Stitch 管线（`src/core/image_edit_utils.py`）**：
  - 新增 `soften_mask_image(dilate_px, feather_px)`（`MaxFilter` 扩张 + `GaussianBlur` 高斯羽化）；
  - 新增 `prepare_inpaint_crop`（计算蒙版 bbox + `padding_px=48`、等比对齐至 32 倍数 `512~1024`，空蒙版或占比 `>75%` 自动回退整图模式）与 `stitch_inpaint_crop`（同源软蒙版无损贴回原图）；
  - 新增 `align_inpaint_inputs`（整图模式下也强制把 `init` / `mask` / `size` 对齐为一致的 32px 尺寸，消除坐标偏移）；
  - `recommend_edit_settings()` 补齐 `moss-image-sft-turbo` / `moss-image-sft` / `qwen-image-21-turbo-uncensored` 等模型的 `recommended_inpaint_strength` 与中文 `inpaint_hint`。
- **接口与运行时（`engine_base.py` / `studio_router.py` / `runtime_manager.py`）**：
  - `GenerateRequest` 与 `GenerateBody` 新增并校验 `mask_dilate_px`（默认 `4`）、`mask_blur_px`（默认 `10`）、`inpaint_only_masked`（默认 `True`）、`inpaint_padding_px`（默认 `48`）；
  - `composite_masked_inpaint_png()` 保留默认 `dilate_px=0, feather_px=0` 向后兼容老单测，运行时按请求传入羽化/扩张参数，并以最终回贴 PNG 实际尺寸写入画廊宽高。
- **前端画布与交互（`canvas_mask.js` / `index.html` / `styles.css` / `app.js`）**：
  - `MaskPainter` 新增连续线段插值 `_paintLine`、20 步 `ImageData` Undo/Redo 栈、动态 `.brush-cursor` 预览环、`hasMaskPixels()` 空蒙版检测；`loadMaskDataUrl(dataUrl)` 保留兼容签名并支持第 2 参数 `emitChange=false` 避免预着色回调误清 `pretintMaskB64`；
  - 修复 `loadInitImageFromDataUrl` 漏掉 `"inpaint"` 的画幅同步 bug，以及 `sendImageToTab` 先加载再切 Tab 的时序 bug；
  - 新增 `#maskZoomDialog` 弹窗与 `#inpaintHintBar`，全局 `keydown` 监听加 `typeof document.addEventListener === "function"` 守卫兼容 Node 行为测试。
- **验证与实测**：
  - 新增 `tests/test_inpaint_p0_p1.py`（6 条），全量单测 **`88/88 PASS`**（5.040s）；
  - `MOSS-Image Turbo` Free T4 同原图实跑对比：旧版 `768×1280` 硬边（`54.9s`，**1.5/10**）→ 新版 Crop&Stitch `640×352` 羽化10+扩张4 `s=0.55`（**`9.0s`**，`MAD=0.0`，**8.5/10**）与 `s=0.50`（**`9.51s`**，`MAD=0.0`，**8.3/10**）。

---

## v1.2.5 (2026-12-21)

> 本版按 **5 轮防崩图盲测与全模型改图闭环实测数据**，全面校准「选择默认模型场景」全部 **11 张模型卡片**的标题、副标题、徽章与耗时/显存说明，彻底消除「卡片写保守了 / 耗时还是旧数据 / 未实测项没标注」的误导。

### 1. 全部 11 张模型场景卡片文案与实测能力对齐
- **大白话**：
  - 以前 `MOSS-Image Turbo` 卡片只写了「动物/风光/美食」，不少用户以为它不能做 NSFW 或只有 8 步，实际它在 5 轮盲测里是 **综合分最高（`9.00/10`）** 的无审查模型；`Illustrious XL` 卡片还写着旧的 `12–18s`，实际默认 `832×1216 · 28步` 是 `~45–54s`；`Z-Image-Turbo`、`FLUX.2 Klein`、`PornMaster Moss V3` 等未实测项也没有显式标明「未实测」。
  - 现在 11 张卡片全部如实标清：**能不能做 NSFW、盲测/改图实测几分、T4 实测到底要几秒、哪些只是预计值、哪些旧版太慢不推荐**，小白一眼就能选对模型。
- **技术细节**：
  - `src/core/model_catalog.py`：更新全部 11 个预设的 `subtitle`、`badges` 与 `t4_eta_text`：
    - `qwen-image-21-turbo-uncensored`：标明 `盲测 8.5/10`、`改图王者 9.2`、`实测 ~32–41s 文生图 / ~59s 改图`。
    - `moss-image-sft-turbo`：补齐 `10步最优`、`无审查 NSFW`，副标题对齐 `5B 10步极速省显存 · 全能含 NSFW（盲测 9.0/10）`，耗时更新为 `实测 ~27–40s / 张 (768×1280 · 10步) · 常驻 8.0 GiB`。
    - `noctq-v4-qwen-image-21`：补充 `非商业` 徽章与 `需卸载（慢）` 提示。
    - `pornmaster-moss-turbo-v3`：补充 `原生中文` 徽章并注明 `预计 ~25–35s / 张 ... · 未实测`。
    - `cyberrealistic-xl-nsfw`：补充 `换色 9.0`、`盲测 8.67/10` 与 `实测 ~33–36s / 张 (832×1216 · 32步) / 换色 ~20s`。
    - `illustrious-xl-uncensored`：补充 `换色 7.0`、`盲测 8.67/10`，将旧 `预计 ~12–18s` 修正为 `实测 ~45–54s / 张 (832×1216 · 28步) / 换色 ~35s`。
    - `moss-image-sft`：副标题从底层模型名改为 `20步非蒸馏中文长句 · 可用负向词（盲测 8.0/10）`，补齐 `Spectrum加速` 徽章。
    - `moss-image-edit` / `z-image-turbo` / `flux2-klein-photo` / `qwen-image-edit`：分别标注 `T4 极慢`、`非 NSFW 专用`、`未实测`、`旧版`。
  - 版本同步：`src/main.py` `APP_VERSION = "1.2.5"`、`src/static/index.html` 静态资源升至 `?v=1.2.5`、同步更新 `tests/test_image_edit_closure.py` 与 `tests/test_v124_ux_clarity.py`。

### 2. 验证结果
- `py -3 -W error -m py_compile`：0 警告；`py -3 -m unittest discover -s tests`：**`82/82 PASS`**。

---

## v1.2.4 (2026-12-21)

> 本版聚焦 **前端感知度与小白可用性打磨**，并在真实浏览器点击冒烟中抓出并彻底修复了两个隐藏在 `v1.2.3` 中的致命交互 Bug（「一键换色」按钮报错 `apiJson is not defined` 与预着色后画布不刷新 / 不可撤销）。

### 1. 修复「一键换色」两个致命 Bug + 支持原图快照重算与一键还原
- **大白话**：
  - 以前点「一键精确蒙版+预着色」要么直接报错不动，要么即使成功了画布也没有变化，而且选错颜色点一次就把原图覆盖掉了，只能重新上传。
  - 现在改名为 **「🎨 一键衣服/物品换色（自动抠图）」**：点 **「一键换色预览」** 后，画布会立刻显示换色预览和白色抠图选区，下方出现持久提示条告诉你“已抠出多少像素、强度已调到多少、直接点右上角开始生成即可”；选错颜色可以随时换色重新预览（永远基于原图重算，不会越染越脏），也能点 **「↩ 还原原图」** 一键复原。
- **技术细节**：
  - `src/static/app.js`：修复 `btnAutoPretint` 调用不存在的 `apiJson(...)`（改为 `api(...)`）以及调用不存在的 `state.maskPainter.loadBaseImage(...)`（改为 `setBaseDataUrl(...)` + `loadMaskDataUrl(...)`）。
  - `src/static/canvas_mask.js`：新增 `setBaseDataUrl(dataUrl)`（仅刷新底图不清空蒙版）与 `loadMaskDataUrl(dataUrl)`（将后端黑白掩码渲染到 `maskCanvas` 供可视化预览）。
  - `src/static/app.js`：新增 `state.origInitImageB64` / `state.origInitImageDataUrl` 原图快照、`setPretintUiState()` 与 `#btnRestoreOrigImg` 绑定；每次请求 `/api/edit/pretint` 均使用原图快照 `state.origInitImageB64 || state.initImageB64`。

### 2. 全面大白话化、「换色 vs 改图」清晰分流与提速透出
- **大白话**：
  - 以前切到「指令改图」如果模型不支持，会弹出 `capabilities.edit=false` 这种研发报错；参数下拉框里也满是英文缩写，小白不敢点。
  - 现在横幅会直接用人话指路：**“只想换色请去『局部重绘』点一键换色；想改姿势/表情/背景请一键切 Qwen-Image-2.1 Turbo”**；空底图区按当前模式给出操作引导；采样器/调度器补充中文效果与避坑提示（如 `Karras（⚠️ 动漫模型易出白图）`），重绘幅度标注推荐区间 `0.45~0.55`；参数摘要栏在 MOSS SFT 开启加速时轻量透出 `· 已开Spectrum提速`，同时保持高级抽屉默认折叠不把主界面搞乱。
- **技术细节**：
  - `src/static/index.html`、`src/static/app.js`：更新 `#editCompatText`、`#dropPlaceholder`（按 `inpaint` / `edit` / `img2img` 动态提示）、`#samplerSelect` / `#schedulerSelect` 标签与 `#paramSummaryText`；新增 `#pretintStatusBar` 与 `#btnRestoreOrigImg`；静态资源升至 `?v=1.2.4`，`src/main.py` `APP_VERSION = "1.2.4"`。

### 3. 自动化与浏览器真机冒烟验证
- **技术细节**：新增回归契约测试 `tests/test_v124_ux_clarity.py`（锁住禁调 `apiJson`/`loadBaseImage`、原图快照、大白话文案与版本同步），更新 `tests/test_image_edit_closure.py`；全量单测 **`82/82 PASS`**、`py_compile -W error` **0 警告**、`node --check` **PASS**。
- 本地桌面端 `127.0.0.1:18792` 真实浏览器冒烟全绿（**0 控制台报错、0 HTTP ≥400 失败请求**）：`green → burgundy` 返回 `200 OK`（命中 `33371` 像素），切 `blue` 再次预览仍精确命中 **`33371`** 像素（实证基于原图重算无二次染色），点击「↩ 还原原图」完整恢复。

---

## v1.2.3 (2026-12-21)

> 本版汇总了 **5 大主力模型 × 5 轮防崩图实证优化（`v1.2.2`）** 与 **全模型通用改图闭环（`v1.2.3`）**：全部 4 台免费 Colab T4 并行验证（0 Pro CCU），将 5 大主力模型防崩图均分推升至 **`8.00–9.00/10`**，并落地零依赖纯 Pillow **「智能色域蒙版 & 预着色」** 改图工作流，让非原生改图模型也能把局部换色从 `2–3/10` 拉升至 **`7.0–9.0/10`**。

### 1. 「智能色域蒙版 & 预着色」全模型通用改图（`v1.2.3`）
- **大白话**：
  - 以前在 `CyberRealistic XL`、`Illustrious XL`、`MOSS` 上用画笔涂个框换衣服颜色，很容易框到腿/椅子导致多长一只手、或者底色太强根本变不了色。
  - 现在「局部重绘」页新增了 **「🎨 智能色域蒙版 & 预着色」** 工具栏：选好 `原色 → 目标色 → 区域` 点一下，0.2 秒就能自动抠出精确羽化蒙版、保留原图阴影和线稿预着色，并自动填入实测最稳的重绘幅度（`0.46` / `0.55`），**身份与手脚 10/10 保留，白衬衫不串色**。
- **技术细节**：
  - 新增纯 Pillow 零外部依赖模块 `src/core/image_edit_utils.py`：`generate_color_mask_and_pretint()`（支持 `green/blue/red/purple/yellow/pink` → `burgundy/red/emerald/blue/purple/pink/gold/black`，含 `MaxFilter` 膨胀 + `GaussianBlur` 羽化与暗部线稿保护）、`recommend_edit_settings()`。
  - `src/routers/studio_router.py` 新增 `POST /api/edit/pretint`；`src/static/index.html` 与 `app.js` 接入 `#pretintBar` 与 `state.pretintMaskB64` 透传；`prompt_optimizer.py` `edit` 模式补充「换背景同步匹配边缘轮廓光」规则；`model_catalog.py` 为 `moss-image-edit` 标注 CPU 卸载下 >5 分钟耗时警告。
  - **5 大主力模型实机改图盲测 QA（均分/代表成绩）**：
    - `qwen-image-21-turbo-uncensored`（免蒙版中文指令 `edit`）：**`9.2/10`**（换裙，身份 `10/10`，~59s）
    - `moss-image-sft-turbo`（HSV 预着色 `inpaint s=0.48`）：**`9.0/10`**（身份 `10/10`，实跑 5 步）
    - `cyberrealistic-xl-nsfw`（HSV 预着色 `inpaint s=0.46`）：**`9.0/10`**（身份 `10/10`、解剖 `10/10`，~19.7s）
    - `illustrious-xl-uncensored`（HSV 预着色 `inpaint s=0.55`）：**`7.0/10`**（身份 `10/10`、解剖 `10/10`，~34.5s）
    - `moss-image-sft (Spectrum)`（HSV 预着色 `inpaint s=0.48`）：**`7.0/10`**（身份 `10/10`、解剖 `9.5/10`，实跑 10 步）

### 2. 五大主力模型防崩图默认参数与 `Spectrum` 加速升级（`v1.2.2`）
- **大白话**：
  - 经过 25 轮固定种子闭环测试，把每个模型最不容易画崩、手脚最稳的组合直接设为默认：
    - `MOSS-Image Turbo`（`7.00 → 9.00/10`）：10 步、`sgm_uniform`、`flow_shift 3.5`、`768×1280`（中文显式 NSFW 双手满分 `10/10`、双脚 5 趾全准）。
    - `Illustrious XL`（`5.50 → 8.67/10`）：28 步、`euler_a + beta`、`CFG 4.5`、`clip_skip=2`、`832×1216`，**并自动拦截会导致纯白 NaN 坏图的 `DPM++ 2M + Karras + clip_skip=1` 组合**。
    - `CyberRealistic XL`（`7.50 → 8.67/10`）：32 步、`euler_a`、`CFG 4.5`、`832×1216`（单程保留真实毛孔）。
    - `Qwen-Image-2.1 Turbo`（`7.10 → 8.50/10`）：接入官方 `--sigmas qwen-image-2.1-turbo`（备选 `res_2s + fs=3.1`）。
    - `MOSS-Image SFT`（`6.60 → 8.00/10`）：缓存从 `EasyCache 0.2` 升级为 **`Spectrum (warmup=4,stop=0.9)`**，**零质量损失实测提速 31%–44%**（83–103s/张）。
- **技术细节**：
  - `src/core/model_catalog.py`、`src/core/engine_base.py`、`src/core/engine_sdcpp.py`、`src/core/runtime_manager.py`、`src/routers/studio_router.py`：支持 `--sigmas` 启动参数、请求级透传 `scheduler`/`clip_skip`、扩充 `ALLOWED_SAMPLERS`（含 `res_2s` / `dpm++2m_sde_bt`）、兼容解析 `Spectrum` 日志并回传 `cache_mode`。
  - `src/core/prompt_guard.py` 与 `src/static/app.js` 新增 4 条实证零误报规则：`nan_white_image_combo` (`high`)、`nsfw_armor_priming` (`warn`)、`crossed_hands_risk` (`info`)、`contradictory_thumb_anchor` (`info`)；`spectrum` 模式下不再误报 `easycache_complex_pose`。
  - `src/core/prompt_optimizer.py` 同步升级离线与 LLM 规则：显式裸露场景采用「裸肤前置」、默认强化「双臂分开/双手分离不交叉」、写实模型加入乳头/乳晕对称保护与定向负面词。
  - `src/static/index.html`、`app.js`：新增 `#schedulerSelect`、`res_2s`/`dpm++2m_sde_bt`、`Spectrum复用` 遥测标签与 `?v=1.2.3`；`src/main.py` `APP_VERSION = "1.2.3"`。

### 3. 自动化与真实桌面 UI 验证
- **技术细节**：新增 `tests/test_v122_remediation.py` 与 `tests/test_image_edit_closure.py`；全量单测 **`78/78 PASS`**、`python -W error -m py_compile` **0 警告**、`node --check src/static/app.js` **PASS**；本地桌面端 `127.0.0.1:18792` 真实浏览器烟测确认 `build_stale: false`、全交互链路正常、**0 控制台报错**。

---

## v1.2.1 (2026-12-21)

> 本版聚焦 **「提示词输入后主动防护」**：针对实测中把带 `NEGATIVE PROMPT:` 的长英文模板粘进正向框并搭配 `3:4` 画幅 + `EasyCache` 导致“3 条大腿收束成 2 只脚”的典型翻车链路，构建 **输入即检 → 实时提示条 → 一键修复（可撤销） → 仅高危项生成前弹窗拦截 → 后端日志/`warnings` 安全网** 五层防护，绝不静默篡改用户输入。

### 1. 实时主动防护条 `#promptGuardBar`（零打扰 + 一键修复可撤销）
- **大白话**：
  - 现在粘贴或输入提示词后不用等出废图才知道有问题，输入框下方会立刻给出最多 2 条最关键的风险卡片（其余自动折叠成 `+N 条次要建议`）：
    - **混入 `NEGATIVE PROMPT:` 段落（高危）**：比如从 ChatGPT / Claude / Civitai 整段复制时把 `duplicated limbs / malformed feet` 塞进了正向框，会立刻醒目提示并提供 **「一键剥离（推荐）」**（SDXL 模型额外提供 **「移入负向框」**）。
    - **画幅与提示词不符**：提示词写了 `Vertical 9:16 composition` 但滑块停在 `3:4 (768×1024)` 时，提示 **「切至 9:16」** 一键同步尺寸（`768×1280`）。
    - **SDXL 写中文**：不再等到点「生成」才弹窗提醒，输入时就提示并支持 **「一键转英文」**。
    - **否定式畸变散词 / `EasyCache` 高遮挡姿势 / 首行 `PROMPT:` 前缀**：分别支持一键移除、一键补充「严格保持两条腿」数量锚定句、以及剥离多余标题前缀。
  - 所有一键修复都带 **「↩ 撤销修复」** 快照，点一下无损还原；不想要某条提醒也可点 **「忽略」**。
- **技术细节**：
  - `src/static/index.html`、`src/static/styles.css`、`src/static/app.js`：新增 `#promptGuardBar`（纯 `createElement` + `textContent` 防 XSS，静态资源破缓存升至 `?v=1.2.1`）、`paste` 事件零延迟触发与 `oninput` `120ms` 防抖、`state.lastPromptBeforeGuardFix` 撤销快照与 `state.dismissedGuardKeys` 指纹忽略集合。
  - 前端纯函数 `inspectPromptRisks()` 与后端 `src/core/prompt_guard.py` 规则 100% 同源，并使用统一细分优先级 `code_rank`（保证 `aspect_ratio_mismatch` 优先于轻微的 `leading_prompt_label` 展示，防止关键画幅建议被折叠）。
  - `btnUndoOptimize` 与 `btnFillNegPreset` 同步补调 `renderPromptGuard()`，保证护盾条与负向词状态三态一致。

### 2. 高危项生成前拦截弹窗 `#promptGuardModal`
- **大白话**：
  - 只有真正容易导致炸图或严重畸变的 **高危项**（正向框内联 `NEGATIVE PROMPT:`、MOSS 高 CFG 下带长负向词）才会在点「开始生成图像」时弹出三选一确认框：**「一键修复并继续生成」**（默认焦点）、**「仍然原样生成」**、**「取消返回修改」**。
  - 普通提示（画幅建议、姿势提示、前缀等）**绝不弹窗**，不影响日常连抽体验。
- **技术细节**：
  - `#promptGuardModal` 基于原生 `<dialog>` 封装 `promptGuardConfirmHighRisk()` Promise 交互，兼容 ESC 取消与无 `showModal()` 轻量测试环境平滑回退；普通 `warn`/`info` 仍走非阻塞 `toast`。

### 3. 后端同源检测引擎、优化器清洗与 API 安全网
- **大白话**：
  - 如果把带 `NEGATIVE PROMPT:` 的长文直接点「🪄 一键优化提示词」，后台会自动把负向段剥离干净再送去扩写，并在说明里明确提醒，不会再把畸变词当成画面内容越扩越多。
  - 直接通过接口调用 `/api/generate` 或 OpenAI 兼容 `/v1/images/*` 时，后台同样会记风险告警日志并返回 `warnings` 数组，**但绝不偷偷改写你的原始 `prompt`**。
- **技术细节**：
  - 新增零外部依赖纯函数模块 `src/core/prompt_guard.py`：提供 `strip_inline_sections()`、`remove_negated_anatomy_phrases()`、`detect_declared_aspect_ratio()`、`get_negative_risk()`、`analyze_prompt_risks()`；正则严格限定边界（`negative space`、`negative film`、`clock showing 9:16`、`no makeup`、`sign reads: PROMPT:` 均零误伤）。
  - `src/core/prompt_optimizer.py`：`optimize_prompt()` 入口复用 `strip_inline_sections()`，清洗后注入 `warnings` 与 `notes`。
  - `src/routers/studio_router.py` & `src/routers/openai_images_router.py`：收口原有负向检查为 `analyze_prompt_risks()`；`/api/generate` 响应新增可选字段 `warnings: List[str]`；新增只读接口 `POST /api/prompt/inspect`；`/v1/images/generations` 与 `/v1/images/edits` 写入 `warn` 日志并保持 OpenAI 协议 100% 兼容。
  - `src/main.py`：`APP_VERSION` 升至 **`1.2.1`**。

### 4. 自动化验证（含真实事故样本与 Node.js VM 前端测试）
- **大白话**：新增专门的「三条腿事故样本」回归测试、5 组正常句子零误伤测试和前端真实按钮交互测试，确认所有保护逻辑真有效且不乱报警。
- **技术细节**：新增 [tests/test_v121_prompt_active_guard.py](tests/test_v121_prompt_active_guard.py)，全量单元测试 **`70/70 PASS`（5.216s）**、`python -W error -m py_compile` **0 警告**、`node --check src/static/app.js` **PASS**。

---

## v1.2.0 (2026-12-20)

> 本版为全面架构治理与 UX 收敛大版本：彻底解决「指令改图错用模型」「MOSS 长中文负向词崩图」「改界面误劝杀 GPU」等系统性断层，接入 **OpenRouter / Venice.ai** 云端无审查 LLM 优化器预设（保留本地离线回退），并补齐 **13 项行为级与 Node.js VM 前端回归测试**（全量 **`64/64 PASS`**）。

### 1. 指令改图全链路闭环 + 单一模型能力门禁（P0）
- **大白话**：
  - 以前切到「指令改图」但云端跑着不支持改图的模型（如 `MOSS-Image SFT`）时，软件不拦截、直接硬跑 150 秒出废图；现在会立刻弹出醒目黄条并提供 **「一键切换 Qwen-Image-2.1 Turbo」**，缺底图或能力不匹配时后端也会直接拦下。
  - 上传/流转原图到改图或图生图时自动按原比例对齐 `32px`；后台在线模型变化时兼容横幅实时刷新。
  - 提示词优化器学会区分「局部微调」和「姿势/表情/场景大幅重绘」，大幅改姿势时不再错误追加「仅修改服饰细节」。
- **技术细节**：
  - `src/core/model_catalog.py`：新增 `DEFAULT_SCENARIO_ID = "qwen-image-21-turbo-uncensored"` 与 `get_default_scenario_id()`（保持 `SCENARIO_PRESETS[0]` 为 `moss-image-sft-turbo` 以兼容契约测试）；收拢 `main.py`、`config.example.json`、`studio_router.py`、`runtime_manager.py`、`app.js` 全部默认硬编码。
  - `src/routers/studio_router.py` & `src/routers/openai_images_router.py`：`/api/generate` 强制校验 `img2img/inpaint/edit` 必填 `init_image_b64` 与在线模型 `capabilities[mode]`；OpenAI `/v1/images/generations` 与 `/v1/images/edits` 校验 `model` 一致性（409）、继承在线默认 `steps/cfg/sampler` 并补齐参数透传。
  - `src/core/prompt_optimizer.py`：`_EDIT_MAJOR_REWRITE_RE` 分流局部微调与大幅重绘；补齐 `english_clip` + `edit` 系统规则（要求 `negative_prompt: ""`）与空 prompt 校验；`User-Agent` 改为读取单一常量 `APP_VERSION`；替换旧版 `MOSS-Image SFT（20步）` 推荐文案。

### 2. 负向提示词防崩治理 & 全仓同类问题修复（P0/P1）
- **大白话**：
  - 实测同参数 A/B（`moss-image-sft` · `CFG 3.0` · `EC跳过:7`）：负向词**留空**画质干净正常，填入 10 词**中文负向词**会触发严重灰白粉状噪点崩坏。现已针对 `MOSS` 默认提醒**留空最稳**，精简预设仅保留 4 个短英文词 **`blurry, lowres, watermark, deformed`**（避免自触发预警），并按实际是否启用 `EasyCache` 与中/英文长度精准告警。
  - 修复「↩ 还原原句」后预警标签不刷新、进入「指令改图」残留预设负向词、画廊「复用参数」未同步语言提示/徽章及未知采样器置空下拉框、SDXL 残留中文负向词时缺少「替换为英文防崩词」引导等同类 UX 断层。
- **技术细节**：
  - `src/core/runtime_manager.py`：`get_public_status()` 在 `ready` 且计划匹配时透出只读 `cache_mode`。
  - `src/core/prompt_optimizer.py`、`src/routers/studio_router.py`、`src/static/app.js`：统一区分 `cjk_long` / `en_long`（不再将英文误标为中文）；仅在 `cache_mode == "easycache"` 时附加 `EasyCache` 警告；`/api/generate` 在 `mode == "edit"` 且负向非空时记录 `warn` 日志；`app.js` 抽取 `updateScenarioMetaUI()` 共用，进入 `edit` Tab 自动清理已知预设负向词，`btnUndoOptimize` 补调 `updateNegPromptLabel()`。

### 3. 更新横幅治理、安全修复与运行状态机加固（P1）
- **大白话**：
  - **改前端界面不再劝你关 GPU！** 现在把「后台 Python 更新」与「界面 HTML/JS/CSS 更新」拆开检测：纯改界面只提示「立即刷新页面」；真改后台才提示重启，并对齐了真实的右下角托盘菜单名称（**「安全退出并释放全部 GPU」** / **「仅退出本地（保留 Free 热机，Pro 必止费）」**），修复双弹 Toast 并新增「本次忽略」。
  - 修复画廊标签筛选潜在 XSS、叠字海报弹窗缺失样式被压扁、清除/重传底图导致的画廊谱系污染、`Session already exists` 冲突空转 20 轮、部署轮询遇 `SessionNotFoundError` 空转 6 次、以及生图遇 `ReadTimeout` 盲重试 3 次。
- **技术细节**：
  - `src/core/desktop_shell.py`：新增 `compute_split_build_ids()`（按相对路径哈希、剪枝 `__pycache__`、`1.0s` TTL）；修复 `finally` 退出竞态及退出前 `flush()`。
  - `src/routers/studio_router.py`：`/api/health` 与 `/api/runtime/status` 暴露 `backend_build_id`/`frontend_build_id`/`backend_stale`/`frontend_stale`；`/api/system/shutdown` 支持 `release_free` 参数。
  - `src/static/app.js` & `src/static/poster_overlay.js` & `src/static/styles.css`：`refreshGalleryStats()` 改用 `createElement("option")` + `textContent` 防存储型 DOM XSS；替换 `poster_overlay.js` 5 个缺失类名并新增 `.modal.poster-overlay-dialog { max-width: 94vw; }`；`handleFile`/`btnClearInitImg` 清理 `state.parentItemId`；移除死代码 `state.lastStatus` 改为 `state.runtimeStatus`；`getStaleDismissKey()` 兼容回退旧后台 `build_id`。
  - `src/core/runtime_manager.py`：新增 `is_already_exists_error()`；记录前置 `adopt_runtime` 异常；412 二次领养包 `try...except`；轮询接入 `is_session_gone_error` fail-fast；`generate_images` 设置 `retry_on_timeout=False`；步数失配告警覆盖 `img2img/inpaint/edit`。

### 4. 云端优先无审查 LLM 提示词优化器预设 & 体验收敛（P2）
- **大白话**：
  - 「提示词优化器 LLM」新增 **OpenRouter (`Dolphin Mistral 24B Venice Edition`)** 与 **Venice.ai (`venice-uncensored`)** 云端一键预设（免本机显卡），同时保留 **Ollama (`huihui_ai/qwen3-abliterated:14b`) / LM Studio / llama-server** 本地离线预设与无缝离线兜底。
  - 补齐 3 个密钥的「清除」按钮、排队间隔文案对齐 `25s`、画廊「复用参数」完整恢复宽高/采样器/模型/模式、「对比原图」支持按 `parent_id` 反查画廊原图。
- **技术细节**：
  - `src/core/engine_sdcpp.py`：补齐 LoRA 标签前置空格与双反斜杠正则（通过 `python -W error -m py_compile` 零警告）；`src/core/engine_comfy_diffusers.py` 更新改图报错引导。
  - **测试验证**：新增 [tests/test_v120_behavioral_guards.py](tests/test_v120_behavioral_guards.py)（含后端接口/分类/状态机测试 + 真实 **Node.js VM** 前端行为测试），全量 **`64/64 PASS`**。

---

## v1.1.9 (2026-12-20)

### 1. 模型场景卡片精简重构（11 张 → 6 主力 + 5 折叠旧版兼容）
- **大白话**：
  - 以前「云端算力与模型」页一口气铺开 11 张大卡片，最后一行还孤零零多出 1 张，而且 4 张卡都挂着推荐星标 `★`、显存数字还经常前后打架（比如同时写着 `常驻显存 8.0 GiB · 预计 9.5 GiB`）。
  - 现在收拢成清爽整齐的 **3×2 主力网格（6 张）**，仅把综合表现最好的 **`Qwen-Image-2.1 Turbo`** 标为唯一 `★` 首选；其余 5 个旧版/重叠模型收进默认折叠的 **「更多 / 旧版兼容模型 (5)」** 抽屉里（保留全部预设 ID，旧配置照常可用；如果你当前正选中某张旧版卡，抽屉会自动展开）。
  - 卡片标题、副标题和标签同步瘦身，高度减少约 30%，顶部下拉菜单也按「主力推荐 / 更多 / 旧版兼容」分组展示。
- **技术细节**：
  - `src/core/model_catalog.py`：为 11 个预设新增 `"tier": "primary" | "legacy"` 字段；仅 `qwen-image-21-turbo-uncensored` 保留 `recommended: True`；保持 `moss-image-sft-turbo` 在索引 0（兼容 `test_v116_moss_sft_turbo_and_auto_offload_policy`）。
  - `src/static/index.html`、`src/static/app.js`、`src/static/styles.css`：新增 `#moreScenariosDrawer` / `#moreScenarioGrid` 与 `splitScenariosByTier()`、`PRIMARY_SCENARIO_ORDER`、`createScenarioCard()`；下拉 `#quickScenarioSelect` 使用 `<optgroup>` 分组；`.scenario-grid` 改为 `repeat(3, minmax(0, 1fr))`（`<=1100px` 2 列，`<=700px` 1 列）；当 `t4_eta_text` 已含实测 `GiB` 时不再拼接 `· 预计 ${estimated_vram_gib} GiB`，消除双显存冲突。

### 2. 修复画廊详情弹窗与前后对比弹窗被压扁的问题
- **大白话**：
  - 之前点击画廊图片弹出的「详情检查弹窗」和「前后对比滑块弹窗」被基础样式强行限制在 420px 窄框里，变成挤成一团的竖条，左图右信息完全展开不了。
  - 现在弹窗按屏幕自适应舒展：**左图大图预览 + 右侧 360px 信息与标签操作栏**（宽屏最大 `1080px / 94vw`，手机窄屏自动上下堆叠）。
- **技术细节**：
  - `src/static/styles.css`：提高选择器优先级为 `.modal.gallery-detail-dialog`（`width: min(1080px, 94vw); max-width: 94vw;`）与 `.before-after-dialog`（`width: min(820px, 92vw); max-width: 92vw;`），覆盖基础 `.modal { max-width: 420px; }` 规则；补齐 `grid-template-columns: minmax(0, 1fr) 360px` 与 `min-width: 0` 输入框自适应。

### 3. 启动画布隐私优先（不再默认回显上次成图）
- **大白话**：
  - 每次重新打开工作台时，主画布默认保持干净空白，不再直接把上一次生成的图片摆在正中央（需要回看或继续改图时，直接去「历史画廊」点击即可）。
- **技术细节**：
  - `src/static/app.js`：移除初始化流程中自动调用 `showStageItem(state.gallery[0])` 的逻辑；静态资源查询串与 `src/main.py` 版本统一升至 **`1.1.9`**。
  - **验证**：`node --check src/static/app.js` 与全量单测 **`51/51 PASS`**。

---

## v1.1.8 (2026-12-20)

### 1. 正式接入 `Qwen-Image-2.1` 双预设（改图与文字质量历史性突破！）
- **大白话**：
  - 彻底告别 `MOSS-Edit` 的高频晶格碎玻璃噪点和 `未来己来` 形近字顽疾！现已直接复用现有 CUDA 13.0 预编译包，零重编原生接入两套 **`Qwen-Image-2.1` 无审查方案**：
    1. **极速无审查全能 · `Qwen-Image-2.1 Turbo`（免 Key · 免费 T4 首选）**：`AtomicChat` Turbo DiT（`3.91 GiB`）+ 去拒绝 `Qwen3-VL-8B`（`4.92 GiB`）+ `mmproj`（`1.08 GiB`）+ 专用 VAE（`0.63 GiB`），常驻显存仅 **`9.66 GiB`**。真机 T4 实测：冷启 **`112.0s`**、写实人像 **`8.5/10`**（`31.9s` 热态，毛孔雀斑零磨皮）、科技海报 **`9.5/10`（准确写出 `未来已来` + `NEXT GEN AI`！）**、赛博双人换人+保日文 UI 改图 **`8.2/10`（`48.6s`，零晶格噪点，比 `MOSS-Edit` 快 2.6–3.5×！）**。
    2. **写实成人 / 招牌 / 改图 · `NoctQ V4 INT8`（仅非商用）**：`NoctQ_V4_int8_convrot.safetensors`（`6.76 GiB`）免 LoRA 直融写实成人摄影与改图（T4 开 `--offload-to-cpu`）。真机 T4 实测：冷启 **`140.0s`**、咖啡师人像 **`8.5/10`**（杂志纪实光影最强）、高密度日英 UI 改图 **`8.5/10`（连 `戦闘制御の上書き`、`ELISIA`、`NEMESIS` 都清晰保住！）**，代价为 `~174–185s/张`。
- **技术细节**：
  - `src/core/model_catalog.py`：新增 `qwen-image-21-turbo-uncensored` 与 `noctq-v4-qwen-image-21`（均已通过 HuggingFace API 核验 `gated=False` 与精确二进制 GiB 体积，并填入真机 T4 `实测` 指标）。
  - `src/core/engine_sdcpp.py`：`edit` / `inpaint` 传图尺寸强制 **`32px` 对齐**（符合 `sd.cpp` 官方 `qwen_image_2.1.md`）；修复 `actual_steps` 正则（严格匹配 `s/it | it/s`，不再误捕模型张量加载 `MB/s` 进度条）。

### 2. 本地画廊管理全面升级（素材库级体验）
- **大白话**：
  - 顶部新增 **实时搜索（Prompt / Seed / 标签）**、**模型/模式/标签多维筛选**、**仅收藏 / 隐藏 NSFW**、**4 种排序（最新/最早/最快/分辨率）**、**磁盘占用与孤儿文件一键清理**。
  - 卡片新增 **左上多选框**（勾选即弹批量工具条：**`打包下载 ZIP`** 含 `metadata.json`、**`批量永久删除`** 带二次确认）与 **右上收藏星标 `★/☆`**。
  - 点击卡片直接弹出 **「画廊详情检查弹窗」**：大图预览、完整实跑参数表、自定义标签编辑、收藏/NSFW 标记切换、一键流转图生图/局部重绘/指令改图/叠字海报，以及改图谱系 **「↖ 查看原图」**。
- **技术细节**：
  - `src/core/gallery_store.py`：索引上限扩至 `2000`，新增 `favorite`/`tags` 字段、`query_items()`、`update_item()`、`batch_delete()`、`build_zip_bytes()`、`get_stats()`、`cleanup_orphans()`（全部原子写盘 + `safe_resolve_under` 防穿越）。
  - `src/routers/studio_router.py`：扩展 `GET /api/gallery` 筛选排序参数，新增 `GET /api/gallery/stats`、`PATCH /api/gallery/{id}`、`POST /api/gallery/batch-delete`、`POST /api/gallery/batch-zip`、`POST /api/gallery/cleanup-orphans`。

### 3. 修复「一键填入通用防崩词」跨模型误填英文 SDXL 标签
- **大白话**：
  - 解决截图反馈的 UX 缺口：在 `CFG 1.0` Turbo 档（`MOSS Turbo` / `Qwen 2.1 Turbo`）点「一键填入通用防崩词」会友好提示忽略负向词并保持清空；在 `MOSS SFT` / `NoctQ V4` 等中文长句模型自动填入**中文通用防崩词**；仅 SDXL 填入英文标签。
- **技术细节**：
  - `src/static/app.js`、`src/static/index.html`、`src/static/styles.css`、`src/main.py`：新增 `DEFAULT_ZH_NEG_PRESET` 与 `#negPromptLabel` 动态提示；统一版本升至 **`1.1.8`**。
  - **验证**：全量自动化测试增至 **51/51 PASS**。

---

## v1.1.7 (2026-12-20)

> 本版合并并正式发布了 `v1.1.6` 全套 P0/P1 性能优化与 **46 张真机 T4 文生图 + 4 组改图 + Phase 0 A/B 排查** 实证修复。

### 1. 真 8 步 Turbo 推理提速 2.54 倍 + 海报文字暴涨（`sample_steps` 关键修复）
- **大白话**：
  - 真机排查远端日志发现：以前虽然请求 8 步，但 `sd-server` 静默忽略了旧字段名 `steps`，把所有 Turbo 图像全跑成了 **20 步**（56 秒/张）！
  - 修复为上游标准字段 **`sample_steps`** 后，免费 T4 实测热态推理降至 **`21.0–23.0 秒/张`（快 2.54 倍）**；极简中文海报 `秋日特调` 也从 20 步三行全乱码（4.0/10）逆转至 **`9.5/10` 三行 100% 精准**！
  - 界面同步新增 `actual_steps`（服务端实跑步数）与 `easycache_skipped` 实时自检，若再次出现参数失配立即黄字告警。
- **技术细节**：
  - `src/core/engine_sdcpp.py`：`<sd_cpp_extra_args>.sample_params.sample_steps` 替代 `steps`；出图脚本新增 15s `HB_WAIT` 心跳防超时线程，并零额外 RPC 解析 `sd_server.log` 回传 `actual_steps` / `easycache_skipped`。
  - `src/core/model_catalog.py`：新增默认免 Key 首选 **`moss-image-sft-turbo`**（`molbal/MOSS-Image-GGUF` `3.353 GiB`），校准 `moss-image-sft-turbo`（`实测 ~21–23s/张 · 常驻 8.0 GiB`）与 `cyberrealistic-xl-nsfw`（`实测 ~26–28s/张 · 峰值 12.35 GiB`）。

### 2. 无字底图 + 本地高清叠字海报（0 错字 · 可导出 SVG）& 改图对比工作流
- **大白话**：
  - 针对 AI 直出容易写错形近字（如 `未来已来` 错成 `未来己来`）的问题，上线纯本地离线 **「🅰 叠字海报」** 工具：配合优化器的「无字海报底图」模式，一键在任意底图上叠加高清中文/英文标题并导出无损 PNG 或**可编辑 SVG**。
  - 上线 **「◫ 对比原图」Before/After 拖动滑块**、**画廊 WebP 缩略预览 + 谱系标签 + 「隐藏 NSFW」隐私开关**，以及 **局部重绘蒙版外原图像素级无损回贴（MAD = 0.00）**。
- **技术细节**：
  - `src/static/poster_overlay.js`（新增）、`src/static/index.html`、`src/static/app.js`、`src/static/styles.css`：离线 Canvas/SVG 合成、`#buildStaleBanner` 陈旧构建横幅、`#beforeAfterDialog` 对比滑块、释放前 `drive_sync` 同步提醒、Turbo `lock_steps_hint` 提示。
  - `src/core/gallery_store.py` & `src/routers/studio_router.py`：落盘同步生成 `_preview.webp`，支持 `hide_nsfw=true`、记录 `actual_steps` / `easycache_skipped` / `parent_id` / `is_nsfw`。
  - `src/core/runtime_manager.py`：新增 `composite_masked_inpaint_png()` 在 `inpaint` 模式本地像素级回贴未遮罩区域；`TemporaryDirectory(ignore_cleanup_errors=True)` 根治 Windows `[WinError 145]` 丢图。

### 3. 提示词优化器 5 条实证规则 + 冷启/显存/防假在线全面加固
- **大白话**：
  - 提示词优化器新增 **「无审查直通 / 安全构图（SFW）」切换**、**去 AI 磨皮默认词**、**非海报场景防徽章/印章乱码 + 形近字（`已/己`）预警 + 无字海报底图**、**精密结构（腕表/耳机）/ 多人动态提示**、**SDXL 道具加权防漏与霓虹光影防串色**。
  - 公开 HuggingFace 大权重改为优先使用 Rust 多线程 **`hf_transfer`**（实测 6 资产冷启从 222–240s 压至 **`128.0s`**，失败自动回退 Google Drive REST 缓存）；Drive 单文件上传上限提至 **10 GiB** 并后台异步上传不阻塞启动；`diffusers` 引擎 `>=1024px` 自动开 VAE tiling 并加 `256×256` 预热。
  - **彻底告别假绿灯与退出漏停**：轮询或出图遇 `SessionNotFoundError` 自动重置为待机；`shutdown()` 兼容旧参数并在退出前二次调用 `list_runtimes()` 归零兜底回收。
- **技术细节**：
  - `src/core/remote_drive_helper.py`（新增）、`src/core/prompt_optimizer.py`、`src/core/engine_comfy_diffusers.py`、`src/core/engine_sdcpp.py`、`src/core/runtime_manager.py`、`src/core/model_catalog.py`。
  - **Phase 0 改图排查实证结论**：`moss-image-edit` 已默认关闭 `easycache`；量化对比确认 `EasyCache` 与 `armV5-moss-edit-lora` 均非晶格噪点主因（去 LoRA 仅降 10–14% 高频梯度，主因在于共享重绘管线与未硬回贴），本版已通过本地像素级硬回贴锁定蒙版外 `MAD=0.00`。
  - **验证**：全量自动化测试增至 **48/48 PASS**。

---

## v1.1.5 (2026-12-20)

### 1. 新增 8 步极速无审查中文场景 `PornMaster Moss MIX Turbo V3`（提速约 5 倍）
- **大白话**：
  - 原版 `MOSS-Image SFT` 跑 20 步 + CFG 3.0（40 次 DiT 前向推理），在免费 T4 上实测要约 **148 秒/张**，且原版在成人细节和解剖结构上容易糊掉。
  - 现已新增专属极速卡片 **「极速中文 NSFW · PornMaster Moss Turbo V3」**：直接锁定社区作者推荐的 **`8 步 / CFG 1.0 / Shift 5 / euler + simple`**，计算量直降 **5 倍**，免费 T4 预计压到 **~25–35 秒/张**，同时专修 NSFW 解剖、保留原版画风与中文长句理解力，且 **100% 复用已缓存的 Qwen3.5-9B / FLUX.2 VAE / tokenizer.json 与预编译 CUDA 13.0 `sd-server`**（无需折腾 ComfyUI 插件）。
  - 因 Civitai V3 权重大文件需免费账号鉴权，选该卡片未填密钥时会自动弹出黄色引导条（一键直达 Civitai 获取免费 API Key）并在启动前拦截，绝不白跑抢卡或把登录网页误存成权重文件。
- **技术细节**：
  - `src/core/model_catalog.py`：新增 `pornmaster-moss-turbo-v3` 场景（`diffusion_url = https://civitai.com/api/download/models/3515737?fileId=3432588`、`diffusion_filename = PornMaster_Moss_MIX_Turbo_V3_int8_convrot.safetensors`、`default_steps = 8`、`default_cfg = 1.0`、`default_scheduler = "simple"`、`default_flow_shift = 5.0`、`requires_civitai_key = True`）。
  - `src/core/engine_sdcpp.py`：`download_asset()` 支持显式 `preferred_name`、拦截 `Content-Type: text/html` 登录页并校验最小体积；热机幂等附着检查纳入完整 `cli_sig`，切换模型或加速参数必定重启 `sd-server` 生效。
  - `src/core/runtime_manager.py`：`build_deploy_plan()` 增加 `requires_civitai_key` 前置门禁并透传 `scheduler` / `flow_shift` / `cache_mode` / `cache_option`。

### 2. 上线「双轨无审查提示词优化器」（告别短句出图分镜、铁头套与手脚错位）
- **大白话**：
  - 直接输十来个字（如没写清画风、没强调“单幅插画”、没写清手脚放在哪），大模型经常会脑补成六格同人漫画、把战衣角色画成经典金属头套或手脚粘连。
  - 现在创作页正向输入框右上角直接上线 **「🪄 一键优化提示词」**（附 **「↩ 还原原句」** 与 **「⚙ 优化选项」**）：
    - **轨道 A（默认开箱即用 · 0 配置 · 0ms 延迟 · 100% 无审查）**：无需任何 API Key，一键按所选画风（二次元厚涂 CG / 真人写真摄影 / 3D 渲染 / 日系赛璐璐 / 暗黑电影感）+ 景别 + **单幅防分镜** + **保留美少女人类面容** + **补全手脚姿势**，自动生成适配 MOSS/FLUX 的自然中文长句（并自动清空负向词），或为 SDXL 翻译生成带 `(关键词:权重)` 的英文 Danbooru 标签与配套防崩词。
    - **轨道 B（可选升级 · 本地/外部 OpenAI 兼容无审查 LLM）**：在「云端算力与模型」页可一键填入本机 `Ollama (11434)` / `LM Studio (1234)` / `llama-server (8080)` 或任意外部无审查 API，点击「测试连接 & 拉取模型」即升级为真 LLM 语义润色；若外部接口超时、断联或拒答，自动无缝回退到离线扩写，绝不卡住创作。
- **技术细节**：
  - `src/core/prompt_optimizer.py`（新增）：纯标准库零第三方依赖实现 `optimize_offline()`、`optimize_with_llm()`、`optimize_prompt()`、`test_llm_connection()`，内置 120+ 最长优先中→英视觉词库、拒绝语检测与自动降级 `offline_fallback`。
  - `src/routers/studio_router.py`：新增 `POST /api/prompt/optimize`、`POST /api/prompt/llm-test`；`_sanitize_config_for_ui()` 与 `/api/config` 对 `prompt_llm_api_key` 实施脱敏掩码保护。
  - `src/static/index.html`、`src/static/styles.css`、`src/static/app.js`：上线优化器按钮/选项面板/还原机制、Civitai Key 前置引导横幅、EasyCache 开关及 LLM 快捷配置抽屉。

### 3. MOSS-Image SFT 官方参数补齐、EasyCache 提速、切模型自动清负向词与轮询防假失败
- **大白话**：
  - **原版 MOSS SFT 提质提速**：补齐官方 `--scheduler discrete --flow-shift 5`，升级已弃用的 `--diffusion-fa`，并默认开启 `sd-server` 原生 **EasyCache DiT 特征缓存加速**（可在高级预热区手动开关），配合 `768×1024` 默认 3:4 画幅预计从实测 `~148s` 降至 `~55–85s`（卡片文案按实测诚实标注，绝不虚标速度）。
  - **切模型自动清理残留负向词**：从 SDXL 切到 MOSS / FLUX / Z-Image 时，若负向词框还是系统预设的 SDXL 防崩词，会自动清空并弹轻提示避免干扰构图（手写自定义负向词保留不强清）。
  - **修复部署期单次 30 秒内核超时误判失败**：拉取 8GB 级大模型期间若远端内核偶发 30 秒未回包，以前会立刻误报「部署失败」；现在改为自动黄色告警重试（单次超时放宽至 45 秒、连续 6 次无响应才判定断联），后台部署稳稳跑完不再假中断。
- **技术细节**：
  - `src/core/engine_sdcpp.py`：`build_sdcpp_cli_args()` 将 `--diffusion-fa` 替换为实机核验的 `--attn-type off,diffusion=flash`，并透传 `--scheduler`、`--flow-shift`、`--cache-mode`、`--cache-option`。
  - `src/core/runtime_manager.py`：`_launch_and_poll_remote_deploy()` 使用私有 `_RemoteDeployFailedError` 严格区分远端真失败与 `BridgeAdapterError`（`RuntimeError` 子类）瞬态轮询超时，放宽单次轮询至 `45s` 并引入 `max_consecutive_poll_errors = 6` 退避计数。
  - **验证**：新增 3 组 `v1.1.5` 专项单元测试（含轮询超时容错、PornMaster V3 门禁与参数、双轨优化器与脱敏 API），全量 **43/43** 单元测试通过（`2.07s`）。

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
