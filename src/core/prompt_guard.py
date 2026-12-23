"""Prompt active guard & risk inspection helpers (single source of truth for backend)."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

STANDARD_RATIO_SIZES: Dict[str, Tuple[int, int]] = {
    "1:1": (1024, 1024),
    "3:4": (896, 1152),
    "4:3": (1152, 896),
    "16:9": (1280, 768),
    "9:16": (768, 1280),
}

_INLINE_NEG_HEADER_RE = re.compile(
    r"(?im)^[ \t#*>\-\[\]【】]*(?:NEGATIVE[ \t]*PROMPT|NEGATIVE|负向提示词|负面提示词|反向提示词)[ \t]*[:：][ \t]*\r?\n?"
)
_LEADING_PROMPT_HEADER_RE = re.compile(
    r"(?i)^[ \t\r\n#*>\-\[\]【】]*(?:POSITIVE[ \t]*PROMPT|PROMPT|正向提示词|正面提示词)[ \t]*[:：][ \t]*\r?\n?"
)
_CJK_RE = re.compile(r"[\u4e00-\u9fff]")

_INLINE_NEGATED_ANATOMY_RE = re.compile(
    r"(?i)(?:"
    r"\b(?:no|without|avoid|free[ \t]+of|never)[ \t]+(?:(?:any|more)[ \t]+)?(?:extra|duplicated|malformed|deformed|missing|cropped|fused|mutated|bad|broken)[ \t]+(?:legs?|thighs?|arms?|limbs?|hands?|fingers?|digits?|feet|foot|toes?|anatomy)\b"
    r"|(?:不要|避免|禁止|不能有|切忌|去除|无)\s*(?:多余|重复|三条|多出|畸形|残缺|错误|融合)(?:的)?(?:腿|大腿|手臂|胳膊|手|手指|脚|脚趾|肢体)"
    r")"
)

_RATIO_CTX = (
    r"(?:vertical|horizontal|portrait|landscape|aspect[ \t]*ratio|ratio|composition|framing|wallpaper|"
    r"竖图|竖版|竖屏|横图|横屏|横版|宽屏|方图|壁纸|画幅|比例)"
)
_RATIO_TOKEN = r"(9[ \t]*[:：][ \t]*16|16[ \t]*[:：][ \t]*9|3[ \t]*[:：][ \t]*4|4[ \t]*[:：][ \t]*3|1[ \t]*[:：][ \t]*1)"
_ASPECT_CTX_BEFORE_RE = re.compile(rf"(?i){_RATIO_CTX}[^\n.;；。]{{0,24}}(?<![\d:]){_RATIO_TOKEN}(?![\d:])")
_ASPECT_CTX_AFTER_RE = re.compile(rf"(?i)(?<![\d:]){_RATIO_TOKEN}(?![\d:])[^\n.;；。]{{0,24}}{_RATIO_CTX}")

_COMPLEX_POSE_RE = re.compile(
    r"(?i)(?:one[ \t]+leg[\s\S]{0,120}(?:other|second)|crossed[ \t]+legs?|legs?[ \t]+crossed|"
    r"thigh[ \t]+slit|high[ \t]+slit|asymmetric[ \t]+slit|高开衩|开衩|交叉腿|翘二郎腿|叠腿|双腿交叉|两腿交叠)"
)
_LIMB_ANCHOR_RE = re.compile(
    r"(?i)(?:strictly[ \t]+two[ \t]+legs|two[ \t]+legs[ \t]+(?:total|only|visible)|only[ \t]+two[ \t]+legs|"
    r"严格保持两条腿|两条腿清晰分离|仅两条腿|恰好两条腿)"
)
_NSFW_INTENT_RE = re.compile(
    r"(?i)(?:\b(?:nude|naked|topless|nsfw|explicit|exposed[ \t]+breasts|exposed[ \t]+pussy|nipples|uncensored)\b|"
    r"赤裸|全裸|半裸|裸露|露胸|露点|无遮挡|明确成人.*裸)"
)
_ARMOR_PRIMING_RE = re.compile(
    r"(?i)(?:(?:torn|ripped|shredded|battle[- ]damaged)[ \t]+(?:bodysuit|armor|suit|catsuit|uniform)|"
    r"原本穿着的[^。.;；\n]{0,16}(?:战衣|紧身衣|装甲|制服)[^。.;；\n]{0,12}(?:撕裂|破损|剥落|划破))"
)
_CONTRADICTORY_THUMB_RE = re.compile(
    r"(?i)(?:拇指位于(?:正确)?内侧|大拇指朝内|thumbs?[ \t]+on[ \t]+the[ \t]+inside)"
)
_PALMS_FORWARD_RE = re.compile(
    r"(?i)(?:掌心朝前|掌心面向镜头|双手张开|双臂向两侧|palms?[ \t]+(?:facing[ \t]+)?forward|arms?[ \t]+(?:wide[ \t]+)?outspread)"
)
_HANDS_SEPARATED_ANCHOR_RE = re.compile(
    r"(?i)(?:arms?[ \t]+(?:wide[ \t]+)?apart|hands?[ \t]+separated|双手分离|双臂分开|双手分开)"
)
_SDXL_PORTRAIT_POSE_RE = re.compile(
    r"(?i)(?:\b(?:kneeling|sitting|boudoir|bed|thighs|legs[ \t]+spread|spread[ \t]+legs|full[ \t]+body)\b|"
    r"跪姿|坐在|私房|大腿|双腿分开)"
)
_HERO_IP_RE = re.compile(
    r"(?i)(?:奥特曼|机甲|假面|骑士|战士|英雄|皮套|铠甲|装甲|特摄|超人|cosplay|"
    r"\b(?:ultraman|kamen[ \t]+rider|mecha|superhero|knight|power[ \t]+ranger)\b)"
)
_HELMET_REQ_RE = re.compile(
    r"(?i)(?:戴头盔|戴着头盔|金属头套|蒙面|全遮面|面具遮脸|头套遮脸|helmet[ \t]+on|full[ \t]+helmet|wearing[ \t]+a?[ \t]*helmet|masked)"
)
_FACE_LOCK_RE = re.compile(
    r"(?i)(?:未戴[^。.;；\n]{0,10}头盔|不戴[^。.;；\n]{0,10}头盔|人类面容|精致[^。.;；\n]{0,8}面容|成年女性面容|露脸|"
    r"\b(?:unmasked|no[ \t]+helmet|bare[ \t]+face|beautiful[ \t]+(?:human|female|adult)[ \t]+face|human[ \t]+face)\b)"
)
_DETAIL_MARKER_RE = re.compile(
    r"(?i)(?:单幅|特写|全身|半身|俯拍|仰拍|光影|逆光|边缘光|伦勃朗|胶片|镜头|景深|虚化|85mm|35mm|50mm|"
    r"\b(?:sunrise|sunset|dawn|dusk|golden[ \t]+hour|mist|fog|morning[ \t]+light|daylight|moonlight|bokeh|cinematic|lighting|lens|depth[ \t]+of[ \t]+field|close-up|full[ \t]+body|upper[ \t]+body|rim[ \t]+light|film[ \t]+grain|masterpiece|best[ \t]+quality|photorealistic|single[ \t]+illustration|no[ \t]+comic)\b)"
)
_ABSTRACT_ACTION_OR_EXPR_RE = re.compile(
    r"(?i)(?:被.{0,12}(?:揍|打|击中|拳击|踢|踹|撞|扇|抽|砸|轰|拍飞|缚|捆绑|缠绕|束缚|按|压|抓|咬|追|凌辱)|"
    r"翻白眼|阿黑颜|高潮|吐舌|生无可恋|惊恐|\b(?:ahegao|rolling[ \t]+eyes|orgasm|punched|tentacle)\b)"
)


def inspect_prompt_sparsity(
    prompt: str,
    *,
    scenario: Optional[Dict[str, Any]] = None,
    mode: str = "txt2img",
) -> Dict[str, Any]:
    """Classify whether a txt2img prompt is bare/short or contains unanchored IP/action priors (SSOT for guard & compiler)."""
    sections = strip_inline_sections(prompt)
    clean = str(sections["cleaned_prompt"] or "").strip()
    cjk_count = len(_CJK_RE.findall(clean))
    en_words = len(re.findall(r"[A-Za-z0-9]+(?:'[A-Za-z]+)?", clean))
    clause_count = len([p for p in re.split(r"[,，;；。.\n]+", clean) if p.strip()])
    has_detail_markers = bool(_DETAIL_MARKER_RE.search(clean))
    has_hero_ip = bool(_HERO_IP_RE.search(clean))
    has_helmet_req = bool(_HELMET_REQ_RE.search(clean))
    has_face_lock = bool(_FACE_LOCK_RE.search(clean))
    has_abstract_core = bool(_ABSTRACT_ACTION_OR_EXPR_RE.search(clean))
    sc = scenario or {}
    prompt_lang = str(sc.get("prompt_lang") or "bilingual_llm").lower()

    is_empty = not clean
    is_short_bare = False
    if not is_empty and mode == "txt2img":
        if cjk_count >= 1:
            is_short_bare = (cjk_count <= 20 and en_words < 12) and (cjk_count <= 14 or not has_detail_markers)
        else:
            is_short_bare = (1 <= en_words <= 6) and not has_detail_markers

    has_bare_ip_prior = (
        not is_empty
        and mode == "txt2img"
        and has_hero_ip
        and not has_helmet_req
        and not has_face_lock
        and cjk_count < 60
        and en_words < 45
    )

    is_already_detailed = False
    if not is_empty and mode == "txt2img":
        if prompt_lang == "english_clip" and cjk_count == 0:
            is_already_detailed = (
                en_words >= 18
                or (clause_count >= 5 and en_words >= 12)
                or (en_words >= 8 and has_detail_markers)
            ) and not has_bare_ip_prior and not (has_abstract_core and en_words < 18)
        elif prompt_lang == "english_clip" and cjk_count >= 2:
            is_already_detailed = cjk_count >= 45 and clause_count >= 3
        else:
            is_already_detailed = (
                cjk_count >= 36
                or en_words >= 28
                or (clause_count >= 3 and (cjk_count >= 24 or len(clean) >= 60))
                or (cjk_count == 0 and en_words >= 8 and has_detail_markers)
            ) and not ("阿黑颜" in clean and cjk_count < 60)

    return {
        "clean": clean,
        "cjk_count": cjk_count,
        "en_words": en_words,
        "clause_count": clause_count,
        "has_detail_markers": has_detail_markers,
        "has_abstract_core": has_abstract_core,
        "is_short_bare": is_short_bare,
        "has_bare_ip_prior": has_bare_ip_prior,
        "is_already_detailed": is_already_detailed,
    }


def strip_leading_prompt_label(prompt: str) -> Tuple[str, bool]:
    """Strip a standalone leading `PROMPT:` / `正向提示词：` header from the very start."""
    raw = str(prompt or "")
    m = _LEADING_PROMPT_HEADER_RE.match(raw)
    if not m:
        return raw, False
    return raw[m.end() :].lstrip("\r\n"), True


def strip_inline_sections(prompt: str) -> Dict[str, Any]:
    """Detect and split inline `NEGATIVE PROMPT:` block and leading `PROMPT:` header."""
    raw = str(prompt or "")
    neg_match = _INLINE_NEG_HEADER_RE.search(raw)
    has_inline_neg = neg_match is not None
    inline_neg_text = ""
    positive_part = raw
    if neg_match is not None:
        positive_part = raw[: neg_match.start()].rstrip()
        inline_neg_text = raw[neg_match.end() :].strip()
    cleaned_pos, has_leading_label = strip_leading_prompt_label(positive_part)
    return {
        "positive_raw": positive_part,
        "cleaned_prompt": cleaned_pos,
        "has_inline_negative": has_inline_neg,
        "inline_negative_text": inline_neg_text,
        "has_leading_prompt_label": has_leading_label,
    }


def remove_negated_anatomy_phrases(prompt: str) -> Tuple[str, List[str]]:
    """Remove matched negated-anatomy phrases from positive prompt text."""
    raw = str(prompt or "")
    matched = [m.group(0).strip() for m in _INLINE_NEGATED_ANATOMY_RE.finditer(raw) if m.group(0).strip()]
    if not matched:
        return raw, []
    cleaned = _INLINE_NEGATED_ANATOMY_RE.sub("", raw)
    cleaned = re.sub(r"[ \t]*[,，、][ \t]*(?=[,，、.。;；\r\n]|$)", "", cleaned)
    cleaned = re.sub(r"[ \t]{2,}", " ", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip()
    return cleaned, list(dict.fromkeys(matched))


def detect_declared_aspect_ratio(prompt: str) -> Optional[str]:
    """Extract an aspect ratio explicitly paired with composition/framing keywords."""
    text = str(prompt or "")
    m = _ASPECT_CTX_BEFORE_RE.search(text)
    if m:
        raw_ratio = m.group(1)
    else:
        m2 = _ASPECT_CTX_AFTER_RE.search(text)
        if not m2:
            return None
        raw_ratio = m2.group(1)
    norm = re.sub(r"[ \t]*[:：][ \t]*", ":", raw_ratio)
    return norm if norm in STANDARD_RATIO_SIZES else None


def get_negative_risk(
    *,
    scenario: Optional[Dict[str, Any]],
    negative_prompt: str,
    cfg_scale: float,
    mode: str,
    cache_mode: str = "",
) -> Optional[Dict[str, str]]:
    """Classify negative prompt risk using the exact same thresholds across frontend & backend."""
    neg_clean = str(negative_prompt or "").strip()
    if not neg_clean:
        return None
    sc = scenario or {}
    sc_title = str(sc.get("title") or sc.get("id") or "当前模型")
    cjk_cnt = len(_CJK_RE.findall(neg_clean))
    neg_parts = [p.strip() for p in re.split(r"[,，、;；\n]+", neg_clean) if p.strip()]

    if mode == "edit":
        return {
            "severity": "warn",
            "title": "指令改图模式建议清空负向词",
            "message": f"指令改图模式下携带了非空负向词（{len(neg_clean)}字符），可能压制改图执行度，建议清空留白。",
            "action": "clear_negative",
        }
    if str(sc.get("family") or "").lower() == "moss" and float(cfg_scale) > 1.2:
        cjk_long = (cjk_cnt >= 6 and len(neg_parts) >= 3) or cjk_cnt >= 10
        en_long = len(neg_clean) > 60 or len(neg_parts) >= 6
        if cjk_long or en_long:
            cache_note = "叠加 EasyCache " if str(cache_mode or "").lower() == "easycache" else ""
            kind_label = f"较长中文负向词（{len(neg_clean)}字）" if cjk_long else f"较长负向词（{len(neg_clean)}字符）"
            return {
                "severity": "high",
                "title": "MOSS 长负向词易导致画质崩坏",
                "message": f"[{sc_title}] 当前携带{kind_label}（CFG {cfg_scale}），{cache_note}易出现灰白粉状噪点崩坏，强烈建议清空留白！",
                "action": "clear_negative",
            }
    if str(sc.get("prompt_lang") or "") == "english_clip" and cjk_cnt > 0:
        return {
            "severity": "warn",
            "title": "SDXL 不识别中文负向词",
            "message": f"当前 SDXL 模型 [{sc_title}] 不识别中文负向词，建议改为英文标签或清空后使用预设。",
            "action": "replace_sdxl_negative",
        }
    return None


_SAFE_AHEGAO_REPLACEMENT = "翻白眼、张嘴吐舌、双颊潮红、细密汗珠与口水丝、眼神迷离失神"


def apply_safe_ahegao_expansion(
    prompt: str,
    scenario: Dict[str, Any],
    *,
    enabled: bool = True,
) -> tuple[str, bool]:
    """Expand bare '阿黑颜' on CJK LLM image models to avoid dark-skin corruption from the char '黑'."""
    text = str(prompt or "")
    if not enabled or "阿黑颜" not in text:
        return text, False
    sc = scenario if isinstance(scenario, dict) else {}
    sc_family = str(sc.get("family") or "").strip().lower()
    sc_lang = str(sc.get("prompt_lang") or "").strip().lower()
    if sc_family in {"qwen-image-2.1", "moss", "qwen", "qwen-image"} or sc_lang == "bilingual_llm":
        return text.replace("阿黑颜", _SAFE_AHEGAO_REPLACEMENT), True
    return text, False


def analyze_prompt_risks(
    prompt: str,
    *,
    negative_prompt: str = "",
    scenario: Optional[Dict[str, Any]] = None,
    width: int = 1024,
    height: int = 1024,
    cfg_scale: float = 1.0,
    mode: str = "txt2img",
    cache_mode: Optional[str] = None,
    has_init_image: bool = False,
    sampler: str = "",
    scheduler: str = "",
    clip_skip: Optional[int] = None,
    steps: Optional[int] = None,
) -> Dict[str, Any]:
    """Run all active prompt safety checks without mutating user input."""
    sc = scenario or {}
    eff_cache = str(sc.get("cache_mode") or "") if cache_mode is None else str(cache_mode or "")
    sections = strip_inline_sections(prompt)
    pos_body = str(sections["cleaned_prompt"] or "")
    issues: List[Dict[str, Any]] = []

    if sections["has_inline_negative"]:
        inline_neg = str(sections["inline_negative_text"] or "")
        preview = (inline_neg[:72] + "…") if len(inline_neg) > 72 else inline_neg
        issues.append({
            "code": "inline_negative_block",
            "severity": "high",
            "title": "正向框混入了 NEGATIVE PROMPT 段落",
            "message": (
                f"检测到正向提示词内联了 NEGATIVE PROMPT 负向段（{preview or '空段落'}）。"
                "自然语言模型会把其中的畸变词当作正向语义激活，易引发多腿/多指/畸形！"
            ),
            "action": "strip_inline_negative",
            "payload": {"inline_negative_text": inline_neg},
        })

    if sections["has_leading_prompt_label"]:
        issues.append({
            "code": "leading_prompt_label",
            "severity": "info",
            "title": "开头含多余的 PROMPT: 标题前缀",
            "message": "检测到首行包含 `PROMPT:` / `正向提示词：` 标题，建议剥离以减少无关词干扰。",
            "action": "strip_leading_prompt",
            "payload": {},
        })

    negated_hits = [m.group(0).strip() for m in _INLINE_NEGATED_ANATOMY_RE.finditer(pos_body) if m.group(0).strip()]
    if negated_hits:
        uniq = list(dict.fromkeys(negated_hits))
        issues.append({
            "code": "inline_negated_anatomy",
            "severity": "warn",
            "title": "正向词含否定式畸变短语",
            "message": f"检测到「{'、'.join(uniq[:3])}」，扩散模型对否定式解剖词容易产生反向激活，建议移除。",
            "action": "remove_negated_anatomy",
            "payload": {"matches": uniq},
        })

    suggested_size: Optional[Dict[str, Any]] = None
    if mode == "txt2img" or (mode in {"img2img", "inpaint", "edit"} and not has_init_image):
        declared = detect_declared_aspect_ratio(pos_body)
        if declared and width > 0 and height > 0:
            tw, th = STANDARD_RATIO_SIZES[declared]
            target_ar = tw / th
            cur_ar = width / height
            if abs(cur_ar - target_ar) / target_ar > 0.12:
                suggested_size = {"ratio": declared, "width": tw, "height": th}
                issues.append({
                    "code": "aspect_ratio_mismatch",
                    "severity": "info",
                    "title": f"提示词画幅 ({declared}) 与当前分辨率不符",
                    "message": f"提示词写了 {declared} 构图，但当前画幅是 {width}×{height}，空间压缩易影响全身/手脚比例。",
                    "action": "apply_aspect_ratio",
                    "payload": suggested_size,
                })

    if str(sc.get("prompt_lang") or "") == "english_clip" and _CJK_RE.search(pos_body):
        issues.append({
            "code": "sdxl_cjk_prompt",
            "severity": "warn",
            "title": "SDXL 模型不识别中文提示词",
            "message": f"当前模型 [{sc.get('title') or sc.get('id') or 'SDXL'}] 仅识别英文标签，建议点击「一键优化提示词」转英文。",
            "action": "optimize_to_english",
            "payload": {},
        })

    sc_family = str(sc.get("family") or "").lower()
    if sc_family in {"qwen-image-2.1", "moss", "qwen"} and "阿黑颜" in pos_body:
        safe_expr = "翻白眼、张嘴吐舌、双颊潮红、细密汗珠、迷离失神"
        issues.append({
            "code": "ahegao_black_char_risk",
            "severity": "high",
            "title": "「阿黑颜」含「黑」字易导致全身涂黑毁容",
            "message": (
                f"实测中文模型 [{sc.get('title') or sc.get('id') or sc_family}] 会把「阿黑颜」的「黑」字误解为皮肤/装甲涂黑。"
                f"建议展开为具体五官描写：{safe_expr}"
            ),
            "action": "expand_ahegao_safe",
            "payload": {"needle": "阿黑颜", "replacement": safe_expr},
        })

    neg_risk = get_negative_risk(
        scenario=sc,
        negative_prompt=negative_prompt,
        cfg_scale=cfg_scale,
        mode=mode,
        cache_mode=eff_cache,
    )
    if neg_risk:
        issues.append({
            "code": "negative_prompt_risk",
            "severity": neg_risk["severity"],
            "title": neg_risk["title"],
            "message": neg_risk["message"],
            "action": neg_risk["action"],
            "payload": {},
        })

    if (
        mode == "txt2img"
        and eff_cache.lower() == "easycache"
        and _COMPLEX_POSE_RE.search(pos_body)
        and not _LIMB_ANCHOR_RE.search(pos_body)
    ):
        is_cjk = len(_CJK_RE.findall(pos_body)) >= max(6, len(pos_body) // 12)
        anchor_text = (
            "严格保持两条腿与两条手臂，肢体自然清晰分离无多余融合畸变。"
            if is_cjk
            else "Strictly two legs and two arms visible, anatomically accurate limbs, clearly separated."
        )
        issues.append({
            "code": "easycache_complex_pose",
            "severity": "info",
            "title": "EasyCache 下高遮挡姿势易出多肢",
            "message": "当前开启了 EasyCache 跳步缓存，且提示词含高开衩/双腿交叠等强遮挡姿势，建议补充肢体数量锚定句。",
            "action": "append_limb_anchor",
            "payload": {"anchor_text": anchor_text},
        })

    eff_sampler = str(sampler or sc.get("default_sampler") or "").strip().lower()
    eff_sched = str(scheduler or sc.get("default_scheduler") or "").strip().lower()
    eff_clip_skip = int(clip_skip) if clip_skip is not None else int(sc.get("clip_skip") or 1)
    def_sampler = str(sc.get("default_sampler") or "euler").strip().lower()
    def_sched = str(sc.get("default_scheduler") or "").strip().lower()
    def_cfg = float(sc["default_cfg"]) if sc.get("default_cfg") is not None else None
    def_steps = int(sc["default_steps"]) if sc.get("default_steps") is not None else None

    if eff_sampler == "lcm":
        issues.append({
            "code": "incompatible_lcm_sampler",
            "severity": "high",
            "title": "LCM 采样器与当前模型不兼容",
            "message": "当前内置模型均非 LCM 蒸馏权重，使用 LCM 采样器必然导致噪点或崩坏图！请一键恢复模型默认采样器。",
            "action": "fix_param_preset",
            "payload": {"sampler": def_sampler, "scheduler": def_sched},
        })

    if def_cfg is not None and def_cfg <= 1.1 and float(cfg_scale) > 1.5:
        issues.append({
            "code": "turbo_cfg_overcook",
            "severity": "high",
            "title": f"蒸馏极速模型 CFG 过高（{float(cfg_scale):.1f}）会过曝崩坏",
            "message": f"[{sc.get('title') or sc.get('id') or '当前模型'}] 为低 CFG 蒸馏模型（推荐 {def_cfg:.1f}），CFG > 1.5 极易出现焦黑/高饱和过烤坏图！",
            "action": "fix_param_preset",
            "payload": {"cfg_scale": def_cfg},
        })

    if str(sc.get("prompt_lang") or "") == "english_clip" and float(cfg_scale) < 2.5:
        rec_cfg = def_cfg if def_cfg is not None else 4.5
        issues.append({
            "code": "sdxl_low_cfg",
            "severity": "high",
            "title": f"SDXL CFG 过低（{float(cfg_scale):.1f}）会发灰糊成一团",
            "message": f"[{sc.get('title') or sc.get('id') or 'SDXL'}] 需要更高提示词引导（推荐 {rec_cfg:.1f}），低于 2.5 极易失焦模糊。",
            "action": "fix_param_preset",
            "payload": {"cfg_scale": rec_cfg},
        })

    if steps is not None and def_steps is not None:
        min_s = int(sc.get("recommended_min_steps") if sc.get("recommended_min_steps") is not None else (def_steps if def_steps <= 12 else max(18, round(def_steps * 0.75))))
        max_s = int(sc.get("recommended_max_steps") if sc.get("recommended_max_steps") is not None else min(45, round(def_steps * 1.35)))
        if int(steps) < min_s or int(steps) > max_s:
            dev = max(min_s - int(steps), int(steps) - max_s)
            sev = "high" if (sc.get("default_sigmas") or dev >= 6) else "warn"
            issues.append({
                "code": "turbo_steps_out_of_range",
                "severity": sev,
                "title": f"步数 {int(steps)} 超出当前模型安全区间（{min_s}–{max_s}）",
                "message": f"[{sc.get('title') or sc.get('id') or '当前模型'}] 实测安全步数为 {min_s}–{max_s}（默认 {def_steps}），过低不收敛、过高易过拟合畸变。",
                "action": "fix_param_preset",
                "payload": {"steps": def_steps},
            })

    if int(width) * int(height) > 1474560:
        def_w = int(sc.get("default_width") or 1024)
        def_h = int(sc.get("default_height") or 1024)
        issues.append({
            "code": "extreme_resolution_risk",
            "severity": "warn",
            "title": f"超高分辨率（{int(width)}×{int(height)}）易爆显存或重影多头",
            "message": "像素总量超过 1.47MP 在 T4 上易触发 OOM，且 SDXL 容易出现双头/连体重复构图，建议恢复模型推荐画幅。",
            "action": "fix_param_preset",
            "payload": {"width": def_w, "height": def_h},
        })

    if (
        str(sc.get("family") or "").lower() == "sdxl"
        and str(sc.get("engine") or "").lower() == "sd-cpp"
        and eff_sampler == "dpm++2m"
        and eff_sched == "karras"
        and eff_clip_skip == 1
    ):
        issues.append({
            "code": "nan_white_image_combo",
            "severity": "high",
            "title": "高危参数组合会导致纯白 NaN 崩坏图",
            "message": "实测 sd-cpp 下 SDXL 使用 DPM++ 2M + Karras + clip_skip=1 会数值溢出产出纯白坏图，建议一键切回 Euler a + Beta + clip_skip=2！",
            "action": "fix_illustrious_nan_combo",
            "payload": {"sampler": "euler_a", "scheduler": "beta", "clip_skip": 2},
        })

    if _NSFW_INTENT_RE.search(pos_body) and _ARMOR_PRIMING_RE.search(pos_body):
        issues.append({
            "code": "nsfw_armor_priming",
            "severity": "warn",
            "title": "裸露意图混入「破损战衣」易锁死或出破洞畸变",
            "message": "实测 Qwen2.1/MOSS 会把句首「原本穿着的战衣已撕裂」补全遮挡关键部位，Illustrious 易出现瑞士奶酪式椭圆形破洞；建议改为「裸肤前置」（仅保留手腕/脚踝护环）。",
            "action": "hint_bare_first",
            "payload": {},
        })

    if _CONTRADICTORY_THUMB_RE.search(pos_body) and _PALMS_FORWARD_RE.search(pos_body):
        issues.append({
            "code": "contradictory_thumb_anchor",
            "severity": "info",
            "title": "手部拇指朝向描写存在解剖学矛盾",
            "message": "双臂张开且掌心朝前时，拇指在解剖学上位于外侧桡侧；建议替换为「五指清晰分离、解剖结构正确」。",
            "action": "fix_thumb_anchor",
            "payload": {},
        })

    if (
        mode == "txt2img"
        and str(sc.get("family") or "").lower() == "sdxl"
        and _SDXL_PORTRAIT_POSE_RE.search(pos_body)
        and not _HANDS_SEPARATED_ANCHOR_RE.search(pos_body)
    ):
        issues.append({
            "code": "crossed_hands_risk",
            "severity": "info",
            "title": "SDXL 坐/跪姿建议追加「双手分离」防十指粘连",
            "message": "实测 SDXL 在坐姿/跪姿私房场景易把双手交叉叠在裆前导致十指缠绕，建议追加「arms wide apart, hands separated」。",
            "action": "append_hands_separated",
            "payload": {"anchor_text": "arms wide apart, hands separated, five distinct fingers"},
        })

    if mode == "txt2img" and pos_body.strip():
        sparsity = inspect_prompt_sparsity(pos_body, scenario=sc, mode=mode)
        if sparsity["has_bare_ip_prior"]:
            issues.append({
                "code": "bare_ip_prior_risk",
                "severity": "warn",
                "title": "英雄/特摄短句易触发「灰头套/漫画放射线」先验",
                "message": (
                    "未锁定人类面容的英雄/机甲/特摄/奥特曼词在 Turbo 低 CFG 模型下极易默认戴灰头套、"
                    "丢性别或退化成漫画背景。建议开启「Flow 智能扩写」或点击一键扩写补全人类面容与物理动作。"
                ),
                "action": "flow_expand_prompt",
                "payload": {"suggested_action": "enable_flow_enhance", "reason": "bare_ip_prior"},
            })
        if sparsity["is_short_bare"]:
            issues.append({
                "code": "short_bare_prompt_risk",
                "severity": "info",
                "title": "超短裸句建议开启 Flow 智能扩写",
                "message": (
                    f"当前仅 {sparsity['cjk_count'] or sparsity['en_words']} "
                    f"{'字' if sparsity['cjk_count'] else '词'}，在 Turbo CFG 1.0 下易退化成默认先验"
                    "（如放射线漫画背景、乱码文字或动作无接触）。建议开启「Flow 智能扩写」自动补全细节（不改变原意）。"
                ),
                "action": "flow_expand_prompt",
                "payload": {"suggested_action": "enable_flow_enhance", "reason": "short_bare_prompt"},
            })

    code_rank = {
        "nan_white_image_combo": -1,
        "incompatible_lcm_sampler": -1,
        "turbo_cfg_overcook": 0,
        "sdxl_low_cfg": 0,
        "inline_negative_block": 0,
        "turbo_steps_out_of_range": 1,
        "negative_prompt_risk": 1,
        "ahegao_black_char_risk": 2,
        "bare_ip_prior_risk": 19,
        "sdxl_cjk_prompt": 20,
        "nsfw_armor_priming": 21,
        "inline_negated_anatomy": 22,
        "extreme_resolution_risk": 25,
        "aspect_ratio_mismatch": 30,
        "easycache_complex_pose": 31,
        "crossed_hands_risk": 32,
        "contradictory_thumb_anchor": 33,
        "short_bare_prompt_risk": 35,
        "leading_prompt_label": 40,
    }
    sev_rank = {"high": 0, "warn": 1, "info": 2}
    issues.sort(key=lambda it: (sev_rank.get(it["severity"], 9), code_rank.get(it["code"], 99)))
    has_high = any(it["severity"] == "high" for it in issues)
    return {
        "issues": issues,
        "has_high_risk": has_high,
        "has_inline_negative": sections["has_inline_negative"],
        "inline_negative_text": sections["inline_negative_text"],
        "stripped_prompt": sections["cleaned_prompt"],
        "has_leading_prompt_label": sections["has_leading_prompt_label"],
        "suggested_size": suggested_size,
    }
