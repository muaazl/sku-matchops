import React from 'react';
import PropTypes from 'prop-types';
import { Box, Divider, ListItem, ListItemIcon, ListItemText, Typography } from '@mui/material';
import { Link, useLocation } from 'react-router-dom';
import {
  AutoFixHigh,
  Checklist,
  CloudUpload,
  Dashboard,
  Favorite,
  History,
  Inventory2,
  MenuBook,
  Search,
  Sensors,
  Tune,
} from '@mui/icons-material';
import { Logo } from '../common/Logo';
import {
  Drawer,
  DrawerHeader,
  StyledList,
  StyledListItemButton,
  StyledSidebarFooterList,
  StyledSidebarFooterListItem,
  StyledSidebarFooterText,
} from './SidebarStyled';

export const NAV_SECTIONS = [
  {
    label: 'Workflows',
    items: [
      { title: 'Dashboard', icon: Dashboard, to: '/dashboard' },
      { title: 'Process SKUs', icon: CloudUpload, to: '/process-skus' },
      { title: 'Interactive', icon: AutoFixHigh, to: '/interactive' },
      { title: 'SKU Results', icon: History, to: '/sku-results' },
    ],
  },
  {
    label: 'Data & Rules',
    items: [
      { title: 'Catalog Search', icon: Search, to: '/catalog' },
      { title: 'Rules Engine', icon: Tune, to: '/rules' },
      { title: 'Collections', icon: Inventory2, to: '/collections' },
    ],
  },
  {
    label: 'Operations & Help',
    items: [
      { title: 'Jobs', icon: Checklist, to: '/jobs' },
      { title: 'Requests', icon: Sensors, to: '/requests' },
      { title: 'Guide', icon: MenuBook, to: '/guide' },
    ],
  },
];

export const NAV_ITEMS = NAV_SECTIONS.flatMap((section) => section.items);

function SidebarItem({ title, icon, linkTo, active = false, onNavigate }) {
  return (
    <ListItem disablePadding sx={{ display: 'block' }}>
      <StyledListItemButton
        component={Link}
        to={linkTo}
        isActive={active}
        aria-current={active ? 'page' : undefined}
        onClick={onNavigate}
      >
        <ListItemIcon sx={{ minWidth: 0, mr: 2, justifyContent: 'center' }} aria-hidden="true">
          {icon}
        </ListItemIcon>
        <ListItemText primary={title} />
      </StyledListItemButton>
    </ListItem>
  );
}

SidebarItem.propTypes = {
  title: PropTypes.string.isRequired,
  icon: PropTypes.element.isRequired,
  linkTo: PropTypes.string.isRequired,
  active: PropTypes.bool,
  onNavigate: PropTypes.func,
};

function SidebarContent({ isActive, onNavigate }) {
  return (
    <Box sx={{ display: 'flex', flexDirection: 'column', height: '100%' }}>
      <DrawerHeader sx={{ justifyContent: 'start', paddingLeft: '24px', paddingRight: '24px' }}>
        <Logo width={120} />
      </DrawerHeader>
      <Divider />
      <Box component="nav" aria-label="Primary navigation" sx={{ flexGrow: 1, overflowY: 'auto' }}>
        <StyledList>
          {NAV_SECTIONS.map((section, idx) => (
            <Box key={section.label} sx={{ width: '100%', mb: idx < NAV_SECTIONS.length - 1 ? 1.5 : 0 }}>
              <Typography
                variant="caption"
                color="text.secondary"
                sx={{
                  display: 'block',
                  px: 1.5,
                  py: 0.5,
                  fontWeight: 600,
                  textTransform: 'uppercase',
                  letterSpacing: '0.06em',
                }}
              >
                {section.label}
              </Typography>
              {section.items.map(({ title, icon: Icon, to }) => (
                <SidebarItem
                  key={to}
                  title={title}
                  icon={<Icon sx={{ fontSize: 18 }} />}
                  linkTo={to}
                  active={isActive(to)}
                  onNavigate={onNavigate}
                />
              ))}
            </Box>
          ))}
        </StyledList>
      </Box>
      <StyledSidebarFooterList>
        <StyledSidebarFooterListItem>
          <StyledSidebarFooterText
            variant="caption"
            sx={{
              display: 'flex',
              alignItems: 'center',
              gap: '10px',
              fontSize: '13px',
              fontWeight: 500,
              color: 'text.secondary',
            }}
          >
            <span style={{ display: 'inline-flex', alignItems: 'center', gap: '4px' }}>
              Made with
              <Favorite sx={{ fontSize: 16, color: 'error.main' }} aria-label="love" />
              for
            </span>
            <img
              src="/pickme-logo.png"
              alt="PickMe"
              style={{
                height: '20px',
                width: '20px',
                display: 'block',
              }}
            />
          </StyledSidebarFooterText>
        </StyledSidebarFooterListItem>
      </StyledSidebarFooterList>
    </Box>
  );
}

SidebarContent.propTypes = {
  isActive: PropTypes.func.isRequired,
  onNavigate: PropTypes.func,
};

export default function SkuSidebar({ mobileOpen = false, onMobileClose }) {
  const location = useLocation();
  const isActive = (linkTo) => location.pathname === linkTo || location.pathname.startsWith(`${linkTo}/`);

  return (
    <>
      <Drawer
        variant="temporary"
        open={mobileOpen}
        onClose={onMobileClose}
        sx={{ display: { xs: 'block', md: 'none' } }}
      >
        <SidebarContent isActive={isActive} onNavigate={onMobileClose} />
      </Drawer>
      <Drawer variant="permanent" sx={{ display: { xs: 'none', md: 'block' } }}>
        <SidebarContent isActive={isActive} />
      </Drawer>
    </>
  );
}

SkuSidebar.propTypes = {
  mobileOpen: PropTypes.bool,
  onMobileClose: PropTypes.func,
};
