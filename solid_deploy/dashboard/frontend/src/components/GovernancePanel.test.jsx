import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { GovernancePanel } from './GovernancePanel.jsx';
import { api } from '../lib/api.js';

// DOM cleanup between tests is wired globally in src/tests/setup.js —
// without it, a later test's query can match a stale element left by an
// earlier test's render(), and events fired on it silently do nothing.

vi.mock('../lib/api.js', () => ({
  api: {
    listPods: vi.fn(),
    podDetail: vi.fn(),
    scopeRequirements: vi.fn(),
    scopePreview: vi.fn(),
  },
}));

function renderWithClient(ui) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
}

const POD_A = {
  subject_id: 'persona_pos_000',
  webid: 'https://patient-persona_pos_000.css-instance-0.example.org/profile/card#me',
  instance_index: 0,
  consent_signature_valid_at_load: true,
  consent: { scope: ['read:imaging-slice', 'participation-log:append-only'] },
  resource_urls: {
    'webid.jsonld': 'http://localhost:3000/persona_pos_000/webid.jsonld',
  },
};

beforeEach(() => {
  vi.clearAllMocks();
  api.listPods.mockResolvedValue([{ subject_id: 'persona_pos_000' }]);
  api.podDetail.mockResolvedValue(POD_A);
  api.scopeRequirements.mockResolvedValue({
    required_by_primitive: { FL: 'read:imaging-slice' },
    declared_primitives: ['FL', 'DP-C', 'TEE'],
    required_for_this_card: ['read:imaging-slice'],
  });
});

describe('GovernancePanel', () => {
  it('shows the required scope for the card and the selected subject', async () => {
    renderWithClient(<GovernancePanel />);
    await waitFor(() => expect(api.podDetail).toHaveBeenCalled());
    expect(await screen.findByText('FL, DP-C, TEE', { exact: false })).toBeTruthy();
  });

  it('renders the live resource link once a pod has been populated', async () => {
    renderWithClient(<GovernancePanel />);
    const link = await screen.findByRole('link', { name: 'webid.jsonld' });
    expect(link).toHaveAttribute('href', POD_A.resource_urls['webid.jsonld']);
  });

  it('calls scope-preview with the currently-toggled scope and shows an inclusion verdict', async () => {
    api.scopePreview.mockResolvedValue({
      subject_id: 'persona_pos_000',
      included: true,
      firings: [],
      findings: [],
    });
    renderWithClient(<GovernancePanel />);

    // The button becomes enabled as soon as a subject is selected, which
    // can happen *before* that subject's consent.scope has loaded and
    // synced into the checkboxes — wait for a checkbox to actually reflect
    // the loaded scope, not just for the button to be clickable.
    const checkbox = await screen.findByRole('checkbox', { name: /read:imaging-slice/ });
    await waitFor(() => expect(checkbox).toBeChecked());
    fireEvent.click(screen.getByText('Check governance gate'));

    await waitFor(() => expect(api.scopePreview).toHaveBeenCalled());
    const [subjectId, scope] = api.scopePreview.mock.calls[0];
    expect(subjectId).toBe('persona_pos_000');
    expect(scope).toEqual(expect.arrayContaining(['read:imaging-slice', 'participation-log:append-only']));

    expect(await screen.findByText('✓ Included')).toBeTruthy();
  });

  it('unchecking the required grant and re-checking shows an exclusion verdict with SOLID-SCOPE-001', async () => {
    api.scopePreview.mockResolvedValue({
      subject_id: 'persona_pos_000',
      included: false,
      firings: ['SOLID-SCOPE-001'],
      findings: [{
        rule_id: 'SOLID-SCOPE-001',
        severity: 'RED',
        name: 'Consent scope does not cover declared architecture',
        detail: "Pod persona_pos_000 consent.scope=[...] does not grant: FL requires 'read:imaging-slice'.",
        references: [],
      }],
    });
    renderWithClient(<GovernancePanel />);

    await waitFor(() => expect(screen.getByText('Check governance gate')).not.toBeDisabled());

    // "read:imaging-slice" also appears in the explainer paragraph above
    // the checkboxes (as part of req.required_for_this_card) — find the
    // one that's actually inside a checkbox <label>.
    const label = screen.getAllByText('read:imaging-slice')
      .map((el) => el.closest('label'))
      .find(Boolean);
    const checkbox = label.querySelector('input[type="checkbox"]');
    await waitFor(() => expect(checkbox).toBeChecked()); // synced from consent.scope
    fireEvent.click(checkbox); // untoggle the required grant
    expect(checkbox).not.toBeChecked();

    fireEvent.click(screen.getByText('Check governance gate'));

    await waitFor(() => expect(api.scopePreview).toHaveBeenCalled());
    const [, scope] = api.scopePreview.mock.calls[0];
    expect(scope).not.toContain('read:imaging-slice');

    expect(await screen.findByText('✗ Excluded')).toBeTruthy();
    expect(await screen.findByText('SOLID-SCOPE-001')).toBeTruthy();
  });
});
