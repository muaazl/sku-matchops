import React from 'react';
import PropTypes from 'prop-types';
import { Button, Chip, CircularProgress } from '@mui/material';
import { CheckCircle, PlayArrow } from '@mui/icons-material';

export function ModelStatusButton({ isLoading, isLoaded, onLoadModels }) {
  if (isLoading) {
    return (
      <Chip
        role="status"
        aria-live="polite"
        icon={<CircularProgress size={14} color="inherit" aria-hidden="true" />}
        label="Loading Models…"
        color="primary"
        variant="filled"
        sx={{ fontWeight: 600, borderRadius: '6px', height: 32, px: 0.5 }}
      />
    );
  }

  if (isLoaded) {
    return (
      <Chip
        role="status"
        icon={<CheckCircle sx={{ fontSize: 16 }} aria-hidden="true" />}
        label="Models Loaded"
        color="success"
        variant="outlined"
        sx={{
          fontWeight: 600,
          borderRadius: '6px',
          height: 32,
          borderColor: 'success.main',
          color: 'success.main',
        }}
      />
    );
  }

  return (
    <Button
      variant="contained"
      size="small"
      color="primary"
      onClick={onLoadModels}
      startIcon={<PlayArrow sx={{ fontSize: 14 }} aria-hidden="true" />}
      sx={{
        textTransform: 'none',
        fontWeight: 600,
        borderRadius: '6px',
        minHeight: 36,
        boxShadow: 'none',
        '&:hover': { boxShadow: 'none' },
      }}
    >
      Load Models
    </Button>
  );
}

ModelStatusButton.propTypes = {
  isLoading: PropTypes.bool.isRequired,
  isLoaded: PropTypes.bool.isRequired,
  onLoadModels: PropTypes.func.isRequired,
};
