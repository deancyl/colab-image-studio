"""Regression tests for universal HSV color-mask pre-tint edit workflow and per-model edit settings."""

from __future__ import annotations

import base64
import io
import sys
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from core.image_edit_utils import generate_color_mask_and_pretint, recommend_edit_settings  # type: ignore
from main import create_app  # type: ignore


def _synthetic_outfit_png_b64() -> str:
    """Create a 128x192 test PNG: white shirt on top (y<70), emerald skirt below (y>=70)."""
    img = Image.new("RGB", (128, 192), (240, 240, 242))
    d = ImageDraw.Draw(img)
    # White shirt slightly cool-tinted (low saturation — MUST NOT be masked!)
    d.rectangle([24, 24, 104, 68], fill=(232, 238, 236))
    # Emerald green skirt in waist_to_hem region
    d.rectangle([24, 72, 104, 168], fill=(28, 138, 86))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


class _DummyAdapter:
    def close(self) -> None:
        return None


class TestImageEditClosure(unittest.TestCase):
    def test_hsv_pretint_shifts_green_skirt_and_preserves_white_shirt(self) -> None:
        b64 = _synthetic_outfit_png_b64()
        res = generate_color_mask_and_pretint(
            b64,
            source_color="green",
            target_color="burgundy",
            roi="waist_to_hem",
        )
        self.assertGreater(res["matched_pixels"], 4000)

        out = Image.open(io.BytesIO(base64.b64decode(res["pretinted_image_b64"]))).convert("RGB")
        # Emerald skirt center MUST shift strongly from green (G>R) to burgundy red (R>G)
        sr, sg, sb = out.getpixel((64, 120))
        self.assertGreater(sr, sg + 40, f"Skirt did not shift to burgundy: {(sr, sg, sb)}")

        # White shirt center MUST stay untouched!
        wr, wg, wb = out.getpixel((64, 44))
        self.assertEqual((wr, wg, wb), (232, 238, 236))

        # Mask center on skirt is white, mask center on shirt is black
        msk = Image.open(io.BytesIO(base64.b64decode(res["mask_image_b64"]))).convert("L")
        self.assertGreater(msk.getpixel((64, 120)), 220)
        self.assertEqual(msk.getpixel((64, 44)), 0)

    def test_recommend_edit_settings_covers_all_primary_models(self) -> None:
        q = recommend_edit_settings("qwen-image-21-turbo-uncensored")
        self.assertEqual(q["recommended_mode"], "edit")
        self.assertFalse(q["requires_mask"])

        c = recommend_edit_settings("cyberrealistic-xl-nsfw")
        self.assertEqual(c["recommended_mode"], "inpaint")
        self.assertTrue(c["use_pretint"])
        self.assertAlmostEqual(c["recommended_strength"], 0.46)

        ill = recommend_edit_settings("illustrious-xl-uncensored")
        self.assertEqual(ill["recommended_mode"], "img2img")
        self.assertTrue(ill["use_pretint"])
        self.assertAlmostEqual(ill["recommended_strength"], 0.80)
        self.assertAlmostEqual(ill["recommended_inpaint_strength"], 0.55)
        self.assertAlmostEqual(ill["recommended_inpaint_strength_structure"], 0.62)

        me = recommend_edit_settings("moss-image-edit")
        self.assertEqual(me["recommended_mode"], "edit")
        self.assertIn("LoRA", me["note"])

    def test_api_edit_pretint_endpoint_and_ui_contract(self) -> None:
        with tempfile.TemporaryDirectory() as tmpd:
            app, _rm, _cfg = create_app(app_root=Path(tmpd), adapter_override=_DummyAdapter())
            client = TestClient(app)
            r = client.post(
                "/api/edit/pretint",
                json={
                    "image_b64": _synthetic_outfit_png_b64(),
                    "source_color": "green",
                    "target_color": "burgundy",
                    "roi": "waist_to_hem",
                    "scenario_id": "cyberrealistic-xl-nsfw",
                },
            )
            self.assertEqual(r.status_code, 200)
            data = r.json()
            self.assertTrue(data["ok"])
            self.assertGreater(data["matched_pixels"], 4000)
            self.assertEqual(data["recommended"]["recommended_mode"], "inpaint")

            r_bad = client.post("/api/edit/pretint", json={"image_b64": ""})
            self.assertEqual(r_bad.status_code, 400)

        html = (ROOT / "src" / "static" / "index.html").read_text(encoding="utf-8-sig")
        self.assertIn('id="btnAutoPretint"', html)
        self.assertIn("?v=1.3.1", html)
        js = (ROOT / "src" / "static" / "app.js").read_text(encoding="utf-8-sig")
        self.assertIn("/api/edit/pretint", js)
        self.assertIn("state.pretintMaskB64", js)


if __name__ == "__main__":
    unittest.main()
