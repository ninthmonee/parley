import { cn, initials, nameHue } from '../../lib/util.jsx';

/* Character portrait: a serif monogram on a warm, name-seeded gradient. */
export function Avatar({ name, size = 40, className, ring }) {
  const h = nameHue(name);
  return (
    <span className={cn('avatar', ring && 'ring', className)} aria-hidden="true"
      style={{ '--s': size + 'px', '--h1': h, '--h2': (h + 38) % 360 }}>
      <span>{initials(name)}</span>
    </span>
  );
}
