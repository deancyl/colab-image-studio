// Colab Image Studio — Beginner-friendly Stable Diffusion WebUI style frontend
(function () {
  const MAGIC_TAG_GROUPS = {
    "画质增强": [
      ["大师级超清", "masterpiece, best quality, ultra-detailed, sharp details"],
      ["电影级光影", "cinematic lighting, volumetric light, depth of field"],
      ["精致皮肤质感", "realistic skin texture, soft natural lighting, sharp focus"],
      ["清晰人像特写", "sharp focus, intricate eyes, detailed face"],
    ],
    "写实摄影": [
      ["35mm 胶片写真", "35mm film photography, kodak portra 400, natural grain"],
      ["棚拍时尚人像", "studio portrait photography, softbox lighting, 85mm lens, f/1.8"],
      ["日落逆光人像", "golden hour backlight, warm sunset glow, candid portrait"],
      ["赛博霓虹街拍", "cyberpunk neon rain street, wet reflections, night photography"],
    ],
    "二次元动漫": [
      ["日系精品插画", "anime style, vibrant colors, clean lineart, cel shading"],
      ["厚涂幻想风格", "semi-realistic anime, painterly shading, dramatic atmosphere"],
      ["柔光少女特写", "1girl, solo, soft pastel lighting, detailed hair, sparkling eyes"],
      ["水彩手绘质感", "watercolor illustration, delicate brush strokes, dreamy"],
    ],
    "构图与镜头": [
      ["全身像", "full body shot"],
      ["半身像", "upper body, cowboy shot"],
      ["低角度仰拍", "low angle shot, dynamic perspective"],
      ["景深虚化", "shallow depth of field, creamy bokeh background"],
    ],
    "成人自由标签": [
      ["成人女性写真", "adult woman, mature female, alluring pose, soft bedroom lighting"],
      ["优雅私房光影", "boudoir photography, warm ambient light, silk sheets, intimate atmosphere"],
      ["二次元成人美学", "adult character, nsfw, detailed anatomy, expressive face, dramatic lighting"],
      ["情调微醺表情", "blushing, parted lips, heavy breathing, glossy skin, sweat drops"],
    ],
  };

  const DEFAULT_NEG_PRESET =
    "lowres, bad anatomy, bad hands, text, error, missing fingers, extra digit, fewer digits, cropped, worst quality, low quality, normal quality, jpeg artifacts, signature, watermark, blurry";
  const DEFAULT_ZH_NEG_PRESET =
    "低画质，模糊，畸形，水印";
  const DEFAULT_MOSS_NEG_PRESET =
    "blurry, lowres, watermark, deformed";
  const LEGACY_ZH_NEG_PRESET =
    "低画质，模糊，噪点，塑料皮肤，肢体畸形，多余手指，缺指，水印，乱码文字，签名";

  const state = {
    config: {},
    scenarios: [],
    defaultScenarioId: "qwen-image-21-turbo-uncensored",
    freeGpus: ["T4"],
    proGpus: ["L4", "T4", "G4", "A100", "H100"],
    singleShapeGpus: ["G4", "H100", "L4"],
    accounts: [],
    selectedAccountsFree: null,
    selectedAccountsPro: null,
    llmSidecarStatus: { stage: "idle", ready: false, builder_available: false },
    selectedScenarioId: "qwen-image-21-turbo-uncensored",
    activeTab: "txt2img",
    editIntent: "",
    activeTagCat: "画质增强",
    initImageB64: null,
    initImageDataUrl: null,
    origInitImageB64: null,
    origInitImageDataUrl: null,
    pretintMaskB64: null,
    lastLogSeq: 0,
    logEntries: [],
    serverPid: null,
    bootBuildId: "",
    backendBuildId: "",
    frontendBuildId: "",
    loadedFrontendBuildId: "",
    lastStaleInfo: null,
    staleWarned: false,
    frontendStaleWarned: false,
    staleDismissedKey: "",
    runtimeStatus: {},
    gallery: [],
    currentBatch: [],
    currentStageItem: null,
    lastSeed: -1,
    maskPainter: null,
    zoomMaskPainter: null,
    inpaintRecStrength: null,
    qualityPreset: "balanced",
    loginFlowId: "",
    loginAuthUrl: "",
    driveAction: null,
    lastPromptBeforeOptimize: null,
    lastPromptBeforeGuardFix: null,
    dismissedGuardKeys: new Set(),
    guardShowAll: false,
    guardTimer: null,
    flowAutoEnhance: true,
    flowPreview: null,
    flowPreviewExpanded: false,
    flowPreviewTimer: null,
    flowPreviewSeq: 0,
  };

  const FLOW_QUICK_STARTERS = {
    "moss-image-sft-turbo": [
      ["女奥特曼激战怪兽", "女奥特曼被怪兽揍到翻白眼"],
      ["电影雨夜双人", "撑伞少女在雨夜霓虹街口回眸"],
      ["东方奇幻剑姬", "白发古装剑姬在竹林月色下拔剑"],
      ["暗黑机甲少女", "废土机械少女站在夕阳天台"],
    ],
    "qwen-image-21-turbo-uncensored": [
      ["写实窗边人像", "阳光洒在咖啡馆窗边的东方少女"],
      ["中文霓虹街景", "挂着「深夜食堂」招牌的雨夜小巷"],
      ["极简咖啡标志", "极简咖啡店logo"],
      ["改图换酒红裙", "把裙子改成酒红色"],
    ],
    "z-image-turbo": [
      ["霜华纪元海报", "霜华纪元电影海报"],
      ["极简咖啡Logo", "极简咖啡店logo"],
      ["霓虹中文招牌", "写着「星河夜行」的赛博街角海报"],
      ["国风茶饮包装", "极简东方乌龙茶礼盒封面"],
    ],
    "flux2-klein-photo": [
      ["东京雨夜黑猫", "赛博朋克黑猫在东京雨夜"],
      ["自然光街拍", "胶片街头抓拍风衣女孩过斑马线"],
      ["窗边静物摄影", "晨光下的手冲咖啡与旧书桌"],
      ["黄昏海边人像", "逆光海风吹起长发的写实少女"],
    ],
    "cyberrealistic-xl-nsfw": [
      ["胶片写实人像", "35mm胶片复古窗边女性肖像"],
      ["都市霓虹写真", "雨夜东京街头的成人女性街拍"],
      ["柔光棚拍人像", "极简棚拍暖光特写半身像"],
      ["海边日落写真", "金色夕阳下的海滩自然光人像"],
    ],
    "semireal-illustrious-25d": [
      ["2.5D 幻想巫女", "樱花树下的白衣巫女半身特写"],
      ["月下冷艳剑姬", "月夜屋顶持刀的黑长直少女"],
      ["赛博霓虹少女", "雨夜霓虹街角的银发机能少女"],
      ["魔法书房少女", "烛光书房中施法的精灵少女"],
    ],
    "illustrious-xl-uncensored": [
      ["清透学院少女", "夕阳教室窗边的日系少女微笑"],
      ["星空魔法使", "悬浮在星河中的蓝发魔法少女"],
      ["动态战斗立绘", "跃起挥剑的红瞳双马尾少女"],
      ["和风庭院少女", "锦鲤池边撑油纸伞的浴衣少女"],
    ],
    "rouwei-08-epsilon": [
      ["赛璐璐偶像舞台", "聚光灯下挥手的粉发偶像少女"],
      ["清透夏海少女", "蓝天白云下海边奔跑的少女"],
      ["和风庭院特写", "红枫下的狐耳巫女回眸"],
      ["废土机甲少女", "黄昏废墟中手持步枪的少女"],
    ],
    "noctq-v4-qwen-image-21": [
      ["暗调电影雨夜", "赛博朋克黑猫在东京雨夜"],
      ["霓虹巷弄独行", "雨衣少女在昏暗蓝调街巷驻足"],
      ["月光古堡人像", "烛光古堡长廊中的黑礼服女性"],
      ["暗黑战斗特写", "女战士在雷暴废墟中迎击巨兽"],
    ],
    "moss-image-sft": [
      ["2.5D 史诗战斗", "女奥特曼被怪兽揍到翻白眼"],
      ["古风山河剧场", "云海悬崖上舞剑的白衣女侠"],
      ["幻想巨兽对决", "银发女骑士在暴风雨中直面火龙"],
      ["电影感雨夜肖像", "霓虹车窗旁的少女侧脸特写"],
    ],
    "pornmaster-moss-turbo-v3": [
      ["暖光私房人像", "落地窗前暖光下的成人女性肖像"],
      ["都市夜景氛围", "高空公寓夜景边的长发女性"],
      ["落日海边写真", "夕阳余晖下的自然肤质半身像"],
      ["丝绸柔光特写", "暖黄台灯下眼神慵懒的成熟女性"],
    ],
  };

  const $ = (id) => document.getElementById(id);

  function toast(msg, level = "info", durationMs = 3400) {
    const box = $("toastContainer");
    if (!box) return;
    const item = document.createElement("div");
    item.className = `toast-item ${level}`;
    item.textContent = String(msg || "");
    box.appendChild(item);
    setTimeout(() => {
      item.classList.add("fade-out");
      setTimeout(() => item.remove(), 260);
    }, durationMs);
  }

  async function api(url, opts = {}) {
    const resp = await fetch(url, opts);
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) throw new Error(data.detail || data.error || `HTTP ${resp.status}`);
    return data;
  }

  function confirmModal(title, body) {
    return new Promise((resolve) => {
      const dlg = $("confirmDialog");
      $("confirmTitle").textContent = title;
      $("confirmBody").textContent = body;
      const cleanup = (val) => {
        $("confirmOk").onclick = null;
        $("confirmCancel").onclick = null;
        dlg.close();
        resolve(val);
      };
      $("confirmOk").onclick = () => cleanup(true);
      $("confirmCancel").onclick = () => cleanup(false);
      dlg.showModal();
      $("confirmCancel").focus();
    });
  }

  function getActiveRuntimeScenario() {
    const rt = state.runtimeStatus || {};
    if (rt.ready && rt.scenario_id) {
      return state.scenarios.find((s) => s.id === rt.scenario_id) || getSelectedScenario();
    }
    return getSelectedScenario();
  }

  function hideOptNoteBar() {
    const noteBar = $("optNoteBar");
    if (noteBar) noteBar.classList.add("hidden");
  }

  function alignDim32(val) {
    return Math.max(256, Math.min(2048, Math.round(val / 32) * 32));
  }

  // ==================== 提示词输入后主动防护（与 backend/prompt_guard.py 同源） ====================
  const STANDARD_RATIO_SIZES = {
    "1:1": [1024, 1024],
    "3:4": [896, 1152],
    "4:3": [1152, 896],
    "16:9": [1280, 768],
    "9:16": [768, 1280],
  };
  const INLINE_NEG_HEADER_RE = /^[ \t#*>\-\[\]【】]*(?:NEGATIVE[ \t]*PROMPT|NEGATIVE|负向提示词|负面提示词|反向提示词)[ \t]*[:：][ \t]*\r?\n?/im;
  const LEADING_PROMPT_HEADER_RE = /^[ \t\r\n#*>\-\[\]【】]*(?:POSITIVE[ \t]*PROMPT|PROMPT|正向提示词|正面提示词)[ \t]*[:：][ \t]*\r?\n?/i;
  const INLINE_NEGATED_ANATOMY_RE = /\b(?:no|without|avoid|free[ \t]+of|never)[ \t]+(?:(?:any|more)[ \t]+)?(?:extra|duplicated|malformed|deformed|missing|cropped|fused|mutated|bad|broken)[ \t]+(?:legs?|thighs?|arms?|limbs?|hands?|fingers?|digits?|feet|foot|toes?|anatomy)\b|(?:不要|避免|禁止|不能有|切忌|去除|无)\s*(?:多余|重复|三条|多出|畸形|残缺|错误|融合)(?:的)?(?:腿|大腿|手臂|胳膊|手|手指|脚|脚趾|肢体)/gi;
  const RATIO_CTX_SRC = "(?:vertical|horizontal|portrait|landscape|aspect[ \\t]*ratio|ratio|composition|framing|wallpaper|竖图|竖版|竖屏|横图|横屏|横版|宽屏|方图|壁纸|画幅|比例)";
  const RATIO_TOKEN_SRC = "(9[ \\t]*[:：][ \\t]*16|16[ \\t]*[:：][ \\t]*9|3[ \\t]*[:：][ \\t]*4|4[ \\t]*[:：][ \\t]*3|1[ \\t]*[:：][ \\t]*1)";
  const ASPECT_CTX_BEFORE_RE = new RegExp(`${RATIO_CTX_SRC}[^\\n.;；。]{0,24}(?<![\\d:])${RATIO_TOKEN_SRC}(?![\\d:])`, "i");
  const ASPECT_CTX_AFTER_RE = new RegExp(`(?<![\\d:])${RATIO_TOKEN_SRC}(?![\\d:])[^\\n.;；。]{0,24}${RATIO_CTX_SRC}`, "i");
  const COMPLEX_POSE_RE = /one[ \t]+leg[\s\S]{0,120}(?:other|second)|crossed[ \t]+legs?|legs?[ \t]+crossed|thigh[ \t]+slit|high[ \t]+slit|asymmetric[ \t]+slit|高开衩|开衩|交叉腿|翘二郎腿|叠腿|双腿交叉|两腿交叠/i;
  const LIMB_ANCHOR_RE = /strictly[ \t]+two[ \t]+legs|two[ \t]+legs[ \t]+(?:total|only|visible)|only[ \t]+two[ \t]+legs|严格保持两条腿|两条腿清晰分离|仅两条腿|恰好两条腿/i;
  const NSFW_INTENT_RE = /\b(?:nude|naked|topless|nsfw|explicit|exposed[ \t]+breasts|exposed[ \t]+pussy|nipples|uncensored)\b|赤裸|全裸|半裸|裸露|露胸|露点|无遮挡|明确成人.*裸/i;
  const ARMOR_PRIMING_RE = /(?:torn|ripped|shredded|battle[- ]damaged)[ \t]+(?:bodysuit|armor|suit|catsuit|uniform)|原本穿着的[^。.;；\n]{0,16}(?:战衣|紧身衣|装甲|制服)[^。.;；\n]{0,12}(?:撕裂|破损|剥落|划破)/i;
  const CONTRADICTORY_THUMB_RE = /拇指位于(?:正确)?内侧|大拇指朝内|thumbs?[ \t]+on[ \t]+the[ \t]+inside/i;
  const PALMS_FORWARD_RE = /掌心朝前|掌心面向镜头|双手张开|双臂向两侧|palms?[ \t]+(?:facing[ \t]+)?forward|arms?[ \t]+(?:wide[ \t]+)?outspread/i;
  const HANDS_SEPARATED_ANCHOR_RE = /arms?[ \t]+(?:wide[ \t]+)?apart|hands?[ \t]+separated|双手分离|双臂分开|双手分开/i;
  const SDXL_PORTRAIT_POSE_RE = /\b(?:kneeling|sitting|boudoir|bed|thighs|legs[ \t]+spread|spread[ \t]+legs|full[ \t]+body)\b|跪姿|坐在|私房|大腿|双腿分开/i;

  function stripInlinePromptSections(rawPrompt) {
    const raw = String(rawPrompt || "");
    const negMatch = INLINE_NEG_HEADER_RE.exec(raw);
    let positiveRaw = raw;
    let inlineNegText = "";
    const hasInlineNeg = Boolean(negMatch);
    if (negMatch) {
      positiveRaw = raw.slice(0, negMatch.index).replace(/\s+$/, "");
      inlineNegText = raw.slice(negMatch.index + negMatch[0].length).trim();
    }
    const leadMatch = LEADING_PROMPT_HEADER_RE.exec(positiveRaw);
    let cleanedPrompt = positiveRaw;
    let hasLeadingLabel = false;
    if (leadMatch) {
      hasLeadingLabel = true;
      cleanedPrompt = positiveRaw.slice(leadMatch[0].length).replace(/^[\r\n]+/, "");
    }
    return { positiveRaw, cleanedPrompt, hasInlineNeg, inlineNegText, hasLeadingLabel };
  }

  function removeNegatedAnatomyPhrases(rawPrompt) {
    const raw = String(rawPrompt || "");
    const matches = raw.match(INLINE_NEGATED_ANATOMY_RE) || [];
    if (!matches.length) return { cleaned: raw, matches: [] };
    const uniq = Array.from(new Set(matches.map((m) => m.trim()).filter(Boolean)));
    const cleaned = raw
      .replace(INLINE_NEGATED_ANATOMY_RE, "")
      .replace(/[ \t]*[,，、][ \t]*(?=[,，、.。;；\r\n]|$)/g, "")
      .replace(/[ \t]{2,}/g, " ")
      .replace(/\n{3,}/g, "\n\n")
      .trim();
    return { cleaned, matches: uniq };
  }

  function detectDeclaredAspectRatio(text) {
    const s = String(text || "");
    const m1 = ASPECT_CTX_BEFORE_RE.exec(s);
    const rawRatio = m1 ? m1[1] : ((ASPECT_CTX_AFTER_RE.exec(s) || [])[1] || "");
    if (!rawRatio) return null;
    const norm = rawRatio.replace(/[ \t]*[:：][ \t]*/g, ":");
    return STANDARD_RATIO_SIZES[norm] ? norm : null;
  }

  const HERO_IP_RE = /奥特曼|机甲|假面|骑士|战士|英雄|皮套|铠甲|装甲|特摄|超人|cosplay|\b(?:ultraman|kamen[ \t]+rider|mecha|superhero|knight|power[ \t]+ranger)\b/i;
  const HELMET_REQ_RE = /戴头盔|戴着头盔|金属头套|蒙面|全遮面|面具遮脸|头套遮脸|helmet[ \t]+on|full[ \t]+helmet|wearing[ \t]+a?[ \t]*helmet|masked/i;
  const FACE_LOCK_RE = /未戴[^。.;；\n]{0,10}头盔|不戴[^。.;；\n]{0,10}头盔|人类面容|精致[^。.;；\n]{0,8}面容|成年女性面容|露脸|\b(?:unmasked|no[ \t]+helmet|bare[ \t]+face|beautiful[ \t]+(?:human|female|adult)[ \t]+face|human[ \t]+face)\b/i;
  const DETAIL_MARKER_RE = /单幅|特写|全身|半身|俯拍|仰拍|光影|逆光|边缘光|伦勃朗|胶片|镜头|景深|虚化|85mm|35mm|50mm|\b(?:sunrise|sunset|dawn|dusk|golden[ \t]+hour|mist|fog|morning[ \t]+light|daylight|moonlight|bokeh|cinematic|lighting|lens|depth[ \t]+of[ \t]+field|close-up|full[ \t]+body|upper[ \t]+body|rim[ \t]+light|film[ \t]+grain|masterpiece|best[ \t]+quality|photorealistic|single[ \t]+illustration|no[ \t]+comic)\b/i;

  function inspectPromptSparsity(cleanPrompt, mode = "txt2img") {
    const clean = String(cleanPrompt || "").trim();
    const cjkCount = (clean.match(/[\u4e00-\u9fff]/g) || []).length;
    const enWords = (clean.match(/[A-Za-z0-9]+(?:'[A-Za-z]+)?/g) || []).length;
    const hasDetailMarkers = DETAIL_MARKER_RE.test(clean);
    const hasHeroIp = HERO_IP_RE.test(clean);
    const hasHelmetReq = HELMET_REQ_RE.test(clean);
    const hasFaceLock = FACE_LOCK_RE.test(clean);
    const isShortBare = Boolean(
      clean && mode === "txt2img" && (
        cjkCount >= 1
          ? (cjkCount <= 20 && enWords < 12) && (cjkCount <= 14 || !hasDetailMarkers)
          : (enWords >= 1 && enWords <= 6) && !hasDetailMarkers
      )
    );
    const hasBareIpPrior = Boolean(
      clean && mode === "txt2img" && hasHeroIp && !hasHelmetReq && !hasFaceLock && cjkCount < 60 && enWords < 45
    );
    return { isShortBare, hasBareIpPrior, cjkCount, enWords };
  }

  function getEffectiveCacheMode(sc) {
    const rt = state.runtimeStatus || {};
    if (!sc) return "";
    return String(
      rt.ready && rt.scenario_id === sc.id && rt.cache_mode !== undefined
        ? rt.cache_mode
        : (sc.cache_mode || "")
    ).toLowerCase();
  }

  function inspectPromptRisks(ctx) {
    const prompt = String((ctx && ctx.prompt) || "");
    const negVal = String((ctx && ctx.negativePrompt) || "");
    const sc = (ctx && ctx.scenario) || null;
    const width = Number((ctx && ctx.width) || 1024);
    const height = Number((ctx && ctx.height) || 1024);
    const cfgVal = Number(ctx && ctx.cfgScale != null ? ctx.cfgScale : 1.0);
    const mode = String((ctx && ctx.mode) || "txt2img");
    const hasInitImage = Boolean(ctx && ctx.hasInitImage);
    const effCache = ctx && ctx.cacheMode !== undefined ? String(ctx.cacheMode || "").toLowerCase() : getEffectiveCacheMode(sc);

    const sections = stripInlinePromptSections(prompt);
    const posBody = sections.cleanedPrompt;
    const issues = [];

    if (sections.hasInlineNeg) {
      const preview = sections.inlineNegText.length > 68
        ? `${sections.inlineNegText.slice(0, 68)}…`
        : sections.inlineNegText;
      issues.push({
        code: "inline_negative_block",
        severity: "high",
        title: "正向框混入了 NEGATIVE PROMPT 段落",
        message: `检测到正向提示词内联了 NEGATIVE PROMPT 负向段（${preview || "空段落"}）。自然语言模型会把畸变词当作正向语义激活，易引发多腿/多指/畸形！`,
        action: "strip_inline_negative",
        payload: { inlineNegText: sections.inlineNegText },
      });
    }

    if (sections.hasLeadingLabel) {
      issues.push({
        code: "leading_prompt_label",
        severity: "info",
        title: "开头含多余的 PROMPT: 标题前缀",
        message: "检测到首行包含 `PROMPT:` / `正向提示词：` 标题，建议剥离以减少无关词干扰。",
        action: "strip_leading_prompt",
        payload: {},
      });
    }

    const anatMatches = posBody.match(INLINE_NEGATED_ANATOMY_RE) || [];
    if (anatMatches.length) {
      const uniq = Array.from(new Set(anatMatches.map((m) => m.trim()).filter(Boolean)));
      issues.push({
        code: "inline_negated_anatomy",
        severity: "warn",
        title: "正向词含否定式畸变短语",
        message: `检测到「${uniq.slice(0, 3).join("、")}」，扩散模型对否定式解剖词容易产生反向激活，建议移除。`,
        action: "remove_negated_anatomy",
        payload: { matches: uniq },
      });
    }

    let suggestedSize = null;
    if (mode === "txt2img" || (["img2img", "inpaint", "edit"].includes(mode) && !hasInitImage)) {
      const declared = detectDeclaredAspectRatio(posBody);
      if (declared && width > 0 && height > 0) {
        const [tw, th] = STANDARD_RATIO_SIZES[declared];
        const targetAr = tw / th;
        const curAr = width / height;
        if (Math.abs(curAr - targetAr) / targetAr > 0.12) {
          suggestedSize = { ratio: declared, width: tw, height: th };
          issues.push({
            code: "aspect_ratio_mismatch",
            severity: "info",
            title: `提示词画幅 (${declared}) 与当前分辨率不符`,
            message: `提示词写了 ${declared} 构图，但当前画幅是 ${width}×${height}，纵向/横向空间压缩易影响全身与手脚比例。`,
            action: "apply_aspect_ratio",
            payload: suggestedSize,
          });
        }
      }
    }

    if (sc && sc.prompt_lang === "english_clip" && /[\u4e00-\u9fff]/.test(posBody)) {
      issues.push({
        code: "sdxl_cjk_prompt",
        severity: "warn",
        title: "SDXL 模型不识别中文提示词",
        message: `当前模型 [${sc.title || sc.id}] 仅识别英文标签，建议点击「一键优化提示词」转英文。`,
        action: "optimize_to_english",
        payload: {},
      });
    }

    const negMsg = getNegativeRiskMessage(sc, negVal, cfgVal, mode);
    if (negMsg) {
      const isMossHigh = Boolean(sc && sc.family === "moss" && cfgVal > 1.2 && mode !== "edit");
      const isSdxlCjkNeg = Boolean(sc && sc.prompt_lang === "english_clip" && /[\u4e00-\u9fff]/.test(negVal));
      issues.push({
        code: "negative_prompt_risk",
        severity: isMossHigh ? "high" : "warn",
        title: isMossHigh ? "MOSS 长负向词易导致画质崩坏" : (mode === "edit" ? "指令改图模式建议清空负向词" : "SDXL 不识别中文负向词"),
        message: negMsg,
        action: isSdxlCjkNeg ? "replace_sdxl_negative" : "clear_negative",
        payload: {},
      });
    }

    if (mode === "txt2img" && effCache === "easycache" && COMPLEX_POSE_RE.test(posBody) && !LIMB_ANCHOR_RE.test(posBody)) {
      const cjkCnt = (posBody.match(/[\u4e00-\u9fff]/g) || []).length;
      const isCjk = cjkCnt >= Math.max(6, Math.floor(posBody.length / 12));
      const anchorText = isCjk
        ? "严格保持两条腿与两条手臂，肢体自然清晰分离无多余融合畸变。"
        : "Strictly two legs and two arms visible, anatomically accurate limbs, clearly separated.";
      issues.push({
        code: "easycache_complex_pose",
        severity: "info",
        title: "EasyCache 下高遮挡姿势易出多肢",
        message: "当前开启了 EasyCache 跳步缓存，且提示词含高开衩/双腿交叠等强遮挡姿势，建议补充肢体数量锚定句。",
        action: "append_limb_anchor",
        payload: { anchorText },
      });
    }

    const effSampler = String((ctx && ctx.sampler) || (sc && sc.default_sampler) || "").trim().toLowerCase();
    const effSched = String((ctx && ctx.scheduler) || (sc && sc.default_scheduler) || "").trim().toLowerCase();
    const effClipSkip = Number(ctx && ctx.clipSkip != null ? ctx.clipSkip : (sc && sc.clip_skip != null ? sc.clip_skip : 1));
    const effSteps = ctx && ctx.steps != null ? Number(ctx.steps) : null;
    const defSampler = String((sc && sc.default_sampler) || "euler").trim().toLowerCase();
    const defSched = String((sc && sc.default_scheduler) || "").trim().toLowerCase();
    const defCfg = sc && sc.default_cfg != null ? Number(sc.default_cfg) : null;
    const defSteps = sc && sc.default_steps != null ? Number(sc.default_steps) : null;

    if (effSampler === "lcm") {
      issues.push({
        code: "incompatible_lcm_sampler",
        severity: "high",
        title: "LCM 采样器与当前模型不兼容",
        message: "当前内置模型均非 LCM 蒸馏权重，使用 LCM 采样器必然导致噪点或崩坏图！请一键恢复模型默认采样器。",
        action: "fix_param_preset",
        payload: { sampler: defSampler, scheduler: defSched },
      });
    }

    if (defCfg != null && defCfg <= 1.1 && cfgVal > 1.5) {
      issues.push({
        code: "turbo_cfg_overcook",
        severity: "high",
        title: `蒸馏极速模型 CFG 过高（${cfgVal.toFixed(1)}）会过曝崩坏`,
        message: `[${(sc && (sc.title || sc.id)) || "当前模型"}] 为低 CFG 蒸馏模型（推荐 ${defCfg.toFixed(1)}），CFG > 1.5 极易出现焦黑/高饱和过烤坏图！`,
        action: "fix_param_preset",
        payload: { cfg_scale: defCfg },
      });
    }

    if (sc && sc.prompt_lang === "english_clip" && cfgVal < 2.5) {
      const recCfg = defCfg != null ? defCfg : 4.5;
      issues.push({
        code: "sdxl_low_cfg",
        severity: "high",
        title: `SDXL CFG 过低（${cfgVal.toFixed(1)}）会发灰糊成一团`,
        message: `[${sc.title || sc.id || "SDXL"}] 需要更高提示词引导（推荐 ${recCfg.toFixed(1)}），低于 2.5 极易失焦模糊。`,
        action: "fix_param_preset",
        payload: { cfg_scale: recCfg },
      });
    }

    if (effSteps != null && Number.isFinite(effSteps) && defSteps != null) {
      const minS = sc && sc.recommended_min_steps != null
        ? Number(sc.recommended_min_steps)
        : (defSteps <= 12 ? defSteps : Math.max(18, Math.round(defSteps * 0.75)));
      const maxS = sc && sc.recommended_max_steps != null
        ? Number(sc.recommended_max_steps)
        : Math.min(45, Math.round(defSteps * 1.35));
      if (effSteps < minS || effSteps > maxS) {
        const dev = Math.max(minS - effSteps, effSteps - maxS);
        const sev = (sc && sc.default_sigmas) || dev >= 6 ? "high" : "warn";
        issues.push({
          code: "turbo_steps_out_of_range",
          severity: sev,
          title: `步数 ${effSteps} 超出当前模型安全区间（${minS}–${maxS}）`,
          message: `[${(sc && (sc.title || sc.id)) || "当前模型"}] 实测安全步数为 ${minS}–${maxS}（默认 ${defSteps}），过低不收敛、过高易过拟合畸变。`,
          action: "fix_param_preset",
          payload: { steps: defSteps },
        });
      }
    }

    if (width * height > 1474560) {
      const defW = (sc && sc.default_width) || 1024;
      const defH = (sc && sc.default_height) || 1024;
      issues.push({
        code: "extreme_resolution_risk",
        severity: "warn",
        title: `超高分辨率（${width}×${height}）易爆显存或重影多头`,
        message: "像素总量超过 1.47MP 在 T4 上易触发 OOM，且 SDXL 容易出现双头/连体重复构图，建议恢复模型推荐画幅。",
        action: "fix_param_preset",
        payload: { width: defW, height: defH },
      });
    }

    if (sc && sc.family === "sdxl" && sc.engine === "sd-cpp" && effSampler === "dpm++2m" && effSched === "karras" && effClipSkip === 1) {
      issues.push({
        code: "nan_white_image_combo",
        severity: "high",
        title: "高危参数组合会导致纯白 NaN 崩坏图",
        message: "实测 sd-cpp 下 SDXL 使用 DPM++ 2M + Karras + clip_skip=1 会数值溢出产出纯白坏图，建议一键切回 Euler a + Beta + clip_skip=2！",
        action: "fix_illustrious_nan_combo",
        payload: { sampler: "euler_a", scheduler: "beta", clipSkip: 2 },
      });
    }

    if (NSFW_INTENT_RE.test(posBody) && ARMOR_PRIMING_RE.test(posBody)) {
      issues.push({
        code: "nsfw_armor_priming",
        severity: "warn",
        title: "裸露意图混入「破损战衣」易锁死或出破洞畸变",
        message: "实测 Qwen2.1/MOSS 会把句首「原本穿着的战衣已撕裂」补全遮挡关键部位，Illustrious 易出现瑞士奶酪式椭圆形破洞；建议改为「裸肤前置」（仅保留手腕/脚踝护环）。",
        action: "hint_bare_first",
        payload: {},
      });
    }

    if (CONTRADICTORY_THUMB_RE.test(posBody) && PALMS_FORWARD_RE.test(posBody)) {
      issues.push({
        code: "contradictory_thumb_anchor",
        severity: "info",
        title: "手部拇指朝向描写存在解剖学矛盾",
        message: "双臂张开且掌心朝前时，拇指在解剖学上位于外侧桡侧；建议替换为「五指清晰分离、解剖结构正确」。",
        action: "fix_thumb_anchor",
        payload: {},
      });
    }

    if (mode === "txt2img" && sc && sc.family === "sdxl" && SDXL_PORTRAIT_POSE_RE.test(posBody) && !HANDS_SEPARATED_ANCHOR_RE.test(posBody)) {
      issues.push({
        code: "crossed_hands_risk",
        severity: "info",
        title: "SDXL 坐/跪姿建议追加「双手分离」防十指粘连",
        message: "实测 SDXL 在坐姿/跪姿私房场景易把双手交叉叠在裆前导致十指缠绕，建议追加「arms wide apart, hands separated」。",
        action: "append_hands_separated",
        payload: { anchorText: "arms wide apart, hands separated, five distinct fingers" },
      });
    }

    if (mode === "txt2img") {
      const sp = inspectPromptSparsity(posBody, mode);
      const flowOn = Boolean(state.flowAutoEnhance);
      if (sp.hasBareIpPrior) {
        issues.push({
          code: "bare_ip_prior_risk",
          severity: "warn",
          title: flowOn ? "检测到裸特摄/英雄短词（Flow 将自动锁脸防头套）" : "裸特摄/英雄短词易触发「灰头套/少年化」先验",
          message: flowOn
            ? "已开启 Flow 智能扩写，送模时会自动补全成年面容、物理受击与防放射线约束；也可点击立即扩写到输入框继续微调。"
            : "未锁脸且未要求戴头盔的短词在 Turbo CFG 1.0 下易退化成头套/漫画放射线/乱码。建议开启 Flow 智能扩写并生成，或一键扩写后微调。",
          action: "flow_expand_prompt",
          payload: { suggested_action: "enable_flow_enhance", reason: "bare_ip_prior" },
        });
      } else if (sp.isShortBare) {
        issues.push({
          code: "short_bare_prompt_risk",
          severity: "info",
          title: flowOn ? "短句已交给 Flow 智能扩写（保留原意）" : "超短裸句易出画面单薄或随机先验",
          message: flowOn
            ? "生成时将自动补全画风、构图、光影与防乱码约束（长句或改图模式不会乱改）；点击可立即预览或锁定到输入框。"
            : "仅十几个字在 Turbo 模型上容易随机飘先验。推荐开启 Flow 智能扩写，或一键扩写为完整提示词。",
          action: "flow_expand_prompt",
          payload: { suggested_action: "enable_flow_enhance", reason: "short_bare_prompt" },
        });
      }
    }

    const sevRank = { high: 0, warn: 1, info: 2 };
    const codeRank = {
      nan_white_image_combo: -1,
      incompatible_lcm_sampler: -1,
      turbo_cfg_overcook: 0,
      sdxl_low_cfg: 0,
      inline_negative_block: 0,
      turbo_steps_out_of_range: 1,
      negative_prompt_risk: 1,
      bare_ip_prior_risk: 18,
      sdxl_cjk_prompt: 20,
      nsfw_armor_priming: 21,
      inline_negated_anatomy: 22,
      extreme_resolution_risk: 25,
      aspect_ratio_mismatch: 30,
      short_bare_prompt_risk: 30,
      easycache_complex_pose: 31,
      crossed_hands_risk: 32,
      contradictory_thumb_anchor: 33,
      leading_prompt_label: 40,
    };
    issues.sort((a, b) => ((sevRank[a.severity] ?? 9) - (sevRank[b.severity] ?? 9)) || ((codeRank[a.code] ?? 99) - (codeRank[b.code] ?? 99)));
    return {
      issues,
      hasHighRisk: issues.some((it) => it.severity === "high"),
      hasInlineNeg: sections.hasInlineNeg,
      inlineNegText: sections.inlineNegText,
      strippedPrompt: sections.cleanedPrompt,
      hasLeadingLabel: sections.hasLeadingLabel,
      suggestedSize,
    };
  }

  function makeGuardDismissKey(issue, promptVal, negVal) {
    const src = issue.code === "negative_prompt_risk" ? String(negVal || "") : String(promptVal || "");
    const sig = `${src.length}:${src.slice(0, 24)}:${src.slice(-24)}`;
    return `${issue.code}:${sig}`;
  }

  function currentGuardContext() {
    const sc = getActiveRuntimeScenario();
    const promptEl = $("promptInput");
    const negEl = $("negPromptInput");
    return {
      prompt: promptEl ? promptEl.value : "",
      negativePrompt: negEl ? negEl.value : "",
      scenario: sc,
      width: parseInt(($("widthSlider") && $("widthSlider").value) || "1024", 10),
      height: parseInt(($("heightSlider") && $("heightSlider").value) || "1024", 10),
      cfgScale: parseFloat(($("cfgSlider") && $("cfgSlider").value) || (sc && sc.default_cfg != null ? sc.default_cfg : "1.0")),
      mode: state.activeTab || "txt2img",
      hasInitImage: Boolean(state.initImageB64),
      sampler: $("samplerSelect") ? $("samplerSelect").value : "",
      scheduler: $("schedulerSelect") ? $("schedulerSelect").value : "",
      clipSkip: sc && sc.clip_skip != null ? sc.clip_skip : 1,
      steps: $("stepsSlider") ? parseInt($("stepsSlider").value || "8", 10) : null,
    };
  }

  function captureGuardUndoSnapshot(label) {
    state.lastPromptBeforeGuardFix = {
      label: label || "已执行快捷修复",
      prompt: $("promptInput") ? $("promptInput").value : "",
      negative: $("negPromptInput") ? $("negPromptInput").value : "",
      width: parseInt(($("widthSlider") && $("widthSlider").value) || "1024", 10),
      height: parseInt(($("heightSlider") && $("heightSlider").value) || "1024", 10),
    };
  }

  function applyGuardAction(action, payload, { moveNeg = false, quiet = false } = {}) {
    const promptEl = $("promptInput");
    const negEl = $("negPromptInput");
    const sc = getActiveRuntimeScenario();
    if (!promptEl) return false;
    if (action === "optimize_to_english") {
      handleOptimizePrompt();
      return true;
    }
    if (action === "flow_expand_prompt") {
      const andGenerate = Boolean(payload && payload.andGenerate);
      const lockOnly = Boolean(payload && payload.lockOnly);
      if (andGenerate) {
        state.flowAutoEnhance = true;
        syncFlowToggleUI();
        persistFlowAutoEnhance(true);
        fetchFlowPreview().finally(() => handleGenerate());
        return true;
      }
      if (lockOnly || state.flowAutoEnhance) {
        state.flowAutoEnhance = true;
        syncFlowToggleUI();
        fetchFlowPreview().then(() => lockFlowPreviewToInput());
        return true;
      }
      state.flowAutoEnhance = true;
      syncFlowToggleUI();
      persistFlowAutoEnhance(true);
      state.flowPreviewExpanded = true;
      if ($("flowPreviewDrawer")) $("flowPreviewDrawer").classList.remove("hidden");
      fetchFlowPreview();
      if (!quiet) toast("已开启 ✨ Flow 智能扩写，已为你展开实际送模词预览。", "ok", 2800);
      return true;
    }
    if (action === "strip_inline_negative") {
      const sec = stripInlinePromptSections(promptEl.value);
      if (!sec.hasInlineNeg) return false;
      captureGuardUndoSnapshot(moveNeg ? "已将内联 NEGATIVE PROMPT 移入负向框" : "已剥离内联 NEGATIVE PROMPT 段落");
      promptEl.value = sec.cleanedPrompt;
      if (moveNeg && negEl && sec.inlineNegText) {
        negEl.value = sec.inlineNegText;
      }
      updateNegPromptLabel();
      renderPromptGuard();
      if (!quiet) toast(moveNeg ? "已拆出并移入负向提示词框（可撤销）。" : "已剥离内联 NEGATIVE PROMPT 段落（可撤销）。", "ok", 3200);
      return true;
    }
    if (action === "strip_leading_prompt") {
      const sec = stripInlinePromptSections(promptEl.value);
      if (!sec.hasLeadingLabel) return false;
      captureGuardUndoSnapshot("已剥离首行 PROMPT: 标题");
      promptEl.value = sec.cleanedPrompt;
      renderPromptGuard();
      if (!quiet) toast("已剥离首行 PROMPT: 前缀（可撤销）。", "ok", 2600);
      return true;
    }
    if (action === "remove_negated_anatomy") {
      const res = removeNegatedAnatomyPhrases(promptEl.value);
      if (!res.matches.length) return false;
      captureGuardUndoSnapshot(`已移除否定畸变词：${res.matches.slice(0, 2).join("、")}`);
      promptEl.value = res.cleaned;
      renderPromptGuard();
      if (!quiet) toast("已移除正向框中的否定式畸变短语（可撤销）。", "ok", 2800);
      return true;
    }
    if (action === "apply_aspect_ratio" && payload && payload.width && payload.height) {
      captureGuardUndoSnapshot(`已切换画幅为 ${payload.ratio} (${payload.width}×${payload.height})`);
      setSize(Number(payload.width), Number(payload.height));
      renderPromptGuard();
      if (!quiet) toast(`已切换至 ${payload.ratio}（${payload.width}×${payload.height}）。`, "ok", 2600);
      return true;
    }
    if (action === "expand_ahegao_safe" && payload && payload.needle && payload.replacement) {
      captureGuardUndoSnapshot("已展开「阿黑颜」为具体五官描写（防涂黑）");
      promptEl.value = String(promptEl.value || "").replaceAll(String(payload.needle), String(payload.replacement));
      renderPromptGuard();
      if (!quiet) toast("已展开「阿黑颜」为具体五官描写，避免全身涂黑（可撤销）。", "ok", 3200);
      return true;
    }
    if (action === "append_limb_anchor" && payload && payload.anchorText) {
      const cur = promptEl.value.trim();
      if (!cur || LIMB_ANCHOR_RE.test(cur)) return false;
      captureGuardUndoSnapshot("已补充防多肢数量锚定句");
      promptEl.value = `${cur}\n${payload.anchorText}`;
      renderPromptGuard();
      if (!quiet) toast("已在末尾补充防多肢锚定句（可撤销）。", "ok", 2800);
      return true;
    }
    if (action === "clear_negative" && negEl) {
      if (!negEl.value.trim()) return false;
      captureGuardUndoSnapshot("已清空高风险负向词");
      negEl.value = "";
      updateNegPromptLabel();
      renderPromptGuard();
      if (!quiet) toast("已清空负向提示词（可撤销）。", "ok", 2600);
      return true;
    }
    if (action === "fix_illustrious_nan_combo") {
      if ($("samplerSelect")) $("samplerSelect").value = (payload && payload.sampler) || "euler_a";
      if ($("schedulerSelect")) $("schedulerSelect").value = (payload && payload.scheduler) || "beta";
      renderPromptGuard();
      if (!quiet) toast("已切回 Illustrious 实测稳定组合（Euler a + Beta）。", "ok", 2800);
      return true;
    }
    if (action === "fix_param_preset" && payload) {
      if (payload.sampler != null && $("samplerSelect")) $("samplerSelect").value = String(payload.sampler);
      if (payload.scheduler != null && $("schedulerSelect")) $("schedulerSelect").value = String(payload.scheduler);
      if (payload.cfg_scale != null && $("cfgSlider")) {
        $("cfgSlider").value = String(payload.cfg_scale);
        if ($("cfgVal")) $("cfgVal").textContent = Number(payload.cfg_scale).toFixed(1);
      }
      if (payload.steps != null && $("stepsSlider")) {
        $("stepsSlider").value = String(payload.steps);
        if ($("stepsVal")) $("stepsVal").textContent = String(payload.steps);
      }
      if (payload.width != null && payload.height != null) {
        setSize(Number(payload.width), Number(payload.height));
      }
      updateParamSummary();
      updateNegPromptLabel();
      renderPromptGuard();
      if (!quiet) toast("已一键恢复当前模型安全预设参数。", "ok", 2800);
      return true;
    }
    if (action === "fix_thumb_anchor") {
      const next = promptEl.value
        .replace(/拇指位于(?:正确)?内侧|大拇指朝内/gi, "解剖结构正确、五指清晰分离")
        .replace(/thumbs?[ \t]+on[ \t]+the[ \t]+inside/gi, "anatomically correct thumbs");
      if (next === promptEl.value) return false;
      captureGuardUndoSnapshot("已修正矛盾的拇指朝向描写");
      promptEl.value = next;
      renderPromptGuard();
      if (!quiet) toast("已修正拇指朝向表述（可撤销）。", "ok", 2600);
      return true;
    }
    if (action === "append_hands_separated" && payload && payload.anchorText) {
      const cur = promptEl.value.trim();
      if (!cur || HANDS_SEPARATED_ANCHOR_RE.test(cur)) return false;
      captureGuardUndoSnapshot("已补充双手分离防粘连锚点");
      promptEl.value = `${cur}, ${payload.anchorText}`;
      renderPromptGuard();
      if (!quiet) toast("已补充「双手分离」锚点（可撤销）。", "ok", 2600);
      return true;
    }
    if (action === "hint_bare_first") {
      if (!quiet) toast("提示：建议直接描述目标裸露肌肤与手腕/脚踝配饰，避免先写「原本穿着战衣已被撕裂」。", "info", 4200);
      return false;
    }
    if (action === "replace_sdxl_negative" && negEl) {
      captureGuardUndoSnapshot("已替换为 SDXL 英文防崩词");
      negEl.value = (sc && sc.default_negative) || DEFAULT_NEG_PRESET;
      updateNegPromptLabel();
      renderPromptGuard();
      if (!quiet) toast("已替换为英文通用防崩词（可撤销）。", "ok", 2600);
      return true;
    }
    return false;
  }

  function restoreGuardUndoSnapshot() {
    const snap = state.lastPromptBeforeGuardFix;
    if (!snap) return;
    if ($("promptInput")) $("promptInput").value = snap.prompt;
    if ($("negPromptInput")) $("negPromptInput").value = snap.negative;
    setSize(snap.width, snap.height);
    state.lastPromptBeforeGuardFix = null;
    updateNegPromptLabel();
    renderPromptGuard();
    toast("已撤销刚才的防护修复。", "info", 2200);
  }

  function renderPromptGuard() {
    const bar = $("promptGuardBar");
    if (!bar) return null;
    const ctx = currentGuardContext();
    const report = inspectPromptRisks(ctx);
    const activeIssues = report.issues.filter(
      (it) => !state.dismissedGuardKeys.has(makeGuardDismissKey(it, ctx.prompt, ctx.negativePrompt))
    );
    bar.innerHTML = "";
    if (!activeIssues.length && !state.lastPromptBeforeGuardFix) {
      bar.classList.add("hidden");
      return { ...report, activeIssues };
    }
    bar.classList.remove("hidden");

    if (state.lastPromptBeforeGuardFix) {
      const undoRow = document.createElement("div");
      undoRow.className = "guard-item sev-undo";
      const msg = document.createElement("span");
      msg.className = "guard-item-body";
      msg.textContent = `✓ ${state.lastPromptBeforeGuardFix.label}`;
      const acts = document.createElement("div");
      acts.className = "guard-item-actions";
      const undoBtn = document.createElement("button");
      undoBtn.type = "button";
      undoBtn.className = "btn xs warn";
      undoBtn.textContent = "↩ 撤销修复";
      undoBtn.onclick = () => restoreGuardUndoSnapshot();
      const closeBtn = document.createElement("button");
      closeBtn.type = "button";
      closeBtn.className = "btn xs ghost";
      closeBtn.textContent = "×";
      closeBtn.onclick = () => { state.lastPromptBeforeGuardFix = null; renderPromptGuard(); };
      acts.appendChild(undoBtn);
      acts.appendChild(closeBtn);
      undoRow.appendChild(msg);
      undoRow.appendChild(acts);
      bar.appendChild(undoRow);
    }

    const visible = state.guardShowAll ? activeIssues : activeIssues.slice(0, 2);
    visible.forEach((it) => {
      const row = document.createElement("div");
      row.className = `guard-item sev-${it.severity}`;
      const body = document.createElement("div");
      body.className = "guard-item-body";
      const title = document.createElement("span");
      title.className = "guard-item-title";
      title.textContent = it.title;
      const msg = document.createElement("span");
      msg.className = "guard-item-msg";
      msg.textContent = it.message;
      body.appendChild(title);
      body.appendChild(msg);

      const acts = document.createElement("div");
      acts.className = "guard-item-actions";
      const sc = ctx.scenario;
      const isSdxl = Boolean(sc && sc.prompt_lang === "english_clip");
      const labelMap = {
        strip_inline_negative: isSdxl ? "一键剥离" : "一键剥离（推荐）",
        strip_leading_prompt: "剥离前缀",
        remove_negated_anatomy: "一键移除",
        apply_aspect_ratio: it.payload && it.payload.ratio ? `切至 ${it.payload.ratio}` : "切画幅",
        append_limb_anchor: "补防多肢句",
        expand_ahegao_safe: "一键展开防涂黑",
        optimize_to_english: "一键转英文",
        clear_negative: "一键清空",
        replace_sdxl_negative: "换英文防崩词",
        fix_illustrious_nan_combo: "切回 Euler a + Beta",
        fix_param_preset: "恢复安全预设",
        fix_thumb_anchor: "修正表述",
        append_hands_separated: "补双手分离",
        hint_bare_first: "查看建议",
        flow_expand_prompt: state.flowAutoEnhance ? "立即扩写到输入框" : "开启 Flow 扩写并生成",
      };
      const fixBtn = document.createElement("button");
      fixBtn.type = "button";
      fixBtn.className = `btn xs ${it.severity === "high" || (it.action === "flow_expand_prompt" && !state.flowAutoEnhance) ? "primary" : "ghost"}`;
      fixBtn.textContent = labelMap[it.action] || "一键修复";
      fixBtn.onclick = () => {
        if (it.action === "flow_expand_prompt") {
          applyGuardAction(it.action, state.flowAutoEnhance ? { lockOnly: true } : { andGenerate: true });
        } else {
          applyGuardAction(it.action, it.payload);
        }
      };
      acts.appendChild(fixBtn);

      if (it.action === "flow_expand_prompt" && !state.flowAutoEnhance) {
        const expandOnlyBtn = document.createElement("button");
        expandOnlyBtn.type = "button";
        expandOnlyBtn.className = "btn xs ghost";
        expandOnlyBtn.textContent = "一键扩写";
        expandOnlyBtn.onclick = () => applyGuardAction("flow_expand_prompt", { lockOnly: true });
        acts.appendChild(expandOnlyBtn);
      }

      if (it.action === "strip_inline_negative" && isSdxl && it.payload && it.payload.inlineNegText) {
        const moveBtn = document.createElement("button");
        moveBtn.type = "button";
        moveBtn.className = "btn xs primary";
        moveBtn.textContent = "移入负向框";
        moveBtn.onclick = () => applyGuardAction(it.action, it.payload, { moveNeg: true });
        acts.appendChild(moveBtn);
      }

      const dismissBtn = document.createElement("button");
      dismissBtn.type = "button";
      dismissBtn.className = "btn xs ghost";
      dismissBtn.textContent = "忽略";
      dismissBtn.onclick = () => {
        state.dismissedGuardKeys.add(makeGuardDismissKey(it, ctx.prompt, ctx.negativePrompt));
        renderPromptGuard();
      };
      acts.appendChild(dismissBtn);

      row.appendChild(body);
      row.appendChild(acts);
      bar.appendChild(row);
    });

    if (activeIssues.length > 2) {
      const moreBtn = document.createElement("button");
      moreBtn.type = "button";
      moreBtn.className = "btn xs ghost guard-more-btn";
      moreBtn.textContent = state.guardShowAll ? "收起次要建议" : `+${activeIssues.length - 2} 条次要建议`;
      moreBtn.onclick = () => { state.guardShowAll = !state.guardShowAll; renderPromptGuard(); };
      bar.appendChild(moreBtn);
    }
    return { ...report, activeIssues };
  }

  function schedulePromptGuard(delayMs = 120) {
    if (state.guardTimer) clearTimeout(state.guardTimer);
    if (delayMs <= 0) {
      state.guardTimer = null;
      return renderPromptGuard();
    }
    state.guardTimer = setTimeout(() => {
      state.guardTimer = null;
      renderPromptGuard();
    }, delayMs);
    return null;
  }

  function promptGuardConfirmHighRisk(highIssues) {
    const dlg = $("promptGuardModal");
    const listEl = $("promptGuardModalList");
    const btnFix = $("btnGuardFixAndRun");
    const btnProceed = $("btnGuardProceed");
    const btnCancel = $("btnGuardCancel");
    if (!dlg || !listEl || !btnFix || !btnProceed || !btnCancel || typeof dlg.showModal !== "function") {
      return Promise.resolve("proceed");
    }
    listEl.innerHTML = "";
    highIssues.forEach((it) => {
      const li = document.createElement("li");
      const strong = document.createElement("strong");
      strong.textContent = `${it.title}：`;
      li.appendChild(strong);
      li.appendChild(document.createTextNode(it.message));
      listEl.appendChild(li);
    });
    return new Promise((resolve) => {
      let settled = false;
      const done = (choice) => {
        if (settled) return;
        settled = true;
        dlg.removeEventListener("cancel", onCancel);
        if (typeof dlg.close === "function") dlg.close();
        resolve(choice);
      };
      const onCancel = (e) => { if (e && typeof e.preventDefault === "function") e.preventDefault(); done("cancel"); };
      btnFix.onclick = () => done("fix");
      btnProceed.onclick = () => done("proceed");
      btnCancel.onclick = () => done("cancel");
      dlg.addEventListener("cancel", onCancel);
      dlg.showModal();
      if (typeof btnFix.focus === "function") btnFix.focus();
    });
  }

  function getNegativeRiskMessage(sc, negVal, cfgVal, mode) {
    const trimmed = String(negVal || "").trim();
    if (!trimmed) return "";
    const cjkCount = (trimmed.match(/[\u4e00-\u9fff]/g) || []).length;
    const partCount = trimmed.split(/[,，、;；\n]+/).filter((x) => x.trim()).length;
    if (mode === "edit") {
      return "指令改图模式下填写了负向词，可能压制改图执行度，建议清空留白。";
    }
    if (sc && sc.family === "moss" && cfgVal > 1.2) {
      const cjkLong = (cjkCount >= 6 && partCount >= 3) || cjkCount >= 10;
      const enLong = trimmed.length > 60 || partCount >= 6;
      if (cjkLong || enLong) {
        const rt = state.runtimeStatus || {};
        const effCacheMode = String(
          rt.ready && rt.scenario_id === sc.id && rt.cache_mode !== undefined
            ? rt.cache_mode
            : (sc.cache_mode || "")
        ).toLowerCase();
        const cacheNote = effCacheMode === "easycache" ? "叠加 EasyCache " : "";
        const kindLabel = cjkLong ? `较长中文负向词（${trimmed.length}字）` : `较长负向词（${trimmed.length}字符）`;
        return `⚠️ 风险：[${sc.title}] 当前携带${kindLabel}，${cacheNote}易出现灰白粉状噪点崩坏，强烈建议清空留白！`;
      }
    }
    if (sc && sc.prompt_lang === "english_clip" && cjkCount > 0) {
      return `提示：当前 SDXL 模型 [${sc.title}] 不识别中文负向词，建议改为英文标签或点「一键优化提示词」自动替换。`;
    }
    return "";
  }

  function updateNegPromptLabel() {
    const negLbl = $("negPromptLabel");
    const negEl = $("negPromptInput");
    const fillBtn = $("btnFillNegPreset");
    if (!negLbl) return;
    const sc = getActiveRuntimeScenario();
    const curCfg = Number($("cfgSlider") ? $("cfgSlider").value : (sc && sc.default_cfg != null ? sc.default_cfg : 1.0));
    const curNeg = negEl ? negEl.value.trim() : "";
    const isEdit = state.activeTab === "edit";
    const rt = state.runtimeStatus || {};
    const usingOnlineDiff = Boolean(rt.ready && rt.scenario_id && rt.scenario_id !== state.selectedScenarioId && sc);
    const scopeTag = usingOnlineDiff ? `（按在线 ${sc.title}）` : "";
    const riskMsg = getNegativeRiskMessage(sc, curNeg, curCfg, state.activeTab);
    negLbl.classList.toggle("is-warn-label", Boolean(riskMsg));

    if (isEdit) {
      negLbl.textContent = riskMsg || `负向提示词（指令改图模式下建议留空）${scopeTag}`;
      if (negEl) negEl.placeholder = "指令改图模式建议留空，避免压制改图执行度...";
      if (fillBtn) fillBtn.textContent = curNeg ? "清空残留负向词" : "留空最稳";
    } else if (sc && sc.prompt_lang === "bilingual_llm" && curCfg <= 1.2) {
      negLbl.textContent = `负向提示词（当前 CFG ≤ 1.2 下会忽略负向词，无需填写）${scopeTag}`;
      if (negEl) negEl.placeholder = "当前 CFG ≤ 1.2，模型会忽略负向词，建议留空...";
      if (fillBtn) fillBtn.textContent = curNeg ? "清空残留负向词" : "无需填写";
    } else if (sc && sc.family === "moss") {
      const rt = state.runtimeStatus || {};
      const effCacheMode = String(
        rt.ready && rt.scenario_id === sc.id && rt.cache_mode !== undefined
          ? rt.cache_mode
          : (sc.cache_mode || "")
      ).toLowerCase();
      const cacheWarn = effCacheMode === "easycache" ? "叠加 EasyCache " : "";
      negLbl.textContent = riskMsg || `负向提示词（MOSS 实测留空最稳！长负向词易导致画质崩坏）${scopeTag}`;
      if (negEl) negEl.placeholder = `MOSS 实测留空最稳（长负向词${cacheWarn}易出灰白噪点崩坏）...`;
      if (fillBtn) fillBtn.textContent = curNeg ? "一键清空（最稳）" : "慎填精简 4 词";
    } else if (sc && sc.prompt_lang === "bilingual_llm") {
      negLbl.textContent = riskMsg || `负向提示词（建议留空或仅填 3–4 个精简词）${scopeTag}`;
      if (negEl) negEl.placeholder = "建议留空；如需填写仅建议 3–4 个精简词，如：低画质，模糊，畸形，水印";
      if (fillBtn) fillBtn.textContent = curNeg ? "清空负向词" : "填入精简 4 词";
    } else {
      const hasCjk = /[\u4e00-\u9fff]/.test(curNeg);
      negLbl.textContent = riskMsg || `负向提示词 (不想出现的元素 · SDXL 仅识别英文)${scopeTag}`;
      if (negEl) negEl.placeholder = "lowres, bad anatomy, bad hands, watermark, blurry...";
      if (fillBtn) fillBtn.textContent = hasCjk ? "替换为英文防崩词" : "一键填入通用防崩词";
    }
  }

  function getRecommendedInpaintStrength(sc) {
    const sid = String((sc && sc.id) || "").toLowerCase();
    const isStruct = state.editIntent === "local_detail";
    const isRecolor = state.editIntent === "recolor";
    if (isStruct) {
      if (sid === "qwen-image-21-turbo-uncensored" || sid === "noctq-v4-qwen-image-21") return 0.85;
      if (sid === "moss-image-sft-turbo") return 0.55;
      if (sid === "semireal-illustrious-25d") return 0.60;
      if (sid === "illustrious-xl-uncensored" || sid === "rouwei-08-epsilon" || sid === "cyberrealistic-xl-nsfw") return 0.62;
    }
    if (isRecolor) {
      if (sid === "qwen-image-21-turbo-uncensored" || sid === "noctq-v4-qwen-image-21" || sid === "moss-image-sft" || sid === "moss-image-edit") return 0.52;
      if (sid === "cyberrealistic-xl-nsfw") return 0.48;
      return 0.50;
    }
    if (sid === "cyberrealistic-xl-nsfw") return 0.48;
    if (sid === "moss-image-sft-turbo") return 0.50;
    if (sid === "semireal-illustrious-25d") return 0.60;
    if (sid === "illustrious-xl-uncensored") return 0.55;
    if (sid === "moss-image-sft") return 0.55;
    if (sid === "qwen-image-21-turbo-uncensored") return 0.52;
    return 0.50;
  }

  function renderEditIntentPills() {
    document.querySelectorAll("#editIntentPills .intent-pill").forEach((b) => {
      b.classList.toggle("active", b.dataset.intent === state.editIntent);
    });
  }

  async function applyEditIntent(intentId, { switchMode = true } = {}) {
    const intent = String(intentId || "").trim();
    state.editIntent = intent;
    renderEditIntentPills();
    const hintBar = $("editIntentHintBar");
    const hintTxt = $("editIntentHintText");
    const switchBtn = $("btnIntentSwitchModel");
    if (!intent) {
      if (hintBar) hintBar.classList.add("hidden");
      return;
    }
    const sc = getActiveRuntimeScenario();
    const sid = (sc && sc.id) || state.selectedScenarioId;
    let route = null;
    try {
      const res = await api(`/api/edit/intent-route?intent=${encodeURIComponent(intent)}&scenario_id=${encodeURIComponent(sid)}`);
      route = res && res.route ? res.route : null;
    } catch (_err) {
      route = null;
    }
    if (!route) {
      const fallbackMode = intent === "keep_pose" ? "edit" : (intent === "change_pose" ? "img2img" : "inpaint");
      const fallbackStr = intent === "change_pose" ? 0.82 : (intent === "recolor" ? 0.50 : 0.62);
      route = { mode: fallbackMode, strength: fallbackStr, model_fit: "ok", hint: "", warning: "", recommended_scenarios: [] };
    }
    if (switchMode && route.mode && route.mode !== state.activeTab) {
      switchTab(route.mode, { preserveIntent: true });
    }
    if (typeof route.strength === "number" && $("strengthSlider")) {
      $("strengthSlider").value = String(route.strength);
      if ($("strengthVal")) $("strengthVal").textContent = Number(route.strength).toFixed(2);
    }
    if (hintBar && hintTxt) {
      hintBar.classList.remove("hidden");
      hintBar.classList.toggle("is-warn", route.model_fit === "warn");
      hintTxt.textContent = route.warning || route.hint || "";
      if (switchBtn) {
        const recId = Array.isArray(route.recommended_scenarios) && route.recommended_scenarios[0];
        const recSc = recId ? state.scenarios.find((s) => s.id === recId) : null;
        if (route.model_fit === "warn" && recSc && recSc.id !== sid) {
          switchBtn.classList.remove("hidden");
          switchBtn.textContent = `切换 ${recSc.title}`;
          switchBtn.onclick = () => {
            selectScenario(recSc.id, true);
            applyEditIntent(intent, { switchMode: true });
            toast(`已切换到推荐模型 [${recSc.title}]（请按需在云端算力页重新部署）。`, "ok", 3600);
          };
        } else {
          switchBtn.classList.add("hidden");
        }
      }
    }
    if (intent === "local_detail" && state.maskPainter && typeof state.maskPainter.setTool === "function") {
      setMaskToolUI("ellipse");
    }
    if (intent === "recolor" && $("pretintDetails")) {
      $("pretintDetails").open = true;
    }
    updateInpaintHintBar();
  }

  function setMaskToolUI(tool) {
    const active = state.maskPainter && typeof state.maskPainter.setTool === "function"
      ? state.maskPainter.setTool(tool)
      : "brush";
    const map = { brush: "btnMaskToolBrush", ellipse: "btnMaskToolEllipse", rect: "btnMaskToolRect" };
    Object.entries(map).forEach(([k, id]) => {
      const btn = $(id);
      if (!btn) return;
      btn.classList.toggle("primary", k === active);
      btn.classList.toggle("ghost", k !== active);
    });
  }

  function updateInpaintHintBar() {
    const bar = $("inpaintHintBar");
    const txt = $("inpaintHintText");
    const btnStr = $("btnApplyInpaintStrength");
    const btnEdit = $("btnInpaintSwitchEdit");
    if (!bar || !txt) return;
    if (state.activeTab !== "inpaint") {
      bar.classList.add("hidden");
      return;
    }
    const sc = getActiveRuntimeScenario();
    const recStr = getRecommendedInpaintStrength(sc);
    state.inpaintRecStrength = recStr;
    const canEdit = Boolean(sc && sc.capabilities && sc.capabilities.edit);
    const sid = String((sc && sc.id) || "");
    bar.classList.remove("hidden");
    if (canEdit) {
      txt.textContent = `💡 当前 [${sc.title}] 支持免蒙版「指令改图」，改形态/姿势/衣物更稳不易错位；若坚持涂抹重绘，推荐幅度 ${recStr.toFixed(2)}。`;
      if (btnEdit) btnEdit.classList.remove("hidden");
    } else if (sid === "moss-image-sft-turbo") {
      txt.textContent = `💡 MOSS Turbo 为蒸馏模型（CFG 1.0），高幅度易出接缝或重复五官：推荐幅度 ${recStr.toFixed(2)}，提示词请说明保留周边物体不变；大改形态建议切到「指令改图」。`;
      if (btnEdit) btnEdit.classList.remove("hidden");
    } else {
      txt.textContent = `💡 当前 [${sc ? sc.title : "模型"}] 局部重绘推荐幅度 ${recStr.toFixed(2)}（已默认开启局部裁切 + 羽化融合，防接缝与错位）。`;
      if (btnEdit) btnEdit.classList.toggle("hidden", false);
    }
    if (btnStr) {
      btnStr.classList.remove("hidden");
      btnStr.textContent = `设为推荐幅度 (${recStr.toFixed(2)})`;
    }
  }

  function updateEditCompatibilityBanner() {
    const banner = $("editCompatBanner");
    const textEl = $("editCompatText");
    const switchBtn = $("btnSwitchEditModel");
    if (!banner || !textEl) return;
    if (state.activeTab !== "edit") {
      banner.classList.add("hidden");
      updateInpaintHintBar();
      return;
    }
    updateInpaintHintBar();
    const selSc = getSelectedScenario();
    const rt = state.runtimeStatus || {};
    const rtSc = rt.ready && rt.scenario_id ? state.scenarios.find((s) => s.id === rt.scenario_id) : null;
    const selCanEdit = Boolean(selSc && selSc.capabilities && selSc.capabilities.edit);
    const rtCanEdit = rtSc ? Boolean(rtSc.capabilities && rtSc.capabilities.edit) : selCanEdit;

    if (rtSc && !rtCanEdit) {
      banner.classList.remove("hidden");
      textEl.textContent = `当前在线模型 [${rtSc.title}] 只会画新图，不支持一句话改图。只想给衣服/物品换色？请去上方「局部重绘」点一键换色；想改姿势/表情/背景？请一键切换到 Qwen-Image-2.1 Turbo。`;
      if (switchBtn) switchBtn.classList.remove("hidden");
    } else if (!selCanEdit) {
      banner.classList.remove("hidden");
      textEl.textContent = `当前选中模型 [${selSc ? selSc.title : state.selectedScenarioId}] 不支持一句话改图。只想换色请去「局部重绘」点一键换色；想改内容建议切换至「Qwen-Image-2.1 Turbo」（T4 实测 ~49s/张）。`;
      if (switchBtn) switchBtn.classList.remove("hidden");
    } else if (rtSc && selSc && rtSc.id !== selSc.id) {
      banner.classList.remove("hidden");
      textEl.textContent = `注意：你当前选中了 [${selSc.title}]，但云端仍在运行 [${rtSc.title}]；如需用新模型改图，请到「云端算力与模型」页重新部署。`;
      if (switchBtn) switchBtn.classList.add("hidden");
    } else {
      banner.classList.add("hidden");
    }
  }

  function getStaleDismissKey(info) {
    const bId = (info && (info.disk_backend_build_id || info.backend_build_id)) || "";
    const fId = (info && (info.disk_frontend_build_id || info.frontend_build_id)) || "";
    const legacyId = (!bId && !fId && info && info.build_id) ? info.build_id : "";
    return `cis_stale_dismissed:${bId || legacyId}:${fId}`;
  }

  function isStaleDismissed(info) {
    const key = getStaleDismissKey(info);
    if (state.staleDismissedKey === key) return true;
    try {
      return window.sessionStorage.getItem(key) === "1";
    } catch (_e) {
      return false;
    }
  }

  function applyStaleBannerState(info) {
    const bn = $("buildStaleBanner");
    const txt = $("buildStaleText");
    const btnRefresh = $("btnRefreshStale");
    const btnRestart = $("btnRestartFromStale");
    if (!bn || !info) return;
    if (info.disk_frontend_build_id && !state.loadedFrontendBuildId) {
      state.loadedFrontendBuildId = info.disk_frontend_build_id;
    }
    state.lastStaleInfo = info;
    if (isStaleDismissed(info)) {
      bn.classList.add("hidden");
      return;
    }
    const backendStale = Boolean(info.backend_stale ?? info.build_stale);
    const frontendStale = info.disk_frontend_build_id && state.loadedFrontendBuildId
      ? info.disk_frontend_build_id !== state.loadedFrontendBuildId
      : Boolean(info.frontend_stale);
    if (backendStale) {
      bn.classList.remove("hidden");
      if (txt) {
        txt.textContent = "检测到后台 Python 代码已更新，当前服务仍在运行旧版本。请从右下角托盘「安全退出并释放全部 GPU」或「仅退出本地（保留 Free 热机，Pro 必止费）」后重开桌面快捷方式。";
      }
      if (btnRefresh) btnRefresh.classList.add("hidden");
      if (btnRestart) btnRestart.classList.remove("hidden");
      if (!state.staleWarned) {
        state.staleWarned = true;
        toast("检测到后台 Python 代码已更新！请从右下角托盘「安全退出并释放全部 GPU」后重开桌面快捷方式。", "error", 12000);
      }
    } else if (frontendStale) {
      bn.classList.remove("hidden");
      if (txt) {
        txt.textContent = "检测到界面文件（HTML/JS/CSS）已更新，无需释放云端 GPU，直接刷新页面即可生效。";
      }
      if (btnRefresh) btnRefresh.classList.remove("hidden");
      if (btnRestart) btnRestart.classList.add("hidden");
      if (!state.frontendStaleWarned) {
        state.frontendStaleWarned = true;
        toast("界面已更新，刷新页面即可生效（无需释放 GPU）。", "info", 8000);
      }
    } else {
      bn.classList.add("hidden");
    }
  }

  // ==================== 导航标签切换 ====================
  function switchTab(tab, opts = {}) {
    const preserveIntent = Boolean(opts && opts.preserveIntent);
    state.activeTab = tab;
    if (!preserveIntent && state.editIntent) {
      state.editIntent = "";
      renderEditIntentPills();
      if ($("editIntentHintBar")) $("editIntentHintBar").classList.add("hidden");
    }
    document.querySelectorAll("#mainNav .nav-tab").forEach((b) => {
      b.classList.toggle("active", b.dataset.tab === tab);
    });
    const isCreate = ["txt2img", "img2img", "inpaint", "edit"].includes(tab);
    $("viewCreate").classList.toggle("hidden", !isCreate);
    $("viewGallery").classList.toggle("hidden", tab !== "gallery");
    $("viewCompute").classList.toggle("hidden", tab !== "compute");
    hideOptNoteBar();

    const drawer = $("logDrawer");
    if (drawer) {
      const targetHost = tab === "compute" ? $("computeLogHost") : (isCreate ? $("createLogHost") : null);
      if (targetHost && drawer.parentElement !== targetHost) {
        targetHost.appendChild(drawer);
      }
    }

    if (isCreate) {
      const needImg = tab !== "txt2img";
      $("imgInputCard").classList.toggle("hidden", !needImg);
      $("maskCanvasWrap").classList.toggle("hidden", tab !== "inpaint");
      $("initImgPreview").classList.toggle("hidden", tab === "inpaint" || !state.initImageDataUrl);
      $("dropPlaceholder").classList.toggle("hidden", Boolean(state.initImageDataUrl));
      $("strengthRow").classList.toggle("hidden", tab === "edit");
      const keepBar = $("keepClauseBar");
      if (keepBar) keepBar.classList.toggle("hidden", tab === "txt2img");
      const effSc = getActiveRuntimeScenario();
      const editModelName = effSc && effSc.capabilities && effSc.capabilities.edit
        ? effSc.title
        : "Qwen-Image-2.1 Turbo / NoctQ V4";
      const titles = {
        img2img: "参考底图（图生图）",
        inpaint: "底图与局部涂抹蒙版（局部重绘）",
        edit: `待修改原图（指令改图 · 推荐 ${editModelName}）`,
      };
      if (titles[tab]) $("imgInputTitle").textContent = titles[tab];
      const phMap = {
        inpaint: "拖入、选择或直接 Ctrl+V 粘贴图片 → 想换颜色直接点下面「一键换色」，想局部重画就用画笔涂白",
        edit: "拖入、选择或直接 Ctrl+V 粘贴图片，用中文直接说想怎么改（如“把裙子改成酒红色，背景换成夜晚雨街”）",
        img2img: "拖入、选择或直接 Ctrl+V 粘贴参考图，调低「重绘幅度」保留原构图，调高则更自由发挥",
      };
      if (phMap[tab] && $("dropPlaceholder")) $("dropPlaceholder").textContent = phMap[tab];
      if (tab === "inpaint" && state.initImageDataUrl && state.maskPainter && !state.maskPainter.hasImage) {
        state.maskPainter.loadDataUrl(state.initImageDataUrl);
      }
      if (tab === "edit") {
        const negEl = $("negPromptInput");
        if (negEl && negEl.value.trim() && isKnownPresetNegative(negEl.value)) {
          negEl.value = "";
          toast("进入指令改图模式，已自动清空残留的预设负向词。", "info", 2800);
        }
      }
      updateEditCompatibilityBanner();
      updateNegPromptLabel();
      syncFlowToggleUI();
      scheduleFlowPreview(120);
      renderPromptGuard();
    } else if (tab === "gallery") {
      refreshGalleryStats();
    }
  }

  // ==================== 小白快捷标签面板 ====================
  function getMagicTagIncompatReason(cat, sc) {
    if (!sc) return "";
    if (cat === "二次元动漫" && sc.id === "cyberrealistic-xl-nsfw") {
      return `当前 [${sc.title}] 为欧美真人写实模型（负向词含 anime/cartoon），加入二次元标签会冲突出坏图；请切到 MommyMia 2.5D 或 Illustrious XL。`;
    }
    if (cat === "成人自由标签" && sc.uncensored === false) {
      return `当前 [${sc.title}] 为非 NSFW 模型，请切到 Qwen-Image-2.1 Turbo 或 MommyMia 2.5D。`;
    }
    return "";
  }

  function renderMagicTags() {
    const cats = $("tagCatTabs");
    const chips = $("tagChips");
    if (!cats || !chips) return;
    const sc = getActiveRuntimeScenario();
    cats.innerHTML = "";
    Object.keys(MAGIC_TAG_GROUPS).forEach((cat) => {
      const incompat = getMagicTagIncompatReason(cat, sc);
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "tag-cat-btn" + (cat === state.activeTagCat ? " active" : "") + (incompat ? " is-incompat" : "");
      btn.textContent = incompat ? `${cat} ⚠` : cat;
      if (incompat) {
        btn.title = incompat;
        btn.style.opacity = "0.55";
      }
      btn.onclick = () => {
        state.activeTagCat = cat;
        renderMagicTags();
      };
      cats.appendChild(btn);
    });
    chips.innerHTML = "";
    const curIncompat = getMagicTagIncompatReason(state.activeTagCat, sc);
    (MAGIC_TAG_GROUPS[state.activeTagCat] || []).forEach(([label, text]) => {
      const chip = document.createElement("button");
      chip.type = "button";
      chip.className = "tag-chip" + (curIncompat ? " is-incompat" : "");
      chip.title = curIncompat || text;
      chip.textContent = `+ ${label}`;
      if (curIncompat) chip.style.opacity = "0.5";
      chip.onclick = () => {
        if (curIncompat) {
          toast(curIncompat, "warn", 4600);
          return;
        }
        const cur = $("promptInput").value.trim();
        if (cur && cur.toLowerCase().includes(text.toLowerCase())) {
          toast(`已包含「${label}」，无需重复追加。`, "info", 2200);
          return;
        }
        $("promptInput").value = cur ? `${cur}, ${text}` : text;
        schedulePromptGuard(0);
      };
      chips.appendChild(chip);
    });
  }

  // ==================== 模型场景与显存核算 ====================
  function getSelectedScenario() {
    return state.scenarios.find((s) => s.id === state.selectedScenarioId) || state.scenarios[0];
  }

  function updateParamSummary() {
    const el = $("paramSummaryText");
    if (!el) return;
    const w = $("widthSlider").value;
    const h = $("heightSlider").value;
    const steps = $("stepsSlider").value;
    const cfg = Number($("cfgSlider").value || 1).toFixed(1);
    const sc = getSelectedScenario();
    const cacheEnabled = !$("enableDitCacheCheck") || $("enableDitCacheCheck").checked;
    const speedTag = cacheEnabled && sc && String(sc.cache_mode || "").toLowerCase() === "spectrum"
      ? " · 已开Spectrum提速"
      : "";
    el.textContent = `（${w}×${h} · ${steps}步 · CFG ${cfg}${speedTag}）`;
  }

  function applyQualityPreset(presetKey, opts = {}) {
    state.qualityPreset = presetKey || "balanced";
    document.querySelectorAll("#qualityPresets .ratio-btn[data-quality]").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.quality === state.qualityPreset);
    });
    const sc = opts && opts.userTriggered ? getActiveRuntimeScenario() : getSelectedScenario();
    if (!sc) return;
    const baseSteps = Number(sc.default_steps || 12);
    const minS = sc.recommended_min_steps != null
      ? Number(sc.recommended_min_steps)
      : (baseSteps <= 12 ? baseSteps : Math.max(18, Math.round(baseSteps * 0.75)));
    const maxS = sc.recommended_max_steps != null
      ? Number(sc.recommended_max_steps)
      : Math.min(45, Math.round(baseSteps * 1.35));
    let steps = Math.max(minS, Math.min(maxS, baseSteps));
    if (state.qualityPreset === "fast") {
      steps = Math.max(minS, Math.min(baseSteps, Math.round(baseSteps * 0.78)));
    } else if (state.qualityPreset === "hd") {
      steps = Math.min(maxS, Math.max(baseSteps, Math.round(baseSteps * 1.30)));
    }
    $("stepsSlider").value = steps;
    $("stepsVal").textContent = String(steps);
    $("cfgSlider").value = sc.default_cfg;
    $("cfgVal").textContent = Number(sc.default_cfg).toFixed(1);
    updateParamSummary();
    updateNegPromptLabel();
    renderPromptGuard();
    if (opts && opts.userTriggered && minS === maxS && state.qualityPreset !== "balanced") {
      toast(`当前模型 [${sc.title}] 使用官方锁定 ${baseSteps} 步最优表，已保持 ${baseSteps} 步防出崩坏图。`, "info", 3600);
    }
  }

  function isKnownPresetNegative(val) {
    const trimmed = String(val || "").trim();
    if (!trimmed) return true;
    if (trimmed === DEFAULT_NEG_PRESET.trim()) return true;
    if (trimmed === DEFAULT_ZH_NEG_PRESET.trim()) return true;
    if (trimmed === DEFAULT_MOSS_NEG_PRESET.trim()) return true;
    if (trimmed === LEGACY_ZH_NEG_PRESET.trim()) return true;
    return state.scenarios.some((s) => s && s.default_negative && String(s.default_negative).trim() === trimmed);
  }

  function updateCivitaiGuideBanner() {
    const banner = $("civitaiGuideBanner");
    if (!banner) return;
    const sc = getSelectedScenario();
    const hasCustomSrc = Boolean($("customModelSource") && $("customModelSource").value.trim());
    const hasKey = Boolean(state.config.has_civitai_api_key) || Boolean($("civitaiKeyInput") && $("civitaiKeyInput").value.trim());
    const needWarn = Boolean(sc && sc.requires_civitai_key && !hasCustomSrc && !hasKey);
    banner.classList.toggle("hidden", !needWarn);
  }

  function updateScenarioMetaUI(sc) {
    if (!sc) return;
    const badgesEl = $("activeScenarioBadges");
    if (badgesEl) {
      badgesEl.innerHTML = "";
      (sc.badges || []).forEach((b) => {
        const sp = document.createElement("span");
        sp.className = "badge" + (b.includes("无审查") ? " uncensored" : "");
        sp.textContent = b;
        badgesEl.appendChild(sp);
      });
    }
    const langLbl = $("promptLangLabel");
    const promptEl = $("promptInput");
    if (langLbl && promptEl) {
      if (sc.prompt_lang === "english_clip") {
        langLbl.textContent = "正向提示词（⚠️ 当前 SDXL 仅识别英文 / Danbooru 标签，可点「🪄 一键优化」中译英加权）";
        promptEl.placeholder = "可输中文后点「🪄 一键优化」，或直接输入英文标签：masterpiece, best quality, 1girl, (ahegao:1.2)...";
      } else {
        langLbl.textContent = "正向提示词（✅ 原生支持中英文超长自然语言，短句建议点「🪄 一键优化」补全单幅与姿势）";
        promptEl.placeholder = "直接写中文想法即可；短句建议点右上角「🪄 一键优化提示词」自动补全单幅构图、画风与手脚姿势...";
      }
    }
    updateNegPromptLabel();
    updateCivitaiGuideBanner();
    updateEditCompatibilityBanner();
    populateCuratedLoras(state.curatedLoras || []);
    renderMagicTags();
    renderFlowQuickStarters(sc);
    syncFlowToggleUI();
    scheduleFlowPreview(120);
    if (state.editIntent && ["img2img", "inpaint", "edit"].includes(state.activeTab)) {
      applyEditIntent(state.editIntent, { switchMode: false });
    }
    renderPromptGuard();
  }

  function applyScenarioDefaults(sc, opts = {}) {
    const silent = Boolean(opts && opts.silent);
    if (!sc) return;
    setSize(sc.default_width, sc.default_height);
    $("samplerSelect").value = sc.default_sampler;
    if ($("schedulerSelect")) $("schedulerSelect").value = sc.default_scheduler || "";
    applyQualityPreset(state.qualityPreset);
    const negEl = $("negPromptInput");
    if (negEl) {
      const curNeg = negEl.value.trim();
      if (state.activeTab === "edit") {
        if (curNeg && isKnownPresetNegative(curNeg)) {
          negEl.value = "";
          toast("指令改图模式下已自动清空残留的预设负向词。", "info", 3000);
        }
      } else if (sc.default_negative) {
        if (!curNeg || isKnownPresetNegative(curNeg)) {
          negEl.value = sc.default_negative;
        }
      } else if (curNeg && isKnownPresetNegative(curNeg)) {
        negEl.value = "";
        toast(`已自动清空残留的预设负向词，以适配 [${sc.title}]。`, "info", 3200);
      }
    }
    updateScenarioMetaUI(sc);
    const lockEl = $("lockStepsHint");
    if (lockEl) lockEl.textContent = sc.lock_steps_hint ? `💡 ${sc.lock_steps_hint}` : "";
    if (sc.lock_steps_hint && !silent) {
      toast(`💡 ${sc.lock_steps_hint}`, "info", 4500);
    }
  }

  function selectScenario(id, applyDefaults = true) {
    state.selectedScenarioId = id;
    $("quickScenarioSelect").value = id;
    hideOptNoteBar();
    renderScenarioCards();
    const sc = getSelectedScenario();
    if (applyDefaults) applyScenarioDefaults(sc);
    else updateScenarioMetaUI(sc);
    if (sc && sc.model_spec && sc.model_spec.mode !== "checkpoint" && state.warmupMode === "diffusers_zero_build") {
      setWarmupMode("release_first", true);
      toast(`已自动切换为「极速预编译（方案 1）」以运行 GGUF 场景 [${sc.title}]。`, "info", 3800);
    }
    refreshVramAssessment();
    updateInpaintHintBar();
  }

  const PRIMARY_SCENARIO_ORDER = [
    "qwen-image-21-turbo-uncensored",
    "moss-image-sft-turbo",
    "semireal-illustrious-25d",
    "illustrious-xl-uncensored",
    "z-image-turbo",
    "cyberrealistic-xl-nsfw",
  ];

  function splitScenariosByTier() {
    const primary = [];
    const legacy = [];
    state.scenarios.forEach((sc) => {
      if (sc.tier === "retired") {
        if (sc.id === state.selectedScenarioId) legacy.push(sc);
        return;
      }
      if (sc.tier === "legacy") legacy.push(sc);
      else primary.push(sc);
    });
    primary.sort((a, b) => {
      const ia = PRIMARY_SCENARIO_ORDER.indexOf(a.id);
      const ib = PRIMARY_SCENARIO_ORDER.indexOf(b.id);
      return (ia === -1 ? 999 : ia) - (ib === -1 ? 999 : ib);
    });
    return { primary, legacy };
  }

  function renderScenarioSelectors() {
    const sel = $("quickScenarioSelect");
    sel.innerHTML = "";
    const { primary, legacy } = splitScenariosByTier();
    const appendGroup = (label, list) => {
      if (!list.length) return;
      const og = document.createElement("optgroup");
      og.label = label;
      list.forEach((sc) => {
        const opt = document.createElement("option");
        opt.value = sc.id;
        opt.textContent = `${sc.title}${sc.recommended ? " ★" : ""}`;
        opt.title = sc.subtitle || "";
        og.appendChild(opt);
      });
      sel.appendChild(og);
    };
    appendGroup(`主力推荐 (${primary.length})`, primary);
    appendGroup(`更多 / 旧版兼容 (${legacy.length})`, legacy);
    sel.value = state.selectedScenarioId;
    renderScenarioCards();
  }

  function createScenarioCard(sc) {
    const card = document.createElement("div");
    card.className = "scenario-card" + (sc.id === state.selectedScenarioId ? " active" : "");
    card.onclick = () => selectScenario(sc.id, true);

    const title = document.createElement("div");
    title.className = "scenario-title";
    title.textContent = sc.title + (sc.recommended ? " ★" : "");

    const sub = document.createElement("div");
    sub.className = "scenario-sub";
    sub.textContent = sc.subtitle;

    const badges = document.createElement("div");
    badges.className = "badge-row";
    (sc.badges || []).forEach((b) => {
      const sp = document.createElement("span");
      sp.className = "badge" + (b.includes("无审查") ? " uncensored" : "");
      sp.textContent = b;
      badges.appendChild(sp);
    });
    const hasEditBadge = (sc.badges || []).some((b) => String(b).includes("非指令改图"));
    if (sc.capabilities && sc.capabilities.edit === false && !hasEditBadge) {
      const noEdit = document.createElement("span");
      noEdit.className = "badge warn-cap";
      const img2imgOk = sc.capabilities.img2img === true || sc.capabilities.inpaint === true;
      noEdit.textContent = img2imgOk ? "不支持指令改图（支持图生图/重绘）" : "不支持改图";
      badges.appendChild(noEdit);
    }
    if (sc.prompt_lang === "english_clip") {
      const enOnly = document.createElement("span");
      enOnly.className = "badge warn-cap";
      enOnly.textContent = "仅英文(Flow可译)";
      badges.appendChild(enOnly);
    }

    const eta = document.createElement("div");
    eta.className = "scenario-eta";
    const etaText = String(sc.t4_eta_text || "").trim();
    eta.textContent = /GiB/i.test(etaText) ? etaText : `${etaText} · 预计 ${sc.estimated_vram_gib} GiB`;

    card.append(title, sub, badges, eta);
    if (sc.lock_steps_hint) {
      const boundary = document.createElement("div");
      boundary.className = "scenario-boundary";
      boundary.textContent = `边界：${sc.lock_steps_hint}`;
      card.appendChild(boundary);
    }
    return card;
  }

  function renderScenarioCards() {
    const grid = $("scenarioGrid");
    const moreGrid = $("moreScenarioGrid");
    const moreDrawer = $("moreScenariosDrawer");
    const moreSummary = $("moreScenariosSummary");
    grid.innerHTML = "";
    moreGrid.innerHTML = "";
    const { primary, legacy } = splitScenariosByTier();
    primary.forEach((sc) => grid.appendChild(createScenarioCard(sc)));
    legacy.forEach((sc) => moreGrid.appendChild(createScenarioCard(sc)));
    moreSummary.textContent = `更多 / 旧版兼容模型 (${legacy.length})`;
    moreDrawer.style.display = legacy.length ? "" : "none";
    if (legacy.some((sc) => sc.id === state.selectedScenarioId)) {
      moreDrawer.open = true;
    }
  }

  function syncHighMemOption() {
    const gpu = $("gpuSelect").value;
    const chk = $("highMemCheck");
    const wrap = $("highMemWrap");
    if (state.singleShapeGpus.includes(gpu)) {
      chk.checked = false;
      chk.disabled = true;
      wrap.title = `${gpu} 自带固定高内存，无需额外勾选`;
    } else {
      chk.disabled = false;
      wrap.title = "为 T4/A100 开启 High-RAM";
    }
  }

  function populateGpus() {
    const mode = $("modeSelect").value;
    const list = mode === "pro" ? state.proGpus : state.freeGpus;
    const sel = $("gpuSelect");
    const prev = sel.value;
    sel.innerHTML = "";
    list.forEach((g) => {
      const opt = document.createElement("option");
      opt.value = g;
      opt.textContent = g;
      sel.appendChild(opt);
    });
    if (list.includes(prev)) sel.value = prev;
    syncHighMemOption();
    refreshVramAssessment();
  }

  async function refreshVramAssessment() {
    const sc = getSelectedScenario();
    if (!sc) return;
    const gpu = $("gpuSelect").value || "T4";
    try {
      const res = await api(`/api/vram-assess?estimated_gib=${encodeURIComponent(sc.estimated_vram_gib)}&gpu=${encodeURIComponent(gpu)}`);
      const a = res.assessment;
      const policy = ($("offloadPolicySelect") && $("offloadPolicySelect").value) || "auto";
      let modeText = a.offload_label || (a.recommended_offload ? "CPU 卸载（省显存）" : "全显存驻留（高速）");
      if (policy === "gpu") modeText = "强制全显存驻留（高速）";
      else if (policy === "cpu_offload") modeText = "强制 CPU 卸载（省显存）";
      $("vramHint").textContent = `硬件预算核算：${gpu} 净可用 ${a.usable_gib} GiB · 峰值预算 ${a.estimated_gib} GiB（含推理缓存）· ${a.label} · ${modeText}`;
    } catch (_e) {
      $("vramHint").textContent = `预计占用 ${sc.estimated_vram_gib} GiB`;
    }
  }

  // ==================== 尺寸与滑块联动 ====================
  function setSize(w, h) {
    $("widthSlider").value = w;
    $("heightSlider").value = h;
    $("widthVal").textContent = String(w);
    $("heightVal").textContent = String(h);
    document.querySelectorAll("#ratioPills .ratio-btn[data-w]").forEach((btn) => {
      const bw = parseInt(btn.dataset.w, 10);
      const bh = parseInt(btn.dataset.h, 10);
      btn.classList.toggle("active", bw === w && bh === h);
    });
    updateParamSummary();
    renderPromptGuard();
  }

  function setPretintUiState(active, statusText) {
    if ($("btnRestoreOrigImg")) $("btnRestoreOrigImg").classList.toggle("hidden", !active);
    const bar = $("pretintStatusBar");
    if (!bar) return;
    if (active && statusText) {
      bar.textContent = statusText;
      bar.classList.remove("hidden");
    } else {
      bar.textContent = "";
      bar.classList.add("hidden");
    }
  }

  // ==================== 底图加载与一键流转 ====================
  async function loadInitImageFromDataUrl(dataUrl) {
    state.initImageDataUrl = dataUrl;
    state.origInitImageDataUrl = dataUrl;
    state.lastUploadDataUrl = dataUrl;
    const b64 = dataUrl.split(",")[1] || null;
    state.initImageB64 = b64;
    state.origInitImageB64 = b64;
    state.pretintMaskB64 = null;
    setPretintUiState(false, "");
    $("initImgPreview").src = dataUrl;
    $("dropPlaceholder").classList.add("hidden");
    $("initImgPreview").classList.toggle("hidden", state.activeTab === "inpaint");
    if (["edit", "img2img", "inpaint"].includes(state.activeTab)) {
      const probeImg = new Image();
      probeImg.onload = () => {
        if (probeImg.naturalWidth > 0 && probeImg.naturalHeight > 0) {
          const maxSide = 1024;
          const scale = Math.min(1, maxSide / Math.max(probeImg.naturalWidth, probeImg.naturalHeight));
          setSize(alignDim32(probeImg.naturalWidth * scale), alignDim32(probeImg.naturalHeight * scale));
        }
      };
      probeImg.src = dataUrl;
    }
    if (state.maskPainter) {
      await state.maskPainter.loadDataUrl(dataUrl);
    }
  }

  async function loadInitImageFromUrl(url) {
    const resp = await fetch(url);
    const blob = await resp.blob();
    return new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = async () => {
        await loadInitImageFromDataUrl(String(reader.result || ""));
        resolve();
      };
      reader.onerror = reject;
      reader.readAsDataURL(blob);
    });
  }

  async function sendImageToTab(url, targetTab, parentId = "") {
    state.parentItemId = parentId || (state.currentStageItem && state.currentStageItem.url === url ? state.currentStageItem.id : "");
    switchTab(targetTab);
    await loadInitImageFromUrl(url);
  }

  // ==================== 右侧实时大图舞台 ====================
  function showStageItem(item) {
    state.currentStageItem = item;
    if (!item) return;
    state.lastSeed = item.seed ?? -1;
    $("stageEmpty").classList.add("hidden");
    $("stageLoading").classList.add("hidden");
    const img = $("stageMainImg");
    img.src = item.url;
    img.classList.remove("hidden");

    $("btnSendImg2Img").disabled = false;
    $("btnSendInpaint").disabled = false;
    $("btnSendEdit").disabled = false;
    if ($("btnPosterOverlay")) $("btnPosterOverlay").disabled = false;
    $("btnCopyMeta").disabled = false;
    const dl = $("btnDownloadImg");
    dl.href = item.url;
    dl.download = `${item.id}.png`;
    dl.classList.remove("hidden");

    const actualTxt = item.actual_steps != null ? ` (实跑${item.actual_steps})` : "";
    const cacheTag = String(item.cache_mode || "").toLowerCase() === "spectrum" ? "Spectrum复用" : "EC跳过";
    const ecTxt = item.easycache_skipped ? ` | ${cacheTag}:${item.easycache_skipped}` : "";
    const mismatchWarn = (item.actual_steps != null && ["txt2img", "img2img", "inpaint", "edit"].includes(item.mode) && Number(item.actual_steps) !== Number(item.steps))
      ? ` ⚠️ 步数失配！` : "";
    const negStr = String(item.negative_prompt || "").trim();
    const negTxt = negStr ? ` | 负向词(${negStr.length}字): ${negStr.slice(0, 36)}${negStr.length > 36 ? "…" : ""}` : "";
    const isFlowEnhanced = Boolean(item.flow_enhanced);
    const displayPrompt = isFlowEnhanced ? (item.raw_prompt || item.prompt || "(空)") : (item.prompt || "(空)");
    const metaEl = $("stageMeta");
    metaEl.innerHTML = "";
    const row = document.createElement("div");
    row.className = "stage-meta-row";
    if (isFlowEnhanced) {
      const badge = document.createElement("span");
      badge.className = "flow-mini-badge";
      badge.textContent = "✨ Flow 扩写";
      row.appendChild(badge);
    }
    const metaTxt = document.createElement("span");
    metaTxt.textContent =
      `尺寸: ${item.width}×${item.height} | 耗时: ${item.elapsed_sec}s | Seed: ${item.seed} | Steps: ${item.steps}${actualTxt}${ecTxt}${mismatchWarn} | CFG: ${item.cfg_scale}${negTxt} | ${isFlowEnhanced ? "原句" : "提示词"}: ${displayPrompt}`;
    row.appendChild(metaTxt);
    metaEl.appendChild(row);
    if (isFlowEnhanced && item.prompt && item.prompt !== item.raw_prompt) {
      const det = document.createElement("details");
      det.className = "stage-actual-details";
      const sum = document.createElement("summary");
      const notesTxt = Array.isArray(item.flow_notes) && item.flow_notes.length ? ` · ${item.flow_notes.join(" / ")}` : "";
      sum.textContent = `展开实际送模提示词${notesTxt}`;
      const box = document.createElement("div");
      box.className = "stage-actual-box";
      box.textContent = item.prompt;
      const actRow = document.createElement("div");
      actRow.className = "inline-actions mt-8";
      const cpBtn = document.createElement("button");
      cpBtn.type = "button";
      cpBtn.className = "btn xs ghost";
      cpBtn.textContent = "复制实际送模词";
      cpBtn.onclick = () => {
        navigator.clipboard.writeText(item.prompt || "");
        toast("已复制实际送模提示词。", "ok", 2000);
      };
      const fillRawBtn = document.createElement("button");
      fillRawBtn.type = "button";
      fillRawBtn.className = "btn xs ghost";
      fillRawBtn.textContent = "回填原句微调";
      fillRawBtn.onclick = () => {
        $("promptInput").value = item.raw_prompt || item.prompt || "";
        renderPromptGuard();
        scheduleFlowPreview(80);
        toast("已回填原始短句。", "ok", 2000);
      };
      const fillActBtn = document.createElement("button");
      fillActBtn.type = "button";
      fillActBtn.className = "btn xs ghost";
      fillActBtn.textContent = "回填扩写词精修";
      fillActBtn.onclick = () => {
        $("promptInput").value = item.prompt || "";
        renderPromptGuard();
        scheduleFlowPreview(80);
        toast("已回填扩写词，可继续精修。", "ok", 2000);
      };
      actRow.append(cpBtn, fillRawBtn, fillActBtn);
      det.append(sum, box, actRow);
      metaEl.appendChild(det);
    }
    const cmpBtn = $("btnCompareBeforeAfter");
    if (cmpBtn) {
      const parentRec = item.parent_id ? state.gallery.find((g) => g.id === item.parent_id) : null;
      const hasBefore = Boolean((parentRec && parentRec.url) || state.lastUploadDataUrl);
      if (hasBefore && (item.parent_id || ["img2img", "inpaint", "edit"].includes(item.mode))) {
        cmpBtn.classList.remove("hidden");
      } else {
        cmpBtn.classList.add("hidden");
      }
    }

    document.querySelectorAll("#batchStrip .batch-thumb").forEach((el) => {
      el.classList.toggle("active", el.dataset.id === item.id);
    });
  }

  function renderBatchStrip(items) {
    state.currentBatch = items || [];
    const strip = $("batchStrip");
    strip.innerHTML = "";
    if (state.currentBatch.length <= 1) {
      strip.classList.add("hidden");
      return;
    }
    strip.classList.remove("hidden");
    state.currentBatch.forEach((it) => {
      const thumb = document.createElement("img");
      thumb.className = "batch-thumb";
      thumb.src = it.url;
      thumb.dataset.id = it.id;
      thumb.onclick = () => showStageItem(it);
      strip.appendChild(thumb);
    });
  }

  // ==================== 账号池、Free/Pro 分组常显与独立勾选 ====================
  function _isProTier(tier) {
    return ["pro", "pro+", "pro_plus", "payg", "paid"].includes(String(tier || "").toLowerCase());
  }

  function _initAccountSelectionsFromConfig() {
    const legacy = Array.isArray(state.config.selected_accounts) ? state.config.selected_accounts : [];
    const cfgFree = Array.isArray(state.config.selected_accounts_free) ? state.config.selected_accounts_free : [];
    const cfgPro = Array.isArray(state.config.selected_accounts_pro) ? state.config.selected_accounts_pro : [];
    if (state.selectedAccountsFree === null) {
      const freeInit = cfgFree.length ? cfgFree : legacy;
      state.selectedAccountsFree = new Set(freeInit);
    }
    if (state.selectedAccountsPro === null) {
      const proInit = cfgPro.length ? cfgPro : [];
      state.selectedAccountsPro = new Set(proInit);
    }
  }

  function _syncTopModeBadge() {
    const badge = $("topModeBadge");
    if (!badge) return;
    const isPro = ($("modeSelect") && $("modeSelect").value) === "pro";
    const gpu = ($("gpuSelect") && $("gpuSelect").value) || (isPro ? "L4" : "T4");
    badge.textContent = isPro ? `💎 Pro ${gpu}` : "Free T4";
    badge.classList.toggle("is-pro", isPro);
  }

  function _renderAccountGroup(container, titleText, items, { isProGroup, isActiveGroup, sidecarAcc }) {
    const grp = document.createElement("div");
    grp.className = `acc-group${isProGroup ? " is-pro-group" : ""}${isActiveGroup ? "" : " is-inactive"}`;
    const head = document.createElement("div");
    head.className = "acc-group-head";
    const title = document.createElement("span");
    title.className = "acc-group-title";
    title.textContent = `${titleText} (${items.length})${isActiveGroup ? " · 当前生效" : ""}`;
    head.appendChild(title);
    if (!isActiveGroup && items.length > 0) {
      const btnSw = document.createElement("button");
      btnSw.type = "button";
      btnSw.className = `btn xs ${isProGroup ? "warn" : "primary"}`;
      btnSw.textContent = isProGroup ? "切换为 Pro 模式使用" : "切换为 Free 模式使用";
      btnSw.onclick = () => {
        $("modeSelect").value = isProGroup ? "pro" : "free";
        populateGpus();
        renderAccounts();
        syncIdleMinutesInput();
        _syncTopModeBadge();
        toast(isProGroup ? "已切换为 Pro 模式（默认勾选首个 Pro 账号，不覆盖 Free 勾选）。" : "已切换为 Free 免费模式（严格隔离防误扣 CCU）。", "info", 3200);
      };
      head.appendChild(btnSw);
    }
    grp.appendChild(head);

    const body = document.createElement("div");
    body.className = "acc-group-items";
    if (!items.length) {
      const empty = document.createElement("span");
      empty.className = "muted-text";
      empty.textContent = isProGroup ? "暂无 Pro 账号（可点右上角「+ 绑定账号」添加）" : "暂无 Free 免费账号";
      body.appendChild(empty);
      grp.appendChild(body);
      container.appendChild(grp);
      return;
    }

    const selSet = isProGroup ? state.selectedAccountsPro : state.selectedAccountsFree;
    const cdMap = {};
    (state.runtimeStatus.cooldown_accounts || []).forEach((c) => { cdMap[c.account] = c.remaining_sec; });

    items.forEach(({ acc, name, rawTier }, idx) => {
      const usedBySidecar = Boolean(sidecarAcc && sidecarAcc === name);
      const wrap = document.createElement("div");
      wrap.className = "acc-chip";
      const lbl = document.createElement("label");
      lbl.className = "acc-chip-main";
      const cb = document.createElement("input");
      cb.type = "checkbox";
      cb.value = name;
      cb.dataset.tier = rawTier || (isProGroup ? "pro" : "free");
      cb.dataset.group = isProGroup ? "pro" : "free";
      cb.disabled = !isActiveGroup || usedBySidecar;
      if (isProGroup && selSet.size === 0 && items.length > 0 && idx === 0 && !usedBySidecar) {
        selSet.add(name);
      }
      cb.checked = !usedBySidecar && (selSet.size ? selSet.has(name) : true);
      cb.onchange = () => {
        if (cb.checked) selSet.add(name);
        else selSet.delete(name);
      };
      const txt = document.createElement("span");
      const tierLabel = (rawTier || (isProGroup ? "pro" : "free")).toUpperCase();
      const ccu = acc && typeof acc.ccu_balance === "number" ? ` · ${acc.ccu_balance.toFixed(1)} CCU` : "";
      const cdSec = cdMap[name];
      const cdLabel = cdSec ? ` · 冷却 ${Math.ceil(cdSec / 60)}m` : "";
      txt.textContent = `${name} (${tierLabel}${ccu}${cdLabel})`;
      lbl.append(cb, txt);
      wrap.appendChild(lbl);

      if (usedBySidecar) {
        const sb = document.createElement("span");
        sb.className = "acc-sidecar-badge";
        sb.textContent = "LLM 副卡占用中";
        wrap.appendChild(sb);
      }

      const rts = Array.isArray(acc && acc.active_runtimes) ? acc.active_runtimes : [];
      if (rts.length > 0) {
        const badge = document.createElement("span");
        badge.className = "acc-rt-badge";
        badge.textContent = `运行中×${rts.length}`;
        const btnStop = document.createElement("button");
        btnStop.type = "button";
        btnStop.className = "btn xs ghost acc-stop-btn";
        btnStop.textContent = "停机";
        btnStop.title = `立即停止 ${name} 上全部活跃 Colab 运行时以止费`;
        btnStop.onclick = async () => {
          const ok = await confirmModal("停止该账号运行时", `确定立即停止账号「${name}」上全部 ${rts.length} 个活跃 Colab 运行时吗？`);
          if (!ok) return;
          try {
            await api("/api/runtimes/stop", {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ account: name, stop_all_for_account: true }),
            });
            toast(`已停止 ${name} 的云端运行时`, "ok");
            refreshAccounts(true);
          } catch (e) {
            toast(`停机失败: ${e.message}`, "error");
          }
        };
        wrap.append(badge, btnStop);
      }

      const btnDef = document.createElement("button");
      btnDef.type = "button";
      btnDef.className = "btn xs ghost";
      btnDef.textContent = (state.defaultAccount && state.defaultAccount === name) ? "★默认" : "设默认";
      btnDef.title = `将 ${name} 设为默认账号`;
      btnDef.onclick = async () => {
        try {
          await api("/api/accounts/default", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ account: name }),
          });
          toast(`已将 ${name} 设为默认账号`, "ok");
          refreshAccounts(false);
        } catch (e) {
          toast(`设置默认失败: ${e.message}`, "error");
        }
      };

      const btnRm = document.createElement("button");
      btnRm.type = "button";
      btnRm.className = "btn xs ghost";
      btnRm.textContent = "解绑";
      btnRm.title = `移除账号 ${name} 的本地授权凭据`;
      btnRm.onclick = async () => {
        const ok = await confirmModal("解绑 Google 账号", `确定移除账号「${name}」的本地 OAuth 授权凭据吗？`);
        if (!ok) return;
        try {
          await api(`/api/accounts/${encodeURIComponent(name)}`, { method: "DELETE" });
          toast(`已解绑账号 ${name}`, "ok");
          refreshAccounts(false);
        } catch (e) {
          toast(`解绑失败: ${e.message}`, "error");
        }
      };
      wrap.append(btnDef, btnRm);
      body.appendChild(wrap);
    });
    grp.appendChild(body);
    container.appendChild(grp);
  }

  function renderAccounts() {
    const box = $("accountList");
    box.innerHTML = "";
    _syncTopModeBadge();
    if (!state.accounts.length) {
      box.textContent = "未检测到已登录 Colab 账号，请点击右上角「+ 绑定账号」完成 Google 授权。";
      return;
    }
    _initAccountSelectionsFromConfig();
    const mode = ($("modeSelect") && $("modeSelect").value) || "free";
    const wantPro = mode === "pro";
    const sidecarAcc = (state.llmSidecarStatus && state.llmSidecarStatus.ready) ? String(state.llmSidecarStatus.account || "") : "";

    const freeItems = [];
    const proItems = [];
    state.accounts.forEach((acc, idx) => {
      const name = typeof acc === "string" ? acc : (acc.name || acc.account || acc.email || `acc-${idx}`);
      const rawTier = String((acc && acc.tier) || "").toLowerCase();
      if (_isProTier(rawTier)) proItems.push({ acc, name, rawTier });
      else freeItems.push({ acc, name, rawTier });
    });

    _renderAccountGroup(box, "🟢 Free 免费账号池", freeItems, { isProGroup: false, isActiveGroup: !wantPro, sidecarAcc });
    _renderAccountGroup(box, "💎 Pro 付费账号池（含 CCU 余额）", proItems, { isProGroup: true, isActiveGroup: wantPro, sidecarAcc });
    renderSidecarAccountSelect();
  }

  function renderSidecarAccountSelect() {
    const sel = $("llmSidecarAccountSelect");
    if (!sel) return;
    const scMode = ($("llmSidecarModeSelect") && $("llmSidecarModeSelect").value) || "free";
    const wantPro = scMode === "pro";
    const imgAcc = (state.runtimeStatus && state.runtimeStatus.ready) ? String(state.runtimeStatus.account || "") : "";
    const prev = sel.value;
    sel.innerHTML = "";
    const matches = [];
    state.accounts.forEach((acc, idx) => {
      const name = typeof acc === "string" ? acc : (acc.name || acc.account || acc.email || `acc-${idx}`);
      const rawTier = String((acc && acc.tier) || "").toLowerCase();
      const isPro = _isProTier(rawTier);
      if (wantPro !== isPro) return;
      matches.push({ acc, name, rawTier });
    });
    if (!matches.length) {
      const opt = document.createElement("option");
      opt.value = "";
      opt.textContent = wantPro ? "无可用 Pro 账号" : "无可用 Free 账号";
      sel.appendChild(opt);
      return;
    }
    matches.forEach(({ acc, name, rawTier }) => {
      const opt = document.createElement("option");
      opt.value = name;
      const busy = imgAcc && imgAcc === name;
      const ccu = (wantPro && typeof acc.ccu_balance === "number") ? ` · ${acc.ccu_balance.toFixed(1)} CCU` : "";
      opt.textContent = `${name} (${(rawTier || scMode).toUpperCase()}${ccu})${busy ? " [主卡占用中]" : ""}`;
      opt.disabled = busy;
      sel.appendChild(opt);
    });
    if (prev && [...sel.options].some((o) => o.value === prev && !o.disabled)) {
      sel.value = prev;
    } else {
      const firstOk = [...sel.options].find((o) => !o.disabled && o.value);
      if (firstOk) sel.value = firstOk.value;
    }
  }

  function renderLlmSidecarStatus(st) {
    state.llmSidecarStatus = st || { stage: "idle", ready: false };
    const pill = $("llmSidecarPill");
    const txt = $("llmSidecarStatusText");
    const btnStart = $("btnDeployLlmSidecar");
    const btnStop = $("btnStopLlmSidecar");
    const btnTest = $("btnTestLlmSidecar");
    const ready = Boolean(st && st.ready);
    const stage = String((st && st.stage) || "idle");
    const busy = Boolean(stage && !["idle", "ready", "failed"].includes(stage));
    if (pill) {
      pill.classList.toggle("is-ready", ready);
      pill.classList.toggle("is-busy", busy);
      pill.classList.toggle("is-failed", stage === "failed");
      if (ready) pill.textContent = `🧠 副卡在线 · ${st.gpu || "T4"} (${st.account || ""})`;
      else if (busy) pill.textContent = `⏳ 副卡启动中 ${Number(st.progress || 0)}%`;
      else if (stage === "failed") pill.textContent = "⚠️ 副卡失败";
      else pill.textContent = "LLM 副卡: 待机";
    }
    if (txt) {
      const tps = st && st.last_tps ? ` · ${st.last_tps} tok/s` : "";
      const idle = (ready && st.idle_remaining_sec != null) ? ` · ${Math.ceil(st.idle_remaining_sec / 60)}m后自动释放` : "";
      const availWarn = (st && st.builder_available === false) ? "（独立包未探测到 colab-qwen4-gui，请用 18795 或外部 API）" : "";
      txt.textContent = `${(st && st.message) || "副卡待机"}${tps}${idle}${availWarn}`;
    }
    const sidecarUnavail = Boolean(st && st.builder_available === false);
    ["llmSidecarModeSelect", "llmSidecarGpuSelect", "llmSidecarModelSelect", "llmSidecarAccountSelect"].forEach((sid) => {
      const el = $(sid);
      if (el) el.disabled = sidecarUnavail;
    });
    const sidecarBox = $("llmSidecarBox");
    if (sidecarBox) sidecarBox.style.opacity = sidecarUnavail ? "0.55" : "";
    if (btnStart) {
      btnStart.disabled = (st && st.builder_available === false) || busy;
      btnStart.textContent = ready ? "重新部署副卡" : (busy ? "启动中..." : "启动 LLM 副卡");
    }
    if (btnStop) btnStop.classList.toggle("hidden", !(ready || busy || (st && st.pending_pro_count > 0)));
    if (btnTest) btnTest.classList.toggle("hidden", !ready);
    syncFlowToggleUI();
  }

  function openLoginDialog() {
    state.loginFlowId = "";
    state.loginAuthUrl = "";
    $("loginHintInput").value = "";
    $("loginCodeInput").value = "";
    $("loginUrlBox").classList.add("hidden");
    $("loginStatusMsg").textContent = "点击「1. 生成授权链接并打开浏览器」开始绑定。";
    $("loginDialog").showModal();
  }

  async function openExternalUrl(url) {
    if (!url) return;
    try {
      await api("/api/system/open-url", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ url }),
      });
    } catch (_e) {
      window.open(url, "_blank", "noopener,noreferrer");
    }
  }

  async function checkDriveStatus(autoEnable = false) {
    const txt = $("driveStatusText");
    const actRow = $("driveActionRow");
    const btnOpen = $("btnDriveOpenUrl");
    const btnEn = $("btnDriveEnableUrl");
    const chosenDriveAcc = ($("driveCacheAccountSelect") && $("driveCacheAccountSelect").value) || "auto";
    txt.textContent = autoEnable ? "正在尝试自动启用 Google Drive API 并复检..." : "正在检测 Google Drive 权限与条款状态...";
    actRow.classList.add("hidden");
    state.driveAction = null;
    try {
      const res = await api(`/api/drive/status?account=${encodeURIComponent(chosenDriveAcc)}&auto_enable=${autoEnable ? "true" : "false"}`);
      if (res.enabled) {
        txt.textContent = `✅ ${res.message || `Google Drive 缓存已就绪（账号 ${res.account || ""}）`}`;
        return;
      }
      txt.textContent = `⚠️ ${res.reason || "Google Drive 暂不可用"}`;
      if (res.action_required) {
        state.driveAction = res.action_required;
        txt.textContent = `⚠️ ${res.action_required.message || res.reason}`;
        btnOpen.textContent = res.action_required.button_label || "打开浏览器完成授权";
        btnEn.classList.toggle("hidden", !res.action_required.enable_url);
        actRow.classList.remove("hidden");
      }
    } catch (e) {
      txt.textContent = `检测失败: ${e.message}`;
    }
  }

  function getSelectedAccountsWithTiers() {
    const accounts = [];
    const tiers = {};
    const mode = ($("modeSelect") && $("modeSelect").value) || "free";
    const grp = mode === "pro" ? "pro" : "free";
    document.querySelectorAll(`#accountList input[type=checkbox][data-group="${grp}"]:checked:not(:disabled)`).forEach((el) => {
      accounts.push(el.value);
      if (el.dataset.tier) tiers[el.value] = el.dataset.tier;
    });
    return { accounts, tiers };
  }

  function renderDriveAccountSelect() {
    const sel = $("driveCacheAccountSelect");
    if (!sel) return;
    const saved = String(state.config.drive_cache_account || "auto");
    sel.innerHTML = `<option value="auto">自动选择已启用 Drive API 的账号</option>`;
    state.accounts.forEach((acc) => {
      const name = typeof acc === "string" ? acc : (acc.account || acc.name || "");
      if (!name) return;
      const opt = document.createElement("option");
      opt.value = name;
      opt.textContent = `${name} (${String((acc && acc.tier) || "free").toUpperCase()})`;
      sel.appendChild(opt);
    });
    if ([...sel.options].some((o) => o.value === saved)) {
      sel.value = saved;
    }
  }

  async function refreshAccounts(force = false) {
    try {
      const res = await api(`/api/accounts?refresh=${force ? "true" : "false"}`);
      state.accounts = res.accounts || [];
      state.defaultAccount = res.default_account || "";
      renderAccounts();
      renderDriveAccountSelect();
    } catch (e) {
      $("accountList").textContent = `获取账号失败: ${e.message}`;
    }
  }

  function renderTelemetry(st) {
    state.runtimeStatus = st || {};
    const dot = $("statusDot");
    dot.className = "brand-dot";
    if (st.ready) dot.classList.add("ready");
    else if (st.stage === "failed") dot.classList.add("failed");
    else if (st.stage && st.stage !== "idle") dot.classList.add("busy");

    const busyOrReady = Boolean(st.ready || (st.stage && !["idle", "failed", "conflict_412"].includes(st.stage)));
    $("btnQuickDeploy").classList.toggle("hidden", busyOrReady);
    $("btnReleaseGpu").classList.toggle("hidden", !busyOrReady);
    $("btnRetryNow").classList.toggle("hidden", st.stage !== "queued");

    const progWrap = $("deployProgressWrap");
    const progBar = $("deployProgressBar");
    if (progWrap && progBar) {
      const showProg = Boolean(st.stage && !["idle", "ready", "failed", "conflict_412"].includes(st.stage));
      progWrap.classList.toggle("hidden", !showProg);
      progBar.style.width = `${Math.max(4, Math.min(100, Number(st.progress || 0)))}%`;
    }

    const is412 = st.stage === "conflict_412";
    $("conflict412Banner").classList.toggle("hidden", !is412);
    if (is412) {
      $("conflict412Text").textContent = st.message || "检测到外部 Colab 运行时冲突（HTTP 412），已保护未擅自强杀。";
    }

    const tel = st.telemetry || {};
    const gpu = tel.gpu || {};
    const ram = tel.ram || {};
    const disk = tel.disk || {};

    $("pillStatusText").textContent = st.ready
      ? `在线 · ${st.gpu} (${st.account})`
      : (st.stage === "idle" ? "未连接 GPU" : (st.message || st.stage));
    $("pillVramText").textContent = gpu.vram_total_gib ? `显存 ${gpu.vram_used_gib}/${gpu.vram_total_gib}G` : "显存 --";

    $("telStatus").textContent = st.message || "待机中";
    $("telGpu").textContent = gpu.gpu_name ? `${gpu.gpu_name} (${gpu.gpu_util_pct || 0}%)` : (st.ready ? st.gpu : "--");
    $("telVram").textContent = gpu.vram_total_gib ? `${gpu.vram_used_gib} / ${gpu.vram_total_gib} GiB` : "--";
    $("telRamDisk").textContent = ram.ram_total_gib
      ? `RAM ${ram.ram_used_gib}/${ram.ram_total_gib}G · 盘 ${disk.disk_used_gib || 0}/${disk.disk_total_gib || 0}G`
      : "--";
    if (st.idle_remaining_sec !== null && st.idle_remaining_sec !== undefined) {
      const m = Math.floor(st.idle_remaining_sec / 60);
      const s = st.idle_remaining_sec % 60;
      $("telIdle").textContent = `${m}分${String(s).padStart(2, "0")}秒后自动释放`;
    } else {
      $("telIdle").textContent = "--";
    }

    const ds = st.drive_sync;
    const dsTxt = $("driveStatusText");
    if (ds && ds.message && dsTxt && st.ready) {
      if (ds.state === "syncing") {
        dsTxt.textContent = `☁️ 引擎已可出图；${ds.message}（完成前暂缓释放 GPU，下次换号可秒开）`;
      } else if (ds.state === "done" || ds.state === "skipped" || ds.state === "error") {
        dsTxt.textContent = `☁️ ${ds.message}`;
      }
    }
    updateEditCompatibilityBanner();
    updateNegPromptLabel();
    renderPromptGuard();
  }

  // ==================== 防打断增量日志 ====================
  function hasActiveSelectionIn(el) {
    const sel = window.getSelection();
    if (!sel || sel.isCollapsed) return false;
    return el.contains(sel.anchorNode) || el.contains(sel.focusNode);
  }

  function appendLogsIncremental(items) {
    if (!items || !items.length) return;
    const box = $("logBox");
    const rawMode = $("rawLogCheck").checked;
    const nearBottom = (box.scrollHeight - box.scrollTop - box.clientHeight) < 32;
    const MAX_UI_LOGS = 500;
    items.forEach((it) => {
      state.logEntries.push(it);
      const div = document.createElement("div");
      div.className = `log-line ${it.level || "info"}`;
      div.textContent = `[${it.ts}] ${rawMode ? it.raw : it.plain}`;
      box.appendChild(div);
    });
    if (state.logEntries.length > MAX_UI_LOGS) {
      state.logEntries = state.logEntries.slice(-MAX_UI_LOGS);
    }
    while (box.children.length > MAX_UI_LOGS) {
      box.removeChild(box.firstChild);
    }
    const last = items[items.length - 1];
    $("logSummaryHint").textContent = last ? last.plain : "";
    if (nearBottom && !$("pauseScrollCheck").checked && !hasActiveSelectionIn(box)) {
      box.scrollTop = box.scrollHeight;
    }
  }

  function rerenderAllLogs() {
    const box = $("logBox");
    const rawMode = $("rawLogCheck").checked;
    box.innerHTML = "";
    state.logEntries.forEach((it) => {
      const div = document.createElement("div");
      div.className = `log-line ${it.level || "info"}`;
      div.textContent = `[${it.ts}] ${rawMode ? it.raw : it.plain}`;
      box.appendChild(div);
    });
    box.scrollTop = box.scrollHeight;
  }

  // ==================== 画廊 ====================
  const galSelected = new Set();
  let galSearchTimer = null;

  function fmtBytes(n) {
    const v = Number(n || 0);
    if (v >= 1024 * 1024 * 1024) return `${(v / (1024 * 1024 * 1024)).toFixed(2)} GiB`;
    if (v >= 1024 * 1024) return `${(v / (1024 * 1024)).toFixed(1)} MiB`;
    if (v >= 1024) return `${(v / 1024).toFixed(0)} KiB`;
    return `${v} B`;
  }

  function updateGalleryBatchBar() {
    const bar = $("galleryBatchBar");
    const cnt = $("gallerySelectedCount");
    if (!bar || !cnt) return;
    cnt.textContent = `已选 ${galSelected.size} 张`;
    bar.classList.toggle("hidden", galSelected.size === 0);
  }

  async function refreshGalleryStats() {
    try {
      const st = await api("/api/gallery/stats");
      const line = $("galleryStatsLine");
      if (line) {
        const orphanNote = st.orphan_count ? ` · 可清理孤儿 ${st.orphan_count} 个 (${fmtBytes(st.orphan_bytes)})` : "";
        line.textContent = `共 ${st.total} 张 · 收藏 ${st.favorites} · NSFW ${st.nsfw_count} · 占用 ${fmtBytes(st.total_bytes)}${orphanNote}`;
      }
      const fillOptions = (sel, defaultLabel, items) => {
        if (!sel) return;
        const cur = sel.value;
        sel.innerHTML = "";
        const defOpt = document.createElement("option");
        defOpt.value = "";
        defOpt.textContent = defaultLabel;
        sel.appendChild(defOpt);
        (items || []).forEach((val) => {
          const opt = document.createElement("option");
          opt.value = String(val);
          opt.textContent = String(val);
          sel.appendChild(opt);
        });
        sel.value = cur;
      };
      fillOptions($("galleryScenarioFilter"), "全部模型", st.scenarios);
      fillOptions($("galleryTagFilter"), "全部标签", st.tags);
    } catch (_e) {}
  }

  async function fetchFilteredGallery() {
    const params = new URLSearchParams();
    const q = ($("gallerySearchInput") && $("gallerySearchInput").value.trim()) || "";
    const sc = ($("galleryScenarioFilter") && $("galleryScenarioFilter").value) || "";
    const md = ($("galleryModeFilter") && $("galleryModeFilter").value) || "";
    const tg = ($("galleryTagFilter") && $("galleryTagFilter").value) || "";
    const sort = ($("gallerySortSelect") && $("gallerySortSelect").value) || "newest";
    const fav = Boolean($("galleryFavOnlyCheck") && $("galleryFavOnlyCheck").checked);
    const hideNsfw = Boolean($("hideNsfwGalleryCheck") && $("hideNsfwGalleryCheck").checked);
    if (q) params.set("q", q);
    if (sc) params.set("scenario_id", sc);
    if (md) params.set("mode", md);
    if (tg) params.set("tag", tg);
    if (sort) params.set("sort", sort);
    if (fav) params.set("favorite_only", "true");
    if (hideNsfw) params.set("hide_nsfw", "true");
    const r = await api(`/api/gallery?${params.toString()}`);
    state.gallery = r.items || [];
    renderGallery();
    refreshGalleryStats();
  }

  function reuseGalleryItemParams(it, promptOverride = null) {
    if (!it) return;
    if (it.scenario_id && state.scenarios.some((s) => s.id === it.scenario_id)) {
      selectScenario(it.scenario_id, false);
    }
    $("promptInput").value = promptOverride != null
      ? String(promptOverride)
      : (it.flow_enhanced && it.raw_prompt ? it.raw_prompt : (it.prompt || ""));
    $("negPromptInput").value = it.negative_prompt || "";
    $("seedInput").value = it.seed ?? -1;
    $("stepsSlider").value = it.steps || 12;
    $("stepsVal").textContent = String(it.steps || 12);
    $("cfgSlider").value = it.cfg_scale ?? 1.0;
    $("cfgVal").textContent = Number(it.cfg_scale ?? 1.0).toFixed(1);
    if (it.width && it.height) setSize(Number(it.width), Number(it.height));
    if (it.sampler && $("samplerSelect")) {
      const sSel = $("samplerSelect");
      if ([...(sSel.options || [])].some((o) => o.value === it.sampler)) {
        sSel.value = it.sampler;
      }
    }
    updateParamSummary();
    const targetTab = ["txt2img", "img2img", "inpaint", "edit"].includes(it.mode) ? it.mode : "txt2img";
    switchTab(targetTab);
    const sc = getActiveRuntimeScenario();
    const risk = getNegativeRiskMessage(sc, $("negPromptInput").value, Number(it.cfg_scale ?? 1.0), targetTab);
    if (risk) toast(risk, "warn", 6500);
    if (["img2img", "inpaint", "edit"].includes(targetTab) && !state.initImageB64) {
      toast("已复用参数并切换模式，请先上传底图或从原图发送过来。", "info", 4200);
    }
  }

  function openGalleryDetail(it) {
    const dlg = $("galleryDetailDialog");
    if (!dlg || !it) return;
    $("gdTitle").textContent = `${it.id} · ${it.scenario_id || "未知模型"}`;
    $("gdImg").src = it.url;
    const stepTxt = it.actual_steps != null ? `${it.steps}（实跑 ${it.actual_steps}）` : `${it.steps}`;
    const cacheTag = String(it.cache_mode || "").toLowerCase() === "spectrum" ? "Spectrum复用" : "EC跳过";
    const ecTxt = it.easycache_skipped ? ` · ${cacheTag} ${it.easycache_skipped}` : "";
    const samplerTxt = it.sampler ? ` · ${it.sampler}` : "";
    const modeTxt = it.mode ? ` · ${it.mode}` : "";
    const gpuTxt = it.gpu ? ` · ${it.gpu}` : "";
    $("gdMeta").textContent =
      `尺寸 ${it.width}×${it.height} · 大小 ${fmtBytes(it.bytes)} · 耗时 ${it.elapsed_sec}s · 步数 ${stepTxt}${ecTxt} · CFG ${it.cfg_scale}${samplerTxt}${modeTxt}${gpuTxt} · Seed ${it.seed} · ${it.created_at || ""}`;
    $("gdTagsInput").value = (it.tags || []).join(", ");
    $("gdFavCheck").checked = Boolean(it.favorite);
    $("gdNsfwCheck").checked = Boolean(it.is_nsfw);
    const isFlowEnhanced = Boolean(it.flow_enhanced);
    const rawText = String(it.raw_prompt || "").trim();
    const actualText = String(it.prompt || "").trim();
    const hasDualTrack = isFlowEnhanced && Boolean(rawText) && rawText !== actualText;
    if ($("gdPromptLabel")) {
      $("gdPromptLabel").textContent = hasDualTrack ? "你输入的原句" : "提示词";
    }
    if ($("gdFlowBadge")) {
      $("gdFlowBadge").classList.toggle("hidden", !isFlowEnhanced);
      const fe = String(it.flow_engine || "");
      $("gdFlowBadge").textContent = fe === "flow_llm_sidecar" ? "🧠 LLM 副卡导演" : (fe === "flow_llm" ? "🧠 LLM 导演" : (fe === "flow_offline_fallback" ? "🛡️ 降级离线防坑" : "🛡️ 离线防坑"));
    }
    $("gdPromptBox").textContent = hasDualTrack ? rawText : (actualText || "(无提示词)");
    const gdActualWrap = $("gdActualPromptWrap");
    const gdToggleActualBtn = $("gdToggleActualPromptBtn");
    const gdActualBox = $("gdActualPromptBox");
    const gdFlowNotes = $("gdFlowNotes");
    if (gdActualWrap && gdToggleActualBtn && gdActualBox) {
      gdActualWrap.classList.add("hidden");
      gdToggleActualBtn.classList.toggle("hidden", !hasDualTrack);
      gdToggleActualBtn.textContent = "展开实际送模词";
      gdActualBox.textContent = actualText;
      if (gdFlowNotes) {
        const notesStr = Array.isArray(it.flow_notes) ? it.flow_notes.filter(Boolean).join(" · ") : String(it.flow_notes || "").trim();
        gdFlowNotes.textContent = notesStr ? `扩写说明：${notesStr}` : "";
        gdFlowNotes.classList.toggle("hidden", !notesStr);
      }
      gdToggleActualBtn.onclick = () => {
        const nextHidden = !gdActualWrap.classList.contains("hidden");
        gdActualWrap.classList.toggle("hidden", nextHidden);
        gdToggleActualBtn.textContent = nextHidden ? "展开实际送模词" : "收起送模词";
      };
    }
    if ($("gdCopyActualPromptBtn")) {
      $("gdCopyActualPromptBtn").onclick = () => {
        navigator.clipboard.writeText(actualText);
        toast("已复制实际送模提示词。", "ok", 2000);
      };
    }
    if ($("gdFillRawBtn")) {
      $("gdFillRawBtn").classList.toggle("hidden", !hasDualTrack);
      $("gdFillRawBtn").onclick = () => {
        dlg.close();
        reuseGalleryItemParams(it, rawText);
        toast("已回填你输入的原句，可继续微调。", "ok", 2400);
      };
    }
    if ($("gdFillActualBtn")) {
      $("gdFillActualBtn").classList.toggle("hidden", !hasDualTrack);
      $("gdFillActualBtn").onclick = () => {
        dlg.close();
        reuseGalleryItemParams(it, actualText);
        toast("已回填实际送模扩写词，可继续精修。", "ok", 2400);
      };
    }
    const gdNegWrap = $("gdNegPromptWrap");
    const gdNegBox = $("gdNegPromptBox");
    if (gdNegWrap && gdNegBox) {
      const negVal = String(it.negative_prompt || "").trim();
      gdNegWrap.classList.toggle("hidden", !negVal);
      gdNegBox.textContent = negVal;
    }
    $("gdDownloadLink").href = it.url;
    $("gdDownloadLink").download = `${it.id}.png`;

    const jumpBtn = $("gdJumpParentBtn");
    if (it.parent_id) {
      jumpBtn.classList.remove("hidden");
      jumpBtn.onclick = () => {
        const parent = state.gallery.find((x) => x.id === it.parent_id);
        if (parent) openGalleryDetail(parent);
        else toast(`未在当前筛选结果中找到原图 ${it.parent_id}`, "info");
      };
    } else {
      jumpBtn.classList.add("hidden");
    }

    const patchItem = async (body) => {
      const res = await api(`/api/gallery/${encodeURIComponent(it.id)}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      Object.assign(it, res.item || {});
      renderGallery();
      refreshGalleryStats();
    };
    $("gdSaveTagsBtn").onclick = async () => {
      await patchItem({ tags: $("gdTagsInput").value });
      toast("标签已保存。", "ok", 2000);
    };
    const syncQuickTagButtons = () => {
      const curTags = ($("gdTagsInput").value || "").split(/[,，]/).map((s) => s.trim()).filter(Boolean);
      const set = new Set(curTags);
      document.querySelectorAll("#gdQuickTagsRow .gd-qtag").forEach((btn) => {
        const tg = btn.dataset.tag || "";
        btn.classList.toggle("primary", set.has(tg));
        btn.classList.toggle("ghost", !set.has(tg));
      });
    };
    syncQuickTagButtons();
    document.querySelectorAll("#gdQuickTagsRow .gd-qtag").forEach((btn) => {
      btn.onclick = async () => {
        const tg = btn.dataset.tag || "";
        if (!tg) return;
        const curTags = ($("gdTagsInput").value || "").split(/[,，]/).map((s) => s.trim()).filter(Boolean);
        const idx = curTags.indexOf(tg);
        if (idx >= 0) curTags.splice(idx, 1);
        else curTags.push(tg);
        $("gdTagsInput").value = curTags.join(", ");
        syncQuickTagButtons();
        await patchItem({ tags: $("gdTagsInput").value });
        toast(idx >= 0 ? `已移除标签「${tg}」` : `已打标「${tg}」`, "ok", 1800);
      };
    });
    $("gdFavCheck").onchange = () => patchItem({ favorite: $("gdFavCheck").checked });
    $("gdNsfwCheck").onchange = () => patchItem({ is_nsfw: $("gdNsfwCheck").checked });
    $("gdCopyPromptBtn").onclick = () => {
      const copyText = hasDualTrack ? rawText : actualText;
      navigator.clipboard.writeText(copyText || "");
      toast(hasDualTrack ? "已复制原始提示词。" : "已复制正向提示词。", "ok", 2000);
    };
    $("gdReuseBtn").onclick = () => {
      dlg.close();
      reuseGalleryItemParams(it);
    };
    $("gdSendI2IBtn").onclick = () => { dlg.close(); sendImageToTab(it.url, "img2img", it.id); };
    $("gdSendInpaintBtn").onclick = () => { dlg.close(); sendImageToTab(it.url, "inpaint", it.id); };
    $("gdSendEditBtn").onclick = () => { dlg.close(); sendImageToTab(it.url, "edit", it.id); };
    $("gdPosterBtn").onclick = () => {
      if (window.PosterOverlayStudio) window.PosterOverlayStudio.open(it.url);
    };
    $("gdDeleteBtn").onclick = async () => {
      const ok = await confirmModal("删除本地图片", "确定永久删除这张本地原图吗？此操作无法撤销。");
      if (!ok) return;
      await api(`/api/gallery/${encodeURIComponent(it.id)}`, { method: "DELETE" });
      galSelected.delete(it.id);
      state.gallery = state.gallery.filter((x) => x.id !== it.id);
      dlg.close();
      renderGallery();
      refreshGalleryStats();
      toast("已删除图片。", "ok");
    };
    $("gdCloseBtn").onclick = () => dlg.close();
    dlg.showModal();
  }

  function renderGallery() {
    $("navGalleryCount").textContent = String(state.gallery.length);
    const grid = $("galleryGrid");
    grid.innerHTML = "";
    updateGalleryBatchBar();
    if (!state.gallery.length) {
      grid.innerHTML = `<div class="muted-text">没有符合条件的图片，试试清空筛选或去「文生图」创作吧！</div>`;
      return;
    }
    state.gallery.forEach((it) => {
      const card = document.createElement("div");
      card.className = "gal-card" + (galSelected.has(it.id) ? " selected" : "");

      const media = document.createElement("div");
      media.className = "gal-media";

      const chk = document.createElement("input");
      chk.type = "checkbox";
      chk.className = "gal-select-chk";
      chk.checked = galSelected.has(it.id);
      chk.onclick = (ev) => {
        ev.stopPropagation();
        if (chk.checked) galSelected.add(it.id);
        else galSelected.delete(it.id);
        card.classList.toggle("selected", chk.checked);
        updateGalleryBatchBar();
      };

      const favBtn = document.createElement("button");
      favBtn.type = "button";
      favBtn.className = "gal-fav-btn" + (it.favorite ? " active" : "");
      favBtn.textContent = it.favorite ? "★" : "☆";
      favBtn.title = it.favorite ? "取消收藏" : "收藏";
      favBtn.onclick = async (ev) => {
        ev.stopPropagation();
        const nextVal = !Boolean(it.favorite);
        try {
          const res = await api(`/api/gallery/${encodeURIComponent(it.id)}`, {
            method: "PATCH",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ favorite: nextVal }),
          });
          it.favorite = Boolean(res.item && res.item.favorite);
          favBtn.classList.toggle("active", it.favorite);
          favBtn.textContent = it.favorite ? "★" : "☆";
          refreshGalleryStats();
        } catch (e) {
          toast(`收藏失败: ${e.message}`, "error");
        }
      };

      const img = document.createElement("img");
      img.src = it.preview_url || it.url;
      img.loading = "lazy";
      img.alt = it.prompt || it.id;
      img.onclick = () => openGalleryDetail(it);
      media.append(img, chk, favBtn);

      const meta = document.createElement("div");
      meta.className = "gal-meta";

      const pRow = document.createElement("div");
      pRow.className = "gal-prompt-row";
      const p = document.createElement("div");
      p.className = "gal-prompt";
      const cardDisplayPrompt = it.flow_enhanced && it.raw_prompt ? it.raw_prompt : (it.prompt || "(无提示词)");
      p.textContent = cardDisplayPrompt;
      p.title = it.flow_enhanced && it.raw_prompt ? `原句：${it.raw_prompt}\n实际送模：${it.prompt || ""}` : cardDisplayPrompt;
      pRow.appendChild(p);
      if (it.flow_enhanced) {
        const fBadge = document.createElement("span");
        fBadge.className = "flow-mini-badge";
        fBadge.textContent = "Flow 扩写";
        pRow.appendChild(fBadge);
      }

      const sub = document.createElement("div");
      sub.className = "gal-sub";
      const lineage = it.parent_id ? " · 衍生" : "";
      const nsfwTag = it.is_nsfw ? " · NSFW" : "";
      const stepTag = it.actual_steps != null ? ` · ${it.actual_steps}步` : "";
      sub.textContent = `${it.width}×${it.height} · ${it.elapsed_sec}s · Seed ${it.seed}${stepTag}${lineage}${nsfwTag}`;

      const acts = document.createElement("div");
      acts.className = "gal-actions";

      const btnDetail = document.createElement("button");
      btnDetail.className = "btn xs ghost";
      btnDetail.textContent = "详情";
      btnDetail.onclick = () => openGalleryDetail(it);

      const btnReuse = document.createElement("button");
      btnReuse.className = "btn xs ghost";
      btnReuse.textContent = "复用";
      btnReuse.onclick = () => reuseGalleryItemParams(it);

      const btnEdit = document.createElement("button");
      btnEdit.className = "btn xs ghost";
      btnEdit.textContent = "改图";
      btnEdit.onclick = () => sendImageToTab(it.url, "edit", it.id);

      const btnPoster = document.createElement("button");
      btnPoster.className = "btn xs ghost";
      btnPoster.textContent = "叠字";
      btnPoster.onclick = () => window.PosterOverlayStudio && window.PosterOverlayStudio.open(it.url);

      const btnInpaint = document.createElement("button");
      btnInpaint.className = "btn xs ghost";
      btnInpaint.textContent = "重绘";
      btnInpaint.title = "发送到局部重绘";
      btnInpaint.onclick = () => sendImageToTab(it.url, "inpaint", it.id);

      acts.append(btnDetail, btnReuse, btnEdit, btnInpaint, btnPoster);
      meta.append(pRow, sub, acts);
      card.append(media, meta);
      grid.appendChild(card);
    });
  }

  // ==================== LoRA ====================
  function addLoraRow(name = "", weight = 0.8, url = "") {
    const row = document.createElement("div");
    row.className = "lora-row";
    if (url) row.dataset.url = String(url);
    const inpName = document.createElement("input");
    inpName.type = "text";
    inpName.placeholder = "LoRA 文件名（不含 .safetensors）";
    inpName.value = name;
    const inpW = document.createElement("input");
    inpW.type = "number";
    inpW.step = "0.05";
    inpW.min = "-2";
    inpW.max = "2";
    inpW.value = String(weight);
    const btnRm = document.createElement("button");
    btnRm.type = "button";
    btnRm.className = "btn xs ghost";
    btnRm.textContent = "×";
    btnRm.onclick = () => row.remove();
    row.append(inpName, inpW, btnRm);
    $("loraList").appendChild(row);
  }

  function collectLoras() {
    return [...document.querySelectorAll("#loraList .lora-row")]
      .map((row) => {
        const inputs = row.querySelectorAll("input");
        const item = { name: inputs[0].value.trim(), weight: parseFloat(inputs[1].value || "0.8") };
        if (row.dataset && row.dataset.url) item.url = row.dataset.url;
        return item;
      })
      .filter((x) => x.name);
  }

  function populateCuratedLoras(list) {
    state.curatedLoras = Array.isArray(list) ? list : [];
    const sel = $("curatedLoraSelect");
    const quickBar = $("curatedLoraQuickBar");
    if (!sel) return;
    const sc = getActiveRuntimeScenario() || getSelectedScenario();
    const curFamily = String((sc && sc.family) || "").toLowerCase();
    const supportsLora = !sc || !sc.capabilities || sc.capabilities.lora !== false;
    sel.innerHTML = "";
    const ph = document.createElement("option");
    ph.value = "";
    ph.textContent = "选择精选免 Key 姿势 / 风格 LoRA...";
    sel.appendChild(ph);
    let matchedCount = 0;
    state.curatedLoras.forEach((item, idx) => {
      const fams = Array.isArray(item.families) && item.families.length
        ? item.families.map((f) => String(f).toLowerCase())
        : [String(item.family || "").toLowerCase()].filter(Boolean);
      if (curFamily && fams.length && !fams.includes(curFamily)) return;
      matchedCount += 1;
      const opt = document.createElement("option");
      opt.value = String(idx);
      opt.textContent = `${item.title} (推荐权重 ${item.weight})`;
      sel.appendChild(opt);
    });
    if (matchedCount === 0) {
      ph.textContent = curFamily ? `当前模型族 (${curFamily}) 暂无精选预设，可点右上角自定义 LoRA` : "暂无精选 LoRA";
    }
    const addBtn = $("btnAddCuratedLora");
    if (addBtn) {
      addBtn.disabled = matchedCount === 0;
      addBtn.classList.toggle("primary", matchedCount > 0);
      addBtn.classList.toggle("ghost", matchedCount === 0);
    }
    if (quickBar) quickBar.classList.toggle("hidden", !supportsLora);
  }

  // ==================== 部署与生图操作 ====================
  async function handleDeploy(forceTakeover = false) {
    const st = state.runtimeStatus;
    if (!forceTakeover && (st.ready || st.generating || (st.stage && !["idle", "failed", "conflict_412"].includes(st.stage)))) {
      const ok = await confirmModal(
        "检测到已有进行中的算力/任务",
        "重新部署将中断或切换当前云端 GPU 会话。确定要继续吗？"
      );
      if (!ok) return;
    }
    const { accounts, tiers } = getSelectedAccountsWithTiers();
    if (!accounts.length) {
      toast("请先勾选至少一个匹配当前模式的已登录 Colab 账号，或点击「+ 绑定账号」。", "warn");
      switchTab("compute");
      return;
    }
    const curSc = getSelectedScenario();
    const hasCustomSrc = Boolean($("customModelSource") && $("customModelSource").value.trim());
    const hasCivitaiKey = Boolean(state.config.has_civitai_api_key) || Boolean($("civitaiKeyInput") && $("civitaiKeyInput").value.trim());
    if (curSc && curSc.requires_civitai_key && !hasCustomSrc && !hasCivitaiKey) {
      switchTab("compute");
      updateCivitaiGuideBanner();
      if ($("civitaiKeyInput")) $("civitaiKeyInput").focus();
      toast(`场景 [${curSc.title}] 需先填写免费的 Civitai API Key（可点黄色提示条一键前往获取），填完后再点击启动。`, "warn", 6500);
      return;
    }
    const payload = {
      mode: $("modeSelect").value,
      gpu: $("gpuSelect").value,
      high_mem: $("highMemCheck").checked,
      engine: $("engineSelect").value,
      warmup_mode: state.warmupMode || "release_first",
      force_rebuild_engine: Boolean($("forceRebuildCheck") && $("forceRebuildCheck").checked),
      enable_dit_cache: Boolean(!$("enableDitCacheCheck") || $("enableDitCacheCheck").checked),
      offload_policy: ($("offloadPolicySelect") && $("offloadPolicySelect").value) || "auto",
      prebuilt_release_url_template: ($("prebuiltUrlInput") && $("prebuiltUrlInput").value.trim()) || "",
      scenario_id: state.selectedScenarioId,
      accounts,
      account_tiers: tiers,
      acquire_strategy: $("strategySelect").value,
      force_takeover: Boolean(forceTakeover),
      queue_retry_on_no_gpu: $("queueRetryCheck").checked,
      queue_max_minutes: parseInt($("queueMaxMinInput").value || "30", 10),
      drive_cache_enabled: $("driveCacheCheck").checked,
      drive_cache_account: ($("driveCacheAccountSelect") && $("driveCacheAccountSelect").value) || "auto",
      idle_stop_minutes: parseInt($("idleMinutesInput").value || "20", 10),
      custom_model_source: $("customModelSource").value.trim(),
      custom_model_file: $("customModelFile").value.trim(),
      civitai_api_key: $("civitaiKeyInput").value.trim(),
      hf_token: $("hfTokenInput").value.trim(),
    };
    try {
      const res = await api("/api/runtime/deploy", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      renderTelemetry(res.status);
      const box = $("logBox");
      if (box) {
        const sep = document.createElement("div");
        sep.className = "log-line log-info";
        sep.textContent = `──────── 新部署已发起（引擎: ${payload.engine} | 预热: ${payload.warmup_mode}） ────────`;
        box.appendChild(sep);
        box.scrollTop = box.scrollHeight;
      }
      toast("已发起云端算力部署，可在下方日志实时查看进度。", "ok");
    } catch (e) {
      toast(`部署启动失败: ${e.message}`, "error", 5000);
    }
  }

  async function handleGenerate(overrideMode = null) {
    const mode = overrideMode || state.activeTab;
    if (mode === "edit") {
      const effSc = getActiveRuntimeScenario();
      if (effSc && effSc.capabilities && !effSc.capabilities.edit) {
        toast(`当前${state.runtimeStatus && state.runtimeStatus.ready ? "在线" : "选中"}模型 [${effSc.title}] 不支持指令改图！请先切换为「Qwen-Image-2.1 Turbo」或「NoctQ V4」并重新部署。`, "error", 6500);
        updateEditCompatibilityBanner();
        return;
      }
    }
    if (state.runtimeStatus && state.runtimeStatus.ready && state.runtimeStatus.scenario_id && state.runtimeStatus.scenario_id !== state.selectedScenarioId) {
      const selSc = getSelectedScenario();
      const rtSc = state.scenarios.find((s) => s.id === state.runtimeStatus.scenario_id);
      toast(`提示：当前云端仍在运行 [${rtSc ? rtSc.title : state.runtimeStatus.scenario_id}]，而非 [${selSc ? selSc.title : state.selectedScenarioId}]。`, "warn", 5500);
    }
    const curSc = getActiveRuntimeScenario();
    const guardCtx = currentGuardContext();
    const guardReport = inspectPromptRisks(guardCtx);
    const activeHighIssues = guardReport.issues.filter(
      (it) => it.severity === "high" && !state.dismissedGuardKeys.has(makeGuardDismissKey(it, guardCtx.prompt, guardCtx.negativePrompt))
    );
    if (mode !== "comfy_workflow" && activeHighIssues.length > 0) {
      const choice = await promptGuardConfirmHighRisk(activeHighIssues);
      if (choice === "cancel") {
        if ($("promptInput") && typeof $("promptInput").focus === "function") $("promptInput").focus();
        return;
      }
      if (choice === "fix") {
        const snapLabel = activeHighIssues.map((it) => it.title).join("、");
        captureGuardUndoSnapshot(`生成前已修复：${snapLabel}`);
        activeHighIssues.forEach((it) => {
          if (it.action === "strip_inline_negative") {
            const sec = stripInlinePromptSections($("promptInput").value);
            if (sec.hasInlineNeg) {
              $("promptInput").value = sec.cleanedPrompt;
              if (curSc && curSc.prompt_lang === "english_clip" && sec.inlineNegText && !$("negPromptInput").value.trim()) {
                $("negPromptInput").value = sec.inlineNegText;
              }
            }
          } else if (it.action === "clear_negative" && $("negPromptInput")) {
            $("negPromptInput").value = "";
          } else if (it.action === "expand_ahegao_safe" && it.payload && it.payload.needle && it.payload.replacement) {
            $("promptInput").value = $("promptInput").value.split(it.payload.needle).join(it.payload.replacement);
          } else if (it.action === "fix_illustrious_nan_combo") {
            if ($("samplerSelect")) $("samplerSelect").value = (it.payload && it.payload.sampler) || "euler_a";
            if ($("schedulerSelect")) $("schedulerSelect").value = (it.payload && it.payload.scheduler) || "beta";
          } else if (it.action === "fix_param_preset" && it.payload) {
            applyGuardAction("fix_param_preset", it.payload, { quiet: true });
          }
        });
        updateNegPromptLabel();
        renderPromptGuard();
        toast("已自动修复高危提示词项并继续生成（可随时撤销）。", "ok", 3200);
      }
    }
    const promptVal = $("promptInput").value || "";
    const negVal = $("negPromptInput").value || "";
    const cfgVal = parseFloat($("cfgSlider").value || "1.0");
    if (curSc && curSc.prompt_lang === "english_clip" && /[\u4e00-\u9fff]/.test(promptVal)) {
      toast("提示：当前 SDXL 模型不识别中文，建议改用英文标签或切到「Qwen-Image-2.1 Turbo / MOSS-Image Turbo」中文直懂模型。", "warn", 6000);
    }
    const negRisk = getNegativeRiskMessage(curSc, negVal, cfgVal, mode);
    if (negRisk && activeHighIssues.every((it) => it.code !== "negative_prompt_risk")) {
      toast(negRisk, "warn", 6500);
    }
    const body = {
      prompt: promptVal,
      negative_prompt: negVal,
      width: parseInt($("widthSlider").value || "1024", 10),
      height: parseInt($("heightSlider").value || "1024", 10),
      steps: parseInt($("stepsSlider").value || "8", 10),
      cfg_scale: parseFloat($("cfgSlider").value || "1.0"),
      sampler: $("samplerSelect").value,
      scheduler: $("schedulerSelect") ? $("schedulerSelect").value : "",
      clip_skip: (curSc && curSc.clip_skip != null) ? Number(curSc.clip_skip) : null,
      seed: parseInt($("seedInput").value || "-1", 10),
      batch_count: parseInt($("batchSlider").value || "1", 10),
      strength: parseFloat($("strengthSlider").value || "0.75"),
      loras: collectLoras(),
      mode,
      flow_auto_enhance: Boolean(state.flowAutoEnhance),
      edit_intent: ["img2img", "inpaint", "edit"].includes(mode) ? (state.editIntent || "") : "",
    };

    if (mode === "comfy_workflow") {
      try {
        body.comfy_workflow = JSON.parse($("comfyJsonInput").value || "{}");
      } catch (_e) {
        toast("ComfyUI JSON 格式无效，请检查语法。", "error");
        return;
      }
    } else if (["img2img", "inpaint", "edit"].includes(mode)) {
      if (!state.initImageB64) {
        toast("请先上传参考底图，或从已有生成图点击「发送到图生图 / 局部重绘 / 指令改图」。", "warn");
        return;
      }
      body.init_image_b64 = state.initImageB64;
      if (state.parentItemId) body.parent_id = state.parentItemId;
      if (mode === "inpaint") {
        const hasMask = Boolean(state.pretintMaskB64) || (state.maskPainter && state.maskPainter.hasMaskPixels());
        if (!hasMask) {
          toast("请先用画笔涂抹要重绘的区域，或点击「一键换色预览」。", "warn", 4200);
          return;
        }
        if (state.pretintMaskB64) {
          body.mask_image_b64 = state.pretintMaskB64;
        } else if (state.maskPainter) {
          body.mask_image_b64 = state.maskPainter.exportMaskBase64();
        }
        body.inpaint_only_masked = $("chkInpaintOnlyMasked") ? Boolean($("chkInpaintOnlyMasked").checked) : true;
        body.mask_blur_px = $("inpaintBlurSlider") ? parseInt($("inpaintBlurSlider").value || "10", 10) : 10;
        body.mask_dilate_px = $("inpaintDilateSlider") ? parseInt($("inpaintDilateSlider").value || "4", 10) : 4;
        body.mask_bleed_px = ($("chkInpaintBleed") && $("chkInpaintBleed").checked)
          ? Math.max(0, Math.min(64, parseInt(($("inpaintBleedPx") && $("inpaintBleedPx").value) || "8", 10) || 0))
          : 0;
        body.inpaint_padding_px = 48;
      }
    }

    const btn = $("btnGenerate");
    btn.disabled = true;
    const totalCount = mode === "comfy_workflow" ? 1 : Math.max(1, body.batch_count || 1);
    const baseSeed = body.seed;
    const generatedItems = [];
    $("genBtnText").textContent = "云端 GPU 正在绘制中...";
    $("stageEmpty").classList.add("hidden");
    $("stageMainImg").classList.add("hidden");
    $("stageLoading").classList.remove("hidden");

    try {
      for (let i = 0; i < totalCount; i += 1) {
        const stepBody = {
          ...body,
          batch_count: 1,
          seed: baseSeed >= 0 ? baseSeed + i : -1,
        };
        $("stageLoadingText").textContent =
          totalCount > 1
            ? `正在生成第 ${i + 1}/${totalCount} 张图像 (${body.width}×${body.height})...`
            : `正在生成图像 (${body.width}×${body.height})...`;
        const res = await api("/api/generate", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(stepBody),
        });
        if (res.items && res.items.length) {
          generatedItems.push(...res.items);
          state.gallery = [...res.items.slice().reverse(), ...state.gallery];
          renderGallery();
          renderBatchStrip(generatedItems);
          showStageItem(res.items[res.items.length - 1]);
        }
      }
    } catch (e) {
      $("stageLoading").classList.add("hidden");
      if (generatedItems.length > 0) {
        showStageItem(generatedItems[generatedItems.length - 1]);
        toast(`第 ${generatedItems.length + 1}/${totalCount} 张生成失败（前 ${generatedItems.length} 张已保存至画廊）: ${e.message}`, "warn", 6000);
      } else {
        if (state.currentStageItem) $("stageMainImg").classList.remove("hidden");
        else $("stageEmpty").classList.remove("hidden");
        toast(`生成失败: ${e.message}`, "error", 5000);
      }
    } finally {
      btn.disabled = false;
      $("genBtnText").textContent = "开始生成图像";
    }
  }

  async function pollLoop() {
    try {
      let res = await api(`/api/runtime/status?since_seq=${state.lastLogSeq}`);
      if (res.build_id) {
        if (state.bootBuildId && res.build_id !== state.bootBuildId) {
          window.location.reload();
          return;
        }
        state.bootBuildId = res.build_id;
      }
      applyStaleBannerState(res);
      const pidChanged = Boolean(res.server_pid && state.serverPid && res.server_pid !== state.serverPid);
      const seqReset = Boolean(res.logs && typeof res.logs.seq === "number" && res.logs.seq < state.lastLogSeq);
      if (res.server_pid) state.serverPid = res.server_pid;
      if (pidChanged || seqReset) {
        state.lastLogSeq = 0;
        state.logEntries = [];
        const box = $("logBox");
        if (box) box.innerHTML = "";
        if ($("logSummaryHint")) $("logSummaryHint").textContent = "已重新连接新后台，正在同步实时日志...";
        res = await api("/api/runtime/status?since_seq=0");
      }
      renderTelemetry(res.status);
      if (res.logs && res.logs.items && res.logs.items.length) {
        state.lastLogSeq = res.logs.seq;
        appendLogsIncremental(res.logs.items);
      }
      api("/api/llm-sidecar/status").then((sr) => {
        if (sr && sr.status) renderLlmSidecarStatus(sr.status);
      }).catch(() => {});
    } catch (_e) {}
  }

  function setWarmupMode(mode, syncEngine = true) {
    const valid = ["release_first", "source_compile", "diffusers_zero_build"];
    const next = valid.includes(mode) ? mode : "release_first";
    state.warmupMode = next;
    document.querySelectorAll("#warmupModeGrid .warmup-card[data-warmup]").forEach((card) => {
      card.classList.toggle("active", card.dataset.warmup === next);
    });
    if ($("forceRebuildCheck")) {
      const disableRebuild = next === "diffusers_zero_build";
      $("forceRebuildCheck").disabled = disableRebuild;
      if (disableRebuild) $("forceRebuildCheck").checked = false;
    }
    if (syncEngine && $("engineSelect")) {
      if (next === "diffusers_zero_build" && $("engineSelect").value !== "comfyui") {
        $("engineSelect").value = "diffusers";
      } else if (next !== "diffusers_zero_build" && $("engineSelect").value === "diffusers") {
        $("engineSelect").value = "sd-cpp";
      }
    }
    if (syncEngine && next === "diffusers_zero_build") {
      const sc = getSelectedScenario();
      if (sc && sc.model_spec && sc.model_spec.mode !== "checkpoint") {
        toast("提示：Diffusers 免编译仅支持 SDXL 单文件权重（如「二次元 / Illustrious XL」），当前 GGUF 场景建议用「极速预编译」。", "warn", 5200);
      }
    }
  }

  function syncIdleMinutesInput() {
    const isPro = $("modeSelect").value === "pro";
    const val = isPro
      ? (state.config.pro_idle_stop_minutes ?? 15)
      : (state.config.free_idle_stop_minutes ?? 20);
    $("idleMinutesInput").value = val;
  }

  function syncSecretPlaceholders() {
    if ($("civitaiKeyInput")) {
      $("civitaiKeyInput").placeholder = state.config.has_civitai_api_key
        ? "已安全保存在本地（留空保持不变，输入新值可覆盖）"
        : "用于拉取需登录的 Civitai 模型";
    }
    if ($("hfTokenInput")) {
      $("hfTokenInput").placeholder = state.config.has_hf_token
        ? "已安全保存在本地（留空保持不变，输入新值可覆盖）"
        : "hf_...";
    }
    if ($("promptLlmApiKey")) {
      $("promptLlmApiKey").placeholder = state.config.has_prompt_llm_api_key
        ? "已安全保存在本地（留空保持不变，输入新值可覆盖）"
        : "sk-...（本地 Ollama/LM Studio 可留空）";
    }
    updateCivitaiGuideBanner();
  }

  function renderFlowQuickStarters(sc) {
    const bar = $("flowQuickStarters");
    const box = $("flowQuickStarterChips");
    if (!bar || !box) return;
    const scId = (sc && sc.id) || state.selectedScenarioId;
    const list = FLOW_QUICK_STARTERS[scId] || [];
    box.innerHTML = "";
    if (!list.length || state.activeTab !== "txt2img") {
      bar.classList.add("hidden");
      return;
    }
    bar.classList.remove("hidden");
    list.slice(0, 4).forEach(([label, text]) => {
      const chip = document.createElement("button");
      chip.type = "button";
      chip.className = "flow-starter-chip";
      chip.textContent = label;
      chip.title = `一键填入：${text}`;
      chip.onclick = () => {
        const promptEl = $("promptInput");
        if (!promptEl) return;
        promptEl.value = text;
        hideOptNoteBar();
        renderPromptGuard();
        scheduleFlowPreview(0);
        toast(`已填入灵感短句「${label}」`, "info", 2000);
      };
      box.appendChild(chip);
    });
  }

  function _getActiveLlmDirectorLabel() {
    const src = ($("llmSourceSelect") && $("llmSourceSelect").value) || state.config.llm_source || "auto";
    if (src === "offline") return { ready: false, label: "仅离线防坑" };
    const scReady = Boolean(state.llmSidecarStatus && state.llmSidecarStatus.ready);
    const gwReady = Boolean(state.geminiGatewayStatus && state.geminiGatewayStatus.ready);
    const httpReady = Boolean($("promptLlmEnabledCheck") ? $("promptLlmEnabledCheck").checked : state.config.prompt_llm_enabled)
      && Boolean(($("promptLlmBaseUrl") ? $("promptLlmBaseUrl").value.trim() : state.config.prompt_llm_base_url))
      && Boolean(($("promptLlmModel") ? $("promptLlmModel").value.trim() : state.config.prompt_llm_model));
    if (src === "sidecar") return scReady ? { ready: true, label: "LLM 副卡导演" } : { ready: false, label: "副卡未启 · 离线防坑" };
    if (src === "gateway_18795" || src === "openai_api") return httpReady ? { ready: true, label: "LLM 导演" } : { ready: false, label: "API 未配 · 离线防坑" };
    if (scReady) return { ready: true, label: "LLM 副卡导演" };
    if (httpReady) return { ready: true, label: "LLM 导演" };
    return { ready: false, label: "离线防坑 · 未接 LLM" };
  }

  function syncFlowToggleUI() {
    const bar = $("flowEnhanceBar");
    const chk = $("flowAutoEnhanceCheck");
    const badge = $("flowModeBadge");
    const hint = $("flowPreviewHint");
    const lockBtn = $("btnFlowLockToInput");
    const lockDrawerBtn = $("btnFlowLockFromDrawer");
    const gotoLlmBtn = $("btnFlowGotoLlm");
    const llmPrevBtn = $("btnFlowLlmPreview");
    const isEditMode = ["img2img", "inpaint", "edit"].includes(state.activeTab);
    const llmInfo = _getActiveLlmDirectorLabel();
    if (chk) chk.checked = Boolean(state.flowAutoEnhance);
    if (bar) {
      bar.classList.toggle("is-off", !state.flowAutoEnhance);
      bar.classList.toggle("is-edit-mode", isEditMode);
    }
    if (gotoLlmBtn) gotoLlmBtn.classList.toggle("hidden", !state.flowAutoEnhance || llmInfo.ready || isEditMode);
    if (llmPrevBtn) llmPrevBtn.classList.toggle("hidden", !state.flowAutoEnhance || !llmInfo.ready || isEditMode);
    if (badge) {
      if (!state.flowAutoEnhance) {
        badge.className = "flow-enhance-badge off";
        badge.textContent = "已关闭 · 直出原句";
      } else if (isEditMode) {
        badge.className = "flow-enhance-badge bypass";
        badge.textContent = "改图意图路由";
      } else if (llmInfo.ready) {
        badge.className = "flow-enhance-badge on";
        badge.textContent = `🧠 ${llmInfo.label}`;
      } else {
        badge.className = "flow-enhance-badge warn";
        badge.textContent = llmInfo.label;
      }
    }
    if (hint && !state.flowPreview) {
      if (!state.flowAutoEnhance) {
        hint.textContent = "已关闭自动扩写：点「开始生成」将原样直出你输入的文字。";
      } else if (isEditMode) {
        hint.textContent = "改图/重绘模式：默认尊重你的改图意图直通原指令，不乱加文生图模板。";
      } else if (llmInfo.ready) {
        hint.textContent = "已连接无审查 LLM 导演：点「开始生成」将忠实拆解任意语义；点「🤖 用 LLM 预览」可提前查看。";
      } else {
        hint.textContent = "当前未接 LLM，仅做安全基础防坑（不乱套打架/站桩模板）；点「启用 LLM 导演」获真正语义理解。";
      }
    }
    const canLock = Boolean(state.flowPreview && state.flowPreview.applied && state.flowPreview.prompt);
    if (lockBtn) lockBtn.classList.toggle("hidden", !canLock);
    if (lockDrawerBtn) lockDrawerBtn.classList.toggle("hidden", !canLock);
    renderFlowQuickStarters(getActiveRuntimeScenario());
  }

  async function persistFlowAutoEnhance(enabled) {
    try {
      const res = await api("/api/config", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ flow_auto_enhance: Boolean(enabled) }),
      });
      if (res && res.config) state.config = res.config;
    } catch (e) {
      toast(`保存 Flow 开关状态失败: ${e.message}`, "warn", 3200);
    }
  }

  function renderFlowPreview(data) {
    state.flowPreview = data || null;
    const hint = $("flowPreviewHint");
    const meta = $("flowPreviewMeta");
    const promptBox = $("flowPreviewPrompt");
    const negWrap = $("flowPreviewNegWrap");
    const negBox = $("flowPreviewNeg");
    const lockBtn = $("btnFlowLockToInput");
    const lockDrawerBtn = $("btnFlowLockFromDrawer");
    const badge = $("flowModeBadge");
    const isEditMode = ["img2img", "inpaint", "edit"].includes(state.activeTab);

    if (!data || data.reason === "empty_prompt") {
      if (hint) {
        if (!state.flowAutoEnhance) hint.textContent = "已关闭自动扩写：点「开始生成」将原样直出你输入的文字。";
        else if (isEditMode) hint.textContent = "改图/重绘模式：默认尊重你的改图意图直通原指令，不乱加文生图模板。";
        else hint.textContent = "将自动补全画风/构图/动作/防乱码约束，保留原意（点击查看实际送模词）";
      }
      if (meta) meta.textContent = "";
      if (promptBox) promptBox.textContent = "";
      if (negWrap) negWrap.classList.add("hidden");
      if (lockBtn) lockBtn.classList.add("hidden");
      if (lockDrawerBtn) lockDrawerBtn.classList.add("hidden");
      return;
    }

    const applied = Boolean(data.applied);
    const reasonMap = {
      disabled: "已关闭 Flow 扩写 · 原样直出",
      edit_mode_passthrough: "改图/重绘模式 · 尊重原指令直通",
      already_detailed: "检测到长段详尽描述 · 原样直通不覆盖",
      short_bare_prompt: "短句已自动补全画风/构图/防乱码约束",
      bare_ip_prior: "裸特摄/英雄词已自动锁脸、补受击与防放射线",
      abstract_action_or_expr: "抽象动作/表情已拆解为可渲染微细节",
      sdxl_cjk_compile: "SDXL 中文已自动编译为英文标签与推荐负向词",
      needs_enrichment: "已自动补全构图与光影细节",
      forced: "已强制执行 Flow 扩写",
    };
    const reasonTxt = reasonMap[data.reason] || data.notes || (applied ? "已准备 Flow 扩写词" : "原样直通");
    if (hint) {
      hint.textContent = applied
        ? `✨ ${reasonTxt}（点击展开/锁定实际送模词）`
        : `${reasonTxt}`;
    }
    if (badge && state.flowAutoEnhance) {
      const llmInfo = _getActiveLlmDirectorLabel();
      if (data.llm_used) {
        badge.className = "flow-enhance-badge on";
        badge.textContent = data.engine === "flow_llm_sidecar" ? "🧠 LLM 副卡导演" : "🧠 LLM 导演";
      } else if (applied && !isEditMode) {
        badge.className = llmInfo.ready ? "flow-enhance-badge on" : "flow-enhance-badge warn";
        badge.textContent = llmInfo.ready ? `🧠 ${llmInfo.label}` : "离线防坑 · 未接 LLM";
      } else {
        badge.className = "flow-enhance-badge bypass";
        badge.textContent = isEditMode ? "改图意图路由" : "原样直通";
      }
    }
    if (meta) {
      const engTag = data.engine === "flow_llm_sidecar" ? "🧠 副卡 LLM 导演" : (data.engine === "flow_llm" ? "🧠 LLM 导演" : (data.engine === "flow_offline_fallback" ? "🛡️ 降级离线防坑" : (applied ? "🛡️ 离线防坑（未调 LLM）" : "原样送模")));
      const perf = data.llm_tps ? ` · ${data.llm_tps} tok/s` : "";
      const notesRaw = String(data.notes || "").trim();
      const notes = notesRaw && notesRaw !== reasonTxt && !notesRaw.includes(reasonTxt) && !(data.reason === "disabled" && notesRaw.includes("已关闭"))
        ? ` · ${notesRaw}`
        : "";
      const warns = Array.isArray(data.warnings) && data.warnings.length ? ` · ⚠️ ${data.warnings.join(" / ")}` : "";
      meta.textContent = `${engTag}${perf}：${reasonTxt}${notes}${warns}`;
    }
    if (promptBox) promptBox.textContent = data.prompt || data.raw_prompt || "";
    if (negWrap && negBox) {
      const curNeg = ($("negPromptInput") && $("negPromptInput").value.trim()) || "";
      const nextNeg = String(data.negative_prompt || "").trim();
      const showNeg = Boolean(applied && nextNeg && nextNeg !== curNeg);
      negWrap.classList.toggle("hidden", !showNeg);
      negBox.textContent = nextNeg;
    }
    if (lockBtn) lockBtn.classList.toggle("hidden", !applied);
    if (lockDrawerBtn) lockDrawerBtn.classList.toggle("hidden", !applied);
  }

  async function fetchFlowPreview(allowLlm = false) {
    const promptEl = $("promptInput");
    const rawPrompt = promptEl ? promptEl.value : "";
    if (!rawPrompt.trim()) {
      renderFlowPreview({ applied: false, reason: "empty_prompt", prompt: "", raw_prompt: "" });
      return null;
    }
    const seq = ++state.flowPreviewSeq;
    const sc = getActiveRuntimeScenario();
    const scId = (sc && sc.id) || state.selectedScenarioId;
    try {
      const res = await api("/api/prompt/flow-preview", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          prompt: rawPrompt,
          negative_prompt: $("negPromptInput") ? $("negPromptInput").value : "",
          scenario_id: scId,
          mode: state.activeTab || "txt2img",
          edit_intent: ["img2img", "inpaint", "edit"].includes(state.activeTab) ? (state.editIntent || "") : "",
          enabled: Boolean(state.flowAutoEnhance),
          allow_llm: Boolean(allowLlm),
          llm_source: ($("llmSourceSelect") && $("llmSourceSelect").value) || state.config.llm_source || "auto",
          style: ($("optStyleSelect") && $("optStyleSelect").value) || "auto",
          shot: ($("optShotSelect") && $("optShotSelect").value) || "auto",
          safety_mode: ($("optSafetySelect") && $("optSafetySelect").value) || "uncensored",
          text_free_poster: Boolean($("optTextFreePosterCheck") && $("optTextFreePosterCheck").checked),
        }),
      });
      if (seq !== state.flowPreviewSeq) return null;
      renderFlowPreview(res);
      return res;
    } catch (_e) {
      return null;
    }
  }

  function scheduleFlowPreview(delayMs = 260) {
    if (state.flowPreviewTimer) clearTimeout(state.flowPreviewTimer);
    if (delayMs <= 0) {
      state.flowPreviewTimer = null;
      return fetchFlowPreview();
    }
    state.flowPreviewTimer = setTimeout(() => {
      state.flowPreviewTimer = null;
      fetchFlowPreview();
    }, delayMs);
    return null;
  }

  function lockFlowPreviewToInput() {
    const pv = state.flowPreview;
    const promptEl = $("promptInput");
    const negEl = $("negPromptInput");
    if (!pv || !pv.applied || !pv.prompt || !promptEl) {
      toast("当前暂无需要锁定的扩写结果。", "info", 2400);
      return false;
    }
    state.lastPromptBeforeOptimize = { prompt: promptEl.value, negative: negEl ? negEl.value : "" };
    promptEl.value = pv.prompt;
    if (negEl && typeof pv.negative_prompt === "string" && pv.negative_prompt !== negEl.value) {
      negEl.value = pv.negative_prompt;
    }
    if ($("btnUndoOptimize")) $("btnUndoOptimize").classList.remove("hidden");
    updateNegPromptLabel();
    renderPromptGuard();
    scheduleFlowPreview(0);
    toast("已锁定扩写结果到输入框，可继续微调（随时可点「↩ 还原原句」）。", "ok", 3200);
    return true;
  }

  async function handleOptimizePrompt() {
    const promptEl = $("promptInput");
    const negEl = $("negPromptInput");
    const rawPrompt = (promptEl && promptEl.value || "").trim();
    if (!rawPrompt) {
      toast("请先输入简短想法或关键词（哪怕几个字也行），再点击一键优化。", "warn");
      if (promptEl) promptEl.focus();
      return;
    }
    const targetSc = getActiveRuntimeScenario();
    const targetScId = (targetSc && targetSc.id) || state.selectedScenarioId;
    if (state.runtimeStatus && state.runtimeStatus.ready && state.runtimeStatus.scenario_id && state.runtimeStatus.scenario_id !== state.selectedScenarioId) {
      toast(`已按当前云端在线模型 [${targetSc ? targetSc.title : targetScId}] 进行提示词优化。`, "info", 3800);
    }
    const btn = $("btnOptimizePrompt");
    if (btn) { btn.disabled = true; btn.textContent = "⏳ 优化中..."; }
    try {
      const res = await api("/api/prompt/optimize", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          prompt: rawPrompt,
          negative_prompt: negEl ? negEl.value : "",
          scenario_id: targetScId,
          mode: state.activeTab,
          edit_intent: ["img2img", "inpaint", "edit"].includes(state.activeTab) ? (state.editIntent || "") : "",
          style: ($("optStyleSelect") && $("optStyleSelect").value) || "auto",
          shot: ($("optShotSelect") && $("optShotSelect").value) || "auto",
          single_frame: Boolean(!$("optSingleFrameCheck") || $("optSingleFrameCheck").checked),
          preserve_human_face: Boolean(!$("optHumanFaceCheck") || $("optHumanFaceCheck").checked),
          explicit_limb_pose: Boolean(!$("optLimbPoseCheck") || $("optLimbPoseCheck").checked),
          safety_mode: ($("optSafetySelect") && $("optSafetySelect").value) || "uncensored",
          text_free_poster: Boolean($("optTextFreePosterCheck") && $("optTextFreePosterCheck").checked),
        }),
      });
      state.lastPromptBeforeOptimize = { prompt: promptEl.value, negative: negEl ? negEl.value : "" };
      promptEl.value = res.prompt || rawPrompt;
      if (negEl && typeof res.negative_prompt === "string") {
        negEl.value = res.negative_prompt;
      }
      updateNegPromptLabel();
      renderPromptGuard();
      if ($("btnUndoOptimize")) $("btnUndoOptimize").classList.remove("hidden");
      const noteBar = $("optNoteBar");
      if (noteBar) {
        const engineTag = res.engine === "llm" ? `🤖 LLM (${res.model || "外部"})` : (res.engine === "offline_fallback" ? "⚡ 离线兜底扩写" : "⚡ 离线结构化扩写");
        const warns = Array.isArray(res.warnings) && res.warnings.length ? `\n⚠️ ${res.warnings.join(" / ")}` : "";
        noteBar.textContent = `${engineTag}：${res.notes || "优化完成"}${warns}`;
        noteBar.classList.remove("hidden");
      }
      if (Array.isArray(res.warnings) && res.warnings.length) {
        toast(`⚠️ ${res.warnings[0]}`, "warn", 6000);
      } else {
        toast(res.engine === "llm" ? "已通过无审查 LLM 深度润色提示词！" : "已按当前模型完成提示词扩写（不满意可点「↩ 还原原句」）。", "ok", 4000);
      }
    } catch (e) {
      toast(`提示词优化失败: ${e.message}`, "error", 5000);
    } finally {
      if (btn) { btn.disabled = false; btn.textContent = "🪄 一键优化提示词"; }
    }
  }

  // ==================== 初始化 ====================
  async function init() {
    state.maskPainter = new window.MaskPainter($("baseCanvas"), $("maskCanvas"), {
      cursorEl: $("brushCursor"),
      onHistoryChange: (canU, canR) => {
        if ($("btnMaskUndo")) $("btnMaskUndo").disabled = !canU;
        if ($("btnMaskRedo")) $("btnMaskRedo").disabled = !canR;
      },
      onMaskChange: () => {
        state.pretintMaskB64 = null;
      },
    });
    if ($("zoomBaseCanvas") && $("zoomMaskCanvas")) {
      state.zoomMaskPainter = new window.MaskPainter($("zoomBaseCanvas"), $("zoomMaskCanvas"), {
        cursorEl: $("zoomBrushCursor"),
        onHistoryChange: (canU, canR) => {
          if ($("btnZoomUndo")) $("btnZoomUndo").disabled = !canU;
          if ($("btnZoomRedo")) $("btnZoomRedo").disabled = !canR;
        },
      });
    }

    const boot = await api("/api/bootstrap");
    state.config = boot.config || {};
    state.scenarios = boot.scenarios || [];
    populateCuratedLoras(boot.curated_loras || []);
    state.defaultScenarioId = boot.default_scenario_id || "qwen-image-21-turbo-uncensored";
    state.freeGpus = boot.free_gpus || ["T4"];
    state.proGpus = boot.pro_gpus || ["L4", "T4", "G4", "A100", "H100"];
    state.singleShapeGpus = boot.single_shape_gpus || ["G4", "H100", "L4"];
    state.selectedScenarioId = state.config.active_scenario || state.defaultScenarioId;
    state.flowAutoEnhance = state.config.flow_auto_enhance !== false;
    state.gallery = boot.gallery || [];

    $("modeSelect").value = state.config.preferred_mode || "free";
    $("strategySelect").value = state.config.acquire_strategy || "sequential";
    $("engineSelect").value = state.config.default_engine || "sd-cpp";
    $("queueRetryCheck").checked = state.config.queue_retry_on_no_gpu !== false;
    $("queueMaxMinInput").value = state.config.queue_max_minutes ?? 30;
    $("driveCacheCheck").checked = state.config.drive_cache_enabled !== false;
    syncIdleMinutesInput();
    syncSecretPlaceholders();
    if ($("forceRebuildCheck")) $("forceRebuildCheck").checked = Boolean(state.config.force_rebuild_engine);
    if ($("enableDitCacheCheck")) $("enableDitCacheCheck").checked = state.config.enable_dit_cache !== false;
    if ($("offloadPolicySelect")) {
      $("offloadPolicySelect").value = state.config.offload_policy || "auto";
      $("offloadPolicySelect").onchange = () => refreshVramAssessment();
    }
    if ($("promptLlmEnabledCheck")) $("promptLlmEnabledCheck").checked = Boolean(state.config.prompt_llm_enabled);
    if ($("promptLlmProtocol")) $("promptLlmProtocol").value = state.config.prompt_llm_protocol || "auto";
    if ($("promptLlmBaseUrl")) $("promptLlmBaseUrl").value = state.config.prompt_llm_base_url || "";
    if ($("promptLlmModel")) $("promptLlmModel").value = state.config.prompt_llm_model || "";
    if ($("llmSourceSelect")) $("llmSourceSelect").value = state.config.llm_source || "auto";
    if ($("llmSidecarModeSelect")) $("llmSidecarModeSelect").value = state.config.llm_sidecar_mode || "free";
    if ($("llmSidecarGpuSelect")) $("llmSidecarGpuSelect").value = state.config.llm_sidecar_gpu || "T4";
    if ($("llmSidecarModelSelect")) $("llmSidecarModelSelect").value = state.config.llm_sidecar_model || "qwen4_unbound";
    if (boot.llm_sidecar) renderLlmSidecarStatus(boot.llm_sidecar);
    if (boot.gemini_gateway) renderGeminiGatewayStatus(boot.gemini_gateway);
    bindGeminiGatewayControls();
    _initAccountSelectionsFromConfig();
    if ($("prebuiltUrlInput")) {
      $("prebuiltUrlInput").value = state.config.prebuilt_release_url_template
        || "https://github.com/deancyl/colab-image-studio/releases/download/prebuilt-sdcpp/sd-cpp-sm{arch}.tar.gz";
    }
    const bootWarmup = state.config.warmup_mode
      || (state.config.default_engine === "diffusers" ? "diffusers_zero_build" : "release_first");
    setWarmupMode(bootWarmup, false);

    api("/api/health").then((h) => {
      applyStaleBannerState(h);
    }).catch(() => {});

    if (boot.colab_cli && boot.colab_cli.outdated) {
      $("cliOutdatedBanner").classList.remove("hidden");
      $("cliOutdatedText").textContent =
        `检测到 colab-bridge 的 google-colab-cli 版本为 ${boot.colab_cli.version}（低于 ${boot.colab_cli.min_required}），建议升级以防 Colab 403 / G4 分配失败。`;
    }

    populateGpus();
    renderScenarioSelectors();
    applyScenarioDefaults(getSelectedScenario(), { silent: true });
    renderMagicTags();
    renderTelemetry(boot.status || {});
    renderGallery();
    // Privacy-first: keep preview stage empty on startup; do not auto-show the last generated image.
    refreshAccounts(false);

    // 导航与快捷交互绑定
    document.querySelectorAll("#mainNav .nav-tab").forEach((btn) => {
      btn.onclick = () => switchTab(btn.dataset.tab);
    });
    $("gpuPill").onclick = () => switchTab("compute");
    if ($("topModeBadge")) {
      $("topModeBadge").onclick = () => {
        switchTab("compute");
        const el = $("accountList");
        if (el) el.scrollIntoView({ behavior: "smooth", block: "center" });
      };
    }
    if ($("llmSidecarPill")) {
      $("llmSidecarPill").onclick = () => {
        switchTab("compute");
        const dr = $("promptLlmDrawer");
        if (dr) { dr.open = true; dr.scrollIntoView({ behavior: "smooth", block: "center" }); }
      };
    }
    if ($("btnFlowGotoLlm")) {
      $("btnFlowGotoLlm").onclick = () => {
        switchTab("compute");
        const dr = $("promptLlmDrawer");
        if (dr) { dr.open = true; dr.scrollIntoView({ behavior: "smooth", block: "center" }); }
      };
    }
    if ($("btnFlowLlmPreview")) {
      $("btnFlowLlmPreview").onclick = async () => {
        state.flowPreviewExpanded = true;
        if ($("flowPreviewDrawer")) $("flowPreviewDrawer").classList.remove("hidden");
        if ($("btnFlowTogglePreview")) $("btnFlowTogglePreview").textContent = "收起预览";
        const btn = $("btnFlowLlmPreview");
        btn.disabled = true; btn.textContent = "⏳ LLM 编译中...";
        try { await fetchFlowPreview(true); }
        finally { btn.disabled = false; btn.textContent = "🤖 用 LLM 预览"; }
      };
    }
    if ($("llmSourceSelect")) $("llmSourceSelect").onchange = () => syncFlowToggleUI();
    if ($("llmSidecarModeSelect")) {
      $("llmSidecarModeSelect").onchange = () => {
        const isPro = $("llmSidecarModeSelect").value === "pro";
        if ($("llmSidecarGpuSelect")) $("llmSidecarGpuSelect").value = isPro ? "L4" : "T4";
        renderSidecarAccountSelect();
      };
    }
    if ($("btnDeployLlmSidecar")) {
      $("btnDeployLlmSidecar").onclick = async () => {
        const scMode = ($("llmSidecarModeSelect") && $("llmSidecarModeSelect").value) || "free";
        const scAcc = ($("llmSidecarAccountSelect") && $("llmSidecarAccountSelect").value) || "";
        if (!scAcc) { toast("请先选择 1 个与生图主卡不重叠的空闲账号。", "warn"); return; }
        const scGpu = ($("llmSidecarGpuSelect") && $("llmSidecarGpuSelect").value) || (scMode === "pro" ? "L4" : "T4");
        const scModel = ($("llmSidecarModelSelect") && $("llmSidecarModelSelect").value) || "qwen4_unbound";
        if (scMode === "pro") {
          const ok = await confirmModal("启动 Pro LLM 副卡（会消耗 CCU）", `确定使用 Pro 账号「${scAcc}」启动 ${scGpu} 跑 ${scModel} 吗？（空闲 15 分钟自动释放，退出必止费）`);
          if (!ok) return;
        }
        try {
          const res = await api("/api/llm-sidecar/deploy", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              mode: scMode,
              gpu: scGpu,
              model_id: scModel,
              accounts: [scAcc],
              account_tiers: { [scAcc]: scMode },
            }),
          });
          if (res && res.status) renderLlmSidecarStatus(res.status);
          toast(`已发起 LLM 副卡部署（${scAcc} / ${scGpu}）`, "ok");
        } catch (e) {
          toast(`启动副卡失败: ${e.message}`, "error", 5500);
        }
      };
    }
    if ($("btnStopLlmSidecar")) {
      $("btnStopLlmSidecar").onclick = async () => {
        try {
          const res = await api("/api/llm-sidecar/stop", { method: "POST" });
          if (res && res.status) renderLlmSidecarStatus(res.status);
          toast("已释放 LLM 副卡。", "ok");
          refreshAccounts(false);
        } catch (e) {
          toast(`释放副卡失败: ${e.message}`, "error");
        }
      };
    }
    if ($("btnTestLlmSidecar")) {
      $("btnTestLlmSidecar").onclick = async () => {
        const btn = $("btnTestLlmSidecar");
        btn.disabled = true; btn.textContent = "测速中...";
        try {
          const res = await api("/api/llm-sidecar/test", { method: "POST" });
          if (res.ok) {
            const tps = res.timings && res.timings.predicted_per_second ? `${Number(res.timings.predicted_per_second).toFixed(1)} tok/s` : "";
            toast(`副卡正常！耗时 ${res.elapsed_ms || 0}ms ${tps}`, "ok", 4500);
          } else {
            toast(`副卡测速失败: ${res.error || "未知错误"}`, "error", 4500);
          }
        } catch (e) {
          toast(`副卡测速失败: ${e.message}`, "error", 4500);
        } finally {
          btn.disabled = false; btn.textContent = "测速";
        }
      };
    }
    if ($("btnProbeLocalLlm")) {
      $("btnProbeLocalLlm").onclick = async () => {
        const stEl = $("promptLlmTestStatus");
        if (stEl) stEl.textContent = "探测本机 18795/11434/1234/8080...";
        try {
          const res = await api("/api/prompt/llm-test", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ probe_local: true }),
          });
          if (res.ok && Array.isArray(res.found) && res.found.length) {
            const hit = res.found[0];
            if ($("promptLlmBaseUrl")) $("promptLlmBaseUrl").value = hit.base_url;
            if (hit.models && hit.models.length && $("promptLlmModel")) $("promptLlmModel").value = hit.models[0];
            if ($("promptLlmEnabledCheck")) $("promptLlmEnabledCheck").checked = true;
            if ($("llmSourceSelect")) $("llmSourceSelect").value = hit.base_url.includes(":18795") ? "gateway_18795" : "openai_api";
            syncFlowToggleUI();
            const clash = hit.account_conflict ? ` ⚠️ 与生图主卡同号 (${hit.active_account})！` : "";
            if (stEl) stEl.textContent = `✅ 发现 ${hit.label} (${hit.base_url})${clash}`;
            toast(`已探测到 ${hit.label}${clash}，记得点「保存全部设置」。`, hit.account_conflict ? "warn" : "ok", 5500);
          } else {
            if (stEl) stEl.textContent = "未探测到本机运行中的 18795/Ollama/LM Studio 服务";
            toast("未探测到本机 18795/Ollama 等服务，可直接使用上方「内置 LLM 副卡」。", "info", 4200);
          }
        } catch (e) {
          if (stEl) stEl.textContent = `探测失败: ${e.message}`;
        }
      };
    }
    $("quickScenarioSelect").onchange = (e) => selectScenario(e.target.value, true);
    $("modeSelect").onchange = () => { populateGpus(); renderAccounts(); syncIdleMinutesInput(); _syncTopModeBadge(); };
    $("gpuSelect").onchange = () => { syncHighMemOption(); refreshVramAssessment(); };
    document.querySelectorAll("#warmupModeGrid .warmup-card[data-warmup]").forEach((card) => {
      card.onclick = () => setWarmupMode(card.dataset.warmup, true);
      card.onkeydown = (e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          setWarmupMode(card.dataset.warmup, true);
        }
      };
    });
    $("engineSelect").onchange = () => {
      const eng = $("engineSelect").value;
      if (eng === "diffusers") setWarmupMode("diffusers_zero_build", false);
      else if (eng === "sd-cpp" && state.warmupMode === "diffusers_zero_build") setWarmupMode("release_first", false);
    };

    // 滑块与傻瓜质量预设联动
    document.querySelectorAll("#qualityPresets .ratio-btn[data-quality]").forEach((btn) => {
      btn.onclick = () => applyQualityPreset(btn.dataset.quality, { userTriggered: true });
    });
    $("widthSlider").oninput = (e) => setSize(parseInt(e.target.value, 10), parseInt($("heightSlider").value, 10));
    $("heightSlider").oninput = (e) => setSize(parseInt($("widthSlider").value, 10), parseInt(e.target.value, 10));
    $("stepsSlider").oninput = (e) => { $("stepsVal").textContent = e.target.value; updateParamSummary(); renderPromptGuard(); };
    $("cfgSlider").oninput = (e) => { $("cfgVal").textContent = Number(e.target.value).toFixed(1); updateParamSummary(); updateNegPromptLabel(); renderPromptGuard(); };
    if ($("samplerSelect")) $("samplerSelect").onchange = () => renderPromptGuard();
    if ($("schedulerSelect")) $("schedulerSelect").onchange = () => renderPromptGuard();
    $("batchSlider").oninput = (e) => { $("batchVal").textContent = `${e.target.value} 张`; };
    $("strengthSlider").oninput = (e) => { $("strengthVal").textContent = Number(e.target.value).toFixed(2); };

    document.querySelectorAll("#ratioPills .ratio-btn[data-w]").forEach((btn) => {
      btn.onclick = () => setSize(parseInt(btn.dataset.w, 10), parseInt(btn.dataset.h, 10));
    });
    $("btnSwapWH").onclick = () => setSize(parseInt($("heightSlider").value, 10), parseInt($("widthSlider").value, 10));

    // 提示词、优化器与标签
    if ($("flowAutoEnhanceCheck")) {
      $("flowAutoEnhanceCheck").checked = Boolean(state.flowAutoEnhance);
      $("flowAutoEnhanceCheck").onchange = (e) => {
        state.flowAutoEnhance = Boolean(e.target.checked);
        syncFlowToggleUI();
        persistFlowAutoEnhance(state.flowAutoEnhance);
        renderPromptGuard();
        scheduleFlowPreview(0);
        toast(state.flowAutoEnhance ? "已开启 ✨ Flow 智能扩写（仅短句/风险词自动增强）" : "已关闭 Flow 自动扩写：将原样直出你输入的文字。", "info", 2600);
      };
    }
    if ($("btnFlowTogglePreview")) {
      $("btnFlowTogglePreview").onclick = () => {
        state.flowPreviewExpanded = !state.flowPreviewExpanded;
        if ($("flowPreviewDrawer")) $("flowPreviewDrawer").classList.toggle("hidden", !state.flowPreviewExpanded);
        $("btnFlowTogglePreview").textContent = state.flowPreviewExpanded ? "收起预览" : "查看实际送模词";
        if (state.flowPreviewExpanded) fetchFlowPreview();
      };
    }
    if ($("flowPreviewHint")) {
      $("flowPreviewHint").onclick = () => {
        if (!state.flowAutoEnhance) return;
        state.flowPreviewExpanded = !state.flowPreviewExpanded;
        if ($("flowPreviewDrawer")) $("flowPreviewDrawer").classList.toggle("hidden", !state.flowPreviewExpanded);
        if ($("btnFlowTogglePreview")) $("btnFlowTogglePreview").textContent = state.flowPreviewExpanded ? "收起预览" : "查看实际送模词";
        if (state.flowPreviewExpanded) fetchFlowPreview();
      };
    }
    if ($("btnFlowLockToInput")) $("btnFlowLockToInput").onclick = () => lockFlowPreviewToInput();
    if ($("btnFlowLockFromDrawer")) $("btnFlowLockFromDrawer").onclick = () => lockFlowPreviewToInput();
    if ($("btnCopyFlowPreview")) {
      $("btnCopyFlowPreview").onclick = () => {
        const text = (state.flowPreview && state.flowPreview.prompt) || ($("flowPreviewPrompt") && $("flowPreviewPrompt").textContent) || "";
        if (!text) return;
        navigator.clipboard.writeText(text);
        toast("已复制实际送模提示词。", "ok", 2000);
      };
    }
    ["optStyleSelect", "optShotSelect", "optSafetySelect", "optTextFreePosterCheck"].forEach((id) => {
      if ($(id)) $(id).onchange = () => scheduleFlowPreview(100);
    });
    if ($("btnOptimizePrompt")) $("btnOptimizePrompt").onclick = () => handleOptimizePrompt();
    if ($("btnUndoOptimize")) {
      $("btnUndoOptimize").onclick = () => {
        if (!state.lastPromptBeforeOptimize) return;
        $("promptInput").value = state.lastPromptBeforeOptimize.prompt;
        $("negPromptInput").value = state.lastPromptBeforeOptimize.negative;
        updateNegPromptLabel();
        renderPromptGuard();
        scheduleFlowPreview(0);
        state.lastPromptBeforeOptimize = null;
        $("btnUndoOptimize").classList.add("hidden");
        if ($("optNoteBar")) $("optNoteBar").classList.add("hidden");
        toast("已还原为优化前的原始提示词。", "info", 2400);
      };
    }
    if ($("btnToggleOptOptions")) $("btnToggleOptOptions").onclick = () => $("optOptionsPanel").classList.toggle("hidden");
    document.querySelectorAll("#keepClauseBar [data-keep]").forEach((chip) => {
      chip.onclick = () => {
        const ta = $("promptInput");
        const clause = chip.dataset.keep || "";
        if (!ta || !clause || ta.value.includes(clause)) return;
        const cur = ta.value.trim();
        ta.value = cur ? `${cur.replace(/[，,;；]+$/, "")}，${clause}` : clause;
        ta.dispatchEvent(new Event("input", { bubbles: true }));
        ta.focus();
      };
    });
    $("btnToggleTags").onclick = () => $("magicTagsPanel").classList.toggle("hidden");
    $("promptInput").oninput = () => { hideOptNoteBar(); schedulePromptGuard(120); scheduleFlowPreview(260); };
    if (typeof $("promptInput").addEventListener === "function") {
      $("promptInput").addEventListener("paste", () => {
        setTimeout(() => {
          const rep = schedulePromptGuard(0);
          scheduleFlowPreview(120);
          if (rep && rep.hasInlineNeg) {
            toast("检测到粘贴内容含「NEGATIVE PROMPT:」段落，建议点击下方提示条一键剥离！", "warn", 5000);
          }
        }, 0);
      });
    }
    $("negPromptInput").oninput = () => { updateNegPromptLabel(); schedulePromptGuard(120); scheduleFlowPreview(260); };
    $("btnClearPrompt").onclick = () => {
      $("promptInput").value = "";
      state.lastPromptBeforeOptimize = null;
      state.lastPromptBeforeGuardFix = null;
      if ($("btnUndoOptimize")) $("btnUndoOptimize").classList.add("hidden");
      hideOptNoteBar();
      renderPromptGuard();
      scheduleFlowPreview(0);
    };
    $("btnFillNegPreset").onclick = () => {
      hideOptNoteBar();
      const sc = getActiveRuntimeScenario();
      const negEl = $("negPromptInput");
      const curNeg = negEl ? negEl.value.trim() : "";
      const curCfg = Number($("cfgSlider") ? $("cfgSlider").value : (sc && sc.default_cfg != null ? sc.default_cfg : 1.0));
      if (state.activeTab === "edit") {
        if (curNeg && negEl) {
          negEl.value = "";
          updateNegPromptLabel();
          toast("已清空指令改图模式下的残留负向词。", "ok", 2800);
        } else {
          toast("指令改图模式下建议留空负向词，以免压制改图执行度。", "info", 3800);
        }
        return;
      }
      if (sc && sc.prompt_lang === "bilingual_llm" && curCfg <= 1.2) {
        if (curNeg && negEl) {
          negEl.value = "";
          updateNegPromptLabel();
          toast("当前 CFG ≤ 1.2 下模型会忽略负向词，已为你清空残留内容。", "ok", 3500);
        } else {
          toast("当前 CFG ≤ 1.2 下模型会忽略负向词，无需填写（已保持清空）。", "info", 3800);
        }
        return;
      }
      if (sc && sc.family === "moss") {
        if (curNeg && negEl) {
          negEl.value = "";
          updateNegPromptLabel();
          renderPromptGuard();
          toast("已清空 MOSS 负向词（实测留空画质最稳）。", "ok", 3200);
        } else if (negEl) {
          negEl.value = DEFAULT_MOSS_NEG_PRESET;
          updateNegPromptLabel();
          renderPromptGuard();
          toast("提醒：MOSS 实测留空负向词画质最稳！长中文负向词易引发噪点崩坏；已改填官方精简 4 词英文版，再点一次即可清空。", "warn", 6000);
        }
        return;
      }
      if (sc && sc.prompt_lang === "bilingual_llm") {
        if (curNeg && negEl) {
          negEl.value = "";
          updateNegPromptLabel();
          renderPromptGuard();
          toast("已清空负向词（bilingual_llm 模型留空通常更稳）。", "ok", 3000);
        } else if (negEl) {
          negEl.value = sc.default_negative || DEFAULT_ZH_NEG_PRESET;
          updateNegPromptLabel();
          renderPromptGuard();
          toast("已填入精简负向词（若发现画面发灰/噪点重，再点一次即可清空）。", "info", 3800);
        }
        return;
      }
      if (negEl) {
        negEl.value = (sc && sc.default_negative) || DEFAULT_NEG_PRESET;
        updateNegPromptLabel();
        renderPromptGuard();
      }
    };
    $("btnRandomSeed").onclick = () => { $("seedInput").value = "-1"; };
    $("btnReuseLastSeed").onclick = () => { if (state.lastSeed >= 0) $("seedInput").value = String(state.lastSeed); };

    if ($("civitaiKeyInput")) $("civitaiKeyInput").oninput = () => updateCivitaiGuideBanner();
    if ($("customModelSource")) $("customModelSource").oninput = () => updateCivitaiGuideBanner();
    if ($("btnOpenCivitaiKeyPage")) {
      $("btnOpenCivitaiKeyPage").onclick = async () => {
        try {
          await api("/api/system/open-url", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ url: "https://civitai.com/user/account" }),
          });
        } catch (e) {
          toast(`打开链接失败: ${e.message}`, "error");
        }
      };
    }
    if ($("btnFocusCivitaiInput")) {
      $("btnFocusCivitaiInput").onclick = () => {
        const el = $("civitaiKeyInput");
        if (el) { el.scrollIntoView({ behavior: "smooth", block: "center" }); el.focus(); }
      };
    }
    const _bindClearSecret = (btnId, flagName, inputId, label) => {
      if (!$(btnId)) return;
      $(btnId).onclick = async () => {
        const ok = await confirmModal(`清除 ${label}`, `确定要清除本地保存的 ${label} 吗？`);
        if (!ok) return;
        try {
          const res = await api("/api/config", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ [flagName]: true }),
          });
          if (res && res.config) state.config = res.config;
          if ($(inputId)) $(inputId).value = "";
          syncSecretPlaceholders();
          toast(`已清除本地 ${label}。`, "ok", 2500);
        } catch (e) {
          toast(`清除失败: ${e.message}`, "error");
        }
      };
    };

    function renderGeminiGatewayStatus(gw) {
      if (!gw || typeof gw !== "object") return;
      state.geminiGatewayStatus = gw;
      const badge = $("geminiGwStatusBadge");
      if (badge) {
        if (gw.ready) {
          const cnt = gw.keys_enabled || (gw.fallback_key_active ? 1 : 0);
          badge.textContent = `就绪 · ${cnt} 个可用 Key${gw.cooling_slots ? ` · ${gw.cooling_slots} 冷却中` : ""}`;
          badge.style.color = "var(--ok, #4ade80)";
        } else {
          badge.textContent = "待配置 Key";
          badge.style.color = "";
        }
      }
      if ($("geminiGwUpstreamUrl") && !document.activeElement?.isSameNode($("geminiGwUpstreamUrl"))) {
        $("geminiGwUpstreamUrl").value = gw.upstream_url || "https://generativelanguage.googleapis.com";
      }
      if ($("geminiGwDefaultModel") && !document.activeElement?.isSameNode($("geminiGwDefaultModel"))) {
        $("geminiGwDefaultModel").value = gw.default_model || "gemini-3.5-flash-lite";
      }
      const listEl = $("geminiGwKeyList");
      if (listEl) {
        listEl.innerHTML = "";
        const keys = Array.isArray(gw.keys) ? gw.keys : [];
        if (!keys.length) {
          const empty = document.createElement("div");
          empty.className = "muted-text";
          empty.textContent = gw.fallback_key_active
            ? "当前正复用下方「外部 LLM API Key」；也可在此添加多个 Key 开启轮询池。"
            : "密钥池暂无 Key，请在上方粘贴 Google AI Studio API Key 或自建反代伪 Key。";
          listEl.appendChild(empty);
        } else {
          keys.forEach((k) => {
            const row = document.createElement("div");
            row.style.cssText = "display:flex;align-items:center;gap:8px;padding:4px 8px;border:1px solid rgba(255,255,255,0.08);border-radius:6px;font-size:12px;";
            const lbl = document.createElement("span");
            lbl.textContent = `${k.label} (${k.masked})`;
            lbl.style.flex = "1";
            const cdKeys = Object.keys(k.cooling || {});
            if (cdKeys.length) {
              const cd = document.createElement("span");
              cd.className = "muted-text";
              cd.textContent = `冷却 ${cdKeys.length}`;
              row.appendChild(cd);
            }
            const chk = document.createElement("input");
            chk.type = "checkbox";
            chk.checked = Boolean(k.enabled);
            chk.title = "启用/禁用该 Key";
            chk.onchange = async () => {
              try {
                const r = await api(`/api/gemini-gateway/keys/${encodeURIComponent(k.id)}`, {
                  method: "PATCH",
                  headers: { "Content-Type": "application/json" },
                  body: JSON.stringify({ enabled: chk.checked }),
                });
                if (r && r.status) renderGeminiGatewayStatus(r.status);
              } catch (e) { toast(`更新失败: ${e.message}`, "error"); }
            };
            const del = document.createElement("button");
            del.type = "button";
            del.className = "btn xs ghost";
            del.textContent = "删除";
            del.onclick = async () => {
              try {
                const r = await api(`/api/gemini-gateway/keys/${encodeURIComponent(k.id)}`, { method: "DELETE" });
                if (r && r.status) renderGeminiGatewayStatus(r.status);
                toast("已删除该 Key", "ok", 2000);
              } catch (e) { toast(`删除失败: ${e.message}`, "error"); }
            };
            row.prepend(chk);
            row.insertBefore(lbl, row.childNodes[1]);
            row.appendChild(del);
            listEl.appendChild(row);
          });
        }
      }
      const rules = (gw.prompt_rules && typeof gw.prompt_rules === "object") ? gw.prompt_rules : {};
      const targetKey = ($("geminiGwRuleModel") && $("geminiGwRuleModel").value.trim()) || "*";
      const rule = rules[targetKey];
      if (rule && $("geminiGwRuleContent") && !document.activeElement?.isSameNode($("geminiGwRuleContent"))) {
        $("geminiGwRuleContent").value = rule.content || "";
        if ($("geminiGwRuleMode")) $("geminiGwRuleMode").value = rule.mode || "prepend";
        if ($("geminiGwRuleEnabled")) $("geminiGwRuleEnabled").checked = Boolean(rule.enabled);
      }
    }

    function bindGeminiGatewayControls() {
      if ($("btnGeminiGwSaveConfig")) {
        $("btnGeminiGwSaveConfig").onclick = async () => {
          const up = ($("geminiGwUpstreamUrl") && $("geminiGwUpstreamUrl").value.trim()) || "https://generativelanguage.googleapis.com";
          const md = ($("geminiGwDefaultModel") && $("geminiGwDefaultModel").value.trim()) || "gemini-3.5-flash-lite";
          try {
            const r = await api("/api/gemini-gateway/config", {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ upstream_url: up, default_model: md }),
            });
            if (r && r.status) renderGeminiGatewayStatus(r.status);
            if ($("geminiGwConfigStatus")) $("geminiGwConfigStatus").textContent = "已保存";
            toast("内置 Gemini 网关配置已保存。", "ok", 2200);
          } catch (e) { toast(`保存失败: ${e.message}`, "error"); }
        };
      }
      if ($("btnGeminiGwResetOfficial")) {
        $("btnGeminiGwResetOfficial").onclick = () => {
          if ($("geminiGwUpstreamUrl")) $("geminiGwUpstreamUrl").value = "https://generativelanguage.googleapis.com";
          if ($("geminiGwDefaultModel")) $("geminiGwDefaultModel").value = "gemini-3.5-flash-lite";
          toast("已恢复官方地址与 gemini-3.5-flash-lite，点「保存网关地址与模型」生效。", "info", 3000);
        };
      }
      if ($("btnGeminiGwAddKey")) {
        $("btnGeminiGwAddKey").onclick = async () => {
          const key = ($("geminiGwKeyInput") && $("geminiGwKeyInput").value.trim()) || "";
          const label = ($("geminiGwKeyLabel") && $("geminiGwKeyLabel").value.trim()) || "";
          if (!key) { toast("请粘贴 API Key 或代理伪 Key。", "warn"); return; }
          try {
            const r = await api("/api/gemini-gateway/keys", {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ key, label }),
            });
            if ($("geminiGwKeyInput")) $("geminiGwKeyInput").value = "";
            if ($("geminiGwKeyLabel")) $("geminiGwKeyLabel").value = "";
            if (r && r.status) renderGeminiGatewayStatus(r.status);
            toast("已添加到内置网关密钥池。", "ok", 2200);
          } catch (e) { toast(`添加失败: ${e.message}`, "error"); }
        };
      }
      if ($("btnGeminiGwRefreshModels")) {
        $("btnGeminiGwRefreshModels").onclick = async () => {
          try {
            const r = await api("/api/gemini-gateway/models", { method: "POST" });
            if (r && r.ok) {
              const list = $("promptLlmModelList");
              if (list) {
                list.innerHTML = "";
                (r.models || []).forEach((m) => {
                  const opt = document.createElement("option");
                  opt.value = m;
                  list.appendChild(opt);
                });
              }
              toast(`已拉取 ${(r.models || []).length} 个 Gemini 可用模型（零生成配额消耗）。`, "ok", 3000);
            } else {
              toast(`拉取失败: ${(r && r.error) || "未知错误"}`, "error", 4500);
            }
          } catch (e) { toast(`拉取失败: ${e.message}`, "error"); }
        };
      }
      if ($("btnGeminiGwFillTemplate")) {
        $("btnGeminiGwFillTemplate").onclick = () => {
          const tpl = (state.geminiGatewayStatus && state.geminiGatewayStatus.nsfw_template) || "";
          if ($("geminiGwRuleContent") && tpl) $("geminiGwRuleContent").value = tpl;
          if ($("geminiGwRuleEnabled")) $("geminiGwRuleEnabled").checked = true;
          toast("已填入 NSFW 绘图优化模板，点「保存注入规则」生效。", "info", 3000);
        };
      }
      if ($("btnGeminiGwSaveRule")) {
        $("btnGeminiGwSaveRule").onclick = async () => {
          const modelKey = ($("geminiGwRuleModel") && $("geminiGwRuleModel").value.trim()) || "*";
          const mode = ($("geminiGwRuleMode") && $("geminiGwRuleMode").value) || "prepend";
          const enabled = Boolean($("geminiGwRuleEnabled") && $("geminiGwRuleEnabled").checked);
          const content = ($("geminiGwRuleContent") && $("geminiGwRuleContent").value) || "";
          const existing = (state.geminiGatewayStatus && state.geminiGatewayStatus.prompt_rules) ? { ...state.geminiGatewayStatus.prompt_rules } : {};
          existing[modelKey] = { enabled, mode, content };
          try {
            const r = await api("/api/gemini-gateway/prompts", {
              method: "PUT",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ models: existing }),
            });
            if (r && r.ok) {
              if (state.geminiGatewayStatus) state.geminiGatewayStatus.prompt_rules = r.models;
              if ($("geminiGwRuleStatus")) $("geminiGwRuleStatus").textContent = "已保存";
              toast(`已保存 [${modelKey}] 的提示词注入规则。`, "ok", 2500);
            }
          } catch (e) { toast(`保存规则失败: ${e.message}`, "error"); }
        };
      }
    }
    _bindClearSecret("btnClearCivitaiKey", "clear_civitai_api_key", "civitaiKeyInput", "Civitai API Key");
    _bindClearSecret("btnClearHfToken", "clear_hf_token", "hfTokenInput", "HuggingFace Token");
    _bindClearSecret("btnClearPromptLlmKey", "clear_prompt_llm_api_key", "promptLlmApiKey", "LLM API Key");
    document.querySelectorAll("[data-llm-preset]").forEach((btn) => {
      btn.onclick = () => {
        const url = btn.dataset.llmPreset || "";
        const model = btn.dataset.llmModel || "";
        const kind = btn.dataset.llmKind || "local";
        const proto = btn.dataset.llmProtocol || "auto";
        if ($("promptLlmBaseUrl")) $("promptLlmBaseUrl").value = url;
        if ($("promptLlmProtocol")) $("promptLlmProtocol").value = proto;
        if (model && $("promptLlmModel")) $("promptLlmModel").value = model;
        if ($("promptLlmEnabledCheck")) $("promptLlmEnabledCheck").checked = true;
        const hint = kind === "cloud"
          ? (proto === "gemini"
            ? `已填入 Google AI Studio 预设（${url} · 原生 BLOCK_NONE），可改填自建反代地址与 API/伪 Key 后测试并保存。`
            : `已填入云端预设（${url}），请填写 API Key 后点「测试连接 & 拉取模型」并保存设置。`)
          : `已填入本地离线预设 ${url}，请点击「测试连接 & 拉取模型」并保存设置。`;
        toast(hint, "info", 4200);
      };
    });
    if ($("btnTestPromptLlm")) {
      $("btnTestPromptLlm").onclick = async () => {
        const baseUrl = ($("promptLlmBaseUrl") && $("promptLlmBaseUrl").value.trim()) || "";
        const apiKey = ($("promptLlmApiKey") && $("promptLlmApiKey").value.trim()) || "";
        const protocol = ($("promptLlmProtocol") && $("promptLlmProtocol").value) || "auto";
        const stEl = $("promptLlmTestStatus");
        if (!baseUrl) { toast("请先填写 API Base URL 或点上方本地快捷预设。", "warn"); return; }
        if (stEl) stEl.textContent = "测试中...";
        try {
          const res = await api("/api/prompt/llm-test", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ base_url: baseUrl, api_key: apiKey, protocol }),
          });
          if (res.ok) {
            const list = $("promptLlmModelList");
            if (list) {
              list.innerHTML = "";
              (res.models || []).forEach((m) => {
                const opt = document.createElement("option");
                opt.value = m;
                list.appendChild(opt);
              });
            }
            if ($("promptLlmModel") && !$("promptLlmModel").value.trim() && res.models && res.models.length) {
              $("promptLlmModel").value = res.models[0];
            }
            if (stEl) stEl.textContent = `✅ 连接成功，发现 ${(res.models || []).length} 个模型`;
            toast(`LLM 连接成功，已拉取 ${(res.models || []).length} 个可用模型。`, "ok");
          } else {
            if (stEl) stEl.textContent = `❌ ${res.error || "连接失败"}`;
            toast(`LLM 测试失败: ${res.error || "连接失败"}`, "error", 5000);
          }
        } catch (e) {
          if (stEl) stEl.textContent = `❌ ${e.message}`;
          toast(`LLM 测试失败: ${e.message}`, "error", 5000);
        }
      };
    }

    // 拖拽与上传底图
    const handleFile = (file) => {
      if (!file) return;
      state.parentItemId = "";
      const reader = new FileReader();
      reader.onload = () => loadInitImageFromDataUrl(String(reader.result || ""));
      reader.readAsDataURL(file);
    };
    $("initImageFile").onchange = (e) => handleFile(e.target.files && e.target.files[0]);
    const dz = $("dropZone");
    dz.ondragover = (e) => { e.preventDefault(); dz.classList.add("dragover"); };
    dz.ondragleave = () => dz.classList.remove("dragover");
    dz.ondrop = (e) => {
      e.preventDefault();
      dz.classList.remove("dragover");
      if (e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files[0]) {
        handleFile(e.dataTransfer.files[0]);
      }
    };
    if (typeof document.addEventListener === "function") {
      document.addEventListener("paste", (e) => {
        const cd = e && e.clipboardData;
        if (!cd) return;
        let imgFile = null;
        if (cd.items && cd.items.length) {
          for (let i = 0; i < cd.items.length; i++) {
            const it = cd.items[i];
            if (it && it.kind === "file" && String(it.type || "").startsWith("image/")) {
              imgFile = typeof it.getAsFile === "function" ? it.getAsFile() : null;
              if (imgFile) break;
            }
          }
        }
        if (!imgFile && cd.files && cd.files.length) {
          for (let i = 0; i < cd.files.length; i++) {
            const f = cd.files[i];
            if (f && String(f.type || "").startsWith("image/")) {
              imgFile = f;
              break;
            }
          }
        }
        if (!imgFile) return;
        if (typeof e.preventDefault === "function") e.preventDefault();
        const isEditTab = ["img2img", "inpaint", "edit"].includes(state.activeTab);
        if (!isEditTab) switchTab("edit");
        handleFile(imgFile);
        toast(isEditTab ? "已从剪贴板载入底图。" : "已从剪贴板载入图片并切换至「指令改图」。", "ok", 2600);
      });
    }
    $("btnClearInitImg").onclick = () => {
      state.initImageB64 = null;
      state.initImageDataUrl = null;
      state.origInitImageB64 = null;
      state.origInitImageDataUrl = null;
      state.pretintMaskB64 = null;
      state.lastUploadDataUrl = null;
      state.parentItemId = "";
      setPretintUiState(false, "");
      $("initImgPreview").classList.add("hidden");
      $("dropPlaceholder").classList.remove("hidden");
      if (state.maskPainter) { state.maskPainter.clearMask(); state.maskPainter.hasImage = false; }
    };

    // 蒙版画笔与局部重绘选项
    $("brushSize").oninput = (e) => {
      const sz = parseInt(e.target.value, 10);
      if (state.maskPainter) state.maskPainter.brushSize = sz;
      if (state.zoomMaskPainter) state.zoomMaskPainter.brushSize = sz;
      if ($("zoomBrushSize")) $("zoomBrushSize").value = String(sz);
    };
    $("btnMaskEraser").onclick = () => {
      if (!state.maskPainter) return;
      state.maskPainter.eraser = !state.maskPainter.eraser;
      $("btnMaskEraser").textContent = `橡皮擦: ${state.maskPainter.eraser ? "开" : "关"}`;
    };
    if ($("btnMaskToolBrush")) $("btnMaskToolBrush").onclick = () => setMaskToolUI("brush");
    if ($("btnMaskToolEllipse")) $("btnMaskToolEllipse").onclick = () => setMaskToolUI("ellipse");
    if ($("btnMaskToolRect")) $("btnMaskToolRect").onclick = () => setMaskToolUI("rect");
    if ($("btnMaskInvert")) {
      $("btnMaskInvert").onclick = () => {
        if (!state.maskPainter || !state.maskPainter.hasImage) return toast("请先上传底图并绘制/框选区域。", "warn", 2200);
        state.maskPainter.invertMask(true);
        toast("已反转蒙版选区（白色为重绘区）。", "ok", 2200);
      };
    }
    document.querySelectorAll("#editIntentPills .intent-pill").forEach((btn) => {
      btn.onclick = () => applyEditIntent(btn.dataset.intent || "", { switchMode: true });
    });
    const advDrawer = $("advancedParamsDrawer");
    if (advDrawer && typeof advDrawer.addEventListener === "function") {
      const syncAdv = () => {
        const hint = $("advancedDrawerHint");
        if (hint) hint.textContent = advDrawer.open ? "点击收起" : "点击展开";
        const sum = typeof advDrawer.querySelector === "function" ? advDrawer.querySelector("summary") : null;
        if (sum && typeof sum.setAttribute === "function") sum.setAttribute("aria-expanded", advDrawer.open ? "true" : "false");
      };
      advDrawer.addEventListener("toggle", syncAdv);
      syncAdv();
    }
    if ($("btnMaskUndo")) $("btnMaskUndo").onclick = () => state.maskPainter && state.maskPainter.undo();
    if ($("btnMaskRedo")) $("btnMaskRedo").onclick = () => state.maskPainter && state.maskPainter.redo();
    if ($("inpaintBlurSlider")) {
      $("inpaintBlurSlider").oninput = (e) => { if ($("inpaintBlurVal")) $("inpaintBlurVal").textContent = `${e.target.value}px`; };
    }
    if ($("inpaintDilateSlider")) {
      $("inpaintDilateSlider").oninput = (e) => { if ($("inpaintDilateVal")) $("inpaintDilateVal").textContent = `${e.target.value}px`; };
    }
    if ($("btnApplyInpaintStrength")) {
      $("btnApplyInpaintStrength").onclick = () => {
        const val = state.inpaintRecStrength != null ? state.inpaintRecStrength : 0.50;
        if ($("strengthSlider")) $("strengthSlider").value = String(val);
        if ($("strengthVal")) $("strengthVal").textContent = Number(val).toFixed(2);
        toast(`已将重绘幅度设为推荐值 ${Number(val).toFixed(2)}。`, "ok", 2200);
      };
    }
    if ($("btnInpaintSwitchEdit")) {
      $("btnInpaintSwitchEdit").onclick = () => switchTab("edit");
    }
    if ($("btnMaskZoom") && $("maskZoomDialog") && state.zoomMaskPainter) {
      $("btnMaskZoom").onclick = async () => {
        if (!state.initImageDataUrl || !state.maskPainter) {
          toast("请先上传底图后再放大涂抹。", "warn", 2400);
          return;
        }
        await state.zoomMaskPainter.loadDataUrl(state.initImageDataUrl);
        const curMaskUrl = state.maskPainter.exportMaskDataUrl();
        if (curMaskUrl) await state.zoomMaskPainter.loadMaskDataUrl(curMaskUrl);
        state.zoomMaskPainter.brushSize = state.maskPainter.brushSize;
        state.zoomMaskPainter.eraser = state.maskPainter.eraser;
        if ($("zoomBrushSize")) $("zoomBrushSize").value = String(state.maskPainter.brushSize);
        if ($("btnZoomEraser")) $("btnZoomEraser").textContent = `橡皮擦: ${state.zoomMaskPainter.eraser ? "开" : "关"}`;
        $("maskZoomDialog").showModal();
      };
      if ($("zoomBrushSize")) {
        $("zoomBrushSize").oninput = (e) => {
          const sz = parseInt(e.target.value, 10);
          state.zoomMaskPainter.brushSize = sz;
          if (state.maskPainter) state.maskPainter.brushSize = sz;
          if ($("brushSize")) $("brushSize").value = String(sz);
        };
      }
      if ($("btnZoomEraser")) {
        $("btnZoomEraser").onclick = () => {
          state.zoomMaskPainter.eraser = !state.zoomMaskPainter.eraser;
          $("btnZoomEraser").textContent = `橡皮擦: ${state.zoomMaskPainter.eraser ? "开" : "关"}`;
        };
      }
      if ($("btnZoomUndo")) $("btnZoomUndo").onclick = () => state.zoomMaskPainter.undo();
      if ($("btnZoomRedo")) $("btnZoomRedo").onclick = () => state.zoomMaskPainter.redo();
      if ($("btnZoomClear")) $("btnZoomClear").onclick = () => state.zoomMaskPainter.clearMask();
      if ($("btnZoomDone")) {
        $("btnZoomDone").onclick = async () => {
          const zUrl = state.zoomMaskPainter.exportMaskDataUrl();
          if (zUrl && state.maskPainter) {
            state.pretintMaskB64 = null;
            await state.maskPainter.loadMaskDataUrl(zUrl);
          }
          $("maskZoomDialog").close();
        };
      }
    }
    if (typeof document.addEventListener === "function") {
      document.addEventListener("keydown", (e) => {
        if (state.activeTab !== "inpaint") return;
        if (!(e.ctrlKey || e.metaKey) || e.key.toLowerCase() !== "z") return;
        const tag = (e.target && e.target.tagName || "").toLowerCase();
        if (tag === "input" || tag === "textarea") return;
        const activePainter = ($("maskZoomDialog") && $("maskZoomDialog").open && state.zoomMaskPainter) ? state.zoomMaskPainter : state.maskPainter;
        if (!activePainter) return;
        e.preventDefault();
        if (e.shiftKey) activePainter.redo();
        else activePainter.undo();
      });
    }
    $("btnClearMask").onclick = () => {
      state.pretintMaskB64 = null;
      if ($("inpaintDilateSlider")) { $("inpaintDilateSlider").value = "4"; if ($("inpaintDilateVal")) $("inpaintDilateVal").textContent = "4px"; }
      if ($("inpaintBlurSlider")) { $("inpaintBlurSlider").value = "10"; if ($("inpaintBlurVal")) $("inpaintBlurVal").textContent = "10px"; }
      if (state.maskPainter) state.maskPainter.clearMask();
    };
    if ($("btnRestoreOrigImg")) {
      $("btnRestoreOrigImg").onclick = async () => {
        if (!state.origInitImageDataUrl || !state.origInitImageB64) return;
        state.initImageDataUrl = state.origInitImageDataUrl;
        state.initImageB64 = state.origInitImageB64;
        state.pretintMaskB64 = null;
        if ($("inpaintDilateSlider")) { $("inpaintDilateSlider").value = "4"; if ($("inpaintDilateVal")) $("inpaintDilateVal").textContent = "4px"; }
        if ($("inpaintBlurSlider")) { $("inpaintBlurSlider").value = "10"; if ($("inpaintBlurVal")) $("inpaintBlurVal").textContent = "10px"; }
        if ($("initImgPreview")) $("initImgPreview").src = state.origInitImageDataUrl;
        if (state.maskPainter && typeof state.maskPainter.loadDataUrl === "function") {
          await state.maskPainter.loadDataUrl(state.origInitImageDataUrl);
        }
        setPretintUiState(false, "");
        toast("已还原为原图并清空选区。", "info", 2400);
      };
    }
    if ($("btnAutoPretint")) {
      $("btnAutoPretint").onclick = async () => {
        const srcB64 = state.origInitImageB64 || state.initImageB64;
        if (!srcB64) {
          toast("请先上传参考底图后再一键换色。", "warn");
          return;
        }
        const btn = $("btnAutoPretint");
        btn.disabled = true;
        try {
          const sc = getActiveRuntimeScenario();
          const res = await api("/api/edit/pretint", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              image_b64: srcB64,
              source_color: $("pretintSrcColor") ? $("pretintSrcColor").value : "green",
              target_color: $("pretintDstColor") ? $("pretintDstColor").value : "burgundy",
              roi: $("pretintRoi") ? $("pretintRoi").value : "waist_to_hem",
              scenario_id: sc ? sc.id : "",
            }),
          });
          if (!res.matched_pixels) {
            toast("未检测到匹配色域像素，请调整原色或区域范围。", "warn", 4000);
            return;
          }
          const pretintUrl = `data:image/png;base64,${res.pretinted_image_b64}`;
          const maskUrl = `data:image/png;base64,${res.mask_image_b64}`;
          state.initImageB64 = res.pretinted_image_b64;
          state.initImageDataUrl = pretintUrl;
          state.pretintMaskB64 = res.mask_image_b64;
          if ($("initImgPreview")) $("initImgPreview").src = pretintUrl;
          if (state.maskPainter) {
            if (typeof state.maskPainter.setBaseDataUrl === "function") {
              await state.maskPainter.setBaseDataUrl(pretintUrl);
            } else if (typeof state.maskPainter.loadDataUrl === "function") {
              await state.maskPainter.loadDataUrl(pretintUrl);
            }
            if (typeof state.maskPainter.loadMaskDataUrl === "function") {
              await state.maskPainter.loadMaskDataUrl(maskUrl, false);
            }
          }
          const recStr = res.recommended && res.recommended.recommended_strength ? res.recommended.recommended_strength : 0.48;
          if ($("strengthSlider")) {
            $("strengthSlider").value = String(recStr);
            if ($("strengthVal")) $("strengthVal").textContent = Number(recStr).toFixed(2);
          }
          // Avoid double dilation/feathering halo on already-tightened pre-tint masks
          if ($("inpaintDilateSlider")) { $("inpaintDilateSlider").value = "0"; if ($("inpaintDilateVal")) $("inpaintDilateVal").textContent = "0px"; }
          if ($("inpaintBlurSlider")) { $("inpaintBlurSlider").value = "2"; if ($("inpaintBlurVal")) $("inpaintBlurVal").textContent = "2px"; }
          setPretintUiState(
            true,
            `✓ 已自动抠出 ${res.matched_pixels} 像素并调好重绘幅度 ${Number(recStr).toFixed(2)}。可直接点右上角「开始生成图像」；如需重选颜色，直接再点一次预览即可（始终基于原图重算）。`
          );
          toast(`已命中 ${res.matched_pixels} 像素！可直接点开始生成（推荐强度 ${recStr}）。`, "ok", 4500);
        } catch (err) {
          toast(`一键换色预览失败：${err.message}`, "error", 5000);
        } finally {
          btn.disabled = false;
        }
      };
    }

    // 大图灯箱 & 一键流转
    $("stageMainImg").onclick = () => {
      if (!state.currentStageItem) return;
      $("lightboxImg").src = state.currentStageItem.url;
      $("lightboxDialog").showModal();
    };
    $("btnCloseLightbox").onclick = () => $("lightboxDialog").close();
    $("btnSendImg2Img").onclick = () => state.currentStageItem && sendImageToTab(state.currentStageItem.url, "img2img");
    $("btnSendInpaint").onclick = () => state.currentStageItem && sendImageToTab(state.currentStageItem.url, "inpaint");
    $("btnSendEdit").onclick = () => state.currentStageItem && sendImageToTab(state.currentStageItem.url, "edit");
    $("btnCopyMeta").onclick = () => {
      navigator.clipboard.writeText($("stageMeta").textContent || "");
      toast("已复制本图完整生成参数。", "ok");
    };

    // OAuth 账号绑定向导与快捷多选
    $("btnTopBindAccount").onclick = openLoginDialog;
    $("btnBindAccount").onclick = openLoginDialog;
    $("btnLoginClose").onclick = () => $("loginDialog").close();
    $("btnLoginStart").onclick = async () => {
      $("loginStatusMsg").textContent = "正在生成 Google OAuth 授权链接...";
      try {
        const res = await api("/api/accounts/login/start", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ account_hint: $("loginHintInput").value.trim() || null, open_browser: true }),
        });
        const d = res.data || {};
        state.loginFlowId = d.flow_id || "";
        state.loginAuthUrl = d.auth_url || d.url || "";
        $("loginUrlBox").classList.toggle("hidden", !state.loginAuthUrl);
        $("loginStatusMsg").textContent = "请在浏览器中登录并允许授权，然后粘贴回调地址或授权码点击「完成绑定」。";
      } catch (e) {
        $("loginStatusMsg").textContent = `生成授权链接失败: ${e.message}`;
      }
    };
    $("btnOpenLoginUrl").onclick = () => openExternalUrl(state.loginAuthUrl);
    $("btnCopyLoginUrl").onclick = () => {
      if (state.loginAuthUrl) {
        navigator.clipboard.writeText(state.loginAuthUrl);
        toast("已复制 OAuth 授权链接", "ok");
      }
    };
    $("btnLoginFinish").onclick = async () => {
      const code = $("loginCodeInput").value.trim();
      if (!state.loginFlowId || !code) {
        toast("请先点击「1. 生成授权链接」并在浏览器完成后粘贴授权码。", "warn");
        return;
      }
      $("loginStatusMsg").textContent = "正在校验授权码并保存账号凭据...";
      try {
        await api("/api/accounts/login/finish", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            flow_id: state.loginFlowId,
            code,
            account: $("loginHintInput").value.trim() || null,
          }),
        });
        $("loginDialog").close();
        toast("Google 账号绑定成功！", "ok");
        refreshAccounts(true);
      } catch (e) {
        $("loginStatusMsg").textContent = `绑定失败: ${e.message}`;
      }
    };
    $("btnSelectAllAccounts").onclick = () => {
      const grp = ($("modeSelect") && $("modeSelect").value) === "pro" ? "pro" : "free";
      const set = grp === "pro" ? state.selectedAccountsPro : state.selectedAccountsFree;
      document.querySelectorAll(`#accountList input[type=checkbox][data-group="${grp}"]:not(:disabled)`).forEach((cb) => { cb.checked = true; set.add(cb.value); });
    };
    $("btnSelectOneAccount").onclick = () => {
      const grp = ($("modeSelect") && $("modeSelect").value) === "pro" ? "pro" : "free";
      const set = grp === "pro" ? state.selectedAccountsPro : state.selectedAccountsFree;
      set.clear();
      document.querySelectorAll(`#accountList input[type=checkbox][data-group="${grp}"]:not(:disabled)`).forEach((cb, i) => {
        cb.checked = i === 0;
        if (i === 0) set.add(cb.value);
      });
    };

    // Drive 前置权限检测与一键引导
    $("btnCheckDrive").onclick = () => checkDriveStatus(false);
    $("btnAutoEnableDrive").onclick = () => checkDriveStatus(true);
    $("btnDriveRecheck").onclick = () => checkDriveStatus(true);
    $("btnDriveOpenUrl").onclick = () => state.driveAction && openExternalUrl(state.driveAction.url);
    $("btnDriveEnableUrl").onclick = () => state.driveAction && openExternalUrl(state.driveAction.enable_url);

    // 排队立即重问 & 打开画廊文件夹
    $("btnRetryNow").onclick = async () => {
      const res = await api("/api/runtime/retry-now", { method: "POST" });
      toast(res.triggered ? "已立即触发下一轮 GPU 问卡！" : "当前未处于排队状态。", "info");
    };
    $("btnOpenGalleryFolder").onclick = async () => {
      try {
        await api("/api/system/open-folder", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({}),
        });
      } catch (e) {
        toast(`打开文件夹失败: ${e.message}`, "error");
      }
    };

    // 按钮动作
    $("btnQuickDeploy").onclick = () => handleDeploy(false);
    $("btnDeployFromCompute").onclick = () => handleDeploy(false);
    $("btnForceTakeover412").onclick = async () => {
      const ok = await confirmModal(
        "确认接管外部 Colab 运行时",
        "将先停止冲突账号上已有的外部 Colab 会话并重新分配 GPU，确定继续吗？"
      );
      if (ok) handleDeploy(true);
    };
    $("btnGenerate").onclick = () => handleGenerate();
    $("btnRunComfyJson").onclick = () => handleGenerate("comfy_workflow");
    $("btnAddLora").onclick = () => addLoraRow();
    if ($("btnAddCuratedLora")) {
      $("btnAddCuratedLora").onclick = () => {
        const sel = $("curatedLoraSelect");
        const idx = sel && sel.value !== "" ? parseInt(sel.value, 10) : -1;
        const item = (state.curatedLoras || [])[idx];
        if (!item) return toast("请先在下拉框选择一个精选 LoRA。", "warn", 2400);
        addLoraRow(item.name, item.weight, item.url || "");
        const mergeTokens = (el, rawAddition) => {
          if (!el || !rawAddition) return;
          const existing = el.value.split(/[,，]/).map((s) => s.trim()).filter(Boolean);
          const seen = new Set(existing.map((s) => s.toLowerCase()));
          const additions = String(rawAddition).split(/[,，]/).map((s) => s.trim()).filter(Boolean);
          for (const tok of additions) {
            const key = tok.toLowerCase();
            if (!seen.has(key)) {
              seen.add(key);
              existing.push(tok);
            }
          }
          el.value = existing.join(", ");
        };
        mergeTokens($("promptInput"), item.trigger_tags || "");
        mergeTokens($("negPromptInput"), item.recommended_negative || "");
        toast(`已填入 ${item.title}（权重 ${item.weight}，已自动补充触发词与防污染负向词）。`, "ok", 3600);
      };
    }
    $("btnRefreshAccounts").onclick = () => refreshAccounts(true);
    $("btnRefreshGallery").onclick = () => fetchFilteredGallery();
    if ($("gallerySearchInput")) {
      $("gallerySearchInput").oninput = () => {
        clearTimeout(galSearchTimer);
        galSearchTimer = setTimeout(() => fetchFilteredGallery(), 200);
      };
    }
    ["galleryScenarioFilter", "galleryModeFilter", "galleryTagFilter", "gallerySortSelect", "galleryFavOnlyCheck", "hideNsfwGalleryCheck"].forEach((id) => {
      if ($(id)) $(id).onchange = () => fetchFilteredGallery();
    });
    if ($("btnGallerySelectAll")) {
      $("btnGallerySelectAll").onclick = () => {
        state.gallery.forEach((it) => galSelected.add(it.id));
        renderGallery();
      };
    }
    if ($("btnGalleryClearSel")) {
      $("btnGalleryClearSel").onclick = () => {
        galSelected.clear();
        renderGallery();
      };
    }
    if ($("btnGalleryBatchDelete")) {
      $("btnGalleryBatchDelete").onclick = async () => {
        if (!galSelected.size) return;
        const ok = await confirmModal("批量删除本地图片", `确定永久删除所选的 ${galSelected.size} 张本地原图吗？此操作无法撤销。`);
        if (!ok) return;
        const res = await api("/api/gallery/batch-delete", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ ids: Array.from(galSelected) }),
        });
        galSelected.clear();
        await fetchFilteredGallery();
        toast(`已永久删除 ${res.deleted_count || 0} 张图片。`, "ok");
      };
    }
    if ($("btnGalleryBatchZip")) {
      $("btnGalleryBatchZip").onclick = async () => {
        if (!galSelected.size) return;
        const resp = await fetch("/api/gallery/batch-zip", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ ids: Array.from(galSelected) }),
        });
        if (!resp.ok) {
          toast("打包 ZIP 失败，请重试。", "error");
          return;
        }
        const blob = await resp.blob();
        const a = document.createElement("a");
        a.href = URL.createObjectURL(blob);
        a.download = `colab-image-studio-selected-${galSelected.size}.zip`;
        a.click();
        setTimeout(() => URL.revokeObjectURL(a.href), 1500);
        toast(`已打包导出 ${galSelected.size} 张原图与 metadata.json。`, "ok");
      };
    }
    if ($("btnGalleryCleanupOrphans")) {
      $("btnGalleryCleanupOrphans").onclick = async () => {
        const res = await api("/api/gallery/cleanup-orphans", { method: "POST" });
        await refreshGalleryStats();
        toast(`已清理 ${res.removed_count || 0} 个孤儿文件，释放 ${fmtBytes(res.freed_bytes || 0)}。`, "ok");
      };
    }
    if ($("btnSwitchEditModel")) {
      $("btnSwitchEditModel").onclick = () => {
        selectScenario("qwen-image-21-turbo-uncensored", true);
        toast("已切换为「Qwen-Image-2.1 Turbo」，如云端仍运行旧模型，请前往「云端算力与模型」页点击「启动 / 重新装载模型」。", "ok", 5000);
      };
    }
    if ($("btnRefreshStale")) {
      $("btnRefreshStale").onclick = () => window.location.reload();
    }
    if ($("btnDismissStale")) {
      $("btnDismissStale").onclick = () => {
        const key = getStaleDismissKey(state.lastStaleInfo);
        state.staleDismissedKey = key;
        try {
          window.sessionStorage.setItem(key, "1");
        } catch (_e) {}
        if ($("buildStaleBanner")) $("buildStaleBanner").classList.add("hidden");
      };
    }
    if ($("btnRestartFromStale")) {
      $("btnRestartFromStale").onclick = () => $("btnShutdown").click();
    }
    if ($("btnPosterOverlay")) {
      $("btnPosterOverlay").onclick = () => {
        const imgEl = $("stageMainImg");
        if (!imgEl || !imgEl.src || imgEl.classList.contains("hidden")) {
          toast("请先生成或选中一张底图。", "warn");
          return;
        }
        if (window.PosterOverlayStudio && typeof window.PosterOverlayStudio.open === "function") {
          window.PosterOverlayStudio.open(imgEl.src);
        }
      };
    }
    if ($("btnCompareBeforeAfter")) {
      $("btnCompareBeforeAfter").onclick = () => {
        const afterSrc = $("stageMainImg") && $("stageMainImg").src;
        const cur = state.currentStageItem;
        const parentRec = cur && cur.parent_id ? state.gallery.find((g) => g.id === cur.parent_id) : null;
        const beforeSrc = (parentRec && parentRec.url) || state.lastUploadDataUrl;
        const dlg = $("beforeAfterDialog");
        if (!afterSrc || !beforeSrc || !dlg) return;
        $("baBefore").src = beforeSrc;
        $("baAfter").src = afterSrc;
        $("baSlider").value = "50";
        $("baAfter").style.clipPath = "inset(0 50% 0 0)";
        $("baClose").onclick = () => dlg.close();
        $("baSlider").oninput = (ev) => {
          $("baAfter").style.clipPath = `inset(0 ${100 - Number(ev.target.value)}% 0 0)`;
        };
        dlg.showModal();
      };
    }
    $("rawLogCheck").onchange = rerenderAllLogs;
    $("btnCopyLogs").onclick = () => {
      const rawMode = $("rawLogCheck").checked;
      const text = state.logEntries.map((x) => `[${x.ts}] ${rawMode ? x.raw : x.plain}`).join("\n");
      navigator.clipboard.writeText(text || "(暂无日志)");
    };
    $("btnCopyApi").onclick = () => {
      const apiUrl = `${window.location.origin}/v1/images/generations`;
      navigator.clipboard.writeText(apiUrl);
      toast(`已复制 OpenAI 兼容生图 API 地址：${apiUrl}`, "ok");
    };
    $("btnReleaseGpu").onclick = async () => {
      const ds = (state.runtimeStatus && state.runtimeStatus.drive_sync) || {};
      const syncingWarn = ds.state === "syncing" ? `\n\n⚠️ 后台网盘缓存仍在同步（${ds.message || "上传中"}），立即释放将中断本次备份！` : "";
      const ok = await confirmModal("释放云端 GPU", `确定要立即停止并释放当前云端 Colab 运行时吗？${syncingWarn}`);
      if (!ok) return;
      const res = await api("/api/runtime/stop?release_colab=true", { method: "POST" });
      renderTelemetry(res.status);
    };
    $("btnShutdown").onclick = async () => {
      const ok = await confirmModal("安全退出", "退出前将自动释放云端 GPU 与后台桥接进程，确定退出吗？");
      if (!ok) return;
      await api("/api/system/shutdown", { method: "POST" });
      window.close();
    };
    $("btnSaveConfig").onclick = async () => {
      const modeVal = $("modeSelect").value;
      const idleVal = parseInt($("idleMinutesInput").value || (modeVal === "pro" ? "15" : "20"), 10);
      const cfgBody = {
        preferred_mode: modeVal,
        default_engine: $("engineSelect").value,
        warmup_mode: state.warmupMode || "release_first",
        force_rebuild_engine: Boolean($("forceRebuildCheck") && $("forceRebuildCheck").checked),
        enable_dit_cache: Boolean(!$("enableDitCacheCheck") || $("enableDitCacheCheck").checked),
        offload_policy: ($("offloadPolicySelect") && $("offloadPolicySelect").value) || "auto",
        prebuilt_release_url_template: ($("prebuiltUrlInput") && $("prebuiltUrlInput").value.trim()) || "",
        active_scenario: state.selectedScenarioId,
        acquire_strategy: $("strategySelect").value,
        queue_retry_on_no_gpu: $("queueRetryCheck").checked,
        queue_max_minutes: parseInt($("queueMaxMinInput").value || "30", 10),
        drive_cache_enabled: $("driveCacheCheck").checked,
        drive_cache_account: ($("driveCacheAccountSelect") && $("driveCacheAccountSelect").value) || "auto",
        selected_accounts: getSelectedAccountsWithTiers().accounts,
        selected_accounts_free: [...(state.selectedAccountsFree || [])],
        selected_accounts_pro: [...(state.selectedAccountsPro || [])],
        prompt_llm_enabled: Boolean($("promptLlmEnabledCheck") && $("promptLlmEnabledCheck").checked),
        prompt_llm_protocol: ($("promptLlmProtocol") && $("promptLlmProtocol").value) || "auto",
        prompt_llm_base_url: ($("promptLlmBaseUrl") && $("promptLlmBaseUrl").value.trim()) || "",
        prompt_llm_model: ($("promptLlmModel") && $("promptLlmModel").value.trim()) || "",
        gemini_gateway_upstream_url: ($("geminiGwUpstreamUrl") && $("geminiGwUpstreamUrl").value.trim()) || "",
        gemini_gateway_model: ($("geminiGwDefaultModel") && $("geminiGwDefaultModel").value.trim()) || "",
        llm_source: ($("llmSourceSelect") && $("llmSourceSelect").value) || "auto",
        llm_sidecar_mode: ($("llmSidecarModeSelect") && $("llmSidecarModeSelect").value) || "free",
        llm_sidecar_gpu: ($("llmSidecarGpuSelect") && $("llmSidecarGpuSelect").value) || "T4",
        llm_sidecar_model: ($("llmSidecarModelSelect") && $("llmSidecarModelSelect").value) || "qwen4_unbound",
        flow_auto_enhance: Boolean(state.flowAutoEnhance),
      };
      if (modeVal === "pro") cfgBody.pro_idle_stop_minutes = idleVal;
      else cfgBody.free_idle_stop_minutes = idleVal;
      const newCivitai = $("civitaiKeyInput").value.trim();
      const newHf = $("hfTokenInput").value.trim();
      const newLlmKey = ($("promptLlmApiKey") && $("promptLlmApiKey").value.trim()) || "";
      if (newCivitai) cfgBody.civitai_api_key = newCivitai;
      if (newHf) cfgBody.hf_token = newHf;
      if (newLlmKey) cfgBody.prompt_llm_api_key = newLlmKey;
      try {
        const res = await api("/api/config", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(cfgBody),
        });
        if (res && res.config) {
          state.config = res.config;
          syncSecretPlaceholders();
          $("civitaiKeyInput").value = "";
          $("hfTokenInput").value = "";
          if ($("promptLlmApiKey")) $("promptLlmApiKey").value = "";
        }
        toast("配置已原子保存到本地 config/config.json。", "ok");
      } catch (e) {
        toast(`保存配置失败: ${e.message}`, "error");
      }
    };

    setInterval(pollLoop, 2500);
  }

  window.addEventListener("DOMContentLoaded", init);
})();
