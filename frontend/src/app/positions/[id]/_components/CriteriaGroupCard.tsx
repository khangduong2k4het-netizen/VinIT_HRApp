'use client';

import { Box, Button, Card, CardContent, Chip, Divider, List, ListItem, Typography } from '@mui/material';
import AddIcon from '@mui/icons-material/Add';
import DeleteOutlineIcon from '@mui/icons-material/DeleteOutline';
import EditOutlinedIcon from '@mui/icons-material/EditOutlined';
import { useI18n } from '@/i18n/I18nProvider';
import {
  criteriaInGroup, criterionEffectiveWeight, criterionShare, formatPercent, groupTotal, isHundred, type CriterionCategory,
} from '@/lib/criteriaWeights';
import type { CriteriaVersion, Criterion } from '@/types';

export function requirementSpecSummary(criterion: Criterion, t: (text: string) => string): string {
  const spec = criterion.requirement_spec;
  if (!spec) return t("Chưa có đặc tả yêu cầu cấu trúc; hệ thống sẽ suy luận bản nháp khi HR duyệt.");
  const details: string[] = [spec.kind];
  if (spec.min_years != null) details.push(`≥ ${spec.min_years} ${t("năm")}`);
  if (spec.required_degree_level != null) details.push(`${t("bậc bằng")} ${spec.required_degree_level}`);
  if (spec.required_ielts != null) details.push(`IELTS ${spec.required_ielts}`);
  if (spec.required_toeic != null) details.push(`TOEIC ${spec.required_toeic}`);
  if (spec.required_cefr) details.push(spec.required_cefr);
  if (spec.terms?.length) details.push(spec.terms.join(', '));
  return details.join(' · ');
}

const GROUP_STYLE: Record<CriterionCategory, { background: string; color: string }> = {
  MUST_HAVE: { background: '#FDF2F2', color: '#941616' },
  NICE_TO_HAVE: { background: '#E8F1FC', color: '#0A2B57' },
};

type Props = {
  version: CriteriaVersion;
  category: CriterionCategory;
  /** Criteria the fairness screen flagged. */
  flaggedIds: Set<string | null | undefined>;
  canEdit: boolean;
  onAdd: () => void;
  onEdit: (criterion: Criterion) => void;
  onDelete: (criterion: Criterion) => void;
};

/** The criteria of one group with their share of the group and of the total score. */
export default function CriteriaGroupCard({ version, category, flaggedIds, canEdit, onAdd, onEdit, onDelete }: Props) {
  const { t } = useI18n();
  const style = GROUP_STYLE[category];
  const items = criteriaInGroup(version.criteria, category);
  const total = groupTotal(version.criteria, category);
  // An empty NICE_TO_HAVE group is fine; an empty MUST_HAVE group is not.
  const totalOk = isHundred(total) || (category === 'NICE_TO_HAVE' && items.length === 0);
  const groupWeight = category === 'MUST_HAVE' ? version.mandatory_weight_total : version.nice_to_have_weight_total;

  return (
    <Card>
      <CardContent>
        <Box sx={{ display: 'flex', alignItems: 'center', mb: 2 }}>
          <Chip label={category === 'MUST_HAVE' ? t("BẮT BUỘC") : t("ƯU TIÊN")} size="small"
            sx={{ backgroundColor: style.background, color: style.color, fontWeight: 700, fontSize: 11, mr: 2 }} />
          <Typography variant="h4" sx={{ fontSize: 16, fontWeight: 600 }}>
            {category === 'MUST_HAVE' ? t("                      Tiêu chí bắt buộc (") : t("                      Tiêu chí ưu tiên (")}{groupWeight}{t("% tổng điểm)")}
          </Typography>
        </Box>
        <Divider sx={{ mb: 2 }} />
        <List disablePadding>
          {items.map((crit, idx) => (
            <ListItem key={crit.criterion_id} sx={{ px: 0, py: 1, flexDirection: 'column', alignItems: 'flex-start' }}>
              <Box sx={{ width: '100%', display: 'flex', justifyContent: 'space-between' }}>
                <Typography variant="body2" fontWeight={600}>
                  {idx + 1}. {crit.name}
                  {flaggedIds.has(crit.criterion_id) && <Chip label={t("Cần xem lại")} size="small" color="error" sx={{ ml: 1, height: 20, fontSize: 11 }} />}
                </Typography>
                <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5, flexShrink: 0 }}>
                  <Chip label={`${formatPercent(criterionShare(version.criteria, crit))}% ${t("trong nhóm")} · ${formatPercent(criterionEffectiveWeight(version, crit))}% ${t("tổng")}`} size="small" sx={{ height: 20, fontSize: 11, backgroundColor: '#F3EEEE' }} />
                  {canEdit && (<>
                    <Button size="small" startIcon={<EditOutlinedIcon />} onClick={() => onEdit(crit)}>{t("Sửa")}</Button>
                    <Button size="small" color="error" startIcon={<DeleteOutlineIcon />} onClick={() => onDelete(crit)}>{t("Xóa")}</Button>
                  </>)}
                </Box>
              </Box>
              <Typography variant="body2" color="text.secondary" sx={{ mt: 0.5 }}>
                {crit.description}
              </Typography>
              <Typography variant="caption" color="text.secondary">
                {t("Đặc tả yêu cầu:")} {requirementSpecSummary(crit, t)}
              </Typography>
            </ListItem>
          ))}
        </List>
        <Divider sx={{ my: 2 }} />
        <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 1 }}>
          <Typography variant="body2" color={totalOk ? 'text.secondary' : 'error'}>{t("Tổng trong nhóm:")} {formatPercent(total)}% / 100%</Typography>
          {canEdit && <Button size="small" startIcon={<AddIcon />} onClick={onAdd}>{t("Thêm tiêu chí")}</Button>}
        </Box>
      </CardContent>
    </Card>
  );
}
