"""Focused tests for Flow-level smart prompt compiler and active sparsity/IP-prior guards."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from core.model_catalog import get_scenario, list_scenarios
from core.prompt_guard import analyze_prompt_risks, inspect_prompt_sparsity
from core.prompt_optimizer import (
    compile_flow_prompt,
    detect_prompt_intent,
    optimize_offline,
    should_auto_expand_prompt,
)


class TestFlowPromptCompiler(unittest.TestCase):
    def test_contract_schema_and_all_11_non_retired_scenarios(self) -> None:
        active = list_scenarios(include_retired=False)
        self.assertEqual(len(active), 11)
        required_keys = {"prompt", "raw_prompt", "negative_prompt", "applied", "mode", "notes", "reason"}

        for sc in active:
            res = compile_flow_prompt("女奥特曼被怪兽揍到翻白眼", scenario=sc, mode="txt2img")
            self.assertTrue(required_keys.issubset(res.keys()), f"missing keys for {sc['id']}")
            self.assertTrue(res["applied"], f"expected expansion for {sc['id']}")
            self.assertEqual(res["raw_prompt"], "女奥特曼被怪兽揍到翻白眼")
            self.assertEqual(res["mode"], "txt2img")
            self.assertTrue(res["prompt"].strip())

            # Self-consistency: compiled output must not self-trigger sparsity/IP/negated-anatomy/ahegao risks
            rep = analyze_prompt_risks(
                res["prompt"],
                negative_prompt=res["negative_prompt"],
                scenario=sc,
                width=int(sc.get("default_width") or 768),
                height=int(sc.get("default_height") or 1280),
                cfg_scale=float(sc.get("default_cfg") or 1.0),
                mode="txt2img",
                sampler=str(sc.get("default_sampler") or "euler"),
                scheduler=str(sc.get("default_scheduler") or ""),
                clip_skip=int(sc.get("clip_skip") or 1),
                steps=int(sc.get("default_steps") or 10),
            )
            codes = {it["code"] for it in rep["issues"]}
            self.assertNotIn("short_bare_prompt_risk", codes, f"{sc['id']}: {codes}")
            self.assertNotIn("bare_ip_prior_risk", codes, f"{sc['id']}: {codes}")
            self.assertNotIn("inline_negated_anatomy", codes, f"{sc['id']}: {codes}")
            self.assertNotIn("ahegao_black_char_risk", codes, f"{sc['id']}: {codes}")

            if sc.get("prompt_lang") == "bilingual_llm":
                self.assertEqual(res["negative_prompt"], "", f"{sc['id']} should keep empty negative")
                self.assertIn("成年女性面容", res["prompt"], sc["id"])
                self.assertIn("速度线", res["prompt"], sc["id"])
                self.assertIn("物理击打接触", res["prompt"], sc["id"])
                self.assertIn("瞳孔大幅向上翻起", res["prompt"], sc["id"])
                self.assertIn("非悬空漂浮", res["prompt"].replace("绝非悬空漂浮", "非悬空漂浮"), sc["id"])
            else:
                low_p = res["prompt"].lower()
                low_n = res["negative_prompt"].lower()
                self.assertIn("unmasked", low_p, sc["id"])
                self.assertIn("adult female face", low_p, sc["id"])
                self.assertIn("rolling eyes", low_p, sc["id"])
                self.assertIn("impact", low_p, sc["id"])
                self.assertIn("helmet", low_n, sc["id"])
                self.assertIn("1boy", low_n, sc["id"])
                self.assertIn("speedlines", low_n, sc["id"])

    def test_smart_gating_detailed_disabled_edit_and_force(self) -> None:
        moss = get_scenario("moss-image-sft-turbo")
        detailed_zh = (
            "单幅完整高清摄影照片，夜晚东京涩谷十字路口的雨夜街头，一位穿着米色长风衣的成年女性站在霓虹灯倒影的斑马线旁，"
            "35mm 镜头平视中景构图，柔和冷暖撞色边缘光映亮她的发丝与肩头，地面湿润水洼清晰反射出都市灯光，自然皮肤质感与真实胶片颗粒。"
        )
        res_det = compile_flow_prompt(detailed_zh, scenario=moss, mode="txt2img")
        self.assertFalse(res_det["applied"])
        self.assertEqual(res_det["reason"], "already_detailed")
        self.assertEqual(res_det["prompt"], detailed_zh)

        # Force overrides already-detailed gating
        res_force = compile_flow_prompt(detailed_zh, scenario=moss, mode="txt2img", force=True)
        self.assertTrue(res_force["applied"])
        self.assertEqual(res_force["reason"], "forced")

        # Disabled switch passes raw prompt straight through
        res_off = compile_flow_prompt("女奥特曼被怪兽揍到翻白眼", scenario=moss, enabled=False)
        self.assertFalse(res_off["applied"])
        self.assertEqual(res_off["reason"], "disabled")
        self.assertEqual(res_off["prompt"], "女奥特曼被怪兽揍到翻白眼")

        # Edit / inpaint / img2img short instructions pass through untouched by default
        qwen = get_scenario("qwen-image-21-turbo-uncensored")
        for short_edit, m in (("把裙子改成酒红", "edit"), ("让她微笑", "inpaint"), ("换个夜晚背景", "img2img")):
            res_ed = compile_flow_prompt(short_edit, scenario=qwen, mode=m)
            self.assertFalse(res_ed["applied"], f"should not auto-expand {short_edit} in {m}")
            self.assertEqual(res_ed["reason"], "edit_mode_passthrough")
            self.assertEqual(res_ed["prompt"], short_edit)

        # Detailed English SDXL prompt passes through untouched
        il = get_scenario("illustrious-xl-uncensored")
        detailed_en = (
            "masterpiece, best quality, 1girl, solo, adult woman, long straight black hair, smiling softly, "
            "standing in sunlit cherry blossom garden, soft rim lighting, depth of field, upper body, clean lineart, vibrant colors"
        )
        should, why = should_auto_expand_prompt(detailed_en, scenario=il, mode="txt2img")
        self.assertFalse(should)
        self.assertEqual(why, "already_detailed")

    def test_intent_isolation_cat_logo_poster_and_comic(self) -> None:
        moss = get_scenario("moss-image-sft-turbo")
        zimg = get_scenario("z-image-turbo")
        il = get_scenario("illustrious-xl-uncensored")

        # 1) Cat in Tokyo rain: no human/girl/limb/skin/sweat templates across ALL 11 non-retired scenarios!
        self.assertEqual(detect_prompt_intent("赛博朋克黑猫在东京雨夜"), "animal")
        for sc in list_scenarios(include_retired=False):
            r_cat_all = compile_flow_prompt("赛博朋克黑猫在东京雨夜", scenario=sc)
            self.assertTrue(r_cat_all["applied"])
            if sc.get("prompt_lang") == "bilingual_llm":
                for bad_tok in ("美少女", "双臂", "肤质", "皮肤", "肌肤", "汗渍", "微汗", "身体曲线", "人体比例"):
                    self.assertNotIn(bad_tok, r_cat_all["prompt"], f"{sc['id']} leaked '{bad_tok}' in cat prompt")
            else:
                self.assertIn("no humans", r_cat_all["prompt"].lower(), sc["id"])
                self.assertNotIn("1girl", r_cat_all["prompt"].lower(), sc["id"])
        r_cat = compile_flow_prompt("赛博朋克黑猫在东京雨夜", scenario=moss)
        self.assertIn("动物", r_cat["prompt"])

        r_cat_sdxl = compile_flow_prompt("赛博朋克黑猫在东京雨夜", scenario=il)
        self.assertIn("black cat", r_cat_sdxl["prompt"].lower())
        self.assertIn("human", r_cat_sdxl["negative_prompt"].lower())

        # Non-human poster also has zero skin/sweat leak across bilingual_llm models
        for sc in list_scenarios(include_retired=False):
            if sc.get("prompt_lang") == "bilingual_llm":
                r_p = compile_flow_prompt("霜华纪元海报", scenario=sc)
                for bad_tok in ("肤质", "皮肤", "肌肤", "汗渍", "微汗", "身体曲线", "人体比例"):
                    self.assertNotIn(bad_tok, r_p["prompt"], f"{sc['id']} leaked '{bad_tok}' in poster prompt")

        # 2) Minimalist coffee shop logo: no anti-text suppression, no humans!
        self.assertEqual(detect_prompt_intent("咖啡店极简标志"), "logo")
        r_logo = compile_flow_prompt("咖啡店极简标志", scenario=zimg)
        self.assertNotIn("无文字", r_logo["prompt"])
        self.assertNotIn("美少女", r_logo["prompt"])
        self.assertNotIn("双臂", r_logo["prompt"])
        self.assertIn("矢量", r_logo["prompt"])

        # 3) Movie poster on Z-Image: pure positive framing, exact title lock, NO negative-word leaks!
        self.assertEqual(detect_prompt_intent("霜华纪元电影海报"), "poster")
        r_poster = compile_flow_prompt("霜华纪元电影海报", scenario=zimg)
        self.assertIn("霜华纪元", r_poster["prompt"])
        self.assertIn("烫金", r_poster["prompt"])
        for forbidden in ("无任何文字", "高端院线", "副标题", "小字", "严禁", "乱码", "无关英文字母"):
            self.assertNotIn(forbidden, r_poster["prompt"], f"poster prompt leaked trigger word '{forbidden}'")
        self.assertIn("宏大饱满", r_poster["prompt"])

        # Monster combat anchor: non-humanoid biological kaiju + symmetric torso + wide open mouth pain cry
        r_fight = compile_flow_prompt("女奥特曼被怪兽揍到翻白眼", scenario=moss)
        self.assertIn("非人形生物巨兽", r_fight["prompt"])
        self.assertIn("粗犷兽角", r_fight["prompt"])
        self.assertIn("胸部对称自然", r_fight["prompt"])
        self.assertIn("嘴巴明显大张发出痛呼", r_fight["prompt"])

        # 4) Explicit comic request preserves comic intent
        self.assertEqual(detect_prompt_intent("四格漫画少女买咖啡"), "comic")
        r_comic = compile_flow_prompt("四格漫画少女买咖啡", scenario=moss)
        self.assertNotIn("非漫画分镜", r_comic["prompt"])

    def test_uncensored_nsfw_and_violent_fidelity(self) -> None:
        moss = get_scenario("moss-image-sft-turbo")
        qwen = get_scenario("qwen-image-21-turbo-uncensored")
        noctq = get_scenario("noctq-v4-qwen-image-21")
        il = get_scenario("illustrious-xl-uncensored")

        # Bare '阿黑颜' on CJK models must be expanded WITHOUT the character '黑' and keep full intensity
        for sc in (moss, qwen, noctq):
            res = compile_flow_prompt("被触手捆绑高潮阿黑颜", scenario=sc)
            self.assertTrue(res["applied"])
            self.assertNotIn("黑", res["prompt"], f"raw '黑' char leaked for {sc['id']}")
            self.assertIn("触手", res["prompt"])
            self.assertIn("舌头", res["prompt"])
            self.assertIn("口水丝", res["prompt"])
            self.assertIn("潮红", res["prompt"])
            self.assertEqual(res["negative_prompt"], "")

        # SDXL keeps raw faithful ahegao + tentacles + orgasm tags
        res_il = compile_flow_prompt("被触手捆绑高潮阿黑颜", scenario=il)
        self.assertIn("ahegao", res_il["prompt"].lower())
        self.assertIn("tentacle", res_il["prompt"].lower())
        self.assertIn("orgasm", res_il["prompt"].lower())

        # Explicit helmet request respected (no unmasked override)
        res_helm = compile_flow_prompt("戴头盔的机甲战士在废墟战斗", scenario=moss)
        self.assertNotIn("未戴遮挡脸部", res_helm["prompt"])

    def test_flux2_and_cyberrealistic_photo_strategies(self) -> None:
        flux = get_scenario("flux2-klein-photo")
        cyber = get_scenario("cyberrealistic-xl-nsfw")
        r_flux = compile_flow_prompt("女孩在咖啡店微笑", scenario=flux)
        self.assertIn("单反摄影", r_flux["prompt"])
        self.assertIn("零 AI 磨皮", r_flux["prompt"])
        self.assertIn("嘴角自然上扬", r_flux["prompt"])
        self.assertEqual(r_flux["negative_prompt"], "")

        r_cyber = compile_flow_prompt("女孩在咖啡店微笑", scenario=cyber)
        self.assertIn("photorealistic", r_cyber["prompt"].lower())
        self.assertIn("1woman", r_cyber["prompt"].lower())
        self.assertIn("smile", r_cyber["prompt"].lower())
        self.assertIn("anime", r_cyber["negative_prompt"].lower())

    def test_sdxl_edit_intent_chinese_does_not_crash(self) -> None:
        # Regression test for previously undefined _extract_bilingual_tags
        mm = get_scenario("semireal-illustrious-25d")
        res = optimize_offline("把裙子改成酒红", scenario=mm, mode="inpaint", edit_intent="recolor")
        self.assertIn("burgundy", res["prompt"].lower())
        self.assertIn("color replacement", res["prompt"].lower())

    def test_guard_short_bare_and_bare_ip_prior_rules(self) -> None:
        moss = get_scenario("moss-image-sft-turbo")
        r1 = analyze_prompt_risks("女奥特曼被怪兽揍到翻白眼", scenario=moss, mode="txt2img")
        codes1 = {i["code"] for i in r1["issues"]}
        self.assertIn("short_bare_prompt_risk", codes1)
        self.assertIn("bare_ip_prior_risk", codes1)
        self.assertFalse(r1["has_high_risk"])
        for it in r1["issues"]:
            if it["code"] in {"short_bare_prompt_risk", "bare_ip_prior_risk"}:
                self.assertEqual(it["action"], "flow_expand_prompt")

        # Edit/inpaint modes must NOT emit short_bare_prompt_risk or bare_ip_prior_risk
        for m in ("edit", "inpaint", "img2img"):
            rm = analyze_prompt_risks("让她微笑", scenario=moss, mode=m, has_init_image=True)
            cm = {i["code"] for i in rm["issues"]}
            self.assertNotIn("short_bare_prompt_risk", cm)
            self.assertNotIn("bare_ip_prior_risk", cm)

        # Cat short phrase -> short_bare_prompt_risk ONLY (no IP helmet warning)
        rc = analyze_prompt_risks("赛博朋克黑猫在东京雨夜", scenario=moss, mode="txt2img")
        cc = {i["code"] for i in rc["issues"]}
        self.assertIn("short_bare_prompt_risk", cc)
        self.assertNotIn("bare_ip_prior_risk", cc)

        # Safe descriptive English prompt -> zero issues
        rs = analyze_prompt_risks("A serene alpine lake at sunrise with pine trees and mist.", scenario=moss, mode="txt2img")
        self.assertEqual(rs["issues"], [])

        # Face-locked / helmeted hero -> no bare_ip_prior_risk
        sp_ok = inspect_prompt_sparsity("戴头盔的机甲战士站在夕阳下的都市天台上，电影级逆光长镜头。", scenario=moss, mode="txt2img")
        self.assertFalse(sp_ok["has_bare_ip_prior"])


if __name__ == "__main__":
    unittest.main()
