'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import { Alert, Box, Button, Card, CardContent, CircularProgress, FormControl, Grid, InputLabel, MenuItem, Select, Table, TableBody, TableCell, TableContainer, TableHead, TableRow, Typography } from '@mui/material';
import RefreshIcon from '@mui/icons-material/Refresh';
import { useI18n } from '@/i18n/I18nProvider';
import { adminApi } from '@/lib/api';

type StepLatency = { step: string; p95_ms: number | null; samples: number };
type StepErrors = { step: string; errors: number };
type QualityDay = { day: string; evidence_coverage: number | null; unclear_criterion_count: number | null };
type DecisionDay = { day: string; rule_decided_count: number | null; llm_decided_count: number | null };
type Summary = {
  available: boolean;
  degraded_reason: 'disabled' | 'not_configured' | 'unavailable' | null;
  days: number;
  environment: string | null;
  sample_rate: number;
  generated_at: string;
  widgets: {
    latency_by_step: StepLatency[];
    errors_by_step: StepErrors[];
    quality_daily: QualityDay[];
    decision_sources_daily: DecisionDay[];
  };
  totals: { assessments: number; errors: number };
};

export default function AiQuality() {
  const { t, dateLocale } = useI18n();
  const [days, setDays] = useState(7);
  const [data, setData] = useState<Summary | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(false);
  const request = useRef(0);

  const load = useCallback(async () => {
    const id = ++request.current;
    setLoading(true); setError(false);
    try {
      const response = await adminApi.getAiObservabilitySummary({ days });
      if (request.current === id) setData(response.data);
    } catch {
      if (request.current === id) { setError(true); setData(null); }
    } finally {
      if (request.current === id) setLoading(false);
    }
  }, [days]);
  // Rời tab hoặc đổi khoảng thời gian thì vô hiệu hoá phản hồi đang bay, để số
  // của khoảng cũ không đè lên khoảng mới. `counter` là bản sao theo lint, không
  // phải một ref thứ hai.
  useEffect(() => { const counter = request; load(); return () => { counter.current++; }; }, [load]);

  const nf = (value: number | null | undefined) => value == null ? '—' : new Intl.NumberFormat(dateLocale).format(value);
  const shortStep = (step: string) => step.replace(/^hra\./, '');
  const pct = (value: number | null | undefined) => value == null ? '—' : `${(value * 100).toFixed(1)}%`;
  const maxLatency = Math.max(1, ...(data?.widgets.latency_by_step || []).map(item => item.p95_ms || 0));
  const reason = data?.degraded_reason;

  return <Box>
    <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 2, mb: 2 }}>
      <Box>
        <Typography variant="h4">{t("Chất lượng AI")}</Typography>
        <Typography variant="body2" color="text.secondary">{t("Số tổng hợp đọc từ Langfuse; không chứa nội dung CV/JD hay khoá truy cập.")}</Typography>
      </Box>
      <Box sx={{ display: 'flex', gap: 1, alignItems: 'center' }}>
        <FormControl size="small" sx={{ minWidth: 150 }}>
          <InputLabel id="ai-quality-days-label">{t("Khoảng thời gian")}</InputLabel>
          <Select labelId="ai-quality-days-label" label={t("Khoảng thời gian")} value={days} onChange={e => setDays(Number(e.target.value))}>
            <MenuItem value={7}>{t("7 ngày qua")}</MenuItem>
            <MenuItem value={30}>{t("30 ngày qua")}</MenuItem>
            <MenuItem value={90}>{t("90 ngày qua")}</MenuItem>
          </Select>
        </FormControl>
        <Button variant="outlined" startIcon={<RefreshIcon />} onClick={load} disabled={loading}>{t("Làm mới")}</Button>
      </Box>
    </Box>

    {error && <Alert severity="error" sx={{ mb: 2 }}>{t("Không thể tải số liệu chất lượng AI.")}</Alert>}
    {loading && <Box sx={{ textAlign: 'center', py: 5 }}><CircularProgress /></Box>}

    {!loading && data && !data.available && <Alert severity={reason === 'unavailable' ? 'warning' : 'info'} sx={{ mb: 2 }}>
      {reason === 'disabled'
        ? t("Langfuse đang tắt (LANGFUSE_ENABLED=false) nên chưa có số liệu để hiển thị.")
        : reason === 'not_configured'
          ? t("Chưa cấu hình khoá hoặc địa chỉ Langfuse cho môi trường này.")
          : t("Langfuse không phản hồi trong 3 giây. Số liệu tạm thời không khả dụng; xếp hạng và chấm điểm không bị ảnh hưởng.")}
    </Alert>}

    {!loading && data?.available && <>
      <Alert severity="info" sx={{ mb: 2 }}>
        {t("Đây là số tổng hợp theo bước pipeline, không phải điểm tin cậy của ứng viên. Tỷ lệ lấy mẫu")}: {pct(data.sample_rate)} · {t("Môi trường")}: {data.environment || '—'} · {t("Đọc lúc")}: {new Date(data.generated_at).toLocaleString(dateLocale)} · {t("Số assessment")}: {nf(data.totals.assessments)}
      </Alert>
      <Grid container spacing={2} sx={{ mb: 2 }}>
        <Grid item xs={12} md={6}><Card variant="outlined" sx={{ height: '100%' }}><CardContent>
          <Typography variant="h6">{t("Độ trễ p95 theo bước")}</Typography>
          <Typography variant="caption" color="text.secondary">{t("Bước nào làm một lượt chấm chậm. Thanh dài là bước chậm nhất trong khoảng.")}</Typography>
          {data.widgets.latency_by_step.length ? <Box sx={{ mt: 2 }}>{data.widgets.latency_by_step.map(item =>
            <Box key={item.step} sx={{ my: 1 }}>
              <Box sx={{ display: 'flex', justifyContent: 'space-between', gap: 1 }}>
                <Typography variant="body2">{shortStep(item.step)}</Typography>
                <Typography variant="body2">{item.p95_ms == null ? '—' : `${nf(Math.round(item.p95_ms))} ms`} · {nf(item.samples)}</Typography>
              </Box>
              <Box sx={{ bgcolor: 'action.hover', height: 8, borderRadius: 1 }}><Box sx={{ bgcolor: 'primary.main', height: 8, borderRadius: 1, width: item.p95_ms == null ? '0%' : `${Math.max(2, 100 * item.p95_ms / maxLatency)}%` }} /></Box>
            </Box>)}</Box> : <Typography variant="body2" color="text.secondary" sx={{ py: 4 }}>{t("Chưa có dữ liệu trong khoảng này.")}</Typography>}
        </CardContent></Card></Grid>

        <Grid item xs={12} md={6}><Card variant="outlined" sx={{ height: '100%' }}><CardContent>
          <Typography variant="h6">{t("Lỗi theo bước")}</Typography>
          <Typography variant="caption" color="text.secondary">{t("Số observation ở mức ERROR. Tăng đột biến sau khi đổi model hoặc prompt là tín hiệu để rollback.")}</Typography>
          <TableContainer sx={{ mt: 1 }}><Table size="small" aria-label={t("Lỗi theo bước")}>
            <TableHead><TableRow><TableCell>{t("Bước")}</TableCell><TableCell align="right">{t("Số lỗi")}</TableCell></TableRow></TableHead>
            <TableBody>
              {data.widgets.errors_by_step.map(item => <TableRow key={item.step}><TableCell>{shortStep(item.step)}</TableCell><TableCell align="right">{nf(item.errors)}</TableCell></TableRow>)}
              {!data.widgets.errors_by_step.length && <TableRow><TableCell colSpan={2}>{t("Không có lỗi nào được ghi nhận trong khoảng này.")}</TableCell></TableRow>}
            </TableBody>
          </Table></TableContainer>
        </CardContent></Card></Grid>

        <Grid item xs={12} md={6}><Card variant="outlined" sx={{ height: '100%' }}><CardContent>
          <Typography variant="h6">{t("Độ phủ và tiêu chí chưa rõ")}</Typography>
          <Typography variant="caption" color="text.secondary">{t("Trung bình mỗi assessment theo ngày. Độ phủ thấp nghĩa là thiếu bằng chứng, không phải ứng viên yếu.")}</Typography>
          <TableContainer sx={{ mt: 1 }}><Table size="small" aria-label={t("Độ phủ và tiêu chí chưa rõ")}>
            <TableHead><TableRow><TableCell>{t("Ngày")}</TableCell><TableCell align="right">{t("Độ phủ trung bình")}</TableCell><TableCell align="right">{t("Tiêu chí chưa rõ")}</TableCell></TableRow></TableHead>
            <TableBody>
              {data.widgets.quality_daily.map(item => <TableRow key={item.day}><TableCell>{item.day}</TableCell><TableCell align="right">{pct(item.evidence_coverage)}</TableCell><TableCell align="right">{nf(item.unclear_criterion_count)}</TableCell></TableRow>)}
              {!data.widgets.quality_daily.length && <TableRow><TableCell colSpan={3}>{t("Chưa có dữ liệu trong khoảng này.")}</TableCell></TableRow>}
            </TableBody>
          </Table></TableContainer>
        </CardContent></Card></Grid>

        <Grid item xs={12} md={6}><Card variant="outlined" sx={{ height: '100%' }}><CardContent>
          <Typography variant="h6">{t("Tiêu chí do RULE và do LLM quyết định")}</Typography>
          <Typography variant="caption" color="text.secondary">{t("Trung bình mỗi assessment. LLM fallback tăng nghĩa là rule không phủ được rubric, kèm chi phí và độ trễ.")}</Typography>
          <TableContainer sx={{ mt: 1 }}><Table size="small" aria-label={t("Tiêu chí do RULE và do LLM quyết định")}>
            <TableHead><TableRow><TableCell>{t("Ngày")}</TableCell><TableCell align="right">RULE</TableCell><TableCell align="right">LLM</TableCell></TableRow></TableHead>
            <TableBody>
              {data.widgets.decision_sources_daily.map(item => <TableRow key={item.day}><TableCell>{item.day}</TableCell><TableCell align="right">{nf(item.rule_decided_count)}</TableCell><TableCell align="right">{nf(item.llm_decided_count)}</TableCell></TableRow>)}
              {!data.widgets.decision_sources_daily.length && <TableRow><TableCell colSpan={3}>{t("Chưa có dữ liệu trong khoảng này.")}</TableCell></TableRow>}
            </TableBody>
          </Table></TableContainer>
        </CardContent></Card></Grid>
      </Grid>
    </>}
  </Box>;
}
