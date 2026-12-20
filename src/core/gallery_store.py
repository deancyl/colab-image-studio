"""Gallery persistence: atomic PNG + tEXt metadata writing, handle-safe reads, and waifu2x handoff detection."""

from __future__ import annotations

import io
import json
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

from PIL import Image, PngImagePlugin

try:
    from .storage_utils import atomic_write_bytes, atomic_write_json, safe_read_json, safe_resolve_under
except (ImportError, ValueError):
    from core.storage_utils import atomic_write_bytes, atomic_write_json, safe_read_json, safe_resolve_under  # type: ignore


class GalleryStore:
    """Manages generated images on disk with PNG tEXt parameter embedding and atomic JSON index."""

    def __init__(self, data_dir: Path) -> None:
        self.data_dir = Path(data_dir).resolve()
        self.outputs_dir = self.data_dir / "outputs"
        self.outputs_dir.mkdir(parents=True, exist_ok=True)
        self.index_file = self.data_dir / "gallery.json"
        self._lock = threading.RLock()

    def _load_index(self) -> List[Dict[str, Any]]:
        data = safe_read_json(self.index_file)
        items = data.get("items") if isinstance(data, dict) else []
        return items if isinstance(items, list) else []

    def _save_index(self, items: List[Dict[str, Any]]) -> None:
        atomic_write_json(self.index_file, {"version": 1, "items": items[:500]})

    def save_image(self, png_bytes: bytes, metadata: Dict[str, Any]) -> Dict[str, Any]:
        """Embed generation metadata into PNG tEXt chunk and atomically save to outputs/YYYY-MM-DD/."""
        item_id = f"img_{time.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"
        day_dir = time.strftime("%Y-%m-%d")
        rel_path = f"{day_dir}/{item_id}.png"
        dst = safe_resolve_under(self.outputs_dir, rel_path)

        # Embed metadata safely using BytesIO so no file handle leaks on Windows
        final_bytes = png_bytes
        preview_bytes: Optional[bytes] = None
        width = int(metadata.get("width") or 0)
        height = int(metadata.get("height") or 0)
        try:
            with Image.open(io.BytesIO(png_bytes)) as img:
                width, height = img.size
                pnginfo = PngImagePlugin.PngInfo()
                pnginfo.add_text("colab_image_studio", json.dumps(metadata, ensure_ascii=False))
                if metadata.get("prompt"):
                    pnginfo.add_text("prompt", str(metadata["prompt"]))
                buf = io.BytesIO()
                img.save(buf, format="PNG", pnginfo=pnginfo)
                final_bytes = buf.getvalue()
                # Also write lightweight WebP preview for snappy gallery browsing
                wbuf = io.BytesIO()
                rgb = img.convert("RGB") if img.mode not in ("RGB", "RGBA") else img
                rgb.save(wbuf, format="WEBP", quality=86, method=4)
                preview_bytes = wbuf.getvalue()
        except Exception:
            pass

        atomic_write_bytes(dst, final_bytes)
        preview_rel = ""
        if preview_bytes:
            preview_rel = f"{day_dir}/{item_id}_preview.webp"
            try:
                atomic_write_bytes(safe_resolve_under(self.outputs_dir, preview_rel), preview_bytes)
            except Exception:
                preview_rel = ""
        record = {
            "id": item_id,
            "rel_path": rel_path,
            "abs_path": str(dst),
            "url": f"/api/gallery/file/{rel_path}",
            "preview_url": f"/api/gallery/file/{preview_rel}" if preview_rel else f"/api/gallery/file/{rel_path}",
            "preview_rel_path": preview_rel,
            "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "width": width,
            "height": height,
            "bytes": len(final_bytes),
            "seed": metadata.get("seed", -1),
            "elapsed_sec": metadata.get("elapsed_sec", 0.0),
            "prompt": str(metadata.get("prompt") or ""),
            "negative_prompt": str(metadata.get("negative_prompt") or ""),
            "steps": metadata.get("steps", 12),
            "actual_steps": metadata.get("actual_steps"),
            "easycache_skipped": metadata.get("easycache_skipped"),
            "cfg_scale": metadata.get("cfg_scale", 1.0),
            "sampler": str(metadata.get("sampler") or "euler"),
            "mode": str(metadata.get("mode") or "txt2img"),
            "parent_id": str(metadata.get("parent_id") or ""),
            "is_nsfw": bool(metadata.get("is_nsfw", False)),
            "scenario_id": str(metadata.get("scenario_id") or ""),
            "engine": str(metadata.get("engine") or "sd-cpp"),
            "gpu": str(metadata.get("gpu") or ""),
        }
        with self._lock:
            items = self._load_index()
            items.insert(0, record)
            self._save_index(items)
        return record

    def list_items(self, limit: int = 80) -> List[Dict[str, Any]]:
        with self._lock:
            items = self._load_index()
        return items[: max(1, min(int(limit), 500))]

    def resolve_file(self, rel_path: str) -> Path:
        return safe_resolve_under(self.outputs_dir, rel_path)

    def delete_item(self, item_id: str) -> bool:
        with self._lock:
            items = self._load_index()
            kept: List[Dict[str, Any]] = []
            removed: Optional[Dict[str, Any]] = None
            for it in items:
                if it.get("id") == item_id and removed is None:
                    removed = it
                else:
                    kept.append(it)
            if removed is None:
                return False
            self._save_index(kept)
        try:
            p = safe_resolve_under(self.outputs_dir, str(removed.get("rel_path") or ""))
            if p.is_file():
                p.unlink()
            prev_rel = str(removed.get("preview_rel_path") or "")
            if prev_rel:
                pp = safe_resolve_under(self.outputs_dir, prev_rel)
                if pp.is_file():
                    pp.unlink()
        except Exception:
            pass
        return True
