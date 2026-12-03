'use client';

/** Changing an application's status (confirmation with reason and note) and the history of changes. */
import { useState } from 'react';
import {
  Accordion, AccordionDetails, AccordionSummary, Alert, Box, Button, Dialog, DialogActions, DialogContent, DialogTitle,
  TextField, Typography,
} from '@mui/material';
import ExpandMoreIcon from '@mui/icons-material/ExpandMore';
import { useI18n } from '@/i18n/I18nProvider';
import { APPLICATION_STATUSES, isApplicationStatus } from '@/lib/applicationStatus';
import { errorMessage } from '@/lib/errors';
import type { StatusEvent } from '../hooks/useApplicantDetail';

type DialogProps = {
  target: string;
  currentStatus: string;
  onClose: () => void;
  /** Saves the change; a thrown error is shown in the dialog. Resolves false when the user backed out. */
  onSubmit: (reason: string, note: string) => Promise<boolean>;
};

/** Confirm a move to `target`; a rejection needs a reason. Mounted only while open. */
export function StatusChangeDialog({ target, currentStatus, onClose, onSubmit }: DialogProps) {
  const { t } = useI18n();
  const [reason, setReason] = useState('');
  const [note, setNote] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const rejecting = target.startsWith('REJECTED');
  const label = (status: string) => isApplicationStatus(status) ? t(APPLICATION_STATUSES[status].label) : status;

  const submit = async () => {
    if (submitting) return;
    if (rejecting && !reason.trim()) { setError(t("Vui lòng nhập lý do loại hồ sơ.")); return; }
    try {
      setSubmitting(true); setError(null);
      await onSubmit(reason.trim(), note.trim());
    } catch (err: any) {
      setError(errorMessage(err, t("Cập nhật trạng thái không thành công")));
    } finally { setSubmitting(false); }
  };

  return (
    <Dialog open onClose={() => !submitting && onClose()} maxWidth="sm" fullWidth>
      <DialogTitle>{t("Xác nhận chuyển sang: ")}{label(target)}</DialogTitle>
      <DialogContent dividers>
        <Typography variant="body2" sx={{ mb: 2 }}>{t("            Trạng thái hiện tại:")} <strong>{isApplicationStatus(currentStatus) ? label(currentStatus) : ""}</strong>{t(". Quyết định và lý do sẽ được lưu vào lịch sử hồ sơ.")}</Typography>
        {error && <Alert severity="error" sx={{ mb: 2 }}>{t(error)}</Alert>}
        {rejecting && (
          <TextField label={t("Lý do loại hồ sơ")} required fullWidth multiline minRows={2} value={reason}
            onChange={e => setReason(e.target.value)} inputProps={{ maxLength: 1000 }} sx={{ mb: 2 }} />
        )}
        <TextField label={t("Ghi chú (tùy chọn)")} fullWidth multiline minRows={2} value={note}
          onChange={e => setNote(e.target.value)} inputProps={{ maxLength: 2000 }} />
      </DialogContent>
      <DialogActions sx={{ p: 2 }}>
        <Button onClick={onClose} disabled={submitting}>{t("Hủy")}</Button>
        <Button variant="contained" color={rejecting ? 'error' : 'secondary'}
          disabled={submitting || (rejecting && !reason.trim())} onClick={submit}>
          {submitting ? t("Đang lưu…") : t("Xác nhận")}
        </Button>
      </DialogActions>
    </Dialog>
  );
}

export function StatusHistory({ history, error }: { history: StatusEvent[]; error: string | null }) {
  const { t, dateLocale } = useI18n();
  const label = (status: string | null) => status && isApplicationStatus(status) ? t(APPLICATION_STATUSES[status].label) : status;
  return (
    <Accordion disableGutters elevation={0} sx={{ mb: 3, border: '1px solid', borderColor: 'divider', borderRadius: '10px !important', '&:before': { display: 'none' } }}>
      <AccordionSummary expandIcon={<ExpandMoreIcon />} aria-controls="status-history-content" id="status-history-header">
        <Typography fontWeight={600}>{t("Lịch sử trạng thái ")}{history.length > 0 && `(${history.length})`}</Typography>
      </AccordionSummary>
      <AccordionDetails id="status-history-content">
        {error ? <Alert severity="error">{t(error)}</Alert> : history.length === 0 ? (
          <Typography variant="body2" color="text.secondary">{t("Chưa có thay đổi trạng thái.")}</Typography>
        ) : history.map(event => (
          <Box key={event.event_id} sx={{ py: 1.5, borderTop: '1px solid #EDF1F5' }}>
            <Typography variant="body2" fontWeight={600}>
              {label(event.previous_status) || '—'} →{' '}{label(event.new_status)}
            </Typography>
            <Typography variant="caption" color="text.secondary">{event.changed_by_name || 'HR'} · {new Date(event.changed_at).toLocaleString(dateLocale)}</Typography>
            {event.reason && <Typography variant="body2" sx={{ mt: 0.5, whiteSpace: 'pre-wrap' }}>{t("Lý do: ")}{event.reason}</Typography>}
            {event.note && <Typography variant="body2" color="text.secondary" sx={{ whiteSpace: 'pre-wrap' }}>{t("Ghi chú: ")}{event.note}</Typography>}
          </Box>
        ))}
      </AccordionDetails>
    </Accordion>
  );
}
