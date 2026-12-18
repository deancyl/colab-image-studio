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


if __name__ == "__main__":
    unittest.main()
