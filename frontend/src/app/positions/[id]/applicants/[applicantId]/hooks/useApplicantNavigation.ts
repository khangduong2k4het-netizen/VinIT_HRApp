'use client';

/**
 * Previous / next applicant in the list the reviewer came from (plan 6.5).
 *
 * The list stores its order before opening an applicant. Opened without it (a bookmark, a shared link, a new
 * tab), the list's default order is rebuilt so previous / next still work; only reviewers who may change status
 * can read the ranking. J and K move to the next and previous applicant unless typing or `paused`.
 */
import { useEffect, useState } from 'react';
import { useRouter } from 'next/navigation';
import { useI18n } from '@/i18n/I18nProvider';
import { applicationsApi, assessmentsApi } from '@/lib/api';
import {
  filterAndSortApplicantItems,
  mergeRankingWithApplications,
  readApplicantNavigation,
  storeApplicantNavigation,
  type ApplicantNavigationContext,
} from '@/lib/applicantReview';

export function useApplicantNavigation(positionId: string, applicantId: string, canReview: boolean, paused: boolean) {
  const { t } = useI18n();
  const router = useRouter();
  const [context, setContext] = useState<ApplicantNavigationContext | null>(null);

  useEffect(() => { setContext(readApplicantNavigation(positionId)); }, [positionId, applicantId]);

  useEffect(() => {
    if (!canReview) return;
    const stored = readApplicantNavigation(positionId);
    if (stored && stored.applicationIds.includes(applicantId)) return;
    let cancelled = false;
    Promise.all([assessmentsApi.getLatestRanking(positionId), applicationsApi.listAll(positionId)])
      .then(([rankRes, apps]) => {
        if (cancelled) return;
        const items = filterAndSortApplicantItems(
          mergeRankingWithApplications(rankRes.data || [], apps, t("Chưa trích xuất tên")), 'ALL', '', 'REVIEW_PRIORITY');
        const rebuilt: ApplicantNavigationContext = {
          positionId, queue: 'ALL', sort: 'REVIEW_PRIORITY', search: '',
          applicationIds: items.map(item => item.application_id), storedAt: Date.now(),
        };
        storeApplicantNavigation(rebuilt);
        setContext(rebuilt);
      })
      .catch(() => { /* navigation is optional; the profile itself is already shown */ });
    return () => { cancelled = true; };
  }, [canReview, positionId, applicantId, t]);

  const ids = context?.applicationIds || [];
  const index = ids.indexOf(applicantId);
  const previousId = index > 0 ? ids[index - 1] : undefined;
  const nextId = index >= 0 && index < ids.length - 1 ? ids[index + 1] : undefined;

  // Keyboard review shortcuts: J = next applicant, K = previous applicant.
  useEffect(() => {
    if (paused || index < 0) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.metaKey || event.ctrlKey || event.altKey) return;
      const target = event.target as HTMLElement | null;
      if (target && (['INPUT', 'TEXTAREA', 'SELECT'].includes(target.tagName) || target.isContentEditable)) return;
      const key = event.key.toLowerCase();
      if (key === 'j' && nextId) router.push(`/positions/${positionId}/applicants/${nextId}`);
      if (key === 'k' && previousId) router.push(`/positions/${positionId}/applicants/${previousId}`);
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [paused, index, nextId, previousId, positionId, router]);

  // Back to the list with the queue, sort and search it had.
  const backSearch = new URLSearchParams();
  if (context) {
    if (context.queue !== 'ALL') backSearch.set('queue', context.queue);
    if (context.sort !== 'REVIEW_PRIORITY') backSearch.set('sort', context.sort);
    if (context.search.trim()) backSearch.set('q', context.search.trim());
  }
  const listHref = `/positions/${positionId}/applicants${backSearch.toString() ? `?${backSearch.toString()}` : ''}`;

  return { index, total: ids.length, previousId, nextId, listHref };
}
