'use client';

/** How a ranked application is shown: score colours, matching badge, per-criterion results, compare box. */
import { Box, Checkbox, Chip, FormControlLabel, Tooltip, Typography } from '@mui/material';
import { useI18n } from '@/i18n/I18nProvider';
import StatusBadge from '@/components/common/StatusBadge';
import type { RankingItem } from '@/types';

const OUTCOME_META: Record<string, { label: string; color: string }> = {
  STRONG_MATCH: { label: 'Đáp ứng tốt', color: '#067647' },
  MATCH: { label: 'Đáp ứng', color: '#0A2B57' },
  UNCLEAR: { label: 'Chưa rõ', color: '#B54708' },
  NO_MATCH: { label: 'Chưa đáp ứng', color: '#C72127' },
};

export const MAX_COMPARE = 4;

const inScreening = (status?: string) => ['NEW', 'IN_REVIEW', 'SHORTLIST'].includes(status || '');

/** A score is only final once every rubric weight has clear evidence. */
export const isPartialScore = (item: RankingItem) =>
  item.matching_score != null && item.evidence_coverage != null && item.evidence_coverage < 1;

/** Below this coverage the score rests on too few criteria to compare candidates
 * (e.g. 90% on 23% of the rubric would look better than 89% on 88%). */
export const LOW_COVERAGE = 0.7;
export const isLowCoverageScore = (item: RankingItem) =>
  item.matching_score != null && item.evidence_coverage != null && item.evidence_coverage < LOW_COVERAGE;
export const LOW_COVERAGE_SCORE_COLOR = '#98A2B3';

export const coveragePercent = (item: RankingItem) => Math.round((item.evidence_coverage ?? 0) * 100);

export function scoreColor(score: number | null | undefined) {
  if (score === null || score === undefined) return 'text.disabled';
  if (score >= 80) return '#067647';
  if (score >= 60) return '#0A2B57';
  return '#B54708';
}

export function MatchingStatusBadge({ item }: { item: RankingItem }) {
  const { t } = useI18n();
  if (!inScreening(item.application_status)) return <StatusBadge type="app-new" label={t("Ngoài sàng lọc")} />;
  if (item.matching_status === 'NOT_ASSESSED') return <StatusBadge type="app-new" label={t("Chưa có trong xếp hạng")} />;
  if (item.has_mismatch) return <StatusBadge type="match-mismatch" label={t("Có dấu hiệu miss-match")} />;
  if (item.needs_verification) return <StatusBadge type="match-verify" label={t("Cần HR xác minh")} />;
  return <StatusBadge type="match-meets" label={t("Đáp ứng bắt buộc")} />;
}

export function CriterionBreakdown({ item }: { item: RankingItem }) {
  const { t } = useI18n();
  const results = item.criterion_results || [];
  if (!results.length) {
    return <Typography variant="body2" color="text.secondary">{t("Chưa có kết quả theo tiêu chí. Hãy chạy đánh giá để xem chi tiết.")}</Typography>;
  }
  return (
    <Box sx={{ display: 'grid', gap: 0.75 }}>
      {results.map(result => {
        const meta = OUTCOME_META[result.outcome] || OUTCOME_META.UNCLEAR;
        return (
          <Box key={result.criterion_id} sx={{ display: 'flex', alignItems: 'center', gap: 1, flexWrap: 'wrap' }}>
            <Typography variant="body2" fontWeight={600} sx={{ minWidth: 180, flex: '1 1 180px' }}>{result.criterion_name}</Typography>
            <Chip size="small" label={t(result.category === 'MUST_HAVE' ? "Bắt buộc" : "Ưu tiên")} sx={{ height: 20, fontSize: 10, backgroundColor: result.category === 'MUST_HAVE' ? '#FDF2F2' : '#E8F1FC', color: result.category === 'MUST_HAVE' ? 'secondary.dark' : 'primary.main', fontWeight: 600 }} />
            <Typography variant="caption" color="text.secondary">{t("Trọng số {0}%", result.effective_weight ?? '—')}</Typography>
            <Chip size="small" variant="outlined" label={t(meta.label)} sx={{ height: 22, fontSize: 11, fontWeight: 700, color: meta.color, borderColor: meta.color }} />
            <Typography variant="body2" fontWeight={700} sx={{ color: meta.color, minWidth: 44 }}>{result.score == null ? '—' : `${result.score}%`}</Typography>
            {(result.outcome === 'UNCLEAR' || result.requires_verification) && (
              <Typography variant="caption" sx={{ color: 'warning.main' }}>{t("Cần HR xác minh")}</Typography>
            )}
          </Box>
        );
      })}
      {isPartialScore(item) && (
        <Typography variant="caption" sx={{ color: 'warning.main', mt: 0.5 }}>
          {t("Điểm một phần: chỉ tính trên {0}% trọng số tiêu chí đã có bằng chứng, chưa phải điểm cuối.", coveragePercent(item))}
        </Typography>
      )}
    </Box>
  );
}

/** Pick an assessed application for side-by-side comparison (F2.09, at most four). */
export function CompareCheckbox({ item, compareIds, onToggle }: { item: RankingItem; compareIds: string[]; onToggle: (id: string) => void }) {
  const { t } = useI18n();
  const assessed = item.matching_status !== 'NOT_ASSESSED';
  const checked = compareIds.includes(item.application_id);
  const full = !checked && compareIds.length >= MAX_COMPARE;
  return (
    <Tooltip title={!assessed ? t("Hồ sơ chưa được đánh giá nên chưa so sánh được")
      : full ? t("Chỉ so sánh tối đa 4 hồ sơ") : t("Chọn để so sánh song song")}>
      <span>
        <FormControlLabel sx={{ mt: 0.25, '& .MuiFormControlLabel-label': { fontSize: 12 } }}
          control={<Checkbox size="small" checked={checked} disabled={!assessed || full}
            onChange={() => onToggle(item.application_id)}
            inputProps={{ 'aria-label': t("So sánh {0}", item.candidate_name || t("ứng viên")) }} />}
          label={t("So sánh")} />
      </span>
    </Tooltip>
  );
}

/** What the card list and the table need to render and act on the applications. */
export type ApplicantListProps = {
  positionId: string;
  items: RankingItem[];
  /** All applications before filtering, to tell "none yet" from "none match". */
  totalCount: number;
  selectedIds: Set<string>;
  onToggleSelect: (id: string) => void;
  expandedIds: Set<string>;
  onToggleExpanded: (id: string) => void;
  compareIds: string[];
  onToggleCompare: (id: string) => void;
  onToggleShortlist: (item: RankingItem) => void;
  /** Called before opening an application, to remember the list for prev/next navigation. */
  onOpen: () => void;
};

export const canShortlist = (item: RankingItem) =>
  !!item.is_shortlisted || item.application_status === 'IN_REVIEW' || item.application_status === 'NEW';
