"""Unit tests for v1.3.1 Flow auto-enhance runtime integration, catalog calibration, and dual-track persistence."""

from __future__ import annotations

import ast
import base64
import io
import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from typing import Any, Dict, List

from fastapi.testclient import TestClient
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from core.engine_base import GenerateRequest
from core.engine_comfy_diffusers import DiffusersZeroBuildEngine, _DIFFUSERS_SERVER_SOURCE
from core.gallery_store import GalleryStore
from core.model_catalog import SCENARIO_PRESETS, get_scenario, list_scenarios
from core.runtime_manager import RuntimeManager
from main import create_app


def _tiny_png_bytes(color=(80, 100, 120), size=(64, 64)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format="PNG")
    return buf.getvalue()


def _tiny_png_b64(color=(80, 100, 120), size=(64, 64)) -> str:
    return base64.b64encode(_tiny_png_bytes(color, size)).decode("ascii")


def _extract_sdcpp_payload(code: str) -> Dict[str, Any]:
    marker = "payload = json.loads("
    idx = code.index(marker) + len(marker)
    raw_lit = code[idx:].split(")\n", 1)[0]
    return json.loads(ast.literal_eval(raw_lit))


class _FakeColabAdapter:
    def __init__(self, actual_steps: int = 10) -> None:
        self.actual_steps = actual_steps
        self.last_code = ""
        self.png = _tiny_png_bytes()

    def exec_code(self, code: str, account: str = "", session_name: str = "", **_: Any) -> Dict[str, Any]:
        self.last_code = code
        return {
            "stdout": (
                f'IMAGE_GEN_RESULT:{{"ok":true,"seed":42,"elapsed_sec":1.23,"actual_steps":{self.actual_steps},"easycache_skipped":0}}'
            )
        }

    def download_file(self, remote_path: str, local_path: str, **_: Any) -> None:
        Path(local_path).write_bytes(self.png)

    def close(self) -> None:
        pass


class TestCatalogCalibrationAndDiffusers(unittest.TestCase):
    def test_catalog_invariants_and_calibrations(self) -> None:
        self.assertEqual(SCENARIO_PRESETS[0]["id"], "moss-image-sft-turbo")
        self.assertEqual(len(SCENARIO_PRESETS), 13)
        self.assertEqual(len(list_scenarios(include_retired=False)), 11)
        self.assertEqual(get_scenario("moss-image-edit")["tier"], "retired")
        self.assertEqual(get_scenario("qwen-image-edit")["tier"], "retired")

        moss = get_scenario("moss-image-sft-turbo")
        self.assertIn("68s", moss["t4_eta_text"])
        self.assertIn("40s", moss["t4_eta_text"])
        self.assertNotIn("27–40s", moss["t4_eta_text"])
        self.assertEqual(moss["default_flow_shift"], 3.5)

        q21 = get_scenario("qwen-image-21-turbo-uncensored")
        self.assertEqual(q21["recommended_min_steps"], 8)
        self.assertEqual(q21["recommended_max_steps"], 8)
        self.assertIn("69–73s", q21["t4_eta_text"])
        self.assertIn("30–31s", q21["t4_eta_text"])

        zimg = get_scenario("z-image-turbo")
        self.assertEqual(zimg["default_scheduler"], "simple")
        self.assertEqual(zimg["default_flow_shift"], 3.0)

        f2 = get_scenario("flux2-klein-photo")
        self.assertEqual(f2["default_scheduler"], "simple")
        self.assertEqual(f2["default_flow_shift"], 3.0)
        self.assertEqual(f2["default_steps"], 8)
        self.assertEqual(f2["recommended_min_steps"], 4)

        cyber = get_scenario("cyberrealistic-xl-nsfw")
        self.assertEqual(cyber["default_sampler"], "dpm++2m")
        self.assertEqual(cyber["default_scheduler"], "karras")
        self.assertEqual(cyber["clip_skip"], 2)
        self.assertAlmostEqual(cyber["default_cfg"], 5.0)

        rw = get_scenario("rouwei-08-epsilon")
        self.assertAlmostEqual(rw["default_cfg"], 4.5)
        self.assertNotIn("dpmpp2m", rw["t4_eta_text"])

        for sc in SCENARIO_PRESETS:
            self.assertLessEqual(int(sc["recommended_min_steps"]), int(sc["default_steps"]))
            self.assertLessEqual(int(sc["default_steps"]), int(sc["recommended_max_steps"]))

    def test_diffusers_scheduler_and_clip_skip_precedence(self) -> None:
        ast.parse(_DIFFUSERS_SERVER_SOURCE)
        self.assertIn('scheduler: str = ""', _DIFFUSERS_SERVER_SOURCE)
        self.assertIn("_apply_scheduler(p, req.sampler, req.scheduler)", _DIFFUSERS_SERVER_SOURCE)
        self.assertIn("use_karras_sigmas=True", _DIFFUSERS_SERVER_SOURCE)
        self.assertIn("use_karras_sigmas=False", _DIFFUSERS_SERVER_SOURCE)

        eng = DiffusersZeroBuildEngine()
        # Explicit req.clip_skip overrides plan["clip_skip"]
        code1 = eng.build_generate_code(
            GenerateRequest(prompt="1girl", sampler="dpm++2m", scheduler="normal", clip_skip=2),
            {"diffusers_port": 8090, "clip_skip": 1, "scheduler": "karras"},
            "/tmp/out.png",
        )
        ast.parse(code1)
        self.assertIn('"scheduler": "normal"', code1)
        self.assertIn('"clip_skip": 2', code1)

        # Fallback to plan["clip_skip"] and scenario["clip_skip"]
        code2 = eng.build_generate_code(
            GenerateRequest(prompt="1girl", sampler="dpm++2m"),
            {"diffusers_port": 8090, "scenario": {"clip_skip": 2}, "scheduler": "karras"},
            "/tmp/out.png",
        )
        ast.parse(code2)
        self.assertIn('"scheduler": "karras"', code2)
        self.assertIn('"clip_skip": 2', code2)


class TestFlowRuntimeAndGalleryPersistence(unittest.TestCase):
    def test_runtime_flow_enhance_on_off_and_passthrough(self) -> None:
        raw_short = "女奥特曼被怪兽揍到翻白眼"
        moss_sc = get_scenario("moss-image-sft-turbo")
        with tempfile.TemporaryDirectory() as tmpd:
            # 1) Default enabled: short bare prompt expanded + dual-track metadata + log
            stub = _FakeColabAdapter(actual_steps=10)
            rm = RuntimeManager(adapter=stub, data_dir=Path(tmpd), cfg={})
            rm._active_plan = {"scenario": moss_sc, "sigmas": "", "sd_server_port": 8088}
            rm._state.update({"ready": True, "stage": "ready", "account": "acc", "session_name": "s", "engine": "sd-cpp", "scenario_id": "moss-image-sft-turbo"})
            imgs = rm.generate_images(GenerateRequest(prompt=raw_short, width=768, height=1280, steps=10, cfg_scale=1.0))
            payload = _extract_sdcpp_payload(stub.last_code)
            self.assertNotEqual(payload["prompt"], raw_short)
            self.assertGreater(len(payload["prompt"]), len(raw_short))
            meta = imgs[0].metadata
            self.assertEqual(meta["raw_prompt"], raw_short)
            self.assertEqual(meta["prompt"], payload["prompt"])
            self.assertTrue(meta["flow_enhanced"])
            self.assertTrue(meta["flow_notes"])
            self.assertTrue(all(len(n) > 1 for n in meta["flow_notes"]), f"flow_notes split into chars: {meta['flow_notes']}")
            self.assertEqual(meta["scheduler"], "sgm_uniform")
            self.assertTrue(any("Flow 智能扩写" in x["plain"] for x in rm.get_logs(0)["items"]))
            self.assertFalse(any("（" in x["plain"] and "；" in x["plain"] and len(x["plain"].split("（", 1)[1].split("；", 1)[0]) == 1 for x in rm.get_logs(0)["items"] if "Flow 智能扩写" in x["plain"]))

            # 2) Explicit off: verbatim passthrough
            imgs_off = rm.generate_images(
                GenerateRequest(prompt=raw_short, width=768, height=1280, steps=10, cfg_scale=1.0),
                flow_auto_enhance=False,
            )
            payload_off = _extract_sdcpp_payload(stub.last_code)
            self.assertEqual(payload_off["prompt"], raw_short)
            self.assertFalse(imgs_off[0].metadata["flow_enhanced"])
            self.assertEqual(imgs_off[0].metadata["raw_prompt"], raw_short)

            # 3) Already detailed long prompt: passthrough untouched even when enabled
            long_prompt = (
                "电影级2.5D剧场版CG插画，单幅完整构图，无文字无水印无放射线。"
                "成年东方女性战士冷白肌肤、银白长发、未戴头盔、五官清晰精致，身着破损银红紧身战衣，"
                "在夜晚城市废墟中被巨大深色鳞片怪兽利爪击中腹部，身体后仰失衡，火花四溅，瞳孔大幅上翻露出眼白，"
                "张嘴痛呼，冷暖撞色电影光影，浅景深，高细节。"
            )
            imgs_long = rm.generate_images(GenerateRequest(prompt=long_prompt, width=768, height=1280, steps=10, cfg_scale=1.0))
            payload_long = _extract_sdcpp_payload(stub.last_code)
            self.assertEqual(payload_long["prompt"], long_prompt)
            self.assertFalse(imgs_long[0].metadata["flow_enhanced"])

    def test_runtime_qwen21_fixed_sigmas_step_check(self) -> None:
        q_sc = get_scenario("qwen-image-21-turbo-uncensored")
        with tempfile.TemporaryDirectory() as tmpd:
            # txt2img requesting 10 steps on fixed 8-step sigmas -> actual_steps=8 must NOT warn
            stub = _FakeColabAdapter(actual_steps=8)
            rm = RuntimeManager(adapter=stub, data_dir=Path(tmpd), cfg={})
            rm._active_plan = {"scenario": q_sc, "sigmas": "qwen-image-2.1-turbo", "sd_server_port": 8088}
            rm._state.update({"ready": True, "stage": "ready", "account": "acc", "session_name": "s", "engine": "sd-cpp", "scenario_id": q_sc["id"]})
            rm.generate_images(
                GenerateRequest(prompt="test detailed scene description for check", steps=10, width=768, height=1280, cfg_scale=1.0),
                flow_auto_enhance=False,
            )
            self.assertFalse((rm._state.get("telemetry") or {}).get("last_warning"))

            # img2img requesting 10 steps, strength=1.0 -> actual_steps=8 must NOT warn
            rm.generate_images(
                GenerateRequest(
                    mode="img2img", prompt="keep pose", init_image_b64=_tiny_png_b64(),
                    steps=10, strength=1.0, width=768, height=1280, cfg_scale=1.0,
                ),
                flow_auto_enhance=False,
            )
            self.assertFalse((rm._state.get("telemetry") or {}).get("last_warning"))

            # txt2img actual_steps=4 MUST warn
            stub.actual_steps = 4
            rm.generate_images(
                GenerateRequest(prompt="test", steps=8, width=768, height=1280, cfg_scale=1.0),
                flow_auto_enhance=False,
            )
            self.assertTrue((rm._state.get("telemetry") or {}).get("last_warning"))

    def test_gallery_dual_track_png_json_search_and_zip(self) -> None:
        with tempfile.TemporaryDirectory() as tmpd:
            gs = GalleryStore(Path(tmpd))
            rec = gs.save_image(
                _tiny_png_bytes(),
                {
                    "prompt": "expanded detailed prompt text",
                    "raw_prompt": "短句原意测试",
                    "flow_enhanced": True,
                    "flow_notes": ["补全光影", "防放射线"],
                    "scheduler": "sgm_uniform",
                    "clip_skip": 2,
                    "steps": 10,
                    "cfg_scale": 1.0,
                    "sampler": "euler",
                    "scenario_id": "moss-image-sft-turbo",
                    "mode": "txt2img",
                },
            )
            self.assertEqual(rec["raw_prompt"], "短句原意测试")
            self.assertEqual(rec["prompt"], "expanded detailed prompt text")
            self.assertTrue(rec["flow_enhanced"])
            self.assertEqual(rec["flow_notes"], ["补全光影", "防放射线"])
            self.assertEqual(rec["scheduler"], "sgm_uniform")
            self.assertEqual(rec["clip_skip"], 2)

            # Verify PNG tEXt metadata & handle closure on Windows
            png_path = Path(rec["abs_path"])
            with Image.open(png_path) as im:
                info = dict(im.info)
            self.assertEqual(info.get("prompt"), "expanded detailed prompt text")
            self.assertEqual(info.get("raw_prompt"), "短句原意测试")
            self.assertEqual(info.get("flow_enhanced"), "true")
            embedded = json.loads(info["colab_image_studio"])
            self.assertEqual(embedded["raw_prompt"], "短句原意测试")
            self.assertTrue(embedded["flow_enhanced"])

            # Search finds by raw_prompt
            hits = gs.query_items(q="短句原意")
            self.assertEqual(len(hits), 1)
            self.assertEqual(hits[0]["id"], rec["id"])

            # Zip metadata export carries dual-track fields
            zbytes = gs.build_zip_bytes([rec["id"]])
            with zipfile.ZipFile(io.BytesIO(zbytes), "r") as zf:
                zmeta = json.loads(zf.read("metadata.json").decode("utf-8"))
            self.assertEqual(zmeta[0]["raw_prompt"], "短句原意测试")
            self.assertTrue(zmeta[0]["flow_enhanced"])
            self.assertEqual(zmeta[0]["clip_skip"], 2)

            # Immediately reopen/unlink without WinError 32
            self.assertTrue(gs.delete_item(rec["id"]))
            self.assertFalse(png_path.exists())

    def test_studio_router_flow_preview_config_steps_and_generate(self) -> None:
        adapter = _FakeColabAdapter(actual_steps=10)
        with tempfile.TemporaryDirectory() as tmpd:
            app, rm, _cfg = create_app(app_root=Path(tmpd), adapter_override=adapter)
            client = TestClient(app)

            # Default config exposes flow_auto_enhance=True
            boot = client.get("/api/bootstrap").json()
            self.assertTrue(boot["config"]["flow_auto_enhance"])

            # Preview endpoint works for short prompt, empty prompt, and disabled
            r_prev = client.post("/api/prompt/flow-preview", json={
                "prompt": "女奥特曼被怪兽揍到翻白眼",
                "scenario_id": "moss-image-sft-turbo",
                "mode": "txt2img",
            })
            self.assertEqual(r_prev.status_code, 200)
            dp = r_prev.json()
            self.assertTrue(dp["ok"])
            self.assertTrue(dp["applied"])
            self.assertEqual(dp["raw_prompt"], "女奥特曼被怪兽揍到翻白眼")
            self.assertNotEqual(dp["prompt"], dp["raw_prompt"])
            self.assertTrue(dp["flow_auto_enhance_default"])

            r_empty = client.post("/api/prompt/flow-preview", json={"prompt": "   ", "scenario_id": "moss-image-sft-turbo"})
            self.assertEqual(r_empty.status_code, 200)
            self.assertFalse(r_empty.json()["applied"])
            self.assertEqual(r_empty.json()["reason"], "empty_prompt")

            r_dis = client.post("/api/prompt/flow-preview", json={"prompt": "女奥特曼被怪兽揍到翻白眼", "enabled": False})
            self.assertEqual(r_dis.status_code, 200)
            self.assertFalse(r_dis.json()["applied"])

            # /api/prompt/inspect now forwards steps= (turbo_steps_out_of_range live!)
            r_insp = client.post("/api/prompt/inspect", json={
                "prompt": "poster",
                "scenario_id": "z-image-turbo",
                "steps": 20,
                "cfg_scale": 1.0,
            })
            self.assertEqual(r_insp.status_code, 200)
            self.assertIn("turbo_steps_out_of_range", [i["code"] for i in r_insp.json()["issues"]])

            # Save config persists flow_auto_enhance=False atomically
            r_cfg = client.post("/api/config", json={"flow_auto_enhance": False})
            self.assertEqual(r_cfg.status_code, 200)
            self.assertFalse(r_cfg.json()["config"]["flow_auto_enhance"])
            disk_cfg = json.loads((Path(tmpd) / "config" / "config.json").read_text(encoding="utf-8-sig"))
            self.assertFalse(disk_cfg["flow_auto_enhance"])

            # /api/generate respects explicit override True even when config is False
            rm._update_state(ready=True, account="free_a", session_name="s", scenario_id="moss-image-sft-turbo", engine="sd-cpp")
            rm._active_plan = {"scenario": get_scenario("moss-image-sft-turbo"), "sigmas": "", "sd_server_port": 8088}
            r_gen = client.post("/api/generate", json={
                "prompt": "女奥特曼被怪兽揍到翻白眼",
                "width": 768,
                "height": 1280,
                "steps": 10,
                "cfg_scale": 1.0,
                "flow_auto_enhance": True,
            })
            self.assertEqual(r_gen.status_code, 200)
            dg = r_gen.json()
            self.assertTrue(dg["flow_auto_enhance"])
            item = dg["items"][0]
            self.assertTrue(item["flow_enhanced"])
            self.assertEqual(item["raw_prompt"], "女奥特曼被怪兽揍到翻白眼")
            self.assertNotEqual(item["prompt"], item["raw_prompt"])

            # /api/generate omits override -> follows saved config=False
            r_gen2 = client.post("/api/generate", json={
                "prompt": "女奥特曼被怪兽揍到翻白眼",
                "width": 768,
                "height": 1280,
                "steps": 10,
                "cfg_scale": 1.0,
            })
            self.assertEqual(r_gen2.status_code, 200)
            dg2 = r_gen2.json()
            self.assertFalse(dg2["flow_auto_enhance"])
            self.assertFalse(dg2["items"][0]["flow_enhanced"])
            self.assertEqual(dg2["items"][0]["prompt"], "女奥特曼被怪兽揍到翻白眼")


if __name__ == "__main__":
    unittest.main()
