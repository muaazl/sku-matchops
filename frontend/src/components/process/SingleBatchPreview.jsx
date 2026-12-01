import React, { useEffect, useState } from 'react';
import PropTypes from 'prop-types';
import {
  Box,
  Button,
  Chip,
  CircularProgress,
  Grid,
  Stack,
  Table,
  TableCell,
  TablePagination,
  TableRow,
  TextField,
  Typography,
} from '@mui/material';
import { PlayArrow } from '@mui/icons-material';
import { DomainSelector, TaskSelector } from '../common/DomainTaskSelectors';
import { PageContainer } from '../common/PageContainer';
import { PageHeader } from '../common/PageHeader';
import { SectionCard } from '../common/SectionCard';
import {
  StyledHeaderCell,
  StyledTableBody,
  StyledTableContainer,
  StyledTableHead,
  StyledTableRow,
} from '../common/StyledTable';

function formatPreviewPrice(rawPrice) {
  if (rawPrice === undefined || rawPrice === null || rawPrice === '') return '0.00';
  const parsed = Number.parseFloat(rawPrice);
  return Number.isFinite(parsed) ? parsed.toFixed(2) : String(rawPrice);
}

export function SingleBatchPreview({
  previewData,
  jobName,
  onJobNameChange,
  onDomainChange,
  onTaskChange,
  isCreatingBatch,
  onCancel,
  onStart,
}) {
  const [page, setPage] = useState(0);
  const [rowsPerPage, setRowsPerPage] = useState(10);

  useEffect(() => {
    setPage(0);
  }, [previewData]);

  const paginatedRows = previewData.rows.slice(page * rowsPerPage, page * rowsPerPage + rowsPerPage);

  return (
    <PageContainer>
      <PageHeader
        title="Confirm SKU Job"
        subtitle="Review and customize parsed SKU details before starting the batch processing job."
      />

      <Box sx={{ mt: 3 }}>
        <SectionCard title="Job Settings & Data Confirmation" subheader={`Total SKU Items: ${previewData.rows.length}`}>
          <Stack spacing={3}>
            <Grid container spacing={2} alignItems="center">
              <Grid size={{ xs: 12, md: 5 }}>
                <TextField
                  label="Job / Sheet Name"
                  value={jobName}
                  onChange={(e) => onJobNameChange(e.target.value)}
                  placeholder="e.g. mrc_8842"
                  fullWidth
                  required
                  error={!jobName.trim()}
                  helperText={!jobName.trim() ? 'Job name is required' : ''}
                />
              </Grid>
              <Grid size={{ xs: 12, md: 7 }}>
                <Stack direction="row" spacing={1.5} useFlexGap flexWrap="wrap" alignItems="center">
                  <Chip
                    label={`Source: ${previewData.source}`}
                    color="info"
                    variant="outlined"
                    sx={{ textTransform: 'capitalize' }}
                  />
                  {onDomainChange ? (
                    <DomainSelector value={previewData.domain} onChange={onDomainChange} />
                  ) : (
                    <Chip
                      label={`Domain: ${previewData.domain}`}
                      color="primary"
                      variant="outlined"
                      sx={{ textTransform: 'capitalize' }}
                    />
                  )}
                  {onTaskChange ? (
                    <TaskSelector value={previewData.task} onChange={onTaskChange} />
                  ) : (
                    <Chip
                      label={`Task: ${previewData.task}`}
                      color="secondary"
                      variant="outlined"
                      sx={{ textTransform: 'capitalize' }}
                    />
                  )}
                </Stack>
              </Grid>
            </Grid>

            <Typography variant="subtitle2" sx={{ fontWeight: 600, color: 'text.secondary' }}>
              Parsed SKUs Preview
            </Typography>

            <StyledTableContainer sx={{ maxHeight: 440 }}>
              <Table stickyHeader size="small" aria-label="parsed skus preview">
                <StyledTableHead>
                  <TableRow>
                    <StyledHeaderCell>SKU Name</StyledHeaderCell>
                    <StyledHeaderCell>Category</StyledHeaderCell>
                    <StyledHeaderCell align="right">Price</StyledHeaderCell>
                    <StyledHeaderCell>Description</StyledHeaderCell>
                  </TableRow>
                </StyledTableHead>
                <StyledTableBody>
                  {paginatedRows.map((row, idx) => (
                    <StyledTableRow key={`${row.name || 'row'}-${page * rowsPerPage + idx}`} hover>
                      <TableCell sx={{ fontWeight: 500 }}>{row.name || '—'}</TableCell>
                      <TableCell>{row.category || '—'}</TableCell>
                      <TableCell align="right" sx={{ fontVariantNumeric: 'tabular-nums' }}>
                        {formatPreviewPrice(row.price)}
                      </TableCell>
                      <TableCell
                        sx={{
                          maxWidth: 250,
                          whiteSpace: 'nowrap',
                          overflow: 'hidden',
                          textOverflow: 'ellipsis',
                        }}
                      >
                        {row.description || '—'}
                      </TableCell>
                    </StyledTableRow>
                  ))}
                </StyledTableBody>
              </Table>
            </StyledTableContainer>

            <TablePagination
              rowsPerPageOptions={[5, 10, 25, 50]}
              component="div"
              count={previewData.rows.length}
              rowsPerPage={rowsPerPage}
              page={page}
              onPageChange={(e, newPage) => setPage(newPage)}
              onRowsPerPageChange={(e) => {
                setRowsPerPage(Number.parseInt(e.target.value, 10));
                setPage(0);
              }}
            />

            <Box
              sx={{
                display: 'flex',
                justifyContent: 'flex-end',
                gap: 2,
                pt: 2,
                borderTop: 1,
                borderColor: 'divider',
              }}
            >
              <Button variant="outlined" color="inherit" onClick={onCancel} disabled={isCreatingBatch}>
                Back
              </Button>
              <Button
                variant="contained"
                color="primary"
                startIcon={
                  isCreatingBatch ? (
                    <CircularProgress size={16} color="inherit" aria-hidden="true" />
                  ) : (
                    <PlayArrow sx={{ fontSize: 16 }} aria-hidden="true" />
                  )
                }
                onClick={onStart}
                disabled={!jobName.trim() || isCreatingBatch}
                sx={{ px: 4, fontWeight: 600 }}
              >
                {isCreatingBatch ? 'Starting...' : 'Start Processing'}
              </Button>
            </Box>
          </Stack>
        </SectionCard>
      </Box>
    </PageContainer>
  );
}

SingleBatchPreview.propTypes = {
  previewData: PropTypes.object.isRequired,
  jobName: PropTypes.string.isRequired,
  onJobNameChange: PropTypes.func.isRequired,
  onDomainChange: PropTypes.func,
  onTaskChange: PropTypes.func,
  isCreatingBatch: PropTypes.bool.isRequired,
  onCancel: PropTypes.func.isRequired,
  onStart: PropTypes.func.isRequired,
};
