'use client';

import * as React from 'react';
import {
  Alert,
  Box,
  Button,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  FormControl,
  FormControlLabel,
  Radio,
  RadioGroup,
  TextField,
  Typography,
} from '@mui/material';
import { useI18n } from '@/i18n/I18nProvider';

export type Outcome = 'STRONG_MATCH' | 'MATCH' | 'UNCLEAR' | 'NO_MATCH';

export interface CriterionVerdictPayload {
  decidedOutcome: Outcome;
  comment?: string;
  evidenceQuote?: string;
  evidencePage?: number;
}

interface Props {
  open: boolean;
  criterionName: string;
  /** Kết luận hiện tại của máy — hiện ra để HR thấy mình đang đổi từ gì. */
  machineOutcome: Outcome;
  /** Tiêu chí bắt buộc: đổi kết luận thì bắt buộc nêu lý do. */
  isMandatory: boolean;
  saving?: boolean;
  error?: string | null;
  onCancel: () => void;
  onSubmit: (payload: CriterionVerdictPayload) => void;
}

const OUTCOME_ORDER: Outcome[] = ['STRONG_MATCH', 'MATCH', 'UNCLEAR', 'NO_MATCH'];

/**
 * Hộp thoại để HR nói kết luận đúng là gì — nâng cấp, hạ cấp, hoặc xác nhận.
 *
 * Vì sao cần một hộp thoại chứ không phải hai nút "nâng"/"hạ": HR không nghĩ
 * theo delta, họ nghĩ "tiêu chí này thực ra là đáp ứng". Bắt họ chọn "nâng một
 * bậc" nghĩa là bắt họ tự tính bậc — và khi máy đang ở `UNCLEAR`, "nâng" không
 * nói được là nâng lên `MATCH` hay `STRONG_MATCH`.
 *
 * Bốn lựa chọn là bốn câu trả lời được, không phải bốn mức của một thang điểm.
 * `UNCLEAR` vẫn có mặt vì "tôi đọc rồi mà vẫn không kết luận được" là một câu
 * trả lời thật, và nó khác với "chưa ai đọc".
 */
export default function CriterionVerdictDialog({
  open, criterionName, machineOutcome, isMandatory, saving, error, onCancel, onSubmit,
}: Props) {
  const { t } = useI18n();
  const [outcome, setOutcome] = React.useState<Outcome>(machineOutcome);
  const [comment, setComment] = React.useState('');
  const [quote, setQuote] = React.useState('');
  const [page, setPage] = React.useState('');

  // Mỗi lần mở lại là một quyết định mới: giữ giá trị của lần trước sẽ khiến
  // HR bấm "Lưu" và vô tình lặp lại quyết định cũ trên tiêu chí khác.
  React.useEffect(() => {
    if (!open) return;
    setOutcome(machineOutcome);
    setComment('');
    setQuote('');
    setPage('');
  }, [open, machineOutcome]);

  const changed = outcome !== machineOutcome;
  // Hạ cấp = đi XUỐNG trong thang, tức chỉ số TĂNG (danh sách xếp từ tốt nhất
  // xuống). "Đáp ứng → chưa rõ" cũng là hạ cấp vì nó làm hồ sơ mất điểm, nên
  // cũng phải có lý do. Nâng cấp trên tiêu chí bắt buộc cũng vậy: người sau
  // phải đọc được vì sao một yêu cầu bắt buộc lại được ghi nhận là đạt.
  const isDowngrade = OUTCOME_ORDER.indexOf(outcome) > OUTCOME_ORDER.indexOf(machineOutcome);
  const isUpgrade = OUTCOME_ORDER.indexOf(outcome) < OUTCOME_ORDER.indexOf(machineOutcome);
  const mustExplain = isDowngrade || (isUpgrade && isMandatory);
  const canSubmit = !saving && (!mustExplain || comment.trim().length > 0);

  const labels: Record<Outcome, string> = {
    STRONG_MATCH: t('Đáp ứng tốt — có bằng chứng rõ ràng, nổi bật'),
    MATCH: t('Đáp ứng — có bằng chứng trong CV'),
    UNCLEAR: t('Chưa rõ — CV không nói tới, hoặc không đủ để kết luận'),
    NO_MATCH: t('Chưa đáp ứng — CV cho thấy không có, hoặc có bằng chứng ngược lại'),
  };

  // Nhãn ngắn để hiện kết luận hiện tại của máy. Không in thẳng mã enum: "Máy
  // kết luận: STRONG_MATCH" là một chuỗi tiếng Anh trong giao diện tiếng Việt,
  // và HR phải tự dịch nó sang chính các lựa chọn nằm ngay bên dưới.
  const shortLabels: Record<Outcome, string> = {
    STRONG_MATCH: t('Đáp ứng tốt'),
    MATCH: t('Đáp ứng'),
    UNCLEAR: t('Chưa rõ'),
    NO_MATCH: t('Chưa đáp ứng'),
  };

  return (
    <Dialog open={open} onClose={saving ? undefined : onCancel} fullWidth maxWidth="sm" data-testid="verdict-dialog">
      <DialogTitle sx={{ fontSize: 17, fontWeight: 700 }}>{t('Kết luận về tiêu chí')}</DialogTitle>
      <DialogContent dividers>
        <Typography variant="body2" sx={{ fontWeight: 600, mb: 0.5 }}>{criterionName}</Typography>
        <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mb: 2 }}>
          {t('Máy kết luận:')} <strong>{shortLabels[machineOutcome] ?? machineOutcome}</strong>
          {isMandatory && ` · ${t('Tiêu chí bắt buộc')}`}
        </Typography>

        <FormControl component="fieldset" fullWidth>
          <RadioGroup value={outcome} onChange={(event) => setOutcome(event.target.value as Outcome)}>
            {OUTCOME_ORDER.map((value) => (
              <FormControlLabel
                key={value}
                value={value}
                control={<Radio size="small" />}
                label={<Typography variant="body2" sx={{ fontSize: 13 }}>{labels[value]}</Typography>}
                sx={{ alignItems: 'flex-start', mb: 0.5, '& .MuiRadio-root': { pt: 0.25 } }}
              />
            ))}
          </RadioGroup>
        </FormControl>

        <TextField
          label={mustExplain ? t('Lý do (bắt buộc)') : t('Lý do (không bắt buộc)')}
          value={comment}
          onChange={(event) => setComment(event.target.value)}
          fullWidth
          multiline
          minRows={2}
          size="small"
          sx={{ mt: 2 }}
          helperText={
            mustExplain
              ? t('Người sau cần hiểu vì sao kết luận bị đổi. Một câu là đủ.')
              : t('Ghi lại điều bạn thấy trong CV để lần sau không phải đọc lại.')
          }
          inputProps={{ maxLength: 1000, 'data-testid': 'verdict-comment' }}
        />

        <Box sx={{ display: 'flex', gap: 1, mt: 2 }}>
          <TextField
            label={t('Trích dẫn từ CV (không bắt buộc)')}
            value={quote}
            onChange={(event) => {
              setQuote(event.target.value);
              // Trang là vị trí của câu trích. Xoá câu thì con số trang thành con
              // trỏ treo, và ràng buộc `hr_criterion_verdicts_quote_required_for_page`
              // (migration 00042) từ chối nó bằng IntegrityError — tức lỗi 500.
              if (!event.target.value.trim()) setPage('');
            }}
            fullWidth
            size="small"
            helperText={t('Dán đúng câu trong CV. Trích dẫn này thay trích dẫn của máy cho tiêu chí này.')}
            inputProps={{ maxLength: 1000 }}
          />
          <TextField
            label={t('Trang')}
            value={page}
            onChange={(event) => setPage(event.target.value.replace(/[^0-9]/g, ''))}
            size="small"
            sx={{ width: 90 }}
            disabled={!quote.trim()}
            inputProps={{ inputMode: 'numeric', maxLength: 4, 'data-testid': 'verdict-page' }}
          />
        </Box>

        {error && <Alert severity="error" sx={{ mt: 2, py: 0, fontSize: 12 }}>{error}</Alert>}
      </DialogContent>
      <DialogActions sx={{ px: 3, py: 2 }}>
        <Button onClick={onCancel} disabled={saving} size="small">{t('Hủy')}</Button>
        <Button
          variant="contained"
          size="small"
          disabled={!canSubmit}
          data-testid="verdict-submit"
          onClick={() => onSubmit({
            decidedOutcome: outcome,
            comment: comment.trim() || undefined,
            evidenceQuote: quote.trim() || undefined,
            evidencePage: quote.trim() && page ? Number(page) : undefined,
          })}
        >
          {saving ? t('Đang lưu...') : t('Lưu kết luận')}
        </Button>
      </DialogActions>
    </Dialog>
  );
}
