'use client';

/**
 * Applicants of a position in review-priority order (plan 6.5 split).
 *
 * The ranking and the assessment run live in hooks/useRanking.ts; the card list, the table, the display
 * helpers and the share dialog in _components/. This file keeps the queue, sort and search (mirrored in the
 * URL), the shortlist selection and the comparison picks.
 */
import { useEffect, useRef, useState } from 'react';
import { useParams } from 'next/navigation';
import Link from 'next/link';
import {
  Alert, Box, Button, Card, CardContent, CircularProgress, FormControl, InputAdornment, InputLabel, MenuItem,
  OutlinedInput, Select, Stack, Typography,
} from '@mui/material';
import SearchIcon from '@mui/icons-material/Search';
import RefreshIcon from '@mui/icons-material/Refresh';
import SortIcon from '@mui/icons-material/Sort';
import ArrowBackIcon from '@mui/icons-material/ArrowBack';
import PlaylistAddCheckIcon from '@mui/icons-material/PlaylistAddCheck';
import ShareIcon from '@mui/icons-material/Share';
import CompareArrowsIcon from '@mui/icons-material/CompareArrows';
import FileDownloadOutlinedIcon from '@mui/icons-material/FileDownloadOutlined';
import MailOutlineIcon from '@mui/icons-material/MailOutline';
import { useI18n } from '@/i18n/I18nProvider';
import { useToast } from '@/components/common/ToastProvider';
import { applicationsApi } from '@/lib/api';
import { errorMessage } from '@/lib/errors';
import { notifyUrlChanged, useScrollMemory } from '@/lib/navMemory';
import PageHeader from '@/components/common/PageHeader';
import ActionOverflowMenu from '@/components/common/ActionOverflowMenu';
import QueueFilterChips from '@/components/applicants/QueueFilterChips';
import { useOverrideGate } from '@/components/applicants/OverrideReasonDialog';
import OperationProgressPanel from '@/components/workflow/OperationProgressPanel';
import ExportReportDialog from '@/components/reports/ExportReportDialog';
import BatchCandidateEmailDialog from '@/components/candidates/BatchCandidateEmailDialog';
import {
  applicantQueueCounts,
  filterAndSortApplicantItems,
  isApplicantQueue,
  isApplicantSort,
  storeApplicantNavigation,
  type ApplicantQueue,
  type ApplicantSort,
} from '@/lib/applicantReview';
import type { RankingItem } from '@/types';
import { useRanking } from './hooks/useRanking';
import ApplicantCards from './_components/ApplicantCards';
import RankingTable from './_components/RankingTable';
import ShareShortlistDialog from './_components/ShareShortlistDialog';
import { MAX_COMPARE, type ApplicantListProps } from './_components/rankingDisplay';

const toggled = (set: Set<string>, id: string) => {
  const next = new Set(set);
  if (next.has(id)) next.delete(id);
  else next.add(id);
  return next;
};

export default function ApplicantsRankingPage() {
  const { t } = useI18n();
  const positionId = useParams().id as string;
  const notify = useToast();
  const overrideGate = useOverrideGate();
  const {
    items: rankingItems, loading, rankingError, forbidden, error, setError, assessing, operationStatus, loadRanking, runAssessment,
  } = useRanking(positionId);
  useScrollMemory(!loading);
  const [queue, setQueue] = useState<ApplicantQueue>('ALL');
  const [sort, setSort] = useState<ApplicantSort>('REVIEW_PRIORITY');
  const [searchQuery, setSearchQuery] = useState('');
  const urlInitializedRef = useRef(false);
  const [shareDialogOpen, setShareDialogOpen] = useState(false);
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set());
  const [expandedIds, setExpandedIds] = useState<Set<string>>(new Set());
  // F2.09: 2–4 assessed candidates for side-by-side comparison, and export.
  const [compareIds, setCompareIds] = useState<string[]>([]);
  const [exportOpen, setExportOpen] = useState(false);
  const [batchEmailOpen, setBatchEmailOpen] = useState(false);

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const queueParam = params.get('queue');
    const sortParam = params.get('sort');
    if (isApplicantQueue(queueParam)) setQueue(queueParam);
    if (isApplicantSort(sortParam)) setSort(sortParam);
    if (params.get('q')) setSearchQuery(params.get('q') || '');
    urlInitializedRef.current = true;
  }, []);

  useEffect(() => {
    if (!urlInitializedRef.current) return;
    const params = new URLSearchParams();
    if (queue !== 'ALL') params.set('queue', queue);
    if (sort !== 'REVIEW_PRIORITY') params.set('sort', sort);
    if (searchQuery.trim()) params.set('q', searchQuery.trim());
    const query = params.toString();
    window.history.replaceState(null, '', `${window.location.pathname}${query ? `?${query}` : ''}`);
    notifyUrlChanged();
  }, [queue, sort, searchQuery]);

  const queueCounts = applicantQueueCounts(rankingItems);
  const filteredItems = filterAndSortApplicantItems(rankingItems, queue, searchQuery, sort);

  const handleSelectAllVisible = () => {
    const visibleIds = filteredItems.filter(i => i.is_shortlisted).map(i => i.application_id);
    const allSelected = visibleIds.every(id => selectedIds.has(id));
    setSelectedIds(prev => {
      const next = new Set(prev);
      if (allSelected) visibleIds.forEach(id => next.delete(id));
      else visibleIds.forEach(id => next.add(id));
      return next;
    });
  };

  const handleOpenShare = () => {
    // Preserve an explicit selection; otherwise pre-select visible shortlist items.
    if (selectedIds.size === 0) {
      setSelectedIds(new Set(rankingItems.filter(i => i.is_shortlisted).map(i => i.application_id)));
    }
    setShareDialogOpen(true);
  };

  const handleToggleShortlist = async (item: RankingItem) => {
    const currentlyShortlisted = !!item.is_shortlisted;
    const newStatus = currentlyShortlisted ? 'IN_REVIEW' : 'SHORTLIST';
    try {
      const decision = await overrideGate.confirm(item.application_id, newStatus);
      if (!decision) return;
      if (!currentlyShortlisted && item.application_status === 'NEW') {
        await applicationsApi.updateStatus(item.application_id, 'IN_REVIEW');
      }
      await applicationsApi.updateStatus(item.application_id, newStatus, undefined, decision.overrideNote, decision.overrideReasonCode);
      await loadRanking();
    } catch (err: any) {
      setError(errorMessage(err, t("Không thể cập nhật trạng thái")));
    }
  };

  const listProps: ApplicantListProps = {
    positionId,
    items: filteredItems,
    totalCount: rankingItems.length,
    selectedIds,
    onToggleSelect: id => setSelectedIds(prev => toggled(prev, id)),
    expandedIds,
    onToggleExpanded: id => setExpandedIds(prev => toggled(prev, id)),
    compareIds,
    onToggleCompare: id => setCompareIds(prev => prev.includes(id) ? prev.filter(x => x !== id)
      : prev.length >= MAX_COMPARE ? prev : [...prev, id]),
    onToggleShortlist: item => { void handleToggleShortlist(item); },
    onOpen: () => storeApplicantNavigation({
      positionId, queue, sort, search: searchQuery,
      applicationIds: filteredItems.map(item => item.application_id),
      storedAt: Date.now(),
    }),
  };

  const assessedCount = rankingItems.filter(i => i.matching_status && i.matching_status !== 'NOT_ASSESSED').length;
  const totalApplications = rankingItems.length;

  if (loading) {
    return (
      <Box sx={{ display: 'flex', justifyContent: 'center', mt: 10 }}>
        <CircularProgress color="secondary" />
      </Box>
    );
  }

  if (forbidden) {
    return (
      <Box>
        <Button component={Link} href={`/positions/${positionId}`} startIcon={<ArrowBackIcon />} sx={{ mb: 1 }}>{t("Quay lại vị trí")}</Button>
        <Typography variant="h2" sx={{ fontSize: 22, color: 'primary.main', mb: 2 }}>{t("Danh sách ưu tiên rà soát ứng viên")}</Typography>
        <Alert severity="info" action={<Button component={Link} href="/shortlist" color="inherit">{t("Mở Shortlist")}</Button>}>
          {t("Danh sách ứng viên chỉ dành cho HR phụ trách vị trí. Hiring Manager xem và chấm các hồ sơ được HR chia sẻ trong mục Shortlist.")}
        </Alert>
      </Box>
    );
  }

  return (
    <Box>
      <Button component={Link} href={`/positions/${positionId}`} startIcon={<ArrowBackIcon />} sx={{ mb: 1 }}>{t("Quay lại vị trí")}</Button>
      <PageHeader
        eyebrow={t('Sàng lọc ứng viên')}
        title={t("Danh sách ưu tiên rà soát ứng viên")}
        description={t("Xếp hạng sàng lọc theo phiên bản tiêu chí mới nhất đã duyệt; số thứ hạng là tại lần chạy gần nhất.")}
        actions={
          <Box sx={{ display: 'flex', gap: 1, flexWrap: 'wrap', alignItems: 'center' }}>
            <Button variant="outlined" size="small" startIcon={<ShareIcon />} onClick={handleOpenShare}>{t("Chia sẻ Shortlist")}</Button>
            <ActionOverflowMenu
              label={t('Thao tác khác')}
              items={[
                { label: t("Soạn thư hàng loạt"), icon: <MailOutlineIcon fontSize="small" />, onClick: () => setBatchEmailOpen(true), disabled: rankingItems.length === 0 },
                { label: t("Xuất báo cáo"), icon: <FileDownloadOutlinedIcon fontSize="small" />, onClick: () => setExportOpen(true) },
                { label: t("Làm mới"), icon: <RefreshIcon fontSize="small" />, onClick: loadRanking },
              ]}
            />
            <Button
              variant="contained"
              color="secondary"
              size="small"
              startIcon={assessing ? <CircularProgress size={16} color="inherit" /> : <PlaylistAddCheckIcon />}
              onClick={runAssessment}
              disabled={assessing}
            >
              {assessing ? t("Đang đánh giá...") : t("Chạy đánh giá & xếp hạng")}
            </Button>
          </Box>
        }
      />

      {error && (
        <Alert severity="error" sx={{ mb: 3 }} onClose={() => setError(null)}>
          {t(error)}
        </Alert>
      )}

      {/* Operation progress */}
      {operationStatus && operationStatus.status && operationStatus.status !== 'COMPLETED' && operationStatus.status !== 'FAILED' && (
        <OperationProgressPanel operation={operationStatus} />
      )}

      {rankingError && <Alert severity="error" sx={{ mb: 3 }} action={<Button color="inherit" onClick={loadRanking}>{t("Thử lại")}</Button>}>{t(rankingError)}</Alert>}
      {!rankingError && <>
      {/* Summary cards */}
      <Stack direction="row" spacing={2} useFlexGap sx={{ mb: 3, flexWrap: 'wrap' }}>
        <Card variant="outlined" sx={{ minWidth: 140, flex: '1 1 140px' }}>
          <CardContent sx={{ py: 2, '&:last-child': { pb: 2 } }}>
            <Typography variant="caption" color="text.secondary">{t("Tổng hồ sơ")}</Typography>
            <Typography variant="h4" className="tabular-nums" sx={{ fontSize: 24, fontWeight: 700, color: 'primary.main', mt: 0.5 }}>{totalApplications}</Typography>
          </CardContent>
        </Card>
        <Card variant="outlined" sx={{ minWidth: 140, flex: '1 1 140px' }}>
          <CardContent sx={{ py: 2, '&:last-child': { pb: 2 } }}>
            <Typography variant="caption" color="text.secondary">{t("Có trong xếp hạng")}</Typography>
            <Typography variant="h4" className="tabular-nums" sx={{ fontSize: 24, fontWeight: 700, color: 'success.main', mt: 0.5 }}>{assessedCount}</Typography>
          </CardContent>
        </Card>
        <Card variant="outlined" sx={{ minWidth: 140, flex: '1 1 140px', borderColor: queueCounts.NEEDS_VERIFICATION > 0 ? 'warning.light' : 'divider' }}>
          <CardContent sx={{ py: 2, '&:last-child': { pb: 2 } }}>
            <Typography variant="caption" color="text.secondary">{t("Cần HR xác minh")}</Typography>
            <Typography variant="h4" className="tabular-nums" sx={{ fontSize: 24, fontWeight: 700, color: queueCounts.NEEDS_VERIFICATION > 0 ? 'warning.main' : 'text.secondary', mt: 0.5 }}>
              {queueCounts.NEEDS_VERIFICATION}
            </Typography>
          </CardContent>
        </Card>
        {queueCounts.DUPLICATE > 0 && (
          <Card variant="outlined" sx={{ minWidth: 140, flex: '1 1 140px', borderColor: 'error.light' }}>
            <CardContent sx={{ py: 2, '&:last-child': { pb: 2 } }}>
              <Typography variant="caption" color="text.secondary">{t("Cảnh báo trùng lặp")}</Typography>
              <Typography variant="h4" className="tabular-nums" sx={{ fontSize: 24, fontWeight: 700, color: 'error.main', mt: 0.5 }}>
                {queueCounts.DUPLICATE}
              </Typography>
            </CardContent>
          </Card>
        )}
      </Stack>

      {/* Review queues and filters */}
      <QueueFilterChips value={queue} counts={queueCounts} onChange={setQueue} />
      <Box sx={{ display: 'flex', gap: 2, mb: 3, alignItems: 'center', flexWrap: 'wrap' }}>
        <OutlinedInput
          placeholder={t("Tìm kiếm theo tên ứng viên...")}
          startAdornment={
            <InputAdornment position="start">
              <SearchIcon sx={{ color: 'text.disabled' }} />
            </InputAdornment>
          }
          value={searchQuery}
          onChange={(e) => setSearchQuery(e.target.value)}
          sx={{
            maxWidth: 360,
            flex: '1 1 240px',
            borderRadius: 2,
            bgcolor: 'background.paper',
          }}
          size="small"
          inputProps={{ 'aria-label': t("Tìm kiếm theo tên ứng viên...") }}
        />
        <FormControl size="small" sx={{ minWidth: 230 }}>
          <InputLabel id="applicant-sort-label">{t("Sắp xếp danh sách")}</InputLabel>
          <Select
            labelId="applicant-sort-label"
            value={sort}
            label={t("Sắp xếp danh sách")}
            onChange={(e) => setSort(e.target.value as ApplicantSort)}
            startAdornment={<SortIcon fontSize="small" sx={{ mr: 0.5, color: 'text.secondary' }} />}
          >
            <MenuItem value="REVIEW_PRIORITY">{t("Ưu tiên rà soát")}</MenuItem>
            <MenuItem value="RANK">{t("Thứ hạng")}</MenuItem>
            <MenuItem value="SCORE_DESC">{t("Điểm matching cao nhất")}</MenuItem>
            <MenuItem value="COVERAGE_ASC">{t("Độ phủ thấp trước")}</MenuItem>
            <MenuItem value="NEWEST">{t("Mới nhất")}</MenuItem>
          </Select>
        </FormControl>
        <Typography variant="caption" color="text.secondary">{t("Đang hiển thị {0} hồ sơ trong hàng đợi.", filteredItems.length)}</Typography>
      </Box>

      {selectedIds.size > 0 && (
        <Box sx={{ position: 'sticky', top: { xs: 72, md: 76 }, zIndex: 4, mb: 3, p: 1.5, border: '1px solid #B9CBE2', borderRadius: 2, backgroundColor: '#EFF8FF', display: 'flex', alignItems: 'center', gap: 1.5, flexWrap: 'wrap' }}>
          <Typography variant="body2" fontWeight={700}>{t("Đã chọn {0} hồ sơ shortlist", selectedIds.size)}</Typography>
          <Box sx={{ flex: 1 }} />
          <Button size="small" onClick={() => setSelectedIds(new Set())}>{t("Bỏ chọn")}</Button>
          <Button size="small" variant="outlined" startIcon={<MailOutlineIcon />} onClick={() => setBatchEmailOpen(true)}>{t("Soạn thư hàng loạt")}</Button>
          <Button size="small" variant="contained" color="secondary" startIcon={<ShareIcon />} onClick={handleOpenShare}>{t("Chia sẻ Shortlist")}</Button>
        </Box>
      )}

      {compareIds.length > 0 && (
        <Box sx={{ position: 'sticky', top: { xs: 72, md: 76 }, zIndex: 4, mb: 3, p: 1.5, border: '1px solid #A6F4C5', borderRadius: 2, backgroundColor: '#ECFDF3', display: 'flex', alignItems: 'center', gap: 1.5, flexWrap: 'wrap' }}>
          <Typography variant="body2" fontWeight={700}>{t("Đã chọn {0}/4 hồ sơ để so sánh", compareIds.length)}</Typography>
          {compareIds.length < 2 && <Typography variant="caption" color="text.secondary">{t("Chọn thêm ít nhất 1 hồ sơ")}</Typography>}
          <Box sx={{ flex: 1 }} />
          <Button size="small" onClick={() => setCompareIds([])}>{t("Bỏ chọn")}</Button>
          <Button size="small" variant="contained" color="secondary" startIcon={<CompareArrowsIcon />}
            disabled={compareIds.length < 2} component={Link}
            href={`/positions/${positionId}/compare?ids=${compareIds.join(',')}`}>{t("So sánh song song")}</Button>
        </Box>
      )}

      <Alert severity="info" sx={{ mb: 3 }}>
        {t("Cách đọc danh sách: điểm một phần chỉ tính trên phần trọng số đã có bằng chứng (cột Độ phủ), chưa phải điểm cuối. Ô chọn ở đầu mỗi dòng chỉ dùng để chọn hồ sơ đã Shortlist khi chia sẻ cho Hiring Manager. Mở rộng từng dòng để xem kết quả theo từng tiêu chí.")}
      </Alert>

      <ApplicantCards {...listProps} />
      <RankingTable {...listProps} onSelectAllVisible={handleSelectAllVisible} />
      </>}

      <ShareShortlistDialog open={shareDialogOpen} onClose={() => setShareDialogOpen(false)} positionId={positionId}
        selected={rankingItems.filter(i => selectedIds.has(i.application_id))}
        onShared={() => {
          setShareDialogOpen(false);
          setSelectedIds(new Set());
          notify(t("Đã chia sẻ shortlist. Hiring Manager có thể xem trong mục Shortlist."));
        }} />
      {overrideGate.dialog}
      <ExportReportDialog open={exportOpen} onClose={() => setExportOpen(false)} positionId={positionId}
        selectedIds={compareIds} />
      <BatchCandidateEmailDialog
        open={batchEmailOpen}
        candidates={rankingItems.map(item => ({
          application_id: item.application_id,
          candidate_name: item.candidate_name || t("Chưa trích xuất tên"),
          application_status: item.application_status,
          matching_score: item.matching_score,
        }))}
        initialSelectedIds={Array.from(selectedIds)}
        onClose={() => setBatchEmailOpen(false)}
        onDone={() => {
          setBatchEmailOpen(false);
          notify("Đã hoàn tất đợt rà soát thư gửi ứng viên.");
        }}
      />
    </Box>
  );
}
