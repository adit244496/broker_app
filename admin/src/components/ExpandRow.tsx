import { useId, type ReactNode } from 'react';

/** One record as one row: its name and date, with its buttons at the end. Clicking the row opens everything else under it. */
export function ExpandRow({
  title,
  date,
  badge,
  actions,
  open,
  onToggle,
  children,
}: {
  title: string;
  date: string;
  /** Only for something to notice before deciding. */
  badge?: ReactNode;
  actions?: ReactNode;
  open: boolean;
  onToggle: () => void;
  children: ReactNode;
}) {
  const id = useId();
  return (
    <li className={`expand-row${open ? ' open' : ''}`}>
      <div className="expand-head">
        <button type="button" className="expand-toggle" aria-expanded={open} aria-controls={id} onClick={onToggle}>
          <span className="expand-arrow" aria-hidden="true" />
          <strong>{title}</strong>
          {badge}
          <span className="expand-date">{date}</span>
        </button>
        {actions ? <div className="expand-actions">{actions}</div> : null}
      </div>
      {open ? (
        <div className="expand-body" id={id}>
          {children}
        </div>
      ) : null}
    </li>
  );
}
