'use client';

import * as React from 'react';
import { useCallback, useEffect, useMemo, useState } from 'react';
import Link from 'next/link';
import {
  Alert, Box, Button, Card, CardContent, Checkbox, Chip, CircularProgress, Container, Divider,
  FormControlLabel, Grid, IconButton, InputAdornment, Stack, Table, TableBody, TableCell, TableHead, TableRow, TableSortLabel,
  TextField, ToggleButton, ToggleButtonGroup, Typography, useMediaQuery, useTheme,
} from '@mui/material';
import ViewModuleOutlinedIcon from '@mui/icons-material/ViewModuleOutlined';
import TableRowsOutlinedIcon from '@mui/icons-material/TableRowsOutlined';
import SearchIcon from '@mui/icons-material/Search';
import CloudUploadOutlinedIcon from '@mui/icons-material/CloudUploadOutlined';
import InsertDriveFileOutlinedIcon from '@mui/icons-material/InsertDriveFileOutlined';
import CloseIcon from '@mui/icons-material/Close';
import ArrowBackIcon from '@mui/icons-material/ArrowBack';
import ArrowForwardIcon from '@mui/icons-material/ArrowForward';
import CheckCircleOutlineIcon from '@mui/icons-material/CheckCircleOutline';
import LocationOnOutlinedIcon from '@mui/icons-material/LocationOnOutlined';
import BusinessOutlinedIcon from '@mui/icons-material/BusinessOutlined';
import WorkOutlineIcon from '@mui/icons-material/WorkOutline';
import LinkIcon from '@mui/icons-material/Link';
import { useI18n } from '@/i18n/I18nProvider';
import LanguageSwitcher from '@/i18n/LanguageSwitcher';
import CollapsibleText from '@/components/public/CollapsibleText';
import JdText from '@/components/public/JdText';
import {
  ApplyFaq, ApplyFooter, CommitmentBadges, HAS_HR_CONTACT, HiringProcess, JobSnapshot, NextStepsTimeline, WhyVinUni,
} from '@/components/public/ApplySections';
import { accountsEnabled, fetchMe, type CandidateProfile } from '@/lib/candidateAccount';
import {
  buildWithdrawalReceiptText, facetCounts, fetchPublicPositionDetail, fetchPublicPositions, filterPublicPositions,
  formatPostedDate, positionShareUrl, submitApplication, validateCv, type ApplyFailure, type PublicPosition, type PublicPositionDetail,
} from '@/lib/publicApply';

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

// Wording version is CONSENT_NOTICE_VERSION in lib/publicApply.ts. When it
// changes, update that constant and backend PUBLIC_INTAKE_NOTICE_VERSION together.
type SortKey = 'code' | 'title' | 'unit' | 'location' | 'level' | 'work_mode' | 'employment_type' | 'headcount' | 'opened_at';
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

export default function ApplyPage() {
  const { t } = useI18n();
  // Below the two-column layout the form sits under the whole job description, so the text is clamped there.
  const narrow = useMediaQuery(useTheme().breakpoints.down('lg'));
  const [positions, setPositions] = useState<PublicPosition[] | null>(null);
  const [loadError, setLoadError] = useState(false);
  const [search, setSearch] = useState('');
  const [unitFilter, setUnitFilter] = useState('');
  const [levelFilter, setLevelFilter] = useState('');
  const [modeFilter, setModeFilter] = useState('');
  const [typeFilter, setTypeFilter] = useState('');
  const [linkCopied, setLinkCopied] = useState(false);
  const [selected, setSelected] = useState<PublicPosition | null>(null);
  const [detail, setDetail] = useState<PublicPositionDetail | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [file, setFile] = useState<File | null>(null);
  const [dragOver, setDragOver] = useState(false);
  const [consentProcessing, setConsentProcessing] = useState(false);
  const [honeypot, setHoneypot] = useState('');
  const [fieldError, setFieldError] = useState<'MISSING' | 'TYPE' | 'SIZE' | 'CONSENT' | null>(null);
  const [failure, setFailure] = useState<ApplyFailure | null>(null);
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);
  const [withdrawalToken, setWithdrawalToken] = useState<string | null>(null);
  const [copiedToken, setCopiedToken] = useState(false);
  const [accountsOn, setAccountsOn] = useState(false);
  const [candidate, setCandidate] = useState<CandidateProfile | null>(null);
  useEffect(() => {
    accountsEnabled().then(async on => { setAccountsOn(on); if (on) setCandidate(await fetchMe()); });
  }, []);

  const load = useCallback(async () => {
    setLoadError(false);
    try {
      const list = await fetchPublicPositions();
      setPositions(list);
    } catch { setPositions([]); setLoadError(true); }
  }, []);
  useEffect(() => { load(); }, [load]);

  // The open job lives in the URL (?code=), so F5, the back button and copied links all land on the same job.
  useEffect(() => {
    if (!positions) return;
    const sync = () => {
      const code = new URLSearchParams(window.location.search).get('code');
      const match = code ? positions.find(p => p.code.toLowerCase() === code.trim().toLowerCase()) : undefined;
      setSelected(match || null);
      if (!match) setDone(false);
    };
    sync();
    window.addEventListener('popstate', sync);
    return () => window.removeEventListener('popstate', sync);
  }, [positions]);

  const openPosition = (position: PublicPosition | null) => {
    setFailure(null);
    setFieldError(null);
    setSelected(position);
    const url = position ? `/apply?code=${encodeURIComponent(position.code)}` : (view === 'table' ? '/apply?view=table' : '/apply');
    try { window.history.pushState(null, '', url); } catch { /* history unavailable: state still works */ }
    window.scrollTo({ top: 0 });
  };

  const copyLink = async () => {
    if (!selected) return;
    try {
      await navigator.clipboard.writeText(positionShareUrl(window.location.origin, selected.code));
      setLinkCopied(true);
      window.setTimeout(() => setLinkCopied(false), 2000);
    } catch { setLinkCopied(false); }
  };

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

  const unitFacets = useMemo(() => facetCounts(positions || [], 'unit'), [positions]);
  const locationCount = useMemo(
    () => new Set((positions || []).map(p => (p.location || '').trim()).filter(Boolean)).size,
    [positions],
  );
  const levelFacets = useMemo(() => facetCounts(positions || [], 'level'), [positions]);
  const modeFacets = useMemo(() => facetCounts(positions || [], 'work_mode'), [positions]);
  const typeFacets = useMemo(() => facetCounts(positions || [], 'employment_type'), [positions]);
  const visiblePositions = useMemo(
    () => filterPublicPositions(positions || [], { query: search, unit: unitFilter, level: levelFilter, workMode: modeFilter, employmentType: typeFilter }),
    [positions, search, unitFilter, levelFilter, modeFilter, typeFilter],
  );
  const filtersActive = Boolean(search.trim() || unitFilter || levelFilter || modeFilter || typeFilter);
  const activeFilterCount = [search.trim(), unitFilter, levelFilter, modeFilter, typeFilter].filter(Boolean).length;
  const clearFilters = () => { setSearch(''); setUnitFilter(''); setLevelFilter(''); setModeFilter(''); setTypeFilter(''); };

  // List view (cards or table) and table sorting; only UI preferences, nothing personal.
  const [view, setView] = useState<'cards' | 'table'>('cards');
  const [sort, setSort] = useState<{ key: SortKey | ''; dir: 'asc' | 'desc' }>({ key: '', dir: 'asc' });
  useEffect(() => {
    if (new URLSearchParams(window.location.search).get('view') === 'table') setView('table');
  }, []);
  const changeView = (next: 'cards' | 'table') => {
    setView(next);
    if (!selected) {
      try { window.history.replaceState(null, '', next === 'table' ? '/apply?view=table' : '/apply'); } catch { /* optional */ }
    }
  };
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

  // Header navigation: scroll to a block of the listing page (going back to the list first when a role is open).
  const goToSection = (id: string) => {
    const scroll = () => document.getElementById(id)?.scrollIntoView({ behavior: 'smooth', block: 'start' });
    if (selected || done) {
      setDone(false);
      openPosition(null);
      window.setTimeout(scroll, 150);
    } else {
      scroll();
    }
  };
  const navItems = [
    { id: 'vi-tri', label: t('Vị trí đang tuyển') },
    { id: 'tai-sao', label: t('Tại sao làm việc tại VinUni') },
    { id: 'quy-trinh', label: t('Quy trình tuyển dụng') },
    { id: 'cau-hoi', label: t('Câu hỏi thường gặp') },
    ...(HAS_HR_CONTACT ? [{ id: 'lien-he', label: t('Liên hệ') }] : []),
  ];
  const sameUnit = useMemo(
    () => (selected?.unit ? (positions || []).filter(p => p.unit === selected.unit && p.code !== selected.code).slice(0, 3) : []),
    [positions, selected],
  );

  const handleFilePick = (picked: File | null) => {
    setFile(picked);
    setFieldError(null);
    setFailure(null);
  };

  const handleDrop = (event: React.DragEvent) => {
    event.preventDefault();
    setDragOver(false);
    const dropped = event.dataTransfer.files?.[0] || null;
    if (dropped) handleFilePick(dropped);
  };

  const copyToken = async () => {
    if (!withdrawalToken) return;
    try {
      await navigator.clipboard.writeText(withdrawalToken);
      setCopiedToken(true);
      window.setTimeout(() => setCopiedToken(false), 2000);
    } catch {
      setCopiedToken(false);
    }
  };

  const downloadReceipt = () => {
    if (!withdrawalToken || !selected) return;
    const content = buildWithdrawalReceiptText(selected.code, selected.title, withdrawalToken, window.location.origin);
    const blob = new Blob([content], { type: 'text/plain;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `vinuni-receipt-${selected.code}.txt`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const resetForAnother = () => {
    setDone(false);
    openPosition(null);
    setDetail(null);
    setFile(null);
    setConsentProcessing(false);
    setFieldError(null);
    setFailure(null);
    setWithdrawalToken(null);
    setCopiedToken(false);
  };

  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!selected || busy) return;
    setFailure(null);
    const problem = validateCv(file);
    if (problem) { setFieldError(problem); return; }
    if (!consentProcessing) { setFieldError('CONSENT'); return; }
    setFieldError(null);
    setBusy(true);
    const result = await submitApplication(selected.code, file as File, consentProcessing, honeypot);
    setBusy(false);
    if (result.ok) { setWithdrawalToken(result.withdrawalToken ?? null); setDone(true); } else setFailure(result.failure);
  };

  const fieldMessage = fieldError === 'MISSING' ? t('Vui lòng chọn tệp CV.')
    : fieldError === 'TYPE' ? t('Chỉ hỗ trợ tệp PDF, DOCX, JPG hoặc PNG.')
    : fieldError === 'SIZE' ? t('Tệp phải có nội dung và không vượt quá 10 MB.')
    : fieldError === 'CONSENT' ? t('Cần đồng ý cho phép sử dụng thông tin hồ sơ để ứng tuyển.') : '';
  const failureMessage = failure === 'RATE_LIMIT' ? t('Bạn đã gửi quá nhiều lần. Vui lòng thử lại sau.')
    : failure === 'UNAVAILABLE' ? t('Hệ thống tạm thời chưa nhận hồ sơ. Vui lòng thử lại sau.')
    : failure === 'POSITION_CLOSED' ? t('Vị trí không còn nhận hồ sơ.')
    : failure === 'NOTICE_CHANGED' ? t('Nội dung đồng ý đã thay đổi. Vui lòng tải lại trang trước khi nộp hồ sơ.')
    : failure === 'CONSENT' ? t('Cần đồng ý cho phép sử dụng thông tin hồ sơ để ứng tuyển.')
    : failure === 'FILE' ? t('Không thể nhận tệp này. Vui lòng kiểm tra định dạng (PDF, DOCX, JPG, PNG) và thử lại.')
    : failure === 'NETWORK' ? t('Không thể kết nối. Vui lòng thử lại.') : '';

  return (
    <Box sx={{ minHeight: '100vh', bgcolor: '#F6F8FB', display: 'flex', flexDirection: 'column' }}>
      {/* Clean Academic Light top brand bar */}
      <Box
        component="header"
        sx={{
          position: 'sticky',
          top: 0,
          zIndex: 20,
          bgcolor: 'rgba(255,255,255,0.92)',
          backdropFilter: 'blur(10px)',
          borderBottom: '1px solid #E5EAF0',
        }}
      >
        <Container maxWidth="lg" sx={{ height: 60, display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 2 }}>
          <Stack
            direction="row"
            spacing={1.5}
            alignItems="center"
            role="button"
            tabIndex={0}
            onClick={() => { setDone(false); openPosition(null); }}
            onKeyDown={e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); setDone(false); openPosition(null); } }}
            sx={{ flexShrink: 0, cursor: 'pointer' }}
          >
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img src="/vinuni-logo.png" alt="VinUniversity" height={30} style={{ display: 'block' }} />
            <Divider orientation="vertical" flexItem sx={{ my: 1.5, display: { xs: 'none', sm: 'block', md: 'none' } }} />
            <Typography component="span" sx={{ fontWeight: 700, fontSize: 14, color: '#0A2B57', whiteSpace: 'nowrap', display: { xs: 'none', sm: 'inline', md: 'none' } }}>
              {t('Cơ hội nghề nghiệp tại VinUni')}
            </Typography>
          </Stack>
          <Stack component="nav" aria-label={t('Điều hướng trang')} direction="row" spacing={0.25} sx={{ display: { xs: 'none', md: 'flex' }, flexGrow: 1, justifyContent: 'center' }}>
            {navItems.map(n => (
              <Button key={n.id} size="small" color="inherit" onClick={() => goToSection(n.id)} sx={{ color: '#334155', fontWeight: 600, whiteSpace: 'nowrap' }}>
                {n.label}
              </Button>
            ))}
          </Stack>
          <Stack direction="row" spacing={1.5} alignItems="center">
            {accountsOn && (
              <Button component={Link} href="/apply/account" size="small" variant="outlined" sx={{ whiteSpace: 'nowrap' }}>
                {candidate ? candidate.display_name : t('Đăng nhập bằng Google')}
              </Button>
            )}
            <Button component={Link} href="/apply/withdraw" size="small" color="inherit" sx={{ color: '#475569', display: { xs: 'none', xl: 'inline-flex' }, whiteSpace: 'nowrap' }}>
              {t('Rút lại đồng ý Talent Pool')}
            </Button>
            <LanguageSwitcher />
          </Stack>
        </Container>
        {!selected && !done && (
          <Box
            component="nav"
            aria-label={t('Điều hướng nhanh trên di động')}
            sx={{
              display: { xs: 'flex', md: 'none' },
              overflowX: 'auto',
              gap: 0.75,
              px: 2,
              py: 1,
              borderTop: '1px solid #EEF2F7',
              bgcolor: '#F8FAFC',
              scrollbarWidth: 'none',
              '&::-webkit-scrollbar': { display: 'none' },
            }}
          >
            {navItems.map(n => (
              <Button
                key={n.id}
                size="small"
                variant="text"
                onClick={() => goToSection(n.id)}
                sx={{
                  color: '#0A2B57',
                  fontWeight: 600,
                  fontSize: 12.5,
                  whiteSpace: 'nowrap',
                  flexShrink: 0,
                  minHeight: 36,
                  px: 1.25,
                  borderRadius: '999px',
                  bgcolor: '#FFFFFF',
                  border: '1px solid #E2E8F0',
                }}
              >
                {n.label}
              </Button>
            ))}
          </Box>
        )}
      </Box>

      {/* Hero with integrated search and live stats (position listing only) */}
      {!selected && !done && (
        <Box
          sx={{
            background: 'linear-gradient(135deg, #0A2B57 0%, #134D8B 100%)',
            color: '#FFFFFF',
            borderBottom: '3px solid #C72127',
            py: { xs: 3, md: 5.5 },
          }}
        >
          <Container maxWidth="lg">
            <Grid container spacing={{ xs: 2.5, md: 5 }} alignItems="stretch">
              <Grid item xs={12} md={7} sx={{ display: 'flex', flexDirection: 'column', justifyContent: 'center' }}>
                <Typography variant="overline" sx={{ color: 'rgba(255,255,255,0.75)', letterSpacing: '0.1em' }}>
                  VinUniversity Careers
                </Typography>
                <Typography component="h1" sx={{ fontSize: { xs: 26, md: 40 }, fontWeight: 700, letterSpacing: '-0.02em', lineHeight: 1.15, mt: 0.75 }}>
                  {t('Cùng xây dựng VinUniversity')}
                </Typography>
                <Typography sx={{ color: 'rgba(255,255,255,0.85)', mt: 1.25, fontSize: { xs: 14.5, md: 16.5 } }}>
                  {t('Khám phá các vị trí đang mở tại các phòng ban và đơn vị của VinUniversity, rồi nộp hồ sơ trực tuyến trong vài phút.')}
                </Typography>
                <TextField
                  fullWidth
                  size="medium"
                  disabled={loadError}
                  placeholder={loadError ? t('Danh sách vị trí tạm thời chưa tải được...') : t('Tìm theo tên vị trí, mã tuyển dụng, đơn vị hoặc địa điểm...')}
                  value={search}
                  onChange={e => setSearch(e.target.value)}
                  inputProps={{ 'aria-label': t('Tìm vị trí') }}
                  sx={{ mt: 2.5, bgcolor: '#fff', borderRadius: '10px', '& fieldset': { border: 'none' } }}
                  InputProps={{
                    startAdornment: (
                      <InputAdornment position="start">
                        <SearchIcon sx={{ color: '#64748B' }} />
                      </InputAdornment>
                    ),
                    endAdornment: search.trim() ? (
                      <InputAdornment position="end">
                        <IconButton size="small" aria-label={t('Xóa từ khóa tìm kiếm')} onClick={() => setSearch('')}>
                          <CloseIcon fontSize="small" />
                        </IconButton>
                      </InputAdornment>
                    ) : undefined,
                  }}
                />
                {unitFacets.length > 1 && (
                  <Stack direction="row" spacing={1} alignItems="center" flexWrap="wrap" useFlexGap sx={{ mt: 2 }}>
                    <Typography sx={{ color: 'rgba(255,255,255,0.75)', fontSize: 13, fontWeight: 600 }}>{t('Duyệt theo đơn vị:')}</Typography>
                    {unitFacets.slice(0, 5).map(f => (
                      <Chip
                        key={f.value}
                        size="small"
                        clickable
                        label={`${f.value} (${f.count})`}
                        onClick={() => setUnitFilter(unitFilter === f.value ? '' : f.value)}
                        sx={{
                          color: '#fff', fontWeight: 600, border: '1px solid rgba(255,255,255,0.35)',
                          bgcolor: unitFilter === f.value ? 'rgba(255,255,255,0.28)' : 'rgba(255,255,255,0.08)',
                          '&:hover': { bgcolor: 'rgba(255,255,255,0.2)' },
                        }}
                      />
                    ))}
                  </Stack>
                )}
                {positions && positions.length > 0 && (
                  <Stack direction="row" spacing={{ xs: 3, md: 4.5 }} sx={{ mt: 3 }} data-testid="hero-stats">
                    {[
                      [positions.length, t('vị trí đang mở')],
                      [unitFacets.length, t('đơn vị')],
                      ...(locationCount > 0 ? [[locationCount, t('địa điểm')]] : []),
                    ].map(([n, label]) => (
                      <Box key={String(label)}>
                        <Typography sx={{ fontSize: { xs: 24, md: 32 }, fontWeight: 700, lineHeight: 1 }}>{n}</Typography>
                        <Typography sx={{ color: 'rgba(255,255,255,0.78)', fontSize: 13, mt: 0.5 }}>{label}</Typography>
                      </Box>
                    ))}
                  </Stack>
                )}
                {/* Compact mobile step summary so the positions section stays above/near the fold */}
                <Typography
                  sx={{
                    display: { xs: 'block', md: 'none' },
                    mt: 2,
                    px: 1.5,
                    py: 1,
                    borderRadius: '8px',
                    bgcolor: 'rgba(255,255,255,0.1)',
                    border: '1px solid rgba(255,255,255,0.18)',
                    fontSize: 12.5,
                    color: 'rgba(255,255,255,0.9)',
                    fontWeight: 500,
                  }}
                >
                  {t('1. Chọn vị trí · 2. Tải CV lên · 3. HR liên hệ nếu phù hợp')}
                </Typography>
              </Grid>
              <Grid item xs={12} md={5} sx={{ display: { xs: 'none', md: 'block' } }}>
                <Box sx={{ height: '100%', bgcolor: 'rgba(255,255,255,0.1)', border: '1px solid rgba(255,255,255,0.22)', borderRadius: '14px', p: { xs: 2.5, md: 3 }, display: 'flex', flexDirection: 'column', justifyContent: 'center' }}>
                  <Typography component="h2" sx={{ fontSize: 17, fontWeight: 700, mb: 2 }}>{t('Ứng tuyển trong 3 bước')}</Typography>
                  <Stack spacing={2}>
                    {[
                      [t('Chọn vị trí'), t('Xem mô tả công việc và yêu cầu của đơn vị tuyển dụng.')],
                      [t('Tải CV lên'), t('PDF, DOCX, JPG hoặc PNG, tối đa 10 MB.')],
                      [t('HR xem xét & liên hệ'), t('Bộ phận Nhân sự rà soát hồ sơ và liên hệ trực tiếp nếu phù hợp.')],
                    ].map(([title, body], i) => (
                      <Stack key={title} direction="row" spacing={1.75} alignItems="flex-start">
                        <Box sx={{ width: 28, height: 28, borderRadius: '50%', bgcolor: '#C72127', color: '#fff', fontSize: 13, fontWeight: 700, display: 'grid', placeItems: 'center', flexShrink: 0 }}>{i + 1}</Box>
                        <Box>
                          <Typography sx={{ fontWeight: 600, fontSize: 14.5 }}>{title}</Typography>
                          <Typography sx={{ color: 'rgba(255,255,255,0.8)', fontSize: 13.5 }}>{body}</Typography>
                        </Box>
                      </Stack>
                    ))}
                  </Stack>
                  <Divider sx={{ my: 2.25, borderColor: 'rgba(255,255,255,0.2)' }} />
                  <Typography sx={{ color: 'rgba(255,255,255,0.85)', fontSize: 13 }}>
                    {t('Nộp ẩn danh vẫn được. Đăng nhập bằng Google để theo dõi hồ sơ đã gửi tới HR chưa.')}
                  </Typography>
                  {accountsOn && (
                    <Button
                      component={Link}
                      href="/apply/account"
                      size="small"
                      variant="contained"
                      sx={{ mt: 1.5, alignSelf: 'flex-start', bgcolor: '#fff', color: '#0A2B57', fontWeight: 700, '&:hover': { bgcolor: '#E8EEF7' } }}
                    >
                      {candidate ? t('Xem hồ sơ đã nộp') : t('Đăng nhập để theo dõi hồ sơ')}
                    </Button>
                  )}
                </Box>
              </Grid>
            </Grid>
          </Container>
        </Box>
      )}

      <Container id="vi-tri" maxWidth="lg" sx={{ py: { xs: 3, md: 4.5 }, flexGrow: 1, scrollMarginTop: 76 }}>
        {done ? (
          <Card sx={{ maxWidth: 680, mx: 'auto', overflow: 'hidden' }}>
            <Box sx={{ height: 4, bgcolor: '#067647' }} />
            <CardContent sx={{ p: { xs: 3, md: 4 } }}>
              <Stack spacing={2.5}>
                <Stack direction="row" spacing={1.5} alignItems="center" role="status">
                  <CheckCircleOutlineIcon sx={{ fontSize: 34, color: '#067647' }} />
                  <Box>
                    <Typography variant="h2" sx={{ color: '#0F172A' }}>{t('Đã nhận hồ sơ của bạn.')}</Typography>
                    <Typography variant="body2" color="text.secondary">
                      {t('Bộ phận Nhân sự sẽ xem xét hồ sơ và liên hệ nếu phù hợp.')}
                    </Typography>
                  </Box>
                </Stack>
                {withdrawalToken && (
                  <Box sx={{ p: 2, bgcolor: '#F8FAFC', border: '1px solid #E2E8F0', borderRadius: '10px' }}>
                    <Typography variant="body2" sx={{ fontWeight: 600, color: '#0F172A' }}>
                      {t('Mã để rút lại đồng ý dùng hồ sơ cho các vị trí khác. Hãy lưu mã này, hệ thống chỉ hiển thị một lần:')}
                    </Typography>
                    <Typography
                      component="code"
                      className="mono-code"
                      sx={{
                        display: 'block',
                        wordBreak: 'break-all',
                        fontSize: 12.5,
                        mt: 1,
                        p: 1.25,
                        bgcolor: '#FFFFFF',
                        border: '1px solid #CBD5E1',
                        borderRadius: '8px',
                        color: '#0A2B57',
                      }}
                    >
                      {withdrawalToken}
                    </Typography>
                    <Stack direction="row" spacing={1.25} alignItems="center" sx={{ mt: 1.5 }} flexWrap="wrap" useFlexGap>
                      <Button size="small" variant="contained" onClick={copyToken}>
                        {copiedToken ? t('Đã sao chép mã') : t('Sao chép mã')}
                      </Button>
                      <Button size="small" variant="outlined" onClick={downloadReceipt}>
                        {t('Tải biên nhận (.txt)')}
                      </Button>
                      <Typography variant="caption" color="text.secondary">
                        {t('Rút lại đồng ý tại')}{' '}
                        <Link href="/apply/withdraw" style={{ color: '#0A2B57', fontWeight: 600 }}>/apply/withdraw</Link>
                      </Typography>
                    </Stack>
                  </Box>
                )}
                <NextStepsTimeline />
                {sameUnit.length > 0 && (
                  <Box>
                    <Typography variant="body2" sx={{ fontWeight: 700, color: '#0F172A', mb: 1 }}>
                      {t('Các vị trí khác tại')} {selected?.unit}
                    </Typography>
                    <Stack spacing={1}>
                      {sameUnit.map(p => (
                        <Button
                          key={p.code}
                          variant="outlined"
                          color="inherit"
                          sx={{ justifyContent: 'space-between', textAlign: 'left' }}
                          endIcon={<ArrowForwardIcon fontSize="small" />}
                          onClick={() => { setDone(false); setWithdrawalToken(null); setFile(null); setConsentProcessing(false); openPosition(p); }}
                        >
                          {p.title}
                        </Button>
                      ))}
                    </Stack>
                  </Box>
                )}
                <Box>
                  <Button variant="outlined" onClick={resetForAnother}>{t('Ứng tuyển vị trí khác')}</Button>
                </Box>
              </Stack>
            </CardContent>
          </Card>
        ) : selected ? (
          <Box>
            <Button
              size="small"
              startIcon={<ArrowBackIcon fontSize="small" />}
              onClick={() => openPosition(null)}
              sx={{ mb: 2, color: '#475569' }}
            >
              {t('Quay lại danh sách vị trí')}
            </Button>

            {/* 2-Column Editorial Job Detail + Sticky Apply Card */}
            <Grid container spacing={3} alignItems="flex-start">
              <Grid item xs={12} lg={7.5}>
                <Card>
                  <CardContent sx={{ p: { xs: 2.5, md: 3.5 } }}>
                    <Stack direction="row" spacing={1} flexWrap="wrap" useFlexGap sx={{ mb: 1.5 }}>
                      <Chip size="small" label={selected.code} className="mono-code" sx={{ bgcolor: '#EEF4FC', color: '#0A2B57', border: '1px solid #C7DDF7' }} />
                      {selected.employment_type && <Chip size="small" label={selected.employment_type} variant="outlined" />}
                    </Stack>
                    <Stack direction="row" spacing={1} alignItems="flex-start" justifyContent="space-between">
                      <Typography component="h1" variant="h1" sx={{ color: '#0F172A' }}>{selected.title}</Typography>
                      <Button size="small" variant="outlined" color="inherit" startIcon={<LinkIcon fontSize="small" />} onClick={copyLink} sx={{ flexShrink: 0, whiteSpace: 'nowrap' }}>
                        {linkCopied ? t('Đã sao chép liên kết') : t('Sao chép liên kết')}
                      </Button>
                    </Stack>
                    <JobSnapshot position={{ ...selected, ...(detail || {}) }} />

                    {narrow && (
                      <Button
                        variant="contained"
                        fullWidth
                        sx={{ mt: 2, minHeight: 44 }}
                        onClick={() => document.getElementById('apply-form')?.scrollIntoView({ behavior: 'smooth', block: 'start' })}
                      >
                        {t('Nộp hồ sơ ngay')}
                      </Button>
                    )}

                    <Divider sx={{ my: 2.5 }} />

                    {detailLoading && <CircularProgress size={22} aria-label={t('Đang tải')} />}

                    {detail?.posting_content && (
                      <Box sx={{ mb: 3 }}>
                        <Typography variant="h3" sx={{ color: '#0A2B57', mb: 1 }}>{t('Thông tin tuyển dụng')}</Typography>
                        <CollapsibleText enabled={narrow}>
                          <JdText text={detail.posting_content} />
                        </CollapsibleText>
                      </Box>
                    )}

                    {detail?.jd && (
                      <Box>
                        {detail?.posting_content && <Divider sx={{ my: 2.5 }} />}
                        <Typography variant="h3" sx={{ color: '#0A2B57', mb: 1 }}>{t('Mô tả công việc')}</Typography>
                        <CollapsibleText enabled={narrow}>
                          <JdText text={detail.jd} body2 />
                        </CollapsibleText>
                      </Box>
                    )}
                  </CardContent>
                </Card>
              </Grid>

              <Grid item xs={12} lg={4.5} sx={{ position: { lg: 'sticky' }, top: { lg: 80 } }}>
                <Card component="form" id="apply-form" onSubmit={submit} noValidate sx={{ overflow: 'hidden', scrollMarginTop: 76 }}>
                  <Box sx={{ height: 3.5, bgcolor: '#C72127' }} />
                  <CardContent sx={{ p: { xs: 2.5, md: 3 } }}>
                    <Typography variant="h3" sx={{ color: '#0F172A', mb: 0.5 }}>{t('Nộp hồ sơ ứng tuyển')}</Typography>
                    <Typography variant="caption" color="text.secondary" display="block" sx={{ mb: 1.5 }}>
                      {t('PDF, DOCX, JPG hoặc PNG, tối đa 10 MB.')}
                    </Typography>
                    <CommitmentBadges />

                    {accountsOn && (candidate?.profile_complete ? (
                      <Alert severity="success" sx={{ mb: 2 }}>
                        {t('Bạn đang nộp hồ sơ với tài khoản')} <strong>{candidate.display_name}</strong> ({candidate.email}, {candidate.phone})
                      </Alert>
                    ) : candidate ? (
                      <Alert severity="info" sx={{ mb: 2 }}>
                        <Link href="/apply/account" style={{ color: '#0A2B57', fontWeight: 600 }}>{t('Hoàn tất thông tin tài khoản')}</Link>{' '}
                        {t('để hồ sơ được gắn với tài khoản của bạn.')}
                      </Alert>
                    ) : (
                      <Alert severity="info" sx={{ mb: 2 }}>
                        <Link href="/apply/account" style={{ color: '#0A2B57', fontWeight: 600 }}>{t('Đăng nhập bằng Google')}</Link>{' '}
                        {t('để lưu họ tên, email, số điện thoại và theo dõi hồ sơ đã nộp. Bạn cũng có thể nộp không cần tài khoản.')}
                      </Alert>
                    ))}

                    <Stack spacing={2}>
                      {/* Drag-and-drop CV upload zone */}
                      {file ? (
                        <Box
                          sx={{
                            p: 1.5,
                            borderRadius: '10px',
                            border: '1px solid #C7DDF7',
                            bgcolor: '#EEF4FC',
                            display: 'flex',
                            alignItems: 'center',
                            justifyContent: 'space-between',
                            gap: 1,
                          }}
                        >
                          <Stack direction="row" spacing={1.25} alignItems="center" sx={{ minWidth: 0 }}>
                            <InsertDriveFileOutlinedIcon sx={{ color: '#0A2B57', flexShrink: 0 }} />
                            <Box sx={{ minWidth: 0 }}>
                              <Typography variant="body2" noWrap sx={{ fontWeight: 600, color: '#0A2B57' }}>{file.name}</Typography>
                              <Typography variant="caption" color="text.secondary" className="tabular-nums">
                                {formatBytes(file.size)}
                              </Typography>
                            </Box>
                          </Stack>
                          <IconButton size="small" onClick={() => handleFilePick(null)} aria-label={t('Xóa tệp đã chọn')}>
                            <CloseIcon fontSize="small" />
                          </IconButton>
                        </Box>
                      ) : (
                        <Box
                          component="label"
                          onDragOver={e => { e.preventDefault(); setDragOver(true); }}
                          onDragLeave={() => setDragOver(false)}
                          onDrop={handleDrop}
                          sx={{
                            display: 'flex',
                            flexDirection: 'column',
                            alignItems: 'center',
                            justifyContent: 'center',
                            textAlign: 'center',
                            py: 3.25,
                            px: 2,
                            borderRadius: '10px',
                            border: '1.5px dashed',
                            borderColor: dragOver ? '#0A2B57' : '#CBD5E1',
                            bgcolor: dragOver ? '#EEF4FC' : '#F8FAFC',
                            cursor: 'pointer',
                            transition: 'border-color 0.15s ease, background-color 0.15s ease',
                            '&:hover': { borderColor: '#0A2B57', bgcolor: '#F1F5FA' },
                          }}
                        >
                          <CloudUploadOutlinedIcon sx={{ fontSize: 32, color: '#0A2B57', mb: 0.75 }} />
                          <Typography variant="body2" sx={{ fontWeight: 600, color: '#0F172A' }}>
                            {t('Kéo thả CV vào đây hoặc bấm để chọn tệp')}
                          </Typography>
                          <Typography variant="caption" color="text.secondary" sx={{ mt: 0.25 }}>
                            PDF, DOCX, JPG, PNG · Max 10 MB
                          </Typography>
                          <input
                            type="file"
                            hidden
                            disabled={busy}
                            accept=".pdf,.docx,.jpg,.jpeg,.png"
                            onChange={e => handleFilePick(e.target.files?.[0] || null)}
                          />
                        </Box>
                      )}

                      {/* Trust & format note */}
                      <Typography variant="caption" color="text.secondary" sx={{ display: 'block', lineHeight: 1.45 }}>
                        {t('Ưu tiên PDF để giữ nguyên bố cục. VinUniversity không thu bất kỳ khoản phí nào trong quá trình tuyển dụng.')}
                      </Typography>

                      <Box sx={{ p: 1.5, bgcolor: '#F8FAFC', borderRadius: '10px', border: '1px solid #E5EAF0' }}>
                        <FormControlLabel
                          required
                          sx={{ alignItems: 'flex-start', m: 0 }}
                          control={
                            <Checkbox
                              size="small"
                              sx={{ pt: 0.25, pr: 1 }}
                              disabled={busy}
                              checked={consentProcessing}
                              onChange={e => { setConsentProcessing(e.target.checked); setFieldError(null); }}
                            />
                          }
                          label={
                            <Typography variant="caption" sx={{ color: '#1E293B', lineHeight: 1.55, display: 'block' }}>
                              {t('Tôi đồng ý cho VinUniversity xử lý hồ sơ, bao gồm hỗ trợ đánh giá bằng AI, để ứng tuyển vị trí này và tham gia Talent Pool cho các vị trí phù hợp khác. Hồ sơ được lưu tối đa 5 năm kể từ khi vị trí tuyển dụng đóng; quyền dùng lại trong Talent Pool có hiệu lực 5 năm từ ngày đồng ý.')}
                            </Typography>
                          }
                        />
                        <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mt: 1, pl: 3.5, lineHeight: 1.45 }}>
                          {t('Bạn cần đồng ý để nộp hồ sơ. Sau khi nộp, bạn nhận mã để rút lại đồng ý dùng hồ sơ cho vị trí khác; mã chỉ hiển thị một lần.')}
                        </Typography>
                      </Box>

                      {/* Honeypot: invisible to people and assistive technology; bots fill it in. */}
                      <Box aria-hidden="true" sx={{ position: 'absolute', left: '-10000px', width: 1, height: 1, overflow: 'hidden' }}>
                        <label>Website<input tabIndex={-1} autoComplete="off" value={honeypot} onChange={e => setHoneypot(e.target.value)} /></label>
                      </Box>

                      {fieldMessage && <Alert severity="error" role="alert">{fieldMessage}</Alert>}
                      {failureMessage && <Alert severity="error" role="alert">{failureMessage}</Alert>}

                      <Button
                        type="submit"
                        variant="contained"
                        color="secondary"
                        size="large"
                        fullWidth
                        disabled={busy}
                      >
                        {busy ? <CircularProgress size={20} color="inherit" aria-label={t('Đang gửi')} /> : t('Gửi hồ sơ')}
                      </Button>
                    </Stack>
                  </CardContent>
                </Card>
              </Grid>
            </Grid>
          </Box>
        ) : (
          <Stack spacing={2.5}>
            {/* Multi-dimension filters */}
            {positions && positions.length > 0 && (
              <Card>
                <CardContent sx={{ py: 2 }}>
                  <Stack spacing={1.5}>
                    {([
                      [t('Đơn vị'), unitFacets, unitFilter, setUnitFilter],
                      [t('Cấp bậc'), levelFacets, levelFilter, setLevelFilter],
                      [t('Hình thức làm việc'), modeFacets, modeFilter, setModeFilter],
                      [t('Loại hợp đồng'), typeFacets, typeFilter, setTypeFilter],
                    ] as [string, { value: string; count: number }[], string, (v: string) => void][])
                      .filter(([, facets]) => facets.length > 0)
                      .map(([label, facets, current, setCurrent]) => (
                        <Stack key={label} direction="row" spacing={1} alignItems="center" flexWrap="wrap" useFlexGap>
                          <Typography variant="caption" sx={{ fontWeight: 700, color: '#475569', minWidth: 120 }}>{label}</Typography>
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
                      <Stack direction="row" spacing={1.5} alignItems="center" flexWrap="wrap" useFlexGap>
                        {activeFilterCount > 0 && (
                          <Chip size="small" color="primary" variant="outlined" label={t('Đang lọc: {0}', activeFilterCount)} />
                        )}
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
                    onClick={() => openPosition(position)}
                    onKeyDown={e => { if (e.key === 'Enter') openPosition(position); }}
                    sx={{
                      height: '100%',
                      display: 'flex',
                      flexDirection: 'column',
                      cursor: 'pointer',
                      '&:hover': {
                        borderColor: '#0A2B57',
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
                            sx={{ bgcolor: '#EEF4FC', color: '#0A2B57', border: '1px solid #C7DDF7', fontSize: 11 }}
                          />
                          {position.opened_at && (
                            <Typography variant="caption" color="text.secondary">{formatPostedDate(position.opened_at)}</Typography>
                          )}
                        </Stack>
                        <Typography variant="h3" sx={{ color: '#0F172A', mb: 0.75 }}>{position.title}</Typography>
                        <Stack direction="row" spacing={1.5} flexWrap="wrap" useFlexGap sx={{ color: '#64748B' }}>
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
                          onClick={e => { e.stopPropagation(); openPosition(position); }}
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
              <Box sx={{ overflowX: 'auto', bgcolor: '#fff', border: '1px solid #E5EAF0', borderRadius: '12px' }} data-testid="positions-table">
                <Table size="small" aria-label={t('Bảng danh sách vị trí')} sx={{ '& .MuiTableCell-root': { px: 0.9, py: 1.25, fontSize: 13 } }}>
                  <TableHead>
                    <TableRow>
                      {tableColumns(t).map(c => (
                        <TableCell key={c.key} sortDirection={sort.key === c.key ? sort.dir : false} sx={{ fontWeight: 700, whiteSpace: 'nowrap', bgcolor: '#F8FAFC' }}>
                          <TableSortLabel active={sort.key === c.key} direction={sort.key === c.key ? sort.dir : 'asc'} onClick={() => toggleSort(c.key)}>
                            {c.label}
                          </TableSortLabel>
                        </TableCell>
                      ))}
                      <TableCell sx={{ bgcolor: '#F8FAFC' }} />
                    </TableRow>
                  </TableHead>
                  <TableBody>
                    {sortedPositions.map(p => (
                      <TableRow key={p.code} hover onClick={() => openPosition(p)} sx={{ cursor: 'pointer' }}>
                        <TableCell className="mono-code" sx={{ whiteSpace: 'nowrap', color: '#0A2B57', fontWeight: 600 }}>{p.code}</TableCell>
                        <TableCell sx={{ minWidth: 140, fontWeight: 600, color: '#0F172A' }}>{p.title}</TableCell>
                        <TableCell>{p.unit || '-'}</TableCell>
                        <TableCell>{p.location || '-'}</TableCell>
                        <TableCell>{p.level || '-'}</TableCell>
                        <TableCell>{p.work_mode || '-'}</TableCell>
                        <TableCell>{p.employment_type || '-'}</TableCell>
                        <TableCell align="right">{p.headcount || '-'}</TableCell>
                        <TableCell sx={{ whiteSpace: 'nowrap' }}>{p.opened_at ? formatPostedDate(p.opened_at) : '-'}</TableCell>
                        <TableCell align="right">
                          <Button size="small" variant="contained" onClick={e => { e.stopPropagation(); openPosition(p); }}>{t('Ứng tuyển')}</Button>
                        </TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              </Box>
            )}
          </Stack>
        )}
      </Container>

      {!selected && !done && (
        <>
          <WhyVinUni />
          <HiringProcess />
          <ApplyFaq />
        </>
      )}

      <ApplyFooter accountsOn={accountsOn} />
    </Box>
  );
}
