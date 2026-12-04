'use client';

import Link from 'next/link';
import { Box, Breadcrumbs, Button, CircularProgress, Link as MuiLink, Typography } from '@mui/material';
import HomeIcon from '@mui/icons-material/Home';
import UploadFileIcon from '@mui/icons-material/UploadFile';
import AutoAwesomeIcon from '@mui/icons-material/AutoAwesome';
import EditOutlinedIcon from '@mui/icons-material/EditOutlined';
import LibraryBooksIcon from '@mui/icons-material/LibraryBooks';
import BookmarkAddOutlinedIcon from '@mui/icons-material/BookmarkAddOutlined';
import ContentCopyIcon from '@mui/icons-material/ContentCopy';
import { useI18n } from '@/i18n/I18nProvider';
import PageHeader from '@/components/common/PageHeader';
import ActionOverflowMenu from '@/components/common/ActionOverflowMenu';
import StatusBadge from '@/components/common/StatusBadge';
import type { PositionDetail } from '../hooks/usePositionDetail';

type Props = {
  detail: PositionDetail;
  generating: boolean;
  creatingVersion: boolean;
  onEdit: () => void;
  onGenerate: () => void;
  onApplyTemplate: () => void;
  onSaveTemplate: () => void;
  onCreateVersion: () => void;
  onUpload: () => void;
};

/** Breadcrumbs, title, HR actions and the status badges of a position. */
export default function PositionHeader({ detail, generating, creatingVersion, onEdit, onGenerate, onApplyTemplate, onSaveTemplate, onCreateVersion, onUpload }: Props) {
  const { t } = useI18n();
  const { position, positionId, currentCriteria, approvedCriteria, criteriaStale, hasOpenCriteria, isOperationRunning, roles } = detail;
  if (!position) return null;
  const canCreateNewVersion = roles.isHR && !!currentCriteria && ['APPROVED', 'REJECTED'].includes(currentCriteria.status) && !hasOpenCriteria;

  return (
    <>
      <Breadcrumbs sx={{ mb: 2 }}>
        <MuiLink component={Link} href="/positions" color="inherit" sx={{ display: 'flex', alignItems: 'center' }}>
          <HomeIcon sx={{ mr: 0.5, fontSize: 16 }} />{t("Danh sách vị trí")}</MuiLink>
        <Typography color="text.primary">{position.title}</Typography>
      </Breadcrumbs>

      <PageHeader
        eyebrow={position.position_code || t('Vị trí tuyển dụng')}
        title={position.title}
        actions={roles.isHR ? (
          <Box sx={{ display: 'flex', gap: 1, flexWrap: 'wrap', alignItems: 'center' }}>
            <Button variant="outlined" size="small" startIcon={<EditOutlinedIcon />} onClick={onEdit}>
              {t("Chỉnh sửa vị trí")}
            </Button>
            <ActionOverflowMenu
              label={t('Thao tác khác')}
              items={[
                {
                  label: currentCriteria?.status === 'APPROVED' ? t("Tạo phiên bản tiêu chí mới") : t("Đề xuất tiêu chí AI"),
                  icon: generating ? <CircularProgress size={16} /> : <AutoAwesomeIcon fontSize="small" />,
                  onClick: onGenerate,
                  disabled: generating || (!!currentCriteria && !criteriaStale && !['REJECTED', 'APPROVED'].includes(currentCriteria.status)),
                },
                {
                  label: t("Áp dụng từ thư viện"),
                  icon: <LibraryBooksIcon fontSize="small" />,
                  onClick: onApplyTemplate,
                  disabled: hasOpenCriteria,
                },
                {
                  label: t("Lưu thành mẫu"),
                  icon: <BookmarkAddOutlinedIcon fontSize="small" />,
                  onClick: onSaveTemplate,
                  hidden: !approvedCriteria,
                },
                {
                  label: t("Sao chép để chỉnh sửa"),
                  icon: creatingVersion ? <CircularProgress size={16} /> : <ContentCopyIcon fontSize="small" />,
                  onClick: onCreateVersion,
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
              onClick={onUpload}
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
    </>
  );
}
