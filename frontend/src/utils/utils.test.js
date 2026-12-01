import { describe, expect, it } from 'vitest';
import { extractAuditEntities, transformAuditToVectorResults } from './auditUtils';
import { parseCollectionVectorMetadata, resolveCollectionSearchModes } from './collectionUtils';
import { mapRows, parseCSV, toCsv } from './csvUtils';
import {
  fmtDuration,
  fmtEta,
  formatGenericKeywords,
  normalizeConfidencePct,
  normalizeMatchSources,
  orderPayloadKeys,
  parseUtcTimestamp,
} from './formatters';
import { buildConditionGroups, generateSampleForRule, normalizeConditions } from './ruleUtils';
import { buildAuditExportRows, buildSkuAuditMetadataRows } from './skuExportUtils';

describe('csvUtils', () => {
  it('parses quoted CSV rows and maps aliases', () => {
    const csv = 'title,cost,desc,cat\n"Chicken, Spicy",450,"Hot dish",Food';
    const { headers, rows } = parseCSV(csv);
    expect(headers).toEqual(['title', 'cost', 'desc', 'cat']);
    expect(mapRows(headers, rows)).toEqual([
      { name: 'Chicken, Spicy', price: '450', description: 'Hot dish', category: 'Food' },
    ]);
  });

  it('escapes commas, quotes, and newlines when serializing CSV', () => {
    const serialized = toCsv([{ name: 'Item "A", 1', price: '10' }]);
    expect(serialized).toBe('name,price\n"Item ""A"", 1",10');
  });
});

describe('formatters', () => {
  it('formats durations, ETAs, UTC timestamps, and generic keywords', () => {
    expect(fmtEta(65)).toBe('1m 5s');
    expect(fmtEta(0)).toBe('done');
    expect(fmtDuration(1.5)).toBe('1m 30s');
    expect(parseUtcTimestamp('2026-01-01 10:00:00')?.toISOString()).toBe('2026-01-01T10:00:00.000Z');
    expect(formatGenericKeywords('["Dairy", "Butter"]')).toBe('Dairy, Butter');
    expect(normalizeConfidencePct(0.854)).toBe(85);
    expect(normalizeConfidencePct(92)).toBe(92);
  });

  it('aggregates raw match source counts into Classifier vs Matcher percentages', () => {
    expect(
      normalizeMatchSources([
        { source: 'classifier', count: 3 },
        { source: 'matcher', count: 5 },
        { source: 'hybrid', count: 2 },
      ])
    ).toEqual([
      { source: 'Classifier', count: 3, pct: 30 },
      { source: 'Matcher', count: 7, pct: 70 },
    ]);
  });
});

describe('ruleUtils', () => {
  it('normalizes AND/OR groups and generates matching sample SKU records', () => {
    const normalized = normalizeConditions(
      [
        { condition_type: 'sku_contains', value: 'prawn', negate: 0, operator: 'AND' },
        { condition_type: 'sku_contains', value: 'bun', negate: 1, operator: 'OR' },
      ],
      'AND',
      false
    );
    expect(normalized[0].condition_group).toBe(1);
    expect(normalized[1].condition_group).toBe(2);

    const groups = buildConditionGroups(normalized);
    expect(groups).toHaveLength(2);

    const sample = generateSampleForRule({
      domain: 'food',
      conditions: [normalized[0]],
    });
    expect(sample.sku_name).toContain('prawn');
    expect(sample.domain).toBe('food');
  });
});

describe('auditUtils', () => {
  it('extracts brand/flavor entities and transforms audit candidates into vector results', () => {
    expect(
      extractAuditEntities({
        stage1_nlp: { extracted_brands: ['Anchor'], extracted_flavors: [] },
      })
    ).toEqual([{ id: 'brand-0', label: 'brand: Anchor' }]);

    expect(
      extractAuditEntities({
        final_output: { extracted_flavors: '["Chocolate"]', extracted_brands: ['Milo'] },
      })
    ).toEqual([
      { id: 'flav-0', label: 'flavor: Chocolate' },
      { id: 'brand-0', label: 'brand: Milo' },
    ]);

    const results = transformAuditToVectorResults({
      stage3_cross_encoder: {
        top_candidates: [{ cand_idx: 7, catalog_name: 'Anchor Butter', raw_cross_score: 6.2 }],
      },
    });
    expect(results[0].id).toBe(7);
    expect(results[0].payload.name).toBe('Anchor Butter');
  });

  it('orders Qdrant payload keys deterministically', () => {
    const unordered = {
      basic_type: 'Jelly',
      price: 100,
      zeta: 1,
      name: 'Test',
      db_uid: 'test#occ_1',
      alpha: 2,
      seller_category: 'CAT',
      description: '',
    };
    expect(Object.keys(orderPayloadKeys(unordered))).toEqual([
      'db_uid',
      'name',
      'description',
      'seller_category',
      'price',
      'basic_type',
      'alpha',
      'zeta',
    ]);
  });
});

describe('skuExportUtils', () => {
  it('propagates match_score to tag confidences for Matcher rows when tag confidence is missing', () => {
    const skuRow = {
      id: 's1',
      batch_id: 'b1',
      domain: 'food',
      sku_name: 'Red Bull 250ml',
      basic_type: 'Energy Drink',
      generic_keywords: '["Beverages"]',
      region: 'Western',
      match_source: 'Matcher',
      matched_catalog_name: 'Red Bull 250ml',
      match_score: 0.94,
      basic_type_confidence: null,
      generic_keywords_confidence: 0,
      region_confidence: null,
      confidence: 0.94,
    };

    const exported = buildAuditExportRows([skuRow])[0];
    expect(exported['Basic Type Confidence']).toBe(0.94);
    expect(exported['Generic Keywords Confidence']).toBe(0.94);
    expect(exported['Region Confidence']).toBe(0.94);

    const metadata = Object.fromEntries(buildSkuAuditMetadataRows(skuRow, { isMatcher: true }));
    expect(metadata['Basic Type Confidence']).toBe('94%');
    expect(metadata['Generic Keywords Confidence']).toBe('94%');
    expect(metadata['Region/Cat Confidence']).toBe('94%');
  });
});

describe('collectionUtils', () => {
  it('parses dense and sparse vector metadata into ordered vectors_config strings', () => {
    const bgeMeta = parseCollectionVectorMetadata({
      config: {
        params: {
          vectors: { dense: { size: 1024, distance: 'Cosine' } },
          sparse_vectors: { sparse: {}, bm25: { modifier: 'Idf' } },
        },
      },
    });
    expect(bgeMeta.hasBm25).toBe(true);
    expect(bgeMeta.hasLearnedSparse).toBe(true);
    expect(bgeMeta.vectorsConfig).toBe('dense, 1024, Cosine · bm25 · sparse');

    const jinaMeta = parseCollectionVectorMetadata({
      config: {
        params: {
          vectors: { dense: { size: 1024, distance: 'Cosine' } },
          sparse_vectors: { bm25: { modifier: 'Idf' } },
        },
      },
    });
    expect(jinaMeta.hasBm25).toBe(true);
    expect(jinaMeta.hasLearnedSparse).toBe(false);
    expect(jinaMeta.vectorsConfig).toBe('dense, 1024, Cosine · bm25');
  });

  it('resolves dynamic search modes for Jina vs BGE-M3 and checks collection schema', () => {
    const jinaModes = resolveCollectionSearchModes({
      selectedCollection: { has_sparse_schema: true, has_bm25: true, has_learned_sparse: false },
      hasLearnedSparse: false,
      matcherDomain: 'market',
    });
    expect(jinaModes.map((m) => m.value)).toEqual(['dense', 'lexical', 'hybrid', 'pipeline']);

    const bgeModes = resolveCollectionSearchModes({
      selectedCollection: { has_sparse_schema: true, has_bm25: true, has_learned_sparse: true },
      hasLearnedSparse: true,
      matcherDomain: 'market',
    });
    expect(bgeModes.map((m) => m.value)).toEqual(['dense', 'sparse', 'lexical', 'hybrid', 'pipeline']);

    // If active model supports sparse, but collection schema lacks 'sparse' (unrebuilt), omit 'sparse'
    const mismatchModes = resolveCollectionSearchModes({
      selectedCollection: { has_sparse_schema: true, has_bm25: true, has_learned_sparse: false },
      hasLearnedSparse: true,
      matcherDomain: null,
    });
    expect(mismatchModes.map((m) => m.value)).toEqual(['dense', 'lexical', 'hybrid', 'pipeline']);
    expect(mismatchModes.find((m) => m.value === 'pipeline')?.disabled).toBe(true);
  });
});
