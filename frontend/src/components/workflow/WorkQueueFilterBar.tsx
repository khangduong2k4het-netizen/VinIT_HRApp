'use client';

import * as React from 'react';
import {
  Box, Button, Chip, FormControlLabel, InputAdornment, Stack, Switch, TextField, ToggleButton, ToggleButtonGroup, Typography,
} from '@mui/material';
import SearchIcon from '@mui/icons-material/Search';
import ViewListIcon from '@mui/icons-material/ViewList';
import ViewAgendaOutlinedIcon from '@mui/icons-material/ViewAgendaOutlined';
import { useI18n } from '@/i18n/I18nProvider';
import type { WorkQueueItem } from '@/types';
import {
  countByGroup, isFiltering, WORK_GROUPS, WORK_PRIORITIES,
  type WorkGroup, type WorkPriority, type WorkQueueFilter, EMPTY_FILTER,
} from '@/lib/workQueueFilters';

const PRIORITY_LABELS: Record<WorkPriority, string> = { HIGH: 'Ưu tiên cao', MEDIUM: 'Ưu tiên trung bình', LOW: 'Ưu tiên thấp' };

function toggle<T>(values: T[], value: T): T[] {
  return values.includes(value) ? values.filter(v => v !== value) : [...values, value];
}

export default function WorkQueueFilterBar({ items, filter, shown, onChange }: {
  items: WorkQueueItem[];
  filter: WorkQueueFilter;
  shown: number;
  onChange: (next: WorkQueueFilter) => void;
}) {
  const { t } = useI18n();
  const groupCounts = countByGroup(items, filter);
  const closedCount = items.filter(item => item.position_status === 'CLOSED').length;
  const priorityCounts = WORK_PRIORITIES.map(p => [p, items.filter(item => item.priority === p).length] as const);
  const set = (changes: Partial<WorkQueueFilter>) => onChange({ ...filter, ...changes });

  return (
    <Box sx={{ mb: 2, p: 2, border: '1px solid #E9EEF4', borderRadius: 2, bgcolor: '#FBFCFE' }} role="search" aria-label={t('Lọc việc cần làm')}>
      <Box sx={{ display: 'flex', gap: 1.5, flexWrap: 'wrap', alignItems: 'center' }}>
        <TextField
          size="small"
          value={filter.q}
          onChange={event => set({ q: event.target.value.slice(0, 100) })}
          placeholder={t('Tìm mã hoặc tên vị trí')}
          inputProps={{ 'aria-label': t('Tìm mã hoặc tên vị trí') }}
          InputProps={{ startAdornment: <InputAdornment position="start"><SearchIcon fontSize="small" /></InputAdornment> }}
          sx={{ flex: '1 1 240px', minWidth: 0, bgcolor: 'background.paper' }}
        />
        <Stack direction="row" spacing={0.75} sx={{ flexWrap: 'wrap', rowGap: 0.75 }} aria-label={t('Mức ưu tiên')}>
          {priorityCounts.filter(([p, n]) => n > 0 || filter.priorities.includes(p)).map(([p]) => {
            const on = filter.priorities.includes(p);
            return <Chip key={p} size="small" label={t(PRIORITY_LABELS[p])} clickable aria-pressed={on}
              color={on ? 'primary' : 'default'} variant={on ? 'filled' : 'outlined'}
              onClick={() => set({ priorities: toggle(filter.priorities, p) })} />;
          })}
        </Stack>
        <ToggleButtonGroup
          exclusive size="small" value={filter.byPosition ? 'position' : 'list'}
          onChange={(_, value) => value && set({ byPosition: value === 'position' })}
          aria-label={t('Cách hiển thị')}
          sx={{ bgcolor: 'background.paper' }}
        >
          <ToggleButton value="list" sx={{ gap: 0.5, px: 1.25 }}><ViewListIcon fontSize="small" />{t('Từng việc')}</ToggleButton>
          <ToggleButton value="position" sx={{ gap: 0.5, px: 1.25 }}><ViewAgendaOutlinedIcon fontSize="small" />{t('Theo vị trí')}</ToggleButton>
        </ToggleButtonGroup>
      </Box>

      <Stack direction="row" spacing={0.75} sx={{ mt: 1.5, flexWrap: 'wrap', rowGap: 0.75 }} aria-label={t('Loại việc')}>
        {WORK_GROUPS.filter(group => groupCounts[group.id] > 0 || filter.groups.includes(group.id)).map(group => {
          const on = filter.groups.includes(group.id);
          return <Chip
            key={group.id} clickable aria-pressed={on}
            label={`${t(group.label)} · ${groupCounts[group.id]}`}
            color={on ? 'primary' : 'default'} variant={on ? 'filled' : 'outlined'}
            onClick={() => set({ groups: toggle<WorkGroup>(filter.groups, group.id) })}
            sx={{ fontWeight: on ? 600 : 500, bgcolor: on ? undefined : 'background.paper' }}
          />;
        })}
      </Stack>

      <Box sx={{ mt: 1.25, display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 1, flexWrap: 'wrap' }}>
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 2, flexWrap: 'wrap' }}>
          <Typography variant="body2" color="text.secondary" aria-live="polite">
            {t('Đang hiện {0}/{1} việc', shown, items.length)}
          </Typography>
          {closedCount > 0 && (
            <FormControlLabel
              control={<Switch size="small" checked={filter.includeClosed} onChange={event => set({ includeClosed: event.target.checked })} />}
              label={<Typography variant="body2">{t('Hiện cả vị trí đã đóng ({0})', closedCount)}</Typography>}
            />
          )}
        </Box>
        {isFiltering(filter) && (
          <Button size="small" onClick={() => onChange({ ...EMPTY_FILTER, byPosition: filter.byPosition })}>{t('Xóa bộ lọc')}</Button>
        )}
      </Box>
    </Box>
  );
}
