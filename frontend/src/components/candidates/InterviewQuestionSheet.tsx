'use client';

// Interview question sheet: a free-text sheet per interview session where HR drafts the questions to ask.
// It can be pre-filled from the evidence-based suggestions, edited freely, saved, and copied. It is for the
// interviewers only: it is never put in the .ics file nor sent to the candidate.
import * as React from 'react';
import { useState } from 'react';
import { Alert, Box, Button, Chip, Stack, TextField, Tooltip, Typography } from '@mui/material';
import ContentCopyIcon from '@mui/icons-material/ContentCopy';
import SaveOutlinedIcon from '@mui/icons-material/SaveOutlined';
import PlaylistAddOutlinedIcon from '@mui/icons-material/PlaylistAddOutlined';
import { interviewsApi } from '@/lib/api';
import { useI18n } from '@/i18n/I18nProvider';

export const QUESTION_NOTES_MAX = 8000;

export type SheetQuestion = {
  criterion_id: string; criterion_name: string; kind: 'VERIFY' | 'DEEPEN' | 'GAP';
  question: string; listen_for: string; evidence_quote: string | null; page_number: number | null;
};

const KIND_LABEL: Record<SheetQuestion['kind'], string> = {
  VERIFY: 'Xác minh',
  DEEPEN: 'Đào sâu',
  GAP: 'Lấp khoảng trống',
};

/** Plain-text version of the suggested questions (grouped by criterion), followed by room for HR's own. */
export function buildQuestionSheetText(questions: SheetQuestion[], t: (key: string, ...args: any[]) => string): string {
  const groups: { id: string; name: string; items: SheetQuestion[] }[] = [];
  for (const q of questions) {
    let g = groups.find(x => x.id === q.criterion_id);
    if (!g) { g = { id: q.criterion_id, name: q.criterion_name, items: [] }; groups.push(g); }
    g.items.push(q);
  }
  const blocks = groups.map(g => {
    const lines = g.items.map((q, i) => {
      const parts = [`${i + 1}. [${t(KIND_LABEL[q.kind])}] ${q.question}`];
      if (q.evidence_quote) {
        parts.push(`   ${t('Bằng chứng')}: “${q.evidence_quote}”${q.page_number ? ` (${t('Trang {0}', q.page_number)})` : ''}`);
      }
      parts.push(`   ${t('Nên lắng nghe')}: ${q.listen_for}`);
      return parts.join('\n');
    });
    return `${g.name}\n${lines.join('\n')}`;
  });
  blocks.push(`${t('Câu hỏi của tôi')}:\n- `);
  return blocks.join('\n\n').slice(0, QUESTION_NOTES_MAX);
}

export default function InterviewQuestionSheet({
  sessionId,
  initialNotes,
  canEdit,
  questions,
}: {
  sessionId: string;
  initialNotes: string | null;
  canEdit: boolean;
  questions: SheetQuestion[];
}) {
  const { t } = useI18n();
  const [draft, setDraft] = useState(initialNotes || '');
  const [saved, setSaved] = useState(initialNotes || '');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [info, setInfo] = useState<string | null>(null);
  const [confirmFill, setConfirmFill] = useState(false);

  const dirty = draft !== saved;

  const applySuggestions = () => {
    const text = buildQuestionSheetText(questions, t);
    setConfirmFill(false);
    setError(null);
    if (text === saved) {
      setDraft(text);
      setInfo(t('Nội dung điền từ gợi ý trùng với bản đã lưu, nên không có gì cần lưu.'));
      return;
    }
    setDraft(text);
    setInfo(null);
  };

  const fillFromSuggestions = () => {
    if (!questions.length) return;
    // Ask inside the page (a browser dialog can be suppressed) before replacing what is there.
    if (draft.trim()) {
      setConfirmFill(true);
      return;
    }
    applySuggestions();
  };

  const save = async () => {
    if (busy || !dirty) return;
    setBusy(true);
    setError(null);
    setInfo(null);
    try {
      const res = await interviewsApi.saveQuestionNotes(sessionId, draft);
      const value: string = res.data?.question_notes || '';
      setSaved(value);
      setDraft(value);
      setInfo(t('Đã lưu phiếu câu hỏi.'));
    } catch (err: any) {
      const d = err.response?.data?.detail;
      setError(typeof d === 'string' && d ? d : t('Không thể lưu phiếu câu hỏi.'));
    } finally {
      setBusy(false);
    }
  };

  const copy = async () => {
    if (!draft.trim()) return;
    try {
      await navigator.clipboard.writeText(draft);
      setError(null);
      setInfo(t('Đã sao chép'));
      window.setTimeout(() => setInfo(null), 2000);
    } catch {
      setError(t('Không thể sao chép. Hãy bôi đen và sao chép thủ công.'));
    }
  };

  return (
    <Box sx={{ mt: 1.5, pt: 1.5, borderTop: '1px dashed', borderColor: 'divider' }}>
      <Stack direction="row" spacing={1} alignItems="center" justifyContent="space-between" flexWrap="wrap" useFlexGap sx={{ mb: 0.75 }}>
        <Stack direction="row" spacing={1} alignItems="center">
          <Typography variant="body2" fontWeight={700}>{t('Phiếu câu hỏi phỏng vấn')}</Typography>
          {canEdit && (
            dirty
              ? <Chip size="small" color="warning" label={t('Chưa lưu')} />
              : <Chip size="small" variant="outlined" color={saved ? 'success' : 'default'} label={saved ? t('Đã lưu') : t('Phiếu trống')} />
          )}
        </Stack>
        <Stack direction="row" spacing={0.75} flexWrap="wrap" useFlexGap>
          {canEdit && (
            <Button size="small" variant="outlined" startIcon={<PlaylistAddOutlinedIcon fontSize="small" />} onClick={fillFromSuggestions} disabled={!questions.length || busy}>
              {t('Điền từ gợi ý')}
            </Button>
          )}
          <Button size="small" variant="outlined" startIcon={<ContentCopyIcon fontSize="small" />} onClick={copy} disabled={!draft.trim()}>
            {t('Sao chép phiếu')}
          </Button>
          {canEdit && (
            <Tooltip title={dirty ? '' : t('Chưa có thay đổi để lưu')}>
              <span>
                <Button size="small" variant="contained" color="secondary" startIcon={<SaveOutlinedIcon fontSize="small" />} onClick={save} disabled={!dirty || busy}>
                  {t('Lưu phiếu')}
                </Button>
              </span>
            </Tooltip>
          )}
        </Stack>
      </Stack>
      <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mb: 0.75 }}>
        {t('Dành cho người phỏng vấn, không gửi cho ứng viên.')}
        {!canEdit && ` ${t('Bạn chỉ có quyền xem phiếu này.')}`}
        {canEdit && !dirty && ` ${t('Nút Lưu sáng lên khi bạn sửa nội dung.')}`}
      </Typography>
      {confirmFill && (
        <Alert
          severity="warning"
          sx={{ mb: 1 }}
          action={
            <Stack direction="row" spacing={0.5}>
              <Button color="inherit" size="small" onClick={applySuggestions}>{t('Thay thế')}</Button>
              <Button color="inherit" size="small" onClick={() => setConfirmFill(false)}>{t('Giữ nội dung hiện tại')}</Button>
            </Stack>
          }
        >
          {t('Phiếu đang có nội dung. Điền từ gợi ý sẽ thay thế toàn bộ nội dung đang soạn. Tiếp tục?')}
        </Alert>
      )}
      {error && <Alert severity="error" sx={{ mb: 1 }}>{error}</Alert>}
      {info && <Alert severity="success" sx={{ mb: 1 }}>{info}</Alert>}
      <TextField
        fullWidth
        multiline
        minRows={5}
        maxRows={24}
        size="small"
        value={draft}
        onChange={e => { setDraft(e.target.value.slice(0, QUESTION_NOTES_MAX)); setInfo(null); }}
        placeholder={canEdit ? t('Soạn các câu hỏi bạn muốn hỏi ứng viên…') : ''}
        InputProps={{ readOnly: !canEdit }}
        helperText={canEdit ? t('{0}/{1} ký tự', draft.length, QUESTION_NOTES_MAX) : undefined}
      />
    </Box>
  );
}
