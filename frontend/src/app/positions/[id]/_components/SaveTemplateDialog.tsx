'use client';

import { useEffect, useState } from 'react';
import { useRouter } from 'next/navigation';
import { Alert, Box, Button, Dialog, DialogActions, DialogContent, DialogTitle, MenuItem, TextField, Typography } from '@mui/material';
import { useI18n } from '@/i18n/I18nProvider';
import { rubricApi } from '@/lib/api';
import { errorMessage } from '@/lib/errors';
import type { CriteriaVersion, JobFamily, Position } from '@/types';

type TemplateOption = { template_id: string; title: string; level_band: string | null; job_family_name?: string };

/**
 * Save the approved criteria as a draft in the rubric library (F2.01): a new template, or a new version of an
 * existing one ('' target = a new template). Opens the template afterwards. Mounted only while open.
 */
export default function SaveTemplateDialog({ position, approvedCriteria, onClose }: {
  position: Position; approvedCriteria: CriteriaVersion; onClose: () => void;
}) {
  const { t } = useI18n();
  const router = useRouter();
  const [target, setTarget] = useState('');
  const [familyId, setFamilyId] = useState(position.job_family_id || '');
  const [title, setTitle] = useState(position.title || '');
  const [level, setLevel] = useState(position.level || '');
  const [note, setNote] = useState('');
  const [families, setFamilies] = useState<JobFamily[]>([]);
  const [templates, setTemplates] = useState<TemplateOption[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    Promise.all([rubricApi.listFamilies(), rubricApi.listTemplates({ status: 'ALL' })])
      .then(([fam, tpl]) => { if (active) { setFamilies(fam.data || []); setTemplates(tpl.data || []); } })
      .catch(err => { if (active) setError(errorMessage(err, t("Không thể tải thư viện rubric"))); });
    return () => { active = false; };
  }, [t]);

  const save = async () => {
    if (busy) return;
    try {
      setBusy(true); setError(null);
      const res = await rubricApi.createFromCriteria({
        criteria_version_id: approvedCriteria.criteria_version_id,
        ...(target ? { template_id: target }
          : { job_family_id: familyId, title: title.trim(), level_band: level.trim() || null }),
        change_note: note.trim() || null,
      });
      onClose();
      router.push(`/rubric-library/templates/${res.data.template_id}`);
    } catch (err: any) {
      setError(errorMessage(err, t("Không thể lưu bộ tiêu chí thành template")));
    } finally { setBusy(false); }
  };

  return (
    <Dialog open onClose={() => !busy && onClose()} maxWidth="sm" fullWidth>
      <DialogTitle>{t("Lưu bộ tiêu chí thành mẫu")}</DialogTitle>
      <DialogContent>
        {error && <Alert severity="error" sx={{ mb: 2 }}>{t(error)}</Alert>}
        <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
          {t("Bộ tiêu chí đã duyệt (phiên bản {0}, {1} tiêu chí) được lưu thành bản nháp trong thư viện rubric. HR Lead xem lại và xuất bản trước khi vị trí khác dùng được.",
            approvedCriteria.version_number ?? '', approvedCriteria.criteria?.length ?? 0)}
        </Typography>
        <Box sx={{ display: 'grid', gap: 2 }}>
          <TextField select fullWidth label={t("Lưu vào")} value={target} onChange={e => setTarget(e.target.value)}
            SelectProps={{ displayEmpty: true }} InputLabelProps={{ shrink: true }}
            helperText={target ? t("Tạo phiên bản nháp mới của template này.") : t("Tạo một template mới trong thư viện.")}>
            <MenuItem value="">{t("Template mới")}</MenuItem>
            {templates.map(tpl => (
              <MenuItem key={tpl.template_id} value={tpl.template_id}>
                {tpl.title}{tpl.level_band ? ` · ${tpl.level_band}` : ''}{tpl.job_family_name ? ` (${tpl.job_family_name})` : ''}
              </MenuItem>
            ))}
          </TextField>
          {!target && <>
            <TextField fullWidth required label={t("Tên template")} value={title} onChange={e => setTitle(e.target.value)}
              inputProps={{ maxLength: 200 }} />
            <TextField select fullWidth required label={t("Nhóm ngành")} value={familyId} onChange={e => setFamilyId(e.target.value)}>
              {families.map(f => <MenuItem key={f.job_family_id} value={f.job_family_id}>{f.name}</MenuItem>)}
            </TextField>
            <TextField fullWidth label={t("Cấp bậc")} value={level} onChange={e => setLevel(e.target.value)}
              inputProps={{ maxLength: 100 }} />
          </>}
          <TextField fullWidth multiline minRows={2} label={t("Ghi chú (không bắt buộc)")} value={note}
            onChange={e => setNote(e.target.value)} inputProps={{ maxLength: 2000 }} />
        </Box>
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose} disabled={busy}>{t("Hủy")}</Button>
        <Button variant="contained" color="secondary" onClick={save}
          disabled={busy || (!target && (!title.trim() || !familyId))}>
          {busy ? t("Đang lưu…") : t("Lưu thành mẫu")}
        </Button>
      </DialogActions>
    </Dialog>
  );
}
