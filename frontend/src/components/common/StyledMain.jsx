import { styled } from '@mui/material/styles';

const StyledMain = styled('div')(({ theme }) => ({
  height: '100vh',
  scrollBehavior: 'smooth',
  '@media (prefers-reduced-motion: reduce)': {
    scrollBehavior: 'auto',
  },
  scrollbarWidth: 'thin',

  '& *::-webkit-scrollbar': {
    width: '6px',
    height: '6px',
  },

  '& *::-webkit-scrollbar-track': {
    background: theme.palette.background.default,
  },

  '& *::-webkit-scrollbar-thumb': {
    background: theme.palette.nativeScrollbarBg,
    borderRadius: '6px',
  },
}));

export default StyledMain;
