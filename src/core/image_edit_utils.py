"""Pure-Pillow smart HSV color-mask segmentation, pixel pre-tinting, and per-model edit tuning."""

from __future__ import annotations

import base64
import colorsys
from collections import deque
import io
from typing import Any, Dict, Tuple

from PIL import Image, ImageFilter

# Hue intervals in degrees [low, high] (supports wrap-around when low > high)
SOURCE_COLOR_RANGES: Dict[str, Tuple[float, float, float]] = {
    "green": (88.0, 178.0, 0.28),
    "blue": (195.0, 265.0, 0.25),
    "purple": (255.0, 325.0, 0.24),
    "red": (335.0, 25.0, 0.26),
    "yellow": (30.0, 80.0, 0.26),
    "pink": (305.0, 355.0, 0.22),
}

# Target RGB luminance multipliers (R_mul, G_mul, B_mul, R_bias, G_bias, B_bias)
TARGET_COLOR_PROFILES: Dict[str, Tuple[float, float, float, float, float, float]] = {
    "burgundy": (1.72, 0.26, 0.44, 24.0, 6.0, 11.0),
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


def _filter_foreground_components(
    mask_img: Image.Image,
    src_img: Image.Image | None = None,
    *,
    protect_warm_skin: bool = True,
) -> Image.Image:
    """Keep dominant clothing/foreground components using erosion-disconnect, dark-fold closing, and hole-filling."""
    w, h = mask_img.size
    if w <= 0 or h <= 0:
        return mask_img
    max_dim = 256
    scale = min(1.0, max_dim / float(max(w, h)))
    sw = max(1, int(round(w * scale)))
    sh = max(1, int(round(h * scale)))
    small = mask_img.resize((sw, sh), Image.Resampling.NEAREST)
    spx = small.tobytes()
    small_lum_bytes = (
        src_img.convert("L").resize((sw, sh), Image.Resampling.BILINEAR).tobytes()
        if src_img is not None
        else None
    )
    small_rgb_bytes = (
        src_img.convert("RGB").resize((sw, sh), Image.Resampling.BILINEAR).tobytes()
        if (src_img is not None and protect_warm_skin)
        else None
    )

    def _is_warm_skin(pidx: int) -> bool:
        if small_rgb_bytes is None:
            return False
        off = pidx * 3
        rr, gg, bb = small_rgb_bytes[off], small_rgb_bytes[off + 1], small_rgb_bytes[off + 2]
        return rr >= gg - 4 and (rr - bb) >= 22

    # Erosion-disconnect before BFS so narrow hem-to-windowsill bridges snap cleanly
    eroded = small.filter(ImageFilter.MinFilter(5))
    epx = eroded.tobytes()
    if not any(v >= 128 for v in epx):
        eroded = small.filter(ImageFilter.MinFilter(3))
        epx = eroded.tobytes()
    if not any(v >= 128 for v in epx):
        eroded = small
        epx = spx

    visited = bytearray(sw * sh)
    comps = []  # (cid, area, touches_corner, pixels)

    cid = 0
    for y in range(sh):
        row = y * sw
        for x in range(sw):
            idx = row + x
            if visited[idx] or epx[idx] < 128:
                continue
            cid += 1
            q = deque([(x, y)])
            visited[idx] = 1
            pixels = []
            touches_corner = False
            while q:
                cx, cy = q.popleft()
                pixels.append(cy * sw + cx)
                if (cx <= 1 or cx >= sw - 2) and (cy <= 1 or cy >= sh - 2):
                    touches_corner = True
                if cx > 0:
                    ni = cy * sw + (cx - 1)
                    if not visited[ni] and epx[ni] >= 128:
                        visited[ni] = 1
                        q.append((cx - 1, cy))
                if cx + 1 < sw:
                    ni = cy * sw + (cx + 1)
                    if not visited[ni] and epx[ni] >= 128:
                        visited[ni] = 1
                        q.append((cx + 1, cy))
                if cy > 0:
                    ni = (cy - 1) * sw + cx
                    if not visited[ni] and epx[ni] >= 128:
                        visited[ni] = 1
                        q.append((cx, cy - 1))
                if cy + 1 < sh:
                    ni = (cy + 1) * sw + cx
                    if not visited[ni] and epx[ni] >= 128:
                        visited[ni] = 1
                        q.append((cx, cy + 1))
            comps.append((cid, len(pixels), touches_corner, pixels))

    if not comps:
        return mask_img

    non_corner = [c for c in comps if not c[2]]
    max_corner = max((c[1] for c in comps if c[2]), default=0)
    max_non_corner = max((c[1] for c in non_corner), default=0)
    if non_corner and (max_corner == 0 or max_non_corner >= max_corner * 0.25):
        main_area = max_non_corner
        keep_ids = {c[0] for c in non_corner if c[1] >= max(8, int(main_area * 0.20))}
    else:
        best = max(comps, key=lambda c: c[1])
        main_area = best[1]
        keep_ids = {c[0] for c in comps if c[1] >= max(8, int(main_area * 0.20)) and (not c[2] or c[0] == best[0])}

    # Block geodesic reconstruction from re-entering dropped corner objects (e.g. windowsill)
    dropped_corner_buf = bytearray(sw * sh)
    for ccid, _area, tc, pixels in comps:
        if tc and ccid not in keep_ids:
            for pi in pixels:
                dropped_corner_buf[pi] = 255
    dropped_dilated = (
        Image.frombytes("L", (sw, sh), bytes(dropped_corner_buf)).filter(ImageFilter.MaxFilter(7)).tobytes()
    )

    # Unbounded geodesic reconstruction inside original mask & outside dropped corner barrier
    # Restores thin peaks, straps, and side-cutout wings eroded by MinFilter(5) without re-bridging corners
    keep_buf = bytearray(sw * sh)
    geo_q: deque[tuple[int, int]] = deque()
    for ccid, _area, _tc, pixels in comps:
        if ccid in keep_ids:
            for pi in pixels:
                keep_buf[pi] = 255
                geo_q.append((pi % sw, pi // sw))

    while geo_q:
        cx, cy = geo_q.popleft()
        if cx > 0:
            ni = cy * sw + (cx - 1)
            if not keep_buf[ni] and spx[ni] >= 128 and dropped_dilated[ni] == 0:
                keep_buf[ni] = 255
                geo_q.append((cx - 1, cy))
        if cx + 1 < sw:
            ni = cy * sw + (cx + 1)
            if not keep_buf[ni] and spx[ni] >= 128 and dropped_dilated[ni] == 0:
                keep_buf[ni] = 255
                geo_q.append((cx + 1, cy))
        if cy > 0:
            ni = (cy - 1) * sw + cx
            if not keep_buf[ni] and spx[ni] >= 128 and dropped_dilated[ni] == 0:
                keep_buf[ni] = 255
                geo_q.append((cx, cy - 1))
        if cy + 1 < sh:
            ni = (cy + 1) * sw + cx
            if not keep_buf[ni] and spx[ni] >= 128 and dropped_dilated[ni] == 0:
                keep_buf[ni] = 255
                geo_q.append((cx, cy + 1))

    # Seal narrow dark fold notches touching the bottom hem before hole-filling
    if small_lum_bytes is not None and sh >= 2:
        for yy in (sh - 2, sh - 1):
            row = yy * sw
            x = 0
            while x < sw:
                if keep_buf[row + x]:
                    x += 1
                    continue
                start = x
                while x < sw and not keep_buf[row + x]:
                    x += 1
                end = x  # gap is [start, end)
                gap_w = end - start
                if start > 0 and end < sw and gap_w <= 24:
                    if all(
                        small_lum_bytes[row + gx] < 75
                        and dropped_dilated[row + gx] == 0
                        and not _is_warm_skin(row + gx)
                        for gx in range(start, end)
                    ):
                        for gx in range(start, end):
                            keep_buf[row + gx] = 255

    keep_small = Image.frombytes("L", (sw, sh), bytes(keep_buf))

    # Dark-fold gated morphological closing: bridge deep vertical shadow gaps without crossing bare warm skin
    closed_bytes = keep_small.filter(ImageFilter.MaxFilter(9)).filter(ImageFilter.MinFilter(9)).tobytes()
    for idx in range(sw * sh):
        if keep_buf[idx]:
            continue
        if closed_bytes[idx] >= 128 and dropped_dilated[idx] == 0 and not _is_warm_skin(idx):
            if small_lum_bytes is not None and small_lum_bytes[idx] < 115:
                keep_buf[idx] = 255

    # 4-border BFS flood-fill to fill all completely enclosed interior holes
    ext_visited = bytearray(sw * sh)
    bq: deque[tuple[int, int]] = deque()
    for x in range(sw):
        for y in (0, sh - 1):
            idx = y * sw + x
            if keep_buf[idx] == 0 and not ext_visited[idx]:
                ext_visited[idx] = 1
                bq.append((x, y))
    for y in range(1, sh - 1):
        for x in (0, sw - 1):
            idx = y * sw + x
            if keep_buf[idx] == 0 and not ext_visited[idx]:
                ext_visited[idx] = 1
                bq.append((x, y))
    while bq:
        cx, cy = bq.popleft()
        if cx > 0:
            ni = cy * sw + (cx - 1)
            if keep_buf[ni] == 0 and not ext_visited[ni]:
                ext_visited[ni] = 1
                bq.append((cx - 1, cy))
        if cx + 1 < sw:
            ni = cy * sw + (cx + 1)
            if keep_buf[ni] == 0 and not ext_visited[ni]:
                ext_visited[ni] = 1
                bq.append((cx + 1, cy))
        if cy > 0:
            ni = (cy - 1) * sw + cx
            if keep_buf[ni] == 0 and not ext_visited[ni]:
                ext_visited[ni] = 1
                bq.append((cx, cy - 1))
        if cy + 1 < sh:
            ni = (cy + 1) * sw + cx
            if keep_buf[ni] == 0 and not ext_visited[ni]:
                ext_visited[ni] = 1
                bq.append((cx, cy + 1))

    for idx in range(sw * sh):
        if keep_buf[idx] == 0 and not ext_visited[idx]:
            keep_buf[idx] = 255

    keep_small = Image.frombytes("L", (sw, sh), bytes(keep_buf))
    core_small = keep_small.filter(ImageFilter.MinFilter(3))
    keep_full = keep_small.resize((w, h), Image.Resampling.NEAREST)
    core_full = core_small.resize((w, h), Image.Resampling.NEAREST)
    kbytes = keep_full.tobytes()
    cbytes = core_full.tobytes()
    mbytes = mask_img.tobytes()
    out_bytes = bytes(255 if (kv >= 128 and (mv >= 128 or cv >= 128)) else 0 for mv, kv, cv in zip(mbytes, kbytes, cbytes))
    return Image.frombytes("L", (w, h), out_bytes)


def generate_color_mask_and_pretint(
    image_b64: str,
    *,
    source_color: str = "green",
    target_color: str = "burgundy",
    roi: str = "waist_to_hem",
    min_sat: float | None = None,
    dilate_px: int = 2,
    feather_px: int = 2,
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
            if delta < 18:
                continue
            sat = delta / cmax
            if sat < sat_thr:
                continue
            hh, _ss, _vv = colorsys.rgb_to_hsv(rr / 255.0, gg / 255.0, bb / 255.0)
            if _hue_matches(hh * 360.0, low_h, high_h):
                mask_px[xx, yy] = 255
                matched += 1

    if matched > 0:
        mask_img = _filter_foreground_components(
            mask_img,
            src_img=img,
            protect_warm_skin=(src_key not in {"red", "pink", "yellow"}),
        )
        # Bounded (<= 6px) adjacent backlit highlight absorption to capture desaturated silk rims
        mpx2 = mask_img.load()
        hl_visited = bytearray(w * h)
        hl_q: deque[tuple[int, int, int]] = deque()
        for yy in range(y0, y1):
            for xx in range(x0, x1):
                if mpx2[xx, yy] >= 128:
                    hl_visited[yy * w + xx] = 1
                    is_edge = (
                        (xx > x0 and mpx2[xx - 1, yy] < 128)
                        or (xx + 1 < x1 and mpx2[xx + 1, yy] < 128)
                        or (yy > y0 and mpx2[xx, yy - 1] < 128)
                        or (yy + 1 < y1 and mpx2[xx, yy + 1] < 128)
                    )
                    if is_edge:
                        hl_q.append((xx, yy, 0))
        while hl_q:
            cx, cy, dist = hl_q.popleft()
            if dist >= 6:
                continue
            nd = dist + 1
            for nx, ny in ((cx - 1, cy), (cx + 1, cy), (cx, cy - 1), (cx, cy + 1)):
                if nx < x0 or nx >= x1 or ny < y0 or ny >= y1:
                    continue
                nidx = ny * w + nx
                if hl_visited[nidx]:
                    continue
                hl_visited[nidx] = 1
                rr, gg, bb = src_px[nx, ny]
                cmax = max(rr, gg, bb)
                delta = cmax - min(rr, gg, bb)
                if delta < 22:
                    continue
                lum = 0.299 * rr + 0.587 * gg + 0.114 * bb
                sat_n = delta / max(1.0, float(cmax))
                hh, _ss, _vv = colorsys.rgb_to_hsv(rr / 255.0, gg / 255.0, bb / 255.0)
                h_deg = hh * 360.0
                if src_key == "green":
                    ok_hl = lum >= 130.0 and sat_n >= 0.14 and bb >= rr + 8 and 115.0 <= h_deg <= 188.0
                else:
                    ok_hl = lum >= 150.0 and sat_n >= 0.15 and _hue_matches(h_deg, low_h, high_h)
                if ok_hl:
                    mpx2[nx, ny] = 255
                    hl_q.append((nx, ny, nd))
        matched = sum(1 for v in mask_img.tobytes() if v >= 128)

    dp = max(0, min(15, int(dilate_px)))
    if dp == 1 or dp == 2:
        mask_img = mask_img.filter(ImageFilter.MaxFilter(3))
    elif dp >= 3:
        k = dp if dp % 2 == 1 else dp + 1
        mask_img = mask_img.filter(ImageFilter.MaxFilter(k))
    core_mask = mask_img.copy()
    fp = max(0, min(15, int(feather_px)))
    if fp > 0:
        mask_img = mask_img.filter(ImageFilter.GaussianBlur(radius=fp))

    rm, gm, bm, rb, gb, bb_bias = TARGET_COLOR_PROFILES[tgt_key]
    ext_low_h = (low_h - 25.0) % 360.0
    ext_high_h = (high_h + 25.0) % 360.0
    out_img = img.copy()
    out_px = out_img.load()
    core_px = core_mask.load()
    soft_px = mask_img.load()
    for yy in range(y0, y1):
        for xx in range(x0, x1):
            mv = soft_px[xx, yy]
            if mv <= 0:
                continue
            rr, gg, bb = src_px[xx, yy]
            lum = 0.299 * rr + 0.587 * gg + 0.114 * bb
            cmax_px = max(rr, gg, bb)
            delta_px = cmax_px - min(rr, gg, bb)
            if core_px[xx, yy] < 128:
                # Anti-halo gate: outside un-feathered core, skip neutral walls & non-source skin tones
                if delta_px < 14 or (lum > 205.0 and (delta_px / max(1.0, float(cmax_px))) < 0.22):
                    continue
                hh, _ss, _vv = colorsys.rgb_to_hsv(rr / 255.0, gg / 255.0, bb / 255.0)
                if not _hue_matches(hh * 360.0, ext_low_h, ext_high_h):
                    continue
                is_ink = max(0.0, min(1.0, (lum - 16.0) / 36.0))
            else:
                # Ensure colored dark folds (e.g. deep emerald troughs) get >=75% target tint instead of staying olive
                is_ink = max(0.75 if delta_px >= 8 else 0.40, min(1.0, (lum - 8.0) / 28.0))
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


def soften_mask_image(
    mask_l: Image.Image,
    *,
    bleed_px: int = 0,
    dilate_px: int = 0,
    feather_px: int = 0,
) -> Image.Image:
    """Pre-bleed, expand, and feather a grayscale mask for seamless inpaint compositing."""
    out = mask_l.convert("L")
    bp = max(0, min(32, int(bleed_px)))
    if bp > 0:
        out = out.filter(ImageFilter.MaxFilter(bp * 2 + 1))
    dp = max(0, min(24, int(dilate_px)))
    if dp > 0:
        k = (dp * 2 + 1) if dp >= 1 else 1
        out = out.filter(ImageFilter.MaxFilter(k))
    fp = max(0, min(32, int(feather_px)))
    if fp > 0:
        out = out.filter(ImageFilter.GaussianBlur(radius=float(fp)))
    return out


def apply_mask_bleed_b64(mask_b64: str, *, bleed_px: int = 8) -> str:
    """Dilate foreground white pixels in a base64 mask by `bleed_px` (0..32) before feathering."""
    bp = max(0, min(32, int(bleed_px)))
    raw_b64 = _strip_data_url_b64(mask_b64)
    if bp <= 0 or not raw_b64:
        return mask_b64
    raw = base64.b64decode(raw_b64)
    with Image.open(io.BytesIO(raw)) as mim:
        bled = soften_mask_image(mim.convert("L"), bleed_px=bp, dilate_px=0, feather_px=0)
        buf = io.BytesIO()
        bled.save(buf, format="PNG")
        return base64.b64encode(buf.getvalue()).decode("ascii")


def align_inpaint_inputs(
    orig_b64: str,
    mask_b64: str,
    *,
    width: int,
    height: int,
    bleed_px: int = 0,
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
        mask_soft = soften_mask_image(mask_l, bleed_px=bleed_px, dilate_px=dilate_px, feather_px=feather_px)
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
    bleed_px: int = 0,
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
        soft_full = soften_mask_image(mask_l, bleed_px=bleed_px, dilate_px=dilate_px, feather_px=feather_px)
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
            "recommended_inpaint_strength_color": 0.52,
            "recommended_inpaint_strength_structure": 0.85,
            "recommended_sampler": "euler",
            "note": "中文文生图/原位换装/双图姿势迁移佳；单图指令改图默认保原站姿，大改姿势建议改用 Illustrious XL (i2i s=0.80 + LoRA) 或双图姿势参考。",
            "inpaint_hint": "换色/微调建议 0.48~0.55；改表情/结构建议抬至 0.82~0.90（固定 8 步 sigmas，已阻断原图 ref_images 泄露）。",
        }
    if sid == "noctq-v4-qwen-image-21":
        return {
            "recommended_mode": "edit",
            "requires_mask": False,
            "recommended_strength": 0.78,
            "recommended_inpaint_strength": 0.55,
            "recommended_inpaint_strength_color": 0.52,
            "recommended_inpaint_strength_structure": 0.85,
            "recommended_sampler": "euler",
            "note": "2.5D 文生图质感强但 T4 慢 (~3m)；单图改图同样保原站姿，大改姿势建议双图参考或 Illustrious XL。",
            "inpaint_hint": "局部改表情/结构建议 0.82~0.90，换色保持 0.48~0.55。",
        }
    if sid == "moss-image-sft-turbo":
        return {
            "recommended_mode": "inpaint",
            "requires_mask": True,
            "use_pretint": True,
            "recommended_strength": 0.50,
            "recommended_inpaint_strength": 0.50,
            "recommended_inpaint_strength_color": 0.50,
            "recommended_inpaint_strength_structure": 0.55,
            "recommended_sampler": "euler",
            "note": "2.5D 顶级画质文生图首选；不推荐大改图/高幅度局部改脸（易拉长变形或出多肢），请改用 Qwen 2.1 / MommyMia 2.5D。",
            "inpaint_hint": "MOSS Turbo 局部重绘已安全限制在 0.55 以内（高幅度易畸形）；大改表情/结构建议切到 MommyMia 2.5D 或 Qwen 2.1。",
        }
    if sid == "moss-image-sft":
        return {
            "recommended_mode": "inpaint",
            "requires_mask": True,
            "use_pretint": True,
            "recommended_strength": 0.55,
            "recommended_inpaint_strength": 0.55,
            "recommended_inpaint_strength_color": 0.52,
            "recommended_inpaint_strength_structure": 0.72,
            "recommended_sampler": "euler",
            "note": "非蒸馏 20 步支持负向词，但 T4 较慢且不推荐大改图。",
            "inpaint_hint": "换色建议 0.50~0.58，改表情/结构建议 0.68~0.78，并搭配负向词抑制接缝与畸形。",
        }
    if sid == "cyberrealistic-xl-nsfw":
        return {
            "recommended_mode": "inpaint",
            "requires_mask": True,
            "use_pretint": True,
            "recommended_strength": 0.46,
            "recommended_inpaint_strength": 0.48,
            "recommended_inpaint_strength_color": 0.48,
            "recommended_inpaint_strength_structure": 0.62,
            "recommended_sampler": "euler_a",
            "note": "欧美真人摄影/换色专用（不适合二次元/2.5D），配合智能色域蒙版与预着色约 ~19s。",
            "inpaint_hint": "写实换色推荐幅度 0.45~0.55；结构/表情微调建议 0.58~0.68。",
        }
    if sid == "illustrious-xl-uncensored":
        return {
            "recommended_mode": "img2img",
            "requires_mask": False,
            "use_pretint": True,
            "recommended_strength": 0.80,
            "recommended_inpaint_strength": 0.55,
            "recommended_inpaint_strength_color": 0.50,
            "recommended_inpaint_strength_structure": 0.62,
            "recommended_sampler": "dpm++2m",
            "note": "成人显式动作 / 大改姿势改图首选（推荐 i2i s=0.80 + dpm++2m/karras + 精选 LoRA）。",
            "inpaint_hint": "换色建议 0.48~0.55；改表情/结构建议 0.58~0.66，大改姿势请切到图生图 s=0.80 + 姿势 LoRA。",
        }
    if sid == "semireal-illustrious-25d":
        return {
            "recommended_mode": "img2img",
            "requires_mask": False,
            "use_pretint": True,
            "recommended_strength": 0.80,
            "recommended_inpaint_strength": 0.60,
            "recommended_inpaint_strength_color": 0.50,
            "recommended_inpaint_strength_structure": 0.60,
            "recommended_sampler": "dpm++2m",
            "note": "2.5D 半写实全能改图首选（兼容 Illustrious LoRA）：大改姿势用 i2i s=0.80，纯脸表情重绘用小椭圆蒙版 s=0.60。",
            "inpaint_hint": "2.5D 脸部融合自然无贴纸感；请用椭圆框选紧贴脸部（勿扫到衣领），并在提示词保留周边服饰材质描述。",
        }
    if sid == "rouwei-08-epsilon":
        return {
            "recommended_mode": "img2img",
            "requires_mask": False,
            "use_pretint": True,
            "recommended_strength": 0.82,
            "recommended_inpaint_strength": 0.55,
            "recommended_inpaint_strength_color": 0.50,
            "recommended_inpaint_strength_structure": 0.62,
            "recommended_sampler": "dpm++2m",
            "note": "2.5D 细腻插画（dpm++2m/karras），大改姿势推荐 i2i s=0.82~0.88 + 触手/姿势 LoRA。",
            "inpaint_hint": "换色建议 0.48~0.55；改表情/结构建议 0.58~0.66。",
        }
    if sid == "moss-image-edit":
        return {
            "recommended_mode": "edit",
            "requires_mask": False,
            "recommended_strength": 0.75,
            "recommended_inpaint_strength": 0.55,
            "recommended_inpaint_strength_color": 0.52,
            "recommended_inpaint_strength_structure": 0.80,
            "recommended_sampler": "euler",
            "note": "已修复结构化编辑 LoRA 传递（待复测）；T4 开启 CPU 卸载仍较慢。",
            "inpaint_hint": "T4 下较慢，日常换装或双图姿势迁移建议优先用 Qwen-Image-2.1 Turbo。",
        }
    return {
        "recommended_mode": "inpaint",
        "requires_mask": True,
        "use_pretint": True,
        "recommended_strength": 0.50,
        "recommended_inpaint_strength": 0.50,
        "recommended_inpaint_strength_color": 0.50,
        "recommended_inpaint_strength_structure": 0.62,
        "recommended_sampler": "euler",
        "note": "非原生指令改图模型建议切至「局部重绘」并配合「智能色域蒙版 & 预着色」。",
        "inpaint_hint": "换色建议 0.45~0.55；改表情/结构建议 0.58~0.68，并写清周边保留内容。",
    }


EDIT_INTENTS: List[Dict[str, Any]] = [
    {
        "id": "keep_pose",
        "label": "原位换装 / 换背景",
        "icon": "👗",
        "short_desc": "锁定原图姿势与机位，只换衣服、背景、材质或光影",
        "default_mode": "edit",
        "requires_mask": False,
    },
    {
        "id": "change_pose",
        "label": "换姿势 / 改动作",
        "icon": "🏃",
        "short_desc": "打破原图站姿，重构身体动作、视角或互动关系（延续原角色）",
        "default_mode": "img2img",
        "requires_mask": False,
    },
    {
        "id": "local_detail",
        "label": "局部改表情 / 修细节",
        "icon": "😮",
        "short_desc": "精准框选脸部或局部重绘，蒙版外 100% 保持原图不变",
        "default_mode": "inpaint",
        "requires_mask": True,
    },
    {
        "id": "recolor",
        "label": "衣服 / 物品一键换色",
        "icon": "🎨",
        "short_desc": "自动色域抠图 + 低幅度重绘，自然换色不破坏原图结构",
        "default_mode": "inpaint",
        "requires_mask": True,
    },
]


def recommend_intent_route(scenario_id: str, edit_intent: str) -> Dict[str, Any]:
    """Translate a universal user edit intent (SFW or NSFW) into optimal mode, strength, and model-fit guardrail."""
    sid = str(scenario_id or "").strip().lower()
    intent = str(edit_intent or "keep_pose").strip().lower()
    rec = recommend_edit_settings(sid)

    if intent == "keep_pose":
        if sid in {"qwen-image-21-turbo-uncensored", "noctq-v4-qwen-image-21", "flux2-klein-photo"}:
            return {
                "intent": intent,
                "mode": "edit",
                "strength": 0.75,
                "use_pretint": False,
                "model_fit": "best" if sid == "qwen-image-21-turbo-uncensored" else "ok",
                "warning": "",
                "hint": "已切至「指令改图」：默认锁定原图姿势与机位，精准替换衣物、背景或材质。",
                "recommended_scenarios": ["qwen-image-21-turbo-uncensored"],
            }
        return {
            "intent": intent,
            "mode": "inpaint",
            "strength": float(rec.get("recommended_inpaint_strength_color", 0.52)),
            "use_pretint": False,
            "model_fit": "warn",
            "warning": "当前模型不支持原生免蒙版原位换装/换背景：已暂切「局部重绘」，若想一句话保姿势改背景/换装，强烈建议切换「Qwen-Image-2.1 Turbo」。",
            "hint": "如需免蒙版一句话原位换装/换背景，推荐切换到 Qwen-Image-2.1 Turbo。",
            "recommended_scenarios": ["qwen-image-21-turbo-uncensored"],
        }

    if intent == "change_pose":
        if sid in {"semireal-illustrious-25d", "illustrious-xl-uncensored", "rouwei-08-epsilon"}:
            return {
                "intent": intent,
                "mode": "img2img",
                "strength": 0.80 if sid != "rouwei-08-epsilon" else 0.85,
                "use_pretint": False,
                "model_fit": "best",
                "warning": "",
                "hint": "已切至「图生图 (s=0.80+)」：释放原图姿势锁，完整重构动作与交互（可按需挂载精选姿势 LoRA）。",
                "recommended_scenarios": ["semireal-illustrious-25d", "qwen-image-21-turbo-uncensored", "illustrious-xl-uncensored"],
            }
        if sid in {"qwen-image-21-turbo-uncensored", "noctq-v4-qwen-image-21"}:
            return {
                "intent": intent,
                "mode": "img2img",
                "strength": 0.82,
                "use_pretint": False,
                "model_fit": "best" if sid == "qwen-image-21-turbo-uncensored" else "ok",
                "warning": "",
                "hint": "已切至「真图生图 (s=0.82，ref_images=[])」：绕开指令改图姿势锁，45s 极速打破原站姿并高度延续原角色 2.5D 质感。",
                "recommended_scenarios": ["qwen-image-21-turbo-uncensored", "semireal-illustrious-25d"],
            }
        if sid in {"moss-image-sft-turbo", "moss-image-sft"}:
            return {
                "intent": intent,
                "mode": "img2img",
                "strength": 0.80,
                "use_pretint": False,
                "model_fit": "warn",
                "warning": "⚠️ 实测 MOSS Turbo 高幅度改姿极易出现多臂/肢体畸形！它是 2.5D 文生图天花板，大改姿势强烈建议切换「Qwen-Image-2.1 Turbo」或「MommyMia 2.5D」。",
                "hint": "建议切换到 Qwen-Image-2.1 Turbo（中文直出）或 MommyMia 2.5D（兼容 LoRA）。",
                "recommended_scenarios": ["qwen-image-21-turbo-uncensored", "semireal-illustrious-25d", "illustrious-xl-uncensored"],
            }
        return {
            "intent": intent,
            "mode": "img2img",
            "strength": 0.80,
            "use_pretint": False,
            "model_fit": "ok",
            "warning": "",
            "hint": "已切至「图生图 (s=0.80)」：请在提示词明确写出新动作姿势。",
            "recommended_scenarios": ["semireal-illustrious-25d", "qwen-image-21-turbo-uncensored"],
        }

    if intent == "local_detail":
        str_val = float(rec.get("recommended_inpaint_strength_structure", 0.62))
        if sid in {"moss-image-sft-turbo", "moss-image-sft"}:
            return {
                "intent": intent,
                "mode": "inpaint",
                "strength": 0.55,
                "use_pretint": False,
                "model_fit": "warn",
                "warning": "⚠️ 实测 MOSS Turbo 高幅度局部改脸易拉长变形；局部改表情建议切到「MommyMia 2.5D」（2.5D 无贴纸）或「CyberRealistic XL」（真人），并用椭圆框选紧贴目标区勿碰衣领。",
                "hint": "请用「椭圆框选」精准圈住脸部/局部（避开衣领），并在提示词写出周边原有服饰材质。",
                "recommended_scenarios": ["semireal-illustrious-25d", "cyberrealistic-xl-nsfw", "qwen-image-21-turbo-uncensored"],
            }
        return {
            "intent": intent,
            "mode": "inpaint",
            "strength": str_val,
            "use_pretint": False,
            "model_fit": "best" if sid in {"semireal-illustrious-25d", "cyberrealistic-xl-nsfw"} else "ok",
            "warning": "",
            "hint": f"已切至「局部重绘 (结构幅度 {str_val:.2f})」：推荐用「椭圆/矩形框选」紧贴修改区域（避开衣领/边界防穿帮），提示词请简述周边保留材质。",
            "recommended_scenarios": ["semireal-illustrious-25d", "cyberrealistic-xl-nsfw", "qwen-image-21-turbo-uncensored"],
        }

    # intent == "recolor"
    color_str = float(rec.get("recommended_inpaint_strength_color", 0.50))
    return {
        "intent": "recolor",
        "mode": "inpaint",
        "strength": color_str,
        "use_pretint": True,
        "model_fit": "best" if sid in {"cyberrealistic-xl-nsfw", "qwen-image-21-turbo-uncensored", "semireal-illustrious-25d"} else "ok",
        "warning": "",
        "hint": f"已切至「局部重绘 + 一键换色 (幅度 {color_str:.2f})」：可直接使用下方一键换色自动抠图，或用画笔/框选涂抹目标服饰。",
        "recommended_scenarios": ["cyberrealistic-xl-nsfw", "qwen-image-21-turbo-uncensored"],
    }
