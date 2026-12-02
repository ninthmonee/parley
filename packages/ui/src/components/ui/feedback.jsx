import { useEffect, useRef, useState } from 'react';
import { motion } from 'motion/react';
import { LuCheck } from 'react-icons/lu';
import { cn } from '../../lib.js';

export function Spinner({ className }) { return <span className={cn('spinner', className)} aria-hidden="true" />; }

export function LoadingPanel({ label = '加载中…', className, minHeight }) {
  return (
    <div className={cn('loading-panel', className)} role="status" aria-live="polite"
      style={minHeight ? { minHeight } : undefined}>
      <Spinner />
      <span>{label}</span>
    </div>
  );
}

export const Tag = ({ tone, children, className, ...rest }) => <span className={cn('tag', tone, className)} {...rest}>{children}</span>;
export const Kbd = ({ children }) => <kbd className="kbd">{children}</kbd>;
export const CatTag = ({ c }) => <Tag tone={c}>{c === 'work' ? '工作' : '生活'}</Tag>;

export function Skeleton({ lines = 3, className }) {
  return <div className={cn('skeleton', className)} aria-hidden="true">{Array.from({ length: lines }, (_, i) => <i key={i} style={{ width: `${90 - (i % 3) * 18}%` }} />)}</div>;
}

export function Empty({ title, children, action }) {
  return (
    <motion.div className="empty" initial={{ opacity: 0 }} animate={{ opacity: 1 }}>
      <span className="empty-mark" aria-hidden="true">§</span>
      <h3>{title}</h3>{children && <p>{children}</p>}{action}
    </motion.div>
  );
}

export function ErrorBox({ error, onRetry }) {
  return (
    <div className="empty error">
      <span className="empty-mark" aria-hidden="true">!</span>
      <h3>出了点问题</h3><p>{error?.message || String(error)}</p>
      {onRetry && <button type="button" className="btn secondary" onClick={onRetry}>重试</button>}
    </div>
  );
}

/* Shows the stages of a long model call; advances on a timer since the server gives no progress. */
export function Steps({ steps, title, hint }) {
  const [i, setI] = useState(0);
  const timer = useRef();
  useEffect(() => {
    timer.current = setInterval(() => setI(x => Math.min(x + 1, steps.length - 1)), 6000);
    return () => clearInterval(timer.current);
  }, [steps.length]);
  return (
    <div className="steps-card" role="status">
      <p className="eyebrow">请稍候</p>
      <h2>{title}</h2>
      {hint && <p className="muted">{hint}</p>}
      <ol className="steps">
        {steps.map((s, k) => (
          <motion.li key={s} className={k < i ? 'done' : k === i ? 'now' : ''}
            initial={{ opacity: 0, x: -6 }} animate={{ opacity: 1, x: 0 }} transition={{ delay: k * 0.08 }}>
            <span className="dot">{k < i ? <LuCheck /> : k === i ? <Spinner /> : null}</span>{s}
          </motion.li>
        ))}
      </ol>
    </div>
  );
}

/* Editorial page header: small kicker, big serif title, a deck paragraph. */
export function PageHead({ title, sub, kicker, children }) {
  return (
    <header className="page-head">
      <div>
        {kicker && <p className="eyebrow">{kicker}</p>}
        <h1>{title}</h1>
        {sub && <p className="deck">{sub}</p>}
      </div>
      {children && <div className="page-head-side">{children}</div>}
    </header>
  );
}

export function ScoreNumber({ value, className }) {
  const [n, setN] = useState(0);
  useEffect(() => {
    const reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    if (reduce) { setN(value); return; }
    let raf, start;
    const step = t => {
      start ??= t;
      const p = Math.min(1, (t - start) / 900);
      setN(Math.round(value * (1 - Math.pow(1 - p, 3))));
      if (p < 1) raf = requestAnimationFrame(step);
    };
    raf = requestAnimationFrame(step);
    return () => cancelAnimationFrame(raf);
  }, [value]);
  return <strong className={className}>{n}</strong>;
}
