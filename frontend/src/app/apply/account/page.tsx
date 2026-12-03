'use client';

import * as React from 'react';
import { useCallback, useEffect, useState } from 'react';
import Link from 'next/link';
import {
  Alert, Box, Button, Card, CardContent, Checkbox, Chip, CircularProgress, Divider, FormControlLabel, Stack, TextField, Typography,
} from '@mui/material';
import { useI18n } from '@/i18n/I18nProvider';
import PublicShell from '@/components/public/PublicShell';
import { CONSENT_NOTICE_VERSION } from '@/lib/publicApply';
import {
  GOOGLE_START_URL, deleteCandidateAccount, fetchCandidateConfig, fetchMe, fetchMyApplications, logoutCandidate, saveProfile,
  validPhone, type CandidateApplication, type CandidateConfigState, type CandidateProfile,
} from '@/lib/candidateAccount';

export default function CandidateAccountPage() {
  const { t, dateLocale } = useI18n();
  const [configState, setConfigState] = useState<'loading' | CandidateConfigState>('loading');
  const [me, setMe] = useState<CandidateProfile | null>(null);
  const [apps, setApps] = useState<CandidateApplication[]>([]);
  const [name, setName] = useState('');
  const [phone, setPhone] = useState('');
  const [consent, setConsent] = useState(false);
  const [editing, setEditing] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [urlError, setUrlError] = useState<string | null>(null);
  const [confirmDelete, setConfirmDelete] = useState(false);

  const refresh = useCallback(async (showSpinner = true) => {
    if (showSpinner) setConfigState('loading');
    const state = await fetchCandidateConfig();
    setConfigState(state);
    if (state !== 'enabled') return;
    const profile = await fetchMe();
    setMe(profile);
    if (profile) { setName(n => n || profile.display_name); setPhone(p => p || profile.phone || ''); }
    setApps(profile?.profile_complete ? await fetchMyApplications() : []);
  }, []);
  useEffect(() => {
    setUrlError(new URLSearchParams(window.location.search).get('error'));
    refresh();
  }, [refresh]);

  const submitProfile = async (e: React.FormEvent) => {
    e.preventDefault();
    if (busy) return;
    setError(null);
    if (name.trim().length < 2) { setError(t('Vui lòng nhập họ và tên.')); return; }
    if (!validPhone(phone)) { setError(t('Số điện thoại không hợp lệ.')); return; }
    if (!consent) { setError(t('Cần đồng ý cho phép lưu thông tin tài khoản.')); return; }
    setBusy(true);
    const r = await saveProfile({ display_name: name.trim(), phone: phone.trim(), consent, notice_version: CONSENT_NOTICE_VERSION });
    setBusy(false);
    if (!r.ok) { setError(r.status === 409 ? t('Nội dung đồng ý đã thay đổi. Vui lòng tải lại trang.') : t('Không lưu được thông tin. Vui lòng kiểm tra và thử lại.')); return; }
    setEditing(false);
    await refresh(false);
  };

  const remove = async () => {
    setBusy(true);
    const r = await deleteCandidateAccount();
    setBusy(false);
    if (r.ok) { setMe(null); setApps([]); setConfirmDelete(false); setConsent(false); setName(''); setPhone(''); }
    else setError(t('Không xóa được tài khoản. Vui lòng thử lại.'));
  };

  const urlMessage = urlError === 'cancelled' ? t('Bạn đã hủy đăng nhập Google.')
    : urlError === 'unavailable' ? t('Đăng nhập Google chưa được cấu hình.')
    : urlError ? t('Đăng nhập Google không thành công. Vui lòng thử lại.') : null;

  const profileForm = (
    <Box component="form" onSubmit={submitProfile} noValidate>
      {error && <Alert severity="warning" sx={{ mb: 2 }}>{error}</Alert>}
      <Stack spacing={2}>
        <TextField label={t('Họ và tên')} value={name} onChange={e => setName(e.target.value)} autoComplete="name" required />
        <TextField label={t('Email')} value={me?.email || ''} disabled helperText={t('Email đã được Google xác minh.')} />
        <TextField label={t('Số điện thoại')} value={phone} onChange={e => setPhone(e.target.value)} autoComplete="tel" required />
        <FormControlLabel
          control={<Checkbox checked={consent} onChange={e => setConsent(e.target.checked)} />}
          label={<Typography variant="body2">{t('Tôi đồng ý để VinUniversity lưu họ tên, email và số điện thoại của tôi để tạo tài khoản và liên hệ về hồ sơ ứng tuyển.')}</Typography>}
        />
        <Stack direction="row" spacing={1}>
          <Button type="submit" variant="contained" disabled={busy}>{t('Lưu thông tin')}</Button>
          {editing && <Button onClick={() => setEditing(false)}>{t('Hủy')}</Button>}
        </Stack>
      </Stack>
    </Box>
  );

  const enabled = configState === 'enabled';

  return (
    <PublicShell accountsOn={enabled}>
      {configState === 'loading' && <Box sx={{ textAlign: 'center', py: 6 }}><CircularProgress aria-label={t('Đang tải')} /></Box>}
      {configState === 'error' && (
        <Card><CardContent sx={{ p: { xs: 3, sm: 4 } }}>
          <Alert
            severity="error"
            action={<Button color="inherit" size="small" onClick={() => { void refresh(true); }}>{t('Thử lại')}</Button>}
          >
            {t('Không thể kết nối đến máy chủ. Vui lòng thử lại sau hoặc nộp hồ sơ trực tiếp không cần tài khoản.')}
          </Alert>
          <Button component={Link} href="/apply" variant="outlined" sx={{ mt: 2 }}>
            {t('Quay lại danh sách vị trí')}
          </Button>
        </CardContent></Card>
      )}
      {configState === 'disabled' && (
        <Card><CardContent sx={{ p: { xs: 3, sm: 4 } }}>
          <Alert severity="info" sx={{ mb: 2 }}>
            {t('Tài khoản ứng viên chưa được bật. Bạn vẫn có thể nộp hồ sơ không cần tài khoản.')}
          </Alert>
          <Button component={Link} href="/apply" variant="contained">
            {t('Quay lại danh sách vị trí')}
          </Button>
        </CardContent></Card>
      )}

      {enabled && !me && (
        <Card><CardContent sx={{ p: 4 }}>
          <Typography variant="h1" sx={{ fontSize: 24, color: '#0A2B57', mb: 1 }}>{t('Tài khoản ứng viên')}</Typography>
          <Typography sx={{ color: '#475569', mb: 2 }}>
            {t('Đăng nhập bằng Google để lưu họ tên, email, số điện thoại và theo dõi hồ sơ đã nộp. Chúng tôi không gửi email xác minh và không lưu mật khẩu của bạn.')}
          </Typography>
          {urlMessage && <Alert severity="warning" sx={{ mb: 2 }}>{urlMessage}</Alert>}
          <Button href={GOOGLE_START_URL} variant="contained" size="large">{t('Tiếp tục với Google')}</Button>
          <Typography variant="body2" sx={{ mt: 3, color: '#64748B' }}>
            {t('Tài khoản là tùy chọn: bạn vẫn có thể nộp hồ sơ mà không cần đăng nhập.')} <Link href="/apply">{t('Xem vị trí đang tuyển')}</Link>
          </Typography>
        </CardContent></Card>
      )}

      {enabled && me && (!me.profile_complete || editing) && (
        <Card><CardContent sx={{ p: 4 }}>
          <Typography variant="h1" sx={{ fontSize: 24, color: '#0A2B57', mb: 1 }}>
            {me.profile_complete ? t('Sửa thông tin') : t('Hoàn tất thông tin')}
          </Typography>
          {!me.profile_complete && <Typography sx={{ color: '#475569', mb: 2 }}>{t('Chỉ cần thêm số điện thoại một lần để nhà tuyển dụng liên hệ.')}</Typography>}
          {profileForm}
        </CardContent></Card>
      )}

      {enabled && me && me.profile_complete && !editing && (
        <Card><CardContent sx={{ p: 4 }}>
          <Typography variant="h1" sx={{ fontSize: 24, color: '#0A2B57', mb: 0.5 }}>{t('Tài khoản ứng viên')}</Typography>
          <Typography sx={{ color: '#475569' }}>{me.display_name}</Typography>
          <Typography sx={{ color: '#475569' }}>{me.email} · {me.phone}</Typography>
          <Stack direction="row" spacing={1.5} sx={{ mt: 2 }}>
            <Button component={Link} href="/apply" variant="contained">{t('Xem vị trí đang tuyển')}</Button>
            <Button onClick={() => { setEditing(true); setConsent(false); }}>{t('Sửa thông tin')}</Button>
            <Button onClick={async () => { await logoutCandidate(); setMe(null); setApps([]); }}>{t('Đăng xuất')}</Button>
          </Stack>
          <Divider sx={{ my: 3 }} />
          <Typography sx={{ fontWeight: 700, mb: 1 }}>{t('Hồ sơ đã nộp')}</Typography>
          {apps.length === 0 && <Typography sx={{ color: '#64748B' }}>{t('Bạn chưa nộp hồ sơ nào bằng tài khoản này.')}</Typography>}
          {apps.map((a, i) => (
            <Stack key={`${a.code}-${i}`} direction="row" spacing={1.5} alignItems="center" sx={{ py: 0.75 }}>
              <Typography sx={{ flexGrow: 1 }}>{a.title} ({a.code}) · {new Date(a.submitted_at).toLocaleDateString(dateLocale)}</Typography>
              <Chip size="small" color="success" label={t('Đã gửi tới HR')} />
            </Stack>
          ))}
          <Divider sx={{ my: 3 }} />
          {error && <Alert severity="warning" sx={{ mb: 2 }}>{error}</Alert>}
          {!confirmDelete ? (
            <Button color="error" onClick={() => setConfirmDelete(true)}>{t('Xóa tài khoản')}</Button>
          ) : (
            <Stack spacing={1.5}>
              <Typography variant="body2" sx={{ color: '#475569' }}>
                {t('Xóa tài khoản sẽ xóa họ tên, số điện thoại và email của tài khoản này. Hồ sơ đã nộp vẫn được xử lý theo chính sách lưu trữ; bạn có thể rút đồng ý Talent Pool bằng mã đã nhận khi nộp hồ sơ.')}
              </Typography>
              <Stack direction="row" spacing={1}>
                <Button color="error" variant="contained" disabled={busy} onClick={remove}>{t('Xóa vĩnh viễn')}</Button>
                <Button onClick={() => setConfirmDelete(false)}>{t('Hủy')}</Button>
              </Stack>
            </Stack>
          )}
        </CardContent></Card>
      )}
    </PublicShell>
  );
}
