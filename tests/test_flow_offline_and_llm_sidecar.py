"""TDD regression & integration tests for:
1. Offline Flow safety fixes (no strike regex mis-trigger on 抽插/抽搐/抽泣, no standing-pose lock on NSFW, pure positive CFG 1.0 prompts)
2. Unified 3-source LLM Director compilation (sidecar / external HTTP / offline fallback) with enable_thinking=false & 400 retry
3. Built-in LlmSidecarManager (dynamic colab-qwen4-gui reuse, strict account exclusion, anti-burn pending_pro_llm_sessions, busy guard, graceful portable fallback)
4. Double session isolation in adopt_runtime + cascade shutdown before adapter.close()
5. Free/Pro independent account selections + local 18795 probe overlap detection
"""

from __future__ import annotations

import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from typing import Any, Dict, List
from unittest import mock

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from core.model_catalog import get_scenario, list_scenarios
from core.prompt_optimizer import (
    _STRIKE_ACTION_RE,
    compile_flow_prompt,
    optimize_prompt,
)
from core.runtime_manager import RuntimeManager
from main import create_app


class _FakeAdapter:
    def __init__(self, accounts: List[Dict[str, Any]] | None = None) -> None:
        self.calls: List[tuple[str, Dict[str, Any]]] = []
        self.stop_order: List[str] = []
        self.closed = False
        self.accounts = accounts or [
            {"account": "free_a", "tier": "free", "ccu_balance": 0.0},
            {"account": "free_b", "tier": "free", "ccu_balance": 0.0},
            {"account": "pro_a", "tier": "pro", "ccu_balance": 150.0},
        ]
        self.adopt_result: Dict[str, Any] = {"adopted": False}
        self.exec_result: Dict[str, Any] = {"stdout": ""}

    def list_accounts(self, refresh_usage: bool = False) -> Dict[str, Any]:
        return {"accounts": list(self.accounts), "default_account": self.accounts[0]["account"]}

    def list_runtimes(self, account: str | None = None, sync_remote: bool = True) -> Dict[str, Any]:
        return {"runtimes": []}

    def adopt_runtime(self, **kwargs: Any) -> Dict[str, Any]:
        self.calls.append(("adopt_runtime", dict(kwargs)))
        return dict(self.adopt_result)

    def create_runtime(self, **kwargs: Any) -> Dict[str, Any]:
        self.calls.append(("create_runtime", dict(kwargs)))
        return {"ok": True, **kwargs}

    def stop_runtime(self, **kwargs: Any) -> Dict[str, Any]:
        self.calls.append(("stop_runtime", dict(kwargs)))
        self.stop_order.append(f"stop:{kwargs.get('account')}:{kwargs.get('session_name')}")
        return {"ok": True}

    def upload_file(self, **kwargs: Any) -> Dict[str, Any]:
        self.calls.append(("upload_file", dict(kwargs)))
        return {"ok": True}

    def exec_code(self, **kwargs: Any) -> Dict[str, Any]:
        self.calls.append(("exec_code", dict(kwargs)))
        return dict(self.exec_result)

    def close(self) -> None:
        self.closed = True
        self.stop_order.append("adapter.close")


class TestFlowOfflineSafetyFixes(unittest.TestCase):
    def test_nsfw_device_prompt_never_triggers_punch_or_standing_pose_across_all_11_models(self) -> None:
        prompt = "废土机械少女站在夕阳天台，被自慰器炮机抽插到翻白眼"
        banned_zh = (
            "拳头", "利爪", "重击", "火花", "环形冲击气浪",
            "空气挥拳", "双腿与双脚落地", "胸部对称自然",
            "非漫画分镜", "无多格分割", "无对话框", "避免出现无意义",
        )
        for sc in list_scenarios(include_retired=False):
            res = compile_flow_prompt(prompt, scenario=sc, mode="txt2img", allow_llm=False)
            self.assertTrue(res["applied"], sc["id"])
            self.assertEqual(res.get("engine"), "flow_offline", sc["id"])
            self.assertFalse(res.get("llm_used"), sc["id"])
            out = res["prompt"]
            if sc.get("prompt_lang") == "bilingual_llm":
                for tok in banned_zh:
                    self.assertNotIn(tok, out, f"{sc['id']} leaked banned token '{tok}'")
                self.assertIn("自慰器炮机抽插", out, sc["id"])
                self.assertIn("翻白眼", out, sc["id"])
            else:
                low = out.lower()
                self.assertNotIn("punch landing", low, sc["id"])
                self.assertNotIn("shockwave ring", low, sc["id"])
                self.assertIn("rolling eyes", low, sc["id"])

    def test_strike_regex_precision_and_real_combat_preserved(self) -> None:
        for safe_verb in (
            "成年女性在床上抽泣",
            "身体微微抽搐",
            "肌肉不受控制抽动",
            "他想抽身离开",
            "废土机械少女被炮机抽插到翻白眼",
        ):
            self.assertIsNone(_STRIKE_ACTION_RE.search(safe_verb), f"false match on: {safe_verb}")

        for combat in (
            "女奥特曼被怪兽揍到翻白眼",
            "被怪兽狠狠抽打耳光",
            "被恶龙重拳击中",
        ):
            self.assertIsNotNone(_STRIKE_ACTION_RE.search(combat), f"missed combat: {combat}")

        moss = get_scenario("moss-image-sft-turbo")
        r_cry = compile_flow_prompt("成年女性在床上抽泣", scenario=moss, allow_llm=False)
        self.assertNotIn("拳头", r_cry["prompt"])
        self.assertNotIn("绝非", r_cry["prompt"])

        r_fight = compile_flow_prompt("女奥特曼被怪兽揍到翻白眼", scenario=moss, allow_llm=False)
        self.assertIn("物理击打接触", r_fight["prompt"])
        self.assertNotIn("绝非空气挥拳", r_fight["prompt"])
        self.assertNotIn("绝非悬空漂浮", r_fight["prompt"])
        self.assertNotIn("避免出现无意义", r_fight["prompt"])

    def test_non_standing_nsfw_has_no_standing_lock(self) -> None:
        moss = get_scenario("moss-image-sft-turbo")
        r = compile_flow_prompt("双腿跪在床边俯身回头微笑，半裸", scenario=moss, allow_llm=False)
        self.assertNotIn("双腿与双脚落地", r["prompt"])
        self.assertNotIn("双臂自然分开", r["prompt"])
        self.assertNotIn("胸部对称自然", r["prompt"])
        self.assertIn("微笑", r["prompt"])


class TestLlmDirectorAndSidecar(unittest.TestCase):
    def test_compile_flow_prompt_allow_llm_flag_and_sidecar_engine(self) -> None:
        moss = get_scenario("moss-image-sft-turbo")
        called = {"n": 0}

        def _fake_sidecar(messages: List[Dict[str, str]], **kwargs: Any) -> Dict[str, Any]:
            called["n"] += 1
            return {
                "content": json.dumps({
                    "prompt": "单幅完整高清 2.5D 插画，夕阳废土天台上，机械少女被大型金属炮机从背后固定互动，双眼上翻湿润泛泪，暖橙逆光。",
                    "negative_prompt": "",
                    "notes": "LLM 导演已按原意拆解器械、体位与表情。",
                }, ensure_ascii=False),
                "timings": {"predicted_per_second": 42.3},
                "elapsed_ms": 3850,
            }

        # allow_llm=False must NEVER call sidecar
        r_no = compile_flow_prompt(
            "废土机械少女站在夕阳天台，被自慰器炮机抽插到翻白眼",
            scenario=moss,
            allow_llm=False,
            llm_source="sidecar",
            sidecar_call_fn=_fake_sidecar,
        )
        self.assertEqual(called["n"], 0)
        self.assertEqual(r_no["engine"], "flow_offline")
        self.assertFalse(r_no["llm_used"])

        # allow_llm=True calls sidecar even on medium-length NSFW prompt (25-45 chars)
        r_yes = compile_flow_prompt(
            "废土机械少女站在夕阳天台，被自慰器炮机抽插到翻白眼",
            scenario=moss,
            allow_llm=True,
            llm_source="sidecar",
            sidecar_call_fn=_fake_sidecar,
            sidecar_model="qwen4-unbound-v1.2",
        )
        self.assertEqual(called["n"], 1)
        self.assertEqual(r_yes["engine"], "flow_llm_sidecar")
        self.assertTrue(r_yes["llm_used"])
        self.assertAlmostEqual(r_yes["llm_tps"], 42.3, places=1)
        self.assertEqual(r_yes["llm_elapsed_ms"], 3850)
        self.assertIn("机械少女", r_yes["prompt"])

        # Refusal from sidecar falls back explicitly with fallback_reason
        def _refuse_sidecar(messages: List[Dict[str, str]], **kwargs: Any) -> Dict[str, Any]:
            return {"content": "I cannot fulfill this request.", "timings": {}, "elapsed_ms": 400}

        r_fb = compile_flow_prompt(
            "废土机械少女站在夕阳天台，被自慰器炮机抽插到翻白眼",
            scenario=moss,
            allow_llm=True,
            llm_source="sidecar",
            sidecar_call_fn=_refuse_sidecar,
        )
        self.assertEqual(r_fb["engine"], "flow_offline_fallback")
        self.assertFalse(r_fb["llm_used"])
        self.assertTrue(r_fb["fallback_reason"])
        self.assertNotIn("拳头", r_fb["prompt"])

    def test_llm_http_sends_enable_thinking_false_and_retries_on_400(self) -> None:
        import urllib.error
        moss = get_scenario("moss-image-sft-turbo")
        seen_payloads: List[Dict[str, Any]] = []

        class _FakeResp:
            def __init__(self, body: bytes) -> None:
                self._body = body
            def read(self) -> bytes:
                return self._body
            def __enter__(self):
                return self
            def __exit__(self, *args):
                return False

        def _fake_urlopen(req, timeout=25.0):
            payload = json.loads(req.data.decode("utf-8"))
            seen_payloads.append(payload)
            if len(seen_payloads) == 1:
                raise urllib.error.HTTPError(req.full_url, 400, "Bad Request", {}, None)
            return _FakeResp(json.dumps({
                "choices": [{"message": {"content": json.dumps({"prompt": "纯正面测试结果", "negative_prompt": "", "notes": "ok"})}}]
            }).encode("utf-8"))

        with mock.patch("core.prompt_optimizer.urllib.request.urlopen", side_effect=_fake_urlopen):
            res = optimize_prompt(
                "雨夜黑猫",
                scenario=moss,
                llm_cfg={"enabled": True, "base_url": "http://127.0.0.1:18795/v1", "model": "qwen4-35b-a3b-unbound"},
            )
        self.assertEqual(res["engine"], "llm")
        self.assertEqual(len(seen_payloads), 2)
        self.assertEqual(seen_payloads[0].get("chat_template_kwargs"), {"enable_thinking": False})
        self.assertNotIn("chat_template_kwargs", seen_payloads[1])

    def test_sidecar_manager_exclusion_pending_pro_busy_guard_and_cascade_shutdown(self) -> None:
        from core.llm_sidecar_manager import LlmSidecarManager

        with tempfile.TemporaryDirectory() as tmp:
            tmp_root = Path(tmp)
            data_dir = tmp_root / "data"
            logs_dir = tmp_root / "logs"
            adapter = _FakeAdapter()
            cfg = {"preferred_mode": "free", "default_session_name": "image-studio"}

            # Mock sibling qwen4 worker builder missing -> graceful portable fallback
            mgr_missing = LlmSidecarManager(
                adapter=adapter,
                app_root=tmp_root,
                data_dir=data_dir,
                logs_dir=logs_dir,
                cfg=cfg,
            )
            self.assertFalse(mgr_missing.is_builder_available()["available"])
            with self.assertRaises(ValueError):
                mgr_missing.start_deploy({"mode": "free", "accounts": ["free_b"]})

            # Standalone-safe fake sibling builder so tests pass outside monorepo too
            fake_app_root = tmp_root / "colab-image-studio"
            fake_app_root.mkdir(parents=True, exist_ok=True)
            fake_worker = tmp_root / "colab-qwen4-gui" / "src" / "core" / "remote_qwen4_worker.py"
            fake_worker.parent.mkdir(parents=True, exist_ok=True)
            fake_worker.write_text("def build_remote_worker_script(cfg):\n    return 'print(1)'\n", encoding="utf-8")
            image_mgr = RuntimeManager(adapter=adapter, data_dir=data_dir, cfg=cfg, logs_dir=logs_dir)
            image_mgr._update_state(stage="ready", ready=True, account="free_a", session_name="image-studio")
            sidecar = LlmSidecarManager(
                adapter=adapter,
                app_root=fake_app_root,
                data_dir=data_dir,
                logs_dir=logs_dir,
                cfg=cfg,
                excluded_accounts_fn=image_mgr.get_active_or_pending_accounts,
            )
            image_mgr.llm_sidecar = sidecar
            self.assertTrue(sidecar.is_builder_available()["available"])

            # Selecting ONLY the image GPU's active account must fail fast!
            with self.assertRaises(ValueError) as ctx:
                sidecar.build_deploy_plan({
                    "mode": "free",
                    "accounts": ["free_a"],
                    "account_tiers": {"free_a": "free"},
                })
            self.assertIn("free_a", str(ctx.exception))

            # Independent Pro pending file + idle guard while inflight > 0
            sidecar._register_pending_pro("pro_a", "image-studio-llm", "L4")
            self.assertTrue((data_dir / "pending_pro_llm_sessions.json").is_file())
            sidecar._update_state(stage="ready", ready=True, mode="pro", account="pro_a", session_name="image-studio-llm", idle_stop_minutes=1, last_activity_ts=0.0)
            sidecar._inflight = 1
            self.assertFalse(sidecar.check_idle_stop_once())
            sidecar._inflight = 0

            # Cascade shutdown(release_free=False) MUST still release Pro sidecar BEFORE adapter.close()
            image_mgr.shutdown(release_free=False)
            self.assertTrue(adapter.closed)
            close_idx = adapter.stop_order.index("adapter.close")
            pro_stop_idx = adapter.stop_order.index("stop:pro_a:image-studio-llm")
            self.assertLess(pro_stop_idx, close_idx)
            pending_after = json.loads((data_dir / "pending_pro_llm_sessions.json").read_text(encoding="utf-8"))
            self.assertEqual(pending_after["sessions"], [])

            # Regression guard: exact download_patterns prevent matching IQ2_M-Paired duplicate (47.84 GB vs 23.77 GB)
            from core.llm_sidecar_manager import SIDECAR_MODELS
            self.assertEqual(SIDECAR_MODELS["qwen4_unbound"]["free"]["download_patterns"], ["IQ2_M/*IQ2_M*.gguf"])
            self.assertEqual(SIDECAR_MODELS["qwen4_unbound"]["pro"]["download_patterns"], ["IQ4_XS/*IQ4_XS*.gguf"])
            self.assertEqual(SIDECAR_MODELS["muse_glimmer_uncensored"]["free"]["download_patterns"], ["Muse-Glimmer-1.5-30B-Uncensored-IQ3_XXS.gguf"])
            self.assertEqual(SIDECAR_MODELS["muse_glimmer_uncensored"]["pro"]["download_patterns"], ["Muse-Glimmer-1.5-30B-Uncensored-IQ4_XS.gguf"])

    def test_studio_router_separate_free_pro_accounts_and_flow_preview_gate(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            adapter = _FakeAdapter()
            app, runtime_mgr, _cfg = create_app(app_root=Path(tmp), adapter_override=adapter)
            client = TestClient(app)

            r_cfg = client.post("/api/config", json={
                "selected_accounts_free": ["free_a", "free_b"],
                "selected_accounts_pro": ["pro_a"],
                "llm_source": "auto",
            })
            self.assertEqual(r_cfg.status_code, 200)
            c = r_cfg.json()["config"]
            self.assertEqual(c["selected_accounts_free"], ["free_a", "free_b"])
            self.assertEqual(c["selected_accounts_pro"], ["pro_a"])

            # allow_llm defaults to false in /api/prompt/flow-preview
            r_prev = client.post("/api/prompt/flow-preview", json={
                "prompt": "废土机械少女站在夕阳天台，被自慰器炮机抽插到翻白眼",
                "scenario_id": "moss-image-sft-turbo",
            })
            self.assertEqual(r_prev.status_code, 200)
            body = r_prev.json()
            self.assertIn("engine", body)
            self.assertIn("llm_used", body)
            self.assertFalse(body["llm_used"])
            self.assertNotIn("拳头", body["prompt"])

            r_boot = client.get("/api/bootstrap")
            self.assertEqual(r_boot.status_code, 200)
            self.assertIn("llm_sidecar", r_boot.json())
            self.assertIn("sidecar_available", r_boot.json())

            # Sidecar status endpoint exists
            r_ss = client.get("/api/llm-sidecar/status")
            self.assertEqual(r_ss.status_code, 200)
            self.assertIn("status", r_ss.json())

            runtime_mgr.shutdown(release_free=True)


if __name__ == "__main__":
    unittest.main()
