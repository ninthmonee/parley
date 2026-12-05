import { useCallback, useSyncExternalStore } from 'react';
import { Toaster as Sonner, toast as sonner } from 'sonner';

const PHONE = '(max-width: 760px)';
const subscribePhone = callback => {
  const query = window.matchMedia(PHONE);
  query.addEventListener?.('change', callback);
  return () => query.removeEventListener?.('change', callback);
};
const isPhone = () => window.matchMedia(PHONE).matches;

/* Stackable toasts (Sonner). Keeps the old call shape: toast(message, { tone, action: { label, onClick }, duration }). */
export function toast(message, opts = {}) {
  const o = {
    duration: opts.duration || (opts.action ? 6000 : 3600),
    action: opts.action ? { label: opts.action.label, onClick: () => opts.action.onClick() } : undefined,
  };
  return opts.tone === 'warn' ? sonner.warning(message, o) : opts.tone === 'ok' ? sonner.success(message, o) : sonner(message, o);
}
export const useToast = () => useCallback(toast, []);

export function Toaster() {
  const phone = useSyncExternalStore(subscribePhone, isPhone, () => false);
  const offset = phone ? { top: 'calc(env(safe-area-inset-top, 0px) + 12px)' } : 24;
  return (
    <Sonner position={phone ? 'top-center' : 'bottom-center'} offset={offset} mobileOffset={phone ? offset : undefined} gap={8} visibleToasts={4} closeButton
      toastOptions={{ unstyled: true, classNames: { toast: 'toast', title: 'toast-title', actionButton: 'toast-action', closeButton: 'toast-close', warning: 'warn', success: 'ok' } }} />
  );
}
