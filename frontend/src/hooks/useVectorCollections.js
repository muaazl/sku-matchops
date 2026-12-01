import { useState, useEffect, useMemo } from 'react';
import { useMutation, useQuery } from '@tanstack/react-query';
import { useSnackbar } from 'notistack';
import { getCollection, getCollections, searchCollection } from '../services/vectorDbApiService';
import { runInteractiveAudit } from '../services/interactiveApiService';
import { COLLECTION_DOMAINS } from '../utils/constants';
import { transformAuditToVectorResults } from '../utils/auditUtils';
import { parseCollectionVectorMetadata, resolveCollectionSearchModes } from '../utils/collectionUtils';

const EMPTY_COLLECTIONS = [];

async function fetchEnrichedCollections() {
  const data = await getCollections();
  const preloadedDetails = data.details && typeof data.details === 'object' ? data.details : null;

  const collections = await Promise.all(
    (data.collections || []).map(async (name) => {
      try {
        const info = preloadedDetails?.[name] ?? (await getCollection(name));
        const vectorMeta = parseCollectionVectorMetadata(info);
        return {
          name,
          status: info.status || 'unknown',
          vectors_count: info.indexed_vectors_count ?? info.vectors_count ?? 0,
          points_count: info.points_count ?? 0,
          segments_count: info.segments_count ?? 0,
          vector_size: vectorMeta.vectorSize,
          distance: vectorMeta.distance,
          sparse_vectors: vectorMeta.sparseKeys,
          has_sparse_schema: vectorMeta.hasSparseSchema,
          has_bm25: vectorMeta.hasBm25,
          has_learned_sparse: vectorMeta.hasLearnedSparse,
          disk_bytes: info.optimizer_status?.disk_bytes || 0,
          ram_bytes: info.optimizer_status?.ram_bytes || 0,
          shards_count: info.config?.params?.shard_number || 1,
          vectors_config: vectorMeta.vectorsConfig,
        };
      } catch {
        return { name, status: 'error', vectors_count: 0, points_count: 0, segments_count: 0 };
      }
    })
  );

  return {
    collections,
    embeddingModel: data.embedding_model || null,
    hasLearnedSparse: typeof data.has_learned_sparse === 'boolean' ? data.has_learned_sparse : null,
    supportedModes: Array.isArray(data.supported_modes) ? data.supported_modes : null,
  };
}

export function useVectorCollections() {
  const { enqueueSnackbar } = useSnackbar();
  const [collection, setCollection] = useState('');
  const [query, setQuery] = useState('');
  const [searchMode, setSearchMode] = useState('dense');
  const [results, setResults] = useState(null);

  const matcherDomain = COLLECTION_DOMAINS[collection] || null;

  const { data: collectionsData, isLoading, isError, error, refetch } = useQuery({
    queryKey: ['collections'],
    queryFn: fetchEnrichedCollections,
  });

  const collections = collectionsData?.collections || EMPTY_COLLECTIONS;
  const embeddingModel = collectionsData?.embeddingModel || null;
  const hasLearnedSparse = collectionsData?.hasLearnedSparse ?? null;
  const supportedModes = collectionsData?.supportedModes || null;

  const selectedCollection = useMemo(
    () => collections.find((c) => c.name === collection) || null,
    [collections, collection]
  );

  const searchModes = useMemo(
    () =>
      resolveCollectionSearchModes({
        selectedCollection,
        hasLearnedSparse,
        supportedModes,
        matcherDomain,
      }),
    [selectedCollection, hasLearnedSparse, supportedModes, matcherDomain]
  );

  const activeOption = searchModes.find((opt) => opt.value === searchMode);
  const effectiveSearchMode = activeOption && !activeOption.disabled ? searchMode : 'dense';

  useEffect(() => {
    if (searchMode !== effectiveSearchMode) {
      setSearchMode(effectiveSearchMode);
    }
  }, [searchMode, effectiveSearchMode]);

  useEffect(() => {
    if (collections.length > 0 && !collection) {
      setCollection(collections[0].name);
    }
  }, [collections, collection]);

  useEffect(() => {
    setResults(null);
  }, [collection, effectiveSearchMode]);

  const searchMutation = useMutation({
    mutationFn: searchCollection,
    onSuccess: (data) => setResults(data.results),
    onError: (err) => {
      enqueueSnackbar(`Search failed: ${err.message}`, { variant: 'error' });
    },
  });

  const auditMutation = useMutation({
    mutationFn: runInteractiveAudit,
    onSuccess: (data) => setResults(transformAuditToVectorResults(data)),
    onError: (err) => {
      enqueueSnackbar(`Matcher pipeline search failed: ${err.message}`, { variant: 'error' });
    },
  });

  const runSearch = () => {
    if (!query.trim()) {
      enqueueSnackbar('Enter a search query first', { variant: 'warning' });
      return;
    }
    if (!collection) {
      enqueueSnackbar('Select a collection first', { variant: 'warning' });
      return;
    }
    if (effectiveSearchMode === 'pipeline') {
      if (matcherDomain) {
        auditMutation.mutate({ sku_name: query.trim(), domain: matcherDomain, task: 'matcher' });
      } else {
        enqueueSnackbar('Pipeline search is only available for catalog collections.', { variant: 'warning' });
      }
      return;
    }
    searchMutation.mutate({
      name: collection,
      query: query.trim(),
      topK: 10,
      mode: effectiveSearchMode,
      scoreThreshold: effectiveSearchMode === 'dense' ? 0.1 : undefined,
    });
  };

  return {
    collections,
    embeddingModel,
    isLoading,
    isError,
    error,
    refetch,
    collection,
    setCollection,
    query,
    setQuery,
    searchMode: effectiveSearchMode,
    setSearchMode,
    searchModes,
    matcherDomain,
    results,
    isSearching: searchMutation.isPending || auditMutation.isPending,
    runSearch,
  };
}
