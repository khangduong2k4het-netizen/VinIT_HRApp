'use client';

/**
 * The sticky apply card: CV upload (drag and drop), the mandatory consent, a honeypot and submit.
 * Mounted per role (key = position code), so a new role starts with a clean form.
 *
 * Wording version is CONSENT_NOTICE_VERSION in lib/publicApply.ts. When it changes, update that constant and
 * backend PUBLIC_INTAKE_NOTICE_VERSION together.
 */
import { useState, type DragEvent, type FormEvent } from 'react';
import Link from 'next/link';
import {
  Alert, Box, Button, Card, CardContent, Checkbox, CircularProgress, FormControlLabel, IconButton, Stack, Typography,
} from '@mui/material';
import CloudUploadOutlinedIcon from '@mui/icons-material/CloudUploadOutlined';
import InsertDriveFileOutlinedIcon from '@mui/icons-material/InsertDriveFileOutlined';
import CloseIcon from '@mui/icons-material/Close';
import { useI18n } from '@/i18n/I18nProvider';
import { CommitmentBadges } from '@/components/public/ApplySections';
import type { CandidateProfile } from '@/lib/candidateAccount';
import { submitApplication, validateCv, type ApplyFailure } from '@/lib/publicApply';

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

type Props = {
  positionCode: string;
  accountsOn: boolean;
  candidate: CandidateProfile | null;
  onSubmitted: (withdrawalToken: string | null) => void;
};

export default function ApplyForm({ positionCode, accountsOn, candidate, onSubmitted }: Props) {
  const { t } = useI18n();
  const [file, setFile] = useState<File | null>(null);
  const [dragOver, setDragOver] = useState(false);
  const [consentProcessing, setConsentProcessing] = useState(false);
  const [honeypot, setHoneypot] = useState('');
  const [fieldError, setFieldError] = useState<'MISSING' | 'TYPE' | 'SIZE' | 'CONSENT' | null>(null);
  const [failure, setFailure] = useState<ApplyFailure | null>(null);
  const [busy, setBusy] = useState(false);

  const handleFilePick = (picked: File | null) => {
    setFile(picked);
    setFieldError(null);
    setFailure(null);
  };

  const handleDrop = (event: DragEvent) => {
    event.preventDefault();
    setDragOver(false);
    const dropped = event.dataTransfer.files?.[0] || null;
    if (dropped) handleFilePick(dropped);
  };

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (busy) return;
    setFailure(null);
    const problem = validateCv(file);
    if (problem) { setFieldError(problem); return; }
    if (!consentProcessing) { setFieldError('CONSENT'); return; }
    setFieldError(null);
    setBusy(true);
    const result = await submitApplication(positionCode, file as File, consentProcessing, honeypot);
    setBusy(false);
    if (result.ok) onSubmitted(result.withdrawalToken ?? null); else setFailure(result.failure);
  };

  const fieldMessage = fieldError === 'MISSING' ? t('Vui lòng chọn tệp CV.')
    : fieldError === 'TYPE' ? t('Chỉ hỗ trợ tệp PDF, DOCX, JPG hoặc PNG.')
    : fieldError === 'SIZE' ? t('Tệp phải có nội dung và không vượt quá 10 MB.')
    : fieldError === 'CONSENT' ? t('Cần đồng ý cho phép sử dụng thông tin hồ sơ để ứng tuyển.') : '';
  const failureMessage = failure === 'RATE_LIMIT' ? t('Bạn đã gửi quá nhiều lần. Vui lòng thử lại sau.')
    : failure === 'UNAVAILABLE' ? t('Hệ thống tạm thời chưa nhận hồ sơ. Vui lòng thử lại sau.')
    : failure === 'POSITION_CLOSED' ? t('Vị trí không còn nhận hồ sơ.')
    : failure === 'NOTICE_CHANGED' ? t('Nội dung đồng ý đã thay đổi. Vui lòng tải lại trang trước khi nộp hồ sơ.')
    : failure === 'CONSENT' ? t('Cần đồng ý cho phép sử dụng thông tin hồ sơ để ứng tuyển.')
    : failure === 'FILE' ? t('Không thể nhận tệp này. Vui lòng kiểm tra định dạng (PDF, DOCX, JPG, PNG) và thử lại.')
    : failure === 'NETWORK' ? t('Không thể kết nối. Vui lòng thử lại.') : '';

  return (
    <Card component="form" id="apply-form" onSubmit={submit} noValidate sx={{ overflow: 'hidden', scrollMarginTop: 76 }}>
      <Box sx={{ height: 3.5, bgcolor: 'secondary.main' }} />
      <CardContent sx={{ p: { xs: 2.5, md: 3 } }}>
        <Typography variant="h3" sx={{ color: 'text.primary', mb: 0.5 }}>{t('Nộp hồ sơ ứng tuyển')}</Typography>
        <Typography variant="caption" color="text.secondary" display="block" sx={{ mb: 1.5 }}>
          {t('PDF, DOCX, JPG hoặc PNG, tối đa 10 MB.')}
        </Typography>
        <CommitmentBadges />

        {accountsOn && (candidate?.profile_complete ? (
          <Alert severity="success" sx={{ mb: 2 }}>
            {t('Bạn đang nộp hồ sơ với tài khoản')} <strong>{candidate.display_name}</strong> ({candidate.email}, {candidate.phone})
          </Alert>
        ) : candidate ? (
          <Alert severity="info" sx={{ mb: 2 }}>
            <Link href="/apply/account" style={{ color: '#0A2B57', fontWeight: 600 }}>{t('Hoàn tất thông tin tài khoản')}</Link>{' '}
            {t('để hồ sơ được gắn với tài khoản của bạn.')}
          </Alert>
        ) : (
          <Alert severity="info" sx={{ mb: 2 }}>
            <Link href="/apply/account" style={{ color: '#0A2B57', fontWeight: 600 }}>{t('Đăng nhập bằng Google')}</Link>{' '}
            {t('để lưu họ tên, email, số điện thoại và theo dõi hồ sơ đã nộp. Bạn cũng có thể nộp không cần tài khoản.')}
          </Alert>
        ))}

        <Stack spacing={2}>
          {/* Drag-and-drop CV upload zone */}
          {file ? (
            <Box
              sx={{
                p: 1.5,
                borderRadius: '10px',
                border: '1px solid #C7DDF7',
                bgcolor: 'background.tint',
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'space-between',
                gap: 1,
              }}
            >
              <Stack direction="row" spacing={1.25} alignItems="center" sx={{ minWidth: 0 }}>
                <InsertDriveFileOutlinedIcon sx={{ color: 'primary.main', flexShrink: 0 }} />
                <Box sx={{ minWidth: 0 }}>
                  <Typography variant="body2" noWrap sx={{ fontWeight: 600, color: 'primary.main' }}>{file.name}</Typography>
                  <Typography variant="caption" color="text.secondary" className="tabular-nums">
                    {formatBytes(file.size)}
                  </Typography>
                </Box>
              </Stack>
              <IconButton size="small" onClick={() => handleFilePick(null)} aria-label={t('Xóa tệp đã chọn')}>
                <CloseIcon fontSize="small" />
              </IconButton>
            </Box>
          ) : (
            <Box
              component="label"
              onDragOver={e => { e.preventDefault(); setDragOver(true); }}
              onDragLeave={() => setDragOver(false)}
              onDrop={handleDrop}
              sx={{
                display: 'flex',
                flexDirection: 'column',
                alignItems: 'center',
                justifyContent: 'center',
                textAlign: 'center',
                py: 3.25,
                px: 2,
                borderRadius: '10px',
                border: '1.5px dashed',
                borderColor: dragOver ? 'primary.main' : '#CBD5E1',
                bgcolor: dragOver ? 'background.tint' : 'background.subtle',
                cursor: 'pointer',
                transition: 'border-color 0.15s ease, background-color 0.15s ease',
                '&:hover': { borderColor: 'primary.main', bgcolor: '#F1F5FA' },
              }}
            >
              <CloudUploadOutlinedIcon sx={{ fontSize: 32, color: 'primary.main', mb: 0.75 }} />
              <Typography variant="body2" sx={{ fontWeight: 600, color: 'text.primary' }}>
                {t('Kéo thả CV vào đây hoặc bấm để chọn tệp')}
              </Typography>
              <Typography variant="caption" color="text.secondary" sx={{ mt: 0.25 }}>
                PDF, DOCX, JPG, PNG · Max 10 MB
              </Typography>
              <input
                type="file"
                hidden
                disabled={busy}
                accept=".pdf,.docx,.jpg,.jpeg,.png"
                onChange={e => handleFilePick(e.target.files?.[0] || null)}
              />
            </Box>
          )}

          <Box sx={{ p: 1.5, bgcolor: 'background.subtle', borderRadius: '10px', border: '1px solid #E5EAF0' }}>
            <FormControlLabel
              required
              sx={{ alignItems: 'flex-start', m: 0 }}
              control={
                <Checkbox
                  size="small"
                  sx={{ pt: 0.25, pr: 1 }}
                  disabled={busy}
                  checked={consentProcessing}
                  onChange={e => { setConsentProcessing(e.target.checked); setFieldError(null); }}
                />
              }
              label={
                <Typography variant="caption" sx={{ color: '#1E293B', lineHeight: 1.55, display: 'block' }}>
                  {t('Tôi đồng ý cho VinUniversity xử lý hồ sơ, bao gồm hỗ trợ đánh giá bằng AI, để ứng tuyển vị trí này và tham gia Talent Pool cho các vị trí phù hợp khác. Hồ sơ được lưu tối đa 5 năm kể từ khi vị trí tuyển dụng đóng; quyền dùng lại trong Talent Pool có hiệu lực 5 năm từ ngày đồng ý.')}
                </Typography>
              }
            />
            <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mt: 1, pl: 3.5, lineHeight: 1.45 }}>
              {t('Bạn cần đồng ý để nộp hồ sơ. Sau khi nộp, bạn nhận mã để rút lại đồng ý dùng hồ sơ cho vị trí khác; mã chỉ hiển thị một lần.')}
            </Typography>
          </Box>

          {/* Honeypot: invisible to people and assistive technology; bots fill it in. */}
          <Box aria-hidden="true" sx={{ position: 'absolute', left: '-10000px', width: 1, height: 1, overflow: 'hidden' }}>
            <label>Website<input tabIndex={-1} autoComplete="off" value={honeypot} onChange={e => setHoneypot(e.target.value)} /></label>
          </Box>

          {fieldMessage && <Alert severity="error" role="alert">{fieldMessage}</Alert>}
          {failureMessage && <Alert severity="error" role="alert">{failureMessage}</Alert>}

          <Button
            type="submit"
            variant="contained"
            color="secondary"
            size="large"
            fullWidth
            disabled={busy}
          >
            {busy ? <CircularProgress size={20} color="inherit" aria-label={t('Đang gửi')} /> : t('Gửi hồ sơ')}
          </Button>
        </Stack>
      </CardContent>
    </Card>
  );
}
