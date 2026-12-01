import React from 'react';
import PropTypes from 'prop-types';
import { Box, Button, Card, CardContent, CardHeader, CircularProgress, Divider, Typography } from '@mui/material';
import { Memory } from '@mui/icons-material';
import { ConfidenceBar } from '../common/ConfidenceBar';
import RulesAppliedList from '../common/RulesAppliedList';

function resolveTagMetrics(item, tagConfidence, tagStatus) {
  const isMatcherSourced =
    item.pipeline_source === 'Matcher' || (!item.pipeline_source && Boolean(item.matched_catalog_name));
  const numTagConf = typeof tagConfidence === 'number' ? tagConfidence : Number(tagConfidence);
  const hasPositiveTagConf =
    tagConfidence !== null &&
    tagConfidence !== undefined &&
    tagConfidence !== '' &&
    Number.isFinite(numTagConf) &&
    numTagConf > 0;
  const hasScore = item.score !== null && item.score !== undefined;
  return {
    value: hasPositiveTagConf ? tagConfidence : isMatcherSourced && hasScore ? item.score : tagConfidence,
    status: tagStatus || (isMatcherSourced ? item.status : tagStatus),
  };
}

export function InteractiveResultCard({ item, resolvedDomain, auditLoading, onAudit }) {
  const basicType = resolveTagMetrics(item, item.basic_type_confidence, item.basic_type_status);
  const genericKeywords = resolveTagMetrics(
    item,
    item.generic_keywords_confidence,
    item.generic_keywords_status
  );
  const region = resolveTagMetrics(item, item.region_confidence, item.region_status);

  return (
    <Card>
      <CardHeader
        title="Result"
        titleTypographyProps={{ variant: 'subtitle1', sx: { fontWeight: 600 } }}
        action={
          <Button
            variant="contained"
            color="secondary"
            size="small"
            startIcon={auditLoading ? <CircularProgress size={14} color="inherit" /> : <Memory sx={{ fontSize: 14 }} />}
            onClick={onAudit}
            disabled={auditLoading}
            sx={{ fontWeight: 600, textTransform: 'none', borderRadius: 2 }}
          >
            {auditLoading ? 'Auditing...' : 'Audit Result'}
          </Button>
        }
      />
      <CardContent>
        {item.matched_catalog_name && (
          <>
            <Typography variant="caption" color="text.secondary">
              Matched catalog item
            </Typography>
            <Typography variant="body1" sx={{ fontWeight: 500, mb: 1 }}>
              {item.matched_catalog_name}
            </Typography>
            {item.score != null && <ConfidenceBar label="Match score" value={item.score} status={item.status} />}
            {item.logic_notes && (
              <Typography variant="body2" color="text.secondary" sx={{ mt: 1 }}>
                {item.logic_notes}
              </Typography>
            )}
            <Divider sx={{ my: 2 }} />
          </>
        )}
        {item.suggested_basic_type && (
          <ConfidenceBar
            label={`Basic Type · ${item.suggested_basic_type}`}
            value={basicType.value}
            status={basicType.status}
            source={item.basic_type_source}
          />
        )}
        {item.suggested_generic_keywords && (
          <ConfidenceBar
            label={`Generic Keywords · ${item.suggested_generic_keywords}`}
            value={genericKeywords.value}
            status={genericKeywords.status}
          />
        )}
        {item.suggested_region && (
          <ConfidenceBar
            label={`${resolvedDomain === 'food' ? 'Region' : 'Categories'} · ${item.suggested_region}`}
            value={region.value}
            status={region.status}
            source={item.region_source}
          />
        )}
        <Box sx={{ mt: 2 }}>
          <Typography variant="subtitle2" sx={{ mb: 1 }}>
            Rules applied
          </Typography>
          <RulesAppliedList rules={item.rules_applied} />
        </Box>
      </CardContent>
    </Card>
  );
}

InteractiveResultCard.propTypes = {
  item: PropTypes.object.isRequired,
  resolvedDomain: PropTypes.string.isRequired,
  auditLoading: PropTypes.bool.isRequired,
  onAudit: PropTypes.func.isRequired,
};
