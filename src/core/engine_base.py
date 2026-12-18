"""Abstract engine adapter interface for dual-engine Colab image generation."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class LoraSpec:
    name: str
    weight: float = 0.8
    url: str = ""
    hf_repo: str = ""
    hf_file: str = ""


@dataclass
class GenerateRequest:
    prompt: str
    negative_prompt: str = ""
    width: int = 1024
    height: int = 1024
    steps: int = 12
    cfg_scale: float = 1.0
    sampler: str = "euler"
    seed: int = -1
    batch_count: int = 1
    strength: float = 0.75
    init_image_b64: Optional[str] = None
    mask_image_b64: Optional[str] = None
    loras: List[LoraSpec] = field(default_factory=list)
    mode: str = "txt2img"  # txt2img | img2img | inpaint | edit | comfy_workflow
    comfy_workflow: Optional[Dict[str, Any]] = None


@dataclass
class GeneratedImage:
    png_bytes: bytes
    seed: int
    width: int
    height: int
    elapsed_sec: float
    metadata: Dict[str, Any] = field(default_factory=dict)


class ImageEngineAdapter:
    """Common contract implemented by both `sd-cpp` primary engine and `comfyui`/`diffusers` extensions."""

    engine_id: str = "base"

    def build_deploy_script(self, plan: Dict[str, Any]) -> str:
        raise NotImplementedError

    def build_generate_code(self, req: GenerateRequest, plan: Dict[str, Any], remote_out_path: str) -> str:
        raise NotImplementedError

    def build_health_probe_code(self, plan: Dict[str, Any]) -> str:
        raise NotImplementedError
