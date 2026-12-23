"""TDD tests for v1.3.0 P0 closure: unified img_gen, VAE fixes, dual-tier inpaint, steps guard, mask eval, LoRA UI."""

from __future__ import annotations

import ast
import base64
import io
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any, Dict

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
SCRIPTS = ROOT / "scripts"
for p in (SRC, SCRIPTS):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from core.engine_base import GenerateRequest, LoraSpec
from core.engine_sdcpp import StableDiffusionCppEngine
from core.image_edit_utils import recommend_edit_settings
from core.model_catalog import CURATED_LORAS, SCENARIO_PRESETS, get_scenario
from core.prompt_guard import apply_safe_ahegao_expansion
from core.prompt_optimizer import optimize_offline
from core.runtime_manager import RuntimeManager, build_lora_ensure_script
from eval_bench import evaluate_images


def _png_b64(color=(100, 120, 140), size=(64, 64)) -> str:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


def _extract_native_payload(code: str) -> Dict[str, Any]:
    m = re.search(r"payload = json\.loads\((['\"])(.*?)\1\)", code, re.S)
    assert m is not None, "payload JSON not found in generated code"
    raw = ast.literal_eval(m.group(1) + m.group(2) + m.group(1))
    return json.loads(raw)


class _StubColabAdapter:
    def __init__(self, actual_steps: int) -> None:
        self.actual_steps = actual_steps
        self.last_code = ""
        self.png_bytes = base64.b64decode(_png_b64((200, 100, 100), (64, 64)))

    def exec_code(self, code: str, account: str, session_name: str, timeout_sec: float = 60.0, auto_create: bool = False):
        self.last_code = code
        return {
            "stdout": f'IMAGE_GEN_RESULT:{{"ok":true,"seed":7,"elapsed_sec":1.0,"actual_steps":{self.actual_steps}}}'
        }

    def download_file(self, remote_path: str, local_path: str, account: str, session_name: str) -> None:
        Path(local_path).write_bytes(self.png_bytes)


class TestV130P0Closure(unittest.TestCase):
    def test_unified_img_gen_payloads_dual_ref_and_edit_lora(self) -> None:
        eng = StableDiffusionCppEngine()
        plan = {
            "sd_server_port": 8088,
            "scenario": {"family": "moss"},  # no top-level family key!
            "model_spec": {"edit_lora_name": "armV5-moss-edit-lora"},
        }
        # Edit mode: structured edit_lora + dual ref_images + data URI prefix stripped
        req_edit = GenerateRequest(
            mode="edit",
            prompt="change pose",
            init_image_b64="data:image/png;base64,aW5pdA==",
            pose_ref_image_b64="data:image/png;base64,cG9zZQ==",
            width=768,
            height=1024,
            steps=20,
            cfg_scale=3.0,
            sampler="euler",
        )
        code_edit = eng.build_generate_code(req_edit, plan, "/tmp/e.png")
        ast.parse(code_edit)
        p_edit = _extract_native_payload(code_edit)
        self.assertEqual(p_edit["ref_images"], ["aW5pdA==", "cG9zZQ=="])
        self.assertNotIn("init_image", p_edit)
        self.assertEqual(p_edit["lora"], [{"path": "armV5-moss-edit-lora.safetensors", "multiplier": 1.0}])
        self.assertNotIn("<lora:", p_edit["prompt"])
        self.assertNotIn("img_cfg", p_edit["sample_params"]["guidance"])

        # Inpaint mode: ref_images=[] and structured lora works!
        req_inp = GenerateRequest(
            mode="inpaint",
            prompt="fix face",
            init_image_b64="aW5pdA==",
            mask_image_b64="bWFzaw==",
            strength=0.85,
            width=512,
            height=512,
            steps=10,
            cfg_scale=1.0,
            sampler="euler",
            loras=[LoraSpec(name="face_detail", weight=0.6)],
        )
        code_inp = eng.build_generate_code(req_inp, plan, "/tmp/i.png")
        ast.parse(code_inp)
        p_inp = _extract_native_payload(code_inp)
        self.assertEqual(p_inp["ref_images"], [])
        self.assertEqual(p_inp["init_image"], "aW5pdA==")
        self.assertEqual(p_inp["mask_image"], "bWFzaw==")
        self.assertAlmostEqual(p_inp["strength"], 0.85)
        self.assertEqual(p_inp["lora"], [{"path": "face_detail.safetensors", "multiplier": 0.6}])

        # img2img for qwen-image-2.1 (family nested under scenario) uses native init_image + ref_images=[]
        plan_q = {"sd_server_port": 8088, "scenario": {"family": "qwen-image-2.1"}, "model_spec": {}}
        req_q = GenerateRequest(
            mode="img2img",
            prompt="rewrite pose",
            init_image_b64="aW5pdA==",
            strength=0.82,
            width=768,
            height=1280,
            steps=8,
            cfg_scale=1.0,
            sampler="euler",
        )
        p_q = _extract_native_payload(eng.build_generate_code(req_q, plan_q, "/tmp/q.png"))
        self.assertEqual(p_q["init_image"], "aW5pdA==")
        self.assertEqual(p_q["ref_images"], [])
        self.assertAlmostEqual(p_q["strength"], 0.82)

        # Deploy script must sanitize non-ASCII/space HF filenames and import hashlib
        dep = eng.build_deploy_script({
            "deploy_id": "d-130",
            "sd_server_port": 8088,
            "model_spec": {
                "mode": "checkpoint",
                "checkpoint_repo": "RunningHubAI/rh-illustrious-2.5d-v1-checkpoint",
                "checkpoint_file": "Illustrious 2.5D半逼真动画风格_V1.safetensors",
            },
        })
        ast.parse(dep)
        self.assertIn("hashlib", dep)
        self.assertIn("re.fullmatch(r\"[A-Za-z0-9._-]+\"", dep)

    def test_vae_fixes_legacy_retention_and_curated_lora_families(self) -> None:
        self.assertEqual(SCENARIO_PRESETS[0]["id"], "moss-image-sft-turbo")
        by_id = {s["id"]: s for s in SCENARIO_PRESETS}
        # No legacy model physically deleted
        for lid in ("moss-image-sft", "moss-image-edit", "qwen-image-edit", "cyberrealistic-xl-nsfw", "z-image-turbo", "flux2-klein-photo"):
            self.assertIn(lid, by_id)
        z = by_id["z-image-turbo"]["model_spec"]
        self.assertEqual(z["diffusion_file"], "z_image_turbo-Q4_K.gguf")
        self.assertEqual(z["vae_repo"], "Comfy-Org/z_image_turbo")
        self.assertEqual(z["vae_file"], "split_files/vae/ae.safetensors")
        f2 = by_id["flux2-klein-photo"]
        self.assertEqual(f2["model_spec"]["vae_repo"], "Comfy-Org/MOSS-Image")
        self.assertEqual(f2["model_spec"]["vae_file"], "vae/flux2-vae.safetensors")
        self.assertTrue(f2["capabilities"]["edit"])
        for lr in CURATED_LORAS:
            self.assertTrue(isinstance(lr.get("families"), list) and len(lr["families"]) > 0)

    def test_dual_tier_inpaint_recommendations(self) -> None:
        q = recommend_edit_settings("qwen-image-21-turbo-uncensored")
        self.assertAlmostEqual(q["recommended_inpaint_strength_color"], 0.52)
        self.assertAlmostEqual(q["recommended_inpaint_strength_structure"], 0.85)
        m = recommend_edit_settings("moss-image-sft-turbo")
        self.assertAlmostEqual(m["recommended_inpaint_strength"], 0.50)
        self.assertAlmostEqual(m["recommended_inpaint_strength_structure"], 0.55)
        il = recommend_edit_settings("illustrious-xl-uncensored")
        self.assertAlmostEqual(il["recommended_inpaint_strength_structure"], 0.62)

    def test_lora_ensure_tries_hot_refresh_first(self) -> None:
        script = build_lora_ensure_script([
            LoraSpec(
                name="tentacle_pit_restrained_v2_Illustrious",
                weight=0.68,
                url="https://huggingface.co/nashikone/iroiroLoRA/resolve/main/Illustrious-XL-v0.1/T/tentacle_pit_restrained_v2_Illustrious.safetensors",
            )
        ], port=8099)
        ast.parse(script)
        self.assertIn("/sdcpp/v1/models/refresh", script)
        self.assertIn('"refreshed"', script)
        self.assertIn("NEEDS_RESTART", script)

    def test_runtime_steps_guard_and_fixed_sigma_skip_and_ahegao_expand(self) -> None:
        init_b64 = _png_b64((50, 50, 50), (64, 64))
        mask_b64 = _png_b64((255, 255, 255), (64, 64))
        # 1) MOSS Turbo (no fixed sigmas): inpaint 10 steps * 0.55 (=5.5 -> 6 < 7) bumps steps to 12,
        #    and actual_steps=7 should NOT raise last_warning.
        with tempfile.TemporaryDirectory() as tmpd:
            stub = _StubColabAdapter(actual_steps=7)
            rm = RuntimeManager(adapter=stub, data_dir=Path(tmpd), cfg={"auto_expand_ahegao": True})
            moss_sc = get_scenario("moss-image-sft-turbo")
            rm._active_plan = {"scenario": moss_sc, "sigmas": "", "sd_server_port": 8088}
            rm._state.update({"ready": True, "stage": "ready", "account": "acc", "session_name": "s", "engine": "sd-cpp", "scenario_id": "moss-image-sft-turbo"})
            rm.generate_images(GenerateRequest(
                mode="inpaint", prompt="阿黑颜", init_image_b64=init_b64, mask_image_b64=mask_b64,
                strength=0.55, steps=10, width=64, height=64, cfg_scale=1.0,
            ))
            p = _extract_native_payload(stub.last_code)
            self.assertEqual(p["sample_params"]["sample_steps"], 12)
            self.assertNotIn("阿黑颜", p["prompt"])
            self.assertIn("翻白眼", p["prompt"])
            self.assertFalse((rm._state.get("telemetry") or {}).get("last_warning"))
        # 2) Qwen 2.1 Turbo (fixed sigmas="qwen-image-2.1-turbo"): MUST NOT bump steps!
        with tempfile.TemporaryDirectory() as tmpd:
            stub = _StubColabAdapter(actual_steps=4)
            rm = RuntimeManager(adapter=stub, data_dir=Path(tmpd), cfg={})
            q_sc = get_scenario("qwen-image-21-turbo-uncensored")
            rm._active_plan = {"scenario": q_sc, "sigmas": "qwen-image-2.1-turbo", "sd_server_port": 8088}
            rm._state.update({"ready": True, "stage": "ready", "account": "acc", "session_name": "s", "engine": "sd-cpp", "scenario_id": "qwen-image-21-turbo-uncensored"})
            rm.generate_images(GenerateRequest(
                mode="inpaint", prompt="表情", init_image_b64=init_b64, mask_image_b64=mask_b64,
                strength=0.55, steps=8, width=64, height=64, cfg_scale=1.0,
            ))
            p_q = _extract_native_payload(stub.last_code)
            self.assertEqual(p_q["sample_params"]["sample_steps"], 8)
            self.assertFalse((rm._state.get("telemetry") or {}).get("last_warning"))
        # 3) apply_safe_ahegao_expansion skips English CLIP SDXL and respects enabled=False
        txt_sdxl, did_sdxl = apply_safe_ahegao_expansion("阿黑颜", {"family": "sdxl", "prompt_lang": "english_clip"})
        self.assertFalse(did_sdxl)
        self.assertEqual(txt_sdxl, "阿黑颜")
        txt_off, did_off = apply_safe_ahegao_expansion("阿黑颜", {"family": "moss", "prompt_lang": "bilingual_llm"}, enabled=False)
        self.assertFalse(did_off)
        self.assertEqual(txt_off, "阿黑颜")

        # 4) Offline edit optimizer major rewrite includes anti-original-pose anchor
        opt = optimize_offline("把她改成阿黑颜高潮被触手束缚姿势", scenario=get_scenario("qwen-image-21-turbo-uncensored"), mode="edit")
        self.assertIn("彻底放弃原图站立与叉腰姿势", opt["prompt"])

    def test_eval_bench_mask_gates(self) -> None:
        with tempfile.TemporaryDirectory() as tmpd:
            td = Path(tmpd)
            src = td / "src.png"
            mask = td / "mask.png"
            unchanged = td / "unchanged.png"
            edited = td / "edited.png"
            Image.new("RGB", (64, 64), (100, 100, 100)).save(src)
            m = Image.new("L", (64, 64), 0)
            ImageDraw.Draw(m).rectangle([16, 16, 47, 47], fill=255)
            m.save(mask)
            Image.new("RGB", (64, 64), (100, 100, 100)).save(unchanged)
            e = Image.new("RGB", (64, 64), (100, 100, 100))
            ImageDraw.Draw(e).rectangle([16, 16, 47, 47], fill=(220, 120, 120))
            e.save(edited)

            rep = evaluate_images([unchanged, edited], source_path=src, mask_path=mask)
            by_name = {it["name"]: it for it in rep["items"]}
            self.assertIn("no_effective_edit", by_name["unchanged.png"]["hard_fails"])
            self.assertEqual(by_name["unchanged.png"]["inside_mask_mad"], 0.0)
            self.assertNotIn("no_effective_edit", by_name["edited.png"]["hard_fails"])
            self.assertGreater(by_name["edited.png"]["inside_mask_mad"], 40.0)
            self.assertEqual(by_name["edited.png"]["outside_mask_mad"], 0.0)

    def test_btn_add_curated_lora_injects_triggers_and_dedups_via_node(self) -> None:
        node_exe = shutil.which("node")
        if not node_exe:
            self.skipTest("node not installed")
        app_js = (ROOT / "src" / "static" / "app.js").read_text(encoding="utf-8-sig")
        m = re.search(r'if \(\$\("btnAddCuratedLora"\)\) \{.*?\n    \}', app_js, re.S)
        self.assertIsNotNone(m, "btnAddCuratedLora handler not found")
        snippet = m.group(0)
        harness = f"""
const els = {{
  curatedLoraSelect: {{ value: "0" }},
  promptInput: {{ value: "1girl, silver hair, uncensored" }},
  negPromptInput: {{ value: "blurry, Hair Ornament" }},
  btnAddCuratedLora: {{}},
}};
const $ = (id) => els[id] || null;
const rows = [];
const state = {{
  curatedLoras: [{{
    name: "tentacle_pit_v2",
    title: "Test LoRA",
    weight: 0.68,
    url: "https://huggingface.co/x/y.safetensors",
    trigger_tags: "uncensored, tentacles, bondage",
    recommended_negative: "hair ornament, mosaic censoring, blurry",
  }}],
}};
const addLoraRow = (n, w, u) => rows.push({{ n, w, u }});
const toast = () => {{}};
{snippet}
els.btnAddCuratedLora.onclick();
console.log(JSON.stringify({{ rows, pos: els.promptInput.value, neg: els.negPromptInput.value }}));
"""
        proc = subprocess.run([node_exe, "-e", harness], capture_output=True, text=True, check=True)
        out = json.loads(proc.stdout.strip())
        self.assertEqual(len(out["rows"]), 1)
        self.assertEqual(out["pos"], "1girl, silver hair, uncensored, tentacles, bondage")
        self.assertEqual(out["neg"], "blurry, Hair Ornament, mosaic censoring")


if __name__ == "__main__":
    unittest.main()
