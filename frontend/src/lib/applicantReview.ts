import type { RankingItem } from '@/types';
import { WORK_CONCEPT_LABELS } from './workVocabulary';

/**
 * Độ phủ thấp hơn ngưỡng đang áp dụng.
 *
 * Ngưỡng **không** được viết lại ở đây: API trả nó cùng từng dòng
 * (`coverage_threshold`, lấy từ `settings.MIN_EVIDENCE_COVERAGE`). Một bản sao
 * 0.7 trong giao diện là đủ để màn hình nói "đủ điều kiện" trong khi backend từ
 * chối xếp hạng — chỉ cần ai đó đổi biến môi trường.
 *
 * Trả `false` khi thiếu một trong hai số: không biết ngưỡng thì không được đoán
 * là "thấp".
 */
export function isLowCoverage(coverage: number | null | undefined, threshold: number | null | undefined) {
  if (coverage == null || threshold == null) return false;
  return coverage < threshold;
}

/**
 * Applications still in the screening stage. Everything else (rejected,
 * interviewed, offered) is history, not work left to do, so the queue chips and
 * their counts ignore it. Mirrors `SCREENING_APPLICATION_STATUSES` in
 * backend/app/services/workspace.py.
 */
export const SCREENING_STATUSES = ['NEW', 'IN_REVIEW', 'SHORTLIST'];

export type ApplicantQueue =
  | 'ALL'
  | 'SHORTLIST'
  | 'FILE_REVIEW'
  | 'DUPLICATE'
  | 'NEEDS_VERIFICATION'
  | 'POSSIBLE_MISMATCH'
  | 'NOT_ASSESSED'
  //: CV không trích xuất được chữ. Khác NEEDS_VERIFICATION: không có bằng chứng
  //: nào để xác minh, việc cần làm là xin lại CV (nút "Xử lý lại CV").
  | 'CV_UNREADABLE'
  | 'MEETS_MANDATORY'
  //: Hồ sơ máy đã chấm tự tin và HR nên kiểm lại. Không phải việc tồn đọng —
  //: đây là mẫu hiệu chuẩn, để một kết luận tự tin mà sai không lặp lại trên
  //: mọi CV tương tự mà không ai biết.
  | 'CALIBRATION';

export type ApplicantSort = 'REVIEW_PRIORITY' | 'RANK' | 'SCORE_DESC' | 'COVERAGE_ASC' | 'NEWEST';

export interface ApplicantNavigationContext {
  positionId: string;
  queue: ApplicantQueue;
  sort: ApplicantSort;
  search: string;
  applicationIds: string[];
  storedAt: number;
  /** Where the list was scrolled to, so returning from a profile lands in place. */
  scrollY?: number;
}

export const APPLICANT_QUEUES: ApplicantQueue[] = [
  'ALL',
  'SHORTLIST',
  'FILE_REVIEW',
  'DUPLICATE',
  'NEEDS_VERIFICATION',
  'POSSIBLE_MISMATCH',
  'NOT_ASSESSED',
  'CV_UNREADABLE',
  'MEETS_MANDATORY',
  'CALIBRATION',
];

/**
 * Vietnamese labels shared by the filter chips, the result summary and the
 * Dashboard work queue (see lib/workVocabulary.ts). One wording per concept.
 */
export const APPLICANT_QUEUE_LABELS: Record<ApplicantQueue, string> = {
  ALL: 'Tất cả',
  SHORTLIST: WORK_CONCEPT_LABELS.SHORTLIST,
  FILE_REVIEW: WORK_CONCEPT_LABELS.FILE_REVIEW,
  NEEDS_VERIFICATION: WORK_CONCEPT_LABELS.NEEDS_VERIFICATION,
  DUPLICATE: WORK_CONCEPT_LABELS.DUPLICATE,
  POSSIBLE_MISMATCH: WORK_CONCEPT_LABELS.POSSIBLE_MISMATCH,
  NOT_ASSESSED: WORK_CONCEPT_LABELS.NOT_ASSESSED,
  CV_UNREADABLE: WORK_CONCEPT_LABELS.CV_UNREADABLE,
  MEETS_MANDATORY: WORK_CONCEPT_LABELS.MEETS_MANDATORY,
  CALIBRATION: 'Kiểm lại chất lượng chấm',
};

export const APPLICANT_SORTS: ApplicantSort[] = [
  'REVIEW_PRIORITY',
  'RANK',
  'SCORE_DESC',
  'COVERAGE_ASC',
  'NEWEST',
];

/**
 * Queue codes in URLs are UPPER_SNAKE (`?queue=FILE_REVIEW`). Work-queue deep
 * links used to be emitted lower-case, and older links may still be in
 * bookmarks, so accept both rather than dropping the filter on the floor.
 */
export function normalizeApplicantQueue(value: string | null | undefined): ApplicantQueue | null {
  if (!value) return null;
  const candidate = value.trim().toUpperCase();
  return (APPLICANT_QUEUES as string[]).includes(candidate) ? (candidate as ApplicantQueue) : null;
}

export function isApplicantQueue(value: string | null | undefined): value is ApplicantQueue {
  return normalizeApplicantQueue(value) !== null;
}

export function isApplicantSort(value: string | null | undefined): value is ApplicantSort {
  return !!value && APPLICANT_SORTS.includes(value as ApplicantSort);
}

export function inScreening(status?: string) {
  return SCREENING_STATUSES.includes(status || '');
}

export function needsVerification(item: RankingItem) {
  // Never-assessed rows have no score to verify. They belong to the
  // "not assessed" queue only; counting them here made one application show up
  // in two queues and made the dashboard figure impossible to reconcile.
  if (!item.matching_status || item.matching_status === 'NOT_ASSESSED') return false;
  // CV không đọc được không phải việc "xác minh bằng chứng": không có bằng
  // chứng nào để xác minh. Cùng luật với `workspace._needs_verification`.
  if (item.matching_status === 'CV_UNREADABLE') return false;
  // `needs_verification` đã do backend tính bằng ngưỡng đang hiệu lực, nên
  // không so lại với một bản sao 0.7 ở đây. Cờ trạng thái giữ lại cho payload
  // cũ chưa có cờ kia.
  return Boolean(item.needs_verification || item.matching_status === 'NEEDS_HR_VERIFICATION');
}

/** A row that was never assessed has no rank, whatever the queue says. */
export function isAssessed(item: RankingItem) {
  return Boolean(item.matching_status && item.matching_status !== 'NOT_ASSESSED');
}

export function matchesApplicantQueue(item: RankingItem, queue: ApplicantQueue) {
  if (queue === 'ALL') return true;
  if (!inScreening(item.application_status)) return false;
  switch (queue) {
    case 'SHORTLIST':
      return item.application_status === 'SHORTLIST';
    case 'FILE_REVIEW':
      return item.file_processing_status === 'NEEDS_HR_REVIEW';
    case 'DUPLICATE':
      return Boolean(item.has_duplicate_warning);
    case 'NEEDS_VERIFICATION':
      return needsVerification(item);
    case 'POSSIBLE_MISMATCH':
      return Boolean(item.has_mismatch || item.matching_status === 'POSSIBLE_MISMATCH');
    case 'NOT_ASSESSED':
      return !item.matching_status || item.matching_status === 'NOT_ASSESSED';
    case 'CV_UNREADABLE':
      return item.matching_status === 'CV_UNREADABLE';
    case 'MEETS_MANDATORY':
      return item.matching_status === 'MEETS_MANDATORY' && !item.has_mismatch && !needsVerification(item);
    case 'CALIBRATION':
      // Cờ do backend tính (`is_calibration_candidate`), không tính lại ở đây:
      // luật chọn mẫu phải là một, không phải hai bản gần giống nhau.
      return Boolean(item.is_calibration_candidate);
    default:
      return true;
  }
}

export function applicantQueueCounts(items: RankingItem[]) {
  const counts = Object.fromEntries(APPLICANT_QUEUES.map(queue => [queue, 0])) as Record<ApplicantQueue, number>;
  items.forEach(item => {
    counts.ALL += 1;
    APPLICANT_QUEUES.slice(1).forEach(queue => {
      if (matchesApplicantQueue(item, queue)) counts[queue] += 1;
    });
  });
  return counts;
}

function reviewPriority(item: RankingItem) {
  if (!inScreening(item.application_status)) return 6;
  if (item.file_processing_status === 'NEEDS_HR_REVIEW') return 0;
  // CV hỏng cần một bản khác trước khi bất cứ ai chấm được — xếp ngang việc file.
  if (item.matching_status === 'CV_UNREADABLE') return 0;
  if (item.has_duplicate_warning) return 1;
  if (needsVerification(item)) return 2;
  if (item.has_mismatch || item.matching_status === 'POSSIBLE_MISMATCH') return 3;
  if (!item.matching_status || item.matching_status === 'NOT_ASSESSED') return 4;
  return 5;
}

function compareNullableNumber(a: number | null | undefined, b: number | null | undefined, direction: 'asc' | 'desc') {
  if (a == null && b == null) return 0;
  if (a == null) return 1;
  if (b == null) return -1;
  return direction === 'asc' ? a - b : b - a;
}

export function sortApplicantItems(items: RankingItem[], sort: ApplicantSort) {
  return [...items].sort((a, b) => {
    let result = 0;
    switch (sort) {
      case 'REVIEW_PRIORITY':
        result = reviewPriority(a) - reviewPriority(b)
          || compareNullableNumber(a.rank_number, b.rank_number, 'asc')
          || compareNullableNumber(a.matching_score, b.matching_score, 'desc');
        break;
      case 'RANK':
        result = compareNullableNumber(a.rank_number, b.rank_number, 'asc')
          || compareNullableNumber(a.matching_score, b.matching_score, 'desc');
        break;
      case 'SCORE_DESC':
        result = compareNullableNumber(a.matching_score, b.matching_score, 'desc')
          || compareNullableNumber(a.rank_number, b.rank_number, 'asc');
        break;
      case 'COVERAGE_ASC':
        result = compareNullableNumber(a.evidence_coverage, b.evidence_coverage, 'asc')
          || compareNullableNumber(a.matching_score, b.matching_score, 'desc');
        break;
      case 'NEWEST':
        result = String(b.created_at || '').localeCompare(String(a.created_at || ''))
          || compareNullableNumber(a.rank_number, b.rank_number, 'asc');
        break;
    }
    return result || String(a.candidate_name || '').localeCompare(String(b.candidate_name || ''));
  });
}

/**
 * Lọc theo bằng chứng, không chỉ theo tên. HR thường hỏi "hồ sơ nào thiếu bằng
 * chứng cho tiêu chí này" hoặc "hồ sơ nào đang chờ tôi xác minh quá 3 ngày", nên
 * hai câu hỏi đó phải bấm được thay vì tự dò từng hồ sơ.
 */
export type ApplicantCriterionOutcome = 'ALL' | 'MISSING' | 'UNCLEAR' | 'NO_MATCH' | 'MATCH';

export interface ApplicantCriteriaFilter {
  /** `null` = mọi tiêu chí; ngược lại là `criterion_id` của bộ tiêu chí đang dùng. */
  criterionId: string | null;
  outcome: ApplicantCriterionOutcome;
  /** `null` = không lọc theo thời gian chờ; `0` = mọi hồ sơ đang chờ xác minh. */
  verificationWaitingDays: number | null;
}

export const DEFAULT_APPLICANT_CRITERIA_FILTER: ApplicantCriteriaFilter = {
  criterionId: null,
  outcome: 'ALL',
  verificationWaitingDays: null,
};

export const APPLICANT_CRITERION_OUTCOMES: ApplicantCriterionOutcome[] = ['ALL', 'MISSING', 'UNCLEAR', 'NO_MATCH', 'MATCH'];

export const APPLICANT_CRITERION_OUTCOME_LABELS: Record<ApplicantCriterionOutcome, string> = {
  ALL: 'Mọi kết quả',
  MISSING: 'Thiếu bằng chứng',
  UNCLEAR: 'Chưa rõ',
  NO_MATCH: 'Chưa đáp ứng',
  MATCH: 'Đã đáp ứng',
};

export function hasApplicantCriteriaFilter(filter: ApplicantCriteriaFilter) {
  return filter.criterionId !== null || filter.verificationWaitingDays !== null;
}

/**
 * "Thiếu bằng chứng" gồm cả hồ sơ chưa có kết quả cho tiêu chí đó (kể cả hồ sơ chưa
 * được đánh giá) và kết quả còn phải xác minh — đó mới là việc HR phải làm.
 */
function criterionLacksEvidence(item: RankingItem, criterionId: string) {
  const result = (item.criterion_results || []).find(candidate => candidate.criterion_id === criterionId);
  if (!result) return true;
  return result.outcome === 'UNCLEAR' || Boolean(result.requires_verification);
}

export function matchesApplicantCriteriaFilter(item: RankingItem, filter: ApplicantCriteriaFilter, now: Date = new Date()) {
  if (filter.verificationWaitingDays !== null) {
    if (!needsVerification(item)) return false;
    if (filter.verificationWaitingDays > 0) {
      const waiting = daysWaiting(item.created_at, now);
      // Không biết ngày tạo thì không được coi là "đã chờ quá N ngày".
      if (waiting === null || waiting < filter.verificationWaitingDays) return false;
    }
  }
  if (filter.criterionId) {
    const result = (item.criterion_results || []).find(candidate => candidate.criterion_id === filter.criterionId);
    switch (filter.outcome) {
      case 'MISSING':
        if (!criterionLacksEvidence(item, filter.criterionId)) return false;
        break;
      case 'UNCLEAR':
        if (result?.outcome !== 'UNCLEAR') return false;
        break;
      case 'NO_MATCH':
        if (result?.outcome !== 'NO_MATCH') return false;
        break;
      case 'MATCH':
        if (!(result?.outcome === 'MATCH' || result?.outcome === 'STRONG_MATCH')) return false;
        break;
      default:
        break;
    }
  }
  return true;
}

export function filterAndSortApplicantItems(
  items: RankingItem[],
  queue: ApplicantQueue,
  search: string,
  sort: ApplicantSort,
  criteria: ApplicantCriteriaFilter = DEFAULT_APPLICANT_CRITERIA_FILTER,
  now: Date = new Date(),
) {
  const normalizedSearch = search.trim().toLowerCase();
  const filtered = items.filter(item => {
    if (!matchesApplicantQueue(item, queue)) return false;
    if (!matchesApplicantCriteriaFilter(item, criteria, now)) return false;
    return !normalizedSearch || String(item.candidate_name || '').toLowerCase().includes(normalizedSearch);
  });
  return sortApplicantItems(filtered, sort);
}

/** Query string for a ranking URL, omitting defaults so links stay readable. */
export function applicantSearchParams(queue: ApplicantQueue, sort: ApplicantSort, search: string) {
  const params = new URLSearchParams();
  if (queue !== 'ALL') params.set('queue', queue);
  if (sort !== 'RANK' || (queue !== 'ALL' && queue !== 'SHORTLIST')) params.set('sort', sort);
  if (search.trim()) params.set('q', search.trim());
  return params;
}

/** Ranking URL that carries the browse context, used by every link into a profile. */
export function applicantListHref(positionId: string, queue: ApplicantQueue, sort: ApplicantSort, search: string) {
  const query = applicantSearchParams(queue, sort, search).toString();
  return `/positions/${positionId}/applicants${query ? `?${query}` : ''}`;
}

/** Profile URL that keeps the queue/sort/search context in the URL itself. */
export function applicantProfileHref(positionId: string, applicationId: string, queue: ApplicantQueue, sort: ApplicantSort, search: string) {
  const query = applicantSearchParams(queue, sort, search).toString();
  return `/positions/${positionId}/applicants/${applicationId}${query ? `?${query}` : ''}`;
}

/** Read queue/sort/search from a profile URL so a deep link keeps its filter. */
export function readApplicantSearchParams(search: string) {
  const params = new URLSearchParams(search);
  return {
    queue: normalizeApplicantQueue(params.get('queue')),
    sort: isApplicantSort(params.get('sort')) ? (params.get('sort') as ApplicantSort) : null,
    search: params.get('q') || '',
  };
}

export function applicantNavigationKey(positionId: string) {
  return `hra-applicant-navigation:${positionId}`;
}

export function storeApplicantNavigation(context: ApplicantNavigationContext) {
  try {
    window.sessionStorage.setItem(applicantNavigationKey(context.positionId), JSON.stringify(context));
  } catch {
    // Navigation context is an enhancement; the list remains available without it.
  }
}

export function readApplicantNavigation(positionId: string): ApplicantNavigationContext | null {
  try {
    const raw = window.sessionStorage.getItem(applicantNavigationKey(positionId));
    if (!raw) return null;
    const parsed = JSON.parse(raw) as ApplicantNavigationContext;
    if (parsed.positionId !== positionId || !Array.isArray(parsed.applicationIds)) return null;
    return {
      ...parsed,
      queue: normalizeApplicantQueue(parsed.queue) || 'ALL',
      sort: isApplicantSort(parsed.sort) ? parsed.sort : 'RANK',
      search: parsed.search || '',
      scrollY: typeof parsed.scrollY === 'number' && parsed.scrollY > 0 ? parsed.scrollY : 0,
    };
  } catch {
    return null;
  }
}

/**
 * Bounded rendering window for long applicant queues. Returns the slice that is
 * mounted plus whether more rows exist; it never changes order or ranks.
 */
export function windowApplicantItems<T>(items: T[], limit: number, step = 50) {
  const safeLimit = Math.max(step, Math.floor(limit / step) * step);
  return { visible: items.slice(0, safeLimit), hasMore: items.length > safeLimit, nextLimit: safeLimit + step, total: items.length };
}

/**
 * How long an application has been waiting, in whole days.
 * Returns null when the timestamp is missing or unparseable, so the UI can stay
 * silent instead of inventing "0 ngày" for rows it knows nothing about.
 */
export function daysWaiting(createdAt: string | null | undefined, now: Date = new Date()) {
  if (!createdAt) return null;
  const started = new Date(createdAt).getTime();
  if (Number.isNaN(started)) return null;
  const elapsed = now.getTime() - started;
  if (elapsed < 0) return null;
  return Math.floor(elapsed / 86_400_000);
}

/** Waiting long enough to deserve a prompt, but never a reason to reorder ranks. */
export const WAITING_ATTENTION_DAYS = 7;
