"""
Comprehensive automated tests for dynamic LLM model discovery, strict free-model
filtering, caching, API endpoints, RBAC credential resolution, and inference wiring.
"""
import json
from unittest.mock import MagicMock, patch

import requests
from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from task.models import UserProviderCredential
from task.services.model_discovery import (
    ModelDiscoveryService,
    prettify_model_name,
    verify_explicit_zero_pricing,
)
from task.services.model_provider import (
    AnthropicModelProvider,
    OpenAICompatibleModelProvider,
    get_model_provider_by_name,
)
from task.utils.encryption import encrypt_value
from workspace.models import Workspace, WorkspaceMembership


def _mock_response(status_code=200, json_data=None, text="", headers=None):
    resp = MagicMock()
    resp.status_code = status_code
    resp.headers = headers or {}
    resp.text = text
    if json_data is not None:
        resp.json.return_value = json_data
    else:
        resp.json.side_effect = ValueError("No JSON")
    return resp


class PricingVerificationUnitTests(TestCase):
    def test_verify_explicit_zero_pricing_accepts_all_zero(self):
        ok, reason = verify_explicit_zero_pricing({
            "prompt": "0",
            "completion": "0.0",
            "request": "0",
            "image": "0",
            "web_search": "0",
            "internal_reasoning": "0",
        })
        self.assertTrue(ok)
        self.assertIsNone(reason)

    def test_verify_explicit_zero_pricing_rejects_paid_and_negative_and_missing(self):
        cases = [
            None,
            {},
            {"prompt": "0"},  # missing completion
            {"prompt": "0.000001", "completion": "0"},  # paid prompt
            {"prompt": "0", "completion": "0.000002"},  # paid completion
            {"prompt": "-1", "completion": "-1"},  # OpenRouter dynamic router sentinel
            {"prompt": "0", "completion": "0", "request": "0.01"},  # per-request charge
            {"prompt": "0", "completion": "0", "image": "0.005"},  # image fee
            {"prompt": "0", "completion": "0", "web_search": "0.02"},  # search fee
            {"prompt": "NaN", "completion": "0"},
            {"prompt": True, "completion": "0"},
        ]
        for pricing in cases:
            ok, reason = verify_explicit_zero_pricing(pricing)
            self.assertFalse(ok, f"Expected pricing={pricing!r} to be rejected")
            self.assertIsNotNone(reason)

    def test_prettify_model_name_formats_human_readable_labels(self):
        self.assertEqual(
            prettify_model_name("meta/llama-3.3-70b-instruct"),
            "Meta: Llama 3.3 70B Instruct",
        )
        self.assertEqual(
            prettify_model_name("deepseek-ai/deepseek-r1:free"),
            "DeepSeek: Deepseek R1 (Free)",
        )
        self.assertEqual(
            prettify_model_name("llama-3.3-70b-versatile"),
            "Llama 3.3 70B Versatile",
        )


class ModelDiscoveryServiceTests(TestCase):
    def setUp(self):
        cache.clear()

    def tearDown(self):
        cache.clear()

    # --- OpenRouter ---
    @patch("task.services.model_discovery.requests.get")
    def test_openrouter_filters_strictly_to_verified_zero_pricing_models(self, mock_get):
        mock_get.return_value = _mock_response(200, {
            "data": [
                {
                    "id": "meta-llama/llama-4-scout:free",
                    "name": "Meta: Llama 4 Scout (free)",
                    "context_length": 131072,
                    "created": 1760000000,
                    "architecture": {"modality": "text+image->text", "output_modalities": ["text"]},
                    "pricing": {"prompt": "0", "completion": "0", "request": "0", "image": "0"},
                },
                {
                    "id": "openrouter/free",
                    "name": "Free Models Router",
                    "context_length": 200000,
                    "created": 1759000000,
                    "architecture": {"modality": "text->text"},
                    "pricing": {"prompt": "0", "completion": "0", "request": "0"},
                },
                {
                    "id": "openai/gpt-4o",
                    "name": "OpenAI: GPT-4o",
                    "context_length": 128000,
                    "pricing": {"prompt": "0.0000025", "completion": "0.00001"},
                },
                {
                    "id": "openrouter/auto",
                    "name": "Auto Router",
                    "pricing": {"prompt": "-1", "completion": "-1"},
                },
                {
                    "id": "vendor/hidden-request-fee:free",
                    "name": "Hidden Fee Model",
                    "pricing": {"prompt": "0", "completion": "0", "request": "0.005"},
                },
                {
                    "id": "vendor/trial-promo-model",
                    "name": "Trial Promo Model",
                    "is_trial": True,
                    "pricing": {"prompt": "0", "completion": "0"},
                },
                {
                    "id": "vendor/image-only:free",
                    "name": "Image Only",
                    "architecture": {"output_modalities": ["image"]},
                    "pricing": {"prompt": "0", "completion": "0"},
                },
                {
                    "id": "vendor/no-pricing",
                    "name": "Missing Pricing",
                },
            ]
        })

        result = ModelDiscoveryService.discover_models("openrouter", api_key=None)
        self.assertEqual(result["status"], "ok")
        self.assertTrue(result["free_models_only"])
        self.assertEqual(result["model_ids"], ["meta-llama/llama-4-scout:free", "openrouter/free"])
        self.assertEqual(result["filtered_out_count"], 6)
        self.assertEqual(result["total_discovered"], 8)
        self.assertEqual(result["models"][0]["display_name"], "Meta: Llama 4 Scout (free)")
        self.assertEqual(result["models"][0]["free_verification"], "explicit_zero_pricing")
        self.assertTrue(all(m["is_free"] is True for m in result["models"]))
        # Paid/dynamic router models must never appear
        for forbidden in ("openai/gpt-4o", "openrouter/auto", "vendor/hidden-request-fee:free", "vendor/trial-promo-model"):
            self.assertNotIn(forbidden, result["model_ids"])

    # --- Google AI Studio / Gemini ---
    def test_gemini_requires_api_key_without_hardcoded_fallback(self):
        result = ModelDiscoveryService.discover_models("gemini", api_key=None)
        self.assertEqual(result["status"], "api_key_required")
        self.assertEqual(result["models"], [])
        self.assertEqual(result["model_ids"], [])

    @patch("task.services.model_discovery.requests.get")
    def test_gemini_discovers_paginated_free_tier_models_and_excludes_paid_and_media(self, mock_get):
        page1 = _mock_response(200, {
            "models": [
                {
                    "name": "models/gemini-3.8-flash",
                    "displayName": "Gemini 3.8 Flash",
                    "description": "Fast next-gen Gemini Flash model",
                    "inputTokenLimit": 1048576,
                    "outputTokenLimit": 65536,
                    "supportedGenerationMethods": ["generateContent", "countTokens"],
                },
                {
                    "name": "models/gemini-2.5-flash-lite",
                    "displayName": "Gemini 2.5 Flash-Lite",
                    "inputTokenLimit": 1048576,
                    "outputTokenLimit": 65536,
                    "supportedGenerationMethods": ["generateContent"],
                },
                {
                    "name": "models/gemini-3.1-pro-preview",
                    "displayName": "Gemini 3.1 Pro Preview",
                    "supportedGenerationMethods": ["generateContent"],
                },
                {
                    "name": "models/gemini-4-neon",
                    "displayName": "Gemini 4 Neon",
                    "supportedGenerationMethods": ["generateContent"],
                },
                {
                    "name": "models/gemini-1.5-flash",
                    "displayName": "Gemini 1.5 Flash",
                    "supportedGenerationMethods": ["generateContent"],
                },
                {
                    "name": "models/text-embedding-004",
                    "displayName": "Text Embedding 004",
                    "supportedGenerationMethods": ["embedContent"],
                },
                {
                    "name": "models/gemini-2.5-flash-image",
                    "displayName": "Gemini 2.5 Flash Image",
                    "supportedGenerationMethods": ["generateContent"],
                },
                {
                    "name": "models/gemini-2.5-flash-tts",
                    "displayName": "Gemini 2.5 Flash TTS",
                    "supportedGenerationMethods": ["generateContent"],
                },
            ],
            "nextPageToken": "page-2-token",
        })
        page2 = _mock_response(200, {
            "models": [
                {
                    "name": "models/gemma-3-27b-it",
                    "displayName": "Gemma 3 27B IT",
                    "inputTokenLimit": 131072,
                    "outputTokenLimit": 8192,
                    "supportedGenerationMethods": ["generateContent"],
                },
                {
                    "name": "models/gemini-2.0-flash-deprecated",
                    "displayName": "Deprecated Flash",
                    "description": "This model is deprecated.",
                    "supportedGenerationMethods": ["generateContent"],
                },
            ]
        })
        mock_get.side_effect = [page1, page2]

        result = ModelDiscoveryService.discover_models("gemini", api_key="secret-gemini-key")
        self.assertEqual(result["status"], "ok")
        self.assertEqual(mock_get.call_count, 2)
        # Key sent in header, never in URL
        first_call_headers = mock_get.call_args_list[0][1]["headers"]
        self.assertEqual(first_call_headers["x-goog-api-key"], "secret-gemini-key")
        self.assertNotIn("secret-gemini-key", mock_get.call_args_list[0][0])

        self.assertEqual(
            result["model_ids"],
            ["gemini-3.8-flash", "gemini-2.5-flash-lite", "gemma-3-27b-it"],
        )
        self.assertEqual(result["models"][0]["display_name"], "Gemini 3.8 Flash")
        self.assertEqual(result["models"][0]["context_length"], 1048576)
        self.assertEqual(result["filtered_out_count"], 7)

    # --- Groq ---
    @patch("task.services.model_discovery.requests.get")
    def test_groq_discovers_active_free_chat_models_and_excludes_audio_guards_inactive(self, mock_get):
        mock_get.return_value = _mock_response(200, {
            "data": [
                {
                    "id": "openai/gpt-oss-120b",
                    "owned_by": "openai",
                    "active": True,
                    "context_window": 131072,
                    "created": 1760000000,
                },
                {
                    "id": "llama-3.3-70b-versatile",
                    "owned_by": "Meta",
                    "active": True,
                    "context_window": 131072,
                    "created": 1750000000,
                },
                {
                    "id": "whisper-large-v3",
                    "owned_by": "OpenAI",
                    "active": True,
                },
                {
                    "id": "meta-llama/llama-guard-4-12b",
                    "owned_by": "Meta",
                    "active": True,
                },
                {
                    "id": "mixtral-8x7b-32768",
                    "owned_by": "Mistral AI",
                    "active": False,
                },
                {
                    "id": "playai-tts",
                    "owned_by": "PlayAI",
                    "active": True,
                },
                {
                    "id": "enterprise-only-model",
                    "owned_by": "Groq",
                    "active": True,
                    "tier": "paid",
                },
            ]
        })

        result = ModelDiscoveryService.discover_models("groq", api_key="gsk_test_key")
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["model_ids"], ["openai/gpt-oss-120b", "llama-3.3-70b-versatile"])
        self.assertEqual(result["filtered_out_count"], 5)
        self.assertEqual(result["models"][0]["display_name"], "OpenAI: GPT OSS 120B")

    # --- NVIDIA NIM ---
    @patch("task.services.model_discovery.requests.get")
    def test_nvidia_nim_discovers_latest_chat_models_and_excludes_non_chat_microservices(self, mock_get):
        mock_get.return_value = _mock_response(200, {
            "data": [
                {"id": "deepseek-ai/deepseek-r1", "owned_by": "deepseek-ai", "created": 1760000000},
                {"id": "meta/llama-4-maverick-17b-128e-instruct", "owned_by": "meta", "created": 1759000000},
                {"id": "nvidia/nv-embedqa-e5-v5", "owned_by": "nvidia"},
                {"id": "nvidia/nv-rerankqa-mistral-4b-v3", "owned_by": "nvidia"},
                {"id": "nvidia/nemotron-4-340b-reward", "owned_by": "nvidia"},
                {"id": "stabilityai/stable-diffusion-3-medium", "owned_by": "stabilityai"},
                {"id": "arc/evo2-40b", "owned_by": "arc"},
                {"id": "nvidia/parakeet-ctc-1.1b-asr", "owned_by": "nvidia"},
            ]
        })

        result = ModelDiscoveryService.discover_models("nvidia_nim", api_key="nvapi-secret")
        self.assertEqual(result["status"], "ok")
        self.assertEqual(
            result["model_ids"],
            ["deepseek-ai/deepseek-r1", "meta/llama-4-maverick-17b-128e-instruct"],
        )
        self.assertEqual(result["models"][0]["display_name"], "DeepSeek: Deepseek R1")
        self.assertEqual(result["filtered_out_count"], 6)

    @override_settings(NVIDIA_NIM_BASE_URL="https://custom-paid-proxy.example.com/v1")
    @patch("task.services.model_discovery.requests.get")
    def test_nvidia_nim_refuses_unverified_custom_remote_host_without_zero_pricing(self, mock_get):
        mock_get.return_value = _mock_response(200, {
            "data": [{"id": "meta/llama-3.3-70b-instruct", "owned_by": "meta"}]
        })
        result = ModelDiscoveryService.discover_models("nvidia_nim", api_key="nvapi-key")
        self.assertEqual(result["status"], "no_free_models")
        self.assertEqual(result["models"], [])
        self.assertEqual(result["filtered_out_count"], 1)

    # --- OpenAI & Anthropic (Paid-Only Providers) ---
    def test_openai_and_anthropic_return_zero_free_models_without_key(self):
        for prov in ("openai", "anthropic"):
            res = ModelDiscoveryService.discover_models(prov, api_key=None)
            self.assertEqual(res["status"], "no_free_models")
            self.assertEqual(res["models"], [])
            self.assertIn("permanently free", res["message"].lower())

    @patch("task.services.model_discovery.requests.get")
    def test_openai_and_anthropic_exclude_all_paid_models_even_with_valid_key(self, mock_get):
        mock_get.return_value = _mock_response(200, {
            "data": [
                {"id": "gpt-4o", "owned_by": "openai"},
                {"id": "gpt-4o-mini", "owned_by": "openai"},
                {"id": "o3-mini", "owned_by": "openai", "is_trial": True, "pricing": {"prompt": "0", "completion": "0"}},
            ]
        })
        res_openai = ModelDiscoveryService.discover_models("openai", api_key="sk-test-openai")
        self.assertEqual(res_openai["status"], "no_free_models")
        self.assertEqual(res_openai["models"], [])
        self.assertEqual(res_openai["filtered_out_count"], 3)

        mock_get.return_value = _mock_response(200, {
            "data": [
                {"id": "claude-sonnet-4-5", "display_name": "Claude Sonnet 4.5"},
                {"id": "claude-haiku-4-5", "display_name": "Claude Haiku 4.5"},
            ]
        })
        res_anthropic = ModelDiscoveryService.discover_models("anthropic", api_key="sk-ant-test")
        self.assertEqual(res_anthropic["status"], "no_free_models")
        self.assertEqual(res_anthropic["models"], [])
        self.assertEqual(res_anthropic["filtered_out_count"], 2)

    # --- Local Gateways (OpenClaw & OpenCode) ---
    @patch("task.services.model_discovery.requests.get")
    def test_openclaw_local_gateway_discovers_self_hosted_and_never_falls_back_when_offline(self, mock_get):
        mock_get.return_value = _mock_response(200, {
            "data": [
                {"id": "qwen2.5-coder-32b", "owned_by": "local"},
                {"id": "paid-proxied-gpt", "pricing": {"prompt": "0.00001", "completion": "0.00003"}},
                {"id": "nomic-embed-text", "owned_by": "local"},
            ]
        })
        res = ModelDiscoveryService.discover_models("openclaw", api_key=None)
        self.assertEqual(res["status"], "ok")
        self.assertEqual(res["model_ids"], ["qwen2.5-coder-32b"])
        self.assertEqual(res["models"][0]["free_verification"], "local_self_hosted")
        self.assertEqual(res["filtered_out_count"], 2)

        # Offline gateway must return empty list (never hardcoded gpt-3.5-turbo / gpt-4)
        cache.clear()
        mock_get.side_effect = requests.ConnectionError("Connection refused")
        offline_res = ModelDiscoveryService.discover_models("opencode", api_key=None)
        self.assertEqual(offline_res["status"], "provider_unavailable")
        self.assertEqual(offline_res["models"], [])
        self.assertNotIn("gpt-3.5-turbo", offline_res["model_ids"])
        self.assertNotIn("gpt-4", offline_res["model_ids"])

    # --- Caching, Refresh & Failure Handling ---
    @patch("task.services.model_discovery.requests.get")
    def test_caching_force_refresh_and_credential_isolation(self, mock_get):
        mock_get.return_value = _mock_response(200, {
            "data": [
                {
                    "id": "model-v1:free",
                    "name": "Model V1 (free)",
                    "pricing": {"prompt": "0", "completion": "0"},
                }
            ]
        })

        # First fetch populates cache
        res1 = ModelDiscoveryService.discover_models("openrouter", api_key="key-A")
        self.assertFalse(res1["cached"])
        self.assertEqual(res1["model_ids"], ["model-v1:free"])
        self.assertEqual(mock_get.call_count, 1)

        # Second fetch serves from cache
        res2 = ModelDiscoveryService.discover_models("openrouter", api_key="key-A")
        self.assertTrue(res2["cached"])
        self.assertEqual(res2["model_ids"], ["model-v1:free"])
        self.assertEqual(mock_get.call_count, 1)

        # Different credential does NOT reuse key-A's cache entry
        res_other_key = ModelDiscoveryService.discover_models("openrouter", api_key="key-B")
        self.assertFalse(res_other_key["cached"])
        self.assertEqual(mock_get.call_count, 2)

        # Force refresh bypasses cache and picks up newly released model
        mock_get.return_value = _mock_response(200, {
            "data": [
                {
                    "id": "model-v2:free",
                    "name": "Model V2 (free)",
                    "pricing": {"prompt": "0", "completion": "0"},
                }
            ]
        })
        res3 = ModelDiscoveryService.discover_models("openrouter", api_key="key-A", force_refresh=True)
        self.assertFalse(res3["cached"])
        self.assertEqual(res3["model_ids"], ["model-v2:free"])
        self.assertEqual(mock_get.call_count, 3)

    @patch("task.services.model_discovery.requests.get")
    def test_transient_errors_are_not_cached_and_never_leak_api_key(self, mock_get):
        secret_key = "nvapi-SUPER-SECRET-TOKEN-9999"
        mock_get.return_value = _mock_response(429, text=f"Rate limit for {secret_key}", headers={"Retry-After": "30"})
        res_429 = ModelDiscoveryService.discover_models("nvidia_nim", api_key=secret_key)
        self.assertEqual(res_429["status"], "rate_limited")
        self.assertEqual(res_429["models"], [])
        self.assertNotIn(secret_key, json.dumps(res_429))

        # Subsequent call should retry immediately (not cached)
        mock_get.side_effect = requests.Timeout(f"Timeout carrying {secret_key}")
        res_timeout = ModelDiscoveryService.discover_models("nvidia_nim", api_key=secret_key)
        self.assertEqual(res_timeout["status"], "provider_unavailable")
        self.assertEqual(res_timeout["models"], [])
        self.assertNotIn(secret_key, json.dumps(res_timeout))
        self.assertEqual(mock_get.call_count, 2)


class ModelDiscoveryAPIEndpointAndPersistenceTests(TestCase):
    def setUp(self):
        cache.clear()
        self.client = Client()
        self.owner = User.objects.create_user(username="owner_disc", password="pw")
        self.member = User.objects.create_user(username="member_disc", password="pw")
        self.outsider = User.objects.create_user(username="outsider_disc", password="pw")

        self.workspace = Workspace.objects.create(
            name="Discovery Workspace",
            owner=self.owner,
            ai_provider="simulated",
            ai_model="dev-mock",
        )
        WorkspaceMembership.objects.create(
            workspace=self.workspace,
            user=self.member,
            role=WorkspaceMembership.ROLE_MEMBER,
            status=WorkspaceMembership.STATUS_ACTIVE,
        )

    def tearDown(self):
        cache.clear()

    def test_endpoint_requires_authentication_and_rejects_unknown_provider(self):
        url = reverse("workspace-ai-provider-models", kwargs={"provider": "openrouter"})
        self.assertEqual(self.client.get(url).status_code, 401)

        self.client.force_login(self.owner)
        bad_url = reverse("workspace-ai-provider-models", kwargs={"provider": "nonexistent_llm"})
        self.assertEqual(self.client.get(bad_url).status_code, 400)

    @patch("task.services.model_discovery.requests.get")
    def test_workspace_member_inherits_owner_credential_but_outsider_cannot(self, mock_get):
        UserProviderCredential.objects.create(
            user=self.owner,
            provider="gemini",
            encrypted_api_key=encrypt_value("owner-gemini-secret-key"),
        )
        mock_get.return_value = _mock_response(200, {
            "models": [
                {
                    "name": "models/gemini-3-flash",
                    "displayName": "Gemini 3 Flash",
                    "supportedGenerationMethods": ["generateContent"],
                }
            ]
        })

        url = reverse("workspace-ai-provider-models", kwargs={"provider": "gemini"})

        # Active member inherits workspace owner's key seamlessly on backend
        self.client.force_login(self.member)
        resp_member = self.client.get(f"{url}?workspace_id={self.workspace.id}")
        self.assertEqual(resp_member.status_code, 200)
        data_member = resp_member.json()
        self.assertEqual(data_member["status"], "ok")
        self.assertEqual(data_member["model_ids"], ["gemini-3-flash"])
        self.assertNotIn("owner-gemini-secret-key", json.dumps(data_member))

        # Outsider MUST NOT inherit owner's key even if guessing workspace_id
        self.client.force_login(self.outsider)
        resp_outsider = self.client.get(f"{url}?workspace_id={self.workspace.id}")
        self.assertEqual(resp_outsider.status_code, 200)
        data_outsider = resp_outsider.json()
        self.assertEqual(data_outsider["status"], "api_key_required")
        self.assertEqual(data_outsider["models"], [])

    @patch("task.services.model_discovery.requests.get")
    def test_saving_provider_key_invalidates_discovery_cache(self, mock_get):
        self.client.force_login(self.owner)
        url = reverse("workspace-ai-provider-models", kwargs={"provider": "openrouter"})

        mock_get.return_value = _mock_response(200, {
            "data": [{"id": "old/free-model:free", "name": "Old", "pricing": {"prompt": "0", "completion": "0"}}]
        })
        r1 = self.client.get(url).json()
        self.assertEqual(r1["model_ids"], ["old/free-model:free"])

        # Saving key invalidates openrouter cache
        save_res = self.client.post("/api/v1/settings/providers/openrouter/", {"api_key": "sk-or-v1-new-key"})
        self.assertEqual(save_res.status_code, 200)

        mock_get.return_value = _mock_response(200, {
            "data": [{"id": "new/free-model:free", "name": "New", "pricing": {"prompt": "0", "completion": "0"}}]
        })
        r2 = self.client.get(url).json()
        self.assertFalse(r2["cached"])
        self.assertEqual(r2["model_ids"], ["new/free-model:free"])

    @patch("requests.post")
    @patch("task.services.model_discovery.requests.get")
    def test_end_to_end_discover_persist_and_infer_with_openrouter(self, mock_get, mock_post):
        self.client.force_login(self.owner)
        # 1. Save OpenRouter key
        self.client.post("/api/v1/settings/providers/openrouter/", {"api_key": "sk-or-test-key"})

        # 2. Discover free models dynamically
        mock_get.return_value = _mock_response(200, {
            "data": [
                {
                    "id": "deepseek/deepseek-r1:free",
                    "name": "DeepSeek: R1 (free)",
                    "pricing": {"prompt": "0", "completion": "0", "request": "0"},
                },
                {
                    "id": "anthropic/claude-opus-4",
                    "name": "Claude Opus 4",
                    "pricing": {"prompt": "0.000015", "completion": "0.000075"},
                },
            ]
        })
        disc_url = reverse("workspace-ai-provider-models", kwargs={"provider": "openrouter"})
        disc_data = self.client.get(disc_url).json()
        self.assertEqual(disc_data["model_ids"], ["deepseek/deepseek-r1:free"])
        chosen_model_id = disc_data["models"][0]["id"]

        # 3. Persist selection to workspace settings
        settings_url = reverse("workspace-settings", kwargs={"pk": self.workspace.id})
        patch_res = self.client.patch(
            settings_url,
            {"ai_provider": "openrouter", "ai_model": chosen_model_id},
            content_type="application/json",
        )
        self.assertEqual(patch_res.status_code, 200)
        self.workspace.refresh_from_db()
        self.assertEqual(self.workspace.ai_provider, "openrouter")
        self.assertEqual(self.workspace.ai_model, "deepseek/deepseek-r1:free")

        # 4. Run DM inference and verify exact discovered model ID is sent to OpenRouter API
        mock_post.return_value = _mock_response(200, {
            "choices": [{"message": {"content": "OpenRouter free inference reply"}}]
        })
        dm_url = reverse("workspace-dm", kwargs={"pk": self.workspace.id})
        dm_res = self.client.post(
            dm_url,
            json.dumps({"message": "Hello"}),
            content_type="application/json",
        )
        self.assertEqual(dm_res.status_code, 200)
        dm_data = dm_res.json()
        self.assertEqual(dm_data["provider"], "openrouter")
        self.assertEqual(dm_data["model"], "deepseek/deepseek-r1:free")
        self.assertEqual(dm_data["message"], "OpenRouter free inference reply")

        posted_url = mock_post.call_args[0][0]
        posted_json = mock_post.call_args[1]["json"]
        posted_headers = mock_post.call_args[1]["headers"]
        self.assertIn("openrouter.ai/api/v1/chat/completions", posted_url)
        self.assertEqual(posted_json["model"], "deepseek/deepseek-r1:free")
        self.assertEqual(posted_headers["Authorization"], "Bearer sk-or-test-key")

    def test_provider_factory_supports_new_providers(self):
        p_or, is_real_or = get_model_provider_by_name("openrouter")
        self.assertTrue(is_real_or)
        self.assertIsInstance(p_or, OpenAICompatibleModelProvider)

        p_oai, is_real_oai = get_model_provider_by_name("openai")
        self.assertTrue(is_real_oai)
        self.assertIsInstance(p_oai, OpenAICompatibleModelProvider)

        p_ant, is_real_ant = get_model_provider_by_name("anthropic")
        self.assertTrue(is_real_ant)
        self.assertIsInstance(p_ant, AnthropicModelProvider)
