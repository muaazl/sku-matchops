import React, { useId } from 'react';
import { useTheme } from '@mui/material/styles';
import { Box, Button, CircularProgress, Dialog, Typography } from '@mui/material';
import { Refresh, WifiOff } from '@mui/icons-material';
import { useHealthCheck } from '../../hooks/useHealthCheck';

export default function ServerOfflineModal() {
  const theme = useTheme();
  const titleId = useId();
  const descId = useId();
  const { isOffline, checking, runHealthCheck } = useHealthCheck();

  if (!isOffline) {
    return null;
  }

  return (
    <Dialog
      open={isOffline}
      disableEscapeKeyDown
      aria-labelledby={titleId}
      aria-describedby={descId}
      slotProps={{
        backdrop: {
          sx: {
            backdropFilter: 'blur(8px)',
            backgroundColor: theme.palette.backdropFill,
          },
        },
        paper: {
          sx: {
            maxWidth: 400,
            width: '100%',
            p: 4,
            borderRadius: 2,
            backgroundColor: theme.palette.background.paper,
            color: theme.palette.text.primary,
            textAlign: 'center',
            border: `1px solid ${theme.palette.divider}`,
          },
        },
      }}
    >
      <Box role="alert" aria-live="assertive">
        <Box
          sx={{
            display: 'inline-flex',
            p: 1.5,
            borderRadius: '50%',
            backgroundColor: theme.palette.action.hover,
            mb: 2,
          }}
        >
          <WifiOff sx={{ fontSize: 32, color: theme.palette.text.secondary }} aria-hidden="true" />
        </Box>

        <Typography id={titleId} variant="h6" component="h2" sx={{ fontWeight: 600, mb: 1 }}>
          Server is Offline
        </Typography>

        <Typography id={descId} variant="body2" color="text.secondary" sx={{ mb: 3, lineHeight: 1.5 }}>
          Unable to connect to the backend server. Please check if the server is running and try again.
        </Typography>

        <Button
          variant="contained"
          color="primary"
          fullWidth
          onClick={runHealthCheck}
          disabled={checking}
          startIcon={
            checking ? (
              <CircularProgress size={16} color="inherit" aria-hidden="true" />
            ) : (
              <Refresh sx={{ fontSize: 16 }} aria-hidden="true" />
            )
          }
          sx={{ textTransform: 'none', fontWeight: 600, py: 1, minHeight: 44 }}
        >
          {checking ? 'Checking Connection…' : 'Retry Connection'}
        </Button>
      </Box>
    </Dialog>
  );
}
