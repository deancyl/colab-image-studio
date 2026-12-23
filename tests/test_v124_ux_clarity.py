"""Regression contract tests for v1.2.4 frontend UX clarity & pretint undo fixes."""

from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class TestV124UxClarity(unittest.TestCase):
    def test_mask_painter_exports_non_destructive_refresh_and_mask_preview(self) -> None:
        js = (ROOT / "src" / "static" / "canvas_mask.js").read_text(encoding="utf-8-sig")
        self.assertIn("setBaseDataUrl(dataUrl)", js)
        self.assertIn("loadMaskDataUrl(dataUrl)", js)

    def test_app_js_fixes_pretint_canvas_bug_and_keeps_original_snapshot(self) -> None:
        js = (ROOT / "src" / "static" / "app.js").read_text(encoding="utf-8-sig")
        self.assertNotIn("loadBaseImage(", js)
        self.assertNotIn("apiJson(", js)
        self.assertIn("state.origInitImageB64", js)
        self.assertIn("setBaseDataUrl", js)
        self.assertIn("loadMaskDataUrl", js)
        self.assertIn('btnRestoreOrigImg', js)
        self.assertIn('pretintStatusBar', js)
        self.assertIn("已开Spectrum提速", js)

    def test_app_js_edit_banner_uses_plain_language_and_guides_recolor(self) -> None:
        js = (ROOT / "src" / "static" / "app.js").read_text(encoding="utf-8-sig")
        self.assertNotIn("capabilities.edit=false", js)
        self.assertIn("局部重绘", js)
        self.assertIn("一键换色", js)

    def test_index_html_and_version_sync(self) -> None:
        html = (ROOT / "src" / "static" / "index.html").read_text(encoding="utf-8-sig")
        main_py = (ROOT / "src" / "main.py").read_text(encoding="utf-8-sig")
        self.assertIn('APP_VERSION = "1.3.1"', main_py)
        self.assertEqual(len(re.findall(r"\?v=1\.3\.1", html)), 4)
        self.assertIn('id="btnRestoreOrigImg"', html)
        self.assertIn('id="pretintStatusBar"', html)
        self.assertIn("一键衣服/物品换色（自动抠图）", html)
        self.assertNotIn("智能色域蒙版 &amp; 预着色", html)
        self.assertIn("Karras（配合 clip_skip=2 推荐；clip_skip=1 动漫易出白图）", html)


if __name__ == "__main__":
    unittest.main()
