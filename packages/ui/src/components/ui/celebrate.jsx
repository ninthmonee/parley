import { useEffect, useMemo, useSyncExternalStore } from 'react';
import { createPortal } from 'react-dom';
import { AnimatePresence, motion } from 'motion/react';

/* celebrate({ title, sub, kind }) from anywhere: a confetti burst with a short headline. */
let current = null;
const subs = new Set();
const set = v => { current = v; subs.forEach(f => f()); };
export function celebrate(opts = {}) {
  if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) { set({ ...opts, id: Date.now(), still: true }); return; }
  set({ ...opts, id: Date.now() });
}

const COLORS = ['var(--accent)', 'var(--gold)', 'var(--right)', 'var(--life)', 'var(--wrong)'];

function Burst({ seed }) {
  const bits = useMemo(() => Array.from({ length: 46 }, (_, i) => {
    const a = (Math.PI * 2 * i) / 46 + Math.random() * 0.4;
    const d = 140 + Math.random() * 260;
    return {
      x: Math.cos(a) * d, y: Math.sin(a) * d * 0.75 - 80, r: Math.random() * 720 - 360,
      c: COLORS[i % COLORS.length], w: 5 + Math.random() * 7, h: Math.random() > 0.5 ? 12 : 6, delay: Math.random() * 0.08,
    };
  }), [seed]);
  return (
    <div className="burst" aria-hidden="true">
      {bits.map((b, i) => (
        <motion.i key={i} style={{ background: b.c, width: b.w, height: b.h }}
          initial={{ x: 0, y: 0, opacity: 1, rotate: 0, scale: 0.4 }}
          animate={{ x: b.x, y: [0, b.y, b.y + 320], opacity: [1, 1, 0], rotate: b.r, scale: 1 }}
          transition={{ duration: 1.8, delay: b.delay, ease: [0.16, 0.8, 0.3, 1], times: [0, 0.45, 1] }} />
      ))}
    </div>
  );
}

export function CelebrationHost() {
  const c = useSyncExternalStore(cb => { subs.add(cb); return () => subs.delete(cb); }, () => current);
  useEffect(() => {
    if (!c) return;
    const t = setTimeout(() => set(null), c.duration || 2600);
    return () => clearTimeout(t);
  }, [c]);
  return createPortal(
    <AnimatePresence>
      {c && (
        <motion.div key={c.id} className="celebrate" onClick={() => set(null)}
          initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0, transition: { duration: 0.4 } }}>
          {!c.still && <Burst seed={c.id} />}
          <motion.div className="celebrate-card" role="status"
            initial={{ scale: 0.6, y: 20, opacity: 0 }} animate={{ scale: 1, y: 0, opacity: 1 }}
            transition={{ type: 'spring', stiffness: 380, damping: 18 }}>
            {c.kicker && <p className="eyebrow">{c.kicker}</p>}
            <h2>{c.title}</h2>
            {c.sub && <p>{c.sub}</p>}
          </motion.div>
        </motion.div>
      )}
    </AnimatePresence>,
    document.body,
  );
}
