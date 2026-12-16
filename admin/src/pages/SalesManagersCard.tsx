import { useEffect, useState, type FormEvent } from 'react';
import { Link } from 'react-router';
import { projectApi, settingsApi } from '@/api/services';
import { ProjectPicker } from '@/components/ProjectPicker';
import { Notice, SettingsSection, type NoticeMessage, type SectionStatus } from '@/components/settings';
import { ErrorState, Loading } from '@/components/ui';
import { useAsync } from '@/hooks/useAsync';
import type { ManagerRole, ProjectRef, SalesManager } from '@/types';
import { formatDate } from '@/utils/format';

const ROLE_LABELS: Record<ManagerRole, string> = { sales_manager: 'Sales manager', head: 'HOD' };

function ProjectTags({ projects, ids }: { projects: ProjectRef[]; ids: string[] }) {
  const names = projects.filter((p) => ids.includes(p.id)).map((p) => p.name);
  return (
    <div className="people-tags">
      {names.length ? names.map((n) => <span key={n}>{n}</span>) : <small className="danger-text">No projects yet: sees and gets no leads</small>}
    </div>
  );
}

/** Everything about one person in one form, saved together. */
function EditUser({
  user,
  projects,
  onSaved,
  onCancel,
}: {
  user: SalesManager;
  /** Undefined until they load: then the projects stay as they are. */
  projects?: ProjectRef[];
  onSaved: (saved: SalesManager, text: string) => void;
  onCancel: () => void;
}) {
  const [name, setName] = useState(user.name);
  const [email, setEmail] = useState(user.email);
  const [role, setRole] = useState(user.role);
  const [password, setPassword] = useState('');
  const [chosen, setChosen] = useState(user.projectIds);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();

  const newEmail = email.trim().toLowerCase() !== user.email.toLowerCase();
  const signsOut = !!user.hasPassword && (newEmail || role !== user.role || !!password);
  const save = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(undefined);
    try {
      const saved = await settingsApi.updateSalesManager(user.id, {
        name: name.trim(),
        email: email.trim(),
        role,
        // Only projects still in the app.
        projectIds: projects?.filter((p) => chosen.includes(p.id)).map((p) => p.id),
        password: password || undefined,
      });
      onSaved(saved, password ? `${saved.name} is saved. Share the new password with them securely; they sign in with ${saved.email}.` : `${saved.name} is saved.`);
    } catch (err) {
      setError((err as Error).message);
      setBusy(false);
    }
  };

  return (
    <form className="people-edit" onSubmit={save} noValidate aria-label={`Edit ${user.name}`}>
      <div className="settings-row">
        <label className="field">
          Name
          <input className="input" value={name} onChange={(e) => setName(e.target.value)} maxLength={200} autoFocus />
        </label>
        <label className="field">
          Email
          <input className="input" type="email" value={email} onChange={(e) => setEmail(e.target.value)} />
        </label>
        <label className="field">
          Role
          <select className="select" value={role} onChange={(e) => setRole(e.target.value as ManagerRole)}>
            <option value="sales_manager">{ROLE_LABELS.sales_manager}</option>
            <option value="head">{ROLE_LABELS.head}</option>
          </select>
        </label>
        <label className="field">
          {user.hasPassword ? 'New password (optional)' : 'Portal password (optional)'}
          <input
            className="input"
            type="password"
            autoComplete="new-password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            placeholder={user.hasPassword ? 'Leave empty to keep it' : '8+ characters'}
          />
        </label>
      </div>
      {projects ? (
        <>
          <div className="field">
            Projects
            <ProjectPicker assign projects={projects} value={chosen} onChange={setChosen} />
          </div>
          <ProjectTags projects={projects} ids={chosen} />
        </>
      ) : null}
      {newEmail ? <p className="field-help">Approval links already sent to {user.email} will stop working.</p> : null}
      {signsOut ? <p className="field-help">They will have to sign in again.</p> : null}
      <Notice notice={error ? { kind: 'error', text: error } : undefined} />
      <div className="settings-actions">
        <button type="submit" className="btn btn-primary" disabled={busy || name.trim().length < 2 || !email.includes('@') || (password.length > 0 && password.length < 8)}>
          {busy ? 'Saving…' : 'Save'}
        </button>
        <button type="button" className="btn btn-ghost" disabled={busy} onClick={onCancel}>
          Cancel
        </button>
      </div>
    </form>
  );
}

/** Who runs the projects, and as what. With a password they use the portal too. */
export function SalesManagersCard({ emailReady, onStatus }: { emailReady: boolean; onStatus: (s: SectionStatus) => void }) {
  const managers = useAsync(() => settingsApi.listSalesManagers());
  const [list, setList] = useState<SalesManager[]>();
  const [name, setName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [role, setRole] = useState<ManagerRole>('sales_manager');
  const projects = useAsync(() => projectApi.list());
  // Who is being edited.
  const [editing, setEditing] = useState<number>();
  // Of the person being added.
  const [chosen, setChosen] = useState<string[]>([]);
  const [busy, setBusy] = useState<string>();
  const [notice, setNotice] = useState<NoticeMessage>();
  const rows = list ?? managers.data ?? [];
  const loaded = !!managers.data;
  const count = rows.length;

  useEffect(() => {
    if (loaded) onStatus({ label: count ? String(count) : 'None', tone: 'neutral' });
  }, [loaded, count, onStatus]);

  const add = async (e: FormEvent) => {
    e.preventDefault();
    setBusy('add');
    setNotice(undefined);
    try {
      const manager = await settingsApi.addSalesManager(name.trim(), email.trim(), role, chosen, password || undefined);
      setList([...rows.filter((h) => h.id !== manager.id), manager].sort((a, b) => a.name.localeCompare(b.name)));
      setName('');
      setEmail('');
      setPassword('');
      setRole('sales_manager');
      setChosen([]);
      setNotice({ kind: 'success', text: `${manager.name} added as ${ROLE_LABELS[manager.role]}.` });
    } catch (err) {
      setNotice({ kind: 'error', text: (err as Error).message });
    } finally {
      setBusy(undefined);
    }
  };

  const remove = async (manager: SalesManager) => {
    if (!window.confirm(`Remove ${manager.name}? Their unused Approve/Deny links will stop working.`)) return;
    setBusy(`remove-${manager.id}`);
    setNotice(undefined);
    try {
      await settingsApi.removeSalesManager(manager.id);
      setList(rows.filter((h) => h.id !== manager.id));
    } catch (err) {
      setNotice({ kind: 'error', text: (err as Error).message });
    } finally {
      setBusy(undefined);
    }
  };

  return (
    <SettingsSection
      title="HODs & sales managers"
      info={
        <>
          <p>Both work only on the projects you give them.</p>
          <p>
            <strong>Sales managers</strong> approve leads, see the dashboard and upload schemes, photos, documents and videos.
          </p>
          <p>
            <strong>HODs</strong> can do what an admin can for their projects: also broker registrations, brokerage, withdrawals and project visibility, but not these settings.
          </p>
          <p>Set a password so they can sign in; without one they only get emails.</p>
        </>
      }
    >
      <div className="settings-form settings-wide">
        {!emailReady ? (
          <div className="alert alert-warning" role="status" style={{ margin: 0 }}>
            HODs and sales managers won’t receive approval emails until you <Link to="/settings/email">set up email</Link>.
          </div>
        ) : null}
        <Notice notice={notice} />
        {projects.error && !projects.data ? (
          <div className="alert alert-error" role="alert" style={{ margin: 0 }}>
            Couldn’t load the projects, so people’s projects can’t be changed right now ({projects.error}).{' '}
            <button type="button" className="link-button" style={{ display: 'inline', fontSize: 'inherit' }} onClick={projects.reload}>
              Try again
            </button>
          </div>
        ) : null}

        {managers.error && !managers.data ? (
          <ErrorState message={managers.error} onRetry={managers.reload} />
        ) : !managers.data ? (
          <Loading />
        ) : rows.length ? (
          <ul className="people">
            {rows.map((h) => (
              <li key={h.id}>
                <div className="people-row">
                  <div className="people-name">
                    <div className="people-title">
                      <strong>{h.name}</strong>
                      <span className="pill pill-info">{ROLE_LABELS[h.role]}</span>
                      <span className={`pill pill-${h.hasPassword ? 'success' : 'neutral'}`}>{h.hasPassword ? 'Can sign in' : 'Email only'}</span>
                    </div>
                    <small>
                      {h.email}
                      {h.createdAt ? ` · added ${formatDate(h.createdAt)}` : ''}
                    </small>
                  </div>
                  <span className="people-actions">
                    {editing === h.id ? null : (
                      <button
                        type="button"
                        className="btn btn-secondary btn-small"
                        aria-label={`Edit ${h.name}`}
                        disabled={!!busy}
                        onClick={() => {
                          setEditing(h.id);
                          setNotice(undefined);
                        }}
                      >
                        Edit
                      </button>
                    )}
                    <button type="button" className="btn btn-danger btn-small" disabled={!!busy} onClick={() => remove(h)}>
                      {busy === `remove-${h.id}` ? 'Removing…' : 'Remove'}
                    </button>
                  </span>
                </div>
                {projects.data && editing !== h.id ? <ProjectTags projects={projects.data} ids={h.projectIds} /> : null}
                {editing === h.id ? (
                  <EditUser
                    user={h}
                    projects={projects.data}
                    onCancel={() => setEditing(undefined)}
                    onSaved={(saved, text) => {
                      setList(rows.map((x) => (x.id === saved.id ? saved : x)).sort((a, b) => a.name.localeCompare(b.name)));
                      setEditing(undefined);
                      setNotice({ kind: 'success', text });
                    }}
                  />
                ) : null}
              </li>
            ))}
          </ul>
        ) : (
          <p className="settings-empty">Nobody added yet. Admins can still approve registrations and leads on the Approvals page.</p>
        )}
      </div>

      <form className="settings-form settings-extra" onSubmit={add} noValidate>
        <h3>Add a user</h3>
        <div className="settings-row">
          <label className="field">
            Name
            <input className="input" value={name} onChange={(e) => setName(e.target.value)} maxLength={200} />
          </label>
          <label className="field">
            Email
            <input className="input" type="email" value={email} onChange={(e) => setEmail(e.target.value)} placeholder="name@ambujaneotia.com" />
          </label>
          <label className="field">
            Role
            <select className="select" value={role} onChange={(e) => setRole(e.target.value as ManagerRole)}>
              <option value="sales_manager">{ROLE_LABELS.sales_manager}</option>
              <option value="head">{ROLE_LABELS.head}</option>
            </select>
          </label>
          <label className="field">
            Portal password (optional)
            <input
              className="input"
              type="password"
              autoComplete="new-password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="8+ characters"
            />
          </label>
          <div className="field">
            Projects
            <ProjectPicker assign projects={projects.data ?? []} value={chosen} onChange={setChosen} />
            <span className="field-help">They see and work on only these.</span>
          </div>
        </div>
        <div className="settings-actions">
          <button
            className="btn btn-primary"
            type="submit"
            disabled={!!busy || name.trim().length < 2 || !email.includes('@') || (password.length > 0 && password.length < 8)}
          >
            {busy === 'add' ? 'Adding…' : `Add ${role === 'head' ? 'HOD' : 'sales manager'}`}
          </button>
        </div>
      </form>
    </SettingsSection>
  );
}
