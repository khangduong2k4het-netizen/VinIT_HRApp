'use client';

import * as React from 'react';
import Link from 'next/link';
import { Box, Container, Divider, Stack, Typography } from '@mui/material';
import { useI18n } from '@/i18n/I18nProvider';
import LanguageSwitcher from '@/i18n/LanguageSwitcher';
import { ApplyFooter } from './ApplySections';

/** Header + narrow centred body + footer shared by public candidate pages. */
export default function PublicShell({
  children,
  width = 'sm',
  accountsOn = false,
  subtitle,
}: {
  children: React.ReactNode;
  width?: 'sm' | 'md';
  accountsOn?: boolean;
  subtitle?: string;
}) {
  const { t } = useI18n();
  return (
    <Box sx={{ minHeight: '100vh', display: 'flex', flexDirection: 'column', bgcolor: '#F6F8FB' }}>
      <Box
        component="header"
        sx={{
          position: 'sticky',
          top: 0,
          zIndex: 20,
          bgcolor: 'rgba(255,255,255,0.92)',
          backdropFilter: 'blur(10px)',
          borderBottom: '1px solid #E5EAF0',
        }}
      >
        <Container maxWidth="lg" sx={{ height: 60, display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 2 }}>
          <Stack component={Link} href="/apply" direction="row" spacing={1.5} alignItems="center" sx={{ textDecoration: 'none', minWidth: 0 }}>
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img src="/vinuni-logo.png" alt="VinUniversity" height={30} style={{ display: 'block', flexShrink: 0 }} />
            <Divider orientation="vertical" flexItem sx={{ my: 1.5, display: { xs: 'none', sm: 'block' } }} />
            <Typography
              component="span"
              noWrap
              sx={{ fontWeight: 700, fontSize: 14, color: '#0A2B57', display: { xs: 'none', sm: 'inline' } }}
            >
              {subtitle || t('Cơ hội nghề nghiệp tại VinUni')}
            </Typography>
          </Stack>
          <LanguageSwitcher />
        </Container>
      </Box>
      <Container maxWidth={width} sx={{ py: { xs: 3, md: 5 }, flexGrow: 1 }}>{children}</Container>
      <ApplyFooter accountsOn={accountsOn} />
    </Box>
  );
}
