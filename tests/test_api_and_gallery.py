"""Tests for FastAPI Studio & OpenAI-compatible Image APIs, gallery Windows lock safety, and ASCII VBS."""

from __future__ import annotations

import base64
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any, Dict

from fastapi.testclient import TestClient
from PIL import Image

SRC_DIR = Path(__file__).resolve().parent.parent / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from core.gallery_store import GalleryStore
from core.storage_utils import safe_read_json
from main import create_app


def _make_sample_png_bytes() -> bytes:
    img = Image.new("RGB", (64, 64), color=(80, 140, 220))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


class StubGenAdapter:
    def __init__(self, sample_png: bytes) -> None:
        self.sample_png = sample_png

    def list_accounts(self, refresh_usage: bool = False) -> Dict[str, Any]:
        return {"accounts": [{"name": "acc_demo", "tier": "free"}]}

    def exec_code(self, *, code: str, account: str, session_name: str, timeout_sec: float = 120.0, auto_create: bool = False) -> Dict[str, Any]:
        return {
            "ok": True,
            "stdout": 'IMAGE_GEN_RESULT:{"ok":true,"remote_path":"/tmp/x.png","bytes":123,"elapsed_sec":1.2,"seed":42}',
        }

    def download_file(self, *, remote_path: str, local_path: str, account: str, session_name: str) -> Dict[str, Any]:
        Path(local_path).write_bytes(self.sample_png)
        return {"ok": True}

    def stop_runtime(self, *, account: str, session_name: str | None = None, stop_all_for_account: bool = False) -> Dict[str, Any]:
        return {"ok": True}

    def close(self) -> None:
        pass


class TestApiAndGallery(unittest.TestCase):
    def test_gallery_handle_closed_and_deletable_on_windows(self) -> None:
        with tempfile.TemporaryDirectory() as tmpd:
            store = GalleryStore(Path(tmpd))
            rec = store.save_image(_make_sample_png_bytes(), {"prompt": "hello", "seed": 7})
            saved_path = Path(rec["abs_path"])
            self.assertTrue(saved_path.is_file())
            # Must be immediately deletable without WinError 32 handle leak
            self.assertTrue(store.delete_item(rec["id"]))
            self.assertFalse(saved_path.exists())

    def test_corrupted_json_is_backed_up_not_wiped(self) -> None:
        with tempfile.TemporaryDirectory() as tmpd:
            bad = Path(tmpd) / "config.json"
            bad.write_text("{broken json", encoding="utf-8")
            res = safe_read_json(bad)
            self.assertIsNone(res)
            backups = list(Path(tmpd).glob("config.json.corrupted.*"))
            self.assertEqual(len(backups), 1)

    def test_health_and_openai_images_endpoints(self) -> None:
        sample_png = _make_sample_png_bytes()
        with tempfile.TemporaryDirectory() as tmpd:
            app, rm, _cfg = create_app(app_root=Path(tmpd), adapter_override=StubGenAdapter(sample_png))
            # Mark runtime ready for API test
            rm._update_state(ready=True, stage="ready", account="acc_demo", session_name="image-studio", engine="sd-cpp")
            client = TestClient(app)

            r_health = client.get("/api/health")
            self.assertEqual(r_health.status_code, 200)
            self.assertTrue(r_health.json()["ok"])

            r_models = client.get("/v1/models")
            self.assertEqual(r_models.status_code, 200)
            self.assertGreaterEqual(len(r_models.json()["data"]), 4)

            r_gen = client.post(
                "/v1/images/generations",
                json={"prompt": "cyberpunk neon rain", "size": "512x512", "n": 1, "response_format": "b64_json"},
            )
            self.assertEqual(r_gen.status_code, 200)
            b64_out = r_gen.json()["data"][0]["b64_json"]
            self.assertTrue(base64.b64decode(b64_out).startswith(b"\x89PNG"))

            r_edit = client.post(
                "/v1/images/edits",
                data={"prompt": "change sky to sunset", "size": "512x512", "response_format": "url"},
                files={"image": ("in.png", sample_png, "image/png")},
            )
            self.assertEqual(r_edit.status_code, 200)
            self.assertIn("/api/gallery/file/", r_edit.json()["data"][0]["url"])

    def test_vbs_launcher_is_pure_ascii_without_bom(self) -> None:
        vbs = Path(__file__).resolve().parent.parent / "run-gui.vbs"
        raw = vbs.read_bytes()
        self.assertFalse(raw.startswith(b"\xef\xbb\xbf"), "run-gui.vbs must not have UTF-8 BOM")
        raw.decode("ascii")

    def test_pythonw_null_stdio_safe_uvicorn_config(self) -> None:
        from core.desktop_shell import build_uvicorn_config, ensure_valid_stdio

        orig_out, orig_err = sys.stdout, sys.stderr
        try:
            with tempfile.TemporaryDirectory() as tmpd:
                sys.stdout = None  # type: ignore[assignment]
                sys.stderr = None  # type: ignore[assignment]
                ensure_valid_stdio(Path(tmpd))
                self.assertIsNotNone(sys.stdout)
                self.assertIsNotNone(sys.stderr)
                app, _rm, _cfg = create_app(app_root=Path(tmpd), adapter_override=StubGenAdapter(_make_sample_png_bytes()))
                ucfg = build_uvicorn_config(app, 18792)
                self.assertIsNone(ucfg.log_config)
                # Close redirected handles before TemporaryDirectory cleanup on Windows
                sys.stdout.close()
                sys.stderr.close()
        finally:
            sys.stdout, sys.stderr = orig_out, orig_err


if __name__ == "__main__":
    unittest.main()
