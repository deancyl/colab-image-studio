from __future__ import annotations

import io
import json
import sys
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

_ROOT = Path(__file__).resolve().parents[1]
_SRC = _ROOT / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from core.prompt_optimizer import (
    _build_gemini_safety_settings,
    _extract_gemini_text,
    _is_gemini_native_endpoint,
    _normalize_gemini_base,
    _normalize_openai_endpoint,
    optimize_prompt,
    optimize_with_llm,
    test_llm_connection,
)


class _FakeHttpResp:
    def __init__(self, payload: dict) -> None:
        self._bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")

    def read(self) -> bytes:
        return self._bytes

    def __enter__(self) -> "_FakeHttpResp":
        return self

    def __exit__(self, *args) -> None:
        return None


class TestGeminiAiStudioPrompt(unittest.TestCase):
    def test_endpoint_detection_and_normalization(self) -> None:
        # Official Google AI Studio native vs OpenAI-compat
        self.assertTrue(_is_gemini_native_endpoint("https://generativelanguage.googleapis.com/v1beta"))
        self.assertTrue(_is_gemini_native_endpoint("https://generativelanguage.googleapis.com"))
        self.assertFalse(_is_gemini_native_endpoint("https://generativelanguage.googleapis.com/v1beta/openai"))
        # Self-hosted gemini-api-proxy
        self.assertTrue(_is_gemini_native_endpoint("http://example-nas:8790/v1beta"))
        self.assertTrue(_is_gemini_native_endpoint("http://example-nas:8790", protocol="gemini"))
        self.assertFalse(_is_gemini_native_endpoint("http://example-nas:8790/v1beta/openai", protocol="auto"))
        self.assertFalse(_is_gemini_native_endpoint("https://generativelanguage.googleapis.com/v1beta", protocol="openai"))

        # OpenAI /v1beta/openai must NOT get mangled into /v1beta/openai/v1/...
        self.assertEqual(
            _normalize_openai_endpoint("https://generativelanguage.googleapis.com/v1beta/openai", "/chat/completions"),
            "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
        )
        self.assertEqual(
            _normalize_openai_endpoint("http://example-nas:8790/v1beta/openai/", "/models"),
            "http://example-nas:8790/v1beta/openai/models",
        )
        self.assertEqual(
            _normalize_gemini_base("https://generativelanguage.googleapis.com/v1beta/models"),
            "https://generativelanguage.googleapis.com",
        )
        self.assertEqual(
            _normalize_gemini_base("http://example-nas:8790/v1beta/"),
            "http://example-nas:8790",
        )

    def test_safety_settings_and_thought_filtering(self) -> None:
        nsfw = _build_gemini_safety_settings("uncensored")
        self.assertEqual(len(nsfw), 5)
        self.assertTrue(all(item["threshold"] == "BLOCK_NONE" for item in nsfw))
        self.assertEqual(_build_gemini_safety_settings("sfw"), [])

        txt = _extract_gemini_text({
            "candidates": [{
                "finishReason": "STOP",
                "content": {
                    "parts": [
                        {"text": "internal reasoning", "thought": True},
                        {"text": '{"prompt": "单幅高清夜景", "negative_prompt": "", "notes": "ok"}'},
                    ]
                },
            }]
        })
        self.assertIn("单幅高清夜景", txt)
        self.assertNotIn("internal reasoning", txt)

        with self.assertRaises(RuntimeError):
            _extract_gemini_text({"promptFeedback": {"blockReason": "SAFETY"}})
        with self.assertRaises(RuntimeError):
            _extract_gemini_text({"candidates": [{"finishReason": "PROHIBITED_CONTENT", "content": {"parts": []}}]})

    def test_optimize_with_gemini_sends_block_none_and_x_goog_key(self) -> None:
        captured: dict = {}

        def fake_post(endpoint: str, payload: dict, headers: dict, timeout_sec: float) -> dict:
            captured["endpoint"] = endpoint
            captured["payload"] = payload
            captured["headers"] = headers
            return {
                "candidates": [{
                    "finishReason": "STOP",
                    "content": {
                        "parts": [{
                            "text": json.dumps({
                                "prompt": "单幅完整高清插画，银白长发少女站在雨夜霓虹天台",
                                "negative_prompt": "",
                                "notes": "已由 Gemini 优化",
                            }, ensure_ascii=False)
                        }]
                    },
                }]
            }

        sc = {"id": "moss-image-sft-turbo", "title": "MOSS-Image Turbo", "family": "moss", "prompt_lang": "bilingual_llm"}
        with mock.patch("core.prompt_optimizer._post_openai_chat", side_effect=fake_post):
            res = optimize_with_llm(
                "白发少女雨夜",
                scenario=sc,
                llm_cfg={
                    "enabled": True,
                    "protocol": "gemini",
                    "base_url": "http://example-nas:8790/v1beta",
                    "api_key": "pk-test-secret-1234",
                    "model": "models/gemini-2.5-flash",
                },
                safety_mode="uncensored",
            )

        self.assertEqual(res["engine"], "llm_gemini")
        self.assertEqual(res["model"], "gemini-2.5-flash")
        self.assertEqual(captured["endpoint"], "http://example-nas:8790/v1beta/models/gemini-2.5-flash:generateContent")
        self.assertEqual(captured["headers"]["x-goog-api-key"], "pk-test-secret-1234")
        self.assertEqual(len(captured["payload"]["safetySettings"]), 5)
        self.assertEqual(captured["payload"]["safetySettings"][0]["threshold"], "BLOCK_NONE")
        self.assertEqual(res["prompt"], "单幅完整高清插画，银白长发少女站在雨夜霓虹天台")

    def test_gemini_400_retries_without_civic_and_response_mime_type(self) -> None:
        calls: list[dict] = []

        def fake_post(endpoint: str, payload: dict, headers: dict, timeout_sec: float) -> dict:
            calls.append(payload)
            if len(calls) == 1:
                raise urllib.error.HTTPError(endpoint, 400, "Bad Request", {}, io.BytesIO(b"{}"))
            return {
                "candidates": [{
                    "finishReason": "STOP",
                    "content": {"parts": [{"text": '{"prompt": "重绘成功", "negative_prompt": "", "notes": "retry"}'}]},
                }]
            }

        sc = {"id": "moss-image-sft-turbo", "title": "MOSS-Image Turbo", "family": "moss", "prompt_lang": "bilingual_llm"}
        with mock.patch("core.prompt_optimizer._post_openai_chat", side_effect=fake_post):
            res = optimize_with_llm(
                "测试重试",
                scenario=sc,
                llm_cfg={
                    "enabled": True,
                    "protocol": "auto",
                    "base_url": "https://generativelanguage.googleapis.com/v1beta",
                    "api_key": "AIzaTestKey",
                    "model": "gemini-3.1-flash-lite",
                },
            )
        self.assertEqual(len(calls), 2)
        self.assertNotIn("responseMimeType", calls[1]["generationConfig"])
        self.assertEqual(len(calls[1]["safetySettings"]), 4)
        self.assertEqual(res["prompt"], "重绘成功")

    def test_gemini_safety_block_falls_back_to_offline(self) -> None:
        def fake_post(endpoint: str, payload: dict, headers: dict, timeout_sec: float) -> dict:
            return {"promptFeedback": {"blockReason": "PROHIBITED_CONTENT"}}

        sc = {"id": "moss-image-sft-turbo", "title": "MOSS-Image Turbo", "family": "moss", "prompt_lang": "bilingual_llm"}
        with mock.patch("core.prompt_optimizer._post_openai_chat", side_effect=fake_post):
            res = optimize_prompt(
                "女奥特曼被怪兽击败",
                scenario=sc,
                llm_cfg={
                    "enabled": True,
                    "protocol": "gemini",
                    "base_url": "https://generativelanguage.googleapis.com/v1beta",
                    "api_key": "AIzaTestKey",
                    "model": "gemini-2.5-flash",
                },
            )
        self.assertEqual(res["engine"], "offline_fallback")
        self.assertIn("PROHIBITED_CONTENT", res["fallback_reason"])

    def test_test_llm_connection_uses_free_v1beta_models(self) -> None:
        captured: dict = {}

        def fake_urlopen(req, timeout=10.0):
            captured["url"] = req.full_url
            captured["key"] = req.get_header("X-goog-api-key")
            return _FakeHttpResp({
                "models": [
                    {"name": "models/gemini-2.5-flash", "supportedGenerationMethods": ["generateContent"]},
                    {"name": "models/text-embedding-004", "supportedGenerationMethods": ["embedContent"]},
                    {"name": "models/gemma-4-26b-a4b-it", "supportedGenerationMethods": ["generateContent"]},
                ]
            })

        with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
            res = test_llm_connection(
                "http://example-nas:8790/v1beta",
                "pk-test",
                protocol="auto",
            )
        self.assertTrue(res["ok"])
        self.assertEqual(res["protocol"], "gemini")
        self.assertEqual(captured["url"], "http://example-nas:8790/v1beta/models")
        self.assertEqual(captured["key"], "pk-test")
        self.assertEqual(res["models"], ["gemini-2.5-flash", "gemma-4-26b-a4b-it"])


if __name__ == "__main__":
    unittest.main()
