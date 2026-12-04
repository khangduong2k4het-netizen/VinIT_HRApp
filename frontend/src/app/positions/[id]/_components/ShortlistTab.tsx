'use client';

import Link from 'next/link';
import { Button, Card, CardContent, Typography } from '@mui/material';
import { useI18n } from '@/i18n/I18nProvider';

/** The shortlists of a position live on the Shortlist page; this tab points there. */
export default function ShortlistTab() {
  const { t } = useI18n();
  return (
    <Card>
      <CardContent sx={{ textAlign: 'center', py: 8 }}>
        <Typography variant="body1" color="text.secondary" sx={{ mb: 2 }}>{t("Xem tất cả shortlist đã chia sẻ, trạng thái phản hồi của Hiring Manager tại trang Shortlist.")}</Typography>
        <Button component={Link} href="/shortlist" variant="contained" color="secondary">{t("Đi đến trang Shortlist")}</Button>
      </CardContent>
    </Card>
  );
}
