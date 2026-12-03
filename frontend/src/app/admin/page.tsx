'use client';

import { useI18n } from '@/i18n/I18nProvider';

import * as React from 'react';
import { useCallback, useEffect, useState } from 'react';
import {
  Alert, Box, Button, Card, CardContent, Chip, CircularProgress, FormControl, Grid,
  InputLabel, MenuItem, Select, Skeleton, Stack, TextField, Typography,
} from '@mui/material';
import RefreshIcon from '@mui/icons-material/Refresh';
import PageHeader from '@/components/common/PageHeader';
import { adminApi } from '@/lib/api';

type WorkerHealth = { pending: number; processing: number; stale_heartbeat: number; long_running: number; failed_24h: number; recoveries_24h: number; oldest_pending_seconds: number };
type RuntimeConfig = { config_id?: string | null; provider: string; provider_name?: string | null; model_name: string; api_base?: string | null; temperature_default: number; external_api_allowed: boolean; api_key_configured?: boolean; api_key_hint?: string | null };
type AIOptions = { models: string[]; endpoints: string[]; external_api_allowed: boolean; custom_openai_compatible?: { api_key_encryption_configured: boolean } };
type ConfigVersion = RuntimeConfig & { config_id: string; status: string; created_at: string };
type ConnectionTestResult = { ok: boolean; status_code?: number | null; latency_ms?: number; provider_name?: string | null; model?: string; provider_returned_model?: string | null; error_code?: string; message: string };

const normalizeBaseUrl = (value: string) => value.trim().replace(/\/+$/, '').replace(/\/chat\/completions$/, '');

export default function AdminPage() {
  const { t, dateLocale } = useI18n();
  const [config, setConfig] = useState<RuntimeConfig | null>(null);
  const [source, setSource] = useState('environment');
  const [allowed, setAllowed] = useState(false);
  const [options, setOptions] = useState<AIOptions | null>(null);
  const [versions, setVersions] = useState<ConfigVersion[]>([]);
  const [health, setHealth] = useState<WorkerHealth | null>(null);
  const [provider, setProvider] = useState('local');
  const [providerName, setProviderName] = useState('');
  const [model, setModel] = useState('');
  const [endpoint, setEndpoint] = useState('');
  const [customModel, setCustomModel] = useState('');
  const [customBaseUrl, setCustomBaseUrl] = useState('');
  const [apiKey, setApiKey] = useState('');
  const [temperature, setTemperature] = useState('0.1');
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [testing, setTesting] = useState(false);
  const [testResult, setTestResult] = useState<ConnectionTestResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);

  const isCompatible = provider === 'compatible';
  const apiKeyEncryptionReady = options?.custom_openai_compatible?.api_key_encryption_configured ?? false;
  const activeKeyReusable = isCompatible && source === 'database' && config?.provider === 'compatible'
    && Boolean(config.api_key_configured) && normalizeBaseUrl(customBaseUrl) !== ''
    && normalizeBaseUrl(customBaseUrl) === normalizeBaseUrl(config.api_base || '');

  const load = useCallback(async () => {
    try {
      setLoading(true); setError(null);
      const [active, worker, permitted, history] = await Promise.all([
        adminApi.getActiveAiConfig(), adminApi.getWorkerHealth(), adminApi.getAiOptions(), adminApi.listAiConfigs(),
      ]);
      const current: RuntimeConfig = active.data.config;
      setConfig(current); setSource(active.data.source); setAllowed(active.data.allowed_by_this_process);
      setHealth(worker.data); setOptions(permitted.data); setVersions(history.data);
      setProvider(current.provider); setProviderName(current.provider_name || '');
      setModel(current.model_name); setEndpoint(current.api_base || '');
      setCustomModel(current.provider === 'compatible' ? current.model_name : '');
      setCustomBaseUrl(current.provider === 'compatible' ? (current.api_base || '') : '');
      setApiKey('');
      setTestResult(null);
      setTemperature(String(current.temperature_default));
    } catch (err: any) {
      setError(err.response?.data?.detail || t("Không thể tải cấu hình AI và trạng thái hàng đợi."));
    } finally { setLoading(false); }
  }, [t]);
  useEffect(() => { load(); }, [load]);

  const save = async () => {
    const value = Number(temperature);
    const selectedModel = isCompatible ? customModel.trim() : model;
    const selectedEndpoint = isCompatible ? customBaseUrl.trim() : endpoint;
    if (!selectedModel || !selectedEndpoint || !Number.isFinite(value) || value < 0 || value > 1) {
      setError(t(isCompatible
        ? "Vui lòng nhập Base URL, Model và temperature trong khoảng 0–1."
        : "Vui lòng chọn model, endpoint và temperature trong khoảng 0–1.")); return;
    }
    if (isCompatible && !providerName.trim()) {
      setError(t("Vui lòng nhập tên nhà cung cấp cho OpenAI Compatible.")); return;
    }
    if (isCompatible && !apiKey && !activeKeyReusable) {
      setError(t("Vui lòng nhập API Key cho nhà cung cấp OpenAI Compatible.")); return;
    }
    if (isCompatible && apiKey && !apiKeyEncryptionReady) {
      setError(t("Server chưa cấu hình khóa mã hóa để lưu API Key. Quản trị viên hệ thống cần đặt AI_CONFIG_ENCRYPTION_KEY trong môi trường backend rồi khởi động lại.")); return;
    }
    try {
      setSaving(true); setError(null); setSuccess(null);
      const payload = isCompatible
        ? { provider, provider_name: providerName.trim(), model_name: selectedModel, api_base: selectedEndpoint,
            ...(apiKey ? { api_key: apiKey } : {}), temperature_default: value }
        : { provider, model_name: selectedModel, api_base: selectedEndpoint, temperature_default: value };
      const created = await adminApi.createAiConfig(payload);
      setApiKey('');
      await adminApi.enableAiConfig(created.data.config_id);
      await load();
      setSuccess(t("Đã kích hoạt phiên bản cấu hình. Tác vụ đang chạy tiếp tục dùng cấu hình đã ghim."));
    } catch (err: any) { setError(err.response?.data?.detail || t("Không thể kích hoạt cấu hình AI.")); }
    finally { setSaving(false); }
  };
  const testConnection = async () => {
    if (!isCompatible) return;
    const value = Number(temperature);
    if (!customModel.trim() || !customBaseUrl.trim() || !Number.isFinite(value) || value < 0 || value > 1) {
      setTestResult({ ok: false, message: "Vui lòng nhập Base URL, Model và temperature trong khoảng 0–1." }); return;
    }
    if (!providerName.trim()) {
      setTestResult({ ok: false, message: "Vui lòng nhập tên nhà cung cấp cho OpenAI Compatible." }); return;
    }
    if (!apiKey && !activeKeyReusable) {
      setTestResult({ ok: false, message: "Vui lòng nhập API Key cho nhà cung cấp OpenAI Compatible." }); return;
    }
    try {
      setTesting(true); setTestResult(null); setError(null);
      const response = await adminApi.testAiConnection({
        provider, provider_name: providerName.trim(), model_name: customModel.trim(), api_base: customBaseUrl.trim(),
        ...(apiKey ? { api_key: apiKey } : {}), temperature_default: value,
      });
      setTestResult(response.data);
    } catch (err: any) {
      setTestResult({ ok: false, message: err.response?.data?.detail || "Không thể kiểm tra kết nối tới nhà cung cấp." });
    } finally { setTesting(false); }
  };
  const activate = async (id: string) => {
    try {
      setSaving(true); setError(null); setSuccess(null);
      await adminApi.enableAiConfig(id); await load(); setSuccess(t("Đã kích hoạt phiên bản cấu hình."));
    } catch (err: any) { setError(err.response?.data?.detail || t("Không thể kích hoạt cấu hình AI.")); }
    finally { setSaving(false); }
  };

  return (
    <Box>
      <PageHeader
        eyebrow={t('Quản trị')}
        title={t('Quản trị AI')}
        description={t('Cấu hình và giám sát dịch vụ xử lý')}
        actions={
          <Button startIcon={<RefreshIcon />} variant="outlined" onClick={load} disabled={loading || saving}>
            {t('Làm mới')}
          </Button>
        }
      />
      {error && <Alert severity="error" sx={{ mb: 2 }} onClose={() => setError(null)}>{t(error)}</Alert>}
      {success && <Alert severity="success" sx={{ mb: 2 }} onClose={() => setSuccess(null)}>{t(success)}</Alert>}
      {loading ? (
        <Stack spacing={3} aria-label={t('Đang tải dữ liệu')}>
          <Skeleton variant="rounded" height={60} />
          <Skeleton variant="rounded" height={180} />
          <Skeleton variant="rounded" height={240} />
        </Stack>
      ) : config && options && (
        <>
          <Card variant="outlined" sx={{ mb: 3 }}>
            <CardContent sx={{ py: 1.75, '&:last-child': { pb: 1.75 } }}>
              <Stack direction="row" spacing={1} alignItems="center" flexWrap="wrap" useFlexGap>
                <Typography variant="caption" sx={{ fontWeight: 700, color: '#475569', mr: 0.5 }}>
                  {t('Trạng thái chính sách:')}
                </Typography>
                <Chip
                  size="small"
                  color={allowed ? 'success' : 'error'}
                  variant="outlined"
                  label={allowed ? t('Chính sách tiến trình: Hợp lệ') : t('Chính sách tiến trình: Cần kiểm tra')}
                />
                <Chip
                  size="small"
                  color={options.external_api_allowed ? 'success' : 'default'}
                  variant="outlined"
                  label={options.external_api_allowed ? t('API bên ngoài: Đang bật') : t('API bên ngoài: Chỉ nội bộ')}
                />
                {isCompatible && (
                  <Chip
                    size="small"
                    color={apiKeyEncryptionReady ? 'success' : 'warning'}
                    variant="outlined"
                    label={apiKeyEncryptionReady ? t('Mã hóa API Key: Sẵn sàng') : t('Mã hóa API Key: Chưa cấu hình')}
                  />
                )}
                <Chip
                  size="small"
                  variant="outlined"
                  label={t('Giao thức: OpenAI-compatible /chat/completions')}
                />
              </Stack>
              <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mt: 1 }}>
                {isCompatible
                  ? t("OpenAI Compatible mã hóa API Key phía server, không hiển thị lại và không ghi vào snapshot tác vụ.")
                  : t("Local/OpenAI/Azure gateway chỉ dùng model và endpoint được phép trong cấu hình môi trường vận hành.")}
              </Typography>
            </CardContent>
          </Card>

          {!allowed && (
            <Alert severity="warning" sx={{ mb: 3 }}>
              {t("Cấu hình hiện tại chưa hợp lệ theo chính sách của tiến trình này. Kiểm tra danh sách cho phép và kết nối trước khi dùng AI.")}
            </Alert>
          )}
          {isCompatible && !apiKeyEncryptionReady && (
            <Alert severity="warning" sx={{ mb: 3 }}>
              {t("Server chưa cấu hình khóa mã hóa để lưu API Key. Quản trị viên hệ thống cần đặt AI_CONFIG_ENCRYPTION_KEY trong môi trường backend rồi khởi động lại.")}
            </Alert>
          )}
          <Card variant="outlined"><CardContent sx={{ p: 3 }}>
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 3 }}><Typography variant="h4">{t("Cấu hình đang sử dụng")}</Typography><Chip size="small" label={source === 'database' ? t("Phiên bản đã kích hoạt") : t("Mặc định môi trường")} /></Box>
            <Grid container spacing={3}>
              {[
                [t("Nhà cung cấp"), config.provider_name ? `${config.provider_name} (${config.provider})` : config.provider],
                ['Model', config.model_name], ['API endpoint', config.api_base || t("Chưa cấu hình")],
                ['API Key', config.api_key_configured ? `${t("Đã cấu hình")} ${config.api_key_hint || ''}`.trim() : t("Chưa cấu hình")],
                [t("Temperature tạo tiêu chí"), String(config.temperature_default)], [t("API bên ngoài"), config.external_api_allowed ? t("Môi trường cho phép") : t("Không cho phép")],
              ].map(([label, value]) => <Grid item xs={12} sm={6} key={label}>
                <Typography variant="caption" color="text.secondary">{label}</Typography>
                <Typography variant="body1" sx={{ mt: 0.5, wordBreak: 'break-word', fontWeight: 600 }}>{value}</Typography>
              </Grid>)}
            </Grid>
          </CardContent></Card>
          <Card variant="outlined" sx={{ mt: 3 }}><CardContent sx={{ p: 3 }}>
            <Typography variant="h4" sx={{ mb: 2 }}>{t("Tạo và kích hoạt phiên bản mới")}</Typography>
            {!isCompatible && options.endpoints.length === 0 && <Alert severity="warning" sx={{ mb: 2 }}>{t("Chưa có endpoint được phép. Quản trị viên hệ thống cần cấu hình môi trường trước.")}</Alert>}
            <Grid container spacing={2}>
              <Grid item xs={12} sm={6}><FormControl fullWidth size="small"><InputLabel id="ai-provider-label">{t("Nhà cung cấp")}</InputLabel>
                <Select labelId="ai-provider-label" label={t("Nhà cung cấp")} value={provider} onChange={e => {
                  const next = e.target.value; setProvider(next); setTestResult(null);
                  if (next === 'compatible') {
                    setCustomModel(current => current || model);
                    setCustomBaseUrl(current => current || endpoint);
                  } else setApiKey('');
                }}>
                  <MenuItem value="local">Local</MenuItem><MenuItem value="compatible">OpenAI Compatible</MenuItem><MenuItem value="openai">OpenAI-compatible (OpenAI)</MenuItem><MenuItem value="azure">OpenAI-compatible (Azure gateway)</MenuItem>
                </Select></FormControl></Grid>
              {isCompatible ? <>
                <Grid item xs={12} sm={6}><TextField fullWidth size="small" label={t("Tên nhà cung cấp")} value={providerName} onChange={e => { setProviderName(e.target.value); setTestResult(null); }} placeholder={t("Ví dụ: OpenAI, OpenRouter, DeepSeek")} inputProps={{ maxLength: 120 }} /></Grid>
                <Grid item xs={12} sm={7}><TextField fullWidth size="small" label="Base URL" value={customBaseUrl} onChange={e => { setCustomBaseUrl(e.target.value); setTestResult(null); }} placeholder={t("Ví dụ: https://api.openai.com/v1")} autoComplete="url" /></Grid>
                <Grid item xs={12} sm={5}><TextField fullWidth size="small" label="Model" value={customModel} onChange={e => { setCustomModel(e.target.value); setTestResult(null); }} placeholder={t("Nhập model của nhà cung cấp")} autoComplete="off" /></Grid>
                <Grid item xs={12} sm={8}><TextField fullWidth size="small" label="API Key" type="password" value={apiKey} onChange={e => { setApiKey(e.target.value); setTestResult(null); }} placeholder={t("Nhập API key của nhà cung cấp")} autoComplete="new-password"
                  helperText={activeKeyReusable ? t("Đã lưu API key {0}. Để trống để giữ nguyên cho cùng Base URL.", config.api_key_hint || '') : t("API key được mã hóa phía server và không hiển thị lại.")} /></Grid>
                <Grid item xs={12} sm={4}><TextField fullWidth size="small" type="number" label="Temperature" value={temperature} onChange={e => { setTemperature(e.target.value); setTestResult(null); }} inputProps={{ min: 0, max: 1, step: 0.05 }} /></Grid>
              </> : <>
                <Grid item xs={12} sm={6}><FormControl fullWidth size="small"><InputLabel id="ai-model-label">{t("Model được phép")}</InputLabel>
                  <Select labelId="ai-model-label" label={t("Model được phép")} value={options.models.includes(model) ? model : ''} onChange={e => setModel(e.target.value)}>
                    {options.models.map(item => <MenuItem key={item} value={item}>{item}</MenuItem>)}
                  </Select></FormControl></Grid>
                <Grid item xs={12} sm={8}><FormControl fullWidth size="small"><InputLabel id="ai-endpoint-label">{t("Endpoint được phép")}</InputLabel>
                  <Select labelId="ai-endpoint-label" label={t("Endpoint được phép")} value={options.endpoints.includes(endpoint) ? endpoint : ''} onChange={e => setEndpoint(e.target.value)}>
                    {options.endpoints.map(item => <MenuItem key={item} value={item}>{item}</MenuItem>)}
                  </Select></FormControl></Grid>
                <Grid item xs={12} sm={4}><TextField fullWidth size="small" type="number" label="Temperature" value={temperature} onChange={e => setTemperature(e.target.value)} inputProps={{ min: 0, max: 1, step: 0.05 }} /></Grid>
              </>}
            </Grid>
            <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mt: 2 }}>{t("Temperature áp dụng khi tạo tiêu chí; trích xuất và đối chiếu CV luôn dùng 0. Các tác vụ đã bắt đầu giữ cấu hình của lần chạy đầu tiên, kể cả khi phục hồi.")}</Typography>
            <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mt: 1 }}>{t("Kết quả đã có không tự đánh giá lại khi đổi cấu hình; pipeline chỉ đánh giá profile và tiêu chí chưa có kết quả hiện hành.")}</Typography>
            {isCompatible && <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mt: 1 }}>{t("Test kết nối chỉ gửi một prompt kiểm tra tối thiểu, không lưu cấu hình và không dùng dữ liệu ứng viên.")}</Typography>}
            <Box sx={{ display: 'flex', gap: 2, flexWrap: 'wrap', mt: 2 }}>
              {isCompatible && <Button variant="outlined" onClick={testConnection} disabled={testing || saving} startIcon={testing ? <CircularProgress size={16} /> : undefined}>{testing ? t("Đang kiểm tra kết nối...") : t("Test kết nối")}</Button>}
              <Button variant="contained" onClick={save} disabled={saving || testing || (!isCompatible && !options.endpoints.length)}>{t("Tạo và kích hoạt")}</Button>
            </Box>
            {testResult && <Alert severity={testResult.ok ? "success" : "error"} sx={{ mt: 2 }} onClose={() => setTestResult(null)}>
              {t(testResult.message)}{testResult.status_code ? ` · HTTP ${testResult.status_code}` : ''}{testResult.latency_ms != null ? ` · ${testResult.latency_ms} ms` : ''}{testResult.provider_returned_model ? ` · ${testResult.provider_returned_model}` : ''}
            </Alert>}
          </CardContent></Card>
          {versions.length > 0 && <Card variant="outlined" sx={{ mt: 3 }}><CardContent sx={{ p: 3 }}>
            <Typography variant="h4" sx={{ mb: 2 }}>{t("Lịch sử phiên bản")}</Typography>
            {versions.map(version => <Box key={version.config_id} sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 2, flexWrap: 'wrap', py: 1 }}>
              <Box><Typography variant="body2" fontWeight={600}>{version.provider_name ? `${version.provider_name} · ` : ''}{version.model_name} · {t(version.status === "ACTIVE" ? "Đang hoạt động cấu hình" : version.status === "DRAFT" ? "Bản nháp cấu hình" : "Đã tắt cấu hình")}</Typography><Typography variant="caption" color="text.secondary" sx={{ wordBreak: 'break-all' }}>{version.api_base || t("Không có endpoint")} · {new Date(version.created_at).toLocaleString(dateLocale)} · {version.api_key_configured ? `${t("Đã lưu API key")} ${version.api_key_hint || ''}`.trim() : t("Chưa lưu API key")}</Typography></Box>
              {version.status !== 'ACTIVE' && <Button size="small" disabled={saving} onClick={() => activate(version.config_id)}>{t("Kích hoạt")}</Button>}
            </Box>)}
          </CardContent></Card>}
          {health && <Card variant="outlined" sx={{ mt: 3 }}><CardContent sx={{ p: 3 }}>
            <Typography variant="h4" sx={{ mb: 2 }}>{t("Giám sát hàng đợi xử lý")}</Typography>
            <Grid container spacing={2}>
              {[
                [t("Đang chờ"), health.pending], [t("Đang xử lý"), health.processing],
                [t("Mất heartbeat trên 2 phút"), health.stale_heartbeat], [t("Chạy trên 30 phút"), health.long_running],
                [t("Thất bại trong 24 giờ"), health.failed_24h], [t("Phục hồi trong 24 giờ"), health.recoveries_24h],
                [t("Tác vụ chờ lâu nhất (giây)"), health.oldest_pending_seconds],
              ].map(([label, value]) => <Grid item xs={6} sm={4} key={label}>
                <Typography variant="caption" color="text.secondary">{label}</Typography>
                <Typography variant="body1" sx={{ fontWeight: 600 }}>{value}</Typography>
              </Grid>)}
            </Grid>
            <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mt: 2 }}>{t("Đây là chỉ số hàng đợi, không chứng minh worker còn sống. Không tự đặt lại tác vụ chỉ vì heartbeat cũ; xem runbook vận hành.")}</Typography>
          </CardContent></Card>}
          <Alert severity="warning" sx={{ mt: 3 }}>{t("Chỉ sử dụng dịch vụ AI đã được phê duyệt để xử lý dữ liệu ứng viên. Che dữ liệu nhạy cảm chỉ là biện pháp giảm thiểu, không bảo đảm ẩn danh hoàn toàn.")}</Alert>
        </>
      )}
    </Box>
  );
}
