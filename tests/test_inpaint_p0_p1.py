"""Unit tests for P0+P1 inpaint optimization (Crop & Stitch, softening, API passthrough, JS checks)."""

from __future__ import annotations

import base64
import io
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from core.image_edit_utils import (
    align_inpaint_inputs,
    prepare_inpaint_crop,
    recommend_edit_settings,
    soften_mask_image,
    stitch_inpaint_crop,
)
from core.runtime_manager import composite_masked_inpaint_png
from routers.studio_router import GenerateBody


def _img_to_b64(img: Image.Image) -> str:
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


def _img_to_bytes(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


class TestInpaintP0P1(unittest.TestCase):
    def test_soften_mask_has_smooth_transition(self) -> None:
        m = Image.new("L", (160, 160), 0)
        for y in range(50, 110):
            for x in range(50, 110):
                m.putpixel((x, y), 255)
        soft = soften_mask_image(m, dilate_px=4, feather_px=6)
        self.assertEqual(soft.size, (160, 160))
        self.assertEqual(soft.getpixel((80, 80)), 255)
        self.assertEqual(soft.getpixel((5, 5)), 0)
        vals = {soft.getpixel((x, 80)) for x in range(30, 55)}
        self.assertTrue(any(0 < v < 255 for v in vals), f"expected feathered gradient, got {sorted(vals)}")

    def test_prepare_and_stitch_inpaint_crop(self) -> None:
        orig = Image.new("RGB", (768, 1280), (20, 40, 60))
        mask = Image.new("L", (768, 1280), 0)
        for y in range(400, 560):
            for x in range(300, 460):
                mask.putpixel((x, y), 255)

        orig_b64 = _img_to_b64(orig)
        mask_b64 = _img_to_b64(mask)

        meta = prepare_inpaint_crop(
            orig_b64,
            mask_b64,
            padding_px=48,
            min_side=512,
            max_side=1024,
            dilate_px=4,
            feather_px=10,
        )
        self.assertIsNotNone(meta)
        assert meta is not None
        self.assertEqual(meta["orig_size"], [768, 1280])
        self.assertEqual(meta["crop_width"] % 32, 0)
        self.assertEqual(meta["crop_height"] % 32, 0)
        self.assertGreaterEqual(max(meta["crop_width"], meta["crop_height"]), 512)

        # Simulate generated crop returning a solid warm color
        gen_crop = Image.new("RGB", (meta["crop_width"], meta["crop_height"]), (220, 120, 80))
        stitched_bytes = stitch_inpaint_crop(orig_b64, _img_to_bytes(gen_crop), meta)
        with Image.open(io.BytesIO(stitched_bytes)) as out:
            self.assertEqual(out.size, (768, 1280))
            # Outside mask remains 100% lossless original pixel
            self.assertEqual(out.getpixel((10, 10)), (20, 40, 60))
            self.assertEqual(out.getpixel((700, 1200)), (20, 40, 60))
            # Inside mask center becomes generated color
            self.assertEqual(out.getpixel((380, 480)), (220, 120, 80))
            # Edge transition band is smoothly blended (strictly between 20 and 220 on R channel)
            edge_r = [out.getpixel((x, 480))[0] for x in range(270, 310)]
            self.assertTrue(any(20 < r < 220 for r in edge_r), f"expected blended edge, got {edge_r}")

    def test_prepare_inpaint_crop_fallbacks(self) -> None:
        orig = Image.new("RGB", (256, 256), (10, 10, 10))
        empty_mask = Image.new("L", (256, 256), 0)
        self.assertIsNone(prepare_inpaint_crop(_img_to_b64(orig), _img_to_b64(empty_mask)))

        full_mask = Image.new("L", (256, 256), 255)
        self.assertIsNone(prepare_inpaint_crop(_img_to_b64(orig), _img_to_b64(full_mask)))

    def test_align_inpaint_inputs_matches_32px(self) -> None:
        orig = Image.new("RGB", (500, 700), (30, 50, 70))
        mask = Image.new("L", (300, 400), 0)
        for y in range(100, 200):
            for x in range(100, 200):
                mask.putpixel((x, y), 255)
        aligned = align_inpaint_inputs(_img_to_b64(orig), _img_to_b64(mask), width=768, height=1280, dilate_px=4, feather_px=10)
        self.assertEqual(aligned["width"], 768)
        self.assertEqual(aligned["height"], 1280)
        with Image.open(io.BytesIO(base64.b64decode(aligned["init_image_b64"]))) as iim, \
             Image.open(io.BytesIO(base64.b64decode(aligned["mask_image_b64"]))) as mim:
            self.assertEqual(iim.size, (768, 1280))
            self.assertEqual(mim.size, (768, 1280))

    def test_composite_masked_inpaint_backcompat_and_feather(self) -> None:
        orig = Image.new("RGB", (140, 140), (10, 20, 30))
        gen = Image.new("RGB", (140, 140), (210, 110, 60))
        mask = Image.new("L", (140, 140), 0)
        for y in range(45, 95):
            for x in range(45, 95):
                mask.putpixel((x, y), 255)

        ob, mb, gb = _img_to_b64(orig), _img_to_b64(mask), _img_to_bytes(gen)
        hard_bytes = composite_masked_inpaint_png(ob, mb, gb)
        with Image.open(io.BytesIO(hard_bytes)) as hi:
            self.assertEqual(hi.getpixel((44, 70)), (10, 20, 30))
            self.assertEqual(hi.getpixel((45, 70)), (210, 110, 60))

        soft_bytes = composite_masked_inpaint_png(ob, mb, gb, dilate_px=4, feather_px=6)
        with Image.open(io.BytesIO(soft_bytes)) as si:
            self.assertEqual(si.getpixel((2, 2)), (10, 20, 30))
            self.assertEqual(si.getpixel((70, 70)), (210, 110, 60))
            band = [si.getpixel((x, 70))[0] for x in range(28, 48)]
            self.assertTrue(any(10 < r < 210 for r in band), f"expected soft transition, got {band}")

    def test_generate_body_defaults_and_recommendations(self) -> None:
        body = GenerateBody(prompt="test", mode="inpaint")
        self.assertEqual(body.mask_dilate_px, 4)
        self.assertEqual(body.mask_blur_px, 10)
        self.assertTrue(body.inpaint_only_masked)
        self.assertEqual(body.inpaint_padding_px, 48)

        moss_rec = recommend_edit_settings("moss-image-sft-turbo")
        self.assertAlmostEqual(moss_rec["recommended_inpaint_strength"], 0.50)
        self.assertIn("inpaint_hint", moss_rec)

    def test_clipboard_paste_image_handler_via_node(self) -> None:
        import re
        import shutil
        import subprocess

        node_exe = shutil.which("node")
        if not node_exe:
            self.skipTest("node not installed")

        app_js = (ROOT / "src" / "static" / "app.js").read_text(encoding="utf-8-sig")
        match = re.search(
            r'document\.addEventListener\("paste", \((e)\) => \{.*?\n      \}\);',
            app_js,
            re.DOTALL,
        )
        self.assertIsNotNone(match, "global document paste listener not found in app.js")
        assert match is not None

        script = rf"""
const listeners = {{}};
const document = {{ addEventListener: (name, fn) => {{ listeners[name] = fn; }} }};
const state = {{ activeTab: "txt2img" }};
const switched = [];
const handled = [];
const toasts = [];
const switchTab = (t) => {{ state.activeTab = t; switched.push(t); }};
const handleFile = (f) => handled.push(f);
const toast = (m, kind) => toasts.push({{ m, kind }});

{match.group(0)}

const assert = (cond, msg) => {{ if (!cond) throw new Error(msg); }};
const handler = listeners.paste;
assert(typeof handler === "function", "paste handler not registered");

// 1. Plain text paste is ignored
let prevented = 0;
handler({{
  clipboardData: {{ items: [{{ kind: "string", type: "text/plain" }}], files: [] }},
  preventDefault: () => {{ prevented++; }},
}});
assert(prevented === 0 && switched.length === 0 && handled.length === 0, "text paste must not intercept");

// 2. Image paste on txt2img switches to edit and loads file
const fakePng = {{ name: "clip.png", type: "image/png" }};
handler({{
  clipboardData: {{ items: [{{ kind: "file", type: "image/png", getAsFile: () => fakePng }}], files: [] }},
  preventDefault: () => {{ prevented++; }},
}});
assert(prevented === 1, "image paste must preventDefault");
assert(switched.length === 1 && switched[0] === "edit", "txt2img paste must switch to edit");
assert(handled.length === 1 && handled[0] === fakePng, "image paste must pass file to handleFile");

// 3. Image paste on inpaint stays on inpaint
state.activeTab = "inpaint";
const fakeJpg = {{ name: "clip.jpg", type: "image/jpeg" }};
handler({{
  clipboardData: {{ items: [], files: [fakeJpg] }},
  preventDefault: () => {{ prevented++; }},
}});
assert(prevented === 2, "files fallback paste must preventDefault");
assert(switched.length === 1, "inpaint paste must not switch tab");
assert(handled.length === 2 && handled[1] === fakeJpg, "files fallback must load image");
console.log("PASTE_OK");
"""
        proc = subprocess.run([node_exe, "-e", script], capture_output=True, timeout=10)
        stdout = proc.stdout.decode("utf-8", errors="replace")
        stderr = proc.stderr.decode("utf-8", errors="replace")
        self.assertEqual(proc.returncode, 0, f"node failed:\nSTDOUT: {stdout}\nSTDERR: {stderr}")
        self.assertIn("PASTE_OK", stdout)


if __name__ == "__main__":
    unittest.main()
