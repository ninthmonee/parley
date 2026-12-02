import { useCallback } from 'react';
import { Toaster as Sonner, toast as sonner } from 'sonner';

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
  return (
    <Sonner position="bottom-center" offset={24} gap={8} visibleToasts={4} closeButton
      toastOptions={{ unstyled: true, classNames: { toast: 'toast', title: 'toast-title', actionButton: 'toast-action', closeButton: 'toast-close', warning: 'warn', success: 'ok' } }} />
  );
}
