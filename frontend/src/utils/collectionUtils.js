export function parseCollectionVectorMetadata(info) {
  const params = info?.config?.params;
  const denseCfg = params?.vectors?.dense || params?.vectors;
  const size = denseCfg?.size || 1024;
  const rawDist = denseCfg?.distance || 'Cosine';
  const distance = typeof rawDist === 'string' ? rawDist : String(rawDist);

  const sparseVectors = params?.sparse_vectors;
  const hasSparseSchema = Boolean(sparseVectors && typeof sparseVectors === 'object');
  const rawSparseKeys = hasSparseSchema ? Object.keys(sparseVectors) : [];
  const sparseKeys = [...rawSparseKeys].sort((a, b) => {
    if (a === 'bm25') return -1;
    if (b === 'bm25') return 1;
    if (a === 'sparse') return -1;
    if (b === 'sparse') return 1;
    return a.localeCompare(b);
  });

  const hasBm25 = hasSparseSchema ? 'bm25' in sparseVectors : true;
  const hasLearnedSparse = hasSparseSchema ? 'sparse' in sparseVectors : null;

  const baseConfig = `dense, ${size}, ${distance}`;
  const vectorsConfig = sparseKeys.length > 0 ? `${baseConfig} · ${sparseKeys.join(' · ')}` : baseConfig;

  return {
    vectorSize: size,
    distance,
    sparseKeys,
    hasSparseSchema,
    hasBm25,
    hasLearnedSparse,
    vectorsConfig,
  };
}

export function resolveCollectionSearchModes({
  selectedCollection = null,
  hasLearnedSparse = null,
  supportedModes = null,
  matcherDomain = null,
} = {}) {
  const modelSupportsSparse =
    typeof hasLearnedSparse === 'boolean'
      ? hasLearnedSparse
      : Array.isArray(supportedModes)
      ? supportedModes.includes('sparse')
      : Boolean(selectedCollection?.has_learned_sparse);

  const collectionSupportsSparse = selectedCollection?.has_sparse_schema
    ? Boolean(selectedCollection?.has_learned_sparse)
    : true;

  const modelSupportsLexical = Array.isArray(supportedModes) ? supportedModes.includes('lexical') : true;
  const collectionSupportsLexical = selectedCollection ? selectedCollection.has_bm25 !== false : true;

  const modes = [{ value: 'dense', label: 'Dense', disabled: false }];

  if (modelSupportsSparse && collectionSupportsSparse) {
    modes.push({ value: 'sparse', label: 'Sparse', disabled: false });
  }

  if (modelSupportsLexical && collectionSupportsLexical) {
    modes.push({ value: 'lexical', label: 'Lexical', disabled: false });
  }

  modes.push({ value: 'hybrid', label: 'Hybrid', disabled: false });
  modes.push({
    value: 'pipeline',
    label: matcherDomain ? 'Pipeline' : 'Pipeline (Catalog only)',
    disabled: !matcherDomain,
  });

  return modes;
}
