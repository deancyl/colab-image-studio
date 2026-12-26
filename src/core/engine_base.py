"""Abstract engine adapter interface for dual-engine Colab image generation."""

from __future__ import annotations

from dataclasses import dataclass, field
import re
import textwrap
from typing import Any, Dict, List, Optional


def sanitize_lora_filename(raw_name: str) -> str:
    """Return a safe `<name>.safetensors` or `<name>.gguf` basename, or empty string if unsafe."""
    name = str(raw_name or "").strip()
    if not name or ".." in name or "/" in name or "\\" in name:
        return ""
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("._")
    if not cleaned:
        return ""
    if not cleaned.lower().endswith((".safetensors", ".gguf")):
        cleaned = f"{cleaned}.safetensors"
    return cleaned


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
    scheduler: str = ""
    clip_skip: Optional[int] = None
    seed: int = -1
    batch_count: int = 1
    strength: float = 0.75
    init_image_b64: Optional[str] = None
    mask_image_b64: Optional[str] = None
    pose_ref_image_b64: Optional[str] = None
    mask_dilate_px: int = 4
    mask_blur_px: int = 10
    inpaint_only_masked: bool = True
    inpaint_padding_px: int = 48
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


def build_common_health_probe_code(health_url: str) -> str:
    """Shared remote health + hardware telemetry probe (GPU/VRAM/RAM/Disk) for all engines."""
    return textwrap.dedent(f"""\
        import json, shutil, subprocess, urllib.request
        from pathlib import Path

        status_path = Path("/content/colab_image_studio/deploy_status.json")
        status = json.loads(status_path.read_text(encoding="utf-8")) if status_path.is_file() else {{"stage": "unknown"}}
        server_ok = False
        try:
            with urllib.request.urlopen({health_url!r}, timeout=2.0) as r:
                server_ok = (r.status == 200)
        except Exception:
            server_ok = False

        gpu_info = {{}}
        try:
            out = subprocess.check_output([
                "nvidia-smi",
                "--query-gpu=name,memory.used,memory.total,utilization.gpu,temperature.gpu",
                "--format=csv,noheader,nounits"
            ], text=True, timeout=5).strip()
            parts = [p.strip() for p in out.splitlines()[0].split(",")]
            gpu_info = {{
                "gpu_name": parts[0],
                "vram_used_mib": float(parts[1]),
                "vram_total_mib": float(parts[2]),
                "gpu_util_pct": float(parts[3]),
                "gpu_temp_c": float(parts[4]),
            }}
        except Exception:
            pass

        ram_info = {{}}
        try:
            meminfo = {{}}
            for line in Path("/proc/meminfo").read_text().splitlines():
                k, v = line.split(":", 1)
                meminfo[k.strip()] = int(v.strip().split()[0])
            total_kb = meminfo.get("MemTotal", 0)
            avail_kb = meminfo.get("MemAvailable", 0)
            ram_info = {{
                "ram_total_gib": round(total_kb / (1024 * 1024), 2),
                "ram_used_gib": round((total_kb - avail_kb) / (1024 * 1024), 2),
            }}
        except Exception:
            pass

        du = shutil.disk_usage("/content")
        disk_info = {{
            "disk_total_gib": round(du.total / (1024 ** 3), 2),
            "disk_used_gib": round(du.used / (1024 ** 3), 2),
        }}
        drive_sync = {{}}
        sync_path = Path("/content/colab_image_studio/drive_sync_status.json")
        if sync_path.is_file():
            try:
                drive_sync = json.loads(sync_path.read_text(encoding="utf-8"))
            except Exception:
                drive_sync = {{}}
        print("TELEMETRY_JSON:" + json.dumps({{
            "status": status,
            "server_ok": server_ok,
            "gpu": gpu_info,
            "ram": ram_info,
            "disk": disk_info,
            "drive_sync": drive_sync,
        }}, ensure_ascii=False))
    """)
