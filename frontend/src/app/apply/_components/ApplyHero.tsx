'use client';

/** Hero of the listing: search, unit shortcuts, live counts and the three steps to apply. */
import Link from 'next/link';
import { Box, Button, Chip, Container, Divider, Grid, InputAdornment, Stack, TextField, Typography } from '@mui/material';
import SearchIcon from '@mui/icons-material/Search';
import { useI18n } from '@/i18n/I18nProvider';
import type { CandidateProfile } from '@/lib/candidateAccount';
import type { PositionBrowser } from '../hooks/usePositionBrowser';

type Props = {
  browser: PositionBrowser;
  accountsOn: boolean;
  candidate: CandidateProfile | null;
};

export default function ApplyHero({ browser, accountsOn, candidate }: Props) {
  const { t } = useI18n();
  const { positions, search, setSearch, unitFacets, unitFilter, setUnitFilter, locationCount } = browser;

  return (
    <Box
      sx={{
        background: 'linear-gradient(135deg, #0A2B57 0%, #134D8B 100%)',
        color: 'common.white',
        borderBottom: '3px solid #C72127',
        py: { xs: 4, md: 6 },
      }}
    >
      <Container maxWidth="lg">
        <Grid container spacing={{ xs: 3, md: 5 }} alignItems="stretch">
          <Grid item xs={12} md={7} sx={{ display: 'flex', flexDirection: 'column', justifyContent: 'center' }}>
            <Typography variant="overline" sx={{ color: 'rgba(255,255,255,0.75)', letterSpacing: '0.1em' }}>
              VinUniversity Careers
            </Typography>
            <Typography component="h1" sx={{ fontSize: { xs: 28, md: 40 }, fontWeight: 700, letterSpacing: '-0.02em', lineHeight: 1.15, mt: 0.75 }}>
              {t('Cùng xây dựng VinUniversity')}
            </Typography>
            <Typography sx={{ color: 'rgba(255,255,255,0.85)', mt: 1.5, fontSize: { xs: 15, md: 16.5 } }}>
              {t('Khám phá các vị trí đang mở tại các phòng ban và đơn vị của VinUniversity, rồi nộp hồ sơ trực tuyến trong vài phút.')}
            </Typography>
            <TextField
              fullWidth
              size="medium"
              placeholder={t('Tìm theo tên vị trí, mã tuyển dụng, đơn vị hoặc địa điểm...')}
              value={search}
              onChange={e => setSearch(e.target.value)}
              inputProps={{ 'aria-label': t('Tìm vị trí') }}
              sx={{ mt: 3, bgcolor: 'background.paper', borderRadius: '10px', '& fieldset': { border: 'none' } }}
              InputProps={{
                startAdornment: (
                  <InputAdornment position="start">
                    <SearchIcon sx={{ color: 'text.muted' }} />
                  </InputAdornment>
                ),
              }}
            />
            {unitFacets.length > 1 && (
              <Stack direction="row" spacing={1} alignItems="center" flexWrap="wrap" useFlexGap sx={{ mt: 2 }}>
                <Typography sx={{ color: 'rgba(255,255,255,0.75)', fontSize: 13, fontWeight: 600 }}>{t('Duyệt theo đơn vị:')}</Typography>
                {unitFacets.slice(0, 5).map(f => (
                  <Chip
                    key={f.value}
                    size="small"
                    clickable
                    label={`${f.value} (${f.count})`}
                    onClick={() => setUnitFilter(unitFilter === f.value ? '' : f.value)}
                    sx={{
                      color: 'common.white', fontWeight: 600, border: '1px solid rgba(255,255,255,0.35)',
                      bgcolor: unitFilter === f.value ? 'rgba(255,255,255,0.28)' : 'rgba(255,255,255,0.08)',
                      '&:hover': { bgcolor: 'rgba(255,255,255,0.2)' },
                    }}
                  />
                ))}
              </Stack>
            )}
            {positions && positions.length > 0 && (
              <Stack direction="row" spacing={{ xs: 3, md: 4.5 }} sx={{ mt: 3.5 }} data-testid="hero-stats">
                {[
                  [positions.length, t('vị trí đang mở')],
                  [unitFacets.length, t('đơn vị')],
                  ...(locationCount > 0 ? [[locationCount, t('địa điểm')]] : []),
                ].map(([n, label]) => (
                  <Box key={String(label)}>
                    <Typography sx={{ fontSize: { xs: 26, md: 32 }, fontWeight: 700, lineHeight: 1 }}>{n}</Typography>
                    <Typography sx={{ color: 'rgba(255,255,255,0.78)', fontSize: 13, mt: 0.5 }}>{label}</Typography>
                  </Box>
                ))}
              </Stack>
            )}
          </Grid>
          <Grid item xs={12} md={5}>
            <Box sx={{ height: '100%', bgcolor: 'rgba(255,255,255,0.1)', border: '1px solid rgba(255,255,255,0.22)', borderRadius: '14px', p: { xs: 2.5, md: 3 }, display: 'flex', flexDirection: 'column', justifyContent: 'center' }}>
              <Typography component="h2" sx={{ fontSize: 17, fontWeight: 700, mb: 2 }}>{t('Ứng tuyển trong 3 bước')}</Typography>
              <Stack spacing={2}>
                {[
                  [t('Chọn vị trí'), t('Xem mô tả công việc và yêu cầu của đơn vị tuyển dụng.')],
                  [t('Tải CV lên'), t('PDF, DOCX, JPG hoặc PNG, tối đa 10 MB.')],
                  [t('Theo dõi hồ sơ'), t('Bộ phận Nhân sự xem xét hồ sơ. Đăng nhập bằng Google (không bắt buộc) để xem hồ sơ đã gửi tới HR chưa.')],
                ].map(([title, body], i) => (
                  <Stack key={title} direction="row" spacing={1.75} alignItems="flex-start">
                    <Box sx={{ width: 28, height: 28, borderRadius: '50%', bgcolor: 'secondary.main', color: 'common.white', fontSize: 13, fontWeight: 700, display: 'grid', placeItems: 'center', flexShrink: 0 }}>{i + 1}</Box>
                    <Box>
                      <Typography sx={{ fontWeight: 600, fontSize: 14.5 }}>{title}</Typography>
                      <Typography sx={{ color: 'rgba(255,255,255,0.8)', fontSize: 13.5 }}>{body}</Typography>
                    </Box>
                  </Stack>
                ))}
              </Stack>
              <Divider sx={{ my: 2.25, borderColor: 'rgba(255,255,255,0.2)' }} />
              <Typography sx={{ color: 'rgba(255,255,255,0.85)', fontSize: 13 }}>
                {t('Nộp ẩn danh vẫn được. Đăng nhập bằng Google để theo dõi hồ sơ đã gửi tới HR chưa.')}
              </Typography>
              {accountsOn && (
                <Button
                  component={Link}
                  href="/apply/account"
                  size="small"
                  variant="contained"
                  sx={{ mt: 1.5, alignSelf: 'flex-start', bgcolor: 'background.paper', color: 'primary.main', fontWeight: 700, '&:hover': { bgcolor: '#E8EEF7' } }}
                >
                  {candidate ? t('Xem hồ sơ đã nộp') : t('Đăng nhập để theo dõi hồ sơ')}
                </Button>
              )}
            </Box>
          </Grid>
        </Grid>
      </Container>
    </Box>
  );
}
