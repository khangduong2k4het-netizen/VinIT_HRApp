'use client';

/**
 * Positions in the user's scope: counts, search and filters (kept in the URL), and a list that is a table on
 * wide screens and cards on small ones. Creating a position lives in _components/CreatePositionDialog.tsx.
 */
import { useCallback, useEffect, useState } from 'react';
import { useRouter } from 'next/navigation';
import {
  Alert, Box, Button, Card, CardContent, CircularProgress, Grid, IconButton, MenuItem, Paper, Table, TableBody,
  TableCell, TableContainer, TableHead, TableRow, TextField, Typography,
} from '@mui/material';
import AddIcon from '@mui/icons-material/Add';
import VisibilityIcon from '@mui/icons-material/Visibility';
import { useI18n } from '@/i18n/I18nProvider';
import { authApi, criteriaApi, dashboardApi, positionsApi, rubricApi } from '@/lib/api';
import { errorMessage } from '@/lib/errors';
import { useScrollMemory, useUrlState } from '@/lib/navMemory';
import PageHeader from '@/components/common/PageHeader';
import EmptyState from '@/components/common/EmptyState';
import type { JobFamily, Position } from '@/types';
import CreatePositionDialog from './_components/CreatePositionDialog';
import { CriteriaBadge, JdFlagChip, OwnerLabel, PositionStatusBadge } from './_components/PositionBadges';

export default function PositionsPage() {
  const { t } = useI18n();
  const router = useRouter();
  const [positions, setPositions] = useState<Position[]>([]);
  // Kept in the URL (?q=&status=) so Back and the sidebar reopen the same filtered list.
  const [search, setSearch] = useUrlState<string>('q', '');
  const [statusFilter, setStatusFilter] = useUrlState<'ALL' | Position['status']>('status', 'ALL', ['ALL', 'OPEN', 'PAUSED', 'CLOSED']);
  // Position owner / JD flag filters ('ME' = positions I run, 'NONE' = nobody runs it yet).
  const [ownerFilter, setOwnerFilter] = useUrlState<'ALL' | 'ME' | 'NONE'>('owner', 'ALL', ['ALL', 'ME', 'NONE']);
  const [flagFilter, setFlagFilter] = useUrlState<'ALL' | 'ANY'>('flag', 'ALL', ['ALL', 'ANY']);
  const [myId, setMyId] = useState('');
  // ADMIN / HR_LEAD hand each new position to a recruiter; a recruiter runs what they create.
  const [isGlobal, setIsGlobal] = useState(false);
  const [families, setFamilies] = useState<JobFamily[]>([]);
  const [loading, setLoading] = useState(true);
  useScrollMemory(!loading);
  const [error, setError] = useState<string | null>(null);
  const [applicationTotal, setApplicationTotal] = useState<number | null>(null);
  const [canCreate, setCanCreate] = useState(false);
  const [createDialogOpen, setCreateDialogOpen] = useState(false);

  const loadPositions = useCallback(async () => {
    try {
      setLoading(true);
      const [positions, stats, me] = await Promise.all([
        positionsApi.listAll(), dashboardApi.getSummary().catch(() => null), authApi.me(),
      ]);
      const mayCreate = me.data.system_roles?.some((role: string) => ['ADMIN', 'HR_LEAD', 'HR_RECRUITER'].includes(role)) ||
        me.data.position_assignments?.some((a: any) => ['HR_RECRUITER', 'HR_LEAD'].includes(a.position_role)) || false;
      setCanCreate(mayCreate);
      setMyId(me.data.user_id || '');
      setIsGlobal(me.data.system_roles?.some((role: string) => role === 'ADMIN' || role === 'HR_LEAD') || false);
      setPositions(positions);
      setError(null);
      // Job families (F2.01) only feed the create dialog; HM accounts cannot read them,
      // so don't ask (it was a 403 on every visit).
      if (mayCreate) rubricApi.listFamilies().then(res => setFamilies(res.data || [])).catch(() => setFamilies([]));
      setApplicationTotal(stats?.data?.total_applications ?? null);
    } catch (err: any) {
      setError(errorMessage(err, t("Không thể tải danh sách vị trí")));
    } finally {
      setLoading(false);
    }
  }, [t]);
  useEffect(() => { loadPositions(); }, [loadPositions]);

  const handleCreated = async (created: Position, templateVersionId: string) => {
    if (templateVersionId && created?.position_id) {
      // The template becomes a criteria DRAFT; HR and the Hiring Manager still approve it on the position page.
      try {
        await criteriaApi.applyTemplate(created.position_id, templateVersionId);
      } catch (err: any) {
        const detail = err.response?.data?.detail;
        setError(t("Đã tạo vị trí {0} nhưng chưa áp dụng được mẫu: {1}. Bạn có thể áp dụng lại bằng nút \"Áp dụng từ thư viện\" trên trang vị trí.",
          created.position_code || '', typeof detail === 'string' ? t(detail) : t("lỗi không xác định")));
        await loadPositions();
        return;
      }
      router.push(`/positions/${created.position_id}`);
      return;
    }
    await loadPositions();
  };

  const searchTerm = search.trim().toLowerCase();
  const visiblePositions = positions.filter(p =>
    (statusFilter === 'ALL' || p.status === statusFilter) &&
    (ownerFilter === 'ALL' || (ownerFilter === 'ME' ? p.owner_user_id === myId : !p.owner_user_id)) &&
    (flagFilter === 'ALL' || !!p.jd_flag) &&
    (!searchTerm || p.title.toLowerCase().includes(searchTerm) || p.position_code.toLowerCase().includes(searchTerm)));
  const emptyMessage = positions.length === 0 ? t("Chưa có vị trí trong phạm vi của bạn") : t("Không có vị trí phù hợp với bộ lọc");

  if (loading) {
    return (
      <Box sx={{ display: 'flex', justifyContent: 'center', mt: 10 }}>
        <CircularProgress color="secondary" />
      </Box>
    );
  }

  return (
    <Box>
      <PageHeader
        eyebrow={t('Tuyển dụng')}
        title={t("Danh sách vị trí tuyển dụng")}
        description={t("Quản lý các vị trí đang tuyển, tiêu chí đánh giá và hồ sơ ứng viên")}
        actions={canCreate ? (
          <Button
            variant="contained"
            color="secondary"
            startIcon={<AddIcon />}
            onClick={() => setCreateDialogOpen(true)}
          >{t("Tạo vị trí mới")}</Button>
        ) : undefined}
      />

      {error && (
        <Alert severity="error" sx={{ mb: 3 }} action={<Button color="inherit" onClick={loadPositions}>{t("Thử lại")}</Button>}>
          {t(error)}
        </Alert>
      )}

      {!error && <>
      {/* Summary Cards */}
      <Grid container spacing={{ xs: 2, sm: 2.5 }} sx={{ mb: 3 }}>
        <Grid item xs={6} md={3}>
          <Card variant="outlined">
            <CardContent sx={{ py: 2, '&:last-child': { pb: 2 } }}>
              <Typography variant="caption" color="text.secondary">{t("Vị trí đang mở")}</Typography>
              <Typography variant="h3" className="tabular-nums" sx={{ fontSize: 26, fontWeight: 700, color: 'primary.main', mt: 0.75 }}>
                {positions.filter(p => p.status === 'OPEN').length}
              </Typography>
            </CardContent>
          </Card>
        </Grid>
        <Grid item xs={6} md={3}>
          <Card variant="outlined">
            <CardContent sx={{ py: 2, '&:last-child': { pb: 2 } }}>
              <Typography variant="caption" color="text.secondary">{t("Tạm dừng")}</Typography>
              <Typography variant="h3" className="tabular-nums" sx={{ fontSize: 26, fontWeight: 700, color: 'warning.main', mt: 0.75 }}>
                {positions.filter(p => p.status === 'PAUSED').length}
              </Typography>
            </CardContent>
          </Card>
        </Grid>
        <Grid item xs={6} md={3}>
          <Card variant="outlined">
            <CardContent sx={{ py: 2, '&:last-child': { pb: 2 } }}>
              <Typography variant="caption" color="text.secondary">{t("Đã đóng")}</Typography>
              <Typography variant="h3" className="tabular-nums" sx={{ fontSize: 26, fontWeight: 700, color: 'text.secondary', mt: 0.75 }}>
                {positions.filter(p => p.status === 'CLOSED').length}
              </Typography>
            </CardContent>
          </Card>
        </Grid>
        <Grid item xs={6} md={3}>
          <Card variant="outlined">
            <CardContent sx={{ py: 2, '&:last-child': { pb: 2 } }}>
              <Typography variant="caption" color="text.secondary">{t("Tổng hồ sơ")}</Typography>
              <Typography variant="h3" className="tabular-nums" sx={{ fontSize: 26, fontWeight: 700, color: 'primary.main', mt: 0.75 }}>
                {applicationTotal ?? '—'}
              </Typography>
            </CardContent>
          </Card>
        </Grid>
      </Grid>

      {/* S-03: search by title/code and filter by position status. */}
      <Card variant="outlined" sx={{ mb: 2.5 }}>
        <CardContent sx={{ py: 1.75, '&:last-child': { pb: 1.75 }, display: 'flex', gap: 2, flexWrap: 'wrap', alignItems: 'center' }}>
          <TextField size="small" label={t("Tìm theo tên hoặc mã vị trí")} value={search}
            onChange={e => setSearch(e.target.value)} sx={{ minWidth: 260, flex: 1, maxWidth: 440 }} inputProps={{ maxLength: 200 }} />
          <TextField size="small" select label={t("Trạng thái")} value={statusFilter} sx={{ minWidth: 180 }}
            onChange={e => setStatusFilter(e.target.value as 'ALL' | Position['status'])}>
            <MenuItem value="ALL">{t("Tất cả")}</MenuItem>
            <MenuItem value="OPEN">{t("Đang mở")}</MenuItem>
            <MenuItem value="PAUSED">{t("Tạm dừng")}</MenuItem>
            <MenuItem value="CLOSED">{t("Đã đóng")}</MenuItem>
          </TextField>
          {canCreate && (
            <TextField size="small" select label={t("Người phụ trách")} value={ownerFilter} sx={{ minWidth: 200 }}
              onChange={e => setOwnerFilter(e.target.value as 'ALL' | 'ME' | 'NONE')}>
              <MenuItem value="ALL">{t("Tất cả")}</MenuItem>
              <MenuItem value="ME">{t("Bạn phụ trách")}</MenuItem>
              <MenuItem value="NONE">{t("Chưa có người phụ trách")}</MenuItem>
            </TextField>
          )}
          {canCreate && (
            <TextField size="small" select label={t("Cờ JD")} value={flagFilter} sx={{ minWidth: 180 }}
              onChange={e => setFlagFilter(e.target.value as 'ALL' | 'ANY')}>
              <MenuItem value="ALL">{t("Tất cả")}</MenuItem>
              <MenuItem value="ANY">{t("JD có cờ của HR Lead")}</MenuItem>
            </TextField>
          )}
          <Typography variant="caption" color="text.secondary" className="tabular-nums" sx={{ ml: 'auto' }}>
            {visiblePositions.length}/{positions.length}
          </Typography>
        </CardContent>
      </Card>

      {/* On small screens cards keep the actions and status visible without horizontal scrolling. */}
      <Box sx={{ display: { xs: 'grid', md: 'none' }, gap: 2 }}>
        {visiblePositions.length === 0 ? (
          <EmptyState title={emptyMessage} />
        ) : visiblePositions.map(pos => (
          <Card key={pos.position_id} variant="outlined">
            <CardContent>
              <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: 1 }}>
                <Box sx={{ minWidth: 0 }}>
                  <Typography variant="subtitle1" component="div" sx={{ fontWeight: 700, color: 'primary.main', overflowWrap: 'anywhere' }}>{pos.title}<JdFlagChip position={pos} /></Typography>
                  <Typography variant="caption" color="text.secondary" sx={{ overflowWrap: 'anywhere' }}>{pos.position_code} · {pos.department_name || pos.org_unit || t("Chưa có đơn vị")}</Typography>
                </Box>
                <PositionStatusBadge status={pos.status} />
              </Box>
              <Box sx={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', justifyContent: 'space-between', gap: 1, mt: 2 }}>
                <Box><Typography variant="caption" color="text.secondary" sx={{ display: 'block', mb: 0.5 }}>{t("Tiêu chí mới nhất")}</Typography><CriteriaBadge position={pos} /></Box>
                <Box><Typography variant="caption" color="text.secondary" sx={{ display: 'block', mb: 0.5 }}>{t("Người phụ trách")}</Typography><OwnerLabel position={pos} myId={myId} /></Box>
                <Button variant="outlined" size="small" onClick={() => router.push(`/positions/${pos.position_id}`)} aria-label={t("Xem vị trí {0}", pos.title)}>{t("Xem vị trí")}</Button>
              </Box>
            </CardContent>
          </Card>
        ))}
      </Box>

      {/* Wider screens retain the compact table. */}
      {visiblePositions.length === 0 ? (
        <Box sx={{ display: { xs: 'none', md: 'block' } }}>
          <EmptyState title={emptyMessage} />
        </Box>
      ) : (
        <TableContainer component={Paper} variant="outlined" sx={{ display: { xs: 'none', md: 'block' }, borderRadius: 2 }}>
          <Table aria-label={t("Danh sách vị trí tuyển dụng")}>
            <TableHead>
              <TableRow>
                <TableCell>{t("Mã vị trí")}</TableCell>
                <TableCell>{t("Tên vị trí")}</TableCell>
                <TableCell>{t("Đơn vị")}</TableCell>
                <TableCell>{t("Người phụ trách")}</TableCell>
                <TableCell>{t("Trạng thái")}</TableCell>
                <TableCell>{t("Tiêu chí mới nhất")}</TableCell>
                <TableCell align="right">{t("Thao tác")}</TableCell>
              </TableRow>
            </TableHead>
            <TableBody>
              {visiblePositions.map((pos) => (
                <TableRow
                  key={pos.position_id}
                  hover
                  onClick={() => router.push(`/positions/${pos.position_id}`)}
                  sx={{ cursor: 'pointer' }}
                >
                  <TableCell>
                    <Typography variant="body2" className="mono-code" sx={{ fontWeight: 600, color: 'primary.main' }}>
                      {pos.position_code}
                    </Typography>
                  </TableCell>
                  <TableCell>
                    <Typography variant="body2" component="div" sx={{ fontWeight: 600 }}>{pos.title}<JdFlagChip position={pos} /></Typography>
                  </TableCell>
                  <TableCell>
                    <Typography variant="body2" color="text.secondary">{pos.department_name || pos.org_unit || '-'}</Typography>
                  </TableCell>
                  <TableCell><OwnerLabel position={pos} myId={myId} /></TableCell>
                  <TableCell><PositionStatusBadge status={pos.status} /></TableCell>
                  <TableCell>
                    <CriteriaBadge position={pos} />
                  </TableCell>
                  <TableCell align="right" onClick={e => e.stopPropagation()}>
                    <IconButton
                      color="primary"
                      onClick={() => router.push(`/positions/${pos.position_id}`)}
                      aria-label={t("Xem vị trí {0}", pos.title)}
                    >
                      <VisibilityIcon />
                    </IconButton>
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </TableContainer>
      )}
      </>}

      <CreatePositionDialog open={createDialogOpen} onClose={() => setCreateDialogOpen(false)}
        isGlobal={isGlobal} myId={myId} families={families} onCreated={handleCreated} />
    </Box>
  );
}
