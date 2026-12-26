"""v1.3.3 WebUI 易用性前端契约单测（静态文件契约）。"""
import re
import unittest
from pathlib import Path

STATIC = Path(__file__).resolve().parents[1] / "src" / "static"


def _read(name):
    return (STATIC / name).read_text(encoding="utf-8-sig")


class WebUiUxContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = _read("index.html")
        cls.js = _read("app.js")
        cls.css = _read("styles.css")

    def test_toast_bottom_right(self):
        self.assertRegex(self.css, r"\.toast-container\s*\{\s*position: fixed;\s*right: 18px;\s*bottom: 18px;\s*top: auto;")

    def test_init_defaults_silent(self):
        self.assertIn("applyScenarioDefaults(getSelectedScenario(), { silent: true })", self.js)
        self.assertIn("!silent", self.js)

    def test_free_pro_copy(self):
        self.assertIn("另一组已锁定禁用", self.html)
        self.assertNotIn("免费模式仅展示并允许 Free 账号", self.html)

    def test_badge_semantics(self):
        self.assertIn("不支持指令改图（支持图生图/重绘）", self.js)

    def test_nav_media_query(self):
        m = re.search(r"@media \(max-width: 1360px\)\s*\{(.*?)\n\}", self.css, re.S)
        self.assertIsNotNone(m)
        self.assertIn("nav-tab", m.group(1))
        self.assertIn("nowrap", m.group(1))
        self.assertIn("nav-secondary-tag", self.css)

    def test_canvas_card_above_prompt(self):
        self.assertIn(".create-left > #imgInputCard { order: -1; }", self.css)

    def test_btn_nowrap(self):
        self.assertRegex(self.css, r"\.btn\s*\{\s*white-space:\s*nowrap;\s*flex-shrink:\s*0;")

    def test_gallery_tag_row_single_line(self):
        self.assertIn("opt-field-col", self.html)
        self.assertIn("inline-actions nowrap", self.html)
        self.assertIn("flex-wrap: nowrap", self.css)

    def test_pretint_compact_and_steps(self):
        self.assertIn("pretint-bar-inner", self.html)
        self.assertIn('id="quickStartSteps"', self.html)
        self.assertIn("选模型", self.html)

    def test_sidecar_disable_dropdowns(self):
        for sid in ("llmSidecarModeSelect", "llmSidecarGpuSelect", "llmSidecarModelSelect", "llmSidecarAccountSelect"):
            self.assertIn(f'"{sid}"', self.js)
        self.assertIn("sidecarUnavail", self.js)

    def test_favicon_inline(self):
        self.assertRegex(self.html, r'<link rel="icon" href="data:image/svg\+xml')

    def test_keep_clause_and_gallery_inpaint(self):
        for t in ("保持面部不变", "保持姿态构图", "保持光影背景"):
            self.assertIn(t, self.html)
        self.assertIn('sendImageToTab(it.url, "inpaint", it.id)', self.js)
        self.assertIn("keepClauseBar", self.js)


if __name__ == "__main__":
    unittest.main()
