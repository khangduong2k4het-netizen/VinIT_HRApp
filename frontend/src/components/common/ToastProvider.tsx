'use client';

import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from 'react';
import { Alert, Box, IconButton, Portal, Stack } from '@mui/material';
import CloseIcon from '@mui/icons-material/Close';
import { useI18n } from '@/i18n/I18nProvider';

type ToastKind = 'success' | 'info' | 'warning';
type Toast = { id: number; message: string; kind: ToastKind };
type Notify = (message: string, kind?: ToastKind) => void;
const ToastContext = createContext<Notify | null>(null);

function ToastItem({ item, dismiss }: { item: Toast; dismiss: (id: number) => void }) {
  const { t } = useI18n();
  const [hovered, setHovered] = useState(false);
  const [focused, setFocused] = useState(false);
  const [windowActive, setWindowActive] = useState(true);
  const remaining = useRef(item.kind === 'info' ? 6000 : 4000);

  useEffect(() => {
    const blur = () => setWindowActive(false);
    const focus = () => setWindowActive(true);
    window.addEventListener('blur', blur);
    window.addEventListener('focus', focus);
    return () => {
      window.removeEventListener('blur', blur);
      window.removeEventListener('focus', focus);
    };
  }, []);

  useEffect(() => {
    // Giữ thông báo khi người dùng đang đọc hoặc tương tác với nó.
    if (hovered || focused || !windowActive || item.kind === 'warning') return;
    const started = Date.now();
    const timer = window.setTimeout(() => dismiss(item.id), remaining.current);
    return () => {
      window.clearTimeout(timer);
      remaining.current = Math.max(0, remaining.current - (Date.now() - started));
    };
  }, [dismiss, focused, hovered, item.id, item.kind, windowActive]);

  return <Alert
    severity={item.kind}
    role="status"
    onMouseEnter={() => setHovered(true)}
    onMouseLeave={() => setHovered(false)}
    onFocusCapture={() => setFocused(true)}
    onBlurCapture={event => {
      if (!event.currentTarget.contains(event.relatedTarget as Node | null)) setFocused(false);
    }}
    action={<IconButton size="small" color="inherit" aria-label={t('Đóng')} onClick={() => dismiss(item.id)}>
      <CloseIcon fontSize="small" />
    </IconButton>}
    sx={{
      pointerEvents: 'auto', alignItems: 'flex-start', borderRadius: '12px',
      boxShadow: '0 6px 24px rgba(15, 23, 42, 0.12)',
      '& .MuiAlert-message': { minWidth: 0, overflowWrap: 'anywhere', lineHeight: 1.6 },
      '& .MuiAlert-action': { pl: 1 },
    }}
  >{t(item.message)}</Alert>;
}

export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<Toast[]>([]);
  const nextId = useRef(0);
  const notify = useCallback<Notify>((message, kind = 'success') => {
    if (!message.trim()) return;
    const id = ++nextId.current;
    // Gộp thông báo giống nhau; giữ tối đa ba thông báo để không che màn hình.
    setItems(previous => [
      ...previous.filter(item => item.message !== message || item.kind !== kind),
      { id, message, kind },
    ].slice(-3));
  }, []);
  const dismiss = useCallback((id: number) => setItems(previous => previous.filter(item => item.id !== id)), []);

  return <ToastContext.Provider value={notify}>
    {children}
    <Portal>
      <Box sx={{ position: 'fixed', top: { xs: 76, sm: 88 }, right: { xs: 16, sm: 24 },
        left: { xs: 16, sm: 'auto' }, width: { sm: 380 }, maxWidth: 'calc(100vw - 32px)',
        zIndex: theme => theme.zIndex.snackbar, pointerEvents: 'none' }}>
        <Stack spacing={1.25} data-testid="toast-stack">
          {items.map(item => <ToastItem key={item.id} item={item} dismiss={dismiss} />)}
        </Stack>
      </Box>
    </Portal>
  </ToastContext.Provider>;
}

export function useToast() {
  const notify = useContext(ToastContext);
  if (!notify) throw new Error('useToast cần nằm trong ToastProvider');
  return notify;
}
