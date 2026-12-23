"""Comprehensive tests for cross-session Colab GUI enhancements integrated into Colab Image Studio."""

from __future__ import annotations

import re
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from typing import Any, Dict, List

from fastapi.testclient import TestClient

APP_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = APP_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from core.bridge_worker_cli import _build_drive_failure_payload
from core.desktop_shell import build_tray_icon_image
from core.runtime_manager import RuntimeManager
from core.storage_utils import safe_read_json
from main import create_app


class RichStubAdapter:
    def __init__(self) -> None:
        self.stopped: List[Dict[str, Any]] = []
        self.drive_response: Dict[str, Any] = {
            "ok": True,
            "enabled": True,
            "account": "free_a",
            "project_id": "proj-123",
            "quota_map_updates": {"free_a": "proj-123"},
            "message": "Google Drive 缓存就绪（账号 free_a · 项目 proj-123）",
        }

    def list_accounts(self, refresh_usage: bool = False) -> Dict[str, Any]:
        return {
            "accounts": [
                {"account": "pro_z", "tier": "pro", "ccu_balance": 88.5},
                {"account": "free_a", "tier": "free", "ccu_balance": 0.0},
            ],
            "default_account": "free_a",
            "low_ccu_warnings": [],
        }

    def list_runtimes(self, account: str | None = None, sync_remote: bool = True) -> Dict[str, Any]:
        return {
            "runtimes": [
                {
                    "account": "free_a",
                    "session_name": "image-studio",
                    "token_expires_at": "2099-01-01T00:00:00Z",
                },
                {
                    "account": "pro_z",
                    "session_name": "stale-old",
                    "token_expires_at": "2020-01-01T00:00:00Z",
                },
            ]
        }

    def login_start(self, *, account_hint: str | None = None, label: str | None = None, open_browser: bool = True) -> Dict[str, Any]:
        return {"flow_id": "flow-xyz", "auth_url": "https://accounts.google.com/o/oauth2/auth?x=1"}

    def login_finish(self, *, flow_id: str, code: str, account: str | None = None, label: str | None = None) -> Dict[str, Any]:
        return {"account": account or "free_new", "tier": "free", "flow_id": flow_id}

    def stop_runtime(self, *, account: str, session_name: str | None = None, stop_all_for_account: bool = False) -> Dict[str, Any]:
        self.stopped.append({"account": account, "session_name": session_name, "stop_all": stop_all_for_account})
        return {"ok": True}

    def prepare_drive_cache(self, **kwargs: Any) -> Dict[str, Any]:
        return dict(self.drive_response)

    def close(self) -> None:
        pass


class TestCrossSessionEnhancements(unittest.TestCase):
    def test_accounts_enrichment_sorting_and_stale_runtime_filtering(self) -> None:
        with tempfile.TemporaryDirectory() as tmpd:
            adapter = RichStubAdapter()
            app, _rm, _cfg = create_app(app_root=Path(tmpd), adapter_override=adapter)
            client = TestClient(app)

            r = client.get("/api/accounts?refresh=false")
            self.assertEqual(r.status_code, 200)
            body = r.json()
            self.assertTrue(body["ok"])
            self.assertEqual(body["stale_runtimes_filtered"], 1)
            names = [a["account"] for a in body["accounts"]]
            self.assertEqual(names, ["free_a", "pro_z"])
            self.assertEqual(len(body["accounts"][0]["active_runtimes"]), 1)
            self.assertEqual(len(body["accounts"][1]["active_runtimes"]), 0)

    def test_oauth_login_and_stop_account_runtime_routes(self) -> None:
        with tempfile.TemporaryDirectory() as tmpd:
            adapter = RichStubAdapter()
            app, _rm, _cfg = create_app(app_root=Path(tmpd), adapter_override=adapter)
            client = TestClient(app)

            r1 = client.post("/api/accounts/login/start", json={"account_hint": "free_new", "open_browser": False})
            self.assertEqual(r1.status_code, 200)
            self.assertEqual(r1.json()["data"]["flow_id"], "flow-xyz")

            r_bad = client.post("/api/accounts/login/finish", json={"flow_id": "", "code": ""})
            self.assertEqual(r_bad.status_code, 400)

            r2 = client.post("/api/accounts/login/finish", json={"flow_id": "flow-xyz", "code": "4/0A-code", "account": "free_new"})
            self.assertEqual(r2.status_code, 200)
            self.assertEqual(r2.json()["data"]["account"], "free_new")

            r_stop_bad = client.post("/api/runtimes/stop", json={"account": ""})
            self.assertEqual(r_stop_bad.status_code, 400)

            r_stop = client.post("/api/runtimes/stop", json={"account": "free_a", "stop_all_for_account": True})
            self.assertEqual(r_stop.status_code, 200)
            self.assertEqual(len(adapter.stopped), 1)
            self.assertTrue(adapter.stopped[0]["stop_all"])

    def test_drive_status_persists_quota_project_and_avoids_ssl_misleading_prompt(self) -> None:
        with tempfile.TemporaryDirectory() as tmpd:
            adapter = RichStubAdapter()
            app, _rm, _cfg = create_app(app_root=Path(tmpd), adapter_override=adapter)
            client = TestClient(app)

            r = client.get("/api/drive/status?auto_enable=false")
            self.assertEqual(r.status_code, 200)
            self.assertTrue(r.json()["enabled"])
            saved_cfg = safe_read_json(Path(tmpd) / "config" / "config.json")
            self.assertEqual((saved_cfg or {}).get("drive_quota_projects", {}).get("free_a"), "proj-123")

        # Transient SSL glitch on primary Drive account must NOT mislead user to create GCP project on secondary account
        payload = _build_drive_failure_payload(
            req_acc="auto",
            pref_acc="main_acc",
            cached_qp={"main_acc": "proj-main"},
            reasons=["main_acc: SSLEOFError", "alt_acc: no GCP project"],
            action_by_acc={"alt_acc": {"code": "CREATE_GCP_PROJECT", "account": "alt_acc"}},
            net_err_accounts={"main_acc"},
            quota_updates={},
        )
        self.assertTrue(payload["transient_network_error"])
        self.assertNotIn("action_required", payload)
        self.assertIn("无需给其他小号新建 GCP 项目", payload["reason"])

    def test_system_url_and_folder_security_guards_and_open_gui(self) -> None:
        with tempfile.TemporaryDirectory() as tmpd:
            app, _rm, _cfg = create_app(app_root=Path(tmpd), adapter_override=RichStubAdapter())
            called = threading.Event()
            app.state.on_open_gui = called.set
            client = TestClient(app)

            # Non-HTTPS URLs must be rejected
            for bad_url in ("http://example.com", "javascript:alert(1)", "file:///C:/Windows/win.ini", ""):
                r = client.post("/api/system/open-url", json={"url": bad_url})
                self.assertEqual(r.status_code, 400, f"Expected 400 for {bad_url}")

            # Directory traversal outside data_dir must be rejected with 403
            r_escape = client.post("/api/system/open-folder", json={"path": str(Path(tmpd).parent)})
            self.assertEqual(r_escape.status_code, 403)

            # open-gui must invoke registered desktop callback
            r_gui = client.post("/api/system/open-gui")
            self.assertEqual(r_gui.status_code, 200)
            self.assertTrue(called.wait(timeout=2.0))

    def test_tray_icon_image_loads_ico_and_has_fallback(self) -> None:
        img_from_assets = build_tray_icon_image(APP_ROOT / "assets")
        self.assertEqual(img_from_assets.size, (64, 64))
        self.assertEqual(img_from_assets.mode, "RGBA")

        img_fallback = build_tray_icon_image(None)
        self.assertEqual(img_fallback.size, (64, 64))
        self.assertEqual(img_fallback.mode, "RGBA")

    def test_retry_now_and_cooldown_accounts_exposure(self) -> None:
        with tempfile.TemporaryDirectory() as tmpd:
            rm = RuntimeManager(adapter=RichStubAdapter(), data_dir=Path(tmpd), cfg={})
            self.assertFalse(rm.trigger_retry_now())  # Not queued yet

            rm._update_state(stage="queued", message="低频排队中")
            rm._account_cooldown_until["free_a"] = time.time() + 120.0
            st = rm.get_public_status()
            self.assertEqual(len(st["cooldown_accounts"]), 1)
            self.assertEqual(st["cooldown_accounts"][0]["account"], "free_a")
            self.assertGreater(st["cooldown_accounts"][0]["remaining_sec"], 0)

            self.assertTrue(rm.trigger_retry_now())
            self.assertTrue(rm._retry_now_event.is_set())

    def test_frontend_dom_ids_contract(self) -> None:
        html = (SRC_DIR / "static" / "index.html").read_text(encoding="utf-8")
        js = (SRC_DIR / "static" / "app.js").read_text(encoding="utf-8")
        html_ids = set(re.findall(r'id="([^"]+)"', html))
        js_refs = set(re.findall(r'\$\("([^"]+)"\)', js))
        missing = sorted(js_refs - html_ids)
        self.assertEqual(missing, [], f"app.js references missing HTML element IDs: {missing}")

    def test_no_duplicate_bridge_login_definitions(self) -> None:
        adapter_src = (SRC_DIR / "core" / "bridge_adapter.py").read_text(encoding="utf-8")
        worker_src = (SRC_DIR / "core" / "bridge_worker_cli.py").read_text(encoding="utf-8")
        self.assertEqual(adapter_src.count("def login_start("), 1)
        self.assertEqual(adapter_src.count("def login_finish("), 1)
        self.assertEqual(worker_src.count('action == "login_start"'), 1)
        self.assertEqual(worker_src.count('action == "login_finish"'), 1)

    def test_sdcpp_uses_headless_drive_rest_api_not_drive_mount(self) -> None:
        from core.engine_sdcpp import StableDiffusionCppEngine

        script = StableDiffusionCppEngine().build_deploy_script({"drive_cache_enabled": True, "sd_server_port": 8088})
        self.assertNotIn("google.colab", script)
        self.assertNotIn("drive.mount", script)
        self.assertIn("DriveRestClient", script)
        self.assertIn("www.googleapis.com/drive/v3/files", script)
        self.assertIn("X-Goog-User-Project", script)
        self.assertIn("DRIVE_AUTH_FILE.unlink()", script)

    def test_async_deploy_polling_and_ephemeral_drive_auth_upload(self) -> None:
        class AsyncDeployStub:
            def __init__(self) -> None:
                self.uploaded: list[str] = []
                self.poll_calls = 0
                self.closed = False

            def prepare_drive_cache(self, **_kw):
                return {"ok": True, "enabled": True, "access_token": "tok_demo", "quota_project_id": "proj-1", "account": "main_drv"}

            def upload_file(self, *, local_path: str, remote_path: str, account: str, session_name: str):
                self.uploaded.append(remote_path)
                return {"ok": True}

            def exec_code(self, *, code: str, account: str, session_name: str, timeout_sec: float = 60.0, auto_create: bool = False):
                if "DEPLOY_LAUNCHED:" in code:
                    return {"ok": True, "stdout": 'DEPLOY_LAUNCHED:{"pid": 999}'}
                self.poll_calls += 1
                if self.poll_calls == 1:
                    return {"ok": True, "stdout": 'DEPLOY_STATUS:{"deploy_id":"d1","stage":"downloading_model","progress":58,"message":"正在拉取权重"}'}
                return {"ok": True, "stdout": 'DEPLOY_STATUS:{"deploy_id":"d1","stage":"ready","progress":100,"message":"就绪"}'}

            def stop_runtime(self, **_kw):
                return {"ok": True}

            def close(self) -> None:
                self.closed = True

        stub = AsyncDeployStub()
        with tempfile.TemporaryDirectory() as tmpd:
            rm = RuntimeManager(adapter=stub, data_dir=Path(tmpd), cfg={"deploy_poll_interval_sec": 0.05})
            plan = {"deploy_id": "d1", "drive_cache_enabled": True, "drive_cache_account": "main_drv"}
            rm._prepare_and_upload_drive_auth(plan, "free1", "image-studio")
            self.assertIn("/content/colab_image_studio/.drive_auth.json", stub.uploaded)

            rm._launch_and_poll_remote_deploy("print('hi')", plan, "free1", "image-studio", gen=0, cancel_ev=threading.Event())
            self.assertEqual(stub.poll_calls, 2)
            self.assertEqual(rm.get_public_status()["progress"], 100)

    def test_account_default_and_remove_routes(self) -> None:
        class AcctMgmtStub(RichStubAdapter):
            def __init__(self) -> None:
                super().__init__()
                self.default_set = ""
                self.removed = ""

            def set_default_account(self, account: str):
                self.default_set = account
                return {"ok": True, "default_account": account}

            def remove_account(self, account: str):
                self.removed = account
                return {"ok": True, "removed": account}

        stub = AcctMgmtStub()
        with tempfile.TemporaryDirectory() as tmpd:
            app, _rm, _cfg = create_app(app_root=Path(tmpd), adapter_override=stub)
            client = TestClient(app)
            r1 = client.post("/api/accounts/default", json={"account": "free_a"})
            self.assertEqual(r1.status_code, 200)
            self.assertEqual(stub.default_set, "free_a")

            r2 = client.delete("/api/accounts/free_b")
            self.assertEqual(r2.status_code, 200)
            self.assertEqual(stub.removed, "free_b")

    def test_shutdown_keep_free_keeps_free_but_sweeps_pro_and_closes_adapter(self) -> None:
        stub = RichStubAdapter()
        stub.closed = False

        def _close() -> None:
            stub.closed = True

        stub.close = _close  # type: ignore[method-assign]
        with tempfile.TemporaryDirectory() as tmpd:
            rm = RuntimeManager(adapter=stub, data_dir=Path(tmpd), cfg={})
            rm._update_state(mode="free", ready=True, account="free_a", session_name="image-studio")
            rm._register_pending_pro("pro_leak", "image-studio", "L4")
            rm.shutdown(release_free=False)
            stopped_accs = [x["account"] if isinstance(x, dict) else x[0] for x in stub.stopped]
            self.assertNotIn("free_a", stopped_accs)
            self.assertIn("pro_leak", stopped_accs)
            self.assertTrue(stub.closed)

    def test_drive_status_strips_access_token_and_sdcpp_script_parses_cleanly(self) -> None:
        import ast
        from core.engine_sdcpp import StableDiffusionCppEngine

        class TokenStub(RichStubAdapter):
            def prepare_drive_cache(self, **kwargs: Any) -> Dict[str, Any]:
                return {
                    "ok": True,
                    "enabled": True,
                    "account": "free_a",
                    "project_id": "proj-1",
                    "quota_project_id": "proj-1",
                    "access_token": "mock_access_token_should_not_leak",
                    "quota_map_updates": {"free_a": "proj-1"},
                }

        with tempfile.TemporaryDirectory() as tmpd:
            app, _rm, _cfg = create_app(app_root=Path(tmpd), adapter_override=TokenStub())
            client = TestClient(app)
            resp = client.get("/api/drive/status?account=free_a")
            self.assertEqual(resp.status_code, 200)
            body = resp.json()
            self.assertTrue(body["enabled"])
            self.assertNotIn("access_token", body)

        script = StableDiffusionCppEngine().build_deploy_script(
            {
                "deploy_id": "test-1",
                "model_id": "z-image-turbo",
                "model_url": "https://example.com/m.gguf",
                "model_filename": "m.gguf",
                "sd_server_port": 8088,
            }
        )
        ast.parse(script)
        self.assertIn("re.compile", script)
        self.assertIn("正在编译 stable-diffusion.cpp CUDA", script)

    def test_three_warmup_modes_routing_and_diffusers_script_syntax(self) -> None:
        import ast
        from core.engine_comfy_diffusers import DiffusersZeroBuildEngine, get_engine_adapter

        stub = RichStubAdapter()
        with tempfile.TemporaryDirectory() as tmpd:
            rm = RuntimeManager(adapter=stub, data_dir=Path(tmpd), cfg={})

            # 1) release_first -> sd-cpp with prebuilt URL template
            p1 = rm.build_deploy_plan({
                "mode": "free",
                "accounts": ["free_a"],
                "warmup_mode": "release_first",
                "prebuilt_release_url_template": "https://example.com/sd-cpp-sm{arch}.tar.gz",
            })
            self.assertEqual(p1["engine"], "sd-cpp")
            self.assertEqual(p1["warmup_mode"], "release_first")
            self.assertIn("sd-cpp-sm{arch}.tar.gz", p1["prebuilt_release_url_template"])

            # 2) source_compile + force_rebuild_engine
            p2 = rm.build_deploy_plan({
                "mode": "free",
                "accounts": ["free_a"],
                "warmup_mode": "source_compile",
                "force_rebuild_engine": True,
            })
            self.assertEqual(p2["engine"], "sd-cpp")
            self.assertEqual(p2["warmup_mode"], "source_compile")
            self.assertTrue(p2["force_rebuild_engine"])

            # 3) diffusers_zero_build -> routes to diffusers engine & valid remote script
            p3 = rm.build_deploy_plan({
                "mode": "free",
                "accounts": ["free_a"],
                "scenario_id": "illustrious-xl-uncensored",
                "warmup_mode": "diffusers_zero_build",
            })
            self.assertEqual(p3["engine"], "diffusers")
            self.assertEqual(p3["warmup_mode"], "diffusers_zero_build")
            eng = get_engine_adapter(p3["engine"])
            self.assertIsInstance(eng, DiffusersZeroBuildEngine)
            dep_script = eng.build_deploy_script(p3)
            ast.parse(dep_script)
            self.assertIn("StableDiffusionXLPipeline", dep_script)
            self.assertIn("enable_model_cpu_offload", dep_script)

    def test_v111_open_folder_defaults_to_outputs_and_secrets_are_masked(self) -> None:
        import os
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as tmpd:
            app, _rm, cfg = create_app(app_root=Path(tmpd), adapter_override=RichStubAdapter())
            client = TestClient(app)

            # Save secrets via /api/config -> response must mask plaintext and set has_* flags
            r_save = client.post("/api/config", json={
                "civitai_api_key": "mock_civitai_secret_val",
                "hf_token": "mock_hf_secret_val",
                "pro_idle_stop_minutes": 10,
            })
            self.assertEqual(r_save.status_code, 200)
            saved_ui = r_save.json()["config"]
            self.assertNotIn("civitai_api_key", saved_ui)
            self.assertNotIn("hf_token", saved_ui)
            self.assertTrue(saved_ui["has_civitai_api_key"])
            self.assertTrue(saved_ui["has_hf_token"])

            # Subsequent save with empty secret strings must preserve stored secrets
            r_save2 = client.post("/api/config", json={
                "civitai_api_key": "",
                "hf_token": "",
                "free_idle_stop_minutes": 25,
            })
            self.assertEqual(r_save2.status_code, 200)
            self.assertEqual(cfg["civitai_api_key"], "mock_civitai_secret_val")
            self.assertEqual(cfg["hf_token"], "mock_hf_secret_val")
            self.assertEqual(cfg["free_idle_stop_minutes"], 25)
            self.assertEqual(cfg["pro_idle_stop_minutes"], 10)

            # /api/bootstrap must not leak plaintext secrets
            boot_cfg = client.get("/api/bootstrap").json()["config"]
            self.assertNotIn("civitai_api_key", boot_cfg)
            self.assertNotIn("hf_token", boot_cfg)
            self.assertTrue(boot_cfg["has_civitai_api_key"])

            # /api/system/open-folder with empty path must target data/outputs (not data/gallery)
            with patch("subprocess.Popen") as mock_popen:
                r_open = client.post("/api/system/open-folder", json={})
                self.assertEqual(r_open.status_code, 200)
                if os.name == "nt":
                    opened_path = Path(r_open.json()["path"]).resolve()
                    self.assertEqual(opened_path, (Path(tmpd) / "data" / "outputs").resolve())
                    self.assertTrue(mock_popen.called)

    def test_v111_sdcpp_chunked_drive_reattach_order_and_multipart_edits(self) -> None:
        import ast
        from core.engine_base import GenerateRequest
        from core.engine_sdcpp import StableDiffusionCppEngine

        eng = StableDiffusionCppEngine()
        dep = eng.build_deploy_script({
            "deploy_id": "d-111",
            "sd_server_port": 8088,
            "model_spec": {"mode": "checkpoint", "checkpoint_repo": "org/m", "checkpoint_file": "m.safetensors"},
        })
        ast.parse(dep)
        # Chunked upload (no full fh.read() in DriveRestClient.upload_file)
        self.assertIn("Content-Range", dep)
        self.assertIn("he.code == 308", dep)
        # prev_status must be loaded BEFORE the first write_status("booting", ...)
        idx_prev = dep.find("prev_status = json.loads(STATUS_FILE.read_text")
        idx_boot = dep.find('write_status("booting"')
        self.assertGreater(idx_prev, 0)
        self.assertLess(idx_prev, idx_boot)

        # img2img / inpaint / edit must all use native JSON /sdcpp/v1/img_gen (ref_images=[] on inpaint)
        req_edit = GenerateRequest(
            prompt="change background to beach",
            mode="inpaint",
            init_image_b64="aW5pdA==",
            mask_image_b64="bWFzaw==",
            strength=0.65,
        )
        gen_code = eng.build_generate_code(req_edit, {"sd_server_port": 8088}, "/tmp/out.png")
        ast.parse(gen_code)
        self.assertIn("/sdcpp/v1/img_gen", gen_code)
        self.assertIn('"init_image"', gen_code)
        self.assertIn('"mask_image"', gen_code)
        self.assertIn('"ref_images": []', gen_code)
        self.assertNotIn("/v1/images/edits", gen_code)

    def test_v111_diffusers_gguf_guard_img2img_and_shared_telemetry(self) -> None:
        import ast
        from core.engine_base import GenerateRequest
        from core.engine_comfy_diffusers import ComfyHeadlessEngine, DiffusersZeroBuildEngine
        from core.engine_sdcpp import StableDiffusionCppEngine

        stub = RichStubAdapter()
        with tempfile.TemporaryDirectory() as tmpd:
            rm = RuntimeManager(adapter=stub, data_dir=Path(tmpd), cfg={})
            # Diffusers + GGUF scenario must be rejected up front before GPU acquisition
            with self.assertRaises(ValueError):
                rm.build_deploy_plan({
                    "mode": "free",
                    "accounts": ["free_a"],
                    "scenario_id": "z-image-turbo",
                    "warmup_mode": "diffusers_zero_build",
                })

        diff_eng = DiffusersZeroBuildEngine()
        dep_code = diff_eng.build_deploy_script({
            "deploy_id": "d-diff",
            "diffusers_port": 8090,
            "model_spec": {"mode": "checkpoint", "checkpoint_repo": "org/m", "checkpoint_file": "m.safetensors"},
        })
        ast.parse(dep_code)
        self.assertIn("AutoPipelineForImage2Image", dep_code)
        self.assertIn("AutoPipelineForInpainting", dep_code)
        gen_code = diff_eng.build_generate_code(
            GenerateRequest(prompt="test", mode="img2img", init_image_b64="aW5pdA==", strength=0.6),
            {"diffusers_port": 8090},
            "/tmp/out.png",
        )
        ast.parse(gen_code)
        self.assertIn("init_image_b64", gen_code)

        # All 3 engines must share nvidia-smi + /proc/meminfo hardware telemetry probe
        for eng in (StableDiffusionCppEngine(), ComfyHeadlessEngine(), diff_eng):
            probe = eng.build_health_probe_code({"sd_server_port": 8088, "comfy_port": 8188, "diffusers_port": 8090})
            ast.parse(probe)
            self.assertIn("nvidia-smi", probe)
            self.assertIn("/proc/meminfo", probe)

    def test_v111_cancel_after_acquire_releases_node_and_dead_pid_probe(self) -> None:
        class CancelRaceStub:
            def __init__(self) -> None:
                self.stopped: list[tuple[str, str]] = []
                self.rm_ref = None

            def adopt_runtime(self, **_kw):
                return {"adopted": False}

            def create_runtime(self, **kw):
                # Simulate user clicking cancel right as create_runtime succeeds
                if self.rm_ref is not None:
                    self.rm_ref._deploy_cancel_event.set()
                return {"ok": True, "account": kw["account"]}

            def stop_runtime(self, **kw):
                self.stopped.append((str(kw.get("account") or ""), str(kw.get("session_name") or "")))
                return {"ok": True}

            def exec_code(self, **_kw):
                return {"status": "ok", "stdout": ""}

            def close(self) -> None:
                pass

        stub = CancelRaceStub()
        with tempfile.TemporaryDirectory() as tmpd:
            rm = RuntimeManager(adapter=stub, data_dir=Path(tmpd), cfg={"deploy_poll_interval_sec": 0.05})
            stub.rm_ref = rm
            rm.start_deploy({"mode": "free", "accounts": ["free_a"], "scenario_id": "z-image-turbo"})
            if rm._deploy_thread:
                rm._deploy_thread.join(timeout=3.0)
            self.assertIn(("free_a", "image-studio"), stub.stopped)

        # Verify dead-worker PID detection is wired in _launch_and_poll_remote_deploy
        seen_codes: list[str] = []

        class DeadPidStub:
            def adopt_runtime(self, **_kw):
                return {"adopted": True, "session_name": "image-studio"}

            def exec_code(self, **kw):
                code = str(kw.get("code") or "")
                seen_codes.append(code)
                if "DEPLOY_LAUNCHED:" in code:
                    return {"status": "ok", "stdout": 'DEPLOY_LAUNCHED:{"pid": 99999}'}
                return {
                    "status": "ok",
                    "stdout": 'DEPLOY_STATUS:{"stage":"failed","progress":0,"message":"远端部署进程意外退出","error":"OOMKilled"}',
                }

            def stop_runtime(self, **_kw):
                return {"ok": True}

            def close(self) -> None:
                pass

        with tempfile.TemporaryDirectory() as tmpd:
            rm2 = RuntimeManager(adapter=DeadPidStub(), data_dir=Path(tmpd), cfg={"deploy_poll_interval_sec": 0.05})
            rm2.start_deploy({"mode": "free", "accounts": ["free_a"], "scenario_id": "z-image-turbo"})
            if rm2._deploy_thread:
                rm2._deploy_thread.join(timeout=3.0)
            self.assertEqual(rm2.get_public_status()["stage"], "failed")
            self.assertTrue(any("deploy_worker.pid" in c for c in seen_codes))
            self.assertTrue(any("/proc/" in c for c in seen_codes))

    def test_v112_sdcpp_compile_trim_and_extended_timeout(self) -> None:
        import ast
        from core.engine_sdcpp import StableDiffusionCppEngine

        eng = StableDiffusionCppEngine()
        script = eng.build_deploy_script({
            "deploy_id": "d-trim",
            "warmup_mode": "source_compile",
            "sd_server_port": 8088,
            "model_spec": {"mode": "checkpoint", "checkpoint_repo": "org/m", "checkpoint_file": "m.safetensors"},
        })
        ast.parse(script)
        # CMake must trim unnecessary GGML quant-FA templates, tests, examples and build only sd-server
        self.assertIn("-DGGML_CUDA_FA_ALL_QUANTS=OFF", script)
        self.assertIn("-DGGML_BUILD_TESTS=OFF", script)
        self.assertIn("-DGGML_BUILD_EXAMPLES=OFF", script)
        self.assertIn('shutil.which("ninja")', script)
        self.assertIn('["cmake", "--build", ".", "--target", "sd-server"', script)
        self.assertNotIn('"sd-server", "sd-cli"', script)

        # Timeout policy: sd-cpp gets >= 2700s (45m) default for first-time 2-core T4 compile, diffusers gets 1200s, explicit cfg wins
        stub = RichStubAdapter()
        with tempfile.TemporaryDirectory() as tmpd:
            rm = RuntimeManager(adapter=stub, data_dir=Path(tmpd), cfg={})
            self.assertGreaterEqual(rm._resolve_deploy_timeout_sec({"engine": "sd-cpp"}), 2700.0)
            self.assertEqual(rm._resolve_deploy_timeout_sec({"engine": "diffusers"}), 1200.0)
            rm_custom = RuntimeManager(adapter=stub, data_dir=Path(tmpd), cfg={"deploy_timeout_sec": 300})
            self.assertEqual(rm_custom._resolve_deploy_timeout_sec({"engine": "sd-cpp"}), 300.0)

    def test_v113_p0_p1_fixes_env_config_status_cleanup_and_cancel(self) -> None:
        import ast
        from fastapi.testclient import TestClient
        from core.engine_comfy_diffusers import ComfyHeadlessEngine, DiffusersZeroBuildEngine
        from core.engine_sdcpp import StableDiffusionCppEngine

        # 1) /api/runtime/status exposes server_pid/build_id/build_stale, and /api/runtime/deploy validates BEFORE saving & keeps non-empty prebuilt URL
        stub = RichStubAdapter()
        with tempfile.TemporaryDirectory() as tmpd:
            root = Path(tmpd)
            app, _rm, cfg = create_app(app_root=root, adapter_override=stub)
            orig_tpl = cfg["prebuilt_release_url_template"]
            self.assertTrue(orig_tpl.startswith("https://"))
            client = TestClient(app)

            st_res = client.get("/api/runtime/status?since_seq=0").json()
            self.assertIn("server_pid", st_res)
            self.assertIn("build_id", st_res)
            self.assertIn("build_stale", st_res)

            # Invalid Diffusers + GGUF combo must fail 400 WITHOUT overwriting config.json or prebuilt_release_url_template
            bad = client.post("/api/runtime/deploy", json={
                "mode": "free",
                "accounts": ["free_a"],
                "scenario_id": "z-image-turbo",
                "warmup_mode": "diffusers_zero_build",
                "prebuilt_release_url_template": "",
            })
            self.assertEqual(bad.status_code, 400)
            self.assertEqual(cfg["prebuilt_release_url_template"], orig_tpl)
            self.assertNotEqual(cfg.get("warmup_mode"), "diffusers_zero_build")

            # Empty prebuilt_release_url_template on /api/config must also preserve existing non-empty URL
            cfg_res = client.post("/api/config", json={"prebuilt_release_url_template": ""}).json()
            self.assertEqual(cfg_res["config"]["prebuilt_release_url_template"], orig_tpl)

        # 2) sd-cpp script: _cuda_env system-first + nvidia/*/lib fallback, Popen(env=_cuda_env()), cross-engine cleanup, CMake keeps reason_tag
        sd_script = StableDiffusionCppEngine().build_deploy_script({
            "deploy_id": "d-113",
            "warmup_mode": "release_first",
            "sd_server_port": 8088,
            "model_spec": {"mode": "checkpoint", "checkpoint_repo": "org/m", "checkpoint_file": "m.safetensors"},
        })
        ast.parse(sd_script)
        self.assertIn("/usr/lib64-nvidia", sd_script)
        self.assertIn("nvidia/*/lib", sd_script)
        self.assertIn("env=_cuda_env()", sd_script)
        self.assertIn("diffusers_server:app", sd_script)
        self.assertIn("ComfyUI/main.py", sd_script)
        self.assertIn("构建环境（已裁剪无关量化模板与测试）...{reason_tag}", sd_script)

        # 3) Diffusers & ComfyUI scripts: cross-engine cleanup + finally removes .drive_auth.json
        for eng in (ComfyHeadlessEngine(), DiffusersZeroBuildEngine()):
            s = eng.build_deploy_script({
                "deploy_id": "d-other",
                "comfy_port": 8188,
                "diffusers_port": 8090,
                "model_spec": {"mode": "checkpoint", "checkpoint_repo": "org/m", "checkpoint_file": "m.safetensors"},
            })
            ast.parse(s)
            self.assertIn("sd-server", s)
            self.assertIn(".drive_auth.json", s)

        # 4) RuntimeManager._deploy_loop must not enter queued when cancelled during acquire exception
        class CancelExcStub:
            def __init__(self) -> None:
                self.rm_ref = None

            def adopt_runtime(self, **_kw):
                return {"adopted": False}

            def create_runtime(self, **_kw):
                if self.rm_ref is not None:
                    self.rm_ref._deploy_cancel_event.set()
                raise RuntimeError("部署已取消")

            def stop_runtime(self, **_kw):
                return {"ok": True}

            def close(self) -> None:
                pass

        c_stub = CancelExcStub()
        with tempfile.TemporaryDirectory() as tmpd:
            rm_c = RuntimeManager(adapter=c_stub, data_dir=Path(tmpd), cfg={"queue_retry_interval_sec": 5})
            c_stub.rm_ref = rm_c
            rm_c.start_deploy({"mode": "free", "accounts": ["free_a"], "scenario_id": "z-image-turbo", "queue_retry_on_no_gpu": True})
            if rm_c._deploy_thread:
                rm_c._deploy_thread.join(timeout=3.0)
            self.assertNotEqual(rm_c.get_public_status()["stage"], "queued")

        # 5) bridge_worker_cli adopt_runtime prunes zombie local sessions missing from remote assignments
        from core.bridge_worker_cli import _prune_stale_local_sessions

        removed: list[tuple[str, str]] = []

        class _FakeSession:
            def __init__(self, endpoint: str, session_name: str) -> None:
                self.endpoint = endpoint
                self.session_name = session_name

        class _FakeRemote:
            def __init__(self, endpoint: str) -> None:
                self.endpoint = endpoint

        class _FakeRepo:
            def remove_session(self, acct: str, sess_name: str):
                removed.append((acct, sess_name))

        class _FakeSvc:
            repo = _FakeRepo()

        kept = _prune_stale_local_sessions(
            _FakeSvc(),
            "acct_a",
            [_FakeRemote("ep-live")],
            [_FakeSession("ep-dead", "image-studio"), _FakeSession("ep-live", "image-studio-2")],
        )
        self.assertEqual([s.endpoint for s in kept], ["ep-live"])
        self.assertEqual(removed, [("acct_a", "image-studio")])

    def test_v114_diffusers_quality_speed_and_nsfw_presets(self) -> None:
        import ast
        from core.engine_base import GenerateRequest
        from core.engine_comfy_diffusers import DiffusersZeroBuildEngine
        from core.model_catalog import get_scenario, list_scenarios

        ids = {s["id"] for s in list_scenarios()}
        self.assertIn("cyberrealistic-xl-nsfw", ids)
        real_sc = get_scenario("cyberrealistic-xl-nsfw")
        self.assertEqual(real_sc["model_spec"]["checkpoint_repo"], "cyberdelia/CyberRealisticXL")
        self.assertEqual(real_sc["model_spec"]["checkpoint_file"], "CyberRealisticXLPlay_V10.0_FP16.safetensors")
        self.assertTrue(real_sc["uncensored"])

        anime_sc = get_scenario("illustrious-xl-uncensored")
        self.assertEqual(anime_sc["model_spec"]["checkpoint_repo"], "IbarakiDouji/WAI-NSFW-illustrious-SDXL")
        self.assertEqual(anime_sc["model_spec"]["checkpoint_file"], "waiIllustriousSDXL_v160.safetensors")
        self.assertEqual(anime_sc.get("clip_skip"), 2)

        eng = DiffusersZeroBuildEngine()
        dep = eng.build_deploy_script({
            "deploy_id": "d-114",
            "diffusers_port": 8090,
            "offload_to_cpu": False,
            "clip_skip": 2,
            "model_spec": anime_sc["model_spec"],
        })
        ast.parse(dep)
        self.assertIn("EulerAncestralDiscreteScheduler", dep)
        self.assertIn("DPMSolverMultistepScheduler", dep)
        self.assertIn("use_karras_sigmas=True", dep)
        self.assertIn("CIS_OFFLOAD_TO_CPU", dep)
        self.assertIn("clip_skip", dep)

        gen = eng.build_generate_code(
            GenerateRequest(prompt="1girl, masterpiece", sampler="dpm++2m", width=896, height=1152, steps=24),
            {"diffusers_port": 8090, "clip_skip": 2},
            "/tmp/out.png",
        )
        ast.parse(gen)
        self.assertIn('"sampler": "dpm++2m"', gen)
        self.assertIn('"clip_skip": 2', gen)

    def test_v114_moss_image_slots_and_diffusers_long_prompt(self) -> None:
        import ast
        from core.engine_base import GenerateRequest
        from core.engine_comfy_diffusers import DiffusersZeroBuildEngine, _DIFFUSERS_SERVER_SOURCE
        from core.engine_sdcpp import StableDiffusionCppEngine, build_sdcpp_cli_args
        from core.model_catalog import assess_vram_fit, get_scenario, list_scenarios

        # 1) Both moss-image-sft (Scheme A) and moss-image-edit (Scheme B) exist with valid prompt_lang on all scenarios
        scenarios = list_scenarios()
        ids = {s["id"] for s in scenarios}
        self.assertIn("moss-image-sft", ids)
        self.assertIn("moss-image-edit", ids)
        for sc in scenarios:
            self.assertIn(sc.get("prompt_lang"), {"bilingual_llm", "english_clip"})

        moss_a = get_scenario("moss-image-sft")
        self.assertEqual(moss_a["prompt_lang"], "bilingual_llm")
        self.assertEqual(moss_a["model_spec"]["tokenizer_repo"], "OpenMOSS-Team/MOSS-Image-Base")
        self.assertEqual(moss_a["model_spec"]["tokenizer_file"], "tokenizer/tokenizer.json")
        self.assertEqual(assess_vram_fit(moss_a["estimated_vram_gib"], "T4")["level"], "comfortable")

        moss_b = get_scenario("moss-image-edit")
        self.assertTrue(moss_b["capabilities"]["edit"])
        self.assertEqual(moss_b["model_spec"]["llm_vision_repo"], "unsloth/Qwen3.5-9B-GGUF")
        self.assertEqual(moss_b["model_spec"]["llm_vision_file"], "mmproj-BF16.gguf")
        self.assertEqual(moss_b["model_spec"]["edit_lora_name"], "armV5-moss-edit-lora")

        # 2) sd-cpp CLI & deploy script support --tokenizer, --llm_vision, small JSON min_bytes=1024, and edit_lora auto-injection
        args = build_sdcpp_cli_args({
            "sd_server_port": 8088,
            "model_mode": "diffusion_model",
            "vae_path": True,
            "llm_path": True,
            "tokenizer_path": True,
            "llm_vision_path": True,
            "lora_dir": True,
        })
        self.assertIn("--tokenizer", args)
        self.assertIn("{TOKENIZER_PATH}", args)
        self.assertIn("--llm_vision", args)
        self.assertIn("{LLM_VISION_PATH}", args)

        sd_eng = StableDiffusionCppEngine()
        dep_code = sd_eng.build_deploy_script({
            "deploy_id": "d-moss",
            "warmup_mode": "release_first",
            "sd_server_port": 8088,
            "offload_to_cpu": True,
            "model_spec": moss_b["model_spec"],
        })
        ast.parse(dep_code)
        self.assertIn("tokenizer_repo", dep_code)
        self.assertIn("llm_vision_repo", dep_code)
        self.assertIn("edit_lora_repo", dep_code)
        self.assertIn("min_bytes=1024", dep_code)

        edit_code = sd_eng.build_generate_code(
            GenerateRequest(prompt="把衣服换成金色薄纱", mode="edit", init_image_b64="aW5pdA=="),
            {"sd_server_port": 8088, "model_spec": moss_b["model_spec"]},
            "/tmp/out.png",
        )
        ast.parse(edit_code)
        self.assertIn("armV5-moss-edit-lora.safetensors", edit_code)
        self.assertIn('"lora"', edit_code)
        self.assertNotIn("<lora:armV5-moss-edit-lora", edit_code)

        # 3) Diffusers long-prompt chunking & (word:weight) emphasis parser
        diff_eng = DiffusersZeroBuildEngine()
        diff_dep = diff_eng.build_deploy_script({
            "deploy_id": "d-diff-long",
            "diffusers_port": 8090,
            "model_spec": get_scenario("illustrious-xl-uncensored")["model_spec"],
        })
        ast.parse(diff_dep)
        self.assertIn("_parse_prompt_weights", _DIFFUSERS_SERVER_SOURCE)
        self.assertIn("_encode_sdxl_long_prompt", _DIFFUSERS_SERVER_SOURCE)
        self.assertIn("prompt_embeds", _DIFFUSERS_SERVER_SOURCE)

        # Unit-test the pure weight parser function directly from _DIFFUSERS_SERVER_SOURCE
        ns: dict = {}
        tree = ast.parse(_DIFFUSERS_SERVER_SOURCE)
        fn_nodes = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_parse_prompt_weights"]
        self.assertEqual(len(fn_nodes), 1)
        exec(compile(ast.Module(body=fn_nodes, type_ignores=[]), "<diffusers>", "exec"), ns)
        parsed = ns["_parse_prompt_weights"]("masterpiece, (ahegao:1.3), [blurry], (golden palace)")
        self.assertTrue(any(txt.strip() == "ahegao" and abs(w - 1.3) < 1e-6 for txt, w in parsed))
        self.assertTrue(any(txt.strip() == "blurry" and w < 1.0 for txt, w in parsed))
        self.assertTrue(any(txt.strip() == "golden palace" and abs(w - 1.1) < 1e-6 for txt, w in parsed))

        # 4) Frontend HTML contains dynamic promptLangLabel
        html_path = Path(__file__).resolve().parent.parent / "src" / "static" / "index.html"
        self.assertIn('id="promptLangLabel"', html_path.read_text(encoding="utf-8"))

    def test_v115_poll_tolerates_transient_bridge_timeout_and_keeps_remote_fail_fast(self) -> None:
        from core.bridge_adapter import BridgeAdapterError
        from core.runtime_manager import RuntimeManager

        class _FlakyPollAdapter:
            def __init__(self, responses):
                self._responses = list(responses)
                self.calls = 0

            def exec_code(self, **kwargs):
                self.calls += 1
                if self.calls == 1:
                    return {"status": "ok", "stdout": 'DEPLOY_LAUNCHED:{"pid": 1234}\n'}
                item = self._responses.pop(0)
                if isinstance(item, Exception):
                    raise item
                return item

        with tempfile.TemporaryDirectory() as tmp:
            # Case A: 2 transient BridgeAdapterError timeouts (subclass of RuntimeError) then ready -> MUST succeed
            adapter_ok = _FlakyPollAdapter([
                BridgeAdapterError("ColabBridgeError: Timeout waiting for output: no message from the kernel for 30s."),
                BridgeAdapterError("ColabBridgeError: Timeout waiting for output: no message from the kernel for 30s."),
                {"status": "ok", "stdout": 'DEPLOY_STATUS:{"deploy_id":"d1","stage":"ready","progress":100,"message":"ok"}\n'},
            ])
            mgr = RuntimeManager(adapter=adapter_ok, data_dir=Path(tmp), cfg={"deploy_poll_interval_sec": 0.05})
            mgr._launch_and_poll_remote_deploy(
                deploy_code="print('ok')",
                plan={"deploy_id": "d1", "engine": "sd-cpp"},
                acc="acct_a",
                sess="image-studio",
                gen=mgr._deploy_gen,
                cancel_ev=threading.Event(),
            )
            self.assertEqual(mgr.get_public_status()["stage"], "ready")
            self.assertEqual(adapter_ok.calls, 4)

            # Case B: genuine remote stage=='failed' MUST still fail immediately
            adapter_fail = _FlakyPollAdapter([
                {"status": "ok", "stdout": 'DEPLOY_STATUS:{"deploy_id":"d2","stage":"failed","progress":0,"error":"OOM"}\n'},
            ])
            mgr2 = RuntimeManager(adapter=adapter_fail, data_dir=Path(tmp), cfg={"deploy_poll_interval_sec": 0.05})
            with self.assertRaises(RuntimeError) as ctx:
                mgr2._launch_and_poll_remote_deploy(
                    deploy_code="print('ok')",
                    plan={"deploy_id": "d2", "engine": "sd-cpp"},
                    acc="acct_a",
                    sess="image-studio",
                    gen=mgr2._deploy_gen,
                    cancel_ev=threading.Event(),
                )
            self.assertIn("OOM", str(ctx.exception))
            self.assertEqual(adapter_fail.calls, 2)

            # Case C: 6 consecutive BridgeAdapterError timeouts MUST abort instead of hanging forever
            adapter_dead = _FlakyPollAdapter([
                BridgeAdapterError("ColabBridgeError: Timeout waiting for output: no message from the kernel for 30s.")
                for _ in range(8)
            ])
            mgr3 = RuntimeManager(adapter=adapter_dead, data_dir=Path(tmp), cfg={"deploy_poll_interval_sec": 0.05})
            with self.assertRaises(RuntimeError) as ctx3:
                mgr3._launch_and_poll_remote_deploy(
                    deploy_code="print('ok')",
                    plan={"deploy_id": "d3", "engine": "sd-cpp"},
                    acc="acct_a",
                    sess="image-studio",
                    gen=mgr3._deploy_gen,
                    cancel_ev=threading.Event(),
                )
            self.assertIn("连续", str(ctx3.exception))
            self.assertEqual(adapter_dead.calls, 7)

    def test_v115_pornmaster_moss_turbo_v3_and_sdcpp_tuning(self) -> None:
        import ast
        from core.engine_sdcpp import StableDiffusionCppEngine, build_sdcpp_cli_args
        from core.model_catalog import get_scenario, list_scenarios
        from core.runtime_manager import RuntimeManager

        ids = {s["id"] for s in list_scenarios()}
        self.assertIn("pornmaster-moss-turbo-v3", ids)
        pm = get_scenario("pornmaster-moss-turbo-v3")
        self.assertEqual(pm["default_steps"], 8)
        self.assertEqual(pm["default_cfg"], 1.0)
        self.assertEqual(pm["default_sampler"], "euler")
        self.assertEqual(pm["default_scheduler"], "simple")
        self.assertEqual(pm["default_flow_shift"], 5.0)
        self.assertTrue(pm.get("requires_civitai_key"))
        self.assertEqual(pm["model_spec"]["diffusion_filename"], "PornMaster_Moss_MIX_Turbo_V3_int8_convrot.safetensors")

        with tempfile.TemporaryDirectory() as tmp:
            mgr = RuntimeManager(adapter=object(), data_dir=Path(tmp), cfg={})
            # Pre-deploy guard: missing Civitai key MUST raise clear ValueError
            with self.assertRaises(ValueError) as ctx:
                mgr.build_deploy_plan({
                    "mode": "free",
                    "gpu": "T4",
                    "scenario_id": "pornmaster-moss-turbo-v3",
                    "accounts": ["acct_a"],
                })
            self.assertIn("Civitai API Key", str(ctx.exception))

            # With Civitai key: plan succeeds and propagates scheduler=simple + flow_shift=5.0
            plan_pm = mgr.build_deploy_plan({
                "mode": "free",
                "gpu": "T4",
                "scenario_id": "pornmaster-moss-turbo-v3",
                "accounts": ["acct_a"],
                "civitai_api_key": "test-key-123",
            })
            self.assertEqual(plan_pm["scheduler"], "simple")
            self.assertEqual(plan_pm["flow_shift"], 5.0)
            self.assertEqual(plan_pm["cache_mode"], "")

            # MOSS SFT propagates sgm_uniform + flow_shift=4.0 + spectrum when enabled, disables cache when False
            plan_sft_on = mgr.build_deploy_plan({
                "mode": "free",
                "gpu": "T4",
                "scenario_id": "moss-image-sft",
                "accounts": ["acct_a"],
                "enable_dit_cache": True,
            })
            self.assertEqual(plan_sft_on["scheduler"], "sgm_uniform")
            self.assertEqual(plan_sft_on["flow_shift"], 4.0)
            self.assertEqual(plan_sft_on["cache_mode"], "spectrum")
            self.assertEqual(plan_sft_on["cache_option"], "warmup=4,stop=0.9")

            plan_sft_off = mgr.build_deploy_plan({
                "mode": "free",
                "gpu": "T4",
                "scenario_id": "moss-image-sft",
                "accounts": ["acct_a"],
                "enable_dit_cache": False,
            })
            self.assertEqual(plan_sft_off["cache_mode"], "")

        cli_args = build_sdcpp_cli_args({
            "sd_server_port": 8088,
            "model_mode": "diffusion_model",
            "vae_path": True,
            "llm_path": True,
            "tokenizer_path": True,
            "diffusion_fa": True,
            "offload_to_cpu": True,
            "scheduler": "simple",
            "sigmas": "qwen-image-2.1-turbo",
            "flow_shift": 5.0,
            "cache_mode": "easycache",
            "cache_option": "threshold=0.2",
        })
        self.assertIn("--attn-type", cli_args)
        self.assertIn("off,diffusion=flash", cli_args)
        self.assertNotIn("--diffusion-fa", cli_args)
        self.assertIn("--scheduler", cli_args)
        self.assertIn("simple", cli_args)
        self.assertIn("--sigmas", cli_args)
        self.assertIn("qwen-image-2.1-turbo", cli_args)
        self.assertIn("--flow-shift", cli_args)
        self.assertIn("5", cli_args)
        self.assertIn("--cache-mode", cli_args)
        self.assertIn("easycache", cli_args)

        dep_script = StableDiffusionCppEngine().build_deploy_script(plan_pm)
        ast.parse(dep_script)
        self.assertIn("text/html", dep_script)
        self.assertIn("preferred_name", dep_script)
        self.assertIn("cli_sig", dep_script)

    def test_v115_dual_track_prompt_optimizer_and_api(self) -> None:
        import json
        from unittest.mock import patch
        from fastapi.testclient import TestClient
        from core.model_catalog import get_scenario
        from core.prompt_optimizer import optimize_prompt
        from main import create_app

        # 1) Track A offline: MOSS / PornMaster Chinese single-frame + face + limb pose + empty negative
        pm = get_scenario("pornmaster-moss-turbo-v3")
        res_zh = optimize_prompt("女奥特曼被怪兽凌辱高潮", scenario=pm, style="anime_cg", shot="full_body")
        self.assertEqual(res_zh["engine"], "offline")
        self.assertIn("单幅完整高清插画", res_zh["prompt"])
        self.assertIn("银红战衣女战士被怪兽凌辱高潮", res_zh["prompt"])
        self.assertIn("全身仅一个人类女性头部", res_zh["prompt"])
        self.assertIn("潮红", res_zh["prompt"])
        self.assertEqual(res_zh["negative_prompt"], "")

        # 2) Track A offline: SDXL English weighted tags + non-empty negative
        sdxl = get_scenario("illustrious-xl-uncensored")
        res_en = optimize_prompt("女奥特曼被怪兽凌辱高潮，阿黑颜", scenario=sdxl, style="anime_cg")
        self.assertEqual(res_en["engine"], "offline")
        self.assertIn("masterpiece", res_en["prompt"].lower())
        self.assertIn("ahegao", res_en["prompt"].lower())
        self.assertIn("ultraman", res_en["prompt"].lower())
        self.assertTrue(len(res_en["negative_prompt"]) > 20)

        # 3) Track A offline: Edit mode
        edit_sc = get_scenario("moss-image-edit")
        res_edit = optimize_prompt("把战衣换成半透明金色薄纱", scenario=edit_sc, mode="edit")
        self.assertIn("保持原图人物五官特征", res_edit["prompt"])
        self.assertEqual(res_edit["negative_prompt"], "")

        # 4) Track B LLM success + automatic fallback on refusal/network error
        class _FakeResp:
            def __init__(self, payload_dict):
                self._raw = json.dumps(payload_dict).encode("utf-8")

            def read(self):
                return self._raw

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        llm_cfg = {"enabled": True, "base_url": "http://127.0.0.1:11434/v1", "model": "qwen2.5:14b", "api_key": ""}
        ok_body = {
            "choices": [{
                "message": {
                    "content": json.dumps({"prompt": "单幅精细中文扩写结果", "negative_prompt": "ignored", "notes": "已深度润色"})
                }
            }]
        }
        with patch("core.prompt_optimizer.urllib.request.urlopen", return_value=_FakeResp(ok_body)):
            res_llm = optimize_prompt("女奥特曼", scenario=pm, llm_cfg=llm_cfg)
        self.assertEqual(res_llm["engine"], "llm")
        self.assertEqual(res_llm["prompt"], "单幅精细中文扩写结果")
        self.assertEqual(res_llm["negative_prompt"], "")

        refusal_body = {"choices": [{"message": {"content": "I'm sorry, I can't generate explicit sexual content."}}]}
        with patch("core.prompt_optimizer.urllib.request.urlopen", return_value=_FakeResp(refusal_body)):
            res_fb = optimize_prompt("女奥特曼被怪兽凌辱高潮", scenario=pm, llm_cfg=llm_cfg)
        self.assertEqual(res_fb["engine"], "offline_fallback")
        self.assertIn("单幅完整高清插画", res_fb["prompt"])

        # 5) FastAPI endpoint & secret masking + UI controls
        with tempfile.TemporaryDirectory() as tmp:
            app, _mgr, _cfg = create_app(app_root=Path(tmp), adapter_override=object())
            client = TestClient(app)
            r_cfg = client.post("/api/config", json={
                "prompt_llm_enabled": True,
                "prompt_llm_base_url": "http://127.0.0.1:11434/v1",
                "prompt_llm_model": "dolphin-llama3",
                "prompt_llm_api_key": "sk-secret-xyz",
                "enable_dit_cache": True,
            })
            self.assertEqual(r_cfg.status_code, 200)
            safe_cfg = r_cfg.json()["config"]
            self.assertTrue(safe_cfg["has_prompt_llm_api_key"])
            self.assertNotIn("prompt_llm_api_key", safe_cfg)

            # Disable LLM and verify POST /api/prompt/optimize works cleanly offline
            client.post("/api/config", json={"prompt_llm_enabled": False})
            r_opt = client.post("/api/prompt/optimize", json={
                "prompt": "女奥特曼被怪兽凌辱高潮",
                "scenario_id": "pornmaster-moss-turbo-v3",
                "style": "anime_cg",
            })
            self.assertEqual(r_opt.status_code, 200)
            body = r_opt.json()
            self.assertTrue(body["ok"])
            self.assertEqual(body["engine"], "offline")
            self.assertIn("单幅完整高清插画", body["prompt"])

        html = (Path(__file__).resolve().parent.parent / "src" / "static" / "index.html").read_text(encoding="utf-8")
        for dom_id in ("btnOptimizePrompt", "btnUndoOptimize", "civitaiGuideBanner", "enableDitCacheCheck", "promptLlmDrawer"):
            self.assertIn(dom_id, html)

    def test_v116_parallel_dl_async_drive_diffusers_perf_and_cleanup(self) -> None:
        import ast
        from core.engine_base import GenerateRequest, build_common_health_probe_code
        from core.engine_comfy_diffusers import DiffusersZeroBuildEngine
        from core.engine_sdcpp import StableDiffusionCppEngine
        from core.remote_drive_helper import DRIVE_MAX_UPLOAD_BYTES, get_drive_rest_client_code
        from core.runtime_manager import RuntimeManager

        # 1) Shared headless Drive helper with raised 10 GiB cap + quota check + detached uploader
        self.assertEqual(DRIVE_MAX_UPLOAD_BYTES, 10 * 1024 * 1024 * 1024)
        drv_src = get_drive_rest_client_code()
        ast.parse(drv_src)
        self.assertIn("storageQuota", drv_src)
        self.assertIn("spawn_async_drive_uploader", drv_src)
        self.assertIn("drive_sync_status.json", drv_src)
        self.assertIn(".drive_upload_auth.json", drv_src)
        self.assertNotIn("google.colab", drv_src)
        self.assertNotIn("drive.mount", drv_src)

        # 2) sd-cpp deploy script: parallel download, move (no copy2 double disk), async Drive, thread-safe status
        sd_plan = {
            "mode": "free",
            "gpu": "T4",
            "engine": "sd-cpp",
            "drive_cache_enabled": True,
            "sd_server_port": 8088,
            "model_spec": {
                "mode": "diffusion_model",
                "diffusion_repo": "molbal/MOSS-Image-GGUF",
                "diffusion_file": "moss_image_sft_turbo-Q4_K_M.gguf",
                "vae_repo": "Comfy-Org/MOSS-Image",
                "vae_file": "vae/flux2-vae.safetensors",
                "llm_repo": "unsloth/Qwen3.5-9B-GGUF",
                "llm_file": "Qwen3.5-9B-IQ4_XS.gguf",
                "tokenizer_repo": "OpenMOSS-Team/MOSS-Image-Base",
                "tokenizer_file": "tokenizer/tokenizer.json",
            },
        }
        sd_script = StableDiffusionCppEngine().build_deploy_script(sd_plan)
        ast.parse(sd_script)
        self.assertIn("ThreadPoolExecutor", sd_script)
        self.assertIn("spawn_async_drive_uploader", sd_script)
        self.assertIn("HF_HUB_ENABLE_HF_TRANSFER", sd_script)
        self.assertIn("DRIVE_AUTH_FILE.unlink()", sd_script)
        self.assertIn("threading.Lock", sd_script)
        self.assertIn("shutil.move", sd_script)
        self.assertNotIn("google.colab", sd_script)
        self.assertNotIn("drive.mount", sd_script)

        # 3) diffusers deploy script: skip pip if installed, channels_last, inference_mode, dynamic tiling, Drive cache, compress_level=1
        df_plan = {
            "mode": "free",
            "gpu": "T4",
            "engine": "diffusers",
            "drive_cache_enabled": True,
            "diffusers_port": 8090,
            "model_spec": {
                "mode": "checkpoint",
                "checkpoint_repo": "IbarakiDouji/WAI-NSFW-illustrious-SDXL",
                "checkpoint_file": "waiIllustriousSDXL_v160.safetensors",
            },
        }
        df_script = DiffusersZeroBuildEngine().build_deploy_script(df_plan)
        ast.parse(df_script)
        self.assertIn("find_spec", df_script)
        self.assertIn("channels_last", df_script)
        self.assertIn("inference_mode", df_script)
        self.assertIn("1024", df_script)
        self.assertIn("compress_level=1", df_script)
        self.assertIn("DriveRestClient", df_script)
        self.assertIn("spawn_async_drive_uploader", df_script)
        self.assertIn("DRIVE_AUTH_FILE.unlink()", df_script)
        self.assertNotIn("google.colab", df_script)
        self.assertNotIn("drive.mount", df_script)

        # 4) Zero-extra-RPC temp output cleanup in both generate scripts + drive_sync in health probe
        req = GenerateRequest(prompt="test prompt", width=768, height=1024, steps=8)
        sd_gen = StableDiffusionCppEngine().build_generate_code(req, {"sd_server_port": 8088}, "/content/colab_image_studio/out_new.png")
        df_gen = DiffusersZeroBuildEngine().build_generate_code(req, {"diffusers_port": 8090}, "/content/colab_image_studio/out_new.png")
        ast.parse(sd_gen)
        ast.parse(df_gen)
        self.assertIn("out_*.png", sd_gen)
        self.assertIn("out_*.png", df_gen)

        probe_src = build_common_health_probe_code("http://127.0.0.1:8088/v1/models")
        ast.parse(probe_src)
        self.assertIn("drive_sync_status.json", probe_src)
        self.assertIn('"drive_sync"', probe_src)

        # 5) RuntimeManager injects Drive auth for diffusers too + respects offload_policy
        class _DriveStub:
            def __init__(self) -> None:
                self.uploaded: list[str] = []

            def prepare_drive_cache(self, **_kw):
                return {"ok": True, "enabled": True, "access_token": "tok_x", "quota_project_id": "p1", "account": "drv_a"}

            def upload_file(self, *, remote_path: str, **_kw):
                self.uploaded.append(remote_path)
                return {"ok": True}

        with tempfile.TemporaryDirectory() as tmp:
            stub = _DriveStub()
            rm = RuntimeManager(adapter=stub, data_dir=Path(tmp), cfg={})
            rm._prepare_and_upload_drive_auth({"drive_cache_enabled": True, "engine": "diffusers", "drive_cache_account": "drv_a"}, "acc1", "sess1")
            self.assertIn("/content/colab_image_studio/.drive_auth.json", stub.uploaded)

            plan_auto_t4 = rm.build_deploy_plan({"mode": "free", "gpu": "T4", "scenario_id": "moss-image-sft-turbo", "accounts": ["a1"], "offload_policy": "auto"})
            self.assertFalse(plan_auto_t4["offload_to_cpu"])
            self.assertEqual(plan_auto_t4["offload_policy"], "auto")

            plan_force_cpu = rm.build_deploy_plan({"mode": "free", "gpu": "T4", "scenario_id": "moss-image-sft-turbo", "accounts": ["a1"], "offload_policy": "cpu_offload"})
            self.assertTrue(plan_force_cpu["offload_to_cpu"])

            plan_edit_l4 = rm.build_deploy_plan({"mode": "pro", "gpu": "L4", "scenario_id": "moss-image-edit", "accounts": ["a1"], "offload_policy": "auto"})
            self.assertFalse(plan_edit_l4["offload_to_cpu"])

        # 6) API /api/vram-assess + /api/config + UI control ID
        with tempfile.TemporaryDirectory() as tmp:
            app, _rm, _cfg = create_app(app_root=Path(tmp), adapter_override=RichStubAdapter())
            client = TestClient(app)
            r_va = client.get("/api/vram-assess?estimated_gib=9.5&gpu=T4")
            self.assertEqual(r_va.status_code, 200)
            self.assertIn("recommended_offload", r_va.json()["assessment"])
            self.assertIn("offload_label", r_va.json()["assessment"])

            r_cfg = client.post("/api/config", json={"offload_policy": "cpu_offload"})
            self.assertEqual(r_cfg.status_code, 200)
            self.assertEqual(r_cfg.json()["config"]["offload_policy"], "cpu_offload")

        html = (Path(__file__).resolve().parent.parent / "src" / "static" / "index.html").read_text(encoding="utf-8")
        self.assertIn("offloadPolicySelect", html)

    def test_v117_prompt_optimizer_five_empirical_rules(self) -> None:
        from core.model_catalog import get_scenario
        from core.prompt_optimizer import STYLE_PRESETS, optimize_prompt

        # Rule 1: SFW vs uncensored explicit mode
        turbo = get_scenario("moss-image-sft-turbo")
        res_sfw = optimize_prompt("活力机械少女", scenario=turbo, style="anime_cel", safety_mode="sfw")
        self.assertIn("服饰完整得体", res_sfw["prompt"])
        res_nsfw = optimize_prompt("活力机械少女", scenario=turbo, style="anime_cel", safety_mode="uncensored")
        self.assertNotIn("服饰完整得体", res_nsfw["prompt"])

        # Rule 2: De-AI-smoothing photo_real defaults
        self.assertNotIn("8k uhd", STYLE_PRESETS["photo_real"]["en_photo"].lower())
        self.assertIn("natural skin pores", STYLE_PRESETS["photo_real"]["en_photo"].lower())

        # Rule 3: Typography guard + confusable CJK warnings + text-free poster mode
        res_poster = optimize_prompt("科技海报，顶部写着“未来已来”", scenario=turbo)
        joined_warn = " ".join(res_poster.get("warnings") or [])
        self.assertIn("已/己", joined_warn)
        res_bg = optimize_prompt("科技感蓝色玻璃芯片海报", scenario=turbo, text_free_poster=True)
        self.assertIn("无任何文字", res_bg["prompt"])
        res_non_poster = optimize_prompt("60岁老渔民黑白肖像", scenario=turbo, style="photo_real")
        self.assertNotIn("避免出现无意义铭牌", res_non_poster["prompt"])

        # Rule 4: Precision structure & dynamic multi-subject warnings
        res_watch = optimize_prompt("银色机械潜水表微距摄影", scenario=turbo, style="photo_real")
        self.assertIn("指针", res_watch["prompt"])
        res_dyn = optimize_prompt("三位朋友举杯碰杯庆祝", scenario=turbo, style="photo_real")
        self.assertTrue(any("8 步" in w or "多人" in w for w in (res_dyn.get("warnings") or [])))

        # Rule 5: SDXL (english_clip) prop emphasis & neon color-bleed isolation
        cyber = get_scenario("cyberrealistic-xl-nsfw")
        res_sdxl = optimize_prompt(
            "young man holding a vintage film camera around neck, dark grey trench coat, cyan and orange neon night street",
            scenario=cyber,
            style="photo_real",
        )
        self.assertIn("rim-lit", res_sdxl["prompt"].lower())
        self.assertIn(":1.2)", res_sdxl["prompt"])

    def test_v117_backend_guardrails_and_gallery(self) -> None:
        import ast
        import io
        from PIL import Image
        from fastapi.testclient import TestClient
        from core.engine_base import GenerateRequest
        from core.engine_sdcpp import StableDiffusionCppEngine
        from core.model_catalog import get_scenario
        from core.runtime_manager import RuntimeManager
        from main import create_app

        # 1) moss-image-edit disables easycache by default; cyberrealistic tracks peak VRAM
        edit_sc = get_scenario("moss-image-edit")
        self.assertEqual(edit_sc.get("cache_mode"), "")
        cyber = get_scenario("cyberrealistic-xl-nsfw")
        self.assertEqual(cyber.get("peak_vram_gib"), 12.35)

        # 2) sd-cpp generated scripts carry hf_transfer, heartbeat & actual_steps parsing and remain valid AST
        eng = StableDiffusionCppEngine()
        dep_src = eng.build_deploy_script({"model_spec": edit_sc["model_spec"], "sd_server_port": 8088})
        ast.parse(dep_src)
        self.assertIn("hf_transfer", dep_src)
        for mode in ("txt2img", "inpaint"):
            req = GenerateRequest(prompt="test", width=640, height=1152, steps=8, mode=mode, init_image_b64="AAAA" if mode == "inpaint" else None)
            gen_src = eng.build_generate_code(req, {"sd_server_port": 8088, "model_spec": {}}, "/content/out.png")
            ast.parse(gen_src)
            self.assertIn("HB_WAIT", gen_src)
            self.assertIn("actual_steps", gen_src)
            self.assertIn("easycache_skipped", gen_src)

        # 3) shutdown accepts legacy release_colab kwarg and sweeps lingering runtimes
        class _SweepStub:
            def __init__(self):
                self.stopped = []
                self.listed = 0

            def list_runtimes(self):
                self.listed += 1
                return {"ok": True, "runtimes": [{"account": "free_a", "session_name": "image-studio"}]}

            def stop_runtime(self, *, account, session_name, **_kw):
                self.stopped.append((account, session_name))
                return {"ok": True}

            def close(self):
                pass

        with tempfile.TemporaryDirectory() as tmp:
            stub = _SweepStub()
            rm = RuntimeManager(adapter=stub, data_dir=Path(tmp), cfg={})
            rm.shutdown(release_colab=True)
            self.assertGreaterEqual(stub.listed, 1)
            self.assertIn(("free_a", "image-studio"), stub.stopped)

        # 4) gallery WebP preview, MIME type, parent_id lineage, and hide_nsfw filter
        with tempfile.TemporaryDirectory() as tmp:
            app, _rm, _cfg = create_app(app_root=Path(tmp), adapter_override=RichStubAdapter())
            buf = io.BytesIO()
            Image.new("RGB", (64, 64), (120, 40, 200)).save(buf, format="PNG")
            raw_png = buf.getvalue()
            g = app.state.gallery
            rec_sfw = g.save_image(raw_png, {"prompt": "sfw", "width": 64, "height": 64, "is_nsfw": False, "parent_id": "src_1"})
            rec_nsfw = g.save_image(raw_png, {"prompt": "nsfw", "width": 64, "height": 64, "is_nsfw": True})
            self.assertTrue(rec_sfw["preview_url"].endswith(".webp"))
            self.assertEqual(rec_sfw["parent_id"], "src_1")
            client = TestClient(app)
            r_webp = client.get(rec_sfw["preview_url"])
            self.assertEqual(r_webp.status_code, 200)
            self.assertEqual(r_webp.headers["content-type"], "image/webp")
            r_all = client.get("/api/gallery").json()["items"]
            r_sfw = client.get("/api/gallery?hide_nsfw=true").json()["items"]
            self.assertEqual(len(r_all), 2)
            self.assertEqual(len(r_sfw), 1)
            self.assertEqual(r_sfw[0]["id"], rec_sfw["id"])
            self.assertTrue(g.delete_item(rec_nsfw["id"]))

        # 5) SessionNotFoundError resets stale ready=True green dot on both telemetry poll & generate
        class _GoneStub:
            def exec_code(self, **_kw):
                raise RuntimeError("SessionNotFoundError: No matching active session on account 'free_acc_a' and auto_create=False.")

            def close(self):
                pass

        with tempfile.TemporaryDirectory() as tmp:
            rm_g = RuntimeManager(adapter=_GoneStub(), data_dir=Path(tmp), cfg={})
            rm_g._update_state(ready=True, stage="ready", account="free_acc_a", session_name="image-studio", engine="sd-cpp")
            rm_g._poll_telemetry_once()
            st_after_poll = rm_g.get_public_status()
            self.assertFalse(st_after_poll["ready"])
            self.assertEqual(st_after_poll["stage"], "idle")
            self.assertEqual(st_after_poll["account"], "")

            rm_g._update_state(ready=True, stage="ready", account="free_acc_a", session_name="image-studio", engine="sd-cpp")
            with self.assertRaises(RuntimeError) as ctx:
                rm_g.generate_images(GenerateRequest(prompt="test", width=768, height=1024, steps=8))
            self.assertIn("已离线或被外部回收", str(ctx.exception))
            self.assertFalse(rm_g.get_public_status()["ready"])

        # 6) Lossless pixel-exact alpha-blend compositing preserves outside-mask pixels (MAD = 0.00)
        import base64
        from core.runtime_manager import composite_masked_inpaint_png

        orig_img = Image.new("RGB", (64, 64), (10, 20, 30))
        gen_img = Image.new("RGB", (64, 64), (240, 100, 50))
        mask_img = Image.new("L", (64, 64), 0)
        for y in range(20, 44):
            for x in range(20, 44):
                mask_img.putpixel((x, y), 255)
        ob, gb, mb = io.BytesIO(), io.BytesIO(), io.BytesIO()
        orig_img.save(ob, format="PNG")
        gen_img.save(gb, format="PNG")
        mask_img.save(mb, format="PNG")
        comp_bytes = composite_masked_inpaint_png(
            base64.b64encode(ob.getvalue()).decode("ascii"),
            base64.b64encode(mb.getvalue()).decode("ascii"),
            gb.getvalue(),
        )
        with Image.open(io.BytesIO(comp_bytes)) as ci:
            self.assertEqual(ci.getpixel((5, 5)), (10, 20, 30))   # 100% original pixel outside mask
            self.assertEqual(ci.getpixel((32, 32)), (240, 100, 50))  # 100% generated pixel inside mask

    def test_v118_qwen21_presets_and_32px_align(self) -> None:
        import ast
        import json
        import re
        from core.engine_base import GenerateRequest
        from core.engine_sdcpp import StableDiffusionCppEngine
        from core.model_catalog import get_scenario, list_scenarios

        ids = [s["id"] for s in list_scenarios()]
        self.assertIn("qwen-image-21-turbo-uncensored", ids)
        self.assertIn("noctq-v4-qwen-image-21", ids)

        qt = get_scenario("qwen-image-21-turbo-uncensored")
        self.assertEqual(qt["family"], "qwen-image-2.1")
        self.assertEqual(qt["model_spec"]["diffusion_repo"], "AtomicChat/Qwen-Image-2.1-Turbo-GGUF")
        self.assertEqual(qt["model_spec"]["llm_repo"], "AtomicChat/Qwen-Image-2.1-Turbo-Uncensored-GGUF")
        self.assertEqual(qt["model_spec"]["vae_repo"], "Comfy-Org/Qwen-Image-2.1")
        self.assertFalse(qt["offload_to_cpu"])
        self.assertEqual(qt["default_steps"], 8)
        self.assertEqual(qt["default_cfg"], 1.0)
        self.assertEqual(qt["default_scheduler"], "simple")

        nq = get_scenario("noctq-v4-qwen-image-21")
        self.assertEqual(nq["family"], "qwen-image-2.1")
        self.assertEqual(nq["model_spec"]["diffusion_repo"], "Noctaluna/Noct-Q-Uncensored-Qwen-Image-2.1")
        self.assertEqual(nq["model_spec"]["diffusion_file"], "NoctQ_V4_int8_convrot.safetensors")
        self.assertTrue(nq["offload_to_cpu"])
        self.assertEqual(nq["default_steps"], 25)
        self.assertEqual(nq["default_cfg"], 3.0)
        self.assertEqual(nq["default_scheduler"], "simple")

        # sd-cpp must NOT inject armV5 LoRA for qwen-image-2.1 edit & MUST align edit size to 32px
        eng = StableDiffusionCppEngine()
        req = GenerateRequest(
            prompt="把右侧角色换成骑士", width=650, height=1130, steps=8, cfg_scale=1.0,
            mode="edit", init_image_b64="AAAA",
        )
        code = eng.build_generate_code(req, {"sd_server_port": 8088, "scenario": qt, "model_spec": qt["model_spec"]}, "/content/out.png")
        ast.parse(code)
        self.assertNotIn("armV5-moss-edit-lora", code)
        self.assertIn('"width": 640', code)
        self.assertIn('"height": 1120', code)

    def test_v118_gallery_management_api(self) -> None:
        import io
        import zipfile
        from PIL import Image
        from fastapi.testclient import TestClient
        from main import create_app

        with tempfile.TemporaryDirectory() as tmp:
            app, _rm, _cfg = create_app(app_root=Path(tmp), adapter_override=RichStubAdapter())
            g = app.state.gallery
            b1, b2, b3 = io.BytesIO(), io.BytesIO(), io.BytesIO()
            Image.new("RGB", (64, 64), (255, 0, 0)).save(b1, format="PNG")
            Image.new("RGB", (128, 128), (0, 255, 0)).save(b2, format="PNG")
            Image.new("RGB", (64, 64), (0, 0, 255)).save(b3, format="PNG")
            r1 = g.save_image(b1.getvalue(), {"prompt": "cute red fox in snow", "scenario_id": "moss-image-sft-turbo", "elapsed_sec": 22.0, "is_nsfw": False, "seed": 101})
            r2 = g.save_image(b2.getvalue(), {"prompt": "cyberpunk portrait night", "scenario_id": "noctq-v4-qwen-image-21", "elapsed_sec": 45.0, "is_nsfw": True, "seed": 987654, "mode": "edit", "parent_id": r1["id"]})
            r3 = g.save_image(b3.getvalue(), {"prompt": "minimal coffee poster", "scenario_id": "moss-image-sft-turbo", "elapsed_sec": 18.0, "is_nsfw": False, "seed": 303})

            # Drop an orphan PNG file inside outputs/
            orphan = g.outputs_dir / "2026-12-20" / "orphan_leftover.png"
            orphan.parent.mkdir(parents=True, exist_ok=True)
            orphan.write_bytes(b3.getvalue())

            client = TestClient(app)

            # PATCH favorite & tags
            rp = client.patch(f"/api/gallery/{r1['id']}", json={"favorite": True, "tags": ["animal", "winter", "animal"]})
            self.assertEqual(rp.status_code, 200)
            self.assertTrue(rp.json()["item"]["favorite"])
            self.assertEqual(rp.json()["item"]["tags"], ["animal", "winter"])

            # Filter q / favorite / hide_nsfw / tag / scenario_id / sort
            self.assertEqual(len(client.get("/api/gallery?q=fox").json()["items"]), 1)
            self.assertEqual(len(client.get("/api/gallery?q=987654").json()["items"]), 1)
            self.assertEqual(len(client.get("/api/gallery?favorite_only=true").json()["items"]), 1)
            self.assertEqual(len(client.get("/api/gallery?hide_nsfw=true").json()["items"]), 2)
            self.assertEqual(len(client.get("/api/gallery?tag=winter").json()["items"]), 1)
            self.assertEqual(len(client.get("/api/gallery?scenario_id=noctq-v4-qwen-image-21").json()["items"]), 1)
            fastest = client.get("/api/gallery?sort=fastest").json()["items"]
            self.assertEqual(fastest[0]["id"], r3["id"])
            largest = client.get("/api/gallery?sort=largest").json()["items"]
            self.assertEqual(largest[0]["id"], r2["id"])

            # Stats & orphan cleanup
            stats = client.get("/api/gallery/stats").json()
            self.assertEqual(stats["total"], 3)
            self.assertEqual(stats["favorites"], 1)
            self.assertEqual(stats["nsfw_count"], 1)
            self.assertEqual(stats["orphan_count"], 1)
            cln = client.post("/api/gallery/cleanup-orphans").json()
            self.assertEqual(cln["removed_count"], 1)
            self.assertFalse(orphan.exists())
            self.assertTrue(Path(r1["abs_path"]).is_file())

            # Batch ZIP export
            rz = client.post("/api/gallery/batch-zip", json={"ids": [r1["id"], r3["id"]]})
            self.assertEqual(rz.status_code, 200)
            self.assertEqual(rz.headers["content-type"], "application/zip")
            with zipfile.ZipFile(io.BytesIO(rz.content)) as zf:
                names = zf.namelist()
                self.assertIn("metadata.json", names)
                self.assertEqual(len([n for n in names if n.endswith(".png")]), 2)

            # Batch delete
            rd = client.post("/api/gallery/batch-delete", json={"ids": [r2["id"], r3["id"]]})
            self.assertEqual(rd.status_code, 200)
            self.assertEqual(rd.json()["deleted_count"], 2)
            self.assertEqual(len(client.get("/api/gallery").json()["items"]), 1)
            self.assertFalse(Path(r2["abs_path"]).exists())

    def test_v118_neg_preset_guard_contract(self) -> None:
        html = (Path(__file__).resolve().parent.parent / "src" / "static" / "index.html").read_text(encoding="utf-8")
        js = (Path(__file__).resolve().parent.parent / "src" / "static" / "app.js").read_text(encoding="utf-8")
        self.assertIn("DEFAULT_ZH_NEG_PRESET", js)
        self.assertIn("忽略负向词", js)
        self.assertIn("negPromptLabel", html)
        self.assertIn("galleryDetailDialog", html)
        self.assertIn("gallerySearchInput", html)
        self.assertIn("btnGalleryBatchZip", html)
        self.assertIn("btnGalleryBatchDelete", html)


if __name__ == "__main__":
    unittest.main()
