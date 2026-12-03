'use client';

/**
 * Everything the position detail page loads, and what follows from it (plan 6.5).
 *
 * Loads the position, its criteria and JD versions, the signed-in user, the status history, the approval
 * history of the newest criteria version, the workspace summary and, for HR, the application counts and the
 * running CV operation. While CVs are being processed it polls the counts and the operation.
 */
import { useCallback, useEffect, useState } from 'react';
import { useI18n } from '@/i18n/I18nProvider';
import { authApi, criteriaApi, dashboardApi, operationsApi, positionsApi } from '@/lib/api';
import { errorMessage } from '@/lib/errors';
import type { CriteriaVersion, JDVersion, Position, PositionStatusEvent, PositionWorkspace } from '@/types';

export type AppCounts = { total: number; processing: number; needs_review: number; shortlisted: number };

/** What the signed-in user may do on this position. */
export function positionRoles(me: any, positionId: string) {
  const assignments = me?.position_assignments?.filter((p: any) => p.position_id === positionId) || [];
  const positionRoles = new Set<string>(assignments.map((p: any) => p.position_role));
  const systemRoles = new Set<string>(me?.system_roles || []);
  const isGlobalHr = systemRoles.has('ADMIN') || systemRoles.has('HR_LEAD');
  const isHR = positionRoles.has('HR_RECRUITER') || positionRoles.has('HR_LEAD') || isGlobalHr;
  const canDirectApprove = isGlobalHr || positionRoles.has('HR_LEAD');
  return {
    positionRoles, systemRoles, isHR, isGlobalHr, canDirectApprove,
    isHM: positionRoles.has('HIRING_MANAGER'),
    // The assigned HR Recruiter may also approve without the HM, but only after accepting responsibility.
    canHrSelfApprove: !canDirectApprove && positionRoles.has('HR_RECRUITER'),
    myId: (me?.user_id || '') as string,
  };
}

export function usePositionDetail(positionId: string) {
  const { t } = useI18n();
  const [position, setPosition] = useState<Position | null>(null);
  const [criteriaVersions, setCriteriaVersions] = useState<CriteriaVersion[]>([]);
  const [jdVersions, setJdVersions] = useState<JDVersion[]>([]);
  const [me, setMe] = useState<any>(null);
  const [statusEvents, setStatusEvents] = useState<PositionStatusEvent[]>([]);
  const [approvalHistory, setApprovalHistory] = useState<any[]>([]);
  const [workspace, setWorkspace] = useState<PositionWorkspace | null>(null);
  const [appCounts, setAppCounts] = useState<AppCounts | null>(null);
  const [operationStatus, setOperationStatus] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const updateCounts = useCallback(async () => {
    const stats = (await dashboardApi.getPosition(positionId)).data;
    setAppCounts({ total: stats.total_applications, processing: stats.applications_processing,
      needs_review: stats.files_needing_hr_review, shortlisted: stats.applications_by_status.SHORTLIST });
  }, [positionId]);

  const loadData = useCallback(async (initial = false) => {
    try {
      if (initial) setLoading(true);
      const [posRes, criteriaRes, meRes, jdRes] = await Promise.all([
        positionsApi.getById(positionId), criteriaApi.listVersions(positionId), authApi.me(), positionsApi.getJdVersions(positionId),
      ]);
      setPosition(posRes.data);
      setCriteriaVersions(criteriaRes.data);
      setJdVersions(jdRes.data);
      setMe(meRes.data);
      try { setStatusEvents((await positionsApi.getStatusEvents(positionId)).data || []); }
      catch { setStatusEvents([]); }
      const latestVersion = criteriaRes.data[0];
      if (latestVersion) {
        try { setApprovalHistory((await criteriaApi.getApprovalEvents(latestVersion.criteria_version_id)).data || []); }
        catch { setApprovalHistory([]); }
      } else setApprovalHistory([]);
      setError(null);
      try {
        const workspaceRes = await positionsApi.getWorkspace(positionId);
        setWorkspace(workspaceRes.data);
        const active = workspaceRes.data.active_operation;
        if (initial && active) {
          setOperationStatus((previous: any) => previous || { operation_id: active.operation_id, status: active.status, stage: active.stage, capability: active.stage });
        }
      } catch { setWorkspace(null); }
      // Show workflow statistics only to HR; an HM uses the shared shortlist.
      const { isHR } = positionRoles(meRes.data, positionId);
      if (isHR) {
        try { await updateCounts(); }
        catch { setAppCounts(null); setError(t("Không thể tải thống kê hồ sơ. Vui lòng làm mới trang.")); }
      } else setAppCounts(null);
      if (initial && isHR) {
        try {
          const active = await operationsApi.getActiveForPosition(positionId);
          if (active.data) setOperationStatus(active.data);
        } catch { setError(t("Không thể tải tiến trình xử lý. Vui lòng làm mới trang.")); }
      }
    } catch (err: any) {
      setError(errorMessage(err, t("Không thể tải thông tin vị trí")));
    } finally {
      setLoading(false);
    }
  }, [positionId, updateCounts, t]);

  useEffect(() => { loadData(true); }, [loadData]);

  const isOperationRunning = !!operationStatus && !['COMPLETED', 'FAILED'].includes(operationStatus.status);
  const operationId = isOperationRunning ? operationStatus.operation_id : null;

  // Refresh counts throughout extraction and assessment, even after navigation.
  useEffect(() => {
    if (!isOperationRunning && !(appCounts?.processing)) return;
    const timer = setInterval(() => {
      updateCounts().catch(() => setError(t("Không thể cập nhật tiến trình CV. Vui lòng thử làm mới.")));
    }, 5000);
    return () => clearInterval(timer);
  }, [isOperationRunning, appCounts?.processing, updateCounts, t]);

  useEffect(() => {
    if (!operationId) return;
    let cancelled = false;
    const timer = setInterval(async () => {
      try {
        const res = await operationsApi.getStatus(operationId);
        if (cancelled) return;
        setOperationStatus(res.data);
        if (res.data.status === 'COMPLETED' || res.data.status === 'FAILED') {
          clearInterval(timer);
          await loadData();
        }
      } catch {
        // Keep polling on transient errors; do not silently report completion.
        if (!cancelled) setError(t("Không thể cập nhật tiến trình. Hệ thống sẽ thử lại."));
      }
    }, 2000);
    return () => { cancelled = true; clearInterval(timer); };
  }, [operationId, loadData, t]);

  const latestJd: JDVersion | undefined = jdVersions[0];
  // Versions are returned newest-first. A newer draft/rejected version must not
  // disappear behind a previously approved version.
  const currentCriteria: CriteriaVersion | undefined = criteriaVersions[0];
  const approvedCriteria = criteriaVersions.find(c => c.status === 'APPROVED' && c.jd_version_id === latestJd?.jd_version_id);
  const criteriaStale = !!currentCriteria && !!latestJd && currentCriteria.jd_version_id !== latestJd.jd_version_id;
  const hasOpenCriteria = criteriaVersions.some(c => ['DRAFT', 'PENDING_HR_REVIEW', 'PENDING_HM_APPROVAL'].includes(c.status));

  return {
    positionId, position, setPosition, criteriaVersions, jdVersions, me, statusEvents, approvalHistory, workspace,
    appCounts, updateCounts, operationStatus, setOperationStatus, isOperationRunning, loading, error, setError, loadData,
    latestJd, currentCriteria, approvedCriteria, criteriaStale, hasOpenCriteria,
    roles: positionRoles(me, positionId),
  };
}

export type PositionDetail = ReturnType<typeof usePositionDetail>;
