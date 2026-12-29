"""Main entry point for Colab Image Studio (FastAPI + Windows Edge --app desktop shell)."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Dict, Optional

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

_SRC_DIR = Path(__file__).resolve().parent
_APP_ROOT = _SRC_DIR.parent
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from core.bridge_adapter import ColabBridgeAdapter
from core.desktop_shell import AppShellConfig, compute_disk_build_id, load_shell_config, run_desktop_main
from core.gallery_store import GalleryStore
from core.gemini_gateway import DEFAULT_GEMINI_MODEL, DEFAULT_OFFICIAL_UPSTREAM, GeminiGateway
from core.llm_sidecar_manager import LlmSidecarManager
from core.model_catalog import get_default_scenario_id
from core.runtime_manager import RuntimeManager
from routers.openai_images_router import build_openai_images_router
from routers.studio_router import build_studio_router

APP_ID = "colab-image-studio"
APP_VERSION = "1.3.4"
DEFAULT_CONFIG: Dict[str, Any] = {
    "port": 18792,
    "preferred_mode": "free",
    "default_session_name": "image-studio",
    "default_engine": "sd-cpp",
    "warmup_mode": "release_first",
    "force_rebuild_engine": False,
    "prebuilt_release_url_template": "https://github.com/deancyl/colab-image-studio/releases/download/prebuilt-sdcpp/sd-cpp-sm{arch}.tar.gz",
    "enable_dit_cache": True,
    "offload_policy": "auto",
    "active_scenario": get_default_scenario_id(),
    "acquire_strategy": "sequential",
    "queue_retry_on_no_gpu": True,
    "queue_retry_interval_sec": 25,
    "free_idle_stop_minutes": 20,
    "pro_idle_stop_minutes": 15,
    "drive_cache_enabled": True,
    "drive_cache_account": "auto",
    "drive_quota_projects": {},
    "sd_server_port": 8088,
    "comfy_port": 8188,
    "diffusers_port": 8090,
    "civitai_api_key": "",
    "hf_token": "",
    "prompt_llm_enabled": False,
    "prompt_llm_protocol": "auto",
    "prompt_llm_base_url": "",
    "prompt_llm_api_key": "",
    "prompt_llm_model": "",
    "gemini_gateway_upstream_url": DEFAULT_OFFICIAL_UPSTREAM,
    "gemini_gateway_model": DEFAULT_GEMINI_MODEL,
    "llm_source": "auto",
    "llm_sidecar_mode": "free",
    "llm_sidecar_gpu": "T4",
    "llm_sidecar_model": "qwen4_unbound",
    "llm_sidecar_accounts_free": [],
    "llm_sidecar_accounts_pro": [],
    "llm_sidecar_free_idle_minutes": 20,
    "llm_sidecar_pro_idle_minutes": 15,
    "selected_accounts": [],
    "selected_accounts_free": [],
    "selected_accounts_pro": [],
    "colab_bridge_home": "",
    "proxy_url": "",
}


def create_app(
    *,
    app_root: Optional[Path] = None,
    adapter_override: Optional[Any] = None,
) -> tuple[FastAPI, RuntimeManager, Dict[str, Any]]:
    root = Path(app_root).resolve() if app_root else _APP_ROOT
    src_dir = _SRC_DIR
    data_dir = root / "data"
    logs_dir = root / "logs"
    config_file = root / "config" / "config.json"
    data_dir.mkdir(parents=True, exist_ok=True)
    logs_dir.mkdir(parents=True, exist_ok=True)
    config_file.parent.mkdir(parents=True, exist_ok=True)

    cfg = load_shell_config(config_file, data_dir, DEFAULT_CONFIG)
    adapter = adapter_override or ColabBridgeAdapter(
        app_root=root,
        bridge_home=str(cfg.get("colab_bridge_home") or ""),
        proxy_url=str(cfg.get("proxy_url") or ""),
        persistent_worker=True,
        max_workers=6,
    )
    runtime_mgr = RuntimeManager(adapter=adapter, data_dir=data_dir, cfg=cfg, logs_dir=logs_dir)
    llm_sidecar = LlmSidecarManager(
        adapter=adapter,
        app_root=root,
        data_dir=data_dir,
        cfg=cfg,
        logs_dir=logs_dir,
        excluded_accounts_fn=runtime_mgr.get_active_or_pending_accounts,
    )
    runtime_mgr.llm_sidecar = llm_sidecar
    gemini_gateway = GeminiGateway(
        data_dir=data_dir,
        upstream_url=str(cfg.get("gemini_gateway_upstream_url") or DEFAULT_OFFICIAL_UPSTREAM),
        default_model=str(cfg.get("gemini_gateway_model") or DEFAULT_GEMINI_MODEL),
        proxy_url=str(cfg.get("proxy_url") or ""),
        fallback_key_fn=lambda: (
            str(cfg.get("prompt_llm_api_key") or "").strip()
            if (
                str(cfg.get("prompt_llm_protocol") or "auto").strip().lower() == "gemini"
                or str(cfg.get("prompt_llm_api_key") or "").strip().startswith(("AIza", "pk_"))
            )
            else ""
        ),
    )
    runtime_mgr.gemini_gateway = gemini_gateway
    gallery = GalleryStore(data_dir=data_dir)
    boot_build_id = compute_disk_build_id(src_dir)

    app = FastAPI(title="Colab Image Studio", version=APP_VERSION)

    @app.middleware("http")
    async def _no_cache_local_assets(request, call_next):
        resp = await call_next(request)
        p = request.url.path
        if p == "/" or p.startswith("/static/"):
            resp.headers["Cache-Control"] = "no-store, must-revalidate"
        return resp
    app.include_router(
        build_studio_router(
            app_id=APP_ID,
            src_dir=src_dir,
            config_file=config_file,
            data_dir=data_dir,
            cfg=cfg,
            adapter=adapter,
            runtime_mgr=runtime_mgr,
            gallery=gallery,
            boot_build_id=boot_build_id,
        )
    )
    app.include_router(build_openai_images_router(runtime_mgr=runtime_mgr, gallery=gallery))

    static_dir = src_dir / "static"
    if static_dir.is_dir():
        app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")

        @app.get("/")
        def serve_index() -> FileResponse:
            return FileResponse(static_dir / "index.html")

    app.state.runtime_mgr = runtime_mgr
    app.state.llm_sidecar = llm_sidecar
    app.state.gemini_gateway = gemini_gateway
    app.state.gallery = gallery
    app.state.cfg = cfg
    return app, runtime_mgr, cfg


def main() -> int:
    app, runtime_mgr, cfg = create_app()
    shell_cfg = AppShellConfig(
        app_id=APP_ID,
        app_title="Colab Image Studio",
        app_subtitle="Google Colab 双引擎 AI 生图工作台",
        mutex_name="Local\\ColabImageStudioSingleton",
        default_port=int(cfg.get("port") or 18792),
    )
    return run_desktop_main(
        app=app,
        shell_cfg=shell_cfg,
        data_dir=_APP_ROOT / "data",
        logs_dir=_APP_ROOT / "logs",
        preferred_port=shell_cfg.default_port,
        on_shutdown=lambda: runtime_mgr.shutdown(release_free=True),
        on_shutdown_keep_free=lambda: runtime_mgr.shutdown(release_free=False),
        on_release_gpu=lambda: runtime_mgr.stop_active_runtime(release_colab=True),
        assets_dir=_APP_ROOT / "assets",
    )


if __name__ == "__main__":
    raise SystemExit(main())
