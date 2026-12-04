'use client';

/** Sticky bar: who is open, where in the queue, quick decisions and previous / next. */
import Link from 'next/link';
import { Box, Button, Tooltip, Typography } from '@mui/material';
import NavigateNextIcon from '@mui/icons-material/NavigateNext';
import NavigateBeforeIcon from '@mui/icons-material/NavigateBefore';
import { useI18n } from '@/i18n/I18nProvider';
import StickyActionBar from '@/components/common/StickyActionBar';
import type { ApplicationWithAssessment } from '@/types';

type Props = {
  application: ApplicationWithAssessment;
  positionId: string;
  navigation: { index: number; total: number; previousId?: string; nextId?: string };
  busy: boolean;
  onQuickStatus: (status: 'SHORTLIST' | 'INTERVIEW') => void;
  onReject: () => void;
};

export default function ApplicantActionBar({ application, positionId, navigation, busy, onQuickStatus, onReject }: Props) {
  const { t } = useI18n();
  const assessment = application.latest_assessment;
  const status = application.application_status;
  const canDecide = !!application.can_update_status;
  const applicantHref = (id: string) => `/positions/${positionId}/applicants/${id}`;

  return (
    <StickyActionBar>
      <Box sx={{ display: 'flex', alignItems: 'center', gap: 1.25, flexWrap: 'wrap' }}>
        <Box sx={{ minWidth: 200, flex: 1 }}>
          <Typography variant="body1" fontWeight={700} color="primary.main">{application.identity?.display_name || t("Hồ sơ ứng viên")}</Typography>
          <Typography variant="caption" color="text.secondary">
            {navigation.index >= 0
              ? t("Hồ sơ {0}/{1} trong hàng đợi đang xem", navigation.index + 1, navigation.total)
              : t("Đang xem chi tiết hồ sơ")}
            {assessment?.matching_score != null ? ` · ${t("Điểm matching")} ${assessment.matching_score}%` : ''}
            {assessment?.evidence_coverage != null ? ` · ${t("Độ phủ bằng chứng")} ${Math.round(assessment.evidence_coverage * 100)}%` : ''}
          </Typography>
        </Box>
        {canDecide && (status === 'NEW' || status === 'IN_REVIEW') && (
          <Button variant="contained" color="success" size="small" disabled={busy} onClick={() => onQuickStatus('SHORTLIST')}>
            {busy ? t("Đang lưu…") : t("Đưa vào Shortlist")}
          </Button>
        )}
        {canDecide && status === 'SHORTLIST' && (
          <Button variant="contained" color="primary" size="small" disabled={busy} onClick={() => onQuickStatus('INTERVIEW')}>
            {busy ? t("Đang lưu…") : t("Mời phỏng vấn")}
          </Button>
        )}
        {canDecide && (status === 'NEW' || status === 'IN_REVIEW' || status === 'SHORTLIST') && (
          <Button variant="outlined" color="error" size="small" disabled={busy} onClick={onReject}>
            {t("Loại hồ sơ")}
          </Button>
        )}
        {navigation.previousId ? (
          <Tooltip title={t('Phím tắt: K')}>
            <Button component={Link} href={applicantHref(navigation.previousId)} variant="outlined" size="small" startIcon={<NavigateBeforeIcon />}>{t("Hồ sơ trước")}</Button>
          </Tooltip>
        ) : (
          <Button variant="outlined" size="small" startIcon={<NavigateBeforeIcon />} disabled>{t("Hồ sơ trước")}</Button>
        )}
        {navigation.nextId ? (
          <Tooltip title={t('Phím tắt: J')}>
            <Button component={Link} href={applicantHref(navigation.nextId)} variant="contained" color="secondary" size="small" endIcon={<NavigateNextIcon />}>{t("Hồ sơ tiếp theo")}</Button>
          </Tooltip>
        ) : (
          <Button variant="outlined" size="small" endIcon={<NavigateNextIcon />} disabled>{t("Hồ sơ tiếp theo")}</Button>
        )}
      </Box>
    </StickyActionBar>
  );
}
