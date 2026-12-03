'use client';

import { useI18n } from '@/i18n/I18nProvider';
import { localizeServerMessage } from '@/i18n/serverMessages';
import TalentPoolPanel from '@/components/talent-pool/TalentPoolPanel';

import * as React from 'react';
import {
  Box,
  Typography,
  Button,
  Card,
  CardContent,
  Grid,
  CircularProgress,
  Alert,
  Divider,
  Paper,
  Chip,
  IconButton,
  Tooltip,
  Dialog,
  DialogTitle,
  DialogContent,
  DialogActions,
  TextField,
  MenuItem,
  Select,
  InputLabel,
  FormControl,
  Snackbar,
  Accordion,
  AccordionSummary,
  AccordionDetails,
  Tab,
  Tabs,
} from '@mui/material';
import ArrowBackIcon from '@mui/icons-material/ArrowBack';
import GetAppIcon from '@mui/icons-material/GetApp';
import NavigateNextIcon from '@mui/icons-material/NavigateNext';
import NavigateBeforeIcon from '@mui/icons-material/NavigateBefore';
import ExpandMoreIcon from '@mui/icons-material/ExpandMore';
import ReplayIcon from '@mui/icons-material/Replay';
import { useCallback, useEffect, useRef, useState } from 'react';
import { useParams, useRouter } from 'next/navigation';
import Link from 'next/link';
import { applicationsApi, assessmentsApi, evidenceSignoffsApi, operationsApi } from '@/lib/api';
import { useOverrideGate } from '@/components/applicants/OverrideReasonDialog';
import StatusBadge from '@/components/common/StatusBadge';
import StickyActionBar from '@/components/common/StickyActionBar';
import CandidateProfilePanel from '@/components/candidates/CandidateProfilePanel';
import EvidenceCard from '@/components/candidates/EvidenceCard';
import CVDocumentViewer from '@/components/candidates/CVDocumentViewer';
import HRNotesPanel from '@/components/candidates/HRNotesPanel';
import CrossDuplicatesPanel from '@/components/candidates/CrossDuplicatesPanel';
import CandidateEmailPanel, { type EmailRequest } from '@/components/candidates/CandidateEmailPanel';
import InterviewPanel from '@/components/candidates/InterviewPanel';
import {
  filterAndSortApplicantItems,
  mergeRankingWithApplications,
  readApplicantNavigation,
  storeApplicantNavigation,
  type ApplicantNavigationContext,
} from '@/lib/applicantReview';
import type { ApplicationWithAssessment, EvidenceSignoff, EvidenceSignoffReasonCode } from '@/types';
import { APPLICATION_STATUSES, APPLICATION_TRANSITIONS, isApplicationStatus } from '@/lib/applicationStatus';

interface StatusEvent {
  event_id: string;
  previous_status: string | null;
  new_status: string;
  reason: string | null;
  note: string | null;
  changed_at: string;
  changed_by_name: string | null;
}

export default function ApplicantDetailPage() {
  const { t, dateLocale, locale } = useI18n();
  const params = useParams();
  const router = useRouter();
  const positionId = params.id as string;
  const applicantId = params.applicantId as string;

  const overrideGate = useOverrideGate();
  const [application, setApplication] = useState<ApplicationWithAssessment | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [statusDialogOpen, setStatusDialogOpen] = useState(false);
  const [newStatus, setNewStatus] = useState('');
  const [statusReason, setStatusReason] = useState('');
  const [statusNote, setStatusNote] = useState('');
  const [statusError, setStatusError] = useState<string | null>(null);
  const [statusSubmitting, setStatusSubmitting] = useState(false);
  // After moving to interview or rejection, offer the matching letter (HR still reviews and sends it).
  const [emailRequest, setEmailRequest] = useState<EmailRequest>(null);
  const [success, setSuccess] = useState(false);
  const [reprocessing, setReprocessing] = useState(false);
  const [reprocessError, setReprocessError] = useState<string | null>(null);
  const [reprocessOperationId, setReprocessOperationId] = useState<string | null>(null);
  const [reprocessNotice, setReprocessNotice] = useState(false);
  const [history, setHistory] = useState<StatusEvent[]>([]);
  const [historyError, setHistoryError] = useState<string | null>(null);
  const [selectedPage, setSelectedPage] = useState(1);
  const [selectedEvidenceId, setSelectedEvidenceId] = useState<string | null>(null);
  const [signoffs, setSignoffs] = useState<Record<string, EvidenceSignoff>>({});
  const [signoffVersion, setSignoffVersion] = useState(0);
  const [quickBusy, setQuickBusy] = useState(false);
  const [navigationContext, setNavigationContext] = useState<ApplicantNavigationContext | null>(null);
  const [cvUrl, setCvUrl] = useState<string | null>(null);
  const [cvError, setCvError] = useState<string | null>(null);
  const [activeTab, setActiveTab] = useState<'assessment' | 'profile' | 'interviews' | 'emails' | 'notes' | 'history'>('assessment');
  const blobUrl = useRef<string | null>(null);
  const requestId = useRef(0);

  // Ashby-style keyboard review shortcuts: J = next applicant, K = previous applicant.
  useEffect(() => {
    if (!navigationContext || statusDialogOpen) return;
    const idx = navigationContext.applicationIds.indexOf(applicantId);
    if (idx < 0) return;
    const prevId = idx > 0 ? navigationContext.applicationIds[idx - 1] : undefined;
    const nextId = idx < navigationContext.applicationIds.length - 1 ? navigationContext.applicationIds[idx + 1] : undefined;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.metaKey || event.ctrlKey || event.altKey) return;
      const target = event.target as HTMLElement | null;
      if (target && (['INPUT', 'TEXTAREA', 'SELECT'].includes(target.tagName) || target.isContentEditable)) return;
      const key = event.key.toLowerCase();
      if (key === 'j' && nextId) router.push(`/positions/${positionId}/applicants/${nextId}`);
      if (key === 'k' && prevId) router.push(`/positions/${positionId}/applicants/${prevId}`);
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [navigationContext, applicantId, positionId, statusDialogOpen, router]);

  const loadData = useCallback(async (initial = false) => {
    const currentRequest = ++requestId.current;
    try {
      if (initial) setLoading(true);
      const res = await applicationsApi.getById(applicantId);
      if (currentRequest !== requestId.current) return;
      if (res.data.position_id !== positionId) throw new Error(t("Hồ sơ không thuộc vị trí này"));
      setApplication(res.data);
      setError(null);
      if (res.data.can_update_status) {
        applicationsApi.getStatusEvents(applicantId).then(events => {
          if (currentRequest === requestId.current) { setHistory(events.data || []); setHistoryError(null); }
        }).catch(() => { if (currentRequest === requestId.current) setHistoryError(t("Không thể tải lịch sử trạng thái.")); });
      } else { setHistory([]); setHistoryError(null); }
      if (res.data.can_view_assessment_evidence) {
        evidenceSignoffsApi.forApplication(applicantId).then(resSignoffs => {
          if (currentRequest === requestId.current) setSignoffs(resSignoffs.data?.signoffs || {});
        }).catch(() => { if (currentRequest === requestId.current) setSignoffs({}); });
      } else { setSignoffs({}); }
      if (res.data.can_view_cv) {
        try {
          const cvRes = await applicationsApi.getCvUrl(applicantId);
          if (currentRequest !== requestId.current) return;
          if (blobUrl.current) { URL.revokeObjectURL(blobUrl.current); blobUrl.current = null; }
          setCvError(null);
          if (typeof cvRes.data.signed_url === 'string') {
            setCvUrl(cvRes.data.signed_url);
          } else if (cvRes.data.source === 'local') {
            const file = await applicationsApi.getCvBlob(applicantId);
            if (currentRequest !== requestId.current) return;
            blobUrl.current = URL.createObjectURL(file.data);
            setCvUrl(blobUrl.current);
          } else {
            setCvUrl(null);
            setCvError(t("Không thể lấy đường dẫn CV."));
          }
        } catch {
          if (currentRequest === requestId.current) { setCvUrl(null); setCvError(t("Không thể tải CV gốc. Vui lòng thử lại sau.")); }
        }
      } else {
        if (blobUrl.current) { URL.revokeObjectURL(blobUrl.current); blobUrl.current = null; }
        setCvUrl(null); setCvError(null);
      }
    } catch (err: any) {
      if (currentRequest === requestId.current) {
        if (err.response?.status === 403 || err.response?.status === 404) setApplication(null);
        setError(err.response?.data?.detail || t("Không thể tải thông tin hồ sơ"));
      }
    } finally { if (currentRequest === requestId.current) setLoading(false); }
  }, [applicantId, positionId, t]);

  useEffect(() => {
    loadData(true);
    return () => { requestId.current += 1; if (blobUrl.current) { URL.revokeObjectURL(blobUrl.current); blobUrl.current = null; } };
  }, [loadData]);

  useEffect(() => {
    setNavigationContext(readApplicantNavigation(positionId));
    setSelectedEvidenceId(null);
    setSelectedPage(1);
    setActiveTab('assessment');
  }, [positionId, applicantId]);

  useEffect(() => {
    if (emailRequest) setActiveTab('emails');
  }, [emailRequest]);

  // Opened without the list (a bookmark, a shared link, a new tab): rebuild the list's default order
  // so "previous / next" still work. Only reviewers who may change status can read the ranking.
  const canReview = !!application?.can_update_status;
  useEffect(() => {
    if (!canReview) return;
    const stored = readApplicantNavigation(positionId);
    if (stored && stored.applicationIds.includes(applicantId)) return;
    let cancelled = false;
    Promise.all([assessmentsApi.getLatestRanking(positionId), applicationsApi.listAll(positionId)])
      .then(([rankRes, apps]) => {
        if (cancelled) return;
        const items = filterAndSortApplicantItems(
          mergeRankingWithApplications(rankRes.data || [], apps, t("Chưa trích xuất tên")), 'ALL', '', 'REVIEW_PRIORITY');
        const context: ApplicantNavigationContext = {
          positionId, queue: 'ALL', sort: 'REVIEW_PRIORITY', search: '',
          applicationIds: items.map(item => item.application_id), storedAt: Date.now(),
        };
        storeApplicantNavigation(context);
        setNavigationContext(context);
      })
      .catch(() => { /* navigation is optional; the profile itself is already shown */ });
    return () => { cancelled = true; };
  }, [canReview, positionId, applicantId, t]);

  const handleStatusUpdate = async () => {
    if (!newStatus || statusSubmitting) return;
    const rejected = newStatus.startsWith('REJECTED');
    if (rejected && !statusReason.trim()) { setStatusError(t("Vui lòng nhập lý do loại hồ sơ.")); return; }
    try {
      setStatusSubmitting(true); setStatusError(null);
      const decision = await overrideGate.confirm(applicantId, newStatus);
      if (!decision) return;
      const note = [statusNote.trim(), decision.overrideNote].filter(Boolean).join('\n') || undefined;
      await applicationsApi.updateStatus(applicantId, newStatus, statusReason.trim() || undefined, note, decision.overrideReasonCode);
      setStatusDialogOpen(false); setSuccess(true);
      if (newStatus === 'INTERVIEW') setEmailRequest({ applicationId: applicantId, template: 'INTERVIEW_INVITE', trigger: 'STATUS_CHANGE', nonce: Date.now() });
      else if (rejected) setEmailRequest({ applicationId: applicantId, template: 'REJECTION', trigger: 'STATUS_CHANGE', nonce: Date.now() });
      await loadData();
    } catch (err: any) {
      setStatusError(err.response?.data?.detail || t("Cập nhật trạng thái không thành công"));
    } finally { setStatusSubmitting(false); }
  };

  const handleReprocess = async () => {
    if (reprocessing) return;
    try {
      setReprocessing(true);
      setReprocessError(null);
      const res = await applicationsApi.reprocess(applicantId);
      setReprocessOperationId(res.data.operation_id);
      setReprocessNotice(true);
    } catch (err: any) {
      setReprocessError(err.response?.data?.detail || t("Không thể đưa CV vào hàng đợi xử lý lại."));
      setReprocessing(false);
    }
  };

  useEffect(() => {
    if (!reprocessOperationId) return;
    const timer = setInterval(async () => {
      try {
        const res = await operationsApi.getStatus(reprocessOperationId);
        if (res.data.status === 'COMPLETED') {
          setReprocessOperationId(null);
          setReprocessing(false);
          await loadData();
        } else if (res.data.status === 'FAILED') {
          setReprocessOperationId(null);
          setReprocessing(false);
          setReprocessError(t("Không thể xử lý lại CV. Vui lòng kiểm tra và thử lại sau."));
        }
      } catch {
        // Keep polling; a transient status read must not cancel the job.
      }
    }, 3000);
    return () => clearInterval(timer);
  }, [reprocessOperationId, loadData, t]);

  const jumpToPage = (page: number) => { if (page >= 1) setSelectedPage(page); };

  const handleEvidenceSignoff = async (
    resultId: string,
    payload: { verdict: 'CONFIRMED' | 'DISPUTED'; reason_code?: EvidenceSignoffReasonCode; note?: string },
  ) => {
    const res = await evidenceSignoffsApi.signoff(resultId, payload);
    setSignoffs(prev => ({ ...prev, [resultId]: res.data }));
    setSignoffVersion(v => v + 1);
  };

  const handleQuickStatus = async (targetStatus: 'SHORTLIST' | 'INTERVIEW') => {
    if (!application || quickBusy) return;
    try {
      setQuickBusy(true);
      setError(null);
      const decision = await overrideGate.confirm(applicantId, targetStatus);
      if (!decision) return;
      if (application.application_status === 'NEW' && targetStatus === 'SHORTLIST') {
        await applicationsApi.updateStatus(applicantId, 'IN_REVIEW');
      }
      await applicationsApi.updateStatus(applicantId, targetStatus, undefined, decision.overrideNote, decision.overrideReasonCode);
      setSuccess(true);
      if (targetStatus === 'INTERVIEW') {
        setEmailRequest({ applicationId: applicantId, template: 'INTERVIEW_INVITE', trigger: 'STATUS_CHANGE', nonce: Date.now() });
      }
      await loadData();
    } catch (err: any) {
      setError(err.response?.data?.detail || t("Cập nhật trạng thái không thành công"));
    } finally {
      setQuickBusy(false);
    }
  };

  const openRejectDialog = (targetStatus: 'REJECTED_SCREENING' | 'REJECTED_INTERVIEW') => {
    setNewStatus(targetStatus);
    setStatusReason('');
    setStatusNote('');
    setStatusError(null);
    setStatusDialogOpen(true);
  };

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
  const currentStatus = isApplicationStatus(application.application_status) ? application.application_status : null;
  const nextStatuses = currentStatus ? APPLICATION_TRANSITIONS[currentStatus] : [];
  const statusLabel = currentStatus ? APPLICATION_STATUSES[currentStatus] : null;
  const selectedLabel = isApplicationStatus(newStatus) ? t(APPLICATION_STATUSES[newStatus].label) : newStatus;
  const isPdf = application.documents?.[0]?.mime_type === 'application/pdf' || /\.pdf$/i.test(application.documents?.[0]?.original_filename || '');
  const isImage = /^image\/(jpeg|png)$/.test(application.documents?.[0]?.mime_type || '') || /\.(jpe?g|png)$/i.test(application.documents?.[0]?.original_filename || '');
  const navigationIndex = navigationContext?.applicationIds.indexOf(applicantId) ?? -1;
  const previousApplicantId = navigationIndex > 0 ? navigationContext?.applicationIds[navigationIndex - 1] : undefined;
  const nextApplicantId = navigationContext && navigationIndex >= 0 && navigationIndex < navigationContext.applicationIds.length - 1
    ? navigationContext.applicationIds[navigationIndex + 1]
    : undefined;
  const backSearch = new URLSearchParams();
  if (navigationContext) {
    if (navigationContext.queue !== 'ALL') backSearch.set('queue', navigationContext.queue);
    if (navigationContext.sort !== 'REVIEW_PRIORITY') backSearch.set('sort', navigationContext.sort);
    if (navigationContext.search.trim()) backSearch.set('q', navigationContext.search.trim());
  }
  const backHref = application.can_update_status
    ? `/positions/${positionId}/applicants${backSearch.toString() ? `?${backSearch.toString()}` : ''}`
    : '/shortlist';

  return (
    <Box>
      {/* Back button */}
      <Button
        component={Link}
        href={backHref}
        startIcon={<ArrowBackIcon />}
        sx={{ color: '#0A2B57', mb: 2 }}
      >
        {application.can_update_status ? t("Quay lại danh sách xếp hạng") : t("Quay lại shortlist")}
      </Button>

      <StickyActionBar>
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1.25, flexWrap: 'wrap' }}>
          <Box sx={{ minWidth: 200, flex: 1 }}>
            <Typography variant="body1" fontWeight={700} color="primary.main">{application.identity?.display_name || t("Hồ sơ ứng viên")}</Typography>
            <Typography variant="caption" color="text.secondary">
              {navigationIndex >= 0 && navigationContext
                ? t("Hồ sơ {0}/{1} trong hàng đợi đang xem", navigationIndex + 1, navigationContext.applicationIds.length)
                : t("Đang xem chi tiết hồ sơ")}
              {assessment?.matching_score != null ? ` · ${t("Điểm matching")} ${assessment.matching_score}%` : ''}
              {assessment?.evidence_coverage != null ? ` · ${t("Độ phủ bằng chứng")} ${Math.round(assessment.evidence_coverage * 100)}%` : ''}
            </Typography>
          </Box>
          {application.can_update_status && (currentStatus === 'NEW' || currentStatus === 'IN_REVIEW') && (
            <>
              <Button variant="contained" color="success" size="small" disabled={quickBusy}
                onClick={() => handleQuickStatus('SHORTLIST')}>
                {quickBusy ? t("Đang lưu…") : t("Đưa vào Shortlist")}
              </Button>
              <Button variant="outlined" color="error" size="small" disabled={quickBusy}
                onClick={() => openRejectDialog('REJECTED_SCREENING')}>
                {t("Loại hồ sơ")}
              </Button>
            </>
          )}
          {application.can_update_status && currentStatus === 'SHORTLIST' && (
            <>
              <Button variant="contained" color="primary" size="small" disabled={quickBusy}
                onClick={() => handleQuickStatus('INTERVIEW')}>
                {quickBusy ? t("Đang lưu…") : t("Mời phỏng vấn")}
              </Button>
              <Button variant="outlined" color="error" size="small" disabled={quickBusy}
                onClick={() => openRejectDialog('REJECTED_SCREENING')}>
                {t("Loại hồ sơ")}
              </Button>
            </>
          )}
          {previousApplicantId ? (
            <Tooltip title={t('Phím tắt: K')}>
              <Button component={Link} href={`/positions/${positionId}/applicants/${previousApplicantId}`} variant="outlined" size="small" startIcon={<NavigateBeforeIcon />}>{t("Hồ sơ trước")}</Button>
            </Tooltip>
          ) : (
            <Button variant="outlined" size="small" startIcon={<NavigateBeforeIcon />} disabled>{t("Hồ sơ trước")}</Button>
          )}
          {nextApplicantId ? (
            <Tooltip title={t('Phím tắt: J')}>
              <Button component={Link} href={`/positions/${positionId}/applicants/${nextApplicantId}`} variant="contained" color="secondary" size="small" endIcon={<NavigateNextIcon />}>{t("Hồ sơ tiếp theo")}</Button>
            </Tooltip>
          ) : (
            <Button variant="outlined" size="small" endIcon={<NavigateNextIcon />} disabled>{t("Hồ sơ tiếp theo")}</Button>
          )}
          {navigationContext && navigationContext.applicationIds.length > 1 && (
            <Chip
              size="small"
              variant="outlined"
              label={t('Phím tắt: J tiếp · K trước')}
              sx={{ display: { xs: 'none', lg: 'inline-flex' }, fontSize: 11, color: '#64748B' }}
            />
          )}
        </Box>
      </StickyActionBar>

      {application.can_update_status && <TalentPoolPanel applicationId={applicantId} refreshKey={application.application_status} />}

      {/* Warnings */}
      {(application.file_processing_status === 'NEEDS_HR_REVIEW' || application.has_duplicate_warning) && (
        <Alert
          severity="warning"
          sx={{ mb: 2, border: '1px solid #FEDF89' }}
        >
          {application.file_processing_status === 'NEEDS_HR_REVIEW' && (
            <>
              <Typography variant="body2">
                <strong>{t("CV cần được HR xem lại:")}</strong> {application.file_error ? localizeServerMessage(application.file_error, locale) : t("File CV có vấn đề (lỗi xử lý, định dạng quét/OCR cần thiết, hoặc bị mã hóa).")}
              </Typography>
              {application.can_update_status && (
                <Box sx={{ mt: 1, display: 'flex', gap: 1, alignItems: 'center', flexWrap: 'wrap' }}>
                  <Button size="small" variant="contained" color="warning" startIcon={<ReplayIcon />} disabled={reprocessing} onClick={handleReprocess}>
                    {reprocessing ? t("Đang xử lý lại…") : t("Xử lý lại CV")}
                  </Button>
                  {reprocessError && <Typography variant="body2" color="error">{reprocessError}</Typography>}
                </Box>
              )}
            </>
          )}
          {application.has_duplicate_warning && (
            <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 1, flexWrap: 'wrap', mt: application.file_processing_status === 'NEEDS_HR_REVIEW' ? 0.5 : 0 }}>
              <Typography variant="body2">
                <strong>{t("Cảnh báo trùng lặp:")}</strong> {t("Phát hiện hồ sơ có thể đã tồn tại trong hệ thống. Vui lòng kiểm tra lại trước khi đưa ra quyết định.")}
              </Typography>
              {application.can_update_status && (
                <Button size="small" color="inherit" variant="outlined" onClick={() => setActiveTab('history')}>
                  {t('Xem cảnh báo trùng')}
                </Button>
              )}
            </Box>
          )}
        </Alert>
      )}

      {/* Applicant Header */}
      <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: 2, flexWrap: 'wrap', mb: 2.5, pb: 2, borderBottom: '1px solid', borderColor: 'divider' }}>
        <Box>
          <Typography variant="h1" sx={{ fontSize: 24, color: 'text.primary', mb: 0.5 }}>
            {application.identity?.display_name || t("Hồ sơ ứng viên")}
          </Typography>
          <Box sx={{ display: 'flex', gap: 1.5, alignItems: 'center', mt: 1, flexWrap: 'wrap' }}>
            <Typography variant="body2" color="text.secondary" className="mono-code">
              ID: {application.application_id.slice(0, 8)}...
            </Typography>
            {application.file_processing_status === 'PROCESSING' && (
              <Chip label={t("Đang xử lý CV")} size="small" />
            )}
            {application.has_duplicate_warning && (
              <Chip label={t("Hồ sơ trùng lặp")} size="small" color="warning" />
            )}
            {assessment && (
              <>
                {assessment.matching_status === 'MEETS_MANDATORY' && (
                  <StatusBadge type="match-meets" label={t("Đáp ứng bắt buộc")} />
                )}
                {assessment.matching_status === 'NEEDS_HR_VERIFICATION' && (
                  <StatusBadge type="match-verify" label={t("Cần HR xác minh")} />
                )}
                {assessment.matching_status === 'POSSIBLE_MISMATCH' && (
                  <StatusBadge type="match-mismatch" label={t("Có dấu hiệu miss-match")} />
                )}
              </>
            )}
            {statusLabel && <StatusBadge type={statusLabel.badge} label={t(statusLabel.label)} />}
          </Box>
        </Box>

        <Box sx={{ display: 'flex', gap: 1, flexWrap: 'wrap' }}>
          <Button
            variant="outlined"
            startIcon={<GetAppIcon />}
            href={cvUrl || '#'}
            target="_blank"
            rel="noreferrer"
            disabled={!cvUrl}
          >{t("Tải CV gốc")}</Button>
          {application.can_update_status && nextStatuses.length > 0 && (
            <FormControl size="small" sx={{ minWidth: 220 }}>
              <InputLabel id="application-status-label">{t("Cập nhật trạng thái")}</InputLabel>
              <Select
                labelId="application-status-label"
                value=""
                label={t("Cập nhật trạng thái")}
                onChange={(e) => {
                  if (e.target.value) {
                    setNewStatus(e.target.value);
                    setStatusReason(''); setStatusNote(''); setStatusError(null);
                    setStatusDialogOpen(true);
                  }
                }}
              >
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

      {assessment?.evidence_coverage != null && assessment.evidence_coverage < 0.7 && (
        <Alert severity="warning" sx={{ mb: 2 }}>{t("Chưa đủ dữ liệu để xếp hạng ổn định. Điểm chỉ mang tính tham khảo; HR cần kiểm tra bằng chứng trước khi quyết định.")}</Alert>
      )}

      {/* Score summary */}
      {assessment && (
        <Grid container spacing={2} sx={{ mb: 3 }}>
          <Grid item xs={12} sm={4}>
            <Card>
              <CardContent sx={{ textAlign: 'center' }}>
                <Typography variant="caption" color="text.secondary">{t("Điểm trên tiêu chí đã có bằng chứng")}</Typography>
                <Typography
                  variant="h3"
                  sx={{
                    fontSize: 32,
                    fontWeight: 'bold',
                    color: assessment.evidence_coverage != null && assessment.evidence_coverage < 0.7 ? '#B54708' :
                            assessment.matching_score != null && assessment.matching_score >= 80 ? '#067647' :
                            assessment.matching_score != null && assessment.matching_score >= 60 ? '#0A2B57' : '#B54708',
                    mt: 1,
                  }}
                >
                  {assessment.matching_score !== null ? `${assessment.matching_score}%` : '-'}
                </Typography>
              </CardContent>
            </Card>
          </Grid>
          <Grid item xs={12} sm={4}>
            <Card>
              <CardContent sx={{ textAlign: 'center' }}>
                <Typography variant="caption" color="text.secondary">{t("Độ phủ bằng chứng")}</Typography>
                <Typography
                  variant="h3"
                  sx={{
                    fontSize: 32,
                    fontWeight: 'bold',
                    color: (assessment.evidence_coverage || 0) >= 0.7 ? '#067647' : '#B54708',
                    mt: 1,
                  }}
                >
                  {assessment.evidence_coverage !== null ? `${Math.round(assessment.evidence_coverage * 100)}%` : '-'}
                </Typography>
                {assessment.evidence_coverage !== null && assessment.evidence_coverage < 0.7 && (
                  <Typography variant="caption" color="#B54708">{t("Chưa đủ dữ liệu để xếp hạng ổn định")}</Typography>
                )}
              </CardContent>
            </Card>
          </Grid>
          <Grid item xs={12} sm={4}>
            <Card>
              <CardContent sx={{ textAlign: 'center' }}>
                <Typography variant="caption" color="text.secondary">{t("Số tiêu chí đánh giá")}</Typography>
                <Typography variant="h3" sx={{ fontSize: 32, fontWeight: 'bold', color: '#0A2B57', mt: 1 }}>
                  {canViewEvidence ? criteriaResults.length : '—'}
                </Typography>
                <Typography variant="caption" color="text.secondary">
                  {canViewEvidence ? t("{0} đáp ứng, {1} chưa rõ", criteriaResults.filter(r => r.outcome === 'MATCH' || r.outcome === 'STRONG_MATCH').length, criteriaResults.filter(r => r.outcome === 'UNCLEAR').length) : t("Chỉ được phép xem tóm tắt")}
                </Typography>
              </CardContent>
            </Card>
          </Grid>
        </Grid>
      )}

      {error && (
        <Alert severity="error" sx={{ mb: 3 }} onClose={() => setError(null)}>
          {t(error)}
        </Alert>
      )}

      {/* Side-by-side workspace: Tabbed assessment/context on left, sticky CV Viewer on right */}
      <Grid container spacing={3} alignItems="flex-start">
        {/* Left Column: Tabbed Evidence & Candidate Operations */}
        <Grid item xs={12} md={6}>
          <Box sx={{ borderBottom: 1, borderColor: 'divider', mb: 2 }}>
            <Tabs
              value={activeTab}
              onChange={(_, val) => setActiveTab(val)}
              variant="scrollable"
              scrollButtons="auto"
              aria-label={t("Các mục thông tin ứng viên")}
              sx={{
                minHeight: 40,
                '& .MuiTab-root': { minHeight: 40, textTransform: 'none', fontWeight: 600, fontSize: 13.5, px: 1.5 },
              }}
            >
              <Tab id="candidate-tab-assessment" aria-controls="candidate-tabpanel-assessment" value="assessment" label={t("Đánh giá ({0})", criteriaResults.length)} />
              {application.can_view_cv && <Tab id="candidate-tab-profile" aria-controls="candidate-tabpanel-profile" value="profile" label={t("Hồ sơ")} />}
              <Tab id="candidate-tab-interviews" aria-controls="candidate-tabpanel-interviews" value="interviews" label={t("Phỏng vấn")} />
              {application.can_update_status && <Tab id="candidate-tab-emails" aria-controls="candidate-tabpanel-emails" value="emails" label={t("Email")} />}
              {application.can_manage_hr_notes && <Tab id="candidate-tab-notes" aria-controls="candidate-tabpanel-notes" value="notes" label={t("Ghi chú")} />}
              {application.can_update_status && (
                <Tab
                  id="candidate-tab-history"
                  aria-controls="candidate-tabpanel-history"
                  value="history"
                  label={(
                    <Box component="span" sx={{ display: 'inline-flex', alignItems: 'center', gap: 0.75 }}>
                      <span>{t("Trùng & Lịch sử ({0})", history.length)}</span>
                      {application.has_duplicate_warning && (
                        <Box
                          component="span"
                          aria-label={t("Có cảnh báo trùng lặp")}
                          sx={{ width: 8, height: 8, borderRadius: '50%', bgcolor: '#D92D20', display: 'inline-block' }}
                        />
                      )}
                    </Box>
                  )}
                />
              )}
            </Tabs>
          </Box>

          <Box id="candidate-tabpanel-assessment" role="tabpanel" aria-labelledby="candidate-tab-assessment" sx={{ display: activeTab === 'assessment' ? 'block' : 'none' }}>
            <Typography variant="h4" sx={{ fontSize: 16, fontWeight: 600, color: '#0A2B57', mb: 2 }}>{t("Kết quả đánh giá theo tiêu chí")}</Typography>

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
          </Box>

          {/* Sibling keys must differ: both panels used key={applicantId}, which React reports as duplicate keys. */}
          {application.can_view_cv && (
            <Box id="candidate-tabpanel-profile" role="tabpanel" aria-labelledby="candidate-tab-profile" sx={{ display: activeTab === 'profile' ? 'block' : 'none' }}>
              <CandidateProfilePanel key={`profile-${applicantId}`} applicationId={applicantId} canEdit={!!application.can_update_status} onSaved={() => { loadData(); }} />
            </Box>
          )}
          <Box id="candidate-tabpanel-interviews" role="tabpanel" aria-labelledby="candidate-tab-interviews" sx={{ display: activeTab === 'interviews' ? 'block' : 'none' }}>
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
          </Box>
          {application.can_update_status && (
            <Box id="candidate-tabpanel-emails" role="tabpanel" aria-labelledby="candidate-tab-emails" sx={{ display: activeTab === 'emails' ? 'block' : 'none' }}>
              <CandidateEmailPanel key={`emails-${applicantId}`} applicationId={applicantId} request={emailRequest} />
            </Box>
          )}
          {application.can_manage_hr_notes && (
            <Box id="candidate-tabpanel-notes" role="tabpanel" aria-labelledby="candidate-tab-notes" sx={{ display: activeTab === 'notes' ? 'block' : 'none' }}>
              <HRNotesPanel key={`notes-${applicantId}`} applicationId={applicantId} />
            </Box>
          )}
          {application.can_update_status && (
            <Box id="candidate-tabpanel-history" role="tabpanel" aria-labelledby="candidate-tab-history" sx={{ display: activeTab === 'history' ? 'block' : 'none' }}>
              <CrossDuplicatesPanel key={`duplicates-${applicantId}`} applicationId={applicantId}
                versionKey={JSON.stringify(application.identity)} />
              <Accordion defaultExpanded disableGutters elevation={0} sx={{ mb: 3, border: '1px solid', borderColor: 'divider', borderRadius: '10px !important', '&:before': { display: 'none' } }}>
                <AccordionSummary expandIcon={<ExpandMoreIcon />} aria-controls="status-history-content" id="status-history-header">
                  <Typography fontWeight={600}>{t("Lịch sử trạng thái ")}{history.length > 0 && `(${history.length})`}</Typography>
                </AccordionSummary>
                <AccordionDetails id="status-history-content">
                  {historyError ? <Alert severity="error">{t(historyError)}</Alert> : history.length === 0 ? (
                    <Typography variant="body2" color="text.secondary">{t("Chưa có thay đổi trạng thái.")}</Typography>
                  ) : history.map(event => (
                    <Box key={event.event_id} sx={{ py: 1.5, borderTop: '1px solid #EDF1F5' }}>
                      <Typography variant="body2" fontWeight={600}>
                        {event.previous_status && isApplicationStatus(event.previous_status) ? t(APPLICATION_STATUSES[event.previous_status].label) : event.previous_status || '—'} →{' '}
                        {isApplicationStatus(event.new_status) ? t(APPLICATION_STATUSES[event.new_status].label) : event.new_status}
                      </Typography>
                      <Typography variant="caption" color="text.secondary">{event.changed_by_name || 'HR'} · {new Date(event.changed_at).toLocaleString(dateLocale)}</Typography>
                      {event.reason && <Typography variant="body2" sx={{ mt: 0.5, whiteSpace: 'pre-wrap' }}>{t("Lý do: ")}{event.reason}</Typography>}
                      {event.note && <Typography variant="body2" color="text.secondary" sx={{ whiteSpace: 'pre-wrap' }}>{t("Ghi chú: ")}{event.note}</Typography>}
                    </Box>
                  ))}
                </AccordionDetails>
              </Accordion>
            </Box>
          )}
        </Grid>

        {/* Right Column: Sticky CV Viewer */}
        <Grid item xs={12} md={6} sx={{ position: { md: 'sticky' }, top: { md: 136 }, alignSelf: 'flex-start' }}>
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

      {/* Status changes follow the server transition matrix. */}
      <Dialog open={statusDialogOpen} onClose={() => !statusSubmitting && setStatusDialogOpen(false)} maxWidth="sm" fullWidth>
        <DialogTitle>{t("Xác nhận chuyển sang: ")}{selectedLabel}</DialogTitle>
        <DialogContent dividers>
          <Typography variant="body2" sx={{ mb: 2 }}>{t("Trạng thái hiện tại:")} <strong>{statusLabel ? t(statusLabel.label) : ""}</strong>{t(". Quyết định và lý do sẽ được lưu vào lịch sử hồ sơ.")}</Typography>
          {statusError && <Alert severity="error" sx={{ mb: 2 }}>{t(statusError)}</Alert>}
          {newStatus.startsWith('REJECTED') && (
            <TextField label={t("Lý do loại hồ sơ")} required fullWidth multiline minRows={2} value={statusReason}
              onChange={e => setStatusReason(e.target.value)} inputProps={{ maxLength: 1000 }} sx={{ mb: 2 }} />
          )}
          <TextField label={t("Ghi chú (tùy chọn)")} fullWidth multiline minRows={2} value={statusNote}
            onChange={e => setStatusNote(e.target.value)} inputProps={{ maxLength: 2000 }} />
        </DialogContent>
        <DialogActions sx={{ p: 2 }}>
          <Button onClick={() => setStatusDialogOpen(false)} disabled={statusSubmitting}>{t("Hủy")}</Button>
          <Button variant="contained" color={newStatus.startsWith('REJECTED') ? 'error' : 'secondary'}
            disabled={statusSubmitting || (newStatus.startsWith('REJECTED') && !statusReason.trim())} onClick={handleStatusUpdate}>
            {statusSubmitting ? t("Đang lưu…") : t("Xác nhận")}
          </Button>
        </DialogActions>
      </Dialog>
      <Snackbar open={success} autoHideDuration={4000} onClose={() => setSuccess(false)}
        message={t("Đã cập nhật trạng thái hồ sơ")} />
      <Snackbar open={reprocessNotice} autoHideDuration={4000} onClose={() => setReprocessNotice(false)}
        message={t("Đã đưa CV vào hàng đợi xử lý lại.")} />
      {overrideGate.dialog}
    </Box>
  );
}
