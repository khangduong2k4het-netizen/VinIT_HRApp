'use client';

/**
 * The ranked applications of a position and the assessment run that refreshes them (plan 6.5).
 *
 * Loads the latest ranking merged with every application, picks up an assessment already running, and polls a
 * running assessment until it finishes.
 */
import { useCallback, useEffect, useRef, useState } from 'react';
import { useI18n } from '@/i18n/I18nProvider';
import { localizeServerMessage } from '@/i18n/serverMessages';
import { useToast } from '@/components/common/ToastProvider';
import { applicationsApi, assessmentsApi, operationsApi } from '@/lib/api';
import { mergeRankingWithApplications } from '@/lib/applicantReview';
import { errorMessage } from '@/lib/errors';
import type { OperationStatus, RankingItem } from '@/types';

export function useRanking(positionId: string) {
  const { t } = useI18n();
  const notify = useToast();
  const [items, setItems] = useState<RankingItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [rankingError, setRankingError] = useState<string | null>(null);
  // 403 on the ranking: this viewer (e.g. a Hiring Manager) has no access to the applicant list.
  const [forbidden, setForbidden] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [assessing, setAssessing] = useState(false);
  const [operationStatus, setOperationStatus] = useState<OperationStatus | null>(null);
  const pollTimerRef = useRef<ReturnType<typeof setInterval> | null>(null);

  const loadRanking = useCallback(async () => {
    try {
      const [rankRes, appsRes] = await Promise.all([
        assessmentsApi.getLatestRanking(positionId),
        applicationsApi.listAll(positionId),
      ]);
      setRankingError(null);
      setForbidden(false);
      setItems(mergeRankingWithApplications(rankRes.data || [], appsRes, t("Chưa trích xuất tên")));
    } catch (err: any) {
      if (err.response?.status === 403) { setForbidden(true); return; }
      setRankingError(errorMessage(err, t("Không thể tải bảng xếp hạng")));
    } finally {
      setLoading(false);
    }
  }, [positionId, t]);

  const stopPolling = useCallback(() => {
    if (pollTimerRef.current) {
      clearInterval(pollTimerRef.current);
      pollTimerRef.current = null;
    }
  }, []);

  const pollOperation = useCallback((operationId: string) => {
    stopPolling();
    pollTimerRef.current = setInterval(async () => {
      try {
        const data = (await operationsApi.getStatus(operationId)).data;
        setOperationStatus(data);
        if (data.status === 'COMPLETED' || data.status === 'FAILED') {
          stopPolling();
          setAssessing(false);
          if (data.status === 'COMPLETED') {
            await loadRanking();
            notify(data.progress?.failed ? t("Hoàn tất với {0} tệp cần kiểm tra.", data.progress.failed) : t("Đã cập nhật kết quả xếp hạng."), data.progress?.failed ? 'warning' : 'success');
          } else {
            setError(t("Đánh giá thất bại: {0}", data.error_message ? localizeServerMessage(data.error_message) : t("Lỗi không xác định")));
          }
        }
      } catch {
        setError(t("Không thể cập nhật tiến trình. Hệ thống sẽ thử lại."));
      }
    }, 2000);
  }, [loadRanking, notify, stopPolling, t]);

  useEffect(() => {
    let mounted = true;
    loadRanking();
    operationsApi.getActiveForPosition(positionId).then(res => {
      if (mounted && res.data) { setAssessing(true); setOperationStatus(res.data); pollOperation(res.data.operation_id); }
    }).catch((err: any) => {
      // A 403 here means no access at all; the access message already explains it.
      if (mounted && err?.response?.status !== 403) setError(t("Không thể tải tiến trình đang xử lý."));
    });
    return () => { mounted = false; stopPolling(); };
  }, [loadRanking, stopPolling, pollOperation, positionId, t]);

  const runAssessment = async () => {
    try {
      setAssessing(true);
      setError(null);
      const res = await assessmentsApi.runForPosition(positionId);
      if (String(res.data.status).toUpperCase() === 'COMPLETED') {
        setAssessing(false); notify(res.data.message || t("Không có hồ sơ cần đánh giá."), 'info');
        await loadRanking();
      } else {
        const opId = res.data.operation_id;
        setOperationStatus({ operation_id: opId, status: 'PENDING', progress: undefined });
        pollOperation(opId);
      }
    } catch (err: any) {
      setError(errorMessage(err, t("Không thể chạy đánh giá")));
      setAssessing(false);
    }
  };

  return { items, loading, rankingError, forbidden, error, setError, assessing, operationStatus, loadRanking, runAssessment };
}
