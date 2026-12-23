"""Regression tests for v1.2.2 empirical anti-collapse remediation closure."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from core.engine_base import GenerateRequest  # type: ignore
from core.engine_sdcpp import ALLOWED_SAMPLERS, StableDiffusionCppEngine, build_sdcpp_cli_args  # type: ignore
from core.model_catalog import get_scenario  # type: ignore
from core.prompt_guard import analyze_prompt_risks  # type: ignore
from core.prompt_optimizer import DEFAULT_SDXL_PHOTO_NEG, optimize_prompt  # type: ignore


class TestV122Remediation(unittest.TestCase):
    def test_nan_white_image_combo_guard_and_safe_combo(self) -> None:
        ill = get_scenario("illustrious-xl-uncensored")
        bad = analyze_prompt_risks(
            "1girl, solo, portrait",
            scenario=ill,
            width=832,
            height=1216,
            cfg_scale=4.5,
            sampler="dpm++2m",
            scheduler="karras",
            clip_skip=1,
        )
        self.assertTrue(bad["has_high_risk"])
        self.assertEqual(bad["issues"][0]["code"], "nan_white_image_combo")
        self.assertEqual(bad["issues"][0]["action"], "fix_illustrious_nan_combo")

        good = analyze_prompt_risks(
            "1girl, solo, portrait",
            scenario=ill,
            width=832,
            height=1216,
            cfg_scale=4.5,
            sampler="euler_a",
            scheduler="beta",
            clip_skip=2,
        )
        codes = [it["code"] for it in good["issues"]]
        self.assertNotIn("nan_white_image_combo", codes)

    def test_nsfw_armor_priming_and_thumb_and_crossed_hands_guards(self) -> None:
        moss = get_scenario("moss-image-sft")
        # 1) Armor priming + nude intent -> warn
        r_armor = analyze_prompt_risks(
            "明确成年女性，原本穿着的银红色紧身战衣已被撕裂剥落，胸部裸露。",
            scenario=moss,
            width=768,
            height=1280,
            cfg_scale=2.5,
            cache_mode="spectrum",
        )
        codes_armor = [it["code"] for it in r_armor["issues"]]
        self.assertIn("nsfw_armor_priming", codes_armor)
        # Spectrum MUST NOT trigger easycache_complex_pose!
        self.assertNotIn("easycache_complex_pose", codes_armor)

        # 2) Contradictory thumb anchor with palms forward -> info
        r_thumb = analyze_prompt_risks(
            "双臂向两侧自然抬起，双手掌心朝前，拇指位于正确内侧。",
            scenario=moss,
            width=768,
            height=1280,
            cfg_scale=2.5,
            cache_mode="spectrum",
        )
        self.assertIn("contradictory_thumb_anchor", [it["code"] for it in r_thumb["issues"]])

        # 3) SDXL kneeling pose without separated hands anchor -> info
        cyber = get_scenario("cyberrealistic-xl-nsfw")
        r_hands = analyze_prompt_risks(
            "raw candid photo, adult woman kneeling on white silk bed, nude",
            scenario=cyber,
            width=832,
            height=1216,
            cfg_scale=4.5,
        )
        self.assertIn("crossed_hands_risk", [it["code"] for it in r_hands["issues"]])

        # 4) Once arms wide apart / hands separated present -> zero false positive
        r_hands_ok = analyze_prompt_risks(
            "raw candid photo, adult woman kneeling on white silk bed, nude, arms wide apart, hands separated",
            scenario=cyber,
            width=832,
            height=1216,
            cfg_scale=4.5,
        )
        self.assertNotIn("crossed_hands_risk", [it["code"] for it in r_hands_ok["issues"]])

        # 5) Safe normal prompt -> zero false positives for all 4 new rules
        r_safe = analyze_prompt_risks(
            "A serene alpine lake at sunrise with pine trees and mist.",
            scenario=moss,
            width=768,
            height=1280,
            cfg_scale=2.5,
            cache_mode="spectrum",
        )
        self.assertEqual(r_safe["issues"], [])

    def test_optimizer_bare_first_and_sdxl_photo_areola_guards(self) -> None:
        moss = get_scenario("moss-image-sft")
        out_cn = optimize_prompt(
            "女战士，全裸，雨夜废墟",
            scenario=moss,
            mode="txt2img",
            current_negative="",
        )
        self.assertIn("肌肤大片自然裸露", out_cn["prompt"])
        self.assertNotIn("高光泽紧身战衣", out_cn["prompt"])
        self.assertNotIn("双腿与双脚落地", out_cn["prompt"])

        cyber = get_scenario("cyberrealistic-xl-nsfw")
        out_photo = optimize_prompt(
            "adult woman kneeling on bed, nude",
            scenario=cyber,
            mode="txt2img",
            current_negative="",
        )
        self.assertIn("symmetrical natural breasts", out_photo["prompt"])
        self.assertIn("arms apart, hands separated", out_photo["prompt"])
        self.assertIn("deformed nipples", DEFAULT_SDXL_PHOTO_NEG)
        self.assertIn("crossed hands", out_photo["negative_prompt"])

    def test_sdcpp_new_samplers_sigmas_scheduler_and_spectrum_telemetry(self) -> None:
        self.assertIn("res_2s", ALLOWED_SAMPLERS)
        self.assertIn("dpm++2m_sde_bt", ALLOWED_SAMPLERS)
        cli = build_sdcpp_cli_args({
            "sd_server_port": 8088,
            "model_mode": "diffusion_model",
            "scheduler": "simple",
            "sigmas": "qwen-image-2.1-turbo",
            "cache_mode": "spectrum",
            "cache_option": "warmup=4,stop=0.9",
        })
        self.assertIn("--sigmas", cli)
        self.assertIn("qwen-image-2.1-turbo", cli)
        self.assertIn("spectrum", cli)

        req = GenerateRequest(
            prompt="test",
            width=768,
            height=1280,
            steps=10,
            cfg_scale=1.0,
            sampler="res_2s",
            scheduler="sgm_uniform",
            clip_skip=2,
            seed=42,
        )
        code = StableDiffusionCppEngine().build_generate_code(
            req,
            {"sd_server_port": 8088, "cache_mode": "spectrum"},
            "/content/colab_image_studio/out.png",
        )
        self.assertIn("res_2s", code)
        self.assertIn("sgm_uniform", code)
        self.assertIn("clip_skip", code)
        self.assertIn('"cache_mode": cache_mode_used', code)
        self.assertIn("Spectrum", code)

    def test_frontend_html_exposes_new_samplers_scheduler_and_spectrum_copy(self) -> None:
        html = (ROOT / "src" / "static" / "index.html").read_text(encoding="utf-8-sig")
        self.assertIn('id="schedulerSelect"', html)
        self.assertIn('value="res_2s"', html)
        self.assertIn('value="dpm++2m_sde_bt"', html)
        self.assertIn("Spectrum", html)
        self.assertIn("?v=", html)

        js = (ROOT / "src" / "static" / "app.js").read_text(encoding="utf-8-sig")
        self.assertIn("nan_white_image_combo", js)
        self.assertIn("nsfw_armor_priming", js)
        self.assertIn("contradictory_thumb_anchor", js)
        self.assertIn("crossed_hands_risk", js)
        self.assertIn("Spectrum复用", js)


if __name__ == "__main__":
    unittest.main()
