'use client';

/** Small labels shown for each position in the list. */
import { Chip, Tooltip, Typography } from '@mui/material';
import { useI18n } from '@/i18n/I18nProvider';
import StatusBadge from '@/components/common/StatusBadge';
import type { Position } from '@/types';

export function PositionStatusBadge({ status }: { status: string }) {
  const { t } = useI18n();
  switch (status) {
    case 'OPEN': return <StatusBadge type="position-open" label={t("Đang mở")} />;
    case 'PAUSED': return <StatusBadge type="position-paused" label={t("Tạm dừng")} />;
    case 'CLOSED': return <StatusBadge type="position-closed" label={t("Đã đóng")} />;
    default: return null;
  }
}

/** Status of the newest criteria version. */
export function CriteriaBadge({ position }: { position: Position }) {
  const { t } = useI18n();
  const labels: Record<string, string> = {
    DRAFT: t("Bản nháp"), PENDING_HR_REVIEW: t("Chờ HR duyệt"),
    PENDING_HM_APPROVAL: t("Chờ HM duyệt"), APPROVED: t("Đã duyệt"), REJECTED: t("Từ chối"),
  };
  const label = position.criteria_status ? (labels[position.criteria_status] || t("Chưa rõ")) : t("Chưa có");
  const description = position.criteria_approved && position.criteria_status !== 'APPROVED'
    ? t("Phiên bản mới nhất chưa hoàn tất; vẫn có phiên bản trước đã duyệt.")
    : t("Trạng thái của phiên bản tiêu chí mới nhất");
  return (
    <Tooltip title={description}>
      <span><StatusBadge type={position.criteria_status === 'APPROVED' ? 'criteria-approved' : 'criteria-draft'} label={label} /></span>
    </Tooltip>
  );
}

/** HR Lead flag on the JD (change requested, or edited by the lead). */
export function JdFlagChip({ position }: { position: Position }) {
  const { t } = useI18n();
  if (!position.jd_flag) return null;
  return (
    <Tooltip title={position.jd_flag_note || ''}>
      <Chip size="small" variant="outlined" color={position.jd_flag === 'CHANGE_REQUESTED' ? 'error' : 'warning'} sx={{ ml: 1 }}
        label={position.jd_flag === 'CHANGE_REQUESTED' ? t("Lead yêu cầu sửa JD") : t("Lead đã sửa JD")} />
    </Tooltip>
  );
}

/** Who runs the position: nobody yet, you, or another recruiter. */
export function OwnerLabel({ position, myId }: { position: Position; myId: string }) {
  const { t } = useI18n();
  if (!position.owner_user_id) return <Chip size="small" color="warning" variant="outlined" label={t("Chưa có người phụ trách")} />;
  if (position.owner_user_id === myId) return <Chip size="small" color="primary" label={t("Bạn phụ trách")} />;
  return <Typography variant="body2" color="text.secondary">{position.owner_name || '-'}</Typography>;
}
