import React from 'react';
import PropTypes from 'prop-types';
import { Button, Card, Chip, Collapse, Grid, InputAdornment, Stack, TextField } from '@mui/material';
import { Search, Tune } from '@mui/icons-material';
import { getCatalogDatasets } from '../../utils/catalogUtils';

export function CatalogFilterBar({
  domain,
  dataset,
  query,
  onQueryChange,
  showFilters,
  onToggleFilters,
  priceMin,
  onPriceMinChange,
  priceMax,
  onPriceMaxChange,
  region,
  onRegionChange,
  category,
  onCategoryChange,
  genericKeywordsContains,
  onGenericKeywordsContainsChange,
  brandFilter,
  onBrandFilterChange,
  basicTypeFilter,
  onBasicTypeFilterChange,
  onClearAdvancedFilters,
}) {
  const datasets = getCatalogDatasets(domain);
  const currentDatasetLabel = datasets.find((d) => d.id === dataset)?.label || 'dataset';
  const activeCount = [
    priceMin,
    priceMax,
    region,
    category,
    genericKeywordsContains,
    brandFilter,
    basicTypeFilter,
  ].filter(Boolean).length;
  const priceRangeInvalid = Boolean(priceMin && priceMax && Number(priceMin) > Number(priceMax));

  return (
    <Card sx={{ p: 2, mb: 3 }}>
      <Stack direction={{ xs: 'column', sm: 'row' }} spacing={2} sx={{ width: '100%' }}>
        <TextField
          size="small"
          label="Search"
          placeholder={`Search ${currentDatasetLabel}...`}
          value={query}
          onChange={(e) => onQueryChange(e.target.value)}
          inputProps={{ 'aria-label': `Search ${currentDatasetLabel}` }}
          sx={{ flexGrow: 1 }}
          InputProps={{
            endAdornment: (
              <InputAdornment position="end">
                <Search sx={{ fontSize: 16 }} aria-hidden="true" />
              </InputAdornment>
            ),
          }}
        />

        {dataset === 'catalog' && (
          <Button
            variant="outlined"
            color={showFilters || activeCount > 0 ? 'primary' : 'inherit'}
            startIcon={<Tune sx={{ fontSize: 16 }} aria-hidden="true" />}
            endIcon={
              activeCount > 0 ? <Chip size="small" label={activeCount} color="primary" sx={{ height: 20 }} /> : null
            }
            onClick={onToggleFilters}
            sx={{ minHeight: 40, flexShrink: 0 }}
          >
            Filters
          </Button>
        )}
      </Stack>

      <Collapse in={showFilters && dataset === 'catalog'} sx={{ mt: 2 }}>
        <Grid container spacing={2}>
          <Grid size={{ xs: 12, sm: 4, md: 3 }}>
            <TextField
              size="small"
              fullWidth
              label="Min Price"
              type="number"
              value={priceMin}
              error={priceRangeInvalid}
              helperText={priceRangeInvalid ? 'Min price exceeds Max price' : ''}
              onChange={(e) => onPriceMinChange(e.target.value)}
            />
          </Grid>
          <Grid size={{ xs: 12, sm: 4, md: 3 }}>
            <TextField
              size="small"
              fullWidth
              label="Max Price"
              type="number"
              value={priceMax}
              error={priceRangeInvalid}
              onChange={(e) => onPriceMaxChange(e.target.value)}
            />
          </Grid>
          {domain === 'food' ? (
            <Grid size={{ xs: 12, sm: 4, md: 3 }}>
              <TextField
                size="small"
                fullWidth
                label="Region"
                value={region}
                onChange={(e) => onRegionChange(e.target.value)}
              />
            </Grid>
          ) : (
            <Grid size={{ xs: 12, sm: 4, md: 3 }}>
              <TextField
                size="small"
                fullWidth
                label="Categories"
                value={category}
                onChange={(e) => onCategoryChange(e.target.value)}
              />
            </Grid>
          )}
          <Grid size={{ xs: 12, sm: 4, md: 3 }}>
            <TextField
              size="small"
              fullWidth
              label="Generic Keywords"
              value={genericKeywordsContains}
              onChange={(e) => onGenericKeywordsContainsChange(e.target.value)}
            />
          </Grid>
          <Grid size={{ xs: 12, sm: 4, md: 3 }}>
            <TextField
              size="small"
              fullWidth
              label={domain === 'food' ? 'Flavor' : 'Brand'}
              value={brandFilter}
              onChange={(e) => onBrandFilterChange(e.target.value)}
            />
          </Grid>
          <Grid size={{ xs: 12, sm: 4, md: 3 }}>
            <TextField
              size="small"
              fullWidth
              label="Basic Type"
              value={basicTypeFilter}
              onChange={(e) => onBasicTypeFilterChange(e.target.value)}
            />
          </Grid>
          <Grid size={{ xs: 12, sm: 4, md: 3 }}>
            <Button fullWidth variant="text" color="secondary" onClick={onClearAdvancedFilters}>
              Clear Filters
            </Button>
          </Grid>
        </Grid>
      </Collapse>
    </Card>
  );
}

CatalogFilterBar.propTypes = {
  domain: PropTypes.string.isRequired,
  dataset: PropTypes.string.isRequired,
  query: PropTypes.string.isRequired,
  onQueryChange: PropTypes.func.isRequired,
  showFilters: PropTypes.bool.isRequired,
  onToggleFilters: PropTypes.func.isRequired,
  priceMin: PropTypes.string.isRequired,
  onPriceMinChange: PropTypes.func.isRequired,
  priceMax: PropTypes.string.isRequired,
  onPriceMaxChange: PropTypes.func.isRequired,
  region: PropTypes.string.isRequired,
  onRegionChange: PropTypes.func.isRequired,
  category: PropTypes.string.isRequired,
  onCategoryChange: PropTypes.func.isRequired,
  genericKeywordsContains: PropTypes.string.isRequired,
  onGenericKeywordsContainsChange: PropTypes.func.isRequired,
  brandFilter: PropTypes.string.isRequired,
  onBrandFilterChange: PropTypes.func.isRequired,
  basicTypeFilter: PropTypes.string.isRequired,
  onBasicTypeFilterChange: PropTypes.func.isRequired,
  onClearAdvancedFilters: PropTypes.func.isRequired,
};
