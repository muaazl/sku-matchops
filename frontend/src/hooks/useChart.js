import { useEffect, useRef } from 'react';
import {
  ArcElement,
  BarController,
  BarElement,
  CategoryScale,
  Chart,
  DoughnutController,
  Filler,
  Legend,
  LinearScale,
  LineController,
  LineElement,
  PointElement,
  Tooltip,
} from 'chart.js';

Chart.register(
  ArcElement,
  BarController,
  BarElement,
  CategoryScale,
  DoughnutController,
  Filler,
  Legend,
  LinearScale,
  LineController,
  LineElement,
  PointElement,
  Tooltip
);

export function useChart(config) {
  const canvasRef = useRef(null);
  const chartRef = useRef(null);

  useEffect(() => {
    if (!canvasRef.current) return undefined;
    const prefersReducedMotion =
      typeof window !== 'undefined' && window.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches;
    const resolvedOptions = prefersReducedMotion ? { ...config.options, animation: false } : config.options;

    if (chartRef.current && chartRef.current.config?.type === config.type) {
      chartRef.current.data = config.data;
      chartRef.current.options = resolvedOptions;
      chartRef.current.update('none');
      return undefined;
    }
    chartRef.current?.destroy();
    chartRef.current = new Chart(canvasRef.current, { ...config, options: resolvedOptions });
    return undefined;
  }, [config]);

  useEffect(
    () => () => {
      chartRef.current?.destroy();
      chartRef.current = null;
    },
    []
  );

  return canvasRef;
}
