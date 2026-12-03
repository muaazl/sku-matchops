import React from 'react';
import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, within } from '@testing-library/react';
import { ColorModeProvider } from '../common/ColorModeProvider';
import AuditTelemetryView from './AuditTelemetryView';
import { TemplateSuggestionsCard } from './TemplateSuggestionsCard';

const CLASSIFIER_TRACE = {
  input: { sku_name: 'Devilled Prawns', domain: 'food', task: 'classifier', price: 1200, category: 'Seafood', description: 'Spicy prawns' },
  stage1_nlp: {
    clean_input: 'devilled prawns',
    extracted_brands: ['Ocean'],
    extracted_flavors: ['Prawn'],
    extracted_weights: { value: 250, unit: 'g', physical_form: 'solid' },
    food_suffix_added: '',
  },
  stage2_basic_type_classification: {
    predicted_basic_type: 'Curry',
    confidence: 0.91,
    status: 'AUTO',
    source: 'trained',
    top_candidates: [{ basic_type: 'Curry', score: 0.91 }],
  },
  stage3_generic_keywords_classification: {
    considered_keywords: [
      { tag: 'Seafood', source: 'rule', base_score: 0.9, rerank_score: 0.95, is_selected: true, prune_reason: '' },
      { tag: 'Dessert', source: 'vector', base_score: 0.2, rerank_score: 0.1, is_selected: false, prune_reason: 'Below threshold' },
    ],
  },
  stage4_third_tag_classification: {
    tag_label: 'Region',
    suggested_tag: 'Sri Lankan',
    confidence: 0.88,
    status: 'AUTO',
    source: 'trained',
    top_candidates: [{ tag: 'Sri Lankan', score: 0.88 }],
  },
  stage5_rules_engine: {
    rules_applied_count: 1,
    rules_applied: [{ rule_id: 'r1', description: 'Add Seafood', changes: ['+Seafood'] }],
  },
  final_output: {
    basic_type_confidence: 0.91,
    basic_type_status: 'AUTO',
    region_confidence: 0.88,
    region_status: 'AUTO',
    suggested_basic_type: 'Curry',
    suggested_generic_keywords: 'Seafood',
    suggested_region: 'Sri Lankan',
  },
};

describe('Interactive Audit and Template views', () => {
  it('renders AuditTelemetryView across classifier, matcher, and pipeline tabs', () => {
    const onBack = vi.fn();
    const { rerender } = render(
      <ColorModeProvider initialMode="light">
        <AuditTelemetryView auditTrace={CLASSIFIER_TRACE} task="classifier" onBack={onBack} />
      </ColorModeProvider>
    );

    expect(screen.getByText('Devilled Prawns')).toBeTruthy();
    fireEvent.click(screen.getByRole('tab', { name: /2\. Keywords Considered Pool/i }));
    expect(within(screen.getByRole('table')).getByText('Seafood')).toBeTruthy();
    fireEvent.change(screen.getByLabelText('Filter keywords'), { target: { value: 'Dessert' } });
    expect(screen.getByText('Dessert')).toBeTruthy();

    fireEvent.click(screen.getByRole('tab', { name: /3\. Candidate Basic Types/i }));
    expect(screen.getAllByText('Candidate Scores:')).toHaveLength(2);
    expect(screen.getByText('Basic Type Candidates')).toBeTruthy();

    fireEvent.click(screen.getByRole('tab', { name: /4\. Raw API JSON Inspector/i }));
    expect(screen.getByText(/"predicted_basic_type": "Curry"/)).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: /Back to Interactive Execution/i }));
    expect(onBack).toHaveBeenCalledTimes(1);

    // Matcher mode
    rerender(
      <ColorModeProvider initialMode="light">
        <AuditTelemetryView
          auditTrace={{
            ...CLASSIFIER_TRACE,
            input: { sku_name: 'Butter 200g', domain: 'market', task: 'matcher' },
            stage2_candidate_retrieval: { search_strategy: 'Exact Match', total_candidates_found: 2 },
            stage3_cross_encoder: { top_candidates: [{ cand_idx: 1, catalog_name: 'Anchor Butter 200g', raw_cross_score: 5.5, final_score: 0.96 }] },
            stage4_logic_gates: [{ gate: 'Weight Check', passed: true, note: '200g == 200g' }],
            final_output: { matched_catalog_name: 'Anchor Butter 200g', score: 0.96, status: 'High Confidence', suggested_basic_type: 'Butter', suggested_generic_keywords: 'Dairy', suggested_region: 'Dairy' },
          }}
          task="matcher"
          onBack={onBack}
        />
      </ColorModeProvider>
    );
    expect(screen.getByText('Anchor Butter 200g')).toBeTruthy();
    fireEvent.click(screen.getByRole('tab', { name: /2\. Candidates/i }));
    fireEvent.click(screen.getByRole('tab', { name: /3\. Logic Gates/i }));
    fireEvent.click(screen.getByRole('tab', { name: /4\. Raw API JSON/i }));

    // Pipeline mode with escalation
    rerender(
      <ColorModeProvider initialMode="light">
        <AuditTelemetryView
          auditTrace={{
            ...CLASSIFIER_TRACE,
            input: { sku_name: 'Novel Item', domain: 'food', task: 'pipeline' },
            stage6_escalation: {
              escalated: true,
              escalation_reason: 'Low confidence',
              escalation_winner: 'Classifier',
              classifier_basic_type: 'Curry',
              classifier_basic_type_confidence: 0.85,
              classifier_generic_keywords: 'Seafood',
              classifier_region: 'Sri Lankan',
            },
            stage7_template_enrichment: { notes: 'Enriched via template' },
            stage8_rules_engine: { rules_applied: [] },
          }}
          task="pipeline"
          onBack={onBack}
        />
      </ColorModeProvider>
    );
    fireEvent.click(screen.getByRole('tab', { name: /4\. Classifier Fallback/i }));
    expect(screen.getByText(/Classifier Fallback Telemetry/)).toBeTruthy();
    fireEvent.click(screen.getByRole('tab', { name: /5\. Template & Rules Engine/i }));
    expect(screen.getByText('Enriched via template')).toBeTruthy();
  });

  it('renders TemplateSuggestionsCard loading, error, unmatched, and matched states', () => {
    const { rerender, container } = render(<TemplateSuggestionsCard loading />);
    expect(screen.getByText(/Searching for matching template SKU/i)).toBeTruthy();

    rerender(<TemplateSuggestionsCard loading={false} error="Timed out" />);
    expect(screen.getByText(/Timed out/)).toBeTruthy();

    rerender(<TemplateSuggestionsCard loading={false} suggestions={{ matched: false }} />);
    expect(container.firstChild).toBeNull();

    rerender(
      <TemplateSuggestionsCard
        loading={false}
        suggestions={{
          matched: true,
          base_sku: 'Coca Cola 500ml',
          base_entity: 'Cola',
          new_entity: 'Zero',
          suggested_basic_type: 'Soft Drink',
          basic_type_info: { status: 'fuzzy_snapped', original: 'Soda' },
          generic_keywords_info: [
            { suggested: 'Beverages', status: 'exact_dictionary_match' },
            { suggested: 'Zero Sugar', status: 'new_unregistered', original: 'zero sugar' },
          ],
        }}
      />
    );
    expect(screen.getByText('Coca Cola 500ml')).toBeTruthy();
    expect(screen.getByText(/Fuzzy Snapped/)).toBeTruthy();
    expect(screen.getByText('Zero Sugar')).toBeTruthy();
  });
});
