import React from 'react';
import PropTypes from 'prop-types';
import { Alert, Button } from '@mui/material';

export function ErrorAlert({ error, fallbackMessage, onRetry, sx }) {
  return (
    <Alert
      severity="error"
      sx={{ mb: 2, ...sx }}
      action={
        onRetry ? (
          <Button color="inherit" size="small" onClick={onRetry}>
            Retry
          </Button>
        ) : null
      }
    >
      {error?.message || fallbackMessage}
    </Alert>
  );
}

ErrorAlert.propTypes = {
  error: PropTypes.object,
  fallbackMessage: PropTypes.string.isRequired,
  onRetry: PropTypes.func,
  sx: PropTypes.object,
};
