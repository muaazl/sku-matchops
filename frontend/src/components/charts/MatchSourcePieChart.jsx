import React, { useMemo } from 'react';
import PropTypes from 'prop-types';
import { useTheme } from '@mui/material/styles';
import { getChartSeriesPalette } from '../../utils/chartOptions';
import { DoughnutSummaryChart } from './DoughnutSummaryChart';

export function MatchSourcePieChart({ data }) {
  const theme = useTheme();
  const chartProps = useMemo(() => {
    const palette = getChartSeriesPalette(theme).slice(0, 5);
    return {
      labels: data.map((d) => d.source),
      values: data.map((d) => d.count),
      colors: data.map((_, i) => palette[i % palette.length]),
      summary: data.map((d) => `${d.source}: ${d.count.toLocaleString()}`).join(', '),
    };
  }, [data, theme]);

  return (
    <DoughnutSummaryChart
      {...chartProps}
      cutout="65%"
      ariaLabelPrefix="Match source breakdown chart"
    />
  );
}

MatchSourcePieChart.propTypes = {
  data: PropTypes.array.isRequired,
};
