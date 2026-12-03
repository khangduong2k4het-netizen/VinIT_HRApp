'use client';

import * as React from 'react';
import Link from 'next/link';
import { Accordion, AccordionDetails, AccordionSummary, Box, Card, CardContent, Container, Divider, Grid, Stack, Typography } from '@mui/material';
import ExpandMoreIcon from '@mui/icons-material/ExpandMore';
import HubOutlinedIcon from '@mui/icons-material/HubOutlined';
import RouteOutlinedIcon from '@mui/icons-material/RouteOutlined';
import PublicOutlinedIcon from '@mui/icons-material/PublicOutlined';
import WorkOutlineIcon from '@mui/icons-material/WorkOutline';
import LocationOnOutlinedIcon from '@mui/icons-material/LocationOnOutlined';
import BusinessOutlinedIcon from '@mui/icons-material/BusinessOutlined';
import EventOutlinedIcon from '@mui/icons-material/EventOutlined';
import PeopleOutlineIcon from '@mui/icons-material/PeopleOutline';
import TrendingUpIcon from '@mui/icons-material/TrendingUp';
import LockOutlinedIcon from '@mui/icons-material/LockOutlined';
import BoltOutlinedIcon from '@mui/icons-material/BoltOutlined';
import PersonOffOutlinedIcon from '@mui/icons-material/PersonOffOutlined';
import { useI18n } from '@/i18n/I18nProvider';
import { formatPostedDate, type PublicPosition } from '@/lib/publicApply';

const NAVY = '#0A2B57';

export function CommitmentBadges() {
  const { t } = useI18n();
  const items = [
    { icon: <PersonOffOutlinedIcon sx={{ fontSize: 16 }} />, label: t('Nộp không cần tài khoản') },
    { icon: <BoltOutlinedIcon sx={{ fontSize: 16 }} />, label: t('Nộp trong 30 giây') },
    { icon: <LockOutlinedIcon sx={{ fontSize: 16 }} />, label: t('Bảo mật hồ sơ') },
  ];
  return (
    <Stack direction="row" spacing={1.5} flexWrap="wrap" useFlexGap sx={{ mb: 2 }}>
      {items.map(item => (
        <Stack key={item.label} direction="row" spacing={0.5} alignItems="center" sx={{ color: '#067647', fontSize: 12.5, fontWeight: 600 }}>
          {item.icon}<span>{item.label}</span>
        </Stack>
      ))}
    </Stack>
  );
}

/** Six-cell summary at the top of a job detail page. Cells with no data are left out. */
export function JobSnapshot({ position }: { position: PublicPosition }) {
  const { t } = useI18n();
  const cells = [
    { icon: <BusinessOutlinedIcon />, label: t('Đơn vị'), value: position.unit },
    { icon: <LocationOnOutlinedIcon />, label: t('Địa điểm'), value: position.location },
    { icon: <TrendingUpIcon />, label: t('Cấp bậc'), value: position.level },
    { icon: <WorkOutlineIcon />, label: t('Hình thức làm việc'), value: [position.employment_type, position.work_mode].filter(Boolean).join(' · ') },
    { icon: <PeopleOutlineIcon />, label: t('Số lượng cần tuyển'), value: position.headcount ? String(position.headcount) : '' },
    { icon: <EventOutlinedIcon />, label: t('Ngày đăng'), value: formatPostedDate(position.opened_at) },
  ].filter(c => c.value);
  if (!cells.length) return null;
  return (
    <Grid container spacing={1.5} sx={{ mt: 2 }} data-testid="job-snapshot">
      {cells.map(cell => (
        <Grid item xs={6} md={4} key={cell.label}>
          <Stack direction="row" spacing={1.25} alignItems="flex-start" sx={{ p: 1.5, borderRadius: '10px', bgcolor: '#F8FAFC', border: '1px solid #E5EAF0', height: '100%' }}>
            <Box sx={{ color: NAVY, display: 'flex', mt: 0.25, '& svg': { fontSize: 20 } }}>{cell.icon}</Box>
            <Box sx={{ minWidth: 0 }}>
              <Typography variant="caption" color="text.secondary" display="block">{cell.label}</Typography>
              <Typography variant="body2" sx={{ fontWeight: 600, color: '#0F172A', wordBreak: 'break-word' }}>{cell.value}</Typography>
            </Box>
          </Stack>
        </Grid>
      ))}
    </Grid>
  );
}

export function NextStepsTimeline() {
  const { t } = useI18n();
  const steps = [
    { title: t('Hồ sơ đã được ghi nhận'), body: t('Hệ thống đã nhận CV của bạn.') },
    { title: t('Bộ phận Nhân sự xem xét'), body: t('Thường trong vòng vài ngày làm việc.') },
    { title: t('Liên hệ nếu phù hợp'), body: t('Bạn sẽ được liên hệ qua thông tin trong CV để hẹn phỏng vấn.') },
  ];
  return (
    <Box>
      <Typography variant="body2" sx={{ fontWeight: 700, color: '#0F172A', mb: 1.25 }}>{t('Điều gì sẽ xảy ra tiếp theo?')}</Typography>
      <Stack spacing={1.5}>
        {steps.map((step, i) => (
          <Stack key={step.title} direction="row" spacing={1.5} alignItems="flex-start">
            <Box sx={{ width: 24, height: 24, borderRadius: '50%', bgcolor: i === 0 ? '#067647' : '#E2E8F0', color: i === 0 ? '#fff' : '#475569', fontSize: 12, fontWeight: 700, display: 'flex', alignItems: 'center', justifyContent: 'center', flexShrink: 0 }}>{i + 1}</Box>
            <Box>
              <Typography variant="body2" sx={{ fontWeight: 600, color: '#0F172A' }}>{step.title}</Typography>
              <Typography variant="caption" color="text.secondary">{step.body}</Typography>
            </Box>
          </Stack>
        ))}
      </Stack>
    </Box>
  );
}

export function WhyVinUni() {
  const { t } = useI18n();
  const pillars = [
    { icon: <HubOutlinedIcon />, title: t('Làm việc liên đơn vị'), body: t('Phối hợp với các phòng ban và đơn vị khác trong VinUni để vận hành trường.') },
    { icon: <RouteOutlinedIcon />, title: t('Vai trò và quy trình rõ ràng'), body: t('Mô tả công việc, tiêu chí và quy trình tuyển dụng được công bố minh bạch.') },
    { icon: <PublicOutlinedIcon />, title: t('Môi trường quốc tế'), body: t('Làm việc cùng đồng nghiệp và đối tác trong môi trường đa văn hóa.') },
    { icon: <TrendingUpIcon />, title: t('Phát triển chuyên môn'), body: t('Cơ hội học hỏi và phát triển nghề nghiệp trong đơn vị bạn gia nhập.') },
  ];
  return (
    <Box component="section" id="tai-sao" sx={{ py: { xs: 4, md: 6 }, bgcolor: '#FFFFFF', borderTop: '1px solid #E5EAF0', scrollMarginTop: 76 }}>
      <Container maxWidth="lg">
        <Typography component="h2" sx={{ fontSize: { xs: 22, md: 26 }, fontWeight: 700, color: NAVY, mb: 3 }}>{t('Tại sao làm việc tại VinUni?')}</Typography>
        <Grid container spacing={2.5}>
          {pillars.map(p => (
            <Grid item xs={12} sm={6} md={3} key={p.title}>
              <Card variant="outlined" sx={{ height: '100%' }}>
                <CardContent>
                  <Box sx={{ color: '#C72127', mb: 1, '& svg': { fontSize: 28 } }}>{p.icon}</Box>
                  <Typography variant="h3" sx={{ color: '#0F172A', mb: 0.5 }}>{p.title}</Typography>
                  <Typography variant="body2" color="text.secondary">{p.body}</Typography>
                </CardContent>
              </Card>
            </Grid>
          ))}
        </Grid>
      </Container>
    </Box>
  );
}

export function HiringProcess() {
  const { t } = useI18n();
  const steps = [
    { n: '01', title: t('Nộp CV'), body: t('Chọn vị trí và tải CV lên; tài khoản không bắt buộc.') },
    { n: '02', title: t('Sàng lọc'), body: t('Bộ phận Nhân sự xem xét hồ sơ phù hợp với yêu cầu.') },
    { n: '03', title: t('Phỏng vấn'), body: t('Ứng viên phù hợp được mời phỏng vấn với đơn vị.') },
    { n: '04', title: t('Gia nhập'), body: t('Nhận thư mời và bắt đầu hành trình tại VinUniversity.') },
  ];
  return (
    <Box component="section" id="quy-trinh" sx={{ py: { xs: 4, md: 6 }, bgcolor: '#F6F8FB', scrollMarginTop: 76 }}>
      <Container maxWidth="lg">
        <Typography component="h2" sx={{ fontSize: { xs: 22, md: 26 }, fontWeight: 700, color: NAVY, mb: 3 }}>{t('Quy trình tuyển dụng')}</Typography>
        <Grid container spacing={2.5}>
          {steps.map(s => (
            <Grid item xs={12} sm={6} md={3} key={s.n}>
              <Box sx={{ borderTop: '3px solid #C72127', pt: 1.5 }}>
                <Typography sx={{ fontSize: 28, fontWeight: 800, color: '#CBD5E1' }}>{s.n}</Typography>
                <Typography variant="h3" sx={{ color: '#0F172A', mb: 0.5 }}>{s.title}</Typography>
                <Typography variant="body2" color="text.secondary">{s.body}</Typography>
              </Box>
            </Grid>
          ))}
        </Grid>
      </Container>
    </Box>
  );
}

export function ApplyFaq() {
  const { t } = useI18n();
  const items = [
    { q: t('Tôi có cần tạo tài khoản để nộp CV không?'), a: t('Không. Bạn có thể nộp ẩn danh; đăng nhập bằng Google chỉ để lưu thông tin và theo dõi hồ sơ đã nộp.') },
    { q: t('CV của tôi được dùng như thế nào?'), a: t('Chỉ bộ phận Nhân sự và đơn vị tuyển dụng được xem. Hồ sơ có thể được hỗ trợ đánh giá bằng AI theo nội dung bạn đã đồng ý.') },
    { q: t('Tôi có thể rút lại đồng ý không?'), a: t('Có. Dùng mã nhận được sau khi nộp tại trang rút lại đồng ý Talent Pool.') },
    { q: t('Bao lâu thì tôi nhận được phản hồi?'), a: t('Bộ phận Nhân sự sẽ liên hệ nếu hồ sơ phù hợp; thời gian có thể khác nhau tùy vị trí.') },
  ];
  return (
    <Box component="section" id="cau-hoi" sx={{ py: { xs: 4, md: 6 }, bgcolor: '#FFFFFF', borderTop: '1px solid #E5EAF0', scrollMarginTop: 76 }}>
      <Container maxWidth="lg">
        <Typography component="h2" sx={{ fontSize: { xs: 22, md: 26 }, fontWeight: 700, color: NAVY, mb: 2.5 }}>{t('Câu hỏi thường gặp')}</Typography>
        <Stack spacing={1.25}>
          {items.map(item => (
            <Accordion
              key={item.q}
              disableGutters
              elevation={0}
              sx={{
                border: '1px solid #E5EAF0',
                borderRadius: '10px !important',
                bgcolor: '#F8FAFC',
                '&:before': { display: 'none' },
              }}
            >
              <AccordionSummary
                expandIcon={<ExpandMoreIcon sx={{ color: NAVY }} />}
                sx={{
                  px: 2,
                  py: 0.25,
                  borderRadius: '10px',
                  '&.Mui-focusVisible': { outline: `2px solid ${NAVY}`, outlineOffset: -2 },
                }}
              >
                <Typography sx={{ fontWeight: 600, color: '#0F172A', fontSize: 14.5 }}>{item.q}</Typography>
              </AccordionSummary>
              <AccordionDetails sx={{ px: 2, pt: 0, pb: 1.75 }}>
                <Typography variant="body2" color="text.secondary">{item.a}</Typography>
              </AccordionDetails>
            </Accordion>
          ))}
        </Stack>
      </Container>
    </Box>
  );
}

/**
 * HR contact details. Leave unset until NEXT_PUBLIC_HR_CONTACT_* environment variables are configured
 * so no placeholder contact info is exposed on the public careers footer.
 */
export const HR_CONTACT = {
  email: (process.env.NEXT_PUBLIC_HR_CONTACT_EMAIL || '').trim(),
  phone: (process.env.NEXT_PUBLIC_HR_CONTACT_PHONE || '').trim(),
  address: (process.env.NEXT_PUBLIC_HR_CONTACT_ADDRESS || '').trim(),
  privacyUrl: /^https?:\/\//i.test((process.env.NEXT_PUBLIC_PRIVACY_URL || '').trim()) ? (process.env.NEXT_PUBLIC_PRIVACY_URL || '').trim() : '',
};
export const HAS_HR_CONTACT = Boolean(HR_CONTACT.email || HR_CONTACT.phone || HR_CONTACT.address);

export function ApplyFooter({ accountsOn = false }: { accountsOn?: boolean }) {
  const { t } = useI18n();
  const linkSx = { fontSize: 13.5, color: 'rgba(255,255,255,0.85)', textDecoration: 'none', lineHeight: 2 } as const;
  const headSx = { fontSize: 13, fontWeight: 700, letterSpacing: '0.04em', textTransform: 'uppercase', color: '#fff', mb: 1 } as const;
  const contactRows = [
    HR_CONTACT.email && { label: t('Email'), value: HR_CONTACT.email, href: `mailto:${HR_CONTACT.email}` },
    HR_CONTACT.phone && { label: t('Điện thoại'), value: HR_CONTACT.phone, href: `tel:${HR_CONTACT.phone.replace(/[^+\d]/g, '')}` },
    HR_CONTACT.address && { label: t('Địa chỉ'), value: HR_CONTACT.address, href: '' },
  ].filter(Boolean) as { label: string; value: string; href: string }[];
  return (
    <Box component="footer" id="lien-he" sx={{ bgcolor: NAVY, color: '#fff', pt: { xs: 4, md: 5 }, pb: 2.5, mt: 'auto', scrollMarginTop: 76 }}>
      <Container maxWidth="lg">
        <Grid container spacing={{ xs: 3, md: 4 }}>
          <Grid item xs={12} md={5}>
            <Typography sx={{ fontSize: 18, fontWeight: 700 }}>VinUniversity Careers</Typography>
            <Typography sx={{ color: 'rgba(255,255,255,0.78)', fontSize: 13.5, mt: 1, maxWidth: 380 }}>
              {t('Cổng tuyển dụng của VinUniversity: tìm vị trí tại các phòng ban, đơn vị và nộp hồ sơ trực tuyến.')}
            </Typography>
          </Grid>
          <Grid item xs={12} sm={6} md={HAS_HR_CONTACT ? 3 : 7}>
            <Typography component="h2" sx={headSx}>{t('Liên kết hữu ích')}</Typography>
            <Stack>
              <a href="https://vinuni.edu.vn" target="_blank" rel="noopener noreferrer" style={linkSx}>{t('Website VinUniversity')} (vinuni.edu.vn)</a>
              <Link href="/apply" style={linkSx}>{t('Vị trí đang tuyển')}</Link>
              {accountsOn && <Link href="/apply/account" style={linkSx}>{t('Tài khoản ứng viên')}</Link>}
              <Link href="/apply/withdraw" style={linkSx}>{t('Rút lại đồng ý Talent Pool')}</Link>
              {HR_CONTACT.privacyUrl && (
                <a href={HR_CONTACT.privacyUrl} target="_blank" rel="noopener noreferrer" style={linkSx}>{t('Chính sách quyền riêng tư')}</a>
              )}
            </Stack>
          </Grid>
          {HAS_HR_CONTACT && (
            <Grid item xs={12} sm={6} md={4}>
              <Typography component="h2" sx={headSx}>{t('Liên hệ tuyển dụng')}</Typography>
              <Stack spacing={0.5}>
                {contactRows.map(r => (
                  <Typography key={r.label} sx={{ fontSize: 13.5, color: 'rgba(255,255,255,0.85)' }}>
                    <span style={{ color: 'rgba(255,255,255,0.6)' }}>{r.label}: </span>
                    {r.href ? <a href={r.href} style={{ color: '#fff', textDecoration: 'none', fontWeight: 600 }}>{r.value}</a> : r.value}
                  </Typography>
                ))}
              </Stack>
            </Grid>
          )}
        </Grid>
        <Divider sx={{ my: 2.5, borderColor: 'rgba(255,255,255,0.18)' }} />
        <Typography variant="caption" sx={{ color: 'rgba(255,255,255,0.7)' }}>© {new Date().getFullYear()} VinUniversity Careers</Typography>
      </Container>
    </Box>
  );
}
