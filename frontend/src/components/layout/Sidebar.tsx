'use client';

import { useI18n } from '@/i18n/I18nProvider';

import * as React from 'react';
import { Box, Divider, Drawer, IconButton, List, ListItem, ListItemButton, ListItemIcon, ListItemText, Tooltip, Typography } from '@mui/material';
import LibraryBooksIcon from '@mui/icons-material/LibraryBooks';
import WorkIcon from '@mui/icons-material/Work';
import PeopleIcon from '@mui/icons-material/People';
import BarChartIcon from '@mui/icons-material/BarChart';
import SettingsIcon from '@mui/icons-material/Settings';
import ManageAccountsIcon from '@mui/icons-material/ManageAccounts';
import DeleteSweepIcon from '@mui/icons-material/DeleteSweep';
import ApartmentIcon from '@mui/icons-material/Apartment';
import EventIcon from '@mui/icons-material/Event';
import CategoryIcon from '@mui/icons-material/Category';
import ChevronLeftIcon from '@mui/icons-material/ChevronLeft';
import ChevronRightIcon from '@mui/icons-material/ChevronRight';
import { usePathname } from 'next/navigation';
import Link from 'next/link';

const DRAWER_WIDTH = 260;
/** Bề rộng khi thu gọn: đủ cho icon 24px + padding hai bên, không đủ cho chữ. */
const DRAWER_WIDTH_COLLAPSED = 72;
/** Khoá localStorage nhớ trạng thái thu gọn giữa các lần tải trang. */
const SIDEBAR_COLLAPSED_KEY = 'hra_sidebar_collapsed';
const menuGroups = [
  {
    label: 'Công việc tuyển dụng',
    items: [
      { text: 'Tổng quan công việc', icon: <BarChartIcon />, href: '/dashboard' },
      { text: 'Vị trí tuyển dụng', icon: <WorkIcon />, href: '/positions' },
      { text: 'Gmail thử nghiệm', icon: <PeopleIcon />, href: '/gmail-test', hrOnly: true },
      { text: 'Talent Pool', icon: <PeopleIcon />, href: '/talent-pool', hrOnly: true },
      { text: 'Thư viện rubric', icon: <LibraryBooksIcon />, href: '/rubrics', hrOnly: true },
      { text: 'Shortlist & phản hồi', icon: <PeopleIcon />, href: '/shortlist' },
      { text: 'Lịch phỏng vấn', icon: <EventIcon />, href: '/interviews' },
      { text: 'Dữ liệu & lưu trữ', icon: <DeleteSweepIcon />, href: '/data-retention', hrOnly: true },
    ],
  },
  {
    label: 'Hệ thống',
    adminOnly: true,
    items: [
      { text: 'Quản trị hệ thống', icon: <SettingsIcon />, href: '/admin' },
      { text: 'Quản lý tài khoản', icon: <ManageAccountsIcon />, href: '/admin/users' },
      { text: 'Quản lý phòng ban', icon: <ApartmentIcon />, href: '/admin/departments' },
      { text: 'Quản lý nhóm vị trí', icon: <CategoryIcon />, href: '/admin/job-families' },
    ],
  },
];

export default function Sidebar({ mobileOpen, onClose, isAdmin, canAccessRubrics, collapsed = false, onToggleCollapse }: {
  mobileOpen: boolean;
  onClose: () => void;
  isAdmin: boolean;
  canAccessRubrics: boolean;
  /** Thu gọn còn rail icon. Chỉ áp cho drawer cố định trên màn rộng. */
  collapsed?: boolean;
  onToggleCollapse?: () => void;
}) {
  const { t } = useI18n();
  const pathname = usePathname();

  // `content` nhận `rail` thay vì đọc biến `collapsed`: drawer mobile luôn hiện
  // đủ chữ (nó che nội dung nên không có lý do tiết kiệm chỗ), chỉ drawer cố
  // định trên màn rộng mới thu gọn. Một biến dùng chung cho hai drawer là cách
  // để menu điện thoại bỗng dưng mất nhãn khi người dùng thu gọn trên desktop.
  const renderContent = (rail: boolean) => (
    <>
      <Box sx={{ p: rail ? 1.5 : 3, pb: rail ? 1 : 2, display: 'flex', flexDirection: 'column', alignItems: 'center' }}>
        {rail ? (
          // Rail: logo chữ không vừa 72px, nhưng bỏ hẳn thì mất nhận diện thương
          // hiệu. Giữ chữ V của logo dưới dạng monogram.
          <Box sx={{ backgroundColor: '#fff', borderRadius: 1.5, width: 40, height: 40, display: 'flex', alignItems: 'center', justifyContent: 'center', mb: 1 }}>
            <Typography sx={{ color: '#0A2B57', fontWeight: 800, fontSize: 20, lineHeight: 1 }}>V</Typography>
          </Box>
        ) : (
          <>
            <Box sx={{ backgroundColor: '#fff', borderRadius: 1.5, px: 2, py: 1.5, mb: 1.5, display: 'flex', justifyContent: 'center' }}>
              <Box component="img" src="/vinuni-logo.png" alt="VinUniversity" sx={{ height: 32, width: 'auto', maxWidth: '100%' }} />
            </Box>
            <Typography variant="overline" sx={{ color: 'rgba(255,255,255,.75)', display: 'block', textAlign: 'center' }}>CV Screening Application</Typography>
          </>
        )}
      </Box>
      <Divider sx={{ borderColor: 'rgba(255,255,255,.12)' }} />
      <List sx={{ pt: rail ? 1 : 2 }} component="nav" aria-label={t("Điều hướng chính")}>
        {menuGroups.filter(group => !group.adminOnly || isAdmin).map(group => (
          <React.Fragment key={group.label}>
            {rail ? (
              // Nhãn nhóm không vừa 72px và cắt thành dấu chấm lửng vô nghĩa.
              // Thay bằng đường kẻ: vẫn giữ nhịp phân nhóm, không giả vờ có chữ.
              <Divider sx={{ borderColor: 'rgba(255,255,255,.12)', my: 1, mx: 2 }} />
            ) : (
              <Typography variant="overline" sx={{ display: 'block', px: 3, pt: 1.5, pb: 0.75, color: 'rgba(255,255,255,.62)', fontSize: 10 }}>
                {t(group.label)}
              </Typography>
            )}
            {group.items.filter(item => !('hrOnly' in item) || !item.hrOnly || canAccessRubrics).map(item => {
              const selected = item.href === '/admin' ? pathname === '/admin' : (pathname === item.href || pathname.startsWith(`${item.href}/`));
              const button = (
                <ListItemButton component={Link} href={item.href} onClick={onClose} selected={selected}
                  aria-current={selected ? 'page' : undefined}
                  aria-label={rail ? t(item.text) : undefined}
                  sx={{ mx: 1, borderRadius: 2, minHeight: 46, transition: 'background-color .18s ease',
                    justifyContent: rail ? 'center' : 'flex-start',
                    '&.Mui-selected': { backgroundColor: '#941616', '&:hover': { backgroundColor: '#7a1212' }, '& .MuiListItemIcon-root': { color: 'white' } },
                    '&:hover': { backgroundColor: 'rgba(255,255,255,.08)' } }}>
                  <ListItemIcon sx={{ color: 'rgba(255,255,255,.75)', minWidth: rail ? 0 : 40, justifyContent: 'center' }}>{item.icon}</ListItemIcon>
                  {!rail && <ListItemText primary={t(item.text)} primaryTypographyProps={{ fontSize: 14, fontWeight: 500 }} />}
                </ListItemButton>
              );
              return (
                <ListItem key={item.href} disablePadding sx={{ mb: 0.5 }}>
                  {/* Tooltip chỉ ở rail: khi có chữ thì nó chỉ lặp lại điều vừa đọc. */}
                  {rail ? (
                    <Tooltip title={t(item.text)} placement="right" arrow>
                      <span style={{ display: 'block', width: '100%' }}>{button}</span>
                    </Tooltip>
                  ) : button}
                </ListItem>
              );
            })}
          </React.Fragment>
        ))}
      </List>
      <Box sx={{ flexGrow: 1 }} />
      {onToggleCollapse && (
        <Box sx={{ px: 1, pb: 1, display: 'flex', justifyContent: 'center' }}>
          <Tooltip title={rail ? t("Mở rộng menu") : t("Thu gọn menu")} placement="right" arrow>
            <IconButton onClick={onToggleCollapse} aria-label={rail ? t("Mở rộng menu") : t("Thu gọn menu")}
              data-testid="sidebar-toggle"
              sx={{ color: 'rgba(255,255,255,.75)', width: '100%', borderRadius: 2, minHeight: 40,
                '&:hover': { backgroundColor: 'rgba(255,255,255,.08)', color: '#fff' } }}>
              {rail ? <ChevronRightIcon /> : <ChevronLeftIcon />}
            </IconButton>
          </Tooltip>
        </Box>
      )}
      {!rail && (
        <Box sx={{ p: 2, textAlign: 'center' }}><Typography variant="caption" sx={{ color: 'rgba(255,255,255,.5)' }}>© {new Date().getFullYear()} VinUniversity<br />{t("Nội bộ sử dụng")}</Typography></Box>
      )}
    </>
  );
  const paperFor = (width: number) => ({ width, boxSizing: 'border-box', borderRight: 'none', backgroundColor: '#0A2B57', color: 'white', overflowX: 'hidden' } as const);
  return (
    <>
      <Drawer variant="temporary" open={mobileOpen} onClose={onClose} ModalProps={{ keepMounted: true }}
        sx={{ display: { xs: 'block', md: 'none' }, '& .MuiDrawer-paper': paperFor(DRAWER_WIDTH) }}>{renderContent(false)}</Drawer>
      <Drawer variant="permanent" open
        sx={{ display: { xs: 'none', md: 'block' }, width: collapsed ? DRAWER_WIDTH_COLLAPSED : DRAWER_WIDTH, flexShrink: 0,
          transition: 'width .2s ease',
          '& .MuiDrawer-paper': { ...paperFor(collapsed ? DRAWER_WIDTH_COLLAPSED : DRAWER_WIDTH), transition: 'width .2s ease' } }}>
        {renderContent(collapsed)}
      </Drawer>
    </>
  );
}

export { DRAWER_WIDTH, DRAWER_WIDTH_COLLAPSED, SIDEBAR_COLLAPSED_KEY };
