'use client';

/**
 * Create a position (plan 6.5: moved out of positions/page.tsx).
 *
 * Department (the code is generated from its format), title, job family, level, an optional published rubric
 * template to start the criteria from, the Hiring Manager, the owning recruiter (ADMIN / HR_LEAD hand the
 * position to a recruiter; a recruiter runs what they create), and the JD, optionally imported from a public
 * job-posting link. The dialog stays mounted, so a draft survives Cancel until the position is created.
 */
import { useEffect, useState } from 'react';
import {
  Alert, Autocomplete, Box, Button, Chip, CircularProgress, Dialog, DialogActions, DialogContent, DialogTitle,
  FormControl, Grid, InputLabel, MenuItem, Select, TextField, Typography,
} from '@mui/material';
import LinkIcon from '@mui/icons-material/Link';
import { useI18n } from '@/i18n/I18nProvider';
import { useConfirm } from '@/components/common/ConfirmProvider';
import { departmentsApi, positionsApi, rubricApi, usersApi } from '@/lib/api';
import { errorMessage } from '@/lib/errors';
import type { Department, JobFamily, Position, UserSummary } from '@/types';

export const renderDepartmentCode = (codeFormat: string, sequence: number) =>
  codeFormat.replace(/\{SEQ(?::(0+))?\}/, (_match, zeros: string | undefined) =>
    String(sequence).padStart((zeros || '').length || 1, '0'));

type PublishedTemplate = { template_id: string; title: string; level_band: string | null; job_family_id: string;
  job_family_name: string; published_version_id: string | null; published_version_number: number | null; published_item_count: number;
  published_has_jd?: boolean };

const EMPTY_FORM = {
  department_id: '', title: '', jd_content: '', hiring_manager_user_id: '', owner_user_id: '', job_family_id: '', level: '', posting_content: '',
};

type Props = {
  open: boolean;
  onClose: () => void;
  isGlobal: boolean;
  myId: string;
  families: JobFamily[];
  /** Called with the new position and the template version chosen to start its criteria ('' = none). */
  onCreated: (position: Position, templateVersionId: string) => Promise<void> | void;
};

export default function CreatePositionDialog({ open, onClose, isGlobal, myId, families, onCreated }: Props) {
  const { t } = useI18n();
  const askConfirm = useConfirm();
  const [createError, setCreateError] = useState<string | null>(null);
  const [createLoading, setCreateLoading] = useState(false);
  const [departments, setDepartments] = useState<Department[]>([]);
  const [departmentsLoading, setDepartmentsLoading] = useState(false);
  const [recruiterOptions, setRecruiterOptions] = useState<UserSummary[]>([]);
  const [formData, setFormData] = useState(EMPTY_FORM);
  // Import a JD draft from a public job-posting link.
  const [jdUrl, setJdUrl] = useState('');
  const [jdImporting, setJdImporting] = useState(false);
  const [jdImportError, setJdImportError] = useState<string | null>(null);
  const [jdImportResult, setJdImportResult] = useState<any | null>(null);
  // Title and level the AI filled in from the posting. A field still holding that value
  // is labelled as an AI suggestion and is refreshed by the next import; once HR types
  // something else, an import leaves it alone.
  const [aiFilled, setAiFilled] = useState<{ title: string; level: string; levelInferred: boolean }>({ title: '', level: '', levelInferred: false });
  // F2.01: start the new position's criteria from a published rubric template ('' = later, on the position page).
  const [publishedTemplates, setPublishedTemplates] = useState<PublishedTemplate[]>([]);
  const [startTemplateVersionId, setStartTemplateVersionId] = useState('');
  // The JD text last filled in from a template's sample JD (to label it and refresh it on another choice).
  const [jdFromTemplate, setJdFromTemplate] = useState('');
  const [hmSearchQuery, setHmSearchQuery] = useState('');
  const [hmOptions, setHmOptions] = useState<UserSummary[]>([]);
  const [hmLoading, setHmLoading] = useState(false);
  const [hmSelectedName, setHmSelectedName] = useState('');
  const selectedDepartment = departments.find((department) => department.department_id === formData.department_id);
  const positionCodePreview = selectedDepartment
    ? renderDepartmentCode(selectedDepartment.code_format, selectedDepartment.next_sequence)
    : '';

  // Published templates for the "initial criteria" choice, loaded when the dialog opens.
  useEffect(() => {
    if (!open) return;
    setCreateError(null);
    rubricApi.listTemplates({ status: 'PUBLISHED' })
      .then(res => setPublishedTemplates((res.data || []).filter((tpl: PublishedTemplate) => tpl.published_version_id)))
      .catch(() => setPublishedTemplates([]));
  }, [open]);

  // Preload the department dropdown and the Hiring Manager list as soon as
  // the dialog opens, so both choices are visible without typing.
  useEffect(() => {
    if (!open) return;
    let active = true;
    setDepartmentsLoading(true);
    setHmLoading(true);
    Promise.allSettled([
      departmentsApi.list(false),
      usersApi.list({ role: 'HIRING_MANAGER' }),
      isGlobal ? usersApi.list({ role: 'HR_RECRUITER' }) : Promise.resolve({ data: [] }),
    ]).then(([departmentResult, hmResult, recruiterResult]) => {
      if (!active) return;
      setRecruiterOptions(recruiterResult.status === 'fulfilled' ? recruiterResult.value.data || [] : []);
      if (departmentResult.status === 'fulfilled') {
        setDepartments(departmentResult.value.data || []);
      } else {
        setDepartments([]);
        setCreateError(errorMessage(departmentResult.reason, t("Không thể tải danh sách phòng ban.")));
      }
      setHmOptions(hmResult.status === 'fulfilled' ? hmResult.value.data || [] : []);
    }).finally(() => {
      if (active) {
        setDepartmentsLoading(false);
        setHmLoading(false);
      }
    });
    return () => { active = false; };
  }, [open, isGlobal, t]);

  // Same job family first, then same level, then by title.
  const sameLevel = (tpl: PublishedTemplate) => !!formData.level.trim() && (tpl.level_band || '').trim().toLowerCase() === formData.level.trim().toLowerCase();
  const sortedTemplates = [...publishedTemplates].sort((a, b) =>
    Number(b.job_family_id === formData.job_family_id) - Number(a.job_family_id === formData.job_family_id)
    || Number(sameLevel(b)) - Number(sameLevel(a)) || a.title.localeCompare(b.title));
  const startTemplate = publishedTemplates.find(tpl => tpl.published_version_id === startTemplateVersionId);

  // Choosing a template also pre-fills the JD with its sample JD. A JD HR wrote or imported is only
  // replaced after confirmation; a JD that still holds the previous template's sample is refreshed silently.
  const chooseStartTemplate = async (versionId: string) => {
    setStartTemplateVersionId(versionId);
    const tpl = publishedTemplates.find(item => item.published_version_id === versionId);
    if (!versionId || !tpl?.published_has_jd) return;
    try {
      const sample = ((await rubricApi.getVersion(versionId)).data?.jd_template || '').trim();
      if (!sample) return;
      const current = formData.jd_content.trim();
      if (current && current !== jdFromTemplate.trim() && current !== sample
          && !(await askConfirm(t("Mẫu này có JD mẫu. Thay nội dung JD hiện tại bằng JD mẫu?")))) return;
      setJdFromTemplate(sample);
      setFormData(prev => ({ ...prev, jd_content: sample }));
    } catch { /* the template is still applied; HR writes the JD */ }
  };

  const resetForm = () => {
    setStartTemplateVersionId(''); setJdFromTemplate('');
    setFormData(EMPTY_FORM);
    setJdUrl(''); setJdImportResult(null); setJdImportError(null); setAiFilled({ title: '', level: '', levelInferred: false });
    setHmSelectedName(''); setHmSearchQuery(''); setHmOptions([]);
  };

  const handleCreatePosition = async () => {
    try {
      setCreateLoading(true); setCreateError(null);
      const payload = {
        department_id: formData.department_id,
        title: formData.title,
        jd_content: formData.jd_content,
        hiring_manager_user_id: formData.hiring_manager_user_id,
        ...(isGlobal && formData.owner_user_id ? { owner_user_id: formData.owner_user_id } : {}),
        ...(formData.job_family_id ? { job_family_id: formData.job_family_id } : {}),
        ...(formData.level.trim() ? { level: formData.level.trim() } : {}),
        ...(formData.posting_content.trim() ? { posting_content: formData.posting_content.trim() } : {}),
      };
      const created = (await positionsApi.create(payload)).data;
      const templateVersionId = startTemplateVersionId;
      onClose();
      resetForm();
      await onCreated(created, templateVersionId);
    } catch (err: any) {
      setCreateError(errorMessage(err, t("Không thể tạo vị trí mới")));
    } finally {
      setCreateLoading(false);
    }
  };

  const handleImportJd = async () => {
    const url = jdUrl.trim();
    if (!url || jdImporting) return;
    if (formData.jd_content.trim() && !(await askConfirm(t("Nội dung JD hiện tại sẽ được thay bằng JD lấy từ đường dẫn. Tiếp tục?")))) return;
    try {
      setJdImporting(true); setJdImportError(null); setJdImportResult(null);
      const data = (await positionsApi.importJd(url)).data;
      const aiTitle = (data.title || '').trim();
      const aiLevel = (data.level || '').trim();
      const replaceable = (current: string, previousAi: string) => !current.trim() || current === previousAi;
      const keptTitle = !!aiTitle && !replaceable(formData.title, aiFilled.title) && formData.title.trim() !== aiTitle;
      const keptLevel = !!aiLevel && !replaceable(formData.level, aiFilled.level) && formData.level.trim() !== aiLevel;
      setFormData(prev => ({
        ...prev,
        jd_content: data.jd_content || prev.jd_content,
        posting_content: data.posting_content || prev.posting_content,
        title: aiTitle && replaceable(prev.title, aiFilled.title) ? aiTitle : prev.title,
        level: aiLevel && replaceable(prev.level, aiFilled.level) ? aiLevel : prev.level,
      }));
      setAiFilled({ title: aiTitle, level: aiLevel, levelInferred: data.level_basis === 'INFERRED' });
      setJdImportResult({ ...data, keptTitle, keptLevel });
    } catch (err: any) {
      setJdImportError(errorMessage(err, t("Không lấy được JD từ đường dẫn này")));
    } finally {
      setJdImporting(false);
    }
  };

  return (
    <Dialog
      open={open}
      onClose={() => { if (!createLoading) onClose(); }}
      maxWidth="md"
      fullWidth
    >
      <DialogTitle sx={{ color: 'primary.main', fontWeight: 700 }}>{t("Tạo vị trí tuyển dụng mới")}</DialogTitle>
      <DialogContent dividers>
        {createError && <Alert severity="error" sx={{ mb: 2 }}>{t(createError)}</Alert>}
        <Grid container spacing={3} sx={{ pt: 1 }}>
          <Grid item xs={12}>
            <FormControl fullWidth required>
              <InputLabel id="create-position-department-label">{t("Đơn vị / Phòng ban")}</InputLabel>
              <Select
                labelId="create-position-department-label"
                label={t("Đơn vị / Phòng ban")}
                value={formData.department_id}
                onChange={(e) => setFormData({ ...formData, department_id: e.target.value })}
                disabled={departmentsLoading}
              >
                {departments.map((department) => (
                  <MenuItem key={department.department_id} value={department.department_id}>
                    {department.name}
                  </MenuItem>
                ))}
              </Select>
            </FormControl>
            {departmentsLoading && <Typography variant="caption" color="text.secondary">{t("Đang tải danh sách phòng ban...")}</Typography>}
            {!departmentsLoading && departments.length === 0 && (
              <Alert severity="warning" sx={{ mt: 1 }}>{t("Chưa có phòng ban đang hoạt động. Admin cần tạo phòng ban trước.")}</Alert>
            )}
          </Grid>
          <Grid item xs={12} sm={6}>
            <TextField
              label={t("Mã vị trí (tự sinh)")}
              fullWidth
              value={positionCodePreview}
              placeholder={t("Chọn phòng ban để sinh mã")}
              helperText={selectedDepartment
                ? t("Sinh theo mã định dạng {0}", selectedDepartment.code_format)
                : t("Mã được sinh theo mã định dạng của phòng ban, ví dụ REQ-IT-001")}
              InputProps={{ readOnly: true }}
            />
          </Grid>
          <Grid item xs={12} sm={6}>
            <TextField
              label={t("Tên vị trí")}
              fullWidth
              required
              value={formData.title}
              onChange={(e) => setFormData({ ...formData, title: e.target.value })}
              placeholder="Senior Software Engineer"
              helperText={formData.title && formData.title === aiFilled.title ? t("AI điền từ tin tuyển dụng, bạn có thể sửa.") : undefined}
            />
          </Grid>
          <Grid item xs={12} sm={7}>
            <TextField select fullWidth label={t("Nhóm ngành")} value={formData.job_family_id}
              onChange={(e) => setFormData({ ...formData, job_family_id: e.target.value })}
              helperText={t("Dùng để gợi ý template rubric phù hợp.")}>
              <MenuItem value="">{t("Chưa chọn")}</MenuItem>
              {families.map(f => <MenuItem key={f.job_family_id} value={f.job_family_id}>{f.name}</MenuItem>)}
            </TextField>
          </Grid>
          <Grid item xs={12} sm={5}>
            <TextField fullWidth label={t("Cấp bậc")} value={formData.level} inputProps={{ maxLength: 100, list: 'position-levels' }}
              onChange={(e) => setFormData({ ...formData, level: e.target.value })} placeholder="Senior"
              helperText={formData.level && formData.level === aiFilled.level
                ? (aiFilled.levelInferred ? t("Tin không ghi cấp bậc; AI suy ra từ yêu cầu kinh nghiệm. Hãy kiểm tra.") : t("AI điền từ tin tuyển dụng, bạn có thể sửa."))
                : undefined} />
            <datalist id="position-levels">
              {['Intern', 'Fresher', 'Junior', 'Middle', 'Senior', 'Lead', 'Manager', 'Director'].map(level => <option key={level} value={level} />)}
            </datalist>
          </Grid>
          <Grid item xs={12}>
            <TextField select fullWidth label={t("Bộ tiêu chí ban đầu")} value={startTemplateVersionId}
              onChange={(e) => { void chooseStartTemplate(e.target.value); }}
              SelectProps={{ displayEmpty: true, renderValue: () => startTemplate
                ? `${startTemplate.title}${startTemplate.level_band ? ` · ${startTemplate.level_band}` : ''}`
                : t("Để sau: AI đề xuất từ JD hoặc tự soạn trên trang vị trí") }}
              InputLabelProps={{ shrink: true }}
              helperText={startTemplate
                ? t("Mẫu được sao chép thành bộ tiêu chí nháp cho vị trí; HR và Hiring Manager vẫn phải duyệt trước khi chấm CV.")
                : publishedTemplates.length
                  ? t("Chọn một mẫu trong thư viện rubric, hoặc để AI đề xuất tiêu chí từ JD trên trang vị trí.")
                  : t("Thư viện rubric chưa có mẫu nào được xuất bản.")}>
              <MenuItem value="">{t("Để sau: AI đề xuất từ JD hoặc tự soạn trên trang vị trí")}</MenuItem>
              {sortedTemplates.map(tpl => (
                <MenuItem key={tpl.published_version_id!} value={tpl.published_version_id!}>
                  <Box sx={{ display: 'flex', gap: 1, alignItems: 'center', flexWrap: 'wrap' }}>
                    <span>{tpl.title}{tpl.level_band ? ` · ${tpl.level_band}` : ''}</span>
                    <Typography component="span" variant="caption" color="text.secondary">
                      {tpl.job_family_name} · {t("{0} tiêu chí", tpl.published_item_count)} · {t("Phiên bản ")}{tpl.published_version_number}
                      {tpl.published_has_jd ? ` · ${t("Có JD mẫu")}` : ''}
                    </Typography>
                    {formData.job_family_id && tpl.job_family_id === formData.job_family_id && <Chip size="small" color="success" label={t("Cùng nhóm ngành")} />}
                    {sameLevel(tpl) && <Chip size="small" color="success" label={t("Cùng cấp bậc")} />}
                  </Box>
                </MenuItem>
              ))}
            </TextField>
          </Grid>
          <Grid item xs={12}>
            <Autocomplete
              options={hmOptions}
              loading={hmLoading}
              getOptionLabel={(opt: any) => typeof opt === 'string' ? opt : opt.display_name || ''}
              isOptionEqualToValue={(opt: any, val: any) => opt.user_id === val?.user_id}
              inputValue={hmSearchQuery}
              onInputChange={(_, val) => setHmSearchQuery(val)}
              noOptionsText={t("Không tìm thấy Hiring Manager đang hoạt động")}
              value={hmOptions.find((option) => option.user_id === formData.hiring_manager_user_id)
                || (formData.hiring_manager_user_id ? { user_id: formData.hiring_manager_user_id, display_name: hmSelectedName } as UserSummary : null)}
              onChange={(_, val: any) => {
                if (val && typeof val === 'object') {
                  setFormData({ ...formData, hiring_manager_user_id: val.user_id });
                  setHmSelectedName(val.display_name);
                } else {
                  setFormData({ ...formData, hiring_manager_user_id: '' });
                  setHmSelectedName('');
                }
              }}
              renderInput={(params) => (
                <TextField
                  {...params}
                  label="Hiring Manager" required
                  placeholder={t("Chọn Hiring Manager")}
                  helperText={t("Danh sách Hiring Manager đang hoạt động đã tải sẵn; nhập tên để lọc nhanh. Chỉ chọn HM khác tài khoản HR; người này sẽ duyệt chuyên môn.")}
                  InputProps={{
                    ...params.InputProps,
                    endAdornment: (
                      <>
                        {hmLoading ? <CircularProgress size={16} /> : null}
                        {params.InputProps.endAdornment}
                      </>
                    ),
                  }}
                />
              )}
            />
          </Grid>
          <Grid item xs={12}>
            {isGlobal ? (
              <TextField select fullWidth required label={t("Giao cho Recruiter")} value={formData.owner_user_id}
                onChange={(e) => setFormData({ ...formData, owner_user_id: e.target.value })}
                helperText={recruiterOptions.length
                  ? t("Người phụ trách vị trí: nhận CV, xác minh, đề xuất tiêu chí và sửa JD. Có thể đổi sau trên trang vị trí.")
                  : t("Chưa có HR Recruiter đang hoạt động. Admin cần cấp vai trò HR Recruiter trước.")}>
                {recruiterOptions.filter(user => user.user_id !== formData.hiring_manager_user_id).map(user => (
                  <MenuItem key={user.user_id} value={user.user_id}>
                    {user.display_name}{user.user_id === myId ? ` (${t("bạn")})` : ''}
                  </MenuItem>
                ))}
              </TextField>
            ) : (
              <Alert severity="info" icon={false}>{t("Bạn sẽ là người phụ trách vị trí này.")}</Alert>
            )}
          </Grid>
          <Grid item xs={12}>
            <Box sx={{ p: 2, border: '1px dashed #C9D3E0', borderRadius: 2, backgroundColor: 'background.subtle' }}>
              <Typography variant="subtitle2" sx={{ color: 'primary.main', mb: 0.5 }}>{t("Lấy JD từ đường dẫn tin tuyển dụng (tùy chọn)")}</Typography>
              <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mb: 1.5 }}>
                {t("Dán link trang tuyển dụng công khai, ví dụ vinuni.talent.vn. Hệ thống đọc trang, AI lọc ra phần mô tả công việc và yêu cầu, rồi điền vào ô JD bên dưới để bạn rà soát.")}
              </Typography>
              <Box sx={{ display: 'flex', gap: 1, alignItems: 'flex-start', flexWrap: 'wrap' }}>
                <TextField size="small" sx={{ flex: 1, minWidth: 260 }} value={jdUrl}
                  onChange={(e) => setJdUrl(e.target.value)}
                  onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); handleImportJd(); } }}
                  placeholder="https://vinuni.talent.vn/job/..." inputProps={{ 'aria-label': t("Đường dẫn tin tuyển dụng") }} />
                <Button variant="outlined" startIcon={jdImporting ? <CircularProgress size={16} /> : <LinkIcon />}
                  onClick={handleImportJd} disabled={jdImporting || !/^https?:\/\/\S+/i.test(jdUrl.trim())}
                  sx={{ borderColor: 'primary.main', color: 'primary.main' }}>
                  {jdImporting ? t("Đang lấy JD…") : t("Lấy JD")}
                </Button>
              </Box>
              {jdImportError && <Alert severity="error" sx={{ mt: 1.5 }}>{t(jdImportError)}</Alert>}
              {jdImportResult && (
                <Alert severity={jdImportResult.ai_used ? 'info' : 'warning'} sx={{ mt: 1.5 }}>
                  <Typography variant="body2" fontWeight={600}>
                    {jdImportResult.ai_used
                      ? t("Đã lấy JD và AI đã lọc lại nội dung. Hãy đọc kỹ và chỉnh sửa trước khi tạo vị trí.")
                      : t("Đã lấy nguyên văn nội dung trang (AI chưa lọc lại). Hãy tự rút gọn trước khi tạo vị trí.")}
                  </Typography>
                  <Typography variant="caption" sx={{ display: 'block' }}>
                    {t("Nguồn")}: {jdImportResult.final_url}
                    {jdImportResult.metadata?.posting_id ? ` · ${t("Mã tin")}: ${jdImportResult.metadata.posting_id}` : ''}
                    {jdImportResult.metadata?.valid_through ? ` · ${t("Hạn nộp")}: ${jdImportResult.metadata.valid_through}` : ''}
                    {jdImportResult.metadata?.employment_type ? ` · ${jdImportResult.metadata.employment_type}` : ''}
                  </Typography>
                  {(jdImportResult.keptTitle || jdImportResult.keptLevel) && (
                    <Typography variant="caption" sx={{ display: 'block' }}>
                      {t("Giữ nguyên nội dung bạn đã nhập. AI gợi ý:")}
                      {jdImportResult.keptTitle ? ` ${t("Tên vị trí")}: ${jdImportResult.title}` : ''}
                      {jdImportResult.keptTitle && jdImportResult.keptLevel ? ' ·' : ''}
                      {jdImportResult.keptLevel ? ` ${t("Cấp bậc")}: ${jdImportResult.level}` : ''}
                    </Typography>
                  )}
                  {jdImportResult.language_code === 'vi' && (
                    <Typography variant="caption" sx={{ display: 'block' }}>{t("Tin tuyển dụng viết bằng tiếng Việt; JD được giữ nguyên ngôn ngữ gốc.")}</Typography>
                  )}
                  {(jdImportResult.notes || []).length > 0 && (
                    <Box component="ul" sx={{ m: 0, mt: 0.5, pl: 2.5 }}>
                      {jdImportResult.notes.map((note: string, i: number) => (
                        <li key={i}><Typography variant="caption">{note}</Typography></li>
                      ))}
                    </Box>
                  )}
                </Alert>
              )}
            </Box>
          </Grid>
          <Grid item xs={12}>
            <TextField
              label={t("Nội dung Job Description (tiếng Anh)")}
              fullWidth
              required
              multiline
              rows={10}
              value={formData.jd_content}
              onChange={(e) => setFormData({ ...formData, jd_content: e.target.value })}
              placeholder="Paste full JD content here..."
              helperText={jdFromTemplate && formData.jd_content.trim() === jdFromTemplate.trim()
                ? t("JD mẫu điền từ thư viện rubric; hãy chỉnh lại cho vị trí này.")
                : t("Sau khi tạo, bạn có thể yêu cầu AI đề xuất bản nháp tiêu chí từ JD")}
            />
          </Grid>
          <Grid item xs={12}>
            <TextField
              label={t("Nội dung đăng tuyển (hiện cho ứng viên)")}
              fullWidth
              multiline
              rows={5}
              inputProps={{ maxLength: 20000 }}
              value={formData.posting_content}
              onChange={(e) => setFormData({ ...formData, posting_content: e.target.value })}
              helperText={t("Giới thiệu, quyền lợi, hạn nộp… Hiện cùng JD trên trang tuyển dụng; không dùng để chấm điểm.")}
            />
          </Grid>
        </Grid>
      </DialogContent>
      <DialogActions sx={{ p: 3 }}>
        <Button onClick={onClose} color="inherit">{t("Hủy")}</Button>
        <Button
          onClick={handleCreatePosition}
          variant="contained"
          color="secondary"
          disabled={createLoading || !formData.department_id || !formData.title.trim() || !formData.jd_content.trim() || !formData.hiring_manager_user_id
            || (isGlobal && !formData.owner_user_id)}
        >
          {createLoading ? <CircularProgress size={20} color="inherit" /> : t("Tạo vị trí")}
        </Button>
      </DialogActions>
    </Dialog>
  );
}
