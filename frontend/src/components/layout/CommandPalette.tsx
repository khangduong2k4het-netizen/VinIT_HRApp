'use client';

import * as React from 'react';
import { useEffect, useMemo, useRef, useState } from 'react';
import { useRouter } from 'next/navigation';
import {
  Alert,
  Box,
  Button,
  Chip,
  Dialog,
  InputAdornment,
  InputBase,
  List,
  ListItemButton,
  ListItemIcon,
  ListItemText,
  Typography,
} from '@mui/material';
import SearchIcon from '@mui/icons-material/Search';
import WorkOutlineIcon from '@mui/icons-material/WorkOutline';
import KeyboardReturnIcon from '@mui/icons-material/KeyboardReturn';
import { useI18n } from '@/i18n/I18nProvider';
import { positionsApi } from '@/lib/api';
import { menuGroups } from './Sidebar';
import type { Position } from '@/types';

/** Normalize Vietnamese diacritics so "tuyen dung" matches "tuyển dụng". */
export function foldVietnameseText(value: string): string {
  return value
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')
    .replace(/đ/g, 'd')
    .replace(/Đ/g, 'D')
    .toLowerCase();
}

interface CommandPaletteProps {
  open: boolean;
  onClose: () => void;
  isAdmin: boolean;
  isHr: boolean;
  isLead: boolean;
}

interface CommandItem {
  id: string;
  label: string;
  sublabel?: string;
  href: string;
  group: string;
  icon: React.ReactNode;
  keywords: string;
}

export default function CommandPalette({ open, onClose, isAdmin, isHr, isLead }: CommandPaletteProps) {
  const { t } = useI18n();
  const router = useRouter();
  const [query, setQuery] = useState('');
  const [activeIndex, setActiveIndex] = useState(0);
  const [positions, setPositions] = useState<Position[] | null>(null);
  const [fetchError, setFetchError] = useState(false);
  const fetchedRef = useRef(false);

  const loadPositions = React.useCallback(() => {
    fetchedRef.current = true;
    setFetchError(false);
    positionsApi.listAll()
      .then(list => setPositions(Array.isArray(list) ? list : []))
      .catch(() => {
        fetchedRef.current = false;
        setFetchError(true);
        setPositions(prev => prev ?? []);
      });
  }, []);

  useEffect(() => {
    if (!open) {
      setQuery('');
      setActiveIndex(0);
      return;
    }
    if (fetchedRef.current) return;
    loadPositions();
  }, [open, loadPositions]);

  const items = useMemo<CommandItem[]>(() => {
    const navItems: CommandItem[] = [];
    for (const group of menuGroups) {
      if ((group.adminOnly && !isAdmin) || (group.hrGroupOnly && !isHr && !isLead)) continue;
      for (const item of group.items) {
        if (('hrOnly' in item && item.hrOnly && !isHr) || ('leadOnly' in item && item.leadOnly && !isLead)) continue;
        const translated = t(item.text);
        navItems.push({
          id: `nav-${item.href}`,
          label: translated,
          sublabel: t(group.label),
          href: item.href,
          group: t('Điều hướng nhanh'),
          icon: item.icon,
          keywords: foldVietnameseText(`${item.text} ${translated} ${item.href} ${group.label} ${t(group.label)}`),
        });
      }
    }

    const posItems: CommandItem[] = (positions || []).map(p => ({
      id: `pos-${p.position_id}`,
      label: p.title,
      sublabel: [p.position_code, p.department_name || p.org_unit].filter(Boolean).join(' · '),
      href: `/positions/${p.position_id}`,
      group: t('Vị trí tuyển dụng'),
      icon: <WorkOutlineIcon fontSize="small" />,
      keywords: foldVietnameseText(`${p.position_code} ${p.title} ${p.department_name || ''} ${p.org_unit || ''}`),
    }));

    const q = foldVietnameseText(query.trim());
    const combined = [...navItems, ...posItems];
    if (!q) return [...navItems, ...posItems.slice(0, 6)];
    return combined.filter(item => item.keywords.includes(q)).slice(0, 14);
  }, [isAdmin, isHr, isLead, positions, query, t]);

  useEffect(() => {
    setActiveIndex(0);
  }, [query, open]);

  const navigate = (href: string) => {
    onClose();
    router.push(href);
  };

  const handleKeyDown = (e: React.KeyboardEvent) => {
    // Do not intercept Enter/navigation while Vietnamese IME (Telex/VNI) is composing characters.
    if (e.nativeEvent.isComposing || e.keyCode === 229) return;
    if (!items.length) return;
    if (e.key === 'ArrowDown') {
      e.preventDefault();
      setActiveIndex(i => (i + 1) % items.length);
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      setActiveIndex(i => (i - 1 + items.length) % items.length);
    } else if (e.key === 'Enter') {
      e.preventDefault();
      const target = items[activeIndex] || items[0];
      if (target) navigate(target.href);
    }
  };

  return (
    <Dialog
      open={open}
      onClose={onClose}
      maxWidth="sm"
      fullWidth
      PaperProps={{
        sx: {
          borderRadius: '14px',
          overflow: 'hidden',
          border: '1px solid #E2E8F0',
          boxShadow: '0 20px 50px rgba(10, 43, 87, 0.18)',
          alignSelf: 'flex-start',
          mt: { xs: 4, sm: 10 },
        },
      }}
    >
      <Box sx={{ px: 2, py: 1.25, borderBottom: '1px solid #EEF2F7', display: 'flex', alignItems: 'center', gap: 1 }}>
        <InputAdornment position="start">
          <SearchIcon sx={{ color: '#0A2B57', fontSize: 20 }} />
        </InputAdornment>
        <InputBase
          autoFocus
          fullWidth
          value={query}
          onChange={e => setQuery(e.target.value)}
          onKeyDown={handleKeyDown}
          placeholder={t('Tìm trang, vị trí hoặc mã tuyển dụng...')}
          inputProps={{ 'aria-label': t('Tìm trang, vị trí hoặc mã tuyển dụng...') }}
          sx={{ fontSize: 14.5, py: 0.5 }}
        />
        <Chip size="small" label="ESC" variant="outlined" sx={{ height: 22, fontSize: 10.5, color: '#64748B' }} />
      </Box>

      <List sx={{ maxHeight: 380, overflowY: 'auto', p: 1 }} dense>
        {fetchError && (
          <Alert
            severity="warning"
            sx={{ mb: 1 }}
            action={<Button color="inherit" size="small" onClick={loadPositions}>{t('Thử lại')}</Button>}
          >
            {t('Chưa tải được danh sách vị trí; vẫn có thể nhảy nhanh tới các trang.')}
          </Alert>
        )}
        {items.length === 0 ? (
          <Box sx={{ py: 4, textAlign: 'center' }}>
            <Typography variant="body2" color="text.secondary">
              {t('Không tìm thấy kết quả phù hợp.')}
            </Typography>
          </Box>
        ) : (
          items.map((item, idx) => {
            const active = idx === activeIndex;
            return (
              <ListItemButton
                key={item.id}
                selected={active}
                onMouseEnter={() => setActiveIndex(idx)}
                onClick={() => navigate(item.href)}
                sx={{
                  borderRadius: '8px',
                  mb: 0.25,
                  '&.Mui-selected': { bgcolor: '#EEF4FC', color: '#0A2B57' },
                }}
              >
                <ListItemIcon sx={{ minWidth: 34, color: active ? '#0A2B57' : '#64748B' }}>
                  {item.icon}
                </ListItemIcon>
                <ListItemText
                  primary={item.label}
                  secondary={item.sublabel}
                  primaryTypographyProps={{ fontSize: 13.5, fontWeight: active ? 600 : 500, noWrap: true }}
                  secondaryTypographyProps={{ fontSize: 11.5, noWrap: true }}
                />
                {active && <KeyboardReturnIcon sx={{ fontSize: 16, color: '#64748B', ml: 1 }} />}
              </ListItemButton>
            );
          })
        )}
      </List>
    </Dialog>
  );
}
