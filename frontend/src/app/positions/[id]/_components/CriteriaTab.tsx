'use client';

import { useState } from 'react';
import {
  Alert, Box, Button, Card, CardContent, Dialog, DialogActions, DialogContent, DialogTitle, Grid, Typography,
} from '@mui/material';
import AutoAwesomeIcon from '@mui/icons-material/AutoAwesome';
import EditOutlinedIcon from '@mui/icons-material/EditOutlined';
import LibraryBooksIcon from '@mui/icons-material/LibraryBooks';
import TuneIcon from '@mui/icons-material/Tune';
import WarningIcon from '@mui/icons-material/Warning';
import { useI18n } from '@/i18n/I18nProvider';
import { criteriaApi } from '@/lib/api';
import { errorMessage } from '@/lib/errors';
import { CATEGORIES, groupsAddUp, type CriterionCategory } from '@/lib/criteriaWeights';
import type { CriteriaVersion, Criterion } from '@/types';
import type { PositionDetail } from '../hooks/usePositionDetail';
import CriteriaApprovalCard from './CriteriaApprovalCard';
import CriteriaGroupCard from './CriteriaGroupCard';
import CriterionDialog from './CriterionDialog';
import { GroupWeightDialog, ItemWeightsDialog } from './WeightDialogs';

// Protected attributes reported by the backend fairness screen (F1.02).
const FAIRNESS_ATTRIBUTE_LABELS: Record<string, string> = {
  AGE: 'Tuổi', GENDER: 'Giới tính', APPEARANCE: 'Ngoại hình', MARITAL_STATUS: 'Hôn nhân/gia đình',
  PERSONALITY: 'Tính cách', CULTURE_FIT: 'Phù hợp văn hóa', NATIONALITY_ETHNICITY: 'Quốc tịch/dân tộc', RELIGION: 'Tôn giáo',
};

type Decision = 'APPROVE' | 'DIRECT_APPROVE' | 'REQUEST_CHANGES' | 'REJECT';

function newCriterion(version: CriteriaVersion, category: CriterionCategory): Criterion {
  const siblings = version.criteria.filter(item => item.category === category);
  return {
    criterion_id: '', criteria_version_id: version.criteria_version_id,
    name: '', description: '', category,
    weight_in_group: siblings.length === 0 ? 100 : 0,
    expected_evidence_keywords: [],
    requirement_spec: { kind: 'SKILL', terms: [], required_languages: [] },
    display_order: version.criteria.length,
  } as Criterion;
}

function ApprovalHistoryCard({ events }: { events: any[] }) {
  const { t, dateLocale } = useI18n();
  return (
    <Card variant="outlined"><CardContent>
      <Typography variant="h4" sx={{ mb: 1.5 }}>{t("Lịch sử duyệt tiêu chí")}</Typography>
      {events.map(event => (
        <Box key={event.event_id} sx={{ py: 1, borderTop: '1px solid #EDF1F5' }}>
          <Typography variant="body2" fontWeight={600}>
            {event.reviewer_name || t("Người duyệt")} · {event.reviewer_role === 'HIRING_MANAGER' ? 'Hiring Manager' : event.reviewer_role === 'ADMIN' ? 'Admin' : event.reviewer_role === 'HR_LEAD' ? 'HR Lead' : 'HR'} ·{' '}
            {{ APPROVE: t("Đã duyệt"), DIRECT_APPROVE: t("Duyệt trực tiếp"), REQUEST_CHANGES: t("Yêu cầu chỉnh sửa"), REJECT: t("Từ chối") }[event.decision as Decision]}
          </Typography>
          <Typography variant="caption">{new Date(event.decided_at).toLocaleString(dateLocale)}</Typography>
          {event.comment && <Typography variant="body2" color="text.secondary" sx={{ whiteSpace: 'pre-wrap', mt: 0.5 }}>{event.comment}</Typography>}
        </Box>
      ))}
    </CardContent></Card>
  );
}

type Props = {
  detail: PositionDetail;
  generating: boolean;
  onGenerate: () => void;
  onApplyTemplate: () => void;
};

type OpenDialog =
  | { kind: 'criterion'; criterion: Criterion }
  | { kind: 'delete'; criterion: Criterion }
  | { kind: 'itemWeights' }
  | { kind: 'groupWeight' };

/** The newest criteria version: notices, the two groups, approval history and approval actions. */
export default function CriteriaTab({ detail, generating, onGenerate, onApplyTemplate }: Props) {
  const { t, dateLocale } = useI18n();
  const { currentCriteria: version, criteriaStale, approvalHistory, roles, setError, loadData } = detail;
  const { isHR, isHM } = roles;
  const [dialog, setDialog] = useState<OpenDialog | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);

  const closeAndReload = async () => { setDialog(null); await loadData(); };
  const deleteCriterion = async (criterion: Criterion) => {
    if (!version) return;
    try {
      setDeleting(true); setDeleteError(null);
      await criteriaApi.deleteItem(version.criteria_version_id, criterion.criterion_id);
      await closeAndReload();
    } catch (err: any) {
      const detailText = errorMessage(err, t("Không thể xóa tiêu chí"));
      setDeleteError(detailText);
      setError(detailText);
      setDialog(null);
    } finally { setDeleting(false); }
  };

  const lastApprovalEvent = approvalHistory.length ? approvalHistory[approvalHistory.length - 1] : null;
  // Latest decision of an approved version made without the Hiring Manager (direct approval).
  const approvedWithoutHm = version?.status === 'APPROVED' && lastApprovalEvent?.decision === 'DIRECT_APPROVE' ? lastApprovalEvent : null;
  const isSameApprover = !!version?.approved_by_hr && version.approved_by_hr === detail.me?.user_id;
  const canEdit = isHR && !!version && ['DRAFT', 'PENDING_HR_REVIEW'].includes(version.status);
  const fairnessIssues = version?.fairness_warnings || [];
  const flaggedIds = new Set(fairnessIssues.map(w => w.criterion_id).filter(Boolean));
  const weightsValid = !!version && groupsAddUp(version.criteria);

  return (
    <>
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
      {isHM && isSameApprover && version?.status === 'PENDING_HM_APPROVAL' && <Alert severity="warning" sx={{ mb: 2 }}>{t("Hai bước duyệt phải do hai tài khoản khác nhau thực hiện. Vui lòng nhờ Hiring Manager khác được phân công duyệt.")}</Alert>}
      {version && version.status !== 'APPROVED' && (
        <Alert severity="info" sx={{ mb: 2 }}>
          {version.origin === 'AI_DRAFT' ? t("AI đề xuất — chưa được phê duyệt.")
            : version.origin === 'TEMPLATE_CLONE' ? t("Áp dụng từ thư viện rubric — chưa được phê duyệt.")
            : t("HR tạo — chưa được phê duyệt.")}{' '}
          {t("Phiên bản")} {version.version_number}. {t("Chỉ dùng để đánh giá sau khi HR và Hiring Manager duyệt.")}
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
      {!version ? (
        <Card>
          <CardContent sx={{ textAlign: 'center', py: 8 }}>
            <WarningIcon sx={{ fontSize: 64, color: 'warning.main', mb: 2 }} />
            <Typography variant="h4" sx={{ fontSize: 18, mb: 1 }}>{t("Chưa có bộ tiêu chí nào")}</Typography>
            <Typography variant="body2" color="text.secondary" sx={{ mb: 3 }}>{t("Nhấn nút “Đề xuất tiêu chí AI” để AI tự động phân tích JD và tạo bộ tiêu chí nháp")}</Typography>
            <Button variant="contained" color="secondary" startIcon={<AutoAwesomeIcon />} onClick={onGenerate}
              disabled={generating || !isHR}>{t("Tạo đề xuất tiêu chí ngay")}</Button>
            {isHR && <Button variant="outlined" startIcon={<LibraryBooksIcon />} onClick={onApplyTemplate} sx={{ ml: 1 }}>{t("Áp dụng từ thư viện")}</Button>}
          </CardContent>
        </Card>
      ) : (
        <Grid container spacing={3}>
          <Grid item xs={12}>
            <Card variant="outlined"><CardContent sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: 1 }}>
              <Box>
                <Typography variant="subtitle1" fontWeight={700}>{t("Trọng số nhóm tiêu chí")}</Typography>
                <Typography variant="body2" color="text.secondary">{t("                    Bắt buộc")} {version.mandatory_weight_total}{t("% · Ưu tiên ")}{version.nice_to_have_weight_total}%
                </Typography>
              </Box>
              <Box sx={{ display: 'flex', gap: 1, flexWrap: 'wrap' }}>
                {canEdit && <Button startIcon={<TuneIcon />} onClick={() => setDialog({ kind: 'itemWeights' })}>{t("Điều chỉnh trọng số tiêu chí")}</Button>}
                {canEdit && <Button startIcon={<EditOutlinedIcon />} onClick={() => setDialog({ kind: 'groupWeight' })}>{t("Điều chỉnh trọng số nhóm")}</Button>}
              </Box>
            </CardContent></Card>
            {!weightsValid && <Alert severity="warning" sx={{ mt: 2 }}>{t("Tổng trọng số trong mỗi nhóm tiêu chí phải bằng 100% trước khi HR duyệt. Hãy dùng Điều chỉnh trọng số tiêu chí để chia đều hoặc chuẩn hóa theo tỉ lệ hiện tại.")}</Alert>}
          </Grid>
          {CATEGORIES.map(category => (
            <Grid item xs={12} md={6} key={category}>
              <CriteriaGroupCard version={version} category={category} flaggedIds={flaggedIds} canEdit={canEdit}
                onAdd={() => setDialog({ kind: 'criterion', criterion: newCriterion(version, category) })}
                onEdit={crit => setDialog({ kind: 'criterion', criterion: { ...crit, requirement_spec: crit.requirement_spec || { kind: 'SKILL', terms: crit.expected_evidence_keywords || [], required_languages: [] } } })}
                onDelete={crit => { setDeleteError(null); setDialog({ kind: 'delete', criterion: crit }); }} />
            </Grid>
          ))}

          {approvalHistory.length > 0 && <Grid item xs={12}><ApprovalHistoryCard events={approvalHistory} /></Grid>}

          {version.status !== 'APPROVED' && (
            <Grid item xs={12}>
              <CriteriaApprovalCard detail={detail} version={version} generating={generating} onGenerate={onGenerate}
                readyToApprove={!criteriaStale && weightsValid && fairnessIssues.length === 0} />
            </Grid>
          )}
        </Grid>
      )}

      {version && dialog?.kind === 'criterion' && (
        <CriterionDialog criteriaVersionId={version.criteria_version_id} initial={dialog.criterion}
          onClose={() => setDialog(null)} onSaved={closeAndReload} />
      )}
      {version && dialog?.kind === 'itemWeights' && <ItemWeightsDialog version={version} onClose={() => setDialog(null)} onSaved={closeAndReload} />}
      {version && dialog?.kind === 'groupWeight' && <GroupWeightDialog version={version} onClose={() => setDialog(null)} onSaved={closeAndReload} />}
      <Dialog open={dialog?.kind === 'delete'} onClose={() => !deleting && setDialog(null)} maxWidth="sm" fullWidth>
        <DialogTitle>{t("Xóa tiêu chí")}</DialogTitle>
        <DialogContent>
          <Typography variant="body2">{t("Xóa tiêu chí này khỏi bản nháp?")} <strong>{dialog?.kind === 'delete' && dialog.criterion.name}</strong></Typography>
          <Typography variant="body2" color="text.secondary" sx={{ mt: 1 }}>{t("Sau khi xóa, hãy kiểm tra lại tổng trọng số 100% trong nhóm trước khi duyệt.")}</Typography>
          {deleteError && <Alert severity="error" sx={{ mt: 2 }}>{t(deleteError)}</Alert>}
        </DialogContent>
        <DialogActions><Button onClick={() => setDialog(null)} disabled={deleting}>{t("Hủy")}</Button>
          <Button variant="contained" color="error" onClick={() => dialog?.kind === 'delete' && deleteCriterion(dialog.criterion)} disabled={deleting}>{deleting ? t("Đang xóa…") : t("Xóa tiêu chí")}</Button></DialogActions>
      </Dialog>
    </>
  );
}
