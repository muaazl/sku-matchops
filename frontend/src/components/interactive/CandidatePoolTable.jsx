import React from 'react';
import PropTypes from 'prop-types';
import { Paper, Table, TableBody, TableCell, TableContainer, TableHead, TableRow, Tooltip } from '@mui/material';

export function CandidatePoolTable({ candidates, showRawScore = false }) {
  return (
    <TableContainer component={Paper} variant="outlined">
      <Table size="small">
        <TableHead>
          <TableRow>
            <TableCell sx={{ fontWeight: 700 }}>#</TableCell>
            <TableCell sx={{ fontWeight: 700 }}>Catalog Name</TableCell>
            <TableCell sx={{ fontWeight: 700 }}>Brand</TableCell>
            <TableCell sx={{ fontWeight: 700 }}>BasicType</TableCell>
            {showRawScore && (
              <TableCell sx={{ fontWeight: 700 }} align="right">
                <Tooltip title="Raw Cross-Encoder reranker logit score before post-processing">
                  <span>Raw CE Score</span>
                </Tooltip>
              </TableCell>
            )}
            <TableCell sx={{ fontWeight: 700 }} align="right">
              <Tooltip title="Calibrated Cross-Encoder confidence score after logic checks">
                <span>Final CE Score</span>
              </Tooltip>
            </TableCell>
          </TableRow>
        </TableHead>
        <TableBody>
          {(candidates || []).map((c, idx) => (
            <TableRow key={`${c.catalog_name || 'cand'}-${idx}`}>
              <TableCell sx={{ fontVariantNumeric: 'tabular-nums' }}>{idx + 1}</TableCell>
              <TableCell sx={{ fontWeight: 600 }}>{c.catalog_name}</TableCell>
              <TableCell>{c.brand || '-'}</TableCell>
              <TableCell>{c.basic_type || '-'}</TableCell>
              {showRawScore && (
                <TableCell align="right" sx={{ fontVariantNumeric: 'tabular-nums' }}>
                  {c.raw_cross_score?.toFixed(4)}
                </TableCell>
              )}
              <TableCell align="right" sx={{ fontWeight: 600, fontVariantNumeric: 'tabular-nums' }}>
                {c.final_cross_score?.toFixed(4)}
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </TableContainer>
  );
}

CandidatePoolTable.propTypes = {
  candidates: PropTypes.array,
  showRawScore: PropTypes.bool,
};
