import * as RDialog from '@radix-ui/react-dialog';
import { AnimatePresence, motion } from 'motion/react';
import { Drawer } from 'vaul';
import { LuX } from 'react-icons/lu';
import { cn, useMobile } from '../../lib/util.jsx';
import { Button, IconButton } from './button.jsx';

const spring = { type: 'spring', stiffness: 420, damping: 34, mass: 0.8 };

/* Bottom sheet (Vaul): drag down to dismiss. Used for every modal on phones. */
export function Sheet({ open, onClose, title, description, children, footer, className, direction = 'bottom' }) {
  return (
    <Drawer.Root open={open} onOpenChange={o => { if (!o) onClose(); }} direction={direction}>
      <Drawer.Portal>
        <Drawer.Overlay className="drawer-overlay" />
        <Drawer.Content className={cn('drawer', `drawer-${direction}`, className)} aria-describedby={undefined}>
          {direction === 'bottom' && <div className="drawer-handle" aria-hidden="true" />}
          <header className="modal-head">
            <div>
              <Drawer.Title className={cn(!title && 'sr-only')}>{title || '详情'}</Drawer.Title>
              {description && <p>{description}</p>}
            </div>
            {direction !== 'bottom' && <IconButton label="关闭" onClick={onClose}><LuX /></IconButton>}
          </header>
          <div className="modal-body">{children}</div>
          {footer && <footer className="modal-foot">{footer}</footer>}
        </Drawer.Content>
      </Drawer.Portal>
    </Drawer.Root>
  );
}

/* Centered dialog on desktop, Vaul bottom sheet on phones. */
export function Modal({ open, onClose, title, description, size = 'md', children, footer, className, sheet = true }) {
  const mobile = useMobile();
  if (mobile && sheet) return <Sheet open={open} onClose={onClose} title={title} description={description} footer={footer} className={className}>{children}</Sheet>;
  return (
    <RDialog.Root open={open} onOpenChange={o => { if (!o) onClose(); }}>
      <AnimatePresence>
        {open && (
          <RDialog.Portal forceMount>
            <RDialog.Overlay asChild forceMount>
              <motion.div className="modal-backdrop" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={{ duration: 0.2 }} />
            </RDialog.Overlay>
            <div className="modal-wrap">
              <RDialog.Content asChild forceMount aria-describedby={undefined} tabIndex={-1}
                onOpenAutoFocus={e => { e.preventDefault(); e.currentTarget.focus(); }}>
                <motion.div className={cn('modal', `modal-${size}`, className)}
                  initial={{ opacity: 0, y: 18, scale: 0.97 }} animate={{ opacity: 1, y: 0, scale: 1 }} exit={{ opacity: 0, y: 10, scale: 0.98 }} transition={spring}>
                  {title ? (
                    <header className="modal-head">
                      <div><RDialog.Title>{title}</RDialog.Title>{description && <p>{description}</p>}</div>
                      <RDialog.Close asChild><IconButton label="关闭"><LuX /></IconButton></RDialog.Close>
                    </header>
                  ) : <RDialog.Title className="sr-only">对话框</RDialog.Title>}
                  <div className="modal-body">{children}</div>
                  {footer && <footer className="modal-foot">{footer}</footer>}
                </motion.div>
              </RDialog.Content>
            </div>
          </RDialog.Portal>
        )}
      </AnimatePresence>
    </RDialog.Root>
  );
}

export function Confirm({ open, onClose, onConfirm, title, children, confirmLabel = '确定', tone = 'primary' }) {
  return (
    <Modal open={open} onClose={onClose} title={title} size="sm"
      footer={<><Button variant="ghost" onClick={onClose}>取消</Button><Button variant={tone} onClick={() => { onClose(); onConfirm(); }} autoFocus>{confirmLabel}</Button></>}>
      {children}
    </Modal>
  );
}
