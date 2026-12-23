"""Behavioral regression tests for P0/P1/P2 guards (capability gates, split build IDs, XSS, edit optimizer, runtime state machine)."""

from __future__ import annotations

import base64
import io
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

_APP_ROOT = Path(__file__).resolve().parent.parent
_SRC_DIR = _APP_ROOT / "src"
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from core.desktop_shell import compute_split_build_ids
from core.engine_base import GenerateRequest
from core.engine_sdcpp import StableDiffusionCppEngine
from core.model_catalog import get_default_scenario_id, get_scenario, list_scenarios
from core.prompt_optimizer import optimize_prompt
from core.runtime_manager import RuntimeManager, is_already_exists_error
from main import create_app


def _tiny_png_bytes() -> bytes:
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (64, 64), (120, 140, 180)).save(buf, format="PNG")
    return buf.getvalue()


class _FakeAdapter:
    def __init__(self) -> None:
        self.created = 0
        self.exec_calls = 0
        self.stopped: list[tuple[str, str]] = []
        self.adopt_side_effects: dict[str, object] = {}
        self.create_side_effects: dict[str, object] = {}
        self.exec_side_effect: object = None
        self.poll_side_effect: object = None
        self._png = _tiny_png_bytes()

    def list_accounts(self):
        return {"accounts": [{"name": "free_a", "tier": "free"}, {"name": "free_b", "tier": "free"}]}

    def adopt_runtime(self, *, account: str, session_name: str, gpu: str):
        fx = self.adopt_side_effects.get(account)
        if isinstance(fx, Exception):
            raise fx
        if isinstance(fx, dict):
            return fx
        return {"adopted": False}

    def create_runtime(self, *, account: str, session_name: str, gpu: str, high_mem: bool = False, assign_retries: int = 1):
        self.created += 1
        fx = self.create_side_effects.get(account)
        if isinstance(fx, Exception):
            raise fx
        return {"ok": True}

    def exec_code(self, *, code: str, account: str, session_name: str, timeout_sec: float = 60.0, auto_create: bool = False):
        self.exec_calls += 1
        if "TELEMETRY_JSON" in code:
            return {"stdout": 'TELEMETRY_JSON:{"gpu":{},"ram":{},"disk":{}}'}
        if self.poll_side_effect is not None and "DEPLOY_STATUS:" in code:
            raise self.poll_side_effect
        if self.exec_side_effect is not None:
            raise self.exec_side_effect
        if "IMAGE_GEN_RESULT" in code:
            return {
                "stdout": 'IMAGE_GEN_RESULT:{"ok":true,"seed":123,"elapsed_sec":1.2,"actual_steps":8}'
            }
        return {"stdout": ""}

    def download_file(self, *, remote_path: str, local_path: str, account: str, session_name: str):
        Path(local_path).write_bytes(self._png)

    def stop_runtime(self, *, account: str, session_name: str = "", stop_all_for_account: bool = False):
        self.stopped.append((account, session_name))
        return {"ok": True}

    def list_runtimes(self):
        return {"runtimes": []}

    def close(self):
        pass


class TestV120BehavioralGuards(unittest.TestCase):
    def test_default_scenario_ssot_preserves_index_zero(self) -> None:
        scenarios = list_scenarios()
        self.assertEqual(scenarios[0]["id"], "moss-image-sft-turbo")
        self.assertEqual(get_default_scenario_id(), "qwen-image-21-turbo-uncensored")
        default_sc = get_scenario(get_default_scenario_id())
        self.assertTrue(default_sc["capabilities"]["edit"])
        self.assertTrue(default_sc["recommended"])

    def test_api_generate_blocks_missing_init_and_unsupported_edit(self) -> None:
        adapter = _FakeAdapter()
        with tempfile.TemporaryDirectory() as tmpd:
            app, rm, _cfg = create_app(app_root=Path(tmpd), adapter_override=adapter)
            client = TestClient(app)

            # Missing init_image_b64 in edit mode -> 400
            r_no_img = client.post("/api/generate", json={"prompt": "change outfit", "mode": "edit"})
            self.assertEqual(r_no_img.status_code, 400)
            self.assertIn("init_image_b64", r_no_img.json()["detail"])

            # Online model moss-image-sft does NOT support edit -> 400
            rm._update_state(ready=True, account="free_a", session_name="image-studio", scenario_id="moss-image-sft")
            b64 = base64.b64encode(_tiny_png_bytes()).decode("ascii")
            r_bad_edit = client.post(
                "/api/generate",
                json={"prompt": "换姿势", "mode": "edit", "init_image_b64": b64},
            )
            self.assertEqual(r_bad_edit.status_code, 400)
            self.assertIn("Qwen-Image-2.1", r_bad_edit.json()["detail"])

            # Online model qwen-image-21-turbo-uncensored supports edit -> 200
            rm._update_state(ready=True, account="free_a", session_name="image-studio", scenario_id="qwen-image-21-turbo-uncensored")
            r_ok_edit = client.post(
                "/api/generate",
                json={"prompt": "把外套换成红色风衣", "mode": "edit", "init_image_b64": b64, "steps": 8, "cfg_scale": 1.0},
            )
            self.assertEqual(r_ok_edit.status_code, 200)

    def test_openai_images_respects_model_defaults_and_edit_capability(self) -> None:
        adapter = _FakeAdapter()
        with tempfile.TemporaryDirectory() as tmpd:
            app, rm, _cfg = create_app(app_root=Path(tmpd), adapter_override=adapter)
            client = TestClient(app)

            # Set active scenario to NoctQ V4 (default steps=25, cfg=3.0)
            rm._update_state(ready=True, account="free_a", session_name="image-studio", scenario_id="noctq-v4-qwen-image-21")

            # Mismatched explicit model -> 409
            r_mis = client.post(
                "/v1/images/generations",
                json={"prompt": "portrait", "model": "qwen-image-21-turbo-uncensored"},
            )
            self.assertEqual(r_mis.status_code, 409)

            # Omitted steps/cfg should inherit NoctQ V4 defaults (25, 3.0)
            captured: list[GenerateRequest] = []
            orig_gen = rm.generate_images

            def _spy(req, on_image=None):
                captured.append(req)
                return orig_gen(req, on_image=on_image)

            with patch.object(rm, "generate_images", side_effect=_spy):
                r_ok = client.post("/v1/images/generations", json={"prompt": "portrait"})
            self.assertEqual(r_ok.status_code, 200)
            self.assertEqual(captured[-1].steps, 25)
            self.assertEqual(captured[-1].cfg_scale, 3.0)

            # /v1/images/edits on unsupported moss-image-sft -> 400
            rm._update_state(ready=True, account="free_a", session_name="image-studio", scenario_id="moss-image-sft")
            r_ed_bad = client.post(
                "/v1/images/edits",
                data={"prompt": "turn around"},
                files={"image": ("a.png", _tiny_png_bytes(), "image/png")},
            )
            self.assertEqual(r_ed_bad.status_code, 400)

    def test_edit_optimizer_splits_local_vs_major_rewrite_and_warns_unsupported(self) -> None:
        edit_sc = get_scenario("qwen-image-21-turbo-uncensored")
        sft_sc = get_scenario("moss-image-sft")

        res_local = optimize_prompt("把外套换成米色风衣", scenario=edit_sc, mode="edit")
        self.assertIn("保持原图人物五官特征", res_local["prompt"])
        self.assertEqual(res_local["negative_prompt"], "")
        self.assertEqual(res_local["warnings"], [])

        res_major = optimize_prompt("人物转身跪在玻璃前，阿黑颜表情，全身视角", scenario=edit_sc, mode="edit")
        self.assertNotIn("仅精准修改上述指定部位与服饰细节", res_major["prompt"])
        self.assertIn("彻底放弃原图站立与叉腰姿势，完整重绘目标肢体动作与交互构图", res_major["prompt"])

        res_warn = optimize_prompt("把背景换成海边", scenario=sft_sc, mode="edit")
        self.assertTrue(any("capabilities.edit=false" in w for w in res_warn["warnings"]))

    def test_split_build_ids_relative_path_and_separate_frontend_stale(self) -> None:
        with tempfile.TemporaryDirectory() as tmpd:
            root = Path(tmpd)
            (root / "a").mkdir()
            (root / "b").mkdir()
            (root / "a" / "mod.py").write_text("x=1\n", encoding="utf-8")
            (root / "a" / "ui.js").write_text("console.log(1)\n", encoding="utf-8")
            id1 = compute_split_build_ids(root, use_cache=False)

            # Updating frontend JS only changes frontend_build_id, NOT backend_build_id
            (root / "a" / "ui.js").write_text("console.log(222)\n", encoding="utf-8")
            id2 = compute_split_build_ids(root, use_cache=False)
            self.assertEqual(id1["backend_build_id"], id2["backend_build_id"])
            self.assertNotEqual(id1["frontend_build_id"], id2["frontend_build_id"])

            # Moving file to another subdir changes relative path hash
            (root / "b" / "mod.py").write_text("x=1\n", encoding="utf-8")
            (root / "a" / "mod.py").unlink()
            id3 = compute_split_build_ids(root, use_cache=False)
            self.assertNotEqual(id2["backend_build_id"], id3["backend_build_id"])

    def test_system_shutdown_supports_release_free_flag(self) -> None:
        adapter = _FakeAdapter()
        with tempfile.TemporaryDirectory() as tmpd:
            app, rm, _cfg = create_app(app_root=Path(tmpd), adapter_override=adapter)
            client = TestClient(app)
            called: list[bool] = []
            with patch.object(rm, "shutdown", side_effect=lambda *, release_free=True, **kw: called.append(release_free)):
                r = client.post("/api/system/shutdown?release_free=false")
                self.assertEqual(r.status_code, 200)
                self.assertFalse(r.json()["release_free"])
                import time
                time.sleep(0.3)
            self.assertEqual(called, [False])

    def test_runtime_already_exists_and_412_adopt_exception_and_poll_failfast(self) -> None:
        self.assertTrue(is_already_exists_error("ColabBridgeError: Session 'image-studio' already exists on account 'x'."))
        adapter = _FakeAdapter()
        adapter.adopt_side_effects = {
            "free_a": RuntimeError("temporary adopt error"),
            "free_b": {"adopted": False},
        }
        adapter.create_side_effects = {
            "free_a": RuntimeError("HTTP 412: Too many assignments"),
            "free_b": RuntimeError("Session 'image-studio' already exists on account 'free_b'."),
        }
        with tempfile.TemporaryDirectory() as tmpd:
            rm = RuntimeManager(adapter=adapter, data_dir=Path(tmpd), cfg={"active_scenario": "qwen-image-21-turbo-uncensored"})
            plan = rm.build_deploy_plan({"mode": "free", "accounts": ["free_a", "free_b"], "scenario_id": "qwen-image-21-turbo-uncensored"})
            import threading
            # Must NOT crash on free_a adopt exception and must stop with HTTP_412_CONFLICT instead of looping
            with self.assertRaises(RuntimeError) as ctx:
                rm._acquire_single_gpu_node(plan, gen=0, cancel_ev=threading.Event())
            self.assertIn("HTTP_412_CONFLICT", str(ctx.exception))

            # Poll loop must fail fast on SessionNotFoundError (1 launch + 1 poll RPC call, not 6 retries)
            rm.cfg["deploy_poll_interval_sec"] = 0.05
            adapter.exec_calls = 0
            adapter.poll_side_effect = RuntimeError("SessionNotFoundError: No matching active session")
            with self.assertRaises(RuntimeError) as pctx:
                rm._launch_and_poll_remote_deploy("print('noop')", plan, "free_a", "image-studio", gen=0, cancel_ev=threading.Event())
            self.assertIn("SessionNotFound", str(pctx.exception))
            self.assertEqual(adapter.exec_calls, 2)

    def test_generate_images_does_not_blindly_retry_read_timeout(self) -> None:
        adapter = _FakeAdapter()
        adapter.exec_side_effect = RuntimeError("ReadTimeout: Read timed out after 420s")
        with tempfile.TemporaryDirectory() as tmpd:
            rm = RuntimeManager(adapter=adapter, data_dir=Path(tmpd), cfg={})
            rm._update_state(ready=True, account="free_a", session_name="image-studio", scenario_id="qwen-image-21-turbo-uncensored")
            with self.assertRaises(RuntimeError):
                rm.generate_images(GenerateRequest(prompt="test", width=512, height=512, steps=8, cfg_scale=1.0))
            self.assertEqual(adapter.exec_calls, 1)

    def test_sdcpp_generated_code_regex_valid_and_lora_spaced(self) -> None:
        eng = StableDiffusionCppEngine()
        req = GenerateRequest(
            prompt="hello",
            width=768,
            height=1024,
            steps=8,
            cfg_scale=1.0,
            mode="edit",
            init_image_b64=base64.b64encode(_tiny_png_bytes()).decode("ascii"),
        )
        code = eng.build_generate_code(req, {"sd_server_port": 8088, "model_spec": {"edit_lora_name": "my_edit"}}, "/tmp/o.png")
        self.assertIn("my_edit.safetensors", code)
        self.assertIn('"lora"', code)
        self.assertNotIn("<lora:my_edit", code)
        self.assertIn(r're.findall(r"\|\s*(\d+)/(\d+)\s*-\s*[\d.]+\s*(?:s/it|it/s)", delta)', code)
        self.assertIn(r're.search(r"EasyCache skipped (\d+)/(\d+) steps", delta)', code)
        # Verify generated remote Python script compiles cleanly with zero SyntaxWarning
        compile(code, "<sdcpp_edit_gen>", "exec")
        req_t2i = GenerateRequest(prompt="hello", width=768, height=1024, steps=8, cfg_scale=1.0, mode="txt2img")
        code_t2i = eng.build_generate_code(req_t2i, {"sd_server_port": 8088, "model_spec": {}}, "/tmp/o.png")
        compile(code_t2i, "<sdcpp_t2i_gen>", "exec")
        # Also verify the generated regex literally parses a real sd-server progress line
        parsed = re.findall(r"\|\s*(\d+)/(\d+)\s*-\s*[\d.]+\s*(?:s/it|it/s)", "  |====| 8/8 - 2.65s/it")
        self.assertEqual(parsed, [("8", "8")])

    def test_poster_overlay_and_app_js_security_and_dom_contracts(self) -> None:
        app_js = (_APP_ROOT / "src" / "static" / "app.js").read_text(encoding="utf-8")
        poster_js = (_APP_ROOT / "src" / "static" / "poster_overlay.js").read_text(encoding="utf-8")
        styles_css = (_APP_ROOT / "src" / "static" / "styles.css").read_text(encoding="utf-8")
        index_html = (_APP_ROOT / "src" / "static" / "index.html").read_text(encoding="utf-8")

        # XSS guard: no direct innerHTML option template interpolation in refreshGalleryStats
        self.assertNotIn('<option value="${id}">${id}</option>', app_js)
        self.assertNotIn('<option value="${t}">${t}</option>', app_js)

        # Dead state.lastStatus removed
        self.assertNotIn("state.lastStatus", app_js)

        # Missing poster classes replaced with real styles.css classes
        for dead_cls in ("modal-dialog", "muted-note", "btn-ghost", "btn-primary", "btn-secondary"):
            self.assertNotIn(dead_cls, poster_js)
        self.assertIn(".modal.poster-overlay-dialog", styles_css)

        # Real tray menu copy aligned
        self.assertNotIn("释放算力并退出", app_js)
        self.assertNotIn("释放算力并退出", index_html)
        self.assertIn("安全退出并释放全部 GPU", app_js)

        # Cloud-first uncensored LLM presets (OpenRouter + Venice) + local offline fallback kept
        self.assertIn("https://openrouter.ai/api/v1", index_html)
        self.assertIn("https://api.venice.ai/api/v1", index_html)
        self.assertIn("http://127.0.0.1:11434/v1", index_html)

        # Queue interval copy aligned with 25s config
        self.assertIn("每 25s 问卡", index_html)
        self.assertNotIn("每 60s 问卡", index_html)

        # Secret clear buttons wired
        for btn_id in ("btnClearCivitaiKey", "btnClearHfToken", "btnClearPromptLlmKey"):
            self.assertIn(btn_id, index_html)
            self.assertIn(btn_id, app_js)

    def test_moss_neg_crash_guards_and_stale_banner_and_optimizer_parity(self) -> None:
        from core.prompt_optimizer import _build_llm_system_prompt

        # 1) NoctQ V4 no longer auto-fills long CJK negative prompt by default
        noctq = get_scenario("noctq-v4-qwen-image-21")
        self.assertEqual(noctq["default_negative"], "")

        # 2) Optimizer warns on MOSS + long CJK negative prompt
        moss_sft = get_scenario("moss-image-sft")
        long_zh_neg = "低画质，模糊，噪点，塑料皮肤，肢体畸形，多余手指，缺指，水印，乱码文字，签名"
        res_moss = optimize_prompt(
            "阳光下的少女",
            scenario=moss_sft,
            mode="txt2img",
            current_negative=long_zh_neg,
        )
        self.assertEqual(res_moss["negative_prompt"], "")
        self.assertTrue(any("MOSS" in w and "噪点崩坏" in w for w in res_moss["warnings"]))

        # 3) Optimizer replaces leftover CJK negative prompt for SDXL and clears negative in edit mode
        sdxl = get_scenario("illustrious-xl-uncensored")
        res_sdxl = optimize_prompt(
            "1girl smiling",
            scenario=sdxl,
            mode="txt2img",
            current_negative=long_zh_neg,
        )
        self.assertFalse(any("\u4e00" <= ch <= "\u9fff" for ch in res_sdxl["negative_prompt"]))
        self.assertTrue(any("不识别中文负向词" in w for w in res_sdxl["warnings"]))
        res_sdxl_edit = optimize_prompt("change coat", scenario=sdxl, mode="edit", current_negative=long_zh_neg)
        self.assertEqual(res_sdxl_edit["negative_prompt"], "")

        # 4) LLM system prompt forwards safety_mode and text_free_poster
        sys_zh = _build_llm_system_prompt(
            moss_sft,
            mode="txt2img",
            style="auto",
            shot="auto",
            single_frame=True,
            preserve_human_face=True,
            explicit_limb_pose=True,
            safety_mode="sfw",
            text_free_poster=True,
        )
        self.assertIn("SFW", sys_zh)
        self.assertIn("无字海报底图模式", sys_zh)
        sys_en = _build_llm_system_prompt(
            sdxl,
            mode="txt2img",
            style="auto",
            shot="auto",
            single_frame=True,
            preserve_human_face=True,
            explicit_limb_pose=True,
            safety_mode="sfw",
            text_free_poster=True,
        )
        self.assertIn("SFW framing", sys_en)
        self.assertIn("Text-free poster background mode", sys_en)

        # 5) /api/health, /api/runtime/status expose disk build IDs; /api/bootstrap exposes default_scenario_id
        adapter = _FakeAdapter()
        with tempfile.TemporaryDirectory() as tmpd:
            app, rm, _cfg = create_app(app_root=Path(tmpd), adapter_override=adapter)
            client = TestClient(app)
            h = client.get("/api/health").json()
            self.assertIn("disk_backend_build_id", h)
            self.assertIn("disk_frontend_build_id", h)
            st = client.get("/api/runtime/status").json()
            self.assertIn("disk_backend_build_id", st)
            self.assertIn("disk_frontend_build_id", st)
            boot = client.get("/api/bootstrap").json()
            self.assertEqual(boot.get("default_scenario_id"), "qwen-image-21-turbo-uncensored")

            # /api/generate emits a warn log on MOSS + long CJK negative + CFG > 1.2 without mutating user input
            rm._update_state(ready=True, account="free_a", session_name="image-studio", scenario_id="moss-image-sft")
            r_gen = client.post(
                "/api/generate",
                json={
                    "prompt": "test",
                    "negative_prompt": long_zh_neg,
                    "width": 512,
                    "height": 512,
                    "steps": 8,
                    "cfg_scale": 3.0,
                },
            )
            self.assertEqual(r_gen.status_code, 200)
            logs = rm.get_logs(since_seq=0)["items"]
            self.assertTrue(any("风险提醒" in x["raw"] and x["level"] == "warn" for x in logs))

        # 6) Frontend contracts for preset cleanup, stale-banner persistence, single reuse helper, gallery neg box
        app_js = (_APP_ROOT / "src" / "static" / "app.js").read_text(encoding="utf-8")
        index_html = (_APP_ROOT / "src" / "static" / "index.html").read_text(encoding="utf-8")
        self.assertIn("LEGACY_ZH_NEG_PRESET", app_js)
        self.assertIn("if (trimmed === DEFAULT_MOSS_NEG_PRESET.trim()) return true;", app_js)
        self.assertIn("if (trimmed === LEGACY_ZH_NEG_PRESET.trim()) return true;", app_js)
        self.assertIn("loadedFrontendBuildId", app_js)
        self.assertIn("cis_stale_dismissed:", app_js)
        self.assertEqual(app_js.count("function reuseGalleryItemParams("), 1)
        self.assertNotIn("MOSS-Image SFT / Z-Image-Turbo", app_js)
        self.assertIn("gdNegPromptWrap", index_html)
        self.assertIn("gdNegPromptBox", index_html)

    def test_moss_neg_classification_llm_edit_and_generate_warnings(self) -> None:
        from core.prompt_optimizer import _build_llm_system_prompt, optimize_with_llm

        moss_sft = get_scenario("moss-image-sft")
        moss_edit = get_scenario("moss-image-edit")
        sdxl = get_scenario("illustrious-xl-uncensored")
        short_moss_en = "blurry, lowres, watermark, deformed"
        long_sdxl_en = (
            "worst quality, low quality, normal quality, bad anatomy, bad hands, "
            "missing fingers, extra digits, fewer digits, blurry, watermark, text, signature, jpeg artifacts"
        )
        long_zh_neg = "低画质，模糊，噪点，塑料皮肤，肢体畸形，多余手指，缺指，水印，乱码文字，签名"

        # 1) Short 4-word English preset must NOT self-trigger MOSS warning
        res_short = optimize_prompt("少女", scenario=moss_sft, mode="txt2img", current_negative=short_moss_en)
        self.assertEqual(res_short["warnings"], [])

        # 2) Long 163-char English SDXL negative on MOSS must warn WITHOUT falsely calling it Chinese
        res_en_long = optimize_prompt("少女", scenario=moss_sft, mode="txt2img", current_negative=long_sdxl_en)
        self.assertTrue(any("较长负向词" in w and "中文负向词" not in w and "EasyCache" not in w for w in res_en_long["warnings"]))
        moss_sft_ec = dict(moss_sft, cache_mode="easycache")
        res_en_long_ec = optimize_prompt("少女", scenario=moss_sft_ec, mode="txt2img", current_negative=long_sdxl_en)
        self.assertTrue(any("较长负向词" in w and "中文负向词" not in w and "EasyCache" in w for w in res_en_long_ec["warnings"]))

        # 3) moss-image-edit (cache_mode="") must NOT falsely mention EasyCache
        res_no_ec = optimize_prompt("少女", scenario=moss_edit, mode="txt2img", current_negative=long_zh_neg)
        self.assertTrue(any("较长中文负向词" in w and "EasyCache" not in w for w in res_no_ec["warnings"]))

        # 4) SDXL edit LLM system prompt asks for empty negative_prompt, and empty prompt raises ValueError
        sys_sdxl_edit = _build_llm_system_prompt(
            sdxl,
            mode="edit",
            style="auto",
            shot="auto",
            single_frame=True,
            preserve_human_face=True,
            explicit_limb_pose=True,
        )
        self.assertIn('"negative_prompt": ""', sys_sdxl_edit)
        self.assertNotIn("recommended SDXL negative tags", sys_sdxl_edit)
        with self.assertRaises(ValueError):
            optimize_with_llm("   ", scenario=sdxl, llm_cfg={"base_url": "http://127.0.0.1:11434/v1", "model": "x"})

        # 5) /api/generate warning accuracy: no false warn for short EN, accurate EN label, edit non-empty neg warn, cache_mode aware
        adapter = _FakeAdapter()
        with tempfile.TemporaryDirectory() as tmpd:
            app, rm, _cfg = create_app(app_root=Path(tmpd), adapter_override=adapter)
            client = TestClient(app)
            rm._update_state(ready=True, account="free_a", session_name="image-studio", scenario_id="moss-image-sft")

            # Short EN preset -> no risk warning log
            r1 = client.post("/api/generate", json={"prompt": "t", "negative_prompt": short_moss_en, "width": 512, "height": 512, "steps": 20, "cfg_scale": 3.0})
            self.assertEqual(r1.status_code, 200)
            logs1 = rm.get_logs(since_seq=0)["items"]
            self.assertFalse(any("风险提醒" in x["raw"] for x in logs1))

            # Long EN SDXL negative -> warns accurately without "中文负向词"
            seq_before_2 = rm.get_logs(since_seq=0)["seq"]
            r2 = client.post("/api/generate", json={"prompt": "t", "negative_prompt": long_sdxl_en, "width": 512, "height": 512, "steps": 8, "cfg_scale": 3.0})
            self.assertEqual(r2.status_code, 200)
            logs2 = rm.get_logs(since_seq=seq_before_2)["items"]
            self.assertTrue(any("较长负向词" in x["raw"] and "中文负向词" not in x["raw"] for x in logs2))

            # Edit mode with non-empty negative -> emits edit risk warning
            rm._update_state(ready=True, account="free_a", session_name="image-studio", scenario_id="qwen-image-21-turbo-uncensored")
            seq_before_3 = rm.get_logs(since_seq=0)["seq"]
            b64 = base64.b64encode(_tiny_png_bytes()).decode("ascii")
            r3 = client.post("/api/generate", json={"prompt": "change coat", "negative_prompt": "blurry", "mode": "edit", "init_image_b64": b64, "width": 512, "height": 512, "steps": 8, "cfg_scale": 1.0})
            self.assertEqual(r3.status_code, 200)
            logs3 = rm.get_logs(since_seq=seq_before_3)["items"]
            self.assertTrue(any("指令改图模式下携带了非空负向词" in x["raw"] for x in logs3))

            # Active plan with cache_mode="" overrides scenario default cache_mode in warning text
            rm._active_plan = {"scenario_id": "moss-image-sft", "cache_mode": ""}
            rm._update_state(ready=True, account="free_a", session_name="image-studio", scenario_id="moss-image-sft")
            self.assertEqual(rm.get_public_status().get("cache_mode"), "")
            seq_before_4 = rm.get_logs(since_seq=0)["seq"]
            r4 = client.post("/api/generate", json={"prompt": "t", "negative_prompt": long_zh_neg, "width": 512, "height": 512, "steps": 8, "cfg_scale": 3.0})
            self.assertEqual(r4.status_code, 200)
            logs4 = rm.get_logs(since_seq=seq_before_4)["items"]
            self.assertTrue(any("较长中文负向词" in x["raw"] and "EasyCache" not in x["raw"] for x in logs4))

    def test_frontend_app_js_runtime_behaviors_via_node(self) -> None:
        import shutil
        import subprocess

        node_exe = shutil.which("node")
        if not node_exe:
            self.skipTest("node not installed")
        script = r"""
const fs = require("fs");
const vm = require("vm");
const assert = require("assert");
const root = process.argv[1];
const src = fs.readFileSync(root + "/src/static/app.js", "utf8");
const html = fs.readFileSync(root + "/src/static/index.html", "utf8");

function makeHarness(opts = {}) {
  const els = new Map();
  const makeEl = (id) => {
    const classes = new Set();
    return {
      id, value: "", textContent: "", innerHTML: "", placeholder: "", checked: false, disabled: false,
      src: "", href: "", download: "", style: {}, dataset: {}, options: [], children: [], open: false, className: "",
      classList: {
        add: (c) => classes.add(c),
        remove: (c) => classes.delete(c),
        toggle: (c, f) => { if (f === undefined) classes.has(c) ? classes.delete(c) : classes.add(c); else if (f) classes.add(c); else classes.delete(c); },
        contains: (c) => classes.has(c),
      },
      appendChild(ch) { this.children.push(ch); return ch; },
      append(...chs) { this.children.push(...chs); },
      removeChild(ch) { this.children = this.children.filter((x) => x !== ch); },
      remove() {}, focus() {}, click() { if (this.onclick) this.onclick(); },
      showModal() { this.open = true; }, close() { this.open = false; },
      scrollIntoView() {}, querySelectorAll() { return []; }, contains() { return false; },
    };
  };
  for (const m of html.matchAll(/id="([^"]+)"/g)) els.set(m[1], makeEl(m[1]));
  els.get("cfgSlider").value = "3.0";
  els.get("stepsSlider").value = "20";
  els.get("widthSlider").value = "768";
  els.get("heightSlider").value = "1024";
  els.get("batchSlider").value = "1";
  els.get("samplerSelect").options = [{ value: "euler" }, { value: "euler_a" }, { value: "dpm++2m" }];
  const navTabs = ["txt2img", "edit", "gallery", "compute"].map((tab) => {
    const el = makeEl("tab_" + tab);
    el.dataset.tab = tab;
    return el;
  });
  const ss = new Map();
  let domReady = null;
  let pollFn = null;
  let statusData = opts.status || { ready: true, stage: "ready", scenario_id: "moss-image-sft", cache_mode: "easycache" };
  let healthData = opts.health || { ok: true, backend_build_id: "b1", frontend_build_id: "f1", disk_backend_build_id: "b1", disk_frontend_build_id: "f2", backend_stale: false, frontend_stale: true };
  const scenarios = [
    { id: "moss-image-sft", tier: "legacy", title: "MOSS-Image SFT (慢档)", subtitle: "5B", family: "moss", prompt_lang: "bilingual_llm", cache_mode: "easycache", default_width: 768, default_height: 1024, default_steps: 20, default_cfg: 3.0, default_sampler: "euler", default_negative: "", capabilities: { txt2img: true, edit: false }, badges: ["原生中文"] },
    { id: "moss-image-edit", tier: "legacy", title: "MOSS-Image Edit", subtitle: "5B", family: "moss", prompt_lang: "bilingual_llm", cache_mode: "", default_width: 768, default_height: 1024, default_steps: 20, default_cfg: 3.0, default_sampler: "euler", default_negative: "", capabilities: { txt2img: true, edit: true }, badges: ["旧版改图"] },
    { id: "qwen-image-21-turbo-uncensored", tier: "primary", title: "Qwen-Image-2.1 Turbo", subtitle: "全能", family: "qwen-image-2.1", prompt_lang: "bilingual_llm", default_width: 768, default_height: 1024, default_steps: 8, default_cfg: 1.0, recommended_max_steps: 12, default_sampler: "euler", default_negative: "", capabilities: { txt2img: true, edit: true }, badges: ["文生图+改图"] },
    { id: "illustrious-xl-uncensored", tier: "primary", title: "Illustrious XL v16", subtitle: "SDXL", family: "sdxl", prompt_lang: "english_clip", default_width: 896, default_height: 1152, default_steps: 24, default_cfg: 6.0, default_sampler: "euler_a", default_negative: "worst quality, low quality", capabilities: { txt2img: true, edit: false }, badges: ["二次元/动漫"] },
  ];
  const galleryItems = [
    { id: "g1", scenario_id: "moss-image-sft", mode: "txt2img", width: 768, height: 1024, steps: 20, cfg_scale: 3.0, sampler: "unknown_sampler", seed: 1, prompt: "少女", negative_prompt: "", url: "/api/gallery/file/a.png" },
  ];
  const sandbox = {
    console, URLSearchParams, setTimeout: () => 0, clearTimeout: () => {},
    setInterval: (fn) => { pollFn = fn; return 1; },
    document: {
      getElementById: (id) => els.get(id) || null,
      querySelectorAll: (sel) => sel === "#mainNav .nav-tab" ? navTabs : [],
      createElement: (tag) => makeEl(tag),
    },
    window: {
      location: { origin: "http://127.0.0.1:18792", reload: () => {} },
      sessionStorage: { getItem: (k) => ss.has(k) ? ss.get(k) : null, setItem: (k, v) => ss.set(k, String(v)) },
      getSelection: () => ({ isCollapsed: true }),
      addEventListener: (ev, fn) => { if (ev === "DOMContentLoaded") domReady = fn; },
      MaskPainter: function () { this.hasImage = false; this.clearMask = () => {}; },
      open: () => {},
    },
    navigator: { clipboard: { writeText: () => {} } },
    fetch: async (url) => {
      if (url === "/api/bootstrap") return { ok: true, json: async () => ({ config: { active_scenario: opts.activeScenario || "moss-image-sft" }, default_scenario_id: "qwen-image-21-turbo-uncensored", scenarios, status: statusData, gallery: galleryItems }) };
      if (url === "/api/health") return { ok: true, json: async () => healthData };
      if (url.startsWith("/api/runtime/status")) return { ok: true, json: async () => ({ ok: true, ...healthData, status: statusData, logs: { seq: 0, items: [] } }) };
      if (url.startsWith("/api/accounts")) return { ok: true, json: async () => ({ accounts: [] }) };
      if (url.startsWith("/api/vram-assess")) return { ok: true, json: async () => ({ assessment: { usable_gib: 14.25, estimated_gib: 9.8, label: "充裕", offload_label: "全显存" } }) };
      if (url.startsWith("/api/prompt/optimize")) return { ok: true, json: async () => ({ ok: true, engine: "offline", prompt: "ok", negative_prompt: "", warnings: [], notes: "done" }) };
      return { ok: true, json: async () => ({}) };
    },
  };
  vm.createContext(sandbox);
  vm.runInContext(src, sandbox);
  return {
    els, navTabs, ss,
    start: async () => { await domReady(); await new Promise((r) => setImmediate(r)); },
    setStatus: (s) => { statusData = s; },
    poll: async () => { if (pollFn) await pollFn(); },
  };
}

(async () => {
  // 1) MOSS preset must NOT self-trigger warning
  const h1 = makeHarness({ activeScenario: "moss-image-sft" });
  await h1.start();
  h1.els.get("btnFillNegPreset").onclick();
  assert.strictEqual(h1.els.get("negPromptInput").value.length <= 36, true);
  assert.strictEqual(h1.els.get("negPromptLabel").classList.contains("is-warn-label"), false);

  // 2) Stale banner stays hidden right after reload when disk_frontend_build_id matches loadedFrontendBuildId
  assert.strictEqual(h1.els.get("buildStaleBanner").classList.contains("hidden"), true);

  // 3) Undo optimize restores warning label and button text
  h1.els.get("negPromptInput").value = "低画质，模糊，噪点，塑料皮肤，肢体畸形，多余手指，缺指，水印，乱码文字，签名";
  h1.els.get("negPromptInput").oninput();
  assert.strictEqual(h1.els.get("negPromptLabel").classList.contains("is-warn-label"), true);
  h1.els.get("promptInput").value = "少女";
  await h1.els.get("btnOptimizePrompt").onclick();
  assert.strictEqual(h1.els.get("negPromptLabel").classList.contains("is-warn-label"), false);
  h1.els.get("btnUndoOptimize").onclick();
  assert.strictEqual(h1.els.get("negPromptLabel").classList.contains("is-warn-label"), true);
  assert.strictEqual(h1.els.get("btnFillNegPreset").textContent, "一键清空（最稳）");

  // 4) Long English SDXL negative on MOSS must NOT be called Chinese
  h1.els.get("negPromptInput").value = "worst quality, low quality, normal quality, bad anatomy, bad hands, missing fingers, extra digits, fewer digits, blurry, watermark, text, signature, jpeg artifacts";
  h1.els.get("negPromptInput").oninput();
  assert.strictEqual(h1.els.get("negPromptLabel").textContent.includes("较长负向词"), true);
  assert.strictEqual(h1.els.get("negPromptLabel").textContent.includes("中文负向词"), false);

  // 5) Reusing MOSS gallery item from SDXL updates promptLangLabel & guards unknown sampler
  const h2 = makeHarness({ activeScenario: "illustrious-xl-uncensored", status: { ready: false, stage: "idle" } });
  await h2.start();
  h2.els.get("samplerSelect").value = "euler_a";
  h2.els.get("galleryGrid").children[0].children[1].children[2].children[1].onclick();
  assert.strictEqual(h2.els.get("quickScenarioSelect").value, "moss-image-sft");
  assert.strictEqual(h2.els.get("promptLangLabel").textContent.includes("原生支持中英文"), true);
  assert.strictEqual(h2.els.get("samplerSelect").value, "euler_a");

  // 6) renderTelemetry updates editCompatBanner live on edit tab
  const h3 = makeHarness({ activeScenario: "qwen-image-21-turbo-uncensored", status: { ready: true, stage: "ready", scenario_id: "qwen-image-21-turbo-uncensored" } });
  await h3.start();
  h3.navTabs[1].onclick(); // switchTab("edit")
  assert.strictEqual(h3.els.get("editCompatBanner").classList.contains("hidden"), true);
  h3.setStatus({ ready: true, stage: "ready", scenario_id: "moss-image-sft", cache_mode: "easycache" });
  await h3.poll();
  assert.strictEqual(h3.els.get("editCompatBanner").classList.contains("hidden"), false);

  // 7) Legacy backend dismiss key includes build_id
  const h4 = makeHarness({ health: { ok: true, build_id: "legacy123", build_stale: true } });
  await h4.start();
  h4.els.get("btnDismissStale").onclick();
  assert.strictEqual(h4.ss.get("cis_stale_dismissed:legacy123:"), "1");

  console.log("NODE_BEHAVIOR_OK");
})();
"""
        proc = subprocess.run([node_exe, "-e", script, str(_APP_ROOT)], capture_output=True, timeout=15)
        out = proc.stdout.decode("utf-8", errors="replace")
        err = proc.stderr.decode("utf-8", errors="replace")
        self.assertEqual(proc.returncode, 0, f"Node test failed:\nSTDOUT:\n{out}\nSTDERR:\n{err}")
        self.assertIn("NODE_BEHAVIOR_OK", out)


if __name__ == "__main__":
    unittest.main()
