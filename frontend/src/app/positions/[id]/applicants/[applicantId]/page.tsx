'use client';

/**
 * One applicant: decisions, scores, evidence beside the CV, profile, interviews, letters, notes, duplicates and
 * status history (plan 6.5 split). Loading lives in hooks/useApplicantDetail.ts, previous / next in
 * hooks/useApplicantNavigation.ts, and the header, bars and status dialog in _components/.
 */
import { useEffect, useState } from 'react';
import { useParams } from 'next/navigation';
import Link from 'next/link';
import { Alert, Box, Button, Card, CardContent, CircularProgress, Grid, Typography } from '@mui/material';
import ArrowBackIcon from '@mui/icons-material/ArrowBack';
import { useI18n } from '@/i18n/I18nProvider';
import { useToast } from '@/components/common/ToastProvider';
import TalentPoolPanel from '@/components/talent-pool/TalentPoolPanel';
import { useOverrideGate } from '@/components/applicants/OverrideReasonDialog';
import CandidateProfilePanel from '@/components/candidates/CandidateProfilePanel';
import EvidenceCard from '@/components/candidates/EvidenceCard';
import CVDocumentViewer from '@/components/candidates/CVDocumentViewer';
import HRNotesPanel from '@/components/candidates/HRNotesPanel';
import CrossDuplicatesPanel from '@/components/candidates/CrossDuplicatesPanel';
import CandidateEmailPanel, { type EmailRequest } from '@/components/candidates/CandidateEmailPanel';
import InterviewPanel from '@/components/candidates/InterviewPanel';
import { applicationsApi, evidenceSignoffsApi } from '@/lib/api';
import { errorMessage } from '@/lib/errors';
import type { EvidenceSignoffReasonCode } from '@/types';
import { useApplicantDetail } from './hooks/useApplicantDetail';
import { useApplicantNavigation } from './hooks/useApplicantNavigation';
import ApplicantActionBar from './_components/ApplicantActionBar';
import { ApplicantHeader, FileWarnings, ScoreSummary } from './_components/ApplicantOverview';
import { StatusChangeDialog, StatusHistory } from './_components/StatusParts';

export default function ApplicantDetailPage() {
  const { t } = useI18n();
  const params = useParams();
  const positionId = params.id as string;
  const applicantId = params.applicantId as string;
  const notify = useToast();
  const overrideGate = useOverrideGate();
  const { application, loading, error, setError, history, historyError, signoffs, setSignoffs, cvUrl, cvError, loadData } =
    useApplicantDetail(positionId, applicantId);
  const [statusTarget, setStatusTarget] = useState<string | null>(null);
  // After moving to interview or rejection, offer the matching letter (HR still reviews and sends it).
  const [emailRequest, setEmailRequest] = useState<EmailRequest>(null);
  const [selectedPage, setSelectedPage] = useState(1);
  const [selectedEvidenceId, setSelectedEvidenceId] = useState<string | null>(null);
  const [signoffVersion, setSignoffVersion] = useState(0);
  const [quickBusy, setQuickBusy] = useState(false);
  const navigation = useApplicantNavigation(positionId, applicantId, !!application?.can_update_status, !!statusTarget);
  // Moving to another applicant clears the evidence selection and returns the CV to page 1.
  useEffect(() => { setSelectedEvidenceId(null); setSelectedPage(1); }, [applicantId]);

  const offerLetter = (template: 'INTERVIEW_INVITE' | 'REJECTION') =>
    setEmailRequest({ applicationId: applicantId, template, trigger: 'STATUS_CHANGE', nonce: Date.now() });

  const changeStatus = async (target: string, reason: string, note: string) => {
    const decision = await overrideGate.confirm(applicantId, target);
    if (!decision) return false;
    const fullNote = [note, decision.overrideNote].filter(Boolean).join('\n') || undefined;
    await applicationsApi.updateStatus(applicantId, target, reason || undefined, fullNote, decision.overrideReasonCode);
    setStatusTarget(null);
    notify(t("Đã cập nhật trạng thái hồ sơ"));
    if (target === 'INTERVIEW') offerLetter('INTERVIEW_INVITE');
    else if (target.startsWith('REJECTED')) offerLetter('REJECTION');
    await loadData();
    return true;
  };

  const handleQuickStatus = async (target: 'SHORTLIST' | 'INTERVIEW') => {
    if (!application || quickBusy) return;
    try {
      setQuickBusy(true);
      setError(null);
      const decision = await overrideGate.confirm(applicantId, target);
      if (!decision) return;
      if (application.application_status === 'NEW' && target === 'SHORTLIST') {
        await applicationsApi.updateStatus(applicantId, 'IN_REVIEW');
      }
      await applicationsApi.updateStatus(applicantId, target, undefined, decision.overrideNote, decision.overrideReasonCode);
      notify(t("Đã cập nhật trạng thái hồ sơ"));
      if (target === 'INTERVIEW') offerLetter('INTERVIEW_INVITE');
      await loadData();
    } catch (err: any) {
      setError(errorMessage(err, t("Cập nhật trạng thái không thành công")));
    } finally {
      setQuickBusy(false);
    }
  };

  const handleEvidenceSignoff = async (
    resultId: string,
    payload: { verdict: 'CONFIRMED' | 'DISPUTED'; reason_code?: EvidenceSignoffReasonCode; note?: string },
  ) => {
    const res = await evidenceSignoffsApi.signoff(resultId, payload);
    setSignoffs(prev => ({ ...prev, [resultId]: res.data }));
    setSignoffVersion(v => v + 1);
  };

  const jumpToPage = (page: number) => { if (page >= 1) setSelectedPage(page); };

  if (loading) {
    return (
      <Box sx={{ display: 'flex', justifyContent: 'center', mt: 10 }}>
        <CircularProgress color="secondary" />
      </Box>
    );
  }

  if (!application) {
    return <Alert severity="error" action={<Button onClick={() => loadData(true)}>{t("Thử lại")}</Button>}>{t(error || "Không tìm thấy hồ sơ ứng viên")}</Alert>;
  }

  const assessment = application.latest_assessment;
  const criteriaResults = assessment?.criterion_results || [];
  const canViewEvidence = Boolean(application.can_view_assessment_evidence);
  const document = application.documents?.[0];
  const isPdf = document?.mime_type === 'application/pdf' || /\.pdf$/i.test(document?.original_filename || '');
  const isImage = /^image\/(jpeg|png)$/.test(document?.mime_type || '') || /\.(jpe?g|png)$/i.test(document?.original_filename || '');

  return (
    <Box>
      <Button component={Link} href={application.can_update_status ? navigation.listHref : '/shortlist'}
        startIcon={<ArrowBackIcon />} sx={{ color: 'primary.main', mb: 2 }}>
        {application.can_update_status ? t("Quay lại danh sách xếp hạng") : t("Quay lại shortlist")}
      </Button>

      <ApplicantActionBar application={application} positionId={positionId} navigation={navigation} busy={quickBusy}
        onQuickStatus={handleQuickStatus} onReject={() => setStatusTarget('REJECTED_SCREENING')} />

      {application.can_update_status && <TalentPoolPanel applicationId={applicantId} refreshKey={application.application_status} />}

      <FileWarnings application={application} onReprocessed={loadData} />
      <ApplicantHeader application={application} cvUrl={cvUrl} onPickStatus={setStatusTarget} />
      <ScoreSummary application={application} />

      {error && (
        <Alert severity="error" sx={{ mb: 3 }} onClose={() => setError(null)}>
          {t(error)}
        </Alert>
      )}

      {/* Side-by-side layout: Evidence on left, CV on right */}
      <Grid container spacing={3}>
        <Grid item xs={12} md={6}>
          <Typography variant="h4" sx={{ fontSize: 16, fontWeight: 600, color: 'primary.main', mb: 2 }}>{t("Kết quả đánh giá theo tiêu chí")}</Typography>
          {criteriaResults.length === 0 ? (
            <Card>
              <CardContent sx={{ textAlign: 'center', py: 6, color: 'text.secondary' }}>{assessment && !canViewEvidence ? t("Bản đánh giá này chỉ được chia sẻ ở chế độ tóm tắt.") : t("Chưa có kết quả đánh giá cho hồ sơ này")}</CardContent>
            </Card>
          ) : (
            <Box sx={{ display: 'flex', flexDirection: 'column', gap: 2 }}>
              {criteriaResults.map((result) => (
                <EvidenceCard
                  key={result.criterion_id}
                  result={result}
                  isPdf={isPdf}
                  hasCv={Boolean(cvUrl)}
                  selected={selectedEvidenceId === result.criterion_id}
                  onJumpToPage={(page, criterionId) => { setSelectedEvidenceId(criterionId); jumpToPage(page); }}
                  signoff={result.result_id ? signoffs[result.result_id] || null : null}
                  canReview={Boolean(application.can_update_status)}
                  onSignoff={handleEvidenceSignoff}
                />
              ))}
            </Box>
          )}
        </Grid>
        <Grid item xs={12} md={6}>
          <CVDocumentViewer
            cvUrl={cvUrl}
            cvError={cvError}
            isPdf={isPdf}
            isImage={isImage}
            canViewCv={Boolean(application.can_view_cv)}
            selectedPage={selectedPage}
            onPageChange={jumpToPage}
          />
        </Grid>
      </Grid>

      {/* Sibling keys must differ: both panels used key={applicantId}, which React reports as duplicate keys. */}
      {application.can_view_cv && <CandidateProfilePanel key={`profile-${applicantId}`} applicationId={applicantId} canEdit={!!application.can_update_status} onSaved={() => { loadData(); }} />}
      <InterviewPanel
        key={`interviews-${applicantId}`}
        applicationId={applicantId}
        refreshTrigger={signoffVersion}
        onInviteEmail={application.can_update_status
          ? (time, place) => setEmailRequest({
              applicationId: applicantId,
              template: 'INTERVIEW_INVITE',
              trigger: 'MANUAL',
              nonce: Date.now(),
              prefillInterview: { time, place },
            })
          : undefined}
      />
      {application.can_update_status && <CandidateEmailPanel key={`emails-${applicantId}`} applicationId={applicantId} request={emailRequest} />}
      {application.can_manage_hr_notes && <HRNotesPanel key={`notes-${applicantId}`} applicationId={applicantId} />}
      {application.can_update_status && <CrossDuplicatesPanel key={`duplicates-${applicantId}`} applicationId={applicantId}
        versionKey={JSON.stringify(application.identity)} />}

      {application.can_update_status && <StatusHistory history={history} error={historyError} />}

      {/* Status changes follow the server transition matrix. */}
      {statusTarget && (
        <StatusChangeDialog target={statusTarget} currentStatus={application.application_status}
          onClose={() => setStatusTarget(null)} onSubmit={(reason, note) => changeStatus(statusTarget, reason, note)} />
      )}
      {overrideGate.dialog}
    </Box>
  );
}
