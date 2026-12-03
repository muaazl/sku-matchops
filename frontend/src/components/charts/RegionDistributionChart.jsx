import React, { useMemo } from 'react';
import PropTypes from 'prop-types';
import { useTheme } from '@mui/material/styles';
import { getChartSeriesPalette } from '../../utils/chartOptions';
import { DoughnutSummaryChart } from './DoughnutSummaryChart';

export function RegionDistributionChart({ data }) {
  const theme = useTheme();
  const chartProps = useMemo(() => {
    const palette = getChartSeriesPalette(theme);
    return {
      labels: data.map((d) => d.tag),
      values: data.map((d) => d.count),
      colors: data.map((_, i) => palette[i % palette.length]),
      summary: data
        .slice(0, 6)
        .map((d) => `${d.tag}: ${d.count.toLocaleString()}`)
        .join(', '),
    };
  }, [data, theme]);

  return (
    <DoughnutSummaryChart
      {...chartProps}
      cutout="65%"
      ariaLabelPrefix="Region and category distribution chart"
    />
  );
}

RegionDistributionChart.propTypes = {
  data: PropTypes.array.isRequired,
};
