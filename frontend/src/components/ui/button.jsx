import { forwardRef } from 'react';
import { cn } from '../../lib/util.jsx';
import { Spinner } from './feedback.jsx';

/* shadcn-style button. variant: primary | secondary | ghost | ghost-light | danger · size: sm | md | lg */
export const Button = forwardRef(function Button({ variant = 'secondary', size, loading, icon, children, className, type = 'button', ...rest }, ref) {
  return (
    <button ref={ref} type={type} {...rest} disabled={rest.disabled || loading} data-loading={loading || undefined}
      className={cn('btn', variant, size === 'sm' && 'small', size === 'lg' && 'large', className)}>
      {loading ? <Spinner /> : icon}
      {children}
    </button>
  );
});

export function LinkButton({ variant = 'secondary', size, icon, children, className, ...rest }) {
  return <a {...rest} className={cn('btn', variant, size === 'sm' && 'small', size === 'lg' && 'large', className)}>{icon}{children}</a>;
}

export const IconButton = forwardRef(function IconButton({ label, active, className, children, tip = true, ...rest }, ref) {
  return (
    <button ref={ref} type="button" aria-label={label} data-tip={tip ? label : undefined}
      aria-pressed={active === undefined ? undefined : !!active}
      className={cn('icon-btn', active && 'on', className)} {...rest}>
      {children}
    </button>
  );
});
