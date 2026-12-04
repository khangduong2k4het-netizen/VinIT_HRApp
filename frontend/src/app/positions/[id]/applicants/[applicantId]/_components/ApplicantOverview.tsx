'use client';

/** File and duplicate warnings, the applicant header with status actions, and the score summary. */
import { useEffect, useState, type ReactNode } from 'react';
import {
  Alert, Box, Button, Card, CardContent, Chip, FormControl, Grid, InputLabel, MenuItem, Select, Typography,
} from '@mui/material';
import GetAppIcon from '@mui/icons-material/GetApp';
import ReplayIcon from '@mui/icons-material/Replay';
import { useI18n } from '@/i18n/I18nProvider';
import { localizeServerMessage } from '@/i18n/serverMessages';
import { useToast } from '@/components/common/ToastProvider';
import StatusBadge from '@/components/common/StatusBadge';
import { applicationsApi, operationsApi } from '@/lib/api';
import { APPLICATION_STATUSES, APPLICATION_TRANSITIONS, isApplicationStatus, type ApplicationStatus } from '@/lib/applicationStatus';
import { errorMessage } from '@/lib/errors';
import type { ApplicationWithAssessment } from '@/types';

const LOW_COVERAGE = 0.7;

/** CV needing HR review (with "process again") and possible duplicates. */
export function FileWarnings({ application, onReprocessed }: { application: ApplicationWithAssessment; onReprocessed: () => Promise<void> | void }) {
  const { t, locale } = useI18n();
  const notify = useToast();
  const [reprocessing, setReprocessing] = useState(false);
  const [reprocessError, setReprocessError] = useState<string | null>(null);
  const [operationId, setOperationId] = useState<string | null>(null);

  const reprocess = async () => {
    if (reprocessing) return;
    try {
      setReprocessing(true);
      setReprocessError(null);
      const res = await applicationsApi.reprocess(application.application_id);
      setOperationId(res.data.operation_id);
      notify(t("Đã đưa CV vào hàng đợi xử lý lại."), 'info');
    } catch (err: any) {
      setReprocessError(errorMessage(err, t("Không thể đưa CV vào hàng đợi xử lý lại.")));
      setReprocessing(false);
    }
  };

  useEffect(() => {
    if (!operationId) return;
    const timer = setInterval(async () => {
      try {
        const res = await operationsApi.getStatus(operationId);
        if (res.data.status === 'COMPLETED') {
          setOperationId(null);
          setReprocessing(false);
          await onReprocessed();
        } else if (res.data.status === 'FAILED') {
          setOperationId(null);
          setReprocessing(false);
          setReprocessError(t("Không thể xử lý lại CV. Vui lòng kiểm tra và thử lại sau."));
        }
      } catch {
        // Keep polling; a transient status read must not cancel the job.
      }
    }, 3000);
    return () => clearInterval(timer);
  }, [operationId, onReprocessed, t]);

  const needsReview = application.file_processing_status === 'NEEDS_HR_REVIEW';
  if (!needsReview && !application.has_duplicate_warning) return null;
  return (
    <Alert severity="warning" sx={{ mb: 2, border: '1px solid #FEDF89' }}>
      {needsReview && (
        <>
          <Typography variant="body2">
            <strong>{t("CV cần được HR xem lại:")}</strong> {application.file_error ? localizeServerMessage(application.file_error, locale) : t("File CV có vấn đề (lỗi xử lý, định dạng quét/OCR cần thiết, hoặc bị mã hóa).")}
          </Typography>
          {application.can_update_status && (
            <Box sx={{ mt: 1, display: 'flex', gap: 1, alignItems: 'center', flexWrap: 'wrap' }}>
              <Button size="small" variant="contained" color="warning" startIcon={<ReplayIcon />} disabled={reprocessing} onClick={reprocess}>
                {reprocessing ? t("Đang xử lý lại…") : t("Xử lý lại CV")}
              </Button>
              {reprocessError && <Typography variant="body2" color="error">{reprocessError}</Typography>}
            </Box>
          )}
        </>
      )}
      {application.has_duplicate_warning && (
        <Typography variant="body2" sx={{ mt: needsReview ? 0.5 : 0 }}>
          <strong>{t("Cảnh báo trùng lặp:")}</strong> {t("Phát hiện hồ sơ có thể đã tồn tại trong hệ thống. Vui lòng kiểm tra lại trước khi đưa ra quyết định.")}</Typography>
      )}
    </Alert>
  );
}

/** Name, badges, CV download and the status picker (only transitions the server allows). */
export function ApplicantHeader({ application, cvUrl, onPickStatus }: {
  application: ApplicationWithAssessment; cvUrl: string | null; onPickStatus: (status: ApplicationStatus) => void;
}) {
  const { t } = useI18n();
  const assessment = application.latest_assessment;
  const currentStatus = isApplicationStatus(application.application_status) ? application.application_status : null;
  const nextStatuses = currentStatus ? APPLICATION_TRANSITIONS[currentStatus] : [];
  const statusLabel = currentStatus ? APPLICATION_STATUSES[currentStatus] : null;

  return (
    <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: 2, flexWrap: 'wrap', mb: 2.5, pb: 2, borderBottom: '1px solid', borderColor: 'divider' }}>
      <Box>
        <Typography variant="h1" sx={{ fontSize: 24, color: 'text.primary', mb: 0.5 }}>
          {application.identity?.display_name || t("Hồ sơ ứng viên")}
        </Typography>
        <Box sx={{ display: 'flex', gap: 1.5, alignItems: 'center', mt: 1, flexWrap: 'wrap' }}>
          <Typography variant="body2" color="text.secondary" className="mono-code">
            ID: {application.application_id.slice(0, 8)}...
          </Typography>
          {application.file_processing_status === 'PROCESSING' && <Chip label={t("Đang xử lý CV")} size="small" />}
          {application.has_duplicate_warning && <Chip label={t("Hồ sơ trùng lặp")} size="small" color="warning" />}
          {assessment?.matching_status === 'MEETS_MANDATORY' && <StatusBadge type="match-meets" label={t("Đáp ứng bắt buộc")} />}
          {assessment?.matching_status === 'NEEDS_HR_VERIFICATION' && <StatusBadge type="match-verify" label={t("Cần HR xác minh")} />}
          {assessment?.matching_status === 'POSSIBLE_MISMATCH' && <StatusBadge type="match-mismatch" label={t("Có dấu hiệu miss-match")} />}
          {statusLabel && <StatusBadge type={statusLabel.badge} label={t(statusLabel.label)} />}
        </Box>
      </Box>

      <Box sx={{ display: 'flex', gap: 1, flexWrap: 'wrap' }}>
        <Button variant="outlined" startIcon={<GetAppIcon />} href={cvUrl || '#'} target="_blank" rel="noreferrer" disabled={!cvUrl}>
          {t("Tải CV gốc")}
        </Button>
        {application.can_update_status && nextStatuses.length > 0 && (
          <FormControl size="small" sx={{ minWidth: 220 }}>
            <InputLabel id="application-status-label">{t("Cập nhật trạng thái")}</InputLabel>
            <Select labelId="application-status-label" value="" label={t("Cập nhật trạng thái")}
              onChange={(e) => { if (isApplicationStatus(e.target.value)) onPickStatus(e.target.value); }}>
              {nextStatuses.map(code => (
                <MenuItem key={code} value={code}>{t(APPLICATION_STATUSES[code].label)}</MenuItem>
              ))}
            </Select>
          </FormControl>
        )}
        {application.can_update_status && currentStatus && nextStatuses.length === 0 && (
          <Chip label={t("Hồ sơ đã kết thúc")} size="small" color="default" />
        )}
      </Box>
    </Box>
  );
}

function ScoreCard({ label, value, color, footer }: { label: string; value: string | number; color: string; footer?: ReactNode }) {
  return (
    <Grid item xs={12} sm={4}>
      <Card>
        <CardContent sx={{ textAlign: 'center' }}>
          <Typography variant="caption" color="text.secondary">{label}</Typography>
          <Typography variant="h3" sx={{ fontSize: 32, fontWeight: 'bold', color, mt: 1 }}>{value}</Typography>
          {footer}
        </CardContent>
      </Card>
    </Grid>
  );
}

/** Low-coverage notice and the three score cards: score, evidence coverage, criteria. */
export function ScoreSummary({ application }: { application: ApplicationWithAssessment }) {
  const { t } = useI18n();
  const assessment = application.latest_assessment;
  if (!assessment) return null;
  const coverage = assessment.evidence_coverage;
  const score = assessment.matching_score;
  const lowCoverage = coverage != null && coverage < LOW_COVERAGE;
  const canViewEvidence = Boolean(application.can_view_assessment_evidence);
  const results = assessment.criterion_results || [];
  const scoreColor = lowCoverage ? '#B54708' : score != null && score >= 80 ? '#067647' : score != null && score >= 60 ? '#0A2B57' : '#B54708';

  return (
    <>
      {lowCoverage && (
        <Alert severity="warning" sx={{ mb: 2 }}>{t("Chưa đủ dữ liệu để xếp hạng ổn định. Điểm chỉ mang tính tham khảo; HR cần kiểm tra bằng chứng trước khi quyết định.")}</Alert>
      )}
      <Grid container spacing={2} sx={{ mb: 3 }}>
        <ScoreCard label={t("Điểm trên tiêu chí đã có bằng chứng")} value={score !== null ? `${score}%` : '-'} color={scoreColor} />
        <ScoreCard label={t("Độ phủ bằng chứng")} value={coverage !== null ? `${Math.round(coverage * 100)}%` : '-'}
          color={(coverage || 0) >= LOW_COVERAGE ? '#067647' : '#B54708'}
          footer={lowCoverage && <Typography variant="caption" color="#B54708">{t("Chưa đủ dữ liệu để xếp hạng ổn định")}</Typography>} />
        <ScoreCard label={t("Số tiêu chí đánh giá")} value={canViewEvidence ? results.length : '—'} color="#0A2B57"
          footer={<Typography variant="caption" color="text.secondary">
            {canViewEvidence ? t("{0} đáp ứng, {1} chưa rõ", results.filter(r => r.outcome === 'MATCH' || r.outcome === 'STRONG_MATCH').length, results.filter(r => r.outcome === 'UNCLEAR').length) : t("Chỉ được phép xem tóm tắt")}
          </Typography>} />
      </Grid>
    </>
  );
}
