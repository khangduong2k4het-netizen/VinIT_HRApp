'use client';

/** The two weight dialogs of a draft criteria version: per-criterion weights and the group split. */
import { useState } from 'react';
import { Alert, Box, Button, Dialog, DialogActions, DialogContent, DialogTitle, TextField, Typography } from '@mui/material';
import { useI18n } from '@/i18n/I18nProvider';
import { criteriaApi } from '@/lib/api';
import { errorMessage } from '@/lib/errors';
import {
  CATEGORIES, PERCENT_INPUT, criteriaInGroup, distributeWeights, draftWeightsValid, formatPercent, groupTotal, isHundred,
} from '@/lib/criteriaWeights';
import type { CriteriaVersion } from '@/types';

type Props = { version: CriteriaVersion; onClose: () => void; onSaved: () => Promise<void> | void };

/** Weights of each criterion inside its group; each group must add up to 100. Mounted only while open. */
export function ItemWeightsDialog({ version, onClose, onSaved }: Props) {
  const { t } = useI18n();
  const criteria = version.criteria;
  const [draft, setDraft] = useState<Record<string, string>>(
    () => Object.fromEntries(criteria.map(item => [item.criterion_id, String(item.weight_in_group)])));
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const valid = draftWeightsValid(criteria, draft);

  const save = async () => {
    try {
      setSaving(true); setError(null);
      await criteriaApi.updateItemWeights(
        version.criteria_version_id,
        criteria.map(item => ({ criterion_id: item.criterion_id, weight_in_group: Number(draft[item.criterion_id]) })),
      );
      await onSaved();
    } catch (err: any) {
      setError(errorMessage(err, t("Không thể lưu trọng số tiêu chí")));
    } finally { setSaving(false); }
  };

  return (
    <Dialog open onClose={() => !saving && onClose()} maxWidth="md" fullWidth>
      <DialogTitle>{t("Điều chỉnh trọng số tiêu chí")}</DialogTitle>
      <DialogContent>
        {error && <Alert severity="error" sx={{ mb: 2 }}>{t(error)}</Alert>}
        <Alert severity="info" sx={{ mb: 3 }}>{t("Trọng số trong từng nhóm phải cộng đúng 100%. Trọng số nhóm Bắt buộc/Ưu tiên ở bước riêng vẫn cộng thành 100% tổng điểm.")}</Alert>
        {CATEGORIES.map(category => {
          const group = criteriaInGroup(criteria, category);
          if (group.length === 0) return null;
          const total = groupTotal(criteria, category, item => draft[item.criterion_id]);
          return <Box key={category} sx={{ mb: 4 }}>
            <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 1, mb: 2 }}>
              <Typography variant="subtitle1" fontWeight={700}>{category === 'MUST_HAVE' ? t("Bắt buộc") : t("Ưu tiên")}</Typography>
              <Box sx={{ display: 'flex', gap: 1, flexWrap: 'wrap' }}>
                <Button size="small" variant="outlined" onClick={() => setDraft(previous => ({ ...previous, ...distributeWeights(group, 'equal') }))}>{t("Chia đều")}</Button>
                <Button size="small" variant="outlined" onClick={() => setDraft(previous => ({ ...previous, ...distributeWeights(group, 'proportional') }))}>{t("Chuẩn hóa theo tỉ lệ hiện tại")}</Button>
              </Box>
            </Box>
            <Box sx={{ display: 'grid', gap: 2 }}>
              {group.map(item => <Box key={item.criterion_id} sx={{ display: 'grid', gridTemplateColumns: { xs: '1fr', sm: '1fr 180px' }, gap: 2, alignItems: 'center' }}>
                <Box><Typography variant="body2" fontWeight={600}>{item.name}</Typography>
                  <Typography variant="caption" color="text.secondary">{item.description}</Typography></Box>
                <TextField label={t("Trọng số tương đối trong nhóm (%)")} type="number" value={draft[item.criterion_id] ?? ''}
                  onChange={e => setDraft(previous => ({ ...previous, [item.criterion_id]: e.target.value }))}
                  inputProps={{ min: 0, max: 100, step: 0.01 }} />
              </Box>)}
            </Box>
            <Typography variant="body2" sx={{ mt: 2 }} color={isHundred(total) ? 'success.main' : 'error'}>
              {t("Tổng trong nhóm:")} {formatPercent(total)}% / 100%{!isHundred(total) ? ` · ${t("Còn thiếu/dư")} ${formatPercent(Math.abs(100 - total))}%` : ''}
            </Typography>
          </Box>;
        })}
      </DialogContent>
      <DialogActions><Button onClick={onClose} disabled={saving}>{t("Hủy")}</Button>
        <Button variant="contained" color="secondary" onClick={save} disabled={!valid || saving}>{saving ? t("Đang lưu…") : t("Lưu trọng số tiêu chí")}</Button></DialogActions>
    </Dialog>
  );
}

/** The MUST_HAVE share of the total score; NICE_TO_HAVE gets the rest. Mounted only while open. */
export function GroupWeightDialog({ version, onClose, onSaved }: Props) {
  const { t } = useI18n();
  const [mandatory, setMandatory] = useState(String(version.mandatory_weight_total));
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const value = Number(mandatory);
  const valid = PERCENT_INPUT.test(mandatory) && Number.isFinite(value) && value > 0 && value <= 100;
  const nice = valid ? Math.round((100 - value) * 100) / 100 : null;

  const save = async () => {
    if (!valid || nice === null || saving) return;
    try {
      setSaving(true); setError(null);
      await criteriaApi.updateWeights(version.criteria_version_id, value, nice);
      await onSaved();
    } catch (err: any) {
      setError(errorMessage(err, t("Trọng số không hợp lệ. Vui lòng kiểm tra và thử lại.")));
    } finally { setSaving(false); }
  };

  return (
    <Dialog open onClose={() => !saving && onClose()} maxWidth="sm" fullWidth>
      <DialogTitle>{t("Điều chỉnh trọng số nhóm")}</DialogTitle>
      <DialogContent>
        {error && <Alert severity="error" sx={{ mb: 2 }}>{t(error)}</Alert>}
        <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>{t("Hai nhóm luôn cộng lại thành 100%. Thay đổi chỉ được dùng sau khi HR và Hiring Manager duyệt phiên bản này.")}</Typography>
        <TextField autoFocus fullWidth required label={t("Nhóm bắt buộc (%)")} type="number" value={mandatory}
          onChange={e => setMandatory(e.target.value)} inputProps={{ min: 0.01, max: 100, step: 0.01 }}
          error={mandatory !== '' && !valid} helperText={t("Nhập lớn hơn 0 và tối đa 100, với tối đa 2 chữ số thập phân.")} />
        <Typography variant="body2" sx={{ mt: 2 }}>{t("Nhóm ưu tiên: ")}<strong>{nice === null ? '—' : `${nice}%`}</strong></Typography>
        <Typography variant="caption" color="text.secondary">{t("Nếu một nhóm không có tiêu chí, điểm được chuẩn hóa theo nhóm có tiêu chí.")}</Typography>
      </DialogContent>
      <DialogActions><Button onClick={onClose} disabled={saving}>{t("Hủy")}</Button>
        <Button variant="contained" color="secondary" onClick={save} disabled={!valid || saving}>{saving ? t("Đang lưu…") : t("Lưu trọng số")}</Button>
      </DialogActions>
    </Dialog>
  );
}
