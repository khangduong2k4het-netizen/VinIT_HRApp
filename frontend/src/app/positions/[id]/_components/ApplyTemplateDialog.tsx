'use client';

import { useEffect, useState } from 'react';
import {
  Alert, Box, Button, Card, CardContent, Chip, CircularProgress, Dialog, DialogActions, DialogContent, DialogTitle, Typography,
} from '@mui/material';
import { useI18n } from '@/i18n/I18nProvider';
import { criteriaApi } from '@/lib/api';
import { errorMessage } from '@/lib/errors';
import type { TemplateMatch } from '@/types';

type Props = {
  positionId: string;
  /** A criteria version still in review blocks applying a template. */
  hasOpenCriteria: boolean;
  onClose: () => void;
  onApplied: () => Promise<void> | void;
};

/** Pick a published rubric template and copy it into a draft criteria version. Mounted only while open. */
export default function ApplyTemplateDialog({ positionId, hasOpenCriteria, onClose, onApplied }: Props) {
  const { t } = useI18n();
  const [matches, setMatches] = useState<TemplateMatch[]>([]);
  const [loading, setLoading] = useState(true);
  const [selectedId, setSelectedId] = useState('');
  const [applying, setApplying] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    criteriaApi.getTemplateMatches(positionId)
      .then(res => {
        if (!active) return;
        setMatches(res.data || []);
        if (res.data?.length) setSelectedId(res.data[0].template_version_id);
      })
      .catch(err => { if (active) setError(errorMessage(err, t("Không thể tải template phù hợp"))); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [positionId, t]);

  const apply = async () => {
    if (!selectedId || applying) return;
    try {
      setApplying(true); setError(null);
      await criteriaApi.applyTemplate(positionId, selectedId);
      await onApplied();
    } catch (err: any) {
      setError(errorMessage(err, t("Không thể áp dụng template")));
    } finally { setApplying(false); }
  };

  const selected = matches.find(m => m.template_version_id === selectedId);
  return (
    <Dialog open onClose={() => !applying && onClose()} maxWidth="md" fullWidth>
      <DialogTitle>{t("Áp dụng template từ thư viện rubric")}</DialogTitle>
      <DialogContent>
        {error && <Alert severity="error" sx={{ mb: 2 }}>{t(error)}</Alert>}
        {hasOpenCriteria && <Alert severity="warning" sx={{ mb: 2 }}>{t("Vị trí đang có bộ tiêu chí chưa hoàn tất duyệt. Vui lòng xử lý bản đó trước khi áp dụng template.")}</Alert>}
        <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>{t("Template sẽ được sao chép thành bộ tiêu chí nháp cho vị trí này. Bạn vẫn có thể chỉnh sửa, và bộ tiêu chí vẫn phải được HR và Hiring Manager duyệt trước khi dùng để đánh giá.")}</Typography>
        {loading ? <Box sx={{ display: 'flex', justifyContent: 'center', py: 4 }}><CircularProgress size={28} /></Box>
          : matches.length === 0 ? <Alert severity="info">{t("Chưa có template nào được xuất bản trong thư viện.")}</Alert>
          : (
            <Box sx={{ display: 'grid', gap: 1 }}>
              {matches.map(match => {
                const isSelected = match.template_version_id === selectedId;
                return (
                  <Card key={match.template_version_id} variant="outlined"
                    sx={{ cursor: 'pointer', borderColor: isSelected ? 'secondary.dark' : undefined, borderWidth: isSelected ? 2 : 1 }}
                    onClick={() => setSelectedId(match.template_version_id)}>
                    <CardContent sx={{ py: 1.5, '&:last-child': { pb: 1.5 } }}>
                      <Box sx={{ display: 'flex', justifyContent: 'space-between', gap: 1, flexWrap: 'wrap' }}>
                        <Box>
                          <Typography variant="body1" fontWeight={600}>{match.title} · {t("Phiên bản ")}{match.version_number}</Typography>
                          <Typography variant="caption" color="text.secondary">{match.job_family_name}{match.level_band ? ` · ${match.level_band}` : ''}</Typography>
                        </Box>
                        <Box sx={{ display: 'flex', gap: 0.5, flexWrap: 'wrap', alignItems: 'center' }}>
                          {match.family_match && <Chip size="small" color="success" label={t("Cùng nhóm ngành")} />}
                          {match.level_match && <Chip size="small" color="success" label={t("Cùng cấp bậc")} />}
                        </Box>
                      </Box>
                      <Typography variant="body2" sx={{ mt: 0.5 }}>
                        {t("{0} tiêu chí bắt buộc · {1} tiêu chí ưu tiên", match.must_have_count, match.nice_to_have_count)} · {t("Bắt buộc")} {match.mandatory_weight_total}% / {t("Ưu tiên")} {match.nice_to_have_weight_total}%
                      </Typography>
                    </CardContent>
                  </Card>
                );
              })}
            </Box>
          )}
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose} disabled={applying}>{t("Hủy")}</Button>
        <Button variant="contained" color="secondary" onClick={apply}
          disabled={!selected || applying || hasOpenCriteria}>{applying ? t("Đang áp dụng…") : t("Áp dụng template")}</Button>
      </DialogActions>
    </Dialog>
  );
}
