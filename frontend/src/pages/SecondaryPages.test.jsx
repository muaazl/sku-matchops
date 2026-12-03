import React from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { ColorModeProvider } from '../components/common/ColorModeProvider';
import ServerOfflineModal from '../components/common/ServerOfflineModal';
import { ModelStatusButton } from '../components/layout/ModelStatusButton';
import * as requestLogApiService from '../services/requestLogApiService';
import * as systemApiService from '../services/systemApiService';
import Guide from './Guide';
import Requests from './Requests';

vi.mock('../services/requestLogApiService', () => ({
  getApiRequests: vi.fn(),
  getApiRequest: vi.fn(),
}));

vi.mock('../services/systemApiService', () => ({
  checkHealth: vi.fn(),
  getSystemStatus: vi.fn(),
}));

function renderWithQuery(ui) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <ColorModeProvider initialMode="light">
      <QueryClientProvider client={client}>
        <MemoryRouter>{ui}</MemoryRouter>
      </QueryClientProvider>
    </ColorModeProvider>
  );
}

describe('Secondary pages and status widgets', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('renders Requests page, handles errors, filters, and inspects all drawer tabs', async () => {
    requestLogApiService.getApiRequests.mockRejectedValueOnce(new Error('DB offline'));
    renderWithQuery(<Requests />);

    expect(await screen.findByText('DB offline')).toBeTruthy();

    requestLogApiService.getApiRequests.mockResolvedValueOnce([
      {
        id: 'req-1',
        method: 'POST',
        path: '/api/v1/skus/match',
        ip_address: '10.0.0.5',
        status_code: 200,
        duration_ms: 42,
        created_at: '2026-01-01T12:00:00Z',
      },
    ]);
    requestLogApiService.getApiRequest.mockResolvedValue({
      id: 'req-1',
      headers_json: JSON.stringify({ 'content-type': 'application/json' }),
      query_params_json: JSON.stringify({ domain: 'food' }),
      payload_json_redacted: '{"sku":"Rice"}',
      response_json: '{"status":"ok"}',
    });

    fireEvent.click(screen.getByRole('button', { name: 'Retry' }));
    expect(await screen.findByText('/api/v1/skus/match')).toBeTruthy();

    // Open inspector drawer and visit all tabs
    fireEvent.click(screen.getByRole('button', { name: 'View request details' }));
    expect(await screen.findByText('Request Inspector')).toBeTruthy();

    fireEvent.click(screen.getByRole('tab', { name: 'Headers' }));
    expect(await screen.findByText('content-type')).toBeTruthy();

    fireEvent.click(screen.getByRole('tab', { name: 'Query Params' }));
    expect(await screen.findByText('domain')).toBeTruthy();

    fireEvent.click(screen.getByRole('tab', { name: 'Payload (Body)' }));
    expect(await screen.findByText(/"sku": "Rice"/)).toBeTruthy();

    fireEvent.click(screen.getByRole('tab', { name: 'Response' }));
    expect(await screen.findByText(/"status": "ok"/)).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: 'Close drawer' }));

    // Filter to empty state and clear filters
    requestLogApiService.getApiRequests.mockResolvedValueOnce([]);
    fireEvent.change(screen.getByLabelText('Filter requests by path'), { target: { value: '/missing' } });
    expect(await screen.findByText('No API requests found')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Clear request filters' }));
    expect(screen.getByLabelText('Filter requests by path').value).toBe('');
  });

  it('renders Guide page with examples, outlets, and status glossary', () => {
    renderWithQuery(<Guide />);
    expect(screen.getByText('How a SKU gets tagged')).toBeTruthy();
    expect(screen.getByRole('table', { name: 'tagging examples' })).toBeTruthy();
  });

  it('renders ServerOfflineModal on failed health check and recovers on retry', async () => {
    systemApiService.checkHealth.mockRejectedValueOnce(new Error('Network down'));
    renderWithQuery(<ServerOfflineModal />);

    expect(await screen.findByText('Server is Offline')).toBeTruthy();

    systemApiService.checkHealth.mockResolvedValueOnce({ status: 'ok' });
    fireEvent.click(screen.getByRole('button', { name: /Retry Connection/i }));

    await waitFor(() => {
      expect(screen.queryByText('Server is Offline')).toBeNull();
    });
  });

  it('renders ModelStatusButton loading, loaded, and action states with consistent sizing', () => {
    const onLoadModels = vi.fn();
    const { rerender } = render(
      <ColorModeProvider initialMode="light">
        <ModelStatusButton isLoading isLoaded={false} onLoadModels={onLoadModels} />
      </ColorModeProvider>
    );
    const loadingEl = screen.getByRole('status');
    expect(loadingEl.textContent).toMatch(/Loading Models/);
    const loadingStyle = window.getComputedStyle(loadingEl);

    rerender(
      <ColorModeProvider initialMode="light">
        <ModelStatusButton isLoading={false} isLoaded onLoadModels={onLoadModels} />
      </ColorModeProvider>
    );
    const loadedEl = screen.getByRole('status');
    expect(loadedEl.textContent).toContain('Models Loaded');
    const loadedStyle = window.getComputedStyle(loadedEl);

    rerender(
      <ColorModeProvider initialMode="light">
        <ModelStatusButton isLoading={false} isLoaded={false} onLoadModels={onLoadModels} />
      </ColorModeProvider>
    );
    const actionEl = screen.getByRole('button', { name: 'Load Models' });
    const actionStyle = window.getComputedStyle(actionEl);

    for (const style of [loadingStyle, loadedStyle, actionStyle]) {
      expect(style.height).toBe('36px');
      expect(style.minWidth).toBe('172px');
      expect(style.borderRadius).toBe('6px');
      expect(style.fontSize).toBe(actionStyle.fontSize);
    }

    fireEvent.click(actionEl);
    expect(onLoadModels).toHaveBeenCalledTimes(1);
  });
});
