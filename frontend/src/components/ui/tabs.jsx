import { useId } from 'react';
import { motion } from 'motion/react';
import { cn } from '../../lib/util.jsx';

/* Tabs / segmented control with a springy shared-element indicator.
   items: [[value, label], ...] · variant: underline | pill */
export function Tabs({ value, onChange, items, variant = 'underline', className, label }) {
  const id = useId();
  return (
    <div role="tablist" aria-label={label} className={cn('tabs', `tabs-${variant}`, className)}>
      {items.map(([k, l]) => {
        const on = k === value;
        return (
          <button key={k} type="button" role="tab" aria-selected={on} className={cn('tab', on && 'on')} onClick={() => onChange(k)}>
            {on && <motion.span layoutId={id + '-ind'} className="tab-ind" transition={{ type: 'spring', stiffness: 520, damping: 38 }} />}
            <span className="tab-label">{l}</span>
          </button>
        );
      })}
    </div>
  );
}
