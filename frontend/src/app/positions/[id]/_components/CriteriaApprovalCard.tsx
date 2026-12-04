'use client';

import { useState } from 'react';
import {
  Alert, Box, Button, Card, CardContent, Checkbox, Dialog, DialogActions, DialogContent, DialogTitle, FormControlLabel,
  TextField, Typography,
} from '@mui/material';
import CheckCircleIcon from '@mui/icons-material/CheckCircle';
import WarningIcon from '@mui/icons-material/Warning';
import AdminPanelSettingsIcon from '@mui/icons-material/AdminPanelSettings';
import { useI18n } from '@/i18n/I18nProvider';
import { criteriaApi } from '@/lib/api';
import { errorMessage } from '@/lib/errors';
import type { CriteriaVersion } from '@/types';
import type { PositionDetail } from '../hooks/usePositionDetail';

type Decision = 'APPROVE' | 'DIRECT_APPROVE' | 'REJECT' | 'REQUEST_CHANGES';

type Props = {
  detail: PositionDetail;
  version: CriteriaVersion;
  /** Weights add up, no fairness issue and the version matches the latest JD. */
  readyToApprove: boolean;
  generating: boolean;
  onGenerate: () => void;
};

/** What the current reviewer can do with a criteria version that is not approved yet. */
export default function CriteriaApprovalCard({ detail, version, readyToApprove, generating, onGenerate }: Props) {
  const { t } = useI18n();
  const { me, roles, setError, loadData } = detail;
  const { isHR, isHM, canDirectApprove, canHrSelfApprove, systemRoles, positionRoles } = roles;
  const [approving, setApproving] = useState(false);
  const [commentAction, setCommentAction] = useState<'REJECT' | 'REQUEST_CHANGES' | null>(null);
  const [comment, setComment] = useState('');
  const [selfApproveOpen, setSelfApproveOpen] = useState(false);
  const [acceptResponsibility, setAcceptResponsibility] = useState(false);
  const isSameApprover = !!version.approved_by_hr && version.approved_by_hr === me?.user_id;

  const decide = async (action: Decision, note?: string, accept?: boolean) => {
    if (approving) return;
    try {
      setApproving(true); setError(null);
      await criteriaApi.approve(version.criteria_version_id, action, note, accept);
      setCommentAction(null); setComment('');
      setSelfApproveOpen(false); setAcceptResponsibility(false);
      await loadData();
    } catch (err: any) {
      setError(errorMessage(err, t("Thao tác không thành công")));
      setCommentAction(null);
    } finally { setApproving(false); }
  };
  const askComment = (action: 'REJECT' | 'REQUEST_CHANGES') => { setComment(''); setCommentAction(action); };
  const openSelfApprove = () => { setAcceptResponsibility(false); setSelfApproveOpen(true); };

  const directApproveButton = canDirectApprove && (
    <Button variant="contained" color="warning" startIcon={<AdminPanelSettingsIcon />}
      onClick={() => decide('DIRECT_APPROVE')} disabled={approving || !readyToApprove}>{t("Admin/HR Lead duyệt trực tiếp")}</Button>
  );
  const selfApproveButton = canHrSelfApprove && (
    <Button variant="outlined" color="warning" startIcon={<WarningIcon />}
      onClick={openSelfApprove} disabled={approving || !readyToApprove}>{t("Tự duyệt, không chờ HM")}</Button>
  );
  const inHrReview = version.status === 'DRAFT' || version.status === 'PENDING_HR_REVIEW';

  return (
    <>
      <Card sx={{ backgroundColor: '#FFFAEB', border: '1px solid #FEF0C7' }}>
        <CardContent>
          <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', flexWrap: 'wrap', gap: 2 }}>
            <Box sx={{ display: 'flex', alignItems: 'flex-start', flex: 1, minWidth: 280 }}>
              <WarningIcon sx={{ color: 'warning.main', mr: 2, mt: 0.3 }} />
              <Box>
                <Typography variant="body1" fontWeight={600} color="#B54708">
                  {version.status === 'DRAFT' && t("Chờ HR Recruiter rà soát tiêu chí")}
                  {version.status === 'PENDING_HR_REVIEW' && t("Chờ HR Recruiter xác nhận quy trình")}
                  {version.status === 'PENDING_HM_APPROVAL' && t("Chờ Hiring Manager duyệt chuyên môn")}
                  {version.status === 'REJECTED' && t("Bộ tiêu chí đã bị từ chối")}
                </Typography>
                <Typography variant="body2" color="text.secondary" sx={{ mt: 0.5 }}>
                  {version.status === 'PENDING_HM_APPROVAL'
                    ? t("Sau khi HM duyệt, bộ tiêu chí sẽ được khóa và dùng để đánh giá ứng viên.")
                    : t("Sau khi HR duyệt, hệ thống sẽ chuyển sang bước phê duyệt của Hiring Manager.")}
                </Typography>
                <Typography variant="caption" color="text.disabled" sx={{ mt: 0.5, display: 'block' }}>{t("                            Vai trò của bạn:")} {[
                    systemRoles.has('ADMIN') && 'Admin',
                    (systemRoles.has('HR_LEAD') || positionRoles.has('HR_LEAD')) && 'HR Lead',
                    positionRoles.has('HR_RECRUITER') && 'HR Recruiter',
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
              {version.status === 'REJECTED' ? (
                <Button variant="contained" color="secondary" onClick={onGenerate} disabled={generating || !isHR}>{t("Tạo lại đề xuất tiêu chí")}</Button>
              ) : inHrReview ? (
                isHR ? (
                  <>
                    <Button variant="outlined" color="error" onClick={() => askComment('REJECT')} disabled={approving}>{t("Từ chối")}</Button>
                    <Button variant="contained" color="secondary" startIcon={<CheckCircleIcon />}
                      onClick={() => decide('APPROVE')} disabled={approving || !readyToApprove}>{t("HR duyệt & gửi HM")}</Button>
                    {directApproveButton}
                    {selfApproveButton}
                  </>
                ) : (
                  <Typography variant="caption" color="text.secondary" sx={{ alignSelf: 'center' }}>{t("Chờ HR Recruiter rà soát")}</Typography>
                )
              ) : version.status === 'PENDING_HM_APPROVAL' ? (
                <>
                  {isHM && (
                    <Button variant="outlined" onClick={() => askComment('REQUEST_CHANGES')} disabled={approving}
                      sx={{ borderColor: 'warning.main', color: 'warning.main' }}>{t("Yêu cầu chỉnh sửa")}</Button>
                  )}
                  {isHM && (
                    <Button variant="contained" color="secondary" startIcon={<CheckCircleIcon />}
                      onClick={() => decide('APPROVE')} disabled={approving || isSameApprover || !readyToApprove}>{t("HM duyệt chuyên môn")}</Button>
                  )}
                  {directApproveButton}
                  {selfApproveButton}
                  {!isHM && !canDirectApprove && !canHrSelfApprove && (
                    <Typography variant="caption" color="text.secondary" sx={{ alignSelf: 'center' }}>{t("Chờ Hiring Manager duyệt")}</Typography>
                  )}
                </>
              ) : null}
            </Box>
          </Box>
        </CardContent>
      </Card>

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
            onClick={() => decide('DIRECT_APPROVE', undefined, true)}>
            {approving ? t("Đang duyệt…") : t("Xác nhận tự duyệt")}
          </Button>
        </DialogActions>
      </Dialog>

      <Dialog open={!!commentAction} onClose={() => !approving && setCommentAction(null)} maxWidth="sm" fullWidth>
        <DialogTitle>{commentAction === 'REJECT' ? t("Từ chối bộ tiêu chí") : t("Yêu cầu chỉnh sửa")}</DialogTitle>
        <DialogContent>
          <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>{t("Lý do sẽ được lưu trong lịch sử duyệt để người phụ trách tiếp tục xử lý.")}</Typography>
          <TextField autoFocus fullWidth multiline minRows={3} label={t("Lý do")} value={comment}
            onChange={e => setComment(e.target.value)} inputProps={{ maxLength: 2000 }} />
        </DialogContent>
        <DialogActions><Button onClick={() => setCommentAction(null)} disabled={approving}>{t("Hủy")}</Button>
          <Button variant="contained" color="secondary" disabled={!comment.trim() || approving}
            onClick={() => commentAction && decide(commentAction, comment.trim())}>{t("Xác nhận")}</Button></DialogActions>
      </Dialog>
    </>
  );
}
