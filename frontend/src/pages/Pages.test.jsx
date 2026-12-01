import React from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { SnackbarProvider } from 'notistack';
import { ColorModeProvider } from '../components/common/ColorModeProvider';
import * as catalogApiService from '../services/catalogApiService';
import * as interactiveApiService from '../services/interactiveApiService';
import * as jobApiService from '../services/jobApiService';
import * as ruleApiService from '../services/ruleApiService';
import * as skuApiService from '../services/skuApiService';
import * as vectorDbApiService from '../services/vectorDbApiService';
import CatalogSearch from './CatalogSearch';
import Collections from './Collections';
import Interactive from './Interactive';
import Jobs from './Jobs';
import ProcessSKUs from './ProcessSKUs';
import RulesEngine from './RulesEngine';
import SkuResults from './SkuResults';

vi.mock('../services/catalogApiService', () => ({
  searchCatalog: vi.fn(),
  buildCatalogCache: vi.fn(),
  checkCatalogSync: vi.fn(),
  getCatalogSummaryStats: vi.fn(),
  refreshCatalog: vi.fn(),
}));

vi.mock('../services/ruleApiService', () => ({
  getRules: vi.fn(),
  saveRule: vi.fn(),
  reorderRules: vi.fn(),
  testRule: vi.fn(),
  deleteRule: vi.fn(),
}));

vi.mock('../services/batchApiService', () => ({
  createBatch: vi.fn(),
  fetchMerchantSkus: vi.fn(),
  getBatch: vi.fn(),
}));

vi.mock('../services/interactiveApiService', () => ({
  runInteractiveSingle: vi.fn(),
  getTemplateSuggestions: vi.fn(async () => ({ matched: false })),
  runInteractiveAudit: vi.fn(),
  rerunInteractiveRules: vi.fn(),
}));

vi.mock('../services/jobApiService', () => ({
  getJobs: vi.fn(),
  getJob: vi.fn(),
  cancelJob: vi.fn(),
  retryJob: vi.fn(),
  subscribeJobsStream: vi.fn(() => () => {}),
  subscribeJobDetailStream: vi.fn(() => () => {}),
}));

vi.mock('../services/skuApiService', () => ({
  getProcessedSkus: vi.fn(),
}));

vi.mock('../services/vectorDbApiService', () => ({
  getCollections: vi.fn(),
  getCollection: vi.fn(),
  searchCollection: vi.fn(),
}));

const MOCK_RULE = {
  rule_id: '10',
  domain: 'food',
  priority: 10,
  description: 'Seafood rule',
  reasoning: 'Tag seafood',
  condition_logic: 'AND',
  is_active: 1,
  conditions: [
    { condition_group: 1, operator: 'AND', condition_type: 'sku_contains', value: 'prawn', negate: 0 },
    {
      condition_group: 1,
      operator: 'AND',
      condition_type: 'generic_keywords_contains',
      value: 'Short Eats',
      negate: 1,
    },
  ],
  actions: [{ action_type: 'add_generic_keyword', value: 'Seafood' }],
};

function renderPage(ui) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <ColorModeProvider initialMode="dark">
      <QueryClientProvider client={client}>
        <MemoryRouter>
          <SnackbarProvider>{ui}</SnackbarProvider>
        </MemoryRouter>
      </QueryClientProvider>
    </ColorModeProvider>
  );
}

describe('Pages', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    catalogApiService.searchCatalog.mockResolvedValue({
      total: 1,
      results: [
        {
          id: 1,
          domain: 'market',
          name: 'Organic Whole Milk 1 Gallon',
          category: 'Dairy',
          brand: 'Horizon',
          flavor: 'Plain',
          basic_type: 'milk',
          price: 5.99,
          row_hash: 'hash123',
        },
      ],
    });
    catalogApiService.getCatalogSummaryStats.mockResolvedValue({
      total_items: 100,
      unique_brands: 20,
    });
  });

  describe('CatalogSearch', () => {
    it('renders search input and domain tabs', async () => {
      renderPage(<CatalogSearch />);
      expect(screen.getByPlaceholderText(/Search Catalog SKUs/i)).toBeTruthy();
      expect(screen.getByRole('tab', { name: /Market Domain/i })).toBeTruthy();
      expect(screen.getByRole('tab', { name: /Food Domain/i })).toBeTruthy();
    });

    it('displays search results in the catalog table', async () => {
      renderPage(<CatalogSearch />);
      await waitFor(() => {
        expect(screen.getByText('Organic Whole Milk 1 Gallon')).toBeTruthy();
        expect(screen.getByText('Horizon')).toBeTruthy();
        expect(screen.getByText('Dairy')).toBeTruthy();
      });
    });

    it('filters catalog when typing into the search input', async () => {
      renderPage(<CatalogSearch />);
      const searchInput = screen.getByPlaceholderText(/Search Catalog SKUs/i);
      fireEvent.change(searchInput, { target: { value: 'Organic' } });

      await waitFor(() => {
        expect(catalogApiService.searchCatalog).toHaveBeenCalled();
      });
    });

    it('requests canonical dataset ids for dictionary and mapping cards', async () => {
      catalogApiService.getCatalogSummaryStats.mockResolvedValue({
        catalog: 10,
        generic_keywords: 5,
        basic_type: 4,
        category: 3,
        brands: 2,
        basic_type_generic_keywords_map: 6,
      });

      renderPage(<CatalogSearch />);

      for (const [label, expectedDataset] of [
        ['Generic Keywords', 'generic_keywords'],
        ['Basic Type', 'basic_type'],
        ['Basic Type - Generic Keywords Map', 'basic_type_generic_keywords_map'],
      ]) {
        fireEvent.click(screen.getAllByText(label)[0]);
        await waitFor(() => {
          expect(catalogApiService.searchCatalog).toHaveBeenCalledWith(
            expect.objectContaining({ dataset: expectedDataset })
          );
        });
      }
    });
  });

  describe('RulesEngine', () => {
    it('supports per-condition AND/OR operators, NOT toggles, and removes deprecated actions', async () => {
      ruleApiService.getRules.mockResolvedValue([MOCK_RULE]);
      ruleApiService.saveRule.mockResolvedValue({ rule_id: '10' });

      renderPage(<RulesEngine />);

      const editBtn = await screen.findByLabelText('Edit rule');
      fireEvent.click(editBtn);

      expect(await screen.findByText('Rule summary')).toBeTruthy();

      const opGroup = screen.getByRole('group', { name: /Condition 2 operator/i });
      expect(within(opGroup).getByRole('button', { name: 'AND' })).toBeTruthy();
      fireEvent.click(within(opGroup).getByRole('button', { name: 'OR' }));

      expect(await screen.findByText(/OR — alternative match/i)).toBeTruthy();

      const actionSelect = screen.getByText('Add Generic Keyword');
      fireEvent.mouseDown(actionSelect);
      const listbox = await screen.findByRole('listbox');
      expect(within(listbox).getByText('Set Basic Type')).toBeTruthy();
      expect(within(listbox).queryByText(/set_visibility|Set Visibility/i)).toBeNull();
      expect(within(listbox).queryByText(/normalize_sku|Normalize SKU/i)).toBeNull();

      fireEvent.click(within(listbox).getByText('Set Basic Type'));
      fireEvent.click(screen.getByRole('button', { name: 'Save rule' }));

      await waitFor(() => {
        expect(ruleApiService.saveRule).toHaveBeenCalledTimes(1);
      });
      const savedPayload = ruleApiService.saveRule.mock.calls[0][0];
      expect(savedPayload.conditions[0].operator).toBe('AND');
      expect(savedPayload.conditions[0].condition_group).toBe(1);
      expect(savedPayload.conditions[1].operator).toBe('OR');
      expect(savedPayload.conditions[1].condition_group).toBe(2);
      expect(savedPayload.conditions[1].negate).toBe(1);
      expect(savedPayload.actions[0].action_type).toBe('set_basic_type');
    });
  });

  describe('ProcessSKUs', () => {
    it('enables portal fetch with Merchant ID and opens token modal when needed', async () => {
      renderPage(<ProcessSKUs />);

      expect(screen.getByRole('heading', { name: 'Process SKUs' })).toBeTruthy();
      const fetchBtn = screen.getByRole('button', { name: /Fetch & Process SKUs/i });
      expect(fetchBtn.disabled).toBe(true);

      const merchantInput = screen.getByLabelText(/Merchant ID/i);
      fireEvent.change(merchantInput, { target: { value: '8842' } });
      expect(fetchBtn.disabled).toBe(false);

      fireEvent.click(fetchBtn);
      expect(await screen.findByText('Enter Bearer Token')).toBeTruthy();
    });
  });

  describe('Interactive', () => {
    it('submits a single SKU and renders results', async () => {
      interactiveApiService.runInteractiveSingle.mockResolvedValue({
        domain: 'food',
        results: [
          {
            matched_catalog_name: 'Red Bull 250ml',
            score: 0.94,
            status: 'confident',
            suggested_basic_type: 'Energy Drink',
            basic_type_confidence: 0.95,
            basic_type_status: 'confident',
            basic_type_source: 'trained',
            suggested_generic_keywords: 'Beverages, Energy Drink',
            generic_keywords_confidence: 0.9,
            generic_keywords_status: 'confident',
            suggested_region: 'Western',
            region_confidence: 0.88,
            region_status: 'confident',
            rules_applied: [],
          },
        ],
      });

      renderPage(<Interactive />);

      expect(screen.getByRole('heading', { name: 'Interactive' })).toBeTruthy();
      fireEvent.click(screen.getByRole('button', { name: 'Run' }));

      await waitFor(() => {
        expect(interactiveApiService.runInteractiveSingle).toHaveBeenCalledTimes(1);
        expect(interactiveApiService.getTemplateSuggestions).toHaveBeenCalledTimes(1);
      });
      expect(await screen.findByText('Red Bull 250ml')).toBeTruthy();
      expect(screen.getByText(/Basic Type · Energy Drink/i)).toBeTruthy();
      await waitFor(() => {
        expect(screen.queryByText(/Searching for matching template SKU/i)).toBeNull();
      });
    });

    it('falls back to catalog match score on all three tags for Matcher results with zero tag confidence', async () => {
      interactiveApiService.runInteractiveSingle.mockResolvedValue({
        domain: 'food',
        results: [
          {
            matched_catalog_name: 'Red Bull 250ml',
            score: 0.94,
            status: 'High Confidence',
            pipeline_source: 'Matcher',
            suggested_basic_type: 'Energy Drink',
            basic_type_confidence: 0.0,
            basic_type_status: 'High Confidence',
            suggested_generic_keywords: 'Beverages, Energy Drink',
            generic_keywords_confidence: 0.0,
            generic_keywords_status: 'High Confidence',
            suggested_region: 'Western',
            region_confidence: 0.0,
            region_status: 'High Confidence',
            rules_applied: [],
          },
        ],
      });

      renderPage(<Interactive />);
      fireEvent.click(screen.getByRole('button', { name: 'Run' }));

      expect(await screen.findByText('Red Bull 250ml')).toBeTruthy();
      expect(screen.getAllByText('94%')).toHaveLength(4);
      expect(screen.queryByText('0%')).toBeNull();
    });

    it('preserves zero tag confidence when pipeline_source is Classifier', async () => {
      interactiveApiService.runInteractiveSingle.mockResolvedValue({
        domain: 'food',
        results: [
          {
            matched_catalog_name: 'Weak Match',
            score: 0.35,
            status: 'Low / Rejected',
            pipeline_source: 'Classifier',
            suggested_basic_type: 'Energy Drink',
            basic_type_confidence: 0.91,
            basic_type_status: 'AUTO',
            suggested_generic_keywords: 'Beverages',
            generic_keywords_confidence: 0.0,
            generic_keywords_status: 'LOW',
            suggested_region: 'Western',
            region_confidence: 0.85,
            region_status: 'AUTO',
            rules_applied: [],
          },
        ],
      });

      renderPage(<Interactive />);
      fireEvent.click(screen.getByRole('button', { name: 'Run' }));

      expect(await screen.findByText('Weak Match')).toBeTruthy();
      expect(screen.getByText('0%')).toBeTruthy();
      expect(screen.queryByText('35%')).toBeTruthy();
    });
  });

  describe('Jobs', () => {
    it('renders jobs table and confirms before cancelling an active job', async () => {
      jobApiService.getJobs.mockResolvedValue({
        data: [
          {
            id: 'job_42',
            sheet_name: 'March Menu',
            domain: 'food',
            task: 'pipeline',
            status: 'running',
            total_items: 120,
            high_conf: 95,
            duration_minutes: 1.5,
          },
        ],
        total: 1,
      });
      jobApiService.cancelJob.mockResolvedValue({ status: 'cancelling' });

      renderPage(<Jobs />);

      expect(await screen.findByText('job_42')).toBeTruthy();
      expect(screen.getByText('March Menu')).toBeTruthy();

      fireEvent.click(screen.getByRole('button', { name: 'Cancel job' }));
      expect(await screen.findByText('Cancel Job')).toBeTruthy();
      fireEvent.click(screen.getByRole('button', { name: 'Yes' }));

      await waitFor(() => {
        expect(jobApiService.cancelJob).toHaveBeenCalledTimes(1);
        expect(jobApiService.cancelJob.mock.calls[0][0]).toBe('job_42');
      });
    });
  });

  describe('SkuResults', () => {
    it('lists completed jobs and loads processed SKUs on click', async () => {
      jobApiService.getJobs.mockResolvedValue({
        data: [
          {
            id: 'job_99',
            sheet_name: 'Dairy Batch',
            domain: 'market',
            task: 'pipeline',
            status: 'completed',
            total_items: 1,
            high_conf: 1,
          },
        ],
        total: 1,
      });
      skuApiService.getProcessedSkus.mockResolvedValue({
        data: [
          {
            id: 'sku_1',
            sku_name: 'Anchor Butter 200g',
            basic_type: 'Butter',
            generic_keywords: '["Dairy"]',
            category: 'Dairy & Spreads',
            confidence: 0.96,
          },
        ],
        total: 1,
      });

      renderPage(<SkuResults />);

      const jobCell = await screen.findByText('Dairy Batch');
      fireEvent.click(jobCell);

      await waitFor(() => {
        expect(skuApiService.getProcessedSkus).toHaveBeenCalledTimes(1);
      });
      expect(await screen.findByText('Anchor Butter 200g')).toBeTruthy();
      expect(screen.getByText('Butter')).toBeTruthy();
    });

    it('displays confidence percentages in SkuDetailDrawer and sends basic_type/generic_keywords filters', async () => {
      jobApiService.getJobs.mockResolvedValue({
        data: [
          {
            id: '2264',
            sheet_name: 'Burgers Batch',
            domain: 'food',
            task: 'pipeline',
            status: 'completed',
            total_items: 1,
            high_conf: 1,
          },
        ],
        total: 1,
      });
      skuApiService.getProcessedSkus.mockResolvedValue({
        data: [
          {
            id: 'ea8b356b-f376-4a9e-a042-cd551070a570',
            batch_id: '2264',
            sku_name: 'Chicken Burger',
            domain: 'food',
            basic_type: 'Burger',
            generic_keywords: '["Burger", "Chicken Burger"]',
            region: 'Sri Lankan',
            confidence: 1.0,
            match_source: 'Matcher',
            rules_applied: '',
            logic_notes: 'Exact Text Match',
            matched_catalog_name: 'Chicken Burger',
            match_score: 1.0,
            basic_type_confidence: 1.0,
            generic_keywords_confidence: 1.0,
            region_confidence: 1.0,
          },
        ],
        total: 1,
      });

      renderPage(<SkuResults />);
      fireEvent.click(await screen.findByText('Burgers Batch'));
      fireEvent.click((await screen.findAllByText('Chicken Burger'))[0]);

      expect(await screen.findByText('Basic Type Confidence')).toBeTruthy();
      expect(screen.getAllByText('100%')).toHaveLength(5);
      expect(screen.queryByText('N/A')).toBeNull();

      fireEvent.change(screen.getByLabelText('Basic Type'), { target: { value: 'Burger' } });
      fireEvent.change(screen.getByLabelText('Generic Keywords'), { target: { value: 'Chicken Burger' } });

      await waitFor(() => {
        expect(skuApiService.getProcessedSkus).toHaveBeenCalledWith(
          expect.objectContaining({
            basic_type: 'Burger',
            generic_keywords: 'Chicken Burger',
          })
        );
      });
    });
  });

  describe('Collections', () => {
    it('displays seller_category in the vector search results table', async () => {
      vectorDbApiService.getCollections.mockResolvedValue({
        collections: ['food_catalog'],
        details: { food_catalog: { status: 'green', points_count: 10, segments_count: 1 } },
      });
      vectorDbApiService.searchCollection.mockResolvedValue({
        results: [
          {
            id: 'pt_1',
            score: 0.9123,
            payload: {
              db_uid: 'devilled_beef#occ_1',
              name: 'Devilled Beef',
              description: 'Fiery stir fried devilled beef with green chilies.',
              seller_category: 'Curries',
              price: 950,
              basic_type: 'Curry',
            },
          },
        ],
      });

      renderPage(<Collections />);
      expect(await screen.findByText('food_catalog')).toBeTruthy();
      const searchInput = await screen.findByPlaceholderText(/e\.g\. coca cola/i);
      fireEvent.change(searchInput, { target: { value: 'devilled beef' } });
      await waitFor(() => {
        expect(screen.getByLabelText('Collection').textContent).toContain('food_catalog');
      });
      fireEvent.click(screen.getByRole('button', { name: 'Search' }));

      expect(await screen.findByText('Devilled Beef')).toBeTruthy();
      expect(screen.getByText('Curries')).toBeTruthy();
    });

    it('shows Dense, Lexical, Hybrid, Pipeline for Jina models without Sparse', async () => {
      vectorDbApiService.getCollections.mockResolvedValue({
        collections: ['market_catalog'],
        embedding_model: 'jinaai/jina-embeddings-v5-text-small',
        has_learned_sparse: false,
        supported_modes: ['dense', 'lexical', 'hybrid'],
        details: {
          market_catalog: {
            status: 'green',
            points_count: 25,
            segments_count: 1,
            config: {
              params: {
                vectors: { dense: { size: 1024, distance: 'Cosine' } },
                sparse_vectors: { bm25: { modifier: 'Idf' } },
              },
            },
          },
        },
      });
      vectorDbApiService.searchCollection.mockResolvedValue({ results: [] });

      renderPage(<Collections />);
      expect(await screen.findByText('dense, 1024, Cosine · bm25')).toBeTruthy();
      expect(screen.getByText(/Active embedding model: jinaai\/jina-embeddings-v5-text-small/i)).toBeTruthy();

      const modeSelect = screen.getByLabelText('Mode');
      fireEvent.mouseDown(modeSelect);
      const listbox = await screen.findByRole('listbox');
      expect(within(listbox).getByText('Dense')).toBeTruthy();
      expect(within(listbox).queryByText('Sparse')).toBeNull();
      expect(within(listbox).getByText('Lexical')).toBeTruthy();
      expect(within(listbox).getByText('Hybrid')).toBeTruthy();
      expect(within(listbox).getByText('Pipeline')).toBeTruthy();

      fireEvent.click(within(listbox).getByText('Lexical'));
      const searchInput = screen.getByPlaceholderText(/e\.g\. coca cola/i);
      fireEvent.change(searchInput, { target: { value: 'coca cola' } });
      fireEvent.click(screen.getByRole('button', { name: 'Search' }));

      await waitFor(() => {
        expect(vectorDbApiService.searchCollection).toHaveBeenCalledTimes(1);
      });
      expect(vectorDbApiService.searchCollection.mock.calls[0][0]).toEqual(
        expect.objectContaining({ name: 'market_catalog', mode: 'lexical', query: 'coca cola' })
      );
    });

    it('shows Dense, Sparse, Lexical, Hybrid, Pipeline for BGE-M3 models and resets unsupported modes', async () => {
      vectorDbApiService.getCollections.mockResolvedValue({
        collections: ['market_catalog', 'market_tags'],
        embedding_model: 'BAAI/bge-m3',
        has_learned_sparse: true,
        supported_modes: ['dense', 'sparse', 'lexical', 'hybrid'],
        details: {
          market_catalog: {
            status: 'green',
            points_count: 25,
            segments_count: 1,
            config: {
              params: {
                vectors: { dense: { size: 1024, distance: 'Cosine' } },
                sparse_vectors: { bm25: { modifier: 'Idf' }, sparse: {} },
              },
            },
          },
          market_tags: {
            status: 'green',
            points_count: 12,
            segments_count: 1,
            config: {
              params: {
                vectors: { dense: { size: 1024, distance: 'Cosine' } },
                sparse_vectors: { bm25: { modifier: 'Idf' } },
              },
            },
          },
        },
      });
      vectorDbApiService.searchCollection.mockResolvedValue({ results: [] });

      renderPage(<Collections />);
      expect(await screen.findByText('dense, 1024, Cosine · bm25 · sparse')).toBeTruthy();

      fireEvent.mouseDown(screen.getByLabelText('Mode'));
      const listbox = await screen.findByRole('listbox');
      expect(within(listbox).getByText('Dense')).toBeTruthy();
      expect(within(listbox).getByText('Sparse')).toBeTruthy();
      expect(within(listbox).getByText('Lexical')).toBeTruthy();
      expect(within(listbox).getByText('Hybrid')).toBeTruthy();
      expect(within(listbox).getByText('Pipeline')).toBeTruthy();

      fireEvent.click(within(listbox).getByText('Sparse'));
      const searchInput = screen.getByPlaceholderText(/e\.g\. coca cola/i);
      fireEvent.change(searchInput, { target: { value: 'anchor butter' } });
      fireEvent.click(screen.getByRole('button', { name: 'Search' }));

      await waitFor(() => {
        expect(vectorDbApiService.searchCollection).toHaveBeenCalledTimes(1);
      });
      expect(vectorDbApiService.searchCollection.mock.calls[0][0]).toEqual(
        expect.objectContaining({ name: 'market_catalog', mode: 'sparse', query: 'anchor butter' })
      );

      // Switching to a collection without 'sparse' vector resets Mode back to Dense
      fireEvent.mouseDown(screen.getByLabelText('Collection'));
      const colListbox = await screen.findByRole('listbox');
      fireEvent.click(within(colListbox).getByText('market_tags'));

      await waitFor(() => {
        expect(screen.getByLabelText('Mode').textContent).toContain('Dense');
      });
    });
  });
});
