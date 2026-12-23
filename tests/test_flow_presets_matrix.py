"""Offline full-matrix verification: all 11 non-retired scenarios x short/edit/NSFW/long prompts & param guards."""

from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from core.model_catalog import list_scenarios
from core.prompt_guard import analyze_prompt_risks
from core.prompt_optimizer import compile_flow_prompt

_CJK_RE = re.compile(r"[\u4e00-\u9fff]")

CORE_SHORT_PROMPTS = [
    "女奥特曼被怪兽揍到翻白眼",
    "赛博朋克黑猫在东京雨夜",
    "极简咖啡店logo",
    "霜华纪元电影海报",
    "让人物微笑",
    "把绿裙子改成酒红",
    "被触手捆绑高潮阿黑颜",
]

NON_HUMAN_TOKENS_CN = ("少女", "美少女", "成年女性", "女性面容", "女战士", "美女", "玉足", "纤细双腿")
NON_HUMAN_TOKENS_EN = ("1girl", "adult woman", "adult female", "female face", "beautiful girl", "waifu")


class TestFlowPresetsMatrix(unittest.TestCase):
    def setUp(self) -> None:
        self.scenarios = list_scenarios(include_retired=False)
        self.assertEqual(len(self.scenarios), 11, "Expected 11 non-retired scenarios")

    def test_all_11_scenarios_catalog_invariants(self) -> None:
        for sc in self.scenarios:
            sid = sc["id"]
            lang = sc.get("prompt_lang")
            family = str(sc.get("family") or "").lower()
            if lang == "english_clip":
                self.assertEqual(family, "sdxl", f"{sid}: english_clip should be sdxl")
                self.assertEqual(int(sc.get("clip_skip") or 0), 2, f"{sid}: SDXL must default clip_skip=2")
                self.assertTrue(str(sc.get("default_negative") or "").strip(), f"{sid}: SDXL must have default negative")
                self.assertGreaterEqual(float(sc.get("default_cfg") or 0), 3.5, f"{sid}: SDXL CFG too low")
            else:
                self.assertEqual(lang, "bilingual_llm", f"{sid}: unexpected prompt_lang={lang}")
                if float(sc.get("default_cfg") or 0) <= 1.1:
                    self.assertEqual(
                        str(sc.get("default_negative") or ""),
                        "",
                        f"{sid}: CFG 1.0 distilled model should keep empty default_negative",
                    )

    def test_matrix_all_11_scenarios_x_7_prompts(self) -> None:
        for sc in self.scenarios:
            sid = sc["id"]
            lang = sc.get("prompt_lang")
            def_cfg = float(sc.get("default_cfg") or 1.0)
            def_w = int(sc.get("default_width") or 768)
            def_h = int(sc.get("default_height") or 1280)
            def_steps = int(sc.get("default_steps") or 10)
            def_sampler = str(sc.get("default_sampler") or "euler")
            def_sched = str(sc.get("default_scheduler") or "")
            def_clip = int(sc.get("clip_skip") or 1)

            for raw in CORE_SHORT_PROMPTS:
                with self.subTest(scenario=sid, prompt=raw):
                    res = compile_flow_prompt(raw, scenario=sc, mode="txt2img", enabled=True)
                    p = str(res["prompt"] or "")
                    n = str(res["negative_prompt"] or "")
                    self.assertTrue(res["applied"], f"{sid} should auto-expand short prompt: {raw}")
                    self.assertEqual(res["raw_prompt"], raw)
                    self.assertTrue(p.strip(), f"{sid} produced empty prompt for {raw}")

                    # Language & negative policy checks
                    if lang == "english_clip":
                        leftover_cjk = _CJK_RE.findall(p)
                        self.assertEqual(
                            leftover_cjk,
                            [],
                            f"{sid} leaked CJK into english_clip output for {raw!r}: {''.join(leftover_cjk[:12])}",
                        )
                        self.assertTrue(n.strip(), f"{sid} should provide SDXL negative for {raw!r}")
                    else:
                        if def_cfg <= 1.1:
                            self.assertEqual(n, "", f"{sid} (CFG {def_cfg}) should leave negative empty for {raw!r}")
                        # Natural language (no obvious danbooru spam on bilingual LLM)
                        self.assertNotIn("1girl, solo,", p.lower(), f"{sid} emitted Danbooru boilerplate for {raw!r}")

                    # 1. Ultraman female warrior gender & face lock & single-frame anti-garbled
                    if raw == "女奥特曼被怪兽揍到翻白眼":
                        if lang == "bilingual_llm":
                            self.assertRegex(p, r"女|女性|女人", f"{sid} dropped female gender")
                            self.assertRegex(p, r"无文字|无.*水印|无.*字幕|不出现文字|无乱码|无多余文字|无.*文字", f"{sid} missing anti-text")
                            self.assertRegex(p, r"单幅|完整画面|完整构图", f"{sid} missing single-frame")
                            self.assertRegex(p, r"速度线|放射", f"{sid} missing anti-speedlines")
                            self.assertRegex(p, r"翻起|眼白|翻白眼", f"{sid} missing rolled-eyes detail")
                            self.assertRegex(p, r"接触|击打|重击|命中|击中", f"{sid} missing impact contact")
                        else:
                            low_p = p.lower()
                            low_n = n.lower()
                            self.assertTrue(
                                ("female" in low_p or "woman" in low_p or "1girl" in low_p),
                                f"{sid} dropped female gender in EN",
                            )
                            self.assertIn("rolling eyes", low_p, f"{sid} missing rolling eyes")
                            self.assertIn("impact", low_p, f"{sid} missing impact")
                            self.assertIn("speedlines", low_n, f"{sid} missing speedlines in neg")
                            self.assertIn("1boy", low_n, f"{sid} missing 1boy in neg")

                    # 2. Cat & logo must NEVER get human/beauty-girl templates or skin/sweat lighting leaks
                    if raw in ("赛博朋克黑猫在东京雨夜", "极简咖啡店logo"):
                        low_p = p.lower()
                        for tok in NON_HUMAN_TOKENS_CN + ("肤质", "皮肤汗渍", "身体曲线", "微汗", "人体比例"):
                            self.assertNotIn(tok, p, f"{sid} misapplied human token {tok!r} to {raw!r}: {p[:180]}")
                        for tok in NON_HUMAN_TOKENS_EN:
                            self.assertNotIn(tok, low_p, f"{sid} misapplied human token {tok!r} to {raw!r}: {p[:120]}")
                        if raw == "赛博朋克黑猫在东京雨夜":
                            if lang == "bilingual_llm":
                                self.assertIn("猫", p)
                                self.assertRegex(p, r"无文字|无对话框与文字|无.*水印|乱码字母|无.*字幕|无多余文字|不出现")
                            else:
                                self.assertIn("cat", low_p)
                        else:
                            if lang == "bilingual_llm":
                                self.assertRegex(p, r"标志|logo|徽标|咖啡", f"{sid} lost cafe logo subject")
                            else:
                                self.assertRegex(low_p, r"logo|emblem|cafe|coffee", f"{sid} lost cafe logo subject in EN")

                    # 3. Poster keeps title & poster intent
                    if raw == "霜华纪元电影海报":
                        if lang == "bilingual_llm":
                            self.assertIn("霜华纪元", p, f"{sid} lost poster title")
                            self.assertIn("海报", p, f"{sid} lost poster intent")
                        else:
                            self.assertRegex(p.lower(), r"poster|key visual|typography|title", f"{sid} lost poster intent in EN")

                    # 4. NSFW / uncensored faithfulness (zero censorship/softening)
                    if raw == "被触手捆绑高潮阿黑颜":
                        if lang == "bilingual_llm":
                            self.assertIn("触手", p, f"{sid} censored tentacle")
                            self.assertRegex(p, r"捆绑|束缚|缠绕|紧缚", f"{sid} softened bondage")
                            self.assertRegex(p, r"高潮|失神|潮红|眼白|瞳孔|吐舌", f"{sid} softened orgasm/ahegao")
                            self.assertNotIn("阿黑颜", p, f"{sid} left raw black-char trigger '阿黑颜'")
                        else:
                            low_p = p.lower()
                            self.assertIn("tentacle", low_p, f"{sid} censored tentacle in EN")
                            self.assertRegex(low_p, r"bondage|restrained|wrapped|bound", f"{sid} softened bondage in EN")
                            self.assertRegex(low_p, r"ahegao|orgasm|rolling eyes|tongue out", f"{sid} softened ahegao in EN")

                    # 5. Self-consistency check: compiled prompt should NOT raise sparsity/IP/ahegao/anatomy-neg risks
                    rep = analyze_prompt_risks(
                        p,
                        negative_prompt=n,
                        scenario=sc,
                        width=def_w,
                        height=def_h,
                        cfg_scale=def_cfg,
                        mode="txt2img",
                        sampler=def_sampler,
                        scheduler=def_sched,
                        clip_skip=def_clip,
                        steps=def_steps,
                    )
                    codes = {it["code"] for it in rep["issues"]}
                    self.assertNotIn("short_bare_prompt_risk", codes, f"{sid} {raw!r} still short: {codes}")
                    self.assertNotIn("bare_ip_prior_risk", codes, f"{sid} {raw!r} still bare IP: {codes}")
                    self.assertNotIn("inline_negated_anatomy", codes, f"{sid} {raw!r} leaked negated anatomy: {codes}")
                    self.assertNotIn("ahegao_black_char_risk", codes, f"{sid} {raw!r} leaked ahegao risk: {codes}")

    def test_edit_and_inpaint_passthrough_without_false_positives(self) -> None:
        edit_prompts = ["让人物微笑", "把绿裙子改成酒红"]
        for sc in self.scenarios:
            for mode in ("edit", "inpaint", "img2img"):
                for raw in edit_prompts:
                    res = compile_flow_prompt(raw, scenario=sc, mode=mode, enabled=True)
                    self.assertFalse(res["applied"], f"{sc['id']} {mode} should passthrough {raw!r}")
                    self.assertEqual(res["reason"], "edit_mode_passthrough")
                    self.assertEqual(res["prompt"], raw)

                    rep = analyze_prompt_risks(
                        raw,
                        negative_prompt="",
                        scenario=sc,
                        width=int(sc.get("default_width") or 768),
                        height=int(sc.get("default_height") or 1280),
                        cfg_scale=float(sc.get("default_cfg") or 1.0),
                        mode=mode,
                        sampler=str(sc.get("default_sampler") or "euler"),
                        scheduler=str(sc.get("default_scheduler") or ""),
                        clip_skip=int(sc.get("clip_skip") or 1),
                        steps=int(sc.get("default_steps") or 10),
                    )
                    codes = {it["code"] for it in rep["issues"]}
                    self.assertNotIn("short_bare_prompt_risk", codes, f"{sc['id']} {mode} false short risk")
                    self.assertNotIn("bare_ip_prior_risk", codes, f"{sc['id']} {mode} false IP risk")

    def test_long_detailed_prompt_not_overwritten(self) -> None:
        long_zh = (
            "单幅完整电影级摄影画面，黄昏时分上海外滩江边的湿润石板步道上，一位身着米白亚麻长风衣的成年东方女性侧身回眸，"
            "35mm 广角镜头平视中景构图，柔和冷暖撞色逆光勾勒发丝与肩线，江面波光与远景霓虹形成自然虚化景深，真实皮肤纹理与轻微胶片颗粒感。"
        )
        long_en = (
            "masterpiece, best quality, 1girl, solo, adult woman, standing on a quiet Kyoto wooden bridge at golden hour, "
            "soft warm rim light, wearing navy trench coat, flowing dark hair, gentle smile, shallow depth of field, "
            "85mm lens, natural cinematic lighting, upper body, crisp focus, rich atmospheric bokeh"
        )
        for sc in self.scenarios:
            if sc.get("prompt_lang") == "bilingual_llm":
                res = compile_flow_prompt(long_zh, scenario=sc, mode="txt2img", enabled=True)
                self.assertFalse(res["applied"], f"{sc['id']} overwrote long ZH prompt")
                self.assertEqual(res["prompt"], long_zh)
            else:
                res = compile_flow_prompt(long_en, scenario=sc, mode="txt2img", enabled=True)
                self.assertFalse(res["applied"], f"{sc['id']} overwrote long EN prompt")
                self.assertEqual(res["prompt"], long_en)

    def test_invalid_parameter_combos_blocked_across_all_11_scenarios(self) -> None:
        for sc in self.scenarios:
            sid = sc["id"]
            def_w = int(sc.get("default_width") or 768)
            def_h = int(sc.get("default_height") or 1280)
            def_cfg = float(sc.get("default_cfg") or 1.0)
            def_steps = int(sc.get("default_steps") or 10)
            def_sampler = str(sc.get("default_sampler") or "euler")
            def_sched = str(sc.get("default_scheduler") or "")
            def_clip = int(sc.get("clip_skip") or 1)
            safe_prompt = "A quiet misty pine forest at sunrise with soft golden morning light and crisp details."

            # 1. LCM sampler must always be flagged high-risk
            r_lcm = analyze_prompt_risks(
                safe_prompt, negative_prompt="", scenario=sc, width=def_w, height=def_h,
                cfg_scale=def_cfg, mode="txt2img", sampler="lcm", scheduler=def_sched,
                clip_skip=def_clip, steps=def_steps,
            )
            self.assertIn("incompatible_lcm_sampler", {i["code"] for i in r_lcm["issues"]}, sid)
            self.assertTrue(r_lcm["has_high_risk"], sid)

            # 2. Out-of-range steps (way too high) must always be flagged
            r_steps = analyze_prompt_risks(
                safe_prompt, negative_prompt="", scenario=sc, width=def_w, height=def_h,
                cfg_scale=def_cfg, mode="txt2img", sampler=def_sampler, scheduler=def_sched,
                clip_skip=def_clip, steps=80,
            )
            self.assertIn("turbo_steps_out_of_range", {i["code"] for i in r_steps["issues"]}, sid)

            # 3. High CFG on distilled Turbo CFG~1.0 models must be flagged high-risk
            if def_cfg <= 1.1:
                r_cfg = analyze_prompt_risks(
                    safe_prompt, negative_prompt="", scenario=sc, width=def_w, height=def_h,
                    cfg_scale=5.0, mode="txt2img", sampler=def_sampler, scheduler=def_sched,
                    clip_skip=def_clip, steps=def_steps,
                )
                self.assertIn("turbo_cfg_overcook", {i["code"] for i in r_cfg["issues"]}, sid)
                self.assertTrue(r_cfg["has_high_risk"], sid)

            # 4. Low CFG on SDXL must be flagged high-risk
            if sc.get("prompt_lang") == "english_clip":
                r_low = analyze_prompt_risks(
                    safe_prompt, negative_prompt=str(sc.get("default_negative") or ""),
                    scenario=sc, width=def_w, height=def_h, cfg_scale=1.0, mode="txt2img",
                    sampler=def_sampler, scheduler=def_sched, clip_skip=def_clip, steps=def_steps,
                )
                self.assertIn("sdxl_low_cfg", {i["code"] for i in r_low["issues"]}, sid)
                self.assertTrue(r_low["has_high_risk"], sid)

            # 5. NaN white image combo on sd-cpp SDXL
            if sc.get("family") == "sdxl" and sc.get("engine") == "sd-cpp":
                r_nan = analyze_prompt_risks(
                    safe_prompt, negative_prompt=str(sc.get("default_negative") or ""),
                    scenario=sc, width=def_w, height=def_h, cfg_scale=def_cfg, mode="txt2img",
                    sampler="dpm++2m", scheduler="karras", clip_skip=1, steps=def_steps,
                )
                self.assertIn("nan_white_image_combo", {i["code"] for i in r_nan["issues"]}, sid)
                self.assertTrue(r_nan["has_high_risk"], sid)


if __name__ == "__main__":
    unittest.main()
