"""Atomic file persistence, safe decoding, path traversal guard, and bounded logging."""

from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, Optional

_WIN_RESERVED_NAMES = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}

CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0
_LOG_ROTATE_LOCK = threading.Lock()


def safe_decode(raw: bytes) -> str:
    """Decode subprocess byte stream safely across UTF-8 and Windows GBK/CP936 locales."""
    if not raw:
        return ""
    for enc in ("utf-8-sig", "utf-8", "gbk", "cp936"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def sanitize_filename(name: str, fallback: str = "file.bin") -> str:
    """Strip unsafe path chars and guard Windows reserved device names."""
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", (name or "").strip()).strip(". ")
    if not cleaned:
        cleaned = fallback
    if Path(cleaned).stem.upper() in _WIN_RESERVED_NAMES:
        cleaned = f"_{cleaned}"
    return cleaned


def safe_resolve_under(base_dir: Path, rel_path: str) -> Path:
    """Resolve rel_path strictly inside base_dir, neutralizing traversal and Windows device names."""
    root = Path(base_dir).resolve()
    raw = (rel_path or "").replace("\\", "/").strip()
    if not raw or raw in {".", "/"}:
        return root
    parts = [p for p in raw.split("/") if p and p != "."]
    if any(p == ".." for p in parts):
        raise ValueError(f"非法路径穿越: {rel_path}")
    safe_parts = [sanitize_filename(p, fallback="item") for p in parts]
    candidate = (root.joinpath(*safe_parts)).resolve()
    if not candidate.is_relative_to(root):
        raise ValueError(f"路径越界被拦截: {rel_path}")
    return candidate


def atomic_replace_with_retry(src: Path, dst: Path, retries: int = 8, base_delay: float = 0.04) -> None:
    """Replace dst with src atomically, retrying transient WinError 5/32 locks."""
    delay = max(0.01, float(base_delay))
    for attempt in range(max(1, int(retries))):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if attempt >= retries - 1:
                raise
            time.sleep(delay)
            delay = min(0.5, delay * 1.5)


def atomic_write_bytes(path: Path, data: bytes) -> None:
    """Write binary payload atomically via temp file + fsync + os.replace."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex[:8]}.tmp")
    try:
        with open(tmp, "wb") as fh:
            fh.write(data)
            fh.flush()
            with contextlib.suppress(OSError):
                os.fsync(fh.fileno())
        atomic_replace_with_retry(tmp, path)
    finally:
        with contextlib.suppress(OSError):
            if tmp.exists():
                tmp.unlink()


def atomic_write_text(path: Path, text: str) -> None:
    """Write UTF-8 text atomically via temp file + fsync + os.replace."""
    atomic_write_bytes(path, text.encode("utf-8"))


def atomic_write_json(path: Path, payload: Dict[str, Any]) -> None:
    """Persist JSON atomically via temp file + fsync + os.replace."""
    atomic_write_text(path, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")


def safe_read_json(path: Path) -> Optional[Dict[str, Any]]:
    """Read UTF-8 (BOM-safe) JSON dict; preserve corrupted files as .corrupted backups."""
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        return data if isinstance(data, dict) else None
    except Exception:
        backup = path.with_name(f"{path.name}.corrupted.{int(time.time())}")
        with contextlib.suppress(OSError):
            if not backup.exists():
                shutil.copy2(path, backup)
        return None


def append_bounded_log(path: Path, text: str, *, max_bytes: int = 5 * 1024 * 1024) -> None:
    """Append text to a log file, rotating when it exceeds max_bytes."""
    with _LOG_ROTATE_LOCK:
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            if path.is_file() and path.stat().st_size > max_bytes:
                rotated = path.with_suffix(path.suffix + ".1")
                with contextlib.suppress(OSError):
                    if rotated.exists():
                        rotated.unlink()
                    os.replace(path, rotated)
            with open(path, "a", encoding="utf-8") as fh:
                fh.write(text if text.endswith("\n") else text + "\n")
        except OSError:
            pass
