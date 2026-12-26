"""Tests for v1.3.3 model catalog calibration, MOSS GGUF LoRAs, mask bleed, and FLUX.3 Image Klein."""

from __future__ import annotations

import base64
import io
import sys
import unittest
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from core.image_edit_utils import (
    align_inpaint_inputs,
    apply_mask_bleed_b64,
    prepare_inpaint_crop,
    soften_mask_image,
)
from core.model_catalog import (
    CURATED_LORAS,
    SCENARIO_PRESETS,
    get_scenario,
    list_scenarios,
)
from routers.studio_router import GenerateBody


def _b64(img: Image.Image) -> str:
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


class TestV133CatalogAndBleed(unittest.TestCase):
    def test_vram_calibration_and_moss_step_tiers(self) -> None:
        qwen = get_scenario("qwen-image-21-turbo-uncensored")
        moss = get_scenario("moss-image-sft-turbo")
        zimg = get_scenario("z-image-turbo")

        self.assertAlmostEqual(qwen["estimated_vram_gib"], 9.5)
        self.assertAlmostEqual(moss["estimated_vram_gib"], 8.1)
        self.assertAlmostEqual(zimg["estimated_vram_gib"], 6.6)

        self.assertEqual(moss["recommended_min_steps"], 8)
        self.assertEqual(moss["default_steps"], 10)
        self.assertEqual(moss["recommended_max_steps"], 12)

    def test_non_edit_models_avoid_misleading_badges(self) -> None:
        for sc in SCENARIO_PRESETS:
            caps = sc.get("capabilities") or {}
            if not caps.get("edit", False) and (caps.get("img2img") or caps.get("inpaint")):
                joined = " ".join(sc.get("badges") or []) + " " + str(sc.get("subtitle") or "")
                self.assertNotIn("不支持改图", joined, f"misleading badge on {sc['id']}")

        mm = get_scenario("semireal-illustrious-25d")
        il = get_scenario("illustrious-xl-uncensored")
        self.assertIn("仅图生图/重绘", mm["badges"])
        self.assertIn("仅图生图/重绘", il["badges"])

    def test_moss_nsfw_gguf_loras_in_curated_catalog(self) -> None:
        by_name = {x["name"]: x for x in CURATED_LORAS}
        alt_name = "MOSS-Image-NSFW-Uncensored-LoRA-Alternative-1750-F16.gguf"
        orig_name = "MOSS-Image-NSFW-Uncensored-LoRA-F16.gguf"
        self.assertIn(alt_name, by_name)
        self.assertIn(orig_name, by_name)

        alt = by_name[alt_name]
        self.assertEqual(alt["family"], "moss")
        self.assertIn("moss", alt["families"])
        self.assertEqual(alt["format"], "gguf")
        self.assertFalse(alt["requires_key"])
        self.assertEqual(alt["size_bytes"], 74365536)
        self.assertEqual(alt["trigger_tags"], "moss_xvstyle")
        self.assertEqual(
            alt["url"],
            "https://huggingface.co/axiomofmind/Moss-image-nsfw-uncensored-lora-GGUF/resolve/main/"
            "MOSS-Image-NSFW-Uncensored-LoRA-Alternative-1750-F16.gguf",
        )

    def test_flux3_image_klein_experimental_entry(self) -> None:
        primary_ids = {s["id"] for s in list_scenarios(include_retired=False) if s.get("tier") == "primary"}
        self.assertEqual(len(primary_ids), 6)

        f3 = get_scenario("flux3-image-klein")
        self.assertEqual(f3["id"], "flux3-image-klein")
        self.assertEqual(f3["tier"], "legacy")
        self.assertFalse(f3["recommended"])
        self.assertIn("实测验证中", f3["badges"])
        self.assertTrue(f3["offload_to_cpu"])
        self.assertEqual(f3["default_steps"], 16)
        self.assertAlmostEqual(f3["default_cfg"], 1.0)
        self.assertAlmostEqual(f3["default_flow_shift"], 6.93)
        self.assertTrue(f3["capabilities"]["edit"])
        self.assertEqual(f3["model_spec"]["diffusion_repo"], "leejet/flux-3-image-klein-GGUF")
        self.assertEqual(f3["model_spec"]["diffusion_file"], "flux3-image-klein-Q4_K.gguf")
        self.assertEqual(f3["model_spec"]["llm_repo"], "unsloth/Qwen3-VL-4B-Instruct-GGUF")
        self.assertEqual(f3["model_spec"]["llm_file"], "Qwen3-VL-4B-Instruct-Q4_K_M.gguf")
        self.assertEqual(f3["model_spec"]["vae_repo"], "Comfy-Org/MOSS-Image")
        self.assertEqual(f3["model_spec"]["vae_file"], "vae/flux2-vae.safetensors")

    def test_mask_bleed_dilates_before_feather_and_router_schema(self) -> None:
        m = Image.new("L", (100, 100), 0)
        for y in range(40, 60):
            for x in range(40, 60):
                m.putpixel((x, y), 255)

        bled = soften_mask_image(m, bleed_px=8, dilate_px=0, feather_px=0)
        self.assertEqual(bled.getpixel((32, 50)), 255)
        self.assertEqual(bled.getpixel((31, 50)), 0)
        self.assertEqual(bled.getpixel((67, 50)), 255)
        self.assertEqual(bled.getpixel((68, 50)), 0)

        bled_b64 = apply_mask_bleed_b64(_b64(m), bleed_px=8)
        with Image.open(io.BytesIO(base64.b64decode(bled_b64))) as out:
            self.assertEqual(out.getpixel((32, 50)), 255)
            self.assertEqual(out.getpixel((31, 50)), 0)

        # Clamping upper bound to 32 px
        clamped_b64 = apply_mask_bleed_b64(_b64(m), bleed_px=99)
        with Image.open(io.BytesIO(base64.b64decode(clamped_b64))) as out_c:
            self.assertEqual(out_c.getpixel((8, 50)), 255)
            self.assertEqual(out_c.getpixel((7, 50)), 0)

        # align_inpaint_inputs & prepare_inpaint_crop accept bleed_px
        orig = Image.new("RGB", (256, 256), (10, 20, 30))
        mask256 = Image.new("L", (256, 256), 0)
        for y in range(100, 140):
            for x in range(100, 140):
                mask256.putpixel((x, y), 255)
        aligned = align_inpaint_inputs(_b64(orig), _b64(mask256), width=256, height=256, bleed_px=6, dilate_px=0, feather_px=0)
        with Image.open(io.BytesIO(base64.b64decode(aligned["mask_image_b64"]))) as am:
            self.assertEqual(am.getpixel((94, 120)), 255)
            self.assertEqual(am.getpixel((93, 120)), 0)
        crop = prepare_inpaint_crop(_b64(orig), _b64(mask256), bleed_px=6, dilate_px=0, feather_px=0)
        self.assertIsNotNone(crop)

        # GenerateBody default + bounds
        body_def = GenerateBody(prompt="test", mode="inpaint")
        self.assertEqual(body_def.mask_bleed_px, 8)
        body_zero = GenerateBody(prompt="test", mode="inpaint", mask_bleed_px=0)
        self.assertEqual(body_zero.mask_bleed_px, 0)
        with self.assertRaises(Exception):
            GenerateBody(prompt="test", mode="inpaint", mask_bleed_px=40)


if __name__ == "__main__":
    unittest.main()
