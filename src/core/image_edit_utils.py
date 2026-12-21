"""Pure-Pillow smart HSV color-mask segmentation, pixel pre-tinting, and per-model edit tuning."""

from __future__ import annotations

import base64
import colorsys
import io
from typing import Any, Dict, Tuple

from PIL import Image, ImageFilter

# Hue intervals in degrees [low, high] (supports wrap-around when low > high)
SOURCE_COLOR_RANGES: Dict[str, Tuple[float, float, float]] = {
    "green": (95.0, 205.0, 0.16),
    "blue": (195.0, 265.0, 0.16),
    "purple": (255.0, 325.0, 0.15),
    "red": (335.0, 25.0, 0.18),
    "yellow": (30.0, 80.0, 0.18),
    "pink": (305.0, 355.0, 0.14),
}

# Target RGB luminance multipliers (R_mul, G_mul, B_mul, R_bias, G_bias, B_bias)
TARGET_COLOR_PROFILES: Dict[str, Tuple[float, float, float, float, float, float]] = {
    "burgundy": (1.70, 0.24, 0.42, 16.0, 3.0, 8.0),
    "red": (1.85, 0.26, 0.28, 22.0, 4.0, 4.0),
    "emerald": (0.28, 1.45, 0.72, 4.0, 14.0, 6.0),
    "blue": (0.30, 0.65, 1.75, 4.0, 8.0, 20.0),
    "purple": (1.15, 0.35, 1.50, 14.0, 4.0, 18.0),
    "pink": (1.75, 0.72, 1.05, 24.0, 10.0, 16.0),
    "gold": (1.65, 1.32, 0.34, 18.0, 12.0, 2.0),
    "black": (0.28, 0.28, 0.30, 4.0, 4.0, 5.0),
}

ROI_PRESETS: Dict[str, Tuple[float, float, float, float]] = {
    "full": (0.0, 0.0, 1.0, 1.0),
    "upper": (0.08, 0.10, 0.92, 0.56),
    "waist_to_hem": (0.08, 0.31, 0.92, 0.95),
    "lower": (0.08, 0.42, 0.92, 0.95),
}


def _hue_matches(h_deg: float, low: float, high: float) -> bool:
    if low <= high:
        return low <= h_deg <= high
    return h_deg >= low or h_deg <= high


def generate_color_mask_and_pretint(
    image_b64: str,
    *,
    source_color: str = "green",
    target_color: str = "burgundy",
    roi: str = "waist_to_hem",
    min_sat: float | None = None,
    dilate_px: int = 5,
    feather_px: int = 3,
    tint_strength: float = 0.95,
) -> Dict[str, Any]:
    """Segment a clothing/region color via pure-Pillow HSV thresholding and pre-tint preserving folds/lineart."""
    raw_b64 = str(image_b64 or "").strip()
    if "," in raw_b64 and raw_b64.startswith("data:"):
        raw_b64 = raw_b64.split(",", 1)[1]
    if not raw_b64:
        raise ValueError("请先提供待编辑参考底图（image_b64）")

    src_key = str(source_color or "green").strip().lower()
    tgt_key = str(target_color or "burgundy").strip().lower()
    if src_key not in SOURCE_COLOR_RANGES:
        raise ValueError(f"不支持的原色：{src_key}")
    if tgt_key not in TARGET_COLOR_PROFILES:
        raise ValueError(f"不支持的目标色：{tgt_key}")

    low_h, high_h, default_sat = SOURCE_COLOR_RANGES[src_key]
    sat_thr = max(0.05, min(0.80, float(default_sat if min_sat is None else min_sat)))
    roi_key = str(roi or "waist_to_hem").strip().lower()
    x0f, y0f, x1f, y1f = ROI_PRESETS.get(roi_key, ROI_PRESETS["waist_to_hem"])
    t_str = max(0.1, min(1.0, float(tint_strength)))

    img = Image.open(io.BytesIO(base64.b64decode(raw_b64))).convert("RGB")
    w, h = img.size
    x0, y0, x1, y1 = int(w * x0f), int(h * y0f), int(w * x1f), int(h * y1f)

    # Work at native resolution using fast pixel access
    src_px = img.load()
    mask_img = Image.new("L", (w, h), 0)
    mask_px = mask_img.load()
    matched = 0
    for yy in range(y0, y1):
        for xx in range(x0, x1):
            rr, gg, bb = src_px[xx, yy]
            cmax = max(rr, gg, bb)
            if cmax < 12:
                continue
            cmin = min(rr, gg, bb)
            delta = cmax - cmin
            if delta < 4:
                continue
            sat = delta / cmax
            if sat < sat_thr:
                continue
            hh, _ss, _vv = colorsys.rgb_to_hsv(rr / 255.0, gg / 255.0, bb / 255.0)
            if _hue_matches(hh * 360.0, low_h, high_h):
                mask_px[xx, yy] = 255
                matched += 1

    dp = max(0, min(15, int(dilate_px)))
    if dp >= 3:
        k = dp if dp % 2 == 1 else dp + 1
        mask_img = mask_img.filter(ImageFilter.MaxFilter(k))
    fp = max(0, min(15, int(feather_px)))
    if fp > 0:
        mask_img = mask_img.filter(ImageFilter.GaussianBlur(radius=fp))

    rm, gm, bm, rb, gb, bb_bias = TARGET_COLOR_PROFILES[tgt_key]
    out_img = img.copy()
    out_px = out_img.load()
    soft_px = mask_img.load()
    for yy in range(y0, y1):
        for xx in range(x0, x1):
            mv = soft_px[xx, yy]
            if mv <= 0:
                continue
            rr, gg, bb = src_px[xx, yy]
            lum = 0.299 * rr + 0.587 * gg + 0.114 * bb
            # Preserve dark anime ink outlines while tinting fabric midtones & highlights
            is_ink = max(0.0, min(1.0, (lum - 24.0) / 40.0))
            wt = (mv / 255.0) * is_ink * t_str
            tr = max(0.0, min(255.0, lum * rm + rb))
            tg = max(0.0, min(255.0, lum * gm + gb))
            tb = max(0.0, min(255.0, lum * bm + bb_bias))
            out_px[xx, yy] = (
                int(rr * (1.0 - wt) + tr * wt),
                int(gg * (1.0 - wt) + tg * wt),
                int(bb * (1.0 - wt) + tb * wt),
            )

    buf_m = io.BytesIO()
    mask_img.save(buf_m, format="PNG")
    buf_p = io.BytesIO()
    out_img.save(buf_p, format="PNG")
    return {
        "mask_image_b64": base64.b64encode(buf_m.getvalue()).decode("ascii"),
        "pretinted_image_b64": base64.b64encode(buf_p.getvalue()).decode("ascii"),
        "matched_pixels": matched,
        "width": w,
        "height": h,
        "source_color": src_key,
        "target_color": tgt_key,
    }


def recommend_edit_settings(scenario_id: str) -> Dict[str, Any]:
    """Return empirically proven edit workflow settings for each model family."""
    sid = str(scenario_id or "").strip().lower()
    if sid == "qwen-image-21-turbo-uncensored":
        return {
            "recommended_mode": "edit",
            "requires_mask": False,
            "recommended_strength": 0.75,
            "recommended_sampler": "euler",
            "note": "实测免蒙版中文指令换装达 9.2/10（身份 10/10，~59s）；材质精细换色可选 RES 2S。",
        }
    if sid == "cyberrealistic-xl-nsfw":
        return {
            "recommended_mode": "inpaint",
            "requires_mask": True,
            "use_pretint": True,
            "recommended_strength": 0.46,
            "recommended_sampler": "euler_a",
            "note": "实测配合「智能色域蒙版 & 预着色」达 9.0/10（身份/解剖 10/10，仅 ~19s）。",
        }
    if sid == "illustrious-xl-uncensored":
        return {
            "recommended_mode": "inpaint",
            "requires_mask": True,
            "use_pretint": True,
            "recommended_strength": 0.55,
            "recommended_sampler": "euler_a",
            "note": "实测配合「智能色域蒙版 & 预着色」达 7.0/10（身份/解剖 10/10，~34s）。",
        }
    if sid == "moss-image-edit":
        return {
            "recommended_mode": "edit",
            "requires_mask": False,
            "recommended_strength": 0.75,
            "recommended_sampler": "euler",
            "note": "免费 T4 开启 CPU 卸载下较慢（单张 >5 分钟），日常改图建议优先用 Qwen-Image-2.1 Turbo。",
        }
    return {
        "recommended_mode": "inpaint",
        "requires_mask": True,
        "use_pretint": True,
        "recommended_strength": 0.50,
        "recommended_sampler": "euler",
        "note": "非原生指令改图模型建议切至「局部重绘」并配合「智能色域蒙版 & 预着色」。",
    }
