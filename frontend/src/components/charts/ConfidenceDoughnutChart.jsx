import React, { useCallback, useMemo } from 'react';
import PropTypes from 'prop-types';
import { useTheme } from '@mui/material/styles';
import { DoughnutSummaryChart } from './DoughnutSummaryChart';

export function ConfidenceDoughnutChart({ data }) {
  const theme = useTheme();
  const chartProps = useMemo(
    () => ({
      labels: data.map((d) => d.tier),
      values: data.map((d) => d.count),
      colors: data.map(
        (d) =>
          d.color ||
          (d.tier.includes('High')
            ? theme.palette.success.main
            : d.tier.includes('Medium')
            ? theme.palette.warning.main
            : theme.palette.error.main)
      ),
      summary: data.map((d) => `${d.tier}: ${d.count.toLocaleString()} (${d.pct}%)`).join(', '),
    }),
    [data, theme]
  );

  const tooltipLabel = useCallback(
    (ctx) => {
      const item = data[ctx.dataIndex];
      return ` ${item.tier}: ${item.count.toLocaleString()} SKUs (${item.pct}%)`;
    },
    [data]
  );

  return (
    <DoughnutSummaryChart
      {...chartProps}
      cutout="70%"
      tooltipLabel={tooltipLabel}
      ariaLabelPrefix="Confidence distribution chart"
    />
  );
}

ConfidenceDoughnutChart.propTypes = {
  data: PropTypes.array.isRequired,
};
