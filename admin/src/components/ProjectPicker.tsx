import { useEffect, useRef, useState } from 'react';
import type { ProjectRef } from '@/types';
import { Icon } from './icons';

/** Choose any number of projects; none chosen means all of them. */
export function ProjectPicker({
  projects,
  value,
  onChange,
}: {
  projects: ProjectRef[];
  value: string[];
  onChange: (ids: string[]) => void;
}) {
  const [open, setOpen] = useState(false);
  const [needle, setNeedle] = useState('');
  const box = useRef<HTMLDivElement>(null);

  // Closes on a click elsewhere or Escape.
  useEffect(() => {
    if (!open) return;
    const away = (e: MouseEvent) => {
      if (box.current && !box.current.contains(e.target as Node)) setOpen(false);
    };
    const esc = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setOpen(false);
    };
    document.addEventListener('mousedown', away);
    document.addEventListener('keydown', esc);
    return () => {
      document.removeEventListener('mousedown', away);
      document.removeEventListener('keydown', esc);
    };
  }, [open]);

  const chosen = new Set(value);
  // Only projects that still exist count (one may have been removed since the link was made).
  const known = projects.filter((p) => chosen.has(p.id));
  const label =
    known.length === 0 ? 'All projects' : known.length === 1 ? known[0]!.name : `${known.length} projects`;
  const shown = projects.filter((p) => p.name.toLowerCase().includes(needle.trim().toLowerCase()));

  const toggle = (id: string) => onChange(chosen.has(id) ? value.filter((v) => v !== id) : [...value, id]);

  return (
    <div className="picker-menu" ref={box}>
      <button
        type="button"
        className={`select picker-button${known.length ? ' has-value' : ''}`}
        aria-haspopup="true"
        aria-expanded={open}
        onClick={() => setOpen((o) => !o)}
      >
        <Icon name="projects" size={16} />
        <span>{label}</span>
      </button>
      {open ? (
        <div className="picker-pop" role="group" aria-label="Projects">
          {projects.length > 8 ? (
            <input
              className="input search"
              type="search"
              placeholder="Find a project"
              aria-label="Find a project"
              value={needle}
              onChange={(e) => setNeedle(e.target.value)}
              autoFocus
            />
          ) : null}
          <ul className="picker-list">
            {shown.map((p) => (
              <li key={p.id}>
                <label>
                  <input type="checkbox" checked={chosen.has(p.id)} onChange={() => toggle(p.id)} />
                  <span>{p.name}</span>
                </label>
              </li>
            ))}
            {!shown.length ? <li className="picker-none">No project matches.</li> : null}
          </ul>
          <div className="picker-foot">
            <button type="button" className="btn btn-ghost btn-small" onClick={() => onChange([])} disabled={!value.length}>
              All projects
            </button>
            <button type="button" className="btn btn-primary btn-small" onClick={() => setOpen(false)}>
              Done
            </button>
          </div>
        </div>
      ) : null}
    </div>
  );
}
