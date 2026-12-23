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
        atomic_write_json(self.index_file, {"version": 1, "items": items[:2000]})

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
                if metadata.get("raw_prompt"):
                    pnginfo.add_text("raw_prompt", str(metadata["raw_prompt"]))
                if "flow_enhanced" in metadata:
                    pnginfo.add_text("flow_enhanced", "true" if metadata.get("flow_enhanced") else "false")
                if metadata.get("flow_notes"):
                    pnginfo.add_text("flow_notes", json.dumps(metadata["flow_notes"], ensure_ascii=False))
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
        raw_prompt_val = str(metadata.get("raw_prompt") if metadata.get("raw_prompt") is not None else (metadata.get("prompt") or ""))
        flow_notes_raw = metadata.get("flow_notes")
        flow_notes_list = [str(x) for x in flow_notes_raw if str(x).strip()] if isinstance(flow_notes_raw, (list, tuple)) else ([str(flow_notes_raw)] if isinstance(flow_notes_raw, str) and flow_notes_raw.strip() else [])
        raw_clip_skip = metadata.get("clip_skip")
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
            "raw_prompt": raw_prompt_val,
            "flow_enhanced": bool(metadata.get("flow_enhanced", False)),
            "flow_engine": str(metadata.get("flow_engine") or ""),
            "flow_notes": flow_notes_list,
            "negative_prompt": str(metadata.get("negative_prompt") or ""),
            "steps": metadata.get("steps", 12),
            "actual_steps": metadata.get("actual_steps"),
            "easycache_skipped": metadata.get("easycache_skipped"),
            "cfg_scale": metadata.get("cfg_scale", 1.0),
            "sampler": str(metadata.get("sampler") or "euler"),
            "scheduler": str(metadata.get("scheduler") or ""),
            "clip_skip": (int(raw_clip_skip) if raw_clip_skip is not None else None),
            "mode": str(metadata.get("mode") or "txt2img"),
            "parent_id": str(metadata.get("parent_id") or ""),
            "is_nsfw": bool(metadata.get("is_nsfw", False)),
            "scenario_id": str(metadata.get("scenario_id") or ""),
            "engine": str(metadata.get("engine") or "sd-cpp"),
            "gpu": str(metadata.get("gpu") or ""),
            "favorite": bool(metadata.get("favorite", False)),
            "tags": self._normalize_tags(metadata.get("tags")),
        }
        with self._lock:
            items = self._load_index()
            items.insert(0, record)
            self._save_index(items)
        return record

    @staticmethod
    def _normalize_tags(raw: Any) -> List[str]:
        if isinstance(raw, str):
            seq = [p.strip() for p in raw.replace("，", ",").split(",")]
        elif isinstance(raw, list):
            seq = [str(p or "").strip() for p in raw]
        else:
            return []
        out: List[str] = []
        seen = set()
        for t in seq:
            clean = t[:32]
            low = clean.lower()
            if clean and low not in seen:
                seen.add(low)
                out.append(clean)
            if len(out) >= 20:
                break
        return out

    def list_items(self, limit: int = 80) -> List[Dict[str, Any]]:
        with self._lock:
            items = self._load_index()
        return items[: max(1, min(int(limit), 2000))]

    def query_items(
        self,
        *,
        q: str = "",
        scenario_id: str = "",
        mode: str = "",
        favorite_only: bool = False,
        hide_nsfw: bool = False,
        tag: str = "",
        sort: str = "newest",
        limit: int = 200,
    ) -> List[Dict[str, Any]]:
        with self._lock:
            items = list(self._load_index())
        needle = str(q or "").strip().lower()
        sc_filter = str(scenario_id or "").strip()
        mode_filter = str(mode or "").strip().lower()
        tag_filter = str(tag or "").strip().lower()

        filtered: List[Dict[str, Any]] = []
        for it in items:
            if hide_nsfw and bool(it.get("is_nsfw", False)):
                continue
            if favorite_only and not bool(it.get("favorite", False)):
                continue
            if sc_filter and str(it.get("scenario_id") or "") != sc_filter:
                continue
            if mode_filter and str(it.get("mode") or "txt2img").lower() != mode_filter:
                continue
            tags = [str(t).lower() for t in (it.get("tags") or [])]
            if tag_filter and tag_filter not in tags:
                continue
            if needle:
                hay = " ".join([
                    str(it.get("prompt") or ""),
                    str(it.get("raw_prompt") or ""),
                    str(it.get("negative_prompt") or ""),
                    str(it.get("seed") or ""),
                    str(it.get("id") or ""),
                    " ".join(tags),
                ]).lower()
                if needle not in hay:
                    continue
            filtered.append(it)

        sort_key = str(sort or "newest").strip().lower()
        if sort_key == "oldest":
            filtered.sort(key=lambda x: str(x.get("created_at") or ""))
        elif sort_key == "fastest":
            filtered.sort(key=lambda x: float(x.get("elapsed_sec") or 999999.0))
        elif sort_key == "largest":
            filtered.sort(key=lambda x: int(x.get("width") or 0) * int(x.get("height") or 0), reverse=True)
        else:
            filtered.sort(key=lambda x: str(x.get("created_at") or ""), reverse=True)
        return filtered[: max(1, min(int(limit), 2000))]

    def update_item(
        self,
        item_id: str,
        *,
        favorite: Optional[bool] = None,
        tags: Any = None,
        is_nsfw: Optional[bool] = None,
    ) -> Optional[Dict[str, Any]]:
        with self._lock:
            items = self._load_index()
            updated: Optional[Dict[str, Any]] = None
            for it in items:
                if it.get("id") == item_id:
                    if favorite is not None:
                        it["favorite"] = bool(favorite)
                    if tags is not None:
                        it["tags"] = self._normalize_tags(tags)
                    if is_nsfw is not None:
                        it["is_nsfw"] = bool(is_nsfw)
                    updated = dict(it)
                    break
            if updated is not None:
                self._save_index(items)
            return updated

    def batch_delete(self, item_ids: List[str]) -> Dict[str, Any]:
        targets = {str(x).strip() for x in (item_ids or []) if str(x).strip()}
        if not targets:
            return {"deleted_count": 0, "deleted_ids": []}
        removed_list: List[Dict[str, Any]] = []
        with self._lock:
            items = self._load_index()
            kept: List[Dict[str, Any]] = []
            for it in items:
                if str(it.get("id") or "") in targets:
                    removed_list.append(it)
                else:
                    kept.append(it)
            if removed_list:
                self._save_index(kept)
        for removed in removed_list:
            for key in ("rel_path", "preview_rel_path"):
                rel = str(removed.get(key) or "")
                if not rel:
                    continue
                try:
                    p = safe_resolve_under(self.outputs_dir, rel)
                    if p.is_file():
                        p.unlink()
                except Exception:
                    pass
        return {"deleted_count": len(removed_list), "deleted_ids": [str(x.get("id") or "") for x in removed_list]}

    def build_zip_bytes(self, item_ids: List[str]) -> bytes:
        import zipfile

        targets = {str(x).strip() for x in (item_ids or []) if str(x).strip()}
        with self._lock:
            selected = [dict(it) for it in self._load_index() if (not targets or str(it.get("id") or "") in targets)]
        buf = io.BytesIO()
        meta_rows: List[Dict[str, Any]] = []
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for it in selected:
                rel = str(it.get("rel_path") or "")
                if not rel:
                    continue
                try:
                    p = safe_resolve_under(self.outputs_dir, rel)
                except ValueError:
                    continue
                if p.is_file():
                    zf.write(p, arcname=p.name)
                    meta_rows.append({k: it.get(k) for k in (
                        "id", "created_at", "width", "height", "seed", "steps", "actual_steps",
                        "cfg_scale", "sampler", "scheduler", "clip_skip", "scenario_id", "mode", "parent_id",
                        "prompt", "raw_prompt", "flow_enhanced", "flow_notes",
                        "negative_prompt", "favorite", "tags", "is_nsfw", "elapsed_sec",
                    )})
            zf.writestr("metadata.json", json.dumps(meta_rows, ensure_ascii=False, indent=2))
        return buf.getvalue()

    def _scan_disk_and_orphans(self, items: List[Dict[str, Any]]) -> tuple[int, List[Path], int]:
        known: set[Path] = set()
        for it in items:
            for key in ("rel_path", "preview_rel_path"):
                rel = str(it.get(key) or "")
                if not rel:
                    continue
                try:
                    known.add(safe_resolve_under(self.outputs_dir, rel).resolve())
                except ValueError:
                    pass
        total_bytes = 0
        orphans: List[Path] = []
        orphan_bytes = 0
        if self.outputs_dir.is_dir():
            for p in self.outputs_dir.rglob("*"):
                if not p.is_file() or p.suffix.lower() not in {".png", ".webp", ".jpg", ".jpeg"}:
                    continue
                rp = p.resolve()
                sz = p.stat().st_size
                total_bytes += sz
                if rp not in known:
                    orphans.append(rp)
                    orphan_bytes += sz
        return total_bytes, orphans, orphan_bytes

    def get_stats(self) -> Dict[str, Any]:
        with self._lock:
            items = list(self._load_index())
        total_bytes, orphans, orphan_bytes = self._scan_disk_and_orphans(items)
        scenarios = sorted({str(it.get("scenario_id") or "") for it in items if it.get("scenario_id")})
        all_tags = sorted({str(t) for it in items for t in (it.get("tags") or []) if str(t).strip()})
        return {
            "total": len(items),
            "favorites": sum(1 for it in items if bool(it.get("favorite", False))),
            "nsfw_count": sum(1 for it in items if bool(it.get("is_nsfw", False))),
            "total_bytes": total_bytes,
            "orphan_count": len(orphans),
            "orphan_bytes": orphan_bytes,
            "scenarios": scenarios,
            "tags": all_tags,
        }

    def cleanup_orphans(self) -> Dict[str, Any]:
        with self._lock:
            items = list(self._load_index())
        _total_bytes, orphans, orphan_bytes = self._scan_disk_and_orphans(items)
        removed = 0
        for op in orphans:
            try:
                if op.is_file() and op.is_relative_to(self.outputs_dir.resolve()):
                    op.unlink()
                    removed += 1
            except OSError:
                pass
        return {"removed_count": removed, "freed_bytes": orphan_bytes}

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
