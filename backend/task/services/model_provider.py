import requests
from decouple import config
from django.conf import settings
from .provider_catalog import get_provider_base_url


class ModelProvider:
    """
    Interface boundary for runtime LLM execution.
    """
    def generate(self, prompt: str, system_instruction: str = None, api_key: str = None, model: str = None) -> tuple[str, str]:
        """
        Returns a tuple of (result_text, mode_string) where mode_string is 'REAL' or 'SIMULATED'.
        """
        raise NotImplementedError("Subclasses must implement generate()")


class RealGeminiModelProvider(ModelProvider):
    def __init__(self, api_key: str = None, base_url: str = None):
        self.api_key = api_key or config("GEMINI_API_KEY", default="")
        self.base_url = (base_url or get_provider_base_url("gemini") or "https://generativelanguage.googleapis.com/v1beta").rstrip("/")

    def generate(self, prompt: str, system_instruction: str = None, api_key: str = None, model: str = None) -> tuple[str, str]:
        key = api_key or self.api_key
        if not key:
            return "Error: API key is not configured.", "REAL"

        raw_model = (model or "").strip()
        if not raw_model:
            return "Error: No Gemini model selected. Please select a verified free model in AI Settings.", "REAL"
        model_name = raw_model[7:] if raw_model.startswith("models/") else raw_model

        # URL key parameter removed for security - key is sent via header
        url = f"{self.base_url}/models/{model_name}:generateContent"
        headers = {
            "Content-Type": "application/json",
            "x-goog-api-key": key
        }
        contents = [{
            "parts": [{"text": prompt}]
        }]
        data = {
            "contents": contents
        }
        if system_instruction:
            data["systemInstruction"] = {
                "parts": [{"text": system_instruction}]
            }

        timeout_sec = getattr(settings, 'LLM_REQUEST_TIMEOUT', 90)
        try:
            response = requests.post(url, json=data, headers=headers, timeout=timeout_sec)
            if response.status_code == 200:
                res_data = response.json()
                text = res_data['candidates'][0]['content']['parts'][0]['text']
                return text, "REAL"
            else:
                return f"Error: API returned status code {response.status_code}. Detail: {response.text}", "REAL"
        except Exception as e:
            return f"Error: Failed to connect to model provider. Detail: {str(e)}", "REAL"


class OpenAICompatibleModelProvider(ModelProvider):
    def __init__(self, base_url: str, default_model: str = "", extra_headers: dict = None):
        self.base_url = base_url
        self.default_model = default_model
        self.extra_headers = extra_headers or {}

    def generate(self, prompt: str, system_instruction: str = None, api_key: str = None, model: str = None) -> tuple[str, str]:
        if not api_key:
            return "Error: API key is not configured.", "REAL"

        selected_model = (model or self.default_model or "").strip()
        if not selected_model:
            return "Error: No model selected. Please select a verified free model in AI Settings.", "REAL"

        url = f"{self.base_url.rstrip('/')}/chat/completions"
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
            **self.extra_headers,
        }
        messages = []
        if system_instruction:
            messages.append({"role": "system", "content": system_instruction})
        messages.append({"role": "user", "content": prompt})

        data = {
            "model": selected_model,
            "messages": messages
        }
        timeout_sec = getattr(settings, 'LLM_REQUEST_TIMEOUT', 90)
        try:
            response = requests.post(url, json=data, headers=headers, timeout=timeout_sec)
            if response.status_code == 200:
                res_data = response.json()
                text = res_data['choices'][0]['message']['content']
                return text, "REAL"
            else:
                return f"Error: API returned status code {response.status_code}. Detail: {response.text}", "REAL"
        except Exception as e:
            return f"Error: Failed to connect to model provider. Detail: {str(e)}", "REAL"


class AnthropicModelProvider(ModelProvider):
    def __init__(self, base_url: str = None, default_model: str = ""):
        self.base_url = (base_url or get_provider_base_url("anthropic") or "https://api.anthropic.com/v1").rstrip("/")
        self.default_model = default_model

    def generate(self, prompt: str, system_instruction: str = None, api_key: str = None, model: str = None) -> tuple[str, str]:
        if not api_key:
            return "Error: API key is not configured.", "REAL"

        selected_model = (model or self.default_model or "").strip()
        if not selected_model:
            return "Error: No model selected. Please select a model in AI Settings.", "REAL"

        url = f"{self.base_url}/messages"
        headers = {
            "Content-Type": "application/json",
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
        }
        data = {
            "model": selected_model,
            "max_tokens": 2048,
            "messages": [{"role": "user", "content": prompt}],
        }
        if system_instruction:
            data["system"] = system_instruction

        timeout_sec = getattr(settings, 'LLM_REQUEST_TIMEOUT', 90)
        try:
            response = requests.post(url, json=data, headers=headers, timeout=timeout_sec)
            if response.status_code == 200:
                res_data = response.json()
                blocks = res_data.get("content") or []
                text = "".join(b.get("text", "") for b in blocks if isinstance(b, dict) and b.get("type") == "text")
                return text, "REAL"
            else:
                return f"Error: API returned status code {response.status_code}. Detail: {response.text}", "REAL"
        except Exception as e:
            return f"Error: Failed to connect to model provider. Detail: {str(e)}", "REAL"


class FakeModelProvider(ModelProvider):
    def __init__(self, mock_output: str = None):
        self.mock_output = mock_output

    def generate(self, prompt: str, system_instruction: str = None, api_key: str = None, model: str = None) -> tuple[str, str]:
        # Deterministic simulation for tests and offline development
        if self.mock_output is not None:
            return self.mock_output, "SIMULATED"
        return f"[Simulated Response] Mode: SIMULATED. Prompt: {prompt}", "SIMULATED"


def get_model_provider_by_name(provider_name: str) -> tuple[ModelProvider, bool]:
    """
    Returns a tuple of (ModelProviderInstance, is_real) based on provider name.
    """
    provider_id = (provider_name or "").strip().lower()
    if provider_id in ("simulated", "fake"):
        return FakeModelProvider(), False

    # Real providers
    if provider_id == "gemini":
        return RealGeminiModelProvider(), True
    elif provider_id == "openrouter":
        base_url = get_provider_base_url("openrouter") or "https://openrouter.ai/api/v1"
        extra_headers = {"X-Title": "Surge Suite"}
        return OpenAICompatibleModelProvider(base_url, extra_headers=extra_headers), True
    elif provider_id == "groq":
        base_url = get_provider_base_url("groq") or "https://api.groq.com/openai/v1"
        default_model = getattr(settings, "GROQ_DEFAULT_MODEL", "")
        return OpenAICompatibleModelProvider(base_url, default_model), True
    elif provider_id == "nvidia_nim":
        base_url = get_provider_base_url("nvidia_nim") or "https://integrate.api.nvidia.com/v1"
        default_model = getattr(settings, "NVIDIA_NIM_DEFAULT_MODEL", "")
        return OpenAICompatibleModelProvider(base_url, default_model), True
    elif provider_id == "openai":
        base_url = get_provider_base_url("openai") or "https://api.openai.com/v1"
        return OpenAICompatibleModelProvider(base_url), True
    elif provider_id == "anthropic":
        base_url = get_provider_base_url("anthropic") or "https://api.anthropic.com/v1"
        return AnthropicModelProvider(base_url), True
    elif provider_id == "openclaw":
        base_url = get_provider_base_url("openclaw") or "http://localhost:8000/v1"
        default_model = getattr(settings, "OPENCLAW_DEFAULT_MODEL", "")
        return OpenAICompatibleModelProvider(base_url, default_model), True
    elif provider_id == "opencode":
        base_url = get_provider_base_url("opencode") or "http://localhost:8001/v1"
        default_model = getattr(settings, "OPENCODE_DEFAULT_MODEL", "")
        return OpenAICompatibleModelProvider(base_url, default_model), True
    else:
        raise ValueError(f"Unsupported AI Provider: '{provider_name}'")


def get_model_provider_for_agent(agent) -> tuple[ModelProvider, bool]:
    """
    Returns a tuple of (ModelProviderInstance, is_real).
    """
    return get_model_provider_by_name(agent.provider)
