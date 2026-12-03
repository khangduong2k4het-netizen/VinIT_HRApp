'use client';

import * as React from 'react';
import Link from 'next/link';
import { Box, Container, Divider, Stack, Typography } from '@mui/material';
import { useI18n } from '@/i18n/I18nProvider';
import LanguageSwitcher from '@/i18n/LanguageSwitcher';

/** Header + narrow centred body shared by the candidate account pages. */
export default function PublicShell({ children, width = 'sm' }: { children: React.ReactNode; width?: 'sm' | 'md' }) {
  const { t } = useI18n();
  return (
    <Box sx={{ minHeight: '100vh', bgcolor: 'background.default' }}>
      <Box component="header" sx={{ bgcolor: 'background.paper', borderBottom: '1px solid #E5EAF0' }}>
        <Container maxWidth="lg" sx={{ height: 60, display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
          <Stack component={Link} href="/apply" direction="row" spacing={1.5} alignItems="center" sx={{ textDecoration: 'none' }}>
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img src="/vinuni-logo.png" alt="VinUniversity" height={30} style={{ display: 'block' }} />
            <Divider orientation="vertical" flexItem sx={{ my: 1.5 }} />
            <Typography component="span" sx={{ fontWeight: 700, fontSize: 14, color: 'primary.main' }}>
              {t('Cơ hội nghề nghiệp tại VinUni')}
            </Typography>
          </Stack>
          <LanguageSwitcher />
        </Container>
      </Box>
      <Container maxWidth={width} sx={{ py: 5 }}>{children}</Container>
    </Box>
  );
}
