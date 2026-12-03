'use client';

import * as React from 'react';
import { useState } from 'react';
import Link from 'next/link';
import { Alert, Box, Button, Card, CardContent, InputAdornment, Stack, TextField, Typography } from '@mui/material';
import ArrowBackIcon from '@mui/icons-material/ArrowBack';
import ContentPasteIcon from '@mui/icons-material/ContentPaste';
import { useI18n } from '@/i18n/I18nProvider';
import PublicShell from '@/components/public/PublicShell';
import { withdrawTalentPool } from '@/lib/publicApply';

export default function WithdrawPage() {
  const { t } = useI18n();
  const [token, setToken] = useState('');
  const [state, setState] = useState<'idle' | 'invalid' | 'done' | 'error'>('idle');
  const [busy, setBusy] = useState(false);

  const pasteToken = async () => {
    try {
      const text = await navigator.clipboard?.readText();
      if (text) {
        setToken(text.trim());
        setState('idle');
      }
    } catch { /* clipboard unavailable or permission denied */ }
  };

  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    if (busy) return;
    if (!/^[0-9a-fA-F]{64}$/.test(token.trim())) { setState('invalid'); return; }
    setBusy(true);
    setState((await withdrawTalentPool(token)) ? 'done' : 'error');
    setBusy(false);
  };

  return (
    <PublicShell width="sm" subtitle={t('Rút lại đồng ý Talent Pool')}>
      <Button component={Link} href="/apply" size="small" startIcon={<ArrowBackIcon fontSize="small" />} sx={{ mb: 2, color: '#475569' }}>
        {t('Quay lại danh sách vị trí')}
      </Button>
      {state === 'done' ? (
        <Alert severity="success" role="status">{t('Nếu mã hợp lệ, lựa chọn Talent Pool đã được rút.')}</Alert>
      ) : (
        <Card component="form" onSubmit={submit} noValidate sx={{ overflow: 'hidden' }}>
          <Box sx={{ height: 3.5, bgcolor: '#0A2B57' }} />
          <CardContent sx={{ p: { xs: 2.5, sm: 3.5 } }}>
            <Typography component="h1" variant="h1" sx={{ fontSize: 22, color: '#0A2B57', mb: 0.75 }}>
              {t('Rút lại đồng ý Talent Pool')}
            </Typography>
            <Typography variant="body2" color="text.secondary" sx={{ mb: 2.5 }}>
              {t('Nhập mã 64 ký tự bạn đã nhận sau khi nộp hồ sơ để ngừng sử dụng hồ sơ cho các vị trí tuyển dụng khác.')}
            </Typography>
            <Stack spacing={2}>
              <TextField
                label={t('Mã rút lại đồng ý')}
                value={token}
                onChange={e => { setToken(e.target.value); setState('idle'); }}
                error={state === 'invalid'}
                helperText={state === 'invalid' ? t('Mã gồm 64 ký tự (0-9, a-f).') : t('{0}/64 ký tự', token.trim().length)}
                inputProps={{ className: 'mono-code', maxLength: 80 }}
                InputProps={{
                  endAdornment: (
                    <InputAdornment position="end">
                      <Button
                        size="small"
                        onClick={pasteToken}
                        startIcon={<ContentPasteIcon sx={{ fontSize: 15 }} />}
                        aria-label={t('Dán mã')}
                        sx={{ minWidth: 'auto', px: 1, fontSize: 12 }}
                      >
                        {t('Dán')}
                      </Button>
                    </InputAdornment>
                  ),
                }}
                fullWidth
              />
              {state === 'error' && <Alert severity="error">{t('Không thể kết nối. Vui lòng thử lại.')}</Alert>}
              <Button type="submit" variant="contained" color="secondary" disabled={busy} sx={{ alignSelf: 'flex-start' }}>
                {t('Rút lại đồng ý')}
              </Button>
            </Stack>
          </CardContent>
        </Card>
      )}
    </PublicShell>
  );
}
