'use client';

/**
 * Position detail: header, workflow summary and five tabs (criteria, applications, shortlist, JD, history).
 *
 * Data and polling live in hooks/usePositionDetail.ts, the CV batch in hooks/useCvIntake.ts, and each tab and
 * dialog in _components/ (plan 6.5). This file wires them together and keeps the open tab in `?tab=`.
 */
import * as React from 'react';
import { useCallback, useEffect, useState } from 'react';
import { useParams, useRouter } from 'next/navigation';
import { Alert, Box, Button, CircularProgress, Tab, Tabs } from '@mui/material';
import { useI18n } from '@/i18n/I18nProvider';
import { criteriaApi, positionsApi } from '@/lib/api';
import { errorMessage } from '@/lib/errors';
import { setUrlParam } from '@/lib/navMemory';
import PositionIntakeChannelsCard from '@/components/positions/PositionIntakeChannelsCard';
import { PositionOwnerCard } from '@/components/positions/PositionOwnerPanel';
import WorkflowStepper from '@/components/workflow/WorkflowStepper';
import NextActionCard from '@/components/workflow/NextActionCard';
import PositionSummary from '@/components/workflow/PositionSummary';
import type { PositionWorkspace } from '@/types';
import { usePositionDetail } from './hooks/usePositionDetail';
import { useCvIntake } from './hooks/useCvIntake';
import TabPanel, { TAB_SLUGS, tabFromSlug } from './_components/TabPanel';
import PositionHeader from './_components/PositionHeader';
import OperationNotices from './_components/OperationNotices';
import CriteriaTab from './_components/CriteriaTab';
import ApplicationsTab from './_components/ApplicationsTab';
import ShortlistTab from './_components/ShortlistTab';
import JdTab from './_components/JdTab';
import HistoryTab from './_components/HistoryTab';
import ApplyTemplateDialog from './_components/ApplyTemplateDialog';
import SaveTemplateDialog from './_components/SaveTemplateDialog';
import EditPositionDialog from './_components/EditPositionDialog';

type HeaderDialog = 'edit' | 'applyTemplate' | 'saveTemplate' | null;

const scrollToIntakeSoon = (delay: number) =>
  window.setTimeout(() => document.getElementById('cv-intake')?.scrollIntoView({ behavior: 'smooth', block: 'start' }), delay);

export default function PositionDetailPage() {
  const { t } = useI18n();
  const router = useRouter();
  const positionId = useParams().id as string;
  const detail = usePositionDetail(positionId);
  const { position, currentCriteria, approvedCriteria, workspace, roles, error, setError, loadData, setOperationStatus, updateCounts } = detail;

  const [activeTab, setActiveTab] = useState(0);
  const [headerDialog, setHeaderDialog] = useState<HeaderDialog>(null);
  const [generating, setGenerating] = useState(false);
  const [creatingVersion, setCreatingVersion] = useState(false);
  const [publicApplyBusy, setPublicApplyBusy] = useState(false);
  const intake = useCvIntake(positionId, async operationId => {
    setOperationStatus({ operation_id: operationId, status: 'PENDING', capability: 'CV_PROCESSING' });
    await updateCounts();
  });

  // Keep the open tab in the URL (?tab=) so returning to this page reopens it.
  const tabUrlReady = React.useRef(false);
  useEffect(() => {
    if (tabUrlReady.current) setUrlParam('tab', activeTab === 0 ? null : TAB_SLUGS[activeTab]);
  }, [activeTab]);
  useEffect(() => {
    const search = new URLSearchParams(window.location.search);
    const tabIndex = tabFromSlug(search.get('tab'));
    if (tabIndex != null) setActiveTab(tabIndex);
    tabUrlReady.current = true;
    if (search.get('intake') === '1') {
      const timer = scrollToIntakeSoon(350);
      return () => window.clearTimeout(timer);
    }
  }, []);

  const scrollToIntake = useCallback(() => {
    setActiveTab(1);
    scrollToIntakeSoon(80);
  }, []);

  const handleGenerateCriteria = async () => {
    try {
      setGenerating(true); setError(null);
      await criteriaApi.generateDraft(positionId);
      await loadData();
    } catch (err: any) {
      setError(errorMessage(err, t("Không thể tạo đề xuất tiêu chí")));
    } finally { setGenerating(false); }
  };

  const handleCreateNewVersion = async () => {
    if (!currentCriteria || creatingVersion) return;
    try {
      setCreatingVersion(true); setError(null);
      await criteriaApi.createNewVersion(currentCriteria.criteria_version_id);
      setActiveTab(0);
      await loadData();
    } catch (err: any) {
      setError(errorMessage(err, t("Không thể tạo phiên bản tiêu chí mới")));
    } finally { setCreatingVersion(false); }
  };

  const handlePublicApply = async (_event: React.ChangeEvent<HTMLInputElement>, enabled: boolean) => {
    if (!position || publicApplyBusy) return;
    setPublicApplyBusy(true); setError(null);
    try {
      await positionsApi.setPublicApply(positionId, enabled);
      detail.setPosition({ ...position, public_apply_enabled: enabled });
    } catch (err: any) {
      setError(errorMessage(err, t("Không thể cập nhật cổng ứng tuyển công khai")));
    } finally { setPublicApplyBusy(false); }
  };

  const handleNextAction = (action: PositionWorkspace['workflow']['next_action']) => {
    if (action.code === 'GENERATE_CRITERIA' || action.code === 'REGENERATE_CRITERIA') {
      void handleGenerateCriteria();
      return;
    }
    if (action.code === 'UPLOAD_CV') {
      scrollToIntake();
      return;
    }
    if (action.target.pathname !== `/positions/${positionId}`) {
      router.push(`${action.target.pathname}${action.target.search ? `?${action.target.search}` : ''}`);
      return;
    }
    const search = new URLSearchParams(action.target.search || '');
    const tabIndex = tabFromSlug(search.get('tab'));
    if (tabIndex != null) setActiveTab(tabIndex);
    if (search.get('intake') === '1') scrollToIntake();
  };

  if (detail.loading) {
    return (
      <Box sx={{ display: 'flex', justifyContent: 'center', mt: 10 }}>
        <CircularProgress color="secondary" />
      </Box>
    );
  }

  if (!position) {
    return <Alert severity="error" action={<Button onClick={() => loadData(true)}>{t("Thử lại")}</Button>}>{t(error || "Không tìm thấy vị trí")}</Alert>;
  }

  const closeHeaderDialog = () => setHeaderDialog(null);
  return (
    <Box>
      <PositionHeader detail={detail} generating={generating} creatingVersion={creatingVersion}
        onEdit={() => setHeaderDialog('edit')} onGenerate={handleGenerateCriteria}
        onApplyTemplate={() => setHeaderDialog('applyTemplate')} onSaveTemplate={() => setHeaderDialog('saveTemplate')}
        onCreateVersion={handleCreateNewVersion} onUpload={scrollToIntake} />

      {roles.isHR && <PositionOwnerCard position={position} myId={roles.myId} isGlobal={roles.isGlobalHr} onChanged={() => loadData()} />}

      {roles.isHR && (
        <PositionIntakeChannelsCard
          positionCode={position.position_code}
          positionStatus={position.status}
          approvedCriteria={!!approvedCriteria}
          publicApplyEnabled={!!position.public_apply_enabled}
          publicApplyBusy={publicApplyBusy}
          onTogglePublicApply={handlePublicApply}
        />
      )}

      {error && (
        <Alert severity="error" sx={{ mb: 3 }} onClose={() => setError(null)}>
          {t(error)}
        </Alert>
      )}

      {workspace && (
        <>
          <PositionSummary workspace={workspace} />
          <WorkflowStepper workspace={workspace} />
          <NextActionCard workspace={workspace} onAction={handleNextAction} />
        </>
      )}

      <OperationNotices detail={detail} />

      <Box sx={{ borderBottom: 1, borderColor: 'divider' }}>
        <Tabs value={activeTab} onChange={(_event, value: number) => setActiveTab(value)} variant="scrollable" scrollButtons="auto" aria-label={t("Thông tin vị trí")}>
          <Tab label={t("Tiêu chí đánh giá")} />
          <Tab label={t("Danh sách ứng viên")} />
          <Tab label={t("Shortlist đã chia sẻ")} />
          <Tab label={t("Mô tả công việc (JD)")} />
          <Tab label={t("Lịch sử trạng thái")} />
        </Tabs>
      </Box>

      <TabPanel value={activeTab} index={0}>
        <CriteriaTab detail={detail} generating={generating} onGenerate={handleGenerateCriteria}
          onApplyTemplate={() => setHeaderDialog('applyTemplate')} />
      </TabPanel>
      <TabPanel value={activeTab} index={1}>
        <ApplicationsTab detail={detail} intake={intake} onUploadClick={scrollToIntake} />
      </TabPanel>
      <TabPanel value={activeTab} index={2}><ShortlistTab /></TabPanel>
      <TabPanel value={activeTab} index={3}><JdTab detail={detail} /></TabPanel>
      <TabPanel value={activeTab} index={4}><HistoryTab statusEvents={detail.statusEvents} /></TabPanel>

      {headerDialog === 'edit' && (
        <EditPositionDialog position={position} onClose={closeHeaderDialog}
          onSaved={async () => { closeHeaderDialog(); await loadData(); }} />
      )}
      {headerDialog === 'applyTemplate' && (
        <ApplyTemplateDialog positionId={positionId} hasOpenCriteria={detail.hasOpenCriteria} onClose={closeHeaderDialog}
          onApplied={async () => { closeHeaderDialog(); setActiveTab(0); await loadData(); }} />
      )}
      {headerDialog === 'saveTemplate' && approvedCriteria && (
        <SaveTemplateDialog position={position} approvedCriteria={approvedCriteria} onClose={closeHeaderDialog} />
      )}
    </Box>
  );
}
