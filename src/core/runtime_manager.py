"""RuntimeManager: Single-active-node Colab GPU scheduler with race-to-acquire, atomic excess release,
412-safe adoption, gpudock-style queue retry & idle auto-stop, and live hardware telemetry.
"""

from __future__ import annotations

import concurrent.futures
import contextlib
import json
import math
import random
import secrets
import tempfile
import textwrap
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

try:
    from .bridge_adapter import is_transport_error
    from .engine_base import GenerateRequest, GeneratedImage
    from .engine_comfy_diffusers import get_engine_adapter
    from .image_edit_utils import align_inpaint_inputs, prepare_inpaint_crop, soften_mask_image, stitch_inpaint_crop
    from .model_catalog import (
        FREE_ALLOWED_GPUS,
        PRO_ALLOWED_GPUS,
        SINGLE_SHAPE_GPUS,
        get_default_scenario_id,
        get_scenario,
        mib_to_gib,
        resolve_auto_offload,
        validate_custom_model_source,
    )
    from .storage_utils import append_bounded_log, atomic_write_json, safe_read_json
    from .prompt_guard import apply_safe_ahegao_expansion
    from .prompt_optimizer import compile_flow_prompt
except (ImportError, ValueError):
    from core.bridge_adapter import is_transport_error  # type: ignore
    from core.engine_base import GenerateRequest, GeneratedImage  # type: ignore
    from core.engine_comfy_diffusers import get_engine_adapter  # type: ignore
    from core.image_edit_utils import align_inpaint_inputs, prepare_inpaint_crop, soften_mask_image, stitch_inpaint_crop  # type: ignore
    from core.model_catalog import (  # type: ignore
        FREE_ALLOWED_GPUS,
        PRO_ALLOWED_GPUS,
        SINGLE_SHAPE_GPUS,
        get_default_scenario_id,
        get_scenario,
        mib_to_gib,
        resolve_auto_offload,
        validate_custom_model_source,
    )
    from core.storage_utils import append_bounded_log, atomic_write_json, safe_read_json  # type: ignore
    from core.prompt_guard import apply_safe_ahegao_expansion  # type: ignore
    from core.prompt_optimizer import compile_flow_prompt  # type: ignore

DEFAULT_PREBUILT_RELEASE_URL_TEMPLATE = (
    "https://github.com/deancyl/colab-image-studio/releases/download/prebuilt-sdcpp/sd-cpp-sm{arch}.tar.gz"
)

_DETERMINISTIC_ERR_TOKENS = (
    "syntaxerror",
    "indentationerror",
    "nameerror",
    "typeerror",
    "attributeerror",
    "unrecognized arguments",
    "invalid choice",
    "未找到可用的主模型权重",
    "非法",
)

_TRANSIENT_NO_GPU_TOKENS = (
    "503",
    "no backend",
    "cannot assign",
    "unavailable",
    "quota",
    "usage limit",
    "429",
    "temporarily",
    "timeout",
    "timed out",
    "capacity",
)


_PRO_REJECT_CLEAN_TOKENS = (
    "401",
    "403",
    "412",
    "too many assignments",
    "invalid_hardware",
    "ineligible",
    "quota",
    "usage limit",
    "insufficient",
)


def is_412_conflict_error(err_text: str) -> bool:
    low = str(err_text or "").lower()
    return "412" in low or "too many assignments" in low or "already has an active" in low


def is_already_exists_error(err_text: str) -> bool:
    """Detect Colab bridge error when a named session already exists on the account."""
    low = str(err_text or "").lower()
    return "already exists" in low and "session" in low


def is_session_gone_error(err_text: str) -> bool:
    """Detect when a remote Colab runtime/session was reclaimed, stopped externally, or pruned."""
    low = str(err_text or "").lower()
    return (
        "sessionnotfounderror" in low
        or "no matching active session" in low
        or ("session '" in low and "not found" in low)
    )


def composite_masked_inpaint_png(
    orig_b64: str,
    mask_b64: str,
    gen_png_bytes: bytes,
    *,
    dilate_px: int = 0,
    feather_px: int = 0,
) -> bytes:
    """Pixel-exact alpha-blend composite so outside-mask UI/text stays 100% lossless (MAD = 0.00)."""
    import base64
    import io
    from PIL import Image

    raw_orig = base64.b64decode(orig_b64)
    raw_mask = base64.b64decode(mask_b64)
    with Image.open(io.BytesIO(gen_png_bytes)) as gen_im, \
         Image.open(io.BytesIO(raw_orig)) as orig_im, \
         Image.open(io.BytesIO(raw_mask)) as mask_im:
        gen_rgb = gen_im.convert("RGB")
        target_size = gen_rgb.size
        orig_rgb = orig_im.convert("RGB").resize(target_size, Image.Resampling.LANCZOS) if orig_im.size != target_size else orig_im.convert("RGB")
        mask_l = mask_im.convert("L").resize(target_size, Image.Resampling.BILINEAR) if mask_im.size != target_size else mask_im.convert("L")
        if dilate_px > 0 or feather_px > 0:
            mask_l = soften_mask_image(mask_l, dilate_px=dilate_px, feather_px=feather_px)
        comp = Image.composite(gen_rgb, orig_rgb, mask_l)
        out = io.BytesIO()
        comp.save(out, format="PNG")
        return out.getvalue()


def is_pro_rejection_cleanable(err_text: str) -> bool:
    low = str(err_text or "").lower()
    return any(tok in low for tok in _PRO_REJECT_CLEAN_TOKENS)


def filter_accounts_by_mode(
    requested_accounts: List[str],
    mode: str,
    account_tiers: Optional[Dict[str, str]] = None,
) -> List[str]:
    """Enforce strict Free/Pro account isolation so Free runs never silently burn Pro CCU."""
    if not account_tiers:
        return list(requested_accounts)
    want_pro = str(mode or "free").strip().lower() == "pro"
    filtered: List[str] = []
    for acc in requested_accounts:
        tier = str(account_tiers.get(acc) or "").strip().lower()
        if not tier:
            filtered.append(acc)
            continue
        is_pro = tier in {"pro", "pro+", "pro_plus", "payg", "paid"}
        if want_pro == is_pro:
            filtered.append(acc)
    if not filtered:
        label = "Pro 付费" if want_pro else "Free 免费"
        raise ValueError(f"当前为 {label} 模式，但所选账号均不匹配该等级（已拦截防误扣费）")
    return filtered


def is_deterministic_error(err_text: str) -> bool:
    low = str(err_text or "").strip().lower()
    if not low:
        return False
    if any(tok in low for tok in _TRANSIENT_NO_GPU_TOKENS):
        return False
    return any(tok in low for tok in _DETERMINISTIC_ERR_TOKENS)


def normalize_high_mem(gpu: str, requested_high_mem: bool) -> bool:
    """Single-shape GPUs (L4/G4/H100) omit HIGH_RAM to prevent Colab API 400/failure."""
    if str(gpu or "").strip().upper() in SINGLE_SHAPE_GPUS:
        return False
    return bool(requested_high_mem)


def _extract_marked_json(stdout_text: str, marker: str) -> Optional[Dict[str, Any]]:
    for line in reversed(str(stdout_text or "").splitlines()):
        idx = line.find(marker)
        if idx >= 0:
            raw = line[idx + len(marker):].strip()
            with contextlib.suppress(Exception):
                parsed = json.loads(raw)
                if isinstance(parsed, dict):
                    return parsed
    return None


def build_lora_ensure_script(loras: List[Any], *, port: int = 8088) -> str:
    """Build remote Python script to safely download HuggingFace LoRAs and restart sd-server if new."""
    from urllib.parse import urlparse as _urlparse
    try:
        from .engine_base import sanitize_lora_filename as _sanitize
    except (ImportError, ValueError):
        from core.engine_base import sanitize_lora_filename as _sanitize  # type: ignore

    safe_port = max(1, min(int(port or 8088), 65535))
    safe_entries: List[Dict[str, str]] = []
    for item in loras or []:
        url = str(getattr(item, "url", "") or "").strip()
        raw_name = str(getattr(item, "name", "") or "").strip()
        if not url or not raw_name:
            continue
        parsed = _urlparse(url)
        if parsed.scheme != "https" or (parsed.netloc or "").lower() != "huggingface.co":
            continue
        safe_name = _sanitize(raw_name)
        if not safe_name:
            continue
        safe_entries.append({"filename": safe_name, "url": url})
    if not safe_entries:
        return ""
    entries_json = json.dumps(safe_entries, ensure_ascii=False)
    return textwrap.dedent(f"""\
        import json, os, shutil, subprocess, time, urllib.request
        from pathlib import Path

        ldir = Path("/content/colab_image_studio/loras")
        ldir.mkdir(parents=True, exist_ok=True)
        entries = json.loads({entries_json!r})
        downloaded = []
        for e in entries:
            dst = (ldir / e["filename"]).resolve()
            if not dst.is_relative_to(ldir.resolve()):
                continue
            if not dst.exists() or dst.stat().st_size < 100000:
                req = urllib.request.Request(e["url"], headers={{"User-Agent": "Mozilla/5.0"}})
                tmp = dst.with_suffix(".tmp")
                with urllib.request.urlopen(req, timeout=240) as r, open(tmp, "wb") as f:
                    shutil.copyfileobj(r, f, length=1024 * 1024)
                tmp.replace(dst)
                downloaded.append(dst.name)
        refreshed = False
        restarted = True
        log_tail = ""
        if downloaded:
            restarted = False
            try:
                refresh_req = urllib.request.Request(
                    "http://127.0.0.1:{safe_port}/sdcpp/v1/models/refresh",
                    data=b"{{}}",
                    headers={{"Content-Type": "application/json"}},
                    method="POST",
                )
                with urllib.request.urlopen(refresh_req, timeout=15) as rr:
                    raw_rb = rr.read().decode("utf-8", errors="replace")
                    if rr.status == 200 and '"error"' not in raw_rb.lower():
                        refreshed = True
                        restarted = True
                        print("LORA_HOT_REFRESHED", downloaded, flush=True)
            except Exception as exc:
                print("LORA_REFRESH_FALLBACK", str(exc)[:160], flush=True)
            if not refreshed:
                print("NEEDS_RESTART", downloaded, flush=True)
                pid, cmd, env = None, None, None
                proc_root = Path("/proc")
                if proc_root.is_dir():
                    for pdir in proc_root.iterdir():
                        if not pdir.name.isdigit():
                            continue
                        try:
                            raw_cmd = (pdir / "cmdline").read_bytes()
                            parts = [x.decode("utf-8", errors="surrogateescape") for x in raw_cmd.split(b"\\x00") if x]
                            if parts and any(Path(tok).name == "sd-server" for tok in parts[:2]):
                                pid, cmd = pdir.name, parts
                                try:
                                    raw_env = (pdir / "environ").read_bytes()
                                    env = {{}}
                                    for entry in raw_env.split(b"\\x00"):
                                        if b"=" in entry:
                                            k, v = entry.split(b"=", 1)
                                            env[k.decode("utf-8", errors="surrogateescape")] = v.decode("utf-8", errors="surrogateescape")
                                except Exception:
                                    env = dict(os.environ)
                                break
                        except Exception:
                            continue
                if pid and cmd:
                    subprocess.run(["kill", pid])
                    for _ in range(10):
                        if not Path(f"/proc/{{pid}}").exists():
                            break
                        time.sleep(0.5)
                    log_f = open("/content/colab_image_studio/sd_server.log", "a")
                    subprocess.Popen(cmd, env=env, stdout=log_f, stderr=subprocess.STDOUT, start_new_session=True)
                    for _ in range(45):
                        time.sleep(2)
                        try:
                            with urllib.request.urlopen("http://127.0.0.1:{safe_port}/v1/models", timeout=3) as hr:
                                if hr.status == 200:
                                    restarted = True
                                    break
                        except Exception:
                            pass
                if not restarted:
                    lp = Path("/content/colab_image_studio/sd_server.log")
                    if lp.is_file():
                        log_tail = "\\n".join(lp.read_text(encoding="utf-8", errors="replace").splitlines()[-30:])
        print("LORA_ENSURE_RESULT:" + json.dumps({{"ok": bool(restarted), "downloaded": downloaded, "refreshed": bool(refreshed), "restarted": bool(restarted), "log_tail": log_tail}}, ensure_ascii=False))
    """)


class RuntimeManager:
    """Enforces single-active-node invariant: multi-account pool is strictly used for GPU acquisition only."""

    def __init__(
        self,
        *,
        adapter: Any,
        data_dir: Path,
        cfg: Dict[str, Any],
        logs_dir: Optional[Path] = None,
    ) -> None:
        self.adapter = adapter
        self.data_dir = Path(data_dir).resolve()
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.logs_dir = Path(logs_dir).resolve() if logs_dir else (self.data_dir / "logs")
        self.logs_dir.mkdir(parents=True, exist_ok=True)
        self.deploy_log_file = self.logs_dir / "runtime_deploy.log"
        self.state_file = self.data_dir / "runtime_state.json"
        self.pending_pro_file = self.data_dir / "pending_pro_sessions.json"
        self.cfg = cfg

        self._lock = threading.RLock()
        self._gen_lock = threading.Lock()
        self._stop_event = threading.Event()
        self._deploy_cancel_event = threading.Event()
        self._retry_now_event = threading.Event()
        self._deploy_gen = 0
        self._deploy_thread: Optional[threading.Thread] = None
        self._monitor_thread: Optional[threading.Thread] = None
        self._active_plan: Dict[str, Any] = {}
        self._logs: List[Dict[str, Any]] = []
        self._log_seq = 0
        self._generating = False
        self._account_cooldown_until: Dict[str, float] = {}
        self._touched_pro_sessions: List[Dict[str, Any]] = self._load_pending_pro_sessions()
        self.llm_sidecar: Any = None

        self._state: Dict[str, Any] = {
            "mode": str(cfg.get("preferred_mode") or "free"),
            "engine": str(cfg.get("default_engine") or "sd-cpp"),
            "scenario_id": str(cfg.get("active_scenario") or get_default_scenario_id()),
            "stage": "idle",
            "progress": 0,
            "ready": False,
            "generating": False,
            "message": "待机中（尚未连接云端 GPU）",
            "account": "",
            "session_name": str(cfg.get("default_session_name") or "image-studio"),
            "gpu": "T4",
            "high_mem": False,
            "acquire_strategy": str(cfg.get("acquire_strategy") or "sequential"),
            "queue_retry_on_no_gpu": bool(cfg.get("queue_retry_on_no_gpu", True)),
            "queue_max_minutes": int(cfg.get("queue_max_minutes") or 30),
            "queue_attempt": 0,
            "conflict_412_accounts": [],
            "idle_stop_minutes": int(cfg.get("free_idle_stop_minutes") or 20),
            "last_activity_ts": time.time(),
            "idle_remaining_sec": None,
            "telemetry": {"gpu": {}, "ram": {}, "disk": {}},
        }

    def _load_pending_pro_sessions(self) -> List[Dict[str, Any]]:
        data = safe_read_json(self.pending_pro_file)
        items = data.get("sessions") if isinstance(data, dict) else []
        return items if isinstance(items, list) else []

    def _persist_pending_pro_sessions(self) -> None:
        with self._lock:
            snapshot = list(self._touched_pro_sessions)
        with contextlib.suppress(Exception):
            atomic_write_json(self.pending_pro_file, {"sessions": snapshot, "ts": time.time()})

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

    def _sort_accounts_by_cooldown(self, accounts: List[str]) -> List[str]:
        now = time.time()
        with self._lock:
            cd = dict(self._account_cooldown_until)
        ready = [a for a in accounts if cd.get(a, 0.0) <= now]
        cooling = sorted([a for a in accounts if cd.get(a, 0.0) > now], key=lambda x: cd.get(x, 0.0))
        return ready + cooling

    def _run_with_transient_retry(
        self,
        fn: Callable[[], Any],
        *,
        max_retries: int = 3,
        label: str = "RPC",
        retry_on_timeout: bool = True,
    ) -> Any:
        delay = 1.5
        for attempt in range(max(1, int(max_retries))):
            try:
                return fn()
            except Exception as exc:
                err_str = str(exc)
                low = err_str.lower()
                is_timeout = any(tok in low for tok in ("readtimeout", "read timed out", "connecttimeout", "rpc_timeout"))
                if (
                    attempt + 1 >= max_retries
                    or (is_timeout and not retry_on_timeout)
                    or not is_transport_error(err_str)
                ):
                    raise
                self.append_log(f"{label} 遇到瞬断，{delay:.1f}s 后原地重试 ({attempt + 1}/{max_retries})...", err_str, level="warn")
                time.sleep(delay)
                delay = min(10.0, delay * 2.0)

    def append_log(self, plain_msg: str, raw_msg: str = "", level: str = "info") -> None:
        ts_str = time.strftime("%H:%M:%S")
        with self._lock:
            self._log_seq += 1
            entry = {
                "seq": self._log_seq,
                "ts": ts_str,
                "level": level,
                "plain": plain_msg,
                "raw": raw_msg or plain_msg,
            }
            self._logs.append(entry)
            if len(self._logs) > 400:
                self._logs = self._logs[-400:]
        append_bounded_log(self.deploy_log_file, f"[{ts_str}][{level.upper()}] {plain_msg} | {raw_msg or ''}")

    def get_logs(self, since_seq: int = 0) -> Dict[str, Any]:
        with self._lock:
            items = [x for x in self._logs if x["seq"] > int(since_seq)]
            return {"seq": self._log_seq, "items": items}

    def mark_activity(self) -> None:
        with self._lock:
            self._state["last_activity_ts"] = time.time()

    def is_busy(self) -> bool:
        with self._lock:
            return self._state["stage"] in {
                "provisioning", "booting", "downloading_engine", "downloading_model", "starting_server", "queued"
            } or bool(self._generating)

    def trigger_retry_now(self) -> bool:
        """Immediately wake up a queued low-frequency GPU retry loop."""
        with self._lock:
            is_queued = self._state.get("stage") == "queued"
        if is_queued:
            self._retry_now_event.set()
            self.append_log("收到手动「立即重问」指令，马上发起下一轮 GPU 申请...")
            return True
        return False

    def get_public_status(self) -> Dict[str, Any]:
        now = time.time()
        with self._lock:
            st = dict(self._state)
            st["generating"] = self._generating
            cooldowns = [
                {"account": acc, "remaining_sec": max(1, int(until - now))}
                for acc, until in self._account_cooldown_until.items()
                if until > now
            ]
            cooldowns.sort(key=lambda x: x["remaining_sec"])
            st["cooldown_accounts"] = cooldowns
            plan_sc = str((self._active_plan or {}).get("scenario_id") or "")
            if st.get("ready") and self._active_plan and (not plan_sc or plan_sc == str(st.get("scenario_id") or "")):
                st["cache_mode"] = str(self._active_plan.get("cache_mode") or "")
            if st["ready"] and int(st.get("idle_stop_minutes") or 0) > 0:
                limit_sec = int(st["idle_stop_minutes"]) * 60
                rem = max(0, int(limit_sec - (now - float(st.get("last_activity_ts") or now))))
                st["idle_remaining_sec"] = rem
            else:
                st["idle_remaining_sec"] = None
            return st

    def _update_state(self, **kwargs: Any) -> None:
        with self._lock:
            self._state.update(kwargs)
            snapshot = dict(self._state)
        with contextlib.suppress(Exception):
            atomic_write_json(self.state_file, snapshot)

    def get_active_or_pending_accounts(self) -> set[str]:
        """Return accounts actively used or pre-registered by the Image GPU so LLM sidecar never overlaps."""
        with self._lock:
            out: set[str] = set()
            acc = str(self._state.get("account") or "").strip()
            st_stage = str(self._state.get("stage") or "idle")
            if acc and (self._state.get("ready") or st_stage in {
                "provisioning", "booting", "downloading_engine", "downloading_model", "starting_server", "queued"
            }):
                out.add(acc)
            for s in self._touched_pro_sessions:
                pa = str(s.get("account") or "").strip()
                if pa:
                    out.add(pa)
            return out

    def build_deploy_plan(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        mode = str(payload.get("mode") or self.cfg.get("preferred_mode") or "free").strip().lower()
        if mode not in {"free", "pro"}:
            mode = "free"
        gpu = str(payload.get("gpu") or ("T4" if mode == "free" else "L4")).strip().upper()
        if mode == "free" and gpu not in FREE_ALLOWED_GPUS:
            gpu = "T4"
        if mode == "pro" and gpu not in PRO_ALLOWED_GPUS:
            gpu = "L4"
        high_mem = normalize_high_mem(gpu, bool(payload.get("high_mem", False)))

        scenario = get_scenario(str(payload.get("scenario_id") or self.cfg.get("active_scenario") or get_default_scenario_id()))
        warmup_mode = str(payload.get("warmup_mode") or self.cfg.get("warmup_mode") or "release_first").strip().lower()
        if warmup_mode not in {"release_first", "source_compile", "diffusers_zero_build"}:
            warmup_mode = "release_first"
        force_rebuild = bool(payload.get("force_rebuild_engine", self.cfg.get("force_rebuild_engine", False)))
        prebuilt_tpl = str(
            payload.get("prebuilt_release_url_template")
            or self.cfg.get("prebuilt_release_url_template")
            or DEFAULT_PREBUILT_RELEASE_URL_TEMPLATE
        ).strip()

        engine = str(payload.get("engine") or scenario.get("engine") or "sd-cpp").strip().lower()
        if engine not in {"sd-cpp", "comfyui", "diffusers"}:
            engine = "sd-cpp"
        if warmup_mode == "diffusers_zero_build" and engine != "comfyui":
            engine = "diffusers"
        elif engine == "diffusers" and warmup_mode != "diffusers_zero_build":
            engine = "sd-cpp"

        model_spec = dict(scenario.get("model_spec") or {})
        custom_source = str(payload.get("custom_model_source") or "").strip()
        if custom_source:
            parsed = validate_custom_model_source(custom_source)
            if parsed["kind"] == "url":
                model_spec["mode"] = "checkpoint" if custom_source.lower().endswith(".safetensors") else model_spec.get("mode", "checkpoint")
                if model_spec["mode"] == "checkpoint":
                    model_spec["checkpoint_url"] = parsed["value"]
                else:
                    model_spec["diffusion_url"] = parsed["value"]
            elif parsed["kind"] == "hf_repo":
                custom_file = str(payload.get("custom_model_file") or "").strip()
                if not custom_file:
                    raise ValueError("指定自定义 HuggingFace Repo 时必须填写文件名（如 model-Q4_K_M.gguf）")
                if custom_file.lower().endswith(".safetensors"):
                    model_spec["mode"] = "checkpoint"
                    model_spec["checkpoint_repo"] = parsed["value"]
                    model_spec["checkpoint_file"] = custom_file
                else:
                    model_spec["mode"] = "diffusion_model"
                    model_spec["diffusion_repo"] = parsed["value"]
                    model_spec["diffusion_file"] = custom_file

        if engine == "diffusers" and model_spec.get("mode") != "checkpoint" and not model_spec.get("diffusers_repo"):
            raise ValueError(
                "PyTorch Diffusers 免编译模式仅支持 SDXL 单文件 Checkpoint（如「二次元 / Illustrious XL」或自定义 .safetensors 直链）；"
                "当前场景使用 GGUF 专用权重，请改选「极速预编译」或「最新源码编译」。"
            )

        accounts = [str(a).strip() for a in (payload.get("accounts") or []) if str(a).strip()]
        if not accounts:
            raise ValueError("请至少选择一个已登录的 Google Colab 账号")
        account_tiers = payload.get("account_tiers") if isinstance(payload.get("account_tiers"), dict) else None
        accounts = filter_accounts_by_mode(accounts, mode, account_tiers)
        if self.llm_sidecar is not None and hasattr(self.llm_sidecar, "get_active_or_pending_accounts"):
            sc_accs = self.llm_sidecar.get_active_or_pending_accounts()
            non_overlap = [a for a in accounts if a not in sc_accs]
            if not non_overlap:
                clash = "、".join(sorted(set(accounts) & sc_accs))
                raise ValueError(f"所选账号 [{clash}] 正被 LLM 副卡占用（禁止主副卡同号撞车），请先释放副卡或改选其他账号。")
            accounts = non_overlap

        strategy = str(payload.get("acquire_strategy") or self.cfg.get("acquire_strategy") or "sequential").strip().lower()
        if strategy not in {"sequential", "race"}:
            strategy = "sequential"

        default_idle = int(self.cfg.get("pro_idle_stop_minutes") or 15) if mode == "pro" else int(self.cfg.get("free_idle_stop_minutes") or 20)
        idle_minutes = max(0, min(int(payload.get("idle_stop_minutes", default_idle)), 240))
        queue_max_minutes = max(1, min(int(payload.get("queue_max_minutes", self.cfg.get("queue_max_minutes") or 30)), 180))

        civitai_api_key = str(payload.get("civitai_api_key") or self.cfg.get("civitai_api_key") or "").strip()
        if scenario.get("requires_civitai_key") and not custom_source and not civitai_api_key:
            raise ValueError(
                f"场景 [{scenario['title']}] 需从 Civitai 拉取权重大文件（匿名直连会被跳转登录页）。"
                "请先在下方「Civitai API Key」填写你的免费密钥后再点击启动。"
            )

        enable_dit_cache = bool(payload.get("enable_dit_cache", self.cfg.get("enable_dit_cache", True)))
        cache_mode = str(scenario.get("cache_mode") or "").strip() if enable_dit_cache else ""
        cache_option = str(scenario.get("cache_option") or "").strip() if cache_mode else ""
        offload_policy = str(payload.get("offload_policy") or self.cfg.get("offload_policy") or "auto").strip().lower()
        if offload_policy not in {"auto", "gpu", "cpu_offload"}:
            offload_policy = "auto"
        if "offload_to_cpu" in payload and payload.get("offload_to_cpu") is not None:
            resolved_offload = bool(payload.get("offload_to_cpu"))
        else:
            resolved_offload = resolve_auto_offload(scenario, gpu, offload_policy)

        return {
            "mode": mode,
            "gpu": gpu,
            "high_mem": high_mem,
            "engine": engine,
            "warmup_mode": warmup_mode,
            "force_rebuild_engine": force_rebuild,
            "prebuilt_release_url_template": prebuilt_tpl,
            "diffusers_port": int(self.cfg.get("diffusers_port") or 8090),
            "scenario_id": scenario["id"],
            "scenario": scenario,
            "model_spec": model_spec,
            "diffusion_fa": bool(payload.get("diffusion_fa", scenario.get("diffusion_fa", True))),
            "offload_policy": offload_policy,
            "offload_to_cpu": resolved_offload,
            "scheduler": str(payload.get("scheduler") or scenario.get("default_scheduler") or "").strip(),
            "sigmas": str(payload.get("sigmas") or scenario.get("default_sigmas") or "").strip(),
            "flow_shift": payload.get("flow_shift", scenario.get("default_flow_shift")),
            "enable_dit_cache": enable_dit_cache,
            "cache_mode": cache_mode,
            "cache_option": cache_option,
            "clip_skip": int(payload.get("clip_skip", scenario.get("clip_skip", 1)) or 1),
            "drive_cache_enabled": bool(payload.get("drive_cache_enabled", self.cfg.get("drive_cache_enabled", True))),
            "drive_cache_account": str(payload.get("drive_cache_account") or self.cfg.get("drive_cache_account") or "auto").strip(),
            "sd_server_port": int(self.cfg.get("sd_server_port") or 8088),
            "comfy_port": int(self.cfg.get("comfy_port") or 8188),
            "civitai_api_key": civitai_api_key,
            "hf_token": str(payload.get("hf_token") or self.cfg.get("hf_token") or "").strip(),
            "accounts": accounts,
            "session_name": str(payload.get("session_name") or self.cfg.get("default_session_name") or "image-studio").strip(),
            "acquire_strategy": strategy,
            "force_takeover": bool(payload.get("force_takeover", False)),
            "race_stagger_sec": float(payload.get("race_stagger_sec", 1.5)),
            "queue_retry_on_no_gpu": bool(payload.get("queue_retry_on_no_gpu", self.cfg.get("queue_retry_on_no_gpu", True))),
            "queue_retry_interval_sec": max(5, int(payload.get("queue_retry_interval_sec", self.cfg.get("queue_retry_interval_sec") or 25))),
            "queue_max_minutes": queue_max_minutes,
            "idle_stop_minutes": idle_minutes,
        }

    def start_deploy(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        plan = self.build_deploy_plan(payload)
        with self._lock:
            self._deploy_cancel_event.set()
            self._deploy_gen += 1
            gen = self._deploy_gen
            cancel_ev = threading.Event()
            self._deploy_cancel_event = cancel_ev
            self._active_plan = plan
            self._state.update({
                "mode": plan["mode"],
                "engine": plan["engine"],
                "scenario_id": plan["scenario_id"],
                "gpu": plan["gpu"],
                "high_mem": plan["high_mem"],
                "session_name": plan["session_name"],
                "acquire_strategy": plan["acquire_strategy"],
                "queue_retry_on_no_gpu": plan["queue_retry_on_no_gpu"],
                "idle_stop_minutes": plan["idle_stop_minutes"],
                "stage": "provisioning",
                "progress": 5,
                "ready": False,
                "account": "",
                "message": f"正在通过 {len(plan['accounts'])} 个候选账号申请单个 {plan['gpu']} 算力节点...",
                "last_activity_ts": time.time(),
            })
        self.append_log(
            f"开始部署 [{plan['scenario']['title']}]（引擎: {plan['engine']} | 显卡: {plan['gpu']} | 抢卡策略: {plan['acquire_strategy']}）",
            f"start_deploy gen={gen} accounts={plan['accounts']}",
        )
        t = threading.Thread(target=self._deploy_loop, args=(plan, gen, cancel_ev), daemon=True)
        self._deploy_thread = t
        t.start()
        return self.get_public_status()

    def _is_cancelled(self, gen: int, cancel_ev: threading.Event) -> bool:
        return cancel_ev.is_set() or self._stop_event.is_set() or gen != self._deploy_gen

    def _safe_stop_runtime(self, account: str, session_name: str, reason: str = "") -> None:
        try:
            self.adapter.stop_runtime(account=account, session_name=session_name)
            self.append_log(
                f"已原子释放多余/旧算力节点 [{account}/{session_name}]" + (f"（{reason}）" if reason else ""),
                f"stop_runtime account={account} session={session_name}",
            )
        except Exception as exc:
            self.append_log(f"释放节点 [{account}] 时告警: {exc}", level="warn")

    def _acquire_single_gpu_node(self, plan: Dict[str, Any], gen: int, cancel_ev: threading.Event) -> Tuple[str, str]:
        """Acquire strictly ONE GPU node with cooldown sorting, Pro pending pre-registration,
        staggered 2-by-2 racing, atomic excess release, and 412 interactive protection.
        """
        accounts = self._sort_accounts_by_cooldown(list(plan["accounts"]))
        session_name = plan["session_name"]
        gpu = plan["gpu"]
        high_mem = plan["high_mem"]
        is_pro = plan.get("mode") == "pro"
        force_takeover = bool(plan.get("force_takeover", False))

        # Step 1: 412-safe adoption check first (reuses warm GPU + cached weights)
        for acc in accounts:
            if self._is_cancelled(gen, cancel_ev):
                raise RuntimeError("部署已取消")
            try:
                adopted = self.adapter.adopt_runtime(account=acc, session_name=session_name, gpu=gpu)
                if isinstance(adopted, dict) and adopted.get("adopted"):
                    chosen_sess = str(adopted.get("session_name") or session_name)
                    if is_pro:
                        self._register_pending_pro(acc, chosen_sess, gpu)
                        self._mark_pro_active(acc, chosen_sess)
                    self.append_log(f"已领养账号 [{acc}] 在线 {gpu} 运行时（免重申防 412，保留云端缓存）")
                    return acc, chosen_sess
            except Exception as exc:
                self.append_log(f"前置领养账号 [{acc}] 运行时未成功（将继续尝试申请新实例）", str(exc), level="warn")
                continue

        # Step 2: Acquire new runtime via sequential failover or 2-by-2 staggered race
        if plan["acquire_strategy"] == "race" and len(accounts) > 1:
            return self._acquire_via_race(accounts, plan, gen, cancel_ev)

        last_err = ""
        conflict_412: List[str] = []
        for acc in accounts:
            if self._is_cancelled(gen, cancel_ev):
                raise RuntimeError("部署已取消")
            self.append_log(f"正在向账号 [{acc}] 申请 {gpu} 运行时...")
            if is_pro:
                self._register_pending_pro(acc, session_name, gpu)
            try:
                if force_takeover:
                    with contextlib.suppress(Exception):
                        self.adapter.stop_runtime(account=acc, stop_all_for_account=True)
                self.adapter.create_runtime(account=acc, session_name=session_name, gpu=gpu, high_mem=high_mem, assign_retries=1)
                if is_pro:
                    self._mark_pro_active(acc, session_name)
                self.append_log(f"账号 [{acc}] 成功抢到 {gpu} 算力节点！")
                return acc, session_name
            except Exception as exc:
                last_err = str(exc)
                if is_pro and is_pro_rejection_cleanable(last_err):
                    self._clear_pending_pro(acc, session_name)
                if is_412_conflict_error(last_err) or is_already_exists_error(last_err):
                    adopted = None
                    try:
                        adopted = self.adapter.adopt_runtime(account=acc, session_name=session_name, gpu=gpu)
                    except Exception as adopt_exc:
                        self.append_log(f"账号 [{acc}] 尝试领养已有会话时失败: {adopt_exc}", level="warn")
                    if isinstance(adopted, dict) and adopted.get("adopted"):
                        chosen_sess = str(adopted.get("session_name") or session_name)
                        if is_pro:
                            self._register_pending_pro(acc, chosen_sess, gpu)
                            self._mark_pro_active(acc, chosen_sess)
                        self.append_log(f"已接管账号 [{acc}] 现有 {gpu} 会话（免重申防冲突）")
                        return acc, chosen_sess
                    if is_already_exists_error(last_err) and not force_takeover:
                        conflict_412.append(acc)
                        self.append_log(f"账号 [{acc}] 已存在同名会话 [{session_name}] 且未能自动领养，已停止空转重试（请在界面确认接管或先释放）。", last_err, level="warn")
                        continue
                    conflict_412.append(acc)
                    self.append_log(f"账号 [{acc}] 返回 HTTP 412（疑似浏览器网页端占用了运行时，已保护不擅自强杀）", last_err, level="warn")
                    continue
                if is_deterministic_error(last_err):
                    raise RuntimeError(f"确定性配置错误（已熔断，不继续消耗账号）: {last_err}") from exc
                if "quota" in last_err.lower() or "usage limit" in last_err.lower():
                    with self._lock:
                        self._account_cooldown_until[acc] = time.time() + 1800.0
                self.append_log(f"账号 [{acc}] 申请 {gpu} 未成功，切换下一账号...", last_err, level="warn")

        if conflict_412 and len(conflict_412) == len(accounts):
            self._update_state(
                stage="conflict_412",
                ready=False,
                conflict_412_accounts=conflict_412,
                message=f"HTTP 412 冲突：账号 {', '.join(conflict_412)} 已有外部运行中实例，请在界面确认是否接管",
            )
            raise RuntimeError(f"HTTP_412_CONFLICT: 账号 {', '.join(conflict_412)} 已有外部运行中实例（未擅自强杀）")
        raise RuntimeError(f"全部候选账号暂未抢到 {gpu}: {last_err}")

    def _acquire_via_race(
        self,
        accounts: List[str],
        plan: Dict[str, Any],
        gen: int,
        cancel_ev: threading.Event,
    ) -> Tuple[str, str]:
        """2-by-2 staggered race (1.5s stagger): immediately wake main thread on first win via win_ev,
        and atomically release any late excess wins in the background.
        """
        session_name = plan["session_name"]
        gpu = plan["gpu"]
        high_mem = plan["high_mem"]
        is_pro = plan.get("mode") == "pro"
        stagger_sec = max(0.0, float(plan.get("race_stagger_sec", 1.5)))
        self.append_log(f"启动两两错峰竞速抢卡（{len(accounts)} 账号，组内错峰 {stagger_sec:.1f}s，胜出即刻开跑、冗余卡自动归还）...")

        errors: List[str] = []
        conflict_412: List[str] = []

        for pair_start in range(0, len(accounts), 2):
            if self._is_cancelled(gen, cancel_ev):
                raise RuntimeError("部署已取消")
            pair = accounts[pair_start : pair_start + 2]
            winner_lock = threading.Lock()
            winner: List[Tuple[str, str]] = []
            win_ev = threading.Event()
            done_count = [0]
            all_done = threading.Event()

            def _worker(slot_idx: int, acc: str) -> None:
                try:
                    if slot_idx > 0 and stagger_sec > 0:
                        if win_ev.wait(stagger_sec) or self._is_cancelled(gen, cancel_ev):
                            return
                    if win_ev.is_set() or self._is_cancelled(gen, cancel_ev):
                        return
                    if is_pro:
                        self._register_pending_pro(acc, session_name, gpu)
                    try:
                        self.adapter.create_runtime(account=acc, session_name=session_name, gpu=gpu, high_mem=high_mem, assign_retries=1)
                    except Exception as exc:
                        err_s = str(exc)
                        if is_pro and is_pro_rejection_cleanable(err_s):
                            self._clear_pending_pro(acc, session_name)
                        with winner_lock:
                            errors.append(f"{acc}: {err_s}")
                            if is_412_conflict_error(err_s):
                                conflict_412.append(acc)
                        return

                    is_winner = False
                    with winner_lock:
                        if not winner and not self._is_cancelled(gen, cancel_ev):
                            winner.append((acc, session_name))
                            is_winner = True
                            win_ev.set()
                    if is_winner:
                        if is_pro:
                            self._mark_pro_active(acc, session_name)
                        self.append_log(f"竞速胜出！账号 [{acc}] 成为唯一活跃 {gpu} 节点（零阻塞立即部署）")
                    else:
                        self._safe_stop_runtime(acc, session_name, reason="竞速冗余实例自动归还额度")
                        if is_pro:
                            self._clear_pending_pro(acc, session_name)
                finally:
                    with winner_lock:
                        done_count[0] += 1
                        if done_count[0] >= len(pair):
                            all_done.set()

            for idx, acc in enumerate(pair):
                threading.Thread(target=_worker, args=(idx, acc), daemon=True).start()

            # Wait for EITHER first winner (immediate wakeup!) OR all pair threads finished
            while not (win_ev.is_set() or all_done.is_set() or self._is_cancelled(gen, cancel_ev)):
                win_ev.wait(0.05)

            if winner:
                return winner[0]

        if conflict_412 and len(conflict_412) == len(accounts):
            self._update_state(
                stage="conflict_412",
                ready=False,
                conflict_412_accounts=conflict_412,
                message=f"HTTP 412 冲突：账号 {', '.join(conflict_412)} 已有外部运行中实例，请在界面确认是否接管",
            )
            raise RuntimeError(f"HTTP_412_CONFLICT: 账号 {', '.join(conflict_412)} 已有外部运行中实例")
        raise RuntimeError(f"并发竞速未抢到 {gpu}: {'; '.join(errors[-3:])}")

    def _deploy_loop(self, plan: Dict[str, Any], gen: int, cancel_ev: threading.Event) -> None:
        deploy_id = f"img-{gen}-{secrets.token_hex(4)}"
        plan = dict(plan)
        plan["deploy_id"] = deploy_id
        adapter_engine = get_engine_adapter(plan["engine"])
        retry_round = 0
        queue_start_ts = time.time()
        queue_limit_sec = int(plan.get("queue_max_minutes") or 30) * 60

        try:
            acc = ""
            sess = ""
            while not self._is_cancelled(gen, cancel_ev):
                retry_round += 1
                try:
                    acc, sess = self._acquire_single_gpu_node(plan, gen, cancel_ev)
                    break
                except Exception as exc:
                    if self._is_cancelled(gen, cancel_ev):
                        return
                    err_txt = str(exc)
                    if "HTTP_412_CONFLICT" in err_txt:
                        return
                    if is_deterministic_error(err_txt) or (not plan["queue_retry_on_no_gpu"]):
                        raise
                    elapsed_q = time.time() - queue_start_ts
                    if elapsed_q >= queue_limit_sec:
                        raise RuntimeError(f"低频排队等待已达上限（{plan['queue_max_minutes']} 分钟），暂未抢到 {plan['gpu']}") from exc
                    base_wait = int(plan.get("queue_retry_interval_sec") or 60)
                    wait_s = max(5, int(base_wait + random.uniform(-4.0, 6.0)))
                    rem_min = max(1, int((queue_limit_sec - elapsed_q) / 60))
                    self._update_state(
                        stage="queued",
                        progress=4,
                        queue_attempt=retry_round,
                        message=f"0-CCU 低频排队中：第 {retry_round} 次问卡未命中，{wait_s}s 后重问（剩余上限 ~{rem_min} 分钟）",
                    )
                    self.append_log(f"暂无可用 {plan['gpu']}，第 {retry_round} 次问卡，{wait_s}s 后低频重问（0 CCU 消耗）", err_txt, level="warn")
                    self._retry_now_event.clear()
                    deadline = time.monotonic() + wait_s
                    while time.monotonic() < deadline:
                        if cancel_ev.is_set() or self._stop_event.is_set() or gen != self._deploy_gen:
                            return
                        if self._retry_now_event.is_set():
                            self._retry_now_event.clear()
                            break
                        time.sleep(0.25)

            if self._is_cancelled(gen, cancel_ev):
                if acc:
                    self._safe_stop_runtime(acc, sess, reason="部署已取消，自动归还刚抢到的节点")
                return

            self._update_state(account=acc, session_name=sess, stage="booting", progress=12, message=f"已在 [{acc}] 上挂载 {plan['gpu']}，正在准备无头 Drive 缓存与部署脚本...")
            self._prepare_and_upload_drive_auth(plan, acc, sess)
            deploy_code = adapter_engine.build_deploy_script(plan)
            self._launch_and_poll_remote_deploy(deploy_code, plan, acc, sess, gen, cancel_ev)

            if self._is_cancelled(gen, cancel_ev):
                return

            self._update_state(
                stage="ready",
                progress=100,
                ready=True,
                account=acc,
                session_name=sess,
                last_activity_ts=time.time(),
                message=f"就绪：{plan['scenario']['title']} 已运行在 [{acc}] ({plan['gpu']})",
            )
            self.append_log(f"部署完成！引擎 {plan['engine']} 已在 [{acc}] 上在线待命。")
            self._ensure_monitor_thread()
            self._poll_telemetry_once()
        except Exception as exc:
            if not self._is_cancelled(gen, cancel_ev):
                self._update_state(stage="failed", ready=False, progress=0, message=f"部署失败: {exc}")
                self.append_log(f"部署失败: {exc}", level="error")

    def _prepare_and_upload_drive_auth(self, plan: Dict[str, Any], acc: str, sess: str) -> None:
        """Mint short-lived Drive OAuth token + quota project and upload ephemeral .drive_auth.json."""
        if not plan.get("drive_cache_enabled") or not hasattr(self.adapter, "prepare_drive_cache"):
            return
        if str(plan.get("engine") or "sd-cpp").strip().lower() not in {"sd-cpp", "diffusers"}:
            return
        target_acc = str(plan.get("drive_cache_account") or "auto").strip()
        try:
            ctx = self.adapter.prepare_drive_cache(
                account=target_acc,
                preferred_account=str(self.cfg.get("drive_cache_account") or ""),
                cached_quota_projects=dict(self.cfg.get("drive_quota_projects") or {}),
                auto_enable=False,
                timeout_sec=25.0,
            )
            if isinstance(ctx, dict) and ctx.get("enabled") and ctx.get("access_token"):
                auth_payload = {
                    "access_token": ctx["access_token"],
                    "quota_project_id": ctx.get("quota_project_id") or "",
                    "account": ctx.get("account") or target_acc,
                }
                with tempfile.TemporaryDirectory() as tmpd:
                    local_auth = Path(tmpd) / "drive_auth.json"
                    local_auth.write_text(json.dumps(auth_payload, ensure_ascii=False), encoding="utf-8")
                    self.adapter.upload_file(
                        local_path=str(local_auth),
                        remote_path="/content/colab_image_studio/.drive_auth.json",
                        account=acc,
                        session_name=sess,
                    )
                self.append_log(f"已注入共享 Google Drive REST 缓存令牌（账号: {auth_payload['account']}，无头直连免 drive.mount）")
            else:
                reason = (ctx.get("reason") if isinstance(ctx, dict) else "") or "Drive API 未就绪"
                self.append_log(f"Google Drive 缓存未启用（{reason}），本次自动回退至容器本地目录运行", level="warn")
        except Exception as exc:
            self.append_log(f"注入 Drive 缓存令牌告警（已自动回退容器本地目录）: {exc}", level="warn")

    def _resolve_deploy_timeout_sec(self, plan: Dict[str, Any]) -> float:
        """Return deploy polling timeout: explicit cfg wins; sd-cpp source compile gets 45 min for 2-core T4."""
        if self.cfg.get("deploy_timeout_sec"):
            return max(10.0, float(self.cfg["deploy_timeout_sec"]))
        eng = str(plan.get("engine") or "").strip().lower()
        return 2700.0 if eng == "sd-cpp" else 1200.0

    def _launch_and_poll_remote_deploy(
        self,
        deploy_code: str,
        plan: Dict[str, Any],
        acc: str,
        sess: str,
        gen: int,
        cancel_ev: threading.Event,
    ) -> None:
        """Launch deploy_worker.py detached inside Colab and poll deploy_status.json for live progress."""
        deploy_id = str(plan.get("deploy_id") or "")
        poll_interval = max(0.05, float(self.cfg.get("deploy_poll_interval_sec") or 4.0))
        max_wait_sec = self._resolve_deploy_timeout_sec(plan)

        self.append_log(f"正在向 [{acc}/{sess}] 启动后台无头部署器（实时同步进度条，上限 {int(max_wait_sec // 60)} 分钟）...")
        launcher = (
            "import contextlib, json, os, signal, subprocess, sys, time\n"
            "from pathlib import Path\n"
            "wd = Path('/content/colab_image_studio'); wd.mkdir(parents=True, exist_ok=True)\n"
            "pf = wd / 'deploy_worker.pid'\n"
            "if pf.is_file():\n"
            "    old_pid = pf.read_text(encoding='utf-8').strip()\n"
            "    if old_pid.isdigit() and Path(f'/proc/{old_pid}').exists():\n"
            "        with contextlib.suppress(Exception):\n"
            "            os.killpg(int(old_pid), signal.SIGTERM)\n"
            "            time.sleep(0.5)\n"
            f"script = wd / 'deploy_worker.py'\n"
            f"script.write_text({deploy_code!r}, encoding='utf-8')\n"
            "logf = open(wd / 'deploy_worker.log', 'w', encoding='utf-8')\n"
            "p = subprocess.Popen([sys.executable, str(script)], stdout=logf, stderr=subprocess.STDOUT, start_new_session=True)\n"
            "pf.write_text(str(p.pid), encoding='utf-8')\n"
            "print('DEPLOY_LAUNCHED:' + json.dumps({'pid': p.pid}))\n"
        )
        launch_res = self._run_with_transient_retry(
            lambda: self.adapter.exec_code(code=launcher, account=acc, session_name=sess, timeout_sec=60.0, auto_create=False),
            max_retries=3,
            label="拉起部署器",
        )
        if isinstance(launch_res, dict) and launch_res.get("status") == "error":
            raise RuntimeError(str(launch_res.get("error") or launch_res.get("stderr") or "拉起远端部署器失败"))

        poll_code = (
            "import json\n"
            "from pathlib import Path\n"
            "wd = Path('/content/colab_image_studio')\n"
            "sf = wd / 'deploy_status.json'\n"
            "pf = wd / 'deploy_worker.pid'\n"
            "lf = wd / 'deploy_worker.log'\n"
            "data = json.loads(sf.read_text(encoding='utf-8')) if sf.is_file() else {'stage': 'booting', 'progress': 12, 'message': '正在初始化远端部署器...'}\n"
            "if data.get('stage') not in ('ready', 'failed') and pf.is_file():\n"
            "    pid_s = pf.read_text(encoding='utf-8').strip()\n"
            "    if pid_s.isdigit() and not Path(f'/proc/{pid_s}').exists():\n"
            "        tail = lf.read_text(encoding='utf-8', errors='replace')[-1200:] if lf.is_file() else ''\n"
            "        data = {'stage': 'failed', 'progress': 0, 'message': '远端部署进程意外退出（可能发生 OOM 或异常崩溃）', 'error': tail or 'deploy_worker exited unexpectedly'}\n"
            "print('DEPLOY_STATUS:' + json.dumps(data, ensure_ascii=False))\n"
        )
        class _RemoteDeployFailedError(RuntimeError):
            pass

        deadline = time.monotonic() + max_wait_sec
        last_msg = ""
        consecutive_poll_errors = 0
        max_consecutive_poll_errors = 6
        while not self._is_cancelled(gen, cancel_ev):
            if time.monotonic() > deadline:
                tail_hint = f"（最后进度: {last_msg}）" if last_msg else ""
                raise RuntimeError(
                    f"远端部署超时（已超过 {int(max_wait_sec // 60)} 分钟上限）{tail_hint}；"
                    "若未释放 GPU，可直接再次点击启动，CMake 将自动增量续编已完成的产物"
                )
            if cancel_ev.wait(poll_interval):
                return
            try:
                res = self.adapter.exec_code(code=poll_code, account=acc, session_name=sess, timeout_sec=45.0, auto_create=False)
                consecutive_poll_errors = 0
                stdout = str(res.get("stdout") or "") if isinstance(res, dict) else ""
                st = _extract_marked_json(stdout, "DEPLOY_STATUS:")
                if not st:
                    continue
                if deploy_id and st.get("deploy_id") and st.get("deploy_id") != deploy_id:
                    continue
                stage = str(st.get("stage") or "booting")
                prog = int(st.get("progress") or 15)
                msg = str(st.get("message") or "")
                if msg and msg != last_msg:
                    self.append_log(msg)
                    last_msg = msg
                if stage == "ready":
                    self._update_state(stage="ready", progress=100, message=msg or "推理引擎已就绪")
                    return
                if stage == "failed":
                    raise _RemoteDeployFailedError(str(st.get("error") or msg or "远端部署失败"))
                self._update_state(stage=stage, progress=max(12, min(prog, 99)), message=msg or "部署中...")
            except _RemoteDeployFailedError as exc:
                raise RuntimeError(str(exc)) from None
            except Exception as exc:
                if is_session_gone_error(str(exc)):
                    raise RuntimeError(f"远端部署内核已离线或被回收（SessionNotFound），已立即中止轮询: {exc}") from exc
                consecutive_poll_errors += 1
                self.append_log(
                    f"轮询部署进度暂遇内核响应超时/波动（第 {consecutive_poll_errors}/{max_consecutive_poll_errors} 次，后台部署仍在继续，自动重试）: {exc}",
                    level="warn",
                )
                if consecutive_poll_errors >= max_consecutive_poll_errors:
                    raise RuntimeError(
                        f"远端部署轮询连续 {consecutive_poll_errors} 次无响应（可能 Colab 节点断联或被回收），最后错误: {exc}"
                    ) from exc

    def _ensure_monitor_thread(self) -> None:
        if self._monitor_thread and self._monitor_thread.is_alive():
            return
        self._monitor_thread = threading.Thread(target=self._monitor_loop, daemon=True)
        self._monitor_thread.start()

    def _poll_telemetry_once(self) -> None:
        st = self.get_public_status()
        if not st.get("ready") or not st.get("account") or self._generating:
            return
        engine = get_engine_adapter(st.get("engine") or "sd-cpp")
        code = engine.build_health_probe_code(self._active_plan)
        try:
            res = self.adapter.exec_code(
                code=code,
                account=st["account"],
                session_name=st["session_name"],
                timeout_sec=25.0,
                auto_create=False,
            )
            stdout = str(res.get("stdout") or "") if isinstance(res, dict) else ""
            parsed = _extract_marked_json(stdout, "TELEMETRY_JSON:")
            if parsed:
                gpu_raw = parsed.get("gpu") if isinstance(parsed.get("gpu"), dict) else {}
                if gpu_raw.get("vram_total_mib"):
                    gpu_raw["vram_total_gib"] = mib_to_gib(gpu_raw["vram_total_mib"])
                    gpu_raw["vram_used_gib"] = mib_to_gib(gpu_raw.get("vram_used_mib") or 0)
                drive_sync = parsed.get("drive_sync") if isinstance(parsed.get("drive_sync"), dict) else {}
                with self._lock:
                    self._state["telemetry"] = {
                        "gpu": gpu_raw,
                        "ram": parsed.get("ram") if isinstance(parsed.get("ram"), dict) else {},
                        "disk": parsed.get("disk") if isinstance(parsed.get("disk"), dict) else {},
                    }
                    if drive_sync:
                        self._state["drive_sync"] = drive_sync
        except Exception as exc:
            if is_session_gone_error(str(exc)):
                self.append_log("检测到云端运行时已离线或被外部回收，状态已自动重置为待机。", str(exc), level="warn")
                self._update_state(
                    stage="idle",
                    progress=0,
                    ready=False,
                    account="",
                    message="云端运行时已离线或被外部回收，请重新点击「启动算力」",
                    telemetry={"gpu": {}, "ram": {}, "disk": {}},
                )

    def _monitor_loop(self) -> None:
        tick = 0
        while not self._stop_event.wait(10.0):
            st = self.get_public_status()
            if not st.get("ready"):
                continue
            idle_min = int(st.get("idle_stop_minutes") or 0)
            if idle_min > 0 and not self._generating:
                elapsed = time.time() - float(st.get("last_activity_ts") or time.time())
                if elapsed >= idle_min * 60:
                    self.append_log(f"空闲已超过 {idle_min} 分钟，自动释放云端 GPU 以节省额度...", level="warn")
                    self.stop_active_runtime(release_colab=True)
                    continue
            tick += 1
            if tick % 3 == 0:
                self._poll_telemetry_once()

    def generate_images(
        self,
        req: GenerateRequest,
        on_image: Optional[Callable[[GeneratedImage, int, int], None]] = None,
        *,
        flow_auto_enhance: Optional[bool] = None,
        edit_intent: str = "",
        safety_mode: str = "uncensored",
    ) -> List[GeneratedImage]:
        """Run 1..N images serially on the single active GPU node, returning each as soon as completed."""
        st = self.get_public_status()
        if not st.get("ready") or not st.get("account"):
            raise RuntimeError("云端生图引擎尚未就绪，请先点击「启动算力」")

        engine = get_engine_adapter(st.get("engine") or "sd-cpp")
        count = max(1, min(int(req.batch_count or 1), 16))
        results: List[GeneratedImage] = []

        with self._gen_lock:
            self._generating = True
            self.mark_activity()
            try:
                if (st.get("engine") or "sd-cpp") == "sd-cpp" and getattr(req, "loras", None):
                    lora_script = build_lora_ensure_script(req.loras, port=int(self.cfg.get("sd_server_port") or 8088))
                    if lora_script:
                        try:
                            self.append_log("正在校验/按需下载 LoRA 权重（新增文件会自动重启 sd-server 索引）...")
                            lr = self.adapter.exec_code(
                                account=str(st.get("account")),
                                session_name=str(st.get("session_name") or "image-studio"),
                                code=lora_script,
                                timeout_sec=300,
                            )
                            lout = str(lr.get("stdout") or "")
                            linfo = _extract_marked_json(lout, "LORA_ENSURE_RESULT:")
                            if linfo and linfo.get("refreshed"):
                                self.append_log("已下载新 LoRA 并热刷新 sd-server 索引（免重启）。")
                            elif "NEEDS_RESTART" in lout:
                                self.append_log("已下载新 LoRA 并完成 sd-server 索引重启。")
                        except Exception as exc:
                            self.append_log(f"警告：自动下载 LoRA 失败，将继续尝试生成：{exc}")
                active_scenario = (self._active_plan.get("scenario") if isinstance(self._active_plan.get("scenario"), dict) else None) or get_scenario(str(st.get("scenario_id") or ""))
                default_sigmas = str(self._active_plan.get("sigmas") or active_scenario.get("default_sigmas") or "").strip()
                auto_expand = bool(self.cfg.get("auto_expand_ahegao", True))
                eff_flow_enhance = bool(self.cfg.get("flow_auto_enhance", True)) if flow_auto_enhance is None else bool(flow_auto_enhance)
                llm_cfg = {
                    "enabled": bool(self.cfg.get("prompt_llm_enabled", False)),
                    "protocol": str(self.cfg.get("prompt_llm_protocol") or "auto").strip(),
                    "base_url": str(self.cfg.get("prompt_llm_base_url") or "").strip(),
                    "api_key": str(self.cfg.get("prompt_llm_api_key") or "").strip(),
                    "model": str(self.cfg.get("prompt_llm_model") or "").strip(),
                }
                for idx in range(count):
                    cur_req = GenerateRequest(**req.__dict__)
                    if cur_req.seed >= 0 and idx > 0:
                        cur_req.seed = cur_req.seed + idx
                    send_req = GenerateRequest(**cur_req.__dict__)
                    raw_prompt_text = cur_req.prompt
                    flow_enhanced = False
                    flow_notes: List[str] = []
                    flow_reason = "disabled"
                    flow_intent = ""
                    flow_engine = "passthrough"
                    if eff_flow_enhance and send_req.mode != "comfy_workflow":
                        try:
                            sidecar_ready = bool(self.llm_sidecar is not None and hasattr(self.llm_sidecar, "is_ready") and self.llm_sidecar.is_ready())
                            sc_call = self.llm_sidecar.chat_complete_json if sidecar_ready else None
                            sc_model = str((self.llm_sidecar.get_public_status() or {}).get("model_alias") or "") if sidecar_ready else ""
                            gw = getattr(self, "gemini_gateway", None)
                            gw_ready = bool(gw is not None and hasattr(gw, "is_ready") and gw.is_ready())
                            gw_call = gw.generate_content if gw_ready else None
                            gw_model = str(getattr(gw, "default_model", "") or "") if gw_ready else ""
                            flow_res = compile_flow_prompt(
                                send_req.prompt,
                                scenario=active_scenario,
                                mode=send_req.mode,
                                edit_intent=edit_intent,
                                safety_mode=safety_mode,
                                enabled=True,
                                current_negative=send_req.negative_prompt,
                                llm_cfg=llm_cfg if llm_cfg["enabled"] else None,
                                allow_llm=True,
                                llm_source=str(self.cfg.get("llm_source") or "auto"),
                                sidecar_call_fn=sc_call,
                                sidecar_model=sc_model,
                                gateway_call_fn=gw_call,
                                gateway_model=gw_model,
                            )
                            flow_reason = str(flow_res.get("reason") or "")
                            flow_intent = str(flow_res.get("intent") or "")
                            flow_engine = str(flow_res.get("engine") or "flow_offline")
                            if flow_engine == "flow_offline_fallback":
                                self.append_log(
                                    f"LLM 导演暂不可用，已安全降级离线防坑：{flow_res.get('fallback_reason') or '未知原因'}",
                                    level="warn",
                                )
                            if flow_res.get("applied") and str(flow_res.get("prompt") or "").strip():
                                send_req.prompt = str(flow_res["prompt"])
                                if not (send_req.negative_prompt or "").strip() and str(flow_res.get("negative_prompt") or "").strip():
                                    send_req.negative_prompt = str(flow_res["negative_prompt"])
                                flow_enhanced = True
                                raw_notes = flow_res.get("notes")
                                if isinstance(raw_notes, str):
                                    flow_notes = [raw_notes.strip()] if raw_notes.strip() else []
                                elif isinstance(raw_notes, (list, tuple)):
                                    flow_notes = [str(x).strip() for x in raw_notes if str(x).strip()]
                                else:
                                    flow_notes = []
                                summary_note = "；".join(flow_notes[:3]) if flow_notes else flow_reason
                                self.append_log(
                                    f"已启用 Flow 智能扩写 [{flow_engine}]（{summary_note}），已保留原句用于画廊对比。"
                                )
                        except Exception as exc:
                            flow_reason = "error_fallback"
                            flow_engine = "flow_offline_fallback"
                            self.append_log(f"Flow 智能扩写跳过，已回退原句直出：{exc}", level="warn")
                    if not flow_enhanced:
                        expanded_prompt, did_expand = apply_safe_ahegao_expansion(
                            send_req.prompt, active_scenario, enabled=auto_expand
                        )
                        if did_expand:
                            send_req.prompt = expanded_prompt
                            self.append_log("已自动安全展开「阿黑颜」以防中文模型误涂黑（可在配置中关闭 auto_expand_ahegao）。")
                    if (
                        send_req.mode == "inpaint"
                        and not default_sigmas
                        and int(send_req.steps) <= 10
                        and round(int(send_req.steps) * float(send_req.strength)) < 7
                    ):
                        bumped = min(12, math.ceil(7 / max(float(send_req.strength), 0.3)))
                        if bumped > int(send_req.steps):
                            self.append_log(
                                f"局部重绘有效步数过低（{send_req.steps}×{send_req.strength:.2f}），已自动补齐总步数至 {bumped}（仅非固定 sigmas 模型）。"
                            )
                            send_req.steps = bumped
                    crop_meta: Optional[Dict[str, Any]] = None
                    if cur_req.mode == "inpaint" and cur_req.init_image_b64 and cur_req.mask_image_b64:
                        dpx = max(0, int(getattr(cur_req, "mask_dilate_px", 4)))
                        bpx = max(0, int(getattr(cur_req, "mask_blur_px", 10)))
                        ppx = max(0, int(getattr(cur_req, "inpaint_padding_px", 48)))
                        if bool(getattr(cur_req, "inpaint_only_masked", True)):
                            with contextlib.suppress(Exception):
                                crop_meta = prepare_inpaint_crop(
                                    cur_req.init_image_b64,
                                    cur_req.mask_image_b64,
                                    padding_px=ppx,
                                    dilate_px=dpx,
                                    feather_px=bpx,
                                )
                        if crop_meta:
                            send_req.init_image_b64 = crop_meta["init_crop_b64"]
                            send_req.mask_image_b64 = crop_meta["mask_crop_b64"]
                            send_req.width = int(crop_meta["crop_width"])
                            send_req.height = int(crop_meta["crop_height"])
                            self.append_log(
                                f"已启用局部裁切重绘: bbox={crop_meta['bbox']} → {send_req.width}×{send_req.height}（羽化 {bpx}px / 扩张 {dpx}px）"
                            )
                        else:
                            with contextlib.suppress(Exception):
                                aligned = align_inpaint_inputs(
                                    cur_req.init_image_b64,
                                    cur_req.mask_image_b64,
                                    width=cur_req.width,
                                    height=cur_req.height,
                                    dilate_px=dpx,
                                    feather_px=bpx,
                                )
                                send_req.init_image_b64 = aligned["init_image_b64"]
                                send_req.mask_image_b64 = aligned["mask_image_b64"]
                                send_req.width = int(aligned["width"])
                                send_req.height = int(aligned["height"])

                    remote_path = f"/content/colab_image_studio/out_{int(time.time())}_{idx}_{secrets.token_hex(3)}.png"
                    code = engine.build_generate_code(send_req, self._active_plan, remote_path)
                    self.append_log(f"正在生成第 {idx + 1}/{count} 张 ({send_req.width}×{send_req.height}, {send_req.steps}步)...")
                    try:
                        res = self._run_with_transient_retry(
                            lambda: self.adapter.exec_code(
                                code=code,
                                account=st["account"],
                                session_name=st["session_name"],
                                timeout_sec=420.0,
                                auto_create=False,
                            ),
                            max_retries=3,
                            label=f"生图 #{idx + 1}",
                            retry_on_timeout=False,
                        )
                    except Exception as exc:
                        if is_session_gone_error(str(exc)):
                            self.append_log("生图时发现云端运行时已离线或被外部回收，状态已自动重置为待机。", str(exc), level="warn")
                            self._update_state(
                                stage="idle",
                                progress=0,
                                ready=False,
                                account="",
                                message="云端运行时已离线或被外部回收，请重新点击「启动算力」",
                                telemetry={"gpu": {}, "ram": {}, "disk": {}},
                            )
                            raise RuntimeError("云端运行时已离线或被外部回收（SessionNotFound），状态已自动重置为待机，请点击「启动算力」重新部署。") from exc
                        raise
                    stdout = str(res.get("stdout") or "") if isinstance(res, dict) else ""
                    info = _extract_marked_json(stdout, "IMAGE_GEN_RESULT:")
                    if not info or not info.get("ok"):
                        err = (res.get("error") or res.get("stderr") or stdout[-400:]) if isinstance(res, dict) else "未知错误"
                        raise RuntimeError(f"远端出图失败: {err}")

                    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpd:
                        local_png = Path(tmpd) / "out.png"
                        self.adapter.download_file(
                            remote_path=remote_path,
                            local_path=str(local_png),
                            account=st["account"],
                            session_name=st["session_name"],
                        )
                        png_bytes = local_png.read_bytes()

                    if cur_req.mode == "inpaint" and cur_req.init_image_b64 and cur_req.mask_image_b64:
                        with contextlib.suppress(Exception):
                            if crop_meta:
                                png_bytes = stitch_inpaint_crop(cur_req.init_image_b64, png_bytes, crop_meta)
                            else:
                                png_bytes = composite_masked_inpaint_png(
                                    cur_req.init_image_b64,
                                    cur_req.mask_image_b64,
                                    png_bytes,
                                    dilate_px=max(0, int(getattr(cur_req, "mask_dilate_px", 4))),
                                    feather_px=max(0, int(getattr(cur_req, "mask_blur_px", 10))),
                                )

                    out_w, out_h = int(cur_req.width), int(cur_req.height)
                    with contextlib.suppress(Exception):
                        import io as _io
                        from PIL import Image as _Image
                        with _Image.open(_io.BytesIO(png_bytes)) as _pim:
                            out_w, out_h = _pim.size

                    actual_steps = info.get("actual_steps")
                    ec_skipped = info.get("easycache_skipped")
                    if isinstance(actual_steps, int) and cur_req.mode in {"txt2img", "img2img", "inpaint", "edit"}:
                        fixed_sigmas_steps = 8 if default_sigmas == "qwen-image-2.1-turbo" else None
                        if cur_req.mode in {"img2img", "inpaint"}:
                            base_steps = fixed_sigmas_steps if fixed_sigmas_steps is not None else int(send_req.steps)
                            expected_steps = max(1, round(base_steps * float(send_req.strength)))
                            steps_mismatch = abs(actual_steps - expected_steps) > 1
                        elif fixed_sigmas_steps is not None:
                            expected_steps = fixed_sigmas_steps
                            steps_mismatch = abs(actual_steps - expected_steps) > 1
                        else:
                            expected_steps = int(send_req.steps)
                            steps_mismatch = actual_steps != expected_steps
                        if steps_mismatch:
                            warn_msg = (
                                f"检测到服务端实际步数({actual_steps})与期望步数({expected_steps}，请求 {send_req.steps})不一致，请检查引擎参数映射！"
                            )
                            self.append_log(warn_msg, level="warn")
                            with self._lock:
                                tel = dict(self._state.get("telemetry") or {})
                                tel["last_warning"] = warn_msg
                                self._state["telemetry"] = tel
                    item = GeneratedImage(
                        png_bytes=png_bytes,
                        seed=int(info.get("seed", cur_req.seed)),
                        width=out_w,
                        height=out_h,
                        elapsed_sec=float(info.get("elapsed_sec") or 0.0),
                        metadata={
                            "prompt": send_req.prompt,
                            "raw_prompt": raw_prompt_text,
                            "flow_enhanced": bool(flow_enhanced),
                            "flow_engine": flow_engine,
                            "flow_notes": flow_notes,
                            "flow_reason": flow_reason,
                            "flow_intent": flow_intent,
                            "negative_prompt": send_req.negative_prompt,
                            "steps": cur_req.steps,
                            "actual_steps": actual_steps,
                            "easycache_skipped": ec_skipped,
                            "cfg_scale": cur_req.cfg_scale,
                            "sampler": cur_req.sampler,
                            "scheduler": send_req.scheduler or str(active_scenario.get("default_scheduler") or ""),
                            "clip_skip": (int(send_req.clip_skip) if send_req.clip_skip is not None else active_scenario.get("clip_skip")),
                            "mode": cur_req.mode,
                            "scenario_id": st.get("scenario_id"),
                            "engine": st.get("engine"),
                            "gpu": st.get("gpu"),
                            "account": st.get("account"),
                        },
                    )
                    results.append(item)
                    self.mark_activity()
                    self.append_log(f"第 {idx + 1}/{count} 张完成（耗时 {item.elapsed_sec:.1f}s，Seed: {item.seed}）")
                    if callable(on_image):
                        on_image(item, idx + 1, count)
            finally:
                self._generating = False
        return results

    def stop_active_runtime(self, *, release_colab: bool = True, force: bool = False) -> Dict[str, Any]:
        with self._lock:
            self._deploy_cancel_event.set()
            self._deploy_gen += 1
            acc = str(self._state.get("account") or "")
            sess = str(self._state.get("session_name") or "")
            pending_pro = list(self._touched_pro_sessions)
            ds = self._state.get("drive_sync") if isinstance(self._state.get("drive_sync"), dict) else {}
        if release_colab and not force and str(ds.get("state") or "") == "syncing":
            self.append_log(f"提醒：后台网盘缓存仍在同步（{ds.get('message') or ''}），本次释放将中断未完成备份。", level="warn")
        released_pairs: set[tuple[str, str]] = set()
        if release_colab and acc:
            self._safe_stop_runtime(acc, sess, reason="用户主动/空闲释放")
            released_pairs.add((acc, sess))
        # Anti-burn sweep: release every pre-registered pending/active Pro session
        if release_colab and pending_pro:
            for item in pending_pro:
                p_acc = str(item.get("account") or "")
                p_sess = str(item.get("session_name") or "")
                if p_acc and (p_acc, p_sess) not in released_pairs:
                    self._safe_stop_runtime(p_acc, p_sess, reason="Pro 防暗烧预登记会话回收")
                    released_pairs.add((p_acc, p_sess))
            with self._lock:
                self._touched_pro_sessions.clear()
            self._persist_pending_pro_sessions()
        self._update_state(
            stage="idle",
            progress=0,
            ready=False,
            account="",
            queue_attempt=0,
            conflict_412_accounts=[],
            message="已释放云端算力节点（待机中）",
            telemetry={"gpu": {}, "ram": {}, "disk": {}},
        )
        return self.get_public_status()

    def shutdown(self, *, release_free: bool = True, **extra_kwargs: Any) -> None:
        """Graceful shutdown: always release Pro sessions (anti-burn), verify zero lingering runtimes, close worker pool."""
        if extra_kwargs:
            if "release_colab" in extra_kwargs and release_free:
                release_free = bool(extra_kwargs["release_colab"])
            self.append_log(f"shutdown() 收到非标准参数 {sorted(extra_kwargs.keys())}，已兼容忽略", level="warn")
        self._stop_event.set()
        self._deploy_cancel_event.set()
        st = self.get_public_status()
        should_release = bool(release_free) or (str(st.get("mode") or "").lower() == "pro")
        if should_release:
            self.stop_active_runtime(release_colab=True, force=True)
            if hasattr(self.adapter, "list_runtimes"):
                with contextlib.suppress(Exception):
                    rt = self.adapter.list_runtimes()
                    items = rt.get("runtimes") if isinstance(rt, dict) else []
                    for r in (items or []):
                        if isinstance(r, dict) and r.get("session_name") == st.get("session_name") and r.get("account"):
                            self._safe_stop_runtime(str(r["account"]), str(r["session_name"]), reason="退出归零二次兜底回收")
        else:
            # Even when keeping Free warm runtime, sweep any touched Pro sessions
            with self._lock:
                pending_pro = list(self._touched_pro_sessions)
            for item in pending_pro:
                p_acc = str(item.get("account") or "")
                p_sess = str(item.get("session_name") or "")
                if p_acc:
                    self._safe_stop_runtime(p_acc, p_sess, reason="Pro 防暗烧止费回收")
            if pending_pro:
                with self._lock:
                    self._touched_pro_sessions.clear()
                self._persist_pending_pro_sessions()
        # Cascade shutdown to LLM sidecar BEFORE closing shared worker pool
        if self.llm_sidecar is not None and hasattr(self.llm_sidecar, "shutdown"):
            with contextlib.suppress(Exception):
                self.llm_sidecar.shutdown(release_free=bool(release_free))
        with contextlib.suppress(Exception):
            self.adapter.close()
