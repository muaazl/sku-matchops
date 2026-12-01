import React from 'react';
import PropTypes from 'prop-types';
import { Box, Chip, IconButton, Table, TableCell, TableRow, Typography } from '@mui/material';
import { FiberManualRecord, InfoOutlined, Storage } from '@mui/icons-material';
import { COLLECTION_STATUS_COLORS } from '../../utils/constants';
import { EmptyState } from '../common/EmptyState';
import {
  StyledHeaderCell,
  StyledTableBody,
  StyledTableContainer,
  StyledTableHead,
  StyledTableRow,
} from '../common/StyledTable';
import { TableSkeleton } from '../common/TableSkeleton';

export function CollectionsTable({ collections, isLoading, onSelectCollection }) {
  return (
    <StyledTableContainer>
      <Table aria-label="collections table">
        <StyledTableHead>
          <TableRow>
            <StyledHeaderCell width="22%">Name</StyledHeaderCell>
            <StyledHeaderCell width="12%">Status</StyledHeaderCell>
            <StyledHeaderCell width="14%">Points (Approx)</StyledHeaderCell>
            <StyledHeaderCell width="10%">Segments</StyledHeaderCell>
            <StyledHeaderCell width="10%">Shards</StyledHeaderCell>
            <StyledHeaderCell width="24%">Vectors Config</StyledHeaderCell>
            <StyledHeaderCell width="8%" align="right">
              Actions
            </StyledHeaderCell>
          </TableRow>
        </StyledTableHead>
        <StyledTableBody>
          {isLoading ? (
            <TableSkeleton columns={7} rows={5} />
          ) : collections.length === 0 ? (
            <StyledTableRow>
              <TableCell colSpan={7} sx={{ p: 0, border: 'none' }}>
                <EmptyState
                  icon={Storage}
                  title="No vector collections found"
                  description="No collections were found in the connected vector store."
                  minHeight={200}
                />
              </TableCell>
            </StyledTableRow>
          ) : (
            collections.map((row) => {
              const statusColor = row.status === 'green' ? 'success' : row.status === 'yellow' ? 'warning' : 'error';
              return (
                <StyledTableRow
                  key={row.name}
                  hover
                  tabIndex={0}
                  onClick={() => onSelectCollection(row)}
                  onKeyDown={(e) => {
                    if (e.target === e.currentTarget && (e.key === 'Enter' || e.key === ' ')) {
                      e.preventDefault();
                      onSelectCollection(row);
                    }
                  }}
                  sx={{ cursor: 'pointer' }}
                >
                  <TableCell>
                    <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                      <FiberManualRecord
                        sx={{
                          fontSize: 10,
                          color: COLLECTION_STATUS_COLORS[row.status] || 'text.disabled',
                        }}
                        aria-hidden="true"
                      />
                      <Typography variant="body1" sx={{ fontWeight: 500 }}>
                        {row.name}
                      </Typography>
                    </Box>
                  </TableCell>
                  <TableCell>
                    <Chip
                      size="small"
                      label={row.status.toUpperCase()}
                      color={statusColor}
                      sx={{ fontWeight: 600 }}
                      variant="outlined"
                    />
                  </TableCell>
                  <TableCell sx={{ fontVariantNumeric: 'tabular-nums' }}>
                    {row.points_count?.toLocaleString()}
                  </TableCell>
                  <TableCell sx={{ fontVariantNumeric: 'tabular-nums' }}>{row.segments_count}</TableCell>
                  <TableCell sx={{ fontVariantNumeric: 'tabular-nums' }}>{row.shards_count}</TableCell>
                  <TableCell>{row.vectors_config}</TableCell>
                  <TableCell align="right" onClick={(e) => e.stopPropagation()}>
                    <IconButton
                      aria-label="View collection details"
                      onClick={() => onSelectCollection(row)}
                      sx={{ minWidth: 36, minHeight: 36 }}
                    >
                      <InfoOutlined sx={{ fontSize: 18 }} />
                    </IconButton>
                  </TableCell>
                </StyledTableRow>
              );
            })
          )}
        </StyledTableBody>
      </Table>
    </StyledTableContainer>
  );
}

CollectionsTable.propTypes = {
  collections: PropTypes.array.isRequired,
  isLoading: PropTypes.bool.isRequired,
  onSelectCollection: PropTypes.func.isRequired,
};
