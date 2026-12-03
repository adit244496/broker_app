import { useState } from 'react';
import { Link } from 'react-router';
import { projectApi, settingsApi } from '@/api/services';
import { Card, ErrorState, Loading } from '@/components/ui';
import { useAsync } from '@/hooks/useAsync';
import type { ProjectHod, ProjectWithAccess, SalesManager } from '@/types';

const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
const MAX = 20;

export interface Approvers {
  hods: ProjectHod[];
  salesManagers: SalesManager[];
}

/** Who approves a project's leads besides the admins: its HODs, and sales managers (email only). */
export function ApproversEditor({
  project,
  onCancel,
  onSaved,
}: {
  project: ProjectWithAccess;
  onCancel: () => void;
  onSaved: (approvers: Approvers) => void;
}) {
  const hods = useAsync(() => settingsApi.listHods());
  const [hodIds, setHodIds] = useState(() => new Set(project.hods.map((h) => h.id)));
  const [rows, setRows] = useState<SalesManager[]>(() => project.salesManagers.map((m) => ({ ...m })));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();

  const update = (i: number, patch: Partial<SalesManager>) => setRows((r) => r.map((m, j) => (j === i ? { ...m, ...patch } : m)));
  const remove = (i: number) => setRows((r) => r.filter((_, j) => j !== i));
  const add = () => setRows((r) => [...r, { name: '', email: '' }]);

  const save = async () => {
    // Fully empty rows are just ignored.
    const filled = rows.filter((m) => m.name.trim() || m.email.trim());
    const bad = filled.find((m) => !m.name.trim() || !EMAIL_RE.test(m.email.trim()));
    if (bad) {
      setError('Each sales manager needs a name and a valid email address.');
      return;
    }
    setBusy(true);
    setError(undefined);
    try {
      // Only HODs who still exist: one may have been removed since the project was loaded.
      const ids = (hods.data ?? []).filter((h) => hodIds.has(h.id)).map((h) => h.id);
      const savedHods = await projectApi.setHods(project.id, ids);
      onSaved({ hods: savedHods, salesManagers: await projectApi.setSalesManagers(project.id, filled) });
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <Card title={`Who approves leads for ${project.name}?`} className="access-editor">
      <div className="settings-form">
        <p className="field-help" style={{ margin: 0 }}>
          Admins, and the HODs and sales managers chosen here, are emailed every lead for this project with Approve and Reject buttons. The first to
          decide settles it.
        </p>
        {error ? (
          <div className="alert alert-error" role="alert" style={{ margin: 0 }}>
            {error}
          </div>
        ) : null}

        <h3 className="approvers-title">HODs</h3>
        {hods.error && !hods.data ? (
          <ErrorState message={hods.error} onRetry={hods.reload} />
        ) : !hods.data ? (
          <Loading />
        ) : hods.data.length ? (
          <ul className="checklist" aria-label="HODs">
            {hods.data.map((h) => (
              <li key={h.id}>
                <label>
                  <input
                    type="checkbox"
                    checked={hodIds.has(h.id)}
                    onChange={() =>
                      setHodIds((s) => {
                        const next = new Set(s);
                        if (!next.delete(h.id)) next.add(h.id);
                        return next;
                      })
                    }
                  />
                  <span className="checklist-name">
                    {h.name}
                    <span className="sub">{h.email}</span>
                  </span>
                </label>
              </li>
            ))}
          </ul>
        ) : (
          <p className="muted" style={{ margin: 0 }}>
            No HODs yet. Add them under <Link to="/settings/hods">Settings → HOD approvers</Link>.
          </p>
        )}

        <h3 className="approvers-title">Sales managers (email only)</h3>
        {rows.length ? (
          <ul className="manager-list" aria-label="Sales managers">
            {rows.map((m, i) => (
              <li key={m.id ?? `new-${i}`}>
                <input
                  className="input"
                  placeholder="Name"
                  aria-label={`Sales manager ${i + 1} name`}
                  value={m.name}
                  maxLength={200}
                  onChange={(e) => update(i, { name: e.target.value })}
                />
                <input
                  className="input"
                  type="email"
                  placeholder="name@ambujaneotia.com"
                  aria-label={`Sales manager ${i + 1} email`}
                  value={m.email}
                  maxLength={254}
                  onChange={(e) => update(i, { email: e.target.value })}
                />
                <button className="btn btn-ghost" type="button" onClick={() => remove(i)} aria-label={`Remove sales manager ${i + 1}`}>
                  Remove
                </button>
              </li>
            ))}
          </ul>
        ) : (
          <p className="muted" style={{ margin: 0 }}>
            No sales managers.
          </p>
        )}
        <div>
          <button className="btn btn-secondary" type="button" onClick={add} disabled={rows.length >= MAX}>
            Add sales manager
          </button>
        </div>

        <div className="settings-actions">
          <button className="btn btn-primary" disabled={busy || !hods.data} onClick={save}>
            {busy ? 'Saving…' : 'Save'}
          </button>
          <button className="btn btn-ghost" disabled={busy} onClick={onCancel}>
            Cancel
          </button>
        </div>
      </div>
    </Card>
  );
}
