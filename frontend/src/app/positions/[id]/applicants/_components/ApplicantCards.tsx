'use client';

/** The applications as cards, for narrow screens where the table would scroll sideways. */
import Link from 'next/link';
import { Box, Button, Card, CardContent, Checkbox, Chip, FormControlLabel, Paper, Typography } from '@mui/material';
import ExpandMoreIcon from '@mui/icons-material/ExpandMore';
import ExpandLessIcon from '@mui/icons-material/ExpandLess';
import { useI18n } from '@/i18n/I18nProvider';
import { APPLICATION_STATUSES, isApplicationStatus } from '@/lib/applicationStatus';
import {
  CompareCheckbox, CriterionBreakdown, LOW_COVERAGE_SCORE_COLOR, MatchingStatusBadge, canShortlist, coveragePercent,
  isLowCoverageScore, isPartialScore, type ApplicantListProps,
} from './rankingDisplay';

export default function ApplicantCards({
  positionId, items, totalCount, selectedIds, onToggleSelect, expandedIds, onToggleExpanded, compareIds, onToggleCompare,
  onToggleShortlist, onOpen,
}: ApplicantListProps) {
  const { t } = useI18n();
  return (
    <Box sx={{ display: { xs: 'grid', md: 'none' }, gap: 2 }}>
      {items.length === 0 ? (
        <Paper sx={{ p: 4, textAlign: 'center', color: 'text.secondary' }}>
          {totalCount === 0 ? t("Chưa có hồ sơ nào. Tải CV lên để bắt đầu.") : t("Không có hồ sơ nào phù hợp bộ lọc.")}
        </Paper>
      ) : items.map(item => (
        <Card key={item.application_id} sx={{ border: '1px solid #E9EEF4' }}>
          <CardContent>
            <Box sx={{ display: 'flex', alignItems: 'flex-start', justifyContent: 'space-between', gap: 1 }}>
              <Box><Typography variant="subtitle1" fontWeight={700} color="#0A2B57">{item.candidate_name || t("Chưa trích xuất tên")}</Typography>
                <Typography variant="caption" color="text.secondary">{t("Thứ hạng: ")}{item.rank_number ?? '—'} · {item.application_status && isApplicationStatus(item.application_status) ? t(APPLICATION_STATUSES[item.application_status].label) : t("Chưa rõ trạng thái")}</Typography></Box>
              <MatchingStatusBadge item={item} />
            </Box>
            <Box sx={{ display: 'flex', gap: 1, flexWrap: 'wrap', mt: 1.5 }}>
              {item.file_processing_status === 'NEEDS_HR_REVIEW' && <Chip size="small" color="error" variant="outlined" label={t("Cần HR xử lý CV")} />}
              {item.has_duplicate_warning && <Chip size="small" color="warning" variant="outlined" label={t("Hồ sơ trùng lặp")} />}
              {item.evidence_coverage != null && item.evidence_coverage < 0.7 && <Chip size="small" color="warning" variant="outlined" label={t("Độ phủ thấp — cần xác minh")} />}
            </Box>
            {/* component="div": a Chip renders a <div>, which is not allowed inside <p>. */}
            <Typography component="div" variant="body2" sx={{ mt: 1.5 }}>{t("Điểm: ")}<strong style={isLowCoverageScore(item) ? { color: LOW_COVERAGE_SCORE_COLOR } : undefined}>{item.matching_score == null ? '—' : `${item.matching_score}%`}</strong>{isPartialScore(item) && <Chip size="small" label={isLowCoverageScore(item) ? t("chưa đủ bằng chứng") : t("một phần")} sx={{ height: 20, fontSize: 10, ml: 0.5, backgroundColor: '#FFFAEB', color: 'warning.main', fontWeight: 700 }} />}{t("· Độ phủ: ")}<strong>{item.evidence_coverage == null ? '—' : `${Math.round(item.evidence_coverage * 100)}%`}</strong></Typography>
            {isLowCoverageScore(item) && (
              <Typography variant="caption" sx={{ display: 'block', color: 'warning.main', mt: 0.5 }}>
                {t("Chưa so sánh được điểm: chỉ tính trên {0}% trọng số tiêu chí đã có bằng chứng.", coveragePercent(item))}
              </Typography>
            )}
            <Button size="small" onClick={() => onToggleExpanded(item.application_id)} endIcon={expandedIds.has(item.application_id) ? <ExpandLessIcon fontSize="small" /> : <ExpandMoreIcon fontSize="small" />} sx={{ mt: 0.5, px: 0.5 }}>{t("Chi tiết tiêu chí")}</Button>
            {expandedIds.has(item.application_id) && <Box sx={{ mt: 1 }}><CriterionBreakdown item={item} /></Box>}
            <CompareCheckbox item={item} compareIds={compareIds} onToggle={onToggleCompare} />
            {item.is_shortlisted && <FormControlLabel sx={{ display: 'flex', mt: 0.5 }} control={<Checkbox checked={selectedIds.has(item.application_id)} onChange={() => onToggleSelect(item.application_id)} />} label={t("Chọn để chia sẻ")} />}
            {!item.is_shortlisted && <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mt: 0.5 }}>{t("Chuyển hồ sơ sang Shortlist để chọn chia sẻ cho Hiring Manager.")}</Typography>}
            <Box sx={{ display: 'flex', gap: 1, flexWrap: 'wrap', mt: 1.5 }}>
              <Button component={Link} href={`/positions/${positionId}/applicants/${item.application_id}`} onClick={onOpen} variant="outlined" size="small">{t("Xem chi tiết")}</Button>
              {canShortlist(item) && <Button size="small" onClick={() => onToggleShortlist(item)}>{item.is_shortlisted ? t("Bỏ shortlist") : t("Thêm vào shortlist")}</Button>}
            </Box>
          </CardContent>
        </Card>
      ))}
    </Box>
  );
}
