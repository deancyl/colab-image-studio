"""OpenAI-compatible Image Generation & Editing API (`/v1/models`, `/v1/images/generations`, `/v1/images/edits`)."""

from __future__ import annotations

import base64
import time
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from pydantic import BaseModel, Field

try:
    from ..core.engine_base import GenerateRequest, LoraSpec
    from ..core.model_catalog import get_default_scenario_id, get_scenario, list_scenarios
    from ..core.prompt_guard import analyze_prompt_risks
except (ImportError, ValueError):
    from core.engine_base import GenerateRequest, LoraSpec  # type: ignore
    from core.model_catalog import get_default_scenario_id, get_scenario, list_scenarios  # type: ignore
    from core.prompt_guard import analyze_prompt_risks  # type: ignore


def _parse_size(size_str: str) -> tuple[int, int]:
    raw = str(size_str or "1024x1024").lower().strip()
    if "x" in raw:
        parts = raw.split("x", 1)
        if parts[0].isdigit() and parts[1].isdigit():
            w = max(256, min(int(parts[0]), 2048))
            h = max(256, min(int(parts[1]), 2048))
            return w, h
    return 1024, 1024


class OpenAIGenerateRequest(BaseModel):
    prompt: str
    model: Optional[str] = None
    n: int = Field(default=1, ge=1, le=8)
    size: str = Field(default="1024x1024")
    response_format: str = Field(default="b64_json")  # b64_json | url
    negative_prompt: str = Field(default="")
    steps: Optional[int] = None
    cfg_scale: Optional[float] = None
    sampler: Optional[str] = Field(default=None)
    scheduler: Optional[str] = Field(default=None)
    clip_skip: Optional[int] = Field(default=None)
    seed: int = Field(default=-1)


def build_openai_images_router(*, runtime_mgr: Any, gallery: Any) -> APIRouter:
    router = APIRouter()

    @router.get("/v1/models")
    def list_v1_models() -> Dict[str, Any]:
        now = int(time.time())
        st = runtime_mgr.get_public_status()
        models = [
            {
                "id": sc["id"],
                "object": "model",
                "created": now,
                "owned_by": "colab-image-studio",
                "active": sc["id"] == st.get("scenario_id") and bool(st.get("ready")),
            }
            for sc in list_scenarios()
        ]
        return {"object": "list", "data": models}

    @router.post("/v1/images/generations")
    def openai_generations(body: OpenAIGenerateRequest, request: Request) -> Dict[str, Any]:
        if not body.prompt.strip():
            raise HTTPException(status_code=400, detail="prompt 不能为空")
        st = runtime_mgr.get_public_status()
        active_sid = str(st.get("scenario_id") or get_default_scenario_id())
        if body.model and body.model.strip() and st.get("ready") and body.model.strip() != active_sid:
            raise HTTPException(
                status_code=409,
                detail=f"请求模型 [{body.model.strip()}] 与当前在线模型 [{active_sid}] 不一致，请先在工作台切换并部署对应模型。",
            )
        active_sc = get_scenario(active_sid)
        eff_steps = int(body.steps if body.steps is not None else (active_sc.get("default_steps") or 12))
        eff_cfg = float(body.cfg_scale if body.cfg_scale is not None else (active_sc.get("default_cfg") if active_sc.get("default_cfg") is not None else 1.0))
        eff_sampler = body.sampler.strip() if (body.sampler and body.sampler.strip()) else str(active_sc.get("default_sampler") or "euler")
        eff_scheduler = str(body.scheduler or "").strip()
        eff_clip_skip = body.clip_skip if body.clip_skip is not None else active_sc.get("clip_skip")
        w, h = _parse_size(body.size)
        eff_cache = str(st.get("cache_mode") if (st.get("ready") and "cache_mode" in st) else (active_sc.get("cache_mode") or ""))
        risk_report = analyze_prompt_risks(
            body.prompt,
            negative_prompt=body.negative_prompt,
            scenario=active_sc,
            width=w,
            height=h,
            cfg_scale=eff_cfg,
            mode="txt2img",
            cache_mode=eff_cache,
            has_init_image=False,
        )
        for issue in risk_report["issues"]:
            if issue["severity"] in {"high", "warn"} and hasattr(runtime_mgr, "append_log"):
                runtime_mgr.append_log(f"⚠️ [API /v1/images/generations] {issue['message']}", level="warn")
        req = GenerateRequest(
            prompt=body.prompt,
            negative_prompt=body.negative_prompt,
            width=w,
            height=h,
            steps=eff_steps,
            cfg_scale=eff_cfg,
            sampler=eff_sampler,
            scheduler=eff_scheduler,
            clip_skip=eff_clip_skip,
            seed=body.seed,
            batch_count=body.n,
            mode="txt2img",
        )
        try:
            images = runtime_mgr.generate_images(req)
        except Exception as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

        data_items: List[Dict[str, Any]] = []
        base_url = str(request.base_url).rstrip("/")
        for img in images:
            meta = dict(img.metadata)
            meta.update({"seed": img.seed, "width": img.width, "height": img.height, "elapsed_sec": img.elapsed_sec})
            rec = gallery.save_image(img.png_bytes, meta)
            if body.response_format == "url":
                data_items.append({"url": f"{base_url}{rec['url']}", "revised_prompt": body.prompt})
            else:
                data_items.append({
                    "b64_json": base64.b64encode(img.png_bytes).decode("ascii"),
                    "revised_prompt": body.prompt,
                })
        return {"created": int(time.time()), "data": data_items}

    @router.post("/v1/images/edits")
    async def openai_edits(
        request: Request,
        prompt: str = Form(...),
        image: UploadFile = File(...),
        mask: Optional[UploadFile] = File(default=None),
        model: Optional[str] = Form(default=None),
        negative_prompt: str = Form(default=""),
        n: int = Form(default=1),
        size: str = Form(default="1024x1024"),
        response_format: str = Form(default="b64_json"),
        strength: float = Form(default=0.75),
        steps: Optional[int] = Form(default=None),
        cfg_scale: Optional[float] = Form(default=None),
        sampler: Optional[str] = Form(default=None),
        scheduler: Optional[str] = Form(default=None),
        clip_skip: Optional[int] = Form(default=None),
        seed: int = Form(default=-1),
    ) -> Dict[str, Any]:
        img_raw = await image.read()
        if not img_raw:
            raise HTTPException(status_code=400, detail="image 文件不能为空")
        st = runtime_mgr.get_public_status()
        active_sid = str(st.get("scenario_id") or get_default_scenario_id())
        if model and model.strip() and st.get("ready") and model.strip() != active_sid:
            raise HTTPException(
                status_code=409,
                detail=f"请求模型 [{model.strip()}] 与当前在线模型 [{active_sid}] 不一致，请先在工作台切换并部署对应模型。",
            )
        mask_b64: Optional[str] = None
        if mask is not None:
            mask_raw = await mask.read()
            if mask_raw:
                mask_b64 = base64.b64encode(mask_raw).decode("ascii")
        eff_mode = "inpaint" if mask_b64 else "edit"
        active_sc = get_scenario(active_sid)
        caps = active_sc.get("capabilities") if isinstance(active_sc.get("capabilities"), dict) else {}
        if not caps.get(eff_mode, False):
            raise HTTPException(
                status_code=400,
                detail=f"当前模型 [{active_sc.get('title') or active_sid}] 不支持 [{eff_mode}] 模式，请切换至「Qwen-Image-2.1 Turbo」或「NoctQ V4」。",
            )
        eff_steps = int(steps if steps is not None else (active_sc.get("default_steps") or 12))
        eff_cfg = float(cfg_scale if cfg_scale is not None else (active_sc.get("default_cfg") if active_sc.get("default_cfg") is not None else 1.0))
        eff_sampler = sampler.strip() if (sampler and sampler.strip()) else str(active_sc.get("default_sampler") or "euler")
        eff_scheduler = str(scheduler or "").strip()
        eff_clip_skip = clip_skip if clip_skip is not None else active_sc.get("clip_skip")
        w, h = _parse_size(size)
        eff_cache = str(st.get("cache_mode") if (st.get("ready") and "cache_mode" in st) else (active_sc.get("cache_mode") or ""))
        risk_report = analyze_prompt_risks(
            prompt,
            negative_prompt=negative_prompt,
            scenario=active_sc,
            width=w,
            height=h,
            cfg_scale=eff_cfg,
            mode=eff_mode,
            cache_mode=eff_cache,
            has_init_image=True,
        )
        for issue in risk_report["issues"]:
            if issue["severity"] in {"high", "warn"} and hasattr(runtime_mgr, "append_log"):
                runtime_mgr.append_log(f"⚠️ [API /v1/images/edits] {issue['message']}", level="warn")
        req = GenerateRequest(
            prompt=prompt,
            negative_prompt=negative_prompt,
            width=w,
            height=h,
            steps=eff_steps,
            cfg_scale=eff_cfg,
            sampler=eff_sampler,
            scheduler=eff_scheduler,
            clip_skip=eff_clip_skip,
            seed=seed,
            strength=strength,
            batch_count=max(1, min(int(n), 4)),
            init_image_b64=base64.b64encode(img_raw).decode("ascii"),
            mask_image_b64=mask_b64,
            mode=eff_mode,
        )
        try:
            images = runtime_mgr.generate_images(req)
        except Exception as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

        data_items: List[Dict[str, Any]] = []
        base_url = str(request.base_url).rstrip("/")
        for img in images:
            meta = dict(img.metadata)
            meta.update({"seed": img.seed, "width": img.width, "height": img.height, "elapsed_sec": img.elapsed_sec})
            rec = gallery.save_image(img.png_bytes, meta)
            if response_format == "url":
                data_items.append({"url": f"{base_url}{rec['url']}"})
            else:
                data_items.append({"b64_json": base64.b64encode(img.png_bytes).decode("ascii")})
        return {"created": int(time.time()), "data": data_items}

    return router
