'use client';

/**
 * Open positions on /apply (plan 6.5): the list, search and facet filters, cards / table view with sorting, and
 * the open role, which lives in the URL (?code=) so F5, the back button and copied links all land on it.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  facetCounts, fetchPublicPositionDetail, fetchPublicPositions, filterPublicPositions,
  type PublicPosition, type PublicPositionDetail,
} from '@/lib/publicApply';

export type SortKey = 'code' | 'title' | 'unit' | 'location' | 'level' | 'work_mode' | 'employment_type' | 'headcount' | 'opened_at';
export type ListView = 'cards' | 'table';

/** `onNoRole` runs when the URL no longer names an open role (back button, edited link). */
export function usePositionBrowser(onNoRole: () => void) {
  const [positions, setPositions] = useState<PublicPosition[] | null>(null);
  const [loadError, setLoadError] = useState(false);
  const [search, setSearch] = useState('');
  const [unitFilter, setUnitFilter] = useState('');
  const [levelFilter, setLevelFilter] = useState('');
  const [modeFilter, setModeFilter] = useState('');
  const [typeFilter, setTypeFilter] = useState('');
  const [selected, setSelected] = useState<PublicPosition | null>(null);
  const [detail, setDetail] = useState<PublicPositionDetail | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  // List view (cards or table) and table sorting; only UI preferences, nothing personal.
  const [view, setView] = useState<ListView>('cards');
  const [sort, setSort] = useState<{ key: SortKey | ''; dir: 'asc' | 'desc' }>({ key: '', dir: 'asc' });
  const onNoRoleRef = useRef(onNoRole);
  onNoRoleRef.current = onNoRole;

  const load = useCallback(async () => {
    setLoadError(false);
    try {
      setPositions(await fetchPublicPositions());
    } catch { setPositions([]); setLoadError(true); }
  }, []);
  useEffect(() => { load(); }, [load]);

  useEffect(() => {
    if (new URLSearchParams(window.location.search).get('view') === 'table') setView('table');
  }, []);

  useEffect(() => {
    if (!positions) return;
    const sync = () => {
      const code = new URLSearchParams(window.location.search).get('code');
      const match = code ? positions.find(p => p.code.toLowerCase() === code.trim().toLowerCase()) : undefined;
      setSelected(match || null);
      if (!match) onNoRoleRef.current();
    };
    sync();
    window.addEventListener('popstate', sync);
    return () => window.removeEventListener('popstate', sync);
  }, [positions]);

  useEffect(() => {
    if (!selected) { setDetail(null); return; }
    let active = true;
    setDetailLoading(true);
    fetchPublicPositionDetail(selected.code)
      .then(d => { if (active) setDetail(d); })
      .catch(() => { if (active) setDetail(null); })
      .finally(() => { if (active) setDetailLoading(false); });
    return () => { active = false; };
  }, [selected]);

  const openPosition = (position: PublicPosition | null) => {
    setSelected(position);
    const url = position ? `/apply?code=${encodeURIComponent(position.code)}` : (view === 'table' ? '/apply?view=table' : '/apply');
    try { window.history.pushState(null, '', url); } catch { /* history unavailable: state still works */ }
    window.scrollTo({ top: 0 });
  };

  const changeView = (next: ListView) => {
    setView(next);
    if (!selected) {
      try { window.history.replaceState(null, '', next === 'table' ? '/apply?view=table' : '/apply'); } catch { /* optional */ }
    }
  };

  const unitFacets = useMemo(() => facetCounts(positions || [], 'unit'), [positions]);
  const levelFacets = useMemo(() => facetCounts(positions || [], 'level'), [positions]);
  const modeFacets = useMemo(() => facetCounts(positions || [], 'work_mode'), [positions]);
  const typeFacets = useMemo(() => facetCounts(positions || [], 'employment_type'), [positions]);
  const locationCount = useMemo(
    () => new Set((positions || []).map(p => (p.location || '').trim()).filter(Boolean)).size,
    [positions],
  );
  const visiblePositions = useMemo(
    () => filterPublicPositions(positions || [], { query: search, unit: unitFilter, level: levelFilter, workMode: modeFilter, employmentType: typeFilter }),
    [positions, search, unitFilter, levelFilter, modeFilter, typeFilter],
  );
  const filtersActive = Boolean(search.trim() || unitFilter || levelFilter || modeFilter || typeFilter);
  const clearFilters = () => { setSearch(''); setUnitFilter(''); setLevelFilter(''); setModeFilter(''); setTypeFilter(''); };

  const toggleSort = (key: SortKey) => setSort(cur => (
    cur.key !== key ? { key, dir: 'asc' } : cur.dir === 'asc' ? { key, dir: 'desc' } : { key: '', dir: 'asc' }
  ));
  const sortedPositions = useMemo(() => {
    if (!sort.key) return visiblePositions;
    const key = sort.key;
    const factor = sort.dir === 'asc' ? 1 : -1;
    const value = (p: PublicPosition) => (key === 'headcount' ? (p.headcount || 0) : String(p[key] || ''));
    return [...visiblePositions].sort((a, b) => {
      const x = value(a), y = value(b);
      const cmp = typeof x === 'number' && typeof y === 'number' ? x - y : String(x).localeCompare(String(y), undefined, { numeric: true });
      return cmp * factor;
    });
  }, [visiblePositions, sort]);

  // Up to three other roles in the same unit, offered after applying.
  const sameUnit = useMemo(
    () => (selected?.unit ? (positions || []).filter(p => p.unit === selected.unit && p.code !== selected.code).slice(0, 3) : []),
    [positions, selected],
  );

  return {
    positions, loadError, load,
    search, setSearch, unitFilter, setUnitFilter, levelFilter, setLevelFilter, modeFilter, setModeFilter, typeFilter, setTypeFilter,
    unitFacets, levelFacets, modeFacets, typeFacets, locationCount, visiblePositions, sortedPositions, filtersActive, clearFilters,
    view, changeView, sort, toggleSort,
    selected, detail, detailLoading, openPosition, sameUnit,
  };
}

export type PositionBrowser = ReturnType<typeof usePositionBrowser>;
