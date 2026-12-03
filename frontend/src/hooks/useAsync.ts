'use client';

/**
 * Load data for a component: `data`, `loading`, `error` and `reload` (plan 6.4).
 *
 *   const { data, loading, error, reload } = useAsync(
 *     () => positionsApi.getById(id).then(res => res.data), [id], t('Không thể tải vị trí'));
 *
 * Runs again when a dependency changes. A response that arrives after a newer request started, or after
 * the component unmounted, is ignored. `error` is a message ready to show (see lib/errors.ts).
 */
import { useCallback, useEffect, useRef, useState, type DependencyList } from 'react';
import { errorMessage } from '@/lib/errors';

export type AsyncState<T> = {
  data: T | null;
  loading: boolean;
  error: string | null;
  /** Load again; resolves when done. Keeps the current data while loading. */
  reload: () => Promise<void>;
  /** Replace the data locally, e.g. with the response of a save. */
  setData: (data: T | null) => void;
};

export function useAsync<T>(load: () => Promise<T>, deps: DependencyList, fallbackError: string): AsyncState<T> {
  const [data, setData] = useState<T | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const latest = useRef(0);
  const loadRef = useRef(load);
  loadRef.current = load;
  const fallbackRef = useRef(fallbackError);
  fallbackRef.current = fallbackError;

  const run = useCallback(async () => {
    const call = ++latest.current;
    setLoading(true);
    setError(null);
    try {
      const result = await loadRef.current();
      if (call === latest.current) setData(result);
    } catch (err) {
      if (call === latest.current) setError(errorMessage(err, fallbackRef.current));
    } finally {
      if (call === latest.current) setLoading(false);
    }
  }, []);

  useEffect(() => {
    void run();
    return () => { latest.current += 1; };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- the caller lists what the load depends on
  }, deps);

  return { data, loading, error, reload: run, setData };
}
