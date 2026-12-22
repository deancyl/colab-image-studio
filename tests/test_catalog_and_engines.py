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
        self.assertIn('"path": "detail_xl.safetensors"', code)
        self.assertIn('"multiplier": 0.75', code)
        self.assertIn("http://127.0.0.1:8088/sdcpp/v1/img_gen", code)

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

    def test_v116_moss_sft_turbo_and_auto_offload_policy(self) -> None:
        from core.model_catalog import get_scenario, resolve_auto_offload

        ids = [s["id"] for s in list_scenarios()]
        self.assertIn("moss-image-sft-turbo", ids)
        self.assertEqual(ids[0], "moss-image-sft-turbo")
        turbo = get_scenario("moss-image-sft-turbo")
        self.assertFalse(turbo.get("requires_civitai_key"))
        self.assertEqual(turbo["default_steps"], 10)
        self.assertEqual(turbo["default_cfg"], 1.0)
        self.assertEqual(turbo["default_sampler"], "euler")
        self.assertEqual(turbo["default_scheduler"], "sgm_uniform")
        self.assertEqual(turbo["default_flow_shift"], 3.5)
        self.assertFalse(turbo["offload_to_cpu"])
        self.assertEqual(turbo["model_spec"]["diffusion_repo"], "molbal/MOSS-Image-GGUF")
        self.assertEqual(turbo["model_spec"]["diffusion_file"], "moss_image_sft_turbo-Q4_K_M.gguf")

        # T4 comfortable scenarios MUST default to GPU-resident (offload_to_cpu=False)
        for sid in ("moss-image-sft-turbo", "pornmaster-moss-turbo-v3", "moss-image-sft", "flux2-klein-photo", "z-image-turbo"):
            sc = get_scenario(sid)
            self.assertFalse(sc["offload_to_cpu"], f"{sid} should default offload_to_cpu=False")
            self.assertFalse(resolve_auto_offload(sc, "T4", "auto"), f"{sid} should stay GPU-resident on T4")

        # Tight edit scenarios offload on T4, auto-upgrade to GPU-resident on L4
        for sid in ("moss-image-edit", "qwen-image-edit"):
            sc = get_scenario(sid)
            self.assertTrue(sc["offload_to_cpu"], f"{sid} should keep offload_to_cpu=True fallback")
            self.assertTrue(resolve_auto_offload(sc, "T4", "auto"), f"{sid} should offload on T4")
            self.assertFalse(resolve_auto_offload(sc, "L4", "auto"), f"{sid} should stay GPU-resident on L4")

        # Explicit overrides win
        self.assertTrue(resolve_auto_offload(turbo, "L4", "cpu_offload"))
        self.assertFalse(resolve_auto_offload(get_scenario("qwen-image-edit"), "T4", "gpu"))

    def test_v116_sdcpp_extra_args_uses_sample_steps_and_tempdir_cleanup_safe(self) -> None:
        import json
        import re
        from pathlib import Path

        eng = StableDiffusionCppEngine()
        req = GenerateRequest(prompt="test turbo", width=768, height=1024, steps=8, cfg_scale=1.0, sampler="euler")
        code = eng.build_generate_code(req, {"sd_server_port": 8088, "model_spec": {}}, "/tmp/out.png")
        m = re.search(r"payload = json\.loads\((.*?)\)\n", code)
        self.assertIsNotNone(m)
        import ast
        payload = json.loads(ast.literal_eval(m.group(1)))
        pm = re.search(r"<sd_cpp_extra_args>(.*?)</sd_cpp_extra_args>", payload["prompt"])
        self.assertIsNotNone(pm)
        extra = json.loads(pm.group(1))
        self.assertEqual(extra["sample_params"]["sample_steps"], 8)
        self.assertEqual(extra["sample_params"]["guidance"]["txt_cfg"], 1.0)

        rm_src = (Path(__file__).resolve().parent.parent / "src" / "core" / "runtime_manager.py").read_text(encoding="utf-8")
        self.assertIn("tempfile.TemporaryDirectory(ignore_cleanup_errors=True)", rm_src)


if __name__ == "__main__":
    unittest.main()
