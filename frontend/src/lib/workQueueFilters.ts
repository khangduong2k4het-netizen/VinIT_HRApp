// Filters for the "Việc cần làm" list on the dashboard. Pure functions, so they can be
// unit tested and the state can live in the URL (?q=&type=&priority=&closed=1&view=position).
import type { WorkQueueItem, WorkQueueItemType } from '@/types';

export type WorkGroup = 'JD' | 'CRITERIA' | 'FILES' | 'VERIFICATION' | 'DUPLICATE' | 'MATCHING' | 'SHORTLIST';
export type WorkPriority = WorkQueueItem['priority'];

export const WORK_GROUPS: { id: WorkGroup; label: string; types: WorkQueueItemType[] }[] = [
  { id: 'JD', label: 'JD cần xem lại', types: ['JD_CHANGE_REQUESTED', 'JD_EDITED_BY_LEAD'] },
  { id: 'CRITERIA', label: 'Tiêu chí & thiết lập', types: ['POSITION_SETUP', 'CRITERIA_PENDING_HR', 'CRITERIA_PENDING_HM'] },
  { id: 'FILES', label: 'File CV & xử lý', types: ['FILE_REVIEW', 'PROCESSING'] },
  { id: 'VERIFICATION', label: 'Xác minh hồ sơ', types: ['NEEDS_VERIFICATION'] },
  { id: 'DUPLICATE', label: 'Trùng hồ sơ', types: ['DUPLICATE_PENDING'] },
  { id: 'MATCHING', label: 'Chưa đáp ứng / chưa matching', types: ['POSSIBLE_MISMATCH', 'NOT_ASSESSED'] },
  { id: 'SHORTLIST', label: 'Shortlist chưa phản hồi', types: ['SHARE_WITHOUT_FEEDBACK'] },
];
export const WORK_PRIORITIES: WorkPriority[] = ['HIGH', 'MEDIUM', 'LOW'];

const GROUP_OF = new Map<WorkQueueItemType, WorkGroup>(
  WORK_GROUPS.flatMap(group => group.types.map(type => [type, group.id] as [WorkQueueItemType, WorkGroup])),
);
const PRIORITY_RANK: Record<WorkPriority, number> = { HIGH: 0, MEDIUM: 1, LOW: 2 };

export interface WorkQueueFilter {
  q: string;
  groups: WorkGroup[];      // empty = every group
  priorities: WorkPriority[]; // empty = every priority
  includeClosed: boolean;   // closed positions are hidden unless asked for
  byPosition: boolean;      // show one block per position instead of a flat list
}

export const EMPTY_FILTER: WorkQueueFilter = { q: '', groups: [], priorities: [], includeClosed: false, byPosition: false };

export function groupOf(type: WorkQueueItemType): WorkGroup | undefined {
  return GROUP_OF.get(type);
}

/** Lower case, Vietnamese accents removed, so "ky su" finds "Kỹ sư". */
export function foldText(value: string): string {
  return value.replace(/[đĐ]/g, 'd').normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase().trim();
}

function list<T extends string>(raw: string | null, allowed: readonly T[]): T[] {
  if (!raw) return [];
  const wanted = new Set(raw.split(',').map(part => part.trim().toUpperCase()));
  return allowed.filter(value => wanted.has(value));
}

/** Read the filter from the URL; unknown values are ignored. */
export function parseWorkQueueFilter(params: { get(name: string): string | null }): WorkQueueFilter {
  return {
    q: (params.get('q') || '').slice(0, 100),
    groups: list(params.get('type'), WORK_GROUPS.map(group => group.id)),
    priorities: list(params.get('priority'), WORK_PRIORITIES),
    includeClosed: params.get('closed') === '1',
    byPosition: params.get('view') === 'position',
  };
}

/** The query string for a filter ('' when nothing is set), in a stable order. */
export function serializeWorkQueueFilter(filter: WorkQueueFilter): string {
  const params = new URLSearchParams();
  if (filter.q.trim()) params.set('q', filter.q.trim());
  if (filter.groups.length) params.set('type', WORK_GROUPS.map(g => g.id).filter(id => filter.groups.includes(id)).join(','));
  if (filter.priorities.length) params.set('priority', WORK_PRIORITIES.filter(p => filter.priorities.includes(p)).join(','));
  if (filter.includeClosed) params.set('closed', '1');
  if (filter.byPosition) params.set('view', 'position');
  return params.toString();
}

export function isFiltering(filter: WorkQueueFilter): boolean {
  return Boolean(filter.q.trim() || filter.groups.length || filter.priorities.length || filter.includeClosed);
}

function matches(item: WorkQueueItem, filter: WorkQueueFilter, ignoreGroups = false): boolean {
  if (!filter.includeClosed && item.position_status === 'CLOSED') return false;
  if (filter.priorities.length && !filter.priorities.includes(item.priority)) return false;
  if (!ignoreGroups && filter.groups.length) {
    const group = groupOf(item.type);
    if (!group || !filter.groups.includes(group)) return false;
  }
  const q = foldText(filter.q);
  if (q) {
    const haystack = foldText(`${item.position_code || ''} ${item.position_title || ''}`);
    if (!q.split(/\s+/).every(word => haystack.includes(word))) return false;
  }
  return true;
}

export function filterWorkQueue(items: WorkQueueItem[], filter: WorkQueueFilter): WorkQueueItem[] {
  return items.filter(item => matches(item, filter));
}

/** How many items each group chip would show, given the other filters. */
export function countByGroup(items: WorkQueueItem[], filter: WorkQueueFilter): Record<WorkGroup, number> {
  const counts = Object.fromEntries(WORK_GROUPS.map(group => [group.id, 0])) as Record<WorkGroup, number>;
  for (const item of items) {
    const group = groupOf(item.type);
    if (group && matches(item, filter, true)) counts[group] += 1;
  }
  return counts;
}

export interface PositionWork {
  position_id: string;
  position_code?: string;
  position_title?: string;
  position_status?: string;
  priority: WorkPriority; // the highest priority among its items
  items: WorkQueueItem[];
}

/** One block per position: most urgent first, then most items, then the server's order (sort is stable).
 * Items keep their order inside a block. */
export function groupByPosition(items: WorkQueueItem[]): PositionWork[] {
  const blocks = new Map<string, PositionWork>();
  for (const item of items) {
    let block = blocks.get(item.position_id);
    if (!block) {
      block = { position_id: item.position_id, position_code: item.position_code, position_title: item.position_title,
        position_status: item.position_status, priority: item.priority, items: [] };
      blocks.set(item.position_id, block);
    }
    block.items.push(item);
    if (PRIORITY_RANK[item.priority] < PRIORITY_RANK[block.priority]) block.priority = item.priority;
  }
  return [...blocks.values()].sort((a, b) =>
    PRIORITY_RANK[a.priority] - PRIORITY_RANK[b.priority] || b.items.length - a.items.length);
}
