"""TDD contract tests for v1.2.9: sampler invariant, native img_gen schema, LoRA sanitize/struct, eval_bench."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
SCRIPTS = ROOT / "scripts"
for p in (SRC, SCRIPTS):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from core.engine_base import GenerateRequest, LoraSpec
from core.engine_sdcpp import ALLOWED_SAMPLERS, StableDiffusionCppEngine
from core.model_catalog import CURATED_LORAS, SCENARIO_PRESETS


class TestV129ContractAndEval(unittest.TestCase):
    def test_all_scenario_default_samplers_are_allowed(self) -> None:
        for sc in SCENARIO_PRESETS:
            sid = sc["id"]
            sampler = sc.get("default_sampler", "")
            self.assertIn(
                sampler,
                ALLOWED_SAMPLERS,
                f"scenario {sid} has invalid default_sampler={sampler!r}",
            )
        rw = {s["id"]: s for s in SCENARIO_PRESETS}["rouwei-08-epsilon"]
        self.assertEqual(rw["default_sampler"], "dpm++2m")
        self.assertNotIn("lowres", rw.get("default_negative", "").lower())
        self.assertNotIn("dpmpp2m", rw.get("t4_eta_text", ""))

    def test_curated_loras_include_uncensored_and_refined_negative(self) -> None:
        by_name = {x["name"]: x for x in CURATED_LORAS}
        tp = by_name["tentacle_pit_restrained_v2_Illustrious"]
        self.assertIn("uncensored", str(tp.get("trigger_tags", "")).lower())
        neg = str(tp.get("recommended_negative", "")).lower()
        self.assertIn("mosaic censoring", neg)
        self.assertIn("blurry genitals", neg)

    def test_native_img2img_schema_marker_and_structured_lora(self) -> None:
        eng = StableDiffusionCppEngine()
        plan = {"sd_server_port": 9099, "family": "sdxl", "model_spec": {}}
        req = GenerateRequest(
            mode="img2img",
            prompt="1girl, uncensored",
            init_image_b64="aGVsbG8=",
            strength=0.68,
            width=832,
            height=1472,
            steps=32,
            cfg_scale=5.5,
            sampler="dpm++2m",
            scheduler="karras",
            loras=[LoraSpec(name="tentacle_pit_restrained_v2_Illustrious", weight=0.68)],
        )
        code = eng.build_generate_code(req, plan, "/content/out.png")
        self.assertIn("/sdcpp/v1/img_gen", code)
        self.assertIn("IMAGE_GEN_RESULT:", code)
        self.assertIn("remote_path", code)
        self.assertIn("sample_params", code)
        self.assertIn('"lora"', code)
        self.assertIn("tentacle_pit_restrained_v2_Illustrious.safetensors", code)
        self.assertIn("actual_steps", code)
        self.assertIn("isinstance(item, str)", code)
        # Ensure pure-string check precedes any item.get()
        idx_str = code.index("item if isinstance(item, str)")
        self.assertLess(idx_str, code.index("item.get("))
        # Ensure no raw <lora:...> tag leaked into native prompt
        self.assertNotIn("<lora:", code)

    def test_lora_filename_sanitizer_and_port_param(self) -> None:
        from core.engine_base import sanitize_lora_filename
        from core.runtime_manager import build_lora_ensure_script

        self.assertEqual(sanitize_lora_filename("../evil/../../bad"), "")
        self.assertEqual(
            sanitize_lora_filename("tentacle_pit_restrained_v2_Illustrious"),
            "tentacle_pit_restrained_v2_Illustrious.safetensors",
        )
        self.assertEqual(
            sanitize_lora_filename("my lora!.safetensors"),
            "my_lora_.safetensors",
        )
        script = build_lora_ensure_script(
            [
                LoraSpec(
                    name="tentacle_pit_restrained_v2_Illustrious",
                    weight=0.68,
                    url="https://huggingface.co/nashikone/iroiroLoRA/resolve/main/Illustrious-XL-v0.1/T/tentacle_pit_restrained_v2_Illustrious.safetensors",
                )
            ],
            port=9123,
        )
        self.assertIn("127.0.0.1:9123/v1/models", script)
        self.assertIn("/proc", script)
        self.assertIn("environ", script)
        self.assertIn("log_tail", script)
        self.assertNotIn("ps aux", script)

    def test_txt2img_with_lora_uses_structured_img_gen_and_aligned_cache_regex(self) -> None:
        eng = StableDiffusionCppEngine()
        plan = {"sd_server_port": 8088, "family": "sdxl", "model_spec": {}}
        req = GenerateRequest(
            mode="txt2img",
            prompt="1girl, uncensored",
            width=832,
            height=1472,
            steps=28,
            cfg_scale=5.5,
            sampler="dpm++2m",
            scheduler="karras",
            loras=[LoraSpec(name="tentacle_pit_restrained_v2_Illustrious", weight=0.68)],
        )
        code = eng.build_generate_code(req, plan, "/content/t2i.png")
        self.assertIn("/sdcpp/v1/img_gen", code)
        self.assertIn('"lora"', code)
        self.assertNotIn("<lora:", code)
        self.assertIn("IMAGE_GEN_RESULT:", code)
        self.assertIn("EasyCache skipped", code)
        self.assertIn("Spectrum", code)
        self.assertIn("SD_SERVER_LOG_TAIL", code)

    def test_prompt_guard_code_rank_and_optimizer_fallback_version(self) -> None:
        guard_src = (SRC / "core" / "prompt_guard.py").read_text(encoding="utf-8-sig")
        self.assertIn('"ahegao_black_char_risk"', guard_src)
        rank_slice = guard_src[guard_src.index("code_rank"):guard_src.index("code_rank") + 600]
        self.assertIn("ahegao_black_char_risk", rank_slice)

        opt_src = (SRC / "core" / "prompt_optimizer.py").read_text(encoding="utf-8-sig")
        self.assertNotIn('"1.2.0"', opt_src)

    def test_eval_bench_pure_pillow_metrics(self) -> None:
        import eval_bench

        with tempfile.TemporaryDirectory() as tmpd:
            td = Path(tmpd)
            img_a = Image.new("RGB", (64, 64), (200, 200, 200))
            img_b = Image.new("RGB", (64, 64), (200, 200, 200))
            img_c = Image.new("RGB", (64, 64), (20, 20, 20))
            pa, pb, pc = td / "a.png", td / "b.png", td / "c.png"
            img_a.save(pa)
            img_b.save(pb)
            img_c.save(pc)
            rep = eval_bench.evaluate_images([pa, pb, pc], source_path=pa)
            self.assertEqual(rep["pairwise_mad"]["a.png"]["b.png"], 0.0)
            self.assertGreater(rep["pairwise_mad"]["a.png"]["c.png"], 170.0)
            self.assertEqual(len(rep["items"]), 3)
            self.assertIn("skin_luma_delta_pct", rep["items"][2])
            self.assertIn("bottom_center_sharpness", rep["items"][0])

            rc_ok = eval_bench.main([
                "--source", str(pa),
                "--assert-min-mad", "a.png:c.png:100.0",
                str(pa), str(pb), str(pc),
            ])
            self.assertEqual(rc_ok, 0)
            rc_fail = eval_bench.main([
                "--source", str(pa),
                "--assert-min-mad", "a.png:b.png:12.0",
                str(pa), str(pb), str(pc),
            ])
            self.assertNotEqual(rc_fail, 0)


if __name__ == "__main__":
    unittest.main()
