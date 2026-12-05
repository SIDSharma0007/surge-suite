"""
Provider-agnostic dynamic LLM model discovery service with strict free-model filtering.

Architecture:
- Retrieves live model catalogs directly from each provider's official API.
- Normalizes heterogeneous provider payloads into a consistent DiscoveredModel structure.
- Enforces strict FREE-MODELS-ONLY filtering using pricing, availability, and tier metadata.
- Never falls back to hardcoded static model arrays.
- Caches successful discoveries in Django's cache keyed by (provider, credential fingerprint)
  and supports explicit refresh and invalidation.
- Sanitizes all error responses so provider API keys can never leak.
"""
from __future__ import annotations

import hashlib
import logging
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

import requests
from django.conf import settings
from django.core.cache import cache

from .provider_catalog import (
    ProviderSpec,
    get_provider_base_url,
    get_provider_spec,
)

logger = logging.getLogger(__name__)

DEFAULT_DISCOVERY_TIMEOUT_SECONDS = 15
DEFAULT_CACHE_TTL_SECONDS = 900  # 15 minutes
CACHE_KEY_PREFIX = "surge:model_discovery:v1"
CACHE_INDEX_KEY_PREFIX = "surge:model_discovery_keys:v1"

LOCAL_LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1", "host.docker.internal"})

# Pricing fields that must all be verified == 0 for explicit pricing metadata checks
ZERO_PRICING_FIELDS = (
    "prompt",
    "completion",
    "request",
    "image",
    "web_search",
    "internal_reasoning",
    "input_cache_read",
    "input_cache_write",
    "audio",
    "input",
    "output",
)

# Common vendor / organization prettification labels
VENDOR_LABELS = {
    "meta": "Meta",
    "meta-llama": "Meta",
    "nvidia": "NVIDIA",
    "mistralai": "Mistral AI",
    "deepseek-ai": "DeepSeek",
    "deepseek": "DeepSeek",
    "google": "Google",
    "microsoft": "Microsoft",
    "qwen": "Qwen",
    "cohere": "Cohere",
    "openai": "OpenAI",
    "anthropic": "Anthropic",
    "groq": "Groq",
    "moonshotai": "Moonshot AI",
    "ibm": "IBM",
    "ai21labs": "AI21 Labs",
    "abacusai": "Abacus.AI",
    "baichuan-inc": "Baichuan",
    "upstage": "Upstage",
    "writer": "Writer",
    "z-ai": "Z.ai",
    "nousresearch": "Nous Research",
    "openrouter": "OpenRouter",
}

# Acronyms preserved in uppercase when prettifying slug model IDs
MODEL_ACRONYMS = {
    "ai", "vl", "vlm", "llm", "moe", "oss", "r1", "v2", "v3", "v4", "gpt",
    "it", "fp8", "bf16", "awq", "gguf", "nim", "usd", "sql",
}


@dataclass
class DiscoveredModel:
    id: str
    display_name: str
    provider: str
    description: str = ""
    context_length: Optional[int] = None
    output_token_limit: Optional[int] = None
    owned_by: Optional[str] = None
    is_free: bool = True
    free_verification: str = "explicit_zero_pricing"
    pricing: Dict[str, Any] = field(default_factory=lambda: {
        "prompt": "0",
        "completion": "0",
        "currency": "USD",
        "verified": True,
    })
    rate_limit_note: str = ""
    capabilities: List[str] = field(default_factory=lambda: ["chat"])
    created: Optional[int] = None

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class ModelDiscoveryResult:
    provider: str
    display_name: str
    description: str
    requires_api_key: bool
    models: List[Dict[str, Any]]
    status: str  # ok | no_free_models | api_key_required | rate_limited | provider_unavailable | error
    message: Optional[str] = None
    filtered_out_count: int = 0
    total_discovered: int = 0
    cached: bool = False
    fetched_at: str = ""
    cache_ttl_seconds: int = DEFAULT_CACHE_TTL_SECONDS
    free_models_only: bool = True

    def to_dict(self) -> dict:
        payload = asdict(self)
        payload["model_ids"] = [m["id"] for m in self.models]
        return payload


# ---------------------------------------------------------------------------
# Pure verification & normalization utilities
# ---------------------------------------------------------------------------

def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _sanitize_secret(text: str, api_key: Optional[str]) -> str:
    if not text:
        return ""
    cleaned = str(text)
    if api_key and len(api_key) >= 4:
        cleaned = cleaned.replace(api_key, "[REDACTED]")
    return cleaned


def _parse_decimal(value: Any) -> Optional[Decimal]:
    """
    Safely parses numeric pricing values (strings, ints, floats, Decimals).
    Rejects booleans, NaN, Infinity, and non-numeric strings.
    """
    if value is None or isinstance(value, bool):
        return None
    try:
        dec = Decimal(str(value).strip())
    except (InvalidOperation, ValueError, TypeError):
        return None
    if not dec.is_finite():
        return None
    return dec


def verify_explicit_zero_pricing(pricing: Any) -> Tuple[bool, Optional[str]]:
    """
    Strictly verifies that an explicit pricing dictionary proves a model is
    completely free ($0 across all cost dimensions).

    Rejects:
    - Missing or non-dict pricing
    - Missing prompt or completion pricing
    - Negative sentinel values (e.g. OpenRouter's "-1" dynamic router)
    - Any positive charge on prompt, completion, request, image, web_search, etc.
    """
    if not isinstance(pricing, dict):
        return False, "missing_pricing"

    prompt_val = pricing.get("prompt", pricing.get("input"))
    completion_val = pricing.get("completion", pricing.get("output"))

    prompt_dec = _parse_decimal(prompt_val)
    completion_dec = _parse_decimal(completion_val)

    if prompt_dec is None or completion_dec is None:
        return False, "incomplete_pricing"

    if prompt_dec != Decimal("0") or completion_dec != Decimal("0"):
        return False, "non_zero_token_pricing"

    for key in ZERO_PRICING_FIELDS:
        if key in pricing and pricing[key] is not None and str(pricing[key]).strip() != "":
            dec = _parse_decimal(pricing[key])
            if dec is None or dec != Decimal("0"):
                return False, f"non_zero_or_invalid_{key}_pricing"

    return True, None


def is_local_url(url: Optional[str]) -> bool:
    if not url:
        return False
    try:
        parsed = urlparse(url)
        host = (parsed.hostname or "").lower()
        return host in LOCAL_LOOPBACK_HOSTS
    except Exception:
        return False


def get_url_host(url: Optional[str]) -> str:
    if not url:
        return ""
    try:
        return (urlparse(url).hostname or "").lower()
    except Exception:
        return ""


def _prettify_token(token: str) -> str:
    low = token.lower()
    if low in MODEL_ACRONYMS:
        return low.upper()
    # Parameter counts like 70b, 8b, 405b, 8x7b, 120b, 3.5b
    if re.fullmatch(r"(\d+x)?\d+(\.\d+)?[bm]", low):
        return low.upper()
    # Context/size tokens like 128k, 32k, 1m
    if re.fullmatch(r"\d+[km]", low):
        return low.upper()
    # Version tokens like v2.5, r1, 3.3
    if re.fullmatch(r"v?\d+(\.\d+)*", low):
        return token
    return token.capitalize()


def prettify_model_name(model_id: str, owned_by: Optional[str] = None) -> str:
    """
    Converts a raw model identifier slug into a meaningful, human-readable label
    while never altering the underlying model ID sent to inference APIs.
    """
    cleaned = model_id.strip()
    is_free_suffix = False
    if cleaned.endswith(":free"):
        cleaned = cleaned[:-5]
        is_free_suffix = True

    vendor_prefix = ""
    model_part = cleaned
    if "/" in cleaned:
        raw_vendor, model_part = cleaned.split("/", 1)
        vendor_prefix = VENDOR_LABELS.get(raw_vendor.lower(), raw_vendor.replace("-", " ").title())
    elif owned_by and owned_by.lower() not in ("system", "user", "organization-owner"):
        mapped = VENDOR_LABELS.get(owned_by.lower())
        if mapped and not model_part.lower().startswith(mapped.lower().split()[0]):
            vendor_prefix = mapped

    parts = [p for p in re.split(r"[-_]+", model_part) if p]
    pretty_model = " ".join(_prettify_token(p) for p in parts) if parts else model_part

    result = f"{vendor_prefix}: {pretty_model}" if vendor_prefix else pretty_model
    if is_free_suffix:
        result = f"{result} (Free)"
    return result


def _is_trial_or_paid_flagged(raw: dict) -> bool:
    """
    Detects explicit trial-credit, promo-only, or paid-only flags in model metadata.
    """
    if raw.get("is_trial") is True or raw.get("trial_only") is True:
        return True
    if raw.get("free_tier") is False or raw.get("is_free") is False or raw.get("freeTier") is False:
        return True
    if raw.get("paid_only") is True or raw.get("developer_only") is True:
        return True
    tier = str(raw.get("tier") or raw.get("pricing_tier") or "").strip().lower()
    if tier in ("paid", "enterprise", "developer", "developer_only", "pro", "trial", "credits"):
        return True
    return False


# ---------------------------------------------------------------------------
# Base Adapter & Provider-Specific Adapters
# ---------------------------------------------------------------------------

class BaseModelDiscoveryAdapter:
    provider_id: str = ""

    def __init__(self, spec: ProviderSpec):
        self.spec = spec
        self.timeout = getattr(settings, "MODEL_DISCOVERY_TIMEOUT", DEFAULT_DISCOVERY_TIMEOUT_SECONDS)

    def discover(self, api_key: Optional[str] = None) -> ModelDiscoveryResult:
        raise NotImplementedError

    def _build_result(
        self,
        *,
        models: List[DiscoveredModel],
        status: str,
        message: Optional[str] = None,
        filtered_out_count: int = 0,
        total_discovered: int = 0,
    ) -> ModelDiscoveryResult:
        # Defense-in-depth: never allow a non-free model into the output
        verified_models = [m.to_dict() for m in models if m.is_free is True]
        ttl = getattr(settings, "MODEL_DISCOVERY_CACHE_TTL", DEFAULT_CACHE_TTL_SECONDS)
        return ModelDiscoveryResult(
            provider=self.spec.id,
            display_name=self.spec.display_name,
            description=self.spec.description,
            requires_api_key=self.spec.requires_api_key,
            models=verified_models,
            status=status,
            message=message,
            filtered_out_count=filtered_out_count,
            total_discovered=total_discovered,
            cached=False,
            fetched_at=_utc_now_iso(),
            cache_ttl_seconds=ttl,
            free_models_only=True,
        )

    def _handle_http_error(self, response: requests.Response, api_key: Optional[str]) -> ModelDiscoveryResult:
        code = response.status_code
        if code in (401, 403):
            if not api_key:
                return self._build_result(
                    models=[],
                    status="api_key_required",
                    message=f"Configure a {self.spec.display_name} API key to discover available free models.",
                )
            return self._build_result(
                models=[],
                status="error",
                message=f"Authentication failed for {self.spec.display_name} (HTTP {code}). Verify your API key in Provider Credentials.",
            )
        if code == 429:
            retry_after = response.headers.get("Retry-After")
            hint = f" Retry after {retry_after}s." if retry_after and str(retry_after).isdigit() else ""
            return self._build_result(
                models=[],
                status="rate_limited",
                message=f"Rate limit reached while fetching {self.spec.display_name} models.{hint}",
            )
        if code >= 500:
            return self._build_result(
                models=[],
                status="provider_unavailable",
                message=f"{self.spec.display_name} catalog service is temporarily unavailable (HTTP {code}).",
            )
        return self._build_result(
            models=[],
            status="error",
            message=f"Unable to fetch models from {self.spec.display_name} (HTTP {code}).",
        )

    def _handle_request_exception(self, exc: Exception, api_key: Optional[str]) -> ModelDiscoveryResult:
        if isinstance(exc, requests.Timeout):
            return self._build_result(
                models=[],
                status="provider_unavailable",
                message=f"Timed out while fetching models from {self.spec.display_name}. Please try refreshing.",
            )
        if isinstance(exc, requests.ConnectionError):
            return self._build_result(
                models=[],
                status="provider_unavailable",
                message=f"Could not connect to {self.spec.display_name} model catalog.",
            )
        logger.warning(
            "Model discovery failed for provider=%s: %s",
            self.spec.id,
            _sanitize_secret(str(exc), api_key),
        )
        return self._build_result(
            models=[],
            status="error",
            message=f"Unexpected error while discovering models for {self.spec.display_name}.",
        )


class SimulatedModelAdapter(BaseModelDiscoveryAdapter):
    provider_id = "simulated"

    def discover(self, api_key: Optional[str] = None) -> ModelDiscoveryResult:
        model = DiscoveredModel(
            id="dev-mock",
            display_name="Simulated Dev Mock (Offline)",
            provider=self.spec.id,
            description="Deterministic offline mock model for testing and local development.",
            context_length=None,
            output_token_limit=None,
            owned_by="surge-suite",
            is_free=True,
            free_verification="simulated",
            pricing={"prompt": "0", "completion": "0", "currency": "USD", "verified": True},
            rate_limit_note="Unlimited offline local simulation.",
            capabilities=["chat"],
        )
        return self._build_result(
            models=[model],
            status="ok",
            message=None,
            filtered_out_count=0,
            total_discovered=1,
        )


class OpenRouterModelAdapter(BaseModelDiscoveryAdapter):
    """
    Queries OpenRouter's live /api/v1/models catalog and strictly filters to
    verified $0.00 models using explicit per-token and per-request pricing metadata.
    """
    provider_id = "openrouter"

    @staticmethod
    def _supports_text_output(raw: dict) -> bool:
        arch = raw.get("architecture")
        if not isinstance(arch, dict):
            return True
        output_mods = arch.get("output_modalities")
        if isinstance(output_mods, list) and output_mods:
            return "text" in [str(m).lower() for m in output_mods]
        modality = str(arch.get("modality") or "").lower()
        if "->" in modality:
            out_part = modality.split("->", 1)[1]
            return "text" in out_part
        return True

    def discover(self, api_key: Optional[str] = None) -> ModelDiscoveryResult:
        base_url = (get_provider_base_url(self.spec.id) or "https://openrouter.ai/api/v1").rstrip("/")
        url = f"{base_url}/models"
        headers = {"Accept": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"

        try:
            response = requests.get(url, headers=headers, timeout=self.timeout)
        except Exception as exc:
            return self._handle_request_exception(exc, api_key)

        if response.status_code != 200:
            return self._handle_http_error(response, api_key)

        try:
            payload = response.json()
        except ValueError:
            return self._build_result(
                models=[],
                status="error",
                message="Received invalid JSON from OpenRouter model catalog.",
            )

        raw_models = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(raw_models, list):
            return self._build_result(
                models=[],
                status="error",
                message="Unexpected response format from OpenRouter model catalog.",
            )

        discovered: List[DiscoveredModel] = []
        filtered_out = 0

        for raw in raw_models:
            if not isinstance(raw, dict):
                filtered_out += 1
                continue
            model_id = str(raw.get("id") or "").strip()
            if not model_id or model_id.lower() == "openrouter/auto":
                filtered_out += 1
                continue
            if _is_trial_or_paid_flagged(raw):
                filtered_out += 1
                continue
            if not self._supports_text_output(raw):
                filtered_out += 1
                continue

            is_zero_priced, _reason = verify_explicit_zero_pricing(raw.get("pricing"))
            if not is_zero_priced:
                filtered_out += 1
                continue

            # Exclude models whose pricing is only zero due to unverified promo without free marker
            # OpenRouter free-tier endpoints carry ":free" or "openrouter/free" OR explicit 0 pricing
            display_name = str(raw.get("name") or "").strip() or prettify_model_name(model_id)
            top_provider = raw.get("top_provider") if isinstance(raw.get("top_provider"), dict) else {}
            context_length = raw.get("context_length") or top_provider.get("context_length")
            max_out = top_provider.get("max_completion_tokens")
            arch = raw.get("architecture") if isinstance(raw.get("architecture"), dict) else {}
            input_mods = arch.get("input_modalities") if isinstance(arch.get("input_modalities"), list) else []
            caps = ["chat"]
            if any(str(m).lower() == "image" for m in input_mods) or "image" in str(arch.get("modality") or "").lower().split("->")[0]:
                caps.append("vision")

            owned_by = model_id.split("/", 1)[0] if "/" in model_id else "openrouter"
            created = raw.get("created") if isinstance(raw.get("created"), int) else None

            discovered.append(
                DiscoveredModel(
                    id=model_id,
                    display_name=display_name,
                    provider=self.spec.id,
                    description=str(raw.get("description") or "")[:240],
                    context_length=int(context_length) if isinstance(context_length, (int, float)) else None,
                    output_token_limit=int(max_out) if isinstance(max_out, (int, float)) else None,
                    owned_by=owned_by,
                    is_free=True,
                    free_verification="explicit_zero_pricing",
                    pricing={"prompt": "0", "completion": "0", "currency": "USD", "verified": True},
                    rate_limit_note="OpenRouter free tier (RPM/RPD limits apply).",
                    capabilities=caps,
                    created=created,
                )
            )

        # Sort newest first (when created timestamp available), then alphabetically by display_name
        discovered.sort(key=lambda m: (-(m.created or 0), m.display_name.lower()))

        if not discovered:
            return self._build_result(
                models=[],
                status="no_free_models",
                message="No verified completely free models are currently available on OpenRouter.",
                filtered_out_count=filtered_out,
                total_discovered=len(raw_models),
            )

        return self._build_result(
            models=discovered,
            status="ok",
            filtered_out_count=filtered_out,
            total_discovered=len(raw_models),
        )


class GeminiModelAdapter(BaseModelDiscoveryAdapter):
    """
    Queries Google AI Studio's live /v1beta/models endpoint and filters strictly
    to verified Free Tier text generation models (Gemini Flash / Flash-Lite v2+
    and Gemma open-weight models, plus any model exposing explicit $0 pricing/freeTier).
    Excludes paid-only Pro/Ultra/Flagship models, retired 1.0/1.5 series, and
    non-chat media/embedding/specialized models.
    """
    provider_id = "gemini"

    EXCLUDED_ID_FRAGMENTS = (
        "embedding",
        "aqa",
        "imagen",
        "veo",
        "tts",
        "-audio",
        "native-audio",
        "robotics",
        "computer-use",
        "deep-research",
        "bisheng",
        "-image",
        "image-generation",
        "tuning",
        "-live",
        "medlm",
        "palm",
        "bison",
        "gecko",
        "customtools",
    )

    EXCLUDED_DESCRIPTION_FRAGMENTS = (
        "deprecated",
        "discontinued",
        "retired",
        "paid tier only",
        "billing required",
        "no free tier",
    )

    # Documented permanent Google AI Studio Free Tier families (version >= 2 Flash/Flash-Lite or Gemma)
    FREE_TIER_GEMINI_FLASH_RE = re.compile(
        r"^gemini-(([2-9]|[1-9]\d+)(\.\d+)?-flash(\b|-|$)|flash(-lite)?-latest$)",
        re.IGNORECASE,
    )
    FREE_TIER_GEMMA_RE = re.compile(r"^gemma-\d+", re.IGNORECASE)
    PAID_TIER_FAMILY_RE = re.compile(r"(^|-)(pro|ultra|carbon|argon|neon)(\b|-|$)", re.IGNORECASE)

    @classmethod
    def _is_verified_free_gemini_model(cls, model_id: str, raw: dict) -> Tuple[bool, str]:
        methods = raw.get("supportedGenerationMethods") or []
        if "generateContent" not in methods:
            return False, "missing_generateContent"

        if _is_trial_or_paid_flagged(raw):
            return False, "flagged_paid_or_trial"

        low_id = model_id.lower()
        low_desc = str(raw.get("description") or "").lower()

        if any(frag in low_id for frag in cls.EXCLUDED_ID_FRAGMENTS):
            return False, "non_chat_or_media_model"

        if any(frag in low_desc for frag in cls.EXCLUDED_DESCRIPTION_FRAGMENTS):
            return False, "deprecated_or_paid_description"

        # If Google exposes explicit pricing metadata in the future, honor it strictly first
        if "pricing" in raw and raw["pricing"] is not None:
            is_zero, _ = verify_explicit_zero_pricing(raw["pricing"])
            return (True, "explicit_zero_pricing") if is_zero else (False, "non_zero_pricing")

        if raw.get("freeTier") is True:
            return True, "provider_free_tier"

        # Exclude Pro / Ultra / paid flagship families (not guaranteed on free tier)
        if cls.PAID_TIER_FAMILY_RE.search(low_id):
            return False, "paid_family_excluded"

        # Allow documented permanent Google AI Studio Free Tier families:
        # 1) Gemini 2.0+ Flash / Flash-Lite text models
        # 2) Gemma open-weight models hosted on Google AI Studio
        if cls.FREE_TIER_GEMINI_FLASH_RE.match(low_id) or cls.FREE_TIER_GEMMA_RE.match(low_id):
            return True, "provider_free_tier"

        return False, "unverified_free_tier"

    def discover(self, api_key: Optional[str] = None) -> ModelDiscoveryResult:
        if not api_key:
            return self._build_result(
                models=[],
                status="api_key_required",
                message="Configure a Google AI Studio / Gemini API key below to discover live free-tier models.",
            )

        base_url = (get_provider_base_url(self.spec.id) or "https://generativelanguage.googleapis.com/v1beta").rstrip("/")
        url = f"{base_url}/models"
        headers = {
            "Accept": "application/json",
            "x-goog-api-key": api_key,
        }

        raw_models: List[dict] = []
        page_token: Optional[str] = None
        max_pages = 5

        for _ in range(max_pages):
            params: Dict[str, Any] = {"pageSize": 100}
            if page_token:
                params["pageToken"] = page_token
            try:
                response = requests.get(url, headers=headers, params=params, timeout=self.timeout)
            except Exception as exc:
                return self._handle_request_exception(exc, api_key)

            if response.status_code != 200:
                return self._handle_http_error(response, api_key)

            try:
                payload = response.json()
            except ValueError:
                return self._build_result(
                    models=[],
                    status="error",
                    message="Received invalid JSON from Google AI Studio models endpoint.",
                )

            page_models = payload.get("models") if isinstance(payload, dict) else None
            if not isinstance(page_models, list):
                break
            raw_models.extend(page_models)
            page_token = payload.get("nextPageToken")
            if not page_token:
                break

        discovered: List[DiscoveredModel] = []
        filtered_out = 0
        seen_ids = set()

        for raw in raw_models:
            if not isinstance(raw, dict):
                filtered_out += 1
                continue

            raw_name = str(raw.get("name") or "").strip()
            model_id = raw_name[7:] if raw_name.startswith("models/") else raw_name
            if not model_id:
                model_id = str(raw.get("baseModelId") or "").strip()
            if not model_id or model_id in seen_ids:
                filtered_out += 1
                continue

            ok, verification_source = self._is_verified_free_gemini_model(model_id, raw)
            if not ok:
                filtered_out += 1
                continue

            seen_ids.add(model_id)
            display_name = str(raw.get("displayName") or "").strip() or prettify_model_name(model_id)
            in_limit = raw.get("inputTokenLimit")
            out_limit = raw.get("outputTokenLimit")

            discovered.append(
                DiscoveredModel(
                    id=model_id,
                    display_name=display_name,
                    provider=self.spec.id,
                    description=str(raw.get("description") or "")[:240],
                    context_length=int(in_limit) if isinstance(in_limit, (int, float)) else None,
                    output_token_limit=int(out_limit) if isinstance(out_limit, (int, float)) else None,
                    owned_by="google",
                    is_free=True,
                    free_verification=verification_source,
                    pricing={"prompt": "0", "completion": "0", "currency": "USD", "verified": True},
                    rate_limit_note="Google AI Studio Free Tier (RPM/TPM/RPD quotas apply; no billing required).",
                    capabilities=["chat"],
                )
            )

        # Put newer Gemini Flash versions before older ones and Gemma after Gemini
        def _gemini_sort_key(m: DiscoveredModel):
            is_gemma = 1 if m.id.lower().startswith("gemma-") else 0
            is_lite = 1 if "lite" in m.id.lower() else 0
            is_preview = 1 if ("preview" in m.id.lower() or "exp" in m.id.lower()) else 0
            ver_match = re.search(r"(\d+)(?:\.(\d+))?", m.id)
            major = int(ver_match.group(1)) if ver_match else 0
            minor = int(ver_match.group(2)) if (ver_match and ver_match.group(2)) else 0
            return (is_gemma, -major, -minor, is_preview, is_lite, m.display_name.lower())

        discovered.sort(key=_gemini_sort_key)

        if not discovered:
            return self._build_result(
                models=[],
                status="no_free_models",
                message="No verified free-tier Gemini text models were returned for your API key.",
                filtered_out_count=filtered_out,
                total_discovered=len(raw_models),
            )

        return self._build_result(
            models=discovered,
            status="ok",
            filtered_out_count=filtered_out,
            total_discovered=len(raw_models),
        )


class GroqModelAdapter(BaseModelDiscoveryAdapter):
    """
    Queries Groq's live /openai/v1/models endpoint and filters to active chat
    completion models eligible on Groq's permanent Free Plan.
    """
    provider_id = "groq"

    EXCLUDED_ID_FRAGMENTS = (
        "whisper",
        "tts",
        "orpheus",
        "playai",
        "prompt-guard",
        "llama-guard",
        "safeguard",
        "embed",
        "rerank",
        "moderation",
        "speech",
        "transcribe",
        "audio",
    )

    def discover(self, api_key: Optional[str] = None) -> ModelDiscoveryResult:
        if not api_key:
            return self._build_result(
                models=[],
                status="api_key_required",
                message="Configure a Groq API key below to discover live Free Plan models.",
            )

        base_url = (get_provider_base_url(self.spec.id) or "https://api.groq.com/openai/v1").rstrip("/")
        host = get_url_host(base_url)
        trusted_free_host = host == "api.groq.com" or is_local_url(base_url)

        url = f"{base_url}/models"
        headers = {
            "Accept": "application/json",
            "Authorization": f"Bearer {api_key}",
        }

        try:
            response = requests.get(url, headers=headers, timeout=self.timeout)
        except Exception as exc:
            return self._handle_request_exception(exc, api_key)

        if response.status_code != 200:
            return self._handle_http_error(response, api_key)

        try:
            payload = response.json()
        except ValueError:
            return self._build_result(
                models=[],
                status="error",
                message="Received invalid JSON from Groq models endpoint.",
            )

        raw_models = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(raw_models, list):
            return self._build_result(
                models=[],
                status="error",
                message="Unexpected response format from Groq models endpoint.",
            )

        discovered: List[DiscoveredModel] = []
        filtered_out = 0

        for raw in raw_models:
            if not isinstance(raw, dict):
                filtered_out += 1
                continue
            model_id = str(raw.get("id") or "").strip()
            if not model_id:
                filtered_out += 1
                continue
            if raw.get("active") is False:
                filtered_out += 1
                continue
            if _is_trial_or_paid_flagged(raw):
                filtered_out += 1
                continue

            low_id = model_id.lower()
            if any(frag in low_id for frag in self.EXCLUDED_ID_FRAGMENTS):
                filtered_out += 1
                continue

            verification = "provider_free_tier"
            if "pricing" in raw and raw["pricing"] is not None:
                is_zero, _ = verify_explicit_zero_pricing(raw["pricing"])
                if not is_zero:
                    filtered_out += 1
                    continue
                verification = "explicit_zero_pricing"
            elif not trusted_free_host:
                # Never assume an unverified custom remote endpoint is free without pricing metadata
                filtered_out += 1
                continue

            owned_by = str(raw.get("owned_by") or "").strip() or None
            ctx = raw.get("context_window") or raw.get("context_length")
            max_out = raw.get("max_completion_tokens")
            created = raw.get("created") if isinstance(raw.get("created"), int) else None
            display_name = str(raw.get("name") or "").strip() or prettify_model_name(model_id, owned_by=owned_by)

            discovered.append(
                DiscoveredModel(
                    id=model_id,
                    display_name=display_name,
                    provider=self.spec.id,
                    description="",
                    context_length=int(ctx) if isinstance(ctx, (int, float)) else None,
                    output_token_limit=int(max_out) if isinstance(max_out, (int, float)) else None,
                    owned_by=owned_by,
                    is_free=True,
                    free_verification=verification,
                    pricing={"prompt": "0", "completion": "0", "currency": "USD", "verified": True},
                    rate_limit_note="Groq Free Plan (per-model RPM/RPD/TPM/TPD limits apply).",
                    capabilities=["chat"],
                    created=created,
                )
            )

        discovered.sort(key=lambda m: (-(m.created or 0), m.display_name.lower()))

        if not discovered:
            return self._build_result(
                models=[],
                status="no_free_models",
                message="No verified free-plan chat models were returned by Groq.",
                filtered_out_count=filtered_out,
                total_discovered=len(raw_models),
            )

        return self._build_result(
            models=discovered,
            status="ok",
            filtered_out_count=filtered_out,
            total_discovered=len(raw_models),
        )


class NvidiaNimModelAdapter(BaseModelDiscoveryAdapter):
    """
    Queries NVIDIA NIM's live /v1/models endpoint on integrate.api.nvidia.com
    (NVIDIA's free rate-limited Developer Program prototyping tier; expiring credits
    were discontinued) and filters strictly to chat completion LLMs.
    """
    provider_id = "nvidia_nim"

    EXCLUDED_ID_FRAGMENTS = (
        "embed",
        "rerank",
        "reward",
        "guard",
        "shield",
        "moderation",
        "parse",
        "ocr",
        "paddleocr",
        "deplot",
        "kosmos",
        "fuyu",
        "clip",
        "siglip",
        "stable-diffusion",
        "sdxl",
        "flux",
        "edify",
        "cosmos",
        "parakeet",
        "riva",
        "canary",
        "fastpitch",
        "magpie",
        "whisper",
        "tts",
        "asr",
        "evo2",
        "esm",
        "alphafold",
        "diffdock",
        "molmim",
        "bionemo",
        "vista",
        "corrdiff",
        "fourcastnet",
        "streampetr",
        "bevformer",
        "grounding",
        "segment",
        "yolov",
        "retinanet",
        "nvclip",
        "nemoretriever",
        "retriever",
        "encoder",
        "safety",
        "topic-control",
        "content-safety",
        "jailbreak",
        "neva",
        "paligemma",
        "vila",
        "nv-dinov2",
        "dinov2",
        "gliner",
    )

    def discover(self, api_key: Optional[str] = None) -> ModelDiscoveryResult:
        base_url = (get_provider_base_url(self.spec.id) or "https://integrate.api.nvidia.com/v1").rstrip("/")
        host = get_url_host(base_url)
        trusted_free_host = host == "integrate.api.nvidia.com" or is_local_url(base_url)

        url = f"{base_url}/models"
        headers = {"Accept": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"

        try:
            response = requests.get(url, headers=headers, timeout=self.timeout)
        except Exception as exc:
            return self._handle_request_exception(exc, api_key)

        if response.status_code != 200:
            return self._handle_http_error(response, api_key)

        try:
            payload = response.json()
        except ValueError:
            return self._build_result(
                models=[],
                status="error",
                message="Received invalid JSON from NVIDIA NIM models endpoint.",
            )

        raw_models = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(raw_models, list):
            return self._build_result(
                models=[],
                status="error",
                message="Unexpected response format from NVIDIA NIM models endpoint.",
            )

        discovered: List[DiscoveredModel] = []
        filtered_out = 0
        seen_ids = set()

        for raw in raw_models:
            if not isinstance(raw, dict):
                filtered_out += 1
                continue
            model_id = str(raw.get("id") or "").strip()
            if not model_id or model_id in seen_ids:
                filtered_out += 1
                continue
            if _is_trial_or_paid_flagged(raw):
                filtered_out += 1
                continue

            low_id = model_id.lower()
            if any(frag in low_id for frag in self.EXCLUDED_ID_FRAGMENTS):
                filtered_out += 1
                continue

            verification = "provider_free_tier"
            if "pricing" in raw and raw["pricing"] is not None:
                is_zero, _ = verify_explicit_zero_pricing(raw["pricing"])
                if not is_zero:
                    filtered_out += 1
                    continue
                verification = "explicit_zero_pricing"
            elif not trusted_free_host:
                filtered_out += 1
                continue

            seen_ids.add(model_id)
            owned_by = str(raw.get("owned_by") or "").strip() or (model_id.split("/", 1)[0] if "/" in model_id else "nvidia")
            created = raw.get("created") if isinstance(raw.get("created"), int) else None
            display_name = str(raw.get("name") or "").strip() or prettify_model_name(model_id, owned_by=owned_by)

            discovered.append(
                DiscoveredModel(
                    id=model_id,
                    display_name=display_name,
                    provider=self.spec.id,
                    description="",
                    context_length=raw.get("context_length") if isinstance(raw.get("context_length"), int) else None,
                    output_token_limit=None,
                    owned_by=owned_by,
                    is_free=True,
                    free_verification=verification,
                    pricing={"prompt": "0", "completion": "0", "currency": "USD", "verified": True},
                    rate_limit_note="NVIDIA NIM Free Prototyping Tier (dynamic RPM rate limits; non-commercial prototyping).",
                    capabilities=["chat"],
                    created=created,
                )
            )

        discovered.sort(key=lambda m: (-(m.created or 0), m.display_name.lower()))

        if not discovered:
            return self._build_result(
                models=[],
                status="no_free_models",
                message="No verified free-tier chat models were returned by NVIDIA NIM.",
                filtered_out_count=filtered_out,
                total_discovered=len(raw_models),
            )

        return self._build_result(
            models=discovered,
            status="ok",
            filtered_out_count=filtered_out,
            total_discovered=len(raw_models),
        )


class StrictPaidOnlyProviderAdapter(BaseModelDiscoveryAdapter):
    """
    Adapter for providers without a permanently free API tier (OpenAI, Anthropic).

    If an API key is configured, dynamically queries the provider's official models
    endpoint and strictly excludes every model that does not carry explicit,
    verifiable $0.00 pricing metadata (promotional trial credits are excluded).
    Never falsely classifies paid or unverifiable models as free.
    """

    def __init__(self, spec: ProviderSpec, auth_mode: str = "bearer"):
        super().__init__(spec)
        self.auth_mode = auth_mode

    def discover(self, api_key: Optional[str] = None) -> ModelDiscoveryResult:
        no_free_msg = (
            f"{self.spec.display_name} does not offer permanently free API models. "
            "Paid models and temporary promotional trial credits are excluded."
        )

        # Without a key, report immediately rather than forcing users to enter a paid key
        if not api_key:
            return self._build_result(
                models=[],
                status="no_free_models",
                message=no_free_msg,
                filtered_out_count=0,
                total_discovered=0,
            )

        base_url = (get_provider_base_url(self.spec.id) or "").rstrip("/")
        if not base_url:
            return self._build_result(models=[], status="no_free_models", message=no_free_msg)

        url = f"{base_url}/models"
        headers = {"Accept": "application/json"}
        if self.auth_mode == "anthropic":
            headers["x-api-key"] = api_key
            headers["anthropic-version"] = "2023-06-01"
        else:
            headers["Authorization"] = f"Bearer {api_key}"

        try:
            response = requests.get(url, headers=headers, timeout=self.timeout)
        except Exception as exc:
            return self._handle_request_exception(exc, api_key)

        if response.status_code != 200:
            return self._handle_http_error(response, api_key)

        try:
            payload = response.json()
        except ValueError:
            return self._build_result(
                models=[],
                status="error",
                message=f"Received invalid JSON from {self.spec.display_name} models endpoint.",
            )

        raw_models = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(raw_models, list):
            raw_models = []

        discovered: List[DiscoveredModel] = []
        filtered_out = 0

        for raw in raw_models:
            if not isinstance(raw, dict):
                filtered_out += 1
                continue
            model_id = str(raw.get("id") or "").strip()
            if not model_id or _is_trial_or_paid_flagged(raw):
                filtered_out += 1
                continue

            # Strict requirement: ONLY allow if explicit verified $0 pricing metadata exists
            is_zero, _ = verify_explicit_zero_pricing(raw.get("pricing"))
            if not is_zero:
                filtered_out += 1
                continue

            display_name = str(raw.get("display_name") or raw.get("name") or "").strip() or prettify_model_name(model_id)
            discovered.append(
                DiscoveredModel(
                    id=model_id,
                    display_name=display_name,
                    provider=self.spec.id,
                    owned_by=str(raw.get("owned_by") or self.spec.id),
                    is_free=True,
                    free_verification="explicit_zero_pricing",
                    pricing={"prompt": "0", "completion": "0", "currency": "USD", "verified": True},
                    rate_limit_note=f"Verified $0.00 pricing reported by {self.spec.display_name}.",
                    capabilities=["chat"],
                )
            )

        if not discovered:
            return self._build_result(
                models=[],
                status="no_free_models",
                message=no_free_msg,
                filtered_out_count=filtered_out,
                total_discovered=len(raw_models),
            )

        discovered.sort(key=lambda m: m.display_name.lower())
        return self._build_result(
            models=discovered,
            status="ok",
            filtered_out_count=filtered_out,
            total_discovered=len(raw_models),
        )


class LocalGatewayModelAdapter(BaseModelDiscoveryAdapter):
    """
    Dynamically discovers models from OpenAI-compatible local gateways
    (OpenClaw, OpenCode).

    - When targeting a local loopback host (localhost / 127.0.0.1 / ::1), models
      are verified as self-hosted ($0 external API cost) unless explicitly marked
      with non-zero pricing.
    - When targeting a remote host, models are ONLY included if explicit verified
      $0.00 pricing metadata is returned.
    - Never falls back to hardcoded models when the gateway is offline.
    """

    EXCLUDED_ID_FRAGMENTS = ("embed", "rerank", "whisper", "tts", "moderation", "dall-e")

    def discover(self, api_key: Optional[str] = None) -> ModelDiscoveryResult:
        base_url = (get_provider_base_url(self.spec.id) or "").rstrip("/")
        if not base_url:
            return self._build_result(
                models=[],
                status="provider_unavailable",
                message=f"No gateway URL is configured for {self.spec.display_name}.",
            )

        local_host = is_local_url(base_url)
        url = f"{base_url}/models"
        headers = {"Accept": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"

        try:
            response = requests.get(url, headers=headers, timeout=self.timeout)
        except Exception as exc:
            if isinstance(exc, (requests.ConnectionError, requests.Timeout)):
                return self._build_result(
                    models=[],
                    status="provider_unavailable",
                    message=f"Could not reach {self.spec.display_name} gateway at {base_url}. Ensure the gateway is running and refresh.",
                )
            return self._handle_request_exception(exc, api_key)

        if response.status_code != 200:
            return self._handle_http_error(response, api_key)

        try:
            payload = response.json()
        except ValueError:
            return self._build_result(
                models=[],
                status="error",
                message=f"Received invalid JSON from {self.spec.display_name} gateway.",
            )

        raw_models = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(raw_models, list):
            return self._build_result(
                models=[],
                status="error",
                message=f"Unexpected response format from {self.spec.display_name} gateway.",
            )

        discovered: List[DiscoveredModel] = []
        filtered_out = 0

        for raw in raw_models:
            if not isinstance(raw, dict):
                filtered_out += 1
                continue
            model_id = str(raw.get("id") or "").strip()
            if not model_id:
                filtered_out += 1
                continue
            if _is_trial_or_paid_flagged(raw):
                filtered_out += 1
                continue
            if any(frag in model_id.lower() for frag in self.EXCLUDED_ID_FRAGMENTS):
                filtered_out += 1
                continue

            if "pricing" in raw and raw["pricing"] is not None:
                is_zero, _ = verify_explicit_zero_pricing(raw["pricing"])
                if not is_zero:
                    filtered_out += 1
                    continue
                verification = "explicit_zero_pricing"
            elif local_host:
                verification = "local_self_hosted"
            else:
                # Remote gateway without explicit zero pricing cannot be verified as free
                filtered_out += 1
                continue

            owned_by = str(raw.get("owned_by") or "").strip() or self.spec.id
            display_name = str(raw.get("name") or "").strip() or prettify_model_name(model_id, owned_by=owned_by)

            discovered.append(
                DiscoveredModel(
                    id=model_id,
                    display_name=display_name,
                    provider=self.spec.id,
                    context_length=raw.get("context_length") if isinstance(raw.get("context_length"), int) else None,
                    owned_by=owned_by,
                    is_free=True,
                    free_verification=verification,
                    pricing={"prompt": "0", "completion": "0", "currency": "USD", "verified": True},
                    rate_limit_note="Self-hosted local gateway ($0 API cost)." if local_host else "Verified $0.00 gateway pricing.",
                    capabilities=["chat"],
                )
            )

        discovered.sort(key=lambda m: m.display_name.lower())

        if not discovered:
            msg = (
                f"No verified free models were exposed by {self.spec.display_name}."
                if local_host
                else f"Remote {self.spec.display_name} gateway did not expose verified $0.00 pricing metadata."
            )
            return self._build_result(
                models=[],
                status="no_free_models",
                message=msg,
                filtered_out_count=filtered_out,
                total_discovered=len(raw_models),
            )

        return self._build_result(
            models=discovered,
            status="ok",
            filtered_out_count=filtered_out,
            total_discovered=len(raw_models),
        )


# ---------------------------------------------------------------------------
# Provider-Agnostic Discovery Orchestrator & Caching Layer
# ---------------------------------------------------------------------------

class ModelDiscoveryService:
    """
    Central provider-agnostic model discovery service with per-credential TTL caching.
    """

    @staticmethod
    def _adapter_for(provider_id: str) -> BaseModelDiscoveryAdapter:
        spec = get_provider_spec(provider_id)
        if not spec:
            raise ValueError(f"Unsupported AI Provider: '{provider_id}'")

        if spec.id == "simulated":
            return SimulatedModelAdapter(spec)
        if spec.id == "openrouter":
            return OpenRouterModelAdapter(spec)
        if spec.id == "gemini":
            return GeminiModelAdapter(spec)
        if spec.id == "groq":
            return GroqModelAdapter(spec)
        if spec.id == "nvidia_nim":
            return NvidiaNimModelAdapter(spec)
        if spec.id == "openai":
            return StrictPaidOnlyProviderAdapter(spec, auth_mode="bearer")
        if spec.id == "anthropic":
            return StrictPaidOnlyProviderAdapter(spec, auth_mode="anthropic")
        if spec.id in ("openclaw", "opencode"):
            return LocalGatewayModelAdapter(spec)
        raise ValueError(f"No model discovery adapter registered for provider: '{provider_id}'")

    @staticmethod
    def _credential_fingerprint(api_key: Optional[str]) -> str:
        if not api_key:
            return "anon"
        return hashlib.sha256(api_key.encode("utf-8")).hexdigest()[:16]

    @classmethod
    def _cache_key(cls, provider_id: str, api_key: Optional[str]) -> str:
        # Include base URL fingerprint so changing env settings never serves stale cache
        base_url = get_provider_base_url(provider_id) or ""
        url_hash = hashlib.sha256(base_url.encode("utf-8")).hexdigest()[:8] if base_url else "default"
        cred_hash = cls._credential_fingerprint(api_key)
        return f"{CACHE_KEY_PREFIX}:{provider_id.lower()}:{url_hash}:{cred_hash}"

    @classmethod
    def _track_cache_key(cls, provider_id: str, key: str, ttl: int) -> None:
        index_key = f"{CACHE_INDEX_KEY_PREFIX}:{provider_id.lower()}"
        existing = cache.get(index_key) or []
        if key not in existing:
            existing = list(existing) + [key]
            cache.set(index_key, existing, timeout=max(ttl, 3600))

    @classmethod
    def invalidate_provider_cache(cls, provider_id: str) -> None:
        """
        Clears all cached discovery entries for a provider (e.g., after an API key
        is added, replaced, or removed).
        """
        index_key = f"{CACHE_INDEX_KEY_PREFIX}:{provider_id.lower()}"
        keys = cache.get(index_key) or []
        if keys:
            cache.delete_many(keys)
        cache.delete(index_key)

    @classmethod
    def discover_models(
        cls,
        provider_id: str,
        api_key: Optional[str] = None,
        force_refresh: bool = False,
    ) -> dict:
        normalized_provider = (provider_id or "").strip().lower()
        adapter = cls._adapter_for(normalized_provider)
        cache_key = cls._cache_key(normalized_provider, api_key)
        ttl = getattr(settings, "MODEL_DISCOVERY_CACHE_TTL", DEFAULT_CACHE_TTL_SECONDS)

        if not force_refresh:
            cached_payload = cache.get(cache_key)
            if isinstance(cached_payload, dict):
                result = dict(cached_payload)
                result["cached"] = True
                return result

        result_obj = adapter.discover(api_key=api_key)
        result_dict = result_obj.to_dict()

        # Cache stable outcomes only; never cache transient failures or rate limits
        if result_obj.status in ("ok", "no_free_models") and ttl > 0:
            cache.set(cache_key, result_dict, timeout=ttl)
            cls._track_cache_key(normalized_provider, cache_key, ttl)

        return result_dict
