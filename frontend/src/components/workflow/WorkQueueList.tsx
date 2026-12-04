'use client';

import * as React from 'react';
import Link from 'next/link';
import { Box, Button, Card, CardContent, Chip, Divider, Stack, Typography } from '@mui/material';
import ArrowForwardIcon from '@mui/icons-material/ArrowForward';
import { useI18n } from '@/i18n/I18nProvider';
import type { WorkQueueItem } from '@/types';
import { groupByPosition, type PositionWork } from '@/lib/workQueueFilters';
import EmptyState from '@/components/common/EmptyState';

const TYPE_LABELS: Record<WorkQueueItem['type'], string> = {
  POSITION_SETUP: 'Thiết lập vị trí',
  CRITERIA_PENDING_HR: 'Tiêu chí chờ HR rà soát',
  CRITERIA_PENDING_HM: 'Tiêu chí chờ HM duyệt',
  FILE_REVIEW: 'File CV cần HR kiểm tra',
  PROCESSING: 'Hồ sơ đang xử lý',
  NEEDS_VERIFICATION: 'Hồ sơ cần xác minh bằng chứng',
  DUPLICATE_PENDING: 'Cảnh báo trùng cần kiểm tra',
  POSSIBLE_MISMATCH: 'Hồ sơ có dấu hiệu chưa đáp ứng',
  NOT_ASSESSED: 'Hồ sơ chưa matching',
  SHARE_WITHOUT_FEEDBACK: 'Shortlist chưa có phản hồi',
  JD_EDITED_BY_LEAD: 'HR Lead đã sửa JD',
  JD_CHANGE_REQUESTED: 'HR Lead yêu cầu sửa JD',
};

const TYPE_ACTIONS: Record<WorkQueueItem['type'], string> = {
  POSITION_SETUP: 'Tiếp tục thiết lập',
  CRITERIA_PENDING_HR: 'Rà soát tiêu chí',
  CRITERIA_PENDING_HM: 'Mở phê duyệt tiêu chí',
  FILE_REVIEW: 'Kiểm tra file',
  PROCESSING: 'Theo dõi xử lý',
  NEEDS_VERIFICATION: 'Xác minh hồ sơ',
  DUPLICATE_PENDING: 'Kiểm tra cảnh báo',
  POSSIBLE_MISMATCH: 'Mở hàng đợi rà soát',
  NOT_ASSESSED: 'Mở danh sách hồ sơ',
  SHARE_WITHOUT_FEEDBACK: 'Mở Shortlist',
  JD_EDITED_BY_LEAD: 'Xem JD đã sửa',
  JD_CHANGE_REQUESTED: 'Sửa JD',
};

const PRIORITY_LABELS: Record<WorkQueueItem['priority'], string> = {
  HIGH: 'Ưu tiên cao',
  MEDIUM: 'Ưu tiên trung bình',
  LOW: 'Ưu tiên thấp',
};

const PRIORITY_STYLES: Record<WorkQueueItem['priority'], { bg: string; color: string; border: string; accent: string }> = {
  HIGH: { bg: '#FEF2F2', color: '#B42318', border: '#FECACA', accent: '#C72127' },
  MEDIUM: { bg: '#FFFAEB', color: '#B54708', border: '#FEDF89', accent: '#D97706' },
  LOW: { bg: '#F1F5F9', color: '#475569', border: '#E2E8F0', accent: '#94A3B8' },
};

function hrefFor(item: WorkQueueItem) {
  return `${item.target.pathname}${item.target.search ? `?${item.target.search}` : ''}`;
}

function ItemCard({ item }: { item: WorkQueueItem }) {
  const { t } = useI18n();
  const p = PRIORITY_STYLES[item.priority];
  return (
    <Card
      sx={{
        borderLeft: `3.5px solid ${p.accent}`,
        '&:hover': { borderColor: '#CBD5E1', borderLeftColor: p.accent, boxShadow: '0 6px 16px rgba(10, 43, 87, 0.06)' },
      }}
    >
      <CardContent sx={{ display: 'flex', alignItems: 'center', gap: 2, flexWrap: 'wrap', py: 1.75, px: 2.25, '&:last-child': { pb: 1.75 } }}>
        <Box sx={{ minWidth: 240, flex: 1 }}>
          <Box sx={{ display: 'flex', gap: 1, alignItems: 'center', flexWrap: 'wrap', mb: 0.5 }}>
            <PriorityChip priority={item.priority} />
            {item.position_code && (
              <Typography variant="caption" className="mono-code" sx={{ color: 'text.muted', fontSize: 11.5 }}>
                {item.position_code}
              </Typography>
            )}
            <PositionStatusChip status={item.position_status} />
          </Box>
          <Typography variant="body1" fontWeight={600} color="#0F172A">
            {t(TYPE_LABELS[item.type])}
          </Typography>
          <Typography variant="body2" color="text.secondary" sx={{ fontSize: 13 }}>
            {item.position_title || t('Vị trí tuyển dụng')}
          </Typography>
        </Box>
        <CountBox item={item} />
        <ActionButton item={item} />
      </CardContent>
    </Card>
  );
}

function PriorityChip({ priority }: { priority: WorkQueueItem['priority'] }) {
  const { t } = useI18n();
  const p = PRIORITY_STYLES[priority];
  return (
    <Chip
      size="small"
      label={t(PRIORITY_LABELS[priority])}
      sx={{ bgcolor: p.bg, color: p.color, border: `1px solid ${p.border}`, fontWeight: 600, fontSize: 11, height: 22 }}
    />
  );
}

function PositionStatusChip({ status }: { status?: string }) {
  const { t } = useI18n();
  if (status !== 'CLOSED' && status !== 'PAUSED') return null;
  return <Chip size="small" variant="outlined" label={status === 'CLOSED' ? t('Đã đóng') : t('Tạm dừng')} sx={{ fontSize: 11, height: 22 }} />;
}

function CountBox({ item, compact = false }: { item: WorkQueueItem; compact?: boolean }) {
  const high = item.priority === 'HIGH';
  return (
    <Box sx={{ minWidth: compact ? 40 : 48, px: compact ? 1 : 1.5, py: compact ? 0.25 : 0.5, borderRadius: '8px', bgcolor: high ? '#FEF2F2' : 'background.tint', textAlign: 'center' }}>
      <Typography className="tabular-nums" sx={{ fontSize: compact ? 16 : 20, fontWeight: 700, color: high ? 'error.main' : 'primary.main', lineHeight: 1.2 }}>
        {item.count}
      </Typography>
    </Box>
  );
}

function ActionButton({ item }: { item: WorkQueueItem }) {
  const { t } = useI18n();
  const high = item.priority === 'HIGH';
  return (
    <Button
      component={Link}
      href={hrefFor(item)}
      size="small"
      variant={high ? 'contained' : 'outlined'}
      color={high ? 'secondary' : 'primary'}
      endIcon={<ArrowForwardIcon fontSize="small" />}
    >
      {t(TYPE_ACTIONS[item.type])}
    </Button>
  );
}

function PositionCard({ block }: { block: PositionWork }) {
  const { t } = useI18n();
  const p = PRIORITY_STYLES[block.priority];
  return (
    <Card sx={{ borderLeft: `3.5px solid ${p.accent}` }}>
      <CardContent sx={{ py: 1.75, px: 2.25, '&:last-child': { pb: 1.5 } }}>
        <Box sx={{ display: 'flex', alignItems: 'flex-start', justifyContent: 'space-between', gap: 1.5, flexWrap: 'wrap', mb: 1 }}>
          <Box sx={{ minWidth: 0, flex: 1 }}>
            <Box sx={{ display: 'flex', gap: 1, alignItems: 'center', flexWrap: 'wrap', mb: 0.25 }}>
              <PriorityChip priority={block.priority} />
              {block.position_code && (
                <Typography variant="caption" className="mono-code" sx={{ color: 'text.muted', fontSize: 11.5 }}>{block.position_code}</Typography>
              )}
              <PositionStatusChip status={block.position_status} />
            </Box>
            <Typography variant="body1" fontWeight={700} color="#0F172A">{block.position_title || t('Vị trí tuyển dụng')}</Typography>
          </Box>
          <Button component={Link} href={`/positions/${block.position_id}`} size="small" endIcon={<ArrowForwardIcon fontSize="small" />}>
            {t('Mở vị trí')}
          </Button>
        </Box>
        <Stack divider={<Divider flexItem />} sx={{ border: '1px solid #EEF2F6', borderRadius: 1.5, bgcolor: '#FBFCFE' }}>
          {block.items.map(item => (
            <Box key={item.item_id} sx={{ display: 'flex', alignItems: 'center', gap: 1.5, flexWrap: 'wrap', px: 1.5, py: 1 }}>
              <Box sx={{ width: 8, height: 8, borderRadius: '50%', bgcolor: PRIORITY_STYLES[item.priority].accent, flexShrink: 0 }}
                title={t(PRIORITY_LABELS[item.priority])} />
              <Typography variant="body2" fontWeight={600} color="#0F172A" sx={{ flex: '1 1 180px', minWidth: 0 }}>
                {t(TYPE_LABELS[item.type])}
              </Typography>
              <CountBox item={item} compact />
              <ActionButton item={item} />
            </Box>
          ))}
        </Stack>
      </CardContent>
    </Card>
  );
}

export default function WorkQueueList({ items, byPosition = false, filtered = false, onClearFilters }: {
  items: WorkQueueItem[];
  byPosition?: boolean;
  filtered?: boolean;
  onClearFilters?: () => void;
}) {
  const { t } = useI18n();

  if (items.length === 0) {
    return filtered ? (
      <EmptyState
        title={t('Không có việc khớp bộ lọc')}
        description={t('Thử bỏ bớt điều kiện lọc hoặc tìm theo từ khóa khác.')}
        action={onClearFilters ? <Button variant="outlined" onClick={onClearFilters}>{t('Xóa bộ lọc')}</Button> : undefined}
      />
    ) : (
      <EmptyState
        title={t('Không có việc đang chờ')}
        description={t('Khi có tiêu chí, file CV hoặc hồ sơ cần xử lý, việc sẽ xuất hiện tại đây.')}
      />
    );
  }

  if (byPosition) {
    return (
      <Stack spacing={1.25} aria-label={t('Việc cần làm theo vị trí')}>
        {groupByPosition(items).map(block => <PositionCard key={block.position_id} block={block} />)}
      </Stack>
    );
  }

  return (
    <Stack spacing={1.25} aria-label={t('Danh sách việc cần làm')}>
      {items.map(item => <ItemCard key={item.item_id} item={item} />)}
    </Stack>
  );
}
