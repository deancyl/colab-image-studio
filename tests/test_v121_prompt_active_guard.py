"""Behavioral & cross-layer tests for v1.2.1 active prompt guard."""

from __future__ import annotations

import io
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

_APP_ROOT = Path(__file__).resolve().parent.parent
_SRC_DIR = _APP_ROOT / "src"
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from core.model_catalog import get_scenario
from core.prompt_guard import analyze_prompt_risks, remove_negated_anatomy_phrases, strip_inline_sections
from core.prompt_optimizer import optimize_prompt
from main import create_app

_REAL_ACCIDENT_PROMPT = """PROMPT:

Create an authentic, ultra-photorealistic candid nighttime fashion photograph of a beautiful 32-year-old East Asian woman inside a vintage European flower boutique.

COSTUME:
A luxurious deep emerald-green silk satin wrap skirt with a dramatically high asymmetric thigh slit.

POSE:
She sits casually on the edge of a wooden worktable. One leg hangs naturally downward while the other rests comfortably on a low wooden stool.

PHOTOGRAPHY:
Vertical 9:16 composition, slightly low camera angle, full body visible from head to toes.

NEGATIVE PROMPT:

Cheongsam, Mandarin collar, malformed feet, extra fingers, duplicated limbs, cropped feet, watermark, text."""


def _tiny_png_bytes() -> bytes:
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (64, 64), (100, 120, 150)).save(buf, format="PNG")
    return buf.getvalue()


class _FakeAdapter:
    def __init__(self) -> None:
        self.last_prompt = ""
        self._png = _tiny_png_bytes()

    def list_accounts(self):
        return {"accounts": [{"name": "free_a", "tier": "free"}]}

    def adopt_runtime(self, **_kwargs):
        return {"adopted": False}

    def create_runtime(self, **_kwargs):
        return {"ok": True}

    def exec_code(self, *, code: str, **_kwargs):
        if "TELEMETRY_JSON" in code:
            return {"stdout": 'TELEMETRY_JSON:{"gpu":{},"ram":{},"disk":{}}'}
        if "IMAGE_GEN_RESULT" in code:
            self.last_prompt = code
            return {"stdout": 'IMAGE_GEN_RESULT:{"ok":true,"seed":42,"elapsed_sec":1.0,"actual_steps":20}'}
        return {"stdout": ""}

    def download_file(self, *, local_path: str, **_kwargs):
        Path(local_path).write_bytes(self._png)

    def stop_runtime(self, **_kwargs):
        return {"ok": True}

    def list_runtimes(self):
        return {"runtimes": []}

    def close(self):
        pass


class TestPromptActiveGuard(unittest.TestCase):
    def test_real_accident_prompt_hits_all_expected_guards(self) -> None:
        sc = get_scenario("moss-image-sft")
        rep = analyze_prompt_risks(
            _REAL_ACCIDENT_PROMPT,
            negative_prompt="",
            scenario=sc,
            width=768,
            height=1024,
            cfg_scale=3.0,
            mode="txt2img",
            cache_mode="easycache",
        )
        codes = {it["code"] for it in rep["issues"]}
        self.assertTrue(rep["has_high_risk"])
        self.assertIn("inline_negative_block", codes)
        self.assertIn("leading_prompt_label", codes)
        self.assertIn("aspect_ratio_mismatch", codes)
        self.assertIn("easycache_complex_pose", codes)
        self.assertEqual(rep["suggested_size"], {"ratio": "9:16", "width": 768, "height": 1280})
        self.assertNotIn("NEGATIVE PROMPT", rep["stripped_prompt"])
        self.assertNotIn("duplicated limbs", rep["stripped_prompt"])
        self.assertFalse(rep["stripped_prompt"].lstrip().startswith("PROMPT:"))

    def test_zero_false_positives_on_safe_phrases(self) -> None:
        sc = get_scenario("moss-image-sft")
        safe_cases = [
            "minimalist room with negative space and negative film aesthetic, soft daylight",
            "vintage clock showing 9:16 on the brick wall, warm dusk lighting",
            "portrait with no makeup, no glasses, no watermark, natural skin",
            "neon sign reads: PROMPT: HELLO in a rainy alley",
            "woman sitting with strictly two legs visible, one leg resting on a stool",
        ]
        for text in safe_cases:
            rep = analyze_prompt_risks(
                text,
                negative_prompt="",
                scenario=sc,
                width=768,
                height=1024,
                cfg_scale=3.0,
                mode="txt2img",
                cache_mode="easycache",
            )
            codes = {it["code"] for it in rep["issues"]}
            self.assertNotIn("inline_negative_block", codes, f"False positive on: {text}")
            self.assertNotIn("leading_prompt_label", codes, f"False positive on: {text}")
            self.assertNotIn("inline_negated_anatomy", codes, f"False positive on: {text}")
            self.assertNotIn("aspect_ratio_mismatch", codes, f"False positive on: {text}")
            self.assertNotIn("easycache_complex_pose", codes, f"False positive on: {text}")
            self.assertFalse(rep["has_high_risk"], f"Unexpected high risk on: {text}")

    def test_negated_anatomy_removal_and_cn_inline_negative(self) -> None:
        cleaned, hits = remove_negated_anatomy_phrases("beautiful woman, no extra fingers, without duplicated limbs, soft lighting")
        self.assertEqual(len(hits), 2)
        self.assertNotIn("extra fingers", cleaned.lower())
        self.assertNotIn("duplicated limbs", cleaned.lower())
        self.assertIn("soft lighting", cleaned)

        sec = strip_inline_sections("正向提示词：\n花店里的女人\n\n负向提示词：\n多余手指，三条腿")
        self.assertTrue(sec["has_inline_negative"])
        self.assertTrue(sec["has_leading_prompt_label"])
        self.assertEqual(sec["cleaned_prompt"].strip(), "花店里的女人")
        self.assertIn("多余手指", sec["inline_negative_text"])

    def test_optimizer_strips_inline_negative_without_passing_it_through(self) -> None:
        sc = get_scenario("moss-image-sft")
        res = optimize_prompt(_REAL_ACCIDENT_PROMPT, scenario=sc, mode="txt2img")
        self.assertNotIn("NEGATIVE PROMPT", res["prompt"])
        self.assertNotIn("duplicated limbs", res["prompt"])
        self.assertTrue(any("NEGATIVE PROMPT" in w for w in res.get("warnings", [])))
        self.assertIn("已剥离内联 NEGATIVE PROMPT 段落", res.get("notes", ""))

    def test_api_inspect_and_generate_safety_net_do_not_mutate_prompt(self) -> None:
        adapter = _FakeAdapter()
        with tempfile.TemporaryDirectory() as tmpd:
            app, rm, _cfg = create_app(app_root=Path(tmpd), adapter_override=adapter)
            client = TestClient(app)
            rm._update_state(ready=True, account="free_a", session_name="image-studio", scenario_id="moss-image-sft")
            rm._active_plan = {"scenario_id": "moss-image-sft", "cache_mode": "easycache"}

            r_insp = client.post(
                "/api/prompt/inspect",
                json={
                    "prompt": _REAL_ACCIDENT_PROMPT,
                    "negative_prompt": "",
                    "width": 768,
                    "height": 1024,
                    "cfg_scale": 3.0,
                    "mode": "txt2img",
                },
            )
            self.assertEqual(r_insp.status_code, 200)
            data = r_insp.json()
            self.assertTrue(data["ok"])
            self.assertTrue(data["has_high_risk"])
            self.assertEqual(data["suggested_size"], {"ratio": "9:16", "width": 768, "height": 1280})

            r_gen = client.post(
                "/api/generate",
                json={
                    "prompt": _REAL_ACCIDENT_PROMPT,
                    "negative_prompt": "",
                    "width": 768,
                    "height": 1024,
                    "steps": 20,
                    "cfg_scale": 3.0,
                    "mode": "txt2img",
                },
            )
            self.assertEqual(r_gen.status_code, 200)
            gen_data = r_gen.json()
            self.assertTrue(gen_data["ok"])
            self.assertTrue(any("NEGATIVE PROMPT" in w for w in gen_data.get("warnings", [])))
            # Must preserve original prompt verbatim in saved metadata (never silently mutate).
            self.assertIn("NEGATIVE PROMPT", gen_data["items"][0]["prompt"])
            logs = rm.get_logs(0).get("items", [])
            self.assertTrue(any("NEGATIVE PROMPT" in str(lg.get("plain") or "") for lg in logs))

    def test_frontend_js_guard_parity_undo_and_modal(self) -> None:
        node_exe = shutil.which("node")
        if not node_exe:
            self.skipTest("node runtime unavailable")
        script = r"""
const assert = require("assert");
const fs = require("fs");
const path = require("path");
const vm = require("vm");
const appRoot = process.argv[1];
const src = fs.readFileSync(path.join(appRoot, "src/static/app.js"), "utf8");

function makeEl(id, tag = "div") {
  const classes = new Set();
  const attrs = {};
  const listeners = {};
  const el = {
    id, tagName: tag.toUpperCase(), value: "", textContent: "", innerHTML: "",
    checked: false, disabled: false, children: [], dataset: {}, style: {}, options: [],
    classList: {
      add: (...xs) => xs.forEach((x) => classes.add(x)),
      remove: (...xs) => xs.forEach((x) => classes.delete(x)),
      toggle: (x, f) => (f === undefined ? (classes.has(x) ? classes.delete(x) : classes.add(x)) : (f ? classes.add(x) : classes.delete(x))),
      contains: (x) => classes.has(x),
    },
    setAttribute: (k, v) => { attrs[k] = String(v); },
    getAttribute: (k) => attrs[k] ?? null,
    appendChild: (c) => { el.children.push(c); return c; },
    addEventListener: (ev, fn) => { listeners[ev] = listeners[ev] || []; listeners[ev].push(fn); },
    removeEventListener: (ev, fn) => { listeners[ev] = (listeners[ev] || []).filter((f) => f !== fn); },
    dispatch: (ev, evtObj = {}) => { (listeners[ev] || []).forEach((fn) => fn(evtObj)); },
    focus: () => {},
    remove: () => {},
    querySelectorAll: () => [],
    closest: () => null,
    scrollIntoView: () => {},
  };
  return el;
}

const realPrompt = process.argv[2];

function makeHarness({ modalChoice = "fix", scenarioId = "moss-image-sft" } = {}) {
  const els = new Map();
  const getEl = (id) => { if (!els.has(id)) els.set(id, makeEl(id)); return els.get(id); };
  [
    "promptInput","negPromptInput","promptGuardBar","optNoteBar","btnUndoOptimize",
    "widthSlider","heightSlider","widthVal","heightVal","stepsSlider","stepsVal",
    "cfgSlider","cfgVal","batchSlider","batchVal","strengthSlider","strengthVal",
    "samplerSelect","seedInput","btnGenerate","genBtnText","stageEmpty","stageMainImg",
    "stageLoading","stageLoadingText","toastContainer","negPromptLabel","btnFillNegPreset",
    "promptGuardModal","promptGuardModalList","btnGuardFixAndRun","btnGuardProceed","btnGuardCancel",
    "quickScenarioSelect","paramSummaryText","buildStaleBanner","editCompatBanner","editCompatText","btnSwitchEditModel",
  ].forEach((id) => getEl(id));
  getEl("widthSlider").value = "768";
  getEl("heightSlider").value = "1024";
  getEl("cfgSlider").value = "3.0";
  getEl("stepsSlider").value = "20";
  getEl("batchSlider").value = "1";
  getEl("samplerSelect").value = "euler";
  getEl("seedInput").value = "-1";
  getEl("buildStaleBanner").classList.add("hidden");
  getEl("promptGuardBar").classList.add("hidden");
  getEl("editCompatBanner").classList.add("hidden");

  const modal = getEl("promptGuardModal");
  let modalShown = 0;
  modal.showModal = () => {
    modalShown += 1;
    if (modalChoice === "fix") getEl("btnGuardFixAndRun").onclick();
    else if (modalChoice === "proceed") getEl("btnGuardProceed").onclick();
    else getEl("btnGuardCancel").onclick();
  };
  modal.close = () => {};

  const scenarios = [
    { id: "moss-image-sft", title: "MOSS-Image SFT", family: "moss", prompt_lang: "bilingual_llm", cache_mode: "easycache", default_width: 768, default_height: 1024, default_steps: 20, default_cfg: 3.0, default_sampler: "euler", capabilities: { txt2img: true, img2img: false, inpaint: false, edit: false }, badges: [] },
  ];
  let domReady = null;
  let genBodies = [];
  const doc = {
    getElementById: (id) => getEl(id),
    createElement: (tag) => makeEl("", tag),
    createTextNode: (t) => ({ nodeType: 3, textContent: String(t) }),
    querySelectorAll: () => [],
    querySelector: () => null,
    addEventListener: () => {},
    body: makeEl("body"),
  };
  const sandbox = {
    document: doc,
    window: {
      addEventListener: (ev, fn) => { if (ev === "DOMContentLoaded") domReady = fn; },
      getSelection: () => ({ isCollapsed: true }),
      location: { reload: () => {} },
      MaskPainter: function () {
        this.hasImage = false;
        this.loadDataUrl = () => {};
        this.setBrushSize = () => {};
        this.setEraser = () => {};
        this.clear = () => {};
        this.exportMaskBase64 = () => "";
      },
      PosterOverlay: { open: () => {} },
    },
    localStorage: { getItem: () => null, setItem: () => {}, removeItem: () => {} },
    sessionStorage: { getItem: () => null, setItem: () => {}, removeItem: () => {} },
    setTimeout: (fn) => { fn(); return 1; },
    clearTimeout: () => {},
    setInterval: () => 1,
    clearInterval: () => {},
    console,
    fetch: async (url, opts) => {
      if (url === "/api/generate") {
        genBodies.push(JSON.parse(opts.body));
        return { ok: true, status: 200, json: async () => ({ ok: true, items: [], warnings: [] }) };
      }
      if (url === "/api/config") return { ok: true, status: 200, json: async () => ({ config: { active_scenario: scenarioId }, scenarios, default_scenario_id: scenarioId, free_gpus: ["T4"], pro_gpus: ["L4"], single_shape_gpus: ["L4"], disk_backend_build_id: "b1", disk_frontend_build_id: "f1" }) };
      if (url === "/api/health") return { ok: true, status: 200, json: async () => ({ ok: true, backend_build_id: "b1", frontend_build_id: "f1", backend_stale: false, frontend_stale: false, build_stale: false }) };
      if (url === "/api/runtime/status") return { ok: true, status: 200, json: async () => ({ ready: true, stage: "ready", scenario_id: scenarioId, cache_mode: "easycache", logs: [] }) };
      if (url === "/api/accounts") return { ok: true, status: 200, json: async () => ({ accounts: [] }) };
      if (url.startsWith("/api/gallery")) return { ok: true, status: 200, json: async () => ({ ok: true, items: [], total: 0, models: [], tags: [] }) };
      if (url === "/api/prompt/presets") return { ok: true, status: 200, json: async () => ({ styles: [], shots: [] }) };
      return { ok: true, status: 200, json: async () => ({ ok: true }) };
    },
    Image: function () {},
    Event: function () {},
    FileReader: function () {},
    URL: { createObjectURL: () => "", revokeObjectURL: () => {} },
  };
  vm.createContext(sandbox);
  vm.runInContext(src, sandbox);
  return {
    getEl,
    getModalShown: () => modalShown,
    getGenBodies: () => genBodies,
    start: async () => { await domReady(); await new Promise((r) => setImmediate(r)); },
  };
}

function collectButtons(node, out = []) {
  if (!node) return out;
  if (node.tagName === "BUTTON") out.push(node);
  (node.children || []).forEach((c) => collectButtons(c, out));
  return out;
}

(async () => {
  // 1) Paste triggers active guard bar with high-risk strip button, ratio switch, and undo
  const h1 = makeHarness({ modalChoice: "cancel" });
  await h1.start();
  h1.getEl("promptInput").value = realPrompt;
  h1.getEl("promptInput").dispatch("paste");
  assert.strictEqual(h1.getEl("promptGuardBar").classList.contains("hidden"), false);
  let btns = collectButtons(h1.getEl("promptGuardBar"));
  assert.strictEqual(btns.some((b) => b.textContent.includes("一键剥离")), true);
  assert.strictEqual(btns.some((b) => b.textContent.includes("切至 9:16")), true);

  // Cancel modal blocks /api/generate
  await h1.getEl("btnGenerate").onclick();
  assert.strictEqual(h1.getModalShown(), 1);
  assert.strictEqual(h1.getGenBodies().length, 0);

  // Click strip button -> cleans prompt and enables undo
  const stripBtn = btns.find((b) => b.textContent.includes("一键剥离"));
  stripBtn.onclick();
  assert.strictEqual(h1.getEl("promptInput").value.includes("NEGATIVE PROMPT"), false);
  assert.strictEqual(h1.getEl("promptInput").value.includes("duplicated limbs"), false);
  btns = collectButtons(h1.getEl("promptGuardBar"));
  const undoBtn = btns.find((b) => b.textContent.includes("撤销修复"));
  assert.ok(undoBtn);
  undoBtn.onclick();
  assert.strictEqual(h1.getEl("promptInput").value.includes("NEGATIVE PROMPT"), true);

  // Click ratio switch -> updates sliders to 768x1280
  btns = collectButtons(h1.getEl("promptGuardBar"));
  const ratioBtn = btns.find((b) => b.textContent.includes("切至 9:16"));
  ratioBtn.onclick();
  assert.strictEqual(String(h1.getEl("widthSlider").value), "768");
  assert.strictEqual(String(h1.getEl("heightSlider").value), "1280");

  // 2) Modal "fix" strips inline negative and submits clean prompt
  const h2 = makeHarness({ modalChoice: "fix" });
  await h2.start();
  h2.getEl("promptInput").value = realPrompt;
  h2.getEl("promptInput").oninput();
  await h2.getEl("btnGenerate").onclick();
  assert.strictEqual(h2.getModalShown(), 1);
  assert.strictEqual(h2.getGenBodies().length, 1);
  assert.strictEqual(h2.getGenBodies()[0].prompt.includes("NEGATIVE PROMPT"), false);

  // 3) Safe prompt triggers NO modal and NO guard bar
  const h3 = makeHarness({ modalChoice: "cancel" });
  await h3.start();
  h3.getEl("promptInput").value = "minimalist room with negative space and clock showing 9:16";
  h3.getEl("promptInput").oninput();
  assert.strictEqual(h3.getEl("promptGuardBar").classList.contains("hidden"), true);
  await h3.getEl("btnGenerate").onclick();
  assert.strictEqual(h3.getModalShown(), 0);
  assert.strictEqual(h3.getGenBodies().length, 1);

  console.log("NODE_V121_GUARD_OK");
})();
"""
        proc = subprocess.run(
            [node_exe, "-e", script, str(_APP_ROOT), _REAL_ACCIDENT_PROMPT],
            capture_output=True,
            timeout=15,
        )
        out = proc.stdout.decode("utf-8", errors="replace")
        err = proc.stderr.decode("utf-8", errors="replace")
        self.assertEqual(proc.returncode, 0, f"Node v1.2.1 test failed:\nSTDOUT:\n{out}\nSTDERR:\n{err}")
        self.assertIn("NODE_V121_GUARD_OK", out)


if __name__ == "__main__":
    unittest.main()
