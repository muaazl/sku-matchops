import React from 'react';
import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { ColorModeProvider } from '../common/ColorModeProvider';
import { createBaseChartOptions, getChartSeriesPalette } from '../../utils/chartOptions';
import { BasicTypeBarChart } from './BasicTypeBarChart';
import { ConfidenceDoughnutChart } from './ConfidenceDoughnutChart';
import { MatchSourcePieChart } from './MatchSourcePieChart';
import { RegionDistributionChart } from './RegionDistributionChart';
import { VolumeTrendChart } from './VolumeTrendChart';

const createdConfigs = [];

vi.mock('chart.js', () => {
  class MockChart {
    static register = vi.fn();

    constructor(_canvas, config) {
      this.config = config;
      this.data = config.data;
      this.options = config.options;
      this.update = vi.fn();
      this.destroy = vi.fn();
      createdConfigs.push(config);
    }
  }
  return {
    ArcElement: {},
    BarController: {},
    BarElement: {},
    CategoryScale: {},
    Chart: MockChart,
    DoughnutController: {},
    Filler: {},
    Legend: {},
    LinearScale: {},
    LineController: {},
    LineElement: {},
    PointElement: {},
    Tooltip: {},
  };
});

function renderChart(ui, mode = 'dark') {
  return render(<ColorModeProvider initialMode={mode}>{ui}</ColorModeProvider>);
}

describe('Charts and chartOptions', () => {
  it('renders doughnut, bar, and volume trend charts and exercises tooltip formatters', () => {
    createdConfigs.length = 0;

    const { rerender } = renderChart(
      <div>
        <ConfidenceDoughnutChart
          data={[
            { tier: 'High', count: 80, pct: 80 },
            { tier: 'Medium', count: 15, pct: 15 },
            { tier: 'Low', count: 5, pct: 5, color: '#999999' },
          ]}
        />
        <MatchSourcePieChart
          data={[
            { source: 'Matcher', count: 70 },
            { source: 'Classifier', count: 30 },
          ]}
        />
        <RegionDistributionChart data={[{ tag: 'Sri Lankan', count: 40 }]} />
        <BasicTypeBarChart data={[{ basicType: 'Curry', count: 25 }]} />
        <VolumeTrendChart data={[{ label: 'Mon', skus: 100, avgConfidence: 88 }]} />
      </div>
    );

    expect(screen.getByLabelText(/Confidence distribution chart/)).toBeTruthy();
    expect(screen.getByLabelText(/Match source breakdown chart/)).toBeTruthy();
    expect(screen.getByLabelText(/Region and category distribution chart/)).toBeTruthy();
    expect(screen.getByLabelText(/Top basic types bar chart/)).toBeTruthy();
    expect(screen.getByLabelText(/Processing volume and confidence trend chart/)).toBeTruthy();
    expect(createdConfigs).toHaveLength(5);

    expect(createdConfigs[0].options.plugins.tooltip.callbacks.label({ dataIndex: 0 })).toContain('80 SKUs (80%)');
    expect(createdConfigs[1].options.plugins.tooltip.callbacks.label({ label: 'Matcher', raw: 70 })).toContain('70 SKUs');
    expect(createdConfigs[3].options.plugins.tooltip.callbacks.label({ raw: 25 })).toContain('25 SKUs');
    expect(createdConfigs[4].options.scales.y1.ticks.callback(92)).toBe('92%');

    // Re-render updates existing Chart instances without recreating them
    rerender(
      <ColorModeProvider initialMode="high-contrast">
        <MatchSourcePieChart data={[{ source: 'Matcher', count: 90 }]} />
      </ColorModeProvider>
    );
    expect(screen.getByLabelText(/Matcher: 90/)).toBeTruthy();
  });

  it('builds base chart options and high-contrast palettes', () => {
    const mockTheme = {
      palette: {
        highContrast: false,
        divider: '#ccc',
        text: { secondary: '#666' },
        primary: { main: '#111' },
        success: { main: '#222' },
        secondary: { main: '#333' },
        info: { main: '#444' },
        warning: { main: '#555' },
        error: { main: '#666' },
      },
    };
    const opts = createBaseChartOptions(mockTheme);
    expect(opts.responsive).toBe(true);
    expect(getChartSeriesPalette(mockTheme)).toHaveLength(6);
    expect(getChartSeriesPalette({ palette: { highContrast: true } })[0]).toBe('#ffffff');
  });
});
