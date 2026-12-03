'use client';

import { Box, Card, CardContent, Typography } from '@mui/material';
import { useI18n } from '@/i18n/I18nProvider';
import type { PositionStatusEvent } from '@/types';

/** Status changes of the position (open, paused, closed) with who made them and why. */
export default function HistoryTab({ statusEvents }: { statusEvents: PositionStatusEvent[] }) {
  const { t, dateLocale } = useI18n();
  const label = (status?: string | null) =>
    status === 'OPEN' ? t("Đang mở") : status === 'PAUSED' ? t("Tạm dừng") : status === 'CLOSED' ? t("Đã đóng") : '—';

  return (
    <Card variant="outlined"><CardContent>
      <Typography variant="h4" sx={{ mb: 1.5 }}>{t("Lịch sử trạng thái vị trí")}</Typography>
      {statusEvents.length === 0 ? (
        <Typography color="text.secondary">{t("Vị trí chưa thay đổi trạng thái kể từ khi tạo.")}</Typography>
      ) : statusEvents.map(event => (
        <Box key={event.event_id} sx={{ py: 1, borderTop: '1px solid #EDF1F5' }}>
          <Typography variant="body2" fontWeight={600}>
            {label(event.previous_status)} → {label(event.new_status)} · {event.changed_by_name || t("Người thay đổi")}
          </Typography>
          <Typography variant="caption">{new Date(event.changed_at).toLocaleString(dateLocale)}</Typography>
          {event.reason && <Typography variant="body2" color="text.secondary" sx={{ whiteSpace: 'pre-wrap', mt: 0.5 }}>{event.reason}</Typography>}
        </Box>
      ))}
    </CardContent></Card>
  );
}
