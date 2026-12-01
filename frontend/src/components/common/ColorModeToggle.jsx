import React from 'react';
import { styled, ToggleButton, ToggleButtonGroup, Tooltip } from '@mui/material';
import { Contrast, DarkMode, LightMode } from '@mui/icons-material';
import { useColorMode } from '../../hooks/useColorMode';

const StyledToggleButtonGroup = styled(ToggleButtonGroup)(({ theme }) => ({
  borderRadius: `${theme.shape.borderRadius}px`,
  border: `1px solid ${theme.palette.divider}`,
  background: theme.palette.background.default,
  padding: '2px',
}));

const StyledToggleButton = styled(ToggleButton)(({ theme }) => ({
  display: 'flex',
  flex: '1 1 0',
  minWidth: '40px',
  height: '36px',
  padding: '6px 10px',
  justifyContent: 'center',
  alignItems: 'center',
  border: 'none',
  background: 'transparent',
  color: theme.palette.text.secondary,
  '&.Mui-selected': {
    borderRadius: theme.shape.borderRadius,
    border: `1px solid ${theme.palette.divider}`,
    background: theme.palette.background.paper,
    color: theme.palette.text.primary,
  },
}));

export default function ColorModeToggle() {
  const { colorMode, setColorMode } = useColorMode();

  const handleModeChange = (_event, newMode) => {
    if (newMode !== null) {
      setColorMode(newMode);
    }
  };

  return (
    <StyledToggleButtonGroup
      value={colorMode}
      exclusive
      onChange={handleModeChange}
      size="small"
      aria-label="Color theme mode"
    >
      <StyledToggleButton value="dark" aria-label="Dark Mode">
        <Tooltip title="Dark Mode">
          <span style={{ display: 'inline-flex', alignItems: 'center', justifyContent: 'center' }}>
            <DarkMode sx={{ fontSize: 18 }} />
          </span>
        </Tooltip>
      </StyledToggleButton>
      <StyledToggleButton value="light" aria-label="Light Mode">
        <Tooltip title="Light Mode">
          <span style={{ display: 'inline-flex', alignItems: 'center', justifyContent: 'center' }}>
            <LightMode sx={{ fontSize: 18 }} />
          </span>
        </Tooltip>
      </StyledToggleButton>
      <StyledToggleButton value="high-contrast" aria-label="High Contrast Mode">
        <Tooltip title="High Contrast Mode">
          <span style={{ display: 'inline-flex', alignItems: 'center', justifyContent: 'center' }}>
            <Contrast sx={{ fontSize: 18 }} />
          </span>
        </Tooltip>
      </StyledToggleButton>
    </StyledToggleButtonGroup>
  );
}
