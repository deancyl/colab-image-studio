"""Built-in headless Colab LLM Sidecar Manager (reuses sibling colab-qwen4-gui worker builder)."""

from __future__ import annotations

import base64
import contextlib
import importlib.util
import json
import secrets
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

try:
    from .runtime_manager import (
        FREE_ALLOWED_GPUS,
        PRO_ALLOWED_GPUS,
        filter_accounts_by_mode,
        is_412_conflict_error,
        is_already_exists_error,
        is_pro_rejection_cleanable,
        is_transport_error,
        normalize_high_mem,
    )
    from .storage_utils import append_bounded_log, atomic_write_json, safe_read_json
except (ImportError, ValueError):
    from core.runtime_manager import (  # type: ignore
        FREE_ALLOWED_GPUS,
        PRO_ALLOWED_GPUS,
        filter_accounts_by_mode,
        is_412_conflict_error,
        is_already_exists_error,
        is_pro_rejection_cleanable,
        is_transport_error,
        normalize_high_mem,
    )
    from core.storage_utils import append_bounded_log, atomic_write_json, safe_read_json  # type: ignore

SIDECAR_SESSION_NAME = "image-studio-llm"
IMAGE_SESSION_NAME = "image-studio"
SIDECAR_PORT = 8081

SIDECAR_MODELS: Dict[str, Dict[str, Any]] = {
    "qwen4_unbound": {
        "id": "qwen4_unbound",
        "label": "Qwen4-35B-A3B Unbound v1.2（推荐 · 0.5% 拒答 · 实测 36–49 tok/s）",
        "repo": "nokeepai/Qwen4-35B-A3B-Unbound-GGUF",
        "alias": "qwen4-35b-a3b-unbound",
        "family": "qwen4",
        "llama_tag": "b13171",
        "is_qwen4": True,
        "builtin_mtp": True,
        "spec_type": "draft-mtp",
        "free": {
            "quant": "IQ2_M",
            "kv_cache_type": "k8v4",
            "ctx_size": 8192,
            "mtp_draft_max": 3,
            "download_patterns": ["IQ2_M/*IQ2_M*.gguf"],
        },
        "pro": {
            "quant": "IQ4_XS",
            "kv_cache_type": "q8_0",
            "ctx_size": 8192,
            "mtp_draft_max": 3,
            "download_patterns": ["IQ4_XS/*IQ4_XS*.gguf"],
        },
    },
    "qwen35_9b_abliterated": {
        "id": "qwen35_9b_abliterated",
        "label": "Qwen3.5-9B Abliterated（快启轻量 · Q4_K_M 5.24 GiB · 无审查）",
        "repo": "mradermacher/Huihui-Qwen3.5-9B-abliterated-GGUF",
        "alias": "huihui-qwen3.5-9b-abliterated",
        "family": "qwen3.5",
        "llama_tag": "b13171",
        "is_qwen4": False,
        "builtin_mtp": False,
        "spec_type": "draft-mtp",
        "free": {
            "quant": "Q4_K_M",
            "kv_cache_type": "q8_0",
            "ctx_size": 8192,
            "mtp_draft_max": 0,
            "download_patterns": ["Huihui-Qwen3.5-9B-abliterated.Q4_K_M.gguf"],
        },
        "pro": {
            "quant": "Q4_K_M",
            "kv_cache_type": "q8_0",
            "ctx_size": 16384,
            "mtp_draft_max": 0,
            "download_patterns": ["Huihui-Qwen3.5-9B-abliterated.Q4_K_M.gguf"],
        },
    },
    "muse_glimmer_uncensored": {
        "id": "muse_glimmer_uncensored",
        "label": "Muse Glimmer 1.5 30B Uncensored（AtomicChat 0% 拒答 · 实验）",
        "repo": "AtomicChat/Muse-Glimmer-1.5-30B-Uncensored-GGUF",
        "alias": "muse-glimmer-1.5-30b-uncensored",
        "family": "muse_glimmer",
        "llama_tag": "b13518",
        "is_qwen4": False,
        "builtin_mtp": False,
        "spec_type": "draft-dflash2",
        "free": {
            "quant": "IQ3_XXS",
            "kv_cache_type": "q8_0",
            "ctx_size": 8192,
            "mtp_draft_max": 7,
            "download_patterns": ["Muse-Glimmer-1.5-30B-Uncensored-IQ3_XXS.gguf"],
            "mtp_model_repo": "ggml-org/Muse-Glimmer-1.5-30B-GGUF",
            "mtp_model_file": "dflash-Muse-Glimmer-1.5-30B-Q4_0.gguf",
        },
        "pro": {
            "quant": "IQ4_XS",
            "kv_cache_type": "q8_0",
            "ctx_size": 16384,
            "mtp_draft_max": 15,
            "download_patterns": ["Muse-Glimmer-1.5-30B-Uncensored-IQ4_XS.gguf"],
            "mtp_model_repo": "unsloth/Muse-Glimmer-1.5-30B-GGUF",
            "mtp_model_file": "dflash-Muse-Glimmer-1.5-30B-Q4_K_M.gguf",
        },
    },
}


def discover_qwen4_worker_builder(app_root: Path) -> Tuple[Optional[Callable[[Dict[str, Any]], str]], str]:
    """Dynamically load `build_remote_worker_script` from sibling `tools/colab-qwen4-gui` without hard coupling."""
    root = Path(app_root).resolve()
    candidates = [
        root.parent / "colab-qwen4-gui" / "src" / "core" / "remote_qwen4_worker.py",
    ]
    for cand in candidates:
        if not cand.is_file():
            continue
        try:
            spec = importlib.util.spec_from_file_location("_qwen4_remote_worker_dyn", str(cand))
            if spec is None or spec.loader is None:
                continue
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            fn = getattr(mod, "build_remote_worker_script", None)
            if callable(fn):
                return fn, str(cand)
        except Exception as exc:
            return None, f"加载 {cand} 失败: {exc}"
    return None, "未找到同级 tools/colab-qwen4-gui/src/core/remote_qwen4_worker.py（独立便携包请改用 18795 网关或外部 OpenAI API）"


def list_sidecar_models() -> List[Dict[str, Any]]:
    return [
        {
            "id": m["id"],
            "label": m["label"],
            "repo": m["repo"],
            "alias": m["alias"],
            "llama_tag": m["llama_tag"],
        }
        for m in SIDECAR_MODELS.values()
    ]


class LlmSidecarManager:
    """Manages an isolated 2nd Colab GPU running an uncensored llama-server for Flow prompt compilation."""

    def __init__(
        self,
        *,
        adapter: Any,
        app_root: Path,
        data_dir: Path,
        cfg: Dict[str, Any],
        logs_dir: Optional[Path] = None,
        excluded_accounts_fn: Optional[Callable[[], Set[str]]] = None,
    ) -> None:
        self.adapter = adapter
        self.app_root = Path(app_root).resolve()
        self.data_dir = Path(data_dir).resolve()
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.logs_dir = Path(logs_dir).resolve() if logs_dir is not None else (self.data_dir / "logs")
        self.logs_dir.mkdir(parents=True, exist_ok=True)
        self.cfg = cfg
        self.excluded_accounts_fn = excluded_accounts_fn

        self.state_file = self.data_dir / "llm_sidecar_state.json"
        self.pending_pro_file = self.data_dir / "pending_pro_llm_sessions.json"
        self.deploy_log_file = self.logs_dir / "llm_sidecar.log"

        self._lock = threading.RLock()
        self._stop_event = threading.Event()
        self._deploy_cancel_event = threading.Event()
        self._deploy_gen = 0
        self._deploy_thread: Optional[threading.Thread] = None
        self._idle_thread: Optional[threading.Thread] = None
        self._inflight = 0
        self._session_api_key = ""
        self._logs: List[Dict[str, Any]] = []
        self._log_seq = 0
        self._touched_pro_sessions: List[Dict[str, Any]] = self._load_pending_pro_sessions()

        self._state: Dict[str, Any] = {
            "mode": str(cfg.get("llm_sidecar_mode") or "free"),
            "gpu": str(cfg.get("llm_sidecar_gpu") or "T4"),
            "model_id": str(cfg.get("llm_sidecar_model") or "qwen4_unbound"),
            "model_label": SIDECAR_MODELS.get(str(cfg.get("llm_sidecar_model") or "qwen4_unbound"), SIDECAR_MODELS["qwen4_unbound"])["label"],
            "model_alias": SIDECAR_MODELS.get(str(cfg.get("llm_sidecar_model") or "qwen4_unbound"), SIDECAR_MODELS["qwen4_unbound"])["alias"],
            "stage": "idle",
            "progress": 0,
            "ready": False,
            "account": "",
            "session_name": SIDECAR_SESSION_NAME,
            "idle_stop_minutes": int(cfg.get("llm_sidecar_free_idle_minutes") or 20),
            "last_activity_ts": time.time(),
            "idle_remaining_sec": None,
            "last_tps": None,
            "last_elapsed_ms": None,
            "message": "LLM 副卡未启动（待机）",
            "vram_used_mb": 0,
            "vram_total_mb": 0,
        }
        if self._touched_pro_sessions:
            self.append_log(
                f"检测到 {len(self._touched_pro_sessions)} 条未释放的历史 Pro LLM 副卡记录，请点「释放 LLM 副卡」或安全退出以确保止费。",
                level="warn",
            )

    def is_builder_available(self) -> Dict[str, Any]:
        fn, detail = discover_qwen4_worker_builder(self.app_root)
        return {"available": callable(fn), "detail": detail}

    def _load_pending_pro_sessions(self) -> List[Dict[str, Any]]:
        data = safe_read_json(self.pending_pro_file)
        items = data.get("sessions") if isinstance(data, dict) else []
        return items if isinstance(items, list) else []

    def _persist_pending_pro_sessions(self) -> None:
        with self._lock:
            snap = list(self._touched_pro_sessions)
        with contextlib.suppress(Exception):
            atomic_write_json(self.pending_pro_file, {"sessions": snap, "ts": time.time()})

    def _register_pending_pro(self, account: str, session_name: str, gpu: str) -> None:
        with self._lock:
            self._touched_pro_sessions = [
                s for s in self._touched_pro_sessions
                if not (s.get("account") == account and s.get("session_name") == session_name)
            ]
            self._touched_pro_sessions.append({
                "account": account,
                "session_name": session_name,
                "gpu": gpu,
                "pending": True,
                "ts": time.time(),
            })
        self._persist_pending_pro_sessions()

    def _clear_pending_pro(self, account: str, session_name: str) -> None:
        with self._lock:
            self._touched_pro_sessions = [
                s for s in self._touched_pro_sessions
                if not (s.get("account") == account and s.get("session_name") == session_name)
            ]
        self._persist_pending_pro_sessions()

    def _mark_pro_active(self, account: str, session_name: str) -> None:
        with self._lock:
            for s in self._touched_pro_sessions:
                if s.get("account") == account and s.get("session_name") == session_name:
                    s["pending"] = False
        self._persist_pending_pro_sessions()

    def append_log(self, plain_msg: str, raw_msg: str = "", level: str = "info") -> None:
        ts_str = time.strftime("%H:%M:%S")
        with self._lock:
            self._log_seq += 1
            self._logs.append({
                "seq": self._log_seq,
                "ts": ts_str,
                "level": level,
                "plain": plain_msg,
                "raw": raw_msg or plain_msg,
            })
            if len(self._logs) > 200:
                self._logs = self._logs[-200:]
        append_bounded_log(self.deploy_log_file, f"[{ts_str}][{level.upper()}] {plain_msg} | {raw_msg or ''}")

    def _update_state(self, **kwargs: Any) -> None:
        with self._lock:
            self._state.update(kwargs)
            snap = dict(self._state)
        with contextlib.suppress(Exception):
            atomic_write_json(self.state_file, snap)

    def get_active_or_pending_accounts(self) -> Set[str]:
        with self._lock:
            out: Set[str] = set()
            acc = str(self._state.get("account") or "").strip()
            if acc and (self._state.get("ready") or self._state.get("stage") in {"provisioning", "uploading", "booting", "starting_server", "loading_model", "downloading_engine", "downloading_model", "warming_up"}):
                out.add(acc)
            for s in self._touched_pro_sessions:
                pa = str(s.get("account") or "").strip()
                if pa:
                    out.add(pa)
            return out

    def get_public_status(self) -> Dict[str, Any]:
        now = time.time()
        with self._lock:
            st = dict(self._state)
            st["inflight"] = self._inflight
            st["builder_available"] = self.is_builder_available()["available"]
            st["models"] = list_sidecar_models()
            st["pending_pro_count"] = len(self._touched_pro_sessions)
            if st.get("ready") and int(st.get("idle_stop_minutes") or 0) > 0:
                limit_sec = int(st["idle_stop_minutes"]) * 60
                st["idle_remaining_sec"] = max(0, int(limit_sec - (now - float(st.get("last_activity_ts") or now))))
            else:
                st["idle_remaining_sec"] = None
            st["logs"] = self._logs[-30:]
            return st

    def is_ready(self) -> bool:
        with self._lock:
            return bool(self._state.get("ready") and self._state.get("account"))

    def build_deploy_plan(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        builder_fn, detail = discover_qwen4_worker_builder(self.app_root)
        if not callable(builder_fn):
            raise ValueError(f"内置 LLM 副卡不可用：{detail}")

        mode = str(payload.get("mode") or self.cfg.get("llm_sidecar_mode") or "free").strip().lower()
        if mode not in {"free", "pro"}:
            mode = "free"
        gpu = str(payload.get("gpu") or ("T4" if mode == "free" else "L4")).strip().upper()
        if mode == "free" and gpu not in FREE_ALLOWED_GPUS:
            gpu = "T4"
        if mode == "pro" and gpu not in PRO_ALLOWED_GPUS:
            gpu = "L4"
        high_mem = normalize_high_mem(gpu, bool(payload.get("high_mem", False)))

        model_id = str(payload.get("model_id") or payload.get("model") or self.cfg.get("llm_sidecar_model") or "qwen4_unbound").strip()
        if model_id not in SIDECAR_MODELS:
            model_id = "qwen4_unbound"
        model_spec = SIDECAR_MODELS[model_id]
        tier_cfg = dict(model_spec["pro"] if mode == "pro" else model_spec["free"])

        req_accounts = [str(a).strip() for a in (payload.get("accounts") or []) if str(a).strip()]
        if not req_accounts:
            key = "llm_sidecar_accounts_pro" if mode == "pro" else "llm_sidecar_accounts_free"
            req_accounts = [str(a).strip() for a in (self.cfg.get(key) or []) if str(a).strip()]
        if not req_accounts:
            raise ValueError("请先为 LLM 副卡选择至少 1 个与生图主卡不重叠的 Google Colab 账号")

        account_tiers = payload.get("account_tiers") if isinstance(payload.get("account_tiers"), dict) else None
        req_accounts = filter_accounts_by_mode(req_accounts, mode, account_tiers)

        excluded = self.excluded_accounts_fn() if callable(self.excluded_accounts_fn) else set()
        usable = [a for a in req_accounts if a not in excluded]
        if not usable:
            conflict_list = "、".join(sorted(set(req_accounts) & excluded)) or "、".join(req_accounts)
            raise ValueError(
                f"LLM 副卡账号 [{conflict_list}] 正被生图主卡占用（禁止双任务同卡撞车）。"
                "请选择第 2 个空闲 Colab 账号，或改用外部 OpenAI 兼容 API。"
            )

        default_idle = int(self.cfg.get("llm_sidecar_pro_idle_minutes") or 15) if mode == "pro" else int(self.cfg.get("llm_sidecar_free_idle_minutes") or 20)
        idle_minutes = max(0, min(int(payload.get("idle_stop_minutes", default_idle)), 240))

        return {
            "mode": mode,
            "gpu": gpu,
            "high_mem": high_mem,
            "model_id": model_id,
            "model_spec": model_spec,
            "tier_cfg": tier_cfg,
            "accounts": usable,
            "session_name": SIDECAR_SESSION_NAME,
            "idle_stop_minutes": idle_minutes,
            "builder_fn": builder_fn,
            "force_takeover": bool(payload.get("force_takeover", False)),
        }

    def start_deploy(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        plan = self.build_deploy_plan(payload)
        with self._lock:
            self._deploy_cancel_event.set()
            self._deploy_gen += 1
            gen = self._deploy_gen
            cancel_ev = threading.Event()
            self._deploy_cancel_event = cancel_ev
            self._session_api_key = secrets.token_urlsafe(24)
            self._state.update({
                "mode": plan["mode"],
                "gpu": plan["gpu"],
                "model_id": plan["model_id"],
                "model_label": plan["model_spec"]["label"],
                "model_alias": plan["model_spec"]["alias"],
                "idle_stop_minutes": plan["idle_stop_minutes"],
                "stage": "provisioning",
                "progress": 5,
                "ready": False,
                "account": "",
                "message": f"正在用不重叠账号申请 LLM 副卡 ({plan['gpu']})...",
                "last_activity_ts": time.time(),
            })
        self.append_log(
            f"启动 LLM 副卡 [{plan['model_spec']['alias']}]（{plan['mode'].upper()} / {plan['gpu']}，候选账号: {plan['accounts']}）"
        )
        t = threading.Thread(target=self._deploy_loop, args=(plan, gen, cancel_ev), daemon=True)
        self._deploy_thread = t
        t.start()
        return self.get_public_status()

    def _is_cancelled(self, gen: int, cancel_ev: threading.Event) -> bool:
        return cancel_ev.is_set() or self._stop_event.is_set() or gen != self._deploy_gen

    def _safe_stop(self, account: str, session_name: str, reason: str = "") -> None:
        try:
            self.adapter.stop_runtime(account=account, session_name=session_name)
            self.append_log(f"已释放 LLM 副卡 [{account}/{session_name}]" + (f"（{reason}）" if reason else ""))
        except Exception as exc:
            self.append_log(f"释放 LLM 副卡 [{account}] 时告警: {exc}", level="warn")

    def _ensure_idle_thread(self) -> None:
        with self._lock:
            if self._idle_thread is not None and self._idle_thread.is_alive():
                return
            t = threading.Thread(target=self._idle_watch_loop, name="llm-sidecar-idle", daemon=True)
            self._idle_thread = t
            t.start()

    def _idle_watch_loop(self) -> None:
        while not self._stop_event.wait(30.0):
            with contextlib.suppress(Exception):
                self.check_idle_stop_once()

    def check_idle_stop_once(self) -> bool:
        """Stop idle sidecar runtime once idle_stop_minutes elapses, never stopping mid-inference."""
        with self._lock:
            if not self._state.get("ready"):
                return False
            idle_min = int(self._state.get("idle_stop_minutes") or 0)
            if idle_min <= 0:
                return False
            if self._inflight > 0:
                self._state["last_activity_ts"] = time.time()
                return False
            elapsed = time.time() - float(self._state.get("last_activity_ts") or time.time())
            if elapsed < idle_min * 60:
                return False
        self.append_log(f"LLM 副卡已空闲满 {idle_min} 分钟，自动释放止费。")
        self.stop(release_colab=True, reason="空闲自动释放")
        return True

    def _acquire_account(self, plan: Dict[str, Any], gen: int, cancel_ev: threading.Event) -> Tuple[str, str]:
        is_pro = plan["mode"] == "pro"
        gpu = plan["gpu"]
        high_mem = plan["high_mem"]
        sess = plan["session_name"]
        excluded = self.excluded_accounts_fn() if callable(self.excluded_accounts_fn) else set()
        candidates = [a for a in plan["accounts"] if a not in excluded]
        if not candidates:
            raise RuntimeError("没有可用的不重叠账号用于 LLM 副卡")

        for acc in candidates:
            if self._is_cancelled(gen, cancel_ev):
                raise RuntimeError("副卡部署已取消")
            try:
                adopted = self.adapter.adopt_runtime(
                    account=acc,
                    session_name=sess,
                    gpu=gpu,
                    require_session_name=sess,
                    exclude_session_names=[IMAGE_SESSION_NAME],
                )
                if isinstance(adopted, dict) and adopted.get("adopted"):
                    if is_pro:
                        self._register_pending_pro(acc, sess, gpu)
                        self._mark_pro_active(acc, sess)
                    self.append_log(f"已复用账号 [{acc}] 上已有的 LLM 副卡会话 [{sess}]")
                    return acc, sess
            except Exception:
                continue

        last_err = ""
        for acc in candidates:
            if self._is_cancelled(gen, cancel_ev):
                raise RuntimeError("副卡部署已取消")
            self.append_log(f"正在向账号 [{acc}] 申请 LLM 副卡 ({gpu})...")
            if is_pro:
                self._register_pending_pro(acc, sess, gpu)
            try:
                self.adapter.create_runtime(account=acc, session_name=sess, gpu=gpu, high_mem=high_mem, assign_retries=1)
                if is_pro:
                    self._mark_pro_active(acc, sess)
                self.append_log(f"账号 [{acc}] 成功抢到 LLM 副卡 ({gpu})！")
                return acc, sess
            except Exception as exc:
                last_err = str(exc)
                if is_pro and is_pro_rejection_cleanable(last_err):
                    self._clear_pending_pro(acc, sess)
                if is_412_conflict_error(last_err) or is_already_exists_error(last_err):
                    self.append_log(f"账号 [{acc}] 已有外部/冲突运行时（HTTP 412），已保护不擅自强杀，尝试下一个账号", last_err, level="warn")
                    continue
                self.append_log(f"账号 [{acc}] 申请 LLM 副卡失败：{last_err}", level="warn")
        raise RuntimeError(last_err or "所有候选账号均未能申请到 LLM 副卡 GPU")

    def _deploy_loop(self, plan: Dict[str, Any], gen: int, cancel_ev: threading.Event) -> None:
        acc = ""
        sess = plan["session_name"]
        try:
            acc, sess = self._acquire_account(plan, gen, cancel_ev)
            if self._is_cancelled(gen, cancel_ev):
                return
            self._update_state(account=acc, stage="uploading", progress=12, message=f"已分配 {acc} ({plan['gpu']})，正在上传 Qwen4 副卡脚本...")

            ms = plan["model_spec"]
            tc = plan["tier_cfg"]
            worker_cfg: Dict[str, Any] = {
                "deploy_id": f"llm-{gen}-{int(time.time())}",
                "llama_tag": ms["llama_tag"],
                "model_repo": ms["repo"],
                "model_alias": ms["alias"],
                "model_family": ms["family"],
                "is_qwen4": ms["is_qwen4"],
                "builtin_mtp": ms["builtin_mtp"],
                "spec_type": ms["spec_type"],
                "quant": tc["quant"],
                "kv_cache_type": tc["kv_cache_type"],
                "ctx_size": tc["ctx_size"],
                "mtp_draft_max": tc["mtp_draft_max"],
                "mtp_model_repo": tc.get("mtp_model_repo", ""),
                "mtp_model_file": tc.get("mtp_model_file", ""),
                "download_patterns": list(tc.get("download_patterns") or []),
                "enable_vision": False,
                "enable_tunnel": False,
                "llama_port": SIDECAR_PORT,
                "api_key": self._session_api_key,
                "sampling_profile": "chat",
                "n_parallel": 1,
                "cache_reuse": 256,
            }
            script_text = plan["builder_fn"](worker_cfg)
            with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix="_llm_worker.py", delete=False) as tf:
                tf.write(script_text)
                local_script = Path(tf.name)
            def _exec_retry(code_str: str, timeout_s: float = 60.0) -> Dict[str, Any]:
                last_e: Optional[Exception] = None
                for attempt in range(3):
                    try:
                        return self.adapter.exec_code(
                            account=acc,
                            session_name=sess,
                            code=code_str,
                            timeout_sec=timeout_s,
                        )
                    except Exception as exc:
                        last_e = exc
                        err_l = str(exc).lower()
                        if attempt >= 2 or not (is_transport_error(err_l) or "timeout" in err_l or "no message from the kernel" in err_l):
                            raise
                        self.append_log(f"[副卡] 远端内核首次通信瞬断，正在重试 ({attempt + 1}/3)...", str(exc), level="warn")
                        time.sleep(2.5)
                raise last_e or RuntimeError("exec_code retry exhausted")

            try:
                _exec_retry("import os; os.makedirs('/content/qwen4_studio', exist_ok=True)", timeout_s=60.0)
                self.adapter.upload_file(
                    local_path=str(local_script),
                    remote_path="/content/qwen4_studio/worker.py",
                    account=acc,
                    session_name=sess,
                )
            finally:
                with contextlib.suppress(OSError):
                    local_script.unlink()

            if self._is_cancelled(gen, cancel_ev):
                return
            self._update_state(stage="booting", progress=18, message="正在启动云端 llama-server（首次拉权重约 2~5 分钟）...")
            launch_code = (
                "import os, subprocess, sys\n"
                "os.makedirs('/content/qwen4_studio', exist_ok=True)\n"
                "lf = open('/content/qwen4_studio/worker_boot.log', 'w', encoding='utf-8')\n"
                "p = subprocess.Popen([sys.executable, '/content/qwen4_studio/worker.py'], stdout=lf, stderr=subprocess.STDOUT, start_new_session=True)\n"
                "open('/content/qwen4_studio/worker.pid', 'w').write(str(p.pid))\n"
                "print('LLM_SIDECAR_BOOTED:' + str(p.pid))\n"
            )
            _exec_retry(launch_code, timeout_s=60.0)

            deadline = time.monotonic() + 900.0
            last_phase = ""
            poll_errs = 0
            while time.monotonic() < deadline:
                if self._is_cancelled(gen, cancel_ev):
                    return
                time.sleep(6.0)
                try:
                    pr = self.adapter.exec_code(
                        account=acc,
                        session_name=sess,
                        code=(
                            "import json, os\n"
                            "p='/content/qwen4_studio/status.json'\n"
                            "b='/content/qwen4_studio/worker_boot.log'\n"
                            "if os.path.isfile(p):\n"
                            "    try:\n"
                            "        d=json.loads(open(p,'r',encoding='utf-8').read())\n"
                            "        print('SIDECAR_ST:' + json.dumps(d, ensure_ascii=False))\n"
                            "    except Exception as _e:\n"
                            "        print('SIDECAR_ERR:' + str(_e))\n"
                            "else:\n"
                            "    tail=(open(b,'r',encoding='utf-8',errors='replace').read()[-500:] if os.path.isfile(b) else '')\n"
                            "    print('SIDECAR_WAIT:' + json.dumps({'boot_tail': tail}, ensure_ascii=False))\n"
                        ),
                        timeout_sec=35.0,
                    )
                    poll_errs = 0
                except Exception as exc:
                    poll_errs += 1
                    if poll_errs in (1, 5, 10):
                        self.append_log(f"[副卡] 轮询状态瞬断（{poll_errs} 次）：{exc}", level="warn")
                    continue
                out = str(pr.get("stdout") or "")
                st_data: Dict[str, Any] = {}
                for line in reversed(out.splitlines()):
                    if line.startswith("SIDECAR_ST:"):
                        with contextlib.suppress(Exception):
                            parsed = json.loads(line[len("SIDECAR_ST:"):].strip())
                            if isinstance(parsed, dict):
                                st_data = parsed
                        break
                    if line.startswith("SIDECAR_ERR:"):
                        self.append_log(f"[副卡] status.json 解析告警：{line[len('SIDECAR_ERR:'):].strip()}", level="warn")
                        break
                    if line.startswith("SIDECAR_WAIT:") and last_phase != "waiting_status":
                        last_phase = "waiting_status"
                        self.append_log("[副卡] 等待 worker.py 写入初始 status.json...")
                if not st_data:
                    continue
                phase = str(st_data.get("stage") or "")
                msg = str(st_data.get("message") or phase)
                prog_obj = st_data.get("progress") if isinstance(st_data.get("progress"), dict) else {}
                pct = int(float(prog_obj.get("overall_percent") or 25))
                if phase != last_phase and msg:
                    self.append_log(f"[副卡] {msg}")
                    last_phase = phase
                elif msg and phase == "downloading_model":
                    # Update message so UI/caller sees live MB/s and % progress
                    self._update_state(stage=phase, progress=max(18, min(95, pct)), message=msg)
                if phase == "ready":
                    v_used = int(st_data.get("vram_used_mb") or 0)
                    v_tot = int(st_data.get("vram_total_mb") or 0)
                    self._update_state(
                        stage="ready",
                        progress=100,
                        ready=True,
                        vram_used_mb=v_used,
                        vram_total_mb=v_tot,
                        last_activity_ts=time.time(),
                        message=f"LLM 副卡就绪：{ms['alias']} ({acc} / {plan['gpu']})",
                    )
                    self.append_log(f"✅ LLM 副卡已就绪！模型 {ms['alias']} ({acc} / {plan['gpu']}，显存 {v_used}/{v_tot} MiB)")
                    self._ensure_idle_thread()
                    return
                if phase == "failed":
                    raise RuntimeError(str(st_data.get("error") or msg or "远端 llama-server 启动失败"))
                self._update_state(stage=phase or "loading_model", progress=max(18, min(95, pct)), message=msg)
            raise RuntimeError("等待 LLM 副卡就绪超时（15 分钟）")
        except Exception as exc:
            err_msg = str(exc)
            self.append_log(f"LLM 副卡部署失败：{err_msg}", level="error")
            self._update_state(stage="failed", ready=False, progress=0, message=f"副卡部署失败：{err_msg}")
            if acc and plan["mode"] == "pro":
                self._safe_stop(acc, sess, reason="Pro 副卡部署失败自动止费")
                self._clear_pending_pro(acc, sess)

    def chat_complete_json(
        self,
        messages: List[Dict[str, str]],
        *,
        temperature: float = 0.6,
        max_tokens: int = 512,
        timeout_sec: float = 45.0,
    ) -> Dict[str, Any]:
        """Direct one-shot POST to sidecar llama-server via Colab kernel exec (zero Cloudflare 429)."""
        with self._lock:
            if not (self._state.get("ready") and self._state.get("account")):
                raise RuntimeError("LLM 副卡尚未就绪")
            acc = str(self._state["account"])
            sess = str(self._state.get("session_name") or SIDECAR_SESSION_NAME)
            alias = str(self._state.get("model_alias") or "qwen4-35b-a3b-unbound")
            api_key = self._session_api_key
            self._inflight += 1
            self._state["last_activity_ts"] = time.time()

        t0 = time.monotonic()
        try:
            payload = {
                "model": alias,
                "messages": messages,
                "temperature": float(temperature),
                "max_tokens": int(max_tokens),
                "stream": False,
                "chat_template_kwargs": {"enable_thinking": False},
                "response_format": {"type": "json_object"},
            }
            req_b64 = base64.b64encode(json.dumps(payload, ensure_ascii=False).encode("utf-8")).decode("ascii")
            code = (
                "import base64, json, urllib.request, urllib.error\n"
                f"_body = json.loads(base64.b64decode({req_b64!r}).decode('utf-8'))\n"
                f"_url = 'http://127.0.0.1:{SIDECAR_PORT}/v1/chat/completions'\n"
                f"_hdr = {{'Content-Type': 'application/json'}}\n"
                + (f"_hdr['Authorization'] = 'Bearer ' + {api_key!r}\n" if api_key else "")
                + "def _post(d):\n"
                "    req = urllib.request.Request(_url, data=json.dumps(d, ensure_ascii=False).encode('utf-8'), headers=_hdr, method='POST')\n"
                f"    with urllib.request.urlopen(req, timeout={max(10.0, float(timeout_sec))}) as r:\n"
                "        return r.read().decode('utf-8', errors='replace')\n"
                "try:\n"
                "    _raw = _post(_body)\n"
                "except urllib.error.HTTPError as e:\n"
                "    if e.code == 400:\n"
                "        _body.pop('chat_template_kwargs', None)\n"
                "        _body.pop('response_format', None)\n"
                "        _raw = _post(_body)\n"
                "    else:\n"
                "        raise\n"
                "print('SIDECAR_CHAT:' + _raw)\n"
            )
            # Retry once on transient dropped WebSocket/socket errors
            try:
                res = self.adapter.exec_code(account=acc, session_name=sess, code=code, timeout_sec=timeout_sec + 15.0)
            except Exception as first_exc:
                if not is_transport_error(str(first_exc)):
                    raise
                res = self.adapter.exec_code(account=acc, session_name=sess, code=code, timeout_sec=timeout_sec + 15.0)
            out = str(res.get("stdout") or "")
            raw_json = ""
            for line in reversed(out.splitlines()):
                if line.startswith("SIDECAR_CHAT:"):
                    raw_json = line[len("SIDECAR_CHAT:"):].strip()
                    break
            if not raw_json:
                raise RuntimeError("LLM 副卡未返回有效 JSON 响应")
            data = json.loads(raw_json)
            choices = data.get("choices") if isinstance(data, dict) else None
            msg = (choices[0].get("message") if (isinstance(choices, list) and choices and isinstance(choices[0], dict)) else {}) or {}
            content = str(msg.get("content") or "").strip()
            timings = data.get("timings") if isinstance(data.get("timings"), dict) else {}
            elapsed_ms = int((time.monotonic() - t0) * 1000)
            tps = float(timings.get("predicted_per_second") or 0.0)
            with self._lock:
                self._state["last_tps"] = round(tps, 2) if tps > 0 else self._state.get("last_tps")
                self._state["last_elapsed_ms"] = elapsed_ms
                self._state["last_activity_ts"] = time.time()
            return {"content": content, "timings": timings, "elapsed_ms": elapsed_ms, "model": alias}
        finally:
            with self._lock:
                self._inflight = max(0, self._inflight - 1)

    def stop(self, *, release_colab: bool = True, reason: str = "") -> Dict[str, Any]:
        with self._lock:
            self._deploy_cancel_event.set()
            self._deploy_gen += 1
            acc = str(self._state.get("account") or "")
            sess = str(self._state.get("session_name") or SIDECAR_SESSION_NAME)
            pending_pro = list(self._touched_pro_sessions)
        released: Set[Tuple[str, str]] = set()
        if release_colab and acc:
            self._safe_stop(acc, sess, reason=reason or "用户释放")
            released.add((acc, sess))
        if release_colab and pending_pro:
            for item in pending_pro:
                pa = str(item.get("account") or "")
                ps = str(item.get("session_name") or SIDECAR_SESSION_NAME)
                if pa and (pa, ps) not in released:
                    self._safe_stop(pa, ps, reason="Pro 副卡预登记防暗烧回收")
                    released.add((pa, ps))
            with self._lock:
                self._touched_pro_sessions.clear()
            self._persist_pending_pro_sessions()
        self._update_state(
            stage="idle",
            progress=0,
            ready=False,
            account="",
            message="LLM 副卡已释放（待机）",
            vram_used_mb=0,
            vram_total_mb=0,
        )
        return self.get_public_status()

    def shutdown(self, *, release_free: bool = True) -> None:
        self._stop_event.set()
        self._deploy_cancel_event.set()
        with self._lock:
            mode = str(self._state.get("mode") or "free").lower()
            pending_pro = list(self._touched_pro_sessions)
        if release_free or mode == "pro":
            self.stop(release_colab=True, reason="退出自动释放")
        elif pending_pro:
            for item in pending_pro:
                pa = str(item.get("account") or "")
                ps = str(item.get("session_name") or SIDECAR_SESSION_NAME)
                if pa:
                    self._safe_stop(pa, ps, reason="退出保留 Free 时强制回收 Pro 副卡")
            with self._lock:
                self._touched_pro_sessions.clear()
            self._persist_pending_pro_sessions()
