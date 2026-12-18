"""OpenAI-compatible Image Generation & Editing API (`/v1/models`, `/v1/images/generations`, `/v1/images/edits`)."""

from __future__ import annotations

import base64
import time
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from pydantic import BaseModel, Field

try:
    from ..core.engine_base import GenerateRequest, LoraSpec
    from ..core.model_catalog import list_scenarios
except (ImportError, ValueError):
    from core.engine_base import GenerateRequest, LoraSpec  # type: ignore
    from core.model_catalog import list_scenarios  # type: ignore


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
    sampler: str = Field(default="euler")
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
        w, h = _parse_size(body.size)
        req = GenerateRequest(
            prompt=body.prompt,
            negative_prompt=body.negative_prompt,
            width=w,
            height=h,
            steps=int(body.steps or 12),
            cfg_scale=float(body.cfg_scale if body.cfg_scale is not None else 1.0),
            sampler=body.sampler,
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
        n: int = Form(default=1),
        size: str = Form(default="1024x1024"),
        response_format: str = Form(default="b64_json"),
        strength: float = Form(default=0.75),
        steps: int = Form(default=16),
    ) -> Dict[str, Any]:
        img_raw = await image.read()
        if not img_raw:
            raise HTTPException(status_code=400, detail="image 文件不能为空")
        mask_b64: Optional[str] = None
        if mask is not None:
            mask_raw = await mask.read()
            if mask_raw:
                mask_b64 = base64.b64encode(mask_raw).decode("ascii")
        w, h = _parse_size(size)
        req = GenerateRequest(
            prompt=prompt,
            width=w,
            height=h,
            steps=steps,
            strength=strength,
            batch_count=max(1, min(int(n), 4)),
            init_image_b64=base64.b64encode(img_raw).decode("ascii"),
            mask_image_b64=mask_b64,
            mode="inpaint" if mask_b64 else "edit",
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
