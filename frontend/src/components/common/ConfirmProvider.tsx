'use client';

/**
 * In-app confirmation dialog instead of `window.confirm` (plan 6.4): it follows the theme and the
 * chosen language, and works in embedded browsers that block native dialogs.
 *
 *   const confirm = useConfirm();
 *   if (!(await confirm(t('Hủy bản nháp này?')))) return;
 */
import { createContext, useCallback, useContext, useRef, useState, type ReactNode } from 'react';
import { Button, Dialog, DialogActions, DialogContent, DialogContentText } from '@mui/material';
import { useI18n } from '@/i18n/I18nProvider';

type ConfirmOptions = { confirmLabel?: string; cancelLabel?: string; destructive?: boolean };
type Confirm = (message: string, options?: ConfirmOptions) => Promise<boolean>;
type Pending = { message: string; options: ConfirmOptions };

const ConfirmContext = createContext<Confirm | null>(null);

export function ConfirmProvider({ children }: { children: ReactNode }) {
  const { t } = useI18n();
  const [pending, setPending] = useState<Pending | null>(null);
  const resolver = useRef<((value: boolean) => void) | null>(null);

  const confirm = useCallback<Confirm>((message, options = {}) => {
    resolver.current?.(false); // a newer question replaces one still open
    setPending({ message, options });
    return new Promise<boolean>(resolve => { resolver.current = resolve; });
  }, []);

  const close = (answer: boolean) => {
    resolver.current?.(answer);
    resolver.current = null;
    setPending(null);
  };

  return (
    <ConfirmContext.Provider value={confirm}>
      {children}
      <Dialog open={!!pending} onClose={() => close(false)} maxWidth="xs" fullWidth
        aria-describedby="confirm-dialog-message">
        <DialogContent>
          <DialogContentText id="confirm-dialog-message" sx={{ color: 'text.primary', whiteSpace: 'pre-line' }}>
            {pending?.message}
          </DialogContentText>
        </DialogContent>
        <DialogActions sx={{ px: 3, pb: 2 }}>
          <Button onClick={() => close(false)}>{pending?.options.cancelLabel || t('Hủy')}</Button>
          <Button variant="contained" color={pending?.options.destructive ? 'error' : 'primary'} autoFocus
            onClick={() => close(true)}>
            {pending?.options.confirmLabel || t('Xác nhận')}
          </Button>
        </DialogActions>
      </Dialog>
    </ConfirmContext.Provider>
  );
}

/** Ask the user to confirm; resolves to true only when they choose the confirm button. */
export function useConfirm(): Confirm {
  const confirm = useContext(ConfirmContext);
  if (!confirm) throw new Error('useConfirm must be used inside ConfirmProvider');
  return confirm;
}
