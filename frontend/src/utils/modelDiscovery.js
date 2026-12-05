/**
 * Frontend helpers for dynamic AI model discovery and strict free-model filtering.
 */

export const PROVIDER_DISPLAY_NAMES = {
  simulated: 'Simulated',
  gemini: 'Google AI Studio / Gemini',
  openrouter: 'OpenRouter',
  groq: 'Groq',
  nvidia_nim: 'NVIDIA NIM',
  openai: 'OpenAI',
  anthropic: 'Anthropic',
  openclaw: 'OpenClaw',
  opencode: 'OpenCode',
};

/**
 * Resolve a human-readable display name for a provider, preferring backend registry metadata.
 */
export function getProviderDisplayName(providerId, registry = null) {
  if (!providerId) return 'Unknown';
  const normalized = String(providerId).trim().toLowerCase();
  if (registry && registry[normalized]?.display_name) {
    return registry[normalized].display_name;
  }
  return PROVIDER_DISPLAY_NAMES[normalized] || providerId;
}

/**
 * Defense-in-depth client guard ensuring ONLY verified completely free models
 * can ever enter the AI Settings dropdown.
 */
export function filterVerifiedFreeModels(models) {
  if (!Array.isArray(models)) return [];
  const seen = new Set();
  const verified = [];

  for (const model of models) {
    if (!model || typeof model !== 'object') continue;
    const id = typeof model.id === 'string' ? model.id.trim() : '';
    if (!id || seen.has(id)) continue;

    // Strictly require explicit free verification flag
    if (model.is_free !== true) continue;

    // Double-check pricing metadata if present (reject any non-zero or negative price)
    if (model.pricing && typeof model.pricing === 'object') {
      const promptNum = Number(model.pricing.prompt);
      const completionNum = Number(model.pricing.completion);
      if (
        Number.isNaN(promptNum) ||
        Number.isNaN(completionNum) ||
        promptNum !== 0 ||
        completionNum !== 0
      ) {
        continue;
      }
    }

    seen.add(id);
    verified.push({
      ...model,
      id,
      display_name: (typeof model.display_name === 'string' && model.display_name.trim())
        ? model.display_name.trim()
        : id,
    });
  }

  return verified;
}

/**
 * Format a context window token count into a concise badge string (e.g. "128K ctx", "1M ctx").
 */
export function formatContextWindow(tokens) {
  if (typeof tokens !== 'number' || !Number.isFinite(tokens) || tokens <= 0) {
    return null;
  }
  if (tokens >= 1_000_000) {
    const m = tokens / 1_000_000;
    const rounded = Math.abs(m - Math.round(m)) < 0.05 ? Math.round(m) : Number(m.toFixed(1));
    return `${rounded}M ctx`;
  }
  if (tokens >= 1_000) {
    const k = Math.round(tokens / 1_024);
    return `${k}K ctx`;
  }
  return `${tokens} ctx`;
}

/**
 * Format a meaningful human-readable label for dropdown options while keeping
 * model.id as the exact option value sent to the backend.
 */
export function formatModelOptionLabel(model) {
  if (!model || typeof model !== 'object') return '';
  const baseName = (typeof model.display_name === 'string' && model.display_name.trim())
    ? model.display_name.trim()
    : model.id;
  const ctx = formatContextWindow(model.context_length);
  return ctx ? `${baseName} (${ctx})` : baseName;
}

/**
 * Decide which model should be selected in the dropdown after a dynamic discovery fetch.
 *
 * - Never injects an unverified/paid/stale model into the dropdown.
 * - Preserves the workspace's existing selection if it is present in the verified free catalog.
 * - Automatically selects the first verified free model when the user switches providers.
 * - Flags `savedModelUnavailable` when the workspace's saved model for the current provider
 *   is not in the verified free catalog.
 */
export function resolveSelectedModelAfterDiscovery(
  verifiedModels,
  currentModel,
  {
    isProviderSwitch = false,
    savedWorkspaceModel = '',
    savedWorkspaceProvider = '',
    selectedProvider = '',
  } = {}
) {
  const safeModels = filterVerifiedFreeModels(verifiedModels);
  const modelIds = new Set(safeModels.map((m) => m.id));
  const matchesSavedProvider =
    Boolean(savedWorkspaceProvider) && savedWorkspaceProvider === selectedProvider;

  if (safeModels.length === 0) {
    return {
      nextModel: '',
      savedModelUnavailable: Boolean(
        !isProviderSwitch && matchesSavedProvider && savedWorkspaceModel
      ),
    };
  }

  if (isProviderSwitch) {
    return {
      nextModel: safeModels[0].id,
      savedModelUnavailable: false,
    };
  }

  if (currentModel && modelIds.has(currentModel)) {
    return {
      nextModel: currentModel,
      savedModelUnavailable: false,
    };
  }

  if (matchesSavedProvider && savedWorkspaceModel && !modelIds.has(savedWorkspaceModel)) {
    return {
      nextModel: '',
      savedModelUnavailable: true,
    };
  }

  return {
    nextModel: safeModels[0].id,
    savedModelUnavailable: false,
  };
}

/**
 * Returns contextual placeholder text for the model dropdown when loading or empty.
 */
export function getEmptyDropdownPlaceholder(status, loading = false) {
  if (loading) return 'Loading verified free models...';
  switch (status) {
    case 'api_key_required':
      return 'API key required to discover models';
    case 'no_free_models':
      return 'No verified free models available';
    case 'rate_limited':
      return 'Rate limited — click Refresh to retry';
    case 'provider_unavailable':
      return 'Provider unavailable — click Refresh to retry';
    case 'error':
      return 'Failed to load models — click Refresh to retry';
    default:
      return 'No verified free models available';
  }
}
