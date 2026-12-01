import React, { useState } from 'react';
import { useTheme } from '@mui/material/styles';
import { AppBar, Box, CssBaseline, IconButton, Toolbar, Typography } from '@mui/material';
import { Menu as MenuIcon } from '@mui/icons-material';
import { Link, Outlet, useLocation } from 'react-router-dom';
import { useModelStatus } from '../../hooks/useModelStatus';
import { getPageName } from '../../utils/constants';
import ColorModeToggle from '../common/ColorModeToggle';
import { ModelStatusButton } from './ModelStatusButton';
import { DrawerHeader } from './SidebarStyled';
import SkuSidebar from './SkuSidebar';

export default function Layout() {
  const theme = useTheme();
  const location = useLocation();
  const { isLoading, isLoaded, triggerLoadModels } = useModelStatus();
  const [mobileOpen, setMobileOpen] = useState(false);

  return (
    <Box sx={{ display: 'flex' }}>
      <CssBaseline />
      <Box
        component="a"
        href="#main-content"
        sx={{
          position: 'fixed',
          top: -64,
          left: 16,
          zIndex: (t) => t.zIndex.modal + 1,
          bgcolor: 'background.paper',
          color: 'text.primary',
          px: 2,
          py: 1,
          borderRadius: 1,
          border: `2px solid ${theme.palette.primary.main}`,
          textDecoration: 'none',
          fontWeight: 600,
          '&:focus': { top: 12 },
        }}
      >
        Skip to main content
      </Box>
      <AppBar
        position="fixed"
        sx={{
          width: { md: 'calc(100% - 240px)' },
          ml: { md: '240px' },
          zIndex: (t) => t.zIndex.drawer,
          background: theme.palette.background.paper,
          boxShadow: 'none',
          borderBottom: `1px solid ${theme.palette.divider}`,
        }}
      >
        <Toolbar sx={{ gap: 1, minHeight: { xs: 56, sm: 64 } }}>
          <IconButton
            color="inherit"
            aria-label="Open navigation menu"
            onClick={() => setMobileOpen(true)}
            sx={{
              display: { md: 'none' },
              color: theme.palette.text.primary,
              minWidth: 44,
              minHeight: 44,
              ml: -1,
            }}
          >
            <MenuIcon />
          </IconButton>
          <Box
            component="nav"
            aria-label="Breadcrumb"
            sx={{ flexGrow: 1, minWidth: 0, display: 'flex', alignItems: 'center', gap: 1 }}
          >
            <Typography
              component={Link}
              to="/dashboard"
              variant="body1"
              sx={{
                color: location.pathname === '/dashboard' ? theme.palette.text.primary : theme.palette.text.secondary,
                fontWeight: location.pathname === '/dashboard' ? 500 : 400,
                textDecoration: 'none',
                whiteSpace: 'nowrap',
                '&:hover': {
                  color: theme.palette.text.primary,
                  textDecoration: location.pathname === '/dashboard' ? 'none' : 'underline',
                },
              }}
            >
              Home
            </Typography>
            {location.pathname !== '/dashboard' && (
              <>
                <Typography variant="body1" sx={{ color: theme.palette.text.secondary }} aria-hidden="true">
                  /
                </Typography>
                <Typography variant="body1" noWrap sx={{ color: theme.palette.text.primary, fontWeight: 500 }}>
                  {getPageName(location.pathname)}
                </Typography>
              </>
            )}
          </Box>
          <Box sx={{ display: 'flex', alignItems: 'center', gap: { xs: 1, sm: 2 }, flexShrink: 0 }}>
            <ModelStatusButton isLoading={isLoading} isLoaded={isLoaded} onLoadModels={triggerLoadModels} />
            <ColorModeToggle />
          </Box>
        </Toolbar>
      </AppBar>
      <SkuSidebar mobileOpen={mobileOpen} onMobileClose={() => setMobileOpen(false)} />
      <Box component="main" id="main-content" tabIndex={-1} sx={{ flexGrow: 1, minWidth: 0, overflowX: 'clip' }}>
        <DrawerHeader />
        <Outlet />
      </Box>
    </Box>
  );
}
