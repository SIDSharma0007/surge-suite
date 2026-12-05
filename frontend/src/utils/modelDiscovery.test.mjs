import assert from 'node:assert/strict';
import test from 'node:test';
import {
  filterVerifiedFreeModels,
  formatContextWindow,
  formatModelOptionLabel,
  resolveSelectedModelAfterDiscovery,
  getEmptyDropdownPlaceholder,
  getProviderDisplayName,
} from './modelDiscovery.js';

test('filterVerifiedFreeModels strictly excludes paid, unverified, negative-priced, and duplicate models', () => {
  const input = [
    {
      id: 'meta-llama/llama-4-scout:free',
      display_name: 'Meta: Llama 4 Scout (free)',
      is_free: true,
      pricing: { prompt: '0', completion: '0' },
    },
    {
      id: 'meta-llama/llama-4-scout:free', // duplicate
      display_name: 'Duplicate',
      is_free: true,
      pricing: { prompt: '0', completion: '0' },
    },
    {
      id: 'openai/gpt-4o',
      display_name: 'GPT-4o',
      is_free: false,
      pricing: { prompt: '0.0000025', completion: '0.00001' },
    },
    {
      id: 'sneaky/paid-with-flag',
      display_name: 'Sneaky Paid',
      is_free: true,
      pricing: { prompt: '0.000001', completion: '0' },
    },
    {
      id: 'openrouter/auto',
      display_name: 'Dynamic Router',
      is_free: true,
      pricing: { prompt: '-1', completion: '-1' },
    },
    {
      id: 'unverified/missing-flag',
      display_name: 'Unverified',
    },
    null,
    { id: '', is_free: true },
  ];

  const result = filterVerifiedFreeModels(input);
  assert.equal(result.length, 1);
  assert.equal(result[0].id, 'meta-llama/llama-4-scout:free');
  assert.equal(result[0].display_name, 'Meta: Llama 4 Scout (free)');
});

test('formatContextWindow and formatModelOptionLabel render human-readable names', () => {
  assert.equal(formatContextWindow(1048576), '1M ctx');
  assert.equal(formatContextWindow(131072), '128K ctx');
  assert.equal(formatContextWindow(null), null);

  assert.equal(
    formatModelOptionLabel({
      id: 'gemini-3.8-flash',
      display_name: 'Gemini 3.8 Flash',
      context_length: 1048576,
    }),
    'Gemini 3.8 Flash (1M ctx)'
  );
  assert.equal(
    formatModelOptionLabel({
      id: 'meta/llama-3.3-70b-instruct',
      display_name: 'Meta: Llama 3.3 70B Instruct',
      context_length: null,
    }),
    'Meta: Llama 3.3 70B Instruct'
  );
});

test('resolveSelectedModelAfterDiscovery handles provider switching, preservation, and stale saved models', () => {
  const models = [
    { id: 'gemini-3.8-flash', display_name: 'Gemini 3.8 Flash', is_free: true },
    { id: 'gemma-3-27b-it', display_name: 'Gemma 3 27B IT', is_free: true },
  ];

  // Switching provider selects first verified free model
  const switched = resolveSelectedModelAfterDiscovery(models, 'dev-mock', {
    isProviderSwitch: true,
    savedWorkspaceProvider: 'simulated',
    savedWorkspaceModel: 'dev-mock',
    selectedProvider: 'gemini',
  });
  assert.deepEqual(switched, { nextModel: 'gemini-3.8-flash', savedModelUnavailable: false });

  // Preserves saved verified free model on initial load
  const preserved = resolveSelectedModelAfterDiscovery(models, 'gemma-3-27b-it', {
    isProviderSwitch: false,
    savedWorkspaceProvider: 'gemini',
    savedWorkspaceModel: 'gemma-3-27b-it',
    selectedProvider: 'gemini',
  });
  assert.deepEqual(preserved, { nextModel: 'gemma-3-27b-it', savedModelUnavailable: false });

  // Flags paid/deprecated saved model without injecting it into dropdown
  const stale = resolveSelectedModelAfterDiscovery(models, 'gemini-2.5-pro', {
    isProviderSwitch: false,
    savedWorkspaceProvider: 'gemini',
    savedWorkspaceModel: 'gemini-2.5-pro',
    selectedProvider: 'gemini',
  });
  assert.deepEqual(stale, { nextModel: '', savedModelUnavailable: true });

  // Handles empty catalog gracefully
  const empty = resolveSelectedModelAfterDiscovery([], '', {
    isProviderSwitch: true,
    selectedProvider: 'openai',
  });
  assert.deepEqual(empty, { nextModel: '', savedModelUnavailable: false });
});

test('getEmptyDropdownPlaceholder and getProviderDisplayName return clear UX text', () => {
  assert.equal(getEmptyDropdownPlaceholder('ok', true), 'Loading verified free models...');
  assert.equal(getEmptyDropdownPlaceholder('api_key_required', false), 'API key required to discover models');
  assert.equal(getEmptyDropdownPlaceholder('no_free_models', false), 'No verified free models available');
  assert.equal(getEmptyDropdownPlaceholder('rate_limited', false), 'Rate limited — click Refresh to retry');

  assert.equal(getProviderDisplayName('openrouter'), 'OpenRouter');
  assert.equal(
    getProviderDisplayName('gemini', { gemini: { display_name: 'Google AI Studio / Gemini' } }),
    'Google AI Studio / Gemini'
  );
});
