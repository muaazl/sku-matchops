import { formatConfidencePct, formatGenericKeywordsText } from './formatters';

export function sanitizeExportFilename(rawName = 'Sheet') {
  const baseName = rawName.replace(/\.[^/.]+$/, '');
  return baseName.replace(/[/\\?%*:|"<>]/g, '_').trim() || 'Sheet';
}

export function buildCleanExportRows(skusList, domain) {
  return skusList.map((row) => {
    const cleanGenericKeywords =
      row._cleanGenericKeywords ?? formatGenericKeywordsText(row.generic_keywords);
    if (domain === 'market') {
      return {
        'SKU Name': row.sku_name || '',
        Categories: row.category || '',
        'Generic Keywords': cleanGenericKeywords,
        'Basic Type': row.basic_type || '',
      };
    }
    if (domain === 'food') {
      return {
        'SKU Name': row.sku_name || '',
        'Generic Keywords': cleanGenericKeywords,
        'Basic Type': row.basic_type || '',
        Region: row.region || '',
      };
    }
    return {
      'SKU Name': row.sku_name || '',
      Categories: row.category || '',
      'Generic Keywords': cleanGenericKeywords,
      'Basic Type': row.basic_type || '',
      Region: row.region || '',
    };
  });
}

function resolveTagConfidenceWithScoreFallback(val, isMatcher, matchScore) {
  if (val !== null && val !== undefined && val !== '' && Number(val) > 0) {
    return val;
  }
  return isMatcher && matchScore != null ? matchScore : val;
}

export function buildAuditExportRows(skusList) {
  return skusList.map((row) => {
    const isMatcherRow =
      String(row.match_source || '')
        .trim()
        .toLowerCase() === 'matcher';
    const basicTypeConf = resolveTagConfidenceWithScoreFallback(
      row.basic_type_confidence,
      isMatcherRow,
      row.match_score
    );
    const genericKeywordsConf = resolveTagConfidenceWithScoreFallback(
      row.generic_keywords_confidence,
      isMatcherRow,
      row.match_score
    );
    const regionConf = resolveTagConfidenceWithScoreFallback(row.region_confidence, isMatcherRow, row.match_score);
    return {
      ID: row.id,
      'Batch ID': row.batch_id,
      Domain: row.domain,
      'SKU Name': row.sku_name || '',
      'Generic Keywords': row._cleanGenericKeywords ?? formatGenericKeywordsText(row.generic_keywords),
      'Basic Type': row.basic_type || '',
      Region: row.region || '',
      Categories: row.category || '',
      'Match Source': row.match_source || '',
      'Matched Catalog Name': row.matched_catalog_name || '',
      'Match Score': row.match_score != null ? row.match_score : '',
      'Basic Type Confidence': basicTypeConf != null && basicTypeConf !== '' ? basicTypeConf : '',
      'Generic Keywords Confidence':
        genericKeywordsConf != null && genericKeywordsConf !== '' ? genericKeywordsConf : '',
      'Region Confidence': regionConf != null && regionConf !== '' ? regionConf : '',
      'Final Confidence': row.confidence != null ? row.confidence : '',
      'Logic Notes': row.logic_notes || '',
      'Rules Applied':
        typeof row.rules_applied === 'object' ? JSON.stringify(row.rules_applied) : row.rules_applied || '',
      'Created At': row.created_at || '',
    };
  });
}

export function buildSkuAuditMetadataRows(selectedSku, { isClassifier = false, isMatcher = false } = {}) {
  const srcLower = String(selectedSku.match_source || '')
    .trim()
    .toLowerCase();
  const isSkuMatcher = srcLower === 'matcher' || (!srcLower && isMatcher);
  const isPureClassifierJob = isClassifier && !selectedSku.matched_catalog_name && selectedSku.match_score == null;

  const basicTypeConf = resolveTagConfidenceWithScoreFallback(
    selectedSku.basic_type_confidence,
    isSkuMatcher,
    selectedSku.match_score
  );
  const genericKeywordsConf = resolveTagConfidenceWithScoreFallback(
    selectedSku.generic_keywords_confidence,
    isSkuMatcher,
    selectedSku.match_score
  );
  const regionConf = resolveTagConfidenceWithScoreFallback(
    selectedSku.region_confidence,
    isSkuMatcher,
    selectedSku.match_score
  );

  return [
    ['Source', selectedSku.match_source || '—'],
    ...(!isPureClassifierJob
      ? [
          ['Matched Catalog Name', selectedSku.matched_catalog_name || '—'],
          ['Logic Notes', selectedSku.logic_notes || '—'],
          ['Match Score', formatConfidencePct(selectedSku.match_score) || '—'],
        ]
      : []),
    ['Basic Type Confidence', formatConfidencePct(basicTypeConf) || '—'],
    ['Generic Keywords Confidence', formatConfidencePct(genericKeywordsConf) || '—'],
    ['Region/Cat Confidence', formatConfidencePct(regionConf) || '—'],
    ['Final Confidence', formatConfidencePct(selectedSku.confidence) || '—'],
  ].filter(([, v]) => v !== null && v !== undefined);
}
