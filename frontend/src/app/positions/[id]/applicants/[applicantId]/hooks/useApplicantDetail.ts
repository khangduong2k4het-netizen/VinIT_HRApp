'use client';

/**
 * One application with what the viewer may see of it (plan 6.5): the application and latest assessment,
 * the status history (reviewers), evidence sign-offs (evidence viewers) and a URL for the original CV
 * (a signed URL, or a blob URL for locally stored files, revoked when replaced or on unmount).
 * A response that arrives after a newer load started is ignored.
 */
import { useCallback, useEffect, useRef, useState } from 'react';
import { useI18n } from '@/i18n/I18nProvider';
import { applicationsApi, evidenceSignoffsApi } from '@/lib/api';
import { errorMessage } from '@/lib/errors';
import type { ApplicationWithAssessment, EvidenceSignoff } from '@/types';

export interface StatusEvent {
  event_id: string;
  previous_status: string | null;
  new_status: string;
  reason: string | null;
  note: string | null;
  changed_at: string;
  changed_by_name: string | null;
}

export function useApplicantDetail(positionId: string, applicantId: string) {
  const { t } = useI18n();
  const [application, setApplication] = useState<ApplicationWithAssessment | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [history, setHistory] = useState<StatusEvent[]>([]);
  const [historyError, setHistoryError] = useState<string | null>(null);
  const [signoffs, setSignoffs] = useState<Record<string, EvidenceSignoff>>({});
  const [cvUrl, setCvUrl] = useState<string | null>(null);
  const [cvError, setCvError] = useState<string | null>(null);
  const blobUrl = useRef<string | null>(null);
  const requestId = useRef(0);

  const revokeBlob = () => { if (blobUrl.current) { URL.revokeObjectURL(blobUrl.current); blobUrl.current = null; } };

  const loadData = useCallback(async (initial = false) => {
    const currentRequest = ++requestId.current;
    const current = () => currentRequest === requestId.current;
    try {
      if (initial) setLoading(true);
      const res = await applicationsApi.getById(applicantId);
      if (!current()) return;
      if (res.data.position_id !== positionId) throw new Error(t("Hồ sơ không thuộc vị trí này"));
      setApplication(res.data);
      setError(null);
      if (res.data.can_update_status) {
        applicationsApi.getStatusEvents(applicantId).then(events => {
          if (current()) { setHistory(events.data || []); setHistoryError(null); }
        }).catch(() => { if (current()) setHistoryError(t("Không thể tải lịch sử trạng thái.")); });
      } else { setHistory([]); setHistoryError(null); }
      if (res.data.can_view_assessment_evidence) {
        evidenceSignoffsApi.forApplication(applicantId).then(resSignoffs => {
          if (current()) setSignoffs(resSignoffs.data?.signoffs || {});
        }).catch(() => { if (current()) setSignoffs({}); });
      } else { setSignoffs({}); }
      if (res.data.can_view_cv) {
        try {
          const cvRes = await applicationsApi.getCvUrl(applicantId);
          if (!current()) return;
          revokeBlob();
          setCvError(null);
          if (typeof cvRes.data.signed_url === 'string') {
            setCvUrl(cvRes.data.signed_url);
          } else if (cvRes.data.source === 'local') {
            const file = await applicationsApi.getCvBlob(applicantId);
            if (!current()) return;
            blobUrl.current = URL.createObjectURL(file.data);
            setCvUrl(blobUrl.current);
          } else {
            setCvUrl(null);
            setCvError(t("Không thể lấy đường dẫn CV."));
          }
        } catch {
          if (current()) { setCvUrl(null); setCvError(t("Không thể tải CV gốc. Vui lòng thử lại sau.")); }
        }
      } else {
        revokeBlob();
        setCvUrl(null); setCvError(null);
      }
    } catch (err: any) {
      if (current()) {
        if (err.response?.status === 403 || err.response?.status === 404) setApplication(null);
        setError(errorMessage(err, t("Không thể tải thông tin hồ sơ")));
      }
    } finally { if (current()) setLoading(false); }
  }, [applicantId, positionId, t]);

  useEffect(() => {
    loadData(true);
    return () => { requestId.current += 1; revokeBlob(); };
  }, [loadData]);

  return { application, loading, error, setError, history, historyError, signoffs, setSignoffs, cvUrl, cvError, loadData };
}
