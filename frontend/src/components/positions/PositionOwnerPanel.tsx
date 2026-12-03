'use client';

// Position owner (the HR Recruiter who runs the position) and the JD flag HR Lead leaves for them.
// HR Lead / Admin: change the owner, ask the owner to edit the JD, remove a flag.
// Owner: mark an "HR Lead edited the JD" flag as seen; a change request clears itself when they save a new JD.
import * as React from 'react';
import { useState } from 'react';
import {
  Alert, Box, Button, Card, CardContent, Checkbox, CircularProgress, Dialog, DialogActions, DialogContent,
  DialogTitle, FormControlLabel, MenuItem, TextField, Typography,
} from '@mui/material';
import { useI18n } from '@/i18n/I18nProvider';
import { positionsApi, usersApi } from '@/lib/api';
import type { Position, UserSummary } from '@/types';

const errorText = (err: any, fallback: string) => {
  const detail = err?.response?.data?.detail;
  return typeof detail === 'string' ? detail : fallback;
};

const formatTime = (value?: string | null) => value ? new Date(value).toLocaleString('vi-VN') : '';

export function PositionOwnerCard({ position, myId, isGlobal, onChanged }: {
  position: Position; myId: string; isGlobal: boolean; onChanged: () => Promise<void> | void;
}) {
  const { t } = useI18n();
  const [open, setOpen] = useState(false);
  const [options, setOptions] = useState<UserSummary[]>([]);
  const [loadingOptions, setLoadingOptions] = useState(false);
  const [ownerId, setOwnerId] = useState('');
  const [keepPrevious, setKeepPrevious] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const openDialog = async () => {
    setOpen(true); setOwnerId(''); setKeepPrevious(false); setError(null); setLoadingOptions(true);
    try {
      const res = await usersApi.list({ role: 'HR_RECRUITER' });
      // The server rejects the position's Hiring Manager with a clear message.
      setOptions((res.data || []).filter((user: UserSummary) => user.user_id !== position.owner_user_id));
    } catch (err) {
      setError(errorText(err, t("Không thể tải danh sách HR Recruiter.")));
    } finally { setLoadingOptions(false); }
  };

  const save = async () => {
    if (!ownerId || saving) return;
    try {
      setSaving(true); setError(null);
      await positionsApi.changeOwner(position.position_id, ownerId, keepPrevious);
      setOpen(false);
      await onChanged();
    } catch (err) {
      setError(errorText(err, t("Không thể đổi người phụ trách.")));
    } finally { setSaving(false); }
  };

  const mine = !!position.owner_user_id && position.owner_user_id === myId;
  return (
    <Card variant="outlined" sx={{ mb: 2.5 }}>
      <CardContent sx={{ py: 1.75, '&:last-child': { pb: 1.75 }, display: 'flex', alignItems: 'center', gap: 2, flexWrap: 'wrap' }}>
        <Box sx={{ minWidth: 0, flex: 1 }}>
          <Typography variant="caption" color="text.secondary">{t("Người phụ trách")}</Typography>
          {position.owner_user_id ? (
            <Typography variant="body1" sx={{ fontWeight: 600 }}>
              {position.owner_name || position.owner_email || '-'}{mine ? ` (${t("bạn")})` : ''}
            </Typography>
          ) : (
            <Typography variant="body1" sx={{ fontWeight: 600, color: 'warning.main' }}>{t("Chưa có người phụ trách")}</Typography>
          )}
          {position.owner_assigned_at && (
            <Typography variant="caption" color="text.secondary">
              {position.owner_assigned_by_name
                ? t("Giao bởi {0} lúc {1}", position.owner_assigned_by_name, formatTime(position.owner_assigned_at))
                : t("Từ {0}", formatTime(position.owner_assigned_at))}
            </Typography>
          )}
        </Box>
        {isGlobal && (
          <Button variant="outlined" size="small" onClick={openDialog}>
            {position.owner_user_id ? t("Đổi người phụ trách") : t("Giao người phụ trách")}
          </Button>
        )}
      </CardContent>

      <Dialog open={open} onClose={() => !saving && setOpen(false)} maxWidth="sm" fullWidth>
        <DialogTitle>{position.owner_user_id ? t("Đổi người phụ trách") : t("Giao người phụ trách")}</DialogTitle>
        <DialogContent>
          {error && <Alert severity="error" sx={{ mt: 1, mb: 2 }}>{t(error)}</Alert>}
          <TextField select fullWidth required label={t("HR Recruiter")} value={ownerId} sx={{ mt: 1 }}
            onChange={e => setOwnerId(e.target.value)} disabled={loadingOptions}
            helperText={loadingOptions ? t("Đang tải…") : options.length ? undefined : t("Không có HR Recruiter khác đang hoạt động.")}>
            {options.map(user => (
              <MenuItem key={user.user_id} value={user.user_id}>{user.display_name}{user.user_id === myId ? ` (${t("bạn")})` : ''}</MenuItem>
            ))}
          </TextField>
          {position.owner_user_id && (
            <FormControlLabel sx={{ mt: 1.5 }}
              control={<Checkbox checked={keepPrevious} onChange={e => setKeepPrevious(e.target.checked)} />}
              label={t("Giữ {0} làm HR Recruiter hỗ trợ (vẫn xem và xử lý hồ sơ)", position.owner_name || t("người phụ trách cũ"))} />
          )}
          <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mt: 1 }}>
            {t("Cờ JD đang mở (nếu có) được chuyển cho người phụ trách mới.")}
          </Typography>
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setOpen(false)} disabled={saving}>{t("Hủy")}</Button>
          <Button variant="contained" onClick={save} disabled={!ownerId || saving}>
            {saving ? <CircularProgress size={18} color="inherit" /> : t("Lưu")}
          </Button>
        </DialogActions>
      </Dialog>
    </Card>
  );
}

export function JdFlagBanner({ position, myId, isGlobal, onEditJd, onChanged }: {
  position: Position; myId: string; isGlobal: boolean; onEditJd: () => void; onChanged: () => Promise<void> | void;
}) {
  const { t } = useI18n();
  const [requestOpen, setRequestOpen] = useState(false);
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const isOwner = !!position.owner_user_id && position.owner_user_id === myId;
  const flag = position.jd_flag;

  const run = async (action: () => Promise<unknown>, fallback: string) => {
    try {
      setBusy(true); setError(null);
      await action();
      setRequestOpen(false); setMessage('');
      await onChanged();
    } catch (err) {
      setError(errorText(err, fallback));
    } finally { setBusy(false); }
  };

  const requestButton = isGlobal && position.owner_user_id && flag !== 'CHANGE_REQUESTED' ? (
    <Button size="small" variant="outlined" onClick={() => { setError(null); setRequestOpen(true); }}>
      {t("Yêu cầu người phụ trách sửa JD")}
    </Button>
  ) : null;

  const requestDialog = (
    <Dialog open={requestOpen} onClose={() => !busy && setRequestOpen(false)} maxWidth="sm" fullWidth>
      <DialogTitle>{t("Yêu cầu người phụ trách sửa JD")}</DialogTitle>
      <DialogContent>
        {error && <Alert severity="error" sx={{ mt: 1, mb: 2 }}>{t(error)}</Alert>}
        <Typography variant="body2" color="text.secondary" sx={{ mt: 1, mb: 2 }}>
          {t("{0} sẽ thấy việc này trong \"Việc cần làm\". Cờ tự gỡ khi họ lưu phiên bản JD mới.", position.owner_name || t("Người phụ trách"))}
        </Typography>
        <TextField label={t("Cần sửa gì")} required fullWidth multiline minRows={4} value={message}
          onChange={e => setMessage(e.target.value)} inputProps={{ maxLength: 2000 }}
          helperText={t("Không ghi thông tin ứng viên vào đây.")} />
      </DialogContent>
      <DialogActions>
        <Button onClick={() => setRequestOpen(false)} disabled={busy}>{t("Hủy")}</Button>
        <Button variant="contained" disabled={busy || !message.trim()}
          onClick={() => run(() => positionsApi.requestJdChange(position.position_id, message.trim()), t("Không thể gửi yêu cầu."))}>
          {t("Gửi yêu cầu")}
        </Button>
      </DialogActions>
    </Dialog>
  );

  if (!flag) {
    return requestButton ? <Box sx={{ mb: 2 }}>{requestButton}{requestDialog}</Box> : null;
  }

  const requested = flag === 'CHANGE_REQUESTED';
  const who = position.jd_flag_by_name || 'HR Lead';
  const title = requested
    ? t("{0} yêu cầu sửa JD", who)
    : t("{0} đã sửa JD (phiên bản {1})", who, position.jd_flag_version_number ?? '?');
  return (
    <Alert severity={requested ? 'error' : 'warning'} sx={{ mb: 2 }}
      action={
        <Box sx={{ display: 'flex', gap: 1, flexWrap: 'wrap', justifyContent: 'flex-end' }}>
          {isOwner && requested && <Button color="inherit" size="small" variant="outlined" onClick={onEditJd}>{t("Sửa JD")}</Button>}
          {isOwner && !requested && (
            <Button color="inherit" size="small" variant="outlined" disabled={busy}
              onClick={() => run(() => positionsApi.acknowledgeJdFlag(position.position_id), t("Không thể cập nhật cờ JD."))}>
              {t("Đã xem")}
            </Button>
          )}
          {isGlobal && (
            <Button color="inherit" size="small" disabled={busy}
              onClick={() => run(() => positionsApi.clearJdFlag(position.position_id), t("Không thể gỡ cờ JD."))}>
              {t("Gỡ cờ")}
            </Button>
          )}
        </Box>
      }>
      <Typography variant="body2" sx={{ fontWeight: 600 }}>{title}</Typography>
      {position.jd_flag_note && (
        <Typography variant="body2" sx={{ whiteSpace: 'pre-wrap', overflowWrap: 'anywhere', mt: 0.5 }}>{position.jd_flag_note}</Typography>
      )}
      <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mt: 0.5 }}>
        {formatTime(position.jd_flag_at)}
        {requested && isOwner ? ` · ${t("Cờ tự gỡ khi bạn lưu phiên bản JD mới.")}` : ''}
        {!requested && isOwner ? ` · ${t("Kiểm tra lại tiêu chí nếu JD thay đổi nhiều.")}` : ''}
      </Typography>
      {error && <Typography variant="caption" color="error" sx={{ display: 'block', mt: 0.5 }}>{t(error)}</Typography>}
      {requestDialog}
    </Alert>
  );
}
