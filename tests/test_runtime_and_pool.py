"""Tests for persistent bridge worker pool and single-active-node race-to-acquire scheduler."""

from __future__ import annotations

import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from typing import Any, Dict, List

SRC_DIR = Path(__file__).resolve().parent.parent / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from core.bridge_adapter import ColabBridgeAdapter, is_transport_error
from core.runtime_manager import RuntimeManager, filter_accounts_by_mode, is_deterministic_error, normalize_high_mem


class FakeBridgeAdapter:
    def __init__(self) -> None:
        self.created: List[str] = []
        self.stopped: List[tuple[str, str]] = []
        self.lock = threading.Lock()
        self.fail_map: Dict[str, Exception] = {}
        self.delay_map: Dict[str, float] = {}
        self.adopt_map: Dict[str, Dict[str, Any]] = {}
        self.closed = False

    def adopt_runtime(self, *, account: str, session_name: str, gpu: str = "T4") -> Dict[str, Any]:
        return self.adopt_map.get(account, {"adopted": False})

    def create_runtime(self, *, account: str, session_name: str, gpu: str = "T4", high_mem: bool = False, assign_retries: int = 1) -> Dict[str, Any]:
        d = self.delay_map.get(account, 0.0)
        if d > 0:
            time.sleep(d)
        if account in self.fail_map:
            raise self.fail_map[account]
        with self.lock:
            self.created.append(account)
        return {"ok": True, "account": account, "session_name": session_name}

    def stop_runtime(self, *, account: str, session_name: str | None = None, stop_all_for_account: bool = False) -> Dict[str, Any]:
        with self.lock:
            self.stopped.append((account, str(session_name or "")))
        return {"ok": True}

    def exec_code(self, *, code: str, account: str, session_name: str, timeout_sec: float = 120.0, auto_create: bool = False) -> Dict[str, Any]:
        return {"ok": True, "stdout": 'TELEMETRY_JSON:{"status":{"stage":"ready"},"server_ok":true,"gpu":{},"ram":{},"disk":{}}'}

    def close(self) -> None:
        self.closed = True


class TestWorkerPoolAndRuntime(unittest.TestCase):
    def test_persistent_worker_reuses_pid_and_closes_cleanly(self) -> None:
        app_root = Path(__file__).resolve().parent.parent
        adapter = ColabBridgeAdapter(
            app_root=app_root,
            persistent_worker=True,
            worker_python_override=sys.executable,
        )
        try:
            r1 = adapter.ping()
            r2 = adapter.ping()
            self.assertTrue(r1.get("ok"))
            self.assertEqual(r1["pid"], r2["pid"], "Persistent worker should reuse the same subprocess PID")
        finally:
            adapter.close()

    def test_single_shape_gpu_omits_high_mem(self) -> None:
        for gpu in ("L4", "G4", "H100"):
            self.assertFalse(normalize_high_mem(gpu, True))
        for gpu in ("T4", "A100"):
            self.assertTrue(normalize_high_mem(gpu, True))

    def test_race_to_acquire_releases_excess_runtimes_atomically(self) -> None:
        fake = FakeBridgeAdapter()
        fake.delay_map = {"acc1": 0.02, "acc2": 0.12}

        with tempfile.TemporaryDirectory() as tmpd:
            rm = RuntimeManager(adapter=fake, data_dir=Path(tmpd), cfg={})
            plan = rm.build_deploy_plan({
                "mode": "free",
                "gpu": "T4",
                "accounts": ["acc1", "acc2"],
                "acquire_strategy": "race",
                "race_stagger_sec": 0.0,
                "queue_retry_on_no_gpu": False,
            })
            t0 = time.monotonic()
            winner_acc, _sess = rm._acquire_single_gpu_node(plan, gen=0, cancel_ev=threading.Event())
            elapsed = time.monotonic() - t0
            self.assertEqual(winner_acc, "acc1")
            # Immediate wakeup via win_ev: must return before slow acc2 finishes
            self.assertLess(elapsed, 0.10)
            time.sleep(0.18)
            stopped_accounts = [a for a, _s in fake.stopped]
            self.assertIn("acc2", stopped_accounts)
            self.assertNotIn("acc1", stopped_accounts)

    def test_free_pro_account_strict_isolation(self) -> None:
        tiers = {"free1": "free", "pro1": "pro", "pro2": "pro+"}
        self.assertEqual(filter_accounts_by_mode(["free1", "pro1"], "free", tiers), ["free1"])
        self.assertEqual(filter_accounts_by_mode(["free1", "pro1", "pro2"], "pro", tiers), ["pro1", "pro2"])
        with self.assertRaises(ValueError):
            filter_accounts_by_mode(["pro1"], "free", tiers)

    def test_pro_pending_session_recorded_and_cleaned_on_stop(self) -> None:
        fake = FakeBridgeAdapter()
        fake.fail_map = {"pro_bad": RuntimeError("401 Unauthorized")}
        with tempfile.TemporaryDirectory() as tmpd:
            rm = RuntimeManager(adapter=fake, data_dir=Path(tmpd), cfg={})
            plan = rm.build_deploy_plan({
                "mode": "pro",
                "gpu": "L4",
                "accounts": ["pro_bad", "pro_ok"],
                "account_tiers": {"pro_bad": "pro", "pro_ok": "pro"},
                "acquire_strategy": "sequential",
                "queue_retry_on_no_gpu": False,
            })
            acc, _sess = rm._acquire_single_gpu_node(plan, gen=0, cancel_ev=threading.Event())
            self.assertEqual(acc, "pro_ok")
            # Rejected pro_bad must be cleaned; pro_ok recorded in pending_pro_sessions.json
            pending_data = rm._load_pending_pro_sessions()
            recorded_accs = [x["account"] for x in pending_data]
            self.assertNotIn("pro_bad", recorded_accs)
            self.assertIn("pro_ok", recorded_accs)
            rm.stop_active_runtime(release_colab=True)
            self.assertEqual(rm._load_pending_pro_sessions(), [])
            self.assertIn("pro_ok", [a for a, _s in fake.stopped])

    def test_http_412_surfaces_conflict_without_blind_kill(self) -> None:
        fake = FakeBridgeAdapter()
        fake.fail_map = {"acc1": RuntimeError("HTTP 412 Too Many Assignments")}
        with tempfile.TemporaryDirectory() as tmpd:
            rm = RuntimeManager(adapter=fake, data_dir=Path(tmpd), cfg={})
            plan = rm.build_deploy_plan({
                "mode": "free",
                "gpu": "T4",
                "accounts": ["acc1"],
                "acquire_strategy": "sequential",
                "queue_retry_on_no_gpu": False,
            })
            with self.assertRaises(RuntimeError) as ctx:
                rm._acquire_single_gpu_node(plan, gen=0, cancel_ev=threading.Event())
            self.assertIn("HTTP_412_CONFLICT", str(ctx.exception))
            self.assertEqual(rm.get_public_status()["stage"], "conflict_412")
            self.assertEqual(fake.stopped, [], "Must NOT blindly kill user's external Colab runtime on 412")

    def test_transport_error_detection_excludes_412(self) -> None:
        self.assertTrue(is_transport_error("SSLEOFError: EOF occurred in violation of protocol"))
        self.assertTrue(is_transport_error("ConnectionResetError: WinError 10054"))
        self.assertFalse(is_transport_error("HTTP 412 Too Many Assignments"))

    def test_deterministic_error_fails_fast_without_burning_accounts(self) -> None:
        fake = FakeBridgeAdapter()
        fake.fail_map = {"acc1": RuntimeError("SyntaxError: invalid syntax in remote script")}

        with tempfile.TemporaryDirectory() as tmpd:
            rm = RuntimeManager(adapter=fake, data_dir=Path(tmpd), cfg={})
            plan = rm.build_deploy_plan({
                "mode": "free",
                "gpu": "T4",
                "accounts": ["acc1", "acc2", "acc3"],
                "acquire_strategy": "sequential",
                "queue_retry_on_no_gpu": False,
            })
            with self.assertRaises(RuntimeError) as ctx:
                rm._acquire_single_gpu_node(plan, gen=0, cancel_ev=threading.Event())
            self.assertIn("确定性配置错误", str(ctx.exception))
            self.assertEqual(fake.created, [])
            self.assertTrue(is_deterministic_error("SyntaxError: bad code"))


if __name__ == "__main__":
    unittest.main()
