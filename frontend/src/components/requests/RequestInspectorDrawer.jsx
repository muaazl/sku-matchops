import React, { useId } from 'react';
import PropTypes from 'prop-types';
import {
  Alert,
  Box,
  Button,
  Chip,
  Divider,
  Tab,
  Table,
  TableBody,
  TableCell,
  TableRow,
  Tabs,
  Typography,
} from '@mui/material';
import { HTTP_METHOD_COLORS } from '../../utils/constants';
import { fmtTime } from '../../utils/formatters';
import { CardSkeleton } from '../common/CardSkeleton';
import { HttpStatusChip } from '../common/HttpStatusChip';
import { JsonBlock } from '../common/JsonBlock';
import { KeyValueTable } from '../common/KeyValueTable';
import { SideDrawer } from '../common/SideDrawer';
import { StyledTableContainer } from '../common/StyledTable';
import { TableSkeleton } from '../common/TableSkeleton';

function getHttpStatusText(code) {
  if (code >= 200 && code < 300) return 'Success';
  if (code >= 300 && code < 400) return 'Redirect';
  if (code >= 100 && code < 200) return 'Informational';
  return 'Error';
}

export function RequestInspectorDrawer({
  selectedRow,
  activeTab,
  onTabChange,
  onClose,
  selectedDetail,
  isDetailLoading,
  isDetailError = false,
  detailError,
  onRetryDetail,
  parsedHeaders,
  parsedQueryParams,
}) {
  const tabPrefix = useId();
  const tabIds = [0, 1, 2, 3, 4].map((idx) => `${tabPrefix}-tab-${idx}`);
  const panelIds = [0, 1, 2, 3, 4].map((idx) => `${tabPrefix}-panel-${idx}`);

  return (
    <SideDrawer open={!!selectedRow} onClose={onClose} title="Request Inspector" width={600}>
      {selectedRow && (
        <Box>
          <Box sx={{ display: 'flex', gap: 1.5, alignItems: 'center', mb: 1, flexWrap: 'wrap' }}>
            <Chip
              size="small"
              label={selectedRow.method}
              color={HTTP_METHOD_COLORS[selectedRow.method] || 'default'}
              variant="outlined"
              sx={{ fontWeight: 'bold' }}
            />
            <Box
              component="code"
              sx={{
                fontSize: 13,
                bgcolor: 'action.hover',
                px: 0.75,
                py: 0.25,
                borderRadius: 1,
                wordBreak: 'break-all',
              }}
            >
              {selectedRow.path}
            </Box>
            <HttpStatusChip code={selectedRow.status_code} />
          </Box>

          <Typography variant="caption" color="text.secondary" sx={{ mb: 2, display: 'block' }}>
            ID: <code>{selectedRow.id}</code> · {fmtTime(selectedRow.created_at)}
          </Typography>

          <Divider sx={{ mb: 2 }} />

          <Tabs
            value={activeTab}
            onChange={(e, val) => onTabChange(val)}
            variant="scrollable"
            scrollButtons="auto"
            aria-label="Request details sections"
            sx={{ borderBottom: 1, borderColor: 'divider', mb: 2 }}
          >
            <Tab
              id={tabIds[0]}
              aria-controls={panelIds[0]}
              label="General"
              sx={{ textTransform: 'none', fontWeight: 'bold' }}
            />
            <Tab
              id={tabIds[1]}
              aria-controls={panelIds[1]}
              label="Headers"
              sx={{ textTransform: 'none', fontWeight: 'bold' }}
            />
            <Tab
              id={tabIds[2]}
              aria-controls={panelIds[2]}
              label="Query Params"
              sx={{ textTransform: 'none', fontWeight: 'bold' }}
            />
            <Tab
              id={tabIds[3]}
              aria-controls={panelIds[3]}
              label="Payload (Body)"
              sx={{ textTransform: 'none', fontWeight: 'bold' }}
            />
            <Tab
              id={tabIds[4]}
              aria-controls={panelIds[4]}
              label="Response"
              sx={{ textTransform: 'none', fontWeight: 'bold' }}
            />
          </Tabs>

          {activeTab > 0 && isDetailError && (
            <Alert
              severity="error"
              sx={{ mb: 2 }}
              action={
                onRetryDetail ? (
                  <Button color="inherit" size="small" onClick={() => onRetryDetail()}>
                    Retry
                  </Button>
                ) : null
              }
            >
              {detailError?.message || 'Failed to load request details.'}
            </Alert>
          )}

          <Box role="tabpanel" id={panelIds[activeTab]} aria-labelledby={tabIds[activeTab]}>
            {activeTab === 0 && (
              <StyledTableContainer>
                <Table size="small">
                  <TableBody>
                    <TableRow>
                      <TableCell sx={{ fontWeight: 'bold', width: '35%' }}>Method</TableCell>
                      <TableCell sx={{ fontFamily: 'monospace' }}>{selectedRow.method}</TableCell>
                    </TableRow>
                    <TableRow>
                      <TableCell sx={{ fontWeight: 'bold' }}>Path</TableCell>
                      <TableCell sx={{ fontFamily: 'monospace', wordBreak: 'break-all' }}>{selectedRow.path}</TableCell>
                    </TableRow>
                    <TableRow>
                      <TableCell sx={{ fontWeight: 'bold' }}>Status</TableCell>
                      <TableCell>
                        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                          <HttpStatusChip code={selectedRow.status_code} />
                          <Typography variant="body2" component="span" color="text.secondary">
                            {getHttpStatusText(selectedRow.status_code)}
                          </Typography>
                        </Box>
                      </TableCell>
                    </TableRow>
                    <TableRow>
                      <TableCell sx={{ fontWeight: 'bold' }}>Client IP</TableCell>
                      <TableCell sx={{ fontFamily: 'monospace' }}>{selectedRow.ip_address || '127.0.0.1'}</TableCell>
                    </TableRow>
                    <TableRow>
                      <TableCell sx={{ fontWeight: 'bold' }}>Duration</TableCell>
                      <TableCell sx={{ fontVariantNumeric: 'tabular-nums' }}>{selectedRow.duration_ms} ms</TableCell>
                    </TableRow>
                    <TableRow>
                      <TableCell sx={{ fontWeight: 'bold' }}>Time</TableCell>
                      <TableCell sx={{ fontVariantNumeric: 'tabular-nums' }}>
                        {fmtTime(selectedRow.created_at)}
                      </TableCell>
                    </TableRow>
                  </TableBody>
                </Table>
              </StyledTableContainer>
            )}

            {activeTab === 1 &&
              (isDetailLoading ? (
                <Table size="small">
                  <TableBody>
                    <TableSkeleton columns={2} rows={4} />
                  </TableBody>
                </Table>
              ) : (
                <KeyValueTable data={parsedHeaders} emptyMessage="No headers captured." />
              ))}

            {activeTab === 2 &&
              (isDetailLoading ? (
                <Table size="small">
                  <TableBody>
                    <TableSkeleton columns={2} rows={4} />
                  </TableBody>
                </Table>
              ) : (
                <KeyValueTable data={parsedQueryParams} emptyMessage="No query parameters." />
              ))}

            {activeTab === 3 &&
              (isDetailLoading ? (
                <CardSkeleton height={160} />
              ) : !selectedDetail?.payload_json_redacted ? (
                <Typography variant="body2" color="text.secondary" sx={{ p: 2, textAlign: 'center' }}>
                  No payload recorded.
                </Typography>
              ) : (
                <JsonBlock value={selectedDetail.payload_json_redacted} />
              ))}

            {activeTab === 4 &&
              (isDetailLoading ? (
                <CardSkeleton height={160} />
              ) : !selectedDetail?.response_json ? (
                <Typography variant="body2" color="text.secondary" sx={{ p: 2, textAlign: 'center' }}>
                  No response recorded.
                </Typography>
              ) : (
                <JsonBlock value={selectedDetail.response_json} />
              ))}
          </Box>
        </Box>
      )}
    </SideDrawer>
  );
}

RequestInspectorDrawer.propTypes = {
  selectedRow: PropTypes.object,
  activeTab: PropTypes.number.isRequired,
  onTabChange: PropTypes.func.isRequired,
  onClose: PropTypes.func.isRequired,
  selectedDetail: PropTypes.object,
  isDetailLoading: PropTypes.bool.isRequired,
  isDetailError: PropTypes.bool,
  detailError: PropTypes.object,
  onRetryDetail: PropTypes.func,
  parsedHeaders: PropTypes.object.isRequired,
  parsedQueryParams: PropTypes.object.isRequired,
};
