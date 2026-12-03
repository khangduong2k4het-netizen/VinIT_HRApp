'use client';

/**
 * Share the selected shortlisted applications with an assigned Hiring Manager, optionally with CV access and a
 * scorecard deadline (F2.02). Stays mounted, so the chosen recipient survives Cancel.
 */
import { useEffect, useState } from 'react';
import {
  Alert, Autocomplete, Box, Button, Chip, Dialog, DialogActions, DialogContent, DialogContentText, DialogTitle,
  FormControlLabel, Switch, TextField, Typography,
} from '@mui/material';
import { useI18n } from '@/i18n/I18nProvider';
import { shortlistApi } from '@/lib/api';
import { errorMessage } from '@/lib/errors';
import type { RankingItem, UserSummary } from '@/types';

type Props = {
  open: boolean;
  onClose: () => void;
  positionId: string;
  /** The applications to share, in list order. */
  selected: RankingItem[];
  onShared: () => void;
};

export default function ShareShortlistDialog({ open, onClose, positionId, selected, onShared }: Props) {
  const { t } = useI18n();
  const [recipient, setRecipient] = useState<UserSummary | null>(null);
  const [recipientQuery, setRecipientQuery] = useState('');
  const [recipientOptions, setRecipientOptions] = useState<UserSummary[]>([]);
  const [allowCv, setAllowCv] = useState(false);
  // Optional scorecard deadline (YYYY-MM-DD); empty = 3 working days.
  const [dueDate, setDueDate] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Only assigned, active Hiring Managers can be recipients.
  useEffect(() => {
    if (!open) return;
    setError(null);
    setDueDate('');
    shortlistApi.getPotentialRecipients(positionId).then(res => setRecipientOptions(res.data || []))
      .catch(() => setError(t("Không thể tải danh sách Hiring Manager.")));
  }, [open, positionId, t]);

  const submit = async () => {
    if (!recipient || selected.length === 0) return;
    try {
      setSubmitting(true); setError(null);
      await shortlistApi.create({
        position_id: positionId,
        shared_with_user_id: recipient.user_id,
        application_ids: selected.map(item => item.application_id),
        note: '',
        allow_cv_view: allowCv,
        // End of the chosen day in the reviewer's local time.
        ...(dueDate ? { due_at: new Date(`${dueDate}T17:00:00`).toISOString() } : {}),
      });
      setRecipient(null);
      setRecipientQuery('');
      setAllowCv(false);
      onShared();
    } catch (err: any) {
      setError(errorMessage(err, t("Không thể chia sẻ shortlist")));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <Dialog open={open} onClose={() => !submitting && onClose()} maxWidth="sm" fullWidth>
      <DialogTitle>{t("Chia sẻ Shortlist cho Hiring Manager")}</DialogTitle>
      <DialogContent>
        <DialogContentText sx={{ mb: 2 }}>{t("Chọn Hiring Manager phụ trách và hồ sơ đang ở trạng thái Shortlist. Người nhận có thể xem trong mục Shortlist.")}</DialogContentText>
        {error && <Alert severity="error" sx={{ mb: 2 }}>{t(error)}</Alert>}
        <Autocomplete
          noOptionsText={t("Chưa có Hiring Manager được phân công")}
          options={recipientOptions}
          getOptionLabel={(opt: any) => opt.display_name || ''}
          isOptionEqualToValue={(opt: any, val: any) => opt.user_id === val?.user_id}
          inputValue={recipientQuery}
          onInputChange={(_, val) => setRecipientQuery(val)}
          value={recipient}
          onChange={(_, val) => setRecipient(val as UserSummary | null)}
          renderInput={(params) => (
            <TextField {...params} label={t("Chọn người nhận (gõ tên để tìm)")} margin="normal" fullWidth required />
          )}
        />
        <Box sx={{ mt: 2 }}>
          <Typography variant="subtitle2" sx={{ mb: 1 }}>{t("              Ứng viên được chia sẻ (")}{selected.length})
          </Typography>
          <Box sx={{ maxHeight: 220, overflowY: 'auto', border: '1px solid #F2F4F7', borderRadius: 1, p: 1 }}>
            {selected.map(i => (
              <Box key={i.application_id} sx={{
                display: 'flex', justifyContent: 'space-between', alignItems: 'center', py: 0.75, px: 1, borderRadius: 1,
                '&:hover': { backgroundColor: '#F9FAFB' },
              }}>
                <Typography variant="body2">{i.candidate_name}</Typography>
                <Chip
                  size="small"
                  label={i.matching_status === 'MEETS_MANDATORY' ? t("Đáp ứng") : t("Cần xem xét")}
                  color={i.matching_status === 'MEETS_MANDATORY' ? 'success' : 'warning'}
                />
              </Box>
            ))}
            {selected.length === 0 && (
              <Typography variant="caption" color="text.secondary">{t("Chưa chọn ứng viên nào. Hãy đánh dấu vào ô chọn ứng viên shortlist.")}</Typography>
            )}
          </Box>
          <FormControlLabel
            control={<Switch checked={allowCv} onChange={(e) => setAllowCv(e.target.checked)} />}
            label={t("Cho phép người nhận xem và tải CV gốc")}
            sx={{ mt: 2 }}
          />
          <TextField type="date" fullWidth size="small" sx={{ mt: 2 }} label={t("Hạn hoàn thành scorecard")}
            value={dueDate} onChange={e => setDueDate(e.target.value)} InputLabelProps={{ shrink: true }}
            inputProps={{ min: new Date().toISOString().slice(0, 10) }}
            helperText={t("Để trống để dùng mặc định 3 ngày làm việc (không tính thứ Bảy, Chủ Nhật; chưa tính ngày lễ). Mỗi ứng viên có một scorecard cho Hiring Manager.")} />
        </Box>
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose} disabled={submitting}>{t("Hủy")}</Button>
        <Button variant="contained" color="secondary" onClick={submit} disabled={!recipient || selected.length === 0 || submitting}>
          {submitting ? t("Đang gửi...") : t("Chia sẻ")}
        </Button>
      </DialogActions>
    </Dialog>
  );
}
