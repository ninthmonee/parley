import { useSyncExternalStore } from 'react';

export const cx = (...a) => a.filter(Boolean).join(' ');
export const cn = cx;

/* Reactively matches a CSS media query. */
export function useMedia(query) {
  return useSyncExternalStore(
    cb => { const m = window.matchMedia(query); m.addEventListener('change', cb); return () => m.removeEventListener('change', cb); },
    () => window.matchMedia(query).matches,
    () => false,
  );
}

export const useMobile = () => useMedia('(max-width: 760px)');
export const useReducedMotion = () => useMedia('(prefers-reduced-motion: reduce)');

/* A stable warm hue per character name, for avatars. */
export function nameHue(name = '') {
  let h = 0;
  for (const ch of String(name)) h = (h * 31 + ch.codePointAt(0)) % 360;
  return h;
}

export const initials = (name = '') => String(name).trim().split(/\s+/).map(w => w[0]).join('').slice(0, 2).toUpperCase() || '?';
