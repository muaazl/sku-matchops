import React from 'react';
import PropTypes from 'prop-types';
import { Box, Card, CardContent, Chip, Grid, Stack, Typography } from '@mui/material';
import { ConfidenceBar } from '../common/ConfidenceBar';
import { StatusChip } from '../common/StatusChip';

export function AuditSummaryCard({
  auditTrace,
  sku,
  price,
  category,
  description,
  domain,
  auditTask,
  isClassifierAudit,
}) {
  const inputPrice = auditTrace.input?.price ?? price;
  const inputCategory = auditTrace.input?.category || category;
  const inputDescription = auditTrace.input?.description || description;

  return (
    <Card sx={{ border: '1px solid', borderColor: 'primary.main' }}>
      <CardContent sx={{ py: 2.5 }}>
        <Grid container spacing={3} alignItems="center">
          <Grid size={{ xs: 12, md: 4 }}>
            <Typography variant="caption" color="text.secondary" fontWeight={600}>
              TARGET SKU NAME
            </Typography>
            <Typography variant="h6" fontWeight={700}>
              {auditTrace.input?.sku_name || sku}
            </Typography>
            <Box sx={{ display: 'flex', gap: 1, mt: 1, flexWrap: 'wrap' }}>
              <Chip
                label={`Domain: ${(auditTrace.input?.domain || domain).toUpperCase()}`}
                size="small"
                color="primary"
              />
              <Chip label={`Task: ${auditTask}`} size="small" variant="outlined" />
              {inputPrice ? <Chip label={`Price: ${inputPrice}`} size="small" variant="outlined" /> : null}
              {inputCategory ? <Chip label={`Cat: ${inputCategory}`} size="small" variant="outlined" /> : null}
            </Box>
            {inputDescription ? (
              <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mt: 0.75 }} noWrap>
                {inputDescription}
              </Typography>
            ) : null}
          </Grid>

          {isClassifierAudit ? (
            <Grid size={{ xs: 12, md: 4 }}>
              <Typography variant="caption" color="text.secondary" fontWeight={600}>
                CLASSIFICATION CONFIDENCE
              </Typography>
              <Box sx={{ mt: 1 }}>
                <ConfidenceBar
                  label="Basic Type"
                  value={auditTrace.final_output?.basic_type_confidence || 0}
                  status={auditTrace.final_output?.basic_type_status || 'LOW'}
                />
                <ConfidenceBar
                  label={auditTrace.stage4_third_tag_classification?.tag_label || 'Region / Category'}
                  value={auditTrace.final_output?.region_confidence || 0}
                  status={auditTrace.final_output?.region_status || 'LOW'}
                />
              </Box>
            </Grid>
          ) : (
            <Grid size={{ xs: 12, md: 4 }}>
              <Typography variant="caption" color="text.secondary" fontWeight={600}>
                MATCHED CATALOG ITEM
              </Typography>
              <Typography variant="subtitle1" fontWeight={600}>
                {auditTrace.final_output?.matched_catalog_name || '(No Match)'}
              </Typography>
              <Box sx={{ display: 'flex', gap: 1, alignItems: 'center', mt: 0.5 }}>
                <StatusChip status={auditTrace.final_output?.status || 'Low / Rejected'} />
                <Typography variant="caption" color="text.secondary" sx={{ fontVariantNumeric: 'tabular-nums' }}>
                  Score: {auditTrace.final_output?.score != null ? auditTrace.final_output.score.toFixed(2) : '0.0'}
                </Typography>
              </Box>
            </Grid>
          )}

          <Grid size={{ xs: 12, md: 4 }}>
            <Typography variant="caption" color="text.secondary" fontWeight={600}>
              FINAL TAGS PRODUCED
            </Typography>
            <Stack spacing={0.5} sx={{ mt: 0.5 }}>
              <Typography variant="body2">
                <strong>Basic Type:</strong> {auditTrace.final_output?.suggested_basic_type || '-'}
              </Typography>
              <Typography variant="body2">
                <strong>Generic Keywords:</strong>{' '}
                {auditTrace.final_output?.suggested_generic_keywords || '-'}
              </Typography>
              <Typography variant="body2">
                <strong>{auditTrace.stage4_third_tag_classification?.tag_label || 'Region/Cat'}:</strong>{' '}
                {auditTrace.final_output?.suggested_region || '-'}
              </Typography>
            </Stack>
          </Grid>
        </Grid>
      </CardContent>
    </Card>
  );
}

AuditSummaryCard.propTypes = {
  auditTrace: PropTypes.object.isRequired,
  sku: PropTypes.string,
  price: PropTypes.string,
  category: PropTypes.string,
  description: PropTypes.string,
  domain: PropTypes.string,
  auditTask: PropTypes.string.isRequired,
  isClassifierAudit: PropTypes.bool.isRequired,
};
