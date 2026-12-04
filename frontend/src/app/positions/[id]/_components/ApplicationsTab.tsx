'use client';

import Link from 'next/link';
import { Box, Button, Card, CardContent, Grid, Typography } from '@mui/material';
import UploadFileIcon from '@mui/icons-material/UploadFile';
import { useI18n } from '@/i18n/I18nProvider';
import CVIntakePanel from '@/components/positions/CVIntakePanel';
import type { PositionDetail } from '../hooks/usePositionDetail';
import type { CvIntake } from '../hooks/useCvIntake';

function CountCard({ label, value, color, border }: { label: string; value?: number; color: string; border?: string }) {
  return (
    <Grid item xs={12} sm={6} md={3}>
      <Card sx={{ border }}>
        <CardContent>
          <Typography variant="caption" color="text.secondary">{label}</Typography>
          <Typography variant="h4" sx={{ fontSize: 24, fontWeight: 'bold', color }}>{value ?? '—'}</Typography>
        </CardContent>
      </Card>
    </Grid>
  );
}

/** CV intake and application counts for HR; a pointer to the shared shortlist for everyone else. */
export default function ApplicationsTab({ detail, intake, onUploadClick }: { detail: PositionDetail; intake: CvIntake; onUploadClick: () => void }) {
  const { t } = useI18n();
  const { position, positionId, approvedCriteria, isOperationRunning, appCounts, roles } = detail;
  if (!position) return null;
  const intakeDisabled = !approvedCriteria || position.status !== 'OPEN' || isOperationRunning;

  if (!roles.isHR) {
    return (
      <Card><CardContent sx={{ textAlign: 'center', py: 6 }}>
        <Typography variant="body1" color="text.secondary" sx={{ mb: 2 }}>{t("Bạn chỉ xem được hồ sơ đã được HR chia sẻ qua shortlist.")}</Typography>
        <Button component={Link} href="/shortlist" variant="contained" color="secondary">{t("Xem shortlist được chia sẻ")}</Button>
      </CardContent></Card>
    );
  }

  const processing = appCounts?.processing || 0;
  const needsReview = appCounts?.needs_review || 0;
  return (
    <>
      <CVIntakePanel
        files={intake.files}
        onFiles={intake.addFiles}
        onRemove={intake.removeFile}
        onUpload={intake.upload}
        uploading={intake.uploading}
        uploadProgress={intake.progress}
        disabled={intakeDisabled}
        error={intake.error}
      />
      <Grid container spacing={3}>
        <CountCard label={t("Tổng hồ sơ")} value={appCounts?.total} color="#0A2B57" />
        <CountCard label={t("Đang xử lý CV")} value={appCounts?.processing} color={processing > 0 ? '#B54708' : '#667085'}
          border={processing > 0 ? '1px solid #B54708' : undefined} />
        <CountCard label={t("Cần HR xem lại")} value={appCounts?.needs_review} color={needsReview > 0 ? '#C72127' : '#667085'}
          border={needsReview > 0 ? '1px solid #FECDCA' : undefined} />
        <CountCard label={t("Đã shortlist")} value={appCounts?.shortlisted} color="#067647" />
        <Grid item xs={12}>
          <Card>
            <CardContent sx={{ textAlign: 'center', py: 6 }}>
              <Typography variant="body1" color="text.secondary" sx={{ mb: 2 }}>{t("Xem bảng xếp hạng, đối chiếu bằng chứng, đánh dấu shortlist và chia sẻ cho Hiring Manager tại trang chuyên dụng.")}</Typography>
              <Box sx={{ display: 'flex', gap: 2, justifyContent: 'center', flexWrap: 'wrap' }}>
                <Button
                  variant="outlined"
                  startIcon={<UploadFileIcon />}
                  onClick={onUploadClick}
                  disabled={intakeDisabled}
                  sx={{ borderColor: 'primary.main', color: 'primary.main' }}
                >{t("Tải lên CV ứng viên")}</Button>
                <Button component={Link} href={`/positions/${positionId}/applicants`} variant="contained" color="secondary">{t("Mở trang xếp hạng & đánh giá")}</Button>
              </Box>
            </CardContent>
          </Card>
        </Grid>
      </Grid>
    </>
  );
}
