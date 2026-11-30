import { useId } from 'react';
import { motion } from 'motion/react';
import { LuChevronsUpDown } from 'react-icons/lu';
import { cn } from '../../lib/util.jsx';

export function Switch({ checked, onChange, label, description }) {
  const id = useId();
  return (
    <div className="switch-row">
      <label htmlFor={id}>
        <span className="switch-label">{label}</span>
        {description && <span className="switch-desc">{description}</span>}
      </label>
      <button id={id} type="button" role="switch" aria-checked={!!checked} className="switch" onClick={() => onChange(!checked)}>
        <motion.span layout transition={{ type: 'spring', stiffness: 600, damping: 34 }} />
      </button>
    </div>
  );
}

/* Native select, styled: dependable keyboard + mobile pickers. Values keep their original type. */
export function Select({ value, onChange, options, label, hint, className }) {
  const id = useId();
  const idx = Math.max(0, options.findIndex(o => o.value === value));
  return (
    <div className={cn('field', className)}>
      {label && <label className="field-label" htmlFor={id}>{label}</label>}
      <div className="select">
        <select id={id} value={idx} onChange={e => onChange(options[Number(e.target.value)].value)}>
          {options.map((o, i) => <option key={String(o.value)} value={i}>{o.label}{o.description ? ` · ${o.description}` : ''}</option>)}
        </select>
        <LuChevronsUpDown aria-hidden="true" />
      </div>
      {hint && <small className="field-hint">{hint}</small>}
    </div>
  );
}

/* Radio cards with a sliding highlight. */
export function Segmented({ value, onChange, options, label }) {
  const id = useId();
  return (
    <div role="radiogroup" aria-label={label} className="segmented-cards">
      {options.map(o => {
        const on = o.value === value;
        return (
          <label key={String(o.value)} className={cn('seg-card', on && 'on')}>
            <input type="radio" name={id} checked={on} onChange={() => onChange(o.value)} />
            {on && <motion.span layoutId={id + '-hl'} className="seg-hl" transition={{ type: 'spring', stiffness: 480, damping: 36 }} />}
            <strong>{o.label}</strong>{o.description && <span>{o.description}</span>}
          </label>
        );
      })}
    </div>
  );
}

export function TextField({ label, hint, multiline, className, ...rest }) {
  const Tag2 = multiline ? 'textarea' : 'input';
  return (
    <label className={cn('field', className)}>
      {label && <span className="field-label">{label}</span>}
      <Tag2 {...rest} />
      {hint && <small className="field-hint">{hint}</small>}
    </label>
  );
}
