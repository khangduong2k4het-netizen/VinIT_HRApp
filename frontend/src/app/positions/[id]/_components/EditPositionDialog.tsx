'use client';

import { useEffect, useState } from 'react';
import {
  Alert, Box, Button, Dialog, DialogActions, DialogContent, DialogTitle, FormControl, InputLabel, MenuItem, Select, TextField,
} from '@mui/material';
import { useI18n } from '@/i18n/I18nProvider';
import { positionsApi, rubricApi } from '@/lib/api';
import { errorMessage } from '@/lib/errors';
import type { JobFamily, Position } from '@/types';

/** Edit title, job family, level, posting text and status (with a reason, F1.01). Mounted only while open. */
export default function EditPositionDialog({ position, onClose, onSaved }: {
  position: Position; onClose: () => void; onSaved: () => Promise<void> | void;
}) {
  const { t } = useI18n();
  const [title, setTitle] = useState(position.title);
  const [status, setStatus] = useState<Position['status']>(position.status);
  const [statusReason, setStatusReason] = useState('');
  const [familyId, setFamilyId] = useState(position.job_family_id || '');
  const [level, setLevel] = useState(position.level || '');
  const [posting, setPosting] = useState(position.posting_content || '');
  const [families, setFamilies] = useState<JobFamily[]>([]);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    rubricApi.listFamilies().then(res => { if (active) setFamilies(res.data || []); }).catch(() => undefined);
    return () => { active = false; };
  }, []);

  const save = async () => {
    if (!title.trim() || saving) return;
    try {
      setSaving(true); setError(null);
      const statusChanged = position.status !== status;
      await positionsApi.update(position.position_id, {
        title: title.trim(), status,
        ...(statusChanged && statusReason.trim() ? { status_reason: statusReason.trim() } : {}),
        ...(familyId && familyId !== position.job_family_id ? { job_family_id: familyId } : {}),
        ...(level.trim() !== (position.level || '') ? { level: level.trim() } : {}),
        ...(posting.trim() !== (position.posting_content || '').trim() ? { posting_content: posting.trim() } : {}),
      });
      await onSaved();
    } catch (err: any) {
      setError(errorMessage(err, t("Không thể cập nhật vị trí. Vui lòng thử lại.")));
    } finally { setSaving(false); }
  };

  return (
    <Dialog open onClose={() => !saving && onClose()} maxWidth="sm" fullWidth>
      <DialogTitle>{t("Chỉnh sửa vị trí tuyển dụng")}</DialogTitle>
      <DialogContent>
        {error && <Alert severity="error" sx={{ mb: 2 }}>{t(error)}</Alert>}
        <Box sx={{ display: 'grid', gap: 2, pt: 1 }}>
          <TextField autoFocus fullWidth required label={t("Tên vị trí")} value={title} inputProps={{ maxLength: 200 }}
            onChange={e => setTitle(e.target.value)} />
          <TextField select fullWidth label={t("Nhóm ngành")} value={familyId}
            onChange={e => setFamilyId(e.target.value)} helperText={t("Dùng để gợi ý template rubric phù hợp.")}>
            {familyId && !families.some(f => f.job_family_id === familyId) && (
              <MenuItem value={familyId}>{position.job_family || t("Nhóm ngành hiện tại")}</MenuItem>
            )}
            {families.map(f => <MenuItem key={f.job_family_id} value={f.job_family_id}>{f.name}</MenuItem>)}
          </TextField>
          <TextField fullWidth label={t("Cấp bậc")} value={level} inputProps={{ maxLength: 100 }}
            onChange={e => setLevel(e.target.value)} />
          <TextField fullWidth multiline minRows={4} maxRows={12} label={t("Nội dung đăng tuyển (hiện cho ứng viên)")}
            value={posting} inputProps={{ maxLength: 20000 }} onChange={e => setPosting(e.target.value)}
            helperText={t("Giới thiệu, quyền lợi, hạn nộp… Hiện cùng JD trên trang tuyển dụng; không dùng để chấm điểm.")} />
          <FormControl fullWidth>
            <InputLabel id="position-status-label">{t("Trạng thái vị trí")}</InputLabel>
            <Select labelId="position-status-label" label={t("Trạng thái vị trí")} value={status}
              onChange={e => setStatus(e.target.value as Position['status'])}>
              <MenuItem value="OPEN">{t("Đang mở")}</MenuItem>
              <MenuItem value="PAUSED">{t("Tạm dừng")}</MenuItem>
              <MenuItem value="CLOSED">{t("Đã đóng")}</MenuItem>
            </Select>
          </FormControl>
          {status !== position.status && (
            <TextField fullWidth multiline minRows={2} label={t("Lý do thay đổi trạng thái")} value={statusReason}
              onChange={e => setStatusReason(e.target.value)} inputProps={{ maxLength: 1000 }}
              helperText={t("Được lưu trong lịch sử trạng thái của vị trí.")} />
          )}
          {status !== 'OPEN' && <Alert severity="info">{t("Vị trí tạm dừng hoặc đóng sẽ không nhận thêm CV; tác vụ đã chạy không tự hủy. Việc lưu trữ và xóa dữ liệu chưa được tự động thực hiện.")}</Alert>}
        </Box>
      </DialogContent>
      <DialogActions><Button onClick={onClose} disabled={saving}>{t("Hủy")}</Button>
        <Button variant="contained" color="secondary" onClick={save} disabled={!title.trim() || saving}>
          {saving ? t("Đang lưu…") : t("Lưu thay đổi")}</Button>
      </DialogActions>
    </Dialog>
  );
}
