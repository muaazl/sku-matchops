import React, { useMemo } from 'react';
import PropTypes from 'prop-types';
import { useTheme } from '@mui/material/styles';
import { useChart } from '../../hooks/useChart';

export function DoughnutSummaryChart({
  labels,
  values,
  colors,
  cutout = '65%',
  tooltipLabel,
  summary,
  ariaLabelPrefix,
}) {
  const theme = useTheme();
  const config = useMemo(
    () => ({
      type: 'doughnut',
      data: {
        labels,
        datasets: [
          {
            data: values,
            backgroundColor: colors,
            borderWidth: 2,
            borderColor: theme.palette.background.paper,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: {
            position: 'bottom',
            labels: { color: theme.palette.text.secondary, boxWidth: 10, usePointStyle: true, padding: 16 },
          },
          tooltip: {
            callbacks: {
              label: tooltipLabel || ((ctx) => ` ${ctx.label}: ${ctx.raw.toLocaleString()} SKUs`),
            },
          },
        },
        cutout,
      },
    }),
    [labels, values, colors, cutout, tooltipLabel, theme]
  );
  const ref = useChart(config);

  return (
    <canvas ref={ref} role="img" aria-label={`${ariaLabelPrefix} (${summary || 'no data'})`}>
      {summary}
    </canvas>
  );
}

DoughnutSummaryChart.propTypes = {
  labels: PropTypes.array.isRequired,
  values: PropTypes.array.isRequired,
  colors: PropTypes.array.isRequired,
  cutout: PropTypes.string,
  tooltipLabel: PropTypes.func,
  summary: PropTypes.string.isRequired,
  ariaLabelPrefix: PropTypes.string.isRequired,
};
