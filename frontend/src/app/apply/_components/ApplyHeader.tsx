'use client';

/** Sticky brand bar of /apply: logo (back to the list), section links, account, withdrawal and language. */
import Link from 'next/link';
import { Box, Button, Container, Divider, Stack, Typography } from '@mui/material';
import { useI18n } from '@/i18n/I18nProvider';
import LanguageSwitcher from '@/i18n/LanguageSwitcher';
import { HAS_HR_CONTACT } from '@/components/public/ApplySections';
import type { CandidateProfile } from '@/lib/candidateAccount';

type Props = {
  accountsOn: boolean;
  candidate: CandidateProfile | null;
  onHome: () => void;
  /** Scroll to a block of the listing page by element id. */
  onNavigate: (id: string) => void;
};

export default function ApplyHeader({ accountsOn, candidate, onHome, onNavigate }: Props) {
  const { t } = useI18n();
  const navItems = [
    { id: 'vi-tri', label: t('Vị trí đang tuyển') },
    { id: 'tai-sao', label: t('Tại sao làm việc tại VinUni') },
    { id: 'quy-trinh', label: t('Quy trình tuyển dụng') },
    { id: 'cau-hoi', label: t('Câu hỏi thường gặp') },
    ...(HAS_HR_CONTACT ? [{ id: 'lien-he', label: t('Liên hệ') }] : []),
  ];

  return (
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
        <Stack
          direction="row"
          spacing={1.5}
          alignItems="center"
          role="button"
          tabIndex={0}
          onClick={onHome}
          onKeyDown={e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); onHome(); } }}
          sx={{ flexShrink: 0, cursor: 'pointer' }}
        >
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img src="/vinuni-logo.png" alt="VinUniversity" height={30} style={{ display: 'block' }} />
          <Divider orientation="vertical" flexItem sx={{ my: 1.5, display: { xs: 'none', sm: 'block', md: 'none' } }} />
          <Typography component="span" sx={{ fontWeight: 700, fontSize: 14, color: 'primary.main', whiteSpace: 'nowrap', display: { xs: 'none', sm: 'inline', md: 'none' } }}>
            {t('Cơ hội nghề nghiệp tại VinUni')}
          </Typography>
        </Stack>
        <Stack component="nav" aria-label={t('Điều hướng trang')} direction="row" spacing={0.25} sx={{ display: { xs: 'none', md: 'flex' }, flexGrow: 1, justifyContent: 'center' }}>
          {navItems.map(n => (
            <Button key={n.id} size="small" color="inherit" onClick={() => onNavigate(n.id)} sx={{ color: '#334155', fontWeight: 600, whiteSpace: 'nowrap' }}>
              {n.label}
            </Button>
          ))}
        </Stack>
        <Stack direction="row" spacing={1.5} alignItems="center">
          {accountsOn && (
            <Button component={Link} href="/apply/account" size="small" variant="outlined" sx={{ whiteSpace: 'nowrap' }}>
              {candidate ? candidate.display_name : t('Đăng nhập bằng Google')}
            </Button>
          )}
          <Button component={Link} href="/apply/withdraw" size="small" color="inherit" sx={{ color: 'text.secondary', display: { xs: 'none', xl: 'inline-flex' }, whiteSpace: 'nowrap' }}>
            {t('Rút lại đồng ý Talent Pool')}
          </Button>
          <LanguageSwitcher />
        </Stack>
      </Container>
    </Box>
  );
}
