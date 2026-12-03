'use client';

/** The ranking as a table on wide screens; a row expands to the per-criterion results. */
import * as React from 'react';
import Link from 'next/link';
import {
  Box, Button, Checkbox, Chip, IconButton, LinearProgress, Paper, Table, TableBody, TableCell, TableContainer, TableHead,
  TableRow, Tooltip, Typography,
} from '@mui/material';
import VisibilityIcon from '@mui/icons-material/Visibility';
import BookmarkAddOutlinedIcon from '@mui/icons-material/BookmarkAddOutlined';
import ErrorOutlineIcon from '@mui/icons-material/ErrorOutline';
import ExpandMoreIcon from '@mui/icons-material/ExpandMore';
import ExpandLessIcon from '@mui/icons-material/ExpandLess';
import { useI18n } from '@/i18n/I18nProvider';
import { APPLICATION_STATUSES, isApplicationStatus } from '@/lib/applicationStatus';
import {
  CompareCheckbox, CriterionBreakdown, LOW_COVERAGE_SCORE_COLOR, MatchingStatusBadge, coveragePercent,
  isLowCoverageScore, isPartialScore, scoreColor, type ApplicantListProps,
} from './rankingDisplay';

export default function RankingTable({
  positionId, items, totalCount, selectedIds, onToggleSelect, onSelectAllVisible, expandedIds, onToggleExpanded,
  compareIds, onToggleCompare, onToggleShortlist, onOpen,
}: ApplicantListProps & { onSelectAllVisible: () => void }) {
  const { t } = useI18n();
  return (
    <TableContainer component={Paper} sx={{ display: { xs: 'none', md: 'block' }, borderRadius: 2, boxShadow: '0 1px 3px rgba(0,0,0,0.05)', maxHeight: '72vh' }}>
      <Table stickyHeader aria-label={t("Danh sách ưu tiên ứng viên")}>
        <TableHead>
          <TableRow>
            <TableCell padding="checkbox" width="40">
              <Tooltip title={t("Chọn tất cả hồ sơ Shortlist đang hiển thị để chia sẻ")}>
                <span>
                  <Checkbox
                    inputProps={{ 'aria-label': t("Chọn tất cả hồ sơ shortlist đang hiển thị") }}
                    checked={items.filter(i => i.is_shortlisted).length > 0 && items.filter(i => i.is_shortlisted).every(i => selectedIds.has(i.application_id))}
                    indeterminate={selectedIds.size > 0 && !items.filter(i => i.is_shortlisted).every(i => selectedIds.has(i.application_id))}
                    onChange={onSelectAllVisible}
                    disabled={items.filter(i => i.is_shortlisted).length === 0}
                  />
                </span>
              </Tooltip>
            </TableCell>
            <TableCell width="70">{t("Thứ hạng")}</TableCell>
            <TableCell>{t("Ứng viên")}</TableCell>
            <TableCell width="170">{t("Nhóm matching")}</TableCell>
            <TableCell width="110" align="center">{t("Điểm")}</TableCell>
            <TableCell width="160">{t("Độ phủ")}</TableCell>
            <TableCell width="100" align="center">Shortlist</TableCell>
            <TableCell width="100" align="right">Xem</TableCell>
          </TableRow>
        </TableHead>
        <TableBody>
          {items.length === 0 ? (
            <TableRow>
              <TableCell colSpan={8} align="center" sx={{ py: 8, color: 'text.secondary' }}>
                {totalCount === 0
                  ? t("Chưa có hồ sơ nào được đánh giá. Tải CV lên và nhấn \"Chạy đánh giá & xếp hạng\" để xem danh sách.")
                  : t("Không có hồ sơ nào phù hợp bộ lọc.")}
              </TableCell>
            </TableRow>
          ) : (
            items.map((item) => (
              <React.Fragment key={item.application_id}>
              <TableRow hover selected={selectedIds.has(item.application_id)}>
                <TableCell padding="checkbox">
                  <Tooltip title={item.is_shortlisted ? t("Chọn hồ sơ để chia sẻ shortlist") : t("Chỉ chọn được hồ sơ đã Shortlist để chia sẻ cho Hiring Manager")}>
                    <span>
                      <Checkbox
                        inputProps={{ 'aria-label': t("Chọn hồ sơ {0} để chia sẻ", item.candidate_name || t("ứng viên")) }}
                        checked={selectedIds.has(item.application_id)}
                        disabled={!item.is_shortlisted}
                        onChange={() => onToggleSelect(item.application_id)}
                      />
                    </span>
                  </Tooltip>
                </TableCell>
                <TableCell>
                  <Typography
                    variant="h4"
                    sx={{
                      fontSize: 20,
                      fontWeight: 'bold',
                      color: item.rank_number ? 'primary.main' : 'text.disabled',
                    }}
                  >
                    {item.rank_number ?? '—'}
                  </Typography>
                </TableCell>
                <TableCell>
                  <Typography variant="body2" fontWeight={500}>
                    {item.candidate_name || t("Chưa trích xuất tên")}
                  </Typography>
                  <Box sx={{ display: 'flex', gap: 0.5, mt: 0.5, flexWrap: 'wrap' }}>
                    {item.application_status && isApplicationStatus(item.application_status) && <Chip label={t(APPLICATION_STATUSES[item.application_status].label)} size="small" sx={{ height: 20, fontSize: 10 }} />}
                    {item.file_processing_status === 'NEEDS_HR_REVIEW' && (
                      <Chip
                        label={t("Cần HR xử lý CV")}
                        size="small"
                        icon={<ErrorOutlineIcon fontSize="small" />}
                        sx={{ height: 20, fontSize: 10, backgroundColor: '#FECDCA', color: 'error.main' }}
                      />
                    )}
                    {item.has_duplicate_warning && (
                      <Chip
                        label={t("Hồ sơ trùng lặp")}
                        size="small"
                        icon={<ErrorOutlineIcon fontSize="small" />}
                        sx={{ height: 20, fontSize: 10, backgroundColor: '#FEF0C7', color: 'warning.main' }}
                      />
                    )}
                    {item.evidence_coverage != null && item.evidence_coverage < 0.7 && (
                      <Chip
                        label={t("Chưa đủ dữ liệu để xếp hạng ổn định")}
                        size="small"
                        icon={<ErrorOutlineIcon fontSize="small" />}
                        sx={{ height: 20, fontSize: 10, backgroundColor: '#FFFAEB', color: 'warning.main' }}
                      />
                    )}
                    {item.file_processing_status === 'PROCESSING' && (
                      <Chip label={t("Đang xử lý")} size="small" sx={{ height: 20, fontSize: 10 }} />
                    )}
                  </Box>
                  <CompareCheckbox item={item} compareIds={compareIds} onToggle={onToggleCompare} />
                </TableCell>
                <TableCell><MatchingStatusBadge item={item} /></TableCell>
                <TableCell align="center">
                  {item.matching_score === null || item.matching_score === undefined ? (
                    <Typography variant="h4" sx={{ fontSize: 20, fontWeight: 'bold', color: 'text.disabled' }}>—</Typography>
                  ) : (
                    <Tooltip title={isLowCoverageScore(item)
                      ? t("Chưa so sánh được điểm: chỉ tính trên {0}% trọng số tiêu chí đã có bằng chứng.", coveragePercent(item))
                      : isPartialScore(item)
                      ? t("Điểm một phần: chỉ tính trên {0}% trọng số tiêu chí đã có bằng chứng, chưa phải điểm cuối.", coveragePercent(item))
                      : t("Điểm cuối: đã tính trên toàn bộ trọng số tiêu chí.")}>
                      <Box>
                        <Typography
                          variant="h4"
                          sx={{
                            fontSize: 20,
                            fontWeight: 'bold',
                            color: isLowCoverageScore(item) ? LOW_COVERAGE_SCORE_COLOR
                              : isPartialScore(item) ? 'warning.main' : scoreColor(item.matching_score),
                          }}
                        >
                          {`${item.matching_score}%`}
                        </Typography>
                        {isPartialScore(item) && (
                          <Typography variant="caption" sx={{ display: 'block', color: 'warning.main', fontWeight: 700 }}>
                            {isLowCoverageScore(item) ? t("chưa đủ bằng chứng") : t("một phần")}
                          </Typography>
                        )}
                      </Box>
                    </Tooltip>
                  )}
                </TableCell>
                <TableCell>
                  <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                    <Box sx={{ flex: 1 }}>
                      <LinearProgress
                        variant="determinate"
                        value={coveragePercent(item)}
                        sx={{
                          height: 8,
                          borderRadius: 4,
                          backgroundColor: '#F2F4F7',
                          '& .MuiLinearProgress-bar': {
                            backgroundColor:
                              (item.evidence_coverage ?? 0) >= 0.7 ? 'success.main'
                              : (item.evidence_coverage ?? 0) >= 0.5 ? 'warning.main'
                              : 'secondary.main',
                            borderRadius: 4,
                          },
                        }}
                      />
                    </Box>
                    <Typography variant="caption" sx={{ minWidth: 36, textAlign: 'right' }}>
                      {item.evidence_coverage !== null && item.evidence_coverage !== undefined
                        ? `${Math.round(item.evidence_coverage * 100)}%`
                        : '—'}
                    </Typography>
                  </Box>
                </TableCell>
                <TableCell align="center">
                  <Tooltip title={item.is_shortlisted ? t("Bỏ shortlist") : (item.application_status === 'IN_REVIEW' || item.application_status === 'NEW') ? t("Thêm vào Shortlist") : t("Chỉ thêm Shortlist khi hồ sơ ở vòng sàng lọc")}>
                    <span><IconButton
                      color={item.is_shortlisted ? "secondary" : "default"}
                      onClick={(e) => {
                        e.preventDefault();
                        onToggleShortlist(item);
                      }}
                      size="small"
                      aria-label={item.is_shortlisted ? t("Bỏ shortlist") : t("Thêm vào shortlist")}
                      disabled={!item.is_shortlisted && item.application_status !== 'IN_REVIEW' && item.application_status !== 'NEW'}
                    >
                      <BookmarkAddOutlinedIcon fontSize="small" />
                    </IconButton></span>
                  </Tooltip>
                </TableCell>
                <TableCell align="right">
                  <Tooltip title={expandedIds.has(item.application_id) ? t("Thu gọn chi tiết tiêu chí") : t("Xem kết quả theo từng tiêu chí")}>
                    <IconButton
                      onClick={() => onToggleExpanded(item.application_id)}
                      aria-label={t("Chi tiết tiêu chí của {0}", item.candidate_name || t("ứng viên"))}
                      aria-expanded={expandedIds.has(item.application_id)}
                      size="small"
                      sx={{ color: 'primary.main' }}
                    >
                      {expandedIds.has(item.application_id) ? <ExpandLessIcon /> : <ExpandMoreIcon />}
                    </IconButton>
                  </Tooltip>
                  <Tooltip title={t("Xem chi tiết & đối chiếu bằng chứng")}>
                    <IconButton
                      component={Link}
                      href={`/positions/${positionId}/applicants/${item.application_id}`}
                      onClick={onOpen}
                      aria-label={t("Xem chi tiết hồ sơ {0}", item.candidate_name || t("ứng viên"))}
                      sx={{ color: 'primary.main' }}
                    >
                      <VisibilityIcon />
                    </IconButton>
                  </Tooltip>
                </TableCell>
              </TableRow>
              {expandedIds.has(item.application_id) && (
                <TableRow>
                  <TableCell colSpan={8} sx={{ backgroundColor: '#F9FAFB', py: 2 }}>
                    <CriterionBreakdown item={item} />
                    <Button
                      component={Link}
                      href={`/positions/${positionId}/applicants/${item.application_id}`}
                      onClick={onOpen}
                      size="small"
                      sx={{ mt: 1.5 }}
                    >
                      {t("Mở hồ sơ để đối chiếu bằng chứng")}
                    </Button>
                  </TableCell>
                </TableRow>
              )}
              </React.Fragment>
            ))
          )}
        </TableBody>
      </Table>
    </TableContainer>
  );
}
