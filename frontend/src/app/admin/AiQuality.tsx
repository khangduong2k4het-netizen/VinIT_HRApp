'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import { Alert, Box, Button, Card, CardContent, CircularProgress, FormControl, Grid, InputLabel, MenuItem, Select, Table, TableBody, TableCell, TableContainer, TableHead, TableRow, Typography } from '@mui/material';
import RefreshIcon from '@mui/icons-material/Refresh';
import { useI18n } from '@/i18n/I18nProvider';
import { adminApi } from '@/lib/api';
import { formatUsd } from '@/lib/llmCost';

type StepLatency = { step: string; p95_ms: number | null; samples: number };
type StepErrors = { step: string; errors: number };
type QualityDay = { day: string; evidence_coverage: number | null; unclear_criterion_count: number | null };
type DecisionDay = { day: string; rule_decided_count: number | null; llm_decided_count: number | null };
type AnomalyFinding = {
  metric: string;
  label: string;
  unit: string | null;
  state: 'warning' | 'improved' | 'normal' | 'insufficient_data';
  current: { value: number | null; samples: number } | null;
  baseline: { value: number | null; samples: number } | null;
  delta?: number;
  reason: string;
};
type Anomalies = {
  available: boolean;
  days: number;
  findings: AnomalyFinding[];
  warning_count: number;
  note: string;
  thresholds: { min_samples?: number; min_absolute_delta?: number; min_relative_delta?: number };
};
type QualityGroup = {
  model: string | null;
  prompt_version: string | null;
  assessments: number;
  reviewed_criteria: number;
  changed_criteria: number;
  downgraded_criteria: number;
  upgraded_criteria: number;
  changed_rate: number | null;
  downgraded_rate: number | null;
  unclear_machine_rate: number | null;
  small_sample: boolean;
};
type QualityBreakdown = {
  available: boolean;
  days: number;
  min_sample_size: number;
  groups: QualityGroup[];
};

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

type RecentAssessment = {
  assessment_id: string;
  position_title: string | null;
  application_id: string;
  completed_at: string | null;
  model: string | null;
  matching_status: string | null;
  matching_score: number | null;
  evidence_coverage: number | null;
  mandatory_coverage: number | null;
  needs_mandatory_review: boolean;
  environment: string | null;
  trace_url: string | null;
  cost_usd: number | null;
  cost_attempts: number;
  cost_priced_attempts: number;
};

export default function AiQuality() {
  const { t, dateLocale } = useI18n();
  const [days, setDays] = useState(7);
  const [data, setData] = useState<Summary | null>(null);
  const [recent, setRecent] = useState<RecentAssessment[]>([]);
  const [anomalies, setAnomalies] = useState<Anomalies | null>(null);
  const [quality, setQuality] = useState<QualityBreakdown | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(false);
  const request = useRef(0);

  const load = useCallback(async () => {
    const id = ++request.current;
    setLoading(true); setError(false);
    // Bốn nguồn này KHÔNG phụ thuộc nhau và hai nguồn sau không đi qua Langfuse.
    // Gộp chúng vào một `try` nghĩa là một lần summary lỗi sẽ xoá luôn bảng chất
    // lượng — đúng cái bảng cần đọc khi có sự cố. Vì vậy mỗi nguồn tự xử lý lỗi
    // của mình; chỉ "cả bốn đều hỏng" mới là lỗi của cả trang.
    const settled = await Promise.allSettled([
      adminApi.getAiObservabilitySummary({ days }),
      adminApi.getAiObservabilityAssessments({ days, limit: 50 }),
      adminApi.getAiObservabilityAnomalies({ days }),
      adminApi.getAiQualityByModel({ days: Math.max(days, 30) }),
    ]);
    if (request.current !== id) return;
    const [summary, assessments, anomalyResult, qualityResult] = settled;
    if (summary.status === 'fulfilled') setData(summary.value.data); else setData(null);
    if (assessments.status === 'fulfilled') setRecent(assessments.value.data.items || []); else setRecent([]);
    setAnomalies(anomalyResult.status === 'fulfilled' ? anomalyResult.value.data : null);
    setQuality(qualityResult.status === 'fulfilled' ? qualityResult.value.data : null);
    setError(settled.every(item => item.status === 'rejected'));
    setLoading(false);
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
  // Độ trễ là mili giây, các chỉ số còn lại là tỷ lệ. Định dạng theo `unit` do
  // máy chủ trả về, không đoán từ tên chỉ số ở đây — hai chỗ đoán là hai chỗ lệch.
  const percentOf = (value: number, unit: string | null) => unit === 'ms' ? `${nf(Math.round(value))} ms` : `${(value * 100).toFixed(1)}%`;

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

    {/* Cảnh báo đặt TRƯỚC số liệu: nếu có sự cố thì đó là thứ cần đọc trước, không
        phải sau bốn bảng. Nguồn là PostgreSQL nên khối này vẫn hiện khi Langfuse lỗi. */}
    {!loading && anomalies?.available && anomalies.warning_count > 0 && (
      <Alert severity="warning" sx={{ mb: 2 }}>
        <Typography variant="subtitle2" sx={{ mb: 0.5 }}>
          {t("{0} chỉ số xấu đi so với {1} ngày ngay trước đó", String(anomalies.warning_count), String(anomalies.days))}
        </Typography>
        {anomalies.findings.filter(item => item.state === 'warning').map(item => (
          <Typography key={item.metric} variant="body2">
            {/* Thứ tự là CŨ → MỚI, cùng chiều thời gian với số mẫu bên cạnh.
                Đảo lại thì người đọc phải tự nhớ bên nào là hiện tại. */}
            · {item.label}: {item.baseline?.value == null ? '—' : percentOf(item.baseline.value, item.unit)}
            {' → '}
            {item.current?.value == null ? '—' : percentOf(item.current.value, item.unit)}
            {' '}({t("mẫu")}: {nf(item.baseline?.samples)} → {nf(item.current?.samples)})
          </Typography>
        ))}
      </Alert>
    )}
    {!loading && anomalies?.available && anomalies.warning_count === 0 && (
      <Alert severity="success" sx={{ mb: 2 }}>
        {t("Không có chỉ số nào xấu đi quá ngưỡng. Lưu ý: ngưỡng đặt cao để tránh báo động vì nhiễu, nên thay đổi nhỏ sẽ không xuất hiện ở đây.")}
      </Alert>
    )}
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

    {/* Cũng nằm NGOÀI `data?.available`: cùng nguồn PostgreSQL với bảng dưới. */}
    {!loading && !error && quality?.available && (
      <Card variant="outlined" sx={{ mt: 2 }}><CardContent>
        <Typography variant="h6">{t("Chất lượng theo model và prompt")}</Typography>
        <Typography variant="caption" color="text.secondary">
          {t("Đo bằng số lần HR phải sửa kết luận của máy — không phải số máy tự tính, vì một model trả lời tự tin hơn sẽ làm điểm nội bộ đẹp lên mà không tốt hơn. Chỉ tính các tiêu chí HR đã xem, nên mẫu nhỏ hơn tổng số hồ sơ đã chấm.")}
        </Typography>
        <TableContainer sx={{ mt: 1 }}><Table size="small" aria-label={t("Chất lượng theo model và prompt")}>
          <TableHead><TableRow>
            <TableCell>{t("Model")}</TableCell>
            <TableCell>{t("Prompt")}</TableCell>
            <TableCell align="right">{t("Hồ sơ")}</TableCell>
            <TableCell align="right">{t("Tiêu chí đã xem")}</TableCell>
            <TableCell align="right">{t("Bị sửa")}</TableCell>
            <TableCell align="right">{t("Bị hạ cấp")}</TableCell>
            <TableCell align="right">{t("Máy để chưa rõ")}</TableCell>
          </TableRow></TableHead>
          <TableBody>
            {quality.groups.map(group => (
              <TableRow key={`${group.model}-${group.prompt_version}`}>
                <TableCell>{group.model || '—'}</TableCell>
                <TableCell>{group.prompt_version || '—'}</TableCell>
                <TableCell align="right">{nf(group.assessments)}</TableCell>
                <TableCell align="right">
                  {nf(group.reviewed_criteria)}
                  {/* Con số phần trăm không có nghĩa khi mẫu nhỏ, nên cảnh báo
                      hiện ngay cạnh nó thay vì ở một dòng ghi chú ai cũng bỏ qua. */}
                  {group.small_sample && (
                    <Typography variant="caption" sx={{ display: 'block', color: '#b54708' }}>
                      {t("mẫu nhỏ, chưa đủ {0}", String(quality.min_sample_size))}
                    </Typography>
                  )}
                </TableCell>
                <TableCell align="right">{pct(group.changed_rate)}</TableCell>
                <TableCell align="right">{pct(group.downgraded_rate)}</TableCell>
                <TableCell align="right">{pct(group.unclear_machine_rate)}</TableCell>
              </TableRow>
            ))}
            {!quality.groups.length && <TableRow><TableCell colSpan={7}>{t("Chưa có tiêu chí nào được HR xem trong khoảng này.")}</TableCell></TableRow>}
          </TableBody>
        </Table></TableContainer>
      </CardContent></Card>
    )}

    {/* Danh sách này cố ý nằm NGOÀI khối `data?.available`: nó đọc từ PostgreSQL,
        nên phải dùng được đúng lúc Langfuse không trả số liệu. */}
    {!loading && !error && (
      <Card variant="outlined" sx={{ mt: 2 }}><CardContent>
        <Typography variant="h6">{t("Assessment gần đây")}</Typography>
        <Typography variant="caption" color="text.secondary">
          {t("Mỗi dòng là một lần chấm đã xong. Nút mở trace chỉ hiện khi đã cấu hình đủ host và project id của Langfuse — số liệu bên trên đọc từ Langfuse, bảng này đọc từ cơ sở dữ liệu nên vẫn dùng được khi Langfuse lỗi.")}
        </Typography>
        <TableContainer sx={{ mt: 1 }}><Table size="small" aria-label={t("Assessment gần đây")}>
          <TableHead><TableRow>
            <TableCell>{t("Thời điểm")}</TableCell>
            <TableCell>{t("Vị trí")}</TableCell>
            <TableCell>{t("Model")}</TableCell>
            <TableCell align="right">{t("Điểm")}</TableCell>
            <TableCell align="right">{t("Độ phủ")}</TableCell>
            <TableCell align="right">{t("Chi phí")}</TableCell>
            <TableCell>{t("Trạng thái")}</TableCell>
            <TableCell />
          </TableRow></TableHead>
          <TableBody>
            {recent.map(item => (
              <TableRow key={item.assessment_id}>
                <TableCell>{item.completed_at ? new Date(item.completed_at).toLocaleString(dateLocale) : '—'}</TableCell>
                <TableCell>{item.position_title || '—'}</TableCell>
                <TableCell>{item.model || '—'}</TableCell>
                <TableCell align="right">{item.matching_score == null ? '—' : nf(item.matching_score)}</TableCell>
                <TableCell align="right">{pct(item.evidence_coverage)}</TableCell>
            <TableCell align="right">
              {/* `formatUsd` trả '—' cho null, và đó là điều đúng: chưa có bản ghi
                  sử dụng không có nghĩa là miễn phí. Chấm toàn bằng RULE thì
                  chi phí thật là $0, và trường hợp đó hiện $0. */}
              {formatUsd(item.cost_usd)}
              {/* Có lần gọi nhưng chưa cấu hình giá thì tổng là con số thiếu, không
                  phải con số thấp — phải nói ra, nếu không người đọc sẽ so sánh
                  một model "rẻ" với một model "chưa nhập giá". */}
              {item.cost_attempts > item.cost_priced_attempts && (
                <Typography variant="caption" sx={{ display: 'block', color: '#b54708' }}>
                  {t("{0}/{1} lần gọi chưa có giá", String(item.cost_priced_attempts), String(item.cost_attempts))}
                </Typography>
              )}
            </TableCell>
                <TableCell>
                  {item.matching_status || '—'}
                  {item.needs_mandatory_review && ` · ${t("còn câu hỏi bắt buộc")}`}
                </TableCell>
                <TableCell align="right">
                  {item.trace_url
                    ? <Button size="small" variant="text" component="a" href={item.trace_url}
                              target="_blank" rel="noopener noreferrer" sx={{ textTransform: 'none' }}>
                        {t("Mở trace")}
                      </Button>
                    : <Typography variant="caption" color="text.disabled">{t("chưa có trace")}</Typography>}
                  {item.trace_url && item.environment && (
                    <Typography variant="caption" sx={{ display: 'block', color: '#667085' }}>
                      {t("môi trường: {0}", item.environment)}
                    </Typography>
                  )}
                </TableCell>
              </TableRow>
            ))}
            {!recent.length && <TableRow><TableCell colSpan={8}>{t("Chưa có assessment nào trong khoảng này.")}</TableCell></TableRow>}
          </TableBody>
        </Table></TableContainer>
      </CardContent></Card>
    )}
  </Box>;
}
