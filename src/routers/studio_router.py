"""FastAPI router for Colab Image Studio WebUI & system control endpoints."""

from __future__ import annotations

import os
import subprocess
import threading
import time
import urllib.parse
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field

try:
    from ..core.bridge_adapter import detect_colab_cli_version
    from ..core.desktop_shell import compute_split_build_ids
    from ..core.engine_base import GenerateRequest, LoraSpec
    from ..core.model_catalog import (
        FREE_ALLOWED_GPUS,
        PRO_ALLOWED_GPUS,
        SINGLE_SHAPE_GPUS,
        assess_vram_fit,
        get_default_scenario_id,
        get_scenario,
        list_curated_loras,
        list_scenarios,
    )
    from ..core.prompt_guard import analyze_prompt_risks
    from ..core.image_edit_utils import (
        EDIT_INTENTS,
        apply_mask_bleed_b64,
        generate_color_mask_and_pretint,
        recommend_edit_settings,
        recommend_intent_route,
    )
    from ..core.prompt_optimizer import SHOT_PRESETS, STYLE_PRESETS, compile_flow_prompt, optimize_prompt, test_llm_connection
    from ..core.storage_utils import atomic_write_json
except (ImportError, ValueError):
    from core.bridge_adapter import detect_colab_cli_version  # type: ignore
    from core.desktop_shell import compute_split_build_ids  # type: ignore
    from core.engine_base import GenerateRequest, LoraSpec  # type: ignore
    from core.model_catalog import (  # type: ignore
        FREE_ALLOWED_GPUS,
        PRO_ALLOWED_GPUS,
        SINGLE_SHAPE_GPUS,
        assess_vram_fit,
        get_default_scenario_id,
        get_scenario,
        list_curated_loras,
        list_scenarios,
    )
    from core.prompt_guard import analyze_prompt_risks  # type: ignore
    from core.image_edit_utils import (  # type: ignore
        EDIT_INTENTS,
        apply_mask_bleed_b64,
        generate_color_mask_and_pretint,
        recommend_edit_settings,
        recommend_intent_route,
    )
    from core.prompt_optimizer import SHOT_PRESETS, STYLE_PRESETS, compile_flow_prompt, optimize_prompt, test_llm_connection  # type: ignore
    from core.storage_utils import atomic_write_json  # type: ignore


class LoraItemIn(BaseModel):
    name: str
    weight: float = 0.8
    url: str = ""


class GenerateBody(BaseModel):
    prompt: str = Field(default="")
    negative_prompt: str = Field(default="")
    width: int = Field(default=1024, ge=256, le=2048)
    height: int = Field(default=1024, ge=256, le=2048)
    steps: int = Field(default=12, ge=1, le=80)
    cfg_scale: float = Field(default=1.0, ge=0.5, le=20.0)
    sampler: str = Field(default="euler")
    scheduler: str = Field(default="")
    clip_skip: Optional[int] = Field(default=None, ge=1, le=12)
    seed: int = Field(default=-1)
    batch_count: int = Field(default=1, ge=1, le=16)
    strength: float = Field(default=0.75, ge=0.05, le=1.0)
    init_image_b64: Optional[str] = None
    mask_image_b64: Optional[str] = None
    mask_dilate_px: int = Field(default=4, ge=0, le=24)
    mask_bleed_px: int = Field(default=8, ge=0, le=32)
    mask_blur_px: int = Field(default=10, ge=0, le=32)
    inpaint_only_masked: bool = Field(default=True)
    inpaint_padding_px: int = Field(default=48, ge=0, le=128)
    loras: List[LoraItemIn] = Field(default_factory=list)
    mode: str = Field(default="txt2img")
    parent_id: str = Field(default="")
    is_nsfw: Optional[bool] = None
    flow_auto_enhance: Optional[bool] = Field(default=None)
    edit_intent: str = Field(default="")
    safety_mode: str = Field(default="uncensored")
    comfy_workflow: Optional[Dict[str, Any]] = None


def _is_runtime_token_expired(rt: Dict[str, Any]) -> bool:
    exp_raw = str(rt.get("token_expires_at") or "").strip()
    if not exp_raw:
        return False
    try:
        dt = datetime.fromisoformat(exp_raw.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt < datetime.now(timezone.utc)
    except Exception:
        return False


def _sanitize_config_for_ui(raw_cfg: Dict[str, Any]) -> Dict[str, Any]:
    """Return a browser-safe copy of config without plaintext API keys."""
    safe = dict(raw_cfg)
    civitai = str(safe.pop("civitai_api_key", "") or "").strip()
    hf_tok = str(safe.pop("hf_token", "") or "").strip()
    llm_key = str(safe.pop("prompt_llm_api_key", "") or "").strip()
    safe["has_civitai_api_key"] = bool(civitai)
    safe["has_hf_token"] = bool(hf_tok)
    safe["has_prompt_llm_api_key"] = bool(llm_key)
    safe["flow_auto_enhance"] = bool(raw_cfg.get("flow_auto_enhance", True))
    safe["auto_expand_ahegao"] = bool(raw_cfg.get("auto_expand_ahegao", True))
    return safe


def build_studio_router(
    *,
    app_id: str,
    src_dir: Path,
    config_file: Path,
    data_dir: Path,
    cfg: Dict[str, Any],
    adapter: Any,
    runtime_mgr: Any,
    gallery: Any,
    boot_build_id: str,
) -> APIRouter:
    router = APIRouter()

    boot_ids = compute_split_build_ids(src_dir, use_cache=False)
    boot_backend_id = boot_ids["backend_build_id"]
    boot_frontend_id = boot_ids["frontend_build_id"]

    @router.get("/api/health")
    def api_health(request: Request) -> Dict[str, Any]:
        if getattr(request.app.state, "shutting_down", False):
            raise HTTPException(status_code=503, detail="shutting_down")
        disk = compute_split_build_ids(src_dir, use_cache=True)
        backend_stale = bool(disk["backend_build_id"] and disk["backend_build_id"] != boot_backend_id)
        frontend_stale = bool(disk["frontend_build_id"] and disk["frontend_build_id"] != boot_frontend_id)
        return {
            "ok": True,
            "app_id": app_id,
            "pid": os.getpid(),
            "build_id": boot_build_id,
            "backend_build_id": boot_backend_id,
            "frontend_build_id": boot_frontend_id,
            "disk_backend_build_id": disk["backend_build_id"],
            "disk_frontend_build_id": disk["frontend_build_id"],
            "backend_stale": backend_stale,
            "frontend_stale": frontend_stale,
            "build_stale": backend_stale,
            "ts": time.time(),
        }

    @router.get("/api/bootstrap")
    def api_bootstrap() -> Dict[str, Any]:
        cli_info = detect_colab_cli_version(src_dir.parent, str(cfg.get("colab_bridge_home") or ""))
        sidecar = getattr(runtime_mgr, "llm_sidecar", None)
        sidecar_st = sidecar.get_public_status() if (sidecar is not None and hasattr(sidecar, "get_public_status")) else {"stage": "idle", "ready": False, "builder_available": False}
        return {
            "ok": True,
            "config": _sanitize_config_for_ui(cfg),
            "llm_sidecar": sidecar_st,
            "gemini_gateway": (getattr(runtime_mgr, "gemini_gateway", None).get_public_status() if getattr(runtime_mgr, "gemini_gateway", None) is not None else None),
            "sidecar_available": bool(sidecar_st.get("builder_available", False)),
            "scenarios": list_scenarios(),
            "curated_loras": list_curated_loras(),
            "edit_intents": [dict(x) for x in EDIT_INTENTS],
            "default_scenario_id": get_default_scenario_id(),
            "free_gpus": list(FREE_ALLOWED_GPUS),
            "pro_gpus": list(PRO_ALLOWED_GPUS),
            "single_shape_gpus": sorted(SINGLE_SHAPE_GPUS),
            "status": runtime_mgr.get_public_status(),
            "gallery": gallery.list_items(limit=60),
            "colab_cli": cli_info,
            "optimizer_styles": [{"id": k, "label": v["label"]} for k, v in STYLE_PRESETS.items()],
            "optimizer_shots": [{"id": k, "label": v["label"]} for k, v in SHOT_PRESETS.items()],
        }

    @router.get("/api/loras/curated")
    async def api_curated_loras() -> Dict[str, Any]:
        return {"ok": True, "loras": list_curated_loras()}

    @router.get("/api/vram-assess")
    def api_vram_assess(estimated_gib: float = 7.8, gpu: str = "T4") -> Dict[str, Any]:
        return {"ok": True, "assessment": assess_vram_fit(estimated_gib, gpu)}

    @router.get("/api/accounts")
    def api_accounts(refresh: bool = False) -> Dict[str, Any]:
        rt_warning = ""
        try:
            with ThreadPoolExecutor(max_workers=2) as pool:
                fut_acc = pool.submit(adapter.list_accounts, refresh_usage=refresh)
                fut_rt = pool.submit(adapter.list_runtimes, sync_remote=refresh) if hasattr(adapter, "list_runtimes") else None
                acc_data = fut_acc.result()
                rt_data: Dict[str, Any] = {"runtimes": []}
                if fut_rt is not None:
                    try:
                        rt_data = fut_rt.result() or {"runtimes": []}
                    except Exception as rt_exc:
                        rt_warning = str(rt_exc)
        except Exception as exc:
            return {"ok": False, "accounts": [], "runtimes": [], "error": str(exc)}

        raw_accounts = acc_data.get("accounts") if isinstance(acc_data, dict) else []
        raw_runtimes_all = rt_data.get("runtimes") if isinstance(rt_data, dict) else []
        raw_runtimes: List[Dict[str, Any]] = []
        stale_filtered = 0
        for rt in (raw_runtimes_all or []):
            if not isinstance(rt, dict):
                continue
            if (not refresh) and _is_runtime_token_expired(rt):
                stale_filtered += 1
                continue
            raw_runtimes.append(rt)

        rt_by_acc: Dict[str, List[Dict[str, Any]]] = {}
        for rt in raw_runtimes:
            rt_by_acc.setdefault(str(rt.get("account") or ""), []).append(rt)

        enriched: List[Dict[str, Any]] = []
        for acc in (raw_accounts or []):
            if not isinstance(acc, dict):
                continue
            name = str(acc.get("account") or acc.get("name") or "")
            tier = str(acc.get("tier") or "free").lower()
            enriched.append({**acc, "account": name, "tier": tier, "active_runtimes": rt_by_acc.get(name, [])})

        enriched.sort(key=lambda a: (0 if a["tier"] == "free" else 1, a["account"]))
        return {
            "ok": True,
            "refreshed_at": time.strftime("%H:%M:%S"),
            "warning": rt_warning,
            "stale_runtimes_filtered": stale_filtered,
            "default_account": acc_data.get("default_account") if isinstance(acc_data, dict) else None,
            "low_ccu_warnings": acc_data.get("low_ccu_warnings") if isinstance(acc_data, dict) else [],
            "accounts": enriched,
            "runtimes": raw_runtimes,
        }

    @router.post("/api/accounts/login/start")
    def api_login_start(payload: Dict[str, Any]) -> Dict[str, Any]:
        try:
            res = adapter.login_start(
                account_hint=(payload or {}).get("account_hint") or None,
                label=(payload or {}).get("label") or None,
                open_browser=bool((payload or {}).get("open_browser", True)),
            )
            return {"ok": True, "data": res}
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.post("/api/accounts/login/finish")
    def api_login_finish(payload: Dict[str, Any]) -> Dict[str, Any]:
        body = payload or {}
        flow_id = str(body.get("flow_id") or "").strip()
        code = str(body.get("code") or "").strip()
        if not flow_id or not code:
            raise HTTPException(status_code=400, detail="flow_id 和授权码（或回调地址）均不能为空")
        try:
            res = adapter.login_finish(
                flow_id=flow_id,
                code=code,
                account=body.get("account") or None,
                label=body.get("label") or None,
            )
            return {"ok": True, "data": res}
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.post("/api/accounts/default")
    def api_set_default_account(payload: Dict[str, Any]) -> Dict[str, Any]:
        acct = str((payload or {}).get("account") or "").strip()
        if not acct:
            raise HTTPException(status_code=400, detail="account 不能为空")
        try:
            res = adapter.set_default_account(acct)
            return {"ok": True, "data": res}
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.delete("/api/accounts/{account_name}")
    def api_remove_account(account_name: str) -> Dict[str, Any]:
        acct = str(account_name or "").strip()
        if not acct:
            raise HTTPException(status_code=400, detail="account 不能为空")
        try:
            res = adapter.remove_account(acct)
            return {"ok": True, "data": res}
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.post("/api/runtimes/stop")
    def api_stop_account_runtime(payload: Dict[str, Any]) -> Dict[str, Any]:
        body = payload or {}
        account = str(body.get("account") or "").strip()
        if not account:
            raise HTTPException(status_code=400, detail="account 不能为空")
        try:
            res = adapter.stop_runtime(
                account=account,
                session_name=body.get("session_name") or None,
                stop_all_for_account=bool(body.get("stop_all_for_account", False)),
            )
            return {"ok": True, "data": res}
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.get("/api/drive/status")
    def api_drive_status(account: str = "", auto_enable: bool = False) -> Dict[str, Any]:
        if not hasattr(adapter, "prepare_drive_cache"):
            return {"ok": True, "enabled": False, "reason": "当前适配器未启用 Drive 状态检测"}
        try:
            target = (account or "").strip() or str(cfg.get("drive_cache_account") or "auto")
            res = adapter.prepare_drive_cache(
                account=target,
                preferred_account=str(cfg.get("drive_cache_account") or ""),
                cached_quota_projects=dict(cfg.get("drive_quota_projects") or {}),
                auto_enable=bool(auto_enable),
                timeout_sec=40.0 if auto_enable else 20.0,
            )
            if isinstance(res, dict) and isinstance(res.get("quota_map_updates"), dict) and res["quota_map_updates"]:
                merged = dict(cfg.get("drive_quota_projects") or {})
                merged.update(res["quota_map_updates"])
                cfg["drive_quota_projects"] = merged
                atomic_write_json(config_file, cfg)
            if isinstance(res, dict):
                safe_res = dict(res)
                safe_res.pop("access_token", None)
                return safe_res
            return {"ok": False, "enabled": False, "reason": "无效返回"}
        except Exception as exc:
            return {"ok": False, "enabled": False, "reason": str(exc)}

    @router.post("/api/config")
    def api_save_config(payload: Dict[str, Any]) -> Dict[str, Any]:
        allowed_keys = {
            "preferred_mode",
            "default_session_name",
            "default_engine",
            "warmup_mode",
            "force_rebuild_engine",
            "prebuilt_release_url_template",
            "enable_dit_cache",
            "offload_policy",
            "active_scenario",
            "acquire_strategy",
            "queue_retry_on_no_gpu",
            "queue_retry_interval_sec",
            "queue_max_minutes",
            "free_idle_stop_minutes",
            "pro_idle_stop_minutes",
            "drive_cache_enabled",
            "drive_cache_account",
            "selected_accounts",
            "selected_accounts_free",
            "selected_accounts_pro",
            "proxy_url",
            "prompt_llm_enabled",
            "prompt_llm_protocol",
            "prompt_llm_base_url",
            "prompt_llm_model",
            "gemini_gateway_upstream_url",
            "gemini_gateway_model",
            "llm_source",
            "llm_sidecar_mode",
            "llm_sidecar_gpu",
            "llm_sidecar_model",
            "llm_sidecar_accounts_free",
            "llm_sidecar_accounts_pro",
            "llm_sidecar_free_idle_minutes",
            "llm_sidecar_pro_idle_minutes",
            "flow_auto_enhance",
            "auto_expand_ahegao",
        }
        for k, v in payload.items():
            if k in allowed_keys:
                if k == "prebuilt_release_url_template" and not str(v or "").strip() and str(cfg.get(k) or "").strip():
                    continue
                cfg[k] = v
        # Preserve stored secrets unless a non-empty new value or explicit clear flag is sent
        for sec_key, clear_flag in (
            ("civitai_api_key", "clear_civitai_api_key"),
            ("hf_token", "clear_hf_token"),
            ("prompt_llm_api_key", "clear_prompt_llm_api_key"),
        ):
            if payload.get(clear_flag):
                cfg[sec_key] = ""
            elif sec_key in payload and str(payload.get(sec_key) or "").strip():
                cfg[sec_key] = str(payload[sec_key]).strip()
        atomic_write_json(config_file, cfg)
        gw = getattr(runtime_mgr, "gemini_gateway", None)
        if gw is not None:
            gw.configure(
                upstream_url=str(cfg.get("gemini_gateway_upstream_url") or "") or None,
                default_model=str(cfg.get("gemini_gateway_model") or "") or None,
                proxy_url=str(cfg.get("proxy_url") or ""),
            )
        return {"ok": True, "config": _sanitize_config_for_ui(cfg)}

    @router.post("/api/prompt/optimize")
    def api_prompt_optimize(payload: Dict[str, Any]) -> Dict[str, Any]:
        body = payload or {}
        raw_prompt = str(body.get("prompt") or "").strip()
        if not raw_prompt:
            raise HTTPException(status_code=400, detail="请先输入简短想法或关键词后再点击优化")
        scenario_id = str(body.get("scenario_id") or cfg.get("active_scenario") or get_default_scenario_id())
        scenario = get_scenario(scenario_id)
        llm_cfg = {
            "enabled": bool(cfg.get("prompt_llm_enabled", False)),
            "protocol": str(cfg.get("prompt_llm_protocol") or "auto").strip(),
            "base_url": str(cfg.get("prompt_llm_base_url") or "").strip(),
            "api_key": str(cfg.get("prompt_llm_api_key") or "").strip(),
            "model": str(cfg.get("prompt_llm_model") or "").strip(),
        }
        llm_source = str(body.get("llm_source") or cfg.get("llm_source") or "auto").strip().lower()
        gw = getattr(runtime_mgr, "gemini_gateway", None)
        use_gw = bool(gw is not None and gw.is_ready() and llm_source in {"gemini_gateway", "auto"})
        if llm_source == "auto" and bool(cfg.get("prompt_llm_enabled", False)):
            use_gw = bool(gw is not None and gw.is_ready() and not str(cfg.get("prompt_llm_base_url") or "").strip())
        try:
            res = optimize_prompt(
                raw_prompt,
                scenario=scenario,
                mode=str(body.get("mode") or "txt2img"),
                edit_intent=str(body.get("edit_intent") or ""),
                style=str(body.get("style") or "auto"),
                shot=str(body.get("shot") or "auto"),
                single_frame=bool(body.get("single_frame", True)),
                preserve_human_face=bool(body.get("preserve_human_face", True)),
                explicit_limb_pose=bool(body.get("explicit_limb_pose", True)),
                safety_mode=str(body.get("safety_mode") or "uncensored"),
                text_free_poster=bool(body.get("text_free_poster", False)),
                current_negative=str(body.get("negative_prompt") or ""),
                llm_cfg=llm_cfg,
                gateway_call_fn=(gw.generate_content if use_gw else None),
                gateway_model=(str(getattr(gw, "default_model", "") or "") if use_gw else ""),
            )
            return {"ok": True, **res}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc

    @router.post("/api/prompt/flow-preview")
    def api_prompt_flow_preview(payload: Dict[str, Any]) -> Dict[str, Any]:
        body = payload or {}
        st_cur = runtime_mgr.get_public_status()
        scenario_id = str(body.get("scenario_id") or (st_cur.get("scenario_id") if st_cur.get("ready") else "") or cfg.get("active_scenario") or get_default_scenario_id())
        scenario = get_scenario(scenario_id)
        raw_prompt = str(body.get("prompt") or "")
        default_enabled = bool(cfg.get("flow_auto_enhance", True))
        enabled = default_enabled if body.get("enabled") is None else bool(body.get("enabled"))
        allow_llm = bool(body.get("allow_llm", False))
        llm_cfg = {
            "enabled": bool(cfg.get("prompt_llm_enabled", False)),
            "protocol": str(cfg.get("prompt_llm_protocol") or "auto").strip(),
            "base_url": str(cfg.get("prompt_llm_base_url") or "").strip(),
            "api_key": str(cfg.get("prompt_llm_api_key") or "").strip(),
            "model": str(cfg.get("prompt_llm_model") or "").strip(),
        }
        sidecar = getattr(runtime_mgr, "llm_sidecar", None)
        sc_ready = bool(allow_llm and sidecar is not None and hasattr(sidecar, "is_ready") and sidecar.is_ready())
        sc_call = sidecar.chat_complete_json if sc_ready else None
        sc_model = str((sidecar.get_public_status() or {}).get("model_alias") or "") if sc_ready else ""
        gw = getattr(runtime_mgr, "gemini_gateway", None)
        gw_ready = bool(allow_llm and gw is not None and hasattr(gw, "is_ready") and gw.is_ready())
        gw_call = gw.generate_content if gw_ready else None
        gw_model = str(getattr(gw, "default_model", "") or "") if gw_ready else ""
        try:
            res = compile_flow_prompt(
                raw_prompt,
                scenario=scenario,
                mode=str(body.get("mode") or "txt2img"),
                edit_intent=str(body.get("edit_intent") or ""),
                safety_mode=str(body.get("safety_mode") or "uncensored"),
                enabled=enabled,
                force=bool(body.get("force", False)),
                style=str(body.get("style") or "auto"),
                shot=str(body.get("shot") or "auto"),
                text_free_poster=bool(body.get("text_free_poster", False)),
                current_negative=str(body.get("negative_prompt") or ""),
                llm_cfg=llm_cfg if (allow_llm and llm_cfg["enabled"]) else None,
                allow_llm=allow_llm,
                llm_source=str(body.get("llm_source") or cfg.get("llm_source") or "auto"),
                sidecar_call_fn=sc_call,
                sidecar_model=sc_model,
                gateway_call_fn=gw_call,
                gateway_model=gw_model,
            )
            return {"ok": True, "scenario_id": scenario["id"], "flow_auto_enhance_default": default_enabled, **res}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc

    @router.post("/api/prompt/llm-test")
    def api_prompt_llm_test(payload: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        body = payload or {}
        if body.get("probe_local") and not str(body.get("base_url") or "").strip():
            found = []
            probes = [
                ("Colab Qwen4 Studio", "http://127.0.0.1:18795/v1"),
                ("Ollama", "http://127.0.0.1:11434/v1"),
                ("LM Studio", "http://127.0.0.1:1234/v1"),
                ("llama-server", "http://127.0.0.1:8080/v1"),
            ]
            for label, url in probes:
                try:
                    r = test_llm_connection(url, "", timeout_sec=1.5)
                    if r.get("ok"):
                        item: Dict[str, Any] = {"label": label, "base_url": url, "models": r.get("models") or []}
                        if ":18795" in url:
                            try:
                                import urllib.request as _ur
                                with _ur.urlopen("http://127.0.0.1:18795/api/runtime/status", timeout=1.5) as resp:
                                    qst = json.loads(resp.read().decode("utf-8", errors="replace"))
                                    q_acc = str(((qst.get("status") or qst).get("account")) or "")
                                    if q_acc:
                                        item["active_account"] = q_acc
                                        if q_acc in runtime_mgr.get_active_or_pending_accounts():
                                            item["account_conflict"] = True
                            except Exception:
                                pass
                        found.append(item)
                except Exception:
                    continue
            return {"ok": bool(found), "found": found, "models": (found[0]["models"] if found else [])}
        base_url = str(body.get("base_url") or cfg.get("prompt_llm_base_url") or "").strip()
        api_key = str(body.get("api_key") or "").strip() or str(cfg.get("prompt_llm_api_key") or "").strip()
        protocol = str(body.get("protocol") or cfg.get("prompt_llm_protocol") or "auto").strip()
        if not base_url:
            raise HTTPException(status_code=400, detail="请先填写 LLM API Base URL")
        try:
            return test_llm_connection(base_url, api_key, protocol=protocol)
        except Exception as exc:
            return {"ok": False, "error": str(exc), "models": []}

    @router.get("/api/llm-sidecar/status")
    def api_llm_sidecar_status() -> Dict[str, Any]:
        sidecar = getattr(runtime_mgr, "llm_sidecar", None)
        if sidecar is None:
            return {"ok": True, "status": {"stage": "idle", "ready": False, "builder_available": False}}
        return {"ok": True, "status": sidecar.get_public_status()}

    # --- Built-in Google AI Studio Gateway management routes ---
    @router.get("/api/gemini-gateway/status")
    def api_gemini_gw_status() -> Dict[str, Any]:
        gw = getattr(runtime_mgr, "gemini_gateway", None)
        if gw is None:
            return {"ok": True, "status": {"ready": False, "keys_total": 0, "keys": [], "prompt_rules": {}}}
        return {"ok": True, "status": gw.get_public_status()}

    @router.post("/api/gemini-gateway/config")
    def api_gemini_gw_config(payload: Dict[str, Any]) -> Dict[str, Any]:
        gw = getattr(runtime_mgr, "gemini_gateway", None)
        if gw is None:
            raise HTTPException(status_code=503, detail="内置 Gemini 网关未初始化")
        body = payload or {}
        if "upstream_url" in body and str(body.get("upstream_url") or "").strip():
            cfg["gemini_gateway_upstream_url"] = str(body["upstream_url"]).strip()
        if "default_model" in body and str(body.get("default_model") or "").strip():
            cfg["gemini_gateway_model"] = str(body["default_model"]).strip()
        gw.configure(
            upstream_url=str(cfg.get("gemini_gateway_upstream_url") or ""),
            default_model=str(cfg.get("gemini_gateway_model") or ""),
            proxy_url=str(cfg.get("proxy_url") or ""),
        )
        atomic_write_json(config_file, cfg)
        return {"ok": True, "status": gw.get_public_status()}

    @router.post("/api/gemini-gateway/keys")
    def api_gemini_gw_add_key(payload: Dict[str, Any]) -> Dict[str, Any]:
        gw = getattr(runtime_mgr, "gemini_gateway", None)
        if gw is None:
            raise HTTPException(status_code=503, detail="内置 Gemini 网关未初始化")
        body = payload or {}
        try:
            entry = gw.add_key(str(body.get("key") or ""), label=str(body.get("label") or ""))
            return {"ok": True, "key": entry, "status": gw.get_public_status()}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.patch("/api/gemini-gateway/keys/{key_id}")
    def api_gemini_gw_update_key(key_id: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        gw = getattr(runtime_mgr, "gemini_gateway", None)
        if gw is None:
            raise HTTPException(status_code=503, detail="内置 Gemini 网关未初始化")
        body = payload or {}
        try:
            entry = gw.update_key(
                key_id,
                enabled=(bool(body["enabled"]) if "enabled" in body else None),
                label=(str(body["label"]) if "label" in body else None),
            )
            return {"ok": True, "key": entry, "status": gw.get_public_status()}
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @router.delete("/api/gemini-gateway/keys/{key_id}")
    def api_gemini_gw_delete_key(key_id: str) -> Dict[str, Any]:
        gw = getattr(runtime_mgr, "gemini_gateway", None)
        if gw is None:
            raise HTTPException(status_code=503, detail="内置 Gemini 网关未初始化")
        if not gw.delete_key(key_id):
            raise HTTPException(status_code=404, detail="未找到指定密钥")
        return {"ok": True, "status": gw.get_public_status()}

    @router.get("/api/gemini-gateway/prompts")
    def api_gemini_gw_get_prompts() -> Dict[str, Any]:
        gw = getattr(runtime_mgr, "gemini_gateway", None)
        if gw is None:
            return {"ok": True, "models": {}}
        return {"ok": True, "models": gw.injector.get_all()}

    @router.put("/api/gemini-gateway/prompts")
    def api_gemini_gw_put_prompts(payload: Dict[str, Any]) -> Dict[str, Any]:
        gw = getattr(runtime_mgr, "gemini_gateway", None)
        if gw is None:
            raise HTTPException(status_code=503, detail="内置 Gemini 网关未初始化")
        models = (payload or {}).get("models")
        if not isinstance(models, dict):
            raise HTTPException(status_code=400, detail="models 必须为对象")
        saved = gw.injector.save_all(models)
        return {"ok": True, "models": saved}

    @router.post("/api/gemini-gateway/prompts/preview")
    def api_gemini_gw_preview_prompts(payload: Dict[str, Any]) -> Dict[str, Any]:
        gw = getattr(runtime_mgr, "gemini_gateway", None)
        if gw is None:
            raise HTTPException(status_code=503, detail="内置 Gemini 网关未初始化")
        body = payload or {}
        return {
            "ok": True,
            **gw.injector.preview(
                str(body.get("model") or gw.default_model),
                sample_system=str(body.get("sample_system") or ""),
                sample_user=str(body.get("sample_user") or ""),
            ),
        }

    @router.post("/api/gemini-gateway/models")
    def api_gemini_gw_list_models() -> Dict[str, Any]:
        gw = getattr(runtime_mgr, "gemini_gateway", None)
        if gw is None:
            raise HTTPException(status_code=503, detail="内置 Gemini 网关未初始化")
        return gw.list_models()

    @router.post("/api/llm-sidecar/deploy")
    def api_llm_sidecar_deploy(payload: Dict[str, Any]) -> Dict[str, Any]:
        sidecar = getattr(runtime_mgr, "llm_sidecar", None)
        if sidecar is None:
            raise HTTPException(status_code=503, detail="LLM 副卡管理器未初始化")
        try:
            st = sidecar.start_deploy(payload or {})
            for src_k, dst_k in (
                ("mode", "llm_sidecar_mode"),
                ("gpu", "llm_sidecar_gpu"),
                ("model_id", "llm_sidecar_model"),
                ("model", "llm_sidecar_model"),
            ):
                if src_k in (payload or {}) and str(payload.get(src_k) or "").strip():
                    cfg[dst_k] = str(payload[src_k]).strip()
            if isinstance((payload or {}).get("accounts"), list):
                key = "llm_sidecar_accounts_pro" if str(payload.get("mode") or "free").lower() == "pro" else "llm_sidecar_accounts_free"
                cfg[key] = payload["accounts"]
            atomic_write_json(config_file, cfg)
            return {"ok": True, "status": st}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc

    @router.post("/api/llm-sidecar/stop")
    def api_llm_sidecar_stop() -> Dict[str, Any]:
        sidecar = getattr(runtime_mgr, "llm_sidecar", None)
        if sidecar is None:
            return {"ok": True, "status": {"stage": "idle", "ready": False}}
        return {"ok": True, "status": sidecar.stop(release_colab=True, reason="用户手动释放副卡")}

    @router.post("/api/llm-sidecar/test")
    def api_llm_sidecar_test() -> Dict[str, Any]:
        sidecar = getattr(runtime_mgr, "llm_sidecar", None)
        if sidecar is None or not sidecar.is_ready():
            raise HTTPException(status_code=400, detail="LLM 副卡尚未就绪")
        try:
            res = sidecar.chat_complete_json(
                [
                    {"role": "system", "content": '请只输出JSON：{"prompt":"一句短描述","notes":"ok"}'},
                    {"role": "user", "content": "夕阳下的黑猫坐在窗台"},
                ],
                temperature=0.5,
                max_tokens=160,
                timeout_sec=35.0,
            )
            return {"ok": True, **res}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    @router.get("/api/runtime/status")
    def api_runtime_status(since_seq: int = 0) -> Dict[str, Any]:
        disk = compute_split_build_ids(src_dir, use_cache=True)
        backend_stale = bool(disk["backend_build_id"] and disk["backend_build_id"] != boot_backend_id)
        frontend_stale = bool(disk["frontend_build_id"] and disk["frontend_build_id"] != boot_frontend_id)
        return {
            "ok": True,
            "server_pid": os.getpid(),
            "build_id": boot_build_id,
            "backend_build_id": boot_backend_id,
            "frontend_build_id": boot_frontend_id,
            "disk_backend_build_id": disk["backend_build_id"],
            "disk_frontend_build_id": disk["frontend_build_id"],
            "backend_stale": backend_stale,
            "frontend_stale": frontend_stale,
            "build_stale": backend_stale,
            "status": runtime_mgr.get_public_status(),
            "logs": runtime_mgr.get_logs(since_seq=since_seq),
        }

    @router.post("/api/runtime/deploy")
    def api_runtime_deploy(payload: Dict[str, Any]) -> Dict[str, Any]:
        try:
            # Validate and launch first so invalid combinations (e.g. Diffusers + GGUF) never pollute config.json
            status = runtime_mgr.start_deploy(payload)
            # Persist user's chosen preferences atomically (WYSIWYG state truth)
            for k in (
                "mode",
                "engine",
                "warmup_mode",
                "force_rebuild_engine",
                "prebuilt_release_url_template",
                "enable_dit_cache",
                "offload_policy",
                "scenario_id",
                "acquire_strategy",
                "drive_cache_enabled",
                "drive_cache_account",
            ):
                if k in payload:
                    if k == "prebuilt_release_url_template" and not str(payload.get(k) or "").strip() and str(cfg.get(k) or "").strip():
                        continue
                    mapped = {
                        "mode": "preferred_mode",
                        "engine": "default_engine",
                        "scenario_id": "active_scenario",
                    }.get(k, k)
                    cfg[mapped] = payload[k]
            if isinstance(payload.get("accounts"), list):
                cfg["selected_accounts"] = payload["accounts"]
                mode_key = "selected_accounts_pro" if str(payload.get("mode") or "free").lower() == "pro" else "selected_accounts_free"
                cfg[mode_key] = payload["accounts"]
            for ak in ("selected_accounts_free", "selected_accounts_pro"):
                if isinstance(payload.get(ak), list):
                    cfg[ak] = payload[ak]
            atomic_write_json(config_file, cfg)
            return {"ok": True, "status": status}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc

    @router.post("/api/runtime/stop")
    def api_runtime_stop(release_colab: bool = True) -> Dict[str, Any]:
        st = runtime_mgr.stop_active_runtime(release_colab=release_colab)
        return {"ok": True, "status": st}

    @router.post("/api/runtime/retry-now")
    def api_runtime_retry_now() -> Dict[str, Any]:
        triggered = bool(runtime_mgr.trigger_retry_now()) if hasattr(runtime_mgr, "trigger_retry_now") else False
        return {"ok": True, "triggered": triggered, "status": runtime_mgr.get_public_status()}

    @router.post("/api/prompt/inspect")
    def api_prompt_inspect(payload: Dict[str, Any]) -> Dict[str, Any]:
        body = payload or {}
        st_cur = runtime_mgr.get_public_status()
        sid = str(body.get("scenario_id") or (st_cur.get("scenario_id") if st_cur.get("ready") else "") or cfg.get("active_scenario") or get_default_scenario_id())
        sc = get_scenario(sid)
        eff_cache = str(st_cur.get("cache_mode") if (st_cur.get("ready") and st_cur.get("scenario_id") == sid and "cache_mode" in st_cur) else (sc.get("cache_mode") or ""))
        result = analyze_prompt_risks(
            str(body.get("prompt") or ""),
            negative_prompt=str(body.get("negative_prompt") or ""),
            scenario=sc,
            width=int(body.get("width") or 1024),
            height=int(body.get("height") or 1024),
            steps=(int(body["steps"]) if body.get("steps") is not None else int(sc.get("default_steps") or 12)),
            cfg_scale=float(body.get("cfg_scale") if body.get("cfg_scale") is not None else (sc.get("default_cfg") if sc.get("default_cfg") is not None else 1.0)),
            mode=str(body.get("mode") or "txt2img"),
            cache_mode=eff_cache,
            has_init_image=bool(body.get("has_init_image")),
            sampler=str(body.get("sampler") or sc.get("default_sampler") or ""),
            scheduler=str(body.get("scheduler") or sc.get("default_scheduler") or ""),
            clip_skip=(int(body["clip_skip"]) if body.get("clip_skip") is not None else sc.get("clip_skip")),
        )
        return {"ok": True, **result}

    @router.post("/api/edit/pretint")
    def api_edit_pretint(payload: Dict[str, Any]) -> Dict[str, Any]:
        body = payload or {}
        st_cur = runtime_mgr.get_public_status()
        sid = str(body.get("scenario_id") or (st_cur.get("scenario_id") if st_cur.get("ready") else "") or cfg.get("active_scenario") or get_default_scenario_id())
        try:
            res = generate_color_mask_and_pretint(
                str(body.get("image_b64") or ""),
                source_color=str(body.get("source_color") or "green"),
                target_color=str(body.get("target_color") or "burgundy"),
                roi=str(body.get("roi") or "waist_to_hem"),
                min_sat=(float(body["min_sat"]) if body.get("min_sat") is not None else None),
            )
            rec = recommend_edit_settings(sid)
            return {"ok": True, **res, "recommended": rec}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.get("/api/edit/intent-route")
    def api_edit_intent_route(intent: str = "keep_pose", scenario_id: str = "") -> Dict[str, Any]:
        st_cur = runtime_mgr.get_public_status()
        sid = str(
            scenario_id
            or (st_cur.get("scenario_id") if st_cur.get("ready") else "")
            or cfg.get("active_scenario")
            or get_default_scenario_id()
        )
        return {"ok": True, "scenario_id": sid, "route": recommend_intent_route(sid, intent)}

    @router.post("/api/generate")
    def api_generate(body: GenerateBody) -> Dict[str, Any]:
        if body.mode != "comfy_workflow" and not body.prompt.strip():
            raise HTTPException(status_code=400, detail="请输入正向提示词（Prompt）")
        if body.mode in {"img2img", "inpaint", "edit"} and not (body.init_image_b64 or "").strip():
            raise HTTPException(status_code=400, detail=f"模式 [{body.mode}] 必须提供参考底图（init_image_b64）")
        gen_warnings: List[str] = []
        if body.mode in {"txt2img", "img2img", "inpaint", "edit"}:
            st_cur = runtime_mgr.get_public_status()
            active_sid = str((st_cur.get("scenario_id") if st_cur.get("ready") else "") or cfg.get("active_scenario") or get_default_scenario_id())
            active_sc = get_scenario(active_sid)
            caps = active_sc.get("capabilities") if isinstance(active_sc.get("capabilities"), dict) else {}
            if not caps.get(body.mode, True):
                hint = "请切换至「Qwen-Image-2.1 Turbo」或「NoctQ V4 (Qwen 2.1)」并重新部署。" if body.mode == "edit" else "请切换支持该模式的模型场景后重试。"
                raise HTTPException(
                    status_code=400,
                    detail=f"当前模型 [{active_sc.get('title') or active_sid}] 不支持 [{body.mode}] 模式。{hint}",
                )
            eff_cache_mode = str(st_cur.get("cache_mode") if (st_cur.get("ready") and "cache_mode" in st_cur) else (active_sc.get("cache_mode") or ""))
            risk_report = analyze_prompt_risks(
                body.prompt,
                negative_prompt=body.negative_prompt,
                scenario=active_sc,
                width=body.width,
                height=body.height,
                steps=int(body.steps),
                cfg_scale=float(body.cfg_scale),
                mode=body.mode,
                cache_mode=eff_cache_mode,
                has_init_image=bool((body.init_image_b64 or "").strip()),
                sampler=str(body.sampler or active_sc.get("default_sampler") or ""),
                scheduler=str(body.scheduler or active_sc.get("default_scheduler") or ""),
                clip_skip=(int(body.clip_skip) if body.clip_skip is not None else active_sc.get("clip_skip")),
            )
            for issue in risk_report["issues"]:
                if issue["severity"] in {"high", "warn"}:
                    msg = f"⚠️ 风险提醒：{issue['message']}"
                    gen_warnings.append(issue["message"])
                    runtime_mgr.append_log(msg, level="warn")
        eff_mask_b64 = body.mask_image_b64
        if body.mode == "inpaint" and eff_mask_b64 and body.mask_bleed_px > 0:
            eff_mask_b64 = apply_mask_bleed_b64(eff_mask_b64, bleed_px=body.mask_bleed_px)
        req = GenerateRequest(
            prompt=body.prompt,
            negative_prompt=body.negative_prompt,
            width=body.width,
            height=body.height,
            steps=body.steps,
            cfg_scale=body.cfg_scale,
            sampler=body.sampler,
            scheduler=body.scheduler,
            clip_skip=(int(body.clip_skip) if body.clip_skip is not None else (int(active_sc["clip_skip"]) if body.mode in {"txt2img", "img2img", "inpaint", "edit"} and active_sc.get("clip_skip") is not None else None)),
            seed=body.seed,
            batch_count=body.batch_count,
            strength=body.strength,
            init_image_b64=body.init_image_b64,
            mask_image_b64=eff_mask_b64,
            mask_dilate_px=body.mask_dilate_px,
            mask_blur_px=body.mask_blur_px,
            inpaint_only_masked=body.inpaint_only_masked,
            inpaint_padding_px=body.inpaint_padding_px,
            loras=[LoraSpec(name=x.name, weight=x.weight, url=x.url) for x in body.loras if x.name.strip()],
            mode=body.mode,
            comfy_workflow=body.comfy_workflow,
        )
        saved_records: List[Dict[str, Any]] = []

        def _on_img(item: Any, _idx: int, _total: int) -> None:
            meta = dict(item.metadata)
            meta.update({
                "seed": item.seed,
                "width": item.width,
                "height": item.height,
                "elapsed_sec": item.elapsed_sec,
                "parent_id": body.parent_id or "",
                "is_nsfw": bool(body.is_nsfw) if body.is_nsfw is not None else bool(get_scenario(str(meta.get("scenario_id") or "")).get("uncensored", False)),
            })
            saved_records.append(gallery.save_image(item.png_bytes, meta))

        eff_flow = bool(cfg.get("flow_auto_enhance", True)) if body.flow_auto_enhance is None else bool(body.flow_auto_enhance)
        try:
            runtime_mgr.generate_images(
                req,
                on_image=_on_img,
                flow_auto_enhance=eff_flow,
                edit_intent=body.edit_intent,
                safety_mode=body.safety_mode,
            )
        except Exception as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc
        return {"ok": True, "items": saved_records, "warnings": gen_warnings, "flow_auto_enhance": eff_flow}

    @router.get("/api/gallery")
    def api_gallery(
        limit: int = 200,
        q: str = "",
        scenario_id: str = "",
        mode: str = "",
        favorite_only: bool = False,
        hide_nsfw: bool = False,
        tag: str = "",
        sort: str = "newest",
    ) -> Dict[str, Any]:
        items = gallery.query_items(
            q=q,
            scenario_id=scenario_id,
            mode=mode,
            favorite_only=favorite_only,
            hide_nsfw=hide_nsfw,
            tag=tag,
            sort=sort,
            limit=limit,
        )
        return {"ok": True, "items": items}

    @router.get("/api/gallery/stats")
    def api_gallery_stats() -> Dict[str, Any]:
        return {"ok": True, **gallery.get_stats()}

    @router.post("/api/gallery/cleanup-orphans")
    def api_gallery_cleanup_orphans() -> Dict[str, Any]:
        return {"ok": True, **gallery.cleanup_orphans()}

    @router.post("/api/gallery/batch-delete")
    def api_gallery_batch_delete(payload: Dict[str, Any]) -> Dict[str, Any]:
        ids = [str(x).strip() for x in ((payload or {}).get("ids") or []) if str(x).strip()]
        return {"ok": True, **gallery.batch_delete(ids)}

    @router.post("/api/gallery/batch-zip")
    def api_gallery_batch_zip(payload: Dict[str, Any]) -> Response:
        ids = [str(x).strip() for x in ((payload or {}).get("ids") or []) if str(x).strip()]
        zip_bytes = gallery.build_zip_bytes(ids)
        fname = f"colab-image-studio-{time.strftime('%Y%m%d_%H%M%S')}.zip"
        return Response(
            content=zip_bytes,
            media_type="application/zip",
            headers={"Content-Disposition": f'attachment; filename="{fname}"'},
        )

    @router.patch("/api/gallery/{item_id}")
    def api_gallery_update(item_id: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        body = payload or {}
        item = gallery.update_item(
            item_id,
            favorite=body.get("favorite") if "favorite" in body else None,
            tags=body.get("tags") if "tags" in body else None,
            is_nsfw=body.get("is_nsfw") if "is_nsfw" in body else None,
        )
        if item is None:
            raise HTTPException(status_code=404, detail="记录不存在")
        return {"ok": True, "item": item}

    @router.get("/api/gallery/file/{rel_path:path}")
    def api_gallery_file(rel_path: str) -> FileResponse:
        try:
            p = gallery.resolve_file(rel_path)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if not p.is_file():
            raise HTTPException(status_code=404, detail="图片不存在")
        mtype = "image/webp" if p.suffix.lower() == ".webp" else "image/png"
        return FileResponse(p, media_type=mtype)

    @router.delete("/api/gallery/{item_id}")
    def api_gallery_delete(item_id: str) -> Dict[str, Any]:
        ok = gallery.delete_item(item_id)
        if not ok:
            raise HTTPException(status_code=404, detail="记录不存在")
        return {"ok": True}

    @router.post("/api/system/open-url")
    def api_open_url(payload: Dict[str, Any]) -> Dict[str, Any]:
        raw_url = str((payload or {}).get("url") or "").strip()
        parsed = urllib.parse.urlparse(raw_url)
        if parsed.scheme != "https" or not parsed.netloc:
            raise HTTPException(status_code=400, detail="仅允许打开安全的 HTTPS 链接")
        webbrowser.open(raw_url, new=2)
        return {"ok": True, "url": raw_url}

    @router.post("/api/system/open-folder")
    def api_open_folder(payload: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        raw_path = str((payload or {}).get("path") or "").strip()
        outputs_root = gallery.outputs_dir.resolve()
        outputs_root.mkdir(parents=True, exist_ok=True)
        target = outputs_root if not raw_path else Path(raw_path).resolve()
        allowed_roots = [outputs_root, data_dir.resolve()]
        if not any(target.is_relative_to(r) for r in allowed_roots):
            raise HTTPException(status_code=403, detail="仅允许打开本工具的数据/画廊输出目录")
        if not target.exists():
            raise HTTPException(status_code=404, detail=f"路径不存在: {target}")
        if os.name == "nt":
            if target.is_file():
                subprocess.Popen(["explorer.exe", "/select,", str(target)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            else:
                subprocess.Popen(["explorer.exe", str(target)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return {"ok": True, "path": str(target)}
        return {"ok": False, "unsupported": True, "message": "非 Windows 环境请直接下载原图"}

    @router.post("/api/system/open-gui")
    def api_open_gui(request: Request) -> Dict[str, Any]:
        cb = getattr(request.app.state, "on_open_gui", None)
        if callable(cb):
            threading.Thread(target=cb, daemon=True).start()
        return {"ok": True}

    @router.post("/api/system/shutdown")
    def api_system_shutdown(request: Request, release_free: bool = True) -> Dict[str, Any]:
        def _bg_stop() -> None:
            time.sleep(0.15)
            runtime_mgr.shutdown(release_free=release_free)
            req_shutdown = getattr(request.app.state, "request_shutdown", None)
            if callable(req_shutdown):
                req_shutdown()

        threading.Thread(target=_bg_stop, daemon=True).start()
        msg = "正在释放云端算力并安全退出..." if release_free else "正在退出本地工作台（保留 Free 热机，Pro 会话仍自动止费）..."
        return {"ok": True, "release_free": bool(release_free), "message": msg}

    return router
