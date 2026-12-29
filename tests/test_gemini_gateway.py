from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
_SRC = _ROOT / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from core.gemini_gateway import (
    DEFAULT_GEMINI_MODEL,
    DEFAULT_OFFICIAL_UPSTREAM,
    GeminiGateway,
    NSFW_INJECTION_TEMPLATE,
    classify_429_error,
    redact_secret_text,
)
from core.prompt_optimizer import compile_flow_prompt, optimize_prompt


class TestGeminiGateway(unittest.TestCase):
    def test_defaults_and_redaction(self) -> None:
        self.assertEqual(DEFAULT_OFFICIAL_UPSTREAM, "https://generativelanguage.googleapis.com")
        self.assertEqual(DEFAULT_GEMINI_MODEL, "gemini-3.5-flash-lite")
        self.assertNotIn("192.168.", DEFAULT_OFFICIAL_UPSTREAM)
        red = redact_secret_text("bad key AIzaSySecretValue1234567890 in url ?key=abc999")
        self.assertNotIn("SecretValue", red)
        self.assertNotIn("abc999", red)

    def test_classify_429(self) -> None:
        kind, cd = classify_429_error('{"error":{"message":"Quota limit: 0"}}')
        self.assertEqual(kind, "limit_zero")
        self.assertGreaterEqual(cd, 3600)

        kind, cd = classify_429_error(
            '{"error":{"details":[{"@type":"type.googleapis.com/google.rpc.QuotaFailure","violations":[{"quotaId":"GenerateRequestsPerDayPerProjectPerModel-FreeTier","quotaValue":"20"}]}]}}'
        )
        self.assertEqual(kind, "daily")
        self.assertGreaterEqual(cd, 300)

        kind, cd = classify_429_error(
            '{"error":{"details":[{"@type":"type.googleapis.com/google.rpc.RetryInfo","retryDelay":"17s"}]}}'
        )
        self.assertEqual(kind, "minute")
        self.assertEqual(cd, 17.0)

    def test_key_rotation_on_429_prompt_injection_and_no_leak(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            seen_reqs: list[dict] = []

            def fake_opener(req, timeout_sec):
                payload = json.loads(req.data.decode("utf-8"))
                key = req.get_header("X-goog-api-key")
                seen_reqs.append({"url": req.full_url, "key": key, "payload": payload})
                if len(seen_reqs) == 1:
                    return 429, '{"error":{"details":[{"@type":"type.googleapis.com/google.rpc.RetryInfo","retryDelay":"30s"}]}}'
                return 200, json.dumps({
                    "candidates": [{
                        "finishReason": "STOP",
                        "content": {
                            "parts": [{
                                "text": '{"prompt":"单幅高清夜景插画","negative_prompt":"","notes":"ok"}'
                            }]
                        },
                    }]
                }, ensure_ascii=False)

            gw = GeminiGateway(data_dir=Path(td), http_opener=fake_opener)
            k1 = gw.add_key("AIzaTestKeyOne1111111", label="proj-a")
            k2 = gw.add_key("AIzaTestKeyTwo2222222", label="proj-b")
            self.assertNotIn("One1111111", k1["masked"])
            self.assertNotIn("Two2222222", k2["masked"])

            gw.injector.save_all({
                "*": {"enabled": True, "mode": "prepend", "content": NSFW_INJECTION_TEMPLATE},
            })
            prev = gw.injector.preview("gemini-3.5-flash-lite", sample_system="SYS_BASE")
            self.assertEqual(prev["matched_rule"], "*")
            self.assertTrue(prev["after_system"].startswith(NSFW_INJECTION_TEMPLATE))
            self.assertIn("SYS_BASE", prev["after_system"])

            res = gw.generate_content(
                [{"role": "system", "content": "SYS_BASE"}, {"role": "user", "content": "雨夜少女"}],
                safety_mode="uncensored",
            )
            self.assertEqual(len(seen_reqs), 2)
            self.assertNotEqual(seen_reqs[0]["key"], seen_reqs[1]["key"])
            self.assertEqual(res["model"], "gemini-3.5-flash-lite")
            self.assertEqual(res["injected_rule"], "*")
            self.assertIn("/models/gemini-3.5-flash-lite:generateContent", seen_reqs[1]["url"])
            self.assertEqual(seen_reqs[1]["payload"]["safetySettings"][0]["threshold"], "BLOCK_NONE")
            self.assertIn(NSFW_INJECTION_TEMPLATE, seen_reqs[1]["payload"]["systemInstruction"]["parts"][0]["text"])

            # Verify cooling slot tracked for the 429 key only
            st = gw.get_public_status()
            self.assertEqual(st["cooling_slots"], 1)
            self.assertNotIn("AIzaTestKeyOne1111111", json.dumps(st))
            self.assertNotIn("AIzaTestKeyTwo2222222", json.dumps(st))

    def test_prompt_optimizer_routes_through_gateway_and_list_models_orders_35_first(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            def fake_opener(req, timeout_sec):
                if req.get_method() == "GET":
                    return 200, json.dumps({
                        "models": [
                            {"name": "models/gemini-2.5-flash", "supportedGenerationMethods": ["generateContent"]},
                            {"name": "models/gemini-3.5-flash-lite", "supportedGenerationMethods": ["generateContent"]},
                            {"name": "models/text-embedding-004", "supportedGenerationMethods": ["embedContent"]},
                        ]
                    })
                return 200, json.dumps({
                    "candidates": [{
                        "finishReason": "STOP",
                        "content": {"parts": [{"text": '{"prompt":"网关优化结果","negative_prompt":"","notes":"gw"}'}]},
                    }]
                }, ensure_ascii=False)

            gw = GeminiGateway(data_dir=Path(td), http_opener=fake_opener)
            gw.add_key("pk-proxy-test-999999", label="nas-proxy")
            models_res = gw.list_models()
            self.assertTrue(models_res["ok"])
            self.assertEqual(models_res["models"][0], "gemini-3.5-flash-lite")

            sc = {"id": "moss-image-sft-turbo", "title": "MOSS-Image Turbo", "family": "moss", "prompt_lang": "bilingual_llm"}
            opt = optimize_prompt(
                "白发少女",
                scenario=sc,
                gateway_call_fn=gw.generate_content,
                gateway_model=gw.default_model,
            )
            self.assertEqual(opt["engine"], "llm_gemini_gateway")
            self.assertEqual(opt["prompt"], "网关优化结果")

            flow = compile_flow_prompt(
                "白发少女",
                scenario=sc,
                llm_source="gemini_gateway",
                gateway_call_fn=gw.generate_content,
                gateway_model=gw.default_model,
            )
            self.assertEqual(flow["engine"], "flow_llm_gemini_gateway")
            self.assertTrue(flow["llm_used"])


if __name__ == "__main__":
    unittest.main()
