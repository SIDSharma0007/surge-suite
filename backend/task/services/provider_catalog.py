"""
Canonical AI provider registry for Surge Suite.

Serves as the single source of truth for provider IDs, display metadata,
base URLs, and credential requirements across workspace settings, provider
credentials, runtime inference, and dynamic model discovery.
"""
from dataclasses import dataclass
from typing import Dict, List, Optional
from django.conf import settings


@dataclass(frozen=True)
class ProviderSpec:
    id: str
    display_name: str
    short_name: str
    description: str
    requires_api_key: bool
    credential_configurable: bool
    supports_dynamic_discovery: bool
    free_tier_policy: str
    free_tier_summary: str
    base_url_setting: Optional[str] = None
    default_base_url: Optional[str] = None


PROVIDER_SPECS: Dict[str, ProviderSpec] = {
    "simulated": ProviderSpec(
        id="simulated",
        display_name="Simulated",
        short_name="Simulated",
        description="Run in offline, mock-only simulation mode for tests.",
        requires_api_key=False,
        credential_configurable=False,
        supports_dynamic_discovery=True,
        free_tier_policy="local_simulated",
        free_tier_summary="Offline simulated execution (always free).",
    ),
    "gemini": ProviderSpec(
        id="gemini",
        display_name="Google AI Studio / Gemini",
        short_name="Google AI Studio",
        description="Power agentic workflows using Google's free-tier Gemini & Gemma models.",
        requires_api_key=True,
        credential_configurable=True,
        supports_dynamic_discovery=True,
        free_tier_policy="permanent_free_tier_models",
        free_tier_summary="Free Tier available for Gemini Flash, Flash-Lite, and Gemma text models (RPM/TPM/RPD limits apply).",
        base_url_setting="GEMINI_BASE_URL",
        default_base_url="https://generativelanguage.googleapis.com/v1beta",
    ),
    "openrouter": ProviderSpec(
        id="openrouter",
        display_name="OpenRouter",
        short_name="OpenRouter",
        description="Unified gateway dynamically filtered to verified $0.00 free models.",
        requires_api_key=True,
        credential_configurable=True,
        supports_dynamic_discovery=True,
        free_tier_policy="verified_zero_pricing",
        free_tier_summary="Verified via live OpenRouter pricing metadata (prompt=0, completion=0; rate limits apply).",
        base_url_setting="OPENROUTER_BASE_URL",
        default_base_url="https://openrouter.ai/api/v1",
    ),
    "groq": ProviderSpec(
        id="groq",
        display_name="Groq",
        short_name="Groq",
        description="Ultra-fast inference gateway with a permanent rate-limited Free Plan.",
        requires_api_key=True,
        credential_configurable=True,
        supports_dynamic_discovery=True,
        free_tier_policy="permanent_free_plan",
        free_tier_summary="Permanent Free Plan with per-model RPM/RPD/TPM/TPD quotas (no credit card required).",
        base_url_setting="GROQ_BASE_URL",
        default_base_url="https://api.groq.com/openai/v1",
    ),
    "nvidia_nim": ProviderSpec(
        id="nvidia_nim",
        display_name="NVIDIA NIM",
        short_name="NVIDIA NIM",
        description="Hosted model catalog on NVIDIA's free rate-limited prototyping tier.",
        requires_api_key=True,
        credential_configurable=True,
        supports_dynamic_discovery=True,
        free_tier_policy="permanent_free_prototyping_tier",
        free_tier_summary="Free NVIDIA Developer Program prototyping tier with dynamic RPM rate limits.",
        base_url_setting="NVIDIA_NIM_BASE_URL",
        default_base_url="https://integrate.api.nvidia.com/v1",
    ),
    "openai": ProviderSpec(
        id="openai",
        display_name="OpenAI",
        short_name="OpenAI",
        description="OpenAI API (paid pay-as-you-go; no permanently free API models).",
        requires_api_key=True,
        credential_configurable=True,
        supports_dynamic_discovery=True,
        free_tier_policy="paid_only",
        free_tier_summary="Paid API only (promotional trial credits are excluded).",
        base_url_setting="OPENAI_BASE_URL",
        default_base_url="https://api.openai.com/v1",
    ),
    "anthropic": ProviderSpec(
        id="anthropic",
        display_name="Anthropic",
        short_name="Anthropic",
        description="Anthropic Claude API (paid API only; no permanently free models).",
        requires_api_key=True,
        credential_configurable=True,
        supports_dynamic_discovery=True,
        free_tier_policy="paid_only",
        free_tier_summary="Paid API only (no free tier available).",
        base_url_setting="ANTHROPIC_BASE_URL",
        default_base_url="https://api.anthropic.com/v1",
    ),
    "openclaw": ProviderSpec(
        id="openclaw",
        display_name="OpenClaw",
        short_name="OpenClaw",
        description="Local OpenAI-compatible API gateway and MCP router.",
        requires_api_key=True,
        credential_configurable=True,
        supports_dynamic_discovery=True,
        free_tier_policy="local_self_hosted",
        free_tier_summary="Self-hosted local gateway ($0 API cost when running locally).",
        base_url_setting="OPENCLAW_BASE_URL",
        default_base_url="http://localhost:8000/v1",
    ),
    "opencode": ProviderSpec(
        id="opencode",
        display_name="OpenCode",
        short_name="OpenCode",
        description="Dedicated local code assistance gateway and coder runtimes.",
        requires_api_key=True,
        credential_configurable=True,
        supports_dynamic_discovery=True,
        free_tier_policy="local_self_hosted",
        free_tier_summary="Self-hosted local gateway ($0 API cost when running locally).",
        base_url_setting="OPENCODE_BASE_URL",
        default_base_url="http://localhost:8001/v1",
    ),
}


def get_supported_provider_ids() -> List[str]:
    return list(PROVIDER_SPECS.keys())


def get_credential_providers() -> Dict[str, str]:
    """
    Returns providers that support stored API credentials (excludes 'simulated').
    """
    return {
        spec.id: spec.short_name
        for spec in PROVIDER_SPECS.values()
        if spec.credential_configurable
    }


def get_provider_spec(provider_id: str) -> Optional[ProviderSpec]:
    if not provider_id:
        return None
    return PROVIDER_SPECS.get(provider_id.strip().lower())


def get_provider_base_url(provider_id: str) -> Optional[str]:
    spec = get_provider_spec(provider_id)
    if not spec:
        return None
    if spec.base_url_setting:
        return getattr(settings, spec.base_url_setting, spec.default_base_url)
    return spec.default_base_url


def serialize_provider_metadata(spec: ProviderSpec) -> dict:
    return {
        "id": spec.id,
        "display_name": spec.display_name,
        "short_name": spec.short_name,
        "description": spec.description,
        "requires_api_key": spec.requires_api_key,
        "supports_dynamic_discovery": spec.supports_dynamic_discovery,
        "free_tier_policy": spec.free_tier_policy,
        "free_tier_summary": spec.free_tier_summary,
    }


def get_all_providers_metadata() -> Dict[str, dict]:
    return {
        spec.id: serialize_provider_metadata(spec)
        for spec in PROVIDER_SPECS.values()
    }
