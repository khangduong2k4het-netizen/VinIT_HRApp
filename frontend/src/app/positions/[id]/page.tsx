'use client';

import { useI18n } from '@/i18n/I18nProvider';
import { localizeServerMessage } from '@/i18n/serverMessages';

import * as React from 'react';
import {
  Box,
  Typography,
  Button,
  Tabs,
  Tab,
  Card,
  CardContent,
  Grid,
  CircularProgress,
  Alert,
  Breadcrumbs,
  Link as MuiLink,
  Divider,
  List,
  ListItem,
  Chip,
  Dialog,
  DialogTitle,
  DialogContent,
  DialogActions,
  TextField,
  FormControl,
  InputLabel,
  MenuItem,
  Select,
  Checkbox,
  Switch,
  FormControlLabel,
} from '@mui/material';
import HomeIcon from '@mui/icons-material/Home';
import UploadFileIcon from '@mui/icons-material/UploadFile';
import AutoAwesomeIcon from '@mui/icons-material/AutoAwesome';
import CheckCircleIcon from '@mui/icons-material/CheckCircle';
import WarningIcon from '@mui/icons-material/Warning';
import EditOutlinedIcon from '@mui/icons-material/EditOutlined';
import AddIcon from '@mui/icons-material/Add';
import DeleteOutlineIcon from '@mui/icons-material/DeleteOutline';
import TuneIcon from '@mui/icons-material/Tune';
import AdminPanelSettingsIcon from '@mui/icons-material/AdminPanelSettings';
import { useEffect, useState, useCallback } from 'react';
import { useParams, useRouter } from 'next/navigation';
import Link from 'next/link';
import { positionsApi, criteriaApi, applicationsApi, operationsApi, authApi, dashboardApi, rubricApi } from '@/lib/api';
import { setUrlParam } from '@/lib/navMemory';
import PageHeader from '@/components/common/PageHeader';
import ActionOverflowMenu from '@/components/common/ActionOverflowMenu';
import PositionIntakeChannelsCard from '@/components/positions/PositionIntakeChannelsCard';
import { JdFlagBanner, PositionOwnerCard } from '@/components/positions/PositionOwnerPanel';

const TAB_SLUGS = ['criteria', 'applications', 'shortlist', 'jd', 'history'] as const;
const tabFromSlug = (slug: string | null) => { const i = (TAB_SLUGS as readonly string[]).indexOf(slug || ''); return i >= 0 ? i : null; };
import LibraryBooksIcon from '@mui/icons-material/LibraryBooks';
import BookmarkAddOutlinedIcon from '@mui/icons-material/BookmarkAddOutlined';
import ContentCopyIcon from '@mui/icons-material/ContentCopy';
import StatusBadge from '@/components/common/StatusBadge';
import WorkflowStepper from '@/components/workflow/WorkflowStepper';
import NextActionCard from '@/components/workflow/NextActionCard';
import PositionSummary from '@/components/workflow/PositionSummary';
import OperationProgressPanel from '@/components/workflow/OperationProgressPanel';
import CVIntakePanel from '@/components/positions/CVIntakePanel';
import { validateIntakeFiles } from '@/lib/intake';
import type { Position, CriteriaVersion, Criterion, JDVersion, RequirementSpec, PositionWorkspace, PositionStatusEvent, TemplateMatch, JobFamily } from '@/types';

// Protected attributes reported by the backend fairness screen (F1.02).
const FAIRNESS_ATTRIBUTE_LABELS: Record<string, string> = {
  AGE: 'Tuổi', GENDER: 'Giới tính', APPEARANCE: 'Ngoại hình', MARITAL_STATUS: 'Hôn nhân/gia đình',
  PERSONALITY: 'Tính cách', CULTURE_FIT: 'Phù hợp văn hóa', NATIONALITY_ETHNICITY: 'Quốc tịch/dân tộc', RELIGION: 'Tôn giáo',
};

interface TabPanelProps {
  children?: React.ReactNode;
  index: number;
  value: number;
}

function TabPanel(props: TabPanelProps) {
  const { children, value, index, ...other } = props;
  return (
    <div
      role="tabpanel"
      hidden={value !== index}
      id={`position-tabpanel-${index}`}
      {...other}
    >
      {value === index && <Box sx={{ py: 3 }}>{children}</Box>}
    </div>
  );
}

function requirementSpecSummary(criterion: Criterion, t: (text: string) => string): string {
  const spec = criterion.requirement_spec;
  if (!spec) return t("Chưa có đặc tả yêu cầu cấu trúc; hệ thống sẽ suy luận bản nháp khi HR duyệt.");
  const details: string[] = [spec.kind];
  if (spec.min_years != null) details.push(`≥ ${spec.min_years} ${t("năm")}`);
  if (spec.required_degree_level != null) details.push(`${t("bậc bằng")} ${spec.required_degree_level}`);
  if (spec.required_ielts != null) details.push(`IELTS ${spec.required_ielts}`);
  if (spec.required_toeic != null) details.push(`TOEIC ${spec.required_toeic}`);
  if (spec.required_cefr) details.push(spec.required_cefr);
  if (spec.terms?.length) details.push(spec.terms.join(', '));
  return details.join(' · ');
}

function formatPercent(value: number): string {
  if (!Number.isFinite(value)) return '0';
  return String(Math.round(value * 100) / 100);
}

function distributeWeights(items: Criterion[], mode: 'equal' | 'proportional'): Record<string, string> {
  if (items.length === 0) return {};
  let cents: number[];
  if (mode === 'equal') {
    const base = Math.floor(10000 / items.length);
    cents = items.map(() => base);
  } else {
    const total = items.reduce((sum, item) => sum + Math.max(0, Number(item.weight_in_group) || 0), 0);
    if (total <= 0) return distributeWeights(items, 'equal');
    cents = items.map(item => Math.round((Math.max(0, Number(item.weight_in_group) || 0) / total) * 10000));
  }
  let diff = 10000 - cents.reduce((sum, value) => sum + value, 0);
  let index = cents.indexOf(Math.max(...cents));
  while (diff !== 0) {
    const step = diff > 0 ? 1 : -1;
    if (cents[index] + step >= 0) cents[index] += step;
    diff -= step;
    index = (index + 1) % cents.length;
  }
  return Object.fromEntries(items.map((item, itemIndex) => [item.criterion_id, (cents[itemIndex] / 100).toFixed(2)]));
}

export default function PositionDetailPage() {
  const { t, dateLocale, locale } = useI18n();
  const params = useParams();
  const router = useRouter();
  const positionId = params.id as string;

  const [position, setPosition] = useState<Position | null>(null);
  const [publicApplyBusy, setPublicApplyBusy] = useState(false);
  const [criteriaVersions, setCriteriaVersions] = useState<CriteriaVersion[]>([]);
  const [jdVersions, setJdVersions] = useState<JDVersion[]>([]);
  const [selectedJdId, setSelectedJdId] = useState('');
  const [jdDialogOpen, setJdDialogOpen] = useState(false);
  const [jdContent, setJdContent] = useState('');
  const [jdLanguage, setJdLanguage] = useState<'vi' | 'en'>('vi');
  const [jdExpected, setJdExpected] = useState('');
  const [jdError, setJdError] = useState<string | null>(null);
  const [jdNote, setJdNote] = useState('');
  const [savingJd, setSavingJd] = useState(false);
  const [me, setMe] = useState<any>(null);
  const [activeTab, setActiveTab] = useState(0);
  const tabUrlReady = React.useRef(false);
  // Keep the open tab in the URL (?tab=) so returning to this page reopens it.
  useEffect(() => {
    if (tabUrlReady.current) setUrlParam('tab', activeTab === 0 ? null : TAB_SLUGS[activeTab]);
  }, [activeTab]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [generating, setGenerating] = useState(false);
  const [workspace, setWorkspace] = useState<PositionWorkspace | null>(null);
  const [uploading, setUploading] = useState(false);
  const [uploadProgress, setUploadProgress] = useState(0);
  const [operationStatus, setOperationStatus] = useState<any>(null);
  const [selectedFiles, setSelectedFiles] = useState<File[]>([]);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const [approvalAction, setApprovalAction] = useState<'REJECT' | 'REQUEST_CHANGES' | null>(null);
  const [approvalComment, setApprovalComment] = useState('');
  const [approving, setApproving] = useState(false);
  const [editingCriterion, setEditingCriterion] = useState<Criterion | null>(null);
  const [savingCriterion, setSavingCriterion] = useState(false);
  const [criterionError, setCriterionError] = useState<string | null>(null);
  const [weightDialogOpen, setWeightDialogOpen] = useState(false);
  const [mandatoryWeight, setMandatoryWeight] = useState('70');
  const [savingWeights, setSavingWeights] = useState(false);
  const [weightError, setWeightError] = useState<string | null>(null);
  const [itemWeightsOpen, setItemWeightsOpen] = useState(false);
  const [itemWeightDraft, setItemWeightDraft] = useState<Record<string, string>>({});
  const [itemWeightError, setItemWeightError] = useState<string | null>(null);
  const [savingItemWeights, setSavingItemWeights] = useState(false);
  const [deletingCriterion, setDeletingCriterion] = useState<Criterion | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [positionDialogOpen, setPositionDialogOpen] = useState(false);
  const [positionTitle, setPositionTitle] = useState('');
  const [positionStatus, setPositionStatus] = useState<Position['status']>('OPEN');
  const [savingPosition, setSavingPosition] = useState(false);
  const [positionEditError, setPositionEditError] = useState<string | null>(null);
  const [approvalHistory, setApprovalHistory] = useState<any[]>([]);
  // HR self-approval (no Hiring Manager review): explicit responsibility acknowledgement.
  const [selfApproveOpen, setSelfApproveOpen] = useState(false);
  const [acceptResponsibility, setAcceptResponsibility] = useState(false);
  const [appCounts, setAppCounts] = useState<{total: number; processing: number; needs_review: number; shortlisted: number} | null>(null);
  // F1.01: status history and reason; F1.02: copy to a new version; F2.01: apply a template.
  const [statusEvents, setStatusEvents] = useState<PositionStatusEvent[]>([]);
  const [positionStatusReason, setPositionStatusReason] = useState('');
  const [families, setFamilies] = useState<JobFamily[]>([]);
  const [positionFamilyId, setPositionFamilyId] = useState('');
  const [positionLevel, setPositionLevel] = useState('');
  const [positionPosting, setPositionPosting] = useState('');
  const [creatingVersion, setCreatingVersion] = useState(false);
  const [templateDialogOpen, setTemplateDialogOpen] = useState(false);
  const [templateMatches, setTemplateMatches] = useState<TemplateMatch[]>([]);
  const [templatesLoading, setTemplatesLoading] = useState(false);
  const [selectedTemplateId, setSelectedTemplateId] = useState('');
  const [applyingTemplate, setApplyingTemplate] = useState(false);
  const [templateError, setTemplateError] = useState<string | null>(null);
  // F2.01: save the approved criteria as a template draft ('' target = a new template).
  const [saveTplOpen, setSaveTplOpen] = useState(false);
  const [saveTplTarget, setSaveTplTarget] = useState('');
  const [saveTplFamily, setSaveTplFamily] = useState('');
  const [saveTplTitle, setSaveTplTitle] = useState('');
  const [saveTplLevel, setSaveTplLevel] = useState('');
  const [saveTplNote, setSaveTplNote] = useState('');
  const [saveTplTemplates, setSaveTplTemplates] = useState<{ template_id: string; title: string; level_band: string | null; job_family_name?: string }[]>([]);
  const [saveTplBusy, setSaveTplBusy] = useState(false);
  const [saveTplError, setSaveTplError] = useState<string | null>(null);

  const latestJd = jdVersions[0];
  const approvedCriteria = criteriaVersions.find(c => c.status === 'APPROVED' && c.jd_version_id === latestJd?.jd_version_id);
  // Versions are returned newest-first. A newer draft/rejected version must not
  // disappear behind a previously approved version.
  const currentCriteria = criteriaVersions[0];
  const criteriaStale = !!currentCriteria && !!latestJd && currentCriteria.jd_version_id !== latestJd.jd_version_id;
  const selectedJd = jdVersions.find(jd => jd.jd_version_id === selectedJdId) || latestJd;

  const updateCounts = useCallback(async () => {
    const res = await dashboardApi.getPosition(positionId);
    const stats = res.data;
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
      setSelectedJdId(previous => jdRes.data.some((item: JDVersion) => item.jd_version_id === previous) ? previous : (jdRes.data[0]?.jd_version_id || ''));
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
        if (initial && workspaceRes.data.active_operation) {
          setOperationStatus((previous: any) => previous || { operation_id: workspaceRes.data.active_operation.operation_id, status: workspaceRes.data.active_operation.status, stage: workspaceRes.data.active_operation.stage, capability: workspaceRes.data.active_operation.stage });
        }
      } catch { setWorkspace(null); }
      const myRoles = meRes.data.position_assignments?.filter((p: any) => p.position_id === positionId).map((p: any) => p.position_role) || [];
      const hr = myRoles.includes('HR_RECRUITER') || myRoles.includes('HR_LEAD') || meRes.data.system_roles?.some((r: string) => r === 'ADMIN' || r === 'HR_LEAD');
      // Show workflow statistics only to HR; an HM uses the shared shortlist.
      if (hr) {
        try { await updateCounts(); }
        catch { setAppCounts(null); setError(t("Không thể tải thống kê hồ sơ. Vui lòng làm mới trang.")); }
      } else setAppCounts(null);
      if (initial && hr) {
        try {
          const active = await operationsApi.getActiveForPosition(positionId);
          if (active.data) setOperationStatus(active.data);
        } catch { setError(t("Không thể tải tiến trình xử lý. Vui lòng làm mới trang.")); }
      }
    } catch (err: any) {
      setError(err.response?.data?.detail || t("Không thể tải thông tin vị trí"));
    } finally {
      setLoading(false);
    }
  }, [positionId, updateCounts, t]);

  useEffect(() => { loadData(true); }, [loadData]);

  useEffect(() => {
    const search = new URLSearchParams(window.location.search);
    const tabIndex = tabFromSlug(search.get('tab'));
    if (tabIndex != null) setActiveTab(tabIndex);
    tabUrlReady.current = true;
    if (search.get('intake') === '1') {
      const timer = window.setTimeout(() => document.getElementById('cv-intake')?.scrollIntoView({ behavior: 'smooth', block: 'start' }), 350);
      return () => window.clearTimeout(timer);
    }
  }, []);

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

  const handleGenerateCriteria = async () => {
    try {
      setGenerating(true); setError(null);
      await criteriaApi.generateDraft(positionId);
      await loadData();
    } catch (err: any) {
      setError(err.response?.data?.detail || t("Không thể tạo đề xuất tiêu chí"));
    } finally { setGenerating(false); }
  };

  const handlePublicApply = async (_event: React.ChangeEvent<HTMLInputElement>, enabled: boolean) => {
    if (!position || publicApplyBusy) return;
    setPublicApplyBusy(true); setError(null);
    try {
      await positionsApi.setPublicApply(positionId, enabled);
      setPosition({ ...position, public_apply_enabled: enabled });
    } catch (err: any) {
      setError(err.response?.data?.detail || t("Không thể cập nhật cổng ứng tuyển công khai"));
    } finally { setPublicApplyBusy(false); }
  };

  const handleApprove = async (action: 'APPROVE' | 'DIRECT_APPROVE' | 'REJECT' | 'REQUEST_CHANGES', comment?: string, acceptResponsibility?: boolean) => {
    if (!currentCriteria || approving) return;
    try {
      setApproving(true); setError(null);
      await criteriaApi.approve(currentCriteria.criteria_version_id, action, comment, acceptResponsibility);
      setApprovalAction(null); setApprovalComment('');
      setSelfApproveOpen(false); setAcceptResponsibility(false);
      await loadData();
    } catch (err: any) {
      setError(err.response?.data?.detail || t("Thao tác không thành công"));
      setApprovalAction(null);
    } finally { setApproving(false); }
  };

  const saveCriterion = async () => {
    if (!editingCriterion || !currentCriteria) return;
    try {
      setSavingCriterion(true); setCriterionError(null);
      const payload = {
        name: editingCriterion.name.trim(), description: editingCriterion.description.trim(),
        category: editingCriterion.category,
        weight_in_group: Number(editingCriterion.weight_in_group),
        expected_evidence_keywords: editingCriterion.requirement_spec?.terms || editingCriterion.expected_evidence_keywords || [],
        requirement_spec: editingCriterion.requirement_spec || null,
      };
      if (editingCriterion.criterion_id) {
        await criteriaApi.updateItem(currentCriteria.criteria_version_id, editingCriterion.criterion_id, payload);
      } else {
        await criteriaApi.createItem(currentCriteria.criteria_version_id, payload);
      }
      setEditingCriterion(null);
      await loadData();
    } catch (err: any) {
      setCriterionError(err.response?.data?.detail || t("Không thể lưu tiêu chí"));
    } finally { setSavingCriterion(false); }
  };

  const startAddCriterion = (category: Criterion['category']) => {
    if (!currentCriteria) return;
    const siblings = currentCriteria.criteria.filter(item => item.category === category);
    setCriterionError(null);
    setEditingCriterion({
      criterion_id: '', criteria_version_id: currentCriteria.criteria_version_id,
      name: '', description: '', category,
      weight_in_group: siblings.length === 0 ? 100 : 0,
      expected_evidence_keywords: [],
      requirement_spec: { kind: 'SKILL', terms: [], required_languages: [] },
      display_order: currentCriteria.criteria.length,
    } as Criterion);
  };

  const deleteCriterion = async () => {
    if (!deletingCriterion || !currentCriteria) return;
    try {
      setDeleting(true); setCriterionError(null);
      await criteriaApi.deleteItem(currentCriteria.criteria_version_id, deletingCriterion.criterion_id);
      setDeletingCriterion(null);
      await loadData();
    } catch (err: any) {
      const detail = err.response?.data?.detail || t("Không thể xóa tiêu chí");
      setCriterionError(detail);
      setError(detail);
      setDeletingCriterion(null);
    } finally { setDeleting(false); }
  };

  const openItemWeights = () => {
    if (!currentCriteria) return;
    setItemWeightDraft(Object.fromEntries(currentCriteria.criteria.map(item => [item.criterion_id, String(item.weight_in_group)])));
    setItemWeightError(null);
    setItemWeightsOpen(true);
  };

  const applyDistributedWeights = (category: Criterion['category'], mode: 'equal' | 'proportional') => {
    if (!currentCriteria) return;
    const group = currentCriteria.criteria.filter(item => item.category === category);
    setItemWeightDraft(previous => ({ ...previous, ...distributeWeights(group, mode) }));
  };

  const saveItemWeights = async () => {
    if (!currentCriteria) return;
    try {
      setSavingItemWeights(true); setItemWeightError(null);
      await criteriaApi.updateItemWeights(
        currentCriteria.criteria_version_id,
        currentCriteria.criteria.map(item => ({ criterion_id: item.criterion_id, weight_in_group: Number(itemWeightDraft[item.criterion_id]) })),
      );
      setItemWeightsOpen(false);
      await loadData();
    } catch (err: any) {
      setItemWeightError(err.response?.data?.detail || t("Không thể lưu trọng số tiêu chí"));
    } finally { setSavingItemWeights(false); }
  };

  const weightValue = Number(mandatoryWeight);
  const validWeights = /^\d{1,3}(?:\.\d{0,2})?$/.test(mandatoryWeight) &&
    Number.isFinite(weightValue) && weightValue > 0 && weightValue <= 100;
  const niceWeight = validWeights ? Math.round((100 - weightValue) * 100) / 100 : null;

  const saveWeights = async () => {
    if (!currentCriteria || !validWeights || niceWeight === null || savingWeights) return;
    try {
      setSavingWeights(true); setWeightError(null);
      await criteriaApi.updateWeights(currentCriteria.criteria_version_id, weightValue, niceWeight);
      setWeightDialogOpen(false);
      await loadData();
    } catch (err: any) {
      const detail = err.response?.data?.detail;
      setWeightError(typeof detail === 'string' ? detail : t("Trọng số không hợp lệ. Vui lòng kiểm tra và thử lại."));
    } finally { setSavingWeights(false); }
  };

  const saveJd = async () => {
    if (!jdContent.trim() || !jdExpected || savingJd) return;
    try {
      setSavingJd(true); setJdError(null);
      const response = await positionsApi.createJdVersion(positionId, { content_text: jdContent.trim(), language_code: jdLanguage, expected_jd_version_id: jdExpected,
        ...(editingForOwner && jdNote.trim() ? { note_to_owner: jdNote.trim() } : {}) });
      setJdDialogOpen(false); setSelectedJdId(response.data.jd_version_id);
      await loadData();
    } catch (err: any) { setJdError(err.response?.data?.detail || t("Không thể lưu phiên bản JD.")); }
    finally { setSavingJd(false); }
  };

  const savePosition = async () => {
    if (!positionTitle.trim() || savingPosition) return;
    try {
      setSavingPosition(true); setPositionEditError(null);
      const statusChanged = position?.status !== positionStatus;
      await positionsApi.update(positionId, {
        title: positionTitle.trim(), status: positionStatus,
        ...(statusChanged && positionStatusReason.trim() ? { status_reason: positionStatusReason.trim() } : {}),
        ...(positionFamilyId && positionFamilyId !== position?.job_family_id ? { job_family_id: positionFamilyId } : {}),
        ...(positionLevel.trim() !== (position?.level || '') ? { level: positionLevel.trim() } : {}),
        ...(positionPosting.trim() !== (position?.posting_content || '').trim() ? { posting_content: positionPosting.trim() } : {}),
      });
      setPositionDialogOpen(false);
      await loadData();
    } catch (err: any) {
      const detail = err.response?.data?.detail;
      setPositionEditError(typeof detail === 'string' ? detail : t("Không thể cập nhật vị trí. Vui lòng thử lại."));
    } finally { setSavingPosition(false); }
  };

  const myPosAssignments = me?.position_assignments?.filter((p: any) => p.position_id === positionId) || [];
  const myPositionRoles = new Set(myPosAssignments.map((p: any) => p.position_role));
  const mySystemRoles = new Set(me?.system_roles || []);
  const isHR = myPositionRoles.has('HR_RECRUITER') || myPositionRoles.has('HR_LEAD') || mySystemRoles.has('ADMIN') || mySystemRoles.has('HR_LEAD');
  const isHM = myPositionRoles.has('HIRING_MANAGER');
  const isGlobalHr = mySystemRoles.has('ADMIN') || mySystemRoles.has('HR_LEAD');
  const myId: string = me?.user_id || '';
  // HR Lead / Admin saving a JD on someone else's position flags it for the owner.
  const editingForOwner = !!position?.owner_user_id && position.owner_user_id !== myId;
  const openJdDialog = () => {
    if (!latestJd) return;
    setJdContent(latestJd.content_text); setJdLanguage(latestJd.language_code); setJdExpected(latestJd.jd_version_id);
    setJdNote(''); setJdError(null); setJdDialogOpen(true);
  };
  const canDirectApprove = mySystemRoles.has('ADMIN') || mySystemRoles.has('HR_LEAD') || myPositionRoles.has('HR_LEAD');
  // The assigned HR Recruiter may also approve without the HM, but only after accepting responsibility.
  const canHrSelfApprove = !canDirectApprove && myPositionRoles.has('HR_RECRUITER');
  const openSelfApprove = () => { setAcceptResponsibility(false); setSelfApproveOpen(true); };
  // Latest decision of an approved version made without the Hiring Manager (direct approval).
  const lastApprovalEvent = approvalHistory.length ? approvalHistory[approvalHistory.length - 1] : null;
  const approvedWithoutHm = currentCriteria?.status === 'APPROVED' && lastApprovalEvent?.decision === 'DIRECT_APPROVE' ? lastApprovalEvent : null;
  const isSameApprover = !!currentCriteria?.approved_by_hr && currentCriteria.approved_by_hr === me?.user_id;
  const canEditCriteria = isHR && !!currentCriteria && ['DRAFT', 'PENDING_HR_REVIEW'].includes(currentCriteria.status);
  const fairnessIssues = currentCriteria?.fairness_warnings || [];
  const flaggedIds = new Set(fairnessIssues.map(w => w.criterion_id).filter(Boolean));
  const hasOpenCriteria = criteriaVersions.some(c => ['DRAFT', 'PENDING_HR_REVIEW', 'PENDING_HM_APPROVAL'].includes(c.status));
  const canCreateNewVersion = isHR && !!currentCriteria && ['APPROVED', 'REJECTED'].includes(currentCriteria.status) && !hasOpenCriteria;
  const selectedTemplate = templateMatches.find(m => m.template_version_id === selectedTemplateId);

  const handleCreateNewVersion = async () => {
    if (!currentCriteria || creatingVersion) return;
    try {
      setCreatingVersion(true); setError(null);
      await criteriaApi.createNewVersion(currentCriteria.criteria_version_id);
      setActiveTab(0);
      await loadData();
    } catch (err: any) {
      setError(err.response?.data?.detail || t("Không thể tạo phiên bản tiêu chí mới"));
    } finally { setCreatingVersion(false); }
  };

  const openTemplateDialog = async () => {
    setTemplateDialogOpen(true); setTemplateError(null); setSelectedTemplateId('');
    try {
      setTemplatesLoading(true);
      const res = await criteriaApi.getTemplateMatches(positionId);
      setTemplateMatches(res.data || []);
      if (res.data?.length) setSelectedTemplateId(res.data[0].template_version_id);
    } catch (err: any) {
      setTemplateError(err.response?.data?.detail || t("Không thể tải template phù hợp"));
    } finally { setTemplatesLoading(false); }
  };

  const applyTemplate = async () => {
    if (!selectedTemplateId || applyingTemplate) return;
    try {
      setApplyingTemplate(true); setTemplateError(null);
      await criteriaApi.applyTemplate(positionId, selectedTemplateId);
      setTemplateDialogOpen(false); setActiveTab(0);
      await loadData();
    } catch (err: any) {
      const detail = err.response?.data?.detail;
      setTemplateError(typeof detail === 'string' ? detail : t("Không thể áp dụng template"));
    } finally { setApplyingTemplate(false); }
  };

  const openSaveTemplateDialog = async () => {
    if (!position) return;
    setSaveTplOpen(true); setSaveTplError(null); setSaveTplTarget(''); setSaveTplNote('');
    setSaveTplFamily(position.job_family_id || ''); setSaveTplTitle(position.title || ''); setSaveTplLevel(position.level || '');
    try {
      const [fam, tpl] = await Promise.all([rubricApi.listFamilies(), rubricApi.listTemplates({ status: 'ALL' })]);
      setFamilies(fam.data || []); setSaveTplTemplates(tpl.data || []);
    } catch (err: any) {
      setSaveTplError(err.response?.data?.detail || t("Không thể tải thư viện rubric"));
    }
  };

  const saveAsTemplate = async () => {
    if (!approvedCriteria || saveTplBusy) return;
    try {
      setSaveTplBusy(true); setSaveTplError(null);
      const res = await rubricApi.createFromCriteria({
        criteria_version_id: approvedCriteria.criteria_version_id,
        ...(saveTplTarget ? { template_id: saveTplTarget }
          : { job_family_id: saveTplFamily, title: saveTplTitle.trim(), level_band: saveTplLevel.trim() || null }),
        change_note: saveTplNote.trim() || null,
      });
      setSaveTplOpen(false);
      router.push(`/rubric-library/templates/${res.data.template_id}`);
    } catch (err: any) {
      const detail = err.response?.data?.detail;
      setSaveTplError(typeof detail === 'string' ? detail : t("Không thể lưu bộ tiêu chí thành template"));
    } finally { setSaveTplBusy(false); }
  };

  const openPositionDialog = async () => {
    if (!position) return;
    setPositionTitle(position.title); setPositionStatus(position.status); setPositionStatusReason('');
    setPositionFamilyId(position.job_family_id || ''); setPositionLevel(position.level || '');
    setPositionPosting(position.posting_content || '');
    setPositionEditError(null); setPositionDialogOpen(true);
    if (!families.length) {
      try { setFamilies((await rubricApi.listFamilies()).data || []); } catch { setFamilies([]); }
    }
  };
  const criteriaByCategory = (category: Criterion['category']) => currentCriteria?.criteria.filter(item => item.category === category) || [];
  const itemWeightTotal = (category: Criterion['category']) => criteriaByCategory(category).reduce((sum, item) => sum + (Number(item.weight_in_group) || 0), 0);
  const itemWeightTotals = {
    MUST_HAVE: itemWeightTotal('MUST_HAVE'),
    NICE_TO_HAVE: itemWeightTotal('NICE_TO_HAVE'),
  };
  const itemWeightsValid = !!currentCriteria && criteriaByCategory('MUST_HAVE').length > 0 &&
    (['MUST_HAVE', 'NICE_TO_HAVE'] as const).every(category => criteriaByCategory(category).length === 0 || Math.abs(itemWeightTotals[category] - 100) < 0.005);
  const criterionShare = (criterion: Criterion) => {
    const total = itemWeightTotal(criterion.category);
    return total > 0 ? ((Number(criterion.weight_in_group) || 0) / total) * 100 : 0;
  };
  const criterionEffectiveWeight = (criterion: Criterion) => {
    if (!currentCriteria) return 0;
    const groupTotal = criterion.category === 'MUST_HAVE' ? Number(currentCriteria.mandatory_weight_total) : Number(currentCriteria.nice_to_have_weight_total);
    return groupTotal * criterionShare(criterion) / 100;
  };
  const draftWeightTotal = (category: Criterion['category']) => criteriaByCategory(category).reduce((sum, item) => sum + (Number(itemWeightDraft[item.criterion_id]) || 0), 0);
  const draftWeightsValid = !!currentCriteria && criteriaByCategory('MUST_HAVE').length > 0 &&
    (['MUST_HAVE', 'NICE_TO_HAVE'] as const).every(category => {
      const group = criteriaByCategory(category);
      return group.length === 0 || (group.every(item => /^\d{1,3}(?:\.\d{0,2})?$/.test(itemWeightDraft[item.criterion_id] || '') && Number(itemWeightDraft[item.criterion_id]) >= 0 && Number(itemWeightDraft[item.criterion_id]) <= 100) && Math.abs(draftWeightTotal(category) - 100) < 0.005);
    });

  // Each pick ADDS to the batch, so HR can collect CVs from several folders.
  // Re-picking the very same file (name, size and timestamp) is ignored.
  const handleFilesSelected = (files: File[]) => {
    const sameFile = (a: File, b: File) => a.name === b.name && a.size === b.size && a.lastModified === b.lastModified;
    const next = [...selectedFiles, ...files.filter(file => !selectedFiles.some(existing => sameFile(existing, file)))];
    setSelectedFiles(next);
    setUploadError(validateIntakeFiles(next).batchError);
  };

  const handleRemoveFile = (index: number) => {
    const next = selectedFiles.filter((_, itemIndex) => itemIndex !== index);
    setSelectedFiles(next);
    setUploadError(validateIntakeFiles(next).batchError);
  };

  const scrollToIntake = useCallback(() => {
    setActiveTab(1);
    window.setTimeout(() => document.getElementById('cv-intake')?.scrollIntoView({ behavior: 'smooth', block: 'start' }), 80);
  }, []);

  const handleUpload = async () => {
    if (!selectedFiles.length || uploadError) return;
    try {
      setUploading(true); setUploadProgress(0); setUploadError(null);
      const res = await applicationsApi.uploadBatch(positionId, selectedFiles, setUploadProgress);
      setOperationStatus({ operation_id: res.data.operation_id, status: 'PENDING', capability: 'CV_PROCESSING' });
      setSelectedFiles([]);
      await updateCounts();
    } catch (err: any) {
      setUploadError(err.response?.data?.detail || t("Tải lên không thành công"));
    } finally { setUploading(false); }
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
    const href = `${action.target.pathname}${action.target.search ? `?${action.target.search}` : ''}`;
    if (action.target.pathname !== `/positions/${positionId}`) {
      router.push(href);
      return;
    }
    const search = new URLSearchParams(action.target.search || '');
    const tabIndex = tabFromSlug(search.get('tab'));
    if (tabIndex != null) setActiveTab(tabIndex);
    if (search.get('intake') === '1') scrollToIntake();
  };

  const handleTabChange = (event: React.SyntheticEvent, newValue: number) => {
    setActiveTab(newValue);
  };

  if (loading) {
    return (
      <Box sx={{ display: 'flex', justifyContent: 'center', mt: 10 }}>
        <CircularProgress color="secondary" />
      </Box>
    );
  }

  if (!position) {
    return <Alert severity="error" action={<Button onClick={() => loadData(true)}>{t("Thử lại")}</Button>}>{t(error || "Không tìm thấy vị trí")}</Alert>;
  }

  return (
    <Box>
      {/* Breadcrumbs */}
      <Breadcrumbs sx={{ mb: 2 }}>
        <MuiLink component={Link} href="/positions" color="inherit" sx={{ display: 'flex', alignItems: 'center' }}>
          <HomeIcon sx={{ mr: 0.5, fontSize: 16 }} />{t("Danh sách vị trí")}</MuiLink>
        <Typography color="text.primary">{position.title}</Typography>
      </Breadcrumbs>

      <PageHeader
        eyebrow={position.position_code || t('Vị trí tuyển dụng')}
        title={position.title}
        actions={isHR ? (
          <Box sx={{ display: 'flex', gap: 1, flexWrap: 'wrap', alignItems: 'center' }}>
            <Button variant="outlined" size="small" startIcon={<EditOutlinedIcon />} onClick={openPositionDialog}>
              {t("Chỉnh sửa vị trí")}
            </Button>
            <ActionOverflowMenu
              label={t('Thao tác khác')}
              items={[
                {
                  label: currentCriteria?.status === 'APPROVED' ? t("Tạo phiên bản tiêu chí mới") : t("Đề xuất tiêu chí AI"),
                  icon: generating ? <CircularProgress size={16} /> : <AutoAwesomeIcon fontSize="small" />,
                  onClick: handleGenerateCriteria,
                  disabled: generating || (!!currentCriteria && !criteriaStale && !['REJECTED', 'APPROVED'].includes(currentCriteria.status)),
                },
                {
                  label: t("Áp dụng từ thư viện"),
                  icon: <LibraryBooksIcon fontSize="small" />,
                  onClick: openTemplateDialog,
                  disabled: hasOpenCriteria,
                },
                {
                  label: t("Lưu thành mẫu"),
                  icon: <BookmarkAddOutlinedIcon fontSize="small" />,
                  onClick: openSaveTemplateDialog,
                  hidden: !approvedCriteria,
                },
                {
                  label: t("Sao chép để chỉnh sửa"),
                  icon: creatingVersion ? <CircularProgress size={16} /> : <ContentCopyIcon fontSize="small" />,
                  onClick: handleCreateNewVersion,
                  disabled: creatingVersion,
                  hidden: !canCreateNewVersion,
                },
                {
                  label: t("Quét Talent Pool"),
                  href: `/positions/${positionId}/talent-pool`,
                  disabled: !approvedCriteria || position.status !== 'OPEN',
                },
              ]}
            />
            <Button
              variant="contained"
              color="secondary"
              size="small"
              startIcon={<UploadFileIcon />}
              onClick={scrollToIntake}
              disabled={!approvedCriteria || position.status !== 'OPEN' || isOperationRunning}
            >
              {t("Tải lên CV")}
            </Button>
          </Box>
        ) : undefined}
      />

      <Box sx={{ display: 'flex', alignItems: 'center', gap: 1.5, mt: -1.5, mb: 2.5, flexWrap: 'wrap' }}>
        <StatusBadge
          type={position.status === 'OPEN' ? 'position-open' : position.status === 'PAUSED' ? 'position-paused' : 'position-closed'}
          label={position.status === 'OPEN' ? t("Đang mở") : position.status === 'PAUSED' ? t("Tạm dừng") : t("Đã đóng")}
        />
        {currentCriteria && <StatusBadge type={currentCriteria.status === 'APPROVED' ? 'criteria-approved' : 'criteria-draft'}
          label={{ DRAFT: t("Bản nháp"), PENDING_HR_REVIEW: t("Chờ HR"), PENDING_HM_APPROVAL: t("Chờ HM"), APPROVED: t("Đã duyệt"), REJECTED: t("Đã từ chối") }[currentCriteria.status]} />}
      </Box>

      {isHR && <PositionOwnerCard position={position} myId={myId} isGlobal={isGlobalHr} onChanged={() => loadData()} />}

      {isHR && (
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

      {/* Processing status — shared operation progress */}
      {operationStatus && operationStatus.status !== 'COMPLETED' && operationStatus.status !== 'FAILED' && (
        <OperationProgressPanel operation={operationStatus} processingCount={appCounts?.processing} />
      )}

      {/* Background CV processing (no single operation, worker still parsing files) */}
      {!isOperationRunning && (appCounts?.processing || 0) > 0 && (
        <Card sx={{ mb: 3, borderLeft: '4px solid #B54708' }}>
          <CardContent>
            <Box sx={{ display: 'flex', alignItems: 'center' }}>
              <CircularProgress size={18} sx={{ mr: 2 }} />
              <Typography variant="body2" fontWeight={500} color="#B54708">{t("                Có")} {appCounts?.processing} {t("hồ sơ CV đang được bóc tách văn bản... Trang sẽ tự làm mới.")}</Typography>
            </Box>
          </CardContent>
        </Card>
      )}

      {operationStatus?.status === 'COMPLETED' && (
        <Alert severity={operationStatus.progress?.failed ? 'warning' : 'success'} sx={{ mb: 3 }} onClose={() => setOperationStatus(null)}
          action={isHR ? <Button component={Link} href={`/positions/${positionId}/applicants`} color="inherit">{t("Xem xếp hạng")}</Button> : undefined}>
          {operationStatus.progress?.total && !operationStatus.progress?.processed
            ? t("Không có tệp nào được xử lý thành công.") : t("Đã hoàn tất xử lý và cập nhật kết quả.")}
          {operationStatus.progress?.failed ? t(" Có {0} tệp cần kiểm tra.", operationStatus.progress.failed) : ''}
          {(operationStatus.progress?.invalid_files || []).map((file: any, index: number) => (
            <Typography key={`${file.original_filename}-${index}`} variant="caption" display="block">{file.original_filename}: {t("Tệp không hợp lệ hoặc vượt giới hạn.")}</Typography>
          ))}
        </Alert>
      )}

      {/* Processing failed notice */}
      {operationStatus && operationStatus.status === 'FAILED' && (
        <Alert severity="error" sx={{ mb: 3 }} onClose={() => setOperationStatus(null)}>{t("          Xử lý thất bại:")} {operationStatus.error_message ? localizeServerMessage(operationStatus.error_message, locale) : t("Lỗi không xác định")}
        </Alert>
      )}

      {/* Tabs */}
      <Box sx={{ borderBottom: 1, borderColor: 'divider' }}>
        <Tabs value={activeTab} onChange={handleTabChange} variant="scrollable" scrollButtons="auto" aria-label={t("Thông tin vị trí")}>
          <Tab label={t("Tiêu chí đánh giá")} />
          <Tab label={t("Danh sách ứng viên")} />
          <Tab label={t("Shortlist đã chia sẻ")} />
          <Tab label={t("Mô tả công việc (JD)")} />
          <Tab label={t("Lịch sử trạng thái")} />
        </Tabs>
      </Box>

      {/* Tab 1: Criteria & Approval */}
      <TabPanel value={activeTab} index={0}>
        {criteriaStale && <Alert severity="warning" sx={{ mb: 2 }}>{t("JD đã thay đổi. Cần tạo và duyệt bộ tiêu chí cho phiên bản mới trước khi tải hoặc đánh giá CV.")}</Alert>}
        {approvedWithoutHm && (
          <Alert severity="warning" sx={{ mb: 2 }}>
            <Typography variant="body2" fontWeight={600}>
              {approvedWithoutHm.reviewer_role === 'HR_RECRUITER'
                ? t("HR tự duyệt — chưa có ý kiến của Hiring Manager")
                : t("Duyệt trực tiếp — chưa có ý kiến của Hiring Manager")}
            </Typography>
            <Typography variant="body2">
              {approvedWithoutHm.reviewer_role === 'HR_RECRUITER'
                ? t("{0} đã xác nhận tự chịu trách nhiệm về bộ tiêu chí này ({1}).", approvedWithoutHm.reviewer_name || t("HR phụ trách"), new Date(approvedWithoutHm.decided_at).toLocaleString(dateLocale))
                : t("{0} đã duyệt trực tiếp bộ tiêu chí này ({1}).", approvedWithoutHm.reviewer_name || t("Người duyệt"), new Date(approvedWithoutHm.decided_at).toLocaleString(dateLocale))}
              {isHM && <> {t("Bạn vẫn xem được toàn bộ tiêu chí; nếu thấy chưa phù hợp, hãy trao đổi với HR để tạo phiên bản mới.")}</>}
            </Typography>
          </Alert>
        )}
        {isHM && isSameApprover && currentCriteria?.status === 'PENDING_HM_APPROVAL' && <Alert severity="warning" sx={{ mb: 2 }}>{t("Hai bước duyệt phải do hai tài khoản khác nhau thực hiện. Vui lòng nhờ Hiring Manager khác được phân công duyệt.")}</Alert>}
        {currentCriteria && currentCriteria.status !== 'APPROVED' && (
          <Alert severity="info" sx={{ mb: 2 }}>
            {currentCriteria.origin === 'AI_DRAFT' ? t("AI đề xuất — chưa được phê duyệt.")
              : currentCriteria.origin === 'TEMPLATE_CLONE' ? t("Áp dụng từ thư viện rubric — chưa được phê duyệt.")
              : t("HR tạo — chưa được phê duyệt.")}{' '}
            {t("Phiên bản")} {currentCriteria.version_number}. {t("Chỉ dùng để đánh giá sau khi HR và Hiring Manager duyệt.")}
          </Alert>
        )}
        {fairnessIssues.length > 0 && (
          <Alert severity="error" sx={{ mb: 2 }}>
            <Typography variant="body2" fontWeight={600}>{t("Có tiêu chí dựa trên thông tin cá nhân không liên quan đến công việc. Cần sửa hoặc xóa trước khi duyệt.")}</Typography>
            {fairnessIssues.map((warning, index) => (
              <Typography key={`${warning.criterion_id}-${index}`} variant="body2">
                • {warning.name}: {warning.attributes.map(code => t(FAIRNESS_ATTRIBUTE_LABELS[code] || code)).join(', ')}
              </Typography>
            ))}
          </Alert>
        )}
        {!currentCriteria ? (
          <Card>
            <CardContent sx={{ textAlign: 'center', py: 8 }}>
              <WarningIcon sx={{ fontSize: 64, color: '#B54708', mb: 2 }} />
              <Typography variant="h4" sx={{ fontSize: 18, mb: 1 }}>{t("Chưa có bộ tiêu chí nào")}</Typography>
              <Typography variant="body2" color="text.secondary" sx={{ mb: 3 }}>{t("Nhấn nút “Đề xuất tiêu chí AI” để AI tự động phân tích JD và tạo bộ tiêu chí nháp")}</Typography>
              <Button
                variant="contained"
                color="secondary"
                startIcon={<AutoAwesomeIcon />}
                onClick={handleGenerateCriteria}
                disabled={generating || !isHR}
              >{t("Tạo đề xuất tiêu chí ngay")}</Button>
              {isHR && <Button variant="outlined" startIcon={<LibraryBooksIcon />} onClick={openTemplateDialog} sx={{ ml: 1 }}>{t("Áp dụng từ thư viện")}</Button>}
            </CardContent>
          </Card>
        ) : (
          <Grid container spacing={3}>
            <Grid item xs={12}>
              <Card variant="outlined"><CardContent sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: 1 }}>
                <Box>
                  <Typography variant="subtitle1" fontWeight={700}>{t("Trọng số nhóm tiêu chí")}</Typography>
                  <Typography variant="body2" color="text.secondary">{t("                    Bắt buộc")} {currentCriteria.mandatory_weight_total}{t("% · Ưu tiên ")}{currentCriteria.nice_to_have_weight_total}%
                  </Typography>
                </Box>
                <Box sx={{ display: 'flex', gap: 1, flexWrap: 'wrap' }}>
                  {canEditCriteria && <Button startIcon={<TuneIcon />} onClick={openItemWeights}>{t("Điều chỉnh trọng số tiêu chí")}</Button>}
                  {canEditCriteria &&
                    <Button startIcon={<EditOutlinedIcon />} onClick={() => { setMandatoryWeight(String(currentCriteria.mandatory_weight_total)); setWeightError(null); setWeightDialogOpen(true); }}>{t("Điều chỉnh trọng số nhóm")}</Button>}
                </Box>
              </CardContent></Card>
              {!itemWeightsValid && <Alert severity="warning" sx={{ mt: 2 }}>{t("Tổng trọng số trong mỗi nhóm tiêu chí phải bằng 100% trước khi HR duyệt. Hãy dùng Điều chỉnh trọng số tiêu chí để chia đều hoặc chuẩn hóa theo tỉ lệ hiện tại.")}</Alert>}
            </Grid>
            {/* Mandatory Criteria */}
            <Grid item xs={12} md={6}>
              <Card>
                <CardContent>
                  <Box sx={{ display: 'flex', alignItems: 'center', mb: 2 }}>
                    <Chip
                      label={t("BẮT BUỘC")}
                      size="small"
                      sx={{
                        backgroundColor: '#FDF2F2',
                        color: '#941616',
                        fontWeight: 700,
                        fontSize: 11,
                        mr: 2,
                      }}
                    />
                    <Typography variant="h4" sx={{ fontSize: 16, fontWeight: 600 }}>{t("                      Tiêu chí bắt buộc (")}{currentCriteria.mandatory_weight_total}{t("% tổng điểm)")}</Typography>
                  </Box>
                  <Divider sx={{ mb: 2 }} />
                  <List disablePadding>
                    {currentCriteria.criteria
                      .filter(c => c.category === 'MUST_HAVE')
                      .map((crit, idx) => (
                        <ListItem key={crit.criterion_id} sx={{ px: 0, py: 1, flexDirection: 'column', alignItems: 'flex-start' }}>
                          <Box sx={{ width: '100%', display: 'flex', justifyContent: 'space-between' }}>
                            <Typography variant="body2" fontWeight={600}>
                              {idx + 1}. {crit.name}
                              {flaggedIds.has(crit.criterion_id) && <Chip label={t("Cần xem lại")} size="small" color="error" sx={{ ml: 1, height: 20, fontSize: 11 }} />}
                            </Typography>
                            <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5, flexShrink: 0 }}>
                              <Chip label={`${formatPercent(criterionShare(crit))}% ${t("trong nhóm")} · ${formatPercent(criterionEffectiveWeight(crit))}% ${t("tổng")}`} size="small" sx={{ height: 20, fontSize: 11, backgroundColor: '#F3EEEE' }} />
                              {canEditCriteria && (<>
                                <Button size="small" startIcon={<EditOutlinedIcon />} onClick={() => { setCriterionError(null); setEditingCriterion({ ...crit, requirement_spec: crit.requirement_spec || { kind: 'SKILL', terms: crit.expected_evidence_keywords || [], required_languages: [] } }); }}>{t("Sửa")}</Button>
                                <Button size="small" color="error" startIcon={<DeleteOutlineIcon />} onClick={() => setDeletingCriterion(crit)}>{t("Xóa")}</Button>
                              </>)}
                            </Box>
                          </Box>
                          <Typography variant="body2" color="text.secondary" sx={{ mt: 0.5 }}>
                            {crit.description}
                          </Typography>
                          <Typography variant="caption" color="text.secondary">
                            {t("Đặc tả yêu cầu:")} {requirementSpecSummary(crit, t)}
                          </Typography>
                        </ListItem>
                      ))}
                  </List>
                  <Divider sx={{ my: 2 }} />
                  <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 1 }}>
                    <Typography variant="body2" color={Math.abs(itemWeightTotals.MUST_HAVE - 100) < 0.005 ? 'text.secondary' : 'error'}>{t("Tổng trong nhóm:")} {formatPercent(itemWeightTotals.MUST_HAVE)}% / 100%</Typography>
                    {canEditCriteria && <Button size="small" startIcon={<AddIcon />} onClick={() => startAddCriterion('MUST_HAVE')}>{t("Thêm tiêu chí")}</Button>}
                  </Box>
                </CardContent>
              </Card>
            </Grid>

            {/* Nice to have Criteria */}
            <Grid item xs={12} md={6}>
              <Card>
                <CardContent>
                  <Box sx={{ display: 'flex', alignItems: 'center', mb: 2 }}>
                    <Chip
                      label={t("ƯU TIÊN")}
                      size="small"
                      sx={{
                        backgroundColor: '#E8F1FC',
                        color: '#0A2B57',
                        fontWeight: 700,
                        fontSize: 11,
                        mr: 2,
                      }}
                    />
                    <Typography variant="h4" sx={{ fontSize: 16, fontWeight: 600 }}>{t("                      Tiêu chí ưu tiên (")}{currentCriteria.nice_to_have_weight_total}{t("% tổng điểm)")}</Typography>
                  </Box>
                  <Divider sx={{ mb: 2 }} />
                  <List disablePadding>
                    {currentCriteria.criteria
                      .filter(c => c.category === 'NICE_TO_HAVE')
                      .map((crit, idx) => (
                        <ListItem key={crit.criterion_id} sx={{ px: 0, py: 1, flexDirection: 'column', alignItems: 'flex-start' }}>
                          <Box sx={{ width: '100%', display: 'flex', justifyContent: 'space-between' }}>
                            <Typography variant="body2" fontWeight={600}>
                              {idx + 1}. {crit.name}
                              {flaggedIds.has(crit.criterion_id) && <Chip label={t("Cần xem lại")} size="small" color="error" sx={{ ml: 1, height: 20, fontSize: 11 }} />}
                            </Typography>
                            <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5, flexShrink: 0 }}>
                              <Chip label={`${formatPercent(criterionShare(crit))}% ${t("trong nhóm")} · ${formatPercent(criterionEffectiveWeight(crit))}% ${t("tổng")}`} size="small" sx={{ height: 20, fontSize: 11, backgroundColor: '#F3EEEE' }} />
                              {canEditCriteria && (<>
                                <Button size="small" startIcon={<EditOutlinedIcon />} onClick={() => { setCriterionError(null); setEditingCriterion({ ...crit, requirement_spec: crit.requirement_spec || { kind: 'SKILL', terms: crit.expected_evidence_keywords || [], required_languages: [] } }); }}>{t("Sửa")}</Button>
                                <Button size="small" color="error" startIcon={<DeleteOutlineIcon />} onClick={() => setDeletingCriterion(crit)}>{t("Xóa")}</Button>
                              </>)}
                            </Box>
                          </Box>
                          <Typography variant="body2" color="text.secondary" sx={{ mt: 0.5 }}>
                            {crit.description}
                          </Typography>
                          <Typography variant="caption" color="text.secondary">
                            {t("Đặc tả yêu cầu:")} {requirementSpecSummary(crit, t)}
                          </Typography>
                        </ListItem>
                      ))}
                  </List>
                  <Divider sx={{ my: 2 }} />
                  <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 1 }}>
                    <Typography variant="body2" color={criteriaByCategory('NICE_TO_HAVE').length === 0 || Math.abs(itemWeightTotals.NICE_TO_HAVE - 100) < 0.005 ? 'text.secondary' : 'error'}>{t("Tổng trong nhóm:")} {formatPercent(itemWeightTotals.NICE_TO_HAVE)}% / 100%</Typography>
                    {canEditCriteria && <Button size="small" startIcon={<AddIcon />} onClick={() => startAddCriterion('NICE_TO_HAVE')}>{t("Thêm tiêu chí")}</Button>}
                  </Box>
                </CardContent>
              </Card>
            </Grid>

            {approvalHistory.length > 0 && (
              <Grid item xs={12}>
                <Card variant="outlined"><CardContent>
                  <Typography variant="h4" sx={{ mb: 1.5 }}>{t("Lịch sử duyệt tiêu chí")}</Typography>
                  {approvalHistory.map(event => (
                    <Box key={event.event_id} sx={{ py: 1, borderTop: '1px solid #EDF1F5' }}>
                      <Typography variant="body2" fontWeight={600}>
                        {event.reviewer_name || t("Người duyệt")} · {event.reviewer_role === 'HIRING_MANAGER' ? 'Hiring Manager' : event.reviewer_role === 'ADMIN' ? 'Admin' : event.reviewer_role === 'HR_LEAD' ? 'HR Lead' : 'HR'} ·{' '}
                        {{ APPROVE: t("Đã duyệt"), DIRECT_APPROVE: t("Duyệt trực tiếp"), REQUEST_CHANGES: t("Yêu cầu chỉnh sửa"), REJECT: t("Từ chối") }[event.decision as 'APPROVE' | 'DIRECT_APPROVE' | 'REQUEST_CHANGES' | 'REJECT']}
                      </Typography>
                      <Typography variant="caption">{new Date(event.decided_at).toLocaleString(dateLocale)}</Typography>
                      {event.comment && <Typography variant="body2" color="text.secondary" sx={{ whiteSpace: 'pre-wrap', mt: 0.5 }}>{event.comment}</Typography>}
                    </Box>
                  ))}
                </CardContent></Card>
              </Grid>
            )}

            {/* Approval Actions — role-aware */}
            {currentCriteria.status !== 'APPROVED' && (
              <Grid item xs={12}>
                <Card sx={{ backgroundColor: '#FFFAEB', border: '1px solid #FEF0C7' }}>
                  <CardContent>
                    <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', flexWrap: 'wrap', gap: 2 }}>
                      <Box sx={{ display: 'flex', alignItems: 'flex-start', flex: 1, minWidth: 280 }}>
                        <WarningIcon sx={{ color: '#B54708', mr: 2, mt: 0.3 }} />
                        <Box>
                          <Typography variant="body1" fontWeight={600} color="#B54708">
                            {currentCriteria.status === 'DRAFT' && t("Chờ HR Recruiter rà soát tiêu chí")}
                            {currentCriteria.status === 'PENDING_HR_REVIEW' && t("Chờ HR Recruiter xác nhận quy trình")}
                            {currentCriteria.status === 'PENDING_HM_APPROVAL' && t("Chờ Hiring Manager duyệt chuyên môn")}
                            {currentCriteria.status === 'REJECTED' && t("Bộ tiêu chí đã bị từ chối")}
                          </Typography>
                          <Typography variant="body2" color="text.secondary" sx={{ mt: 0.5 }}>
                            {currentCriteria.status === 'PENDING_HM_APPROVAL'
                              ? t("Sau khi HM duyệt, bộ tiêu chí sẽ được khóa và dùng để đánh giá ứng viên.")
                              : t("Sau khi HR duyệt, hệ thống sẽ chuyển sang bước phê duyệt của Hiring Manager.")}
                          </Typography>
                          <Typography variant="caption" color="text.disabled" sx={{ mt: 0.5, display: 'block' }}>{t("                            Vai trò của bạn:")} {[
                              mySystemRoles.has('ADMIN') && 'Admin',
                              (mySystemRoles.has('HR_LEAD') || myPositionRoles.has('HR_LEAD')) && 'HR Lead',
                              myPositionRoles.has('HR_RECRUITER') && 'HR Recruiter',
                              isHM && 'Hiring Manager',
                              !isHR && !isHM && !canDirectApprove && (me?.system_roles?.length ? me.system_roles.join(', ') : t("Chưa gán vai trò")),
                            ].filter(Boolean).join(' · ')}</Typography>
                          {canDirectApprove && (
                            <Typography variant="caption" color="text.secondary" sx={{ mt: 0.5, display: 'block' }}>
                              {t("Admin hoặc HR Lead có thể duyệt trực tiếp, không cần chờ Hiring Manager; luồng HR → HM vẫn giữ nguyên.")}
                            </Typography>
                          )}
                          {canHrSelfApprove && (
                            <Typography variant="caption" color="#B54708" sx={{ mt: 0.5, display: 'block' }}>
                              {t("Bạn có thể tự duyệt mà không chờ Hiring Manager, nhưng phải xác nhận tự chịu trách nhiệm về bộ tiêu chí.")}
                            </Typography>
                          )}
                        </Box>
                      </Box>
                      <Box sx={{ display: 'flex', gap: 1, flexWrap: 'wrap' }}>
                        {currentCriteria.status === 'REJECTED' ? (
                          <Button variant="contained" color="secondary" onClick={handleGenerateCriteria} disabled={generating || !isHR}>{t("Tạo lại đề xuất tiêu chí")}</Button>
                        ) : (currentCriteria.status === 'DRAFT' || currentCriteria.status === 'PENDING_HR_REVIEW') ? (
                          <>
                            {isHR && (
                              <>
                                <Button
                                  variant="outlined"
                                  color="error"
                                  onClick={() => { setApprovalComment(''); setApprovalAction('REJECT'); }}
                                  disabled={approving}
                                >{t("Từ chối")}</Button>
                                <Button
                                  variant="contained"
                                  color="secondary"
                                  startIcon={<CheckCircleIcon />}
                                  onClick={() => handleApprove('APPROVE')}
                                  disabled={approving || criteriaStale || !itemWeightsValid || fairnessIssues.length > 0}
                                >{t("HR duyệt & gửi HM")}</Button>
                                {canDirectApprove && (
                                  <Button
                                    variant="contained"
                                    color="warning"
                                    startIcon={<AdminPanelSettingsIcon />}
                                    onClick={() => handleApprove('DIRECT_APPROVE')}
                                    disabled={approving || criteriaStale || !itemWeightsValid || fairnessIssues.length > 0}
                                  >{t("Admin/HR Lead duyệt trực tiếp")}</Button>
                                )}
                                {canHrSelfApprove && (
                                  <Button
                                    variant="outlined"
                                    color="warning"
                                    startIcon={<WarningIcon />}
                                    onClick={openSelfApprove}
                                    disabled={approving || criteriaStale || !itemWeightsValid || fairnessIssues.length > 0}
                                  >{t("Tự duyệt, không chờ HM")}</Button>
                                )}
                              </>
                            )}
                            {!isHR && (
                              <Typography variant="caption" color="text.secondary" sx={{ alignSelf: 'center' }}>{t("Chờ HR Recruiter rà soát")}</Typography>
                            )}
                          </>
                        ) : currentCriteria.status === 'PENDING_HM_APPROVAL' ? (
                          <>
                            {isHM && (
                              <Button
                                variant="outlined"
                                onClick={() => { setApprovalComment(''); setApprovalAction('REQUEST_CHANGES'); }}
                                disabled={approving}
                                sx={{ borderColor: '#B54708', color: '#B54708' }}
                              >{t("Yêu cầu chỉnh sửa")}</Button>
                            )}
                            {isHM && (
                              <Button
                                variant="contained"
                                color="secondary"
                                startIcon={<CheckCircleIcon />}
                                onClick={() => handleApprove('APPROVE')}
                                  disabled={approving || criteriaStale || isSameApprover || !itemWeightsValid || fairnessIssues.length > 0}
                              >{t("HM duyệt chuyên môn")}</Button>
                            )}
                            {canDirectApprove && (
                              <Button
                                variant="contained"
                                color="warning"
                                startIcon={<AdminPanelSettingsIcon />}
                                onClick={() => handleApprove('DIRECT_APPROVE')}
                                disabled={approving || criteriaStale || !itemWeightsValid || fairnessIssues.length > 0}
                              >{t("Admin/HR Lead duyệt trực tiếp")}</Button>
                            )}
                            {canHrSelfApprove && (
                              <Button
                                variant="outlined"
                                color="warning"
                                startIcon={<WarningIcon />}
                                onClick={openSelfApprove}
                                disabled={approving || criteriaStale || !itemWeightsValid || fairnessIssues.length > 0}
                              >{t("Tự duyệt, không chờ HM")}</Button>
                            )}
                            {!isHM && !canDirectApprove && !canHrSelfApprove && (
                              <Typography variant="caption" color="text.secondary" sx={{ alignSelf: 'center' }}>{t("Chờ Hiring Manager duyệt")}</Typography>
                            )}
                          </>
                        ) : null}
                      </Box>
                    </Box>
                  </CardContent>
                </Card>
              </Grid>
            )}
          </Grid>
        )}
      </TabPanel>

      {/* Tab 2: Applications — link to dedicated ranking page + stats */}
      <TabPanel value={activeTab} index={1}>
        {isHR && (
          <CVIntakePanel
            files={selectedFiles}
            onFiles={handleFilesSelected}
            onRemove={handleRemoveFile}
            onUpload={handleUpload}
            uploading={uploading}
            uploadProgress={uploadProgress}
            disabled={!approvedCriteria || position.status !== 'OPEN' || isOperationRunning}
            error={uploadError}
          />
        )}
        {isHR ? <Grid container spacing={3}>
          <Grid item xs={12} sm={6} md={3}>
            <Card>
              <CardContent>
                <Typography variant="caption" color="text.secondary">{t("Tổng hồ sơ")}</Typography>
                <Typography variant="h4" sx={{ fontSize: 24, fontWeight: 'bold', color: '#0A2B57' }}>{appCounts?.total ?? '—'}</Typography>
              </CardContent>
            </Card>
          </Grid>
          <Grid item xs={12} sm={6} md={3}>
            <Card sx={{ border: (appCounts?.processing || 0) > 0 ? '1px solid #B54708' : undefined }}>
              <CardContent>
                <Typography variant="caption" color="text.secondary">{t("Đang xử lý CV")}</Typography>
                <Typography variant="h4" sx={{ fontSize: 24, fontWeight: 'bold', color: (appCounts?.processing || 0) > 0 ? '#B54708' : '#667085' }}>{appCounts?.processing ?? '—'}</Typography>
              </CardContent>
            </Card>
          </Grid>
          <Grid item xs={12} sm={6} md={3}>
            <Card sx={{ border: (appCounts?.needs_review || 0) > 0 ? '1px solid #FECDCA' : undefined }}>
              <CardContent>
                <Typography variant="caption" color="text.secondary">{t("Cần HR xem lại")}</Typography>
                <Typography variant="h4" sx={{ fontSize: 24, fontWeight: 'bold', color: (appCounts?.needs_review || 0) > 0 ? '#C72127' : '#667085' }}>{appCounts?.needs_review ?? '—'}</Typography>
              </CardContent>
            </Card>
          </Grid>
          <Grid item xs={12} sm={6} md={3}>
            <Card>
              <CardContent>
                <Typography variant="caption" color="text.secondary">{t("Đã shortlist")}</Typography>
                <Typography variant="h4" sx={{ fontSize: 24, fontWeight: 'bold', color: '#067647' }}>{appCounts?.shortlisted ?? '—'}</Typography>
              </CardContent>
            </Card>
          </Grid>
          <Grid item xs={12}>
            <Card>
              <CardContent sx={{ textAlign: 'center', py: 6 }}>
                <Typography variant="body1" color="text.secondary" sx={{ mb: 2 }}>{t("Xem bảng xếp hạng, đối chiếu bằng chứng, đánh dấu shortlist và chia sẻ cho Hiring Manager tại trang chuyên dụng.")}</Typography>
                <Box sx={{ display: 'flex', gap: 2, justifyContent: 'center', flexWrap: 'wrap' }}>
                  <Button
                    variant="outlined"
                    startIcon={<UploadFileIcon />}
                    onClick={scrollToIntake}
                    disabled={!approvedCriteria || !isHR || position.status !== 'OPEN' || isOperationRunning}
                    sx={{ borderColor: '#0A2B57', color: '#0A2B57' }}
                  >{t("Tải lên CV ứng viên")}</Button>
                  {isHR ? <Button component={Link} href={`/positions/${positionId}/applicants`} variant="contained" color="secondary">{t("Mở trang xếp hạng & đánh giá")}</Button> : <Button component={Link} href="/shortlist" variant="contained" color="secondary">{t("Xem shortlist được chia sẻ")}</Button>}
                </Box>
              </CardContent>
            </Card>
          </Grid>
        </Grid> : <Card><CardContent sx={{ textAlign: 'center', py: 6 }}>
          <Typography variant="body1" color="text.secondary" sx={{ mb: 2 }}>{t("Bạn chỉ xem được hồ sơ đã được HR chia sẻ qua shortlist.")}</Typography>
          <Button component={Link} href="/shortlist" variant="contained" color="secondary">{t("Xem shortlist được chia sẻ")}</Button>
        </CardContent></Card>}
      </TabPanel>

      {/* Tab 3: Shortlist — link to shortlist inbox */}
      <TabPanel value={activeTab} index={2}>
        <Card>
          <CardContent sx={{ textAlign: 'center', py: 8 }}>
            <Typography variant="body1" color="text.secondary" sx={{ mb: 2 }}>{t("Xem tất cả shortlist đã chia sẻ, trạng thái phản hồi của Hiring Manager tại trang Shortlist.")}</Typography>
            <Button component={Link} href="/shortlist" variant="contained" color="secondary">{t("Đi đến trang Shortlist")}</Button>
          </CardContent>
        </Card>
      </TabPanel>

      <TabPanel value={activeTab} index={3}>
        <Card variant="outlined"><CardContent>
          <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 2, flexWrap: 'wrap', mb: 2 }}>
            <Typography variant="h4">{t("Mô tả công việc")}</Typography>
            {isHR && <Button variant="outlined" startIcon={<EditOutlinedIcon />} disabled={!latestJd || isOperationRunning}
              onClick={openJdDialog}>{t("Tạo phiên bản JD mới")}</Button>}
          </Box>
          {isHR && <JdFlagBanner position={position} myId={myId} isGlobal={isGlobalHr} onEditJd={openJdDialog} onChanged={() => loadData()} />}
          {jdVersions.length > 0 ? <>
            <FormControl size="small" sx={{ minWidth: 180, mb: 2 }}><InputLabel id="jd-version-label">{t("Phiên bản JD")}</InputLabel>
              <Select labelId="jd-version-label" label={t("Phiên bản JD")} value={selectedJd?.jd_version_id || ''} onChange={e => setSelectedJdId(e.target.value)}>
                {jdVersions.map(jd => <MenuItem key={jd.jd_version_id} value={jd.jd_version_id}>{t("Phiên bản ")}{jd.version_number}{jd.jd_version_id === latestJd?.jd_version_id ? t(" · mới nhất") : ''}
                  {position.jd_flag === 'EDITED_BY_LEAD' && jd.version_number === position.jd_flag_version_number ? ` · ${t("HR Lead sửa")}` : ''}</MenuItem>)}
              </Select></FormControl>
            <Typography variant="body2" sx={{ whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' }}>{selectedJd?.content_text}</Typography>
          </> : <Typography color="text.secondary">{t("Chưa có mô tả công việc.")}</Typography>}
        </CardContent></Card>
      </TabPanel>

      <TabPanel value={activeTab} index={4}>
        <Card variant="outlined"><CardContent>
          <Typography variant="h4" sx={{ mb: 1.5 }}>{t("Lịch sử trạng thái vị trí")}</Typography>
          {statusEvents.length === 0 ? (
            <Typography color="text.secondary">{t("Vị trí chưa thay đổi trạng thái kể từ khi tạo.")}</Typography>
          ) : statusEvents.map(event => {
            const label = (s?: string | null) => s === 'OPEN' ? t("Đang mở") : s === 'PAUSED' ? t("Tạm dừng") : s === 'CLOSED' ? t("Đã đóng") : '—';
            return (
              <Box key={event.event_id} sx={{ py: 1, borderTop: '1px solid #EDF1F5' }}>
                <Typography variant="body2" fontWeight={600}>
                  {label(event.previous_status)} → {label(event.new_status)} · {event.changed_by_name || t("Người thay đổi")}
                </Typography>
                <Typography variant="caption">{new Date(event.changed_at).toLocaleString(dateLocale)}</Typography>
                {event.reason && <Typography variant="body2" color="text.secondary" sx={{ whiteSpace: 'pre-wrap', mt: 0.5 }}>{event.reason}</Typography>}
              </Box>
            );
          })}
        </CardContent></Card>
      </TabPanel>

      <Dialog open={templateDialogOpen} onClose={() => !applyingTemplate && setTemplateDialogOpen(false)} maxWidth="md" fullWidth>
        <DialogTitle>{t("Áp dụng template từ thư viện rubric")}</DialogTitle>
        <DialogContent>
          {templateError && <Alert severity="error" sx={{ mb: 2 }}>{t(templateError)}</Alert>}
          {hasOpenCriteria && <Alert severity="warning" sx={{ mb: 2 }}>{t("Vị trí đang có bộ tiêu chí chưa hoàn tất duyệt. Vui lòng xử lý bản đó trước khi áp dụng template.")}</Alert>}
          <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>{t("Template sẽ được sao chép thành bộ tiêu chí nháp cho vị trí này. Bạn vẫn có thể chỉnh sửa, và bộ tiêu chí vẫn phải được HR và Hiring Manager duyệt trước khi dùng để đánh giá.")}</Typography>
          {templatesLoading ? <Box sx={{ display: 'flex', justifyContent: 'center', py: 4 }}><CircularProgress size={28} /></Box>
            : templateMatches.length === 0 ? <Alert severity="info">{t("Chưa có template nào được xuất bản trong thư viện.")}</Alert>
            : (
              <Box sx={{ display: 'grid', gap: 1 }}>
                {templateMatches.map(match => (
                  <Card key={match.template_version_id} variant="outlined"
                    sx={{ cursor: 'pointer', borderColor: match.template_version_id === selectedTemplateId ? '#941616' : undefined, borderWidth: match.template_version_id === selectedTemplateId ? 2 : 1 }}
                    onClick={() => setSelectedTemplateId(match.template_version_id)}>
                    <CardContent sx={{ py: 1.5, '&:last-child': { pb: 1.5 } }}>
                      <Box sx={{ display: 'flex', justifyContent: 'space-between', gap: 1, flexWrap: 'wrap' }}>
                        <Box>
                          <Typography variant="body1" fontWeight={600}>{match.title} · {t("Phiên bản ")}{match.version_number}</Typography>
                          <Typography variant="caption" color="text.secondary">{match.job_family_name}{match.level_band ? ` · ${match.level_band}` : ''}</Typography>
                        </Box>
                        <Box sx={{ display: 'flex', gap: 0.5, flexWrap: 'wrap', alignItems: 'center' }}>
                          {match.family_match && <Chip size="small" color="success" label={t("Cùng nhóm ngành")} />}
                          {match.level_match && <Chip size="small" color="success" label={t("Cùng cấp bậc")} />}
                        </Box>
                      </Box>
                      <Typography variant="body2" sx={{ mt: 0.5 }}>
                        {t("{0} tiêu chí bắt buộc · {1} tiêu chí ưu tiên", match.must_have_count, match.nice_to_have_count)} · {t("Bắt buộc")} {match.mandatory_weight_total}% / {t("Ưu tiên")} {match.nice_to_have_weight_total}%
                      </Typography>
                    </CardContent>
                  </Card>
                ))}
              </Box>
            )}
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setTemplateDialogOpen(false)} disabled={applyingTemplate}>{t("Hủy")}</Button>
          <Button variant="contained" color="secondary" onClick={applyTemplate}
            disabled={!selectedTemplate || applyingTemplate || hasOpenCriteria}>{applyingTemplate ? t("Đang áp dụng…") : t("Áp dụng template")}</Button>
        </DialogActions>
      </Dialog>

      <Dialog open={saveTplOpen} onClose={() => !saveTplBusy && setSaveTplOpen(false)} maxWidth="sm" fullWidth>
        <DialogTitle>{t("Lưu bộ tiêu chí thành mẫu")}</DialogTitle>
        <DialogContent>
          {saveTplError && <Alert severity="error" sx={{ mb: 2 }}>{t(saveTplError)}</Alert>}
          <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
            {t("Bộ tiêu chí đã duyệt (phiên bản {0}, {1} tiêu chí) được lưu thành bản nháp trong thư viện rubric. HR Lead xem lại và xuất bản trước khi vị trí khác dùng được.",
              approvedCriteria?.version_number ?? '', approvedCriteria?.criteria?.length ?? 0)}
          </Typography>
          <Box sx={{ display: 'grid', gap: 2 }}>
            <TextField select fullWidth label={t("Lưu vào")} value={saveTplTarget} onChange={e => setSaveTplTarget(e.target.value)}
              SelectProps={{ displayEmpty: true }} InputLabelProps={{ shrink: true }}
              helperText={saveTplTarget ? t("Tạo phiên bản nháp mới của template này.") : t("Tạo một template mới trong thư viện.")}>
              <MenuItem value="">{t("Template mới")}</MenuItem>
              {saveTplTemplates.map(tpl => (
                <MenuItem key={tpl.template_id} value={tpl.template_id}>
                  {tpl.title}{tpl.level_band ? ` · ${tpl.level_band}` : ''}{tpl.job_family_name ? ` (${tpl.job_family_name})` : ''}
                </MenuItem>
              ))}
            </TextField>
            {!saveTplTarget && <>
              <TextField fullWidth required label={t("Tên template")} value={saveTplTitle} onChange={e => setSaveTplTitle(e.target.value)}
                inputProps={{ maxLength: 200 }} />
              <TextField select fullWidth required label={t("Nhóm ngành")} value={saveTplFamily} onChange={e => setSaveTplFamily(e.target.value)}>
                {families.map(f => <MenuItem key={f.job_family_id} value={f.job_family_id}>{f.name}</MenuItem>)}
              </TextField>
              <TextField fullWidth label={t("Cấp bậc")} value={saveTplLevel} onChange={e => setSaveTplLevel(e.target.value)}
                inputProps={{ maxLength: 100 }} />
            </>}
            <TextField fullWidth multiline minRows={2} label={t("Ghi chú (không bắt buộc)")} value={saveTplNote}
              onChange={e => setSaveTplNote(e.target.value)} inputProps={{ maxLength: 2000 }} />
          </Box>
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setSaveTplOpen(false)} disabled={saveTplBusy}>{t("Hủy")}</Button>
          <Button variant="contained" color="secondary" onClick={saveAsTemplate}
            disabled={saveTplBusy || (!saveTplTarget && (!saveTplTitle.trim() || !saveTplFamily))}>
            {saveTplBusy ? t("Đang lưu…") : t("Lưu thành mẫu")}
          </Button>
        </DialogActions>
      </Dialog>

      <Dialog open={selfApproveOpen} onClose={() => !approving && setSelfApproveOpen(false)} maxWidth="sm" fullWidth>
        <DialogTitle>{t("Tự duyệt tiêu chí, không chờ Hiring Manager")}</DialogTitle>
        <DialogContent>
          <Alert severity="warning" sx={{ mb: 2 }}>
            <Typography variant="body2" fontWeight={600} sx={{ mb: 0.5 }}>{t("Bạn tự chịu trách nhiệm khi đăng tuyển theo bộ tiêu chí này.")}</Typography>
            <Typography variant="body2">
              {t("Bộ tiêu chí sẽ được khóa và dùng ngay để nhận và đánh giá CV mà không có ý kiến chuyên môn của Hiring Manager. Nếu tiêu chí sai hoặc thiếu, kết quả sàng lọc có thể sai và bạn là người chịu trách nhiệm.")}
            </Typography>
          </Alert>
          <Typography variant="body2" color="text.secondary" sx={{ mb: 1.5 }}>
            {t("Quyết định được ghi vào lịch sử duyệt và nhật ký audit kèm tên bạn. Hiring Manager vẫn xem được bộ tiêu chí, kèm nhãn “HR tự duyệt — chưa có ý kiến của Hiring Manager”.")}
          </Typography>
          <FormControlLabel
            control={<Checkbox checked={acceptResponsibility} onChange={e => setAcceptResponsibility(e.target.checked)} color="warning" />}
            label={t("Tôi đã đọc cảnh báo và tự chịu trách nhiệm khi duyệt bộ tiêu chí này mà không có ý kiến của Hiring Manager.")}
          />
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setSelfApproveOpen(false)} disabled={approving}>{t("Hủy")}</Button>
          <Button variant="contained" color="warning" disabled={!acceptResponsibility || approving}
            onClick={() => handleApprove('DIRECT_APPROVE', undefined, true)}>
            {approving ? t("Đang duyệt…") : t("Xác nhận tự duyệt")}
          </Button>
        </DialogActions>
      </Dialog>

      <Dialog open={jdDialogOpen} onClose={() => !savingJd && setJdDialogOpen(false)} maxWidth="md" fullWidth>
        <DialogTitle>{t("Tạo phiên bản mô tả công việc mới")}</DialogTitle>
        <DialogContent>
          <Alert severity="info" sx={{ mt: 1, mb: 2 }}>{t("Phiên bản cũ được giữ lại. Sau khi lưu, cần tạo và duyệt tiêu chí mới trước khi xử lý thêm CV.")}</Alert>
          {jdError && <Alert severity="error" sx={{ mb: 2 }}>{t(jdError)}</Alert>}
          <FormControl size="small" sx={{ minWidth: 180, mb: 2 }}><InputLabel id="jd-language-label">{t("Ngôn ngữ JD")}</InputLabel>
            <Select labelId="jd-language-label" label={t("Ngôn ngữ JD")} value={jdLanguage} onChange={e => setJdLanguage(e.target.value as 'vi' | 'en')}><MenuItem value="vi">{t("Tiếng Việt")}</MenuItem><MenuItem value="en">English</MenuItem></Select>
          </FormControl>
          <TextField label={t("Nội dung JD")} required fullWidth multiline minRows={12} value={jdContent} onChange={e => setJdContent(e.target.value)} inputProps={{ maxLength: 100000 }} />
          {editingForOwner && (
            <TextField label={t("Lời nhắn cho người phụ trách (tùy chọn)")} fullWidth multiline minRows={2} sx={{ mt: 2 }}
              value={jdNote} onChange={e => setJdNote(e.target.value)} inputProps={{ maxLength: 2000 }}
              helperText={t("{0} sẽ thấy cờ \"HR Lead đã sửa JD\" kèm lời nhắn này trong Việc cần làm.", position?.owner_name || t("Người phụ trách"))} />
          )}
        </DialogContent>
        <DialogActions><Button onClick={() => setJdDialogOpen(false)} disabled={savingJd}>{t("Hủy")}</Button>
          <Button variant="contained" onClick={saveJd} disabled={savingJd || !jdContent.trim()}>{t("Lưu phiên bản mới")}</Button></DialogActions>
      </Dialog>

      <Dialog open={positionDialogOpen} onClose={() => !savingPosition && setPositionDialogOpen(false)} maxWidth="sm" fullWidth>
        <DialogTitle>{t("Chỉnh sửa vị trí tuyển dụng")}</DialogTitle>
        <DialogContent>
          {positionEditError && <Alert severity="error" sx={{ mb: 2 }}>{t(positionEditError)}</Alert>}
          <Box sx={{ display: 'grid', gap: 2, pt: 1 }}>
            <TextField autoFocus fullWidth required label={t("Tên vị trí")} value={positionTitle} inputProps={{ maxLength: 200 }}
              onChange={e => setPositionTitle(e.target.value)} />
            <TextField select fullWidth label={t("Nhóm ngành")} value={positionFamilyId}
              onChange={e => setPositionFamilyId(e.target.value)} helperText={t("Dùng để gợi ý template rubric phù hợp.")}>
              {positionFamilyId && !families.some(f => f.job_family_id === positionFamilyId) && (
                <MenuItem value={positionFamilyId}>{position.job_family || t("Nhóm ngành hiện tại")}</MenuItem>
              )}
              {families.map(f => <MenuItem key={f.job_family_id} value={f.job_family_id}>{f.name}</MenuItem>)}
            </TextField>
            <TextField fullWidth label={t("Cấp bậc")} value={positionLevel} inputProps={{ maxLength: 100 }}
              onChange={e => setPositionLevel(e.target.value)} />
            <TextField fullWidth multiline minRows={4} maxRows={12} label={t("Nội dung đăng tuyển (hiện cho ứng viên)")}
              value={positionPosting} inputProps={{ maxLength: 20000 }} onChange={e => setPositionPosting(e.target.value)}
              helperText={t("Giới thiệu, quyền lợi, hạn nộp… Hiện cùng JD trên trang tuyển dụng; không dùng để chấm điểm.")} />
            <FormControl fullWidth>
              <InputLabel id="position-status-label">{t("Trạng thái vị trí")}</InputLabel>
              <Select labelId="position-status-label" label={t("Trạng thái vị trí")} value={positionStatus}
                onChange={e => setPositionStatus(e.target.value as Position['status'])}>
                <MenuItem value="OPEN">{t("Đang mở")}</MenuItem>
                <MenuItem value="PAUSED">{t("Tạm dừng")}</MenuItem>
                <MenuItem value="CLOSED">{t("Đã đóng")}</MenuItem>
              </Select>
            </FormControl>
            {positionStatus !== position.status && (
              <TextField fullWidth multiline minRows={2} label={t("Lý do thay đổi trạng thái")} value={positionStatusReason}
                onChange={e => setPositionStatusReason(e.target.value)} inputProps={{ maxLength: 1000 }}
                helperText={t("Được lưu trong lịch sử trạng thái của vị trí.")} />
            )}
            {positionStatus !== 'OPEN' && <Alert severity="info">{t("Vị trí tạm dừng hoặc đóng sẽ không nhận thêm CV; tác vụ đã chạy không tự hủy. Việc lưu trữ và xóa dữ liệu chưa được tự động thực hiện.")}</Alert>}
          </Box>
        </DialogContent>
        <DialogActions><Button onClick={() => setPositionDialogOpen(false)} disabled={savingPosition}>{t("Hủy")}</Button>
          <Button variant="contained" color="secondary" onClick={savePosition} disabled={!positionTitle.trim() || savingPosition}>
            {savingPosition ? t("Đang lưu…") : t("Lưu thay đổi")}</Button>
        </DialogActions>
      </Dialog>

      <Dialog open={weightDialogOpen} onClose={() => !savingWeights && setWeightDialogOpen(false)} maxWidth="sm" fullWidth>
        <DialogTitle>{t("Điều chỉnh trọng số nhóm")}</DialogTitle>
        <DialogContent>
          {weightError && <Alert severity="error" sx={{ mb: 2 }}>{t(weightError)}</Alert>}
          <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>{t("Hai nhóm luôn cộng lại thành 100%. Thay đổi chỉ được dùng sau khi HR và Hiring Manager duyệt phiên bản này.")}</Typography>
          <TextField autoFocus fullWidth required label={t("Nhóm bắt buộc (%)")} type="number" value={mandatoryWeight}
            onChange={e => setMandatoryWeight(e.target.value)} inputProps={{ min: 0.01, max: 100, step: 0.01 }}
            error={mandatoryWeight !== '' && !validWeights} helperText={t("Nhập lớn hơn 0 và tối đa 100, với tối đa 2 chữ số thập phân.")} />
          <Typography variant="body2" sx={{ mt: 2 }}>{t("Nhóm ưu tiên: ")}<strong>{niceWeight === null ? '—' : `${niceWeight}%`}</strong></Typography>
          <Typography variant="caption" color="text.secondary">{t("Nếu một nhóm không có tiêu chí, điểm được chuẩn hóa theo nhóm có tiêu chí.")}</Typography>
        </DialogContent>
        <DialogActions><Button onClick={() => setWeightDialogOpen(false)} disabled={savingWeights}>{t("Hủy")}</Button>
          <Button variant="contained" color="secondary" onClick={saveWeights} disabled={!validWeights || savingWeights}>{savingWeights ? t("Đang lưu…") : t("Lưu trọng số")}</Button>
        </DialogActions>
      </Dialog>

      <Dialog open={!!editingCriterion} onClose={() => !savingCriterion && setEditingCriterion(null)} maxWidth="sm" fullWidth>
        <DialogTitle>{editingCriterion?.criterion_id ? t("Chỉnh sửa tiêu chí nháp") : t("Thêm tiêu chí")}</DialogTitle>
        <DialogContent>
          {criterionError && <Alert severity="error" sx={{ mb: 2 }}>{t(criterionError)}</Alert>}
          {editingCriterion && <Box sx={{ display: 'grid', gap: 2, pt: 1 }}>
            <TextField label={t("Tên tiêu chí")} required fullWidth value={editingCriterion.name}
              onChange={e => setEditingCriterion({ ...editingCriterion, name: e.target.value })} inputProps={{ maxLength: 200 }} />
            <TextField label={t("Mô tả")} required fullWidth multiline minRows={3} value={editingCriterion.description}
              onChange={e => setEditingCriterion({ ...editingCriterion, description: e.target.value })} inputProps={{ maxLength: 4000 }} />
            <FormControl fullWidth>
              <InputLabel id="criterion-category-label">{t("Nhóm tiêu chí")}</InputLabel>
              <Select labelId="criterion-category-label" label={t("Nhóm tiêu chí")} value={editingCriterion.category}
                onChange={e => setEditingCriterion({ ...editingCriterion, category: e.target.value as Criterion['category'] })}>
                <MenuItem value="MUST_HAVE">{t("Bắt buộc")}</MenuItem>
                <MenuItem value="NICE_TO_HAVE">{t("Ưu tiên")}</MenuItem>
              </Select>
            </FormControl>
            <TextField label={t("Trọng số tương đối trong nhóm (%)")} type="number" value={editingCriterion.weight_in_group}
              onChange={e => setEditingCriterion({ ...editingCriterion, weight_in_group: Number(e.target.value) })}
              inputProps={{ min: 0, max: 100, step: 0.1 }} helperText={t("Tổng các tiêu chí trong cùng nhóm phải bằng 100%. Dùng Điều chỉnh trọng số tiêu chí để cân lại toàn nhóm.")} />
            <FormControl fullWidth>
              <InputLabel id="requirement-kind-label">{t("Loại yêu cầu")}</InputLabel>
              <Select labelId="requirement-kind-label" label={t("Loại yêu cầu")}
                value={editingCriterion.requirement_spec?.kind || 'SKILL'}
                onChange={e => setEditingCriterion({ ...editingCriterion, requirement_spec: { ...(editingCriterion.requirement_spec || { terms: [], required_languages: [] }), kind: e.target.value as RequirementSpec['kind'], terms: editingCriterion.requirement_spec?.terms || [], required_languages: editingCriterion.requirement_spec?.required_languages || [] } })}>
                <MenuItem value="SKILL">{t("Kỹ năng")}</MenuItem>
                <MenuItem value="YEARS">{t("Số năm kinh nghiệm")}</MenuItem>
                <MenuItem value="DEGREE">{t("Bằng cấp")}</MenuItem>
                <MenuItem value="CERTIFICATION">{t("Chứng chỉ")}</MenuItem>
                <MenuItem value="LANGUAGE">{t("Ngoại ngữ")}</MenuItem>
              </Select>
            </FormControl>
            <TextField label={t("Thuật ngữ bằng chứng (phân tách bằng dấu phẩy)")} fullWidth
              value={(editingCriterion.requirement_spec?.terms || []).join(', ')}
              onChange={e => setEditingCriterion({ ...editingCriterion, requirement_spec: { ...(editingCriterion.requirement_spec || { kind: 'SKILL', required_languages: [] }), terms: e.target.value.split(',').map(item => item.trim()).filter(Boolean), required_languages: editingCriterion.requirement_spec?.required_languages || [] } })} />
            {editingCriterion.requirement_spec?.kind === 'YEARS' && (
              <TextField label={t("Số năm tối thiểu")} type="number" fullWidth value={editingCriterion.requirement_spec.min_years ?? ''}
                onChange={e => setEditingCriterion({ ...editingCriterion, requirement_spec: { ...editingCriterion.requirement_spec!, min_years: e.target.value === '' ? null : Number(e.target.value) } })}
                inputProps={{ min: 0, max: 80, step: 0.5 }} />
            )}
            {editingCriterion.requirement_spec?.kind === 'DEGREE' && (
              <TextField label={t("Bậc bằng tối thiểu (1-5)")} type="number" fullWidth value={editingCriterion.requirement_spec.required_degree_level ?? ''}
                onChange={e => setEditingCriterion({ ...editingCriterion, requirement_spec: { ...editingCriterion.requirement_spec!, required_degree_level: e.target.value === '' ? null : Number(e.target.value) } })}
                inputProps={{ min: 1, max: 5, step: 1 }} />
            )}
            {editingCriterion.requirement_spec?.kind === 'LANGUAGE' && (<>
              <TextField label={t("Ngôn ngữ (phân tách bằng dấu phẩy)")} fullWidth
                value={(editingCriterion.requirement_spec.required_languages || []).join(', ')}
                onChange={e => setEditingCriterion({ ...editingCriterion, requirement_spec: { ...editingCriterion.requirement_spec!, required_languages: e.target.value.split(',').map(item => item.trim()).filter(Boolean) } })} />
              <TextField label="IELTS" type="number" fullWidth value={editingCriterion.requirement_spec.required_ielts ?? ''}
                onChange={e => setEditingCriterion({ ...editingCriterion, requirement_spec: { ...editingCriterion.requirement_spec!, required_ielts: e.target.value === '' ? null : Number(e.target.value) } })}
                inputProps={{ min: 0, max: 9, step: 0.5 }} />
              <TextField label="TOEIC" type="number" fullWidth value={editingCriterion.requirement_spec.required_toeic ?? ''}
                onChange={e => setEditingCriterion({ ...editingCriterion, requirement_spec: { ...editingCriterion.requirement_spec!, required_toeic: e.target.value === '' ? null : Number(e.target.value) } })}
                inputProps={{ min: 0, max: 990, step: 5 }} />
              <TextField label="CEFR (A1-C2)" fullWidth value={editingCriterion.requirement_spec.required_cefr || ''}
                onChange={e => setEditingCriterion({ ...editingCriterion, requirement_spec: { ...editingCriterion.requirement_spec!, required_cefr: (e.target.value.toUpperCase() || null) as RequirementSpec['required_cefr'] } })} />
            </>)}
          </Box>}
        </DialogContent>
        <DialogActions><Button onClick={() => setEditingCriterion(null)} disabled={savingCriterion}>{t("Hủy")}</Button>
          <Button variant="contained" color="secondary" onClick={saveCriterion} disabled={savingCriterion || !editingCriterion?.name.trim() || !editingCriterion?.description.trim() || editingCriterion.weight_in_group < 0 || editingCriterion.weight_in_group > 100}>
            {savingCriterion ? t("Đang lưu…") : t("Lưu tiêu chí")}</Button></DialogActions>
      </Dialog>

      <Dialog open={itemWeightsOpen} onClose={() => !savingItemWeights && setItemWeightsOpen(false)} maxWidth="md" fullWidth>
        <DialogTitle>{t("Điều chỉnh trọng số tiêu chí")}</DialogTitle>
        <DialogContent>
          {itemWeightError && <Alert severity="error" sx={{ mb: 2 }}>{t(itemWeightError)}</Alert>}
          <Alert severity="info" sx={{ mb: 3 }}>{t("Trọng số trong từng nhóm phải cộng đúng 100%. Trọng số nhóm Bắt buộc/Ưu tiên ở bước riêng vẫn cộng thành 100% tổng điểm.")}</Alert>
          {(['MUST_HAVE', 'NICE_TO_HAVE'] as const).map(category => {
            const group = criteriaByCategory(category);
            const total = draftWeightTotal(category);
            if (group.length === 0) return null;
            return <Box key={category} sx={{ mb: 4 }}>
              <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 1, mb: 2 }}>
                <Typography variant="subtitle1" fontWeight={700}>{category === 'MUST_HAVE' ? t("Bắt buộc") : t("Ưu tiên")}</Typography>
                <Box sx={{ display: 'flex', gap: 1, flexWrap: 'wrap' }}>
                  <Button size="small" variant="outlined" onClick={() => applyDistributedWeights(category, 'equal')}>{t("Chia đều")}</Button>
                  <Button size="small" variant="outlined" onClick={() => applyDistributedWeights(category, 'proportional')}>{t("Chuẩn hóa theo tỉ lệ hiện tại")}</Button>
                </Box>
              </Box>
              <Box sx={{ display: 'grid', gap: 2 }}>
                {group.map(item => <Box key={item.criterion_id} sx={{ display: 'grid', gridTemplateColumns: { xs: '1fr', sm: '1fr 180px' }, gap: 2, alignItems: 'center' }}>
                  <Box><Typography variant="body2" fontWeight={600}>{item.name}</Typography>
                    <Typography variant="caption" color="text.secondary">{item.description}</Typography></Box>
                  <TextField label={t("Trọng số tương đối trong nhóm (%)")} type="number" value={itemWeightDraft[item.criterion_id] ?? ''}
                    onChange={e => setItemWeightDraft(previous => ({ ...previous, [item.criterion_id]: e.target.value }))}
                    inputProps={{ min: 0, max: 100, step: 0.01 }} />
                </Box>)}
              </Box>
              <Typography variant="body2" sx={{ mt: 2 }} color={Math.abs(total - 100) < 0.005 ? 'success.main' : 'error'}>
                {t("Tổng trong nhóm:")} {formatPercent(total)}% / 100%{Math.abs(total - 100) >= 0.005 ? ` · ${t("Còn thiếu/dư")} ${formatPercent(Math.abs(100 - total))}%` : ''}
              </Typography>
            </Box>;
          })}
        </DialogContent>
        <DialogActions><Button onClick={() => setItemWeightsOpen(false)} disabled={savingItemWeights}>{t("Hủy")}</Button>
          <Button variant="contained" color="secondary" onClick={saveItemWeights} disabled={!draftWeightsValid || savingItemWeights}>{savingItemWeights ? t("Đang lưu…") : t("Lưu trọng số tiêu chí")}</Button></DialogActions>
      </Dialog>

      <Dialog open={!!deletingCriterion} onClose={() => !deleting && setDeletingCriterion(null)} maxWidth="sm" fullWidth>
        <DialogTitle>{t("Xóa tiêu chí")}</DialogTitle>
        <DialogContent>
          <Typography variant="body2">{t("Xóa tiêu chí này khỏi bản nháp?")} <strong>{deletingCriterion?.name}</strong></Typography>
          <Typography variant="body2" color="text.secondary" sx={{ mt: 1 }}>{t("Sau khi xóa, hãy kiểm tra lại tổng trọng số 100% trong nhóm trước khi duyệt.")}</Typography>
          {criterionError && <Alert severity="error" sx={{ mt: 2 }}>{t(criterionError)}</Alert>}
        </DialogContent>
        <DialogActions><Button onClick={() => setDeletingCriterion(null)} disabled={deleting}>{t("Hủy")}</Button>
          <Button variant="contained" color="error" onClick={deleteCriterion} disabled={deleting}>{deleting ? t("Đang xóa…") : t("Xóa tiêu chí")}</Button></DialogActions>
      </Dialog>

      <Dialog open={!!approvalAction} onClose={() => !approving && setApprovalAction(null)} maxWidth="sm" fullWidth>
        <DialogTitle>{approvalAction === 'REJECT' ? t("Từ chối bộ tiêu chí") : t("Yêu cầu chỉnh sửa")}</DialogTitle>
        <DialogContent>
          <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>{t("Lý do sẽ được lưu trong lịch sử duyệt để người phụ trách tiếp tục xử lý.")}</Typography>
          <TextField autoFocus fullWidth multiline minRows={3} label={t("Lý do")} value={approvalComment}
            onChange={e => setApprovalComment(e.target.value)} inputProps={{ maxLength: 2000 }} />
        </DialogContent>
        <DialogActions><Button onClick={() => setApprovalAction(null)} disabled={approving}>{t("Hủy")}</Button>
          <Button variant="contained" color="secondary" disabled={!approvalComment.trim() || approving}
            onClick={() => approvalAction && handleApprove(approvalAction, approvalComment.trim())}>{t("Xác nhận")}</Button></DialogActions>
      </Dialog>

    </Box>
  );
}
