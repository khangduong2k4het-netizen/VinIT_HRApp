'use client';

/** One open role: the job description on the left and the sticky apply form (passed as `form`) on the right. */
import { useState, type ReactNode } from 'react';
import {
  Box, Button, Card, CardContent, Chip, CircularProgress, Divider, Grid, Stack, Typography, useMediaQuery, useTheme,
} from '@mui/material';
import ArrowBackIcon from '@mui/icons-material/ArrowBack';
import LinkIcon from '@mui/icons-material/Link';
import { useI18n } from '@/i18n/I18nProvider';
import CollapsibleText from '@/components/public/CollapsibleText';
import JdText from '@/components/public/JdText';
import { JobSnapshot } from '@/components/public/ApplySections';
import { positionShareUrl, type PublicPosition, type PublicPositionDetail } from '@/lib/publicApply';

type Props = {
  position: PublicPosition;
  detail: PublicPositionDetail | null;
  detailLoading: boolean;
  onBack: () => void;
  form: ReactNode;
};

export default function JobDetail({ position, detail, detailLoading, onBack, form }: Props) {
  const { t } = useI18n();
  // Below the two-column layout the form sits under the whole job description, so the text is clamped there.
  const narrow = useMediaQuery(useTheme().breakpoints.down('lg'));
  const [linkCopied, setLinkCopied] = useState(false);

  const copyLink = async () => {
    try {
      await navigator.clipboard.writeText(positionShareUrl(window.location.origin, position.code));
      setLinkCopied(true);
      window.setTimeout(() => setLinkCopied(false), 2000);
    } catch { setLinkCopied(false); }
  };

  return (
    <Box>
      <Button
        size="small"
        startIcon={<ArrowBackIcon fontSize="small" />}
        onClick={onBack}
        sx={{ mb: 2, color: 'text.secondary' }}
      >
        {t('Quay lại danh sách vị trí')}
      </Button>

      {/* 2-Column Editorial Job Detail + Sticky Apply Card */}
      <Grid container spacing={3} alignItems="flex-start">
        <Grid item xs={12} lg={7.5}>
          <Card>
            <CardContent sx={{ p: { xs: 2.5, md: 3.5 } }}>
              <Stack direction="row" spacing={1} flexWrap="wrap" useFlexGap sx={{ mb: 1.5 }}>
                <Chip size="small" label={position.code} className="mono-code" sx={{ bgcolor: 'background.tint', color: 'primary.main', border: '1px solid #C7DDF7' }} />
                {position.employment_type && <Chip size="small" label={position.employment_type} variant="outlined" />}
              </Stack>
              <Stack direction="row" spacing={1} alignItems="flex-start" justifyContent="space-between">
                <Typography component="h1" variant="h1" sx={{ color: 'text.primary' }}>{position.title}</Typography>
                <Button size="small" variant="outlined" color="inherit" startIcon={<LinkIcon fontSize="small" />} onClick={copyLink} sx={{ flexShrink: 0, whiteSpace: 'nowrap' }}>
                  {linkCopied ? t('Đã sao chép liên kết') : t('Sao chép liên kết')}
                </Button>
              </Stack>
              <JobSnapshot position={{ ...position, ...(detail || {}) }} />

              {narrow && (
                <Button
                  variant="contained"
                  fullWidth
                  sx={{ mt: 2, minHeight: 44 }}
                  onClick={() => document.getElementById('apply-form')?.scrollIntoView({ behavior: 'smooth', block: 'start' })}
                >
                  {t('Nộp hồ sơ ngay')}
                </Button>
              )}

              <Divider sx={{ my: 2.5 }} />

              {detailLoading && <CircularProgress size={22} aria-label={t('Đang tải')} />}

              {detail?.posting_content && (
                <Box sx={{ mb: 3 }}>
                  <Typography variant="h3" sx={{ color: 'primary.main', mb: 1 }}>{t('Thông tin tuyển dụng')}</Typography>
                  <CollapsibleText enabled={narrow}>
                    <JdText text={detail.posting_content} />
                  </CollapsibleText>
                </Box>
              )}

              {detail?.jd && (
                <Box>
                  {detail?.posting_content && <Divider sx={{ my: 2.5 }} />}
                  <Typography variant="h3" sx={{ color: 'primary.main', mb: 1 }}>{t('Mô tả công việc')}</Typography>
                  <CollapsibleText enabled={narrow}>
                    <JdText text={detail.jd} body2 />
                  </CollapsibleText>
                </Box>
              )}
            </CardContent>
          </Card>
        </Grid>

        <Grid item xs={12} lg={4.5} sx={{ position: { lg: 'sticky' }, top: { lg: 80 } }}>
          {form}
        </Grid>
      </Grid>
    </Box>
  );
}
