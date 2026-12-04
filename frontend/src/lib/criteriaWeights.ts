/**
 * Weight arithmetic for a criteria version (plan 6.5: moved out of the position detail page).
 *
 * Each criterion has a relative weight inside its group (MUST_HAVE or NICE_TO_HAVE). The weights of a group
 * must add up to 100; the two groups then share the total score by the version's group weights.
 */
import type { Criterion, CriteriaVersion } from '@/types';

export type CriterionCategory = Criterion['category'];
export const CATEGORIES: readonly CriterionCategory[] = ['MUST_HAVE', 'NICE_TO_HAVE'];

/** A percentage typed by the user: up to 3 digits and at most 2 decimals. */
export const PERCENT_INPUT = /^\d{1,3}(?:\.\d{0,2})?$/;

const TOLERANCE = 0.005;

export function formatPercent(value: number): string {
  if (!Number.isFinite(value)) return '0';
  return String(Math.round(value * 100) / 100);
}

export function isHundred(total: number): boolean {
  return Math.abs(total - 100) < TOLERANCE;
}

export function criteriaInGroup(criteria: Criterion[], category: CriterionCategory): Criterion[] {
  return criteria.filter(item => item.category === category);
}

/** Sum of the weights of a group; `weightOf` reads a draft value instead of the saved one. */
export function groupTotal(
  criteria: Criterion[], category: CriterionCategory,
  weightOf: (item: Criterion) => unknown = item => item.weight_in_group,
): number {
  return criteriaInGroup(criteria, category).reduce((sum, item) => sum + (Number(weightOf(item)) || 0), 0);
}

/** True when there is at least one MUST_HAVE criterion and every non-empty group adds up to 100. */
export function groupsAddUp(criteria: Criterion[], weightOf?: (item: Criterion) => unknown): boolean {
  return criteriaInGroup(criteria, 'MUST_HAVE').length > 0 && CATEGORIES.every(category =>
    criteriaInGroup(criteria, category).length === 0 || isHundred(groupTotal(criteria, category, weightOf)));
}

/** True when every draft value is a valid percentage and each non-empty group adds up to 100. */
export function draftWeightsValid(criteria: Criterion[], draft: Record<string, string>): boolean {
  const valid = (value: string | undefined) => PERCENT_INPUT.test(value || '') && Number(value) >= 0 && Number(value) <= 100;
  return criteria.every(item => valid(draft[item.criterion_id])) && groupsAddUp(criteria, item => draft[item.criterion_id]);
}

/** A criterion's share of its group, in percent. */
export function criterionShare(criteria: Criterion[], criterion: Criterion): number {
  const total = groupTotal(criteria, criterion.category);
  return total > 0 ? ((Number(criterion.weight_in_group) || 0) / total) * 100 : 0;
}

/** A criterion's share of the total score, in percent. */
export function criterionEffectiveWeight(version: CriteriaVersion, criterion: Criterion): number {
  const groupWeight = criterion.category === 'MUST_HAVE'
    ? Number(version.mandatory_weight_total) : Number(version.nice_to_have_weight_total);
  return groupWeight * criterionShare(version.criteria, criterion) / 100;
}

/** Weights for a group that add up to exactly 100.00: equal shares, or the current ones scaled. */
export function distributeWeights(items: Criterion[], mode: 'equal' | 'proportional'): Record<string, string> {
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
