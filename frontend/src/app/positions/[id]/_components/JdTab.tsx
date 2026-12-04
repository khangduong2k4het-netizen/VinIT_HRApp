'use client';

import { useState } from 'react';
import {
  Alert, Box, Button, Card, CardContent, Dialog, DialogActions, DialogContent, DialogTitle, FormControl, InputLabel,
  MenuItem, Select, TextField, Typography,
} from '@mui/material';
import EditOutlinedIcon from '@mui/icons-material/EditOutlined';
import { useI18n } from '@/i18n/I18nProvider';
import { positionsApi } from '@/lib/api';
import { errorMessage } from '@/lib/errors';
import { JdFlagBanner } from '@/components/positions/PositionOwnerPanel';
import type { JDVersion, Position } from '@/types';
import type { PositionDetail } from '../hooks/usePositionDetail';

type JdDialogProps = {
  open: boolean;
  onClose: () => void;
  position: Position;
  latestJd: JDVersion;
  /** HR Lead / Admin saving a JD on someone else's position flags it for the owner. */
  editingForOwner: boolean;
  onSaved: (jdVersionId: string) => Promise<void> | void;
};

/** A new JD version, prefilled from the latest one. The dialog is mounted only while open. */
function JdVersionDialog({ open, onClose, position, latestJd, editingForOwner, onSaved }: JdDialogProps) {
  const { t } = useI18n();
  const [content, setContent] = useState(latestJd.content_text);
  const [language, setLanguage] = useState<'vi' | 'en'>(latestJd.language_code);
  const [note, setNote] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const save = async () => {
    if (!content.trim() || saving) return;
    try {
      setSaving(true); setError(null);
      const response = await positionsApi.createJdVersion(position.position_id, {
        content_text: content.trim(), language_code: language, expected_jd_version_id: latestJd.jd_version_id,
        ...(editingForOwner && note.trim() ? { note_to_owner: note.trim() } : {}),
      });
      await onSaved(response.data.jd_version_id);
    } catch (err: any) { setError(errorMessage(err, t("Không thể lưu phiên bản JD."))); }
    finally { setSaving(false); }
  };

  return (
    <Dialog open={open} onClose={() => !saving && onClose()} maxWidth="md" fullWidth>
      <DialogTitle>{t("Tạo phiên bản mô tả công việc mới")}</DialogTitle>
      <DialogContent>
        <Alert severity="info" sx={{ mt: 1, mb: 2 }}>{t("Phiên bản cũ được giữ lại. Sau khi lưu, cần tạo và duyệt tiêu chí mới trước khi xử lý thêm CV.")}</Alert>
        {error && <Alert severity="error" sx={{ mb: 2 }}>{t(error)}</Alert>}
        <FormControl size="small" sx={{ minWidth: 180, mb: 2 }}><InputLabel id="jd-language-label">{t("Ngôn ngữ JD")}</InputLabel>
          <Select labelId="jd-language-label" label={t("Ngôn ngữ JD")} value={language} onChange={e => setLanguage(e.target.value as 'vi' | 'en')}><MenuItem value="vi">{t("Tiếng Việt")}</MenuItem><MenuItem value="en">English</MenuItem></Select>
        </FormControl>
        <TextField label={t("Nội dung JD")} required fullWidth multiline minRows={12} value={content} onChange={e => setContent(e.target.value)} inputProps={{ maxLength: 100000 }} />
        {editingForOwner && (
          <TextField label={t("Lời nhắn cho người phụ trách (tùy chọn)")} fullWidth multiline minRows={2} sx={{ mt: 2 }}
            value={note} onChange={e => setNote(e.target.value)} inputProps={{ maxLength: 2000 }}
            helperText={t("{0} sẽ thấy cờ \"HR Lead đã sửa JD\" kèm lời nhắn này trong Việc cần làm.", position.owner_name || t("Người phụ trách"))} />
        )}
      </DialogContent>
      <DialogActions><Button onClick={onClose} disabled={saving}>{t("Hủy")}</Button>
        <Button variant="contained" onClick={save} disabled={saving || !content.trim()}>{t("Lưu phiên bản mới")}</Button></DialogActions>
    </Dialog>
  );
}

/** JD versions of the position, and a new version for HR. */
export default function JdTab({ detail }: { detail: PositionDetail }) {
  const { t } = useI18n();
  const { position, jdVersions, latestJd, isOperationRunning, roles, loadData } = detail;
  const [selectedJdId, setSelectedJdId] = useState('');
  const [dialogOpen, setDialogOpen] = useState(false);
  if (!position) return null;
  const selectedJd = jdVersions.find(jd => jd.jd_version_id === selectedJdId) || latestJd;
  const openDialog = () => { if (latestJd) setDialogOpen(true); };

  return (
    <Card variant="outlined"><CardContent>
      <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 2, flexWrap: 'wrap', mb: 2 }}>
        <Typography variant="h4">{t("Mô tả công việc")}</Typography>
        {roles.isHR && <Button variant="outlined" startIcon={<EditOutlinedIcon />} disabled={!latestJd || isOperationRunning}
          onClick={openDialog}>{t("Tạo phiên bản JD mới")}</Button>}
      </Box>
      {roles.isHR && <JdFlagBanner position={position} myId={roles.myId} isGlobal={roles.isGlobalHr} onEditJd={openDialog} onChanged={() => loadData()} />}
      {jdVersions.length > 0 ? <>
        <FormControl size="small" sx={{ minWidth: 180, mb: 2 }}><InputLabel id="jd-version-label">{t("Phiên bản JD")}</InputLabel>
          <Select labelId="jd-version-label" label={t("Phiên bản JD")} value={selectedJd?.jd_version_id || ''} onChange={e => setSelectedJdId(e.target.value)}>
            {jdVersions.map(jd => <MenuItem key={jd.jd_version_id} value={jd.jd_version_id}>{t("Phiên bản ")}{jd.version_number}{jd.jd_version_id === latestJd?.jd_version_id ? t(" · mới nhất") : ''}
              {position.jd_flag === 'EDITED_BY_LEAD' && jd.version_number === position.jd_flag_version_number ? ` · ${t("HR Lead sửa")}` : ''}</MenuItem>)}
          </Select></FormControl>
        <Typography variant="body2" sx={{ whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' }}>{selectedJd?.content_text}</Typography>
      </> : <Typography color="text.secondary">{t("Chưa có mô tả công việc.")}</Typography>}
      </CardContent>

      {dialogOpen && latestJd && (
        <JdVersionDialog open onClose={() => setDialogOpen(false)} position={position} latestJd={latestJd}
          editingForOwner={!!position.owner_user_id && position.owner_user_id !== roles.myId}
          onSaved={async jdVersionId => { setDialogOpen(false); setSelectedJdId(jdVersionId); await loadData(); }} />
      )}
    </Card>
  );
}
