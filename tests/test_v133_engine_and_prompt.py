"""TDD tests for v1.3.3: Qwen2.1 edit fix, Flow compiler fixes, router/scheduler parity, sd.cpp safe flags, Qwen3.5-9B sidecar."""

from __future__ import annotations

import ast
import io
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from core.engine_base import GenerateRequest, GeneratedImage
from core.engine_comfy_diffusers import _DIFFUSERS_SERVER_SOURCE
from core.engine_sdcpp import StableDiffusionCppEngine, build_sdcpp_cli_args
from core.llm_sidecar_manager import SIDECAR_MODELS, list_sidecar_models
from core.model_catalog import get_scenario
from core.prompt_optimizer import compile_flow_prompt, detect_prompt_intent


def _extract_native_payload(code: str) -> dict:
    m = re.search(r"payload = json\.loads\((.+?)\)\n\s*url =", code, re.DOTALL)
    assert m is not None, "payload literal not found in generated code"
    payload_str = ast.literal_eval(m.group(1))
    return json.loads(payload_str)


class _CaptureRuntimeMgr:
    def __init__(self, scenario_id: str = "illustrious-xl-uncensored") -> None:
        self.scenario_id = scenario_id
        self.last_req: GenerateRequest | None = None
        self.logs: list[str] = []

    def get_public_status(self) -> dict:
        return {"ready": True, "scenario_id": self.scenario_id, "cache_mode": ""}

    def append_log(self, msg: str, level: str = "info") -> None:
        self.logs.append(msg)

    def generate_images(self, req: GenerateRequest) -> list[GeneratedImage]:
        self.last_req = req
        buf = io.BytesIO()
        Image.new("RGB", (64, 64), (10, 20, 30)).save(buf, format="PNG")
        return [GeneratedImage(png_bytes=buf.getvalue(), seed=req.seed, width=64, height=64, elapsed_sec=0.1, metadata={})]


class _DummyGallery:
    def save_image(self, png_bytes: bytes, meta: dict) -> dict:
        return {"id": "img-1", "url": "/outputs/img-1.png"}


class TestV133EngineAndPrompt(unittest.TestCase):
    def test_qwen21_edit_adds_ref_anchor_and_avoids_same_seed_self_reinforce(self) -> None:
        eng = StableDiffusionCppEngine()
        qwen_sc = get_scenario("qwen-image-21-turbo-uncensored")
        plan = {"sd_server_port": 8088, "scenario": qwen_sc, "model_spec": qwen_sc["model_spec"]}

        req = GenerateRequest(
            mode="edit",
            prompt="把背景换成海边日落，保留人物与姿势",
            init_image_b64="data:image/png;base64,aW5pdA==",
            width=768,
            height=1280,
            steps=8,
            cfg_scale=1.0,
            sampler="euler",
            scheduler="simple",
            seed=101,
        )
        code = eng.build_generate_code(req, plan, "/content/out.png")
        ast.parse(code)
        payload = _extract_native_payload(code)
        self.assertEqual(payload["ref_images"], ["aW5pdA=="])
        self.assertNotIn("strength", payload)
        self.assertIn("图1", payload["prompt"])
        # Non-negative explicit seed in Qwen2.1 edit is decorrelated from source txt2img seed
        # to prevent exact-latent contrast amplification / 0% background replacement.
        self.assertNotEqual(payload["seed"], 101)
        self.assertGreaterEqual(payload["seed"], 0)

        # If user already mentions 图1 / image 1, do not double-prefix
        req2 = GenerateRequest(
            mode="edit",
            prompt="把图1的背景换成雪山",
            init_image_b64="aW5pdA==",
            width=768,
            height=1280,
            steps=8,
            cfg_scale=1.0,
            sampler="euler",
            seed=-1,
        )
        p2 = _extract_native_payload(eng.build_generate_code(req2, plan, "/content/out2.png"))
        self.assertEqual(p2["prompt"], "把图1的背景换成雪山")
        self.assertEqual(p2["seed"], -1)

    def test_sdcpp_safe_attn_type_and_taylorseer_probing(self) -> None:
        # Explicit attn_type override is forwarded when supported
        args_sage = build_sdcpp_cli_args({
            "sd_server_port": 8088,
            "model_mode": "diffusion_model",
            "attn_type": "sage",
        })
        self.assertIn("--attn-type", args_sage)
        self.assertEqual(args_sage[args_sage.index("--attn-type") + 1], "sage")

        # taylorseer is emitted for non-distilled long-step models (>=16 steps)
        args_ts = build_sdcpp_cli_args({
            "sd_server_port": 8088,
            "model_mode": "diffusion_model",
            "cache_mode": "taylorseer",
            "default_steps": 24,
        })
        self.assertIn("--cache-mode", args_ts)
        self.assertEqual(args_ts[args_ts.index("--cache-mode") + 1], "taylorseer")

        # taylorseer MUST NOT be emitted on distilled 8-step turbo models
        args_turbo = build_sdcpp_cli_args({
            "sd_server_port": 8088,
            "model_mode": "diffusion_model",
            "cache_mode": "taylorseer",
            "default_steps": 8,
        })
        self.assertNotIn("--cache-mode", args_turbo)

        # Deploy script must probe binary --help before forwarding --attn-type / --cache-mode
        eng = StableDiffusionCppEngine()
        dep = eng.build_deploy_script({
            "deploy_id": "d-133",
            "sd_server_port": 8088,
            "attn_type": "int8",
            "cache_mode": "taylorseer",
            "model_spec": {
                "mode": "diffusion_model",
                "diffusion_repo": "leejet/MOSS-Image-SFT-GGUF",
                "diffusion_file": "MOSS-Image-SFT-Q4_K.gguf",
            },
        })
        ast.parse(dep)
        self.assertIn("supports_attn_type", dep)
        self.assertIn("supports_taylorseer", dep)

    def test_flow_compiler_signboard_not_hijacked_as_poster(self) -> None:
        zimg = get_scenario("z-image-turbo")
        prompt = "雨夜上海外滩，霓虹招牌写着「霓虹咖啡」，写实街拍"
        self.assertNotEqual(detect_prompt_intent(prompt), "poster")
        res = compile_flow_prompt(prompt, scenario=zimg, mode="txt2img")
        self.assertNotEqual(res["intent"], "poster")
        self.assertNotIn("史诗电影主视觉海报", res["prompt"])
        self.assertNotIn("金属烫金书法艺术主标题", res["prompt"])
        self.assertIn("霓虹咖啡", res["prompt"])

        # True movie poster intent still works
        self.assertEqual(detect_prompt_intent("霜华纪元电影海报，金色大字「霜华纪元」"), "poster")
        r_true_poster = compile_flow_prompt("霜华纪元电影海报，金色大字「霜华纪元」", scenario=zimg, mode="txt2img")
        self.assertIn("霜华纪元", r_true_poster["prompt"])
        self.assertIn("海报", r_true_poster["prompt"])

    def test_sdxl_non_human_no_skin_words(self) -> None:
        for sid in ("cyberrealistic-xl-nsfw", "semireal-illustrious-25d"):
            sc = get_scenario(sid)
            for raw in ("赛博朋克黑猫在东京雨夜", "霜华纪元电影海报", "雪山日出风景", "桌面机械键盘微距摄影"):
                res = compile_flow_prompt(raw, scenario=sc, mode="txt2img")
                low = res["prompt"].lower()
                for bad in ("natural skin pores", "85mm f/1.8", "luminous skin"):
                    self.assertNotIn(bad, low, f"{sid} leaked '{bad}' for '{raw}'")

    def test_moss_turbo_prompt_slimmed_under_300_chars(self) -> None:
        moss = get_scenario("moss-image-sft-turbo")
        res = compile_flow_prompt("女奥特曼被怪兽揍到翻白眼", scenario=moss, mode="txt2img")
        self.assertLessEqual(len(res["prompt"]), 300, f"MOSS turbo compiled too long ({len(res['prompt'])} chars): {res['prompt']}")
        # Key semantic anchors remain intact
        for anchor in ("成年女性面容", "物理击打接触", "瞳孔大幅向上翻起", "非人形生物巨兽", "粗犷兽角", "胸部对称自然", "嘴巴明显大张发出痛呼"):
            self.assertIn(anchor, res["prompt"])

    def test_openai_images_router_passes_scheduler_clip_skip_and_preserves_explicit_euler(self) -> None:
        from fastapi import FastAPI
        from routers.openai_images_router import build_openai_images_router

        mgr = _CaptureRuntimeMgr(scenario_id="illustrious-xl-uncensored")
        app = FastAPI()
        app.include_router(build_openai_images_router(runtime_mgr=mgr, gallery=_DummyGallery()))
        client = TestClient(app)

        # Explicit sampler="euler" must NOT be silently overwritten to model default ("euler_a")
        r1 = client.post("/v1/images/generations", json={
            "prompt": "1girl, solo",
            "sampler": "euler",
            "scheduler": "beta",
            "clip_skip": 3,
        })
        self.assertEqual(r1.status_code, 200)
        assert mgr.last_req is not None
        self.assertEqual(mgr.last_req.sampler, "euler")
        self.assertEqual(mgr.last_req.scheduler, "beta")
        self.assertEqual(mgr.last_req.clip_skip, 3)

        # Omitted sampler falls back to model default ("euler_a")
        r2 = client.post("/v1/images/generations", json={"prompt": "1girl, solo"})
        self.assertEqual(r2.status_code, 200)
        self.assertEqual(mgr.last_req.sampler, "euler_a")

        # Edits route passes scheduler and clip_skip through
        mgr.scenario_id = "qwen-image-21-turbo-uncensored"
        buf = io.BytesIO()
        Image.new("RGB", (64, 64), (100, 100, 100)).save(buf, format="PNG")
        r3 = client.post(
            "/v1/images/edits",
            data={"prompt": "换背景", "sampler": "euler", "scheduler": "beta", "clip_skip": "2"},
            files={"image": ("src.png", buf.getvalue(), "image/png")},
        )
        self.assertEqual(r3.status_code, 200)
        self.assertEqual(mgr.last_req.sampler, "euler")
        self.assertEqual(mgr.last_req.scheduler, "beta")
        self.assertEqual(mgr.last_req.clip_skip, 2)

    def test_diffusers_apply_scheduler_supports_beta_with_fallback(self) -> None:
        self.assertIn("use_beta_sigmas", _DIFFUSERS_SERVER_SOURCE)
        self.assertIn('sched == "beta"', _DIFFUSERS_SERVER_SOURCE)

    def test_sidecar_models_includes_verified_qwen35_9b_abliterated(self) -> None:
        self.assertIn("qwen4_unbound", SIDECAR_MODELS)
        self.assertIn("qwen35_9b_abliterated", SIDECAR_MODELS)
        entry = SIDECAR_MODELS["qwen35_9b_abliterated"]
        self.assertEqual(entry["repo"], "mradermacher/Huihui-Qwen3.5-9B-abliterated-GGUF")
        self.assertEqual(entry["free"]["quant"], "Q4_K_M")
        self.assertEqual(entry["free"]["download_patterns"], ["Huihui-Qwen3.5-9B-abliterated.Q4_K_M.gguf"])
        ids = [m["id"] for m in list_sidecar_models()]
        self.assertIn("qwen35_9b_abliterated", ids)
        self.assertEqual(ids[0], "qwen4_unbound")


    def test_sanitize_lora_filename_allows_gguf_and_blocks_traversal(self) -> None:
        from core.engine_base import sanitize_lora_filename

        self.assertEqual(
            sanitize_lora_filename("MOSS-Image-NSFW-Uncensored-LoRA-Alternative-1750-F16.gguf"),
            "MOSS-Image-NSFW-Uncensored-LoRA-Alternative-1750-F16.gguf",
        )
        self.assertEqual(sanitize_lora_filename("detail_xl"), "detail_xl.safetensors")
        self.assertEqual(sanitize_lora_filename("detail_xl.safetensors"), "detail_xl.safetensors")
        self.assertEqual(sanitize_lora_filename("../evil/test.gguf"), "")
        self.assertEqual(sanitize_lora_filename("dir\\test.gguf"), "")


if __name__ == "__main__":
    unittest.main()
