"""TDD tests for v1.3.0 universal intent translation, 6-card model matrix, retired hiding, and canvas shape/invert tools."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from core.image_edit_utils import EDIT_INTENTS, recommend_intent_route
from core.model_catalog import SCENARIO_PRESETS, get_scenario, list_scenarios
from core.prompt_optimizer import optimize_offline
from main import create_app


class _DummyAdapter:
    def list_accounts(self, refresh_usage: bool = False):
        return {"accounts": []}

    def list_runtimes(self, sync_remote: bool = False):
        return {"runtimes": []}

    def close(self):
        pass


class TestV130IntentAndUi(unittest.TestCase):
    def test_six_primary_cards_and_retired_hiding_with_backcompat(self) -> None:
        self.assertEqual(SCENARIO_PRESETS[0]["id"], "moss-image-sft-turbo")
        active = list_scenarios(include_retired=False)
        primary_ids = {s["id"] for s in active if s.get("tier") == "primary"}
        self.assertEqual(
            primary_ids,
            {
                "qwen-image-21-turbo-uncensored",
                "moss-image-sft-turbo",
                "semireal-illustrious-25d",
                "illustrious-xl-uncensored",
                "z-image-turbo",
                "cyberrealistic-xl-nsfw",
            },
        )
        active_ids = {s["id"] for s in active}
        self.assertNotIn("moss-image-edit", active_ids)
        self.assertNotIn("qwen-image-edit", active_ids)
        # Historical gallery lookup still resolves retired models cleanly
        self.assertEqual(get_scenario("moss-image-edit")["tier"], "retired")
        self.assertEqual(get_scenario("qwen-image-edit")["tier"], "retired")
        # MommyMia 2.5D spec check
        mm = get_scenario("semireal-illustrious-25d")
        self.assertEqual(mm["model_spec"]["checkpoint_repo"], "75dhsx7/mommymia")
        self.assertEqual(mm["model_spec"]["checkpoint_file"], "semiRealIllustrious_v20.safetensors")
        self.assertEqual(mm["default_sampler"], "dpm++2m")
        self.assertEqual(mm["default_scheduler"], "karras")
        self.assertEqual(mm["clip_skip"], 2)

    def test_universal_intent_routing_and_moss_guardrail(self) -> None:
        self.assertEqual({x["id"] for x in EDIT_INTENTS}, {"keep_pose", "change_pose", "local_detail", "recolor"})

        # Qwen 2.1: keep_pose -> edit (locks pose!), change_pose -> img2img s=0.82 (unlocks pose!)
        r_keep = recommend_intent_route("qwen-image-21-turbo-uncensored", "keep_pose")
        self.assertEqual(r_keep["mode"], "edit")
        self.assertEqual(r_keep["model_fit"], "best")

        r_pose = recommend_intent_route("qwen-image-21-turbo-uncensored", "change_pose")
        self.assertEqual(r_pose["mode"], "img2img")
        self.assertAlmostEqual(r_pose["strength"], 0.82)
        self.assertEqual(r_pose["model_fit"], "best")

        # MOSS Turbo: warn on both change_pose and local_detail
        r_moss_pose = recommend_intent_route("moss-image-sft-turbo", "change_pose")
        self.assertEqual(r_moss_pose["model_fit"], "warn")
        self.assertTrue(bool(r_moss_pose["warning"]))
        r_moss_loc = recommend_intent_route("moss-image-sft-turbo", "local_detail")
        self.assertEqual(r_moss_loc["model_fit"], "warn")

        # MommyMia 2.5D: best on both change_pose (0.80) and local_detail (0.60)
        r_mm_pose = recommend_intent_route("semireal-illustrious-25d", "change_pose")
        self.assertEqual(r_mm_pose["mode"], "img2img")
        self.assertAlmostEqual(r_mm_pose["strength"], 0.80)
        self.assertEqual(r_mm_pose["model_fit"], "best")
        r_mm_loc = recommend_intent_route("semireal-illustrious-25d", "local_detail")
        self.assertEqual(r_mm_loc["mode"], "inpaint")
        self.assertAlmostEqual(r_mm_loc["strength"], 0.60)
        self.assertEqual(r_mm_loc["model_fit"], "best")

        # Recolor uses pretint
        r_rec = recommend_intent_route("cyberrealistic-xl-nsfw", "recolor")
        self.assertEqual(r_rec["mode"], "inpaint")
        self.assertTrue(r_rec["use_pretint"])
        self.assertAlmostEqual(r_rec["strength"], 0.48)

    def test_intent_aware_prompt_optimization_sfw_and_nsfw(self) -> None:
        qwen_sc = get_scenario("qwen-image-21-turbo-uncensored")
        mm_sc = get_scenario("semireal-illustrious-25d")

        o_keep = optimize_offline("把背景换成赛博雨夜街头，穿黑色风衣", scenario=qwen_sc, mode="edit", edit_intent="keep_pose")
        self.assertIn("严格锁定原图人物动作姿势", o_keep["prompt"])

        o_pose = optimize_offline("改成坐在阳光咖啡馆窗边挥手微笑", scenario=qwen_sc, mode="img2img", edit_intent="change_pose")
        self.assertIn("彻底放弃原图站立与叉腰姿势", o_pose["prompt"])

        o_loc = optimize_offline("改成温柔开心的微笑", scenario=qwen_sc, mode="inpaint", edit_intent="local_detail")
        self.assertIn("严格衔接周边原有发型、衣领材质", o_loc["prompt"])

        o_en_loc = optimize_offline("gentle warm smile", scenario=mm_sc, mode="inpaint", edit_intent="local_detail")
        self.assertIn("existing outfit collar/armor material", o_en_loc["prompt"])
        self.assertTrue(bool(o_en_loc["negative_prompt"]))

    def test_api_intent_route_and_bootstrap_contracts(self) -> None:
        with tempfile.TemporaryDirectory() as tmpd:
            app, _rm, _cfg = create_app(app_root=Path(tmpd), adapter_override=_DummyAdapter())
            client = TestClient(app)

            boot = client.get("/api/bootstrap").json()
            self.assertTrue(boot["ok"])
            self.assertEqual(len(boot["edit_intents"]), 4)

            rt = client.get("/api/edit/intent-route?intent=change_pose&scenario_id=moss-image-sft-turbo").json()
            self.assertTrue(rt["ok"])
            self.assertEqual(rt["route"]["model_fit"], "warn")

            opt = client.post("/api/prompt/optimize", json={
                "prompt": "把战衣换成黑色风衣，背景换成雨夜街头",
                "scenario_id": "qwen-image-21-turbo-uncensored",
                "mode": "edit",
                "edit_intent": "keep_pose",
            }).json()
            self.assertTrue(opt["ok"])
            self.assertIn("严格锁定原图人物动作姿势", opt["prompt"])

    def test_js_syntax_and_mask_shape_invert_via_node(self) -> None:
        node_exe = shutil.which("node")
        if not node_exe:
            self.skipTest("node not installed")
        for rel in ("src/static/app.js", "src/static/canvas_mask.js"):
            proc = subprocess.run([node_exe, "--check", str(ROOT / rel)], capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, f"node --check failed for {rel}: {proc.stderr}")

        mask_js = (ROOT / "src" / "static" / "canvas_mask.js").read_text(encoding="utf-8-sig")
        harness = f"""
global.window = {{}};
const makeCanvas = (w, h) => {{
  const buf = new Uint8ClampedArray(w * h * 4);
  const listeners = {{}};
  const ctx = {{
    fillStyle: "#000000",
    strokeStyle: "#ffffff",
    lineWidth: 1,
    clearRect: () => buf.fill(0),
    fillRect: (x, y, rw, rh) => {{
      const v = ctx.fillStyle === "#ffffff" ? 255 : 0;
      const x0 = Math.max(0, Math.floor(x)), y0 = Math.max(0, Math.floor(y));
      const x1 = Math.min(w, Math.ceil(x + rw)), y1 = Math.min(h, Math.ceil(y + rh));
      for (let yy = y0; yy < y1; yy++) {{
        for (let xx = x0; xx < x1; xx++) {{
          const i = (yy * w + xx) * 4;
          buf[i] = v; buf[i+1] = v; buf[i+2] = v; buf[i+3] = 255;
        }}
      }}
    }},
    beginPath: () => {{}},
    moveTo: () => {{}},
    lineTo: () => {{}},
    stroke: () => {{}},
    arc: () => {{}},
    ellipse: (cx, cy, rx, ry) => {{ ctx._lastEllipse = {{ cx, cy, rx, ry }}; }},
    fill: () => {{
      if (ctx._lastEllipse) {{
        const {{ cx, cy, rx, ry }} = ctx._lastEllipse;
        const v = ctx.fillStyle === "#ffffff" ? 255 : 0;
        for (let yy = 0; yy < h; yy++) {{
          for (let xx = 0; xx < w; xx++) {{
            const dx = (xx - cx) / rx, dy = (yy - cy) / ry;
            if (dx * dx + dy * dy <= 1) {{
              const i = (yy * w + xx) * 4;
              buf[i] = v; buf[i+1] = v; buf[i+2] = v; buf[i+3] = 255;
            }}
          }}
        }}
        ctx._lastEllipse = null;
      }}
    }},
    getImageData: () => ({{ data: new Uint8ClampedArray(buf) }}),
    putImageData: (img) => buf.set(img.data),
  }};
  return {{
    width: w, height: h, style: {{}},
    getContext: () => ctx,
    getBoundingClientRect: () => ({{ left: 0, top: 0, width: w, height: h }}),
    addEventListener: (ev, fn) => {{ listeners[ev] = fn; }},
    _fire: (ev, payload) => listeners[ev] && listeners[ev](payload),
    _buf: buf,
  }};
}};
{mask_js}
const baseC = makeCanvas(20, 20);
const maskC = makeCanvas(20, 20);
const p = new window.MaskPainter(baseC, maskC);
p.hasImage = true;
p.clearMask(false);
p.setTool("rect");
maskC._fire("pointerdown", {{ clientX: 2, clientY: 2, pointerId: 1 }});
maskC._fire("pointermove", {{ clientX: 8, clientY: 8 }});
maskC._fire("pointerup", {{}});
const whiteAfterRect = Array.from({{ length: 400 }}, (_, k) => maskC._buf[k * 4] > 127).filter(Boolean).length;
p.invertMask(true);
const whiteAfterInvert = Array.from({{ length: 400 }}, (_, k) => maskC._buf[k * 4] > 127).filter(Boolean).length;
p.undo();
const whiteAfterUndo = Array.from({{ length: 400 }}, (_, k) => maskC._buf[k * 4] > 127).filter(Boolean).length;
p.setTool("ellipse");
p.clearMask(false);
maskC._fire("pointerdown", {{ clientX: 4, clientY: 4, pointerId: 2 }});
maskC._fire("pointermove", {{ clientX: 16, clientY: 16 }});
maskC._fire("pointerup", {{}});
const whiteAfterEllipse = Array.from({{ length: 400 }}, (_, k) => maskC._buf[k * 4] > 127).filter(Boolean).length;
console.log(JSON.stringify({{ whiteAfterRect, whiteAfterInvert, whiteAfterUndo, whiteAfterEllipse }}));
"""
        proc = subprocess.run([node_exe, "-e", harness], capture_output=True, text=True, check=True)
        out = json.loads(proc.stdout.strip())
        self.assertEqual(out["whiteAfterRect"], 36)
        self.assertEqual(out["whiteAfterInvert"], 364)
        self.assertEqual(out["whiteAfterUndo"], 36)
        self.assertGreater(out["whiteAfterEllipse"], 80)

    def test_clip_skip_inheritance_popup_fixes_and_dark_scene_eval(self) -> None:
        import ast
        import re
        from core.engine_base import GenerateRequest
        from core.engine_sdcpp import StableDiffusionCppEngine
        from scripts.eval_bench import evaluate_images
        from PIL import Image, ImageDraw

        # 1) engine_sdcpp falls back to plan["clip_skip"] / plan["scenario"]["clip_skip"]
        eng = StableDiffusionCppEngine()
        req = GenerateRequest(prompt="1girl", width=832, height=1472, steps=28, cfg_scale=5.5, sampler="dpm++2m", scheduler="karras", clip_skip=None)
        code = eng.build_generate_code(req, {"sd_server_port": 8088, "scenario": {"family": "sdxl", "clip_skip": 2}, "model_spec": {}}, "/tmp/c.png")
        m = re.search(r"payload = json\.loads\((['\"])(.*?)\1\)", code, re.S)
        self.assertIsNotNone(m)
        payload = json.loads(ast.literal_eval(m.group(1) + m.group(2) + m.group(1)))
        self.assertEqual(payload.get("clip_skip"), 2)

        # 2) handleGenerate sends clip_skip & handles expand_ahegao_safe + fix_illustrious_nan_combo
        app_js = (ROOT / "src" / "static" / "app.js").read_text(encoding="utf-8-sig")
        hg_start = app_js.index("async function handleGenerate(")
        hg_slice = app_js[hg_start : hg_start + 4500]
        self.assertIn("clip_skip:", hg_slice)
        self.assertIn('it.action === "expand_ahegao_safe"', hg_slice)
        self.assertIn('it.action === "fix_illustrious_nan_combo"', hg_slice)

        # 3) eval_bench does NOT false-alarm on dark-night background with bright face, still flags true blackened face
        with tempfile.TemporaryDirectory() as tmpd:
            td = Path(tmpd)
            src = td / "src.png"
            night_ok = td / "night_ok.png"
            blackened = td / "blackened.png"
            Image.new("RGB", (100, 100), (200, 200, 200)).save(src)
            im_n = Image.new("RGB", (100, 100), (15, 18, 28))
            ImageDraw.Draw(im_n).ellipse([38, 12, 62, 30], fill=(165, 160, 162))
            im_n.save(night_ok)
            Image.new("RGB", (100, 100), (20, 20, 20)).save(blackened)
            rep = evaluate_images([night_ok, blackened], source_path=src)
            by_name = {x["name"]: x for x in rep["items"]}
            self.assertEqual(by_name["night_ok.png"]["hard_fails"], [])
            self.assertTrue(any("skin_darkened" in hf for hf in by_name["blackened.png"]["hard_fails"]))

    def test_pretint_rejects_cool_gray_green_wall_and_ui_polish_contracts(self) -> None:
        import base64
        import io
        from PIL import Image, ImageDraw
        from core.image_edit_utils import generate_color_mask_and_pretint

        # Cool-gray/greenish minimalist wall (low sat ~0.18-0.22, hue ~165-185) + vivid emerald dress
        img = Image.new("RGB", (180, 260), (140, 168, 165))
        d = ImageDraw.Draw(img)
        # Left window frame cool-blue/cyan glass tint
        d.rectangle([0, 0, 32, 260], fill=(125, 162, 168))
        # Vivid emerald dress in center
        d.rectangle([62, 60, 120, 220], fill=(18, 132, 76))
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        res = generate_color_mask_and_pretint(
            base64.b64encode(buf.getvalue()).decode("ascii"),
            source_color="green",
            target_color="burgundy",
            roi="full",
        )
        msk = Image.open(io.BytesIO(base64.b64decode(res["mask_image_b64"]))).convert("L")
        out = Image.open(io.BytesIO(base64.b64decode(res["pretinted_image_b64"]))).convert("RGB")
        # Wall & window must be untouched (0 mask, exact original RGB)
        for pt in ((165, 30), (165, 220), (16, 130)):
            self.assertEqual(msk.getpixel(pt), 0, f"wall leaked at {pt}")
        self.assertEqual(out.getpixel((165, 30)), (140, 168, 165))
        # Dress center must be masked & shifted strongly toward burgundy
        self.assertGreater(msk.getpixel((90, 140)), 220)
        dr, dg, _db = out.getpixel((90, 140))
        self.assertGreater(dr, dg + 40)

        # UI polish static contracts
        html = (ROOT / "src" / "static" / "index.html").read_text(encoding="utf-8-sig")
        css = (ROOT / "src" / "static" / "styles.css").read_text(encoding="utf-8-sig")
        self.assertIn('id="strengthSlider" min="0.05" max="1.0" step="0.01"', html)
        self.assertIn('id="advancedDrawerHint"', html)
        self.assertIn("top: 56px; bottom: auto;", css)
        self.assertIn(".more-scenarios-drawer .sub-drawer-body", css)

    def test_pretint_v3_erosion_disconnect_hole_fill_and_anti_halo(self) -> None:
        import base64
        import io
        from PIL import Image, ImageDraw
        from core.image_edit_utils import generate_color_mask_and_pretint

        # Bright white wall background
        img = Image.new("RGB", (200, 260), (245, 245, 245))
        d = ImageDraw.Draw(img)
        # Main emerald dress in center (not touching image corners)
        d.rectangle([55, 50, 145, 232], fill=(18, 134, 78))
        # Peach skin patch directly adjacent to right dress edge (must not get pink halo)
        d.rectangle([146, 80, 172, 160], fill=(235, 200, 180))
        # Bottom-left corner green windowsill connected to hem by a narrow 3px bridge
        d.rectangle([0, 236, 48, 259], fill=(22, 128, 72))
        d.rectangle([42, 229, 58, 231], fill=(20, 130, 74))
        # Enclosed black hole inside dress torso
        d.rectangle([88, 95, 108, 120], fill=(16, 20, 18))
        # Dark vertical shadow fold opening to the bottom hem
        d.rectangle([94, 170, 99, 232], fill=(12, 22, 16))

        buf = io.BytesIO()
        img.save(buf, format="PNG")
        res = generate_color_mask_and_pretint(
            base64.b64encode(buf.getvalue()).decode("ascii"),
            source_color="green",
            target_color="burgundy",
            roi="full",
        )
        msk = Image.open(io.BytesIO(base64.b64decode(res["mask_image_b64"]))).convert("L")
        out = Image.open(io.BytesIO(base64.b64decode(res["pretinted_image_b64"]))).convert("RGB")

        # (a) Bottom-left corner windowsill severed and untouched
        self.assertEqual(msk.getpixel((12, 250)), 0)
        self.assertEqual(out.getpixel((12, 250)), (22, 128, 72))
        # (b) Enclosed hole AND dark vertical shadow fold filled cleanly
        self.assertGreaterEqual(msk.getpixel((98, 108)), 220)
        self.assertGreaterEqual(msk.getpixel((96, 205)), 220)
        # (c) White wall & peach skin 2px outside dress have zero pink halo
        wr, wg, wb = out.getpixel((53, 120))
        self.assertLessEqual(abs(wr - 245), 3, f"white wall halo: {(wr, wg, wb)}")
        sr, sg, sb = out.getpixel((148, 120))
        self.assertLessEqual(abs(sr - 235), 3, f"skin halo: {(sr, sg, sb)}")
        # Dress center shifted strongly to burgundy
        dr, dg, _db = out.getpixel((70, 120))
        self.assertGreater(dr, dg + 40)

    def test_catalog_all_13_preset_safety_invariants(self) -> None:
        self.assertEqual(len(SCENARIO_PRESETS), 13)
        for sc in SCENARIO_PRESETS:
            sid = sc["id"]
            min_s = int(sc["recommended_min_steps"])
            def_s = int(sc["default_steps"])
            max_s = int(sc["recommended_max_steps"])
            self.assertLessEqual(min_s, def_s, f"{sid}: min_s > def_s")
            self.assertLessEqual(def_s, max_s, f"{sid}: def_s > max_s")
            w = int(sc["default_width"])
            h = int(sc["default_height"])
            self.assertEqual(w % 32, 0, f"{sid}: width not 32px aligned")
            self.assertEqual(h % 32, 0, f"{sid}: height not 32px aligned")
            self.assertLessEqual(w * h, 1474560, f"{sid}: default res > 1.47MP")
        self.assertAlmostEqual(get_scenario("rouwei-08-epsilon")["default_cfg"], 4.5)
        q21 = get_scenario("qwen-image-21-turbo-uncensored")
        self.assertEqual(q21["recommended_min_steps"], 8)
        self.assertEqual(q21["recommended_max_steps"], 8)

    def test_backend_prompt_guard_parameter_safety(self) -> None:
        from core.prompt_guard import analyze_prompt_risks

        q21 = get_scenario("qwen-image-21-turbo-uncensored")
        cyber = get_scenario("cyberrealistic-xl-nsfw")
        zimg = get_scenario("z-image-turbo")
        mm = get_scenario("semireal-illustrious-25d")

        r_over = analyze_prompt_risks("a girl", scenario=q21, cfg_scale=4.5, steps=8)
        self.assertIn("turbo_cfg_overcook", [i["code"] for i in r_over["issues"]])
        self.assertTrue(r_over["has_high_risk"])

        r_low = analyze_prompt_risks("1girl", scenario=cyber, cfg_scale=1.0, steps=32)
        self.assertIn("sdxl_low_cfg", [i["code"] for i in r_low["issues"]])
        self.assertTrue(r_low["has_high_risk"])

        r_steps = analyze_prompt_risks("poster", scenario=zimg, cfg_scale=1.0, steps=20)
        self.assertIn("turbo_steps_out_of_range", [i["code"] for i in r_steps["issues"]])

        r_lcm = analyze_prompt_risks("1girl", scenario=cyber, cfg_scale=4.5, sampler="lcm", steps=32)
        self.assertIn("incompatible_lcm_sampler", [i["code"] for i in r_lcm["issues"]])
        self.assertTrue(r_lcm["has_high_risk"])

        r_res = analyze_prompt_risks("1girl", scenario=cyber, cfg_scale=4.5, width=1536, height=1536, steps=32)
        self.assertIn("extreme_resolution_risk", [i["code"] for i in r_res["issues"]])

        r_nan = analyze_prompt_risks("1girl", scenario=mm, cfg_scale=5.5, sampler="dpm++2m", scheduler="karras", clip_skip=1, steps=32)
        self.assertIn("nan_white_image_combo", [i["code"] for i in r_nan["issues"]])
        self.assertTrue(r_nan["has_high_risk"])

    def test_frontend_presets_and_guards_via_node(self) -> None:
        html = (ROOT / "src" / "static" / "index.html").read_text(encoding="utf-8-sig")
        self.assertNotIn('value="lcm"', html)
        node_exe = shutil.which("node")
        if not node_exe:
            self.skipTest("node not installed")
        app_js = (ROOT / "src" / "static" / "app.js").read_text(encoding="utf-8-sig")
        scenarios_json = json.dumps(SCENARIO_PRESETS, ensure_ascii=False)
        harness = f"""
const els = {{}};
const makeEl = (id) => ({{
  id, value: "", textContent: "", innerHTML: "", title: "", style: {{}}, open: false, checked: false,
  classList: {{ add() {{}}, remove() {{}}, toggle() {{}}, contains() {{ return false; }} }},
  addEventListener() {{}}, appendChild() {{}}, focus() {{}},
}});
const getEl = (id) => (els[id] ||= makeEl(id));
global.window = {{ addEventListener() {{}} }};
global.document = {{
  getElementById: getEl,
  querySelectorAll: () => [],
  createElement: (tag) => makeEl(tag),
  addEventListener() {{}},
}};
global.fetch = async () => ({{ ok: true, json: async () => ({{}}) }});
global.setTimeout = () => 0;
global.clearTimeout = () => {{}};
global.setInterval = () => 0;
global.localStorage = {{ getItem: () => null, setItem() {{}}, removeItem() {{}} }};
global.navigator = {{ clipboard: {{ writeText: async () => {{}} }} }};
const src = {json.dumps(app_js)};
const tailIdx = src.lastIndexOf("}})();");
if (tailIdx === -1) throw new Error("tail not found");
const exposed = src.slice(0, tailIdx) + "\\nwindow.__test = {{ state, applyQualityPreset, getRecommendedInpaintStrength, inspectPromptRisks }};\\n}})();";
eval(exposed);
const scenarios = {scenarios_json};
const T = window.__test;
T.state.scenarios = scenarios;
const violations = [];
for (const sc of scenarios) {{
  T.state.selectedScenarioId = sc.id;
  for (const q of ["fast", "balanced", "hd"]) {{
    T.applyQualityPreset(q);
    const s = Number(getEl("stepsSlider").value);
    const c = Number(getEl("cfgSlider").value);
    if (s < sc.recommended_min_steps || s > sc.recommended_max_steps) {{
      violations.push(`${{sc.id}}:${{q}}:steps=${{s}} not in [${{sc.recommended_min_steps}},${{sc.recommended_max_steps}}]`);
    }}
    if (Math.abs(c - sc.default_cfg) > 1e-6) {{
      violations.push(`${{sc.id}}:${{q}}:cfg=${{c}} != ${{sc.default_cfg}}`);
    }}
  }}
}}
T.state.editIntent = "local_detail";
const mossRec = T.getRecommendedInpaintStrength(scenarios.find((x) => x.id === "moss-image-sft-turbo"));
const q21 = scenarios.find((x) => x.id === "qwen-image-21-turbo-uncensored");
const cyber = scenarios.find((x) => x.id === "cyberrealistic-xl-nsfw");
const rOver = T.inspectPromptRisks({{ prompt: "a", scenario: q21, cfgScale: 4.5, steps: 8, width: 768, height: 1280 }}).issues.map((i) => i.code);
const rLow = T.inspectPromptRisks({{ prompt: "a", scenario: cyber, cfgScale: 1.0, steps: 32, width: 832, height: 1216 }}).issues.map((i) => i.code);
const rRes = T.inspectPromptRisks({{ prompt: "a", scenario: cyber, cfgScale: 4.5, steps: 32, width: 1536, height: 1536 }}).issues.map((i) => i.code);
console.log(JSON.stringify({{ violations, mossRec, rOver, rLow, rRes }}));
"""
        with tempfile.NamedTemporaryFile("w", suffix=".js", encoding="utf-8", delete=False) as tf:
            tf.write(harness)
            js_path = Path(tf.name)
        try:
            proc = subprocess.run([node_exe, str(js_path)], capture_output=True, text=True, check=True)
        finally:
            js_path.unlink(missing_ok=True)
        out = json.loads(proc.stdout.strip().splitlines()[-1])
        self.assertEqual(out["violations"], [])
        self.assertLessEqual(out["mossRec"], 0.55)
        self.assertIn("turbo_cfg_overcook", out["rOver"])
        self.assertIn("sdxl_low_cfg", out["rLow"])
        self.assertIn("extreme_resolution_risk", out["rRes"])


if __name__ == "__main__":
    unittest.main()
