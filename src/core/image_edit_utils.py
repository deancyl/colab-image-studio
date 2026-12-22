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


def _strip_data_url_b64(raw: str) -> str:
    s = str(raw or "").strip()
    if "," in s and s.startswith("data:"):
        s = s.split(",", 1)[1]
    return s


def _align32(val: float, lo: int = 256, hi: int = 1536) -> int:
    return max(lo, min(hi, int(round(val / 32.0)) * 32))


def soften_mask_image(mask_l: Image.Image, *, dilate_px: int = 0, feather_px: int = 0) -> Image.Image:
    """Expand and feather a grayscale mask for seamless inpaint compositing."""
    out = mask_l.convert("L")
    dp = max(0, min(24, int(dilate_px)))
    if dp > 0:
        k = (dp * 2 + 1) if dp >= 1 else 1
        out = out.filter(ImageFilter.MaxFilter(k))
    fp = max(0, min(32, int(feather_px)))
    if fp > 0:
        out = out.filter(ImageFilter.GaussianBlur(radius=float(fp)))
    return out


def align_inpaint_inputs(
    orig_b64: str,
    mask_b64: str,
    *,
    width: int,
    height: int,
    dilate_px: int = 4,
    feather_px: int = 10,
) -> Dict[str, Any]:
    """Resize init & mask identically to 32px-aligned target dimensions so sd-server never shifts coords."""
    tw = _align32(float(width))
    th = _align32(float(height))
    orig_raw = base64.b64decode(_strip_data_url_b64(orig_b64))
    mask_raw = base64.b64decode(_strip_data_url_b64(mask_b64))
    with Image.open(io.BytesIO(orig_raw)) as oim, Image.open(io.BytesIO(mask_raw)) as mim:
        init_rgb = oim.convert("RGB")
        if init_rgb.size != (tw, th):
            init_rgb = init_rgb.resize((tw, th), Image.Resampling.LANCZOS)
        mask_l = mim.convert("L")
        if mask_l.size != (tw, th):
            mask_l = mask_l.resize((tw, th), Image.Resampling.BILINEAR)
        mask_soft = soften_mask_image(mask_l, dilate_px=dilate_px, feather_px=feather_px)
        bi, bm = io.BytesIO(), io.BytesIO()
        init_rgb.save(bi, format="PNG")
        mask_soft.save(bm, format="PNG")
        return {
            "init_image_b64": base64.b64encode(bi.getvalue()).decode("ascii"),
            "mask_image_b64": base64.b64encode(bm.getvalue()).decode("ascii"),
            "width": tw,
            "height": th,
        }


def prepare_inpaint_crop(
    orig_b64: str,
    mask_b64: str,
    *,
    padding_px: int = 48,
    min_side: int = 512,
    max_side: int = 1024,
    dilate_px: int = 4,
    feather_px: int = 10,
    full_fallback_ratio: float = 0.75,
) -> Dict[str, Any] | None:
    """Crop masked bbox + context padding and soften mask for Crop & Stitch inpainting.

    Returns None when the mask is empty or already covers >75% of the canvas so callers fall back to full-frame.
    """
    orig_raw = base64.b64decode(_strip_data_url_b64(orig_b64))
    mask_raw = base64.b64decode(_strip_data_url_b64(mask_b64))
    with Image.open(io.BytesIO(orig_raw)) as oim, Image.open(io.BytesIO(mask_raw)) as mim:
        orig_rgb = oim.convert("RGB")
        ow, oh = orig_rgb.size
        mask_l = mim.convert("L")
        if mask_l.size != (ow, oh):
            mask_l = mask_l.resize((ow, oh), Image.Resampling.BILINEAR)
        if not mask_l.getbbox():
            return None
        soft_full = soften_mask_image(mask_l, dilate_px=dilate_px, feather_px=feather_px)
        bbox = soft_full.getbbox()
        if not bbox:
            return None
        pad = max(0, min(128, int(padding_px)))
        x0 = max(0, bbox[0] - pad)
        y0 = max(0, bbox[1] - pad)
        x1 = min(ow, bbox[2] + pad)
        y1 = min(oh, bbox[3] + pad)
        bw, bh = x1 - x0, y1 - y0
        if bw <= 0 or bh <= 0:
            return None
        if (bw * bh) / float(max(1, ow * oh)) > float(full_fallback_ratio):
            return None

        crop_rgb = orig_rgb.crop((x0, y0, x1, y1))
        crop_mask = soft_full.crop((x0, y0, x1, y1))

        # Keep crop aspect ratio while keeping sides inside [min_side, max_side] and 32px-aligned
        max_dim = max(bw, bh)
        scale = 1.0
        if max_dim < min_side:
            scale = min(2.0, float(min_side) / float(max_dim))
        elif max_dim > max_side:
            scale = float(max_side) / float(max_dim)
        tw = _align32(bw * scale, lo=256, hi=max_side)
        th = _align32(bh * scale, lo=256, hi=max_side)

        if (tw, th) != (bw, bh):
            send_rgb = crop_rgb.resize((tw, th), Image.Resampling.LANCZOS)
            send_mask = crop_mask.resize((tw, th), Image.Resampling.BILINEAR)
        else:
            send_rgb = crop_rgb
            send_mask = crop_mask

        b_init, b_mask, b_soft = io.BytesIO(), io.BytesIO(), io.BytesIO()
        send_rgb.save(b_init, format="PNG")
        send_mask.save(b_mask, format="PNG")
        soft_full.save(b_soft, format="PNG")
        return {
            "init_crop_b64": base64.b64encode(b_init.getvalue()).decode("ascii"),
            "mask_crop_b64": base64.b64encode(b_mask.getvalue()).decode("ascii"),
            "crop_width": tw,
            "crop_height": th,
            "bbox": [x0, y0, x1, y1],
            "orig_size": [ow, oh],
            "soft_mask_full_b64": base64.b64encode(b_soft.getvalue()).decode("ascii"),
        }


def stitch_inpaint_crop(orig_b64: str, crop_gen_png_bytes: bytes, crop_meta: Dict[str, Any]) -> bytes:
    """Stitch a generated crop back onto the original image using the exact feathered soft mask."""
    orig_raw = base64.b64decode(_strip_data_url_b64(orig_b64))
    soft_raw = base64.b64decode(_strip_data_url_b64(str(crop_meta.get("soft_mask_full_b64") or "")))
    x0, y0, x1, y1 = [int(v) for v in crop_meta["bbox"]]
    bw, bh = x1 - x0, y1 - y0
    with Image.open(io.BytesIO(orig_raw)) as oim, \
         Image.open(io.BytesIO(crop_gen_png_bytes)) as gim, \
         Image.open(io.BytesIO(soft_raw)) as smim:
        orig_rgb = oim.convert("RGB")
        ow, oh = orig_rgb.size
        gen_crop = gim.convert("RGB")
        if gen_crop.size != (bw, bh):
            gen_crop = gen_crop.resize((bw, bh), Image.Resampling.LANCZOS)
        soft_mask = smim.convert("L")
        if soft_mask.size != (ow, oh):
            soft_mask = soft_mask.resize((ow, oh), Image.Resampling.BILINEAR)
        canvas = orig_rgb.copy()
        canvas.paste(gen_crop, (x0, y0))
        comp = Image.composite(canvas, orig_rgb, soft_mask)
        out = io.BytesIO()
        comp.save(out, format="PNG")
        return out.getvalue()


def recommend_edit_settings(scenario_id: str) -> Dict[str, Any]:
    """Return empirically proven edit workflow settings for each model family."""
    sid = str(scenario_id or "").strip().lower()
    if sid == "qwen-image-21-turbo-uncensored":
        return {
            "recommended_mode": "edit",
            "requires_mask": False,
            "recommended_strength": 0.75,
            "recommended_inpaint_strength": 0.55,
            "recommended_sampler": "euler",
            "note": "实测免蒙版中文指令换装达 9.2/10（身份 10/10，~59s）；材质精细换色可选 RES 2S。",
            "inpaint_hint": "该模型原生支持免蒙版「指令改图」，改形态/姿势/衣物建议直接切到指令改图（效果更稳、不会错位）。",
        }
    if sid == "moss-image-sft-turbo":
        return {
            "recommended_mode": "inpaint",
            "requires_mask": True,
            "use_pretint": True,
            "recommended_strength": 0.50,
            "recommended_inpaint_strength": 0.50,
            "recommended_sampler": "euler",
            "note": "MOSS Turbo 为 10 步蒸馏文生图模型，局部重绘幅度建议 0.45~0.55，提示词请保留周边结构描述。",
            "inpaint_hint": "蒸馏模型 CFG 1.0 对高幅度敏感：建议重绘幅度 ≤0.55（过高易长出重复五官/错位），改形态建议切到「Qwen-Image-2.1 Turbo 指令改图」。",
        }
    if sid == "moss-image-sft":
        return {
            "recommended_mode": "inpaint",
            "requires_mask": True,
            "use_pretint": True,
            "recommended_strength": 0.55,
            "recommended_inpaint_strength": 0.55,
            "recommended_sampler": "euler",
            "note": "非蒸馏 20 步支持负向词，局部重绘推荐 0.50~0.60 并写清周边保留物体。",
            "inpaint_hint": "建议重绘幅度 0.50~0.60，并搭配负向词抑制接缝与多余结构。",
        }
    if sid == "cyberrealistic-xl-nsfw":
        return {
            "recommended_mode": "inpaint",
            "requires_mask": True,
            "use_pretint": True,
            "recommended_strength": 0.46,
            "recommended_inpaint_strength": 0.48,
            "recommended_sampler": "euler_a",
            "note": "实测配合「智能色域蒙版 & 预着色」达 9.0/10（身份/解剖 10/10，仅 ~19s）。",
            "inpaint_hint": "写实局部重绘推荐幅度 0.45~0.58，换色建议先点「一键换色预览」。",
        }
    if sid == "illustrious-xl-uncensored":
        return {
            "recommended_mode": "inpaint",
            "requires_mask": True,
            "use_pretint": True,
            "recommended_strength": 0.55,
            "recommended_inpaint_strength": 0.55,
            "recommended_sampler": "euler_a",
            "note": "实测配合「智能色域蒙版 & 预着色」达 7.0/10（身份/解剖 10/10，~34s）。",
            "inpaint_hint": "二次元局部重绘推荐幅度 0.48~0.60，并搭配负向词防接缝与畸形。",
        }
    if sid == "moss-image-edit":
        return {
            "recommended_mode": "edit",
            "requires_mask": False,
            "recommended_strength": 0.75,
            "recommended_inpaint_strength": 0.55,
            "recommended_sampler": "euler",
            "note": "免费 T4 开启 CPU 卸载下较慢（单张 >5 分钟），日常改图建议优先用 Qwen-Image-2.1 Turbo。",
            "inpaint_hint": "T4 下较慢，日常改图或局部修改建议优先用 Qwen-Image-2.1 Turbo。",
        }
    return {
        "recommended_mode": "inpaint",
        "requires_mask": True,
        "use_pretint": True,
        "recommended_strength": 0.50,
        "recommended_inpaint_strength": 0.50,
        "recommended_sampler": "euler",
        "note": "非原生指令改图模型建议切至「局部重绘」并配合「智能色域蒙版 & 预着色」。",
        "inpaint_hint": "非原生编辑模型建议重绘幅度控制在 0.45~0.58，并写清周边保留内容。",
    }
