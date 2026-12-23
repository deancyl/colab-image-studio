"""Pure-Pillow objective benchmark evaluator for Colab Image Studio (zero numpy dependency)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

from PIL import Image, ImageChops, ImageFilter, ImageStat


def _mad(img_a: Image.Image, img_b: Image.Image) -> float:
    b_resized = img_b if img_b.size == img_a.size else img_b.resize(img_a.size, Image.Resampling.LANCZOS)
    diff = ImageChops.difference(img_a, b_resized)
    st = ImageStat.Stat(diff)
    return round(sum(st.mean) / 3.0, 4)


def _sharpness_proxy(img: Image.Image) -> float:
    gray = img.convert("L")
    edges = gray.filter(ImageFilter.FIND_EDGES)
    return round(float(ImageStat.Stat(edges).stddev[0]), 3)


def _clip_rates(img: Image.Image) -> Dict[str, float]:
    hist = img.histogram()
    total = max(1, img.size[0] * img.size[1] * 3)
    low = 0
    high = 0
    for band in range(3):
        off = band * 256
        low += sum(hist[off : off + 4])
        high += sum(hist[off + 252 : off + 256])
    return {
        "clip_low_pct": round(low / total * 100.0, 3),
        "clip_high_pct": round(high / total * 100.0, 3),
    }


def _face_box_luma(img: Image.Image) -> float:
    """Estimate bright skin luminance in center face region (p75+ mean) to reduce dark-background false alarms."""
    w, h = img.size
    crop = img.crop((int(w * 0.35), int(h * 0.10), int(w * 0.65), int(h * 0.32))).convert("L")
    px = sorted(crop.tobytes())
    if not px:
        return 0.0
    start = int(len(px) * 0.75)
    top = px[start:]
    return round(float(sum(top) / max(1, len(top))), 2)


def _bottom_center_sharpness(img: Image.Image) -> float:
    w, h = img.size
    crop = img.crop((int(w * 0.25), int(h * 0.58), int(w * 0.75), int(h * 0.96)))
    return _sharpness_proxy(crop)


def _masked_mad(img_a: Image.Image, img_b: Image.Image, mask_img: Image.Image) -> Dict[str, Optional[float]]:
    b_resized = img_b if img_b.size == img_a.size else img_b.resize(img_a.size, Image.Resampling.LANCZOS)
    m_resized = mask_img.convert("L")
    if m_resized.size != img_a.size:
        m_resized = m_resized.resize(img_a.size, Image.Resampling.NEAREST)
    diff = ImageChops.difference(img_a, b_resized)
    d_bytes = diff.tobytes()
    m_bytes = m_resized.tobytes()
    in_sum = 0
    in_cnt = 0
    out_sum = 0
    out_cnt = 0
    for idx, mv in enumerate(m_bytes):
        off = idx * 3
        px_diff = (d_bytes[off] + d_bytes[off + 1] + d_bytes[off + 2]) / 3.0
        if mv >= 128:
            in_sum += px_diff
            in_cnt += 1
        else:
            out_sum += px_diff
            out_cnt += 1
    return {
        "inside_mask_mad": round(in_sum / in_cnt, 4) if in_cnt > 0 else None,
        "outside_mask_mad": round(out_sum / out_cnt, 4) if out_cnt > 0 else None,
    }


def evaluate_images(
    image_paths: List[Path],
    *,
    source_path: Optional[Path] = None,
    mask_path: Optional[Path] = None,
) -> Dict[str, Any]:
    loaded: List[tuple[str, Path, Image.Image]] = []
    for p in image_paths:
        with Image.open(p) as raw:
            loaded.append((p.name, p, raw.convert("RGB").copy()))

    src_img: Optional[Image.Image] = None
    src_luma: Optional[float] = None
    if source_path and source_path.is_file():
        with Image.open(source_path) as raw_s:
            src_img = raw_s.convert("RGB").copy()
            src_luma = _face_box_luma(src_img)

    mask_img: Optional[Image.Image] = None
    if mask_path and mask_path.is_file():
        with Image.open(mask_path) as raw_m:
            mask_img = raw_m.convert("L").copy()

    items: List[Dict[str, Any]] = []
    for name, path, im in loaded:
        clips = _clip_rates(im)
        luma = _face_box_luma(im)
        luma_delta_pct = (
            round((luma - src_luma) / max(1.0, src_luma) * 100.0, 2)
            if src_luma is not None
            else None
        )
        hard_fails: List[str] = []
        warnings: List[str] = []
        if luma_delta_pct is not None and luma_delta_pct < -35.0 and luma < 85.0:
            hard_fails.append(f"skin_darkened({luma_delta_pct}%)")
        if clips["clip_high_pct"] > 8.0:
            hard_fails.append(f"overexposed({clips['clip_high_pct']}%)")
        if clips["clip_low_pct"] > 20.0:
            hard_fails.append(f"crushed_blacks({clips['clip_low_pct']}%)")
        in_mad: Optional[float] = None
        out_mad: Optional[float] = None
        if src_img is not None and mask_img is not None:
            mm = _masked_mad(im, src_img, mask_img)
            in_mad = mm["inside_mask_mad"]
            out_mad = mm["outside_mask_mad"]
            if in_mad is not None and in_mad < 4.0:
                hard_fails.append("no_effective_edit")
            if out_mad is not None and out_mad > 3.0:
                warnings.append(f"outside_mask_leak({out_mad})")
        items.append({
            "name": name,
            "size": f"{im.size[0]}x{im.size[1]}",
            "bytes": path.stat().st_size,
            "sharpness": _sharpness_proxy(im),
            "bottom_center_sharpness": _bottom_center_sharpness(im),
            "mad_vs_source": _mad(im, src_img) if src_img is not None else None,
            "inside_mask_mad": in_mad,
            "outside_mask_mad": out_mad,
            "skin_luma": luma,
            "skin_luma_delta_pct": luma_delta_pct,
            "clip_low_pct": clips["clip_low_pct"],
            "clip_high_pct": clips["clip_high_pct"],
            "hard_fails": hard_fails,
            "warnings": warnings,
        })

    pairwise: Dict[str, Dict[str, float]] = {}
    for n1, _p1, im1 in loaded:
        row: Dict[str, float] = {}
        for n2, _p2, im2 in loaded:
            row[n2] = 0.0 if n1 == n2 else _mad(im1, im2)
        pairwise[n1] = row

    return {"items": items, "pairwise_mad": pairwise}


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Pure-Pillow image benchmark evaluator")
    ap.add_argument("--source", type=Path, default=None, help="Optional baseline source image")
    ap.add_argument("--mask", type=Path, default=None, help="Optional inpaint mask image (white=edited region)")
    ap.add_argument("--json", action="store_true", help="Output JSON instead of Markdown")
    ap.add_argument(
        "--assert-min-mad",
        action="append",
        default=[],
        help="Assert pairwise MAD >= threshold, format NAME_A:NAME_B:THRESHOLD",
    )
    ap.add_argument("images", nargs="+", type=Path, help="Images to evaluate")
    args = ap.parse_args(argv)

    rep = evaluate_images(args.images, source_path=args.source, mask_path=args.mask)
    failed_assertions: List[str] = []
    for spec in args.assert_min_mad:
        parts = spec.split(":")
        if len(parts) != 3:
            failed_assertions.append(f"invalid assert spec: {spec}")
            continue
        na, nb, thr_s = parts
        thr = float(thr_s)
        actual = (rep["pairwise_mad"].get(na) or {}).get(nb)
        if actual is None or actual < thr:
            failed_assertions.append(f"MAD({na}, {nb})={actual} < {thr}")

    if args.json:
        print(json.dumps(rep, ensure_ascii=False, indent=2))
        return 1 if failed_assertions else 0

    if args.mask is not None:
        print("| Image | Size | Bytes | Sharpness | MAD vs Src | In-Mask MAD | Out-Mask MAD | Skin Luma Δ% | Low/High Clip% | Hard Fails |")
        print("| :--- | :---: | ---: | ---: | ---: | ---: | ---: | ---: | :---: | :--- |")
        for it in rep["items"]:
            hf_parts = list(it["hard_fails"]) + [f"WARN:{w}" for w in it.get("warnings", [])]
            hf = ", ".join(hf_parts) if hf_parts else "PASS"
            print(
                f"| `{it['name']}` | {it['size']} | {it['bytes']} | {it['sharpness']} "
                f"| {it['mad_vs_source']} | {it['inside_mask_mad']} | {it['outside_mask_mad']} "
                f"| {it['skin_luma_delta_pct']} | {it['clip_low_pct']}/{it['clip_high_pct']} | {hf} |"
            )
    else:
        print("| Image | Size | Bytes | Sharpness | MAD vs Src | Skin Luma Δ% | Low/High Clip% | Hard Fails |")
        print("| :--- | :---: | ---: | ---: | ---: | ---: | :---: | :--- |")
        for it in rep["items"]:
            hf = ", ".join(it["hard_fails"]) if it["hard_fails"] else "PASS"
            print(
                f"| `{it['name']}` | {it['size']} | {it['bytes']} | {it['sharpness']} "
                f"| {it['mad_vs_source']} | {it['skin_luma_delta_pct']} "
                f"| {it['clip_low_pct']}/{it['clip_high_pct']} | {hf} |"
            )
    print("\n### Pairwise MAD Matrix")
    names = [it["name"] for it in rep["items"]]
    print("| | " + " | ".join(f"`{n}`" for n in names) + " |")
    print("| :--- |" + " ---: |" * len(names))
    for n1 in names:
        vals = " | ".join(f"{rep['pairwise_mad'][n1][n2]:.2f}" for n2 in names)
        print(f"| `{n1}` | {vals} |")
    if failed_assertions:
        print("\nASSERT_FAILURES:", "; ".join(failed_assertions), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
