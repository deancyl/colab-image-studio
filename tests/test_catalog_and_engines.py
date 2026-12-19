"""Tests for binary VRAM budget calculation, model catalog, and dual-engine script builders."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

SRC_DIR = Path(__file__).resolve().parent.parent / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from core.engine_base import GenerateRequest, LoraSpec
from core.engine_comfy_diffusers import ComfyHeadlessEngine, validate_comfy_workflow_json
from core.engine_sdcpp import StableDiffusionCppEngine, build_sdcpp_cli_args
from core.model_catalog import assess_vram_fit, get_gpu_budget, list_scenarios, mib_to_gib, validate_custom_model_source


class TestCatalogAndEngines(unittest.TestCase):
    def test_true_binary_vram_budget(self) -> None:
        self.assertEqual(mib_to_gib(15360), 15.0)
        t4 = get_gpu_budget("T4")
        self.assertEqual(t4["total_gib"], 15.0)
        self.assertEqual(t4["usable_gib"], 14.25)
        fit = assess_vram_fit(7.8, "T4")
        self.assertEqual(fit["level"], "comfortable")
        self.assertGreater(fit["headroom_gib"], 6.0)

    def test_sdcpp_cli_args_and_lora_injection(self) -> None:
        args_dit = build_sdcpp_cli_args({
            "sd_server_port": 8088,
            "model_mode": "diffusion_model",
            "vae_path": "ae.safetensors",
            "llm_path": "qwen3.gguf",
            "diffusion_fa": True,
            "offload_to_cpu": True,
            "lora_dir": "/loras",
        })
        self.assertIn("--diffusion-model", args_dit)
        self.assertIn("--attn-type", args_dit)
        self.assertIn("off,diffusion=flash", args_dit)
        self.assertNotIn("--diffusion-fa", args_dit)
        self.assertIn("--offload-to-cpu", args_dit)
        self.assertIn("--lora-model-dir", args_dit)
        self.assertNotIn("--safety-checker", args_dit)

        engine = StableDiffusionCppEngine()
        req = GenerateRequest(
            prompt="masterpiece, portrait",
            loras=[LoraSpec(name="detail_xl", weight=0.75)],
            width=896,
            height=1152,
            steps=20,
        )
        code = engine.build_generate_code(req, {"sd_server_port": 8088}, "/tmp/out.png")
        self.assertIn("<lora:detail_xl:0.75>", code)
        self.assertIn("http://127.0.0.1:8088/v1/images/generations", code)

    def test_comfy_workflow_validation(self) -> None:
        with self.assertRaises(ValueError):
            validate_comfy_workflow_json({})
        with self.assertRaises(ValueError):
            validate_comfy_workflow_json({"1": {"inputs": {}}})
        valid = validate_comfy_workflow_json({"1": {"class_type": "CheckpointLoaderSimple", "inputs": {}}})
        self.assertIn("1", valid)
        eng = ComfyHeadlessEngine()
        deploy_code = eng.build_deploy_script({"comfy_port": 8188})
        self.assertIn("--listen", deploy_code)
        self.assertIn("127.0.0.1", deploy_code)

    def test_custom_model_source_security(self) -> None:
        self.assertEqual(validate_custom_model_source("unsloth/FLUX.2-klein-4B-GGUF")["kind"], "hf_repo")
        self.assertEqual(validate_custom_model_source("https://civitai.com/api/download/models/12345")["kind"], "url")
        with self.assertRaises(ValueError):
            validate_custom_model_source("/content/drive/../../etc/passwd")
        with self.assertRaises(ValueError):
            validate_custom_model_source("http://insecure.example.com/a.gguf")

    def test_all_four_scenarios_present(self) -> None:
        ids = {s["id"] for s in list_scenarios()}
        self.assertTrue({"z-image-turbo", "flux2-klein-photo", "qwen-image-edit", "illustrious-xl-uncensored"}.issubset(ids))


if __name__ == "__main__":
    unittest.main()
