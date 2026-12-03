'use client';

import { useState } from 'react';
import {
  Alert, Box, Button, Dialog, DialogActions, DialogContent, DialogTitle, FormControl, InputLabel, MenuItem, Select, TextField,
} from '@mui/material';
import { useI18n } from '@/i18n/I18nProvider';
import { criteriaApi } from '@/lib/api';
import { errorMessage } from '@/lib/errors';
import type { Criterion, RequirementSpec } from '@/types';

type Props = {
  criteriaVersionId: string;
  /** The criterion to edit; one without `criterion_id` is added. */
  initial: Criterion;
  onClose: () => void;
  onSaved: () => Promise<void> | void;
};

const emptySpec = (): RequirementSpec => ({ kind: 'SKILL', terms: [], required_languages: [] });

/** Add or edit a criterion of a draft version, with its structured requirement. Mounted only while open. */
export default function CriterionDialog({ criteriaVersionId, initial, onClose, onSaved }: Props) {
  const { t } = useI18n();
  const [criterion, setCriterion] = useState<Criterion>(initial);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const spec = criterion.requirement_spec;
  const set = (patch: Partial<Criterion>) => setCriterion(previous => ({ ...previous, ...patch }));
  const setSpec = (patch: Partial<RequirementSpec>) => setCriterion(previous => ({
    ...previous,
    requirement_spec: {
      ...(previous.requirement_spec || emptySpec()),
      terms: previous.requirement_spec?.terms || [],
      required_languages: previous.requirement_spec?.required_languages || [],
      ...patch,
    },
  }));
  const list = (value: string) => value.split(',').map(item => item.trim()).filter(Boolean);
  const numberOrNull = (value: string) => value === '' ? null : Number(value);

  const save = async () => {
    try {
      setSaving(true); setError(null);
      const payload = {
        name: criterion.name.trim(), description: criterion.description.trim(),
        category: criterion.category,
        weight_in_group: Number(criterion.weight_in_group),
        expected_evidence_keywords: spec?.terms || criterion.expected_evidence_keywords || [],
        requirement_spec: spec || null,
      };
      if (criterion.criterion_id) await criteriaApi.updateItem(criteriaVersionId, criterion.criterion_id, payload);
      else await criteriaApi.createItem(criteriaVersionId, payload);
      await onSaved();
    } catch (err: any) {
      setError(errorMessage(err, t("Không thể lưu tiêu chí")));
    } finally { setSaving(false); }
  };

  const invalid = !criterion.name.trim() || !criterion.description.trim() || criterion.weight_in_group < 0 || criterion.weight_in_group > 100;
  return (
    <Dialog open onClose={() => !saving && onClose()} maxWidth="sm" fullWidth>
      <DialogTitle>{criterion.criterion_id ? t("Chỉnh sửa tiêu chí nháp") : t("Thêm tiêu chí")}</DialogTitle>
      <DialogContent>
        {error && <Alert severity="error" sx={{ mb: 2 }}>{t(error)}</Alert>}
        <Box sx={{ display: 'grid', gap: 2, pt: 1 }}>
          <TextField label={t("Tên tiêu chí")} required fullWidth value={criterion.name}
            onChange={e => set({ name: e.target.value })} inputProps={{ maxLength: 200 }} />
          <TextField label={t("Mô tả")} required fullWidth multiline minRows={3} value={criterion.description}
            onChange={e => set({ description: e.target.value })} inputProps={{ maxLength: 4000 }} />
          <FormControl fullWidth>
            <InputLabel id="criterion-category-label">{t("Nhóm tiêu chí")}</InputLabel>
            <Select labelId="criterion-category-label" label={t("Nhóm tiêu chí")} value={criterion.category}
              onChange={e => set({ category: e.target.value as Criterion['category'] })}>
              <MenuItem value="MUST_HAVE">{t("Bắt buộc")}</MenuItem>
              <MenuItem value="NICE_TO_HAVE">{t("Ưu tiên")}</MenuItem>
            </Select>
          </FormControl>
          <TextField label={t("Trọng số tương đối trong nhóm (%)")} type="number" value={criterion.weight_in_group}
            onChange={e => set({ weight_in_group: Number(e.target.value) })}
            inputProps={{ min: 0, max: 100, step: 0.1 }} helperText={t("Tổng các tiêu chí trong cùng nhóm phải bằng 100%. Dùng Điều chỉnh trọng số tiêu chí để cân lại toàn nhóm.")} />
          <FormControl fullWidth>
            <InputLabel id="requirement-kind-label">{t("Loại yêu cầu")}</InputLabel>
            <Select labelId="requirement-kind-label" label={t("Loại yêu cầu")}
              value={spec?.kind || 'SKILL'}
              onChange={e => setSpec({ kind: e.target.value as RequirementSpec['kind'] })}>
              <MenuItem value="SKILL">{t("Kỹ năng")}</MenuItem>
              <MenuItem value="YEARS">{t("Số năm kinh nghiệm")}</MenuItem>
              <MenuItem value="DEGREE">{t("Bằng cấp")}</MenuItem>
              <MenuItem value="CERTIFICATION">{t("Chứng chỉ")}</MenuItem>
              <MenuItem value="LANGUAGE">{t("Ngoại ngữ")}</MenuItem>
            </Select>
          </FormControl>
          <TextField label={t("Thuật ngữ bằng chứng (phân tách bằng dấu phẩy)")} fullWidth
            value={(spec?.terms || []).join(', ')}
            onChange={e => setSpec({ terms: list(e.target.value) })} />
          {spec?.kind === 'YEARS' && (
            <TextField label={t("Số năm tối thiểu")} type="number" fullWidth value={spec.min_years ?? ''}
              onChange={e => setSpec({ min_years: numberOrNull(e.target.value) })}
              inputProps={{ min: 0, max: 80, step: 0.5 }} />
          )}
          {spec?.kind === 'DEGREE' && (
            <TextField label={t("Bậc bằng tối thiểu (1-5)")} type="number" fullWidth value={spec.required_degree_level ?? ''}
              onChange={e => setSpec({ required_degree_level: numberOrNull(e.target.value) })}
              inputProps={{ min: 1, max: 5, step: 1 }} />
          )}
          {spec?.kind === 'LANGUAGE' && (<>
            <TextField label={t("Ngôn ngữ (phân tách bằng dấu phẩy)")} fullWidth
              value={(spec.required_languages || []).join(', ')}
              onChange={e => setSpec({ required_languages: list(e.target.value) })} />
            <TextField label="IELTS" type="number" fullWidth value={spec.required_ielts ?? ''}
              onChange={e => setSpec({ required_ielts: numberOrNull(e.target.value) })}
              inputProps={{ min: 0, max: 9, step: 0.5 }} />
            <TextField label="TOEIC" type="number" fullWidth value={spec.required_toeic ?? ''}
              onChange={e => setSpec({ required_toeic: numberOrNull(e.target.value) })}
              inputProps={{ min: 0, max: 990, step: 5 }} />
            <TextField label="CEFR (A1-C2)" fullWidth value={spec.required_cefr || ''}
              onChange={e => setSpec({ required_cefr: (e.target.value.toUpperCase() || null) as RequirementSpec['required_cefr'] })} />
          </>)}
        </Box>
      </DialogContent>
      <DialogActions><Button onClick={onClose} disabled={saving}>{t("Hủy")}</Button>
        <Button variant="contained" color="secondary" onClick={save} disabled={saving || invalid}>
          {saving ? t("Đang lưu…") : t("Lưu tiêu chí")}</Button></DialogActions>
    </Dialog>
  );
}
