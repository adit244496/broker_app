import { useState } from 'react';
import { Link } from 'react-router';
import { projectApi, settingsApi } from '@/api/services';
import { Card, ErrorState, Loading } from '@/components/ui';
import { useAsync } from '@/hooks/useAsync';
import type { ProjectManager, ProjectWithAccess } from '@/types';

/** Who runs a project: approves its leads, as admins can, and uploads its schemes, photos, documents and videos. */
export function ProjectManagersEditor({
  project,
  onCancel,
  onSaved,
}: {
  project: ProjectWithAccess;
  onCancel: () => void;
  onSaved: (managers: ProjectManager[]) => void;
}) {
  const managers = useAsync(() => settingsApi.listSalesManagers());
  const [selected, setSelected] = useState(() => new Set(project.salesManagers.map((m) => m.id)));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();

  const toggle = (id: number) =>
    setSelected((s) => {
      const next = new Set(s);
      if (!next.delete(id)) next.add(id);
      return next;
    });

  const save = async () => {
    setBusy(true);
    setError(undefined);
    try {
      // Only those who still exist: one may have been removed since the project was loaded.
      onSaved(await projectApi.setManagers(project.id, (managers.data ?? []).filter((m) => selected.has(m.id)).map((m) => m.id)));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <Card title={`Sales managers for ${project.name}`} className="access-editor">
      <div className="settings-form">
        <p className="field-help" style={{ margin: 0 }}>
          They are emailed every new lead for this project and can approve it, as admins can. In the portal they see this project’s leads and brokers, and
          upload its schemes, photos, documents and videos. A project can have several, and one sales manager can have several projects.
        </p>
        {error ? (
          <div className="alert alert-error" role="alert" style={{ margin: 0 }}>
            {error}
          </div>
        ) : null}
        {managers.error && !managers.data ? (
          <ErrorState message={managers.error} onRetry={managers.reload} />
        ) : !managers.data ? (
          <Loading />
        ) : managers.data.length ? (
          <ul className="checklist" aria-label="Sales managers">
            {managers.data.map((m) => (
              <li key={m.id}>
                <label>
                  <input type="checkbox" checked={selected.has(m.id)} onChange={() => toggle(m.id)} />
                  <span className="checklist-name">
                    {m.name}
                    <span className="sub">{m.email}</span>
                  </span>
                </label>
              </li>
            ))}
          </ul>
        ) : (
          <p className="muted" style={{ margin: 0 }}>
            No sales managers yet. Add them under <Link to="/settings/sales-managers">Settings → Sales managers</Link>.
          </p>
        )}
        <div className="settings-actions">
          <button className="btn btn-primary" disabled={busy || !managers.data} onClick={save}>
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
