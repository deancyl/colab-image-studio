"""TDD tests for v1.2.8: /sdcpp/v1/img_gen split, ahegao safe guard, RouWei preset, curated LoRA auto-download & restart."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from core.engine_base import GenerateRequest, LoraSpec
from core.engine_sdcpp import StableDiffusionCppEngine
from core.model_catalog import CURATED_LORAS, SCENARIO_PRESETS
from core.prompt_guard import analyze_prompt_risks


class TestV128ImgGenAndLora(unittest.TestCase):
    def test_sdcpp_all_modes_use_native_img_gen_with_ref_isolation(self) -> None:
        eng = StableDiffusionCppEngine()
        plan = {"sd_server_port": 8088, "family": "sdxl", "model_spec": {}}

        req_i2i = GenerateRequest(
            mode="img2img",
            prompt="1girl, silver hair",
            init_image_b64="aGVsbG8=",
            strength=0.68,
            width=768,
            height=1344,
            steps=26,
            cfg_scale=5.5,
            sampler="euler_a",
        )
        code_i2i = eng.build_generate_code(req_i2i, plan, "/content/out.png")
        self.assertIn("/sdcpp/v1/img_gen", code_i2i)
        self.assertIn("poll_url", code_i2i)
        self.assertIn("0.68", code_i2i)
        self.assertIn('"ref_images": []', code_i2i)

        req_edit = GenerateRequest(
            mode="edit",
            prompt="把裙子改成酒红色",
            init_image_b64="aGVsbG8=",
            strength=0.75,
            width=768,
            height=1280,
            steps=8,
            cfg_scale=1.0,
            sampler="euler",
        )
        code_edit = eng.build_generate_code(req_edit, plan, "/content/out2.png")
        self.assertIn("/sdcpp/v1/img_gen", code_edit)
        self.assertIn('"ref_images": ["aGVsbG8="]', code_edit)
        self.assertNotIn("/v1/images/edits", code_edit)

        req_inp = GenerateRequest(
            mode="inpaint",
            prompt="修复表情",
            init_image_b64="aGVsbG8=",
            mask_image_b64="d29ybGQ=",
            strength=0.55,
            width=512,
            height=512,
            steps=10,
            cfg_scale=1.0,
            sampler="euler",
        )
        code_inp = eng.build_generate_code(req_inp, plan, "/content/out3.png")
        self.assertIn("/sdcpp/v1/img_gen", code_inp)
        self.assertIn('"ref_images": []', code_inp)
        self.assertIn('"mask_image": "d29ybGQ="', code_inp)
        self.assertNotIn("/v1/images/edits", code_inp)

    def test_ahegao_black_char_risk_on_qwen_and_moss(self) -> None:
        qwen_sc = {"id": "qwen-image-21-turbo-uncensored", "family": "qwen-image-2.1", "prompt_lang": "bilingual_llm"}
        rep = analyze_prompt_risks("同人物，被触手捆绑，阿黑颜", scenario=qwen_sc, mode="edit", has_init_image=True)
        codes = [i["code"] for i in rep["issues"]]
        self.assertIn("ahegao_black_char_risk", codes)
        hit = [i for i in rep["issues"] if i["code"] == "ahegao_black_char_risk"][0]
        self.assertEqual(hit["action"], "expand_ahegao_safe")
        repl = str(hit["payload"]["replacement"])
        self.assertNotIn("黑", repl)
        self.assertIn("翻白眼", repl)

        # English CLIP SDXL should NOT raise Qwen ahegao black-char risk (it raises sdxl_cjk_prompt)
        rw_sc = {"id": "rouwei-08-epsilon", "family": "sdxl", "prompt_lang": "english_clip"}
        rep_rw = analyze_prompt_risks("同人物，阿黑颜", scenario=rw_sc, mode="img2img", has_init_image=True)
        rw_codes = [i["code"] for i in rep_rw["issues"]]
        self.assertNotIn("ahegao_black_char_risk", rw_codes)
        self.assertIn("sdxl_cjk_prompt", rw_codes)

    def test_rouwei_preset_and_curated_loras_catalog(self) -> None:
        self.assertEqual(SCENARIO_PRESETS[0]["id"], "moss-image-sft-turbo")
        ids = {s["id"]: s for s in SCENARIO_PRESETS}
        self.assertIn("rouwei-08-epsilon", ids)
        rw = ids["rouwei-08-epsilon"]
        self.assertEqual(rw["tier"], "legacy")
        self.assertEqual(rw["model_spec"]["checkpoint_repo"], "Minthy/RouWei-0.8")
        self.assertEqual(rw["model_spec"]["checkpoint_file"], "rouwei_080_epsilon_fp16.safetensors")

        self.assertGreaterEqual(len(CURATED_LORAS), 3)
        names = {x["name"]: x for x in CURATED_LORAS}
        self.assertIn("tentacle_pit_restrained_v2_Illustrious", names)
        tp = names["tentacle_pit_restrained_v2_Illustrious"]
        self.assertTrue(str(tp["url"]).startswith("https://huggingface.co/"))
        self.assertIn("hair ornament", str(tp.get("recommended_negative") or ""))

    def test_runtime_manager_lora_download_script_safety(self) -> None:
        from core.runtime_manager import build_lora_ensure_script

        script = build_lora_ensure_script([
            LoraSpec(
                name="../evil/../../bad",
                weight=0.8,
                url="https://example.com/malicious.safetensors",
            ),
            LoraSpec(
                name="tentacle_pit_restrained_v2_Illustrious",
                weight=0.68,
                url="https://huggingface.co/nashikone/iroiroLoRA/resolve/main/Illustrious-XL-v0.1/T/tentacle_pit_restrained_v2_Illustrious.safetensors",
            ),
        ])
        self.assertNotIn("example.com", script)
        self.assertNotIn("../evil", script)
        self.assertIn("tentacle_pit_restrained_v2_Illustrious.safetensors", script)
        self.assertIn("sd-server", script)
        self.assertIn("NEEDS_RESTART", script)


if __name__ == "__main__":
    unittest.main()
