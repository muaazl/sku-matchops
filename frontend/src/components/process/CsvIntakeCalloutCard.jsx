import React, { useState } from 'react';
import PropTypes from 'prop-types';
import { Box, Button, Card, Chip, Typography } from '@mui/material';
import { Close, CloudUpload, Description } from '@mui/icons-material';

export function CsvIntakeCalloutCard({ file, pastedText, onClearFile, onClearPastedText, onOpenModal, onDropFiles }) {
  const [dragOver, setDragOver] = useState(false);
  const hasContent = Boolean(file || pastedText.trim());

  return (
    <Card
      onDragOver={(e) => {
        if (!onDropFiles) return;
        e.preventDefault();
        setDragOver(true);
      }}
      onDragLeave={() => setDragOver(false)}
      onDrop={(e) => {
        if (!onDropFiles) return;
        e.preventDefault();
        setDragOver(false);
        if (e.dataTransfer?.files?.length) {
          onDropFiles(e.dataTransfer.files);
        }
      }}
      sx={{
        p: { xs: 3, sm: 6 },
        textAlign: 'center',
        border: '2px dashed',
        borderColor: dragOver ? 'primary.main' : 'divider',
        borderRadius: 2,
        backgroundColor: dragOver ? 'action.selected' : 'action.hover',
        display: 'flex',
        flexDirection: 'column',
        alignItems: 'center',
        justifyContent: 'center',
        minHeight: { xs: 280, md: 400 },
        transition: 'border-color 150ms ease, background-color 150ms ease',
        '&:hover': {
          borderColor: 'primary.main',
        },
      }}
    >
      <Box
        sx={{
          width: 64,
          height: 64,
          borderRadius: '50%',
          bgcolor: (t) => t.palette.action.selected,
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          color: 'primary.main',
          mb: 2,
        }}
      >
        <CloudUpload sx={{ fontSize: 36 }} aria-hidden="true" />
      </Box>
      <Typography variant="h6" component="h2" sx={{ fontWeight: 600, mb: 1 }}>
        Have a CSV to process?
      </Typography>
      <Typography variant="body2" color="text.secondary" sx={{ mb: 3, maxWidth: 380, lineHeight: 1.6 }}>
        Drop CSV/TSV or Excel files here, or click below to upload, paste raw rows, or configure bulk jobs.
      </Typography>

      {file ? (
        <Chip
          icon={<Description sx={{ fontSize: 15 }} />}
          label={`${file.name} · ${(file.size / 1024).toFixed(1)} KB`}
          onDelete={onClearFile}
          deleteIcon={<Close sx={{ fontSize: 15 }} />}
          color="primary"
          variant="outlined"
          sx={{ mb: 3, fontWeight: 500 }}
        />
      ) : pastedText.trim() ? (
        <Chip
          icon={<Description sx={{ fontSize: 15 }} />}
          label="Pasted SKU data ready"
          onDelete={onClearPastedText}
          deleteIcon={<Close sx={{ fontSize: 15 }} />}
          color="primary"
          variant="outlined"
          sx={{ mb: 3, fontWeight: 500 }}
        />
      ) : null}

      <Button
        variant="contained"
        startIcon={<CloudUpload sx={{ fontSize: 16 }} aria-hidden="true" />}
        onClick={onOpenModal}
        size="large"
        sx={{ minHeight: 44, px: 4, fontWeight: 600 }}
      >
        {hasContent ? 'Review & Submit CSV' : 'Upload or Paste CSV'}
      </Button>
    </Card>
  );
}

CsvIntakeCalloutCard.propTypes = {
  file: PropTypes.object,
  pastedText: PropTypes.string.isRequired,
  onClearFile: PropTypes.func.isRequired,
  onClearPastedText: PropTypes.func.isRequired,
  onOpenModal: PropTypes.func.isRequired,
  onDropFiles: PropTypes.func,
};
