import React from 'react';
import PropTypes from 'prop-types';
import {
  Box,
  Button,
  Chip,
  Divider,
  IconButton,
  MenuItem,
  Table,
  TableCell,
  TableRow,
  TextField,
  Tooltip,
} from '@mui/material';
import { InfoOutlined, Search } from '@mui/icons-material';
import { DICT_TYPE_LABELS } from '../../utils/constants';
import { EmptyState } from '../common/EmptyState';
import { SectionCard } from '../common/SectionCard';
import {
  StyledHeaderCell,
  StyledTableBody,
  StyledTableContainer,
  StyledTableHead,
  StyledTableRow,
} from '../common/StyledTable';
import { TableSkeleton } from '../common/TableSkeleton';

function resolveScoreColor(searchMode, scoreVal) {
  if (searchMode === 'pipeline') {
    if (scoreVal >= 5) return 'success';
    if (scoreVal >= 0) return 'primary';
    return 'default';
  }
  if (searchMode === 'hybrid') {
    return scoreVal >= 0.015 ? 'success' : 'primary';
  }
  if (scoreVal >= 0.8) return 'success';
  if (scoreVal >= 0.5) return 'primary';
  return 'default';
}

export function VectorSearchPanel({
  collections,
  collection,
  onCollectionChange,
  searchMode,
  onSearchModeChange,
  searchModes,
  embeddingModel,
  query,
  onQueryChange,
  isSearching,
  onRunSearch,
  results,
  onSelectPayload,
}) {
  return (
    <SectionCard
      title="Vector search"
      subheader={embeddingModel ? `Active embedding model: ${embeddingModel}` : undefined}
      sx={{ mt: 3 }}
    >
      <Box sx={{ display: 'flex', gap: 1.5, flexWrap: 'wrap', alignItems: 'center' }}>
        <TextField
          select
          size="small"
          label="Collection"
          value={collection}
          onChange={(e) => onCollectionChange(e.target.value)}
          sx={{ width: { xs: '100%', sm: 200 } }}
        >
          {collections.map((c) => (
            <MenuItem key={c.name} value={c.name}>
              {c.name}
            </MenuItem>
          ))}
        </TextField>
        <TextField
          select
          size="small"
          label="Mode"
          value={searchMode}
          onChange={(e) => onSearchModeChange(e.target.value)}
          sx={{ width: { xs: '100%', sm: 160 } }}
        >
          {searchModes.map((opt) => (
            <MenuItem key={opt.value} value={opt.value} disabled={Boolean(opt.disabled)}>
              {opt.label}
            </MenuItem>
          ))}
        </TextField>
        <TextField
          size="small"
          label="Search query"
          placeholder="e.g. coca cola 330ml can"
          value={query}
          onChange={(e) => onQueryChange(e.target.value)}
          onKeyDown={(e) => e.key === 'Enter' && onRunSearch()}
          inputProps={{ 'aria-label': 'Search vector collection' }}
          sx={{ flexGrow: 1, minWidth: { xs: '100%', sm: 220 } }}
        />
        <Button
          variant="contained"
          disabled={isSearching}
          startIcon={<Search sx={{ fontSize: 16 }} />}
          onClick={onRunSearch}
          sx={{ minHeight: 40 }}
        >
          {isSearching ? 'Searching…' : 'Search'}
        </Button>
      </Box>

      {(isSearching || results !== null) && (
        <>
          <Divider sx={{ my: 2 }} />
          {isSearching ? (
            <StyledTableContainer sx={{ mt: 2 }}>
              <Table size="small" aria-label="loading vector search results">
                <StyledTableBody>
                  <TableSkeleton columns={collection.endsWith('_tags') ? 4 : 5} rows={4} />
                </StyledTableBody>
              </Table>
            </StyledTableContainer>
          ) : results.length === 0 ? (
            <EmptyState
              icon={Search}
              title="No search results"
              description="No vector items matched your test query. Try adjusting query terms or score threshold."
              minHeight={180}
            />
          ) : (
            <StyledTableContainer sx={{ mt: 2 }}>
              <Table size="small">
                <StyledTableHead>
                  <TableRow>
                    {collection.endsWith('_tags') ? (
                      <>
                        <StyledHeaderCell width="45%">Tag</StyledHeaderCell>
                        <StyledHeaderCell width="30%">Dict Type</StyledHeaderCell>
                      </>
                    ) : (
                      <>
                        <StyledHeaderCell width="25%">Name</StyledHeaderCell>
                        <StyledHeaderCell width="40%">Description</StyledHeaderCell>
                        <StyledHeaderCell width="20%">Seller Category</StyledHeaderCell>
                      </>
                    )}
                    <StyledHeaderCell width="10%">
                      {searchMode === 'pipeline' ? (
                        <Tooltip title="Raw Cross-Encoder reranker logit score">
                          <span>Raw CE Score</span>
                        </Tooltip>
                      ) : (
                        'Score'
                      )}
                    </StyledHeaderCell>
                    <StyledHeaderCell width="5%" align="right">
                      Payload
                    </StyledHeaderCell>
                  </TableRow>
                </StyledTableHead>
                <StyledTableBody>
                  {results.map((r) => {
                    const name = r.payload?.name || r.payload?.tag || 'N/A';
                    const desc = r.payload?.description || '—';
                    const sellerCategory = r.payload?.seller_category || '—';
                    const dictType = r.payload?.dict_type || 'N/A';
                    const dictTypeDisplay = DICT_TYPE_LABELS[dictType] || dictType;

                    const scoreVal = r.score ?? r.raw_cross_score;
                    const scoreFormatted =
                      scoreVal !== undefined && scoreVal !== null ? Number(scoreVal).toFixed(4) : 'N/A';

                    return (
                      <StyledTableRow key={r.id}>
                        {collection.endsWith('_tags') ? (
                          <>
                            <TableCell sx={{ fontWeight: 500 }}>{name}</TableCell>
                            <TableCell>{dictTypeDisplay}</TableCell>
                          </>
                        ) : (
                          <>
                            <TableCell sx={{ fontWeight: 500 }}>{name}</TableCell>
                            <TableCell sx={{ color: 'text.secondary', fontSize: '0.825rem' }}>{desc}</TableCell>
                            <TableCell>{sellerCategory}</TableCell>
                          </>
                        )}
                        <TableCell>
                          <Chip
                            size="small"
                            label={scoreFormatted}
                            color={resolveScoreColor(searchMode, scoreVal)}
                            variant="outlined"
                            sx={{ fontVariantNumeric: 'tabular-nums' }}
                          />
                        </TableCell>
                        <TableCell align="right">
                          <IconButton
                            onClick={() => onSelectPayload(r)}
                            aria-label="View raw payload"
                            sx={{ minWidth: 36, minHeight: 36 }}
                          >
                            <InfoOutlined sx={{ fontSize: 18 }} />
                          </IconButton>
                        </TableCell>
                      </StyledTableRow>
                    );
                  })}
                </StyledTableBody>
              </Table>
            </StyledTableContainer>
          )}
        </>
      )}
    </SectionCard>
  );
}

VectorSearchPanel.propTypes = {
  collections: PropTypes.array.isRequired,
  collection: PropTypes.string.isRequired,
  onCollectionChange: PropTypes.func.isRequired,
  searchMode: PropTypes.string.isRequired,
  onSearchModeChange: PropTypes.func.isRequired,
  searchModes: PropTypes.arrayOf(
    PropTypes.shape({
      value: PropTypes.string.isRequired,
      label: PropTypes.string.isRequired,
      disabled: PropTypes.bool,
    })
  ).isRequired,
  embeddingModel: PropTypes.string,
  query: PropTypes.string.isRequired,
  onQueryChange: PropTypes.func.isRequired,
  isSearching: PropTypes.bool.isRequired,
  onRunSearch: PropTypes.func.isRequired,
  results: PropTypes.array,
  onSelectPayload: PropTypes.func.isRequired,
};
