import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { AnimatePresence, motion } from 'motion/react';
import { cn, useMobile } from '../../lib/util.jsx';
import { Sheet } from './dialog.jsx';

/* Panel floating next to an element. Flips above when there's no room; dismisses on outside click / Esc.
   On phones it becomes a bottom sheet instead. */
export function Anchored({ anchor, open, onClose, children, className, title, placement = 'bottom-start' }) {
  const mobile = useMobile();
  const panel = useRef(null);
  const [pos, setPos] = useState(null);

  const place = useCallback(() => {
    if (!anchor || !panel.current) return;
    const a = anchor.getBoundingClientRect(), p = panel.current.getBoundingClientRect();
    const vw = window.innerWidth, vh = window.innerHeight, gap = 8, pad = 12;
    let top = a.bottom + gap, above = false;
    if (top + p.height > vh - pad && a.top - gap - p.height > pad) { top = a.top - gap - p.height; above = true; }
    let left = placement.endsWith('end') ? a.right - p.width : a.left;
    left = Math.max(pad, Math.min(left, vw - p.width - pad));
    setPos({ top, left, above });
  }, [anchor, placement]);

  useLayoutEffect(() => { if (open && !mobile) place(); }, [open, mobile, place]);
  useEffect(() => {
    if (!open || mobile) return;
    const onDown = e => { if (!panel.current?.contains(e.target) && !anchor?.contains(e.target)) onClose(); };
    const onKey = e => { if (e.key === 'Escape') onClose(); };
    const ro = new ResizeObserver(place);
    panel.current && ro.observe(panel.current);
    window.addEventListener('pointerdown', onDown, true);
    window.addEventListener('keydown', onKey);
    window.addEventListener('resize', place);
    window.addEventListener('scroll', place, true);
    return () => {
      ro.disconnect();
      window.removeEventListener('pointerdown', onDown, true);
      window.removeEventListener('keydown', onKey);
      window.removeEventListener('resize', place);
      window.removeEventListener('scroll', place, true);
    };
  }, [open, mobile, anchor, onClose, place]);

  if (mobile) return <Sheet open={open} onClose={onClose} title={title}>{children}</Sheet>;
  return createPortal(
    <AnimatePresence>
      {open && (
        <motion.div ref={panel} role="dialog" aria-label={title} className={cn('popover', className)}
          style={{ position: 'fixed', top: pos?.top ?? -9999, left: pos?.left ?? -9999 }}
          initial={{ opacity: 0, y: pos?.above ? 6 : -6, scale: 0.98 }} animate={{ opacity: 1, y: 0, scale: 1 }}
          exit={{ opacity: 0, scale: 0.98, transition: { duration: 0.12 } }}
          transition={{ type: 'spring', stiffness: 500, damping: 34 }}>
          {children}
        </motion.div>
      )}
    </AnimatePresence>,
    document.body,
  );
}

/* Trigger + Anchored panel. `trigger` receives props to spread on a button. */
export function Popover({ trigger, children, title, className, placement }) {
  const [el, setEl] = useState(null);
  const [open, setOpen] = useState(false);
  const close = useCallback(() => setOpen(false), []);
  return (
    <>
      {trigger({ ref: setEl, onClick: e => { e.stopPropagation(); setOpen(o => !o); }, 'aria-expanded': open })}
      <Anchored anchor={el} open={open} onClose={close} title={title} className={className} placement={placement}>
        {typeof children === 'function' ? children({ close }) : children}
      </Anchored>
    </>
  );
}
