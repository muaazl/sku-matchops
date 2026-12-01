import { safeJsonParse } from './formatters';

function parseArrayField(value) {
  if (!value || value === '[]') return [];
  if (Array.isArray(value)) return value;
  if (typeof value === 'string') {
    const parsed = safeJsonParse(value, []);
    return Array.isArray(parsed) ? parsed : [];
  }
  return [];
}

export function extractAuditEntities(auditTrace) {
  const stageBrands = parseArrayField(auditTrace?.stage1_nlp?.extracted_brands);
  const stageFlavors = parseArrayField(auditTrace?.stage1_nlp?.extracted_flavors);
  if (stageBrands.length > 0 || stageFlavors.length > 0) {
    return [
      ...stageBrands.map((item, idx) => ({ id: `brand-${idx}`, label: `brand: ${item}` })),
      ...stageFlavors.map((item, idx) => ({ id: `flavor-${idx}`, label: `flavor: ${item}` })),
    ];
  }

  const flavors = parseArrayField(auditTrace?.final_output?.extracted_flavors);
  const brands = parseArrayField(auditTrace?.final_output?.extracted_brands);

  return [
    ...flavors.map((item, idx) => ({ id: `flav-${idx}`, label: `flavor: ${item}` })),
    ...brands.map((item, idx) => ({ id: `brand-${idx}`, label: `brand: ${item}` })),
  ];
}

export function transformAuditToVectorResults(auditData) {
  return (auditData?.stage3_cross_encoder?.top_candidates || []).map((c, idx) => ({
    id: c.cand_idx ?? idx,
    score: c.raw_cross_score,
    raw_cross_score: c.raw_cross_score,
    payload: {
      name: c.catalog_name,
      description: c.description || '',
      seller_category: c.seller_category || '',
      brand: c.brand || '',
      flavor: c.flavor || '',
      basic_type: c.basic_type,
      generic_keywords: c.generic_keywords,
      region: c.region,
      category: c.category,
      raw_cross_score: c.raw_cross_score,
      final_cross_score: c.final_cross_score,
    },
  }));
}
