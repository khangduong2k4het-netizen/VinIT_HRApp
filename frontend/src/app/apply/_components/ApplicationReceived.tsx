'use client';

/** Shown after a successful application: the one-time withdrawal code, next steps and roles in the same unit. */
import { useState } from 'react';
import Link from 'next/link';
import { Box, Button, Card, CardContent, Stack, Typography } from '@mui/material';
import ArrowForwardIcon from '@mui/icons-material/ArrowForward';
import CheckCircleOutlineIcon from '@mui/icons-material/CheckCircleOutline';
import { useI18n } from '@/i18n/I18nProvider';
import { NextStepsTimeline } from '@/components/public/ApplySections';
import { buildWithdrawalReceiptText, type PublicPosition } from '@/lib/publicApply';

type Props = {
  position: PublicPosition | null;
  withdrawalToken: string | null;
  sameUnit: PublicPosition[];
  onOpenPosition: (position: PublicPosition) => void;
  onApplyAnother: () => void;
};

export default function ApplicationReceived({ position, withdrawalToken, sameUnit, onOpenPosition, onApplyAnother }: Props) {
  const { t } = useI18n();
  const [copiedToken, setCopiedToken] = useState(false);

  const copyToken = async () => {
    if (!withdrawalToken) return;
    try {
      await navigator.clipboard.writeText(withdrawalToken);
      setCopiedToken(true);
      window.setTimeout(() => setCopiedToken(false), 2000);
    } catch {
      setCopiedToken(false);
    }
  };

  const downloadReceipt = () => {
    if (!withdrawalToken || !position) return;
    const content = buildWithdrawalReceiptText(position.code, position.title, withdrawalToken, window.location.origin);
    const blob = new Blob([content], { type: 'text/plain;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `vinuni-receipt-${position.code}.txt`;
    a.click();
    URL.revokeObjectURL(url);
  };

  return (
    <Card sx={{ maxWidth: 680, mx: 'auto', overflow: 'hidden' }}>
      <Box sx={{ height: 4, bgcolor: 'success.main' }} />
      <CardContent sx={{ p: { xs: 3, md: 4 } }}>
        <Stack spacing={2.5}>
          <Stack direction="row" spacing={1.5} alignItems="center" role="status">
            <CheckCircleOutlineIcon sx={{ fontSize: 34, color: 'success.main' }} />
            <Box>
              <Typography variant="h2" sx={{ color: 'text.primary' }}>{t('Đã nhận hồ sơ của bạn.')}</Typography>
              <Typography variant="body2" color="text.secondary">
                {t('Bộ phận Nhân sự sẽ xem xét hồ sơ và liên hệ nếu phù hợp.')}
              </Typography>
            </Box>
          </Stack>
          {withdrawalToken && (
            <Box sx={{ p: 2, bgcolor: 'background.subtle', border: '1px solid #E2E8F0', borderRadius: '10px' }}>
              <Typography variant="body2" sx={{ fontWeight: 600, color: 'text.primary' }}>
                {t('Mã để rút lại đồng ý dùng hồ sơ cho các vị trí khác. Hãy lưu mã này, hệ thống chỉ hiển thị một lần:')}
              </Typography>
              <Typography
                component="code"
                className="mono-code"
                sx={{
                  display: 'block',
                  wordBreak: 'break-all',
                  fontSize: 12.5,
                  mt: 1,
                  p: 1.25,
                  bgcolor: 'background.paper',
                  border: '1px solid #CBD5E1',
                  borderRadius: '8px',
                  color: 'primary.main',
                }}
              >
                {withdrawalToken}
              </Typography>
              <Stack direction="row" spacing={1.25} alignItems="center" sx={{ mt: 1.5 }} flexWrap="wrap" useFlexGap>
                <Button size="small" variant="contained" onClick={copyToken}>
                  {copiedToken ? t('Đã sao chép mã') : t('Sao chép mã')}
                </Button>
                <Button size="small" variant="outlined" onClick={downloadReceipt}>
                  {t('Tải biên nhận (.txt)')}
                </Button>
                <Typography variant="caption" color="text.secondary">
                  {t('Rút lại đồng ý tại')}{' '}
                  <Link href="/apply/withdraw" style={{ color: '#0A2B57', fontWeight: 600 }}>/apply/withdraw</Link>
                </Typography>
              </Stack>
            </Box>
          )}
          <NextStepsTimeline />
          {sameUnit.length > 0 && (
            <Box>
              <Typography variant="body2" sx={{ fontWeight: 700, color: 'text.primary', mb: 1 }}>
                {t('Các vị trí khác tại')} {position?.unit}
              </Typography>
              <Stack spacing={1}>
                {sameUnit.map(p => (
                  <Button
                    key={p.code}
                    variant="outlined"
                    color="inherit"
                    sx={{ justifyContent: 'space-between', textAlign: 'left' }}
                    endIcon={<ArrowForwardIcon fontSize="small" />}
                    onClick={() => onOpenPosition(p)}
                  >
                    {p.title}
                  </Button>
                ))}
              </Stack>
            </Box>
          )}
          <Box>
            <Button variant="outlined" onClick={onApplyAnother}>{t('Ứng tuyển vị trí khác')}</Button>
          </Box>
        </Stack>
      </CardContent>
    </Card>
  );
}
