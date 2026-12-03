import React from 'react';
import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { ColorModeProvider } from '../common/ColorModeProvider';
import { SingleBatchPreview } from './SingleBatchPreview';

function buildPreviewData(count = 12) {
  return {
    source: 'csv',
    domain: 'food',
    task: 'pipeline',
    rows: Array.from({ length: count }, (_, i) => ({
      name: `SKU Item ${i + 1}`,
      category: i === 0 ? 'Snacks' : '',
      price: i === 0 ? '450.5' : i === 1 ? '' : 'invalid',
      description: i === 0 ? 'Crispy snack' : '',
    })),
  };
}

describe('SingleBatchPreview', () => {
  it('renders rows, formats prices, paginates, and dispatches start/cancel', () => {
    const onJobNameChange = vi.fn();
    const onDomainChange = vi.fn();
    const onTaskChange = vi.fn();
    const onCancel = vi.fn();
    const onStart = vi.fn();

    render(
      <ColorModeProvider initialMode="light">
        <SingleBatchPreview
          previewData={buildPreviewData(12)}
          jobName="batch_01"
          onJobNameChange={onJobNameChange}
          onDomainChange={onDomainChange}
          onTaskChange={onTaskChange}
          isCreatingBatch={false}
          onCancel={onCancel}
          onStart={onStart}
        />
      </ColorModeProvider>
    );

    expect(screen.getByText('SKU Item 1')).toBeTruthy();
    expect(screen.getByText('450.50')).toBeTruthy();
    expect(screen.getByText('0.00')).toBeTruthy();
    expect(screen.getAllByText('invalid').length).toBeGreaterThan(0);
    expect(screen.queryByText('SKU Item 11')).toBeNull();

    // Advance page
    fireEvent.click(screen.getByRole('button', { name: /go to next page/i }));
    expect(screen.getByText('SKU Item 11')).toBeTruthy();

    // Change job name and submit
    fireEvent.change(screen.getByLabelText(/Job \/ Sheet Name/i), { target: { value: 'batch_02' } });
    expect(onJobNameChange).toHaveBeenCalledWith('batch_02');

    fireEvent.click(screen.getByRole('button', { name: /Start Processing/i }));
    expect(onStart).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getByRole('button', { name: 'Back' }));
    expect(onCancel).toHaveBeenCalledTimes(1);
  });

  it('shows validation state for blank jobName, chip fallbacks, and loading state', () => {
    render(
      <ColorModeProvider initialMode="dark">
        <SingleBatchPreview
          previewData={buildPreviewData(2)}
          jobName="   "
          onJobNameChange={vi.fn()}
          isCreatingBatch
          onCancel={vi.fn()}
          onStart={vi.fn()}
        />
      </ColorModeProvider>
    );

    expect(screen.getByText('Job name is required')).toBeTruthy();
    expect(screen.getByText('Domain: food')).toBeTruthy();
    expect(screen.getByText('Task: pipeline')).toBeTruthy();
    const startBtn = screen.getByRole('button', { name: /Starting\.\.\./i });
    expect(startBtn.disabled).toBe(true);
    expect(screen.getByRole('button', { name: 'Back' }).disabled).toBe(true);
  });
});
