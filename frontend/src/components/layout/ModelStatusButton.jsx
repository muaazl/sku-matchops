import React from 'react';
import PropTypes from 'prop-types';
import { Button, Chip, CircularProgress } from '@mui/material';
import { CheckCircle, PlayArrow } from '@mui/icons-material';

const SHARED_CONTROL_SX = {
  boxSizing: 'border-box',
  height: 36,
  minHeight: 36,
  minWidth: 172,
  borderRadius: '6px',
  fontSize: '0.875rem',
  fontWeight: 600,
  lineHeight: 1.4,
  whiteSpace: 'nowrap',
};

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
        sx={SHARED_CONTROL_SX}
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
          ...SHARED_CONTROL_SX,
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
      startIcon={<PlayArrow sx={{ fontSize: 16 }} aria-hidden="true" />}
      sx={{
        ...SHARED_CONTROL_SX,
        px: 1.5,
        py: 0,
        textTransform: 'none',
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
