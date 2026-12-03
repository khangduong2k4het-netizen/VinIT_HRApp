'use client';

/** The list of open roles: facet filters, result count, cards / table switch, and the cards or sortable table. */
import {
  Alert, Box, Button, Card, CardContent, Chip, CircularProgress, Stack, Table, TableBody, TableCell, TableHead, TableRow,
  TableSortLabel, ToggleButton, ToggleButtonGroup, Typography,
} from '@mui/material';
import ViewModuleOutlinedIcon from '@mui/icons-material/ViewModuleOutlined';
import TableRowsOutlinedIcon from '@mui/icons-material/TableRowsOutlined';
import ArrowForwardIcon from '@mui/icons-material/ArrowForward';
import LocationOnOutlinedIcon from '@mui/icons-material/LocationOnOutlined';
import BusinessOutlinedIcon from '@mui/icons-material/BusinessOutlined';
import WorkOutlineIcon from '@mui/icons-material/WorkOutline';
import { useI18n } from '@/i18n/I18nProvider';
import { formatPostedDate, type PublicPosition } from '@/lib/publicApply';
import type { PositionBrowser, SortKey } from '../hooks/usePositionBrowser';

const tableColumns = (t: (k: string) => string): { key: SortKey; label: string }[] => [
  { key: 'code', label: t('Mã') },
  { key: 'title', label: t('Vị trí') },
  { key: 'unit', label: t('Đơn vị') },
  { key: 'location', label: t('Địa điểm') },
  { key: 'level', label: t('Cấp bậc') },
  { key: 'work_mode', label: t('Hình thức') },
  { key: 'employment_type', label: t('Loại hợp đồng') },
  { key: 'headcount', label: t('Số lượng') },
  { key: 'opened_at', label: t('Ngày đăng') },
];

type Props = { browser: PositionBrowser; onOpen: (position: PublicPosition) => void };

export default function PositionListing({ browser, onOpen }: Props) {
  const { t } = useI18n();
  const {
    positions, loadError, load, visiblePositions, sortedPositions, filtersActive, clearFilters, view, changeView, sort, toggleSort,
  } = browser;
  const filterRows = ([
    [t('Đơn vị'), browser.unitFacets, browser.unitFilter, browser.setUnitFilter],
    [t('Cấp bậc'), browser.levelFacets, browser.levelFilter, browser.setLevelFilter],
    [t('Hình thức làm việc'), browser.modeFacets, browser.modeFilter, browser.setModeFilter],
    [t('Loại hợp đồng'), browser.typeFacets, browser.typeFilter, browser.setTypeFilter],
  ] as [string, { value: string; count: number }[], string, (v: string) => void][]).filter(([, facets]) => facets.length > 0);

  return (
    <Stack spacing={2.5}>
      {/* Multi-dimension filters */}
      {positions && positions.length > 0 && (
        <Card>
          <CardContent sx={{ py: 2 }}>
            <Stack spacing={1.5}>
              {filterRows.map(([label, facets, current, setCurrent]) => (
                <Stack key={label} direction="row" spacing={1} alignItems="center" flexWrap="wrap" useFlexGap>
                  <Typography variant="caption" sx={{ fontWeight: 700, color: 'text.secondary', minWidth: 120 }}>{label}</Typography>
                  <Chip
                    size="small"
                    label={t('Tất cả')}
                    color={current === '' ? 'primary' : 'default'}
                    variant={current === '' ? 'filled' : 'outlined'}
                    onClick={() => setCurrent('')}
                  />
                  {facets.map(f => (
                    <Chip
                      key={f.value}
                      size="small"
                      label={`${f.value} (${f.count})`}
                      color={current === f.value ? 'primary' : 'default'}
                      variant={current === f.value ? 'filled' : 'outlined'}
                      onClick={() => setCurrent(current === f.value ? '' : f.value)}
                    />
                  ))}
                </Stack>
              ))}
              <Stack direction="row" spacing={1.5} alignItems="center" justifyContent="space-between">
                <Typography variant="body2" color="text.secondary" role="status" data-testid="result-count">
                  {t('Hiển thị')} <strong>{visiblePositions.length}</strong> / {positions.length} {t('vị trí')}
                </Typography>
                <Stack direction="row" spacing={1.5} alignItems="center">
                  {filtersActive && (
                    <Button size="small" onClick={clearFilters}>{t('Xóa bộ lọc')}</Button>
                  )}
                  <ToggleButtonGroup
                    size="small"
                    exclusive
                    value={view}
                    onChange={(_, next) => { if (next) changeView(next); }}
                    aria-label={t('Cách hiển thị')}
                  >
                    <ToggleButton value="cards" aria-label={t('Thẻ')} sx={{ gap: 0.5, textTransform: 'none', px: 1.25 }}>
                      <ViewModuleOutlinedIcon fontSize="small" />{t('Thẻ')}
                    </ToggleButton>
                    <ToggleButton value="table" aria-label={t('Bảng')} sx={{ gap: 0.5, textTransform: 'none', px: 1.25 }}>
                      <TableRowsOutlinedIcon fontSize="small" />{t('Bảng')}
                    </ToggleButton>
                  </ToggleButtonGroup>
                </Stack>
              </Stack>
            </Stack>
          </CardContent>
        </Card>
      )}

      {positions === null && (
        <Box sx={{ display: 'flex', justifyContent: 'center', py: 6 }}>
          <CircularProgress aria-label={t('Đang tải')} />
        </Box>
      )}
      {loadError && (
        <Alert severity="error" action={<Button color="inherit" onClick={load}>{t('Thử lại')}</Button>}>
          {t('Không thể tải danh sách vị trí.')}
        </Alert>
      )}
      {positions && !loadError && positions.length === 0 && (
        <Alert severity="info">{t('Hiện chưa có vị trí nào đang nhận hồ sơ.')}</Alert>
      )}
      {positions && !loadError && positions.length > 0 && visiblePositions.length === 0 && (
        <Alert severity="info">{t('Không tìm thấy vị trí phù hợp với bộ lọc hiện tại.')}</Alert>
      )}

      {view === 'cards' && (
        <Box sx={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(min(100%, 440px), 1fr))', gap: 2 }}>
          {sortedPositions.map(position => (
            <Card
              key={position.code}
              role="link"
              tabIndex={0}
              onClick={() => onOpen(position)}
              onKeyDown={e => { if (e.key === 'Enter') onOpen(position); }}
              sx={{
                height: '100%',
                display: 'flex',
                flexDirection: 'column',
                cursor: 'pointer',
                '&:hover': {
                  borderColor: 'primary.main',
                  boxShadow: '0 8px 22px rgba(10, 43, 87, 0.08)',
                },
              }}
            >
              <CardContent sx={{ flexGrow: 1, display: 'flex', flexDirection: 'column', justifyContent: 'space-between', gap: 2 }}>
                <Box>
                  <Stack direction="row" spacing={1} alignItems="center" justifyContent="space-between" sx={{ mb: 1 }}>
                    <Chip
                      size="small"
                      label={position.code}
                      className="mono-code"
                      sx={{ bgcolor: 'background.tint', color: 'primary.main', border: '1px solid #C7DDF7', fontSize: 11 }}
                    />
                    {position.opened_at && (
                      <Typography variant="caption" color="text.secondary">{formatPostedDate(position.opened_at)}</Typography>
                    )}
                  </Stack>
                  <Typography variant="h3" sx={{ color: 'text.primary', mb: 0.75 }}>{position.title}</Typography>
                  <Stack direction="row" spacing={1.5} flexWrap="wrap" useFlexGap sx={{ color: 'text.muted' }}>
                    {position.unit && (
                      <Stack direction="row" spacing={0.5} alignItems="center">
                        <BusinessOutlinedIcon sx={{ fontSize: 15 }} />
                        <Typography variant="caption">{position.unit}</Typography>
                      </Stack>
                    )}
                    {position.location && (
                      <Stack direction="row" spacing={0.5} alignItems="center">
                        <LocationOnOutlinedIcon sx={{ fontSize: 15 }} />
                        <Typography variant="caption">{position.location}</Typography>
                      </Stack>
                    )}
                  </Stack>
                  <Stack direction="row" spacing={0.75} flexWrap="wrap" useFlexGap sx={{ mt: 1.25 }}>
                    {[position.level, position.work_mode, position.employment_type].filter(Boolean).map(v => (
                      <Chip key={v} size="small" variant="outlined" label={v} sx={{ fontSize: 11.5 }} />
                    ))}
                    {position.headcount ? <Chip size="small" variant="outlined" icon={<WorkOutlineIcon />} label={`${position.headcount} ${t('chỉ tiêu')}`} sx={{ fontSize: 11.5 }} /> : null}
                  </Stack>
                </Box>
                <Box sx={{ display: 'flex', justifyContent: 'flex-end' }}>
                  <Button
                    variant="contained"
                    endIcon={<ArrowForwardIcon fontSize="small" />}
                    onClick={e => { e.stopPropagation(); onOpen(position); }}
                  >
                    {t('Ứng tuyển')}
                  </Button>
                </Box>
              </CardContent>
            </Card>
          ))}
        </Box>
      )}

      {view === 'table' && positions && sortedPositions.length > 0 && (
        <Box sx={{ overflowX: 'auto', bgcolor: 'background.paper', border: '1px solid #E5EAF0', borderRadius: '12px' }} data-testid="positions-table">
          <Table size="small" aria-label={t('Bảng danh sách vị trí')} sx={{ '& .MuiTableCell-root': { px: 0.9, py: 1.25, fontSize: 13 } }}>
            <TableHead>
              <TableRow>
                {tableColumns(t).map(c => (
                  <TableCell key={c.key} sortDirection={sort.key === c.key ? sort.dir : false} sx={{ fontWeight: 700, whiteSpace: 'nowrap', bgcolor: 'background.subtle' }}>
                    <TableSortLabel active={sort.key === c.key} direction={sort.key === c.key ? sort.dir : 'asc'} onClick={() => toggleSort(c.key)}>
                      {c.label}
                    </TableSortLabel>
                  </TableCell>
                ))}
                <TableCell sx={{ bgcolor: 'background.subtle' }} />
              </TableRow>
            </TableHead>
            <TableBody>
              {sortedPositions.map(p => (
                <TableRow key={p.code} hover onClick={() => onOpen(p)} sx={{ cursor: 'pointer' }}>
                  <TableCell className="mono-code" sx={{ whiteSpace: 'nowrap', color: 'primary.main', fontWeight: 600 }}>{p.code}</TableCell>
                  <TableCell sx={{ minWidth: 140, fontWeight: 600, color: 'text.primary' }}>{p.title}</TableCell>
                  <TableCell>{p.unit || '-'}</TableCell>
                  <TableCell>{p.location || '-'}</TableCell>
                  <TableCell>{p.level || '-'}</TableCell>
                  <TableCell>{p.work_mode || '-'}</TableCell>
                  <TableCell>{p.employment_type || '-'}</TableCell>
                  <TableCell align="right">{p.headcount || '-'}</TableCell>
                  <TableCell sx={{ whiteSpace: 'nowrap' }}>{p.opened_at ? formatPostedDate(p.opened_at) : '-'}</TableCell>
                  <TableCell align="right">
                    <Button size="small" variant="contained" onClick={e => { e.stopPropagation(); onOpen(p); }}>{t('Ứng tuyển')}</Button>
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </Box>
      )}
    </Stack>
  );
}
